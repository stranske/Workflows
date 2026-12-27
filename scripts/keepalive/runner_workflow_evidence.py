"""Verify a hosted runner candidate for A3 of Workflows #6318."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from collections.abc import Collection
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from scripts.check_checks_reported import Evidence, UnknownEvidence, native_gh_pages
from scripts.keepalive.runner_workflow_churn import MERGE

REPO = "stranske/Workflows"
MERGED_AT = datetime.fromisoformat("2026-12-27T05:20:22Z")
AGENTS = ("cursor", "gemini", "muse")
KEEPALIVE = ".github/workflows/agents-keepalive-loop.yml"
AUTOFIX = ".github/workflows/agents-autofix-loop.yml"
PUSH_STEP_NAME = "Commit and push changes"
_LOG_PREFIX_RE = re.compile(
    r"^\ufeff?(?:\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})\s+)?"
)
_PUSH_RECEIPT_RE = re.compile(r"##\[notice\]Push succeeded \(SHA: ([0-9a-f]{40})\)")
_NO_CHANGE_RUNTIME_LINES = frozenset(
    {
        "No uncommitted changes and no unpushed commits.",
        "Only agent bootstrap files changed - skipping commit to reduce noise.",
        "##[notice]No non-artifact changes to commit after filtering.",
        "##[notice]Only refused workflow files changed; nothing else to push.",
    }
)


class IneligibleRun(UnknownEvidence):
    """The available evidence does not qualify this run for A3."""


class UnverifiedAncestry(UnknownEvidence):
    """The checkout could not establish ancestry for a candidate commit."""


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError:
        return None
    return timestamp if timestamp.tzinfo is not None and timestamp.utcoffset() is not None else None


def _is_commit_push_step_header(lines: list[str]) -> bool:
    has_push_invocation = any("push_agent_changes.py push" in line for line in lines)
    has_shell = any(line.startswith("shell: ") for line in lines)
    has_env = "env:" in lines
    has_push_env = any(line.lstrip().startswith("PUSH_ALLOWED:") for line in lines) and any(
        line.lstrip().startswith("REFUSED_PATCH:") for line in lines
    )
    return has_push_invocation and has_shell and has_env and has_push_env


def _extract_pushed_commit_sha(log: str, head_sha: str) -> str:
    """Extract the runtime push receipt from the Commit and push changes step."""
    in_run_group = False
    in_other_group = False
    in_commit_step_runtime = False
    run_group_lines: list[str] = []
    commit_step_count = 0
    push_shas: list[str] = []
    no_change_seen = False

    for raw_line in log.splitlines():
        line = _LOG_PREFIX_RE.sub("", raw_line)
        if line.startswith("##[group]Run "):
            in_commit_step_runtime = False
            in_other_group = False
            in_run_group = True
            run_group_lines = [line]
            continue
        if line == "##[endgroup]":
            if in_run_group:
                in_run_group = False
                if _is_commit_push_step_header(run_group_lines):
                    commit_step_count += 1
                    in_commit_step_runtime = True
                run_group_lines = []
            elif in_other_group:
                in_other_group = False
            continue
        if in_run_group:
            run_group_lines.append(line)
            continue
        if line.startswith("##[group]"):
            in_other_group = True
            continue
        if not in_commit_step_runtime or in_other_group:
            continue
        if line in {"Post job cleanup.", "Evaluate and set job outputs"}:
            in_commit_step_runtime = False
            continue
        match = _PUSH_RECEIPT_RE.fullmatch(line)
        if match:
            push_shas.append(match.group(1))
        elif line in _NO_CHANGE_RUNTIME_LINES:
            no_change_seen = True

    if commit_step_count == 0:
        raise UnknownEvidence("Commit and push step receipt is unavailable in the job log")
    if commit_step_count > 1:
        raise UnknownEvidence("Ambiguous commit and push step headers in the job log")
    if len(push_shas) > 1:
        raise UnknownEvidence("Ambiguous push receipts in the commit and push step log")
    if len(push_shas) == 1:
        pushed_sha = push_shas[0]
        if pushed_sha == head_sha:
            raise IneligibleRun("The pushed commit SHA must differ from the parent run head SHA")
        return pushed_sha
    if no_change_seen:
        raise IneligibleRun("The runner round completed without pushing a commit")
    raise UnknownEvidence("Push receipt unavailable in the commit and push step log")


def _verify_ancestry(sha: str, description: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise IneligibleRun(f"Missing or invalid {description} SHA")
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", MERGE, sha], capture_output=True, check=False
    )
    if result.returncode == 1:
        raise IneligibleRun(f"{description} {sha} does not descend from the merge")
    if result.returncode:
        raise UnverifiedAncestry(f"Could not check ancestry of {description} {sha} in the checkout")


def _reusable_workflow(agent: str) -> str:
    return f"{REPO}/.github/workflows/reusable-{agent}-run.yml@main"


def verify_run(evidence: Evidence, agent: str, run_id: int) -> dict[str, str | int]:
    endpoint = f"repos/{REPO}/actions/runs/{run_id}"
    run = evidence.one(endpoint)
    latest_attempt = run.get("run_attempt")
    if type(latest_attempt) is not int or latest_attempt < 1:
        raise IneligibleRun("Missing or invalid run attempt")
    try:
        return _verify_attempt(evidence, agent, run_id, run, endpoint, latest=True)
    except UnknownEvidence as latest_error:
        rejection = latest_error

    for attempt in range(latest_attempt - 1, 0, -1):
        attempt_endpoint = f"{endpoint}/attempts/{attempt}"
        try:
            previous_run = evidence.one(attempt_endpoint)
            if previous_run.get("run_attempt") != attempt:
                raise UnknownEvidence(f"{attempt_endpoint}: returned a different run attempt")
            return _verify_attempt(
                evidence, agent, run_id, previous_run, attempt_endpoint, latest=False
            )
        except IneligibleRun:
            continue
        except UnknownEvidence as exc:
            # If no attempt qualifies, report the first gap in the evidence.
            if isinstance(rejection, IneligibleRun):
                rejection = exc
    raise rejection


def _verify_attempt(
    evidence: Evidence,
    agent: str,
    run_id: int,
    run: dict[str, Any],
    endpoint: str,
    *,
    latest: bool,
) -> dict[str, str | int]:
    run_created_at = _parse_timestamp(run.get("created_at"))
    if run.get("id") != run_id or run_created_at is None or run_created_at <= MERGED_AT:
        raise IneligibleRun("The parent run must have been created after the merge")

    agent_name = agent.capitalize()
    parent = str(run.get("path", "")).partition("@")[0]
    if parent == KEEPALIVE:
        child_name = f"Keepalive next task ({agent_name}) / {agent_name} (keepalive)"
        matching_job = re.compile(re.escape(child_name))
    elif parent == AUTOFIX:
        matching_job = re.compile(r".+ / " + re.escape(f"{agent_name} (autofix)"))
    else:
        raise IneligibleRun("Expected a keepalive or autofix parent workflow")

    reusable = _reusable_workflow(agent)
    references = {
        str(item.get("sha", ""))
        for item in run.get("referenced_workflows") or []
        if item.get("path") == reusable
    }
    if len(references) != 1:
        raise IneligibleRun(f"Expected one resolved SHA for {reusable}")
    reusable_sha = references.pop()

    head_sha = str(run.get("head_sha", ""))
    attempt = run.get("run_attempt")
    jobs = [
        job
        for job in evidence.items(f"{endpoint}/jobs", "jobs")
        if matching_job.fullmatch(job.get("name", ""))
    ]
    if len(jobs) != 1 or jobs[0].get("conclusion") != "success":
        raise IneligibleRun(f"Expected one successful {agent_name} runner job")
    job = jobs[0]
    job_started_at = _parse_timestamp(job.get("started_at"))
    if (
        job.get("run_id") != run_id
        or job.get("head_sha") != head_sha
        or job.get("run_attempt", attempt) != attempt
        or job_started_at is None
        or job_started_at < run_created_at
    ):
        raise IneligibleRun("The job does not match the post-merge parent run and attempt")
    if latest and "run_attempt" not in job and evidence.one(endpoint).get("run_attempt") != attempt:
        raise UnknownEvidence("The parent run was retried while reading its jobs")

    job_created_at = _parse_timestamp(job.get("created_at"))
    if job_created_at is None or not run_created_at <= job_created_at <= job_started_at:
        raise IneligibleRun("The job creation time must fall between parent creation and job start")

    executed_steps = {
        step.get("name") for step in job.get("steps") or [] if step.get("conclusion") == "success"
    }
    if not {"Checkout Workflows run-base action", f"Run {agent_name}"} <= executed_steps:
        raise IneligibleRun("The shared runner checkout and provider step must both succeed")
    if PUSH_STEP_NAME not in executed_steps:
        raise IneligibleRun("The commit and push step must succeed")

    _verify_ancestry(head_sha, "parent commit")
    _verify_ancestry(reusable_sha, "reusable workflow commit")

    job_id = job.get("id")
    if type(job_id) is not int or job_id < 1:
        raise UnknownEvidence("The runner job is missing a valid numeric job ID")
    pushed_sha = _extract_pushed_commit_sha(evidence.job_log(REPO, job_id), head_sha)

    return {
        "run_url": f"https://github.com/{REPO}/actions/runs/{run_id}",
        "created_at": run["created_at"],
        "head_sha": head_sha,
        "pushed_commit_sha": pushed_sha,
        "run_attempt": attempt,
        "job_id": job_id,
        "job_name": job["name"],
        "job_conclusion": job["conclusion"],
        "job_created_at": job["created_at"],
        "job_started_at": job["started_at"],
        "reusable_workflow": reusable,
        "reusable_sha": reusable_sha,
    }


def find_run(
    evidence: Evidence, agent: str, *, exclude_run_ids: Collection[int] = ()
) -> dict[str, str | int]:
    """Find and verify a completed round, preferring the keepalive parent."""
    query = urlencode({"created": f">{MERGED_AT:%Y-%m-%dT%H:%M:%SZ}", "status": "completed"})
    reusable = _reusable_workflow(agent)
    last_rejection = None
    unverified_ancestry = None
    unavailable_candidate = None
    search_errors = []
    for parent in (KEEPALIVE, AUTOFIX):
        workflow = parent.rsplit("/", 1)[-1]
        endpoint = f"repos/{REPO}/actions/workflows/{workflow}/runs?{query}&per_page=100"
        try:
            runs = evidence.items(endpoint, "workflow_runs")
        except UnknownEvidence as exc:
            search_errors.append(str(exc))
            continue
        for run in runs:
            references = run.get("referenced_workflows")
            if (
                run.get("run_attempt", 1) == 1
                and references is not None
                and not any(ref.get("path") == reusable for ref in references)
            ):
                continue
            run_id = run.get("id")
            if type(run_id) is not int:
                raise UnknownEvidence(f"{endpoint}: missing or invalid run ID")
            if run_id in exclude_run_ids:
                continue
            try:
                return verify_run(evidence, agent, run_id)
            except IneligibleRun as exc:
                last_rejection = f"run {run_id}: {exc}"
            except UnverifiedAncestry as exc:
                unverified_ancestry = f"run {run_id}: {exc}"
            except UnknownEvidence as exc:
                unavailable_candidate = f"run {run_id}: {exc}"

    if unavailable_candidate:
        search_errors.append(unavailable_candidate)
    if search_errors:
        details = "\n".join(search_errors)
        raise UnknownEvidence(f"Search incomplete for {agent.capitalize()}.\n{details}")
    if unverified_ancestry:
        raise UnverifiedAncestry(f"No verified {agent.capitalize()} round. {unverified_ancestry}")
    message = f"No qualifying post-merge {agent.capitalize()} round in the returned workflow runs"
    if last_rejection:
        message = f"{message}. Last rejection was {last_rejection}"
    raise UnknownEvidence(message)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("agent", choices=AGENTS)
    parser.add_argument(
        "run_id", type=int, nargs="?", help="GitHub Actions parent run ID (omit to search)"
    )
    parser.add_argument(
        "--exclude-run-id",
        type=int,
        action="append",
        default=[],
        help="Skip a parent run already counted for another agent when searching (repeatable)",
    )
    args = parser.parse_args()
    if args.run_id is not None and args.exclude_run_id:
        parser.error("--exclude-run-id can only be used when searching")
    evidence = Evidence(native_gh_pages)
    try:
        if args.run_id is None:
            result = find_run(evidence, args.agent, exclude_run_ids=set(args.exclude_run_id))
        else:
            result = verify_run(evidence, args.agent, args.run_id)
    except UnknownEvidence as exc:
        target = args.agent if args.run_id is None else f"{args.agent} run {args.run_id}"
        parser.exit(1, f"A3 evidence unavailable for {target}: {exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
