"""Issue #6536 acceptance criteria expose extractable deterministic gates.

The timeout / interrupted-attempt regression from the #6506 advisory review is
covered by coordinator and product-user-session tests added on cursor/issue-6536.
Keepalive only runs checkbox backticks that match acceptance_gate.COMMAND_PREFIX.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from scripts.runner_lib.acceptance_gate import Command, extract_commands

REPO_ROOT = Path(__file__).resolve().parents[2]

_ISSUE_6536_GATE_ADDOPTS = '-m "not slow" -o addopts='

REGRESSION_GATE = (
    "python -m pytest "
    "tests/scripts/repo_review/test_repo_review_coordinator.py::"
    "test_run_product_user_sessions_timeout_uses_process_group_termination "
    "tests/scripts/test_product_user_session.py::"
    "test_interrupted_attempt_counts_as_failed_at_next_run "
    "tests/scripts/test_product_user_session.py::"
    "test_stop_rule_counts_interrupted_failures_as_not_measured "
    "tests/scripts/test_product_user_session.py::"
    f"test_coordinator_time_limit_ends_the_agents {_ISSUE_6536_GATE_ADDOPTS}"
)

DELIBERATE_BREAK_GATE = (
    "python -m pytest "
    "tests/scripts/repo_review/test_repo_review_coordinator.py::"
    "test_deliberate_break_coordinator_timeout_without_killpg_fails_regression "
    "tests/scripts/test_product_user_session.py::"
    f"test_deliberate_break_skipping_mark_running_interrupted_fails_regression {_ISSUE_6536_GATE_ADDOPTS}"
)

ISSUE_6536_ACCEPTANCE_CRITERIA = f"""
## Acceptance Criteria
- [ ] `{REGRESSION_GATE}` passes (coordinator process-group timeout and interrupted stop-rule regressions).
- [ ] `{DELIBERATE_BREAK_GATE}` passes (reverting killpg or mark_running_interrupted fails those regressions).
"""


def test_issue_6536_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6536_ACCEPTANCE_CRITERIA) == [
        Command(0, REGRESSION_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_issue_6536_documented_gate_commands_pass() -> None:
    """Keepalive runs the same pytest commands named in ISSUE_6536_ACCEPTANCE_CRITERIA."""
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    for gate in (REGRESSION_GATE, DELIBERATE_BREAK_GATE):
        completed = subprocess.run(
            gate,
            cwd=REPO_ROOT,
            shell=True,
            check=False,
            env=gate_env,
        )
        assert completed.returncode == 0, gate
