"""Guard scripts/issue_acceptance package entrypoint against Ruff W292."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "scripts" / "issue_acceptance" / "__init__.py"


def test_init_py_ends_with_trailing_newline() -> None:
    text = INIT.read_text(encoding="utf-8")
    assert text[-1:] == "\n", (
        "scripts/issue_acceptance/__init__.py must end with a newline (Ruff W292)"
    )
