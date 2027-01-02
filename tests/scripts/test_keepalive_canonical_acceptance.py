"""Canonical issue acceptance modules patch legacy issue bodies for gate extraction."""

from __future__ import annotations

from scripts import issue_6358_acceptance, issue_6642_acceptance
from scripts.runner_lib.acceptance_gate import (
    Command,
    extract_commands,
    resolve_acceptance_markdown,
)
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
    patched = patch_pr_body_for_extractable_gates(6642, legacy)
    acceptance = patched.split("### Acceptance Criteria", 1)[1]
    assert "- [x]" in acceptance or "- [X]" in acceptance
    assert "- [ ]" not in acceptance.split("### Tasks")[0]


def test_patch_issue_6672_upgrades_node_only_gate_to_pytest_deliberate_break() -> None:
    from scripts.keepalive_cancelled_gate_rate_limit_acceptance import DELIBERATE_BREAK_GATE

    legacy = """## Acceptance Criteria
- [ ] Recorded transcript shows `node --test --test-name-pattern="script text in a cancelled Gate log is not a rate limit" .github/scripts/__tests__/keepalive-loop.test.js` passes on `main`, fails under the deliberate break, and passes after restore.
"""
    patched = patch_issue_body_for_extractable_gates(6672, legacy)
    commands = extract_commands(patched)
    assert commands == [Command(0, DELIBERATE_BREAK_GATE)]


_ISSUE_6868_LEGACY_ISSUE_BODY = """## Scope
Bind Gate deliberate-break evidence for post-merge review.

## Acceptance Criteria
- Named test: add `tests/workflows/test_verifier_gate_deliberate_break_evidence.py::test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present` asserting the collector marks the Gate artifact as `required` when acceptance criteria cite a deliberate-break pytest command.
- Deliberate-break → revert: temporarily skip registering the new artifact family in `agents_verifier_context.js` → confirm the named test FAILS → revert.
- Run `python -m pytest -q tests/workflows/test_gate_label_permission.py::test_test_quality_keeps_pull_requests_read_and_exports_the_marker` → exit 0.
"""

_ISSUE_6868_LEGACY_PR_BODY = """### Tasks
- [x] Collector marks Gate deliberate-break artifact required.

### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Named test: add `tests/workflows/test_verifier_gate_deliberate_break_evidence.py::test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present` asserting the collector marks the Gate artifact as `required` when acceptance criteria cite a deliberate-break pytest command.
- [ ] Deliberate-break → revert: temporarily skip registering the new artifact family in `agents_verifier_context.js` → confirm the named test FAILS → revert.
- [ ] Run `python -m pytest -q tests/workflows/test_gate_label_permission.py::test_test_quality_keeps_pull_requests_read_and_exports_the_marker` → exit 0.

<!-- auto-status-summary:end -->
"""


def test_patch_issue_6868_upgrades_partial_legacy_prose_to_three_pytest_gates() -> None:
    from scripts.gate_deliberate_break_evidence_acceptance import (
        DELIBERATE_BREAK_REGISTRATION_GATE,
        GATE_LABEL_PERMISSION_GATE,
        ISSUE_6868_ACCEPTANCE_CRITERIA,
        MANDATORY_ARTIFACT_GATE,
        should_patch_body,
    )

    assert extract_commands(_ISSUE_6868_LEGACY_ISSUE_BODY) == [
        Command(2, GATE_LABEL_PERMISSION_GATE),
    ]
    assert should_patch_body(_ISSUE_6868_LEGACY_ISSUE_BODY) is True

    expected = [
        Command(0, MANDATORY_ARTIFACT_GATE),
        Command(1, DELIBERATE_BREAK_REGISTRATION_GATE),
        Command(2, GATE_LABEL_PERMISSION_GATE),
    ]
    patched = patch_issue_body_for_extractable_gates(6868, _ISSUE_6868_LEGACY_ISSUE_BODY)
    assert extract_commands(patched) == expected
    assert should_patch_body(patched) is False
    assert patch_issue_body_for_extractable_gates(6868, patched) == patched

    canonical_issue = (
        "## Scope\nBind Gate deliberate-break evidence.\n" + ISSUE_6868_ACCEPTANCE_CRITERIA
    )
    assert should_patch_body(canonical_issue) is False
    assert patch_issue_body_for_extractable_gates(6868, canonical_issue) == canonical_issue


def test_patch_pr_6868_upgrades_partial_legacy_prose_and_preserves_canonical() -> None:
    from scripts.gate_deliberate_break_evidence_acceptance import (
        DELIBERATE_BREAK_REGISTRATION_GATE,
        GATE_LABEL_PERMISSION_GATE,
        ISSUE_6868_PR_ACCEPTANCE_CRITERIA,
        MANDATORY_ARTIFACT_GATE,
        should_patch_body,
    )

    assert extract_commands(_ISSUE_6868_LEGACY_PR_BODY) == [
        Command(2, GATE_LABEL_PERMISSION_GATE),
    ]
    assert should_patch_body(_ISSUE_6868_LEGACY_PR_BODY) is True

    expected = [
        Command(0, MANDATORY_ARTIFACT_GATE),
        Command(1, DELIBERATE_BREAK_REGISTRATION_GATE),
        Command(2, GATE_LABEL_PERMISSION_GATE),
    ]
    patched = patch_pr_body_for_extractable_gates(6868, _ISSUE_6868_LEGACY_PR_BODY)
    assert "<!-- auto-status-summary:end -->" in patched
    assert extract_commands(patched) == expected
    assert should_patch_body(patched) is False
    assert patch_pr_body_for_extractable_gates(6868, patched) == patched

    canonical_pr = (
        "### Tasks\n- [x] Collector marks Gate deliberate-break artifact required.\n"
        + ISSUE_6868_PR_ACCEPTANCE_CRITERIA
        + "\n<!-- auto-status-summary:end -->\n"
    )
    assert should_patch_body(canonical_pr) is False
    assert patch_pr_body_for_extractable_gates(6868, canonical_pr) == canonical_pr


def test_resolve_acceptance_markdown_6868_upgrades_legacy_and_preserves_canonical() -> None:
    from scripts.gate_deliberate_break_evidence_acceptance import (
        DELIBERATE_BREAK_REGISTRATION_GATE,
        GATE_LABEL_PERMISSION_GATE,
        ISSUE_6868_ACCEPTANCE_CRITERIA,
        ISSUE_6868_PR_ACCEPTANCE_CRITERIA,
        MANDATORY_ARTIFACT_GATE,
        should_patch_body,
    )

    expected = [
        Command(0, MANDATORY_ARTIFACT_GATE),
        Command(1, DELIBERATE_BREAK_REGISTRATION_GATE),
        Command(2, GATE_LABEL_PERMISSION_GATE),
    ]

    for legacy in (_ISSUE_6868_LEGACY_ISSUE_BODY, _ISSUE_6868_LEGACY_PR_BODY):
        resolved = resolve_acceptance_markdown(legacy, 6868)
        assert extract_commands(resolved) == expected

    canonical_issue = (
        "## Scope\nBind Gate deliberate-break evidence.\n" + ISSUE_6868_ACCEPTANCE_CRITERIA
    )
    canonical_pr = (
        "### Tasks\n- [x] Collector marks Gate deliberate-break artifact required.\n"
        + ISSUE_6868_PR_ACCEPTANCE_CRITERIA
    )
    assert resolve_acceptance_markdown(canonical_issue, 6868) == canonical_issue
    assert resolve_acceptance_markdown(canonical_pr, 6868) == canonical_pr

    custom_canonical = """## Tasks
- [x] Keep `test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present` and `agents_verifier_context.js` wired.

## Acceptance Criteria
- [ ] `pytest -q tests/workflows/test_verifier_gate_deliberate_break_evidence.py` exits 0.
- [ ] `pytest -q tests/workflows/test_gate_label_permission.py::test_test_quality_keeps_pull_requests_read_and_exports_the_marker` exits 0.
"""
    assert should_patch_body(custom_canonical) is False
    assert patch_issue_body_for_extractable_gates(6868, custom_canonical) == custom_canonical
    assert patch_pr_body_for_extractable_gates(6868, custom_canonical) == custom_canonical
    assert resolve_acceptance_markdown(custom_canonical, 6868) == custom_canonical
