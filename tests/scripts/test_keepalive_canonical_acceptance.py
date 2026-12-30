"""Canonical issue acceptance modules patch legacy issue bodies for gate extraction."""

from __future__ import annotations

from scripts import issue_6358_acceptance, issue_6573_acceptance
from scripts.runner_lib.acceptance_gate import extract_commands
from scripts.runner_lib.keepalive_canonical_acceptance import (
    patch_issue_body_for_extractable_gates,
    patch_pr_body_for_extractable_gates,
)

_ISSUE_6358_LEGACY_ACCEPTANCE = """
## Acceptance Criteria

- [ ] Either a merged fix includes a passing regression test for `scripts/repo_review_round2_runner.py` that verifies monthly extensions require `--extend-pick`, or a closing comment cites the code or test showing that monthly extensions already require `--extend-pick`.
"""


def test_patch_issue_6358_legacy_acceptance_yields_pytest_gates() -> None:
    legacy = """## Tasks
- [x] Test enforcement.
## Acceptance Criteria
- [ ] Either a merged fix includes a passing regression test for `scripts/repo_review_round2_runner.py` that verifies monthly extensions require `--extend-pick`, or a closing comment cites the code or test showing that monthly extensions already require `--extend-pick`.
"""
    patched = patch_issue_body_for_extractable_gates(6358, legacy)
    commands = extract_commands(patched)
    assert len(commands) == 2
    assert commands == extract_commands(issue_6358_acceptance.ACCEPTANCE_CRITERIA_SECTION)


def test_patch_pr_6358_legacy_acceptance_yields_pytest_gates() -> None:
    legacy = f"""### Tasks
- [x] Test enforcement.

### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

{_ISSUE_6358_LEGACY_ACCEPTANCE.strip()}
"""
    patched = patch_pr_body_for_extractable_gates(6358, legacy)
    commands = extract_commands(patched)
    assert len(commands) == 2
    assert commands == extract_commands(issue_6358_acceptance.PR_ACCEPTANCE_CRITERIA_SECTION)


def test_patch_is_noop_when_gates_already_extractable() -> None:
    body = issue_6358_acceptance.ACCEPTANCE_CRITERIA_SECTION + "\n"
    assert patch_issue_body_for_extractable_gates(6358, body) == body


def test_patch_unknown_issue_number_is_noop() -> None:
    body = "## Acceptance Criteria\n- [ ] Named test only.\n"
    assert patch_issue_body_for_extractable_gates(999999, body) == body


def test_patch_pr_6573_legacy_acceptance_yields_pytest_gates() -> None:
    legacy = """### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Named test: `test_a_head_without_a_gate_run_shows_a_pending_gate` in `tests/workflows/test_gate_pending_status.py`.
"""
    patched = patch_pr_body_for_extractable_gates(6573, legacy)
    commands = extract_commands(patched)
    assert len(commands) == 6
    assert commands == extract_commands(issue_6573_acceptance.PR_ACCEPTANCE_CRITERIA_SECTION)
