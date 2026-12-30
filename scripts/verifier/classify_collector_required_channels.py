#!/usr/bin/env python3
"""Classify collector required evidence channels without LLM dependencies."""

from __future__ import annotations

import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.verifier.evidence_channel_grammar import _required_evidence_channels  # noqa: E402


def collector_required_channels(acceptance: str | list[str]) -> list[str]:
    sections = acceptance if isinstance(acceptance, list) else [acceptance]
    channels: set[str] = set()
    for section in sections:
        if not isinstance(section, str) or not section.strip():
            continue
        for channel in _required_evidence_channels(section):
            if channel in ("overall", "comments", "artifacts", "body"):
                channels.add(channel)
    return sorted(channels)


def main() -> None:
    raw = sys.stdin.read()
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        parsed = raw
    if isinstance(parsed, list) and all(isinstance(item, str) for item in parsed):
        print(json.dumps(collector_required_channels(parsed)))
    else:
        print(json.dumps(collector_required_channels(raw)))


if __name__ == "__main__":
    main()
