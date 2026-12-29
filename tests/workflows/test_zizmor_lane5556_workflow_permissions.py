"""Regression guard for stranske/Workflows#5556 workflow-level excessive-permissions fixes."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]

# Non-agents root workflows cited in the Health 51 excessive-permissions lane.
LANE_5556_ROOT_WORKFLOWS = [
    ".github/workflows/autofix.yml",
    ".github/workflows/health-40-sweep.yml",
    ".github/workflows/health-44-gate-branch-protection.yml",
    ".github/workflows/health-75-api-rate-diagnostic.yml",
    ".github/workflows/health-keepalive-e2e.yml",
    ".github/workflows/maint-68-sync-consumer-repos.yml",
    ".github/workflows/maint-69-sync-integration-repo.yml",
    ".github/workflows/maint-89-verifier-shadow-report.yml",
    ".github/workflows/maint-coverage-guard.yml",
    ".github/workflows/reusable-bot-comment-handler.yml",
    ".github/workflows/reusable-codex-run.yml",
]

ZIZMOR_WRITE_SCOPES = frozenset({"contents", "issues", "pull-requests", "actions"})

REUSABLE_CODEX_JOB_PERMISSIONS = {
    "contents": "write",
    "issues": "write",
    "pull-requests": "write",
    "actions": "write",
    "models": "read",
}


def load_workflow(path: str) -> dict:
    return yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", LANE_5556_ROOT_WORKFLOWS)
def test_workflow_level_permissions_avoid_zizmor_write_scopes(path: str) -> None:
    permissions = load_workflow(path).get("permissions") or {}
    offenders = {
        scope: level
        for scope, level in permissions.items()
        if scope in ZIZMOR_WRITE_SCOPES and str(level).lower() == "write"
    }
    assert not offenders, f"{path} workflow-level permissions still grant write: {offenders}"


def test_autofix_label_dispatch_jobs_retain_minimal_write_scopes() -> None:
    jobs = load_workflow(".github/workflows/autofix.yml")["jobs"]
    assert jobs["resolve"]["permissions"]["pull-requests"] == "write"
    assert jobs["autofix"]["permissions"] == {
        "contents": "write",
        "pull-requests": "write",
    }
    assert jobs["record-autofix-dispatch"]["permissions"] == {
        "contents": "read",
        "pull-requests": "write",
    }


def test_keepalive_e2e_codex_ping_caller_grants_reusable_codex_scopes() -> None:
    caller = load_workflow(".github/workflows/health-keepalive-e2e.yml")["jobs"]["codex-ping-run"]
    callee = load_workflow(".github/workflows/reusable-codex-run.yml")["jobs"]["codex"]
    assert caller["permissions"] == REUSABLE_CODEX_JOB_PERMISSIONS
    assert callee["permissions"] == REUSABLE_CODEX_JOB_PERMISSIONS
