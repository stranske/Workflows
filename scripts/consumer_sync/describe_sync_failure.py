#!/usr/bin/env python3
"""Describe Maint 68 consumer sync failures from the current workflow run attempt.

Reads the jobs and failed-job logs for a GitHub Actions workflow run attempt
using ``GITHUB_TOKEN`` (requiring ``actions: read``) and produces:

- Up to four failed jobs with job name, failed step name, last error line that
  step logged, and up to two following lines (omitting the generic
  ``Process completed with exit code`` line).
- The exact list of consumer repositories whose copy jobs failed, or
  ``The run stopped before any repository was reached.`` when no copy job ran.
- Issue body and "Sync failed again" comment markdown sharing the same failure
  details, with ``The cause could not be read`` whenever jobs or logs cannot be
  fetched so the failure alarm still opens.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import api_client  # noqa: E402

DEFAULT_API_URL = api_client.GITHUB_API
DEFAULT_TIMEOUT_SECONDS = 15.0
DEFAULT_RETRY_ATTEMPTS = 2
DEFAULT_RETRY_BACKOFF = 0.25
MAX_FAILED_JOBS = 4
MAX_FOLLOWING_LINES = 2
MAX_JOB_PAGES = 10
MAX_LINE_LENGTH = 500

_REPO_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

NO_REPO_REACHED_MESSAGE = "The run stopped before any repository was reached."
NO_REPO_FAILED_MESSAGE = "No consumer repository copy job failed."
UNREADABLE_CAUSE_MESSAGE = "The cause could not be read"
FAILURE_ISSUE_JOB_NAME = "Create failure issue"

_FAILED_CONCLUSIONS = frozenset({"failure", "timed_out"})
_SYNC_REPO_JOB_RE = re.compile(r"^Sync ([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)$")
_TIMESTAMP_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\s?")
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_EXIT_CODE_RE = re.compile(r"process completed with exit code\b", re.IGNORECASE)
_EXIT_CODE_ZERO_RE = re.compile(r"process completed with exit code 0\b", re.IGNORECASE)
_SECOND_LENGTH = len("2026-12-27T20:47:28")
_SCAFFOLDING_LINE_RE = re.compile(
    r"^(?:"
    r"\[command\]"
    r"|##\[(?:debug|notice|warning|group|endgroup)\]"
    r"|Post job cleanup\.?$"
    r"|Cleaning up orphan processes$"
    r"|Evaluate and set job outputs$"
    r"|Set output\b"
    r"|Token revoked$"
    r")"
)
_ERROR_LINE_RE = re.compile(
    r"(?i)"
    r"(?:^(?:error|fatal|exception|traceback|panic|critical)\b[:\s]"
    r"|^[A-Za-z_][A-Za-z0-9_]*(?:Error|Exception)\b(?:\s*\[[^\]]+\])?:"
    r"|^GraphQL:\s"
    r"|^gh:\s"
    r"|^curl:\s*\(\d+\)"
    r"|\bHTTP\s+[45]\d\d\b"
    r"|\bfailed\s*\([45]\d\d\)"
    r"|\breturned error:\s*[45]\d\d\b"
    r"|\bAPI rate limit\b"
    r"|\brate limit(?: already)? exceeded\b"
    r"|\bsecondary rate limit\b"
    r"|\bmanifest validation error\b"
    r"|\bValidation Failed\b"
    r"|\bUnprocessable Entity\b)"
)

JobsFetcher = Callable[[], Sequence[Mapping[str, Any]]]
LogFetcher = Callable[[int], str]


@dataclass(frozen=True)
class FailedJobDetail:
    """Summarized cause for one failed job in the workflow run."""

    job_name: str
    failed_step: str
    error_lines: tuple[str, ...]
    log_readable: bool = True


@dataclass(frozen=True)
class FailureDescription:
    """Structured failure summary shared by the issue body and repeat comment."""

    jobs_readable: bool
    failed_repositories: tuple[str, ...]
    any_copy_job_reached: bool
    failed_jobs: tuple[FailedJobDetail, ...]
    total_failed_jobs: int
    affected_repos_markdown: str
    failure_details_markdown: str


class _NoCrossHostAuthRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Enforce safe HTTP(S) schemes and strip Authorization on cross-host redirects."""

    def redirect_request(  # type: ignore[override]
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        parsed_new = urllib.parse.urlsplit(newurl)
        new_scheme = parsed_new.scheme.lower()
        new_hostname = (parsed_new.hostname or "").lower()
        if new_scheme != "https" and not (new_scheme == "http" and new_hostname in _LOOPBACK_HOSTS):
            raise urllib.error.URLError(f"Refusing redirect to disallowed scheme: {new_scheme!r}")
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is None:
            return None
        old_host = urllib.parse.urlsplit(req.full_url).netloc.lower()
        new_host = parsed_new.netloc.lower()
        if old_host != new_host:
            for hdr_map in (redirected.headers, redirected.unredirected_hdrs):
                for key in list(hdr_map.keys()):
                    if key.lower() == "authorization":
                        del hdr_map[key]
        return redirected


def _validate_api_url(api_url: str) -> str:
    """Allow only HTTPS endpoints or loopback HTTP endpoints (for local tests)."""
    cleaned = api_url.strip()
    parsed = urllib.parse.urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    hostname = (parsed.hostname or "").lower()
    if not hostname or parsed.query or parsed.fragment:
        raise ValueError(f"Invalid GitHub API URL: {api_url!r}")
    if scheme == "https" or (scheme == "http" and hostname in _LOOPBACK_HOSTS):
        return cleaned.rstrip("/")
    raise ValueError(f"Unsupported GitHub API URL scheme: {scheme!r}")


def _validate_repo(repo: str) -> str:
    cleaned = repo.strip()
    if not _REPO_NAME_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid repository name: {repo!r}")
    return cleaned


def _validate_positive_int(value: int | str, label: str) -> int:
    text = str(value).strip()
    if not text.isdigit():
        raise ValueError(f"{label} must be a positive integer")
    parsed = int(text)
    if parsed <= 0:
        raise ValueError(f"{label} must be a positive integer")
    return parsed


def _build_http_opener() -> urllib.request.OpenerDirector:
    """Build a stdlib HTTP(S)-only opener without FileHandler or FTPHandler."""
    opener = urllib.request.OpenerDirector()
    opener.add_handler(urllib.request.HTTPHandler())
    opener.add_handler(urllib.request.HTTPSHandler())
    opener.add_handler(_NoCrossHostAuthRedirectHandler())
    opener.add_handler(urllib.request.HTTPDefaultErrorHandler())
    opener.add_handler(urllib.request.HTTPErrorProcessor())
    return opener


def _github_headers(token: str, *, accept: str = "application/vnd.github+json") -> dict[str, str]:
    headers = {
        "Accept": accept,
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "workflows-describe-sync-failure",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def fetch_attempt_jobs(
    repo: str,
    run_id: int | str,
    run_attempt: int | str,
    token: str,
    *,
    api_url: str = DEFAULT_API_URL,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> list[dict[str, Any]]:
    """Fetch all jobs for ``run_id`` / ``run_attempt`` via the GitHub Actions REST API."""
    validated_repo = _validate_repo(repo)
    validated_run_id = _validate_positive_int(run_id, "run_id")
    validated_attempt = _validate_positive_int(run_attempt, "run_attempt")
    base = _validate_api_url(api_url)
    jobs: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    total_count: int | None = None
    opener = None if api_client.requests is not None else _build_http_opener()

    for page in range(1, MAX_JOB_PAGES + 1):
        url = (
            f"{base}/repos/{validated_repo}/actions/runs/{validated_run_id}"
            f"/attempts/{validated_attempt}/jobs?per_page=100&page={page}"
        )
        if opener is None:
            payload = api_client._request_json(
                "GET",
                url,
                token,
                payload=None,
                max_attempts=DEFAULT_RETRY_ATTEMPTS,
                backoff=DEFAULT_RETRY_BACKOFF,
            )
        else:
            req = urllib.request.Request(url, headers=_github_headers(token))
            with opener.open(req, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            raise ValueError("Unexpected jobs response payload")
        page_jobs = payload["jobs"]
        raw_total = payload.get("total_count")
        if isinstance(raw_total, int) and raw_total >= 0:
            total_count = raw_total
        for item in page_jobs:
            if not isinstance(item, dict):
                continue
            job_id = item.get("id")
            if isinstance(job_id, int):
                if job_id in seen_ids:
                    continue
                seen_ids.add(job_id)
            jobs.append(item)
        if not page_jobs or (total_count is not None and len(jobs) >= total_count):
            break

    return jobs


def fetch_job_log(
    repo: str,
    job_id: int | str,
    token: str,
    *,
    api_url: str = DEFAULT_API_URL,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> str:
    """Fetch the plain-text log for a single workflow job."""
    validated_repo = _validate_repo(repo)
    validated_job_id = _validate_positive_int(job_id, "job_id")
    base = _validate_api_url(api_url)
    url = f"{base}/repos/{validated_repo}/actions/jobs/{validated_job_id}/logs"
    if api_client.requests is not None:
        response = api_client._request_response(
            "GET",
            url,
            token,
            payload=None,
            max_attempts=DEFAULT_RETRY_ATTEMPTS,
            backoff=DEFAULT_RETRY_BACKOFF,
        )
        return response.text
    req = urllib.request.Request(url, headers=_github_headers(token))
    opener = _build_http_opener()
    with opener.open(req, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="replace")


def _parse_copy_job_repo(job_name: Any) -> str | None:
    if not isinstance(job_name, str):
        return None
    match = _SYNC_REPO_JOB_RE.match(job_name.strip())
    return match.group(1) if match else None


def extract_failed_repositories(jobs: Sequence[Mapping[str, Any]]) -> list[str]:
    """Return consumer repositories whose ``Sync <owner>/<repo>`` job failed."""
    failed: list[str] = []
    seen: set[str] = set()
    for job in jobs:
        if job.get("conclusion") not in _FAILED_CONCLUSIONS:
            continue
        repo = _parse_copy_job_repo(job.get("name"))
        if repo and repo not in seen:
            seen.add(repo)
            failed.append(repo)
    return failed


def any_copy_job_reached(jobs: Sequence[Mapping[str, Any]]) -> bool:
    """Return True if at least one concrete repository copy job executed."""
    for job in jobs:
        repo = _parse_copy_job_repo(job.get("name"))
        if not repo:
            continue
        if job.get("conclusion") != "skipped":
            return True
    return False


def format_affected_repos(jobs: Sequence[Mapping[str, Any]] | None) -> str:
    """Format the Impact repository summary from the attempt's jobs."""
    if jobs is None:
        return UNREADABLE_CAUSE_MESSAGE
    failed_repos = extract_failed_repositories(jobs)
    if failed_repos:
        bullets = "\n".join(f"- {repo}" for repo in failed_repos)
        return f"Failed consumer repositories:\n{bullets}"
    if not any_copy_job_reached(jobs):
        return NO_REPO_REACHED_MESSAGE
    return NO_REPO_FAILED_MESSAGE


def _find_failed_step(job: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """Return the first named step in ``job`` that failed."""
    steps = job.get("steps")
    if isinstance(steps, Sequence) and not isinstance(steps, (str, bytes)):
        for step in steps:
            if isinstance(step, Mapping) and step.get("conclusion") in _FAILED_CONCLUSIONS:
                name = step.get("name")
                if isinstance(name, str) and name.strip():
                    return step
    return None


def find_failed_step_name(job: Mapping[str, Any]) -> str:
    """Return the first failed step name in ``job``, or ``unknown step``."""
    step = _find_failed_step(job)
    return "unknown step" if step is None else str(step["name"]).strip()


def _clean_log_line(raw_line: str) -> str:
    line = raw_line.lstrip("\ufeff").rstrip("\r\n")
    line = _TIMESTAMP_PREFIX_RE.sub("", line, count=1)
    line = _ANSI_ESCAPE_RE.sub("", line)
    return line.rstrip()


def _strip_error_prefix(line: str) -> str:
    stripped = line.lstrip()
    if stripped.startswith("##[error]"):
        return stripped[len("##[error]") :].strip()
    return line


def _truncate_line(line: str, *, max_length: int = MAX_LINE_LENGTH) -> str:
    if len(line) <= max_length:
        return line
    return line[: max_length - 3].rstrip() + "..."


def _is_primary_error_line(line: str) -> bool:
    if not line:
        return False
    stripped = line.lstrip()
    if not stripped or _EXIT_CODE_RE.search(stripped):
        return False
    if stripped.startswith("##[error]"):
        return True
    # Only match unindented lines on the primary pass so indented stack frames,
    # bulleted sub-errors, or JSON object fields do not eclipse the header line.
    if len(line) != len(stripped):
        return False
    if stripped[0] in "{[\"'":
        return False
    return bool(_ERROR_LINE_RE.search(stripped))


def _is_secondary_error_line(line: str) -> bool:
    stripped = line.lstrip()
    if not stripped or _EXIT_CODE_RE.search(stripped):
        return False
    if stripped.startswith("- ") or stripped[0] in "{[\"'":
        return False
    return bool(_ERROR_LINE_RE.search(stripped))


def _split_log_into_step_blocks(log_text: str) -> list[list[tuple[str, str]]]:
    """Split a job log where the runner announces a step, as ``(second, raw line)`` pairs.

    Composite actions announce each inner step too, so one step may own several blocks.
    """
    blocks: list[list[tuple[str, str]]] = [[]]
    second = ""
    for raw_line in log_text.splitlines():
        line = raw_line.lstrip("\ufeff")
        if _TIMESTAMP_PREFIX_RE.match(line):
            second = line[:_SECOND_LENGTH]
        clean = _clean_log_line(raw_line)
        if clean.startswith("##[group]Run "):
            blocks.append([])
        elif clean in {"Post job cleanup.", "Post job cleanup"}:
            # Blank the header: extract_error_excerpt() stops reading at it, which would
            # hide the error of a failed post step.
            blocks.append([(second, "")])
            continue
        blocks[-1].append((second, raw_line))
    return [block for block in blocks if block]


def _has_error_marker(block: Sequence[tuple[str, str]]) -> bool:
    return any(_clean_log_line(raw_line).startswith("##[error]") for _, raw_line in block)


def _log_text_by_step_time(
    log_text: str, steps: Sequence[Mapping[str, Any]], failed_idx: int
) -> str | None:
    """Return the failed step's block, or ``None`` when the log or step has no timestamps.

    The jobs API only reports whole seconds, so neighbouring steps can share the window.
    Steps that ran earlier but started in the same second are skipped by count.
    """
    started = str(steps[failed_idx].get("started_at") or "")[:_SECOND_LENGTH]
    completed = str(steps[failed_idx].get("completed_at") or "")[:_SECOND_LENGTH]
    blocks = _split_log_into_step_blocks(log_text)
    if not started or not completed or not any(block[-1][0] for block in blocks):
        return None

    if failed_idx + 1 < len(steps):
        next_step = steps[failed_idx + 1]
        next_started = str(next_step.get("started_at") or "")[:_SECOND_LENGTH]
        if started <= next_started <= completed and str(next_step.get("name")).startswith(
            "Upload "
        ):
            # Inner steps of a failed composite can also announce themselves in this
            # second. Match the upload action's header before cutting off its output.
            for index, block in enumerate(blocks):
                second, header = block[0]
                if second == next_started and _clean_log_line(header).startswith(
                    "##[group]Run actions/upload-artifact@"
                ):
                    blocks = blocks[:index]
                    break

    same_second = sum(
        str(step.get("started_at") or "").startswith(started) and step.get("name") != "Set up job"
        for step in steps[:failed_idx]
    )
    candidates = [block for block in blocks if started <= block[0][0] <= completed][same_second:]
    # A step that fails before it is announced logs its error at the end of the previous block.
    for block in blocks:
        if block[0][0] < started:
            candidates.append([entry for entry in block if started <= entry[0] <= completed])

    for block in candidates:
        if _has_error_marker(block):
            return "\n".join(raw_line for _, raw_line in block)
    return ""


def _log_text_by_exit_marker(
    log_text: str, steps: Sequence[Mapping[str, Any]], failed_idx: int
) -> str:
    """Return the failed step's log using only ``Process completed with exit code`` lines."""
    segments: list[str] = []
    failing: list[str] = []
    current: list[str] = []
    for raw_line in log_text.splitlines():
        current.append(raw_line)
        clean = _clean_log_line(raw_line)
        if _EXIT_CODE_RE.search(clean):
            segments.append("\n".join(current))
            if not _EXIT_CODE_ZERO_RE.search(clean):
                failing.append(segments[-1])
            current = []
    if not failing:
        return log_text
    if len(segments) == len(steps):
        return segments[failed_idx]
    # Successful steps usually print no marker, so positions only line up among failures.
    if len(failing) == sum(step.get("conclusion") in _FAILED_CONCLUSIONS for step in steps):
        return failing[0]
    return ""


def log_text_for_failed_step(log_text: str, job: Mapping[str, Any]) -> str:
    """Return the part of the job log written by the step ``find_failed_step_name`` names.

    Returns an empty string when the log cannot be attributed to that step, so the alarm
    reports an unreadable cause instead of quoting another step's output.
    """
    failed_step = _find_failed_step(job)
    if failed_step is None:
        return log_text
    steps = [
        step
        for step in job["steps"]
        if isinstance(step, Mapping) and step.get("conclusion") not in {None, "skipped"}
    ]
    failed_idx = next(idx for idx, step in enumerate(steps) if step is failed_step)
    by_time = _log_text_by_step_time(log_text, steps, failed_idx)
    if by_time is not None:
        return by_time
    return _log_text_by_exit_marker(log_text, steps, failed_idx)


def extract_error_excerpt(
    log_text: str,
    *,
    max_following_lines: int = MAX_FOLLOWING_LINES,
) -> list[str]:
    """Extract the last error line before job end plus up to ``max_following_lines``.

    Omits ``Process completed with exit code`` lines, echoed ``##[group]Run``
    step preambles, and ``Post job cleanup.`` noise.
    """
    entries: list[tuple[str, str]] = []
    in_run_group = False

    for raw_line in log_text.splitlines():
        clean = _clean_log_line(raw_line)
        stripped = clean.strip()

        if stripped in {"Post job cleanup.", "Post job cleanup"}:
            entries.append(("boundary", ""))
            break

        if stripped.startswith("##[group]Run "):
            in_run_group = True
            entries.append(("boundary", ""))
            continue

        if in_run_group:
            if stripped == "##[endgroup]":
                in_run_group = False
                entries.append(("boundary", ""))
            continue

        if stripped.startswith("##[group]") or stripped == "##[endgroup]":
            entries.append(("boundary", ""))
            continue

        if _EXIT_CODE_RE.search(stripped):
            entries.append(("exit_code", ""))
            continue

        entries.append(("line", clean))

    match_index: int | None = None
    for idx in range(len(entries) - 1, -1, -1):
        kind, text = entries[idx]
        if kind == "line" and _is_primary_error_line(text):
            match_index = idx
            break

    if match_index is None:
        for idx in range(len(entries) - 1, -1, -1):
            kind, text = entries[idx]
            if kind == "line" and _is_secondary_error_line(text):
                match_index = idx
                break

    if match_index is None:
        exit_indices = [idx for idx, (kind, _) in enumerate(entries) if kind == "exit_code"]
        search_end = exit_indices[-1] if exit_indices else len(entries)
        for idx in range(search_end - 1, -1, -1):
            kind, text = entries[idx]
            if kind == "boundary":
                if exit_indices:
                    break
                continue
            stripped = text.strip()
            if kind == "line" and stripped and not _SCAFFOLDING_LINE_RE.match(stripped):
                match_index = idx
                break

    if match_index is None:
        return []

    excerpt = [_truncate_line(_strip_error_prefix(entries[match_index][1]))]
    for idx in range(match_index + 1, len(entries)):
        if len(excerpt) >= 1 + max_following_lines:
            break
        kind, text = entries[idx]
        if kind in {"boundary", "exit_code"}:
            break
        stripped = text.strip()
        if not stripped:
            continue
        if _SCAFFOLDING_LINE_RE.match(stripped) or _EXIT_CODE_RE.search(stripped):
            break
        excerpt.append(_truncate_line(_strip_error_prefix(text)))

    return [line for line in excerpt if line.strip() and not _EXIT_CODE_RE.search(line)]


def _code_fence(lines: Sequence[str]) -> str:
    longest = 0
    for line in lines:
        for match in re.finditer(r"`+", line):
            longest = max(longest, len(match.group(0)))
    return "`" * max(3, longest + 1)


def render_failure_details(
    *,
    jobs_readable: bool,
    failed_jobs: Sequence[FailedJobDetail],
    total_failed_jobs: int,
) -> str:
    """Render the per-job error section shared by the issue body and comment."""
    if not jobs_readable:
        return f"- {UNREADABLE_CAUSE_MESSAGE}"
    if not failed_jobs:
        return f"- {UNREADABLE_CAUSE_MESSAGE}"

    blocks: list[str] = []
    for detail in failed_jobs:
        header = f"- **{detail.job_name}** — step `{detail.failed_step}`:"
        if not detail.log_readable or not detail.error_lines:
            blocks.append(f"{header} {UNREADABLE_CAUSE_MESSAGE}")
            continue
        fence = _code_fence(detail.error_lines)
        body = "\n".join(f"  {line}" for line in detail.error_lines)
        blocks.append(f"{header}\n  {fence}text\n{body}\n  {fence}")

    omitted = total_failed_jobs - len(failed_jobs)
    if omitted > 0:
        blocks.append(f"- _...and {omitted} more failed job(s)._")
    return "\n".join(blocks)


def describe_sync_failure(
    *,
    fetch_jobs: JobsFetcher,
    fetch_log: LogFetcher,
    max_jobs: int = MAX_FAILED_JOBS,
    max_following_lines: int = MAX_FOLLOWING_LINES,
) -> FailureDescription:
    """Inspect jobs and failed-job logs, degrading cleanly if reads fail."""
    try:
        jobs = list(fetch_jobs())
    except Exception:
        return FailureDescription(
            jobs_readable=False,
            failed_repositories=(),
            any_copy_job_reached=False,
            failed_jobs=(),
            total_failed_jobs=0,
            affected_repos_markdown=UNREADABLE_CAUSE_MESSAGE,
            failure_details_markdown=f"- {UNREADABLE_CAUSE_MESSAGE}",
        )

    failed_repos = tuple(extract_failed_repositories(jobs))
    copy_reached = any_copy_job_reached(jobs)
    affected_markdown = format_affected_repos(jobs)

    failed_job_records = [
        job
        for job in jobs
        if job.get("conclusion") in _FAILED_CONCLUSIONS
        and str(job.get("name") or "").strip() != FAILURE_ISSUE_JOB_NAME
    ]

    details: list[FailedJobDetail] = []
    for job in failed_job_records[:max_jobs]:
        job_name = str(job.get("name") or "unknown job").strip() or "unknown job"
        step_name = find_failed_step_name(job)
        job_id = job.get("id")
        if not isinstance(job_id, int):
            details.append(
                FailedJobDetail(
                    job_name=job_name,
                    failed_step=step_name,
                    error_lines=(),
                    log_readable=False,
                )
            )
            continue
        try:
            log_text = fetch_log(job_id)
        except Exception:
            details.append(
                FailedJobDetail(
                    job_name=job_name,
                    failed_step=step_name,
                    error_lines=(),
                    log_readable=False,
                )
            )
            continue

        step_log = log_text_for_failed_step(log_text, job)
        excerpt = tuple(extract_error_excerpt(step_log, max_following_lines=max_following_lines))
        details.append(
            FailedJobDetail(
                job_name=job_name,
                failed_step=step_name,
                error_lines=excerpt,
                log_readable=bool(excerpt),
            )
        )

    failure_details_markdown = render_failure_details(
        jobs_readable=True,
        failed_jobs=details,
        total_failed_jobs=len(failed_job_records),
    )

    return FailureDescription(
        jobs_readable=True,
        failed_repositories=failed_repos,
        any_copy_job_reached=copy_reached,
        failed_jobs=tuple(details),
        total_failed_jobs=len(failed_job_records),
        affected_repos_markdown=affected_markdown,
        failure_details_markdown=failure_details_markdown,
    )


def _format_trigger(event_name: str, trigger_ref: str, trigger_sha: str) -> str:
    event = event_name.strip() or "unknown"
    ref = trigger_ref.strip()
    short_sha = trigger_sha.strip()[:7]
    if ref and short_sha:
        return f"`{event}` on `{ref}` ({short_sha})"
    if ref:
        return f"`{event}` on `{ref}`"
    if short_sha:
        return f"`{event}` ({short_sha})"
    return f"`{event}`"


def render_issue_body(
    description: FailureDescription,
    *,
    failed_jobs_summary: str,
    trigger_event: str,
    trigger_ref: str,
    trigger_sha: str,
    run_url: str,
    timestamp: str,
) -> str:
    """Render the Maint 68 failure alert issue body."""
    trigger = _format_trigger(trigger_event, trigger_ref, trigger_sha)
    failed_jobs_label = failed_jobs_summary.strip() or "unknown"
    return (
        "## 🚨 Consumer Repo Sync Failed\n\n"
        "The consumer repo sync workflow failed.\n\n"
        "### Failure Details\n"
        f"- **Failed Jobs:** {failed_jobs_label}\n"
        f"- **Trigger:** {trigger}\n"
        f"- **Run:** [View workflow run]({run_url})\n"
        f"- **Time:** {timestamp}\n\n"
        "### Failed Job Errors\n"
        f"{description.failure_details_markdown}\n\n"
        "### Impact\n"
        f"{description.affected_repos_markdown}\n\n"
        "### Resolution Steps\n"
        f"1. Check the [failed workflow run]({run_url}) for full logs\n"
        "2. Fix the underlying issue\n"
        "3. For routine template copies, wait for the next scheduled Maint 68 run\n"
        "   (Monday or Thursday at 05:00 UTC)\n"
        "4. For an urgent new-source canary that cannot wait, trigger manually with a\n"
        "   reason: `gh workflow run 'Maint 68 Sync Consumer Repos' -f urgent_reason='<why this cannot wait>'`\n"
        "   (open-campaign repairs, refreshes, promotions, and previews do not need `urgent_reason`)\n\n"
        "---\n"
        "*This issue was automatically created by the sync workflow failure handler.*\n"
    )


def render_repeat_comment_body(
    description: FailureDescription,
    *,
    failed_jobs_summary: str,
    trigger_event: str,
    trigger_ref: str,
    trigger_sha: str,
    run_url: str,
    timestamp: str,
) -> str:
    """Render the 'Sync failed again' comment reusing the same failure details."""
    trigger = _format_trigger(trigger_event, trigger_ref, trigger_sha)
    failed_jobs_label = failed_jobs_summary.strip() or "unknown"
    return (
        "### 🔄 Sync failed again\n\n"
        f"- **Failed Jobs:** {failed_jobs_label}\n"
        f"- **Trigger:** {trigger}\n"
        f"- **Run:** [View workflow run]({run_url})\n"
        f"- **Time:** {timestamp}\n\n"
        "### Failed Job Errors\n"
        f"{description.failure_details_markdown}\n\n"
        "### Impact\n"
        f"{description.affected_repos_markdown}\n\n"
        "The sync workflow continues to fail. Please investigate.\n"
    )


def _description_to_json(description: FailureDescription) -> dict[str, Any]:
    return {
        "jobs_readable": description.jobs_readable,
        "failed_repositories": list(description.failed_repositories),
        "any_copy_job_reached": description.any_copy_job_reached,
        "total_failed_jobs": description.total_failed_jobs,
        "affected_repos_markdown": description.affected_repos_markdown,
        "failure_details_markdown": description.failure_details_markdown,
        "failed_jobs": [
            {
                "job_name": item.job_name,
                "failed_step": item.failed_step,
                "error_lines": list(item.error_lines),
                "log_readable": item.log_readable,
            }
            for item in description.failed_jobs
        ],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--run-id", default=os.environ.get("GITHUB_RUN_ID", ""))
    parser.add_argument("--run-attempt", default=os.environ.get("GITHUB_RUN_ATTEMPT", "1"))
    parser.add_argument(
        "--token",
        default=os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "",
    )
    parser.add_argument(
        "--api-url",
        default=os.environ.get("GITHUB_API_URL", DEFAULT_API_URL),
    )
    parser.add_argument("--failed-jobs", default=os.environ.get("FAILED_JOBS", "unknown"))
    parser.add_argument(
        "--trigger-event",
        default=os.environ.get("TRIGGER_EVENT") or os.environ.get("GITHUB_EVENT_NAME") or "",
    )
    parser.add_argument(
        "--trigger-ref",
        default=os.environ.get("TRIGGER_REF") or os.environ.get("GITHUB_REF_NAME") or "",
    )
    parser.add_argument(
        "--trigger-sha",
        default=os.environ.get("TRIGGER_SHA") or os.environ.get("GITHUB_SHA") or "",
    )
    parser.add_argument("--run-url", default=os.environ.get("RUN_URL", ""))
    parser.add_argument("--timestamp", default="")
    parser.add_argument("--max-jobs", type=int, default=MAX_FAILED_JOBS)
    parser.add_argument("--issue-body-file", type=Path, default=None)
    parser.add_argument("--comment-body-file", type=Path, default=None)
    parser.add_argument("--json-out", type=Path, default=None)
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    fetch_jobs: JobsFetcher | None = None,
    fetch_log: LogFetcher | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    timestamp = args.timestamp or datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")

    def _default_fetch_jobs() -> list[dict[str, Any]]:
        return fetch_attempt_jobs(
            args.repo,
            args.run_id,
            args.run_attempt,
            args.token,
            api_url=args.api_url,
        )

    def _default_fetch_log(job_id: int) -> str:
        return fetch_job_log(
            args.repo,
            job_id,
            args.token,
            api_url=args.api_url,
        )

    jobs_loader: JobsFetcher = _default_fetch_jobs if fetch_jobs is None else fetch_jobs
    log_loader: LogFetcher = _default_fetch_log if fetch_log is None else fetch_log

    description = describe_sync_failure(
        fetch_jobs=jobs_loader,
        fetch_log=log_loader,
        max_jobs=max(1, args.max_jobs),
    )

    issue_body = render_issue_body(
        description,
        failed_jobs_summary=args.failed_jobs,
        trigger_event=args.trigger_event,
        trigger_ref=args.trigger_ref,
        trigger_sha=args.trigger_sha,
        run_url=args.run_url,
        timestamp=timestamp,
    )
    comment_body = render_repeat_comment_body(
        description,
        failed_jobs_summary=args.failed_jobs,
        trigger_event=args.trigger_event,
        trigger_ref=args.trigger_ref,
        trigger_sha=args.trigger_sha,
        run_url=args.run_url,
        timestamp=timestamp,
    )

    if args.issue_body_file is not None:
        args.issue_body_file.parent.mkdir(parents=True, exist_ok=True)
        args.issue_body_file.write_text(issue_body, encoding="utf-8")
    if args.comment_body_file is not None:
        args.comment_body_file.parent.mkdir(parents=True, exist_ok=True)
        args.comment_body_file.write_text(comment_body, encoding="utf-8")
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(_description_to_json(description), indent=2) + "\n",
            encoding="utf-8",
        )
    if args.issue_body_file is None and args.comment_body_file is None and args.json_out is None:
        sys.stdout.write(issue_body)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
