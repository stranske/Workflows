"""Unit tests for consumer sync PR Python CI gate helpers."""

from __future__ import annotations

import json
from unittest.mock import Mock

from scripts.consumer_sync import consumer_pr_python_gate as gate


def test_find_ci_run_id_prefers_successful_ci() -> None:
    runs = [
        {"name": "Gate", "conclusion": "success", "id": 1},
        {"name": "CI", "conclusion": "failure", "id": 2},
        {"name": "CI", "conclusion": "success", "id": 3},
    ]
    assert gate.find_ci_run_id(runs) == 3


def test_python_ci_315_job_selects_named_job() -> None:
    session = Mock()
    session.get.return_value = Mock(
        status_code=200,
        json=lambda: {
            "jobs": [
                {"name": "Python CI / lint-ruff", "conclusion": "success", "id": 10},
                {"name": gate.PYTHON_CI_JOB_NAME, "conclusion": "success", "id": 99},
            ]
        },
    )
    job = gate.python_ci_315_job(session, "stranske", "trip-planner", 47554408098)
    assert job == {
        "job_name": gate.PYTHON_CI_JOB_NAME,
        "conclusion": "success",
        "database_id": 99,
    }


def test_find_maint_68_trip_planner_sync_matches_source_and_job() -> None:
    session = Mock()
    session.get.side_effect = [
        Mock(
            status_code=200,
            json=lambda: {
                "workflow_runs": [
                    {
                        "id": 47554221457,
                        "head_sha": "9b5ba4db4cab",
                        "conclusion": "success",
                        "display_title": (
                            "Maint 68 canary auto source=47a8a89659695a0281f9beca207001ec532da4ee"
                        ),
                    }
                ]
            },
        ),
        Mock(
            status_code=200,
            json=lambda: {
                "jobs": [
                    {
                        "name": "Sync stranske/trip-planner",
                        "conclusion": "success",
                        "id": 145781016197,
                    },
                ]
            },
        ),
    ]
    found = gate.find_maint_68_trip_planner_sync(
        session,
        "stranske/Workflows",
        "stranske/trip-planner",
        min_source_sha="47a8a89659695a0281f9beca207001ec532da4ee",
    )
    assert found is not None
    assert found["run_id"] == 47554221457
    assert found["sync_job_id"] == 145781016197


def test_parse_consumer_sync_pr_metadata_from_pr_body() -> None:
    payload = {
        "source_commit": "47a8a89659695a0281f9beca207001ec532da4ee",
        "sync_branch": "sync/workflows-candidate",
        "run_id": "47554221457",
    }
    body = f"<!-- workflows-consumer-sync:v1 {json.dumps(payload)} -->\n"
    meta = gate.parse_consumer_sync_pr_metadata(body)
    assert meta is not None
    assert meta["source_commit"] == "47a8a89659695a0281f9beca207001ec532da4ee"


def test_find_pr_body_sync_head_record_accepts_maint_68_metadata() -> None:
    head_sha = "7e91ed5ba44f17a082f0a896b22d3c9f3be69a05"
    head = {
        "sha": head_sha,
        "ref": "sync/workflows-candidate",
        "consumer_sync_metadata": {
            "source_commit": "47a8a89659695a0281f9beca207001ec532da4ee",
            "sync_branch": "sync/workflows-candidate",
            "run_id": "47554221457",
        },
    }
    record = gate.find_pr_body_sync_head_record(
        head,
        head_sha=head_sha,
        min_source_sha="47a8a89659695a0281f9beca207001ec532da4ee",
    )
    assert record is not None
    assert record["maint_68_run_id"] == 47554221457


def test_format_sync_head_record_comment_includes_marker() -> None:
    body = gate.format_sync_head_record_comment(
        head_sha="a" * 40,
        workflows_source_sha="47a8a89659695a0281f9beca207001ec532da4ee",
        maint_68_run_id=47554221457,
        round_label="unit-test",
    )
    assert gate.SYNC_HEAD_RECORD_MARKER in body
    assert "a" * 40 in body


def test_gh_ci_gate_snapshot_shapes_run_list_and_gate_view() -> None:
    session = Mock()
    session.get.side_effect = [
        Mock(
            status_code=200,
            json=lambda: {
                "workflow_runs": [
                    {"name": "Gate", "conclusion": "success", "id": 1},
                    {"name": "CI", "conclusion": "success", "id": 47554408098},
                ]
            },
        ),
        Mock(
            status_code=200,
            json=lambda: {
                "jobs": [
                    {"name": gate.PYTHON_CI_JOB_NAME, "conclusion": "success", "id": 99},
                ]
            },
        ),
    ]
    snap = gate.gh_ci_gate_snapshot(session, "stranske", "trip-planner", "b" * 40, limit=10)
    assert snap["gate_run_id"] == 47554408098
    assert snap["run_list"][0]["workflowName"] == "Gate"
    assert snap["gate_view"]["headSha"] == "b" * 40


def test_build_report_t1_passes_with_pr_body_sync_record_only() -> None:
    head_sha = "7e91ed5ba44f17a082f0a896b22d3c9f3be69a05"
    sync_meta = {
        "source_commit": "47a8a89659695a0281f9beca207001ec532da4ee",
        "sync_branch": "sync/workflows-candidate",
        "run_id": "47554221457",
    }
    session = Mock()
    session.get.side_effect = [
        Mock(
            status_code=200,
            json=lambda: {
                "head": {"sha": head_sha, "ref": "sync/workflows-candidate"},
                "body": f"<!-- workflows-consumer-sync:v1 {json.dumps(sync_meta)} -->",
            },
        ),
        Mock(
            status_code=200,
            json=lambda: {
                "workflow_runs": [{"name": "CI", "conclusion": "success", "id": 47554408098}]
            },
        ),
        Mock(
            status_code=200,
            json=lambda: {
                "jobs": [
                    {"name": gate.PYTHON_CI_JOB_NAME, "conclusion": "success", "id": 1},
                ]
            },
        ),
        Mock(
            status_code=200,
            json=lambda: {
                "workflow_runs": [
                    {
                        "id": 47554221457,
                        "head_sha": "9b5ba4db4cab",
                        "conclusion": "success",
                        "display_title": "Maint 68 canary source=47a8a89659695a0281f9beca207001ec532da4ee",
                    }
                ]
            },
        ),
        Mock(
            status_code=200,
            json=lambda: {
                "jobs": [
                    {"name": "Sync stranske/trip-planner", "conclusion": "success", "id": 2},
                ]
            },
        ),
        Mock(status_code=200, json=lambda: []),
        Mock(
            status_code=200,
            json=lambda: {
                "workflow_runs": [{"name": "CI", "conclusion": "success", "id": 47554408098}]
            },
        ),
        Mock(
            status_code=200,
            json=lambda: {
                "jobs": [
                    {"name": gate.PYTHON_CI_JOB_NAME, "conclusion": "success", "id": 1},
                ]
            },
        ),
    ]
    report = gate.build_trip_planner_refresh_report(
        session,
        stale_head_sha="c6c8373785c99d26e72114472b9c6d4789ef7d62",
        min_workflows_source_sha="47a8a89659695a0281f9beca207001ec532da4ee",
    )
    assert report["sync_head_record_pr_body"] is not None
    assert report["sync_head_record_comment"] is None
    assert report["tasks"]["t1_maint_68_and_head_recorded"] is True


def test_build_report_tasks_pass_with_refreshed_head() -> None:
    session = Mock()
    session.get.side_effect = [
        Mock(
            status_code=200,
            json=lambda: {
                "head": {
                    "sha": "7e91ed5ba44f17a082f0a896b22d3c9f3be69a05",
                    "ref": "sync/workflows-candidate",
                }
            },
        ),
        Mock(
            status_code=200,
            json=lambda: {
                "workflow_runs": [{"name": "CI", "conclusion": "success", "id": 47554408098}]
            },
        ),
        Mock(
            status_code=200,
            json=lambda: {
                "jobs": [
                    {"name": gate.PYTHON_CI_JOB_NAME, "conclusion": "success", "id": 145781304277},
                ]
            },
        ),
        Mock(
            status_code=200,
            json=lambda: {
                "workflow_runs": [
                    {
                        "id": 47554221457,
                        "head_sha": "9b5ba4db4cab",
                        "conclusion": "success",
                        "display_title": "Maint 68 canary source=47a8a89659695a0281f9beca207001ec532da4ee",
                    }
                ]
            },
        ),
        Mock(
            status_code=200,
            json=lambda: {
                "jobs": [
                    {"name": "Sync stranske/trip-planner", "conclusion": "success", "id": 1},
                ]
            },
        ),
        Mock(
            status_code=200,
            json=lambda: [
                {
                    "id": 1,
                    "body": (
                        f"{gate.SYNC_HEAD_RECORD_MARKER} ok -->\n"
                        "head `7e91ed5ba44f17a082f0a896b22d3c9f3be69a05`"
                    ),
                }
            ],
        ),
        Mock(
            status_code=200,
            json=lambda: {
                "workflow_runs": [{"name": "CI", "conclusion": "success", "id": 47554408098}]
            },
        ),
        Mock(
            status_code=200,
            json=lambda: {
                "jobs": [
                    {"name": gate.PYTHON_CI_JOB_NAME, "conclusion": "success", "id": 145781304277},
                ]
            },
        ),
    ]
    report = gate.build_trip_planner_refresh_report(
        session,
        stale_head_sha="c6c8373785c99d26e72114472b9c6d4789ef7d62",
        min_workflows_source_sha="47a8a89659695a0281f9beca207001ec532da4ee",
    )
    assert report["head_refreshed_since_stale"] is True
    assert report["tasks"]["t1_maint_68_and_head_recorded"] is True
    assert report["tasks"]["t2_python_ci_315_success"] is True
    assert report["tasks"]["t2_gh_commands_reflected"] is True


def test_should_skip_maint_68_dispatch_when_t1_complete() -> None:
    head_sha = "7e91ed5ba44f17a082f0a896b22d3c9f3be69a05"
    report = {
        "tasks": {"t1_maint_68_and_head_recorded": True},
        "trip_planner_sync_pr": {"sha": head_sha},
        "maint_68_trip_planner_sync": {"run_id": 47554221457},
    }
    reason = gate.should_skip_maint_68_dispatch(report)
    assert reason is not None
    assert head_sha in reason
    assert "47554221457" in reason


def test_should_not_skip_maint_68_dispatch_when_t1_incomplete() -> None:
    report = {"tasks": {"t1_maint_68_and_head_recorded": False}}
    assert gate.should_skip_maint_68_dispatch(report) is None


def test_main_skips_dispatch_when_t1_already_satisfied(monkeypatch) -> None:
    head_sha = "7e91ed5ba44f17a082f0a896b22d3c9f3be69a05"
    report = {
        "trip_planner_sync_pr": {"sha": head_sha},
        "tasks": {
            "t1_maint_68_and_head_recorded": True,
            "t2_python_ci_315_success": True,
            "t2_gh_commands_reflected": True,
        },
    }

    monkeypatch.setattr(gate, "build_trip_planner_refresh_report", lambda *a, **k: report)
    monkeypatch.setattr(
        gate,
        "dispatch_maint_68_trip_planner",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not dispatch")),
    )

    assert (
        gate.main(
            [
                "--dispatch-maint-68",
                "--github-token",
                "test-token",
            ]
        )
        == 0
    )
