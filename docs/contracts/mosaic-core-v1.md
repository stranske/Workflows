# Mosaic core v1

`mosaic-core/v1` carries one cross-source assertion or review record. Validate
against [mosaic-core-v1.schema.json](schemas/mosaic-core-v1.schema.json) with a
Draft 2020-12 validator and format checking enabled. `schema_version` is always
`mosaic-core/v1`; `record_type` selects exactly one subtype. Unknown additive
fields are allowed for v1 extensions. Unknown types, versions, and enum values
are rejected.

This is an interchange contract owned by Workflows. It introduces no database,
importer, entity-resolution service, or analyst UI. The four subtypes implement
the R3 manager-mosaic brief's Fact, Discrepancy, ThesisClaim, and ThesisCheck
records. Evidence remains the existing
[evidence-object/v1](schemas/evidence-object-v1.schema.json) contract.

## Record types

| `record_type` | Required subtype fields | Meaning |
| --- | --- | --- |
| `fact` | `fact_id`, `fact_key`, `entity_ref`, `value`, `status`, `primary_evidence_id` | A normalized assertion grounded in evidence. |
| `discrepancy` | `discrepancy_id`, `fact_key`, `entity_ref`, `fact_ids`, `discrepancy_kind`, `severity`, `status` | A reviewable conflict or a missing assertion. |
| `thesis_claim` | `thesis_id`, `claim_id`, `claim_text`, `entity_ref`, `fact_keys`, `evidence_policy` | An owner-written monitoring criterion. |
| `thesis_check` | `thesis_id`, `claim_id`, `verdict`, `evidence_ids`, `checked_at`, `trigger_source_id` | An attributable evaluation of a specific criterion. |

A Fact `value` is a JSON number, string, boolean, or numeric range object with
`min` and `max`. Null and arrays are not assertions. An optional non-empty string `unit`
names the unit of `value` (for example `ratio_per_year`, where 0.0175 means 1.75% a
year); a reader must not compare two numeric facts whose `unit` strings differ, and must
not rescale a value. A producer normalizes units, representation, and range ordering
before export; consumers must also check `min <= max`. JSON Schema validates structure,
not cross-field arithmetic.
`status` is `asserted`, `superseded`, or `retracted`. `period` is optional; examples
are `2025-Q4` and `as_of:2025-12-31`. Generate `fact_id` deterministically from
`(fact_key, entity_ref, period, normalized_value)` using an unambiguous canonical
serialization. Consumers must not treat a changed value as the same fact.

A Discrepancy carries the same join coordinates, including optional `period`.
Its `fact_ids` are unique and nonempty. An optional `statements` array holds one
object per compared statement (one per producer, or several for a producer whose
same-date statements disagree), each with `producer`, `as_of`, `unit`, `values` (the statement's
values in step order) and `fact_ids` (the facts those values came from, in the same
order); every id in a statement's `fact_ids` also appears in the record's `fact_ids`.
`numeric_delta`, `sign_conflict`, and `narrative_conflict` require at least two
competing facts; `missing_in_source` may reference a single asserted fact. Severity is `low`, `normal`, or `high`;
thresholds belong to consumer comparison policy. Status is `open`,
`accepted_primary`, `immaterial`, or `resolved`. Every non-open status requires
a nonempty `resolution_note`. The schema does not authorize an actor to resolve
a conflict; analyst permissions remain consumer-owned. Generate a stable
`discrepancy_id` from the join coordinates.

A ThesisClaim groups `claim_id` under `thesis_id`, names nonempty unique
`fact_keys`, and selects `require_primary_source` or
`allow_marketing_only_with_flag`. Its optional `expected_pattern` is `min`,
`max`, `trend_up`, or `absent`; evaluation thresholds remain consumer policy.

A ThesisCheck identifies the same thesis and claim. Verdict is `supported`,
`at_risk`, `contradicted`, or `insufficient_evidence`. The first three require
at least one unique `evidence_id`; insufficient evidence permits an empty list.
`checked_at` is an RFC 3339 timestamp and `trigger_source_id` identifies the
incoming source that caused evaluation.

## Joining tracked variables and evidence

Copy `tracked-variable/v1.ontology_key` exactly to `Fact.fact_key`. Do not replace
it with the producer's `variable_id`, a display label, or a differently spelled
alias. Join on `(fact_key, entity_ref, period)` after explicit identity-alias and
period normalization. An absent period is not a wildcard. Two equal ontology
keys for different funds or periods are not a discrepancy pair.

For example, a tracked variable with `ontology_key: legal.management_fee.rate`
and `entity_ref: fund:synthetic_alpha` joins the synthetic fact fixture. The
Doc-Lineage `fact_key_map` artifact maps each `variable_id` to its original
`ontology_key` and `entity_ref`; it does not infer or silently rewrite identity.

### Canonical discrepancy identity

A discrepancy ID is injective compact JSON of `[fact_key, entity_ref, period_key]`.
The canonical period key is `["quarter", year, quarter]` using the shared
`period_chronology_key` normalizer, or `["raw", exact_label]` for unsupported
periods. For example, `2025Q1`, `2025-Q1`, and `Q1 2025` all yield
`["performance.irr","fund:alpha",["quarter",2025,1]]` for the same fact key and
entity. Quarter aliases and input permutations therefore identify the same
discrepancy; unsupported labels remain distinct and retain their exact text,
including whitespace and characters requiring JSON escaping. The display `period`
is the lexicographically smallest original label in its group and does not define
identity. Values and evidence IDs retain their pairwise associations in input order.

Compatibility: IDs previously serialized the first raw period label. Persisted
review state or links keyed to those IDs need explicit migration/recomputation
from the original fact group; old IDs are not silently treated as equivalent.
Thresholds, grouping rules and thesis verdicts are unchanged.

### Evidence references

`primary_evidence_id` and `evidence_ids` reference separately validated
`evidence-object/v1` records. Importers must verify reference existence, the
fact/claim associations, and primary-document locators. This single-record
schema cannot enforce cross-artifact referential integrity. Preserve evidence
`method`, a present `excerpt` (text or explicit null), and page locators for
paginated sources; an evidence ID alone is not proof of a navigable source.

### Importer latest-statement comparison (manager-mosaic)

The generic join above requires the same normalized `period` on both sides. An
absent period is not a wildcard, so two facts with the same `fact_key` and
`entity_ref` but different reporting dates are not a generic discrepancy pair.

`mosaic-import` applies a separate, documented rule for management-fee
statements: it groups tracked variables by `(entity_ref, ontology_key)`, keeps
each producer's latest statement by greatest `as_of` (ties break on
`document_id`), and compares those latest value lists pairwise. That comparison
does **not** require matching `as_of` dates.

Two comparison modes drive discrepancy output:

| Mode | When it applies | Example |
| --- | --- | --- |
| `same_date` | Compared latest statements share the same `as_of` | Two producers both report 1.75% vs 1.25% on 2025-02-26. |
| `cross_date` | Compared latest statements use different `as_of` dates | One producer reports on 2025-02-26 and another on 2025-01-23. |

Unequal comparable statements are flagged under the modes where the numeric
comparison fails. A single `numeric_delta` discrepancy lists `comparison_bases`
with `same_date`, `cross_date`, or both, and carries each producer's original
`as_of`, values, and linked fact IDs. The render-store thesis names the mode
(for example, `Sources differ in cross-date comparisons.`). Equal latest
statements agree across dates and do not emit a numeric discrepancy solely
because the dates differ. Different `entity_ref` values or different
`ontology_key` values are never compared; a single import batch must not mix
unrelated funds.

## Manifest and delivery

`artifact-manifest/v1` adds `tracked_variables` and `mosaic_bundle` to its `kind`
enum. Existing kinds and path/hash rules are unchanged. A tracked-variable
artifact uses `tracked_variables`; a consumer-defined bundle containing these
records uses `mosaic_bundle`. This schema validates each contained record, not a
bundle container. The consumer owns its bundle layout and reference checks.

The schema and this specification are distributed from the Workflows root via
`.github/sync-manifest.yml` (`source_tree: root`), matching the existing backplane
contract delivery. No template-owned duplicate schema is maintained.

## Consumer validation

Declare `mosaic-core/v1` in an active consumer registry entry's `ingests` list
and pass one record to `scripts/validate_run_contract.py`. The production
validator checks all four record types and enforces `checked_at` date-time
format. In a consumer checkout, install the standalone validator dependencies
explicitly: `python -m pip install jsonschema rfc3339-validator rfc3986-validator`.
The consumer's `.[dev]` extra does not necessarily include them. The Workflows
source development environment and reusable backplane conformance workflow
provide these dependencies separately. The RFC 3339 checker is required, not
an optional validation step. Existing satellite schema validation behavior is
unchanged.

## Workflows source validation evidence

The synthetic fixtures and tests below live in the
[Workflows source repository](https://github.com/stranske/Workflows), not in
consumer checkouts. From a Workflows checkout, run
`python -m pytest tests/contracts/test_backplane_schemas.py tests/contracts/test_validate_run_contract.py -q`; the named
acceptance gate is `test_mosaic_core_fixture_validates`. Negative tests exercise
discriminators, versions, empty join keys, evidence requirements, resolution
notes, and the additive manifest kinds with path rejection. Consumer-path tests
exercise the production validator for each fixture, a malformed Fact, and
invalid ThesisCheck timestamps.

Deliberate break: set `fact_key` to `""` in `valid_mosaic_fact.json`, run
`python -m pytest tests/contracts/test_backplane_schemas.py::test_mosaic_core_fixture_validates -q`,
observe failure, restore the fixture, and observe success. Record that transcript
in the implementation PR. `test_manifest_path_rejects_traversal` must also pass.
