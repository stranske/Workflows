"""Keep tests from starting real agents, and isolate the deliberate-break suite's child pytest."""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

# Answers --version so a program picks it over a copy bundled with a desktop app, and refuses
# everything else. The call is logged because a program may treat a failed agent as harmless.
AGENT_STAND_IN = """#!/bin/sh
if [ "$1" = --version ]; then
  echo "codex-cli 999.0.0"
  exit 0
fi
echo "$0" >> "{log}"
echo "A test tried to start a real agent. Give it a stand-in or replace the step." >&2
exit 97
"""


@pytest.fixture(scope="session")
def agent_stand_ins(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("agent-stand-ins")
    for name in ("codex", "claude"):
        command = folder / name
        command.write_text(AGENT_STAND_IN.format(log=folder / "calls.log"), encoding="utf-8")
        command.chmod(0o755)
    return folder


@pytest.fixture(autouse=True)
def no_real_agents(agent_stand_ins: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Fail a test that starts codex or claude without supplying its own stand-in."""
    monkeypatch.setenv("PATH", f"{agent_stand_ins}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("CLAUDE_CODE_EXECPATH", str(agent_stand_ins / "claude"))
    log = agent_stand_ins / "calls.log"
    log.unlink(missing_ok=True)
    yield
    if log.exists():
        started = sorted({Path(line).name for line in log.read_text().splitlines()})
        pytest.fail(f"this test tried to start a real agent: {', '.join(started)}")


@pytest.fixture(autouse=True)
def isolate_deliberate_break_worker_subprocesses(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    if request.node.path.name == "test_check_deliberate_break.py" and hasattr(
        request.config, "workerinput"
    ):
        # These child pytest runs use synthetic conftests. Leave the archived
        # serial comparison's plugin environment intact.
        monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
