"""Issue #6358 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match ``acceptance_gate.COMMAND_PREFIX``.
The PR acceptance section must name runnable ``pytest`` commands (not bare node ids)
so rounds do not record ``0/0`` gates. Keepalive substitutes this module when linked
issue prose has no runnable gates (``acceptance_gate.resolve_acceptance_markdown``).
Copy ``ISSUE_6358_PR_ACCEPTANCE_CRITERIA`` into GitHub issue/PR bodies when refreshing
acceptance manually.

Enforcement: ``scripts/repo_review_round2_runner.py`` — ``_resolution_without_extend_merge``
and ``synthesize_converged`` keep monthly ``scope: extend`` proposals in
``extend_candidates``; upload requires ``--extend-pick``.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from scripts.runner_lib.acceptance_gate import (
    Command,
    extract_commands,
    resolve_acceptance_markdown,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

_ISSUE_6358_GATE_ADDOPTS = '-m "not slow"'

MONTHLY_EXTEND_GATE = (
    "pytest tests/scripts/repo_review/test_repo_review_round2_runner.py::"
    f"test_monthly_extend_candidates_stay_off_auto_queue_for_extend_pick {_ISSUE_6358_GATE_ADDOPTS}"
)
DELIBERATE_BREAK_GATE = (
    "pytest tests/scripts/repo_review/test_repo_review_round2_runner.py::"
    f"test_monthly_extend_deliberate_break_without_merge_strip_fails {_ISSUE_6358_GATE_ADDOPTS}"
)

ISSUE_6358_ACCEPTANCE_CRITERIA = f"""
## Acceptance Criteria

- [ ] `{MONTHLY_EXTEND_GATE}` passes: monthly extensions stay in ``extend_candidates`` (``--extend-pick`` upload path), not ``converged_candidates``.
- [ ] `{DELIBERATE_BREAK_GATE}` deliberate-break proof: disabling ``_resolution_without_extend_merge`` fails the gate test. <!-- deliberate-break: test=tests/scripts/repo_review/test_repo_review_round2_runner.py::test_monthly_extend_candidates_stay_off_auto_queue_for_extend_pick test-file=tests/scripts/repo_review/test_repo_review_round2_runner.py break-file=scripts/repo_review_round2_runner.py -->
"""

ISSUE_6358_PR_ACCEPTANCE_CRITERIA = f"""
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `{MONTHLY_EXTEND_GATE}` passes: monthly extensions stay in ``extend_candidates`` (``--extend-pick`` upload path), not ``converged_candidates``.
- [ ] `{DELIBERATE_BREAK_GATE}` deliberate-break proof: disabling ``_resolution_without_extend_merge`` fails the gate test. <!-- deliberate-break: test=tests/scripts/repo_review/test_repo_review_round2_runner.py::test_monthly_extend_candidates_stay_off_auto_queue_for_extend_pick test-file=tests/scripts/repo_review/test_repo_review_round2_runner.py break-file=scripts/repo_review_round2_runner.py -->
"""

ISSUE_6358_LEGACY_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria

- [ ] Either a merged fix includes a passing regression test for `scripts/repo_review_round2_runner.py` that verifies monthly extensions require `--extend-pick`, or a closing comment cites the code or test showing that monthly extensions already require `--extend-pick`.
"""


def test_issue_6358_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6358_ACCEPTANCE_CRITERIA) == [
        Command(0, MONTHLY_EXTEND_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_issue_6358_pr_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6358_PR_ACCEPTANCE_CRITERIA) == [
        Command(0, MONTHLY_EXTEND_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_issue_6358_legacy_acceptance_yields_no_deterministic_gates() -> None:
    """Regression: merge-or-comment prose is not runnable as keepalive gates."""
    assert extract_commands(ISSUE_6358_LEGACY_ACCEPTANCE_CRITERIA) == []


def test_issue_6358_documented_gate_commands_pass() -> None:
    """Keepalive runs the same pytest commands named in ISSUE_6358_ACCEPTANCE_CRITERIA."""
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    for gate in (MONTHLY_EXTEND_GATE, DELIBERATE_BREAK_GATE):
        completed = subprocess.run(
            gate,
            cwd=REPO_ROOT,
            shell=True,
            check=False,
            env=gate_env,
        )
        assert completed.returncode == 0, gate


def test_issue_6358_legacy_acceptance_resolves_to_passing_regression_gates() -> None:
    """Legacy PR prose ('merged fix includes passing regression test') maps to runnable gates."""
    resolved = resolve_acceptance_markdown(ISSUE_6358_LEGACY_ACCEPTANCE_CRITERIA, 6358)
    commands = extract_commands(resolved)
    assert [command.command for command in commands] == [
        MONTHLY_EXTEND_GATE,
        DELIBERATE_BREAK_GATE,
    ]
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    for command in commands:
        completed = subprocess.run(
            command.command,
            cwd=REPO_ROOT,
            shell=True,
            check=False,
            env=gate_env,
        )
        assert completed.returncode == 0, command.command
