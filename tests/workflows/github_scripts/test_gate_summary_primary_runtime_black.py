"""Black alignment for gate_summary on consumer primary Python runtimes."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.workflows.github_scripts.consumer_primary_runtime_black import (
    CONSUMER_BLACK_PYPROJECT,
    primary_runtime_python_with_black,
    run_consumer_black_check,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
GATE_SUMMARY = REPO_ROOT / ".github" / "scripts" / "gate_summary.py"
CONSUMER_GATE_SUMMARY = (
    REPO_ROOT / "templates" / "consumer-repo" / ".github" / "scripts" / "gate_summary.py"
)


def _write_consumer_black_workspace(tmp_path: Path, gate_source: str) -> Path:
    workspace = tmp_path / "consumer"
    workspace.mkdir()
    (workspace / "pyproject.toml").write_text(CONSUMER_BLACK_PYPROJECT, encoding="utf-8")
    (workspace / "gate_summary.py").write_text(gate_source, encoding="utf-8")
    return workspace


def test_gate_summary_uses_named_except_tuples_for_primary_runtime() -> None:
    """Multi-type except uses named tuples (3.13-safe, consumer-black-friendly)."""
    text = GATE_SUMMARY.read_text(encoding="utf-8")
    assert "except _EVENT_PAYLOAD_READ_ERRORS:" in text
    assert "except _SUMMARY_JOB_PATH_ERRORS:" in text
    assert "except OSError, json.JSONDecodeError:" not in text
    assert "except IndexError, ValueError:" not in text


def test_gate_summary_passes_consumer_primary_runtime_black(tmp_path: Path) -> None:
    """Consumer Python 3.15 black omits target-version; synced gate_summary must format cleanly."""
    python = primary_runtime_python_with_black()
    if python is None:
        pytest.skip("Python 3.14+ with black required for primary-runtime black check")
    workspace = _write_consumer_black_workspace(tmp_path, GATE_SUMMARY.read_text(encoding="utf-8"))
    completed = run_consumer_black_check(workspace, python)
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_gate_summary_parenthesized_except_fails_consumer_primary_runtime_black(
    tmp_path: Path,
) -> None:
    """Deliberate-break guard: inline parenthesized except tuples fail consumer primary-runtime black."""
    python = primary_runtime_python_with_black()
    if python is None:
        pytest.skip("Python 3.14+ with black required for primary-runtime black check")
    broken = (
        GATE_SUMMARY.read_text(encoding="utf-8")
        .replace(
            "except _EVENT_PAYLOAD_READ_ERRORS:",
            "except (OSError, json.JSONDecodeError):",
        )
        .replace("except _SUMMARY_JOB_PATH_ERRORS:", "except (IndexError, ValueError):")
    )
    workspace = _write_consumer_black_workspace(tmp_path, broken)
    completed = run_consumer_black_check(workspace, python)
    assert completed.returncode != 0
    assert "gate_summary.py" in completed.stdout + completed.stderr


def test_shared_and_consumer_gate_summary_are_in_sync() -> None:
    assert GATE_SUMMARY.read_bytes() == CONSUMER_GATE_SUMMARY.read_bytes()
