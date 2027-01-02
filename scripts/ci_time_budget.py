#!/usr/bin/env python3
"""Daily advisory CI budget, with durable observations and a one-window drain.

Durations are minutes. Each Gate run contributes its slowest executed job;
short setup/summary jobs must not dilute the test matrix's bottleneck.
Workflows also reports advisory wall-clock timing through the Gate summary.

Filed issues ask an agent for the code change only; the multi-day series is
this job's observation, never an acceptance criterion. After a fix closes an
issue, refiling waits one series window so the trailing p50 holds only
post-fix runs.
Run with ``python -m scripts.ci_time_budget`` from the Workflows checkout.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from scripts import api_client
from scripts.list_registered_consumer_repos import extract_repos, is_owner_excluded

BASE_SHARE = 0.05
DOUBLING_DISTANCE = 0.25
MAX_SHARE = 0.5
TARGET_MINUTES = 10.0
WALL_CLOCK_THRESHOLD_MINUTES = 10.0
# ONE series window, defined once and consumed by every window this job applies:
# the trailing Gate measurement, the consecutive healthy daily p50s that close an
# issue, and the refile hold after a fix closes an issue. A shared name cannot
# drift; a matching pair of literals can (latched-gate rule).
SERIES_WINDOW_DAYS = 7
# This job posts RECOVERY_CLOSE_TEXT before its recovery PATCH and, once the PATCH
# succeeds, a RECOVERY_CLOSE_MARK comment naming the exact closed_at it produced.
RECOVERY_CLOSE_TEXT = "Closing after confirmed recovery."
RECOVERY_CLOSES_KEEP = 50  # recovery closes kept in the report row, newest last
RECOVERY_CLOSE_MARK = re.compile(r"<!-- ci-time-budget:recovery-close closed_at=(\S+) -->")
REPORT_PATH = Path("docs/reports/ci-budget.json")
REPORT_BRANCH = "ci-time-budget"
SOURCE_REPO = "stranske/Workflows"
# Older caches may contain jobs fetched from a superseding attempt.
RUN_SUMMARY_SCHEMA = "ci-budget-run-summary/v3"
JOB_CACHE_SCHEMA = "ci-budget-jobs/v2"
CONTENTS_METADATA_ACCEPT = "application/vnd.github.object+json"
# Seconds one invocation may wait on throttling. Backfill reads must leave
# CHECKPOINT_WAIT_SECONDS of it, and CHECKPOINT_QUOTA_RESERVE requests, so the
# summaries collected so far can still be published. A halt lasts one invocation.
THROTTLE_RETRY_BUDGET_SECONDS = 120.0
CHECKPOINT_WAIT_SECONDS = 60.0
CHECKPOINT_QUOTA_RESERVE = 250
# Wall-clock seconds one invocation may spend on Actions backfill reads before
# halting so checkpoint publishing, issue reconciliation, cache retention, and
# artifact upload finish well below the hosted job timeout (see health-85 workflow).
BACKFILL_WALL_CLOCK_BUDGET_SECONDS = 35 * 60.0
BACKFILL_WALL_CLOCK_ERROR = "Backfill wall-clock budget exhausted"
# Reserved wall-clock after backfill for publish, reconcile, cache save, and artifacts.
PUBLISH_HEADROOM_SECONDS = 25 * 60.0
# Dedicated wait budget for durable report/checkpoint publication when the active
# credential hits a rate limit and no separate publish credential can write.
# Kept strictly below PUBLISH_HEADROOM_SECONDS so post-backfill steps still finish.
PUBLISH_THROTTLE_WAIT_BUDGET_SECONDS = 20 * 60.0
# Minimum elapsed seconds between incremental per-repo checkpoint publishes
# during a multi-repo backfill so progress survives runner interruption without
# creating a commit per repository on fast warm runs.
CHECKPOINT_INTERVAL_SECONDS = 5 * 60.0
# Concurrent job-list reads. Serial reads (about 3 s each) finish fewer runs in the
# wall-clock budget than the fleet adds per day, so the backlog could never drain.
# This changes only the pace: still one job-list read per missing run, and the
# wall-clock deadline and quota reserve are checked before every batch of this size.
BACKFILL_READ_WORKERS = 4
# Job lists one invocation may read, so catching up cannot spend the hourly API quota
# this token shares with the rest of the fleet. It resets every invocation and must
# stay above the fleet's daily inflow (about 750 Gate runs) for the backlog to drain.
BACKFILL_READ_LIMIT = 2000
BACKFILL_READ_LIMIT_ERROR = "Backfill read limit reached"
MEASURED_CONCLUSIONS = frozenset({"success", "failure", "timed_out"})


class MeasurementStopped(RuntimeError):
    """Measurement interrupted; carries durable summaries collected so far."""

    def __init__(self, message: str, *, run_summaries: dict):
        super().__init__(message)
        self.run_summaries = run_summaries


def _backfill_budget_exhausted(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= deadline


def _last_measured_day(row: dict) -> str:
    series = row.get("p50_series")
    if not isinstance(series, dict):
        return ""
    return max((day for day, value in series.items() if value is not None), default="")


def _stalled_last_attempt(row: dict) -> bool:
    if "backfill_stalled" in row:
        return bool(row["backfill_stalled"])
    return bool(row.get("error") == BACKFILL_WALL_CLOCK_ERROR and row.get("run_summaries"))


def _last_attempted_at(row: dict) -> str:
    recorded = row.get("backfill_attempted_at")
    if isinstance(recorded, str) and recorded:
        return recorded
    if row.get("status") == "measured":
        return str(row.get("measured_at") or _last_measured_day(row))
    if row.get("error") == BACKFILL_WALL_CLOCK_ERROR and row.get("run_summaries"):
        return str(row.get("measured_at") or "")
    return ""


def _order_repos(target_repos: list[str], previous: dict, pending: dict[str, int]) -> list[str]:
    """Order repos so cutoffs cannot starve tail repos or break Workflows' series."""

    def sort_key(repo: str) -> tuple[str, int, int, int, str]:
        row = previous.get(repo) or {}
        stalled = _stalled_last_attempt(row)
        attempted_at = _last_attempted_at(row)
        # Give the least recently attempted repositories first use of the shared
        # budget so no single repo (including Workflows) can starve the fleet.
        # Among equally stale repositories, rotate stalled repos last and prefer
        # Workflows first so a slow consumer cannot break its seven-day series.
        # Among otherwise equal repos, finish smaller backlogs first.
        return (
            attempted_at,
            int(stalled),
            0 if repo == SOURCE_REPO else 1,
            pending.get(repo, 0),
            repo,
        )

    return sorted(target_repos, key=sort_key)


@contextlib.contextmanager
def _checkpoint_publish_scope(api: Any, *, allow_long_wait: bool = True):
    had_attr = hasattr(api, "_publishing_checkpoint")
    prior = getattr(api, "_publishing_checkpoint", False)
    if had_attr and allow_long_wait:
        api._publishing_checkpoint = True
    try:
        yield
    finally:
        if had_attr:
            api._publishing_checkpoint = prior


def _recoverable_measurement_row(row: dict) -> bool:
    return row.get("error") in {BACKFILL_WALL_CLOCK_ERROR, BACKFILL_READ_LIMIT_ERROR}


def _hard_failure_exit(errors: list[str], report: dict) -> int:
    """Non-zero only when reconciliation fails or measurement cannot resume next run."""
    for error in errors:
        if error.endswith(": issue reconciliation failed"):
            return 1
        suffix = ": measurement unavailable"
        if error.endswith(suffix):
            repo = error[: -len(suffix)]
            if not _recoverable_measurement_row(report.get(repo, {})):
                return 1
            continue
        return 1
    return 0


def _configure_line_buffered_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            with contextlib.suppress(OSError, ValueError):
                reconfigure(line_buffering=True)


def _github_error_message(detail: Any) -> str:
    if isinstance(detail, dict):
        return str(detail.get("message") or "")
    return str(detail or "")


def _header_number(headers: Any, name: str) -> float | None:
    if not headers:
        return None
    try:
        value = headers.get(name)
    except AttributeError:
        return None
    if value is None and hasattr(headers, "items"):
        target = name.lower()
        for key, candidate in headers.items():
            if str(key).lower() == target:
                value = candidate
                break
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _is_throttled(status_code: int, detail: Any, headers: Any) -> bool:
    """Primary or secondary limit, as opposed to a permission 403."""
    return status_code == 429 or (
        status_code == 403
        and (
            "rate limit" in _github_error_message(detail).lower()
            or _header_number(headers, "Retry-After") is not None
            or _header_number(headers, "X-RateLimit-Remaining") == 0
        )
    )


def _throttle_delay(headers: Any) -> float:
    """GitHub's guidance: Retry-After, else the quota reset, else at least a minute."""
    retry_after = _header_number(headers, "Retry-After")
    if retry_after is not None:
        return max(0.0, retry_after)
    reset = _header_number(headers, "X-RateLimit-Reset")
    if _header_number(headers, "X-RateLimit-Remaining") == 0 and reset is not None:
        return max(0.0, reset - time.time())
    return 60.0


def immutable_run_identity(repo: str, run: dict) -> dict | None:
    identity = {key: run.get(key) for key in ("id", "run_attempt", "head_sha", "updated_at")}
    identity["repo"] = repo
    if (
        run.get("status") == "completed"
        and type(identity["id"]) is int
        and identity["id"] > 0
        and type(identity["run_attempt"]) is int
        and identity["run_attempt"] > 0
        and re.fullmatch(r"[0-9a-f]{40}", str(identity["head_sha"]))
        and isinstance(identity["updated_at"], str)
        and identity["updated_at"]
    ):
        return identity
    return None


def run_summary_key(identity: dict) -> str:
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def prune_run_summaries(summaries: dict, start: datetime) -> dict:
    kept: dict = {}
    for key, summary in summaries.items():
        if not isinstance(summary, dict) or summary.get("schema") != RUN_SUMMARY_SCHEMA:
            continue
        identity = summary.get("identity")
        if not isinstance(identity, dict):
            continue
        updated_at = identity.get("updated_at")
        if not isinstance(updated_at, str) or not updated_at:
            continue
        try:
            if timestamp(updated_at) >= start:
                kept[key] = summary
        except ValueError:
            continue
    return kept


def _fetch_run_jobs(api: GitHub, repo: str, run: dict) -> list[dict]:
    path = f"/repos/{repo}/actions/runs/{run['id']}"
    attempt = run.get("run_attempt")
    if type(attempt) is int and attempt > 0:
        return api.pages(f"{path}/attempts/{attempt}/jobs", "jobs")
    return api.pages(f"{path}/jobs", "jobs", filter="latest")


class GitHub:
    """Use the shared retry client; never blindly retry issue creation."""

    def __init__(self, token: str):
        self.token = token
        self.cache_dir = Path(os.environ.get("CI_TIME_BUDGET_CACHE", ".cache/ci-time-budget"))
        self.backfill_halted = False
        self.rate_limited = False
        self.backfill_deadline: float | None = None
        self.backfill_reads_left = BACKFILL_READ_LIMIT
        self.throttle_retry_budget = THROTTLE_RETRY_BUDGET_SECONDS
        self.publish_throttle_retry_budget = PUBLISH_THROTTLE_WAIT_BUDGET_SECONDS
        self._publishing_checkpoint = False
        self._throttle_lock = threading.Lock()
        self._session = api_client.requests.Session() if api_client.requests else None

    @staticmethod
    def _blocks_backfill_reads(method: str, path: str) -> bool:
        if method != "GET":
            return False
        return "/actions/" in path

    def _ensure_can_read(self, method: str, path: str) -> None:
        if not self._blocks_backfill_reads(method, path):
            return
        if _backfill_budget_exhausted(self.backfill_deadline):
            self.backfill_halted = True
            raise RuntimeError(BACKFILL_WALL_CLOCK_ERROR)
        if self.backfill_halted:
            raise RuntimeError("GitHub API rate limit exhausted")

    def run_jobs(self, repo: str, run: dict) -> list[dict]:
        """Completed jobs are immutable for an exact run attempt/update revision."""
        if is_owner_excluded(repo):
            raise ValueError("Repository is excluded")
        identity = immutable_run_identity(repo, run)
        if identity is None:
            return _fetch_run_jobs(self, repo, run)
        cache = self.cache_dir / (run_summary_key(identity) + ".json")
        try:
            with cache.open() as stream:
                raw = stream.read(16 * 1024 * 1024 + 1)
            saved = json.loads(raw)
            jobs = saved["jobs"]
            checksum = hashlib.sha256(json.dumps(jobs, sort_keys=True).encode()).hexdigest()
            if (
                len(raw) <= 16 * 1024 * 1024
                and saved.get("schema") == JOB_CACHE_SCHEMA
                and saved.get("identity") == identity
                and saved.get("sha256") == checksum
                and isinstance(jobs, list)
                and jobs
                and all(
                    job.get("run_id") == run["id"] and job.get("status") == "completed"
                    for job in jobs
                )
            ):
                return jobs
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass  # a missing/partial cache is not a measurement
        jobs = _fetch_run_jobs(self, repo, run)
        if jobs and all(
            job.get("run_id") == run["id"] and job.get("status") == "completed" for job in jobs
        ):
            saved = {
                "schema": JOB_CACHE_SCHEMA,
                "identity": identity,
                "jobs": jobs,
                "sha256": hashlib.sha256(json.dumps(jobs, sort_keys=True).encode()).hexdigest(),
            }
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", dir=self.cache_dir, delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(saved, stream, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, cache)
        return jobs

    def _wait_for_throttle(self, headers: Any, *, backfill: bool, waits: int) -> bool:
        """Sleep as GitHub asks when the budget allows; otherwise stop backfill reads."""
        delay = _throttle_delay(headers)
        if not backfill and self._publishing_checkpoint:
            if waits < 2 and delay <= self.publish_throttle_retry_budget:
                self.publish_throttle_retry_budget -= delay
                time.sleep(delay)
                return True
            self.rate_limited = True
            return False
        reserved = CHECKPOINT_WAIT_SECONDS if backfill else 0.0
        within_wall_clock = (
            not backfill
            or self.backfill_deadline is None
            or delay <= self.backfill_deadline - time.monotonic()
        )
        with self._throttle_lock:  # concurrent readers share one retry budget
            may_wait = (
                waits < 2 and delay <= self.throttle_retry_budget - reserved and within_wall_clock
            )
            if may_wait:
                self.throttle_retry_budget -= delay
        if may_wait:
            time.sleep(delay)
            return True
        if backfill:
            self.backfill_halted = True
        self.rate_limited = True
        return False

    def _exchange(
        self,
        method: str,
        path: str,
        *,
        payload: dict | None = None,
        accept: str = "application/vnd.github+json",
        parse_json: bool = True,
    ) -> Any:
        self._ensure_can_read(method, path)
        max_attempts = 3 if method == "GET" else 1
        url = f"{api_client.GITHUB_API}{path}"
        backfill = self._blocks_backfill_reads(method, path)
        if self._session is None:
            try:
                response = api_client._request_response(
                    method,
                    url,
                    self.token,
                    payload,
                    accept=accept,
                    max_attempts=max_attempts,
                )
            except RuntimeError as exc:
                if self._is_rate_limit_error(exc):
                    self.rate_limited = True
                    if backfill:
                        self.backfill_halted = True
                raise
            if response.status_code >= 400:
                raise RuntimeError(f"GitHub API error {response.status_code}: {response.text}")
            remaining = _header_number(getattr(response, "headers", None), "X-RateLimit-Remaining")
            if remaining == 0:
                self.rate_limited = True
            elif remaining is not None:
                self.rate_limited = False
            if backfill and remaining is not None and remaining <= CHECKPOINT_QUOTA_RESERVE:
                self.backfill_halted = True
            if response.status_code == 204:
                return None
            return response.json() if parse_json else response.text
        attempts = max(1, max_attempts)
        headers = {
            "Accept": accept,
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if payload is not None:
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        transport = self._session
        request_error = api_client.requests.RequestException if api_client.requests else Exception
        attempt = 1
        throttle_waits = 0
        while True:
            try:
                kwargs: dict[str, Any] = {
                    "headers": headers,
                    "timeout": api_client.DEFAULT_TIMEOUT,
                }
                if payload is not None:
                    kwargs["json"] = payload
                response = transport.request(method, url, **kwargs)
            except request_error as exc:
                if attempt >= attempts:
                    raise RuntimeError("GitHub API request failed.") from exc
                api_client._sleep_with_backoff(api_client.DEFAULT_RETRY_BACKOFF, attempt)
                attempt += 1
                continue
            if response.status_code >= 400:
                try:
                    detail = response.json()
                except ValueError:
                    detail = response.text
                if _is_throttled(response.status_code, detail, response.headers):
                    # GitHub rejected the request unprocessed, so writes may repeat it too.
                    if self._wait_for_throttle(
                        response.headers, backfill=backfill, waits=throttle_waits
                    ):
                        throttle_waits += 1
                        continue
                    self.rate_limited = True
                elif api_client._should_retry(response.status_code, detail) and attempt < attempts:
                    api_client._sleep_with_backoff(api_client.DEFAULT_RETRY_BACKOFF, attempt)
                    attempt += 1
                    continue
                raise RuntimeError(f"GitHub API error {response.status_code}: {detail}")
            remaining = _header_number(response.headers, "X-RateLimit-Remaining")
            if remaining == 0:
                self.rate_limited = True
            elif remaining is not None:
                self.rate_limited = False
            if backfill and remaining is not None and remaining <= CHECKPOINT_QUOTA_RESERVE:
                self.backfill_halted = True
            if response.status_code == 204:
                return None
            return response.json() if parse_json else response.text

    def request(self, method: str, path: str, payload: dict | None = None) -> Any:
        return self._exchange(method, path, payload=payload)

    def request_contents_metadata(self, path: str) -> dict:
        data = self._exchange("GET", path, accept=CONTENTS_METADATA_ACCEPT)
        if not isinstance(data, dict):
            raise RuntimeError("GitHub contents metadata response must be an object")
        return data

    def request_text(
        self, method: str, path: str, *, accept: str = "application/vnd.github.raw"
    ) -> str:
        text = self._exchange(method, path, accept=accept, parse_json=False)
        if not isinstance(text, str):
            raise RuntimeError("GitHub API returned non-text body")
        return text

    @staticmethod
    def _is_rate_limit_error(exc: RuntimeError) -> bool:
        message = str(exc)
        return message.startswith("GitHub API error 429:") or (
            message.startswith("GitHub API error 403:") and "rate limit" in message.lower()
        )

    def optional(self, path: str) -> Any:
        try:
            return self.request("GET", path)
        except RuntimeError as exc:
            if str(exc).startswith("GitHub API error 404:"):
                return None
            raise

    def pages(self, path: str, key: str | None = None, **params: Any) -> list[dict]:
        rows: list[dict] = []
        for page in range(1, 10001):
            data = self.request(
                "GET", f"{path}?{urlencode({**params, 'per_page': 100, 'page': page})}"
            )
            batch = data[key] if key else data
            rows.extend(batch)
            if len(batch) < 100:
                if key and len(rows) != data["total_count"]:
                    raise RuntimeError(f"Incomplete or changing pagination for {path}")
                return rows
        raise RuntimeError(f"Pagination limit reached for {path}")


def share(distance: float) -> float:
    """Match the issue's listed curve: 5% at .25, 10% at .5, 40% at 1."""
    if not math.isfinite(distance):
        raise ValueError("distance must be finite")
    if distance <= 0:
        return 0.0
    exponent = distance / DOUBLING_DISTANCE - 1
    # Bound the exponent before evaluating it, including extreme input values.
    return min(MAX_SHARE, BASE_SHARE * 2 ** min(exponent, math.log2(MAX_SHARE / BASE_SHARE)))


def timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def _ensure_backfill_can_read(api: Any) -> None:
    if _backfill_budget_exhausted(getattr(api, "backfill_deadline", None)):
        if hasattr(api, "backfill_halted"):
            api.backfill_halted = True
        raise RuntimeError(BACKFILL_WALL_CLOCK_ERROR)
    if getattr(api, "backfill_halted", False):
        raise RuntimeError("GitHub API rate limit exhausted")


def gate_runs(api: GitHub, repo: str, start: datetime, end: datetime) -> list[dict]:
    """Every Gate run created in the window, finished or not; callers use ``conclusion``.

    Subdivide before Actions' 1,000-result filtered-query ceiling. Do not filter on
    completed status: in a busy repo a run finishing mid-listing changes that count
    and discards the whole window, while the count of created runs stays fixed.
    """
    path = f"/repos/{repo}/actions/workflows/pr-00-gate.yml/runs"
    params = {"created": f"{start.isoformat()}..{end.isoformat()}"}
    _ensure_backfill_can_read(api)
    first = api.request("GET", f"{path}?{urlencode({**params, 'per_page': 1})}")
    if first["total_count"] > 1000:
        if (end - start).total_seconds() <= 1:
            raise RuntimeError("Gate run window exceeds the API ceiling within one second")
        mid = start + timedelta(seconds=int((end - start).total_seconds() / 2))
        halves = gate_runs(api, repo, start, mid) + gate_runs(api, repo, mid, end)
        unique = {run["id"]: run for run in halves}
        if len(unique) != first["total_count"]:
            raise RuntimeError("Gate run window changed during subdivision")
        return list(unique.values())
    # Read the recorded number of pages (an exactly-full last page needs no
    # extra query beyond the filtered API ceiling).
    runs: list[dict] = []
    for page in range(1, math.ceil(first["total_count"] / 100) + 1):
        _ensure_backfill_can_read(api)
        data = api.request("GET", f"{path}?{urlencode({**params, 'per_page': 100, 'page': page})}")
        if data["total_count"] != first["total_count"]:
            raise RuntimeError("Gate run count changed while paging")
        runs.extend(data["workflow_runs"])
    if len({run["id"] for run in runs}) != first["total_count"]:
        raise RuntimeError("Incomplete Gate run window")
    return runs


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = fraction * (len(ordered) - 1)
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _valid_run_summary(summary: dict, identity: dict) -> bool:
    if not isinstance(summary, dict) or summary.get("identity") != identity:
        return False
    jobs = summary.get("jobs")
    return (
        summary.get("schema") == RUN_SUMMARY_SCHEMA
        and isinstance(jobs, list)
        and bool(jobs)
        and all(
            isinstance(item, dict)
            and isinstance(item.get("name"), str)
            and item.get("conclusion") in {"success", "failure", "timed_out"}
            and isinstance(item.get("started_at"), str)
            and bool(item.get("started_at"))
            and isinstance(item.get("completed_at"), str)
            and bool(item.get("completed_at"))
            for item in jobs
        )
    )


def _metrics_from_executed_jobs(
    repo: str,
    run: dict,
    jobs: list[dict],
    *,
    start: datetime,
    now: datetime,
) -> dict | None:
    durations: list[float] = []
    run_longest: dict = {}
    summary_windows: list[tuple[datetime, datetime]] = []
    for job in jobs:
        if job["conclusion"] not in {"success", "failure", "timed_out"}:
            continue
        if not job.get("started_at") or not job.get("completed_at"):
            raise RuntimeError("Executed Gate job has no duration")
        started, completed = timestamp(job["started_at"]), timestamp(job["completed_at"])
        if not start <= started <= completed <= now:
            continue
        duration = (completed - started).total_seconds() / 60
        durations.append(duration)
        if repo == SOURCE_REPO and job["name"] == "summary":
            summary_windows.append((started, completed))
        if duration > run_longest.get("minutes", -1):
            run_longest = {
                "name": job["name"],
                "minutes": duration,
                "url": job.get("html_url", ""),
            }
    if not durations:
        return None
    wall_clock_minutes = None
    matched_rerun = False
    if repo == SOURCE_REPO and len(summary_windows) == 1:
        created_raw = run.get("created_at")
        try:
            created = timestamp(created_raw) if created_raw else None
        except (KeyError, ValueError, AttributeError):
            created = None
        if created is not None:
            summary_started, summary_completed = summary_windows[0]
            if start <= created <= summary_started:
                wall_clock_minutes = (summary_completed - created).total_seconds() / 60
                attempt = run.get("run_attempt")
                matched_rerun = type(attempt) is int and attempt > 1
    return {
        "max_minutes": max(durations),
        "longest_job": run_longest,
        "wall_clock_minutes": wall_clock_minutes,
        "matched_rerun": matched_rerun,
    }


def _materialize_run_summary(
    summary: dict, run: dict, repo: str, start: datetime, now: datetime
) -> dict | None:
    created_at = summary.get("created_at")
    if created_at and not run.get("created_at"):
        run = {**run, "created_at": created_at}
    return _metrics_from_executed_jobs(repo, run, summary.get("jobs") or [], start=start, now=now)


def _compact_run_summary(
    repo: str, run: dict, identity: dict, jobs: list[dict], start: datetime, now: datetime
) -> dict | None:
    executed: list[dict] = []
    for job in jobs:
        if job["conclusion"] not in {"success", "failure", "timed_out"}:
            continue
        if not job.get("started_at") or not job.get("completed_at"):
            raise RuntimeError("Executed Gate job has no duration")
        executed.append(
            {
                "name": job["name"],
                "conclusion": job["conclusion"],
                "started_at": job["started_at"],
                "completed_at": job["completed_at"],
                "html_url": job.get("html_url"),
            }
        )
    if not executed:
        return None
    if _metrics_from_executed_jobs(repo, run, jobs, start=start, now=now) is None:
        return None
    return {
        "schema": RUN_SUMMARY_SCHEMA,
        "identity": identity,
        "created_at": run.get("created_at"),
        "jobs": executed,
    }


def _apply_run_summary(
    repo: str,
    summary: dict,
    run: dict,
    *,
    start: datetime,
    now: datetime,
    samples: list[float],
    longest: dict,
    wall_clock: list[float],
    matched_reruns: int,
) -> tuple[dict, int]:
    materialized = _materialize_run_summary(summary, run, repo, start, now)
    if materialized is None:
        return longest, matched_reruns
    samples.append(materialized["max_minutes"])
    run_longest = materialized.get("longest_job") or {}
    if run_longest.get("minutes", -1) > longest.get("minutes", -1):
        longest = run_longest
    if repo == SOURCE_REPO and materialized.get("wall_clock_minutes") is not None:
        wall_clock.append(materialized["wall_clock_minutes"])
        if materialized.get("matched_rerun"):
            matched_reruns += 1
    return longest, matched_reruns


def pending_runs(repo: str, runs: list[dict], summaries: dict) -> list[dict]:
    """Listed runs that still need a job-list read, in listing order."""
    pending = []
    for run in runs:
        if run["conclusion"] not in MEASURED_CONCLUSIONS:
            continue
        identity = immutable_run_identity(repo, run)
        if identity is None or not _valid_run_summary(
            summaries.get(run_summary_key(identity)), identity
        ):
            pending.append(run)
    return pending


def _read_jobs_batch(api: GitHub, repo: str, batch: list[dict]) -> list[Future]:
    """Read one batch of job lists concurrently; each future holds jobs or its error."""
    read_jobs = getattr(api, "run_jobs", None)

    def read(run: dict) -> list[dict]:
        if callable(read_jobs):
            return read_jobs(repo, run)
        return _fetch_run_jobs(api, repo, run)

    with ThreadPoolExecutor(max_workers=max(1, len(batch))) as pool:
        return [pool.submit(read, run) for run in batch]


def measure(
    repo: str,
    *,
    api: GitHub,
    now: datetime,
    prior_run_summaries: dict | None = None,
    deadline: float | None = None,
    runs: list[dict] | None = None,
) -> dict:
    """Measure one repo; ``runs`` is its Gate window when the caller already listed it."""
    if is_owner_excluded(repo):
        raise ValueError("Repository is excluded")
    start = now - timedelta(days=SERIES_WINDOW_DAYS)
    durable_summaries = prune_run_summaries(prior_run_summaries or {}, start)
    updated_summaries = dict(durable_summaries)
    effective_deadline = (
        deadline if deadline is not None else getattr(api, "backfill_deadline", None)
    )
    samples: list[float] = []
    longest: dict = {}
    wall_clock: list[float] = []
    matched_reruns = 0
    if runs is None:
        if _backfill_budget_exhausted(effective_deadline):
            if hasattr(api, "backfill_halted"):
                api.backfill_halted = True
            raise MeasurementStopped(BACKFILL_WALL_CLOCK_ERROR, run_summaries=updated_summaries)
        try:
            runs = gate_runs(api, repo, start, now)
        except RuntimeError as exc:
            if updated_summaries:
                raise MeasurementStopped(str(exc), run_summaries=updated_summaries) from exc
            raise
    unstored: dict[int, dict] = {}  # summaries of runs without an immutable identity
    pending = pending_runs(repo, runs, updated_summaries)
    while pending:
        if _backfill_budget_exhausted(effective_deadline):
            if hasattr(api, "backfill_halted"):
                api.backfill_halted = True
            raise MeasurementStopped(BACKFILL_WALL_CLOCK_ERROR, run_summaries=updated_summaries)
        reads_left = getattr(api, "backfill_reads_left", len(pending))
        if reads_left <= 0:
            raise MeasurementStopped(BACKFILL_READ_LIMIT_ERROR, run_summaries=updated_summaries)
        size = min(BACKFILL_READ_WORKERS, reads_left)
        batch, pending = pending[:size], pending[size:]
        if hasattr(api, "backfill_reads_left"):
            api.backfill_reads_left = reads_left - len(batch)
        failure: RuntimeError | None = None
        for run, future in zip(batch, _read_jobs_batch(api, repo, batch), strict=True):
            try:
                jobs = future.result()
            except RuntimeError as exc:
                failure = failure or exc
                continue  # keep the reads in this batch that did succeed
            identity = immutable_run_identity(repo, run)
            built = _compact_run_summary(
                repo, run, identity or {"repo": repo, "id": run.get("id")}, jobs, start, now
            )
            if built is None:
                continue
            if identity is not None:
                updated_summaries[run_summary_key(identity)] = built
            else:
                unstored[run["id"]] = built
        if failure is not None:
            raise MeasurementStopped(str(failure), run_summaries=updated_summaries) from failure
    for run in runs:
        if run["conclusion"] not in MEASURED_CONCLUSIONS:
            continue
        identity = immutable_run_identity(repo, run)
        if identity is None:
            summary = unstored.get(run["id"])
        else:
            summary = updated_summaries.get(run_summary_key(identity))
            if not _valid_run_summary(summary, identity):
                summary = None
        if summary is None:
            continue
        longest, matched_reruns = _apply_run_summary(
            repo,
            summary,
            run,
            start=start,
            now=now,
            samples=samples,
            longest=longest,
            wall_clock=wall_clock,
            matched_reruns=matched_reruns,
        )
    if not samples:
        raise RuntimeError(
            f"No completed executed Gate jobs in the trailing {SERIES_WINDOW_DAYS} days"
        )
    result: dict = {
        "p50": percentile(samples, 0.5),
        "p90": percentile(samples, 0.9),
        "longest_job": longest,
        "sample_count": len(samples),
    }
    if repo == SOURCE_REPO:
        count = len(wall_clock)
        over = sum(value > WALL_CLOCK_THRESHOLD_MINUTES for value in wall_clock)
        result["gate_wall_clock"] = {
            "p50": percentile(wall_clock, 0.5) if count else None,
            "p90": percentile(wall_clock, 0.9) if count else None,
            "sample_count": count,
            "eligible_count": len(samples),
            "matched_rerun_count": matched_reruns,
            "over_10_minutes_count": over,
            "over_10_minutes_share": over / count if count else None,
        }
    result["_run_summaries"] = updated_summaries
    return result


def observation(
    previous: dict, measured: dict | None, now: datetime, *, repo: str = SOURCE_REPO
) -> dict:
    today = now.date()
    history = dict(previous.get("p50_series", {}))
    history[today.isoformat()] = measured["p50"] if measured else None
    history = {
        day: value
        for day, value in sorted(history.items())
        if today - timedelta(days=SERIES_WINDOW_DAYS - 1) <= date.fromisoformat(day) <= today
    }
    healthy = 0
    for offset in range(SERIES_WINDOW_DAYS):
        p50 = history.get((today - timedelta(days=offset)).isoformat())
        if p50 is None or p50 > TARGET_MINUTES:
            break
        healthy += 1
    # Numeric history alone cannot identify the native observation that produced it.
    # Preserve actual dates only; a canceled/missed daily run contributes no date.
    observations = dict(previous.get("daily_observations", {}))
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if run_id.isdigit() and repo == os.environ.get("GITHUB_REPOSITORY") == SOURCE_REPO:
        observations[today.isoformat()] = {
            "date": today.isoformat(),
            "p50_minutes": measured["p50"] if measured else None,
            "run_id": int(run_id),
            "run_attempt": int(os.environ.get("GITHUB_RUN_ATTEMPT", "1")),
            "measured_at": now.isoformat(),
            "window_start": (now - timedelta(days=SERIES_WINDOW_DAYS)).isoformat(),
            "source_run_url": f"https://github.com/{SOURCE_REPO}/actions/runs/{run_id}",
        }
    observations = {
        day: value
        for day, value in sorted(observations.items())
        if today - timedelta(days=29) <= date.fromisoformat(day) <= today
    }
    distance = max(0, measured["p50"] / TARGET_MINUTES - 1) if measured else None
    row = {
        **previous,
        "p50": None,
        "p90": None,
        "longest_job": None,
        "sample_count": 0,
        **(measured or {}),
        "target": TARGET_MINUTES,
        "distance": distance,
        "share": share(distance) if distance is not None else None,
        "drainable_in": SERIES_WINDOW_DAYS - healthy,
        "p50_series": history,
        "daily_observations": observations,
        "measured_at": now.isoformat(),
        "status": "measured" if measured else "unknown",
    }
    row.pop("error", None)
    if measured and measured.get("_run_summaries") is not None:
        row["run_summaries"] = measured["_run_summaries"]
    elif "run_summaries" in previous:
        row["run_summaries"] = prune_run_summaries(
            previous["run_summaries"],
            now - timedelta(days=SERIES_WINDOW_DAYS),
        )
    if not measured or "gate_wall_clock" not in measured:
        row.pop("gate_wall_clock", None)  # Do not present an earlier window as current.
    if (
        distance is not None
        and distance > 0
        and (not previous.get("first_over_target_at") or previous.get("drained_at"))
    ):
        row["first_over_target_at"] = now.isoformat()
        for field in ("drained_at", "issue_filed_at", "filing_latency_hours", "filed_under_24h"):
            row.pop(field, None)
    return row


def issue_body(repo: str, row: dict, previous: dict | None = None) -> str:
    """Acceptance criteria are the code slice only: checkable on the fix PR itself.

    The multi-day series is Health 85's observation. It sits in its own section,
    stated as context, because an agent PR can never produce it and the closer
    judges every acceptance criterion at merge.
    """
    job = row["longest_job"]
    window = SERIES_WINDOW_DAYS
    earlier = ""
    if previous:
        earlier = (
            f"\nPrevious `ci-budget` issue: #{previous['number']}, closed "
            f"{previous['closed_at']}. One {window}-day series window has passed since "
            "then and the p50 is still over target.\n"
        )
    return f"""## Why

The trailing-{window}-day Gate p50 is {row["p50"]:.2f} min against a
{row["target"]:g} min target. Longest observed job: [{job["name"]}]({job["url"]})
({job["minutes"]:.2f} min), in `.github/workflows/pr-00-gate.yml`.
Current share: {row["share"]:.2%}; distance: {row["distance"]:.3f};
drainable_in: {row["drainable_in"]} days.
{earlier}
## Scope

Reduce the measured `{job["name"]}` bottleneck in {repo}'s Gate without weakening checks.
The deliverable is the code change and its measured effect on this PR's own Gate run.

## Non-Goals

Do not waive required checks or block merges on duration. Do not wait for, or
report on, the multi-day Health 85 series: it is not part of this issue's
acceptance. Scaffold-only or partial completion does not count: a plan without a
code change to the named job is unfinished.

## Tasks

- [ ] Inspect the `{job["name"]}` job in `.github/workflows/pr-00-gate.yml` and the workflow it calls, using the linked run; identify the duration bottleneck.
- [ ] Change the `{job["name"]}` job, its called workflow, or the tests it runs to remove that bottleneck, keeping every required check.
- [ ] Record in the PR body the `{job["name"]}` job duration from the PR head's Gate run (`gh run view <run-id> --json jobs`) next to the linked run's {job["minutes"]:.2f} min, with both run URLs.

## Acceptance Criteria

- [ ] The PR diff changes the `{job["name"]}` job, its called workflow, or the tests it runs, and the PR body names the bottleneck the change removes.
- [ ] `pr-00-gate.yml` passes on the PR head with the same required check names as the base branch, verified with `gh pr checks <pr-number>`.
- [ ] The PR body lists the `{job["name"]}` duration from the PR head's own Gate run, read with `gh run view <run-id> --json jobs`, next to the linked over-target run's {job["minutes"]:.2f} min, with both run URLs.

## Observation (Health 85 owns it; not an acceptance criterion)

Whether the change holds is measured by Health 85 over a {window}-day series, not by
this issue or its PR. Health 85 closes this issue itself after {window} consecutive
daily p50s at or below {row["target"]:g} min. If this issue is closed when the fix
merges, Health 85 does not refile for one {window}-day series window after that
close, so its trailing window holds only post-fix runs; after that it refiles only
if the p50 is still over target, citing this issue.

## Implementation Notes

Health 85 updates measurements daily. The opener reserves `ceil(share * cap)`
slots for this repo before other materializations; the coordinator applies that
rule. Source report: `{SOURCE_REPO}@{REPORT_BRANCH}:{REPORT_PATH}`.
First over-target measurement: {row.get("first_over_target_at", "unknown")}.
<!-- ci-time-budget:v1 -->
"""


def is_recovery_close(api: GitHub, root: str, issue: dict, persisted: dict) -> bool:
    """Was the issue's current close this job's recovery close?

    After its recovery PATCH succeeds, the job records the exact `closed_at` that
    PATCH produced twice: in the report row (`recovery_closes`, set before any
    further write) and in a marked comment on the issue. Either record proves the
    close; each covers the other's failure (a failed final publish, a failed
    marker POST). Only a close with that `closed_at` matches: a fix close after a
    reopen has a different `closed_at`, and a recovery comment whose PATCH failed
    has no record at all.
    """
    closed = timestamp(issue["closed_at"])
    recorded_at = persisted.get(str(issue["number"]))
    try:
        if recorded_at and timestamp(recorded_at) == closed:
            return True
    except ValueError:
        pass
    for comment in api.pages(f"{root}/issues/{issue['number']}/comments", since=issue["closed_at"]):
        for recorded in RECOVERY_CLOSE_MARK.findall(comment.get("body") or ""):
            try:
                if timestamp(recorded) == closed:
                    return True
            except ValueError:
                continue
    return False


def last_fixed_issue(api: GitHub, root: str, row: dict) -> dict | None:
    """Newest `ci-budget` issue closed as completed, unless that close was this job's recovery.

    The closer closes an issue when its fix PR merges, so `closed_at` is at or
    after the merge: a hold anchored on it ends at or after merge + one window.
    When the newest close is this job's recovery close, a full healthy window has
    already been observed since any earlier fix, so nothing holds.
    `not_planned`/`duplicate` closes had no fix.
    """
    closed = [
        issue
        for issue in api.pages(f"{root}/issues", state="closed", labels="ci-budget")
        if "pull_request" not in issue
        and issue.get("closed_at")
        and issue.get("state_reason") not in {"not_planned", "duplicate"}
    ]
    newest = max(closed, key=lambda issue: timestamp(issue["closed_at"]), default=None)
    if newest is None or is_recovery_close(api, root, newest, row.get("recovery_closes", {})):
        return None
    return newest


def refile_hold(previous: dict | None, now: datetime) -> dict | None:
    """Blocking quantity and clear time together; None when nothing holds."""
    if previous is None:
        return None
    clears = timestamp(previous["closed_at"]) + timedelta(days=SERIES_WINDOW_DAYS)
    remaining = (clears - now).total_seconds() / 86400
    if remaining <= 0:
        return None
    return {
        "previous_issue": previous["number"],
        "fix_closed_at": previous["closed_at"],
        "window_days": SERIES_WINDOW_DAYS,
        "remaining_days": round(remaining, 2),
        "clears_at": clears.isoformat(),
    }


def reconcile(api: GitHub, repo: str, row: dict) -> None:
    """Idempotent filing and recovery; an unknown measurement authorizes no mutation."""
    row.pop("refile_hold", None)  # recomputed below; never shown from an earlier day
    if row["share"] is None:
        return
    root = f"/repos/{repo}"
    issues = [
        issue
        for issue in api.pages(f"{root}/issues", state="open", labels="ci-budget")
        if "pull_request" not in issue
    ]
    if row["share"] > 0:
        previous = None
        if not issues:
            previous = last_fixed_issue(api, root, row)
            hold = refile_hold(previous, timestamp(row["measured_at"]))
            if hold:
                # The fix's series window has not elapsed: the trailing p50 still
                # contains pre-fix runs. The same daily run that measures clears it.
                row["refile_hold"] = hold
                row["issue_numbers"] = []
                print(
                    f"{repo}: refile held: ci-budget #{hold['previous_issue']} closed "
                    f"{hold['fix_closed_at']} (fix merged); series window "
                    f"{hold['window_days']} d; hold {hold['remaining_days']:.2f} d; "
                    f"clears_at={hold['clears_at']}; share={row['share']:.2%}"
                )
                return
        if not issues:
            for label, color in (("ci-budget", "1d76db"), ("priority:high", "b60205")):
                if api.optional(f"{root}/labels/{quote(label, safe='')}") is None:
                    api.request("POST", f"{root}/labels", {"name": label, "color": color})
            issues = [
                api.request(
                    "POST",
                    f"{root}/issues",
                    {
                        "title": f"perf(ci): reduce Gate p50 toward {row['target']:g} min",
                        "body": issue_body(repo, row, previous),
                        "labels": ["ci-budget", "priority:high"],
                    },
                )
            ]
            if previous:
                print(
                    f"{repo}: hold 0 d (series window after #{previous['number']} ended); "
                    f"refiled #{issues[0]['number']}"
                )
        filed = min(issue["created_at"] for issue in issues)
        row["issue_filed_at"] = filed
        first = row.get("first_over_target_at")
        row["filing_latency_hours"] = (
            max(0, (timestamp(filed) - timestamp(first)).total_seconds() / 3600) if first else None
        )
        latency = row["filing_latency_hours"]
        row["filed_under_24h"] = latency < 24 if latency is not None else None
    row["issue_numbers"] = [issue["number"] for issue in issues]
    day = row["measured_at"][:10]
    if issues and row["drainable_in"] == 0:
        series = ", ".join(f"{day}: {p50:.2f} min" for day, p50 in row["p50_series"].items())
        for issue in issues:
            api.request(
                "POST",
                f"{root}/issues/{issue['number']}/comments",
                {
                    "body": f"{SERIES_WINDOW_DAYS} consecutive under-target daily p50s: "
                    f"{series}.\n"
                    f"share=0, drainable_in=0. {RECOVERY_CLOSE_TEXT}"
                },
            )
            closure = api.request("PATCH", f"{root}/issues/{issue['number']}", {"state": "closed"})
            # Record the exact close this PATCH produced; only that close is ours.
            closed_at = (closure or {}).get("closed_at")
            if closed_at:
                closes = {**row.get("recovery_closes", {}), str(issue["number"]): closed_at}
                row["recovery_closes"] = dict(list(closes.items())[-RECOVERY_CLOSES_KEEP:])
                api.request(
                    "POST",
                    f"{root}/issues/{issue['number']}/comments",
                    {
                        "body": f"Recovery close recorded: closed_at={closed_at}.\n"
                        f"<!-- ci-time-budget:recovery-close closed_at={closed_at} -->"
                    },
                )
        row["issue_numbers"] = []
        row["drained_at"] = row["measured_at"]
        print(f"{repo}: share=0, issue closed; p50_series={series}")
    elif issues and row.get("issue_updated_on") != day:
        for issue in issues:
            api.request(
                "POST",
                f"{root}/issues/{issue['number']}/comments",
                {
                    "body": f"CI budget {day}: p50={row['p50']:.2f} min; "
                    f"target={row['target']:g} min; distance={row['distance']:.3f}; "
                    f"share={row['share']:.2%}; drainable_in={row['drainable_in']}; "
                    f"longest_job={row['longest_job']['name']}."
                },
            )
        row["issue_updated_on"] = day


def load_report(api: GitHub) -> tuple[dict, str | None]:
    ref = api.optional(f"/repos/{SOURCE_REPO}/git/ref/heads/{REPORT_BRANCH}")
    if ref is None:
        return {}, None
    meta_path = f"/repos/{SOURCE_REPO}/contents/{REPORT_PATH.as_posix()}?ref={REPORT_BRANCH}"
    data = api.request_contents_metadata(meta_path)
    sha = data["sha"]
    encoded = data.get("content")
    if isinstance(encoded, str) and encoded.strip() and data.get("encoding", "base64") == "base64":
        text = base64.b64decode(encoded).decode()
    else:
        text = api.request_text("GET", meta_path)
    return json.loads(text), sha


def _write_report_to_github(
    content: str, *, api: GitHub, sha: str | None, allow_long_wait: bool = True
) -> str:
    with _checkpoint_publish_scope(api, allow_long_wait=allow_long_wait):
        if sha is None:
            # Build the initial report commit before creating the ref. A lost file
            # write must not leave an empty state branch that cannot be resumed.
            repo = api.request("GET", f"/repos/{SOURCE_REPO}")
            ref = api.request("GET", f"/repos/{SOURCE_REPO}/git/ref/heads/{repo['default_branch']}")
            parent = ref["object"]["sha"]
            commit = api.request("GET", f"/repos/{SOURCE_REPO}/git/commits/{parent}")
            blob = api.request(
                "POST", f"/repos/{SOURCE_REPO}/git/blobs", {"content": content, "encoding": "utf-8"}
            )
            tree = api.request(
                "POST",
                f"/repos/{SOURCE_REPO}/git/trees",
                {
                    "base_tree": commit["tree"]["sha"],
                    "tree": [
                        {
                            "path": str(REPORT_PATH),
                            "mode": "100644",
                            "type": "blob",
                            "sha": blob["sha"],
                        }
                    ],
                },
            )
            report_commit = api.request(
                "POST",
                f"/repos/{SOURCE_REPO}/git/commits",
                {
                    "message": "chore(ci): initialize CI time budget [skip ci]",
                    "tree": tree["sha"],
                    "parents": [parent],
                },
            )
            api.request(
                "POST",
                f"/repos/{SOURCE_REPO}/git/refs",
                {"ref": f"refs/heads/{REPORT_BRANCH}", "sha": report_commit["sha"]},
            )
            return blob["sha"]
        payload = {
            "message": "chore(ci): publish daily CI time budget [skip ci]",
            "content": base64.b64encode(content.encode()).decode(),
            "branch": REPORT_BRANCH,
        }
        if sha:
            payload["sha"] = sha
        result = api.request("PUT", f"/repos/{SOURCE_REPO}/contents/{REPORT_PATH}", payload)
        return result["content"]["sha"]


def publish(
    report: dict,
    *,
    api: GitHub,
    sha: str | None,
    publish_api: GitHub | None = None,
) -> str:
    """Persist both the published report and recovery state via contents CAS."""
    # Compact: with every window run stored, indentation alone is over a quarter of a
    # report of tens of MB, and a rejected upload would lose the whole day's progress.
    content = json.dumps(report, separators=(",", ":"), sort_keys=True, allow_nan=False) + "\n"
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(content, encoding="utf-8")
    fallback = publish_api if publish_api is not None and publish_api is not api else None
    if fallback is not None:
        if getattr(api, "rate_limited", False):
            try:
                return _write_report_to_github(content, api=fallback, sha=sha)
            except RuntimeError:
                pass
            return _write_report_to_github(content, api=api, sha=sha)
        try:
            return _write_report_to_github(content, api=api, sha=sha, allow_long_wait=False)
        except RuntimeError as exc:
            if not GitHub._is_rate_limit_error(exc):
                raise
            try:
                return _write_report_to_github(content, api=fallback, sha=sha)
            except RuntimeError:
                pass
            return _write_report_to_github(content, api=api, sha=sha)
    return _write_report_to_github(content, api=api, sha=sha)


def _publish_report(
    report: dict, *, api: GitHub, sha: str | None, publish_api: GitHub | None
) -> str:
    if publish_api is not None:
        return publish(report, api=api, sha=sha, publish_api=publish_api)
    return publish(report, api=api, sha=sha)


def _is_backfill_halt_error(message: str) -> bool:
    return message in {
        BACKFILL_WALL_CLOCK_ERROR,
        "GitHub API rate limit exhausted",
    } or GitHub._is_rate_limit_error(RuntimeError(message))


def list_backfill(
    api: GitHub,
    repos: list[str],
    previous: dict,
    now: datetime,
    *,
    deadline: float | None = None,
) -> tuple[dict[str, list[dict] | Exception], dict[str, int], set[str], set[str]]:
    """List every repo's Gate window once and count the runs each still has to read.

    A listing error is kept for that repo's own row, so other repos still proceed.
    Returns ``(listings, pending, attempted, exhausted)`` where ``attempted`` names
    repos that began listing while budget remained and ``exhausted`` names repos whose
    listing hit the wall-clock deadline or rate-limit halt.
    """
    start = now - timedelta(days=SERIES_WINDOW_DAYS)
    listings: dict[str, list[dict] | Exception] = {}
    pending: dict[str, int] = {}
    attempted: set[str] = set()
    exhausted: set[str] = set()
    for repo in repos:
        stopped_before = _backfill_budget_exhausted(deadline) or bool(
            getattr(api, "backfill_halted", False)
        )
        if not stopped_before:
            attempted.add(repo)
        try:
            listings[repo] = runs = gate_runs(api, repo, start, now)
            summaries = prune_run_summaries(
                (previous.get(repo) or {}).get("run_summaries") or {}, start
            )
            pending[repo] = len(pending_runs(repo, runs, summaries))
        except (RuntimeError, ValueError, KeyError) as exc:
            listings[repo] = exc
        stopped_after = _backfill_budget_exhausted(deadline) or bool(
            getattr(api, "backfill_halted", False)
        )
        listing_error = listings[repo]
        if not stopped_before and (
            stopped_after
            or (
                isinstance(listing_error, Exception) and _is_backfill_halt_error(str(listing_error))
            )
        ):
            exhausted.add(repo)
    return listings, pending, attempted, exhausted


def backfill_coverage(repo: str, row: dict, runs: list[dict] | Exception) -> dict | None:
    """Window size and runs still to read, together; None when the window was not listed."""
    if isinstance(runs, Exception):
        return None
    unread = pending_runs(repo, runs, row.get("run_summaries") or {})
    return {
        "eligible_runs": sum(run["conclusion"] in MEASURED_CONCLUSIONS for run in runs),
        # A measured row read everything; a run with no executed job has no summary.
        "pending_runs": 0 if row["status"] == "measured" else len(unread),
    }


def run(
    api: GitHub,
    repos: list[str],
    now: datetime,
    *,
    publish_api: GitHub | None = None,
) -> int:
    previous, sha = load_report(api)
    report: dict = {}
    errors: list[str] = []
    target_repos = [
        repo for repo in sorted(set(repos) | {SOURCE_REPO}) if not is_owner_excluded(repo)
    ]
    started_at = time.monotonic()
    deadline = started_at + BACKFILL_WALL_CLOCK_BUDGET_SECONDS
    last_checkpoint_at = started_at
    pending_checkpoint_summaries = False
    had_deadline_attr = hasattr(api, "backfill_deadline")
    prior_deadline = getattr(api, "backfill_deadline", None)
    effective_deadline = min(prior_deadline, deadline) if prior_deadline is not None else deadline
    try:
        api.backfill_deadline = effective_deadline
    except AttributeError:
        had_deadline_attr = False
    try:
        # Discover least-recently-attempted repos first so an early repo exhausting the
        # deadline or quota while paging cannot starve the same repos on every run.
        discovery_order = sorted(
            target_repos,
            key=lambda name: (
                _last_attempted_at(previous.get(name, {})),
                previous.get(name, {}).get("list_attempted_at", ""),
                name,
            ),
        )
        # Repos that halted during listing on their last attempt wait behind non-halting
        # repos with an equal or older backfill_attempted_at so a slow-paging repo cannot
        # consume the read budget before other repos get to measure.
        stalled_listings = {
            name for name in discovery_order if previous.get(name, {}).get("list_stalled")
        }
        oldest_peer_attempt = min(
            (
                _last_attempted_at(previous.get(name, {}))
                for name in target_repos
                if name not in stalled_listings
            ),
            default=None,
        )
        deferred = {
            name
            for name in stalled_listings
            if oldest_peer_attempt is not None
            and oldest_peer_attempt <= _last_attempted_at(previous.get(name, {}))
        }
        primary = [name for name in discovery_order if name not in deferred]
        deferred_repos = [name for name in discovery_order if name in deferred]
        processed = 0
        for batch in (b for b in (primary, deferred_repos) if b):
            listings, pending, list_attempted, list_exhausted = list_backfill(
                api, batch, previous, now, deadline=effective_deadline
            )
            backfill_order = _order_repos(batch, previous, pending)
            for repo in backfill_order:
                processed += 1
                previous_row = previous.get(repo, {})
                previous_summaries = (previous_row or {}).get("run_summaries") or {}
                listed = listings[repo]
                listing_state = {}
                if repo in list_attempted:
                    # A skipped repo shares the current error but keeps its last listing outcome.
                    listing_state = {
                        "list_attempted_at": now.isoformat(),
                        "list_stalled": repo in list_exhausted,
                    }
                can_measure_from_cache = (
                    not isinstance(listed, Exception)
                    and any(run["conclusion"] in MEASURED_CONCLUSIONS for run in listed)
                    and pending.get(repo, 0) == 0
                )
                wall_clock_hit = _backfill_budget_exhausted(effective_deadline)
                if (wall_clock_hit or getattr(api, "backfill_halted", False)) and not (
                    can_measure_from_cache
                ):
                    if wall_clock_hit and hasattr(api, "backfill_halted"):
                        api.backfill_halted = True
                    skip_error = (
                        BACKFILL_WALL_CLOCK_ERROR
                        if wall_clock_hit
                        else "GitHub API rate limit exhausted"
                    )
                    report[repo] = observation(previous_row, None, now, repo=repo)
                    report[repo]["error"] = skip_error
                    report[repo]["backfill"] = backfill_coverage(repo, report[repo], listed)
                    report[repo].update(listing_state)
                    if repo in list_exhausted:
                        report[repo]["backfill_attempted_at"] = now.isoformat()
                        report[repo]["backfill_stalled"] = True
                    errors.append(f"{repo}: measurement unavailable")
                    print(
                        f"{repo}: backfill skipped ({skip_error}; "
                        f"preserved {len(report[repo].get('run_summaries') or {})} run_summaries; "
                        f"coverage={report[repo]['backfill']})"
                    )
                    continue
                # A repo that could not read anything keeps its place at the front next time.
                attempted = (
                    can_measure_from_cache
                    or repo in list_exhausted
                    or (
                        not getattr(api, "backfill_halted", False)
                        and (not pending.get(repo) or getattr(api, "backfill_reads_left", 1) > 0)
                    )
                )
                try:
                    if isinstance(listed, Exception):
                        raise listed
                    measured = measure(
                        repo,
                        api=api,
                        now=now,
                        prior_run_summaries=previous_summaries or None,
                        runs=listed,
                    )
                    run_summaries = measured.pop("_run_summaries", None)
                    report[repo] = observation(previous_row, measured, now, repo=repo)
                    report[repo].pop("backfill_stalled", None)
                    if run_summaries is not None:
                        report[repo]["run_summaries"] = run_summaries
                except MeasurementStopped as exc:
                    report[repo] = observation(previous_row, None, now, repo=repo)
                    report[repo]["error"] = str(exc)
                    if attempted:
                        report[repo]["backfill_stalled"] = True
                    if exc.run_summaries:
                        report[repo]["run_summaries"] = exc.run_summaries
                    errors.append(f"{repo}: measurement unavailable")
                    print(
                        f"{repo}: measurement stopped ({exc}; "
                        f"retained {len(report[repo].get('run_summaries') or {})} run_summaries)"
                    )
                except (RuntimeError, ValueError, KeyError) as exc:
                    report[repo] = observation(previous_row, None, now, repo=repo)
                    report[repo]["error"] = str(exc)
                    if _is_backfill_halt_error(str(exc)) or getattr(api, "backfill_halted", False):
                        report[repo]["backfill_stalled"] = True
                    else:
                        report[repo].pop("backfill_stalled", None)
                    errors.append(f"{repo}: measurement unavailable")
                report[repo]["backfill"] = backfill_coverage(repo, report[repo], listed)
                report[repo].update(listing_state)
                if attempted:
                    report[repo]["backfill_attempted_at"] = now.isoformat()
                print(
                    f"{repo}: pass status={report[repo]['status']} "
                    f"summaries={len(report[repo].get('run_summaries') or {})} "
                    f"coverage={report[repo]['backfill']}"
                )
                if any(
                    previous_summaries.get(key) != summary
                    for key, summary in (report[repo].get("run_summaries") or {}).items()
                ):
                    pending_checkpoint_summaries = True
                has_more_repos = processed < len(target_repos)
                backfill_stopped = _backfill_budget_exhausted(effective_deadline) or bool(
                    getattr(api, "backfill_halted", False)
                )
                if (
                    pending_checkpoint_summaries
                    and has_more_repos
                    and not backfill_stopped
                    and time.monotonic() - last_checkpoint_at >= CHECKPOINT_INTERVAL_SECONDS
                ):
                    checkpoint = {
                        name: report[name] if name in report else previous[name]
                        for name in target_repos
                        if name in report or name in previous
                    }
                    sha = _publish_report(checkpoint, api=api, sha=sha, publish_api=publish_api)
                    last_checkpoint_at = time.monotonic()
                    pending_checkpoint_summaries = False
                    print(
                        f"{repo}: checkpointed run_summaries "
                        f"({len(report[repo].get('run_summaries') or {})} retained)"
                    )
    finally:
        if had_deadline_attr:
            api.backfill_deadline = prior_deadline
        elif hasattr(api, "backfill_deadline"):
            with contextlib.suppress(AttributeError):
                delattr(api, "backfill_deadline")
    # Persist first detection before filing. A crash or denied issue write cannot
    # erase the start of the <24h filing-latency clock on the next daily run.
    sha = _publish_report(report, api=api, sha=sha, publish_api=publish_api)
    for repo in sorted(report):
        row = report[repo]
        try:
            reconcile(api, repo, row)
        except (RuntimeError, ValueError, KeyError) as exc:
            row["error"] = str(exc)
            errors.append(f"{repo}: issue reconciliation failed")
        print(
            f"{repo}: p50={row['p50']} p90={row['p90']} target={row['target']} "
            f"distance={row['distance']} share={row['share']} drainable_in={row['drainable_in']} "
            f"filing_latency_hours={row.get('filing_latency_hours')} "
            f"filed_under_24h={row.get('filed_under_24h')} issues={row.get('issue_numbers', [])} "
            f"refile_hold_clears_at={(row.get('refile_hold') or {}).get('clears_at')}"
        )
        if timing := row.get("gate_wall_clock"):
            print(
                f"{repo}: Gate wall clock (minutes, advisory): "
                f"p50={timing['p50']} p90={timing['p90']} "
                f"coverage={timing['sample_count']}/{timing['eligible_count']} "
                f"over_10m={timing['over_10_minutes_count']} "
                f"over_10m_share={timing['over_10_minutes_share']}"
            )
    _publish_report(report, api=api, sha=sha, publish_api=publish_api)
    for error in errors:
        print(f"ERROR: {error}")
    return _hard_failure_exit(errors, report)


def main() -> int:
    _configure_line_buffered_output()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    token = os.environ.get("GH_TOKEN", "")
    if not token:
        raise SystemExit(
            "GH_TOKEN with fleet Actions/Issues and source Contents access is required"
        )
    repos = extract_repos(Path(".github/workflows/maint-68-sync-consumer-repos.yml"))
    now = datetime.now(UTC).replace(microsecond=0)
    checkpoint_token = os.environ.get("CHECKPOINT_GH_TOKEN", "").strip()
    if checkpoint_token and checkpoint_token != token:
        return run(GitHub(token), repos, now, publish_api=GitHub(checkpoint_token))
    return run(GitHub(token), repos, now)


if __name__ == "__main__":
    raise SystemExit(main())
