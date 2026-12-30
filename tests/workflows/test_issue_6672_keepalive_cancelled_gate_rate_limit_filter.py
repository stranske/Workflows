"""Issue #6672 / #6432 AC2: line-level rate-limit log scan must not match script text."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.workflows.node_tap import assert_named_node_test

_REPO_ROOT = Path(__file__).resolve().parents[2]
_KEEPALIVE_LOOP_JS = _REPO_ROOT / ".github/scripts/keepalive_loop.js"
_NODE_TEST = _REPO_ROOT / ".github/scripts/__tests__/keepalive-loop.test.js"
_NAMED_TEST = "script text in a cancelled Gate log is not a rate limit"
_SCRATCH_COPY_DIRS = (
    Path(".github/scripts"),
    Path("templates/consumer-repo/.github/scripts"),
)
_LINE_LEVEL_SCAN = """\
  const lines = sample.split('\\n');
  // Pattern to identify error lines: ##[error] or HTTP 403/429 or status 403/429 or plain-text Error:
  const errorIndicatorPattern = /##\\[error\\]|HTTP(?:\\/\\d(?:\\.\\d)?)?\\s*[:=]?\\s*(?:403|429)\\b|status\\s*[:=]?\\s*(?:403|429)\\b|\\bError:/i;

  for (const line of lines) {
    const normalisedLine = normalise(line);
    if (errorIndicatorPattern.test(normalisedLine) && hasRateLimitSignal(normalisedLine)) {
      return true;
    }
  }
  return false;"""
_NAIVE_WHOLE_LOG_SCAN = "  return hasRateLimitSignal(sample);"


def _require_node() -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js is required for keepalive rate-limit regression tests")


def _run_named_test(test_file: Path, test_name: str) -> subprocess.CompletedProcess[str]:
    _require_node()
    command = [
        "node",
        "--test",
        "--test-reporter=tap",
        f"--test-name-pattern=^{re.escape(test_name)}$",
        str(test_file),
    ]
    return subprocess.run(command, capture_output=True, text=True, cwd=_REPO_ROOT)


@pytest.mark.xdist_group("issue-6672-keepalive-loop-files")
def test_issue_6672_named_gate_log_rate_limit_regression_passes_on_head() -> None:
    result = _run_named_test(_NODE_TEST, _NAMED_TEST)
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


def _run_naive_whole_log_scan_break(scratch_root: Path) -> subprocess.CompletedProcess[str]:
    """Revert logContainsRateLimit to whole-log hasRateLimitSignal(sample) (pre-#6568)."""
    scratch_loop = scratch_root / ".github/scripts/keepalive_loop.js"
    source = scratch_loop.read_text(encoding="utf-8")
    assert _LINE_LEVEL_SCAN in source
    scratch_loop.write_text(
        source.replace(_LINE_LEVEL_SCAN, _NAIVE_WHOLE_LOG_SCAN),
        encoding="utf-8",
    )
    command = [
        "node",
        "--test",
        "--test-reporter=tap",
        f"--test-name-pattern=^{re.escape(_NAMED_TEST)}$",
        str(scratch_root / ".github/scripts/__tests__/keepalive-loop.test.js"),
    ]
    return subprocess.run(command, capture_output=True, text=True, cwd=scratch_root)


@pytest.mark.xdist_group("issue-6672-keepalive-loop-files")
def test_issue_6672_deliberate_break_naive_scan_fails_named_test(tmp_path: Path) -> None:
    """Acceptance deliberate-break: whole-log scan treats script mentions as rate limits."""
    _require_node()
    watched = (
        _KEEPALIVE_LOOP_JS,
        _REPO_ROOT / "templates/consumer-repo/.github/scripts/keepalive_loop.js",
    )
    original_mtimes = [path.stat().st_mtime_ns for path in watched]

    scratch_root = _build_scratch_checkout(tmp_path / "checkout")
    failed = _run_naive_whole_log_scan_break(scratch_root)
    assert [path.stat().st_mtime_ns for path in watched] == original_mtimes
    assert failed.returncode == 1, failed.stdout + failed.stderr
    assert re.search(
        rf"^not ok [0-9]+ - {re.escape(_NAMED_TEST)}$",
        failed.stdout,
        re.MULTILINE,
    ), (
        failed.stdout + failed.stderr
    )
    assert "true !== false" in failed.stdout + failed.stderr

    assert_named_node_test(_run_named_test(_NODE_TEST, _NAMED_TEST), _NAMED_TEST)
