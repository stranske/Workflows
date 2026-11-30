"""Regression tests for actionlint bootstrap (#5605 / Gate run 46339635075)."""

from __future__ import annotations

import io
import stat
import tarfile
import warnings
from pathlib import Path

import pytest
from scripts.runner_lib import actionlint_bootstrap as bootstrap

_ISSUE_5557_TEST = (
    Path(__file__).resolve().parents[1]
    / "workflows"
    / "test_issue_5557_consumer_zizmor_permissions.py"
)


def _minimal_actionlint_archive(version: str) -> bytes:
    payload = b"#!/bin/sh\necho actionlint " + version.encode() + b"\n"
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        info = tarfile.TarInfo(name="actionlint")
        info.size = len(payload)
        info.mode = stat.S_IFREG | 0o755
        tar.addfile(info, io.BytesIO(payload))
        readme = b"sample release\n"
        info = tarfile.TarInfo(name="README.md")
        info.size = len(readme)
        tar.addfile(info, io.BytesIO(readme))
    return buffer.getvalue()


def test_actionlint_binary_download_avoids_tar_deprecation_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """CI treats DeprecationWarning as error; tar.extract must use filter='data' (#5605)."""
    version = bootstrap.pinned_actionlint_version()
    archive_bytes = _minimal_actionlint_archive(version)

    def urlretrieve(_url: str, dest: str | Path, **_kwargs: object) -> None:
        Path(dest).write_bytes(archive_bytes)

    monkeypatch.setattr(bootstrap.shutil, "which", lambda _name: None)
    monkeypatch.setattr(bootstrap.urllib.request, "urlretrieve", urlretrieve)

    bootstrap_source = Path(bootstrap.__file__).read_text(encoding="utf-8")
    assert bootstrap_source.count('filter="data"') == 1

    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        path = bootstrap.actionlint_binary(cache_dir=tmp_path)
    assert path.name == "actionlint"


def test_post_merge_gate_marked_slow_for_default_ci_marker() -> None:
    """Gate python ci uses 'not slow'; post-merge verify stays out of default pytest runs."""
    body = _ISSUE_5557_TEST.read_text(encoding="utf-8")
    assert body.count("@pytest.mark.slow") == 1
    assert "def test_post_merge_consumer_template_zizmor_code_scanning_alerts_zero" in body
