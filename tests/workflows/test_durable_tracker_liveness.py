"""Offline gate: every durable tracker workflow has a Health 71 liveness assertion."""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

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
