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


def _pull(number: int, state: str = "merged") -> dict:
    return {
        "repo": "stranske/App",
        "number": number,
        "head_ref": f"sync/workflows-{number}",
        "state": state,
        "source_commit": f"c{number}",
    }


def _report(start: str, end: str, now: datetime, pulls: list[dict] | None = None):
    snapshot = {
        "collection": {
            "history_complete": True,
            "window_complete": True,
            "limitations": [f"window:{start}-{end}"],
        },
        "period": {"kind": "trailing-7-day-window", "start": start, "end": end},
        "pulls": pulls if pulls is not None else [_pull(1)],
    }
    return metrics.calculate(snapshot, now)


def _first_window(pulls: list[dict] | None = None):
    return _report(
        "2026-01-03T00:00:00Z",
        "2026-01-10T00:00:00Z",
        datetime(2026, 1, 10, tzinfo=UTC),
        pulls,
    )


def _second_window(pulls: list[dict] | None = None):
    return _report(
        "2026-01-10T00:00:00Z",
        "2026-01-17T00:00:00Z",
        datetime(2026, 1, 17, tzinfo=UTC),
        pulls,
    )


def test_same_result_in_a_later_window_has_the_same_fingerprint():
    first = _first_window()
    second = _second_window()

    assert first["metrics"]["period"] != second["metrics"]["period"]
    assert first["collection"]["limitations"] != second["collection"]["limitations"]
    assert first["generated_at"] != second["generated_at"]
    assert metrics.fingerprint(first) == metrics.fingerprint(second)
    assert len(metrics.fingerprint(first)) == 16


def test_numbers_moving_inside_the_same_result_keep_the_fingerprint():
    first = _first_window([_pull(1)])
    second = _second_window([_pull(1), _pull(2), _pull(3, "closed")])

    assert first["metrics"]["generated_prs"] != second["metrics"]["generated_prs"]
    assert first["advisory_slo"] == second["advisory_slo"]
    assert metrics.fingerprint(first) == metrics.fingerprint(second)


def test_change_from_met_to_missed_changes_the_fingerprint():
    met = _first_window([_pull(1)])
    over_threshold = metrics.THRESHOLDS["generated_prs"] + 1
    missed = _second_window([_pull(n) for n in range(1, over_threshold + 1)])

    assert met["advisory_slo"]["state"] == "baseline-pass"
    assert missed["advisory_slo"]["state"] == "breach"
    assert metrics.fingerprint(met) != metrics.fingerprint(missed)


def test_changed_collection_status_changes_the_fingerprint():
    complete = _first_window()
    incomplete = metrics.calculate(
        {
            "collection": {"window_complete": False, "failures": ["workflow runs unavailable"]},
            "period": complete["metrics"]["period"],
            "pulls": [_pull(1)],
        },
        datetime(2026, 1, 10, tzinfo=UTC),
    )

    assert incomplete["advisory_slo"]["state"] == "unknown"
    assert metrics.fingerprint(incomplete) != metrics.fingerprint(complete)
