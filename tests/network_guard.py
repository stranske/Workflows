"""Refuse non-local socket connections during pytest unless opted out."""

from __future__ import annotations

import functools
import ipaddress
import os
import re
import socket
import sys
from collections.abc import Mapping, MutableMapping, Sequence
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


def _check_address(address: Any) -> None:
    if _guard_enabled():
        host = address[0] if isinstance(address, tuple) and address else address
        if not _host_allowed(host):
            raise OSError(
                f"test network guard refused connection in {_test_label()}: host {host!r}"
            )


class _GuardedSocket(_ORIGINAL_SOCKET):
    def _check(self, address: Any) -> None:
        _check_address(address)

    def connect(self, address: Any) -> None:
        self._check(address)
        return super().connect(address)

    def connect_ex(self, address: Any) -> int:
        self._check(address)
        return super().connect_ex(address)

    def sendto(self, data: Any, *args: Any) -> int:
        if args:
            self._check(args[-1])
        return super().sendto(data, *args)


def _guard_preimported_tls_socket() -> None:
    """Guard ssl.SSLSocket when ssl was imported first, so it extends the original socket."""
    tls_socket = getattr(sys.modules.get("ssl"), "SSLSocket", None)
    if (
        tls_socket is None
        or issubclass(tls_socket, _GuardedSocket)
        or "_network_guard_wrapped" in tls_socket.__dict__
    ):
        return

    def wrap(original: Any) -> Any:
        @functools.wraps(original)
        def guarded(self: Any, *args: Any, **kwargs: Any) -> Any:
            address = kwargs.get("addr", args[-1] if args else None)
            _check_address(address)
            return original(self, *args, **kwargs)

        return guarded

    for name in ("connect", "connect_ex", "sendto"):
        setattr(tls_socket, name, wrap(getattr(tls_socket, name)))
    tls_socket._network_guard_wrapped = True


def install(*, active: bool = True) -> None:
    global _INSTALLED, _ACTIVE
    _ACTIVE = active
    os.environ[_GUARD_ENV] = "1" if active else "0"
    # The wrappers stay in place after uninstall(); they do nothing while the guard is off.
    _guard_preimported_tls_socket()
    if _INSTALLED:
        return
    socket.socket = _GuardedSocket  # type: ignore[misc,assignment]
    _INSTALLED = True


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


_PYTHON_EXE_RE = re.compile(r"python(?:\d+(?:\.\d+)*)?(?:\.exe)?$", re.IGNORECASE)


def _python_exe(path: str) -> bool:
    return bool(_PYTHON_EXE_RE.fullmatch(os.path.basename(path)))


def _is_guard_import(command: str) -> bool:
    return "network_guard" in command and "install(" in command


def _guard_bootstrap_prefix() -> str:
    # Load by file path so we never prepend tests/ onto sys.path (tests/scripts shadows scripts).
    return (
        "import importlib.util, os; "
        f"_spec = importlib.util.spec_from_file_location('_workflows_network_guard', {_GUARD_MODULE_PATH!r}); "
        "_mod = importlib.util.module_from_spec(_spec); "
        "assert _spec.loader is not None; "
        "_spec.loader.exec_module(_mod); "
        f"_mod.install(active=os.environ.get({_GUARD_ENV!r}, '1').strip().lower() not in ('0', 'false', 'no')); "
    )


def _prepend_guard_code(command: str) -> str:
    if _is_guard_import(command):
        return command
    return _guard_bootstrap_prefix() + command


def _rewrite_python_command(cmd: Sequence[str | os.PathLike[str]]) -> list[str]:
    if not cmd:
        return []
    argv = [os.fsdecode(part) for part in cmd]
    if not _python_exe(argv[0]):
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
        code = _prepend_guard_code(
            f"import os, runpy, sys; "
            f"_script = os.path.abspath({script!r}); "
            f"sys.path.insert(0, os.path.dirname(_script)); "
            f"sys.argv = [{argv_literal}]; "
            f"runpy.run_path(_script, run_name='__main__')"
        )
        return [argv[0], "-c", code]
    return argv


def prepare_guarded_subprocess_call(
    args: tuple[Any, ...], kwargs: Mapping[str, Any]
) -> tuple[tuple[Any, ...], dict[str, Any]]:
    call_kwargs = dict(kwargs)
    if args:
        cmd = args[0]
        rest = args[1:]
        from_kwargs = False
    elif "args" in call_kwargs:
        cmd = call_kwargs.pop("args")
        rest = ()
        from_kwargs = True
    else:
        return args, call_kwargs

    if isinstance(cmd, (list, tuple)):
        env = call_kwargs.get("env")
        base_env = dict(os.environ) if env is None else dict(env)
        call_kwargs["env"] = dict(apply_to_env(base_env))
        rewritten = _rewrite_python_command(cmd)
        if from_kwargs:
            call_kwargs["args"] = rewritten
            return (), call_kwargs
        return (rewritten, *rest), call_kwargs

    if from_kwargs:
        call_kwargs["args"] = cmd
    return args, call_kwargs


def guarded_subprocess_run(run, *args: Any, **kwargs: Any):
    new_args, new_kwargs = prepare_guarded_subprocess_call(args, kwargs)
    return run(*new_args, **new_kwargs)


def guarded_subprocess_popen(popen, *args: Any, **kwargs: Any):
    new_args, new_kwargs = prepare_guarded_subprocess_call(args, kwargs)
    return popen(*new_args, **new_kwargs)


if os.environ.get(_GUARD_ENV, "").strip().lower() in {"1", "true", "yes"}:
    install()
