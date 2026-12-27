"""Issue #6358 acceptance criteria must expose extractable deterministic gates."""

from __future__ import annotations

from scripts import issue_6358_acceptance as acceptance
from scripts.runner_lib.acceptance_gate import Command, extract_commands

MONTHLY_EXTEND_GATE = (
    "pytest tests/scripts/repo_review/test_repo_review_round2_runner.py::"
    'test_monthly_extend_candidates_stay_off_auto_queue_for_extend_pick -m "not slow"'
)
DELIBERATE_BREAK_GATE = (
    "pytest tests/scripts/repo_review/test_repo_review_round2_runner.py::"
    'test_monthly_extend_deliberate_break_without_merge_strip_fails -m "not slow"'
)


def test_issue_6358_acceptance_exposes_pytest_gates() -> None:
    commands = extract_commands(acceptance.ACCEPTANCE_CRITERIA_SECTION)
    assert commands == [
        Command(0, MONTHLY_EXTEND_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_issue_6358_bare_node_id_is_not_a_gate() -> None:
    bare = """
## Acceptance Criteria
- [ ] Named test: `tests/scripts/repo_review/test_repo_review_round2_runner.py::test_monthly_extend_candidates_stay_off_auto_queue_for_extend_pick` checks extend pick.
"""
    assert extract_commands(bare) == []
