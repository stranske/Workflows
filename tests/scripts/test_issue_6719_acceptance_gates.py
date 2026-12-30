"""Issue #6719 acceptance criteria must expose extractable deterministic gates."""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

from scripts import gate_coverage_target_summary as gate_targets
from scripts.gate_coverage_target_comparison_acceptance import (
    DELIBERATE_BREAK_GATE,
    ISSUE_6719_ACCEPTANCE_CRITERIA,
    ISSUE_6719_PR_ACCEPTANCE_CRITERIA,
    ISSUE_COMMENT_NA_GATE,
    RECORDED_COMPARISON_GATE,
    all_documented_gates_pass,
    issue_body_with_keepalive_gates,
    pr_body_with_keepalive_gates,
    pr_body_with_reconciled_passing_gates,
)
from scripts.runner_lib.acceptance_gate import (
    Command,
    extract_commands,
    resolve_acceptance_markdown,
    run,
)
from scripts.runner_lib.keepalive_canonical_acceptance import patch_pr_body_for_extractable_gates

REPO_ROOT = Path(__file__).resolve().parents[2]

# Keep nested gate subprocesses isolated from xdist parent workers (issue #6130 / #6358).
_GATE_SUBPROCESS_ENV_KEYS_TO_DROP = (
    "PYTEST_XDIST_WORKER",
    "PYTEST_XDIST_WORKER_COUNT",
    "PYTEST_XDIST_TESTRUNUID",
)

_NESTED_GATE_PYTEST_ARGS = ("-o", "addopts=", "-p", "no:unraisableexception")


def _gate_subprocess_env() -> dict[str, str]:
    from scripts.gate_coverage_target_comparison_acceptance import (
        _gate_subprocess_env as canonical_env,
    )

    return canonical_env()


def _run_documented_gate(command: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run a documented ``python -m pytest ...`` gate with the active interpreter."""
    prefix = "python -m pytest "
    if not command.startswith(prefix):
        raise ValueError(f"expected python -m pytest gate command, got: {command!r}")
    args = shlex.split(command[len(prefix) :])
    if "no:unraisableexception" not in args:
        args = [*_NESTED_GATE_PYTEST_ARGS, *args]
    return subprocess.run(
        [sys.executable, "-m", "pytest", *args],
        cwd=REPO_ROOT,
        check=False,
        env=env,
    )


ISSUE_6719_LEGACY_ACCEPTANCE = """
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Run the `Python 3.14 Gate` test suite on current `main` and on the actual merge parent. Record the uncovered statement count and uncovered branch count across the seven targets for each run, and report the reduction against the merge-parent baseline. A reduction of at least 93 uncovered units overturns the finding; a reduction below 93 reproduces the shortfall.
- [ ] If the shortfall reproduces, run the added regression test before and after the fix and verify that it fails before the fix and passes afterward.
- [ ] If the shortfall does not reproduce, post an issue comment citing code or a test showing that the finding does not reproduce or that the behavior is intended.
"""


def test_issue_6719_legacy_acceptance_yields_no_deterministic_gates() -> None:
    assert extract_commands(ISSUE_6719_LEGACY_ACCEPTANCE) == []


def test_issue_6719_pr_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6719_PR_ACCEPTANCE_CRITERIA) == [
        Command(0, RECORDED_COMPARISON_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(2, ISSUE_COMMENT_NA_GATE),
    ]


def test_issue_6719_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6719_ACCEPTANCE_CRITERIA) == [
        Command(0, RECORDED_COMPARISON_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(2, ISSUE_COMMENT_NA_GATE),
    ]


def test_patch_pr_6719_legacy_acceptance_upgrades_to_pytest_gates() -> None:
    patched = pr_body_with_keepalive_gates(ISSUE_6719_LEGACY_ACCEPTANCE)
    assert patched != ISSUE_6719_LEGACY_ACCEPTANCE
    assert extract_commands(patched) == [
        Command(0, RECORDED_COMPARISON_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(2, ISSUE_COMMENT_NA_GATE),
    ]


def test_resolve_acceptance_markdown_upgrades_issue_6719_legacy_prose() -> None:
    resolved = resolve_acceptance_markdown(ISSUE_6719_LEGACY_ACCEPTANCE, 6719)
    assert extract_commands(resolved) == [
        Command(0, RECORDED_COMPARISON_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(2, ISSUE_COMMENT_NA_GATE),
    ]


def test_resolve_acceptance_markdown_does_not_execute_gates_to_check_boxes() -> None:
    """Gate planning resolves to pytest commands without running nested suites."""
    resolved = resolve_acceptance_markdown(ISSUE_6719_LEGACY_ACCEPTANCE, 6719)
    acceptance = resolved.split("Acceptance Criteria", 1)[1]
    assert "test_recorded_main_vs_merge_parent_reduction_reproduces_shortfall" in acceptance
    assert "- [ ] `" in acceptance
    assert "- [x] `" not in acceptance
    assert extract_commands(resolved)


def test_pr_persist_reconciles_checkboxes_when_gates_pass() -> None:
    reconciled = patch_pr_body_for_extractable_gates(
        6719,
        ISSUE_6719_LEGACY_ACCEPTANCE,
        reconcile_passing=True,
    )
    acceptance = reconciled.split("### Acceptance Criteria", 1)[1]
    assert "- [x] `" in acceptance or "- [X] `" in acceptance
    assert extract_commands(reconciled) == [
        Command(0, RECORDED_COMPARISON_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(2, ISSUE_COMMENT_NA_GATE),
    ]


def test_issue_6719_issue_and_pr_patchers_agree_on_gate() -> None:
    legacy = "## Acceptance Criteria\n" + ISSUE_6719_LEGACY_ACCEPTANCE.strip().split("\n", 3)[-1]
    issue_patched = issue_body_with_keepalive_gates(legacy)
    pr_patched = pr_body_with_keepalive_gates(ISSUE_6719_LEGACY_ACCEPTANCE)
    assert extract_commands(issue_patched) == extract_commands(pr_patched)


def test_issue_6719_documented_gate_commands_pass() -> None:
    gate_env = _gate_subprocess_env()
    for gate in (RECORDED_COMPARISON_GATE, DELIBERATE_BREAK_GATE, ISSUE_COMMENT_NA_GATE):
        completed = _run_documented_gate(gate, gate_env)
        assert completed.returncode == 0, gate


def test_issue_6719_documented_gates_all_pass() -> None:
    assert all_documented_gates_pass()


def test_issue_6719_documented_gates_pass_via_acceptance_gate_runner(monkeypatch) -> None:
    """Keepalive's acceptance_gate.run must not inherit xdist or PYTEST_ADDOPTS from the parent."""
    monkeypatch.setenv("PYTEST_ADDOPTS", "-x --maxfail=1")
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw0")
    for gate in (RECORDED_COMPARISON_GATE, DELIBERATE_BREAK_GATE, ISSUE_COMMENT_NA_GATE):
        results = run([Command(0, gate)], REPO_ROOT)
        assert len(results) == 1
        assert results[0].exit_code == 0, results[0].output + gate


def test_issue_6719_shortfall_reproduces_issue_comment_criterion_not_applicable() -> None:
    """When reduction stays below 93, the 'post issue comment' branch does not apply."""
    parent = gate_targets.summarize_coverage(
        gate_targets.coverage_payload_from_recorded(gate_targets.RECORDED_MERGE_PARENT_6327_COUNTS)
    )
    main_head = gate_targets.summarize_coverage(
        gate_targets.coverage_payload_from_recorded(gate_targets.RECORDED_ORIGIN_MAIN_COUNTS)
    )
    report = gate_targets.compare_summaries(parent, main_head)
    assert report["overturns_advisory_finding"] is False
    assert report["reduction_units"] < gate_targets.ISSUE_6301_REQUIRED_REDUCTION


def test_issue_6719_pr_body_reconciles_when_gates_pass() -> None:
    reconciled = pr_body_with_reconciled_passing_gates(
        ISSUE_6719_LEGACY_ACCEPTANCE,
        gates_pass=True,
    )
    assert RECORDED_COMPARISON_GATE in reconciled
    assert "deliberate-break:" in reconciled
    acceptance = reconciled.split("### Acceptance Criteria", 1)[1]
    assert "- [ ]" not in acceptance.split("###", 1)[0]
    assert extract_commands(reconciled) == [
        Command(0, RECORDED_COMPARISON_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(2, ISSUE_COMMENT_NA_GATE),
    ]
