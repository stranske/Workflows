"""Subprocess instrumentation for tests.network_guard."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tests import network_guard

_REPO_ROOT = Path(__file__).resolve().parents[1]
_OUTSIDE_HOST = "1.1.1.1"
_OUTSIDE_PORT = 80


@pytest.fixture(autouse=True)
def _reset_guard_state() -> None:
    network_guard.uninstall()
    network_guard.install(active=True)
    yield
    network_guard.uninstall()


def test_guarded_module_mode_child_refuses_outside_connection() -> None:
    child_code = (
        "import socket\n"
        f"socket.create_connection(({_OUTSIDE_HOST!r}, {_OUTSIDE_PORT}), timeout=1)\n"
    )
    completed = network_guard.guarded_subprocess_run(
        subprocess.run,
        [sys.executable, "-m", "timeit", "-n", "0", child_code],
        env=dict(network_guard.apply_to_env()),
        capture_output=True,
        text=True,
    )
    assert completed.returncode != 0
    combined = completed.stdout + completed.stderr
    assert _OUTSIDE_HOST in combined
    assert "test network guard refused connection" in combined


def test_guarded_script_launch_preserves_sibling_imports() -> None:
    script = _REPO_ROOT / "scripts" / "check_gate_changed_tests_shallow.py"
    completed = network_guard.guarded_subprocess_run(
        subprocess.run,
        [sys.executable, str(script), "--help"],
        cwd=_REPO_ROOT,
        env=dict(network_guard.apply_to_env()),
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert "--pytest-markers" in completed.stdout


def test_guarded_child_skips_install_when_network_opted_out() -> None:
    network_guard.uninstall()
    completed = network_guard.guarded_subprocess_run(
        subprocess.run,
        [
            sys.executable,
            "-c",
            "import socket; print('_GuardedSocket' in repr(socket.socket))",
        ],
        env=dict(network_guard.apply_to_env()),
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "False"


def test_guarded_c_child_refuses_outside_connection() -> None:
    child_code = (
        "import socket\n"
        f"socket.create_connection(({_OUTSIDE_HOST!r}, {_OUTSIDE_PORT}), timeout=1)\n"
    )
    completed = network_guard.guarded_subprocess_run(
        subprocess.run,
        [sys.executable, "-c", child_code],
        env=dict(network_guard.apply_to_env()),
        capture_output=True,
        text=True,
    )
    assert completed.returncode != 0
    combined = completed.stdout + completed.stderr
    assert _OUTSIDE_HOST in combined
    assert "test network guard refused connection" in combined
