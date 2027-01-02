#!/usr/bin/env python3
"""Assert durable tracker source workflows executed inside their cadence."""

from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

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
from scripts import api_client  # noqa: E402
from scripts.list_registered_consumer_repos import extract_repos  # noqa: E402
from scripts.workflow_startup_failure_diagnostic import _gh_api  # noqa: E402

CONFIG_PATH = REPO_ROOT / "config" / "durable_tracker_liveness.yml"
TRACKER_DOC = REPO_ROOT / "docs" / "ops" / "DURABLE_TRACKING_ISSUES.md"
CONSUMER_MANIFEST_PATH = REPO_ROOT / ".github" / "workflows" / "maint-68-sync-consumer-repos.yml"
EXECUTABLE_CONCLUSIONS = frozenset({"success", "failure", "cancelled", "timed_out"})
UNREAD_NOTICE_MARKER = "<!-- durable-tracker-liveness-unread-notice -->"
UNREAD_NOTICE_TITLE = "Durable tracker liveness check cannot read configured repository"
UNREAD_NOTICE_LABELS = ["priority:low"]
_UNREAD_NOTICE_MAX_PAGES = 20
_HTTP_STATUS_EXPLICIT_RE = re.compile(
    r"(?:GitHub API error|HTTP(?:/\d(?:\.\d)?)?|status(?:\s+code)?)\s*[:=]?\s*(\d{3})\b",
    re.I,
)
_HTTP_STATUS_FALLBACK_RE = re.compile(r"(?:^|\s)(401|403|404|429)\b")
_RATE_LIMIT_RE = re.compile(
    r"\b(?:rate[\s-]*limit|secondary\s+rate|too\s+many\s+requests|"
    r"abuse\s+detection|quota\s+exceeded)\b",
    re.I,
)

# How many job-level-executable runs to probe across a complete lookup when a tracker
# configures `require_step`. Bounded so a workflow that has been debouncing for weeks
# costs a fixed number of jobs calls rather than one per run in its history.
STEP_PROBE_LIMIT = 20

# Fleet-wide dead scheduled workflow detection parameters.
DEAD_SCHEDULE_LOOKBACK_DAYS = 8
DEAD_SCHEDULE_DAILY_NO_SUCCESS_DAYS = 3
DEAD_SCHEDULE_OTHER_NO_SUCCESS_DAYS = 8
DEAD_SCHEDULE_DAILY_MAX_GAP_HOURS = 36.0
DEAD_SCHEDULE_MIN_CONSECUTIVE_FAILURES = 2
DEAD_SCHEDULE_MIN_JOB_TIMEOUT_CANCELLED_MINUTES = 15.0
DEAD_SCHEDULE_MAX_OPEN_PER_DAY = 3
DEAD_SCHEDULE_MAX_RUN_PAGES = 10
DEAD_SCHEDULE_LOG_TAIL_LINES = 15
DEAD_SCHEDULE_LABEL = "priority:normal"
DEAD_SCHEDULE_MARKER_PREFIX = "<!-- health-71:dead-schedule:workflow="
DEAD_SCHEDULE_MARKER_SUFFIX = " -->"
_DEAD_SCHEDULE_MARKER_RE = re.compile(r"<!--\s*health-71:dead-schedule:workflow=([^\s>]+)\s*-->")


def _github_token() -> str:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        return token
    return subprocess.check_output(["gh", "auth", "token"], text=True).strip()


def _execution_liveness_entries() -> list[dict[str, Any]]:
    """Return configured execution-liveness rows (may be empty)."""
    data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    execution_only = data.get("execution_liveness") or []
    if not isinstance(execution_only, list):
        raise ValueError(f"{CONFIG_PATH} execution_liveness must be a list when present")
    return execution_only


def _execution_liveness_require_step(repo: str, workflow_file: str) -> str | None:
    """Return the required step name when dead-schedule should probe step execution."""
    wf_file = _normalize_workflow_file(workflow_file)
    for entry in _execution_liveness_entries():
        if str(entry.get("workflow") or "") != wf_file:
            continue
        entry_repo = str(entry.get("repo") or "stranske/Workflows")
        if entry_repo != repo:
            continue
        require_step = entry.get("require_step")
        return str(require_step) if require_step else None
    return None


def _execution_liveness_completed_step(repo: str, workflow_file: str) -> str | None:
    """Return the comparison-complete marker step for dead-schedule assessment."""
    wf_file = _normalize_workflow_file(workflow_file)
    for entry in _execution_liveness_entries():
        if str(entry.get("workflow") or "") != wf_file:
            continue
        entry_repo = str(entry.get("repo") or "stranske/Workflows")
        if entry_repo != repo:
            continue
        completed_step = entry.get("completed_step")
        return str(completed_step) if completed_step else None
    return None


def _scheduled_run_executed_required_step(
    repo: str,
    run: dict[str, Any],
    require_step: str,
    token: str,
) -> bool:
    """True when ``require_step`` ran to a conclusion other than ``skipped``."""
    run_id = run.get("id")
    if run_id is None:
        return False
    conclusion = run_step_conclusion(repo, run_id, require_step, token)
    return conclusion is not None and conclusion != "skipped"


def _scheduled_run_is_good_for_dead_schedule(
    repo: str,
    run: dict[str, Any],
    completed_step: str,
    token: str,
) -> bool:
    """True when a scheduled run's comparison-complete marker step succeeded."""
    run_id = run.get("id")
    if run_id is None:
        return False
    marker = run_step_conclusion(repo, run_id, completed_step, token)
    return marker == "success"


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
    completed_step: str | None = None,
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
    step_probe_name = completed_step if completed_step is not None else require_step
    if step_probe_name is None:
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
                if completed_step is not None:
                    qualified = _scheduled_run_is_good_for_dead_schedule(
                        repo, run, completed_step, token
                    )
                    if qualified:
                        candidates.append(dict(run))
                        state["complete"] = True
                    continue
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
        try:
            latest = _latest_executable_run(target_repo, workflow, auth, allowed_events)
            if latest is None:
                result = {
                    "repo": target_repo,
                    "workflow": workflow,
                    "issue": issue,
                    "healthy": False,
                    "reason": _no_executable_run_reason(
                        target_repo, workflow, auth, allowed_events
                    ),
                }
                result["held_zero_job_run_count"] = _held_zero_job_run_count(
                    target_repo, workflow, auth, allowed_events
                )
                results.append(result)
                continue
            hours = _hours_since(str(latest["created_at"]))
            result = {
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
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
            results.append(
                {
                    "repo": target_repo,
                    "workflow": workflow,
                    "issue": issue,
                    "healthy": None,
                    "reason": "not read",
                    "error": str(exc),
                }
            )
    return results


def _comment_on_tracker(repo: str, issue: int, body: str, token: str) -> None:
    subprocess.run(
        ["gh", "issue", "comment", str(issue), "--repo", repo, "--body", body],
        check=True,
        env={**os.environ, "GH_TOKEN": token},
    )


def comment_unhealthy_trackers(unhealthy: list[dict[str, Any]], token: str) -> None:
    """Post each durable liveness alert in the repository that owns its tracker."""
    for item in unhealthy:
        if item.get("healthy", False) is not False:
            continue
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
        try:
            _comment_on_tracker(str(item["repo"]), int(item["issue"]), body, token)
        except (subprocess.CalledProcessError, RuntimeError, OSError) as exc:
            print(
                f"Failed to comment on {item['repo']}#{item['issue']} "
                f"({item['workflow']}): {exc}",
                file=sys.stderr,
            )


def _extract_http_status(error_text: str) -> int | None:
    match = _HTTP_STATUS_EXPLICIT_RE.search(error_text)
    if match:
        return int(match.group(1))
    fallback = _HTTP_STATUS_FALLBACK_RE.search(error_text)
    if fallback:
        return int(fallback.group(1))
    return None


def _is_rate_limit_error(error_text: str) -> bool:
    return _extract_http_status(error_text) == 429 or bool(_RATE_LIMIT_RE.search(error_text))


def _is_persistent_unread_error(error_text: str) -> bool:
    status = _extract_http_status(error_text)
    if status in {401, 404}:
        return True
    if status == 403:
        return not _is_rate_limit_error(error_text)
    return False


def _sanitize_markdown_inline(text: str) -> str:
    return " ".join(text.split()).replace("`", "'")


def _format_unread_notice_body(entries: list[dict[str, Any]]) -> str:
    bullet_lines: list[str] = []
    for entry in entries:
        entry_repo = _sanitize_markdown_inline(str(entry.get("repo") or "unknown"))
        workflow = _sanitize_markdown_inline(str(entry.get("workflow") or "unknown"))
        issue_num = entry.get("issue")
        issue_text = f" (issue #{issue_num})" if issue_num is not None else ""
        error_text = _sanitize_markdown_inline(
            str(entry.get("error") or entry.get("reason") or "unknown error")
        )
        bullet_lines.append(f"- `{entry_repo}` — workflow `{workflow}`{issue_text}: {error_text}")
    unread_block = "\n".join(bullet_lines)
    return (
        f"{UNREAD_NOTICE_MARKER}\n"
        "## Why\n\n"
        "The daily Health 71 durable tracker liveness check "
        "(`scripts/check_durable_tracker_liveness.py` in "
        "`.github/workflows/health-71-sync-health-check.yml`) could not read one or more "
        "configured entries from GitHub due to a persistent access or missing-resource "
        "refusal (HTTP 401, 403 without rate limit, or 404).\n\n"
        "Unread entries:\n"
        f"{unread_block}\n\n"
        "## Scope\n\n"
        "Inspect the unreadable entries in `config/durable_tracker_liveness.yml` and "
        "`docs/ops/DURABLE_TRACKING_ISSUES.md`, and verify whether each configured "
        "repository and workflow still reports to its tracker.\n\n"
        "## Tasks\n\n"
        "- [ ] Verify each unreadable entry listed above in "
        "`config/durable_tracker_liveness.yml` against its target repository and workflow.\n"
        "- [ ] Remove retired or unreadable entries from "
        "`config/durable_tracker_liveness.yml`, `docs/ops/DURABLE_TRACKING_ISSUES.md`, "
        "and `EXPECTED_TRACKERS` in `tests/workflows/test_durable_tracker_liveness.py`, "
        "or restore read access for the configured workflow.\n\n"
        "## Acceptance Criteria\n\n"
        "- [ ] `python -m pytest tests/workflows/test_durable_tracker_liveness.py` passes.\n"
        "- [ ] `python3 scripts/check_durable_tracker_liveness.py` reads every configured "
        "entry and prints `not read 0`.\n\n"
        "## Non-Goals\n\n"
        "- Do not close any durable tracking issue as part of this change.\n"
        "- Do not remove `continue-on-error` from "
        "`.github/workflows/health-71-sync-health-check.yml`.\n"
    )


def _list_open_unread_notices(repo: str, token: str) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    for page in range(1, _UNREAD_NOTICE_MAX_PAGES + 1):
        batch = api_client.fetch_issues(
            repo,
            token,
            labels=UNREAD_NOTICE_LABELS,
            page=page,
            per_page=100,
        )
        if not batch:
            break
        for issue in batch:
            if not isinstance(issue, dict) or "pull_request" in issue:
                continue
            if UNREAD_NOTICE_MARKER in str(issue.get("body") or ""):
                matches.append(issue)
        if len(batch) < 100:
            break
    return matches


def _create_unread_notice(repo: str, body: str, token: str) -> dict[str, Any]:
    return api_client.create_issue(
        repo,
        token,
        title=UNREAD_NOTICE_TITLE,
        body=body,
        labels=list(UNREAD_NOTICE_LABELS),
    )


def _close_unread_notice(repo: str, issue_number: int, token: str) -> None:
    comment = (
        "Every configured durable tracker liveness entry was read in the latest "
        "Health 71 run (`not read 0`). Closing this notice as resolved."
    )
    api_client.create_issue_comment(repo, issue_number, token, comment)
    api_client._request_json(
        "PATCH",
        f"{api_client.GITHUB_API}/repos/{repo}/issues/{issue_number}",
        token,
        payload={"state": "closed", "state_reason": "completed"},
    )


def sync_unread_notice(repo: str, not_read: list[dict[str, Any]], token: str) -> None:
    """Open one notice issue on persistent read refusals and close it when all entries read."""
    try:
        if not not_read:
            for issue in _list_open_unread_notices(repo, token):
                number = int(issue["number"])
                _close_unread_notice(repo, number, token)
                print(
                    f"Closed resolved unread-tracker notice {repo}#{number}.",
                    file=sys.stderr,
                )
            return

        persistent: list[dict[str, Any]] = []
        for entry in not_read:
            error_text = str(entry.get("error") or entry.get("reason") or "")
            if _is_persistent_unread_error(error_text):
                persistent.append(entry)
            else:
                print(
                    f"Transient/rate-limit read error for {entry['repo']} "
                    f"({entry['workflow']}): {error_text}",
                    file=sys.stderr,
                )

        if not persistent:
            return

        existing = _list_open_unread_notices(repo, token)
        if existing:
            return

        body = _format_unread_notice_body(persistent)
        created = _create_unread_notice(repo, body, token)
        created_number = created.get("number")
        print(
            f"Opened unread-tracker notice {repo}#{created_number}.",
            file=sys.stderr,
        )
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"Failed to sync unread-tracker notice in {repo}: {exc}", file=sys.stderr)


def _normalize_workflow_file(workflow_path: str) -> str:
    """Normalize '.github/workflows/nightly.yml' or 'nightly.yml' to 'nightly.yml'."""
    return Path(workflow_path.strip()).name


def dead_schedule_issue_title(workflow_file: str) -> str:
    """Return the exact title used for Health 71 dead-schedule issues."""
    return f"Scheduled workflow `{_normalize_workflow_file(workflow_file)}` is failing every run"


def dead_schedule_marker(workflow_file: str) -> str:
    """Hidden HTML marker placed in dead-schedule issues to prevent duplicates."""
    return (
        f"{DEAD_SCHEDULE_MARKER_PREFIX}"
        f"{_normalize_workflow_file(workflow_file)}"
        f"{DEAD_SCHEDULE_MARKER_SUFFIX}"
    )


def extract_dead_schedule_workflow(body: str | None) -> str | None:
    """Return the normalized workflow filename from a dead-schedule issue marker."""
    if not body:
        return None
    match = _DEAD_SCHEDULE_MARKER_RE.search(body)
    return _normalize_workflow_file(match.group(1)) if match else None


def _extract_leading_dead_schedule_workflow(body: str | None) -> str | None:
    """Return the workflow filename only when ``body`` begins with a dead-schedule marker."""
    if not isinstance(body, str) or not body.strip():
        return None
    first_line = body.lstrip().splitlines()[0].strip()
    match = _DEAD_SCHEDULE_MARKER_RE.fullmatch(first_line)
    if not match:
        return None
    raw_workflow = match.group(1)
    if raw_workflow in {".", ".."} or any(ch in raw_workflow for ch in ("/", "\\", "?", "#", "%")):
        return None
    normalized = _normalize_workflow_file(raw_workflow)
    if not normalized or raw_workflow != normalized:
        return None
    if Path(normalized).suffix.lower() not in {".yml", ".yaml"}:
        return None
    return normalized


def _authenticated_actor_identity(token: str) -> tuple[str, int | None]:
    """Return ``(login, id)`` for the GitHub actor authenticated by ``token``."""
    payload = _gh_api("user", token)
    login = payload.get("login") if isinstance(payload, dict) else None
    if not isinstance(login, str) or not login.strip():
        raise ValueError("authenticated GitHub user response missing 'login'")
    raw_id = payload.get("id") if isinstance(payload, dict) else None
    if raw_id is None:
        actor_id: int | None = None
    elif isinstance(raw_id, int) and not isinstance(raw_id, bool):
        actor_id = raw_id
    else:
        raise ValueError("authenticated GitHub user response has invalid 'id'")
    return login.strip(), actor_id


def _authenticated_actor_login(token: str) -> str:
    """Return the GitHub login authenticated by ``token``."""
    login, _ = _authenticated_actor_identity(token)
    return login


def _dead_schedule_workflow_for_actor(
    issue: dict[str, Any],
    *,
    authenticated_login: str,
    authenticated_id: int | None = None,
) -> str | None:
    """Identify alert candidates from the creator and leading workflow marker."""
    expected_login = authenticated_login.strip()
    if not expected_login:
        return None
    user = issue.get("user")
    creator_login = user.get("login") if isinstance(user, dict) else None
    if not isinstance(creator_login, str) or not creator_login.strip():
        return None
    if creator_login.strip().casefold() != expected_login.casefold():
        return None
    if authenticated_id is not None:
        creator_id = user.get("id") if isinstance(user, dict) else None
        if isinstance(creator_id, bool) or not isinstance(creator_id, int):
            return None
        if creator_id != authenticated_id:
            return None
    if issue.get("performed_via_github_app") is not None:
        return None
    return _extract_leading_dead_schedule_workflow(issue.get("body"))


def _dead_schedule_ownership_receipt(
    repo: str, workflow: str, issue_id: Any, issue_number: Any, token: str
) -> str:
    """Bind the receipt to the issued GitHub identity and original workflow.

    The PAT is already available to the job. Rotating it invalidates prior
    receipts for automatic closure while preserving read-only alert tracking.
    """
    if (
        type(issue_id) is not int
        or issue_id < 1
        or type(issue_number) is not int
        or issue_number < 1
    ):
        raise ValueError("GitHub issue response missing a valid issue ID or number")
    payload = json.dumps(
        ["health-71:dead-schedule:v1", repo.casefold(), issue_id, issue_number, workflow]
    )
    digest = hmac.digest(token.encode(), payload.encode(), "sha256").hex()
    return f"<!-- health-71:dead-schedule:receipt:v1={digest} -->"


def _has_dead_schedule_ownership_receipt(repo: str, issue: dict[str, Any], token: str) -> bool:
    expected = _dead_schedule_ownership_receipt(
        repo, issue["workflow"], issue["id"], issue["number"], token
    )
    # The receipt is posted immediately after creation, before normal discussion.
    comments = api_client.fetch_issue_comments(repo, issue["number"], token)
    for comment in comments:
        body = comment.get("body") if isinstance(comment, dict) else None
        if isinstance(body, str) and body.isascii() and hmac.compare_digest(body, expected):
            return True
    return False


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _parse_iso(iso_timestamp: str) -> datetime:
    parsed = datetime.fromisoformat(iso_timestamp.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _is_not_found_error(exc: Exception) -> bool:
    text = str(exc)
    return "GitHub API error 404:" in text or "HTTP Error 404" in text


def _is_log_unavailable_error(exc: Exception) -> bool:
    text = str(exc)
    return _is_not_found_error(exc) or "GitHub API error 410:" in text


def _fleet_repositories(current_repo: str = "stranske/Workflows") -> list[str]:
    """Return registered consumer repositories plus ``current_repo``, deduplicated."""
    repos = extract_repos(CONSUMER_MANIFEST_PATH, require_block=True)
    ordered: list[str] = []
    seen: set[str] = set()
    for repo in [*repos, current_repo]:
        cleaned = repo.strip()
        if not cleaned or cleaned.casefold() in seen:
            continue
        seen.add(cleaned.casefold())
        ordered.append(cleaned)
    return ordered


def _is_daily_schedule(failed_timestamps_desc: list[datetime]) -> bool:
    """Return True when observed scheduled failures run at least once a day."""
    if len(failed_timestamps_desc) < 2:
        return False
    gaps_hours = sorted(
        (failed_timestamps_desc[idx] - failed_timestamps_desc[idx + 1]).total_seconds() / 3600.0
        for idx in range(len(failed_timestamps_desc) - 1)
    )
    mid = len(gaps_hours) // 2
    median_gap = (
        gaps_hours[mid]
        if len(gaps_hours) % 2 == 1
        else (gaps_hours[mid - 1] + gaps_hours[mid]) / 2.0
    )
    return median_gap <= DEAD_SCHEDULE_DAILY_MAX_GAP_HOURS


def _scheduled_run_wall_clock_minutes(run: dict[str, Any]) -> float | None:
    started_raw = run.get("run_started_at")
    updated_raw = run.get("updated_at")
    if not isinstance(started_raw, str) or not isinstance(updated_raw, str):
        return None
    try:
        return (_parse_iso(updated_raw) - _parse_iso(started_raw)).total_seconds() / 60.0
    except ValueError:
        return None


def _counts_as_failed_scheduled_run(run: dict[str, Any]) -> bool:
    conclusion = str(run.get("conclusion") or "")
    if conclusion in {"failure", "timed_out"}:
        return True
    if conclusion != "cancelled":
        return False
    minutes = _scheduled_run_wall_clock_minutes(run)
    return minutes is not None and minutes >= DEAD_SCHEDULE_MIN_JOB_TIMEOUT_CANCELLED_MINUTES


def _fetch_scheduled_runs_for_status(
    repo: str,
    token: str,
    cutoff: datetime,
    status: str,
) -> list[dict[str, Any]]:
    """Return scheduled workflow runs with the given GitHub ``status`` since ``cutoff``."""
    created_filter = cutoff.strftime("%Y-%m-%d")
    base_path = (
        f"repos/{repo}/actions/runs"
        f"?event=schedule&status={status}&created=>={created_filter}&per_page=100"
    )
    runs: list[dict[str, Any]] = []
    for page in range(1, DEAD_SCHEDULE_MAX_RUN_PAGES + 1):
        path = base_path if page == 1 else f"{base_path}&page={page}"
        try:
            payload = _gh_api(path, token)
        except Exception as exc:
            if _is_not_found_error(exc):
                if page == 1 and not runs:
                    raise
                return runs
            raise
        batch = payload.get("workflow_runs")
        if not isinstance(batch, list):
            raise ValueError(f"{repo}: invalid workflow_runs payload")
        oldest_in_batch: datetime | None = None
        for run in batch:
            if not isinstance(run, dict):
                continue
            created_raw = run.get("created_at")
            if not isinstance(created_raw, str) or not created_raw.strip():
                continue
            try:
                created_dt = _parse_iso(created_raw)
            except ValueError:
                continue
            if oldest_in_batch is None or created_dt < oldest_in_batch:
                oldest_in_batch = created_dt
            if str(run.get("event") or "") != "schedule":
                continue
            if created_dt < cutoff:
                continue
            runs.append(run)
        if len(batch) < 100 or (oldest_in_batch is not None and oldest_in_batch < cutoff):
            break
    return runs


def _fetch_failed_scheduled_runs(
    repo: str,
    token: str,
    cutoff: datetime,
) -> list[dict[str, Any]]:
    """Fetch failed, timed-out, and job-timeout cancelled scheduled runs since ``cutoff``."""
    merged: list[dict[str, Any]] = []
    seen_ids: set[Any] = set()
    for status in ("failure", "timed_out", "cancelled"):
        for run in _fetch_scheduled_runs_for_status(repo, token, cutoff, status):
            if not _counts_as_failed_scheduled_run(run):
                continue
            run_id = run.get("id")
            if run_id is not None:
                if run_id in seen_ids:
                    continue
                seen_ids.add(run_id)
            merged.append(run)
    return merged


def _fetch_last_good_scheduled_run(
    repo: str,
    workflow_file: str,
    token: str,
    *,
    completed_step: str | None = None,
) -> dict[str, Any] | None:
    """Return the newest successful scheduled run for ``workflow_file``, or None.

    When ``completed_step`` is set (Health 68 dead-schedule probing), the newest
    scheduled run whose comparison-complete marker step succeeded counts as "good".
    """
    if completed_step:
        executed = _latest_executable_run(
            repo,
            workflow_file,
            token,
            allowed_events=frozenset({"schedule"}),
            completed_step=completed_step,
        )
        return executed

    path = (
        f"repos/{repo}/actions/workflows/{workflow_file}/runs"
        "?event=schedule&status=success&per_page=1"
    )
    payload = _gh_api(path, token)
    runs = payload.get("workflow_runs")
    if not isinstance(runs, list):
        raise ValueError(f"{repo}/{workflow_file}: invalid workflow_runs payload")
    candidates = [
        run
        for run in runs
        if isinstance(run, dict)
        and str(run.get("event") or "") == "schedule"
        and str(run.get("conclusion") or "") == "success"
        and isinstance(run.get("created_at"), str)
        and run["created_at"].strip()
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda run: _parse_iso(str(run["created_at"])))


def _fetch_workflow_metadata(
    repo: str,
    workflow_ref: str | int,
    token: str,
) -> dict[str, Any] | None:
    """Return workflow metadata dict, or None when GitHub returns 404 (gone)."""
    try:
        return _gh_api(f"repos/{repo}/actions/workflows/{workflow_ref}", token)
    except Exception as exc:
        if _is_not_found_error(exc):
            return None
        raise


def _workflow_file_exists(repo: str, workflow_file: str, token: str) -> bool:
    """Return True when ``.github/workflows/{workflow_file}`` exists on default branch."""
    try:
        _gh_api(f"repos/{repo}/contents/.github/workflows/{workflow_file}", token)
        return True
    except Exception as exc:
        if _is_not_found_error(exc):
            return False
        raise


def _evaluate_dead_schedule(
    failed_runs_desc: list[dict[str, Any]],
    last_good_run: dict[str, Any] | None,
    now: datetime,
) -> dict[str, Any] | None:
    """Return dead-schedule assessment when a workflow meets the dead rule, else None.

    A workflow is dead when:
    1. Its last two scheduled runs failed (at least two failed scheduled runs occur
       strictly after the last good scheduled run, so neither a recovery after the
       latest failure nor a success between the last two failures qualifies).
    2. It has had no good scheduled run for at least 3 days (daily or more frequent)
       or 8 days (all other schedules), or has never had a good scheduled run.
    """
    last_good_dt: datetime | None = None
    if last_good_run is not None and isinstance(last_good_run.get("created_at"), str):
        last_good_dt = _parse_iso(last_good_run["created_at"])

    failures_after_good = [
        run
        for run in failed_runs_desc
        if last_good_dt is None or _parse_iso(str(run["created_at"])) > last_good_dt
    ]
    if len(failures_after_good) < DEAD_SCHEDULE_MIN_CONSECUTIVE_FAILURES:
        return None

    failure_times = [_parse_iso(str(run["created_at"])) for run in failures_after_good]
    is_daily = _is_daily_schedule(failure_times)
    threshold_days = (
        DEAD_SCHEDULE_DAILY_NO_SUCCESS_DAYS if is_daily else DEAD_SCHEDULE_OTHER_NO_SUCCESS_DAYS
    )
    if last_good_dt is not None and (now - last_good_dt) < timedelta(days=threshold_days):
        return None

    latest_failed = failures_after_good[0]
    oldest_failed = failures_after_good[-1]
    return {
        "daily": is_daily,
        "threshold_days": threshold_days,
        "failure_count": len(failures_after_good),
        "oldest_failure_at": str(oldest_failed["created_at"]),
        "latest_failure_at": str(latest_failed["created_at"]),
        "latest_failed_run_id": latest_failed.get("id"),
        "latest_failed_run_url": latest_failed.get("html_url"),
        "last_good_at": str(last_good_run["created_at"]) if last_good_run is not None else None,
        "last_good_url": last_good_run.get("html_url") if last_good_run is not None else None,
    }


def _scan_dead_schedules(
    repos: list[str] | None,
    token: str,
    *,
    now: datetime,
    current_repo: str = "stranske/Workflows",
) -> tuple[
    dict[str, Any],
    dict[tuple[str, str], dict[str, Any] | None],
    dict[tuple[str, str], dict[str, Any] | None],
]:
    target_repos = list(repos) if repos is not None else _fleet_repositories(current_repo)
    cutoff = now - timedelta(days=DEAD_SCHEDULE_LOOKBACK_DAYS)

    repos_scanned: list[str] = []
    repos_skipped_actions_off: list[str] = []
    not_read: list[dict[str, Any]] = []
    dead: list[dict[str, Any]] = []
    workflows_looked_at: set[tuple[str, str]] = set()
    workflow_meta_cache: dict[tuple[str, str], dict[str, Any] | None] = {}
    last_good_cache: dict[tuple[str, str], dict[str, Any] | None] = {}

    for repo in target_repos:
        try:
            permissions = _gh_api(f"repos/{repo}/actions/permissions", token)
            enabled = permissions.get("enabled")
            if not isinstance(enabled, bool):
                raise ValueError("actions/permissions response missing boolean 'enabled'")
        except Exception as exc:
            not_read.append({"repo": repo, "workflow": None, "error": str(exc)})
            continue

        if enabled is False:
            repos_skipped_actions_off.append(repo)
            continue

        try:
            failed_runs = _fetch_failed_scheduled_runs(repo, token, cutoff)
        except Exception as exc:
            not_read.append({"repo": repo, "workflow": None, "error": str(exc)})
            continue

        repos_scanned.append(repo)

        by_workflow: dict[str, list[dict[str, Any]]] = {}
        workflow_ids: dict[str, Any] = {}
        workflow_paths: dict[str, str] = {}
        workflow_names: dict[str, str] = {}
        for run in failed_runs:
            raw_path = str(run.get("path") or "").strip()
            wf_id = run.get("workflow_id")
            if raw_path:
                wf_file = _normalize_workflow_file(raw_path)
            elif wf_id is not None:
                try:
                    meta = _fetch_workflow_metadata(repo, wf_id, token)
                except Exception as exc:
                    not_read.append({"repo": repo, "workflow": str(wf_id), "error": str(exc)})
                    continue
                if meta is None or not meta.get("path"):
                    continue
                raw_path = str(meta["path"]).strip()
                wf_file = _normalize_workflow_file(raw_path)
                workflow_meta_cache[(repo, wf_file)] = meta
            else:
                continue

            by_workflow.setdefault(wf_file, []).append(run)
            if wf_id is not None and wf_file not in workflow_ids:
                workflow_ids[wf_file] = wf_id
            workflow_paths.setdefault(wf_file, raw_path or f".github/workflows/{wf_file}")
            if run.get("name") and wf_file not in workflow_names:
                workflow_names[wf_file] = str(run["name"])

        for wf_file, wf_runs in sorted(by_workflow.items()):
            completed_step = _execution_liveness_completed_step(repo, wf_file)
            if completed_step:
                filtered_runs: list[dict[str, Any]] = []
                step_lookup_failed = False
                for run in wf_runs:
                    try:
                        operational = _scheduled_run_is_good_for_dead_schedule(
                            repo, run, completed_step, token
                        )
                    except Exception as exc:
                        not_read.append({"repo": repo, "workflow": wf_file, "error": str(exc)})
                        step_lookup_failed = True
                        break
                    if operational:
                        continue
                    filtered_runs.append(run)
                if step_lookup_failed:
                    continue
                wf_runs = filtered_runs
            wf_runs_desc = sorted(
                wf_runs,
                key=lambda item: _parse_iso(str(item["created_at"])),
                reverse=True,
            )
            cache_key = (repo, wf_file)
            if cache_key not in workflow_meta_cache:
                try:
                    workflow_meta_cache[cache_key] = _fetch_workflow_metadata(repo, wf_file, token)
                except Exception as exc:
                    not_read.append({"repo": repo, "workflow": wf_file, "error": str(exc)})
                    continue

            meta = workflow_meta_cache[cache_key]
            if meta is None:
                continue
            state = str(meta.get("state") or "")
            if state != "active":
                continue

            workflows_looked_at.add(cache_key)
            if len(wf_runs_desc) < DEAD_SCHEDULE_MIN_CONSECUTIVE_FAILURES:
                continue

            try:
                last_good = _fetch_last_good_scheduled_run(
                    repo, wf_file, token, completed_step=completed_step
                )
            except Exception as exc:
                not_read.append({"repo": repo, "workflow": wf_file, "error": str(exc)})
                continue
            last_good_cache[cache_key] = last_good

            assessment = _evaluate_dead_schedule(wf_runs_desc, last_good, now)
            if assessment is None:
                continue

            dead.append(
                {
                    "repo": repo,
                    "workflow": wf_file,
                    "workflow_path": str(
                        meta.get("path") or workflow_paths.get(wf_file) or wf_file
                    ),
                    "workflow_id": meta.get("id") or workflow_ids.get(wf_file),
                    "workflow_name": str(
                        meta.get("name") or workflow_names.get(wf_file) or wf_file
                    ),
                    **assessment,
                }
            )

    dead.sort(
        key=lambda item: (
            str(item["last_good_at"] or item["oldest_failure_at"]),
            str(item["oldest_failure_at"]),
            str(item["repo"]),
            str(item["workflow"]),
        )
    )
    report = {
        "checked_at": now.isoformat().replace("+00:00", "Z"),
        "repos_scanned": repos_scanned,
        "repos_skipped_actions_off": repos_skipped_actions_off,
        "not_read": not_read,
        "refused_reads": len(not_read),
        "workflows_looked_at": len(workflows_looked_at),
        "workflows_looked_at_keys": sorted(f"{r}:{w}" for r, w in workflows_looked_at),
        "dead": dead,
    }
    return report, workflow_meta_cache, last_good_cache


def find_dead_schedules(
    repos: list[str] | None = None,
    token: str | None = None,
    *,
    now: datetime | None = None,
    current_repo: str = "stranske/Workflows",
) -> dict[str, Any]:
    """Find scheduled workflows across the fleet that fail every run.

    For each enabled repository from ``scripts/list_registered_consumer_repos.py``
    and ``current_repo``, queries once for failed scheduled runs of the last 8
    days, and only for workflows in that answer queries the last good scheduled
    run. Excludes repositories whose Actions are off and disabled workflows.
    Unreadable responses are recorded under ``not_read`` and never count as
    healthy or dead.
    """
    auth = token if token is not None else _github_token()
    now_dt = now if now is not None else _utc_now()
    report, _, _ = _scan_dead_schedules(repos, auth, now=now_dt, current_repo=current_repo)
    return report


def _sanitize_inline_code(text: str) -> str:
    """Prevent backticks or newlines from escaping inline code spans in Markdown."""
    cleaned = " ".join(str(text).split()).replace("`", "'")
    return cleaned or "unknown"


def _markdown_fence_for(text: str) -> str:
    """Return a backtick fence longer than any backtick run inside ``text``."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def _tail_log_lines(log_text: str, max_lines: int = DEAD_SCHEDULE_LOG_TAIL_LINES) -> str:
    lines = [line.rstrip("\r") for line in log_text.splitlines()]
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return "(no log output)"
    return "\n".join(lines[-max_lines:])


def _fetch_failure_details(
    repo: str,
    run_id: Any,
    token: str,
) -> dict[str, str]:
    """Fetch failing job, failing step, and last 15 lines of the job log."""
    details = {
        "failing_job": "unknown",
        "failing_step": "unknown",
        "log_tail": "(log unavailable)",
    }
    if run_id is None:
        return details

    payload = _gh_api(f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100", token)
    jobs = payload.get("jobs")
    if not isinstance(jobs, list) or not jobs:
        return details

    failed_job = next(
        (job for job in jobs if isinstance(job, dict) and job.get("conclusion") == "failure"),
        None,
    )
    if failed_job is None:
        failed_job = next(
            (
                job
                for job in jobs
                if isinstance(job, dict)
                and job.get("conclusion") not in {None, "", "success", "skipped"}
            ),
            None,
        )
    if failed_job is None:
        return details

    details["failing_job"] = str(failed_job.get("name") or "unknown")
    steps = failed_job.get("steps")
    if isinstance(steps, list):
        failed_step = next(
            (
                step
                for step in steps
                if isinstance(step, dict) and step.get("conclusion") == "failure"
            ),
            None,
        )
        if failed_step is not None:
            details["failing_step"] = str(failed_step.get("name") or "unknown")

    job_id = failed_job.get("id")
    if isinstance(job_id, int) and "/" in repo:
        owner, repo_name = repo.split("/", 1)
        try:
            raw_log = api_client.fetch_actions_job_log(owner, repo_name, job_id, token)
            details["log_tail"] = _tail_log_lines(raw_log, DEAD_SCHEDULE_LOG_TAIL_LINES)
        except Exception as exc:
            if not _is_log_unavailable_error(exc):
                raise
            details["log_tail"] = "(log unavailable)"
    return details


def build_dead_schedule_issue(
    entry: dict[str, Any],
    failure_details: dict[str, str] | None = None,
) -> tuple[str, str]:
    """Build an issue title and AGENT_ISSUE_FORMAT-compliant body for a dead schedule."""
    details = failure_details or {}
    wf_file = _normalize_workflow_file(str(entry["workflow"]))
    wf_path = str(entry.get("workflow_path") or f".github/workflows/{wf_file}")
    if not wf_path.startswith(".github/workflows/"):
        wf_path = f".github/workflows/{wf_file}"

    failing_job = _sanitize_inline_code(details.get("failing_job") or "unknown")
    failing_step = _sanitize_inline_code(details.get("failing_step") or "unknown")
    log_tail = str(details.get("log_tail") or "(log unavailable)")
    log_fence = _markdown_fence_for(log_tail)

    last_good_at = entry.get("last_good_at")
    last_good_url = entry.get("last_good_url")
    if last_good_at and last_good_url:
        last_good_display = f"{last_good_at} ({last_good_url})"
    elif last_good_at:
        last_good_display = str(last_good_at)
    else:
        last_good_display = "never"

    failure_count = int(entry.get("failure_count") or 0)
    latest_failed_url = str(entry.get("latest_failed_run_url") or "unavailable")
    latest_failure_at = str(entry.get("latest_failure_at") or "unknown")
    threshold_days = int(entry.get("threshold_days") or DEAD_SCHEDULE_OTHER_NO_SUCCESS_DAYS)
    marker = dead_schedule_marker(wf_file)

    title = dead_schedule_issue_title(wf_file)
    body = (
        f"{marker}\n\n"
        "## Why\n\n"
        f"Scheduled runs of `{wf_path}` have failed consecutively with no passing scheduled run "
        f"for at least {threshold_days} days.\n\n"
        f"- Workflow: `{wf_path}`\n"
        f"- Failing job: `{failing_job}`\n"
        f"- Failing step: `{failing_step}`\n"
        f"- Last good scheduled run: {last_good_display}\n"
        f"- Failed scheduled runs (last {DEAD_SCHEDULE_LOOKBACK_DAYS} days): {failure_count}\n"
        f"- Latest failed run: {latest_failed_url} ({latest_failure_at})\n\n"
        f"Last {DEAD_SCHEDULE_LOG_TAIL_LINES} lines of the failing job log:\n\n"
        f"{log_fence}text\n{log_tail}\n{log_fence}\n\n"
        "## Scope\n\n"
        f"- `{wf_path}` and the code or configuration executed by job `{failing_job}`, "
        f"step `{failing_step}`.\n\n"
        "## Tasks\n\n"
        f"- [ ] Inspect job `{failing_job}` and step `{failing_step}` in `{wf_path}` "
        f"(latest failed run: {latest_failed_url}) to determine why scheduled runs fail.\n"
        f"- [ ] Repair `{wf_path}` or the command invoked by step `{failing_step}` so the "
        "scheduled workflow runs without error.\n"
        f"- [ ] Add or update a regression test covering the failure mode in `{wf_path}`.\n\n"
        "## Acceptance Criteria\n\n"
        f'- [ ] `{wf_path}` parses without YAML error (`python -c "import yaml; '
        f"yaml.safe_load(open('{wf_path}'))\"`) and the repository verification tests "
        "(`python -m pytest` or the relevant test target) pass.\n"
        f"- [ ] The failure from job `{failing_job}` / step `{failing_step}` is verified "
        f"resolved by automated test or manual dispatch (`gh workflow run {wf_file}` when "
        "`workflow_dispatch` is configured).\n\n"
        "## Non-Goals\n\n"
        f"- Do not disable or delete `{wf_path}` solely to silence this alert unless the "
        "schedule is intentionally retired.\n\n"
        "## Effect to look for after the merge\n\n"
        f"The next scheduled run of `{wf_path}` produces a good scheduled run "
        "(`conclusion: success`), after which Health 71 closes this issue automatically.\n"
    )
    return title, body


def _list_dead_schedule_issues(
    repo: str,
    token: str,
    *,
    state: str = "open",
    since: str | None = None,
    authenticated_login: str | None = None,
    authenticated_id: int | None = None,
) -> list[dict[str, Any]]:
    """List alert candidates for deduplication and the UTC opening budget."""
    if isinstance(authenticated_login, str) and authenticated_login.strip():
        actor_login = authenticated_login.strip()
        actor_id = authenticated_id
    else:
        actor_login, actor_id = _authenticated_actor_identity(token)
    matched: list[dict[str, Any]] = []
    page = 1
    while True:
        batch = api_client.fetch_issues(
            repo,
            token,
            labels=None,
            page=page,
            per_page=100,
            state=state,
            since=since,
        )
        for issue in batch:
            if not isinstance(issue, dict) or "pull_request" in issue:
                continue
            wf_file = _dead_schedule_workflow_for_actor(
                issue,
                authenticated_login=actor_login,
                authenticated_id=actor_id,
            )
            if wf_file is None:
                continue
            user = issue.get("user")
            creator_login = str(user["login"]).strip() if isinstance(user, dict) else ""
            raw_creator_id = user.get("id") if isinstance(user, dict) else None
            creator_id = (
                raw_creator_id
                if isinstance(raw_creator_id, int) and not isinstance(raw_creator_id, bool)
                else None
            )
            matched.append(
                {
                    "repo": repo,
                    "workflow": wf_file,
                    "id": issue.get("id"),
                    "number": int(issue["number"]),
                    "state": str(issue.get("state") or state),
                    "created_at": str(issue.get("created_at") or ""),
                    "html_url": issue.get("html_url"),
                    "creator_login": creator_login,
                    "creator_id": creator_id,
                }
            )
        if len(batch) < 100:
            break
        page += 1
    return matched


def _list_open_dead_schedule_issues(
    repo: str,
    token: str,
    *,
    authenticated_login: str | None = None,
    authenticated_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return open dead-schedule alert candidates in ``repo``."""
    return _list_dead_schedule_issues(
        repo,
        token,
        state="open",
        authenticated_login=authenticated_login,
        authenticated_id=authenticated_id,
    )


def manage_dead_schedules(
    repos: list[str] | None = None,
    token: str | None = None,
    *,
    now: datetime | None = None,
    current_repo: str = "stranske/Workflows",
    max_open_per_day: int = DEAD_SCHEDULE_MAX_OPEN_PER_DAY,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Detect dead scheduled workflows, close resolved issues, and open up to 3/day."""
    auth = token if token is not None else _github_token()
    now_dt = now if now is not None else _utc_now()
    today_utc = now_dt.astimezone(UTC).date()
    day_start_iso = (
        datetime(today_utc.year, today_utc.month, today_utc.day, tzinfo=UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )

    scan, workflow_meta_cache, last_good_cache = _scan_dead_schedules(
        repos, auth, now=now_dt, current_repo=current_repo
    )
    not_read: list[dict[str, Any]] = list(scan["not_read"])
    workflows_looked_at_keys: set[str] = set(scan["workflows_looked_at_keys"])
    write_errors: list[dict[str, Any]] = []

    open_issues_by_repo: dict[str, list[dict[str, Any]]] = {}
    closed_issues_since_today_by_repo: dict[str, list[dict[str, Any]]] = {}
    issue_list_unreadable: set[str] = set()
    authenticated_login: str | None = None
    authenticated_id: int | None = None
    if scan["repos_scanned"]:
        try:
            authenticated_login, authenticated_id = _authenticated_actor_identity(auth)
        except Exception as exc:
            not_read.append(
                {
                    "repo": current_repo,
                    "workflow": None,
                    "error": f"unable to verify Health 71 actor identity: {exc}",
                }
            )
            issue_list_unreadable.update(scan["repos_scanned"])

    for repo in scan["repos_scanned"]:
        if authenticated_login is None:
            continue
        try:
            open_issues_by_repo[repo] = _list_dead_schedule_issues(
                repo,
                auth,
                state="open",
                authenticated_login=authenticated_login,
                authenticated_id=authenticated_id,
            )
        except Exception as exc:
            not_read.append({"repo": repo, "workflow": None, "error": str(exc)})
            issue_list_unreadable.add(repo)
            continue
        try:
            closed_issues_since_today_by_repo[repo] = _list_dead_schedule_issues(
                repo,
                auth,
                state="closed",
                since=day_start_iso,
                authenticated_login=authenticated_login,
                authenticated_id=authenticated_id,
            )
        except Exception as exc:
            not_read.append({"repo": repo, "workflow": None, "error": str(exc)})

    opened_today_keys: set[tuple[str, int]] = set()
    for issues in (
        *open_issues_by_repo.values(),
        *closed_issues_since_today_by_repo.values(),
    ):
        for issue in issues:
            created_raw = issue.get("created_at")
            if not created_raw:
                continue
            try:
                if _parse_iso(created_raw).astimezone(UTC).date() == today_utc:
                    opened_today_keys.add((str(issue["repo"]), int(issue["number"])))
            except ValueError:
                continue
    already_opened_today = len(opened_today_keys)

    closed: list[dict[str, Any]] = []
    already_open: list[dict[str, Any]] = []
    open_workflow_keys: set[tuple[str, str]] = set()

    for repo, issues in open_issues_by_repo.items():
        for issue in issues:
            wf_file = issue["workflow"]
            cache_key = (repo, wf_file)
            workflows_looked_at_keys.add(f"{repo}:{wf_file}")
            close_reason: str | None = None
            read_failed = False

            if cache_key not in workflow_meta_cache:
                try:
                    workflow_meta_cache[cache_key] = _fetch_workflow_metadata(repo, wf_file, auth)
                except Exception as exc:
                    not_read.append({"repo": repo, "workflow": wf_file, "error": str(exc)})
                    read_failed = True

            if not read_failed:
                meta = workflow_meta_cache[cache_key]
                if meta is None:
                    close_reason = f"workflow file `.github/workflows/{wf_file}` is gone"
                elif str(meta.get("state") or "") != "active":
                    close_reason = (
                        f"workflow `.github/workflows/{wf_file}` is switched off "
                        f"(`{meta.get('state')}`)"
                    )

            if not read_failed and close_reason is None:
                try:
                    file_exists = _workflow_file_exists(repo, wf_file, auth)
                except Exception as exc:
                    not_read.append({"repo": repo, "workflow": wf_file, "error": str(exc)})
                    read_failed = True
                else:
                    if not file_exists:
                        close_reason = f"workflow file `.github/workflows/{wf_file}` is gone"

            if not read_failed and close_reason is None:
                if cache_key not in last_good_cache:
                    try:
                        completed_step = _execution_liveness_completed_step(repo, wf_file)
                        last_good_cache[cache_key] = _fetch_last_good_scheduled_run(
                            repo, wf_file, auth, completed_step=completed_step
                        )
                    except Exception as exc:
                        not_read.append({"repo": repo, "workflow": wf_file, "error": str(exc)})
                        read_failed = True
                if not read_failed:
                    last_good = last_good_cache[cache_key]
                    if (
                        last_good is not None
                        and issue.get("created_at")
                        and _parse_iso(str(last_good["created_at"]))
                        > _parse_iso(str(issue["created_at"]))
                    ):
                        run_url = last_good.get("html_url") or last_good["created_at"]
                        if str(last_good.get("conclusion") or "") == "success":
                            recovery = "succeeded"
                        else:
                            recovery = "completed its comparison (drift reported)"
                        close_reason = (
                            f"first good scheduled run {recovery} after this issue was opened: "
                            f"{run_url} ({last_good['created_at']})"
                        )

            if close_reason is not None:
                try:
                    verified_owner = _has_dead_schedule_ownership_receipt(repo, issue, auth)
                except Exception as exc:
                    not_read.append({"repo": repo, "workflow": wf_file, "error": str(exc)})
                    verified_owner = False
                if not verified_owner:
                    open_workflow_keys.add(cache_key)
                    already_open.append(issue)
                    continue
                if not dry_run:
                    try:
                        api_client.close_issue(repo, issue["number"], auth)
                    except Exception as exc:
                        write_errors.append(
                            {
                                "repo": repo,
                                "workflow": wf_file,
                                "action": "close",
                                "issue": issue["number"],
                                "error": str(exc),
                            }
                        )
                        open_workflow_keys.add(cache_key)
                        already_open.append(issue)
                        continue
                    try:
                        api_client.create_issue_comment(
                            repo,
                            issue["number"],
                            auth,
                            f"Closed automatically by Health 71: {close_reason}.",
                        )
                    except Exception as exc:
                        write_errors.append(
                            {
                                "repo": repo,
                                "workflow": wf_file,
                                "action": "comment",
                                "issue": issue["number"],
                                "error": str(exc),
                            }
                        )
                closed.append({**issue, "reason": close_reason})
            else:
                open_workflow_keys.add(cache_key)
                already_open.append(issue)

    opened: list[dict[str, Any]] = []
    deferred: list[dict[str, Any]] = []
    daily_budget = max(0, max_open_per_day - already_opened_today)

    for entry in scan["dead"]:
        repo = str(entry["repo"])
        wf_file = str(entry["workflow"])
        if repo in issue_list_unreadable:
            continue
        if (repo, wf_file) in open_workflow_keys:
            continue
        if len(opened) >= daily_budget:
            deferred.append(entry)
            continue

        try:
            if not _workflow_file_exists(repo, wf_file, auth):
                continue
        except Exception as exc:
            not_read.append({"repo": repo, "workflow": wf_file, "error": str(exc)})
            continue

        try:
            details = _fetch_failure_details(repo, entry.get("latest_failed_run_id"), auth)
        except Exception as exc:
            not_read.append({"repo": repo, "workflow": wf_file, "error": str(exc)})
            details = {
                "failing_job": "unknown",
                "failing_step": "unknown",
                "log_tail": "(log unavailable)",
            }

        title, body = build_dead_schedule_issue(entry, details)
        if dry_run:
            opened.append(
                {
                    "repo": repo,
                    "workflow": wf_file,
                    "title": title,
                    "number": None,
                    "html_url": None,
                }
            )
            open_workflow_keys.add((repo, wf_file))
            continue

        try:
            created = api_client.create_issue(
                repo,
                auth,
                title,
                body,
                labels=[DEAD_SCHEDULE_LABEL],
            )
        except Exception as exc:
            write_errors.append(
                {
                    "repo": repo,
                    "workflow": wf_file,
                    "action": "open",
                    "error": str(exc),
                }
            )
            continue

        opened.append(
            {
                "repo": repo,
                "workflow": wf_file,
                "title": title,
                "number": created.get("number"),
                "html_url": created.get("html_url"),
            }
        )
        open_workflow_keys.add((repo, wf_file))
        try:
            receipt = _dead_schedule_ownership_receipt(
                repo, wf_file, created.get("id"), created.get("number"), auth
            )
            api_client.create_issue_comment(repo, created["number"], auth, receipt)
        except Exception as exc:
            write_errors.append(
                {
                    "repo": repo,
                    "workflow": wf_file,
                    "action": "record ownership",
                    "issue": created.get("number"),
                    "error": str(exc),
                }
            )

    refused_reads = len(not_read)
    refused_writes = len(write_errors)
    return {
        "checked_at": scan["checked_at"],
        "repos_scanned": scan["repos_scanned"],
        "repos_skipped_actions_off": scan["repos_skipped_actions_off"],
        "workflows_looked_at": len(workflows_looked_at_keys),
        "dead": scan["dead"],
        "already_open": already_open,
        "opened": opened,
        "closed": closed,
        "deferred": deferred,
        "not_read": not_read,
        "write_errors": write_errors,
        "refused_reads": refused_reads,
        "refused_writes": refused_writes,
        "refused_total": refused_reads + refused_writes,
    }


def format_dead_schedule_summary(report: dict[str, Any]) -> str:
    """Format the dead-schedule job summary required by Health 71."""
    dead_items = report.get("dead") or []
    already_open_items = report.get("already_open") or []
    opened_items = report.get("opened") or []
    closed_items = report.get("closed") or []
    not_read_items = report.get("not_read") or []
    write_errors = report.get("write_errors") or []

    lines = [
        "## Dead scheduled workflows",
        "",
        f"- scheduled workflows looked at: {report.get('workflows_looked_at', 0)}",
        f"- dead {len(dead_items)}",
        f"- issue already open: {len(already_open_items)}",
        f"- opened today: {len(opened_items)}",
        f"- closed today: {len(closed_items)}",
        f"- not read: {len(not_read_items)}",
    ]

    if dead_items:
        lines.extend(["", "### Dead workflows"])
        for item in dead_items:
            last_good = item.get("last_good_at") or "never"
            lines.append(
                f"- `{item['repo']}` `{item['workflow']}` "
                f"(failures: {item['failure_count']}, last good: {last_good})"
            )

    if opened_items:
        lines.extend(["", "### Opened today"])
        for item in opened_items:
            ref = f"#{item['number']}" if item.get("number") is not None else "(dry-run)"
            lines.append(f"- `{item['repo']}` `{item['workflow']}` -> {ref}")

    if closed_items:
        lines.extend(["", "### Closed today"])
        for item in closed_items:
            lines.append(
                f"- `{item['repo']}` `{item['workflow']}` #{item['number']}: {item['reason']}"
            )

    if not_read_items:
        lines.extend(["", "### Not read"])
        for item in not_read_items:
            target = (
                f"`{item['repo']}` `{item['workflow']}`"
                if item.get("workflow")
                else f"`{item['repo']}`"
            )
            lines.append(f"- {target}: not read ({item['error']})")

    if write_errors:
        lines.extend(["", "### Refused writes"])
        for err in write_errors:
            lines.append(f"- `{err['repo']}` `{err['workflow']}` ({err['action']}): {err['error']}")

    return "\n".join(lines) + "\n"


def _dead_schedules_token() -> str:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        return token
    if os.environ.get("GITHUB_ACTIONS") == "true":
        raise RuntimeError(
            "OWNER_PR_PAT / GH_TOKEN is not set; refusing to fall back in GitHub Actions"
        )
    return _github_token()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "stranske/Workflows"))
    parser.add_argument("--comment-on-failure", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--dead-schedules", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--summary-file")
    args = parser.parse_args(argv)

    if args.dead_schedules:
        try:
            token = _dead_schedules_token()
        except Exception as exc:
            print(f"::error::{exc}", file=sys.stderr)
            return 1

        report = manage_dead_schedules(
            token=token,
            current_repo=args.repo,
            dry_run=args.dry_run,
        )
        summary = format_dead_schedule_summary(report)
        if args.summary_file:
            with Path(args.summary_file).open("a", encoding="utf-8") as handle:
                handle.write(summary)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(summary, end="")
        refused_total = int(report["refused_total"])
        if refused_total > 0:
            print(
                f"::error::{refused_total} fleet read(s) or write(s) refused "
                f"(not read: {report['refused_reads']}, refused writes: {report['refused_writes']})",
                file=sys.stderr,
            )
            return 1
        return 0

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
    healthy = [item for item in results if item.get("healthy") is True]
    unhealthy = [item for item in results if item.get("healthy") is False]
    not_read = [item for item in results if item.get("healthy") is None]
    summary_line = (
        f"Summary: healthy {len(healthy)}, unhealthy {len(unhealthy)}, not read {len(not_read)}"
    )

    if args.json:
        print(
            json.dumps(
                {
                    "results": results,
                    "healthy_count": len(healthy),
                    "unhealthy_count": len(unhealthy),
                    "not_read_count": len(not_read),
                    "summary": summary_line,
                },
                indent=2,
            )
        )
    else:
        for item in results:
            if item.get("healthy") is True:
                status = "healthy"
            elif item.get("healthy") is None:
                status = "not read"
            else:
                status = "UNHEALTHY"
            print(f"{item['workflow']}\t{status}\t{item}")
        print(summary_line)

    if args.comment_on_failure:
        if unhealthy:
            comment_unhealthy_trackers(unhealthy, token)
        sync_unread_notice(args.repo, not_read, token)

    if unhealthy:
        return 1
    if not_read:
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
