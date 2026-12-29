"""Issue #6573 acceptance criteria must expose extractable deterministic gates."""

from __future__ import annotations

from scripts.runner_lib.acceptance_gate import Command, extract_commands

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
CONTEXT_GATE = (
    f"python -m pytest {_GATE_PENDING}::test_gate_and_pending_status_use_one_context "
    f"-q {_NOT_SLOW}"
)
CLEARING_GATE = (
    f"python -m pytest {_GATE_PENDING}::test_gate_commit_status_overwrites_pending_placeholder_context "
    f"{_GATE_PENDING}::test_registered_fleet_gate_copies_include_report_commit_status_step "
    f"-q {_NOT_SLOW}"
)

ISSUE_6573_ACCEPTANCE_CRITERIA = f"""
## Acceptance Criteria
- [ ] `{PENDING_SCRIPT_GATE}` passes: no status on the head yields one pending `Gate / gate`; existing success/failure is unchanged.
- [ ] `{CONTEXT_GATE}` passes: pending workflow and Gate template share one commit-status context.
- [ ] `{SEPARATION_GATE}` passes: placeholder is its own workflow, not agents-81 gate followups.
- [ ] `{CLEARING_GATE}` passes: Gate workflows publish `Report Gate commit status` on `Gate / gate`.
"""


def test_issue_6573_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6573_ACCEPTANCE_CRITERIA) == [
        Command(0, PENDING_SCRIPT_GATE),
        Command(1, CONTEXT_GATE),
        Command(2, SEPARATION_GATE),
        Command(3, CLEARING_GATE),
    ]
