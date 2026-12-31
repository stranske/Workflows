"""Classify sync-core handoff comment bodies by cited consumer repository."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

HANDOFF_MARKER = "<!-- sync-core/v1 handoff "
CLASSIFICATION_MARKER = "<!-- sync-core/v1 handoff-classification/v1 -->"
_CONSUMER_RE = re.compile(r"stranske/([A-Za-z0-9_.-]+)#\d+")
_FINGERPRINT_RE = re.compile(r"fp=([a-f0-9]+)")
_ROUND_RE = re.compile(r"\(round (\d{8}T\d{6}Z)\)")
_HANDOFF_HEAD_RE = re.compile(r"head `([0-9a-f]{7,40})`", re.IGNORECASE)


def _is_sync_core_handoff(body: str) -> bool:
    return body.lstrip().startswith(HANDOFF_MARKER)


def extract_sync_core_handoff_fingerprint(body: str) -> str | None:
    if not _is_sync_core_handoff(body):
        return None
    match = _FINGERPRINT_RE.search(body)
    return match.group(1) if match else None


def classify_sync_core_handoff_consumer(body: str) -> str | None:
    """Return a consumer bucket for a handoff body, or None when not a handoff."""
    if not _is_sync_core_handoff(body):
        return None
    match = _CONSUMER_RE.search(body)
    if not match:
        return "unknown"
    repo = match.group(1)
    if repo == "Trend_Model_Project":
        return "trend_model_project"
    return "other_consumer"


def extract_sync_core_handoff_consumer_repo(body: str) -> str | None:
    if not _is_sync_core_handoff(body):
        return None
    match = _CONSUMER_RE.search(body)
    return match.group(1) if match else None


def extract_sync_core_handoff_round(body: str) -> str | None:
    if not _is_sync_core_handoff(body):
        return None
    match = _ROUND_RE.search(body)
    return match.group(1) if match else None


def extract_sync_core_handoff_head_sha(body: str) -> str | None:
    if not _is_sync_core_handoff(body):
        return None
    match = _HANDOFF_HEAD_RE.search(body)
    return match.group(1).lower() if match else None


def handoff_body_cites_consumer_issue(body: str, consumer_issue: str) -> bool:
    return consumer_issue in body


@dataclass(frozen=True)
class SyncCoreHandoffRow:
    comment_id: int
    created_at: str
    bucket: str
    consumer_repo: str | None
    fingerprint: str | None
    round_id: str | None


def list_sync_core_handoff_rows(comments: Sequence[Mapping[str, Any]]) -> list[SyncCoreHandoffRow]:
    rows: list[SyncCoreHandoffRow] = []
    for comment in comments:
        body = str(comment.get("body") or "")
        bucket = classify_sync_core_handoff_consumer(body)
        if bucket is None:
            continue
        rows.append(
            SyncCoreHandoffRow(
                comment_id=int(comment["id"]),
                created_at=str(comment.get("created_at") or ""),
                bucket=bucket,
                consumer_repo=extract_sync_core_handoff_consumer_repo(body),
                fingerprint=extract_sync_core_handoff_fingerprint(body),
                round_id=extract_sync_core_handoff_round(body),
            )
        )
    return rows


def _bucket_label(bucket: str) -> str:
    if bucket == "trend_model_project":
        return "Trend_Model_Project"
    if bucket == "other_consumer":
        return "other consumer"
    return bucket


def _latest_by_consumer(rows: Sequence[SyncCoreHandoffRow]) -> dict[str, SyncCoreHandoffRow]:
    latest: dict[str, SyncCoreHandoffRow] = {}
    for row in rows:
        key = row.consumer_repo or "unknown"
        current = latest.get(key)
        if current is None or (row.created_at, row.comment_id) > (
            current.created_at,
            current.comment_id,
        ):
            latest[key] = row
    return latest


def build_handoff_classification_body(
    rows: Sequence[SyncCoreHandoffRow],
    *,
    workflows_issue: int,
    consumer_follow_ups: Mapping[str, str] | None = None,
) -> str:
    """Render a maintainer-facing classification comment for a Workflows issue."""
    tmp_rows = [row for row in rows if row.bucket == "trend_model_project"]
    other_rows = [row for row in rows if row.bucket == "other_consumer"]
    latest_other = _latest_by_consumer(other_rows)
    follow_ups = dict(consumer_follow_ups or {})

    lines = [
        "## sync-core/v1 handoff classification",
        "",
        f"Scanned `per_page=100` comments on stranske/Workflows#{workflows_issue}.",
        f"Counted {len(rows)} sync-core/v1 handoff comment(s).",
        "",
        "### Per-handoff inventory",
    ]
    if not rows:
        lines.append("- None.")
    else:
        for row in sorted(rows, key=lambda item: (item.created_at, item.comment_id)):
            repo = row.consumer_repo or "unknown"
            label = _bucket_label(row.bucket)
            fp = row.fingerprint or "unknown"
            round_id = row.round_id or "unknown"
            lines.append(
                f"- comment {row.comment_id} ({row.created_at}): **{label}** — "
                f"`stranske/{repo}` fp=`{fp}` round `{round_id}`."
            )
    lines.extend(
        [
            "",
            "### Trend_Model_Project (historical)",
            f"- {len(tmp_rows)} handoff comment(s) cited `stranske/Trend_Model_Project`; cleared via Maint 71 (#6189 merged / #6186 closed).",
            "",
            "### Other consumers",
        ]
    )
    if not other_rows:
        lines.append("- None.")
    else:
        for repo in sorted(latest_other):
            row = latest_other[repo]
            fp = row.fingerprint or "unknown"
            round_id = row.round_id or "unknown"
            follow = follow_ups.get(repo)
            follow_text = f" Consumer follow-up: {follow}." if follow else ""
            lines.append(
                f"- `stranske/{repo}` latest handoff fp=`{fp}` round `{round_id}` "
                f"(comment id {row.comment_id}, {row.created_at}).{follow_text}"
            )

    lines.extend(
        [
            "",
            "### Conclusion",
        ]
    )
    if other_rows and not tmp_rows:
        lines.append("- Only non-Trend_Model_Project sync-core handoffs remain on this issue.")
    elif other_rows and tmp_rows:
        lines.append(
            "- Trend_Model_Project handoffs are historical; remaining active handoffs cite other consumers."
        )
    elif tmp_rows and not other_rows:
        lines.append("- All recorded handoffs cite Trend_Model_Project only.")
    else:
        lines.append("- No sync-core/v1 handoff comments were present in the scanned page.")

    return "\n".join(lines) + "\n"


def wrap_classification_comment(body: str) -> str:
    digest = hashlib.sha256(body.encode()).hexdigest()
    return f"{CLASSIFICATION_MARKER}\n<!-- evidence-sha256={digest} -->\n{body}"


def classification_comment_posted(comments: Sequence[Mapping[str, Any]], body: str) -> bool:
    wrapped = wrap_classification_comment(body)
    digest_line = next(
        line for line in wrapped.splitlines() if line.startswith("<!-- evidence-sha256=")
    )
    return any(
        CLASSIFICATION_MARKER in str(comment.get("body") or "")
        and digest_line in str(comment.get("body") or "")
        for comment in comments
    )
