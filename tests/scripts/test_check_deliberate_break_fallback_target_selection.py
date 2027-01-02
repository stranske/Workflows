"""Fallback proof metadata must select an implementation file, not an empty token."""

import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

# ``test_issue_6521_named_test_id_revert_fails_ac2_named_tests`` used to rewrite the
# repo ``check_deliberate_break.py`` copies on disk; under pytest-xdist that raced
# other workers that load the same paths via ``runpy.run_path``.
pytestmark = pytest.mark.xdist_group("issue-6521-deliberate-break")

REPO = Path(__file__).resolve().parents[2]
_MAIN_SCRIPT = REPO / "scripts/check_deliberate_break.py"
_TEMPLATE_SCRIPT = REPO / "templates/consumer-repo/scripts/check_deliberate_break.py"
_ISSUE_6521_MERGE_BASE_PARENT = (
    "eaffa41287b95855f85d0311a4727cbb413ae7b5:scripts/check_deliberate_break.py"
)
_AC2_BREAK_NAMED_TESTS = (
    "tests/scripts/test_check_deliberate_break_fallback_target_selection.py::"
    "test_ignore_extras_deliberate_break_selects_pa_core_config",
    "tests/scripts/test_check_deliberate_break_fallback_target_selection.py::"
    "test_root_and_template_parse_ignore_extras_fixture_consistently",
)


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
        "-v",
    )


def test_whitespace_only_fallback_test_name_yields_no_spec(helper):
    body = (
        "## Acceptance Criteria\n"
        "- [ ] Named test: `tests/test_proof.py` with `   `.\n"
        "- [ ] Deliberate-break: revert `src/policy.py`.\n"
    )
    assert helper["parse_deliberate_break_spec"](body) is None
    # The same prose with a real name parses, so only the blank name causes the rejection.
    named = helper["parse_deliberate_break_spec"](body.replace("`   `", "`test_policy`"))
    assert named is not None
    assert named.test_id == "tests/test_proof.py::test_policy"


_PAEM_IGNORE_EXTRAS_BODY = """\
## Scope

Mutation target: `pa_core/config.py:42` for pydantic `model_config`.

## Acceptance Criteria

- [ ] Named test: `tests/pa_core/test_config.py::test_model_config_ignore_extras`.
- [ ] Deliberate-break: ignore extras in pydantic model_config.
"""


def test_named_test_function_token_wins_over_with_decoy(helper) -> None:
    """``named_test_id`` must return a bare ``test_*`` token before the with-clause parser."""
    extract = helper["_extract_fallback_test_name"]
    assert (
        extract("Named test: `test_primary` with `test_secondary`.") == "test_primary"
    ), "first named-test backtick must win over a later with-clause decoy"


_SPLIT_FILE_NAMED_TEST_BODY = """\
## Acceptance Criteria

- [ ] Named test: `test_only` with `tests/foo/test_bar.py`.
- [ ] Deliberate-break: revert `src/widget.py`.
"""


def test_bare_named_test_token_pairs_separate_file_backtick(helper) -> None:
    """``named_test_id`` must pair a leading ``test_*`` token with a later test-file backtick."""

    spec = helper["parse_deliberate_break_spec"](_SPLIT_FILE_NAMED_TEST_BODY)
    assert spec is not None
    assert spec.test_id == "tests/foo/test_bar.py::test_only"
    assert spec.test_file == "tests/foo/test_bar.py"
    assert spec.break_file == "src/widget.py"
    # Pre-#6521 pairing used the file backtick as both file and function name.
    assert spec.test_id != "tests/foo/test_bar.py::tests/foo/test_bar.py"


def test_bare_parametrized_named_test_token_keeps_double_colon(helper) -> None:
    body = (
        "## Acceptance Criteria\n"
        "- [ ] Named test: `test_edge[left::right]` in `tests/test_app.py`.\n"
        "- [ ] Deliberate-break: revert `src/widget.py`.\n"
    )
    spec = helper["parse_deliberate_break_spec"](body)
    assert spec is not None
    assert spec.test_id == "tests/test_app.py::test_edge[left::right]"


def test_ignore_extras_deliberate_break_selects_pa_core_config(helper) -> None:
    """Regression guard for #6521 named_test_id parsing and PAEM ignore-extras prose."""

    extract = helper["_extract_fallback_test_name"]
    assert extract("Named test: `custom.py::test_edge[case]`.") == "test_edge[case]"
    assert (
        extract("Named test: `test_primary` with `test_secondary`.") == "test_primary"
    ), "named_test_id must beat a later with-clause decoy when pairing tests"

    split_spec = helper["parse_deliberate_break_spec"](_SPLIT_FILE_NAMED_TEST_BODY)
    assert split_spec is not None
    assert split_spec.test_id == "tests/foo/test_bar.py::test_only"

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
        == "pa_core/config.py"
    )


def test_fallback_prefers_non_test_python_implementation_over_named_test_node(helper) -> None:
    """When break_line omits a path, select the non-test Python file from markdown."""
    body = (
        "## Why\n"
        "In `stranske/Example-Repo` on `orch/issue-99`, update `pkg/validator.py:42` "
        "(see `docs/notes.md` and `pkg/`).\n\n"
        "## Acceptance Criteria\n"
        "- [ ] Named test: `tests/pkg/test_validator.py::test_rejects_unknown_fields`.\n"
        "- [ ] Deliberate-break: relax field validation and confirm the named test fails.\n"
    )
    spec = helper["parse_deliberate_break_spec"](body)
    assert spec is not None
    assert spec.test_file == "tests/pkg/test_validator.py"
    assert spec.test_id == "tests/pkg/test_validator.py::test_rejects_unknown_fields"
    assert spec.break_file == "pkg/validator.py"
    assert spec.break_file != spec.test_file


def test_fallback_skips_test_paths_before_implementation_and_keeps_test_named_scripts(
    helper,
) -> None:
    """Skip test files cited earlier in markdown without skipping scripts containing 'test'."""
    body = (
        "## Scope\n"
        "Updated `tests/unit/test_helper.py`, `conftest.py`, `pkg/foo_test.py`, and "
        "`scripts/check_test_reversal.py:15`.\n\n"
        "## Acceptance Criteria\n"
        "- [ ] Named test: `tests/scripts/test_check_test_reversal.py::test_detects_reversal`.\n"
        "- [ ] Deliberate-break: disable the assertion check and confirm the named test fails.\n"
    )
    spec = helper["parse_deliberate_break_spec"](body)
    assert spec is not None
    assert spec.test_file == "tests/scripts/test_check_test_reversal.py"
    assert spec.break_file == "scripts/check_test_reversal.py"


def test_fallback_preserves_workflow_yaml_contract_and_text_mutation_precedence(helper) -> None:
    """Existing workflow, YAML, contract, and text_mutation precedence remains intact."""
    workflow_body = (
        "## Scope\n"
        "Touches `pkg/helper.py` and `.github/workflows/ci.yml`.\n\n"
        "## Acceptance Criteria\n"
        "- [ ] Named test: `tests/test_ci.py::test_workflow_step`.\n"
        "- [ ] Deliberate-break: remove the step and confirm the named test fails.\n"
    )
    workflow_spec = helper["parse_deliberate_break_spec"](workflow_body)
    assert workflow_spec is not None
    assert workflow_spec.break_file == ".github/workflows/ci.yml"

    yaml_body = (
        "## Scope\n"
        "Touches `pkg/helper.py` and `config/policy.yaml`.\n\n"
        "## Acceptance Criteria\n"
        "- [ ] Named test: `tests/test_policy.py::test_policy_rule`.\n"
        "- [ ] Deliberate-break: drop the policy rule and confirm the named test fails.\n"
    )
    yaml_spec = helper["parse_deliberate_break_spec"](yaml_body)
    assert yaml_spec is not None
    assert yaml_spec.break_file == "config/policy.yaml"

    contract_body = (
        "## Scope\n"
        "References `pkg/helper.py`.\n\n"
        "## Acceptance Criteria\n"
        "- [ ] Named test: `tests/test_contract.py::test_contract_commands` reads "
        "`docs/PRODUCT_CONTRACT.md`.\n"
        "- [ ] Deliberate-break: rename one command in the contract and confirm it fails.\n"
    )
    contract_spec = helper["parse_deliberate_break_spec"](contract_body)
    assert contract_spec is not None
    assert contract_spec.break_file == "docs/PRODUCT_CONTRACT.md"

    text_mutation_body = (
        "## Scope\n"
        "Uses `scripts/other.py` and `src/pkg/store/metric_facts.py:224-235`.\n\n"
        "## Acceptance Criteria\n"
        "- [ ] Named test: `tests/store/test_metric_facts.py::test_basis`.\n"
        "- [ ] Deliberate-break: drop `return_basis` from the text "
        "and confirm `test_basis` fails.\n"
    )
    text_mutation_spec = helper["parse_deliberate_break_spec"](text_mutation_body)
    assert text_mutation_spec is not None
    assert text_mutation_spec.break_file == "src/pkg/store/metric_facts.py"


@pytest.mark.parametrize(
    "source_reference",
    [
        pytest.param("The change is scoped to the helper.", id="no-src-reference"),
        pytest.param("An example uses `/workspace/metric_facts.py:42`.", id="absolute-path"),
        pytest.param("A prose label refers to `src/metric facts.py:42`.", id="prose-label"),
        pytest.param("See `src/metric_facts.py: line 42`.", id="prose-line-reference"),
        pytest.param("An example uses `src/../metric_facts.py:42`.", id="parent-path"),
        pytest.param(r"An example uses `src/pkg\..\metric_facts.py:42`.", id="backslash-parent"),
    ],
)
def test_text_mutation_falls_back_to_script_outside_src(helper, source_reference: str) -> None:
    body = (
        "## Tasks\n"
        f"- {source_reference}\n"
        "- Update `scripts/check_deliberate_break.py`.\n\n"
        "## Acceptance Criteria\n"
        "- Named test: `tests/test_helper.py::test_selected_source`.\n"
        "- Deliberate-break: drop `selected_source` from the text "
        "and confirm `test_selected_source` fails.\n"
    )
    spec = helper["parse_deliberate_break_spec"](body)
    assert spec is not None
    assert spec.test_id == "tests/test_helper.py::test_selected_source"
    assert spec.break_file == "scripts/check_deliberate_break.py"


@pytest.mark.parametrize(
    ("source_references", "expected"),
    [
        pytest.param(
            "`src/communication.py` and `src/metric_facts.py:42`",
            "src/metric_facts.py",
            id="metric-preferred",
        ),
        pytest.param(
            "`src/communication.py` and ` src/metric_facts.py:42 `",
            "src/metric_facts.py",
            id="padded-metric-preferred",
        ),
        pytest.param(
            "` src/communication.py:42-44 `",
            "src/communication.py",
            id="padded-python-beats-yaml",
        ),
        pytest.param(
            "`src/metric_facts.py: line 42` and `src/communication.py`",
            "src/communication.py",
            id="skip-prose-line-reference",
        ),
        pytest.param(
            "`src/metric_facts.yaml:42` and `src/communication.py`",
            "src/communication.py",
            id="skip-non-python-source",
        ),
        pytest.param(
            "`src/communication.py` and `src/summary.py`",
            "src/communication.py",
            id="first-source-wins",
        ),
    ],
)
def test_text_mutation_selects_source_path_over_yaml_fallback(
    helper, source_references: str, expected: str
) -> None:
    body = (
        "## Tasks\n"
        "- Configure the fields in `config/fields.yaml`.\n"
        f"- Build the text in {source_references}.\n\n"
        "## Acceptance Criteria\n"
        "- Named test: `tests/test_helper.py::test_selected_source`.\n"
        "- Deliberate-break: drop `selected_source` from the text "
        "and confirm `test_selected_source` fails.\n"
    )
    spec = helper["parse_deliberate_break_spec"](body)
    assert spec is not None
    assert spec.break_file == expected


def test_check_deliberate_break_script_is_standalone_mypy_clean(tmp_path: Path) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "mypy",
            "--config-file=",
            "--strict",
            "--cache-dir",
            str(tmp_path / "mypy-cache"),
            "scripts/check_deliberate_break.py",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


_PARAMETRIZED_NAMED_TEST_BODY = """\
## Acceptance Criteria

- [ ] Named test: `tests/pa_core/test_config.py::test_model_config[extra-key]`.
- [ ] Deliberate-break: revert `pa_core/config.py`.
"""


def test_named_test_prose_prefers_parametrized_node_over_later_with_clause(helper) -> None:
    """Bracketed node ids need the named-test regex; ``with `test_*` `` must not override."""
    body = (
        "## Acceptance Criteria\n"
        "- [ ] Named test: `tests/unit/test_proof.py::test_case[param]` "
        "with `test_decoy`.\n"
        "- [ ] Deliberate-break: revert `src/widget.py`.\n"
    )
    spec = helper["parse_deliberate_break_spec"](body)
    assert spec is not None
    assert spec.test_id == "tests/unit/test_proof.py::test_case[param]"
    assert spec.test_file == "tests/unit/test_proof.py"
    assert spec.break_file == "src/widget.py"


def test_parametrized_named_test_parses_in_root_and_template_copies() -> None:
    """Bracketed pytest node ids are only reachable via the named-test regex path."""
    root = Path(__file__).resolve().parents[2]
    for rel in ("", "templates/consumer-repo/"):
        helper = runpy.run_path(str(root / rel / "scripts/check_deliberate_break.py"))
        spec = helper["parse_deliberate_break_spec"](_PARAMETRIZED_NAMED_TEST_BODY)
        assert spec is not None
        assert spec.test_id == "tests/pa_core/test_config.py::test_model_config[extra-key]"
        assert spec.break_file == "pa_core/config.py"


_KEEPALIVE_HOLLOW_TASK_BODY = """\
## Acceptance Criteria

<!-- auto-status-summary:start -->
- [ ] test_file_match = re.search(r"`([^`]*(?:test|tests)[^`]*\\.py)`", named_line)
<!-- auto-status-summary:end -->
- [ ] Named test: `tests/scripts/test_check_deliberate_break_fallback_target_selection.py::test_ignore_extras_deliberate_break_selects_pa_core_config`.
- [ ] Deliberate-break: revert `scripts/check_deliberate_break.py`; confirm the named test fails.
"""


def test_root_and_template_parse_ignore_extras_fixture_consistently() -> None:
    root = Path(__file__).resolve().parents[2]
    main_helper = runpy.run_path(str(root / "scripts/check_deliberate_break.py"))
    template_helper = runpy.run_path(
        str(root / "templates/consumer-repo/scripts/check_deliberate_break.py")
    )
    for name in ("parse_deliberate_break_spec", "_infer_break_file"):
        assert callable(main_helper.get(name))
        assert callable(template_helper.get(name))

    for label, helper in (("main", main_helper), ("template", template_helper)):
        hollow_spec = helper["parse_deliberate_break_spec"](_KEEPALIVE_HOLLOW_TASK_BODY)
        assert hollow_spec is None, (
            f"{label} must not pair keepalive task regex checklists with runtime-ac prose "
            "after the auto-status summary"
        )
        extract = helper["_extract_fallback_test_name"]
        assert (
            extract("Named test: `custom.py::test_edge[case]`.") == "test_edge[case]"
        ), f"{label} must parse bracketed node ids after Named test: via named_test_id"
        split_spec = helper["parse_deliberate_break_spec"](_SPLIT_FILE_NAMED_TEST_BODY)
        assert split_spec is not None, f"{label} must parse split file/test named-test prose"
        assert split_spec.test_id == "tests/foo/test_bar.py::test_only", label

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
    split_main = main_helper["parse_deliberate_break_spec"](_SPLIT_FILE_NAMED_TEST_BODY)
    split_template = template_helper["parse_deliberate_break_spec"](_SPLIT_FILE_NAMED_TEST_BODY)
    assert split_main is not None and split_template is not None
    assert split_main.test_id == split_template.test_id == "tests/foo/test_bar.py::test_only"


def _issue_6521_deliberate_break_sandbox(tmp_path: Path, pre_change: str) -> Path:
    sandbox = tmp_path / "issue-6521-deliberate-break"
    for rel in (
        "scripts",
        "templates/consumer-repo/scripts",
        "tests/scripts",
    ):
        (sandbox / rel).mkdir(parents=True, exist_ok=True)
    (sandbox / "scripts/check_deliberate_break.py").write_text(pre_change, encoding="utf-8")
    (sandbox / "templates/consumer-repo/scripts/check_deliberate_break.py").write_text(
        pre_change,
        encoding="utf-8",
    )
    shutil.copy2(
        Path(__file__),
        sandbox / "tests/scripts/test_check_deliberate_break_fallback_target_selection.py",
    )
    return sandbox


def test_issue_6521_named_test_id_revert_fails_ac2_named_tests(tmp_path: Path) -> None:
    """Pre-#6521 parser must fail the AC2 named tests that guard named_test_id pairing."""

    probe = subprocess.run(
        ["git", "cat-file", "-e", _ISSUE_6521_MERGE_BASE_PARENT],
        cwd=REPO,
        capture_output=True,
        check=False,
    )
    if probe.returncode != 0:
        pytest.skip(
            f"{_ISSUE_6521_MERGE_BASE_PARENT} is not reachable in this checkout "
            "(squashed or shallow history)"
        )

    pre_change = subprocess.check_output(
        ["git", "show", _ISSUE_6521_MERGE_BASE_PARENT],
        cwd=REPO,
        text=True,
    )
    sandbox = _issue_6521_deliberate_break_sandbox(tmp_path, pre_change)
    pytest_cmd = [sys.executable, "-m", "pytest", "-q", "-o", "addopts="]
    for node_id in _AC2_BREAK_NAMED_TESTS:
        result = subprocess.run(
            [*pytest_cmd, node_id],
            cwd=sandbox,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode != 0, result.stdout + result.stderr

    for node_id in _AC2_BREAK_NAMED_TESTS:
        ok = subprocess.run(
            [*pytest_cmd, node_id],
            cwd=REPO,
            check=False,
        )
        assert ok.returncode == 0
