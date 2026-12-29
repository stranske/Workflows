#!/usr/bin/env python3
"""Run added/changed test files in a depth-1 checkout (issue #6418)."""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    from scripts.check_gate_diff_quality import _changed_files
except ModuleNotFoundError:
    from check_gate_diff_quality import _changed_files

DEFAULT_MARKERS = "not quarantine and not slow and not requires_network"
_PY_TEST_FILE_RE = re.compile(r"(^|/)(test_[^/]+\.py|[^/]+_test\.py)$")


def is_python_test_file(path: str) -> bool:
    return bool(_PY_TEST_FILE_RE.search(path))


def _test_files(base: str, head: str) -> list[str]:
    return [path for path in _changed_files(base, head) if is_python_test_file(path)]


def _shallow_checkout(head: str, destination: Path) -> None:
    git_dir = Path.cwd() / ".git"
    source = git_dir if git_dir.is_dir() else Path.cwd()
    subprocess.run(
        ["git", "clone", "--depth", "1", f"file://{source.resolve()}", str(destination)],
        check=True,
        capture_output=True,
        text=True,
    )
    if head not in {"HEAD", "head"}:
        resolved = subprocess.run(
            ["git", "rev-parse", "--verify", f"{head}^{{commit}}"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        subprocess.run(
            ["git", "-C", str(destination), "fetch", "--depth", "1", "origin", resolved],
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "-C", str(destination), "checkout", "--force", resolved],
            check=True,
            capture_output=True,
            text=True,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="Base ref for the PR diff")
    parser.add_argument("--head", default="HEAD", help="Head revision to execute")
    parser.add_argument(
        "--pytest-markers",
        default=DEFAULT_MARKERS,
        help="Marker expression passed to pytest -m",
    )
    args = parser.parse_args(argv)

    tests = _test_files(args.base, args.head)
    if not tests:
        print("shallow gate: no added or changed test files")
        return 0

    shallow_root = Path(tempfile.mkdtemp(prefix="gate-shallow-"))
    try:
        _shallow_checkout(args.head, shallow_root)
        command = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-m",
            args.pytest_markers,
            *tests,
        ]
        completed = subprocess.run(command, cwd=shallow_root, text=True)
        if completed.returncode == 5:
            print("shallow gate: changed tests deselected by marker expression; treating as no-op")
            return 0
        if completed.returncode != 0:
            print(
                "shallow gate: added/changed tests failed in a depth-1 checkout",
                file=sys.stderr,
            )
            return completed.returncode
        print(f"shallow gate: passed {len(tests)} added/changed test file(s)")
        return 0
    finally:
        shutil.rmtree(shallow_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
