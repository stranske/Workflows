#!/usr/bin/env python3
"""Poll Workflows #4427 for sync-core handoff inactivity after TMP delivery."""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from scripts import api_client
from scripts.consumer_sync.classify_sync_core_handoff import (
    list_sync_core_handoff_rows,
)
from scripts.consumer_sync import publish_issue_4427_handoff_classification as publisher

WORKFLOWS_REPO = "stranske/Workflows"
WORKFLOWS_ISSUE = 4427
DEFAULT_QUIET_ROUNDS = 5
DEFAULT_POLL_PER_PAGE = 5
DEFAULT_COMPLIANCE_TAIL = 20
DEFAULT_POLL_INTERVAL_SEC = 600
HANDOFF_STILL_PRESENT = "Still present on stranske/"


@dataclass(frozen=True)
class HandoffWatermark:
    """Highest issue-comment id seen for any sync-core/v1 handoff on the issue."""

    max_handoff_comment_id: int

    def with_comments(self, comments: Sequence[Mapping[str, Any]]) -> HandoffWatermark:
        max_id = self.max_handoff_comment_id
        for row in list_sync_core_handoff_rows(comments):
            max_id = max(max_id, row.comment_id)
        return HandoffWatermark(max_handoff_comment_id=max_id)

    def saw_new_handoffs(self, updated: HandoffWatermark) -> bool:
        return updated.max_handoff_comment_id > self.max_handoff_comment_id


@dataclass(frozen=True)
class PollSnapshot:
    per_page: int
    quiet_round: int
    watermark_before: HandoffWatermark
    watermark_after: HandoffWatermark
    new_handoff: bool


def _resolve_token() -> str:
    for key in ("GH_TOKEN", "WORKFLOWS_TOKEN", "GITHUB_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    raise SystemExit(
        "GitHub token required: set GH_TOKEN, WORKFLOWS_TOKEN, or GITHUB_TOKEN before running."
    )


def fetch_comments_page(
    token: str,
    *,
    issue_number: int = WORKFLOWS_ISSUE,
    repo: str = WORKFLOWS_REPO,
    per_page: int = DEFAULT_POLL_PER_PAGE,
) -> list[dict[str, Any]]:
    return api_client.fetch_issue_comments(repo, issue_number, token, per_page=per_page)


def out_of_compliance_handoff_bodies(
    comments: Sequence[Mapping[str, Any]],
    *,
    tail: int = DEFAULT_COMPLIANCE_TAIL,
) -> list[str]:
    """Handoff comments that still cite an open consumer finding (acceptance rg check)."""
    slice_ = list(comments)[-tail:] if tail else list(comments)
    bodies: list[str] = []
    for comment in slice_:
        body = str(comment.get("body") or "")
        if not body.lstrip().startswith("<!-- sync-core/v1 handoff "):
            continue
        if HANDOFF_STILL_PRESENT in body:
            bodies.append(body)
    return bodies


def poll_quiet_round(
    token: str,
    watermark: HandoffWatermark,
    *,
    issue_number: int = WORKFLOWS_ISSUE,
    repo: str = WORKFLOWS_REPO,
    per_page: int = DEFAULT_POLL_PER_PAGE,
    fetch_page: Callable[..., list[dict[str, Any]]] | None = None,
) -> tuple[HandoffWatermark, bool]:
    loader = fetch_page or (
        lambda **kwargs: fetch_comments_page(token, issue_number=issue_number, repo=repo, **kwargs)
    )
    _page = loader(per_page=per_page)
    if len(_page) > per_page:
        raise RuntimeError("per_page poll returned more comments than requested")
    full = api_client.fetch_issue_comments(repo, issue_number, token, per_page=100)
    after = watermark.with_comments(full)
    return after, watermark.saw_new_handoffs(after)


def observe_sync_core_inactivity(
    token: str,
    *,
    required_quiet_rounds: int = DEFAULT_QUIET_ROUNDS,
    poll_interval_sec: float = DEFAULT_POLL_INTERVAL_SEC,
    per_page: int = DEFAULT_POLL_PER_PAGE,
    issue_number: int = WORKFLOWS_ISSUE,
    repo: str = WORKFLOWS_REPO,
    max_polls: int | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    fetch_page: Callable[..., list[dict[str, Any]]] | None = None,
) -> tuple[int, list[PollSnapshot]]:
    watermark = HandoffWatermark(max_handoff_comment_id=0)
    quiet = 0
    history: list[PollSnapshot] = []
    polls = 0
    while quiet < required_quiet_rounds:
        if max_polls is not None and polls >= max_polls:
            break
        before = watermark
        watermark, new_handoff = poll_quiet_round(
            token,
            watermark,
            issue_number=issue_number,
            repo=repo,
            per_page=per_page,
            fetch_page=fetch_page,
        )
        quiet = 0 if new_handoff else quiet + 1
        history.append(
            PollSnapshot(
                per_page=per_page,
                quiet_round=quiet,
                watermark_before=before,
                watermark_after=watermark,
                new_handoff=new_handoff,
            )
        )
        polls += 1
        if quiet < required_quiet_rounds:
            sleep_fn(poll_interval_sec)
    return quiet, history


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--publish-classification",
        action="store_true",
        help="Post the handoff classification comment on #4427 before observing.",
    )
    parser.add_argument(
        "--observe",
        action="store_true",
        help="Poll issue comments until required quiet sync-core rounds are recorded.",
    )
    parser.add_argument(
        "--compliance-check",
        action="store_true",
        help="Exit 1 if recent comments still contain active sync-core handoffs.",
    )
    parser.add_argument("--quiet-rounds", type=int, default=DEFAULT_QUIET_ROUNDS)
    parser.add_argument("--poll-interval-sec", type=float, default=DEFAULT_POLL_INTERVAL_SEC)
    parser.add_argument("--per-page", type=int, default=DEFAULT_POLL_PER_PAGE)
    parser.add_argument("--compliance-tail", type=int, default=DEFAULT_COMPLIANCE_TAIL)
    parser.add_argument(
        "--max-polls",
        type=int,
        default=None,
        help="Stop after this many polls even when quiet rounds are not satisfied.",
    )
    parser.add_argument("--dry-run-observe", action="store_true")
    args = parser.parse_args(argv)
    if not any((args.publish_classification, args.observe, args.compliance_check)):
        parser.error(
            "one of --publish-classification, --observe, or --compliance-check is required"
        )

    token = _resolve_token()
    if args.publish_classification:
        print(publisher.publish(token))

    if args.compliance_check or args.observe:
        comments = api_client.fetch_issue_comments(
            WORKFLOWS_REPO, WORKFLOWS_ISSUE, token, per_page=100
        )
        violations = out_of_compliance_handoff_bodies(comments, tail=args.compliance_tail)
        if violations:
            print(
                f"active sync-core handoffs in last {args.compliance_tail} comment(s): {len(violations)}"
            )
            for body in violations:
                print(body.splitlines()[0])
        else:
            print(f"no active sync-core handoffs in last {args.compliance_tail} comment(s)")

        if args.compliance_check and violations:
            return 1

    if args.observe:
        if args.dry_run_observe:
            wm, new = poll_quiet_round(token, HandoffWatermark(0), per_page=args.per_page)
            print(
                f"dry-run poll per_page={args.per_page}: "
                f"max_handoff_id={wm.max_handoff_comment_id} new={new}"
            )
            return 0
        quiet, history = observe_sync_core_inactivity(
            token,
            required_quiet_rounds=args.quiet_rounds,
            poll_interval_sec=args.poll_interval_sec,
            per_page=args.per_page,
            max_polls=args.max_polls,
        )
        print(f"quiet rounds recorded: {quiet}/{args.quiet_rounds} over {len(history)} poll(s)")
        if quiet < args.quiet_rounds:
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
