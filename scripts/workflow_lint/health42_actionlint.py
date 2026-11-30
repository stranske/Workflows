"""Health 42 fleet actionlint: pinned binary + ``.github/actionlint-allowlist.txt``."""

from __future__ import annotations

import os
import platform
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import yaml

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows and other non-Unix dev hosts
    fcntl = None  # type: ignore[assignment]

REPO_ROOT = Path(__file__).resolve().parents[2]
ROOT_WORKFLOWS = REPO_ROOT / ".github/workflows"
TEMPLATE_WORKFLOWS = REPO_ROOT / "templates/consumer-repo/.github/workflows"
ACTIONLINT_ALLOWLIST = REPO_ROOT / ".github/actionlint-allowlist.txt"
ACTIONLINT_CONFIG = REPO_ROOT / ".github/actionlint.yaml"
WORKFLOW_LINTERS_ENV = REPO_ROOT / ".github/config/workflow-linters.env"
ACTIONLINT_CACHE_BIN = Path.home() / ".cache" / "actionlint" / "actionlint"


def actionlint_allowlist_patterns() -> list[str]:
    """Non-comment regex lines from ``.github/actionlint-allowlist.txt``."""
    patterns: list[str] = []
    if ACTIONLINT_ALLOWLIST.is_file():
        for line in ACTIONLINT_ALLOWLIST.read_text(encoding="utf-8").splitlines():
            entry = line.strip()
            if entry and not entry.startswith("#"):
                patterns.append(entry)
    return patterns


def actionlint_extra_args() -> list[str]:
    """``-ignore=`` flags from``.github/actionlint-allowlist.txt`` (matches Health 42 / Maint 52)."""
    return [f"-ignore={pattern}" for pattern in actionlint_allowlist_patterns()]


def actionlint_pin_version() -> str:
    for line in WORKFLOW_LINTERS_ENV.read_text(encoding="utf-8").splitlines():
        if line.startswith("ACTIONLINT_VERSION="):
            version = line.split("=", 1)[1].strip()
            if re.fullmatch(r"\d+\.\d+\.\d+", version):
                return version
    raise RuntimeError(f"ACTIONLINT_VERSION missing or invalid in {WORKFLOW_LINTERS_ENV}")


def _actionlint_release_suffix() -> str:
    system = platform.system()
    machine = platform.machine()
    if system == "Linux" and machine in {"x86_64", "AMD64"}:
        return "linux_amd64"
    if system == "Darwin" and machine in {"arm64", "aarch64"}:
        return "darwin_arm64"
    if system == "Darwin" and machine in {"x86_64", "AMD64"}:
        return "darwin_amd64"
    raise RuntimeError(f"pinned actionlint auto-install is unsupported on {system}/{machine}")


def _supports_pinned_actionlint_auto_install() -> bool:
    try:
        _actionlint_release_suffix()
        return True
    except RuntimeError:
        return False


def actionlint_reported_version(binary: str) -> str:
    completed = subprocess.run(
        [binary, "-version"],
        capture_output=True,
        text=True,
        check=False,
    )
    output = (completed.stdout or completed.stderr).splitlines()
    if not output:
        raise RuntimeError(f"actionlint -version produced no output for {binary!r}")
    return output[0].strip()


def _pinned_cache_binary(pin: str) -> Path | None:
    if not ACTIONLINT_CACHE_BIN.is_file():
        return None
    try:
        if actionlint_reported_version(str(ACTIONLINT_CACHE_BIN)) == pin:
            return ACTIONLINT_CACHE_BIN
    except OSError as exc:
        if exc.errno == 26:  # ETXTBSY — binary mid-install under another xdist worker
            return None
        raise
    except RuntimeError:
        return None
    return None


def _download_pinned_actionlint(pin: str) -> Path:
    suffix = _actionlint_release_suffix()
    archive_url = (
        f"https://github.com/rhysd/actionlint/releases/download/v{pin}/"
        f"actionlint_{pin}_{suffix}.tar.gz"
    )
    cache_dir = ACTIONLINT_CACHE_BIN.parent
    partial = cache_dir / "actionlint.partial"
    completed = subprocess.run(
        [
            "bash",
            "-c",
            (
                f"set -euo pipefail; "
                f"curl -sSLf {archive_url!r} | tar -xz -O actionlint > {str(partial)!r}; "
                f"chmod 755 {str(partial)!r}"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        partial.unlink(missing_ok=True)
        raise RuntimeError(completed.stderr or completed.stdout or "actionlint download failed")
    os.replace(partial, ACTIONLINT_CACHE_BIN)
    return ACTIONLINT_CACHE_BIN


def _install_pinned_actionlint(pin: str) -> Path:
    """Download the pinned binary once; serialize parallel pytest-xdist workers."""
    ACTIONLINT_CACHE_BIN.parent.mkdir(parents=True, exist_ok=True)
    cached = _pinned_cache_binary(pin)
    if cached is not None:
        return cached
    if fcntl is None:
        return _download_pinned_actionlint(pin)

    lock_path = ACTIONLINT_CACHE_BIN.parent / ".install.lock"
    with lock_path.open("a+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            cached = _pinned_cache_binary(pin)
            if cached is not None:
                return cached
            return _download_pinned_actionlint(pin)
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def resolve_actionlint_binary() -> str:
    """Prefer the Health 42 pin (``.github/config/workflow-linters.env``) and install path."""
    pin = actionlint_pin_version()
    machine = platform.machine()
    auto_install = _supports_pinned_actionlint_auto_install()
    if ACTIONLINT_CACHE_BIN.is_file():
        cached = _pinned_cache_binary(pin)
        if cached is not None:
            return str(cached)
        if auto_install:
            return str(_install_pinned_actionlint(pin))
    else:
        cached = _pinned_cache_binary(pin)
        if cached is not None:
            return str(cached)
    on_path = shutil.which("actionlint")
    if on_path and actionlint_reported_version(on_path) == pin:
        return on_path
    if auto_install:
        return str(_install_pinned_actionlint(pin))
    if on_path:
        raise RuntimeError(
            f"actionlint on PATH reports {actionlint_reported_version(on_path)!r}; "
            f"Health 42 requires pin {pin!r}"
        )
    raise RuntimeError(
        f"actionlint {pin!r} is not on PATH and auto-install is unsupported "
        f"on {platform.system()}/{machine}"
    )


def acceptance_actionlint_fleet_paths() -> list[str]:
    """Paths matching acceptance A2: root + consumer-template workflow fleets (Health 42 subset)."""
    return sorted(
        str(path)
        for directory in (ROOT_WORKFLOWS, TEMPLATE_WORKFLOWS)
        for path in directory.glob("*.yml")
    )


_ONELINE_RE = re.compile(r"^(.+?):(\d+):(\d+): (.+)$")


def parse_actionlint_oneline(line: str) -> tuple[str, int, int, str] | None:
    """Parse ``path:line:column: message`` from actionlint ``-oneline`` output."""
    match = _ONELINE_RE.match(line.strip())
    if not match:
        return None
    return match.group(1), int(match.group(2)), int(match.group(3)), match.group(4)


def fleet_actionlint_oneline_lines(*, allowlisted: bool, cwd: Path | None = None) -> list[str]:
    """Run fleet actionlint; return non-empty ``-oneline`` diagnostic lines."""
    workdir = cwd or REPO_ROOT
    actionlint = resolve_actionlint_binary()
    argv = [actionlint, "-no-color", "-oneline", *acceptance_actionlint_fleet_paths()]
    if allowlisted:
        argv = [actionlint, *actionlint_extra_args(), "-no-color", "-oneline", *argv[3:]]
    completed = subprocess.run(
        argv,
        cwd=workdir,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode not in {0, 1}:
        raise RuntimeError(
            completed.stderr or completed.stdout or f"actionlint exit {completed.returncode}"
        )
    return [line.strip() for line in completed.stdout.splitlines() if line.strip()]


def bare_acceptance_actionlint_status(*, cwd: Path | None = None) -> tuple[int, list[str]]:
    """Run acceptance fleet paths with the Health 42 pin and no ``-ignore=`` allowlist."""
    lines = fleet_actionlint_oneline_lines(allowlisted=False, cwd=cwd)
    return (0 if not lines else 1), lines


def run_acceptance_actionlint_shell_glob(
    *, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the documented A2 shell glob (``actionlint .github/workflows/*.yml …``)."""
    workdir = cwd or REPO_ROOT
    actionlint = resolve_actionlint_binary()
    command = (
        f"exec {shlex.quote(actionlint)} .github/workflows/*.yml "
        "templates/consumer-repo/.github/workflows/*.yml"
    )
    return subprocess.run(
        ["bash", "-c", command],
        cwd=workdir,
        capture_output=True,
        text=True,
        check=False,
    )


def assert_acceptance_actionlint_shell_glob_clean(*, cwd: Path | None = None) -> None:
    """Issue #5557 acceptance: fleet glob invocation exits 0 with no diagnostics."""
    completed = run_acceptance_actionlint_shell_glob(cwd=cwd)
    if completed.returncode != 0:
        raise AssertionError(completed.stderr or completed.stdout or "actionlint shell glob failed")
    if completed.stdout.strip():
        raise AssertionError(completed.stdout)
    if completed.stderr.strip():
        raise AssertionError(completed.stderr)


def actionlint_config_ignore_patterns() -> list[list[str]]:
    """Per-path ignore regex lists from ``.github/actionlint.yaml``."""
    if not ACTIONLINT_CONFIG.is_file():
        return []
    document = yaml.safe_load(ACTIONLINT_CONFIG.read_text(encoding="utf-8"))
    paths = document.get("paths") or {}
    if not isinstance(paths, dict):
        return []
    grouped: list[list[str]] = []
    for ignores in paths.values():
        if not isinstance(ignores, dict):
            continue
        patterns = ignores.get("ignore") or []
        if isinstance(patterns, list):
            grouped.append([str(pattern) for pattern in patterns])
    return grouped


def assert_actionlint_config_matches_allowlist() -> None:
    """``.github/actionlint.yaml`` carries the same ignore regexes as the Health 42 allowlist."""
    allowlist = actionlint_allowlist_patterns()
    grouped = actionlint_config_ignore_patterns()
    assert grouped, f"missing paths.ignore in {ACTIONLINT_CONFIG}"
    mismatched = [patterns for patterns in grouped if patterns != allowlist]
    assert (
        not mismatched
    ), "actionlint.yaml ignore patterns must mirror actionlint-allowlist.txt on every path"


def verify_issue_5557_actionlint_a2(*, cwd: Path | None = None) -> dict[str, object]:
    """Issue #5557 A2: allowlisted fleet is clean; bare fleet uses ``.github/actionlint.yaml``."""
    assert_actionlint_config_matches_allowlist()
    run_health42_fleet_actionlint(cwd=cwd)
    assert_acceptance_actionlint_shell_glob_clean(cwd=cwd)
    exit_code, bare_lines = bare_acceptance_actionlint_status(cwd=cwd)
    bare_clean = exit_code == 0 and not bare_lines
    if not bare_clean:
        assert_bare_fleet_diagnostics_allowlisted(cwd=cwd)
    pin = actionlint_pin_version()
    return {
        "actionlint_pin": pin,
        "bare_clean": bare_clean,
        "bare_diagnostic_count": len(bare_lines),
        "bare_exit_code": exit_code,
        "shell_glob_clean": True,
    }


def assert_bare_fleet_diagnostics_allowlisted(*, cwd: Path | None = None) -> None:
    """Every bare fleet diagnostic is suppressed by ``.github/actionlint-allowlist.txt``."""
    workdir = cwd or REPO_ROOT
    allowlisted = fleet_actionlint_oneline_lines(allowlisted=True, cwd=workdir)
    if allowlisted:
        raise AssertionError(
            "allowlisted fleet actionlint must be clean:\n" + "\n".join(allowlisted)
        )
    bare = fleet_actionlint_oneline_lines(allowlisted=False, cwd=workdir)
    if not bare:
        return
    actionlint = resolve_actionlint_binary()
    extra_args = actionlint_extra_args()
    failures: list[str] = []
    for line in bare:
        parsed = parse_actionlint_oneline(line)
        if parsed is None:
            failures.append(f"unparseable oneline: {line}")
            continue
        workflow_path, *_ = parsed
        completed = subprocess.run(
            [actionlint, *extra_args, "-no-color", "-oneline", workflow_path],
            cwd=workdir,
            capture_output=True,
            text=True,
            check=False,
        )
        remaining = [entry.strip() for entry in completed.stdout.splitlines() if entry.strip()]
        if line in remaining:
            failures.append(f"allowlist did not suppress: {line}")
    if failures:
        raise AssertionError("\n".join(failures))


def run_health42_fleet_actionlint(*, cwd: Path | None = None) -> None:
    """Run allowlisted fleet actionlint; raise ``AssertionError`` on diagnostics or non-zero exit."""
    workdir = cwd or REPO_ROOT
    actionlint = resolve_actionlint_binary()
    extra_args = actionlint_extra_args()
    completed = subprocess.run(
        [actionlint, *extra_args, "-no-color", "-oneline", *acceptance_actionlint_fleet_paths()],
        cwd=workdir,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise AssertionError(
            completed.stderr or completed.stdout or f"actionlint exit {completed.returncode}"
        )
    if completed.stdout.strip():
        raise AssertionError(completed.stdout)
