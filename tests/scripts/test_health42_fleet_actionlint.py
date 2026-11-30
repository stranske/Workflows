from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.xdist_group(name="health42_actionlint")


def test_health42_fleet_actionlint_cli_exits_zero() -> None:
    """``scripts/health42_fleet_actionlint.py`` mirrors Health 42 allowlisted fleet lint."""
    sys.path.insert(0, str(REPO_ROOT))
    from scripts.workflow_lint.health42_actionlint import resolve_actionlint_binary  # noqa: PLC0415

    try:
        resolve_actionlint_binary()
    except RuntimeError as exc:
        pytest.skip(str(exc))
    completed = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts/health42_fleet_actionlint.py")],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    assert "actionlint fleet clean" in completed.stdout


def test_health42_fleet_actionlint_a2_cli_exits_zero() -> None:
    """``health42_fleet_actionlint.py a2`` is the #5557 acceptance gate (allowlist + bare audit)."""
    sys.path.insert(0, str(REPO_ROOT))
    from scripts.workflow_lint.health42_actionlint import resolve_actionlint_binary  # noqa: PLC0415

    try:
        resolve_actionlint_binary()
    except RuntimeError as exc:
        pytest.skip(str(exc))
    completed = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts/health42_fleet_actionlint.py"), "a2"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    assert "actionlint A2" in completed.stdout


def test_bare_fleet_diagnostics_covered_by_health42_allowlist() -> None:
    """Bare fleet actionlint only fails on patterns listed in ``actionlint-allowlist.txt``."""
    sys.path.insert(0, str(REPO_ROOT))
    from scripts.workflow_lint.health42_actionlint import (  # noqa: PLC0415
        assert_bare_fleet_diagnostics_allowlisted,
        resolve_actionlint_binary,
    )

    try:
        resolve_actionlint_binary()
    except RuntimeError as exc:
        pytest.skip(str(exc))
    assert_bare_fleet_diagnostics_allowlisted()
