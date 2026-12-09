"""Deliverable-Render#196 lint-ruff named gate and sync-core live classification (#5811)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts import dr196_named_gate
from scripts import sync_core_consumer_ruff_finding as dr196_classifier

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "issue_5811"
_RED_ANNOTATIONS = _FIXTURES / "lint-ruff-annotations-red.json"
_GREEN_ANNOTATIONS = _FIXTURES / "lint-ruff-annotations-green.json"
_GREEN_LOG = _FIXTURES / "lint-ruff-green.log"


def test_parse_source_sha_from_sync_pr_body() -> None:
    body = "**Source:** stranske/Workflows\n**Source SHA:** `a6ba22107f981e9531d41c71fbf39ae9530e3279`\n"
    assert dr196_named_gate.parse_source_sha(body) == "a6ba22107f981e9531d41c71fbf39ae9530e3279"


def test_red_annotations_emit_sync_core_finding_from_live_run() -> None:
    """Pinned from Deliverable-Render run 48235540260 / job lint-ruff (public API)."""
    annotations = json.loads(_RED_ANNOTATIONS.read_text(encoding="utf-8"))
    pseudo_log = dr196_named_gate.annotations_to_github_log(annotations)
    assert dr196_classifier.reports_dr196_check_deliberate_break_n816(pseudo_log)
    assert dr196_classifier.DR196_CHECK_DELIBERATE_BREAK_N816 in pseudo_log


def test_green_pseudo_log_clears_sync_core_finding() -> None:
    pseudo_log = dr196_named_gate.annotations_to_github_log([])
    assert not dr196_classifier.reports_dr196_check_deliberate_break_n816(pseudo_log)


def test_green_annotations_fixture_clears_sync_core_finding() -> None:
    """Regenerated-head fixture: absent py annotations clear the #5811 fingerprint."""
    annotations = json.loads(_GREEN_ANNOTATIONS.read_text(encoding="utf-8"))
    assert annotations == []
    pseudo_log = dr196_named_gate.annotations_to_github_log(annotations)
    assert not dr196_classifier.reports_dr196_check_deliberate_break_n816(pseudo_log)


def test_green_pinned_log_fixture_clears_sync_core_finding() -> None:
    """Agent-verifiable half of the named gate before the live DR196 job re-runs."""
    log_text = _GREEN_LOG.read_text(encoding="utf-8")
    assert log_text.strip()
    assert "\x1b[" in log_text
    assert not dr196_classifier.reports_dr196_check_deliberate_break_n816(log_text)


def test_maint68_resync_hint_targets_deliverable_render() -> None:
    hint = dr196_named_gate.maint68_resync_hint()
    assert "stranske/Deliverable-Render" in hint
    assert str(dr196_named_gate.DELIVERABLE_RENDER_PR) in hint
    assert dr196_named_gate.ISSUE_5811_FIX_SOURCE_PREFIX in hint


def test_source_is_post_fix_for_ee72a0d9_and_stale_parent() -> None:
    assert dr196_named_gate.source_is_post_fix("ee72a0d9deadbeefdeadbeefdeadbeefdeadbeef")
    assert not dr196_named_gate.source_is_post_fix("a6ba22107f981e9531d41c71fbf39ae9530e3279")
    assert dr196_named_gate.source_is_post_fix(dr196_named_gate.ISSUE_5811_FIX_SOURCE_SHA)


def test_post_resync_gate_clears_sync_core_classification() -> None:
    """After Maint 68 re-ships past #5819, sync-core must stop quoting the DR196 fingerprint."""
    gate = dr196_named_gate.Dr196LintRuffGate(
        pr_number=196,
        head_sha="cleared-head",
        source_sha=dr196_named_gate.ISSUE_5811_FIX_SOURCE_SHA,
        check_run_id=1,
        conclusion="success",
        status="completed",
        sync_core_reports_finding=False,
        source_is_post_fix=True,
    )
    assert gate.cleared
    assert gate.lint_ruff_named_gate_passed
    assert not gate.resync_metadata_pending
    assert not dr196_named_gate.sync_core_should_report_dr196_finding(gate)


def test_lint_green_with_stale_source_metadata_passes_named_gate() -> None:
    """Named gate tracks check conclusion; stale Source SHA is tracked separately."""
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
    assert gate.lint_ruff_named_gate_passed
    assert gate.cleared
    assert gate.resync_metadata_pending
    assert not dr196_named_gate.sync_core_should_report_dr196_finding(gate)


def test_stale_sync_pr_keeps_sync_core_finding() -> None:
    pseudo_log = dr196_named_gate.annotations_to_github_log(
        json.loads(_RED_ANNOTATIONS.read_text(encoding="utf-8"))
    )
    gate = dr196_named_gate.Dr196LintRuffGate(
        pr_number=196,
        head_sha="stale-head",
        source_sha=dr196_named_gate.STALE_DR196_SOURCE_SHA,
        check_run_id=148071893245,
        conclusion="failure",
        status="completed",
        sync_core_reports_finding=dr196_classifier.reports_dr196_check_deliberate_break_n816(
            pseudo_log
        ),
        source_is_post_fix=False,
    )
    assert not gate.cleared
    assert dr196_named_gate.sync_core_should_report_dr196_finding(gate)


@pytest.mark.slow
def test_live_gate_matches_pinned_fixtures_until_resync() -> None:
    """Live GitHub state must match pinned red or green fixtures (#5811 named gate)."""
    gate = dr196_named_gate.fetch_dr196_lint_ruff_gate()
    if gate.cleared:
        green = json.loads(_GREEN_ANNOTATIONS.read_text(encoding="utf-8"))
        pseudo = dr196_named_gate.annotations_to_github_log(green)
        assert not dr196_classifier.reports_dr196_check_deliberate_break_n816(pseudo)
        log_text = _GREEN_LOG.read_text(encoding="utf-8")
        assert not dr196_classifier.reports_dr196_check_deliberate_break_n816(log_text)
        return
    assert gate.source_sha == dr196_named_gate.STALE_DR196_SOURCE_SHA or not gate.source_is_post_fix
    if gate.conclusion == "failure" and gate.sync_core_reports_finding:
        red = json.loads(_RED_ANNOTATIONS.read_text(encoding="utf-8"))
        pseudo = dr196_named_gate.annotations_to_github_log(red)
        assert dr196_classifier.reports_dr196_check_deliberate_break_n816(pseudo)
        assert dr196_named_gate.sync_core_should_report_dr196_finding(gate)
    elif gate.conclusion == "success" and not gate.sync_core_reports_finding:
        green = json.loads(_GREEN_ANNOTATIONS.read_text(encoding="utf-8"))
        pseudo = dr196_named_gate.annotations_to_github_log(green)
        assert not dr196_classifier.reports_dr196_check_deliberate_break_n816(pseudo)
    else:
        assert (
            gate.sync_core_reports_finding
            == dr196_named_gate.sync_core_should_report_dr196_finding(gate)
        )


@pytest.mark.slow
def test_live_dr196_named_gate_reports_pending_until_resync() -> None:
    """Live API gate: clears only after Maint 68 re-ships past the #5819 naming fix."""
    gate = dr196_named_gate.fetch_dr196_lint_ruff_gate()
    if gate.cleared:
        assert gate.conclusion == "success"
        assert not gate.sync_core_reports_finding
        assert not dr196_named_gate.sync_core_should_report_dr196_finding(gate)
        return
    assert gate.source_sha == dr196_named_gate.STALE_DR196_SOURCE_SHA or not gate.source_is_post_fix
    if gate.conclusion == "failure":
        assert gate.sync_core_reports_finding
        assert dr196_named_gate.sync_core_should_report_dr196_finding(gate)
    elif gate.conclusion == "success":
        assert not gate.sync_core_reports_finding
        assert not dr196_named_gate.sync_core_should_report_dr196_finding(gate)
    else:
        pytest.fail(f"unexpected lint-ruff conclusion while pending resync: {gate.conclusion!r}")
