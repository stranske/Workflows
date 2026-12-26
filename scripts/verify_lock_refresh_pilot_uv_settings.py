#!/usr/bin/env python3
"""Verify #6136 pilot repos carry the uv lock-refresh age limit on ``main``.

The Renovate fleet preset drops ``minimumReleaseAge`` only for pip-compile
``lockFileMaintenance`` in the lock-refresh pilots. The same limit must already
live in each pilot's ``pyproject.toml`` via ``sync_dev_dependencies.py`` before
those PRs can succeed. This script is the keepalive helper for stranske/Workflows#6258
task 1: it reads the pilot list from ``renovate-presets/fleet.json`` and checks each
``pyproject.toml`` on GitHub ``main`` (or a local checkout) with ``sync_uv_age_limit``.

Usage:
    python scripts/verify_lock_refresh_pilot_uv_settings.py
    python scripts/verify_lock_refresh_pilot_uv_settings.py --local-repo stranske/Doc-Lineage=/path/to/clone
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.sync_dev_dependencies import sync_uv_age_limit  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
FLEET_PRESET = REPO_ROOT / "renovate-presets" / "fleet.json"


def lock_refresh_pilot_repositories(
    preset_path: Path = FLEET_PRESET,
) -> tuple[str, ...]:
    """Return repos scoped by the fleet rule that drops Renovate age on lock refresh."""
    preset = json.loads(preset_path.read_text(encoding="utf-8"))
    matches = [
        rule
        for rule in preset.get("packageRules", [])
        if rule.get("minimumReleaseAge") is None
        and rule.get("matchUpdateTypes") == ["lockFileMaintenance"]
        and rule.get("matchManagers") == ["pip-compile"]
        and rule.get("matchRepositories")
    ]
    if len(matches) != 1:
        raise ValueError(
            f"expected exactly one pip-compile lockFileMaintenance pilot rule in {preset_path}"
        )
    repos = tuple(matches[0]["matchRepositories"])
    if not repos:
        raise ValueError(f"pilot rule in {preset_path} has no matchRepositories")
    return repos


def fetch_pyproject_text(repo: str, ref: str = "main") -> str:
    """Download ``pyproject.toml`` from a public GitHub repo at ``ref``."""
    owner, name = repo.split("/", 1)
    url = f"https://raw.githubusercontent.com/{owner}/{name}/{ref}/pyproject.toml"
    try:
        # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
        with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - fixed host
            return response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise OSError(f"{repo}: HTTP {exc.code} fetching {url}") from exc
    except urllib.error.URLError as exc:
        raise OSError(f"{repo}: failed to fetch {url} ({exc.reason})") from exc


def check_pyproject_uv_settings(pyproject_path: Path) -> tuple[list[str], list[str]]:
    """Return ``sync_uv_age_limit`` check output for an on-disk ``pyproject.toml``."""
    return sync_uv_age_limit(pyproject_path, apply=False)


def verify_pilots(
    repos: tuple[str, ...],
    *,
    ref: str = "main",
    local_repos: dict[str, Path] | None = None,
    fetcher=fetch_pyproject_text,
) -> tuple[list[str], list[str]]:
    """Check every pilot; return (break_messages, ok_messages)."""
    local_repos = local_repos or {}
    breaks: list[str] = []
    ok: list[str] = []
    for repo in repos:
        if repo in local_repos:
            pyproject = local_repos[repo] / "pyproject.toml"
            if not pyproject.is_file():
                breaks.append(f"{repo}: missing {pyproject}")
                continue
        else:
            try:
                text = fetcher(repo, ref)
            except OSError as exc:
                breaks.append(str(exc))
                continue
            pyproject = Path(f"/tmp/verify-pilot-{repo.replace('/', '-')}/pyproject.toml")
            pyproject.parent.mkdir(parents=True, exist_ok=True)
            pyproject.write_text(text, encoding="utf-8")
        changes, errors = check_pyproject_uv_settings(pyproject)
        if errors:
            breaks.extend(errors)
        elif changes:
            label = repo if repo in local_repos else f"{repo}@{ref}"
            breaks.append(
                f"{label}: [tool.uv] age limit not applied on main " f"({'; '.join(changes)})"
            )
        else:
            ok.append(f"{repo}: [tool.uv] exclude-newer and exemptions match fleet sync rule")
    return breaks, ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--ref",
        default="main",
        help="git ref to read pyproject.toml from (default: main)",
    )
    parser.add_argument(
        "--local-repo",
        action="append",
        default=[],
        metavar="OWNER/REPO=PATH",
        help="use a local clone instead of fetching (repeatable)",
    )
    args = parser.parse_args(argv)

    local_repos: dict[str, Path] = {}
    for entry in args.local_repo:
        repo, _, path = entry.partition("=")
        if not repo or not path:
            parser.error(f"--local-repo must look like owner/repo=path, got {entry!r}")
        local_repos[repo] = Path(path)

    repos = lock_refresh_pilot_repositories()
    breaks, ok = verify_pilots(repos, ref=args.ref, local_repos=local_repos)

    for message in ok:
        print(message)
    for index, message in enumerate(breaks):
        prefix = "FIRST BREAK: " if index == 0 else ""
        print(f"{prefix}{message}")

    if breaks:
        print(
            f"\n{len(breaks)} pilot(s) missing the uv age limit on {args.ref}; "
            "post-#6212 Maint 52 sync may not have landed yet.",
            file=sys.stderr,
        )
        return 1
    print(f"\n✓ All {len(repos)} lock-refresh pilot(s) carry the uv age limit")
    return 0


if __name__ == "__main__":
    sys.exit(main())
