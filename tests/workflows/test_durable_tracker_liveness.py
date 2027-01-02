"""Offline gate: every durable tracker workflow has a Health 71 liveness assertion."""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from scripts import api_client, check_durable_tracker_liveness
from scripts.check_durable_tracker_liveness import tracker_doc_workflows

REPO_ROOT = Path(__file__).resolve().parents[2]
TRACKER_DOC = Path("docs/ops/DURABLE_TRACKING_ISSUES.md")
LIVENESS_CONFIG = Path("config/durable_tracker_liveness.yml")
HEALTH_71 = Path(".github/workflows/health-71-sync-health-check.yml")

EXPECTED_TRACKERS = {
    ("stranske/Workflows", "agents-weekly-metrics.yml"): (2211, 336),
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
        lambda repo, *_args, **_kwargs: seen.append(repo)
        or {"conclusion": "success", "created_at": "recent", "html_url": "https://run/recent"},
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


def _load_issue_format_module() -> Any:
    script_path = REPO_ROOT / ".github" / "scripts" / "issue_format.py"
    spec = importlib.util.spec_from_file_location("durable_tracker_issue_format", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _install_fake_issue_store(monkeypatch) -> dict[str, Any]:
    """Stateful in-memory GitHub issue store backed by api_client monkeypatches."""
    state: dict[str, Any] = {
        "next_number": 7001,
        "issues": [],
        "created": [],
        "closed": [],
        "comments": [],
    }

    def fake_fetch_issues(
        repo: str,
        _token: str,
        *,
        labels: list[str] | None,
        page: int,
        per_page: int = 100,
        **_kwargs: Any,
    ) -> list[dict[str, Any]]:
        if page > 1:
            return []
        required = set(labels or [])
        return [
            issue
            for issue in state["issues"]
            if issue["repo"] == repo
            and issue["state"] == "open"
            and required.issubset(set(issue["labels"]))
        ]

    def fake_create_issue(
        repo: str,
        _token: str,
        title: str,
        body: str | None,
        labels: list[str] | None,
        **_kwargs: Any,
    ) -> dict[str, Any]:
        issue = {
            "number": state["next_number"],
            "repo": repo,
            "title": title,
            "body": body or "",
            "labels": list(labels or []),
            "state": "open",
        }
        state["next_number"] += 1
        state["issues"].append(issue)
        state["created"].append(issue)
        return issue

    def fake_create_issue_comment(
        repo: str,
        issue_number: int,
        _token: str,
        body: str,
        **_kwargs: Any,
    ) -> dict[str, Any]:
        entry = {"repo": repo, "issue": issue_number, "body": body}
        state["comments"].append(entry)
        return entry

    def fake_request_json(
        method: str,
        url: str,
        _token: str | None,
        payload: dict[str, Any] | None,
        **_kwargs: Any,
    ) -> dict[str, Any]:
        assert method == "PATCH"
        issue_number = int(url.rstrip("/").rsplit("/", 1)[-1])
        for issue in state["issues"]:
            if issue["number"] == issue_number:
                issue["state"] = str((payload or {}).get("state") or "closed")
                state["closed"].append(issue_number)
                return issue
        raise AssertionError(f"unknown issue {issue_number}")

    monkeypatch.setattr(api_client, "fetch_issues", fake_fetch_issues)
    monkeypatch.setattr(api_client, "create_issue", fake_create_issue)
    monkeypatch.setattr(api_client, "create_issue_comment", fake_create_issue_comment)
    monkeypatch.setattr(api_client, "_request_json", fake_request_json)
    return state


def test_one_unreadable_repository_does_not_hide_the_others(monkeypatch, capsys) -> None:
    """A 404 on one repository must not stop evaluation or commenting on later entries."""
    entries = [
        {
            "workflow": "agents-weekly-metrics.yml",
            "issue": 499,
            "repo": "stranske/Unreadable",
            "max_age_hours": 336,
            "durable": True,
        },
        {
            "workflow": "health-40-repo-selfcheck.yml",
            "issue": 3218,
            "repo": "stranske/Workflows",
            "max_age_hours": 192,
            "durable": True,
        },
    ]
    coverage = {(entry["repo"], entry["workflow"]) for entry in entries}
    monkeypatch.setattr(check_durable_tracker_liveness, "_load_config", lambda: entries)
    monkeypatch.setattr(
        check_durable_tracker_liveness, "_documented_liveness_workflows", lambda: coverage
    )
    monkeypatch.setattr(check_durable_tracker_liveness, "tracker_doc_workflows", lambda: coverage)
    monkeypatch.setattr(check_durable_tracker_liveness, "_github_token", lambda: "token")

    def fake_gh_api(path: str, _token: str) -> dict[str, Any]:
        if "repos/stranske/Unreadable/" in path:
            raise RuntimeError("GitHub API error 404: {'message': 'Not Found'}")
        return {
            "workflow_runs": [
                {
                    "conclusion": "success",
                    "created_at": "2026-12-01T00:00:00Z",
                    "html_url": "https://github.com/stranske/Workflows/actions/runs/999",
                    "event": "schedule",
                }
            ]
        }

    monkeypatch.setattr(check_durable_tracker_liveness, "_gh_api", fake_gh_api)
    monkeypatch.setattr(check_durable_tracker_liveness, "_hours_since", lambda _ts: 400.0)
    posted: list[tuple[str, int, str]] = []
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_comment_on_tracker",
        lambda repo, issue, body, _token: posted.append((repo, issue, body)),
    )
    _install_fake_issue_store(monkeypatch)

    exit_code = check_durable_tracker_liveness.main(
        ["--repo", "stranske/Workflows", "--comment-on-failure"]
    )
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "agents-weekly-metrics.yml\tnot read\t" in captured.out
    assert "health-40-repo-selfcheck.yml\tUNHEALTHY\t" in captured.out
    assert "healthy 0, unhealthy 1, not read 1" in captured.out
    assert [(repo, issue) for repo, issue, _body in posted] == [("stranske/Workflows", 3218)]


def test_unread_entry_is_never_healthy(monkeypatch, capsys) -> None:
    """With 404 for one repository and fresh runs for the rest, return 3 and print `not read 1`."""
    entries = [
        {
            "workflow": "agents-weekly-metrics.yml",
            "issue": 499,
            "repo": "stranske/Unreadable",
            "max_age_hours": 336,
            "durable": True,
        },
        {
            "workflow": "health-40-repo-selfcheck.yml",
            "issue": 3218,
            "repo": "stranske/Workflows",
            "max_age_hours": 192,
            "durable": True,
        },
        {
            "workflow": "health-84-langsmith-observability.yml",
            "issue": 3123,
            "repo": "stranske/Workflows",
            "max_age_hours": 48,
            "durable": True,
        },
    ]
    coverage = {(entry["repo"], entry["workflow"]) for entry in entries}
    monkeypatch.setattr(check_durable_tracker_liveness, "_load_config", lambda: entries)
    monkeypatch.setattr(
        check_durable_tracker_liveness, "_documented_liveness_workflows", lambda: coverage
    )
    monkeypatch.setattr(check_durable_tracker_liveness, "tracker_doc_workflows", lambda: coverage)
    monkeypatch.setattr(check_durable_tracker_liveness, "_github_token", lambda: "token")

    def fake_gh_api(path: str, _token: str) -> dict[str, Any]:
        if "repos/stranske/Unreadable/" in path:
            raise RuntimeError("GitHub API error 404: {'message': 'Not Found'}")
        return {
            "workflow_runs": [
                {
                    "conclusion": "success",
                    "created_at": "2026-12-28T00:00:00Z",
                    "html_url": "https://github.com/stranske/Workflows/actions/runs/1000",
                    "event": "schedule",
                }
            ]
        }

    monkeypatch.setattr(check_durable_tracker_liveness, "_gh_api", fake_gh_api)
    monkeypatch.setattr(check_durable_tracker_liveness, "_hours_since", lambda _ts: 2.0)

    results = check_durable_tracker_liveness.evaluate_trackers("stranske/Workflows", "token")
    assert results[0]["healthy"] is None
    assert "not read" in results[0]["reason"]
    assert "404" in results[0]["error"]
    assert results[1]["healthy"] is True
    assert results[2]["healthy"] is True

    exit_code = check_durable_tracker_liveness.main(["--repo", "stranske/Workflows"])
    captured = capsys.readouterr()

    assert exit_code == 3
    assert "not read 1" in captured.out
    assert "healthy 2, unhealthy 0, not read 1" in captured.out


def test_unread_notice_opens_once_and_closes(monkeypatch, capsys) -> None:
    """A 404 on two days opens one issue, a used-up limit opens none, and all-read closes it."""
    entries = [
        {
            "workflow": "agents-weekly-metrics.yml",
            "issue": 499,
            "repo": "stranske/Unreadable",
            "max_age_hours": 336,
            "durable": True,
        },
        {
            "workflow": "health-40-repo-selfcheck.yml",
            "issue": 3218,
            "repo": "stranske/Workflows",
            "max_age_hours": 192,
            "durable": True,
        },
    ]
    coverage = {(entry["repo"], entry["workflow"]) for entry in entries}
    monkeypatch.setattr(check_durable_tracker_liveness, "_load_config", lambda: entries)
    monkeypatch.setattr(
        check_durable_tracker_liveness, "_documented_liveness_workflows", lambda: coverage
    )
    monkeypatch.setattr(check_durable_tracker_liveness, "tracker_doc_workflows", lambda: coverage)
    monkeypatch.setattr(check_durable_tracker_liveness, "_github_token", lambda: "token")
    monkeypatch.setattr(check_durable_tracker_liveness, "_hours_since", lambda _ts: 1.0)

    mode = {"unreadable": "404"}

    def fake_gh_api(path: str, _token: str) -> dict[str, Any]:
        if "repos/stranske/Unreadable/" in path:
            if mode["unreadable"] == "404":
                raise RuntimeError("GitHub API error 404: {'message': 'Not Found'}")
            if mode["unreadable"] == "rate_limit":
                raise RuntimeError("GitHub API error 403: {'message': 'API rate limit exceeded'}")
        return {
            "workflow_runs": [
                {
                    "conclusion": "success",
                    "created_at": "2026-12-28T00:00:00Z",
                    "html_url": "https://github.com/stranske/Workflows/actions/runs/1001",
                    "event": "schedule",
                }
            ]
        }

    monkeypatch.setattr(check_durable_tracker_liveness, "_gh_api", fake_gh_api)
    store = _install_fake_issue_store(monkeypatch)

    # Used-up rate limit opens no issue and only prints.
    mode["unreadable"] = "rate_limit"
    assert (
        check_durable_tracker_liveness.main(
            ["--repo", "stranske/Workflows", "--comment-on-failure"]
        )
        == 3
    )
    rate_limit_output = capsys.readouterr()
    assert store["created"] == []
    assert "not read 1" in rate_limit_output.out
    assert "rate limit" in rate_limit_output.err.lower()

    # Day 1 with 404 opens exactly one issue with priority:low and without automated.
    mode["unreadable"] = "404"
    assert (
        check_durable_tracker_liveness.main(
            ["--repo", "stranske/Workflows", "--comment-on-failure"]
        )
        == 3
    )
    capsys.readouterr()
    assert len(store["created"]) == 1
    opened = store["created"][0]
    assert opened["labels"] == ["priority:low"]
    assert "automated" not in opened["labels"]
    assert check_durable_tracker_liveness.UNREAD_NOTICE_MARKER in opened["body"]
    assert "stranske/Unreadable" in opened["body"]
    assert "agents-weekly-metrics.yml" in opened["body"]

    issue_format = _load_issue_format_module()
    validation = issue_format.validate(opened["body"], repo_root=REPO_ROOT)
    assert validation.ok, validation.as_markdown()

    # Day 2 with the same 404 does not open a second issue.
    assert (
        check_durable_tracker_liveness.main(
            ["--repo", "stranske/Workflows", "--comment-on-failure"]
        )
        == 3
    )
    capsys.readouterr()
    assert len(store["created"]) == 1
    assert store["closed"] == []

    # First run in which every entry is read closes the open notice and returns 0.
    mode["unreadable"] = "ok"
    assert (
        check_durable_tracker_liveness.main(
            ["--repo", "stranske/Workflows", "--comment-on-failure"]
        )
        == 0
    )
    recovered_output = capsys.readouterr()
    assert "unhealthy 0, not read 0" in recovered_output.out
    assert store["closed"] == [opened["number"]]
    assert opened["state"] == "closed"


def test_comment_unhealthy_trackers_skips_unread_and_continues_after_refusal(
    monkeypatch, capsys
) -> None:
    """Unread entries get no comment; a refused comment is printed and does not block later ones."""
    posted: list[tuple[str, int]] = []

    def fake_comment(repo: str, issue: int, _body: str, _token: str) -> None:
        if issue == 101:
            raise subprocess.CalledProcessError(1, ["gh", "issue", "comment"])
        posted.append((repo, issue))

    monkeypatch.setattr(check_durable_tracker_liveness, "_comment_on_tracker", fake_comment)

    check_durable_tracker_liveness.comment_unhealthy_trackers(
        [
            {
                "repo": "stranske/Unreadable",
                "issue": 99,
                "workflow": "unread.yml",
                "healthy": None,
                "reason": "not read: 404",
            },
            {
                "repo": "stranske/Workflows",
                "issue": 100,
                "workflow": "healthy.yml",
                "healthy": True,
            },
            {
                "repo": "stranske/Refused",
                "issue": 101,
                "workflow": "refused.yml",
                "healthy": False,
                "max_age_hours": 24,
            },
            {
                "repo": "stranske/Workflows",
                "issue": 102,
                "workflow": "still-commented.yml",
                "healthy": False,
                "max_age_hours": 24,
            },
        ],
        "token",
    )
    captured = capsys.readouterr()

    assert posted == [("stranske/Workflows", 102)]
    assert "stranske/Refused#101" in captured.err
    assert "refused.yml" in captured.err


def test_persistent_unread_error_classification() -> None:
    """404, 401, and non-rate-limit 403 open notices; rate limits and 5xx do not."""
    is_persistent = check_durable_tracker_liveness._is_persistent_unread_error

    assert is_persistent("GitHub API error 404: {'message': 'Not Found'}") is True
    assert is_persistent("GitHub API error 401: {'message': 'Bad credentials'}") is True
    assert (
        is_persistent("GitHub API error 403: {'message': 'Resource not accessible by integration'}")
        is True
    )
    assert is_persistent("GitHub API error 403: {'message': 'API rate limit exceeded'}") is False
    assert (
        is_persistent(
            "GitHub API error 403: {'message': 'You have exceeded a secondary rate limit'}"
        )
        is False
    )
    assert is_persistent("GitHub API error 429: Too Many Requests") is False
    assert is_persistent("GitHub API error 502: Bad Gateway") is False


def test_health_71_tracker_liveness_summary_prints_counts_and_unread_entries(tmp_path) -> None:
    """Health 71 step summary prints the counts line and names unreadable entries."""
    workflow = yaml.safe_load(HEALTH_71.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["check-sync-health"]["steps"]
    liveness_step = next(step for step in steps if step.get("id") == "tracker_liveness")
    summary_step = next(step for step in steps if step.get("name") == "Tracker liveness summary")

    assert liveness_step.get("continue-on-error") is True
    assert "FYI comments were posted on the affected tracker issue(s)" not in summary_step["run"]

    checker_output = tmp_path / "tracker-liveness.out"
    unread_item = {
        "repo": "stranske/Unreadable",
        "workflow": "agents-weekly-metrics.yml",
        "issue": 499,
        "healthy": None,
        "reason": "not read: GitHub API error 404: Not Found",
        "error": "GitHub API error 404: Not Found",
    }
    checker_output.write_text(
        f"agents-weekly-metrics.yml\tnot read\t{unread_item!r}\n"
        "Summary: healthy 9, unhealthy 0, not read 1\n",
        encoding="utf-8",
    )
    summary_file = tmp_path / "summary.md"

    result = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", summary_step["run"]],
        env={
            **os.environ,
            "GITHUB_STEP_SUMMARY": str(summary_file),
            "TRACKER_LIVENESS_STATUS": "not_read",
            "TRACKER_LIVENESS_OUTPUT": str(checker_output),
        },
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    summary_text = summary_file.read_text(encoding="utf-8")
    assert "Summary: healthy 9, unhealthy 0, not read 1" in summary_text
    assert "stranske/Unreadable" in summary_text
    assert "agents-weekly-metrics.yml" in summary_text
    assert "GitHub API error 404: Not Found" in summary_text


# --- Fleet-wide dead scheduled workflow detection (#6446) ----------------

_NOW = check_durable_tracker_liveness._parse_iso("2026-12-28T06:00:00Z")


def _iso_ago(*, days: float = 0.0, hours: float = 0.0) -> str:
    from datetime import timedelta

    dt = _NOW - timedelta(days=days, hours=hours)
    return dt.isoformat().replace("+00:00", "Z")


def _sched_run(
    run_id: int,
    workflow_file: str,
    created_at: str,
    *,
    conclusion: str = "failure",
    repo: str = "stranske/Manager-Database",
    name: str | None = None,
    run_started_at: str | None = None,
    updated_at: str | None = None,
) -> dict[str, object]:
    started = run_started_at if run_started_at is not None else created_at
    updated = updated_at if updated_at is not None else created_at
    return {
        "id": run_id,
        "name": name or workflow_file,
        "path": f".github/workflows/{workflow_file}",
        "workflow_id": 1000 + run_id % 100,
        "event": "schedule",
        "conclusion": conclusion,
        "created_at": created_at,
        "run_started_at": started,
        "updated_at": updated,
        "html_url": f"https://github.com/{repo}/actions/runs/{run_id}",
    }


def _sched_run_job_timeout_cancelled(
    run_id: int,
    workflow_file: str,
    created_at: str,
    *,
    duration_minutes: float = 60.0,
    repo: str = "stranske/Workflows",
) -> dict[str, object]:
    from datetime import timedelta

    created_dt = check_durable_tracker_liveness._parse_iso(created_at)
    started = created_at
    updated = (created_dt + timedelta(minutes=duration_minutes)).isoformat().replace("+00:00", "Z")
    return _sched_run(
        run_id,
        workflow_file,
        created_at,
        conclusion="cancelled",
        repo=repo,
        run_started_at=started,
        updated_at=updated,
    )


class _SavedFleetApi:
    """In-memory fixture reproducing saved GitHub REST API answers."""

    def __init__(self) -> None:
        self.authenticated_user: dict[str, object] | Exception = {"login": "stranske"}
        self.permissions: dict[str, dict[str, object] | Exception] = {}
        self.failed_runs: dict[str, list[dict[str, object]] | Exception] = {}
        self.workflows: dict[tuple[str, str], dict[str, object] | Exception] = {}
        self.files: dict[tuple[str, str], bool | Exception] = {}
        self.last_good: dict[tuple[str, str], list[dict[str, object]] | Exception] = {}
        self.workflow_scheduled_runs: dict[tuple[str, str], list[dict[str, object]] | Exception] = (
            {}
        )
        self.jobs: dict[tuple[str, int], dict[str, object] | Exception] = {}
        self.logs: dict[tuple[str, int], str | Exception] = {}
        self.issues: dict[str, list[dict[str, object]] | Exception] = {}
        self.open_errors: dict[str, Exception] = {}
        self.close_errors: dict[tuple[str, int], Exception] = {}
        self.comment_errors: dict[tuple[str, int], Exception] = {}
        self.issue_comment_history: dict[tuple[str, int], list[str]] = {}
        self.created_issues: list[dict[str, object]] = []
        self.closed_issues: list[tuple[str, int]] = []
        self.comments: list[tuple[str, int, str]] = []
        self.get_paths: list[str] = []
        self._next_issue_number = 500

    def add_repo(
        self,
        repo: str,
        *,
        actions_enabled: bool = True,
        failed_runs: list[dict[str, object]] | None = None,
        issues: list[dict[str, object]] | None = None,
    ) -> None:
        self.permissions[repo] = {"enabled": actions_enabled}
        self.failed_runs[repo] = list(failed_runs or [])
        self.issues[repo] = [{"id": int(issue["number"]) + 1000, **issue} for issue in issues or []]

    def add_workflow(
        self,
        repo: str,
        workflow_file: str,
        *,
        state: str = "active",
        exists: bool = True,
        last_good: list[dict[str, object]] | None = None,
    ) -> None:
        self.workflows[(repo, workflow_file)] = {
            "id": 900,
            "name": workflow_file,
            "path": f".github/workflows/{workflow_file}",
            "state": state,
        }
        self.files[(repo, workflow_file)] = exists
        self.last_good[(repo, workflow_file)] = list(last_good or [])

    def add_workflow_scheduled_runs(
        self,
        repo: str,
        workflow_file: str,
        runs: list[dict[str, object]],
    ) -> None:
        self.workflow_scheduled_runs[(repo, workflow_file)] = list(runs)

    def gh_api(self, path: str, _token: str | None = None) -> dict[str, object]:
        self.get_paths.append(path)

        if path == "user":
            if isinstance(self.authenticated_user, Exception):
                raise self.authenticated_user
            return self.authenticated_user

        perm_match = re.fullmatch(r"repos/([^/]+/[^/]+)/actions/permissions", path)
        if perm_match:
            repo = perm_match.group(1)
            answer = self.permissions[repo]
            if isinstance(answer, Exception):
                raise answer
            return answer

        runs_match = re.fullmatch(
            r"repos/([^/]+/[^/]+)/actions/runs\?event=schedule&status=(failure|timed_out|cancelled)&.+",
            path,
        )
        if runs_match:
            repo = runs_match.group(1)
            status_filter = runs_match.group(2)
            answer = self.failed_runs[repo]
            if isinstance(answer, Exception):
                raise answer
            filtered: list[dict[str, object]] = []
            for run in answer:
                conclusion = str(run.get("conclusion") or "")
                if status_filter == "failure" and conclusion != "failure":
                    continue
                if status_filter == "timed_out" and conclusion != "timed_out":
                    continue
                if status_filter == "cancelled" and conclusion != "cancelled":
                    continue
                filtered.append(run)
            return {"workflow_runs": filtered}

        wf_match = re.fullmatch(r"repos/([^/]+/[^/]+)/actions/workflows/([^/?]+)", path)
        if wf_match:
            key = (wf_match.group(1), wf_match.group(2))
            if key not in self.workflows:
                raise RuntimeError("GitHub API error 404: Not Found")
            answer = self.workflows[key]
            if isinstance(answer, Exception):
                raise answer
            return answer

        contents_match = re.fullmatch(
            r"repos/([^/]+/[^/]+)/contents/\.github/workflows/([^/?]+)", path
        )
        if contents_match:
            key = (contents_match.group(1), contents_match.group(2))
            exists = self.files.get(key, True)
            if isinstance(exists, Exception):
                raise exists
            if not exists:
                raise RuntimeError("GitHub API error 404: Not Found")
            return {"name": key[1], "path": f".github/workflows/{key[1]}"}

        good_match = re.fullmatch(
            r"repos/([^/]+/[^/]+)/actions/workflows/([^/?]+)/runs\?event=schedule&status=success&.+",
            path,
        )
        if good_match:
            key = (good_match.group(1), good_match.group(2))
            answer = self.last_good.get(key, [])
            if isinstance(answer, Exception):
                raise answer
            return {"workflow_runs": answer}

        sched_wf_match = re.fullmatch(
            r"repos/([^/]+/[^/]+)/actions/workflows/([^/?]+)/runs\?per_page=100&event=schedule(?:&page=(\d+))?",
            path,
        )
        if sched_wf_match:
            key = (sched_wf_match.group(1), sched_wf_match.group(2))
            page = int(sched_wf_match.group(3) or "1")
            if page > 1:
                return {"workflow_runs": []}
            answer = self.workflow_scheduled_runs.get(key, [])
            if isinstance(answer, Exception):
                raise answer
            return {"workflow_runs": answer}

        jobs_match = re.fullmatch(r"repos/([^/]+/[^/]+)/actions/runs/(\d+)/jobs\?.+", path)
        if jobs_match:
            key = (jobs_match.group(1), int(jobs_match.group(2)))
            answer = self.jobs.get(
                key,
                {
                    "jobs": [
                        {
                            "id": 7001,
                            "name": "scheduled-job",
                            "conclusion": "failure",
                            "steps": [
                                {"name": "Checkout", "conclusion": "success"},
                                {"name": "Run scheduled task", "conclusion": "failure"},
                            ],
                        }
                    ]
                },
            )
            if isinstance(answer, Exception):
                raise answer
            return answer

        raise AssertionError(f"Unexpected API GET path: {path}")

    def fetch_actions_job_log(
        self, owner: str, repo_name: str, job_id: int, _token: str | None = None
    ) -> str:
        repo = f"{owner}/{repo_name}"
        answer = self.logs.get((repo, job_id), "line 1\nERROR: scheduled task failed\n")
        if isinstance(answer, Exception):
            raise answer
        return answer

    def fetch_issues(
        self,
        repo: str,
        _token: str,
        *,
        labels=None,
        page: int = 1,
        per_page: int = 100,
        state: str = "open",
        since: str | None = None,
    ) -> list[dict[str, object]]:
        if page > 1:
            return []
        answer = self.issues.get(repo, [])
        if isinstance(answer, Exception):
            raise answer
        since_dt = check_durable_tracker_liveness._parse_iso(since) if since else None
        filtered: list[dict[str, object]] = []
        for item in answer:
            item_state = str(item.get("state") or "open")
            if state != "all" and item_state != state:
                continue
            if since_dt is not None:
                updated_raw = str(item.get("updated_at") or item.get("created_at") or "")
                if not updated_raw:
                    continue
                if check_durable_tracker_liveness._parse_iso(updated_raw) < since_dt:
                    continue
            filtered.append(item)
        return filtered

    def create_issue(
        self,
        repo: str,
        _token: str,
        title: str,
        body: str | None,
        labels: list[str] | None,
    ) -> dict[str, object]:
        if repo in self.open_errors:
            raise self.open_errors[repo]
        number = self._next_issue_number
        self._next_issue_number += 1
        now_iso = _NOW.isoformat().replace("+00:00", "Z")
        actor_login = (
            str(self.authenticated_user.get("login") or "stranske")
            if isinstance(self.authenticated_user, dict)
            else "stranske"
        )
        user_payload: dict[str, object] = {"login": actor_login}
        if isinstance(self.authenticated_user, dict) and "id" in self.authenticated_user:
            user_payload["id"] = self.authenticated_user["id"]
        issue = {
            "id": number + 1000,
            "number": number,
            "state": "open",
            "title": title,
            "body": body or "",
            "labels": list(labels or []),
            "user": user_payload,
            "performed_via_github_app": None,
            "created_at": now_iso,
            "updated_at": now_iso,
            "html_url": f"https://github.com/{repo}/issues/{number}",
        }
        self.created_issues.append({"repo": repo, **issue})
        existing = self.issues.setdefault(repo, [])
        if isinstance(existing, list):
            existing.append(issue)
        return issue

    def close_issue(
        self, repo: str, issue_number: int, _token: str, **_kwargs
    ) -> dict[str, object]:
        if (repo, issue_number) in self.close_errors:
            raise self.close_errors[(repo, issue_number)]
        self.closed_issues.append((repo, issue_number))
        existing = self.issues.get(repo)
        if isinstance(existing, list):
            now_iso = _NOW.isoformat().replace("+00:00", "Z")
            for item in existing:
                if item.get("number") == issue_number:
                    item["state"] = "closed"
                    item["updated_at"] = now_iso
        return {"number": issue_number, "state": "closed"}

    def create_issue_comment(
        self, repo: str, issue_number: int, _token: str, body: str
    ) -> dict[str, object]:
        key = (repo, issue_number)
        if key in self.comment_errors:
            raise self.comment_errors[key]
        self.comments.append((repo, issue_number, body))
        self.issue_comment_history.setdefault(key, []).append(body)
        return {"body": body}

    def fetch_issue_comments(
        self, repo: str, issue_number: int, _token: str
    ) -> list[dict[str, str]]:
        return [{"body": body} for body in self.issue_comment_history.get((repo, issue_number), [])]

    def seed_ownership_receipt(self, repo: str, number: int, workflow: str) -> None:
        receipt = check_durable_tracker_liveness._dead_schedule_ownership_receipt(
            repo, workflow, number + 1000, number, "test-token"
        )
        self.issue_comment_history[(repo, number)] = [receipt]

    def install(self, monkeypatch) -> None:
        monkeypatch.setattr(check_durable_tracker_liveness, "_gh_api", self.gh_api)
        monkeypatch.setattr(
            check_durable_tracker_liveness.api_client,
            "fetch_actions_job_log",
            self.fetch_actions_job_log,
        )
        monkeypatch.setattr(
            check_durable_tracker_liveness.api_client,
            "fetch_issues",
            self.fetch_issues,
        )
        monkeypatch.setattr(
            check_durable_tracker_liveness.api_client,
            "create_issue",
            self.create_issue,
        )
        monkeypatch.setattr(
            check_durable_tracker_liveness.api_client,
            "close_issue",
            self.close_issue,
        )
        monkeypatch.setattr(
            check_durable_tracker_liveness.api_client,
            "create_issue_comment",
            self.create_issue_comment,
        )
        monkeypatch.setattr(
            check_durable_tracker_liveness.api_client,
            "fetch_issue_comments",
            self.fetch_issue_comments,
        )


def test_find_dead_schedules_names_two_failures_with_no_success_for_eight_days(
    monkeypatch,
) -> None:
    api = _SavedFleetApi()
    repo_weekly = "stranske/Trend_Model_Project"
    repo_never = "stranske/trip-planner"
    repo_quiet = "stranske/Ready"

    api.add_repo(
        repo_weekly,
        failed_runs=[
            _sched_run(102, "settings-effectiveness.yml", _iso_ago(days=0.5), repo=repo_weekly),
            _sched_run(101, "settings-effectiveness.yml", _iso_ago(days=7.5), repo=repo_weekly),
        ],
    )
    api.add_workflow(
        repo_weekly,
        "settings-effectiveness.yml",
        last_good=[
            _sched_run(
                90,
                "settings-effectiveness.yml",
                _iso_ago(days=20),
                conclusion="success",
                repo=repo_weekly,
            )
        ],
    )
    api.add_repo(
        repo_never,
        failed_runs=[
            _sched_run(202, "baseline-report.yml", _iso_ago(days=0.5), repo=repo_never),
            _sched_run(201, "baseline-report.yml", _iso_ago(days=7.5), repo=repo_never),
        ],
    )
    api.add_workflow(repo_never, "baseline-report.yml", last_good=[])
    api.add_repo(repo_quiet, failed_runs=[])
    api.install(monkeypatch)

    result = check_durable_tracker_liveness.find_dead_schedules(
        repos=[repo_weekly, repo_never, repo_quiet],
        token="test-token",
        now=_NOW,
    )

    assert {(d["repo"], d["workflow"]) for d in result["dead"]} == {
        (repo_weekly, "settings-effectiveness.yml"),
        (repo_never, "baseline-report.yml"),
    }
    assert result["workflows_looked_at"] == 2
    assert result["not_read"] == []
    # Quiet repo never had individual workflow or last-good queries issued.
    assert not any(f"repos/{repo_quiet}/actions/workflows/" in p for p in api.get_paths)


def test_find_dead_schedules_daily_after_three_days_and_weekly_not(monkeypatch) -> None:
    api = _SavedFleetApi()
    repo_daily = "stranske/Manager-Database"
    repo_weekly = "stranske/Trend_Model_Project"

    # Daily workflow: failed every night for 3 nights, last good 4 days ago -> DEAD.
    api.add_repo(
        repo_daily,
        failed_runs=[
            _sched_run(303, "nightly.yml", _iso_ago(days=1), repo=repo_daily),
            _sched_run(302, "nightly.yml", _iso_ago(days=2), repo=repo_daily),
            _sched_run(301, "nightly.yml", _iso_ago(days=3), repo=repo_daily),
            # Another daily workflow with last good only 2 days ago -> NOT dead yet.
            _sched_run(312, "hourly-sync.yml", _iso_ago(hours=6), repo=repo_daily),
            _sched_run(311, "hourly-sync.yml", _iso_ago(hours=30), repo=repo_daily),
        ],
    )
    api.add_workflow(
        repo_daily,
        "nightly.yml",
        last_good=[
            _sched_run(300, "nightly.yml", _iso_ago(days=4), conclusion="success", repo=repo_daily)
        ],
    )
    api.add_workflow(
        repo_daily,
        "hourly-sync.yml",
        last_good=[
            _sched_run(
                310,
                "hourly-sync.yml",
                _iso_ago(days=2),
                conclusion="success",
                repo=repo_daily,
            )
        ],
    )

    # Non-daily (weekly/twice-weekly) workflow: 2 failures spaced 3.5 days apart,
    # last good 5 days ago (< 8 days) -> NOT dead.
    api.add_repo(
        repo_weekly,
        failed_runs=[
            _sched_run(402, "weekly-audit.yml", _iso_ago(days=0.5), repo=repo_weekly),
            _sched_run(401, "weekly-audit.yml", _iso_ago(days=4.0), repo=repo_weekly),
        ],
    )
    api.add_workflow(
        repo_weekly,
        "weekly-audit.yml",
        last_good=[
            _sched_run(
                400,
                "weekly-audit.yml",
                _iso_ago(days=5.0),
                conclusion="success",
                repo=repo_weekly,
            )
        ],
    )
    api.install(monkeypatch)

    result = check_durable_tracker_liveness.find_dead_schedules(
        repos=[repo_daily, repo_weekly],
        token="test-token",
        now=_NOW,
    )

    assert [
        (d["repo"], d["workflow"], d["daily"], d["threshold_days"]) for d in result["dead"]
    ] == [(repo_daily, "nightly.yml", True, 3)]


HEALTH_68_COMPARE_STEP = "Compare consumer repos to templates"
HEALTH_68_COMPLETED_STEP = "Record completed comparison"


def _health_68_job_steps(
    *,
    compare_conclusion: str,
    marker_conclusion: str | None,
) -> dict[str, object]:
    steps: list[dict[str, str]] = [
        {"name": "Checkout Workflows repo", "conclusion": "success"},
        {"name": HEALTH_68_COMPARE_STEP, "conclusion": compare_conclusion},
    ]
    if marker_conclusion is not None:
        steps.append({"name": HEALTH_68_COMPLETED_STEP, "conclusion": marker_conclusion})
    return {
        "jobs": [
            {
                "id": 8001,
                "name": "Validate consumer repo drift",
                "conclusion": compare_conclusion,
                "steps": steps,
            }
        ]
    }


def test_find_dead_schedules_health_68_drift_failure_is_not_dead(monkeypatch) -> None:
    """Health 68 may fail the job when drift blocks; that is not a dead schedule (#6800)."""
    api = _SavedFleetApi()
    repo = "stranske/Workflows"
    wf = "health-68-consumer-sync-drift.yml"
    drift_runs = [
        _sched_run(529, wf, _iso_ago(days=n), conclusion="failure", repo=repo) for n in range(1, 6)
    ]
    api.add_repo(repo, failed_runs=drift_runs)
    api.add_workflow(
        repo,
        wf,
        last_good=[
            _sched_run(
                517,
                wf,
                _iso_ago(days=6),
                conclusion="success",
                repo=repo,
            )
        ],
    )
    api.add_workflow_scheduled_runs(repo, wf, drift_runs)
    for run in drift_runs:
        run_id = int(run["id"])
        api.jobs[(repo, run_id)] = _health_68_job_steps(
            compare_conclusion="failure",
            marker_conclusion="success",
        )
    api.jobs[(repo, 517)] = _health_68_job_steps(
        compare_conclusion="success",
        marker_conclusion="success",
    )
    api.install(monkeypatch)

    result = check_durable_tracker_liveness.find_dead_schedules(
        repos=[repo],
        token="test-token",
        now=_NOW,
    )

    assert result["dead"] == []


def test_find_dead_schedules_health_68_success_without_marker_stays_dead(monkeypatch) -> None:
    """Bare workflow success without a marker must not count as operational (#6800)."""
    api = _SavedFleetApi()
    repo = "stranske/Workflows"
    wf = "health-68-consumer-sync-drift.yml"
    drift_runs = [
        _sched_run(520 + n, wf, _iso_ago(days=n), conclusion="failure", repo=repo)
        for n in range(1, 6)
    ]
    bogus_success = _sched_run(
        510,
        wf,
        _iso_ago(hours=12),
        conclusion="success",
        repo=repo,
    )
    api.add_repo(repo, failed_runs=drift_runs)
    api.add_workflow(repo, wf, last_good=[])
    api.add_workflow_scheduled_runs(repo, wf, drift_runs + [bogus_success])
    for run in drift_runs:
        run_id = int(run["id"])
        api.jobs[(repo, run_id)] = _health_68_job_steps(
            compare_conclusion="failure",
            marker_conclusion="skipped",
        )
    api.jobs[(repo, int(bogus_success["id"]))] = _health_68_job_steps(
        compare_conclusion="success",
        marker_conclusion=None,
    )
    api.install(monkeypatch)

    result = check_durable_tracker_liveness.find_dead_schedules(
        repos=[repo],
        token="test-token",
        now=_NOW,
    )

    assert any(d["workflow"] == wf for d in result["dead"])


def test_find_dead_schedules_health_68_marker_skipped_is_dead(monkeypatch) -> None:
    """Token/config failures skip the marker step; those runs still count as dead."""
    api = _SavedFleetApi()
    repo = "stranske/Workflows"
    wf = "health-68-consumer-sync-drift.yml"
    drift_runs = [
        _sched_run(520 + n, wf, _iso_ago(days=n), conclusion="failure", repo=repo)
        for n in range(1, 6)
    ]
    api.add_repo(repo, failed_runs=drift_runs)
    api.add_workflow(repo, wf, last_good=[])
    api.add_workflow_scheduled_runs(repo, wf, drift_runs)
    for run in drift_runs:
        run_id = int(run["id"])
        api.jobs[(repo, run_id)] = _health_68_job_steps(
            compare_conclusion="failure",
            marker_conclusion="skipped",
        )
    api.install(monkeypatch)

    result = check_durable_tracker_liveness.find_dead_schedules(
        repos=[repo],
        token="test-token",
        now=_NOW,
    )

    assert any(d["workflow"] == wf for d in result["dead"])


def test_find_dead_schedules_health_68_compare_cancelled_is_dead(monkeypatch) -> None:
    """Cancelled comparisons without a successful marker still count as dead."""
    api = _SavedFleetApi()
    repo = "stranske/Workflows"
    wf = "health-68-consumer-sync-drift.yml"
    drift_runs = [
        _sched_run_job_timeout_cancelled(520 + n, wf, _iso_ago(days=n), repo=repo)
        for n in range(1, 6)
    ]
    api.add_repo(repo, failed_runs=drift_runs)
    api.add_workflow(repo, wf, last_good=[])
    api.add_workflow_scheduled_runs(repo, wf, drift_runs)
    for run in drift_runs:
        run_id = int(run["id"])
        api.jobs[(repo, run_id)] = _health_68_job_steps(
            compare_conclusion="cancelled",
            marker_conclusion=None,
        )
    api.install(monkeypatch)

    result = check_durable_tracker_liveness.find_dead_schedules(
        repos=[repo],
        token="test-token",
        now=_NOW,
    )

    assert any(d["workflow"] == wf for d in result["dead"])


def test_find_dead_schedules_required_step_jobs_error_marks_workflow_not_read(
    monkeypatch,
) -> None:
    """Jobs API errors during completed_step filtering must not abort the fleet scan."""
    api = _SavedFleetApi()
    repo_h68 = "stranske/Workflows"
    repo_other = "stranske/Manager-Database"
    wf_h68 = "health-68-consumer-sync-drift.yml"
    drift_runs = [
        _sched_run(529, wf_h68, _iso_ago(days=n), conclusion="failure", repo=repo_h68)
        for n in range(1, 4)
    ]
    api.add_repo(
        repo_h68,
        failed_runs=drift_runs,
    )
    api.add_workflow(repo_h68, wf_h68, last_good=[])
    for run in drift_runs:
        api.jobs[(repo_h68, int(run["id"]))] = RuntimeError("GitHub API error 403: Forbidden")

    api.add_repo(
        repo_other,
        failed_runs=[
            _sched_run(803, "nightly.yml", _iso_ago(days=1), repo=repo_other),
            _sched_run(802, "nightly.yml", _iso_ago(days=2), repo=repo_other),
            _sched_run(801, "nightly.yml", _iso_ago(days=3), repo=repo_other),
        ],
    )
    api.add_workflow(
        repo_other,
        "nightly.yml",
        last_good=[
            _sched_run(
                800,
                "nightly.yml",
                _iso_ago(days=20),
                conclusion="success",
                repo=repo_other,
            )
        ],
    )
    api.install(monkeypatch)

    result = check_durable_tracker_liveness.find_dead_schedules(
        repos=[repo_h68, repo_other],
        token="test-token",
        now=_NOW,
    )

    assert (repo_other, "nightly.yml") in {(d["repo"], d["workflow"]) for d in result["dead"]}
    assert not any(d["workflow"] == wf_h68 for d in result["dead"])
    assert len(result["not_read"]) == 1
    assert result["not_read"][0]["repo"] == repo_h68
    assert result["not_read"][0]["workflow"] == wf_h68
    assert "403" in result["not_read"][0]["error"]


def test_find_dead_schedules_daily_with_timeout_failures_flagged_dead(monkeypatch) -> None:
    """Alternating failure, timed_out, and job-timeout cancelled runs count as daily failures."""
    api = _SavedFleetApi()
    repo = "stranske/Workflows"
    wf = "health-85-ci-time-budget.yml"

    api.add_repo(
        repo,
        failed_runs=[
            _sched_run(525, wf, _iso_ago(days=1), conclusion="failure", repo=repo),
            _sched_run_job_timeout_cancelled(524, wf, _iso_ago(days=2), repo=repo),
            _sched_run(523, wf, _iso_ago(days=3), conclusion="timed_out", repo=repo),
            _sched_run_job_timeout_cancelled(522, wf, _iso_ago(days=4), repo=repo),
            _sched_run(521, wf, _iso_ago(days=5), conclusion="failure", repo=repo),
        ],
    )
    api.add_workflow(
        repo,
        wf,
        last_good=[
            _sched_run(520, wf, _iso_ago(days=6), conclusion="success", repo=repo),
        ],
    )
    api.install(monkeypatch)

    result = check_durable_tracker_liveness.find_dead_schedules(
        repos=[repo],
        token="test-token",
        now=_NOW,
    )

    assert len(result["dead"]) == 1
    dead = result["dead"][0]
    assert (dead["repo"], dead["workflow"], dead["daily"], dead["threshold_days"]) == (
        repo,
        wf,
        True,
        3,
    )
    assert dead["failure_count"] >= 5


def test_find_dead_schedules_ignores_short_concurrency_cancelled_runs(monkeypatch) -> None:
    api = _SavedFleetApi()
    repo = "stranske/Workflows"
    wf = "maint-82-sync-dependency-campaign.yml"
    from datetime import timedelta

    short_created = _iso_ago(days=1)
    short_started = short_created
    short_updated = (
        (check_durable_tracker_liveness._parse_iso(short_created) + timedelta(minutes=3))
        .isoformat()
        .replace("+00:00", "Z")
    )

    api.add_repo(
        repo,
        failed_runs=[
            _sched_run(801, wf, _iso_ago(days=2), conclusion="failure", repo=repo),
            _sched_run(
                802,
                wf,
                short_created,
                conclusion="cancelled",
                repo=repo,
                run_started_at=short_started,
                updated_at=short_updated,
            ),
            _sched_run(
                803,
                wf,
                _iso_ago(hours=12),
                conclusion="cancelled",
                repo=repo,
                run_started_at=_iso_ago(hours=12),
                updated_at=(
                    check_durable_tracker_liveness._parse_iso(_iso_ago(hours=12))
                    + timedelta(minutes=4)
                )
                .isoformat()
                .replace("+00:00", "Z"),
            ),
        ],
    )
    api.add_workflow(
        repo,
        wf,
        last_good=[
            _sched_run(800, wf, _iso_ago(days=10), conclusion="success", repo=repo),
        ],
    )
    api.install(monkeypatch)

    result = check_durable_tracker_liveness.find_dead_schedules(
        repos=[repo],
        token="test-token",
        now=_NOW,
    )

    assert result["dead"] == []


def test_find_dead_schedules_one_failure_is_not_dead(monkeypatch) -> None:
    api = _SavedFleetApi()
    repo = "stranske/Manager-Database"
    api.add_repo(
        repo,
        failed_runs=[_sched_run(501, "nightly.yml", _iso_ago(days=1), repo=repo)],
    )
    api.add_workflow(repo, "nightly.yml", last_good=[])
    api.install(monkeypatch)

    result = check_durable_tracker_liveness.find_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )

    assert result["dead"] == []
    assert result["workflows_looked_at"] == 1


def test_find_dead_schedules_success_in_between_is_not_dead(monkeypatch) -> None:
    api = _SavedFleetApi()
    repo = "stranske/Manager-Database"
    # Workflow 1: two failures with a good run in between (even > 3 days ago for daily).
    # Workflow 2: two failures followed by a newer good run (already recovered).
    api.add_repo(
        repo,
        failed_runs=[
            _sched_run(603, "intermittent.yml", _iso_ago(days=1), repo=repo),
            _sched_run(602, "intermittent.yml", _iso_ago(days=5), repo=repo),
            _sched_run(601, "intermittent.yml", _iso_ago(days=6), repo=repo),
            _sched_run(612, "recovered.yml", _iso_ago(days=2), repo=repo),
            _sched_run(611, "recovered.yml", _iso_ago(days=3), repo=repo),
        ],
    )
    api.add_workflow(
        repo,
        "intermittent.yml",
        last_good=[
            _sched_run(
                605,
                "intermittent.yml",
                _iso_ago(days=4),
                conclusion="success",
                repo=repo,
            )
        ],
    )
    api.add_workflow(
        repo,
        "recovered.yml",
        last_good=[
            _sched_run(
                615,
                "recovered.yml",
                _iso_ago(hours=6),
                conclusion="success",
                repo=repo,
            )
        ],
    )
    api.install(monkeypatch)

    result = check_durable_tracker_liveness.find_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )

    assert result["dead"] == []


def test_find_dead_schedules_excludes_actions_off_disabled_and_marks_not_read(
    monkeypatch,
) -> None:
    api = _SavedFleetApi()
    api.add_repo("stranske/Counter_Risk", actions_enabled=False)
    api.add_repo(
        "stranske/Manager-Database",
        failed_runs=[
            _sched_run(702, "disabled.yml", _iso_ago(days=1), repo="stranske/Manager-Database"),
            _sched_run(701, "disabled.yml", _iso_ago(days=2), repo="stranske/Manager-Database"),
        ],
    )
    api.add_workflow(
        "stranske/Manager-Database",
        "disabled.yml",
        state="disabled_manually",
        last_good=[],
    )
    api.permissions["stranske/Unreadable-Repo"] = RuntimeError("GitHub API error 403: Forbidden")
    api.install(monkeypatch)

    result = check_durable_tracker_liveness.find_dead_schedules(
        repos=[
            "stranske/Counter_Risk",
            "stranske/Manager-Database",
            "stranske/Unreadable-Repo",
        ],
        token="test-token",
        now=_NOW,
    )

    assert result["repos_skipped_actions_off"] == ["stranske/Counter_Risk"]
    assert result["dead"] == []
    assert len(result["not_read"]) == 1
    assert result["not_read"][0]["repo"] == "stranske/Unreadable-Repo"
    assert not any("Counter_Risk/actions/runs" in p for p in api.get_paths)

    summary = check_durable_tracker_liveness.format_dead_schedule_summary(result)
    assert "not read: 1" in summary
    assert "`stranske/Unreadable-Repo`: not read" in summary
    assert "dead 0" in summary


def test_find_dead_schedules_repo_scheduled_runs_404_marks_not_read(monkeypatch) -> None:
    """Repository-wide /actions/runs 404 must not count as an empty successful scan."""
    api = _SavedFleetApi()
    repo = "stranske/Unreadable-Runs"
    api.add_repo(repo)
    api.failed_runs[repo] = RuntimeError("GitHub API error 404: {'message': 'Not Found'}")
    api.install(monkeypatch)

    result = check_durable_tracker_liveness.find_dead_schedules(
        repos=[repo],
        token="test-token",
        now=_NOW,
    )

    assert result["dead"] == []
    assert len(result["not_read"]) == 1
    assert result["not_read"][0]["repo"] == repo
    assert "404" in result["not_read"][0]["error"]
    assert repo not in result["repos_scanned"]


def test_fleet_repositories_includes_registered_consumers_and_workflows() -> None:
    repos = check_durable_tracker_liveness._fleet_repositories("stranske/Workflows")
    assert "stranske/Workflows" in repos
    assert "stranske/Manager-Database" in repos
    assert "stranske/Counter_Risk" in repos
    assert len(repos) == len({r.casefold() for r in repos})


def test_manage_dead_schedules_second_pass_opens_no_second_issue_and_uses_right_labels(
    monkeypatch,
) -> None:
    api = _SavedFleetApi()
    repo = "stranske/Manager-Database"
    api.add_repo(
        repo,
        failed_runs=[
            _sched_run(803, "nightly.yml", _iso_ago(days=1), repo=repo),
            _sched_run(802, "nightly.yml", _iso_ago(days=2), repo=repo),
            _sched_run(801, "nightly.yml", _iso_ago(days=3), repo=repo),
        ],
    )
    api.add_workflow(
        repo,
        "nightly.yml",
        last_good=[
            _sched_run(800, "nightly.yml", _iso_ago(days=20), conclusion="success", repo=repo)
        ],
    )
    api.jobs[(repo, 803)] = {
        "jobs": [
            {
                "id": 9901,
                "name": "nightly-ingest",
                "conclusion": "failure",
                "steps": [
                    {"name": "Checkout", "conclusion": "success"},
                    {"name": "Sync database", "conclusion": "failure"},
                ],
            }
        ]
    }
    api.logs[(repo, 9901)] = "\n".join(f"log-line-{idx}" for idx in range(1, 26)) + "\n"
    api.install(monkeypatch)

    first = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )
    assert len(first["opened"]) == 1
    assert len(api.created_issues) == 1
    created = api.created_issues[0]
    assert created["repo"] == repo
    assert created["labels"] == ["priority:normal"]
    assert "automated" not in created["labels"]
    body = str(created["body"])
    assert check_durable_tracker_liveness.dead_schedule_marker("nightly.yml") in body
    assert "nightly-ingest" in body
    assert "Sync database" in body
    assert "log-line-11" in body
    assert "log-line-25" in body
    assert "log-line-10" not in body
    assert "Effect to look for after the merge" in body

    # Second pass (even 2 days later) must not open a second issue.
    from datetime import timedelta

    second = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW + timedelta(days=2)
    )
    assert second["opened"] == []
    assert len(second["already_open"]) == 1
    assert len(api.created_issues) == 1


def test_manage_dead_schedules_leaves_manual_issue_from_same_account_open(monkeypatch) -> None:
    api = _SavedFleetApi()
    repo = "stranske/Trend_Model_Project"
    workflow = "removed.yml"
    api.authenticated_user = {"login": "stranske", "id": 12345}
    api.add_repo(
        repo,
        issues=[
            {
                "number": 77,
                "title": check_durable_tracker_liveness.dead_schedule_issue_title(workflow),
                "body": check_durable_tracker_liveness.dead_schedule_marker(workflow),
                "user": {"login": "stranske", "id": 12345},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=1),
            }
        ],
    )
    api.install(monkeypatch)

    report = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )

    assert report["closed"] == []
    assert api.closed_issues == []
    assert api.comments == []


@pytest.mark.parametrize("state", ["open", "closed"])
def test_manage_dead_schedules_keeps_edited_alert_in_dedup_and_budget(monkeypatch, state) -> None:
    api = _SavedFleetApi()
    repo = "stranske/Manager-Database"
    api.add_repo(
        repo,
        failed_runs=[
            _sched_run(803, "nightly.yml", _iso_ago(days=1), repo=repo),
            _sched_run(802, "nightly.yml", _iso_ago(days=2), repo=repo),
        ],
    )
    api.add_workflow(repo, "nightly.yml")
    api.install(monkeypatch)
    first = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW, max_open_per_day=1
    )
    (alert,) = api.issues[repo]
    assert [item["number"] for item in first["opened"]] == [alert["number"]]
    alert["title"] = "Investigate recurring nightly failures"
    alert["state"] = state

    api.failed_runs[repo].extend(
        [
            _sched_run(805, "daily.yml", _iso_ago(days=1), repo=repo),
            _sched_run(804, "daily.yml", _iso_ago(days=2), repo=repo),
        ]
    )
    api.add_workflow(repo, "daily.yml")
    report = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW, max_open_per_day=1
    )

    assert report["opened"] == []
    assert {item["workflow"] for item in report["deferred"]} == (
        {"daily.yml"} if state == "open" else {"daily.yml", "nightly.yml"}
    )
    assert [item["number"] for item in report["already_open"]] == (
        [alert["number"]] if state == "open" else []
    )
    assert len(api.created_issues) == 1


def test_manage_dead_schedules_closes_renamed_alert_with_its_own_receipt(monkeypatch) -> None:
    api = _SavedFleetApi()
    repo = "stranske/Manager-Database"
    workflow = "nightly.yml"
    api.add_repo(
        repo,
        failed_runs=[
            _sched_run(803, workflow, _iso_ago(days=1), repo=repo),
            _sched_run(802, workflow, _iso_ago(days=2), repo=repo),
        ],
    )
    api.add_workflow(repo, workflow)
    api.install(monkeypatch)
    first = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )
    assert first["write_errors"] == []
    (alert,) = api.issues[repo]
    number = alert["number"]
    alert["title"] = "Investigate nightly failures"
    unrelated_issue = {**alert, "id": 1777, "number": 777}
    api.issues[repo].append(unrelated_issue)
    api.issue_comment_history[(repo, 777)] = list(api.issue_comment_history[(repo, number)])
    alert["body"] = check_durable_tracker_liveness.dead_schedule_marker("other.yml")
    api.failed_runs[repo].clear()
    api.files[(repo, workflow)] = False

    changed_marker = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )

    assert changed_marker["closed"] == []
    assert api.closed_issues == []

    alert["body"] = unrelated_issue["body"]
    recovered = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )

    assert [issue["number"] for issue in recovered["closed"]] == [number]
    assert api.closed_issues == [(repo, number)]
    assert unrelated_issue["state"] == "open"


def test_manage_dead_schedules_keeps_alert_when_receipt_write_fails(monkeypatch) -> None:
    api = _SavedFleetApi()
    repo = "stranske/Manager-Database"
    workflow = "nightly.yml"
    api.add_repo(
        repo,
        failed_runs=[
            _sched_run(803, workflow, _iso_ago(days=1), repo=repo),
            _sched_run(802, workflow, _iso_ago(days=2), repo=repo),
        ],
    )
    api.add_workflow(repo, workflow)
    api.comment_errors[(repo, 500)] = RuntimeError("GitHub API error 403")
    api.install(monkeypatch)

    first = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )

    assert [issue["number"] for issue in first["opened"]] == [500]
    assert first["refused_writes"] == 1
    assert first["write_errors"][0]["action"] == "record ownership"

    rerun = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )

    assert [issue["number"] for issue in rerun["already_open"]] == [500]
    assert rerun["opened"] == []
    assert len(api.created_issues) == 1

    api.failed_runs[repo].clear()
    api.files[(repo, workflow)] = False
    report = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )

    assert report["closed"] == []
    assert api.closed_issues == []


def test_manage_dead_schedules_closes_on_good_run_after_open_only(monkeypatch) -> None:
    api = _SavedFleetApi()
    repo = "stranske/Manager-Database"
    opened_at = _iso_ago(days=2)
    marker = check_durable_tracker_liveness.dead_schedule_marker("nightly.yml")
    existing_issue = {
        "number": 42,
        "title": check_durable_tracker_liveness.dead_schedule_issue_title("nightly.yml"),
        "body": f"{marker}\n\nbody",
        "user": {"login": "stranske"},
        "performed_via_github_app": None,
        "created_at": opened_at,
        "html_url": f"https://github.com/{repo}/issues/42",
    }

    # Case 1: last good run was BEFORE the issue was opened -> stays open.
    api.add_repo(repo, failed_runs=[], issues=[dict(existing_issue)])
    api.seed_ownership_receipt(repo, 42, "nightly.yml")
    api.add_workflow(
        repo,
        "nightly.yml",
        last_good=[
            _sched_run(900, "nightly.yml", _iso_ago(days=10), conclusion="success", repo=repo)
        ],
    )
    api.install(monkeypatch)

    still_open = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )
    assert still_open["closed"] == []
    assert len(still_open["already_open"]) == 1
    assert api.closed_issues == []

    # Case 2: a good scheduled run completes AFTER the issue was opened -> closes it.
    api.add_workflow(
        repo,
        "nightly.yml",
        last_good=[
            _sched_run(905, "nightly.yml", _iso_ago(hours=3), conclusion="success", repo=repo)
        ],
    )
    recovered = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )
    assert len(recovered["closed"]) == 1
    assert api.closed_issues == [(repo, 42)]
    assert len(api.comments) == 1
    assert "first good scheduled run succeeded" in api.comments[0][2]


def test_manage_dead_schedules_close_comment_for_completed_drift(monkeypatch) -> None:
    """Closing on a drift-blocking run must not say the schedule merely succeeded."""
    api = _SavedFleetApi()
    repo = "stranske/Workflows"
    wf = "health-68-consumer-sync-drift.yml"
    opened_at = _iso_ago(days=2)
    marker = check_durable_tracker_liveness.dead_schedule_marker(wf)
    api.add_repo(
        repo,
        failed_runs=[],
        issues=[
            {
                "number": 88,
                "title": check_durable_tracker_liveness.dead_schedule_issue_title(wf),
                "body": f"{marker}\n\nbody",
                "user": {"login": "stranske"},
                "performed_via_github_app": None,
                "created_at": opened_at,
                "html_url": f"https://github.com/{repo}/issues/88",
            }
        ],
    )
    good_drift_run = _sched_run(
        910,
        wf,
        _iso_ago(hours=4),
        conclusion="failure",
        repo=repo,
    )
    api.add_workflow(repo, wf, last_good=[])
    api.add_workflow_scheduled_runs(repo, wf, [good_drift_run])
    api.seed_ownership_receipt(repo, 88, wf)
    api.jobs[(repo, int(good_drift_run["id"]))] = _health_68_job_steps(
        compare_conclusion="failure",
        marker_conclusion="success",
    )
    api.install(monkeypatch)

    recovered = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )
    assert len(recovered["closed"]) == 1
    comment = api.comments[0][2]
    assert "completed its comparison (drift reported)" in comment
    assert "first good scheduled run succeeded" not in comment


def test_manage_dead_schedules_closes_when_workflow_switched_off_or_file_gone(
    monkeypatch,
) -> None:
    api = _SavedFleetApi()
    repo = "stranske/Trend_Model_Project"
    api.add_repo(
        repo,
        failed_runs=[],
        issues=[
            {
                "number": 71,
                "title": check_durable_tracker_liveness.dead_schedule_issue_title(
                    "disabled-wf.yml"
                ),
                "body": check_durable_tracker_liveness.dead_schedule_marker("disabled-wf.yml"),
                "user": {"login": "stranske"},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
            {
                "number": 72,
                "title": check_durable_tracker_liveness.dead_schedule_issue_title("gone-wf.yml"),
                "body": check_durable_tracker_liveness.dead_schedule_marker("gone-wf.yml"),
                "user": {"login": "stranske"},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
        ],
    )
    api.add_workflow(repo, "disabled-wf.yml", state="disabled_manually", exists=True)
    api.add_workflow(repo, "gone-wf.yml", state="active", exists=False)
    api.seed_ownership_receipt(repo, 71, "disabled-wf.yml")
    api.seed_ownership_receipt(repo, 72, "gone-wf.yml")
    api.install(monkeypatch)

    report = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )

    assert len(report["closed"]) == 2
    assert set(api.closed_issues) == {(repo, 71), (repo, 72)}
    reasons = {item["number"]: item["reason"] for item in report["closed"]}
    assert "switched off" in reasons[71]
    assert "gone" in reasons[72]


def test_manage_dead_schedules_opens_at_most_three_per_day_oldest_first(monkeypatch) -> None:
    api = _SavedFleetApi()
    repos = []
    # Create 5 dead workflows with distinct last-good dates (out of order).
    specs = [
        ("stranske/Repo-C", "wf-c.yml", 20),
        ("stranske/Repo-A", "wf-a.yml", 60),
        ("stranske/Repo-E", "wf-e.yml", 10),
        ("stranske/Repo-B", "wf-b.yml", 40),
        ("stranske/Repo-D", "wf-d.yml", 15),
    ]
    for idx, (repo, wf_file, last_good_days_ago) in enumerate(specs, start=1):
        repos.append(repo)
        api.add_repo(
            repo,
            failed_runs=[
                _sched_run(idx * 10 + 2, wf_file, _iso_ago(days=0.5), repo=repo),
                _sched_run(idx * 10 + 1, wf_file, _iso_ago(days=5.5), repo=repo),
            ],
        )
        api.add_workflow(
            repo,
            wf_file,
            last_good=[
                _sched_run(
                    idx * 10,
                    wf_file,
                    _iso_ago(days=last_good_days_ago),
                    conclusion="success",
                    repo=repo,
                )
            ],
        )
    api.install(monkeypatch)

    first = check_durable_tracker_liveness.manage_dead_schedules(
        repos=repos, token="test-token", now=_NOW
    )
    assert [item["workflow"] for item in first["opened"]] == ["wf-a.yml", "wf-b.yml", "wf-c.yml"]
    assert len(first["deferred"]) == 2

    # Same-day second run must respect the 3/day cap across runs.
    second = check_durable_tracker_liveness.manage_dead_schedules(
        repos=repos, token="test-token", now=_NOW
    )
    assert second["opened"] == []


def test_manage_dead_schedules_counts_closed_same_day_alerts_toward_daily_budget(
    monkeypatch,
) -> None:
    api = _SavedFleetApi()
    repos = []
    specs = [
        ("stranske/Repo-A", "wf-a.yml", 60),
        ("stranske/Repo-B", "wf-b.yml", 50),
        ("stranske/Repo-C", "wf-c.yml", 40),
        ("stranske/Repo-D", "wf-d.yml", 30),
        ("stranske/Repo-E", "wf-e.yml", 20),
    ]
    for idx, (repo, wf_file, last_good_days_ago) in enumerate(specs, start=1):
        repos.append(repo)
        api.add_repo(
            repo,
            failed_runs=[
                _sched_run(idx * 10 + 2, wf_file, _iso_ago(days=0.5), repo=repo),
                _sched_run(idx * 10 + 1, wf_file, _iso_ago(days=5.5), repo=repo),
            ],
        )
        api.add_workflow(
            repo,
            wf_file,
            last_good=[
                _sched_run(
                    idx * 10,
                    wf_file,
                    _iso_ago(days=last_good_days_ago),
                    conclusion="success",
                    repo=repo,
                )
            ],
        )

    # A marked alert created yesterday and closed today must NOT consume today's budget.
    api.issues["stranske/Repo-D"].append(
        {
            "number": 401,
            "state": "closed",
            "title": check_durable_tracker_liveness.dead_schedule_issue_title("old-wf.yml"),
            "body": check_durable_tracker_liveness.dead_schedule_marker("old-wf.yml"),
            "user": {"login": "stranske"},
            "performed_via_github_app": None,
            "created_at": _iso_ago(days=1),
            "updated_at": _NOW.isoformat().replace("+00:00", "Z"),
        }
    )
    # An unmarked issue created and closed today must NOT consume today's budget.
    api.issues["stranske/Repo-E"].append(
        {
            "number": 402,
            "state": "closed",
            "title": "Unrelated issue closed today",
            "body": "No marker here.",
            "created_at": _NOW.isoformat().replace("+00:00", "Z"),
            "updated_at": _NOW.isoformat().replace("+00:00", "Z"),
        }
    )
    api.install(monkeypatch)

    first = check_durable_tracker_liveness.manage_dead_schedules(
        repos=repos, token="test-token", now=_NOW
    )
    assert [item["workflow"] for item in first["opened"]] == ["wf-a.yml", "wf-b.yml", "wf-c.yml"]

    # Close all three issues opened today (simulating manual closure or resolution).
    for opened in first["opened"]:
        api.close_issue(str(opened["repo"]), int(opened["number"]), "test-token")

    # Same-day rerun must still see 3 issues created today and open 0 more.
    rerun = check_durable_tracker_liveness.manage_dead_schedules(
        repos=repos, token="test-token", now=_NOW
    )
    assert rerun["opened"] == []
    assert len(rerun["deferred"]) == 5
    assert len(api.created_issues) == 3

    # Next day's run gets a fresh 3-issue budget.
    from datetime import timedelta

    next_day = check_durable_tracker_liveness.manage_dead_schedules(
        repos=repos, token="test-token", now=_NOW + timedelta(days=1)
    )
    assert [item["workflow"] for item in next_day["opened"]] == [
        "wf-a.yml",
        "wf-b.yml",
        "wf-c.yml",
    ]


def test_manage_dead_schedules_refused_write_counts_serves_others_and_exits_red(
    monkeypatch, tmp_path, capsys
) -> None:
    api = _SavedFleetApi()
    repo_refused = "stranske/Manager-Database"
    repo_ok = "stranske/Trend_Model_Project"

    for idx, (repo, wf_file) in enumerate(
        [(repo_refused, "nightly.yml"), (repo_ok, "settings-effectiveness.yml")],
        start=1,
    ):
        api.add_repo(
            repo,
            failed_runs=[
                _sched_run(idx * 100 + 2, wf_file, _iso_ago(days=0.5), repo=repo),
                _sched_run(idx * 100 + 1, wf_file, _iso_ago(days=7.5), repo=repo),
            ],
        )
        api.add_workflow(repo, wf_file, last_good=[])

    api.open_errors[repo_refused] = RuntimeError(
        "GitHub API error 403: Resource not accessible by integration"
    )
    api.install(monkeypatch)
    monkeypatch.setattr(check_durable_tracker_liveness, "_utc_now", lambda: _NOW)
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_fleet_repositories",
        lambda _current="stranske/Workflows": [repo_refused, repo_ok],
    )
    monkeypatch.setenv("GH_TOKEN", "owner-pat-fixture")
    summary_file = tmp_path / "summary.md"

    exit_code = check_durable_tracker_liveness.main(
        ["--dead-schedules", "--summary-file", str(summary_file)]
    )
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "1 fleet read(s) or write(s) refused" in captured.err
    assert [item["repo"] for item in api.created_issues] == [repo_ok]
    summary_text = summary_file.read_text(encoding="utf-8")
    assert "opened today: 1" in summary_text
    assert "Refused writes" in summary_text
    assert repo_refused in summary_text


def test_manage_dead_schedules_refused_read_counts_serves_others_and_exits_red(
    monkeypatch, tmp_path, capsys
) -> None:
    api = _SavedFleetApi()
    repo_bad = "stranske/Unreadable-Repo"
    repo_ok = "stranske/Trend_Model_Project"

    api.permissions[repo_bad] = RuntimeError("GitHub API error 403: Forbidden")
    api.add_repo(
        repo_ok,
        failed_runs=[
            _sched_run(202, "settings-effectiveness.yml", _iso_ago(days=0.5), repo=repo_ok),
            _sched_run(201, "settings-effectiveness.yml", _iso_ago(days=7.5), repo=repo_ok),
        ],
    )
    api.add_workflow(repo_ok, "settings-effectiveness.yml", last_good=[])
    api.install(monkeypatch)
    monkeypatch.setattr(check_durable_tracker_liveness, "_utc_now", lambda: _NOW)
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_fleet_repositories",
        lambda _current="stranske/Workflows": [repo_bad, repo_ok],
    )
    monkeypatch.setenv("GH_TOKEN", "owner-pat-fixture")
    summary_file = tmp_path / "summary.md"

    exit_code = check_durable_tracker_liveness.main(
        ["--dead-schedules", "--summary-file", str(summary_file)]
    )
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "1 fleet read(s) or write(s) refused" in captured.err
    assert [item["repo"] for item in api.created_issues] == [repo_ok]
    summary_text = summary_file.read_text(encoding="utf-8")
    assert "not read: 1" in summary_text
    assert f"`{repo_bad}`: not read" in summary_text
    assert "opened today: 1" in summary_text


def test_dead_schedules_missing_token_in_github_actions_exits_red(monkeypatch, capsys) -> None:
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")

    exit_code = check_durable_tracker_liveness.main(["--dead-schedules"])
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "OWNER_PR_PAT" in captured.err


def test_dead_schedules_nothing_dead_prints_dead_zero(monkeypatch, tmp_path, capsys) -> None:
    api = _SavedFleetApi()
    api.add_repo("stranske/Workflows", failed_runs=[])
    api.install(monkeypatch)
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_fleet_repositories",
        lambda _current="stranske/Workflows": ["stranske/Workflows"],
    )
    monkeypatch.setenv("GH_TOKEN", "owner-pat-fixture")
    summary_file = tmp_path / "summary.md"

    exit_code = check_durable_tracker_liveness.main(
        ["--dead-schedules", "--summary-file", str(summary_file)]
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    for text in (captured.out, summary_file.read_text(encoding="utf-8")):
        assert "scheduled workflows looked at: 0" in text
        assert "dead 0" in text
        assert "issue already open: 0" in text
        assert "opened today: 0" in text
        assert "closed today: 0" in text
        assert "not read: 0" in text


def test_generated_dead_schedule_issue_passes_issue_format_cli(tmp_path) -> None:
    import subprocess
    import sys

    entry = {
        "repo": "stranske/Manager-Database",
        "workflow": "nightly.yml",
        "workflow_path": ".github/workflows/nightly.yml",
        "failure_count": 8,
        "threshold_days": 3,
        "oldest_failure_at": _iso_ago(days=7),
        "latest_failure_at": _iso_ago(days=1),
        "latest_failed_run_url": "https://github.com/stranske/Manager-Database/actions/runs/999",
        "last_good_at": "2026-10-17T02:00:00Z",
        "last_good_url": "https://github.com/stranske/Manager-Database/actions/runs/111",
    }
    details = {
        # Include a banned adjective and backticks in job/step names and fences/headings
        # in the log tail to prove sanitization keeps issue_format.py happy.
        "failing_job": "Run `good` fast nightly",
        "failing_step": "Check `clean` output",
        "log_tail": "```bash\n## Tasks\nError: connection refused to postgres\n```",
    }
    title, body = check_durable_tracker_liveness.build_dead_schedule_issue(entry, details)
    assert "nightly.yml" in title
    assert "## Effect to look for after the merge" in body
    acceptance_section = body.split("## Acceptance Criteria", 1)[1].split("## ", 1)[0]
    assert "good scheduled run" not in acceptance_section.lower()

    # Validate via .github/scripts/issue_format.py CLI both from repo root and from
    # a simulated consumer checkout containing .github/workflows/nightly.yml.
    issue_format_script = Path(".github/scripts/issue_format.py").resolve()
    body_file = tmp_path / "issue-body.md"
    body_file.write_text(body, encoding="utf-8")

    result_root = subprocess.run(
        [sys.executable, str(issue_format_script), str(body_file)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result_root.returncode == 0, result_root.stdout + result_root.stderr

    consumer_root = tmp_path / "consumer"
    (consumer_root / ".github" / "workflows").mkdir(parents=True)
    (consumer_root / ".github" / "workflows" / "nightly.yml").write_text(
        "name: Nightly\n", encoding="utf-8"
    )
    result_consumer = subprocess.run(
        [sys.executable, str(issue_format_script), str(body_file)],
        cwd=consumer_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result_consumer.returncode == 0, result_consumer.stdout + result_consumer.stderr


def test_manage_dead_schedules_refuses_to_close_unowned_or_forged_marker_issues(
    monkeypatch,
) -> None:
    """Issues without verified Health 71 ownership must never be closed via OWNER_PR_PAT."""
    api = _SavedFleetApi()
    repo = "stranske/Trend_Model_Project"
    gone_marker = check_durable_tracker_liveness.dead_schedule_marker("gone-wf.yml")
    gone_title = check_durable_tracker_liveness.dead_schedule_issue_title("gone-wf.yml")

    api.add_repo(
        repo,
        failed_runs=[],
        issues=[
            # 1. Forged by an external/different user with exact title + leading marker.
            {
                "number": 101,
                "title": gone_title,
                "body": f"{gone_marker}\n\nforged by external user",
                "user": {"login": "mallory"},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
            # 2. Missing user metadata (fail-closed).
            {
                "number": 102,
                "title": gone_title,
                "body": f"{gone_marker}\n\nmissing author",
                "created_at": _iso_ago(days=3),
            },
            # 3. Same login, but opened via an unrelated GitHub App.
            {
                "number": 103,
                "title": gone_title,
                "body": f"{gone_marker}\n\nopened via app",
                "user": {"login": "stranske"},
                "performed_via_github_app": {"slug": "some-other-app"},
                "created_at": _iso_ago(days=3),
            },
            # 4. Same login, unrelated title (e.g. human bug report quoting marker).
            {
                "number": 104,
                "title": "Bug report discussing Health 71 marker",
                "body": f"{gone_marker}\n\nSee marker above.",
                "user": {"login": "stranske"},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
            # 5. Same login + matching title, but marker is quoted mid-body, not leading.
            {
                "number": 105,
                "title": gone_title,
                "body": f"Investigating issue:\n```html\n{gone_marker}\n```\n",
                "user": {"login": "stranske"},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
            # 6. Path-traversal / non-normalized workflow name in marker.
            {
                "number": 106,
                "title": gone_title,
                "body": "<!-- health-71:dead-schedule:workflow=../gone-wf.yml -->\n\nbody",
                "user": {"login": "stranske"},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
            # 7. Genuine Health 71 issue (control): must still be closed.
            {
                "number": 107,
                "title": gone_title,
                "body": f"{gone_marker}\n\n## Why\n",
                "user": {"login": "stranske"},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
        ],
    )
    api.add_workflow(repo, "gone-wf.yml", state="active", exists=False)
    api.seed_ownership_receipt(repo, 107, "gone-wf.yml")
    api.install(monkeypatch)

    report = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )

    assert [item["number"] for item in report["closed"]] == [107]
    assert api.closed_issues == [(repo, 107)]
    assert [comment[1] for comment in api.comments] == [107]


def test_manage_dead_schedules_refuses_unowned_closure_across_all_triggers_and_marker_variants(
    monkeypatch,
) -> None:
    """Unowned issues must not close on disabled workflows, newer good runs, or bad markers."""
    api = _SavedFleetApi()
    api.authenticated_user = {"login": "stranske", "id": 12345}
    repo = "stranske/Trend_Model_Project"

    disabled_wf = "disabled-wf.yml"
    recovered_wf = "recovered-wf.yml"
    gone_wf = "gone-wf.yml"

    api.add_repo(
        repo,
        failed_runs=[],
        issues=[
            # Disabled workflow, forged by external author.
            {
                "number": 401,
                "title": check_durable_tracker_liveness.dead_schedule_issue_title(disabled_wf),
                "body": f"{check_durable_tracker_liveness.dead_schedule_marker(disabled_wf)}\n",
                "user": {"login": "external-user", "id": 99999},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
            # Newer good scheduled run, same login but mismatched numeric user.id.
            {
                "number": 402,
                "title": check_durable_tracker_liveness.dead_schedule_issue_title(recovered_wf),
                "body": f"{check_durable_tracker_liveness.dead_schedule_marker(recovered_wf)}\n",
                "user": {"login": "stranske", "id": 54321},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
            # Newer good scheduled run, missing numeric user.id when GET /user provided id.
            {
                "number": 403,
                "title": check_durable_tracker_liveness.dead_schedule_issue_title(recovered_wf),
                "body": f"{check_durable_tracker_liveness.dead_schedule_marker(recovered_wf)}\n",
                "user": {"login": "stranske"},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
            # Dot-dot / backslash / URL metacharacter / non-YAML marker payloads.
            {
                "number": 404,
                "title": "Scheduled workflow `..` is failing every run",
                "body": "<!-- health-71:dead-schedule:workflow=.. -->\n",
                "user": {"login": "stranske", "id": 12345},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
            {
                "number": 405,
                "title": "Scheduled workflow `sub\\gone-wf.yml` is failing every run",
                "body": "<!-- health-71:dead-schedule:workflow=sub\\gone-wf.yml -->\n",
                "user": {"login": "stranske", "id": 12345},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
            {
                "number": 406,
                "title": "Scheduled workflow `gone-wf.yml?ref=main` is failing every run",
                "body": "<!-- health-71:dead-schedule:workflow=gone-wf.yml?ref=main -->\n",
                "user": {"login": "stranske", "id": 12345},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
            {
                "number": 407,
                "title": "Scheduled workflow `notes.txt` is failing every run",
                "body": "<!-- health-71:dead-schedule:workflow=notes.txt -->\n",
                "user": {"login": "stranske", "id": 12345},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
            # Verified Health 71 issues across all three closure triggers (controls).
            {
                "number": 408,
                "title": check_durable_tracker_liveness.dead_schedule_issue_title(disabled_wf),
                "body": f"{check_durable_tracker_liveness.dead_schedule_marker(disabled_wf)}\n",
                "user": {"login": "stranske", "id": 12345},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
            {
                "number": 409,
                "title": check_durable_tracker_liveness.dead_schedule_issue_title(recovered_wf),
                "body": f"{check_durable_tracker_liveness.dead_schedule_marker(recovered_wf)}\n",
                "user": {"login": "stranske", "id": 12345},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
            {
                "number": 410,
                "title": check_durable_tracker_liveness.dead_schedule_issue_title(gone_wf),
                "body": f"{check_durable_tracker_liveness.dead_schedule_marker(gone_wf)}\n",
                "user": {"login": "stranske", "id": 12345},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            },
        ],
    )
    api.add_workflow(repo, disabled_wf, state="disabled_manually", exists=True)
    api.add_workflow(
        repo,
        recovered_wf,
        state="active",
        exists=True,
        last_good=[
            _sched_run(950, recovered_wf, _iso_ago(hours=2), conclusion="success", repo=repo)
        ],
    )
    api.add_workflow(repo, gone_wf, state="active", exists=False)
    api.seed_ownership_receipt(repo, 408, disabled_wf)
    api.seed_ownership_receipt(repo, 409, recovered_wf)
    api.seed_ownership_receipt(repo, 410, gone_wf)
    api.install(monkeypatch)

    report = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )

    assert sorted(item["number"] for item in report["closed"]) == [408, 409, 410]
    assert sorted(api.closed_issues) == [(repo, 408), (repo, 409), (repo, 410)]
    assert report["already_open"] == []
    assert report["workflows_looked_at"] == 3


def test_manage_dead_schedules_forged_marker_cannot_suppress_open_or_consume_budget(
    monkeypatch,
) -> None:
    """Forged dead-schedule markers from other authors must not block alerts or eat budget."""
    api = _SavedFleetApi()
    repo = "stranske/Manager-Database"
    now_iso = _NOW.isoformat().replace("+00:00", "Z")
    forged_issues = [
        {
            "number": 200 + idx,
            "title": check_durable_tracker_liveness.dead_schedule_issue_title(wf_name),
            "body": check_durable_tracker_liveness.dead_schedule_marker(wf_name),
            "user": {"login": "external-attacker"},
            "performed_via_github_app": None,
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        for idx, wf_name in enumerate(["nightly.yml", "fake-a.yml", "fake-b.yml"], start=1)
    ]
    api.add_repo(
        repo,
        failed_runs=[
            _sched_run(803, "nightly.yml", _iso_ago(days=1), repo=repo),
            _sched_run(802, "nightly.yml", _iso_ago(days=2), repo=repo),
            _sched_run(801, "nightly.yml", _iso_ago(days=3), repo=repo),
        ],
        issues=forged_issues,
    )
    api.add_workflow(
        repo,
        "nightly.yml",
        last_good=[
            _sched_run(800, "nightly.yml", _iso_ago(days=20), conclusion="success", repo=repo)
        ],
    )
    api.install(monkeypatch)

    report = check_durable_tracker_liveness.manage_dead_schedules(
        repos=[repo], token="test-token", now=_NOW
    )

    assert api.closed_issues == []
    assert len(report["opened"]) == 1
    assert report["opened"][0]["workflow"] == "nightly.yml"
    assert len(api.created_issues) == 1


def test_manage_dead_schedules_fails_closed_when_actor_identity_unreadable(
    monkeypatch, tmp_path, capsys
) -> None:
    """When GET /user fails, Health 71 must neither close nor blindly open issues."""
    api = _SavedFleetApi()
    repo = "stranske/Trend_Model_Project"
    api.authenticated_user = RuntimeError("GitHub API error 403: Resource not accessible")
    api.add_repo(
        repo,
        failed_runs=[
            _sched_run(902, "broken.yml", _iso_ago(days=1), repo=repo),
            _sched_run(901, "broken.yml", _iso_ago(days=2), repo=repo),
        ],
        issues=[
            {
                "number": 301,
                "title": check_durable_tracker_liveness.dead_schedule_issue_title("gone-wf.yml"),
                "body": check_durable_tracker_liveness.dead_schedule_marker("gone-wf.yml"),
                "user": {"login": "stranske"},
                "performed_via_github_app": None,
                "created_at": _iso_ago(days=3),
            }
        ],
    )
    api.add_workflow(repo, "broken.yml", state="active", exists=True, last_good=[])
    api.add_workflow(repo, "gone-wf.yml", state="active", exists=False)
    api.install(monkeypatch)
    monkeypatch.setattr(check_durable_tracker_liveness, "_utc_now", lambda: _NOW)
    monkeypatch.setattr(
        check_durable_tracker_liveness,
        "_fleet_repositories",
        lambda _current="stranske/Workflows": [repo],
    )
    monkeypatch.setenv("GH_TOKEN", "owner-pat-fixture")
    summary_file = tmp_path / "summary.md"

    exit_code = check_durable_tracker_liveness.main(
        ["--dead-schedules", "--summary-file", str(summary_file)]
    )
    captured = capsys.readouterr()

    assert exit_code == 1
    assert api.closed_issues == []
    assert api.created_issues == []
    assert "unable to verify Health 71 actor identity" in summary_file.read_text(encoding="utf-8")
    assert "1 fleet read(s) or write(s) refused" in captured.err


def test_health_71_wires_dead_schedules_with_owner_pat_and_no_continue_on_error() -> None:
    doc = yaml.safe_load(HEALTH_71.read_text(encoding="utf-8"))
    steps = doc["jobs"]["check-sync-health"]["steps"]
    dead_step = next(step for step in steps if step.get("id") == "dead_schedules")

    assert dead_step.get("continue-on-error") is not True
    gh_token = dead_step["env"]["GH_TOKEN"]
    assert "secrets.OWNER_PR_PAT" in gh_token
    assert "DURABLE_TRACKER_TOKEN" not in gh_token
    assert "GITHUB_TOKEN" not in gh_token
    assert "--dead-schedules" in dead_step["run"]
    assert "$GITHUB_STEP_SUMMARY" in dead_step["run"]
