"""Tests for scripts/user_review_report.py."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from scripts import repo_review_coordinator as coordinator
from scripts import repo_review_notify as notify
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


_REVIEW_PUBLISHER_AUTHOR: dict[str, Any] = {
    "__typename": "Bot",
    "login": "github-actions",
}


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
    author: dict[str, Any] | None = _REVIEW_PUBLISHER_AUTHOR,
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
    author_payload = dict(author) if author is not None else None

    if fixed_point or wrong_point or unclear_point:
        thread_comments: list[dict[str, Any]] = [
            {
                "body": f"{marker}\nPoint on PR #{number}",
                "createdAt": ts,
                "author": author_payload,
            }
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
        comments.append(
            {
                "body": f"No problems found.\n\n{marker}",
                "createdAt": ts,
                "author": author_payload,
            }
        )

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
                                {
                                    "body": f"{marker}\nPoint 1",
                                    "createdAt": "2026-12-20T10:00:00Z",
                                    "author": dict(_REVIEW_PUBLISHER_AUTHOR),
                                }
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
                                {
                                    "body": f"{marker}\nPoint 2",
                                    "createdAt": "2026-12-20T10:00:00Z",
                                    "author": dict(_REVIEW_PUBLISHER_AUTHOR),
                                },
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
                                {
                                    "body": f"{marker}\nPoint 3",
                                    "createdAt": "2026-12-20T10:00:00Z",
                                    "author": dict(_REVIEW_PUBLISHER_AUTHOR),
                                },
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
                                {
                                    "body": f"{marker}\nPoint 4",
                                    "createdAt": "2026-12-20T10:00:00Z",
                                    "author": dict(_REVIEW_PUBLISHER_AUTHOR),
                                }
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
            "comments": {
                "nodes": [
                    {
                        "body": f"No problems found.\n\n{marker}",
                        "author": dict(_REVIEW_PUBLISHER_AUTHOR),
                    }
                ]
            },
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

    # The JSON status also comes from the total, not from the last product (5/40 alone).
    json_exit_code = user_review_report.main(
        ["--fleet", "--json", "--registry", str(registry_path)],
        runner=runner,
    )
    report = json.loads(capsys.readouterr().out)
    assert json_exit_code == 0
    assert report["repos"]["stranske/Product-C"]["reviewed_prs"] == 5
    assert report["total"]["reviewed_prs"] == 40
    assert report["total"]["status"] == "PASS"
    assert report["status"] == "PASS"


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


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        pytest.param(
            "Thanks, fixed in abc1234: invalid dates are rejected",
            (True, False, False, False),
            id="early-fix",
        ),
        pytest.param(
            "Thanks for reporting this edge case. Fixed: invalid dates are now rejected.",
            (True, False, False, False),
            id="late-fix",
        ),
        pytest.param(
            "Thanks for catching this regression. Fixed in abc123 to restore the intended behavior.",
            (True, False, False, False),
            id="late-fix-restores-intended-behavior",
        ),
        pytest.param(
            "Thanks for catching this regression. Fixed in abc123 to restore the expected behavior.",
            (True, False, False, False),
            id="late-fix-restores-expected-behavior",
        ),
        pytest.param(
            "No worries, fixed in abc123 to restore the intended behavior.",
            (True, False, False, False),
            id="affirmative-fix-after-reassurance",
        ),
        pytest.param(
            "Restored intended behavior; fixed in abc123.",
            (True, False, False, False),
            id="affirmative-fix-after-behavior",
        ),
        pytest.param(
            "This is a false positive.",
            (False, True, False, False),
            id="wrong-only",
        ),
        pytest.param(
            "We should discuss this in a follow-up.",
            (False, False, False, True),
            id="unclear",
        ),
    ],
)
def test_fixed_reply_mentioning_invalid_is_a_code_change(
    reply: str, expected: tuple[bool, bool, bool, bool]
) -> None:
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
                    "body": reply,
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
    assert result == expected


@pytest.mark.parametrize(
    "reply",
    [
        "False positive: intended behavior, nothing needs to be changed.",
        "Not a bug; already handled by the guard.",
        "Won't fix - nothing updated.",
        "Disagree, no change needed; existing test already addressed this.",
        "Not fixed because this is intended behavior.",
        "This is intended behavior; nothing needs to be changed.",
        "This is expected behavior; it wasn't updated.",
        "The guard was updated last week. This is a false positive.",
    ],
)
def test_false_positive_with_fix_verb_is_wrong(reply: str) -> None:
    thread = {
        "isResolved": True,
        "isOutdated": False,
        "comments": {
            "nodes": [
                {
                    "body": f"{user_review_report.USER_REVIEW_MARKER}\nPoint 1",
                    "createdAt": "2026-12-27T10:00:00Z",
                },
                {"body": reply, "createdAt": "2026-12-27T10:35:00Z"},
            ]
        },
    }
    result = user_review_report.classify_thread(
        thread,
        pr_state="MERGED",
        merged_at=user_review_report._parse_iso("2026-12-27T12:00:00Z"),
        commit_times=[datetime(2026, 12, 27, 10, 30, tzinfo=UTC)],
    )
    assert result.answered_as_wrong is True
    assert result.answered_with_code_change is False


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
                    "author": dict(_REVIEW_PUBLISHER_AUTHOR),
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
                    "author": dict(_REVIEW_PUBLISHER_AUTHOR),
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
                            {
                                "body": f"{marker}\nInline point",
                                "createdAt": "2026-12-27T10:00:05Z",
                                "author": dict(_REVIEW_PUBLISHER_AUTHOR),
                            }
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


@pytest.mark.parametrize("write_to_file", [False, True], ids=["stdout", "file"])
def test_fleet_json_and_next_run_asks_again(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    write_to_file: bool,
) -> None:
    """Fleet --json reports unreadable status on first failure and succeeds when the next run asks again."""
    registry = {"repos": [{"repo": "stranske/Product-A", "status": "active"}]}
    registry_path = tmp_path / "repo_review_registry.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")
    output_path = tmp_path / "reports" / "user-review-report.json"
    args = ["--fleet", "--json", "--registry", str(registry_path)]
    if write_to_file:
        args.extend(["--output", str(output_path)])

    def read_report() -> dict[str, Any]:
        stdout = capsys.readouterr().out
        if write_to_file:
            assert stdout == ""
            return json.loads(output_path.read_text(encoding="utf-8"))
        return json.loads(stdout)

    exit_fail = user_review_report.main(args, runner=lambda _args: "")
    fail_out = read_report()
    assert exit_fail == 1
    assert fail_out["status"] == "NOT READABLE"
    assert fail_out["unreadable"][0]["repo"] == "stranske/Product-A"

    # Next run queries GitHub again and succeeds without caching the prior failure.
    calls = 0

    def healthy_runner(_args: list[str]) -> str:
        nonlocal calls
        calls += 1
        return _graphql_page([])

    exit_ok = user_review_report.main(args, runner=healthy_runner)
    ok_out = read_report()
    assert exit_ok == 0
    assert calls == 1
    assert ok_out["status"] == "IN_PROGRESS"
    assert ok_out["unreadable"] == []


def test_user_review_report_output_option_writes_clean_json_to_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--output writes machine-readable JSON to PATH without mixing it into stdout/stderr."""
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
    out_path = tmp_path / "nested" / "user-review-report.json"

    exit_code = user_review_report.main(
        ["--repo", "stranske/Workflows", "--json", "--output", str(out_path)],
        runner=lambda _args: empty_graphql,
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert captured.out == ""
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["reviewed_prs"] == 0
    assert payload["limit"] == 40
    assert payload["status"] == "IN_PROGRESS"


def _write_minimal_converged(output_dir: Path, repo: str) -> None:
    safe = repo.replace("/", "__")
    path = output_dir / "round2" / safe / "converged.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"schema_version": "v1", "repo": repo, "converged_candidates": []}),
        encoding="utf-8",
    )


def _write_minimal_docs_drift(cmd: list[str]) -> None:
    out = Path(cmd[cmd.index("--out") + 1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "generated_on": "2026-12-28T00:00:00Z",
                "total_docs_scanned": 0,
                "total_drift_instances": 0,
                "total_accurate_instances": 0,
                "total_errors": 0,
                "by_repo": [],
            }
        )
        + "\n",
        encoding="utf-8",
    )


def test_weekly_review_prints_the_user_review_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Coordinator runs user_review_report before preflight and notifier prints the line.

    When the report succeeds, the owner's weekly packet includes the status,
    verdict meaning, and counts. When the report fails, any stale prior file is
    removed first, the packet says ``not measured``, and the coordinator exit
    code is unchanged. With ``--repos`` the report does not run.
    """
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    monkeypatch.setenv("HOME", str(home_dir))
    monkeypatch.setattr(notify, "display_notification", lambda **_kwargs: None)

    steward_root = tmp_path / "steward"
    registry_path = steward_root / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text("{}\n", encoding="utf-8")
    (steward_root / "config" / "source_of_truth_docs.yml").write_text(
        "repos: {}\n", encoding="utf-8"
    )
    fleet_report_cli = steward_root / "scripts" / "user_review_report.py"
    fleet_report_cli.parent.mkdir(parents=True)
    fleet_report_cli.write_text(
        "import argparse\n"
        "parser = argparse.ArgumentParser()\n"
        "parser.add_argument('--fleet', action='store_true')\n"
        "parser.add_argument('--json', action='store_true')\n"
        "parser.add_argument('--output')\n"
        "parser.parse_args()\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            steward_root,
            [],
            [SimpleNamespace(repo="stranske/Example", status="active", local_path="Example")],
            [],
        ),
    )
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo_with_restarts",
        lambda **kwargs: (
            _write_minimal_converged(kwargs["output_dir"], kwargs["repo"])
            or {
                "repo": kwargs["repo"],
                "round1": {"succeeded": True, "duration_seconds": 0.01},
                "round2": {"succeeded": True, "duration_seconds": 0.01},
                "body_writer": {"succeeded": True, "duration_seconds": 0.01},
                "skip_gate_fired": False,
            }
        ),
    )

    def _run_case(
        case_name: str,
        *,
        report_payload: dict[str, object] | None,
        report_succeeds: bool,
        repos: list[str] | None = None,
        seed_stale_report: bool = True,
    ) -> tuple[int, str, list[str], dict[str, tuple[list[str], int]], list[bool]]:
        output_dir = tmp_path / case_name
        output_dir.mkdir(parents=True)
        stale_report = output_dir / "user-review-report.json"
        if seed_stale_report:
            stale_report.write_text(
                json.dumps(
                    {
                        "status": "STOP",
                        "total": {
                            "reviewed_prs": 40,
                            "limit": 40,
                            "answered_with_code_change": 1,
                            "answered_as_wrong": 9,
                            "open_prs": [],
                            "status": "STOP",
                        },
                    }
                ),
                encoding="utf-8",
            )

        events: list[str] = []
        recorded_cmds: dict[str, tuple[list[str], int]] = {}
        existed_before_report: list[bool] = []

        real_archive = coordinator.archive_prior_cycle

        def tracked_archive(out_dir: Path) -> dict[str, object]:
            events.append("archive_prior_cycle")
            return real_archive(out_dir)

        def tracked_provenance(**_kwargs: object) -> dict[str, object]:
            events.append("validate_fleet_provenance")
            return {"ok": True, "checked_at": "test", "repos": []}

        def fake_run_subprocess(
            cmd: list[str], *, cwd: Path, log_path: Path, name: str, timeout: int
        ) -> coordinator.StepResult:
            events.append(name)
            recorded_cmds[name] = (cmd, timeout)
            if name == "user-review-report":
                out_file = Path(cmd[cmd.index("--output") + 1])
                existed_before_report.append(out_file.exists())
                if report_payload is not None:
                    out_file.write_text(json.dumps(report_payload, indent=2), encoding="utf-8")
                return coordinator.StepResult(
                    name=name,
                    succeeded=report_succeeds,
                    duration_seconds=0.01,
                    notes="ok" if report_succeeds else "exit 1; gh api failed",
                )
            if name == "final-evaluator":
                (output_dir / "approved-issue-queue.json").write_text(
                    json.dumps({"issues": [], "skipped": []}), encoding="utf-8"
                )
                (output_dir / "human-decision-packet.md").write_text("# Packet\n", encoding="utf-8")
            elif name == "docs-drift-scan":
                _write_minimal_docs_drift(cmd)
            elif name == "notify":
                monkeypatch.setattr("sys.argv", ["repo_review_notify.py", *cmd[2:]])
                rc_notify = notify.main()
                return coordinator.StepResult(
                    name=name, succeeded=(rc_notify == 0), duration_seconds=0.01
                )
            return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

        monkeypatch.setattr(coordinator, "archive_prior_cycle", tracked_archive)
        monkeypatch.setattr(coordinator, "validate_fleet_provenance", tracked_provenance)
        monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)

        args = SimpleNamespace(
            output_dir=str(output_dir),
            registry=str(registry_path),
            repos=repos or [],
            agents=["codex", "claude"],
            skip_preflight=False,
            skip_gitnexus_preflight=True,
            round1_timeout=30,
            round2_timeout=30,
            max_turns=1,
            disable_skip_gate=True,
            skip_auto_archive=False,
            repair_attempts=0,
            docs_drift_timeout=None,
        )
        rc = coordinator.run(args)
        packet_text = (home_dir / "Desktop" / notify.DESKTOP_FILENAME).read_text(encoding="utf-8")
        return rc, packet_text, events, recorded_cmds, existed_before_report

    # 1. Successful fleet report -> line appears in packet with PASS verdict meaning.
    rc_ok, packet_ok, events_ok, cmds_ok, existed_ok = _run_case(
        "out-ok",
        report_payload={
            "status": "PASS",
            "total": {
                "reviewed_prs": 40,
                "limit": 40,
                "points": 32,
                "answered_with_code_change": 22,
                "answered_as_wrong": 2,
                "open_prs": [],
                "status": "PASS",
            },
            "unreadable": [],
        },
        report_succeeds=True,
    )
    assert rc_ok == 0
    assert existed_ok == [False], "old user-review-report.json must be removed before running"
    assert events_ok.index("archive_prior_cycle") < events_ok.index("user-review-report")
    assert events_ok.index("user-review-report") < events_ok.index("preflight")
    # Last validate_fleet_provenance remains directly before notify.
    last_prov = len(events_ok) - 1 - events_ok[::-1].index("validate_fleet_provenance")
    assert events_ok[last_prov + 1] == "notify"

    report_cmd, report_timeout = cmds_ok["user-review-report"]
    assert report_timeout == 600
    assert "--fleet" in report_cmd
    assert "--json" in report_cmd
    assert "--output" in report_cmd
    assert report_cmd[report_cmd.index("--output") + 1].endswith("user-review-report.json")

    ok_lines = [line for line in packet_ok.splitlines() if line.startswith("user review:")]
    assert len(ok_lines) == 1
    assert "not measured" not in ok_lines[0]
    assert "PASS" in ok_lines[0]
    assert "may be widened to all product changes" in ok_lines[0]
    assert "reviewed 40/40" in ok_lines[0]
    assert "settled 40/40" in ok_lines[0]
    assert "answered with a code change: 22" in ok_lines[0]
    assert "answered as wrong: 2" in ok_lines[0]

    # 2. Failing report -> stale file removed, packet says "not measured", exit code unchanged.
    rc_fail, packet_fail, _events_fail, _cmds_fail, existed_fail = _run_case(
        "out-fail",
        report_payload=None,
        report_succeeds=False,
    )
    assert rc_fail == 0
    assert existed_fail == [False]
    fail_lines = [line for line in packet_fail.splitlines() if line.startswith("user review:")]
    assert len(fail_lines) == 1
    assert fail_lines[0].startswith("user review: not measured (")
    assert "STOP" not in fail_lines[0]

    # 3. Focused --repos run -> report does not run and stale file is not printed as measured.
    rc_focused, packet_focused, events_focused, _cmds_focused, _existed_focused = _run_case(
        "out-focused",
        report_payload=None,
        report_succeeds=True,
        repos=["stranske/Example"],
    )
    assert rc_focused == 0
    assert "user-review-report" not in events_focused
    focused_lines = [
        line for line in packet_focused.splitlines() if line.startswith("user review:")
    ]
    assert len(focused_lines) == 1
    assert focused_lines[0].startswith("user review: not measured (")


def test_unreadable_products_are_named_in_the_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When products cannot be read, the packet line names every unreadable product."""
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    monkeypatch.setenv("HOME", str(home_dir))
    monkeypatch.setattr(notify, "display_notification", lambda **_kwargs: None)

    output_dir = tmp_path / "out"
    output_dir.mkdir()
    queue_path = output_dir / "approved-issue-queue.json"
    queue_path.write_text(json.dumps({"issues": [], "skipped": []}), encoding="utf-8")
    _write_minimal_converged(output_dir, "stranske/Example")

    report_path = output_dir / "user-review-report.json"
    report_path.write_text(
        json.dumps(
            {
                "status": "NOT READABLE",
                "total": {
                    "reviewed_prs": 25,
                    "limit": 40,
                    "points": 14,
                    "answered_with_code_change": 10,
                    "answered_as_wrong": 1,
                    "open_prs": ["stranske/App#7 Open PR", "stranske/App#8 Open PR"],
                    "unreadable_repos": [
                        ["stranske/Product-Alpha", "API rate limit exceeded"],
                    ],
                    "status": "NOT READABLE",
                },
                "unreadable": [
                    {"repo": "stranske/Product-Alpha", "error": "API rate limit exceeded"},
                    {"repo": "stranske/Product-Beta", "error": "comments list was cut off"},
                ],
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "sys.argv",
        [
            "repo_review_notify.py",
            "--output-dir",
            str(output_dir),
            "--queue",
            str(queue_path),
            "--user-review-report",
            str(report_path),
        ],
    )
    assert notify.main() == 0

    packet = (home_dir / "Desktop" / notify.DESKTOP_FILENAME).read_text(encoding="utf-8")
    lines = [line for line in packet.splitlines() if line.startswith("user review:")]
    assert len(lines) == 1
    line = lines[0]
    assert "NOT READABLE" in line
    assert "reviewed 25/40" in line
    assert "settled 23/40" in line
    assert "answered with a code change: 10" in line
    assert "answered as wrong: 1" in line
    assert "stranske/Product-Alpha" in line
    assert "stranske/Product-Beta" in line
    assert line.count("stranske/Product-Alpha") == 1


def test_notify_user_review_verdict_meanings_and_stale_report(tmp_path: Path) -> None:
    """Every #6171 verdict meaning is stated verbatim and stale/missing files print not measured."""
    for status, expected_phrase in (
        ("PASS", "may be widened to all product changes"),
        (
            "STOP",
            "the rule in #6171 says: switch off with USER_REVIEW_ENABLED=false; "
            "nothing does this by itself",
        ),
        ("HOLD", "stays as it is"),
    ):
        report_path = tmp_path / f"{status.lower()}.json"
        report_path.write_text(
            json.dumps(
                {
                    "status": status,
                    "total": {
                        "reviewed_prs": 40,
                        "limit": 40,
                        "answered_with_code_change": 15,
                        "answered_as_wrong": 2,
                        "open_prs": [],
                        "status": status,
                    },
                }
            ),
            encoding="utf-8",
        )
        summary = notify.load_user_review_report(report_path)
        line = notify.format_user_review_line(summary)
        assert line.startswith(f"user review: {status} ({expected_phrase})")
        assert "\n" not in line

    # Missing file -> not measured with reason
    missing_line = notify.format_user_review_line(
        notify.load_user_review_report(tmp_path / "does-not-exist.json")
    )
    assert missing_line.startswith("user review: not measured (")
    assert "missing" in missing_line

    # Stale file (older than max age) -> not measured with reason
    stale_path = tmp_path / "stale.json"
    stale_path.write_text(
        json.dumps(
            {
                "status": "PASS",
                "total": {
                    "reviewed_prs": 40,
                    "limit": 40,
                    "answered_with_code_change": 25,
                    "answered_as_wrong": 0,
                    "open_prs": [],
                    "status": "PASS",
                },
            }
        ),
        encoding="utf-8",
    )
    old_ts = (datetime.now(tz=UTC) - timedelta(days=5)).timestamp()
    os.utime(stale_path, (old_ts, old_ts))
    stale_line = notify.format_user_review_line(notify.load_user_review_report(stale_path))
    assert stale_line.startswith("user review: not measured (")
    assert "stale" in stale_line

    # Report predating archived prior cycle -> not measured with reason
    out_dir = tmp_path / "archived-check"
    archived_converged = (
        out_dir / "archive" / "2026-12-27" / "round2" / "stranske__A" / "converged.json"
    )
    archived_converged.parent.mkdir(parents=True)
    archived_converged.write_text("{}", encoding="utf-8")
    older_report = out_dir / "user-review-report.json"
    older_report.write_text(stale_path.read_text(encoding="utf-8"), encoding="utf-8")
    earlier_ts = (datetime.now(tz=UTC) - timedelta(hours=2)).timestamp()
    os.utime(older_report, (earlier_ts, earlier_ts))
    predated_line = notify.format_user_review_line(
        notify.load_user_review_report(older_report, output_dir=out_dir)
    )
    assert predated_line.startswith("user review: not measured (")
    assert "archived" in predated_line


def test_coordinator_invokes_real_user_review_report_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Coordinator invokes the real scripts/user_review_report.py CLI and produces a report."""
    repo_root = Path(__file__).resolve().parents[2]
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    monkeypatch.setenv("HOME", str(home_dir))
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    monkeypatch.setattr(notify, "display_notification", lambda **_kwargs: None)

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_gh = fake_bin / "gh"
    fake_gh.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        "args = sys.argv[1:]\n"
        "if args[:2] == ['repo', 'view']:\n"
        "    print('stranske/Workflows')\n"
        "elif args[:2] == ['api', 'graphql']:\n"
        "    print(json.dumps({\n"
        "        'data': {\n"
        "            'repository': {\n"
        "                'pullRequests': {\n"
        "                    'pageInfo': {'hasNextPage': False, 'endCursor': None},\n"
        "                    'nodes': [],\n"
        "                }\n"
        "            }\n"
        "        }\n"
        "    }))\n"
        "else:\n"
        "    sys.stderr.write(f'unexpected gh args: {args!r}\\n')\n"
        "    sys.exit(1)\n",
        encoding="utf-8",
    )
    fake_gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}")

    output_dir = tmp_path / "out-real-cli"
    output_dir.mkdir()
    stale_report = output_dir / "user-review-report.json"
    stale_report.write_text(
        json.dumps(
            {
                "status": "STOP",
                "reviewed_prs": 40,
                "limit": 40,
                "answered_with_code_change": 1,
                "answered_as_wrong": 9,
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            repo_root,
            [],
            [SimpleNamespace(repo="stranske/Example", status="active", local_path="Example")],
            [],
        ),
    )
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo_with_restarts",
        lambda **kwargs: (
            _write_minimal_converged(kwargs["output_dir"], kwargs["repo"])
            or {
                "repo": kwargs["repo"],
                "round1": {"succeeded": True, "duration_seconds": 0.01},
                "round2": {"succeeded": True, "duration_seconds": 0.01},
                "body_writer": {"succeeded": True, "duration_seconds": 0.01},
                "skip_gate_fired": False,
            }
        ),
    )
    monkeypatch.setattr(
        coordinator,
        "validate_fleet_provenance",
        lambda **_kwargs: {"ok": True, "checked_at": "test", "repos": []},
    )

    real_run_subprocess = coordinator.run_subprocess
    user_review_results: list[coordinator.StepResult] = []

    def hybrid_run_subprocess(
        cmd: list[str], *, cwd: Path, log_path: Path, name: str, timeout: int
    ) -> coordinator.StepResult:
        if name == "user-review-report":
            result = real_run_subprocess(
                cmd, cwd=cwd, log_path=log_path, name=name, timeout=timeout
            )
            user_review_results.append(result)
            return result
        if name == "final-evaluator":
            (output_dir / "approved-issue-queue.json").write_text(
                json.dumps({"issues": [], "skipped": []}), encoding="utf-8"
            )
            (output_dir / "human-decision-packet.md").write_text("# Packet\n", encoding="utf-8")
        elif name == "docs-drift-scan":
            _write_minimal_docs_drift(cmd)
        elif name == "notify":
            monkeypatch.setattr("sys.argv", ["repo_review_notify.py", *cmd[2:]])
            rc_notify = notify.main()
            return coordinator.StepResult(
                name=name, succeeded=(rc_notify == 0), duration_seconds=0.01
            )
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "run_subprocess", hybrid_run_subprocess)

    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(repo_root / "config" / "repo_review_registry.json"),
        repos=[],
        agents=["codex", "claude"],
        skip_preflight=False,
        skip_gitnexus_preflight=True,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=1,
        disable_skip_gate=True,
        skip_auto_archive=False,
        repair_attempts=0,
        docs_drift_timeout=None,
    )
    rc = coordinator.run(args)
    assert rc == 0
    assert len(user_review_results) == 1
    assert user_review_results[0].succeeded, (
        f"real user_review_report.py CLI failed: {user_review_results[0].notes}\n"
        f"{(output_dir / 'logs' / 'coordinator' / 'user-review-report.log').read_text(encoding='utf-8')}"
    )

    assert stale_report.is_file(), "real CLI must replace user-review-report.json"
    payload = json.loads(stale_report.read_text(encoding="utf-8"))
    stats = payload["total"] if isinstance(payload.get("total"), dict) else payload
    assert (payload.get("status") or stats.get("status")) == "IN_PROGRESS"
    assert stats["reviewed_prs"] == 0

    packet = (home_dir / "Desktop" / notify.DESKTOP_FILENAME).read_text(encoding="utf-8")
    lines = [line for line in packet.splitlines() if line.startswith("user review:")]
    assert len(lines) == 1
    assert "not measured" not in lines[0]
    assert "IN_PROGRESS" in lines[0]
    assert "reviewed 0/40" in lines[0]


def test_build_user_review_report_cmd_tracks_cli_fleet_support(tmp_path: Path) -> None:
    """Coordinator passes --fleet only when user_review_report.py advertises --fleet."""
    out_path = tmp_path / "user-review-report.json"

    missing_root = tmp_path / "missing-script"
    missing_root.mkdir()
    missing_cmd = coordinator.build_user_review_report_cmd(missing_root, out_path)
    assert "--fleet" not in missing_cmd
    assert missing_cmd[-3:] == ["--json", "--output", str(out_path)]

    single_repo_root = tmp_path / "single-repo"
    single_script = single_repo_root / "scripts" / "user_review_report.py"
    single_script.parent.mkdir(parents=True)
    single_script.write_text(
        "import argparse\n"
        "parser = argparse.ArgumentParser(formatter_class=argparse.RawTextHelpFormatter)\n"
        "parser.add_argument(\n"
        "    '--repo',\n"
        "    help='Single repository mode.\\n--fleet is not supported yet.',\n"
        ")\n"
        "parser.add_argument('--json', action='store_true')\n"
        "parser.add_argument('--output')\n"
        "parser.parse_args()\n",
        encoding="utf-8",
    )
    single_cmd = coordinator.build_user_review_report_cmd(single_repo_root, out_path)
    assert "--fleet" not in single_cmd
    assert single_cmd[-3:] == ["--json", "--output", str(out_path)]

    failing_help_root = tmp_path / "failing-help"
    failing_help_script = failing_help_root / "scripts" / "user_review_report.py"
    failing_help_script.parent.mkdir(parents=True)
    failing_help_script.write_text(
        "import sys\n" "print('  --fleet  ignored on nonzero exit')\n" "sys.exit(1)\n",
        encoding="utf-8",
    )
    failing_help_cmd = coordinator.build_user_review_report_cmd(failing_help_root, out_path)
    assert "--fleet" not in failing_help_cmd

    fleet_root = tmp_path / "fleet-repo"
    fleet_script = fleet_root / "scripts" / "user_review_report.py"
    fleet_script.parent.mkdir(parents=True)
    fleet_script.write_text(
        "import argparse\n"
        "from pathlib import Path\n"
        "parser = argparse.ArgumentParser()\n"
        f"if Path.cwd().resolve() == Path({str(fleet_root.resolve())!r}):\n"
        "    parser.add_argument('--fleet', action='store_true')\n"
        "parser.add_argument('--json', action='store_true')\n"
        "parser.add_argument('--output')\n"
        "parser.parse_args()\n",
        encoding="utf-8",
    )
    fleet_cmd = coordinator.build_user_review_report_cmd(fleet_root, out_path)
    assert "--fleet" in fleet_cmd
    assert fleet_cmd[-4:] == ["--fleet", "--json", "--output", str(out_path)]


def test_machine_marker_detection_avoids_backtracking_and_handles_edge_cases() -> None:
    """Machine marker detection stays linear on repeated hyphens and ignores plain comments."""
    assert user_review_report._is_machine_reply("<!-- test-reversal-notice:v1 head=abc1234 -->")
    assert user_review_report._is_machine_reply("<!-- meta:issue:6503 -->")
    assert user_review_report._is_machine_reply("<!-- keepalive_marker -->")
    assert user_review_report._is_machine_reply("<!-- foo > <!-- test-reversal-notice:v1 -->")
    assert not user_review_report._is_machine_reply("<!-- note -->")
    assert not user_review_report._is_machine_reply("<!-- hello world -->")
    assert not user_review_report._is_machine_reply("<!--0-" + "--" * 500)
    assert user_review_report._is_machine_reply("<!--0-" + "--" * 500 + "-->")


def test_non_publisher_marker_cannot_displace_first_forty_or_fabricate_pass() -> None:
    """Quoted markers from non-publishers cannot enter the first 40 or turn AWAITING ANSWERS into PASS."""
    marker = user_review_report.USER_REVIEW_MARKER
    base = datetime(2026, 12, 27, 1, 0, tzinfo=UTC)

    genuine_merged = [
        _make_reviewed_pr(
            i,
            review_time=base + timedelta(hours=i),
            state="MERGED",
            fixed_point=(i <= 20),
            repo="stranske/Product-A",
        )
        for i in range(1, 40)
    ]
    genuine_open_40th = _make_reviewed_pr(
        40,
        review_time=base + timedelta(hours=40),
        state="OPEN",
        fixed_point=False,
        repo="stranske/Product-A",
    )

    # Spoofed PRs with earlier timestamps must not displace PR #40.
    spoof_comment_user = {
        "number": 901,
        "title": "Human quotes marker in PR comment",
        "state": "MERGED",
        "repo": "stranske/Product-A",
        "updatedAt": "2026-12-27T01:30:00Z",
        "mergedAt": "2026-12-27T01:30:00Z",
        "comments": {
            "nodes": [
                {
                    "body": f"Quoting {marker} in a discussion.",
                    "createdAt": "2026-12-27T01:05:00Z",
                    "author": {"__typename": "User", "login": "stranske"},
                }
            ]
        },
        "reviews": {"nodes": []},
        "commits": {"nodes": []},
        "reviewThreads": {"nodes": []},
    }
    spoof_review_user = {
        "number": 902,
        "title": "Human quotes marker in review body",
        "state": "MERGED",
        "repo": "stranske/Product-A",
        "updatedAt": "2026-12-27T01:31:00Z",
        "mergedAt": "2026-12-27T01:31:00Z",
        "comments": {"nodes": []},
        "reviews": {
            "nodes": [
                {
                    "state": "COMMENTED",
                    "submittedAt": "2026-12-27T01:06:00Z",
                    "body": f"{marker}\n**Location:** `src/app.py:1`",
                    "author": {"__typename": "User", "login": "github-actions"},
                }
            ]
        },
        "commits": {"nodes": []},
        "reviewThreads": {"nodes": []},
    }
    spoof_thread_other_bot = _make_reviewed_pr(
        903,
        review_time=base + timedelta(minutes=7),
        author={"__typename": "Bot", "login": "chatgpt-codex-connector"},
        state="MERGED",
        fixed_point=True,
        repo="stranske/Product-A",
    )
    spoof_deleted_author = _make_reviewed_pr(
        904,
        review_time=base + timedelta(minutes=8),
        author=None,
        state="MERGED",
        fixed_point=True,
        repo="stranske/Product-A",
    )
    spoof_missing_typename = _make_reviewed_pr(
        905,
        review_time=base + timedelta(minutes=9),
        author={"login": "github-actions"},
        state="MERGED",
        fixed_point=True,
        repo="stranske/Product-A",
    )

    all_prs = [
        spoof_comment_user,
        spoof_review_user,
        spoof_thread_other_bot,
        spoof_deleted_author,
        spoof_missing_typename,
        *genuine_merged,
        genuine_open_40th,
    ]

    selected = user_review_report.select_reviewed_prs(all_prs, limit=40, count_from=base)
    selected_numbers = [pr["number"] for pr in selected]
    assert selected_numbers == list(range(1, 41))

    stats = user_review_report.collect_review_stats(all_prs, limit=40, count_from=base)
    assert stats.reviewed_prs == 40
    assert stats.points == 20
    assert stats.answered_with_code_change == 20
    assert stats.status == "AWAITING ANSWERS"
    assert stats.open_prs == ("stranske/Product-A#40 PR 40",)


def test_non_publisher_marked_items_on_reviewed_pr_are_ignored() -> None:
    """Non-publisher threads, reviews, and comments on a genuinely reviewed PR do not count."""
    marker = user_review_report.USER_REVIEW_MARKER
    count_from = datetime(2026, 12, 27, 0, 0, tzinfo=UTC)
    bot_author = {"__typename": "Bot", "login": "github-actions"}

    pr = {
        "number": 6412,
        "title": "Authenticate review markers",
        "state": "MERGED",
        "updatedAt": "2026-12-27T13:00:00Z",
        "mergedAt": "2026-12-27T12:00:00Z",
        "comments": {
            "nodes": [
                {
                    "body": f"Earlier discussion citing {marker}",
                    "createdAt": "2026-12-27T08:00:00Z",
                    "author": {"__typename": "User", "login": "reviewer"},
                },
                {
                    "body": f"No problems found.\n\n{marker}",
                    "createdAt": "2026-12-27T10:00:00Z",
                    "author": {"login": "github-actions[bot]"},
                },
            ]
        },
        "reviews": {
            "nodes": [
                {
                    "state": "COMMENTED",
                    "submittedAt": "2026-12-27T09:00:00Z",
                    "body": f"{marker}\n**Location:** `scripts/foo.py:10`",
                    "author": {"__typename": "User", "login": "github-actions[bot]"},
                },
                {
                    "state": "COMMENTED",
                    "submittedAt": "2026-12-27T10:05:00Z",
                    "body": f"User review found 1 point.\n\n{marker}",
                    "author": bot_author,
                },
            ]
        },
        "commits": {"nodes": [{"commit": {"committedDate": "2026-12-27T10:30:00Z"}}]},
        "reviewThreads": {
            "nodes": [
                {
                    "id": "t-codex",
                    "isResolved": True,
                    "isOutdated": True,
                    "comments": {
                        "nodes": [
                            {
                                "body": f"Authenticate {marker} before trusting it.",
                                "createdAt": "2026-12-27T09:30:00Z",
                                "author": {
                                    "__typename": "Bot",
                                    "login": "chatgpt-codex-connector",
                                },
                            },
                            {
                                "body": "Fixed in follow-up commit.",
                                "createdAt": "2026-12-27T10:35:00Z",
                                "author": {"__typename": "User", "login": "stranske"},
                            },
                        ]
                    },
                },
                {
                    "id": "t-real",
                    "isResolved": True,
                    "isOutdated": False,
                    "comments": {
                        "nodes": [
                            {
                                "body": f"{marker}\nReal finding",
                                "createdAt": "2026-12-27T10:05:00Z",
                                "author": bot_author,
                            },
                            {
                                "body": "Fixed in follow-up commit.",
                                "createdAt": "2026-12-27T10:35:00Z",
                                "author": {"__typename": "User", "login": "stranske"},
                            },
                        ]
                    },
                },
            ]
        },
    }

    assert user_review_report.pr_review_date(pr, count_from=count_from) == datetime(
        2026, 12, 27, 10, 0, tzinfo=UTC
    )
    stats = user_review_report.collect_review_stats([pr], limit=40, count_from=count_from)
    assert stats.reviewed_prs == 1
    assert stats.points == 1
    assert stats.answered_with_code_change == 1


def test_fetch_reviewed_prs_queries_author_identity_and_filters_untrusted_markers() -> None:
    """fetch_reviewed_prs queries author identity on comments/reviews/threads and filters non-publishers."""
    marker = user_review_report.USER_REVIEW_MARKER
    count_from = datetime(2026, 12, 27, 0, 0, tzinfo=UTC)
    captured_queries: list[str] = []

    spoofed_pr = {
        "number": 10,
        "title": "Spoofed comment only",
        "state": "MERGED",
        "updatedAt": "2026-12-27T10:00:00Z",
        "mergedAt": "2026-12-27T10:00:00Z",
        "comments": {
            "nodes": [
                {
                    "body": f"Quoting {marker}",
                    "createdAt": "2026-12-27T09:00:00Z",
                    "author": {"__typename": "User", "login": "stranske"},
                }
            ]
        },
        "reviews": {"nodes": []},
        "commits": {"nodes": []},
        "reviewThreads": {"nodes": []},
    }
    genuine_pr = _make_reviewed_pr(
        11,
        review_time=datetime(2026, 12, 27, 9, 30, tzinfo=UTC),
        state="MERGED",
        repo="stranske/Product-A",
    )

    def runner(args: list[str]) -> str:
        captured_queries.append(_extract_gh_vars(args)["query"])
        return _graphql_page([spoofed_pr, genuine_pr])

    prs = user_review_report.fetch_reviewed_prs(
        "stranske",
        "Product-A",
        count_from=count_from,
        runner=runner,
    )
    assert [pr["number"] for pr in prs] == [11]
    assert len(captured_queries) == 1
    query = captured_queries[0]
    comments_block = query.split("comments(last: 100)", 1)[1].split("reviews(first: 100)", 1)[0]
    reviews_block = query.split("reviews(first: 100)", 1)[1].split("commits(last: 100)", 1)[0]
    threads_block = query.split("reviewThreads(first: 100)", 1)[1]
    for block in (comments_block, reviews_block, threads_block):
        assert "__typename" in block
        assert "login" in block
