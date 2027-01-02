#!/usr/bin/env python3
"""Validate a research-backplane run envelope against run-contract/v1.

Mirrors scripts/langsmith_fleet.py: offline, deterministic, no cloud key.
Exits non-zero on any conformance violation (unless --warn-only).

Role-aware (config/backplane_participants.json ``role``):

- ``producer`` / ``bridge``: validate full run-contract/v1 emission (required
  shared fields + the entry's ``required_sections`` + the manifest cross-check).
- ``consumer``: validate ONLY the satellite schemas the entry lists under
  ``ingests`` (the input is treated as an ingested object, e.g. an
  evidence-object/v1). An active consumer is failed for a missing declared
  input, not for failing to emit a producer run envelope.

Opt-in: a repo absent from the registry, or with ``status`` of ``none`` /
``candidate``, is a no-op SKIP (success). This is the one deliberate difference
from the fleet validator.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

RUN_SCHEMA_VERSION = "run-contract/v1"
DEFAULT_ARTIFACT_NAME = "run.json"
EMITTED_EVIDENCE_POLICY = "manifest-evidence-closure/v1"

# Statuses that mean "the contract does not (yet) apply" -> opt-in skip.
SKIP_STATUSES = (None, "none", "candidate")

# Statuses where a producer/bridge is ACTIVELY emitting a run envelope, so a
# MISSING run.json is a real regression rather than a not-yet-wired no-op. The
# lifecycle is planned -> emitting -> conformant; a "planned" producer has not
# wired its emitter yet, so an absent envelope is still an opt-in skip for it.
EMITTING_STATUSES = ("emitting", "conformant")

# Map an ``ingests`` token to the schema file a consumer validates against.
INGEST_SCHEMA_FILES = {
    "run-contract/v1": "run-contract-v1.schema.json",
    "artifact-manifest/v1": "artifact-manifest-v1.schema.json",
    "evidence-object/v1": "evidence-object-v1.schema.json",
    "tracked-variable/v1": "tracked-variable-v1.schema.json",
    "fact-set/v1": "fact-set-v1.schema.json",
    "capability-bundle/v1": "capability-bundle-v1.schema.json",
    "mosaic-core/v1": "mosaic-core-v1.schema.json",
    "document-mirror/v1": "document-mirror-v1.schema.json",
    "output-substrate/v1": "output-substrate-v1.schema.json",
    "render-store/v1": "render-store-v1.schema.json",
}
# Tokens that are convention-only (no JSON Schema to load); accepted as declared
# ingest surfaces but not schema-validated here.
INGEST_CONVENTION_ONLY = ("identity-map-conventions",)

# Optional run-contract/v1 sections a registry entry may mark required.
KNOWN_SECTIONS = (
    "cost",
    "latency",
    "warnings",
    "data_quality",
    "evidence_refs",
    "identity_refs",
)

# Sections where an EMPTY value is a meaningful "ran, nothing to report" signal
# (a clean run legitimately has zero warnings / zero evidence / zero ids), so
# only ABSENCE of the key is a violation. For the rest (cost/latency/
# data_quality) an empty value is treated as "not populated" and fails.
SECTIONS_EMPTY_OK = ("warnings", "evidence_refs", "identity_refs")

# Field names that must never carry raw payloads inline (publish refs instead).
UNSAFE_RAW_FIELDS = (
    "prompt",
    "raw_prompt",
    "raw_output",
    "model_output",
    "rows",
    "result_rows",
    "document_text",
    "pii",
)

ENTITY_REF_RE = re.compile(r"^[a-z0-9_]+:[a-z0-9][a-z0-9_.:-]*$")
DOCUMENT_ID_RE = re.compile(r"^document:([a-f0-9]{64})$")
VAR_ID_RE = re.compile(r"^var:\S+$")
ISO_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
PERIOD_FREQUENCIES_DEFAULT = ("D", "W", "M", "Q", "A")
RETURN_BASIS_VALUES = frozenset({"net", "gross"})
# Interoperability standards rule A13: explicit null value with a qualifying status.
MISSING_VALUE_STATUSES = frozenset(
    {"asserted", "inferred", "not_disclosed", "not_applicable", "unknown"}
)
SHA256_HEX_RE = re.compile(r"^[a-f0-9]{64}$")


@dataclass
class Violation:
    message: str
    path: str = ""


@dataclass
class Report:
    repo: str
    role: str = ""
    conformant: bool = True
    skipped: bool = False
    violations: list[Violation] = field(default_factory=list)

    def fail(self, message: str, path: str = "") -> None:
        self.conformant = False
        self.violations.append(Violation(message=message, path=path))


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text())


def _validate_iso_calendar_date_field(
    report: Report,
    value: Any,
    field_name: str,
    pointer: str,
) -> bool:
    """Return True when value is a valid ISO calendar date (YYYY-MM-DD)."""
    if not isinstance(value, str) or not ISO_DATE_RE.fullmatch(value):
        report.fail(
            f"{field_name} must be a valid ISO calendar date (YYYY-MM-DD)",
            pointer,
        )
        return False
    try:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError("non-canonical date")
    except ValueError:
        report.fail(
            f"{field_name} {value!r} is not a valid ISO calendar date (YYYY-MM-DD)",
            pointer,
        )
        return False
    return True


def _validate_tracked_variable_dates(report: Report, document: dict[str, Any]) -> None:
    """Calendar-check the optional tracked-variable/v1 dates that are
    present."""
    for field_name in ("as_of", "period_end"):
        if field_name in document:
            _validate_iso_calendar_date_field(report, document[field_name], field_name, field_name)


def _day_after_one_calendar_year(start: date) -> date:
    try:
        return date(start.year + 1, start.month, start.day)
    except ValueError:
        return date(start.year + 1, 3, 1)


def _min_annual_window_end(window_start: date) -> date:
    if window_start.year == 9999:
        return date(9999, 12, 31)
    return _day_after_one_calendar_year(window_start) - timedelta(days=1)


def _validate_fact_set_evidence_locator(
    report: Report,
    evidence: Any,
    pointer_prefix: str,
    *,
    is_period_value: bool,
    is_window_value: bool = False,
    is_simulated_value: bool = False,
) -> None:
    computed_kind = (
        "window_value" if is_window_value else "simulated_value" if is_simulated_value else None
    )
    if not isinstance(evidence, dict):
        if computed_kind is not None:
            report.fail(
                f"{computed_kind} fact-set evidence requires locator.fact_refs",
                f"{pointer_prefix}locator/fact_refs",
            )
        else:
            report.fail(
                "fact-set evidence requires a zero-based locator.page",
                f"{pointer_prefix}locator/page",
            )
        return
    locator = evidence.get("locator")
    if computed_kind is not None:
        fact_refs = locator.get("fact_refs") if isinstance(locator, dict) else None
        if (
            not isinstance(fact_refs, list)
            or not fact_refs
            or not all(isinstance(ref, str) and VAR_ID_RE.fullmatch(ref) for ref in fact_refs)
            or len(set(fact_refs)) != len(fact_refs)
        ):
            report.fail(
                f"{computed_kind} fact-set evidence requires non-empty locator.fact_refs "
                "of distinct 'var:' identifiers",
                f"{pointer_prefix}locator/fact_refs",
            )
        return
    if isinstance(locator, dict) and "page" in locator:
        return
    if is_period_value and isinstance(locator, dict):
        sheet = locator.get("sheet")
        row = locator.get("row")
        if isinstance(sheet, str) and sheet:
            if isinstance(row, int) and row >= 1:
                return
            report.fail(
                "fact-set evidence locator with sheet requires a one-based integer row",
                f"{pointer_prefix}locator/row",
            )
            return
    report.fail(
        "fact-set evidence requires a zero-based locator.page",
        f"{pointer_prefix}locator/page",
    )


def _validate_simulation_record(report: Report, simulation: Any, fact_prefix: str) -> None:
    """Check the simulation object a simulated_value fact must carry."""
    pointer = f"{fact_prefix}simulation"
    if not isinstance(simulation, dict):
        report.fail("simulated_value facts require a simulation object", pointer)
        return
    config_sha256 = simulation.get("config_sha256")
    if not isinstance(config_sha256, str) or not SHA256_HEX_RE.fullmatch(config_sha256):
        report.fail(
            "simulation.config_sha256 must be 64 lowercase hex characters",
            f"{pointer}/config_sha256",
        )
    for field_name, minimum in (("seed", 0), ("n_simulations", 1), ("n_months", 1)):
        field_value = simulation.get(field_name)
        if (
            not isinstance(field_value, int)
            or isinstance(field_value, bool)
            or field_value < minimum
        ):
            report.fail(
                f"simulation.{field_name} must be an integer >= {minimum}",
                f"{pointer}/{field_name}",
            )


def _load_schema(schema_dir: Path, name: str) -> dict[str, Any]:
    return _load_json(schema_dir / name)


RFC3339_DATE_TIME_RE = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2})T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](?:\.[0-9]+)?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def _is_rfc3339_date_time(value: object) -> bool:
    """Apply rfc3339-validator's rule without the package.

    Most consumer repositories run this delivered script without that
    optional package, so a missing provider must not stop them.
    """
    if not isinstance(value, str):
        return True
    match = RFC3339_DATE_TIME_RE.fullmatch(value.upper())
    if match is None:
        return False
    try:
        date.fromisoformat(match.group(1))
    except ValueError:
        return False
    return True


# Used only when jsonschema has no provider registered for the format.
BUILTIN_FORMATS = {"date-time": _is_rfc3339_date_time}


def _required_format_checker(*formats: str) -> FormatChecker:
    """Check every format, and fail closed on one that nothing implements."""
    builtin = [
        name for name in formats if name in BUILTIN_FORMATS and name not in FormatChecker.checkers
    ]
    missing = [
        name for name in formats if name not in FormatChecker.checkers and name not in builtin
    ]
    if missing:
        raise RuntimeError(
            f"JSON Schema format checker(s) unavailable: {', '.join(missing)}; "
            "install jsonschema rfc3339-validator rfc3986-validator"
        )
    checker = FormatChecker(formats=[name for name in formats if name not in builtin])
    for name in builtin:
        checker.checks(name)(BUILTIN_FORMATS[name])
    invalid_probes = {"date-time": "not-a-timestamp", "uri": "not a uri"}
    ineffective = [
        name
        for name in formats
        if name in invalid_probes and checker.conforms(invalid_probes[name], name)
    ]
    if ineffective:
        raise RuntimeError(
            f"JSON Schema format checker(s) ineffective: {', '.join(ineffective)}; "
            "install jsonschema rfc3339-validator rfc3986-validator"
        )
    return checker


def _schema_formats(schema: dict[str, Any] | bool) -> Iterator[str]:
    if isinstance(schema, dict) and "format" in schema:
        yield schema["format"]
    for subschema in DRAFT202012.subresources_of(schema):
        yield from _schema_formats(subschema)


def _validator_for_schema(schema_dir: Path, name: str) -> Draft202012Validator:
    schema = _load_schema(schema_dir, name)
    dependencies = {
        "tracked-variable-v1.schema.json": ("evidence-object-v1.schema.json",),
        "fact-set-v1.schema.json": (
            "tracked-variable-v1.schema.json",
            "evidence-object-v1.schema.json",
        ),
        "render-store-v1.schema.json": ("evidence-object-v1.schema.json",),
    }
    referenced_schemas = [_load_schema(schema_dir, ref) for ref in dependencies.get(name, ())]
    formats = sorted(
        {fmt for resource in [schema, *referenced_schemas] for fmt in _schema_formats(resource)}
    )
    registry = Registry().with_resources(
        (resource["$id"], Resource.from_contents(resource)) for resource in referenced_schemas
    )
    return Draft202012Validator(
        schema,
        registry=registry,
        format_checker=_required_format_checker(*formats) if formats else None,
    )


def _is_finite_number(value: Any) -> bool:
    """Return True for finite JSON numbers without overflowing large
    integers."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    return False


def _check_document_page(document: Any, report: Report, prefix: str = "") -> None:
    """Check document identity details that JSON Schema cannot compare or
    parse."""
    if not isinstance(document, dict):
        return
    doc_ref = document.get("document_ref")
    locator = document.get("locator")
    if not isinstance(doc_ref, dict):
        return
    if doc_ref.get("supersedes") == doc_ref.get("sha256"):
        report.fail(
            "document_ref.supersedes must name an earlier byte version",
            f"{prefix}document_ref/supersedes",
        )
    if (
        isinstance(locator, dict)
        and "page" in doc_ref
        and "page" in locator
        and doc_ref["page"] != locator["page"]
    ):
        report.fail("document_ref.page conflicts with locator.page", f"{prefix}document_ref/page")
    doc_key = doc_ref.get("doc_key")
    if isinstance(doc_key, str):
        as_of = doc_key.rsplit("/", 1)[-1]
        if as_of != "unknown":
            try:
                if date.fromisoformat(as_of).isoformat() != as_of:
                    raise ValueError("non-canonical date")
            except ValueError:
                report.fail(
                    "document_ref.doc_key as_of must be an ISO calendar date or unknown",
                    f"{prefix}document_ref/doc_key",
                )


def validate_evidence_objects(*, paths: list[Path], schema_dir: Path) -> Report:
    """Validate evidence-object/v1 fixtures without participant routing."""
    report = Report(repo="evidence-object/v1")
    validator = _validator_for_schema(schema_dir, "evidence-object-v1.schema.json")
    for path in paths:
        try:
            document = _load_json(path)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            report.fail(f"cannot load evidence object {path}: {exc}", str(path))
            continue
        for err in sorted(validator.iter_errors(document), key=lambda e: list(e.absolute_path)):
            pointer = "/".join(str(p) for p in err.absolute_path)
            # The rejected instance may contain a confidential excerpt. Match
            # the manifest-closure report's validator-only diagnostic.
            report.fail(
                f"evidence schema validation failed ({err.validator})", f"{path}:/{pointer}"
            )
        _check_document_page(document, report, f"{path}:/")
    return report


def validate_tracked_variables(*, paths: list[Path], schema_dir: Path) -> Report:
    """Validate one or more tracked-variable/v1 JSON files against the
    schema."""
    report = Report(repo="tracked-variable/v1")
    validator = _validator_for_schema(schema_dir, "tracked-variable-v1.schema.json")
    for path in paths:
        try:
            document = _load_json(path)
        except (OSError, json.JSONDecodeError) as exc:
            report.fail(f"cannot load tracked variable {path}: {exc}", str(path))
            continue
        for err in sorted(
            validator.iter_errors(document),
            key=lambda e: list(e.absolute_path),
        ):
            report.fail(err.message, "/".join(str(p) for p in err.absolute_path))
        if isinstance(document, dict):
            _validate_tracked_variable_dates(report, document)
            _check_document_page(document.get("evidence"), report, "evidence/")
    return report


def validate_fact_sets(
    *,
    paths: list[Path],
    schema_dir: Path,
    dictionary_path: Path,
) -> Report:
    """Validate one or more fact-set/v1 JSON files against schema and term
    dictionary."""
    report = Report(repo="fact-set/v1")
    try:
        dictionary = _load_json(dictionary_path)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        report.fail(f"cannot load term dictionary {dictionary_path}: {exc}", str(dictionary_path))
        return report
    if (
        not isinstance(dictionary, dict)
        or not isinstance(dictionary.get("version"), str)
        or not dictionary["version"]
        or not isinstance(dictionary.get("terms"), dict)
    ):
        report.fail(
            "term dictionary must be an object with non-empty 'version' and 'terms' mapping",
            str(dictionary_path),
        )
        return report

    dict_version = dictionary["version"]
    terms = dictionary["terms"]
    container_validator = _validator_for_schema(schema_dir, "fact-set-v1.schema.json")

    for path in paths:
        try:
            document = _load_json(path)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            report.fail(f"cannot load fact set {path}: {exc}", str(path))
            continue

        if isinstance(document, list):
            report.fail(
                "fact-set/v1 requires a container object, not a bare JSON array",
                f"{path}:/",
            )
            continue

        for err in sorted(
            container_validator.iter_errors(document),
            key=lambda e: list(e.absolute_path),
        ):
            pointer = "/".join(str(p) for p in err.absolute_path)
            # jsonschema error messages may echo rejected instances (including
            # confidential evidence excerpts). Report only the validator keyword
            # and JSON pointer, matching validate_evidence_objects.
            prefix = (
                "evidence schema validation failed"
                if "evidence" in err.absolute_path
                else "fact-set schema validation failed"
            )
            report.fail(f"{prefix} ({err.validator})", f"{path}:/{pointer}")

        if not isinstance(document, dict):
            continue

        if document.get("dictionary_version") != dict_version:
            report.fail(
                f"dictionary_version {document.get('dictionary_version')!r} does not match "
                f"dictionary version {dict_version!r}",
                f"{path}:/dictionary_version",
            )

        facts = document.get("facts")
        if not isinstance(facts, list):
            continue

        seen_variable_ids: set[str] = set()
        step_groups: dict[tuple[str, str, str], list[tuple[int, Any]]] = defaultdict(list)
        period_dup_groups: dict[tuple[str, str, str, str, str], list[int]] = defaultdict(list)

        for idx, fact in enumerate(facts):
            fact_prefix = f"{path}:/facts/{idx}/"
            if not isinstance(fact, dict):
                continue

            _check_document_page(fact.get("evidence"), report, f"{fact_prefix}evidence/")

            ontology_key = fact.get("ontology_key")
            term = terms.get(ontology_key) if isinstance(ontology_key, str) else None
            if term is None:
                report.fail(
                    f"unknown ontology_key {ontology_key!r} is not defined in dictionary",
                    f"{fact_prefix}ontology_key",
                )
            elif isinstance(term, dict):
                canonical_unit = term.get("canonical_unit")
                if canonical_unit is not None and fact.get("unit") != canonical_unit:
                    report.fail(
                        f"unit {fact.get('unit')!r} does not match canonical_unit "
                        f"{canonical_unit!r} for {ontology_key!r}",
                        f"{fact_prefix}unit",
                    )

            value = fact.get("value")
            if value is None:
                if "value" not in fact:
                    report.fail(
                        "value must be a finite number or explicit JSON null for a missing fact",
                        f"{fact_prefix}value",
                    )
                else:
                    fact_status = fact.get("status")
                    if (
                        not isinstance(fact_status, str)
                        or fact_status not in MISSING_VALUE_STATUSES
                    ):
                        report.fail(
                            "value null requires status to be one of "
                            f"{sorted(MISSING_VALUE_STATUSES)} (interop A13)",
                            f"{fact_prefix}status",
                        )
            elif not _is_finite_number(value):
                report.fail(
                    "value must be a finite number (not string or bool)",
                    f"{fact_prefix}value",
                )

            if "as_reported_value" in fact:
                as_reported_value = fact["as_reported_value"]
                if as_reported_value is not None and not _is_finite_number(as_reported_value):
                    report.fail(
                        "as_reported_value must be a finite number (not string or bool)",
                        f"{fact_prefix}as_reported_value",
                    )
                if value is None and as_reported_value is not None:
                    report.fail(
                        "as_reported_value must be null or omitted when value is null",
                        f"{fact_prefix}as_reported_value",
                    )
                elif value is not None and as_reported_value is None:
                    report.fail(
                        "as_reported_value must be a finite number or omitted when value is present",
                        f"{fact_prefix}as_reported_value",
                    )

            term_kind = term.get("kind") if isinstance(term, dict) else None
            is_period_value = term_kind == "period_value"
            is_window_value = term_kind == "window_value"
            is_simulated_value = term_kind == "simulated_value"
            # Kinds whose dictionary sign and entity_types are enforced on the fact.
            enforces_term_constraints = term_kind in ("simulated_value", "snapshot_value")

            if is_period_value:
                period_end = fact.get("period_end")
                _validate_iso_calendar_date_field(
                    report,
                    period_end,
                    "period_end",
                    f"{fact_prefix}period_end",
                )
                term_freqs = term.get("frequencies") if isinstance(term, dict) else None
                if isinstance(term_freqs, list) and term_freqs:
                    allowed_freqs = frozenset(term_freqs)
                else:
                    allowed_freqs = frozenset(PERIOD_FREQUENCIES_DEFAULT)
                frequency = fact.get("frequency")
                if not isinstance(frequency, str) or frequency not in allowed_freqs:
                    report.fail(
                        f"frequency {frequency!r} must be one of {sorted(allowed_freqs)}",
                        f"{fact_prefix}frequency",
                    )
                if isinstance(term, dict) and term.get("canonical_unit") == "ratio_per_period":
                    return_basis = fact.get("return_basis")
                    if not isinstance(return_basis, str) or return_basis not in RETURN_BASIS_VALUES:
                        report.fail(
                            f"return_basis {return_basis!r} must be one of "
                            f"{sorted(RETURN_BASIS_VALUES)}",
                            f"{fact_prefix}return_basis",
                        )
                    currency = fact.get("currency")
                    if not isinstance(currency, str) or not CURRENCY_RE.fullmatch(currency):
                        report.fail(
                            "currency must match ^[A-Z]{3}$",
                            f"{fact_prefix}currency",
                        )
            elif is_window_value:
                window_start = fact.get("window_start")
                window_end = fact.get("window_end")
                start_ok = _validate_iso_calendar_date_field(
                    report,
                    window_start,
                    "window_start",
                    f"{fact_prefix}window_start",
                )
                end_ok = _validate_iso_calendar_date_field(
                    report,
                    window_end,
                    "window_end",
                    f"{fact_prefix}window_end",
                )
                if (
                    start_ok
                    and end_ok
                    and isinstance(window_start, str)
                    and isinstance(window_end, str)
                    and date.fromisoformat(window_start) > date.fromisoformat(window_end)
                ):
                    report.fail(
                        f"window_start {window_start!r} must not be after "
                        f"window_end {window_end!r}",
                        f"{fact_prefix}window_start",
                    )
                if "as_of" in fact:
                    report.fail(
                        "window_value facts must not include as_of",
                        f"{fact_prefix}as_of",
                    )
                if "period_end" in fact:
                    report.fail(
                        "window_value facts must not include period_end",
                        f"{fact_prefix}period_end",
                    )
                term_freqs = term.get("frequencies") if isinstance(term, dict) else None
                allowed_freqs = (
                    frozenset(f for f in term_freqs if isinstance(f, str))
                    if isinstance(term_freqs, list)
                    else frozenset()
                )
                frequency = fact.get("frequency")
                if not isinstance(frequency, str) or frequency not in allowed_freqs:
                    report.fail(
                        f"frequency {frequency!r} must be one of {sorted(allowed_freqs)}",
                        f"{fact_prefix}frequency",
                    )
                return_basis = fact.get("return_basis")
                if not isinstance(return_basis, str) or return_basis not in RETURN_BASIS_VALUES:
                    report.fail(
                        f"return_basis {return_basis!r} must be one of "
                        f"{sorted(RETURN_BASIS_VALUES)}",
                        f"{fact_prefix}return_basis",
                    )
                currency = fact.get("currency")
                if not isinstance(currency, str) or not CURRENCY_RE.fullmatch(currency):
                    report.fail(
                        "currency must match ^[A-Z]{3}$",
                        f"{fact_prefix}currency",
                    )
                if (
                    isinstance(term, dict)
                    and term.get("canonical_unit") == "ratio_per_year"
                    and start_ok
                    and end_ok
                    and isinstance(window_start, str)
                    and isinstance(window_end, str)
                ):
                    min_end = _min_annual_window_end(date.fromisoformat(window_start))
                    if date.fromisoformat(window_end) < min_end:
                        report.fail(
                            "annualised window_value facts need a window of at least "
                            f"one year (GIPS); got {window_start} to {window_end}",
                            f"{fact_prefix}window_end",
                        )
            elif is_simulated_value:
                _validate_simulation_record(report, fact.get("simulation"), fact_prefix)
                for refused in ("as_of", "period_end", "window_start", "window_end"):
                    if refused in fact:
                        report.fail(
                            f"simulated_value facts must not include {refused}",
                            f"{fact_prefix}{refused}",
                        )
                term_freqs = term.get("frequencies") if isinstance(term, dict) else None
                allowed_freqs = (
                    frozenset(f for f in term_freqs if isinstance(f, str))
                    if isinstance(term_freqs, list)
                    else frozenset()
                )
                frequency = fact.get("frequency")
                if not isinstance(frequency, str) or frequency not in allowed_freqs:
                    report.fail(
                        f"frequency {frequency!r} must be one of {sorted(allowed_freqs)}",
                        f"{fact_prefix}frequency",
                    )
            else:
                _validate_iso_calendar_date_field(
                    report,
                    fact.get("as_of"),
                    "as_of",
                    f"{fact_prefix}as_of",
                )

            # Simulators commonly report drawdown as a negative number and an allocation
            # weight is a share of total investments, so refuse a negative value when the
            # dictionary term is non_negative.
            if (
                enforces_term_constraints
                and isinstance(term, dict)
                and term.get("sign") == "non_negative"
                and isinstance(value, (int, float))
                and _is_finite_number(value)
                and value < 0
            ):
                report.fail(
                    f"value {value!r} must be >= 0 for {ontology_key!r} (sign non_negative)",
                    f"{fact_prefix}value",
                )

            entity_ref = fact.get("entity_ref")
            if not isinstance(entity_ref, str) or not ENTITY_REF_RE.fullmatch(entity_ref):
                report.fail(
                    "entity_ref must match ^[a-z0-9_]+:[a-z0-9][a-z0-9_.:-]*$",
                    f"{fact_prefix}entity_ref",
                )
            elif enforces_term_constraints:
                # A simulated study describes a portfolio and an allocation snapshot a
                # pension plan, so the entity prefix must be one the term lists.
                term_entity_types = term.get("entity_types") if isinstance(term, dict) else None
                allowed_entity_types = (
                    frozenset(t for t in term_entity_types if isinstance(t, str))
                    if isinstance(term_entity_types, list)
                    else frozenset()
                )
                entity_type = entity_ref.split(":", 1)[0]
                if entity_type not in allowed_entity_types:
                    report.fail(
                        f"entity_ref type {entity_type!r} must be one of "
                        f"{sorted(allowed_entity_types)} for {ontology_key!r}",
                        f"{fact_prefix}entity_ref",
                    )

            document_id = fact.get("document_id")
            doc_match = (
                DOCUMENT_ID_RE.fullmatch(document_id) if isinstance(document_id, str) else None
            )
            if doc_match is None:
                report.fail(
                    "document_id must match ^document:[a-f0-9]{64}$",
                    f"{fact_prefix}document_id",
                )
                doc_hash = None
            else:
                doc_hash = doc_match.group(1)

            variable_id = fact.get("variable_id")
            if not isinstance(variable_id, str) or not variable_id:
                report.fail(
                    "variable_id must be a non-empty string",
                    f"{fact_prefix}variable_id",
                )
            else:
                if variable_id in seen_variable_ids:
                    report.fail(
                        f"duplicate variable_id {variable_id!r} in fact-set/v1 file",
                        f"{fact_prefix}variable_id",
                    )
                seen_variable_ids.add(variable_id)

            evidence = fact.get("evidence")
            if isinstance(evidence, dict):
                if (is_window_value or is_simulated_value) and evidence.get("method") != "computed":
                    report.fail(
                        f"{term_kind} fact evidence.method must be 'computed', "
                        f"got {evidence.get('method')!r}",
                        f"{fact_prefix}evidence/method",
                    )
                _validate_fact_set_evidence_locator(
                    report,
                    evidence,
                    f"{fact_prefix}evidence/",
                    is_period_value=is_period_value,
                    is_window_value=is_window_value,
                    is_simulated_value=is_simulated_value,
                )
                if (
                    isinstance(variable_id, str)
                    and variable_id
                    and evidence.get("fact_ref") != variable_id
                ):
                    report.fail(
                        f"evidence.fact_ref {evidence.get('fact_ref')!r} must equal "
                        f"variable_id {variable_id!r}",
                        f"{fact_prefix}evidence/fact_ref",
                    )
                if doc_hash is not None and evidence.get("source_id") != doc_hash:
                    report.fail(
                        f"evidence.source_id {evidence.get('source_id')!r} must equal "
                        f"document_id hash {doc_hash!r}",
                        f"{fact_prefix}evidence/source_id",
                    )

            if (
                isinstance(entity_ref, str)
                and isinstance(ontology_key, str)
                and isinstance(document_id, str)
            ):
                step_val = fact.get("step") if "step" in fact else None
                step_groups[(entity_ref, ontology_key, document_id)].append((idx, step_val))
            if (
                is_period_value
                and isinstance(entity_ref, str)
                and isinstance(ontology_key, str)
                and isinstance(document_id, str)
                and isinstance(fact.get("period_end"), str)
                and isinstance(fact.get("frequency"), str)
            ):
                period_key = (
                    entity_ref,
                    ontology_key,
                    document_id,
                    fact["period_end"],
                    fact["frequency"],
                )
                period_dup_groups[period_key].append(idx)

        for (
            _entity_ref,
            _ontology_key,
            _document_id,
            _period_end,
            _frequency,
        ), indices in period_dup_groups.items():
            if len(indices) > 1:
                dup_idx = indices[1]
                report.fail(
                    "duplicate period_value fact for "
                    f"({_entity_ref}, {_ontology_key!r}, {_document_id}, "
                    f"{_period_end!r}, {_frequency!r})",
                    f"{path}:/facts/{dup_idx}/period_end",
                )

        for (entity_ref, ontology_key, document_id), members in step_groups.items():
            if all(step_val is None for _, step_val in members):
                continue
            steps: list[int] = []
            valid_steps = True
            for idx, step_val in members:
                if container_validator.is_type(step_val, "integer") and step_val >= 0:
                    steps.append(int(step_val))
                else:
                    valid_steps = False
                    report.fail(
                        f"stepped group ({entity_ref}, {ontology_key}, {document_id}) "
                        "requires every member to carry a non-negative integer step",
                        f"{path}:/facts/{idx}/step",
                    )
            if valid_steps and sorted(steps) != list(range(len(members))):
                report.fail(
                    f"stepped group ({entity_ref}, {ontology_key}, {document_id}) "
                    f"must have contiguous steps 0..{len(members) - 1} without gaps or duplicates "
                    f"(got {sorted(steps)})",
                    f"{path}:/facts/{members[0][0]}/step",
                )

    return report


def validate_identity_maps(*, paths: list[Path], schema_dir: Path) -> Report:
    """Validate one or more identity-map/v1 JSON files against the schema and
    conventions."""
    report = Report(repo="identity-map/v1")
    validator = _validator_for_schema(schema_dir, "identity-map-v1.schema.json")
    for path in paths:
        try:
            document = _load_json(path)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            report.fail(f"cannot load identity map {path}: {exc}", str(path))
            continue

        if isinstance(document, list):
            report.fail(
                "identity-map/v1 requires a container object, not a bare JSON array",
                f"{path}:/",
            )
            continue

        for err in sorted(
            validator.iter_errors(document),
            key=lambda e: list(e.absolute_path),
        ):
            pointer = "/".join(str(p) for p in err.absolute_path)
            report.fail(
                f"identity-map schema validation failed ({err.validator})",
                f"{path}:/{pointer}",
            )

        if not isinstance(document, dict):
            continue

        entity_type = document.get("entity_type")
        entries = document.get("entries")
        if not isinstance(entity_type, str) or not isinstance(entries, list):
            continue

        intake_publisher = document.get("publisher") == "stranske/Inv-Man-Intake"
        seen_canonical_ids: set[str] = set()
        for idx, entry in enumerate(entries):
            if not isinstance(entry, dict):
                continue
            entry_prefix = f"{path}:/entries/{idx}/"
            cid = entry.get("canonical_id")
            if not isinstance(cid, str) or ":" not in cid:
                continue
            prefix, key = cid.split(":", 1)
            if prefix != entity_type:
                report.fail(
                    f"canonical_id entity prefix {prefix!r} does not match map entity_type "
                    f"{entity_type!r}",
                    f"{entry_prefix}canonical_id",
                )
            if cid in seen_canonical_ids:
                report.fail(f"duplicate canonical_id {cid!r}", f"{entry_prefix}canonical_id")
            seen_canonical_ids.add(cid)

            if "resolved" in entry:
                resolved = entry.get("resolved")
                if isinstance(resolved, bool):
                    unresolved_key = key.startswith("unresolved_")
                    if resolved is False and not unresolved_key:
                        report.fail(
                            "resolved false requires canonical_id key to start with unresolved_",
                            f"{entry_prefix}resolved",
                        )
                    elif resolved is True and unresolved_key:
                        report.fail(
                            "resolved true requires canonical_id key not to start with unresolved_",
                            f"{entry_prefix}resolved",
                        )

            if entity_type == "manager":
                registry_ids = entry.get("registry_ids")
                ids = registry_ids if isinstance(registry_ids, dict) else {}
                cik, crd = ids.get("cik"), ids.get("crd")
                if isinstance(cik, str):
                    expected = f"manager:cik_{cik}"
                elif isinstance(crd, str):
                    expected = f"manager:crd_{crd}"
                else:
                    expected = None
                if expected is not None and cid != expected:
                    report.fail(
                        f"manager registry IDs require canonical_id {expected!r}, got {cid!r}",
                        f"{entry_prefix}canonical_id",
                    )
                elif expected is None and not key.startswith("unresolved_"):
                    confidence = entry.get("confidence")
                    # Intake permits provisional names, but registry keys need matching IDs.
                    intake_name_anchored = (
                        intake_publisher
                        and confidence is not None
                        and validator.is_type(confidence, "number")
                        and 0 <= confidence < 1.0
                        and re.fullmatch(r"(?:cik_[0-9]{10}|crd_[0-9]{1,9})", key) is None
                    )
                    if not intake_name_anchored:
                        report.fail(
                            "manager without CIK or CRD requires an unresolved canonical_id",
                            f"{entry_prefix}canonical_id",
                        )
    return report


def validate_mirror_manifests(*, paths: list[Path], schema_dir: Path) -> Report:
    """Validate one or more document-mirror/v1 JSON files against the
    schema."""
    report = Report(repo="document-mirror/v1")
    validator = _validator_for_schema(schema_dir, "document-mirror-v1.schema.json")
    for path in paths:
        try:
            document = _load_json(path)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            report.fail(f"cannot load mirror manifest {path}: {exc}", str(path))
            continue
        for err in sorted(
            validator.iter_errors(document),
            key=lambda e: list(e.absolute_path),
        ):
            pointer = "/".join(str(p) for p in err.absolute_path)
            report.fail(err.message, f"{path}:/{pointer}")
    return report


def validate_render_stores(*, paths: list[Path], schema_dir: Path) -> Report:
    """Validate one or more render-store/v1 JSON files against the schema."""
    report = Report(repo="render-store/v1")
    validator = _validator_for_schema(schema_dir, "render-store-v1.schema.json")
    for path in paths:
        try:
            document = _load_json(path)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            report.fail(f"cannot load render store {path}: {exc}", str(path))
            continue
        for err in sorted(
            validator.iter_errors(document),
            key=lambda e: list(e.absolute_path),
        ):
            pointer = "/".join(str(p) for p in err.absolute_path)
            # jsonschema error messages may echo rejected instances (including
            # confidential evidence excerpts). Only `required` messages are
            # built from schema property names alone; redact the rest.
            if err.validator == "required":
                message = err.message
            else:
                message = f"render-store schema validation failed ({err.validator})"
            report.fail(message, f"{path}:/{pointer}")
    return report


def _find_entry(registry: dict[str, Any], repo: str) -> dict[str, Any] | None:
    for entry in registry.get("participants", []):
        if entry.get("repo") == repo:
            return entry
    return None


_REQUIRED_PROPERTY_RE = re.compile(r"^'([^']+)' is a required property$")


def _consumer_ingest_diagnostic_keyword(err: Any) -> str:
    """Return a schema keyword label safe for CLI and report output.

    Required-property messages are synthesized from declared schema property names
    only. Other validators may embed rejected instances in ``err.message``.
    """
    if err.validator == "required":
        match = _REQUIRED_PROPERTY_RE.match(err.message)
        if match:
            return f"required:{match.group(1)}"
    return str(err.validator)


def _scan_unsafe(obj: Any, report: Report, prefix: str = "") -> None:
    """Reject inline raw payloads anywhere in the envelope."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            here = f"{prefix}.{key}" if prefix else key
            if key.lower() in UNSAFE_RAW_FIELDS and value not in (None, "", [], {}):
                report.fail(f"unsafe raw payload field '{key}' inlined", here)
            _scan_unsafe(value, report, here)
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            _scan_unsafe(value, report, f"{prefix}[{i}]")


def _validate_consumer(
    *,
    document: Any,
    schema_dir: Path,
    entry: dict[str, Any],
    report: Report,
) -> Report:
    """Consumer role: validate the document against ONE of the ingested
    schemas.

    A consumer never emits a run envelope, so it is not required to
    satisfy the full run-contract. It only proves the artifact it
    INGESTS conforms to the satellite schema it declares.
    """
    ingests = entry.get("ingests", []) or []
    if not ingests:
        report.fail(
            f"consumer {report.repo} declares no 'ingests' schemas to validate",
            "ingests",
        )
        return report

    # Try each declared schema; the document conforms if it matches at least one
    # of the ingested schema shapes (e.g. an evidence-object/v1 object).
    unknown = [
        t for t in ingests if t not in INGEST_SCHEMA_FILES and t not in INGEST_CONVENTION_ONLY
    ]
    for tok in unknown:
        report.fail(f"unknown ingest schema token '{tok}'", "ingests")

    schema_tokens = [t for t in ingests if t in INGEST_SCHEMA_FILES]
    if not schema_tokens:
        # Only convention-only ingests (e.g. identity-map-conventions): nothing
        # to schema-validate; presence of a declared ingest is enough.
        return report

    per_schema_errors: dict[str, list[tuple[str, str]]] = {}
    for token in schema_tokens:
        validator = _validator_for_schema(schema_dir, INGEST_SCHEMA_FILES[token])
        errs: list[tuple[str, str]] = []
        for err in sorted(
            validator.iter_errors(document),
            key=lambda e: list(e.absolute_path),
        ):
            pointer = "/".join(str(p) for p in err.absolute_path)
            # jsonschema error messages may echo rejected instances (including
            # confidential evidence excerpts). Report only the validator keyword
            # (plus safe required-property names) and JSON pointer.
            errs.append((_consumer_ingest_diagnostic_keyword(err), pointer))
        if not errs:
            # Matched an ingested schema -> conformant.
            _scan_unsafe(document, report)
            if token == "evidence-object/v1":
                _check_document_page(document, report)
            elif token == "tracked-variable/v1" and isinstance(document, dict):
                _validate_tracked_variable_dates(report, document)
                _check_document_page(document.get("evidence"), report, "evidence/")
            elif token == "fact-set/v1" and isinstance(document, dict):
                for idx, fact in enumerate(document.get("facts", [])):
                    if isinstance(fact, dict):
                        _check_document_page(fact.get("evidence"), report, f"facts/{idx}/evidence/")
            return report
        per_schema_errors[token] = errs

    # Matched none of the ingested schemas: report the closest (fewest errors).
    best = min(per_schema_errors.items(), key=lambda kv: len(kv[1]))
    for validator_kw, pointer in best[1]:
        loc = f"/{pointer}" if pointer else ""
        report.fail(f"ingested-as-{best[0]}: ({validator_kw})", loc)
    return report


def _sha256_file(path: Path) -> str:
    """Return the SHA-256 of file bytes without loading an artifact into
    memory."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_evidence_path(
    run_dir: Path, artifact: dict[str, Any], report: Report, index: int
) -> Path | None:
    """Resolve one manifest evidence path without following a symlink or
    escaping its run."""
    path_value = artifact.get("path")
    path_label = f"manifest.artifacts[{index}].path"
    if not isinstance(path_value, str) or not path_value or "\\" in path_value:
        report.fail("evidence artifact path must be a non-empty relative POSIX path", path_label)
        return None
    relative = PurePosixPath(path_value)
    if relative.is_absolute() or ".." in relative.parts:
        report.fail("evidence artifact path must not be absolute or traverse parents", path_label)
        return None

    candidate = run_dir.joinpath(*relative.parts)
    try:
        # Reject every symlink component, including one that happens to point
        # back inside the run directory: manifests describe regular artifacts.
        current = run_dir
        for part in relative.parts:
            current = current / part
            if current.is_symlink():
                report.fail("evidence artifact path must not traverse a symlink", path_label)
                return None
        resolved_run_dir = run_dir.resolve(strict=True)
        resolved_candidate = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        report.fail(f"cannot resolve evidence artifact: {exc}", path_label)
        return None
    if not resolved_candidate.is_relative_to(resolved_run_dir):
        report.fail("evidence artifact path escapes the run directory", path_label)
        return None
    if not candidate.is_file():
        report.fail("evidence artifact must be an existing regular file", path_label)
        return None
    return candidate


def _validate_manifest_evidence_closure(
    *,
    envelope: dict[str, Any],
    manifest: dict[str, Any] | None,
    run_json: Path | None,
    schema_dir: Path,
    report: Report,
) -> None:
    """Validate opt-in evidence files and their two-way envelope closure."""
    if not isinstance(manifest, dict):
        report.fail("emitted_evidence_policy requires an artifact manifest object", "manifest")
        return
    if run_json is None:
        report.fail("emitted_evidence_policy requires run_json artifact context", "run_json")
        return
    run_dir = run_json.parent
    if not run_dir.is_dir():
        report.fail("run_json parent is not an existing artifact directory", "run_json")
        return

    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list):
        report.fail("manifest artifacts must be a list for evidence closure", "manifest.artifacts")
        return

    validator = _validator_for_schema(schema_dir, "evidence-object-v1.schema.json")
    evidence_ids: list[str] = []
    for index, artifact in enumerate(artifacts):
        if not isinstance(artifact, dict):
            continue  # The manifest schema already reports this malformed entry.
        name = artifact.get("name")
        if artifact.get("kind") != "evidence" or not (
            isinstance(name, str) and name.startswith("evidence-") and name.endswith(".json")
        ):
            continue
        path = _safe_evidence_path(run_dir, artifact, report, index)
        if path is None:
            continue
        expected_hash = artifact.get("sha256")
        if not isinstance(expected_hash, str):
            report.fail(
                "evidence artifact sha256 must be a string", f"manifest.artifacts[{index}].sha256"
            )
        else:
            try:
                actual_hash = _sha256_file(path)
            except OSError as exc:
                report.fail(f"cannot hash evidence artifact: {exc}", str(path))
                continue
            if actual_hash != expected_hash:
                report.fail("evidence artifact SHA-256 does not match manifest bytes", str(path))

        try:
            evidence = _load_json(path)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            report.fail(f"cannot load evidence artifact: {exc}", str(path))
            continue
        for err in sorted(validator.iter_errors(evidence), key=lambda err: list(err.absolute_path)):
            pointer = "/".join(str(part) for part in err.absolute_path)
            # jsonschema error messages may echo the invalid instance, including
            # confidential excerpts. Reports are published to PR comments.
            report.fail(
                f"evidence schema validation failed ({err.validator})", f"{path}:/{pointer}"
            )
        _check_document_page(evidence, report, f"{path}:/")
        if isinstance(evidence, dict) and isinstance(evidence.get("evidence_id"), str):
            evidence_ids.append(evidence["evidence_id"])

    duplicates = sorted(item for item, count in Counter(evidence_ids).items() if count > 1)
    for evidence_id in duplicates:
        report.fail(
            f"duplicate evidence_id '{evidence_id}' in emitted evidence artifacts",
            "manifest.artifacts",
        )

    refs = envelope.get("evidence_refs", [])
    if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs):
        report.fail("evidence_refs must be a list of strings for evidence closure", "evidence_refs")
        return
    duplicate_refs = sorted(item for item, count in Counter(refs).items() if count > 1)
    for evidence_id in duplicate_refs:
        report.fail(f"duplicate evidence_ref '{evidence_id}'", "evidence_refs")
    emitted = set(evidence_ids)
    referenced = set(refs)
    for evidence_id in sorted(referenced - emitted):
        report.fail(
            f"evidence_ref '{evidence_id}' has no emitted evidence artifact", "evidence_refs"
        )
    for evidence_id in sorted(emitted - referenced):
        report.fail(
            f"emitted evidence_id '{evidence_id}' is absent from evidence_refs", "evidence_refs"
        )


def validate_envelope(
    *,
    envelope: dict[str, Any],
    schema_dir: Path,
    registry: dict[str, Any],
    repo: str,
    manifest: dict[str, Any] | None,
    run_json: Path | None = None,
) -> Report:
    report = Report(repo=repo)

    # 1. Opt-in gate: not a participant (or status none/candidate) -> skip.
    entry = _find_entry(registry, repo)
    if entry is None or entry.get("status") in SKIP_STATUSES:
        report.skipped = True
        return report

    role = entry.get("role", "producer")
    report.role = role

    # 1b. Consumer role: validate only the ingested schema(s), not full emission.
    if role == "consumer":
        return _validate_consumer(
            document=envelope, schema_dir=schema_dir, entry=entry, report=report
        )

    # --- producer / bridge: full run-contract/v1 emission validation ---

    # 2. Schema conformance against run-contract/v1.
    run_validator = _validator_for_schema(schema_dir, "run-contract-v1.schema.json")
    for err in sorted(
        run_validator.iter_errors(envelope),
        key=lambda e: list(e.absolute_path),
    ):
        report.fail(err.message, "/".join(str(p) for p in err.absolute_path))

    if envelope.get("schema_version") != RUN_SCHEMA_VERSION:
        report.fail(f"schema_version must be '{RUN_SCHEMA_VERSION}'", "schema_version")

    # 3. Registry-required sections present (role-aware: a tool is never failed
    #    for omitting a section that is out of its declared role).
    for section in entry.get("required_sections", []):
        if section not in KNOWN_SECTIONS:
            report.fail(f"registry lists unknown required section '{section}'")
            continue
        present = section in envelope and envelope.get(section) is not None
        if not present:
            report.fail(f"registry requires section '{section}' for {repo} (key absent)", section)
        elif section not in SECTIONS_EMPTY_OK and envelope.get(section) in ("", [], {}):
            # cost/latency/data_quality: present-but-empty == not populated.
            report.fail(f"registry requires a populated '{section}' for {repo}", section)

    # 4. No inline raw payloads (PII / prompts / rows / full output).
    _scan_unsafe(envelope, report)

    # 5. Identity refs use the canonical-ID convention (schema enforces the
    #    pattern; here we double-check non-empty type when required).
    for ref in envelope.get("identity_refs", []) or []:
        if not isinstance(ref, str) or ":" not in ref:
            report.fail(f"identity_ref '{ref}' is not a canonical <type>:<id>", "identity_refs")

    # 6. Manifest cross-check: every emitted artifact_id is in the manifest
    #    with a sha256, and the manifest itself validates.
    if manifest is not None:
        manifest_validator = _validator_for_schema(schema_dir, "artifact-manifest-v1.schema.json")
        for err in manifest_validator.iter_errors(manifest):
            report.fail(f"manifest: {err.message}", "/".join(str(p) for p in err.absolute_path))
        artifacts = manifest.get("artifacts", []) if isinstance(manifest, dict) else []
        if not isinstance(artifacts, list):
            artifacts = []
        by_id = {a.get("artifact_id"): a for a in artifacts if isinstance(a, dict)}
        outputs = envelope.get("outputs", {})
        artifact_ids = outputs.get("artifact_ids", []) if isinstance(outputs, dict) else []
        for art_id in artifact_ids if isinstance(artifact_ids, list) else []:
            art = by_id.get(art_id)
            if art is None:
                report.fail(f"artifact_id '{art_id}' not in manifest", "outputs.artifact_ids")
            elif not art.get("sha256"):
                report.fail(f"manifest artifact '{art_id}' missing sha256", "manifest.artifacts")

    # 7. Only the explicit policy activates filesystem evidence validation. This
    # keeps legacy/disabled participants independent of local artifact layout.
    policy = entry.get("emitted_evidence_policy")
    if policy is not None and policy != EMITTED_EVIDENCE_POLICY:
        report.fail("unknown emitted_evidence_policy", "emitted_evidence_policy")
    elif policy == EMITTED_EVIDENCE_POLICY:
        _validate_manifest_evidence_closure(
            envelope=envelope,
            manifest=manifest,
            run_json=run_json,
            schema_dir=schema_dir,
            report=report,
        )

    return report


def _find_participant(registry: dict[str, Any], repo: str) -> dict[str, Any] | None:
    """Look up a participant by repo in the registry.

    Returns None if not found.
    """
    return _find_entry(registry, repo)


def _is_missing_envelope_a_failure(entry: dict[str, Any] | None) -> bool:
    """Decide whether a missing envelope should fail (True) or skip (False).

    An emitting or conformant participant MUST have an envelope; all
    others (absent, candidate, none, planned) are opt-in skip.
    """
    return entry is not None and entry.get("status") in EMITTING_STATUSES


def missing_envelope_report(registry: dict[str, Any], repo: str, run_json: Path) -> Report:
    """Decide what a MISSING run envelope means for ``repo``.

    The caller's ``emit-reference-run`` job intentionally produces
    nothing until a repo wires its emitter ("the conformance gate will
    skip (opt-in)"), and the registry lifecycle is planned -> emitting
    -> conformant. So an absent envelope is a clean opt-in SKIP for
    every repo EXCEPT a participant that has already reached an
    emitting/conformant status -- for those a vanished input artifact is
    a genuine regression and must fail. This keeps the opt-in contract
    honest (a non-participant, candidate, or not-yet-emitting producer
    is never failed just for lacking an envelope) without silencing a
    real regression in an active participant.
    """
    entry = _find_participant(registry, repo)
    report = Report(repo=repo, role=entry.get("role", "") if entry else "")

    if _is_missing_envelope_a_failure(entry):
        assert entry is not None
        report.fail(
            f"{repo} is an active backplane participant "
            f"(role={entry.get('role')!r}, status={entry.get('status')!r}) "
            f"but no run envelope was found "
            f"at {run_json}",
            str(run_json),
        )
    else:
        report.skipped = True
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_json", type=Path, nargs="?", default=None)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--registry", type=Path)
    parser.add_argument(
        "--schema-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "docs" / "contracts" / "schemas",
    )
    parser.add_argument(
        "--dictionary",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "docs"
        / "contracts"
        / "dictionary"
        / "terms.json",
        help="Path to the shared term dictionary JSON used by --fact-set.",
    )
    parser.add_argument("--repo")
    parser.add_argument("--warn-only", action="store_true")
    parser.add_argument("--report-json", type=Path, default=None)
    parser.add_argument("--github-output", type=Path, default=None)
    parser.add_argument(
        "--self-smoke",
        action="store_true",
        help="Run an offline self-smoke over bundled fixtures and exit.",
    )
    parser.add_argument(
        "--require-bundled-fixtures",
        action="store_true",
        help="Fail self-smoke if any bundled case or its manifest is missing.",
    )
    parser.add_argument(
        "--evidence-objects",
        type=Path,
        nargs="+",
        default=None,
        help="Validate one or more evidence-object/v1 JSON files against the schema.",
    )
    parser.add_argument(
        "--tracked-variables",
        type=Path,
        nargs="+",
        default=None,
        help="Validate one or more tracked-variable/v1 JSON files against the schema.",
    )
    parser.add_argument(
        "--fact-set",
        type=Path,
        nargs="+",
        default=None,
        help="Validate one or more fact-set/v1 JSON files against the schema and term dictionary.",
    )
    parser.add_argument(
        "--render-store",
        type=Path,
        nargs="+",
        default=None,
        help="Validate one or more render-store/v1 JSON files against the schema.",
    )
    parser.add_argument(
        "--mirror-manifest",
        type=Path,
        nargs="+",
        default=None,
        help="Validate one or more document-mirror/v1 JSON catalog files against the schema.",
    )
    parser.add_argument(
        "--identity-map",
        type=Path,
        nargs="+",
        default=None,
        help="Validate one or more identity-map/v1 JSON files against the schema.",
    )
    args = parser.parse_args(argv)

    if args.require_bundled_fixtures and not args.self_smoke:
        parser.error("--require-bundled-fixtures requires --self-smoke")

    modes = [
        args.self_smoke,
        args.evidence_objects,
        args.tracked_variables,
        args.fact_set,
        args.render_store,
        args.mirror_manifest,
        args.identity_map,
    ]
    if sum(bool(mode) for mode in modes) > 1:
        parser.error(
            "--self-smoke, --evidence-objects, --tracked-variables, --fact-set, --render-store,"
            " --mirror-manifest and --identity-map are mutually exclusive"
        )

    standalone_schema_mode = (
        args.evidence_objects
        or args.tracked_variables
        or args.fact_set
        or args.render_store
        or args.mirror_manifest
        or args.identity_map
    )

    # Standalone schema validation does not consult participant routing. Keep
    # that context mandatory for the existing envelope and self-smoke modes.
    if args.self_smoke or not standalone_schema_mode:
        missing = [flag for flag in ("--registry", "--repo") if getattr(args, flag[2:]) is None]
        if missing:
            parser.error(f"the following arguments are required: {', '.join(missing)}")

    if args.self_smoke:
        return _self_smoke(
            args.schema_dir, args.registry, require_bundled_fixtures=args.require_bundled_fixtures
        )

    if args.evidence_objects:
        report = validate_evidence_objects(
            paths=list(args.evidence_objects),
            schema_dir=args.schema_dir,
        )
        label = "evidence-object/v1"
    elif args.tracked_variables:
        report = validate_tracked_variables(
            paths=list(args.tracked_variables),
            schema_dir=args.schema_dir,
        )
        label = "tracked-variable/v1"
    elif args.fact_set:
        report = validate_fact_sets(
            paths=list(args.fact_set),
            schema_dir=args.schema_dir,
            dictionary_path=args.dictionary,
        )
        label = "fact-set/v1"
    elif args.render_store:
        report = validate_render_stores(
            paths=list(args.render_store),
            schema_dir=args.schema_dir,
        )
        label = "render-store/v1"
    elif args.mirror_manifest:
        report = validate_mirror_manifests(
            paths=list(args.mirror_manifest),
            schema_dir=args.schema_dir,
        )
        label = "document-mirror/v1"
    elif args.identity_map:
        report = validate_identity_maps(
            paths=list(args.identity_map),
            schema_dir=args.schema_dir,
        )
        label = "identity-map/v1"
    else:
        report = None

    if report is not None:
        path_count = len(
            args.evidence_objects
            or args.tracked_variables
            or args.fact_set
            or args.render_store
            or args.mirror_manifest
            or args.identity_map
            or []
        )
        if report.conformant:
            print(f"{label}: {path_count} file(s) conform to schema")
        else:
            print(
                f"{label}: {len(report.violations)} conformance violation(s):",
                file=sys.stderr,
            )
            for v in report.violations:
                print(f"  - [{v.path}] {v.message}", file=sys.stderr)
        if args.report_json:
            args.report_json.write_text(
                json.dumps(
                    {
                        "repo": report.repo,
                        "role": report.role,
                        "conformant": report.conformant,
                        "skipped": report.skipped,
                        "violations": [
                            {"path": v.path, "message": v.message} for v in report.violations
                        ],
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
        if args.github_output:
            with args.github_output.open("a") as fh:
                fh.write(f"conformant={'true' if report.conformant else 'false'}\n")
        return 0 if (report.conformant or args.warn_only) else 1

    registry = _load_json(args.registry)

    if args.run_json is None:
        print(
            "ERROR: run_json path is required unless exactly one of --evidence-objects, --tracked-variables, --fact-set or --mirror-manifest is set",
            file=sys.stderr,
        )
        return 2

    try:
        envelope = _load_json(args.run_json)
    except FileNotFoundError:
        # No emitted envelope. Opt-in: this is a no-op SKIP for every repo
        # except an actively-emitting producer (see missing_envelope_report),
        # matching the caller stub's "the conformance gate will skip (opt-in)".
        envelope = None
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: cannot load run envelope: {exc}", file=sys.stderr)
        return 2

    if envelope is None:
        report = missing_envelope_report(registry, args.repo, args.run_json)
    else:
        try:
            manifest = _load_json(args.manifest) if args.manifest else None
        except (OSError, json.JSONDecodeError) as exc:
            print(f"ERROR: cannot load artifact manifest {args.manifest}: {exc}", file=sys.stderr)
            return 2
        report = validate_envelope(
            envelope=envelope,
            schema_dir=args.schema_dir,
            registry=registry,
            repo=args.repo,
            manifest=manifest,
            run_json=args.run_json,
        )

    if report.skipped:
        print(f"{args.repo}: not a (yet-emitting) backplane participant (opt-in); skipping")
    elif report.conformant:
        print(f"{args.repo}: run envelope conforms to {RUN_SCHEMA_VERSION}")
    else:
        print(f"{args.repo}: {len(report.violations)} conformance violation(s):", file=sys.stderr)
        for v in report.violations:
            print(f"  - [{v.path}] {v.message}", file=sys.stderr)

    if args.report_json:
        args.report_json.write_text(
            json.dumps(
                {
                    "repo": report.repo,
                    "role": report.role,
                    "conformant": report.conformant,
                    "skipped": report.skipped,
                    "violations": [
                        {"path": v.path, "message": v.message} for v in report.violations
                    ],
                },
                indent=2,
                sort_keys=True,
            )
        )
    if args.github_output:
        with args.github_output.open("a") as fh:
            ok = report.conformant or report.skipped
            fh.write(f"conformant={'true' if ok else 'false'}\n")

    if report.skipped or report.conformant:
        return 0
    return 0 if args.warn_only else 1


def _self_smoke(
    schema_dir: Path, registry_path: Path, *, require_bundled_fixtures: bool = False
) -> int:
    """Offline self-check: schemas load and the bundled fixtures behave.

    Schema-only exports can omit fixtures. CI can require the full
    bundled set.
    """
    registry = _load_json(registry_path)
    # Load EVERY bundled schema (must be valid Draft 2020-12). Discovering them
    # rather than naming three means a schema added to the directory is checked
    # the day it lands; the previous hardcoded triple silently skipped
    # tracked-variable-v1 and capability-bundle-v1.
    schema_names = sorted(path.name for path in schema_dir.glob("*.schema.json"))
    if not schema_names:
        print(
            f"FAIL schema dir {schema_dir}: no *.schema.json files found; "
            "self-smoke cannot validate schemas"
        )
        return 1
    missing = sorted(set(INGEST_SCHEMA_FILES.values()) - set(schema_names))
    if missing:
        print(f"FAIL schema dir {schema_dir}: missing registered schemas: {', '.join(missing)}")
        return 1
    for name in schema_names:
        schema = _load_schema(schema_dir, name)
        Draft202012Validator.check_schema(schema)
        print(f"PASS schema loads + valid Draft202012: {name}")

    fx = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "backplane"
    valid_manifest = fx / "valid_manifest.json"
    bundled_cases = (
        (fx / "valid_run.json", valid_manifest, True),
        (fx / "missing_cost.json", None, False),
        (fx / "unsafe_rows_inline.json", None, False),
        (fx / "unsafe_prompt_inline.json", None, False),
        (fx / "artifact_not_in_manifest.json", valid_manifest, False),
        (fx / "bad_identity_ref.json", None, False),
    )
    if require_bundled_fixtures:
        required = [path for path, _, _ in bundled_cases] + [valid_manifest]
        missing = [path.name for path in required if not path.is_file()]
        if missing:
            print(f"FAIL missing bundled fixtures: {', '.join(missing)}")
            return 1

    cases = [
        (path, manifest, expected) for path, manifest, expected in bundled_cases if path.is_file()
    ]
    ok = True
    for path, mani_path, expect_pass in cases:
        envelope = _load_json(path)
        manifest = _load_json(mani_path) if mani_path and mani_path.is_file() else None
        report = validate_envelope(
            envelope=envelope,
            schema_dir=schema_dir,
            registry=registry,
            repo="stranske/Pension-Data",
            manifest=manifest,
        )
        passed = report.conformant or report.skipped
        good = passed == expect_pass
        ok = ok and good
        verdict = "PASS" if good else "FAIL"
        want = "conform" if expect_pass else "reject"
        print(
            f"{verdict} fixture {path.name}: expected {want}, "
            f"got {'conform' if passed else 'reject'}"
        )

    if not cases:
        print("NOTE: no fixtures found; schema-only self-smoke.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
