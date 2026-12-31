#!/usr/bin/env python3
"""Verify sync-core clearance for Counter_Risk#1309 lint-ruff.

Issue #6836: require post-regeneration sync-core round, not lint-only clearance.
Replaces the consolidated per-PR gate script for CR1309 sync-core clearance.
Named-gate success on a regenerated head is necessary but not sufficient: clearance also
requires the first completed sync-core classification round after regeneration (5852
acceptance).

CLI::

    python -m scripts.consumer_sync.counter_risk_ruff_sync_core_clearance
    python -m scripts.consumer_sync.counter_risk_ruff_sync_core_clearance --json
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts import api_client, sync_pr_named_gate
from scripts import sync_core_counter_risk_ruff_finding as cr1309_classifier
from scripts.consumer_sync.classify_sync_core_handoff import (
    _is_sync_core_handoff,
    extract_sync_core_handoff_head_sha,
    extract_sync_core_handoff_round,
    handoff_body_cites_consumer_issue,
    list_sync_core_handoff_rows,
)

WORKFLOWS_ISSUE = 5816
WORKFLOWS_REPO = "stranske/Workflows"
COUNTER_RISK = "stranske/Counter_Risk"
COUNTER_RISK_PR = 1309
COUNTER_RISK_ISSUE = "stranske/Counter_Risk#1309"
LINT_RUFF_CHECK_NAME = "Python CI / lint-ruff"
ISSUE_5816_FIX_SOURCE_SHA = "ff420d410daabbac518f04642d76acb7646adf5d"
STALE_CR1309_SOURCE_SHA = "a6ba22107f981e9531d41c71fbf39ae9530e3279"
PRE_REGENERATION_HEAD_SHA = "e2ecd5ad9cb8f1d8893b8517037acfff3584a288"
REPO_ROOT = Path(__file__).resolve().parents[2]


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
        return (
            self.conclusion == "success"
            and self.status == "completed"
            and not self.sync_core_reports_finding
        )

    @property
    def cleared(self) -> bool:
        return self.head_regenerated and self.lint_ruff_named_gate_passed

    @property
    def post_promotion_acceptance_met(self) -> bool:
        return self.cleared and not self.sync_core_reports_finding


def _heads_match(left: str, right: str) -> bool:
    a = left.lower()
    b = right.lower()
    return a == b or a.startswith(b) or b.startswith(a)


def sync_core_should_report_cr1309_finding(gate: Cr1309LintRuffGate) -> bool:
    return gate.sync_core_reports_finding


def _counter_risk_handoff_bodies(comments: Sequence[Mapping[str, Any]]) -> list[str]:
    bodies: list[str] = []
    for comment in comments:
        body = str(comment.get("body") or "")
        if _is_sync_core_handoff(body) and handoff_body_cites_consumer_issue(
            body, COUNTER_RISK_ISSUE
        ):
            bodies.append(body)
    return bodies


def _latest_round_id(comments: Sequence[Mapping[str, Any]]) -> str | None:
    rounds: list[str] = []
    for comment in comments:
        body = str(comment.get("body") or "")
        if not _is_sync_core_handoff(body):
            continue
        round_id = extract_sync_core_handoff_round(body)
        if round_id:
            rounds.append(round_id)
    return max(rounds) if rounds else None


def first_post_regeneration_sync_core_round_cleared(
    comments: Sequence[Mapping[str, Any]],
    *,
    head_sha: str,
    pre_regeneration_head_sha: str,
) -> tuple[bool, str | None]:
    """Whether a completed sync-core round after regeneration cleared Counter_Risk#1309."""
    cr_bodies = _counter_risk_handoff_bodies(comments)
    if not cr_bodies:
        return False, None

    def _round_for_body(body: str) -> str:
        return extract_sync_core_handoff_round(body) or ""

    latest_cr = max(cr_bodies, key=_round_for_body)
    latest_cr_round = extract_sync_core_handoff_round(latest_cr)

    for body in cr_bodies:
        cited_head = extract_sync_core_handoff_head_sha(body)
        if cited_head is None or not _heads_match(cited_head, head_sha):
            continue
        if cr1309_classifier.reports_counter_risk_lint_ruff_n816_n806(body):
            return False, extract_sync_core_handoff_round(body)
        return True, extract_sync_core_handoff_round(body)

    if _heads_match(head_sha, pre_regeneration_head_sha):
        return False, None

    global_latest = _latest_round_id(comments)
    if not global_latest or not latest_cr_round or global_latest <= latest_cr_round:
        return False, None

    # Newer fleet round since the last Counter_Risk handoff; no handoff on the regenerated head.
    return True, global_latest


def sync_core_classifies_cr1309_without_finding(gate: Cr1309LintRuffGate) -> bool:
    return not sync_core_should_report_cr1309_finding(gate)


def fetch_cr1309_lint_ruff_gate(token: str | None = None) -> Cr1309LintRuffGate:
    owner, repo = COUNTER_RISK.split("/", 1)
    auth = token if token is not None else sync_pr_named_gate.github_token()
    pull = api_client.fetch_pull_request(COUNTER_RISK, COUNTER_RISK_PR, auth)
    head_sha = pull["head"]["sha"]
    source_sha = sync_pr_named_gate.parse_source_sha(pull.get("body") or "")

    checks = api_client.fetch_commit_check_runs(owner, repo, head_sha, auth)
    lint_run = next(
        (run for run in checks.get("check_runs", []) if run.get("name") == LINT_RUFF_CHECK_NAME),
        None,
    )
    annotations: list[dict[str, object]] = []
    if lint_run and lint_run.get("id"):
        annotations = api_client.fetch_check_run_annotations(owner, repo, int(lint_run["id"]), auth)

    pseudo_log = sync_pr_named_gate.annotations_to_github_log(annotations)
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
        source_is_post_fix=sync_pr_named_gate.source_is_post_fix(
            source_sha,
            fix_sha=ISSUE_5816_FIX_SOURCE_SHA,
            stale_sha=STALE_CR1309_SOURCE_SHA,
            repo_root=REPO_ROOT,
        ),
        pr_state=pull.get("state"),
    )


def fetch_workflows_issue_comments(token: str | None = None) -> list[dict[str, Any]]:
    auth = token if token is not None else sync_pr_named_gate.github_token()
    if not auth:
        raise RuntimeError("GitHub token required to read Workflows issue comments")
    return api_client.fetch_issue_comments(WORKFLOWS_REPO, WORKFLOWS_ISSUE, auth)


def assess_live_clearance(
    gate: Cr1309LintRuffGate,
    comments: Sequence[Mapping[str, Any]],
) -> dict[str, object]:
    classifies_cleared = sync_core_classifies_cr1309_without_finding(gate)
    round_cleared, round_id = first_post_regeneration_sync_core_round_cleared(
        comments,
        head_sha=gate.head_sha,
        pre_regeneration_head_sha=PRE_REGENERATION_HEAD_SHA,
    )
    # Prior bug: live_acceptance_met mirrored lint-ruff annotations only (#6836).
    live_acceptance_met = (
        gate.post_promotion_acceptance_met and classifies_cleared and round_cleared
    )
    handoff_rows = list_sync_core_handoff_rows(comments)
    cr_handoffs = [row for row in handoff_rows if row.consumer_repo == "Counter_Risk"]
    return {
        "workflows_issue": WORKFLOWS_ISSUE,
        "counter_risk_pr": COUNTER_RISK_PR,
        "pre_regeneration_head_sha": PRE_REGENERATION_HEAD_SHA,
        "head_regenerated": gate.head_regenerated,
        "named_gate_cleared": gate.lint_ruff_named_gate_passed,
        "lint_ruff_named_gate_passed": gate.lint_ruff_named_gate_passed,
        "sync_core_classifies_without_finding": classifies_cleared,
        "post_regeneration_sync_core_round_cleared": round_cleared,
        "post_regeneration_sync_core_round_id": round_id,
        "counter_risk_handoff_count": len(cr_handoffs),
        "live_acceptance_met": live_acceptance_met,
        "head_sha": gate.head_sha,
        "lint_ruff_conclusion": gate.conclusion,
        "sync_core_reports_finding": gate.sync_core_reports_finding,
        "source_sha": gate.source_sha,
        "source_is_post_fix": gate.source_is_post_fix,
        "pr_state": gate.pr_state,
    }


def maint68_resync_hint() -> str:
    return (
        "Dispatch Maint 68 (maint-68-sync-consumer-repos.yml) with "
        f"repos={COUNTER_RISK} and scope_head_sha at or after "
        f"{ISSUE_5816_FIX_SOURCE_SHA} so sync PR #{COUNTER_RISK_PR} regenerates."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Exit 0 when sync-core cleared Counter_Risk#1309 lint-ruff on a regenerated head "
            "and a post-regeneration sync-core classification round confirms it."
        )
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print assessment JSON on stdout",
    )
    args = parser.parse_args(argv)
    try:
        gate = fetch_cr1309_lint_ruff_gate()
        comments = fetch_workflows_issue_comments()
        payload = assess_live_clearance(gate, comments)
    except (urllib.error.URLError, OSError, RuntimeError) as exc:
        print(f"counter-risk-ruff-sync-core-clearance: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif payload["live_acceptance_met"]:
        print("cleared: sync-core classifies Counter_Risk#1309 without #5816 finding")
    else:
        print(
            "pending: sync-core clearance incomplete "
            f"(lint_ruff={payload['lint_ruff_conclusion']!r}, "
            f"head_regenerated={payload['head_regenerated']}, "
            f"sync_core_finding={payload['sync_core_reports_finding']}, "
            f"post_regeneration_round_cleared={payload['post_regeneration_sync_core_round_cleared']})",
            file=sys.stderr,
        )
        if not gate.head_regenerated or not gate.lint_ruff_named_gate_passed:
            print(maint68_resync_hint(), file=sys.stderr)
    return 0 if payload["live_acceptance_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
