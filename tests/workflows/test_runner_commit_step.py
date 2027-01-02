"""Exercise the real commit step of every reusable-*-run.yml agent runner against local remotes."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = ROOT / ".github/workflows"
RUNNER_WORKFLOWS = sorted(WORKFLOWS_DIR.glob("reusable-*-run.yml"))
EXPECTED_RUNNERS = [
    "reusable-claude-run.yml",
    "reusable-codex-run.yml",
    "reusable-cursor-run.yml",
    "reusable-gemini-run.yml",
    "reusable-muse-run.yml",
]
REPO = "owner/repo"
TOKEN = "test-token"
BRANCH = "feature"

POST_RECEIVE_COUNT_PUSHES = """#!/bin/sh
while read old new ref; do
  echo "$old $new $ref" >> "$GIT_DIR/pushes.log"
done
exit 0
"""


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")
    }
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        check=check,
        capture_output=True,
        text=True,
    )


def _runner_name(workflow_path: Path) -> str:
    return workflow_path.stem.removeprefix("reusable-").removesuffix("-run")


def _load_commit_step(workflow_path: Path) -> dict[str, Any]:
    doc = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    for job in (doc.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            if step.get("id") == "commit":
                return step
    raise AssertionError(f"No commit step found in {workflow_path}")


def _parse_github_output(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            values[key] = value
    return values


def _setup_repo(
    tmp_path: Path,
    workflow_path: Path,
    *,
    reachable: bool = True,
    push_base_branch: bool = True,
    seed_agents_file: bool = True,
) -> dict[str, Any]:
    remote = tmp_path / "remote.git"
    work = tmp_path / "work"
    runner_temp = tmp_path / "runner_temp"
    runner_temp.mkdir()

    _git(tmp_path, "init", "-q", "--bare", "-b", BRANCH, str(remote))
    hook = remote / "hooks/post-receive"
    hook.write_text(POST_RECEIVE_COUNT_PUSHES, encoding="utf-8")
    hook.chmod(hook.stat().st_mode | stat.S_IEXEC)

    _git(tmp_path, "init", "-q", "-b", BRANCH, str(work))
    _git(work, "config", "user.name", "Test Agent")
    _git(work, "config", "user.email", "agent@example.invalid")
    (work / "src").mkdir()
    (work / "src/app.py").write_text("VALUE = 1\n", encoding="utf-8")
    if seed_agents_file:
        (work / "agents").mkdir()
        (work / "agents/bootstrap.md").write_text("# Bootstrap\n", encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "base commit")
    base_sha = _git(work, "rev-parse", "HEAD").stdout.strip()
    if push_base_branch:
        _git(work, "push", "-q", str(remote), f"HEAD:refs/heads/{BRANCH}")
        # Reset push counter so only pushes from the commit step itself are counted.
        (remote / "pushes.log").unlink(missing_ok=True)

    # Mount the real repository under .workflows-lib without polluting git status.
    (work / ".workflows-lib").symlink_to(ROOT)
    (work / ".workflows-actions").mkdir()
    (work / ".workflows-actions/publisher").symlink_to(ROOT)
    exclude = work / ".git/info/exclude"
    exclude.write_text(
        exclude.read_text(encoding="utf-8") + "\n.workflows-lib\n.workflows-actions\n",
        encoding="utf-8",
    )

    target_remote = str(remote) if reachable else str(tmp_path / "unreachable-remote.git")
    https_base = f"https://x-access-token:{TOKEN}@github.com/{REPO}"
    _git(work, "config", "--local", "--add", f"url.{target_remote}.insteadOf", f"{https_base}.git")
    _git(work, "config", "--local", "--add", f"url.{target_remote}.insteadOf", https_base)

    output_file = tmp_path / "github_output"
    output_file.write_text("", encoding="utf-8")

    return {
        "workflow": workflow_path,
        "agent": _runner_name(workflow_path),
        "remote": remote,
        "work": work,
        "base": base_sha,
        "runner_temp": runner_temp,
        "output": output_file,
    }


def _prepare_no_sleep_shims(shims_dir: Path) -> tuple[Path, Path]:
    """Create subprocess shims that skip wall-clock retry sleeps without altering retry counts."""
    bin_dir = shims_dir / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    sleep_shim = bin_dir / "sleep"
    sleep_shim.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    sleep_shim.chmod(0o755)

    py_dir = shims_dir / "python"
    py_dir.mkdir(parents=True, exist_ok=True)
    (py_dir / "sitecustomize.py").write_text(
        "import time\n\ntime.sleep = lambda _seconds: None\n",
        encoding="utf-8",
    )
    return bin_dir, py_dir


def _run_commit_step(
    ctx: dict[str, Any],
    **extra_env: str,
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    step = _load_commit_step(ctx["workflow"])
    script = str(step["run"]).replace("${{ github.repository }}", REPO)
    runner_temp: Path = ctx["runner_temp"]
    bin_dir, py_dir = _prepare_no_sleep_shims(ctx["work"].parent / "test_shims")
    python_dirs = [str(Path(sys.executable).parent), str(Path(sys.executable).resolve().parent)]
    path_prefix = os.pathsep.join(dict.fromkeys([str(bin_dir), *python_dirs]))
    existing_pythonpath = os.environ.get("PYTHONPATH", "")
    pythonpath = (
        f"{py_dir}{os.pathsep}{existing_pythonpath}" if existing_pythonpath else str(py_dir)
    )
    env = {
        **os.environ,
        "PATH": f"{path_prefix}{os.pathsep}{os.environ['PATH']}",
        "PYTHONPATH": pythonpath,
        "GITHUB_OUTPUT": str(ctx["output"]),
        "GITHUB_REPOSITORY": REPO,
        "RUNNER_TEMP": str(runner_temp),
        "REFUSED_PATCH": str(runner_temp / "refused-workflow-files.patch"),
        "UNPUSHED_ARTIFACT_DIR": str(runner_temp / "unpushed-commits"),
        "PUSH_TOKEN": TOKEN,
        "PUSH_ALLOWED": "true",
        "PR_REF": f"refs/heads/{BRANCH}",
        "REF_NAME": BRANCH,
        "MODE": "autofix",
        "PR_NUMBER": "",
        "CARRIED_REFUSED_FILES": "",
        "CARRIED_REFUSAL_HEAD_SHA": "",
        "PUSH_CODEX_BRANCH": "",
        "CODEX_API_CLIENT": "",
        "PUSH_FETCH_RETRY_SLEEP": "0",
        "START_SHA": ctx["base"],
        "RECOVERY_ARTIFACT": "blocked-delivery-1-1",
        "BLOCKED_DELIVERY_DIR": f"{ctx['agent']}-blocked-delivery",
        **extra_env,
    }
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(key, None)
    result = subprocess.run(
        ["bash", "-c", script],
        cwd=ctx["work"],
        env=env,
        capture_output=True,
        text=True,
    )
    return result, _parse_github_output(ctx["output"])


def _commit_agent_work(work: Path, message: str = "agent finished feature") -> str:
    (work / "src/app.py").write_text("VALUE = 2\n", encoding="utf-8")
    _git(work, "add", "src/app.py")
    _git(work, "commit", "-q", "-m", message)
    return _git(work, "rev-parse", "HEAD").stdout.strip()


def _write_runner_files(work: Path, agent: str) -> None:
    (work / f"{agent}-output.md").write_text("runner output\n", encoding="utf-8")
    (work / f"{agent}-session.jsonl").write_text('{"event":"done"}\n', encoding="utf-8")


def _push_log_lines(remote: Path) -> list[str]:
    log = remote / "pushes.log"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def test_all_five_agent_runners_are_covered() -> None:
    assert [path.name for path in RUNNER_WORKFLOWS] == EXPECTED_RUNNERS


@pytest.mark.parametrize("workflow_path", RUNNER_WORKFLOWS, ids=lambda p: p.name)
@pytest.mark.parametrize("worktree_state", ["runner-files", "clean-tree"])
def test_failed_fetch_never_reports_no_change(
    tmp_path: Path, workflow_path: Path, worktree_state: str
) -> None:
    ctx = _setup_repo(tmp_path, workflow_path, reachable=False)
    commit_sha = _commit_agent_work(ctx["work"], message="agent fix must not be lost")
    if worktree_state == "runner-files":
        _write_runner_files(ctx["work"], ctx["agent"])

    result, outputs = _run_commit_step(ctx)

    assert result.returncode != 0, (
        f"{workflow_path.name} ({worktree_state}) succeeded instead of failing on unreachable "
        f"remote.\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    combined = f"{result.stdout}\n{result.stderr}"
    assert commit_sha in combined, f"Error output did not name commit {commit_sha}:\n{combined}"

    artifact_dir = Path(outputs.get("unpushed-commits-artifact", ""))
    assert artifact_dir.is_dir(), f"Expected preserved artifact directory, got outputs={outputs}"
    bundle = artifact_dir / "unpushed-commits.bundle"
    assert bundle.is_file(), f"Missing commit bundle in {artifact_dir}"
    heads = _git(ctx["work"], "bundle", "list-heads", str(bundle)).stdout
    assert commit_sha in heads
    assert (artifact_dir / "receipt.txt").is_file()
    assert commit_sha in (artifact_dir / "receipt.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("workflow_path", RUNNER_WORKFLOWS, ids=lambda p: p.name)
@pytest.mark.parametrize("agents_change", ["changed", "new"])
def test_commit_is_pushed_beside_a_changed_agents_file(
    tmp_path: Path, workflow_path: Path, agents_change: str
) -> None:
    ctx = _setup_repo(
        tmp_path,
        workflow_path,
        reachable=True,
        seed_agents_file=(agents_change == "changed"),
    )
    commit_sha = _commit_agent_work(ctx["work"], message="real agent commit")
    work: Path = ctx["work"]
    if agents_change == "changed":
        (work / "agents/bootstrap.md").write_text("# Updated bootstrap\n", encoding="utf-8")
    else:
        (work / "agents").mkdir(exist_ok=True)
        (work / "agents/new-bootstrap.md").write_text("# Brand new bootstrap\n", encoding="utf-8")

    result, outputs = _run_commit_step(ctx)

    assert result.returncode == 0, f"stderr:\n{result.stderr}\nstdout:\n{result.stdout}"
    assert outputs.get("changes-made") == "true"
    assert outputs.get("commit-sha") == commit_sha
    assert _git(ctx["remote"], "rev-parse", f"refs/heads/{BRANCH}").stdout.strip() == commit_sha
    assert len(_push_log_lines(ctx["remote"])) == 1
    tree = _git(ctx["remote"], "ls-tree", "-r", "--name-only", commit_sha).stdout.splitlines()
    assert "agents/new-bootstrap.md" not in tree
    if agents_change == "changed":
        assert _git(ctx["remote"], "show", f"{commit_sha}:agents/bootstrap.md").stdout == (
            "# Bootstrap\n"
        )


@pytest.mark.parametrize("workflow_path", RUNNER_WORKFLOWS, ids=lambda p: p.name)
@pytest.mark.parametrize("agents_change", ["changed", "new"])
def test_bootstrap_only_change_is_not_committed(
    tmp_path: Path, workflow_path: Path, agents_change: str
) -> None:
    ctx = _setup_repo(
        tmp_path,
        workflow_path,
        reachable=True,
        seed_agents_file=(agents_change == "changed"),
    )
    work: Path = ctx["work"]
    if agents_change == "changed":
        (work / "agents/bootstrap.md").write_text("# Updated bootstrap\n", encoding="utf-8")
    else:
        (work / "agents").mkdir(exist_ok=True)
        (work / "agents/new-bootstrap.md").write_text("# Brand new bootstrap\n", encoding="utf-8")

    result, outputs = _run_commit_step(ctx)

    assert result.returncode == 0, f"stderr:\n{result.stderr}\nstdout:\n{result.stdout}"
    assert outputs.get("changes-made") == "false"
    assert outputs.get("commit-sha") == ""
    assert outputs.get("files-changed") == "0"
    assert _git(ctx["remote"], "rev-parse", f"refs/heads/{BRANCH}").stdout.strip() == ctx["base"]
    assert _push_log_lines(ctx["remote"]) == []


@pytest.mark.parametrize("workflow_path", RUNNER_WORKFLOWS, ids=lambda p: p.name)
def test_runner_files_are_not_counted_as_changes(tmp_path: Path, workflow_path: Path) -> None:
    ctx = _setup_repo(tmp_path, workflow_path, reachable=True)
    _write_runner_files(ctx["work"], ctx["agent"])

    result, outputs = _run_commit_step(ctx)

    assert result.returncode == 0, f"stderr:\n{result.stderr}\nstdout:\n{result.stdout}"
    assert outputs.get("changes-made") == "false"
    assert outputs.get("commit-sha") == ""
    assert outputs.get("files-changed") == "0"
    assert _git(ctx["remote"], "rev-parse", f"refs/heads/{BRANCH}").stdout.strip() == ctx["base"]
    assert _push_log_lines(ctx["remote"]) == []


@pytest.mark.parametrize("workflow_path", RUNNER_WORKFLOWS, ids=lambda p: p.name)
@pytest.mark.parametrize("worktree_state", ["runner-files", "clean-tree"])
def test_reachable_remote_delivers_agent_commit_once(
    tmp_path: Path, workflow_path: Path, worktree_state: str
) -> None:
    ctx = _setup_repo(tmp_path, workflow_path, reachable=True)
    commit_sha = _commit_agent_work(ctx["work"], message="deliver once control")
    if worktree_state == "runner-files":
        _write_runner_files(ctx["work"], ctx["agent"])

    result, outputs = _run_commit_step(ctx)

    assert result.returncode == 0, f"stderr:\n{result.stderr}\nstdout:\n{result.stdout}"
    assert outputs.get("changes-made") == "true"
    assert outputs.get("commit-sha") == commit_sha
    assert _git(ctx["remote"], "rev-parse", f"refs/heads/{BRANCH}").stdout.strip() == commit_sha
    assert len(_push_log_lines(ctx["remote"])) == 1


@pytest.mark.parametrize("workflow_path", RUNNER_WORKFLOWS, ids=lambda p: p.name)
def test_missing_remote_branch_pushes_local_commits(tmp_path: Path, workflow_path: Path) -> None:
    ctx = _setup_repo(tmp_path, workflow_path, reachable=True, push_base_branch=False)
    commit_sha = _commit_agent_work(ctx["work"], message="first push to new branch")
    _write_runner_files(ctx["work"], ctx["agent"])

    result, outputs = _run_commit_step(ctx)

    assert result.returncode == 0, f"stderr:\n{result.stderr}\nstdout:\n{result.stdout}"
    assert outputs.get("changes-made") == "true"
    assert outputs.get("commit-sha") == commit_sha
    assert _git(ctx["remote"], "rev-parse", f"refs/heads/{BRANCH}").stdout.strip() == commit_sha
    assert len(_push_log_lines(ctx["remote"])) == 1


@pytest.mark.parametrize("workflow_path", RUNNER_WORKFLOWS, ids=lambda p: p.name)
def test_missing_remote_branch_counts_files_of_every_agent_commit(
    tmp_path: Path, workflow_path: Path
) -> None:
    ctx = _setup_repo(tmp_path, workflow_path, push_base_branch=False)
    _commit_agent_work(ctx["work"], message="first agent commit")
    (ctx["work"] / "src/other.py").write_text("OTHER = 1\n", encoding="utf-8")
    _git(ctx["work"], "add", "src/other.py")
    _git(ctx["work"], "commit", "-q", "-m", "second agent commit")

    result, outputs = _run_commit_step(ctx)

    assert result.returncode == 0, f"stderr:\n{result.stderr}\nstdout:\n{result.stdout}"
    assert outputs.get("files-changed") == "2"


@pytest.mark.parametrize("workflow_path", RUNNER_WORKFLOWS, ids=lambda p: p.name)
def test_staged_bootstrap_edit_does_not_block_a_waiting_commit(
    tmp_path: Path, workflow_path: Path
) -> None:
    ctx = _setup_repo(tmp_path, workflow_path)
    _commit_agent_work(ctx["work"])
    # The remote branch changed the same bootstrap file while the agent ran.
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(ctx["remote"]), str(other))
    _git(other, "config", "user.name", "Other")
    _git(other, "config", "user.email", "other@example.invalid")
    (other / "agents/bootstrap.md").write_text("# Remote edit\n", encoding="utf-8")
    _git(other, "commit", "-qam", "remote bootstrap edit")
    _git(other, "push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}")
    (ctx["work"] / "agents/bootstrap.md").write_text("# Agent edit\n", encoding="utf-8")
    _git(ctx["work"], "add", "agents/bootstrap.md")

    result, _outputs = _run_commit_step(ctx)

    assert result.returncode == 0, f"stderr:\n{result.stderr}\nstdout:\n{result.stdout}"
    branch = f"refs/heads/{BRANCH}"
    assert _git(ctx["remote"], "show", f"{branch}:src/app.py").stdout == "VALUE = 2\n"
    assert _git(ctx["remote"], "show", f"{branch}:agents/bootstrap.md").stdout == "# Remote edit\n"


@pytest.mark.parametrize("worktree_state", ["committed", "uncommitted"])
@pytest.mark.parametrize("start_sha", ["known", "missing"])
def test_codex_saves_work_when_the_pull_request_closes_before_the_push(
    tmp_path: Path, worktree_state: str, start_sha: str
) -> None:
    ctx = _setup_repo(tmp_path, WORKFLOWS_DIR / "reusable-codex-run.yml")
    if worktree_state == "committed":
        _commit_agent_work(ctx["work"])
    else:
        (ctx["work"] / "src/app.py").write_text("VALUE = 2\n", encoding="utf-8")

    env = {"PUSH_CODEX_BRANCH": "exit 78"}
    if start_sha == "missing":
        env["START_SHA"] = ""
    result, outputs = _run_commit_step(ctx, **env)

    assert _push_log_lines(ctx["remote"]) == []
    if start_sha == "missing":
        assert result.returncode != 0, "nothing was published or saved, so the run must fail"
        assert "artifact" not in outputs
        return
    assert result.returncode == 0, f"stderr:\n{result.stderr}\nstdout:\n{result.stdout}"
    assert outputs["artifact"] == "blocked-delivery-1-1"
    assert "blocking=publication_skipped drainable=blocked_delivery_artifact" in result.stdout
    bundle = ctx["runner_temp"] / "codex-blocked-delivery/commits.bundle"
    restored = tmp_path / "restored"
    _git(tmp_path, "clone", "-q", str(ctx["remote"]), str(restored))
    _git(restored, "fetch", "-q", str(bundle), "HEAD")
    assert _git(restored, "show", "FETCH_HEAD:src/app.py").stdout == "VALUE = 2\n"


def test_codex_uploads_what_the_commit_step_saved() -> None:
    doc = yaml.safe_load((WORKFLOWS_DIR / "reusable-codex-run.yml").read_text(encoding="utf-8"))
    steps = next(iter(doc["jobs"].values()))["steps"]
    names = [step.get("name") for step in steps]
    commit = _load_commit_step(WORKFLOWS_DIR / "reusable-codex-run.yml")
    upload = steps[names.index("Upload delivery blocked during publication")]
    assert names.index(upload["name"]) > names.index(commit["name"])
    assert upload["if"] == "always() && steps.commit.outputs.artifact != ''"
    assert upload["with"]["name"] == "${{ steps.commit.outputs.artifact }}"
    folder = commit["env"]["BLOCKED_DELIVERY_DIR"]
    assert upload["with"]["path"] == f"${{{{ runner.temp }}}}/{folder}/"
