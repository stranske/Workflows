"""Issue #6039: paginate PR files and issue comments for keepalive/conflict scans."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from tests.workflows.node_tap import assert_named_node_test


def _require_node() -> None:
    if shutil.which("node") is None:
        import pytest

        pytest.skip("Node.js is required for keepalive pagination regression tests")


def _run_named_test(test_file: Path, test_name: str) -> None:
    _require_node()
    repo_root = Path(__file__).resolve().parents[2]
    command = [
        "node",
        "--test",
        "--test-reporter=tap",
        f"--test-name-pattern=^{re.escape(test_name)}$",
        str(test_file),
    ]
    result = subprocess.run(command, capture_output=True, text=True, cwd=repo_root)
    assert_named_node_test(result, test_name)


def test_issue_6039_rate_limit_notice_found_after_many_comments() -> None:
    test_name = "recent rate-limit notice is found after many comments"
    repo_root = Path(__file__).resolve().parents[2]
    test_file = repo_root / ".github/scripts/__tests__/keepalive-loop.test.js"
    _run_named_test(test_file, test_name)


def test_issue_6039_conflict_detector_lists_101_pr_files() -> None:
    test_name = "checkGitHubMergeability lists all changed files when a PR has 101 files"
    repo_root = Path(__file__).resolve().parents[2]
    test_file = repo_root / ".github/scripts/__tests__/conflict-detector.test.js"
    _run_named_test(test_file, test_name)
