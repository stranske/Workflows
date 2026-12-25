"""Issue #6039: paginate PR files and issue comments for keepalive/conflict scans."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from tests.workflows.node_tap import assert_named_node_test

_RATE_LIMIT_NOTICE_TEST = "recent rate-limit notice is found after many comments"
_REPO_ROOT = Path(__file__).resolve().parents[2]
_KEEPALIVE_LOOP_JS = _REPO_ROOT / ".github/scripts/keepalive_loop.js"
# Directories the deliberate-break run copies; everything else is symlinked read-only.
_SCRATCH_COPY_DIRS = (
    Path(".github/scripts"),
    Path("templates/consumer-repo/.github/scripts"),
)
_PAGINATED_COMMENT_SCAN = """\
    const now = Date.now();
    const listParams = {
      owner: context.repo.owner,
      repo: context.repo.repo,
      issue_number: prNumber,
      per_page: 100,
      since: new Date(now - RATE_LIMIT_NOTIFICATION_COOLDOWN_MS).toISOString(),
    };
    const comments =
      typeof github.paginate === 'function'
        ? await github.paginate(github.rest.issues.listComments, listParams)
        : (await github.rest.issues.listComments(listParams)).data || [];

    for (let i = comments.length - 1; i >= 0; i--) {
      const comment = comments[i];"""
_FIRST_PAGE_COMMENT_SCAN = """\
    const now = Date.now();
    const { data: comments } = await github.rest.issues.listComments({
      owner: context.repo.owner,
      repo: context.repo.repo,
      issue_number: prNumber,
      per_page: 20,
      sort: 'created',
      direction: 'desc',
    });

    for (const comment of comments) {"""


def _require_node() -> None:
    if shutil.which("node") is None:
        import pytest

        pytest.skip("Node.js is required for keepalive pagination regression tests")


def _run_named_test(test_file: Path, test_name: str) -> None:
    _require_node()
    repo_root = Path(__file__).resolve().parents[2]
    command = [
        "node",
        "--test",
        "--test-reporter=tap",
        f"--test-name-pattern=^{re.escape(test_name)}$",
        str(test_file),
    ]
    result = subprocess.run(command, capture_output=True, text=True, cwd=repo_root)
    assert_named_node_test(result, test_name)


def test_issue_6039_rate_limit_notice_found_after_many_comments() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    test_file = repo_root / ".github/scripts/__tests__/keepalive-loop.test.js"
    _run_named_test(test_file, _RATE_LIMIT_NOTICE_TEST)


def _build_scratch_checkout(dest: Path) -> Path:
    """Mirror the repo under ``dest``; only the script directories are real copies.

    The deliberate-break run edits keepalive_loop.js inside this scratch tree, so the
    checked-in file (and the template copy other tests hash) is never written.
    """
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


def _run_first_page_scan_break(scratch_root: Path) -> subprocess.CompletedProcess[str]:
    """Run the named regression test against a first-page-only comment scan."""
    scratch_loop = scratch_root / ".github/scripts/keepalive_loop.js"
    source = scratch_loop.read_text(encoding="utf-8")
    assert _PAGINATED_COMMENT_SCAN in source
    scratch_loop.write_text(
        source.replace(_PAGINATED_COMMENT_SCAN, _FIRST_PAGE_COMMENT_SCAN), encoding="utf-8"
    )
    command = [
        "node",
        "--test",
        "--test-reporter=tap",
        f"--test-name-pattern=^{re.escape(_RATE_LIMIT_NOTICE_TEST)}$",
        str(scratch_root / ".github/scripts/__tests__/keepalive-loop.test.js"),
    ]
    return subprocess.run(command, capture_output=True, text=True, cwd=scratch_root)


def test_issue_6039_deliberate_break_first_page_scan_misses_recent_notice(tmp_path: Path) -> None:
    """Acceptance deliberate-break: single-page comment fetch misses comment 25."""
    _require_node()
    scratch_root = _build_scratch_checkout(tmp_path / "checkout")
    failed = _run_first_page_scan_break(scratch_root)
    assert failed.returncode != 0, "pre-fix first-page scan should fail the named keepalive regression test"  # fmt: skip

    test_file = _REPO_ROOT / ".github/scripts/__tests__/keepalive-loop.test.js"
    _run_named_test(test_file, _RATE_LIMIT_NOTICE_TEST)


def test_issue_6233_deliberate_break_never_writes_the_checked_in_scripts(tmp_path: Path) -> None:
    """Concurrent xdist readers hash/import the checked-in loop scripts; never rewrite them."""
    _require_node()
    watched = (
        _KEEPALIVE_LOOP_JS,
        _REPO_ROOT / "templates/consumer-repo/.github/scripts/keepalive_loop.js",
    )
    before = [(path.read_bytes(), path.stat().st_mtime_ns) for path in watched]

    scratch_root = _build_scratch_checkout(tmp_path / "checkout")
    failed = _run_first_page_scan_break(scratch_root)

    assert failed.returncode != 0
    assert (scratch_root / ".github/scripts/keepalive_loop.js").read_text(
        encoding="utf-8"
    ) != _KEEPALIVE_LOOP_JS.read_text(encoding="utf-8")
    assert [(path.read_bytes(), path.stat().st_mtime_ns) for path in watched] == before


def test_issue_6039_conflict_detector_lists_101_pr_files() -> None:
    test_name = "checkGitHubMergeability lists all changed files when a PR has 101 files"
    repo_root = Path(__file__).resolve().parents[2]
    test_file = repo_root / ".github/scripts/__tests__/conflict-detector.test.js"
    _run_named_test(test_file, test_name)
