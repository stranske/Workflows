"""Consumer-primary-runtime Black gate for synced Workflows shipment paths."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts.list_registered_consumer_repos import extract_repos
from scripts.scope_consumer_sync_plan import select_plan
from scripts.select_consumer_sync_phase import select_phase
from scripts.sync_manifest_compiler import CompiledManifest, compile_manifest

from tests.workflows.github_scripts.consumer_primary_runtime_black import (
    primary_runtime_python_with_black,
    run_consumer_black_check,
    write_consumer_black_workspace,
)
from tests.workflows.github_scripts.consumer_primary_runtime_mypy import (
    TRIP_PLANNER_MYPY_SHIPMENT_PATHS,
    run_consumer_mypy_check,
    write_consumer_mypy_workspace,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = REPO_ROOT / ".github" / "sync-manifest.yml"
TRIP_PLANNER = "stranske/trip-planner"
TRIP_PLANNER_REQUIRES_PYTHON = ">=3.15,<3.16"


@pytest.fixture(scope="module")
def compiled_manifest() -> CompiledManifest:
    return compile_manifest(MANIFEST_PATH)


@pytest.fixture(scope="module")
def trip_planner_shipment_sources(compiled_manifest: CompiledManifest) -> dict[str, Path]:
    """Every Python file the sync plan writes in trip-planner.

    Read from the manifest: a list kept by hand missed the file that stopped trip-planner#2211.
    """
    sources: dict[str, Path] = {}
    for entry in compiled_manifest.all_entries():
        if entry.include_repos and TRIP_PLANNER not in entry.include_repos:
            continue
        if any(rule.repo == TRIP_PLANNER for rule in entry.skip_repos):
            continue
        if entry.sync_mode == "create_only" and TRIP_PLANNER not in entry.overwrite_repos:
            continue
        source = REPO_ROOT / entry.resolved_source
        files = source.rglob("*.py") if entry.is_directory else [source]
        for path in files:
            if path.suffix != ".py" or "__pycache__" in path.parts:
                continue
            name = entry.target
            if entry.is_directory:
                name = (Path(name) / path.relative_to(source)).as_posix()
            assert name not in sources, f"multiple shipment sources for {name}"
            assert path.is_file(), f"missing shipment source for {name}: {path}"
            sources[name] = path
    return sources


def test_scheduled_canary_plan_selects_trip_planner_formatter_paths(
    compiled_manifest: CompiledManifest,
) -> None:
    plan, _ = select_plan(compiled_manifest.to_plan(), mode="full")
    workflow = REPO_ROOT / ".github" / "workflows" / "maint-68-sync-consumer-repos.yml"
    canary_config = REPO_ROOT / "config" / "consumer_sync_canaries.json"
    selection = select_phase(
        plan,
        phase="canary",
        registered_repos=extract_repos(workflow, require_block=True),
        canaries=json.loads(canary_config.read_text(encoding="utf-8"))["canaries"],
    )

    assert TRIP_PLANNER in selection["matrix"]["repo"]
    delivery = next(row for row in selection["prospective_diffs"] if row["repo"] == TRIP_PLANNER)
    assert delivery["desired_hash"] == plan["plan_id"]
    assert {
        "scripts/check_docs_drift.py",
        "scripts/interop_self_check.py",
        ".github/scripts/gate_summary.py",
    } <= set(delivery["affected_paths"])


@pytest.fixture(scope="module")
def trip_planner_mypy_shipment_sources(compiled_manifest: CompiledManifest) -> dict[str, Path]:
    sources: dict[str, Path] = {}
    for name in TRIP_PLANNER_MYPY_SHIPMENT_PATHS:
        entry = next(entry for entry in compiled_manifest.all_entries() if entry.target == name)
        source = REPO_ROOT / entry.resolved_source
        assert source.is_file(), f"missing shipment source for {name}: {source}"
        sources[name] = source
    return sources


def test_mypy_matches_reusable_python_ci(
    tmp_path: Path, trip_planner_mypy_shipment_sources: dict[str, Path]
) -> None:
    """Check mypy on shipped scripts matches reusable-10-ci-python's consumer gate."""
    workspace = write_consumer_mypy_workspace(tmp_path, trip_planner_mypy_shipment_sources)
    completed = run_consumer_mypy_check(workspace)
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_check_test_reversal_pre_typeguard_mypy_fails_consumer_primary_runtime(
    tmp_path: Path, trip_planner_mypy_shipment_sources: dict[str, Path]
) -> None:
    """Deliberate-break guard: bool _is_test_function fails the matrix mypy gate (#6389)."""

    def _revert_typeguard(_destination: Path, text: str) -> str:
        return text.replace(
            "def _is_test_function(node: ast.AST) -> TypeGuard[_TestFunc]:",
            "def _is_test_function(node: ast.AST) -> bool:",
        ).replace("from typing import TypeGuard\n", "")

    workspace = write_consumer_mypy_workspace(
        tmp_path, trip_planner_mypy_shipment_sources, mutate=_revert_typeguard
    )
    completed = run_consumer_mypy_check(workspace)
    output = completed.stdout + completed.stderr
    assert completed.returncode != 0, output
    assert "scripts/check_test_reversal.py" in output
    assert 'Incompatible types in "yield"' in output
    assert '"stmt" has no attribute "name"' in output


def test_black_check_covers_every_delivered_python_file(
    trip_planner_shipment_sources: dict[str, Path],
) -> None:
    """Files of three delivery kinds are covered: a script, a directory's file, a workflow script."""
    assert {
        "scripts/verifier/gate_deliberate_break_evidence.py",
        "scripts/runner_lib/core.py",
        ".github/scripts/gate_summary.py",
    } <= trip_planner_shipment_sources.keys()


def test_black_format_matches_pre_commit_gate(
    tmp_path: Path, trip_planner_shipment_sources: dict[str, Path]
) -> None:
    """Check Black on the sources the sync plan delivers at trip-planner's paths."""
    python = primary_runtime_python_with_black()
    if python is None:
        pytest.skip("Python 3.14+ with black required for primary-runtime black check")
    workspace = write_consumer_black_workspace(
        tmp_path, trip_planner_shipment_sources, requires_python=TRIP_PLANNER_REQUIRES_PYTHON
    )
    completed = run_consumer_black_check(workspace, python)
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_trip_planner_gate_evidence_passes_black(
    tmp_path: Path, trip_planner_shipment_sources: dict[str, Path]
) -> None:
    """Reproduce the consumer formatter check for trip-planner#2211."""
    python = primary_runtime_python_with_black()
    if python is None:
        pytest.skip("Python 3.14+ with black required for primary-runtime black check")
    target = "scripts/verifier/gate_deliberate_break_evidence.py"
    workspace = write_consumer_black_workspace(
        tmp_path,
        {target: trip_planner_shipment_sources[target]},
        requires_python=TRIP_PLANNER_REQUIRES_PYTHON,
    )
    completed = run_consumer_black_check(workspace, python)
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_trip_planner_gate_evidence_rejects_original_multi_except(
    tmp_path: Path, trip_planner_shipment_sources: dict[str, Path]
) -> None:
    """The original exception handler caused Black to reject the sync shipment."""
    python = primary_runtime_python_with_black()
    if python is None:
        pytest.skip("Python 3.14+ with black required for primary-runtime black check")

    def restore_original_handler(_destination: Path, text: str) -> str:
        return text.replace(
            "except ValueError:\n        parsed = raw",
            "except (json.JSONDecodeError, ValueError):\n        parsed = raw",
            1,
        )

    target = "scripts/verifier/gate_deliberate_break_evidence.py"
    workspace = write_consumer_black_workspace(
        tmp_path,
        {target: trip_planner_shipment_sources[target]},
        requires_python=TRIP_PLANNER_REQUIRES_PYTHON,
        mutate=restore_original_handler,
    )
    completed = run_consumer_black_check(workspace, python)
    output = completed.stdout + completed.stderr
    assert completed.returncode == 1, output
    assert any(
        line.startswith("would reformat ") and line.endswith(target) for line in output.splitlines()
    ), output


def test_parenthesized_except_fails_consumer_primary_runtime_black(
    tmp_path: Path, trip_planner_shipment_sources: dict[str, Path]
) -> None:
    """Deliberate-break guard: parenthesized multi-except fails consumer primary-runtime black."""
    python = primary_runtime_python_with_black()
    if python is None:
        pytest.skip("Python 3.14+ with black required for primary-runtime black check")

    def _revert_named_tuple(_destination: Path, text: str) -> str:
        return text.replace(
            "except _OSERROR_SUBPROCESS_TIMEOUT_ERRORS:",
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


def test_interop_self_check_parenthesized_except_fails_consumer_primary_runtime_black(
    tmp_path: Path, trip_planner_shipment_sources: dict[str, Path]
) -> None:
    """Deliberate-break guard for #5995: parenthesized except in interop_self_check fails Black."""
    python = primary_runtime_python_with_black()
    if python is None:
        pytest.skip("Python 3.14+ with black required for primary-runtime black check")

    target = "scripts/interop_self_check.py"
    source = trip_planner_shipment_sources[target]
    assert "except _COMPUTED_FACT_READ_ERRORS:" in source.read_text(encoding="utf-8")

    def _revert_named_tuple(_destination: Path, text: str) -> str:
        return text.replace(
            "except _COMPUTED_FACT_READ_ERRORS:",
            "except (OSError, UnicodeDecodeError, json.JSONDecodeError):",
        )

    workspace = write_consumer_black_workspace(
        tmp_path, {target: source}, mutate=_revert_named_tuple
    )
    completed = run_consumer_black_check(workspace, python)
    output = completed.stdout + completed.stderr
    assert completed.returncode == 1, output
    assert any(
        line.startswith("would reformat ") and line.endswith(target) for line in output.splitlines()
    ), output
