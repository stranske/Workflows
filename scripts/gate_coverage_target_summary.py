"""Summarize stranske/Workflows#6301 coverage targets from a Python 3.14 Gate coverage.json."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

import yaml

# Authoritative seven-target scope from stranske/Workflows#6301.
ISSUE_6301_TARGET_PATHS: tuple[str, ...] = (
    "scripts/consumer_sync/check_consumer_sync_drift.py",
    "tools/coverage_guard.py",
    "tools/evaluate_model_benchmark.py",
    "scripts/check_docs_drift.py",
    "tools/langchain_client.py",
    "tools/post_ci_summary.py",
    "tools/check_model_registry_freshness.py",
)

# First parent of squash merge 43a3db3 (#6327) on main — pre-PR baseline for coverage.
MERGE_PARENT_6327 = "cb2fb37f8f903393372d8c0da979982a3d8e336f"
PR_HEAD_6327 = "ea901f84074f7cdcd459baefea3e2cea662d3a0a"
ISSUE_6301_REQUIRED_REDUCTION = 93

# Mirrors ``python-ci`` in ``.github/workflows/pr-00-gate.yml`` (coverage job only).
GATE_PYTEST_MARKERS = "not quarantine and not slow and not requires_network"
GATE_PYTEST_ARGS = (
    "-n",
    "auto",
    "--dist",
    "load",
    "--ignore=tests/scripts/pr_verifier/test_pr_verifier_delivery_destinations.py",
    "--ignore=tests/scripts/pr_verifier/test_pr_verifier_prompt_coverage.py",
    "--ignore=tests/scripts/pr_verifier/test_pr_verifier_body_overall_integration.py",
    # Appended by reusable-10-ci-python.yml from ``pytest-workers``; the later flags win.
    "-n",
    "4",
    "--dist=loadgroup",
)
GATE_COVERAGE_PYTHON = "3.14"


@dataclass(frozen=True)
class TargetCounts:
    path: str
    missing_lines: int
    missing_branches: int

    @property
    def missing_units(self) -> int:
        return self.missing_lines + self.missing_branches


@dataclass(frozen=True)
class TargetSummary:
    targets: tuple[TargetCounts, ...]

    @property
    def missing_units(self) -> int:
        return sum(row.missing_units for row in self.targets)


def summarize_coverage(data: dict) -> TargetSummary:
    """Return per-target missing statement and branch counts from a coverage payload."""
    files = data.get("files")
    if not isinstance(files, dict):
        raise ValueError("coverage.json missing files object")
    rows: list[TargetCounts] = []
    for path in ISSUE_6301_TARGET_PATHS:
        record = files.get(path)
        if not isinstance(record, dict):
            raise KeyError(f"coverage missing target file {path}")
        summary = record.get("summary")
        if not isinstance(summary, dict):
            raise ValueError(f"coverage file record for {path} missing summary")
        missing_lines = summary.get("missing_lines")
        missing_branches = summary.get("missing_branches")
        if any(type(count) is not int or count < 0 for count in (missing_lines, missing_branches)):
            raise ValueError(f"coverage summary for {path} has invalid missing counters")
        rows.append(
            TargetCounts(
                path=path,
                missing_lines=missing_lines,
                missing_branches=missing_branches,
            )
        )
    return TargetSummary(targets=tuple(rows))


def compare_summaries(baseline: TargetSummary, final: TargetSummary) -> dict[str, object]:
    """Compute reduction in uncovered units (baseline minus final) across the seven targets."""
    if len(baseline.targets) != len(final.targets):
        raise ValueError("baseline and final summaries must have the same targets")
    per_target: list[dict[str, object]] = []
    for before, after in zip(baseline.targets, final.targets, strict=True):
        if before.path != after.path:
            raise ValueError(f"target path mismatch: {before.path} vs {after.path}")
        reduction = before.missing_units - after.missing_units
        per_target.append(
            {
                "path": before.path,
                "baseline_missing_lines": before.missing_lines,
                "baseline_missing_branches": before.missing_branches,
                "final_missing_lines": after.missing_lines,
                "final_missing_branches": after.missing_branches,
                "reduction_units": reduction,
            }
        )
    total_reduction = baseline.missing_units - final.missing_units
    return {
        "baseline_missing_units": baseline.missing_units,
        "final_missing_units": final.missing_units,
        "reduction_units": total_reduction,
        "required_reduction": ISSUE_6301_REQUIRED_REDUCTION,
        "overturns_advisory_finding": total_reduction >= ISSUE_6301_REQUIRED_REDUCTION,
        "targets": per_target,
    }


def gate_markers_for_repository(repository: Path, *, revision: str | None = None) -> str:
    """Read the Gate coverage marker from the worktree or a pinned commit."""
    gate_path = Path(".github/workflows/pr-00-gate.yml")
    if revision is None:
        source = (repository / gate_path).read_text(encoding="utf-8")
    else:
        source = _git_output(repository, "show", f"{revision}:{gate_path.as_posix()}")
    workflow = yaml.safe_load(source)
    jobs = workflow.get("jobs") if isinstance(workflow, dict) else None
    python_ci = jobs.get("python-ci") if isinstance(jobs, dict) else None
    inputs = python_ci.get("with") if isinstance(python_ci, dict) else None
    marker = inputs.get("marker") if isinstance(inputs, dict) else None
    if not isinstance(marker, str) or not marker.strip():
        raise ValueError(f"could not read python-ci marker from {gate_path}")
    return marker.strip()


def _git_output(repository: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repository), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _resolve_commit(repository: Path, revision: str) -> str:
    return _git_output(
        repository, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"
    )


def gate_pytest_argv(
    python: str = sys.executable,
    *,
    markers: str = GATE_PYTEST_MARKERS,
    registered_markers: tuple[str, ...] | None = None,
) -> list[str]:
    """Argv for the hosted Gate ``python-ci`` pytest step (with coverage)."""
    override = (
        [] if registered_markers is None else ["-o", "markers=" + "\n".join(registered_markers)]
    )
    return [
        python,
        "-m",
        "pytest",
        "-m",
        markers,
        "--junitxml=pytest-junit.xml",
        "--cov",
        "--cov-config=pyproject.toml",
        "--cov-report=xml:coverage.xml",
        "--cov-report=term-missing",
        "--cov-report=json:coverage.json",
        *override,
        *GATE_PYTEST_ARGS,
    ]


def require_gate_python(python: str) -> None:
    """Refuse an interpreter other than the one whose Gate coverage is compared."""
    version = subprocess.run(
        [python, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if version != GATE_COVERAGE_PYTHON:
        raise ValueError(
            f"{python} is Python {version}; the comparison needs {GATE_COVERAGE_PYTHON}"
        )


def run_gate_coverage(
    repository: Path,
    *,
    python: str | None = None,
    env: dict[str, str] | None = None,
    markers: str | None = None,
    registered_markers: tuple[str, ...] | None = None,
) -> Path:
    """Run the Gate python-ci pytest invocation and return the coverage.json path."""
    interpreter = python or sys.executable
    require_gate_python(interpreter)
    marker_expr = markers or gate_markers_for_repository(repository)
    command = gate_pytest_argv(
        interpreter, markers=marker_expr, registered_markers=registered_markers
    )
    run_env = os.environ.copy()
    if env:
        run_env.update(env)
    if registered_markers is not None:
        run_env.pop("PYTEST_ADDOPTS", None)
    run_env["PYTHONPATH"] = str(repository)
    completed = subprocess.run(
        command,
        cwd=repository,
        env=run_env,
        check=False,
    )
    coverage_path = repository / "coverage.json"
    if completed.returncode != 0:
        raise subprocess.CalledProcessError(
            completed.returncode,
            shlex.join(command),
            None,
            None,
        )
    if not coverage_path.is_file():
        raise FileNotFoundError(f"Gate run did not produce {coverage_path}")
    return coverage_path


def measure_at_revision(
    repository: Path,
    revision: str,
    *,
    python: str | None = None,
    write_coverage: Path | None = None,
) -> TargetSummary:
    """Run Gate coverage at a revision using that revision's Gate marker."""
    return summarize_coverage(
        _coverage_at_revision(
            repository, revision, python=python or sys.executable, write_coverage=write_coverage
        )
    )


def _coverage_at_revision(
    repository: Path,
    revision: str,
    *,
    python: str,
    markers: str | None = None,
    registered_markers: tuple[str, ...] | None = None,
    write_coverage: Path | None = None,
) -> dict:
    with tempfile.TemporaryDirectory(prefix="gate-coverage-target-") as tmp:
        worktree = Path(tmp) / "tree"
        subprocess.run(
            ["git", "-C", str(repository), "worktree", "add", "--detach", str(worktree), revision],
            check=True,
            capture_output=True,
        )
        try:
            coverage_path = run_gate_coverage(
                worktree, python=python, markers=markers, registered_markers=registered_markers
            )
            if write_coverage is not None:
                write_coverage.parent.mkdir(parents=True, exist_ok=True)
                write_coverage.write_bytes(coverage_path.read_bytes())
            return json.loads(coverage_path.read_text(encoding="utf-8"))
        finally:
            subprocess.run(
                ["git", "-C", str(repository), "worktree", "remove", "--force", str(worktree)],
                check=True,
                capture_output=True,
            )


def _registered_markers(repository: Path, baseline: str, final: str) -> tuple[str, ...]:
    # Keep strict marker validation enabled. Historical revisions may predate a
    # marker in the final Gate expression, such as requires_network.
    by_name: dict[str, str] = {}
    for revision in (baseline, final):
        config = tomllib.loads(_git_output(repository, "show", f"{revision}:pyproject.toml"))
        for marker in config["tool"]["pytest"]["ini_options"]["markers"]:
            by_name[marker.split(":", 1)[0]] = marker
    return tuple(by_name.values())


def _compare_revision_report(
    report: dict, baseline: str, final: str, suite: dict[str, object]
) -> dict[str, object]:
    if report.get("suite") != suite:
        raise ValueError("report suite does not match the selected Python 3.14 Gate invocation")
    summaries = []
    for name, expected in (("baseline", baseline), ("final", final)):
        measurement = report.get(name)
        if not isinstance(measurement, dict) or measurement.get("revision") != expected:
            raise ValueError(f"{name} report must match revision {expected}")
        coverage = measurement.get("coverage")
        if not isinstance(coverage, dict):
            raise ValueError(f"{name} report is missing coverage data")
        summaries.append(summarize_coverage(coverage))
    return {
        "baseline_revision": baseline,
        "final_revision": final,
        "suite": report["suite"],
        **compare_summaries(*summaries),
    }


def _print_summary(label: str, summary: TargetSummary) -> None:
    print(f"=== {label} ===")
    for row in summary.targets:
        print(
            f"{row.path}: missing_lines={row.missing_lines} "
            f"missing_branches={row.missing_branches} units={row.missing_units}"
        )
    print(f"TOTAL_MISSING_UNITS {summary.missing_units}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    summarize_p = sub.add_parser("summarize", help="print target counts from coverage.json")
    summarize_p.add_argument("coverage_json", type=Path)

    compare_p = sub.add_parser("compare", help="compare two coverage.json inventories")
    compare_p.add_argument("baseline_coverage", type=Path)
    compare_p.add_argument("final_coverage", type=Path)

    measure_p = sub.add_parser(
        "measure",
        help="run Gate python-ci coverage at a git revision (slow; whole suite)",
    )
    measure_p.add_argument("--revision", required=True)
    measure_p.add_argument("--repository", type=Path, default=Path.cwd())
    measure_p.add_argument("--python", default=sys.executable)
    measure_p.add_argument("--write-coverage", type=Path, help="copy coverage.json here")

    compare_rev = sub.add_parser(
        "compare-revisions",
        help="measure merge parent vs final revision with the Gate suite",
    )
    compare_rev.add_argument("--python", default=sys.executable)
    compare_rev.add_argument("--write-report", type=Path, help="save revision-bound Gate reports")
    compare_reports = sub.add_parser(
        "compare-reports", help="verify and compare saved Gate reports"
    )
    compare_reports.add_argument("report", type=Path)
    for comparison in (compare_rev, compare_reports):
        comparison.add_argument("--baseline", default=MERGE_PARENT_6327)
        comparison.add_argument("--final", default="HEAD")
        comparison.add_argument("--repository", type=Path, default=Path.cwd())

    args = parser.parse_args(argv)

    if args.command == "summarize":
        data = json.loads(args.coverage_json.read_text(encoding="utf-8"))
        summary = summarize_coverage(data)
        _print_summary(args.coverage_json.name, summary)
        return 0

    if args.command == "compare":
        baseline = summarize_coverage(
            json.loads(args.baseline_coverage.read_text(encoding="utf-8"))
        )
        final = summarize_coverage(json.loads(args.final_coverage.read_text(encoding="utf-8")))
        report = compare_summaries(baseline, final)
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0

    if args.command == "measure":
        summary = measure_at_revision(
            args.repository.resolve(),
            args.revision,
            python=args.python,
            write_coverage=args.write_coverage,
        )
        _print_summary(args.revision, summary)
        return 0

    if args.command in ("compare-revisions", "compare-reports"):
        repo = args.repository.resolve()
        baseline = _resolve_commit(repo, args.baseline)
        final = _resolve_commit(repo, args.final)
        markers = gate_markers_for_repository(repo, revision=final)
        registered_markers = _registered_markers(repo, baseline, final)
        suite = {
            "python": GATE_COVERAGE_PYTHON,
            "pytest_args": gate_pytest_argv(markers=markers, registered_markers=registered_markers)[
                1:
            ],
        }
        if args.command == "compare-revisions":
            evidence: dict[str, object] = {"suite": suite}
            for name, revision in (("baseline", baseline), ("final", final)):
                coverage = _coverage_at_revision(
                    repo,
                    revision,
                    python=args.python,
                    markers=markers,
                    registered_markers=registered_markers,
                )
                evidence[name] = {"revision": revision, "coverage": coverage}
        else:
            evidence = json.loads(args.report.read_text(encoding="utf-8"))
            if not isinstance(evidence, dict):
                raise ValueError("Gate report must be a JSON object")
        verdict = _compare_revision_report(evidence, baseline, final, suite)
        if args.command == "compare-revisions" and args.write_report is not None:
            args.write_report.write_text(json.dumps(evidence), encoding="utf-8")
        print(json.dumps(verdict, indent=2, sort_keys=True))
        return 0

    raise AssertionError(f"unhandled command {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
