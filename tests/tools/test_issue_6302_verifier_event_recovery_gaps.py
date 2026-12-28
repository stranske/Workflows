"""Coverage gaps for tools/verifier_event_recovery.py (#6302)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tools import verifier_event_recovery as recovery


def _cause(**over: object) -> dict:
    manifest = {"assessment_identity": {"mode": "evaluate", "provider": "", "model": ""}, **over}
    return recovery.incomplete_cause(manifest, directory=Path("/unused"), step_outcome="success")


def test_retained_revalidation_identity_unavailable_on_bad_schema() -> None:
    manifest = {
        "retained_revalidation": {"schema": "v0", "recovery_key": "0" * 64},
        "assessment_identity": {"mode": "evaluate"},
    }
    cause = recovery.incomplete_cause(manifest, directory=Path("/unused"), step_outcome="success")
    assert cause["failure_cause"] == "retained_revalidation_identity_unavailable"


@pytest.mark.parametrize(
    ("publication_outcome", "publication_effect", "retryable", "reason"),
    [
        ("skipped", "", True, "retained_revalidation_before_publication"),
        ("failure", "none", True, "retained_revalidation_before_publication"),
        ("failure", "uncertain", False, "retained_revalidation_publication_uncertain"),
    ],
)
def test_retained_revalidation_publication_effect_classification(
    publication_outcome: str,
    publication_effect: str,
    retryable: bool,
    reason: str,
) -> None:
    manifest = {
        "retained_revalidation": {"schema": "retained-revalidation/v1", "recovery_key": "a" * 64},
        "assessment_identity": {"mode": "evaluate"},
    }
    cause = recovery.incomplete_cause(
        manifest,
        directory=Path("/unused"),
        step_outcome="success",
        publication_outcome=publication_outcome,
        publication_effect=publication_effect,
    )
    assert cause["retryable"] is retryable
    assert cause["failure_cause"] == reason
    assert cause["retained_revalidation"]["publication_effect"] == (
        "none" if retryable else "uncertain"
    )


def test_unsupported_assessment_and_missing_payload(tmp_path: Path) -> None:
    cause = recovery.incomplete_cause(
        {"assessment_identity": {"mode": "shadow"}},
        directory=tmp_path,
        step_outcome="success",
    )
    assert cause["failure_cause"] == "unsupported_assessment"

    cause = recovery.incomplete_cause(
        {"assessment_identity": {"mode": "evaluate"}},
        directory=tmp_path,
        step_outcome="failure",
    )
    assert cause["failure_cause"] == "execution_payload_missing"


def test_evaluator_skipped_without_payload_is_known_no_evaluation(tmp_path: Path) -> None:
    cause = recovery.incomplete_cause(
        {"assessment_identity": {"mode": "evaluate"}},
        directory=tmp_path,
        step_outcome="skipped",
    )
    assert cause["retry_kind"] == "known_no_evaluation"


def _minimal_eval_row(**over: object) -> dict:
    row = {
        "verdict": "UNVERIFIABLE_INPUT",
        "used_llm": False,
        "provider_used": "openai/gpt",
        "model": "gpt",
        "error": None,
        "concerns": [],
        "summary": "",
    }
    row.update(over)
    return row


def test_validated_no_evaluation_requires_clean_rows_and_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = _minimal_eval_row()
    raw = json.dumps(row).encode()
    (tmp_path / "evaluation.json").write_bytes(raw)
    (tmp_path / "evaluation-execution.json").write_text(
        json.dumps({"exit_code": 1, "status": "process_failed"}),
        encoding="utf-8",
    )
    cause = recovery.incomplete_cause(
        {"assessment_identity": {"mode": "evaluate"}},
        directory=tmp_path,
        step_outcome="success",
    )
    assert cause["failure_cause"] == "execution_receipt_does_not_establish_no_evaluation"

    (tmp_path / "evaluation-execution.json").write_text(
        json.dumps({"exit_code": 0, "status": "completed"}),
        encoding="utf-8",
    )
    cause = recovery.incomplete_cause(
        {"assessment_identity": {"mode": "evaluate"}},
        directory=tmp_path,
        step_outcome="success",
    )
    assert cause["failure_cause"] == "validated_no_evaluation"


def test_compare_mode_rejects_incomplete_slot_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [
        _minimal_eval_row(provider_used="openai/gpt", model="gpt"),
        _minimal_eval_row(provider_used="openai/gpt", model="gpt"),
    ]
    (tmp_path / "comparison.json").write_text(json.dumps({"results": rows}), encoding="utf-8")

    class Slot:
        def __init__(self, provider: str, model: str) -> None:
            self.provider = provider
            self.model = model

    monkeypatch.setattr(
        "tools.llm_registry.resolve_slots",
        lambda: [Slot("openai", "gpt"), Slot("anthropic", "claude")],
    )
    cause = recovery.incomplete_cause(
        {"assessment_identity": {"mode": "compare"}},
        directory=tmp_path,
        step_outcome="success",
    )
    assert cause["failure_cause"] == "configured_result_slots_incomplete"


def _retained_v2_recovery_key(
    manifest: dict[str, object], *, run_id: object, run_attempt: object, artifact_id: object
) -> str:
    expected = {
        "schema": "retained-revalidation-key/v1",
        "event_id": manifest["verification_event"]["event_id"],  # type: ignore[index]
        "assessment": manifest["assessment_identity"],
        "selector": {
            "run_id": run_id,
            "run_attempt": run_attempt,
            "artifact_id": artifact_id,
        },
    }
    return recovery._sha(recovery._canonical(expected))


def _valid_retained_v2_fixture() -> tuple[dict[str, object], dict[str, object]]:
    manifest: dict[str, object] = {
        "verification_event": {"event_id": "evt"},
        "assessment_identity": {"mode": "evaluate"},
    }
    retained: dict[str, object] = {
        "schema": "retained-revalidation/v2",
        "provider_generation_performed": False,
        "source_run_id": "10",
        "source_run_attempt": "1",
        "artifact_id": 42,
        "recovery_key": _retained_v2_recovery_key(
            manifest, run_id=10, run_attempt=1, artifact_id=42
        ),
    }
    return manifest, retained


def test_retained_v2_identity_rejects_non_boolean_provider_generation_flag() -> None:
    manifest, retained = _valid_retained_v2_fixture()
    assert recovery._retained_v2_identity(retained, manifest) is True
    assert (
        recovery._retained_v2_identity({**retained, "provider_generation_performed": 0}, manifest)
        is False
    )
    assert (
        recovery._retained_v2_identity(
            {**retained, "provider_generation_performed": True}, manifest
        )
        is False
    )


def test_retained_v2_identity_rejects_malformed_selector_fields() -> None:
    manifest, retained = _valid_retained_v2_fixture()
    assert recovery._retained_v2_identity(retained, manifest) is True
    assert recovery._retained_v2_identity({**retained, "source_run_id": "010"}, manifest) is False
    assert (
        recovery._retained_v2_identity({**retained, "source_run_attempt": "01"}, manifest) is False
    )
    assert (
        recovery._retained_v2_identity(
            {
                **retained,
                "source_run_id": "0",
                "recovery_key": _retained_v2_recovery_key(
                    manifest, run_id=0, run_attempt=1, artifact_id=42
                ),
            },
            manifest,
        )
        is False
    )
    assert (
        recovery._retained_v2_identity(
            {
                **retained,
                "artifact_id": True,
                "recovery_key": _retained_v2_recovery_key(
                    manifest, run_id=10, run_attempt=1, artifact_id=True
                ),
            },
            manifest,
        )
        is False
    )


def test_main_manifest_invalid_json_returns_uncertain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import sys

    bad = tmp_path / "manifest.json"
    bad.write_text("{", encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        ["verifier_event_recovery", "--manifest", str(bad), "--step-outcome", "success"],
    )
    assert recovery.main() == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["failure_cause"] == "execution_manifest_invalid_or_unavailable"


def test_incomplete_cause_rejects_empty_result_rows_and_bad_invocation_flags(
    tmp_path: Path,
) -> None:
    (tmp_path / "evaluation.json").write_text(json.dumps([]), encoding="utf-8")
    cause = recovery.incomplete_cause(
        {"assessment_identity": {"mode": "evaluate"}},
        directory=tmp_path,
        step_outcome="success",
    )
    assert cause["failure_cause"] == "execution_payload_invalid_or_unavailable"

    (tmp_path / "evaluation.json").write_text(
        json.dumps({"verdict": "PASS", "used_llm": "yes"}),
        encoding="utf-8",
    )
    cause = recovery.incomplete_cause(
        {"assessment_identity": {"mode": "evaluate"}},
        directory=tmp_path,
        step_outcome="success",
    )
    assert cause["failure_cause"] == "execution_payload_invalid_or_unavailable"


def test_incomplete_cause_marks_errored_no_llm_payload_uncertain(tmp_path: Path) -> None:
    row = _minimal_eval_row(verdict="PASS", error="provider failed", used_llm=False)
    (tmp_path / "evaluation.json").write_text(json.dumps(row), encoding="utf-8")
    cause = recovery.incomplete_cause(
        {"assessment_identity": {"mode": "evaluate"}},
        directory=tmp_path,
        step_outcome="success",
    )
    assert cause["failure_cause"] == "errored_or_contradictory_no_evaluation_payload"


def test_incomplete_cause_v2_retained_requires_matching_identity(tmp_path: Path) -> None:
    base_manifest, retained = _valid_retained_v2_fixture()
    valid_cause = recovery.incomplete_cause(
        {**base_manifest, "retained_revalidation": retained},
        directory=tmp_path,
        step_outcome="success",
        publication_outcome="skipped",
    )
    assert valid_cause["failure_cause"] == "retained_revalidation_before_publication"

    bad_key = ("0" if str(retained["recovery_key"]).startswith("a") else "a") + str(
        retained["recovery_key"]
    )[1:]
    mismatched_manifest = {
        **base_manifest,
        "retained_revalidation": {**retained, "recovery_key": bad_key},
    }
    cause = recovery.incomplete_cause(
        mismatched_manifest,
        directory=tmp_path,
        step_outcome="success",
        publication_outcome="skipped",
    )
    assert cause["failure_cause"] == "retained_revalidation_identity_unavailable"
