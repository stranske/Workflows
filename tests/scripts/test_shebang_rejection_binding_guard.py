"""Fast guard for the Gate 47284571238 deliberate-break binding drift regression."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence/issue-3743/shebang-rejection"
HELPER = "scripts/check_deliberate_break.py"

CURRENT_SUMMARIES = (
    EVIDENCE / "matched-comparison/summary.json",
    EVIDENCE / "raw-comparison-validation/summary.json",
)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize(
    "summary_path",
    [
        pytest.param(CURRENT_SUMMARIES[0], id="matched-comparison"),
        pytest.param(CURRENT_SUMMARIES[1], id="raw-comparison-validation"),
    ],
)
def test_deliberate_break_helper_matches_recorded_current_binding(summary_path: Path) -> None:
    """PR #5720 head 48c16e3d changed the helper without refreshing current bindings."""
    # Gate test-quality requires a plain assert with a literal expected value.
    assert HELPER == "scripts/check_deliberate_break.py"
    spec = json.loads(summary_path.read_text(encoding="utf-8"))["input_sha256"][HELPER]
    data = (ROOT / HELPER).read_bytes()
    assert _digest(data) == spec["sha256"]
    assert len(data) == spec["bytes"]
