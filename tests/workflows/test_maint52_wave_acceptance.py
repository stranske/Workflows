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


def test_accepting_live_wave_skips_failed_and_picks_earliest_success() -> None:
    runs = [
        {
            "id": 52060180450,
            "event": "schedule",
            "conclusion": "failure",
            "created_at": "2026-12-27T05:02:12Z",
        },
        {
            "id": 52100000001,
            "event": "schedule",
            "conclusion": "success",
            "created_at": "2026-12-28T05:02:12Z",
        },
    ]
    ok_jobs = [
        {"name": "Prepare version sync", "conclusion": "success"},
        {"name": "Sync stranske/Travel-Plan-Permission", "conclusion": "success"},
        {"name": "Sync paired stranske/trip-planner", "conclusion": "success"},
    ]
    jobs_for_run = {
        52100000001: ok_jobs,
    }
    pick = acceptance.accepting_live_wave_run_after_anchor(runs, jobs_for_run=jobs_for_run)
    assert pick is not None
    assert pick["id"] == 52100000001


def test_first_live_wave_accepts_gh_run_list_created_at_field() -> None:
    runs = [
        {
            "databaseId": 52060180450,
            "event": "schedule",
            "conclusion": "failure",
            "createdAt": "2026-12-27T05:02:12Z",
        }
    ]
    pick = acceptance.first_live_wave_run_after_anchor(runs)
    assert pick is not None
    assert acceptance.run_database_id(pick) == 52060180450


def test_pair_job_log_deferred_and_advanced_inspection() -> None:
    deferred = (
        "dev-pin pairing: DEFERRED stranske/Travel-Plan-Permission@abc (TPP_PINNED_REF): "
        "blocking=1 pairable=0; producer HEAD def conflicts: pytest pin."
    )
    assert acceptance.classify_pair_job_log(deferred) == "deferred"
    assert acceptance.pair_job_log_meets_inspection(deferred)

    advanced = (
        "dev-pin pairing: advanced stranske/Travel-Plan-Permission@abc123456789 -> "
        "fedcba987654 (TPP_PINNED_REF): blocking=1 pairable=1 (missing snapshot); "
        "updated .github/workflows/ci.yml, tests/fixtures/tpp_dev_pins/fedcba987654/pyproject.toml"
    )
    assert acceptance.classify_pair_job_log(advanced) == "advanced"
    assert acceptance.pair_job_log_meets_inspection(advanced)

    co_resolves = "dev-pin pairing: stranske/Travel-Plan-Permission@abc (TPP_PINNED_REF) co-resolves; blocking=0"
    assert acceptance.classify_pair_job_log(co_resolves) == "co_resolves"
    assert not acceptance.pair_job_log_meets_inspection(co_resolves)


def test_pair_job_log_co_resolves_is_not_task2_inspection_evidence() -> None:
    """Workflows#6811 / #6231: co-resolution verifies existing pin+snapshot, not advance or defer."""
    log_text = (
        "dev-pin pairing: stranske/Travel-Plan-Permission@f0112688eb34 "
        "(TPP_PINNED_REF) co-resolves; blocking=0"
    )
    assert acceptance.classify_pair_job_log(log_text) == "co_resolves"
    assert not acceptance.pair_job_log_meets_inspection(log_text)


def test_pr_body_live_wave_gate_unchecks_false_ac1() -> None:
    body = (
        "### Tasks\n"
        "- [ ] Run gh run list confirm the next 1 completed live run (DRY_RUN: false).\n"
        "### Acceptance Criteria\n"
        "- [x] gh run list show the next 1 completed live wave after commit 43d41d38.\n"
    )
    updated = acceptance.pr_body_with_live_wave_gate_state(body, live_wave_meets_acceptance=False)
    assert "- [ ] Run gh run list" in updated
    assert "- [x] gh run list show" not in updated
    assert "- [ ] gh run list show" in updated


def test_pr_body_live_wave_gate_checks_when_acceptance_met() -> None:
    body = "- [ ] Run gh run list confirm the next 1 completed live run.\n"
    updated = acceptance.pr_body_with_live_wave_gate_state(body, live_wave_meets_acceptance=True)
    assert updated.startswith("- [x] Run gh run list")


def test_live_wave_blocking_context_describes_schedule_and_inspected_run() -> None:
    report = {
        "live_wave_meets_acceptance": False,
        "inspected_run_id": 52060180450,
        "candidate_created_at": "2026-12-27T05:02:12Z",
        "job_outcomes": {"Sync paired stranske/trip-planner": "failure"},
    }
    ctx = acceptance.live_wave_blocking_context(report)
    assert ctx is not None
    assert acceptance.LIVE_WAVE_SCHEDULE_CRON in ctx
    assert "52060180450" in ctx
    assert "#6371" in ctx
    assert acceptance.UV_AGE_LIMIT_UV_PIP_FIX_SHA[:12] in ctx
    assert acceptance.UV_AGE_LIMIT_UV_PIP_FIX_ISO in ctx
    assert "autofix-versions.env" in ctx
    assert acceptance.live_wave_blocking_context({"live_wave_meets_acceptance": True}) is None


def test_run_created_before_uv_pip_fix_classifies_schedule_52060180450() -> None:
    run = {
        "databaseId": 52060180450,
        "createdAt": "2026-12-27T05:02:12Z",
    }
    assert acceptance.run_created_before_uv_pip_fix(run)
    assert not acceptance.run_created_before_uv_pip_fix(
        {"createdAt": acceptance.UV_AGE_LIMIT_UV_PIP_FIX_ISO}
    )


def test_runs_as_gh_run_list_json_matches_snapshot_fixture() -> None:
    payload = json.loads(
        (FIXTURES / "maint52_post_anchor_live_runs_snapshot.json").read_text(encoding="utf-8")
    )
    rows = acceptance.runs_as_gh_run_list_json(payload["runs"])
    assert rows == payload["runs"]


def test_pair_job_log_ignores_echoed_matrix_repo_deferred_shell_template() -> None:
    """Run 52060180450 job 160971577815: step header echoes deferred warning for $MATRIX_REPO."""
    log_text = (
        'echo "::warning::Dev-tool wave deferred for $MATRIX_REPO until its configured '
        'producer default-branch HEAD co-resolves"\n'
        "python scripts/sync_dev_dependencies.py ...\n"
        "Error: Process completed with exit code 2.\n"
    )
    assert acceptance.classify_pair_job_log(log_text) == "unknown"
    assert not acceptance.pair_job_log_meets_inspection(log_text)


def test_pair_job_log_workflow_warning_with_concrete_repo_is_deferred() -> None:
    log_text = (
        "::warning::Dev-tool wave deferred for stranske/trip-planner until its configured "
        "producer default-branch HEAD co-resolves"
    )
    assert acceptance.classify_pair_job_log(log_text) == "deferred"
    assert acceptance.pair_job_log_meets_inspection(log_text)


def test_post_anchor_snapshot_still_has_no_accepting_live_wave() -> None:
    """Pinned Actions list snapshot; refresh when a post-anchor live wave fully succeeds."""
    payload = json.loads(
        (FIXTURES / "maint52_post_anchor_live_runs_snapshot.json").read_text(encoding="utf-8")
    )
    runs = payload["runs"]
    jobs_fixture = json.loads((FIXTURES / "maint52_run_52060180450_jobs.json").read_text())
    jobs_for_run = {jobs_fixture["run"]["id"]: jobs_fixture["jobs"]}
    assert acceptance.accepting_live_wave_run_after_anchor(runs, jobs_for_run=jobs_for_run) is None
