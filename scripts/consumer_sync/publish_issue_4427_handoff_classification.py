#!/usr/bin/env python3
"""Classify sync-core handoffs on Workflows #4427 and post an idempotent summary comment."""

from __future__ import annotations

import argparse
import os
import sys

from scripts import api_client
from scripts.consumer_sync.classify_sync_core_handoff import (
    build_handoff_classification_body,
    classification_comment_posted,
    list_sync_core_handoff_rows,
    wrap_classification_comment,
)

WORKFLOWS_REPO = "stranske/Workflows"
WORKFLOWS_ISSUE = 4427
TRIP_PLANNER_REPO = "stranske/trip-planner"
TRIP_PLANNER_HANDOFF_ISSUE = 2131
TRIP_PLANNER_FINGERPRINT = "e5f5f3fff988"
TRIP_PLANNER_FOLLOW_UP_ISSUE = 2133


def _resolve_token() -> str:
    for key in ("GH_TOKEN", "WORKFLOWS_TOKEN", "GITHUB_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    raise SystemExit(
        "GitHub token required: set GH_TOKEN, WORKFLOWS_TOKEN, or GITHUB_TOKEN before running."
    )


def _issue_html_url(repo: str, issue_number: int) -> str:
    owner, name = repo.split("/", 1)
    return f"https://github.com/{owner}/{name}/issues/{issue_number}"


def _open_issue_url(repo: str, issue_number: int, token: str) -> str | None:
    try:
        issue = api_client.fetch_issue(repo, issue_number, token)
    except RuntimeError:
        return None
    if isinstance(issue, dict) and not issue.get("pull_request"):
        return str(issue.get("html_url") or _issue_html_url(repo, issue_number))
    return None


def resolve_trip_planner_follow_up(token: str) -> str:
    """Return the HTML URL for the consumer follow-up issue (existing or created)."""
    for issue_number in (TRIP_PLANNER_FOLLOW_UP_ISSUE, TRIP_PLANNER_HANDOFF_ISSUE):
        url = _open_issue_url(TRIP_PLANNER_REPO, issue_number, token)
        if url:
            return url

    title = (
        f"Maint 52 pages-wasm-demo pytest alignment (Workflows #4427 fp={TRIP_PLANNER_FINGERPRINT})"
    )
    body = (
        f"Tracks consumer repair for stranske/trip-planner#{TRIP_PLANNER_HANDOFF_ISSUE} while "
        f"sync-core posts handoffs on [Workflows #{WORKFLOWS_ISSUE}]({_issue_html_url(WORKFLOWS_REPO, WORKFLOWS_ISSUE)}) "
        f"under fingerprint `{TRIP_PLANNER_FINGERPRINT}`."
    )
    created = api_client.create_issue(TRIP_PLANNER_REPO, token, title, body, None)
    number = int(created["number"])
    return str(created.get("html_url") or _issue_html_url(TRIP_PLANNER_REPO, number))


def publish(
    token: str,
    *,
    dry_run: bool = False,
    issue_number: int = WORKFLOWS_ISSUE,
    repo: str = WORKFLOWS_REPO,
) -> str:
    comments = api_client.fetch_issue_comments(repo, issue_number, token)
    rows = list_sync_core_handoff_rows(comments)
    follow_ups: dict[str, str] = {}
    if any(row.bucket == "other_consumer" and row.consumer_repo == "trip-planner" for row in rows):
        follow_ups["trip-planner"] = resolve_trip_planner_follow_up(token)

    body = build_handoff_classification_body(
        rows,
        workflows_issue=issue_number,
        consumer_follow_ups=follow_ups,
    )
    wrapped = wrap_classification_comment(body)
    if classification_comment_posted(comments, body):
        return "classification comment already present; no post"
    if dry_run:
        return wrapped
    api_client.create_issue_comment(repo, issue_number, token, wrapped)
    return "classification comment posted"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run", action="store_true", help="Print the comment body without posting."
    )
    parser.add_argument("--issue", type=int, default=WORKFLOWS_ISSUE)
    parser.add_argument("--repo", default=WORKFLOWS_REPO)
    args = parser.parse_args(argv)
    token = _resolve_token()
    result = publish(token, dry_run=args.dry_run, issue_number=args.issue, repo=args.repo)
    print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
