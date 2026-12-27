"""Decide when a closed Workflows handoff issue may be reopened."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

_HANDOFF_MARKER_PREFIX = "<!-- sync-core/v1 handoff fp="
_HANDOFF_COMMENT_PREFIX = "<!-- sync-core/v1 handoff"
_HANDOFF_FP_RE = re.compile(r"fp=([a-f0-9]+)")
_HANDOFF_CONSUMER_RE = re.compile(r"Still present on (stranske/[A-Za-z0-9_.-]+#\d+)")
_GITHUB_URL_RE = re.compile(r"https://github\.com/\S+")
_DISCUSSION_THREAD_RE = re.compile(r"#discussion_(r\d+)\b")
_ISSUE_COMMENT_THREAD_RE = re.compile(r"#issuecomment-(\d+)\b")


@dataclass(frozen=True)
class HandoffFindingRecord:
    """Identity for one sync-core finding bound to a Workflows handoff issue."""

    fingerprint: str
    consumer: str
    thread_ids: tuple[str, ...]
    thread_fingerprint: str | None = None
    finding_kind: str | None = None

    @classmethod
    def from_evidence(
        cls,
        *,
        fingerprint: str,
        consumer: str,
        evidence_urls: Sequence[str],
        thread_fingerprint: str | None = None,
        finding_kind: str | None = None,
    ) -> HandoffFindingRecord:
        thread_ids = extract_discussion_thread_ids(evidence_urls)
        return cls(
            fingerprint=fingerprint,
            consumer=consumer,
            thread_ids=thread_ids,
            thread_fingerprint=thread_fingerprint,
            finding_kind=finding_kind,
        )


@dataclass(frozen=True)
class HandoffIssueState:
    workflows_issue: int
    state: Literal["open", "closed"]
    bound_finding: HandoffFindingRecord | None


def extract_discussion_thread_ids(evidence_urls: Sequence[str]) -> tuple[str, ...]:
    """Collect stable review-thread suffixes (``r4457616005``) from GitHub URLs."""
    ids: list[str] = []
    for url in evidence_urls:
        for pattern in (_DISCUSSION_THREAD_RE, _ISSUE_COMMENT_THREAD_RE):
            match = pattern.search(url)
            if match:
                ids.append(match.group(1))
                break
    return tuple(dict.fromkeys(ids))


def _consumer_repository_slug(consumer: str) -> str:
    slug = consumer.strip()
    if "#" in slug:
        slug = slug.split("#", 1)[0]
    return slug.casefold()


def findings_share_handoff_identity(
    original: HandoffFindingRecord,
    new: HandoffFindingRecord,
) -> bool:
    """True when ``new`` is the same finding as ``original``, not merely the same short fp."""
    if _consumer_repository_slug(original.consumer) != _consumer_repository_slug(new.consumer):
        return False
    if (
        original.thread_ids
        and new.thread_ids
        and sorted(original.thread_ids) != sorted(new.thread_ids)
    ):
        return False
    if (
        original.thread_fingerprint
        and new.thread_fingerprint
        and original.thread_fingerprint != new.thread_fingerprint
    ):
        return False
    if (
        original.finding_kind
        and new.finding_kind
        and original.finding_kind.casefold() != new.finding_kind.casefold()
    ):
        return False
    return bool(original.thread_ids or original.thread_fingerprint or original.finding_kind)


def _evidence_urls_from_handoff_body(body: str) -> tuple[str, ...]:
    if "Threads/checks:" in body:
        tail = body.split("Threads/checks:", 1)[1]
        urls = _GITHUB_URL_RE.findall(tail)
    else:
        urls = _GITHUB_URL_RE.findall(body)
    return tuple(dict.fromkeys(urls))


def handoff_finding_from_comment_body(
    body: str,
    *,
    finding_kind: str | None = None,
    thread_fingerprint: str | None = None,
) -> HandoffFindingRecord | None:
    """Parse a ``sync-core/v1 handoff fp=`` comment into a finding record."""
    if not body.lstrip().startswith(_HANDOFF_COMMENT_PREFIX):
        return None
    fp_match = _HANDOFF_FP_RE.search(body)
    consumer_match = _HANDOFF_CONSUMER_RE.search(body)
    if fp_match is None or consumer_match is None:
        return None
    return HandoffFindingRecord.from_evidence(
        fingerprint=fp_match.group(1),
        consumer=consumer_match.group(1),
        evidence_urls=_evidence_urls_from_handoff_body(body),
        thread_fingerprint=thread_fingerprint,
        finding_kind=finding_kind,
    )


def decide_reopen_from_handoff_comment(
    issue: HandoffIssueState,
    handoff_comment_body: str,
    *,
    new_finding_kind: str | None = None,
    new_thread_fingerprint: str | None = None,
) -> tuple[bool, str]:
    """Reopen decision for a rendered handoff comment (sync-core round job entry point)."""
    new_finding = handoff_finding_from_comment_body(
        handoff_comment_body,
        finding_kind=new_finding_kind,
        thread_fingerprint=new_thread_fingerprint,
    )
    if new_finding is None:
        return False, "invalid_handoff_comment"
    return decide_closed_handoff_issue_reopen(issue, new_finding)


def decide_closed_handoff_issue_reopen(
    issue: HandoffIssueState,
    new_finding: HandoffFindingRecord,
) -> tuple[bool, str]:
    """Return whether sync-core may reopen ``issue`` for ``new_finding``."""
    if issue.state != "closed":
        return False, "issue_not_closed"
    bound = issue.bound_finding
    if bound is None:
        return False, "no_bound_finding"
    if new_finding.fingerprint != bound.fingerprint:
        return False, "fingerprint_mismatch"
    if not findings_share_handoff_identity(bound, new_finding):
        return False, "finding_identity_mismatch"
    return True, "genuine_recurrence"


def format_sync_core_handoff_comment(
    *,
    fingerprint: str,
    consumer: str,
    head_sha: str,
    round_id: str,
    evidence_urls: Sequence[str] = (),
) -> str:
    """Render a ``sync-core/v1 handoff fp=`` comment body."""
    lines = [
        f"{_HANDOFF_MARKER_PREFIX}{fingerprint} -->",
        f"Still present on {consumer} head `{head_sha}` (round {round_id}).",
    ]
    if evidence_urls:
        lines[-1] = (
            f"Still present on {consumer} head `{head_sha}` (round {round_id}). "
            f"Threads/checks: {', '.join(evidence_urls)}"
        )
    return "\n".join(lines) + "\n"
