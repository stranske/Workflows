"""Regression tests for Gate coverage target summary helpers."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import yaml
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


@pytest.mark.parametrize("counter", [True, -1, "3", None])
def test_summarize_rejects_values_that_are_no_count(counter: object) -> None:
    payload = _coverage_payload({})
    summary = payload["files"]["tools/coverage_guard.py"]["summary"]
    for key in ("missing_lines", "missing_branches"):
        broken = {**summary, key: counter}
        payload["files"]["tools/coverage_guard.py"]["summary"] = broken
        with pytest.raises(ValueError, match="invalid missing counters"):
            gate_targets.summarize_coverage(payload)


def test_gate_argv_ends_with_the_flags_of_the_hosted_run() -> None:
    root = Path(__file__).resolve().parents[2]
    gate = yaml.safe_load((root / ".github/workflows/pr-00-gate.yml").read_text(encoding="utf-8"))
    workers = gate["jobs"]["python-ci"]["with"]["pytest-workers"]
    assert gate_targets.gate_pytest_argv("python")[-3:] == ["-n", workers, "--dist=loadgroup"]


def _fake_run(monkeypatch: pytest.MonkeyPatch, version: str, returncode: int, report: str | None):
    """Stand in for the interpreter and the suite; record what was started."""
    started: list[list[str]] = []

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        started.append(command)
        if "-c" in command:
            return subprocess.CompletedProcess(command, 0, stdout=f"{version}\n")
        if report is not None:
            (Path(str(kwargs["cwd"])) / "coverage.json").write_text(report, encoding="utf-8")
        return subprocess.CompletedProcess(command, returncode)

    monkeypatch.setattr(gate_targets.subprocess, "run", run)
    return started


def test_measurement_refuses_another_python_before_the_suite_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = _fake_run(monkeypatch, "3.13", 0, "{}")
    with pytest.raises(ValueError, match="is Python 3.13; the comparison needs 3.14"):
        gate_targets.run_gate_coverage(tmp_path, python="py", markers="not slow")
    assert len(started) == 1


def test_measurement_returns_the_report_or_says_why_there_is_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_run(monkeypatch, "3.14", 0, None)
    with pytest.raises(FileNotFoundError, match="did not produce"):
        gate_targets.run_gate_coverage(tmp_path, python="py", markers="not slow")
    _fake_run(monkeypatch, "3.14", 1, "{}")
    with pytest.raises(subprocess.CalledProcessError):
        gate_targets.run_gate_coverage(tmp_path, python="py", markers="not slow")
    _fake_run(monkeypatch, "3.14", 0, "{}")
    report = gate_targets.run_gate_coverage(tmp_path, python="py", markers="not slow")
    assert report == tmp_path / "coverage.json"


def _git(repository: Path, *arguments: str) -> str:
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
    return subprocess.run(
        ["git", "-C", str(repository), *identity, *arguments],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.mark.parametrize("suite_fails", [False, True])
def test_measurement_removes_its_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, suite_fails: bool
) -> None:
    repository = tmp_path / "repository"
    repository.mkdir()
    _git(repository, "init", "-q")
    _git(repository, "commit", "-q", "--allow-empty", "-m", "start")
    used: list[Path] = []

    def suite(worktree: Path, **_: object) -> Path:
        used.append(worktree)
        assert worktree.is_dir()
        if suite_fails:
            raise subprocess.CalledProcessError(1, "pytest")
        report = worktree / "coverage.json"
        report.write_text(
            json.dumps(_coverage_payload({"tools/coverage_guard.py": (2, 1)})), encoding="utf-8"
        )
        return report

    monkeypatch.setattr(gate_targets, "run_gate_coverage", suite)
    monkeypatch.setattr(gate_targets, "gate_markers_for_repository", lambda _: "not slow")
    if suite_fails:
        with pytest.raises(subprocess.CalledProcessError):
            gate_targets.measure_at_revision(repository, "HEAD")
    else:
        assert gate_targets.measure_at_revision(repository, "HEAD").missing_units == 3
    assert len(used) == 1 and not used[0].exists()
    assert len(_git(repository, "worktree", "list").splitlines()) == 1


def test_measure_command_passes_its_arguments_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[Path, str, dict[str, object]]] = []

    def measure(repository: Path, revision: str, **options: object) -> gate_targets.TargetSummary:
        calls.append((repository, revision, options))
        return gate_targets.summarize_coverage(_coverage_payload({}))

    monkeypatch.setattr(gate_targets, "measure_at_revision", measure)
    place = ["--repository", str(tmp_path), "--python", "py"]
    report = tmp_path / "report.json"
    single = ["measure", "--revision", "one", "--write-coverage", str(report)]
    assert gate_targets.main([*single, *place]) == 0
    where = tmp_path.resolve()
    assert calls == [
        (where, "one", {"python": "py", "write_coverage": report}),
    ]


def test_compare_revisions_uses_final_gate_selection_for_both_worktrees(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repository = tmp_path
    _git(repository, "init", "-q")
    gate = repository / ".github/workflows/pr-00-gate.yml"
    gate.parent.mkdir(parents=True)
    gate.write_text('jobs: {python-ci: {with: {marker: "not slow"}}}', encoding="utf-8")
    config = repository / "pyproject.toml"
    config.write_text('[tool.pytest.ini_options]\nmarkers = ["slow"]\n', encoding="utf-8")
    _git(repository, "add", ".")
    _git(repository, "commit", "-qm", "baseline marker")
    baseline = _git(repository, "rev-parse", "HEAD")
    final_marker = "not slow and not requires_network"
    gate.write_text(
        f'jobs: {{python-ci: {{with: {{marker: "{final_marker}"}}}}}}', encoding="utf-8"
    )
    config.write_text(
        '[tool.pytest.ini_options]\nmarkers = ["slow", "requires_network"]\n', encoding="utf-8"
    )
    _git(repository, "commit", "-qam", "final marker")
    final = _git(repository, "rev-parse", "HEAD")
    _git(repository, "update-ref", "refs/remotes/origin/main", final)
    calls = []

    def suite(
        worktree: Path, *, markers: str, registered_markers: tuple[str, ...], **_: object
    ) -> Path:
        revision = _git(worktree, "rev-parse", "HEAD")
        calls.append((revision, markers, registered_markers))
        report = worktree / "coverage.json"
        counts = (60, 34) if revision == baseline else (0, 1)
        payload = _coverage_payload({"tools/post_ci_summary.py": counts})
        report.write_text(json.dumps(payload), encoding="utf-8")
        return report

    monkeypatch.setattr(gate_targets, "run_gate_coverage", suite)
    saved_report = tmp_path / "gate-coverage-report.json"
    revisions = ["--repository", str(repository), "--baseline", baseline, "--final", "origin/main"]
    assert (
        gate_targets.main(["compare-revisions", "--write-report", str(saved_report), *revisions])
        == 0
    )
    shared_markers = ("slow", "requires_network")
    assert calls == [
        (baseline, final_marker, shared_markers),
        (final, final_marker, shared_markers),
    ]
    measurement = json.loads(capsys.readouterr().out)
    assert measurement["baseline_revision"] == baseline
    assert measurement["final_revision"] == final
    assert measurement["baseline_missing_units"] == 94
    assert measurement["final_missing_units"] == 1
    assert measurement["reduction_units"] == 93
    assert measurement["overturns_advisory_finding"] is True

    monkeypatch.setattr(gate_targets, "run_gate_coverage", None)
    verify = ["compare-reports", str(saved_report), *revisions]
    assert gate_targets.main(verify) == 0
    assert json.loads(capsys.readouterr().out) == measurement

    evidence = json.loads(saved_report.read_text(encoding="utf-8"))
    evidence["final"]["coverage"]["files"]["tools/post_ci_summary.py"] = _file_record(0, 2)
    saved_report.write_text(json.dumps(evidence), encoding="utf-8")
    assert gate_targets.main(verify) == 0
    updated = json.loads(capsys.readouterr().out)
    assert updated["reduction_units"] == 92
    assert updated["overturns_advisory_finding"] is False

    _git(repository, "commit", "-qm", "advance main", "--allow-empty")
    _git(repository, "update-ref", "refs/remotes/origin/main", "HEAD")
    with pytest.raises(ValueError, match="final report must match revision"):
        gate_targets.main(verify)
    _git(repository, "update-ref", "refs/remotes/origin/main", final)
    evidence["suite"]["python"] = "3.13"
    saved_report.write_text(json.dumps(evidence), encoding="utf-8")
    with pytest.raises(ValueError, match="report suite does not match"):
        gate_targets.main(verify)
    saved_report.unlink()
    with pytest.raises(FileNotFoundError):
        gate_targets.main(verify)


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
    """PR #6327 head ea901f84 vs merge parent cb2fb37f8 — matches Gate runs 52106413853/52113061255."""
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


@pytest.mark.slow
def test_live_revision_gate_reports() -> None:
    """Verify reports from the explicit Python 3.14 comparison run."""
    root = Path(__file__).resolve().parents[2]
    report = root / "gate-coverage-report.json"
    assert report.is_file(), (
        "Generate gate-coverage-report.json with "
        "python3.14 -m scripts.gate_coverage_target_summary compare-revisions "
        "--final origin/main --write-report gate-coverage-report.json"
    )
    assert (
        gate_targets.main(
            ["compare-reports", str(report), "--repository", str(root), "--final", "origin/main"]
        )
        == 0
    )
