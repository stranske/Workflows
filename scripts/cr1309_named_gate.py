"""Verify Counter_Risk#1309 ``Python CI / lint-ruff`` named gate (#5816).

Maint 68 must re-ship past the #5823 naming fix before the open sync PR clears consumer
Ruff on Gate. This module queries the public GitHub API for the PR head check and
optionally validates sync-core classification of the lint annotations.

CLI::

    python -m scripts.cr1309_named_gate
    python -m scripts.cr1309_named_gate --json
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts import api_client, dr196_named_gate
from scripts import sync_core_counter_risk_ruff_finding as cr1309_classifier
from scripts.api_client import request_json_once

COUNTER_RISK = "stranske/Counter_Risk"
COUNTER_RISK_PR = 1309
LINT_RUFF_CHECK_NAME = "Python CI / lint-ruff"
# Workflows revision merged on main with the consumer N816/N806 naming fix (#5823).
ISSUE_5816_FIX_SOURCE_SHA = "ff420d410daabbac518f04642d76acb7646adf5d"
ISSUE_5816_FIX_SOURCE_PREFIX = ISSUE_5816_FIX_SOURCE_SHA[:8]
STALE_CR1309_SOURCE_SHA = "a6ba22107f981e9531d41c71fbf39ae9530e3279"
# Head bound before Maint 68 canary promotion regenerates the open sync PR (#5816).
PRE_REGENERATION_HEAD_SHA = "e2ecd5ad9cb8f1d8893b8517037acfff3584a288"
CR1309_RED_LINT_RUFF_JOB_ID = "148071850084"
TRIP_PLANNER_CANARY_PR = 2098
TRIP_PLANNER_CANARY_HEAD_SHA = "9e8453a50a05ca30e9907861976c48a258ae50ce"
# Bound from Workflows#5850 merge: Maint 68/71 must not run again before CR1309 regenerates.
WORKFLOWS_5850_MERGED_AT = "2026-12-09T20:51:04Z"
PINNED_MAINT_68_RUN_ID = 48353652101
PINNED_MAINT_71_RUN_ID = 48354158255
WORKFLOWS_REPO = "stranske/Workflows"


def verify_pre_promotion_fleet_pins(token: str | None = None) -> None:
    """Fail when the #5816 pre-promotion fleet canary or maint sync cadence has advanced."""
    auth = token or _github_token()
    trip_planner = api_client.fetch_pull_request(
        "stranske/trip-planner", TRIP_PLANNER_CANARY_PR, auth
    )
    canary_head = trip_planner["head"]["sha"]
    if canary_head.lower() != TRIP_PLANNER_CANARY_HEAD_SHA.lower():
        raise AssertionError(
            "trip-planner canary head moved before Counter_Risk#1309 regeneration: "
            f"expected {TRIP_PLANNER_CANARY_HEAD_SHA}, got {canary_head}"
        )
    owner, repo = WORKFLOWS_REPO.split("/", 1)
    for workflow_file, pinned_run_id in (
        ("maint-68-sync-consumer-repos.yml", PINNED_MAINT_68_RUN_ID),
        ("maint-71-merge-sync-prs.yml", PINNED_MAINT_71_RUN_ID),
    ):
        payload = request_json_once(
            "GET",
            f"/repos/{owner}/{repo}/actions/workflows/{workflow_file}/runs?per_page=5",
            auth,
        )
        runs = payload.get("workflow_runs") or []
        if not runs:
            raise AssertionError(f"no workflow runs returned for {workflow_file}")
        if runs[0]["id"] != pinned_run_id:
            raise AssertionError(
                f"latest {workflow_file} run moved before CR1309 promotion: "
                f"expected {pinned_run_id}, got {runs[0]['id']}"
            )
        newer = [run for run in runs if run.get("created_at", "") > WORKFLOWS_5850_MERGED_AT]
        if newer:
            ids = ", ".join(str(run["id"]) for run in newer)
            raise AssertionError(
                f"{workflow_file} ran after Workflows#5850 merge "
                f"({WORKFLOWS_5850_MERGED_AT}): {ids}"
            )


def maint68_resync_hint() -> str:
    """Operator-facing next step while the open sync PR still ships pre-#5823 sources."""
    return (
        "Dispatch Maint 68 (maint-68-sync-consumer-repos.yml) with "
        f"repos={COUNTER_RISK} and scope_head_sha at or after "
        f"{ISSUE_5816_FIX_SOURCE_SHA} so sync PR #{COUNTER_RISK_PR} regenerates."
    )


@dataclass(frozen=True)
class Cr1309LintRuffGate:
    pr_number: int
    head_sha: str
    source_sha: str | None
    check_run_id: int | None
    conclusion: str | None
    status: str | None
    sync_core_reports_finding: bool
    source_is_post_fix: bool
    pr_state: str | None = None

    @property
    def head_regenerated(self) -> bool:
        return self.head_sha.lower() != PRE_REGENERATION_HEAD_SHA.lower()

    @property
    def lint_ruff_named_gate_passed(self) -> bool:
        """``Python CI / lint-ruff`` success without the #5816 N816/N806 job-log fingerprint."""
        return (
            self.conclusion == "success"
            and self.status == "completed"
            and not self.sync_core_reports_finding
        )

    @property
    def resync_metadata_pending(self) -> bool:
        return not self.source_is_post_fix

    @property
    def cleared(self) -> bool:
        return self.head_regenerated and self.lint_ruff_named_gate_passed

    @property
    def post_promotion_acceptance_met(self) -> bool:
        """Acceptance for Workflows#5816 after canary promotion regenerates Counter_Risk#1309."""
        return self.cleared and not self.sync_core_reports_finding


def sync_core_should_report_cr1309_finding(gate: Cr1309LintRuffGate) -> bool:
    """Mirror the sync-core shipment round: quote N816/N806 while lint-ruff is red."""
    return gate.sync_core_reports_finding


def source_is_post_fix(source_sha: str | None, *, repo_root: Path | None = None) -> bool:
    if not source_sha:
        return False
    if source_sha.startswith(ISSUE_5816_FIX_SOURCE_PREFIX):
        return True
    if source_sha == STALE_CR1309_SOURCE_SHA:
        return False
    root = repo_root or Path(__file__).resolve().parents[1]
    check = subprocess.run(
        ["git", "merge-base", "--is-ancestor", ISSUE_5816_FIX_SOURCE_SHA, source_sha],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return check.returncode == 0


def fetch_cr1309_lint_ruff_gate() -> Cr1309LintRuffGate:
    owner, repo = COUNTER_RISK.split("/", 1)
    token = _github_token()
    pull = api_client.fetch_pull_request(COUNTER_RISK, COUNTER_RISK_PR, token)
    head_sha = pull["head"]["sha"]
    source_sha = dr196_named_gate.parse_source_sha(pull.get("body") or "")

    checks = api_client.fetch_commit_check_runs(owner, repo, head_sha, token)
    lint_run = next(
        (run for run in checks.get("check_runs", []) if run.get("name") == LINT_RUFF_CHECK_NAME),
        None,
    )
    annotations: list[dict[str, Any]] = []
    if lint_run and lint_run.get("id"):
        annotations = api_client.fetch_check_run_annotations(
            owner, repo, int(lint_run["id"]), token
        )

    pseudo_log = dr196_named_gate.annotations_to_github_log(annotations)
    return Cr1309LintRuffGate(
        pr_number=COUNTER_RISK_PR,
        head_sha=head_sha,
        source_sha=source_sha,
        check_run_id=lint_run.get("id") if lint_run else None,
        conclusion=lint_run.get("conclusion") if lint_run else None,
        status=lint_run.get("status") if lint_run else None,
        sync_core_reports_finding=cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(
            pseudo_log
        ),
        source_is_post_fix=source_is_post_fix(
            source_sha, repo_root=Path(__file__).resolve().parents[1]
        ),
        pr_state=pull.get("state"),
    )


def _github_token() -> str | None:
    for key in ("GITHUB_TOKEN", "GH_TOKEN", "WORKFLOWS_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Exit 0 when stranske/Counter_Risk#1309 lint-ruff is cleared after "
            "re-sync past the #5823 naming fix and the PR head regenerates."
        )
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print gate state as JSON on stdout (exit code still reflects clearance)",
    )
    args = parser.parse_args(argv)
    try:
        gate = fetch_cr1309_lint_ruff_gate()
    except (urllib.error.URLError, OSError, RuntimeError) as exc:
        print(f"cr1309-named-gate: GitHub API error: {exc}", file=sys.stderr)
        return 2

    payload = {
        "cleared": gate.cleared,
        "post_promotion_acceptance_met": gate.post_promotion_acceptance_met,
        "lint_ruff_named_gate_passed": gate.lint_ruff_named_gate_passed,
        "head_regenerated": gate.head_regenerated,
        "pre_regeneration_head_sha": PRE_REGENERATION_HEAD_SHA,
        "pr_number": gate.pr_number,
        "pr_state": gate.pr_state,
        "head_sha": gate.head_sha,
        "source_sha": gate.source_sha,
        "lint_ruff_check": {
            "id": gate.check_run_id,
            "status": gate.status,
            "conclusion": gate.conclusion,
        },
        "sync_core_reports_finding": gate.sync_core_reports_finding,
        "sync_core_should_report_finding": sync_core_should_report_cr1309_finding(gate),
        "source_is_post_fix": gate.source_is_post_fix,
        "resync_metadata_pending": gate.resync_metadata_pending,
        "maint68_resync_hint": (
            maint68_resync_hint() if gate.resync_metadata_pending or not gate.cleared else None
        ),
    }
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif gate.post_promotion_acceptance_met:
        print("cleared: Counter_Risk#1309 Python CI / lint-ruff after regeneration")
    else:
        print(
            "pending: Counter_Risk#1309 lint-ruff "
            f"conclusion={gate.conclusion!r} head_regenerated={gate.head_regenerated} "
            f"sync_core_finding={gate.sync_core_reports_finding}",
            file=sys.stderr,
        )
        print(maint68_resync_hint(), file=sys.stderr)
    return 0 if gate.post_promotion_acceptance_met else 1


if __name__ == "__main__":
    raise SystemExit(main())
