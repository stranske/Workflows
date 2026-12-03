"""Issue #5672 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match acceptance_gate.COMMAND_PREFIX
(``pytest …``, ``python -m pytest …``, …). Bare node-id backticks yield 0/0 gates.
Primary interop criteria name runnable pytest commands; the deliberate-break
criterion stays manual evidence.
"""

from __future__ import annotations

from scripts.runner_lib.acceptance_gate import Command, extract_commands

ISSUE_5672_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria
- [ ] `python3 -m pytest -m not slow tests/scripts/test_interop_status.py::test_counts_reference_run_joins` passes.
- [ ] `python3 -m pytest -m not slow tests/scripts/test_interop_status.py::test_red_main_counts_declared_not_passing` passes.
- [ ] `python3 -m pytest -m not slow tests/scripts/test_interop_status.py::test_missing_test_file_is_not_passing` passes.
- [ ] `python3 -m pytest -m not slow tests/scripts/test_interop_status.py::test_unreadable_reader_is_not_zero` passes.
- [ ] `python3 -m pytest -m not slow tests/scripts/test_interop_status.py::test_absent_joins_file_declares_none` passes.
- [ ] `python3 -m pytest -m not slow tests/scripts/test_interop_status.py::test_real_documents_stage_counted_separately` passes.
- [ ] Deliberate-break → revert: change the 404 branch in `read_joins` to mark the reader unreadable → `tests/scripts/test_interop_status.py::test_absent_joins_file_declares_none` FAILS → revert.
"""

GATE_COMMANDS = tuple(
    f"python3 -m pytest -m not slow tests/scripts/test_interop_status.py::{name}"
    for name in (
        "test_counts_reference_run_joins",
        "test_red_main_counts_declared_not_passing",
        "test_missing_test_file_is_not_passing",
        "test_unreadable_reader_is_not_zero",
        "test_absent_joins_file_declares_none",
        "test_real_documents_stage_counted_separately",
    )
)


def test_issue_5672_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_5672_ACCEPTANCE_CRITERIA) == [
        Command(index, command) for index, command in enumerate(GATE_COMMANDS)
    ]


def test_issue_5672_legacy_named_test_backticks_are_gates() -> None:
    """Issue #5672 prose criteria name pytest node ids under ``Named test:``."""
    legacy = """
## Acceptance Criteria
- [ ] Named test: `tests/scripts/test_interop_status.py::test_counts_reference_run_joins` with fixtures.
"""
    assert extract_commands(legacy) == [
        Command(
            0,
            'python3 -m pytest -m "not slow" '
            "tests/scripts/test_interop_status.py::test_counts_reference_run_joins",
            "tests/scripts/test_interop_status.py::test_counts_reference_run_joins",
        )
    ]


def test_bare_node_id_without_named_test_prefix_is_not_a_gate() -> None:
    legacy = """
## Acceptance Criteria
- [ ] `tests/scripts/test_interop_status.py::test_counts_reference_run_joins` passes.
"""
    assert extract_commands(legacy) == []
