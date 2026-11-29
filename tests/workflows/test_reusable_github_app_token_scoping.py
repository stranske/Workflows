"""Regression guards for issue #5559 reusable-workflow GitHub App token scoping."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Literal

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
ZIZMOR_CONFIG = ROOT / ".github/zizmor.yml"
INSTALLATION_GRANTS_PATH = ROOT / "config/workflows_app_installation_permissions.json"

PermissionLevel = Literal["read", "write"]


def _permission_rank(level: str) -> int:
    return 0 if level == "read" else 1


def _mint_app_family(step: dict) -> str:
    with_inputs = step.get("with", {})
    client = str(with_inputs.get("client-id", ""))
    legacy_app = str(with_inputs.get("app-id", ""))
    if "WORKFLOWS_APP" in client or "workflows_app" in client:
        return "WORKFLOWS_APP"
    if legacy_app or "gh_app" in client:
        return "GH_APP"
    return "GH_APP" if "gh_app" in json.dumps(with_inputs) else "WORKFLOWS_APP"


def _github_permission_key(permission_input: str) -> str:
    scope = permission_input.removeprefix("permission-").replace("-", "_")
    return scope


# zizmor/github-app error sites on main@57c3fbc (Health 51 category `zizmor`).
ISSUE_SCOPE_REUSABLES = (
    "reusable-10-ci-python.yml",
    "reusable-18-autofix.yml",
    "reusable-agents-pr-health.yml",
    "reusable-bot-comment-handler.yml",
    "reusable-claude-run.yml",
    "reusable-codex-run.yml",
    "reusable-cursor-run.yml",
    "reusable-gemini-run.yml",
    "reusable-muse-run.yml",
    "reusable-pr-context.yml",
)

CREATE_APP_TOKEN = "actions/create-github-app-token"


def _uses_base(step: dict) -> str:
    uses = step.get("uses", "")
    return uses.split("@", 1)[0] if uses else ""


def _iter_mint_steps(workflow_path: Path) -> list[tuple[str, str, dict]]:
    workflow = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    found: list[tuple[str, str, dict]] = []
    for job_id, job in workflow.get("jobs", {}).items():
        for step in job.get("steps", []):
            if _uses_base(step) != CREATE_APP_TOKEN:
                continue
            step_id = step.get("id")
            assert step_id, f"{workflow_path}:{job_id}: mint step missing id"
            found.append((job_id, step_id, step))
    return found


def _job_blob(workflow_path: Path, job_id: str) -> str:
    """Return the raw YAML slice for one job (token routing lives in sibling steps)."""
    lines = workflow_path.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"  {job_id}:"))
    end = len(lines)
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if (
            line.startswith("  ")
            and not line.startswith("    ")
            and line.endswith(":")
            and not line.lstrip().startswith("#")
        ):
            end = index
            break
    return "\n".join(lines[start:end])


@pytest.mark.parametrize("workflow_name", ISSUE_SCOPE_REUSABLES)
def test_issue_scope_mint_steps_declare_repository_and_permissions(workflow_name: str) -> None:
    path = WORKFLOWS / workflow_name
    mints = _iter_mint_steps(path)
    assert mints, f"{workflow_name}: expected at least one {CREATE_APP_TOKEN} step"

    for job_id, step_id, step in mints:
        with_inputs = step.get("with", {})
        assert (
            "repositories" in with_inputs
        ), f"{workflow_name} job {job_id} step {step_id}: missing repositories"
        repos = with_inputs["repositories"]
        assert (
            isinstance(repos, str) and repos.strip()
        ), f"{workflow_name} job {job_id} step {step_id}: empty repositories"
        assert "permission-" in yaml.safe_dump(
            with_inputs
        ), f"{workflow_name} job {job_id} step {step_id}: missing permission-* scopes"
        permissions = {
            key: value for key, value in with_inputs.items() if key.startswith("permission-")
        }
        assert permissions, f"{workflow_name} job {job_id} step {step_id}: no permission-* inputs"
        assert all(value in {"read", "write"} for value in permissions.values())


@pytest.mark.parametrize("workflow_name", ISSUE_SCOPE_REUSABLES)
def test_issue_scope_minted_tokens_are_consumed_in_job(workflow_name: str) -> None:
    path = WORKFLOWS / workflow_name
    for job_id, step_id, _step in _iter_mint_steps(path):
        blob = _job_blob(path, job_id)
        direct = f"steps.{step_id}.outputs.token"
        merged_auth = step_id in {"token-client", "token-legacy"} and "TOKEN_OUTPUT" in blob
        assert direct in blob or merged_auth, (
            f"{workflow_name} job {job_id}: mint step {step_id} token output is not referenced "
            f"in the same job (expected {direct!r} or TOKEN_OUTPUT merge)"
        )


EXPECTED_MINT_COUNT = {
    "reusable-10-ci-python.yml": 2,
    "reusable-18-autofix.yml": 1,
    "reusable-agents-pr-health.yml": 3,
    "reusable-bot-comment-handler.yml": 4,
    "reusable-claude-run.yml": 1,
    "reusable-codex-run.yml": 1,
    "reusable-cursor-run.yml": 1,
    "reusable-gemini-run.yml": 1,
    "reusable-muse-run.yml": 1,
    "reusable-pr-context.yml": 1,
}


@pytest.mark.parametrize("workflow_name", ISSUE_SCOPE_REUSABLES)
def test_issue_scope_mint_step_inventory(workflow_name: str) -> None:
    path = WORKFLOWS / workflow_name
    count = len(_iter_mint_steps(path))
    assert (
        count == EXPECTED_MINT_COUNT[workflow_name]
    ), f"{workflow_name}: expected {EXPECTED_MINT_COUNT[workflow_name]} mint steps, found {count}"


def test_zizmor_reports_zero_reusable_github_app_errors_offline() -> None:
    cmd = [
        "pipx",
        "run",
        "zizmor",
        "--offline",
        "--config",
        str(ZIZMOR_CONFIG),
        "--format",
        "sarif",
        str(WORKFLOWS),
        str(ROOT / "templates/consumer-repo/.github/workflows"),
        str(ROOT / "templates/integration-repo/.github/workflows"),
    ]
    env = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {
            "GH_TOKEN",
            "GITHUB_TOKEN",
            "ZIZMOR_GITHUB_TOKEN",
        }
    }
    result = subprocess.run(cmd, check=True, capture_output=True, env=env, text=True)
    sarif = json.loads(result.stdout)
    errors = [
        item
        for item in sarif["runs"][0]["results"]
        if item.get("ruleId") == "zizmor/github-app"
        and item.get("level") == "error"
        and re.search(
            r"^\.github/workflows/reusable-",
            item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"],
        )
    ]
    assert not errors, json.dumps(errors[:3], indent=2)


def test_issue_scope_mint_permissions_fit_documented_installation_grants() -> None:
    """Mint steps must only request scopes the org installation actually grants."""
    grants = json.loads(INSTALLATION_GRANTS_PATH.read_text(encoding="utf-8"))
    for workflow_name in ISSUE_SCOPE_REUSABLES:
        path = WORKFLOWS / workflow_name
        for job_id, step_id, step in _iter_mint_steps(path):
            family = _mint_app_family(step)
            installation = grants[family]["permissions"]
            for key, requested in step.get("with", {}).items():
                if not key.startswith("permission-"):
                    continue
                scope = _github_permission_key(key)
                granted = installation.get(scope)
                assert granted is not None, (
                    f"{workflow_name} job {job_id} step {step_id}: {family} installation "
                    f"does not grant {scope!r} (requested {requested}); document in "
                    f"{INSTALLATION_GRANTS_PATH.name} or drop the permission-* input"
                )
                assert _permission_rank(requested) <= _permission_rank(granted), (
                    f"{workflow_name} job {job_id} step {step_id}: requested {scope}={requested} "
                    f"but {family} installation only grants {granted}"
                )


def test_workflows_app_installation_excludes_commit_statuses() -> None:
    grants = json.loads(INSTALLATION_GRANTS_PATH.read_text(encoding="utf-8"))
    assert "statuses" not in grants["WORKFLOWS_APP"]["permissions"]


def test_consumer_pr_context_template_matches_source_mint_scopes() -> None:
    source = WORKFLOWS / "reusable-pr-context.yml"
    template = ROOT / "templates/consumer-repo/.github/workflows/reusable-pr-context.yml"
    source_mint = next(
        step
        for step in yaml.safe_load(source.read_text())["jobs"]["fetch"]["steps"]
        if step.get("id") == "app_token"
    )
    template_mint = next(
        step
        for step in yaml.safe_load(template.read_text())["jobs"]["fetch"]["steps"]
        if step.get("id") == "app_token"
    )
    for key in ("repositories", "permission-contents", "permission-pull-requests"):
        assert source_mint["with"][key] == template_mint["with"][key]
