"""Regression guards for issue #5559 reusable-workflow GitHub App token scoping."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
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

# Mint steps that check out stranske/Workflows with the app token must name that repo.
CROSS_REPO_MINT_WORKFLOWS = (
    "reusable-10-ci-python.yml",
    "reusable-18-autofix.yml",
    "reusable-claude-run.yml",
    "reusable-codex-run.yml",
    "reusable-cursor-run.yml",
    "reusable-gemini-run.yml",
    "reusable-muse-run.yml",
)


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


def _subprocess_env_without_empty_github_tokens() -> dict[str, str]:
    """Drop empty GitHub tokens so pipx zizmor uses local/offline behavior."""
    env = dict(os.environ)
    for key in ("GH_TOKEN", "GITHUB_TOKEN", "ZIZMOR_GITHUB_TOKEN"):
        if not env.get(key):
            env.pop(key, None)
    return env


def _zizmor_cmd() -> list[str]:
    zizmor = shutil.which("zizmor")
    return [zizmor] if zizmor else ["pipx", "run", "zizmor"]


def _zizmor_offline_sarif(scan_paths: list[Path]) -> dict:
    cmd = [
        *_zizmor_cmd(),
        "--offline",
        "--config",
        str(ZIZMOR_CONFIG),
        "--format",
        "sarif",
        *[str(path) for path in scan_paths],
    ]
    result = subprocess.run(
        cmd,
        check=True,
        capture_output=True,
        env=_subprocess_env_without_empty_github_tokens(),
        text=True,
    )
    return json.loads(result.stdout)


def _reusable_github_app_errors(sarif: dict) -> list[dict]:
    return [
        item
        for item in sarif["runs"][0]["results"]
        if item.get("ruleId") == "zizmor/github-app"
        and item.get("level") == "error"
        and re.search(
            r"(^\.github/workflows/)?reusable-",
            item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"],
        )
    ]


def _acceptance_scope_reusable_github_app_errors(sarif: dict) -> list[dict]:
    """Issue #5559 acceptance jq: reusable- paths under `.github/workflows/`."""
    return [
        item
        for item in sarif["runs"][0]["results"]
        if item.get("ruleId") == "zizmor/github-app"
        and item.get("level") == "error"
        and re.search(
            r"^\.github/workflows/reusable-",
            item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"],
        )
    ]


def _break_first_ci_python_mint_scopes(yaml_text: str) -> str:
    """Acceptance deliberate-break: drop repositories/permission-* on the first mint step."""
    lines = yaml_text.splitlines()
    out: list[str] = []
    index = 0
    removed = False
    while index < len(lines):
        line = lines[index]
        if (
            not removed
            and line.strip() == "repositories: |"
            and any(marker in yaml_text[: yaml_text.index(line)] for marker in ("id: app_token",))
            and sum(1 for prior in out if prior.strip() == "repositories: |") == 0
        ):
            index += 1
            while index < len(lines) and not (
                lines[index].strip().startswith("permission-") and ":" in lines[index]
            ):
                index += 1
            while index < len(lines) and lines[index].strip().startswith("permission-"):
                index += 1
            removed = True
            continue
        out.append(line)
        index += 1
    assert removed, "deliberate-break edit did not remove the first mint repositories block"
    return "\n".join(out) + "\n"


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


def test_zizmor_offline_sarif_rejects_empty_gh_token() -> None:
    """Acceptance zizmor must unset GH_TOKEN; an empty value makes zizmor exit before SARIF."""
    cmd = [
        *_zizmor_cmd(),
        "--offline",
        "--config",
        str(ZIZMOR_CONFIG),
        "--format",
        "sarif",
        str(WORKFLOWS),
    ]
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"GITHUB_TOKEN", "ZIZMOR_GITHUB_TOKEN"}
    }
    env["GH_TOKEN"] = ""
    result = subprocess.run(cmd, capture_output=True, text=True, env=env)
    assert result.returncode != 0
    assert "GH_TOKEN" in result.stderr or "GH_TOKEN" in result.stdout


def test_zizmor_reports_zero_reusable_github_app_errors_offline() -> None:
    sarif = _zizmor_offline_sarif(
        [
            WORKFLOWS,
            ROOT / "templates/consumer-repo/.github/workflows",
            ROOT / "templates/integration-repo/.github/workflows",
        ]
    )
    errors = _reusable_github_app_errors(sarif)
    assert not errors, json.dumps(errors[:3], indent=2)


def test_acceptance_jq_scope_reports_zero_reusable_github_app_errors_offline() -> None:
    """Acceptance: jq filter on `.github/workflows/reusable-` paths prints 0."""
    sarif = _zizmor_offline_sarif(
        [
            WORKFLOWS,
            ROOT / "templates/consumer-repo/.github/workflows",
            ROOT / "templates/integration-repo/.github/workflows",
        ]
    )
    errors = _acceptance_scope_reusable_github_app_errors(sarif)
    assert len(errors) == 0, json.dumps(errors[:3], indent=2)


def test_deliberate_break_unscoped_ci_python_mint_triggers_zizmor_github_app_errors() -> None:
    """Acceptance deliberate-break: unscoped mint at reusable-10-ci-python first site."""
    with tempfile.TemporaryDirectory() as tmp:
        workflow_dir = Path(tmp) / ".github" / "workflows"
        shutil.copytree(WORKFLOWS, workflow_dir)
        target = workflow_dir / "reusable-10-ci-python.yml"
        target.write_text(
            _break_first_ci_python_mint_scopes(target.read_text(encoding="utf-8")),
            encoding="utf-8",
        )
        errors = _reusable_github_app_errors(
            _zizmor_offline_sarif(
                [
                    workflow_dir,
                    ROOT / "templates/consumer-repo/.github/workflows",
                    ROOT / "templates/integration-repo/.github/workflows",
                ]
            )
        )
        assert len(errors) >= 1, "unscoped mint should surface zizmor/github-app error alerts"


@pytest.mark.parametrize("workflow_name", CROSS_REPO_MINT_WORKFLOWS)
def test_cross_repo_mints_include_workflows_repository(workflow_name: str) -> None:
    path = WORKFLOWS / workflow_name
    for job_id, step_id, step in _iter_mint_steps(path):
        repos = str(step.get("with", {}).get("repositories", ""))
        assert "Workflows" in repos, (
            f"{workflow_name} job {job_id} step {step_id}: repositories must include "
            f"stranske/Workflows checkout target"
        )
        assert (
            "github.event.repository.name" in repos
        ), f"{workflow_name} job {job_id} step {step_id}: repositories must include caller repo"


def test_issue_scope_reusables_do_not_inline_suppress_github_app() -> None:
    for workflow_name in ISSUE_SCOPE_REUSABLES:
        text = (WORKFLOWS / workflow_name).read_text(encoding="utf-8")
        assert (
            "zizmor: ignore[github-app]" not in text
        ), f"{workflow_name}: use scoped mint inputs instead of github-app suppression"


def test_zizmor_config_does_not_disable_github_app_rule() -> None:
    config = yaml.safe_load(ZIZMOR_CONFIG.read_text(encoding="utf-8"))
    rules = config.get("rules") or {}
    github_app = rules.get("github-app")
    assert github_app is None or github_app.get("disable") is not True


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


def test_legacy_check_template_drift_entrypoint_exits_zero() -> None:
    """Acceptance: `python scripts/check_template_drift.py` exits 0."""
    script = ROOT / "scripts" / "check_template_drift.py"
    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert result.returncode == 0, result.stderr or result.stdout


BOT_COMMENT_HANDLER_PATH = WORKFLOWS / "reusable-bot-comment-handler.yml"


def _mint_steps_for_job(workflow_path: Path, job_id: str) -> list[tuple[str, str, dict]]:
    return [
        (job_id, step_id, step)
        for job, step_id, step in _iter_mint_steps(workflow_path)
        if job == job_id
    ]


def _pull_request_mint_scope(step: dict) -> str:
    return str(step.get("with", {}).get("permission-pull-requests", ""))


def _pull_request_mint_scope_map(workflow_path: Path) -> dict[tuple[str, str], str]:
    return {
        (job_id, step_id): _pull_request_mint_scope(step)
        for job_id, step_id, step in _iter_mint_steps(workflow_path)
    }


def _dispatch_job(workflow_path: Path = BOT_COMMENT_HANDLER_PATH) -> dict:
    workflow = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    return workflow["jobs"]["dispatch"]


def _installation_grants_run_script(workflow_path: Path = BOT_COMMENT_HANDLER_PATH) -> str:
    grants_step = next(
        step
        for step in _dispatch_job(workflow_path)["steps"]
        if step.get("id") == "installation-grants"
    )
    script = grants_step["run"]
    assert isinstance(script, str)
    return script


def test_bot_comment_dispatch_installation_grants_use_workflows_runtime_source_20261223(
    tmp_path: Path,
) -> None:
    """Issue #6094: grants JSON is missing from consumer checkouts; dispatch uses Workflows source."""
    checkout = next(
        step for step in _dispatch_job()["steps"] if step.get("name") == "Checkout retry helpers"
    )
    checkout_with = checkout["with"]
    assert checkout_with.get("repository") == "stranske/Workflows"
    assert "config/workflows_app_installation_permissions.json" in checkout_with["sparse-checkout"]

    consumer = tmp_path / "consumer-fixture"
    (consumer / ".github" / "scripts").mkdir(parents=True)
    (consumer / ".github" / "scripts" / "placeholder.js").write_text(
        "module.exports = {};\n",
        encoding="utf-8",
    )
    assert not (consumer / "config" / "workflows_app_installation_permissions.json").exists()

    output_file = consumer / "github-output"
    env = {
        **os.environ,
        "AUTH_KIND": "app-installation",
        "GITHUB_OUTPUT": str(output_file),
    }
    subprocess.run(
        ["bash", "-euo", "pipefail", "-c", _installation_grants_run_script()],
        cwd=consumer,
        env=env,
        check=True,
        text=True,
    )
    outputs = output_file.read_text(encoding="utf-8")
    assert "pull_requests_grant=unknown" in outputs
    assert "app_family=GH_APP" in outputs
    assert "minted_pull_requests_scope=write" in outputs

    grants_dst = consumer / "config"
    grants_dst.mkdir()
    shutil.copy(INSTALLATION_GRANTS_PATH, grants_dst / INSTALLATION_GRANTS_PATH.name)
    output_file.write_text("", encoding="utf-8")
    subprocess.run(
        ["bash", "-euo", "pipefail", "-c", _installation_grants_run_script()],
        cwd=consumer,
        env=env,
        check=True,
        text=True,
    )
    outputs = output_file.read_text(encoding="utf-8")
    assert "pull_requests_grant=write" in outputs


def _resolve_or_expression(expression: str, context: dict[str, str]) -> str:
    """Evaluate a GitHub Actions ``${{ a || b || ... }}`` expression over plain lookups."""
    match = re.fullmatch(r"\s*\$\{\{(.*)\}\}\s*", expression, re.DOTALL)
    assert match, f"unsupported expression: {expression!r}"
    for operand in match.group(1).split("||"):
        name = operand.strip()
        assert re.fullmatch(r"[A-Za-z_][\w.]*", name), f"unsupported operand: {name!r}"
        value = context.get(name, "")
        if value:
            return value
    return ""


def test_bot_comment_dispatch_checkout_ignores_revoked_service_pat_20261224() -> None:
    """Issue #6106: App auth succeeds, but a revoked service PAT must not break checkout."""
    checkout = next(
        step for step in _dispatch_job()["steps"] if step.get("name") == "Checkout retry helpers"
    )
    token_expression = str(checkout["with"].get("token", "${{ github.token }}"))
    rejected = {"revoked-service-pat", "expired-actions-bot-pat"}
    context = {
        "steps.token-client.outputs.token": "app-installation-token",
        "secrets.service_bot_pat": "revoked-service-pat",
        "secrets.ACTIONS_BOT_PAT": "expired-actions-bot-pat",
        "github.token": "github-token",
    }

    selected = _resolve_or_expression(token_expression, context)

    assert selected not in rejected, (
        "public stranske/Workflows checkout selected an optional PAT; a revoked PAT fails "
        "checkout before any comment is posted"
    )
    assert selected == "github-token"


def test_bot_comment_dispatch_can_write_pull_request_comments() -> None:
    """Issue #6026: Dispatch posts PR comments; only its mint steps request pull_requests write."""
    path = BOT_COMMENT_HANDLER_PATH
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    grants = json.loads(INSTALLATION_GRANTS_PATH.read_text(encoding="utf-8"))
    installation_grant = grants["GH_APP"]["permissions"]["pull_requests"]

    dispatch_mints = _mint_steps_for_job(path, "dispatch")
    collect_mints = _mint_steps_for_job(path, "collect")
    assert len(dispatch_mints) == 2, "dispatch job must mint client and legacy App tokens"
    assert len(collect_mints) == 2, "collect job must mint client and legacy App tokens"

    for job_id, step_id, step in dispatch_mints:
        assert (
            _pull_request_mint_scope(step) == "write"
        ), f"{path.name} job {job_id} step {step_id}: dispatch must request pull_requests write"
        family = _mint_app_family(step)
        granted = grants[family]["permissions"]["pull_requests"]
        assert _permission_rank("write") <= _permission_rank(
            granted
        ), f"dispatch step {step_id} requests write but {family} installation only grants {granted}"

    # Collect already needs PR write for its existing review dismissal operation.
    # The contract uses the effective checkout rather than relying on a local main ref.
    write_scopes = {
        ("collect", "token-client"): "write",
        ("collect", "token-legacy"): "write",
        ("dispatch", "token-client"): "write",
        ("dispatch", "token-legacy"): "write",
    }
    assert _pull_request_mint_scope_map(path) == write_scopes

    collect_job = workflow["jobs"]["collect"]
    dismiss_step = next(
        step
        for step in collect_job["steps"]
        if step.get("name") == "Auto-dismiss review comments on ignored paths"
    )
    assert dismiss_step["with"]["github-token"] == "${{ steps.auth.outputs.token }}"

    dispatch_job = workflow["jobs"]["dispatch"]
    dispatch_blob = _job_blob(path, "dispatch")
    dispatch_step = next(step for step in dispatch_job["steps"] if step.get("id") == "dispatch")
    dispatch_script = dispatch_step["with"]["script"]
    assert "Refused posting PR comment: token source=" in dispatch_script
    assert "missing scope pull_requests:write" in dispatch_script
    assert "repository: stranske/Workflows" in dispatch_blob
    assert "config/workflows_app_installation_permissions.json" in dispatch_blob
    grants_run = _installation_grants_run_script()
    assert "AUTH_KIND" in grants_run
    assert "app-installation" in grants_run
    assert "granted=unknown" in grants_run
    assert "minted_pull_requests_scope=${minted_scope}" in dispatch_blob
    assert installation_grant == "write"
    assert "installation grants pull_requests=" in dispatch_script
    assert "secrets." not in dispatch_script
    assert "${TOKEN_OUTPUT}" not in dispatch_script
    assert "${SERVICE_PAT}" not in dispatch_script

    with tempfile.TemporaryDirectory() as tmp:
        broken = Path(tmp) / path.name
        text = path.read_text(encoding="utf-8")
        dispatch_start = text.index("  dispatch:")
        dispatch_end = text.index("\n  summary:", dispatch_start)
        dispatch_slice = text[dispatch_start:dispatch_end].replace(
            "permission-pull-requests: write",
            "permission-pull-requests: read",
        )
        broken.write_text(
            text[:dispatch_start] + dispatch_slice + text[dispatch_end:],
            encoding="utf-8",
        )
        broken_scopes = _pull_request_mint_scope_map(broken)
        assert {
            key: actual for key, actual in broken_scopes.items() if write_scopes[key] != actual
        } == {
            ("dispatch", "token-client"): "read",
            ("dispatch", "token-legacy"): "read",
        }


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
    for key in (
        "repositories",
        "permission-contents",
        "permission-pull-requests",
        "permission-checks",
    ):
        assert source_mint["with"][key] == template_mint["with"][key]


def test_agent_run_base_app_token_is_scoped_and_zizmor_clean() -> None:
    """Issue #6667: agent-run-base app_token requests contents:write + pull-requests:read only."""
    action_path = ROOT / ".github/actions/agent-run-base/action.yml"
    action = yaml.safe_load(action_path.read_text(encoding="utf-8"))
    app_token = next(step for step in action["runs"]["steps"] if step.get("id") == "app_token")
    assert _uses_base(app_token) == CREATE_APP_TOKEN

    with_inputs = app_token.get("with", {})
    assert with_inputs.get("permission-contents") == "write"
    assert with_inputs.get("permission-pull-requests") == "read"
    assert "permission-workflows" not in with_inputs
    assert "github.event.repository.name" in str(with_inputs.get("repositories", ""))

    grants = json.loads(INSTALLATION_GRANTS_PATH.read_text(encoding="utf-8"))
    family = _mint_app_family(app_token)
    assert family == "WORKFLOWS_APP"
    installation = grants[family]["permissions"]
    for key, requested in with_inputs.items():
        if not key.startswith("permission-"):
            continue
        scope = _github_permission_key(key)
        granted = installation.get(scope)
        assert granted is not None, f"{action_path}: {family} does not grant {scope!r}"
        assert _permission_rank(requested) <= _permission_rank(granted)

    sarif = _zizmor_offline_sarif([action_path])
    github_app_errors = [
        item
        for item in sarif["runs"][0]["results"]
        if item.get("ruleId") == "zizmor/github-app" and item.get("level") == "error"
    ]
    assert not github_app_errors, json.dumps(github_app_errors, indent=2)
