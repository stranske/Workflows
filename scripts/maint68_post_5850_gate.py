"""Verify post-merge Maint 68 success after Workflows#5850 (trip-planner skip_repos).

Workflows#5859 requires at least one completed ``maint-68-sync-consumer-repos.yml`` run
on or after the #5850 merge commit so canary sync PR stranske/trip-planner#2098 can
regenerate without overwriting Python 3.15 pin surfaces.

CLI::

    python -m scripts.maint68_post_5850_gate
    python -m scripts.maint68_post_5850_gate --json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
from dataclasses import dataclass
from pathlib import Path

from scripts import tp2098_named_gate
from scripts.api_client import request_json_once

WORKFLOWS_REPO = "stranske/Workflows"
WORKFLOWS_5850_MERGE_SHA = "08dda16088d7ccb13e8f6be627efa8cb314d84d2"
WORKFLOWS_5850_MERGED_AT = "2026-12-09T20:51:04Z"
MAINT68_WORKFLOW = "maint-68-sync-consumer-repos.yml"


@dataclass(frozen=True)
class Maint68Post5850State:
    success_runs_after_merge: tuple[int, ...]
    post_fix_success_runs_after_merge: tuple[int, ...]
    latest_success_run_id: int | None
    latest_success_head_sha: str | None
    latest_success_created_at: str | None
    latest_success_head_is_post_fix: bool

    @property
    def observed(self) -> bool:
        return bool(self.post_fix_success_runs_after_merge)


def _maint68_run_used_post_5850_source(head_sha: str) -> bool:
    repo_root = Path(__file__).resolve().parents[1]
    return tp2098_named_gate.source_is_post_fix(head_sha, repo_root=repo_root)


def _github_token() -> str | None:
    for key in ("GITHUB_TOKEN", "GH_TOKEN", "WORKFLOWS_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    return None


def fetch_maint68_post_5850_state(token: str | None = None) -> Maint68Post5850State:
    auth = token or _github_token()
    owner, repo = WORKFLOWS_REPO.split("/", 1)
    payload = request_json_once(
        "GET",
        f"/repos/{owner}/{repo}/actions/workflows/{MAINT68_WORKFLOW}/runs?per_page=30",
        auth,
    )
    runs = payload.get("workflow_runs") or []
    successes: list[tuple[int, str, str]] = []
    post_fix_successes: list[tuple[int, str, str]] = []
    for run in runs:
        if run.get("conclusion") != "success":
            continue
        created_at = str(run.get("created_at") or "")
        if created_at <= WORKFLOWS_5850_MERGED_AT:
            continue
        row = (int(run["id"]), str(run.get("head_sha") or ""), created_at)
        successes.append(row)
        if _maint68_run_used_post_5850_source(row[1]):
            post_fix_successes.append(row)
    run_ids = tuple(run_id for run_id, _, _ in successes)
    post_fix_run_ids = tuple(run_id for run_id, _, _ in post_fix_successes)
    latest = post_fix_successes[0] if post_fix_successes else None
    return Maint68Post5850State(
        success_runs_after_merge=run_ids,
        post_fix_success_runs_after_merge=post_fix_run_ids,
        latest_success_run_id=latest[0] if latest else None,
        latest_success_head_sha=latest[1] if latest else None,
        latest_success_created_at=latest[2] if latest else None,
        latest_success_head_is_post_fix=bool(latest),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=("Exit 0 when at least one Maint 68 run succeeded after Workflows#5850 merged.")
    )
    parser.add_argument("--json", action="store_true", help="Print state JSON on stdout")
    args = parser.parse_args(argv)
    try:
        state = fetch_maint68_post_5850_state()
    except (urllib.error.URLError, OSError, RuntimeError) as exc:
        print(f"maint68-post-5850-gate: GitHub API error: {exc}", file=sys.stderr)
        return 2

    payload = {
        "workflows_5850_merge_sha": WORKFLOWS_5850_MERGE_SHA,
        "workflows_5850_merged_at": WORKFLOWS_5850_MERGED_AT,
        "observed": state.observed,
        "success_run_count": len(state.success_runs_after_merge),
        "success_run_ids": list(state.success_runs_after_merge),
        "post_fix_success_run_count": len(state.post_fix_success_runs_after_merge),
        "post_fix_success_run_ids": list(state.post_fix_success_runs_after_merge),
        "latest_success_run_id": state.latest_success_run_id,
        "latest_success_head_sha": state.latest_success_head_sha,
        "latest_success_created_at": state.latest_success_created_at,
        "latest_success_head_is_post_fix": state.latest_success_head_is_post_fix,
    }
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif state.observed:
        print(
            "observed: Maint 68 succeeded after #5850 merge "
            f"(latest run {state.latest_success_run_id})"
        )
    else:
        print(
            f"pending: no successful Maint 68 run after {WORKFLOWS_5850_MERGED_AT}",
            file=sys.stderr,
        )
    return 0 if state.observed else 1


if __name__ == "__main__":
    raise SystemExit(main())
