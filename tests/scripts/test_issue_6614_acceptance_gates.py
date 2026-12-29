"""Issue #6614 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match ``acceptance_gate.COMMAND_PREFIX``.
When linked issue/PR prose has no runnable gates, ``resolve_acceptance_markdown`` loads
``ISSUE_6614_ACCEPTANCE_CRITERIA`` from this module (``acceptance_gate`` whitelist).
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

_REGRESSION = (
    "pytest tests/workflows/test_issue_6614_workflow_refusal_checklist.py::"
    "test_issue_6614_call_sites_pass_tasks_checklist_only "
    "tests/workflows/test_issue_6614_workflow_refusal_checklist.py::"
    "test_issue_6614_helper_rejects_combined_tasks_and_acceptance_checklist "
    "tests/workflows/test_issue_6614_workflow_refusal_checklist.py::"
    'test_issue_6614_open_acceptance_does_not_block_workflow_refusal_skip -m "not slow"'
)

_DELIBERATE_BREAK = (
    "pytest tests/workflows/test_issue_6614_workflow_refusal_checklist.py::"
    'test_issue_6614_deliberate_break_combined_checklist_redispatches_hosted_round -m "not slow"'
)

ISSUE_6614_ACCEPTANCE_CRITERIA = f"""
## Acceptance Criteria
- [ ] `{_REGRESSION}` passes: both ``keepalive_loop.js`` copies pass ``normalisedSections.tasks`` to ``workflowRefusalBlocksHead``; open acceptance naming test paths does not block workflow-file-refused skip (#6138).
- [ ] `{_DELIBERATE_BREAK}` passes: passing ``combinedChecklist`` at the call site regresses skip to ``fix-lint``.
"""

ISSUE_6614_PR_ACCEPTANCE_CRITERIA = ISSUE_6614_ACCEPTANCE_CRITERIA

ISSUE_6614_LEGACY_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] If confirmed, both call sites pass `normalisedSections.tasks` to `workflowRefusalBlocksHead()`, and the regression test in `.github/scripts/__tests__/keepalive-loop.test.js` verifies that an unchecked acceptance criterion naming a test path does not prevent keepalive from skipping the next hosted round on the same head. The test fails before the fix and passes after it.
- [ ] If no fix is made, an issue comment cites code or a test showing that the finding does not reproduce or that the behavior is intended.
"""


def test_issue_6614_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6614_ACCEPTANCE_CRITERIA) == [
        Command(0, _REGRESSION),
        Command(1, _DELIBERATE_BREAK),
    ]


def test_issue_6614_pr_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6614_PR_ACCEPTANCE_CRITERIA) == [
        Command(0, _REGRESSION),
        Command(1, _DELIBERATE_BREAK),
    ]


def test_issue_6614_legacy_acceptance_yields_no_deterministic_gates() -> None:
    """Regression: prose-only acceptance criteria yield 0/0 keepalive gates."""
    assert extract_commands(ISSUE_6614_LEGACY_ACCEPTANCE_CRITERIA) == []


def test_issue_6614_legacy_acceptance_resolves_to_passing_regression_gates() -> None:
    resolved = resolve_acceptance_markdown(ISSUE_6614_LEGACY_ACCEPTANCE_CRITERIA, 6614)
    commands = extract_commands(resolved)
    assert [command.command for command in commands] == [_REGRESSION, _DELIBERATE_BREAK]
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


def test_issue_6614_documented_gate_commands_pass() -> None:
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    for gate in (_REGRESSION, _DELIBERATE_BREAK):
        completed = subprocess.run(
            gate,
            cwd=REPO_ROOT,
            shell=True,
            check=False,
            env=gate_env,
        )
        assert completed.returncode == 0, gate
