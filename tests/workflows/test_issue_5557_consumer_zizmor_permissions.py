"""Issue #5557 acceptance helpers for consumer-template workflow permissions.

Pre-merge zizmor counting needs the zizmor CLI (Health 51 / local anaconda install).
Static assertions cover the seven in-scope workflows when the CLI is absent in CI pytest.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
import yaml
from scripts.runner_lib.zizmor_code_scanning_alerts import (
    consumer_template_open_alert_count,
    github_cli_token,
)
from scripts.runner_lib.zizmor_consumer_scan import (
    consumer_excessive_permissions_count,
    zizmor_argv,
)

ROOT = Path(__file__).resolve().parents[2]
ROOT_WORKFLOWS = ROOT / ".github/workflows"
TEMPLATE_WORKFLOWS = ROOT / "templates/consumer-repo/.github/workflows"
TARGET_WORKFLOWS = (
    "agents-80-pr-event-hub.yml",
    "agents-81-gate-followups.yml",
    "agents-keepalive-loop-reporter.yml",
    "agents-keepalive-sweep.yml",
    "agents-verify-to-new-pr.yml",
    "autofix.yml",
    "maint-coverage-guard.yml",
)
ROOT_COUNTERPART_WORKFLOWS = (
    "agents-keepalive-loop-reporter.yml",
    "agents-keepalive-sweep.yml",
    "agents-verify-to-new-pr.yml",
    "autofix.yml",
    "maint-coverage-guard.yml",
)
WORKFLOW_LEVEL_WRITE = re.compile(
    r"^\s+(actions|contents|issues|pull-requests):\s+write\s*$", re.MULTILINE
)
AGENTS_80 = TEMPLATE_WORKFLOWS / "agents-80-pr-event-hub.yml"


def _workflow_level_permissions(path: Path) -> dict[str, str]:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    block = document.get("permissions") or {}
    if not isinstance(block, dict):
        return {}
    return {str(key): str(value) for key, value in block.items()}


def _build_deliberate_break_agents_80(source_text: str) -> str:
    """Restore workflow-level `actions: write` and let `resolve` inherit it.

    In GitHub Actions (and zizmor v1.33+), a job-level `permissions:` block shadows the
    workflow-level block. Dropping `resolve`'s job-level override reproduces the pre-fix
    inheritance path without relying on an unmerged branch commit SHA or mutating tracked files.
    """
    with_workflow_write = source_text.replace(
        "permissions:\n  checks: read\n",
        "permissions:\n  actions: write\n  checks: read\n",
        1,
    )
    assert with_workflow_write != source_text, "failed to inject workflow-level actions: write"
    with_inherited_job = with_workflow_write.replace(
        "    permissions:\n      contents: read\n      checks: read\n",
        "",
        1,
    )
    assert with_inherited_job != with_workflow_write, "failed to drop resolve job permissions"
    return with_inherited_job


def _expected_actionlint_version() -> str:
    pin_file = ROOT / ".github/config/workflow-linters.env"
    for line in pin_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("ACTIONLINT_VERSION="):
            return line.split("=", 1)[1].strip()
    raise AssertionError(f"missing ACTIONLINT_VERSION in {pin_file}")


def _actionlint_extra_args() -> list[str]:
    allowlist = ROOT / ".github/actionlint-allowlist.txt"
    extra: list[str] = []
    if allowlist.is_file():
        for line in allowlist.read_text(encoding="utf-8").splitlines():
            entry = line.strip()
            if entry and not entry.startswith("#"):
                extra.append(f"-ignore={entry}")
    return extra


@pytest.mark.parametrize("workflow_name", TARGET_WORKFLOWS)
def test_consumer_workflow_level_permissions_exclude_write_scopes(workflow_name: str) -> None:
    """A1 static half: the seven scoped workflows keep workflow-level grants read-only."""
    permissions = _workflow_level_permissions(TEMPLATE_WORKFLOWS / workflow_name)
    assert permissions, f"missing workflow-level permissions in {workflow_name}"
    assert not any(value == "write" for value in permissions.values()), permissions


def test_deliberate_break_mutation_reintroduces_workflow_level_write() -> None:
    """Deliberate-break helper injects workflow-level actions: write with an inheriting job."""
    mutated = _build_deliberate_break_agents_80(AGENTS_80.read_text(encoding="utf-8"))
    parsed = yaml.safe_load(mutated)
    assert parsed["permissions"]["actions"] == "write"
    assert "permissions" not in parsed["jobs"]["resolve"]
    assert WORKFLOW_LEVEL_WRITE.search(mutated)


@pytest.fixture()
def zizmor_cli() -> list[str]:
    try:
        return zizmor_argv()
    except RuntimeError as error:
        pytest.skip(str(error))


def test_zizmor_consumer_template_excessive_permissions_count_is_zero(
    zizmor_cli: list[str],
) -> None:
    """A1: fleet scan reports zero error-level excessive-permissions in consumer templates."""
    assert consumer_excessive_permissions_count(zizmor_cli) == 0


def test_zizmor_deliberate_break_pre_fix_agents_80_raises_count(
    zizmor_cli: list[str], tmp_path: Path
) -> None:
    """A4: restoring workflow-level actions: write on an inheriting job raises count >= 1."""
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    mutated_path = tmp_path / "templates/consumer-repo/.github/workflows/agents-80-pr-event-hub.yml"
    mutated_path.parent.mkdir(parents=True)
    mutated_path.write_text(
        _build_deliberate_break_agents_80(AGENTS_80.read_text(encoding="utf-8")),
        encoding="utf-8",
    )
    broken = consumer_excessive_permissions_count(
        zizmor_cli,
        cwd=tmp_path,
        scopes=("templates/consumer-repo/.github/workflows",),
    )
    assert broken >= 1, f"expected deliberate-break count >= 1, got {broken}"
    assert consumer_excessive_permissions_count(zizmor_cli) == 0


def _git_default_branch() -> str:
    branch = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return branch


def _post_merge_gate_ready() -> tuple[bool, str]:
    head_ref = os.environ.get("GITHUB_HEAD_REF", "").strip()
    if head_ref and head_ref != "main":
        return False, f"PR branch {head_ref!r} (defer until merge to main and Health 51 re-scan)"
    ref_name = os.environ.get("GITHUB_REF_NAME", "").strip()
    if ref_name and ref_name != "main":
        return False, f"ref {ref_name!r} is not main"
    branch = _git_default_branch()
    if branch != "main":
        return False, f"checked out branch {branch!r} is not main"
    return True, ""


def test_post_merge_consumer_template_zizmor_code_scanning_alerts_zero() -> None:
    """A5: after merge + Health 51, open consumer-template excessive-permissions alerts are zero."""
    gate = os.environ.get("ISSUE_5557_POST_MERGE_VERIFY", "").strip().lower()
    if gate not in {"1", "true", "yes"}:
        pytest.skip(
            "post-merge gate: set ISSUE_5557_POST_MERGE_VERIFY=1 after merge and Health 51 main rescan"
        )
    ready, reason = _post_merge_gate_ready()
    if not ready:
        pytest.skip(f"post-merge owner record: {reason}")
    if not shutil.which("gh"):
        pytest.skip("gh CLI not installed")
    if not github_cli_token():
        pytest.skip("GH_TOKEN or GITHUB_TOKEN required for code-scanning API query")
    assert consumer_template_open_alert_count() == 0


def test_health_74_template_drift_exits_zero() -> None:
    """A3: Health 74 checker exits 0 (scripts/consumer_sync/check_template_drift.py)."""
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/check_template_drift.py")],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        check=True,
    )


def test_changed_consumer_workflows_actionlint_clean() -> None:
    """A2: scoped workflows pass Health-42 allowlisted actionlint (models is a known false positive)."""
    actionlint = shutil.which("actionlint")
    if not actionlint:
        pytest.skip("actionlint not installed")
    version = subprocess.run(
        [actionlint, "-version"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()[0]
    expected = _expected_actionlint_version()
    if version != expected:
        pytest.skip(
            f"actionlint {version} != pinned {expected} (install from workflow-linters.env)"
        )
    touched_targets = [str(TEMPLATE_WORKFLOWS / name) for name in TARGET_WORKFLOWS] + [
        str(ROOT_WORKFLOWS / name) for name in ROOT_COUNTERPART_WORKFLOWS
    ]
    extra_args = _actionlint_extra_args()
    subprocess.run(
        [actionlint, *extra_args, "-no-color", "-oneline", *touched_targets],
        cwd=ROOT,
        check=True,
    )
    fleet_targets = sorted(
        str(path)
        for directory in (ROOT_WORKFLOWS, TEMPLATE_WORKFLOWS)
        for path in directory.glob("*.yml")
    )
    subprocess.run(
        [actionlint, *extra_args, "-no-color", "-oneline", *fleet_targets],
        cwd=ROOT,
        check=True,
    )


def test_issue_5557_acceptance_names_pytest_gates() -> None:
    """Keepalive can run the zizmor/actionlint/drift acceptance gates via pytest node ids."""
    from scripts.runner_lib.acceptance_gate import extract_commands

    acceptance = textwrap.dedent("""
        ## Acceptance Criteria
        - [ ] `pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::test_zizmor_consumer_template_excessive_permissions_count_is_zero`
        - [ ] `pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::test_changed_consumer_workflows_actionlint_clean`
        - [ ] `pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::test_health_74_template_drift_exits_zero`
        - [ ] `pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::test_zizmor_deliberate_break_pre_fix_agents_80_raises_count`
        """)
    commands = [command.command for command in extract_commands(acceptance)]
    assert commands == [
        "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
        "test_zizmor_consumer_template_excessive_permissions_count_is_zero",
        "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
        "test_changed_consumer_workflows_actionlint_clean",
        "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
        "test_health_74_template_drift_exits_zero",
        "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
        "test_zizmor_deliberate_break_pre_fix_agents_80_raises_count",
    ]
