"""Issue #6573 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match ``acceptance_gate.COMMAND_PREFIX``.
The PR acceptance section must name runnable ``pytest`` commands (not bare test ids)
so rounds do not record ``0/0`` gates.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

from scripts.issue_6573_acceptance import (
    CONTEXT_GATE,
    DELIBERATE_BREAK_GATE,
    ISSUE_6573_PR_ACCEPTANCE_CRITERIA,
    NAMED_GATE,
    ORCHESTRATOR_SYNC_GATE,
    pr_body_with_keepalive_gates,
)
from scripts.runner_lib.acceptance_gate import (
    Command,
    extract_commands,
    resolve_acceptance_markdown,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

_ISSUE_6573_LEGACY_ACCEPTANCE = """
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Named test: `test_a_head_without_a_gate_run_shows_a_pending_gate` in `tests/workflows/test_gate_pending_status.py`. It runs the script of the workflow against a fake GitHub client and asserts: no status on the head gives one `pending` with the context `Gate / gate`; an existing `success` or `failure` is left alone.
- [ ] Deliberate-break, then revert: remove the check for an existing status; the named test fails; revert.
- [ ] `test_gate_and_pending_status_use_one_context` in the same file: the context in the new workflow equals the one in the Gate template.
- [ ] After the sync, a new pull request in Orchestrator shows `Gate / gate` as pending before its Gate has started.
"""


def _run_documented_gate(command: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    prefix = "pytest "
    if not command.startswith(prefix):
        raise ValueError(f"expected pytest gate command, got: {command!r}")
    args = shlex.split(command[len(prefix) :])
    return subprocess.run(
        [sys.executable, "-m", "pytest", *args],
        cwd=REPO_ROOT,
        check=False,
        env=env,
    )


def test_issue_6573_pr_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6573_PR_ACCEPTANCE_CRITERIA) == [
        Command(0, NAMED_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(2, CONTEXT_GATE),
        Command(3, ORCHESTRATOR_SYNC_GATE),
    ]


def test_issue_6573_legacy_acceptance_yields_no_deterministic_gates() -> None:
    assert extract_commands(_ISSUE_6573_LEGACY_ACCEPTANCE) == []


def test_issue_6573_legacy_pr_acceptance_resolves_to_passing_gates() -> None:
    resolved = resolve_acceptance_markdown(_ISSUE_6573_LEGACY_ACCEPTANCE, 6573)
    commands = extract_commands(resolved)
    assert [command.command for command in commands] == [
        NAMED_GATE,
        DELIBERATE_BREAK_GATE,
        CONTEXT_GATE,
        ORCHESTRATOR_SYNC_GATE,
    ]
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    for command in commands:
        completed = _run_documented_gate(command.command, gate_env)
        assert completed.returncode == 0, command.command


def test_issue_6573_pr_patch_replaces_prose_acceptance_with_gates() -> None:
    patched = pr_body_with_keepalive_gates(_ISSUE_6573_LEGACY_ACCEPTANCE)
    assert extract_commands(patched) == extract_commands(ISSUE_6573_PR_ACCEPTANCE_CRITERIA)
    assert "deliberate-break:" in patched
