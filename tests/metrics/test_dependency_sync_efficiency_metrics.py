import json
from datetime import UTC, datetime

import pytest
from scripts.consumer_sync import dependency_sync_efficiency_metrics as metrics


def test_incomplete_window_is_unknown_not_a_baseline_pass():
    report = metrics.calculate(
        {"collection": {"window_complete": False, "failures": ["workflow runs unavailable"]}},
        datetime(2026, 1, 10, tzinfo=UTC),
    )
    assert report["advisory_slo"]["state"] == "unknown"


def test_complete_empty_window_can_pass_baseline():
    report = metrics.calculate(
        {"collection": {"window_complete": True}}, datetime(2026, 1, 10, tzinfo=UTC)
    )
    assert report["advisory_slo"]["state"] == "baseline-pass"


def test_fixture_classifies_all_generated_lanes_and_excludes_collab_admin():
    report = metrics.calculate(
        {
            "collection": {"history_complete": False, "limitations": ["fixture window"]},
            "pulls": [
                {
                    "repo": "stranske/App",
                    "number": 1,
                    "author": "renovate[bot]",
                    "head_ref": "renovate/x",
                    "state": "merged",
                    "source_commit": "a",
                },
                {
                    "repo": "stranske/App",
                    "number": 2,
                    "head_ref": "sync/workflows-a",
                    "state": "open",
                    "updated_at": "2026-01-01T00:00:00Z",
                    "source_commit": "a",
                },
                {
                    "repo": "stranske/App",
                    "number": 3,
                    "head_ref": "deps/sync-dev-versions-a",
                    "state": "closed",
                    "body": "Supersedes #1",
                    "source_commit": "b",
                },
                {
                    "repo": "stranske/Collab-Admin",
                    "number": 4,
                    "head_ref": "sync/workflows-a",
                    "state": "open",
                },
            ],
            "workflow_runs": [{"head_sha": "a"}, {"head_sha": "a"}],
        },
        datetime(2026, 1, 10, tzinfo=UTC),
    )
    result = report["metrics"]
    assert result["lane_counts"] == {
        "dependency-bot": 1,
        "sync-generated": 1,
        "dev-tool-sync": 1,
        "traditional": 0,
    }
    assert result["generated_prs"] == 3
    assert result["stale"]["sync-generated"] == 1
    assert result["replacement"]["dev-tool-sync"] == 1
    assert "collab_admin_excluded" not in result
    assert "Collab-Admin" not in metrics.markdown(report)
    assert result["source_change_to_consumer_pr_amplification"] == {"a": 2, "b": 1}
    assert result["actions_runs_per_source_change"]["a"] == 2
    assert result["avoidable_replacements_per_repo_batch"] == {"stranske/App/b": 1}
    assert report["advisory_slo"]["breaches"]["avoidable_replacements_per_repo_batch"] is True
    assert report["collection"]["history_complete"] is False


def test_labels_accepts_mapping_and_string_shapes():
    assert metrics.labels({"labels": [{"name": "Dependencies"}, "sync", None]}) == {
        "dependencies",
        "sync",
    }


def test_stale_and_replacement_rate_counts_one_pr_once():
    report = metrics.calculate(
        {
            "pulls": [
                {
                    "repo": "stranske/App",
                    "number": 1,
                    "head_ref": "sync/workflows-a",
                    "state": "open",
                    "updated_at": "2026-01-01T00:00:00Z",
                    "body": "Supersedes #0",
                }
            ]
        },
        datetime(2026, 1, 10, tzinfo=UTC),
    )
    assert report["metrics"]["stale_or_replacement_numerator"] == 1
    assert report["metrics"]["stale_or_replacement_rate"] == 1.0


def test_stale_or_replacement_rate_breaches_at_five_percent_boundary():
    report = metrics.calculate(
        {
            "pulls": [
                {
                    "repo": "stranske/App",
                    "number": number,
                    "head_ref": f"sync/workflows-{number}",
                    "state": "closed" if number < 3 else "merged",
                    "body": "Supersedes #0" if number < 3 else "",
                }
                for number in range(1, 41)
            ]
        },
        datetime(2026, 1, 10, tzinfo=UTC),
    )
    assert report["metrics"]["stale_or_replacement_rate"] == 0.05
    assert report["advisory_slo"]["breaches"]["stale_or_replacement_rate"] is True


def test_fingerprint_ignores_generation_timestamp_but_tracks_material_evidence():
    snapshot = {
        "collection": {},
        "pulls": [
            {
                "repo": "stranske/App",
                "number": 1,
                "head_ref": "sync/workflows-a",
                "state": "open",
                "updated_at": "2026-01-10T00:00:00Z",
                "check_failure_cluster": ["Gate"],
            }
        ],
    }
    first = metrics.calculate(snapshot, datetime(2026, 1, 10, tzinfo=UTC))
    second = metrics.calculate(snapshot, datetime(2026, 1, 11, tzinfo=UTC))
    assert metrics.fingerprint(first) == metrics.fingerprint(second)
    # A number inside the same result is not material (#6043): Health 83 edits
    # the latest tracker comment instead of posting another one.
    snapshot["pulls"][0]["check_failure_cluster"] = ["Gate", "Python Tests"]
    same_result = metrics.calculate(snapshot, datetime(2026, 1, 11, tzinfo=UTC))
    assert metrics.fingerprint(same_result) == metrics.fingerprint(second)
    # A change in collection status changes the result and the fingerprint.
    snapshot["collection"] = {"window_complete": True}
    changed = metrics.calculate(snapshot, datetime(2026, 1, 11, tzinfo=UTC))
    assert changed["advisory_slo"]["state"] != second["advisory_slo"]["state"]
    assert metrics.fingerprint(changed) != metrics.fingerprint(second)


def test_markdown_includes_denominators_limits_and_threshold_breach():
    report = metrics.calculate(
        {
            "collection": {"limitations": ["last 100 PRs per repo"]},
            "pulls": [
                {
                    "repo": "stranske/App",
                    "number": number,
                    "head_ref": f"sync/workflows-{number}",
                    "state": "open",
                    "updated_at": "2026-01-01T00:00:00Z",
                }
                for number in range(41)
            ],
        },
        datetime(2026, 1, 10, tzinfo=UTC),
    )
    text = metrics.markdown(report)
    assert report["advisory_slo"]["state"] == "unknown"
    assert any(report["advisory_slo"]["breaches"].values())
    assert "Generated PRs: **41**" in text
    assert "Complete GitHub history: **false**" in text
    assert "last 100 PRs per repo" in text


def test_weekly_event_counts_use_reporting_window_timestamps():
    report = metrics.calculate(
        {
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
                    "state": "open",
                    "created_at": "2026-01-05T00:00:00Z",
                    "updated_at": "2026-01-05T00:00:00Z",
                    "source_commit": "a",
                },
                {
                    "repo": "stranske/App",
                    "number": 2,
                    "head_ref": "sync/workflows-b",
                    "state": "merged",
                    "created_at": "2025-12-01T00:00:00Z",
                    "merged_at": "2026-01-06T00:00:00Z",
                    "source_commit": "b",
                },
                {
                    "repo": "stranske/App",
                    "number": 3,
                    "head_ref": "sync/workflows-old",
                    "state": "closed",
                    "created_at": "2025-11-01T00:00:00Z",
                    "closed_at": "2025-11-02T00:00:00Z",
                    "updated_at": "2026-01-09T00:00:00Z",
                    "source_commit": "c",
                },
            ],
        },
        datetime(2026, 1, 10, tzinfo=UTC),
    )
    assert report["metrics"]["created"]["sync-generated"] == 1
    assert report["metrics"]["merged"]["sync-generated"] == 1
    assert report["metrics"]["closed"]["sync-generated"] == 0
    assert report["metrics"]["generated_prs"] == 1


def test_markdown_lists_avoidable_replacement_breach_keys():
    report = metrics.calculate(
        {
            "pulls": [
                {
                    "repo": "stranske/App",
                    "number": 1,
                    "head_ref": "sync/workflows-a",
                    "state": "closed",
                    "body": "Supersedes #0",
                    "source_commit": "batch-1",
                }
            ]
            + [
                {
                    "repo": "stranske/App",
                    "number": number,
                    "head_ref": f"sync/workflows-{number}",
                    "state": "merged",
                    "source_commit": f"ok-{number}",
                }
                for number in range(2, 41)
            ],
        },
        datetime(2026, 1, 10, tzinfo=UTC),
    )
    text = metrics.markdown(report)
    assert report["advisory_slo"]["breaches"]["avoidable_replacements_per_repo_batch"] is True
    assert "Avoidable replacement repository/batches: **1**" in text
    assert "Avoidable replacement: stranske/App/batch-1 (1)" in text
    assert "Stale/replacement rate:" in text


def test_stable_delivery_convergence_counts_timeline_and_lifecycle_evidence():
    report = metrics.calculate(
        {
            "period": {
                "kind": "trailing-7-day-window",
                "start": "2026-01-03T00:00:00Z",
                "end": "2026-01-10T00:00:00Z",
            },
            "collection": {"window_complete": True},
            "pulls": [
                {
                    "repo": "stranske/App",
                    "number": 10,
                    "head_ref": "sync/workflows-candidate",
                    "state": "merged",
                    "created_at": "2026-01-04T00:00:00Z",
                    "updated_at": "2026-01-04T01:00:00Z",
                    "delivery_record": {
                        "delivery_state": "sealed",
                        "head_observed_at": "2026-01-04T00:00:00Z",
                        "review_started_at": "2026-01-04T00:05:00Z",
                        "sealed_at": "2026-01-04T00:20:00Z",
                    },
                },
                {
                    "repo": "stranske/App",
                    "number": 11,
                    "head_ref": "sync/workflows-delivery",
                    "state": "open",
                    "created_at": "2026-01-05T00:00:00Z",
                    "updated_at": "2026-01-05T01:00:00Z",
                    "delivery_record": {
                        "delivery_state": "sealed",
                        "head_observed_at": "2026-01-05T00:00:00Z",
                        "review_started_at": "2026-01-05T00:05:00Z",
                        "sealed_at": "2026-01-05T00:50:00Z",
                    },
                },
            ],
            "timeline_events": [
                {
                    "repo": "stranske/App",
                    "number": 10,
                    "event": "head_ref_force_pushed",
                    "created_at": "2026-01-04T00:02:00Z",
                },
                {
                    "repo": "stranske/App",
                    "number": 10,
                    "event": "ready_for_review",
                    "created_at": "2026-01-04T00:05:00Z",
                },
                *[
                    {
                        "repo": "stranske/App",
                        "number": 11,
                        "event": "head_ref_force_pushed",
                        "created_at": f"2026-01-05T00:0{minute}:00Z",
                    }
                    for minute in range(3)
                ],
                *[
                    {
                        "repo": "stranske/App",
                        "number": 11,
                        "event": "ready_for_review",
                        "created_at": f"2026-01-05T00:1{minute}:00Z",
                    }
                    for minute in range(2)
                ],
                {
                    "repo": "stranske/App",
                    "number": 11,
                    "event": "reviewed",
                    "submitted_at": "2026-01-05T00:20:00Z",
                },
                {
                    "repo": "stranske/App",
                    "number": 11,
                    "event": "head_ref_force_pushed",
                    "created_at": "2025-12-01T00:00:00Z",
                },
            ],
        },
        datetime(2026, 1, 10, tzinfo=UTC),
    )

    result = report["metrics"]
    assert result["stable_sync_prs_observed"] == 2
    assert result["stable_pr_force_push_events"] == 4
    assert result["stable_pr_ready_for_review_events"] == 3
    assert result["stable_pr_review_submitted_events"] == 1
    assert result["stable_force_pushes_per_pr"] == 2.0
    assert result["stable_ready_transitions_per_pr"] == 1.5
    assert result["stable_median_review_settlement_minutes"] == 30.0
    assert result["stable_median_head_to_seal_minutes"] == 35.0
    assert report["advisory_slo"]["breaches"]["stable_force_pushes_per_pr"] is True
    assert report["advisory_slo"]["breaches"]["stable_ready_transitions_per_pr"] is True
    assert report["advisory_slo"]["breaches"]["stable_median_review_settlement_minutes"] is False
    text = metrics.markdown(report)
    assert "## Stable delivery convergence" in text
    assert "stranske/App#11" in text
    assert "Complete reporting window: **true**" in text


def test_malformed_delivery_lifecycle_timestamp_does_not_abort_report():
    report = metrics.calculate(
        {
            "pulls": [
                {
                    "repo": "stranske/App",
                    "number": 12,
                    "head_ref": "sync/workflows-candidate",
                    "state": "open",
                    "delivery_record": {
                        "delivery_state": "sealed",
                        "review_started_at": "2026-01-05T00:05:00Z",
                        "sealed_at": "not-a-timestamp",
                    },
                }
            ]
        },
        datetime(2026, 1, 10, tzinfo=UTC),
    )

    churn = report["metrics"]["stable_pr_churn"]["stranske/App#12"]
    assert churn["review_settlement_minutes"] is None
    assert report["metrics"]["stable_median_review_settlement_minutes"] is None


def test_parse_time_rejects_timezone_normalization_overflow():
    assert metrics.parse_time("9999-12-31T23:59:59-14:00") is None


def test_cached_excluded_rows_cannot_contaminate_metrics_or_report():
    snapshot = {
        "pulls": [
            {
                "repo": "STRANSKE/COLLAB-ADMIN",
                "number": 42,
                "head_ref": "sync/workflows-delivery",
                "source_commit": "excluded",
            }
        ],
        "workflow_runs": [{"repo": "stranske/Collab-Admin", "head_sha": "excluded"}],
        "timeline_events": [
            {"repo": "stranske/Collab-Admin", "number": 42, "event": "head_ref_force_pushed"}
        ],
    }
    report = metrics.calculate(snapshot, datetime(2026, 1, 10, tzinfo=UTC))
    assert report["metrics"]["generated_prs"] == 0
    assert report["metrics"]["actions_runs_per_source_change"] == {}
    assert "collab_admin_excluded" not in report["metrics"]
    assert "Collab-Admin" not in metrics.markdown(report)


@pytest.mark.parametrize("eligible_failure", [None, "stranske/Template: workflow runs: timeout"])
def test_cached_excluded_failures_do_not_control_collection_state(eligible_failure):
    failures = [
        "STRANSKE/COLLAB-ADMIN: workflow runs: timeout",
        "stranske/Collab-Admin#42: timeline: unavailable",
    ]
    if eligible_failure:
        failures.append(eligible_failure)
    report = metrics.calculate(
        {"collection": {"history_complete": False, "window_complete": False, "failures": failures}},
        datetime(2026, 1, 10, tzinfo=UTC),
    )
    assert report["collection"]["failures"] == ([eligible_failure] if eligible_failure else [])
    assert report["collection"]["window_complete"] is (eligible_failure is None)
    assert report["collection"]["history_complete"] is False
    assert report["advisory_slo"]["state"] == ("unknown" if eligible_failure else "baseline-pass")
    assert "collab-admin" not in metrics.markdown(report).casefold()


def test_unexplained_incomplete_cached_window_stays_unknown():
    report = metrics.calculate(
        {"collection": {"window_complete": False, "failures": []}},
        datetime(2026, 1, 10, tzinfo=UTC),
    )
    assert report["collection"]["window_complete"] is False
    assert report["advisory_slo"]["state"] == "unknown"


# --- Renovate liveness (cohesion review A2) ---------------------------------------


def _liveness_snapshot(repos):
    return {
        "collection": {"window_complete": True},
        "period": {"start": "2026-11-23T11:15:00Z", "end": "2026-11-30T11:15:00Z"},
        **({"repos": repos} if repos is not None else {}),
        "pulls": [
            {
                "repo": "stranske/A",
                "number": 1,
                "author": "renovate[bot]",
                "head_ref": "renovate/non-major-updates",
                "created_at": "2026-11-30T08:01:00Z",
            },
            {
                "repo": "stranske/A",
                "number": 2,
                "author": "renovate[bot]",
                "head_ref": "renovate/github-actions",
                "created_at": "2026-11-30T09:01:00Z",
            },
            # Outside the window: does not count.
            {
                "repo": "stranske/B",
                "number": 3,
                "author": "renovate[bot]",
                "head_ref": "renovate/non-major-updates",
                "created_at": "2026-07-31T00:30:00Z",
                "updated_at": "2026-11-24T00:00:00Z",
            },
            # Not Renovate: does not count.
            {
                "repo": "stranske/B",
                "number": 4,
                "author": "stranske",
                "head_ref": "fix/x",
                "created_at": "2026-11-25T00:00:00Z",
            },
            {
                "repo": "stranske/Collab-Admin",
                "number": 5,
                "author": "renovate[bot]",
                "head_ref": "renovate/x",
                "created_at": "2026-11-30T08:00:00Z",
            },
        ],
    }


def test_renovate_liveness_counts_prs_per_repo_and_keeps_silent_repos_at_zero():
    report = metrics.calculate(
        _liveness_snapshot(["stranske/A", "stranske/B", "stranske/C", "stranske/Collab-Admin"]),
        datetime(2026, 11, 30, 11, 15, tzinfo=UTC),
    )
    liveness = report["metrics"]["renovate_liveness"]
    assert liveness == {
        "measured": True,
        "per_repo": {"stranske/A": 2, "stranske/B": 0, "stranske/C": 0},
        "repos_with_prs": 1,
        "repo_count": 3,
    }
    rendered = metrics.markdown(report)
    assert "## Renovate liveness" in rendered
    assert "**1 of 3**" in rendered
    assert "| stranske/A | 2 |" in rendered
    assert "Silent this window: stranske/B, stranske/C" in rendered


def test_renovate_liveness_all_repos_live_has_no_silent_line():
    report = metrics.calculate(
        _liveness_snapshot(["stranske/A"]), datetime(2026, 11, 30, 11, 15, tzinfo=UTC)
    )
    rendered = metrics.markdown(report)
    assert "**1 of 1**" in rendered
    assert "Silent this window" not in rendered


def test_renovate_liveness_without_a_repo_list_is_unmeasured_not_zero():
    report = metrics.calculate(_liveness_snapshot(None), datetime(2026, 11, 30, 11, 15, tzinfo=UTC))
    liveness = report["metrics"]["renovate_liveness"]
    assert liveness["measured"] is False
    assert liveness["repos_with_prs"] is None
    assert "**unmeasured**" in metrics.markdown(report)


# --- Renovate guard fresh-eval stuck (open) -----------------------------------------


def test_renovate_guard_fresh_eval_open_count_and_list():
    report = metrics.calculate(
        {
            "open_renovate_guard_fresh_eval": [
                {
                    "repo": "stranske/App",
                    "number": 123,
                    "guard_description": "[guard-pr:123] Health 45 Agents Guard policy changed; fresh evaluation required.",
                },
                {
                    "repo": "stranske/Workflows",
                    "number": 456,
                    "guard_description": "[guard-pr:456] Health 45 Agents Guard policy changed; fresh evaluation required.",
                },
            ]
        },
        datetime(2026, 1, 10, tzinfo=UTC),
    )
    metric = report["metrics"]["renovate_guard_fresh_eval_open"]
    assert metric["measured"] is True
    assert metric["count"] == 2
    assert len(metric["pulls"]) == 2
    text = metrics.markdown(report)
    assert 'Open Renovate PRs with guard "fresh evaluation required": **2**' in text
    assert "| Repository | PR | Guard description |" in text
    assert "| stranske/App | #123 |" in text
    assert "| stranske/Workflows | #456 |" in text


def test_renovate_guard_fresh_eval_open_without_key_is_unmeasured():
    report = metrics.calculate({}, datetime(2026, 1, 10, tzinfo=UTC))
    metric = report["metrics"]["renovate_guard_fresh_eval_open"]
    assert metric["measured"] is False
    assert metric["count"] is None
    assert metric["pulls"] == []
    text = metrics.markdown(report)
    assert "**unmeasured**" in text
    assert "| Repository |" not in text


def test_renovate_guard_fresh_eval_open_incomplete_scan_is_unmeasured():
    report = metrics.calculate(
        {
            "collection": {
                "guard_scan_complete": False,
                "failures": ["some-repo: guard status: API error"],
            },
            "open_renovate_guard_fresh_eval": [
                {
                    "repo": "stranske/App",
                    "number": 123,
                    "guard_description": "[guard-pr:123] Health 45 Agents Guard policy changed; fresh evaluation required.",
                }
            ],
        },
        datetime(2026, 1, 10, tzinfo=UTC),
    )
    metric = report["metrics"]["renovate_guard_fresh_eval_open"]
    assert metric["measured"] is False
    assert metric["count"] is None
    assert metric["pulls"] == []
    assert "**unmeasured**" in metrics.markdown(report)


def test_renovate_guard_fresh_eval_open_complete_scan_with_zero_is_measured():
    report = metrics.calculate(
        {
            "collection": {"guard_scan_complete": True},
            "open_renovate_guard_fresh_eval": [],
        },
        datetime(2026, 1, 10, tzinfo=UTC),
    )
    metric = report["metrics"]["renovate_guard_fresh_eval_open"]
    assert metric["measured"] is True
    assert metric["count"] == 0
    assert metric["pulls"] == []


def test_lane_for_owner_excluded_and_dependency_branch_heuristics():
    assert metrics.lane_for({"repo": "stranske/Collab-Admin"}) == "owner-excluded"
    assert (
        metrics.lane_for({"repo": "stranske/App", "head_ref": "dependabot/npm_x", "labels": []})
        == "dependency-bot"
    )


def test_exception_fingerprint_honors_explicit_value():
    pr = {"exception_fingerprint": "  explicit-id  ", "check_failure_cluster": ["Gate"]}
    assert metrics.exception_fingerprint(pr) == "explicit-id"


def test_timestamped_snapshot_counts_closed_in_reporting_window():
    report = metrics.calculate(
        {
            "period": {"start": "2026-01-03T00:00:00Z", "end": "2026-01-10T00:00:00Z"},
            "pulls": [
                {
                    "repo": "stranske/App",
                    "number": 1,
                    "head_ref": "sync/workflows-a",
                    "state": "closed",
                    "created_at": "2025-12-01T00:00:00Z",
                    "closed_at": "2026-01-05T00:00:00Z",
                }
            ],
        },
        datetime(2026, 1, 10, tzinfo=UTC),
    )
    assert report["metrics"]["closed"]["sync-generated"] == 1


def test_stable_sync_timeline_counts_matching_repo_number_only():
    events = [
        {
            "repo": "stranske/App",
            "number": 7,
            "event": "head_ref_force_pushed",
            "created_at": "2026-01-05T00:00:00Z",
        },
        {
            "repo": "stranske/App",
            "number": 99,
            "event": "head_ref_force_pushed",
            "created_at": "2026-01-05T00:00:00Z",
        },
        {
            "repo": "stranske/Collab-Admin",
            "number": 7,
            "event": "head_ref_force_pushed",
            "created_at": "2026-01-05T00:00:00Z",
        },
    ]
    report = metrics.calculate(
        {
            "pulls": [
                {
                    "repo": "stranske/App",
                    "number": 7,
                    "head_ref": "sync/workflows-candidate",
                    "state": "open",
                }
            ],
            "timeline_events": events,
        },
        datetime(2026, 1, 10, tzinfo=UTC),
    )
    assert report["metrics"]["stable_sync_prs_observed"] == 1
    assert report["metrics"]["stable_pr_force_push_events"] == 1


def test_owner_excluded_stable_sync_pull_and_timeline_stay_out_of_metrics():
    snapshot = {
        "pulls": [
            {
                "repo": "stranske/Collab-Admin",
                "number": 7,
                "head_ref": "sync/workflows-delivery",
                "state": "open",
            }
        ],
        "timeline_events": [
            {
                "repo": "stranske/Collab-Admin",
                "number": 7,
                "event": "head_ref_force_pushed",
                "created_at": "2026-01-05T00:00:00Z",
            }
        ],
    }
    report = metrics.calculate(snapshot, datetime(2026, 1, 10, tzinfo=UTC))
    assert report["metrics"]["generated_prs"] == 0
    assert report["metrics"]["stable_sync_prs_observed"] == 0
    assert report["metrics"]["stable_pr_force_push_events"] == 0
    assert metrics.stable_sync_key(snapshot["pulls"][0]) is None


def test_period_dict_backfills_start_end_when_missing():
    report = metrics.calculate(
        {
            "period": {"kind": "trailing-7-day-window"},
            "pulls": [],
        },
        datetime(2026, 1, 10, 12, 0, tzinfo=UTC),
    )
    period = report["metrics"]["period"]
    assert period["start"].endswith("Z")
    assert period["end"].endswith("Z")


def test_renovate_guard_markdown_omits_table_when_count_is_zero():
    report = metrics.calculate(
        {"collection": {"guard_scan_complete": True}, "open_renovate_guard_fresh_eval": []},
        datetime(2026, 1, 10, tzinfo=UTC),
    )
    section = metrics.renovate_guard_fresh_eval_open_lines(
        report["metrics"]["renovate_guard_fresh_eval_open"]
    )
    assert len(section) == 1
    assert "| Repository |" not in "\n".join(section)
    assert "| Repository |" not in metrics.markdown(report)


def test_main_writes_json_markdown_and_prints_fingerprint(tmp_path, capsys, monkeypatch):
    import sys

    payload = {"collection": {"window_complete": True}, "pulls": []}
    input_path = tmp_path / "in.json"
    json_out = tmp_path / "out.json"
    md_out = tmp_path / "out.md"
    input_path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "dependency_sync_efficiency_metrics.py",
            "--input",
            str(input_path),
            "--json-out",
            str(json_out),
            "--markdown-out",
            str(md_out),
            "--now",
            "2026-01-10T00:00:00Z",
        ],
    )
    assert metrics.main() == 0
    assert json_out.exists() and md_out.exists()
    assert "fingerprint=" in capsys.readouterr().out
