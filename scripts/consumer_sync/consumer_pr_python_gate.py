#!/usr/bin/env python3
"""Verify consumer sync PR head and Python CI / python 3.15 on a public GitHub repo."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import requests

GITHUB_API = "https://api.github.com"
MAINTAINER_68_WORKFLOW = "maint-68-sync-consumer-repos.yml"
PYTHON_CI_JOB_NAME = "Python CI / python 3.15"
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


def pull_request_head(
    session: requests.Session, owner: str, repo: str, pr_number: int
) -> dict[str, Any]:
    payload = _get_json(session, f"{GITHUB_API}/repos/{owner}/{repo}/pulls/{pr_number}")
    head = payload.get("head") if isinstance(payload, dict) else None
    if not isinstance(head, dict) or not isinstance(head.get("sha"), str):
        raise ValueError(f"pull request {pr_number} has no head.sha")
    return {
        "sha": head["sha"],
        "ref": head.get("ref"),
        "repo_full_name": f"{owner}/{repo}",
        "pr_number": pr_number,
    }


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
    return {
        "trip_planner_sync_pr": head,
        "stale_head_sha": stale_head_sha,
        "head_refreshed_since_stale": refreshed if stale_head_sha else None,
        "maint_68_trip_planner_sync": maint_68,
        "ci_run_id": ci_run_id,
        "python_ci_python_3_15": python_job,
        "tasks": {
            "t1_maint_68_and_head_recorded": bool(
                maint_68 and (refreshed or stale_head_sha is None)
            ),
            "t2_python_ci_315_success": python_job is not None
            and python_job.get("conclusion") == "success",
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
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    token = args.github_token or None
    session = _session(token)
    report = build_trip_planner_refresh_report(
        session,
        pr_number=args.pr_number,
        min_workflows_source_sha=args.min_workflows_source_sha,
        stale_head_sha=args.stale_head_sha or None,
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if all(report["tasks"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
