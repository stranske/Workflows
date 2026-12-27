"""Verify a hosted runner candidate for A3 of Workflows #6318."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from datetime import datetime
from typing import Any

from scripts.check_checks_reported import Evidence, UnknownEvidence, native_gh_pages
from scripts.keepalive.runner_workflow_churn import MERGE

REPO = "stranske/Workflows"
MERGED_AT = datetime.fromisoformat("2026-12-27T05:20:22Z")
AGENTS = ("cursor", "gemini", "muse")
KEEPALIVE = ".github/workflows/agents-keepalive-loop.yml"
AUTOFIX = ".github/workflows/agents-autofix-loop.yml"


def _post_merge_timestamp(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return datetime.fromisoformat(value) > MERGED_AT
    except (TypeError, ValueError):
        return False


def _verify_ancestry(sha: str, description: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise UnknownEvidence(f"Missing or invalid {description} SHA")
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", MERGE, sha], capture_output=True, check=False
    )
    if result.returncode == 1:
        raise UnknownEvidence(f"{description} {sha} does not descend from the merge")
    if result.returncode:
        raise UnknownEvidence(f"Could not check ancestry of {description} {sha} in the checkout")


def verify_run(evidence: Evidence, agent: str, run_id: int) -> dict[str, str | int]:
    endpoint = f"repos/{REPO}/actions/runs/{run_id}"
    run = evidence.one(endpoint)
    if run.get("id") != run_id or not _post_merge_timestamp(run.get("created_at")):
        raise UnknownEvidence("The parent run must have been created after the merge")

    agent_name = agent.capitalize()
    parent = str(run.get("path", "")).partition("@")[0]
    if parent == KEEPALIVE:
        child_name = f"Keepalive next task ({agent_name}) / {agent_name} (keepalive)"
        matching_job = re.compile(re.escape(child_name))
    elif parent == AUTOFIX:
        matching_job = re.compile(r".+ / " + re.escape(f"{agent_name} (autofix)"))
    else:
        raise UnknownEvidence("Expected a keepalive or autofix parent workflow")

    reusable = f"{REPO}/.github/workflows/reusable-{agent}-run.yml@main"
    references = {
        str(item.get("sha", ""))
        for item in run.get("referenced_workflows") or []
        if item.get("path") == reusable
    }
    if len(references) != 1:
        raise UnknownEvidence(f"Expected one resolved SHA for {reusable}")
    reusable_sha = references.pop()

    head_sha = str(run.get("head_sha", ""))
    attempt = run.get("run_attempt")
    jobs = [
        job
        for job in evidence.items(f"{endpoint}/jobs", "jobs")
        if matching_job.fullmatch(job.get("name", ""))
    ]
    if len(jobs) != 1 or jobs[0].get("conclusion") != "success":
        raise UnknownEvidence(f"Expected one successful {agent_name} runner job")
    job = jobs[0]
    if (
        job.get("run_id") != run_id
        or job.get("head_sha") != head_sha
        or not isinstance(attempt, int)
        or job.get("run_attempt", attempt) != attempt
        or not _post_merge_timestamp(job.get("started_at"))
    ):
        raise UnknownEvidence("The job does not match the post-merge parent run and attempt")
    if "run_attempt" not in job and evidence.one(endpoint).get("run_attempt") != attempt:
        raise UnknownEvidence("The parent run was retried while reading its jobs")

    executed_steps = {
        step.get("name") for step in job.get("steps") or [] if step.get("conclusion") == "success"
    }
    if not {"Checkout Workflows run-base action", f"Run {agent_name}"} <= executed_steps:
        raise UnknownEvidence("The shared runner checkout and provider step must both succeed")

    _verify_ancestry(head_sha, "parent commit")
    _verify_ancestry(reusable_sha, "reusable workflow commit")
    return {
        "run_url": f"https://github.com/{REPO}/actions/runs/{run_id}",
        "created_at": run["created_at"],
        "head_sha": head_sha,
        "run_attempt": attempt,
        "job_name": job["name"],
        "job_conclusion": job["conclusion"],
        "job_started_at": job["started_at"],
        "reusable_workflow": reusable,
        "reusable_sha": reusable_sha,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("agent", choices=AGENTS)
    parser.add_argument("run_id", type=int, help="GitHub Actions parent run ID")
    args = parser.parse_args()
    try:
        result = verify_run(Evidence(native_gh_pages), args.agent, args.run_id)
    except UnknownEvidence as exc:
        parser.exit(1, f"A3 evidence unavailable for {args.agent} run {args.run_id}: {exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
