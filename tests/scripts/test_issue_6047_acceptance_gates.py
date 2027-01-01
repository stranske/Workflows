"""Issue #6047 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match acceptance_gate.COMMAND_PREFIX.
A bare node-id backtick yields 0/0 gates; the named regression test and the
deliberate-break proof must therefore name runnable pytest commands.
"""

from __future__ import annotations

from scripts.runner_lib.acceptance_gate import Command, extract_commands

ISSUE_6047_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria

- [ ] `python3 -m pytest tests/docs/test_operator_doc_links.py::test_operator_docs_link_to_existing_targets -m "not slow"` passes (relative links, heading anchors, and backticked repo paths in the six operator documents).
- [ ] Deliberate-break: breaking one markdown anchor in those documents makes the named test fail; reverting restores a pass. <!-- deliberate-break: test=tests/docs/test_operator_doc_links.py::test_operator_docs_link_to_existing_targets test-file=tests/docs/test_operator_doc_links.py break-file=docs/WORKFLOW_GUIDE.md -->
"""

NAMED_GATE = (
    "python3 -m pytest tests/docs/test_operator_doc_links.py::"
    'test_operator_docs_link_to_existing_targets -m "not slow"'
)


def test_issue_6047_acceptance_exposes_pytest_gate() -> None:
    assert extract_commands(ISSUE_6047_ACCEPTANCE_CRITERIA) == [
        Command(0, NAMED_GATE),
    ]


def test_issue_6047_bare_node_id_is_not_a_gate() -> None:
    bare = """
## Acceptance Criteria
- [ ] Named test: `tests/docs/test_operator_doc_links.py::test_operator_docs_link_to_existing_targets` checks links.
"""
    assert extract_commands(bare) == []
