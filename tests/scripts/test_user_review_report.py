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
