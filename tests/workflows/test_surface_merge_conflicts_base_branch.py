"""The "Surface merge conflicts" step must merge the right base branch on a dispatched keepalive round.

On 2026-12-12 every keepalive-dispatch merge-conflict round on stranske/Orchestrator#1717 failed in this step with
"could not determine base branch automatically.": workflow_dispatch has no GITHUB_BASE_REF, agents-81 passes
base_ref only to the Codex runner, and actions/checkout creates no origin/HEAD. Claude, Gemini and Muse then skip
their CLI, and the round ends red even when Cursor resolves the conflict itself.

With a target PR the step must merge that PR's own base, and stop if it cannot read it: merging the default
branch into a PR that targets another branch would publish unrelated changes to it.
"""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
AGENTS = ("codex", "claude", "cursor", "gemini", "muse")
IDENTITY = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")


def _shared_script(run: str) -> str:
    """The step runs a shared script from the .workflows-lib checkout; run this repo's copy of it."""
    assert run.startswith("bash .workflows-lib/scripts/runner_lib/"), run
    parts = shlex.split(run)
    assert len(parts) == 2 and parts[0] == "bash", run
    relative = parts[1].removeprefix(".workflows-lib/")
    return f"bash {shlex.quote(str(ROOT / relative))}"


def _surface_step(agent: str) -> dict:
    workflow = yaml.safe_load((WORKFLOWS / f"reusable-{agent}-run.yml").read_text())
    steps = [
        s for s in workflow["jobs"][agent]["steps"] if s.get("name") == "Surface merge conflicts"
    ]
    assert len(steps) == 1
    return steps[0]


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return done.stdout


def _commit(cwd: Path, files: dict[str, str], message: str) -> None:
    for name, text in files.items():
        (cwd / name).write_text(text)
    _git(cwd, "add", *files)
    _git(cwd, *IDENTITY, "commit", "-q", "-m", message)


def _checkout_like_actions(tmp_path: Path) -> Path:
    """Origin: default branch `trunk`, and `release` one commit ahead with its own changes. The work tree is
    fetched the way actions/checkout does it: only the checked-out branch, and no origin/HEAD."""
    seed = tmp_path / "seed"
    seed.mkdir()
    _git(seed, "init", "-q", "-b", "trunk")
    _commit(seed, {"shared.txt": "base\n"}, "base")
    _git(seed, "checkout", "-q", "-b", "release")
    _commit(seed, {"shared.txt": "release\n", "release.txt": "release only\n"}, "release")
    _git(seed, "checkout", "-q", "trunk")
    origin = tmp_path / "origin.git"
    _git(tmp_path, "clone", "-q", "--bare", str(seed), str(origin))
    work = tmp_path / "work"
    work.mkdir()
    _git(work, "init", "-q", "-b", "feature")
    _git(work, "remote", "add", "origin", str(origin))
    _git(work, "fetch", "-q", "origin", "+refs/heads/trunk:refs/remotes/origin/trunk")
    _git(work, "checkout", "-q", "-B", "feature", "origin/trunk")
    # Git 2.48+ creates origin/HEAD on fetch; the runner's checkout had none (Orchestrator run 48936619278).
    subprocess.run(
        ["git", "symbolic-ref", "--delete", "refs/remotes/origin/HEAD"],
        cwd=work,
        capture_output=True,
    )
    probe = subprocess.run(
        ["git", "symbolic-ref", "refs/remotes/origin/HEAD"], cwd=work, capture_output=True
    )
    assert probe.returncode != 0
    return work


def _run_step(
    agent: str,
    tmp_path: Path,
    *,
    pr_number: str,
    gh_base: str | None,
    feature_files: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str], Path]:
    work = _checkout_like_actions(tmp_path)
    if feature_files:
        _commit(work, feature_files, "feature")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    answer = f'echo "{gh_base}"; exit 0' if gh_base else "exit 1"
    gh.write_text(
        '#!/bin/sh\nif [ "$*" = "pr view 17 --repo stranske/demo --json baseRefName --jq .baseRefName" ]; '
        "then " + answer + "; fi\nexit 1\n"
    )
    gh.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_BASE_REF"}
    env.update(
        PATH=f"{bin_dir}{os.pathsep}{env['PATH']}",
        WORKFLOW_BASE_REF="",
        PR_NUMBER=pr_number,
        GH_TOKEN="dummy-token",
        GITHUB_REPOSITORY="stranske/demo",
    )
    script = _shared_script(_surface_step(agent)["run"])
    result = subprocess.run(
        ["bash", "-c", script], cwd=work, env=env, capture_output=True, text=True
    )
    return result, work


@pytest.mark.parametrize("agent", AGENTS, ids=lambda agent: f"reusable-{agent}-run.yml")
def test_surface_step_uses_remote_default_branch_without_origin_head(
    agent: str, tmp_path: Path
) -> None:
    """No target PR, no base_ref and no origin/HEAD: the remote's default branch is merged."""
    result, work = _run_step(agent, tmp_path, pr_number="", gh_base=None)
    assert result.returncode == 0, result.stderr
    assert "Using base branch 'trunk'" in result.stdout
    assert not (work / "release.txt").exists()


@pytest.mark.parametrize("agent", AGENTS, ids=lambda agent: f"reusable-{agent}-run.yml")
def test_surface_step_merges_the_pull_request_base(agent: str, tmp_path: Path) -> None:
    """A PR that targets `release` gets `release` merged into the workspace, not the default branch."""
    result, work = _run_step(agent, tmp_path, pr_number="17", gh_base="release")
    assert result.returncode == 0, result.stderr
    assert "Using base branch 'release'" in result.stdout
    assert (work / "release.txt").read_text() == "release only\n"


@pytest.mark.parametrize("agent", AGENTS, ids=lambda agent: f"reusable-{agent}-run.yml")
def test_surface_step_stops_when_the_pull_request_base_is_unreadable(
    agent: str, tmp_path: Path
) -> None:
    """A target PR whose base cannot be read stops the step instead of merging the default branch."""
    result, work = _run_step(agent, tmp_path, pr_number="17", gh_base=None)
    assert result.returncode != 0
    assert "could not read the base branch of PR #17" in result.stderr
    assert "Using base branch" not in result.stdout
    assert not (work / ".git" / "MERGE_HEAD").exists()


@pytest.mark.parametrize("agent", AGENTS, ids=lambda agent: f"reusable-{agent}-run.yml")
def test_surface_step_leaves_conflicts_for_the_agent(agent: str, tmp_path: Path) -> None:
    """A conflicting base merge is the expected case: the step succeeds and leaves the unmerged file."""
    result, work = _run_step(
        agent,
        tmp_path,
        pr_number="17",
        gh_base="release",
        feature_files={"shared.txt": "feature\n"},
    )
    assert result.returncode == 0, result.stderr
    assert "Merge conflicts detected" in result.stdout
    unmerged = _git(work, "diff", "--name-only", "--diff-filter=U").split()
    assert unmerged == ["shared.txt"]


@pytest.mark.parametrize("agent", AGENTS, ids=lambda agent: f"reusable-{agent}-run.yml")
def test_surface_step_passes_the_pr_number_and_token(agent: str) -> None:
    env = _surface_step(agent)["env"]
    assert env["PR_NUMBER"] == "${{ inputs.pr_number }}"
    assert env["GH_TOKEN"] == "${{ github.token }}"
