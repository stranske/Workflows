#!/usr/bin/env python3
"""Data-driven wave ordering and cross-repo producer pairing for Maint 52.

Reads paired producer/consumer declarations from a JSON config file (by default
``config/consumer_dev_pin_pairs.json``) so repository ordering and pin-mirror
locations live in data rather than code.

Subcommands:
  plan  Partition a repo list into ``primary_repos`` (producers + unpaired) and
        ``paired_repos`` (paired consumers) so producers are delivered first.
  pair  Verify whether a paired consumer's pinned producer revision co-resolves
        with the consumer's updated dev pins and lockfile. If not, check the
        producer's accepted default-branch HEAD:
          - When producer HEAD co-resolves, update the consumer's pinned env
            ref, add the new producer snapshot (preserving older snapshots), and
            update configured doc mirror lines that reference the workflow.
          - When producer HEAD still conflicts, leave the consumer tree
            untouched and exit with code 3 (EXIT_DEFERRED) so Maint 52 holds
            delivery until the producer PR lands and co-resolves.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import Any

SCHEMA = "workflows.consumer-dev-pin-pairs/v1"
DEFAULT_CONFIG = Path("config/consumer_dev_pin_pairs.json")
PYPROJECT_FILE = Path("pyproject.toml")
LOCKFILE_FILE = Path("requirements.lock")
EXIT_DEFERRED = 3

_REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$")
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ENV_REF_RE = re.compile(r"\$\{\{\s*env\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_INLINE_HASH_RE = re.compile(r"\s+--hash=\S+")

FetchFile = Callable[[str, str], str]
ResolveDefaultHead = Callable[[str], str]


@dataclass(frozen=True)
class DevPinPair:
    """One data-driven producer -> consumer dev-pin pairing contract."""

    producer_repo: str
    consumer_repo: str
    workflow_path: str
    pin_env_key: str
    snapshot_dir: str
    snapshot_filename: str = "pyproject.toml"
    doc_mirrors: tuple[str, ...] = ()


def _validate_repo_name(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _REPO_RE.fullmatch(value.strip()):
        raise ValueError(f"Invalid {field}: {value!r}")
    return value.strip()


def _validate_relative_path(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Invalid {field}: {value!r}")
    rel = value.strip()
    path = Path(rel)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"{field} must be a repository-local relative path: {rel!r}")
    return path.as_posix()


def load_pairs(config_path: Path) -> list[DevPinPair]:
    """Load and validate configured producer/consumer dev-pin pairs."""
    data = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Pair config must be a JSON object")
    if data.get("schema") != SCHEMA or data.get("version") != 1:
        raise ValueError(
            f"Unsupported pair config schema/version: {data.get('schema')!r} / {data.get('version')!r}"
        )
    raw_pairs = data.get("pairs")
    if not isinstance(raw_pairs, list):
        raise ValueError("Pair config 'pairs' must be a list")

    pairs: list[DevPinPair] = []
    producers: set[str] = set()
    consumers: set[str] = set()

    for idx, entry in enumerate(raw_pairs):
        if not isinstance(entry, dict):
            raise ValueError(f"pairs[{idx}] must be an object")
        producer_repo = _validate_repo_name(
            entry.get("producer_repo"), f"pairs[{idx}].producer_repo"
        )
        consumer_repo = _validate_repo_name(
            entry.get("consumer_repo"), f"pairs[{idx}].consumer_repo"
        )
        if producer_repo.casefold() == consumer_repo.casefold():
            raise ValueError(f"pairs[{idx}] cannot pair a repository with itself: {producer_repo}")
        workflow_path = _validate_relative_path(
            entry.get("workflow_path"), f"pairs[{idx}].workflow_path"
        )
        pin_env_key = entry.get("pin_env_key")
        if not isinstance(pin_env_key, str) or not _ENV_KEY_RE.fullmatch(pin_env_key):
            raise ValueError(f"Invalid pairs[{idx}].pin_env_key: {pin_env_key!r}")
        snapshot_dir = _validate_relative_path(
            entry.get("snapshot_dir"), f"pairs[{idx}].snapshot_dir"
        )
        snapshot_filename = _validate_relative_path(
            entry.get("snapshot_filename", "pyproject.toml"),
            f"pairs[{idx}].snapshot_filename",
        )
        if "/" in snapshot_filename:
            raise ValueError(
                f"pairs[{idx}].snapshot_filename must be a filename, got {snapshot_filename!r}"
            )
        raw_mirrors = entry.get("doc_mirrors", [])
        if not isinstance(raw_mirrors, list):
            raise ValueError(f"pairs[{idx}].doc_mirrors must be a list")
        doc_mirrors = tuple(
            _validate_relative_path(item, f"pairs[{idx}].doc_mirrors[{m_idx}]")
            for m_idx, item in enumerate(raw_mirrors)
        )

        producers.add(producer_repo.casefold())
        consumers.add(consumer_repo.casefold())
        pairs.append(
            DevPinPair(
                producer_repo=producer_repo,
                consumer_repo=consumer_repo,
                workflow_path=workflow_path,
                pin_env_key=pin_env_key,
                snapshot_dir=snapshot_dir,
                snapshot_filename=snapshot_filename,
                doc_mirrors=doc_mirrors,
            )
        )

    overlap = producers & consumers
    if overlap:
        raise ValueError(
            "Chained or cyclic producer/consumer pairs are not supported in a two-stage wave: "
            + ", ".join(sorted(overlap))
        )

    return pairs


def plan_wave(repos: list[str], pairs: list[DevPinPair]) -> dict[str, list[str]]:
    """Partition repos into primary (producers + unpaired) and paired consumer
    stages."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in repos:
        repo = _validate_repo_name(raw, "repo")
        key = repo.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(repo)

    paired_consumers = {pair.consumer_repo.casefold() for pair in pairs}
    primary = [repo for repo in cleaned if repo.casefold() not in paired_consumers]
    paired = [repo for repo in cleaned if repo.casefold() in paired_consumers]
    return {
        "primary_repos": primary,
        "paired_repos": paired,
        "ordered_repos": primary + paired,
    }


def _requirements_from_pyproject(pyproject_text: str) -> dict[str, list[Any]]:
    """Parse active base and dev requirements from pyproject.toml text."""
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name

    data = tomllib.loads(pyproject_text)
    project = data.get("project")
    if not isinstance(project, dict):
        return {}
    optional = project.get("optional-dependencies")
    dev_entries = optional.get("dev", []) if isinstance(optional, dict) else []
    requirements: dict[str, list[Requirement]] = {}
    for entries, extras in (
        (project.get("dependencies", []), ("", "dev")),
        (dev_entries, ("dev",)),
    ):
        if not isinstance(entries, list):
            continue
        for raw in entries:
            req = Requirement(raw)
            if req.marker is not None and not any(
                req.marker.evaluate(environment={"extra": extra}) for extra in extras
            ):
                continue
            requirements.setdefault(canonicalize_name(req.name), []).append(req)
    return requirements


def _exact_pin(req: Any) -> str | None:
    for spec in req.specifier:
        if spec.operator == "==" and not spec.version.endswith(".*"):
            return spec.version
    return None


def find_pin_conflicts(consumer_pyproject_text: str, producer_pyproject_text: str) -> list[str]:
    """Return one diagnostic per package whose exact pin the other project
    rejects."""
    consumer = _requirements_from_pyproject(consumer_pyproject_text)
    producer = _requirements_from_pyproject(producer_pyproject_text)
    conflicts: list[str] = []
    for name in sorted(consumer.keys() & producer.keys()):
        for consumer_req, producer_req in product(consumer[name], producer[name]):
            if any(
                (version := _exact_pin(pinned)) is not None
                and not other.specifier.contains(version, prereleases=True)
                for pinned, other in ((consumer_req, producer_req), (producer_req, consumer_req))
            ):
                conflicts.append(f"{name}: consumer '{consumer_req}' vs producer '{producer_req}'")
                break
    return conflicts


def _lock_requirements(lock_text: str) -> dict[str, list[Any]]:
    """Parse active constraints from a pip/uv requirements.lock (including
    hashed locks)."""
    from packaging.requirements import InvalidRequirement, Requirement
    from packaging.utils import canonicalize_name

    requirements: dict[str, list[Any]] = {}
    for raw_line in lock_text.splitlines():
        if not raw_line or raw_line[0].isspace():
            continue
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("-"):
            continue
        stripped = stripped.removesuffix("\\").strip()
        stripped = _INLINE_HASH_RE.sub("", stripped).strip()
        if not stripped:
            continue
        try:
            req = Requirement(stripped)
        except InvalidRequirement:
            continue
        if req.marker is not None and not req.marker.evaluate(environment={"extra": ""}):
            continue
        requirements.setdefault(canonicalize_name(req.name), []).append(req)
    return requirements


def find_lock_conflicts(lock_text: str, producer_pyproject_text: str) -> list[str]:
    """Return one diagnostic per locked constraint that the producer
    rejects."""
    locked = _lock_requirements(lock_text)
    producer = _requirements_from_pyproject(producer_pyproject_text)
    conflicts: list[str] = []
    for name in sorted(locked.keys() & producer.keys()):
        for lock_req, producer_req in product(locked[name], producer[name]):
            if (
                version := _exact_pin(lock_req)
            ) is not None and not producer_req.specifier.contains(version, prereleases=True):
                conflicts.append(
                    f"{name}: requirements.lock '{lock_req}' vs producer '{producer_req}'"
                )
                break
    return conflicts


def _env_has_key(env_block: Any, key: str) -> bool:
    if not isinstance(env_block, dict):
        return False
    target = key.casefold()
    return any(isinstance(k, str) and k.casefold() == target for k in env_block)


def read_pinned_ref(workflow_text: str, pair: DevPinPair) -> str:
    """Validate and return the top-level 40-hex commit SHA pinned for
    ``pair``."""
    import yaml

    workflow = yaml.safe_load(workflow_text)
    if not isinstance(workflow, dict):
        raise ValueError(f"{pair.workflow_path}: workflow must parse to a YAML mapping")

    top_env = workflow.get("env")
    if not isinstance(top_env, dict) or pair.pin_env_key not in top_env:
        raise ValueError(f"{pair.workflow_path}: missing top-level env.{pair.pin_env_key}")
    ref = str(top_env[pair.pin_env_key]).strip()
    if not _SHA_RE.fullmatch(ref):
        raise ValueError(
            f"{pair.workflow_path}: env.{pair.pin_env_key} must be a 40-hex SHA, got {ref!r}"
        )

    # Confirm the workflow actually uses the top-level env key to check out the
    # configured producer repo without being shadowed by a job or step env override.
    matched_checkout = False
    jobs = workflow.get("jobs")
    if isinstance(jobs, dict):
        for job in jobs.values():
            if not isinstance(job, dict):
                continue
            job_shadowed = _env_has_key(job.get("env"), pair.pin_env_key)
            steps = job.get("steps")
            if not isinstance(steps, list):
                continue
            for step in steps:
                if not isinstance(step, dict):
                    continue
                uses = str(step.get("uses", ""))
                if not uses.startswith("actions/checkout@"):
                    continue
                with_block = step.get("with")
                if not isinstance(with_block, dict):
                    continue
                repo = str(with_block.get("repository", "")).strip()
                ref_expr = str(with_block.get("ref", ""))
                if repo.casefold() != pair.producer_repo.casefold():
                    continue
                env_refs = _ENV_REF_RE.findall(ref_expr)
                if pair.pin_env_key not in env_refs:
                    continue
                if job_shadowed or _env_has_key(step.get("env"), pair.pin_env_key):
                    raise ValueError(
                        f"{pair.workflow_path}: env.{pair.pin_env_key} is shadowed by job/step env"
                    )
                matched_checkout = True

    if not matched_checkout:
        raise ValueError(
            f"{pair.workflow_path}: no unshadowed actions/checkout step for "
            f"{pair.producer_repo} referencing env.{pair.pin_env_key}"
        )
    return ref


def _ensure_repo_local(root: Path, relative: Path) -> Path:
    resolved_root = root.resolve()
    candidate = (resolved_root / relative).resolve()
    if not candidate.is_relative_to(resolved_root):
        raise ValueError(f"Write destination escapes repository root: {relative}")
    return candidate


def apply_paired_update(
    consumer_root: Path,
    pair: DevPinPair,
    old_ref: str,
    new_ref: str,
    producer_pyproject_text: str,
) -> list[str]:
    """Advance the pinned ref, write the new snapshot, and update doc
    mirrors."""
    if not _SHA_RE.fullmatch(new_ref):
        raise ValueError(f"{pair.producer_repo}: expected 40-hex commit SHA, got {new_ref!r}")

    workflow_rel = Path(pair.workflow_path)
    workflow_abs = _ensure_repo_local(consumer_root, workflow_rel)
    snapshot_rel = Path(pair.snapshot_dir) / new_ref / pair.snapshot_filename
    snapshot_abs = _ensure_repo_local(consumer_root, snapshot_rel)
    mirror_targets = [
        (Path(mirror), _ensure_repo_local(consumer_root, Path(mirror)))
        for mirror in pair.doc_mirrors
    ]

    touched: list[str] = []

    if new_ref != old_ref:
        pattern = re.compile(
            rf"^(\s*{re.escape(pair.pin_env_key)}:\s*['\"]?){old_ref}(['\"]?\s*(?:#.*)?)$",
            re.MULTILINE,
        )
        workflow_text = workflow_abs.read_text(encoding="utf-8")
        updated_workflow, count = pattern.subn(rf"\g<1>{new_ref}\g<2>", workflow_text)
        if count != 1:
            raise ValueError(
                f"{pair.workflow_path}: expected one top-level {pair.pin_env_key}: {old_ref} line"
            )
        workflow_abs.write_text(updated_workflow, encoding="utf-8")
        touched.append(workflow_rel.as_posix())

    snapshot_abs.parent.mkdir(parents=True, exist_ok=True)
    if (
        not snapshot_abs.exists()
        or snapshot_abs.read_text(encoding="utf-8") != producer_pyproject_text
    ):
        snapshot_abs.write_text(producer_pyproject_text, encoding="utf-8")
        touched.append(snapshot_rel.as_posix())

    if new_ref != old_ref:
        workflow_name = workflow_rel.name
        for mirror_rel, mirror_abs in mirror_targets:
            if not mirror_abs.is_file():
                continue
            lines = mirror_abs.read_text(encoding="utf-8").splitlines(keepends=True)
            updated_lines = [
                (
                    line.replace(old_ref, new_ref)
                    if old_ref in line and workflow_name in line
                    else line
                )
                for line in lines
            ]
            if updated_lines != lines:
                mirror_abs.write_text("".join(updated_lines), encoding="utf-8")
                touched.append(mirror_rel.as_posix())

    return touched


def pair_consumer(
    *,
    consumer_repo: str,
    consumer_root: Path,
    pairs: list[DevPinPair],
    fetch_file: FetchFile,
    resolve_default_head: ResolveDefaultHead,
    touched: list[str] | None = None,
) -> int:
    """Pair a consumer repository with its configured producer(s)."""
    touched_paths = [] if touched is None else touched
    matching = [p for p in pairs if p.consumer_repo.casefold() == consumer_repo.casefold()]
    if not matching:
        print(f"dev-pin pairing: no configured producer pair for {consumer_repo}; nothing to pair")
        return 0

    pyproject_path = consumer_root / PYPROJECT_FILE
    if not pyproject_path.is_file():
        print(f"dev-pin pairing: {consumer_repo} has no pyproject.toml; nothing to pair")
        return 0

    consumer_pyproject_text = pyproject_path.read_text(encoding="utf-8")
    lock_path = consumer_root / LOCKFILE_FILE
    lock_text = lock_path.read_text(encoding="utf-8") if lock_path.is_file() else ""

    deferred = 0
    plans: list[tuple[DevPinPair, str, str, str, list[str]]] = []

    for pair in matching:
        workflow_path = _ensure_repo_local(consumer_root, Path(pair.workflow_path))
        if not workflow_path.is_file():
            raise FileNotFoundError(
                f"{consumer_repo}: configured pair workflow not found: {pair.workflow_path}"
            )
        old_ref = read_pinned_ref(workflow_path.read_text(encoding="utf-8"), pair)
        label = f"{pair.producer_repo}@{old_ref[:12]} ({pair.pin_env_key})"

        pinned_pyproject = fetch_file(pair.producer_repo, old_ref)
        pin_conflicts = find_pin_conflicts(consumer_pyproject_text, pinned_pyproject)
        lock_conflicts = find_lock_conflicts(lock_text, pinned_pyproject) if lock_text else []
        old_snapshot = consumer_root / pair.snapshot_dir / old_ref / pair.snapshot_filename
        all_conflicts = [*pin_conflicts, *lock_conflicts]

        if not all_conflicts and old_snapshot.is_file():
            print(f"dev-pin pairing: {label} co-resolves; blocking=0")
            continue

        head_ref = resolve_default_head(pair.producer_repo).strip()
        if not _SHA_RE.fullmatch(head_ref):
            raise ValueError(
                f"{pair.producer_repo}: expected 40-hex default-branch HEAD SHA, got {head_ref!r}"
            )
        head_pyproject = (
            pinned_pyproject if head_ref == old_ref else fetch_file(pair.producer_repo, head_ref)
        )
        head_pin_conflicts = find_pin_conflicts(consumer_pyproject_text, head_pyproject)
        head_lock_conflicts = find_lock_conflicts(lock_text, head_pyproject) if lock_text else []
        head_conflicts = [*head_pin_conflicts, *head_lock_conflicts]
        if head_conflicts:
            deferred += 1
            reason = "; ".join(head_conflicts)
            if head_pin_conflicts:
                drain = (
                    f"Clears once {pair.producer_repo} merges its dev-tool sync PR onto its "
                    "default branch; rerun Maint 52 for this consumer with the same frozen "
                    "source_sha or wait for the scheduled catch-up wave."
                )
            else:
                drain = (
                    f"Producer default-branch HEAD {head_ref[:12]} matches dev-tool pins, "
                    f"but {consumer_repo}'s requirements.lock has a runtime lock conflict "
                    "outside Maint 52's managed dev tools; resolve the consumer lock first."
                )
            print(
                f"dev-pin pairing: DEFERRED {label}: blocking={len(head_conflicts)} pairable=0; "
                f"producer HEAD {head_ref[:12]} conflicts: {reason}. {drain}"
            )
            continue

        plans.append((pair, old_ref, head_ref, head_pyproject, all_conflicts))

    if deferred:
        return EXIT_DEFERRED

    seen = set(touched_paths)
    for pair, old_ref, head_ref, head_pyproject, prior_conflicts in plans:
        moved = apply_paired_update(consumer_root, pair, old_ref, head_ref, head_pyproject)
        for path in moved:
            if path not in seen:
                seen.add(path)
                touched_paths.append(path)
        detail = "; ".join(prior_conflicts) if prior_conflicts else "missing snapshot"
        print(
            f"dev-pin pairing: advanced {pair.producer_repo}@{old_ref[:12]} -> {head_ref[:12]} "
            f"({pair.pin_env_key}): blocking={len(prior_conflicts)} "
            f"pairable={len(prior_conflicts)} ({detail}); updated {', '.join(moved)}"
        )

    return 0


def _gh(*args: str) -> str:
    return subprocess.run(
        ["gh", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def gh_fetch_pyproject(repository: str, ref: str) -> str:
    """Fetch ``pyproject.toml`` from ``repository`` at immutable commit
    ``ref``."""
    return _gh(
        "api",
        "-H",
        "Accept: application/vnd.github.raw",
        f"repos/{repository}/contents/pyproject.toml?ref={ref}",
    )


def gh_resolve_default_head(repository: str) -> str:
    """Resolve the accepted default-branch HEAD commit SHA of
    ``repository``."""
    default_branch = _gh("api", f"repos/{repository}", "--jq", ".default_branch").strip()
    if not default_branch:
        raise ValueError(f"{repository}: could not determine default branch")
    return _gh("api", f"repos/{repository}/commits/{default_branch}", "--jq", ".sha").strip()


def _write_touched_manifest(path: Path | None, touched: list[str]) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    content = "\n".join(touched) + ("\n" if touched else "")
    path.write_text(content, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Plan and pair cross-repo dev-tool pin updates for Maint 52."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    plan_parser = subparsers.add_parser("plan", help="Partition repos into ordered wave stages")
    plan_parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    plan_parser.add_argument(
        "--repos",
        required=True,
        help="Comma-separated owner/repo list",
    )

    pair_parser = subparsers.add_parser(
        "pair",
        help="Align a consumer's pinned producer ref and snapshot when producer HEAD matches",
    )
    pair_parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    pair_parser.add_argument("--repo", required=True, help="Consumer owner/repo")
    pair_parser.add_argument("--consumer-root", type=Path, default=Path("."))
    pair_parser.add_argument("--touched-out", type=Path, default=None)

    args = parser.parse_args(argv)
    pairs = load_pairs(args.config)

    if args.command == "plan":
        raw_repos = [item.strip() for item in args.repos.split(",") if item.strip()]
        planned = plan_wave(raw_repos, pairs)
        print(json.dumps(planned))
        return 0

    touched: list[str] = []
    status = pair_consumer(
        consumer_repo=args.repo,
        consumer_root=args.consumer_root,
        pairs=pairs,
        fetch_file=gh_fetch_pyproject,
        resolve_default_head=gh_resolve_default_head,
        touched=touched,
    )
    _write_touched_manifest(args.touched_out, touched if status == 0 else [])
    return status


if __name__ == "__main__":
    sys.exit(main())
