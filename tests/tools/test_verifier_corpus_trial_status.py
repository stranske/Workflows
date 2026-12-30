"""Maint 89 corpus trial phase detection for operator tasks."""

from __future__ import annotations

import json
from pathlib import Path

from tools import verifier_corpus_trial_status as status


def test_run_has_corpus_report_artifact_true(monkeypatch):
    def fake_json(url: str, *, token: str = ""):  # noqa: ARG001
        assert "artifacts" in url
        return {
            "artifacts": [
                {"name": "verifier-shadow-corpus-0"},
                {"name": status.REPORT_ARTIFACT},
            ]
        }

    monkeypatch.setattr(status, "_api_get_json", fake_json)
    assert status.run_has_corpus_report_artifact(repo="stranske/Workflows", run_id="52540827258")


def test_find_latest_corpus_dispatch_run_skips_failed(monkeypatch):
    runs = [
        {"id": 1, "status": "completed", "conclusion": "failure"},
        {"id": 2, "status": "completed", "conclusion": "success"},
    ]
    monkeypatch.setattr(
        status,
        "list_workflow_dispatches",
        lambda **kwargs: runs,  # noqa: ARG005
    )

    def has_report(*, repo: str, run_id: str, token: str = ""):  # noqa: ARG001
        return run_id == "2"

    monkeypatch.setattr(status, "run_has_corpus_report_artifact", has_report)
    found = status.find_latest_corpus_dispatch_run(
        repo="stranske/Workflows", branch="orch/issue-6490"
    )
    assert found is not None
    assert found["id"] == 2


def test_evaluate_status_promoted_when_registry_matches(tmp_path: Path):
    registry = tmp_path / "model_registry.json"
    registry.write_text(
        json.dumps(
            {
                "selections": [
                    {
                        "profile": "verifier-balanced",
                        "provider": "anthropic",
                        "model_id": "claude-sonnet-5-6",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    phase, details = status.evaluate_status(
        repo="stranske/Workflows",
        branch="orch/issue-6490",
        candidate="anthropic:claude-sonnet-5-6",
        model_id="claude-sonnet-5-6",
        registry_path=registry,
        profile="verifier-balanced",
        provider="anthropic",
        run_id=None,
        token="",
    )
    assert phase == "promoted"
    assert details["registry_model_id"] == "claude-sonnet-5-6"


def test_evaluate_status_adjudication_pending_without_token(tmp_path: Path, monkeypatch):
    registry = tmp_path / "model_registry.json"
    registry.write_text(
        json.dumps(
            {
                "selections": [
                    {
                        "profile": "verifier-balanced",
                        "provider": "anthropic",
                        "model_id": "claude-sonnet-5-5",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        status,
        "find_latest_corpus_dispatch_run",
        lambda **kwargs: {  # noqa: ARG005
            "id": 52540827258,
            "html_url": "https://example.com/run",
            "created_at": "2026-12-29T14:24:57Z",
        },
    )
    monkeypatch.setattr(
        status,
        "report_candidate_status",
        lambda **kwargs: (None, None),  # noqa: ARG005
    )
    phase, details = status.evaluate_status(
        repo="stranske/Workflows",
        branch="orch/issue-6490",
        candidate="anthropic:claude-sonnet-5-6",
        model_id="claude-sonnet-5-6",
        registry_path=registry,
        profile="verifier-balanced",
        provider="anthropic",
        run_id=None,
        token="",
    )
    assert phase == "adjudication_pending"
    assert details["run_id"] == "52540827258"


def test_main_json_meets_ready(tmp_path: Path, monkeypatch, capsys):
    registry = tmp_path / "model_registry.json"
    registry.write_text(
        json.dumps(
            {
                "selections": [
                    {
                        "profile": "verifier-balanced",
                        "provider": "anthropic",
                        "model_id": "claude-sonnet-5-5",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        status,
        "evaluate_status",
        lambda **kwargs: (  # noqa: ARG005
            "meets_ready",
            {"run_id": "9", "report_status": "MEETS", "adjudicated_runs": 18},
        ),
    )
    rc = status.main(
        [
            "--ref",
            "orch/issue-6490",
            "--registry",
            str(registry),
            "--json",
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["phase"] == "meets_ready"
