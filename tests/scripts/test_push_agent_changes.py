"""push_agent_changes.py against a real bare remote that refuses workflow files (#6138)."""

from __future__ import annotations

import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest
from scripts import push_agent_changes as pac
from scripts.runner_lib import record_completion, should_dispatch

# Mirrors GitHub's refusal for a GitHub App without the `workflows` permission, and counts each
# refused push so the test can tell one refusal from three retries.
PRE_RECEIVE = """#!/bin/sh
zero=0000000000000000000000000000000000000000
while read old new ref; do
  if [ "$old" = "$zero" ]; then range="$new"; else range="$old..$new"; fi
  files=$(git log --format= --name-only "$range" | grep '^\\.github/workflows/' | sort -u)
  if [ -n "$files" ]; then
    echo refused >> "$GIT_DIR/refusals.log"
    first=$(echo "$files" | head -n 1)
    echo "refusing to allow a GitHub App to create or update workflow \\`$first\\` \
without \\`workflows\\` permission" >&2
    exit 1
  fi
done
exit 0
"""


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def agent_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GIT_AUTHOR_NAME", "agent")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "agent@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "agent")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "agent@example.com")
    remote = tmp_path / "remote.git"
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "feature", str(remote)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "feature", str(work)], check=True)
    (work / ".github/workflows").mkdir(parents=True)
    (work / "src").mkdir()
    (work / ".github/workflows/ci.yml").write_text("name: CI\n", encoding="utf-8")
    (work / "src/app.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "base")
    _git(work, "push", "-q", str(remote), "HEAD:refs/heads/feature")
    base = _git(work, "rev-parse", "HEAD")

    hook = remote / "hooks/pre-receive"
    hook.write_text(PRE_RECEIVE, encoding="utf-8")
    hook.chmod(hook.stat().st_mode | stat.S_IEXEC)

    # The agent's finished work: a source fix plus workflow edits GitHub will refuse, including a
    # non-YAML file in the workflows directory.
    (work / "src/app.py").write_text("VALUE = 2\n", encoding="utf-8")
    (work / "src/new_module.py").write_text("NEW = True\n", encoding="utf-8")
    (work / ".github/workflows/ci.yml").write_text("name: CI\non: push\n", encoding="utf-8")
    (work / ".github/workflows/autofix-versions.env").write_text("RUFF=0.9\n", encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "Agent update for PR #7")

    output = tmp_path / "github_output"
    output.write_text("", encoding="utf-8")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.chdir(work)
    return {
        "remote": remote,
        "work": work,
        "base": base,
        "output": output,
        "patch": tmp_path / "out" / pac.PATCH_NAME,
    }


def _outputs(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        values[key] = value  # later writes win, as in GitHub Actions
    return values


def _refusals(remote: Path) -> int:
    log = remote / "refusals.log"
    return len(log.read_text(encoding="utf-8").splitlines()) if log.exists() else 0


def test_refused_workflow_file_keeps_other_changes(agent_repo: dict[str, Any]) -> None:
    remote: Path = agent_repo["remote"]

    status = pac.push_agent_changes(
        str(remote), "feature", agent_repo["patch"], attempts=3, sleep_seconds=0
    )

    assert status == 0
    assert _refusals(remote) == 1
    tip = _git(remote, "rev-parse", "refs/heads/feature")
    assert tip != agent_repo["base"]
    # The other changes reached the branch ...
    assert _git(remote, "show", f"{tip}:src/app.py") == "VALUE = 2"
    assert _git(remote, "show", f"{tip}:src/new_module.py") == "NEW = True"
    # ... and the workflow files stayed at the branch version.
    assert _git(remote, "show", f"{tip}:.github/workflows/ci.yml") == "name: CI"
    tree = _git(remote, "ls-tree", "-r", "--name-only", tip)
    assert ".github/workflows/autofix-versions.env" not in tree.splitlines()
    # The patch holds the refused workflow changes, and applies on the pushed branch.
    patch = agent_repo["patch"].read_text(encoding="utf-8")
    assert "+on: push" in patch
    assert "+RUFF=0.9" in patch
    assert "src/app.py" not in patch
    work: Path = agent_repo["work"]
    subprocess.run(["git", "apply", "--check", str(agent_repo["patch"])], cwd=work, check=True)
    outputs = _outputs(agent_repo["output"])
    assert outputs["push-outcome"] == pac.WORKFLOW_FILE_REFUSED
    assert outputs["commit-sha"] == tip
    assert outputs["refused-files"].split(",") == [
        ".github/workflows/autofix-versions.env",
        ".github/workflows/ci.yml",
    ]


def test_refused_workflow_file_is_not_no_progress(agent_repo: dict[str, Any]) -> None:
    assert (
        pac.push_agent_changes(
            str(agent_repo["remote"]), "feature", agent_repo["patch"], sleep_seconds=0
        )
        == 0
    )
    outputs = _outputs(agent_repo["output"])
    assert outputs["push-outcome"] == "workflow_file_refused"

    class Storage:
        def __init__(self) -> None:
            self.records: dict[tuple[int, str], dict[str, Any]] = {}

        def read_record(self, pr_number: int, provider: str) -> dict[str, Any] | None:
            record = self.records.get((pr_number, provider))
            return dict(record) if record else None

        def write_record(self, pr_number: int, provider: str, record: dict[str, Any]) -> None:
            self.records[(pr_number, provider)] = dict(record)

    base = agent_repo["base"]
    for produced_work, observed in ((True, outputs["commit-sha"]), (None, "")):
        storage = Storage()
        should_dispatch(7, base, "claude", storage=storage)
        record = record_completion(
            7,
            base,
            "claude",
            {"success": True},
            storage=storage,
            produced_work=produced_work,
            observed_head_sha=observed,
            completion_reason=outputs["push-outcome"],
            refused_files=outputs["refused-files"].split(","),
        )
        assert record["completion"]["reason"] == "workflow_file_refused"
        assert record["completion"]["refused_files"] == [
            ".github/workflows/autofix-versions.env",
            ".github/workflows/ci.yml",
        ]


def test_only_refused_files_pushes_nothing_and_reports_refusal(
    agent_repo: dict[str, Any],
) -> None:
    work: Path = agent_repo["work"]
    _git(work, "reset", "-q", "--hard", agent_repo["base"])
    (work / ".github/workflows/ci.yml").write_text("name: Changed\n", encoding="utf-8")
    _git(work, "commit", "-q", "-am", "workflow only")

    status = pac.push_agent_changes(
        str(agent_repo["remote"]), "feature", agent_repo["patch"], sleep_seconds=0
    )

    assert status == 0
    assert _refusals(agent_repo["remote"]) == 1
    assert _git(agent_repo["remote"], "rev-parse", "refs/heads/feature") == agent_repo["base"]
    outputs = _outputs(agent_repo["output"])
    assert outputs["push-outcome"] == "workflow_file_refused"
    assert outputs["commit-sha"] == ""
    assert "+name: Changed" in agent_repo["patch"].read_text(encoding="utf-8")


def test_reverted_workflow_edit_squashes_and_pushes_the_rest(
    agent_repo: dict[str, Any],
) -> None:
    work: Path = agent_repo["work"]
    _git(work, "reset", "-q", "--hard", agent_repo["base"])
    (work / ".github/workflows/ci.yml").write_text("name: Changed\n", encoding="utf-8")
    (work / "src/app.py").write_text("VALUE = 3\n", encoding="utf-8")
    _git(work, "commit", "-q", "-am", "edit workflow and source")
    (work / ".github/workflows/ci.yml").write_text("name: CI\n", encoding="utf-8")
    _git(work, "commit", "-q", "-am", "revert workflow edit")

    status = pac.push_agent_changes(
        str(agent_repo["remote"]), "feature", agent_repo["patch"], sleep_seconds=0
    )

    assert status == 0
    assert _refusals(agent_repo["remote"]) == 1
    tip = _git(agent_repo["remote"], "rev-parse", "refs/heads/feature")
    assert _git(agent_repo["remote"], "show", f"{tip}:src/app.py") == "VALUE = 3"
    assert _git(agent_repo["remote"], "rev-parse", f"{tip}^") == agent_repo["base"]
    assert not agent_repo["patch"].exists()
    outputs = _outputs(agent_repo["output"])
    assert outputs["push-outcome"] == "pushed"
    assert outputs["commit-sha"] == tip
    assert "refused-files" not in outputs


def test_split_command_reads_a_codex_publisher_log(
    agent_repo: dict[str, Any], tmp_path: Path
) -> None:
    log = tmp_path / "push.log"
    log.write_text("fatal: unable to access remote\n", encoding="utf-8")
    args = ["--remote", str(agent_repo["remote"]), "--branch", "feature"]
    patch = ["--patch-file", str(agent_repo["patch"])]
    assert pac.main(["split", *args, *patch, "--push-log", str(log)]) == pac.SPLIT_NOT_REFUSAL

    log.write_text(
        "! refs/heads/feature:refs/heads/feature [remote rejected] (refusing to allow a GitHub "
        "App to create or update workflow `.github/workflows/ci.yml` without `workflows` "
        "permission)\n",
        encoding="utf-8",
    )
    assert pac.main(["split", *args, *patch, "--push-log", str(log)]) == pac.SPLIT_REMAINING
    assert pac.push_once(str(agent_repo["remote"]), "feature")[0] is True
    assert _refusals(agent_repo["remote"]) == 0


def test_comment_body_lists_files_and_collapses_patch() -> None:
    body = pac.build_comment(
        [".github/workflows/ci.yml"],
        "diff --git a/x b/x\n+```\n",
        run_url="https://example.invalid/run/1",
        head_sha="abc",
        artifact="refused-workflow-files-7-1",
    )
    assert body.startswith(pac.COMMENT_MARKER)
    assert "- `.github/workflows/ci.yml`" in body
    assert "A local agent must apply this patch" in body
    assert "<details>" in body and "````diff" in body
