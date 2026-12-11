"""Doc-Lineage post-#5819 lint-ruff named gate and sync-core live classification (#5837)."""

from __future__ import annotations

import base64
import json
import subprocess
import urllib.error
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from scripts import api_client, dl240_named_gate, dr196_named_gate
from scripts import sync_core_consumer_ruff_finding as dl240_classifier
from scripts.consumer_sync import issue_5837_dl240_sync_core_clearance as clearance

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "issue_5837"
_RED_ANNOTATIONS = _FIXTURES / "lint-ruff-annotations-red.json"
_GREEN_ANNOTATIONS = _FIXTURES / "lint-ruff-annotations-green.json"
_GREEN_LOG = _FIXTURES / "lint-ruff-green.log"


def test_red_annotations_emit_sync_core_finding_from_live_run() -> None:
    """Pinned from Doc-Lineage run 48235539751 / job 148071804902 (public API)."""
    annotations = json.loads(_RED_ANNOTATIONS.read_text(encoding="utf-8"))
    pseudo_log = dr196_named_gate.annotations_to_github_log(annotations)
    assert dl240_classifier.reports_dr196_check_deliberate_break_n816(pseudo_log)


def test_green_pinned_log_fixture_clears_sync_core_finding() -> None:
    log_text = _GREEN_LOG.read_text(encoding="utf-8")
    assert "\x1b[" in log_text
    assert not dl240_classifier.reports_dr196_check_deliberate_break_n816(log_text)


def test_maint68_resync_hint_targets_doc_lineage() -> None:
    hint = dl240_named_gate.maint68_resync_hint()
    assert dl240_named_gate.DOC_LINEAGE in hint
    assert dl240_named_gate.ISSUE_5814_FIX_SOURCE_PREFIX in hint


def test_source_is_post_fix_for_ee72a0d9_and_stale_parent() -> None:
    assert dl240_named_gate.source_is_post_fix(dl240_named_gate.ISSUE_5814_FIX_SOURCE_SHA)
    assert not dl240_named_gate.source_is_post_fix(dl240_named_gate.STALE_DL240_SOURCE_SHA)


@pytest.mark.parametrize(
    "returncode", [0, 1, 128], ids=["ancestor", "non-ancestor", "lookup-error"]
)
def test_source_is_post_fix_git_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, returncode: int
) -> None:
    source_sha = "21bef43d138e5693b3cf47ea180b0751fa14f5f1"

    def merge_base(
        command: list[str], *, cwd: Path, capture_output: bool, text: bool, timeout: int
    ) -> subprocess.CompletedProcess[str]:
        assert command == [
            "git",
            "merge-base",
            "--is-ancestor",
            dl240_named_gate.ISSUE_5814_FIX_SOURCE_SHA,
            source_sha,
        ]
        assert cwd == tmp_path
        assert capture_output and text and timeout == 30
        return subprocess.CompletedProcess(command, returncode, "", "fatal: bad object")

    monkeypatch.setattr(subprocess, "run", merge_base)
    if returncode == 128:
        with pytest.raises(RuntimeError, match="bad object"):
            dl240_named_gate.source_is_post_fix(source_sha, repo_root=tmp_path)
    else:
        assert dl240_named_gate.source_is_post_fix(source_sha, repo_root=tmp_path) == (
            returncode == 0
        )


def test_github_token_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", " primary ")
    monkeypatch.setenv("GH_TOKEN", "secondary")
    monkeypatch.setenv("WORKFLOWS_TOKEN", "fallback")
    assert dl240_named_gate._github_token() == "primary"
    monkeypatch.setenv("GITHUB_TOKEN", " ")
    assert dl240_named_gate._github_token() == "secondary"
    monkeypatch.delenv("GH_TOKEN")
    assert dl240_named_gate._github_token() == "fallback"
    monkeypatch.delenv("WORKFLOWS_TOKEN")
    assert dl240_named_gate._github_token() is None


def test_check_deliberate_break_line_23_matches_workflows_source() -> None:
    source = Path(__file__).resolve().parents[2] / "scripts" / "check_deliberate_break.py"
    assert dl240_named_gate.check_deliberate_break_line_23(source.read_text(encoding="utf-8"))


def test_scan_pre_fix_mixedcase_literals_detects_stale_alias() -> None:
    mutant = "_subpsubpImpoOSEr_ERRORS = (OSError,)\n"
    hits = dl240_named_gate.scan_pre_fix_mixedcase_literals(mutant)
    assert hits == ("_subpsubpImpoOSEr_ERRORS",)
    fixed = dl240_named_gate.scan_pre_fix_mixedcase_literals(
        f"{dl240_named_gate.EXPECTED_CHECK_DELIBERATE_BREAK_LINE_23} = (OSError,)\n"
    )
    assert not fixed


@pytest.fixture
def green_gate() -> dl240_named_gate.Dl240LintRuffGate:
    return dl240_named_gate.Dl240LintRuffGate(
        pr_number=dl240_named_gate.DOC_LINEAGE_SYNC_PR,
        head_sha=dl240_named_gate.POST_PROMOTION_HEAD_SHA,
        source_sha=dl240_named_gate.ISSUE_5814_FIX_SOURCE_SHA,
        check_run_id=int(dl240_named_gate.DL240_GREEN_LINT_RUFF_JOB_ID),
        conclusion="success",
        status="completed",
        sync_core_reports_finding=False,
        source_is_post_fix=True,
        pr_state="merged",
        check_deliberate_break_line_23_ok=True,
    )


def test_post_resync_gate_clears_sync_core_classification(
    green_gate: dl240_named_gate.Dl240LintRuffGate,
) -> None:
    assert green_gate.head_regenerated
    assert green_gate.post_promotion_acceptance_met
    assert not dl240_named_gate.sync_core_should_report_dl240_finding(green_gate)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("check_deliberate_break_line_23_ok", False),
        ("shipment_pre_fix_literal_hits", ("_subpsubpImpoOSEr_ERRORS",)),
        ("head_sha", dl240_named_gate.CLOSED_240_FINAL_HEAD_SHA),
        ("conclusion", "failure"),
        ("status", "in_progress"),
        ("sync_core_reports_finding", True),
    ],
)
def test_post_promotion_rejects_each_blocker(
    green_gate: dl240_named_gate.Dl240LintRuffGate, field: str, value: object
) -> None:
    assert green_gate.post_promotion_acceptance_met
    assert not replace(green_gate, **{field: value}).post_promotion_acceptance_met


def test_shipment_rejects_only_json_value_legacy_alias(
    monkeypatch: pytest.MonkeyPatch, green_gate: dl240_named_gate.Dl240LintRuffGate
) -> None:
    sources = {
        dl240_named_gate.CHECK_DELIBERATE_BREAK_PATH: (
            "\n" * 22 + f"{dl240_named_gate.EXPECTED_CHECK_DELIBERATE_BREAK_LINE_23} = ()\n"
        ),
        "tools/llm_provider.py": "_jsonValu_ERRORS = (ValueError,)\n",
    }
    monkeypatch.setattr(
        dl240_named_gate,
        "fetch_repository_text_at_ref",
        lambda repo, path, ref, token: sources.get(path, ""),
    )
    line_23_ok, hits = dl240_named_gate.verify_shipment_sources_at_ref(
        green_gate.head_sha, token=""
    )
    gate = replace(green_gate, check_deliberate_break_line_23_ok=line_23_ok)
    assert gate.shipment_sources_accepted
    assert line_23_ok
    assert not replace(gate, shipment_pre_fix_literal_hits=hits).shipment_sources_accepted
    assert hits == ("_jsonValu_ERRORS",)


@pytest.mark.parametrize("main", [dl240_named_gate.main, clearance.main], ids=["gate", "clearance"])
def test_cli_handles_git_merge_base_timeout(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    main: Callable[[list[str]], int],
) -> None:
    monkeypatch.setattr(
        api_client,
        "fetch_pull_request",
        lambda repo, pr, token: {
            "head": {"sha": dl240_named_gate.POST_PROMOTION_HEAD_SHA},
            "body": "**Source SHA:** `21bef43d138e5693b3cf47ea180b0751fa14f5f1`",
        },
    )
    monkeypatch.setattr(api_client, "fetch_commit_check_runs", lambda *args: {"check_runs": []})
    monkeypatch.setattr(
        dl240_named_gate, "verify_shipment_sources_at_ref", lambda ref, token=None: (True, ())
    )

    def timeout(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(command, 30)

    monkeypatch.setattr(subprocess, "run", timeout)
    assert main(["--json"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "git merge-base timed out" in captured.err
    assert "Traceback" not in captured.err


def test_stale_sync_pr_keeps_sync_core_finding() -> None:
    pseudo_log = dr196_named_gate.annotations_to_github_log(
        json.loads(_RED_ANNOTATIONS.read_text(encoding="utf-8"))
    )
    gate = dl240_named_gate.Dl240LintRuffGate(
        pr_number=dl240_named_gate.DOC_LINEAGE_ORIGINAL_PR,
        head_sha=dl240_named_gate.PRE_REGENERATION_HEAD_SHA,
        source_sha=dl240_named_gate.STALE_DL240_SOURCE_SHA,
        check_run_id=int(dl240_named_gate.DL240_RED_LINT_RUFF_JOB_ID),
        conclusion="failure",
        status="completed",
        sync_core_reports_finding=dl240_classifier.reports_dr196_check_deliberate_break_n816(
            pseudo_log
        ),
        source_is_post_fix=False,
    )
    assert not gate.head_regenerated
    assert not gate.post_promotion_acceptance_met
    assert dl240_named_gate.sync_core_should_report_dl240_finding(gate)


def test_green_annotations_fixture_clears_sync_core_finding() -> None:
    annotations = json.loads(_GREEN_ANNOTATIONS.read_text(encoding="utf-8"))
    pseudo_log = dr196_named_gate.annotations_to_github_log(annotations)
    assert not dl240_classifier.reports_dr196_check_deliberate_break_n816(pseudo_log)


def test_source_is_post_fix_rejects_empty_and_short_file_check() -> None:
    assert not dl240_named_gate.source_is_post_fix(None)
    assert not dl240_named_gate.source_is_post_fix("")
    assert not dl240_named_gate.check_deliberate_break_line_23("only\ntwo\nlines\n")


def test_fetch_repository_text_at_ref_decodes_and_validates_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    encoded = base64.b64encode(b"line1\nline2\n").decode("ascii")
    monkeypatch.setattr(
        api_client,
        "request_json_once",
        lambda method, path, token: {"content": encoded},
    )
    assert (
        dl240_named_gate.fetch_repository_text_at_ref(
            dl240_named_gate.DOC_LINEAGE,
            dl240_named_gate.CHECK_DELIBERATE_BREAK_PATH,
            dl240_named_gate.POST_PROMOTION_HEAD_SHA,
            None,
        )
        == "line1\nline2\n"
    )

    monkeypatch.setattr(api_client, "request_json_once", lambda method, path, token: {})
    with pytest.raises(RuntimeError, match="missing content"):
        dl240_named_gate.fetch_repository_text_at_ref(
            dl240_named_gate.DOC_LINEAGE,
            dl240_named_gate.CHECK_DELIBERATE_BREAK_PATH,
            dl240_named_gate.POST_PROMOTION_HEAD_SHA,
            None,
        )


def test_verify_shipment_sources_at_ref_clean_and_mutated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clean_lines = "\n" * 22 + f"{dl240_named_gate.EXPECTED_CHECK_DELIBERATE_BREAK_LINE_23} = ()\n"
    monkeypatch.setattr(
        dl240_named_gate,
        "fetch_repository_text_at_ref",
        lambda repo, path, ref, token: (
            clean_lines if path == dl240_named_gate.CHECK_DELIBERATE_BREAK_PATH else "ok = True\n"
        ),
    )
    line_23_ok, hits = dl240_named_gate.verify_shipment_sources_at_ref(
        dl240_named_gate.POST_PROMOTION_HEAD_SHA,
        token="",
    )
    assert line_23_ok is True
    assert hits == ()

    mutated_lines = "\n" * 22 + "_subpsubpImpoOSEr_ERRORS = (OSError,)\n"
    monkeypatch.setattr(
        dl240_named_gate,
        "fetch_repository_text_at_ref",
        lambda repo, path, ref, token: (
            mutated_lines
            if path == dl240_named_gate.CHECK_DELIBERATE_BREAK_PATH
            else "_jsonVali_ERRORS = (ValueError,)\n"
        ),
    )
    line_23_ok, hits = dl240_named_gate.verify_shipment_sources_at_ref(
        dl240_named_gate.POST_PROMOTION_HEAD_SHA,
        token="",
    )
    assert line_23_ok is False
    assert hits == ("_subpsubpImpoOSEr_ERRORS", "_jsonVali_ERRORS")


def test_fetch_dl240_lint_ruff_gate_post_promotion_and_stale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        api_client,
        "fetch_pull_request",
        lambda repo, pr, token: {
            "state": "closed",
            "head": {"sha": dl240_named_gate.POST_PROMOTION_HEAD_SHA},
            "body": f"**Source SHA:** `{dl240_named_gate.ISSUE_5814_FIX_SOURCE_SHA}`",
        },
    )
    monkeypatch.setattr(
        api_client,
        "fetch_commit_check_runs",
        lambda owner, repo, sha, token: {
            "check_runs": [
                {
                    "id": int(dl240_named_gate.DL240_GREEN_LINT_RUFF_JOB_ID),
                    "name": dl240_named_gate.LINT_RUFF_CHECK_NAME,
                    "status": "completed",
                    "conclusion": "success",
                }
            ]
        },
    )
    monkeypatch.setattr(
        api_client,
        "fetch_check_run_annotations",
        lambda owner, repo, check_id, token: [],
    )
    monkeypatch.setattr(
        dl240_named_gate,
        "verify_shipment_sources_at_ref",
        lambda ref, token=None: (True, ()),
    )
    gate = dl240_named_gate.fetch_dl240_lint_ruff_gate()
    assert gate.post_promotion_acceptance_met
    assert not gate.resync_metadata_pending

    monkeypatch.setattr(
        api_client,
        "fetch_pull_request",
        lambda repo, pr, token: {
            "state": "closed",
            "head": {"sha": dl240_named_gate.PRE_REGENERATION_HEAD_SHA},
            "body": f"**Source SHA:** `{dl240_named_gate.STALE_DL240_SOURCE_SHA}`",
        },
    )
    stale_gate = dl240_named_gate.fetch_dl240_lint_ruff_gate()
    assert not stale_gate.head_regenerated
    assert stale_gate.resync_metadata_pending
    assert not stale_gate.post_promotion_acceptance_met


def test_main_cli_outputs_cleared_pending_and_api_error(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cleared_gate = dl240_named_gate.Dl240LintRuffGate(
        pr_number=dl240_named_gate.DOC_LINEAGE_SYNC_PR,
        head_sha=dl240_named_gate.POST_PROMOTION_HEAD_SHA,
        source_sha=dl240_named_gate.ISSUE_5814_FIX_SOURCE_SHA,
        check_run_id=int(dl240_named_gate.DL240_GREEN_LINT_RUFF_JOB_ID),
        conclusion="success",
        status="completed",
        sync_core_reports_finding=False,
        source_is_post_fix=True,
        pr_state="closed",
        check_deliberate_break_line_23_ok=True,
    )
    monkeypatch.setattr(dl240_named_gate, "fetch_dl240_lint_ruff_gate", lambda: cleared_gate)
    assert dl240_named_gate.main(["--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["post_promotion_acceptance_met"] is True
    assert payload["maint68_resync_hint"] is None

    assert dl240_named_gate.main([]) == 0
    assert "cleared: Doc-Lineage#251" in capsys.readouterr().out

    pending_gate = dl240_named_gate.Dl240LintRuffGate(
        pr_number=dl240_named_gate.DOC_LINEAGE_ORIGINAL_PR,
        head_sha=dl240_named_gate.PRE_REGENERATION_HEAD_SHA,
        source_sha=dl240_named_gate.STALE_DL240_SOURCE_SHA,
        check_run_id=int(dl240_named_gate.DL240_RED_LINT_RUFF_JOB_ID),
        conclusion="failure",
        status="completed",
        sync_core_reports_finding=True,
        source_is_post_fix=False,
    )
    monkeypatch.setattr(dl240_named_gate, "fetch_dl240_lint_ruff_gate", lambda: pending_gate)
    assert dl240_named_gate.main([]) == 1
    err = capsys.readouterr().err
    assert "pending: Doc-Lineage lint-ruff" in err
    assert dl240_named_gate.DOC_LINEAGE in err

    def _boom() -> dl240_named_gate.Dl240LintRuffGate:
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(dl240_named_gate, "fetch_dl240_lint_ruff_gate", _boom)
    assert dl240_named_gate.main([]) == 2
    assert "lookup error:" in capsys.readouterr().err


@pytest.mark.slow
def test_live_gate_matches_pinned_fixtures_after_promotion() -> None:
    """Live GitHub state must satisfy #5837 post-promotion acceptance or remain pinned."""
    gate = dl240_named_gate.fetch_dl240_lint_ruff_gate()
    if gate.post_promotion_acceptance_met:
        assert gate.head_regenerated
        assert gate.conclusion == "success"
        assert not gate.sync_core_reports_finding
        green = json.loads(_GREEN_ANNOTATIONS.read_text(encoding="utf-8"))
        pseudo = dr196_named_gate.annotations_to_github_log(green)
        assert not dl240_classifier.reports_dr196_check_deliberate_break_n816(pseudo)
        return
    if gate.conclusion == "failure" and gate.sync_core_reports_finding:
        red = json.loads(_RED_ANNOTATIONS.read_text(encoding="utf-8"))
        pseudo = dr196_named_gate.annotations_to_github_log(red)
        assert dl240_classifier.reports_dr196_check_deliberate_break_n816(pseudo)
    else:
        assert (
            gate.sync_core_reports_finding
            == dl240_named_gate.sync_core_should_report_dl240_finding(gate)
        )


@pytest.mark.slow
def test_live_dl240_named_gate_reports_cleared_after_maint68_promotion() -> None:
    gate = dl240_named_gate.fetch_dl240_lint_ruff_gate()
    if gate.post_promotion_acceptance_met:
        assert gate.head_sha.lower() == dl240_named_gate.POST_PROMOTION_HEAD_SHA.lower()
        assert gate.check_deliberate_break_line_23_ok
        assert gate.shipment_sources_accepted
        assert not dl240_named_gate.sync_core_should_report_dl240_finding(gate)
        return
    assert (
        gate.head_sha.lower()
        in {
            dl240_named_gate.PRE_REGENERATION_HEAD_SHA.lower(),
            dl240_named_gate.CLOSED_240_FINAL_HEAD_SHA.lower(),
        }
        or not gate.head_regenerated
    )
