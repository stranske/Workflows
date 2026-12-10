"""Doc-Lineage post-#5819 lint-ruff named gate and sync-core live classification (#5837)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts import dl240_named_gate, dr196_named_gate
from scripts import sync_core_consumer_ruff_finding as dl240_classifier

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "issue_5837"
_RED_ANNOTATIONS = _FIXTURES / "lint-ruff-annotations-red.json"
_GREEN_ANNOTATIONS = _FIXTURES / "lint-ruff-annotations-green.json"
_GREEN_LOG = _FIXTURES / "lint-ruff-green.log"


def test_red_annotations_emit_sync_core_finding_from_live_run() -> None:
    """Pinned from Doc-Lineage run 48235539751 / job 148071804902 (public API)."""
    annotations = json.loads(_RED_ANNOTATIONS.read_text(encoding="utf-8"))
    pseudo_log = dr196_named_gate.annotations_to_github_log(annotations)
    assert dl240_classifier.reports_dr196_check_deliberate_break_n816(pseudo_log)


def test_green_pinned_log_fixture_clears_sync_core_finding() -> None:
    log_text = _GREEN_LOG.read_text(encoding="utf-8")
    assert "\x1b[" in log_text
    assert not dl240_classifier.reports_dr196_check_deliberate_break_n816(log_text)


def test_maint68_resync_hint_targets_doc_lineage() -> None:
    hint = dl240_named_gate.maint68_resync_hint()
    assert dl240_named_gate.DOC_LINEAGE in hint
    assert dl240_named_gate.ISSUE_5814_FIX_SOURCE_PREFIX in hint


def test_source_is_post_fix_for_ee72a0d9_and_stale_parent() -> None:
    assert dl240_named_gate.source_is_post_fix(dl240_named_gate.ISSUE_5814_FIX_SOURCE_SHA)
    assert not dl240_named_gate.source_is_post_fix(dl240_named_gate.STALE_DL240_SOURCE_SHA)


def test_check_deliberate_break_line_23_matches_workflows_source() -> None:
    source = Path(__file__).resolve().parents[2] / "scripts" / "check_deliberate_break.py"
    assert dl240_named_gate.check_deliberate_break_line_23(source.read_text(encoding="utf-8"))


def test_scan_pre_fix_mixedcase_literals_detects_stale_alias() -> None:
    mutant = "_subpsubpImpoOSEr_ERRORS = (OSError,)\n"
    hits = dl240_named_gate.scan_pre_fix_mixedcase_literals(mutant)
    assert hits == ("_subpsubpImpoOSEr_ERRORS",)
    fixed = dl240_named_gate.scan_pre_fix_mixedcase_literals(
        f"{dl240_named_gate.EXPECTED_CHECK_DELIBERATE_BREAK_LINE_23} = (OSError,)\n"
    )
    assert not fixed


def test_post_resync_gate_clears_sync_core_classification() -> None:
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
    assert gate.head_regenerated
    assert gate.post_promotion_acceptance_met
    assert not dl240_named_gate.sync_core_should_report_dl240_finding(gate)


def test_stale_sync_pr_keeps_sync_core_finding() -> None:
    pseudo_log = dr196_named_gate.annotations_to_github_log(
        json.loads(_RED_ANNOTATIONS.read_text(encoding="utf-8"))
    )
    gate = dl240_named_gate.Dl240LintRuffGate(
        pr_number=dl240_named_gate.DOC_LINEAGE_ORIGINAL_PR,
        head_sha=dl240_named_gate.PRE_REGENERATION_HEAD_SHA,
        source_sha=dl240_named_gate.STALE_DL240_SOURCE_SHA,
        check_run_id=int(dl240_named_gate.DL240_RED_LINT_RUFF_JOB_ID),
        conclusion="failure",
        status="completed",
        sync_core_reports_finding=dl240_classifier.reports_dr196_check_deliberate_break_n816(
            pseudo_log
        ),
        source_is_post_fix=False,
    )
    assert not gate.head_regenerated
    assert not gate.post_promotion_acceptance_met
    assert dl240_named_gate.sync_core_should_report_dl240_finding(gate)


def test_green_annotations_fixture_clears_sync_core_finding() -> None:
    annotations = json.loads(_GREEN_ANNOTATIONS.read_text(encoding="utf-8"))
    pseudo_log = dr196_named_gate.annotations_to_github_log(annotations)
    assert not dl240_classifier.reports_dr196_check_deliberate_break_n816(pseudo_log)


@pytest.mark.slow
def test_live_gate_matches_pinned_fixtures_after_promotion() -> None:
    """Live GitHub state must satisfy #5837 post-promotion acceptance or remain pinned."""
    gate = dl240_named_gate.fetch_dl240_lint_ruff_gate()
    if gate.post_promotion_acceptance_met:
        assert gate.head_regenerated
        assert gate.conclusion == "success"
        assert not gate.sync_core_reports_finding
        green = json.loads(_GREEN_ANNOTATIONS.read_text(encoding="utf-8"))
        pseudo = dr196_named_gate.annotations_to_github_log(green)
        assert not dl240_classifier.reports_dr196_check_deliberate_break_n816(pseudo)
        return
    if gate.conclusion == "failure" and gate.sync_core_reports_finding:
        red = json.loads(_RED_ANNOTATIONS.read_text(encoding="utf-8"))
        pseudo = dr196_named_gate.annotations_to_github_log(red)
        assert dl240_classifier.reports_dr196_check_deliberate_break_n816(pseudo)
    else:
        assert (
            gate.sync_core_reports_finding
            == dl240_named_gate.sync_core_should_report_dl240_finding(gate)
        )


@pytest.mark.slow
def test_live_dl240_named_gate_reports_cleared_after_maint68_promotion() -> None:
    gate = dl240_named_gate.fetch_dl240_lint_ruff_gate()
    if gate.post_promotion_acceptance_met:
        assert gate.head_sha.lower() == dl240_named_gate.POST_PROMOTION_HEAD_SHA.lower()
        assert gate.check_deliberate_break_line_23_ok
        assert gate.shipment_sources_accepted
        assert not dl240_named_gate.sync_core_should_report_dl240_finding(gate)
        return
    assert (
        gate.head_sha.lower()
        in {
            dl240_named_gate.PRE_REGENERATION_HEAD_SHA.lower(),
            dl240_named_gate.CLOSED_240_FINAL_HEAD_SHA.lower(),
        }
        or not gate.head_regenerated
    )
