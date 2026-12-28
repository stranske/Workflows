"""Fallback proof metadata must select an implementation file, not an empty token."""

import runpy
import sys
from pathlib import Path

import pytest


@pytest.fixture(params=["", "templates/consumer-repo/"], ids=["root", "template"])
def helper(request):
    root = Path(__file__).resolve().parents[2]
    return runpy.run_path(str(root / request.param / "scripts/check_deliberate_break.py"))


@pytest.mark.parametrize("kind", ["blank-target", "yaml-target"])
def test_fallback_selects_the_implementation_target(helper, kind):
    break_line = (
        "Deliberate-break: reverting `   `, then use the implementation from context."
        if kind == "blank-target"
        else "Deliberate-break: revert the implementation to its previous behavior."
    )
    body = (
        "## Scope\nImplementation: `config/policy.yaml`.\n\n"
        "## Acceptance Criteria\n"
        "- [ ] Named test: `tests/test_proof.py` with `test_policy`.\n"
        f"- [ ] {break_line}\n"
    )
    spec = helper["parse_deliberate_break_spec"](body)
    assert spec is not None
    assert spec.break_file == "config/policy.yaml"
    assert spec.test_file == "tests/test_proof.py"
    assert spec.test_id == "tests/test_proof.py::test_policy"
    assert spec.command == (
        sys.executable,
        "-m",
        "pytest",
        "tests/test_proof.py::test_policy",
        "-o",
        "addopts=",
        "-q",
    )


_PAEM_IGNORE_EXTRAS_BODY = """\
## Scope

Mutation target: `pa_core/config.py:42` for pydantic `model_config`.

## Acceptance Criteria

- [ ] Named test: `tests/pa_core/test_config.py::test_model_config_ignore_extras`.
- [ ] Deliberate-break: ignore extras in pydantic model_config.
"""


def test_ignore_extras_deliberate_break_selects_pa_core_config(helper) -> None:
    """Regression for Portable-Alpha-Extension-Model deliberate-break parsing."""
    spec = helper["parse_deliberate_break_spec"](_PAEM_IGNORE_EXTRAS_BODY)
    assert spec is not None
    assert spec.break_file == "pa_core/config.py"
    assert spec.test_file == "tests/pa_core/test_config.py"
    assert spec.test_id == "tests/pa_core/test_config.py::test_model_config_ignore_extras"

    section = helper["_acceptance_criteria"](_PAEM_IGNORE_EXTRAS_BODY)
    break_line = next(
        line
        for line in section.splitlines()
        if "deliberate-break" in line.lower() or "deliberate break" in line.lower()
    )
    named_line = next(line for line in section.splitlines() if "named test:" in line.lower())
    alt_break = break_line.replace("ignore extras", "perturb model_config", 1)
    assert (
        helper["_infer_break_file"](alt_break, named_line, _PAEM_IGNORE_EXTRAS_BODY)
        == "tests/pa_core/test_config.py"
    )


def test_root_and_template_parse_ignore_extras_fixture_consistently() -> None:
    root = Path(__file__).resolve().parents[2]
    main_helper = runpy.run_path(str(root / "scripts/check_deliberate_break.py"))
    template_helper = runpy.run_path(
        str(root / "templates/consumer-repo/scripts/check_deliberate_break.py")
    )
    for name in ("parse_deliberate_break_spec", "_infer_break_file"):
        assert callable(main_helper.get(name))
        assert callable(template_helper.get(name))

    main_spec = main_helper["parse_deliberate_break_spec"](_PAEM_IGNORE_EXTRAS_BODY)
    template_spec = template_helper["parse_deliberate_break_spec"](_PAEM_IGNORE_EXTRAS_BODY)
    assert main_spec is not None and template_spec is not None
    assert main_spec.test_id == template_spec.test_id
    assert main_spec.test_file == template_spec.test_file
    assert main_spec.break_file == template_spec.break_file
    assert main_spec.command == template_spec.command

    section = main_helper["_acceptance_criteria"](_PAEM_IGNORE_EXTRAS_BODY)
    break_line = next(
        line
        for line in section.splitlines()
        if "deliberate-break" in line.lower() or "deliberate break" in line.lower()
    )
    named_line = next(line for line in section.splitlines() if "named test:" in line.lower())
    assert (
        main_helper["_infer_break_file"](break_line, named_line, _PAEM_IGNORE_EXTRAS_BODY)
        == template_helper["_infer_break_file"](break_line, named_line, _PAEM_IGNORE_EXTRAS_BODY)
        == "pa_core/config.py"
    )
