"""Coverage gaps for tools/verifier_corpus_evidence.py (Workflows#6305)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from tools import verifier_corpus_evidence as vce

ROOT = Path(__file__).resolve().parents[2]
CANONICAL = ROOT / "tests/fixtures/verification_event/canonical.json"

IDENTITY = {
    "repo": "stranske/example",
    "pr": "7",
    "head_sha": "a" * 40,
    "evaluated_sha": "b" * 40,
    "run_id": "99",
    "run_attempt": "1",
}


def _write_manifest(tmp_path: Path, manifest: dict) -> Path:
    path = tmp_path / "verification-event-manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def _content_hash(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode("utf-8")
    ).hexdigest()


def _manifest_with_hashes(manifest: dict) -> dict:
    event = manifest["verification_event"]
    if "request" in manifest:
        event["request_sha256"] = _content_hash(manifest["request"])
    if "material" in manifest:
        event["material_sha256"] = _content_hash(manifest["material"])
    core = {
        key: event[key]
        for key in (
            "schema",
            "repo",
            "pr",
            "head_sha",
            "evaluated_sha",
            "request_sha256",
            "material_sha256",
        )
    }
    event["event_id"] = hashlib.sha256(
        json.dumps(core, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    manifest.setdefault(
        "assessment_identity",
        {
            "mode": "evaluate",
            "provider": "anthropic",
            "model": "claude-sonnet-5-5",
            "canonical": True,
        },
    )
    return manifest


def test_event_metadata_rejects_invalid_verification_event_id(tmp_path):
    manifest = json.loads(CANONICAL.read_text(encoding="utf-8"))
    manifest["verification_event"]["event_id"] = "0" * 64
    _write_manifest(tmp_path, manifest)
    with pytest.raises(ValueError, match="Invalid collector verification event"):
        vce.event_metadata(tmp_path / "verification-event-manifest.json")


def test_event_metadata_rejects_request_material_hash_mismatch(tmp_path):
    manifest = json.loads(CANONICAL.read_text(encoding="utf-8"))
    manifest = _manifest_with_hashes(manifest)
    manifest["material"]["required_evidence"] = [{"kind": "note"}]
    path = _write_manifest(tmp_path, manifest)
    with pytest.raises(ValueError, match="Collected inputs do not match event hashes"):
        vce.event_metadata(path)


def test_event_metadata_requires_selected_corrective_row_in_manifest(tmp_path, monkeypatch):
    manifest = json.loads(CANONICAL.read_text(encoding="utf-8"))
    manifest = _manifest_with_hashes(manifest)
    manifest["material"]["required_evidence"] = []
    path = _write_manifest(tmp_path, manifest)
    monkeypatch.setenv(
        "VERIFICATION_MATERIAL",
        json.dumps([{"kind": "corrective_instruction", "authority": "x"}]),
    )
    with pytest.raises(ValueError, match="Selected corrective input missing"):
        vce.event_metadata(path)


def test_event_metadata_rejects_corrective_instruction_with_mismatched_subject(tmp_path):
    manifest = json.loads(CANONICAL.read_text(encoding="utf-8"))
    manifest["material"]["required_evidence"] = [
        {
            "kind": "corrective_instruction",
            "authority": "native_same_principal_dispatch",
            "owner_instruction": {"repository": "other/repo"},
            "corrective_pr": {"number": "99", "head_sha": "c" * 40},
        }
    ]
    manifest = _manifest_with_hashes(manifest)
    with pytest.raises(ValueError, match="Corrective input native subject differs"):
        vce.event_metadata(_write_manifest(tmp_path, manifest))


def test_event_metadata_accepts_native_corrective_instruction(tmp_path):
    manifest = json.loads(CANONICAL.read_text(encoding="utf-8"))
    manifest["verification_event"].update(
        {"repo": IDENTITY["repo"], "pr": IDENTITY["pr"], "head_sha": IDENTITY["head_sha"]}
    )
    manifest["material"]["required_evidence"] = [
        {
            "kind": "corrective_instruction",
            "authority": "native_same_principal_dispatch",
            "owner_instruction": {"repository": IDENTITY["repo"]},
            "corrective_pr": {"number": IDENTITY["pr"], "head_sha": IDENTITY["head_sha"]},
        }
    ]
    manifest = _manifest_with_hashes(manifest)
    meta = vce.event_metadata(_write_manifest(tmp_path, manifest))
    assert (
        meta["corrective_verification_input"]["schema"] == "closer-corrective-verification-input/v1"
    )


def test_event_metadata_validates_predecessor_and_basis(tmp_path):
    manifest = json.loads(CANONICAL.read_text(encoding="utf-8"))
    manifest = _manifest_with_hashes(manifest)
    manifest["verification_request_basis"] = "c" * 64
    manifest["predecessor_event_id"] = "d" * 64
    meta = vce.event_metadata(_write_manifest(tmp_path, manifest))
    assert meta["verification_request_basis"] == "c" * 64
    assert meta["predecessor_event_id"] == "d" * 64


def test_event_metadata_rejects_invalid_predecessor(tmp_path):
    manifest = json.loads(CANONICAL.read_text(encoding="utf-8"))
    manifest = _manifest_with_hashes(manifest)
    manifest["predecessor_event_id"] = "bad"
    with pytest.raises(ValueError, match="Invalid verification predecessor"):
        vce.event_metadata(_write_manifest(tmp_path, manifest))


def test_decision_from_results_rejects_unknown_provider_verdict():
    rows = [{"used_llm": True, "verdict": "WEIRD", "error": None}]
    assert vce.decision_from_results(rows, IDENTITY, ci_failed="false") is None


def test_decision_from_results_requires_ci_failed_floor():
    rows = [{"used_llm": True, "verdict": "PASS", "error": None}]
    assert vce.decision_from_results(rows, IDENTITY, ci_failed=None) is None
    decision = vce.decision_from_results(rows, IDENTITY, ci_failed="false")
    assert decision is not None and decision["verdict"] == "PASS"


def test_authoritative_verifier_rejects_missing_checkout(tmp_path):
    tools_pkg = tmp_path / "tools"
    tools_pkg.mkdir()
    tools_pkg.joinpath("__init__.py").write_text("", encoding="utf-8")
    tools_pkg.joinpath("verifier_corpus_evidence.py").write_text(
        (ROOT / "tools/verifier_corpus_evidence.py").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    env = {
        key: value for key, value in os.environ.items() if key not in {"PYTHONPATH", "PYTHONHOME"}
    }
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from tools.verifier_corpus_evidence import authoritative_verifier; "
            "authoritative_verifier()",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "ImportError" in result.stderr + result.stdout


def test_joined_decision_rejects_forged_identity_fields():
    decision = {
        "schema": vce.MARKER,
        "repo": IDENTITY["repo"],
        "pr": IDENTITY["pr"],
        "head_sha": IDENTITY["head_sha"],
        "evaluated_sha": IDENTITY["evaluated_sha"],
        "run_id": IDENTITY["run_id"],
        "run_attempt": IDENTITY["run_attempt"],
        "verdict": "PASS",
        "ci_failed": False,
        "provider_verdicts": ["PASS"],
        "source_url": f"https://github.com/{IDENTITY['repo']}/pull/{IDENTITY['pr']}#issuecomment-1",
    }
    record = {**IDENTITY, "merge_sha": IDENTITY["evaluated_sha"], "verifier_decision": decision}
    assert vce.joined_decision(record) == decision
    record["head_sha"] = "c" * 40
    assert vce.joined_decision(record) is None


def test_decision_from_comments_reads_newest_actions_marker():
    decision = {
        "schema": vce.MARKER,
        "repo": IDENTITY["repo"],
        "pr": IDENTITY["pr"],
        "head_sha": IDENTITY["head_sha"],
        "evaluated_sha": IDENTITY["evaluated_sha"],
        "run_id": IDENTITY["run_id"],
        "run_attempt": IDENTITY["run_attempt"],
        "verdict": "PASS",
        "ci_failed": False,
        "provider_verdicts": ["PASS"],
    }
    marker = f"<!-- {vce.MARKER} {json.dumps(decision, sort_keys=True)} -->"
    record = {**IDENTITY, "merge_sha": IDENTITY["evaluated_sha"]}
    comments = [
        {"author": {"login": "human"}, "body": "noise", "url": "https://example.test/1"},
        {
            "author": {"login": "github-actions[bot]"},
            "body": marker,
            "url": f"https://github.com/{IDENTITY['repo']}/pull/{IDENTITY['pr']}#issuecomment-9",
        },
    ]
    admitted = vce.decision_from_comments(record, comments)
    assert admitted is not None
    assert admitted["source_url"].endswith("comment-9")


def test_decision_from_comments_skips_invalid_json_markers():
    record = {**IDENTITY, "merge_sha": IDENTITY["evaluated_sha"]}
    comments = [
        {
            "author": {"login": "github-actions"},
            "body": f"<!-- {vce.MARKER} {{not json}} -->",
            "url": "https://github.com/o/r/issues/1#issuecomment-1",
        }
    ]
    assert vce.decision_from_comments(record, comments) is None


def test_settled_verdict_maps_non_pass_providers():
    assert vce.settled_verdict(None) == "UNVERIFIABLE_INPUT"
    assert vce.settled_verdict({"verdict": "PASS", "provider_verdicts": ["PASS"]}) == "PASS"
    assert vce.settled_verdict({"verdict": "NON_PASS", "provider_verdicts": ["FAIL"]}) == "FAIL"
    assert (
        vce.settled_verdict({"verdict": "NON_PASS", "provider_verdicts": ["CONCERNS"]})
        == "CONCERNS"
    )


def test_validated_payload_rejects_non_array_compare_results():
    with pytest.raises(ValueError, match="Comparison results must be an array"):
        vce.validated_payload({"results": "not-a-list"}, mode="compare")


def test_admitted_decision_rejects_malformed_execution_receipt(tmp_path):
    payload = tmp_path / "evaluation.json"
    receipt = tmp_path / "receipt.json"
    payload.write_text('{"used_llm": true, "verdict": "PASS", "concerns": []}', encoding="utf-8")
    receipt.write_text('{"outputs": "not-a-dict"}', encoding="utf-8")
    assert (
        vce.admitted_decision(payload, receipt, IDENTITY, mode="evaluate", ci_failed="false")
        is None
    )


def test_main_requires_comment_or_print_flags(tmp_path):
    payload = tmp_path / "evaluation.json"
    receipt = tmp_path / "receipt.json"
    payload.write_text("{}", encoding="utf-8")
    receipt.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit):
        vce.main(
            [
                "--evaluation",
                str(payload),
                "--execution-receipt",
                str(receipt),
            ]
        )


def test_main_print_verdict_without_comment(tmp_path, monkeypatch, capsys):
    from tests.workflows.test_verifier_evaluation_transport import _payload, _run

    _, outputs, _ = _run(tmp_path, raw=_payload())
    receipt_path = tmp_path / "evaluation-execution.json"
    payload_path = tmp_path / "evaluation.json"
    env = {
        **os.environ,
        "GITHUB_REPOSITORY": IDENTITY["repo"],
        "PR_NUMBER": IDENTITY["pr"],
        "PR_HEAD_SHA": IDENTITY["head_sha"],
        "EVALUATED_SHA": IDENTITY["evaluated_sha"],
        "GITHUB_RUN_ID": IDENTITY["run_id"],
        "GITHUB_RUN_ATTEMPT": IDENTITY["run_attempt"],
        "CI_FAILED": "false",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    vce.main(
        [
            "--evaluation",
            str(payload_path),
            "--execution-receipt",
            str(receipt_path),
            "--print-verdict",
        ]
    )
    assert capsys.readouterr().out.strip() in {"PASS", "UNVERIFIABLE_INPUT", "CONCERNS", "FAIL"}


def test_main_comment_settles_verdict_and_strips_stale_markers(tmp_path, monkeypatch):
    from tests.workflows.test_verifier_evaluation_transport import _payload, _run

    _, outputs, _ = _run(tmp_path, raw=_payload())
    comment = tmp_path / "evaluation-comment.md"
    comment.write_text(
        "**Verdict:** PENDING\n\n<!-- verifier-corpus-decision/v1 "
        '{"verdict":"PASS","stale":true} -->\n',
        encoding="utf-8",
    )
    env = {
        "GITHUB_REPOSITORY": IDENTITY["repo"],
        "PR_NUMBER": IDENTITY["pr"],
        "PR_HEAD_SHA": IDENTITY["head_sha"],
        "EVALUATED_SHA": IDENTITY["evaluated_sha"],
        "GITHUB_RUN_ID": IDENTITY["run_id"],
        "GITHUB_RUN_ATTEMPT": IDENTITY["run_attempt"],
        "CI_FAILED": "false",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    vce.main(
        [
            "--evaluation",
            str(tmp_path / "evaluation.json"),
            "--execution-receipt",
            str(tmp_path / "evaluation-execution.json"),
            "--comment",
            str(comment),
        ]
    )
    text = comment.read_text(encoding="utf-8")
    assert "**Verdict:**" in text
    assert "PENDING" not in text
    assert '"stale"' not in text
