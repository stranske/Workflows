"""Issue #6054 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match acceptance_gate.COMMAND_PREFIX
(``pytest …``, ``python -m pytest …``, …). Bare node-id backticks yield 0/0 gates.
"""

from __future__ import annotations

import shlex
import subprocess

import pytest
from scripts import issue_6054_acceptance as acceptance
from scripts.runner_lib.acceptance_gate import Command, extract_commands

PRIMARY_GATE = (
    "pytest tests/docs/test_interop_pin_job_is_documented.py::" "test_f3_names_the_refresh_workflow"
)
DELIBERATE_BREAK_GATE = (
    "pytest tests/docs/test_interop_pin_job_is_documented.py::"
    "test_deliberate_break_f3_without_workflow_name_fails_named_test"
)


def test_issue_6054_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(acceptance.ACCEPTANCE_CRITERIA_SECTION) == [
        Command(0, PRIMARY_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_issue_6054_legacy_wording_yields_no_gates() -> None:
    """Regression: prose-only node ids are not deterministic gates."""
    legacy = """
## Acceptance Criteria
- [ ] Named test: `tests/docs/test_interop_pin_job_is_documented.py::test_f3_names_the_refresh_workflow` asserts F3 names the workflow.
- [ ] Deliberate break and revert — remove the workflow name from F3; the named test fails; restore it and the test passes.
"""
    assert extract_commands(legacy) == []


def test_issue_6054_body_patch_replaces_tasks_and_acceptance() -> None:
    legacy = """
## Why
Still here.

## Tasks
- [ ] Update F3.

## Acceptance Criteria
- [ ] Named test only.

## Non-Goals
- docs
"""
    patched = acceptance.issue_body_with_keepalive_gates(legacy)
    assert "maint-94-interop-refresh-pins.yml" in patched
    assert PRIMARY_GATE in patched
    assert "Named test only" not in patched
    assert "## Non-Goals" in patched


def test_issue_6054_pr_body_patch_replaces_acceptance_section() -> None:
    legacy = """
### Tasks
- [x] Update F3.

### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Named test: `tests/docs/test_interop_pin_job_is_documented.py::test_f3_names_the_refresh_workflow` asserts F3 names the workflow.
- [ ] Deliberate break and revert — remove the workflow name from F3; the named test fails; restore it and the test passes.

### Recently Attempted Tasks
- noop
"""
    patched = acceptance.pr_body_with_keepalive_gates(legacy)
    assert extract_commands(patched) == [
        Command(0, PRIMARY_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]
    assert "Deliberate break and revert" not in patched
    assert "### Recently Attempted Tasks" in patched


def test_issue_6054_pr_body_patch_updates_auto_status_tasks() -> None:
    legacy = """
<!-- auto-status-summary:start -->
#### Scope
Interop pins.

#### Tasks
- [x] name the job and link #6023 until that is closed.

#### Acceptance criteria
- [ ] Named test only.
<!-- auto-status-summary:end -->
"""
    patched = acceptance.pr_body_with_keepalive_gates(legacy)
    assert "link #6023 until that is closed" not in patched
    assert "defect is closed" in patched
    assert "maint-94-interop-refresh-pins.yml" in patched
    assert "<!-- auto-status-summary:end -->" in patched


@pytest.mark.parametrize(
    "command",
    [PRIMARY_GATE, DELIBERATE_BREAK_GATE],
)
def test_issue_6054_canonical_gate_commands_pass_on_repository(command: str) -> None:
    """Runnable pytest gates named in issue #6054 acceptance pass on this tree."""
    completed = subprocess.run(
        [*shlex.split(command), "-q", "-m", "not slow"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert completed.stderr == "" or "passed" in completed.stdout.lower()
