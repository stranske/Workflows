# Research Backplane Tracked Variable Contract

`tracked-variable/v1` is the shared Workflows-owned contract for **asserted claims**
extracted from source documents — legal clauses, consultant report sections, and
thesis monitoring claims share one wire shape; vocabulary files differ by
`ontology_family` only.

> **Status: P0 landing (under human review).** Schema:
> [`tracked-variable-v1.schema.json`](https://github.com/stranske/Workflows/blob/main/docs/contracts/schemas/tracked-variable-v1.schema.json).
> Program context: [`research-backplane-contract.md`](https://github.com/stranske/Workflows/blob/main/docs/contracts/research-backplane-contract.md) (Workflows-only; deliberately not synced to consumers).
> Embedded evidence: [`evidence-object-v1.schema.json`](https://github.com/stranske/Workflows/blob/main/docs/contracts/schemas/evidence-object-v1.schema.json).

## Design Decision

R1 (legal clauses), R2 (consultant sections), and R3 (thesis monitoring) converge
on the same unit: an asserted claim with ontology key, typed value, evidence, and
supersession. Workflows owns the schema and validator; domain repos own vocabulary
data and extractors.

- Every `tracked-variable/v1` object **must** carry an embedded `evidence` object
  conforming to [`evidence-object/v1`](https://github.com/stranske/Workflows/blob/main/docs/contracts/schemas/evidence-object-v1.schema.json)
  (required `method` and `excerpt`).
- Every object **must** carry dual provenance anchors:
  `provenance.document` (primary page navigation) and `provenance.mirror` (local
  offline blob path). See B3 interop architecture §3.1.
- Workflows syncs the schema and normative spec; domain repos sync vocabulary
  artifacts, not judgment.

## Required Fields

| Field | Requirement |
| --- | --- |
| `schema_version` | Must be the literal `tracked-variable/v1`. |
| `evidence` | **Required.** Embedded [`evidence-object/v1`](https://github.com/stranske/Workflows/blob/main/docs/contracts/schemas/evidence-object-v1.schema.json) with `method` and `excerpt` present. |
| `provenance` | **Required** object with both `document` and `mirror` sub-objects. |
| `provenance.document` | Primary source anchor (`source_id`, optional `locator.page` for PDFs). |
| `provenance.mirror` | Local mirror anchor (`mirror_root`, `blob_path`, `page_anchor`). |

All other fields in the B3 §3.1 sketch (`variable_id`, `ontology_key`,
`ontology_family`, `value_text`, `entity_ref`, etc.) are defined by the schema but
may be populated as extractors mature.

## `fact-set/v1` Container and Typed Fact Contract

Producers exchanging structured facts emit a `facts.json` file conforming to
[`fact-set-v1.schema.json`](https://github.com/stranske/Workflows/blob/main/docs/contracts/schemas/fact-set-v1.schema.json) rather than a bare
JSON array:

```json
{
  "schema_version": "fact-set/v1",
  "producer": "stranske/Doc-Lineage",
  "dictionary_version": "1",
  "facts": []
}
```

- `schema_version` must be `"fact-set/v1"`.
- `producer` is a non-empty producer identifier (for example `"stranske/Doc-Lineage"`).
- `dictionary_version` must match `"version"` in
  [`docs/contracts/dictionary/terms.json`](https://github.com/stranske/Workflows/blob/main/docs/contracts/dictionary/terms.json) (`"1"`).
- `facts` is an array of `tracked-variable/v1` objects. Bare JSON arrays (`[]`)
  are rejected by `--fact-set`.

### Optional Typed Fields on `tracked-variable/v1`

Alongside legacy `value_text` and `value_structured`, `tracked-variable/v1`
defines optional typed fields. Inside `fact-set/v1`, `--fact-set` requires
`value` and `unit`, requires `as_of` on point-in-time terms, the period
fields below on `period_value` terms, the window fields below on
`window_value` terms, and a `simulation` object on `simulated_value` terms
(see [Simulated values](#simulated-values)), requires `step` on every fact in a
stepped `(entity_ref, ontology_key, document_id)` group (single-step statements
may omit `step`), and leaves `as_reported_value`, `as_reported_unit`,
`step_label`, and `text_basis` optional:

| Field | Type / Format | Meaning |
| --- | --- | --- |
| `value` | `number` or JSON `null` | Canonical numeric value in the dictionary term's `canonical_unit` (e.g. `0.0175` for `1.75%` per year), or explicit JSON `null` for a missing fact per interoperability rule A13 (requires a qualifying `status`). String rates such as `"1.75%"` and booleans are rejected. |
| `unit` | `string` (non-empty) | Must equal the term's `canonical_unit` in [`terms.json`](https://github.com/stranske/Workflows/blob/main/docs/contracts/dictionary/terms.json) (e.g. `"ratio_per_year"`). Validators check the unit label and do **not** guess or rescale magnitudes. |
| `as_reported_value` | `number` or JSON `null` | Numeric value as printed in the source document (e.g. `1.75`), or JSON `null` only when `value` is JSON `null`; omit the field when the source did not report a figure. |
| `as_reported_unit` | `string` (non-empty) | Unit label as printed in the source document (e.g. `"percent_per_year"`). |
| `as_of` | `string` (`YYYY-MM-DD`) | Valid ISO calendar statement date for point-in-time terms (calendar-checked; invalid dates such as `"2024-02-30"` fail). Refused on `window_value` facts. |
| `period_end` | `string` (`YYYY-MM-DD`) | Period end date for `period_value` terms (same calendar checks as `as_of`). Refused on `window_value` facts. |
| `window_start` | `string` (`YYYY-MM-DD`) | First day of the return window for `window_value` terms: the day after the end of the period before the window's first return (calendar-checked; must not be after `window_end`). |
| `window_end` | `string` (`YYYY-MM-DD`) | End date of the return window for `window_value` terms (calendar-checked; must not be before `window_start`). |
| `frequency` | `D` \| `W` \| `M` \| `Q` \| `A` | Cadence for a `period_value`, `window_value` or `simulated_value` fact (must be listed on the term when the dictionary restricts frequencies). |
| `return_basis` | `net` \| `gross` | Required on per-period returns and on `window_value` facts. |
| `currency` | `string` (`^[A-Z]{3}$`) | ISO 4217 currency for per-period returns and `window_value` facts. |
| `step` | `integer` (`>= 0`) | Zero-based tier index (`0, 1, 2, ...`) for stepped terms; omit for single-step statements. |
| `step_label` | `string` (non-empty) | Human-readable tier label (e.g. `"Commitment Period"`, `"thereafter"`). |
| `text_basis` | `"native" \| "ocr" \| "mixed"` | Source text extraction basis. |

**Period values (interop rule A5).** Compare `period_value` facts only on matching
`period_end` and `frequency` (not by greatest `as_of`). Example `perf.period_return`
fact: `value` `0.0123`, `unit` `ratio_per_period`, `as_reported_value` `1.23`,
`as_reported_unit` `percent_per_period`, `period_end` `2024-01-31`, `frequency` `M`,
`return_basis` `net`, `currency` `USD` (omit `as_of`).

#### Computed window values

Facts for `window_value` terms (such as `perf.annual_return`,
`perf.annual_volatility`, and `perf.max_drawdown`) report a metric computed
over a window of periodic input facts rather than extracted from a single page:

- `window_start` and `window_end` are required calendar-checked `YYYY-MM-DD`
  dates with `window_start <= window_end`.
- `frequency` is required and must be one of the cadences listed on the
  dictionary term (`M`, `Q`, or `A`).
- `return_basis` and `currency` are required on every `window_value` fact.
- `as_of` and `period_end` are refused on `window_value` facts and must be
  omitted.
- `document_id` stays `document:<64 hex>`, carrying the SHA-256 of the input
  fact file the value was computed from (`evidence.source_id` matches that
  64-character hex digest and `evidence.fact_ref` matches `variable_id`).
- `evidence.method` must be `"computed"`, and `evidence.locator.fact_refs`
  (a non-empty list of distinct `var:` identifiers naming the input facts) is
  required in place of `locator.page`.

Example `perf.annual_return` fact:

```json
{
  "schema_version": "tracked-variable/v1",
  "variable_id": "var:ann-ret-2025-05-2026-04",
  "ontology_key": "perf.annual_return",
  "entity_ref": "fund:summit_arc_special_situations",
  "document_id": "document:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "window_start": "2025-05-01",
  "window_end": "2026-04-30",
  "frequency": "M",
  "return_basis": "net",
  "currency": "USD",
  "value": 0.0842,
  "unit": "ratio_per_year",
  "provenance": {
    "document": {
      "source_id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    },
    "mirror": {}
  },
  "evidence": {
    "schema_version": "evidence-object/v1",
    "evidence_id": "ev:var:ann-ret-2025-05-2026-04",
    "fact_ref": "var:ann-ret-2025-05-2026-04",
    "source_id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "method": "computed",
    "excerpt": null,
    "locator": {
      "fact_refs": [
        "var:ret-2025-05",
        "var:ret-2025-06",
        "var:ret-2025-07",
        "var:ret-2025-08",
        "var:ret-2025-09",
        "var:ret-2025-10",
        "var:ret-2025-11",
        "var:ret-2025-12",
        "var:ret-2026-01",
        "var:ret-2026-02",
        "var:ret-2026-03",
        "var:ret-2026-04"
      ]
    }
  }
}
```

#### Simulated values

Facts for `simulated_value` terms (`sim.annual_return`,
`sim.annual_volatility`, and `sim.max_drawdown`) describe a simulated
portfolio, not a fund's history (interop rule A14: a variant of a metric is
published under a different term, so these are never `perf.*`):

- `simulation` is a required object recording the run so it can be replayed:
  `config_sha256` (64 lowercase hex, the SHA-256 of the study config),
  `seed` (integer `>= 0`), `n_simulations` (integer `>= 1`, the number of
  simulated paths) and `n_months` (integer `>= 1`, months per path).
- `frequency` is required and must be listed on the dictionary term (`M`).
- The `entity_ref` type prefix must be listed in the term's `entity_types`
  (`portfolio`, e.g. `portfolio:<study>.total`).
- `as_of`, `period_end`, `window_start` and `window_end` are refused.
- `value` must be `>= 0` when the term's `sign` is `non_negative`
  (`sim.annual_volatility`, `sim.max_drawdown`). A simulator that reports
  drawdown as a negative number must flip it to a positive fraction.
- `document_id` stays `document:<64 hex>`, carrying the SHA-256 of the input
  fact file the study was calibrated on (`evidence.source_id` matches that
  digest and `evidence.fact_ref` matches `variable_id`).
- `evidence.method` must be `"computed"`, and `evidence.locator.fact_refs`
  (a non-empty list of distinct `var:` identifiers naming the index facts the
  study was calibrated on) is required in place of `locator.page`.

Example `sim.annual_return` fact:

```json
{
  "schema_version": "tracked-variable/v1",
  "variable_id": "var:sim-ann-ret-reference-sleeve",
  "ontology_key": "sim.annual_return",
  "entity_ref": "portfolio:reference_sleeve_study.total",
  "document_id": "document:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "frequency": "M",
  "simulation": {
    "config_sha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
    "seed": 42,
    "n_simulations": 1000,
    "n_months": 12
  },
  "value": 0.0715,
  "unit": "ratio_per_year",
  "provenance": {
    "document": {
      "source_id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    },
    "mirror": {}
  },
  "evidence": {
    "schema_version": "evidence-object/v1",
    "evidence_id": "ev:var:sim-ann-ret-reference-sleeve",
    "fact_ref": "var:sim-ann-ret-reference-sleeve",
    "source_id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "method": "computed",
    "excerpt": null,
    "locator": {
      "fact_refs": [
        "var:index-ret-2025-05",
        "var:index-ret-2026-04"
      ]
    }
  }
}
```

#### Snapshot values

A `snapshot_value` records a value at one date from one source page.
It requires an ISO calendar date in `as_of` and a zero-based page index in
`evidence.locator.page`. The `alloc.*_weight` terms describe a pension plan's
actual allocations in decimal fractions of total investments.

- The `entity_ref` type prefix must be listed in the term's `entity_types`
  (`pension` for the `alloc.*_weight` terms).
- `value` must be `>= 0` when the term's `sign` is `non_negative` (all
  `alloc.*_weight` terms).

This `alloc.equity_weight` fact combines the three equity lines on page
index 80 (printed page 79) of the Oklahoma Firefighters Pension and Retirement
System's FY2024 report.

```json
{
  "schema_version": "tracked-variable/v1",
  "variable_id": "var:okfprs-equity-weight-2024-06-30",
  "ontology_key": "alloc.equity_weight",
  "entity_ref": "pension:oklahoma_firefighters_pension_and_retirement_system",
  "document_id": "document:f8f1041378a21e85715ff022099917a411baeff87fec08b57a479ac50445728f",
  "value": 0.624,
  "unit": "ratio",
  "as_reported_value": 62.4,
  "as_reported_unit": "percent",
  "as_of": "2024-06-30",
  "value_text": "43.2% domestic equity + 15.0% international equity + 4.2% other equity",
  "text_basis": "native",
  "provenance": {
    "document": {
      "source_id": "f8f1041378a21e85715ff022099917a411baeff87fec08b57a479ac50445728f"
    },
    "mirror": {}
  },
  "evidence": {
    "schema_version": "evidence-object/v1",
    "evidence_id": "ev:var:okfprs-equity-weight-2024-06-30",
    "fact_ref": "var:okfprs-equity-weight-2024-06-30",
    "source_id": "f8f1041378a21e85715ff022099917a411baeff87fec08b57a479ac50445728f",
    "method": "text",
    "excerpt": null,
    "locator": {
      "page": 80
    }
  }
}
```

#### Spreadsheet evidence locator

Besides zero-based `locator.page`, `--fact-set` accepts `locator.sheet`
(non-empty string) with `locator.row` (one-based integer as shown in the
workbook) on `period_value` facts.

### One-Fact-Per-Step Rule

Stepped terms (such as a two-tier management fee schedule) emit **one
`tracked-variable/v1` fact per step**, each with a distinct `variable_id`:

- For every `(entity_ref, ontology_key, document_id)` group that uses `step`,
  the `step` values must run contiguously `0, 1, ..., n-1` with no gaps,
  duplicates, or omitted `step` on sibling facts in the group.
- Single-step statements omit `step`.

### Identity and Evidence Bindings

Every record in a `fact-set/v1` file must carry:

- `ontology_key`: a term defined in [`docs/contracts/dictionary/terms.json`](https://github.com/stranske/Workflows/blob/main/docs/contracts/dictionary/terms.json).
- `entity_ref`: canonical entity ID matching `^[a-z0-9_]+:[a-z0-9][a-z0-9_.:-]*$`
  (for example `fund:summit_arc_special_situations`).
- `document_id`: content-hash document ID matching `^document:[a-f0-9]{64}$`.
- One embedded `evidence` object (`evidence-object/v1`) per fact with
  `evidence.fact_ref == variable_id`, `evidence.source_id == <64 hex>` (the
  64-character lowercase SHA-256 hex digest from `document_id`), and either
  zero-based `locator.page`, spreadsheet `locator.sheet` plus one-based
  `locator.row` (for `period_value` facts), or `locator.fact_refs` with
  `evidence.method == "computed"` (for `window_value` and `simulated_value` facts).
- `provenance.mirror` may be `{}` when the producer does not maintain a local
  mirror.

### Latest-Statement Comparison Rule

When readers compare outputs across producers for one entity and term:

1. Group facts by `(entity_ref, ontology_key)`.
2. For point-in-time terms (those that require `as_of`), for each producer select
   its latest statement (greatest `as_of`). Do not use greatest `as_of` for
   `period_value` terms; compare those only when `period_end` and `frequency`
   match (rule A5).
3. Order the selected statement's facts by `step` (or the single unstepped fact)
   and compare the ordered step-value lists (for example `[0.0175, 0.0125]` vs
   `[0.0125]`).

## Clause Variable Alias

`clause-variable/v1` is a **vocabulary alias**, not a separate schema. Emitters that
produce legal-clause extractions use the same `tracked-variable/v1` wire shape with:

```json
{
  "schema_version": "tracked-variable/v1",
  "ontology_family": "clause",
  "ontology_key": "legal.withdrawal.notice_days"
}
```

The alias name (`clause-variable/v1`) appears in vocabulary and ingest documentation
only; on the wire the `schema_version` remains `tracked-variable/v1`. Vocabulary
for `ontology_family: "clause"` is owned by Doc-Lineage (`vocab/legal-clauses.json`).

Equivalent aliases for other families:

| Alias (documentation) | `ontology_family` | Vocabulary owner |
| --- | --- | --- |
| `clause-variable/v1` | `"clause"` | Doc-Lineage |
| (report sections) | `"report_section"` | Doc-Lineage + Inv-Man-Intake |
| (thesis claims) | `"thesis_claim"` | Per-workspace `thesis-vocabulary.json` |

## Validation

The validator, schemas and term dictionary used below come from the same
`stranske/Workflows` checkout. Set `WORKFLOWS_ROOT` to its absolute path.
For `fact-set/v1`, use a revision containing the
[producer validator and dictionary](https://github.com/stranske/Workflows/commit/29fdcf98d8777a312bdfec8b3ac744548cbe2599).
You can run both commands from a receiving repository.

To check the example individual claim:

```bash
python "$WORKFLOWS_ROOT/scripts/validate_run_contract.py" \
  --tracked-variables "$WORKFLOWS_ROOT/tests/fixtures/backplane/valid_tracked_variable.json" \
  --schema-dir "$WORKFLOWS_ROOT/docs/contracts/schemas"
```

Set `FACTS_FILE` to the path of the producer’s `facts.json`. Before publishing
it, check the container schema, embedded facts and evidence, dictionary
membership, canonical units and step ordering:

```bash
python "$WORKFLOWS_ROOT/scripts/validate_run_contract.py" \
  --fact-set "$FACTS_FILE" \
  --schema-dir "$WORKFLOWS_ROOT/docs/contracts/schemas" \
  --dictionary "$WORKFLOWS_ROOT/docs/contracts/dictionary/terms.json"
```

For a registered consumer declaring `ingests: [fact-set/v1]`, the hosted
[backplane conformance workflow](https://github.com/stranske/Workflows/blob/main/.github/workflows/reusable-backplane-conformance.yml)
reads the participant’s input and uses the validator, registry and schemas
from its separate Workflows checkout at `contract_ref` (default `main`).
That check validates the container schema and embedded evidence locators.

From the Workflows source checkout, run both the individual-claim fixture and
the fact-set validator cases:

```bash
python -m pytest -q \
  tests/contracts/test_backplane_schemas.py::test_tracked_variable_fixture_validates \
  tests/contracts/test_validate_run_contract.py::test_fact_set_validator_enforces_contract_and_dictionary
```

## Extraction coverage

Doc-Lineage's domain extractor `extract-variables` currently requests only
`legal.fees.management_rate`, loaded from the legal vocabulary. It reads a
persisted ingest run and requires the original document (`--source`) and a
caller-supplied canonical `--entity-ref`. It does not infer fund identity or
resolve aliases. Use an ID from your identity authority; syntax validation is
not proof that the ID identifies the right entity.

Supported English clause forms (case insensitive, normalized spaces) are exactly:

- `The Partnership shall pay the General Partner an annual management fee equal to X% of aggregate Capital Commitments.`
- The same sentence with ` during the Commitment Period, and Y% of invested capital thereafter.` replacing its final period.
- Staff-memo bullet form: `Management Fee: X% of capital commitments during the investment period[, including a Dbps first-close discount]. Afterward, Y% of invested capital.` where the optional first-close discount uses 1 to 3 digits `D`.

An optional numbered `N. MANAGEMENT FEE ` heading is accepted for the LPA forms.
X and Y are literal percentages between 0 and 100 inclusive, with at most four
decimal places. `value_structured.unit` is `percent_per_annum`, **not** a
fractional rate. The `schedule` retains each rate, basis and period:
`Commitment Period`/`thereafter` for the two-tier LPA form, `all` for the flat
LPA form, and `capital commitments`/`investment period` plus
`invested capital`/`thereafter` for the staff-memo bullet form. `value_text`
preserves the matched clause or bullet substring. No rate is selected by
position from unrelated percentages.

Offline ingest can place several sections or bullets in one page segment. Only
numbered uppercase headings delimit LPA sections. Text before the fee section in
that segment must be empty or an LPA title of the form `[SYNTHETIC ]LIMITED
PARTNERSHIP AGREEMENT <Name> L.P.` (one to twelve capitalized name tokens, with
spaces/commas). An unrecognized preamble is unresolved. For the staff-memo
bullet form, the matched sentence must be bounded at its start and end by
segment boundaries or a bullet marker (`•` or `\uf0b7`) separated by a single
space. When a flattened segment is split on those bullet markers, at most one
bullet may mention `management fee` (or `management fees`); if more than one
bullet in the segment mentions a management fee — even when only one matches the
supported form and another uses differently worded competing language —
extraction yields **no asserted record** and records an unresolved entry with
`reason: "multiple_management_fee_candidates"` and candidate `evidence_refs`.
The complete original segment quote must fit in the ingest evidence excerpt;
truncated quotes cannot support an assertion. These limits intentionally leave
other layouts and wording unresolved.

Ranges, conditional/qualified language, competing fee candidates, missing fee
text and incomplete ingest coverage yield **no asserted record** and an entry
in `unresolved.json` with a reason and any candidate evidence references. An
unresolved entry has no asserted value and is not a `tracked-variable/v1` claim.
Other ontology keys are outside this initial coverage; their absence is not a
finding that those clauses do not exist. This is a bounded text grammar, not
arbitrary legal interpretation or a guarantee of document-wide legal consistency.

Each assertion embeds the unchanged ingest evidence object and references its
copied file. Its `fact_ref` continues to identify the source segment.
`document_id` is `document:<original SHA-256>`; `variable_id` hashes the original
digest, caller entity ID, ontology key and segment ID. It is stable on replay and
changes with source bytes or entity identity. No reporting period is inferred.
Evidence/document locators use **zero-based** pages; the mirror `#page=N` link
uses the PDF viewer's **one-based** physical page. The mirror anchor points to a
byte-identical original document copied into the new extraction directory.

Before creating output, the extractor validates the manifest, every listed
artifact's hash and size, segment identities/counts, every evidence object and
its exact segment/source/page link, and each asserted record against the shared
schemas. Missing, corrupted, duplicated or mismatched provenance fails closed;
it is an error, not an unresolved legal judgment. Schema references resolve
locally. Publication includes `tracked-variables.json`, `unresolved.json`, the
original source, segments, evidence and `input-manifest.json`, all hash-bound by
a new manifest. Extraction output directories must be new; ingest input is read-only. These checks establish
consistency with the supplied ingest run and original document digest; they do
not authenticate a maliciously rewritten, internally consistent ingest package.

```bash
doc-lineage ingest tests/fixtures/synthetic_lpa.pdf --no-docling --no-ocr --output ingest-run
doc-lineage extract-variables ingest-run --source tests/fixtures/synthetic_lpa.pdf \
  --entity-ref fund:alpha_opportunities_iv --output extraction-run
doc-lineage export-fact-key-map extraction-run/tracked-variables.json --output fact-map-run
```

Inspect `extraction-run/unresolved.json` before consuming claims. A successful
extraction command can publish an entirely unresolved run; the fact-map exporter
requires at least one asserted record and therefore rejects an empty array.
