"""Consumer-primary-runtime Black gate for synced Workflows shipment paths."""

from __future__ import annotations

from pathlib import Path

import pytest
from scripts.sync_manifest_compiler import compile_manifest

from tests.workflows.github_scripts.consumer_primary_runtime_black import (
    TRIP_PLANNER_BLACK_SHIPMENT_PATHS,
    primary_runtime_python_with_black,
    run_consumer_black_check,
    write_consumer_black_workspace,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = REPO_ROOT / ".github" / "sync-manifest.yml"
TRIP_PLANNER = "stranske/trip-planner"


@pytest.fixture(scope="module")
def trip_planner_shipment_sources() -> dict[str, Path]:
    targets = (*TRIP_PLANNER_BLACK_SHIPMENT_PATHS, ".github/scripts/gate_summary.py")
    sources: dict[str, Path] = {}
    for entry in compile_manifest(MANIFEST_PATH).all_entries():
        if entry.include_repos and TRIP_PLANNER not in entry.include_repos:
            continue
        if any(rule.repo == TRIP_PLANNER for rule in entry.skip_repos):
            continue
        if entry.sync_mode == "create_only" and TRIP_PLANNER not in entry.overwrite_repos:
            continue
        for name in targets:
            target = Path(name)
            source = REPO_ROOT / entry.resolved_source
            if entry.is_directory and target.is_relative_to(entry.target):
                source /= target.relative_to(entry.target)
            elif name != entry.target:
                continue
            assert name not in sources, f"multiple shipment sources for {name}"
            assert source.is_file(), f"missing shipment source for {name}: {source}"
            sources[name] = source
    missing = sorted(set(targets) - sources.keys())
    assert not missing, f"sync plan cannot refresh these trip-planner paths: {missing}"
    return sources


def test_trip_planner_black_failures_map_to_sync_manifest_sources(
    trip_planner_shipment_sources: dict[str, Path],
) -> None:
    assert len(TRIP_PLANNER_BLACK_SHIPMENT_PATHS) == 22
    assert len(trip_planner_shipment_sources) == 23


def test_black_format_matches_pre_commit_gate(
    tmp_path: Path, trip_planner_shipment_sources: dict[str, Path]
) -> None:
    """Check Black on the sources the sync plan delivers at trip-planner's paths."""
    python = primary_runtime_python_with_black()
    if python is None:
        pytest.skip("Python 3.14+ with black required for primary-runtime black check")
    workspace = write_consumer_black_workspace(tmp_path, trip_planner_shipment_sources)
    completed = run_consumer_black_check(workspace, python)
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_parenthesized_except_fails_consumer_primary_runtime_black(
    tmp_path: Path, trip_planner_shipment_sources: dict[str, Path]
) -> None:
    """Deliberate-break guard: parenthesized multi-except fails consumer primary-runtime black."""
    python = primary_runtime_python_with_black()
    if python is None:
        pytest.skip("Python 3.14+ with black required for primary-runtime black check")

    def _revert_named_tuple(_destination: Path, text: str) -> str:
        return text.replace(
            "except _OSErsubp_ERRORS:",
            "except (OSError, subprocess.TimeoutExpired):",
        )

    target = "scripts/check_docs_drift.py"
    workspace = write_consumer_black_workspace(
        tmp_path, {target: trip_planner_shipment_sources[target]}, mutate=_revert_named_tuple
    )
    completed = run_consumer_black_check(workspace, python)
    output = completed.stdout + completed.stderr
    assert completed.returncode == 1, output
    assert any(
        line.startswith("would reformat ") and line.endswith(target) for line in output.splitlines()
    ), output
