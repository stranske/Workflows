"""P0.2/P0.3 acceptance: validate_run_contract.py behavior over fixtures.

Asserts the valid fixtures pass, each invalid fixture fails, the opt-in
skip (absent / candidate participant) returns success, and the consumer
role validates only its ingested schema. Fails today against an empty
tree.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError
from referencing.jsonschema import DRAFT202012
from scripts.scope_consumer_sync_plan import select_plan
from scripts.sync_manifest_compiler import compile_manifest

ROOT = Path(__file__).resolve().parent.parent.parent
SCHEMA_DIR = ROOT / "docs" / "contracts" / "schemas"
FIXTURES = ROOT / "tests" / "fixtures" / "backplane"
INTEROP_FIXTURES = FIXTURES.parent / "interop_self_check"
REGISTRY = ROOT / "config" / "backplane_participants.json"
VALIDATOR = ROOT / "scripts" / "validate_run_contract.py"

PRODUCER_REPO = "stranske/Pension-Data"


def _import_validator():
    name = "validate_run_contract"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, VALIDATOR)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    # Register before exec so dataclass annotation resolution can find the module
    # via cls.__module__ (otherwise sys.modules.get(...) is None at decoration).
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _registry() -> dict:
    return json.loads(REGISTRY.read_text())


def _validate(name: str, *, repo: str = PRODUCER_REPO, manifest: str | None = None):
    mod = _import_validator()
    envelope = json.loads((FIXTURES / name).read_text())
    manifest_obj = json.loads((FIXTURES / manifest).read_text()) if manifest else None
    return mod.validate_envelope(
        envelope=envelope,
        schema_dir=SCHEMA_DIR,
        registry=_registry(),
        repo=repo,
        manifest=manifest_obj,
    )


def test_valid_run_with_manifest_conforms() -> None:
    report = _validate("valid_run.json", manifest="valid_manifest.json")
    assert report.conformant, [v.message for v in report.violations]
    assert not report.skipped
    assert report.role == "producer"


@pytest.mark.parametrize("record,field", [("envelope", "recorded_at"), ("manifest", "created_at")])
@pytest.mark.parametrize(
    "zone", ["", "Z", "-04:00", "+05:30"], ids=["missing", "utc", "negative", "positive"]
)
def test_run_with_manifest_requires_timestamp_zone(record: str, field: str, zone: str) -> None:
    mod = _import_validator()
    records = {
        "envelope": json.loads((FIXTURES / "valid_run.json").read_text()),
        "manifest": json.loads((FIXTURES / "valid_manifest.json").read_text()),
    }
    records[record][field] = f"2026-05-29T18:00:00{zone}"

    report = mod.validate_envelope(
        envelope=records["envelope"],
        manifest=records["manifest"],
        schema_dir=SCHEMA_DIR,
        registry=_registry(),
        repo=PRODUCER_REPO,
    )

    assert not report.skipped
    if zone:
        assert report.conformant, report.violations
    else:
        assert not report.conformant
        assert any(v.path == field and "date-time" in v.message for v in report.violations)


def test_cli_enforces_opt_in_manifest_evidence_closure(tmp_path: Path, capsys) -> None:
    """The CLI supplies run_json context required by the evidence-file
    policy."""
    mod = _import_validator()
    evidence = {
        "schema_version": "evidence-object/v1",
        "evidence_id": "ev-cli",
        "fact_ref": "metric.alpha",
        "source_id": "source-1",
        "method": "computed",
        "excerpt": "Computed from source-1.",
    }
    evidence_path = tmp_path / "evidence-cli.json"
    evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
    envelope = json.loads((FIXTURES / "valid_run.json").read_text())
    envelope["repo"] = "stranske/Cli-Evidence"
    envelope["evidence_refs"] = ["ev-cli", "ev-dangling"]
    run_json = tmp_path / "run.json"
    run_json.write_text(json.dumps(envelope), encoding="utf-8")
    manifest = {
        "schema_version": "artifact-manifest/v1",
        "run_id": envelope["run_id"],
        "tool": envelope["tool"],
        "artifacts": [
            {
                "artifact_id": "evidence-cli",
                "name": "evidence-cli.json",
                "kind": "evidence",
                "path": "evidence-cli.json",
                "sha256": hashlib.sha256(evidence_path.read_bytes()).hexdigest(),
            }
        ],
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(
        json.dumps(
            {
                "participants": [
                    {
                        "repo": envelope["repo"],
                        "role": "producer",
                        "status": "emitting",
                        "emitted_evidence_policy": "manifest-evidence-closure/v1",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    assert (
        mod.main(
            [
                str(run_json),
                "--manifest",
                str(manifest_path),
                "--registry",
                str(registry_path),
                "--schema-dir",
                str(SCHEMA_DIR),
                "--repo",
                envelope["repo"],
            ]
        )
        == 1
    )
    err = capsys.readouterr().err
    assert "ev-dangling' has no emitted evidence artifact" in err
    assert "ev-cli' has no emitted evidence artifact" not in err


@pytest.mark.parametrize(
    "name,manifest",
    [
        ("missing_cost.json", None),
        ("unsafe_rows_inline.json", None),
        ("artifact_not_in_manifest.json", "valid_manifest.json"),
        ("bad_identity_ref.json", None),
    ],
)
def test_invalid_fixtures_fail(name: str, manifest: str | None) -> None:
    report = _validate(name, manifest=manifest)
    assert not report.conformant, f"{name} unexpectedly passed"
    assert not report.skipped


def test_absent_repo_is_optin_skip() -> None:
    # A repo with no registry entry is a no-op success (opt-in respected).
    report = _validate("valid_run.json", repo="stranske/not-a-participant")
    assert report.skipped
    assert report.conformant


def test_candidate_status_repo_is_skipped() -> None:
    # learning-management-system is a candidate consumer -> gate is a no-op.
    report = _validate("valid_run.json", repo="stranske/learning-management-system")
    assert report.skipped
    assert report.conformant


@pytest.mark.parametrize(
    "fixture,expected",
    [("valid_tracked_variable.json", 0), ("invalid_tracked_variable_missing_evidence.json", 1)],
)
def test_tracked_variable_cli_needs_no_participant_context(fixture, expected, capsys) -> None:
    mod = _import_validator()
    assert (
        mod.main(["--tracked-variables", str(FIXTURES / fixture), "--schema-dir", str(SCHEMA_DIR)])
        == expected
    )
    output = capsys.readouterr()
    if expected:
        assert "evidence" in output.err
    else:
        assert "1 file(s) conform" in output.out


@pytest.mark.parametrize("schema_has_format", [True, False], ids=["bundled", "without-format"])
@pytest.mark.parametrize(
    "field,value,accepted",
    [
        ("as_of", "2024-02-30", False),
        ("as_of", "2026-04-31", False),
        ("as_of", "2024-02-29", True),
        ("period_end", "2024-02-30", False),
        ("period_end", "2026-04-31", False),
        ("period_end", "2024-02-29", True),
    ],
)
def test_tracked_variable_rejects_impossible_calendar_dates(
    field: str, value: str, accepted: bool, schema_has_format: bool, tmp_path: Path, capsys
) -> None:
    """Both entry points reject impossible dates, even against a schema copy
    that predates the date format."""
    mod = _import_validator()
    schema_dir = tmp_path / "schemas"
    schema_dir.mkdir()
    for name in ("tracked-variable-v1.schema.json", "evidence-object-v1.schema.json"):
        schema = json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
        if not schema_has_format and name.startswith("tracked-variable"):
            for date_field in ("as_of", "period_end"):
                schema["properties"][date_field].pop("format", None)
        (schema_dir / name).write_text(json.dumps(schema), encoding="utf-8")

    record = json.loads((FIXTURES / "valid_tracked_variable.json").read_text(encoding="utf-8"))
    record[field] = value
    path = tmp_path / "tracked.json"
    path.write_text(json.dumps(record), encoding="utf-8")

    exit_code = mod.main(["--tracked-variables", str(path), "--schema-dir", str(schema_dir)])
    captured = capsys.readouterr()
    assert exit_code == (0 if accepted else 1)
    if not accepted:
        assert field in captured.err
        assert record["evidence"]["excerpt"] not in captured.err

    report = mod.validate_envelope(
        envelope=record,
        schema_dir=schema_dir,
        registry={
            "participants": [
                {
                    "repo": "stranske/Tracked-Consumer",
                    "role": "consumer",
                    "status": "conformant",
                    "ingests": ["tracked-variable/v1"],
                }
            ]
        },
        repo="stranske/Tracked-Consumer",
        manifest=None,
    )
    assert report.role == "consumer"
    assert not report.skipped
    assert report.conformant is accepted, [v.message for v in report.violations]
    if not accepted:
        assert {v.path.lstrip("/") for v in report.violations} == {field}


def test_fact_set_validator_enforces_contract_and_dictionary(tmp_path: Path, capsys) -> None:
    """Exercise --fact-set and validate_fact_sets on valid two-step facts and
    negative cases."""
    mod = _import_validator()
    dictionary_path = ROOT / "docs" / "contracts" / "dictionary" / "terms.json"
    doc_hash = "a" * 64
    document_id = f"document:{doc_hash}"

    def _make_fact(
        *,
        variable_id: str,
        step: int,
        value: object,
        as_reported_value: float,
        step_label: str,
    ) -> dict:
        return {
            "schema_version": "tracked-variable/v1",
            "variable_id": variable_id,
            "ontology_key": "fees.management_fee_rate",
            "entity_ref": "fund:summit_arc_special_situations",
            "document_id": document_id,
            "as_of": "2024-06-30",
            "value": value,
            "unit": "ratio_per_year",
            "as_reported_value": as_reported_value,
            "as_reported_unit": "percent_per_year",
            "step": step,
            "step_label": step_label,
            "text_basis": "native",
            "provenance": {
                "document": {
                    "source_id": doc_hash,
                    "locator": {"page": 0},
                },
                "mirror": {},
            },
            "evidence": {
                "schema_version": "evidence-object/v1",
                "evidence_id": f"ev:{variable_id}",
                "fact_ref": variable_id,
                "source_id": doc_hash,
                "method": "parser",
                "excerpt": "1.75% during the Commitment Period, and 1.25% thereafter.",
                "locator": {"page": 0},
            },
        }

    def _valid_payload() -> dict:
        return {
            "schema_version": "fact-set/v1",
            "producer": "stranske/Doc-Lineage",
            "dictionary_version": "1",
            "facts": [
                _make_fact(
                    variable_id="var:step0",
                    step=0,
                    value=0.0175,
                    as_reported_value=1.75,
                    step_label="Commitment Period",
                ),
                _make_fact(
                    variable_id="var:step1",
                    step=1,
                    value=0.0125,
                    as_reported_value=1.25,
                    step_label="thereafter",
                ),
            ],
        }

    def _write(name: str, payload: object) -> Path:
        path = tmp_path / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    # Valid two-step fact-set/v1 file exits 0 via CLI and validate_fact_sets.
    valid_path = _write("valid_facts.json", _valid_payload())
    report = mod.validate_fact_sets(
        paths=[valid_path], schema_dir=SCHEMA_DIR, dictionary_path=dictionary_path
    )
    assert report.conformant, [v.message for v in report.violations]
    assert (
        mod.main(
            [
                "--fact-set",
                str(valid_path),
                "--schema-dir",
                str(SCHEMA_DIR),
                "--dictionary",
                str(dictionary_path),
            ]
        )
        == 0
    )
    assert "fact-set/v1: 1 file(s) conform to schema" in capsys.readouterr().out

    # Negative case: string rate.
    string_rate = _valid_payload()
    string_rate["facts"][0]["value"] = "1.75%"
    string_rate_path = _write("string_rate.json", string_rate)
    assert mod.main(["--fact-set", str(string_rate_path)]) == 1
    assert capsys.readouterr().err

    # Negative case: boolean value (Python bool is a subclass of int).
    bool_value = _valid_payload()
    bool_value["facts"][0]["value"] = True
    bool_value_path = _write("bool_value.json", bool_value)
    assert mod.main(["--fact-set", str(bool_value_path)]) == 1
    assert capsys.readouterr().err

    # Negative case: unknown ontology_key (deliberate-break target).
    unknown_key = _valid_payload()
    unknown_key["facts"][0]["ontology_key"] = "legal.fees.management_rate"
    unknown_key["facts"][1]["ontology_key"] = "legal.fees.management_rate"
    unknown_key_path = _write("unknown_key.json", unknown_key)
    assert mod.main(["--fact-set", str(unknown_key_path)]) == 1
    assert "ontology_key" in capsys.readouterr().err

    # Negative case: non-canonical unit.
    bad_unit = _valid_payload()
    bad_unit["facts"][0]["unit"] = "percent_per_year"
    bad_unit_path = _write("bad_unit.json", bad_unit)
    assert mod.main(["--fact-set", str(bad_unit_path)]) == 1
    assert "canonical_unit" in capsys.readouterr().err

    # Negative case: bare JSON array [] fails with violation message naming fact-set/v1.
    bare_array_path = _write("bare_array.json", [])
    bare_report = mod.validate_fact_sets(
        paths=[bare_array_path], schema_dir=SCHEMA_DIR, dictionary_path=dictionary_path
    )
    assert not bare_report.conformant
    assert any("fact-set/v1" in v.message for v in bare_report.violations)
    assert mod.main(["--fact-set", str(bare_array_path)]) == 1
    assert "fact-set/v1" in capsys.readouterr().err

    # Negative case: step gap (step 0 and step 2).
    step_gap = _valid_payload()
    step_gap["facts"][1]["step"] = 2
    step_gap_path = _write("step_gap.json", step_gap)
    assert mod.main(["--fact-set", str(step_gap_path)]) == 1
    assert "step" in capsys.readouterr().err

    # Negative case: mismatched evidence.fact_ref.
    bad_fact_ref = _valid_payload()
    bad_fact_ref["facts"][0]["evidence"]["fact_ref"] = "var:other"
    bad_fact_ref_path = _write("bad_fact_ref.json", bad_fact_ref)
    assert mod.main(["--fact-set", str(bad_fact_ref_path)]) == 1
    assert "fact_ref" in capsys.readouterr().err

    # Negative case: mismatched evidence.source_id.
    bad_source_id = _valid_payload()
    bad_source_id["facts"][0]["evidence"]["source_id"] = "b" * 64
    bad_source_id_path = _write("bad_source_id.json", bad_source_id)
    assert mod.main(["--fact-set", str(bad_source_id_path)]) == 1
    assert "source_id" in capsys.readouterr().err

    # Negative case: invalid calendar date as_of ("2024-02-30").
    bad_as_of = _valid_payload()
    bad_as_of["facts"][0]["as_of"] = "2024-02-30"
    bad_as_of_path = _write("bad_as_of.json", bad_as_of)
    assert mod.main(["--fact-set", str(bad_as_of_path)]) == 1
    assert "as_of" in capsys.readouterr().err

    # Negative case: invalid entity_ref.
    bad_entity_ref = _valid_payload()
    bad_entity_ref["facts"][0]["entity_ref"] = "Summit Arc Fund"
    bad_entity_ref_path = _write("bad_entity_ref.json", bad_entity_ref)
    assert mod.main(["--fact-set", str(bad_entity_ref_path)]) == 1
    assert "entity_ref" in capsys.readouterr().err

    # Negative case: invalid document_id.
    bad_doc_id = _valid_payload()
    bad_doc_id["facts"][0]["document_id"] = "document:not-a-sha256"
    bad_doc_id_path = _write("bad_doc_id.json", bad_doc_id)
    assert mod.main(["--fact-set", str(bad_doc_id_path)]) == 1
    assert "document_id" in capsys.readouterr().err

    # Negative case: mismatched dictionary_version.
    bad_dict_version = _valid_payload()
    bad_dict_version["dictionary_version"] = "2"
    bad_dict_version_path = _write("bad_dict_version.json", bad_dict_version)
    assert mod.main(["--fact-set", str(bad_dict_version_path)]) == 1
    assert "dictionary_version" in capsys.readouterr().err

    # Negative case: missing evidence.locator / locator.page (while page 0 above passes).
    missing_locator = _valid_payload()
    del missing_locator["facts"][0]["evidence"]["locator"]
    missing_locator_path = _write("missing_locator.json", missing_locator)
    assert mod.main(["--fact-set", str(missing_locator_path)]) == 1
    assert "locator.page" in capsys.readouterr().err

    missing_page = _valid_payload()
    missing_page["facts"][0]["evidence"]["locator"] = {}
    missing_page_path = _write("missing_page.json", missing_page)
    assert mod.main(["--fact-set", str(missing_page_path)]) == 1
    assert "locator.page" in capsys.readouterr().err

    # Negative case: oversized confidential evidence excerpt must be redacted from stderr and report-json.
    confidential_marker = "CONFIDENTIAL-EXCERPT-MARKER-9981"
    oversized_excerpt = _valid_payload()
    oversized_excerpt["facts"][0]["evidence"]["excerpt"] = f"{confidential_marker} " + ("x" * 2100)
    oversized_path = _write("oversized_excerpt.json", oversized_excerpt)
    report_json_path = tmp_path / "oversized_report.json"
    assert (
        mod.main(
            [
                "--fact-set",
                str(oversized_path),
                "--report-json",
                str(report_json_path),
            ]
        )
        == 1
    )
    err_output = capsys.readouterr().err
    report_text = report_json_path.read_text(encoding="utf-8")
    assert "evidence schema validation failed (maxLength)" in err_output
    assert confidential_marker not in err_output
    assert confidential_marker not in report_text

    # Negative case: non-finite float in value and as_reported_value; omitted as_reported_value still passes.
    omitted_reported = _valid_payload()
    del omitted_reported["facts"][0]["as_reported_value"]
    del omitted_reported["facts"][0]["as_reported_unit"]
    omitted_reported_path = _write("omitted_reported.json", omitted_reported)
    assert mod.main(["--fact-set", str(omitted_reported_path)]) == 0
    capsys.readouterr()

    nan_value_path = tmp_path / "nan_value.json"
    nan_value_payload = _valid_payload()
    nan_value_payload["facts"][0]["value"] = float("nan")
    nan_value_path.write_text(json.dumps(nan_value_payload, allow_nan=True), encoding="utf-8")
    assert mod.main(["--fact-set", str(nan_value_path)]) == 1
    assert "value" in capsys.readouterr().err

    nan_reported_path = tmp_path / "nan_reported.json"
    nan_reported_payload = _valid_payload()
    nan_reported_payload["facts"][0]["as_reported_value"] = float("nan")
    nan_reported_path.write_text(json.dumps(nan_reported_payload, allow_nan=True), encoding="utf-8")
    assert mod.main(["--fact-set", str(nan_reported_path)]) == 1
    assert "as_reported_value" in capsys.readouterr().err

    # Edge case: 401-digit JSON integer must not raise OverflowError in finiteness check.
    huge_int = _valid_payload()
    huge_int["facts"][0]["value"] = 10**400
    huge_int["facts"][0]["as_reported_value"] = 10**400
    huge_int_path = _write("huge_int.json", huge_int)
    assert mod.main(["--fact-set", str(huge_int_path)]) == 0
    capsys.readouterr()

    # Step semantics: integral floats (0.0, 1.0) match Draft 2020-12 integer type;
    # booleans, negative values, and fractional steps are rejected.
    float_steps = _valid_payload()
    float_steps["facts"][0]["step"] = 0.0
    float_steps["facts"][1]["step"] = 1.0
    float_steps_path = _write("float_steps.json", float_steps)
    assert mod.main(["--fact-set", str(float_steps_path)]) == 0
    capsys.readouterr()

    for label, bad_step in (("bool", True), ("negative", -1), ("fractional", 0.5)):
        bad_step_payload = _valid_payload()
        bad_step_payload["facts"][1]["step"] = bad_step
        bad_step_path = _write(f"bad_step_{label}.json", bad_step_payload)
        assert mod.main(["--fact-set", str(bad_step_path)]) == 1
        assert capsys.readouterr().err

    missing_value = _valid_payload()
    missing_value["facts"] = [
        {
            **_make_fact(
                variable_id="var:missing",
                step=0,
                value=None,
                as_reported_value=1.75,
                step_label="Commitment Period",
            ),
            "status": "not_disclosed",
            "as_reported_value": None,
        }
    ]
    del missing_value["facts"][0]["step"]
    del missing_value["facts"][0]["step_label"]
    missing_value_path = _write("missing_value.json", missing_value)
    assert mod.main(["--fact-set", str(missing_value_path)]) == 0
    capsys.readouterr()

    null_bad_unit = _valid_payload()
    null_bad_unit["facts"] = [
        {
            **_make_fact(
                variable_id="var:missing-bad-unit",
                step=0,
                value=None,
                as_reported_value=None,
                step_label="Commitment Period",
            ),
            "status": "not_disclosed",
            "unit": "percent_per_year",
        }
    ]
    del null_bad_unit["facts"][0]["step"]
    del null_bad_unit["facts"][0]["step_label"]
    null_bad_unit_path = _write("null_bad_unit.json", null_bad_unit)
    assert mod.main(["--fact-set", str(null_bad_unit_path)]) == 1
    assert "canonical_unit" in capsys.readouterr().err

    numeric_null_reported = _valid_payload()
    numeric_null_reported["facts"][0]["as_reported_value"] = None
    numeric_null_reported_path = _write("numeric_null_reported.json", numeric_null_reported)
    assert mod.main(["--fact-set", str(numeric_null_reported_path)]) == 1
    assert "as_reported_value" in capsys.readouterr().err

    null_omitted_reported = _valid_payload()
    null_omitted_reported["facts"] = [
        {
            **_make_fact(
                variable_id="var:missing-omitted",
                step=0,
                value=None,
                as_reported_value=None,
                step_label="Commitment Period",
            ),
            "status": "unknown",
        }
    ]
    del null_omitted_reported["facts"][0]["step"]
    del null_omitted_reported["facts"][0]["step_label"]
    del null_omitted_reported["facts"][0]["as_reported_value"]
    null_omitted_reported_path = _write("null_omitted_reported.json", null_omitted_reported)
    assert mod.main(["--fact-set", str(null_omitted_reported_path)]) == 0
    capsys.readouterr()

    null_without_status = _valid_payload()
    null_without_status["facts"][0]["value"] = None
    null_without_status_path = _write("null_without_status.json", null_without_status)
    assert mod.main(["--fact-set", str(null_without_status_path)]) == 1
    assert "status" in capsys.readouterr().err

    null_with_reported = _valid_payload()
    null_with_reported["facts"][0]["value"] = None
    null_with_reported["facts"][0]["status"] = "unknown"
    null_with_reported_path = _write("null_with_reported.json", null_with_reported)
    assert mod.main(["--fact-set", str(null_with_reported_path)]) == 1
    assert "as_reported_value" in capsys.readouterr().err


def _period_return_fact_set_helpers(tmp_path: Path):
    """Shared builders for perf.period_return --fact-set tests."""
    mod = _import_validator()
    dictionary_path = ROOT / "docs" / "contracts" / "dictionary" / "terms.json"
    doc_hash = "b" * 64
    document_id = f"document:{doc_hash}"

    def _make_return_fact(*, variable_id: str, period_end: str, row: int) -> dict:
        return {
            "schema_version": "tracked-variable/v1",
            "variable_id": variable_id,
            "ontology_key": "perf.period_return",
            "entity_ref": "fund:summit_arc_special_situations",
            "document_id": document_id,
            "period_end": period_end,
            "frequency": "M",
            "return_basis": "net",
            "currency": "USD",
            "value": 0.0123,
            "unit": "ratio_per_period",
            "as_reported_value": 1.23,
            "as_reported_unit": "percent_per_period",
            "text_basis": "native",
            "provenance": {
                "document": {"source_id": doc_hash, "locator": {"sheet": "returns", "row": row}},
                "mirror": {},
            },
            "evidence": {
                "schema_version": "evidence-object/v1",
                "evidence_id": f"ev:{variable_id}",
                "fact_ref": variable_id,
                "source_id": doc_hash,
                "method": "parser",
                "excerpt": "1.23%",
                "locator": {"sheet": "returns", "row": row},
            },
        }

    def _valid_returns_payload() -> dict:
        return {
            "schema_version": "fact-set/v1",
            "producer": "stranske/Inv-Man-Intake",
            "dictionary_version": "1",
            "facts": [
                _make_return_fact(variable_id="var:ret-jan", period_end="2024-01-31", row=2),
                _make_return_fact(variable_id="var:ret-feb", period_end="2024-02-29", row=3),
            ],
        }

    def _write(name: str, payload: object) -> Path:
        path = tmp_path / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def _report_for(path: Path):
        return mod.validate_fact_sets(
            paths=[path], schema_dir=SCHEMA_DIR, dictionary_path=dictionary_path
        )

    return mod, dictionary_path, _make_return_fact, _valid_returns_payload, _write, _report_for


def test_fact_set_accepts_monthly_return_facts(tmp_path: Path, capsys) -> None:
    mod, dictionary_path, _, _valid_returns_payload, _write, _report_for = (
        _period_return_fact_set_helpers(tmp_path)
    )
    valid_path = _write("monthly_returns.json", _valid_returns_payload())
    report = _report_for(valid_path)
    assert report.conformant, [v.message for v in report.violations]
    assert (
        mod.main(
            [
                "--fact-set",
                str(valid_path),
                "--schema-dir",
                str(SCHEMA_DIR),
                "--dictionary",
                str(dictionary_path),
            ]
        )
        == 0
    )
    assert "fact-set/v1: 1 file(s) conform to schema" in capsys.readouterr().out


def test_fact_set_rejects_bad_period_return_facts(tmp_path: Path) -> None:
    mod, dictionary_path, _make_return_fact, _valid_returns_payload, _write, _report_for = (
        _period_return_fact_set_helpers(tmp_path)
    )

    def _semantic_violations(report):
        return [
            v for v in report.violations if not v.message.startswith("fact-set schema validation")
        ]

    def _assert_one_failure(mutator) -> None:
        payload = _valid_returns_payload()
        mutator(payload)
        path = _write("bad_return.json", payload)
        report = _report_for(path)
        assert not report.conformant
        semantic = _semantic_violations(report)
        assert len(semantic) == 1, [v.message for v in report.violations]

    _assert_one_failure(lambda p: p["facts"][0].pop("period_end", None))
    _assert_one_failure(lambda p: p["facts"][0].__setitem__("period_end", "2024-02-30"))
    _assert_one_failure(lambda p: p["facts"][0].__setitem__("frequency", "X"))
    _assert_one_failure(lambda p: p["facts"][0].__setitem__("return_basis", "total"))
    _assert_one_failure(lambda p: p["facts"][0].__setitem__("return_basis", []))
    _assert_one_failure(lambda p: p["facts"][0].__setitem__("currency", "usd"))
    _assert_one_failure(lambda p: p["facts"][0].__setitem__("unit", "percent_per_period"))
    _assert_one_failure(
        lambda p: p["facts"].append(
            {**_make_return_fact(variable_id="var:ret-dup", period_end="2024-01-31", row=4)}
        )
    )
    _assert_one_failure(lambda p: p["facts"][0]["evidence"]["locator"].pop("row"))

    missing_row_payload = _valid_returns_payload()
    missing_row_payload["facts"][0]["evidence"]["locator"] = {"sheet": "returns"}
    missing_row_path = _write("missing_row.json", missing_row_payload)
    missing_row_report = _report_for(missing_row_path)
    assert not missing_row_report.conformant
    assert len(_semantic_violations(missing_row_report)) == 1
    assert mod.main(["--fact-set", str(missing_row_path)]) == 1


def _build_annual_period_return_payload(
    _make_return_fact, _valid_returns_payload, *, frequency: str
) -> dict:
    fact = _make_return_fact(variable_id="var:ret-2025", period_end="2025-12-31", row=1)
    fact.update(
        {
            "entity_ref": "fund:tsp_c_fund",
            "value": 0.1785,
            "unit": "ratio_per_period",
            "as_reported_value": 17.85,
            "as_reported_unit": "percent_per_period",
            "period_end": "2025-12-31",
            "frequency": frequency,
            "return_basis": "net",
            "currency": "USD",
        }
    )
    fact["provenance"]["document"]["locator"] = {"page": 1}
    fact["evidence"]["excerpt"] = "17.85%"
    fact["evidence"]["locator"] = {"page": 1}
    payload = _valid_returns_payload()
    payload["facts"] = [fact]
    return payload


def test_fact_set_accepts_annual_period_return(tmp_path: Path) -> None:
    _, _, _make_return_fact, _valid_returns_payload, _write, _report_for = (
        _period_return_fact_set_helpers(tmp_path)
    )
    payload = _build_annual_period_return_payload(
        _make_return_fact, _valid_returns_payload, frequency="A"
    )
    path = _write("annual_period_return.json", payload)
    report = _report_for(path)
    assert report.conformant, [v.message for v in report.violations]


def test_fact_set_refuses_weekly_period_return(tmp_path: Path) -> None:
    _, _, _make_return_fact, _valid_returns_payload, _write, _report_for = (
        _period_return_fact_set_helpers(tmp_path)
    )
    payload = _build_annual_period_return_payload(
        _make_return_fact, _valid_returns_payload, frequency="W"
    )
    path = _write("weekly_period_return.json", payload)
    report = _report_for(path)
    assert not report.conformant
    assert any("frequency" in v.message for v in report.violations), [
        v.message for v in report.violations
    ]


def test_fee_facts_still_require_as_of_and_page(tmp_path: Path, capsys) -> None:
    mod = _import_validator()
    dictionary_path = ROOT / "docs" / "contracts" / "dictionary" / "terms.json"
    doc_hash = "c" * 64
    document_id = f"document:{doc_hash}"

    fee_fact = {
        "schema_version": "tracked-variable/v1",
        "variable_id": "var:fee",
        "ontology_key": "fees.management_fee_rate",
        "entity_ref": "fund:summit_arc_special_situations",
        "document_id": document_id,
        "as_of": "2024-06-30",
        "value": 0.0175,
        "unit": "ratio_per_year",
        "as_reported_value": 1.75,
        "as_reported_unit": "percent_per_year",
        "text_basis": "native",
        "provenance": {
            "document": {"source_id": doc_hash, "locator": {"page": 0}},
            "mirror": {},
        },
        "evidence": {
            "schema_version": "evidence-object/v1",
            "evidence_id": "ev:fee",
            "fact_ref": "var:fee",
            "source_id": doc_hash,
            "method": "parser",
            "excerpt": "1.75%",
            "locator": {"page": 0},
        },
    }
    valid_path = tmp_path / "fee_valid.json"
    valid_path.write_text(
        json.dumps(
            {
                "schema_version": "fact-set/v1",
                "producer": "stranske/Doc-Lineage",
                "dictionary_version": "1",
                "facts": [fee_fact],
            }
        ),
        encoding="utf-8",
    )
    assert (
        mod.main(
            [
                "--fact-set",
                str(valid_path),
                "--schema-dir",
                str(SCHEMA_DIR),
                "--dictionary",
                str(dictionary_path),
            ]
        )
        == 0
    )
    capsys.readouterr()

    missing_as_of = json.loads(valid_path.read_text())
    del missing_as_of["facts"][0]["as_of"]
    missing_path = tmp_path / "fee_missing_as_of.json"
    missing_path.write_text(json.dumps(missing_as_of), encoding="utf-8")
    assert mod.main(["--fact-set", str(missing_path)]) == 1
    err = capsys.readouterr().err
    assert "as_of must be a valid ISO calendar date (YYYY-MM-DD)" in err

    sheet_locator = json.loads(valid_path.read_text())
    sheet_locator["facts"][0]["evidence"]["locator"] = {"sheet": "returns", "row": 1}
    sheet_path = tmp_path / "fee_sheet_locator.json"
    sheet_path.write_text(json.dumps(sheet_locator), encoding="utf-8")
    assert mod.main(["--fact-set", str(sheet_path)]) == 1
    sheet_err = capsys.readouterr().err
    assert "fact-set evidence requires a zero-based locator.page" in sheet_err


_PERIOD_VALUE_KIND_LINE = '            is_period_value = term_kind == "period_value"\n'


def test_deliberate_break_period_value_branch_required(tmp_path: Path) -> None:
    """Acceptance: period_value facts must not fall back to the as_of-only
    rule."""
    source = VALIDATOR.read_text(encoding="utf-8")
    assert _PERIOD_VALUE_KIND_LINE in source
    broken_path = tmp_path / "validate_run_contract_broken.py"
    broken_path.write_text(
        source.replace(_PERIOD_VALUE_KIND_LINE, "            is_period_value = False\n"),
        encoding="utf-8",
    )
    module_name = "validate_run_contract_broken"
    spec = importlib.util.spec_from_file_location(module_name, broken_path)
    assert spec is not None and spec.loader is not None
    broken = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = broken
    spec.loader.exec_module(broken)

    _, dictionary_path, _, valid_returns_payload, _write, _ = _period_return_fact_set_helpers(
        tmp_path
    )
    path = _write("broken_monthly_returns.json", valid_returns_payload())
    report = broken.validate_fact_sets(
        paths=[path], schema_dir=SCHEMA_DIR, dictionary_path=dictionary_path
    )
    assert not report.conformant
    messages = [v.message for v in report.violations]
    assert messages.count("as_of must be a valid ISO calendar date (YYYY-MM-DD)") == 2
    assert (
        broken.main(
            [
                "--fact-set",
                str(path),
                "--schema-dir",
                str(SCHEMA_DIR),
                "--dictionary",
                str(dictionary_path),
            ]
        )
        == 1
    )


def _window_value_fact_set_helpers(tmp_path: Path):
    """Shared builders for computed window_value --fact-set tests."""
    mod = _import_validator()
    dictionary_path = ROOT / "docs" / "contracts" / "dictionary" / "terms.json"
    doc_hash = "d" * 64
    document_id = f"document:{doc_hash}"

    def _make_window_fact(
        *,
        variable_id: str = "var:ann-ret-2025-05-2026-04",
        ontology_key: str = "perf.annual_return",
        unit: str = "ratio_per_year",
        value: float = 0.0842,
        window_start: str = "2025-05-01",
        window_end: str = "2026-04-30",
        frequency: str = "M",
        fact_refs: list[str] | None = None,
        return_basis: str = "net",
        currency: str = "USD",
    ) -> dict:
        refs = ["var:ret-2025-05", "var:ret-2026-04"] if fact_refs is None else fact_refs
        return {
            "schema_version": "tracked-variable/v1",
            "variable_id": variable_id,
            "ontology_key": ontology_key,
            "entity_ref": "fund:summit_arc_special_situations",
            "document_id": document_id,
            "window_start": window_start,
            "window_end": window_end,
            "frequency": frequency,
            "return_basis": return_basis,
            "currency": currency,
            "value": value,
            "unit": unit,
            "provenance": {
                "document": {"source_id": doc_hash},
                "mirror": {},
            },
            "evidence": {
                "schema_version": "evidence-object/v1",
                "evidence_id": f"ev:{variable_id}",
                "fact_ref": variable_id,
                "source_id": doc_hash,
                "method": "computed",
                "excerpt": None,
                "locator": {"fact_refs": refs},
            },
        }

    def _valid_window_payload(*facts: dict) -> dict:
        return {
            "schema_version": "fact-set/v1",
            "producer": "stranske/Trend_Model_Project",
            "dictionary_version": "1",
            "facts": list(facts) if facts else [_make_window_fact()],
        }

    def _write(name: str, payload: object) -> Path:
        path = tmp_path / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def _report_for(path: Path):
        return mod.validate_fact_sets(
            paths=[path], schema_dir=SCHEMA_DIR, dictionary_path=dictionary_path
        )

    return mod, dictionary_path, _make_window_fact, _valid_window_payload, _write, _report_for


def test_fact_set_accepts_computed_window_value(tmp_path: Path, capsys) -> None:
    mod, dictionary_path, _make_window_fact, _valid_window_payload, _write, _report_for = (
        _window_value_fact_set_helpers(tmp_path)
    )
    payload = _valid_window_payload(
        _make_window_fact(
            variable_id="var:ann-ret-2025-05-2026-04",
            ontology_key="perf.annual_return",
            unit="ratio_per_year",
            value=0.0842,
            window_start="2025-05-01",
            window_end="2026-04-30",
            frequency="M",
            fact_refs=["var:ret-2025-05", "var:ret-2026-04"],
        )
    )
    assert "page" not in payload["facts"][0]["evidence"]["locator"]
    valid_path = _write("computed_window_value.json", payload)
    report = _report_for(valid_path)
    assert report.conformant, [v.message for v in report.violations]
    assert (
        mod.main(
            [
                "--fact-set",
                str(valid_path),
                "--schema-dir",
                str(SCHEMA_DIR),
                "--dictionary",
                str(dictionary_path),
            ]
        )
        == 0
    )
    assert "fact-set/v1: 1 file(s) conform to schema" in capsys.readouterr().out


def test_fact_set_refuses_window_value_without_fact_refs(tmp_path: Path) -> None:
    mod, _, _, _valid_window_payload, _write, _report_for = _window_value_fact_set_helpers(tmp_path)

    for label, locator in (
        ("missing_key", {}),
        ("empty_list", {"fact_refs": []}),
        ("page_only", {"page": 0}),
        ("duplicate_refs", {"fact_refs": ["var:ret-1", "var:ret-1"]}),
        ("non_var_prefix", {"fact_refs": ["var:ret-1", "ret-2"]}),
        ("bare_var_prefix", {"fact_refs": ["var:"]}),
        ("non_string_ref", {"fact_refs": [123]}),
    ):
        payload = _valid_window_payload()
        payload["facts"][0]["evidence"]["locator"] = locator
        path = _write(f"window_bad_refs_{label}.json", payload)
        report = _report_for(path)
        assert not report.conformant, label
        assert any("fact_refs" in v.message for v in report.violations), (
            label,
            [v.message for v in report.violations],
        )
        assert mod.main(["--fact-set", str(path)]) == 1, label

    missing_locator = _valid_window_payload()
    del missing_locator["facts"][0]["evidence"]["locator"]
    missing_locator_path = _write("window_missing_locator.json", missing_locator)
    missing_locator_report = _report_for(missing_locator_path)
    assert not missing_locator_report.conformant
    assert any("fact_refs" in v.message for v in missing_locator_report.violations)


def test_fact_set_refuses_window_value_with_period_end(tmp_path: Path) -> None:
    mod, _, _, _valid_window_payload, _write, _report_for = _window_value_fact_set_helpers(tmp_path)
    payload = _valid_window_payload()
    payload["facts"][0]["period_end"] = "2026-04-30"
    path = _write("window_with_period_end.json", payload)
    report = _report_for(path)
    assert not report.conformant
    assert any("period_end" in v.message for v in report.violations)
    assert mod.main(["--fact-set", str(path)]) == 1


def test_fact_set_validates_other_window_value_rules(tmp_path: Path) -> None:
    _, _, _make_window_fact, _valid_window_payload, _write, _report_for = (
        _window_value_fact_set_helpers(tmp_path)
    )

    # All three admitted window_value terms validate with their canonical units,
    # including quarterly frequency (drawdown may use a one-day window).
    all_three = _valid_window_payload(
        _make_window_fact(
            variable_id="var:ann-ret",
            ontology_key="perf.annual_return",
            unit="ratio_per_year",
            value=-0.025,
            window_start="2025-05-01",
            window_end="2026-04-30",
            frequency="Q",
        ),
        _make_window_fact(
            variable_id="var:ann-vol",
            ontology_key="perf.annual_volatility",
            unit="ratio_per_year",
            value=0.145,
        ),
        _make_window_fact(
            variable_id="var:max-dd",
            ontology_key="perf.max_drawdown",
            unit="ratio",
            value=0.061,
        ),
    )
    all_three_report = _report_for(_write("window_all_three.json", all_three))
    assert all_three_report.conformant, [v.message for v in all_three_report.violations]

    # All three window_value terms also accept annual frequency ("A").
    all_three_annual = _valid_window_payload(
        _make_window_fact(
            variable_id="var:ann-ret-a",
            ontology_key="perf.annual_return",
            unit="ratio_per_year",
            value=0.1785,
            window_start="2023-12-31",
            window_end="2025-12-31",
            frequency="A",
        ),
        _make_window_fact(
            variable_id="var:ann-vol-a",
            ontology_key="perf.annual_volatility",
            unit="ratio_per_year",
            value=0.145,
            window_start="2023-12-31",
            window_end="2025-12-31",
            frequency="A",
        ),
        _make_window_fact(
            variable_id="var:max-dd-a",
            ontology_key="perf.max_drawdown",
            unit="ratio",
            value=0.061,
            window_start="2023-12-31",
            window_end="2025-12-31",
            frequency="A",
        ),
    )
    all_three_annual_report = _report_for(_write("window_all_three_annual.json", all_three_annual))
    assert all_three_annual_report.conformant, [
        v.message for v in all_three_annual_report.violations
    ]

    cases = [
        ("with_as_of", lambda p: p["facts"][0].__setitem__("as_of", "2026-04-30"), "as_of"),
        (
            "start_after_end",
            lambda p: p["facts"][0].__setitem__("window_start", "2026-05-01"),
            "window_start",
        ),
        (
            "invalid_start_date",
            lambda p: p["facts"][0].__setitem__("window_start", "2025-02-30"),
            "window_start",
        ),
        (
            "invalid_end_date",
            lambda p: p["facts"][0].__setitem__("window_end", "2026-02-29"),
            "window_end",
        ),
        ("missing_start", lambda p: p["facts"][0].pop("window_start"), "window_start"),
        ("missing_end", lambda p: p["facts"][0].pop("window_end"), "window_end"),
        ("bad_frequency", lambda p: p["facts"][0].__setitem__("frequency", "D"), "frequency"),
        (
            "non_computed_method",
            lambda p: p["facts"][0]["evidence"].__setitem__("method", "parser"),
            "computed",
        ),
    ]
    for label, mutator, expected_token in cases:
        payload = _valid_window_payload()
        mutator(payload)
        report = _report_for(_write(f"window_{label}.json", payload))
        assert not report.conformant, label
        assert any(expected_token in v.message for v in report.violations), (
            label,
            [v.message for v in report.violations],
        )


def test_window_value_without_return_basis_fails(tmp_path: Path) -> None:
    _, _, _make_window_fact, _valid_window_payload, _write, _report_for = (
        _window_value_fact_set_helpers(tmp_path)
    )
    payload = _valid_window_payload(_make_window_fact())
    payload["facts"][0].pop("return_basis")
    path = _write("window_no_return_basis.json", payload)
    report = _report_for(path)
    assert not report.conformant
    assert [(v.path, v.message) for v in report.violations] == [
        (f"{path}:/facts/0/return_basis", "return_basis None must be one of ['gross', 'net']")
    ]


def test_annualised_window_under_one_year_fails(tmp_path: Path) -> None:
    _, _, _make_window_fact, _valid_window_payload, _write, _report_for = (
        _window_value_fact_set_helpers(tmp_path)
    )
    payload = _valid_window_payload(
        _make_window_fact(
            window_start="2025-06-01",
            window_end="2026-04-30",
            fact_refs=["var:ret-2025-06", "var:ret-2026-04"],
        )
    )
    path = _write("window_under_one_year.json", payload)
    report = _report_for(path)
    assert not report.conformant
    assert [(v.path, v.message) for v in report.violations] == [
        (
            f"{path}:/facts/0/window_end",
            "annualised window_value facts need a window of at least one year "
            "(GIPS); got 2025-06-01 to 2026-04-30",
        )
    ]


def test_one_year_window_with_basis_passes(tmp_path: Path) -> None:
    _, _, _make_window_fact, _valid_window_payload, _write, _report_for = (
        _window_value_fact_set_helpers(tmp_path)
    )
    payload = _valid_window_payload(
        _make_window_fact(
            window_start="2025-05-01",
            window_end="2026-04-30",
            return_basis="net",
            currency="USD",
        )
    )
    report = _report_for(_write("window_one_year_ok.json", payload))
    assert report.conformant, [v.message for v in report.violations]


def test_annualised_window_year_9999_full_calendar_year_passes(tmp_path: Path) -> None:
    _, _, _make_window_fact, _valid_window_payload, _write, _report_for = (
        _window_value_fact_set_helpers(tmp_path)
    )
    payload = _valid_window_payload(
        _make_window_fact(
            variable_id="var:ann-ret-9999",
            window_start="9999-01-01",
            window_end="9999-12-31",
            fact_refs=["var:ret-9999-01", "var:ret-9999-12"],
        )
    )
    report = _report_for(_write("window_9999_full_year.json", payload))
    assert report.conformant, [v.message for v in report.violations]


def test_annualised_window_year_9999_under_one_year_fails(tmp_path: Path) -> None:
    _, _, _make_window_fact, _valid_window_payload, _write, _report_for = (
        _window_value_fact_set_helpers(tmp_path)
    )
    payload = _valid_window_payload(
        _make_window_fact(
            variable_id="var:ann-ret-9999-short",
            window_start="9999-01-01",
            window_end="9999-12-30",
            fact_refs=["var:ret-9999-01", "var:ret-9999-12"],
        )
    )
    path = _write("window_9999_short.json", payload)
    report = _report_for(path)
    assert not report.conformant
    assert [(v.path, v.message) for v in report.violations] == [
        (
            f"{path}:/facts/0/window_end",
            "annualised window_value facts need a window of at least one year "
            "(GIPS); got 9999-01-01 to 9999-12-30",
        )
    ]


def test_annualised_leap_day_window_one_year_passes(tmp_path: Path) -> None:
    _, _, _make_window_fact, _valid_window_payload, _write, _report_for = (
        _window_value_fact_set_helpers(tmp_path)
    )
    payload = _valid_window_payload(
        _make_window_fact(
            window_start="2024-02-29",
            window_end="2025-02-28",
            fact_refs=["var:ret-2024-02", "var:ret-2025-02"],
        )
    )
    report = _report_for(_write("window_leap_full_year.json", payload))
    assert report.conformant, [v.message for v in report.violations]


def test_annualised_leap_day_window_one_day_short_fails(tmp_path: Path) -> None:
    _, _, _make_window_fact, _valid_window_payload, _write, _report_for = (
        _window_value_fact_set_helpers(tmp_path)
    )
    payload = _valid_window_payload(
        _make_window_fact(
            window_start="2024-02-29",
            window_end="2025-02-27",
            fact_refs=["var:ret-2024-02", "var:ret-2025-02"],
        )
    )
    path = _write("window_leap_one_day_short.json", payload)
    report = _report_for(path)
    assert not report.conformant
    assert [(v.path, v.message) for v in report.violations] == [
        (
            f"{path}:/facts/0/window_end",
            "annualised window_value facts need a window of at least one year "
            "(GIPS); got 2024-02-29 to 2025-02-27",
        )
    ]


def test_window_value_currency_rejection(tmp_path: Path) -> None:
    _, _, _make_window_fact, _valid_window_payload, _write, _report_for = (
        _window_value_fact_set_helpers(tmp_path)
    )
    currency_message = "currency must match ^[A-Z]{3}$"

    def _assert_currency_failure(label: str, mutator) -> None:
        payload = _valid_window_payload(_make_window_fact())
        mutator(payload)
        path = _write(f"window_currency_{label}.json", payload)
        report = _report_for(path)
        assert not report.conformant, label
        currency_violations = [
            v
            for v in report.violations
            if v.path.endswith("/facts/0/currency") and v.message == currency_message
        ]
        assert len(currency_violations) == 1, (label, [v.path for v in report.violations])

    _assert_currency_failure("omitted", lambda p: p["facts"][0].pop("currency", None))
    _assert_currency_failure("null", lambda p: p["facts"][0].__setitem__("currency", None))
    _assert_currency_failure("lowercase", lambda p: p["facts"][0].__setitem__("currency", "usd"))
    _assert_currency_failure("malformed", lambda p: p["facts"][0].__setitem__("currency", "US"))


def test_drawdown_window_under_one_year_passes(tmp_path: Path) -> None:
    _, _, _make_window_fact, _valid_window_payload, _write, _report_for = (
        _window_value_fact_set_helpers(tmp_path)
    )
    payload = _valid_window_payload(
        _make_window_fact(
            variable_id="var:max-dd-short",
            ontology_key="perf.max_drawdown",
            unit="ratio",
            value=0.04,
            window_start="2025-06-01",
            window_end="2026-04-30",
            fact_refs=["var:ret-2025-06", "var:ret-2026-04"],
        )
    )
    report = _report_for(_write("drawdown_short_window.json", payload))
    assert report.conformant, [v.message for v in report.violations]


_WINDOW_VALUE_RETURN_BASIS_BLOCK = (
    '                return_basis = fact.get("return_basis")\n'
    "                if not isinstance(return_basis, str) or return_basis not in RETURN_BASIS_VALUES:\n"
    "                    report.fail(\n"
    '                        f"return_basis {return_basis!r} must be one of "\n'
    '                        f"{sorted(RETURN_BASIS_VALUES)}",\n'
    '                        f"{fact_prefix}return_basis",\n'
    "                    )\n"
)


def _import_validator_variant(source: str, tmp_path: Path, stem: str):
    path = tmp_path / f"{stem}.py"
    path.write_text(source, encoding="utf-8")
    module_name = f"validate_run_contract_{stem}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _without_window_value_return_basis_check(source: str) -> str:
    index = source.find(_WINDOW_VALUE_RETURN_BASIS_BLOCK)
    assert index != -1, "window_value return_basis block missing"
    return source[:index] + source[index + len(_WINDOW_VALUE_RETURN_BASIS_BLOCK) :]


def test_deliberate_break_window_value_return_basis_guard(tmp_path: Path) -> None:
    """Deliberate-break guard: missing window_value return_basis validates when
    the check is removed."""
    broken_source = _without_window_value_return_basis_check(VALIDATOR.read_text(encoding="utf-8"))
    mod = _import_validator_variant(broken_source, tmp_path, "no_window_return_basis")
    dictionary_path = ROOT / "docs" / "contracts" / "dictionary" / "terms.json"
    _, _, _make_window_fact, _valid_window_payload, _write, _report_for = (
        _window_value_fact_set_helpers(tmp_path)
    )
    payload = _valid_window_payload(_make_window_fact())
    payload["facts"][0].pop("return_basis")
    path = _write("window_no_return_basis_broken_validator.json", payload)
    report = mod.validate_fact_sets(
        paths=[path], schema_dir=SCHEMA_DIR, dictionary_path=dictionary_path
    )
    assert report.conformant, [v.message for v in report.violations]


def _simulated_value_fact_set_helpers(tmp_path: Path):
    """Shared builders for simulated_value --fact-set tests."""
    mod = _import_validator()
    dictionary_path = ROOT / "docs" / "contracts" / "dictionary" / "terms.json"
    doc_hash = "e" * 64
    document_id = f"document:{doc_hash}"

    def _make_simulated_fact(
        *,
        variable_id: str = "var:sim-ann-ret-reference-sleeve",
        ontology_key: str = "sim.annual_return",
        unit: str = "ratio_per_year",
        value: float = 0.0715,
    ) -> dict:
        return {
            "schema_version": "tracked-variable/v1",
            "variable_id": variable_id,
            "ontology_key": ontology_key,
            "entity_ref": "portfolio:reference_sleeve_study.total",
            "document_id": document_id,
            "frequency": "M",
            "simulation": {
                "config_sha256": "c" * 64,
                "seed": 42,
                "n_simulations": 1000,
                "n_months": 12,
            },
            "value": value,
            "unit": unit,
            "provenance": {
                "document": {"source_id": doc_hash},
                "mirror": {},
            },
            "evidence": {
                "schema_version": "evidence-object/v1",
                "evidence_id": f"ev:{variable_id}",
                "fact_ref": variable_id,
                "source_id": doc_hash,
                "method": "computed",
                "excerpt": None,
                "locator": {"fact_refs": ["var:index-ret-2025-05", "var:index-ret-2026-04"]},
            },
        }

    def _valid_simulated_payload(*facts: dict) -> dict:
        return {
            "schema_version": "fact-set/v1",
            "producer": "stranske/Portable-Alpha-Extension-Model",
            "dictionary_version": "1",
            "facts": list(facts) if facts else [_make_simulated_fact()],
        }

    def _write(name: str, payload: object) -> Path:
        path = tmp_path / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def _report_for(path: Path):
        return mod.validate_fact_sets(
            paths=[path], schema_dir=SCHEMA_DIR, dictionary_path=dictionary_path
        )

    return mod, dictionary_path, _make_simulated_fact, _valid_simulated_payload, _write, _report_for


def test_fact_set_accepts_simulated_value(tmp_path: Path, capsys) -> None:
    mod, dictionary_path, _, _valid_simulated_payload, _write, _report_for = (
        _simulated_value_fact_set_helpers(tmp_path)
    )
    payload = _valid_simulated_payload()
    fact = payload["facts"][0]
    assert fact["ontology_key"] == "sim.annual_return"
    assert fact["entity_ref"] == "portfolio:reference_sleeve_study.total"
    assert len(fact["evidence"]["locator"]["fact_refs"]) == 2
    assert "page" not in fact["evidence"]["locator"]
    valid_path = _write("simulated_value.json", payload)
    report = _report_for(valid_path)
    assert report.conformant, [v.message for v in report.violations]
    assert (
        mod.main(
            [
                "--fact-set",
                str(valid_path),
                "--schema-dir",
                str(SCHEMA_DIR),
                "--dictionary",
                str(dictionary_path),
            ]
        )
        == 0
    )
    assert "fact-set/v1: 1 file(s) conform to schema" in capsys.readouterr().out


def test_fact_set_refuses_simulated_value_without_seed(tmp_path: Path) -> None:
    mod, _, _, _valid_simulated_payload, _write, _report_for = _simulated_value_fact_set_helpers(
        tmp_path
    )
    payload = _valid_simulated_payload()
    del payload["facts"][0]["simulation"]["seed"]
    path = _write("simulated_without_seed.json", payload)
    report = _report_for(path)
    assert not report.conformant
    assert any("simulation.seed" in v.message for v in report.violations), [
        v.message for v in report.violations
    ]
    assert mod.main(["--fact-set", str(path)]) == 1


def test_fact_set_refuses_simulated_value_with_window_end(tmp_path: Path) -> None:
    mod, _, _, _valid_simulated_payload, _write, _report_for = _simulated_value_fact_set_helpers(
        tmp_path
    )
    payload = _valid_simulated_payload()
    payload["facts"][0]["window_end"] = "2026-04-30"
    path = _write("simulated_with_window_end.json", payload)
    report = _report_for(path)
    assert not report.conformant
    assert any("window_end" in v.message for v in report.violations), [
        v.message for v in report.violations
    ]
    assert mod.main(["--fact-set", str(path)]) == 1


def test_fact_set_validates_other_simulated_value_rules(tmp_path: Path) -> None:
    _, _, _make_simulated_fact, _valid_simulated_payload, _write, _report_for = (
        _simulated_value_fact_set_helpers(tmp_path)
    )

    all_three = _valid_simulated_payload(
        _make_simulated_fact(variable_id="var:sim-ann-ret", value=-0.01),
        _make_simulated_fact(
            variable_id="var:sim-ann-vol",
            ontology_key="sim.annual_volatility",
            value=0.12,
        ),
        _make_simulated_fact(
            variable_id="var:sim-max-dd",
            ontology_key="sim.max_drawdown",
            unit="ratio",
            value=0.18,
        ),
    )
    all_three_report = _report_for(_write("simulated_all_three.json", all_three))
    assert all_three_report.conformant, [v.message for v in all_three_report.violations]

    def _sim(p):
        return p["facts"][0]["simulation"]

    cases = [
        ("missing_simulation", lambda p: p["facts"][0].pop("simulation"), "simulation"),
        (
            "simulation_not_object",
            lambda p: p["facts"][0].__setitem__("simulation", []),
            "simulation",
        ),
        (
            "uppercase_config_sha",
            lambda p: _sim(p).__setitem__("config_sha256", "C" * 64),
            "config_sha256",
        ),
        (
            "short_config_sha",
            lambda p: _sim(p).__setitem__("config_sha256", "c" * 63),
            "config_sha256",
        ),
        ("negative_seed", lambda p: _sim(p).__setitem__("seed", -1), "simulation.seed"),
        ("bool_seed", lambda p: _sim(p).__setitem__("seed", True), "simulation.seed"),
        ("zero_n_simulations", lambda p: _sim(p).__setitem__("n_simulations", 0), "n_simulations"),
        ("float_n_months", lambda p: _sim(p).__setitem__("n_months", 12.0), "n_months"),
        ("missing_n_months", lambda p: _sim(p).pop("n_months"), "n_months"),
        ("bad_frequency", lambda p: p["facts"][0].__setitem__("frequency", "Q"), "frequency"),
        ("missing_frequency", lambda p: p["facts"][0].pop("frequency"), "frequency"),
        ("with_as_of", lambda p: p["facts"][0].__setitem__("as_of", "2026-04-30"), "as_of"),
        (
            "with_period_end",
            lambda p: p["facts"][0].__setitem__("period_end", "2026-04-30"),
            "period_end",
        ),
        (
            "with_window_start",
            lambda p: p["facts"][0].__setitem__("window_start", "2025-05-31"),
            "window_start",
        ),
        (
            "non_computed_method",
            lambda p: p["facts"][0]["evidence"].__setitem__("method", "parser"),
            "computed",
        ),
        (
            "page_locator",
            lambda p: p["facts"][0]["evidence"].__setitem__("locator", {"page": 0}),
            "fact_refs",
        ),
        (
            "duplicate_fact_refs",
            lambda p: p["facts"][0]["evidence"].__setitem__(
                "locator", {"fact_refs": ["var:index-ret-1", "var:index-ret-1"]}
            ),
            "fact_refs",
        ),
        (
            "negative_max_drawdown",
            lambda p: p["facts"].__setitem__(
                0,
                _make_simulated_fact(ontology_key="sim.max_drawdown", unit="ratio", value=-0.18),
            ),
            "sign non_negative",
        ),
        (
            "negative_annual_volatility",
            lambda p: p["facts"][0].update(ontology_key="sim.annual_volatility", value=-0.12),
            "sign non_negative",
        ),
        (
            "fund_entity_ref",
            lambda p: p["facts"][0].__setitem__("entity_ref", "fund:reference_sleeve_study"),
            "entity_ref type 'fund'",
        ),
        (
            "max_drawdown_per_year_unit",
            lambda p: p["facts"].__setitem__(
                0,
                _make_simulated_fact(
                    ontology_key="sim.max_drawdown", unit="ratio_per_year", value=0.18
                ),
            ),
            "canonical_unit",
        ),
    ]
    for label, mutator, expected_token in cases:
        payload = _valid_simulated_payload()
        mutator(payload)
        report = _report_for(_write(f"simulated_{label}.json", payload))
        assert not report.conformant, label
        assert any(expected_token in v.message for v in report.violations), (
            label,
            [v.message for v in report.violations],
        )


@pytest.fixture
def snapshot_allocation_fact_set() -> dict:
    doc_hash = "f8f1041378a21e85715ff022099917a411baeff87fec08b57a479ac50445728f"
    variable_id = "var:okfprs-equity-weight-2024-06-30"
    return {
        "schema_version": "fact-set/v1",
        "producer": PRODUCER_REPO,
        "dictionary_version": "1",
        "facts": [
            {
                "schema_version": "tracked-variable/v1",
                "variable_id": variable_id,
                "ontology_key": "alloc.equity_weight",
                "entity_ref": "pension:oklahoma_firefighters_pension_and_retirement_system",
                "document_id": f"document:{doc_hash}",
                "value": 0.624,
                "unit": "ratio",
                "as_of": "2024-06-30",
                "provenance": {"document": {"source_id": doc_hash}, "mirror": {}},
                "evidence": {
                    "schema_version": "evidence-object/v1",
                    "evidence_id": f"ev:{variable_id}",
                    "fact_ref": variable_id,
                    "source_id": doc_hash,
                    "method": "text",
                    "excerpt": None,
                    "locator": {"page": 80},
                },
            }
        ],
    }


def test_fact_set_accepts_snapshot_allocation_fact(
    tmp_path: Path, capsys, snapshot_allocation_fact_set: dict
) -> None:
    mod = _import_validator()
    dictionary_path = SCHEMA_DIR.parent / "dictionary" / "terms.json"
    path = tmp_path / "snapshot_allocation.json"
    path.write_text(json.dumps(snapshot_allocation_fact_set), encoding="utf-8")

    report = mod.validate_fact_sets(
        paths=[path], schema_dir=SCHEMA_DIR, dictionary_path=dictionary_path
    )
    assert report.conformant, [v.message for v in report.violations]
    assert mod.main(["--fact-set", str(path)]) == 0
    assert "fact-set/v1: 1 file(s) conform to schema" in capsys.readouterr().out


def test_fact_set_refuses_snapshot_fact_without_as_of(
    tmp_path: Path, snapshot_allocation_fact_set: dict
) -> None:
    mod = _import_validator()
    dictionary_path = SCHEMA_DIR.parent / "dictionary" / "terms.json"
    del snapshot_allocation_fact_set["facts"][0]["as_of"]
    path = tmp_path / "snapshot_without_as_of.json"
    path.write_text(json.dumps(snapshot_allocation_fact_set), encoding="utf-8")

    report = mod.validate_fact_sets(
        paths=[path], schema_dir=SCHEMA_DIR, dictionary_path=dictionary_path
    )
    assert not report.conformant
    assert any("as_of" in v.message for v in report.violations), [
        v.message for v in report.violations
    ]


SNAPSHOT_ALLOCATION_KEYS = (
    "alloc.equity_weight",
    "alloc.fixed_income_weight",
    "alloc.real_estate_weight",
    "alloc.alternatives_weight",
    "alloc.cash_weight",
)


@pytest.mark.parametrize("ontology_key", SNAPSHOT_ALLOCATION_KEYS)
@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, None),
        ({"value": 0}, None),
        ({"value": -0.05}, ("value", "sign non_negative")),
        ({"as_reported_value": -0.05}, None),
        ({"value": -0.05, "as_reported_value": 0.05}, ("value", "sign non_negative")),
        ({"entity_ref": "manager:example"}, ("entity_ref", "entity_ref type 'manager'")),
        ({"entity_ref": "fund:example"}, ("entity_ref", "entity_ref type 'fund'")),
        ({"entity_ref": "pension:fund:example"}, None),
        ({"entity_ref": "fund:pension:example"}, ("entity_ref", "entity_ref type 'fund'")),
        ({"value": None, "status": "not_disclosed"}, None),
        (
            {"value": None, "status": "not_disclosed", "entity_ref": "fund:example"},
            ("entity_ref", "entity_ref type 'fund'"),
        ),
    ],
    ids=[
        "valid",
        "zero",
        "negative",
        "negative_reported_value",
        "negative_canonical_value_with_positive_reported_value",
        "manager_entity",
        "fund_entity",
        "pension_with_nested_identifier",
        "fund_with_pension_in_identifier",
        "missing_value",
        "missing_value_fund_entity",
    ],
)
def test_fact_set_enforces_snapshot_allocation_constraints(
    tmp_path: Path,
    snapshot_allocation_fact_set: dict,
    ontology_key: str,
    changes: dict,
    expected: tuple[str, str] | None,
) -> None:
    mod = _import_validator()
    snapshot_allocation_fact_set["facts"][0].update(ontology_key=ontology_key, **changes)
    path = tmp_path / "snapshot_constraints.json"
    path.write_text(json.dumps(snapshot_allocation_fact_set), encoding="utf-8")

    report = mod.validate_fact_sets(
        paths=[path],
        schema_dir=SCHEMA_DIR,
        dictionary_path=SCHEMA_DIR.parent / "dictionary" / "terms.json",
    )
    if expected is None:
        assert report.conformant, [v.message for v in report.violations]
        return
    field, message = expected
    assert len(report.violations) == 1, [v.message for v in report.violations]
    assert report.violations[0].path == f"{path}:/facts/0/{field}"
    assert message in report.violations[0].message


@pytest.mark.parametrize(
    ("dictionary_changes", "rejects_sign", "rejects_entity"),
    [
        pytest.param({}, True, True, id="default-dictionary"),
        pytest.param({"sign": "any"}, False, True, id="allow-negative"),
        pytest.param({"entity_types": ["pension", "fund"]}, True, False, id="allow-fund"),
        pytest.param(
            {"sign": "any", "entity_types": ["pension", "fund"]},
            False,
            False,
            id="allow-both",
        ),
    ],
)
def test_snapshot_fact_set_cli_enforces_dictionary_constraints(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    snapshot_allocation_fact_set: dict,
    dictionary_changes: dict,
    rejects_sign: bool,
    rejects_entity: bool,
) -> None:
    mod = _import_validator()
    fact = snapshot_allocation_fact_set["facts"][0]
    fact.update(value=-0.05, entity_ref="fund:example")
    fact_path = tmp_path / "snapshot.json"
    fact_path.write_text(json.dumps(snapshot_allocation_fact_set), encoding="utf-8")
    args = ["--fact-set", str(fact_path)]

    if dictionary_changes:
        dictionary_path = SCHEMA_DIR.parent / "dictionary" / "terms.json"
        dictionary = json.loads(dictionary_path.read_text(encoding="utf-8"))
        dictionary["terms"][fact["ontology_key"]].update(dictionary_changes)
        alternate_path = tmp_path / "terms.json"
        alternate_path.write_text(json.dumps(dictionary), encoding="utf-8")
        args.extend(["--dictionary", str(alternate_path)])

    assert mod.main(args) == int(rejects_sign or rejects_entity)
    errors = capsys.readouterr().err
    assert ("sign non_negative" in errors) == rejects_sign
    assert ("entity_ref type 'fund'" in errors) == rejects_entity


def test_synced_snapshot_fact_set_cli_enforces_bundled_dictionary_outside_checkout(
    tmp_path: Path, snapshot_allocation_fact_set: dict
) -> None:
    validator_path = VALIDATOR.relative_to(ROOT).as_posix()
    manifest = compile_manifest(ROOT / ".github" / "sync-manifest.yml", repo_root=ROOT)
    plan, _ = select_plan(
        manifest.to_plan(),
        mode="source-delta",
        changed_paths=[validator_path],
        base_sha="1" * 40,
        source_commit="2" * 40,
    )
    consumer = tmp_path / "consumer"
    for entry in plan["entries"]:
        destination = consumer / entry["target"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / entry["resolved_source"], destination)

    facts = snapshot_allocation_fact_set["facts"]
    valid_fact = facts[0]
    invalid_allocations = [
        {"ontology_key": "alloc.cash_weight", "value": -0.05},
        {"ontology_key": "alloc.real_estate_weight", "entity_ref": "fund:example"},
        {
            "ontology_key": "alloc.fixed_income_weight",
            "value": -0.05,
            "entity_ref": "fund:example",
        },
    ]
    for changes in invalid_allocations:
        variable_id = f"var:{changes['ontology_key']}"
        facts.append(
            {
                **valid_fact,
                **changes,
                "variable_id": variable_id,
                "evidence": {
                    **valid_fact["evidence"],
                    "evidence_id": f"ev:{variable_id}",
                    "fact_ref": variable_id,
                },
            }
        )
    fact_path = tmp_path / "snapshot.json"
    fact_path.write_text(json.dumps(snapshot_allocation_fact_set), encoding="utf-8")
    report_path = tmp_path / "report.json"

    result = subprocess.run(
        [
            sys.executable,
            str(consumer / validator_path),
            "--fact-set",
            str(fact_path),
            "--report-json",
            str(report_path),
        ],
        # Consumers can call the synced validator from outside their checkout.
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["conformant"] is False
    expected = {
        f"{fact_path}:/facts/1/value": "sign non_negative",
        f"{fact_path}:/facts/2/entity_ref": "entity_ref type 'fund'",
        f"{fact_path}:/facts/3/value": "sign non_negative",
        f"{fact_path}:/facts/3/entity_ref": "entity_ref type 'fund'",
    }
    violations = report["violations"]
    assert len(violations) == len(expected)
    assert {violation["path"] for violation in violations} == expected.keys()
    for violation in violations:
        assert expected[violation["path"]] in violation["message"]


def test_tracked_variables_cli_works_with_two_schema_directory(tmp_path: Path, capsys) -> None:
    """Legacy --tracked-variables must not require fact-set-v1.schema.json in
    --schema-dir."""
    mod = _import_validator()
    minimal_schema_dir = tmp_path / "schemas"
    minimal_schema_dir.mkdir()
    for name in ("tracked-variable-v1.schema.json", "evidence-object-v1.schema.json"):
        (minimal_schema_dir / name).write_text(
            (SCHEMA_DIR / name).read_text(encoding="utf-8"), encoding="utf-8"
        )
    assert (
        mod.main(
            [
                "--tracked-variables",
                str(FIXTURES / "valid_tracked_variable.json"),
                "--schema-dir",
                str(minimal_schema_dir),
            ]
        )
        == 0
    )
    assert "1 file(s) conform" in capsys.readouterr().out


@pytest.mark.parametrize(
    "fixture,expected",
    [
        ("valid_document_mirror.json", 0),
        ("valid_empty_document_mirror.json", 0),
        ("invalid_document_mirror_bad_blob_path.json", 1),
        ("invalid_document_mirror_bad_urls.json", 1),
    ],
)
@pytest.mark.parametrize("schema_args", [[], ["--schema-dir", str(SCHEMA_DIR)]])
def test_mirror_manifest_cli_needs_no_participant_context(
    fixture, expected, capsys, schema_args
) -> None:
    mod = _import_validator()
    assert mod.main(["--mirror-manifest", str(FIXTURES / fixture), *schema_args]) == expected
    output = capsys.readouterr()
    if expected:
        assert output.err
    else:
        assert "1 file(s) conform" in output.out


def test_mirror_manifest_cli_reports_missing_and_invalid_json(tmp_path, capsys) -> None:
    mod = _import_validator()
    missing = tmp_path / "missing-mirror.json"
    assert mod.main(["--mirror-manifest", str(missing), "--schema-dir", str(SCHEMA_DIR)]) == 1
    assert f"cannot load mirror manifest {missing}" in capsys.readouterr().err

    bad_json = tmp_path / "bad-mirror.json"
    bad_json.write_text("{not json", encoding="utf-8")
    assert mod.main(["--mirror-manifest", str(bad_json), "--schema-dir", str(SCHEMA_DIR)]) == 1
    assert f"cannot load mirror manifest {bad_json}" in capsys.readouterr().err


def test_mirror_manifest_cli_reports_invalid_utf8(tmp_path, capsys) -> None:
    mod = _import_validator()
    path = tmp_path / "invalid-utf8.json"
    path.write_bytes(b"\xff")
    assert mod.main(["--mirror-manifest", str(path), "--schema-dir", str(SCHEMA_DIR)]) == 1
    assert f"cannot load mirror manifest {path}" in capsys.readouterr().err


def test_mirror_manifest_schema_violations_identify_each_input_file() -> None:
    mod = _import_validator()
    paths = [
        FIXTURES / "invalid_document_mirror_bad_blob_path.json",
        FIXTURES / "invalid_document_mirror_bad_urls.json",
    ]
    report = mod.validate_mirror_manifests(paths=paths, schema_dir=SCHEMA_DIR)
    assert not report.conformant
    assert all(
        any(violation.path.startswith(f"{path}:/") for violation in report.violations)
        for path in paths
    )


def test_tracked_variables_and_mirror_manifest_are_mutually_exclusive(capsys) -> None:
    mod = _import_validator()
    with pytest.raises(SystemExit) as exc:
        mod.main(
            [
                "--tracked-variables",
                str(FIXTURES / "valid_tracked_variable.json"),
                "--mirror-manifest",
                str(FIXTURES / "valid_document_mirror.json"),
                "--schema-dir",
                str(SCHEMA_DIR),
            ]
        )
    assert exc.value.code == 2
    assert "mutually exclusive" in capsys.readouterr().err


def test_self_smoke_and_mirror_manifest_are_mutually_exclusive(capsys) -> None:
    mod = _import_validator()
    with pytest.raises(SystemExit) as exc:
        mod.main(
            [
                "--self-smoke",
                "--mirror-manifest",
                str(FIXTURES / "invalid_document_mirror_bad_urls.json"),
                "--registry",
                str(REGISTRY),
                "--repo",
                PRODUCER_REPO,
                "--schema-dir",
                str(SCHEMA_DIR),
            ]
        )
    assert exc.value.code == 2
    assert "mutually exclusive" in capsys.readouterr().err


def test_self_smoke_and_tracked_variables_are_mutually_exclusive(capsys) -> None:
    mod = _import_validator()
    with pytest.raises(SystemExit) as exc:
        mod.main(
            [
                "--self-smoke",
                "--tracked-variables",
                str(FIXTURES / "valid_tracked_variable.json"),
                "--schema-dir",
                str(SCHEMA_DIR),
            ]
        )
    assert exc.value.code == 2
    assert "mutually exclusive" in capsys.readouterr().err


def test_every_schema_format_is_enforced() -> None:
    mod = _import_validator()
    checked = 0
    for path in sorted(SCHEMA_DIR.glob("*.schema.json")):
        validator = mod._validator_for_schema(SCHEMA_DIR, path.name)
        pending = [json.loads(path.read_text())]
        while pending:
            subschema = pending.pop()
            pending.extend(DRAFT202012.subresources_of(subschema))
            if not isinstance(subschema, dict) or "format" not in subschema:
                continue
            # Validate the field itself so other required fields and branches cannot
            # mask a missing format check.
            errors = validator.evolve(schema=subschema).iter_errors("next tuesday")
            assert any(
                error.validator == "format" for error in errors
            ), f"{path.name} did not enforce {subschema['format']!r}"
            checked += 1
    assert checked > 0

    envelope = json.loads((FIXTURES / "valid_run.json").read_text(encoding="utf-8"))
    envelope["recorded_at"] = "next tuesday"
    report = mod.validate_envelope(
        envelope=envelope,
        manifest=json.loads((FIXTURES / "valid_manifest.json").read_text(encoding="utf-8")),
        schema_dir=SCHEMA_DIR,
        registry=_registry(),
        repo=PRODUCER_REPO,
    )
    assert not report.conformant
    assert any(v.path == "recorded_at" and "date-time" in v.message for v in report.violations)


@pytest.mark.parametrize(
    "path",
    sorted(
        {
            *FIXTURES.glob("valid_*.json"),
            FIXTURES.parent / "closer-operation" / "v1" / "minimal-operation.json",
            FIXTURES.parent / "langsmith_fleet" / "valid.ndjson",
            *(
                path
                for pattern in ("run.json", "manifest.json", "facts*.json")
                for path in INTEROP_FIXTURES.rglob(pattern)
            ),
        }
        - {
            FIXTURES / "valid_render_store_document_paths.json",  # Companion path map.
            INTEROP_FIXTURES / "level0" / "run.json",  # Deliberately omits manifest_ref.
        }
    ),
    ids=lambda path: path.relative_to(FIXTURES.parent).as_posix(),
)
def test_contract_examples_pass_format_aware_validation(path: Path) -> None:
    mod = _import_validator()
    contents = path.read_text(encoding="utf-8")
    records = contents.splitlines() if path.suffix == ".ndjson" else [contents]
    for serialized in records:
        record = json.loads(serialized)
        version = record["schema_version"] if "schema_version" in record else record["contract"]
        schema_name = f"{version.replace('/', '-')}.schema.json"
        mod._validator_for_schema(SCHEMA_DIR, schema_name).validate(record)


def _contract_records(
    value: object, discriminators: set[tuple[str, str]]
) -> Iterator[tuple[str, dict]]:
    if isinstance(value, dict):
        for key in ("schema_version", "contract", "schema"):
            version = value.get(key)
            if isinstance(version, str) and (key, version) in discriminators:
                yield version, value
                break
        for child in value.values():
            yield from _contract_records(child, discriminators)
    elif isinstance(value, list):
        for child in value:
            yield from _contract_records(child, discriminators)


def test_record_scan_includes_nested_contracts() -> None:
    manifest = {"schema_version": "artifact-manifest/v1"}
    envelope = {
        "schema_version": "run-contract/v1",
        "outputs": {"summary": {"records": [manifest]}},
    }
    discriminators = {
        ("schema_version", "run-contract/v1"),
        ("schema_version", "artifact-manifest/v1"),
    }

    assert list(_contract_records(envelope, discriminators)) == [
        ("run-contract/v1", envelope),
        ("artifact-manifest/v1", manifest),
    ]


def _format_error_paths(errors: Iterator[ValidationError]) -> Iterator[str]:
    for error in errors:
        if error.validator == "format":
            yield error.json_path
        yield from _format_error_paths(iter(error.context))


_FORMAT_AUDIT_CORPORA = [
    pytest.param(ROOT / "tests/fixtures", None, id="fixtures"),
    pytest.param(ROOT / "docs/contracts", None, id="contract-docs"),
]
# Supply artifacts from recent workflow runs and inventory the types from the
# producer outputs before sampling so an omitted type still has a required count.
if workflow_records := os.environ.get("BACKPLANE_WORKFLOW_RECORDS"):
    _FORMAT_AUDIT_CORPORA.append(pytest.param(Path(workflow_records), 20, id="workflow-artifacts"))


def _assert_workflow_record_counts(
    checked: Counter[str], emitted_types: set[str], known_types: set[str], minimum: int
) -> None:
    assert emitted_types, "Set BACKPLANE_WORKFLOW_RECORD_TYPES to the space-separated emitted types"
    unknown_types = emitted_types - known_types
    assert not unknown_types, f"Unknown workflow record types: {sorted(unknown_types)}"

    # The reference-run artifact always includes an envelope and a manifest.
    required_types = emitted_types | {"run-contract/v1", "artifact-manifest/v1"} | set(checked)
    undersampled = {
        version: checked[version]
        for version in sorted(required_types)
        if checked[version] < minimum
    }
    assert not undersampled, f"Fewer than {minimum} records: {undersampled}"


@pytest.mark.parametrize("sample_size", [0, 19, 20])
def test_workflow_record_audit_requires_each_emitted_type(sample_size: int) -> None:
    counts = Counter({"run-contract/v1": 20, "artifact-manifest/v1": 20})
    emitted_types = set(counts) | {"identity-map/v1"}
    if sample_size:
        counts["identity-map/v1"] = sample_size

    if sample_size < 20:
        with pytest.raises(AssertionError, match=rf"'identity-map/v1': {sample_size}\b"):
            _assert_workflow_record_counts(counts, emitted_types, emitted_types, 20)
    else:
        _assert_workflow_record_counts(counts, emitted_types, emitted_types, 20)


def _check_contract_record_corpus(
    directory: Path,
    *,
    minimum_per_type: int | None,
    emitted_types: set[str],
) -> None:
    mod = _import_validator()
    discriminators = set()
    validators = {}
    for path in SCHEMA_DIR.glob("*.schema.json"):
        validator = mod._validator_for_schema(SCHEMA_DIR, path.name)
        for key in ("schema_version", "contract", "schema"):
            version = validator.schema.get("properties", {}).get(key, {}).get("const")
            if isinstance(version, str):
                discriminators.add((key, version))
                validators[version] = validator

    expected_failures = {}
    if minimum_per_type is None and directory == ROOT / "tests/fixtures":
        expected_failures["backplane/invalid_document_mirror_bad_urls.json", 1] = {
            "$.created_at",
            "$.blobs[0].source_refs[0].url",
            "$.blobs[1].source_refs[0].web_url",
        }
    failures = {}
    workflow_schema_failures: dict[tuple[str, int], set[tuple[str, str]]] = {}
    checked: Counter[str] = Counter()
    rejected: Counter[str] = Counter()
    seen_workflow_records: set[str] = set()
    for path in sorted(directory.rglob("*")):
        if (
            not path.is_file()
            or path.suffix not in {".json", ".jsonl", ".ndjson", ".md"}
            or path.is_relative_to(SCHEMA_DIR)
            # Deliberately malformed input for the review-result parser.
            or path == FIXTURES.parent / "review_result" / "review-invalid.json"
        ):
            continue
        # Match discriminators after JSON decoding so escaped versions are included.
        contents = path.read_text(encoding="utf-8")
        if path.suffix == ".md":
            documents = re.findall(r"^```json[ \t]*\n(.*?)^```[ \t]*$", contents, re.M | re.S)
        elif path.suffix in {".jsonl", ".ndjson"}:
            documents = [line for line in contents.splitlines() if line.strip()]
        else:
            documents = [contents]
        records = (
            record
            for document in documents
            for record in _contract_records(json.loads(document), discriminators)
        )
        for index, (version, record) in enumerate(records, start=1):
            if minimum_per_type is not None:
                # The same record can appear in several artifact bundles or in
                # both a standalone file and an embedded record.
                serialized = json.dumps(record, sort_keys=True)
                if serialized in seen_workflow_records:
                    continue
                seen_workflow_records.add(serialized)
            checked[version] += 1
            location = (path.relative_to(directory).as_posix(), index)
            errors = list(validators[version].iter_errors(record))
            paths = set(_format_error_paths(iter(errors)))
            if paths:
                rejected[version] += 1
                failures[location] = paths
            # Examples may be partial. Workflow records must conform to the full
            # schema so a missing or mis-typed field cannot bypass its format check.
            if minimum_per_type is not None and errors:
                workflow_schema_failures[location] = {
                    (error.json_path, error.validator) for error in errors
                }

    for version in sorted(validators):
        print(
            f"{directory} {version}: {checked[version]} checked, {rejected[version]} rejected by format"
        )

    assert checked, f"No contract records found in {directory}"
    assert failures == expected_failures
    if minimum_per_type is not None:
        assert not workflow_schema_failures, f"Invalid workflow records: {workflow_schema_failures}"
        _assert_workflow_record_counts(checked, emitted_types, set(validators), minimum_per_type)


@pytest.mark.parametrize(("directory", "minimum_per_type"), _FORMAT_AUDIT_CORPORA)
def test_contract_record_corpora_for_format_regressions(
    directory: Path, minimum_per_type: int | None
) -> None:
    _check_contract_record_corpus(
        directory,
        minimum_per_type=minimum_per_type,
        emitted_types=set(os.environ.get("BACKPLANE_WORKFLOW_RECORD_TYPES", "").split()),
    )


def test_workflow_record_audit_counts_distinct_payloads(tmp_path: Path) -> None:
    filenames = ("valid_run.json", "valid_manifest.json")
    records = [json.loads((FIXTURES / name).read_text(encoding="utf-8")) for name in filenames]
    emitted_types = {record["schema_version"] for record in records}
    duplicate_bundle = tmp_path / "bundle.json"
    for name, record in zip(filenames, records, strict=True):
        (tmp_path / name).write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
    duplicate_bundle.write_text(json.dumps(records, indent=2), encoding="utf-8")

    with pytest.raises(AssertionError, match=r"Fewer than 2 records: .*'run-contract/v1': 1"):
        _check_contract_record_corpus(tmp_path, minimum_per_type=2, emitted_types=emitted_types)

    for record in records:
        record["run_id"] += "-second-run"
    duplicate_bundle.write_text(json.dumps(records, indent=2), encoding="utf-8")
    _check_contract_record_corpus(tmp_path, minimum_per_type=2, emitted_types=emitted_types)


def test_workflow_record_audit_rejects_records_with_non_string_timestamps(tmp_path: Path) -> None:
    envelope = json.loads((FIXTURES / "valid_run.json").read_text(encoding="utf-8"))
    envelope["recorded_at"] = 123
    (tmp_path / "run.json").write_text(json.dumps(envelope), encoding="utf-8")
    manifest = (FIXTURES / "valid_manifest.json").read_text(encoding="utf-8")
    (tmp_path / "manifest.json").write_text(manifest, encoding="utf-8")

    with pytest.raises(AssertionError, match=r"run\.json.*\$\.recorded_at.*type"):
        _check_contract_record_corpus(
            tmp_path,
            minimum_per_type=1,
            emitted_types={"run-contract/v1", "artifact-manifest/v1"},
        )


def test_workflow_record_audit_checks_escaped_contract_versions(tmp_path: Path) -> None:
    for name in ("valid_run.json", "valid_manifest.json"):
        (tmp_path / name).write_bytes((FIXTURES / name).read_bytes())

    envelope = json.loads((FIXTURES / "valid_run.json").read_text(encoding="utf-8"))
    envelope["recorded_at"] = "2026-05-29T18:00:00"
    escaped_record = json.dumps(envelope).replace("run-contract/v1", r"run-contract\/v1")
    (tmp_path / "escaped.json").write_text(escaped_record, encoding="utf-8")

    with pytest.raises(AssertionError, match=r"escaped\.json.*\$\.recorded_at"):
        _check_contract_record_corpus(
            tmp_path,
            minimum_per_type=1,
            emitted_types={"run-contract/v1", "artifact-manifest/v1"},
        )


def test_validator_discovers_nested_format_in_new_schema(tmp_path: Path) -> None:
    schema = {
        "type": "object",
        "properties": {"hosts": {"type": "array", "items": {"type": "string", "format": "ipv4"}}},
    }
    name = "hosts-v1.schema.json"
    (tmp_path / name).write_text(json.dumps(schema), encoding="utf-8")

    validator = _import_validator()._validator_for_schema(tmp_path, name)

    assert validator.is_valid({"hosts": ["192.0.2.1"]})
    assert [
        (error.validator, list(error.path))
        for error in validator.iter_errors({"hosts": ["next tuesday"]})
    ] == [("format", ["hosts", 0])]


def test_fact_set_enforces_format_in_referenced_schema() -> None:
    mod = _import_validator()
    path = INTEROP_FIXTURES / "level1" / "facts.json"
    fact_set = json.loads(path.read_text())
    fact_set["facts"][0]["extracted_at"] = "next tuesday"

    validator = mod._validator_for_schema(SCHEMA_DIR, "fact-set-v1.schema.json")
    assert [(error.validator, list(error.path)) for error in validator.iter_errors(fact_set)] == [
        ("format", ["facts", 0, "extracted_at"])
    ]


@pytest.mark.parametrize(
    ("schema_name", "missing_format"),
    [
        ("mosaic-core-v1.schema.json", "date"),
        ("document-mirror-v1.schema.json", "uri"),
        ("tracked-variable-v1.schema.json", "date"),
    ],
)
def test_required_format_checker_fails_closed_when_provider_is_unavailable(
    monkeypatch, schema_name: str, missing_format: str
) -> None:
    mod = _import_validator()
    checkers = dict(mod.FormatChecker.checkers)
    checkers.pop(missing_format)
    monkeypatch.setattr(mod.FormatChecker, "checkers", checkers)
    with pytest.raises(
        RuntimeError, match="install jsonschema rfc3339-validator rfc3986-validator"
    ):
        mod._validator_for_schema(SCHEMA_DIR, schema_name)


@pytest.mark.parametrize("format_name", ["date-time", "uri"])
def test_required_format_checker_rejects_registered_but_ineffective_provider(
    monkeypatch, format_name: str
) -> None:
    mod = _import_validator()
    checkers = dict(mod.FormatChecker.checkers)
    checkers[format_name] = (lambda value: True, ())
    monkeypatch.setattr(mod.FormatChecker, "checkers", checkers)
    with pytest.raises(RuntimeError, match=f"format checker.*ineffective: {format_name}"):
        mod._required_format_checker(format_name)


@pytest.mark.parametrize(
    ("schema_name", "missing_format", "blocked_imports"),
    [
        (
            "document-mirror-v1.schema.json",
            "uri",
            ("rfc3986_validator", "rfc3987"),
        ),
    ],
)
def test_required_format_checker_fails_closed_without_optional_provider_import(
    schema_name: str, missing_format: str, blocked_imports: tuple[str, ...]
) -> None:
    """Exercise jsonschema registration in a fresh process without the
    provider."""
    code = f"""
import builtins
from pathlib import Path
real_import = builtins.__import__
blocked = {blocked_imports!r}
def without_provider(name, *args, **kwargs):
    if name in blocked:
        raise ImportError(name)
    return real_import(name, *args, **kwargs)
builtins.__import__ = without_provider
from scripts.validate_run_contract import _validator_for_schema
try:
    _validator_for_schema(Path('docs/contracts/schemas'), {schema_name!r})
except RuntimeError as exc:
    assert {missing_format!r} in str(exc), str(exc)
else:
    raise AssertionError('missing format provider did not fail closed')
"""
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_date_times_are_enforced_without_the_optional_package(tmp_path: Path) -> None:
    """Most receivers do not install rfc3339-validator.

    The delivered script must accept a valid run there and still reject
    a malformed timestamp.
    """
    bad = json.loads((FIXTURES / "valid_run.json").read_text(encoding="utf-8"))
    bad["recorded_at"] = "2026-02-30T10:00:00Z"
    bad_path = tmp_path / "bad_run.json"
    bad_path.write_text(json.dumps(bad), encoding="utf-8")
    code = """
import runpy, sys
sys.modules["rfc3339_validator"] = None
import jsonschema
assert "date-time" not in jsonschema.FormatChecker.checkers
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""

    def run(envelope: Path) -> subprocess.CompletedProcess[str]:
        args = [str(envelope), "--manifest", str(FIXTURES / "valid_manifest.json")]
        args += ["--registry", str(REGISTRY), "--schema-dir", str(SCHEMA_DIR)]
        args += ["--repo", PRODUCER_REPO]
        return subprocess.run(
            [sys.executable, "-c", code, str(VALIDATOR), *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    valid = run(FIXTURES / "valid_run.json")
    assert valid.returncode == 0, valid.stdout + valid.stderr
    invalid = run(bad_path)
    assert invalid.returncode == 1, invalid.stdout + invalid.stderr
    assert "recorded_at" in invalid.stdout + invalid.stderr
    assert "Traceback" not in invalid.stderr


@pytest.mark.parametrize(
    "value",
    [
        "2026-12-31T23:59:59Z",
        "2026-12-31t23:59:59z",
        "2024-02-29T00:00:00.123456+05:30",
        "2026-02-29T00:00:00Z",
        "2026-02-30T10:00:00Z",
        "2026-13-01T00:00:00Z",
        "0000-01-01T00:00:00Z",
        "2026-12-31T24:00:00Z",
        "2026-12-31T23:59:60Z",
        "2026-12-31T23:59:59",
        "2026-12-31 23:59:59Z",
        "2026-12-31T23:59:59+24:00",
        "2026-12-31T23:59:59.Z",
        "2026-12-31",
        "next tuesday",
        "",
        "\u0662026-12-31T23:59:59Z",
    ],
)
def test_builtin_date_time_rule_matches_the_optional_package(value: str) -> None:
    package = pytest.importorskip("rfc3339_validator")
    mod = _import_validator()
    assert mod._is_rfc3339_date_time(value) is package.validate_rfc3339(value.upper())


@pytest.mark.parametrize("mode", [[str(FIXTURES / "valid_run.json")], ["--self-smoke"]])
@pytest.mark.parametrize("missing", ["--registry", "--repo"])
def test_run_contract_modes_still_require_participant_context(mode, missing, capsys) -> None:
    mod = _import_validator()
    args = [*mode, "--schema-dir", str(SCHEMA_DIR)]
    if missing != "--registry":
        args += ["--registry", str(REGISTRY)]
    if missing != "--repo":
        args += ["--repo", PRODUCER_REPO]
    with pytest.raises(SystemExit) as exc:
        mod.main(args)
    assert exc.value.code == 2
    assert missing in capsys.readouterr().err


def test_cli_exit_codes(tmp_path, capsys) -> None:
    mod = _import_validator()
    # Valid -> exit 0.
    rc = mod.main(
        [
            str(FIXTURES / "valid_run.json"),
            "--manifest",
            str(FIXTURES / "valid_manifest.json"),
            "--registry",
            str(REGISTRY),
            "--schema-dir",
            str(SCHEMA_DIR),
            "--repo",
            PRODUCER_REPO,
        ]
    )
    assert rc == 0
    # Invalid (missing required cost) -> exit 1 under strict.
    rc = mod.main(
        [
            str(FIXTURES / "missing_cost.json"),
            "--registry",
            str(REGISTRY),
            "--schema-dir",
            str(SCHEMA_DIR),
            "--repo",
            PRODUCER_REPO,
        ]
    )
    assert rc == 1
    # Same invalid envelope under --warn-only -> exit 0.
    rc = mod.main(
        [
            str(FIXTURES / "missing_cost.json"),
            "--registry",
            str(REGISTRY),
            "--schema-dir",
            str(SCHEMA_DIR),
            "--repo",
            PRODUCER_REPO,
            "--warn-only",
        ]
    )
    assert rc == 0

    # Bad/missing manifests are load errors, not traceback crashes.
    missing_manifest = tmp_path / "missing-manifest.json"
    rc = mod.main(
        [
            str(FIXTURES / "valid_run.json"),
            "--manifest",
            str(missing_manifest),
            "--registry",
            str(REGISTRY),
            "--schema-dir",
            str(SCHEMA_DIR),
            "--repo",
            PRODUCER_REPO,
        ]
    )
    assert rc == 2
    captured = capsys.readouterr()
    assert f"ERROR: cannot load artifact manifest {missing_manifest}:" in captured.err

    bad_manifest = tmp_path / "bad-manifest.json"
    bad_manifest.write_text("{not json", encoding="utf-8")
    rc = mod.main(
        [
            str(FIXTURES / "valid_run.json"),
            "--manifest",
            str(bad_manifest),
            "--registry",
            str(REGISTRY),
            "--schema-dir",
            str(SCHEMA_DIR),
            "--repo",
            PRODUCER_REPO,
        ]
    )
    assert rc == 2
    captured = capsys.readouterr()
    assert f"ERROR: cannot load artifact manifest {bad_manifest}:" in captured.err


def test_missing_envelope_skips_for_candidate_and_planned_and_absent(tmp_path) -> None:
    # A missing run.json must be an opt-in SKIP (exit 0) for a candidate
    # consumer (LMS), a not-yet-emitting "planned" producer (Trend), and
    # an absent repo -- the caller's emit-reference-run job legitimately
    # produces nothing until an emitter is wired. Regression guard for the
    # "cannot load run envelope -> exit 2" crash that gated every PR.
    mod = _import_validator()
    missing = tmp_path / "does-not-exist" / "run.json"
    for repo in (
        "stranske/learning-management-system",  # candidate consumer
        "stranske/Trend_Model_Project",  # planned producer
        "stranske/not-a-participant",  # absent
    ):
        rc = mod.main(
            [
                str(missing),
                "--registry",
                str(REGISTRY),
                "--schema-dir",
                str(SCHEMA_DIR),
                "--repo",
                repo,
            ]
        )
        assert rc == 0, f"missing envelope should skip (exit 0) for {repo}, got {rc}"


def test_missing_envelope_decision_by_status() -> None:
    # The pure helper: any active participant fails on a missing envelope;
    # everyone else (planned/candidate/none/absent) skips.
    mod = _import_validator()
    run_json = Path("artifacts/reference/run.json")

    def reg(role: str, status: str) -> dict:
        return {"participants": [{"repo": "stranske/X", "role": role, "status": status}]}

    # Actively emitting -> a vanished envelope/input is a real regression -> fail.
    for role, status in (
        ("producer", "emitting"),
        ("producer", "conformant"),
        ("bridge", "emitting"),
        ("consumer", "conformant"),
    ):
        report = mod.missing_envelope_report(reg(role, status), "stranske/X", run_json)
        assert not report.skipped and not report.conformant, (role, status)
        assert f"role='{role}'" in report.violations[0].message

    # Not-yet-emitting / opt-out -> skip.
    for role, status in (
        ("producer", "planned"),
        ("consumer", "candidate"),
        ("producer", "none"),
        ("bridge", "planned"),
    ):
        report = mod.missing_envelope_report(reg(role, status), "stranske/X", run_json)
        assert report.skipped and report.conformant, (role, status)

    # Absent repo -> skip.
    report = mod.missing_envelope_report({"participants": []}, "stranske/Y", run_json)
    assert report.skipped and report.conformant


def test_consumer_convention_only_ingest_passes_without_schema_validation() -> None:
    """Convention-only ingests declare a surface but skip JSON Schema
    validation."""
    mod = _import_validator()
    document = {"note": "not a run envelope or evidence object"}
    registry = {
        "participants": [
            {
                "repo": "stranske/Identity-Consumer",
                "role": "consumer",
                "status": "conformant",
                "ingests": ["identity-map-conventions"],
            }
        ]
    }

    report = mod.validate_envelope(
        envelope=document,
        schema_dir=SCHEMA_DIR,
        registry=registry,
        repo="stranske/Identity-Consumer",
        manifest=None,
    )

    assert report.conformant
    assert not report.violations
    assert report.role == "consumer"


def test_consumer_reports_closest_schema_errors_when_no_ingest_matches() -> None:
    """When none of several declared schemas match, surface the fewest-error
    schema."""
    mod = _import_validator()
    document = {
        "schema_version": "evidence-object/v1",
        "evidence_id": "ev-1",
        "fact_ref": "metric.alpha",
        "source_id": "source-1",
        "excerpt": "The metric record has an invalid validation method.",
        "method": "not-a-valid-method",
    }
    registry = {
        "participants": [
            {
                "repo": "stranske/Consumer",
                "role": "consumer",
                "status": "conformant",
                "ingests": ["evidence-object/v1", "artifact-manifest/v1"],
            }
        ]
    }

    report = mod.validate_envelope(
        envelope=document,
        schema_dir=SCHEMA_DIR,
        registry=registry,
        repo="stranske/Consumer",
        manifest=None,
    )

    assert not report.conformant
    assert len(report.violations) == 1
    assert report.violations[0].message == "ingested-as-evidence-object/v1: (enum)"
    assert report.violations[0].path == "/method"


def test_unsafe_raw_payload_fields_rejected_via_cli(tmp_path, capsys) -> None:
    """Acceptance: CLI main path rejects unsafe raw payload fields in strict
    mode (exit 1) and warns in warn-only mode (exit 0)."""
    mod = _import_validator()

    # Create a temporary run envelope with an unsafe raw payload field (prompt)
    unsafe_envelope = {
        "schema_version": "run-contract/v1",
        "repo": "stranske/Pension-Data",
        "tool": "test-tool",
        "run_id": "sha256:test123",
        "status": "success",
        "actor": {"kind": "ci", "id": "test", "intent": "test"},
        "inputs": {"prompt": "sensitive data that should not be inlined"},
        "outputs": {"manifest_ref": "artifact:manifest.json", "summary": {}, "artifact_ids": []},
        "provenance": {"tool_version": "0.1.0"},
        "cost": {"usd": None, "input_tokens": 0, "output_tokens": 0},
        "latency": {"wall_ms": 12.0},
        "warnings": [],
        "data_quality": {"overall_status": "ok"},
        "evidence_refs": [],
        "identity_refs": [],
    }

    run_json = tmp_path / "unsafe_run.json"
    run_json.write_text(json.dumps(unsafe_envelope))

    # Test strict mode: should exit 1 and report unsafe field
    rc = mod.main(
        [
            str(run_json),
            "--registry",
            str(REGISTRY),
            "--schema-dir",
            str(SCHEMA_DIR),
            "--repo",
            PRODUCER_REPO,
        ]
    )
    assert rc == 1, f"Expected exit 1 in strict mode, got {rc}"
    captured = capsys.readouterr()
    assert "unsafe raw payload field 'prompt' inlined" in captured.err
    # Report only the unsafe field name; raw prompt content must not leak.
    assert "sensitive data that should not be inlined" not in captured.err

    # Test warn-only mode: same unsafe envelope should exit 0
    rc = mod.main(
        [
            str(run_json),
            "--registry",
            str(REGISTRY),
            "--schema-dir",
            str(SCHEMA_DIR),
            "--repo",
            PRODUCER_REPO,
            "--warn-only",
        ]
    )
    assert rc == 0, f"Expected exit 0 in warn-only mode, got {rc}"
    captured = capsys.readouterr()
    assert "unsafe raw payload field 'prompt' inlined" in captured.err
    # Report only the unsafe field name; raw prompt content must not leak.
    assert "sensitive data that should not be inlined" not in captured.err


def test_unsafe_raw_payload_validation_direct() -> None:
    """Acceptance: validate_envelope rejects multiple unsafe raw payload fields
    and identifies them by name only."""
    mod = _import_validator()

    # Test envelope with multiple unsafe fields
    unsafe_envelope = {
        "schema_version": "run-contract/v1",
        "repo": "stranske/Pension-Data",
        "tool": "test-tool",
        "run_id": "sha256:test456",
        "status": "success",
        "actor": {"kind": "ci", "id": "test", "intent": "test"},
        "inputs": {"prompt": "sensitive prompt data"},
        "outputs": {
            "manifest_ref": "artifact:manifest.json",
            "summary": {"model_output": "sensitive model output"},
            "artifact_ids": [],
        },
        "provenance": {"tool_version": "0.1.0"},
        "cost": {"usd": None, "input_tokens": 0, "output_tokens": 0},
        "latency": {"wall_ms": 12.0},
        "warnings": [],
        "data_quality": {"overall_status": "ok"},
        "evidence_refs": [],
        "identity_refs": [],
    }

    report = mod.validate_envelope(
        envelope=unsafe_envelope,
        schema_dir=SCHEMA_DIR,
        registry=_registry(),
        repo=PRODUCER_REPO,
        manifest=None,
    )

    assert not report.conformant
    assert not report.skipped

    # Check that both unsafe fields are identified by name
    violation_messages = [v.message for v in report.violations]
    assert any("unsafe raw payload field 'prompt' inlined" in msg for msg in violation_messages)
    assert any(
        "unsafe raw payload field 'model_output' inlined" in msg for msg in violation_messages
    )

    # Ensure raw payload content is not echoed in any violation message
    for msg in violation_messages:
        assert "sensitive prompt data" not in msg
        assert "sensitive model output" not in msg


def test_consumer_mixed_unknown_ingest_token_fails() -> None:
    """Unknown ingest tokens are invalid even when another declared token
    matches."""
    mod = _import_validator()
    evidence = {
        "schema_version": "evidence-object/v1",
        "evidence_id": "ev-1",
        "fact_ref": "metric.alpha",
        "source_id": "source-1",
        "method": "computed",
    }
    registry = {
        "participants": [
            {
                "repo": "stranske/Consumer",
                "role": "consumer",
                "status": "conformant",
                "ingests": ["evidence-object/v1", "typo-object/v1"],
            }
        ]
    }

    report = mod.validate_envelope(
        envelope=evidence,
        schema_dir=SCHEMA_DIR,
        registry=registry,
        repo="stranske/Consumer",
        manifest=None,
    )

    assert not report.conformant
    assert any(
        v.message == "unknown ingest schema token 'typo-object/v1'" for v in report.violations
    )


def test_find_participant_helper() -> None:
    """Test _find_participant helper independently."""
    mod = _import_validator()
    registry = _registry()

    # Existing participant
    entry = mod._find_participant(registry, "stranske/Pension-Data")
    assert entry is not None
    assert entry["repo"] == "stranske/Pension-Data"
    assert entry["role"] == "producer"

    # Absent participant
    entry = mod._find_participant(registry, "stranske/not-a-participant")
    assert entry is None


def test_is_missing_envelope_a_failure_helper() -> None:
    """Test _is_missing_envelope_a_failure helper independently."""
    mod = _import_validator()

    # Emitting producer -> should fail
    entry = {"repo": "stranske/X", "role": "producer", "status": "emitting"}
    assert mod._is_missing_envelope_a_failure(entry) is True

    # Conformant producer -> should fail
    entry = {"repo": "stranske/X", "role": "producer", "status": "conformant"}
    assert mod._is_missing_envelope_a_failure(entry) is True

    # Emitting bridge -> should fail
    entry = {"repo": "stranske/X", "role": "bridge", "status": "emitting"}
    assert mod._is_missing_envelope_a_failure(entry) is True

    # Conformant consumer -> should fail
    entry = {"repo": "stranske/X", "role": "consumer", "status": "conformant"}
    assert mod._is_missing_envelope_a_failure(entry) is True

    # Planned producer -> should skip (not fail)
    entry = {"repo": "stranske/X", "role": "producer", "status": "planned"}
    assert mod._is_missing_envelope_a_failure(entry) is False

    # Candidate consumer -> should skip
    entry = {"repo": "stranske/X", "role": "consumer", "status": "candidate"}
    assert mod._is_missing_envelope_a_failure(entry) is False

    # None status -> should skip
    entry = {"repo": "stranske/X", "role": "producer", "status": "none"}
    assert mod._is_missing_envelope_a_failure(entry) is False

    # Planned bridge -> should skip
    entry = {"repo": "stranske/X", "role": "bridge", "status": "planned"}
    assert mod._is_missing_envelope_a_failure(entry) is False

    # Absent participant (None) -> should skip
    assert mod._is_missing_envelope_a_failure(None) is False


def test_registry_shape_meta() -> None:
    reg = _registry()
    investment_repos = {
        "stranske/Pension-Data",
        "stranske/Trend_Model_Project",
        "stranske/Counter_Risk",
        "stranske/Portable-Alpha-Extension-Model",
        "stranske/Manager-Database",
        "stranske/Inv-Man-Intake",
    }
    producers = [p for p in reg["participants"] if p.get("role") == "producer"]
    assert {p["repo"] for p in producers} == investment_repos
    for p in reg["participants"]:
        assert p["contract_version"] == "run-contract/v1"
        assert p["role"] in {"producer", "consumer", "bridge"}
        assert p["status"] in {"planned", "emitting", "conformant", "candidate", "none"}
    # LMS appears as a candidate consumer AND in the producer exclusion list.
    lms = [p for p in reg["participants"] if p["repo"] == "stranske/learning-management-system"]
    assert len(lms) == 1
    assert lms[0]["role"] == "consumer"
    assert lms[0]["status"] == "candidate"
    excluded = {e["repo"]: e for e in reg["excluded"]}
    for repo in (
        "stranske/trip-planner",
        "stranske/Travel-Plan-Permission",
        "stranske/learning-management-system",
        "stranske/Workflows",
    ):
        assert repo in excluded
        assert excluded[repo]["reason"].strip()


def test_self_smoke_loads_every_bundled_schema(capsys) -> None:
    """Self-smoke must discover schemas, not name a hardcoded subset.

    A hardcoded triple silently skipped tracked-variable-v1 and
    capability-bundle-v1, so a malformed schema added to the directory
    would have passed the gate.
    """
    mod = _import_validator()
    rc = mod._self_smoke(SCHEMA_DIR, REGISTRY)
    assert rc == 0
    out = capsys.readouterr().out
    on_disk = sorted(path.name for path in SCHEMA_DIR.glob("*.schema.json"))
    assert on_disk, "no schemas on disk; fixture assumption broken"
    for name in on_disk:
        assert f"PASS schema loads + valid Draft202012: {name}" in out, name


@pytest.mark.parametrize("omitted", ["unsafe_prompt_inline.json", "valid_manifest.json"])
def test_self_smoke_can_require_bundled_fixtures(omitted, tmp_path, monkeypatch, capsys) -> None:
    mod = _import_validator()
    monkeypatch.setattr(mod, "__file__", str(tmp_path / "scripts" / VALIDATOR.name))
    args = [
        "--self-smoke",
        "--schema-dir",
        str(SCHEMA_DIR),
        "--registry",
        str(REGISTRY),
        "--repo",
        PRODUCER_REPO,
    ]
    assert mod.main(args) == 0
    assert "schema-only self-smoke" in capsys.readouterr().out

    bundled = tmp_path / "tests" / "fixtures" / "backplane"
    bundled.mkdir(parents=True)
    for path in FIXTURES.glob("*.json"):
        if path.name != omitted:
            (bundled / path.name).write_bytes(path.read_bytes())
    strict = [*args, "--require-bundled-fixtures"]
    assert mod.main(strict) == 1
    assert f"FAIL missing bundled fixtures: {omitted}" in capsys.readouterr().out

    (bundled / omitted).write_bytes((FIXTURES / omitted).read_bytes())
    assert mod.main(strict) == 0
    assert "PASS fixture unsafe_prompt_inline.json:" in capsys.readouterr().out


def test_self_smoke_fails_on_an_empty_schema_dir(tmp_path, capsys) -> None:
    """An empty schema dir must fail loudly, not report a vacuous pass."""
    mod = _import_validator()
    empty = tmp_path / "schemas"
    empty.mkdir()
    rc = mod._self_smoke(empty, REGISTRY)
    assert rc == 1
    assert "no *.schema.json files found" in capsys.readouterr().out


def test_self_smoke_fails_when_a_registered_schema_is_missing(tmp_path, capsys) -> None:
    mod = _import_validator()
    schema_dir = tmp_path / "schemas"
    schema_dir.mkdir()
    (schema_dir / "run-contract-v1.schema.json").write_text(
        (SCHEMA_DIR / "run-contract-v1.schema.json").read_text()
    )
    assert mod._self_smoke(schema_dir, REGISTRY) == 1
    assert "missing registered schemas" in capsys.readouterr().out


def test_self_smoke_rejects_draft2020_invalid_schema_in_schema_dir(tmp_path) -> None:
    """JSON-valid but Draft-2020-12-invalid schemas must fail via glob
    discovery."""
    mod = _import_validator()
    schema_dir = tmp_path / "schemas"
    schema_dir.mkdir()
    for src in SCHEMA_DIR.glob("*.schema.json"):
        (schema_dir / src.name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    bad_name = "zzz-invalid-meta.schema.json"
    bad_schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "integer",
        "exclusiveMinimum": "not-a-number",
    }
    (schema_dir / bad_name).write_text(json.dumps(bad_schema), encoding="utf-8")
    discovered = sorted(path.name for path in schema_dir.glob("*.schema.json"))
    assert bad_name in discovered

    with pytest.raises(SchemaError):
        Draft202012Validator.check_schema(bad_schema)

    with pytest.raises(SchemaError):
        mod._self_smoke(schema_dir, REGISTRY)


def _valid_capability_bundle(**overrides):
    bundle = {
        "schema_version": "capability-bundle/v1",
        "capability_id": "keepalive/test-bundle",
        "version": "1.0.0",
        "content_hash": "sha256:" + ("a" * 64),
        "selector": {"repo": "stranske/Workflows", "agent": "codex"},
        "owner": "stranske/Workflows",
        "fragments": {
            "task": "Exercise the declared gate before claiming parity.",
            "acceptance": "Report the gate ID and the offline assertion.",
        },
        "gates": ["frontend_verify@1"],
        "rollback": "Remove the bundle from the registry and rerun keepalive.",
        **overrides,
    }
    return bundle


def test_capability_bundle_is_a_schema_validated_ingest_token() -> None:
    """Capability-bundle/v1 has a schema on disk and is enforced for
    consumers."""
    mod = _import_validator()
    assert mod.INGEST_SCHEMA_FILES["capability-bundle/v1"] == "capability-bundle-v1.schema.json"
    assert (SCHEMA_DIR / "capability-bundle-v1.schema.json").is_file()
    for token, filename in mod.INGEST_SCHEMA_FILES.items():
        assert (SCHEMA_DIR / filename).is_file(), token

    registry = {
        "participants": [
            {
                "repo": "stranske/Capability-Consumer",
                "role": "consumer",
                "status": "conformant",
                "ingests": ["capability-bundle/v1"],
            }
        ]
    }
    report = mod.validate_envelope(
        envelope=_valid_capability_bundle(),
        schema_dir=SCHEMA_DIR,
        registry=registry,
        repo="stranske/Capability-Consumer",
        manifest=None,
    )
    assert report.conformant
    assert report.role == "consumer"

    report_bad = mod.validate_envelope(
        envelope=_valid_capability_bundle(gates=[]),
        schema_dir=SCHEMA_DIR,
        registry=registry,
        repo="stranske/Capability-Consumer",
        manifest=None,
    )
    assert not report_bad.conformant
    assert any("capability-bundle/v1" in v.message for v in report_bad.violations)


def _validate_mosaic_consumer(record: dict):
    return _import_validator().validate_envelope(
        envelope=record,
        schema_dir=SCHEMA_DIR,
        registry={
            "participants": [
                {
                    "repo": "stranske/Mosaic-Consumer",
                    "role": "consumer",
                    "status": "conformant",
                    "ingests": ["mosaic-core/v1"],
                }
            ]
        },
        repo="stranske/Mosaic-Consumer",
        manifest=None,
    )


@pytest.mark.parametrize("kind", ["fact", "discrepancy", "thesis_claim", "thesis_check"])
def test_mosaic_consumer_validates_fixture(kind: str) -> None:
    record = json.loads((FIXTURES / f"valid_mosaic_{kind}.json").read_text())
    report = _validate_mosaic_consumer(record)
    assert report.conformant, [v.message for v in report.violations]
    assert report.role == "consumer"
    assert not report.skipped


def test_mosaic_consumer_rejects_malformed_fact() -> None:
    record = json.loads((FIXTURES / "valid_mosaic_fact.json").read_text())
    record["fact_key"] = ""
    report = _validate_mosaic_consumer(record)
    assert not report.conformant
    assert any("ingested-as-mosaic-core/v1" in v.message for v in report.violations)


def test_mosaic_consumer_validates_unit_and_statements() -> None:
    """Test that mosaic consumer validates unit and statements fields."""
    # Both new fixtures are conformant
    fact_with_unit = json.loads((FIXTURES / "valid_mosaic_fact_with_unit.json").read_text())
    report = _validate_mosaic_consumer(fact_with_unit)
    assert report.conformant, [v.message for v in report.violations]
    assert report.role == "consumer"
    assert not report.skipped

    discrepancy_with_statements = json.loads(
        (FIXTURES / "valid_mosaic_discrepancy_with_statements.json").read_text()
    )
    report = _validate_mosaic_consumer(discrepancy_with_statements)
    assert report.conformant, [v.message for v in report.violations]
    assert report.role == "consumer"
    assert not report.skipped

    # Invalid fact: empty unit string should not be conformant
    fact_empty_unit = json.loads((FIXTURES / "valid_mosaic_fact_with_unit.json").read_text())
    fact_empty_unit["unit"] = ""
    report = _validate_mosaic_consumer(fact_empty_unit)
    assert not report.conformant
    assert any("ingested-as-mosaic-core/v1" in v.message for v in report.violations)


@pytest.mark.parametrize("as_of", ["2026-02-30", "2026-99-99"])
def test_mosaic_consumer_rejects_impossible_statement_date(as_of: str) -> None:
    record = json.loads((FIXTURES / "valid_mosaic_discrepancy_with_statements.json").read_text())
    record["statements"][0]["as_of"] = as_of
    report = _validate_mosaic_consumer(record)
    assert not report.conformant
    assert any(v.message == "ingested-as-mosaic-core/v1: (oneOf)" for v in report.violations)
    assert not any(as_of in v.message for v in report.violations)


@pytest.mark.parametrize("checked_at", ["yesterday", "2026-02-30T12:00:00Z", "2026-09-19T12:00:00"])
def test_mosaic_consumer_rejects_invalid_timestamp(checked_at: str) -> None:
    record = json.loads((FIXTURES / "valid_mosaic_thesis_check.json").read_text())
    record["checked_at"] = checked_at
    report = _validate_mosaic_consumer(record)
    assert not report.conformant
    assert any("ingested-as-mosaic-core/v1" in v.message for v in report.violations)


def test_output_substrate_is_a_schema_validated_ingest_token() -> None:
    """Output-substrate/v1 has a schema on disk and is enforced for
    consumers."""
    mod = _import_validator()
    assert mod.INGEST_SCHEMA_FILES["output-substrate/v1"] == "output-substrate-v1.schema.json"
    assert (SCHEMA_DIR / "output-substrate-v1.schema.json").is_file()

    registry = {
        "participants": [
            {
                "repo": "stranske/Output-Substrate-Consumer",
                "role": "consumer",
                "status": "conformant",
                "ingests": ["output-substrate/v1"],
            }
        ]
    }
    report = mod.validate_envelope(
        envelope=json.loads((FIXTURES / "valid_output_substrate.json").read_text()),
        schema_dir=SCHEMA_DIR,
        registry=registry,
        repo="stranske/Output-Substrate-Consumer",
        manifest=None,
    )
    assert report.conformant
    assert report.role == "consumer"


@pytest.mark.parametrize(
    ("schema_name", "fixture_name", "field"),
    [
        ("output-substrate-v1.schema.json", "valid_output_substrate.json", "manifest_ref"),
        ("run-contract-v1.schema.json", "valid_run.json", "outputs"),
    ],
)
@pytest.mark.parametrize(
    "manifest_ref",
    ["artifact:manifest.json", "manifests/run.json", "./manifest.json", "manifests/run:2026.json"],
)
def test_manifest_ref_accepts_canonical_safe_forms(
    schema_name: str, fixture_name: str, field: str, manifest_ref: str
) -> None:
    schema = json.loads((SCHEMA_DIR / schema_name).read_text())
    document = json.loads((FIXTURES / fixture_name).read_text())
    if field == "outputs":
        document[field]["manifest_ref"] = manifest_ref
    else:
        document[field] = manifest_ref
    assert not list(Draft202012Validator(schema).iter_errors(document))


@pytest.mark.parametrize(
    ("schema_name", "fixture_name", "field"),
    [
        ("output-substrate-v1.schema.json", "valid_output_substrate.json", "manifest_ref"),
        ("run-contract-v1.schema.json", "valid_run.json", "outputs"),
    ],
)
@pytest.mark.parametrize(
    "manifest_ref",
    [
        "../../other-run/manifest.json",
        "/tmp/manifest.json",
        "C:/manifest.json",
        "C:\\manifest.json",
        "\\\\server\\share\\manifest.json",
        "https://x/manifest.json",
        "foo//manifest.json",
        "run:2026.json",
        "foo/../manifest.json",
    ],
)
def test_manifest_ref_rejects_escaping_or_nonlocal_forms(
    schema_name: str, fixture_name: str, field: str, manifest_ref: str
) -> None:
    schema = json.loads((SCHEMA_DIR / schema_name).read_text())
    document = json.loads((FIXTURES / fixture_name).read_text())
    if field == "outputs":
        document[field]["manifest_ref"] = manifest_ref
    else:
        document[field] = manifest_ref
    assert list(Draft202012Validator(schema).iter_errors(document))


def _validate_output_substrate_consumer(record: dict):
    return _import_validator().validate_envelope(
        envelope=record,
        schema_dir=SCHEMA_DIR,
        registry={
            "participants": [
                {
                    "repo": "stranske/Output-Substrate-Consumer",
                    "role": "consumer",
                    "status": "conformant",
                    "ingests": ["output-substrate/v1"],
                }
            ]
        },
        repo="stranske/Output-Substrate-Consumer",
        manifest=None,
    )


def test_output_substrate_consumer_validates_fixture() -> None:
    record = json.loads((FIXTURES / "valid_output_substrate.json").read_text())
    report = _validate_output_substrate_consumer(record)
    assert report.conformant, [v.message for v in report.violations]
    assert report.role == "consumer"
    assert not report.skipped


def test_output_substrate_consumer_rejects_missing_renderer_profile() -> None:
    record = json.loads((FIXTURES / "valid_output_substrate.json").read_text())
    del record["renderer_profile"]
    report = _validate_output_substrate_consumer(record)
    assert not report.conformant
    assert any("ingested-as-output-substrate/v1" in v.message for v in report.violations)


def _validate_mirror_consumer(catalog: dict):
    return _import_validator().validate_envelope(
        envelope=catalog,
        schema_dir=SCHEMA_DIR,
        registry={
            "participants": [
                {
                    "repo": "stranske/Mirror-Consumer",
                    "role": "consumer",
                    "status": "conformant",
                    "ingests": ["document-mirror/v1"],
                }
            ]
        },
        repo="stranske/Mirror-Consumer",
        manifest=None,
    )


def test_document_mirror_consumer_validates_fixture() -> None:
    catalog = json.loads((FIXTURES / "valid_document_mirror.json").read_text())
    report = _validate_mirror_consumer(catalog)
    assert report.conformant, [v.message for v in report.violations]
    assert report.role == "consumer"
    assert not report.skipped


def test_document_mirror_consumer_rejects_invalid_urls_and_created_at() -> None:
    catalog = json.loads((FIXTURES / "invalid_document_mirror_bad_urls.json").read_text())
    report = _validate_mirror_consumer(catalog)
    assert not report.conformant
    assert any("ingested-as-document-mirror/v1" in v.message for v in report.violations)


def test_document_mirror_standalone_validator_rejects_non_https_resolvers(tmp_path) -> None:
    catalog = json.loads((FIXTURES / "valid_document_mirror.json").read_text())
    catalog["blobs"][0]["source_refs"][1]["url"] = "https:///path"
    catalog["blobs"][1]["source_refs"][1]["web_url"] = "https://?q=x"
    path = tmp_path / "mirror.json"
    path.write_text(json.dumps(catalog))

    mod = _import_validator()
    report = mod.validate_mirror_manifests(paths=[path], schema_dir=SCHEMA_DIR)
    assert not report.conformant
    assert len(report.violations) >= 2


def test_document_identity_cross_checks_reject_conflicting_or_noncanonical_values() -> None:
    """Schema-valid document refs still need these cross-field identity
    guards."""
    mod = _import_validator()
    report = mod.Report(repo="identity")
    mod._check_document_page(
        {
            "document_ref": {
                "sha256": "a" * 64,
                "supersedes": "a" * 64,
                "page": 1,
                "doc_key": "archive/photo/not-a-date",
            },
            "locator": {"page": 2},
        },
        report,
        "evidence:/",
    )
    assert [violation.path for violation in report.violations] == [
        "evidence:/document_ref/supersedes",
        "evidence:/document_ref/page",
        "evidence:/document_ref/doc_key",
    ]
    assert not report.conformant


def test_identity_map_validator_enforces_contract(tmp_path: Path, capsys) -> None:
    mod = _import_validator()

    def _entry(
        canonical_id: str,
        *,
        aliases: list[str] | None = None,
        resolved: bool | None = None,
        registry_ids: dict | None = None,
    ) -> dict:
        row: dict = {
            "canonical_id": canonical_id,
            "aliases": aliases or ["alias"],
            "native_keys": {},
            "confidence": 1.0,
        }
        if resolved is not None:
            row["resolved"] = resolved
        if registry_ids is not None:
            row["registry_ids"] = registry_ids
        return row

    def _valid_payload() -> dict:
        return {
            "schema_version": "identity-map/v1",
            "entity_type": "manager",
            "publisher": "stranske/Manager-Database",
            "published_at": "2024-06-30T12:00:00Z",
            "entries": [
                _entry(
                    "manager:cik_0001067983",
                    registry_ids={"cik": "0001067983"},
                ),
                _entry(
                    "manager:crd_105958",
                    registry_ids={"crd": "105958"},
                ),
                _entry(
                    "manager:unresolved_summit_arc_advisors",
                    resolved=False,
                ),
            ],
        }

    def _write(name: str, payload: object) -> Path:
        path = tmp_path / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    valid_path = _write("valid_identity_map.json", _valid_payload())
    report = mod.validate_identity_maps(paths=[valid_path], schema_dir=SCHEMA_DIR)
    assert report.conformant, [v.message for v in report.violations]
    assert mod.main(["--identity-map", str(valid_path), "--schema-dir", str(SCHEMA_DIR)]) == 0

    wrong_type = _valid_payload()
    wrong_type["entries"][0]["canonical_id"] = "fund:summit_arc"
    assert mod.main(["--identity-map", str(_write("wrong_type.json", wrong_type))]) == 1

    duplicate = _valid_payload()
    duplicate["entries"][1]["canonical_id"] = duplicate["entries"][0]["canonical_id"]
    assert mod.main(["--identity-map", str(_write("duplicate.json", duplicate))]) == 1

    resolved_on_cik = _valid_payload()
    resolved_on_cik["entries"][0]["resolved"] = False
    assert mod.main(["--identity-map", str(_write("resolved_cik.json", resolved_on_cik))]) == 1

    bad_cik = _valid_payload()
    bad_cik["entries"][0]["registry_ids"] = {"cik": "0009999999"}
    assert mod.main(["--identity-map", str(_write("bad_cik.json", bad_cik))]) == 1

    empty_aliases = _valid_payload()
    empty_aliases["entries"][0]["aliases"] = []
    assert mod.main(["--identity-map", str(_write("empty_aliases.json", empty_aliases))]) == 1

    bad_confidence = _valid_payload()
    bad_confidence["entries"][0]["confidence"] = 1.5
    assert mod.main(["--identity-map", str(_write("bad_confidence.json", bad_confidence))]) == 1

    bare_array_path = _write("bare_array.json", [])
    bare_report = mod.validate_identity_maps(paths=[bare_array_path], schema_dir=SCHEMA_DIR)
    assert not bare_report.conformant
    assert any("identity-map/v1" in v.message for v in bare_report.violations)
    assert mod.main(["--identity-map", str(bare_array_path)]) == 1
    assert "identity-map/v1" in capsys.readouterr().err

    space_id = _valid_payload()
    space_id["entries"][0]["canonical_id"] = "manager:summit arc"
    assert mod.main(["--identity-map", str(_write("space_id.json", space_id))]) == 1


def test_identity_map_validator_accepts_map_without_resolved(tmp_path: Path) -> None:
    mod = _import_validator()
    payload = {
        "schema_version": "identity-map/v1",
        "entity_type": "manager",
        "publisher": "stranske/Pension-Data",
        "published_at": "2024-06-30T12:00:00Z",
        "entries": [
            {
                "canonical_id": "manager:unresolved_summit_arc_advisors",
                "aliases": ["Summit Arc Advisors LLC"],
                "native_keys": {"name": "Summit Arc Advisors LLC"},
                "confidence": 0.9,
            }
        ],
    }
    path = tmp_path / "pension_style_map.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert mod.main(["--identity-map", str(path), "--schema-dir", str(SCHEMA_DIR)]) == 0


@pytest.mark.parametrize(
    ("publisher", "confidence", "entry_overrides", "error_fields"),
    [
        pytest.param("stranske/Inv-Man-Intake", 0.9, {}, (), id="intake-fallback"),
        pytest.param(
            "stranske/Inv-Man-Intake",
            0.9,
            {"canonical_id": "manager:cik_0001067983"},
            ("canonical_id",),
            id="cik-key-without-registry-id",
        ),
        pytest.param(
            "stranske/Inv-Man-Intake",
            0.9,
            {"canonical_id": "manager:crd_105958"},
            ("canonical_id",),
            id="crd-key-without-registry-id",
        ),
        pytest.param(
            "stranske/Inv-Man-Intake",
            0.9,
            {"canonical_id": "manager:crd_advisors"},
            (),
            id="name-starting-with-crd",
        ),
        pytest.param(
            "stranske/Inv-Man-Intake",
            0.9,
            {"registry_ids": {"sec_file_number": "801-12345", "lei": "5493001KJTIIGC8Y1R12"}},
            (),
            id="registry-ids-without-cik-or-crd",
        ),
        pytest.param("stranske/Inv-Man-Intake", 0, {}, (), id="zero-confidence"),
        pytest.param(
            "stranske/Inv-Man-Intake", 0.9999999999999999, {}, (), id="just-below-full-confidence"
        ),
        pytest.param("stranske/Inv-Man-Intake", 1.0, {}, ("canonical_id",), id="full-confidence"),
        pytest.param("stranske/Pension-Data", 0.9, {}, ("canonical_id",), id="other-publisher"),
        pytest.param("example/Inv-Man-Intake", 0.9, {}, ("canonical_id",), id="intake-fork"),
        pytest.param(
            "stranske/Inv-Man-Intake", "0.9", {}, ("confidence", "canonical_id"), id="non-numeric"
        ),
        pytest.param(
            "stranske/Inv-Man-Intake", False, {}, ("confidence", "canonical_id"), id="boolean"
        ),
        pytest.param(
            "stranske/Inv-Man-Intake", -0.1, {}, ("confidence", "canonical_id"), id="negative"
        ),
        pytest.param("stranske/Inv-Man-Intake", float("nan"), {}, ("canonical_id",), id="nan"),
        pytest.param(
            "stranske/Inv-Man-Intake",
            10**400,
            {},
            ("confidence", "canonical_id"),
            id="oversized-integer",
        ),
        pytest.param(
            "stranske/Inv-Man-Intake", 0.9, {"resolved": False}, ("resolved",), id="resolved-flag"
        ),
        pytest.param(
            "stranske/Inv-Man-Intake",
            0.9,
            {"registry_ids": {"cik": "0001067983"}},
            ("canonical_id",),
            id="cik-takes-precedence",
        ),
        pytest.param(
            "stranske/Inv-Man-Intake",
            0.9,
            {"registry_ids": {"crd": "105958"}},
            ("canonical_id",),
            id="crd-takes-precedence",
        ),
    ],
)
def test_identity_map_intake_name_anchored_manager(
    tmp_path: Path,
    publisher: str,
    confidence: object,
    entry_overrides: dict[str, object],
    error_fields: tuple[str, ...],
) -> None:
    mod = _import_validator()
    path = tmp_path / "identity_map.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": "identity-map/v1",
                "entity_type": "manager",
                "publisher": publisher,
                "published_at": "2024-06-30T12:00:00Z",
                "entries": [
                    {
                        "canonical_id": "manager:summit_arc_advisors",
                        "aliases": ["Summit Arc Advisors LLC"],
                        "native_keys": {"name": "Summit Arc Advisors LLC"},
                        "confidence": confidence,
                        **entry_overrides,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    report = mod.validate_identity_maps(paths=[path], schema_dir=SCHEMA_DIR)

    expected_paths = {f"{path}:/entries/0/{field}" for field in error_fields}
    assert {v.path for v in report.violations} == expected_paths
    assert report.conformant == (not expected_paths)


def test_identity_map_intake_fallback_checks_confidence_per_entry(tmp_path: Path) -> None:
    path = tmp_path / "identity_map.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": "identity-map/v1",
                "entity_type": "manager",
                "publisher": "stranske/Inv-Man-Intake",
                "published_at": "2024-06-30T12:00:00Z",
                "entries": [
                    {
                        "canonical_id": "manager:summit_arc_advisors",
                        "aliases": ["Summit Arc Advisors LLC"],
                        "native_keys": {},
                        "confidence": 0.9,
                    },
                    {
                        "canonical_id": "manager:cedar_ridge_advisors",
                        "aliases": ["Cedar Ridge Advisors LLC"],
                        "native_keys": {},
                        "confidence": 1.0,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    report = _import_validator().validate_identity_maps(paths=[path], schema_dir=SCHEMA_DIR)

    assert not report.conformant
    assert [violation.path for violation in report.violations] == [
        f"{path}:/entries/1/canonical_id"
    ]


def test_standalone_validators_and_evidence_paths_fail_closed_on_unreadable_inputs(
    tmp_path: Path,
) -> None:
    """Unreadable artifacts and escaping paths are violations, never skipped
    inputs."""
    mod = _import_validator()
    missing = tmp_path / "missing.json"
    evidence = mod.validate_evidence_objects(paths=[missing], schema_dir=SCHEMA_DIR)
    tracked = mod.validate_tracked_variables(paths=[missing], schema_dir=SCHEMA_DIR)
    assert not evidence.conformant
    assert not tracked.conformant
    assert "cannot load evidence object" in evidence.violations[0].message
    assert "cannot load tracked variable" in tracked.violations[0].message

    report = mod.Report(repo="evidence-path")
    assert mod._safe_evidence_path(tmp_path, {"path": "../outside.json"}, report, 0) is None
    assert mod._safe_evidence_path(tmp_path, {"path": "windows\\path.json"}, report, 1) is None
    assert mod._safe_evidence_path(tmp_path, {"path": "missing.json"}, report, 2) is None
    assert [violation.path for violation in report.violations] == [
        "manifest.artifacts[0].path",
        "manifest.artifacts[1].path",
        "manifest.artifacts[2].path",
    ]
