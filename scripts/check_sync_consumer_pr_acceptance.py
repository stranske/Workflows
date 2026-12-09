#!/usr/bin/env python3
"""Live acceptance probes for Trend_Model_Project#6300 (Workflows issue #5836)."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import api_client  # noqa: E402
from scripts.runner_lib import sync_consumer_pr_acceptance as scpa  # noqa: E402

WORKFLOWS_REPO = "stranske/Workflows"
MAINT71_WORKFLOW = "maint-71-merge-sync-prs.yml"


def _github_token() -> str:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        return token
    result = subprocess.run(
        ["gh", "auth", "token"],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _graphql(query: str, token: str) -> dict[str, Any]:
    payload = api_client._request_json(
        "POST", f"{api_client.GITHUB_API}/graphql", token, {"query": query}
    )
    if not isinstance(payload, dict):
        raise RuntimeError("GraphQL response is not a JSON object")
    if payload.get("errors"):
        raise RuntimeError(f"GraphQL errors: {payload['errors']}")
    return payload


def fetch_consumer_pr_graphql(token: str) -> dict[str, Any]:
    return _graphql(scpa.CONSUMER_PR_ACCEPTANCE_QUERY, token)


def probe_consumer_pr(token: str) -> tuple[bool, list[str], dict[str, Any]]:
    payload = fetch_consumer_pr_graphql(token)
    ok, reasons = scpa.evaluate_consumer_pr_graphql(payload)
    pull_request = scpa.parse_graphql_pull_request(payload)
    threads = pull_request.get("reviewThreads", {}).get("nodes", [])
    thread_summaries: list[dict[str, Any]] = []
    if isinstance(threads, list):
        for node in threads:
            if not isinstance(node, dict):
                continue
            comment_nodes = (node.get("comments") or {}).get("nodes") or []
            first_comment = comment_nodes[0] if comment_nodes else {}
            thread_summaries.append(
                {
                    "path": node.get("path"),
                    "isResolved": node.get("isResolved"),
                    "comment_url": (
                        first_comment.get("url") if isinstance(first_comment, dict) else None
                    ),
                },
            )
    details = {
        "head_ref_oid": str(pull_request.get("headRefOid") or ""),
        "review_threads": thread_summaries,
    }
    return ok, reasons, details


def _latest_maint71_run(token: str) -> dict[str, Any]:
    owner, repo = WORKFLOWS_REPO.split("/", 1)
    path = f"/repos/{owner}/{repo}/actions/workflows/{MAINT71_WORKFLOW}/runs?per_page=1"
    data = api_client._request_json("GET", f"{api_client.GITHUB_API}{path}", token, payload=None)
    if not isinstance(data, dict):
        raise RuntimeError("workflow runs response is not a JSON object")
    runs = data.get("workflow_runs")
    if not isinstance(runs, list) or not runs:
        raise RuntimeError("no maint-71 workflow runs found")
    run = runs[0]
    if not isinstance(run, dict):
        raise RuntimeError("workflow run entry is not an object")
    return run


def _maint71_run_log(database_id: int, token: str) -> str:
    env = {**os.environ, "GH_TOKEN": token}
    result = subprocess.run(
        [
            "gh",
            "run",
            "view",
            str(database_id),
            "--repo",
            WORKFLOWS_REPO,
            "--log",
        ],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    return result.stdout


def probe_maint71(token: str) -> tuple[bool, list[str], dict[str, Any]]:
    run = _latest_maint71_run(token)
    database_id = int(run["id"])
    conclusion = str(run.get("conclusion") or "")
    log_text = _maint71_run_log(database_id, token)
    ok, reasons = scpa.evaluate_maint71_run(conclusion, log_text)
    details = {
        "database_id": database_id,
        "conclusion": conclusion,
        "mentions_consumer_pr": scpa.CONSUMER_PR_REF in log_text,
        "mentions_blocked_discussion": scpa.BLOCKED_DISCUSSION_ID in log_text,
    }
    return ok, reasons, details


def _all_issue_comments(repo: str, issue_number: int, token: str) -> list[dict[str, Any]]:
    comments: list[dict[str, Any]] = []
    page = 1
    while True:
        owner, name = repo.split("/", 1)
        path = f"/repos/{owner}/{name}/issues/{issue_number}/comments" f"?per_page=100&page={page}"
        batch = api_client._request_json(
            "GET", f"{api_client.GITHUB_API}{path}", token, payload=None
        )
        if not isinstance(batch, list) or not batch:
            break
        comments.extend(item for item in batch if isinstance(item, dict))
        if len(batch) < 100:
            break
        page += 1
    return comments


def probe_handoff_timing(token: str) -> tuple[bool, list[str], dict[str, Any]]:
    comments = _all_issue_comments(scpa.HANDOFF_ISSUE, scpa.HANDOFF_ISSUE_NUMBER, token)
    payload = fetch_consumer_pr_graphql(token)
    return scpa.evaluate_handoff_timing(comments, payload)


def _run_probe(name: str, ok: bool, reasons: list[str]) -> int:
    if ok:
        print(f"{name}: PASS")
        return 0
    print(f"{name}: FAIL", file=sys.stderr)
    for reason in reasons:
        print(f"  - {reason}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "probe",
        nargs="?",
        choices=("consumer-pr", "maint71", "handoff-timing", "all"),
        default="all",
        help="which live probe to run (default: all)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit structured JSON instead of human-readable lines",
    )
    args = parser.parse_args(argv)

    try:
        token = _github_token()
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"GitHub authentication required: {exc}", file=sys.stderr)
        return 2

    probes = {
        "consumer-pr": probe_consumer_pr,
        "maint71": probe_maint71,
        "handoff-timing": probe_handoff_timing,
    }
    selected = list(probes) if args.probe == "all" else [args.probe]

    results: dict[str, Any] = {}
    exit_code = 0
    for name in selected:
        ok, reasons, details = probes[name](token)
        results[name] = {"ok": ok, "reasons": reasons, "details": details}
        if not args.json:
            exit_code = max(exit_code, _run_probe(name, ok, reasons))
            if name == "handoff-timing" and details.get("handoff_created_at"):
                print(
                    "handoff-timing: "
                    f"handoff_created_at={details['handoff_created_at']} "
                    f"head_committed_at={details.get('head_committed_at')} "
                    f"head_ref_oid={details.get('head_ref_oid')}",
                )

    if args.json:
        print(json.dumps({"probes": results}, indent=2))
        exit_code = 0 if all(item["ok"] for item in results.values()) else 1

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
