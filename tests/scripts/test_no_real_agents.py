"""The guard in conftest.py must stop every way the review scripts find an agent."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from scripts import repo_review_docs_drift_scan as drift_scan
from scripts import repo_review_round2_runner as round2


@pytest.mark.parametrize("model", ["gpt-6.3-astra", "any-other-model"])  # model-pin: not-a-pin
def test_codex_lookup_finds_the_stand_in_before_a_bundled_copy(
    agent_stand_ins: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, model: str
) -> None:
    bundled = tmp_path / "bundled-codex"
    bundled.write_text("#!/bin/sh\necho 'codex-cli 999.0.0'\n", encoding="utf-8")
    bundled.chmod(0o755)
    monkeypatch.setattr(round2, "_BUNDLED_CODEX", bundled)
    assert round2._review_codex_binary(model) == (str(agent_stand_ins / "codex"), "")


def test_claude_lookup_finds_the_stand_in(agent_stand_ins: Path) -> None:
    assert round2._resolve_claude_binary() == str(agent_stand_ins / "claude")
    assert drift_scan._resolve_claude_binary() == str(agent_stand_ins / "claude")


@pytest.mark.parametrize("name", ["codex", "claude"])
def test_starting_an_agent_is_refused_and_logged(agent_stand_ins: Path, name: str) -> None:
    result = subprocess.run([name, "-p", "do work"], capture_output=True, text=True)
    log = agent_stand_ins / "calls.log"
    calls = log.read_text(encoding="utf-8").splitlines()
    log.unlink()  # this call was deliberate, so the guard must not fail this test
    assert result.returncode == 97
    assert [Path(call).name for call in calls] == [name]


def test_guard_fails_a_test_that_starts_an_agent_and_hides_it(tmp_path: Path) -> None:
    shutil.copy(Path(__file__).with_name("conftest.py"), tmp_path / "conftest.py")
    (tmp_path / "test_child.py").write_text(
        "import subprocess\n\n\n"
        "def test_starts_codex():\n    subprocess.run(['codex', 'exec'], check=False)\n\n\n"
        "def test_starts_nothing():\n    pass\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir=.", "."],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert "this test tried to start a real agent: codex" in result.stdout
    assert "2 passed, 1 error" in result.stdout
