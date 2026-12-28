"""Detect GitHub Actions jobs that do no real work (echo-only run steps)."""

from __future__ import annotations

import re
from typing import Any

_ECHO_LINE = re.compile(r"^echo\b")


def run_script_is_echo_only(script: str) -> bool:
    """Return True when every non-comment line in a run script is an echo command."""
    if not script or not script.strip():
        return True
    for line in script.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not _ECHO_LINE.match(stripped):
            return False
    return True


def step_has_substance(step: dict[str, Any]) -> bool:
    if step.get("uses"):
        return True
    run = step.get("run")
    if run is None:
        return False
    return not run_script_is_echo_only(str(run))


def job_has_substance(job: dict[str, Any]) -> bool:
    if job.get("uses"):
        return True
    steps = job.get("steps") or []
    if not steps:
        return False
    return any(step_has_substance(step) for step in steps)


def placeholder_job_names(jobs: dict[str, Any]) -> list[str]:
    return sorted(name for name, job in jobs.items() if not job_has_substance(job))
