"""Gate contract: default pytest runs refuse outside network connections."""

from __future__ import annotations

import os
import socket
import subprocess
import sys

import pytest

import tests.network_guard as _network_guard  # noqa: F401 — exercised under coverage

_OUTSIDE_HOST = "1.1.1.1"
_OUTSIDE_PORT = 80


def test_outside_connection_is_refused() -> None:
    with pytest.raises(OSError, match=_OUTSIDE_HOST):
        socket.create_connection((_OUTSIDE_HOST, _OUTSIDE_PORT), timeout=1)

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        assert probe.connect_ex((_OUTSIDE_HOST, _OUTSIDE_PORT)) != 0
    finally:
        probe.close()

    child_code = (
        "import socket\n"
        f"socket.create_connection(({_OUTSIDE_HOST!r}, {_OUTSIDE_PORT}), timeout=1)\n"
    )
    env = dict(os.environ)
    completed = subprocess.run(
        [sys.executable, "-c", child_code],
        env=env,
        capture_output=True,
        text=True,
    )
    assert completed.returncode != 0
    combined = completed.stdout + completed.stderr
    assert _OUTSIDE_HOST in combined
    assert "test network guard refused connection" in combined


def test_local_connection_works() -> None:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    try:
        port = server.getsockname()[1]
        client = socket.create_connection(("127.0.0.1", port), timeout=1)
        client.close()
    finally:
        server.close()
