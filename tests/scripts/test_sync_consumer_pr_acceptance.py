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


def test_fixture_replay_satisfied_state() -> None:
    satisfied = json.loads((FIXTURES / "graphql_satisfied.json").read_text(encoding="utf-8"))
    ok, reasons = scpa.evaluate_consumer_pr_graphql(satisfied)
    assert ok and not reasons


def test_consumer_pr_acceptance_facts_stale_fixture() -> None:
    stale = json.loads((FIXTURES / "graphql_stale_unresolved.json").read_text(encoding="utf-8"))
    facts = scpa.consumer_pr_acceptance_facts(stale)
    assert facts["head_ref_oid"].startswith(scpa.STALE_HEAD_PREFIX)
    assert facts["head_ref_advanced"] is False
    assert facts["interop_threads_satisfied"] is False
    assert facts["acceptance_met"] is False
    assert facts["interop_self_check_threads"][0]["comment_url"] is not None


def test_consumer_pr_acceptance_facts_satisfied_fixture() -> None:
    satisfied = json.loads((FIXTURES / "graphql_satisfied.json").read_text(encoding="utf-8"))
    facts = scpa.consumer_pr_acceptance_facts(satisfied)
    assert facts["head_ref_advanced"] is True
    assert facts["interop_threads_satisfied"] is True
    assert facts["acceptance_met"] is True


def test_evaluate_maint71_run_requires_success() -> None:
    log = (FIXTURES / "maint71_log_good.txt").read_text(encoding="utf-8")
    ok, reasons = scpa.evaluate_maint71_run("success", log)
    assert ok and not reasons

    ok, reasons = scpa.evaluate_maint71_run("failure", log)
    assert not ok
    assert any("conclusion" in reason for reason in reasons)


def test_latest_handoff_created_at() -> None:
    comments = [
        {"body": "noise", "created_at": "2026-12-09T08:00:00Z"},
        {"body": "sync-core/v1 handoff payload", "created_at": "2026-12-09T10:00:00Z"},
        {"body": "sync-core/v1 handoff again", "created_at": "2026-12-09T11:00:00Z"},
    ]
    assert scpa.latest_handoff_created_at(comments) == "2026-12-09T11:00:00Z"
    assert scpa.latest_handoff_created_at([]) is None


def test_head_commit_updated_at_from_graphql() -> None:
    payload = json.loads((FIXTURES / "graphql_satisfied.json").read_text(encoding="utf-8"))
    assert scpa.head_commit_updated_at(payload) == "2026-12-09T14:00:00Z"


def test_evaluate_handoff_timing_passes() -> None:
    payload = json.loads((FIXTURES / "graphql_satisfied.json").read_text(encoding="utf-8"))
    comments = [{"body": "sync-core/v1 handoff", "created_at": "2026-12-09T10:00:00Z"}]
    ok, reasons, details = scpa.evaluate_handoff_timing(comments, payload)
    assert ok and not reasons
    assert details["handoff_predates_head"] is True


def test_cli_maint71_log_reads_stdin(monkeypatch: pytest.MonkeyPatch) -> None:
    log = (FIXTURES / "maint71_log_good.txt").read_text(encoding="utf-8")
    monkeypatch.setattr("sys.stdin", StringIO(log))
    assert scpa.main(["maint71-log"]) == 0


def test_cli_handoff_timing() -> None:
    assert scpa.main(["handoff-timing", "2026-12-09T10:00:00Z", "2026-12-09T12:00:00Z"]) == 0
    assert scpa.main(["handoff-timing", "2026-12-09T13:00:00Z", "2026-12-09T12:00:00Z"]) == 1


def test_handoff_jq_reads_created_at_or_createdAt() -> None:
    comments = [
        {"body": "noise", "created_at": "2026-01-01T00:00:00Z"},
        {"body": "sync-core/v1 handoff", "createdAt": "2026-12-09T10:00:00Z"},
    ]
    assert scpa.handoff_created_at_for_task_jq(comments) == "2026-12-09T10:00:00Z"


def test_acceptance_checklist_documents_two_criteria() -> None:
    assert len(scpa.ACCEPTANCE_CHECKLIST) == 2
    assert scpa.ACCEPTANCE_CHECKLIST[0]["shell_command"].startswith("gh api graphql")
    assert "maint-71-merge-sync-prs.yml" in scpa.ACCEPTANCE_CHECKLIST[1]["shell_command"]


def test_format_graphql_task_snapshot_stale_fixture() -> None:
    stale = json.loads((FIXTURES / "graphql_stale_unresolved.json").read_text(encoding="utf-8"))
    text = scpa.format_graphql_task_snapshot(stale)
    assert scpa.STALE_HEAD_PREFIX in text
    assert "isResolved=False" in text
    assert "acceptance_met: False" in text


def test_task_checklist_documents_three_pr_tasks() -> None:
    assert len(scpa.TASK_CHECKLIST) == 3
    assert scpa.TASK_CHECKLIST[0]["shell_command"].startswith("gh api graphql")
    assert "maint-71-merge-sync-prs.yml" in scpa.TASK_CHECKLIST[1]["shell_command"]
    assert "5809/comments" in scpa.TASK_CHECKLIST[2]["shell_command"]


def test_resolved_advanced_head_fixture_passes_acceptance() -> None:
    payload = json.loads(
        (FIXTURES / "graphql_resolved_advanced_head.json").read_text(encoding="utf-8")
    )
    ok, reasons = scpa.evaluate_consumer_pr_graphql(payload)
    assert ok, reasons
    facts = scpa.consumer_pr_acceptance_facts(payload)
    assert facts["interop_threads_satisfied"] is True
    assert facts["head_ref_advanced"] is True


def test_maint71_blocked_discussion_fixture_fails_log_check() -> None:
    log = (FIXTURES / "maint71_log_blocked_discussion.txt").read_text(encoding="utf-8")
    ok, reasons = scpa.evaluate_maint71_merge_log(log)
    assert not ok
    assert scpa.BLOCKED_DISCUSSION_ID in reasons[0]


def test_task1_graphql_query_matches_pr_appendix() -> None:
    appendix_query = (
        'query { repository(owner:"stranske", name:"Trend_Model_Project") { '
        "pullRequest(number:6300) { headRefOid reviewThreads(first:20) { nodes { "
        "isResolved path comments(first:1) { nodes { url } } } } } } }"
    )
    assert scpa.normalize_graphql_query(scpa.TASK_ACCEPTANCE_GRAPHQL_QUERY) == (
        scpa.normalize_graphql_query(appendix_query)
    )


def test_workflow_run_database_id_prefers_database_id_field() -> None:
    assert scpa.workflow_run_database_id({"id": 1, "database_id": 99}) == 99
    assert scpa.workflow_run_database_id({"id": 7}) == 7


def test_task_graphql_query_matches_task_checklist_fields() -> None:
    task = scpa.TASK_ACCEPTANCE_GRAPHQL_QUERY
    for fragment in (
        'repository(owner:"stranske", name:"Trend_Model_Project")',
        "pullRequest(number:6300)",
        "headRefOid",
        "reviewThreads(first:20)",
        "isResolved",
        "comments(first:1)",
    ):
        assert fragment in task
    assert "commits(last:1)" in scpa.CONSUMER_PR_ACCEPTANCE_QUERY
    assert "commits(last:1)" not in task
