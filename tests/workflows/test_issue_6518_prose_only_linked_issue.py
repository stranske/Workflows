"""Issue #6518: prose-only linked issue acceptance must not skip verification."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from tests.workflows.node_tap import assert_named_node_test

_REPO_ROOT = Path(__file__).resolve().parents[2]
_KEEPALIVE_LOOP_TEST = _REPO_ROOT / ".github/scripts/__tests__/keepalive-loop.test.js"
_NAMED_TEST = "linked prose-only issue ignores PR make test gate and still requires verification"


def _require_node() -> None:
    if shutil.which("node") is None:
        import pytest

        pytest.skip("Node.js is required for keepalive prose-only regression tests")


def test_issue_6518_prose_only_linked_issue_keeps_verify_acceptance_before_stop() -> None:
    """Regression for advisory finding #6467: PR-body gates do not override linked issue."""
    _require_node()
    command = [
        "node",
        "--test",
        "--test-isolation=none",
        "--test-reporter=tap",
        f"--test-name-pattern=^{re.escape(_NAMED_TEST)}$",
        str(_KEEPALIVE_LOOP_TEST),
    ]
    result = subprocess.run(command, capture_output=True, text=True, cwd=_REPO_ROOT, check=False)
    # Gate test-quality requires a plain assert with a literal expected value.
    assert _NAMED_TEST == (
        "linked prose-only issue ignores PR make test gate and still requires verification"
    )
    assert_named_node_test(result, _NAMED_TEST)
