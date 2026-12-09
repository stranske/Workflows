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
import shlex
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
_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*")
_ENV_REF = re.compile(r"^\$\{\{\s*env\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}$")
_REPAIR_FIX = re.compile(r"^([^:]+): requirements\.lock ([^ ]+) -> ([^ ]+) \(producer '")

Fetch = Callable[[str, str], str]
ResolveHead = Callable[[str], str]


@dataclass(frozen=True)
class PinnedProducer:
    env_key: str
    repository: str
    ref: str


@dataclass
class _ProducerPlan:
    producer: PinnedProducer
    label: str
    producer_text: str
    dev_conflicts: list[str]
    advance: tuple[str, str] | None
    lock_text: str
    lock_fixes: list[str]
    announce_lock_repair: bool
    co_resolves_only: bool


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


def _bump_release(version: Version) -> Version:
    release = list(version.release)
    if not release:
        return Version("0.0.1")
    release[-1] += 1
    return Version(".".join(str(part) for part in release))


def _suggested_lock_pin(locked_pin: str, producer_req: Requirement) -> str | None:
    """Smallest producer lower-bound version that accepts the locked package name."""
    if producer_req.specifier.contains(locked_pin, prereleases=True):
        return None
    lowers: list[Version] = []
    for spec in producer_req.specifier:
        if spec.version.endswith(".*"):
            continue
        if spec.operator in (">=", "=="):
            lowers.append(Version(spec.version))
        elif spec.operator == ">":
            lowers.append(_bump_release(Version(spec.version)))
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


def _uv_compile_command(lock_text: str) -> str:
    return next(
        (
            line[1:].strip()
            for line in lock_text.splitlines()
            if line.startswith("#") and line[1:].strip().startswith("uv pip compile ")
        ),
        "",
    )


def _upgrades_from_repairs(fixes: list[str]) -> dict[str, str]:
    upgrades: dict[str, str] = {}
    for fix in fixes:
        match = _REPAIR_FIX.match(fix)
        if match is not None:
            upgrades[match.group(1)] = match.group(3)
    return upgrades


def _regenerate_lock_with_uv(
    root: Path, lockfile: Path, lock_text: str, upgrades: dict[str, str]
) -> str | None:
    command = _uv_compile_command(lock_text)
    if not command or not upgrades:
        return None
    original = lockfile.read_text(encoding="utf-8") if lockfile.is_file() else None
    try:
        tokens = shlex.split(command)
        if tokens[:3] != ["uv", "pip", "compile"]:
            return None
        for name, version in sorted(upgrades.items()):
            tokens.extend(["--upgrade-package", f"{name}=={version}"])
        # Compile from the planned lock, not the disk copy, so a later producer
        # keeps the upgrades an earlier producer already planned.
        lockfile.write_text(lock_text, encoding="utf-8")
        subprocess.run(tokens, cwd=root, check=True, capture_output=True, text=True)
        return lockfile.read_text(encoding="utf-8")
    except (OSError, subprocess.CalledProcessError, ValueError):
        return None
    finally:
        if original is not None:
            lockfile.write_text(original, encoding="utf-8")
        else:
            lockfile.unlink(missing_ok=True)


def _pin_lock_spec(req: Requirement, version: str) -> str:
    """Exact pin for a lock entry, preserving extras and environment markers."""
    name = req.name
    if req.extras:
        name += "[" + ",".join(sorted(req.extras)) + "]"
    spec = f"{name}=={version}"
    if req.marker is not None:
        spec += f"; {req.marker}"
    return spec


def _lock_spec_text(line_body: str) -> str:
    return line_body.split(" --", 1)[0].split("#", 1)[0].strip().removesuffix("\\").strip()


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
        spec_text = _lock_spec_text(body)
        try:
            req = Requirement(spec_text)
        except InvalidRequirement:
            out.append(line)
            index += 1
            continue
        if req.marker is not None and not req.marker.evaluate(environment={"extra": ""}):
            out.append(line)
            index += 1
            while index < len(lines) and _is_hash_continuation(lines[index]):
                out.append(lines[index])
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


def find_lock_conflicts(
    lock_text: str, producer_text: str, *, label: str = "producer"
) -> list[str]:
    """Exact lockfile pins the target pyproject rejects."""
    target = _requirements(producer_text)
    conflicts = []
    for line in lock_text.splitlines():
        if not line or line[0].isspace() or line.lstrip().startswith(("#", "-")):
            continue
        spec = _lock_spec_text(line)
        try:
            req = Requirement(spec)
        except InvalidRequirement:
            continue
        if req.marker is not None and not req.marker.evaluate(environment={"extra": ""}):
            continue
        pin = _exact_pin(req)
        for theirs in target.get(canonicalize_name(req.name), []):
            if pin and not theirs.specifier.contains(pin, prereleases=True):
                conflicts.append(f"{req.name}: requirements.lock '{req}' vs {label} '{theirs}'")
                break
    return conflicts


def _plan_lock_repairs(
    root: Path, lock_text: str, producer_text: str, consumer_text: str
) -> tuple[str, list[str], list[str]]:
    initial_remaining = find_lock_conflicts(lock_text, producer_text)
    if not initial_remaining:
        return lock_text, [], []
    if _lockfile_uses_hashes(lock_text):
        return lock_text, [], initial_remaining
    repaired, fixes = repair_lock_conflicts(lock_text, producer_text)
    remaining = find_lock_conflicts(repaired, producer_text) + find_lock_conflicts(
        repaired, consumer_text, label="consumer"
    )
    if remaining:
        return lock_text, [], remaining
    if fixes and _uv_compile_command(lock_text):
        lockfile = root / LOCKFILE_FILE
        uv_result = _regenerate_lock_with_uv(
            root, lockfile, lock_text, _upgrades_from_repairs(fixes)
        )
        if uv_result is None:
            return lock_text, [], initial_remaining
        uv_remaining = find_lock_conflicts(uv_result, producer_text) + find_lock_conflicts(
            uv_result, consumer_text, label="consumer"
        )
        if uv_remaining:
            return lock_text, [], uv_remaining
        uv_fixes = [f"{LOCKFILE_FILE}: regenerated transitive dependencies via uv pip compile"]
        return uv_result, uv_fixes, []
    return repaired, fixes, []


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

    for snapshot in sorted(root.glob(f"tests/**/{old}/pyproject.toml")):
        target = snapshot.parent.parent / new_ref / "pyproject.toml"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(producer_text, encoding="utf-8")
        touched.append(str(target.relative_to(root)))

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
    lock_text = (
        (root / LOCKFILE_FILE).read_text(encoding="utf-8")
        if (root / LOCKFILE_FILE).is_file()
        else ""
    )
    deferred = 0
    plans: list[_ProducerPlan] = []

    for producer in find_pinned_producers(workflow.read_text(encoding="utf-8")):
        label = f"{producer.repository}@{producer.ref[:12]} ({producer.env_key})"
        pinned_text = fetch(producer.repository, producer.ref)
        dev_conflicts = find_pin_conflicts(consumer_text, pinned_text)
        producer_text = pinned_text
        advance: tuple[str, str] | None = None
        announce_lock_repair = False

        if dev_conflicts:
            head = resolve_head(producer.repository).strip()
            if not _SHA.fullmatch(head):
                raise ValueError(f"{producer.repository}: expected 40-hex HEAD SHA, got {head!r}")
            if head == producer.ref:
                head_text, head_conflicts = pinned_text, dev_conflicts
            else:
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
            advance = (head, head_text)
            producer_text = head_text
        elif find_lock_conflicts(lock_text, pinned_text):
            announce_lock_repair = True

        planned_lock, lock_fixes, lock_remaining = _plan_lock_repairs(
            root, lock_text, producer_text, consumer_text
        )
        if lock_remaining:
            deferred += 1
            print(
                f"cross-repo pairing: DEFERRED {label}: lock blocking={len(lock_remaining)} "
                f"({' ; '.join(lock_remaining)}). Clears when requirements.lock co-resolves "
                f"with {producer.repository} at the pinned ref."
            )
            continue

        co_resolves_only = not dev_conflicts and not lock_fixes and not announce_lock_repair
        plans.append(
            _ProducerPlan(
                producer=producer,
                label=label,
                producer_text=producer_text,
                dev_conflicts=dev_conflicts,
                advance=advance,
                lock_text=planned_lock,
                lock_fixes=lock_fixes,
                announce_lock_repair=announce_lock_repair,
                co_resolves_only=co_resolves_only,
            )
        )
        lock_text = planned_lock

    if deferred:
        return EXIT_DEFERRED

    if any(plan.lock_fixes for plan in plans):
        final_consumer_conflicts = find_lock_conflicts(lock_text, consumer_text, label="consumer")
        if final_consumer_conflicts:
            deferred += 1
            print(
                f"cross-repo pairing: DEFERRED consumer: lock blocking="
                f"{len(final_consumer_conflicts)} ({'; '.join(final_consumer_conflicts)}). "
                "Clears when requirements.lock co-resolves with all pinned producers."
            )
    for plan in plans:
        final_conflicts = find_lock_conflicts(lock_text, plan.producer_text)
        if final_conflicts:
            deferred += 1
            print(
                f"cross-repo pairing: DEFERRED {plan.label}: lock blocking="
                f"{len(final_conflicts)} ({'; '.join(final_conflicts)}). "
                f"Clears when requirements.lock co-resolves with {plan.producer.repository} "
                "at the pinned ref."
            )
    if deferred:
        return EXIT_DEFERRED

    seen = set(touched)
    for plan in plans:
        if plan.advance is not None:
            head, head_text = plan.advance
            moved = advance_pin(root, plan.producer, head, head_text)
            for path in moved:
                if path not in seen:
                    seen.add(path)
                    touched.append(path)
            advanced_label = f"{plan.producer.repository}@{head[:12]} ({plan.producer.env_key})"
            print(
                f"cross-repo pairing: advanced {advanced_label}: blocking={len(plan.dev_conflicts)} "
                f"pairable={len(plan.dev_conflicts)} ({'; '.join(plan.dev_conflicts)}); "
                f"updated {', '.join(moved)}"
            )
        elif plan.announce_lock_repair:
            print(
                f"cross-repo pairing: {plan.label} dev co-resolves; repairing requirements.lock "
                "conflicts with pinned producer"
            )

        if plan.lock_fixes:
            lockfile = root / LOCKFILE_FILE
            lockfile.write_text(plan.lock_text, encoding="utf-8")
            rel = str(LOCKFILE_FILE)
            if rel not in seen:
                seen.add(rel)
                touched.append(rel)
            for repair in plan.lock_fixes:
                print(f"cross-repo pairing: repaired lock {repair}")

        if plan.co_resolves_only:
            print(f"cross-repo pairing: {plan.label} co-resolves; blocking=0")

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
