#!/usr/bin/env python3
"""Verify consumer sync PR head and Python CI / python 3.15 on a public GitHub repo."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import UTC, datetime
from typing import Any

import requests

GITHUB_API = "https://api.github.com"
MAINTAINER_68_WORKFLOW = "maint-68-sync-consumer-repos.yml"
PYTHON_CI_JOB_NAME = "Python CI / python 3.15"
SYNC_HEAD_RECORD_MARKER = "<!-- issue-5752/sync-head-record"
SYNC_PR_BODY_MARKER = "workflows-consumer-sync:v1"
USER_AGENT = "workflows-consumer-sync-pr-gate"


def _session(token: str | None = None) -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
        }
    )
    if token:
        session.headers["Authorization"] = f"Bearer {token}"
    return session


def _get_json(session: requests.Session, url: str) -> Any:
    response = session.get(url, timeout=30)
    response.raise_for_status()
    return response.json()


def _post_json(session: requests.Session, url: str, payload: dict[str, Any]) -> tuple[int, Any]:
    response = session.post(url, json=payload, timeout=30)
    body: Any = None
    if response.content:
        try:
            body = response.json()
        except ValueError:
            body = response.text
    return response.status_code, body


def parse_consumer_sync_pr_metadata(body: str) -> dict[str, Any] | None:
    match = re.search(
        rf"<!--\s*{re.escape(SYNC_PR_BODY_MARKER)}\s+(\{{.*?\}})\s*-->",
        body,
        flags=re.DOTALL,
    )
    if not match:
        return None
    try:
        payload = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def source_commit_meets_minimum(source_commit: str, min_source_sha: str) -> bool:
    if source_commit == min_source_sha:
        return True
    # Maint 68 stamps the exact scope head on consumer PRs; accept a shared prefix when
    # comparing against abbreviated display-title references, not PR metadata.
    return (
        len(source_commit) >= 12
        and len(min_source_sha) >= 12
        and source_commit[:12] == min_source_sha[:12]
    )


def pull_request_head(
    session: requests.Session, owner: str, repo: str, pr_number: int
) -> dict[str, Any]:
    payload = _get_json(session, f"{GITHUB_API}/repos/{owner}/{repo}/pulls/{pr_number}")
    head = payload.get("head") if isinstance(payload, dict) else None
    if not isinstance(head, dict) or not isinstance(head.get("sha"), str):
        raise ValueError(f"pull request {pr_number} has no head.sha")
    body = str(payload.get("body") or "") if isinstance(payload, dict) else ""
    sync_meta = parse_consumer_sync_pr_metadata(body)
    result: dict[str, Any] = {
        "sha": head["sha"],
        "ref": head.get("ref"),
        "repo_full_name": f"{owner}/{repo}",
        "pr_number": pr_number,
    }
    if sync_meta is not None:
        result["consumer_sync_metadata"] = sync_meta
    return result


def list_runs_for_commit(
    session: requests.Session, owner: str, repo: str, head_sha: str, *, per_page: int = 15
) -> list[dict[str, Any]]:
    payload = _get_json(
        session,
        f"{GITHUB_API}/repos/{owner}/{repo}/actions/runs?head_sha={head_sha}&per_page={per_page}",
    )
    runs = payload.get("workflow_runs") if isinstance(payload, dict) else None
    if not isinstance(runs, list):
        return []
    return [run for run in runs if isinstance(run, dict)]


def find_ci_run_id(runs: list[dict[str, Any]]) -> int | None:
    for run in runs:
        name = str(run.get("name") or "")
        if name == "CI" and run.get("conclusion") == "success":
            run_id = run.get("id")
            if isinstance(run_id, int):
                return run_id
    return None


def python_ci_315_job(
    session: requests.Session, owner: str, repo: str, run_id: int
) -> dict[str, Any] | None:
    payload = _get_json(
        session, f"{GITHUB_API}/repos/{owner}/{repo}/actions/runs/{run_id}/jobs?per_page=100"
    )
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        return None
    for job in jobs:
        if not isinstance(job, dict):
            continue
        if job.get("name") == PYTHON_CI_JOB_NAME:
            return {
                "job_name": job.get("name"),
                "conclusion": job.get("conclusion"),
                "database_id": job.get("id"),
            }
    return None


def resolve_github_token(cli_token: str | None) -> str | None:
    for candidate in (
        cli_token,
        os.environ.get("GH_TOKEN"),
        os.environ.get("GITHUB_TOKEN"),
        os.environ.get("WORKFLOWS_TOKEN"),
    ):
        if candidate:
            return candidate
    return None


def should_skip_maint_68_dispatch(report: dict[str, Any]) -> str | None:
    """Return a skip reason when maint-68 dispatch would be redundant."""
    tasks = report.get("tasks")
    if isinstance(tasks, dict) and tasks.get("t1_maint_68_and_head_recorded"):
        head = report.get("trip_planner_sync_pr")
        head_sha = head.get("sha") if isinstance(head, dict) else None
        maint = report.get("maint_68_trip_planner_sync")
        run_id = maint.get("run_id") if isinstance(maint, dict) else None
        return (
            f"t1 already satisfied (headSha={head_sha}, maint_68_run_id={run_id})"
            if head_sha
            else "t1 already satisfied"
        )
    return None


def dispatch_maint_68_trip_planner(
    session: requests.Session,
    *,
    consumer: str = "stranske/trip-planner",
    scope_head_sha: str,
    phase: str = "canary",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Trigger Maint 68 for one consumer at an exact Workflows source commit."""
    owner, repo = "stranske", "Workflows"
    url = (
        f"{GITHUB_API}/repos/{owner}/{repo}/actions/workflows/"
        f"{MAINTAINER_68_WORKFLOW}/dispatches"
    )
    status, body = _post_json(
        session,
        url,
        {
            "ref": "main",
            "inputs": {
                "repos": consumer,
                "scope_head_sha": scope_head_sha,
                "phase": phase,
                "dry_run": dry_run,
            },
        },
    )
    return {
        "http_status": status,
        "accepted": status == 204,
        "consumer": consumer,
        "scope_head_sha": scope_head_sha,
        "phase": phase,
        "dry_run": dry_run,
        "response": body,
    }


def format_sync_head_record_comment(
    *,
    head_sha: str,
    workflows_source_sha: str,
    maint_68_run_id: int | None,
    round_label: str,
) -> str:
    ts = datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ")
    maint_line = (
        f"Maint 68 run [stranske/Workflows#{maint_68_run_id}](https://github.com/"
        f"stranske/Workflows/actions/runs/{maint_68_run_id})"
        if maint_68_run_id is not None
        else "Maint 68 run: _(see Workflows actions)_"
    )
    return f"""{SYNC_HEAD_RECORD_MARKER} {round_label} -->
**Workflows #5752 maint-68 refresh status** (keepalive {round_label}, {ts} UTC)

| Field | Value |
|-------|-------|
| `sync/workflows-candidate` headSha | `{head_sha}` |
| Workflows source commit | `{workflows_source_sha}` |
| {maint_line} |
"""


def find_pr_body_sync_head_record(
    head: dict[str, Any],
    *,
    head_sha: str,
    min_source_sha: str,
    expected_branch: str = "sync/workflows-candidate",
) -> dict[str, Any] | None:
    """Maint 68 rewrites the consumer PR body; headSha is the PR head ref."""
    meta = head.get("consumer_sync_metadata")
    if not isinstance(meta, dict):
        return None
    source_commit = str(meta.get("source_commit") or meta.get("source_sha") or "")
    sync_branch = str(meta.get("sync_branch") or "")
    if sync_branch != expected_branch:
        return None
    if head.get("sha") != head_sha:
        return None
    if not source_commit_meets_minimum(source_commit, min_source_sha):
        return None
    run_id = meta.get("run_id")
    parsed_run_id: int | None = (
        int(run_id) if isinstance(run_id, str) and run_id.isdigit() else None
    )
    if parsed_run_id is None and isinstance(run_id, int):
        parsed_run_id = run_id
    return {
        "kind": "pr_body_consumer_sync_metadata",
        "head_sha": head_sha,
        "source_commit": source_commit,
        "sync_branch": sync_branch,
        "maint_68_run_id": parsed_run_id,
    }


def find_sync_head_record(
    session: requests.Session, owner: str, repo: str, pr_number: int, head_sha: str
) -> dict[str, Any] | None:
    url = f"{GITHUB_API}/repos/{owner}/{repo}/issues/{pr_number}/comments?per_page=100"
    payload = _get_json(session, url)
    if not isinstance(payload, list):
        return None
    for comment in reversed(payload):
        if not isinstance(comment, dict):
            continue
        body = str(comment.get("body") or "")
        if SYNC_HEAD_RECORD_MARKER in body and head_sha in body:
            return {
                "comment_id": comment.get("id"),
                "created_at": comment.get("created_at"),
                "url": comment.get("html_url"),
            }
    return None


def post_sync_head_record(
    session: requests.Session,
    owner: str,
    repo: str,
    pr_number: int,
    body: str,
) -> dict[str, Any]:
    url = f"{GITHUB_API}/repos/{owner}/{repo}/issues/{pr_number}/comments"
    status, response = _post_json(session, url, {"body": body})
    return {"http_status": status, "posted": status == 201, "response": response}


def gh_ci_gate_snapshot(
    session: requests.Session, owner: str, repo: str, head_sha: str, *, limit: int = 10
) -> dict[str, Any]:
    """Equivalent to gh run list + gh run view for the CI workflow on head_sha."""
    runs = list_runs_for_commit(session, owner, repo, head_sha, per_page=max(limit, 15))
    run_list = [
        {
            "databaseId": run.get("id"),
            "workflowName": run.get("name"),
            "conclusion": run.get("conclusion"),
        }
        for run in runs[:limit]
    ]
    gate_run_id = find_ci_run_id(runs)
    gate_view: dict[str, Any] | None = None
    if gate_run_id is not None:
        jobs_payload = _get_json(
            session,
            f"{GITHUB_API}/repos/{owner}/{repo}/actions/runs/{gate_run_id}/jobs?per_page=100",
        )
        jobs = jobs_payload.get("jobs") if isinstance(jobs_payload, dict) else []
        if not isinstance(jobs, list):
            jobs = []
        gate_view = {
            "headSha": head_sha,
            "jobs": jobs,
        }
    return {
        "head_sha": head_sha,
        "run_list_command": (
            f"gh run list -R {owner}/{repo} --commit {head_sha} -L {limit} "
            "--json databaseId,workflowName,conclusion"
        ),
        "run_list": run_list,
        "gate_run_id": gate_run_id,
        "gate_view_command": (
            f"gh run view {gate_run_id} -R {owner}/{repo} --json headSha,jobs"
            if gate_run_id is not None
            else None
        ),
        "gate_view": gate_view,
    }


def find_maint_68_trip_planner_sync(
    session: requests.Session,
    workflows_repo: str,
    consumer: str,
    *,
    min_source_sha: str,
    per_page: int = 15,
) -> dict[str, Any] | None:
    """Latest successful Maint 68 canary/dispatch whose title includes min_source_sha prefix."""
    owner, repo = workflows_repo.split("/", 1)
    payload = _get_json(
        session,
        f"{GITHUB_API}/repos/{owner}/{repo}/actions/workflows/"
        f"{MAINTAINER_68_WORKFLOW}/runs?per_page={per_page}",
    )
    runs = payload.get("workflow_runs") if isinstance(payload, dict) else None
    if not isinstance(runs, list):
        return None
    prefix = min_source_sha[:12]
    job_needle = f"Sync {consumer}"
    for run in runs:
        if not isinstance(run, dict) or run.get("conclusion") != "success":
            continue
        title = str(run.get("display_title") or "")
        if prefix not in title and min_source_sha not in title:
            continue
        run_id = run.get("id")
        if not isinstance(run_id, int):
            continue
        jobs_payload = _get_json(
            session,
            f"{GITHUB_API}/repos/{owner}/{repo}/actions/runs/{run_id}/jobs?per_page=100",
        )
        jobs = jobs_payload.get("jobs") if isinstance(jobs_payload, dict) else None
        if not isinstance(jobs, list):
            continue
        for job in jobs:
            if not isinstance(job, dict):
                continue
            if job.get("name") == job_needle and job.get("conclusion") == "success":
                return {
                    "run_id": run_id,
                    "workflows_head_sha": run.get("head_sha"),
                    "display_title": title,
                    "sync_job_id": job.get("id"),
                    "min_source_sha": min_source_sha,
                }
    return None


def build_trip_planner_refresh_report(
    session: requests.Session,
    *,
    pr_number: int = 2098,
    min_workflows_source_sha: str,
    stale_head_sha: str | None = None,
) -> dict[str, Any]:
    head = pull_request_head(session, "stranske", "trip-planner", pr_number)
    runs = list_runs_for_commit(session, "stranske", "trip-planner", head["sha"])
    ci_run_id = find_ci_run_id(runs)
    python_job = (
        python_ci_315_job(session, "stranske", "trip-planner", ci_run_id)
        if ci_run_id is not None
        else None
    )
    maint_68 = find_maint_68_trip_planner_sync(
        session,
        "stranske/Workflows",
        "stranske/trip-planner",
        min_source_sha=min_workflows_source_sha,
    )
    refreshed = stale_head_sha is not None and head["sha"] != stale_head_sha
    head_record_comment = find_sync_head_record(
        session, "stranske", "trip-planner", pr_number, head["sha"]
    )
    head_record_body = find_pr_body_sync_head_record(
        head, head_sha=head["sha"], min_source_sha=min_workflows_source_sha
    )
    head_record = head_record_comment or head_record_body
    gh_ci = gh_ci_gate_snapshot(session, "stranske", "trip-planner", head["sha"])
    return {
        "trip_planner_sync_pr": head,
        "stale_head_sha": stale_head_sha,
        "head_refreshed_since_stale": refreshed if stale_head_sha else None,
        "maint_68_trip_planner_sync": maint_68,
        "sync_head_record_on_pr": head_record,
        "sync_head_record_comment": head_record_comment,
        "sync_head_record_pr_body": head_record_body,
        "gh_ci_gate_snapshot": gh_ci,
        "ci_run_id": ci_run_id,
        "python_ci_python_3_15": python_job,
        "tasks": {
            "t1_maint_68_and_head_recorded": bool(
                maint_68 and (refreshed or stale_head_sha is None) and head_record is not None
            ),
            "t2_python_ci_315_success": python_job is not None
            and python_job.get("conclusion") == "success",
            "t2_gh_commands_reflected": gh_ci.get("gate_run_id") is not None
            and gh_ci.get("gate_view") is not None,
        },
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--min-workflows-source-sha",
        default="47a8a89659695a0281f9beca207001ec532da4ee",
        help="Maint 68 display title must reference this Workflows source commit (or newer).",
    )
    parser.add_argument(
        "--stale-head-sha",
        default="c6c8373785c99d26e72114472b9c6d4789ef7d62",
        help="Prior sync/workflows-candidate head before maint-68 refresh (#5752).",
    )
    parser.add_argument("--pr-number", type=int, default=2098)
    parser.add_argument("--github-token", default="", help="Optional token for higher rate limits.")
    parser.add_argument(
        "--dispatch-maint-68",
        action="store_true",
        help="POST workflow_dispatch for stranske/trip-planner at --min-workflows-source-sha.",
    )
    parser.add_argument(
        "--record-pr-comment",
        action="store_true",
        help="Post keepalive sync-head-record comment on trip-planner PR when token is set.",
    )
    parser.add_argument(
        "--record-round-label",
        default="post-47a8a896-refresh",
        help="Label embedded in the PR head-record comment marker.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    token = resolve_github_token(args.github_token or None)
    session = _session(token)
    extras: dict[str, Any] = {}
    report = build_trip_planner_refresh_report(
        session,
        pr_number=args.pr_number,
        min_workflows_source_sha=args.min_workflows_source_sha,
        stale_head_sha=args.stale_head_sha or None,
    )
    if args.dispatch_maint_68:
        skip_reason = should_skip_maint_68_dispatch(report)
        if skip_reason:
            extras["maint_68_dispatch"] = {"skipped": True, "reason": skip_reason}
        elif not token:
            extras["maint_68_dispatch"] = {
                "skipped": True,
                "reason": "GITHUB_TOKEN or GH_TOKEN required for workflow_dispatch",
            }
        else:
            extras["maint_68_dispatch"] = dispatch_maint_68_trip_planner(
                session, scope_head_sha=args.min_workflows_source_sha
            )
    if args.record_pr_comment:
        head_sha = report["trip_planner_sync_pr"]["sha"]
        if report.get("sync_head_record_on_pr"):
            extras["pr_head_record"] = {
                "skipped": True,
                "reason": "comment already present",
                "existing": report["sync_head_record_on_pr"],
            }
        elif not token:
            extras["pr_head_record"] = {
                "skipped": True,
                "reason": "GITHUB_TOKEN or GH_TOKEN required to post issue comment",
            }
        else:
            maint_run_id = (report.get("maint_68_trip_planner_sync") or {}).get("run_id")
            body = format_sync_head_record_comment(
                head_sha=head_sha,
                workflows_source_sha=args.min_workflows_source_sha,
                maint_68_run_id=maint_run_id if isinstance(maint_run_id, int) else None,
                round_label=args.record_round_label,
            )
            posted = post_sync_head_record(
                session, "stranske", "trip-planner", args.pr_number, body
            )
            extras["pr_head_record"] = posted
            if posted.get("posted"):
                report = build_trip_planner_refresh_report(
                    session,
                    pr_number=args.pr_number,
                    min_workflows_source_sha=args.min_workflows_source_sha,
                    stale_head_sha=args.stale_head_sha or None,
                )
    if extras:
        report["actions"] = extras
    print(json.dumps(report, indent=2, sort_keys=True))
    task_values = list(report["tasks"].values())
    return 0 if task_values and all(task_values) else 1


if __name__ == "__main__":
    sys.exit(main())
