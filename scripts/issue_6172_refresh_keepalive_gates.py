#!/usr/bin/env python3
"""Refresh keepalive pytest gates on open PRs for Workflows #6172."""

from __future__ import annotations

import argparse
import os
import sys
from urllib.parse import quote

from scripts import api_client
from scripts import issue_6172_acceptance as acceptance

DEFAULT_HEAD_BRANCH = "orch/issue-6172"


def _open_pull_numbers_for_branch(repo: str, head_branch: str, token: str) -> list[int]:
    owner, _name = repo.split("/", 1)
    if token:
        query = quote(f"repo:{repo} type:pr state:open head:{head_branch}")
        data = api_client.request_json_once("GET", f"/search/issues?q={query}&per_page=10", token)
        items = data.get("items") if isinstance(data, dict) else None
        if isinstance(items, list):
            numbers = [
                item["number"]
                for item in items
                if isinstance(item, dict) and isinstance(item.get("number"), int)
            ]
            if numbers:
                return numbers
    pulls = api_client.request_json_once(
        "GET",
        f"/repos/{repo}/pulls?state=open&head={owner}:{head_branch}&per_page=10",
        token or "",
    )
    if not isinstance(pulls, list):
        return []
    numbers: list[int] = []
    for pull in pulls:
        if isinstance(pull, dict):
            number = pull.get("number")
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
        help="PATCH matching open PRs on GitHub (default: print planned body only)",
    )
    parser.add_argument(
        "--head-branch",
        default=DEFAULT_HEAD_BRANCH,
        help=f"Head branch for open PR discovery (default: {DEFAULT_HEAD_BRANCH})",
    )
    parser.add_argument(
        "--pull-number",
        action="append",
        type=int,
        dest="pull_numbers",
        metavar="N",
        help="Explicit PR number to refresh (repeatable)",
    )
    args = parser.parse_args(argv)

    token = _token()
    if args.apply and not token:
        print("GITHUB_TOKEN, GH_TOKEN, or WORKFLOWS_TOKEN is required for --apply", file=sys.stderr)
        return 2

    pull_numbers = list(args.pull_numbers or [])
    for number in _open_pull_numbers_for_branch(acceptance.REPO, args.head_branch, token or ""):
        if number not in pull_numbers:
            pull_numbers.append(number)

    if not pull_numbers:
        print(f"No open PRs found for branch {args.head_branch!r}.", file=sys.stderr)
        return 1

    pr_updates: list[tuple[int, str]] = []
    for pull_number in pull_numbers:
        pull = api_client.fetch_pull_request(acceptance.REPO, pull_number, token or "")
        pr_body = str(pull.get("body") or "")
        updated_pr = acceptance.pr_body_with_keepalive_gates(pr_body)
        if updated_pr != pr_body:
            pr_updates.append((pull_number, updated_pr))

    if not pr_updates:
        print("Open PR acceptance sections already use pytest-backed gates.")
        return 0

    if not args.apply:
        for pull_number, updated_pr in pr_updates:
            print(f"--- PR #{pull_number} body ---")
            print(updated_pr)
        print("\n(dry-run; pass --apply to update GitHub)", file=sys.stderr)
        return 0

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
