"""Verify the trip-planner mypy pin after its Maint 68 sync PR merges."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.consumer_sync import detect_product_edits

SOURCE = "tools/resolve_mypy_pin.py"


def _github_file(repo: str, *args: str) -> bytes:
    return subprocess.check_output(
        ["gh", "api", f"repos/stranske/{repo}/contents/{SOURCE}?ref=main", *args]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflows", type=Path, default=Path.cwd(), help="Workflows checkout")
    args = parser.parse_args(argv)
    git = ["git", "-C", str(args.workflows)]

    try:
        local_blob = subprocess.check_output(
            [*git, "rev-parse", "--verify", f"origin/main:{SOURCE}"]
        ).strip()
        live_blob = _github_file("Workflows", "--jq", ".sha").strip()
        if local_blob != live_blob:
            print(
                f"Workflows origin/main is stale for {SOURCE}. Fetch origin/main first.",
                file=sys.stderr,
            )
            return 1

        expected = subprocess.check_output([*git, "show", local_blob.decode("ascii")])
        published = _github_file("trip-planner", "-H", "Accept: application/vnd.github.raw")
        with TemporaryDirectory() as directory:
            workflows_file = Path(directory) / "workflows.py"
            consumer_file = Path(directory) / "trip-planner.py"
            workflows_file.write_bytes(expected)
            consumer_file.write_bytes(published)
            comparison = subprocess.run(
                ["diff", "--brief", str(consumer_file), str(workflows_file)],
                stdout=subprocess.DEVNULL,
                check=False,
            )
            print(f"diff exit status: {comparison.returncode}")
            if comparison.returncode != 0:
                return comparison.returncode

            result = detect_product_edits.detect(args.workflows, SOURCE, consumer_file)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"Verification failed: {exc}", file=sys.stderr)
        return 1

    print(f"detect(): {result.status} ({result.reason})")
    return 0 if result.status == detect_product_edits.NOT_EDITED else 1


if __name__ == "__main__":
    sys.exit(main())
