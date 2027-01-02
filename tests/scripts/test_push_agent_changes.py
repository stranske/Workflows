"""push_agent_changes.py against a real bare remote that refuses workflow files (#6138)."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest
import yaml
from scripts import push_agent_changes as pac
from scripts.runner_lib import record_completion, should_dispatch

# Mirrors GitHub's refusal for a GitHub App without the `workflows` permission, and counts each
# refused push so the test can tell one refusal from three retries.
PRE_RECEIVE = """#!/bin/sh
zero=0000000000000000000000000000000000000000
while read old new ref; do
  if [ "$old" = "$zero" ]; then range="$new"; else range="$old..$new"; fi
  files=$(git -c core.quotePath=false log --format= --name-only "$range" | grep '^\\.github/workflows/' | sort -u)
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


@pytest.mark.parametrize(
    ("runner", "failure", "state"),
    [
        ("claude", "ordinary", "closed"),
        ("gemini", "ordinary", "closed"),
        ("muse", "ordinary", "closed"),
        ("claude", "workflow_refusal", "closed"),
        ("claude", "ordinary", "unavailable"),
    ],
)
def test_runner_rechecks_target_pr_before_retry(
    agent_repo: dict[str, Any], tmp_path: Path, runner: str, failure: str, state: str
) -> None:
    root = Path(pac.__file__).resolve().parents[1]
    workflow = root / f".github/workflows/reusable-{runner}-run.yml"
    steps = yaml.safe_load(workflow.read_text())["jobs"][runner]["steps"]
    commit_step = next(step for step in steps if step.get("id") == "commit")
    work, remote = agent_repo["work"], agent_repo["remote"]
    push_attempts = tmp_path / "push-attempts"
    hook = remote / "hooks/pre-receive"
    reject = (
        'if [ "$(wc -l < "$PUSH_ATTEMPTS")" -eq 1 ]; then exit 1; fi\n'
        if failure == "ordinary"
        else PRE_RECEIVE.removeprefix("#!/bin/sh\n")
    )
    hook.write_text(f'#!/bin/sh\necho push >> "$PUSH_ATTEMPTS"\n{reject}', encoding="utf-8")
    _git(
        work,
        "config",
        f"url.{remote}.insteadOf",
        "https://x-access-token:test-app@github.com/stranske/Workflows.git",
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    driver = bin_dir / "python3"
    driver.write_text(
        f"#!{sys.executable}\n" + """import os
import sys
from pathlib import Path

sys.path.insert(0, os.environ["WORKFLOWS_TEST_ROOT"])
from scripts import push_agent_changes as pac

def read_pull(method, path, token):
    assert (method, path, token) == ("GET", "/repos/stranske/Workflows/pulls/7", "test-app")
    if not Path(os.environ["PUSH_ATTEMPTS"]).exists():
        return {"state": "open"}
    if os.environ["LATE_PR_STATE"] == "unavailable":
        raise pac.PushError("PR lookup unavailable")
    return {"state": "closed"}

pac.request_json_once = read_pull
pac.time.sleep = lambda _: None
sys.exit(pac.main(sys.argv[2:]))
""",
        encoding="utf-8",
    )
    driver.chmod(0o700)
    artifact_dir = tmp_path / "unpushed-commits"
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "GIT_ALLOW_PROTOCOL": "file",
        "WORKFLOWS_TEST_ROOT": str(root),
        "PUSH_ATTEMPTS": str(push_attempts),
        "LATE_PR_STATE": state,
        "GITHUB_REPOSITORY": "stranske/Workflows",
        "PR_REF": "refs/heads/feature",
        "PR_NUMBER": "7",
        "MODE": "keepalive",
        "START_SHA": agent_repo["base"],
        "PUSH_TOKEN": "test-app",
        "PUSH_ALLOWED": "true",
        "REFUSED_PATCH": str(agent_repo["patch"]),
        "UNPUSHED_ARTIFACT_DIR": str(artifact_dir),
    }
    result = subprocess.run(
        ["bash", "-c", commit_step["run"]], env=env, capture_output=True, text=True
    )

    assert push_attempts.read_text().splitlines() == ["push"]
    assert result.returncode == (0 if state == "closed" else 1), result.stderr
    assert _git(remote, "rev-parse", "refs/heads/feature") == agent_repo["base"]
    outputs = _outputs(agent_repo["output"])
    assert outputs["changes-made"] == "false"
    assert outputs["commit-sha"] == ""
    assert outputs["unpushed-commits-artifact"] == str(artifact_dir)
    bundle = artifact_dir / "unpushed-commits.bundle"
    assert _git(work, "bundle", "list-heads", str(bundle), "HEAD").split()[0] == _git(
        work, "rev-parse", "HEAD"
    )
    if failure == "workflow_refusal":
        assert outputs["push-outcome"] == pac.WORKFLOW_FILE_REFUSED
        assert agent_repo["patch"].is_file()


@pytest.mark.parametrize("runner", ["claude", "gemini", "muse"])
@pytest.mark.parametrize("dirty", [False, True], ids=["committed", "dirty"])
@pytest.mark.parametrize("closes", [False, True], ids=["open", "closes-after-refusal"])
def test_runner_publishes_with_pre_guard_tooling(
    agent_repo: dict[str, Any], tmp_path: Path, runner: str, dirty: bool, closes: bool
) -> None:
    root = Path(__file__).resolve().parents[2]
    workflow = root / f".github/workflows/reusable-{runner}-run.yml"
    steps = yaml.safe_load(workflow.read_text())["jobs"][runner]["steps"]
    commit_step = next(step for step in steps if step.get("id") == "commit")
    work, remote = agent_repo["work"], agent_repo["remote"]
    if dirty:
        _git(work, "reset", "--mixed", agent_repo["base"])

    old_scripts = work / ".workflows-lib/scripts"
    old_scripts.mkdir(parents=True)
    files = ("push_agent_changes.py", "api_client.py", "__init__.py", "stage_agent_changes.py")
    base = "514c7748dbce7fcdb8b9089623a9c5e7afe9f229"
    has_base = (
        subprocess.run(["git", "cat-file", "-e", base], cwd=root, capture_output=True).returncode
        == 0
    )
    for name in files:
        source = f"scripts/{name}"
        data = (
            subprocess.check_output(["git", "show", f"{base}:{source}"], cwd=root)
            if has_base
            else (root / source).read_bytes()
        )
        (old_scripts / name).write_bytes(data)
    if not has_base:
        # Gate uses a shallow checkout. Reproduce the base CLI contract there without a fetch.
        old_push = old_scripts / "push_agent_changes.py"
        old_push.rename(old_scripts / "_push_agent_changes.py")
        old_push.write_text("""import argparse
import runpy
import sys
from pathlib import Path

if sys.argv[1] == "push" and "--pr-number" in sys.argv[2:]:
    argparse.ArgumentParser().error("unrecognized arguments: --pr-number")
runpy.run_path(str(Path(__file__).with_name("_push_agent_changes.py")), run_name="__main__")
""")

    # Emulate Actions materializing the sparse checkout at the reusable workflow revision.
    for step in steps:
        checkout = step.get("with", {})
        if checkout.get("repository") == "${{ fromJSON(toJSON(job)).workflow_repository }}":
            assert checkout["ref"] == "${{ fromJSON(toJSON(job)).workflow_sha }}"
            assert checkout["sparse-checkout-cone-mode"] is False
            for source in checkout["sparse-checkout"].split():
                destination = work / checkout["path"] / source
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(root / source, destination)
    with (work / ".git/info/exclude").open("a") as exclude:
        exclude.write("\n.workflows-lib\n.workflows-actions\n")

    _git(
        work,
        "config",
        f"url.{remote}.insteadOf",
        "https://x-access-token:test-app@github.com/stranske/Workflows.git",
    )
    attempts = tmp_path / "push-attempts"
    hook = remote / "hooks/pre-receive"
    hook.write_text('#!/bin/sh\necho push >> "$PUSH_ATTEMPTS"\n' + PRE_RECEIVE.split("\n", 1)[1])
    (tmp_path / "sitecustomize.py").write_text("""import io
import json
import os
import time
import urllib.request
from pathlib import Path

def read_pull(request, **kwargs):
    assert request.full_url == "https://api.github.com/repos/stranske/Workflows/pulls/7"
    assert request.get_header("Authorization") == "Bearer test-app"
    closed = os.environ["CLOSES"] == "true" and Path(os.environ["PUSH_ATTEMPTS"]).exists()
    return io.BytesIO(json.dumps({"state": "closed" if closed else "open"}).encode())

urllib.request.urlopen = read_pull
time.sleep = lambda _: None
""")
    artifact_dir = tmp_path / "unpushed-commits"
    env = {
        **os.environ,
        "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}",
        "PYTHONPATH": str(tmp_path),
        "GIT_ALLOW_PROTOCOL": "file",
        "GITHUB_REPOSITORY": "stranske/Workflows",
        "PR_REF": "refs/heads/feature",
        "PR_NUMBER": "7",
        "MODE": "keepalive",
        "START_SHA": agent_repo["base"],
        "PUSH_ALLOWED": "true",
        "PUSH_TOKEN": "test-app",
        "REFUSED_PATCH": str(agent_repo["patch"]),
        "UNPUSHED_ARTIFACT_DIR": str(artifact_dir),
        "PUSH_ATTEMPTS": str(attempts),
        "CLOSES": str(closes).lower(),
    }
    result = subprocess.run(
        ["bash", "-c", commit_step["run"]], env=env, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr
    outputs = _outputs(agent_repo["output"])
    assert outputs["push-outcome"] == pac.WORKFLOW_FILE_REFUSED
    assert agent_repo["patch"].is_file()
    if closes:
        assert attempts.read_text().splitlines() == ["push"]
        assert _git(remote, "rev-parse", "feature") == agent_repo["base"]
        assert outputs["unpushed-commits-artifact"] == str(artifact_dir)
        assert outputs["changes-made"] == "false"
        assert outputs["commit-sha"] == ""
        _git(remote, "fetch", str(artifact_dir / "unpushed-commits.bundle"), "HEAD")
        assert _git(remote, "show", "FETCH_HEAD:src/app.py") == "VALUE = 2"
    else:
        assert attempts.read_text().splitlines() == ["push", "push"]
        assert outputs["changes-made"] == "true"
        assert outputs["commit-sha"] == _git(remote, "rev-parse", "feature")
        assert _git(remote, "show", "feature:src/app.py") == "VALUE = 2"
        assert not artifact_dir.exists()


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
    # The refusal is bound to the verified delivery, not to the head the agent started from.
    assert outputs["refusal-head-sha"] == tip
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
    # Nothing was delivered: the refusal is bound to the exact head the rejected push targeted.
    assert outputs["refusal-head-sha"] == agent_repo["base"]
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


def _reset_to_base(agent_repo: dict[str, Any]) -> Path:
    work: Path = agent_repo["work"]
    _git(work, "reset", "-q", "--hard", agent_repo["base"])
    return work


def test_non_ascii_and_special_names_keep_patch_bytes_and_ordinary_changes(
    agent_repo: dict[str, Any],
) -> None:
    work = _reset_to_base(agent_repo)
    refused = [
        ".github/workflows/déploiement (été).yml",
        ".github/workflows/with space.yml",
        ".github/workflows/star*.yml",
        ".github/workflows/日本語.env",
    ]
    ordinary = ["src/naïve ünï.py", "src/[bracket] file.py", "docs/日本語.md"]
    (work / "docs").mkdir()
    for name in refused + ordinary:
        (work / name).write_text(f"{name}\n", encoding="utf-8")
    # Bytes that are not valid UTF-8 must reach the patch untouched.
    (work / ".github/workflows/binary.bin").write_bytes(b"\xff\xfe\x00\x01")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "agent: unusual file names")

    status = pac.push_agent_changes(
        str(agent_repo["remote"]), "feature", agent_repo["patch"], sleep_seconds=0
    )

    assert status == 0
    assert _refusals(agent_repo["remote"]) == 1
    tip = _git(agent_repo["remote"], "rev-parse", "refs/heads/feature")
    tree = subprocess.run(
        ["git", "-c", "core.quotePath=false", "ls-tree", "-r", "--name-only", tip],
        cwd=agent_repo["remote"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    assert sorted(name for name in tree if name.startswith(".github/workflows/")) == [
        ".github/workflows/ci.yml"
    ]
    for name in ordinary:
        assert name in tree
    outputs = _outputs(agent_repo["output"])
    assert sorted(outputs["refused-files"].split(",")) == sorted(
        refused + [".github/workflows/binary.bin"]
    )
    patch = agent_repo["patch"].read_bytes()
    assert b"\xff\xfe\x00\x01" not in patch  # --binary encodes it, losslessly
    assert "ordinary" not in patch.decode("utf-8", "replace")
    assert b"src/na" not in patch
    # The saved patch applies byte-for-byte on the delivered branch.
    _git(work, "reset", "-q", "--hard", tip)
    subprocess.run(["git", "apply", str(agent_repo["patch"])], cwd=work, check=True)
    for name in refused:
        assert (work / name).read_text(encoding="utf-8") == f"{name}\n"
    assert (work / ".github/workflows/binary.bin").read_bytes() == b"\xff\xfe\x00\x01"


def test_crlf_workflow_patch_applies_unchanged(agent_repo: dict[str, Any]) -> None:
    work = _reset_to_base(agent_repo)
    crlf = b"name: CI\r\non: push\r\njobs: {}\r\n"
    (work / ".github/workflows/ci.yml").write_bytes(crlf)
    (work / "src/app.py").write_text("VALUE = 5\n", encoding="utf-8")
    _git(work, "commit", "-q", "-am", "crlf workflow edit")
    expected = subprocess.run(
        [
            "git",
            "diff",
            "--binary",
            "--no-renames",
            agent_repo["base"],
            "HEAD",
            "--",
            ".github/workflows/",
        ],
        cwd=work,
        check=True,
        capture_output=True,
    ).stdout
    assert b"\r\n" in expected

    assert (
        pac.push_agent_changes(
            str(agent_repo["remote"]), "feature", agent_repo["patch"], sleep_seconds=0
        )
        == 0
    )

    saved = agent_repo["patch"].read_bytes()
    assert saved == expected
    assert b"+on: push\r\n" in saved
    tip = _git(agent_repo["remote"], "rev-parse", "refs/heads/feature")
    _git(work, "reset", "-q", "--hard", tip)
    subprocess.run(["git", "apply", "--check", str(agent_repo["patch"])], cwd=work, check=True)
    subprocess.run(["git", "apply", str(agent_repo["patch"])], cwd=work, check=True)
    assert (work / ".github/workflows/ci.yml").read_bytes() == crlf


def _fake_gh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, existing: str, fail: str = ""
) -> Path:
    """A `gh` that records its calls, lists ``existing`` comment ids, and can fail one verb."""
    calls = tmp_path / "gh-calls.log"
    body = tmp_path / "gh-last-body.json"
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir(parents=True, exist_ok=True)
    gh.write_text(
        "#!/bin/sh\n"
        'echo "$*" >> "$GH_CALLS"\n'
        'case "$*" in\n'
        '  *--paginate*) printf "%s" "$GH_EXISTING"; exit 0 ;;\n'
        "esac\n"
        'cat > "$GH_BODY"\n'
        'case "$*" in *"$GH_FAIL"*) echo "HTTP 403" >&2; exit 1 ;; esac\n'
        "exit 0\n",
        encoding="utf-8",
    )
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{gh.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GH_CALLS", str(calls))
    monkeypatch.setenv("GH_BODY", str(body))
    monkeypatch.setenv("GH_EXISTING", existing)
    monkeypatch.setenv("GH_FAIL", fail or "never-matches-anything")
    return calls


def _comment_args(patch: Path, head: str = "abc") -> list[str]:
    return [
        "comment",
        "--repo", "o/r",
        "--pr-number", "7",
        "--patch-file", str(patch),
        "--files", ".github/workflows/ci.yml",
        "--run-url", "https://example.invalid/run/1",
        "--head-sha", head,
    ]  # fmt: skip


def test_comment_is_created_once_then_edited_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    patch = tmp_path / pac.PATCH_NAME
    patch.write_bytes(b"diff --git a/x b/x\r\n+crlf line\r\n")

    calls = _fake_gh(tmp_path, monkeypatch, existing="")
    assert pac.main(_comment_args(patch)) == 0
    assert "Refused-files comment created." in capsys.readouterr().out
    assert any(
        "--method POST" in line and "issues/7/comments" in line
        for line in calls.read_text().splitlines()
    )
    created = json.loads(Path(os.environ["GH_BODY"]).read_text(encoding="utf-8"))["body"]
    assert created.startswith(pac.COMMENT_MARKER)
    assert "+crlf line" in created

    calls = _fake_gh(tmp_path / "second", monkeypatch, existing="4242\n")
    assert pac.main(_comment_args(patch, head="def")) == 0
    assert "Refused-files comment edited." in capsys.readouterr().out
    lines = calls.read_text().splitlines()
    assert any("--method PATCH" in line and "issues/comments/4242" in line for line in lines)
    assert not any("--method POST" in line for line in lines)
    assert (
        "head `def`" in json.loads(Path(os.environ["GH_BODY"]).read_text(encoding="utf-8"))["body"]
    )


@pytest.mark.parametrize(("existing", "verb"), [("", "POST"), ("4242\n", "PATCH")])
def test_comment_api_failure_is_reported_without_crashing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    existing: str,
    verb: str,
) -> None:
    patch = tmp_path / pac.PATCH_NAME
    patch.write_bytes(b"diff --git a/x b/x\n+x\n")
    _fake_gh(tmp_path, monkeypatch, existing=existing, fail=f"--method {verb}")

    assert pac.main(_comment_args(patch)) == 1

    err = capsys.readouterr().err
    assert "::warning::Could not publish the refused-files comment" in err
    assert "HTTP 403" in err


PINNED_PUBLISHER = (
    'if [ "${5:-}" = verify ]; then exit 0; fi; '
    'git push "$4" "HEAD:refs/heads/$3" >&2 || exit 1; git rev-parse HEAD'
)


def _publish(
    agent_repo: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    *extra: str,
    publisher: str = PINNED_PUBLISHER,
) -> int:
    monkeypatch.setenv("PUSH_CODEX_BRANCH", publisher)
    return pac.main(
        [
            "publish",
            "--remote", str(agent_repo["remote"]),
            "--branch", "feature",
            "--mode", "keepalive",
            "--pr-number", "7",
            "--patch-file", str(agent_repo["patch"]),
            *extra,
        ]
    )  # fmt: skip


def test_final_publish_reports_refusal_with_the_delivered_sha(
    agent_repo: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _publish(agent_repo, monkeypatch) == 0

    tip = _git(agent_repo["remote"], "rev-parse", "refs/heads/feature")
    assert capsys.readouterr().out.strip() == tip
    assert _refusals(agent_repo["remote"]) == 1  # the refused push is not repeated
    outputs = _outputs(agent_repo["output"])
    assert outputs["push-outcome"] == pac.WORKFLOW_FILE_REFUSED
    assert outputs["refusal-head-sha"] == tip
    assert (
        outputs["refused-files"]
        == ".github/workflows/autofix-versions.env,.github/workflows/ci.yml"
    )


def test_watchdog_publish_prefixes_outputs_and_final_publish_carries_the_refusal(
    agent_repo: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        _publish(agent_repo, monkeypatch, "--require-publisher", "--output-prefix", "watchdog-")
        == 0
    )
    watchdog_sha = capsys.readouterr().out.strip()
    outputs = _outputs(agent_repo["output"])
    assert outputs["watchdog-push-outcome"] == pac.WORKFLOW_FILE_REFUSED
    assert outputs["watchdog-refusal-head-sha"] == watchdog_sha
    assert "push-outcome" not in outputs  # the final step's own outputs stay untouched

    # Later the agent adds an ordinary change; the final publisher must not turn the refusal into
    # a plain `pushed`, and rebinds the refusal to the head it delivers.
    work: Path = agent_repo["work"]
    (work / "src/later.py").write_text("LATER = 1\n", encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "later work")
    monkeypatch.setenv("CARRIED_REFUSED_FILES", outputs["watchdog-refused-files"])
    assert _publish(agent_repo, monkeypatch) == 0
    final = _outputs(agent_repo["output"])
    tip = _git(agent_repo["remote"], "rev-parse", "refs/heads/feature")
    assert tip != watchdog_sha
    assert final["push-outcome"] == pac.WORKFLOW_FILE_REFUSED
    assert final["refused-files"] == outputs["watchdog-refused-files"]
    assert final["refusal-head-sha"] == tip


def test_second_refusal_in_a_job_keeps_the_watchdog_patch_and_files(
    agent_repo: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        _publish(agent_repo, monkeypatch, "--require-publisher", "--output-prefix", "watchdog-")
        == 0
    )
    capsys.readouterr()
    watchdog = _outputs(agent_repo["output"])

    # After the watchdog, the agent re-edits one refused file, adds a new workflow, and fixes code.
    work: Path = agent_repo["work"]
    (work / ".github/workflows/ci.yml").write_text("name: CI\non: pull_request\n", encoding="utf-8")
    (work / ".github/workflows/release.yml").write_text("name: Release\n", encoding="utf-8")
    (work / "src/later.py").write_text("LATER = 1\n", encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "later work")
    monkeypatch.setenv("CARRIED_REFUSED_FILES", watchdog["watchdog-refused-files"])
    assert _publish(agent_repo, monkeypatch) == 0

    tip = _git(agent_repo["remote"], "rev-parse", "refs/heads/feature")
    assert _refusals(agent_repo["remote"]) == 2
    assert _git(agent_repo["remote"], "show", f"{tip}:src/later.py") == "LATER = 1"
    final = _outputs(agent_repo["output"])
    assert final["push-outcome"] == pac.WORKFLOW_FILE_REFUSED
    assert final["refusal-head-sha"] == tip
    assert final["refused-files"].split(",") == [
        ".github/workflows/autofix-versions.env",
        ".github/workflows/ci.yml",
        ".github/workflows/release.yml",
    ]
    # The watchdog's refused file survives; the re-edited file carries only its latest change.
    patch = agent_repo["patch"].read_text(encoding="utf-8")
    assert "+RUFF=0.9" in patch
    assert "+name: Release" in patch
    assert "+on: pull_request" in patch
    assert "+on: push" not in patch
    subprocess.run(["git", "apply", "--check", str(agent_repo["patch"])], cwd=work, check=True)


def test_normal_and_squash_only_publication_emit_pushed(
    agent_repo: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    work = _reset_to_base(agent_repo)
    (work / "src/app.py").write_text("VALUE = 9\n", encoding="utf-8")
    _git(work, "commit", "-q", "-am", "ordinary change")
    assert _publish(agent_repo, monkeypatch) == 0
    outputs = _outputs(agent_repo["output"])
    assert outputs["push-outcome"] == "pushed"
    assert "refused-files" not in outputs
    assert _refusals(agent_repo["remote"]) == 0

    # Squash-only: a workflow edit that was reverted still makes GitHub refuse the history.
    (work / ".github/workflows/ci.yml").write_text("name: Tmp\n", encoding="utf-8")
    (work / "src/app.py").write_text("VALUE = 10\n", encoding="utf-8")
    _git(work, "commit", "-q", "-am", "edit workflow and source")
    (work / ".github/workflows/ci.yml").write_text("name: CI\n", encoding="utf-8")
    _git(work, "commit", "-q", "-am", "revert workflow edit")
    assert _publish(agent_repo, monkeypatch) == 0
    outputs = _outputs(agent_repo["output"])
    assert _refusals(agent_repo["remote"]) == 1
    assert outputs["push-outcome"] == "pushed"
    assert not agent_repo["patch"].exists()


def test_refusal_only_publish_binds_to_the_rejected_target_head(
    agent_repo: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    work = _reset_to_base(agent_repo)
    (work / ".github/workflows/ci.yml").write_text("name: Changed\n", encoding="utf-8")
    _git(work, "commit", "-q", "-am", "workflow only")
    # Another writer advances the branch while the agent works.
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(agent_repo["remote"]), str(other)], check=True)
    (other / "src/teammate.py").write_text("T = 1\n", encoding="utf-8")
    _git(other, "add", "-A")
    _git(other, "commit", "-q", "-m", "teammate")
    _git(other, "push", "-q", "origin", "HEAD:refs/heads/feature")
    advanced = _git(other, "rev-parse", "HEAD")
    refusing = (
        'if [ "${5:-}" = verify ]; then exit 0; fi; '
        'echo "refusing to allow a GitHub App to create or update workflow '
        '\\`.github/workflows/ci.yml\\` without \\`workflows\\` permission" >&2; exit 1'
    )

    assert _publish(agent_repo, monkeypatch, publisher=refusing) == 78

    outputs = _outputs(agent_repo["output"])
    assert outputs["push-outcome"] == pac.WORKFLOW_FILE_REFUSED
    # The refused change was written against the original head, not the one that advanced after.
    assert outputs["refusal-head-sha"] == agent_repo["base"] != advanced
    assert _git(agent_repo["remote"], "rev-parse", "refs/heads/feature") == advanced


def _merge_refusal_fixture(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    revert_workflow_at_tip: bool,
    resolution: str = "",
) -> tuple[Path, Path, str, str, str, Path, Path]:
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
    _git(work, "commit", "-q", "-m", "feature base")
    remote_tip = _git(work, "rev-parse", "HEAD")
    _git(work, "push", "-q", str(remote), "HEAD:refs/heads/feature")

    _git(work, "branch", "main")
    _git(work, "checkout", "-q", "main")
    (work / ".github/workflows/ci.yml").write_text("name: CI\non: main\n", encoding="utf-8")
    _git(work, "commit", "-q", "-am", "main workflow")
    _git(work, "push", "-q", str(remote), "main:refs/heads/main")
    _git(work, "checkout", "-q", "feature")
    (work / "src/app.py").write_text("VALUE = 2\n", encoding="utf-8")
    _git(work, "commit", "-q", "-am", "feature work")
    _git(work, "merge", "-q", "--no-ff", "--no-commit", "main")
    if resolution:
        (work / "src/app.py").write_text(resolution, encoding="utf-8")
        _git(work, "add", "src/app.py")
    _git(work, "commit", "-qm", "merge main with workflow")
    merge_commit = _git(work, "rev-parse", "HEAD")
    if revert_workflow_at_tip:
        (work / ".github/workflows/ci.yml").write_text("name: CI\n", encoding="utf-8")
        _git(work, "commit", "-q", "-am", "revert workflow at tip")

    hook = remote / "hooks/pre-receive"
    hook.write_text(PRE_RECEIVE, encoding="utf-8")
    hook.chmod(hook.stat().st_mode | stat.S_IEXEC)

    output = tmp_path / "github_output"
    output.write_text("", encoding="utf-8")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.chdir(work)

    head_before_push = _git(work, "rev-parse", "HEAD")
    patch = tmp_path / "out" / pac.PATCH_NAME
    return remote, work, remote_tip, head_before_push, merge_commit, output, patch


def _run_host_push(agent: str, work: Path, remote: Path, patch: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load((root / f".github/workflows/reusable-{agent}-run.yml").read_text())
    step_id = "run_codex" if agent == "codex" else "commit"
    script = next(
        step["run"]
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
        if step.get("id") == step_id
    )
    if agent == "codex":
        start = script.index('    TARGET_BRANCH="${TARGET_BRANCH#refs/heads/}"')
        end = script.index("\n  ) &", start)
        script = textwrap.dedent(script[start:end])
        script = script.replace("${{ steps.run_base.outputs.push_token }}", "test-token")
    script = script.replace("${{ github.repository }}", "owner/repo")
    push_driver = patch.parent.parent / "push_with_open_pr.py"
    push_driver.write_text(
        f"""import sys

sys.path.insert(0, {str(root)!r})
from scripts import push_agent_changes as pac

pac.request_json_once = lambda *_: {{"state": "open"}}
sys.exit(pac.main(sys.argv[1:]))
""",
        encoding="utf-8",
    )
    for helper, path in (
        ("push_agent_changes.py", push_driver),
        ("stage_agent_changes.py", root / "scripts/stage_agent_changes.py"),
    ):
        script = script.replace(
            f"python3 .workflows-lib/scripts/{helper}",
            shlex.join([sys.executable, str(path)]),
        )
    script = script.replace(
        "python3 .workflows-actions/publisher/scripts/push_agent_changes.py",
        shlex.join([sys.executable, str(push_driver)]),
    )
    fake_url = "https://x-access-token:test-token@github.com/owner/repo"
    if agent != "codex":
        fake_url += ".git"
    _git(work, "config", f"url.{remote}.insteadOf", fake_url)

    env = {
        **os.environ,
        "GITHUB_REPOSITORY": "owner/repo",
        "GIT_ALLOW_PROTOCOL": "file",
        "MODE": "keepalive",
        "PR_NUM": "7",
        "PR_NUMBER": "7",
        "PR_REF": "feature",
        "PUSH_ALLOWED": "true",
        "PUSH_CODEX_BRANCH": 'git push "$4" "HEAD:$3" >&2 && git rev-parse HEAD',
        "PUSH_TOKEN": "test-token",
        "REFUSED_PATCH": str(patch),
        "RUNNER_TEMP": str(patch.parent.parent),
        "TARGET_BRANCH": "feature",
    }
    result = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", script], cwd=work, capture_output=True, env=env
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("agent", "has_uncommitted_changes"),
    [
        pytest.param(agent, dirty, id=f"{agent}-{'dirty' if dirty else 'committed'}")
        for agent in ("cursor", "claude", "gemini", "muse", "codex")
        for dirty in (False, True)
    ]
    + [pytest.param("push-retry", False, id="push-retry")],
)
def test_runner_bundles_original_merge_after_remote_advances(
    tmp_path, monkeypatch, agent, has_uncommitted_changes
):
    resolution = "VALUE = 3\n"
    remote, work, base, _, original_merge, output, patch = _merge_refusal_fixture(
        tmp_path, monkeypatch, revert_workflow_at_tip=False, resolution=resolution
    )
    _git(work, "checkout", "-qb", "concurrent", base)
    (work / "concurrent.txt").write_text("someone else's work\n")
    _git(work, "add", "concurrent.txt")
    _git(work, "commit", "-qm", "concurrent feature update")
    advanced = _git(work, "rev-parse", "HEAD")
    _git(work, "push", "-q", str(remote), "HEAD:refs/heads/feature")
    _git(work, "checkout", "-q", "feature")
    if has_uncommitted_changes:
        (work / "checkpoint.txt").write_text("new runner work\n")

    if agent == "push-retry":
        # The first push is non-fast-forward, so the retry has to sync before refusal.
        assert pac.push_agent_changes(str(remote), "feature", patch, sleep_seconds=0) == 0
    else:
        _run_host_push(agent, work, remote, patch)
    outcomes = _outputs(output)
    prefix = "watchdog-" if agent == "codex" else ""
    assert outcomes.get(f"{prefix}push-outcome") == pac.WORKFLOW_MERGE_PUSH_REFUSED
    assert outcomes[f"{prefix}refusal-head-sha"] == advanced
    assert _git(remote, "rev-parse", "refs/heads/feature") == advanced
    bundle = patch.with_name(pac.BUNDLE_NAME)
    _git(remote, "fetch", str(bundle), "HEAD")
    _git(remote, "merge-base", "--is-ancestor", original_merge, "FETCH_HEAD")
    assert _git(remote, "show", "FETCH_HEAD:src/app.py") == resolution.strip()
    assert _git(remote, "show", "FETCH_HEAD:concurrent.txt") == "someone else's work"
    if has_uncommitted_changes:
        assert _git(remote, "show", "FETCH_HEAD:checkpoint.txt") == "new runner work"


def _assert_merge_refusal_preserved(
    remote: Path,
    work: Path,
    remote_tip: str,
    head_before_push: str,
    merge_commit: str,
    output: Path,
    patch: Path,
    *,
    expect_patch: bool,
) -> None:
    assert _git(remote, "rev-parse", "refs/heads/feature") == remote_tip
    assert _git(work, "rev-parse", "HEAD") == head_before_push
    assert (
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", merge_commit, head_before_push],
            cwd=work,
            check=False,
        ).returncode
        == 0
    )
    outputs = _outputs(output)
    assert outputs["push-outcome"] == pac.WORKFLOW_MERGE_PUSH_REFUSED
    assert outputs.get("commit-sha", "") == ""
    assert outputs["refusal-head-sha"] == remote_tip
    assert ".github/workflows/ci.yml" in outputs["refused-files"]
    assert patch.is_file() is expect_patch
    bundle = patch.with_name(pac.BUNDLE_NAME)
    assert bundle.is_file()
    verify = subprocess.run(
        ["git", "bundle", "verify", str(bundle)],
        capture_output=True,
        check=False,
    )
    assert verify.returncode == 0, verify.stderr.decode()


def test_refused_push_never_flattens_a_merge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote, work, remote_tip, head, merge_commit, output, patch = _merge_refusal_fixture(
        tmp_path, monkeypatch, revert_workflow_at_tip=False
    )
    assert len(_git(work, "rev-parse", "--parents", "-n1", "HEAD").split()) == 3

    assert pac.push_agent_changes(str(remote), "feature", patch, sleep_seconds=0) == 0
    _assert_merge_refusal_preserved(
        remote, work, remote_tip, head, merge_commit, output, patch, expect_patch=True
    )

    remote2, work2, remote_tip2, head2, merge_commit2, output2, patch2 = _merge_refusal_fixture(
        tmp_path / "reverted", monkeypatch, revert_workflow_at_tip=True
    )
    assert pac.push_agent_changes(str(remote2), "feature", patch2, sleep_seconds=0) == 0
    _assert_merge_refusal_preserved(
        remote2,
        work2,
        remote_tip2,
        head2,
        merge_commit2,
        output2,
        patch2,
        expect_patch=False,
    )
    body = pac.build_comment(
        [".github/workflows/ci.yml"],
        "",
        run_url="https://example.invalid/run/2",
        head_sha=remote_tip2,
        artifact="refused-workflow-files-9-1",
        outcome=pac.WORKFLOW_MERGE_PUSH_REFUSED,
    )
    assert "remote branch was not updated" in body
    assert pac.BUNDLE_NAME in body
    assert pac.PATCH_NAME not in body.split("This comment is edited")[0]

    original = pac._unpushed_includes_merge
    monkeypatch.setattr(pac, "_unpushed_includes_merge", lambda _base: False)
    remote3, work3, _remote_tip3, head3, _merge3, _output3, patch3 = _merge_refusal_fixture(
        tmp_path / "broken", monkeypatch, revert_workflow_at_tip=True
    )
    assert pac.push_agent_changes(str(remote3), "feature", patch3, sleep_seconds=0) == 0
    assert _git(work3, "rev-parse", "HEAD") != head3
    monkeypatch.setattr(pac, "_unpushed_includes_merge", original)
    remote4, work4, remote_tip4, head4, merge_commit4, output4, patch4 = _merge_refusal_fixture(
        tmp_path / "restored", monkeypatch, revert_workflow_at_tip=True
    )
    assert pac.push_agent_changes(str(remote4), "feature", patch4, sleep_seconds=0) == 0
    _assert_merge_refusal_preserved(
        remote4,
        work4,
        remote_tip4,
        head4,
        merge_commit4,
        output4,
        patch4,
        expect_patch=False,
    )


def test_publish_does_not_split_for_other_failures_or_verification(
    agent_repo: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    failing = 'echo "fatal: unable to access remote" >&2; exit 1'
    assert _publish(agent_repo, monkeypatch, publisher=failing) == 1
    assert "push-outcome" not in _outputs(agent_repo["output"])
    assert _publish(agent_repo, monkeypatch, "--operation", "verify") == 0
    assert capsys.readouterr().out == ""
    assert _refusals(agent_repo["remote"]) == 0
    monkeypatch.delenv("PUSH_CODEX_BRANCH")
    assert (
        pac.main(
            ["publish", "--remote", "x", "--branch", "feature", "--mode", "keepalive",
             "--pr-number", "7", "--require-publisher"]
        )
        == 79
    )  # fmt: skip


def test_count_unpushed_distinguishes_counted_missing_and_unreadable(
    agent_repo: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 1. Reachable remote with branch: counts exact unpushed commits (1).
    counted = pac.count_unpushed_commits(str(agent_repo["remote"]), "feature", sleep_seconds=0)
    assert counted.status == pac.COUNT_OK
    assert counted.count == 1

    # 2. Reachable remote without branch yet: distinguishes branch_missing and counts HEAD.
    missing = pac.count_unpushed_commits(
        str(agent_repo["remote"]), "brand-new-branch", sleep_seconds=0
    )
    assert missing.status == pac.COUNT_BRANCH_MISSING
    assert missing.count == 2  # base + agent commit

    # 3. Unreachable remote: retries limited times, preserves commits, names HEAD, exits 1.
    artifact_dir = tmp_path / "preserved"
    status = pac.main(
        [
            "count-unpushed",
            "--remote",
            str(tmp_path / "does-not-exist.git"),
            "--branch",
            "feature",
            "--attempts",
            "2",
            "--sleep-seconds",
            "0",
            "--artifact-dir",
            str(artifact_dir),
        ]
    )
    assert status == 1
    err = capsys.readouterr().err
    head_sha = _git(agent_repo["work"], "rev-parse", "HEAD")
    assert "attempt 1/2" in err and "attempt 2/2" in err
    assert head_sha in err
    assert (artifact_dir / "unpushed-commits.bundle").is_file()
    assert (artifact_dir / "unpushed-commits.patch").is_file()
    assert (artifact_dir / "receipt.txt").is_file()
    assert _outputs(agent_repo["output"])["unpushed-commits-artifact"] == str(artifact_dir)


def test_count_unpushed_retries_transient_fetch_failure(
    agent_repo: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0
    real_fetch = pac.fetch_branch_status

    def flaky_fetch(remote: str, branch: str) -> tuple[str, str]:
        nonlocal calls
        calls += 1
        if calls == 1:
            return pac.COUNT_UNREADABLE, "transient network error"
        return real_fetch(remote, branch)

    monkeypatch.setattr(pac, "fetch_branch_status", flaky_fetch)
    result = pac.count_unpushed_commits(
        str(agent_repo["remote"]), "feature", attempts=3, sleep_seconds=0
    )
    assert calls == 2
    assert result.status == pac.COUNT_OK
    assert result.count == 1


def test_sanitize_git_output_strips_https_credentials() -> None:
    raw = "fatal: unable to access 'https://x-access-token:ghs_secret123@github.com/o/r.git/': err"
    sanitized = pac._sanitize_git_output(raw)
    assert "ghs_secret123" not in sanitized
    assert "https://***@github.com/o/r.git/" in sanitized


@pytest.mark.parametrize("with_tracking_ref", [True, False])
def test_preserve_unpushed_commits_recovery_restores_full_commit_range(
    agent_repo: dict[str, Any], tmp_path: Path, with_tracking_ref: bool
) -> None:
    work = _reset_to_base(agent_repo)
    base = agent_repo["base"]
    if with_tracking_ref:
        _git(work, "update-ref", "refs/remotes/origin/feature", base)

    # Create two unpushed commits adding separate files; the second also builds on the first.
    (work / "src/first.py").write_text("FIRST = 1\n", encoding="utf-8")
    _git(work, "add", "src/first.py")
    _git(work, "commit", "-q", "-m", "first unpushed commit")
    first_sha = _git(work, "rev-parse", "HEAD")

    (work / "src/first.py").write_text("FIRST = 2\n", encoding="utf-8")
    (work / "src/second.py").write_text("SECOND = 1\n", encoding="utf-8")
    _git(work, "add", "src/first.py", "src/second.py")
    _git(work, "commit", "-q", "-m", "second unpushed commit")
    second_sha = _git(work, "rev-parse", "HEAD")

    artifact_dir = tmp_path / f"preserved-{with_tracking_ref}"
    pac.preserve_unpushed_commits("feature", artifact_dir, reason="network timeout")

    receipt = (artifact_dir / "receipt.txt").read_text(encoding="utf-8")
    if with_tracking_ref:
        assert f"base: {base}\n" in receipt
        assert first_sha in receipt and second_sha in receipt
        expected_cmd = (
            f"git fetch unpushed-commits.bundle HEAD && git cherry-pick {base}..FETCH_HEAD"
        )
    else:
        assert "base: none (full history)\n" in receipt
        expected_cmd = "git fetch unpushed-commits.bundle HEAD && git cherry-pick HEAD..FETCH_HEAD"
    assert f"  {expected_cmd}\n" in receipt

    # Follow the exact receipt recovery command in a fresh clone (including one that has moved
    # ahead on an unrelated file) and verify both preserved commits are restored in order.
    recovery_repo = tmp_path / f"recovery-{with_tracking_ref}"
    subprocess.run(
        ["git", "clone", "-q", str(agent_repo["remote"]), str(recovery_repo)], check=True
    )
    (recovery_repo / "src/concurrent.py").write_text("CONCURRENT = True\n", encoding="utf-8")
    _git(recovery_repo, "add", "src/concurrent.py")
    _git(recovery_repo, "commit", "-q", "-m", "concurrent remote commit")

    bundle_copy = recovery_repo / "unpushed-commits.bundle"
    bundle_copy.write_bytes((artifact_dir / "unpushed-commits.bundle").read_bytes())
    subprocess.run(["sh", "-c", expected_cmd], cwd=recovery_repo, check=True)

    assert (recovery_repo / "src/concurrent.py").read_text(
        encoding="utf-8"
    ) == "CONCURRENT = True\n"
    assert (recovery_repo / "src/first.py").read_text(encoding="utf-8") == "FIRST = 2\n"
    assert (recovery_repo / "src/second.py").read_text(encoding="utf-8") == "SECOND = 1\n"
    subjects = _git(recovery_repo, "log", "-2", "--format=%s").splitlines()
    assert subjects == ["second unpushed commit", "first unpushed commit"]
