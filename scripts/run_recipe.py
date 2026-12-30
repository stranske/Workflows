#!/usr/bin/env python3
"""Validate and execute recipe/v1 multi-repository interoperability recipes."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

SCHEMA_VERSION = "recipe/v1"
RUN_SCHEMA_VERSION = "recipe-run/v1"
DEFAULT_TIMEOUT_SECONDS = 1800
VALID_STAGES = frozenset({"real_documents", "fixtures"})

REQUIRED_RECIPE_KEYS = frozenset({"schema_version", "id", "title", "stage", "steps", "expect"})
REQUIRED_STEP_KEYS = frozenset({"id", "repo", "ref", "extras", "module", "args", "inputs"})
OPTIONAL_STEP_KEYS = frozenset({"timeout_seconds"})
ALLOWED_STEP_KEYS = REQUIRED_STEP_KEYS | OPTIONAL_STEP_KEYS

EXPECT_FILE_KEYS = frozenset({"step", "file", "contains"})
EXPECT_STDOUT_KEYS = frozenset({"step", "stdout_contains"})

_ID_RE = re.compile(r"^[a-z0-9-]+$")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")
_PLACEHOLDER_RE = re.compile(r"\{([^{}]+)\}")


class RecipeError(Exception):
    """Raised when a recipe/v1 file fails validation."""

    def __init__(self, problems: Sequence[str] | str) -> None:
        if isinstance(problems, str):
            self.problems: tuple[str, ...] = (problems,)
        else:
            self.problems = tuple(problems)
        super().__init__("\n".join(self.problems))


def _is_valid_repo(value: Any) -> bool:
    if not isinstance(value, str) or not _REPO_RE.fullmatch(value):
        return False
    owner, name = value.split("/", 1)
    return owner not in {".", ".."} and name not in {".", ".."}


def _is_valid_relative_path(value: Any) -> bool:
    if not isinstance(value, str) or not value or value.strip() != value:
        return False
    if "\x00" in value or "\\" in value or value.startswith("/"):
        return False
    if _DRIVE_PREFIX_RE.match(value):
        return False
    parts = PurePosixPath(value).parts
    if not parts or parts == (".",):
        return False
    return ".." not in parts


def _is_valid_module_name(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    parts = value.split(".")
    return all(part.isidentifier() for part in parts)


def _validate_arg_placeholders(
    arg: str,
    *,
    step_label: str,
    arg_index: int,
    earlier_step_ids: set[str],
    problems: list[str],
) -> None:
    i = 0
    length = len(arg)
    while i < length:
        ch = arg[i]
        if ch == "}":
            problems.append(f"{step_label}.args[{arg_index}]: unmatched '}}' at offset {i}")
            i += 1
            continue
        if ch == "{":
            close = arg.find("}", i + 1)
            next_open = arg.find("{", i + 1)
            if close == -1:
                problems.append(f"{step_label}.args[{arg_index}]: unclosed '{{' at offset {i}")
                break
            if next_open != -1 and next_open < close:
                problems.append(f"{step_label}.args[{arg_index}]: nested '{{' at offset {i}")
                i = next_open
                continue
            token = arg[i + 1 : close]
            if token in {"out", "checkout"}:
                pass
            elif token.startswith("step:"):
                ref_id = token[len("step:") :]
                if not ref_id or not _ID_RE.fullmatch(ref_id):
                    problems.append(
                        f"{step_label}.args[{arg_index}]: invalid step placeholder "
                        f"'{{{token}}}'"
                    )
                elif ref_id not in earlier_step_ids:
                    problems.append(
                        f"{step_label}.args[{arg_index}]: placeholder '{{{token}}}' "
                        f"must reference an earlier step"
                    )
            else:
                problems.append(
                    f"{step_label}.args[{arg_index}]: unsupported placeholder "
                    f"'{{{token}}}' (allowed: {{out}}, {{checkout}}, {{step:<id>}})"
                )
            i = close + 1
            continue
        i += 1


def _load_recipe_with_sha256(path: Path | str) -> tuple[dict[str, Any], str]:
    """Read, hash, and validate a recipe/v1 JSON file from a single read."""
    recipe_path = Path(path)
    try:
        raw_bytes = recipe_path.read_bytes()
    except OSError as exc:
        raise RecipeError(f"cannot read recipe file {recipe_path}: {exc}") from exc

    recipe_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RecipeError(f"recipe file {recipe_path} is not valid UTF-8: {exc}") from exc

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise RecipeError(f"invalid JSON in {recipe_path}: {exc}") from exc

    if not isinstance(data, dict):
        raise RecipeError("recipe must be a JSON object")

    problems: list[str] = []

    keys = set(data.keys())
    missing_top = sorted(REQUIRED_RECIPE_KEYS - keys)
    extra_top = sorted(keys - REQUIRED_RECIPE_KEYS)
    if missing_top:
        problems.append(f"missing required top-level keys: {', '.join(missing_top)}")
    if extra_top:
        problems.append(f"unexpected top-level keys: {', '.join(extra_top)}")

    schema_version = data.get("schema_version")
    if "schema_version" in data and schema_version != SCHEMA_VERSION:
        problems.append(f"schema_version must be {SCHEMA_VERSION!r}, got {schema_version!r}")

    recipe_id = data.get("id")
    if "id" in data:
        if not isinstance(recipe_id, str) or not _ID_RE.fullmatch(recipe_id):
            problems.append(
                "id must be a non-empty string of lowercase letters, digits, and hyphens"
            )
        else:
            if recipe_path.suffix != ".json":
                problems.append(f"recipe file name {recipe_path.name!r} must end with '.json'")
            elif recipe_id != recipe_path.stem:
                problems.append(
                    f"id {recipe_id!r} must equal file name without '.json' "
                    f"({recipe_path.stem!r})"
                )

    title = data.get("title")
    if "title" in data and (not isinstance(title, str) or not title.strip()):
        problems.append("title must be a non-empty string")

    stage = data.get("stage")
    if "stage" in data and (not isinstance(stage, str) or stage not in VALID_STAGES):
        problems.append(f"stage must be one of {sorted(VALID_STAGES)}, got {stage!r}")

    earlier_step_ids: set[str] = set()
    steps = data.get("steps")
    if "steps" in data:
        if not isinstance(steps, list) or not steps:
            problems.append("steps must be a non-empty list")
        else:
            for idx, step in enumerate(steps):
                step_label = f"steps[{idx}]"
                if not isinstance(step, dict):
                    problems.append(f"{step_label} must be a JSON object")
                    continue

                step_keys = set(step.keys())
                missing_step = sorted(REQUIRED_STEP_KEYS - step_keys)
                extra_step = sorted(step_keys - ALLOWED_STEP_KEYS)
                if missing_step:
                    problems.append(
                        f"{step_label}: missing required keys: {', '.join(missing_step)}"
                    )
                if extra_step:
                    problems.append(f"{step_label}: unsupported keys: {', '.join(extra_step)}")

                step_id = step.get("id")
                valid_step_id: str | None = None
                if "id" in step:
                    if not isinstance(step_id, str) or not _ID_RE.fullmatch(step_id):
                        problems.append(
                            f"{step_label}.id must be a non-empty string of lowercase "
                            "letters, digits, and hyphens"
                        )
                    elif step_id in earlier_step_ids:
                        problems.append(f"{step_label}.id: duplicate step id {step_id!r}")
                    else:
                        valid_step_id = step_id
                        step_label = f"steps[{idx}] ({step_id})"

                if "repo" in step and not _is_valid_repo(step.get("repo")):
                    problems.append(
                        f"{step_label}.repo must be in 'owner/name' format, "
                        f"got {step.get('repo')!r}"
                    )

                ref = step.get("ref")
                if "ref" in step and (
                    not isinstance(ref, str)
                    or not ref
                    or "\x00" in ref
                    or any(ch.isspace() for ch in ref)
                    or ref.startswith("-")
                ):
                    problems.append(
                        f"{step_label}.ref must be a non-empty git ref without "
                        "whitespace or leading '-'"
                    )

                extras = step.get("extras")
                if "extras" in step:
                    if not isinstance(extras, list):
                        problems.append(f"{step_label}.extras must be a list of strings")
                    else:
                        for e_idx, extra in enumerate(extras):
                            if (
                                not isinstance(extra, str)
                                or not extra
                                or "\x00" in extra
                                or any(ch.isspace() for ch in extra)
                            ):
                                problems.append(
                                    f"{step_label}.extras[{e_idx}] must be a non-empty "
                                    "string without whitespace"
                                )

                if "module" in step and not _is_valid_module_name(step.get("module")):
                    problems.append(
                        f"{step_label}.module must be a dotted Python module name of "
                        f"valid identifiers, got {step.get('module')!r}"
                    )

                args = step.get("args")
                if "args" in step:
                    if not isinstance(args, list):
                        problems.append(f"{step_label}.args must be a list of strings")
                    else:
                        for a_idx, arg in enumerate(args):
                            if not isinstance(arg, str):
                                problems.append(f"{step_label}.args[{a_idx}] must be a string")
                            else:
                                if "\x00" in arg:
                                    problems.append(
                                        f"{step_label}.args[{a_idx}] must not contain NUL "
                                        "characters"
                                    )
                                _validate_arg_placeholders(
                                    arg,
                                    step_label=step_label,
                                    arg_index=a_idx,
                                    earlier_step_ids=earlier_step_ids,
                                    problems=problems,
                                )

                inputs = step.get("inputs")
                if "inputs" in step:
                    if not isinstance(inputs, list):
                        problems.append(f"{step_label}.inputs must be a list of relative paths")
                    else:
                        for in_idx, rel in enumerate(inputs):
                            if not _is_valid_relative_path(rel):
                                problems.append(
                                    f"{step_label}.inputs[{in_idx}] must be a relative "
                                    f"path without '..' segments, got {rel!r}"
                                )

                if "timeout_seconds" in step:
                    timeout_val = step["timeout_seconds"]
                    if (
                        isinstance(timeout_val, bool)
                        or not isinstance(timeout_val, int)
                        or timeout_val <= 0
                    ):
                        problems.append(f"{step_label}.timeout_seconds must be a positive integer")

                if valid_step_id is not None:
                    earlier_step_ids.add(valid_step_id)

    expect = data.get("expect")
    if "expect" in data:
        if not isinstance(expect, list) or not expect:
            problems.append("expect must be a non-empty list")
        else:
            for idx, entry in enumerate(expect):
                entry_label = f"expect[{idx}]"
                if not isinstance(entry, dict):
                    problems.append(f"{entry_label} must be a JSON object")
                    continue

                entry_keys = set(entry.keys())
                if entry_keys == EXPECT_FILE_KEYS:
                    exp_step = entry["step"]
                    if not isinstance(exp_step, str) or exp_step not in earlier_step_ids:
                        problems.append(
                            f"{entry_label}.step must name an existing step, " f"got {exp_step!r}"
                        )
                    if not _is_valid_relative_path(entry["file"]):
                        problems.append(
                            f"{entry_label}.file must be a relative path without '..' "
                            f"segments, got {entry['file']!r}"
                        )
                    if not isinstance(entry["contains"], str) or not entry["contains"]:
                        problems.append(f"{entry_label}.contains must be a non-empty string")
                elif entry_keys == EXPECT_STDOUT_KEYS:
                    exp_step = entry["step"]
                    if not isinstance(exp_step, str) or exp_step not in earlier_step_ids:
                        problems.append(
                            f"{entry_label}.step must name an existing step, " f"got {exp_step!r}"
                        )
                    if (
                        not isinstance(entry["stdout_contains"], str)
                        or not entry["stdout_contains"]
                    ):
                        problems.append(f"{entry_label}.stdout_contains must be a non-empty string")
                else:
                    problems.append(
                        f"{entry_label} must have keys {{'step', 'file', 'contains'}} "
                        f"or {{'step', 'stdout_contains'}}, got {sorted(entry_keys)}"
                    )

    if problems:
        raise RecipeError(problems)

    return data, recipe_sha256


def load_recipe(path: Path | str) -> dict[str, Any]:
    """Load and validate a recipe/v1 JSON file, raising RecipeError with all problems."""
    data, _ = _load_recipe_with_sha256(path)
    return data


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _tail_lines(text: str, count: int = 20) -> str:
    lines = text.splitlines()
    return "\n".join(lines[-count:])


def _read_stderr_tail(stderr_file: Path, count: int = 20) -> tuple[str, str | None]:
    try:
        text = stderr_file.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return "", f"unable to read stderr log {stderr_file.name}: {exc}"
    return _tail_lines(text, count=count), None


def _terminate_process_tree(proc: subprocess.Popen[bytes]) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            shell=False,
            check=False,
        )
        with contextlib.suppress(OSError):
            proc.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=5)
        return

    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError:
        with contextlib.suppress(OSError):
            proc.kill()

    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=5)

    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        try:
            os.killpg(proc.pid, 0)
        except (ProcessLookupError, PermissionError):
            break
        time.sleep(0.01)


def _venv_python_path(venv_dir: Path) -> str:
    rel = Path("Scripts/python.exe") if os.name == "nt" else Path("bin/python")
    # Preserve the venv symlink path without resolving it to the base interpreter.
    return os.path.abspath(str(venv_dir / rel))


def _git_commit_sha(checkout_dir: Path) -> str | None:
    if not (checkout_dir / ".git").exists():
        return None
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(checkout_dir),
        capture_output=True,
        text=True,
        shell=False,
        check=False,
    )
    if proc.returncode != 0:
        return None
    sha = proc.stdout.strip()
    return sha or None


def _clone_slug(repo: str, ref: str) -> str:
    safe_repo = re.sub(r"[^A-Za-z0-9_.-]+", "_", repo)
    suffix = hashlib.sha256(f"{repo}@{ref}".encode()).hexdigest()[:12]
    return f"{safe_repo}-{suffix}"


def _expand_args(
    args: Sequence[str],
    *,
    out_dir: Path,
    checkout_dir: Path,
    step_out_dirs: Mapping[str, Path],
) -> list[str]:
    out_str = str(out_dir.resolve())
    checkout_str = str(checkout_dir.resolve())

    def _replace(match: re.Match[str]) -> str:
        token = match.group(1)
        if token == "out":
            return out_str
        if token == "checkout":
            return checkout_str
        if token.startswith("step:"):
            ref_id = token[len("step:") :]
            return str(step_out_dirs[ref_id].resolve())
        return match.group(0)

    return [_PLACEHOLDER_RE.sub(_replace, arg) for arg in args]


def _make_step_record(
    step: Mapping[str, Any],
    *,
    commit: str | None = None,
    argv: list[str] | None = None,
    exit_code: int | None = None,
    duration_seconds: float | None = None,
    status: str = "not_run",
    failed_at: str | None = None,
    stdout: str | None = None,
    stderr: str | None = None,
    inputs: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    return {
        "id": step["id"],
        "repo": step["repo"],
        "ref": step["ref"],
        "commit": commit,
        "module": step["module"],
        "argv": argv,
        "exit_code": exit_code,
        "duration_seconds": duration_seconds,
        "status": status,
        "failed_at": failed_at,
        "stdout": stdout,
        "stderr": stderr,
        "inputs": list(inputs) if inputs is not None else [],
    }


_RUN_LOCK_NAME = ".recipe-run.lock"


def _check_out_dir_empty(out_dir: Path) -> str | None:
    if out_dir.exists():
        if not out_dir.is_dir():
            return f"--out path exists and is not a directory: {out_dir}"
        if any(out_dir.iterdir()):
            return f"--out directory must be absent or empty: {out_dir}"
    return None


def _claim_out_dir(out_dir: Path) -> tuple[Path, Path]:
    """Create (if needed) and exclusively claim an empty --out directory.

    Returns (resolved_out_dir, lock_path). Raises ValueError if out_dir cannot
    be created, is not a directory, is already claimed by another invocation,
    or contains any pre-existing entries.
    """
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        resolved_out = out_dir.resolve()
    except OSError as exc:
        raise ValueError(f"cannot create --out directory {out_dir}: {exc}") from exc

    lock_path = resolved_out / _RUN_LOCK_NAME
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    try:
        fd = os.open(lock_path, flags, 0o600)
    except FileExistsError as exc:
        raise ValueError(f"--out directory is already in use or non-empty: {resolved_out}") from exc
    except OSError as exc:
        raise ValueError(f"cannot claim --out directory {resolved_out}: {exc}") from exc

    try:
        lock_handle = os.fdopen(fd, "w", encoding="utf-8")
    except BaseException:
        with contextlib.suppress(OSError):
            os.close(fd)
        with contextlib.suppress(OSError):
            lock_path.unlink()
        raise

    try:
        with lock_handle:
            lock_handle.write(f"pid={os.getpid()}\n")
        for entry in resolved_out.iterdir():
            if entry.name != _RUN_LOCK_NAME:
                raise ValueError(f"--out directory must be absent or empty: {resolved_out}")
    except OSError as exc:
        with contextlib.suppress(OSError):
            lock_path.unlink()
        raise ValueError(f"cannot claim --out directory {resolved_out}: {exc}") from exc
    except BaseException:
        with contextlib.suppress(OSError):
            lock_path.unlink()
        raise

    return resolved_out, lock_path


def run_recipe(
    recipe_path: Path | str,
    out_dir: Path | str,
    *,
    work_dir: Path | str | None = None,
    checkouts: Mapping[str, Path | str] | None = None,
    pythons: Mapping[str, Path | str] | None = None,
) -> tuple[int, dict[str, Any]]:
    """Execute a validated recipe/v1 file and write DIR/recipe-run.json.

    Raises RecipeError if the recipe is invalid, or ValueError if out_dir is not
    absent/empty. Returns (exit_code, run_record).
    """
    recipe_file = Path(recipe_path)
    recipe, recipe_sha256 = _load_recipe_with_sha256(recipe_file)

    out_path = Path(out_dir)
    out_error = _check_out_dir_empty(out_path)
    if out_error is not None:
        raise ValueError(out_error)

    temp_work: tempfile.TemporaryDirectory[str] | None = None
    if work_dir is None:
        temp_work = tempfile.TemporaryDirectory(prefix="run-recipe-")
        active_work_dir = Path(temp_work.name).resolve()
        run_work_dir = active_work_dir
    else:
        work_path = Path(work_dir)
        resolved_out = out_path.resolve()
        resolved_work = work_path.resolve()
        if resolved_work == resolved_out or resolved_out in resolved_work.parents:
            raise ValueError("--work directory must not be inside or equal to --out directory")
        if work_path.exists() and not work_path.is_dir():
            raise ValueError(f"--work path exists and is not a directory: {work_path}")
        try:
            work_path.mkdir(parents=True, exist_ok=True)
            active_work_dir = work_path.resolve()
            run_work_dir = Path(tempfile.mkdtemp(prefix="run-", dir=active_work_dir)).resolve()
        except OSError as exc:
            raise ValueError(f"cannot prepare --work directory {work_path}: {exc}") from exc

    started_at = _utc_now_iso()

    try:
        out_path, lock_path = _claim_out_dir(out_path)
    except BaseException:
        if temp_work is not None:
            temp_work.cleanup()
        else:
            with contextlib.suppress(OSError):
                run_work_dir.rmdir()
        raise

    try:
        checkout_overrides: dict[str, Path] = {
            repo: Path(path).resolve() for repo, path in (checkouts or {}).items()
        }
        python_overrides: dict[str, str] = {
            # Keep interpreter paths un-resolved so venv symlinks remain active.
            repo: os.path.abspath(str(path))
            for repo, path in (pythons or {}).items()
        }

        clones: dict[tuple[str, str], Path] = {}
        step_out_dirs: dict[str, Path] = {}
        step_records: list[dict[str, Any]] = []
        first_failure: dict[str, str] | None = None

        for step in recipe["steps"]:
            if first_failure is not None:
                step_records.append(_make_step_record(step, status="not_run"))
                continue

            step_id: str = step["id"]
            repo: str = step["repo"]
            ref: str = step["ref"]
            extras: list[str] = step["extras"]
            module: str = step["module"]
            timeout_seconds: int = step.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)

            commit: str | None = None
            verified_inputs: list[dict[str, str]] = []

            # (1) Checkout
            if repo in checkout_overrides:
                checkout_dir = checkout_overrides[repo]
                if not checkout_dir.is_dir():
                    detail = f"checkout override directory does not exist: {checkout_dir}"
                    first_failure = {
                        "step": step_id,
                        "at": "prepare",
                        "detail": detail,
                    }
                    step_records.append(
                        _make_step_record(step, status="failed", failed_at="prepare")
                    )
                    continue
            else:
                clone_key = (repo, ref)
                if clone_key in clones:
                    checkout_dir = clones[clone_key]
                else:
                    clone_root = run_work_dir / "checkouts"
                    clone_root.mkdir(parents=True, exist_ok=True)
                    checkout_dir = clone_root / _clone_slug(repo, ref)
                    clone_cmd = [
                        "git",
                        "clone",
                        "--depth",
                        "1",
                        "--branch",
                        ref,
                        f"https://github.com/{repo}.git",
                        str(checkout_dir),
                    ]
                    try:
                        proc = subprocess.run(
                            clone_cmd,
                            capture_output=True,
                            text=True,
                            shell=False,
                            timeout=timeout_seconds,
                            check=False,
                        )
                    except (OSError, subprocess.TimeoutExpired) as exc:
                        first_failure = {
                            "step": step_id,
                            "at": "prepare",
                            "detail": f"git clone failed: {exc}",
                        }
                        step_records.append(
                            _make_step_record(step, status="failed", failed_at="prepare")
                        )
                        continue
                    if proc.returncode != 0:
                        tail = _tail_lines(proc.stderr or proc.stdout)
                        detail = f"git clone exited {proc.returncode}"
                        if tail:
                            detail = f"{detail}\n{tail}"
                        first_failure = {
                            "step": step_id,
                            "at": "prepare",
                            "detail": detail,
                        }
                        step_records.append(
                            _make_step_record(step, status="failed", failed_at="prepare")
                        )
                        continue
                    clones[clone_key] = checkout_dir

            commit = _git_commit_sha(checkout_dir)

            # (2) Interpreter
            if repo in python_overrides:
                interpreter = python_overrides[repo]
                if not os.path.isfile(interpreter):
                    first_failure = {
                        "step": step_id,
                        "at": "prepare",
                        "detail": f"python override executable does not exist: {interpreter}",
                    }
                    step_records.append(
                        _make_step_record(step, commit=commit, status="failed", failed_at="prepare")
                    )
                    continue
            else:
                venv_dir = run_work_dir / "venvs" / step_id
                venv_dir.parent.mkdir(parents=True, exist_ok=True)
                try:
                    venv_proc = subprocess.run(
                        [sys.executable, "-m", "venv", "--clear", str(venv_dir)],
                        capture_output=True,
                        text=True,
                        shell=False,
                        timeout=timeout_seconds,
                        check=False,
                    )
                except (OSError, subprocess.TimeoutExpired) as exc:
                    first_failure = {
                        "step": step_id,
                        "at": "prepare",
                        "detail": f"venv creation failed: {exc}",
                    }
                    step_records.append(
                        _make_step_record(step, commit=commit, status="failed", failed_at="prepare")
                    )
                    continue
                if venv_proc.returncode != 0:
                    tail = _tail_lines(venv_proc.stderr or venv_proc.stdout)
                    detail = f"venv creation exited {venv_proc.returncode}"
                    if tail:
                        detail = f"{detail}\n{tail}"
                    first_failure = {
                        "step": step_id,
                        "at": "prepare",
                        "detail": detail,
                    }
                    step_records.append(
                        _make_step_record(step, commit=commit, status="failed", failed_at="prepare")
                    )
                    continue

                interpreter = _venv_python_path(venv_dir)
                install_target = (
                    f"{checkout_dir}[{','.join(extras)}]" if extras else str(checkout_dir)
                )
                try:
                    pip_proc = subprocess.run(
                        [interpreter, "-m", "pip", "install", "-e", install_target],
                        capture_output=True,
                        text=True,
                        shell=False,
                        timeout=timeout_seconds,
                        check=False,
                    )
                except (OSError, subprocess.TimeoutExpired) as exc:
                    first_failure = {
                        "step": step_id,
                        "at": "prepare",
                        "detail": f"pip install failed: {exc}",
                    }
                    step_records.append(
                        _make_step_record(step, commit=commit, status="failed", failed_at="prepare")
                    )
                    continue
                if pip_proc.returncode != 0:
                    tail = _tail_lines(pip_proc.stderr or pip_proc.stdout)
                    detail = f"pip install exited {pip_proc.returncode}"
                    if tail:
                        detail = f"{detail}\n{tail}"
                    first_failure = {
                        "step": step_id,
                        "at": "prepare",
                        "detail": detail,
                    }
                    step_records.append(
                        _make_step_record(step, commit=commit, status="failed", failed_at="prepare")
                    )
                    continue

            # (3) Inputs
            checkout_root = checkout_dir.resolve()
            inputs_ok = True
            for rel_input in step["inputs"]:
                candidate = (checkout_root / rel_input).resolve()
                try:
                    candidate.relative_to(checkout_root)
                except ValueError:
                    inputs_ok = False
                    first_failure = {
                        "step": step_id,
                        "at": "inputs",
                        "detail": f"input path escapes checkout: {rel_input}",
                    }
                    break
                try:
                    is_input_file = candidate.is_file()
                except OSError as exc:
                    inputs_ok = False
                    first_failure = {
                        "step": step_id,
                        "at": "inputs",
                        "detail": f"unreadable input file {rel_input}: {exc}",
                    }
                    break
                if not is_input_file:
                    inputs_ok = False
                    first_failure = {
                        "step": step_id,
                        "at": "inputs",
                        "detail": f"missing input file: {rel_input}",
                    }
                    break
                try:
                    digest = _sha256_file(candidate)
                except OSError as exc:
                    inputs_ok = False
                    first_failure = {
                        "step": step_id,
                        "at": "inputs",
                        "detail": f"unreadable input file {rel_input}: {exc}",
                    }
                    break
                verified_inputs.append({"path": rel_input, "sha256": digest})

            if not inputs_ok:
                step_records.append(
                    _make_step_record(
                        step,
                        commit=commit,
                        status="failed",
                        failed_at="inputs",
                        inputs=verified_inputs,
                    )
                )
                continue

            # (4) Run
            step_out_dir = (out_path / "steps" / step_id).resolve()
            step_out_dir.mkdir(parents=True, exist_ok=True)
            step_out_dirs[step_id] = step_out_dir

            expanded_args = _expand_args(
                step["args"],
                out_dir=step_out_dir,
                checkout_dir=checkout_root,
                step_out_dirs=step_out_dirs,
            )
            argv = [interpreter, "-m", module, *expanded_args]

            logs_dir = out_path / "logs"
            logs_dir.mkdir(parents=True, exist_ok=True)
            stdout_rel = f"logs/{step_id}.stdout.txt"
            stderr_rel = f"logs/{step_id}.stderr.txt"
            stdout_file = out_path / stdout_rel
            stderr_file = out_path / stderr_rel

            run_start = time.monotonic()
            exit_code: int | None = None
            run_error_detail: str | None = None

            try:
                with (
                    stdout_file.open("wb") as stdout_handle,
                    stderr_file.open("wb") as stderr_handle,
                ):
                    popen_kwargs: dict[str, Any] = {
                        "cwd": str(checkout_root),
                        "stdout": stdout_handle,
                        "stderr": stderr_handle,
                        "shell": False,
                    }
                    if os.name == "nt":
                        popen_kwargs["creationflags"] = getattr(
                            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
                        )
                    else:
                        popen_kwargs["start_new_session"] = True
                    run_proc = subprocess.Popen(argv, **popen_kwargs)
                    try:
                        exit_code = run_proc.wait(timeout=timeout_seconds)
                    except subprocess.TimeoutExpired:
                        _terminate_process_tree(run_proc)
                        raise
                    except BaseException:
                        if run_proc.poll() is None:
                            _terminate_process_tree(run_proc)
                        raise
            except subprocess.TimeoutExpired:
                stderr_tail, stderr_read_err = _read_stderr_tail(stderr_file, count=20)
                run_error_detail = f"step timed out after {timeout_seconds}s"
                if stderr_tail:
                    run_error_detail = f"{run_error_detail}\n{stderr_tail}"
                elif stderr_read_err:
                    run_error_detail = f"{run_error_detail}\n({stderr_read_err})"
            except OSError as exc:
                run_error_detail = f"failed to launch step: {exc}"

            duration_seconds = round(time.monotonic() - run_start, 3)

            if run_error_detail is not None:
                first_failure = {
                    "step": step_id,
                    "at": "run",
                    "detail": run_error_detail,
                }
                step_records.append(
                    _make_step_record(
                        step,
                        commit=commit,
                        argv=argv,
                        exit_code=exit_code,
                        duration_seconds=duration_seconds,
                        status="failed",
                        failed_at="run",
                        stdout=stdout_rel,
                        stderr=stderr_rel,
                        inputs=verified_inputs,
                    )
                )
                continue

            if exit_code != 0:
                stderr_tail, stderr_read_err = _read_stderr_tail(stderr_file, count=20)
                detail = f"step exited with code {exit_code}"
                if stderr_tail:
                    detail = f"{detail}\n{stderr_tail}"
                elif stderr_read_err:
                    detail = f"{detail}\n({stderr_read_err})"
                first_failure = {
                    "step": step_id,
                    "at": "run",
                    "detail": detail,
                }
                step_records.append(
                    _make_step_record(
                        step,
                        commit=commit,
                        argv=argv,
                        exit_code=exit_code,
                        duration_seconds=duration_seconds,
                        status="failed",
                        failed_at="run",
                        stdout=stdout_rel,
                        stderr=stderr_rel,
                        inputs=verified_inputs,
                    )
                )
                continue

            step_records.append(
                _make_step_record(
                    step,
                    commit=commit,
                    argv=argv,
                    exit_code=0,
                    duration_seconds=duration_seconds,
                    status="passed",
                    failed_at=None,
                    stdout=stdout_rel,
                    stderr=stderr_rel,
                    inputs=verified_inputs,
                )
            )

        # Evaluate expectations only when every step passed.
        expect_records: list[dict[str, Any]] = []
        if first_failure is not None:
            for entry in recipe["expect"]:
                expect_records.append({**entry, "ok": None})
        else:
            for entry in recipe["expect"]:
                exp_step = entry["step"]
                detail_msg = ""
                ok = False
                if "file" in entry:
                    rel_file = entry["file"]
                    needle = entry["contains"]
                    step_dir = (out_path / "steps" / exp_step).resolve()
                    target = (step_dir / rel_file).resolve()
                    try:
                        target.relative_to(step_dir)
                        within_step = True
                    except ValueError:
                        within_step = False
                    if not within_step:
                        detail_msg = f"expected file escapes step output directory: {rel_file}"
                    else:
                        try:
                            target_is_file = target.is_file()
                        except OSError as exc:
                            detail_msg = f"unable to read steps/{exp_step}/{rel_file}: {exc}"
                        else:
                            if not target_is_file:
                                detail_msg = f"expected file missing: steps/{exp_step}/{rel_file}"
                            else:
                                try:
                                    content = target.read_text(encoding="utf-8", errors="replace")
                                except OSError as exc:
                                    detail_msg = (
                                        f"unable to read steps/{exp_step}/{rel_file}: {exc}"
                                    )
                                else:
                                    ok = needle in content
                                    if not ok:
                                        detail_msg = (
                                            f"steps/{exp_step}/{rel_file} did not contain "
                                            f"{needle!r}"
                                        )
                else:
                    needle = entry["stdout_contains"]
                    stdout_log = out_path / "logs" / f"{exp_step}.stdout.txt"
                    try:
                        log_is_file = stdout_log.is_file()
                    except OSError as exc:
                        detail_msg = f"unable to read logs/{exp_step}.stdout.txt: {exc}"
                    else:
                        if not log_is_file:
                            detail_msg = f"stdout log missing: logs/{exp_step}.stdout.txt"
                        else:
                            try:
                                content = stdout_log.read_text(encoding="utf-8", errors="replace")
                            except OSError as exc:
                                detail_msg = f"unable to read logs/{exp_step}.stdout.txt: {exc}"
                            else:
                                ok = needle in content
                                if not ok:
                                    detail_msg = (
                                        f"logs/{exp_step}.stdout.txt did not contain {needle!r}"
                                    )

                expect_records.append({**entry, "ok": ok})
                if not ok and first_failure is None:
                    first_failure = {
                        "step": exp_step,
                        "at": "expect",
                        "detail": detail_msg,
                    }

        status = "passed" if first_failure is None else "failed"
        finished_at = _utc_now_iso()

        run_record: dict[str, Any] = {
            "schema_version": RUN_SCHEMA_VERSION,
            "recipe_id": recipe["id"],
            "recipe_sha256": recipe_sha256,
            "started_at": started_at,
            "finished_at": finished_at,
            "status": status,
            "first_failure": first_failure,
            "steps": step_records,
            "expect": expect_records,
        }

        record_path = out_path / "recipe-run.json"
        record_path.write_text(json.dumps(run_record, indent=2) + "\n", encoding="utf-8")
        return (0 if status == "passed" else 1), run_record
    finally:
        with contextlib.suppress(OSError):
            lock_path.unlink()
        if temp_work is not None:
            temp_work.cleanup()


def _parse_repo_override(raw: str, flag_name: str) -> tuple[str, str]:
    repo, sep, value = raw.partition("=")
    if not sep or not _is_valid_repo(repo) or not value or "\x00" in value:
        raise ValueError(f"invalid {flag_name} value {raw!r}: expected OWNER/NAME=PATH")
    return repo, value


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_recipe.py",
        description="Validate and run recipe/v1 multi-repository interoperability recipes.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate one or more recipe files and exit without running them.",
    )
    parser.add_argument(
        "recipes",
        nargs="+",
        help="Recipe JSON path (or paths when --check is set).",
    )
    parser.add_argument(
        "--out",
        help="Output directory for recipe run (must be absent or empty).",
    )
    parser.add_argument(
        "--work",
        help="Working directory for clones and per-step virtual environments.",
    )
    parser.add_argument(
        "--checkout",
        action="append",
        default=[],
        metavar="OWNER/NAME=DIR",
        help="Use a local checkout directory instead of cloning OWNER/NAME.",
    )
    parser.add_argument(
        "--python",
        action="append",
        default=[],
        metavar="OWNER/NAME=PATH",
        help="Use an existing Python interpreter path instead of creating a venv.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    try:
        ns = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else 2

    if ns.check:
        if ns.out or ns.work or ns.checkout or ns.python:
            print(
                "error: --check cannot be combined with --out, --work, --checkout, or --python",
                file=sys.stderr,
            )
            return 2
        has_error = False
        for recipe_arg in ns.recipes:
            try:
                load_recipe(recipe_arg)
            except RecipeError as exc:
                has_error = True
                for problem in exc.problems:
                    print(f"{recipe_arg}: {problem}", file=sys.stderr)
        return 2 if has_error else 0

    if len(ns.recipes) != 1:
        print(
            "error: exactly one RECIPE argument is required when running a recipe",
            file=sys.stderr,
        )
        return 2
    if not ns.out:
        print("error: --out DIR is required when running a recipe", file=sys.stderr)
        return 2

    try:
        checkouts = dict(_parse_repo_override(item, "--checkout") for item in ns.checkout)
        pythons = dict(_parse_repo_override(item, "--python") for item in ns.python)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    try:
        exit_code, _ = run_recipe(
            ns.recipes[0],
            ns.out,
            work_dir=ns.work,
            checkouts=checkouts,
            pythons=pythons,
        )
    except RecipeError as exc:
        for problem in exc.problems:
            print(f"{ns.recipes[0]}: {problem}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
