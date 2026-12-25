"""Fingerprint stability for dependency-sync efficiency reports (#6043)."""

import copy
import importlib.util
from datetime import UTC, datetime

SPEC = importlib.util.spec_from_file_location(
    "dependency_sync_efficiency_metrics",
    "scripts/consumer_sync/dependency_sync_efficiency_metrics.py",
)
metrics = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(metrics)


def _report(start: str, end: str, now: datetime):
    snapshot = {
        "collection": {"window_complete": True},
        "period": {"kind": "trailing-7-day-window", "start": start, "end": end},
        "pulls": [
            {
                "repo": "stranske/App",
                "number": 1,
                "head_ref": "sync/workflows-a",
                "state": "merged",
                "source_commit": "a",
                "created_at": "2026-01-07T00:00:00Z",
                "merged_at": "2026-01-08T00:00:00Z",
            }
        ],
    }
    return metrics.calculate(snapshot, now)


def test_same_result_in_a_later_window_has_the_same_fingerprint():
    now = datetime(2026, 1, 11, tzinfo=UTC)
    first_start = "2026-01-03T00:00:00Z"
    first_end = "2026-01-10T00:00:00Z"
    second_start = "2026-01-04T00:00:00Z"
    second_end = "2026-01-11T00:00:00Z"
    first = _report(first_start, first_end, now)
    second = _report(second_start, second_end, now)

    expected = copy.deepcopy(first)
    expected["metrics"]["period"].update(start=second_start, end=second_end)
    assert second == expected
    assert first["metrics"]["merged"]["sync-generated"] == 1
    assert first["advisory_slo"]["state"] == "baseline-pass"
    assert len(metrics.fingerprint(first)) == 16
    assert metrics.fingerprint(first) == metrics.fingerprint(second)

    # Exercise the collection status filter with date metadata on both reports.
    first["collection"].update(window_start=first_start, window_end=first_end)
    second["collection"].update(window_start=second_start, window_end=second_end)
    assert metrics.fingerprint(first) == metrics.fingerprint(second)


def test_fingerprint_ignores_collection_sampling_counts():
    first = _report(
        "2026-01-03T00:00:00Z", "2026-01-10T00:00:00Z", datetime(2026, 1, 10, tzinfo=UTC)
    )
    first["collection"]["pulls_scanned"] = 10
    second = copy.deepcopy(first)
    second["collection"]["pulls_scanned"] = 11

    assert metrics.fingerprint(first) == metrics.fingerprint(second)


def test_fingerprint_ignores_window_bounds_and_generation_time_only():
    # Window bounds and generation timestamps leave the fingerprint unchanged.
    # Collection status changes must still affect it.
    report = _report(
        "2026-01-03T00:00:00Z", "2026-01-10T00:00:00Z", datetime(2026, 1, 10, tzinfo=UTC)
    )
    shifted = copy.deepcopy(report)
    shifted["generated_at"] = "2026-01-17T00:00:00Z"
    shifted["metrics"]["period"] = {
        "kind": "trailing-7-day-window",
        "start": "2026-01-10T00:00:00Z",
        "end": "2026-01-17T00:00:00Z",
    }

    assert metrics.fingerprint(shifted) == metrics.fingerprint(report)

    shifted["collection"]["window_complete"] = False
    assert metrics.fingerprint(shifted) != metrics.fingerprint(report)


def test_changed_collection_limitations_change_the_fingerprint():
    first = _report(
        "2026-01-03T00:00:00Z", "2026-01-10T00:00:00Z", datetime(2026, 1, 10, tzinfo=UTC)
    )
    limited = _report(
        "2026-01-03T00:00:00Z", "2026-01-10T00:00:00Z", datetime(2026, 1, 10, tzinfo=UTC)
    )
    limited["collection"]["limitations"] = ["workflow-run history truncated"]

    assert limited["collection"]["limitations"] == ["workflow-run history truncated"]
    assert metrics.fingerprint(limited) != metrics.fingerprint(first)


def test_changed_objective_result_has_a_different_fingerprint():
    first = _report(
        "2026-01-03T00:00:00Z", "2026-01-10T00:00:00Z", datetime(2026, 1, 10, tzinfo=UTC)
    )
    changed_snapshot = {
        "collection": {"window_complete": False, "failures": ["workflow runs unavailable"]},
        "period": {
            "kind": "trailing-7-day-window",
            "start": "2026-01-03T00:00:00Z",
            "end": "2026-01-10T00:00:00Z",
        },
        "pulls": [
            {
                "repo": "stranske/App",
                "number": 1,
                "head_ref": "sync/workflows-a",
                "state": "merged",
                "source_commit": "a",
            }
        ],
    }
    changed = metrics.calculate(changed_snapshot, datetime(2026, 1, 10, tzinfo=UTC))

    assert changed["advisory_slo"]["state"] == "unknown"
    assert changed["advisory_slo"]["state"] != first["advisory_slo"]["state"]
    assert metrics.fingerprint(changed) != metrics.fingerprint(first)
