"""Consumer sync layout: keepalive canonical acceptance must not import Workflows-local modules."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNNER_LIB = REPO_ROOT / "scripts" / "runner_lib"

LEGACY_MARKDOWN = """## Acceptance Criteria
- [ ] Named test only without backticks.
"""


def test_consumer_layout_patch_pr_non_allowlisted_issue_exits_zero(tmp_path: Path) -> None:
    """Only runner_lib is synced; issue_6054_acceptance is not — helper must still exit 0."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "__init__.py").write_text("", encoding="utf-8")
    shutil.copytree(RUNNER_LIB, scripts / "runner_lib")

    helper = scripts / "runner_lib" / "keepalive_canonical_acceptance.py"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(tmp_path)

    result = subprocess.run(
        [sys.executable, str(helper), "--patch-pr", "999"],
        input=LEGACY_MARKDOWN,
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == LEGACY_MARKDOWN
