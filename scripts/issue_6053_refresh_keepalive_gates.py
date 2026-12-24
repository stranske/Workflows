#!/usr/bin/env python3
"""Refresh GitHub issue #6053 tasks and acceptance criteria for keepalive gates."""

from __future__ import annotations

import argparse
import os
import sys

from scripts import api_client
from scripts.runner_lib import issue_6053_acceptance as acceptance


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
    updated = acceptance.issue_body_with_keepalive_gates(body)
    if updated == body:
        print("Issue body already has keepalive gate wording and checked tasks.")
        return 0

    if not args.apply:
        print(updated)
        print("\n(dry-run; pass --apply to update the issue)", file=sys.stderr)
        return 0

    api_client.request_json_once(
        "PATCH",
        f"/repos/{acceptance.REPO}/issues/{acceptance.ISSUE_NUMBER}",
        token,
        {"body": updated},
    )
    print(f"Updated {acceptance.REPO} issue #{acceptance.ISSUE_NUMBER}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
