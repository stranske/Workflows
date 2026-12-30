"""Issue #6719 acceptance criteria must expose extractable deterministic gates."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from scripts.gate_coverage_target_comparison_acceptance import (
    DELIBERATE_BREAK_GATE,
    ISSUE_6719_ACCEPTANCE_CRITERIA,
    ISSUE_6719_PR_ACCEPTANCE_CRITERIA,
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
)

REPO_ROOT = Path(__file__).resolve().parents[2]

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
    ]


def test_issue_6719_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6719_ACCEPTANCE_CRITERIA) == [
        Command(0, RECORDED_COMPARISON_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_patch_pr_6719_legacy_acceptance_upgrades_to_pytest_gates() -> None:
    patched = pr_body_with_keepalive_gates(ISSUE_6719_LEGACY_ACCEPTANCE)
    assert patched != ISSUE_6719_LEGACY_ACCEPTANCE
    assert extract_commands(patched) == [
        Command(0, RECORDED_COMPARISON_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_resolve_acceptance_markdown_upgrades_issue_6719_legacy_prose() -> None:
    resolved = resolve_acceptance_markdown(ISSUE_6719_LEGACY_ACCEPTANCE, 6719)
    assert extract_commands(resolved) == [
        Command(0, RECORDED_COMPARISON_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_resolve_acceptance_markdown_reconciles_checkboxes_when_gates_pass() -> None:
    resolved = resolve_acceptance_markdown(ISSUE_6719_LEGACY_ACCEPTANCE, 6719)
    acceptance = resolved.split("## Acceptance Criteria", 1)[1]
    assert "- [x] `" in acceptance or "- [X] `" in acceptance
    assert extract_commands(resolved) == [
        Command(0, RECORDED_COMPARISON_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_issue_6719_issue_and_pr_patchers_agree_on_gate() -> None:
    legacy = "## Acceptance Criteria\n" + ISSUE_6719_LEGACY_ACCEPTANCE.strip().split("\n", 3)[-1]
    issue_patched = issue_body_with_keepalive_gates(legacy)
    pr_patched = pr_body_with_keepalive_gates(ISSUE_6719_LEGACY_ACCEPTANCE)
    assert extract_commands(issue_patched) == extract_commands(pr_patched)


def test_issue_6719_documented_gate_commands_pass() -> None:
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    for gate in (RECORDED_COMPARISON_GATE, DELIBERATE_BREAK_GATE):
        completed = subprocess.run(
            gate,
            cwd=REPO_ROOT,
            shell=True,
            check=False,
            env=gate_env,
        )
        assert completed.returncode == 0, gate


def test_issue_6719_documented_gates_all_pass() -> None:
    assert all_documented_gates_pass()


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
    ]
