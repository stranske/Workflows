#!/usr/bin/env python3
"""Refresh GitHub issue #6358 tasks and acceptance criteria for keepalive gates."""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from urllib.parse import quote

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts import api_client  # noqa: E402
from scripts import issue_6358_acceptance as acceptance  # noqa: E402
from scripts.runner_lib.acceptance_gate import extract_commands  # noqa: E402

DEFAULT_HEAD_BRANCH = "claude/issue-6358"

_CLOSES_ISSUE_RE = re.compile(r"(?i)\bcloses\s+#(?P<num>\d+)\b")


def _body_closes_issue(body: str, issue_number: int) -> bool:
    return any(int(m.group("num")) == issue_number for m in _CLOSES_ISSUE_RE.finditer(body))


def _open_pull_numbers_for_branch(repo: str, head_branch: str, token: str) -> list[int]:
    """List open PRs whose head branch matches ``head_branch`` (search API or public pulls list)."""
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


def resolve_pull_numbers(
    repo: str,
    token: str,
    *,
    head_branch: str,
    pull_numbers: list[int] | None,
) -> list[int]:
    """Combine explicit PR numbers with branch discovery (deduped, stable order)."""
    found: list[int] = []
    for number in pull_numbers or []:
        if number not in found:
            found.append(number)
    for number in _open_pull_numbers_for_branch(repo, head_branch, token):
        if number not in found:
            found.append(number)
    return found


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
        help="PATCH issue #6358 on GitHub (default: print planned body diff only)",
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
        help="Explicit PR number to refresh (repeatable); also discovers open PRs for --head-branch",
    )
    args = parser.parse_args(argv)

    token = _token()
    if args.apply and not token:
        print("GITHUB_TOKEN, GH_TOKEN, or WORKFLOWS_TOKEN is required for --apply", file=sys.stderr)
        return 2

    issue = api_client.fetch_issue(acceptance.REPO, acceptance.ISSUE_NUMBER, token or "")
    body = str(issue.get("body") or "")
    updated_issue = acceptance.issue_body_with_keepalive_gates(body)
    explicit_pulls = set(args.pull_numbers or [])
    pull_numbers = resolve_pull_numbers(
        acceptance.REPO,
        token or "",
        head_branch=args.head_branch,
        pull_numbers=args.pull_numbers,
    )
    pr_updates: list[tuple[int, str]] = []
    for pull_number in pull_numbers:
        pull = api_client.fetch_pull_request(acceptance.REPO, pull_number, token)
        pr_body = str(pull.get("body") or "")
        if pull_number not in explicit_pulls and not _body_closes_issue(
            pr_body,
            acceptance.ISSUE_NUMBER,
        ):
            continue
        updated_pr = acceptance.pr_body_with_keepalive_gates(pr_body)
        if updated_pr == pr_body:
            continue
        if not extract_commands(updated_pr):
            print(
                f"PR #{pull_number}: patched body has no extractable keepalive gates; skipping PATCH.",
                file=sys.stderr,
            )
            continue
        pr_updates.append((pull_number, updated_pr))

    issue_has_gates = bool(extract_commands(updated_issue))
    if updated_issue == body and not pr_updates:
        if issue_has_gates:
            print("Issue and open PR bodies already have keepalive gate wording.")
            return 0
        print(
            "Refresh did not change bodies and the issue body has no extractable keepalive gates.",
            file=sys.stderr,
        )
        return 1

    if not args.apply:
        if updated_issue == body and pr_updates:
            print(
                f"Issue #{acceptance.ISSUE_NUMBER} already has keepalive gate wording; "
                f"refreshing PR(s): {', '.join(f'#{n}' for n, _ in pr_updates)}.",
                file=sys.stderr,
            )
        if updated_issue != body:
            print("--- issue body ---")
            print(updated_issue)
        for pull_number, updated_pr in pr_updates:
            print(f"--- PR #{pull_number} body ---")
            print(updated_pr)
        print("\n(dry-run; pass --apply to update GitHub)", file=sys.stderr)
        return 0

    if updated_issue != body:
        if not extract_commands(updated_issue):
            print(
                "Patched issue body has no extractable keepalive gates; refusing PATCH.",
                file=sys.stderr,
            )
            return 1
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
