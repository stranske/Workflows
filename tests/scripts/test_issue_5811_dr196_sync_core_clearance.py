"""Sync-core live classification for Deliverable-Render#196 lint-ruff (#5811)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts import dr196_named_gate
from scripts.consumer_sync import issue_5811_dr196_sync_core_clearance as clearance

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "issue_5811"
_RED_HANDOFF = json.loads((_FIXTURES / "sync_core_handoff_red.json").read_text(encoding="utf-8"))


def test_pinned_red_handoff_cites_deliverable_render_and_red_job() -> None:
    body = _RED_HANDOFF["body"]
    assert clearance.cites_deliverable_render_196(body)
    assert clearance.handoff_comment_still_cites_red_dr196_job(body)


def test_handoff_without_dr196_is_not_red_job_citation() -> None:
    body = (
        "<!-- sync-core/v1 handoff fp=abc -->\n"
        "Still present on stranske/trip-planner#1 head `deadbeef` (round 20261209T120000Z)."
    )
    assert not clearance.handoff_comment_still_cites_red_dr196_job(body)


def test_sync_core_classifies_dr196_without_finding_when_named_gate_green() -> None:
    gate = dr196_named_gate.Dr196LintRuffGate(
        pr_number=196,
        head_sha="4031d63d5338",
        source_sha=dr196_named_gate.STALE_DR196_SOURCE_SHA,
        check_run_id=148442446648,
        conclusion="success",
        status="completed",
        sync_core_reports_finding=False,
        source_is_post_fix=False,
        pr_state="closed",
    )
    assert clearance.sync_core_classifies_dr196_without_finding(gate)


def test_sync_core_still_reports_when_lint_red_and_fingerprint_present() -> None:
    gate = dr196_named_gate.Dr196LintRuffGate(
        pr_number=196,
        head_sha="stale",
        source_sha=dr196_named_gate.STALE_DR196_SOURCE_SHA,
        check_run_id=1,
        conclusion="failure",
        status="completed",
        sync_core_reports_finding=True,
        source_is_post_fix=False,
    )
    assert not clearance.sync_core_classifies_dr196_without_finding(gate)


@pytest.mark.slow
def test_live_sync_core_classification_matches_named_gate() -> None:
    """Live acceptance: sync-core clears when lint-ruff is green without the N816 fingerprint."""
    payload = clearance.assess_live_clearance()
    gate = dr196_named_gate.fetch_dr196_lint_ruff_gate()
    assert payload["named_gate_cleared"] == gate.cleared
    assert payload["sync_core_classifies_without_finding"] == (
        not dr196_named_gate.sync_core_should_report_dr196_finding(gate)
    )
    if gate.cleared:
        assert payload["live_acceptance_met"] is True
        assert payload["sync_core_reports_finding"] is False


@pytest.mark.slow
def test_live_cli_exits_zero_when_gate_and_classification_cleared() -> None:
    gate = dr196_named_gate.fetch_dr196_lint_ruff_gate()
    if not gate.cleared:
        pytest.skip("DR196 lint-ruff named gate not green on live PR")
    assert clearance.main(["--json"]) == 0
