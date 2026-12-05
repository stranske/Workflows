"""Guard the PR acceptance pytest -k expression for issue-3743 shebang modules."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from tests.scripts.shebang_rejection_acceptance import (
    ACCEPTANCE_PYTEST_K,
    REQUIRED_ACCEPTANCE_MODULE_STEMS,
)

ROOT = Path(__file__).resolve().parents[2]

ACCEPTANCE_K = ACCEPTANCE_PYTEST_K

REQUIRED_MODULES = tuple(f"{stem}.py" for stem in REQUIRED_ACCEPTANCE_MODULE_STEMS)


def test_acceptance_k_selects_tests_from_all_four_named_modules() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "-k",
            ACCEPTANCE_K,
            "-p",
            "no:asyncio",
            "tests/scripts",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    collected = proc.stdout
    for module in REQUIRED_MODULES:
        stem = module.removesuffix(".py")
        assert stem in collected, f"{module} not selected by acceptance -k expression"
