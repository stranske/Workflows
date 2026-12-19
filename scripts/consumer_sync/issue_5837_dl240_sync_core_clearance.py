#!/usr/bin/env python3
"""Verify sync-core would clear the Doc-Lineage#240 lint-ruff finding (#5837).

Sync-core shipment rounds quote the consumer ``python ci / lint-ruff`` job while the
verbatim N816 fingerprint for ``scripts/check_deliberate_break.py`` is present. After
post-#5819 Maint 68 regenerates the Doc-Lineage sync delivery (#251 supersedes closed #240),
classification must stop reporting that fingerprint.

CLI::

    python -m scripts.consumer_sync.issue_5837_dl240_sync_core_clearance
    python -m scripts.consumer_sync.issue_5837_dl240_sync_core_clearance --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error

from scripts import dl240_named_gate
from scripts import sync_core_consumer_ruff_finding as dl240_classifier
from scripts.consumer_sync.classify_sync_core_handoff import _is_sync_core_handoff

WORKFLOWS_ISSUE = 5837
PARENT_WORKFLOWS_ISSUE = 5814
DOC_LINEAGE_ORIGINAL_ISSUE = "stranske/Doc-Lineage#240"
DOC_LINEAGE_DELIVERY_ISSUE = "stranske/Doc-Lineage#251"
DL240_RED_LINT_RUFF_JOB_ID = dl240_named_gate.DL240_RED_LINT_RUFF_JOB_ID


def cites_doc_lineage_240(body: str) -> bool:
    return DOC_LINEAGE_ORIGINAL_ISSUE in body or "Doc-Lineage#240" in body


def handoff_comment_still_cites_red_dl240_job(body: str) -> bool:
    if not _is_sync_core_handoff(body) or not cites_doc_lineage_240(body):
        return False
    if DL240_RED_LINT_RUFF_JOB_ID in body:
        return True
    return bool(
        dl240_classifier.reports_dr196_check_deliberate_break_n816(body)
        or re.search(r"check_deliberate_break\.py.*N816", body)
    )


def sync_core_classifies_dl240_without_finding(
    gate: dl240_named_gate.Dl240LintRuffGate,
) -> bool:
    return not dl240_named_gate.sync_core_should_report_dl240_finding(gate)


def assess_live_clearance() -> dict[str, object]:
    gate = dl240_named_gate.fetch_dl240_lint_ruff_gate()
    classifies_cleared = sync_core_classifies_dl240_without_finding(gate)
    return {
        "workflows_issue": WORKFLOWS_ISSUE,
        "parent_workflows_issue": PARENT_WORKFLOWS_ISSUE,
        "doc_lineage_original_pr": dl240_named_gate.DOC_LINEAGE_ORIGINAL_PR,
        "doc_lineage_sync_pr": dl240_named_gate.DOC_LINEAGE_SYNC_PR,
        "named_gate_cleared": gate.cleared,
        "head_regenerated": gate.head_regenerated,
        "lint_ruff_named_gate_passed": gate.lint_ruff_named_gate_passed,
        "post_promotion_acceptance_met": gate.post_promotion_acceptance_met,
        "sync_core_classifies_without_finding": classifies_cleared,
        "live_acceptance_met": gate.post_promotion_acceptance_met and classifies_cleared,
        "head_sha": gate.head_sha,
        "lint_ruff_conclusion": gate.conclusion,
        "sync_core_reports_finding": gate.sync_core_reports_finding,
        "check_deliberate_break_line_23_ok": gate.check_deliberate_break_line_23_ok,
        "shipment_sources_accepted": gate.shipment_sources_accepted,
        "shipment_pre_fix_literal_hits": list(gate.shipment_pre_fix_literal_hits),
        "source_sha": gate.source_sha,
        "source_is_post_fix": gate.source_is_post_fix,
        "pr_state": gate.pr_state,
        "delivery_issue_label": DOC_LINEAGE_DELIVERY_ISSUE,
        "maint68_resync_hint": (
            dl240_named_gate.maint68_resync_hint()
            if gate.resync_metadata_pending or not gate.cleared
            else None
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Exit 0 when sync-core would classify Doc-Lineage sync delivery without the "
            "#5814 check_deliberate_break N816 finding."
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
        print(f"dl240-sync-core-clearance: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif payload["live_acceptance_met"]:
        print(
            "cleared: sync-core classifies Doc-Lineage sync delivery without "
            f"#{PARENT_WORKFLOWS_ISSUE} finding"
        )
    else:
        print(
            "pending: sync-core would still report the Doc-Lineage finding "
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
