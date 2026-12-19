#!/usr/bin/env python3
"""Verify sync-core would clear the trip-planner#2098 backplane finding (Workflows#5859).

Sync-core shipment rounds quote the consumer ``Python CI / python 3.15`` job while
``tests/test_backplane_conformance_python.py`` reports the 3.14 emit-reference-run pin.
Once the named gate is green on a regenerated head, classification must stop reporting
that shipment-caused finding.

CLI::

    python -m scripts.consumer_sync.issue_5859_tp2098_sync_core_clearance
    python -m scripts.consumer_sync.issue_5859_tp2098_sync_core_clearance --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error

from scripts import sync_core_trip_planner_backplane_finding as tp2098_classifier
from scripts import tp2098_named_gate
from scripts.consumer_sync.classify_sync_core_handoff import _is_sync_core_handoff

WORKFLOWS_ISSUE = 5859
TRIP_PLANNER_SYNC_PR = "stranske/trip-planner#2098"


def cites_trip_planner_2098(body: str) -> bool:
    return TRIP_PLANNER_SYNC_PR in body or "trip-planner#2098" in body


def handoff_comment_still_cites_red_tp2098_job(body: str) -> bool:
    if not _is_sync_core_handoff(body) or not cites_trip_planner_2098(body):
        return False
    if str(tp2098_named_gate.TP2098_RED_PYTHON_315_JOB_ID) in body:
        return True
    return tp2098_classifier.reports_trip_planner_python_315_backplane_finding(body) or bool(
        re.search(r"test_backplane_conformance_python", body)
    )


def sync_core_classifies_tp2098_without_finding(
    gate: tp2098_named_gate.Tp2098Python315Gate,
) -> bool:
    return not tp2098_named_gate.sync_core_should_report_tp2098_finding(gate)


def assess_live_clearance() -> dict[str, object]:
    gate = tp2098_named_gate.fetch_tp2098_python_315_gate()
    classifies_cleared = sync_core_classifies_tp2098_without_finding(gate)
    maint68 = None
    maint68_fetch_error: str | None = None
    try:
        from scripts import maint68_post_5850_gate

        maint68 = maint68_post_5850_gate.fetch_maint68_post_5850_state()
    except (urllib.error.URLError, OSError, RuntimeError) as exc:
        maint68_fetch_error = str(exc)
    return {
        "workflows_issue": WORKFLOWS_ISSUE,
        "trip_planner_pr": tp2098_named_gate.TRIP_PLANNER_PR,
        "pre_regeneration_head_sha": tp2098_named_gate.PRE_REGENERATION_HEAD_SHA,
        "head_regenerated": gate.head_regenerated,
        "named_gate_cleared": gate.python_315_named_gate_passed,
        "python_315_named_gate_passed": gate.python_315_named_gate_passed,
        "sync_core_classifies_without_finding": classifies_cleared,
        "live_acceptance_met": gate.post_merge_acceptance_met and classifies_cleared,
        "head_sha": gate.head_sha,
        "python_315_conclusion": gate.conclusion,
        "sync_core_reports_finding": gate.sync_core_reports_finding,
        "source_sha": gate.source_sha,
        "source_is_post_fix": gate.source_is_post_fix,
        "pr_state": gate.pr_state,
        "skipped_shipment_paths_absent_from_diff": gate.skipped_shipment_paths_absent_from_diff,
        "maint68_observed_after_5850": maint68.observed if maint68 else None,
        "maint68_fetch_error": maint68_fetch_error,
        "maint68_resync_hint": (
            tp2098_named_gate.maint68_resync_hint()
            if gate.resync_metadata_pending or not gate.python_315_named_gate_passed
            else None
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Exit 0 when sync-core would classify trip-planner#2098 without the "
            "Python CI / python 3.15 backplane finding on a regenerated head."
        )
    )
    parser.add_argument("--json", action="store_true", help="Print assessment JSON on stdout")
    args = parser.parse_args(argv)
    try:
        payload = assess_live_clearance()
    except (urllib.error.URLError, OSError, RuntimeError) as exc:
        print(f"tp2098-sync-core-clearance: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif payload["live_acceptance_met"]:
        print("cleared: sync-core classifies trip-planner#2098 without backplane finding")
    else:
        if payload["python_315_conclusion"] is None:
            print(
                "pending: sync-core acceptance waiting for trip-planner#2098 "
                "Python CI / python 3.15 check to appear on the PR head",
                file=sys.stderr,
            )
        elif payload["sync_core_reports_finding"]:
            print(
                "pending: sync-core would still report the trip-planner#2098 "
                f"backplane finding (python_315={payload['python_315_conclusion']!r}, "
                f"head_regenerated={payload['head_regenerated']})",
                file=sys.stderr,
            )
        else:
            print(
                "pending: trip-planner#2098 sync-core clearance not met "
                f"(python_315={payload['python_315_conclusion']!r}, "
                f"head_regenerated={payload['head_regenerated']})",
                file=sys.stderr,
            )
        maint68_error = payload.get("maint68_fetch_error")
        if maint68_error:
            print(
                f"warning: optional Maint 68 state fetch failed: {maint68_error}", file=sys.stderr
            )
        hint = payload.get("maint68_resync_hint")
        if hint:
            print(hint, file=sys.stderr)
    return 0 if payload["live_acceptance_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
