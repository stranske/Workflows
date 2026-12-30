from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

# Add script directory to path before importing gate_summary
SCRIPT_DIR = Path(__file__).resolve().parents[3] / ".github" / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import gate_summary  # noqa: E402


def write_summary(
    root: Path,
    runtime: str,
    *,
    format_outcome: str = "success",
    lint: str = "success",
    tests: str = "success",
    type_check: str = "success",
) -> None:
    summary_dir = root / "downloads" / runtime
    summary_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "python_version": runtime,
        "checks": {
            "format": {"outcome": format_outcome},
            "lint": {"outcome": lint},
            "tests": {"outcome": tests},
            "type_check": {"outcome": type_check},
            "coverage_minimum": {"outcome": "success"},
        },
        "coverage": {"percent": 91.23},
    }
    (summary_dir / "summary.json").write_text(json.dumps(payload), encoding="utf-8")


def test_doc_only_summary_state() -> None:
    context = gate_summary.SummaryContext(
        doc_only=True,
        run_core=False,
        reason="docs_only",
        python_result="success",
        docker_result="skipped",
        docker_changed=False,
        artifacts_root=Path("/tmp/nonexistent"),
        summary_path=None,
        output_path=None,
    )

    result = gate_summary.summarize(context)
    assert result.state == "success"
    assert "docs-only" in "\n".join(result.lines)
    assert any("| docs-only | success |" in line for line in result.lines)
    assert result.format_failure is False


def test_doc_only_summary_fails_when_docs_guard_fails() -> None:
    context = gate_summary.SummaryContext(
        doc_only=True,
        run_core=False,
        reason="docs_only",
        python_result="success",
        docker_result="skipped",
        docker_changed=False,
        artifacts_root=Path("/tmp/nonexistent"),
        summary_path=None,
        output_path=None,
        docs_guard_result="failure",
    )

    result = gate_summary.summarize(context)
    assert result.state == "failure"
    assert result.description == "Docs guard result: failure."
    assert any("| docs-guard | failure |" in line for line in result.lines)


def test_active_summary_reads_artifacts(tmp_path: Path) -> None:
    write_summary(tmp_path, "3.12")

    context = gate_summary.SummaryContext(
        doc_only=False,
        run_core=True,
        reason="",
        python_result="success",
        docker_result="success",
        docker_changed=False,
        artifacts_root=tmp_path,
        summary_path=None,
        output_path=None,
    )

    result = gate_summary.summarize(context)
    joined = "\n".join(result.lines)
    assert result.state == "success"
    assert "Gate status" in joined
    assert "Reported coverage" in joined
    assert "Docker smoke skipped" in joined
    assert "| docker-smoke | success |" in joined
    assert result.cosmetic_failure is False
    assert result.format_failure is False


def test_active_summary_fails_when_docs_guard_fails(tmp_path: Path) -> None:
    write_summary(tmp_path, "3.12")

    context = gate_summary.SummaryContext(
        doc_only=False,
        run_core=True,
        reason="",
        python_result="success",
        docker_result="success",
        docker_changed=False,
        artifacts_root=tmp_path,
        summary_path=None,
        output_path=None,
        docs_guard_result="failure",
    )

    result = gate_summary.summarize(context)
    joined = "\n".join(result.lines)
    assert result.state == "failure"
    assert result.description == "Docs guard result: failure."
    assert "| docs-guard | failure |" in joined


def test_active_summary_fails_when_test_quality_fails(tmp_path: Path) -> None:
    write_summary(tmp_path, "3.12")

    context = gate_summary.SummaryContext(
        doc_only=False,
        run_core=True,
        reason="",
        python_result="success",
        docker_result="success",
        docker_changed=False,
        artifacts_root=tmp_path,
        summary_path=None,
        output_path=None,
        test_quality_result="failure",
    )

    result = gate_summary.summarize(context)
    joined = "\n".join(result.lines)
    assert result.state == "failure"
    assert result.description == "Test-quality result: failure."
    assert "| test-quality | failure |" in joined


@pytest.mark.parametrize(
    "python_outcome, expected_state",
    [("failure", "failure"), ("success", "success")],
)
def test_summary_state_reflects_python_outcome(
    tmp_path: Path, python_outcome: str, expected_state: str
) -> None:
    write_summary(tmp_path, "3.12", lint="failure", tests=python_outcome)
    context = gate_summary.SummaryContext(
        doc_only=False,
        run_core=True,
        reason="",
        python_result=python_outcome,
        docker_result="success",
        docker_changed=True,
        artifacts_root=tmp_path,
        summary_path=None,
        output_path=None,
    )

    result = gate_summary.summarize(context)
    assert result.state == expected_state
    assert result.cosmetic_failure is False
    assert result.format_failure is False


def test_cosmetic_failure_detected(tmp_path: Path) -> None:
    write_summary(tmp_path, "3.12", format_outcome="failure")
    context = gate_summary.SummaryContext(
        doc_only=False,
        run_core=True,
        reason="",
        python_result="failure",
        docker_result="success",
        docker_changed=False,
        artifacts_root=tmp_path,
        summary_path=None,
        output_path=None,
    )

    result = gate_summary.summarize(context)
    assert result.state == "failure"
    assert result.cosmetic_failure is True
    assert result.failure_checks == ("format",)
    assert result.format_failure is True


def test_cosmetic_failure_rejects_other_failures(tmp_path: Path) -> None:
    write_summary(tmp_path, "3.12", tests="failure")
    context = gate_summary.SummaryContext(
        doc_only=False,
        run_core=True,
        reason="",
        python_result="failure",
        docker_result="success",
        docker_changed=False,
        artifacts_root=tmp_path,
        summary_path=None,
        output_path=None,
    )

    result = gate_summary.summarize(context)
    assert result.state == "failure"
    assert result.cosmetic_failure is False
    assert result.format_failure is False


def test_cosmetic_failure_reports_all_allowed_checks(tmp_path: Path) -> None:
    write_summary(tmp_path, "3.12", format_outcome="failure")
    write_summary(tmp_path, "3.13", lint="failure")

    context = gate_summary.SummaryContext(
        doc_only=False,
        run_core=True,
        reason="",
        python_result="failure",
        docker_result="success",
        docker_changed=False,
        artifacts_root=tmp_path,
        summary_path=None,
        output_path=None,
    )

    result = gate_summary.summarize(context)
    assert result.state == "failure"
    assert result.cosmetic_failure is True
    assert result.failure_checks == ("format", "lint")
    assert result.format_failure is True


def test_normalize_handles_missing_and_blank_values() -> None:
    assert gate_summary._normalize(None) == "unknown"
    assert gate_summary._normalize("   ") == "unknown"
    assert gate_summary._normalize(" SUCCESS ") == "success"


def test_stable_generated_delivery_requires_an_exact_head_seal(tmp_path: Path) -> None:
    event_path = tmp_path / "event.json"
    record = {
        "schema": "sync-pr-delivery-record/v1",
        "repository": "stranske/Ready",
        "lease_expires_at": "2099-08-14T00:00:00Z",
        "delivery_state": "reviewing",
        "sealed_head_sha": "",
    }
    event = {
        "pull_request": {
            "body": (
                f"<!-- sync-pr-delivery-record:v1 {json.dumps(record, separators=(',', ':'))} -->"
            ),
            "head": {
                "ref": "sync/workflows-delivery",
                "sha": "head-abc",
                "repo": {"full_name": "stranske/Ready"},
            },
            "base": {"repo": {"full_name": "stranske/Ready"}},
        }
    }
    event_path.write_text(json.dumps(event), encoding="utf-8")

    assert gate_summary._delivery_seal_from_event(event_path) == (
        True,
        False,
        "delivery state is reviewing",
    )

    record.update(delivery_state="sealed", sealed_head_sha="head-abc")
    event["pull_request"][
        "body"
    ] = f"<!-- sync-pr-delivery-record:v1 {json.dumps(record, separators=(',', ':'))} -->"
    event_path.write_text(json.dumps(event), encoding="utf-8")
    assert gate_summary._delivery_seal_from_event(event_path) == (
        True,
        True,
        "exact head sealed",
    )


def test_failed_seal_job_is_not_explained_by_a_valid_body_record(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    record = {
        "schema": "sync-pr-delivery-record/v1",
        "repository": "stranske/Ready",
        "lease_expires_at": "2099-08-14T00:00:00Z",
        "delivery_state": "sealed",
        "sealed_head_sha": "head-abc",
    }
    event = {
        "pull_request": {
            "body": (
                f"<!-- sync-pr-delivery-record:v1 {json.dumps(record, separators=(',', ':'))} -->"
            ),
            "head": {
                "ref": "sync/workflows-delivery",
                "sha": "head-abc",
                "repo": {"full_name": "stranske/Ready"},
            },
            "base": {"repo": {"full_name": "stranske/Ready"}},
        }
    }
    event_path = tmp_path / "event.json"
    event_path.write_text(json.dumps(event), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event_path))
    monkeypatch.delenv("DELIVERY_SEAL_RESULT", raising=False)
    monkeypatch.setenv("DOC_ONLY", "true")
    monkeypatch.setenv("RUN_CORE", "false")
    monkeypatch.setenv("GATE_ARTIFACTS_ROOT", str(tmp_path / "artifacts"))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)

    sealed_context = gate_summary.build_context()
    assert sealed_context.delivery_seal_required
    assert sealed_context.delivery_seal_valid

    monkeypatch.setenv("DELIVERY_SEAL_RESULT", "failure")
    result = gate_summary.summarize(gate_summary.build_context())

    assert result.state == "failure"
    assert result.description == (
        "Generated delivery is not sealed: generated delivery seal job failed."
    )


def test_fork_cannot_claim_a_stable_generated_delivery_branch(tmp_path: Path) -> None:
    event_path = tmp_path / "event.json"
    event_path.write_text(
        json.dumps(
            {
                "pull_request": {
                    "body": "",
                    "head": {
                        "ref": "sync/workflows-delivery",
                        "sha": "head-abc",
                        "repo": {"full_name": "attacker/Ready"},
                    },
                    "base": {"repo": {"full_name": "stranske/Ready"}},
                }
            }
        ),
        encoding="utf-8",
    )

    assert gate_summary._delivery_seal_from_event(event_path) == (
        True,
        False,
        "stable delivery must originate from the base repository",
    )


def test_delivery_seal_failure_overrides_docs_fast_pass() -> None:
    context = gate_summary.SummaryContext(
        doc_only=True,
        run_core=False,
        reason="docs_only",
        python_result="skipped",
        docker_result="skipped",
        docker_changed=False,
        artifacts_root=Path("/tmp/nonexistent"),
        summary_path=None,
        output_path=None,
        delivery_seal_required=True,
        delivery_seal_valid=False,
        delivery_seal_reason="sealed head does not match the PR head",
    )

    result = gate_summary.summarize(context)
    assert result.state == "failure"
    assert "not sealed" in result.description


def test_load_summary_records_handles_missing_and_invalid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifacts_root = tmp_path / "artifacts"

    # Missing downloads directory returns an empty list
    assert gate_summary._load_summary_records(artifacts_root) == []

    downloads = artifacts_root / "downloads" / "job"
    downloads.mkdir(parents=True)
    (downloads / "summary.json").write_text("{not-json", encoding="utf-8")

    # Invalid JSON entries are ignored
    assert gate_summary._load_summary_records(artifacts_root) == []

    # Inject a record outside of artifacts_root to exercise the ValueError branch
    outside = tmp_path / "outside" / "summary.json"
    outside.parent.mkdir(parents=True)
    outside.write_text("{}", encoding="utf-8")

    original_rglob = Path.rglob

    def fake_rglob(self: Path, pattern: str):
        if self == artifacts_root / "downloads":
            return [outside]
        return original_rglob(self, pattern)

    monkeypatch.setattr(Path, "rglob", fake_rglob)
    assert gate_summary._load_summary_records(artifacts_root) == [{"job_name": "unknown"}]

    # Non-dict payloads are skipped safely
    broken = downloads / "bad_type" / "summary.json"
    broken.parent.mkdir(parents=True, exist_ok=True)
    broken.write_text("[]", encoding="utf-8")
    assert gate_summary._load_summary_records(artifacts_root) == [{"job_name": "unknown"}]


def test_detect_cosmetic_failure_handles_non_mappings() -> None:
    # Non-mapping records are ignored
    assert gate_summary._detect_cosmetic_failure(["oops"]) == (False, ())
    # Records missing mapping checks short-circuit to False
    assert gate_summary._detect_cosmetic_failure([{"checks": []}]) == (False, ())
    assert gate_summary._normalize_check_outcome(None) == "unknown"


def test_collect_table_handles_missing_percent() -> None:
    record = {
        "python_version": "3.12",
        "job_name": "gate",
        "checks": {
            "lint": {"outcome": "success"},
            "type_check": {"outcome": "success"},
            "tests": {"outcome": "success"},
            "coverage_minimum": {"outcome": "pending"},
        },
        "coverage": {"percent": None},
    }

    (
        table,
        lint_entries,
        type_entries,
        test_entries,
        coverage_entries,
        coverage_percents,
        job_results,
    ) = gate_summary._collect_table([record])

    assert table[-1].endswith("| — |")
    assert coverage_percents == []

    lines = gate_summary._active_lines(
        table,
        lint_entries,
        type_entries,
        test_entries,
        coverage_entries,
        coverage_percents,
        job_results,
        docker_result="pending",
    )

    assert not any("Reported coverage" in line for line in lines)


def test_doc_only_lines_reports_custom_reason() -> None:
    lines = gate_summary._doc_only_lines("workflow_only")
    assert "workflow_only" in "\n".join(lines)


def test_doc_only_lines_defaults_reason() -> None:
    lines = gate_summary._doc_only_lines("")
    assert "docs-only" in "\n".join(lines)


def test_summarize_handles_skipped_python_when_core_runs(tmp_path: Path) -> None:
    write_summary(tmp_path, "3.12")
    context = gate_summary.SummaryContext(
        doc_only=False,
        run_core=True,
        reason="",
        python_result="skipped",
        docker_result="success",
        docker_changed=False,
        artifacts_root=tmp_path,
        summary_path=None,
        output_path=None,
    )

    result = gate_summary.summarize(context)
    assert result.state == "failure"
    assert "Python CI result: skipped." in result.description


def test_summarize_skipped_python_without_records_is_pending(tmp_path: Path) -> None:
    context = gate_summary.SummaryContext(
        doc_only=False,
        run_core=True,
        reason="",
        python_result="skipped",
        docker_result="skipped",
        docker_changed=False,
        artifacts_root=tmp_path,
        summary_path=None,
        output_path=None,
    )

    result = gate_summary.summarize(context)
    assert result.state == "pending"
    assert "Python CI skipped; waiting for rerun." in result.description


@pytest.mark.parametrize("python_result", ["cancelled", "abandoned"])
def test_summarize_superseded_python_is_pending_without_autofix(
    tmp_path: Path, python_result: str
) -> None:
    write_summary(tmp_path, "3.12")
    context = gate_summary.SummaryContext(
        doc_only=False,
        run_core=True,
        reason="",
        python_result=python_result,
        docker_result="skipped",
        docker_changed=False,
        artifacts_root=tmp_path,
        summary_path=None,
        output_path=None,
    )

    result = gate_summary.summarize(context)

    assert result.state == "pending"
    assert result.cosmetic_failure is False
    assert f"Python CI {python_result}; waiting for rerun." == result.description


def test_summarize_accepts_path_classified_python_skip(tmp_path: Path) -> None:
    context = gate_summary.SummaryContext(
        doc_only=False,
        run_core=True,
        reason="",
        python_result="skipped",
        docker_result="skipped",
        docker_changed=False,
        artifacts_root=tmp_path,
        summary_path=None,
        output_path=None,
        python_required=False,
    )

    result = gate_summary.summarize(context)
    assert result.state == "success"
    assert "no Python-code changes detected" in "\n".join(result.lines)


def test_summarize_handles_docker_failures(tmp_path: Path) -> None:
    write_summary(tmp_path, "3.12")
    context = gate_summary.SummaryContext(
        doc_only=False,
        run_core=True,
        reason="",
        python_result="success",
        docker_result="failure",
        docker_changed=True,
        artifacts_root=tmp_path,
        summary_path=None,
        output_path=None,
    )

    result = gate_summary.summarize(context)
    assert result.state == "failure"
    assert "Docker smoke result: failure." in result.description
    assert any("docker-smoke" in line for line in result.lines)


def test_build_context_reads_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DOC_ONLY", "TRUE")
    monkeypatch.setenv("RUN_CORE", "False")
    monkeypatch.setenv("REASON", "workflow_only")
    monkeypatch.setenv("PYTHON_RESULT", "FAILURE")
    monkeypatch.setenv("PYTHON_REQUIRED", "FALSE")
    monkeypatch.setenv("DOCS_GUARD_RESULT", "FAILURE")
    monkeypatch.setenv("DOCKER_RESULT", "cancelled")
    monkeypatch.setenv("TEST_QUALITY_RESULT", "failure")
    monkeypatch.setenv("DOCKER_CHANGED", "TRUE")
    artifacts_root = tmp_path / "gate_artifacts"
    monkeypatch.setenv("GATE_ARTIFACTS_ROOT", str(artifacts_root))
    summary_path = tmp_path / "summary" / "summary.md"
    output_path = tmp_path / "output" / "output.txt"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_path))
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    context = gate_summary.build_context()
    assert context.doc_only is True
    assert context.run_core is False
    assert context.reason == "workflow_only"
    assert context.python_result == "FAILURE"
    assert context.python_required is False
    assert context.docs_guard_result == "FAILURE"
    assert context.docker_result == "cancelled"
    assert context.test_quality_result == "failure"
    assert context.docker_changed is True
    assert context.artifacts_root == artifacts_root
    assert context.summary_path == summary_path
    assert context.output_path == output_path


def test_resolve_path_handles_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOT_SET", raising=False)
    assert gate_summary._resolve_path("NOT_SET") is None


def test_main_writes_summary_and_output(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # This unit test owns its inputs; do not inherit the real hosting PR event.
    monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    summary_path = tmp_path / "summary" / "summary.md"
    output_path = tmp_path / "output" / "output.txt"

    monkeypatch.setenv("DOC_ONLY", "true")
    monkeypatch.setenv("RUN_CORE", "false")
    monkeypatch.delenv("REASON", raising=False)
    monkeypatch.delenv("PYTHON_RESULT", raising=False)
    monkeypatch.delenv("DOCKER_RESULT", raising=False)
    monkeypatch.delenv("DOCKER_CHANGED", raising=False)
    monkeypatch.setenv("GATE_ARTIFACTS_ROOT", str(tmp_path / "artifacts"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_path))
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    assert gate_summary.main() == 0

    summary_text = summary_path.read_text(encoding="utf-8")
    output_text = output_path.read_text(encoding="utf-8")
    assert "Docs-only" in summary_text
    assert "state=success" in output_text


def test_write_summary_and_outputs(tmp_path: Path) -> None:
    result = gate_summary.SummaryResult(
        lines=["one", "two"],
        state="failure",
        description="bad",
        cosmetic_failure=True,
        failure_checks=("format", "lint"),
        format_failure=True,
    )

    summary_path = tmp_path / "summary" / "summary.md"
    output_path = tmp_path / "outputs" / "values.txt"

    gate_summary._write_summary(result, None)
    gate_summary._write_outputs(result, None)

    gate_summary._write_summary(result, summary_path)
    gate_summary._write_outputs(result, output_path)

    summary_text = summary_path.read_text(encoding="utf-8")
    output_text = output_path.read_text(encoding="utf-8")

    assert "one\ntwo" in summary_text
    assert "state=failure" in output_text
    assert "failure_checks=format,lint" in output_text
    assert "format_failure=true" in output_text

    clean_result = gate_summary.SummaryResult(
        lines=["clean"],
        state="success",
        description="ok",
        cosmetic_failure=False,
        failure_checks=(),
        format_failure=False,
    )

    gate_summary._write_outputs(clean_result, output_path)
    updated_text = output_path.read_text(encoding="utf-8")
    assert "failure_checks=" in updated_text


@pytest.fixture(params=["shared", "consumer"])
def security_gate_summary(request):
    if request.param == "shared":
        return gate_summary
    import importlib.util

    path = SCRIPT_DIR.parents[1] / "templates/consumer-repo/.github/scripts/gate_summary.py"
    spec = importlib.util.spec_from_file_location("consumer_gate_summary_security", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("docker_result", "expected_state"),
    [
        pytest.param("failure", "failure", id="docker-failure"),
        pytest.param("cancelled", "pending", id="docker-cancelled"),
    ],
)
def test_optional_python_skip_preserves_selected_docker_verdict(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    docker_result: str,
    expected_state: str,
    security_gate_summary,
) -> None:
    output = tmp_path / "output"
    summary = tmp_path / "summary"
    monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    for name, value in {
        "DOC_ONLY": "false",
        "RUN_CORE": "true",
        "REASON": "code_changes",
        "DOCS_GUARD_RESULT": "success",
        "PYTHON_REQUIRED": "false",
        "PYTHON_RESULT": "skipped",
        "DOCKER_CHANGED": "true",
        "DOCKER_RESULT": docker_result,
        "TEST_QUALITY_RESULT": "skipped",
        "DELIVERY_SEAL_RESULT": "success",
        "GATE_ARTIFACTS_ROOT": str(tmp_path / "artifacts"),
        "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(summary),
    }.items():
        monkeypatch.setenv(name, value)

    assert security_gate_summary.main() == 0
    assert f"state={expected_state}" in output.read_text().splitlines()
    assert "Python CI skipped: no Python-code changes detected." in summary.read_text()


@pytest.mark.parametrize(
    "state", ["reviewing\nstate=success", "$(touch injected)", {"state": "sealed"}]
)
def test_untrusted_delivery_state_is_not_echoed(
    tmp_path: Path, state: object, security_gate_summary
) -> None:
    event = {
        "pull_request": {
            "head": {"ref": "sync/workflows-delivery", "sha": "head", "repo": {"full_name": "a/b"}},
            "base": {"repo": {"full_name": "a/b"}},
            "body": "<!-- sync-pr-delivery-record:v1 "
            + json.dumps(
                {
                    "schema": "sync-pr-delivery-record/v1",
                    "delivery_state": state,
                }
            )
            + " -->",
        }
    }
    path = tmp_path / "event.json"
    path.write_text(json.dumps(event))
    assert security_gate_summary._delivery_seal_from_event(path) == (
        True,
        False,
        "delivery state is missing or invalid",
    )


@pytest.mark.parametrize(
    "description", ["bad\nstate=success", "bad\rstate=success", "bad\r\nstate=success"]
)
def test_multiline_description_cannot_override_output_state(
    tmp_path: Path, description: str, security_gate_summary
) -> None:
    result = security_gate_summary.SummaryResult(
        lines=[],
        state="failure",
        description=description,
        cosmetic_failure=False,
        failure_checks=(),
        format_failure=False,
    )
    path = tmp_path / "output"
    security_gate_summary._write_outputs(result, path)
    # Parse the runner's single-line and delimiter output forms; embedded state is data.
    lines = iter(path.read_text().splitlines())
    values = {}
    for line in lines:
        if "<<" in line:
            key, delimiter = line.split("<<", 1)
            data = []
            for part in lines:
                if part == delimiter:
                    break
                data.append(part)
            values[key] = "\n".join(data)
        else:
            key, value = line.split("=", 1)
            values[key] = value
    assert values["state"] == "failure"
    assert "state=success" in values["description"]


def test_shared_and_consumer_gate_summary_security_are_in_sync() -> None:
    consumer = SCRIPT_DIR.parents[1] / "templates/consumer-repo/.github/scripts/gate_summary.py"
    assert (SCRIPT_DIR / "gate_summary.py").read_bytes() == consumer.read_bytes()


def test_gate_summary_uses_named_except_tuples() -> None:
    """Named exception tuples keep multi-except 3.13-parseable and consumer-black-friendly."""
    text = (SCRIPT_DIR / "gate_summary.py").read_text(encoding="utf-8")
    assert "except _EVENT_PAYLOAD_READ_ERRORS:" in text
    assert "except _SUMMARY_JOB_PATH_ERRORS:" in text
    assert "except OSError, json.JSONDecodeError:" not in text
    assert "except (OSError, json.JSONDecodeError):" not in text


def _unquote_yaml_scalar(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _read_yaml_block(lines: list[str], start: int, parent_indent: int) -> tuple[str, int]:
    """Read a YAML literal/folded block scalar without external YAML dependencies."""
    block: list[str] = []
    idx = start
    while idx < len(lines):
        line = lines[idx]
        if line.strip() == "":
            block.append("")
            idx += 1
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent <= parent_indent:
            break
        block.append(line)
        idx += 1
    return textwrap.dedent("\n".join(block)).rstrip("\n"), idx


def _parse_summary_job(workflow_path: Path) -> tuple[list[str], list[dict[str, object]]]:
    """Extract summary.needs and summary.steps from a Gate workflow using stdlib only."""
    lines = workflow_path.read_text(encoding="utf-8").splitlines()
    summary_start = None
    for idx, line in enumerate(lines):
        if line == "  summary:":
            summary_start = idx + 1
            break
    assert summary_start is not None, f"summary job not found in {workflow_path}"

    summary_end = len(lines)
    for idx in range(summary_start, len(lines)):
        line = lines[idx]
        if line and not line.startswith(" ") and not line.startswith("#"):
            summary_end = idx
            break
        if (
            len(line) >= 3
            and line.startswith("  ")
            and not line.startswith("   ")
            and not line.lstrip().startswith("#")
        ):
            summary_end = idx
            break

    summary_lines = lines[summary_start:summary_end]
    needs: list[str] = []
    steps: list[dict[str, object]] = []

    idx = 0
    while idx < len(summary_lines):
        line = summary_lines[idx]
        if line == "    needs:":
            idx += 1
            while idx < len(summary_lines):
                item = summary_lines[idx]
                if item.startswith("      - "):
                    needs.append(_unquote_yaml_scalar(item[len("      - ") :].strip()))
                    idx += 1
                elif item.strip() == "" or item.lstrip().startswith("#"):
                    idx += 1
                else:
                    break
            continue
        if line.startswith("    needs: ["):
            raw = line.split(":", 1)[1].strip().strip("[]")
            needs.extend(
                _unquote_yaml_scalar(part.strip()) for part in raw.split(",") if part.strip()
            )
            idx += 1
            continue
        if line == "    steps:":
            idx += 1
            step_starts: list[int] = []
            while idx < len(summary_lines):
                entry = summary_lines[idx]
                if entry.startswith("      - "):
                    step_starts.append(idx)
                elif (
                    entry and not entry.startswith("      ") and not entry.lstrip().startswith("#")
                ):
                    break
                idx += 1
            step_bounds = list(zip(step_starts, [*step_starts[1:], idx], strict=True))
            for start, end in step_bounds:
                chunk = summary_lines[start:end]
                step: dict[str, object] = {}
                normalized = ["        " + chunk[0][len("      - ") :], *chunk[1:]]
                pos = 0
                while pos < len(normalized):
                    sline = normalized[pos]
                    if sline.startswith("        ") and not sline.startswith("         "):
                        stripped = sline.strip()
                        if not stripped or stripped.startswith("#"):
                            pos += 1
                            continue
                        key, sep, rest = stripped.partition(":")
                        if not sep:
                            pos += 1
                            continue
                        val = rest.strip()
                        if key == "env":
                            env_map: dict[str, str] = {}
                            pos += 1
                            while pos < len(normalized):
                                eline = normalized[pos]
                                if eline.strip() == "" or eline.lstrip().startswith("#"):
                                    pos += 1
                                    continue
                                eindent = len(eline) - len(eline.lstrip(" "))
                                if eindent < 10:
                                    break
                                if eindent == 10:
                                    ekey, esep, erest = eline.strip().partition(":")
                                    if esep:
                                        eval_str = erest.strip()
                                        if eval_str in ("|", "|-", ">", ">-"):
                                            block, pos = _read_yaml_block(normalized, pos + 1, 10)
                                            env_map[ekey] = (
                                                " ".join(block.split())
                                                if eval_str.startswith(">")
                                                else block
                                            )
                                            continue
                                        env_map[ekey] = _unquote_yaml_scalar(eval_str)
                                pos += 1
                            step["env"] = env_map
                            continue
                        if val in ("|", "|-", ">", ">-"):
                            block, pos = _read_yaml_block(normalized, pos + 1, 8)
                            step[key] = " ".join(block.split()) if val.startswith(">") else block
                            continue
                        step[key] = _unquote_yaml_scalar(val)
                    pos += 1
                steps.append(step)
            continue
        idx += 1

    return needs, steps


def _parse_github_output(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    lines = iter(path.read_text(encoding="utf-8").splitlines())
    for line in lines:
        if "<<" in line:
            key, delimiter = line.split("<<", 1)
            data = []
            for part in lines:
                if part == delimiter:
                    break
                data.append(part)
            values[key] = "\n".join(data)
        elif "=" in line:
            key, value = line.split("=", 1)
            values[key] = value
    return values


def _run_needs_verdict_step(
    step: dict[str, object],
    needs_payload: dict[str, dict[str, str]],
    tmp_path: Path,
) -> dict[str, str]:
    output_file = tmp_path / "needs_verdict.out"
    output_file.write_text("", encoding="utf-8")
    needs_results = "\n".join(
        f"{job_name}={payload.get('result', '')}" for job_name, payload in needs_payload.items()
    )
    env = {
        **os.environ,
        "NEEDS_RESULTS": needs_results,
        "GITHUB_OUTPUT": str(output_file),
    }
    completed = subprocess.run(
        ["bash", "-e", "-c", str(step["run"])],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return _parse_github_output(output_file)


@pytest.mark.parametrize(
    "workflow_relpath",
    [
        ".github/workflows/pr-00-gate.yml",
        "templates/consumer-repo/.github/workflows/pr-00-gate.yml",
    ],
)
def test_any_failed_job_makes_gate_fail(
    workflow_relpath: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_root = SCRIPT_DIR.parents[1]
    workflow_path = repo_root / workflow_relpath
    needs_jobs, steps = _parse_summary_job(workflow_path)
    assert needs_jobs, f"No needs jobs parsed from {workflow_relpath}"

    verdict_matches = [
        (idx, step) for idx, step in enumerate(steps) if step.get("id") == "needs_verdict"
    ]
    assert verdict_matches, f"summary job in {workflow_relpath} must define a needs_verdict step"
    verdict_idx, verdict_step = verdict_matches[0]
    verdict_env = verdict_step.get("env")
    assert isinstance(verdict_env, dict)
    assert "NEEDS_JSON" not in verdict_env
    expected_lines = [f"{job}=${{{{ needs.{job}.result }}}}" for job in needs_jobs]
    actual_lines = [
        line.strip()
        for line in str(verdict_env.get("NEEDS_RESULTS", "")).splitlines()
        if line.strip()
    ]
    assert actual_lines == expected_lines

    docs_only_idx = next(idx for idx, step in enumerate(steps) if step.get("id") == "docs_only")
    summarize_idx = next(idx for idx, step in enumerate(steps) if step.get("id") == "summarize")
    assert verdict_idx < docs_only_idx < summarize_idx

    docs_only_step = steps[docs_only_idx]
    docs_only_env = docs_only_step.get("env")
    assert isinstance(docs_only_env, dict)
    assert "steps.needs_verdict.outputs.state" in docs_only_env.get("NEEDS_VERDICT_STATE", "")

    status_step = next(step for step in steps if step.get("name") == "Report Gate commit status")
    status_env = status_step.get("env")
    assert isinstance(status_env, dict)
    assert "steps.needs_verdict.outputs.state == 'failure'" in status_env.get("STATE", "")
    assert "steps.needs_verdict.outputs.description" in status_env.get("DESCRIPTION", "")

    monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    for failed_job in needs_jobs:
        needs_payload = {
            job: {
                "result": (
                    "failure" if job == failed_job else ("skipped" if idx % 2 == 0 else "success")
                )
            }
            for idx, job in enumerate(needs_jobs)
        }
        verdict_outputs = _run_needs_verdict_step(verdict_step, needs_payload, tmp_path)
        assert verdict_outputs["state"] == "failure", (
            workflow_relpath,
            failed_job,
            verdict_outputs,
        )
        assert failed_job in verdict_outputs["failed_jobs"].split(",")
        assert failed_job in verdict_outputs["description"]

        summary_out = tmp_path / f"summary-{failed_job}.out"
        summary_md = tmp_path / f"summary-{failed_job}.md"
        for key, value in {
            "DOC_ONLY": "true",
            "RUN_CORE": "false",
            "REASON": "docs_only",
            "PYTHON_RESULT": "skipped",
            "DOCS_GUARD_RESULT": "success",
            "DOCKER_RESULT": "skipped",
            "TEST_QUALITY_RESULT": "skipped",
            "DOCKER_CHANGED": "false",
            "DELIVERY_SEAL_RESULT": "success",
            "NEEDS_VERDICT_STATE": verdict_outputs["state"],
            "NEEDS_VERDICT_DESCRIPTION": verdict_outputs["description"],
            "NEEDS_FAILED_JOBS": verdict_outputs["failed_jobs"],
            "NEEDS_CANCELLED_JOBS": verdict_outputs["cancelled_jobs"],
            "GATE_ARTIFACTS_ROOT": str(tmp_path / "artifacts"),
            "GITHUB_OUTPUT": str(summary_out),
            "GITHUB_STEP_SUMMARY": str(summary_md),
        }.items():
            monkeypatch.setenv(key, value)
        assert gate_summary.main() == 0
        summary_outputs = _parse_github_output(summary_out)
        assert summary_outputs["state"] == "failure", (workflow_relpath, failed_job)
        assert failed_job in summary_outputs["description"]

    # Skipped jobs count as passed.
    skipped_payload = {
        job: {"result": "skipped" if idx % 2 == 0 else "success"}
        for idx, job in enumerate(needs_jobs)
    }
    skipped_outputs = _run_needs_verdict_step(verdict_step, skipped_payload, tmp_path)
    assert skipped_outputs["state"] == "success"
    assert skipped_outputs["failed_jobs"] == ""

    # Cancelled jobs yield pending, and any failure takes precedence over cancellation.
    cancelled_job = needs_jobs[-1]
    cancelled_payload = {
        job: {"result": "cancelled" if job == cancelled_job else "success"} for job in needs_jobs
    }
    cancelled_outputs = _run_needs_verdict_step(verdict_step, cancelled_payload, tmp_path)
    assert cancelled_outputs["state"] == "pending"
    assert cancelled_job in cancelled_outputs["description"]

    mixed_payload = {
        job: {
            "result": (
                "failure"
                if job == "github-scripts-tests"
                else ("cancelled" if job == cancelled_job else "success")
            )
        }
        for job in needs_jobs
    }
    mixed_outputs = _run_needs_verdict_step(verdict_step, mixed_payload, tmp_path)
    assert mixed_outputs["state"] == "failure"
    assert "github-scripts-tests" in mixed_outputs["description"]


def test_documents_shortcut_does_not_hide_a_failed_job(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    security_gate_summary,
) -> None:
    monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    for var in (
        "NEEDS_VERDICT_STATE",
        "NEEDS_VERDICT_DESCRIPTION",
        "NEEDS_FAILED_JOBS",
        "NEEDS_CANCELLED_JOBS",
    ):
        monkeypatch.delenv(var, raising=False)

    output = tmp_path / "output"
    summary = tmp_path / "summary"
    for name, value in {
        "DOC_ONLY": "false",
        "RUN_CORE": "false",
        "REASON": "non_core_change",
        "DOCS_GUARD_RESULT": "success",
        "PYTHON_REQUIRED": "false",
        "PYTHON_RESULT": "skipped",
        "DOCKER_CHANGED": "false",
        "DOCKER_RESULT": "skipped",
        "TEST_QUALITY_RESULT": "failure",
        "DELIVERY_SEAL_RESULT": "success",
        "GATE_ARTIFACTS_ROOT": str(tmp_path / "artifacts"),
        "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(summary),
    }.items():
        monkeypatch.setenv(name, value)

    assert security_gate_summary.main() == 0
    parsed = _parse_github_output(output)
    assert parsed["state"] == "failure"
    assert "Test-quality" in parsed["description"]
    assert "Gate fast-pass" not in parsed["description"]
    assert "| test-quality | failure |" in summary.read_text(encoding="utf-8")

    # Cancelled test-quality yields pending; skipped still passes.
    output_pending = tmp_path / "output_pending"
    monkeypatch.setenv("TEST_QUALITY_RESULT", "cancelled")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_pending))
    assert security_gate_summary.main() == 0
    assert _parse_github_output(output_pending)["state"] == "pending"

    output_pass = tmp_path / "output_pass"
    monkeypatch.setenv("TEST_QUALITY_RESULT", "skipped")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_pass))
    assert security_gate_summary.main() == 0
    assert _parse_github_output(output_pass)["state"] == "success"
