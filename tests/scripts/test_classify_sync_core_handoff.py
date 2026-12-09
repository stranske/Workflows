from scripts.consumer_sync.classify_sync_core_handoff import (
    classify_sync_core_handoff_consumer,
    extract_sync_core_handoff_fingerprint,
)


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
