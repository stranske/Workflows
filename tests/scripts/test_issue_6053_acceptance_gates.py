"""Issue #6053 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match acceptance_gate.COMMAND_PREFIX
(``pytest …``, ``python -m pytest …``, …). Bare node-id backticks yield 0/0 gates.
"""

from __future__ import annotations

from scripts.runner_lib import issue_6053_acceptance as acceptance
from scripts.runner_lib.acceptance_gate import Command, extract_commands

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
    assert extract_commands(acceptance.ACCEPTANCE_CRITERIA_SECTION) == [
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


def test_issue_6053_body_patch_replaces_tasks_and_acceptance() -> None:
    legacy = """
## Why
Still here.

## Tasks
- [ ] Delete old scripts.

## Acceptance Criteria
- [ ] Named test only.

## Non-Goals
- docs
"""
    patched = acceptance.issue_body_with_keepalive_gates(legacy)
    assert "- [x] Confirm with `git grep`" in patched
    assert PRIMARY_GATE in patched
    assert "Named test only" not in patched
    assert "## Non-Goals" in patched


def test_issue_6053_pr_body_patch_replaces_acceptance_section() -> None:
    legacy = """
### Tasks
- [x] Delete old scripts.

### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Named test: `tests/scripts/test_no_single_issue_gate_scripts.py::test_no_script_is_named_for_one_pull_request` asserts forbidden patterns.
- [ ] Deliberate break and revert — restore one of the files; the named test fails; delete it and the test passes.

### Recently Attempted Tasks
- noop
"""
    patched = acceptance.pr_body_with_keepalive_gates(legacy)
    assert extract_commands(patched) == [
        Command(0, PRIMARY_GATE),
        Command(1, NAMED_GATE_BREAK),
        Command(2, CLEARANCE_BREAK),
    ]
    assert "Deliberate break and revert" not in patched
    assert "### Recently Attempted Tasks" in patched
