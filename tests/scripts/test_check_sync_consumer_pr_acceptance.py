"""Tests for live Trend_Model_Project#6300 acceptance probes (offline stubs)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts import check_sync_consumer_pr_acceptance as probe
from scripts.runner_lib import sync_consumer_pr_acceptance as scpa

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "issue_5836"


def test_probe_consumer_pr_uses_evaluator(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = json.loads((FIXTURES / "graphql_satisfied.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(probe, "fetch_consumer_pr_graphql", lambda _token: payload)
    ok, reasons, details = probe.probe_consumer_pr("token")
    assert ok
    assert reasons == []
    assert details["head_ref_oid"].startswith("aaaaaaaa")


def test_probe_maint71_wires_run_and_log(monkeypatch: pytest.MonkeyPatch) -> None:
    log = (FIXTURES / "maint71_log_good.txt").read_text(encoding="utf-8")
    monkeypatch.setattr(
        probe,
        "_latest_maint71_run",
        lambda _token: {"id": 1, "conclusion": "success"},
    )
    monkeypatch.setattr(probe, "_maint71_run_log", lambda _database_id, _token: log)
    ok, reasons, details = probe.probe_maint71("token")
    assert ok
    assert reasons == []
    assert details["database_id"] == 1
    assert details["mentions_consumer_pr"] is True


def test_probe_handoff_timing_passes_when_handoff_first(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = json.loads((FIXTURES / "graphql_satisfied.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(probe, "fetch_consumer_pr_graphql", lambda _token: payload)
    monkeypatch.setattr(
        probe,
        "_all_issue_comments",
        lambda *_args: [
            {"body": "sync-core/v1 handoff", "created_at": "2026-12-09T10:00:00Z"},
        ],
    )
    ok, reasons, details = probe.probe_handoff_timing("token")
    assert ok
    assert reasons == []
    assert details["handoff_predates_head"] is True
    assert details["head_committed_at"] == "2026-12-09T14:00:00Z"


def test_probe_handoff_timing_fails_when_handoff_after_head(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = json.loads((FIXTURES / "graphql_satisfied.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(probe, "fetch_consumer_pr_graphql", lambda _token: payload)
    monkeypatch.setattr(
        probe,
        "_all_issue_comments",
        lambda *_args: [
            {"body": "sync-core/v1 handoff", "created_at": "2026-12-09T20:00:00Z"},
        ],
    )
    ok, reasons, details = probe.probe_handoff_timing("token")
    assert not ok
    assert details["handoff_predates_head"] is False
    assert any("after head commit" in reason for reason in reasons)


def test_replay_stale_fixture_via_cli_graphql() -> None:
    failing = json.loads((FIXTURES / "graphql_stale_unresolved.json").read_text(encoding="utf-8"))
    ok, reasons = scpa.evaluate_consumer_pr_graphql(failing)
    assert not ok
    assert scpa.STALE_HEAD_PREFIX in reasons[0]


def test_replay_fixtures_offline() -> None:
    ok, failures, reports = probe.replay_fixtures(FIXTURES)
    assert ok, failures
    assert reports["consumer_pr_satisfied_fixture"]["ok"] is True
    assert reports["consumer_pr_stale_fixture"]["ok"] is False
    assert reports["maint71_log_fixture"]["ok"] is True
    assert reports["handoff_timing_fixture"]["ok"] is True


def test_main_replay_fixtures_flag() -> None:
    assert probe.main(["--replay-fixtures", "--fixtures-dir", str(FIXTURES)]) == 0


def test_consumer_pr_task_from_stale_graphql_file() -> None:
    stale = FIXTURES / "graphql_stale_unresolved.json"
    exit_code = probe.main(
        ["consumer-pr-task", "--graphql-file", str(stale), "--json"],
    )
    assert exit_code == 1


def test_consumer_pr_task_from_resolved_graphql_file() -> None:
    resolved = FIXTURES / "graphql_resolved_advanced_head.json"
    exit_code = probe.main(
        ["consumer-pr-task", "--graphql-file", str(resolved), "--json"],
    )
    assert exit_code == 0


def test_task1_gh_api_argv_matches_checklist_query() -> None:
    argv = probe.task1_gh_api_argv()
    assert argv[:3] == ["gh", "api", "graphql"]
    assert argv[3] == "-f"
    assert scpa.normalize_graphql_query(argv[4].removeprefix("query=")) == (
        scpa.normalize_graphql_query(scpa.TASK_ACCEPTANCE_GRAPHQL_QUERY)
    )


def test_probe_consumer_pr_task_graphql_live_uses_gh_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stale = json.loads((FIXTURES / "graphql_stale_unresolved.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(
        probe,
        "fetch_consumer_pr_graphql_task_query_via_gh",
        lambda _token: stale,
    )
    monkeypatch.setattr(
        probe,
        "fetch_consumer_pr_graphql_task_query",
        lambda _token: stale,
    )
    ok, reasons, details = probe.probe_consumer_pr_task_graphql("token")
    assert not ok
    assert details["fetch_source"] == "gh_cli"
    assert details["head_ref_oid"].startswith(scpa.STALE_HEAD_PREFIX)
    assert any(scpa.STALE_HEAD_PREFIX in reason for reason in reasons)


def test_probe_consumer_pr_task_graphql_flags_rest_head_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stale = json.loads((FIXTURES / "graphql_stale_unresolved.json").read_text(encoding="utf-8"))
    satisfied = json.loads((FIXTURES / "graphql_satisfied.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(
        probe,
        "fetch_consumer_pr_graphql_task_query_via_gh",
        lambda _token: stale,
    )
    monkeypatch.setattr(probe, "fetch_consumer_pr_graphql_task_query", lambda _token: satisfied)
    ok, reasons, details = probe.probe_consumer_pr_task_graphql("token")
    assert not ok
    assert any("REST GraphQL headRefOid" in reason for reason in reasons)
    assert details["rest_head_ref_oid"] != details["head_ref_oid"]


def test_verify_acceptance_offline_cli() -> None:
    assert probe.main(["--verify-acceptance", "--offline", "--fixtures-dir", str(FIXTURES)]) == 0


def test_consumer_pr_task_snapshot_from_stale_graphql_file(
    capsys: pytest.CaptureFixture[str],
) -> None:
    stale = FIXTURES / "graphql_stale_unresolved.json"
    exit_code = probe.main(
        ["consumer-pr-task", "--graphql-file", str(stale), "--snapshot"],
    )
    assert exit_code == 1
    captured = capsys.readouterr()
    assert scpa.STALE_HEAD_PREFIX in captured.out
    assert "isResolved=False" in captured.out


def test_verify_tasks_offline_cli() -> None:
    assert probe.main(["--verify-tasks", "--offline", "--fixtures-dir", str(FIXTURES)]) == 0


def test_verify_tasks_offline_single_task_consumer_pr_graphql() -> None:
    exit_code = probe.main(
        [
            "--verify-tasks",
            "--offline",
            "--task-id",
            "consumer_pr_graphql",
            "--fixtures-dir",
            str(FIXTURES),
        ],
    )
    assert exit_code == 0


def test_offline_consumer_pr_graphql_task_uses_consumer_pr_task_probe() -> None:
    ok, report = probe.verify_tasks_offline(FIXTURES, task_id="consumer_pr_graphql")
    assert ok
    task = report["tasks"][0]
    assert task["id"] == "consumer_pr_graphql"
    details = task["details"]
    assert details["fetch_source"] == "fixture"
    assert details["query"] == "TASK_ACCEPTANCE_GRAPHQL_QUERY"
    assert details["gh_api_argv"] == probe.task1_gh_api_argv()
    assert details["positive_fixture"] == "graphql_resolved_advanced_head.json"
    assert details["stale_probe_passed"] is False


def test_verify_tasks_rejects_unknown_task_id() -> None:
    with pytest.raises(SystemExit) as exc_info:
        probe.main(
            [
                "--verify-tasks",
                "--offline",
                "--task-id",
                "not_a_task",
                "--fixtures-dir",
                str(FIXTURES),
            ],
        )
    assert exc_info.value.code == 2


def test_probe_maint71_uses_database_id_field(monkeypatch: pytest.MonkeyPatch) -> None:
    log = (FIXTURES / "maint71_log_good.txt").read_text(encoding="utf-8")
    monkeypatch.setattr(
        probe,
        "_latest_maint71_run",
        lambda _token: {"id": 1, "database_id": 42, "conclusion": "success"},
    )
    monkeypatch.setattr(probe, "_maint71_run_log", lambda database_id, _token: log)
    monkeypatch.setattr(probe, "_gh_latest_maint71_database_id", lambda _token: 42)
    ok, reasons, details = probe.probe_maint71("token")
    assert ok
    assert details["database_id"] == 42
    assert reasons == []


def test_verify_tasks_live_wires_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        probe,
        "probe_consumer_pr_task_graphql",
        lambda _token: (True, [], {"head_ref_oid": "abc", "acceptance_met": True}),
    )
    monkeypatch.setattr(probe, "probe_maint71", lambda _token: (True, [], {"database_id": 1}))
    monkeypatch.setattr(
        probe,
        "probe_handoff_timing",
        lambda _token: (True, [], {"handoff_predates_head": True}),
    )
    ok, report = probe.verify_tasks_live("token")
    assert ok
    assert len(report["tasks"]) == 3
    assert all(task["ok"] for task in report["tasks"])
