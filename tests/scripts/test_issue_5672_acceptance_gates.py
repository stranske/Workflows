"""Issue #5672 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match acceptance_gate.COMMAND_PREFIX
(``pytest …``, ``python -m pytest …``, …). Bare node-id backticks yield 0/0 gates.
Primary interop criteria name runnable pytest commands; the deliberate-break
criterion stays manual evidence.
"""

from __future__ import annotations

from pathlib import Path

from scripts.runner_lib import acceptance_gate
from scripts.runner_lib.acceptance_gate import Command, extract_commands

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
PR_ACCEPTANCE_FIXTURE = FIXTURES / "issue_5672_pr_acceptance.md"

ISSUE_5672_NAMED_TEST_ACCEPTANCE = """
## Acceptance Criteria
- [ ] Named test: `tests/scripts/test_interop_status.py::test_counts_reference_run_joins` with Manager-Mosaic declaring J1 and J2 and Deliverable-Render declaring J3 (the three declarations quoted above), every test path present and both states `SUCCESS`, asserts the first `--text` line is exactly `joins passing on real documents 0 / 0; on reference runs 3 / 3` and the exit code is 0.
- [ ] Named test: `tests/scripts/test_interop_status.py::test_red_main_counts_declared_not_passing` sets Deliverable-Render's state to `FAILURE` and asserts `on reference runs 2 / 3`.
- [ ] Named test: `tests/scripts/test_interop_status.py::test_missing_test_file_is_not_passing` makes `path_exists` false for `tests/store/test_join_mosaic_output.py` and asserts `on reference runs 2 / 3`.
- [ ] Named test: `tests/scripts/test_interop_status.py::test_unreadable_reader_is_not_zero` makes `read_joins` raise for Deliverable-Render and asserts the first line ends with `; unreadable 1 (stranske/Deliverable-Render)`, the reader's line contains `UNREADABLE`, `--json` lists it under `unreadable`, and the exit code is 2.
- [ ] Named test: `tests/scripts/test_interop_status.py::test_absent_joins_file_declares_none` makes `read_joins` report HTTP 404 for one reader and asserts its line reads `declares no joins`, it is not listed as unreadable, and the exit code is 0.
- [ ] Named test: `tests/scripts/test_interop_status.py::test_real_documents_stage_counted_separately` adds a join at stage `real_documents` and asserts `joins passing on real documents 1 / 1`.
- [ ] Deliberate-break → revert: change the 404 branch in `read_joins` to mark the reader unreadable → `tests/scripts/test_interop_status.py::test_absent_joins_file_declares_none` FAILS → revert.
"""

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


def test_issue_5672_pr_body_named_test_prose_extracts_six_gates() -> None:
    """Issue body keeps behavioral prose; keepalive must still see six runnable gates."""
    commands = extract_commands(ISSUE_5672_NAMED_TEST_ACCEPTANCE)
    assert len(commands) == 6
    assert [command.command for command in commands] == [
        'python3 -m pytest -m "not slow" ' + node
        for node in (
            f"tests/scripts/test_interop_status.py::{name}"
            for name in (
                "test_counts_reference_run_joins",
                "test_red_main_counts_declared_not_passing",
                "test_missing_test_file_is_not_passing",
                "test_unreadable_reader_is_not_zero",
                "test_absent_joins_file_declares_none",
                "test_real_documents_stage_counted_separately",
            )
        )
    ]


def test_issue_5672_named_test_gates_pass() -> None:
    """Named-test acceptance criteria for #5672 are green on this branch."""
    commands = extract_commands(ISSUE_5672_NAMED_TEST_ACCEPTANCE)
    results = acceptance_gate.run(commands, ".")
    assert [result.exit_code for result in results] == [0] * 6


def test_issue_5672_pr_appendix_fixture_extracts_six_gates() -> None:
    """PR appendix acceptance block must yield six deterministic gates (not 0/0)."""
    markdown = PR_ACCEPTANCE_FIXTURE.read_text(encoding="utf-8")
    commands = extract_commands(markdown)
    assert len(commands) == 6
    results = acceptance_gate.run(commands, ".")
    assert [result.exit_code for result in results] == [0] * 6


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
