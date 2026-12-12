"""The "Surface merge conflicts" step must find the base branch on a dispatched keepalive round.

On 2026-12-12 every keepalive-dispatch merge-conflict round on stranske/Orchestrator#1717 failed in this step with
"could not determine base branch automatically.": workflow_dispatch has no GITHUB_BASE_REF, agents-81 passes
base_ref only to the Codex runner, and actions/checkout creates no origin/HEAD. Claude, Gemini and Muse then skip
their CLI, and the round ends red even when Cursor resolves the conflict itself.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
AGENTS = ("codex", "claude", "cursor", "gemini", "muse")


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


def _checkout_like_actions(tmp_path: Path) -> Path:
    """An origin whose default branch is `trunk` (with a `release` branch), fetched the way actions/checkout does."""
    seed = tmp_path / "seed"
    seed.mkdir()
    _git(seed, "init", "-q", "-b", "trunk")
    _git(
        seed,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.invalid",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "base",
    )
    _git(seed, "branch", "release")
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
    # The precondition that broke the step: no origin/HEAD in the work tree.
    probe = subprocess.run(
        ["git", "symbolic-ref", "refs/remotes/origin/HEAD"], cwd=work, capture_output=True
    )
    assert probe.returncode != 0
    return work


def _run_step(agent: str, tmp_path: Path, gh_base: str | None) -> subprocess.CompletedProcess[str]:
    work = _checkout_like_actions(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    answer = f'echo "{gh_base}"; exit 0' if gh_base else "exit 1"
    gh.write_text(
        '#!/bin/sh\nif [ "$*" = "pr view 17 --repo stranske/demo --json baseRefName --jq .baseRefName" ]; then '
        + answer
        + "; fi\nexit 1\n"
    )
    gh.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_BASE_REF"}
    env.update(
        PATH=f"{bin_dir}{os.pathsep}{env['PATH']}",
        WORKFLOW_BASE_REF="",
        PR_NUMBER="17",
        GH_TOKEN="dummy-token",
        GITHUB_REPOSITORY="stranske/demo",
    )
    script = _surface_step(agent)["run"]
    return subprocess.run(["bash", "-c", script], cwd=work, env=env, capture_output=True, text=True)


@pytest.mark.parametrize("agent", AGENTS, ids=lambda agent: f"reusable-{agent}-run.yml")
def test_surface_step_uses_remote_default_branch_without_origin_head(
    agent: str, tmp_path: Path
) -> None:
    """The PR lookup fails, there is no base_ref and no origin/HEAD: the remote's default branch is used."""
    result = _run_step(agent, tmp_path, gh_base=None)
    assert result.returncode == 0, result.stderr
    assert "Using base branch 'trunk'" in result.stdout


@pytest.mark.parametrize("agent", AGENTS, ids=lambda agent: f"reusable-{agent}-run.yml")
def test_surface_step_prefers_the_pull_request_base(agent: str, tmp_path: Path) -> None:
    """A PR that targets a branch other than the default merges from that branch."""
    result = _run_step(agent, tmp_path, gh_base="release")
    assert result.returncode == 0, result.stderr
    assert "Using base branch 'release'" in result.stdout


@pytest.mark.parametrize("agent", AGENTS, ids=lambda agent: f"reusable-{agent}-run.yml")
def test_surface_step_passes_the_pr_number_and_token(agent: str) -> None:
    env = _surface_step(agent)["env"]
    assert env["PR_NUMBER"] == "${{ inputs.pr_number }}"
    assert env["GH_TOKEN"] == "${{ github.token }}"
