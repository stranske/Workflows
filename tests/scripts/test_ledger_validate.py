import importlib
import json
import shutil
import subprocess
import sys
import types
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml


def _load_module(monkeypatch, tmp_path: Path):
    utils_mod = types.ModuleType("utils")
    paths_mod = types.ModuleType("utils.paths")
    paths_mod.proj_path = lambda: tmp_path
    monkeypatch.setitem(sys.modules, "utils", utils_mod)
    monkeypatch.setitem(sys.modules, "utils.paths", paths_mod)
    sys.modules.pop("scripts.ledger_validate", None)
    return importlib.import_module("scripts.ledger_validate")


@pytest.mark.parametrize("result", ["true\n", "false\n", subprocess.CalledProcessError(1, "git")])
def test_shallow_repository_probe_caches_positive_negative_and_failed_results(
    tmp_path: Path, monkeypatch, result
) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    probe = Mock(side_effect=result) if isinstance(result, Exception) else Mock(return_value=result)
    monkeypatch.setattr(ledger_validate.subprocess, "check_output", probe)

    expected = result == "true\n"
    assert ledger_validate._is_shallow_repo() is expected
    assert ledger_validate._is_shallow_repo() is expected
    probe.assert_called_once_with(["git", "rev-parse", "--is-shallow-repository"], text=True)


def test_failed_fetch_is_negatively_cached(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    monkeypatch.setattr(ledger_validate, "_pull_request_head_repo_url", lambda: None)
    local_probe = Mock(return_value=False)
    fetch = Mock(side_effect=subprocess.CalledProcessError(1, "git"))
    monkeypatch.setattr(ledger_validate, "_commit_exists_locally", local_probe)
    monkeypatch.setattr(ledger_validate.subprocess, "check_call", fetch)

    assert ledger_validate._fetch_commit("abc1234") is False
    assert fetch.call_count == 5
    assert ledger_validate._fetch_commit("abc1234") is False
    assert fetch.call_count == 5
    local_probe.assert_called_once_with("abc1234")


@pytest.mark.parametrize(
    "output,expected",
    [
        (None, {"abc1234": False, "def5678": False}),
        (["malformed"], {"abc1234": False, "def5678": False}),
    ],
)
def test_bulk_commit_check_preserves_missing_or_malformed_results(
    tmp_path: Path, monkeypatch, output, expected
) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    batch = Mock(return_value=output)
    monkeypatch.setattr(ledger_validate, "_git_cat_file_batch_check", batch)

    assert ledger_validate._bulk_check_commits(["def5678", "abc1234", "abc1234"]) == expected
    batch.assert_called_once_with(["abc1234", "def5678"])


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"pull_request": {}},
        {"pull_request": {"head": {}}},
        {"pull_request": {"head": {"repo": {}}}},
    ],
)
def test_pull_request_head_url_rejects_incomplete_event_shapes(
    tmp_path: Path, monkeypatch, payload
) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    event = tmp_path / "event.json"
    event.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))

    assert ledger_validate._pull_request_head_repo_url() is None


def test_prefetch_ignores_invalid_ledgers_and_fetches_only_unique_missing_commits(
    tmp_path: Path, monkeypatch
) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    documents = [
        "[",
        "[]",
        "tasks: {}",
        yaml.safe_dump(
            {
                "tasks": [
                    None,
                    {"commit": 42},
                    {"commit": "abc1234"},
                    {"commit": "abc1234"},
                    {"commit": "def5678"},
                ]
            }
        ),
    ]
    paths = []
    for index, document in enumerate(documents):
        path = tmp_path / f"ledger-{index}.yml"
        path.write_text(document, encoding="utf-8")
        paths.append(path)
    batch = Mock(return_value={"abc1234": False, "def5678": True})
    fetch = Mock(return_value=True)
    monkeypatch.setattr(ledger_validate, "_bulk_check_commits", batch)
    monkeypatch.setattr(ledger_validate, "_fetch_commit", fetch)

    ledger_validate._prefetch_commits(paths)

    batch.assert_called_once_with({"abc1234", "def5678"})
    fetch.assert_called_once_with("abc1234")


def test_validate_ledger_reports_schema_errors(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"
    ledger_path.write_text("- item", encoding="utf-8")

    errors = ledger_validate.validate_ledger(ledger_path)

    assert errors == [f"{ledger_path}: top-level document must be a mapping"]


def test_allow_missing_commit_respects_explicit_and_ci_guards(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    monkeypatch.setenv("LEDGER_VALIDATE_STRICT", "1")
    monkeypatch.setenv("LEDGER_VALIDATE_ALLOW_SHALLOW", "1")
    assert ledger_validate._allow_missing_commit() is False

    monkeypatch.delenv("LEDGER_VALIDATE_STRICT")
    assert ledger_validate._allow_missing_commit() is True

    monkeypatch.delenv("LEDGER_VALIDATE_ALLOW_SHALLOW")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert ledger_validate._allow_missing_commit() is False

    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.setattr(ledger_validate, "_is_shallow_repo", lambda: False)
    assert ledger_validate._allow_missing_commit() is True


def test_pull_request_head_url_rejects_unreadable_event_file(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "missing-event.json"))

    assert ledger_validate._pull_request_head_repo_url() is None


def test_validate_ledger_flags_invalid_headers(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"
    payload = {
        "version": 2,
        "issue": "nope",
        "base": "",
        "branch": "",
        "tasks": [],
    }
    ledger_path.write_text(yaml.safe_dump(payload), encoding="utf-8")

    errors = ledger_validate.validate_ledger(ledger_path)

    assert f"{ledger_path}: version must be 1" in errors
    assert f"{ledger_path}: issue must be an integer" in errors
    assert f"{ledger_path}: base must be a non-empty string" in errors
    assert f"{ledger_path}: branch must be a non-empty string" in errors
    assert f"{ledger_path}: tasks must be a non-empty list" in errors


def test_validate_ledger_task_rules(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"
    payload = {
        "version": 1,
        "issue": 123,
        "base": "main",
        "branch": "feature/test",
        "tasks": [
            {
                "id": "task-1",
                "title": "First",
                "status": "doing",
                "finished_at": "2024-01-01T00:00:00Z",
            },
            {
                "id": "task-2",
                "title": "Second",
                "status": "doing",
            },
            {
                "id": "task-3",
                "title": "Third",
                "status": "todo",
                "started_at": "2024-01-01T00:00:00Z",
            },
        ],
    }
    ledger_path.write_text(yaml.safe_dump(payload), encoding="utf-8")

    errors = ledger_validate.validate_ledger(ledger_path)

    assert "tasks[0].finished_at must be null unless status is done" in errors
    assert "tasks[2].started_at must be null when status is todo" in errors
    assert f"{ledger_path}: at most one task may have status=doing (found 2)" in errors


def test_commit_validation_for_done_task(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_validate.REPO_ROOT = tmp_path
    ledger_dir = tmp_path / ".agents"
    ledger_dir.mkdir()
    ledger_path = ledger_dir / "issue-1-ledger.yml"
    payload = {
        "version": 1,
        "issue": 1,
        "base": "main",
        "branch": "feature/ledger",
        "tasks": [
            {
                "id": "task-1",
                "title": "Ship it",
                "status": "done",
                "commit": "abcdef1",
            }
        ],
    }
    ledger_path.write_text(yaml.safe_dump(payload), encoding="utf-8")

    monkeypatch.setattr(
        ledger_validate, "_commit_files", lambda commit: [".agents/issue-1-ledger.yml"]
    )
    monkeypatch.setattr(ledger_validate, "_commit_subject", lambda commit: "fix: update")

    errors = ledger_validate.validate_ledger(ledger_path)

    assert f"{ledger_path}: tasks[0].commit abcdef1 must include non-ledger changes" in errors


def test_strict_completion_scope_ignores_historical_ledger_only_task(
    tmp_path: Path, monkeypatch
) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_validate.REPO_ROOT = tmp_path
    monkeypatch.setenv("LEDGER_VALIDATE_COMPLETION_EVIDENCE", "1")
    monkeypatch.setenv("LEDGER_VALIDATE_COMPLETION_TASK_ID", "task-current")
    ledger_dir = tmp_path / ".agents"
    ledger_dir.mkdir()
    ledger_path = ledger_dir / "issue-1-ledger.yml"
    ledger_path.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "issue": 1,
                "base": "main",
                "branch": "codex/issue-1",
                "tasks": [
                    {
                        "id": "task-historical",
                        "title": "Historical",
                        "status": "done",
                        "commit": "abcdef1",
                    },
                    {
                        "id": "task-current",
                        "title": "Current",
                        "status": "blocked",
                        "commit": "",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        ledger_validate, "_commit_files", lambda commit: [".agents/issue-1-ledger.yml"]
    )
    monkeypatch.setattr(ledger_validate, "_commit_subject", lambda commit: "chore(ledger): finish")

    assert ledger_validate.validate_ledger(ledger_path) == []


def test_chore_ledger_subject_cannot_bypass_strict_completion_gate(
    tmp_path: Path, monkeypatch
) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_validate.REPO_ROOT = tmp_path
    monkeypatch.setenv("LEDGER_VALIDATE_COMPLETION_EVIDENCE", "1")
    ledger_dir = tmp_path / ".agents"
    ledger_dir.mkdir()
    ledger_path = ledger_dir / "issue-1-ledger.yml"
    ledger_path.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "issue": 1,
                "base": "main",
                "branch": "codex/issue-1",
                "tasks": [
                    {
                        "id": "task-1",
                        "title": "Ship it",
                        "status": "done",
                        "commit": "abcdef1",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        ledger_validate, "_commit_files", lambda commit: [".agents/issue-1-ledger.yml"]
    )
    monkeypatch.setattr(ledger_validate, "_commit_subject", lambda commit: "chore(ledger): finish")

    errors = ledger_validate.validate_ledger(ledger_path)

    assert f"{ledger_path}: tasks[0].commit abcdef1 must include non-ledger changes" in errors


def test_find_ledgers_returns_expected_paths(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_dir = tmp_path / ".agents"
    ledger_dir.mkdir()
    ledger_path = ledger_dir / "issue-5-ledger.yml"
    ledger_path.write_text("version: 1", encoding="utf-8")

    ledgers = ledger_validate.find_ledgers([])

    assert ledgers == [ledger_path]


def test_load_yaml_invalid_raises_ledger_error(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"
    ledger_path.write_text("foo: [", encoding="utf-8")

    with pytest.raises(ledger_validate.LedgerError) as excinfo:
        ledger_validate._load_yaml(ledger_path)

    assert "invalid YAML" in str(excinfo.value)
    assert excinfo.value.context == str(ledger_path)


def test_validate_timestamp_formats_are_checked(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)

    errors = ledger_validate._validate_timestamp(
        123,
        field="started_at",
        path="tasks[0]",
    )
    assert errors == ["tasks[0].started_at must be a string or null"]

    errors = ledger_validate._validate_timestamp(
        "2024-13-01T00:00:00Z",
        field="finished_at",
        path="tasks[1]",
    )
    assert "tasks[1].finished_at is not a valid timestamp" in errors[0]


def test_validate_timestamp_rejects_non_iso_format(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)

    errors = ledger_validate._validate_timestamp(
        "2024-01-01",
        field="started_at",
        path="tasks[0]",
    )

    assert errors == [
        "tasks[0].started_at must be an ISO-8601 UTC timestamp (YYYY-MM-DDTHH:MM:SSZ)"
    ]


def test_ensure_type_allows_none(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)

    assert ledger_validate._ensure_type(None, str, allow_none=True) is True
    assert ledger_validate._ensure_type(123, str) is False


def test_commit_files_raises_for_unknown_commit(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)

    def raise_called_process_error(*args, **kwargs):
        raise subprocess.CalledProcessError(1, args[0])

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", raise_called_process_error)
    monkeypatch.setattr(ledger_validate, "_fetch_commit", lambda commit: False)

    with pytest.raises(ledger_validate.LedgerError, match="unknown commit deadbeef"):
        ledger_validate._commit_files("deadbeef")


def test_pull_request_head_repo_url_reads_event(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    event_path = tmp_path / "event.json"
    event_path.write_text(
        json.dumps(
            {"pull_request": {"head": {"repo": {"clone_url": "https://example.com/repo.git"}}}}
        ),
        encoding="utf-8",
    )

    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event_path))
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)

    assert ledger_validate._pull_request_head_repo_url() == "https://example.com/repo.git"


def test_pull_request_head_repo_url_uses_full_name(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    event_path = tmp_path / "event.json"
    event_path.write_text(
        json.dumps({"pull_request": {"head": {"repo": {"full_name": "octo/repo"}}}}),
        encoding="utf-8",
    )

    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event_path))
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)

    assert ledger_validate._pull_request_head_repo_url() == "https://github.com/octo/repo.git"


def test_pull_request_head_repo_url_includes_token(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    event_path = tmp_path / "event.json"
    event_path.write_text(
        json.dumps(
            {"pull_request": {"head": {"repo": {"clone_url": "https://github.com/octo/repo.git"}}}}
        ),
        encoding="utf-8",
    )

    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event_path))
    monkeypatch.setenv("GITHUB_TOKEN", "token123")

    assert (
        ledger_validate._pull_request_head_repo_url()
        == "https://x-access-token:token123@github.com/octo/repo.git"
    )


def test_fetch_commit_succeeds_without_retry(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    monkeypatch.setattr(ledger_validate, "_commit_exists_locally", lambda _: False)
    calls: list[list[str]] = []

    def fake_check_call(args, stdout=None, stderr=None):
        calls.append(args)
        return 0

    monkeypatch.setattr(ledger_validate.subprocess, "check_call", fake_check_call)
    monkeypatch.setattr(ledger_validate, "_pull_request_head_repo_url", lambda: None)

    assert ledger_validate._fetch_commit("abc1234") is True
    assert calls == [
        [
            "git",
            "fetch",
            "--no-tags",
            "--filter=blob:none",
            "origin",
            "abc1234",
        ]
    ]


def test_fetch_commit_retries_after_deepen(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    monkeypatch.setattr(ledger_validate, "_commit_exists_locally", lambda _: False)
    calls: list[list[str]] = []

    def fake_check_call(args, stdout=None, stderr=None):
        calls.append(args)
        if args[-1] == "abc1234" and len(calls) == 1:
            raise subprocess.CalledProcessError(1, args)
        return 0

    monkeypatch.setattr(ledger_validate.subprocess, "check_call", fake_check_call)
    monkeypatch.setattr(ledger_validate, "_pull_request_head_repo_url", lambda: None)

    assert ledger_validate._fetch_commit("abc1234") is True
    assert calls[0][-1] == "abc1234"
    assert calls[-1][-1] == "abc1234"


def test_fetch_commit_continues_after_failed_retry(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    monkeypatch.setattr(ledger_validate, "_commit_exists_locally", lambda _: False)
    calls: list[list[str]] = []

    def fake_check_call(args, stdout=None, stderr=None):
        calls.append(args)
        if len(calls) == 1:
            raise subprocess.CalledProcessError(1, args)
        if args[-1] == "abc1234" and len(calls) == 3:
            raise subprocess.CalledProcessError(1, args)
        return 0

    monkeypatch.setattr(ledger_validate.subprocess, "check_call", fake_check_call)
    monkeypatch.setattr(ledger_validate, "_pull_request_head_repo_url", lambda: None)

    assert ledger_validate._fetch_commit("abc1234") is True
    assert calls[-1][-1] == "abc1234"


def test_commit_files_fetches_history(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    calls = {"count": 0}

    def fake_check_output(args, text=True):
        calls["count"] += 1
        if calls["count"] == 1:
            raise subprocess.CalledProcessError(1, args)
        return "first.txt\nsecond.txt\n"

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", fake_check_output)
    monkeypatch.setattr(ledger_validate, "_fetch_commit", lambda commit: True)

    assert ledger_validate._commit_files("abc1234") == ["first.txt", "second.txt"]


def test_commit_subject_fetches_history(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    calls = {"count": 0}

    def fake_check_output(args, text=True):
        calls["count"] += 1
        if calls["count"] == 1:
            raise subprocess.CalledProcessError(1, args)
        return "fix: subject"

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", fake_check_output)
    monkeypatch.setattr(ledger_validate, "_fetch_commit", lambda commit: True)

    assert ledger_validate._commit_subject("abc1234") == "fix: subject"


def test_commit_subject_raises_for_unknown_commit(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)

    def raise_called_process_error(*args, **kwargs):
        raise subprocess.CalledProcessError(1, args[0])

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", raise_called_process_error)
    monkeypatch.setattr(ledger_validate, "_fetch_commit", lambda commit: False)

    with pytest.raises(ledger_validate.LedgerError, match="unknown commit deadbeef"):
        ledger_validate._commit_subject("deadbeef")


def test_validate_ledger_rejects_non_mapping_task(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"
    payload = {
        "version": 1,
        "issue": 1,
        "base": "main",
        "branch": "feature",
        "tasks": ["not-a-mapping"],
    }
    ledger_path.write_text(yaml.safe_dump(payload), encoding="utf-8")

    errors = ledger_validate.validate_ledger(ledger_path)

    assert f"{ledger_path}: tasks[0] must be a mapping" in errors


def test_validate_task_commit_rules(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"

    task = {
        "id": "task-1",
        "title": "Work",
        "status": "done",
        "notes": None,
        "commit": None,
    }
    errors = ledger_validate._validate_task(task, index=0, seen_ids=set(), ledger_path=ledger_path)

    assert "tasks[0].commit is required when status is done" in errors
    assert not any("notes must be a list" in error for error in errors)


def test_validate_task_invalid_fields(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"

    task = {
        "id": " ",
        "title": "",
        "status": "unknown",
        "notes": ["ok", 1],
        "commit": "bad",
    }

    errors = ledger_validate._validate_task(task, index=0, seen_ids=set(), ledger_path=ledger_path)

    assert "tasks[0].id must be a non-empty string" in errors
    assert "tasks[0].title must be a non-empty string" in errors
    assert "tasks[0].status must be one of" in errors[2]
    assert "tasks[0].notes must be a list of strings" in errors
    assert "tasks[0].commit must be empty or a Git SHA" in errors


def test_validate_task_done_requires_valid_commit(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"

    task = {
        "id": "task-1",
        "title": "Done",
        "status": "done",
        "commit": "nope",
    }

    errors = ledger_validate._validate_task(task, index=0, seen_ids=set(), ledger_path=ledger_path)

    assert "tasks[0].commit must be a Git SHA (7-40 hex characters)" in errors


def test_validate_task_commit_has_no_files(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"

    monkeypatch.setattr(ledger_validate, "_commit_files", lambda commit: [])

    task = {
        "id": "task-1",
        "title": "Ship it",
        "status": "done",
        "commit": "abcdef1",
    }

    errors = ledger_validate._validate_task(task, index=0, seen_ids=set(), ledger_path=ledger_path)

    assert f"{ledger_path}: tasks[0].commit abcdef1 has no changed files" in errors


def test_validate_task_commit_type_and_duplicate_ids(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"
    seen_ids: set[str] = set()

    first = {
        "id": "task-1",
        "title": "First",
        "status": "todo",
        "commit": 123,
    }
    second = {
        "id": "task-1",
        "title": "Second",
        "status": "todo",
    }

    errors = ledger_validate._validate_task(
        first, index=0, seen_ids=seen_ids, ledger_path=ledger_path
    )
    errors += ledger_validate._validate_task(
        second, index=1, seen_ids=seen_ids, ledger_path=ledger_path
    )

    assert "tasks[0].commit must be a string" in errors
    assert "duplicate task id: task-1" in errors


def test_validate_task_handles_commit_errors(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_validate.REPO_ROOT = tmp_path
    ledger_path = tmp_path / "ledger.yml"

    monkeypatch.setenv("LEDGER_VALIDATE_STRICT", "1")

    def raise_commit_files(_commit):
        raise ledger_validate.LedgerError("missing")

    monkeypatch.setattr(ledger_validate, "_commit_files", raise_commit_files)

    task = {
        "id": "task-1",
        "title": "Title",
        "status": "done",
        "commit": "abcdef1",
    }

    errors = ledger_validate._validate_task(task, index=0, seen_ids=set(), ledger_path=ledger_path)

    assert f"{ledger_path}: tasks[0].commit abcdef1 not found in repository" in errors[0]


def test_validate_task_skips_missing_commit_when_allowed(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_validate.REPO_ROOT = tmp_path
    ledger_path = tmp_path / "ledger.yml"

    monkeypatch.setenv("LEDGER_VALIDATE_ALLOW_SHALLOW", "1")

    def raise_commit_files(_commit):
        raise ledger_validate.LedgerError("missing")

    monkeypatch.setattr(ledger_validate, "_commit_files", raise_commit_files)

    task = {
        "id": "task-1",
        "title": "Title",
        "status": "done",
        "commit": "abcdef1",
    }

    errors = ledger_validate._validate_task(task, index=0, seen_ids=set(), ledger_path=ledger_path)

    assert errors == []


def test_validate_task_commit_subject_failure(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_validate.REPO_ROOT = tmp_path
    ledger_dir = tmp_path / ".agents"
    ledger_dir.mkdir()
    ledger_path = ledger_dir / "issue-1-ledger.yml"

    monkeypatch.setenv("LEDGER_VALIDATE_STRICT", "1")

    monkeypatch.setattr(
        ledger_validate, "_commit_files", lambda commit: [".agents/issue-1-ledger.yml"]
    )

    def raise_subject(_commit):
        raise ledger_validate.LedgerError("no subject")

    monkeypatch.setattr(ledger_validate, "_commit_subject", raise_subject)

    task = {
        "id": "task-1",
        "title": "Ship it",
        "status": "done",
        "commit": "abcdef1",
    }

    errors = ledger_validate._validate_task(task, index=0, seen_ids=set(), ledger_path=ledger_path)

    assert any("not found in repository" in error for error in errors)
    assert any("must include non-ledger changes" in error for error in errors)


def test_validate_task_allows_non_agents_files(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"

    monkeypatch.setattr(ledger_validate, "_commit_files", lambda commit: ["src/app.py"])
    monkeypatch.setattr(ledger_validate, "_commit_subject", lambda commit: "feat: update")

    task = {
        "id": "task-1",
        "title": "Ship it",
        "status": "done",
        "commit": "abcdef1",
    }

    errors = ledger_validate._validate_task(task, index=0, seen_ids=set(), ledger_path=ledger_path)

    assert errors == []


def test_find_ledgers_respects_explicit_paths(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)

    ledgers = ledger_validate.find_ledgers([str(tmp_path / "one.yml"), str(tmp_path / "two.yml")])

    assert ledgers == [tmp_path / "one.yml", tmp_path / "two.yml"]


def test_find_ledgers_returns_empty_when_missing(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)

    assert ledger_validate.find_ledgers([]) == []


def test_main_reports_validated_ledgers(tmp_path: Path, monkeypatch, capsys) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"
    ledger_path.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "issue": 1,
                "base": "main",
                "branch": "feature",
                "tasks": [
                    {"id": "task-1", "title": "Ok", "status": "todo"},
                ],
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(ledger_validate, "find_ledgers", lambda paths: [ledger_path])

    exit_code = ledger_validate.main([])

    assert exit_code == 0
    assert f"Validated {ledger_path}" in capsys.readouterr().out


def test_main_skips_prefetch_when_missing_commits_allowed(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"
    ledger_path.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "issue": 1,
                "base": "main",
                "branch": "feature",
                "tasks": [
                    {
                        "id": "task-1",
                        "title": "Done",
                        "status": "done",
                        "commit": "abcdef1",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setenv("LEDGER_VALIDATE_ALLOW_SHALLOW", "1")
    monkeypatch.setattr(ledger_validate, "find_ledgers", lambda paths: [ledger_path])
    monkeypatch.setattr(
        ledger_validate,
        "_prefetch_commits",
        lambda ledgers: pytest.fail("prefetch should not run in allowed-missing mode"),
    )

    def raise_commit_files(_commit):
        raise ledger_validate.LedgerError("missing")

    monkeypatch.setattr(ledger_validate, "_commit_files", raise_commit_files)

    exit_code = ledger_validate.main([])

    assert exit_code == 0
    assert f"Validated {ledger_path}" in capsys.readouterr().out


def test_main_prefetches_when_missing_commits_are_strict(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"
    ledger_path.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "issue": 1,
                "base": "main",
                "branch": "feature",
                "tasks": [
                    {"id": "task-1", "title": "Ok", "status": "todo"},
                ],
            }
        ),
        encoding="utf-8",
    )

    prefetch_calls: list[list[Path]] = []

    monkeypatch.setenv("LEDGER_VALIDATE_STRICT", "1")
    monkeypatch.setattr(ledger_validate, "find_ledgers", lambda paths: [ledger_path])
    monkeypatch.setattr(
        ledger_validate,
        "_prefetch_commits",
        lambda ledgers: prefetch_calls.append(list(ledgers)),
    )

    assert ledger_validate.main([]) == 0
    assert prefetch_calls == [[ledger_path]]


def test_main_reports_no_ledgers(tmp_path: Path, monkeypatch, capsys) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    monkeypatch.setattr(ledger_validate, "find_ledgers", lambda paths: [])

    exit_code = ledger_validate.main([])

    assert exit_code == 0
    assert "No ledger files found." in capsys.readouterr().out


@pytest.mark.parametrize("discover", [False, True], ids=["explicit-paths", "gate-discovery"])
def test_cli_prints_errors_to_stderr_in_ledger_order(tmp_path: Path, discover: bool) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    source_scripts = Path(__file__).resolve().parents[2] / "scripts"
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    for name in ("ledger_validate.py", "belt_ledger_completion.py"):
        shutil.copyfile(source_scripts / name, scripts_dir / name)

    ledger_dir = tmp_path / ".agents"
    ledger_dir.mkdir()
    first_ledger = ledger_dir / "issue-3-ledger.yml"
    first_ledger.write_text(
        "version: 0\nissue: invalid\nbase: main\nbranch: feature\ntasks: []\n",
        encoding="utf-8",
    )
    valid_ledger = ledger_dir / "issue-2-ledger.yml"
    valid_ledger.write_text(
        "version: 1\nissue: 2\nbase: main\nbranch: feature\n"
        "tasks: [{id: task-1, title: Check ledger, status: todo}]\n",
        encoding="utf-8",
    )
    second_ledger = ledger_dir / "issue-1-ledger.yml"
    second_ledger.write_text("[]\n", encoding="utf-8")

    # Explicit paths retain their first occurrence. Gate discovers paths in sorted order.
    explicit_paths = [first_ledger, valid_ledger, second_ledger, first_ledger]
    paths = [] if discover else [str(path) for path in explicit_paths]
    result = subprocess.run(
        [sys.executable, "scripts/ledger_validate.py", *paths],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 1
    assert result.stdout == ""
    first_errors = (
        f"{first_ledger}: version must be 1\n"
        f"{first_ledger}: issue must be an integer\n"
        f"{first_ledger}: tasks must be a non-empty list\n"
    )
    second_errors = f"{second_ledger}: top-level document must be a mapping\n"
    assert result.stderr == (
        second_errors + first_errors if discover else first_errors + second_errors
    )


def test_main_json_output_includes_errors(tmp_path: Path, monkeypatch, capsys) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"
    ledger_path.write_text(
        yaml.safe_dump(
            {
                "version": 2,
                "issue": 10,
                "base": "main",
                "branch": "feature/ledger",
                "tasks": [
                    {
                        "id": "task-1",
                        "title": "Example",
                        "status": "todo",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(ledger_validate, "find_ledgers", lambda paths: [ledger_path])

    exit_code = ledger_validate.main(["--json"])
    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 1
    assert str(ledger_path) in payload
    assert any("version must be 1" in msg for msg in payload[str(ledger_path)])


def test_bulk_check_commits_identifies_known(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)

    def fake_run(args, input=None, capture_output=False, text=False, timeout=None, check=False):
        result = subprocess.CompletedProcess(args, 0)
        result.stdout = "abc1234 commit 100\ndeadbeef missing\n"
        result.stderr = ""
        return result

    monkeypatch.setattr(ledger_validate.subprocess, "run", fake_run)

    results = ledger_validate._bulk_check_commits(["abc1234", "deadbeef"])
    assert results["abc1234"] is True
    assert results["deadbeef"] is False


def test_bulk_check_commits_handles_abbreviated_shas(tmp_path: Path, monkeypatch) -> None:
    """Verify bulk check uses original SHA as key when git expands abbreviations."""
    ledger_validate = _load_module(monkeypatch, tmp_path)

    def fake_run(args, input=None, capture_output=False, text=False, timeout=None, check=False):
        # Simulate git cat-file expanding short SHA to full SHA in output
        result = subprocess.CompletedProcess(args, 0)
        result.stdout = "abc1234567890abcdef1234567890abcdef1234 commit 100\ndeadbeef1234567890abcdef1234567890abcdef missing\n"
        result.stderr = ""
        return result

    monkeypatch.setattr(ledger_validate.subprocess, "run", fake_run)

    # Input has short SHAs
    results = ledger_validate._bulk_check_commits(["abc1234", "deadbeef"])
    # Keys should be the original short SHAs, not expanded ones
    assert results["abc1234"] is True
    assert results["deadbeef"] is False
    # Expanded SHAs should NOT be in the dict
    assert "abc1234567890abcdef1234567890abcdef1234" not in results


def test_prefetch_commits_deduplicates(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)

    # Create two ledger files sharing the same commit SHA.
    agents_dir = tmp_path / ".agents"
    agents_dir.mkdir()
    for i in (1, 2):
        (agents_dir / f"issue-{i}-ledger.yml").write_text(
            yaml.safe_dump(
                {
                    "version": 1,
                    "issue": i,
                    "base": "main",
                    "branch": f"b{i}",
                    "tasks": [{"id": "t1", "title": "T", "status": "done", "commit": "abc1234"}],
                }
            ),
            encoding="utf-8",
        )

    fetch_calls: list[str] = []

    def fake_bulk_check(shas):
        return dict.fromkeys(shas, False)

    def fake_fetch(sha):
        fetch_calls.append(sha)
        return False

    monkeypatch.setattr(ledger_validate, "_bulk_check_commits", fake_bulk_check)
    monkeypatch.setattr(ledger_validate, "_fetch_commit", fake_fetch)

    ledgers = sorted(agents_dir.glob("issue-*-ledger.yml"))
    ledger_validate._prefetch_commits(ledgers)

    # Even though two ledger files reference the same commit, it should only
    # be fetched once.
    assert fetch_calls == ["abc1234"]


def test_commit_files_cache_avoids_repeat_calls(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    call_count = {"n": 0}

    def fake_check_output(args, text=True):
        call_count["n"] += 1
        return "file.txt\n"

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", fake_check_output)

    assert ledger_validate._commit_files("abc1234") == ["file.txt"]
    assert ledger_validate._commit_files("abc1234") == ["file.txt"]
    assert call_count["n"] == 1  # second call served from cache


def test_commit_exists_locally(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)

    def fake_check_output(args, text=True, stderr=None):
        return "commit\n"

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", fake_check_output)
    assert ledger_validate._commit_exists_locally("abc1234") is True

    def fake_fail(args, text=True, stderr=None):
        raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", fake_fail)
    assert ledger_validate._commit_exists_locally("deadbeef") is False


def test_git_cat_file_type_returns_type(tmp_path: Path, monkeypatch) -> None:
    """Test raw git operation _git_cat_file_type."""
    ledger_validate = _load_module(monkeypatch, tmp_path)

    def fake_check_output(args, text=True, stderr=None):
        return "commit\n"

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", fake_check_output)
    assert ledger_validate._git_cat_file_type("abc1234") == "commit"


def test_git_cat_file_type_returns_none_on_error(tmp_path: Path, monkeypatch) -> None:
    """Test raw git operation _git_cat_file_type returns None on error."""
    ledger_validate = _load_module(monkeypatch, tmp_path)

    def fake_fail(args, text=True, stderr=None):
        raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", fake_fail)
    assert ledger_validate._git_cat_file_type("deadbeef") is None


def test_git_cat_file_batch_check_returns_lines(tmp_path: Path, monkeypatch) -> None:
    """Test raw git operation _git_cat_file_batch_check."""
    ledger_validate = _load_module(monkeypatch, tmp_path)

    def fake_run(args, input=None, capture_output=False, text=False, timeout=None, check=False):
        result = subprocess.CompletedProcess(args, 0)
        result.stdout = "abc1234 commit\ndeadbeef missing\n"
        result.stderr = ""
        return result

    monkeypatch.setattr(ledger_validate.subprocess, "run", fake_run)
    lines = ledger_validate._git_cat_file_batch_check(["abc1234", "deadbeef"])
    assert lines == ["abc1234 commit", "deadbeef missing"]


def test_git_cat_file_batch_check_returns_none_on_error(tmp_path: Path, monkeypatch) -> None:
    """Test raw git operation _git_cat_file_batch_check returns None on error."""
    ledger_validate = _load_module(monkeypatch, tmp_path)

    def fake_fail(args, input=None, capture_output=False, text=False, timeout=None, check=False):
        raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(ledger_validate.subprocess, "run", fake_fail)
    assert ledger_validate._git_cat_file_batch_check(["abc1234"]) is None


def test_git_show_files_returns_files(tmp_path: Path, monkeypatch) -> None:
    """Test raw git operation _git_show_files."""
    ledger_validate = _load_module(monkeypatch, tmp_path)

    def fake_check_output(args, text=True):
        return "file1.txt\nfile2.txt\n"

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", fake_check_output)
    assert ledger_validate._git_show_files("abc1234") == ["file1.txt", "file2.txt"]


def test_git_show_files_raises_on_error(tmp_path: Path, monkeypatch) -> None:
    """Test raw git operation _git_show_files raises LedgerError on error."""
    ledger_validate = _load_module(monkeypatch, tmp_path)

    def fake_fail(args, text=True):
        raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", fake_fail)
    with pytest.raises(ledger_validate.LedgerError, match="unknown commit deadbeef"):
        ledger_validate._git_show_files("deadbeef")


def test_git_show_subject_returns_subject(tmp_path: Path, monkeypatch) -> None:
    """Test raw git operation _git_show_subject."""
    ledger_validate = _load_module(monkeypatch, tmp_path)

    def fake_check_output(args, text=True):
        return "fix: subject\n"

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", fake_check_output)
    assert ledger_validate._git_show_subject("abc1234") == "fix: subject"


def test_git_show_subject_raises_on_error(tmp_path: Path, monkeypatch) -> None:
    """Test raw git operation _git_show_subject raises LedgerError on error."""
    ledger_validate = _load_module(monkeypatch, tmp_path)

    def fake_fail(args, text=True):
        raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", fake_fail)
    with pytest.raises(ledger_validate.LedgerError, match="unknown commit deadbeef"):
        ledger_validate._git_show_subject("deadbeef")


def test_commit_files_cache_hit_returns_cached(tmp_path: Path, monkeypatch) -> None:
    """Test _commit_files returns cached result on cache hit."""
    ledger_validate = _load_module(monkeypatch, tmp_path)
    call_count = {"n": 0}

    def fake_check_output(args, text=True):
        call_count["n"] += 1
        return "file.txt\n"

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", fake_check_output)

    # First call populates cache
    assert ledger_validate._commit_files("abc1234") == ["file.txt"]
    assert call_count["n"] == 1

    # Second call should use cache
    assert ledger_validate._commit_files("abc1234") == ["file.txt"]
    assert call_count["n"] == 1  # No additional call


def test_commit_files_cache_miss_fetches_commit(tmp_path: Path, monkeypatch) -> None:
    """Test _commit_files fetches commit on cache miss."""
    ledger_validate = _load_module(monkeypatch, tmp_path)
    call_count = {"n": 0}

    def fake_check_output(args, text=True):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise subprocess.CalledProcessError(1, args)
        return "file.txt\n"

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", fake_check_output)
    monkeypatch.setattr(ledger_validate, "_fetch_commit", lambda commit: True)

    # First call fails, fetches, then succeeds
    assert ledger_validate._commit_files("abc1234") == ["file.txt"]
    assert call_count["n"] == 2  # First fail, then success after fetch


def test_commit_subject_cache_hit_returns_cached(tmp_path: Path, monkeypatch) -> None:
    """Test _commit_subject returns cached result on cache hit."""
    ledger_validate = _load_module(monkeypatch, tmp_path)
    call_count = {"n": 0}

    def fake_check_output(args, text=True):
        call_count["n"] += 1
        return "fix: subject\n"

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", fake_check_output)

    # First call populates cache
    assert ledger_validate._commit_subject("abc1234") == "fix: subject"
    assert call_count["n"] == 1

    # Second call should use cache
    assert ledger_validate._commit_subject("abc1234") == "fix: subject"
    assert call_count["n"] == 1  # No additional call


def test_commit_subject_cache_miss_fetches_commit(tmp_path: Path, monkeypatch) -> None:
    """Test _commit_subject fetches commit on cache miss."""
    ledger_validate = _load_module(monkeypatch, tmp_path)
    call_count = {"n": 0}

    def fake_check_output(args, text=True):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise subprocess.CalledProcessError(1, args)
        return "fix: subject\n"

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", fake_check_output)
    monkeypatch.setattr(ledger_validate, "_fetch_commit", lambda commit: True)

    # First call fails, fetches, then succeeds
    assert ledger_validate._commit_subject("abc1234") == "fix: subject"
    assert call_count["n"] == 2  # First fail, then success after fetch


def test_fetch_commit_cache_hit_returns_cached(tmp_path: Path, monkeypatch) -> None:
    """Test _fetch_commit returns cached result on cache hit."""
    ledger_validate = _load_module(monkeypatch, tmp_path)
    call_count = {"n": 0}

    def fake_check_output(args, text=True, stderr=None):
        call_count["n"] += 1
        return "commit\n"

    def fake_check_call(args, stdout=None, stderr=None):
        call_count["n"] += 1
        return 0

    monkeypatch.setattr(ledger_validate.subprocess, "check_output", fake_check_output)
    monkeypatch.setattr(ledger_validate.subprocess, "check_call", fake_check_call)
    monkeypatch.setattr(ledger_validate, "_pull_request_head_repo_url", lambda: None)

    # First call populates cache
    assert ledger_validate._fetch_commit("abc1234") is True
    first_call_count = call_count["n"]

    # Second call should use cache (no additional subprocess calls)
    assert ledger_validate._fetch_commit("abc1234") is True
    assert call_count["n"] == first_call_count  # No additional calls


def test_fetch_commit_cache_miss_fetches_from_origin(tmp_path: Path, monkeypatch) -> None:
    """Test _fetch_commit fetches from origin on cache miss."""
    ledger_validate = _load_module(monkeypatch, tmp_path)
    calls: list[list[str]] = []

    monkeypatch.setattr(ledger_validate, "_commit_exists_locally", lambda _: False)
    monkeypatch.setattr(ledger_validate, "_pull_request_head_repo_url", lambda: None)

    def fake_check_call(args, stdout=None, stderr=None):
        calls.append(args)
        return 0

    monkeypatch.setattr(ledger_validate.subprocess, "check_call", fake_check_call)

    assert ledger_validate._fetch_commit("abc1234") is True
    # Should have tried to fetch from origin
    assert any("origin" in call and "abc1234" in call for call in calls)


def test_done_task_requires_non_ledger_commit_acceptance(tmp_path: Path, monkeypatch) -> None:
    """Acceptance test: done tasks require a real non-ledger commit."""
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_validate.REPO_ROOT = tmp_path
    ledger_dir = tmp_path / ".agents"
    ledger_dir.mkdir()
    ledger_path = ledger_dir / "issue-1-ledger.yml"

    # Mock commit that only touches ledger files
    monkeypatch.setattr(
        ledger_validate,
        "_commit_files",
        lambda commit: [".agents/issue-1-ledger.yml", ".agents/.ledger-summary.md"],
    )
    monkeypatch.setattr(ledger_validate, "_commit_subject", lambda commit: "fix: update")

    payload = {
        "version": 1,
        "issue": 1,
        "base": "main",
        "branch": "feature/ledger",
        "tasks": [
            {
                "id": "task-1",
                "title": "Ship it",
                "status": "done",
                "commit": "abcdef1",
            }
        ],
    }
    ledger_path.write_text(yaml.safe_dump(payload), encoding="utf-8")

    errors = ledger_validate.validate_ledger(ledger_path)

    # Assert exact error category for ledger-only commits
    expected_error = f"{ledger_path}: tasks[0].commit abcdef1 must include non-ledger changes"
    assert expected_error in errors
    assert len(errors) == 1  # Only this error should be present


def test_done_task_allows_valid_non_ledger_commit_acceptance(tmp_path: Path, monkeypatch) -> None:
    """Acceptance test: done tasks with valid non-ledger commits pass validation."""
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_validate.REPO_ROOT = tmp_path
    ledger_dir = tmp_path / ".agents"
    ledger_dir.mkdir()
    ledger_path = ledger_dir / "issue-1-ledger.yml"

    # Mock commit that touches both ledger and real files
    monkeypatch.setattr(
        ledger_validate,
        "_commit_files",
        lambda commit: [".agents/issue-1-ledger.yml", "src/app.py", ".agents/.ledger-summary.md"],
    )
    monkeypatch.setattr(
        ledger_validate, "_commit_subject", lambda commit: "feat: implement feature"
    )

    payload = {
        "version": 1,
        "issue": 1,
        "base": "main",
        "branch": "feature/ledger",
        "tasks": [
            {
                "id": "task-1",
                "title": "Ship it",
                "status": "done",
                "commit": "abcdef1",
            }
        ],
    }
    ledger_path.write_text(yaml.safe_dump(payload), encoding="utf-8")

    errors = ledger_validate.validate_ledger(ledger_path)

    # Should pass validation - no errors
    assert errors == []


def test_validate_ledger_accepts_retained_task_evidence(tmp_path: Path, monkeypatch) -> None:
    ledger_validate = _load_module(monkeypatch, tmp_path)
    monkeypatch.setattr(ledger_validate, "_commit_files", lambda commit: ["src/app.py"])
    monkeypatch.delenv("LEDGER_VALIDATE_COMPLETION_EVIDENCE", raising=False)
    path = tmp_path / "issue-1-ledger.yml"
    payload = {
        "version": 1,
        "issue": 1,
        "base": "main",
        "branch": "feature/ledger",
        "tasks": [
            {
                "id": "task-1",
                "title": "Ship it",
                "status": "done",
                "commit": "abcdef1",
                "consolidated_from": [
                    {"id": "task-1", "status": "done", "commit": "abcdef1"},
                    {"id": "task-2", "status": "done", "commit": "bcdef12"},
                ],
            },
            {
                "id": "task-3",
                "title": "Verify the delivery",
                "status": "blocked",
                "commit": "",
                "previous_evidence": {"id": "task-3", "status": "deferred"},
            },
        ],
    }
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")

    assert ledger_validate.validate_ledger(path) == []


def test_todo_task_timestamp_rules_fail_deterministically(tmp_path: Path, monkeypatch) -> None:
    """Acceptance test: todo tasks with timestamps fail deterministically."""
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"

    payload = {
        "version": 1,
        "issue": 1,
        "base": "main",
        "branch": "feature",
        "tasks": [
            {
                "id": "task-1",
                "title": "Todo task",
                "status": "todo",
                "started_at": "2024-01-01T00:00:00Z",  # todo should not have started_at
            }
        ],
    }
    ledger_path.write_text(yaml.safe_dump(payload), encoding="utf-8")

    errors = ledger_validate.validate_ledger(ledger_path)

    # Assert exact error category for invalid todo timestamp
    expected_error = "tasks[0].started_at must be null when status is todo"
    assert expected_error in errors
    assert len(errors) == 1  # Only this error should be present


def test_deferred_task_timestamp_rules_fail_deterministically(tmp_path: Path, monkeypatch) -> None:
    """Acceptance test: deferred tasks with timestamps fail deterministically."""
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"

    payload = {
        "version": 1,
        "issue": 1,
        "base": "main",
        "branch": "feature",
        "tasks": [
            {
                "id": "task-1",
                "title": "Deferred task",
                "status": "deferred",
                "started_at": "2024-01-01T00:00:00Z",  # deferred should not have started_at
            }
        ],
    }
    ledger_path.write_text(yaml.safe_dump(payload), encoding="utf-8")

    errors = ledger_validate.validate_ledger(ledger_path)

    # Assert exact error category for invalid deferred timestamp
    expected_error = "tasks[0].started_at must be null when status is deferred"
    assert expected_error in errors
    assert len(errors) == 1  # Only this error should be present


def test_done_task_timestamp_rules_fail_deterministically(tmp_path: Path, monkeypatch) -> None:
    """Acceptance test: done tasks with invalid timestamps fail deterministically."""
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_validate.REPO_ROOT = tmp_path
    ledger_dir = tmp_path / ".agents"
    ledger_dir.mkdir()
    ledger_path = ledger_dir / "issue-1-ledger.yml"

    # Mock commit files to avoid missing commit errors
    monkeypatch.setattr(ledger_validate, "_commit_files", lambda commit: ["src/app.py"])
    monkeypatch.setattr(ledger_validate, "_commit_subject", lambda commit: "feat: test")

    payload = {
        "version": 1,
        "issue": 1,
        "base": "main",
        "branch": "feature",
        "tasks": [
            {
                "id": "task-1",
                "title": "Done task",
                "status": "done",
                "commit": "abcdef1",
                "finished_at": "invalid-timestamp",  # Invalid timestamp format
            }
        ],
    }
    ledger_path.write_text(yaml.safe_dump(payload), encoding="utf-8")

    errors = ledger_validate.validate_ledger(ledger_path)

    # Assert exact error category for invalid timestamp
    expected_error = "tasks[0].finished_at must be an ISO-8601 UTC timestamp (YYYY-MM-DDTHH:MM:SSZ)"
    assert expected_error in errors
    assert len(errors) >= 1  # At least this error should be present


def test_validate_ledger_through_fixture_files(tmp_path: Path, monkeypatch) -> None:
    """Acceptance test: exercise validate_ledger through fixture ledger files."""
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_validate.REPO_ROOT = tmp_path

    # Create fixture directory
    fixtures_dir = tmp_path / "fixtures"
    fixtures_dir.mkdir()
    agents_dir = tmp_path / ".agents"
    agents_dir.mkdir()

    # Create fixture ledger file with valid data
    valid_ledger_path = agents_dir / "issue-123-ledger.yml"
    valid_payload = {
        "version": 1,
        "issue": 123,
        "base": "main",
        "branch": "feature/test",
        "tasks": [
            {
                "id": "task-1",
                "title": "Valid task",
                "status": "todo",
            },
            {
                "id": "task-2",
                "title": "Another task",
                "status": "doing",
            },
        ],
    }
    valid_ledger_path.write_text(yaml.safe_dump(valid_payload), encoding="utf-8")

    # Mock commit lookups for deterministic testing
    monkeypatch.setattr(ledger_validate, "_commit_files", lambda commit: ["src/app.py"])
    monkeypatch.setattr(ledger_validate, "_commit_subject", lambda commit: "feat: test")

    # Test validation through the fixture file
    errors = ledger_validate.validate_ledger(valid_ledger_path)
    assert errors == []  # Valid ledger should pass

    # Create another fixture ledger file with invalid data
    invalid_ledger_path = agents_dir / "issue-456-ledger.yml"
    invalid_payload = {
        "version": 1,
        "issue": 456,
        "base": "main",
        "branch": "feature/test",
        "tasks": [
            {
                "id": "task-1",
                "title": "Invalid task",
                "status": "done",
                "commit": "abc1234",  # Will fail if commit lookup fails
            }
        ],
    }
    invalid_ledger_path.write_text(yaml.safe_dump(invalid_payload), encoding="utf-8")

    # Mock commit that only touches ledger files (should fail for done task)
    monkeypatch.setattr(
        ledger_validate, "_commit_files", lambda commit: [".agents/issue-456-ledger.yml"]
    )
    monkeypatch.setattr(ledger_validate, "_commit_subject", lambda commit: "fix: update")

    errors = ledger_validate.validate_ledger(invalid_ledger_path)
    expected_error = (
        f"{invalid_ledger_path}: tasks[0].commit abc1234 must include non-ledger changes"
    )
    assert expected_error in errors


def test_mocked_commit_lookups_deterministic(tmp_path: Path, monkeypatch) -> None:
    """Acceptance test: mock commit file and subject lookups for deterministic,
    network-free tests."""
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_validate.REPO_ROOT = tmp_path
    ledger_dir = tmp_path / ".agents"
    ledger_dir.mkdir()
    ledger_path = ledger_dir / "issue-1-ledger.yml"

    # Set up deterministic mocks
    def mock_commit_files(commit):
        # Deterministic mapping based on commit hash
        mock_data = {
            "abc1234": [".agents/issue-1-ledger.yml"],  # ledger-only
            "def5678": ["src/app.py", ".agents/issue-1-ledger.yml"],  # has non-ledger
            "abcdef12": [],  # no files - valid SHA
        }
        return mock_data.get(commit, [])  # Default to empty list

    def mock_commit_subject(commit):
        # Deterministic subject mapping
        mock_subjects = {
            "abc1234": "fix: ledger update",
            "def5678": "feat: implement feature",
            "abcdef12": "fix: empty commit",
        }
        return mock_subjects.get(commit, "")

    monkeypatch.setattr(ledger_validate, "_commit_files", mock_commit_files)
    monkeypatch.setattr(ledger_validate, "_commit_subject", mock_commit_subject)

    # Test case 1: ledger-only commit should fail for done task
    payload1 = {
        "version": 1,
        "issue": 1,
        "base": "main",
        "branch": "feature",
        "tasks": [{"id": "task-1", "title": "Task", "status": "done", "commit": "abc1234"}],
    }
    ledger_path.write_text(yaml.safe_dump(payload1), encoding="utf-8")
    errors1 = ledger_validate.validate_ledger(ledger_path)
    assert any("must include non-ledger changes" in error for error in errors1)

    # Test case 2: commit with non-ledger files should pass
    payload2 = {
        "version": 1,
        "issue": 1,
        "base": "main",
        "branch": "feature",
        "tasks": [{"id": "task-2", "title": "Task", "status": "done", "commit": "def5678"}],
    }
    ledger_path.write_text(yaml.safe_dump(payload2), encoding="utf-8")
    errors2 = ledger_validate.validate_ledger(ledger_path)
    assert errors2 == []

    # Test case 3: empty commit files should fail
    payload3 = {
        "version": 1,
        "issue": 1,
        "base": "main",
        "branch": "feature",
        "tasks": [{"id": "task-3", "title": "Task", "status": "done", "commit": "abcdef12"}],
    }
    ledger_path.write_text(yaml.safe_dump(payload3), encoding="utf-8")
    errors3 = ledger_validate.validate_ledger(ledger_path)
    assert any("has no changed files" in error for error in errors3)


def test_exact_error_categories_for_ledger_only_commits(tmp_path: Path, monkeypatch) -> None:
    """Acceptance test: assert exact error categories for ledger-only commits."""
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_validate.REPO_ROOT = tmp_path
    ledger_dir = tmp_path / ".agents"
    ledger_dir.mkdir()
    ledger_path = ledger_dir / "issue-1-ledger.yml"

    # Mock ledger-only commit
    monkeypatch.setattr(
        ledger_validate, "_commit_files", lambda commit: [".agents/issue-1-ledger.yml"]
    )
    monkeypatch.setattr(ledger_validate, "_commit_subject", lambda commit: "fix: update")

    payload = {
        "version": 1,
        "issue": 1,
        "base": "main",
        "branch": "feature",
        "tasks": [
            {
                "id": "task-1",
                "title": "Ledger-only commit",
                "status": "done",
                "commit": "abcdef1",
            }
        ],
    }
    ledger_path.write_text(yaml.safe_dump(payload), encoding="utf-8")

    errors = ledger_validate.validate_ledger(ledger_path)

    # Assert exact error category
    assert len(errors) == 1
    error = errors[0]
    assert "tasks[0].commit abcdef1 must include non-ledger changes" in error
    assert ledger_path.name in error  # Should contain the ledger filename


def test_exact_error_categories_for_invalid_task_timestamps(tmp_path: Path, monkeypatch) -> None:
    """Acceptance test: assert exact error categories for invalid task timestamps."""
    ledger_validate = _load_module(monkeypatch, tmp_path)
    ledger_path = tmp_path / "ledger.yml"
    monkeypatch.setattr(ledger_validate, "_commit_files", lambda commit: ["src/app.py"])
    monkeypatch.setattr(ledger_validate, "_commit_subject", lambda commit: "feat: test")

    # Test invalid timestamp format
    payload = {
        "version": 1,
        "issue": 1,
        "base": "main",
        "branch": "feature",
        "tasks": [
            {
                "id": "task-1",
                "title": "Invalid timestamp",
                "status": "done",
                "commit": "abcdef1",
                "finished_at": "not-a-timestamp",
            }
        ],
    }
    ledger_path.write_text(yaml.safe_dump(payload), encoding="utf-8")

    errors = ledger_validate.validate_ledger(ledger_path)

    # Assert exact error category for invalid timestamp format
    assert len(errors) == 1
    error = errors[0]
    assert "tasks[0].finished_at must be an ISO-8601 UTC timestamp (YYYY-MM-DDTHH:MM:SSZ)" in error

    # Test todo task with started_at (should be null)
    payload["tasks"][0] = {
        "id": "task-1",
        "title": "Todo with timestamp",
        "status": "todo",
        "started_at": "2024-01-01T00:00:00Z",
    }
    ledger_path.write_text(yaml.safe_dump(payload), encoding="utf-8")

    errors = ledger_validate.validate_ledger(ledger_path)

    # Assert exact error category for todo with started_at
    assert len(errors) == 1
    error = errors[0]
    assert "tasks[0].started_at must be null when status is todo" in error

    # Test deferred task with started_at (should be null)
    payload["tasks"][0]["status"] = "deferred"
    ledger_path.write_text(yaml.safe_dump(payload), encoding="utf-8")

    errors = ledger_validate.validate_ledger(ledger_path)

    # Assert exact error category for deferred with started_at
    assert len(errors) == 1
    error = errors[0]
    assert "tasks[0].started_at must be null when status is deferred" in error
