"""Reusable Python CI survives one transient ``setup-uv`` failure (#6109).

Workflows-Integration-Tests run 51450232827 failed at ``Typecheck only (3.14) / typecheck-mypy``
step ``Install uv``: setup-uv timed out after 5s fetching its uv version manifest from
raw.githubusercontent.com. Every job in ``reusable-10-ci-python.yml`` that installs uv must tolerate
one such blip by retrying the install once.
"""

from __future__ import annotations

import shlex
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "reusable-10-ci-python.yml"
RETRY_CONDITION = "${{ steps.setup-uv.outcome == 'failure' }}"
UV_JOBS = ("lint-format", "lint-ruff", "typecheck-mypy", "tests")


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _setup_uv_steps(steps: list[dict]) -> list[tuple[int, dict]]:
    return [
        (index, step)
        for index, step in enumerate(steps)
        if str(step.get("uses", "")).startswith("astral-sh/setup-uv@")
    ]


def test_every_uv_install_retries_once_after_failure() -> None:
    workflow = _workflow()
    workflow_run_defaults = workflow.get("defaults", {}).get("run", {})
    jobs_with_uv = set()
    for job_name, job in workflow["jobs"].items():
        steps = job.get("steps") or []
        uv_steps = _setup_uv_steps(steps)
        if not uv_steps:
            continue
        jobs_with_uv.add(job_name)
        assert len(uv_steps) == 2, f"{job_name}: expected first attempt + one retry"
        (first_index, first), (retry_index, retry) = uv_steps

        assert first.get("id") == "setup-uv", job_name
        assert first.get("continue-on-error") is True, job_name
        assert first.get("if") is None, f"{job_name}: first attempt must always run"

        assert (
            retry_index == first_index + 2
        ), f"{job_name}: wait and retry must immediately follow the first attempt"
        wait = steps[first_index + 1]
        assert shlex.split(wait.get("run", "")) == [
            "sleep",
            "15",
        ], f"{job_name}: wait 15 seconds before retrying setup-uv"
        job_run_defaults = job.get("defaults", {}).get("run", {})
        wait_shell = wait.get("shell") or job_run_defaults.get("shell")
        wait_shell = wait_shell or workflow_run_defaults.get("shell", "bash")
        assert wait_shell in {"bash", "sh"}, f"{job_name}: run the retry delay in a POSIX shell"
        assert wait.get("if") == RETRY_CONDITION, f"{job_name}: wait must follow a failure"
        assert retry.get("if") == RETRY_CONDITION, f"{job_name}: retry must follow a failure"
        assert retry["uses"] == first["uses"], f"{job_name}: retry must use the same pin"
        assert (
            retry.get("continue-on-error", False) is False
        ), f"{job_name}: a second failure must fail the job"
        assert (
            job.get("continue-on-error", False) is False
        ), f"{job_name}: the workflow must report the failed job after the retry is exhausted"
        assert (first.get("with") or {}).get("enable-cache") is False, job_name
        assert retry.get("with") == first.get("with"), f"{job_name}: retry must use the same inputs"

    assert set(UV_JOBS) <= jobs_with_uv


@pytest.mark.parametrize("job_name", UV_JOBS)
def test_uv_setup_must_succeed_before_cache_restore_and_dependency_installation(
    job_name: str,
) -> None:
    steps = _workflow()["jobs"][job_name]["steps"]
    retry_index, _ = _setup_uv_steps(steps)[-1]
    cache_index = next(
        index for index, step in enumerate(steps) if step.get("name") == "Cache uv artifacts"
    )
    dependency_index = next(
        index for index, step in enumerate(steps) if step.get("name") == "Install dependencies"
    )
    assert retry_index < cache_index < dependency_index

    # GitHub Actions applies an implicit success() check to both of these conditions.
    assert steps[cache_index].get("if") == "${{ inputs.cache }}"
    assert "if" not in steps[dependency_index]
