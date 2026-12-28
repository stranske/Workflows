"""Unit tests for Maint 52 live-wave verifier (Workflows#6115)."""

from __future__ import annotations

import json
from pathlib import Path

from scripts import maint52_wave_acceptance as acceptance
from scripts import maint52_wave_verify as verify

FIXTURES = Path(__file__).resolve().parent / "fixtures"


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
