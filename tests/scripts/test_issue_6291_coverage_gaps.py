"""Coverage gaps for scripts/langchain/pr_verifier and scripts/runner_lib/core (#6291)."""

from __future__ import annotations

import json
import types
from pathlib import Path
from typing import Any

import pytest
import scripts.langchain.pr_verifier as pr_verifier
import scripts.runner_lib.core as runner_core
from scripts.runner_lib import assemble_prompt, parse_runner_output


class MemoryRunnerStorage:
    def __init__(self) -> None:
        self.records: dict[tuple[int, str], dict[str, Any]] = {}

    def read_record(self, pr_number: int, provider: str) -> dict[str, Any] | None:
        record = self.records.get((pr_number, provider))
        return dict(record) if record else None

    def write_record(self, pr_number: int, provider: str, record: dict[str, Any]) -> None:
        self.records[(pr_number, provider)] = dict(record)


def test_classify_change_type_collects_paths_from_plus_minus_headers_only() -> None:
    diff = "\n".join(
        [
            "--- a/.github/workflows/ci.yml",
            "+++ b/.github/workflows/ci.yml",
            "--- a/docs/WORKFLOWS.md",
            "+++ b/docs/WORKFLOWS.md",
        ]
    )
    assert pr_verifier._classify_change_type(diff) == "infrastructure"


def test_load_prompt_falls_back_to_embedded_template_when_file_absent(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(pr_verifier, "PROMPT_PATH", tmp_path / "missing.md")
    loaded = pr_verifier._load_prompt()
    assert loaded == pr_verifier._ensure_prompt_rubric(pr_verifier.PR_EVALUATION_PROMPT)


def test_code_fence_marker_rejects_info_strings_with_interior_backticks() -> None:
    assert pr_verifier._code_fence_marker("```python`broken") is None


def test_comparison_runner_run_single_surfaces_invoke_failure_without_recovery(
    monkeypatch,
) -> None:
    def boom(*_args, **_kwargs):
        raise RuntimeError("model unavailable")

    monkeypatch.setattr(pr_verifier, "_evaluate_chunked", lambda *a, **k: None)
    monkeypatch.setattr(pr_verifier, "_invoke_llm", boom)
    monkeypatch.setattr(pr_verifier, "_maybe_recover_partition_diagnostics", lambda *a, **k: None)
    runner = pr_verifier.ComparisonRunner(
        context="ctx",
        diff=None,
        prompt="prompt",
        clients=[(object(), "openai", "unit")],
    )
    result = runner.run_single(object(), "openai", "unit-test-model")
    assert result.used_llm is False
    assert result.verdict == "CONCERNS"
    assert any("LLM evaluation could not run" in concern for concern in result.concerns)


def test_capture_failure_compare_json_writes_output_and_semantic_envelope(
    tmp_path, monkeypatch, capsys
) -> None:
    context = tmp_path / "context.md"
    context.write_bytes(b"\xff\xfe")
    out = tmp_path / "report.md"
    monkeypatch.setenv("VERIFIER_SEMANTIC_MODE", "1")
    monkeypatch.setattr(
        pr_verifier,
        "evaluate_pr_multiple",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not evaluate")),
    )
    monkeypatch.setattr(
        pr_verifier.sys,
        "argv",
        [
            "pr_verifier.py",
            "--context-file",
            str(context),
            "--compare",
            "--json",
            "--output-file",
            str(out),
        ],
    )
    pr_verifier.main()
    payload = json.loads(capsys.readouterr().out)
    assert payload["results"][0]["verdict"] == "FAIL"
    assert payload["semantic_acceptance"]["admission"]["verdict"] == "CONCERNS"
    assert out.is_file() and "FAIL" in out.read_text(encoding="utf-8")


def test_materialize_reference_packs_copies_sparse_directory_trees(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    plan = types.SimpleNamespace(
        name="bundle",
        repo="owner/bundle",
        ref="main",
        paths=["tree"],
        checkout_path=".reference/bundle",
    )
    monkeypatch.setattr(
        runner_core,
        "_load_reference_packs_module",
        lambda: types.SimpleNamespace(
            load_reference_packs=lambda _workspace: types.SimpleNamespace(
                exists=True, packs=[plan]
            ),
            build_checkout_plan=lambda _packs: [plan],
        ),
    )

    def fake_run_git(command: list[str], env: dict[str, str] | None = None) -> None:
        if command[:2] == ["git", "clone"]:
            tree = Path(command[-1]) / "tree"
            tree.mkdir(parents=True)
            (tree / "nested.txt").write_text("nested", encoding="utf-8")

    monkeypatch.setattr(runner_core, "_run_git", fake_run_git)
    summary = runner_core.materialize_reference_packs(tmp_path)
    assert summary is not None
    assert (tmp_path / ".reference" / "bundle" / "tree" / "nested.txt").read_text() == "nested"


def test_materialize_orchestrator_skill_noop_when_plan_disabled(
    monkeypatch, tmp_path: Path
) -> None:
    fake_skill = types.SimpleNamespace(resolve_orchestrator_skill_plan=lambda *_a, **_k: None)
    monkeypatch.setattr(runner_core, "_load_orchestrator_skill_module", lambda: fake_skill)
    assert runner_core.materialize_orchestrator_skill(tmp_path) is None


def test_materialize_orchestrator_skill_rejects_missing_named_pack(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    plan = types.SimpleNamespace(
        pack="missing-pack", repo=None, ref=None, paths=[], checkout_path="."
    )
    fake_skill = types.SimpleNamespace(resolve_orchestrator_skill_plan=lambda *_a, **_k: plan)
    fake_reference_packs = types.SimpleNamespace(
        load_reference_packs=lambda _workspace: types.SimpleNamespace(packs=[]),
        build_checkout_plan=lambda _packs: [],
    )
    monkeypatch.setattr(runner_core, "_load_orchestrator_skill_module", lambda: fake_skill)
    monkeypatch.setattr(runner_core, "_load_reference_packs_module", lambda: fake_reference_packs)
    with pytest.raises(ValueError, match="orchestrator skill reference pack not found"):
        runner_core.materialize_orchestrator_skill(tmp_path, enabled_override=True)


def test_assemble_prompt_reads_absolute_keepalive_appendix(tmp_path: Path) -> None:
    (tmp_path / "base.md").write_text("base", encoding="utf-8")
    appendix = tmp_path / "tasks.md"
    appendix.write_text("lane tasks", encoding="utf-8")
    prompt = assemble_prompt(
        None,
        {
            "workspace": tmp_path,
            "base_prompt_file": "base.md",
            "mode": "keepalive",
            "task_appendix_file": str(appendix),
        },
        "codex",
    )
    assert "lane tasks" in prompt.text


def test_codex_legacy_json_config_line_reports_model() -> None:
    raw = json.dumps({"model": "gpt-6.2-sol"})
    assert runner_core.extract_reported_model("codex", raw) == "gpt-6.2-sol"


def test_parse_runner_output_collects_nested_error_payload() -> None:
    line = json.dumps(
        {
            "type": "error",
            "error": {"message": "nested failure", "text": "detail"},
        }
    )
    result = parse_runner_output("codex", line)
    assert result.success is False
    assert "nested failure" in (result.error or "")


def test_repo_variable_storage_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner_core, "_github_context", lambda: ("owner/repo", "token"))
    storage = runner_core.RepoVariableRunnerStorage.from_environment()
    assert storage.api.repo == "owner/repo"


def test_fallback_storage_reads_legacy_when_primary_record_absent() -> None:
    primary, fallback = MemoryRunnerStorage(), MemoryRunnerStorage()
    fallback.records[(7, "claude")] = {"status": "completed"}
    wrapped = runner_core.FallbackRunnerStorage(primary, fallback)
    assert wrapped.read_record(7, "claude") == {"status": "completed"}


def test_authority_challenge_requires_auto_storage() -> None:
    with pytest.raises(ValueError, match="authoritative auto storage"):
        runner_core.should_dispatch(
            1,
            "a" * 40,
            "codex",
            storage=MemoryRunnerStorage(),
            authority_challenge=True,
        )


def test_finalize_authority_challenge_fails_closed_when_primary_read_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FailingRead(MemoryRunnerStorage):
        def read_record(self, pr_number: int, provider: str) -> dict[str, Any] | None:
            raise RuntimeError("primary offline")

    primary = FailingRead()
    storage = runner_core.FallbackRunnerStorage(primary, MemoryRunnerStorage())
    monkeypatch.setattr(
        runner_core, "_authority_challenge_command", lambda *_args: {"granted": True}
    )
    decision = runner_core.finalize_authority_challenge(9, "b" * 40, "codex", storage=storage)
    assert not decision.should_dispatch
    assert decision.reason == "authoritative-storage-unavailable"


def test_release_authority_challenge_returns_false_when_reservation_read_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FailingRead(MemoryRunnerStorage):
        def read_record(self, pr_number: int, provider: str) -> dict[str, Any] | None:
            raise RuntimeError("primary offline")

    storage = runner_core.FallbackRunnerStorage(FailingRead(), MemoryRunnerStorage())
    assert runner_core.release_authority_challenge(9, "b" * 40, "codex", storage=storage) is False


def test_record_completion_cli_reads_raw_output_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = tmp_path / "codex.jsonl"
    raw.write_text(json.dumps({"type": "result", "message": "done"}) + "\n", encoding="utf-8")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    storage = MemoryRunnerStorage()

    class RecordingStorage:
        def read_record(self, pr_number: int, provider: str) -> dict[str, Any] | None:
            return storage.read_record(pr_number, provider)

        def write_record(self, pr_number: int, provider: str, record: dict[str, Any]) -> None:
            storage.write_record(pr_number, provider, record)

    monkeypatch.setattr(
        runner_core,
        "_storage_from_name",
        lambda _name: RecordingStorage(),
    )
    args = runner_core.build_parser().parse_args(
        [
            "record-completion",
            "--pr-number",
            "42",
            "--head-sha",
            "a" * 40,
            "--provider",
            "codex",
            "--exit-code",
            "0",
            "--raw-output-file",
            str(raw),
            "--storage",
            "pr-comment",
        ]
    )
    assert runner_core._cmd_record_completion(args) == 0
    saved = storage.read_record(42, "codex")
    assert saved is not None
    assert saved["status"] == "completed"


def test_pr_comment_iter_comments_rejects_non_dict_nodes() -> None:
    class FakeApi:
        repo = "owner/repo"

        def request(self, _method: str, _path: str, _body: dict[str, Any]) -> dict[str, Any]:
            return {
                "data": {
                    "repository": {
                        "pullRequest": {
                            "comments": {
                                "nodes": ["not-a-dict"],
                                "pageInfo": {"hasNextPage": False, "endCursor": None},
                            }
                        }
                    }
                }
            }

    storage = runner_core.PrCommentRunnerStorage(FakeApi())  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="Unstable runner comment cursor"):
        list(storage._iter_comments(3))


def test_unproductive_retry_available_at_without_prior_record() -> None:
    assert runner_core._unproductive_retry_available_at(None) is None


def test_continuation_completion_count_recovers_from_invalid_counter() -> None:
    prior = {"unproductive_completions": "not-a-number", "productive": False}
    assert runner_core._continuation_completion_count(prior) == 0


def test_parse_runner_output_joins_text_chunks_from_content_arrays() -> None:
    payload = json.dumps(
        {
            "type": "message",
            "content": [{"text": "hello"}, {"text": "world"}],
        }
    )
    result = parse_runner_output("claude", payload)
    assert "hello" in result.final_message
    assert "world" in result.final_message


def test_completion_needs_continuation_when_tasks_remain_on_same_head() -> None:
    prior = {
        "observed_head_sha": "abc",
        "head_sha": "abc",
        "tasks_total_after": 3,
        "tasks_completed_after": 1,
    }
    assert runner_core._completion_needs_continuation(prior) is True
