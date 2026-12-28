"""Detect GitHub Actions jobs that do no real work (echo-only run steps)."""

from __future__ import annotations

import re
from typing import Any

_ECHO_LINE = re.compile(r"^echo\b")
_CMD_SPLIT = re.compile(r"\s*&&\s*|\s*\|\|\s*|\s*;\s*")


def _logical_run_lines(script: str) -> list[str]:
    logical: list[str] = []
    pending = ""
    for raw in script.splitlines():
        line = raw.rstrip()
        if pending:
            if line.endswith("\\"):
                pending += line[:-1].rstrip() + " "
                continue
            pending += line
            logical.append(pending)
            pending = ""
            continue
        if line.endswith("\\"):
            pending = line[:-1].rstrip() + " "
            continue
        logical.append(line)
    if pending:
        logical.append(pending)
    return logical


def _command_fragment_is_echo_only(fragment: str) -> bool:
    stripped = fragment.strip()
    if not stripped or stripped.startswith("#"):
        return True
    return bool(_ECHO_LINE.match(stripped))


def run_script_is_echo_only(script: str) -> bool:
    """Return True when every non-comment command in a run script is an echo command."""
    if not script or not script.strip():
        return True
    for line in _logical_run_lines(script):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        for fragment in _CMD_SPLIT.split(stripped):
            if not _command_fragment_is_echo_only(fragment):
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
