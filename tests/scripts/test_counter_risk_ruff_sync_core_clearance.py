"""Regression tests for Counter_Risk#1309 sync-core clearance (#6836 / #5816)."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.consumer_sync import counter_risk_ruff_sync_core_clearance as clearance

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "issue_5816"
_PRE_REG_CR_HANDOFF = json.loads(
    (FIXTURES / "sync_core_handoff_red.json").read_text(encoding="utf-8")
)
_LATER_FLEET_ROUND = {
    "id": 7544830079,
    "created_at": "2026-12-09T08:16:49Z",
    "body": (
        "<!-- sync-core/v1 handoff fp=f5e7cf86c533 -->\n"
        "Still present on stranske/learning-management-system#902 head `59babb6101bc` "
        "(round 20261209T081558Z). Threads/checks: https://example.test/job/1\n"
    ),
}
_POST_REG_CR_CLASSIFIED_HANDOFF = {
    "id": 7544830080,
    "created_at": "2026-12-09T08:20:00Z",
    "body": (
        "<!-- sync-core/v1 handoff fp=f5e7cf86c533 -->\n"
        "stranske/Counter_Risk#1309 head `0dcca1a2ba9b6e89a59b375ff1df693ee71a4b84` "
        "(round 20261209T081558Z). Threads/checks: https://example.test/job/2\n"
    ),
}


def _regenerated_green_gate() -> clearance.Cr1309LintRuffGate:
    return clearance.Cr1309LintRuffGate(
        pr_number=1309,
        head_sha="0dcca1a2ba9b6e89a59b375ff1df693ee71a4b84",
        source_sha=clearance.ISSUE_5816_FIX_SOURCE_SHA,
        check_run_id=1,
        conclusion="success",
        status="completed",
        sync_core_reports_finding=False,
        source_is_post_fix=True,
        pr_state="MERGED",
    )


def test_reproduce_6836_lint_only_clearance_without_sync_core_round() -> None:
    """T1: green lint on a regenerated head must not claim live clearance before sync-core runs."""
    gate = _regenerated_green_gate()
    assert gate.post_promotion_acceptance_met
    legacy_live_acceptance = gate.post_promotion_acceptance_met and (
        not clearance.sync_core_should_report_cr1309_finding(gate)
    )
    assert legacy_live_acceptance

    payload = clearance.assess_live_clearance(gate, [_PRE_REG_CR_HANDOFF])
    assert not payload["live_acceptance_met"]
    assert payload["post_regeneration_sync_core_round_cleared"] is False
    assert payload["post_regeneration_sync_core_round_id"] is None


def test_unrelated_fleet_round_does_not_clear_counter_risk() -> None:
    gate = _regenerated_green_gate()
    payload = clearance.assess_live_clearance(
        gate,
        [_PRE_REG_CR_HANDOFF, _LATER_FLEET_ROUND],
    )
    assert not payload["post_regeneration_sync_core_round_cleared"]
    assert not payload["live_acceptance_met"]


def test_post_regeneration_round_required_for_live_acceptance() -> None:
    """T2: sync-core must classify the regenerated CR1309 head, not only another consumer."""
    gate = _regenerated_green_gate()
    payload = clearance.assess_live_clearance(
        gate,
        [_PRE_REG_CR_HANDOFF, _LATER_FLEET_ROUND, _POST_REG_CR_CLASSIFIED_HANDOFF],
    )
    assert payload["post_regeneration_sync_core_round_cleared"] is True
    assert payload["post_regeneration_sync_core_round_id"] == "20261209T081558Z"
    assert payload["live_acceptance_met"]


def test_link_only_red_handoff_on_regenerated_head_blocks_clearance() -> None:
    gate = _regenerated_green_gate()
    link_only_red = {
        "id": 2,
        "created_at": "2026-12-09T09:00:00Z",
        "body": _PRE_REG_CR_HANDOFF["body"].replace("e2ecd5ad9cb8", gate.head_sha[:12]),
    }
    cleared, round_id = clearance.first_post_regeneration_sync_core_round_cleared(
        [link_only_red],
        head_sha=gate.head_sha,
        pre_regeneration_head_sha=clearance.PRE_REGENERATION_HEAD_SHA,
    )
    assert not cleared
    assert round_id == "20261209T060255Z"


def test_regenerated_head_handoff_with_finding_blocks_clearance() -> None:
    gate = _regenerated_green_gate()
    still_present = {
        "id": 1,
        "created_at": "2026-12-09T09:00:00Z",
        "body": (
            "<!-- sync-core/v1 handoff fp=f5e7cf86c533 -->\n"
            "Still present on stranske/Counter_Risk#1309 head `0dcca1a2ba9b` "
            "(round 20261209T090000Z). Threads/checks: "
            "https://github.com/stranske/Counter_Risk/actions/runs/1/job/1\n"
            "::error file=scripts/check_deliberate_break.py::"
            ": N816 Variable `_subpsubpImpoOSEr_ERRORS` in global scope should not be mixedCase\n"
        ),
    }
    cleared, round_id = clearance.first_post_regeneration_sync_core_round_cleared(
        [_PRE_REG_CR_HANDOFF, still_present],
        head_sha=gate.head_sha,
        pre_regeneration_head_sha=clearance.PRE_REGENERATION_HEAD_SHA,
    )
    assert not cleared
    assert round_id == "20261209T090000Z"
    payload = clearance.assess_live_clearance(gate, [_PRE_REG_CR_HANDOFF, still_present])
    assert not payload["live_acceptance_met"]
