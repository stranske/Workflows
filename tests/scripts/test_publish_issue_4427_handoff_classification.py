from __future__ import annotations

from unittest.mock import patch

from scripts.consumer_sync import publish_issue_4427_handoff_classification as publisher


def test_publish_dry_run_links_existing_trip_planner_follow_up() -> None:
    comments = [
        {
            "id": 1,
            "created_at": "2026-12-09T08:00:35Z",
            "body": (
                "<!-- sync-core/v1 handoff fp=e5f5f3fff988 -->\n"
                "Still present on stranske/trip-planner#2131 head `aa0fb2e3db3f` "
                "(round 20261209T080035Z)."
            ),
        }
    ]

    with (
        patch.object(publisher.api_client, "fetch_issue_comments", return_value=comments),
        patch.object(
            publisher,
            "resolve_trip_planner_follow_up",
            return_value="https://github.com/stranske/trip-planner/issues/2133",
        ) as follow_up,
    ):
        rendered = publisher.publish("token", dry_run=True)

    follow_up.assert_called_once_with("token")
    assert rendered.count("trip-planner/issues/2133") == 1
    assert rendered.count("sync-core/v1 handoff-classification/v1") == 1


def test_resolve_trip_planner_follow_up_returns_existing_issue() -> None:
    with patch.object(
        publisher.api_client,
        "fetch_issue",
        return_value={
            "number": 2133,
            "html_url": "https://github.com/stranske/trip-planner/issues/2133",
        },
    ):
        url = publisher.resolve_trip_planner_follow_up("token")
    assert url == "https://github.com/stranske/trip-planner/issues/2133"


def test_resolve_trip_planner_follow_up_falls_back_to_handoff_issue() -> None:
    def fetch_issue(_repo: str, number: int, _token: str) -> dict:
        if number == publisher.TRIP_PLANNER_FOLLOW_UP_ISSUE:
            raise RuntimeError("missing")
        if number == publisher.TRIP_PLANNER_HANDOFF_ISSUE:
            return {
                "number": 2131,
                "html_url": "https://github.com/stranske/trip-planner/issues/2131",
            }
        raise AssertionError(f"unexpected issue {number}")

    with patch.object(publisher.api_client, "fetch_issue", side_effect=fetch_issue):
        url = publisher.resolve_trip_planner_follow_up("token")
    assert url == "https://github.com/stranske/trip-planner/issues/2131"


def test_publish_posts_classification_comment() -> None:
    comments = [
        {
            "id": 1,
            "created_at": "2026-12-09T08:00:35Z",
            "body": (
                "<!-- sync-core/v1 handoff fp=e5f5f3fff988 -->\n"
                "Still present on stranske/trip-planner#2131 head `aa0fb2e3db3f` "
                "(round 20261209T080035Z)."
            ),
        }
    ]
    with (
        patch.object(publisher.api_client, "fetch_issue_comments", return_value=comments),
        patch.object(
            publisher,
            "resolve_trip_planner_follow_up",
            return_value="https://github.com/stranske/trip-planner/issues/2133",
        ),
        patch.object(publisher.api_client, "create_issue_comment") as post_comment,
    ):
        result = publisher.publish("token")
    post_comment.assert_called_once()
    assert result == "classification comment posted"


def test_resolve_trip_planner_follow_up_creates_when_missing() -> None:
    with (
        patch.object(publisher.api_client, "fetch_issue", side_effect=RuntimeError("missing")),
        patch.object(
            publisher.api_client,
            "create_issue",
            return_value={
                "number": 2199,
                "html_url": "https://github.com/stranske/trip-planner/issues/2199",
            },
        ) as create_issue,
    ):
        url = publisher.resolve_trip_planner_follow_up("token")

    create_issue.assert_called_once()
    assert url == "https://github.com/stranske/trip-planner/issues/2199"
