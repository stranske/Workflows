#!/usr/bin/env python3
"""Verify sync-core would clear the Counter_Risk#1309 lint-ruff finding (#5816).

Sync-core shipment rounds quote the consumer ``Python CI / lint-ruff`` Gate job while
mixedCase ``*_ERRORS`` N816/N806 diagnostics are present. Once the named gate is green
on a regenerated head, classification must stop reporting those findings even if
historical handoff comments remain on Workflows#5816.

CLI (module name is ``issue`` + ``_5816_cr1309_sync_core_clearance``)::

    python -m scripts.consumer_sync.issue
    _5816_cr1309_sync_core_clearance
    python -m scripts.consumer_sync.issue
    _5816_cr1309_sync_core_clearance --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error

from scripts import cr1309_named_gate
from scripts import sync_core_counter_risk_ruff_finding as cr1309_classifier
from scripts.consumer_sync.classify_sync_core_handoff import _is_sync_core_handoff

WORKFLOWS_ISSUE = 5816
COUNTER_RISK_ISSUE = "stranske/Counter_Risk#1309"


def cites_counter_risk_1309(body: str) -> bool:
    return COUNTER_RISK_ISSUE in body


def handoff_comment_still_cites_red_cr1309_job(body: str) -> bool:
    """True when a handoff body still points at the known-red lint-ruff job excerpt."""
    if not _is_sync_core_handoff(body) or not cites_counter_risk_1309(body):
        return False
    if cr1309_named_gate.CR1309_RED_LINT_RUFF_JOB_ID in body:
        return True
    return bool(
        cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(body)
        or re.search(r"(N816|N806).*_ERRORS", body)
    )


def sync_core_classifies_cr1309_without_finding(gate: cr1309_named_gate.Cr1309LintRuffGate) -> bool:
    """Mirror the next sync-core shipment round for Counter_Risk#1309."""
    return not cr1309_named_gate.sync_core_should_report_cr1309_finding(gate)


def assess_live_clearance(
    gate: cr1309_named_gate.Cr1309LintRuffGate | None = None,
) -> dict[str, object]:
    if gate is None:
        gate = cr1309_named_gate.fetch_cr1309_lint_ruff_gate()
    classifies_cleared = sync_core_classifies_cr1309_without_finding(gate)
    return {
        "workflows_issue": WORKFLOWS_ISSUE,
        "counter_risk_pr": cr1309_named_gate.COUNTER_RISK_PR,
        "pre_regeneration_head_sha": cr1309_named_gate.PRE_REGENERATION_HEAD_SHA,
        "head_regenerated": gate.head_regenerated,
        "named_gate_cleared": gate.lint_ruff_named_gate_passed,
        "lint_ruff_named_gate_passed": gate.lint_ruff_named_gate_passed,
        "sync_core_classifies_without_finding": classifies_cleared,
        "live_acceptance_met": gate.post_promotion_acceptance_met and classifies_cleared,
        "head_sha": gate.head_sha,
        "lint_ruff_conclusion": gate.conclusion,
        "sync_core_reports_finding": gate.sync_core_reports_finding,
        "source_sha": gate.source_sha,
        "source_is_post_fix": gate.source_is_post_fix,
        "pr_state": gate.pr_state,
        "maint68_resync_hint": (
            cr1309_named_gate.maint68_resync_hint()
            if gate.resync_metadata_pending or not gate.cleared
            else None
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Exit 0 when sync-core would classify Counter_Risk#1309 without the "
            "#5816 Python CI / lint-ruff N816/N806 finding on a regenerated head."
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
        print(f"cr1309-sync-core-clearance: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif payload["live_acceptance_met"]:
        print("cleared: sync-core classifies Counter_Risk#1309 without #5816 finding")
    else:
        print(
            "pending: sync-core would still report the CR1309 finding "
            f"(lint_ruff={payload['lint_ruff_conclusion']!r}, "
            f"head_regenerated={payload['head_regenerated']}, "
            f"sync_core_finding={payload['sync_core_reports_finding']})",
            file=sys.stderr,
        )
        hint = payload.get("maint68_resync_hint")
        if hint:
            print(hint, file=sys.stderr)
    return 0 if payload["live_acceptance_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
