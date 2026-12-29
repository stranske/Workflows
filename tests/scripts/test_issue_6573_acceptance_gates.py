"""Issue #6573 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match ``acceptance_gate.COMMAND_PREFIX``.
When linked issue/PR prose has no runnable gates, ``resolve_acceptance_markdown`` loads
``ISSUE_6573_ACCEPTANCE_CRITERIA`` from this module (``acceptance_gate`` whitelist).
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

_NOT_SLOW = '-m "not slow"'
_GATE_PENDING = "tests/workflows/test_gate_pending_status.py"

SEPARATION_GATE = (
    f"python -m pytest {_GATE_PENDING}::"
    "test_gate_pending_placeholder_is_a_separate_workflow_from_gate_followups "
    f"-q {_NOT_SLOW}"
)
PENDING_SCRIPT_GATE = (
    f"python -m pytest {_GATE_PENDING}::test_a_head_without_a_gate_run_shows_a_pending_gate "
    f"-q {_NOT_SLOW}"
)
DELIBERATE_BREAK_GATE = (
    f"python -m pytest {_GATE_PENDING}::"
    "test_deliberate_break_skipping_existing_gate_guard_writes_over_terminal "
    f"-q {_NOT_SLOW}"
)
CONTEXT_GATE = (
    f"python -m pytest {_GATE_PENDING}::test_gate_and_pending_status_use_one_context "
    f"-q {_NOT_SLOW}"
)
CLEARING_GATE = (
    f"python -m pytest {_GATE_PENDING}::test_gate_commit_status_overwrites_pending_placeholder_context "
    f"{_GATE_PENDING}::test_registered_fleet_gate_copies_include_report_commit_status_step "
    f"-q {_NOT_SLOW}"
)
ORCHESTRATOR_SYNC_GATE = (
    f"python -m pytest {_GATE_PENDING}::test_orchestrator_sync_receives_agents_gate_pending_workflow "
    f"-q {_NOT_SLOW}"
)

ISSUE_6573_ACCEPTANCE_CRITERIA = f"""
## Acceptance Criteria
- [ ] `{PENDING_SCRIPT_GATE}` passes: no status on the head yields one pending `Gate / gate`; existing success/failure is unchanged.
- [ ] `{DELIBERATE_BREAK_GATE}` passes: removing the existing-status guard would overwrite terminal Gate statuses again.
- [ ] `{CONTEXT_GATE}` passes: pending workflow and Gate template share one commit-status context.
- [ ] `{ORCHESTRATOR_SYNC_GATE}` passes: maint-68 sync delivers `agents-gate-pending.yml` to `stranske/Orchestrator`, so new PR heads can show pending `Gate / gate` before Gate starts.
- [ ] `{SEPARATION_GATE}` passes: placeholder is its own workflow, not agents-81 gate followups.
- [ ] `{CLEARING_GATE}` passes: Gate workflows publish `Report Gate commit status` on `Gate / gate`.
"""

ISSUE_6573_PR_ACCEPTANCE_CRITERIA = ISSUE_6573_ACCEPTANCE_CRITERIA

ISSUE_6573_LEGACY_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Named test: `test_a_head_without_a_gate_run_shows_a_pending_gate` in `tests/workflows/test_gate_pending_status.py`. It runs the script of the workflow against a fake GitHub client and asserts: no status on the head gives one `pending` with the context `Gate / gate`; an existing `success` or `failure` is left alone.
- [ ] Deliberate-break, then revert: remove the check for an existing status; the named test fails; revert.
- [ ] `test_gate_and_pending_status_use_one_context` in the same file: the context in the new workflow equals the one in the Gate template.
- [ ] After the sync, a new pull request in Orchestrator shows `Gate / gate` as pending before its Gate has started.
"""


def test_issue_6573_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6573_ACCEPTANCE_CRITERIA) == [
        Command(0, PENDING_SCRIPT_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(2, CONTEXT_GATE),
        Command(3, ORCHESTRATOR_SYNC_GATE),
        Command(4, SEPARATION_GATE),
        Command(5, CLEARING_GATE),
    ]


def test_issue_6573_legacy_acceptance_yields_no_deterministic_gates() -> None:
    """Regression: prose-only acceptance criteria yield 0/0 keepalive gates."""
    assert extract_commands(ISSUE_6573_LEGACY_ACCEPTANCE_CRITERIA) == []


def test_issue_6573_legacy_acceptance_resolves_to_passing_regression_gates() -> None:
    resolved = resolve_acceptance_markdown(ISSUE_6573_LEGACY_ACCEPTANCE_CRITERIA, 6573)
    commands = extract_commands(resolved)
    assert [command.command for command in commands] == [
        PENDING_SCRIPT_GATE,
        DELIBERATE_BREAK_GATE,
        CONTEXT_GATE,
        ORCHESTRATOR_SYNC_GATE,
        SEPARATION_GATE,
        CLEARING_GATE,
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


def test_issue_6573_documented_gate_commands_pass() -> None:
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    for gate in (
        PENDING_SCRIPT_GATE,
        DELIBERATE_BREAK_GATE,
        CONTEXT_GATE,
        ORCHESTRATOR_SYNC_GATE,
        SEPARATION_GATE,
        CLEARING_GATE,
    ):
        completed = subprocess.run(
            gate,
            cwd=REPO_ROOT,
            shell=True,
            check=False,
            env=gate_env,
        )
        assert completed.returncode == 0, gate
