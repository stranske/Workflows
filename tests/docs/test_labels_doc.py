"""Keep lane label documentation aligned with the local lanes contract (#6056)."""

from __future__ import annotations

import re
from pathlib import Path

LABELS_DOC = Path("docs/LABELS.md")
LANE_LABELS_HEADING = "## Labels read by the local lanes"
QUICK_REFERENCE_HEADING = "## Quick Reference"
DO_NOT_MERGE_QUICK_REF_ROW = (
    "| `do-not-merge` | Issue or PR labeled (local automation) | "
    "Opener-core skips starting the issue; closer-core skips driving the PR "
    "(`docs/ops/LOCAL_LANES.md`)\n"
)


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


def _lane_labels_missing_from_quick_ref(text: str) -> list[str]:
    lane_labels = _lane_labels_from_doc(text)
    quick_ref = _quick_reference_table(text)
    return [label for label in lane_labels if f"| `{label}`" not in quick_ref]


def test_lane_labels_are_documented() -> None:
    text = LABELS_DOC.read_text(encoding="utf-8")
    lane_labels = _lane_labels_from_doc(text)
    # Gate test-quality requires a plain assert with a literal expected value.
    assert lane_labels[0] == "agent:auto"

    assert len(lane_labels) == 24

    quick_ref = _quick_reference_table(text)
    for label in lane_labels:
        assert (
            f"| `{label}`" in quick_ref
        ), f"Quick Reference table in {LABELS_DOC} is missing row for lane label `{label}`"
    assert _lane_labels_missing_from_quick_ref(text) == []


def test_deliberate_break_do_not_merge_row_removed() -> None:
    """Acceptance deliberate-break: dropping the row must fail the lane-label inventory check."""
    text = LABELS_DOC.read_text(encoding="utf-8")
    assert DO_NOT_MERGE_QUICK_REF_ROW in text
    broken = text.replace(DO_NOT_MERGE_QUICK_REF_ROW, "", 1)
    assert broken != text
    assert _lane_labels_missing_from_quick_ref(broken) == ["do-not-merge"]
    assert _lane_labels_missing_from_quick_ref(text) == []
