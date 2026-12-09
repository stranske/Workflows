#!/usr/bin/env python3
"""Verify sync-core would clear the Deliverable-Render#196 lint-ruff finding (#5811).

Sync-core shipment rounds quote the consumer ``python ci / lint-ruff`` job while the
verbatim N816 fingerprint for ``scripts/check_deliberate_break.py`` is present. Once
the named gate is green, classification must stop reporting that fingerprint even if
historical handoff comments remain on Workflows#5811.

CLI::

    python -m scripts.consumer_sync.issue_5811_dr196_sync_core_clearance
    python -m scripts.consumer_sync.issue_5811_dr196_sync_core_clearance --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error

from scripts import dr196_named_gate
from scripts import sync_core_consumer_ruff_finding as dr196_classifier
from scripts.consumer_sync.classify_sync_core_handoff import _is_sync_core_handoff

WORKFLOWS_ISSUE = 5811
DELIVERABLE_RENDER_ISSUE = "stranske/Deliverable-Render#196"
# Pinned from sync-core handoff on Workflows#5811 (2026-12-09, pre-clearance).
DR196_RED_LINT_RUFF_JOB_ID = "148071893245"


def cites_deliverable_render_196(body: str) -> bool:
    return DELIVERABLE_RENDER_ISSUE in body


def handoff_comment_still_cites_red_dr196_job(body: str) -> bool:
    """True when a handoff body still points at the known-red lint-ruff job excerpt."""
    if not _is_sync_core_handoff(body) or not cites_deliverable_render_196(body):
        return False
    if DR196_RED_LINT_RUFF_JOB_ID in body:
        return True
    return bool(
        dr196_classifier.reports_dr196_check_deliberate_break_n816(body)
        or re.search(r"check_deliberate_break\.py.*N816", body)
    )


def sync_core_classifies_dr196_without_finding(gate: dr196_named_gate.Dr196LintRuffGate) -> bool:
    """Mirror the next sync-core shipment round for Deliverable-Render#196."""
    return not dr196_named_gate.sync_core_should_report_dr196_finding(gate)


def assess_live_clearance() -> dict[str, object]:
    gate = dr196_named_gate.fetch_dr196_lint_ruff_gate()
    classifies_cleared = sync_core_classifies_dr196_without_finding(gate)
    return {
        "workflows_issue": WORKFLOWS_ISSUE,
        "deliverable_render_pr": dr196_named_gate.DELIVERABLE_RENDER_PR,
        "named_gate_cleared": gate.cleared,
        "lint_ruff_named_gate_passed": gate.lint_ruff_named_gate_passed,
        "sync_core_classifies_without_finding": classifies_cleared,
        "live_acceptance_met": gate.cleared and classifies_cleared,
        "head_sha": gate.head_sha,
        "lint_ruff_conclusion": gate.conclusion,
        "sync_core_reports_finding": gate.sync_core_reports_finding,
        "source_sha": gate.source_sha,
        "source_is_post_fix": gate.source_is_post_fix,
        "pr_state": gate.pr_state,
        "maint68_resync_hint": (
            dr196_named_gate.maint68_resync_hint()
            if gate.resync_metadata_pending or not gate.cleared
            else None
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Exit 0 when sync-core would classify Deliverable-Render#196 without the "
            "#5811 check_deliberate_break N816 finding."
        )
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print assessment JSON on stdout",
    )
    args = parser.parse_args(argv)
    try:
        payload = assess_live_clearance()
    except (urllib.error.URLError, OSError, RuntimeError) as exc:
        print(f"dr196-sync-core-clearance: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif payload["live_acceptance_met"]:
        print("cleared: sync-core classifies Deliverable-Render#196 without #5811 finding")
    else:
        print(
            "pending: sync-core would still report the DR196 finding "
            f"(lint_ruff={payload['lint_ruff_conclusion']!r}, "
            f"sync_core_finding={payload['sync_core_reports_finding']})",
            file=sys.stderr,
        )
        hint = payload.get("maint68_resync_hint")
        if hint:
            print(hint, file=sys.stderr)
    return 0 if payload["live_acceptance_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
