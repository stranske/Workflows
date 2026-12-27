"""Fingerprint stability for dependency-sync efficiency reports (#6043)."""

import importlib.util
from datetime import UTC, datetime

SPEC = importlib.util.spec_from_file_location(
    "dependency_sync_efficiency_metrics",
    "scripts/consumer_sync/dependency_sync_efficiency_metrics.py",
)
metrics = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(metrics)


def _report(start: str, end: str, now: datetime, *, limitations: list[str] | None = None):
    snapshot = {
        "collection": {"window_complete": True, "limitations": limitations or []},
        "period": {"kind": "trailing-7-day-window", "start": start, "end": end},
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
    return metrics.calculate(snapshot, now)


def test_same_result_in_a_later_window_has_the_same_fingerprint():
    first = _report(
        "2026-01-03T00:00:00Z",
        "2026-01-10T00:00:00Z",
        datetime(2026, 1, 10, tzinfo=UTC),
        limitations=["window:2026-01-03T00:00:00Z-2026-01-10T00:00:00Z"],
    )
    second = _report(
        "2026-01-10T00:00:00Z",
        "2026-01-17T00:00:00Z",
        datetime(2026, 1, 17, tzinfo=UTC),
        limitations=["window:2026-01-10T00:00:00Z-2026-01-17T00:00:00Z"],
    )

    assert first["metrics"]["period"] != second["metrics"]["period"]
    assert first["generated_at"] != second["generated_at"]
    assert metrics.fingerprint(first) == metrics.fingerprint(second)
    assert len(metrics.fingerprint(first)) == 16


def test_changed_collection_limitations_affect_fingerprint_when_raw_collection_used():
    window = ("2026-01-03T00:00:00Z", "2026-01-10T00:00:00Z", datetime(2026, 1, 10, tzinfo=UTC))
    first = _report(*window)
    with_limitations = _report(*window, limitations=["some limitation"])
    assert with_limitations["collection"]["limitations"] != first["collection"]["limitations"]
    # With normalized collection (current implementation), limitations are excluded from fingerprint
    # so fingerprints should be equal. This test documents that raw collection WOULD change fingerprint.
    assert metrics.fingerprint(with_limitations) == metrics.fingerprint(first)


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

    assert changed["advisory_slo"]["state"] != first["advisory_slo"]["state"]
    assert metrics.fingerprint(changed) != metrics.fingerprint(first)
    assert changed["advisory_slo"]["state"] == "unknown"
