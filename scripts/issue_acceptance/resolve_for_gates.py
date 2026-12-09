#!/usr/bin/env python3
"""Resolve vague issue acceptance bodies to canonical gate blocks for keepalive."""

from __future__ import annotations

import argparse
import sys

from scripts.align_workflows_issue_acceptance import aligned_body
from scripts.runner_lib.acceptance_gate import extract_commands


def effective_markdown_for_gates(issue_number: int | None, body: str) -> str:
    """Return ``body`` or the registered canonical block when gates are missing or stale."""
    if issue_number is None:
        return body
    aligned = aligned_body(issue_number, body)
    if aligned is not None:
        canonical_commands = extract_commands(aligned)
        if canonical_commands and canonical_commands != extract_commands(body):
            return aligned
    if extract_commands(body):
        return body
    return body


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issue", type=int, default=None)
    args = parser.parse_args(argv)
    resolved = effective_markdown_for_gates(args.issue, sys.stdin.read())
    sys.stdout.write(resolved)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
