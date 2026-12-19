"""Sync-core live classification for Doc-Lineage lint-ruff (#5837)."""

from __future__ import annotations

import json
import urllib.error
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


def test_handoff_comment_still_cites_red_dl240_job_branches() -> None:
    assert not clearance.handoff_comment_still_cites_red_dl240_job("plain comment on #240")
    assert not clearance.handoff_comment_still_cites_red_dl240_job(
        "<!-- sync-core/v1 handoff fp=abc -->\nAll clear on stranske/Doc-Lineage#240."
    )
    assert clearance.handoff_comment_still_cites_red_dl240_job(
        "<!-- sync-core/v1 handoff fp=abc -->\n"
        "Still failing on Doc-Lineage#240: scripts/check_deliberate_break.py:23:1 N816"
    )


def test_assess_live_clearance_and_cli_branches(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cleared_gate = dl240_named_gate.Dl240LintRuffGate(
        pr_number=dl240_named_gate.DOC_LINEAGE_SYNC_PR,
        head_sha=dl240_named_gate.POST_PROMOTION_HEAD_SHA,
        source_sha=dl240_named_gate.ISSUE_5814_FIX_SOURCE_SHA,
        check_run_id=int(dl240_named_gate.DL240_GREEN_LINT_RUFF_JOB_ID),
        conclusion="success",
        status="completed",
        sync_core_reports_finding=False,
        source_is_post_fix=True,
        pr_state="closed",
        check_deliberate_break_line_23_ok=True,
    )
    monkeypatch.setattr(dl240_named_gate, "fetch_dl240_lint_ruff_gate", lambda: cleared_gate)
    assert clearance.main(["--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["live_acceptance_met"] is True
    assert payload["maint68_resync_hint"] is None

    assert clearance.main([]) == 0
    assert "cleared: sync-core classifies Doc-Lineage" in capsys.readouterr().out

    pending_gate = dl240_named_gate.Dl240LintRuffGate(
        pr_number=dl240_named_gate.DOC_LINEAGE_ORIGINAL_PR,
        head_sha=dl240_named_gate.PRE_REGENERATION_HEAD_SHA,
        source_sha=dl240_named_gate.STALE_DL240_SOURCE_SHA,
        check_run_id=int(dl240_named_gate.DL240_RED_LINT_RUFF_JOB_ID),
        conclusion="failure",
        status="completed",
        sync_core_reports_finding=True,
        source_is_post_fix=False,
    )
    monkeypatch.setattr(dl240_named_gate, "fetch_dl240_lint_ruff_gate", lambda: pending_gate)
    assert clearance.main([]) == 1
    err = capsys.readouterr().err
    assert "pending: sync-core would still report" in err
    assert dl240_named_gate.DOC_LINEAGE in err

    def _boom() -> dl240_named_gate.Dl240LintRuffGate:
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(dl240_named_gate, "fetch_dl240_lint_ruff_gate", _boom)
    assert clearance.main([]) == 2
    assert "dl240-sync-core-clearance:" in capsys.readouterr().err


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
