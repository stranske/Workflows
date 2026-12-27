"""Regression for Workflows#4427: fingerprint collision must not reopen the WASM issue."""

from __future__ import annotations

import json
from pathlib import Path

from sync_core.handoff_issue import (
    HandoffFindingRecord,
    HandoffIssueState,
    decide_closed_handoff_issue_reopen,
    decide_reopen_from_handoff_comment,
    extract_discussion_thread_ids,
    format_sync_core_handoff_comment,
    handoff_finding_from_comment_body,
)

_FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "tests"
    / "fixtures"
    / "issue_4427"
    / "handoff_comments.json"
)

WORKFLOWS_ISSUE_4427 = 4427
_COLLIDING_FP = "e5f5f3fff988"

_WASM_THREAD = "r4457616005"
_UV_THREAD = "r5064601591"

_WASM_URL = "https://github.com/stranske/Trend_Model_Project/pull/6186#discussion_r4457616005"
_UV_URL = "https://github.com/stranske/trip-planner/pull/2131#discussion_r5064601591"

_CLOSED_4427_WASM = HandoffIssueState(
    workflows_issue=WORKFLOWS_ISSUE_4427,
    state="closed",
    bound_finding=HandoffFindingRecord.from_evidence(
        fingerprint=_COLLIDING_FP,
        consumer="stranske/Trend_Model_Project#6186",
        evidence_urls=[_WASM_URL],
        finding_kind="pages-wasm-demo-pytest-pin",
    ),
)

_UV_LOCK_FINDING = HandoffFindingRecord.from_evidence(
    fingerprint=_COLLIDING_FP,
    consumer="stranske/trip-planner#2131",
    evidence_urls=[_UV_URL],
    finding_kind="maint-52-uv-lock-refresh",
)


def test_sync_core_reopen_finding_identity_thread_ids_match_4427_audit() -> None:
    assert extract_discussion_thread_ids([_WASM_URL]) == (_WASM_THREAD,)
    assert extract_discussion_thread_ids([_UV_URL]) == (_UV_THREAD,)


def test_sync_core_reopen_finding_identity_uv_collision_does_not_reopen_4427() -> None:
    reopen, reason = decide_closed_handoff_issue_reopen(_CLOSED_4427_WASM, _UV_LOCK_FINDING)
    assert reopen is False
    assert reason == "finding_identity_mismatch"


def test_sync_core_reopen_finding_identity_wasm_recurrence_on_new_head_reopens() -> None:
    recurrence = HandoffFindingRecord.from_evidence(
        fingerprint=_COLLIDING_FP,
        consumer="stranske/Trend_Model_Project#6189",
        evidence_urls=[_WASM_URL],
        finding_kind="pages-wasm-demo-pytest-pin",
    )
    reopen, reason = decide_closed_handoff_issue_reopen(_CLOSED_4427_WASM, recurrence)
    assert reopen is True
    assert reason == "genuine_recurrence"

    body = format_sync_core_handoff_comment(
        fingerprint=_COLLIDING_FP,
        consumer="stranske/Trend_Model_Project#6189",
        head_sha="ad09728581df4a27d421f272f9e307efaa581e63",
        round_id="20261227T060000Z",
        evidence_urls=[_WASM_URL],
    )
    assert f"fp={_COLLIDING_FP}" in body
    assert _WASM_URL in body
    assert _UV_URL not in body
    assert _WASM_THREAD in body


def test_sync_core_reopen_finding_identity_parsed_trip_planner_handoff_blocks_reopen() -> None:
    fixture = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    comments = fixture["issue_comments"]
    uv_body = next(row["body"] for row in comments if "trip-planner" in row["body"])
    parsed = handoff_finding_from_comment_body(uv_body, finding_kind="maint-52-uv-lock-refresh")
    assert parsed is not None
    assert parsed.fingerprint == _COLLIDING_FP

    reopen, reason = decide_reopen_from_handoff_comment(
        _CLOSED_4427_WASM,
        uv_body,
        new_finding_kind="maint-52-uv-lock-refresh",
    )
    assert reopen is False
    assert reason == "finding_identity_mismatch"


def test_sync_core_reopen_finding_identity_parsed_wasm_recurrence_reopens() -> None:
    recurrence_body = format_sync_core_handoff_comment(
        fingerprint=_COLLIDING_FP,
        consumer="stranske/Trend_Model_Project#6189",
        head_sha="ad09728581df4a27d421f272f9e307efaa581e63",
        round_id="20261227T060000Z",
        evidence_urls=[_WASM_URL],
    )
    reopen, reason = decide_reopen_from_handoff_comment(
        _CLOSED_4427_WASM,
        recurrence_body,
        new_finding_kind="pages-wasm-demo-pytest-pin",
    )
    assert reopen is True
    assert reason == "genuine_recurrence"
