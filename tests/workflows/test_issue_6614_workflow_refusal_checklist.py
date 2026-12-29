"""Issue #6614: workflow-file refusal skip must ignore open acceptance criteria."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.workflows.test_issue_6039_keepalive_pagination import _build_scratch_checkout

_REPO_ROOT = Path(__file__).resolve().parents[2]
_KEEPALIVE_LOOP_TEST = _REPO_ROOT / ".github/scripts/__tests__/keepalive-loop.test.js"
_KEEPALIVE_LOOP_JS = (
    _REPO_ROOT / ".github/scripts/keepalive_loop.js",
    _REPO_ROOT / "templates/consumer-repo/.github/scripts/keepalive_loop.js",
)

_HELPER_REGRESSION = "Test workflowRefusalBlocksHead with unchecked acceptance criterion alongside refused workflow task"
_INTEGRATION_REGRESSION = (
    "a failed Gate does not redispatch work only the refused files can satisfy"
)
_WORKFLOW_REFUSAL_TASKS_ONLY = (
    "workflowRefusalBlocksHead(completion, pr.head.sha, normalisedSections?.tasks)"
)
_WORKFLOW_REFUSAL_COMBINED = "workflowRefusalBlocksHead(completion, pr.head.sha, combinedChecklist)"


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


def test_issue_6614_call_sites_pass_tasks_checklist_only() -> None:
    """Both keepalive_loop.js copies must not fold acceptance into workflowRefusalBlocksHead."""
    for path in _KEEPALIVE_LOOP_JS:
        source = path.read_text(encoding="utf-8")
        assert _WORKFLOW_REFUSAL_TASKS_ONLY in source, path
        assert _WORKFLOW_REFUSAL_COMBINED not in source, path


def _git_show_main_keepalive_loop() -> str:
    result = subprocess.run(
        ["git", "show", "origin/main:.github/scripts/keepalive_loop.js"],
        capture_output=True,
        text=True,
        cwd=_REPO_ROOT,
        check=True,
    )
    return result.stdout


_ISSUE_6614_FIX_COMMIT = "32db79aaf"
_PRE_FIX_KEEPALIVE_LOOP = ".github/scripts/keepalive_loop.js"


def _git_show_pre_fix_keepalive_loop() -> str:
    """Parent of Cursor bootstrap for #6614 (#6615): last main revision with combinedChecklist."""
    spec = f"{_ISSUE_6614_FIX_COMMIT}^:{_PRE_FIX_KEEPALIVE_LOOP}"

    def show() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "show", spec],
            capture_output=True,
            text=True,
            cwd=_REPO_ROOT,
            check=False,
        )

    result = show()
    if result.returncode != 0:
        fetch = subprocess.run(
            [
                "git",
                "fetch",
                "--no-tags",
                "--depth=2",
                "origin",
                _ISSUE_6614_FIX_COMMIT,
            ],
            capture_output=True,
            text=True,
            cwd=_REPO_ROOT,
            check=False,
        )
        if fetch.returncode != 0:
            pytest.skip(
                "unable to deepen git history for the #6614 pre-fix revision: "
                f"{fetch.stderr.strip() or fetch.stdout.strip()}"
            )
        result = show()
    if result.returncode != 0:
        pytest.fail(result.stderr or result.stdout)
    return result.stdout


def test_issue_6614_pre_fix_main_passed_combined_checklist_to_helper() -> None:
    """#6214 reproduced on main: combinedChecklist made the helper see open acceptance paths."""
    loop_source = _git_show_pre_fix_keepalive_loop()
    assert _WORKFLOW_REFUSAL_COMBINED in loop_source
    assert _WORKFLOW_REFUSAL_TASKS_ONLY not in loop_source


def _materialize_origin_main_keepalive_loops(scratch_root: Path) -> None:
    for rel in (
        Path(".github/scripts/keepalive_loop.js"),
        Path("templates/consumer-repo/.github/scripts/keepalive_loop.js"),
    ):
        shown = subprocess.run(
            ["git", "show", f"origin/main:{rel.as_posix()}"],
            capture_output=True,
            text=True,
            cwd=_REPO_ROOT,
            check=True,
        )
        target = scratch_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(shown.stdout, encoding="utf-8")


def _scratch_node_env() -> dict[str, str]:
    return {
        **os.environ,
        "NODE_OPTIONS": "--experimental-test-isolation=none",
        "HAS_CODEX_AUTH": "true",
        "HAS_CLAUDE_OAUTH": "true",
        "ROUTE_WEIGHTS_URL": "http://127.0.0.1:9/route-weights-unreachable.json",
    }


def _run_scratch_keepalive_pattern(
    scratch_root: Path, pattern: str
) -> subprocess.CompletedProcess[str]:
    command = [
        "node",
        "--test",
        "--test-reporter=tap",
        f"--test-name-pattern={pattern}",
        str(scratch_root / ".github/scripts/__tests__/keepalive-loop.test.js"),
    ]
    return subprocess.run(
        command, capture_output=True, text=True, cwd=scratch_root, env=_scratch_node_env()
    )


def _run_helper_regression_on_scratch(scratch_root: Path) -> subprocess.CompletedProcess[str]:
    return _run_scratch_keepalive_pattern(scratch_root, _HELPER_REGRESSION)


def _assert_integration_regression_fails_on_scratch(scratch_root: Path) -> None:
    failed = _run_scratch_keepalive_pattern(scratch_root, _INTEGRATION_REGRESSION)
    assert failed.returncode != 0, failed.stdout + failed.stderr
    not_ok = [
        line
        for line in failed.stdout.splitlines()
        if line.startswith("not ok ") and _INTEGRATION_REGRESSION in line
    ]
    assert len(not_ok) == 2, failed.stdout + failed.stderr


def test_issue_6614_workflow_refusal_blocks_head_on_current_main(tmp_path: Path) -> None:
    """PR task 1: workflowRefusalBlocksHead on origin/main with open acceptance + refused workflow task."""
    _require_node()
    main_loop = _git_show_main_keepalive_loop()
    if _WORKFLOW_REFUSAL_TASKS_ONLY in main_loop:
        pytest.skip("origin/main already includes the #6614 call-site fix")
    assert _WORKFLOW_REFUSAL_COMBINED in main_loop
    scratch_root = _build_scratch_checkout(tmp_path / "checkout")
    _materialize_origin_main_keepalive_loops(scratch_root)
    helper = _run_helper_regression_on_scratch(scratch_root)
    _assert_both_loop_copies_pass(helper, "workflowRefusalBlocksHead on origin/main modules")
    _assert_integration_regression_fails_on_scratch(scratch_root)


def test_issue_6614_helper_rejects_combined_tasks_and_acceptance_checklist() -> None:
    """Unchecked acceptance paths make the helper return false when folded into tasksText."""
    result = _run_keepalive_loop_pattern(_HELPER_REGRESSION)
    _assert_both_loop_copies_pass(result, "workflowRefusalBlocksHead helper regression")


def test_issue_6614_deliberate_break_combined_checklist_redispatches_hosted_round(
    tmp_path: Path,
) -> None:
    """Passing combinedChecklist at the call site regresses skip to fix-lint (#6138)."""
    _require_node()
    original_mtimes = [path.stat().st_mtime_ns for path in _KEEPALIVE_LOOP_JS]

    scratch_root = _build_scratch_checkout(tmp_path / "checkout")
    for rel in (
        Path(".github/scripts/keepalive_loop.js"),
        Path("templates/consumer-repo/.github/scripts/keepalive_loop.js"),
    ):
        loop_path = scratch_root / rel
        source = loop_path.read_text(encoding="utf-8")
        assert _WORKFLOW_REFUSAL_TASKS_ONLY in source
        loop_path.write_text(
            source.replace(_WORKFLOW_REFUSAL_TASKS_ONLY, _WORKFLOW_REFUSAL_COMBINED),
            encoding="utf-8",
        )

    failed = _run_scratch_keepalive_pattern(scratch_root, _INTEGRATION_REGRESSION)
    assert [path.stat().st_mtime_ns for path in _KEEPALIVE_LOOP_JS] == original_mtimes
    assert failed.returncode != 0, failed.stdout + failed.stderr
    not_ok = [
        line
        for line in failed.stdout.splitlines()
        if line.startswith("not ok ") and _INTEGRATION_REGRESSION in line
    ]
    assert len(not_ok) == 2, failed.stdout + failed.stderr


def test_issue_6614_open_acceptance_does_not_block_workflow_refusal_skip() -> None:
    """evaluateKeepaliveLoop still skips when only task items need refused workflow files."""
    result = _run_keepalive_loop_pattern(_INTEGRATION_REGRESSION)
    _assert_both_loop_copies_pass(result, "workflow-file-refused integration regression")


def test_issue_6614_integration_regression_exercises_same_head_skip_with_open_acceptance() -> None:
    """Acceptance criteria: JS integration test must assert skip on the refused head, not fix-lint."""
    source = _KEEPALIVE_LOOP_TEST.read_text(encoding="utf-8")
    start = source.index(_INTEGRATION_REGRESSION)
    block = source[start : start + 3000]
    assert "tests/scripts/test_keepalive_loop.py" in block
    assert "sha-delivered" in block
    assert "assert.equal(blocked.action, 'skip'" in block
    assert "workflow-file-refused" in block
