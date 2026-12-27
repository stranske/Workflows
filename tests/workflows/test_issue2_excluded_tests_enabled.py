from __future__ import annotations

import ast
import fnmatch
import importlib
import json
import os
import re
import shlex
import subprocess
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]

HISTORIC_EXCLUDED_WORKFLOW_PATHS = (
    "tests/workflows/test_autofix_full_pipeline.py",
    "tests/workflows/test_autofix_pipeline.py",
    "tests/workflows/test_autofix_pipeline_diverse.py",
    "tests/workflows/test_autofix_pipeline_live_docs.py",
    "tests/workflows/test_autofix_pipeline_tools.py",
    "tests/workflows/test_autofix_pr_comment.py",
    "tests/workflows/test_autofix_probe_module.py",
    "tests/workflows/test_autofix_repo_regressions.py",
    "tests/workflows/test_autofix_samples.py",
    "tests/workflows/test_chatgpt_topics_parser.py",
)


def _script_imports_from(source: str) -> set[str]:
    imports: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names if alias.name.startswith("scripts."))
        elif isinstance(node, ast.ImportFrom):
            if node.module == "scripts":
                imports.update(f"scripts.{alias.name}" for alias in node.names)
            elif node.module and node.module.startswith("scripts."):
                imports.add(node.module)
    return imports


def _ruff_pattern_matches_path(pattern: str, relative_path: str) -> bool:
    normalized_pattern = pattern.rstrip("/")
    normalized_path = relative_path.rstrip("/")
    path_parts = Path(normalized_path).parts

    return (
        normalized_pattern == normalized_path
        or normalized_path.startswith(f"{normalized_pattern}/")
        or fnmatch.fnmatchcase(normalized_path, normalized_pattern)
        or Path(normalized_path).match(normalized_pattern)
        or (
            "/" not in normalized_pattern
            and fnmatch.fnmatchcase(path_parts[-1], normalized_pattern)
        )
    )


def test_issue2_excluded_autofix_tests_only_depend_on_local_scripts() -> None:
    contract = json.loads(
        (ROOT / "tests/workflows/fixtures/issue2_autofix_import_contract.json").read_text(
            encoding="utf-8"
        )
    )
    excluded_test_files = tuple(contract["import_contract_test_files"])
    expected_imports = set(contract["expected_script_imports"])

    observed_imports: set[str] = set()
    for relative_path in excluded_test_files:
        text = (ROOT / relative_path).read_text(encoding="utf-8")
        observed_imports.update(_script_imports_from(text))

    assert observed_imports == expected_imports


def test_issue2_historic_excluded_set_matches_contract() -> None:
    contract = json.loads(
        (ROOT / "tests/workflows/fixtures/issue2_autofix_import_contract.json").read_text(
            encoding="utf-8"
        )
    )
    assert tuple(contract["historically_excluded_test_files"]) == HISTORIC_EXCLUDED_WORKFLOW_PATHS


def test_issue2_historic_excluded_files_remain_pytest_discoverable() -> None:
    contract = json.loads(
        (ROOT / "tests/workflows/fixtures/issue2_autofix_import_contract.json").read_text(
            encoding="utf-8"
        )
    )
    for relative_path in contract["import_contract_test_files"]:
        path = ROOT / relative_path
        assert path.is_file()
        assert path.suffix == ".py"
        assert path.name.startswith("test_")
        assert path.parent in {ROOT / "tests/workflows", ROOT / "tests/scripts"}


def test_issue2_autofix_stub_modules_are_importable() -> None:
    expected_modules = (
        "scripts.fix_cosmetic_aggregate",
        "scripts.mypy_return_autofix",
        "scripts.update_autofix_expectations",
    )

    for module_name in expected_modules:
        module = importlib.import_module(module_name)
        assert callable(module.main)


def test_issue2_workflow_tests_are_not_excluded_from_ruff() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    ruff_config = config["tool"]["ruff"]
    ruff_excludes = [
        str(path).rstrip("/")
        for key in ("exclude", "extend-exclude")
        for path in ruff_config.get(key, [])
    ]
    assert not any(
        path == "tests/workflows" or path.startswith("tests/workflows/") for path in ruff_excludes
    )
    assert not any(
        _ruff_pattern_matches_path(pattern, historic_path)
        for pattern in ruff_excludes
        for historic_path in HISTORIC_EXCLUDED_WORKFLOW_PATHS
    )


def test_issue2_selftest_ci_runs_all_workflow_tests() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/selftest-ci.yml").read_text())
    gate = yaml.safe_load((ROOT / ".github/workflows/pr-00-gate.yml").read_text())
    canonical = workflow["jobs"]["python-ci"]
    assert canonical["uses"] == "./.github/workflows/reusable-10-ci-python.yml"
    assert "github.event_name != 'pull_request'" in canonical["if"]
    assert (
        """needs.classify.outputs.guide_only == 'true' && '["3.14"]' || '["3.13", "3.14"]'"""
        in canonical["with"]["python-versions"]
    )
    guides = workflow["jobs"]["guide-python"]
    assert guides["uses"] == canonical["uses"]
    assert guides["with"]["python-versions"] == '["3.13"]'
    assert guides["with"]["coverage"] is False
    assert "tests/docs/test_workflow_source_docs.py" in guides["with"]["pytest_args"]
    routing = workflow["jobs"]["classify"]
    probe = next(step for step in routing["steps"] if step.get("id") == "guide_scope")
    assert probe["continue-on-error"] is True
    assert "steps.guide_scope.outcome == 'success'" in routing["outputs"]["guide_only"]
    assert "'conservative-full:'" in routing["outputs"]["is_docs_only"]
    assert gate["jobs"]["python-ci"]["with"]["python-versions"] == '["3.13", "3.14", "3.15"]'
    for job in (canonical, gate["jobs"]["python-ci"]):
        assert job["with"]["pytest-workers"] == "4"
        assert job["with"]["coverage-min"] == "70"
        # Gate splits the verifier grammar suites into python-ci-grammar; together the
        # two calls discover the full suite (tests/workflows/test_ci_gate_budget.py).
        grammar = shlex.split(gate["jobs"]["python-ci-grammar"]["with"]["pytest_args"])[4:]
        expected_args = (
            ["-n", "auto", "--dist", "load", *(f"--ignore={path}" for path in grammar)]
            if job is gate["jobs"]["python-ci"]
            else []
        )
        assert (
            shlex.split(job["with"].get("pytest_args", "")) == expected_args
        ), "Canonical CI must discover the full suite; only scheduling/timing flags are allowed"
    # Every non-doc PR formerly protected by Selftest still reaches canonical Gate.
    assert "is_python_code" not in gate["jobs"]["python-ci"]["if"]
    assert "doc_only" in gate["jobs"]["python-ci"]["if"]
    summarize = next(
        step for step in gate["jobs"]["summary"]["steps"] if step.get("name") == "Summarize results"
    )
    assert re.sub(r"\s+", "", summarize["env"]["PYTHON_REQUIRED"]) == re.sub(
        r"\s+", "", gate["jobs"]["python-ci"]["if"]
    )
    reusable = yaml.safe_load((ROOT / ".github/workflows/reusable-10-ci-python.yml").read_text())
    run = next(
        step["run"]
        for step in reusable["jobs"]["tests"]["steps"]
        if step.get("name") == "Pytest (unit tests with coverage)"
    )
    assert 'pytest -p ci_test_growth "${args[@]}"' in run
    assert not re.search(r"--ignore(?:-glob)?(?:=|\s+)tests/workflows/?(?:\s|$)", run)
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert "tests" in config["tool"]["pytest"]["ini_options"]["testpaths"]
    compatibility = workflow["jobs"]["autofix-compatibility"]
    assert compatibility["strategy"]["matrix"]["python"] == ["3.13", "3.14"]
    assert "max-parallel" not in compatibility["strategy"]
    run = next(
        step["run"] for step in compatibility["steps"] if step.get("name") == "Run Python tests"
    )
    for filename in (
        "test_autofix_pipeline.py",
        "test_update_versions_from_pypi.py",
    ):
        assert filename in run
    assert "-m 'slow and not quarantine' -n 4 --dist=loadgroup" in run
    assert workflow["jobs"]["test-python"]["name"] == "Python Tests"


@pytest.mark.parametrize(
    "event,qualification,summary_runs",
    [
        ("push", False, True),
        ("pull_request", False, True),
        ("workflow_dispatch", False, True),
        ("workflow_dispatch", True, False),
        ("push", True, True),
        ("pull_request", True, True),
    ],
)
def test_selftest_python_summary_skips_only_qualification_dispatch(
    event, qualification, summary_runs
):
    workflow = yaml.safe_load((ROOT / ".github/workflows/selftest-ci.yml").read_text())
    triggers = workflow.get("on") or workflow[True]
    dispatch_input = triggers["workflow_dispatch"]["inputs"]["stage4_qualification"]
    assert dispatch_input["type"] == "boolean"
    assert dispatch_input["default"] is False

    condition = workflow["jobs"]["test-python"]["if"]
    # Summary must still run after a failed dependency on ordinary events.
    assert "always()" in condition
    expression = condition.removeprefix("${{").removesuffix("}}")
    expression = (
        expression.replace("always()", "True")
        .replace("github.event_name != 'workflow_dispatch'", repr(event != "workflow_dispatch"))
        .replace("!inputs.stage4_qualification", repr(not qualification))
        .replace("&&", " and ")
        .replace("||", " or ")
        .strip()
    )
    assert re.fullmatch(r"(?:True|False|and|or|[()\s])+", expression)
    assert eval(expression, {"__builtins__": {}}) is summary_runs  # noqa: S307


@pytest.mark.parametrize(
    "event,docs,canonical,compatibility,classify,success",
    [
        ("pull_request", "false", "skipped", "success", "success", True),
        ("push", "false", "success", "success", "success", True),
        ("pull_request", "true", "skipped", "skipped", "success", True),
        ("workflow_dispatch", "true", "success", "success", "success", True),
        ("workflow_dispatch", "false", "skipped", "success", "success", False),
        ("workflow_dispatch", "true", "success", "failure", "success", False),
        ("push", "false", "failure", "success", "success", False),
        ("pull_request", "false", "skipped", "cancelled", "success", False),
        ("pull_request", "true", "skipped", "skipped", "failure", False),
    ],
)
def test_selftest_python_check_requires_applicable_results(
    event, docs, canonical, compatibility, classify, success
):
    result = _selftest_python_check(event, docs, canonical, compatibility, classify)
    assert (result.returncode == 0) is success, result.stderr


@pytest.mark.parametrize(
    "guide_result,success",
    [("success", True), ("failure", False), ("cancelled", False), ("skipped", False)],
)
def test_selftest_python_check_requires_guide_results(guide_result, success):
    result = _selftest_python_check(
        "push", "false", "success", "success", "success", guide_only="true", guides=guide_result
    )
    assert (result.returncode == 0) is success, result.stderr


@pytest.mark.parametrize(
    "release_scope,prior_full_ci,canonical,success",
    [
        ("release-only", "true", "skipped", True),
        ("release-only", "true", "failure", False),
        ("release-only", "false", "skipped", False),
        ("release-only", "false", "success", True),
        ("invalid", "false", "success", False),
    ],
)
def test_selftest_release_requires_predecessor_or_own_coverage(
    release_scope, prior_full_ci, canonical, success
):
    result = _selftest_python_check(
        "push",
        "false",
        canonical,
        "success",
        "success",
        release_scope=release_scope,
        prior_full_ci=prior_full_ci,
    )
    assert (result.returncode == 0) is success, result.stdout
    if release_scope == "invalid":
        assert "Release manifest and changelog" in result.stdout


def _selftest_python_check(
    event,
    docs,
    canonical,
    compatibility,
    classify,
    *,
    guide_only="false",
    guides="skipped",
    release_scope="full",
    prior_full_ci="false",
):
    workflow = yaml.safe_load((ROOT / ".github/workflows/selftest-ci.yml").read_text())
    script = workflow["jobs"]["test-python"]["steps"][0]["run"]
    return subprocess.run(
        ["bash", "-e", "-c", script],
        env={
            **os.environ,
            "CLASSIFY": classify,
            "DOCS_ONLY": docs,
            "CANONICAL": canonical,
            "RELEASE_SCOPE": release_scope,
            "PRIOR_FULL_CI": prior_full_ci,
            "COMPATIBILITY": compatibility,
            "GUIDE_ONLY": guide_only,
            "GUIDES": guides,
            "EVENT_NAME": event,
        },
        capture_output=True,
        text=True,
    )
