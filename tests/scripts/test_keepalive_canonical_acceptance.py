"""Canonical issue acceptance modules patch legacy issue bodies for gate extraction."""

from __future__ import annotations

from scripts import issue_6358_acceptance, issue_6642_acceptance
from scripts.runner_lib.acceptance_gate import Command, extract_commands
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


def test_patch_pr_6642_legacy_acceptance_yields_gate_commands() -> None:
    legacy = """### Tasks
- [x] Test the streak increment on Gate waits with no agent run at `.github/scripts/keepalive_loop.js:5046`.
- [x] Test the additional streak increment before dispatch at `.github/scripts/keepalive_loop.js:4158`.

### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Run the **streak regression test for three Gate waits without an agent run**: complete one agent round that ticks a task, then go through three Gate waits with no agent run. Capture the streak line from the next agent prompt and record whether it shows the expected `0` or reproduces `Rounds without ticking a task: 4`. If it shows another value, record that value.
- [ ] Verify that each of the two separate PR checkboxes links to either a fix with a dedicated test that fails before and passes after the fix, or code or a test showing that the behavior tracked by that checkbox is not a defect.
"""
    patched = patch_pr_body_for_extractable_gates(6642, legacy)
    commands = extract_commands(patched)
    assert len(commands) == 5
    assert commands == extract_commands(issue_6642_acceptance.PR_ACCEPTANCE_CRITERIA_SECTION)
    assert "210bc146e" in patched
    assert patched.count("deliberate-break:") >= 3


def test_patch_pr_6642_reconciles_acceptance_checkboxes_when_gates_pass() -> None:
    """When all five #6642 gates pass, PR patch checks canonical acceptance boxes."""
    legacy = """### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Run the **streak regression test for three Gate waits without an agent run**: complete one agent round that ticks a task, then go through three Gate waits with no agent run. Capture the streak line from the next agent prompt and record whether it shows the expected `0` or reproduces `Rounds without ticking a task: 4`. If it shows another value, record that value.
- [ ] Verify that each of the two separate PR checkboxes links to either a fix with a dedicated test that fails before and passes after the fix, or code or a test showing that the behavior tracked by that checkbox is not a defect.
"""
    patched = patch_pr_body_for_extractable_gates(6642, legacy, reconcile_passing=True)
    acceptance = patched.split("### Acceptance Criteria", 1)[1]
    assert "- [x]" in acceptance or "- [X]" in acceptance
    assert "- [ ]" not in acceptance.split("### Tasks")[0]


def test_patch_pr_6719_legacy_acceptance_reconciles_when_gates_pass() -> None:
    legacy = """### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Run the `Python 3.14 Gate` test suite on current `main` and on the actual merge parent. Record the uncovered statement count and uncovered branch count across the seven targets for each run, and report the reduction against the merge-parent baseline. A reduction of at least 93 uncovered units overturns the finding; a reduction below 93 reproduces the shortfall.
- [ ] If the shortfall reproduces, run the added regression test before and after the fix and verify that it fails before the fix and passes afterward.
- [ ] If the shortfall does not reproduce, post an issue comment citing code or a test showing that the finding does not reproduce or that the behavior is intended.
"""
    fast_patched = patch_pr_body_for_extractable_gates(6719, legacy, reconcile_passing=False)
    assert len(extract_commands(fast_patched)) == 3
    assert "test_recorded_pr6327_head_matches_advisory_panel_reduction" in fast_patched
    assert "- [ ]" in fast_patched.split("### Acceptance Criteria", 1)[1]

    patched = patch_pr_body_for_extractable_gates(6719, legacy, reconcile_passing=True)
    commands = extract_commands(patched)
    assert len(commands) == 3
    acceptance = patched.split("### Acceptance Criteria", 1)[1]
    assert "- [x]" in acceptance or "- [X]" in acceptance
    assert "Python 3.14 Gate` test suite on current" not in acceptance


def test_patch_issue_6672_upgrades_node_only_gate_to_pytest_deliberate_break() -> None:
    from scripts.keepalive_cancelled_gate_rate_limit_acceptance import DELIBERATE_BREAK_GATE

    legacy = """## Acceptance Criteria
- [ ] Recorded transcript shows `node --test --test-name-pattern="script text in a cancelled Gate log is not a rate limit" .github/scripts/__tests__/keepalive-loop.test.js` passes on `main`, fails under the deliberate break, and passes after restore.
"""
    patched = patch_issue_body_for_extractable_gates(6672, legacy)
    commands = extract_commands(patched)
    assert commands == [Command(0, DELIBERATE_BREAK_GATE)]
