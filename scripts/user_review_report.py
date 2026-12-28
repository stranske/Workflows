#!/usr/bin/env python3
"""Report outcomes for user-review threads over the last 40 reviewed pull requests.

Reads review threads tagged with ``<!-- user-review:v1 -->`` via the ``gh`` CLI
and prints:
  - reviewed pull requests (up to ``--limit``, default 40)
  - total points
  - points answered with a code change before merge
  - points answered as wrong
  - points left open on merged pull requests

Pass/stop rule (owner decision 2026-12-24):
  - Pass number: at least 20 points answered with a code change before merge over
    the first 40 reviewed pull requests.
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
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

USER_REVIEW_MARKER = "<!-- user-review:v1 -->"
DEFAULT_LIMIT = 40
PASS_CODE_CHANGE_MIN = 20
STOP_CODE_CHANGE_MIN = 8
MAX_WRONG_RATIO = 0.2  # more than 1 in 5 answered as wrong triggers stop

_WRONG_REPLY_RE = re.compile(
    r"\b("
    r"false positive|"
    r"not a (?:bug|fault|defect|problem|issue)|"
    r"incorrect|"
    r"wrong|"
    r"invalid|"
    r"by design|"
    r"intended(?:\s+behaviou?r)?|"
    r"expected\s+behaviou?r|"
    r"already tested|"
    r"won'?t fix|"
    r"wontfix|"
    r"disagree|"
    r"no change needed"
    r")\b",
    re.IGNORECASE,
)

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

_PULLS_GRAPHQL_QUERY = """
query($owner: String!, $repo: String!, $cursor: String) {
  repository(owner: $owner, name: $repo) {
    pullRequests(
      first: 50
      after: $cursor
      orderBy: { field: UPDATED_AT, direction: DESC }
    ) {
      pageInfo {
        hasNextPage
        endCursor
      }
      nodes {
        number
        state
        mergedAt
        comments(last: 50) {
          nodes {
            body
          }
        }
        commits(last: 100) {
          nodes {
            commit {
              committedDate
              authoredDate
            }
          }
        }
        reviewThreads(first: 100) {
          nodes {
            id
            isResolved
            isOutdated
            comments(first: 50) {
              nodes {
                body
                createdAt
                author {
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


@dataclass(frozen=True)
class UserReviewStats:
    reviewed_prs: int = 0
    limit: int = DEFAULT_LIMIT
    points: int = 0
    answered_with_code_change: int = 0
    answered_as_wrong: int = 0
    open_on_merged: int = 0

    @property
    def wrong_ratio(self) -> float:
        if self.points == 0:
            return 0.0
        return self.answered_as_wrong / self.points

    @property
    def status(self) -> str:
        if self.reviewed_prs < self.limit:
            return "IN_PROGRESS"
        if self.answered_with_code_change < STOP_CODE_CHANGE_MIN or (
            self.points > 0 and self.answered_as_wrong * 5 > self.points
        ):
            return "STOP"
        if self.answered_with_code_change >= PASS_CODE_CHANGE_MIN:
            return "PASS"
        return "HOLD"


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts or not isinstance(ts, str):
        return None
    normalized = ts.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        return None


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


def _is_marked_thread(thread: dict[str, Any]) -> bool:
    comments = ((thread.get("comments") or {}).get("nodes")) or []
    if not comments:
        return False
    first_body = str((comments[0] or {}).get("body") or "")
    return USER_REVIEW_MARKER in first_body


def _is_reviewed_pr(pr_node: dict[str, Any]) -> bool:
    threads = ((pr_node.get("reviewThreads") or {}).get("nodes")) or []
    if any(_is_marked_thread(thread) for thread in threads if isinstance(thread, dict)):
        return True
    comments = ((pr_node.get("comments") or {}).get("nodes")) or []
    return any(
        USER_REVIEW_MARKER in str((comment or {}).get("body") or "")
        for comment in comments
        if isinstance(comment, dict)
    )


def classify_thread(
    thread: dict[str, Any],
    *,
    pr_state: str,
    merged_at: datetime | None,
    commit_times: Sequence[datetime],
) -> tuple[bool, bool, bool]:
    """Classify one marked review thread.

    Returns ``(answered_with_code_change, answered_as_wrong, open_on_merged)``.
    """
    comments = ((thread.get("comments") or {}).get("nodes")) or []
    root_created = _parse_iso((comments[0] or {}).get("createdAt")) if comments else None
    replies = [str((c or {}).get("body") or "") for c in comments[1:] if isinstance(c, dict)]

    is_resolved = bool(thread.get("isResolved"))
    is_outdated = bool(thread.get("isOutdated"))

    last_disposition: str | None = None
    for reply in replies:
        if _WRONG_REPLY_RE.search(reply) is not None:
            last_disposition = "wrong"
        elif _FIX_REPLY_RE.search(reply) is not None:
            last_disposition = "fix"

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
    open_on_merged = (pr_state.upper() == "MERGED") and (not is_resolved)
    return answered_with_code_change, answered_as_wrong, open_on_merged


def collect_review_stats(
    pr_nodes: Sequence[dict[str, Any]],
    *,
    limit: int = DEFAULT_LIMIT,
) -> UserReviewStats:
    """Aggregate metrics across the most recent ``limit`` reviewed pull requests."""
    reviewed = [pr for pr in pr_nodes if isinstance(pr, dict) and _is_reviewed_pr(pr)][:limit]

    points = 0
    answered_with_code_change = 0
    answered_as_wrong = 0
    open_on_merged = 0

    for pr in reviewed:
        pr_state = str(pr.get("state") or "")
        merged_at = _parse_iso(pr.get("mergedAt"))
        commit_times = _extract_commit_times(pr)
        threads = ((pr.get("reviewThreads") or {}).get("nodes")) or []
        for thread in threads:
            if not isinstance(thread, dict) or not _is_marked_thread(thread):
                continue
            points += 1
            code_change, wrong, open_merged = classify_thread(
                thread,
                pr_state=pr_state,
                merged_at=merged_at,
                commit_times=commit_times,
            )
            if code_change:
                answered_with_code_change += 1
            if wrong:
                answered_as_wrong += 1
            if open_merged:
                open_on_merged += 1

    return UserReviewStats(
        reviewed_prs=len(reviewed),
        limit=limit,
        points=points,
        answered_with_code_change=answered_with_code_change,
        answered_as_wrong=answered_as_wrong,
        open_on_merged=open_on_merged,
    )


def format_report(stats: UserReviewStats) -> str:
    """Format the single-line summary plus pass/stop guidance."""
    summary_line = (
        f"Reviewed PRs: {stats.reviewed_prs}/{stats.limit} | "
        f"points: {stats.points} | "
        f"answered with code change: {stats.answered_with_code_change} | "
        f"answered as wrong: {stats.answered_as_wrong} | "
        f"open on merged PRs: {stats.open_on_merged}"
    )
    rule_line = (
        f"Pass number: >= {PASS_CODE_CHANGE_MIN} points answered with a code change "
        f"over {stats.limit} reviewed PRs "
        f"(stop if < {STOP_CODE_CHANGE_MIN} or > 1 in 5 answered as wrong -> "
        f"set USER_REVIEW_ENABLED=false) | status: {stats.status}"
    )
    return f"{summary_line}\n{rule_line}"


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


def fetch_reviewed_prs(
    owner: str,
    repo: str,
    *,
    limit: int = DEFAULT_LIMIT,
    max_pages: int = 20,
    runner: Callable[[list[str]], str] = _run_gh,
) -> list[dict[str, Any]]:
    """Page through repository PRs via GraphQL through the ``gh`` CLI until ``limit`` reviewed PRs are found."""
    reviewed: list[dict[str, Any]] = []
    cursor: str | None = None

    for _ in range(max_pages):
        args = [
            "api",
            "graphql",
            "-f",
            f"query={_PULLS_GRAPHQL_QUERY}",
            "-F",
            f"owner={owner}",
            "-F",
            f"repo={repo}",
        ]
        if cursor:
            args.extend(["-F", f"cursor={cursor}"])
        raw = runner(args)
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            raise RuntimeError("GitHub GraphQL query did not return a JSON object")
        errors = payload.get("errors")
        if errors:
            messages = [
                str(err.get("message") or err) if isinstance(err, dict) else str(err)
                for err in (errors if isinstance(errors, list) else [errors])
            ]
            raise RuntimeError(f"GitHub GraphQL query returned errors: {'; '.join(messages)}")
        pull_requests = ((payload.get("data") or {}).get("repository") or {}).get(
            "pullRequests"
        ) or {}
        nodes = pull_requests.get("nodes") or []
        for node in nodes:
            if isinstance(node, dict) and _is_reviewed_pr(node):
                reviewed.append(node)
                if len(reviewed) >= limit:
                    return reviewed

        page_info = pull_requests.get("pageInfo") or {}
        if not page_info.get("hasNextPage") or not page_info.get("endCursor"):
            break
        cursor = str(page_info["endCursor"])

    return reviewed


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Summarize user-review thread outcomes across the last 40 reviewed PRs."
    )
    parser.add_argument(
        "--repo",
        default=None,
        help="Repository in owner/repo form (defaults to GITHUB_REPOSITORY or current gh repo).",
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
        help="Print machine-readable JSON instead of the text summary.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Write the report to PATH instead of stdout.",
    )
    return parser.parse_args(argv)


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
    try:
        owner, repo = resolve_repo(args.repo, runner=runner)
        pr_nodes = fetch_reviewed_prs(owner, repo, limit=args.limit, runner=runner)
    except (RuntimeError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    stats = collect_review_stats(pr_nodes, limit=args.limit)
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
