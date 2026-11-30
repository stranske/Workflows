"""Resolve a pinned actionlint binary for keepalive acceptance gates (#5557)."""

from __future__ import annotations

import platform
import shutil
import stat
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PIN_FILE = ROOT / ".github/config/workflow-linters.env"
DEFAULT_CACHE = ROOT / ".cache/tools"


def pinned_actionlint_version() -> str:
    for line in PIN_FILE.read_text(encoding="utf-8").splitlines():
        if line.startswith("ACTIONLINT_VERSION="):
            return line.split("=", 1)[1].strip()
    raise RuntimeError(f"missing ACTIONLINT_VERSION in {PIN_FILE}")


def _download_url(version: str) -> str:
    arch = platform.machine()
    if arch in {"x86_64", "amd64"}:
        arch = "amd64"
    elif arch in {"aarch64", "arm64"}:
        arch = "arm64"
    else:
        raise RuntimeError(f"unsupported architecture for actionlint download: {arch!r}")
    return (
        f"https://github.com/rhysd/actionlint/releases/download/v{version}/"
        f"actionlint_{version}_linux_{arch}.tar.gz"
    )


def actionlint_binary(*, cache_dir: Path | None = None) -> Path:
    """Return an actionlint executable matching workflow-linters.env (download if needed)."""
    version = pinned_actionlint_version()
    on_path = shutil.which("actionlint")
    if on_path:
        reported = subprocess.run(
            [on_path, "-version"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()[0]
        if reported == version:
            return Path(on_path)

    cache = cache_dir or DEFAULT_CACHE
    cache.mkdir(parents=True, exist_ok=True)
    cached = cache / "actionlint"
    if cached.is_file():
        reported = subprocess.run(
            [cached, "-version"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()[0]
        if reported == version:
            return cached

    url = _download_url(version)
    with tempfile.TemporaryDirectory() as work:
        archive = Path(work) / "actionlint.tgz"
        urllib.request.urlretrieve(url, archive)
        with tarfile.open(archive, "r:gz") as tar:
            tar.extract("actionlint", path=work, filter="data")
        staged = Path(work) / "actionlint"
        staged.chmod(staged.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        shutil.copy2(staged, cached)
        cached.chmod(cached.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return cached
