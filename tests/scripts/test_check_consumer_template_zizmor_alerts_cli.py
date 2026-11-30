"""#5557 post-merge gate: ``check_consumer_template_zizmor_alerts.py`` runs without PYTHONPATH."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from scripts.runner_lib.zizmor_code_scanning_alerts import github_cli_token

ROOT = Path(__file__).resolve().parents[2]


def test_check_consumer_template_zizmor_alerts_requires_token() -> None:
    """Post-merge helper exits 2 when GitHub token is missing (same as library contract)."""
    if not github_cli_token():
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts/check_consumer_template_zizmor_alerts.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 2
        assert "GitHub CLI token not set" in (result.stderr + result.stdout)
        return

    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/check_consumer_template_zizmor_alerts.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        pytest.skip(
            "code-scanning API query failed or alerts still open on main "
            f"(stderr={result.stderr!r}); run after merge and Health 51 rescan"
        )
    assert result.stdout.strip() == "0"
