"""Verify the trip-planner mypy pin after its Maint 68 sync PR merges."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.consumer_sync import detect_product_edits

SOURCE = "tools/resolve_mypy_pin.py"
WORKFLOWS = "stranske/Workflows"
CONSUMER = "stranske/trip-planner"
SYNC_BRANCHES = {"sync/workflows-candidate", "sync/workflows-delivery"}
RAW = ("-H", "Accept: application/vnd.github.raw")


def _github_api(path: str, *args: str) -> bytes:
    return subprocess.check_output(["gh", "api", path, *args])


def _main_blob(repo: str) -> bytes:
    return _github_api(f"repos/{repo}/contents/{SOURCE}?ref=main", "--jq", ".sha").strip()


def _sync_merge_sha(number: int) -> str:
    path = f"repos/{CONSUMER}/pulls/{number}"
    pr = json.loads(_github_api(path))
    if (
        not pr["merged"]
        or pr["base"]["ref"] != "main"
        or pr["head"]["ref"] not in SYNC_BRANCHES
        or (pr["head"]["repo"] or {}).get("full_name") != CONSUMER
        or not pr["merge_commit_sha"]
    ):
        raise ValueError(f"{CONSUMER}#{number} must be a Maint 68 sync PR merged into main")
    changed = _github_api(f"{path}/files", "--paginate", "--jq", ".[].filename").splitlines()
    if SOURCE.encode() not in changed:
        raise ValueError(f"{CONSUMER}#{number} did not change {SOURCE}")
    return pr["merge_commit_sha"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflows", type=Path, default=Path.cwd(), help="Workflows checkout")
    parser.add_argument("--sync-pr", type=int, required=True, help="Merged trip-planner sync PR")
    args = parser.parse_args(argv)
    git = ["git", "-C", str(args.workflows)]

    try:
        merge_sha = _sync_merge_sha(args.sync_pr)
        local_blob = subprocess.check_output(
            [*git, "rev-parse", "--verify", f"origin/main:{SOURCE}"]
        ).strip()
        if local_blob != _main_blob(WORKFLOWS):
            print(
                f"Workflows origin/main is stale for {SOURCE}. Fetch origin/main first.",
                file=sys.stderr,
            )
            return 1

        expected = subprocess.check_output([*git, "show", local_blob.decode("ascii")])
        consumer_path = f"repos/{CONSUMER}/contents/{SOURCE}"
        if _github_api(f"{consumer_path}?ref={merge_sha}", *RAW) != expected:
            raise ValueError(f"{CONSUMER}#{args.sync_pr} did not install the Workflows copy")
        main_sha = (
            _github_api(f"repos/{CONSUMER}/branches/main", "--jq", ".commit.sha").decode().strip()
        )
        if not main_sha:
            raise ValueError(f"Could not resolve {CONSUMER} main")
        comparison_path = f"repos/{CONSUMER}/compare/{merge_sha}...{main_sha}"
        merge_base = _github_api(f"{comparison_path}?per_page=1", "--jq", ".merge_base_commit.sha")
        if merge_base.decode().strip() != merge_sha:
            raise ValueError(f"{CONSUMER} main does not contain sync PR #{args.sync_pr}")
        print(
            f"Verified sync merge: https://github.com/{CONSUMER}/pull/{args.sync_pr} ({merge_sha})"
        )
        print(f"Checking {CONSUMER} main at {main_sha}")
        published = _github_api(f"{consumer_path}?ref={main_sha}", *RAW)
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

        # The checks use snapshots. Confirm the published files still match them.
        if result.status == detect_product_edits.NOT_EDITED:
            for repo in (WORKFLOWS, CONSUMER):
                if _main_blob(repo) != local_blob:
                    raise ValueError(f"{repo} main changed {SOURCE} during verification")
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"Verification failed: {exc}", file=sys.stderr)
        return 1

    print(f"detect(): {result.status} ({result.reason})")
    return 0 if result.status == detect_product_edits.NOT_EDITED else 1


if __name__ == "__main__":
    sys.exit(main())
