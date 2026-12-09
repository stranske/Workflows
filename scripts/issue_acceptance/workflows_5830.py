"""Paste-aligned acceptance criteria for Workflows#5830 (trip-planner#2131 lock repair).

Keepalive reads the linked issue body (not the PR appendix). Checkbox backticks must
name runnable ``pytest …`` commands so ``acceptance_gate.py`` does not report 0/0 gates.
"""

from __future__ import annotations

ISSUE_5830_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria

- [ ] Named gate: the check `Dependency resolution failure in cross-repo-full-product on sync PR st` passes on the regenerated sync PR stranske/trip-planner#2131 (verify with `gh run view <run-id>` on the Evidence run) and `pytest tests/scripts/test_pair_cross_repo_producer_issue_5830.py tests/scripts/test_pair_cross_repo_producer.py -m "not slow"` passes locally.
- [ ] Deliberate-break → revert: `pytest tests/scripts/test_issue_5830_acceptance_gates.py::test_issue_5830_deliberate_break_gate_passes_on_branch` confirms the named regression fails on pre-fix base; `pytest tests/scripts/test_pair_cross_repo_producer.py::test_deliberate_break_issue_5830_named_test_fails_without_lock_persist` reintroduces unpersisted lock repair (manual revert: restore lock persistence in `scripts/pair_cross_repo_producer.py`).
- [ ] Live: the next sync-core round classifies stranske/trip-planner#2131 without this finding.

<!-- deliberate-break: test=tests/scripts/test_pair_cross_repo_producer_issue_5830.py::test_issue_5830_repairs_lock_when_dev_pins_already_co_resolve test-file=tests/scripts/test_pair_cross_repo_producer_issue_5830.py break-file=scripts/pair_cross_repo_producer.py -->
"""

LOCAL_GATE = (
    "pytest tests/scripts/test_pair_cross_repo_producer_issue_5830.py "
    'tests/scripts/test_pair_cross_repo_producer.py -m "not slow"'
)
DELIBERATE_BREAK_GATE = (
    "pytest tests/scripts/test_issue_5830_acceptance_gates.py::"
    "test_issue_5830_deliberate_break_gate_passes_on_branch"
)
IN_REPO_DELIBERATE_BREAK_GATE = (
    "pytest tests/scripts/test_pair_cross_repo_producer.py::"
    "test_deliberate_break_issue_5830_named_test_fails_without_lock_persist"
)
NAMED_TEST_ID = (
    "tests/scripts/test_pair_cross_repo_producer_issue_5830.py::"
    "test_issue_5830_repairs_lock_when_dev_pins_already_co_resolve"
)
BREAK_FILE = "scripts/pair_cross_repo_producer.py"
