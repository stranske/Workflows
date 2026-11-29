"""Guard agents-* workflows against workflow-level zizmor/excessive-permissions regressions (#5555)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
ZIZMOR_CONFIG = ROOT / ".github/zizmor.yml"
SCAN_ROOTS = (
    ROOT / ".github/workflows",
    ROOT / "templates/consumer-repo/.github/workflows",
    ROOT / "templates/integration-repo/.github/workflows",
)

AGENTS_WRITE_SCOPES = frozenset({"contents", "pull-requests", "issues", "actions"})

TARGET_WORKFLOWS = (
    ".github/workflows/agents-autofix-loop.yml",
    ".github/workflows/agents-bot-comment-handler.yml",
    ".github/workflows/agents-keepalive-loop-reporter.yml",
    ".github/workflows/agents-keepalive-loop.yml",
    ".github/workflows/agents-pr-meta-v4.yml",
    ".github/workflows/agents-verify-to-new-pr.yml",
    "templates/consumer-repo/.github/workflows/agents-keepalive-loop-reporter.yml",
    "templates/consumer-repo/.github/workflows/agents-verify-to-new-pr.yml",
)

ACTIONLINT_ALLOWLIST = ROOT / ".github/actionlint-allowlist.txt"
TEMPLATE_DRIFT_ALLOWLIST = ROOT / "config/template-drift-allowlist.txt"
DRIFT_SCRIPT = ROOT / "scripts/consumer_sync/check_template_drift.py"


def _actionlint_changed_agents_workflow_paths() -> list[Path]:
    """Paths matched by the issue #5555 actionlint acceptance command."""
    paths = sorted((ROOT / ".github/workflows").glob("agents-*.yml"))
    paths.extend(
        [
            ROOT / "templates/consumer-repo/.github/workflows/agents-keepalive-loop-reporter.yml",
            ROOT / "templates/consumer-repo/.github/workflows/agents-verify-to-new-pr.yml",
        ]
    )
    return paths


def _actionlint_ignore_args() -> list[str]:
    if not ACTIONLINT_ALLOWLIST.is_file():
        return []
    extra: list[str] = []
    for line in ACTIONLINT_ALLOWLIST.read_text(encoding="utf-8").splitlines():
        entry = line.strip()
        if entry and not entry.startswith("#"):
            extra.append(f"-ignore={entry}")
    extra.append("-no-color")
    return extra


def _workflow_permissions(path: str) -> dict:
    data = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))
    perms = data.get("permissions")
    if perms is None:
        return {}
    if isinstance(perms, str):
        if perms == "write-all":
            return {
                "contents": "write",
                "issues": "write",
                "pull-requests": "write",
                "actions": "write",
            }
        return {}
    assert isinstance(perms, dict), f"{path}: permissions must be a mapping or Actions shorthand"
    return perms


@pytest.mark.parametrize("path", TARGET_WORKFLOWS)
def test_workflow_level_permissions_exclude_write_scopes(path: str) -> None:
    """Write scopes belong on jobs that perform token writes, not the workflow default."""
    perms = _workflow_permissions(path)
    elevated = {
        scope: level
        for scope, level in perms.items()
        if scope in AGENTS_WRITE_SCOPES and str(level).lower() != "read"
    }
    assert not elevated, f"{path}: workflow-level permissions must not grant write: {elevated}"


def _excessive_permissions_errors(sarif: dict) -> list[dict]:
    results = sarif["runs"][0].get("results") or []
    return [
        row
        for row in results
        if row.get("ruleId") == "zizmor/excessive-permissions"
        and row.get("level") == "error"
        and row.get("locations")
    ]


def _zizmor_agents_excessive_permissions_count(sarif: dict) -> int:
    return len(
        [
            row
            for row in _excessive_permissions_errors(sarif)
            if row["locations"][0]["physicalLocation"]["artifactLocation"]["uri"].startswith(
                ".github/workflows/agents-"
            )
        ]
    )


def _run_zizmor_sarif() -> dict:
    binary = shutil.which("zizmor")
    if not binary:
        pytest.skip("zizmor is not installed on PATH")

    env = {key: value for key, value in os.environ.items() if key != "GITHUB_TOKEN"}
    env["GH_TOKEN"] = "offline-dummy"
    command = [
        binary,
        "--offline",
        "--config",
        str(ZIZMOR_CONFIG),
        "--format",
        "sarif",
        *[str(path) for path in SCAN_ROOTS],
    ]
    completed = subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    return json.loads(completed.stdout)


@pytest.mark.slow
def test_zizmor_reports_no_agents_workflow_level_excessive_permissions() -> None:
    """Acceptance gate: error-level excessive-permissions on agents-* workflow YAML is zero."""
    sarif = _run_zizmor_sarif()
    assert _zizmor_agents_excessive_permissions_count(sarif) == 0


def test_deliberate_break_workflow_level_write_detected_by_static_guard() -> None:
    """Re-introducing workflow-level write scopes must fail the static permissions guard."""
    broken = {
        "permissions": {
            "contents": "write",
            "pull-requests": "read",
        }
    }
    elevated = {
        scope: level
        for scope, level in broken["permissions"].items()
        if scope in AGENTS_WRITE_SCOPES and str(level).lower() != "read"
    }
    assert elevated == {"contents": "write"}


def _broken_autofix_loop_with_workflow_contents_write() -> str:
    """Mirror acceptance deliberate-break: restore contents: write at workflow level."""
    source = (ROOT / ".github/workflows/agents-autofix-loop.yml").read_text(encoding="utf-8")
    return source.replace(
        "permissions:\n  contents: read\n",
        "permissions:\n  contents: write\n  pull-requests: write\n  actions: write\n",
        1,
    )


def test_deliberate_break_autofix_loop_workflow_level_write_shape() -> None:
    """Acceptance cites agents-autofix-loop.yml:21; broken YAML must restore workflow writes."""
    data = yaml.safe_load(_broken_autofix_loop_with_workflow_contents_write())
    perms = data["permissions"]
    assert perms["contents"] == "write"
    assert perms["pull-requests"] == "write"
    assert perms["actions"] == "write"


@pytest.mark.slow
def test_deliberate_break_workflow_level_write_detected_by_zizmor() -> None:
    """Acceptance deliberate-break: workflow-level writes on agents-* must surface in SARIF."""
    if not shutil.which("zizmor"):
        pytest.skip("zizmor is not installed on PATH")

    source = (ROOT / ".github/workflows/agents-pr-meta-v4.yml").read_text(encoding="utf-8")
    broken = source.replace(
        "permissions:\n  contents: read\n",
        "permissions:\n  issues: write\n  pull-requests: write\n",
        1,
    )

    env = {key: value for key, value in os.environ.items() if key != "GITHUB_TOKEN"}
    env["GH_TOKEN"] = "offline-dummy"
    command = [
        shutil.which("zizmor"),
        "--offline",
        "--config",
        str(ZIZMOR_CONFIG),
        "--format",
        "sarif",
    ]

    with tempfile.TemporaryDirectory() as tmp:
        probe_root = Path(tmp)
        probe_dir = probe_root / ".github/workflows"
        probe_dir.mkdir(parents=True)
        probe_file = probe_dir / "agents-zizmor-deliberate-break-probe.yml"
        probe_file.write_text(broken, encoding="utf-8")
        completed = subprocess.run(
            [*command, str(probe_root / ".github/workflows")],
            cwd=ROOT,
            env=env,
            check=False,
            capture_output=True,
            text=True,
        )
        assert completed.returncode == 0, completed.stderr or completed.stdout
        sarif = json.loads(completed.stdout)

    agent_probe_errors = [
        row
        for row in _excessive_permissions_errors(sarif)
        if Path(row["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]).name
        == "agents-zizmor-deliberate-break-probe.yml"
    ]
    assert len(agent_probe_errors) >= 1


def test_actionlint_agents_workflow_scope_is_clean() -> None:
    """Acceptance gate: actionlint is clean on agents-* and paired consumer workflows."""
    actionlint = shutil.which("actionlint")
    if not actionlint:
        pytest.skip("actionlint is not installed on PATH")

    paths = [str(path.relative_to(ROOT)) for path in _actionlint_changed_agents_workflow_paths()]
    completed = subprocess.run(
        [actionlint, *_actionlint_ignore_args(), *paths],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stdout or completed.stderr


def test_template_drift_allowlist_exits_zero() -> None:
    """Acceptance gate: template drift check passes with the fleet allowlist."""
    completed = subprocess.run(
        ["python", str(DRIFT_SCRIPT), "--allowlist", str(TEMPLATE_DRIFT_ALLOWLIST)],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stdout or completed.stderr


CODE_SCANNING_AGENTS_EXCESSIVE_PERMISSIONS_JQ = (
    '.[] | select(.rule.id=="zizmor/excessive-permissions" and .rule.severity=="error" '
    'and (.most_recent_instance.location.path | test("^\\.github/workflows/agents-"))) | .number'
)


def _open_agents_excessive_permissions_alert_count() -> int:
    """Issue #5555 post-merge query: open error-level agents-* excessive-permissions alerts."""
    gh = shutil.which("gh")
    if not gh:
        pytest.skip("gh is not installed on PATH")
    token = (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    if not token:
        pytest.skip("GH_TOKEN or GITHUB_TOKEN is required for code-scanning API access")

    env = os.environ.copy()
    env["GH_TOKEN"] = token
    completed = subprocess.run(
        [
            gh,
            "api",
            "--paginate",
            "repos/stranske/Workflows/code-scanning/alerts?tool_name=zizmor&state=open&per_page=100",
            "--jq",
            CODE_SCANNING_AGENTS_EXCESSIVE_PERMISSIONS_JQ,
        ],
        cwd=ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    return sum(1 for line in completed.stdout.splitlines() if line.strip())


@pytest.mark.slow
def test_post_merge_code_scanning_agents_excessive_permissions_is_zero() -> None:
    """Post-merge acceptance: Health 51 rescan on main leaves zero matching open alerts."""
    gate = os.environ.get("ISSUE_5555_POST_MERGE_VERIFY", "").strip().lower()
    if gate not in {"1", "true", "yes"}:
        pytest.skip(
            "post-merge gate: set ISSUE_5555_POST_MERGE_VERIFY=1 after merge and Health 51 main rescan"
        )
    assert _open_agents_excessive_permissions_alert_count() == 0
