"""Issue #6671 acceptance criteria must expose extractable deterministic gates."""

from __future__ import annotations

from scripts.runner_lib.acceptance_gate import Command, extract_commands

ISSUE_6671_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria

- [ ] `python -m pytest tests/docs/test_operating_facts_match_code.py::test_core_labels_are_documented` passes on `main` and fails when one core label entry is temporarily removed from `docs/LABELS.md` (break-and-revert transcript recorded). <!-- deliberate-break: test=tests/docs/test_operating_facts_match_code.py::test_core_labels_are_documented test-file=docs/LABELS.md break-file=docs/LABELS.md -->
- [ ] `python -m pytest tests/docs/test_operator_doc_links.py -m "not slow"` passes after updating the stale script references in the cited docs.
"""

CORE_LABELS_GATE = (
    "python -m pytest tests/docs/test_operating_facts_match_code.py::"
    "test_core_labels_are_documented"
)
OPERATOR_LINKS_GATE = 'python -m pytest tests/docs/test_operator_doc_links.py -m "not slow"'


def test_issue_6671_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6671_ACCEPTANCE_CRITERIA) == [
        Command(0, CORE_LABELS_GATE),
        Command(1, OPERATOR_LINKS_GATE),
    ]
