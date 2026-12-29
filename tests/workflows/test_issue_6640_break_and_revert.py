"""Break-and-revert receipts for issue #6640 adversarial-review faults (#6354)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]

_MUSE_MODEL_BLOCK = """            if self.model:
                command += ["--model", self.model]
            try:
                response = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    cwd=scratch,
                    timeout=self.timeout,
                    check=False,
                    env=_clean_env(),
                )"""

_MUSE_MODEL_BREAK = """            # deliberate-break: muse --model propagation removed
            try:
                response = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    cwd=scratch,
                    timeout=self.timeout,
                    check=False,
                    env=_clean_env(),
                )"""

_CURSOR_MODEL_BLOCK = """        command = [self.cursor, "-p", "--output-format", "json", "--mode", "ask", "--trust"]
        if self.model:
            command += ["--model", self.model]
        key = os.environ.get("CURSOR_API_KEY", "")"""

_CURSOR_MODEL_BREAK = """        command = [self.cursor, "-p", "--output-format", "json", "--mode", "ask", "--trust"]
        # deliberate-break: cursor --model propagation removed
        key = os.environ.get("CURSOR_API_KEY", "")"""

_DIFF_INGEST_BLOCK = """    inputs = {"context": args.context.read_bytes()}
    if args.diff is not None:
        inputs["diff"] = args.diff.read_bytes()
    plan = build_resource_plan("""

_DIFF_INGEST_BREAK = """    inputs = {"context": args.context.read_bytes()}
    # deliberate-break: --diff ingestion removed
    plan = build_resource_plan("""


def _run_pytest_node(nodeid: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pytest", nodeid, "-m", "not slow", "-q"],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _break_and_revert(path: Path, *, intact: str, broken: str, nodeid: str) -> None:
    original = path.read_text(encoding="utf-8")
    if intact not in original:
        pytest.fail(f"expected production fragment missing from {path}")
    try:
        path.write_text(original.replace(intact, broken, 1), encoding="utf-8")
        broken_run = _run_pytest_node(nodeid)
        assert broken_run.returncode != 0, broken_run.stdout + broken_run.stderr
    finally:
        path.write_text(original, encoding="utf-8")
    restored_run = _run_pytest_node(nodeid)
    assert restored_run.returncode == 0, restored_run.stdout + restored_run.stderr


def test_issue_6640_muse_model_propagation_break_and_revert() -> None:
    _break_and_revert(
        _ROOT / "scripts/model_eval/run_judge_backend_screen.py",
        intact=_MUSE_MODEL_BLOCK,
        broken=_MUSE_MODEL_BREAK,
        nodeid=(
            "tests/scripts/model_eval/test_run_judge_backend_screen.py::"
            "test_muse_cli_honors_model_flag_and_ignores_malformed_event_lines"
        ),
    )


def test_issue_6640_cursor_model_propagation_break_and_revert() -> None:
    _break_and_revert(
        _ROOT / "scripts/model_eval/run_judge_backend_screen.py",
        intact=_CURSOR_MODEL_BLOCK,
        broken=_CURSOR_MODEL_BREAK,
        nodeid=(
            "tests/scripts/model_eval/test_run_judge_backend_screen.py::"
            "test_cursor_cli_honors_model_flag_and_reports_non_json_stdout"
        ),
    )


def test_issue_6640_verifier_diff_ingestion_break_and_revert() -> None:
    _break_and_revert(
        _ROOT / "tools/verifier_proof_resource_plan.py",
        intact=_DIFF_INGEST_BLOCK,
        broken=_DIFF_INGEST_BREAK,
        nodeid=(
            "tests/tools/test_verifier_proof_resource_plan.py::"
            "test_cli_includes_diff_input_when_provided"
        ),
    )
