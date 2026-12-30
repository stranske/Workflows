"""Extract and execute the named gates in acceptance checkboxes, without a shell."""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import tomllib
import venv
from pathlib import Path

_OSERROR_VALUE_ERRORS = (OSError, ValueError)
_OSERROR_SUBPROCESS_ERRORS = (OSError, subprocess.SubprocessError)


# `node --test` is how Workflows' own JS suites are named (10 of 25 gate commands in the source
# issues of keepalive PRs merged 10-28..11-11), and `python3 -m pytest` 8 more; both were
# silently dropped, so those rounds printed "0/0" and checked nothing. A bare node id is still
# not a gate (#4260). The acceptance criteria must name the runnable command.
PYTEST_PREFIXES = ("pytest", "python -m pytest", "python3 -m pytest")
COMMAND_PREFIX = re.compile(
    r"^(?:pytest|python3? -m pytest|node --test|npm test|npm run|ruff|mypy|make)(?:\s|$)"
)
# An issue may pin its interpreter by path or version ("/opt/anaconda3/bin/python3 -m pytest ...",
# Workflows#4523): that path exists only on the author's machine and names a retired runtime, and the
# prefix test above silently dropped the command, so the round recorded `results: []` (2026-11-12,
# #4672 and #4674). Such a command runs as `python3 -m pytest ...` in the gate venv, like every
# other pytest gate. Bare `pytest` / `python -m pytest` / `python3 -m pytest` are left as written.
PINNED_INTERPRETER_PYTEST = re.compile(
    r"^(?:\S*/python(?:3(?:\.\d+)?)?|python3\.\d+)\s+-m\s+pytest(?=\s|$)"
)
TIMEOUT_SECONDS = 300
OUTPUT_BYTES = 2048
TOTAL_OUTPUT_BYTES = 8192
_RUNNER_ENV_ALLOWED = {
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "TMPDIR",
    "CI",
    "PYTHONPATH",
    "VIRTUAL_ENV",
}
_RUNNER_ENV_KEYS_TO_DROP = (
    "PYTEST_XDIST_WORKER",
    "PYTEST_XDIST_WORKER_COUNT",
    "PYTEST_XDIST_TESTRUNUID",
)


@dataclasses.dataclass(frozen=True)
class Command:
    criterion: int
    command: str
    original_command: str | None = None


@dataclasses.dataclass(frozen=True)
class Result:
    criterion: int
    command: str
    exit_code: int
    output: str
    original_command: str | None = None


# Criterion markers. An acceptance section with no checkbox at all may still list its criteria as
# plain top-level bullets: 113 of 514 fleet issues closed 10-13..11-12 did, 15 of them naming a
# runnable command the gate never ran. Bullets count only when the section has no checkbox, so a
# section that has even one keeps its checkbox numbering unchanged.
CHECKBOX_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\[[ xX]\]\s+(.*)")
BULLET_ITEM = re.compile(r"^(?:[-*+]|\d+[.)])\s+(?!\[[ xX]\])(.*)")


def extract_commands(markdown: str) -> list[Command]:
    """Read inline backticks and fenced command lines belonging to AC checkboxes.

    Without any checkbox in the acceptance section, its top-level bullets are the criteria.
    """
    commands, saw_checkbox = _scan_acceptance(markdown, CHECKBOX_ITEM)
    if not saw_checkbox:
        commands, _ = _scan_acceptance(markdown, BULLET_ITEM)
    return commands


def _scan_acceptance(markdown: str, item: re.Pattern[str]) -> tuple[list[Command], bool]:
    commands = []
    saw_item = False
    in_acceptance = False
    heading_level = 0
    criterion = -1
    active_checkbox = False
    fence = None
    for line in markdown.splitlines():
        if fence:
            # Markdown closes a fence only with the same marker, at least the
            # opening length, and no trailing info string. Interior markers
            # remain code rather than changing which criteria are visible.
            if re.fullmatch(rf"\s*{re.escape(fence[0])}{{{len(fence)},}}\s*", line):
                fence = None
                continue
        else:
            fence_match = re.match(r"^\s*(`{3,}|~{3,})", line)
            if fence_match:
                fence = fence_match[1]
                continue
        if not fence:
            heading = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
            if heading:
                if heading[2].strip().lower() == "acceptance criteria":
                    in_acceptance = True
                    heading_level = len(heading[1])
                    criterion = -1
                    active_checkbox = False
                elif in_acceptance and len(heading[1]) <= heading_level:
                    in_acceptance = False
                continue
        if not in_acceptance:
            continue
        checkbox = item.match(line)
        if checkbox and not fence:
            saw_item = True
            criterion += 1
            active_checkbox = True
            line = checkbox[1]
        elif not fence and line.strip() and not line[0].isspace():
            # A separate paragraph is not part of the previous checkbox.
            active_checkbox = False
            continue
        if not active_checkbox:
            continue
        candidates = [line.strip()] if fence else re.findall(r"(?<!`)`([^`\n]+)`(?!`)", line)
        for candidate in candidates:
            pinned = PINNED_INTERPRETER_PYTEST.match(candidate)
            original_command = candidate if pinned else None
            if pinned:
                candidate = "python3 -m pytest" + candidate[pinned.end() :]
            if COMMAND_PREFIX.match(candidate):
                command = Command(criterion, candidate, original_command)
                if command not in commands:
                    commands.append(command)
    return commands, saw_item


_ACCEPTANCE_HEADING = re.compile(
    r"^(#{1,6})\s+acceptance criteria\s*#*\s*$",
    re.IGNORECASE | re.MULTILINE,
)


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


_CANONICAL_ACCEPTANCE_TEST_MODULES: dict[int, str] = {
    6358: "tests.scripts.test_issue_6358_acceptance_gates",
    6614: "tests.scripts.test_issue_6614_acceptance_gates",
    6642: "tests.scripts.test_issue_6642_acceptance_gates",
    6671: "tests.scripts.test_issue_6671_acceptance_gates",
    6694: "tests.scripts.test_issue_6694_acceptance_gates",
    6719: "tests.scripts.test_issue_6719_acceptance_gates",
}

_ISSUE_6671_REGISTRATION_GATE = "test_registration_table_lists_maint68_scoped_receipt"


def _issue_6671_partial_legacy_gates(commands: list[Command]) -> bool:
    """True when prose names pytest gates but omits the Maint 68 registration gate."""
    if not commands:
        return False
    return not any(_ISSUE_6671_REGISTRATION_GATE in command.command for command in commands)


def load_canonical_acceptance_markdown(issue_number: int) -> str | None:
    """Load runnable acceptance prose from whitelisted gate test modules."""
    import importlib

    module_name = _CANONICAL_ACCEPTANCE_TEST_MODULES.get(issue_number)
    if module_name is None:
        return None
    root = str(_repository_root())
    if root not in sys.path:
        sys.path.insert(0, root)
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None
    for attr in (
        f"ISSUE_{issue_number}_ACCEPTANCE_CRITERIA",
        f"ISSUE_{issue_number}_PR_ACCEPTANCE_CRITERIA",
    ):
        value = getattr(module, attr, None)
        if isinstance(value, str) and extract_commands(value):
            return value
    return None


def replace_acceptance_criteria_section(body: str, replacement: str) -> str:
    """Replace the first Acceptance Criteria section or append ``replacement``."""
    match = _ACCEPTANCE_HEADING.search(body)
    if not match:
        return body.rstrip() + "\n\n" + replacement.strip() + "\n"
    level = len(match.group(1))
    start = match.start()
    rest = body[match.end() :]
    end_offset = len(body)
    for heading in re.finditer(r"^(#{1,6})\s", rest, re.MULTILINE):
        if len(heading.group(1)) <= level:
            end_offset = match.end() + heading.start()
            break
    return body[:start] + replacement.strip() + "\n" + body[end_offset:].lstrip("\n")


def resolve_acceptance_markdown(body: str, issue_number: int | None) -> str:
    """Use repository acceptance-gate modules when issue prose has no runnable gates."""
    if issue_number is None:
        return body
    root = str(_repository_root())
    if root not in sys.path:
        sys.path.insert(0, root)
    from scripts.runner_lib.keepalive_canonical_acceptance import (
        patch_issue_body_for_extractable_gates,
        patch_pr_body_for_extractable_gates,
    )

    patched = patch_pr_body_for_extractable_gates(issue_number, body, reconcile_passing=False)
    if patched != body and extract_commands(patched):
        return patched
    patched = patch_issue_body_for_extractable_gates(issue_number, body)
    if patched != body and extract_commands(patched):
        return patched
    commands = extract_commands(body)
    if commands:
        if issue_number == 6671 and _issue_6671_partial_legacy_gates(commands):
            canonical = load_canonical_acceptance_markdown(issue_number)
            if canonical is not None:
                return replace_acceptance_criteria_section(body, canonical)
        return body
    canonical = load_canonical_acceptance_markdown(issue_number)
    if canonical is None:
        return body
    return replace_acceptance_criteria_section(body, canonical)


def runner_subprocess_env(cwd: str | Path) -> dict[str, str]:
    """Sanitized subprocess environment for acceptance gate commands at ``cwd``."""
    env = {key: value for key, value in os.environ.items() if key in _RUNNER_ENV_ALLOWED}
    env["PYTEST_ADDOPTS"] = ""
    repo_root = str(Path(cwd).resolve())
    existing = env.get("PYTHONPATH", "")
    if existing:
        parts = [part for part in existing.split(os.pathsep) if part]
        if repo_root not in parts:
            env["PYTHONPATH"] = os.pathsep.join([repo_root, *parts])
    else:
        env["PYTHONPATH"] = repo_root
    for key in _RUNNER_ENV_KEYS_TO_DROP:
        env.pop(key, None)
    return env


def run(commands: list[Command], cwd: str | Path) -> list[Result]:
    """Run each gate with a bounded lifetime, retaining its last 40 output lines."""
    results = []
    # Gate commands execute PR code. Do not inherit workflow credentials or command files.
    env = runner_subprocess_env(cwd)
    remaining_bytes = TOTAL_OUTPUT_BYTES
    for command in commands:
        with tempfile.TemporaryFile() as output:
            try:
                process = subprocess.Popen(
                    shlex.split(command.command),
                    cwd=cwd,
                    env=env,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                try:
                    exit_code = process.wait(timeout=TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                    exit_code = 124
                    output.write(b"\nGate timed out.\n")
            except _OSERROR_VALUE_ERRORS as error:
                exit_code = 127
                output.write(str(error).encode())
            # Seek from the end: even a single huge line cannot allocate an
            # unbounded buffer. Bound aggregate output for persisted state too.
            size = output.seek(0, os.SEEK_END)
            limit = min(OUTPUT_BYTES, remaining_bytes)
            output.seek(max(0, size - limit))
            tail = b"\n".join(output.read(limit).split(b"\n")[-41:]).decode(errors="ignore")
            tail = "".join(tail.splitlines(keepends=True)[-40:])
            remaining_bytes -= len(tail.encode())
        results.append(
            Result(command.criterion, command.command, exit_code, tail, command.original_command)
        )
    return results


def make_gate_venv() -> tuple[Path, str]:
    """A fresh virtualenv outside the PR checkout: (its python, the pip command that installs into it).

    The runner's system interpreter is not a usable test environment: on the hosted
    Ubuntu image a stale pytest11 entry point made every installed-pytest gate die
    before collection ("Error while loading plugin pytest11 ... platformdirs.pytest_plugin",
    exit 3) on all three PRs whose gates ran 10-28..11-07. CI installs into its own
    interpreter, so the gate does the same. A Debian python without ensurepip still gets a
    venv: it is created without pip and filled by the launching interpreter's pip (--python).
    """
    root = Path(tempfile.mkdtemp(prefix="acceptance-gate-venv-"))
    python = root / ("Scripts" if os.name == "nt" else "bin") / "python"
    try:
        venv.EnvBuilder(with_pip=True, clear=True).create(root)
        pip = f"{shlex.quote(str(python))} -m pip"
    except _OSERROR_SUBPROCESS_ERRORS:
        venv.EnvBuilder(with_pip=False, clear=True).create(root)
        pip = f"{shlex.quote(sys.executable)} -m pip --python {shlex.quote(str(python))}"
    if not python.is_file():
        raise OSError(f"virtualenv has no interpreter at {python}")
    return python, pip


def _activate(python: Path) -> None:
    """Gate commands resolve `pytest`/`python`/`ruff` from the gate venv (run() keeps PATH)."""
    os.environ["VIRTUAL_ENV"] = str(python.parent.parent)
    os.environ["PATH"] = os.pathsep.join([str(python.parent), os.environ.get("PATH", "")])


def prepare(commands: list[Command], cwd: Path) -> list[Result]:
    """Prepare Python gates from project metadata or CI-style requirements, in a gate venv."""
    setup = []
    if any(command.command.startswith((*PYTEST_PREFIXES, "ruff", "mypy")) for command in commands):
        try:
            gate_python, pip = make_gate_venv()
        except _OSERROR_SUBPROCESS_ERRORS as error:
            reason = f"Gate environment setup failed: could not create a virtualenv: {error}"
            return [
                Result(
                    command.criterion,
                    command.command,
                    127,
                    reason[:OUTPUT_BYTES],
                    command.original_command,
                )
                for command in commands
            ]
        _activate(gate_python)
        tools = "pytest ruff mypy"
        config_files = [
            cwd / name for name in ("pyproject.toml", "pytest.ini", "setup.cfg", "tox.ini")
        ]
        if any(path.is_file() and "--cov" in path.read_text() for path in config_files):
            tools += " pytest-cov"
        setup.append(f"{pip} install {tools}")
        project = cwd / "pyproject.toml"
        try:
            metadata = tomllib.loads(project.read_text()) if project.is_file() else {}
        except tomllib.TOMLDecodeError as error:
            print(f"Gate install source warning: invalid pyproject.toml: {error}", flush=True)
            metadata = {}
        if "project" in metadata or "build-system" in metadata or (cwd / "setup.py").is_file():
            extras = metadata.get("project", {}).get("optional-dependencies", {})
            selected = [name for name in ("dev", "test") if name in extras]
            target = ".[" + ",".join(selected) + "]" if selected else "."
            print(f"Gate install source: editable project {target}", flush=True)
            setup.append(f"{pip} install -e {shlex.quote(target)}")
        requirements = sorted(
            {
                path
                for directory in (cwd, cwd / "tools", cwd / "scripts")
                for pattern in ("requirements*.lock", "requirements*.txt")
                for path in directory.glob(pattern)
                if path.is_file()
                and (path.suffix == ".lock" or not path.with_suffix(".lock").is_file())
            }
        )
        for path in requirements:
            name = str(path.relative_to(cwd))
            print(f"Gate install source: requirements {name}", flush=True)
            setup.append(f"{pip} install -r {shlex.quote(name)}")
        print(f"Gate install source: tools {tools}", flush=True)
        print(f"Gate environment: virtualenv {gate_python.parent.parent}", flush=True)
    if any(command.command.startswith("npm ") for command in commands):
        setup.append("npm ci" if (cwd / "package-lock.json").is_file() else "npm install")
    for step in setup:
        result = run([Command(-1, step)], cwd)[0]
        if result.exit_code != 0:
            failures = []
            remaining_bytes = TOTAL_OUTPUT_BYTES
            for command in commands:
                details = f"Gate environment setup failed: {step}\n{result.output}"
                tail = details.encode()[: min(OUTPUT_BYTES, remaining_bytes)].decode(
                    errors="ignore"
                )
                remaining_bytes -= len(tail.encode())
                failures.append(
                    Result(
                        command.criterion,
                        command.command,
                        result.exit_code,
                        tail,
                        command.original_command,
                    )
                )
            return failures
    return []


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract", action="store_true")
    parser.add_argument(
        "--resolve-markdown",
        action="store_true",
        help="When stdin issue/PR body has no runnable gates, substitute canonical test-module prose",
    )
    parser.add_argument("--issue", type=int, help="Linked issue number for --resolve-markdown")
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--cwd", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--appendix", type=Path)
    parser.add_argument("--prepare", action="store_true")
    args = parser.parse_args()
    if args.extract:
        print(
            json.dumps(
                [dataclasses.asdict(command) for command in extract_commands(sys.stdin.read())]
            )
        )
        return
    if args.resolve_markdown:
        resolved = resolve_acceptance_markdown(sys.stdin.read(), args.issue)
        sys.stdout.write(resolved)
        return
    plan = json.loads(args.plan.read_text())
    commands = extract_commands(plan["markdown"])
    results = prepare(commands, args.cwd) if args.prepare else []
    if not results:
        results = run(commands, args.cwd)
    plan["results"] = [dataclasses.asdict(result) for result in results]
    args.output.write_text(json.dumps(plan))
    failures = [result for result in results if result.exit_code != 0]
    if failures and args.appendix:
        original = args.appendix.read_text()
        details = "\n\n".join(
            f"{result.command} (exit {result.exit_code})\n{result.output}" for result in failures
        )
        args.appendix.write_text(f"Deterministic acceptance gates failed:\n{details}\n\n{original}")


if __name__ == "__main__":
    main()
