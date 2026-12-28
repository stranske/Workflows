"""Tests for scripts/user_review_report.py."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from scripts import user_review_report


def _extract_gh_vars(args: list[str]) -> dict[str, str]:
    parsed: dict[str, str] = {}
    idx = 0
    while idx < len(args):
        if args[idx] in {"-F", "-f"} and idx + 1 < len(args):
            key, _, value = args[idx + 1].partition("=")
            parsed[key] = value
            idx += 2
        else:
            idx += 1
    return parsed


def _graphql_page(
    nodes: list[dict[str, Any]],
    *,
    has_next_page: bool = False,
    end_cursor: str | None = None,
) -> str:
    return json.dumps(
        {
            "data": {
                "repository": {
                    "pullRequests": {
                        "pageInfo": {
                            "hasNextPage": has_next_page,
                            "endCursor": end_cursor,
                        },
                        "nodes": nodes,
                    }
                }
            }
        }
    )


def _make_reviewed_pr(
    number: int,
    *,
    review_time: datetime,
    updated_at: datetime | None = None,
    state: str = "MERGED",
    title: str | None = None,
    fixed_point: bool = False,
    wrong_point: bool = False,
    unclear_point: bool = False,
    repo: str | None = None,
) -> dict[str, Any]:
    marker = user_review_report.USER_REVIEW_MARKER
    ts = review_time.isoformat().replace("+00:00", "Z")
    updated = (updated_at or (review_time + timedelta(hours=1))).isoformat().replace("+00:00", "Z")
    merged_at = (
        (review_time + timedelta(hours=2)).isoformat().replace("+00:00", "Z")
        if state.upper() == "MERGED"
        else None
    )

    threads: list[dict[str, Any]] = []
    commits: list[dict[str, Any]] = []
    comments: list[dict[str, Any]] = []

    if fixed_point or wrong_point or unclear_point:
        thread_comments: list[dict[str, Any]] = [
            {"body": f"{marker}\nPoint on PR #{number}", "createdAt": ts}
        ]
        if fixed_point:
            commit_ts = (review_time + timedelta(minutes=20)).isoformat().replace("+00:00", "Z")
            commits.append({"commit": {"committedDate": commit_ts}})
            thread_comments.append(
                {
                    "body": "Fixed in follow-up commit.",
                    "createdAt": (review_time + timedelta(minutes=25))
                    .isoformat()
                    .replace("+00:00", "Z"),
                }
            )
        elif wrong_point:
            thread_comments.append(
                {
                    "body": "False positive: intended behavior.",
                    "createdAt": (review_time + timedelta(minutes=15))
                    .isoformat()
                    .replace("+00:00", "Z"),
                }
            )
        elif unclear_point:
            thread_comments.append(
                {
                    "body": "Noted, will take a look later.",
                    "createdAt": (review_time + timedelta(minutes=15))
                    .isoformat()
                    .replace("+00:00", "Z"),
                }
            )
        threads.append(
            {
                "id": f"t-{number}",
                "isResolved": state.upper() != "OPEN",
                "isOutdated": False,
                "comments": {"nodes": thread_comments},
            }
        )
    else:
        comments.append({"body": f"No problems found.\n\n{marker}", "createdAt": ts})

    pr: dict[str, Any] = {
        "number": number,
        "title": title or f"PR {number}",
        "state": state,
        "updatedAt": updated,
        "mergedAt": merged_at,
        "comments": {"nodes": comments},
        "reviews": {"nodes": []},
        "commits": {"nodes": commits},
        "reviewThreads": {"nodes": threads},
    }
    if repo is not None:
        pr["repo"] = repo
    return pr


def test_report_prints_zero_for_no_reviews(capsys: pytest.CaptureFixture[str]) -> None:
    """When no pull requests carry user-review threads, print the zero summary line and IN_PROGRESS."""
    empty_graphql = _graphql_page([])

    exit_code = user_review_report.main(
        ["--repo", "stranske/Workflows"],
        runner=lambda _args: empty_graphql,
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    lines = captured.out.splitlines()
    assert lines[0] == (
        "Reviewed PRs: 0/40 | points: 0 | answered with code change: 0 | "
        "answered as wrong: 0 | unclear: 0 | open on merged PRs: 0"
    )
    assert lines[1] == "Status: IN_PROGRESS (reviewed: 0, missing: 40)"


def test_collect_review_stats_classifies_threads_and_caps_at_limit() -> None:
    """Counts code changes, wrong replies, unclear replies, open threads on merged PRs, and caps at limit."""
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
    assert stats.unclear == 0
    assert stats.open_on_merged == 1
    assert stats.status == "IN_PROGRESS"

    # Respects explicit limit (earliest review date first)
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
    ) == (False, True, False, False)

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
    ) == (False, False, False, False)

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
    ) == (False, False, False, False)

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
    ) == (True, False, False, False)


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


def test_fleet_total_decides(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Three products with 20, 15 and 5 closed reviewed PRs give 40 and a verdict from the total."""
    registry = {
        "repos": [
            {"repo": "stranske/Workflows", "status": "active"},
            {"repo": "stranske/Orchestrator", "status": "active"},
            {"repo": "stranske/Ignored-Repo", "status": "ignored"},
            {"repo": "stranske/Product-A", "status": "active"},
            {"repo": "stranske/Product-B", "status": "active"},
            {"repo": "stranske/Product-C", "status": "active"},
        ]
    }
    registry_path = tmp_path / "repo_review_registry.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")

    base = datetime(2026, 12, 27, 1, 0, tzinfo=UTC)
    repo_nodes: dict[str, list[dict[str, Any]]] = {
        "stranske/Product-A": [
            _make_reviewed_pr(
                i,
                review_time=base + timedelta(minutes=i),
                state="MERGED",
                fixed_point=(i <= 12),
            )
            for i in range(1, 21)
        ],
        "stranske/Product-B": [
            _make_reviewed_pr(
                100 + i,
                review_time=base + timedelta(hours=1, minutes=i),
                state="MERGED",
                fixed_point=(i <= 8),
            )
            for i in range(1, 16)
        ],
        "stranske/Product-C": [
            _make_reviewed_pr(
                200 + i,
                review_time=base + timedelta(hours=2, minutes=i),
                state="CLOSED",
                fixed_point=(i <= 2),
            )
            for i in range(1, 6)
        ],
    }

    queried_repos: list[str] = []

    def runner(args: list[str]) -> str:
        variables = _extract_gh_vars(args)
        full_repo = f"{variables['owner']}/{variables['repo']}"
        queried_repos.append(full_repo)
        return _graphql_page(repo_nodes[full_repo])

    exit_code = user_review_report.main(
        ["--fleet", "--registry", str(registry_path)],
        runner=runner,
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert queried_repos == [
        "stranske/Product-A",
        "stranske/Product-B",
        "stranske/Product-C",
    ]
    lines = captured.out.splitlines()
    assert any(line.startswith("stranske/Product-A: reviewed PRs: 20 ") for line in lines)
    assert any(line.startswith("stranske/Product-B: reviewed PRs: 15 ") for line in lines)
    assert any(line.startswith("stranske/Product-C: reviewed PRs: 5 ") for line in lines)
    assert any(
        line.startswith(
            "Total: Reviewed PRs: 40/40 | points: 22 | answered with code change: 22 | "
            "answered as wrong: 0 | unclear: 0 | open on merged PRs: 0"
        )
        for line in lines
    )
    assert "status: PASS" in lines[-1]


def test_default_fleet_uses_registry_not_top_up_list() -> None:
    """Fleet list comes from active config/repo_review_registry.json entries minus Workflows/Orchestrator."""
    fleet = user_review_report.load_fleet_repos()
    assert "stranske/Workflows" not in fleet
    assert "stranske/Orchestrator" not in fleet
    assert "stranske/Collab-Admin" not in fleet
    assert "stranske/Template" not in fleet
    # Manager-Diagnostics is active in repo_review_registry.json but omitted from top_up.repositories.
    assert "stranske/Manager-Diagnostics" in fleet
    assert user_review_report.load_count_from() == datetime(2026, 12, 27, 0, 0, tzinfo=UTC)


def test_first_forty_by_review_date() -> None:
    """With 45 reviews across two products and the oldest one updated last, take the 40 earliest review dates."""
    count_from = datetime(2026, 12, 27, 0, 0, tzinfo=UTC)
    # 45 reviews across two products:
    # - PR #1 (oldest review date: 2026-12-27T00:01Z) has the LATEST updatedAt (2026-12-30T23:59Z)
    #   and carries a fixed point so we can verify its inclusion in the first 40.
    # - PRs #2..#40 carry 0 points.
    # - PRs #41..#45 (the 5 newest review dates) each carry a wrong point so we can verify exclusion.
    oldest_updated_last = _make_reviewed_pr(
        1,
        review_time=count_from + timedelta(minutes=1),
        updated_at=datetime(2026, 12, 30, 23, 59, tzinfo=UTC),
        state="MERGED",
        fixed_point=True,
        repo="stranske/Product-A",
    )
    middle_a = [
        _make_reviewed_pr(
            i,
            review_time=count_from + timedelta(hours=i),
            updated_at=count_from + timedelta(hours=i, minutes=5),
            state="MERGED",
            repo="stranske/Product-A",
        )
        for i in range(2, 24)
    ]
    middle_b = [
        _make_reviewed_pr(
            i,
            review_time=count_from + timedelta(hours=i),
            updated_at=count_from + timedelta(hours=i, minutes=5),
            state="MERGED",
            repo="stranske/Product-B",
        )
        for i in range(24, 41)
    ]
    newest_five = [
        _make_reviewed_pr(
            i,
            review_time=count_from + timedelta(hours=i),
            updated_at=count_from + timedelta(hours=i, minutes=5),
            state="MERGED",
            wrong_point=True,
            repo="stranske/Product-B",
        )
        for i in range(41, 46)
    ]
    # Include a pre-cutoff PR to confirm count_from filtering works too.
    pre_cutoff = _make_reviewed_pr(
        999,
        review_time=count_from - timedelta(hours=1),
        updated_at=count_from + timedelta(hours=2),
        state="MERGED",
        wrong_point=True,
        repo="stranske/Product-A",
    )

    # Order inputs in UPDATED_AT DESC order (oldest_updated_last first, then newest_five, then middle).
    all_nodes = [
        oldest_updated_last,
        *reversed(newest_five),
        *reversed(middle_b),
        *reversed(middle_a),
        pre_cutoff,
    ]

    selected = user_review_report.select_reviewed_prs(all_nodes, limit=40, count_from=count_from)
    selected_numbers = [pr["number"] for pr in selected]
    assert len(selected) == 40
    assert selected_numbers[0] == 1
    assert set(selected_numbers) == set(range(1, 41))
    assert all(n not in selected_numbers for n in range(41, 46))
    assert 999 not in selected_numbers

    stats = user_review_report.collect_review_stats(all_nodes, limit=40, count_from=count_from)
    assert stats.reviewed_prs == 40
    assert stats.points == 1
    assert stats.answered_with_code_change == 1
    assert stats.answered_as_wrong == 0


def test_fixed_reply_mentioning_invalid_is_a_code_change() -> None:
    """A reply with a fix word among its first five words is a fix even if it mentions 'invalid'."""
    marker = user_review_report.USER_REVIEW_MARKER
    merged_at = user_review_report._parse_iso("2026-12-27T12:00:00Z")
    commit_times = [dt for dt in [user_review_report._parse_iso("2026-12-27T10:30:00Z")] if dt]

    thread = {
        "id": "t-fixed-invalid",
        "isResolved": True,
        "isOutdated": False,
        "comments": {
            "nodes": [
                {"body": f"{marker}\nPoint 1", "createdAt": "2026-12-27T10:00:00Z"},
                {
                    "body": "Thanks, fixed in abc1234: invalid dates are rejected",
                    "createdAt": "2026-12-27T10:35:00Z",
                },
            ]
        },
    }
    result = user_review_report.classify_thread(
        thread,
        pr_state="MERGED",
        merged_at=merged_at,
        commit_times=commit_times,
    )
    assert result.answered_with_code_change is True
    assert result.answered_as_wrong is False
    assert result.unclear is False

    # A reply with no fix word and no wrong phrase is counted as unclear.
    unclear_thread = {
        "id": "t-unclear",
        "isResolved": True,
        "isOutdated": False,
        "comments": {
            "nodes": [
                {"body": f"{marker}\nPoint 2", "createdAt": "2026-12-27T10:00:00Z"},
                {
                    "body": "We should discuss this in a follow-up.",
                    "createdAt": "2026-12-27T10:35:00Z",
                },
            ]
        },
    }
    unclear_result = user_review_report.classify_thread(
        unclear_thread,
        pr_state="MERGED",
        merged_at=merged_at,
        commit_times=commit_times,
    )
    assert unclear_result == (False, False, False, True)


def test_machine_notice_is_no_answer() -> None:
    """Replies carrying another tool's machine marker (such as test-reversal-notice) are ignored."""
    marker = user_review_report.USER_REVIEW_MARKER
    merged_at = user_review_report._parse_iso("2026-12-27T12:00:00Z")
    commit_times = [dt for dt in [user_review_report._parse_iso("2026-12-27T10:30:00Z")] if dt]

    thread = {
        "id": "t-machine",
        "isResolved": False,
        "isOutdated": False,
        "comments": {
            "nodes": [
                {"body": f"{marker}\nPoint 1", "createdAt": "2026-12-27T10:00:00Z"},
                {
                    "body": (
                        "<!-- test-reversal-notice:v1 head=abc1234 -->\n\n"
                        "An existing pytest assertion changed after the user review. "
                        "Restore it and answer with the test that decides the point."
                    ),
                    "createdAt": "2026-12-27T10:31:00Z",
                },
            ]
        },
    }
    result = user_review_report.classify_thread(
        thread,
        pr_state="MERGED",
        merged_at=merged_at,
        commit_times=commit_times,
    )
    assert result.answered_with_code_change is False
    assert result.answered_as_wrong is False
    assert result.unclear is False
    assert result.open_on_merged is True


def test_point_in_the_review_text_is_counted() -> None:
    """An unattached point placed in the submitted review text counts as a point without an answer."""
    marker = user_review_report.USER_REVIEW_MARKER
    count_from = datetime(2026, 12, 27, 0, 0, tzinfo=UTC)

    pr_with_review_text_point = {
        "number": 77,
        "title": "Unattached review finding",
        "state": "MERGED",
        "updatedAt": "2026-12-27T11:00:00Z",
        "mergedAt": "2026-12-27T11:00:00Z",
        "comments": {"nodes": []},
        "commits": {"nodes": []},
        "reviewThreads": {"nodes": []},
        "reviews": {
            "nodes": [
                {
                    "state": "COMMENTED",
                    "submittedAt": "2026-12-27T09:00:00Z",
                    "body": (
                        "User review found 1 point.\n\n"
                        f"{marker}\n"
                        "**Location:** `src/app.py:42`\n"
                        "**Input:** empty list\n"
                        "**What happens:** raises IndexError\n"
                        "**Rule broken:** must return empty output\n\n"
                        f"{marker}\n"
                        "<!-- user-review-head:deadbeef -->"
                    ),
                }
            ]
        },
    }

    # A review whose body only carries the summary header + tag block must not double-count
    # inline points already represented in reviewThreads.
    pr_with_inline_only_review = {
        "number": 78,
        "title": "Inline review finding",
        "state": "MERGED",
        "updatedAt": "2026-12-27T12:00:00Z",
        "mergedAt": "2026-12-27T12:00:00Z",
        "comments": {"nodes": []},
        "commits": {"nodes": []},
        "reviews": {
            "nodes": [
                {
                    "state": "COMMENTED",
                    "submittedAt": "2026-12-27T10:00:00Z",
                    "body": (
                        "User review found 1 point.\n\n"
                        f"{marker}\n"
                        "<!-- user-review-head:cafebabe -->"
                    ),
                }
            ]
        },
        "reviewThreads": {
            "nodes": [
                {
                    "id": "t-inline",
                    "isResolved": False,
                    "isOutdated": False,
                    "comments": {
                        "nodes": [
                            {"body": f"{marker}\nInline point", "createdAt": "2026-12-27T10:00:05Z"}
                        ]
                    },
                }
            ]
        },
    }

    stats = user_review_report.collect_review_stats(
        [pr_with_review_text_point, pr_with_inline_only_review],
        limit=40,
        count_from=count_from,
    )
    assert stats.reviewed_prs == 2
    assert stats.points == 2
    assert stats.answered_with_code_change == 0
    assert stats.answered_as_wrong == 0
    assert stats.unclear == 0
    assert stats.open_on_merged == 1


def test_open_pull_requests_give_no_verdict() -> None:
    """40 open reviewed PRs report all numbers so far and AWAITING ANSWERS with no verdict."""
    base = datetime(2026, 12, 27, 1, 0, tzinfo=UTC)
    open_prs = [
        _make_reviewed_pr(
            i,
            review_time=base + timedelta(minutes=i),
            state="OPEN",
            title=f"Open feature {i}",
            fixed_point=(i <= 25),
            repo="stranske/Product-A",
        )
        for i in range(1, 41)
    ]

    stats = user_review_report.collect_review_stats(open_prs, limit=40, count_from=base)
    assert stats.reviewed_prs == 40
    assert stats.points == 25
    assert stats.answered_with_code_change == 25
    assert stats.status == "AWAITING ANSWERS"
    assert len(stats.open_prs) == 40

    rendered = user_review_report.format_report(stats)
    assert "Reviewed PRs: 40/40" in rendered
    assert "points: 25" in rendered
    assert "answered with code change: 25" in rendered
    assert "AWAITING ANSWERS" in rendered
    assert "stranske/Product-A#1 Open feature 1" in rendered
    assert "stranske/Product-A#40 Open feature 40" in rendered
    for verdict in ("PASS", "HOLD", "STOP"):
        assert verdict not in rendered


def test_unreadable_product_gives_no_verdict(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Any unreadable or cut-off product prevents a verdict and prints NOT READABLE with the error."""
    registry = {
        "repos": [
            {"repo": "stranske/Product-A", "status": "active"},
            {"repo": "stranske/Product-B", "status": "active"},
            {"repo": "stranske/Product-C", "status": "active"},
        ]
    }
    registry_path = tmp_path / "repo_review_registry.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")

    base = datetime(2026, 12, 27, 1, 0, tzinfo=UTC)
    forty_closed = [
        _make_reviewed_pr(
            i,
            review_time=base + timedelta(minutes=i),
            state="MERGED",
            fixed_point=(i <= 25),
        )
        for i in range(1, 41)
    ]
    truncated_pr = _make_reviewed_pr(500, review_time=base + timedelta(hours=1), state="MERGED")
    truncated_pr["comments"]["pageInfo"] = {"hasPreviousPage": True}

    def runner(args: list[str]) -> str:
        variables = _extract_gh_vars(args)
        full_repo = f"{variables['owner']}/{variables['repo']}"
        if full_repo == "stranske/Product-A":
            return _graphql_page(forty_closed)
        if full_repo == "stranske/Product-B":
            # Empty answer for a repository must be an error, not 0 reviews.
            return ""
        # Cut-off list on Product-C must also be reported as an error.
        return _graphql_page([truncated_pr])

    exit_code = user_review_report.main(
        ["--fleet", "--registry", str(registry_path)],
        runner=runner,
    )
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "NOT READABLE" in captured.out
    assert "stranske/Product-B" in captured.out
    assert "Empty response" in captured.out
    assert "stranske/Product-C" in captured.out
    assert "comments list was cut off" in captured.out
    for verdict in ("PASS", "HOLD", "STOP"):
        assert verdict not in captured.out


def test_fetch_stops_at_count_from_and_retries_page_size_10() -> None:
    """fetch_reviewed_prs stops at first PR updated before count_from and retries oversized pages at 10."""
    count_from = datetime(2026, 12, 27, 0, 0, tzinfo=UTC)
    recent_pr = _make_reviewed_pr(
        10,
        review_time=datetime(2026, 12, 27, 8, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 27, 9, 0, tzinfo=UTC),
    )
    old_pr = _make_reviewed_pr(
        9,
        review_time=datetime(2026, 12, 26, 8, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 26, 23, 0, tzinfo=UTC),
    )

    seen_page_sizes: list[str] = []

    def runner(args: list[str]) -> str:
        variables = _extract_gh_vars(args)
        seen_page_sizes.append(variables["pageSize"])
        if variables["pageSize"] == "50":
            return json.dumps(
                {"errors": [{"message": "Something went wrong while executing your query."}]}
            )
        # hasNextPage=True should NOT cause another page fetch because old_pr < count_from.
        return _graphql_page([recent_pr, old_pr], has_next_page=True, end_cursor="cursor-2")

    prs = user_review_report.fetch_reviewed_prs(
        "stranske",
        "Product-A",
        count_from=count_from,
        runner=runner,
    )
    assert seen_page_sizes == ["50", "10"]
    assert [pr["number"] for pr in prs] == [10]


def test_fetch_rejects_null_repository_cutoff_pages_and_persistent_oversize() -> None:
    """Empty/null repository answers, page-limit cutoffs, and repeated oversize errors fail loudly."""
    count_from = datetime(2026, 12, 27, 0, 0, tzinfo=UTC)

    with pytest.raises(RuntimeError, match="Empty repository answer"):
        user_review_report.fetch_reviewed_prs(
            "stranske",
            "Missing-Repo",
            count_from=count_from,
            runner=lambda _args: json.dumps({"data": {"repository": None}}),
        )

    # Page limit reached while hasNextPage is still True -> cut off error.
    recent_pr = _make_reviewed_pr(
        10,
        review_time=datetime(2026, 12, 27, 8, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 27, 9, 0, tzinfo=UTC),
    )
    with pytest.raises(RuntimeError, match="pullRequests list was cut off"):
        user_review_report.fetch_reviewed_prs(
            "stranske",
            "Product-A",
            count_from=count_from,
            max_pages=1,
            runner=lambda _args: _graphql_page([recent_pr], has_next_page=True, end_cursor="c2"),
        )

    # When GitHub refuses both 50 and 10 PRs as too large, give up after trying 10.
    seen_page_sizes: list[str] = []

    def always_too_large(args: list[str]) -> str:
        seen_page_sizes.append(_extract_gh_vars(args)["pageSize"])
        return json.dumps({"errors": [{"message": "Query exceeded node limit"}]})

    with pytest.raises(RuntimeError, match="node limit"):
        user_review_report.fetch_reviewed_prs(
            "stranske",
            "Huge-Repo",
            count_from=count_from,
            runner=always_too_large,
        )
    assert seen_page_sizes == ["50", "10"]


def test_fleet_json_and_next_run_asks_again(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Fleet --json reports unreadable status on first failure and succeeds when the next run asks again."""
    registry = {"repos": [{"repo": "stranske/Product-A", "status": "active"}]}
    registry_path = tmp_path / "repo_review_registry.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")

    exit_fail = user_review_report.main(
        ["--fleet", "--json", "--registry", str(registry_path)],
        runner=lambda _args: "",
    )
    fail_out = json.loads(capsys.readouterr().out)
    assert exit_fail == 1
    assert fail_out["status"] == "NOT READABLE"
    assert fail_out["unreadable"][0]["repo"] == "stranske/Product-A"

    # Next run queries GitHub again and succeeds without caching the prior failure.
    calls = 0

    def healthy_runner(_args: list[str]) -> str:
        nonlocal calls
        calls += 1
        return _graphql_page([])

    exit_ok = user_review_report.main(
        ["--fleet", "--json", "--registry", str(registry_path)],
        runner=healthy_runner,
    )
    ok_out = json.loads(capsys.readouterr().out)
    assert exit_ok == 0
    assert calls == 1
    assert ok_out["status"] == "IN_PROGRESS"
    assert ok_out["unreadable"] == []
