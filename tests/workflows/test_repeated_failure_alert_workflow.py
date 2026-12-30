from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github/workflows/health-86-repeated-failure-alert.yml"

WATCHED = {
    "Merge Sync PRs": REPO / ".github/workflows/maint-71-merge-sync-prs.yml",
    "Maint 52 Sync Dev Versions": REPO / ".github/workflows/maint-52-sync-dev-versions.yml",
}


def _workflow_display_name(path: Path) -> str:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    return str(doc["name"])


def test_workflow_run_trigger_lists_exactly_the_two_watched_workflows() -> None:
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    trigger = doc["on"]["workflow_run"]
    names = list(trigger["workflows"])
    assert names == ["Merge Sync PRs", "Maint 52 Sync Dev Versions"]
    for name, path in WATCHED.items():
        assert name == _workflow_display_name(path)


def test_workflow_uses_only_github_token() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "setup-api-client" not in text
    assert "createTokenAwareRetry" not in text
    assert "${{ github.token }}" in text
    token_refs = {ref.strip() for ref in re.findall(r"\$\{\{\s*([^}]+)\}\}", text)}
    assert token_refs == {
        "github.token",
        "github.event.workflow_run.path",
        "github.workspace",
    }
    for forbidden in (
        "secrets.",
        "OWNER_PR_PAT",
        "SERVICE_BOT_PAT",
        "GH_TOKEN:",
        "github-token:",
    ):
        assert forbidden not in text


def test_concurrency_groups_are_per_watched_workflow_and_never_cancel_in_progress() -> None:
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    concurrency = doc["concurrency"]
    assert concurrency["cancel-in-progress"] is False
    assert (
        concurrency["group"] == "health-86-repeated-failure-${{ github.event.workflow_run.path }}"
    )
