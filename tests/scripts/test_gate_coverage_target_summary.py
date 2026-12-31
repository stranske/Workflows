"""Regression tests for Gate coverage target summary helpers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts import gate_coverage_target_summary as gate_targets


def _file_record(missing_lines: int, missing_branches: int) -> dict:
    return {
        "summary": {
            "missing_lines": missing_lines,
            "missing_branches": missing_branches,
        }
    }


def _coverage_payload(counts: dict[str, tuple[int, int]]) -> dict:
    files = {path: _file_record(lines, branches) for path, (lines, branches) in counts.items()}
    for path in gate_targets.ISSUE_6301_TARGET_PATHS:
        files.setdefault(path, _file_record(0, 0))
    return {"files": files}


def test_issue_6301_target_list_matches_scope() -> None:
    assert len(gate_targets.ISSUE_6301_TARGET_PATHS) == 7
    assert (
        "scripts/consumer_sync/check_consumer_sync_drift.py" in gate_targets.ISSUE_6301_TARGET_PATHS
    )
    assert "tools/coverage_guard.py" in gate_targets.ISSUE_6301_TARGET_PATHS


def test_summarize_coverage_totals_missing_units() -> None:
    payload = _coverage_payload(
        {
            "scripts/check_docs_drift.py": (5, 2),
            "tools/coverage_guard.py": (1, 0),
        }
    )
    summary = gate_targets.summarize_coverage(payload)
    assert summary.missing_units == 8
    by_path = {row.path: row for row in summary.targets}
    assert by_path["scripts/check_docs_drift.py"].missing_units == 7


def test_compare_summaries_detects_shortfall_below_93() -> None:
    baseline = gate_targets.summarize_coverage(
        _coverage_payload(
            {
                "scripts/check_docs_drift.py": (30, 22),
                "tools/langchain_client.py": (0, 0),
            }
        )
    )
    final = gate_targets.summarize_coverage(
        _coverage_payload(
            {
                "scripts/check_docs_drift.py": (3, 0),
                "tools/langchain_client.py": (0, 0),
            }
        )
    )
    report = gate_targets.compare_summaries(baseline, final)
    assert report["reduction_units"] == 49
    assert report["overturns_advisory_finding"] is False


def test_compare_summaries_overturns_at_least_93_units() -> None:
    baseline = gate_targets.summarize_coverage(
        _coverage_payload({"tools/post_ci_summary.py": (50, 43)})
    )
    final = gate_targets.summarize_coverage(_coverage_payload({"tools/post_ci_summary.py": (0, 0)}))
    report = gate_targets.compare_summaries(baseline, final)
    assert report["reduction_units"] == 93
    assert report["overturns_advisory_finding"] is True


def test_gate_pytest_argv_matches_gate_python_ci_job() -> None:
    argv = gate_targets.gate_pytest_argv("python3.14")
    assert argv[0] == "python3.14"
    assert "-m" in argv and gate_targets.GATE_PYTEST_MARKERS in argv
    assert "--cov-report=json:coverage.json" in argv
    assert any(arg.startswith("--ignore=tests/scripts/pr_verifier/") for arg in argv)


def test_gate_markers_for_repository_reads_python_ci_marker() -> None:
    root = Path(__file__).resolve().parents[2]
    markers = gate_targets.gate_markers_for_repository(root)
    assert "not quarantine" in markers
    assert "not slow" in markers


def test_cli_summarize_prints_total(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    coverage_path = tmp_path / "coverage.json"
    coverage_path.write_text(
        json.dumps(_coverage_payload({"tools/evaluate_model_benchmark.py": (2, 1)})),
        encoding="utf-8",
    )
    assert gate_targets.main(["summarize", str(coverage_path)]) == 0
    out = capsys.readouterr().out
    assert "TOTAL_MISSING_UNITS 3" in out
    assert "tools/evaluate_model_benchmark.py" in out


def test_summarize_rejects_missing_target() -> None:
    payload = {"files": {"tools/coverage_guard.py": _file_record(0, 0)}}
    with pytest.raises(KeyError, match="coverage missing target"):
        gate_targets.summarize_coverage(payload)


def test_recorded_python314_gate_parent_baseline_totals() -> None:
    """Hosted-equivalent Gate runs on 2026-12-30 (python3.14, python-ci selection)."""
    parent_counts = {
        "scripts/consumer_sync/check_consumer_sync_drift.py": (30, 9),
        "tools/coverage_guard.py": (0, 0),
        "tools/evaluate_model_benchmark.py": (0, 0),
        "scripts/check_docs_drift.py": (1, 2),
        "tools/langchain_client.py": (3, 2),
        "tools/post_ci_summary.py": (1, 2),
        "tools/check_model_registry_freshness.py": (1, 1),
    }
    parent = gate_targets.summarize_coverage(_coverage_payload(parent_counts))
    assert parent.missing_units == 52


def test_recorded_pr6327_head_matches_advisory_panel_reduction() -> None:
    """PR #6327 head ea901f84 vs merge parent cb2fb37f8 — matches runs 52111104153/52113061255."""
    parent = gate_targets.summarize_coverage(
        _coverage_payload(
            {
                "scripts/consumer_sync/check_consumer_sync_drift.py": (30, 9),
                "scripts/check_docs_drift.py": (1, 2),
                "tools/langchain_client.py": (3, 2),
                "tools/post_ci_summary.py": (1, 2),
                "tools/check_model_registry_freshness.py": (1, 1),
            }
        )
    )
    pr_head = gate_targets.summarize_coverage(
        _coverage_payload({"tools/post_ci_summary.py": (1, 2)})
    )
    report = gate_targets.compare_summaries(parent, pr_head)
    assert report["baseline_missing_units"] == 52
    assert report["final_missing_units"] == 3
    assert report["reduction_units"] == 49
    assert report["overturns_advisory_finding"] is False


def test_recorded_origin_main_python314_gate_target_counts() -> None:
    """Hosted-equivalent Gate on origin/main (edfac6e18) measured 2026-12-30."""
    main_counts = {
        "scripts/consumer_sync/check_consumer_sync_drift.py": (143, 114),
        "tools/coverage_guard.py": (0, 0),
        "tools/evaluate_model_benchmark.py": (0, 0),
        "scripts/check_docs_drift.py": (0, 0),
        "tools/langchain_client.py": (0, 0),
        "tools/post_ci_summary.py": (29, 19),
        "tools/check_model_registry_freshness.py": (0, 0),
    }
    main = gate_targets.summarize_coverage(_coverage_payload(main_counts))
    assert main.missing_units == 305


def test_recorded_main_vs_merge_parent_reduction_reproduces_shortfall() -> None:
    """Merge parent cb2fb37f8 vs origin/main edfac6e18 — same Gate suite, seven targets."""
    parent_counts = {
        "scripts/consumer_sync/check_consumer_sync_drift.py": (30, 9),
        "tools/coverage_guard.py": (0, 0),
        "tools/evaluate_model_benchmark.py": (0, 0),
        "scripts/check_docs_drift.py": (1, 2),
        "tools/langchain_client.py": (3, 2),
        "tools/post_ci_summary.py": (1, 2),
        "tools/check_model_registry_freshness.py": (1, 1),
    }
    main_counts = {
        "scripts/consumer_sync/check_consumer_sync_drift.py": (143, 114),
        "tools/coverage_guard.py": (0, 0),
        "tools/evaluate_model_benchmark.py": (0, 0),
        "scripts/check_docs_drift.py": (0, 0),
        "tools/langchain_client.py": (0, 0),
        "tools/post_ci_summary.py": (29, 19),
        "tools/check_model_registry_freshness.py": (0, 0),
    }
    parent = gate_targets.summarize_coverage(_coverage_payload(parent_counts))
    main_head = gate_targets.summarize_coverage(_coverage_payload(main_counts))
    report = gate_targets.compare_summaries(parent, main_head)
    assert report["baseline_missing_units"] == 52
    assert report["final_missing_units"] == 305
    assert report["reduction_units"] == -253
    assert report["overturns_advisory_finding"] is False
    assert report["reduction_units"] < gate_targets.ISSUE_6301_REQUIRED_REDUCTION
