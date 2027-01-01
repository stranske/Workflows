"""Issue #6573 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match ``acceptance_gate.COMMAND_PREFIX``.
Name runnable ``pytest`` commands in the PR acceptance section so rounds do not
record ``0/0`` gates.
"""

from __future__ import annotations

from scripts.runner_lib.acceptance_gate import Command, extract_commands

ISSUE_6573_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria
- [ ] `python -m pytest tests/workflows/test_gate_pending_status.py::test_a_head_without_a_gate_run_shows_a_pending_gate` passes. The test runs the script of the workflow against a fake GitHub client: no status on the head gives one `pending` with the context `Gate / gate`; an existing `success` or `failure` is left alone.
- [ ] `python -m pytest tests/workflows/test_gate_pending_status.py::test_deliberate_break_without_absent_status_guard_fails_named_gate` passes. It removes the check for an existing status and expects the first test to fail.
- [ ] `python -m pytest tests/workflows/test_gate_pending_status.py::test_gate_and_pending_status_use_one_context` passes: the context in the new workflow equals the one in the Gate template.
- [ ] After the sync, a new pull request in Orchestrator shows `Gate / gate` as pending before its Gate has started. This needs a real pull request and cannot be shown before the merge.
"""

PRIMARY_GATE = (
    "python -m pytest tests/workflows/test_gate_pending_status.py::"
    "test_a_head_without_a_gate_run_shows_a_pending_gate"
)
DELIBERATE_BREAK_GATE = (
    "python -m pytest tests/workflows/test_gate_pending_status.py::"
    "test_deliberate_break_without_absent_status_guard_fails_named_gate"
)
CONTEXT_GATE = (
    "python -m pytest tests/workflows/test_gate_pending_status.py::"
    "test_gate_and_pending_status_use_one_context"
)


def test_issue_6573_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6573_ACCEPTANCE_CRITERIA) == [
        Command(0, PRIMARY_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(2, CONTEXT_GATE),
    ]


def test_issue_6573_acceptance_ignores_bare_node_id_backticks() -> None:
    """Regression: node-id-only backticks are not deterministic gates."""
    bare = """
## Acceptance Criteria
- [ ] `tests/workflows/test_gate_pending_status.py::test_a_head_without_a_gate_run_shows_a_pending_gate` passes.
"""
    assert extract_commands(bare) == []
