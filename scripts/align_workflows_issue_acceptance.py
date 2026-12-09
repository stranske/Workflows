#!/usr/bin/env python3
"""Replace a Workflows issue's Acceptance Criteria with the canonical gate block.

Orchestrator issues sometimes ship PR-appendix wording without runnable ``pytest``
backticks; keepalive then reports deterministic gates 0/0. Run with ``GH_TOKEN`` to
align the source issue (for example Workflows#5830) before the acceptance phase.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

from scripts import api_client
from scripts.issue_acceptance import workflows_5830

ACCEPTANCE_HEADING = "## Acceptance Criteria"
_CANONICAL = {
    5830: workflows_5830.ISSUE_5830_ACCEPTANCE_CRITERIA.strip(),
}


def replace_markdown_section(body: str, heading: str, replacement: str) -> str:
    """Swap one ``## …`` section, preserving text before/after."""
    match = re.search(rf"(?ms)^{re.escape(heading)}\s*\n.*?(?=^## |\Z)", body)
    if not match:
        sep = "\n\n" if body.strip() else ""
        return f"{body.rstrip()}{sep}{replacement.strip()}\n"
    return body[: match.start()] + replacement.strip() + "\n" + body[match.end() :]


def aligned_body(issue_number: int, body: str) -> str | None:
    canonical = _CANONICAL.get(issue_number)
    if canonical is None:
        return None
    return replace_markdown_section(body, ACCEPTANCE_HEADING, canonical)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default="stranske/Workflows")
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="PATCH the issue body (default is dry-run: print the aligned body)",
    )
    args = parser.parse_args(argv)

    if args.issue not in _CANONICAL:
        print(f"No canonical acceptance block registered for issue #{args.issue}", file=sys.stderr)
        return 2

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    if not token:
        print("GH_TOKEN or GITHUB_TOKEN is required", file=sys.stderr)
        return 2

    issue = api_client.fetch_issue(args.repo, args.issue, token)
    body = str(issue.get("body") or "")
    new_body = aligned_body(args.issue, body)
    if new_body is None:
        return 2
    if new_body.strip() == body.strip():
        print(f"Issue #{args.issue} acceptance criteria already aligned.")
        return 0
    if args.apply:
        api_client.update_issue_body(args.repo, args.issue, token, new_body)
        print(f"Updated issue #{args.issue} acceptance criteria.")
        return 0
    print(new_body)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
