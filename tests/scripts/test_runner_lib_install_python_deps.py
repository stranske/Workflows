"""scripts/runner_lib/install_python_deps.sh installs the project only when it declares one.

Every reusable-*-run.yml runner calls this one script (stranske/Workflows#6144). A pyproject.toml that
only carries tool config must not get `pip install -e .`: setuptools would build an anonymous
`UNKNOWN` package and leave `UNKNOWN.egg-info/` for the agent's `git add -A` to commit
(stranske/Orchestrator, 2026-08-24).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/runner_lib/install_python_deps.sh"


def _pip_calls(tmp_path: Path, files: dict[str, str]) -> list[str]:
    repo = tmp_path / "repo"
    shim = tmp_path / "bin"
    log = tmp_path / "pip.log"
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8")
    repo.mkdir(exist_ok=True)
    shim.mkdir()
    (shim / "python").write_text(f'#!/usr/bin/env bash\necho "$*" >> "{log}"\n', encoding="utf-8")
    (shim / "python").chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{shim}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_OUTPUT": str(tmp_path / "github_output"),
        "RUNNER_TEMP": str(tmp_path),
    }
    subprocess.run(["bash", str(SCRIPT)], cwd=repo, env=env, check=True, capture_output=True)
    return log.read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize(
    "files",
    [
        {"pyproject.toml": '[project]\nname = "demo"\n'},
        {"pyproject.toml": '[build-system]\nrequires = ["hatchling"]\n'},
        {"pyproject.toml": '[tool.poetry]\nname = "demo"\n'},
        {"setup.py": "from setuptools import setup\nsetup()\n"},
        {"setup.cfg": "[metadata]\nname = demo\n"},
    ],
    ids=["project", "build-system", "poetry", "setup.py", "setup.cfg"],
)
def test_declared_distribution_is_installed_editable(tmp_path: Path, files: dict[str, str]) -> None:
    assert "-m pip install -e .[dev]" in _pip_calls(tmp_path, files)


@pytest.mark.parametrize(
    "files",
    [
        {"pyproject.toml": "[tool.ruff]\nline-length = 100\n\n[tool.mypy]\nstrict = true\n"},
        {},
    ],
    ids=["tool-config-only", "no-project-files"],
)
def test_no_editable_install_without_a_distribution(tmp_path: Path, files: dict[str, str]) -> None:
    calls = _pip_calls(tmp_path, files)
    assert calls == ["-m pip install --upgrade pip"], calls


def test_requirement_files_install_in_order(tmp_path: Path) -> None:
    files = dict.fromkeys(
        (
            "requirements.txt",
            "requirements-dev.txt",
            "tools/requirements.txt",
            "scripts/requirements.txt",
        ),
        "requests\n",
    )
    assert _pip_calls(tmp_path, files) == [
        "-m pip install --upgrade pip",
        "-m pip install -r requirements.txt",
        "-m pip install -r requirements-dev.txt",
        "-m pip install -r tools/requirements.txt",
        "-m pip install -r scripts/requirements.txt",
    ]
