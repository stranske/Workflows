"""Consumer-synced Python files must lint clean under the rules consumers actually select.

Consumer repos select the pep8-naming rules (`N`) in their own pyproject.toml; Workflows' own ruff
selection has no `N`, so a synced file that Workflows lints green can turn `lint-ruff` red on
`main` in every consumer after a sync (2026-10-16: scripts/langchain/pr_verifier.py N806 in seven
repos; 2026-12-09: 9 N816/N806 failures across 8 synced files in Manager-Mosaic#226). These tests
run the consumer selection, isolated from any local config, on synced Python files and templates.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from scripts.sync_manifest_compiler import compile_manifest

ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = ROOT / ".github" / "sync-manifest.yml"
# Consumers receive the root copy through the sync manifest (no template shadow since C1).
TEMPLATE = ROOT / "scripts" / "langchain" / "pr_verifier.py"
CONSUMER_SELECT = "E,F,I,N,W,UP,B,C4,SIM"
MANAGER_MOSAIC_FLAGGED_FILES = (
    "scripts/check_deliberate_break.py",
    "scripts/langchain/issue_pr_context.py",
    "scripts/langchain/progress_reviewer.py",
    "scripts/ledger_validate.py",
    "scripts/runner_lib/core.py",
    "scripts/sync_status_file_ignores.py",
    "scripts/sync_test_dependencies.py",
    "templates/consumer-repo/scripts/check_deliberate_break.py",
    "tools/llm_provider.py",
)


def _run_consumer_ruff(
    *paths: Path, target_version: str = "py312"
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--isolated",
            "--select",
            CONSUMER_SELECT,
            "--ignore",
            "E501",
            "--line-length",
            "100",
            "--target-version",
            target_version,
            *(str(path) for path in paths),
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )


def _synced_consumer_python_files() -> list[Path]:
    compiled = compile_manifest(MANIFEST_PATH)
    files: set[Path] = set()
    for entry in compiled.all_entries():
        source = ROOT / entry.resolved_source
        if entry.is_directory:
            for child in source.rglob("*.py"):
                if child.is_file():
                    files.add(child.resolve())
        elif source.is_file() and source.suffix == ".py":
            files.add(source.resolve())
    template_root = ROOT / "templates" / "consumer-repo"
    for child in template_root.rglob("*.py"):
        if child.is_file():
            files.add(child.resolve())
    return sorted(files)


def test_consumer_template_passes_the_consumer_ruff_selection() -> None:
    assert TEMPLATE.is_file(), TEMPLATE
    result = _run_consumer_ruff(TEMPLATE, target_version="py312")
    assert result.returncode == 0, result.stdout + result.stderr


def test_all_synced_consumer_python_files_pass_consumer_ruff_selection() -> None:
    """Every manifest-synced Python file and consumer template must pass consumer Ruff rules."""
    paths = _synced_consumer_python_files()
    relative = {path.relative_to(ROOT).as_posix() for path in paths}
    missing = sorted(set(MANAGER_MOSAIC_FLAGGED_FILES) - relative)
    assert not missing, f"consumer Ruff check missed synced/template files: {missing}"
    result = _run_consumer_ruff(*paths, target_version="py313")
    assert result.returncode == 0, result.stdout + result.stderr


def test_selftest_job_installs_the_consumer_lint_prerequisite():
    import yaml
    from scripts.sync_tool_versions import parse_env_file

    workflow = yaml.safe_load((ROOT / ".github/workflows/selftest-ci.yml").read_text())
    job = workflow["jobs"]["autofix-compatibility"]
    install = next(
        step["run"] for step in job["steps"] if step.get("name") == "Install dependencies"
    )
    assert "--requirement requirements.lock" in install
    pins = parse_env_file(ROOT / ".github/workflows/autofix-versions.env")
    assert f"ruff=={pins['RUFF_VERSION']}" in (ROOT / "requirements.lock").read_text()
