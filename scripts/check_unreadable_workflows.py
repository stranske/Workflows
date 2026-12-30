#!/usr/bin/env python3
"""Fail when a PR's newest head run shows GitHub cannot read a changed workflow.

GitHub names a failed startup run after the workflow file it cannot parse
(``name`` == ``path``). Such a run has no jobs, so Gate's own job verdict never
sees it (#6448, #6214). For each ``.github/workflows/`` file the PR changes, the
newest run on the head with that ``path`` decides: ``conclusion == failure`` and
``name == path`` blocks the merge. An unreadable answer warns only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.workflow_startup_failure_diagnostic import _get_json, _gh_api  # noqa: E402


def unreadable_markers(changed_files: list[str], runs: Any) -> list[dict[str, Any]]:
    """Newest run per changed workflow file that is a failed path-named run."""
    if not isinstance(runs, list):
        return []
    workflow_files = [f for f in changed_files if f.startswith(".github/workflows/")]
    markers: list[dict[str, Any]] = []
    for path in workflow_files:
        same = [r for r in runs if isinstance(r, dict) and r.get("path") == path]
        same.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
        if not same:
            continue
        newest = same[0]
        if newest.get("conclusion") == "failure" and newest.get("name") == path:
            markers.append(newest)
    return markers


def check(
    *, repo: str, pr_number: int, head_sha: str, get_json: Any = None
) -> tuple[int, list[str], list[str]]:
    """Return ``(exit_code, failure_lines, warning_lines)``."""
    fetch = get_json or _gh_api
    fetch_list = get_json or _get_json
    try:
        files_payload = fetch_list(f"repos/{repo}/pulls/{pr_number}/files?per_page=100")
    except Exception as exc:  # noqa: BLE001 - unreadable answer warns only
        return 0, [], [f"warning: could not read PR files: {exc}"]
    if not isinstance(files_payload, list):
        return 0, [], [f"warning: unreadable PR files answer for PR #{pr_number}"]
    changed = [
        str(f.get("filename")) for f in files_payload if isinstance(f, dict) and f.get("filename")
    ]
    if not any(f.startswith(".github/workflows/") for f in changed):
        return 0, [], []
    try:
        runs_payload = fetch(f"repos/{repo}/actions/runs?head_sha={head_sha}&per_page=100")
    except Exception as exc:  # noqa: BLE001
        return 0, [], [f"warning: could not read runs for head {head_sha}: {exc}"]
    runs = runs_payload.get("workflow_runs") if isinstance(runs_payload, dict) else None
    if not isinstance(runs, list):
        return 0, [], [f"warning: unreadable runs answer for head {head_sha}"]
    warnings: list[str] = []
    total_count = runs_payload.get("total_count") if isinstance(runs_payload, dict) else None
    if isinstance(total_count, int) and total_count > len(runs):
        warnings.append(
            f"warning: runs answer truncated ({len(runs)} of {total_count}) for head {head_sha}"
        )
    failures = [
        f"{r.get('path')}: GitHub cannot read this workflow file "
        f"({r.get('html_url')}); repair the file, or merge main if main was "
        "repaired since"
        for r in unreadable_markers(changed, runs)
    ]
    return (1 if failures else 0), failures, warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--pr-number", type=int, required=True)
    parser.add_argument("--head-sha", required=True)
    args = parser.parse_args(argv)
    code, failures, warnings = check(
        repo=args.repo, pr_number=args.pr_number, head_sha=args.head_sha
    )
    for line in warnings:
        print(line, file=sys.stderr)
    for line in failures:
        print(line, file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
