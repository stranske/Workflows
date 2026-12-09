"""Unit tests for Trend_Model_Project#6300 / Workflows#5836 acceptance evaluators."""

from __future__ import annotations

import json
from io import StringIO
from pathlib import Path

import pytest

from scripts.runner_lib import sync_consumer_pr_acceptance as scpa

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "issue_5836"
STALE_HEAD = "5865cf6757bd0123456789abcdef0123456789ab"
FRESH_HEAD = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"


def _graphql_payload(
    *,
    head_ref_oid: str,
    threads: list[dict],
) -> dict:
    return {
        "data": {
            "repository": {
                "pullRequest": {
                    "headRefOid": head_ref_oid,
                    "reviewThreads": {"nodes": threads},
                },
            },
        },
    }


def test_interop_thread_absent_passes() -> None:
    threads = [{"isResolved": False, "path": "other/file.py"}]
    assert scpa.interop_self_check_threads_satisfied(threads)


def test_interop_thread_resolved_passes() -> None:
    threads = [{"isResolved": True, "path": scpa.INTEROP_SELF_CHECK_PATH}]
    assert scpa.interop_self_check_threads_satisfied(threads)


def test_interop_thread_unresolved_fails() -> None:
    threads = [{"isResolved": False, "path": scpa.INTEROP_SELF_CHECK_PATH}]
    assert not scpa.interop_self_check_threads_satisfied(threads)


def test_head_ref_advanced_rejects_stale_prefix() -> None:
    assert not scpa.head_ref_advanced(STALE_HEAD)
    assert scpa.head_ref_advanced(FRESH_HEAD)
    assert not scpa.head_ref_advanced("")


@pytest.mark.parametrize(
    ("head", "threads", "expected_ok"),
    [
        (
            STALE_HEAD,
            [{"isResolved": False, "path": scpa.INTEROP_SELF_CHECK_PATH}],
            False,
        ),
        (
            FRESH_HEAD,
            [{"isResolved": False, "path": scpa.INTEROP_SELF_CHECK_PATH}],
            False,
        ),
        (
            FRESH_HEAD,
            [{"isResolved": True, "path": scpa.INTEROP_SELF_CHECK_PATH}],
            True,
        ),
        (FRESH_HEAD, [], True),
    ],
)
def test_evaluate_consumer_pr_graphql(
    head: str,
    threads: list[dict],
    expected_ok: bool,
) -> None:
    ok, reasons = scpa.evaluate_consumer_pr_graphql(
        _graphql_payload(head_ref_oid=head, threads=threads)
    )
    assert ok is expected_ok
    if not expected_ok:
        assert reasons


def test_evaluate_maint71_merge_log() -> None:
    good = f"merge sync {scpa.CONSUMER_PR_REF} complete\n"
    ok, reasons = scpa.evaluate_maint71_merge_log(good)
    assert ok and not reasons

    bad = f"{good}still blocked {scpa.BLOCKED_DISCUSSION_ID}\n"
    ok, reasons = scpa.evaluate_maint71_merge_log(bad)
    assert not ok
    assert any(scpa.BLOCKED_DISCUSSION_ID in reason for reason in reasons)


def test_handoff_predates_head_update() -> None:
    assert scpa.handoff_predates_head_update(
        "2026-12-09T10:00:00Z",
        "2026-12-09T12:00:00Z",
    )
    assert not scpa.handoff_predates_head_update(
        "2026-12-09T13:00:00Z",
        "2026-12-09T12:00:00Z",
    )


def test_cli_graphql_reads_stdin(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _graphql_payload(
        head_ref_oid=FRESH_HEAD,
        threads=[{"isResolved": True, "path": scpa.INTEROP_SELF_CHECK_PATH}],
    )
    monkeypatch.setattr("sys.stdin", StringIO(json.dumps(payload)))
    assert scpa.main(["graphql"]) == 0


def test_fixture_replay_still_failing_state() -> None:
    failing = json.loads((FIXTURES / "graphql_stale_unresolved.json").read_text(encoding="utf-8"))
    ok, reasons = scpa.evaluate_consumer_pr_graphql(failing)
    assert not ok
    assert len(reasons) >= 2
