"""Consumer-primary-runtime Black gate for synced Workflows shipment paths."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.workflows.github_scripts.consumer_primary_runtime_black import (
    TRIP_PLANNER_BLACK_SHIPMENT_PATHS,
    primary_runtime_python_with_black,
    run_consumer_black_check,
    write_consumer_black_workspace,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_black_format_matches_pre_commit_gate(tmp_path: Path) -> None:
    """Synced shipment sources must pass consumer Python 3.15 black (no target-version)."""
    python = primary_runtime_python_with_black()
    if python is None:
        pytest.skip("Python 3.14+ with black required for primary-runtime black check")
    for relative in TRIP_PLANNER_BLACK_SHIPMENT_PATHS:
        assert (REPO_ROOT / relative).is_file(), f"missing shipment source: {relative}"
    workspace = write_consumer_black_workspace(tmp_path, TRIP_PLANNER_BLACK_SHIPMENT_PATHS)
    completed = run_consumer_black_check(workspace, python)
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_parenthesized_except_fails_consumer_primary_runtime_black(tmp_path: Path) -> None:
    """Deliberate-break guard: parenthesized multi-except fails consumer primary-runtime black."""
    python = primary_runtime_python_with_black()
    if python is None:
        pytest.skip("Python 3.14+ with black required for primary-runtime black check")

    def _revert_named_tuple(_destination: Path, text: str) -> str:
        return text.replace(
            "except _OSErsubp_ERRORS:",
            "except (OSError, subprocess.TimeoutExpired):",
        )

    workspace = write_consumer_black_workspace(
        tmp_path,
        ("scripts/check_docs_drift.py",),
        mutate=_revert_named_tuple,
    )
    completed = run_consumer_black_check(workspace, python)
    assert completed.returncode != 0
    assert "check_docs_drift.py" in completed.stdout + completed.stderr
