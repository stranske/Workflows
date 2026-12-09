"""Paste-aligned acceptance criteria for Workflows#5830 (trip-planner#2131 lock repair).

Keepalive reads the linked issue body (not the PR appendix). Checkbox backticks must
name runnable ``pytest …`` commands so ``acceptance_gate.py`` does not report 0/0 gates.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from scripts import api_client

ISSUE_5830_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria

- [ ] Named gate: the check `Dependency resolution failure in cross-repo-full-product on sync PR st` passes on the regenerated sync PR stranske/trip-planner#2131 (verify with `gh run view <run-id>` on the Evidence run); `pytest tests/scripts/test_issue_5830_acceptance_gates.py::test_issue_5830_live_named_consumer_gate -m "not slow"` when a GitHub token is available; and `pytest tests/scripts/test_pair_cross_repo_producer_issue_5830.py tests/scripts/test_pair_cross_repo_producer.py -m "not slow"` passes locally.
- [ ] Deliberate-break → revert: `pytest tests/scripts/test_issue_5830_acceptance_gates.py::test_issue_5830_deliberate_break_gate_passes_on_branch` confirms the named regression fails on pre-fix base; `pytest tests/scripts/test_pair_cross_repo_producer.py::test_deliberate_break_issue_5830_named_test_fails_without_lock_persist` reintroduces unpersisted lock repair (manual revert: restore lock persistence in `scripts/pair_cross_repo_producer.py`).
- [ ] Live: the next sync-core round classifies stranske/trip-planner#2131 without this finding.

<!-- deliberate-break: test=tests/scripts/test_pair_cross_repo_producer_issue_5830.py::test_issue_5830_repairs_lock_when_dev_pins_already_co_resolve test-file=tests/scripts/test_pair_cross_repo_producer_issue_5830.py break-file=scripts/pair_cross_repo_producer.py -->
"""

LOCAL_GATE = (
    "pytest tests/scripts/test_pair_cross_repo_producer_issue_5830.py "
    'tests/scripts/test_pair_cross_repo_producer.py -m "not slow"'
)
CONSUMER_LIVE_GATE = (
    "pytest tests/scripts/test_issue_5830_acceptance_gates.py::"
    'test_issue_5830_live_named_consumer_gate -m "not slow"'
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

CONSUMER_REPO = "stranske/trip-planner"
CONSUMER_SYNC_PR = 2131
NAMED_CONSUMER_CHECK_MARKERS = (
    "Dependency resolution failure",
    "cross-repo-full-product",
)


def _check_display_name(check: Mapping[str, Any]) -> str:
    for key in ("name", "context"):
        value = check.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def is_named_consumer_check(name: str) -> bool:
    """True when ``name`` is the truncated sync-core / CI title for trip-planner#2131."""
    lowered = name.casefold()
    return all(marker.casefold() in lowered for marker in NAMED_CONSUMER_CHECK_MARKERS)


def named_consumer_gate_status(checks: Sequence[Mapping[str, Any]]) -> str:
    """Classify the named consumer check as ``success``, ``failure``, or ``missing``."""
    matched = [check for check in checks if is_named_consumer_check(_check_display_name(check))]
    if not matched:
        return "missing"
    for check in matched:
        conclusion = str(check.get("conclusion") or check.get("state") or "").casefold()
        if conclusion in ("success", "skipped"):
            return "success"
    return "failure"


class NamedConsumerGateError(RuntimeError):
    """Raised when trip-planner#2131's named check is absent or not green."""


def consumer_sync_pr_check_summaries(token: str) -> list[dict[str, Any]]:
    """Summarize check runs on the sync PR head for ``named_consumer_gate_status``."""
    pr = api_client.fetch_pull_request(CONSUMER_REPO, CONSUMER_SYNC_PR, token)
    head = pr.get("head", {}).get("sha") if isinstance(pr.get("head"), dict) else None
    if not isinstance(head, str) or not head:
        raise RuntimeError(f"pull request head sha missing for {CONSUMER_REPO}#{CONSUMER_SYNC_PR}")
    summaries: list[dict[str, Any]] = []
    for run in api_client.fetch_commit_check_runs(CONSUMER_REPO, head, token):
        if run.get("head_sha") != head:
            continue
        summaries.append(
            {
                "name": run.get("name"),
                "conclusion": run.get("conclusion"),
                "status": run.get("status"),
            }
        )
    return summaries


def require_named_consumer_gate_success(token: str) -> list[dict[str, Any]]:
    """Return check summaries when the named consumer gate is green; else raise."""
    checks = consumer_sync_pr_check_summaries(token)
    status = named_consumer_gate_status(checks)
    if status == "success":
        return checks
    matched = [check for check in checks if is_named_consumer_check(_check_display_name(check))]
    raise NamedConsumerGateError(
        f"named consumer gate {status!r} on {CONSUMER_REPO}#{CONSUMER_SYNC_PR}; "
        f"matched={matched!r}"
    )
