"""#5557 shell gates: ``python scripts/check_consumer_template_*.py`` run without PYTHONPATH."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_check_consumer_template_zizmor_prints_zero() -> None:
    """Pre-merge gate helper matches pytest zizmor count (requires zizmor or pipx)."""
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/check_consumer_template_zizmor.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if result.returncode == 2 and "zizmor CLI not installed" in (result.stderr + result.stdout):
        pytest.skip("zizmor CLI not installed")
    assert result.returncode == 0, result.stderr or result.stdout
    assert result.stdout.strip() == "0"
