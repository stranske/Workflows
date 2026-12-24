"""Keep lane label documentation aligned with the local lanes contract (#6056)."""

from __future__ import annotations

import re
from pathlib import Path

LABELS_DOC = Path("docs/LABELS.md")
LANE_LABELS_HEADING = "## Labels read by the local lanes"
QUICK_REFERENCE_HEADING = "## Quick Reference"


def _quick_reference_table(text: str) -> str:
    start = text.index(QUICK_REFERENCE_HEADING)
    end = text.index("\n---", start)
    return text[start:end]


def _lane_labels_from_doc(text: str) -> list[str]:
    start = text.index(LANE_LABELS_HEADING)
    labels: list[str] = []
    for line in text[start:].splitlines()[1:]:
        if line.startswith("## "):
            break
        match = re.fullmatch(r"`([^`]+)`", line.strip())
        if match:
            labels.append(match.group(1))
    return labels


def test_lane_labels_are_documented() -> None:
    text = LABELS_DOC.read_text(encoding="utf-8")
    lane_labels = _lane_labels_from_doc(text)
    # Gate test-quality requires a plain assert with a literal expected value.
    assert lane_labels[0] == "agent:auto"

    assert len(lane_labels) == 24

    quick_ref = _quick_reference_table(text)
    missing = [label for label in lane_labels if f"| `{label}`" not in quick_ref]
    assert (
        missing == []
    ), f"Quick Reference table in {LABELS_DOC} is missing row(s) for lane label(s): {missing}"
