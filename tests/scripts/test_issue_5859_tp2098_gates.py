"""Unit tests for trip-planner#2098 acceptance helpers (Workflows#5859)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts import maint68_post_5850_gate, tp2098_named_gate
from scripts.consumer_sync import issue_5859_tp2098_sync_core_clearance as clearance

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "issue_5848"


def test_maint68_run_source_commit_reads_canary_display_title() -> None:
    run = {
        "display_title": (
            "Maint 68 canary auto   source=21bef43d138e5693b3cf47ea180b0751fa14f5f1 "
            "candidates=* dry=false  guard=delivery-v1"
        )
    }
    assert (
        maint68_post_5850_gate._maint68_run_source_commit(run)
        == "21bef43d138e5693b3cf47ea180b0751fa14f5f1"
    )


def test_maint68_run_source_commit_reads_promote_display_title() -> None:
    run = {
        "display_title": (
            "Maint 68 promote auto  sha256:3a3cb4731658f9ac7e001a37dd989204f1beca7bfa68f9a25c9c2a41b9d5b9e9 "
            "21bef43d138e5693b3cf47ea180b0751fa14f5f1  "
        )
    }
    assert (
        maint68_post_5850_gate._maint68_run_source_commit(run)
        == "21bef43d138e5693b3cf47ea180b0751fa14f5f1"
    )


def test_fetch_maint68_state_paginates_success_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    pre_fix_title = (
        "Maint 68 canary full   source=a6ba22107f981e9531d41c71fbf39ae9530e3279 candidates=*"
    )

    def fake_request(method: str, path: str, token: str | None) -> dict:
        calls.append(path)
        if "page=1" in path:
            return {
                "workflow_runs": [
                    {
                        "id": idx,
                        "conclusion": "success",
                        "created_at": "2026-12-10T06:00:00Z",
                        "display_title": pre_fix_title,
                    }
                    for idx in range(30)
                ]
            }
        return {
            "workflow_runs": [
                {
                    "id": 99,
                    "conclusion": "success",
                    "created_at": "2026-12-10T06:01:00Z",
                    "display_title": (
                        "Maint 68 canary auto   source=21bef43d138e5693b3cf47ea180b0751fa14f5f1 "
                        "candidates=* dry=false"
                    ),
                }
            ]
        }

    def fake_post_fix_source(source_sha: str, *, repo_root: Path) -> bool | None:
        if source_sha == "21bef43d138e5693b3cf47ea180b0751fa14f5f1":
            return True
        if source_sha == "a6ba22107f981e9531d41c71fbf39ae9530e3279":
            return False
        return None

    monkeypatch.setattr(
        maint68_post_5850_gate,
        "_maint68_run_used_post_5850_source",
        fake_post_fix_source,
    )
    monkeypatch.setattr(maint68_post_5850_gate, "request_json_once", fake_request)
    state = maint68_post_5850_gate.fetch_maint68_post_5850_state("tok")
    assert state.observed is True
    assert state.post_fix_success_runs_after_merge == (99,)
    assert "status=success" in calls[0]
    assert any("page=2" in path for path in calls)


def test_pr_diff_paths_returns_none_when_files_response_invalid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        tp2098_named_gate.api_client,
        "request_json_once",
        lambda *args, **kwargs: {"message": "not a list"},
    )
    assert tp2098_named_gate._pr_diff_paths("stranske", "trip-planner", 2098, "tok") is None


def test_pr_diff_paths_empty_list_returns_empty_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        tp2098_named_gate.api_client,
        "request_json_once",
        lambda *args, **kwargs: [],
    )
    assert tp2098_named_gate._pr_diff_paths("stranske", "trip-planner", 2098, "tok") == set()


def test_pr_diff_paths_empty_list_means_skip_paths_absent() -> None:
    gate = tp2098_named_gate.Tp2098Python315Gate(
        pr_number=2098,
        head_sha="abc123",
        source_sha=None,
        check_run_id=1,
        conclusion="success",
        status="completed",
        sync_core_reports_finding=False,
        source_is_post_fix=True,
        pr_state="OPEN",
        skipped_shipment_paths_absent_from_diff=True,
    )
    assert gate.post_merge_acceptance_met is True


def test_regenerated_green_gate_blocks_when_diff_evidence_unknown() -> None:
    gate = tp2098_named_gate.Tp2098Python315Gate(
        pr_number=2098,
        head_sha="regenerated-head-sha0000000000000000000000000001",
        source_sha="21bef43d138e5693b3cf47ea180b0751fa14f5f1",
        check_run_id=1,
        conclusion="success",
        status="completed",
        sync_core_reports_finding=False,
        source_is_post_fix=True,
        pr_state="OPEN",
        skipped_shipment_paths_absent_from_diff=None,
    )
    assert gate.python_315_named_gate_passed is True
    assert gate.head_regenerated is True
    assert gate.post_merge_acceptance_met is False


def test_sync_core_reports_finding_when_failure_and_log_unknown() -> None:
    assert tp2098_named_gate._sync_core_reports_tp2098_finding(
        "", conclusion="failure", log_known=False
    )


def test_pr_diff_paths_paginates_before_absence_check(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = [
        [{"filename": f"path-{idx}.py"} for idx in range(100)],
        [{"filename": ".github/workflows/ci.yml"}],
    ]

    def fake_request(method: str, path: str, token: str | None) -> list[dict]:
        assert method == "GET"
        return pages.pop(0)

    monkeypatch.setattr(tp2098_named_gate.api_client, "request_json_once", fake_request)
    paths = tp2098_named_gate._pr_diff_paths("stranske", "trip-planner", 2098, "tok")
    assert paths is not None
    assert ".github/workflows/ci.yml" in paths
    assert len(paths) == 101


def test_failure_with_unrelated_annotation_downloads_job_log(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    red_log = (_FIXTURES / "python-315-red.joblog").read_text(encoding="utf-8")
    annotations = [
        {"path": "scripts/unrelated.py", "message": "unused import"},
    ]
    check_run = {
        "conclusion": "failure",
        "details_url": "https://github.com/stranske/trip-planner/actions/runs/1/job/77",
    }

    def _fake_job_log(owner: str, repo: str, job_id: int, token: str | None) -> str:
        assert job_id == 77
        return red_log

    monkeypatch.setattr(tp2098_named_gate.api_client, "fetch_actions_job_log", _fake_job_log)
    excerpt, known = tp2098_named_gate._python_315_job_log_excerpt(
        "stranske",
        "trip-planner",
        check_run,
        annotations,
        None,
    )
    assert known
    assert "emit-reference-run Python (3, 14)" in excerpt


def test_job_log_classification_uses_full_log_not_truncated_tail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    red_marker = "emit-reference-run Python (3, 14) violates requires-python '>=3.15,<3.16'"
    padded = red_marker + ("x" * 90_000)
    check_run = {
        "conclusion": "failure",
        "details_url": "https://github.com/stranske/trip-planner/actions/runs/1/job/88",
    }

    monkeypatch.setattr(
        tp2098_named_gate.api_client,
        "fetch_actions_job_log",
        lambda *args, **kwargs: padded,
    )
    excerpt, known = tp2098_named_gate._python_315_job_log_excerpt(
        "stranske",
        "trip-planner",
        check_run,
        [],
        None,
    )
    assert known
    assert len(excerpt) > 80_000
    assert tp2098_named_gate._sync_core_reports_tp2098_finding(
        excerpt, conclusion="failure", log_known=known
    )


def test_source_post_fix_ancestry_unknown_when_commit_missing_locally(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_run(cmd, **kwargs):
        if cmd[:2] == ["git", "cat-file"]:
            return type("R", (), {"returncode": 1})()
        raise AssertionError(cmd)

    monkeypatch.setattr(tp2098_named_gate.subprocess, "run", fake_run)
    assert (
        tp2098_named_gate.source_post_fix_ancestry(
            "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef",
            repo_root=Path("/tmp"),
        )
        is None
    )


def test_clearance_main_reports_maint68_fetch_error(
    capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = tp2098_named_gate.Tp2098Python315Gate(
        pr_number=2098,
        head_sha=tp2098_named_gate.PRE_REGENERATION_HEAD_SHA,
        source_sha="ff420d410daabbac518f04642d76acb7646adf5d",
        check_run_id=1,
        conclusion="failure",
        status="completed",
        sync_core_reports_finding=True,
        source_is_post_fix=False,
        skipped_shipment_paths_absent_from_diff=False,
    )

    def fake_assess() -> dict[str, object]:
        return {
            "live_acceptance_met": False,
            "python_315_conclusion": gate.conclusion,
            "sync_core_reports_finding": gate.sync_core_reports_finding,
            "head_regenerated": gate.head_regenerated,
            "maint68_fetch_error": "GitHub API error 503",
            "maint68_resync_hint": tp2098_named_gate.maint68_resync_hint(),
        }

    monkeypatch.setattr(clearance, "assess_live_clearance", fake_assess)
    assert clearance.main([]) == 1
    err = capsys.readouterr().err
    assert "backplane finding" in err
    assert "optional Maint 68 state fetch failed" in err


def test_clearance_main_pending_when_named_check_missing(
    capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        clearance,
        "assess_live_clearance",
        lambda: {
            "live_acceptance_met": False,
            "python_315_conclusion": None,
            "sync_core_reports_finding": False,
            "head_regenerated": False,
            "maint68_fetch_error": None,
            "maint68_resync_hint": None,
        },
    )
    assert clearance.main([]) == 1
    assert "acceptance waiting" in capsys.readouterr().err


def test_clearance_main_fetch_error_exit_two(capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_fetch() -> dict[str, object]:
        raise RuntimeError("GitHub API error 502: bad gateway")

    monkeypatch.setattr(clearance, "assess_live_clearance", raise_fetch)
    assert clearance.main([]) == 2
    assert "502" in capsys.readouterr().err


def test_clearance_main_cleared_exit_zero(capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        clearance,
        "assess_live_clearance",
        lambda: {
            "live_acceptance_met": True,
            "python_315_conclusion": "success",
            "sync_core_reports_finding": False,
            "head_regenerated": True,
            "maint68_fetch_error": None,
        },
    )
    assert clearance.main(["--json"]) == 0
    out = capsys.readouterr().out
    assert json.loads(out)["live_acceptance_met"] is True
