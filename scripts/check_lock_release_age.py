#!/usr/bin/env python3
"""Check that a uv-built requirements lock holds no release younger than the fleet limit.

This is the pilot check for stranske/Workflows#6136. The fleet preset drops Renovate's
``minimumReleaseAge`` for pip-compile lock maintenance, and ``[tool.uv] exclude-newer``
(written by ``sync_dev_dependencies.py``) enforces the age while uv resolves. This script
reads every ``name==version`` pin in the lock, looks up its PyPI upload time, and fails
when a pin that is not an exempt Workflows-pinned tool is younger than the limit at
build time. It also fails unless the ``pyproject.toml`` beside the lock carries that limit,
so a clean lock counts as evidence only when uv was told to enforce the age.

Usage:
    python scripts/check_lock_release_age.py requirements.lock \
        --built-at "$(git log -1 --format=%cI -- requirements.lock)"
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
import urllib.request
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.sync_dev_dependencies import (  # noqa: E402
    UV_EXCLUDE_NEWER,
    UV_EXCLUDE_NEWER_EXEMPT,
)

_PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?==([^\s;\\#]+)")
_DAYS = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*days?\s*$")

UploadLookup = Callable[[str, str], datetime | None]


def normalize(name: str) -> str:
    """Return the PEP 503 normalized form of a distribution name."""
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_limit(value: str) -> timedelta:
    """Parse a ``"<n> days"`` limit, the form the fleet writes into ``exclude-newer``."""
    match = _DAYS.match(value)
    if not match:
        raise ValueError(f"unsupported age limit {value!r}; expected '<n> days'")
    return timedelta(days=float(match.group(1)))


def parse_pins(lines: Iterable[str]) -> list[tuple[str, str]]:
    """Return ``(name, version)`` for each exact pin, skipping comments and options."""
    pins: list[tuple[str, str]] = []
    for raw in lines:
        match = _PIN.match(raw.strip())
        if match:
            pins.append((match.group(1), match.group(2)))
    return pins


def pypi_upload_time(name: str, version: str) -> datetime | None:
    """Return the earliest upload time of ``name==version`` on PyPI, or None if unknown."""
    url = f"https://pypi.org/pypi/{name}/{version}/json"
    try:
        # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
        with urllib.request.urlopen(url, timeout=30) as response:  # noqa: S310 - fixed host
            data = json.load(response)
    except (OSError, ValueError):
        return None
    times = [
        datetime.fromisoformat(item["upload_time_iso_8601"].replace("Z", "+00:00"))
        for item in data.get("urls", [])
        if item.get("upload_time_iso_8601")
    ]
    return min(times) if times else None


def uv_limit_problems(pyproject: Path, limit: str, exempt: Iterable[str]) -> list[str]:
    """Return why ``pyproject`` does not make uv enforce ``limit``; empty when it does."""
    if not pyproject.is_file():
        return [f"{pyproject}: missing, so uv had no exclude-newer limit"]
    try:
        uv = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("tool", {}).get("uv", {})
    except tomllib.TOMLDecodeError as exc:
        return [f"{pyproject}: cannot parse TOML ({exc})"]
    problems: list[str] = []
    if uv.get("exclude-newer") != limit:
        problems.append(
            f"{pyproject}: [tool.uv] exclude-newer is {uv.get('exclude-newer')!r}, "
            f"expected {limit!r}"
        )
    packages = uv.get("exclude-newer-package", {})
    packages = packages if isinstance(packages, dict) else {}
    missing = [name for name in exempt if packages.get(name) is not False]
    if missing:
        problems.append(
            f"{pyproject}: [tool.uv] exclude-newer-package does not exempt " + ", ".join(missing)
        )
    return problems


def check_lock(
    pins: list[tuple[str, str]],
    built_at: datetime,
    limit: timedelta,
    exempt: Iterable[str],
    lookup: UploadLookup = pypi_upload_time,
) -> tuple[list[str], int]:
    """Return (report lines, count of young non-exempt pins or unknown upload times)."""
    exempt_names = {normalize(name) for name in exempt}
    young: list[tuple[timedelta, str, bool]] = []
    unknown: list[str] = []
    for name, version in pins:
        uploaded = lookup(name, version)
        if uploaded is None:
            unknown.append(f"{name}=={version}")
            continue
        age = built_at - uploaded
        if age < limit:
            young.append((age, f"{name}=={version}", normalize(name) in exempt_names))
    failing = [entry for entry in young if not entry[2]]
    lines = [
        f"built {built_at.isoformat().replace('+00:00', 'Z')}, {len(pins)} pinned packages, "
        f"{len(young)} under {limit.days} days old, {len(failing)} of them not exempt"
    ]
    for age, pin, is_exempt in sorted(young):
        note = " (exempt Workflows-pinned tool)" if is_exempt else ""
        lines.append(f"  {pin} ({age.total_seconds() / 86400:.1f} d){note}")
    for pin in unknown:
        lines.append(f"  {pin}: upload time unknown")
    return lines, len(failing) + len(unknown)


def _parse_built_at(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def main(argv: list[str] | None = None, lookup: UploadLookup = pypi_upload_time) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("lockfile", type=Path)
    parser.add_argument(
        "--built-at",
        type=_parse_built_at,
        default=None,
        help="ISO time the lock was built (default: now)",
    )
    parser.add_argument("--limit", default=UV_EXCLUDE_NEWER, help="age limit, e.g. '3 days'")
    parser.add_argument(
        "--pyproject",
        type=Path,
        default=None,
        help="pyproject.toml uv read for the lock (default: the one beside the lock)",
    )
    args = parser.parse_args(argv)

    built_at = args.built_at or datetime.now(UTC).replace(microsecond=0)
    pins = parse_pins(args.lockfile.read_text(encoding="utf-8").splitlines())
    lines, failures = check_lock(
        pins, built_at, parse_limit(args.limit), UV_EXCLUDE_NEWER_EXEMPT, lookup
    )
    print(f"{args.lockfile}: {lines[0]}")
    for line in lines[1:]:
        print(line)
    pyproject = args.pyproject or args.lockfile.parent / "pyproject.toml"
    problems = uv_limit_problems(pyproject, args.limit, UV_EXCLUDE_NEWER_EXEMPT)
    if not problems:
        print(
            f"{pyproject}: [tool.uv] exclude-newer = {args.limit!r}, "
            f"{len(UV_EXCLUDE_NEWER_EXEMPT)} Workflows-pinned tools exempt"
        )
    for problem in problems:
        print(problem)
    return 1 if failures or problems else 0


if __name__ == "__main__":
    sys.exit(main())
