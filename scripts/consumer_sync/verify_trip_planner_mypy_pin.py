"""Verify the trip-planner mypy pin after its Maint 68 sync PR merges."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.consumer_sync import detect_product_edits
from scripts.consumer_sync.check_consumer_sync_drift import MAINT_68_WORKFLOW_FILE, read_sync_marker

SOURCE = "tools/resolve_mypy_pin.py"
WORKFLOWS = "stranske/Workflows"
CONSUMER = "stranske/trip-planner"
ISSUE = 6878
SYNC_BRANCHES = {"sync/workflows-candidate", "sync/workflows-delivery"}
RAW = ("-H", "Accept: application/vnd.github.raw")


def _github_api(path: str, *args: str) -> bytes:
    return subprocess.check_output(["gh", "api", path, *args])


def _main_blob(repo: str) -> bytes:
    return _github_api(f"repos/{repo}/contents/{SOURCE}?ref=main", "--jq", ".sha").strip()


def _find_sync_pr(main_sha: str) -> int:
    commits_path = f"repos/{CONSUMER}/commits"
    file_commit = (
        _github_api(
            commits_path,
            "--method",
            "GET",
            "-f",
            f"sha={main_sha}",
            "-f",
            f"path={SOURCE}",
            "-f",
            "per_page=1",
            "--jq",
            ".[0].sha // empty",
        )
        .decode()
        .strip()
    )
    if not file_commit:
        raise ValueError(f"No commit found for {SOURCE} at {CONSUMER} main ({main_sha})")

    # GitHub associates a default-branch commit with the PR that introduced it.
    matches = _github_api(
        f"{commits_path}/{file_commit}/pulls",
        "--paginate",
        "--jq",
        ".[] | select(.merged_at != null) | .number",
    ).splitlines()
    if len(matches) != 1:
        raise ValueError(f"Could not identify a single merged PR for {file_commit}. Use --sync-pr.")
    return int(matches[0])


def _sync_merge(number: int) -> tuple[str, str, str]:
    path = f"repos/{CONSUMER}/pulls/{number}"
    pr = json.loads(_github_api(path))
    if (
        not pr["merged"]
        or not pr.get("merged_at")
        or pr["base"]["ref"] != "main"
        or pr["head"]["ref"] not in SYNC_BRANCHES
        or (pr["head"]["repo"] or {}).get("full_name") != CONSUMER
        or not pr["merge_commit_sha"]
    ):
        raise ValueError(f"{CONSUMER}#{number} must be a Maint 68 sync PR merged into main")

    issue_path = f"repos/{WORKFLOWS}/issues/{ISSUE}"
    opened_at = _github_api(issue_path, "--jq", ".created_at").decode().strip()
    if datetime.fromisoformat(pr["merged_at"]) <= datetime.fromisoformat(opened_at):
        raise ValueError(f"{CONSUMER}#{number} must have merged after {WORKFLOWS}#{ISSUE} opened")

    changed = _github_api(f"{path}/files", "--paginate", "--jq", ".[].filename").splitlines()
    if SOURCE.encode() not in changed:
        raise ValueError(f"{CONSUMER}#{number} did not change {SOURCE}")

    metadata = read_sync_marker(pr.get("body") or "", "workflows-consumer-sync:v1")
    source_commit = metadata.get("source_commit")
    run_id = metadata.get("run_id")
    run_attempt = metadata.get("run_attempt")
    if (
        metadata.get("schema") != "workflows-consumer-sync-pr/v1"
        or metadata.get("source_repository") != WORKFLOWS
        or metadata.get("consumer_repo") != CONSUMER
        or metadata.get("sync_branch") != pr["head"]["ref"]
        or not isinstance(source_commit, str)
        or not re.fullmatch(r"[0-9a-f]{40}", source_commit)
        or not isinstance(run_id, str)
        or not run_id.isascii()
        or not run_id.isdecimal()
        or not isinstance(run_attempt, str)
        or not run_attempt.isascii()
        or not run_attempt.isdecimal()
    ):
        raise ValueError(f"{CONSUMER}#{number} has no valid Maint 68 run metadata")

    run_path = f"repos/{WORKFLOWS}/actions/runs/{run_id}/attempts/{run_attempt}"
    workflow_path = _github_api(run_path, "--jq", ".path").decode().strip().split("@", 1)[0]
    if workflow_path != f".github/workflows/{MAINT_68_WORKFLOW_FILE}":
        raise ValueError(f"{CONSUMER}#{number} references a run from another workflow")
    run_url = f"https://github.com/{WORKFLOWS}/actions/runs/{run_id}/attempts/{run_attempt}"
    return pr["merge_commit_sha"], source_commit, run_url


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflows", type=Path, default=Path.cwd(), help="Workflows checkout")
    parser.add_argument(
        "--sync-pr", type=int, help="Merged sync PR (defaults to the PR that last changed the file)"
    )
    args = parser.parse_args(argv)
    git = ["git", "-C", str(args.workflows)]

    try:
        main_sha = (
            _github_api(f"repos/{CONSUMER}/branches/main", "--jq", ".commit.sha").decode().strip()
        )
        if not main_sha:
            raise ValueError(f"Could not resolve {CONSUMER} main")
        sync_pr = args.sync_pr if args.sync_pr is not None else _find_sync_pr(main_sha)
        merge_sha, source_commit, run_url = _sync_merge(sync_pr)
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
        sync_source = _github_api(f"repos/{WORKFLOWS}/contents/{SOURCE}?ref={source_commit}", *RAW)
        if _github_api(f"{consumer_path}?ref={merge_sha}", *RAW) != sync_source:
            raise ValueError(f"{CONSUMER}#{sync_pr} did not install the Workflows copy")
        comparison_path = f"repos/{CONSUMER}/compare/{merge_sha}...{main_sha}"
        merge_base = _github_api(f"{comparison_path}?per_page=1", "--jq", ".merge_base_commit.sha")
        if merge_base.decode().strip() != merge_sha:
            raise ValueError(f"{CONSUMER} main does not contain sync PR #{sync_pr}")
        print(f"Verified sync merge: https://github.com/{CONSUMER}/pull/{sync_pr} ({merge_sha})")
        print(f"Maint 68 run: {run_url}")
        print(f"Maint 68 source commit: {source_commit}")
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
