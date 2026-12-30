"""Unit tests for Maint 52 live-wave verifier (Workflows#6115)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts import maint52_wave_acceptance as acceptance
from scripts import maint52_wave_verify as verify

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_format_task1_evidence_markdown_matches_fixture_run() -> None:
    payload = json.loads((FIXTURES / "maint52_run_52060180450_jobs.json").read_text())
    report = verify.evaluate_live_wave(
        selected_run=payload["run"],
        jobs=payload["jobs"],
    )
    report["inspected_run_id"] = payload["run"]["id"]
    report["newest_post_anchor_run_id"] = payload["run"]["id"]
    report["accepting_run_id"] = None
    report["blocking_context"] = acceptance.live_wave_blocking_context(report)
    md = verify.format_task1_evidence_markdown(report)
    assert "52060180450" in md
    assert "maint-52-sync-dev-versions.yml" in md
    assert "gh run view 52060180450" in md
    assert "live_wave_meets_acceptance:** `False`" in md
    assert acceptance.PAIR_CONSUMER_JOB in md
    assert "Blocking context" in md
    assert "gh run list" in md.lower() or "Post-anchor live runs" in md


def test_evaluate_live_wave_does_not_inspect_pair_log_when_paired_job_failed() -> None:
    payload = json.loads((FIXTURES / "maint52_run_52060180450_jobs.json").read_text())
    log_text = (
        'echo "::warning::Dev-tool wave deferred for $MATRIX_REPO until its configured '
        'producer default-branch HEAD co-resolves"\n'
        "python scripts/sync_dev_dependencies.py ...\n"
        "Error: Process completed with exit code 2.\n"
    )
    report = verify.evaluate_live_wave(
        selected_run=payload["run"],
        jobs=payload["jobs"],
        pair_job_log=log_text,
    )
    assert report["live_wave_meets_acceptance"] is False
    assert report["pair_job_log_inspection"] is not True
    assert report["pair_job_log_inspection"] is False


def test_evaluate_live_wave_fixture_52060180450_still_fails_acceptance() -> None:
    payload = json.loads((FIXTURES / "maint52_run_52060180450_jobs.json").read_text())
    runs = [
        {
            "id": payload["run"]["id"],
            "event": payload["run"]["event"],
            "conclusion": payload["run"]["conclusion"],
            "created_at": payload["run"]["created_at"],
        }
    ]
    report = verify.evaluate_live_wave(
        selected_run=acceptance.first_live_wave_run_after_anchor(runs),
        jobs=payload["jobs"],
    )
    assert report["candidate_run_id"] == 52060180450
    assert report["live_wave_meets_acceptance"] is False
    assert report["job_outcomes"]["Sync paired stranske/trip-planner"] == "failure"


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.requires_network
def test_task1_live_maint52_wave_via_github_actions_api() -> None:
    """Same evidence as ``gh run list`` + ``gh run view --json jobs`` (public REST)."""
    try:
        report = verify.build_live_wave_report(verify.DEFAULT_REPO, token=verify._token())
    except RuntimeError as exc:
        if "rate limit" in str(exc).lower():
            pytest.skip(str(exc))
        raise
    assert report["anchor_sha"] == acceptance.PAIRED_WAVE_ANCHOR_SHA
    assert report["newest_post_anchor_run_id"] is not None
    if report["accepting_run_id"] is not None:
        assert report["live_wave_meets_acceptance"]
        assert all(outcome == "success" for outcome in report["job_outcomes"].values())
    else:
        assert not report["live_wave_meets_acceptance"]
        assert report["accepting_run_id"] is None
