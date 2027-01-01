"""Shared helpers for consumer primary-runtime Black checks (Python 3.14+, no target-version)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

_BLACK_PYPROJECT_TEMPLATE = """\
[project]
requires-python = "{requires_python}"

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
_DEFAULT_REQUIRES_PYTHON = ">=3.14,<3.16"
CONSUMER_BLACK_PYPROJECT = _BLACK_PYPROJECT_TEMPLATE.format(
    requires_python=_DEFAULT_REQUIRES_PYTHON
)


def primary_runtime_python_with_black() -> Path | None:
    candidates: list[str] = []
    if sys.version_info >= (3, 14):
        candidates.append(sys.executable)
    for name in ("python3.15", "python3.14"):
        found = shutil.which(name)
        if found and found not in candidates:
            candidates.append(found)
    for candidate in candidates:
        probe = subprocess.run(
            [candidate, "-m", "black", "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
        if probe.returncode == 0:
            return Path(candidate)
    return None


def run_consumer_black_check(workspace: Path, python: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            str(python),
            "-m",
            "black",
            "--check",
            "--line-length",
            "100",
            "--exclude",
            r"(\.venv|\.workflows-lib|node_modules)",
            ".",
        ],
        cwd=workspace,
        capture_output=True,
        text=True,
        check=False,
    )


def write_consumer_black_workspace(
    tmp_path: Path,
    sources: Mapping[str, Path],
    *,
    requires_python: str = _DEFAULT_REQUIRES_PYTHON,
    mutate: Callable[[Path, str], str] | None = None,
) -> Path:
    workspace = tmp_path / "consumer"
    workspace.mkdir()
    (workspace / "pyproject.toml").write_text(
        _BLACK_PYPROJECT_TEMPLATE.format(requires_python=requires_python), encoding="utf-8"
    )
    for target, source in sources.items():
        destination = workspace / target
        destination.parent.mkdir(parents=True, exist_ok=True)
        text = source.read_text(encoding="utf-8")
        if mutate is not None:
            text = mutate(destination, text)
        destination.write_text(text, encoding="utf-8")
    return workspace
