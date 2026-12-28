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


def collector_required_channels(acceptance: str) -> list[str]:
    channels: set[str] = set()
    for section in acceptance.split("\n\n"):
        section = section.strip()
        if not section:
            continue
        for channel in _required_evidence_channels(section):
            if channel == "overall":
                channels.add("artifacts")
            elif channel in ("comments", "artifacts", "body"):
                channels.add(channel)
    return sorted(channels)


def main() -> None:
    print(json.dumps(collector_required_channels(sys.stdin.read())))


if __name__ == "__main__":
    main()
