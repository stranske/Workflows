"""Consumer Ruff pep8-naming (N) regression gate for synced Workflows Python sources.

Tracks stranske/Workflows#5814 (stranske/Doc-Lineage#240, run 48218525195 job 148015936311):
consumer repos enable Ruff's ``N`` (pep8-naming) rule set, so synced Python files from
``.github/sync-manifest.yml`` must not define mixedCase global constants (N816) or
non-lowercase local variables inside functions (N806).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from scripts.sync_manifest_compiler import CompiledManifest, compile_manifest

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = REPO_ROOT / ".github" / "sync-manifest.yml"

# Paths that failed `python ci / lint-ruff` on stranske/Doc-Lineage#240
# (run 48218525195, job 148015936311) with Ruff N816 / N806 diagnostics.
DOC_LINEAGE_RUFF_NAMING_PATHS: tuple[str, ...] = (
    "scripts/check_deliberate_break.py",
    "scripts/langchain/issue_pr_context.py",
    "scripts/langchain/progress_reviewer.py",
    "scripts/ledger_validate.py",
    "scripts/runner_lib/core.py",
    "scripts/sync_status_file_ignores.py",
    "scripts/sync_test_dependencies.py",
    "tools/llm_provider.py",
)

CONSUMER_RUFF_PYPROJECT = """\
[tool.ruff]
target-version = "py313"
line-length = 100
src = ["src", "tests"]

[tool.ruff.lint]
select = ["E", "F", "I", "N", "W", "UP", "B", "C4", "SIM"]
ignore = ["E501"]

[tool.ruff.lint.isort]
known-first-party = ["doc_lineage", "tools"]
"""


def _ruff_check(
    paths: list[Path], *, select: str | None = None, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, "-m", "ruff", "check"]
    if select is not None:
        cmd.extend(["--isolated", "--select", select])
    cmd.extend(str(path) for path in paths)
    return subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _all_synced_python_sources(manifest: CompiledManifest) -> list[Path]:
    sources: set[Path] = {
        REPO_ROOT / "templates" / "consumer-repo" / "scripts" / "check_deliberate_break.py"
    }
    for entry in manifest.all_entries():
        source = REPO_ROOT / entry.resolved_source
        if source.is_dir():
            sources.update(source.rglob("*.py"))
        elif source.suffix == ".py" and source.is_file():
            sources.add(source)
    return sorted(sources)


@pytest.fixture(scope="module")
def synced_python_sources() -> list[Path]:
    manifest = compile_manifest(MANIFEST_PATH)
    return _all_synced_python_sources(manifest)


def test_synced_python_sources_pass_consumer_ruff_pep8_naming(
    synced_python_sources: list[Path],
) -> None:
    """Every Python file delivered by sync-manifest must pass Ruff pep8-naming (N)."""
    relative = {path.relative_to(REPO_ROOT).as_posix() for path in synced_python_sources}
    missing = sorted(set(DOC_LINEAGE_RUFF_NAMING_PATHS) - relative)
    assert not missing, f"Reported Doc-Lineage paths missing from sync-manifest sources: {missing}"

    result = _ruff_check(synced_python_sources, select="N")
    assert result.returncode == 0, result.stdout + result.stderr


def test_doc_lineage_reported_paths_pass_consumer_ruff_config(tmp_path: Path) -> None:
    """Verify the 8 reported paths pass Doc-Lineage's consumer Ruff configuration."""
    workspace = tmp_path / "doc-lineage"
    workspace.mkdir()
    (workspace / "pyproject.toml").write_text(CONSUMER_RUFF_PYPROJECT, encoding="utf-8")
    for rel_path in DOC_LINEAGE_RUFF_NAMING_PATHS:
        destination = workspace / rel_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text((REPO_ROOT / rel_path).read_text(encoding="utf-8"), encoding="utf-8")

    result = _ruff_check([Path(".")], cwd=workspace)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("rel_path", "fixed_name", "broken_name", "expected_code"),
    [
        (
            "scripts/check_deliberate_break.py",
            "_SUBPROCESS_IMPORT_OS_ERRORS",
            "_subpsubpImpoOSEr_ERRORS",
            "N816",
        ),
        (
            "scripts/sync_test_dependencies.py",
            "requirement_parse_errors",
            "_InvaInvaValu_ERRORS",
            "N806",
        ),
        (
            "tools/llm_provider.py",
            "_JSON_VALUE_ERRORS",
            "_jsonValu_ERRORS",
            "N816",
        ),
    ],
    ids=["global-n816-deliberate-break", "local-n806-sync-deps", "global-n816-llm-provider"],
)
def test_reintroducing_mixed_case_error_tuples_fails_ruff_naming(
    tmp_path: Path,
    rel_path: str,
    fixed_name: str,
    broken_name: str,
    expected_code: str,
) -> None:
    """Deliberate-break guard: re-introducing mixedCase error tuples fails N816/N806."""
    source = REPO_ROOT / rel_path
    original = source.read_text(encoding="utf-8")
    assert fixed_name in original, f"Expected fixed identifier {fixed_name} in {rel_path}"

    mutant = tmp_path / source.name
    mutant.write_text(original.replace(fixed_name, broken_name), encoding="utf-8")

    failed = _ruff_check([mutant], select="N")
    assert failed.returncode != 0, failed.stdout + failed.stderr
    assert expected_code in failed.stdout
    assert broken_name in failed.stdout

    restored = _ruff_check([source], select="N")
    assert restored.returncode == 0, restored.stdout + restored.stderr
