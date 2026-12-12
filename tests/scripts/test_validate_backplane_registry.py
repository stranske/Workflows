from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock

import pytest
from scripts import validate_backplane_registry as vbr

ROOT = Path(__file__).resolve().parents[2]
VALIDATION_TIME = datetime(2026, 9, 14, tzinfo=UTC)


@pytest.fixture(autouse=True)
def fixed_validation_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    # Gate run 34913714874 failed when the live deferrals expired on September 15.
    # Unit tests use a known time; the operational CLI still checks the real clock.
    clock = Mock(wraps=datetime)
    clock.now.return_value = VALIDATION_TIME
    monkeypatch.setattr(vbr, "datetime", clock)


def _registry() -> dict:
    registry = json.loads((ROOT / "config" / "backplane_participants.json").read_text())
    # Each reference-run refresh moves the live evidence timestamp forward, past the
    # fixed clock above. Pin it to that clock so a refresh needs no test edit; the
    # CLI and Health 78 still check the live timestamp against the real clock.
    for entry in registry.get("participants", []):
        evidence = entry.get("reference_run_evidence") if isinstance(entry, dict) else None
        if isinstance(evidence, dict) and isinstance(evidence.get("generated_at"), str):
            generated_at = vbr._parse_aware_datetime(evidence["generated_at"])
            if generated_at is not None and generated_at > VALIDATION_TIME:
                evidence["generated_at"] = VALIDATION_TIME.isoformat()
    return registry


def _pension_conformant_entry(registry: dict) -> dict:
    for entry in registry["participants"]:
        if entry["repo"] == "stranske/Pension-Data":
            return entry
    raise AssertionError("missing Pension-Data participant")


def test_registry_has_no_tbd_placeholders_and_validates() -> None:
    registry = _registry()
    findings = vbr.validate_registry(registry)

    # The registry must be structurally valid at the fixed validation time. A
    # reference run aging past the 7-day window is a non-blocking "stale" finding:
    # it is surfaced by the dedicated backplane lane (health-78) but must not fail
    # this structural check, which runs in the required suite for every unrelated PR.
    assert vbr.blocking_findings(findings) == []
    assert "TBD" not in json.dumps(registry)


def test_stale_reference_run_is_non_blocking_severity() -> None:
    registry = copy.deepcopy(_registry())
    entry = _pension_conformant_entry(registry)
    entry["reference_run_evidence"]["generated_at"] = "2026-01-01T00:00:00Z"

    findings = vbr.validate_registry(registry)

    stale = [f for f in findings if f.message == "reference run is stale"]
    assert stale
    assert all(f.severity == vbr.STALE_SEVERITY for f in stale)
    # Staleness alone must not block: no structural (error-severity) findings remain.
    assert vbr.blocking_findings(findings) == []


def test_structural_defects_remain_blocking_despite_staleness_carveout() -> None:
    # Deliberate-break guard: the freshness carve-out must not weaken structural
    # validation. A malformed reference run (missing sha256) still blocks.
    registry = copy.deepcopy(_registry())
    entry = _pension_conformant_entry(registry)
    del entry["reference_run_evidence"]["reference_run_sha256"]

    findings = vbr.validate_registry(registry)

    assert vbr.blocking_findings(findings)


def _write_stale_registry(tmp_path: Path) -> Path:
    registry = copy.deepcopy(_registry())
    entry = _pension_conformant_entry(registry)
    entry["reference_run_evidence"]["generated_at"] = "2026-01-01T00:00:00Z"
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")
    return registry_path


def test_cli_staleness_is_warning_only_by_default(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    registry_path = _write_stale_registry(tmp_path)

    # Warning-only: a stale-but-structurally-valid registry must not fail the job,
    # so an expired freshness window can't wedge unrelated CI.
    assert vbr.main(["--json", str(registry_path)]) == 0

    report = json.loads(capsys.readouterr().out)
    assert report["stale_count"] >= 1
    assert report["blocking_count"] == 0
    assert report["blocking_ok"] is True
    assert report["ok"] is False  # not fully clean; freshness is surfaced


def test_cli_enforce_freshness_makes_staleness_blocking(tmp_path: Path) -> None:
    registry_path = _write_stale_registry(tmp_path)

    assert vbr.main(["--enforce-freshness", str(registry_path)]) == 1


def test_cli_emits_github_warning_annotation_for_staleness(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    registry_path = _write_stale_registry(tmp_path)

    vbr.main([str(registry_path)])

    # Warning annotation is emitted on stderr so it surfaces even in --json mode.
    err = capsys.readouterr().err
    assert "::warning::" in err
    assert "reference run is stale" in err


def test_parent_issue_and_inactive_participants_are_explicit() -> None:
    registry = _registry()

    assert registry["parent_issue"] == "stranske/Workflows#2743"
    for entry in registry["participants"]:
        assert entry["parent_issue"] == registry["parent_issue"]
        if entry["repo"] not in {
            "stranske/Pension-Data",
            "stranske/Inv-Man-Intake",
            "stranske/Manager-Database",
        }:
            assert entry["issue"] is None
            assert entry["issue_deferred"]["reason"]
            assert entry["reference_state"] in {"missing", "not-applicable"}


def test_inv_man_is_only_emitted_evidence_closure_participant() -> None:
    entries = [
        entry
        for entry in _registry()["participants"]
        if entry.get("emitted_evidence_policy") is not None
    ]
    assert [entry["repo"] for entry in entries] == ["stranske/Inv-Man-Intake"]
    assert entries[0]["role"] == "producer"
    assert entries[0]["status"] == "emitting"
    assert entries[0]["issue"] == "stranske/Inv-Man-Intake#949"
    assert entries[0]["emitted_evidence_policy"] == "manifest-evidence-closure/v1"


@pytest.mark.parametrize("policy", ["unknown/v1", [], {}])
def test_registry_rejects_unknown_emitted_evidence_policy(policy: object) -> None:
    registry = copy.deepcopy(_registry())
    entry = next(
        item for item in registry["participants"] if item["repo"] == "stranske/Inv-Man-Intake"
    )
    entry["emitted_evidence_policy"] = policy

    findings = vbr.validate_registry(registry)
    assert any(finding.path.endswith("emitted_evidence_policy") for finding in findings)


def test_registry_rejects_consumer_emitted_evidence_policy() -> None:
    registry = copy.deepcopy(_registry())
    entry = next(
        item for item in registry["participants"] if item["repo"] == "stranske/Inv-Man-Intake"
    )
    entry["role"] = "consumer"

    findings = vbr.validate_registry(registry)
    assert any("producer or bridge" in finding.message for finding in findings)


@pytest.mark.parametrize("status", ["none", "candidate", "planned"])
def test_registry_rejects_inactive_emitted_evidence_policy(status: str) -> None:
    registry = copy.deepcopy(_registry())
    entry = next(
        item for item in registry["participants"] if item["repo"] == "stranske/Inv-Man-Intake"
    )
    entry["status"] = status

    findings = vbr.validate_registry(registry)
    assert any("requires emitting or conformant status" in finding.message for finding in findings)


def test_pension_conformant_entry_has_live_reference_evidence() -> None:
    entry = _pension_conformant_entry(_registry())

    assert entry["issue"] == "stranske/Pension-Data#703"
    assert entry["status"] == "conformant"
    assert entry["reference_state"] == "valid"
    evidence = entry["reference_run_evidence"]
    assert evidence["source_issue"] == "stranske/Pension-Data#703"
    assert evidence["producer_pr"] == "stranske/Pension-Data#704"
    assert evidence["run_id"] == "pension-data-one-pdf-reference"
    # A refresh replaces the run, hashes and follow-up refs; check their shape, not
    # the values of one past run.
    for key in ("verifier_followup_issue", "verifier_followup_pr"):
        assert evidence[key].startswith("stranske/Pension-Data#")
    for key in ("reference_run_sha256", "manifest_artifact_sha256", "conformance_report_sha256"):
        assert vbr.SHA256_RE.fullmatch(evidence[key])
    for key in ("emit_reference_run_url", "conformance_run_url"):
        assert evidence[key].startswith("https://github.com/stranske/Pension-Data/actions/runs/")
        assert vbr.RUN_JOB_URL_RE.fullmatch(evidence[key])
    assert evidence["disposition_comment"].startswith(
        "https://github.com/stranske/Pension-Data/issues/703#issuecomment-"
    )


def test_conformant_requires_reference_evidence() -> None:
    registry = copy.deepcopy(_registry())
    entry = _pension_conformant_entry(registry)
    del entry["reference_run_evidence"]["reference_run_sha256"]

    findings = vbr.validate_registry(registry)

    assert any(
        finding.path.endswith("reference_run_evidence.reference_run_sha256")
        and finding.message == "must be sha256"
        for finding in findings
    )


@pytest.mark.parametrize("bad_run_id", [123, ["pension-run"], ""])
def test_reference_run_id_must_be_non_empty_string(bad_run_id: object) -> None:
    registry = copy.deepcopy(_registry())
    entry = _pension_conformant_entry(registry)
    entry["reference_run_evidence"]["run_id"] = bad_run_id

    findings = vbr.validate_registry(registry)

    assert any(
        finding.path.endswith("reference_run_evidence.run_id")
        and finding.message == "must be populated"
        for finding in findings
    )


def test_strict_cli_flag_matches_documented_invocation(tmp_path: Path) -> None:
    registry = copy.deepcopy(_registry())
    entry = _pension_conformant_entry(registry)
    entry["reference_run_evidence"]["generated_at"] = VALIDATION_TIME.isoformat()
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")

    assert vbr.main(["--strict", str(registry_path)]) == 0


def test_deferred_issue_reason_must_be_non_empty_string() -> None:
    registry = copy.deepcopy(_registry())
    entry = registry["participants"][1]
    entry["issue_deferred"]["reason"] = {"text": "not a string"}

    findings = vbr.validate_registry(registry)

    assert any(
        finding.path.endswith("issue_deferred.reason")
        and finding.message == "deferred issue needs a reason"
        for finding in findings
    )


@pytest.mark.parametrize(
    "claim",
    [
        # The sentence the registry carried from 2026-10-15 to 2026-12-02. The owner released
        # the hold on 2026-10-16; the copy here could not be released with it.
        "Owner drain-only intake hold reaffirmed 2026-10-14: do not create or select new"
        " implementation issues until existing lanes wrap up.",
        "The owner holds intake until existing lanes wrap up.",
    ],
)
def test_deferral_reason_citing_an_owner_hold_is_blocking(claim: str) -> None:
    registry = copy.deepcopy(_registry())
    registry["participants"][1]["issue_deferred"]["reason"] += f" {claim}"

    findings = vbr.blocking_findings(vbr.validate_registry(registry))

    assert [(finding.path, finding.message) for finding in findings] == [
        (
            "participants[1].issue_deferred.reason",
            "deferral reason cites an owner hold; state the repository fact only",
        )
    ]


@pytest.mark.parametrize(
    "reason",
    [
        "Deferred until the owner of the holdings diff selects an issue.",
        "Deferred until the owner measures the cache hold time.",
    ],
)
def test_deferral_reason_may_use_hold_in_other_senses(reason: str) -> None:
    registry = copy.deepcopy(_registry())
    registry["participants"][1]["issue_deferred"]["reason"] = reason

    assert vbr.blocking_findings(vbr.validate_registry(registry)) == []


@pytest.mark.parametrize(
    ("expires_at", "expired"),
    [
        ("2026-09-13T23:59:59Z", True),
        ("2026-09-14T00:00:00Z", True),
        ("2026-09-14T00:00:01Z", False),
    ],
)
def test_deferred_issue_expiration_boundary(expires_at: str, expired: bool) -> None:
    registry = copy.deepcopy(_registry())
    entry = registry["participants"][1]
    entry["issue_deferred"]["expires_at"] = expires_at

    findings = vbr.validate_registry(registry)

    expiration_findings = [
        finding for finding in findings if finding.message == "deferred issue expired"
    ]
    expected = vbr.Finding(
        "participants[1].issue_deferred.expires_at", "deferred issue expired", vbr.STALE_SEVERITY
    )
    assert expiration_findings == ([expected] if expired else [])


@pytest.mark.parametrize(
    "expires_at",
    [
        None,
        "",
        False,
        123,
        [],
        {},
        "invalid",
        "2026-09-13T00:00:00",
        "0001-01-01T00:00:00+01:00",
        "9999-12-31T23:59:59-01:00",
    ],
)
def test_invalid_deferral_expiry_remains_blocking(expires_at: object) -> None:
    registry = _registry()
    registry["participants"][1]["issue_deferred"]["expires_at"] = expires_at

    assert vbr.blocking_findings(vbr.validate_registry(registry)) == [
        vbr.Finding(
            "participants[1].issue_deferred.expires_at",
            "deferred issue needs timezone-aware ISO timestamp",
        )
    ]


@pytest.mark.parametrize(
    "expires_at",
    [
        "2026-09-13T00:00:00Z",
        "2026-09-14T01:00:00+01:00",
        "2026-09-13T23:00:00-01:00",
    ],
)
@pytest.mark.parametrize("strict", [False, True])
def test_expired_deferral_is_stale_warning_not_blocking(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], expires_at: str, strict: bool
) -> None:
    registry = _registry()
    _pension_conformant_entry(registry)["reference_run_evidence"][
        "generated_at"
    ] = VALIDATION_TIME.isoformat()
    registry["participants"][1]["issue_deferred"]["expires_at"] = expires_at
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")

    findings = vbr.validate_registry(registry)
    assert vbr.blocking_findings(findings) == []
    assert findings == [
        vbr.Finding(
            "participants[1].issue_deferred.expires_at",
            "deferred issue expired",
            severity=vbr.STALE_SEVERITY,
        )
    ]
    flags = ["--strict"] if strict else []
    assert vbr.main([*flags, "--json", str(registry_path)]) == 0

    output = capsys.readouterr()
    report = json.loads(output.out)
    assert report["blocking_count"] == 0
    assert report["stale_count"] == 1
    assert report["finding_count"] == 1
    assert report["blocking_ok"] is True
    assert report["ok"] is False
    assert {
        "path": "participants[1].issue_deferred.expires_at",
        "message": "deferred issue expired",
        "severity": vbr.STALE_SEVERITY,
    } in report["findings"]
    assert (
        "::warning::participants[1].issue_deferred.expires_at: deferred issue expired" in output.err
    )

    assert vbr.main([*flags, str(registry_path)]) == 0
    output = capsys.readouterr()
    assert "blocking_count=0, stale_count=1" in output.out
    assert "- participants[1].issue_deferred.expires_at: deferred issue expired" in output.out

    assert vbr.main([*flags, "--enforce-freshness", str(registry_path)]) == 1
    output = capsys.readouterr()
    assert "blocking_count=0, stale_count=1" in output.out
    assert "- participants[1].issue_deferred.expires_at: deferred issue expired" in output.out

    assert vbr.main([*flags, "--enforce-freshness", "--json", str(registry_path)]) == 1
    enforced_report = json.loads(capsys.readouterr().out)
    assert enforced_report == report


@pytest.mark.parametrize("json_output", [False, True])
@pytest.mark.parametrize("enforce_freshness", [False, True])
def test_cli_invalid_expiry_blocks_alongside_expired_deferral(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    json_output: bool,
    enforce_freshness: bool,
) -> None:
    registry = _registry()
    _pension_conformant_entry(registry)["reference_run_evidence"][
        "generated_at"
    ] = VALIDATION_TIME.isoformat()
    registry["participants"][1]["issue_deferred"]["expires_at"] = "2026-09-13T00:00:00Z"
    registry["participants"][2]["issue_deferred"]["expires_at"] = "invalid"
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")
    flags = ["--json"] if json_output else []
    if enforce_freshness:
        flags.append("--enforce-freshness")

    assert vbr.main([*flags, str(registry_path)]) == 1
    output = capsys.readouterr()
    assert (
        "::warning::participants[1].issue_deferred.expires_at: deferred issue expired" in output.err
    )
    invalid_message = (
        "participants[2].issue_deferred.expires_at: "
        "deferred issue needs timezone-aware ISO timestamp"
    )
    if json_output:
        report = json.loads(output.out)
        assert report["blocking_count"] == 1
        assert report["stale_count"] == 1
        assert report["finding_count"] == 2
        assert report["blocking_ok"] is False
        assert report["ok"] is False
        assert {
            "path": "participants[2].issue_deferred.expires_at",
            "message": "deferred issue needs timezone-aware ISO timestamp",
            "severity": vbr.ERROR_SEVERITY,
        } in report["findings"]
    else:
        assert "blocking_count=1, stale_count=1" in output.out
        assert "- participants[1].issue_deferred.expires_at: deferred issue expired" in output.out
        assert invalid_message in output.err
        assert "structurally valid" not in output.out


@pytest.mark.parametrize(
    "repo",
    [
        "stranske/Trend_Model_Project",
        "stranske/Counter_Risk",
        "stranske/Portable-Alpha-Extension-Model",
        "stranske/learning-management-system",
    ],
)
def test_cli_renewed_deferral_recovers_from_expiration(
    repo: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = _registry()
    # Check the renewal as of the registry update, rather than the older unit-test clock.
    clock = Mock(wraps=datetime)
    check_time = datetime.fromisoformat(registry["updated_at"])
    clock.now.return_value = check_time
    monkeypatch.setattr(vbr, "datetime", clock)
    _pension_conformant_entry(registry)["reference_run_evidence"][
        "generated_at"
    ] = check_time.isoformat()
    index, entry = next(
        (index, entry)
        for index, entry in enumerate(registry["participants"])
        if entry["repo"] == repo
    )
    renewed_expiry = entry["issue_deferred"]["expires_at"]
    registry_path = tmp_path / "registry.json"

    # Test the renewed, expired, and restored timestamps in freshness enforcement mode.
    for expires_at, enforced_exit_code in [
        (renewed_expiry, 0),
        ("2026-10-22T00:00:00Z", 1),
        (renewed_expiry, 0),
    ]:
        entry["issue_deferred"]["expires_at"] = expires_at
        registry_path.write_text(json.dumps(registry), encoding="utf-8")

        exit_code = vbr.main(["--enforce-freshness", "--json", str(registry_path)])
        assert exit_code == enforced_exit_code
        report = json.loads(capsys.readouterr().out)
        assert report["findings"] == (
            [
                {
                    "path": f"participants[{index}].issue_deferred.expires_at",
                    "message": "deferred issue expired",
                    "severity": vbr.STALE_SEVERITY,
                }
            ]
            if enforced_exit_code
            else []
        )
        assert report["blocking_ok"] is True


def test_stale_reference_run_is_rejected() -> None:
    registry = copy.deepcopy(_registry())
    entry = _pension_conformant_entry(registry)
    entry["reference_run_evidence"]["generated_at"] = "2026-01-01T00:00:00Z"

    findings = vbr.validate_registry(registry)

    assert any(
        finding.path.endswith("reference_run_evidence.generated_at")
        and finding.message == "reference run is stale"
        for finding in findings
    )


def test_future_reference_run_is_rejected() -> None:
    registry = copy.deepcopy(_registry())
    entry = _pension_conformant_entry(registry)
    entry["reference_run_evidence"]["generated_at"] = "2999-01-01T00:00:00Z"

    findings = vbr.validate_registry(registry)

    assert any(
        finding.path.endswith("reference_run_evidence.generated_at")
        and finding.message == "must not be in the future"
        for finding in findings
    )


def test_stale_after_hours_is_bounded() -> None:
    registry = copy.deepcopy(_registry())
    registry["stale_after_hours"] = 10**20

    findings = vbr.validate_registry(registry)

    assert any(
        finding.path == "stale_after_hours"
        and finding.message == f"stale_after_hours must be <= {vbr.MAX_STALE_AFTER_HOURS}"
        for finding in findings
    )


def test_reference_urls_are_field_specific_and_complete() -> None:
    registry = copy.deepcopy(_registry())
    evidence = _pension_conformant_entry(registry)["reference_run_evidence"]
    evidence["emit_reference_run_url"] = "https://github.com/stranske/Pension-Data/issues/703"
    evidence["conformance_run_url"] = (
        "https://github.com/stranske/Pension-Data/actions/runs/29080121547/job/86320867619 extra"
    )
    evidence["disposition_comment"] = (
        "https://github.com/stranske/Pension-Data/actions/runs/29080121547/job/86320867619"
    )

    findings = vbr.validate_registry(registry)

    messages = {finding.path: finding.message for finding in findings}
    assert (
        messages["participants[0].reference_run_evidence.emit_reference_run_url"]
        == "must be GitHub run job URL"
    )
    assert (
        messages["participants[0].reference_run_evidence.conformance_run_url"]
        == "must be GitHub run job URL"
    )
    assert (
        messages["participants[0].reference_run_evidence.disposition_comment"]
        == "must be GitHub issue comment URL"
    )


def test_conformant_source_issue_must_match_participant_issue() -> None:
    registry = copy.deepcopy(_registry())
    entry = _pension_conformant_entry(registry)
    entry["reference_run_evidence"]["source_issue"] = "stranske/Pension-Data#707"

    findings = vbr.validate_registry(registry)

    assert any(
        finding.path.endswith("reference_run_evidence.source_issue")
        and finding.message == "must match participant issue"
        for finding in findings
    )


def test_conformant_entry_requires_real_issue() -> None:
    registry = copy.deepcopy(_registry())
    entry = _pension_conformant_entry(registry)
    entry["issue"] = None
    entry["issue_deferred"] = {
        "expires_at": "2026-08-15T00:00:00Z",
        "reason": "invalid for conformant entries",
    }

    findings = vbr.validate_registry(registry)

    assert any(
        finding.path == "participants[0].issue"
        and finding.message == "conformant entry needs a real issue ref"
        for finding in findings
    )


def test_malformed_participant_returns_finding_instead_of_crashing() -> None:
    registry = copy.deepcopy(_registry())
    registry["participants"].append(None)

    findings = vbr.validate_registry(registry)

    assert any(
        finding.path == f"participants[{len(registry['participants']) - 1}]"
        and finding.message == "participant entry must be an object"
        for finding in findings
    )


def test_malformed_participant_json_report_returns_finding(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    registry = copy.deepcopy(_registry())
    registry["participants"].append(None)
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")

    assert vbr.main(["--json", str(registry_path)]) == 1
    report = json.loads(capsys.readouterr().out)

    assert any(
        finding["path"] == f"participants[{len(registry['participants']) - 1}]"
        and finding["message"] == "participant entry must be an object"
        for finding in report["findings"]
    )


def test_conformant_requires_ordered_lifecycle_history() -> None:
    registry = copy.deepcopy(_registry())
    entry = _pension_conformant_entry(registry)
    entry["lifecycle_history"] = [
        {
            "status": "planned",
            "at": "2026-07-10T02:32:58Z",
            "evidence": "stranske/Workflows#2743",
        },
        {
            "status": "conformant",
            "at": "2026-07-10T08:33:31Z",
            "evidence": "https://github.com/stranske/Pension-Data/actions/runs/29080121547/job/86320867619",
        },
    ]

    findings = vbr.validate_registry(registry)

    assert any(
        finding.path == "participants[0].lifecycle_history"
        and finding.message == "must progress planned -> emitting -> conformant"
        for finding in findings
    )


def test_conformant_rejects_missing_lifecycle_history() -> None:
    registry = copy.deepcopy(_registry())
    entry = _pension_conformant_entry(registry)
    del entry["lifecycle_history"]

    findings = vbr.validate_registry(registry)

    assert any(
        finding.path == "participants[0].lifecycle_history"
        and finding.message == "conformant entry needs lifecycle history"
        for finding in findings
    )


def test_conformant_rejects_decreasing_lifecycle_timestamps() -> None:
    registry = copy.deepcopy(_registry())
    entry = _pension_conformant_entry(registry)
    entry["lifecycle_history"][2]["at"] = "2026-07-10T01:00:00Z"

    findings = vbr.validate_registry(registry)

    assert any(
        finding.path == "participants[0].lifecycle_history[2].at"
        and finding.message == "lifecycle timestamps must be monotonic"
        for finding in findings
    )


def test_conformant_rejects_invalid_lifecycle_evidence() -> None:
    registry = copy.deepcopy(_registry())
    entry = _pension_conformant_entry(registry)
    entry["lifecycle_history"][1][
        "evidence"
    ] = "https://github.com/stranske/Pension-Data/issues/703"

    findings = vbr.validate_registry(registry)

    assert any(
        finding.path == "participants[0].lifecycle_history[1].evidence"
        and finding.message == "must be issue ref or GitHub run job URL"
        for finding in findings
    )


def test_status_report_matches_registry() -> None:
    registry = _registry()
    report_path = ROOT / "docs/reports/backplane_registry_status.md"
    expected = vbr.render_status_markdown(registry)
    assert report_path.read_text(encoding="utf-8") == expected
    assert vbr.main(["--check-status", str(report_path)]) == 0


def test_write_status_writes_rendered_markdown(tmp_path: Path) -> None:
    registry = _registry()
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")
    out_path = tmp_path / "status.md"

    assert vbr.main(["--write-status", str(out_path), str(registry_path)]) == 0
    assert out_path.read_text(encoding="utf-8") == vbr.render_status_markdown(registry)


def test_status_report_flags_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    registry = copy.deepcopy(_registry())
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")
    report_path = tmp_path / "backplane_registry_status.md"
    report_path.write_text(vbr.render_status_markdown(registry), encoding="utf-8")

    # Drift via stale committed report.
    report_path.write_text("stale report\n", encoding="utf-8")
    assert vbr.main(["--check-status", str(report_path), str(registry_path)]) == 1
    output = capsys.readouterr().out
    assert f"--- {report_path}" in output
    assert "+++ rendered" in output
    assert "-stale report" in output

    # Drift via registry status change without regenerating the report.
    report_path.write_text(vbr.render_status_markdown(registry), encoding="utf-8")
    for entry in registry["participants"]:
        if entry["repo"] == "stranske/Inv-Man-Intake":
            entry["status"] = "planned"
            break
    registry_path.write_text(json.dumps(registry), encoding="utf-8")
    assert vbr.main(["--check-status", str(report_path), str(registry_path)]) == 1


def test_status_report_none_deferred_line_when_no_deferrals() -> None:
    registry = copy.deepcopy(_registry())
    for entry in registry["participants"]:
        entry.pop("issue_deferred", None)

    rendered = vbr.render_status_markdown(registry)
    assert "Deferrals: none deferred." in rendered


def test_status_report_prefers_assigned_issue_over_retained_deferral() -> None:
    registry = copy.deepcopy(_registry())
    entry = next(row for row in registry["participants"] if row.get("issue_deferred"))
    entry["issue"] = "stranske/Workflows#3972"
    rendered = vbr.render_status_markdown(registry)
    row = next(line for line in rendered.splitlines() if line.startswith(f"| {entry['repo']} |"))
    assert "`stranske/Workflows#3972`" in row
    assert "deferred until" not in row


def test_status_report_rejects_conflicting_modes_without_writing(tmp_path: Path) -> None:
    report = tmp_path / "status.md"
    report.write_text("stale report\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        vbr.main(["--write-status", str(report), "--check-status", str(report)])
    assert exc.value.code == 2
    assert report.read_text(encoding="utf-8") == "stale report\n"


# --- Freshness tracker -------------------------------------------------------

WORKFLOW = ROOT / ".github" / "workflows" / "health-78-backplane-contract.yml"
RUN_1 = "https://github.com/stranske/Workflows/actions/runs/1"
RUN_2 = "https://github.com/stranske/Workflows/actions/runs/2"


def _stale_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    registry_path = _write_stale_registry(tmp_path)
    vbr.main(["--json", str(registry_path)])
    return json.loads(capsys.readouterr().out)


def _report(findings: list[dict], participants: list[dict] | None = None) -> dict:
    stale = sum(1 for f in findings if f["severity"] == vbr.STALE_SEVERITY)
    return {
        "generated_at": "2026-11-26T00:00:00+00:00",
        "finding_count": len(findings),
        "blocking_count": len(findings) - stale,
        "stale_count": stale,
        "findings": findings,
        "participants": participants if participants is not None else [{"repo": "stranske/A"}],
    }


def _baseline_report() -> dict:
    # 2026-11-26 baseline as a fixture: five expired deferrals, one stale reference run.
    participants = [{"repo": f"stranske/P{i}"} for i in range(6)]
    findings = [
        {
            "path": "participants[0].reference_run_evidence.generated_at",
            "message": "reference run is stale",
            "severity": "stale",
        }
    ] + [
        {
            "path": f"participants[{i}].issue_deferred.expires_at",
            "message": "deferred issue expired",
            "severity": "stale",
        }
        for i in range(1, 6)
    ]
    return _report(findings, participants)


def test_tracker_create_when_no_existing_issue(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = _stale_report(tmp_path, capsys)

    assert vbr.tracker_decision(report, None) == "create"
    body = vbr.render_tracker(report, RUN_1, "abc123")
    assert body.startswith(vbr.TRACKER_MARKER)
    assert f"`stale_count`: {report['stale_count']}" in body
    assert "`blocking_count`: 0" in body
    assert "abc123" in body and RUN_1 in body


def test_tracker_render_splits_deferral_and_reference_findings() -> None:
    report = _baseline_report()

    body = vbr.render_tracker(report, RUN_1, "abc123")

    assert "`stale_count`: 6" in body
    assert "`drainable_count`: 6" in body
    assert "### Administrative deferral actions (5)" in body
    assert "### Stale reference evidence (1)" in body
    assert "fully drained" not in body


def test_tracker_repeated_update_keeps_one_marker_and_cites_both_runs() -> None:
    report = _baseline_report()
    first = vbr.tracker_plan(report, None, RUN_1, "sha1")
    assert first["decision"] == "create"

    existing = {"state": "open", "body": first["body"]}
    second = vbr.tracker_plan(report, existing, RUN_2, "sha2")
    assert second["decision"] == "update"
    assert second["body"].count(vbr.TRACKER_MARKER) == 1
    assert RUN_1 in second["body"] and RUN_2 in second["body"]
    assert vbr.tracker_runs_from_body(second["body"]) == [RUN_1, RUN_2]

    # Re-publishing the same run does not duplicate it.
    third = vbr.tracker_plan(report, {"state": "open", "body": second["body"]}, RUN_2, "sha2")
    assert vbr.tracker_runs_from_body(third["body"]) == [RUN_1, RUN_2]


def test_tracker_reopens_closed_tracker_on_new_stale_findings() -> None:
    assert vbr.tracker_decision(_baseline_report(), {"state": "closed"}) == "reopen"


def test_tracker_closes_fully_drained_only_when_stale_count_is_zero() -> None:
    drained = _report([])
    assert drained["stale_count"] == 0

    plan = vbr.tracker_plan(drained, {"state": "open", "body": ""}, RUN_1, "sha1")
    assert plan["decision"] == "close"
    assert "fully drained" in plan["body"]
    assert "Fully drained" in plan["comment"]
    assert "`stale_count`: 0" in plan["body"]

    # Any stale finding keeps the tracker open.
    assert vbr.tracker_decision(_baseline_report(), {"state": "open"}) == "update"


def test_tracker_refuses_missing_truncated_and_malformed_reports(tmp_path: Path) -> None:
    assert vbr.tracker_decision(None, {"state": "open"}) == "refuse"

    full = json.dumps(_report([]))
    truncated = tmp_path / "truncated.json"
    truncated.write_text(full[: len(full) // 2], encoding="utf-8")
    assert vbr.load_tracker_report(truncated) is None
    assert vbr.tracker_decision(vbr.load_tracker_report(truncated), {"state": "open"}) == "refuse"
    assert vbr.load_tracker_report(tmp_path / "missing.json") is None

    partial = _report([])
    del partial["stale_count"]
    assert vbr.tracker_decision(partial, {"state": "open"}) == "refuse"

    inconsistent = _baseline_report()
    inconsistent["stale_count"] = 0
    assert vbr.tracker_decision(inconsistent, {"state": "open"}) == "refuse"

    trimmed = _baseline_report()
    trimmed["findings"] = trimmed["findings"][:2]
    assert vbr.tracker_decision(trimmed, None) == "refuse"

    for bad in ([], "x", {"findings": "nope"}):
        assert vbr.tracker_decision(bad, None) == "refuse"


def test_tracker_refuses_structurally_invalid_report() -> None:
    report = _report(
        [
            {
                "path": "participants[0].reference_run_evidence.reference_run_sha256",
                "message": "must be sha256",
                "severity": "error",
            }
        ]
    )
    assert report["blocking_count"] == 1

    plan = vbr.tracker_plan(report, {"state": "open"}, RUN_1, "sha1")
    assert plan["decision"] == "refuse"
    assert plan["refuse_kind"] == "blocking"
    assert "body" not in plan


def test_tracker_applies_owner_exclusions_before_counting() -> None:
    report = _report(
        [
            {
                "path": "participants[0].issue_deferred.expires_at",
                "message": "deferred issue expired",
                "severity": "stale",
            }
        ],
        participants=[{"repo": "stranske/collab-admin"}],
    )

    assert vbr.tracker_decision(report, {"state": "open"}) == "close"
    body = vbr.render_tracker(report, RUN_1, "sha1")
    assert "`stale_count`: 0" in body
    assert "Owner-excluded findings omitted: 1" in body


def test_tracker_cli_prints_plan(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    report_path = tmp_path / "registry-status.json"
    report_path.write_text(json.dumps(_baseline_report()), encoding="utf-8")

    assert (
        vbr.main(["--tracker-report", str(report_path), "--run-url", RUN_1, "--head-sha", "s1"])
        == 0
    )
    plan = json.loads(capsys.readouterr().out)
    assert plan["decision"] == "create"
    assert plan["stale_count"] == 6

    assert vbr.main(["--tracker-report", str(tmp_path / "absent.json")]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["decision"] == "refuse"
    assert plan["refuse_kind"] == "report"


def test_tracker_step_excludes_pull_requests_and_comment_step_unchanged() -> None:
    yaml = pytest.importorskip("yaml")
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["contract-integrity"]["steps"]
    names = [step["name"] for step in steps]
    tracker = next(step for step in steps if step.get("id") == "publish-freshness-tracker")

    condition = " ".join(tracker["if"].split())
    assert "always()" in condition
    assert "github.event_name != 'pull_request'" in condition
    assert "github.ref_name == 'main'" in condition
    interop = "Interop join status (report-only)"
    validation = "Registry lifecycle and evidence validation"
    assert names.index(interop) == names.index(validation) + 1
    assert names.index(tracker["name"]) == names.index(interop) + 1
    assert "github-api-with-retry.js" in tracker["with"]["script"]
    assert vbr.TRACKER_MARKER in tracker["with"]["script"]
    assert workflow["permissions"]["issues"] == "write"

    comment = next(step for step in steps if step["name"] == "Comment on PR")
    assert comment["if"] == "failure() && github.event_name == 'pull_request'"


def _publish_tracker(tmp_path: Path, search: list[dict], labelled: list[dict]) -> list:
    yaml = pytest.importorskip("yaml")
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to run the freshness publisher")
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    script = next(
        step["with"]["script"]
        for step in workflow["jobs"]["contract-integrity"]["steps"]
        if step.get("id") == "publish-freshness-tracker"
    )
    report = tmp_path / "registry-status.json"
    report.write_text(json.dumps(_baseline_report()), encoding="utf-8")
    harness = """
const assert = require('node:assert/strict');
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const writes = [];
const record = (action) => async ({ issue_number, state }) => {
  writes.push([action, issue_number ?? null, state ?? null]);
  return { data: { number: 1 } };
};
const github = {
  rest: {
    search: { issuesAndPullRequests: async ({ q }) => {
      assert.equal(q, 'repo:stranske/Workflows is:issue in:body "backplane-freshness-tracker:v1"');
      return { data: { items: input.search } };
    } },
    issues: {
      listForRepo: () => {},
      create: record('create'),
      update: record('update'),
      addLabels: record('addLabels'),
    },
  },
  paginate: async (method, { state, labels }) => {
    assert.equal(method, github.rest.issues.listForRepo);
    assert.equal(state, 'all');
    assert.equal(labels, 'automated');
    return input.labelled;
  },
};
const core = {
  setOutput() {}, info() {}, notice() {}, warning() {},
  setFailed(message) { throw Error(message); },
};
const load = (name) => name === 'child_process'
  ? { execFileSync: (_, args, options) => require(name).execFileSync(input.python, args, options) }
  : require(name);
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
new AsyncFunction('require', 'github', 'context', 'core', input.script)(
  load, github, { repo: { owner: 'stranske', repo: 'Workflows' } }, core
).then(() => console.log(JSON.stringify(writes))).catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
    result = subprocess.run(
        [node, "-e", harness],
        cwd=ROOT,
        env=dict(
            os.environ,
            TMPDIR=str(tmp_path),
            REPORT_PATH=str(report),
            RUN_URL=RUN_2,
            HEAD_SHA="sha2",
        ),
        input=json.dumps(
            {"script": script, "search": search, "labelled": labelled, "python": sys.executable}
        ),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _tracker_issue(number: int, state: str = "open") -> dict:
    return {
        "number": number,
        "state": state,
        "title": "Renamed freshness tracker",
        "body": vbr.render_tracker(_baseline_report(), RUN_1, "sha1"),
        "labels": [{"name": "automated"}],
        "user": {"id": 41898282, "login": "github-actions[bot]", "type": "Bot"},
    }


@pytest.mark.parametrize("candidate", ["quoted_marker", "review_issue", "wrong_creator", "pr"])
def test_publisher_creates_when_only_non_tracker_candidate_exists(
    tmp_path: Path, candidate: str
) -> None:
    issue = _tracker_issue(1)
    if candidate == "quoted_marker":
        issue["body"] = f"Use a stable body marker (for example `{vbr.TRACKER_MARKER}`)."
    elif candidate == "review_issue":
        # A previous publisher overwrote the review issue body and added the
        # automated label, but the review-intake label and creator persisted.
        issue["labels"].append({"name": "repo-review-approved"})
    elif candidate == "wrong_creator":
        issue["user"] = {"id": 1234, "login": "owner", "type": "User"}
        issue["title"] = vbr.TRACKER_TITLE
    else:
        issue["pull_request"] = {}
    assert _publish_tracker(tmp_path, [issue], [issue]) == [["create", None, None]]


def test_publisher_updates_oldest_open_tracker_after_rename_and_relabel(tmp_path: Path) -> None:
    retitled = _tracker_issue(2)
    retitled["labels"] = [{"name": "operator-review"}]
    candidates = [_tracker_issue(1, "closed"), _tracker_issue(3), retitled]

    assert _publish_tracker(tmp_path, candidates, []) == [
        ["update", 2, None],
        ["addLabels", 2, None],
    ]


@pytest.mark.parametrize("stale_search_copy", [False, True])
def test_publisher_reopens_oldest_closed_tracker_from_label_listing(
    tmp_path: Path, stale_search_copy: bool
) -> None:
    search = [_tracker_issue(1)] if stale_search_copy else []
    labelled = [_tracker_issue(2, "closed"), _tracker_issue(1, "closed")]
    assert _publish_tracker(tmp_path, search, labelled) == [
        ["update", 1, "open"],
        ["addLabels", 1, None],
    ]


# --- Live reference freshness: a green default-branch conformance run counts ---

_PD = "stranske/Pension-Data"


def _stale_recorded_registry() -> dict:
    registry = copy.deepcopy(_registry())
    _pension_conformant_entry(registry)["reference_run_evidence"][
        "generated_at"
    ] = "2026-01-01T00:00:00Z"
    return registry


def _live_ok(completed_at: str) -> dict:
    return {
        "lookup": "ok",
        "branch": "main",
        "event": "schedule",
        "run_url": "https://github.com/stranske/Pension-Data/actions/runs/2",
        "head_sha": "a" * 40,
        "completed_at": completed_at,
    }


def _reference_stale(findings: list) -> list:
    return [f for f in findings if f.path.endswith(vbr.REFERENCE_FINDING_SUFFIX)]


def test_live_green_default_branch_run_clears_stale_reference() -> None:
    registry = _stale_recorded_registry()
    live = {_PD: _live_ok("2026-09-13T00:00:00Z")}

    assert _reference_stale(vbr.validate_registry(registry)) != []
    assert _reference_stale(vbr.validate_registry(registry, live)) == []
    freshness = vbr.reference_freshness(registry, live)[_PD]
    assert freshness["source"] == "live-run"
    assert freshness["fresh_at"] == "2026-09-13T00:00:00Z"


def test_live_run_older_than_window_keeps_stale_finding_with_its_run() -> None:
    registry = _stale_recorded_registry()
    live = {_PD: _live_ok("2026-09-01T00:00:00Z")}

    (finding,) = _reference_stale(vbr.validate_registry(registry, live))
    assert finding.severity == vbr.STALE_SEVERITY
    assert finding.message.startswith("reference run is stale (latest green main")
    assert "also older than 168h" in finding.message
    assert vbr.reference_freshness(registry, live)[_PD]["source"] == "stale"


def test_live_lookup_failure_is_unavailable_not_fresh_and_not_absent() -> None:
    registry = _stale_recorded_registry()
    unavailable = {_PD: {"lookup": "error", "reason": "URLError: timed out"}}
    absent = {_PD: {"lookup": "none", "branch": "main"}}

    (failed,) = _reference_stale(vbr.validate_registry(registry, unavailable))
    (measured,) = _reference_stale(vbr.validate_registry(registry, absent))
    assert failed.message == "reference run is stale (live lookup unavailable: URLError: timed out)"
    assert measured.message == "reference run is stale (no green main conformance run found)"
    assert failed.message != measured.message


def test_recorded_evidence_still_counts_without_live_lookup() -> None:
    registry = copy.deepcopy(_registry())
    _pension_conformant_entry(registry)["reference_run_evidence"][
        "generated_at"
    ] = VALIDATION_TIME.isoformat()

    assert _reference_stale(vbr.validate_registry(registry)) == []
    freshness = vbr.reference_freshness(registry, None)[_PD]
    assert freshness["source"] == "recorded"
    assert freshness["live"] is None


def test_fetch_live_reference_runs_picks_latest_green_default_branch_run() -> None:
    registry = copy.deepcopy(_registry())
    calls: list[str] = []

    def fake_get_json(url: str, token: str | None) -> dict:
        calls.append(url)
        assert token == "t0ken"
        if url.endswith(f"/repos/{_PD}"):
            return {"default_branch": "main"}
        return {
            "workflow_runs": [
                {  # newest, but a pull-request run: excluded
                    "event": "pull_request",
                    "head_branch": "main",
                    "conclusion": "success",
                    "updated_at": "2026-09-13T12:00:00Z",
                    "html_url": "https://github.com/stranske/Pension-Data/actions/runs/9",
                },
                {  # another branch: excluded
                    "event": "push",
                    "head_branch": "feature",
                    "conclusion": "success",
                    "updated_at": "2026-09-13T11:00:00Z",
                    "html_url": "https://github.com/stranske/Pension-Data/actions/runs/8",
                },
                {
                    "event": "schedule",
                    "head_branch": "main",
                    "conclusion": "success",
                    "updated_at": "2026-09-13T05:20:00Z",
                    "html_url": "https://github.com/stranske/Pension-Data/actions/runs/7",
                    "head_sha": "b" * 40,
                },
                {
                    "event": "workflow_dispatch",
                    "head_branch": "main",
                    "conclusion": "success",
                    "updated_at": "2026-09-10T05:20:00Z",
                    "html_url": "https://github.com/stranske/Pension-Data/actions/runs/6",
                },
            ]
        }

    live = vbr.fetch_live_reference_runs(registry, "t0ken", get_json=fake_get_json)

    assert set(live) == {_PD}
    assert live[_PD]["lookup"] == "ok"
    assert live[_PD]["run_url"].endswith("/runs/7")
    assert live[_PD]["completed_at"] == "2026-09-13T05:20:00Z"
    assert any("backplane-conformance.yml/runs?branch=main&status=success" in u for u in calls)


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("GitHub API error 403: rate limit"),
        OSError("network down"),
        ValueError("bad json"),
        KeyError("default_branch"),
    ],
)
def test_fetch_live_reference_runs_records_lookup_errors(error: Exception) -> None:
    def failing_get_json(url: str, token: str | None) -> dict:
        raise error

    live = vbr.fetch_live_reference_runs(copy.deepcopy(_registry()), None, failing_get_json)

    assert live[_PD]["lookup"] == "error"
    assert type(error).__name__ in live[_PD]["reason"]


def test_fetch_live_reference_runs_with_no_matching_run_is_a_measured_none() -> None:
    def get_json(url: str, token: str | None) -> dict:
        if url.endswith(f"/repos/{_PD}"):
            return {"default_branch": "main"}
        return {"workflow_runs": []}

    live = vbr.fetch_live_reference_runs(copy.deepcopy(_registry()), None, get_json)

    assert live[_PD] == {"lookup": "none", "branch": "main"}


def test_cli_live_reference_runs_prints_fully_drained_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # The drained output must be reachable: stale_count 0 with the live run named.
    registry = _stale_recorded_registry()
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")
    seen_tokens: list[str | None] = []

    def fake_fetch(reg: dict, token: str | None) -> dict:
        seen_tokens.append(token)
        return {_PD: _live_ok("2026-09-13T05:20:00Z")}

    monkeypatch.setattr(vbr, "fetch_live_reference_runs", fake_fetch)
    monkeypatch.setenv("GH_TOKEN", "from-env")

    exit_code = vbr.main(
        ["--live-reference-runs", "--enforce-freshness", "--json", str(registry_path)]
    )

    report = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert seen_tokens == ["from-env"]
    assert report["stale_count"] == 0
    assert report["findings"] == []
    assert report["reference_freshness"][_PD]["source"] == "live-run"
    assert vbr.tracker_report_problem(report) is None
    assert vbr.tracker_decision(report, {"state": "open"}) == "close"


def test_cli_without_live_flag_does_not_call_the_api(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps(_stale_recorded_registry()), encoding="utf-8")

    def forbidden(*args: object, **kwargs: object) -> dict:
        raise AssertionError("live lookup must be opt-in")

    monkeypatch.setattr(vbr, "fetch_live_reference_runs", forbidden)

    assert vbr.main(["--json", str(registry_path)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["stale_count"] == 1
    assert report["reference_freshness"][_PD]["live"] is None
