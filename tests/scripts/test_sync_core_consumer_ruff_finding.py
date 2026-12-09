"""Agent-verifiable sync-core clearance for Deliverable-Render#196 lint-ruff (#5811)."""

from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path

import pytest
from scripts import sync_core_consumer_ruff_finding as dr196_classifier

from tests.test_consumer_sync_ruff_naming import (
    CONSUMER_RUFF_PYPROJECT,
    DOC_LINEAGE_RUFF_NAMING_PATHS,
    REPO_ROOT,
)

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
    normalized = dr196_classifier.normalize_job_log(log_text)
    if expect_reported:
        assert dr196_classifier.DR196_CHECK_DELIBERATE_BREAK_N816 in normalized
        assert "check_deliberate_break.py" in normalized
    else:
        assert dr196_classifier.DR196_CHECK_DELIBERATE_BREAK_N816 not in normalized


@pytest.mark.parametrize(
    "reintroduce_mixedcase_alias",
    [False, True],
    ids=["cleared-for-sync-core", "emits-sync-core-finding"],
)
def test_deliverable_render_consumer_ruff_clears_sync_core_dr196_finding(
    tmp_path: Path, reintroduce_mixedcase_alias: bool
) -> None:
    """Local proxy for #5811 lint-ruff gate clearance and live sync-core classification.

    Mirror ``reusable-10-ci-python`` lint-ruff (``ruff check --output-format github
    --extend-exclude .workflows-lib .``) with consumer pyproject settings. Fixed
    shipment must not emit the verbatim sync-core fingerprint; reintroducing the
    mixedCase except-tuple alias must.
    """
    workspace = tmp_path / "deliverable-render"
    workspace.mkdir()
    (workspace / "pyproject.toml").write_text(CONSUMER_RUFF_PYPROJECT, encoding="utf-8")
    for rel_path in DOC_LINEAGE_RUFF_NAMING_PATHS:
        destination = workspace / rel_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        text = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
        if reintroduce_mixedcase_alias and rel_path == "scripts/check_deliberate_break.py":
            text = text.replace("_SUBPROCESS_IMPORT_OS_ERRORS", "_subpsubpImpoOSEr_ERRORS")
        destination.write_text(text, encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--output-format",
            "github",
            "--extend-exclude",
            ".workflows-lib",
            ".",
        ],
        cwd=workspace,
        capture_output=True,
        text=True,
        timeout=120,
    )
    combined = result.stdout + result.stderr

    if reintroduce_mixedcase_alias:
        assert result.returncode != 0, combined
        assert dr196_classifier.reports_dr196_check_deliberate_break_n816(combined), combined
        assert (
            dr196_classifier.DR196_CHECK_DELIBERATE_BREAK_N816
            in dr196_classifier.normalize_job_log(combined)
        )
    else:
        assert result.returncode == 0, combined
        assert not dr196_classifier.reports_dr196_check_deliberate_break_n816(combined), combined
        assert "_subpsubpImpoOSEr_ERRORS" not in combined


def test_sync_core_dr196_classifier_cli_stdin_clears_green(monkeypatch, capsys) -> None:
    """Agents can pipe downloaded Actions job logs through stdin ('-')."""
    monkeypatch.setattr(sys, "stdin", io.StringIO(_PINNED_GREEN_LINT_RUFF_LOG))
    assert dr196_classifier.main(["-"]) == 0
    assert "cleared:" in capsys.readouterr().out


def test_sync_core_dr196_classifier_cli_on_pinned_logs(tmp_path: Path) -> None:
    red = tmp_path / "lint-ruff-red.log"
    green = tmp_path / "lint-ruff-green.log"
    red.write_text(_PINNED_RED_LINT_RUFF_LOG, encoding="utf-8")
    green.write_text(_PINNED_GREEN_LINT_RUFF_LOG, encoding="utf-8")
    assert dr196_classifier.main([str(red)]) == 1
    assert dr196_classifier.main([str(green)]) == 0
