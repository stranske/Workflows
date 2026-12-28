"""Shared helpers for consumer-layout mypy checks (reusable-10-ci-python gate)."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

CONSUMER_MYPY_PYPROJECT = """\
[tool.mypy]
explicit_package_bases = true
namespace_packages = true
"""

# trip-planner Python CI / python 3.14 surfaced mypy failures on this shipment.
TRIP_PLANNER_MYPY_SHIPMENT_PATHS: tuple[str, ...] = ("scripts/check_test_reversal.py",)


def run_consumer_mypy_check(workspace: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "mypy",
            "--config-file",
            "pyproject.toml",
            "--exclude",
            ".workflows-lib",
            "--no-incremental",
            ".",
        ],
        cwd=workspace,
        capture_output=True,
        text=True,
        check=False,
    )


def write_consumer_mypy_workspace(
    tmp_path: Path,
    sources: Mapping[str, Path],
    *,
    mutate: Callable[[Path, str], str] | None = None,
) -> Path:
    workspace = tmp_path / "consumer"
    workspace.mkdir()
    (workspace / "pyproject.toml").write_text(CONSUMER_MYPY_PYPROJECT, encoding="utf-8")
    for target, source in sources.items():
        destination = workspace / target
        destination.parent.mkdir(parents=True, exist_ok=True)
        text = source.read_text(encoding="utf-8")
        if mutate is not None:
            text = mutate(destination, text)
        destination.write_text(text, encoding="utf-8")
    return workspace
