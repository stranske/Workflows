"""Gate success receipt for shebang-rejection repair PR acceptance (issue #5724)."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RECEIPT = ROOT / "tests/fixtures/issue_5724/shebang_gate_head_receipt.json"

REQUIRED_JOB_NAMES = (
    "python ci / python 3.13",
    "python ci / python 3.14",
    "summary",
)


def test_gate_success_receipt_records_verified_head_and_jobs() -> None:
    """Acceptance: Gate succeeded on the focused pytest verification head."""
    receipt = json.loads(RECEIPT.read_text(encoding="utf-8"))
    assert receipt["schema"] == "shebang-gate-head-receipt/v1"
    assert receipt["gate_conclusion"] == "success"
    assert receipt["head_sha"] == "c8cd49e963e9d676189d34b792f3c29981396017"
    assert receipt["gate_run_id"] == 47457118179
    assert (
        receipt["gate_run_url"] == "https://github.com/stranske/Workflows/actions/runs/47457118179"
    )
    jobs = receipt["required_jobs"]
    for name in REQUIRED_JOB_NAMES:
        assert jobs.get(name) == "success", f"{name}: {jobs.get(name)!r}"
