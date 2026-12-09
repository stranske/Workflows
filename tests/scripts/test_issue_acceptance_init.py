"""Guard scripts/issue_acceptance package entrypoint against Ruff W292."""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "scripts" / "issue_acceptance" / "__init__.py"


def test_init_py_ends_with_trailing_newline() -> None:
    text = INIT.read_text(encoding="utf-8")
    assert text[-1:] == "\n"


def test_init_py_passes_ruff_check_without_w292() -> None:
    """Mirror Gate lint-ruff on the package entrypoint (W292 trailing newline)."""
    result = subprocess.run(
        ["ruff", "check", str(INIT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (result.stdout + result.stderr).strip() or "ruff check failed"
    assert "W292" not in (result.stdout + result.stderr)
