"""Coverage gaps for scripts/langchain/pr_verifier and scripts/runner_lib/core (#6291)."""

from __future__ import annotations

import json
import sys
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
    # The nested message, not the raw JSON event fallback.
    assert result.error == "nested failure"


def test_repo_variable_storage_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner_core, "_github_context", lambda: ("owner/repo", "token"))
    storage = runner_core.RepoVariableRunnerStorage.from_environment()
    assert storage.api.repo == "owner/repo"
    assert storage.api.token == "token"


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
    # The summary comes from the raw output file, not the "No output captured" default.
    assert saved["result"]["summary"] == "done"
    assert saved["result"]["final_message_chars"] == len("done")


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
    prior = {"continuation_completions": "not-a-number", "unproductive_completions": 2}
    # An unparseable continuation counter falls back to the unproductive tally.
    assert runner_core._continuation_completion_count(prior) == 2
    # An unparseable unproductive tally itself still counts as zero.
    bad_tally = {"unproductive_completions": "not-a-number", "productive": False}
    assert runner_core._continuation_completion_count(bad_tally) == 0


def test_parse_runner_output_joins_text_chunks_from_content_arrays() -> None:
    payload = json.dumps(
        {
            "type": "message",
            "content": [{"text": "hello"}, {"text": "   "}, {"text": "world"}],
        }
    )
    result = parse_runner_output("codex", payload)
    assert result.final_message == "hello\nworld"


def test_completion_needs_continuation_when_tasks_remain_on_same_head() -> None:
    prior = {
        "observed_head_sha": "abc",
        "head_sha": "abc",
        "tasks_total_after": 3,
        "tasks_completed_after": 1,
    }
    assert runner_core._completion_needs_continuation(prior) is True
    assert runner_core._completion_needs_continuation(None) is False
    assert runner_core._completion_needs_continuation({}) is False


# --- #6291 closer repair: remaining scripts/runner_lib/core.py units ---------------------------

HEAD = "c" * 40


def _comment_node(
    comment_id: int, body: str | None, *, login: str | None = None, association: str = ""
) -> dict[str, Any]:
    author = {"login": login, "__typename": "User"} if login else None
    return {
        "fullDatabaseId": comment_id,
        "body": body,
        "author": author,
        "authorAssociation": association or None,
    }


class CommentPageApi:
    """Serve one GraphQL comment page and record REST writes."""

    repo = "owner/repo"

    def __init__(self, nodes: list[dict[str, Any]], page_info: dict[str, Any] | None = None):
        self.nodes = nodes
        self.page_info = page_info or {
            "hasPreviousPage": False,
            "startCursor": None,
            "hasNextPage": False,
            "endCursor": None,
        }
        self.calls: list[tuple[str, str]] = []

    def request(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        self.calls.append((method, path))
        if path == "/graphql":
            return {
                "data": {
                    "repository": {
                        "pullRequest": {
                            "comments": {"nodes": self.nodes, "pageInfo": self.page_info}
                        }
                    }
                }
            }
        return {"id": 999}


def _receipt_body(pr: int, provider: str, receipt: dict[str, Any]) -> str:
    return runner_core._build_marker(
        pr, provider, receipt, marker_prefix=runner_core.COMPLETION_MARKER_PREFIX
    )


def _reservation_body(pr: int, provider: str, record: dict[str, Any]) -> str:
    return runner_core._build_marker(
        pr, provider, record, marker_prefix=runner_core.RESERVATION_MARKER_PREFIX
    )


def test_iter_comments_rejects_out_of_order_comment_ids() -> None:
    api = CommentPageApi([_comment_node(2, "b"), _comment_node(1, "a")])
    storage = runner_core.PrCommentRunnerStorage(api)  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="Unstable runner comment cursor"):
        list(storage._iter_comments(3))


def test_iter_comments_rejects_missing_cursor_when_more_pages_remain() -> None:
    api = CommentPageApi(
        [_comment_node(5, "latest")],
        {"hasPreviousPage": True, "startCursor": None, "hasNextPage": False, "endCursor": None},
    )
    storage = runner_core.PrCommentRunnerStorage(api)  # type: ignore[arg-type]
    comments = storage._iter_comments(3, direction="desc")
    assert next(comments)["id"] == 5
    with pytest.raises(RuntimeError, match="Unstable runner comment cursor"):
        next(comments)


def test_find_comment_returns_none_without_matching_marker() -> None:
    marker = runner_core._build_marker(3, "codex", {"provider": "codex"})
    unmatched = runner_core.PrCommentRunnerStorage(
        CommentPageApi([_comment_node(1, "plain text")])  # type: ignore[arg-type]
    )
    matched = runner_core.PrCommentRunnerStorage(
        CommentPageApi([_comment_node(1, "plain text"), _comment_node(2, marker)])  # type: ignore[arg-type]
    )
    assert unmatched._find_comment(3, "codex") is None
    found = matched._find_comment(3, "codex")
    assert found is not None and found["id"] == 2


def test_pr_comment_read_record_skips_bodyless_and_invalid_receipts() -> None:
    reservation = {"provider": "codex", "pr_number": 3, "reservation_id": "r1", "status": "pending"}
    valid_record = {**reservation, "status": "completed"}
    nodes = [
        _comment_node(1, _reservation_body(3, "codex", reservation)),
        _comment_node(2, None),
        _comment_node(
            3,
            _receipt_body(
                3,
                "codex",
                {
                    "schema": "runner-completion-receipt/v0",
                    "provider": "codex",
                    "reservation_id": "r1",
                    "record": valid_record,
                },
            ),
        ),
        _comment_node(
            4,
            _receipt_body(
                3,
                "codex",
                {
                    "schema": "runner-completion-receipt/v1",
                    "provider": "codex",
                    "reservation_id": "r1",
                    "record": {**reservation, "note": "non-terminal"},
                },
            ),
        ),
    ]
    storage = runner_core.PrCommentRunnerStorage(CommentPageApi(nodes))  # type: ignore[arg-type]
    assert storage.read_record(3, "codex") == reservation


def test_pr_comment_read_record_prefers_newest_receipt_for_reservation() -> None:
    reservation = {"provider": "codex", "pr_number": 3, "reservation_id": "r1", "status": "pending"}

    def receipt(summary: str) -> str:
        record = {**reservation, "status": "completed", "summary": summary}
        return _receipt_body(
            3,
            "codex",
            {
                "schema": "runner-completion-receipt/v1",
                "provider": "codex",
                "reservation_id": "r1",
                "record": record,
            },
        )

    nodes = [
        _comment_node(1, _reservation_body(3, "codex", reservation)),
        _comment_node(2, receipt("older")),
        _comment_node(3, receipt("newer")),
    ]
    storage = runner_core.PrCommentRunnerStorage(CommentPageApi(nodes))  # type: ignore[arg-type]
    record = storage.read_record(3, "codex")
    assert record is not None and record["summary"] == "newer"


def test_write_completion_ignores_untrusted_and_bodyless_comments() -> None:
    record = {"provider": "codex", "pr_number": 3, "reservation_id": "r1", "status": "completed"}
    forged = _receipt_body(
        3,
        "codex",
        {
            "schema": "runner-completion-receipt/v1",
            "provider": "codex",
            "reservation_id": "r1",
            "record": {**record, "status": "error"},
        },
    )
    other_attempt = _receipt_body(
        3,
        "codex",
        {
            "schema": "runner-completion-receipt/v1",
            "provider": "codex",
            "reservation_id": "r0",
            "record": {**record, "reservation_id": "r0"},
        },
    )
    api = CommentPageApi(
        [
            _comment_node(1, _reservation_body(3, "codex", record)),
            _comment_node(2, other_attempt),
            _comment_node(3, forged, login="mallory", association="NONE"),
            _comment_node(4, None),
        ]
    )
    storage = runner_core.PrCommentRunnerStorage(api)  # type: ignore[arg-type]
    assert storage.write_completion(3, "codex", record) is True
    assert ("POST", "/repos/owner/repo/issues/3/comments") in api.calls
    assert not any(method == "PATCH" for method, _ in api.calls)


def test_fallback_storage_write_stops_at_primary_until_primary_fails() -> None:
    primary, fallback = MemoryRunnerStorage(), MemoryRunnerStorage()
    wrapped = runner_core.FallbackRunnerStorage(primary, fallback)
    wrapped.write_record(1, "codex", {"status": "pending"})
    assert primary.records == {(1, "codex"): {"status": "pending"}}
    assert fallback.records == {}

    wrapped._use_fallback = True
    wrapped.write_record(2, "codex", {"status": "pending"})
    assert (2, "codex") not in primary.records
    assert fallback.records == {(2, "codex"): {"status": "pending"}}


class ScriptedStorage:
    """Primary store whose reads follow a script and whose writes can fail."""

    def __init__(self, reads: list[Any], *, write_error: bool = False) -> None:
        self.reads = list(reads)
        self.write_error = write_error
        self.writes: list[dict[str, Any]] = []

    def read_record(self, pr_number: int, provider: str) -> dict[str, Any] | None:
        value = self.reads.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    def write_record(self, pr_number: int, provider: str, record: dict[str, Any]) -> None:
        if self.write_error:
            raise RuntimeError("write timed out")
        self.writes.append(dict(record))


class AccessCheckedVariables(runner_core.RepoVariableRunnerStorage):
    def __init__(self) -> None:
        self.require_access_calls: list[bool] = []

    def read_record(
        self, pr_number: int, provider: str, *, require_access: bool = False
    ) -> dict[str, Any] | None:
        self.require_access_calls.append(require_access)
        return None


def _authority_commands(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    commands: list[str] = []

    def fake_command(action: str, *_args: Any) -> dict[str, Any]:
        commands.append(action)
        return {"prepared": True, "released": True}

    monkeypatch.setattr(runner_core, "_authority_challenge_command", fake_command)
    return commands


def test_authority_challenge_prewrite_reread_requires_variable_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands = _authority_commands(monkeypatch)
    primary = ScriptedStorage([None, None])
    variables = AccessCheckedVariables()
    storage = runner_core.FallbackRunnerStorage(primary, variables)
    decision = runner_core.should_dispatch(
        4, HEAD, "codex", storage=storage, authority_challenge=True
    )
    assert decision.should_dispatch and decision.reason == "due-authority-challenge"
    assert variables.require_access_calls == [True, True]
    assert commands == ["prepare"]
    assert primary.writes and primary.writes[0]["head_sha"] == HEAD


def test_authority_challenge_keeps_ledger_when_reservation_state_is_unreadable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands = _authority_commands(monkeypatch)
    primary = ScriptedStorage(
        [None, None, RuntimeError("recheck offline"), RuntimeError("reconcile offline")],
        write_error=True,
    )
    storage = runner_core.FallbackRunnerStorage(primary, MemoryRunnerStorage())
    decision = runner_core.should_dispatch(
        4, HEAD, "codex", storage=storage, authority_challenge=True
    )
    assert not decision.should_dispatch
    assert decision.reason == "authoritative-storage-unavailable"
    # An ambiguous write must never refund the prepared challenge.
    assert commands == ["prepare"]
    assert primary.reads == []


def test_authority_challenge_denies_when_reconciled_reservation_is_foreign(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands = _authority_commands(monkeypatch)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_RUN_ID", "11")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    foreign = {"status": "pending", "head_sha": HEAD, "workflow_attempt_id": "owner/repo:10:1"}
    primary = ScriptedStorage([None, None, foreign, foreign], write_error=True)
    storage = runner_core.FallbackRunnerStorage(primary, MemoryRunnerStorage())
    decision = runner_core.should_dispatch(
        4, HEAD, "codex", storage=storage, authority_challenge=True
    )
    assert not decision.should_dispatch
    assert decision.reason == "authoritative-storage-unavailable"
    assert commands == ["prepare"]


def test_authority_challenge_continues_when_own_reservation_persisted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands = _authority_commands(monkeypatch)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_RUN_ID", "11")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    own = {"status": "pending", "head_sha": HEAD, "workflow_attempt_id": "owner/repo:11:1"}
    primary = ScriptedStorage([None, None, own, own], write_error=True)
    storage = runner_core.FallbackRunnerStorage(primary, MemoryRunnerStorage())
    decision = runner_core.should_dispatch(
        4, HEAD, "codex", storage=storage, authority_challenge=True
    )
    assert decision.should_dispatch
    assert decision.reason == "due-authority-challenge"
    assert commands == ["prepare"]


def test_release_authority_challenge_rejects_non_authoritative_storage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands = _authority_commands(monkeypatch)
    assert (
        runner_core.release_authority_challenge(4, HEAD, "codex", storage=MemoryRunnerStorage())
        is False
    )
    assert commands == []


def test_completion_productivity_unmeasured_without_observed_head() -> None:
    snapshot = {"schema": 1, "total": 2, "completed": 1, "fingerprint": "a" * 64}
    produced, fields = runner_core._derive_completion_productivity(
        {},
        reserved_head_sha=HEAD,
        observed_head_sha="",
        task_progress_after=snapshot,
        fallback=True,
    )
    assert produced is None
    assert fields["task_progress_reason"] == "head-unmeasured"


def test_record_completion_rejects_unknown_completion_reason() -> None:
    storage = MemoryRunnerStorage()
    with pytest.raises(ValueError, match="Invalid runner completion reason"):
        runner_core.record_completion(
            4,
            HEAD,
            "codex",
            {"success": True, "summary": "ok"},
            storage=storage,
            completion_reason="not-a-reason",
        )
    assert storage.records == {}


def test_record_completion_replay_keeps_partial_progress_incomplete() -> None:
    storage = MemoryRunnerStorage()
    key = runner_core._runner_key(4, HEAD, "codex")
    storage.records[(4, "codex")] = {
        "provider": "codex",
        "pr_number": 4,
        "head_sha": HEAD,
        "key": key,
        "status": "completed",
        "observed_head_sha": HEAD,
        "tasks_total_after": 3,
        "tasks_completed_after": 1,
    }
    runner_core.record_completion(4, HEAD, "codex", {"success": True}, storage=storage)
    assert storage.records[(4, "codex")]["completion_incomplete"] is True


# --- #6291 closer repair: uncovered non-grammar scripts/langchain/pr_verifier.py units ---------


def test_fit_required_evidence_rejects_unclosed_fence_and_skips_overall_option() -> None:
    statuses = "- Overall retrieval status: **present**\n- PR body: **present**\n\n"
    evidence = statuses + "### Bounded PR body\nbody text\n```\nunterminated fence\n"
    assert pr_verifier._fit_required_evidence_prompt(evidence, [{"body"}], 10_000) is None
    closed = statuses + "### Bounded PR body\nbody text\n"
    fitted = pr_verifier._fit_required_evidence_prompt(closed, [{"overall"}, {"body"}], 10_000)
    assert fitted is not None and fitted[1] == ("body",)
    assert pr_verifier._fit_required_evidence_prompt(closed, [{"overall"}], 10_000) is None


def test_acceptance_discovery_coverage_unavailable_for_malformed_inventory() -> None:
    def sections(preamble: str) -> list[tuple[str, str]]:
        return [("preamble", preamble)]

    no_json = "## Context source coverage\nno inventory here"
    not_dict = '## Context source coverage\n```json\n{"acceptance_source_discovery": []}\n```'
    included = (
        "## Context source coverage\n```json\n"
        '{"acceptance_source_discovery": {"status": "included"}}\n```'
    )
    assert pr_verifier._acceptance_discovery_coverage(sections(no_json)) == "unavailable"
    assert pr_verifier._acceptance_discovery_coverage(sections(not_dict)) == "unavailable"
    assert pr_verifier._acceptance_discovery_coverage(sections(included)) == "complete"


def test_build_prompt_inputs_marks_upstream_truncated_context_diff() -> None:
    context = "\n".join(
        [
            "# Verifier context",
            "## PR Diff (full)",
            "```diff",
            "diff --git a/x.py b/x.py",
            "--- a/x.py",
            "+++ b/x.py",
            "@@ -1 +1 @@",
            "-a",
            "+b",
            "...diff truncated after 500 characters.",
            "```",
        ]
    )
    inputs = pr_verifier.build_prompt_inputs(context, None)
    assert inputs.coverage.code == "truncated"
    assert any("context builder truncated" in reason for reason in inputs.coverage.reasons)


def test_evaluation_output_text_skips_invalid_json_braces_in_raw_detail() -> None:
    result = pr_verifier.EvaluationResult(
        verdict="FAIL",
        summary="broken",
        raw_content='{not json} {"verdict": "PASS"} tail',
    )
    text = pr_verifier._evaluation_output_text(result)
    assert "{not json}" in text
    assert '"PASS"' not in text
    assert "tail" in text


def test_prepare_prompt_uses_infrastructure_prompt_without_custom_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(pr_verifier, "PROMPT_PATH", tmp_path / "missing.md")
    diff = "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
    prompt = pr_verifier._prepare_prompt("ctx", diff)
    assert "infrastructure and platform files" in prompt


def test_bounded_diff_for_classification_stops_at_line_and_header_limits() -> None:
    first = "diff --git a/one b/one"
    late = "diff --git a/late b/late"
    long_diff = "\n".join([first, *[""] * 1000, late])
    assert pr_verifier._bounded_diff_for_classification(long_diff) == first

    headers = [f"+++ {n % 10}" for n in range(600)]
    bounded = pr_verifier._bounded_diff_for_classification("\n".join(headers))
    assert bounded.splitlines() == headers[:500]


def test_legacy_capacity_route_rejects_anthropic_proxy_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from langchain_anthropic import ChatAnthropic

    def unavailable(*_args: Any) -> Any:
        raise pr_verifier.NativeCapacityUnavailable("no facts")

    monkeypatch.delenv("VERIFIER_EVIDENCE_PROFILE", raising=False)
    monkeypatch.setattr(pr_verifier, "native_capacity_facts_for", unavailable)
    official = ChatAnthropic(model="claude-unit", api_key="k")
    proxied = ChatAnthropic(model="claude-unit", api_key="k", base_url="https://proxy.invalid")
    assert pr_verifier._legacy_capacity_route(official) is True
    assert pr_verifier._legacy_capacity_route(proxied) is False


def test_native_capacity_contract_without_provider_sdks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "langchain_openai", None)
    monkeypatch.setitem(sys.modules, "langchain_anthropic", None)
    with pytest.raises(pr_verifier.InputCapacityError, match="unsupported native capacity"):
        pr_verifier._native_capacity_contract(object())


def test_semantic_signature_rejects_wrong_length_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    key = tmp_path / "key"
    key.write_bytes(b"short")
    monkeypatch.setenv("VERIFIER_SEMANTIC_KEY_PATH", str(key))
    with pytest.raises(ValueError, match="malformed"):
        pr_verifier._semantic_envelope_signature({"schema": "x"})
    key.write_bytes(b"k" * 32)
    assert len(pr_verifier._semantic_envelope_signature({"schema": "x"})) == 64


def test_capacity_backup_clients_require_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("UNIT_BACKUP_KEY", raising=False)
    monkeypatch.delenv("CURSOR_API_KEY", raising=False)
    http_client = pr_verifier.CapacityBackupClient(
        model="m", base_url="https://example.invalid/v1", key_env="UNIT_BACKUP_KEY"
    )
    with pytest.raises(RuntimeError, match="UNIT_BACKUP_KEY is not set"):
        http_client.invoke("prompt")
    with pytest.raises(RuntimeError, match="CURSOR_API_KEY is not set"):
        pr_verifier.CursorCliBackupClient(model="m").invoke("prompt")


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (lambda: __import__("subprocess").TimeoutExpired(["cursor-agent"], 1), "timed out"),
        (lambda: FileNotFoundError("cursor-agent"), "FileNotFoundError"),
    ],
)
def test_cursor_backup_reports_cli_launch_failures(
    monkeypatch: pytest.MonkeyPatch, error: Any, message: str
) -> None:
    import subprocess

    monkeypatch.setenv("CURSOR_API_KEY", "key")

    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise error()

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(RuntimeError, match=f"capacity backup unavailable: .*{message}"):
        pr_verifier.CursorCliBackupClient(model="m").invoke("prompt")


def test_cursor_backup_rejects_nonzero_exit_and_extracts_verdict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    monkeypatch.setenv("CURSOR_API_KEY", "key")
    answer = 'Reviewing {oops {"verdict": "PASS", "summary": "ok"}'
    outcomes = [
        types.SimpleNamespace(returncode=2, stdout=json.dumps({"result": answer})),
        types.SimpleNamespace(returncode=0, stdout=json.dumps({"result": answer})),
    ]
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_k: outcomes.pop(0))
    client = pr_verifier.CursorCliBackupClient(model="m")
    with pytest.raises(RuntimeError, match=r"Cursor CLI error \(rc 2\)"):
        client.invoke("prompt")
    assert client.invoke("prompt").content == '{"verdict": "PASS", "summary": "ok"}'


def test_try_backups_requires_at_least_one_backup() -> None:
    with pytest.raises(ValueError, match="no backups to try"):
        pr_verifier._try_backups(object(), [])  # type: ignore[arg-type]


def test_concern_tallies_ignore_blank_concerns() -> None:
    results = [
        pr_verifier.EvaluationResult(verdict="CONCERNS", concerns=["   ", "shared"]),
        pr_verifier.EvaluationResult(verdict="CONCERNS", concerns=["  ", "shared", "solo"]),
    ]
    assert pr_verifier._shared_concerns(results) == ["shared"]
    assert pr_verifier._unique_concerns(results) == {0: [], 1: ["solo"]}


def test_capture_failure_without_compare_writes_output_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    context = tmp_path / "context.md"
    context.write_bytes(b"\xff\xfe")
    out = tmp_path / "report.md"
    monkeypatch.setattr(
        pr_verifier.sys,
        "argv",
        ["pr_verifier.py", "--context-file", str(context), "--output-file", str(out)],
    )
    pr_verifier.main()
    written = out.read_text(encoding="utf-8")
    assert written.startswith("Verdict: FAIL")
    assert written.strip() == capsys.readouterr().out.strip()


class _ResultsWithThird(list):
    third_reviewer: dict[str, Any] | None = None


@pytest.mark.parametrize("as_json", [False, True])
def test_compare_reports_uncounted_third_reviewer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    as_json: bool,
) -> None:
    context = tmp_path / "context.md"
    context.write_text("plain context", encoding="utf-8")
    results = _ResultsWithThird(
        [pr_verifier.EvaluationResult(verdict="PASS", provider_used="openai", used_llm=True)]
    )
    results.third_reviewer = {"usable": False, "error": "backup offline"}
    monkeypatch.setattr(pr_verifier, "record_capture_obligations", lambda *a, **k: None)
    monkeypatch.setattr(pr_verifier, "evaluate_pr_multiple", lambda *a, **k: results)
    argv = ["pr_verifier.py", "--context-file", str(context), "--compare"]
    monkeypatch.setattr(pr_verifier.sys, "argv", argv + (["--json"] if as_json else []))
    pr_verifier.main()
    out = capsys.readouterr().out
    if as_json:
        payload = json.loads(out)
        assert payload["third_reviewer"] == {"usable": False, "error": "backup offline"}
        report = payload["report"]
    else:
        report = out
    assert "no usable answer (backup offline)" in report


def test_record_completion_cli_tolerates_missing_raw_output_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = MemoryRunnerStorage()
    monkeypatch.setattr(runner_core, "_storage_from_name", lambda _name: storage)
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
            str(tmp_path / "absent.jsonl"),
        ]
    )
    assert runner_core._cmd_record_completion(args) == 0
    assert storage.records[(42, "codex")]["result"]["summary"] == "No output captured"


def test_assemble_prompt_ignores_missing_keepalive_appendix(tmp_path: Path) -> None:
    (tmp_path / "base.md").write_text("base", encoding="utf-8")
    context = {"workspace": tmp_path, "base_prompt_file": "base.md", "mode": "keepalive"}
    without = assemble_prompt(None, context, "codex").text
    missing = assemble_prompt(None, {**context, "task_appendix_file": "tasks.md"}, "codex")
    assert missing.text == without


def test_extract_record_falls_through_to_json_body_candidate() -> None:
    foreign_marker = runner_core._build_marker(3, "codex", {"provider": "other"})
    value = json.dumps({"provider": "codex", "note": foreign_marker})
    record = runner_core._extract_record(value, 3, "codex")
    assert record is not None and record["note"] == foreign_marker


def test_reserve_dispatch_carries_unproductive_tally_without_marking_unproductive() -> None:
    storage = MemoryRunnerStorage()
    prior = {"head_sha": HEAD, "unproductive_completions": 1, "productive": True}
    decision = runner_core._reserve_dispatch(storage, 5, HEAD, "codex", "key", prior, reason="unit")
    assert decision.should_dispatch
    record = storage.records[(5, "codex")]
    assert record["unproductive_completions"] == 1
    assert "productive" not in record


def test_diff_helpers_skip_short_headers_and_unfenced_bodies() -> None:
    diff = "diff --git x\n+++ b/\n+++ b/.github/workflows/ci.yml"
    assert pr_verifier._classify_change_type(diff) == "infrastructure"
    assert pr_verifier._strip_diff_fence("## PR Diff (full)\ndiff --git a/x b/x\n") == (
        "diff --git a/x b/x"
    )
