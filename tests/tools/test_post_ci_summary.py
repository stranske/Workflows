import importlib.util
import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest
from tools import post_ci_summary


def _write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload), encoding="utf-8")


def _sample_runs(states: dict[str, str | None] | None = None) -> list[dict[str, object]]:
    job_states = states or {
        "Core Tests (3.13)": "success",
        "Core Tests (3.14)": "success",
        "Docker Smoke": "success",
        "Gate": "success",
    }
    return [
        {
            "key": "ci",
            "displayName": "CI",
            "present": True,
            "status": "success",
            "id": 101,
            "run_attempt": 2,
            "html_url": "https://example/run/101",
            "jobs": [
                {"name": name, "conclusion": state, "html_url": "https://example/job"}
                for name, state in job_states.items()
            ],
        }
    ]


def test_load_required_groups_derives_from_runs() -> None:
    runs = _sample_runs()
    groups = post_ci_summary._load_required_groups(None, runs)

    labels = [group["label"] for group in groups]
    assert labels == ["Core Tests (3.13)", "Core Tests (3.14)", "Docker Smoke", "Gate"]
    assert groups[0]["patterns"] == [r"^Core\ Tests\ \(3\.13\)$"]
    assert groups[3]["patterns"] == [r"^Gate$"]


def test_collect_category_states_marks_docs_only_fast_pass() -> None:
    runs = _sample_runs(
        {
            "Core Tests (3.13)": "skipped",
            "Core Tests (3.14)": "skipped",
            "Docker Smoke": "skipped",
        }
    )
    category_states = post_ci_summary._collect_category_states(runs)

    assert post_ci_summary._is_docs_only_fast_pass(category_states) is True


def test_build_summary_comment_includes_required_sections(tmp_path: Path, monkeypatch) -> None:
    contexts_path = tmp_path / "contexts.json"
    _write_json(contexts_path, {"required_contexts": ["ci/required", "lint"]})
    monkeypatch.setenv("REQUIRED_CONTEXTS_FILE", str(contexts_path))

    runs = [
        {
            "key": "ci",
            "displayName": "CI",
            "present": True,
            "status": "failure",
            "id": 123,
            "run_attempt": 2,
            "html_url": "https://example/run/123",
            "jobs": [
                {"name": "Unit Tests", "conclusion": "failure", "html_url": "https://logs/unit"},
                {"name": "Lint", "conclusion": "success", "html_url": "https://logs/lint"},
            ],
        }
    ]

    coverage_stats = {
        "avg_latest": 71.5,
        "avg_delta": -1.2,
        "worst_latest": 60.0,
        "worst_delta": -5.5,
        "history_len": 12,
        "coverage_table_markdown": "| Job | Coverage |\n| --- | --- |\n| CI | 71.5% |",
    }
    coverage_delta = {
        "current": 71.5,
        "baseline": 73.0,
        "delta": -1.5,
        "drop": 2.0,
        "threshold": 1.0,
        "status": "below",
    }

    required_groups_env = json.dumps([{"label": "required", "patterns": ["Unit Tests", "Lint"]}])

    summary = post_ci_summary.build_summary_comment(
        runs=runs,
        head_sha="abc123",
        coverage_stats=coverage_stats,
        coverage_section="Extra coverage notes.",
        coverage_delta=coverage_delta,
        required_groups_env=required_groups_env,
        triage_block=["### Failure triage", "- Unit Tests failed."],
    )

    assert "## Automated Status Summary" in summary
    assert "**Head SHA:** abc123" in summary
    assert "**Latest Runs:**" in summary
    assert "**Required contexts:** ci/required, lint" in summary
    assert "**Required:**" in summary
    assert "| **CI / Unit Tests** |" in summary
    assert "Coverage Overview" in summary
    assert "Coverage (jobs)" in summary
    assert "Coverage delta:" in summary
    assert summary.endswith(
        "Extra coverage notes.\n\n### Failure triage\n- Unit Tests failed.\n\n"
        "_Snapshot at publication. See the linked run and required checks for final results._"
    )


def test_build_summary_comment_handles_missing_runs_and_defaults() -> None:
    summary = post_ci_summary.build_summary_comment(
        runs=[],
        head_sha=None,
        coverage_stats=None,
        coverage_section=None,
        coverage_delta=None,
        required_groups_env=None,
    )

    assert summary.endswith(
        "| _(no jobs reported)_ | ⏳ pending | — |\n\n"
        "_Snapshot at publication. See the linked run and required checks for final results._"
    )
    assert "_Updated automatically; will refresh" not in summary


def test_dedupe_runs_prefers_present_and_priority() -> None:
    runs = [
        {"key": "gate", "present": False, "status": "failure"},
        {"key": "gate", "present": True, "status": "success"},
        {"key": "gate", "present": True, "status": "failure"},
    ]

    deduped = post_ci_summary._dedupe_runs(runs)

    assert len(deduped) == 1
    assert deduped[0].get("status") == "failure"


def test_main_writes_github_output(tmp_path: Path, monkeypatch) -> None:
    output_path = tmp_path / "output.txt"
    contexts_path = tmp_path / "contexts.json"
    _write_json(contexts_path, [])

    monkeypatch.setenv("RUNS_JSON", "[]")
    monkeypatch.setenv("REQUIRED_CONTEXTS_FILE", str(contexts_path))
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    post_ci_summary.main()

    output_text = output_path.read_text(encoding="utf-8")
    assert "body<<EOF" in output_text
    assert "Automated Status Summary" in output_text
    assert output_text.splitlines()[-2:] == [
        "_Snapshot at publication. See the linked run and required checks for final results._",
        "EOF",
    ]


def test_main_runs_when_invoked_by_file_path(tmp_path: Path) -> None:
    output_path = tmp_path / "output.txt"
    contexts_path = tmp_path / "contexts.json"
    _write_json(contexts_path, [])

    result = subprocess.run(
        [sys.executable, "tools/post_ci_summary.py"],
        cwd=Path(__file__).resolve().parents[2],
        env={
            **os.environ,
            "RUNS_JSON": "[]",
            "REQUIRED_CONTEXTS_FILE": str(contexts_path),
            "GITHUB_OUTPUT": str(output_path),
        },
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "Automated Status Summary" in output_path.read_text(encoding="utf-8")


def test_main_runs_by_file_path_when_tools_package_is_shadowed(tmp_path: Path) -> None:
    output_path = tmp_path / "output.txt"
    contexts_path = tmp_path / "contexts.json"
    shadow_root = tmp_path / "shadow"
    shadow_tools = shadow_root / "tools"
    shadow_tools.mkdir(parents=True)
    (shadow_tools / "__init__.py").write_text("# Shadow package without ci_failure_triage\n")
    _write_json(contexts_path, [])

    result = subprocess.run(
        [sys.executable, "tools/post_ci_summary.py"],
        cwd=Path(__file__).resolve().parents[2],
        env={
            **os.environ,
            "PYTHONPATH": str(shadow_root),
            "RUNS_JSON": "[]",
            "REQUIRED_CONTEXTS_FILE": str(contexts_path),
            "GITHUB_OUTPUT": str(output_path),
        },
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "Automated Status Summary" in output_path.read_text(encoding="utf-8")


def _exec_post_ci_summary_with_tools_stub() -> types.ModuleType:
    """Load post_ci_summary.py while ``tools`` is an incomplete package stub.

    Forces the ModuleNotFoundError import-fallback (lines 22–30). The subprocess
    shadowed-tools test exercises the same path behaviorally, but in-process
    reload is required for pytest-cov to attribute those lines.
    """
    repo_root = Path(__file__).resolve().parents[2]
    module_path = repo_root / "tools" / "post_ci_summary.py"
    probe_name = "tools.post_ci_summary_import_fallback_probe"

    saved = {
        name: module
        for name, module in sys.modules.items()
        if name == "tools" or name.startswith("tools.")
    }
    saved_path = list(sys.path)
    try:
        for name in list(sys.modules):
            if name == "tools" or name.startswith("tools."):
                del sys.modules[name]

        stub_tools = types.ModuleType("tools")
        stub_tools.__path__ = []
        sys.modules["tools"] = stub_tools

        spec = importlib.util.spec_from_file_location(probe_name, module_path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[probe_name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path[:] = saved_path
        sys.modules.pop(probe_name, None)
        for name in list(sys.modules):
            if name == "tools" or name.startswith("tools."):
                del sys.modules[name]
        sys.modules.update(saved)


def test_import_fallback_recovers_when_tools_package_is_incomplete() -> None:
    module = _exec_post_ci_summary_with_tools_stub()

    assert hasattr(module, "JobRecord")
    assert callable(module.triage_ci_failure)
    # Canonical import used by the rest of this module must still resolve.
    assert post_ci_summary.triage_ci_failure is not None


def test_import_fallback_reraises_unrelated_module_not_found(tmp_path: Path) -> None:
    """Unrelated ModuleNotFoundError names must propagate (line 25 raise)."""
    shadow_root = tmp_path / "shadow"
    shadow_tools = shadow_root / "tools"
    shadow_tools.mkdir(parents=True)
    (shadow_tools / "__init__.py").write_text("# shadow tools\n", encoding="utf-8")
    (shadow_tools / "ci_failure_triage.py").write_text(
        "import totally_missing_unrelated_dep  # noqa: F401\n",
        encoding="utf-8",
    )

    repo_root = Path(__file__).resolve().parents[2]
    module_path = repo_root / "tools" / "post_ci_summary.py"
    probe_name = "tools.post_ci_summary_import_fallback_reraise_probe"

    saved = {
        name: module
        for name, module in sys.modules.items()
        if name == "tools" or name.startswith("tools.")
    }
    saved_path = list(sys.path)
    try:
        for name in list(sys.modules):
            if name == "tools" or name.startswith("tools."):
                del sys.modules[name]
        sys.path.insert(0, str(shadow_root))

        spec = importlib.util.spec_from_file_location(probe_name, module_path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[probe_name] = module
        with pytest.raises(ModuleNotFoundError, match="totally_missing_unrelated_dep") as excinfo:
            spec.loader.exec_module(module)
        assert excinfo.value.name == "totally_missing_unrelated_dep"
    finally:
        sys.path[:] = saved_path
        sys.modules.pop(probe_name, None)
        for name in list(sys.modules):
            if name == "tools" or name.startswith("tools."):
                del sys.modules[name]
        sys.modules.update(saved)


def test_collect_triage_block_from_artifacts(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "stranske/Workflows")
    artifacts_root = tmp_path / "gate_artifacts"
    runtime_dir = artifacts_root / "downloads" / "coverage" / "runtimes" / "3.12"
    runtime_dir.mkdir(parents=True)

    summary_payload = {
        "checks": {
            "type_check": {"outcome": "failure"},
            "tests": {"outcome": "failure"},
            "coverage_minimum": {"outcome": "failure"},
        }
    }
    (runtime_dir / "summary.json").write_text(
        json.dumps(summary_payload),
        encoding="utf-8",
    )

    junit_payload = """<?xml version="1.0" encoding="utf-8"?>
<testsuite tests="1" failures="1">
  <testcase classname="tests.test_demo" name="test_import" file="src/app.py" line="12">
    <failure message="ImportError: No module named foo">Traceback (most recent call last):
ImportError: No module named foo</failure>
  </testcase>
</testsuite>
"""
    (runtime_dir / "pytest-junit.xml").write_text(junit_payload, encoding="utf-8")

    head_sha = "a" * 40
    triage_block = post_ci_summary._collect_triage_block(artifacts_root, head_sha=head_sha)
    triage_text = "\n".join(triage_block)

    assert "Failure triage" in triage_text
    assert "error_type: mypy" in triage_text
    assert "error_type: pytest" in triage_text
    assert "error_type: coverage" in triage_text
    assert "error_type: import_error" in triage_text
    for anchor in ("type-errors", "test-failures", "coverage-failures", "import-errors"):
        path = f"docs/CI_FAILURE_PLAYBOOK.md#{anchor}"
        assert (
            f"playbook_url: [{path}](https://github.com/stranske/Workflows/blob/{head_sha}/{path})"
            in triage_text
        )


def test_playbook_link_preserves_absolute_url_and_rejects_unsafe_relative_path(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "stranske/Workflows")
    for url in ("https://example.com/guide#section", "http://example.com/guide"):
        assert post_ci_summary._playbook_link(url, "a" * 40) == f"[playbook]({url})"
    for url in (
        "docs/../private.md",
        "javascript:alert(1)",
        "//example.com/guide",
        "https://example.com/guide)evil",
        "https://user:secret@example.com/guide",
        "https://example.com:abc/guide",
        "https://example.com:99999/guide",
    ):
        assert post_ci_summary._playbook_link(url, "a" * 40) == "unavailable playbook URL"


def test_playbook_link_rejects_malformed_server_ports(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "stranske/Workflows")
    for server in ("https://github.example:abc", "https://github.example:99999"):
        monkeypatch.setenv("GITHUB_SERVER_URL", server)
        assert (
            post_ci_summary._playbook_link("docs/CI_FAILURE_PLAYBOOK.md", "a" * 40)
            == "unavailable playbook URL"
        )


def test_playbook_link_falls_back_to_main_without_valid_head(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "stranske/Workflows")
    url = "docs/CI_FAILURE_PLAYBOOK.md#type-errors"
    assert post_ci_summary._playbook_link(url, "not-a-sha") == (
        f"[{url}](https://github.com/stranske/Workflows/blob/main/{url})"
    )


def test_display_helpers_prioritize_and_render_all_state_families() -> None:
    assert post_ci_summary._badge(None) == "⏳"
    assert post_ci_summary._badge("cancelled") == "❌"
    assert post_ci_summary._badge("skipped") == "⏭️"
    assert post_ci_summary._display_state("TIMED_OUT") == "timed out"
    assert post_ci_summary._combine_states(["success", "queued", "failure"]) == "failure"
    assert post_ci_summary._combine_states([]) == "missing"
    assert post_ci_summary._priority("unknown") > post_ci_summary._priority("success")
    assert post_ci_summary._badge("waiting") == "⏳"
    assert post_ci_summary._display_state("  ") == "pending"
    assert post_ci_summary._priority("queued") == 1
    assert post_ci_summary._combine_states(["requested", "success"]) == "requested"
    assert post_ci_summary._combine_states(["skipped"]) == "skipped"
    assert post_ci_summary._combine_states(["other"]) == "other"


def test_required_group_loading_handles_invalid_and_valid_configurations() -> None:
    runs = _sample_runs()
    derived = post_ci_summary._load_required_groups("not-json", runs)
    assert [item["label"] for item in derived] == [
        "Core Tests (3.13)",
        "Core Tests (3.14)",
        "Docker Smoke",
        "Gate",
    ]
    configured = post_ci_summary._load_required_groups(
        json.dumps([{"name": "unit", "patterns": ["Unit"], "ignored": True}]), runs
    )
    assert configured == [{"label": "unit", "patterns": ["Unit"]}]


def test_collect_junit_failures_and_triage_limits(tmp_path: Path) -> None:
    root = tmp_path / "artifacts"
    junit = root / "downloads" / "pytest-junit.xml"
    junit.parent.mkdir(parents=True)
    junit.write_text(
        '<testcase file="tests/x.py" line="9"><failure message="bad &amp; worse">trace <b>detail</b></failure></testcase>',
        encoding="utf-8",
    )
    assert post_ci_summary._collect_junit_failures(root, 2) == [
        'File "tests/x.py", line 9',
        "bad & worse",
    ]
    assert post_ci_summary._collect_junit_failures(tmp_path / "missing", 2) == []


def test_summary_helpers_render_empty_and_docs_only_paths(tmp_path: Path, monkeypatch) -> None:
    contexts = tmp_path / "contexts.json"
    _write_json(contexts, {"contexts": [" gate ", 3]})
    monkeypatch.setenv("REQUIRED_CONTEXTS_FILE", str(contexts))
    runs = _sample_runs(
        {
            "Core Tests (3.13)": "skipped",
            "Core Tests (3.14)": "skipped",
            "Docker Smoke": "skipped",
            "Gate": "success",
        }
    )
    summary = post_ci_summary.build_summary_comment(
        runs=runs,
        head_sha=None,
        coverage_stats=None,
        coverage_section=None,
        coverage_delta={"status": "no-baseline"},
        required_groups_env=None,
    )
    assert "Docs-only change detected" in summary
    assert "base — (no baseline)" in summary
    assert "**Required contexts:** gate" in summary


def test_format_helpers_and_main_stdout_handle_non_json_environment(monkeypatch, capsys) -> None:
    assert post_ci_summary._format_percent("not-a-number") is None
    assert post_ci_summary._format_delta_pp(-2, signed=False) == "2.00 pp"
    assert post_ci_summary._format_coverage_lines({"history_len": "3"}) == []
    assert post_ci_summary._format_coverage_delta_lines({}) == []
    monkeypatch.setenv("RUNS_JSON", "not-json")
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setenv("GATE_ARTIFACTS_ROOT", "/definitely/missing")

    post_ci_summary.main()

    assert "Automated Status Summary" in capsys.readouterr().out


def test_loading_helpers_tolerate_missing_malformed_and_alternate_shapes(tmp_path: Path) -> None:
    assert post_ci_summary._load_required_contexts(tmp_path / "missing.json") == []
    malformed = tmp_path / "malformed.json"
    malformed.write_text("{", encoding="utf-8")
    assert post_ci_summary._load_required_contexts(malformed) == []
    assert post_ci_summary._load_json_from_env("[]") is None
    assert post_ci_summary._load_json_from_env("{") is None
    assert post_ci_summary._load_json_from_env('{"current": 80}') == {"current": 80}


def test_summary_helpers_reject_invalid_configuration_and_render_unusual_run_shapes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = [
        {"present": True, "display_name": "Odd", "jobs": [None, {"name": "", "status": "queued"}]},
        {"key": 4, "present": True, "jobs": "not-a-job-list"},
        {"key": "plain", "present": True, "jobs": [{"name": "Build", "status": "queued"}]},
    ]
    assert post_ci_summary._build_job_rows(runs) == [
        post_ci_summary.JobRecord("plain / Build", "queued", None, False)
    ]
    assert post_ci_summary._collect_required_segments(
        runs,
        [
            {"label": "bad", "patterns": ["["]},
            {"label": "build", "patterns": ["Build", 4]},  # type: ignore[list-item]
        ],
    ) == ["Build: ⏳ queued"]
    fallback = post_ci_summary._load_required_groups("[]", [])
    assert [group["label"] for group in fallback] == [
        "core tests (3.13)",
        "core tests (3.14)",
        "docker smoke",
        "gate",
    ]
    assert (
        post_ci_summary._load_required_groups('[null, {"label": "", "patterns": []}]', [])
        == fallback
    )

    contexts = tmp_path / "contexts.json"
    _write_json(contexts, [" one ", 2, ""])
    assert post_ci_summary._load_required_contexts(contexts) == ["one"]
    monkeypatch.setenv("GITHUB_REPOSITORY", "stranske/Workflows")
    assert post_ci_summary._playbook_link("docs/Guide.md#one", "a" * 40) == (
        "[docs/Guide.md#one](https://github.com/stranske/Workflows/blob/"
        + "a" * 40
        + "/docs/Guide.md#one)"
    )


def test_artifact_failure_collection_handles_invalid_files_and_all_failure_outcomes(
    tmp_path: Path,
) -> None:
    root = tmp_path / "artifacts"
    downloads = root / "downloads"
    downloads.mkdir(parents=True)
    (downloads / "summary.json").write_text("{", encoding="utf-8")
    records = [
        {
            "checks": {
                "type_check": {"outcome": "cancelled"},
                "tests": {"outcome": "error"},
                "coverage_minimum": {"outcome": "action_required"},
            }
        },
        {"checks": "not-an-object"},
    ]
    assert post_ci_summary._load_gate_summary_records(root) == []
    assert post_ci_summary._collect_check_failure_lines(records) == [
        "mypy type check failed",
        "= FAILURES =",
        "coverage failure: coverage minimum check failed",
    ]


def test_xml_helpers_cache_patterns_decode_attributes_and_strip_tags() -> None:
    assert list(
        post_ci_summary._iter_junit_testcase_blocks('<testcase name="x">body</testcase>')
    ) == [{"attrs": ' name="x"', "body": "body"}]
    assert list(post_ci_summary._iter_xml_tag_blocks("<failure>oops</failure>", "failure")) == [
        {"attrs": "", "body": "oops"}
    ]
    assert post_ci_summary._parse_xml_attributes('message="bad &amp; worse" kind=missing') == {
        "message": "bad & worse"
    }
    assert post_ci_summary._strip_xml_tags("a <b>bold</b> &amp; c") == "a bold & c"


def test_run_rendering_and_deduplication_cover_missing_and_jobless_records() -> None:
    runs = [
        "not-a-run",
        {"key": "absent", "present": False, "status": "queued"},
        {"key": "no-jobs", "present": True, "status": "success"},
        {
            "key": "jobs",
            "present": True,
            "display_name": "CI",
            "status": "success",
            "jobs": [
                {"name": "", "conclusion": "success"},
                {"name": "Unit", "status": "failure", "html_url": "https://logs"},
            ],
        },
    ]
    assert len(post_ci_summary._dedupe_runs(runs)) == 3
    rows = post_ci_summary._build_job_rows(runs)
    assert rows[0].highlight is True
    assert "**CI / Unit**" in rows[0].name
    assert "no jobs reported" in "\n".join(post_ci_summary._format_jobs_table([]))
    assert "queued — absent" in post_ci_summary._format_latest_runs(runs)


def test_required_segments_skip_bad_patterns_and_render_canonical_match() -> None:
    runs = _sample_runs({"Core Tests (3.13)": "success"})
    segments = post_ci_summary._collect_required_segments(
        runs,
        [
            {"label": "bad", "patterns": ["["]},
            {"label": "core", "patterns": ["Core Tests"]},
        ],
    )
    assert segments == ["Core Tests (3.13): ✅ success"]


def test_triage_and_playbook_helpers_reject_unusable_inputs(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    assert (
        post_ci_summary._playbook_link("docs/CI_FAILURE_PLAYBOOK.md", None)
        == "unavailable playbook URL"
    )
    assert post_ci_summary._format_triage_block("ordinary text") == []
    assert post_ci_summary._collect_triage_block(tmp_path / "missing") == []


def test_job_group_derivation_and_category_collection_ignore_malformed_records() -> None:
    runs = [
        "bad",
        {"present": True, "jobs": "bad"},
        {
            "present": True,
            "key": "fallback",
            "jobs": [
                None,
                {"name": 3},
                {"name": "  "},
                {"name": "Core Tests (3.13)", "status": "queued"},
            ],
        },
    ]
    groups = post_ci_summary._derive_required_groups_from_runs(runs)
    assert groups[0]["label"] == "Core Tests (3.13)"
    states = post_ci_summary._collect_category_states(runs)
    assert states["core313"] == ("fallback / Core Tests (3.13)", "queued")
    assert post_ci_summary._is_docs_only_fast_pass({}) is False


@pytest.mark.parametrize("raw", ["{}", "[null]", '[{"label": "", "patterns": ["x"]}]'])
def test_required_group_configuration_falls_back_when_no_usable_groups(raw: str) -> None:
    groups = post_ci_summary._load_required_groups(raw, [])
    assert [group["label"] for group in groups] == [
        "core tests (3.13)",
        "core tests (3.14)",
        "docker smoke",
        "gate",
    ]


def test_required_contexts_accepts_list_and_filters_blank_values(tmp_path: Path) -> None:
    config = tmp_path / "contexts.json"
    _write_json(config, ["alpha", " ", 5])
    assert post_ci_summary._load_required_contexts(config) == ["alpha"]


def test_formatting_helpers_render_complete_coverage_and_run_variants() -> None:
    assert post_ci_summary._format_coverage_lines(
        {"avg_latest": 10, "avg_delta": 0, "worst_latest": 5, "worst_delta": -1, "history_len": 2}
    ) == [
        "- Coverage (jobs): 10.00% | Δ 0.00 pp",
        "- Coverage (worst job): 5.00% | Δ -1.00 pp",
        "- Coverage history entries: 2",
    ]
    assert post_ci_summary._format_coverage_delta_lines(
        {"current": 10, "baseline": 9, "delta": 1, "drop": 0, "threshold": 1, "status": "ok"}
    ) == [
        "- Coverage delta: head 10.00% | base 9.00% | Δ +1.00 pp | drop 0.00 pp | threshold 1.00 pp | status ok"
    ]
    rendered = post_ci_summary._format_latest_runs(
        [
            {
                "present": True,
                "displayName": "Gate",
                "id": 4,
                "run_attempt": 2,
                "html_url": "https://run",
            }
        ]
    )
    assert "[Gate (#4 (attempt 2))](https://run)" in rendered


def test_main_ignores_non_list_runs_and_uses_output_path(monkeypatch, tmp_path: Path) -> None:
    output = tmp_path / "output.txt"
    monkeypatch.setenv("RUNS_JSON", "{}")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GATE_ARTIFACTS_ROOT", str(tmp_path / "missing"))
    post_ci_summary.main()
    assert output.read_text(encoding="utf-8").startswith("body<<EOF\n## Automated Status Summary")


def test_post_ci_helpers_preserve_safe_empty_and_fallback_rendering(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    downloads = artifacts / "downloads"
    downloads.mkdir(parents=True)
    (downloads / "summary.json").write_text('{"checks": {}}', encoding="utf-8")
    malformed = downloads / "malformed"
    malformed.mkdir()
    (malformed / "summary.json").write_text("{", encoding="utf-8")
    junit = downloads / "pytest-junit.xml"
    junit.write_text(
        '<testcase name="no-location"><error>plain failure</error></testcase>', encoding="utf-8"
    )

    assert post_ci_summary._load_gate_summary_records(artifacts) == [{"checks": {}}]
    assert post_ci_summary._collect_junit_failures(artifacts, 5) == ["plain failure"]
    assert post_ci_summary._collect_required_segments(
        [{"present": True, "jobs": [{"name": "Build", "status": "success"}]}],
        [{"label": "broken", "patterns": ["["]}, {"label": "missing", "patterns": ["Lint"]}],
    ) == ["missing: ⏳ pending"]
    summary = post_ci_summary.build_summary_comment(
        runs=[],
        head_sha=None,
        coverage_stats={"coverage_table_markdown": "| only | table |"},
        coverage_section="",
        coverage_delta=None,
        required_groups_env="[]",
        triage_block=["triage"],
    )
    assert "### Coverage Overview" in summary
    assert "| only | table |" in summary
    assert "triage" in summary


def test_default_required_groups_used_when_derivation_is_empty(monkeypatch) -> None:
    monkeypatch.setattr(post_ci_summary, "_derive_required_groups_from_runs", lambda _runs: [])
    assert post_ci_summary._load_required_groups(None, []) == post_ci_summary._copy_required_groups(
        post_ci_summary.DEFAULT_REQUIRED_JOB_GROUPS
    )
    assert post_ci_summary._load_required_groups("{", []) == post_ci_summary._copy_required_groups(
        post_ci_summary.DEFAULT_REQUIRED_JOB_GROUPS
    )
    assert post_ci_summary._load_required_groups("{}", []) == post_ci_summary._copy_required_groups(
        post_ci_summary.DEFAULT_REQUIRED_JOB_GROUPS
    )
    assert post_ci_summary._load_required_groups("[]", []) == post_ci_summary._copy_required_groups(
        post_ci_summary.DEFAULT_REQUIRED_JOB_GROUPS
    )


def test_derive_required_groups_skips_duplicate_casefold_matches() -> None:
    runs = [
        {
            "jobs": [
                {"name": "Core Tests (3.13)"},
                {"name": "core tests (3.13)"},
                {"name": "Unrelated Job"},
            ]
        }
    ]
    groups = post_ci_summary._derive_required_groups_from_runs(runs)
    assert groups[0]["patterns"] == [r"^Core\ Tests\ \(3\.13\)$"]


def test_load_required_groups_skips_empty_pattern_lists() -> None:
    raw = json.dumps(
        [
            {"label": "empty", "patterns": ["", None]},
            {"label": "ok", "patterns": ["Unit"]},
            {"name": "alias", "patterns": ["Lint"]},
        ]
    )
    groups = post_ci_summary._load_required_groups(raw, [])
    assert groups == [
        {"label": "ok", "patterns": ["Unit"]},
        {"label": "alias", "patterns": ["Lint"]},
    ]


def test_append_helpers_respect_limits_and_blank_lines() -> None:
    lines: list[str] = []
    post_ci_summary._append_line(lines, "  keep  ", 1)
    post_ci_summary._append_line(lines, "ignored", 1)
    post_ci_summary._append_line(lines, "   ", 5)
    assert lines == ["keep"]
    more: list[str] = []
    post_ci_summary._append_text(more, "a\n\nb\nc", 2)
    assert more == ["a", "b"]


def test_junit_collection_skips_unreadable_files_and_honors_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    unreadable = downloads / "pytest-junit.xml"
    unreadable.write_text(
        '<testcase file="z.py"><failure message="leak">x</failure></testcase>', encoding="utf-8"
    )
    original_read_text = Path.read_text

    def read_text(path: Path, *args, **kwargs) -> str:
        if path == unreadable:
            raise OSError("permission denied")
        return original_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    assert post_ci_summary._collect_junit_failures(tmp_path, 5) == []

    readable = downloads / "nested"
    readable.mkdir()
    (readable / "pytest-junit.xml").write_text(
        '<testcase file="a.py" line="1"><failure message="one">body</failure>'
        '<error message="two">more</error></testcase>'
        '<testcase file="b.py"><failure message="three">x</failure></testcase>',
        encoding="utf-8",
    )
    assert post_ci_summary._collect_junit_failures(tmp_path, 3) == [
        'File "a.py", line 1',
        "one",
        "body",
    ]


def test_check_failure_lines_and_gate_summary_edge_cases(tmp_path: Path) -> None:
    assert post_ci_summary._load_gate_summary_records(tmp_path) == []
    assert post_ci_summary._collect_check_failure_lines(
        [
            {"checks": "bad"},
            {
                "checks": {
                    "type_check": {"outcome": "success"},
                    "tests": "bad",
                    "coverage_minimum": {"outcome": "cancelled"},
                }
            },
        ]
    ) == ["coverage failure: coverage minimum check failed"]


def test_playbook_link_rejects_control_chars_and_unsafe_server(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "stranske/Workflows")
    assert (
        post_ci_summary._playbook_link("https://example.com/a b", None)
        == "unavailable playbook URL"
    )
    monkeypatch.setenv("GITHUB_SERVER_URL", "ftp://github.com")
    assert (
        post_ci_summary._playbook_link("docs/CI_FAILURE_PLAYBOOK.md", "a" * 40)
        == "unavailable playbook URL"
    )
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://user:pass@github.com")
    assert (
        post_ci_summary._playbook_link("docs/CI_FAILURE_PLAYBOOK.md", "a" * 40)
        == "unavailable playbook URL"
    )


def test_format_triage_includes_files_and_playbook(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "stranske/Workflows")
    finding = type(
        "Finding",
        (),
        {
            "error_type": "pytest",
            "root_cause": "assert failed",
            "suggested_fix": "fix test",
            "relevant_files": ["tests/a.py"],
            "playbook_url": "docs/CI_FAILURE_PLAYBOOK.md#test-failures",
        },
    )()
    report = type("Report", (), {"findings": [finding], "summary": "one finding"})()
    monkeypatch.setattr(post_ci_summary, "triage_ci_failure", lambda _text: report)
    lines = post_ci_summary._format_triage_block("= FAILURES =", head_sha="b" * 40)
    assert "relevant_files: tests/a.py" in "\n".join(lines)
    assert "playbook_url:" in "\n".join(lines)


def test_collect_triage_dedupes_and_stops_at_limit(tmp_path: Path, monkeypatch) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    _write_json(
        downloads / "summary.json",
        {"checks": {"tests": {"outcome": "failure"}, "type_check": {"outcome": "failure"}}},
    )
    (downloads / "pytest-junit.xml").write_text(
        "".join(
            f'<testcase name="t{i}"><failure message="fail-{i}">x</failure></testcase>'
            for i in range(5)
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        post_ci_summary,
        "_format_triage_block",
        lambda text, head_sha=None: [f"lines={len(text.splitlines())}"],
    )
    assert post_ci_summary._collect_triage_block(tmp_path) == ["lines=8"]


def test_collect_triage_breaks_when_dedupe_hits_hard_limit(tmp_path: Path, monkeypatch) -> None:
    """Hit the dedupe ``break`` when unique failure lines reach the hard limit."""
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    _write_json(downloads / "summary.json", {"checks": {}})
    unique_lines = [f"unique-failure-{index}" for index in range(250)]
    monkeypatch.setattr(
        post_ci_summary,
        "_collect_check_failure_lines",
        lambda _records: list(unique_lines),
    )
    monkeypatch.setattr(post_ci_summary, "_collect_junit_failures", lambda _root, _limit: [])
    captured: dict[str, str] = {}

    def _capture(text: str, head_sha=None) -> list[str]:
        captured["text"] = text
        return ["triaged"]

    monkeypatch.setattr(post_ci_summary, "_format_triage_block", _capture)
    assert post_ci_summary._collect_triage_block(tmp_path) == ["triaged"]
    assert len(captured["text"].splitlines()) == 200


def test_dedupe_runs_handles_non_string_keys_and_state_replacement() -> None:
    runs = [
        "skip",
        {"key": 7, "present": True, "status": "success"},
        {"key": 7, "present": True, "status": "failure"},
        {"key": None, "present": True, "status": "queued"},
        {"key": "  ", "present": True, "status": "success"},
        {"key": "gate", "present": True, "conclusion": None, "status": None},
        {"key": "gate", "present": True, "status": "queued"},
    ]
    deduped = post_ci_summary._dedupe_runs(runs)
    assert any(run.get("key") == 7 and run.get("status") == "failure" for run in deduped)
    assert any(run.get("key") == "gate" and run.get("status") == "queued" for run in deduped)
    assert sum(1 for run in deduped if run.get("key") in {None, "  "}) == 2


def test_required_segments_skip_blank_labels_and_duplicate_names() -> None:
    runs = [
        "not-a-mapping",
        {"present": False, "jobs": [{"name": "Lint", "conclusion": "failure"}]},
        {
            "present": True,
            "jobs": [
                {"name": "Lint", "conclusion": "success"},
                {"name": "lint", "conclusion": "failure"},
                {"name": "", "conclusion": "success"},
            ],
        },
        {"present": True, "jobs": "bad"},
    ]
    segments = post_ci_summary._collect_required_segments(
        runs,
        [
            {"label": "  ", "patterns": ["Lint"]},
            {"label": "lint-group", "patterns": [1, "Lint"]},
        ],
    )
    assert segments == ["Lint: ❌ failure"]


def test_build_summary_coverage_section_alone_adds_overview_header(monkeypatch) -> None:
    """Coverage section with no stats/delta/table must still open the Overview block."""
    monkeypatch.setattr(post_ci_summary, "_is_docs_only_fast_pass", lambda _states: False)
    monkeypatch.setattr(post_ci_summary, "_load_required_contexts", lambda _path=None: [])
    summary = post_ci_summary.build_summary_comment(
        runs=[],
        head_sha=None,
        coverage_stats=None,
        coverage_section="section-only notes",
        coverage_delta=None,
        required_groups_env="[]",
    )
    assert "### Coverage Overview" in summary
    assert "section-only notes" in summary
    assert "Docs-only" not in summary


def test_build_summary_docs_only_and_coverage_section_only(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        post_ci_summary,
        "_is_docs_only_fast_pass",
        lambda _states: True,
    )
    monkeypatch.setattr(post_ci_summary, "_load_required_contexts", lambda _path=None: [])
    summary = post_ci_summary.build_summary_comment(
        runs=_sample_runs(
            {
                "Core Tests (3.13)": "skipped",
                "Core Tests (3.14)": "skipped",
                "Docker Smoke": "skipped",
            }
        ),
        head_sha=None,
        coverage_stats=None,
        coverage_section="section only",
        coverage_delta={"status": "no-baseline", "current": 10},
        required_groups_env=None,
    )
    assert "Docs-only change detected; heavy checks skipped." in summary
    assert "Docs-only fast-pass: coverage artifacts were not refreshed for this run." in summary
    assert "base — (no baseline)" in summary
    assert "section only" in summary

    monkeypatch.setattr(post_ci_summary, "_is_docs_only_fast_pass", lambda _states: False)
    summary_note_only = post_ci_summary.build_summary_comment(
        runs=[],
        head_sha=None,
        coverage_stats=None,
        coverage_section="",
        coverage_delta=None,
        required_groups_env="[]",
    )
    assert "### Coverage Overview" not in summary_note_only
    assert "Docs-only change detected" not in summary_note_only


def test_category_states_prefer_higher_priority_and_docs_only_requires_skipped() -> None:
    runs = [
        {
            "present": True,
            "displayName": "CI",
            "jobs": [
                {"name": "Core Tests (3.13)", "conclusion": "success"},
                {"name": "Core Tests (3.13)", "conclusion": "failure"},
                {"name": "Core Tests (3.14)", "conclusion": "skipped"},
                {"name": "Docker Smoke", "conclusion": "success"},
            ],
        }
    ]
    states = post_ci_summary._collect_category_states(runs)
    assert states["core313"][1] == "failure"
    assert post_ci_summary._is_docs_only_fast_pass(states) is False
    skipped_only = {
        "core313": ("a", "skipped"),
        "core314": ("b", "skipped"),
        "docker": ("c", None),
    }
    assert post_ci_summary._is_docs_only_fast_pass(skipped_only) is False


def test_badge_unknown_state_renders_pending_hourglass() -> None:
    assert post_ci_summary._badge("mystery") == "⏳"


def test_derive_and_category_skip_non_sequence_jobs() -> None:
    runs = [{"jobs": {"name": "Gate"}}, {"present": True, "jobs": {"name": "Gate"}}]
    assert [
        group["label"] for group in post_ci_summary._derive_required_groups_from_runs(runs)
    ] == ["core tests (3.13)", "core tests (3.14)", "docker smoke", "gate"]
    assert post_ci_summary._collect_category_states(runs) == {}


def test_required_contexts_ignores_non_iterable_payload(tmp_path: Path) -> None:
    config = tmp_path / "contexts.json"
    _write_json(config, {"required_contexts": 5})
    assert post_ci_summary._load_required_contexts(config) == []


def test_collect_triage_returns_empty_when_no_failure_lines(tmp_path: Path) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    _write_json(downloads / "summary.json", {"checks": {"tests": {"outcome": "success"}}})
    assert post_ci_summary._collect_triage_block(tmp_path) == []


def test_build_summary_coverage_section_without_other_coverage(monkeypatch) -> None:
    monkeypatch.setattr(post_ci_summary, "_is_docs_only_fast_pass", lambda _states: True)
    monkeypatch.setattr(post_ci_summary, "_load_required_contexts", lambda _path=None: ["ctx"])
    summary = post_ci_summary.build_summary_comment(
        runs=[],
        head_sha=None,
        coverage_stats=None,
        coverage_section="",
        coverage_delta=None,
        required_groups_env="[]",
    )
    assert "### Coverage Overview" in summary
    assert "Docs-only fast-pass" in summary
    assert "**Required contexts:** ctx" in summary


def test_category_states_keep_worse_state_when_later_job_is_weaker() -> None:
    runs = [
        {
            "present": True,
            "displayName": "CI",
            "jobs": [
                {"name": "Core Tests (3.13)", "conclusion": "failure"},
                {"name": "Core Tests (3.13)", "conclusion": "success"},
                {"name": "Core Tests (3.14)", "conclusion": "skipped"},
                {"name": "Docker Smoke", "conclusion": "skipped"},
            ],
        }
    ]
    states = post_ci_summary._collect_category_states(runs)
    assert states["core313"][1] == "failure"


def test_dedupe_runs_keeps_present_over_absent_and_equal_priority() -> None:
    runs = [
        {"key": "gate", "present": True, "status": "failure"},
        {"key": "gate", "present": False, "status": "success"},
        {"key": "ci", "present": True, "status": "failure"},
        {"key": "ci", "present": True, "status": "success"},
    ]
    deduped = post_ci_summary._dedupe_runs(runs)
    by_key = {run["key"]: run for run in deduped}
    assert by_key["gate"]["present"] is True
    assert by_key["gate"]["status"] == "failure"
    assert by_key["ci"]["status"] == "failure"


def test_build_summary_skips_non_string_coverage_table_and_empty_required(
    monkeypatch,
) -> None:
    monkeypatch.setattr(post_ci_summary, "_is_docs_only_fast_pass", lambda _states: False)
    monkeypatch.setattr(post_ci_summary, "_load_required_contexts", lambda _path=None: [])
    monkeypatch.setattr(post_ci_summary, "_load_required_groups", lambda *_a, **_k: [])
    summary = post_ci_summary.build_summary_comment(
        runs=[],
        head_sha="abc",
        coverage_stats={"coverage_table_markdown": 12},
        coverage_section="",
        coverage_delta=None,
        required_groups_env="[]",
    )
    assert "**Head SHA:** abc" in summary
    assert "**Required:**" not in summary
    # Non-string coverage_table_markdown must not become a coverage block.
    assert "### Coverage Overview" not in summary


def test_load_gate_summary_skips_non_object_json(tmp_path: Path) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    (downloads / "summary.json").write_text('["not", "an", "object"]', encoding="utf-8")
    (downloads / "ok" / "summary.json").parent.mkdir()
    (downloads / "ok" / "summary.json").write_text('{"checks": {}}', encoding="utf-8")

    assert post_ci_summary._load_gate_summary_records(tmp_path) == [{"checks": {}}]


def test_junit_failure_skips_empty_body_when_message_present(tmp_path: Path) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    (downloads / "pytest-junit.xml").write_text(
        '<testcase name="t"><failure message="boom"></failure></testcase>',
        encoding="utf-8",
    )
    assert post_ci_summary._collect_junit_failures(tmp_path, 5) == ["boom"]


def test_format_triage_omits_playbook_when_absent(monkeypatch) -> None:
    finding = type(
        "Finding",
        (),
        {
            "error_type": "import",
            "root_cause": "missing module",
            "suggested_fix": "install dep",
            "relevant_files": [],
            "playbook_url": None,
        },
    )()
    report = type("Report", (), {"findings": [finding], "summary": "one finding"})()
    monkeypatch.setattr(post_ci_summary, "triage_ci_failure", lambda _text: report)
    lines = post_ci_summary._format_triage_block("= FAILURES =")
    joined = "\n".join(lines)
    assert "error_type: import" in joined
    assert "playbook_url:" not in joined


def test_required_segments_skip_non_sequence_jobs_and_unmatched_groups() -> None:
    runs = [
        {"present": True, "jobs": {"not": "a-sequence"}},
        {
            "present": True,
            "jobs": [{"name": "Unit", "conclusion": "success"}],
        },
    ]
    segments = post_ci_summary._collect_required_segments(
        runs,
        [
            {"label": "unit-group", "patterns": ["Unit"]},
            {"label": "missing-group", "patterns": ["Lint"]},
        ],
    )
    assert segments == [
        "Unit: ✅ success",
        "missing-group: ⏳ pending",
    ]


def test_required_segments_skips_jobs_that_stop_being_sequences() -> None:
    """Cover the inner jobs Sequence re-check when a run mutates between passes.

    ``job_sources`` retains runs whose ``jobs`` were a Sequence at filter time.
    The later loop re-reads ``jobs``; if that value is no longer a Sequence the
    defensive ``continue`` must skip it (otherwise ``for job in <int>`` TypeErrors).
    """

    class FlipJobs(dict):
        def __init__(self) -> None:
            super().__init__(present=True)
            self._jobs_reads = 0

        def get(self, key, default=None):  # noqa: ANN001
            if key == "jobs":
                self._jobs_reads += 1
                if self._jobs_reads == 1:
                    return [{"name": "Unit", "conclusion": "success"}]
                return 123
            return super().get(key, default)

    segments = post_ci_summary._collect_required_segments(
        [FlipJobs()],
        [{"label": "unit-group", "patterns": ["Unit"]}],
    )
    assert segments == ["unit-group: ⏳ pending"]


def test_required_segments_deduplicates_case_insensitive_job_names() -> None:
    runs = [
        {
            "present": True,
            "jobs": [
                {"name": "Build", "conclusion": "success"},
                {"name": "BUILD", "status": "queued"},
            ],
        }
    ]

    assert post_ci_summary._collect_required_segments(
        runs, [{"label": "Compile", "patterns": ["build"]}]
    ) == ["Build: ⏳ queued"]
    assert post_ci_summary._collect_required_segments(
        runs, [{"label": "Compile", "patterns": ["build"], "require_all": True}]
    ) == ["Compile: ⏳ queued"]


def test_cancelled_pytest_receipts_do_not_report_test_failures(tmp_path: Path) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    # Workflows #5202's two downloaded runtime summaries each reported cancelled.
    for name in ("3.13", "3.14"):
        runtime = downloads / name
        runtime.mkdir()
        (runtime / "summary.json").write_text(
            '{"checks":{"tests":{"outcome":"cancelled","tool":"pytest"}}}',
            encoding="utf-8",
        )
    assert post_ci_summary._collect_triage_block(tmp_path) == []

    (downloads / "3.14" / "summary.json").write_text(
        '{"checks":{"tests":{"outcome":"failure","tool":"pytest"}}}',
        encoding="utf-8",
    )
    assert "  root_cause: Pytest reported failing tests." in post_ci_summary._collect_triage_block(
        tmp_path
    )


@pytest.mark.parametrize(
    ("primary", "grammar", "expected"),
    [
        ("success", "success", "✅ success"),
        ("success", "failure", "❌ failure"),
        ("failure", "in_progress", "❌ failure"),
        ("success", "cancelled", "❌ cancelled"),
        ("success", "in_progress", "⏳ in progress"),
        ("skipped", "skipped", "⏭️ skipped"),
        ("success", "skipped", "⏭️ skipped"),
        ("success", None, "⏳ pending"),
    ],
)
def test_gate_required_group_reports_actual_python_matrix_legs(
    primary: str, grammar: str | None, expected: str
) -> None:
    # Use the two nested job names actually published on Workflows #5211.
    runs = _sample_runs(
        {
            "python ci / python 3.13": primary,
            "python ci grammar / python 3.13": grammar,
            "python ci / python 3.14": "success",
            "python ci grammar / python 3.14": "success",
            "python ci / lint-format (3.14)": "failure",
        }
    )
    groups = post_ci_summary._load_required_groups(None, runs)
    segments = post_ci_summary._collect_required_segments(runs, groups)
    assert segments[:2] == [f"core tests (3.13): {expected}", "core tests (3.14): ✅ success"]


def test_gate_required_groups_keep_single_matrix_and_explicit_override() -> None:
    runs = _sample_runs(
        {
            "python ci / python 3.14": "success",
            "project lint": "failure",
        }
    )
    groups = post_ci_summary._load_required_groups(None, runs)
    assert post_ci_summary._collect_required_segments(runs, groups)[:2] == [
        "core tests (3.13): ⏳ pending",
        "core tests (3.14): ✅ success",
    ]

    override = '[{"label": "Override", "patterns": ["^project lint$"]}]'
    groups = post_ci_summary._load_required_groups(override, runs)
    assert post_ci_summary._collect_required_segments(runs, groups) == ["project lint: ❌ failure"]


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "post_ci_summary"


def _recorded_failed_gate_runs() -> list[dict[str, object]]:
    """Gate jobs of stranske/Counter_Risk run 51741446729 (2026-12-25), logs recorded."""

    mypy_log = str(FIXTURES / "uv-unsolvable-typecheck-mypy.log")
    py313_log = str(FIXTURES / "uv-unsolvable-python-3.13.log")
    return [
        {
            "key": "gate",
            "displayName": "Gate",
            "present": True,
            "id": 51741446729,
            "run_attempt": 1,
            "conclusion": "failure",
            "status": "completed",
            "html_url": "https://github.com/stranske/Counter_Risk/actions/runs/51741446729",
            "jobs": [
                {
                    "name": "Python CI / typecheck-mypy",
                    "conclusion": "failure",
                    "status": "completed",
                    "log_file": mypy_log,
                },
                {
                    "name": "Python CI / python 3.13",
                    "conclusion": "failure",
                    "status": "completed",
                    "log_file": py313_log,
                },
                {"name": "Docs guard", "conclusion": "success", "status": "completed"},
            ],
        }
    ]


def test_summary_names_first_error_for_failed_job() -> None:
    statuses = [
        {
            "context": "Gate / gate",
            "state": "pending",
            "description": "Gate status pending",
        },
        {
            "context": "renovate/stability-days",
            "state": "pending",
            "description": "Updates have not met minimum release age requirement",
        },
        {"context": "ci/other", "state": "success", "description": "fine"},
    ]

    summary = post_ci_summary.build_summary_comment(
        runs=_recorded_failed_gate_runs(),
        head_sha="80c000e0c1aae9616cb22b678660337d6fe33910",
        coverage_stats=None,
        coverage_section=None,
        coverage_delta=None,
        required_groups_env=None,
        commit_statuses=statuses,
        mergeable={"mergeable": True, "mergeable_state": "blocked", "base_ref": "main"},
        gate_verdict={"state": "failure", "description": "Python CI failed"},
    )

    assert summary.startswith(post_ci_summary.BLOCKER_HEADING)
    block = summary.split("## Automated Status Summary", 1)[0]
    assert "error: No solution found when resolving dependencies" in block
    assert "types-pyyaml" in block
    assert "6.0.12.20261220" in block
    assert "6.0.12.20261122" in block
    # Both jobs share one first error, so it is printed once for the group.
    assert block.count("No solution found when resolving dependencies") == 1
    assert "**Python CI / typecheck-mypy**, **Python CI / python 3.13** fail" in block
    assert "##[error]" not in block
    assert "Docs guard" not in block
    # Each failing or pending status keeps its own text; the stale Gate row is replaced.
    assert (
        "Status **renovate/stability-days** is pending: "
        "Updates have not met minimum release age requirement"
    ) in block
    assert "Status **Gate / gate** is failure: Python CI failed" in block
    assert "Gate status pending" not in block
    assert "ci/other" not in block
    assert "conflicts" not in block


def test_summary_has_no_block_when_green() -> None:
    runs = _sample_runs()
    summary = post_ci_summary.build_summary_comment(
        runs=runs,
        head_sha="abc123",
        coverage_stats=None,
        coverage_section=None,
        coverage_delta=None,
        required_groups_env=None,
        commit_statuses=[
            {"context": "Gate / gate", "state": "success", "description": "All checks passed"}
        ],
        check_runs=[{"name": "CodeRabbit", "status": "completed", "conclusion": "skipped"}],
        mergeable={"mergeable": True, "mergeable_state": "clean", "base_ref": "main"},
    )

    assert "Why this pull request is not merged" not in summary
    assert summary.startswith("## Automated Status Summary")


def test_summary_block_lists_merge_conflict_waiting_job_and_check(tmp_path: Path) -> None:
    log = tmp_path / "job.log"
    log.write_text("2026-12-25T00:00:00.0Z FAILED tests/test_x.py::test_y\n" + "x" * 900 + "\n")
    runs = _sample_runs({"Core Tests (3.13)": "failure"})
    runs[0]["jobs"][0]["log_file"] = str(log)  # type: ignore[index]
    runs[0]["jobs"].append(  # type: ignore[union-attr]
        {"name": "Docker Smoke", "conclusion": None, "status": "in_progress"}
    )
    summary = post_ci_summary.build_summary_comment(
        runs=runs,
        head_sha="abc123",
        coverage_stats=None,
        coverage_section=None,
        coverage_delta=None,
        required_groups_env=None,
        check_runs=[{"name": "Verifier", "status": "queued", "conclusion": None}],
        mergeable={"mergeable": False, "mergeable_state": "dirty", "base_ref": "main"},
    )

    block = summary.split("## Automated Status Summary", 1)[0]
    assert "FAILED tests/test_x.py::test_y" in block
    error_lines = [line for line in block.splitlines() if line.startswith("  FAILED")]
    assert error_lines
    assert len(block.split("```text", 1)[1].split("```", 1)[0]) <= 1220
    assert "**Docker Smoke** has not finished" in block
    assert "Check **Verifier** is queued" in block
    assert "The branch conflicts with `main`" in block


def test_main_reads_blocker_inputs_from_environment(monkeypatch, capsys) -> None:
    monkeypatch.setenv("RUNS_JSON", json.dumps(_recorded_failed_gate_runs()))
    monkeypatch.setenv("COMMIT_STATUSES_JSON", json.dumps([{"context": "x", "state": "error"}]))
    monkeypatch.setenv("CHECK_RUNS_JSON", "not json")
    monkeypatch.setenv("MERGEABLE_JSON", json.dumps({"mergeable_state": "dirty"}))
    monkeypatch.setenv("GATE_STATE", "failure")
    monkeypatch.setenv("GATE_DESCRIPTION", "Python CI failed")
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setenv("GATE_ARTIFACTS_ROOT", "/nonexistent")

    post_ci_summary.main()

    out = capsys.readouterr().out
    assert out.startswith(post_ci_summary.BLOCKER_HEADING)
    assert "types-pyyaml==6.0.12.20261122" in out
    assert "Status **x** is error: no description" in out
    assert "Status **Gate / gate** is failure: Python CI failed" in out
    assert "The branch conflicts with `main`" in out


def test_first_log_error_strips_ansi_and_handles_missing_matches(tmp_path: Path) -> None:
    colored = (
        "2026-12-25T06:48:01.889Z \x1b[1;31merror:\x1b[0m No solution found\n"
        "2026-12-25T06:48:01.890Z \x1b[33m  cause: pkg==2.0 conflicts with pkg==1.0\x1b[0m\n"
        "2026-12-25T06:48:01.891Z   detail: pin mismatch\n"
    )
    excerpt = post_ci_summary._first_log_error(colored)
    assert excerpt == (
        "error: No solution found\n"
        "  cause: pkg==2.0 conflicts with pkg==1.0\n"
        "  detail: pin mismatch"
    )
    assert post_ci_summary._first_log_error("2026-12-25T00:00:00Z all lines ok\n") is None

    # Unreadable log file and malformed blocker inputs fall back safely.
    missing_log = str(tmp_path / "does-not-exist.log")
    runs: list[dict[str, object]] = [
        {"present": True, "jobs": "not-a-sequence"},
        {
            "present": True,
            "jobs": [
                "not-a-job",
                {"name": "Completed Without Conclusion", "status": "completed", "conclusion": None},
                {"name": "Missing Log Job", "conclusion": "failure", "log_file": missing_log},
            ],
        },
    ]
    lines = post_ci_summary._collect_blocker_section(
        runs,
        commit_statuses=[
            {"context": "Gate / gate", "state": "failure", "description": "Real failure"}
        ],
        check_runs=[
            "not-a-check",
            {"name": "Pass", "status": "completed", "conclusion": "success"},
        ],  # type: ignore[list-item]
        gate_verdict={"state": "", "description": ""},
    )
    rendered = "\n".join(lines)
    assert "**Missing Log Job** fails; no log line starts with" in rendered
    assert "Status **Gate / gate** is failure: Real failure" in rendered
    assert post_ci_summary._load_json_list_from_env("{}") == []


def test_blocker_section_prioritizes_extracted_errors_and_omits_cascading_summary() -> None:
    runs = _recorded_failed_gate_runs()
    jobs = runs[0]["jobs"]
    assert isinstance(jobs, list)
    # Place the completed Gate aggregator `summary` job and a cancelled sibling
    # before the failing jobs with real log errors (as Maint 46 observes).
    jobs.insert(0, {"name": "summary", "conclusion": "failure", "status": "completed"})
    jobs.insert(
        1,
        {"name": "Python CI / python 3.14", "conclusion": "cancelled", "status": "completed"},
    )

    lines = post_ci_summary._collect_blocker_section(["not-a-run", *runs])  # type: ignore[list-item]
    rendered = "\n".join(lines)
    assert "**summary**" not in rendered
    error_pos = rendered.index("error: No solution found when resolving dependencies")
    cancelled_pos = rendered.index("**Python CI / python 3.14** fails; no log line starts with")
    assert error_pos < cancelled_pos

    # If `summary` is the only failed job, it must still be reported.
    sole_summary_runs = _sample_runs({"Core Tests (3.13)": "success", "summary": "failure"})
    sole_lines = post_ci_summary._collect_blocker_section(sole_summary_runs)
    assert any("**summary** fails; no log line starts with" in line for line in sole_lines)


def _case_variant_lint_runs() -> list[dict[str, object]]:
    return [
        {
            "present": True,
            "jobs": [
                {"name": "Lint (py3.11)", "conclusion": "success"},
                {"name": "LINT (py3.11)", "conclusion": "failure"},
                {"name": "lint (py3.12)", "conclusion": "success"},
            ],
        }
    ]


def test_required_segment_display_name_is_first_match_among_case_variants() -> None:
    """The canonical display name is the first matched job, whatever later case variants say.

    Note on coverage: the de-duplication loop in ``_collect_required_segments`` breaks after
    its first candidate, so ``seen`` is always empty when tested. Its ``continue`` (line 770)
    and loop-exhausted exit (767->774) are unreachable from any input; only a production
    change could make them coverable. This test pins the observable behaviour instead.
    """
    segments = post_ci_summary._collect_required_segments(
        _case_variant_lint_runs(), [{"label": "Lint", "patterns": ["lint"]}]
    )

    # The failure from the case-variant duplicate still drives the combined state.
    assert segments == ["Lint (py3.11): ❌ failure"]


def test_required_segment_require_all_keeps_group_label_over_matched_names() -> None:
    segments = post_ci_summary._collect_required_segments(
        _case_variant_lint_runs(),
        [{"label": "Lint", "patterns": ["lint"], "require_all": True}],
    )

    assert segments == ["Lint: ❌ failure"]


def test_required_segment_without_match_falls_back_to_group_label() -> None:
    segments = post_ci_summary._collect_required_segments(
        _case_variant_lint_runs(), [{"label": "Docs", "patterns": ["docs"]}]
    )

    assert segments == ["Docs: ⏳ pending"]


def test_blocker_section_states_the_facts(tmp_path: Path) -> None:
    pytest_log = tmp_path / "pytest-failure-long.log"
    pytest_log.write_text(
        "\n".join(
            [
                "2026-12-28T01:00:01.0Z FAILED tests/tools/test_widget.py::test_reports_expected_value",
                "2026-12-28T01:00:01.1Z E   AssertionError: widget mismatch in src/widgets/widget.py",
                "2026-12-28T01:00:01.2Z E   expected: 42",
                "2026-12-28T01:00:01.3Z E   actual: 7",
                "2026-12-28T01:00:01.4Z E   detail: " + ("x" * 1250),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    runs: list[dict[str, object]] = [
        {
            "present": True,
            "jobs": [
                {
                    "name": "python ci / tests",
                    "conclusion": "failure",
                    "status": "completed",
                    "log_file": str(pytest_log),
                }
            ],
        }
    ]
    source_issue = {
        "read": True,
        "number": 6400,
        "state": "closed",
        "closed_by_pr": 6399,
    }
    lines = post_ci_summary._collect_blocker_section(
        runs,
        pr_files=["src/widgets/widget.py", "README.md"],
        source_issue=source_issue,
    )
    rendered = "\n".join(lines)
    assert post_ci_summary.BLOCKER_HEADING in rendered
    assert "tests/tools/test_widget.py::test_reports_expected_value" in rendered
    assert "`src/widgets/widget.py`" in rendered
    assert "Source issue #6400 is closed; PR #6399 closed it." in rendered
    assert "detail: " in rendered
    assert rendered.count("x") >= 1000
    assert "…" in rendered
    assert "changed" not in rendered.casefold()
    assert "test file" not in rendered.casefold()


@pytest.mark.parametrize(
    "log_name",
    ["pytest-failure-summary-boundary.log", "pytest-failure-step-boundary.txt"],
    ids=["pytest-summary", "actions-step"],
)
def test_failing_test_text_stops_at_the_pytest_summary(log_name: str) -> None:
    runs: list[dict[str, object]] = [
        {
            "present": True,
            "jobs": [
                {
                    "name": "python ci / tests",
                    "conclusion": "failure",
                    "status": "completed",
                    "log_file": str(FIXTURES / log_name),
                }
            ],
        }
    ]
    lines = post_ci_summary._collect_blocker_section(runs, pr_files=[], source_issue=None)
    rendered = "\n".join(lines)
    assert "tests/tools/test_widget.py::test_reports_expected_value" in rendered
    assert "AssertionError: widget mismatch" in rendered
    assert "= widget mismatch details =" in rendered
    assert "short test summary info" not in rendered
    assert "1 failed in 0.12s" not in rendered
    assert "Publish test results" not in rendered
    assert "unrelated step" not in rendered
    assert "##[" not in rendered


def test_failing_test_ids_keep_parameter_labels_with_spaces() -> None:
    log = "\n".join(
        [
            "FAILED tests/test_a.py::test_value[a b] - AssertionError: x[1] - y",
            "FAILED tests/test_a.py::test_value[a c] - assert 1 == 2",
            "FAILED tests/test_a.py::test_list[[1, 2]]",
            "FAILED tests/test_a.py::TestThing::test_plain - ValueError",
            "FAILED tests/test_b.py - ImportError",
        ]
    )
    assert [test_id for test_id, _ in post_ci_summary._iter_pytest_failures(log)] == [
        "tests/test_a.py::test_value[a b]",
        "tests/test_a.py::test_value[a c]",
        "tests/test_a.py::test_list[[1, 2]]",
        "tests/test_a.py::TestThing::test_plain",
        "tests/test_b.py",
    ]


def test_root_level_files_named_in_errors_are_reported_without_guessing() -> None:
    files = ["planner.py", "pyproject.toml", "src/app/planner.py", "src/app/views.py"]

    def named(error: str) -> list[str]:
        return post_ci_summary._pr_files_named_in_errors([error], files)

    assert named("planner.py:10: error") == ["planner.py"]
    assert named("invalid key in pyproject.toml") == ["pyproject.toml"]
    assert named("/home/runner/work/repo/repo/planner.py:3") == ["planner.py"]
    assert named("/home/runner/work/repo/repo/src/app/planner.py:3") == ["src/app/planner.py"]
    assert named("app/views.py:3") == ["src/app/views.py"]
    # Another file with a similar name, or the same name in another folder, is not this file.
    assert named("trip_planner.py lib/trip_planner.py lib/planner.py") == []


def test_blocker_comment_after_a_passing_gate_lists_only_what_still_blocks() -> None:
    def comment(merge_state: str, *checks: dict[str, str], gate: str = "success") -> str:
        return post_ci_summary.build_blocker_comment(
            runs=[],
            check_runs=checks,
            mergeable={"mergeable_state": merge_state, "base_ref": "main"},
            gate_verdict={"state": gate, "description": "Gate"},
        )

    failed = {"name": "Security scan", "status": "completed", "conclusion": "failure"}
    waiting = {"name": "Verifier", "status": "queued", "conclusion": ""}

    assert "Check **Security scan** is failure" in comment("blocked", failed)
    assert "The branch conflicts with `main`" in comment("dirty")
    # GitHub allows this merge, so a failed optional check does not block it.
    assert comment("unstable", failed) == ""
    # Nothing would remove this line when the check finishes.
    assert comment("blocked", waiting) == ""
    assert "Check **Verifier** is queued" in comment("blocked", waiting, gate="failure")


@pytest.mark.parametrize("source", ["check_runs", "commit_statuses", "jobs"])
def test_waiting_checks_from_every_source_are_dropped_after_a_passing_gate(source: str) -> None:
    def comment(gate: str) -> str:
        names = {"Verifier": ("queued", ""), "Security scan": ("completed", "failure")}
        checks = [
            {"name": name, "status": status, "conclusion": conclusion}
            for name, (status, conclusion) in names.items()
        ]
        inputs: dict[str, list[dict[str, object]]] = {
            "check_runs": list(checks),
            "commit_statuses": [
                {"context": "Verifier", "state": "pending"},
                {"context": "Security scan", "state": "failure"},
            ],
            "jobs": list(checks),
        }
        return post_ci_summary.build_blocker_comment(
            runs=[{"jobs": inputs["jobs"]}] if source == "jobs" else [],
            check_runs=inputs["check_runs"] if source == "check_runs" else None,
            commit_statuses=inputs["commit_statuses"] if source == "commit_statuses" else None,
            mergeable={"mergeable_state": "blocked", "base_ref": "main"},
            gate_verdict={"state": gate, "description": "Gate"},
        )

    passed, failed = comment("success"), comment("failure")
    assert "Security scan" in passed
    assert "Verifier" not in passed
    assert "Security scan" in failed
    assert "Verifier" in failed
