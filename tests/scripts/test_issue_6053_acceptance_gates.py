"""Issue #6053 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match acceptance_gate.COMMAND_PREFIX
(``pytest …``, ``python -m pytest …``, …). Bare node-id backticks yield 0/0 gates.
"""

from __future__ import annotations

from scripts.runner_lib.acceptance_gate import Command, extract_commands

ISSUE_6053_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria
- [ ] `pytest tests/scripts/test_no_single_issue_gate_scripts.py::test_no_script_is_named_for_one_pull_request` passes: no file under `scripts/` matches `*_named_gate.py` with a digit or `issue_<number>_*_clearance.py`.
- [ ] `pytest tests/scripts/test_no_single_issue_gate_scripts.py::test_deliberate_break_restore_numbered_named_gate_is_forbidden` covers deliberate break: restoring a numbered `*_named_gate.py` is rejected.
- [ ] `pytest tests/scripts/test_no_single_issue_gate_scripts.py::test_deliberate_break_restore_issue_clearance_is_forbidden` covers deliberate break: restoring `issue_<number>_*_clearance.py` is rejected.
"""

PRIMARY_GATE = (
    "pytest tests/scripts/test_no_single_issue_gate_scripts.py::"
    "test_no_script_is_named_for_one_pull_request"
)
NAMED_GATE_BREAK = (
    "pytest tests/scripts/test_no_single_issue_gate_scripts.py::"
    "test_deliberate_break_restore_numbered_named_gate_is_forbidden"
)
CLEARANCE_BREAK = (
    "pytest tests/scripts/test_no_single_issue_gate_scripts.py::"
    "test_deliberate_break_restore_issue_clearance_is_forbidden"
)


def test_issue_6053_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6053_ACCEPTANCE_CRITERIA) == [
        Command(0, PRIMARY_GATE),
        Command(1, NAMED_GATE_BREAK),
        Command(2, CLEARANCE_BREAK),
    ]


def test_issue_6053_legacy_wording_yields_no_gates() -> None:
    """Regression: prose-only node ids are not deterministic gates."""
    legacy = """
## Acceptance Criteria
- [ ] Named test: `tests/scripts/test_no_single_issue_gate_scripts.py::test_no_script_is_named_for_one_pull_request` asserts forbidden patterns.
- [ ] Deliberate break and revert — restore one of the files; the named test fails; delete it and the test passes.
"""
    assert extract_commands(legacy) == []
