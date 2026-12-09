#!/usr/bin/env python3
"""Pair a consumer's SHA-pinned cross-repo producer with a dev-tool pin wave.

Some consumers install a second repository (the "producer") at an exact commit in
``.github/workflows/cross-repo-smoke.yml`` and co-install both ``[dev]`` extras in
one interpreter (trip-planner pins Travel-Plan-Permission via ``TPP_PINNED_REF``).
When Maint 52 bumps an exact dev-tool pin in the consumer while the pinned producer
commit still carries the previous pin, pip fails with ``ResolutionImpossible`` and
the sync PR is red on arrival (stranske/trip-planner#2131, Workflows#5828,
Workflows#5830).

Run in the consumer checkout after ``sync_dev_dependencies.py --apply``:

* no SHA-pinned producer -> no change;
* dev-tool pins at the pinned producer co-resolve, but ``requirements.lock`` rejects a
  producer runtime dependency -> bump the conflicting lock entry to the producer's
  lower bound (Workflows#5830);
* dev pins conflict and the producer's default-branch HEAD co-resolves -> advance the
  pinned ref to it, add a sibling of any ``tests/**/<old-sha>/pyproject.toml`` snapshot,
  update docs lines that cite the old pin next to the workflow name, and repair lock
  conflicts against the new producer revision when possible;
* dev or lock conflicts remain and cannot be repaired -> exit 3 (deferred). The caller
  must not publish the wave for this consumer. The drain is the producer's own dev-tool
  sync merging, after which the next Maint 52 run pairs it; every run prints blocking
  counts.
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
from packaging.version import Version

WORKFLOW_FILE = Path(".github/workflows/cross-repo-smoke.yml")
PYPROJECT_FILE = Path("pyproject.toml")
LOCKFILE_FILE = Path("requirements.lock")
EXIT_DEFERRED = 3

_SHA = re.compile(r"[0-9a-f]{40}")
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
    env = data.get("env") or {}
    producers: dict[str, PinnedProducer] = {}
    for job in (data.get("jobs") or {}).values():
        for step in (job or {}).get("steps") or []:
            if not str(step.get("uses", "")).startswith("actions/checkout@"):
                continue
            options = step.get("with") or {}
            repository = options.get("repository")
            match = _ENV_REF.match(str(options.get("ref", "")).strip())
            if not repository or not match:
                continue
            ref = str(env.get(match.group(1), ""))
            if _SHA.fullmatch(ref):
                producers[match.group(1)] = PinnedProducer(match.group(1), repository, ref)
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


def _suggested_lock_pin(locked_pin: str, producer_req: Requirement) -> str | None:
    """Smallest producer lower-bound version that accepts the locked package name."""
    if producer_req.specifier.contains(locked_pin, prereleases=True):
        return None
    lowers: list[Version] = []
    for spec in producer_req.specifier:
        if spec.operator in (">=", "=="):
            lowers.append(Version(spec.version))
        elif spec.operator == ">":
            lowers.append(Version(spec.version) + Version("0.0.1"))
    if not lowers:
        return None
    candidate = str(max(lowers))
    if producer_req.specifier.contains(candidate, prereleases=True):
        return candidate
    return None


def _is_hash_continuation(line: str) -> bool:
    return bool(line) and line[0].isspace() and "--hash" in line


def _lockfile_uses_hashes(lock_text: str) -> bool:
    return "--hash" in lock_text


def _pin_lock_spec(req: Requirement, version: str) -> str:
    """Exact pin for a lock entry, preserving extras and environment markers."""
    name = req.name
    if req.extras:
        name += "[" + ",".join(sorted(req.extras)) + "]"
    spec = f"{name}=={version}"
    if req.marker is not None:
        spec += f"; {req.marker}"
    return spec


def repair_lock_conflicts(lock_text: str, producer_text: str) -> tuple[str, list[str]]:
    """Raise conflicting exact lock pins to satisfy producer runtime dependencies."""
    producer = _requirements(producer_text)
    repairs: list[str] = []
    out: list[str] = []
    lines = lock_text.splitlines(keepends=True)
    index = 0
    while index < len(lines):
        line = lines[index]
        body = line.rstrip("\n")
        if not body or body[0].isspace() or body.lstrip().startswith(("#", "-", "-r")):
            out.append(line)
            index += 1
            continue
        spec_text = body.split(" --", 1)[0].strip().removesuffix("\\").strip()
        try:
            req = Requirement(spec_text)
        except InvalidRequirement:
            out.append(line)
            index += 1
            continue
        pin = _exact_pin(req)
        replacement: str | None = None
        producer_req: Requirement | None = None
        if pin:
            for candidate in producer.get(canonicalize_name(req.name), []):
                producer_req = candidate
                replacement = _suggested_lock_pin(pin, candidate)
                if replacement:
                    break
        if replacement and replacement != pin and producer_req is not None:
            replaced = body.replace(spec_text, _pin_lock_spec(req, replacement), 1)
            out.append(replaced.rstrip("\\").rstrip() + ("\n" if line.endswith("\n") else ""))
            repairs.append(
                f"{req.name}: requirements.lock {pin} -> {replacement} "
                f"(producer '{producer_req}')"
            )
            index += 1
            while index < len(lines) and _is_hash_continuation(lines[index]):
                index += 1
            continue
        out.append(line)
        index += 1
        while index < len(lines) and _is_hash_continuation(lines[index]):
            out.append(lines[index])
            index += 1
    return "".join(out), repairs


def find_lock_conflicts(lock_text: str, producer_text: str) -> list[str]:
    """Exact lockfile pins the producer rejects."""
    producer = _requirements(producer_text)
    conflicts = []
    for line in lock_text.splitlines():
        if not line or line[0].isspace() or line.lstrip().startswith(("#", "-")):
            continue
        # --generate-hashes locks: "pkg==1.0 \" with indented --hash continuations.
        spec = line.split(" --", 1)[0].strip().removesuffix("\\").strip()
        try:
            req = Requirement(spec)
        except InvalidRequirement:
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


def _apply_lock_repairs(
    root: Path, producer_text: str, touched: list[str]
) -> tuple[list[str], list[str]]:
    lockfile = root / LOCKFILE_FILE
    if not lockfile.is_file():
        return [], []
    original = lockfile.read_text(encoding="utf-8")
    remaining = find_lock_conflicts(original, producer_text)
    if remaining and _lockfile_uses_hashes(original):
        return [], remaining
    repaired, fixes = repair_lock_conflicts(original, producer_text)
    remaining = find_lock_conflicts(repaired, producer_text)
    if fixes and repaired != original:
        lockfile.write_text(repaired, encoding="utf-8")
        rel = str(LOCKFILE_FILE)
        if rel not in touched:
            touched.append(rel)
    return fixes, remaining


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
    for producer in find_pinned_producers(workflow.read_text(encoding="utf-8")):
        label = f"{producer.repository}@{producer.ref[:12]} ({producer.env_key})"
        pinned_text = fetch(producer.repository, producer.ref)
        dev_conflicts = find_pin_conflicts(consumer_text, pinned_text)
        producer_text = pinned_text

        if dev_conflicts:
            head = resolve_head(producer.repository)
            head_text = fetch(producer.repository, head)
            head_conflicts = find_pin_conflicts(consumer_text, head_text)
            if head_conflicts:
                deferred += 1
                print(
                    f"cross-repo pairing: DEFERRED {label}: blocking={len(dev_conflicts)} "
                    f"pairable=0; producer HEAD {head[:12]} still conflicts: "
                    f"{'; '.join(head_conflicts)}. Clears when {producer.repository} merges "
                    "its dev-tool sync; the next Maint 52 run pairs it."
                )
                continue
            moved = advance_pin(root, producer, head, head_text)
            touched.extend(moved)
            producer_text = head_text
            label = f"{producer.repository}@{head[:12]} ({producer.env_key})"
            print(
                f"cross-repo pairing: advanced {label}: blocking={len(dev_conflicts)} "
                f"pairable={len(dev_conflicts)} ({'; '.join(dev_conflicts)}); "
                f"updated {', '.join(moved)}"
            )
        elif find_lock_conflicts(
            (
                (root / LOCKFILE_FILE).read_text(encoding="utf-8")
                if (root / LOCKFILE_FILE).is_file()
                else ""
            ),
            pinned_text,
        ):
            print(
                f"cross-repo pairing: {label} dev co-resolves; repairing requirements.lock "
                "conflicts with pinned producer"
            )

        lock_fixes, lock_remaining = _apply_lock_repairs(root, producer_text, touched)
        for repair in lock_fixes:
            print(f"cross-repo pairing: repaired lock {repair}")
        if lock_remaining:
            deferred += 1
            print(
                f"cross-repo pairing: DEFERRED {label}: lock blocking={len(lock_remaining)} "
                f"({' ; '.join(lock_remaining)}). Clears when requirements.lock co-resolves "
                f"with {producer.repository} at the pinned ref."
            )
            continue
        if not dev_conflicts and not lock_fixes:
            print(f"cross-repo pairing: {label} co-resolves; blocking=0")
    return EXIT_DEFERRED if deferred else 0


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
