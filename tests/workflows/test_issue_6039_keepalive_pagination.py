"""Issue #6039: paginate PR files and issue comments for keepalive/conflict scans."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.workflows.node_tap import assert_named_node_test

# Deliberate-break rewrites keepalive_loop.js in the checkout; keep the module on one xdist worker.
pytestmark = [pytest.mark.serial, pytest.mark.xdist_group(name="issue_6039_keepalive")]

_RATE_LIMIT_NOTICE_TEST = "recent rate-limit notice is found after many comments"
_KEEPALIVE_LOOP_JS = Path(__file__).resolve().parents[2] / ".github/scripts/keepalive_loop.js"
_PAGINATED_COMMENT_SCAN = """\
    const listParams = {
      owner: context.repo.owner,
      repo: context.repo.repo,
      issue_number: prNumber,
      per_page: 100,
    };
    const comments =
      typeof github.paginate === 'function'
        ? await github.paginate(github.rest.issues.listComments, listParams)
        : (await github.rest.issues.listComments(listParams)).data || [];

    const now = Date.now();
    for (let i = comments.length - 1; i >= 0; i--) {
      const comment = comments[i];"""
_FIRST_PAGE_COMMENT_SCAN = """\
    const { data: comments } = await github.rest.issues.listComments({
      owner: context.repo.owner,
      repo: context.repo.repo,
      issue_number: prNumber,
      per_page: 20,
      sort: 'created',
      direction: 'desc',
    });

    const now = Date.now();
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


def test_issue_6039_deliberate_break_first_page_scan_misses_recent_notice() -> None:
    """Acceptance deliberate-break: single-page comment fetch misses comment 25."""
    _require_node()
    repo_root = Path(__file__).resolve().parents[2]
    test_file = repo_root / ".github/scripts/__tests__/keepalive-loop.test.js"
    source = _KEEPALIVE_LOOP_JS.read_text(encoding="utf-8")
    assert _PAGINATED_COMMENT_SCAN in source
    broken = source.replace(_PAGINATED_COMMENT_SCAN, _FIRST_PAGE_COMMENT_SCAN)
    command = [
        "node",
        "--test",
        "--test-reporter=tap",
        f"--test-name-pattern=^{re.escape(_RATE_LIMIT_NOTICE_TEST)}$",
        str(test_file),
    ]
    try:
        _KEEPALIVE_LOOP_JS.write_text(broken, encoding="utf-8")
        failed = subprocess.run(command, capture_output=True, text=True, cwd=repo_root)
        assert (
            failed.returncode != 0
        ), "pre-fix first-page scan should fail the named keepalive regression test"
    finally:
        _KEEPALIVE_LOOP_JS.write_text(source, encoding="utf-8")

    _run_named_test(test_file, _RATE_LIMIT_NOTICE_TEST)


def test_issue_6039_conflict_detector_lists_101_pr_files() -> None:
    test_name = "checkGitHubMergeability lists all changed files when a PR has 101 files"
    repo_root = Path(__file__).resolve().parents[2]
    test_file = repo_root / ".github/scripts/__tests__/conflict-detector.test.js"
    _run_named_test(test_file, test_name)
