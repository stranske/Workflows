import json
from pathlib import Path

from scripts.consumer_sync.classify_sync_core_handoff import (
    build_handoff_classification_body,
    classification_comment_posted,
    classify_sync_core_handoff_consumer,
    extract_sync_core_handoff_fingerprint,
    list_sync_core_handoff_rows,
    wrap_classification_comment,
)

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/issue_4427/handoff_comments.json"


def test_classify_trend_model_project_handoff() -> None:
    body = (
        "<!-- sync-core/v1 handoff fp=abc123 -->\n"
        "Still present on stranske/Trend_Model_Project#6186 head `deadbeef`."
    )
    assert classify_sync_core_handoff_consumer(body) == "trend_model_project"
    assert extract_sync_core_handoff_fingerprint(body) == "abc123"


def test_classify_trip_planner_handoff() -> None:
    body = (
        "<!-- sync-core/v1 handoff fp=e5f5f3fff988 -->\n"
        "Still present on stranske/trip-planner#2131 head `aa0fb2e3db3f`."
    )
    assert classify_sync_core_handoff_consumer(body) == "other_consumer"
    assert extract_sync_core_handoff_fingerprint(body) == "e5f5f3fff988"


def test_non_handoff_returns_none() -> None:
    assert classify_sync_core_handoff_consumer("plain comment") is None
    assert extract_sync_core_handoff_fingerprint("plain comment") is None


def test_prose_mentioning_handoff_marker_is_not_classified() -> None:
    body = "## sync-core/v1 handoff classification\nnot a real handoff"
    assert classify_sync_core_handoff_consumer(body) is None


def test_fixture_handoffs_classify_tmp_vs_trip_planner() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    rows = list_sync_core_handoff_rows(data["issue_comments"])
    assert len(rows) == 3
    assert sum(1 for row in rows if row.bucket == "trend_model_project") == 1
    assert sum(1 for row in rows if row.bucket == "other_consumer") == 2
    body = build_handoff_classification_body(
        rows,
        workflows_issue=4427,
        consumer_follow_ups={
            "trip-planner": "https://github.com/stranske/trip-planner/issues/2133"
        },
    )
    assert "Trend_Model_Project" in body
    assert "trip-planner" in body
    assert "e5f5f3fff988" in body
    assert "remaining active handoffs cite other consumers" in body
    assert "Per-handoff inventory" in body
    assert body.count("comment 900000000") == 3
    wrapped = wrap_classification_comment(body)
    assert wrapped.startswith("<!-- sync-core/v1 handoff-classification/v1 -->")
    assert not classification_comment_posted(data["issue_comments"], body)
    assert classification_comment_posted(
        data["issue_comments"] + [{"body": wrapped}],
        body,
    )
