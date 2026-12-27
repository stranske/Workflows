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
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import api_client  # noqa: E402
from scripts.sync_dev_dependencies import sync_uv_age_limit  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
FLEET_PRESET = REPO_ROOT / "renovate-presets" / "fleet.json"
MAINT52_SYNC_PR_TITLE = "deps: sync dev tool versions"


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


def sync_dev_dependencies_check(pyproject_path: Path) -> tuple[int, str]:
    """Run ``sync_dev_dependencies.py --check`` on an isolated copy (task 1 parity)."""
    script = REPO_ROOT / "scripts" / "sync_dev_dependencies.py"
    pin_file = REPO_ROOT / ".github" / "workflows" / "autofix-versions.env"
    with tempfile.TemporaryDirectory(prefix="pilot-sync-check-") as tmp:
        root = Path(tmp)
        isolated = root / "pyproject.toml"
        isolated.write_text(pyproject_path.read_text(encoding="utf-8"), encoding="utf-8")
        proc = subprocess.run(
            [
                sys.executable,
                str(script),
                "--check",
                "--pyproject",
                str(isolated),
                "--pin-file",
                str(pin_file),
            ],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        combined = (proc.stdout or "") + (proc.stderr or "")
        return proc.returncode, combined.strip()


def open_maint52_sync_pull_number(repo: str, token: str | None = None) -> int | None:
    """Return the open Maint 52 dev-tool sync PR number for ``repo``, if any."""
    try:
        data = api_client.request_json_once(
            "GET",
            f"/repos/{repo}/pulls?state=open&per_page=30",
            token or None,
        )
    except (OSError, urllib.error.HTTPError, ValueError):
        return None
    if not isinstance(data, list):
        return None
    for pull in data:
        if not isinstance(pull, dict):
            continue
        if pull.get("title") == MAINT52_SYNC_PR_TITLE:
            number = pull.get("number")
            if isinstance(number, int):
                return number
    return None


def pending_maint52_sync_pulls(
    repos: tuple[str, ...],
    token: str | None = None,
) -> dict[str, int]:
    """Map pilot repos missing ``exclude-newer`` on ``main`` to an open Maint 52 sync PR."""
    pending: dict[str, int] = {}
    for repo in repos:
        number = open_maint52_sync_pull_number(repo, token)
        if number is not None:
            pending[repo] = number
    return pending


def sync_break_stage(
    repo: str,
    *,
    uv_ok: bool,
    pending_maint52: dict[str, int],
) -> str | None:
    """Classify #6258 first-break stage for a pilot (task 1 / A3 follow-up)."""
    if uv_ok:
        return None
    if repo in pending_maint52:
        return "sync_pr_pending_merge"
    return "sync_not_landed"


def task1_report(
    breaks: list[str],
    ok: list[str],
    *,
    ref: str = "main",
    pending_maint52: dict[str, int] | None = None,
    break_stages: dict[str, str] | None = None,
) -> dict[str, object]:
    """Structured #6258 task 1 output for keepalive follow-up or ``--json``."""
    pending_maint52 = pending_maint52 or {}
    break_stages = break_stages or {}
    return {
        "ref": ref,
        "pilots_ok": len(ok),
        "pilots_with_breaks": len({message.split(":")[0] for message in breaks}),
        "first_break": breaks[0] if breaks else None,
        "breaks": breaks,
        "ok": ok,
        "pending_maint52_sync_prs": pending_maint52,
        "break_stages": break_stages,
        "task1_complete": bool(breaks or ok),
    }


def verify_pilots(
    repos: tuple[str, ...],
    *,
    ref: str = "main",
    local_repos: dict[str, Path] | None = None,
    fetcher=fetch_pyproject_text,
    with_sync_check: bool = False,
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
        sync_exit: int | None = None
        if with_sync_check:
            sync_exit, _ = sync_dev_dependencies_check(pyproject)
        if errors:
            breaks.extend(errors)
        elif changes:
            label = repo if repo in local_repos else f"{repo}@{ref}"
            breaks.append(
                f"{label}: [tool.uv] age limit not applied on main " f"({'; '.join(changes)})"
            )
            if with_sync_check and sync_exit == 0:
                breaks.append(
                    f"{label}: sync_dev_dependencies.py --check unexpectedly passed while "
                    "sync_uv_age_limit reported pending changes"
                )
            elif with_sync_check and sync_exit not in (0, 1):
                breaks.append(
                    f"{label}: sync_dev_dependencies.py --check exited {sync_exit} (expected 0 or 1)"
                )
        else:
            ok.append(f"{repo}: [tool.uv] exclude-newer and exemptions match fleet sync rule")
            if with_sync_check and sync_exit != 0:
                breaks.append(
                    f"{repo}: sync_uv_age_limit passed but sync_dev_dependencies.py --check "
                    f"exited {sync_exit}"
                )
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
    parser.add_argument(
        "--with-sync-check",
        action="store_true",
        help="also run scripts/sync_dev_dependencies.py --check on each pyproject.toml",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print task1_report JSON (still exits 1 when breaks exist)",
    )
    args = parser.parse_args(argv)

    local_repos: dict[str, Path] = {}
    for entry in args.local_repo:
        repo, _, path = entry.partition("=")
        if not repo or not path:
            parser.error(f"--local-repo must look like owner/repo=path, got {entry!r}")
        local_repos[repo] = Path(path)

    repos = lock_refresh_pilot_repositories()
    breaks, ok = verify_pilots(
        repos,
        ref=args.ref,
        local_repos=local_repos,
        with_sync_check=args.with_sync_check,
    )

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or None
    ok_repos = {line.split(":", 1)[0] for line in ok}
    pending = (
        pending_maint52_sync_pulls(
            tuple(repo for repo in repos if repo not in ok_repos),
            token,
        )
        if not local_repos
        else {}
    )
    break_stages = {
        repo: stage
        for repo in repos
        if (stage := sync_break_stage(repo, uv_ok=repo in ok_repos, pending_maint52=pending))
    }
    enriched_breaks = list(breaks)
    if pending and enriched_breaks:
        for repo, number in sorted(pending.items()):
            needle = f"{repo}@"
            for index, message in enumerate(enriched_breaks):
                if message.startswith(repo + ":") or message.startswith(needle):
                    enriched_breaks[index] = (
                        f"{message} (open Maint 52 sync PR #{number} " f"«{MAINT52_SYNC_PR_TITLE}»)"
                    )
                    break

    if args.json:
        print(
            json.dumps(
                task1_report(
                    enriched_breaks,
                    ok,
                    ref=args.ref,
                    pending_maint52=pending,
                    break_stages=break_stages,
                ),
                indent=2,
                sort_keys=True,
            )
        )
        return 1 if breaks else 0

    for message in ok:
        print(message)
    for index, message in enumerate(enriched_breaks):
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
