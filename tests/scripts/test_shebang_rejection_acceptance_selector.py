"""Guard the PR acceptance pytest -k expression for issue-3743 shebang modules."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

ACCEPTANCE_K = (
    "test_shebang_rejection_acceptance_run or test_shebang_rejection_archive_bindings "
    "or test_shebang_rejection_delivered_archives or test_shebang_rejection_ignores_new_workflows"
)

REQUIRED_MODULES = (
    "test_shebang_rejection_acceptance_run.py",
    "test_shebang_rejection_archive_bindings.py",
    "test_shebang_rejection_delivered_archives.py",
    "test_shebang_rejection_ignores_new_workflows.py",
)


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
