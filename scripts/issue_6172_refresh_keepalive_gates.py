#!/usr/bin/env python3
"""Refresh keepalive pytest gates on issue #6172 and open PRs for Workflows."""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import api_client  # noqa: E402
from scripts import issue_6172_acceptance as acceptance  # noqa: E402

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


def _open_pull_numbers(repo: str, issue_number: int, token: str) -> list[int]:
    if not token:
        return []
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


def resolve_pull_numbers(
    repo: str,
    issue_number: int,
    token: str,
    *,
    head_branch: str,
    pull_numbers: list[int] | None,
) -> list[int]:
    """Combine explicit PR numbers with branch/issue discovery (deduped, stable order)."""
    found: list[int] = []
    for number in pull_numbers or []:
        if number not in found:
            found.append(number)
    for number in _open_pull_numbers_for_branch(repo, head_branch, token):
        if number not in found:
            found.append(number)
    for number in _open_pull_numbers(repo, issue_number, token):
        if number not in found:
            found.append(number)
    return found


def _token() -> str | None:
    for key in ("GITHUB_TOKEN", "GH_TOKEN", "WORKFLOWS_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    return None


def verify_acceptance_gates() -> bool:
    """Run canonical pytest gates; return True only when every gate exits 0."""
    for command in acceptance.GATE_COMMANDS:
        completed = subprocess.run(
            [*shlex.split(command), "-q", "-m", "not slow"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            print(
                f"Gate failed ({completed.returncode}): {command}\n"
                f"{completed.stdout}{completed.stderr}",
                file=sys.stderr,
            )
            return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="PATCH issue #6172 and matching open PRs on GitHub (default: print planned bodies only)",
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

    acceptance_complete = verify_acceptance_gates()
    issue = api_client.fetch_issue(acceptance.REPO, acceptance.ISSUE_NUMBER, token or "")
    body = str(issue.get("body") or "")
    updated_issue = acceptance.issue_body_with_keepalive_gates(
        body,
        acceptance_complete=acceptance_complete,
    )
    pull_numbers = resolve_pull_numbers(
        acceptance.REPO,
        acceptance.ISSUE_NUMBER,
        token or "",
        head_branch=args.head_branch,
        pull_numbers=args.pull_numbers,
    )
    pr_updates: list[tuple[int, str]] = []
    for pull_number in pull_numbers:
        pull = api_client.fetch_pull_request(acceptance.REPO, pull_number, token or "")
        pr_body = str(pull.get("body") or "")
        updated_pr = acceptance.pr_body_with_keepalive_gates(
            pr_body,
            acceptance_complete=acceptance_complete,
        )
        if updated_pr != pr_body:
            pr_updates.append((pull_number, updated_pr))

    if updated_issue == body and not pr_updates:
        print("Issue and open PR bodies already use pytest-backed gates.")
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
