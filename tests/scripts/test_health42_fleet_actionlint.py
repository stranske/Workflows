from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_health42_fleet_actionlint_cli_exits_zero() -> None:
    """``scripts/health42_fleet_actionlint.py`` mirrors Health 42 allowlisted fleet lint."""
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
