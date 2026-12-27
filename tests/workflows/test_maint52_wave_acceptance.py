"""Acceptance helpers for Maint 52 paired live waves (Workflows#6115)."""

from __future__ import annotations

import json
from pathlib import Path

from scripts import maint52_wave_acceptance as acceptance

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_live_wave_requires_schedule_or_push_success_and_three_core_jobs() -> None:
    jobs = [
        {"name": "Prepare version sync", "conclusion": "success"},
        {"name": "Sync stranske/Travel-Plan-Permission", "conclusion": "success"},
        {"name": "Sync paired stranske/trip-planner", "conclusion": "success"},
    ]
    assert acceptance.live_wave_meets_acceptance(
        event="schedule", run_conclusion="success", jobs=jobs
    )
    assert not acceptance.live_wave_meets_acceptance(
        event="workflow_dispatch", run_conclusion="success", jobs=jobs
    )
    assert not acceptance.live_wave_meets_acceptance(
        event="schedule", run_conclusion="failure", jobs=jobs
    )


def test_post_anchor_schedule_52060180450_does_not_meet_acceptance() -> None:
    payload = json.loads((FIXTURES / "maint52_run_52060180450_jobs.json").read_text())
    run = payload["run"]
    jobs = payload["jobs"]
    assert run["created_at"] >= acceptance.PAIRED_WAVE_ANCHOR_ISO
    assert acceptance.live_wave_job_outcomes(jobs) == {
        "Prepare version sync": "success",
        "Sync stranske/Travel-Plan-Permission": "success",
        "Sync paired stranske/trip-planner": "failure",
    }
    assert not acceptance.live_wave_meets_acceptance(
        event=run["event"],
        run_conclusion=run["conclusion"],
        jobs=jobs,
    )


def test_first_live_wave_after_anchor_prefers_newest_schedule_run() -> None:
    runs = [
        {
            "id": 52078348800,
            "event": "workflow_dispatch",
            "conclusion": "success",
            "created_at": "2026-12-27T07:59:40Z",
        },
        {
            "id": 52060180450,
            "event": "schedule",
            "conclusion": "failure",
            "created_at": "2026-12-27T05:02:12Z",
        },
        {
            "id": 50583767613,
            "event": "schedule",
            "conclusion": "success",
            "created_at": "2026-12-20T05:02:01Z",
        },
    ]
    pick = acceptance.first_live_wave_run_after_anchor(runs)
    assert pick is not None
    assert pick["id"] == 52060180450
