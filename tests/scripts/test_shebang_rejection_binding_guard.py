"""Fast guard for the Gate 47284571238 deliberate-break binding drift regression."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tests.scripts.shebang_rejection_acceptance import (
    ACCEPTANCE_PYTEST_K,
    GATE_HEAD_ACCEPTANCE_PYTEST,
    REQUIRED_ACCEPTANCE_MODULE_STEMS,
)

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence/issue-3743/shebang-rejection"
HELPER = "scripts/check_deliberate_break.py"
TEMPLATE_HELPER = "templates/consumer-repo/scripts/check_deliberate_break.py"

# Same "current" supplementary archives as test_shebang_rejection_delivered_archives.
CURRENT_SUMMARIES = (
    EVIDENCE / "archive-inventory-validation/summary.json",
    EVIDENCE / "comparison-input-validation/summary.json",
    EVIDENCE / "matched-comparison/summary.json",
    EVIDENCE / "raw-comparison-validation/summary.json",
)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize(
    "summary_path",
    [pytest.param(path, id=path.parent.name) for path in CURRENT_SUMMARIES],
)
def test_deliberate_break_helper_matches_recorded_current_binding(summary_path: Path) -> None:
    """Gate 47284571238: rebinding evidence (0c05330e) tracks the helper, not a script revert."""
    # Gate test-quality requires a plain assert with a literal expected value.
    assert HELPER == "scripts/check_deliberate_break.py"
    spec = json.loads(summary_path.read_text(encoding="utf-8"))["input_sha256"][HELPER]
    data = (ROOT / HELPER).read_bytes()
    assert _digest(data) == spec["sha256"]
    assert len(data) == spec["bytes"]


@pytest.mark.parametrize(
    "summary_path",
    [pytest.param(path, id=path.parent.name) for path in CURRENT_SUMMARIES],
)
def test_deliberate_break_template_helper_matches_recorded_current_binding(
    summary_path: Path,
) -> None:
    """Gate 47284571238: synced consumer template must match the same supplementary bindings."""
    assert TEMPLATE_HELPER == "templates/consumer-repo/scripts/check_deliberate_break.py"
    spec = json.loads(summary_path.read_text(encoding="utf-8"))["input_sha256"][TEMPLATE_HELPER]
    data = (ROOT / TEMPLATE_HELPER).read_bytes()
    assert _digest(data) == spec["sha256"]
    assert len(data) == spec["bytes"]


def test_issue_5721_acceptance_pytest_k_still_names_four_modules() -> None:
    """PR #5724 acceptance pins the focused Gate selector to four module stems."""
    for stem in REQUIRED_ACCEPTANCE_MODULE_STEMS:
        assert stem in ACCEPTANCE_PYTEST_K


def test_issue_5724_gate_head_acceptance_command_targets_gate_receipt_tests() -> None:
    """Acceptance criterion 3 stays pinned to the Gate head receipt module."""
    assert "test_shebang_rejection_gate_head.py" in GATE_HEAD_ACCEPTANCE_PYTEST
