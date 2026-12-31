"""Subprocess instrumentation for tests.network_guard."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from tests import network_guard

_REPO_ROOT = Path(__file__).resolve().parents[1]
_OUTSIDE_HOST = "1.1.1.1"
_OUTSIDE_PORT = 80


@pytest.fixture(autouse=True)
def _reset_guard_state(request: pytest.FixtureRequest) -> None:
    if request.node.get_closest_marker("requires_network"):
        yield
        return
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


def _assert_child_leaves_guard_inactive() -> None:
    child_code = (
        "import os, socket\n"
        "assert os.environ.get('WORKFLOWS_TEST_NETWORK_GUARD') == '0', "
        "os.environ.get('WORKFLOWS_TEST_NETWORK_GUARD')\n"
        "sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)\n"
        "try:\n"
        "    if hasattr(sock, '_check'):\n"
        f"        sock._check(({_OUTSIDE_HOST!r}, {_OUTSIDE_PORT}))\n"
        "finally:\n"
        "    sock.close()\n"
        "print('guard-inactive')\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", child_code],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "guard-inactive" in completed.stdout


@pytest.mark.requires_network
def test_requires_network_child_python_leaves_guard_inactive() -> None:
    _assert_child_leaves_guard_inactive()


def test_uninstalled_guard_child_python_leaves_guard_inactive() -> None:
    network_guard.uninstall()
    _assert_child_leaves_guard_inactive()


def test_guarded_socket_blocks_connect_ex_and_allows_local() -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(OSError, match=_OUTSIDE_HOST):
            sock.connect_ex((_OUTSIDE_HOST, _OUTSIDE_PORT))
    finally:
        sock.close()

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        port = server.getsockname()[1]
        assert client.connect_ex(("127.0.0.1", port)) == 0
    finally:
        client.close()
        server.close()


def test_guarded_socket_blocks_sendto_and_allows_local() -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        with pytest.raises(OSError, match=_OUTSIDE_HOST):
            sock.sendto(b"ping", (_OUTSIDE_HOST, _OUTSIDE_PORT))
        with pytest.raises(OSError, match=_OUTSIDE_HOST):
            sock.sendto(b"ping", 0, (_OUTSIDE_HOST, _OUTSIDE_PORT))
    finally:
        sock.close()

    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        receiver.bind(("127.0.0.1", 0))
        port = receiver.getsockname()[1]
        assert sender.sendto(b"ping", ("127.0.0.1", port)) == 4
        data, _addr = receiver.recvfrom(16)
        assert data == b"ping"
    finally:
        sender.close()
        receiver.close()


@pytest.mark.parametrize("preimport", ["import ssl", ""], ids=["ssl-first", "guard-first"])
@pytest.mark.parametrize(
    "call",
    [
        f"tls.connect(({_OUTSIDE_HOST!r}, 443))",
        f"tls.connect_ex(({_OUTSIDE_HOST!r}, 443))",
        f"tls.sendto(b'ping', ({_OUTSIDE_HOST!r}, 443))",
    ],
    ids=["connect", "connect_ex", "sendto"],
)
def test_guard_covers_tls_sockets_in_either_import_order(preimport: str, call: str) -> None:
    # A plain interpreter controls the import order; -c children get the guard prepended,
    # so the guard is loaded here by path after the optional early ssl import.
    child_code = "\n".join(
        [
            preimport,
            "import importlib.util",
            f"spec = importlib.util.spec_from_file_location('guard', {network_guard.__file__!r})",
            "guard = importlib.util.module_from_spec(spec)",
            "spec.loader.exec_module(guard)",
            "guard.install()",
            "import socket, ssl",
            f"assert issubclass(ssl.SSLSocket, guard._GuardedSocket) is {not preimport}",
            "context = ssl.create_default_context()",
            "tls = context.wrap_socket(guard._ORIGINAL_SOCKET(), server_hostname='example.invalid')",
            "tls.settimeout(1)",
            call,
        ]
    )
    child = [sys.executable, "-c", child_code]
    env = {key: value for key, value in os.environ.items() if key != network_guard._GUARD_ENV}
    # Popen is wrapped for the whole session; its base class is the unwrapped one.
    original_popen = subprocess.Popen.__mro__[1]
    with original_popen(
        child, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    ) as proc:
        output, _ = proc.communicate(timeout=30)
    assert proc.returncode != 0
    assert "test network guard refused connection" in output, output


def test_guarded_path_command_and_relative_cwd_script(tmp_path: Path) -> None:
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "helper.py").write_text("VALUE = 'from-sibling'\n", encoding="utf-8")
    (sub / "child.py").write_text(
        "import helper, socket\n"
        "print(helper.VALUE)\n"
        f"socket.create_connection(({_OUTSIDE_HOST!r}, {_OUTSIDE_PORT}), timeout=1)\n",
        encoding="utf-8",
    )
    completed = subprocess.run(
        [Path(sys.executable), Path("sub/child.py")],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert completed.returncode != 0
    assert "from-sibling" in completed.stdout
    combined = completed.stdout + completed.stderr
    assert _OUTSIDE_HOST in combined
    assert "test network guard refused connection" in combined


def test_guarded_subprocess_handles_args_keyword() -> None:
    child_code = (
        "import socket\n"
        f"socket.create_connection(({_OUTSIDE_HOST!r}, {_OUTSIDE_PORT}), timeout=1)\n"
    )
    completed = network_guard.guarded_subprocess_run(
        subprocess.run,
        args=[sys.executable, "-c", child_code],
        capture_output=True,
        text=True,
    )
    assert completed.returncode != 0
    combined = completed.stdout + completed.stderr
    assert _OUTSIDE_HOST in combined
    assert "test network guard refused connection" in combined

    proc = network_guard.guarded_subprocess_popen(
        subprocess.Popen,
        args=[sys.executable, "-c", child_code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    stdout, stderr = proc.communicate(timeout=30)
    assert proc.returncode != 0
    assert _OUTSIDE_HOST in stdout + stderr
    assert "test network guard refused connection" in stdout + stderr


def test_rewrite_python_command_matches_versioned_python_executables() -> None:
    for exe in ("python", "python3", "/usr/bin/python3.14", "/opt/homebrew/bin/python3.15"):
        rewritten = network_guard._rewrite_python_command([exe, "-c", "print(1)"])
        assert rewritten[0] == exe
        assert "network_guard" in rewritten[2]
    assert network_guard._rewrite_python_command(["pytest", "-q"]) == ["pytest", "-q"]


def test_guarded_popen_preserves_original_command_on_completion_and_timeout() -> None:
    cmd = [sys.executable, "-c", "print('ok')"]
    completed = subprocess.run(cmd, capture_output=True, text=True, check=True)
    assert completed.args == cmd

    timeout_cmd = [sys.executable, "-c", "import time; time.sleep(5)"]
    with pytest.raises(subprocess.TimeoutExpired) as exc_info:
        subprocess.run(timeout_cmd, timeout=0.1, capture_output=True, text=True)
    assert exc_info.value.cmd == timeout_cmd


def test_guarded_socket_allows_af_unix_domain_sockets() -> None:
    """Issue #6465: Black multiprocessing AF_UNIX sockets must pass under the active guard."""
    assert network_guard._host_allowed("/tmp/pymp-abc/sock-123")
    assert network_guard._host_allowed(b"/tmp/pymp-abc/sock-123")
    assert network_guard._host_allowed("\0pymp-sock")
    assert network_guard._host_allowed(b"\0pymp-sock")
    assert not network_guard._host_allowed(_OUTSIDE_HOST)

    if not hasattr(socket, "AF_UNIX"):
        pytest.skip("AF_UNIX sockets are not supported on this platform")

    base_dir = "/tmp" if os.path.isdir("/tmp") else None
    with tempfile.TemporaryDirectory(prefix="ng-", dir=base_dir) as sock_dir:
        sock_path = os.path.join(sock_dir, "sock")
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            server.bind(sock_path)
            server.listen(4)

            for use_connect_ex in (False, True):
                client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                try:
                    if use_connect_ex:
                        assert client.connect_ex(sock_path) == 0
                    else:
                        client.connect(sock_path)
                    conn, _ = server.accept()
                    conn.close()
                finally:
                    client.close()

            child_code = (
                "import socket\n"
                f"s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)\n"
                "try:\n"
                f"    s.connect({sock_path!r})\n"
                "finally:\n"
                "    s.close()\n"
                "try:\n"
                f"    socket.create_connection(({_OUTSIDE_HOST!r}, {_OUTSIDE_PORT}), timeout=1)\n"
                "except OSError as exc:\n"
                "    assert 'test network guard refused connection' in str(exc), str(exc)\n"
                "    print('af-unix-ok-outside-blocked')\n"
                "else:\n"
                "    raise AssertionError('outside connection was not refused')\n"
            )
            completed = subprocess.run(
                [sys.executable, "-c", child_code],
                capture_output=True,
                text=True,
            )
            assert completed.returncode == 0, completed.stdout + completed.stderr
            assert "af-unix-ok-outside-blocked" in completed.stdout
            conn, _ = server.accept()
            conn.close()
        finally:
            server.close()
