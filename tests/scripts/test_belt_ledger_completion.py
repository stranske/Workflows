"""Regression coverage for belt ledger completion evidence (issue #3391)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from scripts.audit_belt_ledger_completion import (
    audit_ledger_evidence,
    audit_ledgers,
)
from scripts.audit_belt_ledger_completion import (
    main as audit_main,
)
from scripts.belt_ledger_completion import (
    CompletionEvidenceError,
    commit_files,
    commit_has_path,
    completion_errors,
    completion_issues,
    duplicate_artifact_errors,
    format_status_counts,
    resolve_completion_commit,
    task_artifacts,
)


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init")
    _git(tmp_path, "config", "user.name", "Test")
    _git(tmp_path, "config", "user.email", "test@example.com")
    (tmp_path / ".agents").mkdir()
    return tmp_path


def _task(commit: str = "") -> dict[str, object]:
    return {
        "id": "task-01",
        "title": "Create `docs/contracts/schemas/tracked-variable-v1.schema.json`.",
        "status": "done" if commit else "doing",
        "started_at": "2026-09-04T20:08:35Z",
        "finished_at": "2026-09-04T20:08:48Z" if commit else None,
        "commit": commit,
        "notes": [],
    }


def test_ledger_only_commit_is_rejected_with_task_and_commit(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    ledger = repo / ".agents" / "issue-3371-ledger.yml"
    ledger.write_text("version: 1\n", encoding="utf-8")
    commit = _commit(repo, "chore(ledger): start task task-01 for issue #3371")

    errors = completion_errors(_task(), commit, repo_root=repo)

    assert f"task task-01 commit {commit} changes only ledger paths" in errors
    assert any("tracked-variable-v1.schema.json" in error for error in errors)


def test_real_artifact_commit_can_complete(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    ledger = repo / ".agents" / "issue-1-ledger.yml"
    ledger.write_text("version: 1\n", encoding="utf-8")
    _commit(repo, "chore: initialise ledger")
    artifact = repo / "docs" / "contracts" / "schemas" / "tracked-variable-v1.schema.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("{}\n", encoding="utf-8")
    commit = _commit(repo, "feat: add tracked variable schema")

    assert completion_errors(_task(), commit, repo_root=repo) == []


def test_completion_searches_earlier_artifact_commit_after_unrelated_change(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "initial.txt").write_text("initial\n", encoding="utf-8")
    start = _commit(repo, "initial state")
    (repo / "source.py").write_text("VALUE = 1\n", encoding="utf-8")
    artifact_commit = _commit(repo, "create named artifact")
    (repo / "other.py").write_text("OTHER = 1\n", encoding="utf-8")
    end = _commit(repo, "unrelated later change")
    task = _task()
    task["title"] = "Create `source.py`."

    assert resolve_completion_commit(task, start, end, repo_root=repo) == (artifact_commit, [])


def test_deleted_changed_artifact_cannot_borrow_unchanged_basename(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "sub").mkdir()
    (repo / "source.py").write_text("ROOT = 1\n", encoding="utf-8")
    (repo / "sub" / "source.py").write_text("NESTED = 1\n", encoding="utf-8")
    _commit(repo, "initial matching basenames")
    (repo / "sub" / "source.py").unlink()
    deleted = _commit(repo, "delete only the changed matching artifact")
    task = _task()
    task["title"] = "Update `source.py`."

    assert completion_errors(task, deleted, repo_root=repo) == [
        f"task task-01 commit {deleted} is missing named artifact(s): source.py"
    ]


def test_commit_files_reports_unverifiable_distinctly(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    ledger = repo / ".agents" / "issue-1-ledger.yml"
    unreachable = "a" * 40
    payload = {
        "version": 1,
        "issue": 1,
        "base": "main",
        "branch": "codex/issue-1",
        "tasks": [_task(unreachable)],
    }
    ledger.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    errors = completion_errors(_task(), unreachable, repo_root=repo)
    findings, unverifiable = audit_ledger_evidence(repo)

    assert len(errors) == 1
    assert "UNVERIFIABLE" in errors[0]
    assert "not evidence of a false completion" in errors[0]
    assert findings == []
    assert len(unverifiable) == 1


def test_commit_files_fails_loud_when_reachable_commit_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    source = repo / "source.py"
    source.write_text("VALUE = 1\n", encoding="utf-8")
    commit = _commit(repo, "feat: add source")

    def fail_git_show(*args: object, **kwargs: object) -> bytes:
        raise subprocess.CalledProcessError(128, args[0])

    monkeypatch.setattr(subprocess, "check_output", fail_git_show)

    with pytest.raises(CompletionEvidenceError, match="could not be inspected") as exc_info:
        commit_files(commit, repo_root=repo)
    assert type(exc_info.value) is CompletionEvidenceError


def test_audit_cli_fails_for_non_repository_root(tmp_path: Path) -> None:
    (tmp_path / ".agents").mkdir()
    ledger = tmp_path / ".agents" / "issue-1-ledger.yml"
    ledger.write_text(
        yaml.safe_dump({"tasks": [_task("a" * 40)]}, sort_keys=False),
        encoding="utf-8",
    )

    with pytest.raises(CompletionEvidenceError, match="not a Git repository"):
        audit_main(["--root", str(tmp_path)])


def test_commit_has_path_fails_loud_when_recursive_tree_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    source = repo / "source.py"
    source.write_text("VALUE = 1\n", encoding="utf-8")
    commit = _commit(repo, "feat: add source")

    def fail_ls_tree(*args: object, **kwargs: object) -> bytes:
        raise subprocess.CalledProcessError(128, args[0])

    monkeypatch.setattr(subprocess, "check_output", fail_ls_tree)

    with pytest.raises(CompletionEvidenceError, match="while searching for missing.py"):
        commit_has_path(commit, "missing.py", repo_root=repo)


def test_task_artifacts_bare_filename_matches_nested_path(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    nested = repo / "sub" / "dir" / "foo.js"
    nested.parent.mkdir(parents=True)
    nested.write_text("export const value = 1;\n", encoding="utf-8")
    commit = _commit(repo, "feat: add nested JavaScript artifact")
    task = _task(commit)
    task["title"] = "Create `foo.js`."

    assert task_artifacts(task) == ["foo.js"]
    assert completion_errors(task, commit, repo_root=repo) == []


def test_task_artifacts_bare_non_ascii_filename_matches_nested_path(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    nested = repo / "src" / "caf\u00e9.js"
    nested.parent.mkdir()
    nested.write_text("export const value = 1;\n", encoding="utf-8")
    commit = _commit(repo, "feat: add non-ASCII JavaScript artifact")
    task = _task(commit)
    task["title"] = "Create `caf\u00e9.js`."

    assert completion_errors(task, commit, repo_root=repo) == []


def test_explicit_root_artifact_does_not_match_nested_basename(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    nested = repo / "examples" / "pyproject.toml"
    nested.parent.mkdir()
    nested.write_text("[build-system]\n", encoding="utf-8")
    commit = _commit(repo, "feat: add example project")
    task = _task(commit)
    task["title"] = "Create `./pyproject.toml`."

    assert task_artifacts(task) == ["./pyproject.toml"]
    assert completion_errors(task, commit, repo_root=repo) == [
        f"task task-01 commit {commit} is missing named artifact(s): ./pyproject.toml"
    ]


def test_audit_cli_reports_all_unverifiable_as_skipped_success(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path)
    ledger = repo / ".agents" / "issue-1-ledger.yml"
    payload = {
        "version": 1,
        "issue": 1,
        "tasks": [_task("a" * 40)],
    }
    ledger.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    assert audit_main(["--root", str(repo)]) == 0
    output = capsys.readouterr().out
    assert "No invalid belt completion evidence found." in output
    assert "1 completion commit(s) unverifiable (skipped, not findings)." in output


def test_audit_cli_keeps_actionable_findings_nonzero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path)
    ledger = repo / ".agents" / "issue-1-ledger.yml"
    ledger.write_text("version: 1\n", encoding="utf-8")
    commit = _commit(repo, "chore: ledger only")
    ledger.write_text(
        yaml.safe_dump(
            {"version": 1, "issue": 1, "tasks": [_task(commit)]},
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    assert audit_main(["--root", str(repo)]) == 1
    assert "changes only ledger paths" in capsys.readouterr().out


def test_artifact_present_now_but_absent_at_commit_is_blocked(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    source = repo / "src" / "placeholder.py"
    source.parent.mkdir()
    source.write_text("VALUE = 1\n", encoding="utf-8")
    commit = _commit(repo, "feat: unrelated implementation")
    artifact = repo / "docs" / "contracts" / "schemas" / "tracked-variable-v1.schema.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("{}\n", encoding="utf-8")

    errors = completion_errors(_task(), commit, repo_root=repo)

    assert errors == [
        f"task task-01 commit {commit} is missing named artifact(s): "
        "docs/contracts/schemas/tracked-variable-v1.schema.json"
    ]


def test_duplicate_done_artifact_absence_is_fatal(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    source = repo / "src.py"
    source.write_text("VALUE = 1\n", encoding="utf-8")
    commit = _commit(repo, "feat: unrelated implementation")
    first = _task(commit)
    second = _task()
    second["id"] = "task-02"
    second["status"] = "todo"

    errors = duplicate_artifact_errors([first, second], repo_root=repo)

    assert len(errors) == 1
    assert "task-01, task-02" in errors[0]
    assert "done task task-01 lacks it" in errors[0]


def test_duplicate_artifact_scope_ignores_historical_done_task(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    source = repo / "src.py"
    source.write_text("VALUE = 1\n", encoding="utf-8")
    commit = _commit(repo, "feat: unrelated implementation")
    historical = _task(commit)
    current = _task()
    current["id"] = "task-02"
    current["status"] = "blocked"

    errors = duplicate_artifact_errors(
        [historical, current], repo_root=repo, target_task_id="task-02"
    )

    assert errors == []


def test_root_level_artifact_paths_are_detected() -> None:
    task = {"title": "Update `pyproject.toml` for packaging."}
    assert task_artifacts(task) == ["pyproject.toml"]


def test_resolve_completion_commit_defers_until_agent_lands(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    ledger = repo / ".agents" / "issue-1-ledger.yml"
    ledger.write_text("version: 1\n", encoding="utf-8")
    start = _commit(repo, "chore(ledger): start task task-01 for issue #1")
    task = _task()
    task["status"] = "doing"
    task["commit"] = ""

    assert resolve_completion_commit(task, start, start, repo_root=repo) == (None, [])

    artifact = repo / "docs" / "contracts" / "schemas" / "tracked-variable-v1.schema.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("{}\n", encoding="utf-8")
    end = _commit(repo, "feat: add tracked variable schema")

    commit, blockers = resolve_completion_commit(task, start, end, repo_root=repo)
    assert blockers == []
    assert commit == end


def test_counts_always_include_all_four_states() -> None:
    assert format_status_counts([{"status": "done"}]) == (
        "Belt task counts: todo=0 in_progress=0 done=1 blocked=0"
    )


def test_read_only_audit_reports_issue_3371_task_01(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    ledger = repo / ".agents" / "issue-3371-ledger.yml"
    ledger.write_text("version: 1\n", encoding="utf-8")
    commit = _commit(repo, "chore(ledger): start task task-01 for issue #3371")
    payload = {
        "version": 1,
        "issue": 3371,
        "base": "main",
        "branch": "codex/issue-3371",
        "tasks": [_task(commit)],
    }
    ledger.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    before = ledger.read_bytes()

    findings = audit_ledgers(repo)

    assert any("issue-3371-ledger.yml task task-01" in finding for finding in findings)
    assert ledger.read_bytes() == before


@pytest.mark.parametrize("title", ["Update `source.py`.", "Update `./source.py`."])
def test_preexisting_unchanged_artifact_cannot_complete(tmp_path: Path, title: str) -> None:
    repo = _repo(tmp_path)
    (repo / "source.py").write_text("VALUE = 1\n")
    _commit(repo, "initial artifact")
    (repo / "other.py").write_text("OTHER = 1\n")
    unrelated = _commit(repo, "unrelated substantive change")
    task = _task()
    task["title"] = title
    assert any(
        "missing named artifact" in error
        for error in completion_errors(task, unrelated, repo_root=repo)
    )
    (repo / "source.py").write_text("VALUE = 2\n")
    changed = _commit(repo, "update artifact")
    assert completion_errors(task, changed, repo_root=repo) == []


def test_task_artifacts_skips_non_path_tokens() -> None:
    title = (
        "Touch `http://evil/a.py`, `stranske/Foo.py`, `--flag.py`, `pkg::sym.py`, `schema/v1`, "
        "`no-extension`, `../escape.py`, and ` spaced path.py`."
    )
    assert task_artifacts({"title": title}) == []


def test_completion_issues_invalid_commit_is_a_finding_not_unverifiable():
    issues = completion_issues({"id": "task-99"}, "not-a-sha", repo_root=".")
    assert len(issues) == 1
    assert issues[0].kind == "finding"
    assert "invalid commit" in issues[0].message


def test_resolve_completion_commit_rejects_invalid_head(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    commit, blockers = resolve_completion_commit(_task(), None, "bad-head", repo_root=repo)
    assert commit is None
    assert blockers and "invalid head" in blockers[0]


def test_commits_after_invalid_shas_returns_empty(tmp_path: Path) -> None:
    from scripts.belt_ledger_completion import _commits_after

    repo = _repo(tmp_path)
    assert _commits_after("short", "also-bad", repo_root=repo) == []


def test_duplicate_artifact_errors_skips_non_dict_tasks() -> None:
    tasks = [
        "not-a-task",
        {"title": "Edit `artifact.py`.", "status": "todo", "id": "open"},
        {"title": "Edit `artifact.py`.", "status": "blocked", "id": "blocked"},
    ]
    assert duplicate_artifact_errors(tasks) == []


def test_task_artifacts_deduplicates_explicitly_rooted_paths() -> None:
    title = "Create `./artifact.py` and touch `./artifact.py` again."
    assert task_artifacts({"title": title}) == ["./artifact.py"]


def test_commit_has_path_finds_nested_basename_via_ls_tree(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    nested = repo / "pkg" / "artifact.py"
    nested.parent.mkdir(parents=True)
    nested.write_text("VALUE = 1\n", encoding="utf-8")
    commit = _commit(repo, "feat: nested artifact")
    assert commit_has_path(commit, "artifact.py", repo_root=repo) is True


def test_commits_after_returns_empty_when_rev_list_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import belt_ledger_completion as completion

    repo = _repo(tmp_path)
    (repo / "seed.txt").write_text("seed\n", encoding="utf-8")
    start = _commit(repo, "start")
    (repo / "seed.txt").write_text("seed v2\n", encoding="utf-8")
    end = _commit(repo, "end")

    def fail_rev_list(*args: object, **kwargs: object) -> bytes:
        raise subprocess.CalledProcessError(128, args[0])

    monkeypatch.setattr(completion.subprocess, "check_output", fail_rev_list)
    assert completion._commits_after(start, end, repo_root=repo) == []


def test_resolve_completion_commit_prefers_older_substantive_blockers_over_ledger_only_latest(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    ledger = repo / ".agents" / "issue-1-ledger.yml"
    ledger.write_text("version: 1\n", encoding="utf-8")
    start = _commit(repo, "chore(ledger): start")
    (repo / "source.py").write_text("VALUE = 1\n", encoding="utf-8")
    good = _commit(repo, "feat: add named artifact")
    ledger.write_text("version: 2\n", encoding="utf-8")
    ledger_only = _commit(repo, "chore(ledger): bookkeeping only")
    task = _task()
    task["title"] = "Update `source.py`."

    commit, blockers = resolve_completion_commit(task, start, ledger_only, repo_root=repo)
    assert commit == good
    assert blockers == []


def test_resolve_completion_commit_returns_latest_real_blockers(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    ledger = repo / ".agents" / "issue-1-ledger.yml"
    ledger.write_text("version: 1\n", encoding="utf-8")
    start = _commit(repo, "ledger only start")
    (repo / "other.py").write_text("OTHER = 1\n", encoding="utf-8")
    end = _commit(repo, "unrelated substantive change")
    task = _task()
    task["title"] = "Update `source.py`."

    commit, blockers = resolve_completion_commit(task, start, end, repo_root=repo)
    assert commit == end
    assert blockers and "missing named artifact" in blockers[0]


def test_resolve_completion_commit_keeps_newest_real_blocker_when_older_also_fails(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    ledger = repo / ".agents" / "issue-1-ledger.yml"
    ledger.write_text("version: 1\n", encoding="utf-8")
    start = _commit(repo, "ledger start")
    (repo / "noise-a.py").write_text("A = 1\n", encoding="utf-8")
    _commit(repo, "missing artifact on older substantive commit")
    (repo / "noise-b.py").write_text("B = 1\n", encoding="utf-8")
    newer = _commit(repo, "missing artifact on newest substantive commit")
    task = _task()
    task["title"] = "Update `source.py`."

    commit, blockers = resolve_completion_commit(task, start, newer, repo_root=repo)
    assert commit == newer
    assert blockers and "missing named artifact" in blockers[0]


def test_resolve_completion_commit_defers_when_only_ledger_path_blockers_remain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start = "a" * 40
    middle = "b" * 40
    end = "c" * 40
    task = _task()
    ledger_only = [f"task {task['id']} commit {middle} changes only ledger paths"]

    def fake_errors(
        probe_task: dict[str, Any], commit: str, *, repo_root: Path | str = "."
    ) -> list[str]:
        if commit in {middle, end}:
            return list(ledger_only)
        return ["unexpected commit in fixture"]

    import scripts.belt_ledger_completion as completion

    monkeypatch.setattr(completion, "_commits_after", lambda *_a, **_k: [middle, end])
    monkeypatch.setattr(
        completion,
        "commit_files",
        lambda *_a, **_k: ["source.py"],
    )
    monkeypatch.setattr(completion, "completion_errors", fake_errors)

    assert resolve_completion_commit(task, start, end, repo_root=".") == (None, [])


def test_resolve_completion_commit_without_start_defers_pure_ledger_head(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    ledger = repo / ".agents" / "issue-1-ledger.yml"
    ledger.write_text("version: 1\n", encoding="utf-8")
    end = _commit(repo, "chore(ledger): ledger-only head with no start sha")
    task = _task()
    task["status"] = "doing"
    task["title"] = "Continue ledger bookkeeping without naming an artifact."

    assert resolve_completion_commit(task, None, end, repo_root=repo) == (None, [])


def test_resolve_completion_commit_without_start_returns_head_and_blockers(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    ledger = repo / ".agents" / "issue-1-ledger.yml"
    ledger.write_text("version: 1\n", encoding="utf-8")
    end = _commit(repo, "chore(ledger): start")
    task = _task()
    task["status"] = "doing"

    commit, blockers = resolve_completion_commit(task, None, end, repo_root=repo)
    assert commit == end
    assert blockers and any("missing named artifact" in item for item in blockers)


def test_duplicate_artifact_errors_flags_done_task_with_missing_path_at_commit(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    done = _task("")
    done["status"] = "done"
    done["title"] = "Edit `shared.py`."
    peer = _task()
    peer["id"] = "task-02"
    peer["title"] = "Edit `shared.py`."

    errors = duplicate_artifact_errors([done, peer], repo_root=repo)

    assert len(errors) == 1
    assert "done task task-01 lacks it" in errors[0]
    assert "commit <empty>" in errors[0]


def test_duplicate_artifact_errors_flags_done_task_when_path_absent_at_commit(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    (repo / "noise.py").write_text("noise\n", encoding="utf-8")
    commit = _commit(repo, "unrelated change without shared.py")
    done = _task(commit)
    done["title"] = "Edit `shared.py`."
    peer = _task()
    peer["id"] = "task-02"
    peer["title"] = "Edit `shared.py`."

    errors = duplicate_artifact_errors([done, peer], repo_root=repo)

    assert len(errors) == 1
    assert commit in errors[0]
    assert "lacks it at commit" in errors[0]


def test_duplicate_artifact_errors_skip_when_done_task_has_artifact_at_commit(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path)
    shared = repo / "shared.py"
    shared.write_text("VALUE = 1\n", encoding="utf-8")
    commit = _commit(repo, "feat: add shared artifact")
    done = _task(commit)
    done["status"] = "done"
    done["title"] = "Edit `shared.py`."
    peer = _task()
    peer["id"] = "task-02"
    peer["title"] = "Edit `shared.py`."

    assert duplicate_artifact_errors([done, peer], repo_root=repo) == []


def test_duplicate_artifact_errors_ignore_single_claims_and_scoped_targets(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    only = _task("a" * 40)
    only["title"] = "Edit `solo.py`."
    assert duplicate_artifact_errors([only], repo_root=repo) == []

    done = _task("b" * 40)
    done["title"] = "Edit `shared.py`."
    open_task = _task()
    open_task["id"] = "task-open"
    open_task["title"] = "Edit `shared.py`."
    assert (
        duplicate_artifact_errors(
            [done, open_task],
            repo_root=repo,
            target_task_id="task-missing",
        )
        == []
    )
