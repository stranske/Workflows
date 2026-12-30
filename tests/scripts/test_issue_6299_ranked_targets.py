"""Issue #6299 ranked targets (excluding sync_test_dependencies bundle)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from scripts import check_durable_tracker_liveness as liveness
from scripts import validate_run_contract as vrc
from scripts.langchain import followup_issue_generator
from tools import check_model_registry_freshness as registry_gate
from tools import discover_model_catalog as discovery
from tools import evaluate_model_benchmark as benchmark_eval


def test_issue_6299_followup_fence_array_falls_through_to_brace_scan() -> None:
    text = '```json\n[1, 2, 3]\n```\nTrailing {"ok": true}'
    assert followup_issue_generator._extract_json(text) == {"ok": True}


def test_issue_6299_followup_guard_annotates_blocked_payload_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        followup_issue_generator,
        "check_prompt_injection",
        lambda text: {"blocked": text == "evil", "reason": "injection"},
    )
    result = followup_issue_generator._guard_payloads(
        verification_text="ok",
        original_issue_text="evil",
        codex_log=None,
    )
    assert result["blocked"] is True
    assert "(source: original_issue)" in str(result["reason"])


def test_issue_6299_registry_partition_findings_splits_blocks() -> None:
    findings = [
        {"kind": "selection_missing", "detail": "a"},
        {"kind": "review_overdue", "detail": "b"},
    ]
    structural, advisory = registry_gate.partition_findings(findings)
    assert structural == [findings[0]]
    assert advisory == [findings[1]]


def test_issue_6299_evaluate_load_object_rejects_non_dict_json(tmp_path: Path) -> None:
    path = tmp_path / "bench.json"
    path.write_text("[1, 2, 3]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON object"):
        benchmark_eval._load_object(path)


def test_issue_6299_evaluate_main_reports_parse_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    policy = tmp_path / "policy.json"
    policy.write_text("{}", encoding="utf-8")
    assert benchmark_eval.main([str(broken), "--policy", str(policy)]) == 2
    assert "benchmark error" in capsys.readouterr().err


def test_issue_6299_evaluate_main_writes_output_when_recommendation_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    benchmark = {
        "benchmark_id": "b1",
        "profile": "verifier-balanced",
        "corpus_version": "c1",
        "prompt_version": "p1",
        "measured_at": "2026-07-10",
        "baseline_model_id": "baseline",
        "candidates": [],
    }
    bench_path = tmp_path / "bench.json"
    bench_path.write_text(json.dumps(benchmark), encoding="utf-8")
    policy_path = tmp_path / "policy.json"
    policy_path.write_text(
        json.dumps(
            {
                "policy_id": "p",
                "profiles": {
                    "verifier-balanced": {
                        "candidate_stage": {"required_case_categories": []},
                        "approval_stage": {"minimum_adjudicated_cases": 0, "quality_gates": {}},
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    out_path = tmp_path / "out.json"
    monkeypatch.setattr(
        benchmark_eval, "evaluate_benchmark", lambda *_a, **_k: {"recommended_model_id": None}
    )
    assert (
        benchmark_eval.main(
            [str(bench_path), "--policy", str(policy_path), "--output", str(out_path)]
        )
        == 1
    )
    assert out_path.exists()


def test_issue_6299_discover_parse_timestamp_accepts_numeric_epoch() -> None:
    parsed = discovery._parse_timestamp(1_700_000_000)
    assert parsed is not None and parsed.tzinfo is not None


def test_issue_6299_discover_parse_timestamp_rejects_unparseable_string() -> None:
    assert discovery._parse_timestamp("not-a-timestamp") is None


def test_issue_6299_discover_google_catalog_requires_models_list() -> None:
    with pytest.raises(ValueError, match="models list"):
        discovery.parse_catalog("google", {"models": "bad"})


def test_issue_6299_discover_fetch_openai_reports_missing_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    models, err = discovery.fetch_provider("openai")
    assert models is None
    assert err is not None and "OPENAI_API_KEY" in err


def test_issue_6299_liveness_github_token_prefers_gh_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GH_TOKEN", "gh-test-token")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert liveness._github_token() == "gh-test-token"


def test_issue_6299_liveness_load_config_rejects_empty_trackers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = tmp_path / "cfg.yml"
    config.write_text("trackers: []\n", encoding="utf-8")
    monkeypatch.setattr(liveness, "CONFIG_PATH", config)
    with pytest.raises(ValueError, match="non-empty trackers"):
        liveness._load_config()


def test_issue_6299_liveness_no_executable_run_reason_all_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        liveness,
        "_recent_workflow_runs",
        lambda *_a, **_k: [{"conclusion": "skipped"}, {"conclusion": "skipped"}],
    )
    reason = liveness._no_executable_run_reason("org/repo", "wf.yml", "token")
    assert "only skipped runs" in reason


def test_issue_6299_liveness_main_returns_mismatch_when_doc_exceeds_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(liveness, "_documented_liveness_workflows", lambda: {("org", "a.yml")})
    monkeypatch.setattr(liveness, "tracker_doc_workflows", lambda: set())
    monkeypatch.setattr(liveness, "_github_token", lambda: "tok")
    assert liveness.main([]) == 2


def test_issue_6299_validate_iso_date_rejects_non_string() -> None:
    report = vrc.Report(repo="owner/repo")
    assert vrc._validate_iso_calendar_date_field(report, 2025, "as_of", "/as_of") is False
    assert not report.conformant


def test_issue_6299_validate_iso_date_rejects_non_canonical_string() -> None:
    report = vrc.Report(repo="owner/repo")
    assert vrc._validate_iso_calendar_date_field(report, "2026-2-03", "as_of", "/as_of") is False
    assert report.violations
    assert "YYYY-MM-DD" in report.violations[0].message


def test_issue_6299_validate_day_after_calendar_year_handles_feb_29() -> None:
    assert vrc._day_after_one_calendar_year(date(2024, 2, 29)) == date(2025, 3, 1)


def test_issue_6299_validate_fact_set_evidence_rejects_non_dict_for_window_value() -> None:
    report = vrc.Report(repo="owner/repo")
    vrc._validate_fact_set_evidence_locator(
        report,
        "not-a-dict",
        "/facts/0/evidence/",
        is_period_value=False,
        is_window_value=True,
    )
    assert not report.conformant
    assert report.violations[0].path.endswith("locator/fact_refs")


def test_issue_6299_registry_module_exposes_shared_default_profile() -> None:
    assert registry_gate.DEFAULT_SELECTION_PROFILE
    assert registry_gate.DEFAULT_REGISTRY_PATH.name == "model_registry.json"
