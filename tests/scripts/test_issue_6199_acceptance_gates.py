"""Issue #6199 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match acceptance_gate.COMMAND_PREFIX
(``pytest …``, ``python -m pytest …``, …). Bare node-id backticks yield 0/0 gates.
"""

from __future__ import annotations

import inspect
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from scripts.runner_lib import issue_6199_acceptance as acceptance
from scripts.runner_lib.acceptance_gate import Command, extract_commands

GATE_COMMANDS = (
    acceptance.WINDOW_VALUE_FAIL_GATES
    + acceptance.WINDOW_VALUE_PASS_GATES
    + (acceptance.LOCATION_GATE, acceptance.DELIBERATE_BREAK_GATE)
)


def test_issue_6199_acceptance_exposes_pytest_gates() -> None:
    expected = [Command(criterion, command) for criterion, command in enumerate(GATE_COMMANDS)]
    assert extract_commands(acceptance.ACCEPTANCE_CRITERIA_SECTION) == expected
    assert extract_commands(acceptance.PR_ACCEPTANCE_CRITERIA_SECTION) == expected


def test_issue_6199_legacy_wording_yields_no_gates() -> None:
    """Regression: prose-only node ids are not deterministic gates."""
    legacy = """
### Acceptance Criteria
- [ ] Named test: `tests/scripts/test_validate_run_contract.py::test_window_value_without_return_basis_fails`.
- [ ] Deliberate break → revert: delete the new `return_basis` check.
"""
    assert extract_commands(legacy) == []


def test_issue_6199_pr_body_patch_replaces_acceptance_section() -> None:
    legacy = """
### Tasks
- [x] Implement validator.

### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Named test: `tests/scripts/test_validate_run_contract.py::test_window_value_without_return_basis_fails`.
- [ ] Deliberate break → revert: delete the new `return_basis` check.

### Recently Attempted Tasks
- noop
"""
    patched = acceptance.pr_body_with_keepalive_gates(legacy)
    assert extract_commands(patched) == [
        Command(criterion, command) for criterion, command in enumerate(GATE_COMMANDS)
    ]
    assert "Named test:" not in patched
    assert "### Recently Attempted Tasks" in patched


def test_window_value_tests_are_implemented_in_contracts_module() -> None:
    from tests.contracts import test_validate_run_contract as contract_vrc_tests

    contracts_path = Path(inspect.getfile(contract_vrc_tests)).as_posix()
    assert contracts_path.endswith("tests/contracts/test_validate_run_contract.py")
    for name in (
        "test_window_value_without_return_basis_fails",
        "test_annualised_window_under_one_year_fails",
        "test_one_year_window_with_basis_passes",
        "test_drawdown_window_under_one_year_passes",
    ):
        assert hasattr(contract_vrc_tests, name)


@pytest.mark.parametrize("command", GATE_COMMANDS)
def test_issue_6199_canonical_gate_commands_pass_on_repository(command: str) -> None:
    completed = subprocess.run(
        [sys.executable, *shlex.split(command)[1:], "-q", "-m", "not slow"],
        check=False,
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parents[2],
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
