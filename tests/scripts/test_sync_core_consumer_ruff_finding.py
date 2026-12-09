"""Agent-verifiable sync-core clearance for Deliverable-Render#196 lint-ruff (#5811)."""

from __future__ import annotations

from pathlib import Path

import pytest
from scripts import sync_core_consumer_ruff_finding as dr196_classifier

_PINNED_RED_LINT_RUFF_LOG = """\
2026-12-09T09:12:04.1234567Z ##[group]Run set -euo pipefail
2026-12-09T09:12:04.1235000Z \x1b[36;1mruff check --output-format github --extend-exclude .workflows-lib .\x1b[0m
2026-12-09T09:12:04.1236000Z ##[endgroup]
2026-12-09T09:12:05.6543210Z ::error title=ruff (N816),file=scripts/check_deliberate_break.py,line=23,col=1,endLine=23,endColumn=25::scripts/check_deliberate_break.py:23:1: N816 Variable `_subpsubpImpoOSEr_ERRORS` in global scope should not be mixedCase
2026-12-09T09:12:05.7000000Z ##[error]Process completed with exit code 1.
"""

_PINNED_GREEN_LINT_RUFF_LOG = """\
2026-12-09T10:44:18.1234567Z ##[group]Run set -euo pipefail
2026-12-09T10:44:18.1235000Z \x1b[36;1mruff check --output-format github --extend-exclude .workflows-lib .\x1b[0m
2026-12-09T10:44:18.1236000Z ##[endgroup]
2026-12-09T10:44:19.9876543Z All checks passed!
"""


@pytest.mark.parametrize(
    ("log_text", "expect_reported"),
    [
        (
            (
                "::error title=ruff (N816),file=scripts/check_deliberate_break.py,line=23,col=1,"
                "endLine=23,endColumn=25::scripts/check_deliberate_break.py:23:1: "
                "N816 Variable `_subpsubpImpoOSEr_ERRORS` in global scope should not be mixedCase\n"
            ),
            True,
        ),
        (
            (
                "2026-12-09T09:12:05.6543210Z "
                "::error title=ruff (N816),file=scripts/check_deliberate_break.py,line=23,col=1,"
                "endLine=23,endColumn=25::scripts/check_deliberate_break.py:23:1: "
                "N816 Variable `_subpsubpImpoOSEr_ERRORS` in global scope should not be mixedCase\n"
            ),
            True,
        ),
        (
            (
                "2026-12-09T09:12:05.6543210Z "
                "::error title=ruff (N816),file=scripts/check_deliberate_break.py,line=23,col=1,"
                "endLine=23,endColumn=25::scripts/check_deliberate_break.py:23:1: "
                "N816 Variable `_subpsubpImpo\x1b[0mOSEr_ERRORS` in global scope should not be mixedCase\n"
            ),
            True,
        ),
        ("All checks passed!\n", False),
        (
            (
                "2026-12-09T10:44:19.9876543Z All checks passed!\n"
                "2026-12-09T10:44:18.1235000Z \x1b[36;1mruff check --output-format github\x1b[0m\n"
            ),
            False,
        ),
        (
            (
                "tools/llm_provider.py:10:1: N816 Variable `_jsonValu_ERRORS` in global scope "
                "should not be mixedCase\n"
            ),
            False,
        ),
    ],
    ids=[
        "sanitized-github-format",
        "gha-timestamp-prefixed",
        "ansi-interrupted-fingerprint",
        "clean-success",
        "gha-timestamp-prefixed-green",
        "unrelated-n816",
    ],
)
def test_sync_core_dr196_n816_classifier(log_text: str, expect_reported: bool) -> None:
    assert dr196_classifier.reports_dr196_check_deliberate_break_n816(log_text) is expect_reported


@pytest.mark.parametrize(
    ("log_text", "expect_reported"),
    [
        (_PINNED_RED_LINT_RUFF_LOG, True),
        (_PINNED_GREEN_LINT_RUFF_LOG, False),
    ],
    ids=["pinned-red-evidence", "pinned-green-regenerated-head"],
)
def test_sync_core_classifier_on_pinned_deliverable_render_logs(
    log_text: str, expect_reported: bool
) -> None:
    assert log_text.strip()
    assert "\x1b[" in log_text, "pinned excerpts must retain ANSI from live Actions logs"
    assert dr196_classifier.reports_dr196_check_deliberate_break_n816(log_text) is expect_reported


def test_sync_core_dr196_classifier_cli_on_pinned_logs(tmp_path: Path) -> None:
    red = tmp_path / "lint-ruff-red.log"
    green = tmp_path / "lint-ruff-green.log"
    red.write_text(_PINNED_RED_LINT_RUFF_LOG, encoding="utf-8")
    green.write_text(_PINNED_GREEN_LINT_RUFF_LOG, encoding="utf-8")
    assert dr196_classifier.main([str(red)]) == 1
    assert dr196_classifier.main([str(green)]) == 0
