"""Sync-core live classification for Doc-Lineage lint-ruff (#5837)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts import dl240_named_gate
from scripts.consumer_sync import issue_5837_dl240_sync_core_clearance as clearance

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "issue_5837"
_RED_HANDOFF = json.loads((_FIXTURES / "sync_core_handoff_red.json").read_text(encoding="utf-8"))


def test_pinned_red_handoff_cites_doc_lineage_and_red_job() -> None:
    body = _RED_HANDOFF["body"]
    assert clearance.cites_doc_lineage_240(body)
    assert clearance.handoff_comment_still_cites_red_dl240_job(body)
    assert dl240_named_gate.DL240_RED_LINT_RUFF_JOB_ID in body


def test_sync_core_classifies_dl240_without_finding_when_named_gate_green() -> None:
    gate = dl240_named_gate.Dl240LintRuffGate(
        pr_number=dl240_named_gate.DOC_LINEAGE_SYNC_PR,
        head_sha=dl240_named_gate.POST_PROMOTION_HEAD_SHA,
        source_sha=dl240_named_gate.ISSUE_5814_FIX_SOURCE_SHA,
        check_run_id=int(dl240_named_gate.DL240_GREEN_LINT_RUFF_JOB_ID),
        conclusion="success",
        status="completed",
        sync_core_reports_finding=False,
        source_is_post_fix=True,
        pr_state="merged",
        check_deliberate_break_line_23_ok=True,
    )
    assert clearance.sync_core_classifies_dl240_without_finding(gate)


@pytest.mark.slow
def test_live_sync_core_classification_matches_named_gate() -> None:
    payload = clearance.assess_live_clearance()
    gate = dl240_named_gate.fetch_dl240_lint_ruff_gate()
    assert payload["named_gate_cleared"] == gate.cleared
    assert payload["head_regenerated"] == gate.head_regenerated
    assert payload["sync_core_classifies_without_finding"] == (
        not dl240_named_gate.sync_core_should_report_dl240_finding(gate)
    )
    if gate.post_promotion_acceptance_met:
        assert payload["live_acceptance_met"] is True
        assert payload["sync_core_reports_finding"] is False


@pytest.mark.slow
def test_live_cli_exits_zero_when_gate_and_classification_cleared() -> None:
    gate = dl240_named_gate.fetch_dl240_lint_ruff_gate()
    if not gate.post_promotion_acceptance_met:
        pytest.skip("Doc-Lineage lint-ruff named gate not green on live sync delivery")
    assert clearance.main(["--json"]) == 0
