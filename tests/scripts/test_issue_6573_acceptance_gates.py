"""Issue #6573 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match ``acceptance_gate.COMMAND_PREFIX``.
The PR acceptance section must name runnable ``pytest`` commands so rounds do not
record ``0/0`` gates. Keepalive substitutes this module when linked issue prose has
no runnable gates (``acceptance_gate.resolve_acceptance_markdown``). Copy
``ISSUE_6573_PR_ACCEPTANCE_CRITERIA`` into GitHub issue/PR bodies when refreshing
acceptance manually.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from scripts.issue_6573_acceptance import (
    CLEARING_GATE,
    CONTEXT_GATE,
    DELIBERATE_BREAK_GATE,
    ISSUE_6573_ACCEPTANCE_CRITERIA,
    ISSUE_6573_PR_ACCEPTANCE_CRITERIA,
    ORCHESTRATOR_SYNC_GATE,
    PENDING_SCRIPT_GATE,
    SEPARATION_GATE,
    issue_body_with_keepalive_gates,
)
from scripts.runner_lib.acceptance_gate import (
    Command,
    extract_commands,
    resolve_acceptance_markdown,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

ISSUE_6573_LEGACY_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Named test: `test_a_head_without_a_gate_run_shows_a_pending_gate` in `tests/workflows/test_gate_pending_status.py`. It runs the script of the workflow against a fake GitHub client and asserts: no status on the head gives one `pending` with the context `Gate / gate`; an existing `success` or `failure` is left alone.
- [ ] Deliberate-break, then revert: remove the check for an existing status; the named test fails; revert.
- [ ] `test_gate_and_pending_status_use_one_context` in the same file: the context in the new workflow equals the one in the Gate template.
- [ ] After the sync, a new pull request in Orchestrator shows `Gate / gate` as pending before its Gate has started.
"""


def test_issue_6573_tasks_only_body_yields_pytest_gates() -> None:
    patched = issue_body_with_keepalive_gates("## Tasks\n- [ ] Ship placeholder.\n")
    assert extract_commands(patched) == [
        Command(0, PENDING_SCRIPT_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(2, CONTEXT_GATE),
        Command(3, ORCHESTRATOR_SYNC_GATE),
        Command(4, SEPARATION_GATE),
        Command(5, CLEARING_GATE),
    ]


def test_issue_6573_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6573_ACCEPTANCE_CRITERIA) == [
        Command(0, PENDING_SCRIPT_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(2, CONTEXT_GATE),
        Command(3, ORCHESTRATOR_SYNC_GATE),
        Command(4, SEPARATION_GATE),
        Command(5, CLEARING_GATE),
    ]


def test_issue_6573_pr_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6573_PR_ACCEPTANCE_CRITERIA) == [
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
