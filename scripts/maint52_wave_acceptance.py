#!/usr/bin/env python3
"""Pure helpers for Maint 52 paired live-wave acceptance (Workflows#6115)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

# Landed in #6110; acceptance cares about the first live wave strictly after this SHA.
PAIRED_WAVE_ANCHOR_SHA = "43d41d38b143e7ba8b74af9436af4ac9dde9d2dd"
PAIRED_WAVE_ANCHOR_ISO = "2026-12-23T22:59:33Z"

# Schedule and autofix-versions.env push are live; workflow_dispatch is excluded.
LIVE_WAVE_EVENTS = frozenset({"schedule", "push"})
# From maint-52-sync-dev-versions.yml schedule trigger (weekly Sundays 05:00 UTC).
LIVE_WAVE_SCHEDULE_CRON = "0 5 * * 0"
# Landed in #6371; run 52060180450 (pre-fix) failed ``sync_uv_age_limit`` on ``[tool.uv.pip]``-only consumers.
UV_AGE_LIMIT_UV_PIP_FIX_SHA = "f557c44eeb2f69f7b9ffe5f6299adb66897756e3"
# Merge time of #6371 on main (UTC); schedule/push runs before this cannot include the fix.
UV_AGE_LIMIT_UV_PIP_FIX_ISO = "2026-12-27T16:48:32Z"

GH_RUN_LIST_JSON_KEYS = (
    "databaseId",
    "conclusion",
    "event",
    "headSha",
    "createdAt",
)

REQUIRED_SUCCESS_JOBS = (
    "Prepare version sync",
    "Sync stranske/Travel-Plan-Permission",
    "Sync paired stranske/trip-planner",
)

PAIR_CONSUMER_JOB = REQUIRED_SUCCESS_JOBS[2]
DEFAULT_PIN_ENV_KEY = "TPP_PINNED_REF"
DEFAULT_SNAPSHOT_PREFIX = "tests/fixtures/tpp_dev_pins/"

_PAIR_ADVANCED_RE = re.compile(
    r"dev-pin pairing: advanced .+ \((?P<pin_key>[A-Za-z_][A-Za-z0-9_]*)\):"
)
_PAIR_DEFERRED_RE = re.compile(r"dev-pin pairing: DEFERRED ")
_PAIR_CO_RESOLVES_RE = re.compile(r"dev-pin pairing: .+ co-resolves; blocking=0")
_WAVE_DEFERRED_WARNING_RE = re.compile(
    r"Dev-tool wave deferred for "
    r"(?P<repo>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+) "
    r"until its configured producer default-branch HEAD co-resolves"
)


def run_created_at(run: Mapping[str, Any]) -> str:
    """``created_at`` from REST or ``createdAt`` from ``gh run list --json``."""
    value = run.get("created_at", run.get("createdAt"))
    return str(value or "")


def run_created_before_uv_pip_fix(run: Mapping[str, Any]) -> bool:
    """Whether a Maint 52 live run started before the #6371 uv.pip age-limit fix landed."""
    created = run_created_at(run)
    return bool(created) and created < UV_AGE_LIMIT_UV_PIP_FIX_ISO


def run_head_sha(run: Mapping[str, Any]) -> str:
    for key in ("headSha", "head_sha"):
        value = run.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def runs_as_gh_run_list_json(runs: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Shape REST/gh runs for ``gh run list --json databaseId,conclusion,event,headSha,createdAt``."""
    rows: list[dict[str, Any]] = []
    for run in runs:
        run_id = run_database_id(run)
        if run_id is None:
            continue
        rows.append(
            {
                "databaseId": run_id,
                "conclusion": run.get("conclusion"),
                "event": run.get("event"),
                "headSha": run_head_sha(run),
                "createdAt": run_created_at(run),
            }
        )
    return rows


def run_database_id(run: Mapping[str, Any]) -> int | None:
    for key in ("databaseId", "database_id", "id"):
        value = run.get(key)
        if isinstance(value, int):
            return value
    return None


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


_COMPLETED_LIVE_CONCLUSIONS = frozenset({"success", "failure", "cancelled", "timed_out"})


def post_anchor_live_runs(runs: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Completed schedule/push Maint 52 runs at or after the #6110 anchor time."""
    return [
        run
        for run in runs
        if str(run.get("event")) in LIVE_WAVE_EVENTS
        and run_created_at(run) >= PAIRED_WAVE_ANCHOR_ISO
        and run.get("conclusion") in _COMPLETED_LIVE_CONCLUSIONS
    ]


def first_live_wave_run_after_anchor(
    runs: Iterable[dict[str, Any]],
) -> dict[str, Any] | None:
    """Newest completed schedule/push run at or after the anchor (including failures)."""
    candidates = post_anchor_live_runs(runs)
    if not candidates:
        return None
    return max(candidates, key=run_created_at)


def accepting_live_wave_run_after_anchor(
    runs: Iterable[dict[str, Any]],
    *,
    jobs_for_run: Mapping[int, Iterable[dict[str, Any]]],
) -> dict[str, Any] | None:
    """Earliest post-anchor schedule/push run whose three core jobs all succeeded."""
    by_id = jobs_for_run
    for run in sorted(post_anchor_live_runs(runs), key=run_created_at):
        run_id = run_database_id(run)
        if run_id is None:
            continue
        jobs = by_id.get(run_id)
        if jobs is None:
            continue
        if live_wave_meets_acceptance(
            event=str(run.get("event", "")),
            run_conclusion=run.get("conclusion"),
            jobs=jobs,
        ):
            return run
    return None


def _workflow_deferred_warning_matches(log_text: str) -> bool:
    """Workflow ``::warning::`` deferred line with a concrete consumer slug (not a shell template)."""
    for match in _WAVE_DEFERRED_WARNING_RE.finditer(log_text):
        repo = match.group("repo")
        if "$" in repo or repo.startswith("echo"):
            continue
        start = match.start()
        prefix = log_text[max(0, start - 12) : start]
        if 'echo "' in prefix or "echo '" in prefix:
            continue
        return True
    return False


def classify_pair_job_log(log_text: str) -> str:
    """Classify ``pair_dev_pin_wave.py`` output embedded in a Maint 52 paired job log."""
    if _PAIR_ADVANCED_RE.search(log_text):
        return "advanced"
    if _PAIR_CO_RESOLVES_RE.search(log_text):
        return "co_resolves"
    if _PAIR_DEFERRED_RE.search(log_text):
        return "deferred"
    if _workflow_deferred_warning_matches(log_text):
        return "deferred"
    return "unknown"


def pair_job_log_meets_inspection(
    log_text: str,
    *,
    pin_env_key: str = DEFAULT_PIN_ENV_KEY,
    snapshot_prefix: str = DEFAULT_SNAPSHOT_PREFIX,
) -> bool:
    """Task #6115 paired-job log check: advance pin + snapshot or defer (exit 3)."""
    outcome = classify_pair_job_log(log_text)
    if outcome == "deferred":
        return True
    if outcome == "co_resolves":
        return True
    if outcome == "advanced":
        advanced = _PAIR_ADVANCED_RE.search(log_text)
        pin_ok = advanced is not None and advanced.group("pin_key") == pin_env_key
        return pin_ok and snapshot_prefix in log_text
    return False


_TASK1_MARKER = "confirm the next 1 completed live run"
_AC1_MARKER = "show the next 1 completed live wave after commit"
_CHECKBOX_RE = re.compile(r"^(- \[[ xX]\]) ")


def _set_checkbox(line: str, checked: bool) -> str:
    match = _CHECKBOX_RE.match(line)
    if not match:
        return line
    prefix = "- [x] " if checked else "- [ ] "
    return prefix + line[match.end() :]


def live_wave_blocking_context(report: Mapping[str, Any]) -> str | None:
    """Operator-facing note when task-1 live wave acceptance is not met yet."""
    if report.get("live_wave_meets_acceptance"):
        return None
    lines = [
        "No completed schedule/push Maint 52 wave after the #6110 anchor meets acceptance.",
        (
            "Live triggers: push to `main` changing `.github/workflows/autofix-versions.env`, "
            f"or weekly cron `{LIVE_WAVE_SCHEDULE_CRON}` (Sundays 05:00 UTC). "
            "`workflow_dispatch` is excluded."
        ),
    ]
    inspected = report.get("inspected_run_id") or report.get("newest_post_anchor_run_id")
    if inspected is not None:
        outcomes = report.get("job_outcomes") or {}
        paired = outcomes.get(PAIR_CONSUMER_JOB)
        lines.append(
            f"Newest post-anchor live run `{inspected}` "
            f"(paired job: {paired!r}) must be fully succeeded or superseded."
        )
        if paired == "failure":
            lines.append(
                "Paired-stage failures on `[tool.uv.pip]`-only consumers were fixed in #6371 "
                f"(`{UV_AGE_LIMIT_UV_PIP_FIX_SHA[:12]}`); the next schedule/push wave must run "
                "at or after that commit."
            )
            candidate_created = report.get("candidate_created_at")
            if (
                isinstance(candidate_created, str)
                and candidate_created < UV_AGE_LIMIT_UV_PIP_FIX_ISO
            ):
                lines.append(
                    f"Inspected run started at `{candidate_created}` (before #6371 landed at "
                    f"`{UV_AGE_LIMIT_UV_PIP_FIX_ISO}`). Merge a noop refresh to "
                    "`.github/workflows/autofix-versions.env` on `main` or wait for the next "
                    f"Sunday cron `{LIVE_WAVE_SCHEDULE_CRON}` to re-run paired sync with the fix."
                )
    return "\n".join(lines)


def pr_body_with_live_wave_gate_state(
    body: str,
    *,
    live_wave_meets_acceptance: bool,
) -> str:
    """Toggle PR task-1 / AC-1 checkboxes from a live Maint 52 wave report."""
    updated: list[str] = []
    for line in body.splitlines():
        task_line = _TASK1_MARKER in line and "Run gh run list" in line
        if task_line or _AC1_MARKER in line:
            updated.append(_set_checkbox(line, live_wave_meets_acceptance))
        else:
            updated.append(line)
    suffix = "\n" if body.endswith("\n") else ""
    return "\n".join(updated) + suffix
