"""Unit tests for consumer sync PR Python CI gate helpers."""

from __future__ import annotations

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
