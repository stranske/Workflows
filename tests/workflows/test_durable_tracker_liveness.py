"""Offline gate: every durable tracker workflow has a Health 71 liveness assertion."""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import yaml
from scripts import check_durable_tracker_liveness
from scripts.check_durable_tracker_liveness import (
    DeadScheduleWorkflow,
    build_dead_schedule_issue_body,
    dead_schedule_marker,
    find_dead_schedules,
    is_schedule_dead,
    manage_dead_schedules,
    tracker_doc_workflows,
)

TRACKER_DOC = Path("docs/ops/DURABLE_TRACKING_ISSUES.md")
LIVENESS_CONFIG = Path("config/durable_tracker_liveness.yml")
HEALTH_71 = Path(".github/workflows/health-71-sync-health-check.yml")

EXPECTED_TRACKERS = {
    ("stranske/Workflows", "agents-weekly-metrics.yml"): (2211, 336),
    ("stranske/Counter_Risk", "agents-weekly-metrics.yml"): (499, 336),
    ("stranske/Inv-Man-Intake", "agents-weekly-metrics.yml"): (330, 336),
    ("stranske/Pension-Data", "agents-weekly-metrics.yml"): (343, 336),
    ("stranske/Workflows", "maint-82-sync-dependency-campaign.yml"): (3926, 1),
    ("stranske/Workflows", "health-83-dependency-sync-efficiency.yml"): (2897, 192),
    ("stranske/Workflows", "maint-80-langsmith-metrics-dashboard.yml"): (2415, 192),
    ("stranske/Workflows", "maint-77-model-registry-freshness.yml"): (2905, 192),
    ("stranske/Workflows", "health-84-langsmith-observability.yml"): (3123, 48),
    ("stranske/Workflows", "health-40-repo-selfcheck.yml"): (3218, 192),
}


def _configured_workflows() -> set[tuple[str, str]]:
    return check_durable_tracker_liveness._documented_liveness_workflows()


def test_every_tracked_workflow_has_a_liveness_assertion() -> None:
    documented = tracker_doc_workflows()
    configured = _configured_workflows()
    missing = sorted(documented - configured)
    extra = sorted(configured - documented)
    assert not missing, f"tracker table workflows missing liveness config: {missing}"
    assert not extra, f"liveness config has undocumented workflows: {extra}"


def test_liveness_config_has_literal_expected_tracker_contract() -> None:
    config = yaml.safe_load(LIVENESS_CONFIG.read_text(encoding="utf-8"))
    observed = {
        (str(entry.get("repo") or "stranske/Workflows"), entry["workflow"]): (
            int(entry["issue"]),
            entry.get("max_age_hours"),
        )
        for entry in config["trackers"]
    }
    assert observed == EXPECTED_TRACKERS

    campaign_issue, _ = observed[("stranske/Workflows", "maint-82-sync-dependency-campaign.yml")]
    campaign_url = f"https://github.com/stranske/Workflows/issues/{campaign_issue}"
    campaign_row = f"| [#{campaign_issue}]({campaign_url}) | Sync/Dependency campaign queue |"
    assert campaign_row in TRACKER_DOC.read_text(encoding="utf-8")


def test_consumer_metrics_tracker_uses_its_configured_repository(monkeypatch) -> None:
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_load_config",
        lambda: [
            {
                "workflow": "agents-weekly-metrics.yml",
                "issue": 499,
                "repo": "stranske/Counter_Risk",
                "max_age_hours": 336,
            }
        ],
    )
    seen: list[str] = []
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_latest_executable_run",
        lambda repo, *_args, **_kwargs: (
            seen.append(repo)
            or {"conclusion": "success", "created_at": "recent", "html_url": "https://run/recent"}
        ),
    )
    monkeypatch.setattr(check_durable_tracker_liveness, "_hours_since", lambda _created: 1.0)

    (result,) = check_durable_tracker_liveness.evaluate_trackers("stranske/Workflows", "token")

    assert result["repo"] == "stranske/Counter_Risk"
    assert seen == ["stranske/Counter_Risk"]


def test_comment_unhealthy_trackers_uses_configured_consumer_repository(monkeypatch) -> None:
    posted: list[tuple[str, int, str]] = []
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_comment_on_tracker",
        lambda repo, issue, body, _token: posted.append((repo, issue, body)),
    )

    check_durable_tracker_liveness.comment_unhealthy_trackers(
        [
            {
                "repo": "stranske/Counter_Risk",
                "issue": 499,
                "workflow": "agents-weekly-metrics.yml",
                "max_age_hours": 336,
            }
        ],
        "token",
    )

    assert posted[0][:2] == ("stranske/Counter_Risk", 499)
    assert "336h cadence" in posted[0][2]


def test_absent_run_reason_distinguishes_skipped_history_from_workflow_protection(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_gh_api",
        lambda _path, _token: {"workflow_runs": [{"conclusion": "skipped"}]},
    )

    reason = check_durable_tracker_liveness._no_executable_run_reason(
        "o/r", "workflow.yml", "token"
    )

    assert reason == "no executable run found (only skipped runs)."


def test_evaluate_trackers_classifies_event_driven_recent_stale_and_absent_runs(
    monkeypatch,
) -> None:
    trackers = [
        {"workflow": "event.yml", "issue": 1, "event_driven": True},
        {"workflow": "recent.yml", "issue": 2, "max_age_hours": 24},
        {"workflow": "stale.yml", "issue": 3, "max_age_hours": 24},
        {"workflow": "absent.yml", "issue": 4, "max_age_hours": 24},
    ]
    runs = {
        "recent.yml": {
            "conclusion": "success",
            "created_at": "recent",
            "html_url": "https://run/recent",
        },
        "stale.yml": {
            "conclusion": "failure",
            "created_at": "stale",
            "html_url": "https://run/stale",
        },
        "absent.yml": None,
    }
    monkeypatch.setattr(check_durable_tracker_liveness, "_load_config", lambda: trackers)
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_latest_executable_run",
        lambda _repo, workflow, _token, _events: runs[workflow],
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_no_executable_run_reason",
        lambda *_args, **_kwargs: ABSENT_REASON,
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_hours_since",
        lambda created: 1.0 if created == "recent" else 25.0,
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_held_zero_job_run_count",
        lambda *_args, **_kwargs: 0,
    )

    assert check_durable_tracker_liveness.evaluate_trackers("stranske/Workflows", "token") == [
        {
            "repo": "stranske/Workflows",
            "workflow": "event.yml",
            "issue": 1,
            "healthy": True,
            "reason": "event-driven workflow excluded from age-based liveness",
        },
        {
            "repo": "stranske/Workflows",
            "workflow": "recent.yml",
            "issue": 2,
            "healthy": True,
            "latest_conclusion": "success",
            "latest_created_at": "recent",
            "latest_event": None,
            "hours_since": 1.0,
            "max_age_hours": 24.0,
            "run_url": "https://run/recent",
        },
        {
            "repo": "stranske/Workflows",
            "workflow": "stale.yml",
            "issue": 3,
            "healthy": False,
            "latest_conclusion": "failure",
            "latest_created_at": "stale",
            "latest_event": None,
            "hours_since": 25.0,
            "max_age_hours": 24.0,
            "run_url": "https://run/stale",
            "held_zero_job_run_count": 0,
        },
        {
            "repo": "stranske/Workflows",
            "workflow": "absent.yml",
            "issue": 4,
            "healthy": False,
            "reason": ABSENT_REASON,
            "held_zero_job_run_count": 0,
        },
    ]


def test_absent_zero_job_hold_includes_count_in_alert(monkeypatch) -> None:
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_load_config",
        lambda: [
            {
                "workflow": "held.yml",
                "issue": 499,
                "repo": "stranske/Counter_Risk",
                "max_age_hours": 336,
            }
        ],
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness, "_latest_executable_run", lambda *_args: None
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness, "_no_executable_run_reason", lambda *_args: ABSENT_REASON
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness, "_held_zero_job_run_count", lambda *_args: 3
    )
    posted: list[tuple[str, int, str]] = []
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_comment_on_tracker",
        lambda repo, issue, body, _token: posted.append((repo, issue, body)),
    )

    (result,) = check_durable_tracker_liveness.evaluate_trackers("stranske/Workflows", "token")

    assert result["held_zero_job_run_count"] == 3
    check_durable_tracker_liveness.comment_unhealthy_trackers([result], "token")
    assert posted[0][:2] == ("stranske/Counter_Risk", 499)
    assert "Held/missed zero-job `action_required` runs: 3" in posted[0][2]


def test_metrics_staleness_detector_fires_loud_path(monkeypatch) -> None:
    """A consumer tracker stale for two cadence periods must create a loud alert."""
    stale_run = {
        "conclusion": "success",
        "created_at": "2026-08-01T06:00:00Z",
        "html_url": "https://run/stale",
    }
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_load_config",
        lambda: [
            {
                "workflow": "agents-weekly-metrics.yml",
                "issue": 499,
                "repo": "stranske/Counter_Risk",
                "max_age_hours": 336,
            }
        ],
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_latest_executable_run",
        lambda *_args, **_kwargs: stale_run,
    )
    monkeypatch.setattr(check_durable_tracker_liveness, "_hours_since", lambda _created: 337.0)
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_held_zero_job_run_count",
        lambda *_args, **_kwargs: 4,
    )
    posted: list[tuple[str, int, str]] = []
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_comment_on_tracker",
        lambda repo, issue, body, _token: posted.append((repo, issue, body)),
    )

    (result,) = check_durable_tracker_liveness.evaluate_trackers("stranske/Workflows", "token")
    assert result["healthy"] is False
    assert result["latest_created_at"] == "2026-08-01T06:00:00Z"
    assert result["held_zero_job_run_count"] == 4

    check_durable_tracker_liveness.comment_unhealthy_trackers([result], "token")
    assert posted[0][:2] == ("stranske/Counter_Risk", 499)
    assert "2026-08-01T06:00:00Z" in posted[0][2]
    assert "Held/missed zero-job `action_required` runs: 4" in posted[0][2]


def test_stale_failed_run_alert_does_not_claim_successful_write(monkeypatch) -> None:
    """A stale failed executable run must not be described as a successful write."""
    stale_failed_run = {
        "conclusion": "failure",
        "created_at": "2026-08-01T06:00:00Z",
        "html_url": "https://run/stale-failed",
    }
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_load_config",
        lambda: [
            {
                "workflow": "agents-weekly-metrics.yml",
                "issue": 499,
                "repo": "stranske/Counter_Risk",
                "max_age_hours": 336,
            }
        ],
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_latest_executable_run",
        lambda *_args, **_kwargs: stale_failed_run,
    )
    monkeypatch.setattr(check_durable_tracker_liveness, "_hours_since", lambda _created: 337.0)
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_held_zero_job_run_count",
        lambda *_args, **_kwargs: 0,
    )
    posted: list[tuple[str, int, str]] = []
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_comment_on_tracker",
        lambda repo, issue, body, _token: posted.append((repo, issue, body)),
    )

    (result,) = check_durable_tracker_liveness.evaluate_trackers("stranske/Workflows", "token")
    assert result["healthy"] is False
    assert result["latest_conclusion"] == "failure"

    check_durable_tracker_liveness.comment_unhealthy_trackers([result], "token")
    body = posted[0][2]
    assert "latest executable run is outside its" in body
    assert "336" in body and "h cadence" in body
    assert "Conclusion: failure" in body
    assert "successful write" not in body.lower()


def test_no_executable_run_reason_respects_configured_events(monkeypatch) -> None:
    seen: list[str] = []

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        seen.append(path)
        if "event=schedule" in path:
            return {"workflow_runs": [{"conclusion": "skipped"}]}
        raise AssertionError(f"unexpected event scope: {path}")

    monkeypatch.setattr(check_durable_tracker_liveness, "_gh_api", fake_gh_api)

    assert (
        check_durable_tracker_liveness._no_executable_run_reason(
            "o/r", "workflow.yml", "token", frozenset({"schedule"})
        )
        == "no executable run found (only skipped runs)."
    )
    assert seen == ["repos/o/r/actions/workflows/workflow.yml/runs?per_page=100&event=schedule"]


def test_liveness_ignores_runs_whose_comparison_step_was_skipped(monkeypatch) -> None:
    """A run that concluded without running the work step is not evidence of life.

    Health 68's debounce skips the comparison steps while the JOB still concludes
    `success`, so the bare conclusion says only that the workflow was triggered.
    Measured live 2026-08-24: the seven newest `success` runs all had this step
    `skipped`, and the newest run that actually compared had FAILED four hours
    earlier — the oracle called that healthy.

    Two runs go in: a newer `success` whose step was skipped, and an older
    `success` whose step ran. The reported age must be measured from the OLDER one.
    """
    # THE WIRING, ASSERTED AGAINST THE SHIPPED CONFIG, NOT THE MONKEYPATCHED ONE.
    # The behaviour below is exercised through a stub config, so on its own it would
    # keep passing after `require_step` was deleted from the real file -- a gate that
    # cannot notice its own disconnection. Both halves have to be here.
    shipped = yaml.safe_load(LIVENESS_CONFIG.read_text(encoding="utf-8"))
    health_68 = next(
        entry
        for entry in shipped.get("execution_liveness") or []
        if entry["workflow"] == "health-68-consumer-sync-drift.yml"
    )
    assert health_68.get("require_step") == "Compare consumer repos to templates", (
        "health-68 has no require_step in the shipped config, so in production the "
        "checker is back to reading the bare job conclusion"
    )

    newer = {
        "id": 2,
        "conclusion": "success",
        "created_at": "2026-08-24T22:18:09Z",
        "html_url": "https://run/newer",
    }
    older = {
        "id": 1,
        "conclusion": "success",
        "created_at": "2026-08-24T20:29:59Z",
        "html_url": "https://run/older",
    }
    step_conclusions = {2: "skipped", 1: "success"}

    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_load_config",
        lambda: [
            {
                "workflow": "health-68-consumer-sync-drift.yml",
                "issue": None,
                "max_age_hours": 48,
                "require_step": "Compare consumer repos to templates",
                "durable": False,
            }
        ],
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_gh_api",
        lambda path, _token: {"workflow_runs": [newer, older]},
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "run_step_conclusion",
        lambda _repo, run_id, _step, _token: step_conclusions[run_id],
    )
    ages = {"2026-08-24T22:18:09Z": 1.0, "2026-08-24T20:29:59Z": 3.0}
    monkeypatch.setattr(check_durable_tracker_liveness, "_hours_since", lambda ts: ages[ts])

    (result,) = check_durable_tracker_liveness.evaluate_trackers("stranske/Workflows", "token")

    # The bare run age still reports the NEWER run -- both numbers are published.
    assert result["latest_created_at"] == newer["created_at"]
    assert result["hours_since"] == 1.0
    # Liveness is measured from the OLDER run, the one that actually compared.
    assert result["latest_executing_created_at"] == older["created_at"]
    assert result["hours_since_executing_run"] == 3.0
    assert result["required_step_conclusion"] == "success"


def test_liveness_says_so_when_nothing_in_history_ran_the_step(monkeypatch) -> None:
    """ "Ran and compared nothing" must not be silently reported as an age.

    The fix for #3243 must not rebuild #3243 one level up: when no run in the probed
    window executed the required step, the checker has to SAY that, not fall back to
    the bare run age and look healthy.
    """
    runs = [
        {"id": n, "conclusion": "success", "created_at": f"2026-08-24T2{n}:00:00Z"}
        for n in range(3)
    ]
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_load_config",
        lambda: [
            {
                "workflow": "health-68-consumer-sync-drift.yml",
                "issue": None,
                "max_age_hours": 48,
                "require_step": "Compare consumer repos to templates",
                "durable": False,
            }
        ],
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness, "_gh_api", lambda path, _token: {"workflow_runs": runs}
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "run_step_conclusion",
        lambda _repo, _run_id, _step, _token: "skipped",
    )
    monkeypatch.setattr(check_durable_tracker_liveness, "_hours_since", lambda _ts: 0.1)

    (result,) = check_durable_tracker_liveness.evaluate_trackers("stranske/Workflows", "token")

    assert result["healthy"] is False, "0.1h since a no-op run must not read as healthy"
    assert result["hours_since_executing_run"] is None
    assert result["latest_executing_created_at"] is None
    assert "Compare consumer repos to templates" in result["reason"]
    assert "triggered, not that it executed" in result["reason"]


def test_run_step_conclusion_distinguishes_absent_from_skipped(monkeypatch) -> None:
    """`None` (no such step) and `"skipped"` (step ran, was skipped) are different facts."""
    payload = {
        "jobs": [
            {
                "name": "Validate consumer repo drift",
                "steps": [
                    {"name": "Debounce workflow_run fan-out", "conclusion": "success"},
                    {"name": "Compare consumer repos to templates", "conclusion": "skipped"},
                ],
            }
        ]
    }
    monkeypatch.setattr(check_durable_tracker_liveness, "_gh_api", lambda _p, _t: payload)

    assert (
        check_durable_tracker_liveness.run_step_conclusion(
            "o/r", 1, "Compare consumer repos to templates", "t"
        )
        == "skipped"
    )
    assert check_durable_tracker_liveness.run_step_conclusion("o/r", 1, "No Such Step", "t") is None


def test_execution_liveness_entries_are_excluded_from_tracker_doc_coverage() -> None:
    """Health 68 stays in execution_liveness, not trackers, but pins #3249 for comments.

    #2210 is a TRANSIENT drift alert Health 68 opens and closes. Listing health-68
    under `trackers:` would assert that relationship; #3249 is the execution pin.
    """
    config = yaml.safe_load(LIVENESS_CONFIG.read_text(encoding="utf-8"))
    execution_only = {str(entry["workflow"]) for entry in config.get("execution_liveness") or []}
    assert "health-68-consumer-sync-drift.yml" in execution_only

    durable = check_durable_tracker_liveness._durable_tracker_workflows()
    assert "health-68-consumer-sync-drift.yml" not in durable

    documented = tracker_doc_workflows()
    assert ("stranske/Workflows", "health-68-consumer-sync-drift.yml") in documented
    assert documented == _configured_workflows()

    entry = next(
        item
        for item in config["execution_liveness"]
        if item["workflow"] == "health-68-consumer-sync-drift.yml"
    )
    assert entry["require_step"] == "Compare consumer repos to templates"
    assert entry["issue"] == 3249


def test_health_68_failure_reaches_its_tracker(monkeypatch) -> None:
    """Stale Health 68 execution must comment on the configured liveness pin (#3249)."""
    shipped = yaml.safe_load(LIVENESS_CONFIG.read_text(encoding="utf-8"))
    entry = next(
        item
        for item in shipped["execution_liveness"]
        if item["workflow"] == "health-68-consumer-sync-drift.yml"
    )
    assert entry["issue"] == 3249

    stale_run = {
        "conclusion": "failure",
        "created_at": "2026-01-01T00:00:00Z",
        "html_url": "https://run/stale-compare",
    }

    def fake_latest(
        _repo: str,
        _workflow: str,
        _token: str,
        _allowed_events=None,
        require_step: str | None = None,
        branch: str | None = None,
    ) -> dict[str, object]:
        run = dict(stale_run)
        if require_step:
            run["required_step_conclusion"] = "failure"
        return run

    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_load_config",
        lambda: [{**entry, "durable": False}],
    )
    monkeypatch.setattr(check_durable_tracker_liveness, "_latest_executable_run", fake_latest)
    monkeypatch.setattr(check_durable_tracker_liveness, "_hours_since", lambda _ts: 72.0)
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_held_zero_job_run_count",
        lambda *_args, **_kwargs: 0,
    )
    posted: list[tuple[str, int, str]] = []
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_comment_on_tracker",
        lambda repo, issue, body, _token: posted.append((repo, issue, body)),
    )

    (result,) = check_durable_tracker_liveness.evaluate_trackers("stranske/Workflows", "token")
    assert result["healthy"] is False
    assert result["issue"] == 3249

    check_durable_tracker_liveness.comment_unhealthy_trackers([result], "token")
    assert len(posted) == 1, "stale execution must produce exactly one tracker comment"
    assert posted[0][:2] == ("stranske/Workflows", entry["issue"])
    assert "health-68-consumer-sync-drift.yml" in posted[0][2]
    assert "Compare consumer repos to templates" in posted[0][2]

    posted.clear()
    unpinned = {**result, "issue": None}
    check_durable_tracker_liveness.comment_unhealthy_trackers([unpinned], "token")
    assert posted == []


def test_health_71_invokes_durable_tracker_liveness_check() -> None:
    text = HEALTH_71.read_text(encoding="utf-8")
    assert "check_durable_tracker_liveness.py" in text
    assert "--comment-on-failure" in text


def test_model_registry_liveness_counts_only_tracker_publishing_events() -> None:
    config = yaml.safe_load(LIVENESS_CONFIG.read_text(encoding="utf-8"))
    tracker = next(
        entry
        for entry in config["trackers"]
        if entry["workflow"] == "maint-77-model-registry-freshness.yml"
    )

    assert tracker["events"] == ["schedule", "workflow_dispatch"]


def test_latest_executable_run_queries_publishing_events_before_history_limit(
    monkeypatch,
) -> None:
    seen: list[str] = []
    scheduled = {
        "event": "schedule",
        "conclusion": "success",
        "created_at": "2026-08-20T00:00:00Z",
    }
    dispatched = {
        "event": "workflow_dispatch",
        "conclusion": "success",
        "created_at": "2026-08-21T00:00:00Z",
    }

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        seen.append(path)
        if "event=schedule" in path:
            return {"workflow_runs": [scheduled]}
        if "event=workflow_dispatch" in path:
            return {"workflow_runs": [dispatched]}
        raise AssertionError(f"unfiltered run history requested: {path}")

    monkeypatch.setattr(check_durable_tracker_liveness, "_gh_api", fake_gh_api)

    latest = check_durable_tracker_liveness._latest_executable_run(
        "stranske/Workflows",
        "maint-77-model-registry-freshness.yml",
        "token",
        frozenset({"schedule", "workflow_dispatch"}),
    )

    assert latest == dispatched
    assert seen == [
        "repos/stranske/Workflows/actions/workflows/maint-77-model-registry-freshness.yml/"
        "runs?per_page=100&event=schedule&page=1",
        "repos/stranske/Workflows/actions/workflows/maint-77-model-registry-freshness.yml/"
        "runs?per_page=100&event=workflow_dispatch&page=1",
    ]


def test_latest_executable_run_paginates_event_filtered_history(monkeypatch) -> None:
    held_runs = [{"conclusion": "action_required"} for _ in range(100)]
    executable = {
        "event": "schedule",
        "conclusion": "success",
        "created_at": "2026-08-20T00:00:00Z",
    }
    seen: list[str] = []

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        seen.append(path)
        return {"workflow_runs": held_runs if path.endswith("&page=1") else [executable]}

    monkeypatch.setattr(check_durable_tracker_liveness, "_gh_api", fake_gh_api)

    latest = check_durable_tracker_liveness._latest_executable_run(
        "stranske/Workflows",
        "maint-77-model-registry-freshness.yml",
        "token",
        frozenset({"schedule"}),
    )

    assert latest == executable
    assert seen[-1].endswith("event=schedule&page=2")


def test_execution_liveness_requires_main_branch_runs(monkeypatch) -> None:
    """Health 68's required-step evidence must describe the production branch."""
    seen: list[str] = []
    run = {
        "id": 7,
        "conclusion": "success",
        "created_at": "main-run",
        "html_url": "https://run/main",
    }

    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_load_config",
        lambda: [
            {
                "workflow": "health-68-consumer-sync-drift.yml",
                "issue": None,
                "max_age_hours": 48,
                "require_step": "Compare consumer repos to templates",
                "durable": False,
            }
        ],
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_gh_api",
        lambda path, _token: seen.append(path) or {"workflow_runs": [run]},
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "run_step_conclusion",
        lambda *_args: "success",
    )
    monkeypatch.setattr(check_durable_tracker_liveness, "_hours_since", lambda _ts: 1.0)

    (result,) = check_durable_tracker_liveness.evaluate_trackers("stranske/Workflows", "token")

    assert result["healthy"] is True
    branch_filtered = [path for path in seen if "branch=main" in path]
    assert branch_filtered, "required-step lookup did not filter on the production branch"
    assert "branch=main" not in seen[0], "bare run-age lookup must stay unfiltered"
    assert all("health-68-consumer-sync-drift.yml" in path for path in branch_filtered)


def test_require_step_probe_budget_spans_paginated_history(monkeypatch) -> None:
    """A page boundary must not reset the fixed step-probe budget."""
    first_page = [
        {"id": index, "conclusion": "success", "created_at": f"first-{index}"}
        for index in range(10)
    ] + [{"conclusion": "queued"} for _ in range(90)]
    second_page = [
        {"id": 100 + index, "conclusion": "success", "created_at": f"second-{index}"}
        for index in range(100)
    ]
    seen_paths: list[str] = []
    probed: list[int] = []

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        seen_paths.append(path)
        return {"workflow_runs": second_page if path.endswith("&page=2") else first_page}

    def all_skipped(_repo: str, run_id: int, _step: str, _token: str) -> str:
        probed.append(run_id)
        return "skipped"

    monkeypatch.setattr(check_durable_tracker_liveness, "_gh_api", fake_gh_api)
    monkeypatch.setattr(check_durable_tracker_liveness, "run_step_conclusion", all_skipped)

    latest = check_durable_tracker_liveness._latest_executable_run(
        "stranske/Workflows",
        "health-68-consumer-sync-drift.yml",
        "token",
        require_step="Compare consumer repos to templates",
    )

    assert latest is None
    assert any(path.endswith("&page=2") for path in seen_paths)
    assert len(probed) == check_durable_tracker_liveness.STEP_PROBE_LIMIT


def test_require_step_probe_budget_interleaves_allowed_events(monkeypatch) -> None:
    """One noisy event stream must not starve a later configured event."""
    scheduled = [
        {"id": index, "conclusion": "success", "created_at": f"schedule-{index}"}
        for index in range(check_durable_tracker_liveness.STEP_PROBE_LIMIT)
    ]
    dispatched = [
        {
            "id": 100,
            "conclusion": "success",
            "created_at": "workflow-dispatch-newer",
        }
    ]
    probed: list[int] = []

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if "event=schedule" in path:
            return {"workflow_runs": scheduled}
        if "event=workflow_dispatch" in path:
            return {"workflow_runs": dispatched}
        raise AssertionError(f"unexpected history query: {path}")

    def step_conclusion(_repo: str, run_id: int, _step: str, _token: str) -> str:
        probed.append(run_id)
        return "success" if run_id == 100 else "skipped"

    monkeypatch.setattr(check_durable_tracker_liveness, "_gh_api", fake_gh_api)
    monkeypatch.setattr(check_durable_tracker_liveness, "run_step_conclusion", step_conclusion)

    latest = check_durable_tracker_liveness._latest_executable_run(
        "stranske/Workflows",
        "health-68-consumer-sync-drift.yml",
        "token",
        frozenset({"schedule", "workflow_dispatch"}),
        require_step="Compare consumer repos to templates",
    )

    assert latest is not None
    assert latest["id"] == 100
    assert probed[:2] == [0, 100]


def test_require_step_probe_budget_caps_inner_round_robin_pass(monkeypatch) -> None:
    """A round-robin pass with one probe left must not probe every event stream."""
    never_qualifies = [
        {"id": index, "conclusion": "success", "created_at": f"event-{index}"} for index in range(5)
    ]
    probed: list[int] = []
    monkeypatch.setattr(check_durable_tracker_liveness, "STEP_PROBE_LIMIT", 3)

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        return {"workflow_runs": never_qualifies}

    def all_skipped(_repo: str, run_id: int, _step: str, _token: str) -> str:
        probed.append(run_id)
        return "skipped"

    monkeypatch.setattr(check_durable_tracker_liveness, "_gh_api", fake_gh_api)
    monkeypatch.setattr(check_durable_tracker_liveness, "run_step_conclusion", all_skipped)

    latest = check_durable_tracker_liveness._latest_executable_run(
        "stranske/Workflows",
        "health-68-consumer-sync-drift.yml",
        "token",
        frozenset({"schedule", "workflow_dispatch", "push", "pull_request"}),
        require_step="Compare consumer repos to templates",
    )

    assert latest is None
    assert len(probed) == check_durable_tracker_liveness.STEP_PROBE_LIMIT


# An absent history is distinct from a zero-job workflow-protection hold.
ABSENT_REASON = "no workflow runs found."


def test_tracker_run_lookup_goes_through_the_sanctioned_wrapper(monkeypatch) -> None:
    """The probe must not shell out to the raw API.

    scripts/check_api_wrapper_guard.py forbids that in scripts/, and CI enforces
    it - this PR was rejected once for exactly that. Replaces an older test that
    asserted the shell-out forced GET; the wrapper owns the HTTP method now, and
    reusing it also gives this probe the pacing and backoff it never had.
    """
    seen: list[str] = []

    def fake_gh_api(path: str, token: str | None = None) -> dict[str, object]:
        seen.append(path)
        return {"workflow_runs": []}

    monkeypatch.setattr(check_durable_tracker_liveness, "_gh_api", fake_gh_api)

    assert (
        check_durable_tracker_liveness._latest_executable_run(
            "stranske/Workflows", "health-68-consumer-sync-drift.yml", "token"
        )
        is None
    )
    assert seen == [
        "repos/stranske/Workflows/actions/workflows/"
        "health-68-consumer-sync-drift.yml/runs?per_page=100"
    ]


def test_tracker_doc_table_links_match_config() -> None:
    text = TRACKER_DOC.read_text(encoding="utf-8")
    section_match = re.search(
        r"## Current durable trackers\n\n\| Issue.*?\n\|[-| ]+\n(.*?)(?:\n\n|\n### )",
        text,
        re.DOTALL,
    )
    assert section_match
    issue_to_workflow: dict[int, str] = {}
    for row in section_match.group(1).splitlines():
        issue_match = re.search(r"\[#(\d+)\]", row)
        workflow_match = re.search(r"/([^/)]+?\.yml)\)", row)
        if issue_match and workflow_match:
            issue_to_workflow[int(issue_match.group(1))] = workflow_match.group(1)
    config = yaml.safe_load(LIVENESS_CONFIG.read_text(encoding="utf-8"))
    for entry in config["trackers"]:
        issue = int(entry["issue"])
        workflow = str(entry["workflow"])
        assert issue_to_workflow.get(issue) == workflow, (
            f"config issue #{issue} maps to {workflow}, "
            f"tracker doc maps to {issue_to_workflow.get(issue)}"
        )


# --- probe robustness (added 2026-08-23) ---------------------------------
#
# The probe originally shelled to `gh` with no retry, so one GitHub SECONDARY
# rate-limit 403 -- a separate cap on rapid sequential requests, invisible to
# /rate_limit -- raised CalledProcessError and aborted the whole liveness check.
# The sweep hit the same trap. A liveness checker that dies on API noise reports
# nothing, which is the failure it exists to prevent.


def test_hold_is_named_not_just_reported_as_missing() -> None:
    """ "no executable run" is true but unactionable; name the hold and the remedy."""
    import scripts.check_durable_tracker_liveness as mod

    msg = mod._held_by_workflow_protection(True, "owner/repo", "health-68.yml")

    assert "suspicious-workflow protection" in msg
    assert "Approve and run" in msg
    assert "No REST endpoint clears it" in msg
    assert mod._held_by_workflow_protection(False, "owner/repo", "health-68.yml") == ""


DEAD_SCHEDULE_NOW = datetime(2026, 12, 27, 12, 0, 0, tzinfo=UTC)


def _schedule_run(
    created_at: str,
    conclusion: str,
    *,
    workflow: str = "nightly.yml",
    run_id: int = 1,
) -> dict[str, object]:
    return {
        "id": run_id,
        "created_at": created_at,
        "conclusion": conclusion,
        "event": "schedule",
        "path": f".github/workflows/{workflow}",
    }


def _issue_format_validator():
    path = Path(".github/scripts/issue_format.py")
    spec = importlib.util.spec_from_file_location("issue_format_dead_schedules", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _last_good_payload_from_runs(runs: list[dict[str, object]]) -> dict[str, object]:
    for run in sorted(runs, key=lambda r: str(r["created_at"]), reverse=True):
        if str(run.get("conclusion") or "") == "success":
            return {"workflow_runs": [run]}
    return {"workflow_runs": []}


def test_dead_schedule_two_failures_eight_days_without_success(monkeypatch) -> None:
    repo = "stranske/Manager-Database"
    workflow = "nightly.yml"
    failures = [
        _schedule_run("2026-12-26T06:00:00Z", "failure", workflow=workflow, run_id=2),
        _schedule_run("2026-12-25T06:00:00Z", "failure", workflow=workflow, run_id=1),
    ]

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if path.startswith(f"repos/{repo}/actions/runs?"):
            return {"workflow_runs": failures}
        if f"workflows/{workflow}/runs" in path:
            if "status=success" in path:
                return {"workflow_runs": []}
            return {"workflow_runs": failures}
        if f"workflows/{workflow}" in path and "/runs" not in path:
            return {"state": "active", "path": f".github/workflows/{workflow}"}
        raise AssertionError(path)

    monkeypatch.setattr(check_durable_tracker_liveness, "_fleet_repositories", lambda: [repo])
    scan = find_dead_schedules("token", now=DEAD_SCHEDULE_NOW, repos=[repo], gh_api=fake_gh_api)
    assert len(scan.dead) == 1
    assert scan.dead[0].workflow == workflow


def test_dead_schedule_daily_threshold_three_days_not_weekly(monkeypatch) -> None:
    repo = "stranske/Trend_Model_Project"
    daily = "nightly.yml"
    weekly = "weekly.yml"
    daily_runs = [
        _schedule_run(
            f"2026-12-{day:02d}T06:00:00Z",
            "failure" if day >= 25 else "success",
            workflow=daily,
            run_id=day,
        )
        for day in range(20, 28)
    ]
    weekly_runs = [
        _schedule_run("2026-12-21T06:00:00Z", "failure", workflow=weekly, run_id=30),
        _schedule_run("2026-12-20T06:00:00Z", "success", workflow=weekly, run_id=31),
        _schedule_run("2026-12-14T06:00:00Z", "failure", workflow=weekly, run_id=32),
    ]
    all_runs = daily_runs + weekly_runs

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if path.startswith(f"repos/{repo}/actions/runs?"):
            return {"workflow_runs": all_runs}
        if f"workflows/{daily}/runs" in path:
            if "status=success" in path:
                return _last_good_payload_from_runs(daily_runs)
            return {
                "workflow_runs": sorted(
                    daily_runs, key=lambda r: str(r["created_at"]), reverse=True
                )
            }
        if f"workflows/{weekly}/runs" in path:
            if "status=success" in path:
                return _last_good_payload_from_runs(weekly_runs)
            return {
                "workflow_runs": sorted(
                    weekly_runs, key=lambda r: str(r["created_at"]), reverse=True
                )
            }
        if "/runs" not in path:
            return {"state": "active", "path": ".github/workflows/x.yml"}
        raise AssertionError(path)

    monkeypatch.setattr(check_durable_tracker_liveness, "_fleet_repositories", lambda: [repo])
    scan = find_dead_schedules("token", now=DEAD_SCHEDULE_NOW, repos=[repo], gh_api=fake_gh_api)
    dead_names = {item.workflow for item in scan.dead}
    assert daily in dead_names
    assert weekly not in dead_names


def test_dead_schedule_one_failure_is_not_dead(monkeypatch) -> None:
    repo = "stranske/Example"
    runs = [_schedule_run("2026-12-26T06:00:00Z", "failure")]

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if path.startswith(f"repos/{repo}/actions/runs?"):
            return {"workflow_runs": runs}
        if "workflows/nightly.yml/runs" in path:
            if "status=success" in path:
                return {"workflow_runs": []}
            return {"workflow_runs": runs}
        return {"state": "active"}

    scan = find_dead_schedules("token", now=DEAD_SCHEDULE_NOW, repos=[repo], gh_api=fake_gh_api)
    assert scan.dead == []


def test_dead_schedule_success_between_recent_failures_is_not_dead() -> None:
    runs = [
        _schedule_run("2026-12-26T06:00:00Z", "failure"),
        _schedule_run("2026-12-25T06:00:00Z", "success"),
        _schedule_run("2026-12-24T06:00:00Z", "failure"),
    ]
    assert is_schedule_dead(runs, runs[1], now=DEAD_SCHEDULE_NOW) is False


def test_find_dead_schedules_success_between_recent_failures_is_not_dead() -> None:
    repo = "stranske/Example"
    workflow = "nightly.yml"
    runs = [
        _schedule_run("2026-12-26T06:00:00Z", "failure", workflow=workflow, run_id=3),
        _schedule_run("2026-12-25T06:00:00Z", "success", workflow=workflow, run_id=2),
        _schedule_run("2026-12-24T06:00:00Z", "failure", workflow=workflow, run_id=1),
    ]

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if path.startswith(f"repos/{repo}/actions/runs?"):
            return {"workflow_runs": runs}
        if f"workflows/{workflow}/runs" in path and "status=success" in path:
            return {"workflow_runs": [runs[1]]}
        if f"workflows/{workflow}" in path and "/runs" not in path:
            return {"state": "active"}
        raise AssertionError(path)

    scan = find_dead_schedules("token", now=DEAD_SCHEDULE_NOW, repos=[repo], gh_api=fake_gh_api)
    assert scan.dead == []
    assert scan.not_read == []


def test_find_dead_schedules_two_failures_with_recent_last_good_not_dead() -> None:
    """Two failures with a successful run three days ago must not count as dead (weekly cadence)."""
    repo = "stranske/Example"
    workflow = "weekly.yml"
    failures = [
        _schedule_run("2026-12-26T06:00:00Z", "failure", workflow=workflow, run_id=2),
        _schedule_run("2026-12-25T06:00:00Z", "failure", workflow=workflow, run_id=1),
    ]
    last_good = _schedule_run("2026-12-24T06:00:00Z", "success", workflow=workflow, run_id=3)

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if path.startswith(f"repos/{repo}/actions/runs?"):
            return {"workflow_runs": failures + [last_good]}
        if f"workflows/{workflow}/runs" in path and "status=success" in path:
            return {"workflow_runs": [last_good]}
        if f"workflows/{workflow}" in path and "/runs" not in path:
            return {"state": "active"}
        raise AssertionError(path)

    scan = find_dead_schedules("token", now=DEAD_SCHEDULE_NOW, repos=[repo], gh_api=fake_gh_api)
    assert scan.dead == []


def test_dead_schedule_deliberate_break_ignoring_last_success(monkeypatch) -> None:
    repo = "stranske/Example"
    workflow = "nightly.yml"
    runs = [
        _schedule_run("2026-12-26T06:00:00Z", "failure", workflow=workflow, run_id=2),
        _schedule_run("2026-12-25T06:00:00Z", "failure", workflow=workflow, run_id=1),
    ]
    last_good = {"created_at": "2026-12-20T06:00:00Z"}
    assert is_schedule_dead(runs, last_good, now=DEAD_SCHEDULE_NOW) is False

    sandwiched = [
        _schedule_run("2026-12-26T06:00:00Z", "failure", workflow=workflow),
        _schedule_run("2026-12-25T06:00:00Z", "success", workflow=workflow),
        _schedule_run("2026-12-24T06:00:00Z", "failure", workflow=workflow),
    ]
    assert (
        is_schedule_dead(sandwiched, sandwiched[1], now=DEAD_SCHEDULE_NOW) is False
    ), "success between recent failures must stay healthy"

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if path.startswith(f"repos/{repo}/actions/runs?"):
            return {"workflow_runs": runs}
        if f"workflows/{workflow}/runs" in path and "status=success" in path:
            return {"workflow_runs": [last_good]}
        if f"workflows/{workflow}" in path and "/runs" not in path:
            return {"state": "active"}
        raise AssertionError(path)

    assert (
        find_dead_schedules("token", now=DEAD_SCHEDULE_NOW, repos=[repo], gh_api=fake_gh_api).dead
        == []
    )

    def broken(
        scheduled: list[dict[str, object]], _last_good: dict[str, object] | None, *, now: datetime
    ) -> bool:
        ordered = [run for run in scheduled if run.get("event") == "schedule"]
        return len(ordered) >= 2 and all(
            str(run.get("conclusion") or "") == "failure" for run in ordered[:2]
        )

    monkeypatch.setattr(check_durable_tracker_liveness, "is_schedule_dead", broken)
    assert (
        check_durable_tracker_liveness.is_schedule_dead(runs, last_good, now=DEAD_SCHEDULE_NOW)
        is True
    )
    assert (
        find_dead_schedules("token", now=DEAD_SCHEDULE_NOW, repos=[repo], gh_api=fake_gh_api).dead
        != []
    ), "ignoring last-success age would mis-flag through find_dead_schedules"


def test_dead_schedule_repo_not_read(monkeypatch) -> None:
    def boom(_path: str, _token: str) -> dict[str, object]:
        raise RuntimeError("403")

    scan = find_dead_schedules("token", now=DEAD_SCHEDULE_NOW, repos=["stranske/Oops"], gh_api=boom)
    assert scan.not_read == ["stranske/Oops"]
    assert scan.dead == []


def test_find_dead_schedules_skips_actions_off_counter_risk() -> None:
    calls: list[str] = []

    def boom(path: str, _token: str) -> dict[str, object]:
        calls.append(path)
        raise AssertionError("should not query Counter_Risk")

    scan = find_dead_schedules(
        "token",
        now=DEAD_SCHEDULE_NOW,
        repos=["stranske/Counter_Risk"],
        gh_api=boom,
    )
    assert scan.dead == []
    assert scan.not_read == []
    assert calls == []


def test_find_dead_schedules_skips_disabled_workflow() -> None:
    repo = "stranske/Example"
    workflow = "nightly.yml"
    failures = [
        _schedule_run("2026-12-26T06:00:00Z", "failure", workflow=workflow, run_id=2),
        _schedule_run("2026-12-25T06:00:00Z", "failure", workflow=workflow, run_id=1),
    ]

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if path.startswith(f"repos/{repo}/actions/runs?"):
            return {"workflow_runs": failures}
        if f"workflows/{workflow}" in path and "/runs" not in path:
            return {"state": "disabled_manually"}
        raise AssertionError(path)

    scan = find_dead_schedules("token", now=DEAD_SCHEDULE_NOW, repos=[repo], gh_api=fake_gh_api)
    assert scan.dead == []
    assert scan.looked_at == 0


def test_find_dead_schedules_skips_removed_workflow_without_not_read() -> None:
    repo = "stranske/Example"
    workflow = "nightly.yml"
    failures = [
        _schedule_run("2026-12-26T06:00:00Z", "failure", workflow=workflow, run_id=2),
        _schedule_run("2026-12-25T06:00:00Z", "failure", workflow=workflow, run_id=1),
    ]

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if path.startswith(f"repos/{repo}/actions/runs?"):
            return {"workflow_runs": failures}
        if f"workflows/{workflow}" in path and "/runs" not in path:
            return {"message": "Not Found", "documentation_url": "https://docs.github.com/rest"}
        raise AssertionError(path)

    scan = find_dead_schedules("token", now=DEAD_SCHEDULE_NOW, repos=[repo], gh_api=fake_gh_api)
    assert scan.dead == []
    assert scan.not_read == []
    assert scan.looked_at == 0


def test_dead_schedule_removed_workflow_closes_issue(monkeypatch) -> None:
    import subprocess

    repo = "stranske/Manager-Database"
    workflow = "nightly.yml"
    closed: list[int] = []

    def fake_find_dead(_token: str, **kwargs):
        return check_durable_tracker_liveness.DeadScheduleScan()

    def fake_search_issues(_repo: str, _token: str):
        return [
            {
                "number": 11,
                "body": dead_schedule_marker(workflow),
                "createdAt": "2026-12-01T00:00:00Z",
            }
        ]

    def fake_subprocess_run(args, **kwargs):
        if args[:3] == ["gh", "issue", "close"]:
            closed.append(int(args[3]))
        return subprocess.CompletedProcess(args, 0)

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if f"workflows/{workflow}" in path and "/runs" not in path:
            return {"message": "Not Found", "documentation_url": "https://docs.github.com/rest"}
        raise AssertionError(path)

    monkeypatch.setattr(check_durable_tracker_liveness, "find_dead_schedules", fake_find_dead)
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_search_open_dead_schedule_issues",
        fake_search_issues,
    )
    monkeypatch.setattr(check_durable_tracker_liveness, "_fleet_repositories", lambda: [repo])
    monkeypatch.setattr(check_durable_tracker_liveness.subprocess, "run", fake_subprocess_run)

    result = manage_dead_schedules("token", now=DEAD_SCHEDULE_NOW, gh_api=fake_gh_api)
    assert result.closed_today == 1
    assert closed == [11]


def test_find_dead_schedules_marks_repo_not_read_when_runs_window_unreadable() -> None:
    repo = "stranske/Example"

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if path.startswith(f"repos/{repo}/actions/runs?"):
            return {"message": "forbidden"}
        raise AssertionError(path)

    scan = find_dead_schedules("token", now=DEAD_SCHEDULE_NOW, repos=[repo], gh_api=fake_gh_api)
    assert scan.dead == []
    assert scan.not_read == [repo]
    assert scan.looked_at == 0


def test_find_dead_schedules_marks_repo_not_read_when_window_workflow_runs_malformed() -> None:
    repo = "stranske/Example"

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if path.startswith(f"repos/{repo}/actions/runs?"):
            return {"workflow_runs": "not-a-list"}
        raise AssertionError(path)

    scan = find_dead_schedules("token", now=DEAD_SCHEDULE_NOW, repos=[repo], gh_api=fake_gh_api)
    assert scan.dead == []
    assert scan.not_read == [repo]
    assert scan.looked_at == 0


def test_find_dead_schedules_marks_repo_not_read_when_last_good_response_unreadable() -> None:
    repo = "stranske/Example"
    workflow = "nightly.yml"
    failures = [
        _schedule_run("2026-12-26T06:00:00Z", "failure", workflow=workflow, run_id=2),
        _schedule_run("2026-12-25T06:00:00Z", "failure", workflow=workflow, run_id=1),
    ]

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if path.startswith(f"repos/{repo}/actions/runs?"):
            return {"workflow_runs": failures}
        if f"workflows/{workflow}" in path and "/runs" not in path:
            return {"state": "active"}
        if f"workflows/{workflow}/runs" in path and "status=success" in path:
            return {"workflow_runs": "unexpected"}
        raise AssertionError(path)

    scan = find_dead_schedules("token", now=DEAD_SCHEDULE_NOW, repos=[repo], gh_api=fake_gh_api)
    assert scan.dead == []
    assert scan.not_read == [repo]
    assert scan.looked_at == 0


def test_find_dead_schedules_marks_repo_not_read_when_workflow_metadata_unreadable() -> None:
    repo = "stranske/Example"
    workflow = "nightly.yml"
    failures = [
        _schedule_run("2026-12-26T06:00:00Z", "failure", workflow=workflow, run_id=2),
        _schedule_run("2026-12-25T06:00:00Z", "failure", workflow=workflow, run_id=1),
    ]

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if path.startswith(f"repos/{repo}/actions/runs?"):
            return {"workflow_runs": failures}
        if f"workflows/{workflow}" in path and "/runs" not in path:
            raise RuntimeError("403")
        raise AssertionError(path)

    scan = find_dead_schedules("token", now=DEAD_SCHEDULE_NOW, repos=[repo], gh_api=fake_gh_api)
    assert scan.dead == []
    assert scan.not_read == [repo]


def test_find_dead_schedules_marks_repo_not_read_when_workflow_metadata_error_body() -> None:
    """A JSON error body without ``state`` must not count the workflow as active or dead."""
    repo = "stranske/Example"
    workflow = "nightly.yml"
    failures = [
        _schedule_run("2026-12-26T06:00:00Z", "failure", workflow=workflow, run_id=2),
        _schedule_run("2026-12-25T06:00:00Z", "failure", workflow=workflow, run_id=1),
    ]

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if path.startswith(f"repos/{repo}/actions/runs?"):
            return {"workflow_runs": failures}
        if f"workflows/{workflow}" in path and "/runs" not in path:
            return {"message": "Resource not accessible by integration"}
        raise AssertionError(path)

    scan = find_dead_schedules("token", now=DEAD_SCHEDULE_NOW, repos=[repo], gh_api=fake_gh_api)
    assert scan.dead == []
    assert scan.not_read == [repo]
    assert scan.looked_at == 0


def test_find_dead_schedules_not_read_clears_partial_dead_for_same_repo() -> None:
    """An unreadable answer for one workflow must not leave siblings marked dead."""
    repo = "stranske/Example"
    dead_workflow = "nightly.yml"
    other_workflow = "weekly.yml"
    window_runs = [
        _schedule_run("2026-12-26T06:00:00Z", "failure", workflow=dead_workflow, run_id=4),
        _schedule_run("2026-12-25T06:00:00Z", "failure", workflow=dead_workflow, run_id=3),
        _schedule_run("2026-12-26T06:00:00Z", "failure", workflow=other_workflow, run_id=2),
        _schedule_run("2026-12-25T06:00:00Z", "failure", workflow=other_workflow, run_id=1),
    ]

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if path.startswith(f"repos/{repo}/actions/runs?"):
            return {"workflow_runs": window_runs}
        if f"workflows/{dead_workflow}" in path and "/runs" not in path:
            return {"state": "active"}
        if f"workflows/{dead_workflow}/runs" in path and "status=success" in path:
            return {"workflow_runs": []}
        if f"workflows/{other_workflow}" in path and "/runs" not in path:
            raise RuntimeError("403")
        raise AssertionError(path)

    scan = find_dead_schedules("token", now=DEAD_SCHEDULE_NOW, repos=[repo], gh_api=fake_gh_api)
    assert scan.not_read == [repo]
    assert scan.dead == []
    assert scan.looked_at == 0


def test_manage_dead_schedules_opens_issue_from_saved_api_answers(monkeypatch) -> None:
    """End-to-end: scan saved API answers, enrich failure details, file one issue."""
    repo = "stranske/Manager-Database"
    workflow = "nightly.yml"
    failures = [
        _schedule_run("2026-12-26T06:00:00Z", "failure", workflow=workflow, run_id=2),
        _schedule_run("2026-12-25T06:00:00Z", "failure", workflow=workflow, run_id=1),
    ]
    log_tail = "\n".join(f"log-line-{idx}" for idx in range(15))

    def fake_gh_api(path: str, _token: str) -> dict[str, object]:
        if path.startswith(f"repos/{repo}/actions/runs?"):
            return {"workflow_runs": failures}
        if path.endswith("/actions/runs/2/jobs?per_page=100"):
            return {
                "jobs": [
                    {
                        "name": "nightly-check",
                        "conclusion": "failure",
                        "id": 55,
                        "steps": [{"name": "Run pytest", "conclusion": "failure"}],
                    }
                ]
            }
        if f"workflows/{workflow}/runs" in path:
            if "status=success" in path:
                return {"workflow_runs": []}
            return {"workflow_runs": failures}
        if f"workflows/{workflow}" in path and "/runs" not in path:
            return {"state": "active", "path": f".github/workflows/{workflow}"}
        raise AssertionError(path)

    captured: list[tuple[str, str, str]] = []

    def fake_issue_runner(item, body: str, title: str) -> None:
        captured.append((item.repo, body, title))

    monkeypatch.setattr(check_durable_tracker_liveness, "_fleet_repositories", lambda: [repo])
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_gh_json",
        lambda *_args, **_kwargs: {"items": []},
    )

    result = manage_dead_schedules(
        "token",
        now=DEAD_SCHEDULE_NOW,
        gh_api=fake_gh_api,
        log_fetcher=lambda _repo, _job_id, _token: log_tail,
        issue_runner=fake_issue_runner,
    )
    assert result.dead == 1
    assert result.opened_today == 1
    assert len(captured) == 1
    repo_name, body, title = captured[0]
    assert repo_name == repo
    assert workflow in title
    assert dead_schedule_marker(workflow) in body
    assert "Failing job: `nightly-check`" in body
    assert "Failing step: `Run pytest`" in body
    assert "Last good scheduled run: never" in body
    assert "Failures in the last 8 days: 2" in body
    assert log_tail in body
    assert "## Effect to look for after the merge" in body
    acceptance_block = body.split("## Acceptance Criteria", 1)[1].split("## Effect", 1)[0]
    effect_block = body.split("## Effect to look for after the merge", 1)[1]
    assert "Last good scheduled run" not in acceptance_block
    assert "--event schedule" not in acceptance_block
    assert "--event schedule" in effect_block
    assert "last good scheduled run" in effect_block.lower()
    report = _issue_format_validator().validate(body, repo_root=Path.cwd())
    assert report.ok, report.problems


def test_manage_dead_schedules_gh_create_uses_priority_normal_label(monkeypatch) -> None:
    import subprocess

    repo = "stranske/Manager-Database"
    workflow = "nightly.yml"
    dead = DeadScheduleWorkflow(
        repo=repo,
        workflow=workflow,
        failure_count=2,
        last_good_created_at=None,
        latest_failure_run_id=None,
        oldest_failure_at="2026-12-25T06:00:00Z",
    )
    gh_calls: list[list[str]] = []

    def fake_find_dead(_token: str, **kwargs):
        return check_durable_tracker_liveness.DeadScheduleScan(looked_at=1, dead=[dead])

    def fake_subprocess_run(args, **kwargs):
        gh_calls.append(list(args))
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(check_durable_tracker_liveness, "find_dead_schedules", fake_find_dead)
    monkeypatch.setattr(check_durable_tracker_liveness, "_fleet_repositories", lambda: [repo])
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_gh_json",
        lambda *_args, **_kwargs: {"items": []},
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness, "_find_open_dead_schedule_issue", lambda *_a: None
    )
    monkeypatch.setattr(check_durable_tracker_liveness.subprocess, "run", fake_subprocess_run)

    result = manage_dead_schedules("token", now=DEAD_SCHEDULE_NOW)
    assert result.opened_today == 1
    label_create = [call for call in gh_calls if call[:3] == ["gh", "label", "create"]]
    issue_create = [call for call in gh_calls if call[:3] == ["gh", "issue", "create"]]
    assert label_create and "priority:normal" in label_create[0]
    assert issue_create and "priority:normal" in issue_create[0]
    flattened = " ".join(issue_create[0])
    assert "automated" not in flattened


def test_manage_dead_schedules_opens_at_most_three_per_day(monkeypatch) -> None:
    repo = "stranske/Fleet"
    dead = [
        DeadScheduleWorkflow(
            repo=repo,
            workflow=f"workflow-{idx}.yml",
            failure_count=2,
            last_good_created_at=None,
            latest_failure_run_id=None,
            oldest_failure_at=f"2026-12-{20 + idx:02d}T06:00:00Z",
        )
        for idx in range(4)
    ]
    opened: list[str] = []

    def fake_find_dead(_token: str, **kwargs):
        return check_durable_tracker_liveness.DeadScheduleScan(looked_at=4, dead=dead)

    def fake_issue_runner(item, _body, _title) -> None:
        opened.append(item.workflow)

    monkeypatch.setattr(check_durable_tracker_liveness, "find_dead_schedules", fake_find_dead)
    monkeypatch.setattr(check_durable_tracker_liveness, "_fleet_repositories", lambda: [repo])
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_gh_json",
        lambda *_args, **_kwargs: {"items": []},
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness, "_find_open_dead_schedule_issue", lambda *_a: None
    )

    result = manage_dead_schedules("token", now=DEAD_SCHEDULE_NOW, issue_runner=fake_issue_runner)
    assert result.opened_today == 3
    assert len(opened) == 3


def test_dead_schedule_second_pass_does_not_open_duplicate_issue(monkeypatch) -> None:
    repo = "stranske/Manager-Database"
    workflow = "nightly.yml"
    dead = DeadScheduleWorkflow(
        repo=repo,
        workflow=workflow,
        failure_count=2,
        last_good_created_at=None,
        latest_failure_run_id=None,
        oldest_failure_at="2026-12-25T06:00:00Z",
    )
    opens: list[str] = []

    def fake_find_dead(_token: str, **kwargs) -> check_durable_tracker_liveness.DeadScheduleScan:
        scan = check_durable_tracker_liveness.DeadScheduleScan(looked_at=1, dead=[dead])
        return scan

    def fake_find_open(_repo: str, _workflow: str, _token: str) -> int | None:
        return 42 if opens else None

    def fake_issue_runner(item, _body, _title) -> None:
        opens.append(item.workflow)

    monkeypatch.setattr(check_durable_tracker_liveness, "find_dead_schedules", fake_find_dead)
    monkeypatch.setattr(
        check_durable_tracker_liveness, "_find_open_dead_schedule_issue", fake_find_open
    )
    monkeypatch.setattr(check_durable_tracker_liveness, "_fleet_repositories", lambda: [repo])
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_gh_json",
        lambda *_args, **_kwargs: [],
    )

    first = manage_dead_schedules("token", now=DEAD_SCHEDULE_NOW, issue_runner=fake_issue_runner)
    second = manage_dead_schedules("token", now=DEAD_SCHEDULE_NOW, issue_runner=fake_issue_runner)
    assert first.opened_today == 1
    assert second.opened_today == 0
    assert second.issue_open == 1


def test_dead_schedule_success_closes_open_issue(monkeypatch) -> None:
    import subprocess

    repo = "stranske/Manager-Database"
    workflow = "nightly.yml"
    closed: list[int] = []

    def fake_find_dead(_token: str, **kwargs) -> check_durable_tracker_liveness.DeadScheduleScan:
        return check_durable_tracker_liveness.DeadScheduleScan()

    def fake_last_good(*_args, **_kwargs) -> dict[str, str]:
        return {"created_at": "2026-12-27T06:00:00Z"}

    def fake_search_issues(_repo: str, _token: str):
        return [
            {
                "number": 7,
                "body": dead_schedule_marker(workflow),
                "createdAt": "2026-12-20T06:00:00Z",
            }
        ]

    def fake_subprocess_run(args, **kwargs):
        if args[:3] == ["gh", "issue", "close"]:
            closed.append(int(args[3]))
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(check_durable_tracker_liveness, "find_dead_schedules", fake_find_dead)
    monkeypatch.setattr(check_durable_tracker_liveness, "_last_good_scheduled_run", fake_last_good)
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_search_open_dead_schedule_issues",
        fake_search_issues,
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness, "_workflow_is_disabled", lambda *_a, **_k: False
    )
    monkeypatch.setattr(check_durable_tracker_liveness, "_fleet_repositories", lambda: [repo])
    monkeypatch.setattr(check_durable_tracker_liveness.subprocess, "run", fake_subprocess_run)

    result = manage_dead_schedules("token", now=DEAD_SCHEDULE_NOW)
    assert result.closed_today == 1
    assert closed == [7]


def test_workflow_is_disabled_recognizes_manual_and_inactivity_states() -> None:
    for state in ("disabled_manually", "disabled_inactivity", "disabled"):

        def gh_api(_p: str, _t: str, *, workflow_state: str = state) -> dict[str, str]:
            return {"state": workflow_state}

        assert (
            check_durable_tracker_liveness._workflow_is_disabled(
                "stranske/Example",
                "nightly.yml",
                "token",
                gh_api=gh_api,
            )
            is True
        )


def test_dead_schedule_unknown_workflow_state_does_not_close_issue(monkeypatch) -> None:
    import subprocess

    repo = "stranske/Manager-Database"
    workflow = "nightly.yml"
    closed: list[int] = []

    def fake_find_dead(_token: str, **kwargs):
        return check_durable_tracker_liveness.DeadScheduleScan()

    def fake_search_issues(_repo: str, _token: str):
        return [
            {
                "number": 9,
                "body": dead_schedule_marker(workflow),
                "createdAt": "2026-12-01T00:00:00Z",
            }
        ]

    def fake_subprocess_run(args, **kwargs):
        if args[:3] == ["gh", "issue", "close"]:
            closed.append(int(args[3]))
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(check_durable_tracker_liveness, "find_dead_schedules", fake_find_dead)
    monkeypatch.setattr(
        check_durable_tracker_liveness, "_workflow_is_disabled", lambda *_a, **_k: None
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_search_open_dead_schedule_issues",
        fake_search_issues,
    )
    monkeypatch.setattr(check_durable_tracker_liveness, "_fleet_repositories", lambda: [repo])
    monkeypatch.setattr(check_durable_tracker_liveness.subprocess, "run", fake_subprocess_run)

    result = manage_dead_schedules("token", now=DEAD_SCHEDULE_NOW)
    assert result.closed_today == 0
    assert closed == []


def test_dead_schedule_disabled_workflow_closes_issue(monkeypatch) -> None:
    import subprocess

    repo = "stranske/Manager-Database"
    workflow = "nightly.yml"
    closed: list[int] = []

    def fake_find_dead(_token: str, **kwargs):
        return check_durable_tracker_liveness.DeadScheduleScan()

    def fake_search_issues(_repo: str, _token: str):
        return [
            {
                "number": 3,
                "body": dead_schedule_marker(workflow),
                "createdAt": "2026-12-01T00:00:00Z",
            }
        ]

    def fake_subprocess_run(args, **kwargs):
        if args[:3] == ["gh", "issue", "close"]:
            closed.append(int(args[3]))
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(check_durable_tracker_liveness, "find_dead_schedules", fake_find_dead)
    monkeypatch.setattr(
        check_durable_tracker_liveness, "_workflow_is_disabled", lambda *_a, **_k: True
    )
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_search_open_dead_schedule_issues",
        fake_search_issues,
    )
    monkeypatch.setattr(check_durable_tracker_liveness, "_fleet_repositories", lambda: [repo])
    monkeypatch.setattr(check_durable_tracker_liveness.subprocess, "run", fake_subprocess_run)

    result = manage_dead_schedules("token", now=DEAD_SCHEDULE_NOW)
    assert result.closed_today == 1
    assert closed == [3]


def test_dead_schedule_refused_write_still_serves_other_repos(monkeypatch) -> None:
    repos = ["stranske/A", "stranske/B"]
    opened: list[str] = []

    def fake_find_dead(_token: str, **kwargs):
        dead = DeadScheduleWorkflow(
            repo="stranske/B",
            workflow="nightly.yml",
            failure_count=2,
            last_good_created_at=None,
            latest_failure_run_id=None,
            oldest_failure_at="2026-12-20T06:00:00Z",
        )
        return check_durable_tracker_liveness.DeadScheduleScan(looked_at=1, dead=[dead])

    def fake_search_issues(repo: str, _token: str):
        if repo == "stranske/A":
            raise RuntimeError("write refused")
        return []

    def fake_issue_runner(item, _body, _title) -> None:
        opened.append(item.repo)

    monkeypatch.setattr(check_durable_tracker_liveness, "find_dead_schedules", fake_find_dead)
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_search_open_dead_schedule_issues",
        fake_search_issues,
    )
    monkeypatch.setattr(check_durable_tracker_liveness, "_fleet_repositories", lambda: repos)
    monkeypatch.setattr(
        check_durable_tracker_liveness, "_find_open_dead_schedule_issue", lambda *_a: None
    )

    result = manage_dead_schedules("token", now=DEAD_SCHEDULE_NOW, issue_runner=fake_issue_runner)
    assert result.refused_writes == 1
    assert opened == ["stranske/B"]


def test_dead_schedule_summary_prints_dead_zero(monkeypatch, capsys) -> None:
    monkeypatch.setattr(check_durable_tracker_liveness, "_github_token", lambda: "token")
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "manage_dead_schedules",
        lambda _token: check_durable_tracker_liveness.DeadScheduleManageResult(),
    )
    assert check_durable_tracker_liveness.main(["--manage-dead-schedules"]) == 0
    assert "dead 0" in capsys.readouterr().out


def test_dead_schedule_main_exits_red_on_refused_write(monkeypatch) -> None:
    monkeypatch.setattr(check_durable_tracker_liveness, "_github_token", lambda: "token")
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "manage_dead_schedules",
        lambda _token: check_durable_tracker_liveness.DeadScheduleManageResult(refused_writes=1),
    )
    assert check_durable_tracker_liveness.main(["--manage-dead-schedules"]) == 1


def test_dead_schedule_main_prints_not_read_repos(monkeypatch, capsys) -> None:
    monkeypatch.setattr(check_durable_tracker_liveness, "_github_token", lambda: "token")
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "manage_dead_schedules",
        lambda _token: check_durable_tracker_liveness.DeadScheduleManageResult(
            not_read=1,
            not_read_repos=["stranske/Oops"],
        ),
    )
    assert check_durable_tracker_liveness.main(["--manage-dead-schedules"]) == 0
    assert "stranske/Oops not read" in capsys.readouterr().out


def test_job_log_tail_returns_last_lines(monkeypatch) -> None:
    owner_repo = "stranske/Example"

    def fake_fetch(_owner: str, _repo: str, _job_id: int, _token: str) -> str:
        return "\n".join(f"line-{idx}" for idx in range(20))

    monkeypatch.setattr(check_durable_tracker_liveness, "fetch_actions_job_log", fake_fetch)
    tail = check_durable_tracker_liveness._job_log_tail(owner_repo, 99, "token")
    assert tail.splitlines() == [f"line-{idx}" for idx in range(5, 20)]


def test_dead_schedule_issue_body_passes_issue_format() -> None:
    body = build_dead_schedule_issue_body(
        DeadScheduleWorkflow(
            repo="stranske/Manager-Database",
            workflow="nightly.yml",
            failure_count=2,
            last_good_created_at="2026-10-17T06:00:00Z",
            latest_failure_run_id=99,
            oldest_failure_at="2026-12-20T06:00:00Z",
            failing_job="check",
            failing_step="pytest",
            log_tail="Error: failed",
        )
    )
    report = _issue_format_validator().validate(body, repo_root=Path.cwd())
    assert report.ok, report.problems


def test_dead_schedule_issue_body_passes_issue_format_cli(tmp_path: Path) -> None:
    body = build_dead_schedule_issue_body(
        DeadScheduleWorkflow(
            repo="stranske/Manager-Database",
            workflow="nightly.yml",
            failure_count=2,
            last_good_created_at="2026-10-17T06:00:00Z",
            latest_failure_run_id=99,
            oldest_failure_at="2026-12-20T06:00:00Z",
            failing_job="check",
            failing_step="pytest",
            log_tail="Error: failed",
        )
    )
    body_path = tmp_path / "issue-body.md"
    body_path.write_text(body, encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, ".github/scripts/issue_format.py", str(body_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_health_71_uses_owner_pr_pat_for_dead_schedules() -> None:
    text = HEALTH_71.read_text(encoding="utf-8")
    assert "--manage-dead-schedules" in text
    dead_step = text.split("- name: Manage dead scheduled workflows", 1)[1].split("- name:", 1)[0]
    assert "OWNER_PR_PAT" in dead_step
    assert "continue-on-error" not in dead_step


def test_api_failure_propagates_instead_of_looking_healthy(monkeypatch) -> None:
    """A failed lookup must not read as "no executable run".

    Returning None on an API error would blame the workflow for the checker's own
    inability to look. The wrapper raises; this pins that the probe does not
    swallow it.
    """

    def boom(path: str, token: str | None = None):
        raise RuntimeError("GitHub API error 403: rate limit")

    monkeypatch.setattr(check_durable_tracker_liveness, "_gh_api", boom)

    try:
        check_durable_tracker_liveness._latest_executable_run("o/r", "wf.yml", "t")
    except RuntimeError as exc:
        assert "403" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected the API failure to propagate")
