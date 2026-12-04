"""Replay #5669 acceptance evidence for Workflows #5655 without stale success claims."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import pytest

EVIDENCE = Path(__file__).resolve().parents[1] / "fixtures/issue_5669/acceptance_evidence.json"
PYTEST_EXACT_SOURCE_LOG = (
    Path(__file__).resolve().parents[2] / "docs/evidence/issue-5669/pytest-exact-source.log"
)
PYTEST_LOCAL_LOG = (
    Path(__file__).resolve().parents[2] / "docs/evidence/issue-5669/pytest-local-full-attempt.log"
)
PYTEST_REGRESSION_LOG = (
    Path(__file__).resolve().parents[2]
    / "docs/evidence/issue-5669/pytest-tracked-variable-regression.log"
)
WORKFLOW = ".github/workflows/maint-71-merge-sync-prs.yml"
ORIGINAL_THREAD = "4778936543"


@pytest.fixture(scope="module")
def receipt() -> dict:
    return json.loads(EVIDENCE.read_text(encoding="utf-8"))


def utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    assert parsed.tzinfo is not None, "evidence timestamps must include timezone"
    return parsed


def test_source_fix_merged_on_main(receipt: dict) -> None:
    fix = receipt["source_fix_pr"]
    assert fix["number"] == 5657
    assert fix["merge_commit_sha"] == "41a38b415c31e013220c263fbd2f8336efc5c383"
    assert utc(fix["merged_at"]) < utc(receipt["observed_at"])


def test_maint68_preview_records_post_fix_tracked_variable_plan(receipt: dict) -> None:
    maint68 = receipt["maint68_delivery"]
    assert maint68["run_id"] == 47067835918
    assert maint68["source_commit"] == receipt["source_fix_pr"]["merge_commit_sha"]
    assert maint68["tracked_variable_in_paem_plan"] is True


def test_consumer_pr_head_unchanged_since_pre_fix_report(receipt: dict) -> None:
    consumer = receipt["consumer_pr"]
    snapshot = receipt["consumer_report_snapshot"]
    assert consumer["number"] == 2569
    assert (
        consumer["head_sha"] == snapshot["head_sha"] == "d6979b7fb76d4b74b2566db150e438a28fa6cbb5"
    )
    assert receipt["original_review_thread"]["is_resolved"] is False


def test_post_merge_maint71_success_runs_exist(receipt: dict) -> None:
    runs = receipt["maint71_post_merge_success_runs"]
    assert len(runs) >= 2
    merge_at = receipt["source_fix_pr"]["merged_at"]
    for run in runs:
        assert run["conclusion"] == "success"
        assert utc(merge_at) < utc(run["createdAt"]) <= utc(receipt["observed_at"])
        assert run.get("includes_consumer_pr_2569") is False


def test_last_paem_maint71_report_still_carries_original_thread(receipt: dict) -> None:
    run = receipt["maint71_last_paem_report_run"]
    assert run["includes_paem_pr_2569"] is True
    assert run["includes_thread_4778936543"] is True
    assert run["after_source_fix_merge"] is False
    assert run["path"] == WORKFLOW


def test_no_sync_core_bump_on_source_issue_after_merge(receipt: dict) -> None:
    merge_at = receipt["source_fix_pr"]["merged_at"]
    sync_after = [
        comment
        for comment in receipt["issue_5655_comments"]
        if comment["sync_core"] and utc(comment["created_at"]) >= utc(merge_at)
    ]
    assert sync_after == []


def test_pytest_exact_source_evidence_recorded(receipt: dict) -> None:
    meta = receipt["pytest_exact_source"]
    assert meta["suite_exclusions"] == []
    assert meta["command"] == "python3 -m pytest -q tests/"
    assert meta.get("tested_sha") is None
    assert meta["evidence_branch_sha"]
    assert meta.get("local_full_attempt_sha") is None
    assert meta["source_fix_sha"] == receipt["source_fix_pr"]["merge_commit_sha"]
    assert PYTEST_EXACT_SOURCE_LOG.is_file(), "missing exact-source collection log"
    assert meta["hosted_full_suite_observed"] is False
    assert PYTEST_LOCAL_LOG.is_file(), "missing local full-suite attempt log"
    local = PYTEST_LOCAL_LOG.read_text(encoding="utf-8")
    assert "pytest" in local and "tests/" in local
    assert meta["local_full_attempt_exit_code"] == 1
    assert PYTEST_REGRESSION_LOG.is_file(), "missing tracked-variable regression log"
    regression = PYTEST_REGRESSION_LOG.read_text(encoding="utf-8")
    assert re.search(r"8 passed", regression)
    assert "FAILED" not in regression


def test_qualifying_maint71_run_not_yet_observed(receipt: dict) -> None:
    """Acceptance item 2 was not satisfied at collection time; record the absence."""
    assert receipt.get("qualifying_maint71_run") is None
    post_merge_ids = {run["databaseId"] for run in receipt["maint71_post_merge_success_runs"]}
    last = receipt["maint71_last_paem_report_run"]
    assert last["id"] not in post_merge_ids
    assert last["includes_thread_4778936543"] is True
    assert ORIGINAL_THREAD in receipt["original_review_thread"]["url"]


def test_round_9_readback_still_open(receipt: dict) -> None:
    assert receipt.get("keepalive_round") == 9
    rounds = receipt.get("readback_rounds") or []
    assert rounds[-1]["round"] == 9
    assert rounds[-1]["consumer_pr_2569_head_refreshed_post_5657"] is False
    assert rounds[-1]["maint71_report_on_refreshed_head_without_thread"] is False
    assert rounds[-1]["same_head_sync_core_round_observed"] is False
    assert rounds[-1]["sync_core_comments_on_5655_after_merge"] == 0
    lint = rounds[-1].get("maint52_parse_lint_run") or {}
    assert lint.get("conclusion") == "success"
    gate = rounds[-1].get("gate_run_on_head") or {}
    assert gate.get("conclusion") == "success"
    assert gate.get("head_sha") == receipt["pytest_exact_source"]["evidence_branch_sha"]
    maint71 = rounds[-1].get("new_maint71_campaign_runs") or {}
    assert 47251552364 in (maint71.get("ids") or [])
    assert maint71.get("includes_consumer_pr_2569") is False
    status = receipt["acceptance_status"]
    assert status["pytest_exit_zero"] is False
    assert status["maint71_without_thread"] is False
    assert status["finding_cleared"] is False
    assert status["sync_core_comments_on_5655_after_merge"] == 0
    assert status["same_head_sync_core_round_observed"] is False
    assert status["no_sync_core_bump_after_same_head_round"] is False
