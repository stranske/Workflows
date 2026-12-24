"""Issue #6053 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match acceptance_gate.COMMAND_PREFIX
(``pytest …``, ``python -m pytest …``, …). Bare node-id backticks yield 0/0 gates.
"""

from __future__ import annotations

import shlex
import subprocess

import pytest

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


def test_issue_6053_pr_body_patch_replaces_auto_status_acceptance_section() -> None:
    """Regression: keepalive auto-status uses ``#### Acceptance criteria``."""
    legacy = """
<!-- auto-status-summary:start -->
#### Tasks
- [x] Done.

#### Acceptance criteria
- [ ] Named test: `tests/scripts/test_no_single_issue_gate_scripts.py::test_no_script_is_named_for_one_pull_request` asserts forbidden patterns.
- [ ] Deliberate break and revert — restore one of the files; the named test fails; delete it and the test passes.
<!-- auto-status-summary:end -->
"""
    patched = acceptance.pr_body_with_keepalive_gates(legacy)
    assert extract_commands(patched) == [
        Command(0, PRIMARY_GATE),
        Command(1, NAMED_GATE_BREAK),
        Command(2, CLEARANCE_BREAK),
    ]


@pytest.mark.parametrize(
    "command",
    [PRIMARY_GATE, NAMED_GATE_BREAK, CLEARANCE_BREAK],
)
def test_issue_6053_canonical_gate_commands_pass_on_repository(command: str) -> None:
    """Runnable pytest gates named in issue #6053 acceptance pass on this tree."""
    completed = subprocess.run(
        [*shlex.split(command), "-q", "-m", "not slow"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert completed.stderr == "" or "passed" in completed.stdout.lower()
