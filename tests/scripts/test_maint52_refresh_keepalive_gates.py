"""Tests for scripts/maint52_refresh_keepalive_gates.py."""

from __future__ import annotations

from scripts import maint52_refresh_keepalive_gates as refresh


def test_pr_body_with_task1_evidence_reconciles_false_ac1() -> None:
    body = (
        "### Tasks\n"
        "- [ ] Run gh run list confirm the next 1 completed live run.\n"
        "### Acceptance Criteria\n"
        "- [x] gh run list show the next 1 completed live wave after commit 43d41d38.\n"
    )
    report = {
        "anchor_sha": "43d41d38b143e7ba8b74af9436af4ac9dde9d2dd",
        "live_wave_meets_acceptance": False,
        "inspected_run_id": 52060180450,
        "newest_post_anchor_run_id": 52060180450,
        "accepting_run_id": None,
        "job_outcomes": {
            "Prepare version sync": "success",
            "Sync stranske/Travel-Plan-Permission": "success",
            "Sync paired stranske/trip-planner": "failure",
        },
        "detail": "paired job failed",
    }
    updated = refresh.pr_body_with_task1_evidence(body, report, repo=refresh.REPO)
    assert "- [ ] Run gh run list" in updated
    assert "- [ ] gh run list show" in updated
    assert refresh._TASK1_EVIDENCE_START in updated
    assert "52060180450" in updated
    assert "live_wave_meets_acceptance:** `False`" in updated


def test_refresh_dry_run_without_token(monkeypatch, capsys) -> None:
    sample_report = {
        "anchor_sha": "43d41d38b143e7ba8b74af9436af4ac9dde9d2dd",
        "live_wave_meets_acceptance": False,
        "inspected_run_id": 1,
        "newest_post_anchor_run_id": 1,
        "accepting_run_id": None,
        "job_outcomes": {},
        "detail": "blocked",
    }
    monkeypatch.setattr(refresh.verify, "build_live_wave_report", lambda *a, **k: sample_report)
    monkeypatch.setattr(refresh, "resolve_pull_numbers", lambda *a, **k: [6376])
    monkeypatch.setattr(
        refresh.api_client, "fetch_pull_request", lambda *a, **k: {"body": "- [x] AC\n"}
    )
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("WORKFLOWS_TOKEN", raising=False)
    assert refresh.main(["--pull-number", "6376"]) == 0
    captured = capsys.readouterr()
    assert "--- PR #6376 body ---" in captured.out
