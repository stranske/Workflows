"""Workflows#5830 acceptance criteria must expose runnable gates for keepalive and Gate.

The trip-planner#2131 lock-repair fix is proven by the named regression test and by
``check_deliberate_break`` against ``origin/main`` (base lacks ``pair_cross_repo_producer``,
so the copied named test fails until the PR lands).
"""

from __future__ import annotations

import json

from scripts.check_deliberate_break import VERDICT_PASS, parse_deliberate_break_spec, verify_spec
from scripts.runner_lib.acceptance_gate import Command, extract_commands

# Paste-aligned acceptance section for the orchestrator PR body (keepalive reads live body).
ISSUE_5830_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria

- [ ] `pytest tests/scripts/test_pair_cross_repo_producer_issue_5830.py tests/scripts/test_pair_cross_repo_producer.py -m "not slow"` passes locally and on Gate.
- [ ] **Named test:** `tests/scripts/test_pair_cross_repo_producer_issue_5830.py::test_issue_5830_repairs_lock_when_dev_pins_already_co_resolve` reproduces stranske/trip-planner#2131 lock repair after TPP pin advance.
- [ ] **Deliberate-break → revert:** re-introduce pre-fix lock handling in `scripts/pair_cross_repo_producer.py` so the named test fails; revert before merge.

<!-- deliberate-break: test=tests/scripts/test_pair_cross_repo_producer_issue_5830.py::test_issue_5830_repairs_lock_when_dev_pins_already_co_resolve test-file=tests/scripts/test_pair_cross_repo_producer_issue_5830.py break-file=scripts/pair_cross_repo_producer.py -->
"""

LOCAL_GATE = (
    "pytest tests/scripts/test_pair_cross_repo_producer_issue_5830.py "
    'tests/scripts/test_pair_cross_repo_producer.py -m "not slow"'
)
NAMED_TEST_ID = (
    "tests/scripts/test_pair_cross_repo_producer_issue_5830.py::"
    "test_issue_5830_repairs_lock_when_dev_pins_already_co_resolve"
)
BREAK_FILE = "scripts/pair_cross_repo_producer.py"


def test_issue_5830_acceptance_exposes_pytest_gate() -> None:
    assert extract_commands(ISSUE_5830_ACCEPTANCE_CRITERIA) == [Command(0, LOCAL_GATE)]


def test_issue_5830_deliberate_break_marker_parses() -> None:
    spec = parse_deliberate_break_spec(ISSUE_5830_ACCEPTANCE_CRITERIA)
    assert spec is not None
    assert spec.test_id == NAMED_TEST_ID
    assert spec.break_file == BREAK_FILE
    assert spec.test_file == "tests/scripts/test_pair_cross_repo_producer_issue_5830.py"


def test_issue_5830_deliberate_break_gate_passes_on_branch() -> None:
    """Mirror Gate test-quality: head green, base archive run fails with PR test only."""
    spec = parse_deliberate_break_spec(ISSUE_5830_ACCEPTANCE_CRITERIA)
    assert spec is not None
    result = verify_spec(spec, base="origin/main", head="HEAD")
    assert result["verdict"] == VERDICT_PASS
    assert result.get("reason") == "head-passed-base-failed"


def test_issue_5830_deliberate_break_pre_fix_base_fails() -> None:
    """Pre-5830 lock repair (913f64da) co-resolve path did not repair requirements.lock."""
    spec = parse_deliberate_break_spec(ISSUE_5830_ACCEPTANCE_CRITERIA)
    assert spec is not None
    result = verify_spec(spec, base="913f64da", head="HEAD")
    assert result["verdict"] == VERDICT_PASS
    payload = json.dumps(result)
    assert "repairing requirements.lock" in payload or "head-passed-base-failed" in payload
