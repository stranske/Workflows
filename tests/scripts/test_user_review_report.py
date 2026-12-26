"""Tests for scripts/user_review_report.py."""

from __future__ import annotations

import json

import pytest
from scripts import user_review_report


def test_report_prints_zero_for_no_reviews(capsys: pytest.CaptureFixture[str]) -> None:
    """When no pull requests carry user-review threads, print the zero summary line."""
    empty_graphql = json.dumps(
        {
            "data": {
                "repository": {
                    "pullRequests": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": [],
                    }
                }
            }
        }
    )

    exit_code = user_review_report.main(
        ["--repo", "stranske/Workflows"],
        runner=lambda _args: empty_graphql,
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    first_line = captured.out.splitlines()[0]
    assert first_line == (
        "Reviewed PRs: 0/40 | points: 0 | answered with code change: 0 | "
        "answered as wrong: 0 | open on merged PRs: 0"
    )


def test_collect_review_stats_classifies_threads_and_caps_at_limit() -> None:
    """Counts code changes, wrong replies, open threads on merged PRs, and enforces the 40-PR cap."""
    marker = user_review_report.USER_REVIEW_MARKER
    pr_nodes = [
        {
            "number": 10,
            "state": "MERGED",
            "mergedAt": "2026-12-20T12:00:00Z",
            "comments": {"nodes": []},
            "commits": {
                "nodes": [
                    {"commit": {"committedDate": "2026-12-20T10:30:00Z"}},
                ]
            },
            "reviewThreads": {
                "nodes": [
                    # Outdated -> answered with code change
                    {
                        "id": "t1",
                        "isResolved": True,
                        "isOutdated": True,
                        "comments": {
                            "nodes": [
                                {"body": f"{marker}\nPoint 1", "createdAt": "2026-12-20T10:00:00Z"}
                            ]
                        },
                    },
                    # Resolved after follow-up commit -> answered with code change
                    {
                        "id": "t2",
                        "isResolved": True,
                        "isOutdated": False,
                        "comments": {
                            "nodes": [
                                {"body": f"{marker}\nPoint 2", "createdAt": "2026-12-20T10:00:00Z"},
                                {
                                    "body": "Fixed in next commit.",
                                    "createdAt": "2026-12-20T10:31:00Z",
                                },
                            ]
                        },
                    },
                    # Disputed as false positive without code change -> answered as wrong
                    {
                        "id": "t3",
                        "isResolved": True,
                        "isOutdated": False,
                        "comments": {
                            "nodes": [
                                {"body": f"{marker}\nPoint 3", "createdAt": "2026-12-20T10:00:00Z"},
                                {
                                    "body": "False positive: this is intended behavior.",
                                    "createdAt": "2026-12-20T10:15:00Z",
                                },
                            ]
                        },
                    },
                    # Unresolved on merged PR -> open on merged PRs
                    {
                        "id": "t4",
                        "isResolved": False,
                        "isOutdated": False,
                        "comments": {
                            "nodes": [
                                {"body": f"{marker}\nPoint 4", "createdAt": "2026-12-20T10:00:00Z"}
                            ]
                        },
                    },
                    # Non-user-review thread (e.g. CodeRabbit) -> ignored
                    {
                        "id": "t5",
                        "isResolved": False,
                        "isOutdated": False,
                        "comments": {
                            "nodes": [
                                {"body": "CodeRabbit comment", "createdAt": "2026-12-20T10:00:00Z"}
                            ]
                        },
                    },
                ]
            },
        },
        # Reviewed PR with "No problems found." comment counts toward reviewed_prs
        {
            "number": 11,
            "state": "MERGED",
            "mergedAt": "2026-12-21T12:00:00Z",
            "comments": {"nodes": [{"body": f"No problems found.\n\n{marker}"}]},
            "commits": {"nodes": []},
            "reviewThreads": {"nodes": []},
        },
        # Unreviewed PR is ignored
        {
            "number": 12,
            "state": "OPEN",
            "mergedAt": None,
            "comments": {"nodes": [{"body": "Regular comment"}]},
            "commits": {"nodes": []},
            "reviewThreads": {"nodes": []},
        },
    ]

    stats = user_review_report.collect_review_stats(pr_nodes, limit=40)
    assert stats.reviewed_prs == 2
    assert stats.points == 4
    assert stats.answered_with_code_change == 2
    assert stats.answered_as_wrong == 1
    assert stats.open_on_merged == 1
    assert stats.status == "IN_PROGRESS"

    # Respects explicit limit
    capped = user_review_report.collect_review_stats(pr_nodes, limit=1)
    assert capped.reviewed_prs == 1
    assert capped.points == 4


def test_classify_thread_preserves_false_positive_on_outdated_and_requires_fix_evidence() -> None:
    """Outdated locations do not erase explicit rejections or invent fixes."""
    marker = user_review_report.USER_REVIEW_MARKER
    merged_at = user_review_report._parse_iso("2026-12-20T12:00:00Z")
    commit_times = [dt for dt in [user_review_report._parse_iso("2026-12-20T10:30:00Z")] if dt]

    # Explicit false positive later outdated by another edit stays answered_as_wrong.
    outdated_false_positive = {
        "id": "t-fp-outdated",
        "isResolved": True,
        "isOutdated": True,
        "comments": {
            "nodes": [
                {"body": f"{marker}\nPoint A", "createdAt": "2026-12-20T10:00:00Z"},
                {
                    "body": "False positive: this is intended behavior.",
                    "createdAt": "2026-12-20T10:15:00Z",
                },
            ]
        },
    }
    assert user_review_report.classify_thread(
        outdated_false_positive,
        pr_state="MERGED",
        merged_at=merged_at,
        commit_times=commit_times,
    ) == (False, True, False)

    # Silent resolution on a non-outdated thread with an unrelated follow-up commit
    # is not counted as answered_with_code_change without affirmative fix evidence.
    silent_resolve = {
        "id": "t-silent",
        "isResolved": True,
        "isOutdated": False,
        "comments": {
            "nodes": [
                {"body": f"{marker}\nPoint B", "createdAt": "2026-12-20T10:00:00Z"},
            ]
        },
    }
    assert user_review_report.classify_thread(
        silent_resolve,
        pr_state="MERGED",
        merged_at=merged_at,
        commit_times=commit_times,
    ) == (False, False, False)

    # Outdated thread with no commit before merge does not count as code change before merge.
    outdated_no_commit = {
        "id": "t-no-commit",
        "isResolved": True,
        "isOutdated": True,
        "comments": {
            "nodes": [
                {"body": f"{marker}\nPoint C", "createdAt": "2026-12-20T10:00:00Z"},
            ]
        },
    }
    assert user_review_report.classify_thread(
        outdated_no_commit,
        pr_state="MERGED",
        merged_at=merged_at,
        commit_times=[],
    ) == (False, False, False)

    # Earlier pushback superseded by an explicit fix reply and follow-up commit counts as fixed.
    reversed_to_fix = {
        "id": "t-reversed",
        "isResolved": True,
        "isOutdated": False,
        "comments": {
            "nodes": [
                {"body": f"{marker}\nPoint D", "createdAt": "2026-12-20T10:00:00Z"},
                {"body": "False positive at first glance.", "createdAt": "2026-12-20T10:10:00Z"},
                {"body": "Actually fixed in commit abc1234.", "createdAt": "2026-12-20T10:35:00Z"},
            ]
        },
    }
    assert user_review_report.classify_thread(
        reversed_to_fix,
        pr_state="MERGED",
        merged_at=merged_at,
        commit_times=commit_times,
    ) == (True, False, False)


def test_report_fails_loudly_on_graphql_errors(capsys: pytest.CaptureFixture[str]) -> None:
    """GraphQL errors and non-object payloads must exit non-zero instead of reporting zero."""
    error_payload = json.dumps({"errors": [{"message": "API rate limit exceeded"}]})

    exit_code = user_review_report.main(
        ["--repo", "stranske/Workflows"],
        runner=lambda _args: error_payload,
    )
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "API rate limit exceeded" in captured.err
    assert captured.out == ""

    exit_code_non_object = user_review_report.main(
        ["--repo", "stranske/Workflows"],
        runner=lambda _args: "[]",
    )
    captured_non_object = capsys.readouterr()

    assert exit_code_non_object == 1
    assert "JSON object" in captured_non_object.err
    assert captured_non_object.out == ""


def test_user_review_stats_pass_hold_and_stop_rules() -> None:
    """Status reflects the 20-pass, <8-stop, and >1-in-5-wrong-stop rules over 40 PRs."""
    passing = user_review_report.UserReviewStats(
        reviewed_prs=40, limit=40, points=30, answered_with_code_change=20, answered_as_wrong=6
    )
    assert passing.status == "PASS"

    hold = user_review_report.UserReviewStats(
        reviewed_prs=40, limit=40, points=20, answered_with_code_change=12, answered_as_wrong=4
    )
    assert hold.status == "HOLD"

    stop_low_fixes = user_review_report.UserReviewStats(
        reviewed_prs=40, limit=40, points=10, answered_with_code_change=7, answered_as_wrong=0
    )
    assert stop_low_fixes.status == "STOP"

    stop_too_many_wrong = user_review_report.UserReviewStats(
        reviewed_prs=40, limit=40, points=25, answered_with_code_change=20, answered_as_wrong=6
    )
    assert stop_too_many_wrong.status == "STOP"
