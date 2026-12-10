"""Verify trip-planner#2098 ``Python CI / python 3.15`` named gate (#5848 / #5859).

Maint 68 must skip ``backplane-conformance.yml`` and ``ci-python-versions.env`` for
trip-planner (Workflows#5850) before the open sync PR can pass the backplane conformance
test on Python 3.15.

CLI::

    python -m scripts.tp2098_named_gate
    python -m scripts.tp2098_named_gate --json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
from dataclasses import dataclass
from pathlib import Path

from scripts import api_client, dr196_named_gate
from scripts import sync_core_trip_planner_backplane_finding as tp2098_classifier

TRIP_PLANNER = "stranske/trip-planner"
TRIP_PLANNER_PR = 2098
PYTHON_315_CHECK_NAME = "Python CI / python 3.15"
WORKFLOWS_5850_MERGE_SHA = "08dda16088d7ccb13e8f6be627efa8cb314d84d2"
WORKFLOWS_5850_MERGE_PREFIX = WORKFLOWS_5850_MERGE_SHA[:8]
# Head bound before Maint 68 regenerates without the #5850 skip_repos fix.
PRE_REGENERATION_HEAD_SHA = "82245126f9e8b6476c561ce075cd3ca48c0ca984"
TP2098_RED_PYTHON_315_JOB_ID = 148385222734
SKIP_SYNC_PATHS = (
    ".github/workflows/backplane-conformance.yml",
    ".github/workflows/ci-python-versions.env",
)


@dataclass(frozen=True)
class Tp2098Python315Gate:
    pr_number: int
    head_sha: str
    source_sha: str | None
    check_run_id: int | None
    conclusion: str | None
    status: str | None
    sync_core_reports_finding: bool
    source_is_post_fix: bool
    pr_state: str | None = None
    skipped_shipment_paths_absent_from_diff: bool | None = None

    @property
    def head_regenerated(self) -> bool:
        return self.head_sha.lower() != PRE_REGENERATION_HEAD_SHA.lower()

    @property
    def python_315_named_gate_passed(self) -> bool:
        return (
            self.conclusion == "success"
            and self.status == "completed"
            and not self.sync_core_reports_finding
        )

    @property
    def resync_metadata_pending(self) -> bool:
        return not self.source_is_post_fix

    @property
    def post_merge_acceptance_met(self) -> bool:
        """Acceptance for #5859 once regeneration preserves 3.15 pins and the named gate is green."""
        return (
            self.python_315_named_gate_passed
            and self.skipped_shipment_paths_absent_from_diff is True
            and (self.pr_state == "MERGED" or self.head_regenerated)
        )


def sync_core_should_report_tp2098_finding(gate: Tp2098Python315Gate) -> bool:
    return gate.sync_core_reports_finding


def _actions_job_id_from_check_run(check_run: dict[str, object]) -> int | None:
    details_url = str(check_run.get("details_url") or "")
    match = re.search(r"/actions/runs/\d+/job/(\d+)", details_url)
    if match:
        return int(match.group(1))
    external_id = check_run.get("external_id")
    if external_id is not None and str(external_id).isdigit():
        return int(external_id)
    return None


def _annotations_establish_tp2098_finding(annotations: list[dict[str, object]]) -> bool:
    pseudo_log = dr196_named_gate.annotations_to_github_log(annotations)
    if not pseudo_log.strip():
        return False
    return tp2098_classifier.reports_trip_planner_python_315_backplane_finding(pseudo_log)


def _python_315_job_log_excerpt(
    owner: str,
    repo: str,
    check_run: dict[str, object],
    annotations: list[dict[str, object]],
    token: str | None,
) -> tuple[str, bool]:
    log_excerpt = dr196_named_gate.annotations_to_github_log(annotations)
    if log_excerpt.strip() and _annotations_establish_tp2098_finding(annotations):
        return log_excerpt, True
    if check_run.get("conclusion") != "failure":
        return log_excerpt, bool(log_excerpt.strip())
    job_id = _actions_job_id_from_check_run(check_run)
    if job_id is None:
        return log_excerpt, False
    try:
        job_log = api_client.fetch_actions_job_log(owner, repo, job_id, token)
    except RuntimeError:
        return log_excerpt, False
    if not job_log.strip():
        return log_excerpt, False
    return job_log, True


def _sync_core_reports_tp2098_finding(
    log_excerpt: str, *, conclusion: str | None, log_known: bool
) -> bool:
    if conclusion == "failure" and not log_known:
        return True
    return tp2098_classifier.reports_trip_planner_python_315_backplane_finding(log_excerpt)


def source_is_post_fix(source_sha: str | None, *, repo_root: Path | None = None) -> bool:
    ancestry = source_post_fix_ancestry(source_sha, repo_root=repo_root)
    return ancestry is True


def source_post_fix_ancestry(
    source_sha: str | None, *, repo_root: Path | None = None
) -> bool | None:
    """True when post-#5850, False when pre-fix, None when local history is incomplete."""
    if not source_sha:
        return False
    if source_sha.startswith(WORKFLOWS_5850_MERGE_PREFIX):
        return True
    root = repo_root or Path(__file__).resolve().parents[1]
    verify = subprocess.run(
        ["git", "cat-file", "-e", f"{source_sha}^{{commit}}"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if verify.returncode != 0:
        return None
    check = subprocess.run(
        ["git", "merge-base", "--is-ancestor", WORKFLOWS_5850_MERGE_SHA, source_sha],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if check.returncode == 0:
        return True
    if check.returncode == 1:
        return False
    return None


def _pr_diff_paths(owner: str, repo: str, pr_number: int, token: str | None) -> set[str] | None:
    paths: set[str] = set()
    page = 1
    while True:
        payload = api_client.request_json_once(
            "GET",
            f"/repos/{owner}/{repo}/pulls/{pr_number}/files?per_page=100&page={page}",
            token,
        )
        if not isinstance(payload, list):
            return None
        paths.update(str(item.get("filename") or "") for item in payload)
        if len(payload) < 100:
            break
        page += 1
    return paths


def fetch_tp2098_python_315_gate() -> Tp2098Python315Gate:
    owner, repo = TRIP_PLANNER.split("/", 1)
    token = _github_token()
    pull = api_client.fetch_pull_request(TRIP_PLANNER, TRIP_PLANNER_PR, token)
    head_sha = pull["head"]["sha"]
    source_sha = dr196_named_gate.parse_source_sha(pull.get("body") or "")

    checks = api_client.fetch_commit_check_runs(owner, repo, head_sha, token)
    python_run = next(
        (run for run in checks.get("check_runs", []) if run.get("name") == PYTHON_315_CHECK_NAME),
        None,
    )
    log_excerpt = ""
    log_known = True
    if python_run and python_run.get("id"):
        annotations = api_client.fetch_check_run_annotations(
            owner, repo, int(python_run["id"]), token
        )
        log_excerpt, log_known = _python_315_job_log_excerpt(
            owner, repo, python_run, annotations, token
        )

    diff_paths = _pr_diff_paths(owner, repo, TRIP_PLANNER_PR, token)
    skipped_absent = (
        all(path not in diff_paths for path in SKIP_SYNC_PATHS)
        if diff_paths is not None
        else None
    )

    return Tp2098Python315Gate(
        pr_number=TRIP_PLANNER_PR,
        head_sha=head_sha,
        source_sha=source_sha,
        check_run_id=python_run.get("id") if python_run else None,
        conclusion=python_run.get("conclusion") if python_run else None,
        status=python_run.get("status") if python_run else None,
        sync_core_reports_finding=_sync_core_reports_tp2098_finding(
            log_excerpt,
            conclusion=python_run.get("conclusion") if python_run else None,
            log_known=log_known,
        ),
        source_is_post_fix=source_is_post_fix(
            source_sha, repo_root=Path(__file__).resolve().parents[1]
        ),
        pr_state=pull.get("state"),
        skipped_shipment_paths_absent_from_diff=skipped_absent,
    )


def _github_token() -> str | None:
    for key in ("GITHUB_TOKEN", "GH_TOKEN", "WORKFLOWS_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    return None


def maint68_resync_hint() -> str:
    return (
        "Dispatch Maint 68 (maint-68-sync-consumer-repos.yml) with "
        f"repos={TRIP_PLANNER} and scope_head_sha at or after "
        f"{WORKFLOWS_5850_MERGE_SHA} so sync PR #{TRIP_PLANNER_PR} regenerates "
        "without overwriting trip-planner Python 3.15 pin surfaces."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Exit 0 when stranske/trip-planner#2098 Python CI / python 3.15 is cleared "
            "after re-sync past the #5850 skip_repos fix."
        )
    )
    parser.add_argument("--json", action="store_true", help="Print gate JSON on stdout")
    args = parser.parse_args(argv)
    try:
        gate = fetch_tp2098_python_315_gate()
    except (urllib.error.URLError, OSError, RuntimeError) as exc:
        print(f"tp2098-named-gate: GitHub API error: {exc}", file=sys.stderr)
        return 2

    payload = {
        "post_merge_acceptance_met": gate.post_merge_acceptance_met,
        "python_315_named_gate_passed": gate.python_315_named_gate_passed,
        "head_regenerated": gate.head_regenerated,
        "pre_regeneration_head_sha": PRE_REGENERATION_HEAD_SHA,
        "pr_number": gate.pr_number,
        "pr_state": gate.pr_state,
        "head_sha": gate.head_sha,
        "source_sha": gate.source_sha,
        "python_315_check": {
            "id": gate.check_run_id,
            "status": gate.status,
            "conclusion": gate.conclusion,
        },
        "skipped_shipment_paths_absent_from_diff": gate.skipped_shipment_paths_absent_from_diff,
        "skip_sync_paths": list(SKIP_SYNC_PATHS),
        "sync_core_reports_finding": gate.sync_core_reports_finding,
        "sync_core_should_report_finding": sync_core_should_report_tp2098_finding(gate),
        "source_is_post_fix": gate.source_is_post_fix,
        "resync_metadata_pending": gate.resync_metadata_pending,
        "maint68_resync_hint": (
            maint68_resync_hint()
            if gate.resync_metadata_pending or not gate.python_315_named_gate_passed
            else None
        ),
    }
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif gate.post_merge_acceptance_met:
        print("cleared: trip-planner#2098 Python CI / python 3.15 after regeneration")
    else:
        print(
            "pending: trip-planner#2098 python 3.15 "
            f"conclusion={gate.conclusion!r} head_regenerated={gate.head_regenerated} "
            f"sync_core_finding={gate.sync_core_reports_finding}",
            file=sys.stderr,
        )
        print(maint68_resync_hint(), file=sys.stderr)
    return 0 if gate.post_merge_acceptance_met else 1


if __name__ == "__main__":
    raise SystemExit(main())
