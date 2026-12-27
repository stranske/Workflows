"""Consumer sync layout: keepalive canonical acceptance must not import Workflows-local modules."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNNER_LIB = REPO_ROOT / "scripts" / "runner_lib"

LEGACY_MARKDOWN = """## Acceptance Criteria
- [ ] Named test only without backticks.
"""


def _copy_consumer_runner_lib(tmp_path: Path, *, regular_package: bool = True) -> Path:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    if regular_package:
        (scripts / "__init__.py").write_text("", encoding="utf-8")
    shutil.copytree(RUNNER_LIB, scripts / "runner_lib")
    return scripts


def test_consumer_layout_patch_pr_non_allowlisted_issue_exits_zero(tmp_path: Path) -> None:
    """Only runner_lib is synced; issue_6054_acceptance is not — helper must still exit 0."""
    scripts = _copy_consumer_runner_lib(tmp_path, regular_package=True)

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


def test_consumer_layout_patch_pr_allowlisted_issue_exits_zero(tmp_path: Path) -> None:
    """Allowlisted issue #6054 must fall back cleanly when issue_6054_acceptance is absent."""
    scripts = _copy_consumer_runner_lib(tmp_path, regular_package=True)

    helper = scripts / "runner_lib" / "keepalive_canonical_acceptance.py"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(tmp_path)
    env["GITHUB_REPOSITORY"] = "stranske/Workflows"

    result = subprocess.run(
        [sys.executable, str(helper), "--patch-pr", "6054"],
        input=LEGACY_MARKDOWN,
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == LEGACY_MARKDOWN


@pytest.mark.parametrize("regular_package", [False, True], ids=["namespace", "regular"])
def test_consumer_layout_typecheck_mypy_passes(tmp_path: Path, regular_package: bool) -> None:
    """Consumer mypy checks synced runner_lib without Workflows-only issue_6054_acceptance.

    Regression test for stranske/Workflows#6383 (stranske/trip-planner#2185): a static
    ``from scripts import issue_6054_acceptance`` fails consumer ``mypy`` with
    ``Module "scripts" has no attribute "issue_6054_acceptance" [attr-defined]``.
    """
    _copy_consumer_runner_lib(tmp_path, regular_package=regular_package)
    config = tmp_path / "pyproject.toml"
    config.write_text(
        "[tool.mypy]\nexplicit_package_bases = true\nnamespace_packages = true\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env.pop("MYPYPATH", None)

    # Resolve scripts.* strictly from the simulated consumer checkout so Workflows'
    # own scripts/issue_6054_acceptance.py cannot leak onto mypy's search path.
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "mypy",
            "--config-file",
            str(config),
            "--cache-dir",
            str(tmp_path / "mypy-cache"),
            "--no-incremental",
            "--follow-imports=silent",
            "scripts/runner_lib/keepalive_canonical_acceptance.py",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Success: no issues found" in result.stdout
