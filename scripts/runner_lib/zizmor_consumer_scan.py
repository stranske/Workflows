"""Issue #5557 helpers: run zizmor and count consumer-template excessive-permissions errors.

Keepalive exposes the same logic via pytest; this module supports local shell checks without
a broken ``pipx run zizmor`` invocation when ``GH_TOKEN``/``GITHUB_TOKEN`` are set but empty.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SCOPES = (
    ".github/workflows",
    "templates/consumer-repo/.github/workflows",
    "templates/integration-repo/.github/workflows",
)


def zizmor_subprocess_env() -> dict[str, str]:
    """Drop empty GitHub token vars so zizmor does not reject '' (Actions runners set these)."""
    env = {key: value for key, value in os.environ.items() if value != ""}
    env.pop("GH_TOKEN", None)
    env.pop("GITHUB_TOKEN", None)
    return env


def zizmor_argv() -> list[str]:
    """Prefer a global install; fall back to pipx (Health 51 / keepalive runners)."""
    candidate = shutil.which("zizmor")
    if candidate:
        return [candidate]
    pipx = shutil.which("pipx")
    if pipx:
        return [pipx, "run", "zizmor"]
    raise RuntimeError("zizmor CLI not installed (install zizmor or pipx)")


def consumer_excessive_permissions_count(
    zizmor_command: list[str],
    *,
    repo_root: Path = ROOT,
    cwd: Path | None = None,
    scopes: tuple[str, ...] = DEFAULT_SCOPES,
) -> int:
    workdir = cwd or repo_root
    sarif = subprocess.run(
        [
            *zizmor_command,
            "--config",
            str(repo_root / ".github/zizmor.yml"),
            "--format",
            "sarif",
            *scopes,
        ],
        cwd=workdir,
        capture_output=True,
        text=True,
        check=True,
        env=zizmor_subprocess_env(),
    )
    payload = json.loads(sarif.stdout)
    pattern = re.compile(r"^templates/consumer-repo/")
    return sum(
        1
        for result in payload["runs"][0]["results"]
        if result.get("ruleId") == "zizmor/excessive-permissions"
        and result.get("level") == "error"
        and pattern.search(result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"])
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cwd",
        type=Path,
        default=ROOT,
        help="Repository root containing .github/zizmor.yml",
    )
    args = parser.parse_args(argv)
    try:
        count = consumer_excessive_permissions_count(zizmor_argv(), cwd=args.cwd)
    except (RuntimeError, subprocess.CalledProcessError, json.JSONDecodeError, KeyError) as error:
        print(error, file=sys.stderr)
        return 2
    print(count)
    return 0 if count == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
