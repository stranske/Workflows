#!/usr/bin/env python3
"""Pair a consumer's SHA-pinned cross-repo producer with a dev-tool pin wave.

Some consumers install a second repository (the "producer") at an exact commit in
``.github/workflows/cross-repo-smoke.yml`` and co-install both ``[dev]`` extras in
one interpreter (trip-planner pins Travel-Plan-Permission via ``TPP_PINNED_REF``).
When Maint 52 bumps an exact dev-tool pin in the consumer while the pinned producer
commit still carries the previous pin, pip fails with ``ResolutionImpossible`` and
the sync PR is red on arrival (stranske/trip-planner#2131, Workflows#5828).

Run in the consumer checkout after ``sync_dev_dependencies.py --apply``:

* no SHA-pinned producer, or the pinned commit already co-resolves -> no change;
* the producer's default-branch HEAD co-resolves -> advance the pinned ref to it,
  add a sibling of any ``tests/**/<old-sha>/pyproject.toml`` snapshot, and update
  docs lines that cite the old pin next to the workflow name;
* HEAD conflicts too -> exit 3 (deferred). The caller must not publish the wave for
  this consumer. The drain is the producer's own dev-tool sync merging, after which
  the next Maint 52 run pairs it; every run prints the blocking and pairable counts.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from itertools import product
from pathlib import Path

import yaml
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

WORKFLOW_FILE = Path(".github/workflows/cross-repo-smoke.yml")
PYPROJECT_FILE = Path("pyproject.toml")
LOCKFILE_FILE = Path("requirements.lock")
EXIT_DEFERRED = 3

_SHA = re.compile(r"[0-9a-f]{40}")
_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*")
_ENV_REF = re.compile(r"^\$\{\{\s*env\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}$")

Fetch = Callable[[str, str], str]
ResolveHead = Callable[[str], str]


@dataclass(frozen=True)
class PinnedProducer:
    env_key: str
    repository: str
    ref: str


def find_pinned_producers(workflow_text: str) -> list[PinnedProducer]:
    """Return checkouts of another repository at a top-level ``env`` commit SHA."""
    data = yaml.safe_load(workflow_text) or {}
    if not isinstance(data, dict):
        return []
    env = data.get("env")
    jobs = data.get("jobs")
    if not isinstance(env, dict) or not isinstance(jobs, dict):
        return []
    producers: dict[str, PinnedProducer] = {}
    for job in jobs.values():
        if not isinstance(job, dict):
            continue
        job_env = job.get("env")
        job_env_keys = {str(k).casefold() for k in job_env} if isinstance(job_env, dict) else set()
        steps = job.get("steps")
        if not isinstance(steps, list):
            continue
        for step in steps:
            if not isinstance(step, dict):
                continue
            if not str(step.get("uses", "")).startswith("actions/checkout@"):
                continue
            options = step.get("with") or {}
            if not isinstance(options, dict):
                continue
            repository = options.get("repository")
            match = _ENV_REF.match(str(options.get("ref", "")).strip())
            if (
                not isinstance(repository, str)
                or not _REPO.fullmatch(repository.strip())
                or not match
            ):
                continue
            env_key = match.group(1)
            step_env = step.get("env")
            step_env_keys = (
                {str(k).casefold() for k in step_env} if isinstance(step_env, dict) else set()
            )
            if env_key.casefold() in job_env_keys or env_key.casefold() in step_env_keys:
                continue
            ref = str(env.get(env_key, "")).strip()
            if _SHA.fullmatch(ref):
                producers[env_key] = PinnedProducer(env_key, repository.strip(), ref)
    return list(producers.values())


def _requirements(pyproject_text: str) -> dict[str, list[Requirement]]:
    """Base dependencies plus the ``dev`` extra, as the smoke job installs them."""
    project = tomllib.loads(pyproject_text).get("project", {})
    found: dict[str, list[Requirement]] = {}
    for entries, extras in (
        (project.get("dependencies", []), ("", "dev")),
        (project.get("optional-dependencies", {}).get("dev", []), ("dev",)),
    ):
        for req in map(Requirement, entries):
            if req.marker is not None and not any(
                req.marker.evaluate(environment={"extra": extra}) for extra in extras
            ):
                continue
            found.setdefault(canonicalize_name(req.name), []).append(req)
    return found


def _exact_pin(req: Requirement) -> str | None:
    for spec in req.specifier:
        if spec.operator == "==" and not spec.version.endswith(".*"):
            return spec.version
    return None


def find_pin_conflicts(consumer_text: str, producer_text: str) -> list[str]:
    """One message per shared package whose exact pin the other side rejects."""
    consumer = _requirements(consumer_text)
    producer = _requirements(producer_text)
    conflicts = []
    for name in sorted(consumer.keys() & producer.keys()):
        for ours, theirs in product(consumer[name], producer[name]):
            ours_pin, theirs_pin = _exact_pin(ours), _exact_pin(theirs)
            if (ours_pin and not theirs.specifier.contains(ours_pin, prereleases=True)) or (
                theirs_pin and not ours.specifier.contains(theirs_pin, prereleases=True)
            ):
                conflicts.append(f"{name}: consumer '{ours}' vs producer '{theirs}'")
                break
    return conflicts


def find_lock_conflicts(lock_text: str, producer_text: str) -> list[str]:
    """Exact lockfile pins the producer rejects (reported, not deferred on)."""
    producer = _requirements(producer_text)
    conflicts = []
    for line in lock_text.splitlines():
        if not line or line[0].isspace() or line.lstrip().startswith(("#", "-")):
            continue
        # --generate-hashes locks: "pkg==1.0 \" with indented --hash continuations.
        spec = line.split(" --", 1)[0].split("#", 1)[0].strip().removesuffix("\\").strip()
        try:
            req = Requirement(spec)
        except InvalidRequirement:
            continue
        if req.marker is not None and not req.marker.evaluate(environment={"extra": ""}):
            continue
        pin = _exact_pin(req)
        for theirs in producer.get(canonicalize_name(req.name), []):
            if pin and not theirs.specifier.contains(pin, prereleases=True):
                conflicts.append(f"{req.name}: requirements.lock '{req}' vs producer '{theirs}'")
                break
    return conflicts


def advance_pin(
    root: Path, producer: PinnedProducer, new_ref: str, producer_text: str
) -> list[str]:
    """Move the pinned ref and its in-repo mirrors to ``new_ref``; return touched paths."""
    if not _SHA.fullmatch(new_ref):
        raise ValueError(f"{producer.repository}: expected 40-hex commit SHA, got {new_ref!r}")
    old = producer.ref
    workflow = root / WORKFLOW_FILE
    pattern = re.compile(
        rf"^(\s*{re.escape(producer.env_key)}:\s*['\"]?){old}(['\"]?\s*(?:#.*)?)$", re.M
    )
    text, count = pattern.subn(rf"\g<1>{new_ref}\g<2>", workflow.read_text(encoding="utf-8"))
    if count != 1:
        raise ValueError(f"{WORKFLOW_FILE}: expected one {producer.env_key}: {old} line")
    workflow.write_text(text, encoding="utf-8")
    touched = [str(WORKFLOW_FILE)]

    # Offline producer snapshots keyed by the pinned SHA (old snapshots stay for history).
    for snapshot in sorted(root.glob(f"tests/**/{old}/pyproject.toml")):
        target = snapshot.parent.parent / new_ref / "pyproject.toml"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(producer_text, encoding="utf-8")
        touched.append(str(target.relative_to(root)))

    # Docs that state the current pin of this workflow.
    for doc in sorted(root.glob("docs/**/*.md")):
        lines = doc.read_text(encoding="utf-8").splitlines(keepends=True)
        updated = [
            line.replace(old, new_ref) if old in line and WORKFLOW_FILE.name in line else line
            for line in lines
        ]
        if updated != lines:
            doc.write_text("".join(updated), encoding="utf-8")
            touched.append(str(doc.relative_to(root)))
    return touched


def pair(
    root: Path, fetch: Fetch, resolve_head: ResolveHead, touched: list[str] | None = None
) -> int:
    touched = [] if touched is None else touched
    workflow = root / WORKFLOW_FILE
    pyproject = root / PYPROJECT_FILE
    if not workflow.is_file() or not pyproject.is_file():
        print("cross-repo pairing: no pinned producer workflow; nothing to pair")
        return 0
    consumer_text = pyproject.read_text(encoding="utf-8")
    deferred = 0
    plans: list[tuple[PinnedProducer, str, str, str, list[str]]] = []
    for producer in find_pinned_producers(workflow.read_text(encoding="utf-8")):
        label = f"{producer.repository}@{producer.ref[:12]} ({producer.env_key})"
        pinned_text = fetch(producer.repository, producer.ref)
        conflicts = find_pin_conflicts(consumer_text, pinned_text)
        if not conflicts:
            print(f"cross-repo pairing: {label} co-resolves; blocking=0")
            continue
        head = resolve_head(producer.repository).strip()
        if not _SHA.fullmatch(head):
            raise ValueError(f"{producer.repository}: expected 40-hex HEAD SHA, got {head!r}")
        if head == producer.ref:
            head_text, head_conflicts = pinned_text, conflicts
        else:
            head_text = fetch(producer.repository, head)
            head_conflicts = find_pin_conflicts(consumer_text, head_text)
        if head_conflicts:
            deferred += 1
            print(
                f"cross-repo pairing: DEFERRED {label}: blocking={len(conflicts)} pairable=0; "
                f"producer HEAD {head[:12]} still conflicts: {'; '.join(head_conflicts)}. "
                f"Clears when {producer.repository} merges its dev-tool sync; "
                "the next Maint 52 run pairs it."
            )
            continue
        plans.append((producer, label, head, head_text, conflicts))
    if deferred:
        return EXIT_DEFERRED
    seen = set(touched)
    for producer, label, head, head_text, conflicts in plans:
        moved = advance_pin(root, producer, head, head_text)
        for path in moved:
            if path not in seen:
                seen.add(path)
                touched.append(path)
        print(
            f"cross-repo pairing: advanced {label} -> {head[:12]}: blocking={len(conflicts)} "
            f"pairable={len(conflicts)} ({'; '.join(conflicts)}); updated {', '.join(moved)}"
        )
        lockfile = root / LOCKFILE_FILE
        if lockfile.is_file():
            for warning in find_lock_conflicts(lockfile.read_text(encoding="utf-8"), head_text):
                print(f"cross-repo pairing: WARNING lock conflict with new pin: {warning}")
    return 0


def _gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def gh_fetch(repository: str, ref: str) -> str:
    return _gh(
        "api",
        "-H",
        "Accept: application/vnd.github.raw",
        f"repos/{repository}/contents/{PYPROJECT_FILE}?ref={ref}",
    )


def gh_resolve_head(repository: str) -> str:
    return _gh("api", f"repos/{repository}/commits/HEAD", "--jq", ".sha").strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--touched-out", type=Path, help="Write changed paths, one per line")
    args = parser.parse_args(argv)
    touched: list[str] = []
    status = pair(args.root.resolve(), gh_fetch, gh_resolve_head, touched)
    if args.touched_out:
        args.touched_out.write_text("".join(f"{path}\n" for path in touched), encoding="utf-8")
    return status


if __name__ == "__main__":
    sys.exit(main())
