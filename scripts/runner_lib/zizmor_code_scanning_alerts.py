"""Issue #5557 post-merge gate: open consumer-template zizmor/excessive-permissions alerts."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALERTS_PATH = "repos/stranske/Workflows/code-scanning/alerts"
QUERY = (
    '.[]|select(.rule.id=="zizmor/excessive-permissions" and .rule.severity=="error" and '
    '(.most_recent_instance.location.path|test("^templates/consumer-repo/")))|.number'
)


def github_cli_token() -> str | None:
    for key in ("GH_TOKEN", "GITHUB_TOKEN"):
        value = os.environ.get(key, "")
        if value:
            return value
    return None


def consumer_template_open_alert_count() -> int:
    """Return open error-level excessive-permissions alerts under templates/consumer-repo/."""
    token = github_cli_token()
    if not token:
        raise RuntimeError("GitHub CLI token not set (GH_TOKEN or GITHUB_TOKEN)")
    env = {**os.environ, "GH_TOKEN": token}
    env = {key: value for key, value in env.items() if value != ""}
    result = subprocess.run(
        [
            "gh",
            "api",
            "--paginate",
            f"{ALERTS_PATH}?tool_name=zizmor&state=open&per_page=100",
            "--jq",
            QUERY,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    return len([line for line in result.stdout.splitlines() if line.strip()])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.parse_args(argv)
    try:
        count = consumer_template_open_alert_count()
    except (RuntimeError, subprocess.CalledProcessError, FileNotFoundError) as error:
        print(error, file=sys.stderr)
        return 2
    print(count)
    return 0 if count == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
