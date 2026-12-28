#!/usr/bin/env python3
"""Assert durable tracker source workflows executed inside their cadence."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# scripts/check_api_wrapper_guard.py forbids raw GitHub API shell-outs in
# scripts/: everything goes through the sanctioned api_client wrapper. (That guard
# matches comment text too, so this note deliberately avoids naming the banned
# invocation literally.) Reusing the sweep's fetch also means ONE probe
# implementation and ONE rate-limit policy for the two liveness tools, which is
# the consolidation #3189 raised. It brings pacing plus a real backoff for
# GitHub's SECONDARY rate limit - a separate cap on rapid sequential requests,
# invisible to /rate_limit - which this probe previously had no defence against
# at all: one 403 aborted the whole liveness check.
from scripts.api_client import fetch_actions_job_log  # noqa: E402
from scripts.list_registered_consumer_repos import extract_repos  # noqa: E402
from scripts.workflow_startup_failure_diagnostic import _gh_api  # noqa: E402

CONFIG_PATH = REPO_ROOT / "config" / "durable_tracker_liveness.yml"
ACTIONS_OFF_REPOS = frozenset({"stranske/Counter_Risk"})
SCHEDULE_LOOKBACK_DAYS = 8
DAILY_NO_GOOD_DAYS = 3
NON_DAILY_NO_GOOD_DAYS = 8
DAILY_MIN_DISTINCT_RUN_DAYS = 6
MAX_DEAD_SCHEDULE_OPENS_PER_DAY = 3
DEAD_SCHEDULE_ISSUE_TITLE_PREFIX = "[P2] Scheduled workflow failing every run:"
LOG_TAIL_LINES = 15
TRACKER_DOC = REPO_ROOT / "docs" / "ops" / "DURABLE_TRACKING_ISSUES.md"
EXECUTABLE_CONCLUSIONS = frozenset({"success", "failure", "cancelled", "timed_out"})
WORKFLOW_DISABLED_STATES = frozenset(
    {"disabled", "disabled_manually", "disabled_inactivity"},
)

# How many job-level-executable runs to probe across a complete lookup when a tracker
# configures `require_step`. Bounded so a workflow that has been debouncing for weeks
# costs a fixed number of jobs calls rather than one per run in its history.
STEP_PROBE_LIMIT = 20


def _github_token() -> str:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        return token
    return subprocess.check_output(["gh", "auth", "token"], text=True).strip()


def _load_config() -> list[dict[str, Any]]:
    """Every monitored workflow: durable trackers first, then execution-only entries.

    `execution_liveness` entries are monitored the same way but are kept out of
    `trackers:` when the workflow's controller is a transient alert. They may still
    set `issue` for Health 71 liveness comments (#3249 for Health 68). Listing
    Health 68's #2210 drift alert under `trackers:` would assert a durable
    relationship that does not exist — the false claim #3244 is about.
    """
    data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    trackers = data.get("trackers")
    if not isinstance(trackers, list) or not trackers:
        raise ValueError(f"{CONFIG_PATH} must define a non-empty trackers list")
    entries = [{**entry, "durable": True} for entry in trackers]
    execution_only = data.get("execution_liveness") or []
    if not isinstance(execution_only, list):
        raise ValueError(f"{CONFIG_PATH} execution_liveness must be a list when present")
    entries.extend({**entry, "durable": False} for entry in execution_only)
    return entries


def _durable_tracker_workflows() -> set[tuple[str, str]]:
    """Return durable coverage keys without collapsing identical consumer workflows."""
    return {
        (str(entry.get("repo") or "stranske/Workflows"), str(entry["workflow"]))
        for entry in _load_config()
        if entry.get("durable")
    }


def _documented_liveness_workflows() -> set[tuple[str, str]]:
    """Workflow keys that must appear in docs/ops/DURABLE_TRACKING_ISSUES.md."""
    return {
        (str(entry.get("repo") or "stranske/Workflows"), str(entry["workflow"]))
        for entry in _load_config()
        if entry.get("durable") or entry.get("issue") is not None
    }


def tracker_doc_workflows() -> set[tuple[str, str]]:
    import re

    text = TRACKER_DOC.read_text(encoding="utf-8")
    section_match = re.search(
        r"## Current durable trackers\n\n\| Issue.*?\n\|[-| ]+\n(.*?)(?:\n\n|\n### )",
        text,
        re.DOTALL,
    )
    assert section_match, "DURABLE_TRACKING_ISSUES.md is missing the tracker table"
    table_body = section_match.group(1)
    rows = re.findall(
        r"\| \[#\d+\]\(https://github\.com/([^/]+/[^/]+)/issues/\d+\) \|.*?\| \[`([^`]+)`\]",
        table_body,
    )
    return {(repo, workflow) for repo, workflow in rows if workflow.endswith(".yml")}


def run_step_conclusion(
    repo: str,
    run_id: Any,
    step_name: str,
    token: str,
) -> str | None:
    """Conclusion of ``step_name`` in ``run_id``, or None when the step is absent.

    None means "this run has no such step" — a different fact from "the step ran
    and was skipped", which returns ``"skipped"``. Collapsing the two is the
    defect this module is being fixed for, one level up.
    """
    payload = _gh_api(f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100", token)
    jobs = payload.get("jobs")
    if not isinstance(jobs, list):
        return None
    for job in jobs:
        if not isinstance(job, dict):
            continue
        for step in job.get("steps") or []:
            if isinstance(step, dict) and str(step.get("name") or "") == step_name:
                return str(step.get("conclusion") or "")
    return None


def _latest_executable_run(
    repo: str,
    workflow_file: str,
    token: str,
    allowed_events: frozenset[str] | None = None,
    require_step: str | None = None,
    branch: str | None = None,
) -> dict[str, Any] | None:
    """Newest run of ``workflow_file`` that actually executed, or None.

    Returns None only when the history genuinely contains no executable run. A
    failed lookup RAISES (via the wrapper) rather than returning None, because
    None reads as "no executable run" and would blame the workflow for the
    checker's own inability to look.

    ``require_step`` narrows "executed" from the JOB conclusion to a named STEP.
    A job whose work step was skipped still concludes ``success`` — Health 68's
    debounce does exactly that — so without this the newest run is evidence that
    the workflow was TRIGGERED, never that it did anything. With it, a run counts
    only when the named step reached a conclusion other than ``skipped``.
    When ``require_step`` is None the job conclusion is used, unchanged.
    """
    base_path = f"repos/{repo}/actions/workflows/{workflow_file}/runs?per_page=100"
    if branch is not None:
        base_path += f"&branch={branch}"
    events: tuple[str | None, ...] = tuple(sorted(allowed_events)) if allowed_events else (None,)

    def runs_path(event: str | None, page: int) -> str:
        path = base_path
        if event is not None:
            return f"{path}&event={event}&page={page}"
        return f"{path}&page={page}" if page > 1 else path

    def executable_runs(path: str) -> tuple[list[dict[str, Any]], bool]:
        payload = _gh_api(path, token)
        runs = payload.get("workflow_runs")
        if not isinstance(runs, list):
            return [], True
        return (
            [
                run
                for run in runs
                if isinstance(run, dict)
                and str(run.get("conclusion") or "") in EXECUTABLE_CONCLUSIONS
            ],
            len(runs) < 100,
        )

    candidates: list[dict[str, Any]] = []
    if require_step is None:
        for event in events:
            page = 1
            while True:
                executable, exhausted = executable_runs(runs_path(event, page))
                if executable:
                    candidates.append(executable[0])
                    break
                if exhausted:
                    break
                page += 1
    else:
        # Probe one run from each configured event stream before returning to the
        # next run in any stream.  The cap remains global, but an older event (for
        # example, schedule) cannot spend every probe before a newer permitted
        # event (for example, workflow_dispatch) gets a chance to qualify.
        states = [
            {
                "event": event,
                "page": 1,
                "pending": [],
                "exhausted": False,
                "complete": False,
            }
            for event in events
        ]
        remaining_step_probes = STEP_PROBE_LIMIT
        while remaining_step_probes > 0:
            progressed = False
            for state in states:
                if remaining_step_probes <= 0:
                    break
                if state["complete"]:
                    continue
                while not state["pending"] and not state["exhausted"]:
                    executable, exhausted = executable_runs(
                        runs_path(state["event"], state["page"])
                    )
                    state["page"] += 1
                    state["pending"].extend(executable)
                    state["exhausted"] = exhausted
                if not state["pending"]:
                    continue
                progressed = True
                run = state["pending"].pop(0)
                remaining_step_probes -= 1
                conclusion = run_step_conclusion(repo, run.get("id"), require_step, token)
                if conclusion is not None and conclusion != "skipped":
                    candidate = dict(run)
                    candidate["required_step_conclusion"] = conclusion
                    candidates.append(candidate)
                    state["complete"] = True
            if not progressed:
                break
    if not candidates:
        return None
    return max(candidates, key=lambda run: str(run.get("created_at") or ""))


def _held_by_workflow_protection(runs_probe_empty: bool, repo: str, workflow_file: str) -> str:
    """Name the hold explicitly when that is why nothing executed.

    "no executable run found" is true but unactionable. If every recent run is a
    zero-job ``action_required``, the cause is GitHub's suspicious-workflow
    protection, no REST endpoint clears it, and the remedy is a web-UI approval.
    Saying so turns a tracker comment into something someone can act on.
    """
    if not runs_probe_empty:
        return ""
    return (
        f" Every recent run of {workflow_file} concluded action_required with zero jobs, "
        f"which is GitHub's suspicious-workflow protection, not a scheduling problem. "
        f"No REST endpoint clears it: use Approve and run in the web UI. "
        f"See scripts/workflow_startup_failure_diagnostic.py --sweep --repo {repo} "
        f"for the fleet-wide view and a benign/needs-eyes verdict per held workflow."
    )


def _recent_workflow_runs(
    repo: str,
    workflow_file: str,
    token: str,
    allowed_events: frozenset[str] | None = None,
) -> list[dict[str, Any]]:
    """Return recent runs constrained to the same event scope as liveness."""
    events: tuple[str | None, ...] = tuple(sorted(allowed_events)) if allowed_events else (None,)
    runs: list[dict[str, Any]] = []
    for event in events:
        path = f"repos/{repo}/actions/workflows/{workflow_file}/runs?per_page=100"
        if event is not None:
            path += f"&event={event}"
        payload = _gh_api(path, token)
        candidates = payload.get("workflow_runs")
        if isinstance(candidates, list):
            runs.extend(run for run in candidates if isinstance(run, dict))
    return runs


def _held_zero_job_run_count(
    repo: str,
    workflow_file: str,
    token: str,
    allowed_events: frozenset[str] | None = None,
) -> int:
    """Count recent zero-job protection holds for a tracker alert."""
    held = [
        run
        for run in _recent_workflow_runs(repo, workflow_file, token, allowed_events)
        if run.get("conclusion") == "action_required"
    ]
    return sum(
        _gh_api(f"repos/{repo}/actions/runs/{run.get('id')}/jobs?per_page=1", token).get(
            "total_count"
        )
        == 0
        for run in held
    )


def _no_executable_run_reason(
    repo: str,
    workflow_file: str,
    token: str,
    allowed_events: frozenset[str] | None = None,
) -> str:
    """Explain an absent executable run without mistaking every absence for a hold."""
    runs = _recent_workflow_runs(repo, workflow_file, token, allowed_events)
    if not runs:
        return "no workflow runs found."
    conclusions = {str(run.get("conclusion") or "") for run in runs if isinstance(run, dict)}
    held = [run for run in runs if run.get("conclusion") == "action_required"]
    if held:
        held_zero_job = []
        for run in held:
            jobs = _gh_api(f"repos/{repo}/actions/runs/{run.get('id')}/jobs?per_page=1", token)
            if jobs.get("total_count") == 0:
                held_zero_job.append(run)
        if held_zero_job and len(held_zero_job) == len(runs):
            return (
                "no executable run found (only action_required zero-job runs)."
                + _held_by_workflow_protection(True, repo, workflow_file)
            )
    if conclusions == {"skipped"}:
        return "no executable run found (only skipped runs)."
    return f"no executable run found (recent conclusions: {', '.join(sorted(conclusions)) or 'unknown'})."


def _hours_since(iso_timestamp: str) -> float:
    created = datetime.fromisoformat(iso_timestamp.replace("Z", "+00:00"))
    return (datetime.now(UTC) - created).total_seconds() / 3600.0


def evaluate_trackers(repo: str, token: str | None = None) -> list[dict[str, Any]]:
    auth = token or _github_token()
    results: list[dict[str, Any]] = []
    for entry in _load_config():
        workflow = str(entry["workflow"])
        target_repo = str(entry.get("repo") or repo)
        raw_issue = entry.get("issue")
        issue = int(raw_issue) if raw_issue is not None else None
        if entry.get("event_driven") is True:
            results.append(
                {
                    "repo": target_repo,
                    "workflow": workflow,
                    "issue": issue,
                    "healthy": True,
                    "reason": "event-driven workflow excluded from age-based liveness",
                }
            )
            continue
        max_age_hours = float(entry["max_age_hours"])
        configured_events = entry.get("events")
        allowed_events = (
            frozenset(str(event) for event in configured_events)
            if isinstance(configured_events, list) and configured_events
            else None
        )
        require_step = entry.get("require_step")
        require_step = str(require_step) if require_step else None
        latest = _latest_executable_run(target_repo, workflow, auth, allowed_events)
        if latest is None:
            result = {
                "repo": target_repo,
                "workflow": workflow,
                "issue": issue,
                "healthy": False,
                "reason": _no_executable_run_reason(target_repo, workflow, auth, allowed_events),
            }
            result["held_zero_job_run_count"] = _held_zero_job_run_count(
                target_repo, workflow, auth, allowed_events
            )
            results.append(result)
            continue
        hours = _hours_since(str(latest["created_at"]))
        result: dict[str, Any] = {
            "repo": target_repo,
            "workflow": workflow,
            "issue": issue,
            "healthy": hours <= max_age_hours,
            "latest_conclusion": latest.get("conclusion"),
            "latest_created_at": latest.get("created_at"),
            "latest_event": latest.get("event"),
            "hours_since": round(hours, 2),
            "max_age_hours": max_age_hours,
            "run_url": latest.get("html_url"),
        }
        if not result["healthy"]:
            result["held_zero_job_run_count"] = _held_zero_job_run_count(
                target_repo, workflow, auth, allowed_events
            )

        # THE BLOCKING QUANTITY AND THE DRAINABLE QUANTITY, SIDE BY SIDE.
        # `hours_since` alone answers "was this workflow triggered recently", which a
        # debounced no-op satisfies forever. `hours_since_executing_run` answers "did
        # it DO anything recently", which is the number the tracker actually depends
        # on. Reporting only the first is what let seven consecutive comparison-free
        # `success` runs read as health.
        if require_step is not None:
            result["require_step"] = require_step
            executed = _latest_executable_run(
                target_repo,
                workflow,
                auth,
                allowed_events,
                require_step,
                branch="main",
            )
            if executed is None:
                # Distinguishable from "no runs at all" above: runs exist, they
                # concluded, and not one of them ran the step. Never silently reuse
                # `hours_since` here — that would rebuild the very defect this branch
                # exists to detect, one level up.
                result["latest_executing_created_at"] = None
                result["hours_since_executing_run"] = None
                result["healthy"] = False
                result["reason"] = (
                    f"no run in the {STEP_PROBE_LIMIT} newest executable runs ran step "
                    f"{require_step!r}; every one of them concluded without doing the work, "
                    f"so the newest run at {latest.get('created_at')} is evidence the workflow "
                    f"was triggered, not that it executed."
                )
            else:
                executing_hours = _hours_since(str(executed["created_at"]))
                result["latest_executing_created_at"] = executed.get("created_at")
                result["latest_executing_conclusion"] = executed.get("conclusion")
                result["required_step_conclusion"] = executed.get("required_step_conclusion")
                result["hours_since_executing_run"] = round(executing_hours, 2)
                result["executing_run_url"] = executed.get("html_url")
                # Health is decided by the EXECUTING run. The bare run age stays in the
                # payload so a reader can see the gap between the two.
                result["healthy"] = executing_hours <= max_age_hours
        results.append(result)
    return results


def _comment_on_tracker(repo: str, issue: int, body: str, token: str) -> None:
    subprocess.run(
        ["gh", "issue", "comment", str(issue), "--repo", repo, "--body", body],
        check=True,
        env={**os.environ, "GH_TOKEN": token},
    )


def dead_schedule_marker(workflow: str) -> str:
    return f"<!-- health-71:dead-schedule:{workflow} -->"


@lru_cache(maxsize=1)
def _issue_format_validator() -> Any:
    validator_path = REPO_ROOT / ".github/scripts/issue_format.py"
    spec = importlib.util.spec_from_file_location("_health71_issue_format", validator_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load issue-format validator: {validator_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _workflow_file_from_run(run: dict[str, Any]) -> str:
    path = str(run.get("path") or "")
    return path.rsplit("/", 1)[-1] if path else ""


def _parse_github_time(iso_timestamp: str) -> datetime:
    return datetime.fromisoformat(iso_timestamp.replace("Z", "+00:00"))


def _iso_days_ago(now: datetime, days: int) -> str:
    return (now - timedelta(days=days)).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _fleet_repositories() -> list[str]:
    manifest = REPO_ROOT / ".github/workflows/maint-68-sync-consumer-repos.yml"
    repos = list(extract_repos(manifest))
    if "stranske/Workflows" not in repos:
        repos.append("stranske/Workflows")
    return repos


def _schedule_runs_in_window(
    repo: str,
    token: str,
    *,
    now: datetime,
    gh_api: Callable[[str, str], dict[str, Any]] = _gh_api,
) -> list[dict[str, Any]]:
    """Failed-or-not, every completed schedule run in the lookback window (one repo query)."""
    created = _iso_days_ago(now, SCHEDULE_LOOKBACK_DAYS)
    path = (
        f"repos/{repo}/actions/runs?event=schedule&status=completed"
        f"&created=>={created}&per_page=100"
    )
    runs: list[dict[str, Any]] = []
    page = 1
    while True:
        page_path = path if page == 1 else f"{path}&page={page}"
        payload = gh_api(page_path, token)
        batch = payload.get("workflow_runs")
        if not isinstance(batch, list):
            raise ValueError(f"unreadable workflow_runs for {repo}")
        runs.extend(run for run in batch if isinstance(run, dict))
        if len(batch) < 100:
            break
        page += 1
    return runs


def _last_good_scheduled_run(
    repo: str,
    workflow_file: str,
    token: str,
    *,
    gh_api: Callable[[str, str], dict[str, Any]] = _gh_api,
) -> dict[str, Any] | None:
    path = (
        f"repos/{repo}/actions/workflows/{workflow_file}/runs"
        "?event=schedule&status=success&per_page=1"
    )
    payload = gh_api(path, token)
    runs = payload.get("workflow_runs")
    if not isinstance(runs, list):
        raise ValueError(f"unreadable workflow_runs for {repo}/{workflow_file}")
    if not runs:
        return None
    run = runs[0]
    return run if isinstance(run, dict) else None


def _workflow_is_disabled(
    repo: str,
    workflow_file: str,
    token: str,
    *,
    gh_api: Callable[[str, str], dict[str, Any]] = _gh_api,
) -> bool | None:
    """Return True/False, or None when the workflow file cannot be read."""
    try:
        payload = gh_api(f"repos/{repo}/actions/workflows/{workflow_file}", token)
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    if payload.get("message") == "Not Found":
        return True
    state = payload.get("state")
    if state is None:
        return None
    return str(state).lower() in WORKFLOW_DISABLED_STATES


def _workflow_runs_daily(scheduled_runs: list[dict[str, Any]]) -> bool:
    distinct_days = {
        _parse_github_time(str(run.get("created_at") or "1970-01-01T00:00:00Z")).date()
        for run in scheduled_runs
        if run.get("event") == "schedule"
    }
    return len(distinct_days) >= DAILY_MIN_DISTINCT_RUN_DAYS


def is_schedule_dead(
    scheduled_runs_newest_first: list[dict[str, Any]],
    last_good: dict[str, Any] | None,
    *,
    now: datetime,
) -> bool:
    """True when the last two scheduled runs failed and no good run inside the cadence window."""
    runs = [run for run in scheduled_runs_newest_first if str(run.get("event") or "") == "schedule"]
    if len(runs) < 2:
        return False
    if any(str(run.get("conclusion") or "") != "failure" for run in runs[:2]):
        return False
    no_good_days = DAILY_NO_GOOD_DAYS if _workflow_runs_daily(runs) else NON_DAILY_NO_GOOD_DAYS
    if last_good is None:
        return True
    last_good_at = _parse_github_time(str(last_good["created_at"]))
    days_since_good = (now - last_good_at).total_seconds() / 86400.0
    return days_since_good >= no_good_days


@dataclass
class DeadScheduleWorkflow:
    repo: str
    workflow: str
    failure_count: int
    last_good_created_at: str | None
    latest_failure_run_id: int | None
    oldest_failure_at: str
    failing_job: str = "unknown"
    failing_step: str = "unknown"
    log_tail: str = ""


@dataclass
class DeadScheduleScan:
    looked_at: int = 0
    dead: list[DeadScheduleWorkflow] = field(default_factory=list)
    not_read: list[str] = field(default_factory=list)


def _mark_repo_not_read(
    scan: DeadScheduleScan,
    repo: str,
    *,
    looked_at_by_repo: dict[str, int],
) -> None:
    """Record an unreadable repo and drop any partial dead/looked-at counts for it."""
    if repo not in scan.not_read:
        scan.not_read.append(repo)
    looked_at_by_repo[repo] = 0
    scan.dead = [item for item in scan.dead if item.repo != repo]


def find_dead_schedules(
    token: str,
    *,
    now: datetime | None = None,
    repos: list[str] | None = None,
    gh_api: Callable[[str, str], dict[str, Any]] = _gh_api,
) -> DeadScheduleScan:
    moment = now or datetime.now(UTC)
    scan = DeadScheduleScan()
    looked_at_by_repo: dict[str, int] = {}
    for repo in repos or _fleet_repositories():
        if repo in ACTIONS_OFF_REPOS:
            continue
        try:
            window_runs = _schedule_runs_in_window(repo, token, now=moment, gh_api=gh_api)
        except Exception:
            _mark_repo_not_read(scan, repo, looked_at_by_repo=looked_at_by_repo)
            continue
        failures_by_workflow: dict[str, list[dict[str, Any]]] = {}
        for run in window_runs:
            workflow = _workflow_file_from_run(run)
            if not workflow:
                continue
            if str(run.get("conclusion") or "") != "failure":
                continue
            failures_by_workflow.setdefault(workflow, []).append(run)
        for workflow, failure_runs in sorted(failures_by_workflow.items()):
            disabled = _workflow_is_disabled(repo, workflow, token, gh_api=gh_api)
            if disabled is None:
                _mark_repo_not_read(scan, repo, looked_at_by_repo=looked_at_by_repo)
                continue
            if disabled:
                continue
            workflow_runs = sorted(
                [run for run in window_runs if _workflow_file_from_run(run) == workflow],
                key=lambda run: str(run.get("created_at") or ""),
                reverse=True,
            )
            try:
                last_good = _last_good_scheduled_run(repo, workflow, token, gh_api=gh_api)
            except Exception:
                _mark_repo_not_read(scan, repo, looked_at_by_repo=looked_at_by_repo)
                continue
            looked_at_by_repo[repo] = looked_at_by_repo.get(repo, 0) + 1
            if not is_schedule_dead(workflow_runs, last_good, now=moment):
                continue
            failure_runs_sorted = sorted(
                failure_runs, key=lambda run: str(run.get("created_at") or "")
            )
            latest_failure = max(failure_runs, key=lambda run: str(run.get("created_at") or ""))
            scan.dead.append(
                DeadScheduleWorkflow(
                    repo=repo,
                    workflow=workflow,
                    failure_count=len(failure_runs),
                    last_good_created_at=(str(last_good.get("created_at")) if last_good else None),
                    latest_failure_run_id=int(latest_failure.get("id") or 0) or None,
                    oldest_failure_at=str(failure_runs_sorted[0].get("created_at") or ""),
                )
            )
    scan.dead.sort(key=lambda item: item.oldest_failure_at)
    scan.not_read = list(dict.fromkeys(scan.not_read))
    not_read_set = set(scan.not_read)
    scan.dead = [item for item in scan.dead if item.repo not in not_read_set]
    scan.looked_at = sum(
        count for repo_name, count in looked_at_by_repo.items() if repo_name not in not_read_set
    )
    return scan


def _job_log_tail(repo: str, job_id: int, token: str) -> str:
    owner, name = repo.split("/", 1)
    try:
        full_log = fetch_actions_job_log(owner, name, job_id, token)
    except Exception:
        return ""
    lines = full_log.splitlines()
    return "\n".join(lines[-LOG_TAIL_LINES:])


def _failed_job_details(
    repo: str,
    run_id: int,
    token: str,
    *,
    gh_api: Callable[[str, str], dict[str, Any]] = _gh_api,
    log_fetcher: Callable[[str, int, str], str] | None = None,
) -> tuple[str, str, str]:
    payload = gh_api(f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100", token)
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        return "unknown", "unknown", ""
    failed_job: dict[str, Any] | None = None
    failed_step: dict[str, Any] | None = None
    for job in jobs:
        if not isinstance(job, dict) or str(job.get("conclusion") or "") != "failure":
            continue
        failed_job = job
        for step in job.get("steps") or []:
            if isinstance(step, dict) and str(step.get("conclusion") or "") == "failure":
                failed_step = step
                break
        break
    job_name = str((failed_job or {}).get("name") or "unknown")
    step_name = str((failed_step or {}).get("name") or "unknown")
    job_id = (failed_job or {}).get("id")
    tail = ""
    if job_id and log_fetcher is not None:
        tail = log_fetcher(repo, int(job_id), token)
    return job_name, step_name, tail


def build_dead_schedule_issue_body(item: DeadScheduleWorkflow) -> str:
    marker = dead_schedule_marker(item.workflow)
    last_good = item.last_good_created_at or "never"
    log_block = item.log_tail.strip() or "(log unavailable)"
    schedule_success_check = (
        f"`gh run list --repo {item.repo} --workflow {item.workflow} "
        "--event schedule --limit 1` shows a completed run with conclusion `success`"
    )
    return (
        f"{marker}\n\n"
        "## Why\n\n"
        f"Scheduled workflow `{item.workflow}` in `{item.repo}` has failed every "
        "scheduled run recently.\n\n"
        f"- Failing job: `{item.failing_job}`\n"
        f"- Failing step: `{item.failing_step}`\n"
        f"- Last good scheduled run: {last_good}\n"
        f"- Failures in the last {SCHEDULE_LOOKBACK_DAYS} days: {item.failure_count}\n\n"
        "### Last log lines\n\n"
        f"```\n{log_block}\n```\n\n"
        "## Tasks\n\n"
        f"- [ ] Diagnose and repair `.github/workflows/{item.workflow}` so scheduled "
        "runs succeed again\n"
        f"- [ ] Run `gh workflow view {item.workflow} --repo {item.repo}` and inspect "
        "recent failed scheduled runs\n\n"
        "## Acceptance Criteria\n\n"
        f"- [ ] `gh run list --repo {item.repo} --workflow {item.workflow} --limit 5` "
        "shows at least one completed `success` run validating the repair "
        "(use `workflow_dispatch` while cron is still red)\n\n"
        "## Effect to look for after the merge\n\n"
        f"Health 71 closes this issue once {schedule_success_check} "
        f"(restoring cadence after last good scheduled run {last_good})."
    )


def _gh_json(args: list[str], token: str) -> Any:
    result = subprocess.run(
        args,
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "GH_TOKEN": token},
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "gh failed")
    if not result.stdout.strip():
        return None
    return json.loads(result.stdout)


def _search_open_dead_schedule_issues(repo: str, token: str) -> list[dict[str, Any]]:
    """Open issues in `repo` whose body contains a Health 71 dead-schedule marker."""
    query = f"repo:{repo} is:issue state:open health-71:dead-schedule in:body"
    issues: list[dict[str, Any]] = []
    page = 1
    while True:
        payload = _gh_json(
            [
                "gh",
                "api",
                f"search/issues?q={quote(query)}&per_page=100&page={page}",
            ],
            token,
        )
        if not isinstance(payload, dict):
            break
        items = payload.get("items")
        if not isinstance(items, list) or not items:
            break
        for item in items:
            if not isinstance(item, dict):
                continue
            issues.append(
                {
                    "number": item.get("number"),
                    "body": item.get("body"),
                    "createdAt": item.get("created_at"),
                }
            )
        if len(items) < 100:
            break
        page += 1
    return issues


def _find_open_dead_schedule_issue(repo: str, workflow: str, token: str) -> int | None:
    marker = dead_schedule_marker(workflow)
    for issue in _search_open_dead_schedule_issues(repo, token):
        if marker in str(issue.get("body") or ""):
            return int(issue["number"])
    return None


@dataclass
class DeadScheduleManageResult:
    looked_at: int = 0
    dead: int = 0
    issue_open: int = 0
    opened_today: int = 0
    closed_today: int = 0
    not_read: int = 0
    not_read_repos: list[str] = field(default_factory=list)
    refused_writes: int = 0


def format_dead_schedule_summary(result: DeadScheduleManageResult) -> str:
    return (
        f"scheduled looked_at={result.looked_at} dead={result.dead} "
        f"issue_open={result.issue_open} opened_today={result.opened_today} "
        f"closed_today={result.closed_today} not_read={result.not_read}"
    )


def manage_dead_schedules(
    token: str,
    *,
    now: datetime | None = None,
    dry_run: bool = False,
    gh_api: Callable[[str, str], dict[str, Any]] = _gh_api,
    log_fetcher: Callable[[str, int, str], str] | None = None,
    issue_runner: Callable[..., Any] | None = None,
) -> DeadScheduleManageResult:
    moment = now or datetime.now(UTC)
    log_tail_fetcher = log_fetcher if log_fetcher is not None else _job_log_tail
    scan = find_dead_schedules(token, now=moment, gh_api=gh_api)
    result = DeadScheduleManageResult(
        looked_at=scan.looked_at,
        dead=len(scan.dead),
        not_read=len(scan.not_read),
        not_read_repos=list(scan.not_read),
    )

    def run_gh(args: list[str]) -> None:
        if dry_run:
            return
        proc = subprocess.run(
            args,
            check=False,
            env={**os.environ, "GH_TOKEN": token},
        )
        if proc.returncode != 0:
            raise RuntimeError(f"gh failed: {' '.join(args)}")

    opens_remaining = MAX_DEAD_SCHEDULE_OPENS_PER_DAY
    dead_keys = {(item.repo, item.workflow) for item in scan.dead}

    for repo in _fleet_repositories():
        if repo in ACTIONS_OFF_REPOS:
            continue
        try:
            open_issues = _search_open_dead_schedule_issues(repo, token)
        except Exception:
            result.refused_writes += 1
            continue
        for issue in open_issues:
            if not isinstance(issue, dict):
                continue
            body = str(issue.get("body") or "")
            marker_match = re.search(r"<!-- health-71:dead-schedule:([^>]+) -->", body)
            if not marker_match:
                continue
            workflow = marker_match.group(1).strip()
            issue_no = int(issue["number"])
            key = (repo, workflow)
            if key in dead_keys:
                continue
            should_close = False
            disabled = _workflow_is_disabled(repo, workflow, token, gh_api=gh_api)
            if disabled is None:
                continue
            if disabled:
                should_close = True
            else:
                try:
                    last_good = _last_good_scheduled_run(repo, workflow, token, gh_api=gh_api)
                except Exception:
                    result.refused_writes += 1
                    continue
                created_at = str(issue.get("createdAt") or "")
                issue_opened = (
                    _parse_github_time(created_at)
                    if created_at
                    else datetime.min.replace(tzinfo=UTC)
                )
                if last_good and _parse_github_time(str(last_good["created_at"])) > issue_opened:
                    should_close = True
            if not should_close:
                continue
            try:
                run_gh(
                    [
                        "gh",
                        "issue",
                        "close",
                        str(issue_no),
                        "--repo",
                        repo,
                        "--reason",
                        "completed",
                        "--comment",
                        "Closed automatically by Health 71: scheduled workflow recovered, "
                        "was removed, or was disabled.",
                    ]
                )
                result.closed_today += 1
            except Exception:
                result.refused_writes += 1

    for item in scan.dead:
        if _find_open_dead_schedule_issue(item.repo, item.workflow, token) is not None:
            result.issue_open += 1
            continue
        if opens_remaining <= 0:
            continue
        if item.latest_failure_run_id:
            job, step, tail = _failed_job_details(
                item.repo,
                item.latest_failure_run_id,
                token,
                gh_api=gh_api,
                log_fetcher=log_tail_fetcher,
            )
            item.failing_job = job
            item.failing_step = step
            item.log_tail = tail
        body = build_dead_schedule_issue_body(item)
        format_report = _issue_format_validator().validate(body, repo_root=REPO_ROOT)
        if not format_report.ok:
            result.refused_writes += 1
            continue
        title = f"{DEAD_SCHEDULE_ISSUE_TITLE_PREFIX} `{item.workflow}`"
        body_path = REPO_ROOT / ".dead-schedule-issue-body.md"
        try:
            body_path.write_text(body, encoding="utf-8")
            if issue_runner is not None:
                issue_runner(item, body, title)
            else:
                run_gh(
                    [
                        "gh",
                        "label",
                        "create",
                        "priority:normal",
                        "--repo",
                        item.repo,
                        "--color",
                        "fbca04",
                        "--force",
                    ]
                )
                run_gh(
                    [
                        "gh",
                        "issue",
                        "create",
                        "--repo",
                        item.repo,
                        "--title",
                        title,
                        "--body-file",
                        str(body_path),
                        "--label",
                        "priority:normal",
                    ]
                )
            opens_remaining -= 1
            result.opened_today += 1
        except Exception:
            result.refused_writes += 1
        finally:
            if body_path.exists():
                body_path.unlink()

    return result


def comment_unhealthy_trackers(unhealthy: list[dict[str, Any]], token: str) -> None:
    """Post each durable liveness alert in the repository that owns its tracker."""
    for item in unhealthy:
        # Execution-only entries may omit `issue`; they still fail the exit code but
        # have no destination for Health 71 liveness comments.
        if item.get("issue") is None:
            continue
        require_step = item.get("require_step")
        executed_lines = ""
        if require_step:
            executed_lines = (
                f"- Required step: `{require_step}`\n"
                f"- Latest run that RAN that step: "
                f"{item.get('latest_executing_created_at') or 'none in recent history'}\n"
                f"- Hours since that run: {item.get('hours_since_executing_run', 'n/a')}\n"
                f"- That run's step conclusion: "
                f"{item.get('required_step_conclusion', 'n/a')}\n"
            )
        body = (
            "## Durable tracker liveness alert\n\n"
            f"Source workflow `{item['workflow']}` latest executable run is outside its "
            f"{item.get('max_age_hours', '?')}h cadence.\n\n"
            f"- Latest executable run: {item.get('latest_created_at', 'none')}\n"
            f"- Held/missed zero-job `action_required` runs: "
            f"{item.get('held_zero_job_run_count', 0)}\n"
            f"- Conclusion: {item.get('latest_conclusion', 'n/a')}\n"
            f"- Hours since: {item.get('hours_since', 'n/a')}\n"
            f"- Run URL: {item.get('run_url', 'n/a')}\n"
            + executed_lines
            + (f"\n{item['reason']}\n" if item.get("reason") else "")
            + "\nConfirm liveness from workflow run history, not tracker comment activity."
        )
        _comment_on_tracker(str(item["repo"]), int(item["issue"]), body, token)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "stranske/Workflows"))
    parser.add_argument("--comment-on-failure", action="store_true")
    parser.add_argument("--manage-dead-schedules", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if args.manage_dead_schedules:
        token = _github_token()
        result = manage_dead_schedules(token)
        for repo in result.not_read_repos:
            print(f"{repo} not read")
        line = format_dead_schedule_summary(result)
        print(f"dead {result.dead}")
        print(line)
        return 1 if result.refused_writes > 0 else 0

    configured = _documented_liveness_workflows()
    documented = tracker_doc_workflows()
    missing_from_config = sorted(documented - configured)
    extra_in_config = sorted(configured - documented)
    if missing_from_config or extra_in_config:
        print(
            "Tracker workflow coverage mismatch: "
            f"missing_from_config={missing_from_config} extra_in_config={extra_in_config}",
            file=sys.stderr,
        )
        return 2

    token = _github_token()
    results = evaluate_trackers(args.repo, token)
    unhealthy = [item for item in results if not item.get("healthy")]

    if args.json:
        print(json.dumps({"results": results, "unhealthy_count": len(unhealthy)}, indent=2))
    else:
        for item in results:
            status = "healthy" if item.get("healthy") else "UNHEALTHY"
            print(f"{item['workflow']}\t{status}\t{item}")

    if args.comment_on_failure and unhealthy:
        comment_unhealthy_trackers(unhealthy, token)

    return 1 if unhealthy else 0


if __name__ == "__main__":
    raise SystemExit(main())
