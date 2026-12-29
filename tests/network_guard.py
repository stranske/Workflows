"""Refuse non-local socket connections during pytest unless opted out."""

from __future__ import annotations

import errno
import ipaddress
import os
import socket
import sys
from collections.abc import MutableMapping, Sequence
from typing import Any

_GUARD_ENV = "WORKFLOWS_TEST_NETWORK_GUARD"
_ORIGINAL_SOCKET = socket.socket
_INSTALLED = False
_ACTIVE = True
_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
_GUARD_MODULE_PATH = os.path.join(_TESTS_DIR, "network_guard.py")


def _test_label() -> str:
    current = os.environ.get("PYTEST_CURRENT_TEST", "")
    if current:
        return current.split(" ", 1)[0]
    context = os.environ.get("WORKFLOWS_TEST_NETWORK_GUARD_CONTEXT", "")
    if context:
        return context
    return "unknown test"


def _host_allowed(host: object) -> bool:
    if host in (None, ""):
        return True
    if isinstance(host, bytes):
        host = host.decode("utf-8", "replace")
    text = str(host).strip()
    if text == "localhost":
        return True
    # AF_UNIX addresses are filesystem paths (or Linux abstract-namespace names).
    if text.startswith("/") or text.startswith("\0"):
        return True
    try:
        return ipaddress.ip_address(text).is_loopback
    except ValueError:
        return False


def _guard_enabled() -> bool:
    if not _ACTIVE:
        return False
    return os.environ.get(_GUARD_ENV, "1").strip().lower() not in {"0", "false", "no"}


class _GuardedSocket(_ORIGINAL_SOCKET):
    def connect(self, address: Any) -> None:
        if _guard_enabled():
            host = address[0] if isinstance(address, tuple) else address
            if not _host_allowed(host):
                raise OSError(
                    f"test network guard refused connection in {_test_label()}: host {host!r}"
                )
        return super().connect(address)

    def connect_ex(self, address: Any) -> int:
        if _guard_enabled():
            host = address[0] if isinstance(address, tuple) else address
            if not _host_allowed(host):
                return errno.ECONNREFUSED
        return super().connect_ex(address)


def install(*, active: bool = True) -> None:
    global _INSTALLED, _ACTIVE
    _ACTIVE = active
    if _INSTALLED:
        return
    socket.socket = _GuardedSocket  # type: ignore[misc,assignment]
    _INSTALLED = True
    os.environ[_GUARD_ENV] = "1" if active else "0"


def uninstall() -> None:
    global _INSTALLED, _ACTIVE
    socket.socket = _ORIGINAL_SOCKET  # type: ignore[misc,assignment]
    _INSTALLED = False
    _ACTIVE = False
    os.environ[_GUARD_ENV] = "0"


def apply_to_env(env: MutableMapping[str, str] | None = None) -> MutableMapping[str, str]:
    target = os.environ if env is None else env
    target[_GUARD_ENV] = "1" if _ACTIVE and _guard_enabled() else "0"
    return target


def _python_exe(path: str) -> bool:
    name = os.path.basename(path)
    return name in {"python", "python3", f"python{sys.version_info.major}"}


def _is_guard_import(command: str) -> bool:
    return "network_guard" in command and "install()" in command


def _guard_bootstrap_prefix() -> str:
    # Load by file path so we never prepend tests/ onto sys.path (tests/scripts shadows scripts).
    return (
        "import importlib.util; "
        f"_spec = importlib.util.spec_from_file_location('_workflows_network_guard', {_GUARD_MODULE_PATH!r}); "
        "_mod = importlib.util.module_from_spec(_spec); "
        "assert _spec.loader is not None; "
        "_spec.loader.exec_module(_mod); "
    )


def _prepend_guard_code(command: str) -> str:
    if _is_guard_import(command):
        return command
    return _guard_bootstrap_prefix() + command


def _rewrite_python_command(cmd: Sequence[str]) -> list[str]:
    if not cmd:
        return list(cmd)
    argv = list(cmd)
    if not _python_exe(str(argv[0])):
        return argv
    if len(argv) >= 3 and argv[1] == "-c":
        argv[2] = _prepend_guard_code(argv[2])
        return argv
    if len(argv) >= 3 and argv[1] == "-m":
        module = argv[2]
        extra = argv[3:]
        extra_literal = ", ".join(repr(part) for part in extra)
        argv_parts = [repr(module)]
        if extra_literal:
            argv_parts.append(extra_literal)
        code = _prepend_guard_code(
            f"import runpy, sys; sys.argv = [{', '.join(argv_parts)}]; "
            f"runpy.run_module({module!r}, run_name='__main__', alter_sys=True)"
        )
        return [argv[0], "-c", code]
    if len(argv) >= 2 and argv[1].endswith(".py"):
        script = argv[1]
        extra = argv[2:]
        argv_literal = ", ".join(repr(part) for part in [script, *extra])
        script_dir = os.path.dirname(os.path.abspath(script))
        code = _prepend_guard_code(
            f"import os, runpy, sys; "
            f"sys.path.insert(0, os.path.abspath({script_dir!r})); "
            f"sys.argv = [{argv_literal}]; "
            f"runpy.run_path(os.path.abspath({script!r}), run_name='__main__')"
        )
        return [argv[0], "-c", code]
    return argv


def guarded_subprocess_run(run, *args: Any, **kwargs: Any):
    cmd = args[0] if args else kwargs.get("args")
    if isinstance(cmd, (list, tuple)):
        kwargs["env"] = dict(apply_to_env(kwargs.get("env")))
        return run(_rewrite_python_command(cmd), *args[1:], **kwargs)
    return run(*args, **kwargs)


def guarded_subprocess_popen(popen, *args: Any, **kwargs: Any):
    cmd = args[0] if args else kwargs.get("args")
    if isinstance(cmd, (list, tuple)):
        kwargs["env"] = dict(apply_to_env(kwargs.get("env")))
        return popen(_rewrite_python_command(cmd), *args[1:], **kwargs)
    return popen(*args, **kwargs)


if os.environ.get(_GUARD_ENV, "").strip().lower() in {"1", "true", "yes"}:
    install()
