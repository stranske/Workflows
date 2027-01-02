"""Issue #6719 acceptance criteria must expose extractable deterministic gates."""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path

from scripts.gate_coverage_target_comparison_acceptance import (
    DELIBERATE_BREAK_GATE,
    ISSUE_6719_ACCEPTANCE_CRITERIA,
    ISSUE_6719_PR_ACCEPTANCE_CRITERIA,
    REVISION_REPORT_GATE,
    issue_body_with_keepalive_gates,
    pr_body_with_keepalive_gates,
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
        Command(0, REVISION_REPORT_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_issue_6719_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6719_ACCEPTANCE_CRITERIA) == [
        Command(0, REVISION_REPORT_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_patch_pr_6719_legacy_acceptance_upgrades_to_pytest_gates() -> None:
    patched = pr_body_with_keepalive_gates(ISSUE_6719_LEGACY_ACCEPTANCE)
    assert patched != ISSUE_6719_LEGACY_ACCEPTANCE
    assert extract_commands(patched) == [
        Command(0, REVISION_REPORT_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_resolve_acceptance_markdown_upgrades_issue_6719_legacy_prose() -> None:
    resolved = resolve_acceptance_markdown(ISSUE_6719_LEGACY_ACCEPTANCE, 6719)
    assert extract_commands(resolved) == [
        Command(0, REVISION_REPORT_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_issue_6719_issue_and_pr_patchers_agree_on_gate() -> None:
    legacy = "## Acceptance Criteria\n" + ISSUE_6719_LEGACY_ACCEPTANCE.strip().split("\n", 3)[-1]
    issue_patched = issue_body_with_keepalive_gates(legacy)
    pr_patched = pr_body_with_keepalive_gates(ISSUE_6719_LEGACY_ACCEPTANCE)
    assert extract_commands(issue_patched) == extract_commands(pr_patched)


def test_resolve_acceptance_markdown_replaces_the_snapshot_gate() -> None:
    body = """
## Acceptance Criteria

- [ ] `python -m pytest tests/scripts/test_gate_coverage_target_summary.py::test_recorded_origin_main_python314_gate_target_counts -m "not slow"` passes.
"""
    resolved = resolve_acceptance_markdown(body, 6719)
    assert "test_recorded_origin_main_python314_gate_target_counts" not in resolved
    assert extract_commands(resolved) == [
        Command(
            0,
            "python -m pytest tests/scripts/test_gate_coverage_target_summary.py::"
            'test_compare_revisions_uses_final_gate_selection_for_both_worktrees -m "not slow"',
        ),
        Command(1, DELIBERATE_BREAK_GATE),
    ]
    assert "requires fresh Python 3.14 Gate coverage for both resolved revisions" in resolved
    measure = (
        "python3.14 -m scripts.gate_coverage_target_summary compare-revisions "
        "--final origin/main --write-report gate-coverage-report.json"
    )
    verify = (
        "python -m pytest tests/scripts/test_gate_coverage_target_summary.py::"
        "test_live_revision_gate_reports -m slow -s"
    )
    assert resolved.index(measure) < resolved.index(verify)


def test_resolve_acceptance_markdown_upgrades_the_live_only_gate() -> None:
    body = """
## Acceptance Criteria

- [ ] Verify with `python -m pytest tests/scripts/test_gate_coverage_target_summary.py::test_live_revision_gate_reports -m slow -s`.
"""
    resolved = resolve_acceptance_markdown(body, 6719)
    assert extract_commands(resolved) == [
        Command(0, REVISION_REPORT_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_issue_6719_documented_deliberate_break_gate_passes() -> None:
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    completed = subprocess.run(
        shlex.split(DELIBERATE_BREAK_GATE),
        cwd=REPO_ROOT,
        check=False,
        env=gate_env,
    )
    assert completed.returncode == 0
