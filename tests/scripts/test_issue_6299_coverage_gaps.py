"""Coverage gaps for issue #6299 — escaped-defect-ranked modules (lane D bundle)."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tarfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import scripts.check_deliberate_break as deliberate_break
import scripts.langchain.issue_pr_context as issue_pr_context
import scripts.langchain.pr_verifier as pr_verifier
import scripts.runner_lib.core as runner_core
import scripts.sync_test_dependencies as sync_deps
from scripts.check_deliberate_break import parse_deliberate_break_spec
from scripts.langchain.issue_pr_context import (
    ContextOptions,
    build_formatted_body_marker,
    render_correction_context,
    require_complete_correction_prompt,
    reuse_formatted_body,
    select_correction_budget,
)
from scripts.sync_test_dependencies import LockDeclarationError, _locked_nonpackage_dependencies

from tests.scripts.test_check_deliberate_break import _commit, _init_repo


def test_parse_pytest_node_from_named_line_returns_file_and_name() -> None:
    line = "Named test: `tests/pkg/test_app.py::test_widget` passes."
    assert deliberate_break._parse_pytest_node_from_named_line(line) == (
        "tests/pkg/test_app.py",
        "test_widget",
    )
    assert deliberate_break._parse_pytest_node_from_named_line("no node here") is None


def test_extract_fallback_test_name_prefers_full_node_id() -> None:
    line = "Named test: `tests/pkg/test_app.py::test_widget` with extra prose."
    assert deliberate_break._extract_fallback_test_name(line) == "test_widget"


def test_extract_fallback_test_name_unquoted_stops_at_non_identifier_tail() -> None:
    line = "Named test: run `tests/test_app.py` with test_widget and more."
    assert deliberate_break._extract_fallback_test_name(line) == "test_widget"


def test_fallback_named_test_line_returns_first_line_when_all_named_are_controls() -> None:
    section = "- Named test: `tests/a.py::test_only` passes.\n"
    break_line = "Deliberate-break: confirm `test_only` still passes."
    picked = deliberate_break._fallback_named_test_line(section, break_line)
    assert picked == section.strip()


@pytest.mark.parametrize(
    ("quoted", "expected"),
    [
        ("`tests/a.py::test_only_name`", ("tests/a.py", "test_only_name")),
        ("`broken::`", None),
        ("`::test_orphan`", None),
    ],
)
def test_parse_pytest_node_id_in_backticks_partitions(quoted: str, expected) -> None:
    assert deliberate_break._parse_pytest_node_id_in_backticks(f"see {quoted}") == expected


def test_break_line_failing_and_passing_controls() -> None:
    break_line = (
        "Confirm `test_alpha` fails and `test_beta` still passes; "
        "`test_gamma` fails when reverted."
    )
    failing = deliberate_break._break_line_failing_tests(break_line)
    assert failing == ["test_alpha", "test_gamma"]
    passing = deliberate_break._break_line_passing_controls(break_line)
    assert passing == ["test_beta"]


def test_named_line_is_passing_control_requires_passes_wording() -> None:
    controls = {"test_control"}
    assert deliberate_break._named_line_is_passing_control(
        "Named test: test_control still passes.", controls
    )
    assert not deliberate_break._named_line_is_passing_control(
        "Named test: test_control fails.", controls
    )
    assert not deliberate_break._named_line_is_passing_control(
        "Named test: test_control still passes.", set()
    )


def test_fallback_named_test_line_returns_first_when_only_passing_controls_remain() -> None:
    section = (
        "- Named test: `tests/a.py::test_only_passes` passes.\n"
        "- Named test: `tests/b.py::test_other`.\n"
    )
    break_line = "Deliberate-break: confirm `test_only_passes` still passes."
    picked = deliberate_break._fallback_named_test_line(section, break_line)
    assert "test_other" in picked


def test_infer_break_file_text_mutation_prefers_metric_facts_markdown() -> None:
    break_line = "Deliberate-break: drop `basis` from the text."
    named_line = "Named test: `tests/test_facts.py::test_metric`."
    markdown = (
        "`src/app/metric_facts.py:10-20`: build the metric.\n"
        "`src/app/other.py:1-2`: unrelated.\n"
    )
    assert deliberate_break._infer_break_file(break_line, named_line, markdown) == (
        "src/app/metric_facts.py"
    )


def test_infer_break_file_snippet_break_selects_pr_verifier_script() -> None:
    break_line = "Deliberate-break: force result.error path."
    named_line = "Named test: `tests/scripts/pr_verifier/test_x.py::test_y` for pr_verifier."
    markdown = "`scripts/langchain/pr_verifier.py:100`: snippet target."
    assert deliberate_break._infer_break_file(break_line, named_line, markdown) == (
        "scripts/langchain/pr_verifier.py"
    )


def test_fallback_marker_accepts_quoted_node_id_without_pytest_node_regex() -> None:
    body = """\
## Acceptance criteria
- Named test: run `tests/store/test_join.py::test_links` for linkage.
- Deliberate-break: break `src/store/links.py`.
"""
    spec = parse_deliberate_break_spec(body)
    assert spec is not None
    assert spec.test_id == "tests/store/test_join.py::test_links"
    assert spec.break_file == "src/store/links.py"


def test_git_show_file_returns_none_when_ref_missing(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)

    def boom(*_args, **_kwargs):
        raise subprocess.CalledProcessError(128, "git show")

    monkeypatch.setattr(deliberate_break, "_git", boom)
    assert deliberate_break._git_show_file("deadbeef", "missing.py", repo) is None


def test_test_function_checks_class_methods_and_syntax_errors() -> None:
    source = """
class TestSuite:
    def test_in_class(self):
        assert True

def test_top():
    pytest.raises(ValueError, lambda: None)
"""
    checks = deliberate_break._test_function_checks(source)
    assert checks is not None
    assert checks["TestSuite.test_in_class"] == 1
    assert checks["test_top"] == 1
    assert deliberate_break._test_function_checks("def broken(") is None


def test_is_assertion_check_recognizes_raises_forms() -> None:
    assert deliberate_break._is_assertion_check(ast.parse("assert x").body[0])
    raises_attr = ast.parse("pytest.raises(Error)").body[0].value
    raises_name = ast.parse("raises(Error)").body[0].value
    assert deliberate_break._is_assertion_check(raises_attr)
    assert deliberate_break._is_assertion_check(raises_name)
    assert not deliberate_break._is_assertion_check(ast.parse("print(1)").body[0])


def test_diff_base_falls_back_when_merge_base_unavailable(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)

    def boom(*_args, **_kwargs):
        raise subprocess.CalledProcessError(1, "git merge-base")

    monkeypatch.setattr(deliberate_break, "_git", boom)
    assert deliberate_break._diff_base("base", "head", repo) == "base"


def test_test_function_added_and_existing_checks_use_git_history(
    tmp_path: Path, monkeypatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    test_file = repo / "tests" / "test_app.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("def test_old():\n    assert True\n", encoding="utf-8")
    base = _commit(repo, "base")
    test_file.write_text(
        "def test_old():\n    assert True\n\n\ndef test_new():\n    assert False\n",
        encoding="utf-8",
    )
    _commit(repo, "add deliberate test")
    monkeypatch.chdir(repo)
    rel = "tests/test_app.py"
    assert deliberate_break._test_function_added(base, "HEAD", rel, "test_new", repo)
    assert deliberate_break._existing_tests_keep_checks(base, "HEAD", rel, repo)


def test_changed_assertions_exempts_one_for_one_assertion_swap_in_existing_test(
    tmp_path: Path, monkeypatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    test_file = repo / "tests" / "test_app.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text(
        "def test_existing():\n    assert True, 'keep'\n    assert 1 == 1, 'old'\n",
        encoding="utf-8",
    )
    base = _commit(repo, "base")
    test_file.write_text(
        "def test_existing():\n    assert True, 'keep'\n    assert 2 == 2, 'new'\n\n\n"
        "def test_deliberate():\n    assert False\n",
        encoding="utf-8",
    )
    _commit(repo, "swap expectation and add deliberate test")
    monkeypatch.chdir(repo)
    removed = deliberate_break._changed_assertions(
        base,
        "HEAD",
        "tests/test_app.py",
        repo,
        deliberate_test_name="test_deliberate",
    )
    assert removed == []


def test_render_correction_context_rejects_invalid_scope() -> None:
    with pytest.raises(ValueError, match="correction_scope_invalid"):
        render_correction_context({"schema": "wrong", "finding_text": "x", "required_tests": []})


def test_require_complete_correction_prompt_rejects_over_budget() -> None:
    options = ContextOptions(token_budget=1, model="gpt-4")
    with pytest.raises(ValueError, match="correction_scope_over_budget"):
        require_complete_correction_prompt("x" * 500, options)


def test_select_correction_budget_rejects_bad_request_sha() -> None:
    scope = {
        "request_sha256": "not-a-hash",
        "admitted_selector": {"repository": "org/repo"},
        "coding_budget": {
            "schema": "closer-correction-coding-budget/v1",
            "source": "github-actions-vars/ISSUE_PR_CONTEXT_TOKEN_BUDGET",
            "repository": "org/repo",
            "request_sha256": "a" * 64,
            "max_estimated_input_tokens": 1000,
            "native_capacity_attested": False,
        },
    }
    with pytest.raises(ValueError, match="correction_budget_provenance_missing"):
        select_correction_budget(scope, "1000")


@pytest.mark.parametrize(
    "line",
    [
        "pkg@1.0",
        "pkg==1.*",
        "pkg==1.0; python_version >= '3.10'",
        "pkg[extra]==1.0",
    ],
)
def test_locked_nonpackage_rejects_unsupported_lock_pins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, line: str
) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "requirements.lock").write_text(f"{line}\n", encoding="utf-8")
    monkeypatch.chdir(root)
    monkeypatch.setattr(sync_deps, "_config_root", lambda: root)
    with pytest.raises(LockDeclarationError, match="unsupported declaration"):
        _locked_nonpackage_dependencies()


def test_llm_provider_token_limit_detector_matches_github_models_errors() -> None:
    from tools.llm_provider import _is_token_limit_error

    err = RuntimeError("Error code: 413 - tokens_limit_reached for this request")
    assert _is_token_limit_error(err)
    assert not _is_token_limit_error(RuntimeError("generic failure"))


def test_llm_provider_supports_quality_context_when_signature_includes_it() -> None:
    from tools.llm_provider import LLMProvider

    class WithQuality(LLMProvider):
        @property
        def name(self) -> str:
            return "with-quality"

        def is_available(self) -> bool:
            return True

        def analyze_completion(self, session_output, tasks, context=None, quality_context=None):
            return None

    assert WithQuality().supports_quality_context() is True


def test_pr_verifier_requirement_evidence_merges_corrective_scope_when_binding_valid() -> None:
    from tests.scripts.test_corrective_verification_scope import context_fixture

    context, plan, inventory = context_fixture()
    duties = pr_verifier._requirement_evidence_text(plan, source_coverage=inventory)
    assert duties is not None
    assert "Additional required corrective tests" in duties
    assert "Preserve every incumbent task" in duties
    assert context  # context fixture stays wired for downstream prompt tests


def test_invoke_llm_attaches_trace_urls_when_extractor_succeeds(monkeypatch) -> None:
    client = MagicMock()
    client.invoke.return_value = MagicMock()
    monkeypatch.setattr(pr_verifier, "_prepare_capacity_client", lambda c: c)
    monkeypatch.setattr(pr_verifier, "_legacy_capacity_route", lambda _c: True)
    monkeypatch.setattr(pr_verifier, "_build_llm_config", lambda **_kw: {})
    monkeypatch.setattr(
        "tools.llm_provider.extract_trace_id",
        lambda _resp: "trace-abc",
        raising=False,
    )
    monkeypatch.setattr(
        "tools.llm_provider.derive_langsmith_trace_url",
        lambda trace_id: f"https://smith.langchain.com/trace/{trace_id}",
        raising=False,
    )
    _, trace_id, trace_url = pr_verifier._invoke_llm(client, "prompt", operation="unit_test_op")
    assert trace_id == "trace-abc"
    assert trace_url is not None and "trace-abc" in trace_url


def test_issue_pr_context_cap_sections_shrinks_when_budget_tight(monkeypatch) -> None:
    monkeypatch.setattr(issue_pr_context, "estimate_tokens", lambda text, **_kw: len(text) // 4)
    sections = [
        ("## One", "a" * 80),
        ("## Two", "b" * 80),
        ("## Three", "c" * 80),
    ]
    rendered, truncated = issue_pr_context._cap_sections(
        "meta",
        sections,
        ContextOptions(token_budget=30),
    )
    assert truncated is True
    assert rendered
    joined = issue_pr_context._join_context(["meta", *rendered])
    assert issue_pr_context.estimate_tokens(joined) <= 30


def test_fallback_named_test_line_matches_named_line_to_failing_test() -> None:
    section = (
        "- Named test: `tests/a.py::test_alpha` fails when broken.\n"
        "- Named test: `tests/a.py::test_beta` is unrelated.\n"
    )
    break_line = "Deliberate-break: confirm `test_alpha` fails and `test_gamma` still passes."
    picked = deliberate_break._fallback_named_test_line(section, break_line)
    assert "test_alpha" in picked
    assert "test_beta" not in picked


def test_fallback_marker_accepts_quoted_pytest_node_id_without_named_line_regex() -> None:
    body = """\
## Acceptance criteria
- Named test: run `tests/pkg/test_widget.py::test_orphan_node` for coverage.
- Deliberate-break: revert `src/pkg/widget.py`.
"""
    spec = parse_deliberate_break_spec(body)
    assert spec is not None
    assert spec.test_id == "tests/pkg/test_widget.py::test_orphan_node"
    assert spec.break_file == "src/pkg/widget.py"


def test_count_direct_body_assertions_ignores_nested_functions() -> None:
    source = """
def test_outer():
    assert True

    def inner():
        assert False
"""
    tree = ast.parse(source)
    outer = tree.body[0]
    assert deliberate_break._count_direct_body_assertions(outer) == 1
    assert deliberate_break._count_direct_body_assertions(tree) == 0


def test_test_function_checks_returns_empty_dict_when_source_missing() -> None:
    assert deliberate_break._test_function_checks(None) == {}


def test_ensure_prompt_rubric_appends_required_evaluation_areas() -> None:
    prompt = "Evaluate this pull request briefly."
    enriched = pr_verifier._ensure_prompt_rubric(prompt)
    assert "correctness" in enriched.lower()
    assert "testing" in enriched.lower()
    assert enriched.startswith(prompt)


def test_classify_change_type_reports_mixed_for_balanced_diff() -> None:
    diff = "\n".join(
        [
            "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml",
            "+++ b/.github/workflows/ci.yml",
            "diff --git a/src/app/handler.py b/src/app/handler.py",
            "+++ b/src/app/handler.py",
        ]
    )
    assert pr_verifier._classify_change_type(diff) == "mixed"


def test_get_chain_depth_treats_invalid_env_as_zero(monkeypatch) -> None:
    monkeypatch.setenv("CHAIN_DEPTH", "not-a-number")
    assert pr_verifier._get_chain_depth() == 0


def test_semantic_comparison_results_retains_envelope() -> None:
    envelope = {"schema": "workflows-verifier-semantic-acceptance-envelope/v1"}
    results = pr_verifier.SemanticComparisonResults([], envelope)
    assert results.semantic_acceptance == envelope


def test_latest_verifier_report_returns_last_comment_from_history_schema() -> None:
    from scripts.langchain.verifier_config import latest_verifier_report

    payload = json.dumps(
        {
            "schema": "verifier-comment-history/v1",
            "comments": ["## PR Verification\nverdict: PASS", "## PR Verification\nverdict: FAIL"],
        }
    )
    report = latest_verifier_report(payload)
    assert "verdict: FAIL" in report


def test_artifact_from_verification_text_marks_repair_pending_prose() -> None:
    from scripts.langchain.verifier_config import artifact_from_verification_text

    text = "## PR Verification\nRepair pending: schema validation retry\nverdict: CONCERNS"
    artifact = artifact_from_verification_text(text)
    assert artifact.get("repair_pending") is True
    assert artifact.get("verdict") == "CONCERNS"


def test_select_correction_budget_returns_min_of_authenticated_ceiling_and_current() -> None:
    request_sha = "a" * 64
    scope = {
        "request_sha256": request_sha,
        "admitted_selector": {"repository": "org/repo"},
        "coding_budget": {
            "schema": "closer-correction-coding-budget/v1",
            "source": "github-actions-vars/ISSUE_PR_CONTEXT_TOKEN_BUDGET",
            "repository": "org/repo",
            "request_sha256": request_sha,
            "max_estimated_input_tokens": 5000,
            "native_capacity_attested": False,
        },
    }
    assert select_correction_budget(scope, "8000") == 5000
    assert select_correction_budget(scope, "1200") == 1200


def test_build_formatted_body_marker_can_store_hash_without_embedded_body() -> None:
    body = "## Tasks\n- [ ] Do the work"
    marker = build_formatted_body_marker(
        workflows=["agents-issue-intake"],
        formatted_body=body,
        embed_body=False,
    )
    restored = reuse_formatted_body({"body": f"{body}\n\n{marker}"}, "agents-issue-intake")
    assert restored == body


def test_langchain_client_reasoning_model_detection() -> None:
    from tools import langchain_client

    assert langchain_client._is_reasoning_model("o3-mini") is True
    assert langchain_client._is_reasoning_model("gpt-6.2-sol-high") is True
    assert langchain_client._is_reasoning_model("openai/gpt-6.2-sol-high") is True
    assert langchain_client._is_reasoning_model("claude-sonnet-5-6") is False


def test_task_validator_github_models_auth_error_detection() -> None:
    from scripts.langchain.task_validator import _is_github_models_auth_error

    assert _is_github_models_auth_error(RuntimeError("HTTP 401 from models endpoint"))
    assert not _is_github_models_auth_error(RuntimeError("connection refused"))


def test_task_validator_strip_path_references_before_subjective_checks() -> None:
    from scripts.langchain.task_validator import _strip_path_references

    stripped = _strip_path_references("Polish quality/clean.py until lint passes")
    assert "clean" not in stripped
    assert "quality" not in stripped


def test_sync_main_without_project_table_advises_lock_maintenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "consumer"
    root.mkdir()
    pyproject = root / "pyproject.toml"
    pyproject.write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    monkeypatch.chdir(root)
    monkeypatch.setattr(sync_deps, "PYPROJECT_FILE", pyproject)
    monkeypatch.setattr(sync_deps, "find_missing_dependencies", lambda: {"pandas"})

    assert sync_deps.main([]) == 0
    out = capsys.readouterr().out
    assert "requirements.lock maintenance" in out


def test_extract_requirement_name_returns_none_for_whitespace_token() -> None:
    assert sync_deps._extract_requirement_name("   ") is None


def test_fallback_marker_parses_node_id_without_test_directory_segment() -> None:
    body = """\
## Acceptance Criteria
- Named test: run `lib/check.py::test_check` for coverage.
- Deliberate-break: revert `lib/check.py`.
"""
    spec = parse_deliberate_break_spec(body)
    assert spec is not None
    assert spec.test_id == "lib/check.py::test_check"
    assert spec.break_file == "lib/check.py"


def test_infer_break_file_ignores_label_like_backticks() -> None:
    break_line = "Deliberate-break: tweak `Note: internal` then revert `src/widget.py`."
    named = "Named test: `tests/test_widget.py::test_widget`."
    assert deliberate_break._infer_break_file(break_line, named, "") == "src/widget.py"


def test_infer_break_file_text_mutation_uses_first_src_path_without_metric_facts() -> None:
    break_line = "Deliberate-break: drop `basis` from the text."
    named = "Named test: `tests/test_m.py::test_m`."
    markdown = (
        "`src/app/other.py:1-2`: unrelated.\n" "`src/app/handler.py:10-20`: build the handler.\n"
    )
    assert deliberate_break._infer_break_file(break_line, named, markdown) == "src/app/other.py"


def test_infer_break_file_prefers_workflow_path_over_generic_yaml() -> None:
    break_line = "Deliberate-break: break the gate."
    named = "Named test: `tests/t.py::test_t` cites `.github/workflows/ci.yml`."
    markdown = "`config/settings.yaml`: settings."
    assert deliberate_break._infer_break_file(break_line, named, markdown) == (
        ".github/workflows/ci.yml"
    )


def test_fallback_named_test_line_returns_first_matching_failing_candidate() -> None:
    section = (
        "- Named test: `tests/a.py::test_alpha` fails when broken.\n"
        "- Named test: `tests/a.py::test_beta` also fails when broken.\n"
    )
    break_line = "Deliberate-break: confirm `test_alpha` fails and `test_beta` fails when reverted."
    picked = deliberate_break._fallback_named_test_line(section, break_line)
    assert "test_alpha" in picked


def test_extract_fallback_test_name_supports_with_backtick_and_bare_test_prefix() -> None:
    assert (
        deliberate_break._extract_fallback_test_name(
            "Named test: add `tests/t.py` with `test_widget`."
        )
        == "test_widget"
    )
    assert (
        deliberate_break._extract_fallback_test_name("Named test: exercise test `test_plain` next.")
        == "test_plain"
    )


def test_uv_module_pytest_prefix_handles_pytest_and_rejects_other_modules() -> None:
    assert deliberate_break._uv_module_pytest_prefix(
        ("uv", "run", "--frozen", "-m", "pytest", "-q")
    ) == ("uv", "run", "--frozen")
    assert deliberate_break._uv_module_pytest_prefix(("uv", "run", "-m", "pip", "install")) is None
    assert deliberate_break._uv_module_pytest_prefix(("uv", "run", "--", "pytest")) is None


def test_uv_run_pytest_prefix_skips_flags_until_pytest_operand() -> None:
    prefix = deliberate_break._uv_run_pytest_prefix(
        ("uv", "run", "--python", "3.12", "--quiet", "pytest", "-q")
    )
    assert prefix == ("uv", "run", "--python", "3.12", "--quiet")


def test_python_probe_and_drop_interactive_flags_edges() -> None:
    probe = (sys.executable, "-E", "-c", "pass")
    assert deliberate_break._python_probe_changes_import_context(probe) is True
    dropped = deliberate_break._drop_interactive_python_flags(("-iI", "-c", "x"))
    assert "i" not in dropped[0]
    assert "I" in dropped[0]


def test_removed_assertion_base_lineno_and_line_ranges_syntax_edges() -> None:
    diff = "@@ not-a-hunk @@\n-        assert lost\n"
    removed = deliberate_break._removed_assertion_base_lineno(diff)
    assert removed == [("-        assert lost", 0)]
    assert deliberate_break._test_function_line_ranges("def broken(") == {}
    assert deliberate_break._lineno_in_nested_def(3, "def broken(") is False


def test_is_top_level_or_class_member_distinguishes_nested_functions() -> None:
    source = "def outer():\n    def inner():\n        assert True\n"
    tree = ast.parse(source)
    inner = tree.body[0].body[0]
    assert deliberate_break._is_top_level_or_class_member(inner, tree) is False
    assert deliberate_break._is_top_level_or_class_member(tree.body[0], tree) is True


def test_test_function_added_rejects_empty_function_name(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    monkeypatch.chdir(repo)
    assert not deliberate_break._test_function_added("base", "HEAD", "tests/t.py", "", repo)


def test_test_function_checks_records_class_methods() -> None:
    source = """
class Cases:
    def test_in_class(self):
        assert True
"""
    checks = deliberate_break._test_function_checks(source)
    assert checks is not None
    assert checks["Cases.test_in_class"] == 1


def test_verify_spec_reports_missing_test_file(tmp_path: Path) -> None:
    spec = deliberate_break.DeliberateBreakSpec(
        "missing.py::test_x",
        "missing.py",
        "app.py",
        (sys.executable, "-c", "pass"),
    )
    result = deliberate_break.verify_spec(spec, base="base", cwd=tmp_path, enforce_tamper=False)
    assert result["reason"] == "test-file-missing"


def test_verify_spec_base_archive_timeout_and_value_error(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    test_file = repo / "tests" / "test_app.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    base = _commit(repo, "base")
    spec = deliberate_break.DeliberateBreakSpec(
        "tests/test_app.py::test_ok",
        "tests/test_app.py",
        "app.py",
        deliberate_break._pytest_command("tests/test_app.py::test_ok"),
    )

    monkeypatch.setattr(
        deliberate_break,
        "_run_with_runtime_deps",
        lambda *_a, **_k: subprocess.CompletedProcess(spec.command, 0, "ok", ""),
    )

    timeout_cmd = list(spec.command)

    def archive_timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(timeout_cmd, 9)

    monkeypatch.setattr(deliberate_break, "_archive_ref", archive_timeout)
    result = deliberate_break.verify_spec(spec, base=base, cwd=repo, enforce_tamper=False)
    assert result["reason"] == "command-timeout"

    def archive_unsafe(*_args, **_kwargs):
        raise ValueError("unsafe archive path: ../escape")

    monkeypatch.setattr(deliberate_break, "_archive_ref", archive_unsafe)
    result = deliberate_break.verify_spec(spec, base=base, cwd=repo, enforce_tamper=False)
    assert result["reason"] == "archive-extract-failed"


def test_run_merges_existing_pythonpath(tmp_path: Path, monkeypatch) -> None:
    captured: dict[str, str] = {}

    def fake_run(command, cwd, **kwargs):
        captured["env"] = kwargs["env"].get("PYTHONPATH", "")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(deliberate_break.subprocess, "run", fake_run)
    monkeypatch.setenv("PYTHONPATH", "/existing/root")
    deliberate_break._run((sys.executable, "-c", "pass"), tmp_path)
    assert str(tmp_path) in captured["env"]
    assert "/existing/root" in captured["env"]


def test_pyyaml_runtime_needs_repair_when_unsupported_or_unimportable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        deliberate_break.metadata,
        "version",
        lambda _name: "4.0.0",
    )
    assert deliberate_break._pyyaml_runtime_needs_repair() is True

    monkeypatch.setattr(
        deliberate_break.metadata,
        "version",
        lambda _name: deliberate_break.PYYAML_VERSION,
    )
    monkeypatch.setattr(
        deliberate_break,
        "import_module",
        lambda _name: (_ for _ in ()).throw(ImportError("broken yaml")),
    )
    assert deliberate_break._pyyaml_runtime_needs_repair() is True


def test_issue_pr_context_invalid_correction_scope_kinds_and_budget_ceiling() -> None:
    with pytest.raises(ValueError, match="correction_scope_invalid"):
        render_correction_context(
            {
                "schema": "closer-correction-coding-context/v1",
                "finding_text": "fix it",
                "request_sha256": "a" * 64,
                "required_tests": [{"kind": "unknown_kind"}],
            }
        )
    bad_budget_scope = {
        "request_sha256": "b" * 64,
        "admitted_selector": {"repository": "org/repo"},
        "coding_budget": {
            "schema": "closer-correction-coding-budget/v1",
            "source": "github-actions-vars/ISSUE_PR_CONTEXT_TOKEN_BUDGET",
            "repository": "org/repo",
            "request_sha256": "b" * 64,
            "max_estimated_input_tokens": 1000,
            "native_capacity_attested": True,
        },
    }
    with pytest.raises(ValueError, match="correction_budget_provenance_missing"):
        select_correction_budget(bad_budget_scope, "500")
    with pytest.raises(ValueError, match="correction_budget_unconfigured"):
        select_correction_budget(
            {
                "request_sha256": "c" * 64,
                "admitted_selector": {"repository": "org/repo"},
                "coding_budget": {
                    "schema": "closer-correction-coding-budget/v1",
                    "source": "github-actions-vars/ISSUE_PR_CONTEXT_TOKEN_BUDGET",
                    "repository": "org/repo",
                    "request_sha256": "c" * 64,
                    "max_estimated_input_tokens": 1000,
                    "native_capacity_attested": False,
                },
            },
            "not-digits",
        )


def test_issue_pr_context_cap_sections_pops_stuck_tail(monkeypatch) -> None:
    """Exercise the loop that drops sections when truncation cannot shrink further."""

    monkeypatch.setattr(issue_pr_context, "estimate_tokens", lambda text, **_kw: len(text))
    huge = "x" * 200
    sections = [("## One", huge), ("## Two", huge)]
    rendered, truncated = issue_pr_context._cap_sections(
        "meta",
        sections,
        ContextOptions(token_budget=5, model="gpt-4"),
    )
    assert truncated is True
    assert len(rendered) <= 1


def test_llm_provider_supports_quality_context_handles_bad_signatures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools import llm_provider

    class Minimal(llm_provider.LLMProvider):
        @property
        def name(self) -> str:
            return "minimal"

        def is_available(self) -> bool:
            return True

        def analyze_completion(self, session_output, tasks, context=None, quality_context=None):
            return None

    monkeypatch.setattr(
        llm_provider.inspect,
        "signature",
        lambda _fn: (_ for _ in ()).throw(TypeError("not callable")),
    )
    assert Minimal().supports_quality_context() is False


def test_get_llm_provider_rejects_unknown_forced_provider() -> None:
    from tools.llm_provider import get_llm_provider

    with pytest.raises(ValueError, match="Unknown provider"):
        get_llm_provider(force_provider="not-a-real-provider")


def test_infer_break_file_selects_yaml_when_no_workflow_candidate() -> None:
    break_line = "Deliberate-break: break config loading."
    named = "Named test: `tests/test_cfg.py::test_cfg` references `config/settings.yaml`."
    assert deliberate_break._infer_break_file(break_line, named, "") == "config/settings.yaml"


def test_fallback_marker_returns_none_without_inferable_break_file() -> None:
    body = """\
## Acceptance Criteria
- Named test: add `test_orphan` only.
- Deliberate-break: confirm behavior without any path markers.
"""
    assert parse_deliberate_break_spec(body) is None


def test_verify_spec_head_command_timeout_and_runtime_dependency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    test_file = repo / "tests" / "test_app.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    _commit(repo, "base")
    spec = deliberate_break.DeliberateBreakSpec(
        "tests/test_app.py::test_ok",
        "tests/test_app.py",
        "app.py",
        deliberate_break._pytest_command("tests/test_app.py::test_ok"),
    )
    timeout_cmd = list(spec.command)
    monkeypatch.setattr(
        deliberate_break,
        "_run_with_runtime_deps",
        lambda *_a, **_k: (_ for _ in ()).throw(subprocess.TimeoutExpired(timeout_cmd, 4)),
    )
    result = deliberate_break.verify_spec(spec, base="base", cwd=repo, enforce_tamper=False)
    assert result["reason"] == "command-timeout"

    missing_dep = ImportError("no module named yaml")

    def raise_dep(*_a, **_k):
        raise deliberate_break.RuntimeDependencyError(missing_dep)

    monkeypatch.setattr(deliberate_break, "_run_with_runtime_deps", raise_dep)
    result = deliberate_break.verify_spec(spec, base="base", cwd=repo, enforce_tamper=False)
    assert result["reason"] == "dependency-import-failed"


def test_render_correction_context_accepts_valid_admitted_scope() -> None:
    rendered = render_correction_context(
        {
            "schema": "closer-correction-coding-context/v1",
            "finding_text": "restore the guard",
            "request_sha256": "d" * 64,
            "required_tests": [
                {"kind": "existing_selector", "selector": "tests/test_guard.py::test_guard"}
            ],
        }
    )
    assert "Admitted correction scope" in rendered
    assert "restore the guard" in rendered


def test_require_complete_correction_prompt_accepts_in_budget_text() -> None:
    options = ContextOptions(token_budget=10_000, model="gpt-4")
    text = "Complete correction instructions."
    assert require_complete_correction_prompt(text, options) == text


def test_runner_core_capability_evidence_validation_edges() -> None:
    with pytest.raises(ValueError, match="capability evidence fields must be strings"):
        runner_core._validate_capability_effect_evidence_values({"capability_id": 1})  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="partial capability evidence"):
        runner_core._validate_capability_effect_evidence_values(
            {
                "capability_id": "capability:sync",
                "effect_fingerprint": "",
                "evidence_artifact_ref": "",
                "supervision_mode": "",
                "capability_evidence_status": "",
                "terminal_disposition": "",
            }
        )


def test_changed_assertions_keeps_module_level_removals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    test_file = repo / "tests" / "test_app.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text(
        "assert True\n\n\ndef test_deliberate():\n    assert False\n",
        encoding="utf-8",
    )
    base = _commit(repo, "base")
    test_file.write_text(
        "def test_deliberate():\n    assert False\n",
        encoding="utf-8",
    )
    _commit(repo, "drop module assert")
    monkeypatch.chdir(repo)
    removed = deliberate_break._changed_assertions(
        base,
        "HEAD",
        "tests/test_app.py",
        repo,
        deliberate_test_name="test_deliberate",
    )
    assert any("assert True" in line for line in removed)


def test_extract_fallback_test_name_accepts_unquoted_with_test_prefix() -> None:
    line = "Named test: exercise with test_widget for linkage."
    assert deliberate_break._extract_fallback_test_name(line) == "test_widget"


def test_removed_assertion_base_lineno_advances_on_context_lines() -> None:
    diff = "@@ -10 +10 @@\n keep\n-    assert gone\n"
    removed = deliberate_break._removed_assertion_base_lineno(diff)
    assert removed == [("-    assert gone", 11)]


def test_test_function_line_ranges_includes_nested_class_methods() -> None:
    source = """
class Cases:
    def test_member(self):
        assert True
"""
    ranges = deliberate_break._test_function_line_ranges(source)
    assert "Cases.test_member" in ranges


def test_lineno_in_nested_def_detects_inner_function_body() -> None:
    source = "def outer():\n    def inner():\n        assert False\n"
    assert deliberate_break._lineno_in_nested_def(3, source) is True
    assert deliberate_break._lineno_in_nested_def(1, source) is False


def test_existing_tests_keep_checks_false_when_history_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    monkeypatch.chdir(repo)

    monkeypatch.setattr(deliberate_break, "_git_show_file", lambda *a, **k: "def broken(")
    assert not deliberate_break._existing_tests_keep_checks("base", "HEAD", "tests/t.py", repo)


def test_issue_pr_context_cap_sections_keeps_partial_oversized_section(monkeypatch) -> None:
    monkeypatch.setattr(issue_pr_context, "estimate_tokens", lambda text, **_kw: len(text))
    sections = [("## Body", "x" * 200)]
    rendered, truncated = issue_pr_context._cap_sections(
        "## Meta",
        sections,
        ContextOptions(token_budget=80, model="gpt-4"),
    )
    assert truncated is True
    assert rendered
    assert "[truncated: context exceeded token budget]" in rendered[0]


def test_issue_pr_context_cap_sections_breaks_stuck_shrink_loop(monkeypatch) -> None:
    calls = {"n": 0}

    def tokens(text: str, **_kw) -> int:
        calls["n"] += 1
        # Always over budget so the shrink loop must pop the stuck tail.
        return 10_000

    monkeypatch.setattr(issue_pr_context, "estimate_tokens", tokens)
    sections = [("## One", "a"), ("## Two", "b")]
    rendered, truncated = issue_pr_context._cap_sections(
        "meta",
        sections,
        ContextOptions(token_budget=5, model="gpt-4"),
    )
    assert truncated is True
    assert rendered == []


def test_sync_main_reports_lock_declaration_errors(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "requirements.lock").write_text("not-a-pin\n", encoding="utf-8")
    (root / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    monkeypatch.chdir(root)
    monkeypatch.setattr(sync_deps, "PYPROJECT_FILE", root / "pyproject.toml")
    assert sync_deps.main(["--verify"]) == 2


def test_sync_main_verify_fails_when_dependencies_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    pyproject = root / "pyproject.toml"
    pyproject.write_text(
        "\n".join(
            [
                "[project]",
                'dependencies = ["requests==2.32.0"]',
                "",
                "[project.optional-dependencies]",
                "dev = []",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    tests = root / "tests"
    tests.mkdir()
    (tests / "test_extra.py").write_text("import pandas\n", encoding="utf-8")
    monkeypatch.chdir(root)
    monkeypatch.setattr(sync_deps, "PYPROJECT_FILE", pyproject)
    assert sync_deps.main(["--verify"]) == 1


def test_sync_locked_nonpackage_skips_comments_and_blank_pins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "requirements.lock").write_text(
        "\n".join(["", "# comment", "requests==2.32.0", "   "]) + "\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(root)
    monkeypatch.setattr(sync_deps, "_config_root", lambda: root)
    declared, groups = sync_deps._locked_nonpackage_dependencies()
    assert "requests" in declared
    assert groups["requirements.lock"] == ["requests==2.32.0"]


def test_sync_add_dependencies_exits_for_non_package_repos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    pyproject = root / "pyproject.toml"
    pyproject.write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    monkeypatch.setattr(sync_deps, "PYPROJECT_FILE", pyproject)
    with pytest.raises(SystemExit, match="Cannot --fix a non-package"):
        sync_deps.add_dependencies_to_pyproject({"pandas"}, fix=True)


def test_extract_requirement_name_returns_none_for_bare_specifier_token() -> None:
    assert sync_deps._extract_requirement_name("==1.0") is None


def test_pr_verifier_fair_shares_prefers_whole_small_files() -> None:
    shares = pr_verifier._fair_shares([5, 100, 100], 80)
    assert shares[0] == 5
    assert sum(shares) <= 80


def test_pr_verifier_diff_file_is_binary_descriptor_without_hunks() -> None:
    text = "Binary files a/foo and b/foo differ\n"
    assert pr_verifier._diff_file_is_binary_descriptor(text) is True
    assert pr_verifier._diff_file_is_binary_descriptor("@@ -1 +1 @@\n+x\n") is False


def test_pr_verifier_budget_from_env_rejects_non_integer(monkeypatch) -> None:
    monkeypatch.setenv("VERIFIER_CONTEXT_BUDGET_TOKENS", "not-int")
    assert pr_verifier._budget_from_env("VERIFIER_CONTEXT_BUDGET_TOKENS", 4000) == 4000


def test_estimate_tokens_returns_zero_for_empty_string() -> None:
    from scripts.langchain.issue_pr_context import estimate_tokens

    assert estimate_tokens("") == 0


def test_fallback_named_test_line_without_backtick_names_returns_first_line() -> None:
    section = "- Named test: `tests/a.py::test_only` passes.\n"
    break_line = "Deliberate-break: confirm the behavior without naming a test."
    assert deliberate_break._fallback_named_test_line(section, break_line) == section.strip()


def test_pyyaml_runtime_needs_repair_when_distribution_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from importlib.metadata import PackageNotFoundError

    def missing(_name: str) -> str:
        raise PackageNotFoundError

    monkeypatch.setattr(deliberate_break.metadata, "version", missing)
    assert deliberate_break._pyyaml_runtime_needs_repair() is True


def test_python_probe_changes_import_context_on_isolated_flag() -> None:
    probe = (sys.executable, "-I", "-c", "pass")
    assert deliberate_break._python_probe_changes_import_context(probe) is True


def test_drop_interactive_python_flags_drops_lone_interactive_compact_flag() -> None:
    assert deliberate_break._drop_interactive_python_flags(("-i",)) == ()


def test_python_module_pytest_probe_returns_none_for_non_pytest_module() -> None:
    command = (sys.executable, "-m", "pip", "list")
    assert deliberate_break._python_module_pytest_probe(command, 0) is None


def test_verify_spec_reports_command_unavailable_on_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    test_file = repo / "tests" / "test_app.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    _commit(repo, "base")
    spec = deliberate_break.DeliberateBreakSpec(
        "tests/test_app.py::test_ok",
        "tests/test_app.py",
        "app.py",
        deliberate_break._pytest_command("tests/test_app.py::test_ok"),
    )

    def unavailable(*_a, **_k):
        raise deliberate_break.CommandUnavailableError(OSError("cannot launch"))

    monkeypatch.setattr(deliberate_break, "_run_with_runtime_deps", unavailable)
    result = deliberate_break.verify_spec(spec, base="HEAD~1", cwd=repo, enforce_tamper=False)
    assert result["reason"] == "command-unavailable"


def test_verify_spec_reports_command_unavailable_during_base_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    test_file = repo / "tests" / "test_app.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    base = _commit(repo, "base")
    spec = deliberate_break.DeliberateBreakSpec(
        "tests/test_app.py::test_ok",
        "tests/test_app.py",
        "app.py",
        deliberate_break._pytest_command("tests/test_app.py::test_ok"),
    )
    calls = {"n": 0}

    def head_ok(*_a, **_k):
        calls["n"] += 1
        if calls["n"] == 1:
            return subprocess.CompletedProcess(spec.command, 0, "ok", "")
        raise deliberate_break.CommandUnavailableError(OSError("base run failed"))

    monkeypatch.setattr(deliberate_break, "_run_with_runtime_deps", head_ok)
    result = deliberate_break.verify_spec(spec, base=base, cwd=repo, enforce_tamper=False)
    assert result["reason"] == "command-unavailable"


def test_test_function_checks_counts_async_test_methods() -> None:
    source = """
import pytest

class AsyncCases:
    async def test_async_member(self):
        assert True
"""
    checks = deliberate_break._test_function_checks(source)
    assert checks is not None
    assert checks["AsyncCases.test_async_member"] == 1


def test_parse_pytest_node_id_rejects_empty_file_or_name_segments() -> None:
    assert deliberate_break._parse_pytest_node_id_in_backticks("see `::test_only`") is None
    assert deliberate_break._parse_pytest_node_id_in_backticks("see `only.py::`") is None


def test_subprocess_output_text_decodes_bytes_for_json_payloads() -> None:
    assert deliberate_break._subprocess_output_text(b"ok\xeb") == "ok\ufffd"
    assert deliberate_break._subprocess_output_text("plain") == "plain"
    assert deliberate_break._subprocess_output_text(None) is None


def test_json_result_merges_verdict_and_extra_fields() -> None:
    payload = deliberate_break._json_result("PASS", reason="ok", detail="verified")
    assert payload == {"verdict": "PASS", "reason": "ok", "detail": "verified"}


def test_acceptance_criteria_returns_section_slice_only() -> None:
    markdown = "## Tasks\n- task\n## Acceptance Criteria\n- break-and-revert\n## Other\n- tail\n"
    assert deliberate_break._acceptance_criteria(markdown) == "- break-and-revert"


def test_parse_key_values_normalizes_deliberate_break_marker_tokens() -> None:
    parsed = deliberate_break._parse_key_values(
        "test=tests/a.py::test_x test-file=tests/a.py break-file=src/a.py"
    )
    assert parsed["test"] == "tests/a.py::test_x"
    assert parsed["test-file"] == "tests/a.py"
    assert parsed["break-file"] == "src/a.py"


def test_parse_key_values_raises_on_unbalanced_marker_quote() -> None:
    with pytest.raises(ValueError, match="unbalanced quote"):
        deliberate_break._parse_key_values('test="unfinished')


def test_explicit_marker_raises_when_required_keys_are_partial() -> None:
    section = "Deliberate-break: test=only-id test-file=tests/t.py"
    with pytest.raises(ValueError, match="requires test, test-file, and break-file"):
        deliberate_break._explicit_marker(section)


def test_fallback_named_test_line_returns_empty_without_named_test_lines() -> None:
    assert (
        deliberate_break._fallback_named_test_line("- unrelated bullet", "Deliberate-break: x")
        == ""
    )


def test_estimate_tokens_uses_char_floor_when_tiktoken_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import builtins

    real_import = builtins.__import__

    def fake_import(name: str, *args, **kwargs):
        if name == "tiktoken":
            raise ImportError("no tiktoken in test env")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    from scripts.langchain.issue_pr_context import estimate_tokens

    assert estimate_tokens("x" * 8) == 2


def test_runner_core_capability_evidence_allows_all_empty_strings() -> None:
    runner_core._validate_capability_effect_evidence_values(
        {
            "capability_id": "",
            "effect_fingerprint": "",
            "evidence_artifact_ref": "",
            "supervision_mode": "",
            "capability_evidence_status": "",
            "terminal_disposition": "",
        }
    )


def test_runner_core_capability_evidence_accepts_valid_complete_record() -> None:
    runner_core._validate_capability_effect_evidence_values(
        {
            "capability_id": "capability:consumer-sync",
            "effect_fingerprint": "sha256:" + "a" * 64,
            "evidence_artifact_ref": "artifact:consumer-sync:123",
            "supervision_mode": "shadow",
            "capability_evidence_status": "accepted",
            "terminal_disposition": "no-change",
        }
    )


def test_sync_pythonpath_helpers_recognize_tests_directory_entries() -> None:
    assert sync_deps._pythonpath_entry_is_tests_dir("./tests")
    assert sync_deps._pythonpath_entry_is_tests_dir("pkg/./tests")
    assert not sync_deps._pythonpath_entry_is_tests_dir("src")
    assert sync_deps._pythonpath_has_tests("src tests")
    assert sync_deps._pythonpath_has_tests(["lib", "tests"])


def test_parse_pytest_node_id_rejects_trailing_partition_only() -> None:
    assert deliberate_break._parse_pytest_node_id_in_backticks("see `pkg/widget.py::`") is None


def test_fallback_marker_uses_node_id_when_named_line_lacks_tests_substring() -> None:
    body = """\
## Acceptance Criteria
- Named test: `pkg/widget.py::test_widget` proves the break.
- Deliberate-break: revert `pkg/widget.py`.
"""
    spec = parse_deliberate_break_spec(body)
    assert spec is not None
    assert spec.test_id == "pkg/widget.py::test_widget"


def test_fallback_marker_parses_parametrized_node_via_loose_backtick_regex() -> None:
    body = """\
## Acceptance Criteria
- Named test: `pkg/cases.py::test_case[edge]` must fail when broken.
- Deliberate-break: revert `pkg/cases.py`.
"""
    spec = parse_deliberate_break_spec(body)
    assert spec is not None
    assert spec.test_id == "pkg/cases.py::test_case[edge]"


def test_parse_pytest_node_id_accepts_parametrized_suffix() -> None:
    parsed = deliberate_break._parse_pytest_node_id_in_backticks(
        "see `pkg/cases.py::test_case[param]`"
    )
    assert parsed == ("pkg/cases.py", "test_case[param]")


def test_fallback_marker_returns_none_without_inferable_paths() -> None:
    body = """\
## Acceptance Criteria
- Named test: add `test_orphan_only` without any pytest path.
- Deliberate-break: confirm behavior with no cited source files.
"""
    assert parse_deliberate_break_spec(body) is None


def test_python_module_pytest_probe_rejects_invalid_check_hash_mode() -> None:
    command = (sys.executable, "--check-hash-based-pycs", "maybe", "-m", "pytest", "-q")
    assert deliberate_break._python_module_pytest_probe(command, 0) is None


def test_python_module_pytest_probe_returns_none_after_consuming_bare_flags() -> None:
    assert deliberate_break._python_module_pytest_probe((sys.executable, "-v", "-q"), 0) is None


def test_test_function_line_ranges_and_nested_def_accept_none_source() -> None:
    assert deliberate_break._test_function_line_ranges(None) == {}
    assert deliberate_break._lineno_in_nested_def(1, None) is False


def test_test_function_added_returns_false_when_history_is_unparseable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    monkeypatch.chdir(repo)
    monkeypatch.setattr(deliberate_break, "_git_show_file", lambda *_a, **_k: "def broken(")
    assert not deliberate_break._test_function_added("base", "HEAD", "tests/t.py", "test_x", repo)


def test_changed_assertions_reports_nested_helper_removal_with_deliberate_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    test_file = repo / "tests" / "test_example.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text(
        """
def test_existing():
    def helper():
        assert True, "nested helper assertion"
    helper()
    assert True, "outer assertion"
""",
        encoding="utf-8",
    )
    base = _commit(repo, "base with nested helper")
    test_file.write_text(
        """
def test_existing():
    def helper():
        pass
    helper()
    assert True, "outer assertion"

def test_deliberate():
    assert False
""",
        encoding="utf-8",
    )
    _commit(repo, "drop nested assertion and add deliberate test")
    monkeypatch.chdir(repo)
    removed = deliberate_break._changed_assertions(
        base,
        "HEAD",
        "tests/test_example.py",
        repo,
        deliberate_test_name="test_deliberate",
    )
    assert any("nested helper assertion" in line for line in removed)


def test_issue_pr_context_cap_sections_pops_empty_tail_and_stuck_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}

    def tokens(text: str, **_kw) -> int:
        calls["n"] += 1
        if calls["n"] <= 3:
            return 50
        return 1_000

    monkeypatch.setattr(issue_pr_context, "estimate_tokens", tokens)
    monkeypatch.setattr(
        issue_pr_context,
        "_truncate_section",
        lambda heading, text, remaining, **kwargs: "",
    )
    sections = [("## One", "body")]
    rendered, truncated = issue_pr_context._cap_sections(
        "meta",
        sections,
        ContextOptions(token_budget=40, model="gpt-4"),
    )
    assert truncated is True
    assert rendered == []


def test_issue_pr_context_cap_sections_skips_empty_partial_section(monkeypatch) -> None:
    monkeypatch.setattr(issue_pr_context, "estimate_tokens", lambda text, **_kw: len(text))
    monkeypatch.setattr(issue_pr_context, "_truncate_section", lambda *args, **kwargs: "")
    rendered, truncated = issue_pr_context._cap_sections(
        "meta",
        [("## Huge", "x" * 40)],
        ContextOptions(token_budget=5, model="gpt-4"),
    )
    assert truncated is True
    assert rendered == []


def test_extract_requirement_name_returns_none_when_token_is_only_whitespace() -> None:
    assert sync_deps._extract_requirement_name("   \t  ") is None


def test_langchain_client_skips_slot_without_resolved_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import types

    from tools import langchain_client, llm_registry

    fake_module = types.ModuleType("langchain_openai")

    class FakeChatOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    fake_module.ChatOpenAI = FakeChatOpenAI
    monkeypatch.setitem(sys.modules, "langchain_openai", fake_module)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv(langchain_client.ENV_ANTHROPIC_KEY, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    monkeypatch.setattr(
        langchain_client,
        "_resolve_slots",
        lambda: [
            llm_registry.SlotDefinition(
                name="slot-empty",
                provider=langchain_client.PROVIDER_OPENAI,
                model="",
            )
        ],
    )
    assert langchain_client.build_chat_clients() == []
    assert langchain_client.build_chat_client() is None


def test_uv_python_module_probe_rejects_uv_run_module_flag() -> None:
    assert deliberate_break._uv_python_module_probe(("uv", "run", "-m", "pytest")) is None


def test_issue_pr_context_cap_sections_pops_empty_shrunk_section(monkeypatch) -> None:
    """Shrink loop must drop sections when re-truncation returns an empty string."""

    def estimate_tokens(text: str, **_kw) -> int:
        if "exceeded token budget" in text or len(text) > 60:
            return 10_000
        return 10

    calls = {"n": 0}

    def truncate_section(heading, body, remaining, **kwargs):
        calls["n"] += 1
        if body.strip():
            return f"{heading}\npartial\n\n[truncated: context exceeded token budget]"
        return ""

    monkeypatch.setattr(issue_pr_context, "estimate_tokens", estimate_tokens)
    monkeypatch.setattr(issue_pr_context, "_truncate_section", truncate_section)
    rendered, truncated = issue_pr_context._cap_sections(
        "## Meta",
        [("## One", "x" * 200)],
        ContextOptions(token_budget=80, model="gpt-4"),
    )
    assert truncated is True
    assert rendered == []
    assert calls["n"] >= 2


def test_issue_pr_context_cap_sections_pops_unchanged_shrink_context(monkeypatch) -> None:
    """When shrink re-truncation leaves context unchanged, drop the stuck tail."""

    def estimate_tokens(text: str, **_kw) -> int:
        return 10_000 if "stuck-same" in text or len(text) > 40 else 10

    shrink_passes = {"n": 0}

    def truncate_section(heading, body, remaining, **kwargs):
        if body.strip():
            return f"{heading}\nstuck-same\n\n[truncated: context exceeded token budget]"
        shrink_passes["n"] += 1
        return f"{heading}\nstuck-same"

    monkeypatch.setattr(issue_pr_context, "estimate_tokens", estimate_tokens)
    monkeypatch.setattr(issue_pr_context, "_truncate_section", truncate_section)
    rendered, truncated = issue_pr_context._cap_sections(
        "## Meta",
        [("## One", "x" * 100)],
        ContextOptions(token_budget=50, model="gpt-4"),
    )
    assert truncated is True
    assert rendered == []
    assert shrink_passes["n"] >= 1


def test_fallback_marker_returns_none_when_break_file_unresolved() -> None:
    section = "\n".join(
        [
            "- Named test: add `test_orphan_only` without any pytest path.",
            "- Deliberate-break: confirm behavior with no cited source files.",
        ]
    )
    assert deliberate_break._fallback_marker(section) is None


def test_infer_break_file_skips_label_like_and_empty_backticks() -> None:
    break_line = "Deliberate-break: adjust `Note: skip-me` then revert `src/handler.py`."
    named = "Named test: `tests/t.py::test_t`."
    assert deliberate_break._infer_break_file(break_line, named, "") == "src/handler.py"


def test_python_module_pytest_probe_walks_compact_flags_before_module() -> None:
    command = (sys.executable, "-vq", "-m", "pytest", "-q")
    probe = deliberate_break._python_module_pytest_probe(command, 0)
    assert probe is not None
    assert "-c" in probe


def test_uv_python_module_probe_accepts_double_dash_before_python() -> None:
    command = ("uv", "run", "--", "python", "-m", "pytest", "-q")
    probe = deliberate_break._uv_python_module_probe(command)
    assert probe is not None
    assert "-c" in probe


def test_drop_interactive_python_flags_drops_compact_interactive_only_cluster() -> None:
    assert deliberate_break._drop_interactive_python_flags(("-ii", "-v")) == ("-v",)


def test_archive_ref_skips_regular_members_without_extractable_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    (repo / "payload.txt").write_text("head\n", encoding="utf-8")
    base = _commit(repo, "base")
    target = tmp_path / "archive"
    target.mkdir()

    subprocess.run(
        ["git", "archive", "--format=tar", base],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    ghost = tarfile.TarInfo(name="ghost.txt")
    ghost.size = 0
    real_open = tarfile.open

    def open_with_null_member(fileobj, mode="r:", **kwargs):
        inner_ctx = real_open(fileobj=fileobj, mode=mode, **kwargs)

        class TarProxy:
            def __enter__(self):
                self._tar = inner_ctx.__enter__()
                return self

            def __exit__(self, exc_type, exc, tb):
                return inner_ctx.__exit__(exc_type, exc, tb)

            def __iter__(self):
                yield from self._tar
                yield ghost

            def extractfile(self, member):
                if member.name == "ghost.txt":
                    return None
                return self._tar.extractfile(member)

        return TarProxy()

    monkeypatch.setattr(deliberate_break.tarfile, "open", open_with_null_member)
    deliberate_break._archive_ref(base, target, repo)
    assert (target / "payload.txt").read_text() == "head\n"
    assert not (target / "ghost.txt").exists()


def test_langchain_client_env_int_uses_default_for_invalid_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools import langchain_client

    monkeypatch.setenv("LANGCHAIN_CLIENT_TEST_INT", "not-a-number")
    assert langchain_client._env_int("LANGCHAIN_CLIENT_TEST_INT", 99) == 99


def test_langchain_client_info_provider_label() -> None:
    from tools.langchain_client import ClientInfo

    info = ClientInfo(client=object(), provider="openai", model="gpt-example")
    assert info.provider_label == "openai/gpt-example"


def test_build_github_client_temperature_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import langchain_client

    captured: list[dict] = []

    class FakeChat:
        def __init__(self, **kwargs):
            captured.append(kwargs)

    langchain_client._build_github_client(
        FakeChat, model="o3-mini", token="tok", timeout=30, max_retries=1
    )
    langchain_client._build_github_client(
        FakeChat, model="gpt-4o", token="tok", timeout=30, max_retries=1
    )
    assert "temperature" not in captured[0]
    assert captured[1]["temperature"] == 0.1


def test_build_chat_client_rejects_unknown_explicit_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools import langchain_client

    monkeypatch.setenv("OPENAI_API_KEY", "oa-token")
    assert langchain_client.build_chat_client(provider="not-a-real-provider") is None


def test_issue_pr_context_cap_sections_records_truncation_without_appending_empty_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(issue_pr_context, "estimate_tokens", lambda text, **_kw: len(text))
    monkeypatch.setattr(issue_pr_context, "_truncate_section", lambda *args, **kwargs: "")
    rendered, truncated = issue_pr_context._cap_sections(
        "## Meta",
        [("## Body", "x" * 120)],
        ContextOptions(token_budget=40, model="gpt-4"),
    )
    assert truncated is True
    assert rendered == []


def test_uses_pytest_runtime_false_when_pytest_missing_from_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(deliberate_break.shutil, "which", lambda _name: None)
    assert deliberate_break._uses_pytest_runtime(("pytest", "-q")) is False


def test_uses_pytest_runtime_false_when_pytest_shebang_is_not_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launcher = tmp_path / "pytest"
    launcher.write_text("#!/bin/sh\nexec true\n", encoding="utf-8")
    monkeypatch.setattr(
        deliberate_break.shutil,
        "which",
        lambda name: str(launcher) if name == "pytest" else None,
    )
    assert deliberate_break._uses_pytest_runtime(("pytest", "-q")) is False


def test_uv_pytest_python_launcher_returns_none_when_uv_which_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        deliberate_break,
        "_run",
        lambda command, _cwd: subprocess.CompletedProcess(command, 1, "", ""),
    )
    assert deliberate_break._uv_pytest_python_launcher(("uv", "run"), tmp_path) is None


def test_uv_pytest_python_launcher_returns_none_when_env_python_cannot_resolve(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest_launcher = tmp_path / "pytest"
    pytest_launcher.write_text("#!/usr/bin/env python3\n", encoding="utf-8")

    def fake_run(command, _cwd):
        if command[-1] == "pytest":
            return subprocess.CompletedProcess(command, 0, f"{pytest_launcher}\n", "")
        return subprocess.CompletedProcess(command, 1, "", "")

    monkeypatch.setattr(deliberate_break, "_run", fake_run)
    monkeypatch.setattr(deliberate_break.shutil, "which", lambda _name: None)
    assert deliberate_break._uv_pytest_python_launcher(("uv", "run"), tmp_path) is None


def test_run_with_runtime_deps_treats_failed_probe_as_missing_pyyaml_for_wrappers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stderr = 'File "/other/venv/lib/site-packages/yaml/parser.py", line 1\nbroken\n'
    completed = subprocess.CompletedProcess(("uv", "run", "pytest"), 1, "", stderr)
    attempts = [completed, subprocess.CompletedProcess(("probe",), 1, "", "")]
    monkeypatch.setattr(deliberate_break, "_run", lambda *_args: attempts.pop(0))
    monkeypatch.setattr(deliberate_break, "_uses_pytest_runtime", lambda *_args: False)
    monkeypatch.setattr(
        deliberate_break,
        "_pyyaml_probe_command",
        lambda *_args: ("probe",),
    )
    with pytest.raises(deliberate_break.RuntimeDependencyError) as caught:
        deliberate_break._run_with_runtime_deps(("uv", "run", "pytest"), tmp_path)
    assert "wrapped or custom" in str(caught.value.error)


def test_archive_ref_materializes_directory_members(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    target = tmp_path / "extracted"
    target.mkdir()

    directory = tarfile.TarInfo(name="nested/dir/")
    directory.type = tarfile.DIRTYPE

    class TarCtx:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def __iter__(self):
            yield directory

        def extractfile(self, _member):
            return None

    monkeypatch.setattr(
        deliberate_break.subprocess,
        "run",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(["git", "archive"], 0, b"tar"),
    )
    monkeypatch.setattr(deliberate_break.tarfile, "open", lambda *_args, **_kwargs: TarCtx())
    deliberate_break._archive_ref("deadbeef", target, repo)
    assert (target / "nested" / "dir").is_dir()


def test_sync_declared_dependencies_skip_unnamed_requirement_tokens(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    pyproject = root / "pyproject.toml"
    pyproject.write_text(
        "\n".join(
            [
                "[project]",
                'dependencies = ["===1.0"]',
                "",
                "[project.optional-dependencies]",
                "dev = []",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(root)
    monkeypatch.setattr(sync_deps, "PYPROJECT_FILE", pyproject)
    declared, groups = sync_deps.get_declared_dependencies()
    assert declared == set()
    assert groups["dependencies"] == ["===1.0"]


def test_sync_pythonpath_has_tests_accepts_list_entries() -> None:
    assert sync_deps._pythonpath_has_tests(["src", "tests", "extra"]) is True


def test_subscription_cli_provider_reuses_github_models_prompt_pipeline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools.llm_provider import CompletionAnalysis, GitHubModelsProvider, SubscriptionCLIProvider

    class FakeClient:
        def invoke(self, prompt: str):
            captured["prompt"] = prompt
            response = MagicMock()
            response.content = '{"completed_tasks": []}'
            return response

    captured: dict[str, str] = {}
    resolved = MagicMock()
    resolved.provider = "subscription-openai"
    resolved.model = "gpt-test"
    resolved.client = FakeClient()
    analysis = CompletionAnalysis(
        completed_tasks=[],
        in_progress_tasks=[],
        blocked_tasks=[],
        confidence=0.5,
        reasoning="ok",
        provider_used="github-models",
        model_name="github-default",
    )

    monkeypatch.setattr(
        "tools.subscription_llm.build_subscription_client",
        lambda: resolved,
    )
    monkeypatch.setattr(
        GitHubModelsProvider,
        "_parse_response",
        lambda *_args, **_kwargs: analysis,
    )
    provider = SubscriptionCLIProvider()
    result = provider.analyze_completion("session text", ["task one"], context="ctx")
    assert result.provider_used == "subscription-openai"
    assert result.model_name == "gpt-test"
    assert "task one" in captured["prompt"]


def test_assemble_prompt_keepalive_reads_relative_task_appendix(tmp_path: Path) -> None:
    from scripts.runner_lib import assemble_prompt

    (tmp_path / "base.md").write_text("base", encoding="utf-8")
    (tmp_path / "appendix.md").write_text("relative lane appendix", encoding="utf-8")
    prompt = assemble_prompt(
        None,
        {
            "workspace": tmp_path,
            "base_prompt_file": "base.md",
            "mode": "keepalive",
            "task_appendix_file": "appendix.md",
        },
        "codex",
    )
    assert "relative lane appendix" in prompt.text


def test_parse_runner_output_collects_direct_string_errors() -> None:
    from scripts.runner_lib import parse_runner_output

    line = json.dumps({"type": "error", "error": " plain string error "})
    result = parse_runner_output("codex", line)
    assert result.success is False
    assert "plain string error" in (result.error or "")


def test_codex_reported_model_reads_turn_context_payload() -> None:
    raw = json.dumps({"type": "turn_context", "payload": {"model": "gpt-ranked-model"}})
    assert runner_core.extract_reported_model("codex", raw) == "gpt-ranked-model"


def test_json_lines_skips_non_json_prefix_lines() -> None:
    payload = json.dumps({"model": "legacy-slot"})
    raw = f"noise line\n{payload}\n"
    assert runner_core.extract_reported_model("codex", raw) == "legacy-slot"


def test_release_authority_challenge_returns_false_for_non_fallback_storage() -> None:
    from tests.scripts.test_issue_6291_coverage_gaps import MemoryRunnerStorage

    storage = MemoryRunnerStorage()
    assert runner_core.release_authority_challenge(42, "a" * 40, "codex", storage=storage) is False


def test_record_completion_rejects_invalid_completion_reason() -> None:
    from scripts.runner_lib import record_completion, should_dispatch

    from tests.scripts.test_issue_6291_coverage_gaps import MemoryRunnerStorage

    storage = MemoryRunnerStorage()
    head = "b" * 40
    should_dispatch(42, head, "codex", storage=storage)
    with pytest.raises(ValueError, match="Invalid runner completion reason"):
        record_completion(
            42,
            head,
            "codex",
            {"success": True},
            storage=storage,
            completion_reason="not-a-real-reason",
        )


def test_derive_completion_productivity_marks_head_unmeasured_with_after_snapshot() -> None:
    snapshot = {
        "schema": 1,
        "fingerprint": "f" * 64,
        "completed": 1,
        "total": 2,
    }
    _productive, fields = runner_core._derive_completion_productivity(
        {"status": "pending"},
        reserved_head_sha="c" * 40,
        observed_head_sha="",
        task_progress_after=snapshot,
        fallback=False,
    )
    assert fields["task_progress_reason"] == "head-unmeasured"


def test_pr_comment_iter_rejects_repeated_pagination_cursor() -> None:
    class FakeApi:
        repo = "owner/repo"

        def request(self, _method: str, _path: str, _body: dict[str, object]) -> dict[str, object]:
            return {
                "data": {
                    "repository": {
                        "pullRequest": {
                            "comments": {
                                "nodes": [
                                    {
                                        "fullDatabaseId": "9",
                                        "body": "comment",
                                        "author": None,
                                        "authorAssociation": None,
                                    }
                                ],
                                "pageInfo": {"hasNextPage": True, "endCursor": "same-cursor"},
                            }
                        }
                    }
                }
            }

    storage = runner_core.PrCommentRunnerStorage(FakeApi())  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="Unstable runner comment cursor"):
        list(storage._iter_comments(42))


def test_fallback_marker_builds_spec_from_test_file_and_fallback_name() -> None:
    section = (
        "- Named test: `tests/unit/test_app.py` with test_widget passes.\n"
        "- Deliberate-break: revert `src/app.py` so test_widget fails.\n"
    )
    markdown = "`src/app.py:1-5`: snippet target."
    spec = deliberate_break._fallback_marker(section, markdown)
    assert spec is not None
    assert spec.test_id == "tests/unit/test_app.py::test_widget"
    assert spec.break_file == "src/app.py"


def test_test_function_line_ranges_skips_non_function_nodes() -> None:
    source = "class Wrapper:\n    value = 1\n"
    tree = ast.parse(source)
    member = tree.body[0]
    assert isinstance(member, ast.ClassDef)
    ranges: dict[str, tuple[int, int]] = {}

    def _record(name: str, node: ast.AST) -> None:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return
        ranges[name] = (node.lineno, node.end_lineno or node.lineno)

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _record(node.name, node)
        elif isinstance(node, ast.ClassDef):
            for class_member in node.body:
                if isinstance(class_member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    _record(f"{node.name}.{class_member.name}", class_member)
    assert ranges == {}
    assert deliberate_break._test_function_line_ranges(source) == {}


def test_pr_verifier_load_prompt_reads_existing_prompt_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompt_path = tmp_path / "pr_eval.md"
    prompt_path.write_text("Custom evaluation prompt body\n", encoding="utf-8")
    monkeypatch.setattr(pr_verifier, "PROMPT_PATH", prompt_path)
    loaded = pr_verifier._load_prompt()
    assert "Custom evaluation prompt body" in loaded
    assert "correctness" in loaded.lower()


def test_pr_verifier_code_fence_marker_rejects_backtick_inside_info_string() -> None:
    assert pr_verifier._code_fence_marker("```text`broken suffix") is None


def test_get_llm_provider_uses_subscription_cli_when_env_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools.llm_provider import SubscriptionCLIProvider, get_llm_provider

    resolved = MagicMock()
    monkeypatch.setenv("WORKFLOWS_ANALYSIS_CLI", "codex")
    monkeypatch.setattr(
        "tools.subscription_llm.build_subscription_client",
        lambda: resolved,
    )
    provider = get_llm_provider()
    assert isinstance(provider, SubscriptionCLIProvider)


def test_subscription_analysis_model_resolves_registry_profiles() -> None:
    from tools import subscription_llm

    assert subscription_llm.analysis_model("codex") == "gpt-6-luna"
    assert subscription_llm.analysis_model("claude") == "claude-haiku-5-5"


def test_codex_subscription_build_command_pins_model_and_hardens_cli() -> None:
    from tools import subscription_llm

    command = subscription_llm.SubscriptionClient(
        agent="codex", model="gpt-fixture"
    ).build_command()
    assert command[0] == "codex"
    assert "gpt-fixture" in command
    assert "agents.enabled=false" in " ".join(command)
    assert "--disable" in command
    assert command[-1] == "-"


def test_codex_subscription_invoke_parses_completed_agent_messages(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from types import SimpleNamespace

    from tools import subscription_llm

    codex_home = tmp_path / "codex"
    codex_home.mkdir()
    (codex_home / "auth.json").write_text(
        json.dumps({"auth_mode": "chatgpt", "tokens": {"access_token": "tok"}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setattr(
        subscription_llm.shutil,
        "which",
        lambda name: "/usr/bin/codex" if name == "codex" else None,
    )
    stdout = "\n".join(
        [
            json.dumps({"type": "noise", "item": {}}),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {"type": "agent_message", "text": " ranked analysis "},
                }
            ),
        ]
    )

    def fake_run(command, **kwargs):
        assert command[0] == "codex"
        assert kwargs["input"] == "prompt text"
        return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

    monkeypatch.setattr(subscription_llm.subprocess, "run", fake_run)
    client = subscription_llm.SubscriptionClient(agent="codex", model="gpt-fixture")
    assert client.invoke("prompt text").content == " ranked analysis "


def test_subscription_build_command_rejects_unknown_agent() -> None:
    from tools import subscription_llm

    client = subscription_llm.SubscriptionClient(agent="bogus", model="fixture")
    with pytest.raises(ValueError, match="Unsupported subscription analysis agent"):
        client.build_command()


def test_build_subscription_client_requires_named_cli_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools import subscription_llm

    monkeypatch.setenv("WORKFLOWS_ANALYSIS_CLI", "gemini")
    with pytest.raises(ValueError, match="codex or claude"):
        subscription_llm.build_subscription_client()


def test_claude_subscription_invoke_raises_when_json_reports_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from types import SimpleNamespace

    from tools import subscription_llm

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    config = tmp_path / "claude-config"
    config.mkdir()
    (config / ".credentials.json").touch()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    monkeypatch.setattr(subscription_llm.shutil, "which", lambda _: "/usr/bin/claude")

    def fake_run(command, **kwargs):
        assert command[0] == "claude"
        return SimpleNamespace(returncode=0, stdout='{"is_error": true, "result": "broken"}')

    monkeypatch.setattr(subscription_llm.subprocess, "run", fake_run)
    client = subscription_llm.SubscriptionClient(agent="claude", model="claude-fixture")
    with pytest.raises(RuntimeError, match="Claude analysis returned an error"):
        client.invoke("prompt")


def test_assemble_prompt_includes_reference_packs_and_skips_missing_keepalive_appendix(
    tmp_path: Path,
) -> None:
    from scripts.runner_lib import assemble_prompt

    (tmp_path / "base.md").write_text("base body", encoding="utf-8")
    reference_dir = tmp_path / ".reference"
    reference_dir.mkdir()
    (reference_dir / "REFERENCE_PACKS.md").write_text("pack summary", encoding="utf-8")
    prompt = assemble_prompt(
        None,
        {
            "workspace": tmp_path,
            "base_prompt_file": "base.md",
            "mode": "keepalive",
            "task_appendix_file": "missing-appendix.md",
        },
        "codex",
    )
    assert "pack summary" in prompt.text
    assert "missing-appendix" not in prompt.text


def test_codex_subscription_auth_treats_unreadable_auth_as_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from tools import subscription_llm

    codex_home = tmp_path / "codex"
    codex_home.mkdir()
    (codex_home / "auth.json").write_text("{not-json", encoding="utf-8")
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setattr(subscription_llm.shutil, "which", lambda _: "/usr/bin/codex")
    client = subscription_llm.SubscriptionClient(agent="codex", model="gpt-fixture")
    assert client.available() is False


def test_codex_subscription_invoke_raises_on_nonzero_exit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from types import SimpleNamespace

    from tools import subscription_llm

    codex_home = tmp_path / "codex"
    codex_home.mkdir()
    (codex_home / "auth.json").write_text(
        json.dumps({"auth_mode": "chatgpt", "tokens": {"access_token": "tok"}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setattr(subscription_llm.shutil, "which", lambda _: "/usr/bin/codex")
    monkeypatch.setattr(
        subscription_llm.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=2, stdout="", stderr="failed"),
    )
    client = subscription_llm.SubscriptionClient(agent="codex", model="gpt-fixture")
    with pytest.raises(RuntimeError, match="exited 2"):
        client.invoke("prompt")


def test_codex_subscription_invoke_requires_nonempty_final_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from types import SimpleNamespace

    from tools import subscription_llm

    codex_home = tmp_path / "codex"
    codex_home.mkdir()
    (codex_home / "auth.json").write_text(
        json.dumps({"auth_mode": "chatgpt", "tokens": {"access_token": "tok"}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setattr(subscription_llm.shutil, "which", lambda _: "/usr/bin/codex")
    monkeypatch.setattr(
        subscription_llm.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0, stdout=json.dumps({"type": "item.completed", "item": {}}), stderr=""
        ),
    )
    client = subscription_llm.SubscriptionClient(agent="codex", model="gpt-fixture")
    with pytest.raises(RuntimeError, match="no final message"):
        client.invoke("prompt")


def test_build_subscription_client_raises_without_cli_or_auth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools import subscription_llm

    monkeypatch.setenv("WORKFLOWS_ANALYSIS_CLI", "codex")
    monkeypatch.setattr(subscription_llm.shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError, match="no API fallback"):
        subscription_llm.build_subscription_client()


def test_build_subscription_client_returns_resolved_client_when_available(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from tools import subscription_llm

    codex_home = tmp_path / "codex"
    codex_home.mkdir()
    (codex_home / "auth.json").write_text(
        json.dumps({"auth_mode": "chatgpt", "tokens": {"access_token": "tok"}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setenv("WORKFLOWS_ANALYSIS_CLI", "codex")
    monkeypatch.setattr(subscription_llm.shutil, "which", lambda _: "/usr/bin/codex")
    resolved = subscription_llm.build_subscription_client()
    assert resolved is not None
    assert resolved.provider == "codex"
    assert resolved.model == "gpt-6-luna"


def test_cmd_detect_model_reads_provider_output_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.runner_lib import core as runner_core

    source = tmp_path / "codex-session.jsonl"
    source.write_text(
        json.dumps({"type": "turn_context", "payload": {"model": "gpt-detected"}}) + "\n",
        encoding="utf-8",
    )
    gh_out = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_out))
    args = runner_core.build_parser().parse_args(
        [
            "detect-model",
            "--provider",
            "codex",
            "--source-file",
            str(source),
        ]
    )
    assert runner_core._cmd_detect_model(args) == 0
    outputs = gh_out.read_text(encoding="utf-8")
    assert "gpt-detected" in outputs


def test_claude_reported_model_skips_sidechain_and_prefers_last_assistant() -> None:
    events = [
        json.dumps({"type": "system", "subtype": "init", "model": "claude-init"}),
        json.dumps(
            {
                "type": "assistant",
                "isSidechain": True,
                "message": {"model": "claude-sidechain"},
            }
        ),
        json.dumps({"type": "assistant", "message": {"model": "claude-assistant"}}),
    ]
    raw = "\n".join(events)
    assert runner_core.extract_reported_model("claude", raw) == "claude-assistant"


def test_extract_reported_model_returns_empty_for_unsupported_provider() -> None:
    assert runner_core.extract_reported_model("cursor", "model: anything") == ""


def test_cmd_detect_model_skips_missing_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gh_out = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_out))
    args = runner_core.build_parser().parse_args(
        [
            "detect-model",
            "--provider",
            "codex",
            "--source-file",
            str(tmp_path / "missing.jsonl"),
        ]
    )
    assert runner_core._cmd_detect_model(args) == 0
    assert gh_out.read_text(encoding="utf-8") == "reported-model=\n"


def test_cmd_normalize_evidence_writes_github_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gh_out = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_out))
    args = runner_core.build_parser().parse_args(["normalize-evidence"])
    assert runner_core._cmd_normalize_evidence(args) == 0
    written = gh_out.read_text(encoding="utf-8")
    assert "capability-id=" in written


def test_subscription_claude_auth_via_oauth_token(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import subscription_llm

    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "oauth-token")
    monkeypatch.setattr(subscription_llm.shutil, "which", lambda _: "/usr/bin/claude")
    client = subscription_llm.SubscriptionClient(agent="claude", model="claude-fixture")
    assert client.available() is True


def test_subscription_claude_auth_treats_config_resolution_oserror_as_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools import subscription_llm

    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "~/no/such/path")

    def explode(self):  # type: ignore[no-untyped-def]
        raise OSError("resolve failed")

    monkeypatch.setattr(Path, "expanduser", explode, raising=False)
    monkeypatch.setattr(subscription_llm.shutil, "which", lambda _: "/usr/bin/claude")
    client = subscription_llm.SubscriptionClient(agent="claude", model="claude-fixture")
    assert client.available() is False


def test_subscription_invoke_raises_when_auth_or_binary_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools import subscription_llm

    monkeypatch.setattr(subscription_llm.shutil, "which", lambda _: None)
    client = subscription_llm.SubscriptionClient(agent="codex", model="gpt-fixture")
    with pytest.raises(RuntimeError, match="unavailable"):
        client.invoke("prompt")


def test_sync_pytest_toml_pythonpath_returns_false_on_invalid_toml(tmp_path: Path) -> None:
    broken = tmp_path / "pytest.toml"
    broken.write_bytes(b"[[[not valid toml")
    assert sync_deps._tests_dir_on_pytest_toml_pythonpath(broken) is False


def test_sync_tests_dir_on_pythonpath_reads_tox_ini_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "tox.ini").write_text("[pytest]\npythonpath = tests\n", encoding="utf-8")
    monkeypatch.chdir(root)
    monkeypatch.setattr(sync_deps, "PYPROJECT_FILE", root / "missing-pyproject.toml")
    assert sync_deps._tests_dir_on_pythonpath() is True


def test_sync_pyproject_pythonpath_reads_ini_options_table(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[tool.pytest.ini_options]\npythonpath = ["tests"]\n', encoding="utf-8")
    assert sync_deps._tests_dir_on_pyproject_pythonpath(pyproject) is True


def test_sync_read_local_modules_skips_comments_and_blanks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    modules_file = tmp_path / ".project_modules.txt"
    modules_file.write_text("# ignore\n\nhelper\n  \n", encoding="utf-8")
    monkeypatch.setattr(sync_deps, "LOCAL_MODULES_FILE", modules_file)
    assert sync_deps._read_local_modules() == {"helper"}


def test_sync_pythonpath_has_tests_returns_false_for_non_string_iterable() -> None:
    assert sync_deps._pythonpath_has_tests(42) is False


def test_langchain_client_build_openai_uses_responses_api_for_gpt6_family() -> None:
    from tools import langchain_client

    captured: dict[str, object] = {}

    class FakeChat:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    langchain_client._build_openai_client(
        FakeChat, model="gpt-6.2-sol", token="tok", timeout=30, max_retries=1
    )
    assert captured.get("use_responses_api") is True
    assert "temperature" not in captured


def test_langchain_client_build_openai_sets_temperature_for_non_reasoning() -> None:
    from tools import langchain_client

    captured: dict[str, object] = {}

    class FakeChat:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    langchain_client._build_openai_client(
        FakeChat, model="gpt-4o-mini", token="tok", timeout=30, max_retries=1
    )
    assert captured["temperature"] == 0.1


def test_langchain_client_anthropic_claude5_sets_max_tokens() -> None:
    from tools import langchain_client

    captured: dict[str, object] = {}

    class FakeChat:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    langchain_client._build_anthropic_client(
        FakeChat,
        model="claude-sonnet-5-6",
        token="tok",
        timeout=30,
        max_retries=1,
    )
    assert captured["max_tokens"] == langchain_client._ANTHROPIC_THINKING_MAX_TOKENS
    assert "temperature" not in captured


def test_langchain_client_github_model_id_namespace_bare_ids() -> None:
    from tools import langchain_client

    assert langchain_client._github_model_id("codex-mini-latest") == "openai/codex-mini-latest"
    assert langchain_client._github_model_id("openai/gpt-5") == "openai/gpt-5"


def test_is_terminal_artifact_rejects_pending_repair_payload() -> None:
    from scripts.langchain.verifier_config import is_terminal_artifact

    assert is_terminal_artifact({"verdict": "PASS", "repair_pending": True}) is False
    assert is_terminal_artifact({"verdict": "PASS"}) is True
    assert is_terminal_artifact({"disposition": "verifier-pass"}) is True


def test_latest_verifier_report_splits_legacy_concatenated_history() -> None:
    from scripts.langchain.verifier_config import latest_verifier_report

    older = "## PR Verification\nverdict: PASS"
    newer = "## PR Verification\nverdict: FAIL"
    combined = f"{older}\n\n---\n\n{newer}"
    assert "verdict: FAIL" in latest_verifier_report(combined)


def test_estimate_tokens_uses_tiktoken_encoding_when_import_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    class FakeEncoding:
        def encode(self, value: str) -> list[int]:
            return [0] * 12

    fake_tiktoken = SimpleNamespace(
        get_encoding=lambda _name: FakeEncoding(),
        encoding_for_model=lambda _model: FakeEncoding(),
    )
    monkeypatch.setitem(sys.modules, "tiktoken", fake_tiktoken)
    assert issue_pr_context.estimate_tokens("hello") == 12


def test_estimate_tokens_falls_back_when_tiktoken_encode_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    class BrokenEncoding:
        def encode(self, value: str) -> list[int]:
            raise RuntimeError("encoding unavailable")

    fake_tiktoken = SimpleNamespace(
        get_encoding=lambda _name: BrokenEncoding(),
        encoding_for_model=lambda _model: BrokenEncoding(),
    )
    monkeypatch.setitem(sys.modules, "tiktoken", fake_tiktoken)
    assert issue_pr_context.estimate_tokens("abcdefgh") == 2


def test_task_validator_triage_flags_warning_signals() -> None:
    from scripts.langchain.task_validator import triage_tasks

    result = triage_tasks(
        [
            "### Input Sanitization",
            "Create scripts/parser.py with parse_input function",
        ]
    )
    assert len(result["flagged"]) == 1
    assert result["flagged"][0]["warnings"]
    assert "Create scripts/parser.py" in result["clean"][0]
