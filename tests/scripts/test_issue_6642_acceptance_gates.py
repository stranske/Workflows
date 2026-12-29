"""Issue #6642 acceptance criteria must expose extractable deterministic gates."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from scripts.issue_6642_acceptance import (
    EVALUATE_DISPATCH_GATE,
    ISSUE_6642_ACCEPTANCE_CRITERIA,
    ISSUE_6642_PR_ACCEPTANCE_CRITERIA,
    STREAK_REGRESSION_GATE,
    SUMMARY_GATE_WAIT_GATE,
    issue_body_with_keepalive_gates,
    pr_body_with_keepalive_gates,
)
from scripts.runner_lib.acceptance_gate import Command, extract_commands

REPO_ROOT = Path(__file__).resolve().parents[2]

ISSUE_6642_LEGACY_ACCEPTANCE_CRITERIA = """
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Run the **streak regression test for three Gate waits without an agent run**: complete one agent round that ticks a task, then go through three Gate waits with no agent run. Capture the streak line from the next agent prompt and record whether it shows the expected `0` or reproduces `Rounds without ticking a task: 4`. If it shows another value, record that value.
"""


def test_issue_6642_acceptance_exposes_node_gates() -> None:
    assert extract_commands(ISSUE_6642_ACCEPTANCE_CRITERIA) == [
        Command(0, STREAK_REGRESSION_GATE),
        Command(1, SUMMARY_GATE_WAIT_GATE),
        Command(2, EVALUATE_DISPATCH_GATE),
    ]


def test_issue_6642_pr_acceptance_exposes_node_gates() -> None:
    assert extract_commands(ISSUE_6642_PR_ACCEPTANCE_CRITERIA) == [
        Command(0, STREAK_REGRESSION_GATE),
        Command(1, SUMMARY_GATE_WAIT_GATE),
        Command(2, EVALUATE_DISPATCH_GATE),
    ]


def test_issue_6642_patch_adds_task_tracking_and_gates() -> None:
    legacy = ISSUE_6642_LEGACY_ACCEPTANCE_CRITERIA + "\n### Tasks\n- [x] one\n"
    patched = pr_body_with_keepalive_gates(legacy)
    assert "codex #6460 streak findings" in patched
    assert extract_commands(patched) == extract_commands(ISSUE_6642_PR_ACCEPTANCE_CRITERIA)


def test_issue_6642_legacy_acceptance_yields_no_deterministic_gates() -> None:
    assert extract_commands(ISSUE_6642_LEGACY_ACCEPTANCE_CRITERIA) == []


def test_issue_6642_documented_gate_commands_pass() -> None:
    for gate in (STREAK_REGRESSION_GATE, SUMMARY_GATE_WAIT_GATE, EVALUATE_DISPATCH_GATE):
        completed = subprocess.run(
            gate,
            cwd=REPO_ROOT,
            shell=True,
            check=False,
            env=os.environ.copy(),
        )
        assert completed.returncode == 0, gate


def test_issue_6642_patch_issue_body_yields_gates() -> None:
    patched = issue_body_with_keepalive_gates("## Tasks\n- [x] Review streak\n")
    assert extract_commands(patched) == extract_commands(ISSUE_6642_ACCEPTANCE_CRITERIA)
