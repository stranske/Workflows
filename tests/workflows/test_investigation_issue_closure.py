"""Keepalive investigation closures: Node regression wired for pytest CI."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from tests.workflows.node_tap import assert_named_node_test

_REPO_ROOT = Path(__file__).resolve().parents[2]
_INVESTIGATION_TEST = _REPO_ROOT / ".github/scripts/__tests__/investigation-issue-closure.test.js"
_REGRESSION_TEST = "regression test pattern for prose-only linked issue passes on current tree"


def _require_node() -> None:
    if shutil.which("node") is None:
        import pytest

        pytest.skip("Node.js is required for investigation-issue-closure tests")


def test_investigation_closure_regression_runs_named_node_test() -> None:
    """Prose-only linked-issue regression must pass before not-planned issue closure."""
    _require_node()
    command = [
        "node",
        "--test",
        "--test-isolation=none",
        "--test-reporter=tap",
        f"--test-name-pattern=^{re.escape(_REGRESSION_TEST)}$",
        str(_INVESTIGATION_TEST),
    ]
    result = subprocess.run(command, capture_output=True, text=True, cwd=_REPO_ROOT, check=False)
    assert_named_node_test(result, _REGRESSION_TEST)
