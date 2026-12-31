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
        lambda **kwargs: status.CandidateReportProbe(None, None, "missing_token"),  # noqa: ARG005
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
    assert phase == "missing_token"
    assert status.phase_exit_code(phase) == 2
    assert details["run_id"] == "52540827258"
    assert details["report_probe"] == "missing_token"


def test_run_is_maint89_corpus_dispatch():
    assert status.run_is_maint89_corpus_dispatch(
        {"path": ".github/workflows/maint-89-verifier-shadow-report.yml"}
    )
    assert not status.run_is_maint89_corpus_dispatch({"path": ".github/workflows/ci.yml"})


def test_validate_explicit_corpus_run_rejects_wrong_workflow(monkeypatch):
    monkeypatch.setattr(
        status,
        "fetch_workflow_run",
        lambda **kwargs: {"path": ".github/workflows/ci.yml"},  # noqa: ARG005
    )
    monkeypatch.setattr(
        status, "run_has_corpus_report_artifact", lambda **kwargs: True
    )  # noqa: ARG005
    _run, err = status.validate_explicit_corpus_run(
        repo="stranske/Workflows",
        run_id="1",
        token="tok",
    )
    assert _run is None
    assert err == "wrong_workflow"


def test_evaluate_status_invalid_run_on_explicit_id(tmp_path: Path, monkeypatch):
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
        "validate_explicit_corpus_run",
        lambda **kwargs: (None, "wrong_workflow"),  # noqa: ARG005
    )
    phase, details = status.evaluate_status(
        repo="stranske/Workflows",
        branch="main",
        candidate="anthropic:claude-sonnet-5-6",
        model_id="claude-sonnet-5-6",
        registry_path=registry,
        profile="verifier-balanced",
        provider="anthropic",
        run_id="999",
        token="tok",
    )
    assert phase == "invalid_run"
    assert details["run_validation"] == "wrong_workflow"


def test_evaluate_status_report_unavailable_on_download_error(tmp_path: Path, monkeypatch):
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
        lambda **kwargs: {"id": 5},  # noqa: ARG005
    )
    monkeypatch.setattr(
        status,
        "report_candidate_status",
        lambda **kwargs: status.CandidateReportProbe(None, None, "download_error"),  # noqa: ARG005
    )
    phase, details = status.evaluate_status(
        repo="stranske/Workflows",
        branch="main",
        candidate="anthropic:claude-sonnet-5-6",
        model_id="claude-sonnet-5-6",
        registry_path=registry,
        profile="verifier-balanced",
        provider="anthropic",
        run_id=None,
        token="tok",
    )
    assert phase == "report_unavailable"
    assert details["report_probe"] == "download_error"


def test_evaluate_status_pending_when_report_insufficient_zero_runs(tmp_path: Path, monkeypatch):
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
        lambda **kwargs: {"id": 5},  # noqa: ARG005
    )
    monkeypatch.setattr(
        status,
        "report_candidate_status",
        lambda **kwargs: status.CandidateReportProbe("INSUFFICIENT", 0, "ok"),  # noqa: ARG005
    )
    phase, details = status.evaluate_status(
        repo="stranske/Workflows",
        branch="main",
        candidate="anthropic:claude-sonnet-5-6",
        model_id="claude-sonnet-5-6",
        registry_path=registry,
        profile="verifier-balanced",
        provider="anthropic",
        run_id=None,
        token="tok",
    )
    assert phase == "adjudication_pending"
    assert details["report_status"] == "INSUFFICIENT"
    assert details["adjudicated_runs"] == 0


def test_evaluate_status_incomplete_when_adjudicated_but_not_meets(tmp_path: Path, monkeypatch):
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
        lambda **kwargs: {"id": 5},  # noqa: ARG005
    )
    monkeypatch.setattr(
        status,
        "report_candidate_status",
        lambda **kwargs: status.CandidateReportProbe("DOES NOT MEET", 12, "ok"),  # noqa: ARG005
    )
    phase, details = status.evaluate_status(
        repo="stranske/Workflows",
        branch="main",
        candidate="anthropic:claude-sonnet-5-6",
        model_id="claude-sonnet-5-6",
        registry_path=registry,
        profile="verifier-balanced",
        provider="anthropic",
        run_id=None,
        token="tok",
    )
    assert phase == "adjudication_incomplete"
    assert details["adjudicated_runs"] == 12


def test_evaluate_status_zero_adjudicated_runs_never_incomplete(tmp_path: Path, monkeypatch):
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
        lambda **kwargs: {"id": 5},  # noqa: ARG005
    )

    def probe_factory(st: str | None):
        def probe(**kwargs):  # noqa: ARG001
            return status.CandidateReportProbe(st, 0, "ok")

        return probe

    for report_status in ("INSUFFICIENT", "DOES NOT MEET", None):
        monkeypatch.setattr(
            status,
            "report_candidate_status",
            probe_factory(report_status),
        )
        phase, details = status.evaluate_status(
            repo="stranske/Workflows",
            branch="main",
            candidate="anthropic:claude-sonnet-5-6",
            model_id="claude-sonnet-5-6",
            registry_path=registry,
            profile="verifier-balanced",
            provider="anthropic",
            run_id=None,
            token="tok",
        )
        assert phase != "adjudication_incomplete", report_status
        assert details.get("adjudicated_runs") == 0

    for adj in (0, None):

        def meets_probe_factory(adj_runs: int | None):
            def probe(**kwargs):  # noqa: ARG001
                return status.CandidateReportProbe("MEETS", adj_runs, "ok")

            return probe

        monkeypatch.setattr(
            status,
            "report_candidate_status",
            meets_probe_factory(adj),
        )
        phase, _details = status.evaluate_status(
            repo="stranske/Workflows",
            branch="main",
            candidate="anthropic:claude-sonnet-5-6",
            model_id="claude-sonnet-5-6",
            registry_path=registry,
            profile="verifier-balanced",
            provider="anthropic",
            run_id=None,
            token="tok",
        )
        assert phase != "meets_ready", adj
        assert phase == "adjudication_pending", adj


def test_report_candidate_status_cleans_temp_dir(tmp_path: Path, monkeypatch):
    created: list[Path] = []

    def fake_mkdtemp(*, prefix: str):  # noqa: ARG001
        path = tmp_path / f"dir-{len(created)}"
        path.mkdir()
        created.append(path)
        return str(path)

    monkeypatch.setattr(status.tempfile, "mkdtemp", fake_mkdtemp)
    monkeypatch.setattr(
        status.fetch,
        "download_run_corpus_artifacts_via_api",
        lambda **kwargs: 1,  # noqa: ARG005
    )
    probe = status.report_candidate_status(
        repo="stranske/Workflows",
        run_id="1",
        candidate="anthropic:claude-sonnet-5-6",
        token="tok",
    )
    assert probe.reason == "download_error"
    assert len(created) == 1
    assert not created[0].exists()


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
