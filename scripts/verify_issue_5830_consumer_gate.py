#!/usr/bin/env python3
"""Verify stranske/trip-planner#2131 named cross-repo-full-product check status."""

from __future__ import annotations

import argparse
import os
import sys

from scripts.issue_acceptance import workflows_5830


def _token_from_env() -> str | None:
    for key in ("GITHUB_TOKEN", "GH_TOKEN", "WORKFLOWS_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    token = _token_from_env()
    if not token:
        print("GH_TOKEN or GITHUB_TOKEN is required", file=sys.stderr)
        return 2
    try:
        checks = workflows_5830.require_named_consumer_gate_success(token)
    except workflows_5830.NamedConsumerGateError as exc:
        print(exc, file=sys.stderr)
        return 1
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(
        f"named consumer gate success on {workflows_5830.CONSUMER_REPO}"
        f"#{workflows_5830.CONSUMER_SYNC_PR} ({len(checks)} check summaries)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
