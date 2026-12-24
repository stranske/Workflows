"""Issue #6130: quoted generated-block markers must not strip trailing tasks."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from tests.workflows.node_tap import assert_named_node_test

REPO = Path(__file__).resolve().parents[2]
BODY_JS = REPO / ".github/scripts/agents_pr_meta_update_body.js"
TEMPLATE_BODY_JS = REPO / "templates/consumer-repo/.github/scripts/agents_pr_meta_update_body.js"
NODE_TEST = REPO / ".github/scripts/__tests__/agents-pr-meta-update-body.test.js"
NAMED_TEST = "stripGeneratedBlocks keeps tasks after a quoted marker"
LEGACY_STRIP_TESTS = (
    "stripGeneratedBlocks removes nested, repeated and unterminated generated blocks",
    "stripGeneratedBlocks matches the outer end marker of same-marker nesting",
)
INDEXOF_PARENT = (
    "deaf705e2b0379ef44ef33118e85258c4d9047f8:.github/scripts/agents_pr_meta_update_body.js"
)

REQUIRED_MARKERS = (
    "auto-status-summary",
    "pr-preamble",
    "Updated WORKFLOW_OUTPUTS.md context",
)


def test_named_test_covers_inline_fenced_and_backtick_quotes_for_each_start_marker() -> None:
    source = NODE_TEST.read_text(encoding="utf-8")
    assert f"test('{NAMED_TEST}'" in source
    for marker in REQUIRED_MARKERS:
        assert marker in source
    assert "inlineBody" in source and "fencedBody" in source and "backtickBody" in source
    assert "for (const body of [inlineBody, fencedBody, backtickBody])" in source
    assert "real task" in source and "real criterion" in source
    assert re.search(r"assert\.match\(out,\s*/## Tasks", source)
    assert re.search(r"assert\.match\(out,\s*/## Acceptance Criteria", source)


def _run_named_node_test(name: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "node",
            "--test",
            "--test-reporter=tap",
            f"--test-name-pattern=^{re.escape(name)}$",
            str(NODE_TEST.relative_to(REPO)),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.xdist_group("issue-6130-script-files")
def test_named_node_test_passes_on_head() -> None:
    assert_named_node_test(_run_named_node_test(NAMED_TEST), NAMED_TEST)


@pytest.mark.xdist_group("issue-6130-script-files")
def test_legacy_strip_generated_blocks_regressions_still_pass() -> None:
    for name in LEGACY_STRIP_TESTS:
        assert_named_node_test(_run_named_node_test(name), name)


@pytest.mark.xdist_group("issue-6130-script-files")
def test_deliberate_break_indexof_search_fails_named_test() -> None:
    """Acceptance: plain indexOf marker search must fail the quoted-marker regression."""
    probe = subprocess.run(
        ["git", "cat-file", "-e", INDEXOF_PARENT],
        cwd=REPO,
        capture_output=True,
        check=False,
    )
    if probe.returncode != 0:
        pytest.skip(
            f"{INDEXOF_PARENT} is not reachable in this checkout (squashed or shallow history)"
        )
    head_body = BODY_JS.read_text(encoding="utf-8")
    head_template = TEMPLATE_BODY_JS.read_text(encoding="utf-8")
    indexof_body = subprocess.check_output(
        ["git", "show", INDEXOF_PARENT],
        cwd=REPO,
        text=True,
    )
    BODY_JS.write_text(indexof_body, encoding="utf-8")
    TEMPLATE_BODY_JS.write_text(indexof_body, encoding="utf-8")
    try:
        result = _run_named_node_test(NAMED_TEST)
        assert result.returncode != 0, result.stdout + result.stderr
    finally:
        BODY_JS.write_text(head_body, encoding="utf-8")
        TEMPLATE_BODY_JS.write_text(head_template, encoding="utf-8")

    assert_named_node_test(_run_named_node_test(NAMED_TEST), NAMED_TEST)
