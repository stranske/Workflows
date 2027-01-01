#!/usr/bin/env python3
"""Report outcomes for user-review threads over the first 40 reviewed pull requests.

Reads review threads, comments, and submitted reviews tagged with
``<!-- user-review:v1 -->`` via the ``gh`` CLI and prints:
  - reviewed pull requests (up to ``--limit``, default 40, earliest review dates first)
  - total points
  - points answered with a code change before merge
  - points answered as wrong
  - points with unclear replies
  - points left open on merged pull requests

Pass/stop rule (owner decision 2026-12-24):
  - Pass number: at least 20 points answered with a code change before merge over
    the first 40 reviewed pull requests once all 40 are merged or closed.
  - Stop rule: below 8 points answered with a code change, or more than 1 in 5
    points answered as wrong -> set repository variable USER_REVIEW_ENABLED=false.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

USER_REVIEW_MARKER = "<!-- user-review:v1 -->"
# agents-user-review.yml posts with github.token. Anyone who can comment can quote the marker,
# so marked comments, reviews, and review threads count only when published by github-actions[bot].
REVIEW_PUBLISHER = "github-actions[bot]"
_REVIEW_PUBLISHER_GRAPHQL_LOGIN = "github-actions"
DEFAULT_LIMIT = 40
DEFAULT_PAGE_SIZE = 50
SMALL_PAGE_SIZE = 10
PASS_CODE_CHANGE_MIN = 20
STOP_CODE_CHANGE_MIN = 8
MAX_WRONG_RATIO = 0.2  # more than 1 in 5 answered as wrong triggers stop
FLEET_EXCLUDED_REPOS = frozenset({"stranske/Workflows", "stranske/Orchestrator"})

_REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REGISTRY_PATH = _REPO_ROOT / "config" / "repo_review_registry.json"
DEFAULT_CONFIG_PATH = _REPO_ROOT / "config" / "user_review.json"

_EXPLICIT_WRONG_REPLY_RE = re.compile(
    r"\b("
    r"false positive|"
    r"not a (?:bug|fault|defect|problem|issue)|"
    r"by design|"
    r"already tested|"
    r"won'?t fix|"
    r"wontfix|"
    r"disagree|"
    r"no change needed"
    r")\b",
    re.IGNORECASE,
)

_BEHAVIOR_REPLY_RE = re.compile(r"\b(?:intended|expected\s+behaviou?r)\b", re.IGNORECASE)

_WRONG_REPLY_RE = re.compile(r"\b(?:incorrect|wrong|invalid)\b", re.IGNORECASE)

_FIX_REPLY_RE = re.compile(
    r"\b("
    r"fixed|"
    r"fix(?:ed)?\s+in|"
    r"addressed|"
    r"repaired|"
    r"patched|"
    r"updated|"
    r"changed|"
    r"handled|"
    r"guarded|"
    r"resolved\s+in"
    r")\b",
    re.IGNORECASE,
)

_NEGATED_FIX_PREFIX_RE = re.compile(
    r"\b(?:not|never|nothing|no|won['’]?t|"
    r"(?:is|are|was|were|has|have|had|do|does|did|ca|could|would|should)n['’]t)"
    r"(?:[ \t]+(?:be|been|being|is|are|was|were|has|have|had|yet|actually|"
    r"already|needs?[ \t]+to))*[ \t]+\Z",
    re.I,
)

_MACHINE_MARKER_TOKEN_RE = re.compile(
    r"^[a-zA-Z0-9][a-zA-Z0-9.]*[-_:][a-zA-Z0-9._-]+(?::[a-zA-Z0-9._-]+)*(?:$|\s)"
)

_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_REVIEW_HEADER_RE = re.compile(
    r"^\s*(?:User review found \d+ points?\.?|No problems found\.?)\s*$",
    re.IGNORECASE,
)
_LOCATION_LINE_RE = re.compile(r"(?m)^\s*\*\*Location:\*\*")

_PAGE_TOO_LARGE_RE = re.compile(
    r"("
    r"too large|"
    r"node limit|"
    r"max_node_limit|"
    r"resource limits?|"
    r"exceeds?\s+(?:the\s+)?max|"
    r"too complex|"
    r"something went wrong while executing your query|"
    r"timed?\s*out|"
    r"http\s*(?:413|500|502|504)|"
    r"\b502\b|\b504\b"
    r")",
    re.IGNORECASE,
)

_PULLS_GRAPHQL_QUERY = """
query($owner: String!, $repo: String!, $cursor: String, $pageSize: Int = 50) {
  repository(owner: $owner, name: $repo) {
    pullRequests(
      first: $pageSize
      after: $cursor
      orderBy: { field: UPDATED_AT, direction: DESC }
    ) {
      pageInfo {
        hasNextPage
        endCursor
      }
      nodes {
        number
        title
        state
        updatedAt
        mergedAt
        comments(last: 100) {
          pageInfo {
            hasPreviousPage
          }
          nodes {
            body
            createdAt
            author {
              __typename
              login
            }
          }
        }
        reviews(first: 100) {
          pageInfo {
            hasNextPage
          }
          nodes {
            body
            submittedAt
            createdAt
            state
            author {
              __typename
              login
            }
          }
        }
        commits(last: 100) {
          pageInfo {
            hasPreviousPage
          }
          nodes {
            commit {
              committedDate
              authoredDate
            }
          }
        }
        reviewThreads(first: 100) {
          pageInfo {
            hasNextPage
          }
          nodes {
            id
            isResolved
            isOutdated
            comments(first: 50) {
              pageInfo {
                hasNextPage
              }
              nodes {
                body
                createdAt
                author {
                  __typename
                  login
                }
              }
            }
          }
        }
      }
    }
  }
}
"""


class ThreadClassification(NamedTuple):
    answered_with_code_change: bool
    answered_as_wrong: bool
    open_on_merged: bool
    unclear: bool


@dataclass(frozen=True)
class UserReviewStats:
    reviewed_prs: int = 0
    limit: int = DEFAULT_LIMIT
    points: int = 0
    answered_with_code_change: int = 0
    answered_as_wrong: int = 0
    unclear: int = 0
    open_on_merged: int = 0
    open_prs: tuple[str, ...] = ()
    unreadable_repos: tuple[tuple[str, str], ...] = ()

    @property
    def wrong_ratio(self) -> float:
        if self.points == 0:
            return 0.0
        return self.answered_as_wrong / self.points

    @property
    def missing_prs(self) -> int:
        return max(0, self.limit - self.reviewed_prs)

    @property
    def status(self) -> str:
        if self.unreadable_repos:
            return "NOT READABLE"
        if self.reviewed_prs < self.limit:
            return "IN_PROGRESS"
        if self.open_prs:
            return "AWAITING ANSWERS"
        if self.answered_with_code_change < STOP_CODE_CHANGE_MIN or (
            self.points > 0 and self.answered_as_wrong * 5 > self.points
        ):
            return "STOP"
        if self.answered_with_code_change >= PASS_CODE_CHANGE_MIN:
            return "PASS"
        return "HOLD"


@dataclass(frozen=True)
class FleetReviewReport:
    repos: tuple[str, ...]
    per_repo: dict[str, UserReviewStats]
    total: UserReviewStats
    unreadable_repos: tuple[tuple[str, str], ...] = ()

    @property
    def status(self) -> str:
        return self.total.status


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts or not isinstance(ts, str):
        return None
    normalized = ts.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


def load_fleet_repos(registry_path: Path = DEFAULT_REGISTRY_PATH) -> list[str]:
    """Return active product repositories from config/repo_review_registry.json."""
    try:
        payload = json.loads(Path(registry_path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise RuntimeError(f"Unable to read fleet registry {registry_path}: {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("repos"), list):
        raise ValueError(f"Fleet registry {registry_path} must contain a 'repos' list")

    repos: list[str] = []
    seen: set[str] = set()
    for entry in payload["repos"]:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("status") or "").strip().lower() != "active":
            continue
        repo = str(entry.get("repo") or "").strip()
        if not repo or repo in FLEET_EXCLUDED_REPOS or repo in seen:
            continue
        seen.add(repo)
        repos.append(repo)
    return repos


def load_count_from(config_path: Path = DEFAULT_CONFIG_PATH) -> datetime:
    """Return the count_from UTC timestamp from config/user_review.json."""
    try:
        payload = json.loads(Path(config_path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise RuntimeError(f"Unable to read user review config {config_path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"User review config {config_path} must be a JSON object")
    raw_date = payload.get("count_from")
    parsed = _parse_iso(raw_date if isinstance(raw_date, str) else None)
    if parsed is None:
        raise ValueError(f"User review config {config_path} has invalid count_from: {raw_date!r}")
    return parsed


def _extract_commit_times(pr_node: dict[str, Any]) -> list[datetime]:
    times: list[datetime] = []
    commits_container = pr_node.get("commits") or {}
    nodes = commits_container.get("nodes") or []
    for entry in nodes:
        commit = (entry or {}).get("commit") or {}
        dt = _parse_iso(commit.get("committedDate")) or _parse_iso(commit.get("authoredDate"))
        if dt is not None:
            times.append(dt)
    return times


def _is_review_publisher(author: Any) -> bool:
    """Return True iff ``author`` identifies the ``github-actions[bot]`` publisher.

    GitHub GraphQL represents ``github-actions[bot]`` as
    ``{"__typename": "Bot", "login": "github-actions"}`` (without the
    ``[bot]`` suffix). REST-normalized fixtures may provide
    ``{"login": "github-actions[bot]"}`` (optionally with ``__typename == "Bot"``).
    Non-Bot actors, other bots, and missing/null authors are rejected.
    """
    if not isinstance(author, Mapping):
        return False
    raw_login = author.get("login")
    if not isinstance(raw_login, str):
        return False
    login = raw_login.strip().lower()
    typename = author.get("__typename")
    if typename == "Bot" and login == _REVIEW_PUBLISHER_GRAPHQL_LOGIN:
        return True
    return login == REVIEW_PUBLISHER and typename in (None, "", "Bot")


def _is_marked_thread(thread: dict[str, Any]) -> bool:
    comments = ((thread.get("comments") or {}).get("nodes")) or []
    if not comments:
        return False
    first = comments[0]
    if not isinstance(first, dict) or not _is_review_publisher(first.get("author")):
        return False
    first_body = str(first.get("body") or "")
    return USER_REVIEW_MARKER in first_body


def _thread_created_at(thread: dict[str, Any]) -> datetime | None:
    comments = ((thread.get("comments") or {}).get("nodes")) or []
    if not comments:
        return None
    return _parse_iso((comments[0] or {}).get("createdAt"))


def _is_submitted_marked_review(review: dict[str, Any]) -> bool:
    state = str(review.get("state") or "").strip().upper()
    if state == "PENDING":
        return False
    if not _is_review_publisher(review.get("author")):
        return False
    body = str(review.get("body") or "")
    return USER_REVIEW_MARKER in body


def _is_marked_comment(comment: dict[str, Any]) -> bool:
    if not _is_review_publisher(comment.get("author")):
        return False
    body = str(comment.get("body") or "")
    return USER_REVIEW_MARKER in body


def _review_submitted_at(review: dict[str, Any]) -> datetime | None:
    return _parse_iso(review.get("submittedAt")) or _parse_iso(review.get("createdAt"))


def _count_review_body_points(body: str) -> int:
    """Count unattached user-review points placed directly in a review body."""
    if USER_REVIEW_MARKER not in body:
        return 0
    parts = body.split(USER_REVIEW_MARKER)
    count = 0
    for part in parts[1:]:
        cleaned = _HTML_COMMENT_RE.sub("", part).strip()
        if not cleaned or _REVIEW_HEADER_RE.match(cleaned):
            continue
        locations = _LOCATION_LINE_RE.findall(cleaned)
        count += len(locations) if locations else 1
    if count == 0:
        preamble = _HTML_COMMENT_RE.sub("", parts[0]).strip()
        if preamble and not _REVIEW_HEADER_RE.match(preamble):
            locations = _LOCATION_LINE_RE.findall(preamble)
            count = len(locations) if locations else 1
    return count


def pr_review_date(
    pr_node: dict[str, Any],
    *,
    count_from: datetime | None = None,
) -> datetime | None:
    """Return the earliest marked review, comment, or thread date since ``count_from``."""
    dates: list[datetime] = []

    reviews = ((pr_node.get("reviews") or {}).get("nodes")) or []
    for review in reviews:
        if not isinstance(review, dict) or not _is_submitted_marked_review(review):
            continue
        dt = _review_submitted_at(review)
        if dt is not None and (count_from is None or dt >= count_from):
            dates.append(dt)

    comments = ((pr_node.get("comments") or {}).get("nodes")) or []
    for comment in comments:
        if not isinstance(comment, dict) or not _is_marked_comment(comment):
            continue
        dt = _parse_iso(comment.get("createdAt"))
        if dt is not None and (count_from is None or dt >= count_from):
            dates.append(dt)

    threads = ((pr_node.get("reviewThreads") or {}).get("nodes")) or []
    for thread in threads:
        if not isinstance(thread, dict) or not _is_marked_thread(thread):
            continue
        dt = _thread_created_at(thread)
        if dt is not None and (count_from is None or dt >= count_from):
            dates.append(dt)

    return min(dates) if dates else None


def _is_reviewed_pr(
    pr_node: dict[str, Any],
    *,
    count_from: datetime | None = None,
) -> bool:
    if count_from is not None:
        return pr_review_date(pr_node, count_from=count_from) is not None
    reviews = ((pr_node.get("reviews") or {}).get("nodes")) or []
    if any(_is_submitted_marked_review(review) for review in reviews if isinstance(review, dict)):
        return True
    threads = ((pr_node.get("reviewThreads") or {}).get("nodes")) or []
    if any(_is_marked_thread(thread) for thread in threads if isinstance(thread, dict)):
        return True
    comments = ((pr_node.get("comments") or {}).get("nodes")) or []
    return any(_is_marked_comment(comment) for comment in comments if isinstance(comment, dict))


def _is_machine_reply(body: str) -> bool:
    pos = 0
    end = -1
    while True:
        start = body.find("<!--", pos)
        if start == -1:
            return False
        if end < start + 4:
            end = body.find("-->", start + 4)
            if end == -1:
                return False
        gt_idx = body.find(">", start + 4, end)
        if gt_idx != -1:
            pos = gt_idx + 1
            continue
        inner = body[start + 4 : end].strip()
        if _MACHINE_MARKER_TOKEN_RE.match(inner) is not None:
            return True
        pos = end + 3


def _classify_reply(reply: str) -> str:
    if _EXPLICIT_WRONG_REPLY_RE.search(reply):
        return "wrong"
    # Intended or expected behavior can describe what an affirmative fix restores.
    if _BEHAVIOR_REPLY_RE.search(reply):
        for fix in _FIX_REPLY_RE.finditer(reply):
            if not _NEGATED_FIX_PREFIX_RE.search(reply[: fix.start()]):
                return "fix"
        return "wrong"
    if _FIX_REPLY_RE.search(reply):
        return "fix"
    if _WRONG_REPLY_RE.search(reply) is not None:
        return "wrong"
    return "unclear"


def classify_thread(
    thread: dict[str, Any],
    *,
    pr_state: str,
    merged_at: datetime | None,
    commit_times: Sequence[datetime],
) -> ThreadClassification:
    """Classify one marked review thread.

    Returns ``ThreadClassification(answered_with_code_change, answered_as_wrong,
    open_on_merged, unclear)``.
    """
    comments = ((thread.get("comments") or {}).get("nodes")) or []
    root_created = _parse_iso((comments[0] or {}).get("createdAt")) if comments else None
    replies = [
        body
        for c in comments[1:]
        if isinstance(c, dict)
        for body in (str(c.get("body") or ""),)
        if not _is_machine_reply(body)
    ]

    is_resolved = bool(thread.get("isResolved"))
    is_outdated = bool(thread.get("isOutdated"))

    last_disposition: str | None = None
    for reply in replies:
        disposition = _classify_reply(reply)
        if disposition in {"fix", "wrong"} or last_disposition is None:
            last_disposition = disposition

    has_commit_after = False
    if root_created is not None:
        for commit_dt in commit_times:
            if commit_dt > root_created and (merged_at is None or commit_dt <= merged_at):
                has_commit_after = True
                break

    answered_as_wrong = last_disposition == "wrong"
    answered_with_code_change = (
        not answered_as_wrong and has_commit_after and (is_outdated or last_disposition == "fix")
    )
    unclear = (
        not answered_as_wrong
        and not answered_with_code_change
        and last_disposition in {"unclear", "fix"}
    )
    open_on_merged = (pr_state.upper() == "MERGED") and (not is_resolved)
    return ThreadClassification(
        answered_with_code_change=answered_with_code_change,
        answered_as_wrong=answered_as_wrong,
        open_on_merged=open_on_merged,
        unclear=unclear,
    )


def _pr_repo_name(pr_node: dict[str, Any]) -> str:
    repo = pr_node.get("repo") or pr_node.get("_repo")
    if isinstance(repo, str) and repo.strip():
        return repo.strip()
    repository = pr_node.get("repository")
    if isinstance(repository, dict):
        name = repository.get("nameWithOwner")
        if isinstance(name, str) and name.strip():
            return name.strip()
    return ""


def _pr_display_name(pr_node: dict[str, Any]) -> str:
    repo = _pr_repo_name(pr_node)
    number = pr_node.get("number")
    title = str(pr_node.get("title") or "").strip()
    ref = f"{repo}#{number}" if repo else f"#{number}"
    return f"{ref} {title}" if title else ref


def select_reviewed_prs(
    pr_nodes: Sequence[dict[str, Any]],
    *,
    limit: int = DEFAULT_LIMIT,
    count_from: datetime | None = None,
) -> list[dict[str, Any]]:
    """Select up to ``limit`` reviewed pull requests with the earliest review dates."""
    candidates: list[tuple[datetime, str, int, int, dict[str, Any]]] = []
    fallback_dt = datetime.max.replace(tzinfo=UTC)

    for idx, pr in enumerate(pr_nodes):
        if not isinstance(pr, dict) or not _is_reviewed_pr(pr, count_from=count_from):
            continue
        review_dt = pr_review_date(pr, count_from=count_from)
        if review_dt is None:
            review_dt = (
                _parse_iso(pr.get("mergedAt")) or _parse_iso(pr.get("updatedAt")) or fallback_dt
            )
        repo = _pr_repo_name(pr)
        number = pr.get("number")
        pr_num = number if isinstance(number, int) else 0
        candidates.append((review_dt, repo, pr_num, idx, pr))

    candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return [item[4] for item in candidates[:limit]]


def collect_review_stats(
    pr_nodes: Sequence[dict[str, Any]],
    *,
    limit: int = DEFAULT_LIMIT,
    count_from: datetime | None = None,
    unreadable_repos: Sequence[tuple[str, str]] = (),
) -> UserReviewStats:
    """Aggregate metrics across the earliest ``limit`` reviewed pull requests."""
    reviewed = select_reviewed_prs(pr_nodes, limit=limit, count_from=count_from)

    points = 0
    answered_with_code_change = 0
    answered_as_wrong = 0
    unclear = 0
    open_on_merged = 0
    open_prs: list[str] = []

    for pr in reviewed:
        pr_state = str(pr.get("state") or "")
        if pr_state.upper() not in {"MERGED", "CLOSED"}:
            open_prs.append(_pr_display_name(pr))
        merged_at = _parse_iso(pr.get("mergedAt"))
        commit_times = _extract_commit_times(pr)

        threads = ((pr.get("reviewThreads") or {}).get("nodes")) or []
        for thread in threads:
            if not isinstance(thread, dict) or not _is_marked_thread(thread):
                continue
            thread_dt = _thread_created_at(thread)
            if count_from is not None and (thread_dt is None or thread_dt < count_from):
                continue
            points += 1
            result = classify_thread(
                thread,
                pr_state=pr_state,
                merged_at=merged_at,
                commit_times=commit_times,
            )
            if result.answered_with_code_change:
                answered_with_code_change += 1
            if result.answered_as_wrong:
                answered_as_wrong += 1
            if result.unclear:
                unclear += 1
            if result.open_on_merged:
                open_on_merged += 1

        reviews = ((pr.get("reviews") or {}).get("nodes")) or []
        for review in reviews:
            if not isinstance(review, dict) or not _is_submitted_marked_review(review):
                continue
            review_dt = _review_submitted_at(review)
            if count_from is not None and (review_dt is None or review_dt < count_from):
                continue
            points += _count_review_body_points(str(review.get("body") or ""))

    return UserReviewStats(
        reviewed_prs=len(reviewed),
        limit=limit,
        points=points,
        answered_with_code_change=answered_with_code_change,
        answered_as_wrong=answered_as_wrong,
        unclear=unclear,
        open_on_merged=open_on_merged,
        open_prs=tuple(open_prs),
        unreadable_repos=tuple(unreadable_repos),
    )


def collect_fleet_stats(
    repo_prs: Mapping[str, Sequence[dict[str, Any]]],
    *,
    repos: Sequence[str] | None = None,
    limit: int = DEFAULT_LIMIT,
    count_from: datetime | None = None,
    unreadable_repos: Sequence[tuple[str, str]] = (),
) -> FleetReviewReport:
    """Aggregate first-``limit`` review stats across multiple products."""
    repo_order = tuple(repos) if repos is not None else tuple(repo_prs.keys())
    tagged_prs: list[dict[str, Any]] = []
    for repo in repo_order:
        for pr in repo_prs.get(repo, ()):
            if isinstance(pr, dict):
                tagged_prs.append({**pr, "repo": repo})

    selected = select_reviewed_prs(tagged_prs, limit=limit, count_from=count_from)
    total = collect_review_stats(
        selected,
        limit=limit,
        count_from=count_from,
        unreadable_repos=unreadable_repos,
    )

    per_repo: dict[str, UserReviewStats] = {}
    for repo in repo_order:
        repo_selected = [pr for pr in selected if _pr_repo_name(pr) == repo]
        per_repo[repo] = collect_review_stats(
            repo_selected,
            limit=limit,
            count_from=count_from,
        )

    return FleetReviewReport(
        repos=repo_order,
        per_repo=per_repo,
        total=total,
        unreadable_repos=tuple(unreadable_repos),
    )


def _format_status_lines(stats: UserReviewStats) -> list[str]:
    status = stats.status
    if status == "NOT READABLE":
        lines = ["Status: NOT READABLE"]
        for repo, err in stats.unreadable_repos:
            lines.append(f"  - {repo}: {err}")
        return lines
    if status == "IN_PROGRESS":
        return [
            f"Status: IN_PROGRESS (reviewed: {stats.reviewed_prs}, missing: {stats.missing_prs})"
        ]
    if status == "AWAITING ANSWERS":
        lines = [f"Status: AWAITING ANSWERS (open PRs: {len(stats.open_prs)})"]
        for pr_name in stats.open_prs:
            lines.append(f"  - {pr_name}")
        return lines
    return [
        f"Pass number: >= {PASS_CODE_CHANGE_MIN} points answered with a code change "
        f"over {stats.limit} reviewed PRs "
        f"(stop if < {STOP_CODE_CHANGE_MIN} or > 1 in 5 answered as wrong -> "
        f"set USER_REVIEW_ENABLED=false) | status: {status}"
    ]


def format_report(stats: UserReviewStats) -> str:
    """Format the summary line plus status/verdict guidance."""
    summary_line = (
        f"Reviewed PRs: {stats.reviewed_prs}/{stats.limit} | "
        f"points: {stats.points} | "
        f"answered with code change: {stats.answered_with_code_change} | "
        f"answered as wrong: {stats.answered_as_wrong} | "
        f"unclear: {stats.unclear} | "
        f"open on merged PRs: {stats.open_on_merged}"
    )
    return "\n".join([summary_line, *_format_status_lines(stats)])


def format_fleet_report(report: FleetReviewReport) -> str:
    """Format one line per product, one total line, and the total-derived status."""
    unreadable_map = dict(report.unreadable_repos)
    lines: list[str] = []
    for repo in report.repos:
        if repo in unreadable_map:
            lines.append(f"{repo}: NOT READABLE ({unreadable_map[repo]})")
            continue
        s = report.per_repo[repo]
        lines.append(
            f"{repo}: reviewed PRs: {s.reviewed_prs} | "
            f"points: {s.points} | "
            f"answered with code change: {s.answered_with_code_change} | "
            f"answered as wrong: {s.answered_as_wrong} | "
            f"unclear: {s.unclear} | "
            f"open on merged PRs: {s.open_on_merged}"
        )

    total = report.total
    lines.append(
        f"Total: Reviewed PRs: {total.reviewed_prs}/{total.limit} | "
        f"points: {total.points} | "
        f"answered with code change: {total.answered_with_code_change} | "
        f"answered as wrong: {total.answered_as_wrong} | "
        f"unclear: {total.unclear} | "
        f"open on merged PRs: {total.open_on_merged}"
    )
    lines.extend(_format_status_lines(total))
    return "\n".join(lines)


def _run_gh(args: list[str]) -> str:
    completed = subprocess.run(
        ["gh", *args],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise RuntimeError(f"gh {' '.join(args[:2])} failed ({completed.returncode}): {detail}")
    return completed.stdout


def resolve_repo(
    repo: str | None,
    *,
    runner: Callable[[list[str]], str] = _run_gh,
) -> tuple[str, str]:
    candidate = (repo or os.environ.get("GITHUB_REPOSITORY") or "").strip()
    if not candidate:
        candidate = runner(
            ["repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"]
        ).strip()
    if "/" not in candidate:
        raise ValueError(f"Repository must be in owner/repo format, got {candidate!r}")
    owner, name = candidate.split("/", 1)
    if not owner or not name:
        raise ValueError(f"Repository must be in owner/repo format, got {candidate!r}")
    return owner, name


def _is_page_too_large_error(exc: Exception) -> bool:
    return _PAGE_TOO_LARGE_RE.search(str(exc)) is not None


def _is_truncated(connection: Any) -> bool:
    if not isinstance(connection, dict):
        return False
    page_info = connection.get("pageInfo")
    if not isinstance(page_info, dict):
        return False
    return bool(page_info.get("hasNextPage")) or bool(page_info.get("hasPreviousPage"))


def _check_pr_truncation(
    owner: str,
    repo: str,
    pr_node: dict[str, Any],
    *,
    is_reviewed: bool,
) -> None:
    number = pr_node.get("number")
    label = f"{owner}/{repo}#{number}"
    for field in ("comments", "reviews", "reviewThreads"):
        if _is_truncated(pr_node.get(field)):
            raise RuntimeError(f"{label} {field} list was cut off")
    if not is_reviewed:
        return
    threads = ((pr_node.get("reviewThreads") or {}).get("nodes")) or []
    has_marked_thread = False
    for thread in threads:
        if not isinstance(thread, dict) or not _is_marked_thread(thread):
            continue
        has_marked_thread = True
        if _is_truncated(thread.get("comments")):
            raise RuntimeError(f"{label} review thread comments list was cut off")
    if has_marked_thread and _is_truncated(pr_node.get("commits")):
        raise RuntimeError(f"{label} commits list was cut off")


def _fetch_graphql_page(
    owner: str,
    repo: str,
    *,
    cursor: str | None,
    page_size: int,
    runner: Callable[[list[str]], str],
) -> dict[str, Any]:
    args = [
        "api",
        "graphql",
        "-f",
        f"query={_PULLS_GRAPHQL_QUERY}",
        "-F",
        f"owner={owner}",
        "-F",
        f"repo={repo}",
        "-F",
        f"pageSize={page_size}",
    ]
    if cursor:
        args.extend(["-F", f"cursor={cursor}"])
    raw = runner(args)
    if not raw or not raw.strip():
        raise RuntimeError(f"Empty response from GitHub GraphQL for {owner}/{repo}")
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise RuntimeError(f"GitHub GraphQL query for {owner}/{repo} did not return a JSON object")
    errors = payload.get("errors")
    if errors:
        messages = [
            str(err.get("message") or err) if isinstance(err, dict) else str(err)
            for err in (errors if isinstance(errors, list) else [errors])
        ]
        raise RuntimeError(
            f"GitHub GraphQL query for {owner}/{repo} returned errors: {'; '.join(messages)}"
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise RuntimeError(f"Empty data in GitHub GraphQL response for {owner}/{repo}")
    repository = data.get("repository")
    if not isinstance(repository, dict):
        raise RuntimeError(f"Empty repository answer from GitHub GraphQL for {owner}/{repo}")
    pull_requests = repository.get("pullRequests")
    if not isinstance(pull_requests, dict):
        raise RuntimeError(f"Missing pullRequests in GitHub GraphQL response for {owner}/{repo}")
    nodes = pull_requests.get("nodes")
    if not isinstance(nodes, list):
        raise RuntimeError(
            f"Missing pullRequests.nodes in GitHub GraphQL response for {owner}/{repo}"
        )
    return pull_requests


def fetch_reviewed_prs(
    owner: str,
    repo: str,
    *,
    limit: int = DEFAULT_LIMIT,
    count_from: datetime | None = None,
    max_pages: int = 20,
    page_size: int = DEFAULT_PAGE_SIZE,
    runner: Callable[[list[str]], str] = _run_gh,
) -> list[dict[str, Any]]:
    """Page through repository PRs via GraphQL through the ``gh`` CLI.

    Stops reading at the first PR updated before ``count_from``. If GitHub
    refuses a page as too large, retries at ``SMALL_PAGE_SIZE`` (10) PRs per
    page before giving up. Raises ``RuntimeError`` on empty answers, GraphQL
    errors, or cut-off lists.
    """
    reviewed: list[dict[str, Any]] = []
    cursor: str | None = None
    current_page_size = page_size
    remaining_pages = max_pages
    full_repo = f"{owner}/{repo}"
    stopped_at_cutoff = False
    has_next_page = False

    while remaining_pages > 0:
        try:
            pull_requests = _fetch_graphql_page(
                owner,
                repo,
                cursor=cursor,
                page_size=current_page_size,
                runner=runner,
            )
        except RuntimeError as exc:
            if current_page_size > SMALL_PAGE_SIZE and _is_page_too_large_error(exc):
                scale = max(1, (current_page_size + SMALL_PAGE_SIZE - 1) // SMALL_PAGE_SIZE)
                current_page_size = SMALL_PAGE_SIZE
                remaining_pages *= scale
                continue
            raise

        remaining_pages -= 1
        nodes = pull_requests["nodes"]
        for node in nodes:
            if not isinstance(node, dict):
                continue
            updated_at = _parse_iso(node.get("updatedAt"))
            if count_from is not None and updated_at is not None and updated_at < count_from:
                stopped_at_cutoff = True
                break
            reviewed_flag = _is_reviewed_pr(node, count_from=count_from)
            _check_pr_truncation(owner, repo, node, is_reviewed=reviewed_flag)
            if reviewed_flag:
                reviewed.append({**node, "repo": full_repo})

        page_info = pull_requests.get("pageInfo") or {}
        has_next_page = bool(page_info.get("hasNextPage"))
        if stopped_at_cutoff:
            break
        if not has_next_page:
            break
        end_cursor = page_info.get("endCursor")
        if not end_cursor:
            raise RuntimeError(f"{full_repo} pullRequests list was cut off (missing endCursor)")
        cursor = str(end_cursor)

    if has_next_page and not stopped_at_cutoff:
        raise RuntimeError(f"{full_repo} pullRequests list was cut off (page limit reached)")

    return reviewed


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Summarize user-review thread outcomes across the first 40 reviewed PRs."
    )
    parser.add_argument(
        "--repo",
        default=None,
        help="Repository in owner/repo form (defaults to GITHUB_REPOSITORY or current gh repo).",
    )
    parser.add_argument(
        "--fleet",
        action="store_true",
        help=(
            "Read all active product repositories from config/repo_review_registry.json "
            "(excluding stranske/Workflows and stranske/Orchestrator)."
        ),
    )
    parser.add_argument(
        "--registry",
        default=str(DEFAULT_REGISTRY_PATH),
        help="Path to repo_review_registry.json (used with --fleet).",
    )
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG_PATH),
        help="Path to user_review.json providing count_from.",
    )
    parser.add_argument(
        "--count-from",
        default=None,
        help="Override count_from date/timestamp (ISO-8601, UTC if naive).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        help=f"Maximum number of reviewed pull requests to include (default: {DEFAULT_LIMIT}).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Render machine-readable JSON instead of the text summary.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Write the report to PATH instead of stdout.",
    )
    return parser.parse_args(argv)


def _resolve_count_from(args: argparse.Namespace) -> datetime:
    if args.count_from:
        parsed = _parse_iso(args.count_from)
        if parsed is None:
            raise ValueError(f"Invalid --count-from value: {args.count_from!r}")
        return parsed
    return load_count_from(Path(args.config))


def _write_output(rendered: str, output_path: str | None) -> None:
    """Write ``rendered`` to ``output_path`` atomically, or print it to stdout."""
    if not output_path:
        print(rendered)
        return
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        tmp_path.write_text(rendered + "\n", encoding="utf-8")
        tmp_path.replace(target)
    except OSError:
        tmp_path.unlink(missing_ok=True)
        raise


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: Callable[[list[str]], str] = _run_gh,
) -> int:
    args = parse_args(argv)
    if args.limit < 1:
        print("error: --limit must be >= 1", file=sys.stderr)
        return 2
    if args.fleet and args.repo:
        print("error: --fleet and --repo cannot be used together", file=sys.stderr)
        return 2

    try:
        count_from = _resolve_count_from(args)
    except (RuntimeError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    exit_code = 0
    if args.fleet:
        try:
            fleet_repos = load_fleet_repos(Path(args.registry))
        except (RuntimeError, ValueError, json.JSONDecodeError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

        repo_prs: dict[str, list[dict[str, Any]]] = {}
        unreadable: list[tuple[str, str]] = []
        for full_repo in fleet_repos:
            try:
                owner, repo_name = resolve_repo(full_repo, runner=runner)
                repo_prs[full_repo] = fetch_reviewed_prs(
                    owner,
                    repo_name,
                    limit=args.limit,
                    count_from=count_from,
                    runner=runner,
                )
            except (RuntimeError, ValueError, json.JSONDecodeError) as exc:
                unreadable.append((full_repo, str(exc)))
                repo_prs[full_repo] = []

        report = collect_fleet_stats(
            repo_prs,
            repos=fleet_repos,
            limit=args.limit,
            count_from=count_from,
            unreadable_repos=unreadable,
        )
        if args.json:
            rendered = json.dumps(
                {
                    "count_from": count_from.isoformat(),
                    "repos": {repo: asdict(report.per_repo[repo]) for repo in report.repos},
                    "total": {**asdict(report.total), "status": report.status},
                    "unreadable": [
                        {"repo": repo, "error": err} for repo, err in report.unreadable_repos
                    ],
                    "status": report.status,
                },
                indent=2,
            )
        else:
            rendered = format_fleet_report(report)
        exit_code = 1 if unreadable else 0
    else:
        try:
            owner, repo = resolve_repo(args.repo, runner=runner)
            pr_nodes = fetch_reviewed_prs(
                owner,
                repo,
                limit=args.limit,
                count_from=count_from,
                runner=runner,
            )
        except (RuntimeError, ValueError, json.JSONDecodeError) as exc:
            print(f"NOT READABLE: {exc}", file=sys.stderr)
            return 1

        stats = collect_review_stats(pr_nodes, limit=args.limit, count_from=count_from)
        rendered = (
            json.dumps({**asdict(stats), "status": stats.status}, indent=2)
            if args.json
            else format_report(stats)
        )

    try:
        _write_output(rendered, args.output)
    except OSError as exc:
        print(f"error: failed to write {args.output}: {exc}", file=sys.stderr)
        return 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
