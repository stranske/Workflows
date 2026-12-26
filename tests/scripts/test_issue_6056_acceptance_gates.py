"""Issue #6056 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match acceptance_gate.COMMAND_PREFIX
(``pytest …``, ``python -m pytest …``, …). Bare node-id backticks yield 0/0 gates.
"""

from __future__ import annotations

import shlex
import subprocess

import pytest
from scripts import issue_6056_acceptance as acceptance
from scripts.runner_lib.acceptance_gate import Command, extract_commands

PRIMARY_GATE = (
    "python3 -m pytest tests/docs/test_labels_doc.py::test_lane_labels_are_documented "
    '-m "not slow"'
)
DELIBERATE_BREAK_GATE = (
    "python3 -m pytest tests/docs/test_labels_doc.py::"
    'test_deliberate_break_do_not_merge_row_removed -m "not slow"'
)


def test_issue_6056_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(acceptance.ACCEPTANCE_CRITERIA_SECTION) == [
        Command(0, PRIMARY_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_issue_6056_legacy_wording_yields_no_gates() -> None:
    """Regression: prose-only node ids are not deterministic gates."""
    legacy = """
## Acceptance Criteria
- [ ] Named test: `tests/docs/test_labels_doc.py::test_lane_labels_are_documented` asserts rows.
- [ ] Deliberate-break → revert: delete the `do-not-merge` row, confirm `test_lane_labels_are_documented` FAILS, then revert.
"""
    assert extract_commands(legacy) == []


def test_issue_6056_body_patch_replaces_tasks_and_acceptance() -> None:
    legacy = """
## Why
Still here.

## Tasks
- [ ] Add labels doc rows.

## Acceptance Criteria
- [ ] Named test only.

## Non-Goals
- docs
"""
    patched = acceptance.issue_body_with_keepalive_gates(legacy)
    assert "- [x] In `docs/LABELS.md`, add a row for `do-not-merge`" in patched
    assert PRIMARY_GATE in patched
    assert "Named test only" not in patched
    assert "## Non-Goals" in patched


def test_issue_6056_pr_body_patch_replaces_acceptance_section() -> None:
    legacy = """
### Tasks
- [x] Add labels doc rows.

### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Named test: `tests/docs/test_labels_doc.py::test_lane_labels_are_documented` asserts rows.
- [ ] Deliberate-break → revert: delete the `do-not-merge` row, confirm `test_lane_labels_are_documented` FAILS, then revert.

### Recently Attempted Tasks
- noop
"""
    patched = acceptance.pr_body_with_keepalive_gates(legacy)
    assert extract_commands(patched) == [
        Command(0, PRIMARY_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]
    assert "Deliberate-break → revert" not in patched
    assert "### Recently Attempted Tasks" in patched


@pytest.mark.parametrize(
    "command",
    [PRIMARY_GATE, DELIBERATE_BREAK_GATE],
)
def test_issue_6056_canonical_gate_commands_pass_on_repository(command: str) -> None:
    """Runnable pytest gates named in issue #6056 acceptance pass on this tree."""
    completed = subprocess.run(
        shlex.split(command),
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
