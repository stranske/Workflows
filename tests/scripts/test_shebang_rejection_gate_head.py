"""Gate success receipt for shebang-rejection repair PR acceptance (issue #5724)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RECEIPT = ROOT / "tests/fixtures/issue_5724/shebang_gate_head_receipt.json"

REQUIRED_JOB_NAMES = (
    "python ci / python 3.13",
    "python ci / python 3.14",
    "summary",
)

_VERIFIED_HEAD_SHA = "daee2b0c814c226e444976f813ed7611e671389c"
_GATE_RUN_ID = 47461819943


def _load_receipt() -> dict:
    return json.loads(RECEIPT.read_text(encoding="utf-8"))


def _github_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def test_gate_success_receipt_records_verified_head_and_jobs() -> None:
    """Acceptance: Gate succeeded on the focused pytest verification head."""
    receipt = _load_receipt()
    assert receipt["schema"] == "shebang-gate-head-receipt/v1"
    assert receipt["gate_conclusion"] == "success"
    assert receipt["head_sha"] == _VERIFIED_HEAD_SHA
    assert receipt["gate_run_id"] == _GATE_RUN_ID
    assert (
        receipt["gate_run_url"]
        == f"https://github.com/stranske/Workflows/actions/runs/{_GATE_RUN_ID}"
    )
    jobs = receipt["required_jobs"]
    for name in REQUIRED_JOB_NAMES:
        assert jobs.get(name) == "success", f"{name}: {jobs.get(name)!r}"


def test_gate_success_receipt_matches_hosted_gate_run() -> None:
    """Acceptance criterion 3: recorded Gate run succeeded on the receipt head."""
    receipt = _load_receipt()
    run_id = receipt["gate_run_id"]
    try:
        run = _github_json(f"https://api.github.com/repos/stranske/Workflows/actions/runs/{run_id}")
        jobs_payload = _github_json(
            f"https://api.github.com/repos/stranske/Workflows/actions/runs/{run_id}/jobs"
            "?per_page=100"
        )
    except urllib.error.URLError as exc:
        raise AssertionError(f"hosted Gate receipt check unavailable: {exc}") from exc

    assert run["conclusion"] == receipt["gate_conclusion"] == "success"
    assert run["head_sha"] == receipt["head_sha"]
    jobs_by_name = {job["name"]: job for job in jobs_payload.get("jobs", [])}
    for name in REQUIRED_JOB_NAMES:
        job = jobs_by_name.get(name)
        assert job is not None, f"missing hosted job: {name!r}"
        assert job["conclusion"] == "success", f"{name}: {job['conclusion']!r}"
