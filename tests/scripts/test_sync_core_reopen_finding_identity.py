"""Gate wrapper: run sync-core reopen regression in the lane checkout layout."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SYNC_CORE_ROOT = Path(__file__).resolve().parents[2] / "sync-core"


def test_sync_core_reopen_finding_identity() -> None:
    assert SYNC_CORE_ROOT.name == "sync-core"
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-k", "sync_core_reopen_finding_identity"],
        cwd=SYNC_CORE_ROOT,
        check=False,
    )
    assert completed.returncode == 0
