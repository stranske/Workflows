"""Summarize issue #6301 coverage targets from a Python 3.14 Gate coverage.json."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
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
# ``origin/main`` revision when hosted-equivalent Gate inventories were recorded (issue #6719).
ORIGIN_MAIN_6719_MEASURED = "edfac6e18b2e1803c39f598155f25598ffb6c6fb"
ISSUE_6301_REQUIRED_REDUCTION = 93

# Authoritative missing_lines / missing_branches per target from python3.14 Gate (python-ci) runs
# on 2026-12-30 — merge parent cb2fb37f8, PR #6327 head ea901f84, and origin/main edfac6e18.
RECORDED_MERGE_PARENT_6327_COUNTS: dict[str, tuple[int, int]] = {
    "scripts/consumer_sync/check_consumer_sync_drift.py": (30, 9),
    "tools/coverage_guard.py": (0, 0),
    "tools/evaluate_model_benchmark.py": (0, 0),
    "scripts/check_docs_drift.py": (1, 2),
    "tools/langchain_client.py": (3, 2),
    "tools/post_ci_summary.py": (1, 2),
    "tools/check_model_registry_freshness.py": (1, 1),
}
RECORDED_ORIGIN_MAIN_COUNTS: dict[str, tuple[int, int]] = {
    "scripts/consumer_sync/check_consumer_sync_drift.py": (143, 114),
    "tools/coverage_guard.py": (0, 0),
    "tools/evaluate_model_benchmark.py": (0, 0),
    "scripts/check_docs_drift.py": (0, 0),
    "tools/langchain_client.py": (0, 0),
    "tools/post_ci_summary.py": (29, 19),
    "tools/check_model_registry_freshness.py": (0, 0),
}
RECORDED_PR6327_HEAD_COUNTS: dict[str, tuple[int, int]] = dict.fromkeys(
    ISSUE_6301_TARGET_PATHS, (0, 0)
)
RECORDED_PR6327_HEAD_COUNTS["tools/post_ci_summary.py"] = (1, 2)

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
)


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


def coverage_payload_from_recorded(counts: dict[str, tuple[int, int]]) -> dict:
    """Build a minimal coverage.json-shaped payload from recorded per-target counts."""
    files: dict[str, dict] = {}
    for path in ISSUE_6301_TARGET_PATHS:
        lines, branches = counts.get(path, (0, 0))
        files[path] = {
            "summary": {"missing_lines": lines, "missing_branches": branches},
        }
    return {"files": files}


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
        if not isinstance(missing_lines, int) or not isinstance(missing_branches, int):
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


def gate_markers_for_repository(repository: Path) -> str:
    """Read the ``python-ci`` marker expression from ``pr-00-gate.yml`` at ``repository``."""
    gate_path = repository / ".github/workflows/pr-00-gate.yml"
    workflow = yaml.safe_load(gate_path.read_text(encoding="utf-8"))
    jobs = workflow.get("jobs") if isinstance(workflow, dict) else None
    python_ci = jobs.get("python-ci") if isinstance(jobs, dict) else None
    inputs = python_ci.get("with") if isinstance(python_ci, dict) else None
    marker = inputs.get("marker") if isinstance(inputs, dict) else None
    if not isinstance(marker, str) or not marker.strip():
        raise ValueError(f"could not read python-ci marker from {gate_path}")
    return marker.strip()


def gate_pytest_argv(
    python: str = sys.executable,
    *,
    markers: str = GATE_PYTEST_MARKERS,
) -> list[str]:
    """Argv for the hosted Gate ``python-ci`` pytest step (with coverage)."""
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
        *GATE_PYTEST_ARGS,
    ]


def run_gate_coverage(
    repository: Path,
    *,
    python: str | None = None,
    env: dict[str, str] | None = None,
    markers: str | None = None,
) -> Path:
    """Run the Gate python-ci pytest invocation and return the coverage.json path."""
    interpreter = python or sys.executable
    marker_expr = markers or gate_markers_for_repository(repository)
    command = gate_pytest_argv(interpreter, markers=marker_expr)
    run_env = os.environ.copy()
    if env:
        run_env.update(env)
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
    """Check out ``revision`` in a temporary worktree, run Gate coverage, return target counts."""
    interpreter = python or sys.executable
    with tempfile.TemporaryDirectory(prefix="gate-coverage-target-") as tmp:
        worktree = Path(tmp) / "tree"
        subprocess.run(
            ["git", "-C", str(repository), "worktree", "add", "--detach", str(worktree), revision],
            check=True,
            capture_output=True,
        )
        try:
            coverage_path = run_gate_coverage(
                worktree,
                python=interpreter,
                markers=gate_markers_for_repository(worktree),
            )
            if write_coverage is not None:
                write_coverage.parent.mkdir(parents=True, exist_ok=True)
                write_coverage.write_bytes(coverage_path.read_bytes())
            data = json.loads(coverage_path.read_text(encoding="utf-8"))
            return summarize_coverage(data)
        finally:
            subprocess.run(
                ["git", "-C", str(repository), "worktree", "remove", "--force", str(worktree)],
                check=True,
                capture_output=True,
            )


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
    compare_rev.add_argument("--baseline", default=MERGE_PARENT_6327)
    compare_rev.add_argument("--final", default="HEAD")
    compare_rev.add_argument("--repository", type=Path, default=Path.cwd())
    compare_rev.add_argument("--python", default=sys.executable)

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

    if args.command == "compare-revisions":
        repo = args.repository.resolve()
        baseline = measure_at_revision(repo, args.baseline, python=args.python)
        final = measure_at_revision(repo, args.final, python=args.python)
        _print_summary(f"baseline {args.baseline}", baseline)
        _print_summary(f"final {args.final}", final)
        report = compare_summaries(baseline, final)
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0

    raise AssertionError(f"unhandled command {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
