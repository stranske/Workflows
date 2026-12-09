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
    ok, reasons = probe.probe_consumer_pr("token")
    assert ok
    assert reasons == []


def test_probe_maint71_wires_run_and_log(monkeypatch: pytest.MonkeyPatch) -> None:
    log = (FIXTURES / "maint71_log_good.txt").read_text(encoding="utf-8")
    monkeypatch.setattr(
        probe,
        "_latest_maint71_run",
        lambda _token: {"id": 1, "conclusion": "success"},
    )
    monkeypatch.setattr(probe, "_maint71_run_log", lambda _database_id, _token: log)
    ok, reasons = probe.probe_maint71("token")
    assert ok
    assert reasons == []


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
    ok, reasons = probe.probe_handoff_timing("token")
    assert ok
    assert reasons == []


def test_replay_stale_fixture_via_cli_graphql() -> None:
    failing = json.loads((FIXTURES / "graphql_stale_unresolved.json").read_text(encoding="utf-8"))
    ok, reasons = scpa.evaluate_consumer_pr_graphql(failing)
    assert not ok
    assert scpa.STALE_HEAD_PREFIX in reasons[0]
