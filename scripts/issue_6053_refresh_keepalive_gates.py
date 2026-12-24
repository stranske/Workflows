#!/usr/bin/env python3
"""Refresh GitHub issue #6053 tasks and acceptance criteria for keepalive gates."""

from __future__ import annotations

import argparse
import os
import sys
from urllib.parse import quote

from scripts import api_client
from scripts.runner_lib import issue_6053_acceptance as acceptance


def _open_pull_numbers(repo: str, issue_number: int, token: str) -> list[int]:
    query = quote(f"repo:{repo} type:pr state:open {issue_number} in:body")
    data = api_client.request_json_once("GET", f"/search/issues?q={query}&per_page=20", token)
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    numbers: list[int] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        number = item.get("number")
        if isinstance(number, int) and number not in numbers:
            numbers.append(number)
    return numbers


def _token() -> str | None:
    for key in ("GITHUB_TOKEN", "GH_TOKEN", "WORKFLOWS_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="PATCH issue #6053 on GitHub (default: print planned body diff only)",
    )
    args = parser.parse_args(argv)

    token = _token()
    if args.apply and not token:
        print("GITHUB_TOKEN, GH_TOKEN, or WORKFLOWS_TOKEN is required for --apply", file=sys.stderr)
        return 2

    issue = api_client.fetch_issue(acceptance.REPO, acceptance.ISSUE_NUMBER, token or "")
    body = str(issue.get("body") or "")
    updated_issue = acceptance.issue_body_with_keepalive_gates(body)
    pull_numbers = (
        _open_pull_numbers(acceptance.REPO, acceptance.ISSUE_NUMBER, token) if token else []
    )
    pr_updates: list[tuple[int, str]] = []
    for pull_number in pull_numbers:
        pull = api_client.fetch_pull_request(acceptance.REPO, pull_number, token)
        pr_body = str(pull.get("body") or "")
        updated_pr = acceptance.pr_body_with_keepalive_gates(pr_body)
        if updated_pr != pr_body:
            pr_updates.append((pull_number, updated_pr))

    if updated_issue == body and not pr_updates:
        print("Issue and open PR bodies already have keepalive gate wording.")
        return 0

    if not args.apply:
        if updated_issue != body:
            print("--- issue body ---")
            print(updated_issue)
        for pull_number, updated_pr in pr_updates:
            print(f"--- PR #{pull_number} body ---")
            print(updated_pr)
        print("\n(dry-run; pass --apply to update GitHub)", file=sys.stderr)
        return 0

    if updated_issue != body:
        api_client.request_json_once(
            "PATCH",
            f"/repos/{acceptance.REPO}/issues/{acceptance.ISSUE_NUMBER}",
            token,
            {"body": updated_issue},
        )
        print(f"Updated {acceptance.REPO} issue #{acceptance.ISSUE_NUMBER}.")
    for pull_number, updated_pr in pr_updates:
        api_client.request_json_once(
            "PATCH",
            f"/repos/{acceptance.REPO}/pulls/{pull_number}",
            token,
            {"body": updated_pr},
        )
        print(f"Updated {acceptance.REPO} PR #{pull_number}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
