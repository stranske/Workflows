"""Issue #6672 / #6432 AC2: line-level rate-limit log scan must not match script text."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.workflows.node_tap import assert_named_node_test

_REPO_ROOT = Path(__file__).resolve().parents[2]
_KEEPALIVE_LOOP_JS = Path(".github/scripts/keepalive_loop.js")
_NODE_TEST = Path(".github/scripts/__tests__/keepalive-loop.test.js")
_NAMED_TEST = "script text in a cancelled Gate log is not a rate limit"
_SCRATCH_COPY_DIRS = (
    Path(".github/scripts"),
    Path("templates/consumer-repo/.github/scripts"),
)
_SCAN_AFTER_SAMPLING = re.compile(
    r"(^function logContainsRateLimit\(data\) \{\n.*?^  const sample = [^\n]*;\n).*?^\}",
    re.MULTILINE | re.DOTALL,
)


def _require_node() -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js is required for keepalive rate-limit regression tests")


def _run_named_test(checkout: Path) -> subprocess.CompletedProcess[str]:
    _require_node()
    command = [
        "node",
        "--test",
        "--test-isolation=none",
        "--test-reporter=tap",
        f"--test-name-pattern=^{re.escape(_NAMED_TEST)}$",
        str(_NODE_TEST),
    ]
    return subprocess.run(command, capture_output=True, text=True, cwd=checkout)


@pytest.mark.xdist_group("issue-6672-keepalive-loop-files")
def test_issue_6672_named_gate_log_rate_limit_regression_passes_on_head() -> None:
    result = _run_named_test(_REPO_ROOT)
    assert_named_node_test(result, _NAMED_TEST)


def _build_scratch_checkout(dest: Path) -> Path:
    """Mirror the repo under ``dest``; only the script directories are real copies."""
    copy_dirs = set(_SCRATCH_COPY_DIRS)

    def mirror(rel: Path) -> None:
        (dest / rel).mkdir(parents=True, exist_ok=True)
        for entry in sorted((_REPO_ROOT / rel).iterdir()):
            child = rel / entry.name
            if child in copy_dirs:
                shutil.copytree(entry, dest / child)
            elif any(copy_dir.is_relative_to(child) for copy_dir in copy_dirs):
                mirror(child)
            else:
                (dest / child).symlink_to(entry)

    mirror(Path("."))
    return dest


@pytest.mark.xdist_group("issue-6672-keepalive-loop-files")
def test_issue_6672_named_test_passes_after_restoring_line_level_scan(tmp_path: Path) -> None:
    """Exercise the baseline, whole-log scan, and restored source in the same checkout."""
    _require_node()
    scratch_root = _build_scratch_checkout(tmp_path / "checkout")
    scratch_loop = scratch_root / _KEEPALIVE_LOOP_JS
    original = scratch_loop.read_bytes()
    broken, replacements = _SCAN_AFTER_SAMPLING.subn(
        r"\g<1>  return hasRateLimitSignal(sample);\n}",
        original.decode("utf-8"),
    )
    assert replacements == 1, "Could not locate the scan in logContainsRateLimit"
    assert_named_node_test(_run_named_test(scratch_root), _NAMED_TEST)

    try:
        scratch_loop.write_text(broken, encoding="utf-8")
        failed = _run_named_test(scratch_root)
    finally:
        scratch_loop.write_bytes(original)
    assert failed.returncode == 1, failed.stdout + failed.stderr
    assert re.search(
        rf"^not ok [0-9]+ - {re.escape(_NAMED_TEST)}$",
        failed.stdout,
        re.MULTILINE,
    ), (
        failed.stdout + failed.stderr
    )
    assert "true !== false" in failed.stdout + failed.stderr

    assert_named_node_test(_run_named_test(scratch_root), _NAMED_TEST)
