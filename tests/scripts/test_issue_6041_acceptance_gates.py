"""Issue #6041 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match acceptance_gate.COMMAND_PREFIX.
A bare node-id backtick yields 0/0 gates, so the regression and deliberate-break
criteria name runnable pytest commands (see Issue #4260).
"""

from __future__ import annotations

import os
import subprocess
from contextlib import nullcontext
from pathlib import Path

import pytest
from scripts.runner_lib.acceptance_gate import Command, extract_commands

from tests.langchain.followup_generator_file_lock import locked_followup_generator_module_file

REPO_ROOT = Path(__file__).resolve().parents[2]

# Gate subprocesses must not inherit CI PYTEST_ADDOPTS (xdist/loadgroup); see issue #6130.
_ISSUE_6041_GATE_ADDOPTS = "-o addopts="

ISSUE_6041_ACCEPTANCE_CRITERIA = f"""
## Acceptance Criteria
- [ ] `python -m pytest tests/langchain/test_followup_issue_generator.py::test_code_fences_do_not_change_sections_or_json -m "not slow" {_ISSUE_6041_GATE_ADDOPTS}` passes (Tasks/AC fence examples and JSON with embedded fence markers).
- [ ] `python -m pytest tests/langchain/test_followup_issue_generator.py::test_deliberate_break_removing_fence_handling_fails_named_test -m "not slow" {_ISSUE_6041_GATE_ADDOPTS}` passes (reverting fence handling fails the named regression test).
"""

REGRESSION_GATE = (
    "python -m pytest "
    "tests/langchain/test_followup_issue_generator.py::"
    f'test_code_fences_do_not_change_sections_or_json -m "not slow" {_ISSUE_6041_GATE_ADDOPTS}'
)
DELIBERATE_BREAK_GATE = (
    "python -m pytest "
    "tests/langchain/test_followup_issue_generator.py::"
    f'test_deliberate_break_removing_fence_handling_fails_named_test -m "not slow" {_ISSUE_6041_GATE_ADDOPTS}'
)

# Legacy issue wording (node-id backticks only) — keepalive cannot run these as gates.
ISSUE_6041_LEGACY_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria
- [ ] Named test: `tests/langchain/test_followup_issue_generator.py::test_code_fences_do_not_change_sections_or_json` covers the three inputs above.
- [ ] Deliberate break and revert — remove the fence handling; the named test fails; restore it and the test passes.
"""


def test_issue_6041_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6041_ACCEPTANCE_CRITERIA) == [
        Command(0, REGRESSION_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_issue_6041_legacy_acceptance_yields_no_deterministic_gates() -> None:
    """Regression: node-id-only backticks are not deterministic gates."""
    assert extract_commands(ISSUE_6041_LEGACY_ACCEPTANCE_CRITERIA) == []


@pytest.mark.xdist_group("followup-issue-generator-module-file")
def test_issue_6041_documented_gate_commands_pass() -> None:
    """Keepalive runs the same pytest commands named in ISSUE_6041_ACCEPTANCE_CRITERIA."""
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    for gate in (REGRESSION_GATE, DELIBERATE_BREAK_GATE):
        # REGRESSION_GATE loads followup_issue_generator.py from disk; take the same
        # cross-process lock used by the deliberate-break test while it rewrites that file.
        lock = (
            locked_followup_generator_module_file()
            if gate == REGRESSION_GATE
            else nullcontext()
        )
        with lock:
            completed = subprocess.run(
                gate,
                cwd=REPO_ROOT,
                shell=True,
                check=False,
                env=gate_env,
            )
        assert completed.returncode == 0, gate


@pytest.mark.xdist_group("followup-issue-generator-module-file")
def test_issue_6041_named_test_exercises_three_scope_scenarios() -> None:
    """Named regression test must cover the three fenced-parser bugs from issue #6041."""
    from tests.langchain import test_followup_issue_generator as fence_tests

    fence_tests._issue_6041_assert_tasks_heading_inside_fence_does_not_split_section()
    fence_tests._issue_6041_assert_acceptance_checkbox_inside_fence_is_ignored()
    fence_tests._issue_6041_assert_extract_json_with_fence_chars_in_string()
