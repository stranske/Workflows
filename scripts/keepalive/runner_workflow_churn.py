"""Collect the post-merge runner workflow churn sample for Workflows #6318.

Run from a complete (non-shallow) checkout after fetching origin/main.
Preserves the issue's literal ``git log --reverse`` sample rule and explicitly
compares sampled merge commits against their first parent via
``git show --diff-merges=first-parent``.
"""

from __future__ import annotations

import subprocess
from fnmatch import fnmatchcase
from typing import Any

MERGE = "c036bc7a5815be860bab299adfed2624ae36b043"
RUNNER_PATHSPEC = ".github/workflows/reusable-*-run.yml"
SAMPLE_SIZE = 10
WORKFLOW_THRESHOLD = 3


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True)


def collect_churn() -> dict[str, Any]:
    """Collect post-merge runner workflow churn metrics from complete git history."""
    if _git("rev-parse", "--is-shallow-repository").strip() != "false":
        raise SystemExit(
            "Shallow repository detected; fetch complete history before collecting A4."
        )
    head = _git("rev-parse", "origin/main").strip()
    _git("merge-base", "--is-ancestor", MERGE, head)
    commits = _git("log", "--reverse", "--format=%H", f"{MERGE}..{head}", "--", RUNNER_PATHSPEC)
    qualifying_commits = commits.splitlines()

    if len(qualifying_commits) < SAMPLE_SIZE:
        return {
            "merge": MERGE,
            "head": head,
            "qualifying_count": len(qualifying_commits),
            "sample_size": SAMPLE_SIZE,
            "complete": False,
            "sample": [],
            "multi_workflow_commits": None,
        }

    sample: list[dict[str, Any]] = []
    multi_workflow_commits = 0
    for sha in qualifying_commits[:SAMPLE_SIZE]:
        # Compare sampled merges explicitly against their first parent rather than
        # relying on git show's default combined diff, which omits files changed
        # cleanly on only one parent.
        names = _git("show", "--diff-merges=first-parent", "--name-only", "--format=", "-z", sha)
        paths = sorted(set(names.split("\0")) - {""})
        runner_count = sum(fnmatchcase(path, RUNNER_PATHSPEC) for path in paths)
        if runner_count >= WORKFLOW_THRESHOLD:
            multi_workflow_commits += 1
        sample.append({"sha": sha, "paths": paths, "runner_count": runner_count})

    return {
        "merge": MERGE,
        "head": head,
        "qualifying_count": len(qualifying_commits),
        "sample_size": SAMPLE_SIZE,
        "complete": True,
        "sample": sample,
        "multi_workflow_commits": multi_workflow_commits,
    }


def main() -> None:
    result = collect_churn()
    print(f"origin/main {result['head']}")
    print(f"Qualifying post-merge commits: {result['qualifying_count']}")
    if not result["complete"]:
        print(f"A4 pending until {SAMPLE_SIZE} qualifying commits exist.")
        return

    for entry in result["sample"]:
        print(f"{entry['sha']} {', '.join(entry['paths'])}")

    multi_workflow_commits = result["multi_workflow_commits"]
    print(
        f"Commits touching {WORKFLOW_THRESHOLD} or more runner workflows: "
        f"{multi_workflow_commits}/{SAMPLE_SIZE} ({multi_workflow_commits / SAMPLE_SIZE:.1%}) "
        f"vs 13/33 ({13 / 33:.1%}) before the refactor."
    )


if __name__ == "__main__":
    main()
