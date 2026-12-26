"""A setup failure before the agent starts must reach the round summary with its cause.

stranske/Workflows#5901: the keepalive classifier reads the runner's final-message-summary. When a step
before the CLI failed (trip-planner's `pip install -e .` on 2026-12-06..10, an Orchestrator merge-conflict
step on 2026-12-10), codex passed an empty summary, gemini blamed sign-in, muse blamed CLI/sandbox setup and
claude ran a CLI that was never installed ("claude: command not found"). 11 of 11 sampled jobs.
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
# Run steps that use always() and so run after a setup failure; they report its cause when they cannot run.
ALWAYS_RUN = ("claude", "cursor", "gemini", "muse")
PIP_ERROR = "ERROR: Package 'demo' requires a different Python: 3.14.10 not in '<3.16,>=3.15'"


def _shared_script(run: str) -> str:
    """The step runs a shared script from the .workflows-lib checkout; run this repo's copy of it."""
    assert run.startswith("bash .workflows-lib/scripts/runner_lib/"), run
    parts = shlex.split(run)
    assert len(parts) == 2 and parts[0] == "bash", run
    relative = parts[1].removeprefix(".workflows-lib/")
    return f"bash {shlex.quote(str(ROOT / relative))}"


def _job(agent: str) -> dict:
    workflow = yaml.safe_load((WORKFLOWS / f"reusable-{agent}-run.yml").read_text())
    return workflow["jobs"][agent]


def _step_index(job: dict, step_id: str) -> int:
    matches = [i for i, step in enumerate(job["steps"]) if step.get("id") == step_id]
    assert len(matches) == 1, f"missing or duplicate step id: {step_id}"
    return matches[0]


def _run_install_step(agent: str, tmp_path: Path, failing: bool) -> tuple[int, str]:
    job = _job(agent)
    script = _shared_script(job["steps"][_step_index(job, "install_python")]["run"])
    repo = tmp_path / "repo"
    shim = tmp_path / "bin"
    repo.mkdir()
    shim.mkdir()
    (repo / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    # `python -m pip install -e ...` fails like trip-planner's did; every other pip call succeeds.
    (shim / "python").write_text(
        "#!/usr/bin/env bash\n"
        'for arg in "$@"; do\n'
        '  if [ "$arg" = "-e" ] && [ "$FAIL_EDITABLE" = "1" ]; then\n'
        f'    echo "{PIP_ERROR}" >&2\n'
        "    exit 1\n"
        "  fi\n"
        "done\n"
        "exit 0\n",
        encoding="utf-8",
    )
    (shim / "python").chmod(0o755)
    output = tmp_path / "github_output"
    output.write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "PATH": f"{shim}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_OUTPUT": str(output),
        "RUNNER_TEMP": str(tmp_path),
        "FAIL_EDITABLE": "1" if failing else "0",
    }
    completed = subprocess.run(
        ["bash", "-c", script], cwd=repo, env=env, capture_output=True, text=True, check=False
    )
    return completed.returncode, output.read_text(encoding="utf-8")


@pytest.mark.parametrize("agent", AGENTS, ids=lambda agent: f"reusable-{agent}-run.yml")
def test_install_step_records_pip_error(agent: str, tmp_path: Path) -> None:
    status, output = _run_install_step(agent, tmp_path, failing=True)
    assert status != 0, "a failed editable install must still fail the step"
    assert "error=ERROR: Package 'demo' requires a different Python" in output, output


@pytest.mark.parametrize("agent", AGENTS, ids=lambda agent: f"reusable-{agent}-run.yml")
def test_install_step_writes_no_error_when_it_succeeds(agent: str, tmp_path: Path) -> None:
    status, output = _run_install_step(agent, tmp_path, failing=False)
    assert status == 0
    assert "error=" not in output


@pytest.mark.parametrize("agent", AGENTS, ids=lambda agent: f"reusable-{agent}-run.yml")
def test_setup_failure_reaches_final_message_summary(agent: str, tmp_path: Path) -> None:
    job = _job(agent)
    setup = job["steps"][_step_index(job, "setup_failure")]
    run_index = _step_index(job, f"run_{agent}")
    assert _step_index(job, "install_python") < _step_index(job, "setup_failure") == run_index - 1
    assert setup["if"] == "failure()"
    assert setup["env"]["INSTALL_ERROR"] == "${{ steps.install_python.outputs.error }}"

    # The step's own script turns the install error into the summary.
    output = tmp_path / "github_output"
    env = {
        **os.environ,
        "GITHUB_OUTPUT": str(output),
        "INSTALL_ERROR": PIP_ERROR,
        "PREFLIGHT_DETAIL": "",
    }
    subprocess.run(["bash", "-c", setup["run"]], env=env, check=True)
    assert output.read_text(encoding="utf-8").strip() == (
        f"summary=Setup failed before the agent started: {PIP_ERROR}"
    )

    # The job output falls back to it when the run step never set a summary (codex, cursor: skipped).
    summary_output = " ".join(job["outputs"]["final-message-summary"].split())
    assert summary_output == (
        f"${{{{ steps.run_{agent}.outputs.final-message-summary || steps.setup_failure.outputs.summary }}}}"
    )

    if agent in ALWAYS_RUN:
        run_env = job["steps"][run_index]["env"]
        # The setup cause comes first, ahead of fallbacks that name a step that did not fail.
        assert run_env["PREFLIGHT_ERROR"].startswith("${{ steps.setup_failure.outputs.summary ||")


@pytest.mark.parametrize("agent", ALWAYS_RUN, ids=lambda agent: f"reusable-{agent}-run.yml")
def test_setup_failure_blocks_agent_only_when_cli_cannot_be_ready(agent: str) -> None:
    """A failed earlier step blocks the agent only when its preflight is skipped by that failure.

    #5904 made every earlier failure block the run step. Cursor's preflight runs after a failure
    (!cancelled()), so its CLI is ready, and on 2026-12-12 Orchestrator#1717 lost its merge-conflict
    rounds: "Surface merge conflicts" failed and Cursor, which had resolved the conflict itself before,
    no longer ran. Where preflight is skipped by an earlier failure, the CLI is never ready, so the run
    step must fail closed with the setup cause instead of running an uninstalled CLI.
    """
    job = _job(agent)
    preflight_if = str(job["steps"][_step_index(job, "preflight")].get("if", ""))
    gate = job["steps"][_step_index(job, f"run_{agent}")]["env"]["PREFLIGHT_MISSING"]
    if "!cancelled()" in preflight_if or "always()" in preflight_if:
        assert "setup_failure" not in gate
        # A failure at or before prompt assembly (install, prompt integrity) skips or fails the prompt
        # step; the agent must not run on a missing or rejected prompt.
        assert "steps.prompt.outcome != 'success'" in gate
    else:
        assert "steps.setup_failure.outputs.summary != ''" in gate
