"""Coverage gaps for #6302: langsmith health, runner_lib, repo_review body writer."""

from __future__ import annotations

import json
import shlex
import sys
import types
from argparse import Namespace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.error import HTTPError

import pytest
import scripts.langsmith_observability_health as langsmith_health
import scripts.repo_review_body_writer as body_writer
import scripts.runner_lib.core as runner_core
from scripts.langchain.issue_pr_context import render_correction_context
from scripts.runner_lib import assemble_prompt, parse_runner_output

NOW = datetime(2026, 8, 15, 12, 0, tzinfo=UTC)


# --- scripts/langsmith_observability_health.py ---------------------------------


def test_parse_timestamp_accepts_naive_iso_and_rejects_garbage() -> None:
    naive = langsmith_health.parse_timestamp("2026-01-02T03:04:05")
    assert naive == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert langsmith_health.parse_timestamp("not-a-time") is None
    assert langsmith_health.parse_timestamp("  ") is None


def test_load_workflow_runs_supports_list_and_object_shapes(tmp_path: Path) -> None:
    listed = tmp_path / "list.json"
    listed.write_text(json.dumps([{"created_at": "2026-01-01T00:00:00Z"}]), encoding="utf-8")
    runs, err = langsmith_health.load_workflow_runs(listed)
    assert runs == [{"created_at": "2026-01-01T00:00:00Z"}]
    assert err is None

    bad = tmp_path / "bad.json"
    bad.write_text("not json", encoding="utf-8")
    runs, err = langsmith_health.load_workflow_runs(bad)
    assert runs == [] and err is not None and "JSONDecodeError" in err

    scalar = tmp_path / "scalar.json"
    scalar.write_text(json.dumps(7), encoding="utf-8")
    runs, err = langsmith_health.load_workflow_runs(scalar)
    assert runs == [] and "JSON object or list" in (err or "")

    missing_list = tmp_path / "missing.json"
    missing_list.write_text(json.dumps({"workflow_runs": "nope"}), encoding="utf-8")
    runs, err = langsmith_health.load_workflow_runs(missing_list)
    assert runs == [] and "workflow_runs list" in (err or "")


def test_evaluate_workflow_runs_ignores_completed_runs_without_conclusion() -> None:
    component = langsmith_health.evaluate_workflow_runs(
        [
            {"created_at": "2026-08-15T10:00:00Z", "conclusion": "failure", "status": "completed"},
            {"created_at": "2026-08-14T10:00:00Z", "conclusion": None, "status": "completed"},
        ],
        name="dashboard_publication",
        now=NOW,
        max_age_hours=192,
        failure_threshold=5,
    )
    assert component["consecutive_failures"] == 1


def test_evaluate_workflow_runs_stops_failure_streak_at_first_success() -> None:
    component = langsmith_health.evaluate_workflow_runs(
        [
            {"created_at": "2026-08-15T10:00:00Z", "conclusion": "failure", "status": "completed"},
            {"created_at": "2026-08-14T10:00:00Z", "conclusion": "success", "status": "completed"},
            {"created_at": "2026-08-13T10:00:00Z", "conclusion": "failure", "status": "completed"},
        ],
        name="dashboard_publication",
        now=NOW,
        max_age_hours=192,
        failure_threshold=5,
    )
    assert component["consecutive_failures"] == 1
    assert component["status"] == "healthy"


def test_evaluate_workflow_runs_records_fetch_and_empty_completed_sets() -> None:
    component = langsmith_health.evaluate_workflow_runs(
        [{"created_at": "2026-08-15T10:00:00Z", "conclusion": "failure", "status": "queued"}],
        name="dashboard_publication",
        now=NOW,
        max_age_hours=24,
        failure_threshold=5,
        fetch_error="upstream collector offline",
    )
    assert component["status"] == "degraded"
    assert "upstream collector offline" in component["reasons"]
    assert "no completed workflow runs" in " ".join(component["reasons"])


def test_evaluate_trace_freshness_marks_stale_traces_degraded() -> None:
    component = langsmith_health.evaluate_trace_freshness(
        {"id": "run-1", "start_time": "2026-08-01T00:00:00Z"},
        now=NOW,
        max_age_hours=24,
    )
    assert component["status"] == "degraded"
    assert any("latest trace" in reason for reason in component["reasons"])


def test_request_json_round_trips_and_surfaces_http_errors(monkeypatch) -> None:
    payload = {"ok": True}

    class Response:
        def read(self) -> bytes:
            return json.dumps(payload).encode("utf-8")

        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    monkeypatch.setattr(langsmith_health.urlrequest, "urlopen", lambda *_a, **_k: Response())
    assert langsmith_health._request_json(
        "GET", "https://api.example.com/v1/ping", api_key="k"
    ) == (payload)

    def boom(*_args: object, **_kwargs: object) -> None:
        raise HTTPError("https://api.example.com/v1/ping", 503, "unavailable", {}, None)

    monkeypatch.setattr(langsmith_health.urlrequest, "urlopen", boom)
    with pytest.raises(RuntimeError, match="LangSmith HTTP 503"):
        langsmith_health._request_json("POST", "https://api.example.com/v1/query", api_key="k")


def test_query_latest_trace_rejects_unknown_project(monkeypatch) -> None:
    monkeypatch.setattr(
        langsmith_health,
        "_request_json",
        lambda *_a, **_k: [{"name": "other-project", "id": "1"}],
    )
    with pytest.raises(RuntimeError, match="was not found"):
        langsmith_health.query_latest_trace(
            api_key="k",
            endpoint=langsmith_health.DEFAULT_ENDPOINT,
            project="workflows-agents",
            now=NOW,
            search_hours=24,
        )


def test_query_latest_trace_skips_non_dict_items(monkeypatch) -> None:
    responses = iter(
        [
            [{"name": "workflows-agents", "id": "proj"}],
            {
                "items": [
                    "not-a-dict",
                    {"id": "ignored", "start_time": "bad"},
                    {"id": "winner", "start_time": NOW.isoformat()},
                ],
                "next_cursor": None,
            },
        ]
    )

    def request(*_args: object, **_kwargs: object) -> object:
        return next(responses)

    monkeypatch.setattr(langsmith_health, "_request_json", request)
    latest = langsmith_health.query_latest_trace(
        api_key="k",
        endpoint=langsmith_health.DEFAULT_ENDPOINT,
        project="workflows-agents",
        now=NOW,
        search_hours=24,
    )
    assert latest is not None and latest["id"] == "winner"


def test_render_markdown_and_main_write_outputs(tmp_path: Path, monkeypatch, capsys) -> None:
    report = {
        "status": "healthy",
        "generated_at": NOW.isoformat(),
        "components": [
            {
                "name": "langsmith_cloud_traces",
                "status": "healthy",
                "latest_trace_at": NOW.isoformat(),
                "reasons": [],
                "advisories": [],
            }
        ],
    }
    text = langsmith_health.render_markdown(report)
    assert "LangSmith Observability Health" in text
    assert "within freshness policy" in text

    dashboard = tmp_path / "dashboard.json"
    dashboard.write_text(json.dumps({"workflow_runs": []}), encoding="utf-8")
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"repos": []}), encoding="utf-8")
    json_out = tmp_path / "report.json"
    md_out = tmp_path / "report.md"
    monkeypatch.setenv("LANGSMITH_API_KEY", "")
    monkeypatch.setattr(
        langsmith_health,
        "parse_args",
        lambda: Namespace(
            dashboard_runs=dashboard,
            conformance_runs=None,
            registry=registry,
            endpoint=langsmith_health.DEFAULT_ENDPOINT,
            project=langsmith_health.DEFAULT_PROJECT,
            workflow_max_age_hours=192,
            trace_max_age_hours=24,
            failure_threshold=2,
            json_output=json_out,
            markdown_output=md_out,
            now=NOW.isoformat(),
        ),
    )
    assert langsmith_health.main() == 0
    assert json_out.is_file() and md_out.is_file()
    assert "degraded" in capsys.readouterr().out


def test_evaluate_pauses_rejects_non_iso_review_by() -> None:
    registry = {
        "repos": [
            {
                "repo": "stranske/Workflows",
                "rollout_status": "paused",
                "paused_at": "2026-08-01T12:00:00Z",
                "pause_reason": "paused",
                "pause_owner": "owner",
                "resume_condition": "resume",
                "review_by": "not-a-date",
            }
        ]
    }
    component = langsmith_health.evaluate_pauses(registry, now=NOW)
    assert any("review_by is not an ISO date" in reason for reason in component["reasons"])


def test_evaluate_pauses_flags_naive_paused_at_timestamps() -> None:
    registry = {
        "repos": [
            {
                "repo": "stranske/Workflows",
                "rollout_status": "paused",
                "paused_at": "2026-08-01T12:00:00",
                "pause_reason": "paused",
                "pause_owner": "owner",
                "resume_condition": "resume",
                "review_by": "2026-08-15",
            }
        ]
    }
    component = langsmith_health.evaluate_pauses(registry, now=NOW)
    assert any("timezone-aware ISO timestamp" in reason for reason in component["reasons"])


def test_parse_args_reads_cli_defaults(tmp_path: Path, monkeypatch) -> None:
    dashboard = tmp_path / "dashboard.json"
    dashboard.write_text("[]", encoding="utf-8")
    registry = tmp_path / "registry.json"
    registry.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "langsmith_observability_health.py",
            "--dashboard-runs",
            str(dashboard),
            "--json-output",
            str(tmp_path / "out.json"),
            "--markdown-output",
            str(tmp_path / "out.md"),
        ],
    )
    args = langsmith_health.parse_args()
    assert args.dashboard_runs == dashboard
    assert args.registry.name == "langsmith_fleet_registry.json"


def test_build_report_rejects_invalid_now_and_surfaces_trace_errors(
    tmp_path: Path, monkeypatch
) -> None:
    dashboard = tmp_path / "dashboard.json"
    dashboard.write_text(json.dumps({"workflow_runs": []}), encoding="utf-8")
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"repos": []}), encoding="utf-8")
    args = Namespace(
        now="not-a-timestamp",
        dashboard_runs=dashboard,
        conformance_runs=None,
        registry=registry,
        endpoint=langsmith_health.DEFAULT_ENDPOINT,
        project=langsmith_health.DEFAULT_PROJECT,
        workflow_max_age_hours=192,
        failure_threshold=2,
        trace_max_age_hours=24,
    )
    with pytest.raises(ValueError, match="--now must be an ISO timestamp"):
        langsmith_health.build_report(args)

    monkeypatch.setenv("LANGSMITH_API_KEY", "unit-key")

    def explode(**_kwargs: object) -> None:
        raise RuntimeError("smith down")

    monkeypatch.setattr(langsmith_health, "query_latest_trace", explode)
    report = langsmith_health.build_report(
        Namespace(
            now=NOW.isoformat(),
            dashboard_runs=dashboard,
            conformance_runs=dashboard,
            registry=registry,
            endpoint=langsmith_health.DEFAULT_ENDPOINT,
            project=langsmith_health.DEFAULT_PROJECT,
            workflow_max_age_hours=192,
            failure_threshold=2,
            trace_max_age_hours=24,
        )
    )
    assert report["human_attention_required"] is False
    trace = next(c for c in report["components"] if c["name"] == "langsmith_cloud_traces")
    assert "smith down" in trace["reasons"][0]


# --- scripts/runner_lib/core.py ------------------------------------------------


def test_parse_runner_output_joins_list_content_chunks_and_skips_blank_lines() -> None:
    payload = json.dumps(
        {
            "type": "message",
            "content": [{"text": "alpha"}, {"text": " "}, {"text": "beta"}],
        }
    )
    result = parse_runner_output("codex", payload)
    assert result.final_message == "alpha\nbeta"


def test_parse_runner_output_uses_nested_error_dict_text() -> None:
    line = json.dumps({"type": "error", "error": {"message": "nested boom"}})
    result = parse_runner_output("codex", line)
    assert result.error == "nested boom"


def test_json_lines_iterator_yields_only_dict_events() -> None:
    raw = "\n".join(
        ["not-json", "{bad-json", '{"type":"turn_context","payload":{"model":"m1"}}', "[1,2]"]
    )
    events = list(runner_core._json_lines(raw))
    assert events == [{"type": "turn_context", "payload": {"model": "m1"}}]


def test_assemble_prompt_injects_correction_scope(tmp_path: Path) -> None:
    request = json.loads(
        (
            Path(__file__).parents[1] / "fixtures/verifier_correction/integration-request.json"
        ).read_text(encoding="utf-8")
    )
    scope = {
        "schema": "closer-correction-coding-context/v1",
        "request_sha256": request["request_sha256"],
        "admitted_selector": {"repository": request["target"]["repository"]},
        "coding_budget": {
            "schema": "closer-correction-coding-budget/v1",
            "source": "github-actions-vars/ISSUE_PR_CONTEXT_TOKEN_BUDGET",
            "repository": request["target"]["repository"],
            "request_sha256": request["request_sha256"],
            "max_estimated_input_tokens": 100000,
            "native_capacity_attested": False,
        },
        "finding_text": "Exact finding for coverage test.",
        "incumbent": {"kind": "no_incumbent"},
        "required_tests": request["required_tests"],
        "original_issue_body": "ORIGINAL SCOPE",
    }
    (tmp_path / "base.md").write_text("BASE\n", encoding="utf-8")
    scope_file = tmp_path / "correction.json"
    scope_file.write_text(json.dumps(scope), encoding="utf-8")
    prompt = assemble_prompt(
        None,
        {
            "workspace": tmp_path,
            "base_prompt_file": "base.md",
            "output_file": "prompt.md",
            "correction_context_file": str(scope_file),
            "correction_token_budget": "12000",
        },
        "codex",
    )
    assert "ORIGINAL SCOPE" in prompt.text
    assert render_correction_context(scope) in prompt.text


def test_cmd_assemble_rejects_deployed_correction_sidecar(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORRECTION_CONTEXT_FILE", "/tmp/correction.json")
    args = runner_core.build_parser().parse_args(
        [
            "assemble-prompt",
            "--workspace",
            ".",
            "--base-prompt",
            "base.md",
            "--provider",
            "codex",
        ]
    )
    with pytest.raises(ValueError, match="typed_correction_effects_not_deployed"):
        runner_core._cmd_assemble(args)


class _CommentPageApi:
    repo = "owner/repo"

    def __init__(self, nodes: list[dict[str, Any]]) -> None:
        self.nodes = nodes
        self.calls: list[tuple[str, str]] = []

    def request(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        self.calls.append((method, path))
        if path != "/graphql":
            return {"id": 42, "node_id": "N_42"}
        return {
            "data": {
                "repository": {
                    "pullRequest": {
                        "comments": {
                            "nodes": self.nodes,
                            "pageInfo": {
                                "hasPreviousPage": False,
                                "startCursor": None,
                                "hasNextPage": False,
                                "endCursor": None,
                            },
                        }
                    }
                }
            }
        }


def test_write_completion_immutable_respects_newer_reservation_identity() -> None:
    record = {
        "provider": "codex",
        "pr_number": 3,
        "reservation_id": "keep-me",
        "status": "completed",
    }
    existing_completion = runner_core._build_marker(
        3,
        "codex",
        {
            "schema": "runner-completion-receipt/v1",
            "provider": "codex",
            "reservation_id": "keep-me",
            "record": {
                "provider": "codex",
                "pr_number": 3,
                "reservation_id": "keep-me",
                "status": "error",
            },
        },
        marker_prefix=runner_core.COMPLETION_MARKER_PREFIX,
    )
    reservation_new = runner_core._build_marker(
        3,
        "codex",
        {"provider": "codex", "pr_number": 3, "status": "pending", "reservation_id": "other"},
        marker_prefix=runner_core.RESERVATION_MARKER_PREFIX,
    )
    api = _CommentPageApi(
        [
            {
                "fullDatabaseId": 1,
                "body": existing_completion,
                "author": {"login": "github-actions", "__typename": "Bot"},
                "authorAssociation": "NONE",
            },
            {
                "fullDatabaseId": 2,
                "body": reservation_new,
                "author": {"login": "github-actions", "__typename": "Bot"},
                "authorAssociation": "NONE",
            },
        ]
    )
    storage = runner_core.PrCommentRunnerStorage(api)  # type: ignore[arg-type]
    assert storage.write_completion(3, "codex", record, immutable=True) is False
    assert ("POST", "/repos/owner/repo/issues/3/comments") not in api.calls
    assert not any(method == "PATCH" for method, _ in api.calls)

    reservation_same = runner_core._build_marker(
        3,
        "codex",
        {"provider": "codex", "pr_number": 3, "status": "pending", "reservation_id": "keep-me"},
        marker_prefix=runner_core.RESERVATION_MARKER_PREFIX,
    )
    api_same = _CommentPageApi(
        [
            {
                "fullDatabaseId": 1,
                "body": existing_completion,
                "author": {"login": "github-actions", "__typename": "Bot"},
                "authorAssociation": "NONE",
            },
            {
                "fullDatabaseId": 2,
                "body": reservation_same,
                "author": {"login": "github-actions", "__typename": "Bot"},
                "authorAssociation": "NONE",
            },
        ]
    )
    storage_same = runner_core.PrCommentRunnerStorage(api_same)  # type: ignore[arg-type]
    assert storage_same.write_completion(3, "codex", record, immutable=True) is True
    assert ("POST", "/repos/owner/repo/issues/3/comments") in api_same.calls


# --- scripts/repo_review_body_writer.py ----------------------------------------


def test_issue_format_loader_cleans_module_cache_when_exec_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body_writer._issue_format_validator.cache_clear()
    module = types.ModuleType("broken_loader")

    def boom(_module: types.ModuleType) -> None:
        raise RuntimeError("broken validator")

    spec = types.SimpleNamespace(
        name="broken_loader",
        loader=types.SimpleNamespace(exec_module=boom),
    )
    monkeypatch.setattr(body_writer.importlib.util, "spec_from_file_location", lambda *_a: spec)
    monkeypatch.setattr(body_writer.importlib.util, "module_from_spec", lambda _spec: module)
    with pytest.raises(RuntimeError, match="broken validator"):
        body_writer._issue_format_validator()
    assert "broken_loader" not in sys.modules
    body_writer._issue_format_validator.cache_clear()


def test_restore_non_body_fields_rejects_candidate_count_mismatch() -> None:
    before = {
        "converged_candidates": [{"title": "A", "body": "old"}, {"title": "B", "body": "old"}],
        "meta_candidate": None,
    }
    after = {"converged_candidates": [{"title": "A", "body": "new"}], "meta_candidate": None}
    restored, errors, count = body_writer.restore_non_body_fields(before, after)
    assert "candidate count changed" in errors[0]
    assert restored == before
    assert count == 0


def test_restore_non_body_fields_removes_body_when_agent_clears_it() -> None:
    before = {"converged_candidates": [{"title": "A", "body": "old"}], "meta_candidate": None}
    after = {"converged_candidates": [{"title": "A"}], "meta_candidate": None}
    restored, errors, count = body_writer.restore_non_body_fields(before, after)
    assert errors == [] and count == 0
    assert "body" not in restored["converged_candidates"][0]


def test_run_prints_sync_success_and_parse_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    steward = tmp_path / "Workflows-steward"
    registry_path = steward / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text("{}", encoding="utf-8")
    output_dir = tmp_path / "out"
    converged = body_writer.converged_path(output_dir, "stranske/Example")
    converged.parent.mkdir(parents=True)
    converged.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(
        body_writer,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo="stranske/Example", local_path="consumer")],
            [],
        ),
    )
    monkeypatch.setattr(
        body_writer, "verify_clean_sync", lambda _path: (True, "HEAD matches origin/main")
    )
    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(registry_path),
        repo="stranske/Example",
        skip_sync_check=False,
        agent="claude",
        timeout=30,
        validate_only=False,
    )
    assert body_writer.run(args) == 1
    err = capsys.readouterr()
    assert "HEAD matches origin/main" in err.out
    assert "cannot parse converged.json" in err.err


def test_run_reports_converged_restore_write_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output_dir = tmp_path / "out"
    repo = "stranske/Example"
    registry = tmp_path / "Workflows-steward" / "config" / "repo_review_registry.json"
    registry.parent.mkdir(parents=True)
    registry.write_text("{}", encoding="utf-8")
    path = body_writer.converged_path(output_dir, repo)
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps({"repo": repo, "converged_candidates": [], "meta_candidate": None}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        body_writer,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo=repo, local_path="Workflows-steward")],
            [],
        ),
    )

    def fake_writer(**_kwargs: object) -> tuple[bool, str]:
        path.write_text(
            json.dumps(
                {"repo": "stranske/Wrong", "converged_candidates": [], "meta_candidate": None}
            ),
            encoding="utf-8",
        )
        return True, "ok"

    monkeypatch.setattr(body_writer, "run_body_writer", fake_writer)
    monkeypatch.setattr(body_writer, "validate_body_data", lambda *_a, **_k: ([], [], 0, 0))

    real_write_text = Path.write_text
    writes = {"count": 0}

    def guarded_write_text(self: Path, *args: object, **kwargs: object) -> None:
        if self == path:
            writes["count"] += 1
            if writes["count"] > 1:
                raise OSError("disk full")
        real_write_text(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "write_text", guarded_write_text)
    assert (
        body_writer.run(
            SimpleNamespace(
                output_dir=str(output_dir),
                registry=str(registry),
                repo=repo,
                skip_sync_check=True,
                agent="claude",
                timeout=30,
                validate_only=False,
            )
        )
        == 1
    )


def test_validate_only_rejects_unparseable_converged_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steward = tmp_path / "Workflows-steward"
    registry_path = steward / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text("{}", encoding="utf-8")
    output_dir = tmp_path / "out"
    converged = body_writer.converged_path(output_dir, "stranske/Example")
    converged.parent.mkdir(parents=True)
    converged.write_text("{bad", encoding="utf-8")
    monkeypatch.setattr(
        body_writer,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo="stranske/Example", local_path="Workflows-steward")],
            [],
        ),
    )
    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(registry_path),
        repo="stranske/Example",
        skip_sync_check=True,
        agent="claude",
        timeout=30,
        validate_only=True,
    )
    assert body_writer.run(args) == 1


def test_build_prompt_collects_invalid_converged_json(tmp_path: Path, monkeypatch) -> None:
    output_dir = tmp_path / "out"
    converged = body_writer.converged_path(output_dir, "stranske/Example")
    converged.parent.mkdir(parents=True)
    converged.write_text("{bad", encoding="utf-8")
    template = tmp_path / "template.md"
    template.write_text("TEMPLATE {{repo}}\n", encoding="utf-8")
    monkeypatch.setattr(body_writer, "canonical_body_writer_prompt", lambda: template)
    prompt = body_writer.build_prompt(
        repo="stranske/Example",
        output_dir=output_dir,
        repo_path=tmp_path,
    )
    tooling_root = Path(body_writer.__file__).resolve().parent.parent
    expected = (
        "You are running the body-writer pass for **stranske/Example**.\n\n"
        "Variables:\n"
        "- `<REPO>` = `stranske/Example`\n"
        "- `<REPO_SAFE>` = `stranske__Example`\n"
        f"- `<LOCAL_REPO_PATH>` = `{tmp_path}`\n"
        f"- `<TOOLING_ROOT>` = `{tooling_root}`\n\n"
        f"- Converged.json: `{converged}`\n\n"
        "The local repo has been synced to origin head before this pass; cite "
        "files and line numbers from the current checkout. If a candidate's "
        "structured `design_refs` / `implementation_refs` cite files that no "
        "longer exist in current main (gap was shipped in an unpulled PR), "
        'record `body: "INSUFFICIENT_EVIDENCE: <reason>"` rather than '
        "fabricating. INSUFFICIENT_EVIDENCE is a legitimate outcome.\n\n"
        "After writing, validate:\n\n"
        f"  python {shlex.quote(str(tooling_root / 'scripts/repo_review_round2_schema.py'))} "
        f"--converged {shlex.quote(str(converged))} "
        f"--expected-repo {shlex.quote('stranske/Example')}\n\n"
        "Then run the stricter body/path validator. Do not report success unless it "
        "exits zero:\n\n"
        f"  python {shlex.quote(str(tooling_root / 'scripts/repo_review_body_writer.py'))} "
        f"--repo {shlex.quote('stranske/Example')} "
        f"--output-dir {shlex.quote(str(output_dir))} --registry "
        f"{shlex.quote(str(Path('config/repo_review_registry.json')))} "
        "--validate-only --skip-sync-check\n\n"
        "Return a SHORT (<200 words) report: titles + char counts of new or "
        "repaired bodies, any INSUFFICIENT_EVIDENCE markings, validation result.\n\n"
        "---\n\n"
        "TEMPLATE {{repo}}\n"
    )
    assert prompt == expected
    assert "BODY REPAIR REQUIRED" not in prompt


def test_build_prompt_lists_body_quality_errors(tmp_path: Path, monkeypatch) -> None:
    output_dir = tmp_path / "out"
    converged = body_writer.converged_path(output_dir, "stranske/Example")
    converged.parent.mkdir(parents=True)
    converged.write_text(
        json.dumps(
            {
                "converged_candidates": [{"title": "Issue title", "body": "too short"}],
                "meta_candidate": None,
            }
        ),
        encoding="utf-8",
    )
    template = tmp_path / "template.md"
    template.write_text("{{repo}} {{repair_targets}}", encoding="utf-8")
    monkeypatch.setattr(body_writer, "canonical_body_writer_prompt", lambda: template)
    monkeypatch.setattr(
        body_writer,
        "body_quality_errors",
        lambda *_a, **_k: ["body below minimum length"],
    )
    prompt = body_writer.build_prompt(
        repo="stranske/Example",
        output_dir=output_dir,
        repo_path=tmp_path,
    )
    assert "body below minimum length" in prompt
    assert "Issue title" in prompt
