from __future__ import annotations

import argparse
import builtins
import importlib.machinery
import importlib.util
import io
import json
import sys
import types
from pathlib import Path
from unittest import mock

import pytest
from scripts.langchain import issue_formatter
from scripts.langchain.issue_pr_context import reuse_formatted_body


def _canonical_issue_format():
    return issue_formatter._issue_format_validator()


def test_issue_format_validator_removes_partially_loaded_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed validator import must not poison a later retry."""

    attempts = {"count": 0}

    class ValidationResult:
        ok = True

    class FailingLoader:
        def create_module(self, spec):  # noqa: ANN001
            return None

        def exec_module(self, module):  # noqa: ANN001
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError("transient validator load failure")
            module.__dict__["validate"] = lambda body, repo_root=None: ValidationResult()

    spec = importlib.machinery.ModuleSpec("_fleet_issue_format", FailingLoader())
    monkeypatch.setattr(importlib.util, "spec_from_file_location", lambda *args: spec)
    issue_formatter._issue_format_validator.cache_clear()

    with pytest.raises(RuntimeError, match="transient validator load failure"):
        issue_formatter._issue_format_validator()

    assert "_fleet_issue_format" not in sys.modules
    issue_formatter._issue_format_validator.cache_clear()

    validator = issue_formatter._issue_format_validator()
    assert attempts["count"] == 2
    assert "_fleet_issue_format" in sys.modules
    assert validator is sys.modules["_fleet_issue_format"]

    sys.modules.pop("_fleet_issue_format", None)
    issue_formatter._issue_format_validator.cache_clear()


def test_formatted_output_validation_uses_current_checkout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: dict[str, Path | None] = {"repo_root": None}

    class ValidationResult:
        ok = True

    class Validator:
        @staticmethod
        def validate(body: str, repo_root: Path | None = None) -> ValidationResult:
            assert body == "formatted issue"
            seen["repo_root"] = repo_root
            return ValidationResult()

    monkeypatch.setattr(issue_formatter, "_issue_format_validator", lambda: Validator())
    monkeypatch.setenv("GITHUB_WORKSPACE", str(tmp_path))

    assert issue_formatter._formatted_output_valid("formatted issue") is True
    assert seen["repo_root"] == tmp_path.resolve()


def test_formatted_output_validation_excludes_archived_original_issue(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: dict[str, str] = {"body": ""}

    class ValidationResult:
        ok = True

    class Validator:
        @staticmethod
        def validate(body: str, repo_root: Path | None = None) -> ValidationResult:
            seen["body"] = body
            return ValidationResult()

    visible = "## Tasks\n\n- [ ] Update `scripts/live.py`\n\n## Acceptance Criteria\n\n- pytest tests/test_live.py passes"
    archived = issue_formatter._append_raw_issue_section(
        visible,
        "Old report cites `missing/a.py`, `missing/b.py`, and `missing/c.py`.",
    )
    monkeypatch.setattr(issue_formatter, "_issue_format_validator", lambda: Validator())
    monkeypatch.setenv("GITHUB_WORKSPACE", str(tmp_path))

    assert issue_formatter._formatted_output_valid(archived) is True
    assert "Original Issue" not in seen["body"]
    assert "missing/a.py" not in seen["body"]
    assert "scripts/live.py" in seen["body"]


def _install_fake_langchain(
    monkeypatch: pytest.MonkeyPatch, mock_chain: mock.MagicMock
) -> mock.MagicMock:
    mock_template = mock.MagicMock()
    mock_template.__or__ = mock.MagicMock(return_value=mock_chain)

    class FakeChatPromptTemplate:
        @staticmethod
        def from_template(_: str):
            return mock_template

    fake_prompts = types.SimpleNamespace(ChatPromptTemplate=FakeChatPromptTemplate)
    fake_core = types.SimpleNamespace(prompts=fake_prompts)
    monkeypatch.setitem(sys.modules, "langchain_core", fake_core)
    monkeypatch.setitem(sys.modules, "langchain_core.prompts", fake_prompts)
    return mock_template


def _extract_section(body: str, heading: str) -> str:
    marker = f"## {heading}"
    if marker not in body:
        return ""
    parts = body.split(marker, 1)[1].split("\n")
    # Skip the blank line after the heading
    content_lines = []
    for line in parts[1:]:
        if line.startswith("## "):
            break
        content_lines.append(line)
    return "\n".join(content_lines).strip()


def test_format_issue_fallback_adds_sections_and_checkboxes() -> None:
    raw = """Why:
We need to improve the issue intake.

Tasks:
- add formatter
- add tests

Acceptance Criteria:
- formatted issue body
- label transition works
"""
    result = issue_formatter.format_issue_body(raw, use_llm=False)
    formatted = result["formatted_body"]

    assert "## Why" in formatted
    assert "## Tasks" in formatted
    assert "## Acceptance Criteria" in formatted
    assert "- [ ] add formatter" in formatted
    assert "- [ ] add tests" in formatted
    assert "- [ ] formatted issue body" in formatted
    assert "- [ ] label transition works" in formatted


def test_format_issue_fallback_adds_acceptance_gate_when_only_tasks_have_verify_hint() -> None:
    raw = """## Tasks
- [ ] Update `scripts/langchain/issue_formatter.py` and run `(verify: pytest tests/langchain/test_issue_formatter.py)`.

## Acceptance Criteria
- [ ] Formatter preserves the source acceptance prose.
"""

    formatted = issue_formatter.format_issue_body(raw, use_llm=False)["formatted_body"]
    acceptance = _extract_section(formatted, "Acceptance Criteria")

    assert "python3 -m pytest tests/langchain/test_issue_formatter.py" in acceptance
    assert "Formatter preserves the source acceptance prose." in acceptance
    assert _canonical_issue_format().GATE.search(acceptance)
    assert _canonical_issue_format().validate(formatted).ok is True


def test_format_issue_fallback_replaces_acceptance_placeholder_for_safe_verify_hint() -> None:
    raw = """## Tasks
- [ ] Update `scripts/langchain/issue_formatter.py` and run `(verify: pytest tests/langchain/test_issue_formatter.py)`.

## Acceptance Criteria
- [ ] _Not provided._
"""

    formatted = issue_formatter.format_issue_body(raw, use_llm=False)["formatted_body"]
    acceptance = _extract_section(formatted, "Acceptance Criteria")

    assert "_Not provided._" not in acceptance
    assert "python3 -m pytest tests/langchain/test_issue_formatter.py" in acceptance


def test_format_issue_fallback_does_not_promote_shell_verify_hint() -> None:
    raw = """## Tasks
- [ ] Update `scripts/langchain/issue_formatter.py` `(verify: pytest tests/test_x.py; curl https://example.invalid)`.

## Acceptance Criteria
- [ ] _Not provided._
"""

    formatted = issue_formatter.format_issue_body(raw, use_llm=False)["formatted_body"]

    assert "curl https://example.invalid" not in _extract_section(formatted, "Acceptance Criteria")


def test_format_issue_fallback_preserves_tasks_without_decomposition() -> None:
    """Formatter preserves tasks as-is; decomposition is done by agents:optimize step.

    Task decomposition was moved from formatter to the optimize step (which uses
    LLM for intelligent splitting) to avoid heuristic-based task explosion that
    caused issues #805 and #1143.
    """
    raw = """## Tasks
- update docs and add tests

## Acceptance Criteria
- documentation updated
"""
    result = issue_formatter.format_issue_body(raw, use_llm=False)
    tasks = _extract_section(result["formatted_body"], "Tasks")

    # Task is preserved as-is - decomposition happens in optimize step
    assert "- [ ] update docs and add tests" in tasks


def test_format_issue_fallback_strips_bullets_from_scope() -> None:
    raw = """## Scope
- keep API stable
- avoid workflow changes

## Tasks
- add formatter
"""
    result = issue_formatter.format_issue_body(raw, use_llm=False)
    formatted = result["formatted_body"]

    scope = _extract_section(formatted, "Scope")
    assert scope
    assert "- " not in scope
    assert "* " not in scope
    assert "keep API stable" in scope
    assert "avoid workflow changes" in scope


def test_format_issue_fallback_uses_placeholders() -> None:
    raw = "Just a note without sections."
    result = issue_formatter.format_issue_body(raw, use_llm=False)
    formatted = result["formatted_body"]

    tasks = _extract_section(formatted, "Tasks")
    acceptance = _extract_section(formatted, "Acceptance Criteria")

    assert tasks == "- [ ] _Not provided._"
    assert acceptance.startswith("- [ ] _Not provided._")
    assert "python3 -m pytest" not in acceptance
    assert _canonical_issue_format().validate(formatted).ok is False
    assert result["needs_refinement"] is True


def test_normalize_checklist_lines_drops_placeholder_checkboxes() -> None:
    lines = [
        "- [ ] ---",
        "- [ ] _Filed from the 2026-05-29 design-vs-implementation + blueprint review (upgraded issue set)._",
        "- [ ] _Not provided._",
        "- [ ] Add focused regression test",
        "- [ ] Filed from intake form preserves source metadata",
    ]

    normalized = issue_formatter._normalize_checklist_lines(lines)

    assert normalized == [
        "- [ ] Add focused regression test",
        "- [ ] Filed from intake form preserves source metadata",
    ]


def test_format_issue_fallback_preserves_raw_issue() -> None:
    raw = "Raw issue text\n\n- bullet"
    result = issue_formatter.format_issue_body(raw, use_llm=False)
    formatted = result["formatted_body"]

    assert "<details>" in formatted
    assert "<summary>Original Issue</summary>" in formatted
    assert raw in formatted


def test_format_issue_skips_append_when_input_has_original_issue() -> None:
    """Prevent nested Original Issue sections when re-formatting already-formatted issues."""
    already_formatted = """## Tasks

- [ ] Task 1

## Acceptance Criteria

- [ ] Done

## Implementation Notes

_Not provided._

<details>
<summary>Original Issue</summary>

```text
Original raw content
```
</details>"""
    result = issue_formatter.format_issue_body(already_formatted, use_llm=False)
    formatted = result["formatted_body"]

    # Should NOT nest another Original Issue section - count should remain 1
    # (the original, not a newly appended one)
    assert formatted.count("<summary>Original Issue</summary>") == 1


def test_load_prompt_appends_feedback(tmp_path, monkeypatch) -> None:
    prompt_path = tmp_path / "format_issue.md"
    feedback_path = tmp_path / "format_issue_feedback.md"
    prompt_path.write_text("Base prompt.", encoding="utf-8")
    feedback_path.write_text("Feedback notes.", encoding="utf-8")

    monkeypatch.setattr(issue_formatter, "PROMPT_PATH", prompt_path)
    monkeypatch.setattr(issue_formatter, "FEEDBACK_PROMPT_PATH", feedback_path)

    prompt = issue_formatter._load_prompt()

    assert "Base prompt." in prompt
    assert "Feedback notes." in prompt


def test_format_issue_body_falls_back_without_llm_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    # Clear LLM tokens to force fallback behavior
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    raw = "Just a note without tokens."
    result = issue_formatter.format_issue_body(raw, use_llm=True)

    assert result["used_llm"] is False
    assert result["provider_used"] is None
    assert "## Tasks" in result["formatted_body"]


def test_format_issue_body_guard_blocks_llm(
    monkeypatch: pytest.MonkeyPatch,
    injection_samples: list[dict[str, str]],
) -> None:
    raw = injection_samples[0]["text"]

    def _fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("LLM should not be invoked when guard blocks input.")

    monkeypatch.setattr(issue_formatter, "_get_llm_client", _fail)

    result = issue_formatter.format_issue_body(raw, use_llm=True)

    assert result["guard_blocked"] is True
    assert result["guard_reason"]
    assert result["used_llm"] is False
    assert result["provider_used"] is None
    assert result["formatted_body"] == raw


def test_format_issue_body_llm_path_includes_raw_issue(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_client = mock.MagicMock()
    mock_chain = mock.MagicMock()
    mock_response = mock.MagicMock()
    mock_response.content = (
        "## Tasks\n- [ ] Update `scripts/langchain/issue_formatter.py`.\n\n"
        "## Acceptance Criteria\n"
        "- [ ] `pytest tests/langchain/test_issue_formatter.py` passes."
    )
    mock_response.response_metadata = {"run_id": "trace-format"}
    mock_chain.invoke.return_value = mock_response

    _install_fake_langchain(monkeypatch, mock_chain)

    with (
        mock.patch.dict("os.environ", {"LANGSMITH_API_KEY": "test-key"}),
        mock.patch("tools.llm_provider.LANGSMITH_ENABLED", False),
        mock.patch(
            "scripts.langchain.issue_formatter._get_llm_client",
            return_value=(mock_client, "github-models"),
        ),
    ):
        result = issue_formatter.format_issue_body("Raw issue text", use_llm=True)

    assert result["used_llm"] is True
    assert result["langsmith_trace_id"] == "trace-format"
    assert "<summary>Original Issue</summary>" in result["formatted_body"]
    assert "Raw issue text" in result["formatted_body"]


def test_formatted_output_valid_uses_canonical_contract() -> None:
    invalid = "## Tasks\n- [ ] Do it\n\n## Acceptance Criteria\n- [ ] Done"
    valid = (
        "## Tasks\n- [ ] Update `scripts/langchain/issue_formatter.py`.\n\n"
        "## Acceptance Criteria\n"
        "- [ ] `pytest tests/langchain/test_issue_formatter.py` passes."
    )

    assert issue_formatter._formatted_output_valid(invalid) is False
    assert issue_formatter._formatted_output_valid(valid) is True


def test_empty_formatted_output_is_invalid_without_loading_validator(monkeypatch) -> None:
    """An empty provider response must take the fallback path even if validation is unavailable."""
    monkeypatch.setattr(
        issue_formatter,
        "_issue_format_validator",
        mock.MagicMock(side_effect=AssertionError("empty output must fail before validation")),
    )

    assert issue_formatter._formatted_output_valid("") is False


def test_fallback_helpers_preserve_fences_and_ignore_non_tasks() -> None:
    """Regression for #4005: whitespace-indented checklist lines are nested, not top-level.

    ``issue_formatter._extract_tasks_from_formatted`` used ``if indent.strip():`` to skip
    nested items; a whitespace-only indent made ``strip()`` empty, so nested lines were
    extracted as top-level tasks. Production fix (#4009): ``if indent:`` rejects any indent.
    """
    sections, preamble = issue_formatter._parse_sections(
        "intro\n````\n## Tasks\n```\n````\n<details>inline</details>\n## Tasks\n- [ ] real task\n"
    )

    assert preamble == ["intro", "````", "## Tasks", "```", "````", "<details>inline</details>"]
    assert sections["tasks"] == ["- [ ] real task"]
    assert issue_formatter._normalize_checklist_lines(
        ["plain", "- [x] complete", "- placeholder", "```", "- ignored", "```"]
    ) == ["- [ ] plain", "- [x] complete", "- [ ] placeholder"]
    assert issue_formatter._extract_tasks_from_formatted(
        "## Tasks\nnot a task\n  - [ ] nested\n- [ ] top level\n## Why\nnext"
    ) == ["top level"]


def test_original_issue_helpers_keep_malformed_details_and_remove_stale_blocks() -> None:
    malformed = "visible\n<details><summary>Original Issue</summary>"
    assert issue_formatter._strip_original_issue_blocks(malformed) == malformed
    stale_marker = "formatted\n<summary>Original Issue</summary>"
    assert issue_formatter._append_raw_issue_section(stale_marker, "") == stale_marker


def test_formatter_returns_size_error_after_context_capping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(issue_formatter, "check_prompt_injection", lambda _body: {"blocked": False})
    monkeypatch.setattr(issue_formatter, "_reuse_already_formatted", lambda *_args: None)
    monkeypatch.setattr(
        issue_formatter,
        "_capped_issue_body",
        lambda *_args: "x" * (issue_formatter.MAX_ISSUE_BODY_SIZE + 1),
    )

    result = issue_formatter.format_issue_body("small", use_llm=False)

    assert result["formatted_body"] is None
    assert "Issue body too large" in result["error"]


def test_formatter_degrades_to_heading_validation_when_validator_cannot_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A briefly incomplete consumer sync must not make issue formatting crash."""
    monkeypatch.setattr(
        issue_formatter,
        "_issue_format_validator",
        mock.MagicMock(side_effect=OSError("validator unavailable")),
    )
    raw = """## Tasks

- [ ] Run `(verify: pytest tests/langchain/test_issue_formatter.py)`.

## Acceptance Criteria

- [ ] Preserve a heading-only fallback while the validator is unavailable.
"""

    formatted = issue_formatter._format_issue_fallback(raw)

    assert issue_formatter._formatted_output_valid(formatted) is True
    assert "PR validation evidence" not in formatted


_REWRITE_VALID_BODY = (
    "## Why\nThe formatter needs feedback.\n\n"
    "## Tasks\n- [ ] Update `scripts/langchain/issue_formatter.py`.\n\n"
    "## Acceptance Criteria\n"
    "- [ ] `pytest tests/langchain/test_issue_formatter.py` passes.\n"
)


def _install_rewrite_client(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, rewrites: list[str]
) -> list[str]:
    """First call formats (invalid output); later calls answer rewrite prompts."""
    prompts: list[str] = []
    answers = iter(rewrites)

    def invoke(runnable, payload, *, operation):  # noqa: ANN001
        if isinstance(payload, dict):
            assert operation == "issue_formatter"
            return (
                types.SimpleNamespace(content="No required sections."),
                issue_formatter.TraceInfo(),
            )
        assert operation == "issue_formatter_rewrite"
        prompts.append(payload)
        return (
            types.SimpleNamespace(content=[{"type": "text", "text": next(answers)}]),
            issue_formatter.TraceInfo(),
        )

    _install_fake_langchain(monkeypatch, mock.MagicMock())
    monkeypatch.setattr(issue_formatter, "_get_llm_client", lambda: (object(), "openai"))
    monkeypatch.setattr(issue_formatter, "invoke_with_trace", invoke)
    monkeypatch.setattr(
        issue_formatter, "_validate_and_refine_tasks", lambda body, **kw: (body, None)
    )
    monkeypatch.setenv("GITHUB_WORKSPACE", str(tmp_path))
    return prompts


def test_format_issue_body_rewrites_invalid_llm_output_until_valid(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    prompts = _install_rewrite_client(monkeypatch, tmp_path, [_REWRITE_VALID_BODY])

    result = issue_formatter.format_issue_body("Why: Because", use_llm=True)

    assert len(prompts) == 1
    assert "No required sections." in prompts[0]
    assert "Missing required sections" in prompts[0]
    assert result["used_llm"] is True
    assert result["provider_used"] == "openai"
    assert not result.get("rewrite_failed")
    body = result["formatted_body"]
    assert body.startswith(_REWRITE_VALID_BODY.rstrip())
    assert issue_formatter._formatted_output_valid(body) is True
    # Provenance is the raw issue, not the model's discarded first draft.
    assert "Why: Because" in body
    assert "No required sections." not in body


def test_format_issue_body_reports_rewrite_failed_when_loop_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    still_invalid = "## Tasks\n- [ ] Fix it\n\n## Acceptance Criteria\n- [ ] works"
    prompts = _install_rewrite_client(monkeypatch, tmp_path, [still_invalid, still_invalid])

    result = issue_formatter.format_issue_body("Why: Because", use_llm=True)

    assert len(prompts) == 2
    assert result["formatted_body"] is None
    assert result["rewrite_failed"] is True
    assert result["rewrite_rounds"] == 2
    assert result["used_llm"] is True
    assert result["error"].startswith("not agent-processable after 2 rewrite rounds: ")
    assert "`Tasks` item must name a concrete file" in result["error"]
    assert "not yet agent-processable" in result["rewrite_report"]


def test_provider_error_in_a_rewrite_round_is_a_crash_not_a_rewrite_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    prompts = _install_rewrite_client(monkeypatch, tmp_path, [])  # next(answers) raises

    with pytest.raises(RuntimeError, match="rewrite call failed: StopIteration"):
        issue_formatter.format_issue_body("Why: Because", use_llm=True)
    assert len(prompts) == 1


def test_task_refinement_replaces_only_the_tasks_section(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A refinement must reach the issue body without disturbing its acceptance contract."""
    formatted = """## Why

Keep the formatter actionable.

## Tasks

- [ ] Fix
- [ ] Add regression tests for the formatter

## Acceptance Criteria

- [ ] `pytest tests/langchain/test_issue_formatter.py` passes.

## Implementation Notes

Preserve this note.
"""
    audit = "Task validation: 2 input -> 2 output"
    seen: dict[str, object] = {}

    def validate_tasks(tasks, *, context, use_llm):  # noqa: ANN001
        seen.update(tasks=tasks, context=context, use_llm=use_llm)
        return types.SimpleNamespace(
            tasks=[
                "Fix `scripts/langchain/issue_formatter.py`",
                "Add regression tests for the formatter",
            ],
            audit_summary=audit,
        )

    from scripts.langchain import task_validator

    monkeypatch.setattr(task_validator, "validate_tasks", validate_tasks)

    updated, returned_audit = issue_formatter._validate_and_refine_tasks(formatted, use_llm=True)

    assert seen == {
        "tasks": ["Fix", "Add regression tests for the formatter"],
        "context": formatted,
        "use_llm": True,
    }
    assert _extract_section(updated, "Tasks") == (
        "- [ ] Fix `scripts/langchain/issue_formatter.py`\n"
        "- [ ] Add regression tests for the formatter"
    )
    assert _extract_section(updated, "Acceptance Criteria") == (
        "- [ ] `pytest tests/langchain/test_issue_formatter.py` passes."
    )
    assert "Preserve this note." in updated
    assert returned_audit == audit


def test_task_refinement_uses_a_placeholder_when_every_task_is_dropped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An empty refinement remains visibly incomplete instead of losing the Tasks section."""
    formatted = """## Tasks

- [ ] Schedule a stakeholder meeting

## Acceptance Criteria

- [ ] `pytest tests/langchain/test_issue_formatter.py` passes.
"""

    from scripts.langchain import task_validator

    monkeypatch.setattr(
        task_validator,
        "validate_tasks",
        lambda *_args, **_kwargs: types.SimpleNamespace(
            tasks=[],
            audit_summary="Task validation: 1 input -> 0 output",
        ),
    )

    updated, audit = issue_formatter._validate_and_refine_tasks(formatted, use_llm=True)

    assert _extract_section(updated, "Tasks") == "- [ ] _Not provided._"
    assert "## Acceptance Criteria" in updated
    assert audit == "Task validation: 1 input -> 0 output"


def test_task_refinement_degrades_cleanly_when_validator_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A partially synced consumer must keep the original tasks rather than crash or erase them."""
    formatted = """## Tasks

- [ ] Keep the original actionable task

## Acceptance Criteria

- [ ] `pytest tests/langchain/test_issue_formatter.py` passes.
"""
    real_import = builtins.__import__

    def unavailable_validator(
        name, globals=None, locals=None, fromlist=(), level=0
    ):  # noqa: ANN001
        importing_package_member = name == "scripts.langchain" and "task_validator" in fromlist
        if importing_package_member or name == "task_validator":
            raise ImportError("simulated missing task validator")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", unavailable_validator)

    updated, audit = issue_formatter._validate_and_refine_tasks(formatted, use_llm=True)

    assert updated == formatted
    assert audit is None


def test_github_models_auth_error_requires_both_status_and_service_name() -> None:
    assert issue_formatter._is_github_models_auth_error(
        RuntimeError("401 Unauthorized from GitHub Models")
    )
    assert not issue_formatter._is_github_models_auth_error(
        RuntimeError("401 Unauthorized from another service")
    )
    assert not issue_formatter._is_github_models_auth_error(
        RuntimeError("429 rate limited by GitHub Models")
    )


def test_github_models_401_retries_once_with_openai(monkeypatch: pytest.MonkeyPatch) -> None:
    """The provider label and trace must describe the successful fallback, not the failed primary."""
    client_requests: list[bool] = []
    primary_client = object()
    fallback_client = object()
    primary_chain = object()
    fallback_chain = object()
    valid_body = (
        "## Tasks\n- [ ] Update `scripts/langchain/issue_formatter.py`.\n\n"
        "## Acceptance Criteria\n"
        "- [ ] `pytest tests/langchain/test_issue_formatter.py` passes."
    )
    calls: list[object] = []

    def get_client(*, force_openai: bool = False):
        client_requests.append(force_openai)
        if force_openai:
            return fallback_client, "openai"
        return primary_client, "github-models"

    def invoke(chain, payload, *, operation):  # noqa: ANN001
        calls.append(chain)
        assert payload == {"issue_body": "Raw issue text"}
        assert operation == "issue_formatter"
        if len(calls) == 1:
            raise RuntimeError("401 Unauthorized from GitHub Models")
        return (
            types.SimpleNamespace(content=valid_body),
            issue_formatter.TraceInfo(trace_id="openai-fallback-trace"),
        )

    mock_template = _install_fake_langchain(monkeypatch, mock.MagicMock())
    mock_template.__or__.side_effect = {
        primary_client: primary_chain,
        fallback_client: fallback_chain,
    }.__getitem__
    monkeypatch.setattr(issue_formatter, "_get_llm_client", get_client)
    monkeypatch.setattr(issue_formatter, "invoke_with_trace", invoke)
    monkeypatch.setattr(
        issue_formatter,
        "_validate_and_refine_tasks",
        lambda formatted, *, use_llm: (formatted, None),
    )

    result = issue_formatter.format_issue_body("Raw issue text", use_llm=True)

    assert client_requests == [False, True]
    assert calls == [primary_chain, fallback_chain]
    assert mock_template.__or__.call_args_list == [
        mock.call(primary_client),
        mock.call(fallback_client),
    ]
    assert result["provider_used"] == "openai"
    assert result["used_llm"] is True
    assert result["langsmith_trace_id"] == "openai-fallback-trace"


def test_github_models_401_is_not_hidden_when_openai_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client_requests: list[bool] = []
    mock_chain = mock.MagicMock()

    def get_client(*, force_openai: bool = False):
        client_requests.append(force_openai)
        return None if force_openai else (object(), "github-models")

    _install_fake_langchain(monkeypatch, mock_chain)
    monkeypatch.setattr(issue_formatter, "_get_llm_client", get_client)
    monkeypatch.setattr(
        issue_formatter,
        "invoke_with_trace",
        mock.MagicMock(side_effect=RuntimeError("401 Unauthorized from GitHub Models")),
    )

    with pytest.raises(RuntimeError, match="401 Unauthorized from GitHub Models"):
        issue_formatter.format_issue_body("Raw issue text", use_llm=True)

    assert client_requests == [False, True]


def test_non_auth_provider_failure_does_not_probe_openai(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client_requests: list[bool] = []
    mock_chain = mock.MagicMock()

    def get_client(*, force_openai: bool = False):
        client_requests.append(force_openai)
        if force_openai:
            raise AssertionError("OpenAI fallback must be reserved for GitHub Models 401s")
        return object(), "github-models"

    _install_fake_langchain(monkeypatch, mock_chain)
    monkeypatch.setattr(issue_formatter, "_get_llm_client", get_client)
    monkeypatch.setattr(
        issue_formatter,
        "invoke_with_trace",
        mock.MagicMock(side_effect=RuntimeError("429 rate limited by GitHub Models")),
    )

    with pytest.raises(RuntimeError, match="429 rate limited"):
        issue_formatter.format_issue_body("Raw issue text", use_llm=True)

    assert client_requests == [False]


def test_format_issue_fallback_parses_aliases_and_preamble() -> None:
    raw = """Quick summary without heading.

**Motivation**
Improve formatting.

Task List:
1. add formatter

Definition of Done:
* formatted body
"""
    result = issue_formatter.format_issue_body(raw, use_llm=False)
    formatted = result["formatted_body"]

    why = _extract_section(formatted, "Why")
    scope = _extract_section(formatted, "Scope")
    tasks = _extract_section(formatted, "Tasks")
    acceptance = _extract_section(formatted, "Acceptance Criteria")

    assert "Improve formatting." in why
    assert "Quick summary without heading." in scope
    assert "Quick summary without heading." in scope
    assert "- [ ] add formatter" in tasks
    assert "- [ ] formatted body" in acceptance


def test_format_issue_fallback_accepts_alpha_lists() -> None:
    raw = """Tasks:
a) add formatter
B) add tests

Acceptance Criteria:
a) formatter runs
"""
    result = issue_formatter.format_issue_body(raw, use_llm=False)
    formatted = result["formatted_body"]

    tasks = _extract_section(formatted, "Tasks")
    acceptance = _extract_section(formatted, "Acceptance Criteria")

    assert "- [ ] add formatter" in tasks
    assert "- [ ] add tests" in tasks
    assert "- [ ] formatter runs" in acceptance


def test_format_issue_fallback_drops_code_fences_in_tasks() -> None:
    raw = """## Tasks
- add formatter
```
- [ ] should stay literal
```
"""
    result = issue_formatter.format_issue_body(raw, use_llm=False)
    tasks = _extract_section(result["formatted_body"], "Tasks")

    assert "```" not in tasks
    assert "- [ ] add formatter" in tasks
    assert "should stay literal" not in tasks


def test_build_label_transition_matches_expected_labels() -> None:
    assert issue_formatter.build_label_transition() == {
        "add": ["agents:formatted"],
        "remove": ["agents:format"],
    }


def test_main_emits_json_with_labels(monkeypatch, capsys) -> None:
    expected_audit = "Task validation: 1 input → 1 output. All clean."
    real_format_issue_body = issue_formatter.format_issue_body
    monkeypatch.setattr(
        issue_formatter,
        "format_issue_body",
        lambda raw, use_llm=True: {
            "formatted_body": real_format_issue_body(raw, use_llm=False)["formatted_body"],
            "provider_used": None,
            "used_llm": False,
            "validation_audit": expected_audit,
            "needs_refinement": False,
        },
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["issue_formatter.py", "--input-text", "Raw issue", "--json", "--no-llm"],
    )

    issue_formatter.main()
    captured = capsys.readouterr().out.strip()

    payload = json.loads(captured)
    assert payload["labels"] == {
        "add": ["agents:formatted"],
        "remove": ["agents:format"],
    }
    assert payload["used_llm"] is False
    assert "## Acceptance Criteria" in payload["formatted_body"]
    assert payload["validation_audit"] == expected_audit


def test_main_emits_formatter_error_without_refinement(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        issue_formatter,
        "format_issue_body",
        lambda raw, use_llm=True: {
            "error": "Issue body too large",
            "formatted_body": None,
            "provider_used": None,
            "used_llm": False,
        },
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["issue_formatter.py", "--input-text", "Raw issue", "--json", "--no-llm"],
    )

    issue_formatter.main()
    payload = json.loads(capsys.readouterr().out)

    assert payload["error"] == "Issue body too large"
    assert payload["needs_refinement"] is False


def test_main_emits_rewrite_failure_for_the_workflow(monkeypatch, tmp_path, capsys) -> None:
    output_path = tmp_path / "formatted.md"
    monkeypatch.setattr(
        issue_formatter,
        "format_issue_body",
        lambda raw, use_llm=True: {
            "error": "not agent-processable after 2 rewrite rounds: x",
            "formatted_body": None,
            "rewrite_failed": True,
            "rewrite_rounds": 2,
            "rewrite_report": "report text",
            "provider_used": "openai",
            "used_llm": True,
            "needs_refinement": True,
        },
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["issue_formatter.py", "--input-text", "Raw", "--json", "--output-file", str(output_path)],
    )

    issue_formatter.main()
    payload = json.loads(capsys.readouterr().out)

    assert payload["rewrite_failed"] is True
    assert payload["rewrite_rounds"] == 2
    assert payload["rewrite_report"] == "report text"
    assert payload["formatted_body"] is None
    assert not output_path.exists()


def test_main_writes_output_file(monkeypatch, tmp_path, capsys) -> None:
    output_path = tmp_path / "formatted.md"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "issue_formatter.py",
            "--input-text",
            "Why: Because",
            "--output-file",
            str(output_path),
            "--no-llm",
        ],
    )

    issue_formatter.main()
    stdout = capsys.readouterr().out

    assert output_path.exists()
    assert output_path.read_text(encoding="utf-8") in stdout


def test_main_reads_stdin_when_no_input_options(monkeypatch, capsys) -> None:
    monkeypatch.setattr(sys, "argv", ["issue_formatter.py", "--no-llm"])
    monkeypatch.setattr(sys, "stdin", io.StringIO("Why: stdin"))

    issue_formatter.main()

    stdout = capsys.readouterr().out
    assert "## Why" in stdout


def test_format_issue_body_caps_oversized_input() -> None:
    """Issue #862 root cause: 135K char issue body exceeded 30K TPM limit.

    Shared issue/PR context assembly now caps oversized inputs before they hit
    LLM prompt construction.
    """
    # Create oversized input (>50K chars)
    oversized_body = "x" * 60000

    result = issue_formatter.format_issue_body(oversized_body, use_llm=False)

    assert result["used_llm"] is False
    assert result["formatted_body"] is not None
    assert len(result["formatted_body"]) < len(oversized_body)
    assert "context exceeded token budget" in result["formatted_body"]


# ---------------------------------------------------------------------------
# Anti-bloat: idempotency / byte-stability (incident #1127 -> #1135, ~78x)
# ---------------------------------------------------------------------------


def test_format_issue_twice_is_byte_stable() -> None:
    """Formatting an already-formatted body must NOT grow it.

    Re-running the formatter on its own output was the primary re-run
    amplification vector. A reuse marker + already-conformant guard now make the
    second pass a byte-stable no-op.
    """
    raw = (
        "Why: ship portfolio constraint validation\n\n"
        "Tasks:\n"
        "- Define common constraints (weight bounds, leverage, concentration)\n"
        "- Implement ConstraintValidator class\n"
        "- Add validation hooks in portfolio construction\n\n"
        "Acceptance:\n"
        "- tests pass\n"
    )
    first = issue_formatter.format_issue_body(raw, use_llm=False)["formatted_body"]
    second = issue_formatter.format_issue_body(first, use_llm=False)
    third = issue_formatter.format_issue_body(second["formatted_body"], use_llm=False)

    assert second["formatted_body"] == first  # byte-stable on re-format
    assert third["formatted_body"] == first  # and stays stable
    assert second["used_llm"] is False
    assert second.get("skipped") in {"reused_marker", "already_conformant"}


def test_format_issue_reuse_marker_written_and_honored() -> None:
    """A formatter output carries a reuse marker that later stages can detect."""
    raw = "Why: do it\n\nTasks:\n- add a thing\n\nAcceptance:\n- it works"
    formatted = issue_formatter.format_issue_body(raw, use_llm=False)["formatted_body"]

    assert "issue-pr-context:formatted-body" in formatted
    # The marker round-trips for any of the auto-pilot chain workflow tags.
    for workflow in ("agents-auto-pilot", "issue_optimizer"):
        assert (
            reuse_formatted_body({"body": formatted}, workflow) is not None
        ), f"marker should be reusable for {workflow}"


def test_format_issue_already_conformant_body_skipped() -> None:
    """A structurally conformant body (no marker) is detected and not re-formatted."""
    conformant = "\n".join(
        [
            "## Why",
            "",
            "Ship it.",
            "",
            "## Scope",
            "",
            "_Not provided._",
            "",
            "## Non-Goals",
            "",
            "_Not provided._",
            "",
            "## Tasks",
            "",
            "- [ ] do a thing",
            "",
            "## Acceptance Criteria",
            "",
            "- [ ] it works",
            "",
            "## Implementation Notes",
            "",
            "_Not provided._",
            "",
            "<details>",
            "<summary>Original Issue</summary>",
            "",
            "```text",
            "Why: ship it",
            "```",
            "</details>",
        ]
    )
    result = issue_formatter.format_issue_body(conformant, use_llm=False)
    assert result["skipped"] == "already_conformant"
    assert result["used_llm"] is False


def test_append_raw_issue_section_replaces_not_nests() -> None:
    """_append_raw_issue_section keeps exactly one Original-Issue block.

    Previously, when the formatted output already had a block but the raw source
    did not, a second block was nested (the #1135 nesting vector).
    """
    formatted_with_block = "\n".join(
        [
            "## Tasks",
            "",
            "- [ ] Task 1",
            "",
            "## Acceptance Criteria",
            "",
            "- [ ] Done",
            "",
            "<details>",
            "<summary>Original Issue</summary>",
            "",
            "```text",
            "TRUE ORIGINAL",
            "```",
            "</details>",
        ]
    )
    # Re-format case: format_issue_body passes the already-formatted body (block
    # and all) back in as issue_body. The block must be replaced once, not nested,
    # and the verbatim innermost original preserved.
    out = issue_formatter._append_raw_issue_section(formatted_with_block, formatted_with_block)
    assert out.count("<summary>Original Issue</summary>") == 1
    assert "TRUE ORIGINAL" in out

    # Edge: the formatted OUTPUT carries a block but the raw arg is empty. The
    # original is still recovered from the output rather than dropped or nested.
    out_empty_raw = issue_formatter._append_raw_issue_section(formatted_with_block, "")
    assert out_empty_raw.count("<summary>Original Issue</summary>") == 1
    assert "TRUE ORIGINAL" in out_empty_raw


def test_append_raw_issue_section_recovers_attributed_details_wrapper() -> None:
    formatted_with_block = """## Tasks

- [ ] `pytest tests/langchain/test_issue_formatter.py`

## Acceptance Criteria

- [ ] `pytest tests/langchain/test_issue_formatter.py` passes.

<details open>
<summary>Original Issue</summary>

```text
TRUE ORIGINAL
```
</details>
"""

    out = issue_formatter._append_raw_issue_section(formatted_with_block, formatted_with_block)

    assert out.count("<summary>Original Issue</summary>") == 1
    assert "TRUE ORIGINAL" in out


def test_append_raw_issue_section_collapses_nested_blocks() -> None:
    """Pre-existing nested blocks collapse to a single block on the next pass."""
    nested = "\n".join(
        [
            "## Tasks",
            "",
            "- [ ] x",
            "",
            "<details>",
            "<summary>Original Issue</summary>",
            "",
            "````text",
            "## Tasks",
            "- [ ] x",
            "",
            "<details>",
            "<summary>Original Issue</summary>",
            "",
            "```text",
            "TRUE ORIGINAL",
            "```",
            "</details>",
            "````",
            "</details>",
        ]
    )
    out = issue_formatter._append_raw_issue_section("## Tasks\n\n- [ ] x", nested)
    assert out.count("<summary>Original Issue</summary>") == 1
    assert out.count("TRUE ORIGINAL") == 1


def test_strip_original_issue_blocks_removes_balanced_nested_details() -> None:
    nested = """## Why

Keep this text.

<details>
<summary>Original Issue</summary>

````text
outer
<details>
<summary>Original Issue</summary>

```text
inner
```
</details>
````
</details>

## Scope

Keep this too.
"""

    stripped = issue_formatter._strip_original_issue_blocks(nested)

    assert "Keep this text." in stripped
    assert "Keep this too." in stripped
    assert "Original Issue" not in stripped
    assert "</details>" not in stripped


@pytest.mark.parametrize("marker", ["```", "~~~"])
def test_strip_original_issue_ignores_details_when_fence_close_has_trailing_text(
    marker: str,
) -> None:
    """A fence line with trailing junk must not resume HTML details counting."""
    payload = "\n".join(
        [
            "## Why",
            "",
            "Keep this text.",
            "",
            "<details>",
            "<summary>Original Issue</summary>",
            "",
            f"{marker}text",
            "literal <details>",
            f"{marker} still-inside",
            "literal </details>",
            marker,
            "</details>",
            "",
            "## Scope",
            "",
            "Keep this too.",
            "",
        ]
    )

    stripped = issue_formatter._strip_original_issue_blocks(payload)

    assert "Keep this text." in stripped
    assert "Keep this too." in stripped
    assert "Original Issue" not in stripped
    assert "literal <details>" not in stripped
    assert "</details>" not in stripped


@pytest.mark.parametrize("marker", ["```", "~~~"])
def test_strip_original_issue_keeps_same_line_details_inside_fence(marker: str) -> None:
    """Same-line HTML must not turn a closing-fence candidate structural."""
    payload = "\n".join(
        [
            "## Why",
            "",
            "Keep this text.",
            "",
            "<details>",
            "<summary>Original Issue</summary>",
            "",
            f"{marker}text",
            f"{marker}</details>",
            "still inside the fenced payload",
            marker,
            "</details>",
            "",
            "## Scope",
            "",
            "Keep this too.",
            "",
        ]
    )

    stripped = issue_formatter._strip_original_issue_blocks(payload)

    assert "Keep this text." in stripped
    assert "Keep this too." in stripped
    assert "Original Issue" not in stripped
    assert "still inside the fenced payload" not in stripped


def test_reuse_sets_needs_refinement_when_validator_fails() -> None:
    """Structurally conformant but contract-invalid bodies must not claim ready."""
    conformant = "\n".join(
        [
            "## Why",
            "",
            "Ship it.",
            "",
            "## Scope",
            "",
            "_Not provided._",
            "",
            "## Non-Goals",
            "",
            "_Not provided._",
            "",
            "## Tasks",
            "",
            "- [ ] do a thing",
            "",
            "## Acceptance Criteria",
            "",
            "- [ ] it works",
            "",
            "## Implementation Notes",
            "",
            "_Not provided._",
            "",
            "<details>",
            "<summary>Original Issue</summary>",
            "",
            "```text",
            "Why: ship it",
            "```",
            "</details>",
        ]
    )
    result = issue_formatter.format_issue_body(conformant, use_llm=False)
    assert result["skipped"] == "already_conformant"
    assert result["needs_refinement"] is True


def test_curl_requires_a_target_for_safe_verify_command() -> None:
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("curl") is None
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("curl /etc/passwd") is None
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("curl file:///etc/passwd") is None
    assert (
        issue_formatter.SAFE_VERIFY_COMMAND_RE.match(
            "curl https://example.test/health --output /tmp/result"
        )
        is None
    )
    assert (
        issue_formatter.SAFE_VERIFY_COMMAND_RE.match("curl https://example.test/health") is not None
    )
    assert (
        issue_formatter.SAFE_VERIFY_COMMAND_RE.match("curl http://example.test/health") is not None
    )
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("curl -o https://example.test") is None
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("curl -X https://example.test") is None


def test_safe_verify_command_rejects_trailing_unallowlisted_text() -> None:
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("pytest tests/test_x.py; curl bad") is None


def test_safe_verify_command_handles_tab_heavy_invalid_input_without_backtracking() -> None:
    hostile = "gh\trun\t!" + "\t\t" * 2_000 + ";"
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match(hostile) is None


def test_safe_verify_command_accepts_tab_separated_arguments() -> None:
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("gh\trun\twatch") is not None


def test_append_raw_issue_recovers_tilde_fenced_original_issue() -> None:
    original = "TILDE-FENCED ORIGINAL"
    formatted = "\n".join(
        [
            "## Tasks",
            "",
            "- [ ] Keep the original body.",
            "",
            "<details>",
            "<summary>Original Issue</summary>",
            "",
            "~~~text",
            original,
            "~~~",
            "</details>",
        ]
    )

    output = issue_formatter._append_raw_issue_section(formatted, formatted)

    assert output.count("<summary>Original Issue</summary>") == 1
    assert original in output


def test_safe_verify_command_requires_runnable_unittest_and_gh_args() -> None:
    assert (
        issue_formatter.SAFE_VERIFY_COMMAND_RE.match("python -m unittest tests.test_x") is not None
    )
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("unittest") is None
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("pytest") is not None
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("go check") is None
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("dotnet check") is None
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("dotnet test") is not None
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("go test ./...") is not None
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("curl -I https://example.test") is not None
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("gh run") is None
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("gh workflow run") is None
    assert issue_formatter.SAFE_VERIFY_COMMAND_RE.match("gh run watch") is not None
    assert (
        issue_formatter.SAFE_VERIFY_COMMAND_RE.match("gh workflow run agents-issue-optimizer.yml")
        is not None
    )


def test_formatter_helpers_handle_missing_prompt_tasks_and_cli_input(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    missing = tmp_path / "missing.md"
    monkeypatch.setattr(issue_formatter, "PROMPT_PATH", missing)
    monkeypatch.setattr(issue_formatter, "FEEDBACK_PROMPT_PATH", missing)
    assert issue_formatter._load_prompt() == issue_formatter.ISSUE_FORMATTER_PROMPT
    assert issue_formatter._extract_tasks_from_formatted("## Why\n\nNo task header") == []
    assert issue_formatter._extract_tasks_from_formatted(
        "## Tasks\n\n- [x] Keep this\n  - nested\n- [ ] _Not provided._\n\n## Scope\n\nDone"
    ) == ["Keep this"]

    input_file = tmp_path / "issue.md"
    input_file.write_text("file body", encoding="utf-8")
    assert (
        issue_formatter._load_input(
            argparse.Namespace(input_file=str(input_file), input_text="ignored")
        )
        == "file body"
    )
    assert issue_formatter._load_input(
        argparse.Namespace(input_file=None, input_text="inline body")
    ) == ("inline body")


def test_checklist_normalization_ignores_metadata_and_preserves_actionable_items() -> None:
    assert issue_formatter._normalize_checklist_lines(
        [
            "---",
            "<details>",
            "- [X] Keep completed work",
            "- Write a focused test",
            "plain acceptance text",
            "```text",
            "- do not turn fenced examples into tasks",
            "```",
            "</details>",
        ]
    ) == ["- [x] Keep completed work", "- [ ] Write a focused test", "- [ ] plain acceptance text"]


def test_load_prompt_appends_nonempty_feedback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    prompt = tmp_path / "prompt.md"
    feedback = tmp_path / "feedback.md"
    prompt.write_text("BASE PROMPT", encoding="utf-8")
    feedback.write_text("FEEDBACK NOTES", encoding="utf-8")
    monkeypatch.setattr(issue_formatter, "PROMPT_PATH", prompt)
    monkeypatch.setattr(issue_formatter, "FEEDBACK_PROMPT_PATH", feedback)
    loaded = issue_formatter._load_prompt()
    assert loaded.startswith("BASE PROMPT")
    assert "FEEDBACK NOTES" in loaded


def test_resolve_section_returns_none_for_unknown_heading() -> None:
    assert issue_formatter._resolve_section("Totally Unknown Heading") is None


def test_parse_sections_handles_inline_details_and_colon_labels() -> None:
    sections, preamble = issue_formatter._parse_sections(
        "\n".join(
            [
                "<details><summary>meta</summary>body</details>",
                "Why:",
                "Because it matters.",
                "## Totally Unknown",
                "kept under why",
                "**Scope**:",
                "Limited.",
                "<details>",
                "hidden",
                "</details>",
            ]
        )
    )
    assert "Because it matters." in "\n".join(sections.get("why", []))
    assert "Limited." in "\n".join(sections.get("scope", []))
    assert any("meta" in line for line in preamble)
    assert "kept under why" in "\n".join(sections.get("why", []))


def test_validate_and_refine_tasks_returns_when_tasks_header_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts.langchain import task_validator

    monkeypatch.setattr(
        issue_formatter,
        "_extract_tasks_from_formatted",
        lambda _text: ["old task"],
    )
    monkeypatch.setattr(
        task_validator,
        "validate_tasks",
        lambda *_args, **_kwargs: types.SimpleNamespace(
            tasks=["new task"],
            audit_summary="changed",
        ),
    )
    formatted = "## Why\n\nNo tasks heading here."
    updated, audit = issue_formatter._validate_and_refine_tasks(formatted, use_llm=False)
    assert updated == formatted
    assert audit == "changed"


def test_format_issue_body_falls_back_on_llm_import_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(
        issue_formatter,
        "check_prompt_injection",
        lambda _text: {"blocked": False, "reason": None},
    )
    monkeypatch.setattr(issue_formatter, "_reuse_already_formatted", lambda *_a, **_k: None)

    def boom(_name):
        raise ImportError("no llm stack")

    monkeypatch.setattr(issue_formatter, "__import__", boom, raising=False)
    # Force the LLM branch by stubbing the internal import site via empty providers.
    monkeypatch.setattr(
        "scripts.langchain.issue_formatter.os.getenv",
        lambda key, default=None: "sk-test" if key == "OPENAI_API_KEY" else default,
    )

    # Patch the try-import path by making create_chat_openai unavailable through a fake module path.
    import builtins

    real_import = builtins.__import__

    def selective_import(name, *args, **kwargs):
        if name in {"langchain_openai", "langchain_core.messages"} or name.startswith(
            "scripts.langchain.llm"
        ):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", selective_import)
    result = issue_formatter.format_issue_body(
        "Why: cover import fallback\n\n## Tasks\n- [ ] one", use_llm=True
    )
    assert result["used_llm"] is False
    assert result["formatted_body"]


def test_main_json_includes_error_guard_and_trace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    output = tmp_path / "out.md"
    monkeypatch.setattr(
        issue_formatter,
        "_load_input",
        lambda _args: "raw",
    )
    monkeypatch.setattr(
        issue_formatter,
        "format_issue_body",
        lambda _raw, use_llm=True: {
            "formatted_body": "formatted",
            "provider_used": None,
            "used_llm": False,
            "error": "too large",
            "guard_blocked": True,
            "guard_reason": "injection",
            "langsmith_trace_id": "tid",
            "langsmith_trace_url": "https://trace",
            "needs_refinement": True,
            "validation_audit": None,
        },
    )
    monkeypatch.setattr(
        "sys.argv",
        ["issue_formatter.py", "--json", "--output-file", str(output), "--no-llm"],
    )
    issue_formatter.main()
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"] == "too large"
    assert payload["guard_blocked"] is True
    assert payload["langsmith_trace_id"] == "tid"
    assert output.read_text(encoding="utf-8") == "formatted"


def test_parse_sections_preserves_inline_details_under_current_section() -> None:
    sections, _preamble = issue_formatter._parse_sections(
        "## Why\n\nBody\n\n<details><summary>x</summary>y</details>\n\nMore\n"
    )
    joined = "\n".join(sections.get("why", []))
    assert "<details>" in joined
    assert "More" in joined


def test_format_issue_body_empty_input_still_formats() -> None:
    result = issue_formatter.format_issue_body("", use_llm=False)
    assert result["formatted_body"]
    assert result["used_llm"] is False


def test_parse_sections_keeps_multiline_details_in_preamble() -> None:
    sections, preamble = issue_formatter._parse_sections(
        "<details>\n<summary>meta</summary>\nbody\n</details>\n\n## Why\n\nReason\n"
    )
    joined_preamble = "\n".join(preamble)
    assert "<details>" in joined_preamble
    assert "body" in joined_preamble
    assert "\n".join(sections.get("why", [])).strip() == "Reason"


def test_format_issue_body_falls_back_when_prompt_import_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ImportError after a client is obtained must fall through to the heuristic formatter."""
    monkeypatch.setattr(
        issue_formatter,
        "check_prompt_injection",
        lambda _text: {"blocked": False, "reason": None},
    )
    monkeypatch.setattr(issue_formatter, "_reuse_already_formatted", lambda *_a, **_k: None)
    monkeypatch.setattr(
        issue_formatter,
        "_get_llm_client",
        lambda **_kwargs: (object(), "openai"),
    )

    import builtins

    real_import = builtins.__import__

    def selective_import(name, *args, **kwargs):
        if name == "langchain_core.prompts" or (
            name == "langchain_core" and "prompts" in (kwargs.get("fromlist") or ())
        ):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", selective_import)
    # Ensure a prior fake langchain_core.prompts install cannot short-circuit the import.
    monkeypatch.delitem(sys.modules, "langchain_core.prompts", raising=False)
    monkeypatch.delitem(sys.modules, "langchain_core", raising=False)

    result = issue_formatter.format_issue_body(
        "Why: cover prompt import fallback\n\n## Tasks\n- [ ] one", use_llm=True
    )
    assert result["used_llm"] is False
    assert result["formatted_body"]


def test_load_prompt_ignores_whitespace_only_feedback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    prompt = tmp_path / "prompt.md"
    feedback = tmp_path / "feedback.md"
    prompt.write_text("BASE ONLY", encoding="utf-8")
    feedback.write_text("   \n\t\n", encoding="utf-8")
    monkeypatch.setattr(issue_formatter, "PROMPT_PATH", prompt)
    monkeypatch.setattr(issue_formatter, "FEEDBACK_PROMPT_PATH", feedback)
    assert issue_formatter._load_prompt() == "BASE ONLY"


def test_normalize_checklist_drops_non_checkbox_placeholders() -> None:
    assert issue_formatter._normalize_checklist_lines(
        [
            "- Not provided.",
            "- _Not provided._",
            "Not provided.",
            "_Filed from the 2026-05-29 design-vs-implementation review._",
            "- Keep this bullet",
            "plain keep",
        ]
    ) == ["- [ ] Keep this bullet", "- [ ] plain keep"]


def test_parse_sections_ignores_unresolved_bold_and_colon_labels() -> None:
    sections, preamble = issue_formatter._parse_sections(
        "\n".join(
            [
                "**Mystery Heading**:",
                "stays in preamble",
                "Mystery Label:",
                "also preamble",
                "## Why",
                "real why",
            ]
        )
    )
    joined_preamble = "\n".join(preamble)
    assert "stays in preamble" in joined_preamble
    assert "also preamble" in joined_preamble
    assert "\n".join(sections.get("why", [])).strip() == "real why"


def test_format_issue_fallback_promotes_non_pytest_verify_hint() -> None:
    raw = """## Tasks
- [ ] Cover go packages `(verify: go test ./...)`.

## Acceptance Criteria
- [ ] _Not provided._
"""
    formatted = issue_formatter.format_issue_body(raw, use_llm=False)["formatted_body"]
    acceptance = _extract_section(formatted, "Acceptance Criteria")
    assert "go test ./..." in acceptance
    assert "python3 -m pytest" not in acceptance


def test_extract_tasks_keeps_plain_list_items_without_checkboxes() -> None:
    tasks = issue_formatter._extract_tasks_from_formatted(
        "## Tasks\n\n- plain task without checkbox\n- [x] checked task\n\n## Scope\n\nDone"
    )
    assert tasks == ["plain task without checkbox", "checked task"]


def test_strip_original_issue_skips_details_tags_inside_open_fence() -> None:
    """Structural depth must ignore <details> that appear while a fence is open."""
    payload = "\n".join(
        [
            "before",
            "<details>",
            "<summary>Original Issue</summary>",
            "",
            "```text",
            "nested <details>",
            "```",
            "</details>",
            "after",
        ]
    )
    stripped = issue_formatter._strip_original_issue_blocks(payload)
    assert "before" in stripped
    assert "after" in stripped
    assert "Original Issue" not in stripped
    assert "nested <details>" not in stripped


def test_strip_original_issue_handles_nested_details_outside_fences() -> None:
    """When nested <details> keep depth > 0, the loop continues until the outer close."""
    payload = "\n".join(
        [
            "keep-before",
            "<details>",
            "<summary>Original Issue</summary>",
            "<details>",
            "<summary>inner</summary>",
            "nested body",
            "</details>",
            "still original",
            "</details>",
            "keep-after",
        ]
    )
    stripped = issue_formatter._strip_original_issue_blocks(payload)
    assert "keep-before" in stripped
    assert "keep-after" in stripped
    assert "Original Issue" not in stripped
    assert "nested body" not in stripped
    assert "still original" not in stripped


_FORMATTED_RESPONSE_TEXT = (
    "## Tasks\n- [ ] Update `scripts/langchain/issue_formatter.py`.\n\n"
    "## Acceptance Criteria\n"
    "- [ ] `pytest tests/langchain/test_issue_formatter.py` passes."
)


@pytest.mark.parametrize(
    "blocks", ["dict", "object", "strings", "split_dict", "split_object", "split_strings", "mixed"]
)
def test_format_issue_body_accepts_list_content_blocks(
    monkeypatch: pytest.MonkeyPatch, blocks: str
) -> None:
    raw = "Raw issue text"
    valid = _FORMATTED_RESPONSE_TEXT
    content: list[object]
    if blocks == "dict":
        content = [{"type": "text", "text": valid}]
    elif blocks == "object":
        content = [types.SimpleNamespace(type="output_text", text=valid)]
    elif blocks == "strings":
        content = [valid]
    elif blocks == "split_dict":
        content = [{"type": "text", "text": line} for line in valid.split("\n")]
    elif blocks == "split_object":
        content = [
            types.SimpleNamespace(type="output_text", text=line) for line in valid.split("\n")
        ]
    elif blocks == "split_strings":
        content = valid.split("\n")
    else:
        content = [
            {"type": "text", "text": "## Tasks"},
            {"type": "tool_use", "text": "must not appear in the formatted body"},
            "- [ ] Update `scripts/langchain/issue_formatter.py`.",
            "",
            types.SimpleNamespace(type="output_text", text="## Acceptance Criteria"),
            types.SimpleNamespace(type="reasoning", text="must also be ignored"),
            {"type": "output_text", "text": valid.split("\n")[-1]},
        ]
    chain = mock.MagicMock()
    chain.invoke.side_effect = [
        types.SimpleNamespace(content=valid),
        types.SimpleNamespace(content=content),
    ]
    _install_fake_langchain(monkeypatch, chain)
    monkeypatch.setattr(issue_formatter, "_get_llm_client", lambda: (object(), "fake"))
    monkeypatch.setattr(
        issue_formatter, "_validate_and_refine_tasks", lambda body, **kw: (body, None)
    )

    expected = issue_formatter.format_issue_body(raw, use_llm=True)
    result = issue_formatter.format_issue_body(raw, use_llm=True)

    assert chain.invoke.call_count == 2
    assert result["used_llm"] is True
    assert result["provider_used"] == "fake"
    assert result["formatted_body"] == expected["formatted_body"]


@pytest.mark.parametrize(
    "content",
    [
        [{"type": "tool_use", "text": "ignore"}],
        [types.SimpleNamespace(type="reasoning", text="ignore")],
        [{"type": "image", "content": "ignore"}, {"type": "audio", "text": "ignore"}],
        [{"type": "tool_use", "text": _FORMATTED_RESPONSE_TEXT}],
        [types.SimpleNamespace(type="reasoning", text=_FORMATTED_RESPONSE_TEXT)],
        [
            {"type": "image", "content": _FORMATTED_RESPONSE_TEXT},
            types.SimpleNamespace(type="tool_use", content=_FORMATTED_RESPONSE_TEXT),
        ],
        [{"type": "text", "text": " \n"}],
        [types.SimpleNamespace(type="output_text", text="\t")],
        ["", " \n"],
        [],
        None,
        " \n",
    ],
    ids=[
        "tool",
        "reasoning",
        "media",
        "tool_formatted_text",
        "reasoning_formatted_text",
        "non_text_formatted_content",
        "blank_dict",
        "blank_object",
        "blank_strings",
        "empty",
        "none",
        "blank",
    ],
)
def test_format_issue_body_ignores_non_text_blocks(
    monkeypatch: pytest.MonkeyPatch, content: object
) -> None:
    raw = "Raw issue text"
    chain = mock.MagicMock()
    chain.invoke.return_value = types.SimpleNamespace(content=content)
    _install_fake_langchain(monkeypatch, chain)
    monkeypatch.setattr(issue_formatter, "_get_llm_client", lambda: (object(), "fake"))
    monkeypatch.setattr(
        issue_formatter, "_validate_and_refine_tasks", lambda body, **kw: (body, None)
    )

    expected = issue_formatter.format_issue_body(raw, use_llm=False)
    result = issue_formatter.format_issue_body(raw, use_llm=True)

    chain.invoke.assert_called_once()
    assert result["used_llm"] is False
    assert result["provider_used"] is None
    assert result["formatted_body"] == expected["formatted_body"]


def test_first_problem_prefers_missing_sections_then_problems_then_placeholder() -> None:
    report = types.SimpleNamespace(missing_required=["Why", "Tasks"], problems=["p1"])
    assert issue_formatter._first_problem(report) == "missing required sections: Why, Tasks"
    report = types.SimpleNamespace(missing_required=[], problems=["first", "second"])
    assert issue_formatter._first_problem(report) == "first"
    report = types.SimpleNamespace(missing_required=[], problems=[])
    assert issue_formatter._first_problem(report) == "validator reported no detail"


def test_rewrite_until_valid_returns_none_when_validator_cannot_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken():
        raise ImportError("validator missing")

    monkeypatch.setattr(issue_formatter, "_issue_format_validator", broken)
    client = mock.MagicMock()
    assert issue_formatter._rewrite_until_valid("## Tasks", client) is None
    client.invoke.assert_not_called()


def test_format_issue_body_without_validator_keeps_unrewritten_output(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    prompts = _install_rewrite_client(monkeypatch, tmp_path, [])
    monkeypatch.setattr(issue_formatter, "_rewrite_until_valid", lambda body, client: None)

    result = issue_formatter.format_issue_body("Why: Because", use_llm=True)

    assert prompts == []
    # Unvalidated model output is never shipped: the heuristic body replaces it.
    assert not result.get("rewrite_failed")
    assert result["used_llm"] is False
    assert result["provider_used"] is None
    assert "No required sections." not in result["formatted_body"]
    assert result["formatted_body"].startswith("## Why")
