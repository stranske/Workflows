"""Issue #5557 acceptance helpers for consumer-template workflow permissions.

Pre-merge zizmor counting needs the zizmor CLI (Health 51 / local anaconda install).
Static assertions cover the seven in-scope workflows when the CLI is absent in CI pytest.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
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
WORKFLOW_LEVEL_WRITE = re.compile(
    r"^\s+(actions|contents|issues|pull-requests):\s+write\s*$", re.MULTILINE
)
AGENTS_80 = TEMPLATE_WORKFLOWS / "agents-80-pr-event-hub.yml"
PREF_FIX_AGENTS_80_SHA = "02e07f2b8^"
ZIZMOR_SCOPES = (
    ".github/workflows",
    "templates/consumer-repo/.github/workflows",
    "templates/integration-repo/.github/workflows",
)


def _workflow_level_permissions(path: Path) -> dict[str, str]:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    block = document.get("permissions") or {}
    if not isinstance(block, dict):
        return {}
    return {str(key): str(value) for key, value in block.items()}


def _consumer_excessive_permissions_count(zizmor: Path) -> int:
    sarif = subprocess.run(
        [
            str(zizmor),
            "--config",
            str(ROOT / ".github/zizmor.yml"),
            "--format",
            "sarif",
            *ZIZMOR_SCOPES,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "GH_TOKEN": os.environ.get("GH_TOKEN", "")},
    )
    payload = json.loads(sarif.stdout)
    pattern = re.compile(r"^templates/consumer-repo/")
    return sum(
        1
        for result in payload["runs"][0]["results"]
        if result.get("ruleId") == "zizmor/excessive-permissions"
        and result.get("level") == "error"
        and pattern.search(
            result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
        )
    )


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


def test_pref_fix_agents_80_snapshot_had_workflow_level_writes() -> None:
    """Deliberate-break baseline: pre-fix agents-80 carried workflow-level write grants."""
    pre_fix = subprocess.run(
        ["git", "show", f"{PREF_FIX_AGENTS_80_SHA}:{AGENTS_80.relative_to(ROOT)}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert WORKFLOW_LEVEL_WRITE.search(pre_fix), "pre-fix agents-80 missing workflow-level write"


@pytest.fixture()
def zizmor_exe() -> Path:
    candidate = shutil.which("zizmor")
    if candidate:
        return Path(candidate)
    pytest.skip("zizmor CLI not installed")


def test_zizmor_consumer_template_excessive_permissions_count_is_zero(zizmor_exe: Path) -> None:
    """A1: fleet scan reports zero error-level excessive-permissions in consumer templates."""
    assert _consumer_excessive_permissions_count(zizmor_exe) == 0


def test_zizmor_deliberate_break_pre_fix_agents_80_raises_count(zizmor_exe: Path) -> None:
    """A4: temporarily restoring pre-fix agents-80 raises the scoped count, then revert restores 0."""
    original = AGENTS_80.read_text(encoding="utf-8")
    pre_fix = subprocess.run(
        ["git", "show", f"{PREF_FIX_AGENTS_80_SHA}:{AGENTS_80.relative_to(ROOT)}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    try:
        AGENTS_80.write_text(pre_fix, encoding="utf-8")
        broken = _consumer_excessive_permissions_count(zizmor_exe)
        assert broken >= 1, f"expected deliberate-break count >= 1, got {broken}"
    finally:
        AGENTS_80.write_text(original, encoding="utf-8")
    assert _consumer_excessive_permissions_count(zizmor_exe) == 0


def test_changed_consumer_workflows_actionlint_clean() -> None:
    """A2 (scoped): changed consumer templates are actionlint-clean."""
    actionlint = shutil.which("actionlint")
    if not actionlint:
        pytest.skip("actionlint not installed")
    targets = [str(TEMPLATE_WORKFLOWS / name) for name in TARGET_WORKFLOWS]
    subprocess.run(
        [actionlint, *_actionlint_extra_args(), "-no-color", "-oneline", *targets],
        cwd=ROOT,
        check=True,
    )


def test_issue_5557_acceptance_names_pytest_gates() -> None:
    """Keepalive can run the zizmor/actionlint acceptance gates via pytest node ids."""
    from scripts.runner_lib.acceptance_gate import extract_commands

    acceptance = textwrap.dedent(
        """
        ## Acceptance Criteria
        - [ ] `pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::test_zizmor_consumer_template_excessive_permissions_count_is_zero`
        - [ ] `pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::test_zizmor_deliberate_break_pre_fix_agents_80_raises_count`
        - [ ] `pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::test_changed_consumer_workflows_actionlint_clean`
        """
    )
    commands = [command.command for command in extract_commands(acceptance)]
    assert commands == [
        "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
        "test_zizmor_consumer_template_excessive_permissions_count_is_zero",
        "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
        "test_zizmor_deliberate_break_pre_fix_agents_80_raises_count",
        "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
        "test_changed_consumer_workflows_actionlint_clean",
    ]