"""Canonical issue acceptance modules patch legacy issue bodies for gate extraction."""

from __future__ import annotations

import pytest
from scripts.runner_lib.acceptance_gate import extract_commands
from scripts.runner_lib.keepalive_canonical_acceptance import (
    patch_issue_body_for_extractable_gates,
    patch_pr_body_for_extractable_gates,
)


def test_patch_issue_6054_legacy_acceptance_yields_pytest_gates() -> None:
    legacy = """
## Tasks
- [x] Update F3.

## Acceptance Criteria
- [ ] Named test: `tests/docs/test_interop_pin_job_is_documented.py::test_f3_names_the_refresh_workflow` asserts F3 names the workflow.
- [ ] Deliberate break and revert — remove the workflow name from F3; the named test fails; restore it and the test passes.

## Non-Goals
- noop
"""
    patched = patch_issue_body_for_extractable_gates(6054, legacy)
    commands = extract_commands(patched)
    assert len(commands) == 2
    assert all(cmd.command.startswith("pytest ") for cmd in commands)


def test_patch_is_noop_when_gates_already_extractable() -> None:
    body = """
## Acceptance Criteria
- [ ] `pytest tests/docs/test_interop_pin_job_is_documented.py::test_f3_names_the_refresh_workflow` passes.
"""
    assert patch_issue_body_for_extractable_gates(6054, body) == body


def test_patch_unknown_issue_number_is_noop() -> None:
    body = "## Acceptance Criteria\n- [ ] Named test only.\n"
    assert patch_issue_body_for_extractable_gates(999999, body) == body


def test_patch_issue_6054_is_noop_in_consumer_repo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    legacy = """
## Acceptance Criteria
- [ ] Named test only without runnable pytest backticks.
"""
    monkeypatch.setenv("GITHUB_REPOSITORY", "example/consumer")
    assert patch_issue_body_for_extractable_gates(6054, legacy) == legacy


def test_patch_pr_6358_legacy_acceptance_yields_pytest_gates() -> None:
    legacy = """
### Tasks
- [x] Test enforcement on main.

### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Either a merged fix includes a passing regression test for `scripts/repo_review_round2_runner.py` that verifies monthly extensions require `--extend-pick`, or a closing comment cites the code or test showing that monthly extensions already require `--extend-pick`.
"""
    patched = patch_pr_body_for_extractable_gates(6358, legacy)
    commands = extract_commands(patched)
    assert len(commands) == 2
    assert all(cmd.command.startswith("pytest ") for cmd in commands)


def test_patch_pr_6054_legacy_acceptance_yields_pytest_gates() -> None:
    legacy = """
### Tasks
- [x] Update F3.

### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Named test: `tests/docs/test_interop_pin_job_is_documented.py::test_f3_names_the_refresh_workflow` asserts F3 names the workflow.
- [ ] Deliberate break and revert — remove the workflow name from F3; the named test fails; restore it and the test passes.
"""
    patched = patch_pr_body_for_extractable_gates(6054, legacy)
    commands = extract_commands(patched)
    assert len(commands) == 2
    assert all(cmd.command.startswith("pytest ") for cmd in commands)
