"""Classify sync-core handoff comment bodies by cited consumer repository."""

from __future__ import annotations

import re

HANDOFF_MARKER = "<!-- sync-core/v1 handoff "
_CONSUMER_RE = re.compile(r"stranske/([A-Za-z0-9_.-]+)#\d+")
_FINGERPRINT_RE = re.compile(r"fp=([a-f0-9]+)")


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
