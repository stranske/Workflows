"""Regression guards for issue #5561 consumer-template GitHub App token scoping."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
ROOT_WORKFLOWS = ROOT / ".github/workflows"
CONSUMER_WORKFLOWS = ROOT / "templates/consumer-repo/.github/workflows"
ZIZMOR_CONFIG = ROOT / ".github/zizmor.yml"
INSTALLATION_GRANTS_PATH = ROOT / "config/workflows_app_installation_permissions.json"

CREATE_APP_TOKEN = "actions/create-github-app-token"

# Issue #5561 scope: consumer template workflows with WORKFLOWS_APP mint steps.
ISSUE_SCOPE_CONSUMER_WORKFLOWS = (
    "agents-guard.yml",
    "agents-issue-optimizer.yml",
    "agents-weekly-metrics.yml",
    "maint-coverage-guard.yml",
    "pr-00-gate.yml",
    "reusable-pr-context.yml",
)

EXPECTED_MINT_COUNT = {
    "agents-guard.yml": 1,
    "agents-issue-optimizer.yml": 1,
    "agents-weekly-metrics.yml": 1,
    "maint-coverage-guard.yml": 2,
    "pr-00-gate.yml": 5,
    "reusable-pr-context.yml": 1,
}

ROOT_SYNCED_MINT_WORKFLOWS = (
    "pr-00-gate.yml",
    "reusable-pr-context.yml",
)


def _permission_rank(level: str) -> int:
    return 0 if level == "read" else 1


def _uses_base(step: dict[str, Any]) -> str:
    uses = str(step.get("uses", ""))
    return uses.split("@", 1)[0] if uses else ""


def _load_workflow(workflow_path: Path) -> dict[str, Any]:
    data = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"{workflow_path}: expected YAML mapping"
    return data


def _workflow_triggers(workflow: dict[str, Any]) -> set[str]:
    # PyYAML parses unquoted `on:` as boolean True unless quoted as `'on':`.
    raw = workflow["on"] if "on" in workflow else workflow.get(True)
    if isinstance(raw, dict):
        return {str(key) for key in raw}
    if isinstance(raw, list):
        return {str(item) for item in raw}
    if isinstance(raw, str):
        return {raw}
    return set()


def _iter_mint_steps(workflow_path: Path) -> list[tuple[str, str, dict[str, Any]]]:
    workflow = _load_workflow(workflow_path)
    found: list[tuple[str, str, dict[str, Any]]] = []
    for job_id, job in (workflow.get("jobs") or {}).items():
        if not isinstance(job, dict):
            continue
        for step in job.get("steps") or []:
            if not isinstance(step, dict) or _uses_base(step) != CREATE_APP_TOKEN:
                continue
            step_id = str(step.get("id") or "")
            assert step_id, f"{workflow_path}:{job_id}: mint step missing id"
            found.append((str(job_id), step_id, step))
    return found


def _subprocess_env_without_empty_github_tokens() -> dict[str, str]:
    """Drop empty GitHub tokens so zizmor runs cleanly in offline mode."""
    env = dict(os.environ)
    for key in ("GH_TOKEN", "GITHUB_TOKEN", "ZIZMOR_GITHUB_TOKEN"):
        if not env.get(key):
            env.pop(key, None)
    return env


def _zizmor_offline_sarif(scan_paths: list[str], cwd: Path = ROOT) -> dict[str, Any]:
    zizmor = shutil.which("zizmor")
    cmd = [
        *([zizmor] if zizmor else ["pipx", "run", "zizmor"]),
        "--offline",
        "--config",
        str(ZIZMOR_CONFIG),
        "--format",
        "sarif",
        *scan_paths,
    ]
    result = subprocess.run(
        cmd,
        check=True,
        capture_output=True,
        cwd=cwd,
        env=_subprocess_env_without_empty_github_tokens(),
        text=True,
    )
    data = json.loads(result.stdout)
    assert isinstance(data, dict)
    return data


def _consumer_github_app_errors(sarif: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        item
        for item in sarif["runs"][0]["results"]
        if item.get("ruleId") == "zizmor/github-app"
        and item.get("level") == "error"
        and re.search(
            r"^templates/consumer-repo/",
            item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"],
        )
    ]


def _restore_unscoped_agents_guard_mint(yaml_text: str) -> str:
    """Deliberate-break helper: strip repositories and permission-* from agents-guard app_token."""
    target = (
        "          owner: ${{ github.repository_owner }}\n"
        "          repositories: ${{ github.event.repository.name }}\n"
        "          permission-contents: read\n"
    )
    replacement = "          owner: ${{ github.repository_owner }}\n"
    assert target in yaml_text, "expected scoped agents-guard app_token block not found"
    return yaml_text.replace(target, replacement, 1)


@pytest.mark.parametrize("workflow_name", ISSUE_SCOPE_CONSUMER_WORKFLOWS)
def test_consumer_mint_steps_declare_repositories_and_permissions(workflow_name: str) -> None:
    path = CONSUMER_WORKFLOWS / workflow_name
    mint_steps = _iter_mint_steps(path)
    assert mint_steps, f"{workflow_name}: expected at least one {CREATE_APP_TOKEN} step"

    for job_id, step_id, step in mint_steps:
        with_inputs = step.get("with") or {}
        repos = str(with_inputs.get("repositories") or "").strip()
        assert repos, f"{workflow_name} job {job_id} step {step_id}: missing repositories input"

        permissions = {
            k: v
            for k, v in with_inputs.items()
            if isinstance(k, str) and k.startswith("permission-")
        }
        assert permissions, (
            f"{workflow_name} job {job_id} step {step_id}: " "missing minimal permission-* inputs"
        )
        for key, value in permissions.items():
            assert value in ("read", "write"), (
                f"{workflow_name} job {job_id} step {step_id}: "
                f"{key} must be 'read' or 'write', got {value!r}"
            )


@pytest.mark.parametrize("workflow_name", ISSUE_SCOPE_CONSUMER_WORKFLOWS)
def test_consumer_mint_step_inventory(workflow_name: str) -> None:
    path = CONSUMER_WORKFLOWS / workflow_name
    count = len(_iter_mint_steps(path))
    assert count == EXPECTED_MINT_COUNT[workflow_name], (
        f"{workflow_name}: expected {EXPECTED_MINT_COUNT[workflow_name]} mint step(s), "
        f"found {count}"
    )


def test_all_consumer_template_mints_are_scoped() -> None:
    """Every actions/create-github-app-token step across consumer templates stays scoped."""
    for path in sorted(CONSUMER_WORKFLOWS.glob("*.yml")):
        for job_id, step_id, step in _iter_mint_steps(path):
            with_inputs = step.get("with") or {}
            repos = str(with_inputs.get("repositories") or "").strip()
            assert repos, f"{path.name} job {job_id} step {step_id}: missing repositories input"
            perms = {
                k: v
                for k, v in with_inputs.items()
                if isinstance(k, str) and k.startswith("permission-")
            }
            assert perms, f"{path.name} job {job_id} step {step_id}: missing permission-* inputs"


@pytest.mark.parametrize("workflow_name", ISSUE_SCOPE_CONSUMER_WORKFLOWS)
def test_scheduled_consumer_mints_do_not_drop_repositories_on_cron(
    workflow_name: str,
) -> None:
    """On schedule events github.event.repository.name is empty, which with owner set
    causes actions/create-github-app-token to silently mint an all-repositories token."""
    path = CONSUMER_WORKFLOWS / workflow_name
    triggers = _workflow_triggers(_load_workflow(path))
    if "schedule" not in triggers:
        return

    for job_id, step_id, step in _iter_mint_steps(path):
        repos = str((step.get("with") or {}).get("repositories") or "")
        assert "github.repository" in repos, (
            f"{workflow_name} job {job_id} step {step_id}: scheduled workflow must fall back to "
            f"github.repository in repositories (got {repos!r})"
        )


def test_consumer_mint_permissions_fit_workflows_app_installation_grants() -> None:
    grants = json.loads(INSTALLATION_GRANTS_PATH.read_text(encoding="utf-8"))
    installation = grants["WORKFLOWS_APP"]["permissions"]

    for workflow_name in ISSUE_SCOPE_CONSUMER_WORKFLOWS:
        path = CONSUMER_WORKFLOWS / workflow_name
        for job_id, step_id, step in _iter_mint_steps(path):
            for key, requested in (step.get("with") or {}).items():
                if not isinstance(key, str) or not key.startswith("permission-"):
                    continue
                scope = key.removeprefix("permission-").replace("-", "_")
                granted = installation.get(scope)
                assert granted is not None, (
                    f"{workflow_name} job {job_id} step {step_id}: WORKFLOWS_APP installation "
                    f"does not grant {scope!r} (requested {requested!r})"
                )
                assert _permission_rank(str(requested)) <= _permission_rank(str(granted)), (
                    f"{workflow_name} job {job_id} step {step_id}: requested {scope}={requested} "
                    f"exceeds WORKFLOWS_APP grant {granted}"
                )


def test_consumer_workflows_do_not_suppress_github_app_rule() -> None:
    for workflow_name in ISSUE_SCOPE_CONSUMER_WORKFLOWS:
        text = (CONSUMER_WORKFLOWS / workflow_name).read_text(encoding="utf-8")
        assert (
            "zizmor: ignore[github-app]" not in text
        ), f"{workflow_name}: use scoped mint inputs instead of inline github-app suppression"

    config = yaml.safe_load(ZIZMOR_CONFIG.read_text(encoding="utf-8"))
    rules = (config or {}).get("rules") or {}
    github_app = rules.get("github-app")
    assert github_app is None or github_app.get("disable") is not True


@pytest.mark.parametrize("workflow_name", ROOT_SYNCED_MINT_WORKFLOWS)
def test_root_and_consumer_mint_scopes_stay_aligned(workflow_name: str) -> None:
    root_steps = _iter_mint_steps(ROOT_WORKFLOWS / workflow_name)
    consumer_steps = _iter_mint_steps(CONSUMER_WORKFLOWS / workflow_name)
    assert len(root_steps) == len(consumer_steps), (
        f"{workflow_name}: root has {len(root_steps)} mint step(s) vs "
        f"consumer {len(consumer_steps)}"
    )

    for (r_job, r_id, r_step), (c_job, c_id, c_step) in zip(
        root_steps, consumer_steps, strict=True
    ):
        assert (r_job, r_id) == (c_job, c_id)
        r_with = r_step.get("with") or {}
        c_with = c_step.get("with") or {}
        assert r_with.get("repositories") == c_with.get("repositories")
        r_perms = {k: v for k, v in r_with.items() if k.startswith("permission-")}
        c_perms = {k: v for k, v in c_with.items() if k.startswith("permission-")}
        assert r_perms == c_perms


def test_zizmor_reports_zero_consumer_github_app_errors_offline() -> None:
    """Acceptance gate: zizmor emits 0 error-level github-app alerts under templates/consumer-repo/."""
    sarif = _zizmor_offline_sarif(
        [
            ".github/workflows",
            "templates/consumer-repo/.github/workflows",
            "templates/integration-repo/.github/workflows",
        ]
    )
    errors = _consumer_github_app_errors(sarif)
    assert len(errors) == 0, json.dumps(errors[:3], indent=2)


def test_deliberate_break_unscoped_agents_guard_triggers_zizmor_error() -> None:
    """Acceptance deliberate-break: restoring unscoped agents-guard mint triggers >=1 zizmor error."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        (tmp_root / ".git").mkdir()
        consumer_dir = tmp_root / "templates" / "consumer-repo" / ".github" / "workflows"
        shutil.copytree(CONSUMER_WORKFLOWS, consumer_dir)
        target = consumer_dir / "agents-guard.yml"
        target.write_text(
            _restore_unscoped_agents_guard_mint(target.read_text(encoding="utf-8")),
            encoding="utf-8",
        )
        sarif = _zizmor_offline_sarif(
            ["templates/consumer-repo/.github/workflows"],
            cwd=tmp_root,
        )
        errors = _consumer_github_app_errors(sarif)
        assert len(errors) >= 1, (
            "restoring unscoped agents-guard.yml mint step should surface "
            "zizmor/github-app error alerts"
        )
