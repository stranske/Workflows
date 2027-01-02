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


def test_status_reads_post_session_adjudication_local_report_json(
    tmp_path: Path, monkeypatch, capsys
):
    """Status check must read the local JSON report written by session apply + report."""
    from types import SimpleNamespace

    from tools import verifier_shadow_corpus as corpus

    config = json.loads((corpus.ROOT / "config/verifier_shadow.json").read_text(encoding="utf-8"))
    min_runs = int(config["window"]["min_runs"])
    cases = [
        {
            "case_id": f"c{i}",
            "repo": "o/public",
            "pr": i + 1,
            "expected_verdict": "PASS",
            "category": "clean-pass",
            "evaluable": True,
            "production_snapshot": {
                "context": "## Acceptance Criteria\n- test_x passes\n",
                "diff": "+def test_x(): pass\n",
                "chain_depth": 0,
                "input_kind": "retrospective_capture",
            },
        }
        for i in range(min_runs)
    ]
    production = [
        {"provider": "openai", "model": "gpt-6.2-sol"},
        {"provider": "anthropic", "model": "claude-sonnet-5-5"},
    ]
    candidate_cfg = {
        **config,
        "candidates": [{"provider": "anthropic", "model": "claude-sonnet-5-6"}],
    }

    def fake_eval(context, diff=None, model=None, provider=None):  # noqa: ARG001
        return SimpleNamespace(
            verdict="PASS",
            used_llm=True,
            error=None,
            confidence=0.9,
            concerns=[],
            summary="checked test_x against the diff",
            scores=None,
            files_not_reviewed=[],
        )

    records: list[dict] = []
    corpus.run_corpus(
        cases,
        records,
        candidate_cfg,
        production=production,
        judge=lambda case, prod, cfg: corpus.judge_case(
            case,
            prod,
            cfg,
            evaluator=fake_eval,
            externals=lambda *a: [],
            is_public=lambda _repo: True,
        ),
        client_factory=lambda _a: None,
        adjudicate_here=False,
    )

    shard_path = tmp_path / "corpus-0.json"
    shard_path.write_text(json.dumps(records), encoding="utf-8")

    # Apply blind session answers to the local shard file, then generate the local report JSON.
    answers_dir = tmp_path / "answers"
    answers_dir.mkdir()
    answer_payload = json.dumps(
        {
            "criteria": [{"id": "AC1", "text": "test_x passes"}],
            "reference_verdict": "PASS",
            "evaluations": [
                {
                    "label": chr(ord("A") + i),
                    "accuracy": "accurate",
                    "verdict_supported": True,
                    "errors": [],
                    "coverage": [{"id": "AC1", "status": "checked"}],
                    "usefulness": 4,
                }
                for i in range(10)
            ],
        }
    )
    for case in cases:
        (answers_dir / f"{case['case_id']}.json").write_text(answer_payload, encoding="utf-8")

    monkeypatch.setattr(corpus, "corpus_cases", lambda path=corpus.CORPUS: cases)
    assert (
        corpus.main(
            [
                "apply",
                str(shard_path),
                "--answers",
                str(answers_dir),
                "--adjudicator",
                "claude-opus-5-5",
            ]
        )
        == 0
    )

    local_report_json = tmp_path / "maint-89-run-52540827258-report.json"
    local_report_md = tmp_path / "maint-89-run-52540827258-report.md"
    cfg_path = tmp_path / "shadow_config.json"
    cfg_path.write_text(json.dumps(candidate_cfg), encoding="utf-8")
    assert (
        corpus.main(
            [
                "report",
                str(shard_path),
                "--markdown",
                str(local_report_md),
                "--json",
                str(local_report_json),
                "--config",
                str(cfg_path),
            ]
        )
        == 0
    )
    capsys.readouterr()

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

    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(
        status.fetch,
        "download_run_corpus_artifacts_via_api",
        lambda **_k: (_ for _ in ()).throw(AssertionError("must not download workflow artifacts")),
    )

    rc = status.main(
        [
            "--report-json",
            str(local_report_json),
            "--run-id",
            "52540827258",
            "--candidate",
            "anthropic:claude-sonnet-5-6",
            "--registry",
            str(registry),
            "--json",
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["phase"] == "meets_ready"
    assert out["report_status"] == "MEETS"
    assert out["adjudicated_runs"] == min_runs
    assert out["report_source"] == "local"
    assert out["run_id"] == "52540827258"


def test_status_without_ref_finds_run_dispatched_on_pr_branch(tmp_path: Path, monkeypatch, capsys):
    """Omitting --ref searches Maint 89 corpus dispatches across all branches."""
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
    seen_urls: list[str] = []

    def fake_api(url: str, *, token: str = ""):  # noqa: ARG001
        seen_urls.append(url)
        if "/runs?" in url:
            assert "branch=" not in url
            return {
                "workflow_runs": [
                    {
                        "id": 52540827258,
                        "head_branch": "orch/issue-6490",
                        "status": "completed",
                        "conclusion": "success",
                        "html_url": "https://example.com/run/52540827258",
                        "created_at": "2026-12-29T14:24:57Z",
                    }
                ]
            }
        if "/artifacts" in url:
            return {"artifacts": [{"name": status.REPORT_ARTIFACT}]}
        raise AssertionError(f"unexpected url: {url}")

    monkeypatch.setattr(status, "_api_get_json", fake_api)
    monkeypatch.setattr(
        status,
        "report_candidate_status",
        lambda **_k: status.CandidateReportProbe("INSUFFICIENT", 0, "ok"),
    )
    monkeypatch.setenv("GH_TOKEN", "tok")

    rc = status.main(
        [
            "--candidate",
            "anthropic:claude-sonnet-5-6",
            "--registry",
            str(registry),
            "--json",
        ]
    )
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out["phase"] == "adjudication_pending"
    assert out["run_id"] == "52540827258"
    assert out["run_branch"] == "orch/issue-6490"
    assert any("/runs?" in u for u in seen_urls)


def test_status_ref_main_surfaces_run_on_other_branch_when_main_has_none(
    tmp_path: Path, monkeypatch
):
    """When --ref main finds no dispatch on main, surface completed corpus runs from other branches."""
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

    def fake_list(*, repo: str, branch: str = "", token: str = "", limit: int = 30):  # noqa: ARG001
        if branch == "main":
            return []
        if branch == "":
            return [
                {
                    "id": 52540827258,
                    "head_branch": "orch/issue-6490",
                    "status": "completed",
                    "conclusion": "success",
                    "html_url": "https://example.com/run/52540827258",
                }
            ]
        return []

    monkeypatch.setattr(status, "list_workflow_dispatches", fake_list)
    monkeypatch.setattr(status, "run_has_corpus_report_artifact", lambda **_k: True)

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
    assert phase == "dispatch_needed"
    assert details["other_branch_run_id"] == "52540827258"
    assert details["other_branch"] == "orch/issue-6490"


def test_status_local_report_handles_pending_incomplete_missing_and_invalid_run(tmp_path: Path):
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
    pending_report = tmp_path / "pending.json"
    pending_report.write_text(
        json.dumps(
            {
                "candidates": [
                    {
                        "candidate": "anthropic:claude-sonnet-5-6",
                        "status": "INSUFFICIENT",
                        "adjudicated_runs": 0,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    phase, details = status.evaluate_status(
        repo="stranske/Workflows",
        branch="",
        candidate="anthropic:claude-sonnet-5-6",
        model_id="claude-sonnet-5-6",
        registry_path=registry,
        profile="verifier-balanced",
        provider="anthropic",
        run_id=None,
        token="",
        report_path=pending_report,
    )
    assert phase == "adjudication_pending"
    assert details["report_source"] == "local"

    incomplete_report = tmp_path / "incomplete.json"
    incomplete_report.write_text(
        json.dumps(
            {
                "candidates": [
                    {
                        "candidate": "anthropic:claude-sonnet-5-6",
                        "status": "DOES NOT MEET",
                        "adjudicated_runs": 12,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    phase, _ = status.evaluate_status(
        repo="stranske/Workflows",
        branch="",
        candidate="anthropic:claude-sonnet-5-6",
        model_id="claude-sonnet-5-6",
        registry_path=registry,
        profile="verifier-balanced",
        provider="anthropic",
        run_id=None,
        token="",
        report_path=incomplete_report,
    )
    assert phase == "adjudication_incomplete"

    phase, details = status.evaluate_status(
        repo="stranske/Workflows",
        branch="",
        candidate="anthropic:claude-sonnet-5-6",
        model_id="claude-sonnet-5-6",
        registry_path=registry,
        profile="verifier-balanced",
        provider="anthropic",
        run_id=None,
        token="",
        report_path=tmp_path / "does-not-exist.json",
    )
    assert phase == "report_unavailable"
    assert details["report_probe"] == "missing_report"

    phase, details = status.evaluate_status(
        repo="stranske/Workflows",
        branch="",
        candidate="anthropic:claude-sonnet-5-6",
        model_id="claude-sonnet-5-6",
        registry_path=registry,
        profile="verifier-balanced",
        provider="anthropic",
        run_id="not-a-number",
        token="",
        report_path=pending_report,
    )
    assert phase == "invalid_run"
    assert details["run_validation"] == "invalid_run_id"
