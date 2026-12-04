"""Black alignment for gate_summary on consumer primary Python runtimes."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
GATE_SUMMARY = REPO_ROOT / ".github" / "scripts" / "gate_summary.py"
CONSUMER_GATE_SUMMARY = (
    REPO_ROOT / "templates" / "consumer-repo" / ".github" / "scripts" / "gate_summary.py"
)

CONSUMER_BLACK_PYPROJECT = """\
[project]
requires-python = ">=3.15,<3.16"

[tool.black]
line-length = 100
extend-exclude = '''
(
  /\\.venv/
| /\\.workflows-lib/
| /node_modules/
)
'''
"""


def _primary_runtime_python_with_black() -> Path | None:
    for name in ("python3.15", "python3.14"):
        found = shutil.which(name)
        if not found:
            continue
        probe = subprocess.run(
            [found, "-m", "black", "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
        if probe.returncode == 0:
            return Path(found)
    return None


def _run_consumer_black_check(workspace: Path, python: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            str(python),
            "-m",
            "black",
            "--check",
            "--line-length",
            "100",
            "--exclude",
            r"(\.workflows-lib|node_modules)",
            ".",
        ],
        cwd=workspace,
        capture_output=True,
        text=True,
        check=False,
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
    python = _primary_runtime_python_with_black()
    if python is None:
        pytest.skip("Python 3.14+ with black required for primary-runtime black check")
    workspace = _write_consumer_black_workspace(tmp_path, GATE_SUMMARY.read_text(encoding="utf-8"))
    completed = _run_consumer_black_check(workspace, python)
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_gate_summary_parenthesized_except_fails_consumer_primary_runtime_black(
    tmp_path: Path,
) -> None:
    """Deliberate-break guard: inline parenthesized except tuples fail consumer primary-runtime black."""
    python = _primary_runtime_python_with_black()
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
    completed = _run_consumer_black_check(workspace, python)
    assert completed.returncode != 0
    assert "gate_summary.py" in completed.stdout + completed.stderr


def test_shared_and_consumer_gate_summary_are_in_sync() -> None:
    assert GATE_SUMMARY.read_bytes() == CONSUMER_GATE_SUMMARY.read_bytes()
