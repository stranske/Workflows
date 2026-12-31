#!/usr/bin/env python3
"""Live Maint 52 paired-wave verifier for Workflows#6115 / PR #6231.

Uses the GitHub REST API (``GITHUB_TOKEN`` / ``GH_TOKEN`` optional) to locate the
newest completed schedule or ``autofix-versions.env`` push run at or after the
#6110 anchor and evaluate whether Prepare, Travel-Plan-Permission, and paired
trip-planner jobs all succeeded.

When a token can read Actions job logs, also checks that
``scripts/pair_dev_pin_wave.py`` advanced ``TPP_PINNED_REF`` and the producer
snapshot or deferred with exit code 3.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any

from scripts import api_client
from scripts import maint52_wave_acceptance as acceptance

DEFAULT_REPO = "stranske/Workflows"
WORKFLOW_FILE = "maint-52-sync-dev-versions.yml"


def _token() -> str | None:
    for key in ("GITHUB_TOKEN", "GH_TOKEN", "WORKFLOWS_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    return None


def _api_json(path: str, *, token: str | None) -> Any:
    if not path.startswith("/"):
        path = f"/{path}"
    return api_client._request_json(
        "GET",
        f"{api_client.GITHUB_API}{path}",
        token,
        None,
    )


def fetch_workflow_runs(
    repo: str,
    *,
    token: str | None,
    per_page: int = 100,
    max_pages: int = 3,
) -> list[dict[str, Any]]:
    runs: list[dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        path = (
            f"/repos/{repo}/actions/workflows/{WORKFLOW_FILE}/runs"
            f"?per_page={per_page}&page={page}"
        )
        payload = _api_json(path, token=token)
        batch = payload.get("workflow_runs") or []
        if not isinstance(batch, list):
            break
        runs.extend(item for item in batch if isinstance(item, dict))
        if len(batch) < per_page:
            break
    return runs


def fetch_run_jobs(repo: str, run_id: int, *, token: str | None) -> list[dict[str, Any]]:
    path = f"/repos/{repo}/actions/runs/{run_id}/jobs?per_page=100"
    payload = _api_json(path, token=token)
    jobs = payload.get("jobs")
    return jobs if isinstance(jobs, list) else []


def fetch_job_log_text(repo: str, job_id: int, *, token: str | None) -> str | None:
    if not token:
        return None
    url = f"{api_client.GITHUB_API}/repos/{repo}/actions/jobs/{job_id}/logs"
    try:
        response = api_client._request_response("GET", url, token, None)
    except RuntimeError:
        return None
    raw = response.content if hasattr(response, "content") else response.text.encode()
    try:
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            parts = [
                archive.read(name).decode("utf-8", errors="replace")
                for name in sorted(archive.namelist())
            ]
        return "\n".join(parts)
    except zipfile.BadZipFile:
        return raw.decode("utf-8", errors="replace")


def evaluate_live_wave(
    *,
    selected_run: dict[str, Any] | None,
    jobs: list[dict[str, Any]],
    pair_job_log: str | None = None,
) -> dict[str, Any]:
    if selected_run is None:
        return {
            "anchor_sha": acceptance.PAIRED_WAVE_ANCHOR_SHA,
            "candidate_run_id": None,
            "live_wave_meets_acceptance": False,
            "job_outcomes": {},
            "pair_job_log_inspection": None,
            "detail": "No completed schedule/push Maint 52 run at or after anchor time.",
        }

    run_id = acceptance.run_database_id(selected_run)
    outcomes = acceptance.live_wave_job_outcomes(jobs)
    meets = acceptance.live_wave_meets_acceptance(
        event=str(selected_run.get("event", "")),
        run_conclusion=selected_run.get("conclusion"),
        jobs=jobs,
    )
    pair_inspection: bool | None = None
    if pair_job_log is not None:
        paired_outcome = outcomes.get(acceptance.PAIR_CONSUMER_JOB)
        if paired_outcome == "success":
            pair_inspection = acceptance.pair_job_log_meets_inspection(pair_job_log)
        elif paired_outcome == "failure":
            pair_inspection = False
        else:
            pair_inspection = None

    detail = (
        "Live wave satisfies Prepare, TPP sync, and paired TPP."
        if meets
        else f"Newest post-anchor live run {run_id} does not meet acceptance "
        f"(conclusion={selected_run.get('conclusion')!r}, outcomes={outcomes})."
    )
    return {
        "anchor_sha": acceptance.PAIRED_WAVE_ANCHOR_SHA,
        "candidate_run_id": run_id,
        "candidate_created_at": acceptance.run_created_at(selected_run),
        "candidate_event": selected_run.get("event"),
        "candidate_conclusion": selected_run.get("conclusion"),
        "live_wave_meets_acceptance": meets,
        "job_outcomes": outcomes,
        "pair_job_log_inspection": pair_inspection,
        "detail": detail,
    }


def build_live_wave_report(
    repo: str,
    *,
    token: str | None,
    run_id: int | None = None,
    pair_log_file: str | None = None,
) -> dict[str, Any]:
    """Build task-1 report using GitHub Actions REST (same fields as ``gh run list/view``)."""
    runs = fetch_workflow_runs(repo, token=token)
    newest_post_anchor = acceptance.first_live_wave_run_after_anchor(runs)
    candidate: dict[str, Any] | None = None
    if run_id is None:
        jobs_by_run_id: dict[int, list[dict[str, Any]]] = {}
        for run in sorted(
            acceptance.post_anchor_live_runs(runs),
            key=acceptance.run_created_at,
        ):
            if run.get("conclusion") != "success":
                continue
            run_id_probe = acceptance.run_database_id(run)
            if run_id_probe is None:
                continue
            jobs_by_run_id[run_id_probe] = fetch_run_jobs(repo, run_id_probe, token=token)
        candidate = acceptance.accepting_live_wave_run_after_anchor(
            runs, jobs_for_run=jobs_by_run_id
        )
    else:
        candidate = newest_post_anchor

    selected_run = candidate if candidate is not None else newest_post_anchor
    inspect_run_id = run_id
    if inspect_run_id is None and selected_run is not None:
        inspect_run_id = acceptance.run_database_id(selected_run)
    if (
        inspect_run_id is not None
        and candidate is not None
        and acceptance.run_database_id(candidate) != inspect_run_id
    ):
        selected_run = next(
            (run for run in runs if acceptance.run_database_id(run) == inspect_run_id),
            selected_run,
        )

    post_anchor_live = acceptance.post_anchor_live_runs(runs)
    gh_run_list = acceptance.runs_as_gh_run_list_json(post_anchor_live)

    if inspect_run_id is None:
        report = evaluate_live_wave(selected_run=None, jobs=[], pair_job_log=None)
        report["inspected_run_id"] = None
        report["newest_post_anchor_run_id"] = None
        report["accepting_run_id"] = None
        report["gh_run_list_post_anchor_live"] = gh_run_list
        report["blocking_context"] = acceptance.live_wave_blocking_context(report)
        return report

    jobs = fetch_run_jobs(repo, inspect_run_id, token=token)
    pair_log: str | None = None
    if pair_log_file:
        pair_log = Path(pair_log_file).read_text(encoding="utf-8")
    else:
        for job in jobs:
            if job.get("name") == acceptance.PAIR_CONSUMER_JOB:
                job_id = job.get("id")
                if isinstance(job_id, int):
                    pair_log = fetch_job_log_text(repo, job_id, token=token)
                break

    report = evaluate_live_wave(selected_run=selected_run, jobs=jobs, pair_job_log=pair_log)
    report["inspected_run_id"] = inspect_run_id
    if newest_post_anchor is not None:
        report["newest_post_anchor_run_id"] = acceptance.run_database_id(newest_post_anchor)
    report["accepting_run_id"] = (
        acceptance.run_database_id(candidate) if candidate is not None else None
    )
    report["gh_run_list_post_anchor_live"] = gh_run_list
    report["blocking_context"] = acceptance.live_wave_blocking_context(report)
    return report


def format_task1_evidence_markdown(
    report: dict[str, Any],
    *,
    repo: str = DEFAULT_REPO,
) -> str:
    """Markdown summary matching ``gh run list`` + ``gh run view --json jobs`` evidence."""
    inspected = report.get("inspected_run_id")
    accepting = report.get("accepting_run_id")
    newest = report.get("newest_post_anchor_run_id")
    outcomes = report.get("job_outcomes") or {}
    outcome_lines = "\n".join(f"  - {name}: {value}" for name, value in outcomes.items())
    gh_list = (
        f"gh run list -R {repo} --workflow {WORKFLOW_FILE} "
        "--limit 20 --json databaseId,conclusion,event,headSha,createdAt"
    )
    gh_view = (
        f"gh run view {inspected} -R {repo} --json jobs"
        if inspected is not None
        else f"gh run view <run_id> -R {repo} --json jobs"
    )
    blocking = report.get("blocking_context")
    parts = [
        "### Maint 52 task-1 live wave evidence",
        "",
        f"- Anchor SHA: `{report.get('anchor_sha', acceptance.PAIRED_WAVE_ANCHOR_SHA)}`",
        f"- Newest post-anchor live run: `{newest}`",
        f"- Inspected run: `{inspected}`",
        f"- Accepting run (earliest full success): `{accepting}`",
        f"- **live_wave_meets_acceptance:** `{report.get('live_wave_meets_acceptance')}`",
        "",
        report.get("detail", ""),
        "",
    ]
    if blocking:
        parts.extend(["**Blocking context:**", blocking, ""])
    if outcome_lines:
        parts.extend(["**Core job outcomes (inspected run):**", outcome_lines, ""])
    gh_rows = report.get("gh_run_list_post_anchor_live")
    if isinstance(gh_rows, list) and gh_rows:
        parts.extend(
            [
                "**Post-anchor live runs (`gh run list` shape):**",
                "```json",
                json.dumps(gh_rows, indent=2),
                "```",
                "",
            ]
        )
    pair_log = report.get("pair_job_log_inspection")
    if pair_log is not None:
        parts.append(f"- **pair_job_log_inspection:** `{pair_log}`")
        parts.append("")
    parts.extend(
        [
            "**Equivalent `gh` commands:**",
            "```bash",
            gh_list,
            gh_view,
            "```",
        ]
    )
    return "\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--run-id", type=int, default=None, help="Override run to inspect")
    parser.add_argument(
        "--pair-log-file",
        type=str,
        default=None,
        help="Local paired-job log (e.g. from gh run view --log) for task-2 inspection",
    )
    parser.add_argument("--json", action="store_true", help="Print full report JSON")
    parser.add_argument(
        "--markdown",
        action="store_true",
        help="Print task-1 evidence markdown (gh run list/view equivalent)",
    )
    args = parser.parse_args(argv)

    token = _token()
    report = build_live_wave_report(
        args.repo,
        token=token,
        run_id=args.run_id,
        pair_log_file=args.pair_log_file,
    )
    if args.json:
        print(json.dumps(report, indent=2))
    elif args.markdown:
        print(format_task1_evidence_markdown(report, repo=args.repo))
    else:
        print(report["detail"])
        if report["pair_job_log_inspection"] is False:
            print(
                "Paired job log does not show TPP pin advance or defer (co-resolves alone is not task-2 evidence).",
                file=sys.stderr,
            )

    if not report["live_wave_meets_acceptance"]:
        return 1
    if report["pair_job_log_inspection"] is False:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
