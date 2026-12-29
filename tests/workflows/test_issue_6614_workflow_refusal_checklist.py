"""Issue #6614: workflow-file refusal skip must ignore open acceptance criteria."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_KEEPALIVE_LOOP_TEST = _REPO_ROOT / ".github/scripts/__tests__/keepalive-loop.test.js"

_HELPER_REGRESSION = "workflow refusal blocking ignores acceptance criteria in the checklist text"
_INTEGRATION_REGRESSION = (
    "a failed Gate does not redispatch work only the refused files can satisfy"
)


def _require_node() -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js is required for keepalive loop regression tests")


def _run_keepalive_loop_pattern(pattern: str) -> subprocess.CompletedProcess[str]:
    _require_node()
    env = {
        **os.environ,
        "NODE_OPTIONS": "--experimental-test-isolation=none",
        "HAS_CODEX_AUTH": "true",
        "HAS_CLAUDE_OAUTH": "true",
        "ROUTE_WEIGHTS_URL": "http://127.0.0.1:9/route-weights-unreachable.json",
    }
    command = [
        "node",
        "--test",
        "--test-reporter=tap",
        f"--test-name-pattern={pattern}",
        str(_KEEPALIVE_LOOP_TEST),
    ]
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        cwd=_REPO_ROOT,
        env=env,
        check=False,
    )


def _assert_both_loop_copies_pass(result: subprocess.CompletedProcess[str], label: str) -> None:
    assert (
        result.returncode == 0
    ), f"{label} failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    passes = [line for line in result.stdout.splitlines() if line.startswith("ok ")]
    assert len(passes) == 2, (
        f"{label}: expected root and template keepalive_loop.js copies to pass;\n"
        f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    )


def test_issue_6614_helper_rejects_combined_tasks_and_acceptance_checklist() -> None:
    """Unchecked acceptance paths make the helper return false when folded into tasksText."""
    result = _run_keepalive_loop_pattern(_HELPER_REGRESSION)
    _assert_both_loop_copies_pass(result, "workflowRefusalBlocksHead helper regression")


def test_issue_6614_open_acceptance_does_not_block_workflow_refusal_skip() -> None:
    """evaluateKeepaliveLoop still skips when only task items need refused workflow files."""
    result = _run_keepalive_loop_pattern(_INTEGRATION_REGRESSION)
    _assert_both_loop_copies_pass(result, "workflow-file-refused integration regression")
