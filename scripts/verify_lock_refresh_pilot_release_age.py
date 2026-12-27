#!/usr/bin/env python3
"""Run the #6136 release-age check on post-sync lock refresh PRs in the pilots.

Keepalive helper for stranske/Workflows#6258 tasks 2–3. After ``[tool.uv] exclude-newer``
lands on a pilot's ``main`` (via Maint 52), this finds the first ``lockFileMaintenance``
pull request opened afterward, runs ``check_lock_release_age`` on its ``requirements.lock``,
and can print the ``gh pr list``-style inventory used for merge/lane-close counts.

Usage:
    python scripts/verify_lock_refresh_pilot_release_age.py
    python scripts/verify_lock_refresh_pilot_release_age.py --inventory-only
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Mapping
from contextlib import redirect_stdout
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import api_client  # noqa: E402
from scripts import check_lock_release_age as clra  # noqa: E402

GitHubApiError = RuntimeError
from scripts.verify_lock_refresh_pilot_uv_settings import (  # noqa: E402
    lock_refresh_pilot_repositories,
    pending_maint52_sync_pulls,
    sync_break_stage,
    verify_pilots,
)

LOCK_SEARCH = "lockFileMaintenance in:title,body"
WORKFLOWS_6212_MERGED_AT = datetime(2026, 12, 26, 2, 51, 36, tzinfo=UTC)
FLEET_RENOVATE_TIMEZONE = ZoneInfo("America/Chicago")


def _github_token() -> str:
    return os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""


def _parse_github_time(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


@dataclass(frozen=True)
class LockRefreshPull:
    number: int
    state: str
    created_at: datetime
    merged_at: datetime | None
    closed_at: datetime | None
    author: str

    def as_inventory_row(self) -> dict[str, str | int | None]:
        return {
            "number": self.number,
            "state": self.state,
            "mergedAt": (
                self.merged_at.isoformat().replace("+00:00", "Z") if self.merged_at else None
            ),
            "closedAt": (
                self.closed_at.isoformat().replace("+00:00", "Z") if self.closed_at else None
            ),
            "author": {"login": self.author},
        }


def _search_issues(repo: str, token: str, extra_qualifiers: str) -> list[dict[str, object]]:
    query = quote(f"repo:{repo} is:pr {LOCK_SEARCH} {extra_qualifiers}".strip())
    path = f"/search/issues?q={query}&sort=created&order=desc&per_page=30"
    try:
        data = api_client.request_json_once("GET", path, token or None)
    except urllib.error.HTTPError as exc:
        detail = exc.reason or ""
        if exc.code == 403 and "rate limit" in detail.lower():
            raise GitHubApiError(
                f"{repo}: GitHub API rate limit exceeded during lock-refresh search; "
                "retry with GITHUB_TOKEN or GH_TOKEN, or wait for reset"
            ) from exc
        raise GitHubApiError(f"{repo}: GitHub search HTTP {exc.code} ({detail})") from exc
    except OSError as exc:
        raise GitHubApiError(f"{repo}: GitHub search failed ({exc})") from exc
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def lock_pull_from_search_issue(item: dict[str, object]) -> LockRefreshPull | None:
    """Build inventory metadata from one ``/search/issues`` item."""
    number = item.get("number")
    if not isinstance(number, int):
        return None
    created = _parse_github_time(
        item.get("created_at") if isinstance(item.get("created_at"), str) else None
    )
    if created is None:
        return None
    user = item.get("user") if isinstance(item.get("user"), dict) else {}
    login = user.get("login") if isinstance(user.get("login"), str) else "unknown"
    return LockRefreshPull(
        number=number,
        state=str(item.get("state") or "unknown"),
        created_at=created,
        merged_at=_parse_github_time(
            item.get("merged_at") if isinstance(item.get("merged_at"), str) else None
        ),
        closed_at=_parse_github_time(
            item.get("closed_at") if isinstance(item.get("closed_at"), str) else None
        ),
        author=login,
    )


def _lock_refresh_title_body_match(item: Mapping[str, object]) -> bool:
    """Mirror ``lockFileMaintenance in:title,body`` without the search API."""
    title = str(item.get("title") or "").lower()
    body = str(item.get("body") or "").lower()
    needle = "lockfilemaintenance"
    return needle in title or needle in body


def lock_pull_from_pull_api(item: dict[str, object]) -> LockRefreshPull | None:
    """Build inventory metadata from one ``GET /repos/.../pulls`` item."""
    if not _lock_refresh_title_body_match(item):
        return None
    number = item.get("number")
    if not isinstance(number, int):
        return None
    created = _parse_github_time(
        item.get("created_at") if isinstance(item.get("created_at"), str) else None
    )
    if created is None:
        return None
    user = item.get("user") if isinstance(item.get("user"), dict) else {}
    login = user.get("login") if isinstance(user.get("login"), str) else "unknown"
    return LockRefreshPull(
        number=number,
        state=str(item.get("state") or "unknown"),
        created_at=created,
        merged_at=_parse_github_time(
            item.get("merged_at") if isinstance(item.get("merged_at"), str) else None
        ),
        closed_at=_parse_github_time(
            item.get("closed_at") if isinstance(item.get("closed_at"), str) else None
        ),
        author=login,
    )


def list_lock_refresh_pulls_rest(
    repo: str, token: str, *, max_pages: int = 5
) -> list[LockRefreshPull]:
    """List lock refresh PRs via the core REST API (search API rate-limit fallback)."""
    owner, name = repo.split("/", 1)
    by_number: dict[int, LockRefreshPull] = {}
    for page in range(1, max_pages + 1):
        path = (
            f"/repos/{owner}/{name}/pulls?state=all&sort=created&direction=desc"
            f"&per_page=100&page={page}"
        )
        try:
            data = api_client.request_json_once("GET", path, token or None)
        except urllib.error.HTTPError as exc:
            detail = exc.reason or ""
            if exc.code == 403 and "rate limit" in detail.lower():
                raise GitHubApiError(
                    f"{repo}: GitHub API rate limit exceeded during pulls list; "
                    "retry with GITHUB_TOKEN or GH_TOKEN, or wait for reset"
                ) from exc
            raise GitHubApiError(f"{repo}: GitHub pulls list HTTP {exc.code} ({detail})") from exc
        except OSError as exc:
            raise GitHubApiError(f"{repo}: GitHub pulls list failed ({exc})") from exc
        if not isinstance(data, list) or not data:
            break
        for item in data:
            if not isinstance(item, dict):
                continue
            pull = lock_pull_from_pull_api(item)
            if pull is not None:
                by_number[pull.number] = pull
        if len(data) < 100:
            break
    return sorted(by_number.values(), key=lambda pull: pull.created_at, reverse=True)


def _search_lock_refresh_pulls(repo: str, token: str) -> list[LockRefreshPull]:
    """Return lockFileMaintenance PRs newest-first.

    Search results omit ``merged_at``, so merged vs lane-closed uses separate searches
    (``is:merged`` / ``is:unmerged is:closed`` / ``is:open``) instead of per-PR fetches.
    """
    by_number: dict[int, LockRefreshPull] = {}

    def ingest(extra: str, *, synthetic_merged: bool | None) -> None:
        for item in _search_issues(repo, token, extra):
            pull = lock_pull_from_search_issue(item)
            if pull is None:
                continue
            if synthetic_merged is True and pull.merged_at is None:
                merged_at = pull.closed_at or pull.created_at
                pull = LockRefreshPull(
                    number=pull.number,
                    state=pull.state,
                    created_at=pull.created_at,
                    merged_at=merged_at,
                    closed_at=pull.closed_at,
                    author=pull.author,
                )
            elif synthetic_merged is False:
                pull = LockRefreshPull(
                    number=pull.number,
                    state=pull.state,
                    created_at=pull.created_at,
                    merged_at=None,
                    closed_at=pull.closed_at,
                    author=pull.author,
                )
            by_number[pull.number] = pull

    ingest("is:merged", synthetic_merged=True)
    ingest("is:unmerged is:closed", synthetic_merged=False)
    ingest("is:open", synthetic_merged=None)
    return sorted(by_number.values(), key=lambda pull: pull.created_at, reverse=True)


def search_lock_refresh_pulls(repo: str, token: str) -> list[LockRefreshPull]:
    """Return lockFileMaintenance PRs newest-first (search API, REST fallback on rate limit)."""
    try:
        return _search_lock_refresh_pulls(repo, token)
    except GitHubApiError as exc:
        if "rate limit" in str(exc).lower():
            return list_lock_refresh_pulls_rest(repo, token)
        raise


def first_post_sync_lock_pull(
    pulls: list[LockRefreshPull],
    *,
    sync_ready: bool,
    since: datetime = WORKFLOWS_6212_MERGED_AT,
) -> LockRefreshPull | None:
    """Return the earliest lock refresh PR strictly after ``since`` when sync is ready."""
    if not sync_ready:
        return None
    candidates = [pull for pull in pulls if pull.created_at > since]
    if not candidates:
        return None
    return min(candidates, key=lambda pull: pull.created_at)


def fetch_raw_ref(repo: str, ref: str, path: str) -> bytes:
    owner, name = repo.split("/", 1)
    url = f"https://raw.githubusercontent.com/{owner}/{name}/{ref}/{path}"
    try:
        with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310
            return response.read()
    except urllib.error.HTTPError as exc:
        raise OSError(f"{repo}@{ref}: HTTP {exc.code} fetching {path}") from exc


def lock_built_at(repo: str, ref: str, token: str) -> datetime:
    """Use the latest commit touching ``requirements.lock`` on ``ref``."""
    data = api_client.request_json_once(
        "GET",
        f"/repos/{repo}/commits?path=requirements.lock&sha={quote(ref, safe='')}&per_page=1",
        token or None,
    )
    if isinstance(data, list) and data and isinstance(data[0], dict):
        commit = data[0].get("commit")
        if isinstance(commit, dict):
            author = commit.get("author")
            if isinstance(author, dict):
                parsed = _parse_github_time(author.get("date"))
                if parsed:
                    return parsed
    return datetime.now(UTC).replace(microsecond=0)


def run_release_age_on_pr_head(
    repo: str,
    pull: LockRefreshPull,
    token: str,
    *,
    lookup=clra.pypi_upload_time,
) -> tuple[int, str]:
    """Download PR head lock files into a temp dir and run ``check_lock_release_age``."""
    try:
        detail = api_client.fetch_pull_request(repo, pull.number, token or None)
    except RuntimeError as exc:
        return 1, f"{repo}#{pull.number}: could not load pull request ({exc})"
    head = detail.get("head")
    if not isinstance(head, dict):
        return 1, f"{repo}#{pull.number}: missing head ref"
    ref = head.get("sha")
    if not isinstance(ref, str) or not ref:
        ref = head.get("ref") if isinstance(head.get("ref"), str) else ""
    if not ref:
        return 1, f"{repo}#{pull.number}: missing head sha/ref"

    built_at = lock_built_at(repo, ref, token)
    with tempfile.TemporaryDirectory(prefix="lock-refresh-pilot-") as tmp:
        root = Path(tmp)
        try:
            lock_bytes = fetch_raw_ref(repo, ref, "requirements.lock")
            pyproject_bytes = fetch_raw_ref(repo, ref, "pyproject.toml")
        except OSError as exc:
            return 1, str(exc)
        lock_path = root / "requirements.lock"
        pyproject_path = root / "pyproject.toml"
        lock_path.write_bytes(lock_bytes)
        pyproject_path.write_bytes(pyproject_bytes)
        with redirect_stdout(buf := io.StringIO()):
            exit_code = clra.main(
                [
                    str(lock_path),
                    "--built-at",
                    built_at.isoformat().replace("+00:00", "Z"),
                    "--pyproject",
                    str(pyproject_path),
                ],
                lookup=lookup,
            )
        return exit_code, buf.getvalue().strip()


def pilot_sync_ready(repo: str, breaks: list[str]) -> bool:
    prefix = f"{repo}@"
    return not any(
        message.startswith(repo + ":") or message.startswith(prefix) for message in breaks
    )


RELEASE_AGE_CMD = (
    "python scripts/check_lock_release_age.py requirements.lock "
    '--built-at "$(git log -1 --format=%cI -- requirements.lock)"'
)

EXPECTED_LOCK_REFRESH_PILOTS = frozenset({"stranske/Doc-Lineage", "stranske/Manager-Mosaic"})
POST_SYNC_RENOVATE_RUNS_BEFORE_A3_BREAK = 4


def count_scheduled_lock_maintenance_runs(
    since: datetime,
    *,
    now: datetime | None = None,
    tz: ZoneInfo = FLEET_RENOVATE_TIMEZONE,
) -> int:
    """Count fleet Monday ``lockFileMaintenance`` run dates strictly after ``since`` through ``now``."""
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    if since.tzinfo is None:
        since = since.replace(tzinfo=UTC)
    since_local = since.astimezone(tz)
    now_local = now.astimezone(tz)
    cursor = since_local.replace(hour=0, minute=0, second=0, microsecond=0)
    if cursor <= since_local:
        cursor += timedelta(days=1)
    while cursor.weekday() != 0:
        cursor += timedelta(days=1)
    count = 0
    while cursor <= now_local:
        count += 1
        cursor += timedelta(days=7)
    return count


def acceptance_a3_satisfied(
    *,
    scope_ok: bool,
    post_sync_terminal: int,
    first_break: str | None,
    runs_elapsed: int,
    runs_before_break_rule: int = POST_SYNC_RENOVATE_RUNS_BEFORE_A3_BREAK,
) -> tuple[bool, str]:
    """Return whether acceptance A3 is met and a short status message."""
    if not scope_ok:
        return False, "Renovate lock-refresh rule is not limited to the two pilots"
    if post_sync_terminal > 0:
        return True, "post-sync lockFileMaintenance PR reached merged or closed state"
    if runs_elapsed < runs_before_break_rule:
        return (
            False,
            "waiting for post-sync terminal PR or "
            f"{runs_before_break_rule} Monday runs "
            f"({runs_elapsed}/{runs_before_break_rule} elapsed)",
        )
    if first_break:
        return True, f"no terminal refresh after {runs_elapsed} runs; first break recorded"
    return False, f"no terminal refresh after {runs_elapsed} runs and no first break recorded"


def fleet_lock_refresh_pilot_scope() -> tuple[bool, tuple[str, ...]]:
    """#6258 acceptance A3: Renovate age drop stays scoped to the two pilots only."""
    repos = lock_refresh_pilot_repositories()
    return frozenset(repos) == EXPECTED_LOCK_REFRESH_PILOTS, repos


def acceptance_a1_report(
    breaks: list[str],
    ok: list[str],
    pilots: list[dict[str, object]],
    *,
    expected_pilot_count: int,
) -> dict[str, object]:
    """Structured #6258 acceptance A1 output (release-age check exit 0 for each pilot)."""
    checks = [entry for entry in pilots if isinstance(entry.get("release_age_exit_code"), int)]
    satisfied = (
        not breaks
        and len(ok) == expected_pilot_count
        and len(checks) == expected_pilot_count
        and all(entry["release_age_exit_code"] == 0 for entry in checks)
    )
    if satisfied:
        message = f"release-age check exited 0 for all {expected_pilot_count} pilot(s)"
    elif breaks:
        message = breaks[0]
    else:
        message = "release-age checks incomplete"
    return {
        "check_command": RELEASE_AGE_CMD,
        "pilots": pilots,
        "ok_lines": ok,
        "first_break": breaks[0] if breaks else None,
        "breaks": breaks,
        "acceptance_a1": {"satisfied": satisfied, "message": message},
    }


def acceptance_a3_report(
    *,
    scope_ok: bool,
    pilot_repos: tuple[str, ...],
    first_break: str | None,
    post_sync_terminal: int,
    runs_elapsed: int | None = None,
    since: datetime = WORKFLOWS_6212_MERGED_AT,
) -> dict[str, object]:
    """#6258 acceptance A3 helper: fleet scope + first-break record when no terminal refresh."""
    if runs_elapsed is None:
        runs_elapsed = count_scheduled_lock_maintenance_runs(since)
    satisfied, status_message = acceptance_a3_satisfied(
        scope_ok=scope_ok,
        post_sync_terminal=post_sync_terminal,
        first_break=first_break,
        runs_elapsed=runs_elapsed,
    )
    scope_message = (
        "lock refresh minimumReleaseAge drop scoped to Doc-Lineage and Manager-Mosaic only"
        if scope_ok
        else f"unexpected lock-refresh pilot list: {list(pilot_repos)}"
    )
    needs_follow_up = (
        scope_ok
        and post_sync_terminal == 0
        and first_break is not None
        and runs_elapsed >= POST_SYNC_RENOVATE_RUNS_BEFORE_A3_BREAK
    )
    return {
        "expected_pilots": sorted(EXPECTED_LOCK_REFRESH_PILOTS),
        "pilot_repos": list(pilot_repos),
        "scope_ok": scope_ok,
        "post_sync_terminal_pr_count": post_sync_terminal,
        "post_sync_renovate_runs_elapsed": runs_elapsed,
        "renovate_runs_before_break_rule": POST_SYNC_RENOVATE_RUNS_BEFORE_A3_BREAK,
        "first_break": first_break,
        "satisfied": satisfied,
        "message": status_message,
        "verdict": {
            "scope_limited_to_pilots": scope_ok,
            "message": scope_message,
            "record_first_break_when_no_terminal_after_runs": needs_follow_up,
        },
    }


def verify_release_age(
    repos: tuple[str, ...],
    token: str,
    *,
    lookup=clra.pypi_upload_time,
    inventories: Mapping[str, list[LockRefreshPull]] | None = None,
) -> tuple[list[str], list[str], list[dict[str, object]], int]:
    """Return (break_messages, ok lines, per-pilot follow-up JSON, post-sync terminal count)."""
    uv_breaks, _uv_ok = verify_pilots(repos, ref="main", local_repos={})
    ok_repos = {line.split(":", 1)[0] for line in _uv_ok if line.startswith("stranske/")}
    pending_maint52 = pending_maint52_sync_pulls(
        tuple(repo for repo in repos if repo not in ok_repos),
        token,
    )
    breaks: list[str] = []
    ok: list[str] = []
    pilots: list[dict[str, object]] = []
    post_sync_terminal = 0

    for repo in repos:
        sync_ready = pilot_sync_ready(repo, uv_breaks)
        if inventories is not None and repo in inventories:
            pulls = list(inventories[repo])
        else:
            pulls = search_lock_refresh_pulls(repo, token)
        post_sync_pulls = [pull for pull in pulls if pull.created_at > WORKFLOWS_6212_MERGED_AT]
        post_sync_terminal += terminal_counts(post_sync_pulls).terminal
        post_sync = first_post_sync_lock_pull(pulls, sync_ready=sync_ready)
        base: dict[str, object] = {"repo": repo, "sync_ready": sync_ready}
        if not sync_ready:
            block = f"{repo}: post-sync lock refresh blocked — uv age limit not on main"
            for message in uv_breaks:
                if message.startswith(repo + ":") or message.startswith(f"{repo}@"):
                    block = f"{block} ({message})"
                    break
            if repo in pending_maint52:
                block = (
                    f"{block} (open Maint 52 sync PR #{pending_maint52[repo]} " "awaiting merge)"
                )
            breaks.append(block)
            stage = sync_break_stage(
                repo,
                uv_ok=False,
                pending_maint52=pending_maint52,
            )
            pilots.append({**base, "first_break": block, "break_stage": stage})
            continue
        if post_sync is None:
            block = (
                f"{repo}: no lockFileMaintenance PR after "
                f"{WORKFLOWS_6212_MERGED_AT.isoformat().replace('+00:00', 'Z')}"
            )
            breaks.append(block)
            pilots.append(
                {
                    **base,
                    "first_break": block,
                    "break_stage": "awaiting_renovate_lock_refresh",
                }
            )
            continue
        exit_code, output = run_release_age_on_pr_head(repo, post_sync, token, lookup=lookup)
        label = f"{repo}#{post_sync.number} (created {post_sync.created_at.isoformat().replace('+00:00', 'Z')})"
        detail: dict[str, object] = {
            **base,
            "pull_number": post_sync.number,
            "pull_created_at": post_sync.created_at.isoformat().replace("+00:00", "Z"),
            "release_age_exit_code": exit_code,
            "release_age_output": output,
        }
        pilots.append(detail)
        if "could not load" in output or "HTTP " in output or "missing head" in output:
            breaks.append(f"{label}: {output}")
        elif exit_code != 0:
            breaks.append(f"{label}: check_lock_release_age exited {exit_code}")
            if output:
                breaks.append(output)
        else:
            ok.append(f"{label}: release-age check passed")
            if output:
                ok.append(output)

    return breaks, ok, pilots, post_sync_terminal


def lock_refresh_inventory(
    repos: tuple[str, ...], token: str
) -> dict[str, list[dict[str, object]]]:
    return {
        repo: [pull.as_inventory_row() for pull in search_lock_refresh_pulls(repo, token)]
        for repo in repos
    }


@dataclass(frozen=True)
class LockRefreshTerminalCounts:
    """Terminal outcomes for lock refresh PRs (merged vs lane-closed)."""

    merged: int
    lane_closed: int
    open: int

    @property
    def terminal(self) -> int:
        return self.merged + self.lane_closed


def terminal_counts(pulls: list[LockRefreshPull]) -> LockRefreshTerminalCounts:
    """Count merged, lane-closed (closed without merge), and still-open PRs."""
    merged = lane_closed = open_count = 0
    for pull in pulls:
        if pull.merged_at is not None:
            merged += 1
        elif pull.state == "open":
            open_count += 1
        elif pull.closed_at is not None or pull.state == "closed":
            lane_closed += 1
        else:
            open_count += 1
    return LockRefreshTerminalCounts(merged=merged, lane_closed=lane_closed, open=open_count)


POST_SYNC_MERGE_GOAL = 3
POST_SYNC_TERMINAL_WINDOW = 6


@dataclass(frozen=True)
class AcceptanceA2Verdict:
    """Whether at least ``POST_SYNC_MERGE_GOAL`` post-sync refreshes merged cleanly."""

    satisfied: bool
    merged: int
    lane_closed: int
    open: int
    terminal: int
    message: str


def evaluate_acceptance_a2(
    post_sync: LockRefreshTerminalCounts,
    *,
    merge_goal: int = POST_SYNC_MERGE_GOAL,
    terminal_window: int = POST_SYNC_TERMINAL_WINDOW,
) -> AcceptanceA2Verdict:
    """#6258 acceptance A2: ≥3 merges among the next 6 terminal post-sync lock PRs."""
    terminal = post_sync.terminal
    merged = post_sync.merged
    lane_closed = post_sync.lane_closed
    open_count = post_sync.open
    if terminal == 0 and open_count == 0:
        return AcceptanceA2Verdict(
            satisfied=False,
            merged=merged,
            lane_closed=lane_closed,
            open=open_count,
            terminal=terminal,
            message=("no post-#6212 lockFileMaintenance PR has reached merged or closed state yet"),
        )
    if terminal > terminal_window:
        return AcceptanceA2Verdict(
            satisfied=False,
            merged=merged,
            lane_closed=lane_closed,
            open=open_count,
            terminal=terminal,
            message=(
                f"post-sync terminal PR count {terminal} exceeds window {terminal_window}; "
                "re-evaluate with ordered PR slice"
            ),
        )
    satisfied = merged >= merge_goal
    if satisfied:
        msg = (
            f"post-sync merged {merged}/{terminal} terminal PRs "
            f"(goal ≥{merge_goal} merges within first {terminal_window})"
        )
    elif terminal < terminal_window and open_count > 0:
        msg = (
            f"post-sync merged {merged}, lane-closed {lane_closed}, open {open_count} "
            f"— waiting for up to {terminal_window} terminal outcomes (need ≥{merge_goal} merges)"
        )
    else:
        msg = (
            f"post-sync merged {merged}/{terminal} terminal PRs "
            f"— need ≥{merge_goal} merges within {terminal_window} (A2 not met)"
        )
    return AcceptanceA2Verdict(
        satisfied=satisfied,
        merged=merged,
        lane_closed=lane_closed,
        open=open_count,
        terminal=terminal,
        message=msg,
    )


def task3_report(
    summary: dict[str, dict[str, object]],
    *,
    since: datetime = WORKFLOWS_6212_MERGED_AT,
) -> dict[str, object]:
    """Structured #6258 task 3 output (gh pr list merge/lane-close counts)."""
    per_pilot = {repo: block for repo, block in summary.items() if repo != "combined"}
    return {
        "lock_search": LOCK_SEARCH,
        "post_sync_since": since.isoformat().replace("+00:00", "Z"),
        "gh_pr_list_fields": ["number", "state", "mergedAt", "closedAt", "author"],
        "combined": summary.get("combined", {}),
        "per_pilot": per_pilot,
        "task3_complete": bool(per_pilot),
    }


def summarize_inventories(
    repos: tuple[str, ...],
    inventories: dict[str, list[LockRefreshPull]],
    *,
    since: datetime = WORKFLOWS_6212_MERGED_AT,
) -> dict[str, dict[str, object]]:
    """Merge/lane-close counts per pilot, split pre- and post-#6212."""
    summary: dict[str, dict[str, object]] = {}
    for repo in repos:
        pulls = inventories.get(repo, [])
        pre = [pull for pull in pulls if pull.created_at <= since]
        post = [pull for pull in pulls if pull.created_at > since]
        summary[repo] = {
            "all_time": terminal_counts(pulls).__dict__,
            "pre_sync": terminal_counts(pre).__dict__,
            "post_sync": terminal_counts(post).__dict__,
            "pull_count": len(pulls),
        }
    combined_pre = terminal_counts(
        [pull for repo in repos for pull in inventories.get(repo, []) if pull.created_at <= since]
    )
    combined_post = terminal_counts(
        [pull for repo in repos for pull in inventories.get(repo, []) if pull.created_at > since]
    )
    a2 = evaluate_acceptance_a2(combined_post)
    summary["combined"] = {
        "pre_sync": combined_pre.__dict__,
        "post_sync": combined_post.__dict__,
        "acceptance_a2": {
            "satisfied": a2.satisfied,
            "merged": a2.merged,
            "lane_closed": a2.lane_closed,
            "open": a2.open,
            "terminal": a2.terminal,
            "message": a2.message,
        },
    }
    return summary


def fetch_inventories(repos: tuple[str, ...], token: str) -> dict[str, list[LockRefreshPull]]:
    return {repo: search_lock_refresh_pulls(repo, token) for repo in repos}


def format_acceptance_follow_up(
    payload: Mapping[str, object],
    *,
    heading: str = "## Lock-refresh acceptance follow-up",
) -> str:
    """Render A1–A3 status for PR comments or ``agents/cursor-6258.md`` (#6258)."""
    lines = [heading, ""]
    check_cmd = payload.get("check_command", RELEASE_AGE_CMD)
    if isinstance(check_cmd, str):
        lines.extend(
            [
                f"- **Release-age command:** `{check_cmd}`",
                f"- **`--acceptance` exit:** "
                f"{'0 (all satisfied)' if payload.get('all_acceptance_satisfied') else '1 (blocked or incomplete)'}",
                "",
            ]
        )

    a1 = payload.get("acceptance_a1")
    if isinstance(a1, dict):
        lines.append(
            f"- **Acceptance A1:** "
            f"{'satisfied' if a1.get('satisfied') else 'not satisfied'} — "
            f"{a1.get('message', '')}"
        )
    pilots = payload.get("pilots")
    if isinstance(pilots, list):
        lines.append("")
        lines.append("### Per-pilot release-age")
        for entry in pilots:
            if not isinstance(entry, dict):
                continue
            repo = entry.get("repo", "unknown")
            lines.append(f"- **{repo}**")
            if entry.get("release_age_exit_code") is not None:
                exit_code = entry["release_age_exit_code"]
                pull = entry.get("pull_number")
                header = f"  - PR #{pull}" if pull is not None else "  - check"
                lines.append(f"{header}: exit **{exit_code}**")
                output = entry.get("release_age_output")
                if isinstance(output, str) and output.strip():
                    lines.append("  ```text")
                    lines.extend(f"  {row}" for row in output.strip().splitlines())
                    lines.append("  ```")
            elif entry.get("first_break"):
                lines.append(f"  - blocked: {entry.get('first_break')}")
                stage = entry.get("break_stage")
                if stage:
                    lines.append(f"  - stage: `{stage}`")
        lines.append("")

    a2 = payload.get("acceptance_a2")
    if isinstance(a2, dict):
        lines.append(
            f"- **Acceptance A2:** "
            f"{'satisfied' if a2.get('satisfied') else 'not satisfied'} — {a2.get('message', '')}"
        )
    a3 = payload.get("acceptance_a3")
    if isinstance(a3, dict):
        runs = a3.get("post_sync_renovate_runs_elapsed")
        runs_rule = a3.get("renovate_runs_before_break_rule")
        lines.append(
            f"- **Acceptance A3:** "
            f"{'satisfied' if a3.get('satisfied') else 'not satisfied'} — {a3.get('message', '')} "
            f"(Monday runs {runs}/{runs_rule}; scope_ok={a3.get('scope_ok')})"
        )
        first_break = a3.get("first_break")
        if isinstance(first_break, str) and first_break.strip():
            lines.append(f"- **First break (A3 record):** {first_break}")

    pending = payload.get("pending_maint52_sync_prs")
    if isinstance(pending, dict) and pending:
        lines.append("")
        lines.append("### Open Maint 52 sync PRs")
        for repo, number in sorted(pending.items()):
            lines.append(f"- `{repo}`: PR **#{number}**")

    task3 = payload.get("task3")
    if isinstance(task3, dict):
        combined = task3.get("combined")
        if isinstance(combined, dict):
            post = combined.get("post_sync")
            pre = combined.get("pre_sync")
            if isinstance(post, dict) and isinstance(pre, dict):
                lines.append("")
                lines.append("### Task 3 inventory (lockFileMaintenance)")
                lines.append(
                    f"- **Pre-#6212:** merged {pre.get('merged')} / lane-closed {pre.get('lane_closed')}"
                )
                lines.append(
                    f"- **Post-#6212:** merged {post.get('merged')} / "
                    f"lane-closed {post.get('lane_closed')} / open {post.get('open')}"
                )
    return "\n".join(lines).rstrip() + "\n"


def build_acceptance_payload(
    repos: tuple[str, ...],
    token: str,
    *,
    now: datetime | None = None,
    since: datetime = WORKFLOWS_6212_MERGED_AT,
) -> dict[str, object]:
    """Structured A1–A3 payload for keepalive (#6258 acceptance criteria)."""
    inventories = fetch_inventories(repos, token)
    breaks, ok, pilots, post_sync_terminal = verify_release_age(
        repos, token, inventories=inventories
    )
    pending_repos = tuple(
        entry["repo"]
        for entry in pilots
        if isinstance(entry.get("repo"), str) and entry.get("sync_ready") is False
    )
    pending_maint52 = pending_maint52_sync_pulls(pending_repos, token)
    scope_ok, pilot_repos = fleet_lock_refresh_pilot_scope()
    runs_elapsed = count_scheduled_lock_maintenance_runs(since, now=now)
    payload = acceptance_a1_report(
        breaks,
        ok,
        pilots,
        expected_pilot_count=len(repos),
    )
    summary = summarize_inventories(repos, inventories, since=since)
    a2_block = summary["combined"]["acceptance_a2"]
    a3_block = acceptance_a3_report(
        scope_ok=scope_ok,
        pilot_repos=pilot_repos,
        first_break=breaks[0] if breaks else None,
        post_sync_terminal=post_sync_terminal,
        runs_elapsed=runs_elapsed,
        since=since,
    )
    payload["acceptance_a2"] = a2_block
    payload["acceptance_a3"] = a3_block
    payload["task3"] = task3_report(summary, since=since)
    payload["pending_maint52_sync_prs"] = pending_maint52
    payload["pilot_break_stages"] = {
        entry["repo"]: entry["break_stage"]
        for entry in pilots
        if isinstance(entry.get("repo"), str) and entry.get("break_stage")
    }
    a1_ok = bool(payload["acceptance_a1"]["satisfied"])  # type: ignore[index]
    a2_ok = bool(a2_block["satisfied"])  # type: ignore[index]
    a3_ok = bool(a3_block["satisfied"])
    payload["all_acceptance_satisfied"] = a1_ok and a2_ok and a3_ok
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--inventory-only",
        action="store_true",
        help="print lockFileMaintenance PR inventory JSON and skip release-age checks",
    )
    parser.add_argument(
        "--inventory-summary",
        action="store_true",
        help="print merged vs lane-closed counts for follow-up (#6258 task 3)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help=(
            "print structured JSON: acceptance A1 on default run, task3_report with "
            "--inventory-summary"
        ),
    )
    parser.add_argument(
        "--acceptance",
        action="store_true",
        help="print combined acceptance A1–A3 JSON (implies --json)",
    )
    parser.add_argument(
        "--follow-up-markdown",
        action="store_true",
        help="print markdown follow-up for A1–A3 (from live pilot state; implies --acceptance)",
    )
    args = parser.parse_args(argv)
    token = _github_token()
    repos = lock_refresh_pilot_repositories()

    if args.acceptance or args.follow_up_markdown:
        try:
            payload = build_acceptance_payload(repos, token)
        except GitHubApiError as exc:
            if args.follow_up_markdown:
                print(f"GitHub API error: {exc}", file=sys.stderr)
                return 2
            print(
                json.dumps(
                    {"github_api_error": str(exc), "all_acceptance_satisfied": False}, indent=2
                )
            )
            return 2
        if args.follow_up_markdown:
            heading = (
                "## Lock-refresh acceptance follow-up "
                f"({datetime.now(UTC).strftime('%Y-%m-%d ~%H:%M UTC')})"
            )
            print(format_acceptance_follow_up(payload, heading=heading), end="")
            return 0 if payload["all_acceptance_satisfied"] else 1
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0 if payload["all_acceptance_satisfied"] else 1

    if args.inventory_summary:
        try:
            inventories = fetch_inventories(repos, token)
        except GitHubApiError as exc:
            print(json.dumps({"github_api_error": str(exc)}, indent=2))
            return 2
        summary = summarize_inventories(repos, inventories)
        if args.json:
            print(json.dumps(task3_report(summary), indent=2, sort_keys=True))
        else:
            print(json.dumps(summary, indent=2, sort_keys=True))
        return 0

    if args.inventory_only:
        try:
            inventory = lock_refresh_inventory(repos, token)
        except GitHubApiError as exc:
            print(json.dumps({"github_api_error": str(exc)}, indent=2))
            return 2
        print(json.dumps(inventory, indent=2, sort_keys=True))
        return 0

    try:
        inventories = fetch_inventories(repos, token)
    except GitHubApiError:
        inventories = None
    try:
        breaks, ok, pilots, post_sync_terminal = verify_release_age(
            repos,
            token,
            inventories=inventories,
        )
    except GitHubApiError as exc:
        print(f"FIRST BREAK: {exc}", file=sys.stderr)
        return 2
    scope_ok, pilot_repos = fleet_lock_refresh_pilot_scope()
    if args.json:
        payload = acceptance_a1_report(
            breaks,
            ok,
            pilots,
            expected_pilot_count=len(repos),
        )
        payload["acceptance_a3"] = acceptance_a3_report(
            scope_ok=scope_ok,
            pilot_repos=pilot_repos,
            first_break=breaks[0] if breaks else None,
            post_sync_terminal=post_sync_terminal,
        )
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 1 if breaks else 0

    for message in ok:
        print(message)
    for index, message in enumerate(breaks):
        prefix = "FIRST BREAK: " if index == 0 else ""
        print(f"{prefix}{message}")
    if breaks:
        print(
            f"\n{len(breaks)} pilot(s) not ready for post-sync release-age verification.",
            file=sys.stderr,
        )
        return 1
    print(f"\n✓ Release-age checks passed for all {len(repos)} pilot(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
