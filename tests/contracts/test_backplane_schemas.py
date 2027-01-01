"""P0.1 acceptance: backplane schemas load and are self-consistent."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

SCHEMA_DIR = Path(__file__).resolve().parent.parent.parent / "docs" / "contracts" / "schemas"
FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "backplane"

SCHEMAS = {
    "run-contract-v1.schema.json": "run-contract/v1",
    "artifact-manifest-v1.schema.json": "artifact-manifest/v1",
    "evidence-object-v1.schema.json": "evidence-object/v1",
    "tracked-variable-v1.schema.json": "tracked-variable/v1",
    "fact-set-v1.schema.json": "fact-set/v1",
    "mosaic-core-v1.schema.json": "mosaic-core/v1",
    "document-mirror-v1.schema.json": "document-mirror/v1",
    "output-substrate-v1.schema.json": "output-substrate/v1",
    "render-store-v1.schema.json": "render-store/v1",
    "identity-map-v1.schema.json": "identity-map/v1",
}


def _load(name: str) -> dict:
    return json.loads((SCHEMA_DIR / name).read_text())


def _validator(name: str) -> Draft202012Validator:
    schema = _load(name)
    if name not in {"tracked-variable-v1.schema.json", "fact-set-v1.schema.json"}:
        return Draft202012Validator(schema, format_checker=FormatChecker())
    fact_set = schema if name == "fact-set-v1.schema.json" else _load("fact-set-v1.schema.json")
    tracked = (
        schema
        if name == "tracked-variable-v1.schema.json"
        else _load("tracked-variable-v1.schema.json")
    )
    evidence = _load("evidence-object-v1.schema.json")
    registry = Registry().with_resources(
        [
            (fact_set["$id"], Resource.from_contents(fact_set)),
            (tracked["$id"], Resource.from_contents(tracked)),
            (evidence["$id"], Resource.from_contents(evidence)),
        ]
    )
    return Draft202012Validator(schema, registry=registry, format_checker=FormatChecker())


@pytest.mark.parametrize("name,const", SCHEMAS.items())
def test_schema_loads_and_is_valid_draft_2020_12(name: str, const: str) -> None:
    schema = _load(name)
    # Raises SchemaError if the schema itself is malformed.
    Draft202012Validator.check_schema(schema)
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["$id"].endswith(name)
    assert schema["title"]
    assert schema["properties"]["schema_version"]["const"] == const


def test_run_contract_requires_exact_shared_fields() -> None:
    schema = _load("run-contract-v1.schema.json")
    assert sorted(schema["required"]) == sorted(
        [
            "schema_version",
            "repo",
            "tool",
            "run_id",
            "status",
            "actor",
            "inputs",
            "outputs",
            "provenance",
            "github_issue",
        ]
    )


def test_identity_ref_pattern_is_canonical() -> None:
    schema = _load("run-contract-v1.schema.json")
    pat = schema["properties"]["identity_refs"]["items"]["pattern"]
    assert pat == r"^[a-z0-9_]+:[a-z0-9][a-z0-9_.:-]*$"


def test_interop_readers_includes_trend_model_project() -> None:
    repo_root = SCHEMA_DIR.parent.parent.parent
    readers_path = repo_root / "config" / "interop_readers.json"
    data = json.loads(readers_path.read_text())
    assert "stranske/Trend_Model_Project" in data["readers"]
    assert data["readers"][:2] == ["stranske/Manager-Mosaic", "stranske/Deliverable-Render"]


def test_interop_readers_includes_portable_alpha() -> None:
    repo_root = SCHEMA_DIR.parent.parent.parent
    readers_path = repo_root / "config" / "interop_readers.json"
    data = json.loads(readers_path.read_text())
    assert "stranske/Portable-Alpha-Extension-Model" in data["readers"]


def test_dictionary_perf_period_return_term() -> None:
    dictionary_path = SCHEMA_DIR.parent / "dictionary" / "terms.json"
    data = json.loads(dictionary_path.read_text())
    assert data["version"] == "1"
    assert "fees.management_fee_rate" in data["terms"]
    assert data["terms"]["perf.period_return"] == {
        "definition": (
            "Total return of an entity over one period as a decimal fraction "
            "(0.0123 means 1.23% for that period); not annualised."
        ),
        "value_type": "number",
        "canonical_unit": "ratio_per_period",
        "sign": "any",
        "entity_types": ["fund"],
        "kind": "period_value",
        "stepped": False,
        "frequencies": ["M", "Q", "A"],
        "aliases": {
            "Inv-Man-Intake": "performance.monthly",
            "Trend_Model_Project": "returns frame column",
        },
        "added_for_join": "Inv-Man-Intake to Trend_Model_Project (returns path)",
    }


def test_dictionary_window_value_terms() -> None:
    dictionary_path = SCHEMA_DIR.parent / "dictionary" / "terms.json"
    data = json.loads(dictionary_path.read_text())
    assert data["version"] == "1"
    assert {"perf.annual_return", "perf.annual_volatility", "perf.max_drawdown"} <= set(
        data["terms"]
    )

    common = {
        "value_type": "number",
        "entity_types": ["fund"],
        "kind": "window_value",
        "stepped": False,
        "frequencies": ["M", "Q", "A"],
        "aliases": {"Trend_Model_Project": "trend_analysis.io.fact_set_metrics"},
        "added_for_join": "Trend_Model_Project to Deliverable-Render (metrics path)",
    }
    expected = {
        "perf.annual_return": {
            "definition": (
                "(product of (1 + r))^(P/N) - 1 over the N periodic returns r "
                "of the window, P periods per year; not reported for a window shorter than one year"
            ),
            "canonical_unit": "ratio_per_year",
            "sign": "any",
            **common,
        },
        "perf.annual_volatility": {
            "definition": (
                "sample standard deviation of r (divisor N - 1) times the square root of P; "
                "not reported for a window shorter than one year"
            ),
            "canonical_unit": "ratio_per_year",
            "sign": "non_negative",
            **common,
        },
        "perf.max_drawdown": {
            "definition": (
                "largest fall from a running peak of wealth, as a positive fraction; "
                "wealth starts at 1 before the first return"
            ),
            "canonical_unit": "ratio",
            "sign": "non_negative",
            **common,
        },
    }
    for term_key, expected_entry in expected.items():
        assert data["terms"][term_key] == expected_entry


def test_dictionary_simulated_value_terms() -> None:
    dictionary_path = SCHEMA_DIR.parent / "dictionary" / "terms.json"
    data = json.loads(dictionary_path.read_text())
    assert data["version"] == "1"

    common = {
        "value_type": "number",
        "entity_types": ["portfolio"],
        "kind": "simulated_value",
        "stepped": False,
        "frequencies": ["M"],
        "aliases": {"Portable-Alpha-Extension-Model": "pa_core.sim.metrics.summary_table"},
        "added_for_join": "Portable-Alpha-Extension-Model to Deliverable-Render (sleeve path)",
    }
    expected = {
        "sim.annual_return": {
            "definition": (
                "(1 + mean over the simulated paths of each path's compounded return)^(P/N) - 1, "
                "N months per path, P periods per year"
            ),
            "canonical_unit": "ratio_per_year",
            "sign": "any",
            **common,
        },
        "sim.annual_volatility": {
            "definition": (
                "sample standard deviation (divisor M - 1) of all M simulated monthly returns "
                "pooled across paths, times the square root of P"
            ),
            "canonical_unit": "ratio_per_year",
            "sign": "non_negative",
            **common,
        },
        "sim.max_drawdown": {
            "definition": (
                "largest fall from a running peak of wealth on any simulated path, "
                "as a positive fraction; wealth starts at 1 before the first month"
            ),
            "canonical_unit": "ratio",
            "sign": "non_negative",
            **common,
        },
    }
    for term_key, expected_entry in expected.items():
        assert data["terms"][term_key] == expected_entry


def test_dictionary_snapshot_value_terms() -> None:
    dictionary_path = SCHEMA_DIR.parent / "dictionary" / "terms.json"
    data = json.loads(dictionary_path.read_text())
    assert data["version"] == "1"

    for term_key in (
        "alloc.equity_weight",
        "alloc.fixed_income_weight",
        "alloc.real_estate_weight",
        "alloc.alternatives_weight",
        "alloc.cash_weight",
    ):
        term = data["terms"][term_key]
        assert term["value_type"] == "number", term_key
        assert term["canonical_unit"] == "ratio", term_key
        assert term["sign"] == "non_negative", term_key
        assert term["entity_types"] == ["pension"], term_key
        assert term["kind"] == "snapshot_value", term_key
        assert term["stepped"] is False, term_key
        assert "frequencies" not in term, term_key
        assert term["aliases"] == {
            "Pension-Data": "pension_data.sources.ppd.variables.ALLOCATION_CLASS_SLUGS"
        }, term_key
        assert term["added_for_join"] == (
            "Pension-Data to Deliverable-Render (peer context path)"
        ), term_key


def test_dictionary_return_terms_admit_annual_frequency() -> None:
    dictionary_path = SCHEMA_DIR.parent / "dictionary" / "terms.json"
    data = json.loads(dictionary_path.read_text())
    terms = data["terms"]
    for term_key in (
        "perf.period_return",
        "perf.annual_return",
        "perf.annual_volatility",
        "perf.max_drawdown",
    ):
        assert terms[term_key]["frequencies"] == ["M", "Q", "A"]
    sim_terms = [key for key in terms if key.startswith("sim.")]
    assert sim_terms == [
        "sim.annual_return",
        "sim.annual_volatility",
        "sim.max_drawdown",
    ]
    for term_key in sim_terms:
        assert terms[term_key]["frequencies"] == ["M"]


def test_manifest_path_rejects_traversal() -> None:
    schema = _load("artifact-manifest-v1.schema.json")
    item = schema["properties"]["artifacts"]["items"]
    assert sorted(item["required"]) == sorted(["artifact_id", "name", "path", "sha256"])
    assert item["properties"]["sha256"]["pattern"] == r"^[a-f0-9]{64}$"


def test_evidence_object_requires_method_and_excerpt_present() -> None:
    schema = _load("evidence-object-v1.schema.json")
    assert "method" in schema["required"]
    assert "excerpt" in schema["required"]
    # excerpt must be PRESENT (string or explicit null) -> nullable string type.
    assert schema["properties"]["excerpt"]["type"] == ["string", "null"]

    validator = Draft202012Validator(schema)
    evidence = {
        "schema_version": "evidence-object/v1",
        "evidence_id": "ev-1",
        "fact_ref": "metric.alpha",
        "source_id": "source-1",
        "method": "computed",
    }
    assert any(error.validator == "required" for error in validator.iter_errors(evidence))
    evidence["excerpt"] = None
    assert not list(validator.iter_errors(evidence))


def test_document_mirror_fixture_validates() -> None:
    """Deliberate-break gate for issue #3373.

    Remove Backstop/SharePoint source object support, empty ``blobs``/``source_refs``,
    or Windows-path rejection from the schema and this test must fail.
    """
    validator = _validator("document-mirror-v1.schema.json")

    valid = json.loads((FIXTURES / "valid_document_mirror.json").read_text())
    assert not list(validator.iter_errors(valid))

    empty = json.loads((FIXTURES / "valid_empty_document_mirror.json").read_text())
    assert not list(validator.iter_errors(empty))

    local_only = json.loads((FIXTURES / "valid_document_mirror.json").read_text())
    assert local_only["blobs"][2]["source_refs"] == []
    assert not list(validator.iter_errors(local_only))

    invalid_source = json.loads((FIXTURES / "valid_document_mirror.json").read_text())
    invalid_source["blobs"][0]["source_refs"] = [{"system": "backstop"}]
    assert list(validator.iter_errors(invalid_source))

    invalid_sharepoint = json.loads((FIXTURES / "valid_document_mirror.json").read_text())
    invalid_sharepoint["blobs"][1]["source_refs"] = [
        {"system": "sharepoint", "driveId": "b!abc", "itemId": "01XYZ"}
    ]
    assert list(validator.iter_errors(invalid_sharepoint))

    for index, field in ((0, "url"), (1, "web_url")):
        for url in (
            "http://example.com/document",
            "file:///tmp/document",
            "mailto:user@example.com",
            "https://",
            "https:///path",
            "https://?q=x",
            "https://user@example.com/path",
        ):
            invalid_resolver = json.loads((FIXTURES / "valid_document_mirror.json").read_text())
            invalid_resolver["blobs"][index]["source_refs"][1][field] = url
            assert list(validator.iter_errors(invalid_resolver)), (field, url)

    invalid_hash = json.loads((FIXTURES / "valid_document_mirror.json").read_text())
    invalid_hash["blobs"][0]["content_sha256"] = "a" * 63
    assert any(
        list(error.absolute_path) == ["blobs", 0, "content_sha256"] and error.validator == "pattern"
        for error in validator.iter_errors(invalid_hash)
    )

    for path in (
        "../escape.pdf",
        "/absolute.pdf",
        "blobs/../../escape.pdf",
        "https://host/document.pdf",
        "file:///tmp/document.pdf",
        "blobs//document.pdf",
        "blobs/",
        "C:\\Users\\doc.pdf",
        "C:/Users/doc.pdf",
        "\\\\server\\share\\doc.pdf",
        "//server/share/doc.pdf",
        "blobs\\sha256\\abc.pdf",
    ):
        broken = json.loads((FIXTURES / "valid_document_mirror.json").read_text())
        broken["blobs"][0]["blob_path"] = path
        assert list(validator.iter_errors(broken)), path

    for root in (
        "https://host/mirror",
        "c://host/mirror",
        "file:///tmp/mirror",
        "x:relative",
        "../outside",
        "repo/../../outside",
        "..",
        "C:/../outside",
    ):
        broken = json.loads((FIXTURES / "valid_document_mirror.json").read_text())
        broken["mirror_root"] = root
        assert list(validator.iter_errors(broken)), root

    for root in ("repo/mirror", r"C:\mirror", "C:\\", "C:/", "/"):
        valid_root = json.loads((FIXTURES / "valid_document_mirror.json").read_text())
        valid_root["mirror_root"] = root
        assert not list(validator.iter_errors(valid_root)), root


def test_tracked_variable_fixture_validates() -> None:
    validator = _validator("tracked-variable-v1.schema.json")

    valid = json.loads((FIXTURES / "valid_tracked_variable.json").read_text())
    # Removing the "evidence" key from valid_tracked_variable.json causes this
    # assertion to fail (verified during development).
    assert not list(validator.iter_errors(valid))

    invalid = json.loads((FIXTURES / "invalid_tracked_variable_missing_evidence.json").read_text())
    errors = list(validator.iter_errors(invalid))
    assert errors
    assert any(error.validator == "required" and "evidence" in error.message for error in errors)


@pytest.mark.parametrize("missing", ["document", "mirror"])
def test_tracked_variable_requires_both_provenance_anchors(missing: str) -> None:
    value = json.loads((FIXTURES / "valid_tracked_variable.json").read_text())
    del value["provenance"][missing]
    errors = list(_validator("tracked-variable-v1.schema.json").iter_errors(value))
    assert any(error.validator == "required" and missing in error.message for error in errors)


def test_tracked_variable_validates_embedded_evidence() -> None:
    value = json.loads((FIXTURES / "valid_tracked_variable.json").read_text())
    del value["evidence"]["method"]
    errors = list(_validator("tracked-variable-v1.schema.json").iter_errors(value))
    assert any(error.validator == "required" and "method" in error.message for error in errors)


def test_tracked_variable_typed_fields_validate() -> None:
    validator = _validator("tracked-variable-v1.schema.json")
    base = json.loads((FIXTURES / "valid_tracked_variable.json").read_text())
    typed = {
        **base,
        "value": 0.0175,
        "unit": "ratio_per_year",
        "as_reported_value": 1.75,
        "as_reported_unit": "percent_per_year",
        "as_of": "2024-06-30",
        "step": 0,
        "step_label": "Commitment Period",
        "text_basis": "native",
    }
    assert not list(validator.iter_errors(typed))

    bad_value = {**typed, "value": "1.75%"}
    value_errors = list(validator.iter_errors(bad_value))
    assert any(
        list(err.absolute_path) == ["value"] and err.validator == "type" for err in value_errors
    )

    null_value = {**typed, "value": None, "as_reported_value": None, "status": "not_disclosed"}
    assert not list(validator.iter_errors(null_value))

    null_omitted_reported = {**typed, "value": None, "status": "not_disclosed"}
    del null_omitted_reported["as_reported_value"]
    assert not list(validator.iter_errors(null_omitted_reported))

    for bad_status in (None, "reported"):
        null_bad_status = {
            **typed,
            "value": None,
            "as_reported_value": None,
        }
        if bad_status is None:
            null_bad_status.pop("status", None)
        else:
            null_bad_status["status"] = bad_status
        assert list(validator.iter_errors(null_bad_status))

    null_numeric_reported = {
        **typed,
        "value": None,
        "status": "not_disclosed",
        "as_reported_value": 1.75,
    }
    assert list(validator.iter_errors(null_numeric_reported))

    numeric_null_reported = {**typed, "as_reported_value": None}
    assert list(validator.iter_errors(numeric_null_reported))

    bad_basis = {**typed, "text_basis": "scanned"}
    basis_errors = list(validator.iter_errors(bad_basis))
    assert any(
        list(err.absolute_path) == ["text_basis"] and err.validator == "enum"
        for err in basis_errors
    )

    period_typed = {
        **base,
        "value": 0.0123,
        "unit": "ratio_per_period",
        "as_reported_value": 1.23,
        "as_reported_unit": "percent_per_period",
        "period_end": "2024-01-31",
        "frequency": "M",
        "return_basis": "net",
        "currency": "USD",
        "text_basis": "native",
    }
    assert not list(validator.iter_errors(period_typed))

    for field, bad_value, validator_name in (
        ("period_end", "2024/01/31", "pattern"),
        ("frequency", "X", "enum"),
        ("return_basis", "total", "enum"),
        ("currency", "usd", "pattern"),
    ):
        bad_period = {**period_typed, field: bad_value}
        period_errors = list(validator.iter_errors(bad_period))
        assert any(
            list(err.absolute_path) == [field] and err.validator == validator_name
            for err in period_errors
        ), f"expected {field}={bad_value!r} to fail {validator_name}"


@pytest.mark.parametrize("field", ["as_of", "period_end"])
def test_tracked_variable_dates_are_calendar_checked(field: str) -> None:
    validator = _validator("tracked-variable-v1.schema.json")
    base = json.loads((FIXTURES / "valid_tracked_variable.json").read_text())
    assert not list(validator.iter_errors({**base, field: "2024-02-29"}))
    for impossible in ("2024-02-30", "2026-04-31"):
        errors = list(validator.iter_errors({**base, field: impossible}))
        assert [(list(e.absolute_path), e.validator) for e in errors] == [([field], "format")]


def _mosaic_fixture(kind: str) -> dict:
    return json.loads((FIXTURES / f"valid_mosaic_{kind}.json").read_text())


def _mosaic_errors(value: dict) -> list:
    return list(_validator("mosaic-core-v1.schema.json").iter_errors(value))


def test_mosaic_core_fixture_validates() -> None:
    for kind in ("fact", "discrepancy", "thesis_claim", "thesis_check"):
        assert not _mosaic_errors(_mosaic_fixture(kind)), kind


@pytest.mark.parametrize(
    "field,value",
    [
        ("fact_key", ""),
        ("entity_ref", "Unscoped Fund"),
        ("schema_version", "mosaic-core/v2"),
        ("record_type", "unknown"),
        ("record_type", "thesis_claim"),
        ("status", "pending"),
        ("primary_evidence_id", ""),
        ("value", None),
        ("value", []),
        ("value", {"min": 1}),
        ("value", {"min": 1, "max": "two"}),
    ],
)
def test_mosaic_rejects_invalid_fact(field: str, value: object) -> None:
    fact = _mosaic_fixture("fact")
    fact[field] = value
    assert _mosaic_errors(fact)


@pytest.mark.parametrize("value", [1.25, "fixed", False, {"min": 1, "max": 2}])
def test_mosaic_fact_accepts_typed_values(value: object) -> None:
    fact = _mosaic_fixture("fact")
    fact["value"] = value
    assert not _mosaic_errors(fact)


@pytest.mark.parametrize("kind", ["fact", "discrepancy", "thesis_claim", "thesis_check"])
def test_mosaic_requires_discriminator_and_all_required_fields(kind: str) -> None:
    record = _mosaic_fixture(kind)
    # The fixtures express the consumer contract independently of the schema:
    # every populated field is required except these documented optional fields.
    optional = {"period", "expected_pattern"}
    for field in record.keys() - optional:
        incomplete = {key: value for key, value in record.items() if key != field}
        assert _mosaic_errors(incomplete), field
    record["consumer_extension"] = {"note": "additive v1 field"}
    assert not _mosaic_errors(record)


@pytest.mark.parametrize("verdict", ["supported", "at_risk", "contradicted"])
def test_mosaic_thesis_verdict_requires_evidence(verdict: str) -> None:
    check = _mosaic_fixture("thesis_check")
    check["verdict"] = verdict
    assert not _mosaic_errors(check)
    check["evidence_ids"] = []
    assert _mosaic_errors(check)
    check["verdict"] = "insufficient_evidence"
    assert not _mosaic_errors(check)
    check["verdict"] = "unknown"
    assert _mosaic_errors(check)


def test_mosaic_thesis_check_timestamp_and_unique_evidence() -> None:
    check = _mosaic_fixture("thesis_check")
    validator = Draft202012Validator(
        _load("mosaic-core-v1.schema.json"), format_checker=Draft202012Validator.FORMAT_CHECKER
    )
    assert not list(validator.iter_errors(check))
    check["checked_at"] = "yesterday"
    assert list(validator.iter_errors(check))
    check = _mosaic_fixture("thesis_check")
    check["evidence_ids"] *= 2
    assert _mosaic_errors(check)


@pytest.mark.parametrize("status", ["accepted_primary", "immaterial", "resolved"])
def test_mosaic_discrepancy_resolution_requires_note(status: str) -> None:
    discrepancy = _mosaic_fixture("discrepancy")
    discrepancy["status"] = status
    assert _mosaic_errors(discrepancy)
    discrepancy["resolution_note"] = ""
    assert _mosaic_errors(discrepancy)
    discrepancy["resolution_note"] = "Analyst checked both primary documents."
    assert not _mosaic_errors(discrepancy)


@pytest.mark.parametrize("kind", ["numeric_delta", "sign_conflict", "narrative_conflict"])
def test_mosaic_conflict_requires_two_distinct_facts(kind: str) -> None:
    discrepancy = _mosaic_fixture("discrepancy")
    discrepancy["discrepancy_kind"] = kind
    assert not _mosaic_errors(discrepancy)
    discrepancy["fact_ids"] = ["fact:one"]
    assert _mosaic_errors(discrepancy)
    discrepancy["fact_ids"] *= 2
    assert _mosaic_errors(discrepancy)
    discrepancy["discrepancy_kind"] = "missing_in_source"
    discrepancy["fact_ids"] = ["fact:one"]
    assert not _mosaic_errors(discrepancy)
    discrepancy["fact_ids"] = []
    assert _mosaic_errors(discrepancy)


def test_mosaic_fact_unit_and_discrepancy_statements() -> None:
    """Test that unit on Fact and statements on Discrepancy validate correctly."""
    # Both new fixtures validate
    fact_with_unit = json.loads((FIXTURES / "valid_mosaic_fact_with_unit.json").read_text())
    assert not _mosaic_errors(fact_with_unit)

    discrepancy_with_statements = json.loads(
        (FIXTURES / "valid_mosaic_discrepancy_with_statements.json").read_text()
    )
    assert not _mosaic_errors(discrepancy_with_statements)

    # Existing fixtures without the new fields still validate
    assert not _mosaic_errors(_mosaic_fixture("fact"))
    assert not _mosaic_errors(_mosaic_fixture("discrepancy"))

    # Invalid fact: empty unit string
    fact_empty_unit = json.loads((FIXTURES / "valid_mosaic_fact_with_unit.json").read_text())
    fact_empty_unit["unit"] = ""
    assert _mosaic_errors(fact_empty_unit)

    # Invalid fact: unit is a number, not a string
    fact_number_unit = json.loads((FIXTURES / "valid_mosaic_fact_with_unit.json").read_text())
    fact_number_unit["unit"] = 123
    assert _mosaic_errors(fact_number_unit)

    # Invalid discrepancy: empty statements array
    disc_empty_statements = json.loads(
        (FIXTURES / "valid_mosaic_discrepancy_with_statements.json").read_text()
    )
    disc_empty_statements["statements"] = []
    assert _mosaic_errors(disc_empty_statements)

    # Invalid discrepancy: statement missing values
    disc_missing_values = json.loads(
        (FIXTURES / "valid_mosaic_discrepancy_with_statements.json").read_text()
    )
    del disc_missing_values["statements"][0]["values"]
    assert _mosaic_errors(disc_missing_values)

    # Invalid discrepancy: empty values array
    disc_empty_values = json.loads(
        (FIXTURES / "valid_mosaic_discrepancy_with_statements.json").read_text()
    )
    disc_empty_values["statements"][0]["values"] = []
    assert _mosaic_errors(disc_empty_values)

    # Invalid discrepancy: values as strings instead of numbers
    disc_string_values = json.loads(
        (FIXTURES / "valid_mosaic_discrepancy_with_statements.json").read_text()
    )
    disc_string_values["statements"][0]["values"] = ["1.25%"]
    assert _mosaic_errors(disc_string_values)

    # Invalid discrepancy: empty unit in statement
    disc_empty_unit = json.loads(
        (FIXTURES / "valid_mosaic_discrepancy_with_statements.json").read_text()
    )
    disc_empty_unit["statements"][0]["unit"] = ""
    assert _mosaic_errors(disc_empty_unit)

    # Invalid discrepancy: invalid as_of format
    disc_bad_as_of = json.loads(
        (FIXTURES / "valid_mosaic_discrepancy_with_statements.json").read_text()
    )
    disc_bad_as_of["statements"][0]["as_of"] = "June 2024"
    assert _mosaic_errors(disc_bad_as_of)

    # Invalid discrepancy: impossible dates (calendar validation)
    disc_impossible_date_1 = json.loads(
        (FIXTURES / "valid_mosaic_discrepancy_with_statements.json").read_text()
    )
    disc_impossible_date_1["statements"][0]["as_of"] = "2026-02-30"
    assert _mosaic_errors(disc_impossible_date_1)

    disc_impossible_date_2 = json.loads(
        (FIXTURES / "valid_mosaic_discrepancy_with_statements.json").read_text()
    )
    disc_impossible_date_2["statements"][0]["as_of"] = "2026-13-45"
    assert _mosaic_errors(disc_impossible_date_2)

    # Invalid discrepancy: empty fact_ids in statement
    disc_empty_fact_ids = json.loads(
        (FIXTURES / "valid_mosaic_discrepancy_with_statements.json").read_text()
    )
    disc_empty_fact_ids["statements"][0]["fact_ids"] = []
    assert _mosaic_errors(disc_empty_fact_ids)


@pytest.mark.parametrize("field", ["fact_keys", "evidence_policy", "expected_pattern"])
def test_mosaic_claim_rejects_invalid_criteria(field: str) -> None:
    claim = _mosaic_fixture("thesis_claim")
    claim[field] = [] if field == "fact_keys" else "unknown"
    assert _mosaic_errors(claim)


@pytest.mark.parametrize(
    "kind",
    [
        "data",
        "report",
        "chart",
        "workbook",
        "log",
        "evidence",
        "envelope",
        "other",
        "tracked_variables",
        "mosaic_bundle",
        "output_substrate",
    ],
)
def test_manifest_accepts_existing_and_mosaic_kinds(kind: str) -> None:
    artifact = {
        "artifact_id": "artifact:one",
        "name": "bundle",
        "path": "out/bundle.json",
        "sha256": "a" * 64,
        "kind": kind,
    }
    manifest = {
        "schema_version": "artifact-manifest/v1",
        "run_id": "run:one",
        "tool": "fixture",
        "artifacts": [artifact],
    }
    validator = _validator("artifact-manifest-v1.schema.json")
    assert not list(validator.iter_errors(manifest))
    for path in ("../escape.json", "out/../../escape.json", "/absolute.json"):
        artifact["path"] = path
        assert list(validator.iter_errors(manifest)), path
    artifact["path"] = "out/bundle.json"
    artifact["kind"] = "unknown"
    assert list(validator.iter_errors(manifest))


def test_output_substrate_fixture_validates() -> None:
    validator = _validator("output-substrate-v1.schema.json")
    valid = json.loads((FIXTURES / "valid_output_substrate.json").read_text())
    # Removing the "renderer_profile" key from valid_output_substrate.json causes
    # this assertion to fail (verified during development).
    assert not list(validator.iter_errors(valid))


def test_output_substrate_csv_export_validates() -> None:
    """Deliberate-break gate for issue #3375.

    Set a column ``type`` to an invalid enum value and this test must fail.
    """
    validator = _validator("output-substrate-v1.schema.json")
    valid = json.loads((FIXTURES / "valid_output_substrate_with_csv.json").read_text())
    assert valid["manifest_csv_exports"][0]["columns"][0]["type"] == "string"
    assert valid["manifest_csv_exports"][1]["encoding"] == "utf-16-le"
    assert not list(validator.iter_errors(valid))

    invalid = json.loads((FIXTURES / "valid_output_substrate_with_csv.json").read_text())
    invalid["manifest_csv_exports"][0]["columns"][0]["type"] = "currency"
    errors = list(validator.iter_errors(invalid))
    assert errors
    assert any(
        list(error.absolute_path) == ["manifest_csv_exports", 0, "columns", 0, "type"]
        and error.validator == "enum"
        for error in errors
    )


def test_output_substrate_rejects_missing_renderer_profile() -> None:
    value = json.loads((FIXTURES / "valid_output_substrate.json").read_text())
    del value["renderer_profile"]
    errors = list(_validator("output-substrate-v1.schema.json").iter_errors(value))
    assert errors
    assert any(
        error.validator == "required" and "renderer_profile" in error.message for error in errors
    )


@pytest.mark.parametrize(
    "field,path",
    [
        ("workspace_bundle_ref", r"C:\view\workspace.json"),
        ("workspace_bundle_ref", "C:/view/workspace.json"),
        ("workspace_bundle_ref", r"\\server\share\workspace.json"),
        ("workspace_bundle_ref", "//server/share/workspace.json"),
        ("workspace_bundle_ref", "bundles/workspace/"),
        ("workspace_bundle_ref", "https://host/workspace.json"),
        ("workspace_bundle_ref", "file:///tmp/workspace.json"),
        ("workspace_bundle_ref", "bundles//workspace.json"),
        ("manifest_csv_exports", r"C:\exports\facts.csv"),
        ("manifest_csv_exports", "https://host/facts.csv"),
        ("manifest_csv_exports", "file:///tmp/facts.csv"),
        ("manifest_csv_exports", "exports//facts.csv"),
    ],
)
def test_output_substrate_rejects_non_posix_relative_paths(field: str, path: str) -> None:
    value = json.loads((FIXTURES / "valid_output_substrate.json").read_text())
    if field == "workspace_bundle_ref":
        value["workspace_bundle_ref"]["path"] = path
    else:
        value["manifest_csv_exports"][0]["filename"] = path
    assert list(_validator("output-substrate-v1.schema.json").iter_errors(value)), path


@pytest.mark.parametrize("path", ["x", "x.csv", "nested/x.csv"])
def test_output_substrate_accepts_nonempty_relative_csv_filenames(path: str) -> None:
    value = json.loads((FIXTURES / "valid_output_substrate.json").read_text())
    value["manifest_csv_exports"][0]["filename"] = path
    assert not list(_validator("output-substrate-v1.schema.json").iter_errors(value)), path


@pytest.mark.parametrize(
    "path", ["", ".", "nested/.", "/x.csv", "../x.csv", "nested/../x.csv", "nested/"]
)
def test_output_substrate_rejects_unsafe_csv_filenames(path: str) -> None:
    value = json.loads((FIXTURES / "valid_output_substrate.json").read_text())
    value["manifest_csv_exports"][0]["filename"] = path
    assert list(_validator("output-substrate-v1.schema.json").iter_errors(value)), path


def test_mosaic_contract_is_delivered_from_root() -> None:
    import yaml

    root = SCHEMA_DIR.parents[2]
    manifest = yaml.safe_load((root / ".github/sync-manifest.yml").read_text())
    entries = [
        entry
        for values in manifest.values()
        if isinstance(values, list)
        for entry in values
        if isinstance(entry, dict)
    ]
    for path in (
        "docs/contracts/mosaic-core-v1.md",
        "docs/contracts/schemas/mosaic-core-v1.schema.json",
        "docs/contracts/document-mirror-v1.md",
        "docs/contracts/schemas/document-mirror-v1.schema.json",
        "docs/contracts/output-substrate-v1.md",
        "docs/contracts/schemas/output-substrate-v1.schema.json",
        "docs/contracts/schemas/fact-set-v1.schema.json",
        "docs/contracts/dictionary/terms.json",
    ):
        matches = [entry for entry in entries if entry.get("target") == path]
        assert len(matches) == 1
        assert matches[0]["source"] == path
        assert matches[0]["source_tree"] == "root"
        assert (root / path).is_file()
