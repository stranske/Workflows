"""Issue #6719: reduction must count both missing lines and missing branches."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TARGET_MODULE = Path("scripts/gate_coverage_target_summary.py")
_REGRESSION_TEST = (
    "tests/scripts/test_gate_coverage_target_summary.py::"
    "test_recorded_pr6327_head_matches_advisory_panel_reduction"
)
_UNITS_PROPERTY = re.compile(
    r"(    @property\n    def missing_units\(self\) -> int:\n)"
    r"        return self\.missing_lines \+ self\.missing_branches\n",
    re.MULTILINE,
)


def _require_pytest() -> None:
    if shutil.which("python3") is None:
        pytest.skip("python3 is required for gate coverage deliberate-break tests")


def _run_regression(checkout: Path, phase: str) -> subprocess.CompletedProcess[str]:
    _require_pytest()
    command = [
        "python3",
        "-m",
        "pytest",
        _REGRESSION_TEST,
        "-m",
        "not slow",
        "-q",
    ]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        cwd=checkout,
        env={**os.environ, "PYTEST_ADDOPTS": "", "PYTHONPATH": str(checkout)},
        timeout=120,
    )
    print(f"\n{phase}\n$ PYTHONPATH={shlex.quote(str(checkout))} {shlex.join(command)}")
    print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="")
    print(f"Exit status: {result.returncode}")
    return result


def _build_scratch_checkout(dest: Path) -> Path:
    copy_dirs = {Path("scripts"), Path("tests/scripts")}

    def mirror(rel: Path) -> None:
        (dest / rel).mkdir(parents=True, exist_ok=True)
        for entry in sorted((_REPO_ROOT / rel).iterdir()):
            child = rel / entry.name
            if child in copy_dirs or any(child.is_relative_to(d) for d in copy_dirs):
                if entry.is_dir():
                    shutil.copytree(entry, dest / child, dirs_exist_ok=True)
                else:
                    shutil.copy2(entry, dest / child)
            elif entry.is_dir():
                mirror(child)
            else:
                (dest / child).symlink_to(entry)

    mirror(Path("."))
    return dest


@pytest.mark.xdist_group("issue-6719-gate-coverage-files")
def test_issue_6719_reduction_regression_passes_after_restoring_branch_units(
    tmp_path: Path,
) -> None:
    """Baseline pass, line-only missing_units fails PR #6327 reduction check, restore passes."""
    scratch_root = _build_scratch_checkout(tmp_path / "checkout")
    module_path = scratch_root / _TARGET_MODULE
    original = module_path.read_text(encoding="utf-8")
    broken, replacements = _UNITS_PROPERTY.subn(
        r"\1        return self.missing_lines\n",
        original,
    )
    assert replacements == 1, "Could not locate TargetCounts.missing_units"

    baseline = _run_regression(scratch_root, "Baseline")
    assert baseline.returncode == 0, baseline.stdout + baseline.stderr

    try:
        module_path.write_text(broken, encoding="utf-8")
        failed = _run_regression(scratch_root, "Deliberate line-only missing_units")
    finally:
        module_path.write_text(original, encoding="utf-8")
    assert failed.returncode == 1, failed.stdout + failed.stderr

    restored = _run_regression(scratch_root, "Restored branch+line missing_units")
    assert restored.returncode == 0, restored.stdout + restored.stderr


def test_issue_6719_named_reduction_regression_passes_on_head() -> None:
    """Keepalive deliberate-break metadata points at this pass-only surface."""
    result = _run_regression(_REPO_ROOT, "PR checkout")
    assert result.returncode == 0, result.stdout + result.stderr
