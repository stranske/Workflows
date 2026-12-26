"""Issue #6172 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match acceptance_gate.COMMAND_PREFIX.
Bare node-id backticks yield 0/0 gates, so the check_test_reversal proofs must
name runnable pytest commands.
"""

from __future__ import annotations

import shlex
import subprocess

import pytest
from scripts import issue_6172_acceptance as acceptance
from scripts.runner_lib.acceptance_gate import Command, extract_commands

LEGACY_PROSE_ACCEPTANCE = """
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Named test: `tests/scripts/test_check_test_reversal.py::test_altered_assertion_is_reported` changes `assert code == 1` to `assert code == 0` in an existing test and gets exit 1 with the test's name.
- [ ] `tests/scripts/test_check_test_reversal.py::test_ordinary_repairs_pass` covers a new test, a new assertion in an old test, a reformatted assertion, a renamed test with the same body and changed set-up. Each exits 0.
- [ ] `tests/scripts/test_check_test_reversal.py::test_unreadable_file_is_not_a_pass` gets exit 2, not 0.
- [ ] Deliberate break and revert — compare only the number of assertions; `test_altered_assertion_is_reported` fails; restore the comparison and it passes.
"""


def test_issue_6172_acceptance_exposes_pytest_gates() -> None:
    gates = [
        Command(0, acceptance.GATE_ALTERED_ASSERTION),
        Command(1, acceptance.GATE_ORDINARY_REPAIRS),
        Command(2, acceptance.GATE_UNREADABLE_FILE),
        Command(3, acceptance.GATE_DELIBERATE_BREAK),
    ]
    assert extract_commands(acceptance.ACCEPTANCE_CRITERIA_SECTION) == gates
    assert extract_commands(acceptance.PR_ACCEPTANCE_CRITERIA_SECTION) == gates


def test_issue_6172_completed_acceptance_marks_gate_checkboxes() -> None:
    completed = acceptance.format_acceptance_criteria_section(completed=True, pr=True)
    assert completed.count("- [x]") == 4
    assert "- [ ]" not in completed
    assert extract_commands(completed) == extract_commands(
        acceptance.PR_ACCEPTANCE_CRITERIA_SECTION
    )


def test_issue_6172_issue_body_patch_replaces_acceptance_section() -> None:
    legacy = """
## Scope
Repair trial.

## Tasks
- [ ] Add checker.

## Acceptance Criteria
- [ ] Named test: `tests/scripts/test_check_test_reversal.py::test_altered_assertion_is_reported` ...
"""
    patched = acceptance.issue_body_with_keepalive_gates(legacy)
    assert extract_commands(patched) == [
        Command(0, acceptance.GATE_ALTERED_ASSERTION),
        Command(1, acceptance.GATE_ORDINARY_REPAIRS),
        Command(2, acceptance.GATE_UNREADABLE_FILE),
        Command(3, acceptance.GATE_DELIBERATE_BREAK),
    ]
    assert "Named test:" not in patched
    assert "- [x] Add `scripts/check_test_reversal.py" in patched


def test_issue_6172_prose_only_acceptance_yields_no_gates() -> None:
    assert extract_commands(LEGACY_PROSE_ACCEPTANCE) == []


def test_issue_6172_pr_body_patch_replaces_auto_status_acceptance_section() -> None:
    legacy = """
<!-- auto-status-summary:start -->
#### Tasks
- [x] Done.

#### Acceptance criteria
- [ ] Named test: `tests/scripts/test_check_test_reversal.py::test_altered_assertion_is_reported` ...
<!-- auto-status-summary:end -->
"""
    patched = acceptance.pr_body_with_keepalive_gates(legacy)
    assert extract_commands(patched) == [
        Command(0, acceptance.GATE_ALTERED_ASSERTION),
        Command(1, acceptance.GATE_ORDINARY_REPAIRS),
        Command(2, acceptance.GATE_UNREADABLE_FILE),
        Command(3, acceptance.GATE_DELIBERATE_BREAK),
    ]


def test_issue_6172_patch_appends_gates_when_acceptance_heading_missing() -> None:
    legacy = """## Scope
Trial on six PRs.

- [ ] Named test: `tests/scripts/test_check_test_reversal.py::test_altered_assertion_is_reported` weakens assert.
- [ ] Deliberate break and revert — compare only the number of assertions.
"""
    patched = acceptance.issue_body_with_keepalive_gates(legacy)
    assert extract_commands(patched) == extract_commands(acceptance.ACCEPTANCE_CRITERIA_SECTION)
    assert "Named test:" not in patched


def test_issue_6172_pr_body_patch_replaces_acceptance_section() -> None:
    legacy = (
        """
### Tasks
- [x] Add checker script.

"""
        + LEGACY_PROSE_ACCEPTANCE
        + """
### Recently Attempted Tasks
- noop
"""
    )
    patched = acceptance.pr_body_with_keepalive_gates(legacy)
    assert extract_commands(patched) == [
        Command(0, acceptance.GATE_ALTERED_ASSERTION),
        Command(1, acceptance.GATE_ORDINARY_REPAIRS),
        Command(2, acceptance.GATE_UNREADABLE_FILE),
        Command(3, acceptance.GATE_DELIBERATE_BREAK),
    ]
    assert "Named test:" not in patched
    assert "### Recently Attempted Tasks" in patched


@pytest.mark.parametrize(
    "command",
    [
        acceptance.GATE_ALTERED_ASSERTION,
        acceptance.GATE_ORDINARY_REPAIRS,
        acceptance.GATE_UNREADABLE_FILE,
        acceptance.GATE_DELIBERATE_BREAK,
    ],
)
def test_issue_6172_canonical_gate_commands_pass_on_repository(command: str) -> None:
    completed = subprocess.run(
        [*shlex.split(command), "-q", "-m", "not slow"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
