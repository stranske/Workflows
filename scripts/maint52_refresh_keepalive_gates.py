#!/usr/bin/env python3
"""Reconcile Maint 52 task-1 / AC-1 checkboxes on open PRs (Workflows#6115 / #6231)."""

from __future__ import annotations

import argparse
import os
import sys
from urllib.parse import quote

from scripts import api_client
from scripts import maint52_wave_acceptance as acceptance
from scripts import maint52_wave_verify as verify

REPO = "stranske/Workflows"
ISSUE_NUMBER = 6231
DEFAULT_HEAD_BRANCH = "orch/issue-6231"

_TASK1_EVIDENCE_START = "<!-- maint52-task1-evidence:start -->"
_TASK1_EVIDENCE_END = "<!-- maint52-task1-evidence:end -->"


def _token() -> str | None:
    for key in ("GITHUB_TOKEN", "GH_TOKEN", "WORKFLOWS_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    return None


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


def resolve_pull_numbers(
    repo: str,
    token: str,
    *,
    head_branch: str,
    pull_numbers: list[int] | None,
) -> list[int]:
    found: list[int] = []
    for number in pull_numbers or []:
        if number not in found:
            found.append(number)
    for number in _open_pull_numbers_for_branch(repo, head_branch, token):
        if number not in found:
            found.append(number)
    env_pr = os.environ.get("CURSOR_PR_NUMBER", "").strip()
    if env_pr.isdigit():
        number = int(env_pr)
        if number not in found:
            found.append(number)
    return found


def pr_body_with_task1_evidence(body: str, report: dict[str, object], *, repo: str) -> str:
    meets = bool(report.get("live_wave_meets_acceptance"))
    updated = acceptance.pr_body_with_live_wave_gate_state(body, live_wave_meets_acceptance=meets)
    evidence = verify.format_task1_evidence_markdown(report, repo=repo)
    block = f"{_TASK1_EVIDENCE_START}\n{evidence}\n{_TASK1_EVIDENCE_END}"
    if _TASK1_EVIDENCE_START in updated and _TASK1_EVIDENCE_END in updated:
        start = updated.index(_TASK1_EVIDENCE_START)
        end = updated.index(_TASK1_EVIDENCE_END) + len(_TASK1_EVIDENCE_END)
        updated = updated[:start] + block + updated[end:]
    else:
        suffix = "\n" if not updated.endswith("\n") else ""
        updated = f"{updated}{suffix}\n{block}\n"
    return updated


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="PATCH open PR bodies on GitHub (default: dry-run print only)",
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
    parser.add_argument(
        "--offline-report-file",
        type=str,
        default=None,
        help="Use a saved maint52_wave_verify --json report instead of live API",
    )
    args = parser.parse_args(argv)

    token = _token()
    if args.apply and not token:
        print("GITHUB_TOKEN, GH_TOKEN, or WORKFLOWS_TOKEN is required for --apply", file=sys.stderr)
        return 2

    if args.offline_report_file:
        import json
        from pathlib import Path

        report = json.loads(Path(args.offline_report_file).read_text(encoding="utf-8"))
    else:
        try:
            report = verify.build_live_wave_report(REPO, token=token)
        except RuntimeError as exc:
            print(f"Maint 52 live report failed: {exc}", file=sys.stderr)
            return 1

    pull_numbers = resolve_pull_numbers(
        REPO,
        token or "",
        head_branch=args.head_branch,
        pull_numbers=args.pull_numbers,
    )
    if not pull_numbers:
        print(f"No open PRs found for head branch {args.head_branch!r}.", file=sys.stderr)
        return 1

    pr_updates: list[tuple[int, str]] = []
    for pull_number in pull_numbers:
        pull = api_client.fetch_pull_request(REPO, pull_number, token or "")
        pr_body = str(pull.get("body") or "")
        updated_pr = pr_body_with_task1_evidence(pr_body, report, repo=REPO)
        if updated_pr != pr_body:
            pr_updates.append((pull_number, updated_pr))

    if not pr_updates:
        print("Open PR bodies already match Maint 52 task-1 gate state and evidence.")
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
            f"/repos/{REPO}/pulls/{pull_number}",
            token,
            {"body": updated_pr},
        )
        print(f"Updated {REPO} PR #{pull_number} (issue #{ISSUE_NUMBER} Maint 52 gates).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
