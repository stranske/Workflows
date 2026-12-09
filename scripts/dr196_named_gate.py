"""Verify the Deliverable-Render#196 ``python ci / lint-ruff`` named gate (#5811).

Maint 68 must re-ship past the #5819 naming fix before the open sync PR clears consumer
Ruff. This module queries the public GitHub API for the PR head check and optionally
validates sync-core classification of the lint annotations.

CLI::

    python -m scripts.dr196_named_gate
    python -m scripts.dr196_named_gate --json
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
from typing import Any

from scripts import api_client
from scripts import sync_core_consumer_ruff_finding as dr196_classifier

DELIVERABLE_RENDER = "stranske/Deliverable-Render"
DELIVERABLE_RENDER_PR = 196
LINT_RUFF_CHECK_NAME = "python ci / lint-ruff"
# Workflows revision that carries the consumer N816/N806 naming fix (#5819).
ISSUE_5811_FIX_SOURCE_SHA = "ee72a0d91d318786dce3908f104766a2f7928ccc"
ISSUE_5811_FIX_SOURCE_PREFIX = ISSUE_5811_FIX_SOURCE_SHA[:8]
STALE_DR196_SOURCE_SHA = "a6ba22107f981e9531d41c71fbf39ae9530e3279"
_SOURCE_SHA_RE = re.compile(r"\*\*Source SHA:\*\*\s*`([0-9a-f]{40})`", re.IGNORECASE)


def maint68_resync_hint() -> str:
    """Operator-facing next step while the open sync PR still ships pre-#5819 sources."""
    return (
        "Dispatch Maint 68 (maint-68-sync-consumer-repos.yml) with "
        f"repos={DELIVERABLE_RENDER} and scope_head_sha at or after "
        f"{ISSUE_5811_FIX_SOURCE_SHA} so sync PR #{DELIVERABLE_RENDER_PR} regenerates."
    )


@dataclass(frozen=True)
class Dr196LintRuffGate:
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
    def lint_ruff_named_gate_passed(self) -> bool:
        """``python ci / lint-ruff`` success without the #5811 N816 job-log fingerprint."""
        return (
            self.conclusion == "success"
            and self.status == "completed"
            and not self.sync_core_reports_finding
        )

    @property
    def resync_metadata_pending(self) -> bool:
        """PR body Source SHA still records a pre-#5819 Workflows revision."""
        return not self.source_is_post_fix

    @property
    def cleared(self) -> bool:
        return self.lint_ruff_named_gate_passed


def sync_core_should_report_dr196_finding(gate: Dr196LintRuffGate) -> bool:
    """Mirror the sync-core shipment round: quote the N816 fingerprint while lint-ruff is red."""
    return gate.sync_core_reports_finding


def _github_token() -> str | None:
    for key in ("GITHUB_TOKEN", "GH_TOKEN", "WORKFLOWS_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    return None


def parse_source_sha(pr_body: str) -> str | None:
    match = _SOURCE_SHA_RE.search(pr_body)
    return match.group(1).lower() if match else None


def source_is_post_fix(source_sha: str | None, *, repo_root: Path | None = None) -> bool:
    if not source_sha:
        return False
    if source_sha.startswith(ISSUE_5811_FIX_SOURCE_PREFIX):
        return True
    if source_sha == STALE_DR196_SOURCE_SHA:
        return False
    root = repo_root or Path(__file__).resolve().parents[1]
    check = subprocess.run(
        ["git", "merge-base", "--is-ancestor", ISSUE_5811_FIX_SOURCE_SHA, source_sha],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return check.returncode == 0


def annotations_to_github_log(annotations: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for entry in annotations:
        path = entry.get("path") or ""
        message = entry.get("message") or ""
        if not path.endswith(".py") or not message:
            continue
        lines.append(f"::error file={path}::{message}")
    return "\n".join(lines) + ("\n" if lines else "")


def fetch_dr196_lint_ruff_gate() -> Dr196LintRuffGate:
    owner, repo = DELIVERABLE_RENDER.split("/", 1)
    token = _github_token()
    pull = api_client.fetch_pull_request(DELIVERABLE_RENDER, DELIVERABLE_RENDER_PR, token)
    head_sha = pull["head"]["sha"]
    source_sha = parse_source_sha(pull.get("body") or "")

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

    pseudo_log = annotations_to_github_log(annotations)
    return Dr196LintRuffGate(
        pr_number=DELIVERABLE_RENDER_PR,
        head_sha=head_sha,
        source_sha=source_sha,
        check_run_id=lint_run.get("id") if lint_run else None,
        conclusion=lint_run.get("conclusion") if lint_run else None,
        status=lint_run.get("status") if lint_run else None,
        sync_core_reports_finding=dr196_classifier.reports_dr196_check_deliberate_break_n816(
            pseudo_log
        ),
        source_is_post_fix=source_is_post_fix(
            source_sha, repo_root=Path(__file__).resolve().parents[1]
        ),
        pr_state=pull.get("state"),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Exit 0 when stranske/Deliverable-Render#196 lint-ruff is cleared after "
            "re-sync past the #5819 naming fix."
        )
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print gate state as JSON on stdout (exit code still reflects clearance)",
    )
    args = parser.parse_args(argv)
    try:
        gate = fetch_dr196_lint_ruff_gate()
    except (urllib.error.URLError, OSError, RuntimeError) as exc:
        print(f"dr196-named-gate: GitHub API error: {exc}", file=sys.stderr)
        return 2

    payload = {
        "cleared": gate.cleared,
        "lint_ruff_named_gate_passed": gate.lint_ruff_named_gate_passed,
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
        "sync_core_should_report_finding": sync_core_should_report_dr196_finding(gate),
        "source_is_post_fix": gate.source_is_post_fix,
        "resync_metadata_pending": gate.resync_metadata_pending,
        "maint68_resync_hint": (
            maint68_resync_hint() if gate.resync_metadata_pending or not gate.cleared else None
        ),
    }
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif gate.cleared:
        print("cleared: Deliverable-Render#196 python ci / lint-ruff")
        if gate.resync_metadata_pending:
            print(
                "note: sync PR Source SHA metadata still pre-#5819; " "Maint 68 resync recommended",
                file=sys.stderr,
            )
            print(maint68_resync_hint(), file=sys.stderr)
    else:
        print(
            "pending: Deliverable-Render#196 lint-ruff "
            f"conclusion={gate.conclusion!r} source_sha={gate.source_sha!r} "
            f"sync_core_finding={gate.sync_core_reports_finding}",
            file=sys.stderr,
        )
        print(maint68_resync_hint(), file=sys.stderr)
    return 0 if gate.cleared else 1


if __name__ == "__main__":
    raise SystemExit(main())
