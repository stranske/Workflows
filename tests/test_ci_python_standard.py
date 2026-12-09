"""Consumer-runtime Black and Ruff gates for synced Workflows shipment paths."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest
from scripts.list_registered_consumer_repos import extract_repos
from scripts.scope_consumer_sync_plan import select_plan
from scripts.select_consumer_sync_phase import select_phase
from scripts.sync_manifest_compiler import CompiledManifest, compile_manifest

from tests.workflows.github_scripts.consumer_primary_runtime_black import (
    TRIP_PLANNER_BLACK_SHIPMENT_PATHS,
    primary_runtime_python_with_black,
    run_consumer_black_check,
    write_consumer_black_workspace,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = REPO_ROOT / ".github" / "sync-manifest.yml"
TRIP_PLANNER = "stranske/trip-planner"
MANAGER_MOSAIC = "stranske/Manager-Mosaic"

# Ruff config mirroring stranske/Manager-Mosaic pyproject.toml (enables pep8-naming "N").
MANAGER_MOSAIC_RUFF_PYPROJECT = """\
[tool.ruff]
target-version = "py313"
line-length = 100
src = ["src", "tests"]

[tool.ruff.lint]
select = [
    "E",
    "F",
    "I",
    "N",
    "W",
    "UP",
    "B",
    "C4",
    "SIM",
]
ignore = [
    "E501",
]

[tool.ruff.lint.isort]
known-first-party = ["manager_mosaic", "tools"]
"""

# Ruff N816/N806 failures from Manager-Mosaic PR #226, run 48218429905 job 148015607369.
MANAGER_MOSAIC_RUFF_NAMING_VIOLATIONS: tuple[tuple[str, str, str, str], ...] = (
    (
        "scripts/check_deliberate_break.py",
        "_SUBPROCESS_IMPORT_OS_ERRORS",
        "_subpsubpImpoOSEr_ERRORS",
        "N816",
    ),
    (
        "scripts/langchain/issue_pr_context.py",
        "_DECODE_VALUE_ERRORS",
        "_binaUnicUnicValu_ERRORS",
        "N816",
    ),
    (
        "scripts/langchain/progress_reviewer.py",
        "_JSON_VALIDATION_ERRORS",
        "_jsonVali_ERRORS",
        "N816",
    ),
    (
        "scripts/ledger_validate.py",
        "_SUBPROCESS_ERRORS",
        "_subpsubp_ERRORS",
        "N816",
    ),
    (
        "scripts/runner_lib/core.py",
        "_DECODE_JSON_ERRORS",
        "_binaUnicValujson_ERRORS",
        "N816",
    ),
    (
        "scripts/sync_status_file_ignores.py",
        "_BASE64_VALUE_ERRORS",
        "_binaValu_ERRORS",
        "N816",
    ),
    (
        "scripts/sync_test_dependencies.py",
        "_CONFIG_READ_ERRORS",
        "_confOSErUnic_ERRORS",
        "N816",
    ),
    (
        "scripts/sync_test_dependencies.py",
        "_invalid_pin_errors",
        "_InvaInvaValu_ERRORS",
        "N806",
    ),
    (
        "tools/llm_provider.py",
        "_JSON_VALUE_ERRORS",
        "_jsonValu_ERRORS",
        "N816",
    ),
)
MANAGER_MOSAIC_RUFF_NAMING_PATHS: tuple[str, ...] = tuple(
    dict.fromkeys(path for path, _, _, _ in MANAGER_MOSAIC_RUFF_NAMING_VIOLATIONS)
)


@pytest.fixture(scope="module")
def compiled_manifest() -> CompiledManifest:
    return compile_manifest(MANIFEST_PATH)


@pytest.fixture(scope="module")
def trip_planner_shipment_sources(compiled_manifest: CompiledManifest) -> dict[str, Path]:
    targets = (*TRIP_PLANNER_BLACK_SHIPMENT_PATHS, ".github/scripts/gate_summary.py")
    sources: dict[str, Path] = {}
    for entry in compiled_manifest.all_entries():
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
    assert {"scripts/check_docs_drift.py", ".github/scripts/gate_summary.py"} <= set(
        delivery["affected_paths"]
    )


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


def _ruff_command() -> list[str]:
    found = shutil.which("ruff")
    if found:
        return [found]
    return [sys.executable, "-m", "ruff"]


def _write_consumer_ruff_workspace(
    tmp_path: Path,
    sources: Mapping[str, Path],
    *,
    mutate: Callable[[str, str], str] | None = None,
) -> Path:
    workspace = tmp_path / "manager-mosaic"
    workspace.mkdir()
    (workspace / "pyproject.toml").write_text(MANAGER_MOSAIC_RUFF_PYPROJECT, encoding="utf-8")
    for target, source in sources.items():
        destination = workspace / target
        destination.parent.mkdir(parents=True, exist_ok=True)
        text = source.read_text(encoding="utf-8")
        if mutate is not None:
            text = mutate(target, text)
        destination.write_text(text, encoding="utf-8")
    return workspace


def _run_consumer_ruff_check(workspace: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            *_ruff_command(),
            "check",
            "--no-cache",
            "--output-format",
            "github",
            "--extend-exclude",
            ".workflows-lib",
            ".",
        ],
        cwd=workspace,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture(scope="module")
def manager_mosaic_python_shipment_sources(
    compiled_manifest: CompiledManifest,
) -> dict[str, Path]:
    sources: dict[str, Path] = {}
    for entry in compiled_manifest.all_entries():
        if entry.include_repos and MANAGER_MOSAIC not in entry.include_repos:
            continue
        if any(rule.repo == MANAGER_MOSAIC for rule in entry.skip_repos):
            continue
        if entry.sync_mode == "create_only" and MANAGER_MOSAIC not in entry.overwrite_repos:
            continue
        source = REPO_ROOT / entry.resolved_source
        if entry.is_directory:
            for child in sorted(source.rglob("*.py")):
                if child.is_file():
                    target = (Path(entry.target) / child.relative_to(source)).as_posix()
                    assert target not in sources, f"multiple shipment sources for {target}"
                    sources[target] = child
        elif source.is_file() and source.suffix == ".py":
            assert entry.target not in sources, f"multiple shipment sources for {entry.target}"
            sources[entry.target] = source
    missing = sorted(set(MANAGER_MOSAIC_RUFF_NAMING_PATHS) - sources.keys())
    assert not missing, f"sync plan cannot refresh these Manager-Mosaic paths: {missing}"
    return sources


def test_sync_plan_covers_manager_mosaic_ruff_naming_paths(
    compiled_manifest: CompiledManifest,
) -> None:
    """Maint 68 full sync plan covers all 8 Manager-Mosaic#226 flagged shipment paths."""
    plan, _ = select_plan(compiled_manifest.to_plan(), mode="full")
    workflow = REPO_ROOT / ".github" / "workflows" / "maint-68-sync-consumer-repos.yml"
    canary_config = REPO_ROOT / "config" / "consumer_sync_canaries.json"
    registered_repos = extract_repos(workflow, require_block=True)
    assert MANAGER_MOSAIC in registered_repos
    selection = select_phase(
        plan,
        phase="preview",
        registered_repos=registered_repos,
        canaries=json.loads(canary_config.read_text(encoding="utf-8"))["canaries"],
    )
    delivery = next(row for row in selection["prospective_diffs"] if row["repo"] == MANAGER_MOSAIC)
    assert delivery["desired_hash"] == plan["plan_id"]
    affected = [Path(path) for path in delivery["affected_paths"]]
    uncovered = [
        target
        for target in MANAGER_MOSAIC_RUFF_NAMING_PATHS
        if not any(Path(target) == path or Path(target).is_relative_to(path) for path in affected)
    ]
    assert not uncovered, f"Maint 68 plan does not cover Manager-Mosaic paths: {uncovered}"


def test_consumer_ruff_lint_passes_on_manager_mosaic_shipment_paths(
    tmp_path: Path, manager_mosaic_python_shipment_sources: dict[str, Path]
) -> None:
    """Consumer lint-ruff (including pep8-naming N) passes on all Manager-Mosaic Python shipments."""
    workspace = _write_consumer_ruff_workspace(tmp_path, manager_mosaic_python_shipment_sources)
    completed = _run_consumer_ruff_check(workspace)
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_mixed_case_except_tuples_fail_consumer_ruff_naming(
    tmp_path: Path, manager_mosaic_python_shipment_sources: dict[str, Path]
) -> None:
    """Deliberate-break guard: all 9 Manager-Mosaic#226 N816/N806 regressions fail Ruff."""

    def _reintroduce_naming_violations(target: str, text: str) -> str:
        updated = text
        for path, fixed_name, broken_name, _ in MANAGER_MOSAIC_RUFF_NAMING_VIOLATIONS:
            if path != target:
                continue
            assert fixed_name in updated, f"expected {fixed_name} in {target}"
            updated = updated.replace(fixed_name, broken_name)
        return updated

    subset = {
        path: manager_mosaic_python_shipment_sources[path]
        for path in MANAGER_MOSAIC_RUFF_NAMING_PATHS
    }
    workspace = _write_consumer_ruff_workspace(
        tmp_path, subset, mutate=_reintroduce_naming_violations
    )
    completed = _run_consumer_ruff_check(workspace)
    output = completed.stdout + completed.stderr
    assert completed.returncode == 1, output
    for path, _, broken_name, rule in MANAGER_MOSAIC_RUFF_NAMING_VIOLATIONS:
        assert any(
            path in line and rule in line and broken_name in line for line in output.splitlines()
        ), f"missing {rule} for {broken_name} in {path}:\n{output}"
