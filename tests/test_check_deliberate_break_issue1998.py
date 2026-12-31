"""Test deliberate-break parsing for issue #1998 (contract-related changes)."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest


@pytest.fixture(params=["", "templates/consumer-repo/"], ids=["root", "template"])
def helper(request):
    root = Path(__file__).resolve().parents[1]
    return runpy.run_path(str(root / request.param / "scripts/check_deliberate_break.py"))


def test_issue1998_fallback_marker_targets_contract_and_named_test(helper) -> None:
    """Verify fallback marker correctly targets contract .md file, not test file."""
    body = (
        "## Acceptance Criteria\n"
        "- [ ] Named test: "
        "`tests/test_product_contract.py::test_every_contract_function_names_an_existing_command` "
        "reads `docs/PRODUCT_CONTRACT.md` and asserts that each function names a module "
        "that exists in `src` and an expected result.\n"
        "- [ ] Deliberate-break: rename one command in the contract to a missing "
        "module, confirm that named test FAILS, then revert.\n"
    )
    spec = helper["parse_deliberate_break_spec"](body)

    assert spec is not None
    assert (
        spec.test_id
        == "tests/test_product_contract.py::test_every_contract_function_names_an_existing_command"
    )
    assert spec.test_file == "tests/test_product_contract.py"
    assert spec.break_file == "docs/PRODUCT_CONTRACT.md"
    assert spec.command == (
        sys.executable,
        "-m",
        "pytest",
        "tests/test_product_contract.py::test_every_contract_function_names_an_existing_command",
        "-o",
        "addopts=",
        "-v",
    )


def test_issue1998_named_test_parsing(helper) -> None:
    """Verify named test parsing extracts correct file and test name."""
    body = (
        "## Acceptance Criteria\n"
        "- [ ] Named test: `tests/test_product_contract.py::test_contract_rows_name_existing_files` "
        "verifies all contract rows name existing files.\n"
        "- [ ] Deliberate-break: modify `docs/PRODUCT_CONTRACT.md` to reference a "
        "non-existent file, confirm that named test FAILS, then revert.\n"
    )
    spec = helper["parse_deliberate_break_spec"](body)

    assert spec is not None
    assert spec.test_id == "tests/test_product_contract.py::test_contract_rows_name_existing_files"
    assert spec.test_file == "tests/test_product_contract.py"
    assert spec.break_file == "docs/PRODUCT_CONTRACT.md"
    assert spec.command == (
        sys.executable,
        "-m",
        "pytest",
        "tests/test_product_contract.py::test_contract_rows_name_existing_files",
        "-o",
        "addopts=",
        "-v",
    )
