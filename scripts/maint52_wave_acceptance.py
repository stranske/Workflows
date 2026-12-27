#!/usr/bin/env python3
"""Pure helpers for Maint 52 paired live-wave acceptance (Workflows#6115)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

# Landed in #6110; acceptance cares about the first live wave strictly after this SHA.
PAIRED_WAVE_ANCHOR_SHA = "43d41d38b143e7ba8b74af9436af4ac9dde9d2dd"
PAIRED_WAVE_ANCHOR_ISO = "2026-12-23T22:59:33Z"

# Schedule and autofix-versions.env push are live; workflow_dispatch is excluded.
LIVE_WAVE_EVENTS = frozenset({"schedule", "push"})

REQUIRED_SUCCESS_JOBS = (
    "Prepare version sync",
    "Sync stranske/Travel-Plan-Permission",
    "Sync paired stranske/trip-planner",
)


def job_conclusions(jobs: Iterable[dict[str, Any]]) -> dict[str, str | None]:
    return {str(job["name"]): job.get("conclusion") for job in jobs}


def live_wave_job_outcomes(jobs: Iterable[dict[str, Any]]) -> dict[str, str | None]:
    conclusions = job_conclusions(jobs)
    return {name: conclusions.get(name) for name in REQUIRED_SUCCESS_JOBS}


def live_wave_meets_acceptance(
    *,
    event: str,
    run_conclusion: str | None,
    jobs: Iterable[dict[str, Any]],
) -> bool:
    if event not in LIVE_WAVE_EVENTS:
        return False
    if run_conclusion != "success":
        return False
    outcomes = live_wave_job_outcomes(jobs)
    return all(outcome == "success" for outcome in outcomes.values())


def first_live_wave_run_after_anchor(
    runs: Iterable[dict[str, Any]],
) -> dict[str, Any] | None:
    """First completed schedule/push run at or after the anchor commit time (newest first)."""
    candidates = [
        run
        for run in runs
        if str(run.get("event")) in LIVE_WAVE_EVENTS
        and str(run.get("created_at", "")) >= PAIRED_WAVE_ANCHOR_ISO
        and run.get("conclusion") in {"success", "failure", "cancelled", "timed_out"}
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda run: str(run.get("created_at")))
