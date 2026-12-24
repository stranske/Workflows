"""Issue #6037 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs acceptance checkbox backticks that name runnable commands
(``pytest …``, ``python -m pytest …``). Bare node-id backticks yield 0/0 gates.
"""

from __future__ import annotations

from scripts.runner_lib.acceptance_gate import Command, extract_commands

ISSUE_6037_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria
- [ ] `pytest tests/docs/test_product_contract.py::test_contract_rows_name_existing_files -m "not slow"` asserts that every owning path exists and that every row has a command or run.
- [ ] `pytest tests/docs/test_product_contract.py::test_product_contract_deliberate_break_and_revert -m "not slow"` covers deliberate break and revert on the repo contract table.
"""

PRIMARY_GATE = (
    "pytest tests/docs/test_product_contract.py::test_contract_rows_name_existing_files "
    '-m "not slow"'
)
DELIBERATE_BREAK_GATE = (
    "pytest tests/docs/test_product_contract.py::test_product_contract_deliberate_break_and_revert "
    '-m "not slow"'
)


def test_issue_6037_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6037_ACCEPTANCE_CRITERIA) == [
        Command(0, PRIMARY_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_issue_6037_legacy_bare_node_ids_are_not_gates() -> None:
    """Regression: prose node-id backticks do not become runnable gates."""
    legacy = """
## Acceptance Criteria
- [ ] Named test: `tests/docs/test_product_contract.py::test_contract_rows_name_existing_files` asserts paths exist.
- [ ] Deliberate break and revert — point one row at a file that does not exist; the named test fails; restore the row and it passes.
"""
    assert extract_commands(legacy) == []
