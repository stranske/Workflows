"""Verify Doc-Lineage sync ``python ci / lint-ruff`` after Workflows#5819 (#5814 / #5837).

Maint 68 must re-ship past the #5819 naming fix before the consumer sync PR clears Ruff.
``stranske/Doc-Lineage#240`` closed during seal churn; post-2026-12-10 promotion delivery
landed on merged ``#251`` (head regenerated past the pre-fix ``82c8f89`` sync).

CLI::

    python -m scripts.dl240_named_gate
    python -m scripts.dl240_named_gate --json
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import urllib.error
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts import api_client, dr196_named_gate
from scripts import sync_core_consumer_ruff_finding as dl240_classifier

DOC_LINEAGE = "stranske/Doc-Lineage"
# Shipment named in #5814/#5837; superseded by regenerated delivery below.
DOC_LINEAGE_ORIGINAL_PR = 240
DOC_LINEAGE_SYNC_PR = 251
LINT_RUFF_CHECK_NAME = "python ci / lint-ruff"
# Workflows revision merged with the consumer N816/N806 naming fix (#5819 / #5814).
ISSUE_5814_FIX_SOURCE_SHA = "ee72a0d91d318786dce3908f104766a2f7928ccc"
ISSUE_5814_FIX_SOURCE_PREFIX = ISSUE_5814_FIX_SOURCE_SHA[:8]
STALE_DL240_SOURCE_SHA = "a6ba22107f981e9531d41c71fbf39ae9530e3279"
# Pre-#5819 Doc-Lineage sync head cited by sync-core (Workflows#5814 handoff).
PRE_REGENERATION_HEAD_SHA = "82c8f89f6e3c14a5217151c8f4416e76811179b4"
CLOSED_240_FINAL_HEAD_SHA = "63f3c9b8a1bba420c329d5257f63cbd996817c82"
POST_PROMOTION_HEAD_SHA = "893e5512b95a321c0c1a6fde283047453f910469"
DL240_RED_LINT_RUFF_JOB_ID = "148071804902"
DL240_GREEN_LINT_RUFF_JOB_ID = "148924239640"
PINNED_MAINT_68_CANARY_RUN = 48476323898
PINNED_MAINT_68_PROMOTE_RUN = 48479025945
CHECK_DELIBERATE_BREAK_PATH = "scripts/check_deliberate_break.py"
EXPECTED_CHECK_DELIBERATE_BREAK_LINE_23 = "_SUBPROCESS_IMPORT_OS_ERRORS"
# Pre-#5819 mixedCase aliases quoted by consumer ``python ci / lint-ruff`` on closed #240.
PRE_FIX_MIXEDCASE_LITERAL_RE = re.compile(
    r"_subpsubpImpoOSEr_ERRORS|_binaUnicUnicValu_ERRORS|_jsonVali_ERRORS|_subpsubp_ERRORS|"
    r"_binaUnicValujson_ERRORS|_binaValu_ERRORS|_confOSErUnic_ERRORS|_InvaInvaValu_ERRORS|"
    r"_jsonValu_ERRORS"
)
DOC_LINEAGE_SHIPMENT_NAMING_PATHS: tuple[str, ...] = (
    CHECK_DELIBERATE_BREAK_PATH,
    "scripts/langchain/issue_pr_context.py",
    "scripts/langchain/progress_reviewer.py",
    "scripts/ledger_validate.py",
    "scripts/runner_lib/core.py",
    "scripts/sync_status_file_ignores.py",
    "scripts/sync_test_dependencies.py",
    "tools/llm_provider.py",
)


def maint68_resync_hint() -> str:
    return (
        "Dispatch Maint 68 (maint-68-sync-consumer-repos.yml) with "
        f"repos={DOC_LINEAGE} and scope_head_sha at or after "
        f"{ISSUE_5814_FIX_SOURCE_SHA} so sync delivery regenerates past Doc-Lineage#240."
    )


@dataclass(frozen=True)
class Dl240LintRuffGate:
    pr_number: int
    head_sha: str
    source_sha: str | None
    check_run_id: int | None
    conclusion: str | None
    status: str | None
    sync_core_reports_finding: bool
    source_is_post_fix: bool
    pr_state: str | None = None
    original_pr_number: int = DOC_LINEAGE_ORIGINAL_PR
    check_deliberate_break_line_23_ok: bool = False
    shipment_pre_fix_literal_hits: tuple[str, ...] = ()

    @property
    def head_regenerated(self) -> bool:
        return self.head_sha.lower() not in {
            PRE_REGENERATION_HEAD_SHA.lower(),
            CLOSED_240_FINAL_HEAD_SHA.lower(),
        }

    @property
    def lint_ruff_named_gate_passed(self) -> bool:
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
    def shipment_sources_accepted(self) -> bool:
        return self.check_deliberate_break_line_23_ok and not self.shipment_pre_fix_literal_hits

    @property
    def post_promotion_acceptance_met(self) -> bool:
        """Acceptance for Workflows#5837 after post-#5819 Maint 68 promotes Doc-Lineage."""
        return (
            self.cleared and self.shipment_sources_accepted and not self.sync_core_reports_finding
        )


def sync_core_should_report_dl240_finding(gate: Dl240LintRuffGate) -> bool:
    return gate.sync_core_reports_finding


def source_is_post_fix(source_sha: str | None, *, repo_root: Path | None = None) -> bool:
    if not source_sha:
        return False
    if source_sha.startswith(ISSUE_5814_FIX_SOURCE_PREFIX):
        return True
    if source_sha == STALE_DL240_SOURCE_SHA:
        return False
    root = repo_root or Path(__file__).resolve().parents[1]
    try:
        check = subprocess.run(
            ["git", "merge-base", "--is-ancestor", ISSUE_5814_FIX_SOURCE_SHA, source_sha],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"git merge-base timed out after {exc.timeout}s for {source_sha}"
        ) from exc
    if check.returncode not in (0, 1):
        detail = check.stderr.strip()
        raise RuntimeError(
            f"git merge-base failed for {source_sha} (exit {check.returncode}): {detail}"
        )
    return check.returncode == 0


def fetch_repository_text_at_ref(
    repository: str,
    path: str,
    ref: str,
    token: str | None,
) -> str:
    owner, repo = repository.split("/", 1)
    payload = api_client.request_json_once(
        "GET",
        f"/repos/{owner}/{repo}/contents/{path}?ref={ref}",
        token,
    )
    raw = payload.get("content")
    if not isinstance(raw, str):
        raise RuntimeError(f"missing content for {repository}@{ref}:{path}")
    return base64.b64decode(raw).decode()


def check_deliberate_break_line_23(text: str) -> bool:
    lines = text.splitlines()
    if len(lines) < 23:
        return False
    return EXPECTED_CHECK_DELIBERATE_BREAK_LINE_23 in lines[22]


def scan_pre_fix_mixedcase_literals(text: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(PRE_FIX_MIXEDCASE_LITERAL_RE.findall(text)))


def verify_shipment_sources_at_ref(
    ref: str,
    *,
    repository: str = DOC_LINEAGE,
    token: str | None = None,
) -> tuple[bool, tuple[str, ...]]:
    """Mirror GitHub Contents API via ``scripts.api_client`` and the post-sync ``rg`` acceptance scan."""
    auth = token if token is not None else _github_token()
    hits: list[str] = []
    line_23_ok = False
    for path in DOC_LINEAGE_SHIPMENT_NAMING_PATHS:
        text = fetch_repository_text_at_ref(repository, path, ref, auth)
        if path == CHECK_DELIBERATE_BREAK_PATH:
            line_23_ok = check_deliberate_break_line_23(text)
        hits.extend(scan_pre_fix_mixedcase_literals(text))
    unique_hits = tuple(dict.fromkeys(hits))
    return line_23_ok, unique_hits


def fetch_dl240_lint_ruff_gate() -> Dl240LintRuffGate:
    owner, repo = DOC_LINEAGE.split("/", 1)
    token = _github_token()
    pull = api_client.fetch_pull_request(DOC_LINEAGE, DOC_LINEAGE_SYNC_PR, token)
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
    stale_heads = {
        PRE_REGENERATION_HEAD_SHA.lower(),
        CLOSED_240_FINAL_HEAD_SHA.lower(),
    }
    if head_sha.lower() in stale_heads:
        line_23_ok, mixedcase_hits = False, ()
    else:
        line_23_ok, mixedcase_hits = verify_shipment_sources_at_ref(head_sha, token=token)
    return Dl240LintRuffGate(
        pr_number=DOC_LINEAGE_SYNC_PR,
        head_sha=head_sha,
        source_sha=source_sha,
        check_run_id=lint_run.get("id") if lint_run else None,
        conclusion=lint_run.get("conclusion") if lint_run else None,
        status=lint_run.get("status") if lint_run else None,
        sync_core_reports_finding=dl240_classifier.reports_dr196_check_deliberate_break_n816(
            pseudo_log
        ),
        source_is_post_fix=source_is_post_fix(
            source_sha, repo_root=Path(__file__).resolve().parents[1]
        ),
        pr_state=pull.get("state"),
        check_deliberate_break_line_23_ok=line_23_ok,
        shipment_pre_fix_literal_hits=mixedcase_hits,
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
            "Exit 0 when stranske/Doc-Lineage post-#5819 sync delivery lint-ruff is "
            "cleared after Maint 68 regeneration (#5837)."
        )
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print gate state as JSON on stdout (exit code still reflects clearance)",
    )
    args = parser.parse_args(argv)
    try:
        gate = fetch_dl240_lint_ruff_gate()
    except (urllib.error.URLError, OSError, RuntimeError) as exc:
        print(f"dl240-named-gate: lookup error: {exc}", file=sys.stderr)
        return 2

    payload = {
        "cleared": gate.cleared,
        "post_promotion_acceptance_met": gate.post_promotion_acceptance_met,
        "lint_ruff_named_gate_passed": gate.lint_ruff_named_gate_passed,
        "head_regenerated": gate.head_regenerated,
        "pre_regeneration_head_sha": PRE_REGENERATION_HEAD_SHA,
        "original_pr_number": gate.original_pr_number,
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
        "sync_core_should_report_finding": sync_core_should_report_dl240_finding(gate),
        "source_is_post_fix": gate.source_is_post_fix,
        "resync_metadata_pending": gate.resync_metadata_pending,
        "check_deliberate_break_line_23_ok": gate.check_deliberate_break_line_23_ok,
        "expected_check_deliberate_break_line_23": EXPECTED_CHECK_DELIBERATE_BREAK_LINE_23,
        "shipment_sources_accepted": gate.shipment_sources_accepted,
        "shipment_pre_fix_literal_hits": list(gate.shipment_pre_fix_literal_hits),
        "maint68_resync_hint": (
            maint68_resync_hint() if gate.resync_metadata_pending or not gate.cleared else None
        ),
    }
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif gate.post_promotion_acceptance_met:
        print(
            f"cleared: Doc-Lineage#{gate.pr_number} python ci / lint-ruff after regeneration "
            f"(supersedes #{gate.original_pr_number})"
        )
    else:
        print(
            "pending: Doc-Lineage lint-ruff "
            f"conclusion={gate.conclusion!r} head_regenerated={gate.head_regenerated} "
            f"sync_core_finding={gate.sync_core_reports_finding}",
            file=sys.stderr,
        )
        print(maint68_resync_hint(), file=sys.stderr)
    return 0 if gate.post_promotion_acceptance_met else 1


if __name__ == "__main__":
    raise SystemExit(main())
