# Interoperability Standards

Standards for the investment-tool repositories and for any new repository that will exchange data with them.
Version 1.2, 2026-12-05. Owner: stranske/Workflows.

## How to read this document

**Purpose.** The products of one repository should be usable by another without hand-written glue. These rules
say what "usable" means, how a machine checks it, and how to plan new work so it stays true.

**Who it applies to.** The nine investment-tool repositories (Manager-Database, Inv-Man-Intake, Pension-Data,
Portable-Alpha-Extension-Model, Trend_Model_Project, Counter_Risk, Doc-Lineage, Deliverable-Render,
Manager-Mosaic) and any new repository meant to exchange data with them. Workflows is the home of the shared
files. The other repositories (Travel-Plan-Permission, learning-management-system, Orchestrator, lanes,
Template, Ready) are outside the scope; Parts D and E are still good practice for them.

**Status of the rules.** Each rule marked Checked names the check a script can run. A rule marked Advice cannot be checked by a script; no level depends on it. The self-check (scripts/interop_self_check.py) reports levels 0 to 2; Level 3 is measured by scripts/interop_status.py; Level 4 is not measured yet.

**The rules arrive in stages.** A long rule book written before one join passes would repeat the January
mistake. "Which rules apply when", below, lists the small set that applies to the first path and what brings in
each later set.

**Evidence.** Evidence sentences state what was measured on 2026-12-02 on synthetic sample input; the measurement documents are not part of this repository.

**What already exists.** Workflows holds a set of contracts: `run-contract/v1`, `artifact-manifest/v1`,
`evidence-object/v1`, a fact record (`tracked-variable/v1`), a reader-side fact and discrepancy record
(`mosaic-core/v1`), identity and document-identity conventions, producer, consumer and bridge roles, a validator
and a participant registry. These standards keep all of them and add no record type where one exists. They add
the layer underneath (shared meaning) and the layer above (a second repository proving it can read the output),
and they turn the status of each repository from a value someone types into a value a script measures.

## Roles and conformance levels

The existing contract gives each repository a role. A **producer** writes run folders. A **reader** (the
contract's "consumer") takes them in. A **bridge** does both. Levels describe producers. A reader is described
by its joins.

**Producers.** A producer has the highest level it meets. Each level includes the ones below.

| Level | Name | What is true | Measured by |
|---|---|---|---|
| 0 | Runs unattended | One command, installed with the package or run as a Python module, takes its inputs and an output folder, needs no screen and no person, and gives the same output for the same inputs | Reference run in CI, run twice, data-product hashes equal |
| 1 | Describes its run | The output folder holds a run record and a manifest that pass the shared validator | Validator on the reference run |
| 2 | Speaks the dictionary | Every data product in the manifest follows a named profile, uses admitted terms and their units, and uses canonical identifiers | Self-check on the reference run |
| 3 | Joined | At least one reader's join test passes on this producer's real reference output | Join test in the reader's CI |
| 4 | In a recipe | The producer is a step in a recipe that ends in a deliverable whose figures link to source pages | Recipe run in CI |

**Readers.** A reader is described by `joins passing / joins declared`. A join is one (producer, reader, data
product) combination (F3). A bridge has a level and a joins figure.

**"Brought up to specification"** means: a producer at Level 2; a reader with every declared join passing.
"Integrated" means a producer at Level 3 or higher.

**A level is a label, not a gate.** It is computed from the checks in Part F. No level blocks a merge.

## Which rules apply when

| Stage | Applies when | Rules |
|---|---|---|
| 1 | From the first path (the management fee: Doc-Lineage and Inv-Man-Intake into Manager-Mosaic, then Deliverable-Render), to the five repositories on it | A1–A5, A8, A9, A12, A13, A16; B1, B5–B10; C1, C2, C4, C5, C6; D2, D3, D4, D6; E3, E5; F1–F3, F5–F10; G1–G3, G7 |
| 2 | When the returns join and the identity join are declared | A6, A7, A10, A11, A14, A17; B2, B3, B4; C3 and the candidate profiles in C4; F4 |
| 3 | When three joins pass on real documents | A15; D1, D5, D7, D8, D9; E1, E4; H2 |
| Advice | Always, never checked | E2, E6, E7, E8; G4–G6; H1, H3–H5; Part I |

A Stage 2 or Stage 3 rule is not checked before its stage. The status file prints the stage in force.

---

## Part A — Shared definitions

The existing contracts fix the shape of a record. They do not fix what the values mean. Part A does.

**A1. One dictionary, one home.** *Checked.* A single machine-readable file in Workflows
(`docs/contracts/dictionary/terms.json`) lists every term that crosses a repository boundary. Each entry has: the
key, a one-sentence definition, the value type, the canonical unit, the sign, the kinds of entity it can
describe, whether it is a point-in-time term or a period value, whether it may be stepped, and the names each
repository uses for it internally (aliases). The term key is the value of `ontology_key` in a fact record and of
`fact_key` in `mosaic-core/v1`. The file carries a version and travels by the existing template sync, as the
validator does today; every run record states the dictionary version it used. *Check:* every term used in a data
product exists in the dictionary. *Evidence:* the management fee is `legal.fees.management_rate` in Doc-Lineage,
`terms.management_fee` in Inv-Man-Intake and `fees.management_fee_rate` in Manager-Mosaic; of 16 fact keys in
three producers' real output, none is in the reader's 20-key list (measured 2026-12-02).

**A2. Term keys.** *Checked.* Lower-case ASCII, `domain.name`, words joined by underscores, for example
`fees.management_fee_rate`. One prefix per subject (`perf.` for performance, not also `performance.`). A
repository keeps its own internal names; it translates at the boundary using the alias table.

**A3. A term enters the dictionary when a join needs it.** *Checked.* The request names the producer and the
reader. The dictionary is not a general ontology and is not filled in ahead of use. Appendix A lists one
admitted term and the candidates. *Check:* each entry records the join it was added for; the status file prints
terms that have waited more than 60 days for a passing join.

**A4. Dates and times.** *Checked.* Dates are `YYYY-MM-DD`. Timestamps are UTC, written with a trailing `Z`.

**A5. Time on a fact.** *Checked.* A point-in-time fact carries `as_of`. A period value carries `period_end` (a
date) and `frequency`, one of `D`, `W`, `M`, `Q`, `A`. The existing `period` string may travel as a label; it is
not the join key. Two join rules follow from the dictionary entry:

- a **term of an agreement** (a fee rate, a notice period) is compared as the latest statement from each
  source, whatever their dates. `as_of` is the document's effective date, or its date if none is stated;
- a **period value** (a return, a funded ratio for a year) is compared only on equal `period_end` and
  `frequency`.

*Evidence:* Pension-Data writes `FY2024`, Manager-Mosaic parses only quarter labels and otherwise needs the two
strings to be identical, Inv-Man-Intake and Counter_Risk use dates, Doc-Lineage writes no period for a fee
(measured 2026-12-02). An agreement dated 2024 and an update dated 2026 would never be compared today.

**A6. Returns.** *Checked, Stage 2.* A return, and every statistic computed from returns, carries `return_basis`
and `currency`.

**A7. Annualisation.** *Checked, Stage 2, by the vectors in F4.* A window shorter than one year is never
annualised; its return is cumulative (GIPS 2020). Periods per year come from the frequency: D 252,
W 52, M 12, Q 4, A 1, and the output records the frequency used. *Evidence:* Manager-Database fixes four periods
a year in code, Inv-Man-Intake fixes twelve; the same 24 numbers give an annual return of 7.98% in two
repositories and 2.59% in a third (measured 2026-12-02).

**A8. Rates, shares and weights.** *Checked.* In exchanged data these are decimal fractions: 0.01 means 1%. They
may be above 1 or below 0 where the term allows (a funded ratio of 1.05, a short weight of −0.2). No function at
a boundary may guess the scale from the size of the number; the unit is stated. *Evidence:* Pension-Data's
`to_ratio` divides by 100 only when the value is above 1.0, so a 0.75% fee written as `0.75` becomes 75%;
Doc-Lineage writes fees as percent, Manager-Mosaic stores basis points, three other repositories use decimals
(measured 2026-12-02).

**A9. Facts taken from documents carry both forms.** *Checked.* The value as the document states it, with its
unit (`as_reported_value`, `as_reported_unit`), and the value in the term's canonical unit (`value`, `unit`).
Readers compare `value` only. A stepped term (a fee of 1.75% during the commitment period and 1.25% after) is
one fact per step, in order, each with `step` (0, 1, …) and `step_label` as the document states it; readers
compare step with step. *Evidence:* Pension-Data already carries both forms (`6.8 percent` and `0.068 ratio`);
given both numbers without units, the reader flags a false discrepancy (measured 2026-12-02). Inv-Man-Intake emits
the string `'1.25%'`. Doc-Lineage's sample fee is a two-step schedule.

**A10. Money.** *Checked, Stage 2.* An `amount` in single units of the currency, with an ISO 4217 `currency`.
The scale the document used stays in `as_reported_unit` (for example `million_usd`). *Evidence:* Portable-Alpha
works in millions, Pension-Data normalises to units, Manager-Database stores the filed 13F value as `value_usd`
with no scaling (`etl/edgar_flow.py:262`; filings before 2023 report thousands), Counter_Risk records no
currency or scale.

**A11. Confidence.** *Checked, Stage 2.* `confidence` is a number from 0 to 1 and means confidence in an
extraction or a match. A statistical level (for example 95% for value at risk) is named `confidence_level`.
*Evidence:* Manager-Database uses both a number and the strings `low`/`high`; Portable-Alpha uses `confidence`
for the tail level.

**A12. Pages.** *Checked.* `page_index` counts from 0. `page_number` counts from 1. In `evidence-object/v1`,
`locator.page` is a page index, as the contract text already says. *Check:* each reference input ships a small
expected-pages file that names a few facts and the page index each is on; the self-check compares. A check on
the first page alone would not work, because the first page of a real report is often a cover. *Evidence:*
Pension-Data, the one repository registered as conformant, writes one-based numbers into this field; Doc-Lineage
and Inv-Man-Intake write zero-based; the validator accepts all three; Deliverable-Render adds one when it builds
the link, so a Pension-Data citation would open one page late (measured 2026-12-02).

**A13. Missing values.** *Checked.* A missing value is `null` with a `status`: `asserted`, `inferred`,
`not_disclosed`, `not_applicable` or `unknown`. No sentinel numbers, no `"N/A"` strings, no `NaN` in JSON. A row
is never dropped silently. A tool that counts dropped rows writes the count, and a zero means it counted and
found none. A tool that does not count leaves the field out, and the status file prints `not measured`.

**A14. One definition per metric.** *Checked, Stage 2, by the vectors in F4.* Each metric term has one formula,
written in the dictionary. A repository that computes a variant publishes it under a different term. The
proposed definitions follow what most of the repositories already compute; where they split, the textbook form
is used.

| Term | Definition (r = periodic returns, N periods, P periods per year) | Who differs today |
|---|---|---|
| `perf.annual_return` | (product of (1 + r))^(P/N) − 1 | Manager-Database fixes P = 4, so monthly data gives 2.59% where the others give 7.98% |
| `perf.annual_volatility` | sample standard deviation of r (divisor N − 1) × √P | Trend's rolling risk module uses divisor N |
| `perf.sharpe_ratio` | mean(r − rf) ÷ sample standard deviation of (r − rf) × √P; rf per period | Trend uses the geometric annual return on top; Inv-Man-Intake takes an annual rf; Manager-Database annualises with P = 4 (0.38) |
| `perf.sortino_ratio` | mean(r − target) × P ÷ (√(sum of min(0, r − target)² ÷ N) × √P) | Trend uses the sample deviation of the negative months only |
| `perf.max_drawdown` | largest fall from a running peak, as a positive fraction; wealth starts at 1 before the first return | Portable-Alpha returns a negative number; Trend starts wealth after the first return |
| `perf.tracking_error` | sample standard deviation of (r − benchmark) × √P | none found |
| `perf.information_ratio` | mean(r − benchmark) × P ÷ tracking error | Trend's portfolio stage passes the risk-free series as the benchmark (`stages/portfolio.py:236`) |
| `risk.value_at_risk` | the (1 − level) quantile of r, linear interpolation, as a signed return | — |
| `risk.cvar` | mean of the returns at or below that quantile | Portable-Alpha uses the lower quantile and a strict tail |
| `conc.hhi` | sum of squared weights, weights being absolute exposures scaled to sum to 1 | Pension-Data does not rescale |

`perf.annual_volatility` uses the sample deviation (N − 1), as Morningstar does; GIPS allows N or N − 1.

Sign rule: a quantity named as a loss (drawdown) is a positive size; a quantity defined as a return (value at
risk, conditional value at risk) keeps the sign of the return. The dictionary entry states the sign, so no reader
has to infer it. *Evidence:* one series through four repositories gives a Sharpe ratio of 0.62, 0.67 and 0.38, a
Sortino ratio of 0.77 and 0.95, and a maximum drawdown of 0.05, 0.10 and −0.10 (measured 2026-12-02).

**A15. Warnings.** *Checked, Stage 3.* A warning is `{code, severity, message, context}`. `code` is upper-case
with underscores (`MISSING_NOTIONAL`). `severity` is `info`, `warning` or `error`. This waits for Stage 3 because
checking it now would fail both producers that pass today. *Evidence:* the six producers use four code styles
and three severity vocabularies; Inv-Man-Intake writes the same string as code and message.

**A16. Version strings.** *Checked.* Every schema, profile and record is named `name/vN`.

**A17. Computed values.** *Checked, Stage 2.* A value computed from other facts has `evidence.method` `computed`,
cites its input facts by `evidence.locator.fact_refs` (each matching a `variable_id` in the input `fact-set/v1`
file), and sets `document_id` to `document:` plus the SHA-256 of the input fact file's bytes. Its producer's
expected-pages file names that input file with `computed_from` (a relative path inside the run folder) in place
of `page_index`. *Check:* the self-check validates the `computed_from` file as `fact-set/v1`, hashes it against
`document_id`, and verifies that every `fact_refs` entry exists in that file.

## Part B — Identity

The existing identity conventions in Workflows define the identifier format, a closed list of entity types and
which repository is the authority for each type. Part B keeps them and adds what the measurements show is
missing: one way to turn a name into an identifier, published maps, and a check.

**B1. Format.** *Checked.* A canonical identifier is `<type>:<key>`, lower-case, matching the fleet pattern
`^[a-z0-9_]+:[a-z0-9][a-z0-9_.:-]*$`. New keys join words with underscores. Types are the six in the conventions
(`manager`, `fund`, `pension`, `provider`, `person`, `strategy`). Adding a type is a change to the conventions
in Workflows, made when the first product needs it. *Evidence:* Pension-Data's internal identifiers contain
spaces, Counter_Risk's have no type, Trend uses hyphens where others use underscores, and Trend's fallback
`unknown:Mgr 01` breaks the pattern (measured 2026-12-02).

**B2. Registry numbers first.** *Checked for form only, Stage 2.* Where a public identifier exists, use it:
`manager:cik_0001067983`. A name-based key is the fallback. Manager-Database's reference run already does this.

**B3. One name normaliser.** *Checked, Stage 2, by vectors.* Name-based keys come from one function in one small
shared module in Workflows. Its test vectors include `Summit Arc Advisors, LLC`, `SUMMIT ARC ADVISORS L.L.C.`,
`Summit-Arc Advisors`, `The Summit Arc Advisors Inc.` and a name with an ampersand, which must give one key.
Repositories keep their own matching logic for finding candidates; the exported key comes from the shared
function or from a published map. The existing contract says there is no shared Python package; this rule
changes that for one function, because six local ones disagree. *Evidence:* six normalisers in five repositories
give five different keys for the first spelling, and none gives one key for the first three (measured 2026-12-02).

**B4. Every repository that creates identifiers publishes an identity map.** *Checked, Stage 2.*
`identity-map/v1`: entity type, publisher, and entries with the canonical identifier, aliases, the repository's
native keys, and identifiers it replaces. Workflows gains the schema, which is missing today. *Evidence:* only
Pension-Data emits one; a reader used it to turn `plan_id CA-PERS` into `pension:ca_pers` with no guesswork
(measured 2026-12-02).

**B5. Unresolved is a value.** *Checked.* An entity that cannot be resolved is exported as
`<type>:unresolved_<slug>`. It is never dropped and never exported as a raw label.

**B6. Nothing internal leaves.** *Checked for known cases.* No database row number, list position or file path
is exported as an identifier. *Evidence:* Manager-Database's reference run exports `manager_id: 1`;
Inv-Man-Intake names a document `pkg_pdf_mixed_001:doc:0`.

**B7. Documents.** *Checked.* A document's identity is the SHA-256 of its bytes. In a fact record `document_id`
is `document:<hash>`, as `tracked-variable/v1` already says. In an evidence object `source_id` is the bare
64-character hash, as the document-identity convention says and Doc-Lineage already writes. Both hold the same
hash, so two repositories that processed the same PDF can match it by comparing strings. *Evidence:*
Inv-Man-Intake holds the hash in `metadata.json` but writes a positional name into its evidence; Pension-Data
uses a 16-character prefix inside a longer string. The same PDF processed by Doc-Lineage and Inv-Man-Intake
could be matched only by opening a second file (measured 2026-12-02).

**B8. Evidence and fact identifiers.** *Checked.* `evidence_id` is unique within a run folder; readers treat it
as an opaque string and never parse it. `fact_ref` in an evidence object names the fact it supports: that
fact's `variable_id`. A reader keeps the upstream `fact_ref` and does not require it to match its own storage
layout. *Evidence:* three producers, three formats for each (measured 2026-12-02); Deliverable-Render rejects any
evidence object whose `fact_ref` is not its own store location (`store/validate.py:133`).

**B9. Run identifiers.** *Checked.* A run's `run_id` is derived from the hashes of its inputs and its config
(and its seed, if it uses random numbers). The code version is recorded under provenance, not in the
identifier, so a change that does not alter the output does not alter any hash. *Evidence:* Trend, Doc-Lineage,
Manager-Database's reference run and Pension-Data's pilot already derive it; Portable-Alpha and Counter_Risk use
the clock, Inv-Man-Intake a random number.

**B10. Text basis and supersession.** *Checked.* Each document a producer reads is recorded with `text_basis`
(`native`, `ocr` or `mixed`) and the count of pages that yielded text, using the fields the document-identity
convention already defines. A fact or a document that replaces an earlier one says so (`supersedes_variable_id`
on a fact, `supersedes` on a document), and a reader sets superseded facts aside before comparing. Without the
first, a scanned document reads as "fee not stated". Without the second, an amendment reads as a discrepancy.
*Evidence:* the owner's answers of 4 September record that a text-recognition pass recovered more than 20
documents and 500 pages that earlier analyses had skipped without notice.

## Part C — Data products

**C1. Exchange happens through data products.** *Advice on the reading side; checked on the writing side by the
manifest.* A data product is a file listed in the manifest with a named profile, a path and a hash. A repository
reads another repository's data products and nothing else: not its database, not its internal files, not its
Excel report. This governs exchange between repositories. A tool may still read Excel or Word files that people
wrote.

**C2. File formats.** *Checked.* Tables are CSV in UTF-8 with a header row, ISO dates, a point as the decimal
mark and no thousands separators. Nested records are JSON, one object per file. Excel, PowerPoint, Word, HTML
and PDF files are deliverables for people.

**C3. Every deliverable that another repository needs has a data twin.** *Checked, Stage 2, when a join names
the product.* If numbers exist only inside a workbook or a slide, they are not exchanged. *Evidence:*
Counter_Risk's replay writes six workbooks and a presentation and no data file; Portable-Alpha's results are 81
sheets of one workbook; Trend writes `analysis_metrics.csv` with no name or identifier column, so a reader
cannot tell which manager a row describes (measured 2026-12-02).

**C4. Profiles.** *Checked.* A profile is a named field list or JSON schema kept in Workflows. A profile is
admitted when a join needs it. Only the first row below is admitted now. The others are candidates for the joins
named in the first path (the management fee: Doc-Lineage and Inv-Man-Intake into Manager-Mosaic, then Deliverable-Render), and are admitted with those joins.

| Profile | One row is | Producers | Readers | State |
|---|---|---|---|---|
| `fact-set/v1` | a file holding a list of `tracked-variable/v1` fact records with typed values | Doc-Lineage, Inv-Man-Intake, later Pension-Data and Manager-Database | Manager-Mosaic | Admitted |
| `evidence-object/v1` | one source location and excerpt | all document readers | Manager-Mosaic, Deliverable-Render | Exists |
| `mosaic-core/v1` | a reader-side fact or discrepancy | Manager-Mosaic | Deliverable-Render | Exists; gains a unit |
| The render store (C6) | what a renderer needs for one deliverable | Manager-Mosaic, Inv-Man-Intake | Deliverable-Render | Admitted with the first path |
| `returns-series/v1` | one return for one entity and period | Inv-Man-Intake, Trend | Trend, Portable-Alpha | Candidate |
| `metric-set/v1` | one computed metric for one entity and window | Trend, Portable-Alpha, Inv-Man-Intake | Manager-Mosaic, Deliverable-Render | Candidate |
| `holdings/v1` | one position or exposure of one holder at one date | Manager-Database, Pension-Data, Counter_Risk | Manager-Mosaic | Candidate |
| `identity-map/v1` | one entity and its aliases | every repository that creates identifiers | every reader | Candidate |
| `document-registry/v1` | one document: hash, key, type, date, page count, text basis | Doc-Lineage, Inv-Man-Intake, Pension-Data | Deliverable-Render | Candidate |

`fact-set/v1` is not a new record. It is a container, needed because the validator checks one object per file
and rejects the bare list Doc-Lineage writes today (measured 2026-12-02). The fact record inside keeps its existing
field names; the typed value fields are added, which the schema allows within version 1. Field lists are in
Appendix B.

**C5. Every row says who and when.** *Checked.* A fact carries an `entity_ref` and the time fields of A5. A fact
taken from a document carries its evidence. *Evidence:* Inv-Man-Intake's extracted fields carry no entity and no
date; the entity appears only at run level (measured 2026-12-02).

**C6. One store format.** *Checked.* The structured store read by Deliverable-Render is the format used by the
work-side communication tool (`fund`, `periods`, `entries`, `themes`, `documents`, `gaps`). It gets a version
field and a schema in Workflows, and Manager-Mosaic writes the same one. *Evidence:* each repository's own valid
store fails the other's validator, with 5 and 11 violations (measured 2026-12-02).

## Part D — The run folder and its records

**D1. Layout.** *Checked, Stage 3.* One run writes one folder holding `run.json`, `manifest.json`, the data
products, the evidence files and the deliverables. Paths inside the records are relative to the folder; a
renderer resolves them against a document root given at render time, so no machine-specific path is stored. The
evidence files keep the names the validator looks for today (`evidence-….json`). Sorting files into fixed
subfolders waits for Stage 3 and is not required: moving files in producers that pass today would break their
tests for no gain in exchange. *Evidence:* manifests from Trend, Portable-Alpha, Counter_Risk and Pension-Data
record paths under the user's home directory; Deliverable-Render requires absolute document paths
(`store/communication.py:43-46`).

**D2. Run record.** *Checked.* `run.json` passes `run-contract/v1`. A repository may keep its own run record
beside it. *Evidence:* three of six registered producers pass today; Trend's own envelope has 35 violations,
Portable-Alpha's 16, Counter_Risk's 20 (measured 2026-12-02).

**D3. Manifest.** *Checked.* `manifest.json` passes `artifact-manifest/v1`. Naming the profile on each entry is
added with Stage 3.

**D4. Status tells the truth.** *Checked for the reference run.* `success` means the run produced its main
result. A run that finished without it is `partial`. Each producer names its main result once, in its reference
configuration, so the check has something to look for. *Evidence:* Inv-Man-Intake's reference run reports
`success` while its score is null and performance is unavailable.

**D5. Provenance.** *Checked, Stage 3.* The record gives the code version (a commit or a package version), the
Python version, the hash of each input, and the seed where the tool uses random numbers. `unknown` is not
allowed in a reference run. *Evidence:* Trend, Portable-Alpha and Pension-Data write `unknown` when run outside
a git checkout.

**D6. Determinism.** *Checked.* The same inputs and config give the same data-product hashes. Wall-clock times
appear only in `run.json`.

**D7. Data zone.** *Checked, Stage 3.* The record carries `data_zone`, one of `public`, `synthetic`, `standard`,
`confidential` or `restricted`. The last three are the January zones; `public` and `synthetic` sit below
`standard`. A run's zone is the most restrictive among its inputs. A reader refuses an input above its
configured zone. This is a label check, not access control: who may open a run folder is decided by the
permissions of the folder it sits in, and a `restricted` run must not be written where people without that
permission can open it. Names already used inside repositories (Pension-Data's `fixture` and `proprietary`, for
example) are translated at the boundary.

**D8. Data quality.** *Checked, Stage 3.* The record counts dropped rows and coerced rows and lists warnings in
the A15 form. A13's rule applies: a count is written only by a tool that counts.

**D9. Self-description.** *Checked, Stage 3.* The command has a `describe` action that prints its inputs, the
profiles it reads and writes, and its data zones. Portable-Alpha's `pa describe` is the model.

## Part E — Code design

**E1. One unattended command per capability.** *Level 0 checks the essentials; uniform flag names are Stage 3.*
No screen, no prompt, no network unless fetching is the tool's job, exit code 0 only on success, inputs and an
output folder given as arguments. It must also run as `python -m <package>…` from a full interpreter path,
because on the work computer Python is not on the command path and shell scripts do not run. *Evidence:* seven
of the nine repositories have an installed command today; Manager-Database's reference run is a script, and
Manager-Mosaic is a library with no command.

**E2. Config is a validated model.** *Advice.* Unknown keys are rejected.

**E3. One boundary module.** *Checked by presence.* A package named `interop` (or the existing `emit`) is the
code that knows the shared contracts. It turns native results into data products and data products into native
inputs. Unit conversion for export, identifier creation for export and term translation happen there.
*Evidence:* Pension-Data and Inv-Man-Intake already have an `emit` package; both pass the validator.

**E4. Shared code is pinned, never reached into.** *Checked, Stage 3.* A repository does not import another
repository's modules by path or from an unpinned source. Shared behaviour is one of two things. It is a
producer's own library, pinned by tag or commit, as Doc-Lineage is in Inv-Man-Intake and Pension-Data today. Or
it is a small helper in Workflows: the name normaliser, the identifier helpers and the record writer, which use
the standard library only and travel by the template sync until a second shared function justifies a package.
The validator keeps its existing third-party dependencies. *Evidence:* the pinned pattern already works:
`stranske_pdf_extract`, pinned by tag, is imported by four repositories.

**E5. Readers validate first.** *Checked by the join test's altered-input case (F5).* A reader checks the
manifest, the profile and its version before use, and fails with a message that names the file, the row and the
rule. A version it does not know is refused, not guessed at.

**E6. Calculations are pure functions.** *Advice.* Metric and scoring code takes values and returns values, so
the vectors can test it.

**E7. Model steps are recorded and bounded.** *Advice.* A step that uses a language model records the model and
the prompt version and marks its output `method: llm`. A number produced by a model enters a data product only
with an evidence object pointing at its source. A model step sends only the excerpt it needs.

**E8. Do not build a second one.** *Advice.* Before writing a parser, normaliser, metric, manifest writer or
renderer, check the shared helpers and the other repositories. An agent working in one repository cannot see the
others, so the agent instructions synced to each repository list what already exists and where. *Evidence:* PDF
text extraction is written separately in five of the nine repositories, a model-client wrapper in six, a
manifest writer in seven and a period-label parser in seven (measured 2026-12-02). Four of those repositories
also pin the shared PDF extraction package, so a shared package existing is not enough: Manager-Database pins
it and still carries its own PDF decoder for UK filings (`adapters/uk.py:139`).

## Part F — Verification

**F1. Reference run.** *Checked.* Each producer has one reference-run entry point that builds a run folder from
committed sample input in under two minutes: an installed command or a Python module. The synced conformance job
(`.github/workflows/backplane-conformance.yml`) invokes an executable scripts/emit_reference_run.sh when present;
that conventional name stays valid as a one-line wrapper for CI. CI runs the reference run on every change to
exported code. *Evidence:* three producers have one today; all eight commands
measured finish in under 20 seconds.

**F2. Producer self-check.** *Checked.* CI runs the shared validator on the reference run: run record, manifest,
each product against its profile, terms in the dictionary, identifiers against the pattern, the expected pages
(A12), and a second run with equal hashes.

**F3. Join test in the reader.** *Checked.* The reader's CI checks out the producer at a pinned commit, runs the
producer's reference run in its own environment, runs the reader's own code on the result and asserts a stated,
non-empty result (for example "one fact group holds values from two sources"). The pin is a commit hash in a
file. The pin-raising scheduled job is `maint-94-interop-refresh-pins.yml` in Workflows (Maint 94). Workflows
delivers it through `.github/sync-manifest.yml` to the readers `stranske/Deliverable-Render` and
`stranske/Manager-Mosaic`; each runs it on a weekly schedule, refreshes pinned upstream run folders at upstream
`main`, and opens or updates one compatibility pull request per reader when those pins drift, so a producer
change shows up as a failing pull request in the reader. What is delivered and scheduled today is the workflow
file, the weekly run, upstream run-folder regeneration, and compatibility pull request open or update.
*Evidence:* Travel-Plan-Permission already tests against
trip-planner at a pinned commit and the join passes on `main`; among readers with a pinned producer join,
`stranske/Travel-Plan-Permission` still raises that pin by hand and the fleet's dependency bot has no rule for
such files, while `stranske/Deliverable-Render` and `stranske/Manager-Mosaic` rely on Maint 94 instead of hand
updates. Among the investment tools, every cross-repository test uses data written by hand in the reading
repository.

**F4. Conformance vectors.** *Checked, Stage 2.* Workflows holds input series and expected values for each A14
metric and each B3 name. Each repository's CI runs its own functions on them through a small adapter in its
boundary module. A repository that does not compute a metric skips that vector and the status file says so.

**F5. A test must be able to fail.** *Checked.* Each join test includes a case in which the upstream file is
altered in a named way (a unit changed, an identifier renamed, a page shifted) and the reader refuses it or
reports the difference.

**F6. Status is measured.** *Checked.* A script builds `interop-status.json` from CI results: each producer's
level, each reader's joins passing out of joins declared, how many of those ran on real documents, the age of
each pin and the date of each reference run. It takes its list of repositories and roles from the participant
registry and replaces that file's hand-set `status`. The existing health sweep runs it; no new scheduled job is
added. No one edits its output. *Evidence:* the registry lists two producers as emitting or conformant; three
pass the validator today, and the repository it calls conformant has the page defect. The file was last updated
on 4 November.

**F7. No silent passes.** *Checked.* A check that could not run reports `not measured` with the reason and
counts as not passing. Zero is printed as zero. *Evidence:* the synced conformance job passes in 11 repositories
that have no emitter, logging "No emitter wired yet"; the validator reports `conformant: true` together with
`skipped: true` for a repository the registry marks as planned.

**F8. Checks stay local, and a stale pin does not count.** *Checked.* A producer's CI fails only on its own
output. A reader's failing join test fails the pin-raising pull request, not the reader's main branch and not
the producer. A join whose pin is more than 30 days behind the producer's `main` is printed as `stale` and is
not counted as passing. Without that, a join would stay green on an old commit after the producer had broken
it. An unreachable upstream is reported as `not measured`.

**F9. No recurring human step.** Every check above is a script. Nothing in these standards asks for a review, an
approval or a label.

**F10. Every check says what clears it.** These standards add five things that can hold something back or go
quiet. Each names what clears it, shows that the clearing step can run while the check is failing, and prints
the count that is blocked beside the count that can be cleared now.

| Check | What it holds back | What clears it | Can that run while it is failing? | What the status file prints |
|---|---|---|---|---|
| Join test (F3) | Only the pull request that raises the reader's pin | When that pull request fails, the reader's CI opens one issue, named for the failing assertion, in the repository whose output changed. The existing lanes carry it, and the pin pull request re-runs after the fix | Yes. The reader's main branch stays on the old pin and stays green; the producer is not held | `joins passing 3 / declared 4; failing 1 (open pin pull request 1, open fix issue 1)`. With none declared it prints `0 / 0`, never `not measured` |
| Stale pin (F8) | The join's place in the passing count | The scheduled pin job. One constant, 30 days, is read by both the job and the status script | Yes. The job does not depend on the join passing | `stale 1 (Trend on Inv-Man-Intake, 41 days, open pin pull request: yes)`; `stale 0` when none |
| Dictionary copy behind | A join test that meets a term its copy of the dictionary does not hold | The template-sync pull request in that repository, merged by the existing sync automation | Yes | `dictionary copies behind 1 (open sync pull request 1)`; `0` when none |
| A check that could not run (F7) | Counts as not passing for the level | The check running once | Yes | `not measured: <reason>`, kept apart from a measured zero |
| A term waiting for its first join (A3) | Nothing. Information only | The join that named it passing, or the term being withdrawn | Yes | `terms waiting more than 60 days: 0` |

## Part G — Ongoing development in a repository at specification

**G1. Additive changes stay in the version.** *Checked.* A new optional field is allowed within `vN`.

**G2. Changes of meaning.** *Checked from the first declared join.* Before any reader has declared a join on a
product, its producer may correct it in place within `vN`: no other repository's test depends on it yet.
From the first declared join on, renaming or removing a field, or changing a unit, a sign, a page
base or an identifier format, creates `vN+1`. The producer does not write both versions. The reader stays on its
pinned commit until its own pin pull request, which carries the reader's change, passes. Run folders already on
disk keep their version, and a reader refuses a version it does not know (E5).

**G3. A new output for another repository names its reader.** *Checked by the status file.* The issue that adds
the product names the reader and has a paired issue in the reader's repository for the join test. An output
with no reader is a deliverable for people and is not listed as a data product.

**G4. A new concept starts in the dictionary.** *Advice.* The order is: the term in Workflows, the producer, the
reader. That is three pull requests for a new term, and the status file shows the term as waiting until the
third merges.

**G5. A changed metric is a new term or a new vector.** *Advice.* Never a silent change of a published number.

**G6. Issues say what they touch.** *Advice.* An issue that changes exported data has an "Interoperability"
line: none, changes product X, or new product with reader Y. The agent instructions synced to each repository
point to these standards and to the self-check command, so an agent working from an issue meets them without
being told.

**G7. Regenerate the reference run in the same change.** *Checked by F2.* The committed sample input and the
reference entry point change together with the code. Reference output is built in CI, not committed.

## Part H — New repositories

**H1. A design note before code.** *Advice.* It answers: the purpose and the main user journey; the products it
reads (profile, producer); the products it writes (profile, named reader); dictionary terms it uses and
proposes; entity types it creates and which repository is the authority; where it must run (the work computer
has local Python and Office and nothing hosted); its data zones; and the day-one path.

**H2. Start from the template.** *Stage 3.* The Template repository does not carry interoperability scaffolding
today. At Stage 3 it gains the boundary module, the reference-run entry point, the `tests/interop` folder and
the CI job, taken from the repositories that passed the first three joins.

**H3. Day one is one product read by one reader.** *Advice.* The thinnest path that produces a real result in
another repository comes before any second feature.

**H4. Reuse a profile and a store.** *Advice.* A new format needs a reason an existing one cannot meet.
*Evidence:* Manager-Mosaic and Deliverable-Render were created on the same day (4 September 2026) for adjoining
jobs and now hold two incompatible versions of one store.

**H5. Targets.** *Advice.* A producer reaches Level 1 before its second feature and Level 3 before it is
described as integrated.

## Part I — Planning checklist

*Advice.* For a design note or an issue that touches exported data:

1. Which data product does this change or add, and under which profile?
2. Who reads it? Name the repository and the join test.
3. Which dictionary terms does it use? Are any new?
4. Which entities does it name, and where do their identifiers come from?
5. What time does each fact carry, and is it a term of an agreement or a period value?
6. What are the units, and is anything converted? Where?
7. Does each fact from a document carry evidence with a zero-based page, and is the text basis recorded?
8. Is the change additive, or is it a new version?
9. Does the reference run still take under two minutes and give the same hashes twice?
10. What will the status file print when this works, and what does it print today?

---

## Appendix A — Dictionary: the admitted term and the candidates

**Admitted** (needed by the first path): `fees.management_fee_rate`, a ratio per year, a term of an agreement,
may be stepped. Names in use today: Doc-Lineage `legal.fees.management_rate`; Inv-Man-Intake
`terms.management_fee`; Manager-Mosaic `fees.management_fee_rate`.

**Candidates.** The names found in real output on 2 December 2026. A candidate is admitted only when a join
names it (A3). Candidates are not counted in the status file.

| Candidate term | Type and canonical unit | Names in use today |
|---|---|---|
| `fees.performance_fee_rate` | ratio | Manager-Mosaic `fees.performance_fee_rate` |
| `fees.hurdle_rate` | ratio per year | Manager-Mosaic `fees.hurdle_rate` |
| `operations.aum` | money | Inv-Man-Intake `operations.aum` |
| `perf.irr`, `perf.tvpi`, `perf.dpi`, `perf.moic` | ratio; multiples | Manager-Mosaic registry |
| `actuarial.discount_rate` | ratio per year | Pension-Data `discount_rate` in family `actuarial` |
| `actuarial.employee_contribution_rate`, `actuarial.employer_contribution_rate` | ratio | Pension-Data |
| `actuarial.participant_count` | count | Pension-Data |
| `funded.funded_ratio` | ratio | Pension-Data |
| `funded.actuarial_accrued_liability`, `funded.actuarial_value_of_assets` | money | Pension-Data `aal_usd`, `ava_usd` |
| The `perf.`, `risk.` and `conc.` metrics of A14 | as in A14 | Trend, Portable-Alpha, Inv-Man-Intake, Manager-Database, Pension-Data, Counter_Risk |

Trailing returns of 1, 3, 5 and 10 years are `perf.annual_return` facts whose window is given by
`window_start` and `window_end`; a term name never carries a window or a basis.

## Appendix B — Record fields

**The fact file, `fact-set/v1`** (JSON, one object): `schema_version`, `producer`, `dictionary_version`,
`facts` (a list of fact records).

**The fact record, `tracked-variable/v1`.** Existing fields, unchanged: `schema_version`, `variable_id`,
`ontology_key` (the dictionary term), `entity_ref`, `document_id`, `evidence` (the evidence object), `provenance`,
`status`, `confidence`, `value_text`, `value_structured`, `period` (a label), `supersedes_variable_id`. Added
fields: `value`, `unit`, `as_reported_value`, `as_reported_unit`, `as_of` or `period_end` with `frequency`,
`step` and `step_label` for a stepped term, `text_basis`.

**Candidates, admitted with their joins:**

- `returns-series/v1` (CSV, one row per entity and period): `entity_ref`, `period_end`, `frequency`, `return`,
  `return_basis`, `currency`, `source_document_id`.
- `metric-set/v1` (CSV): `entity_ref`, `term`, `value`, `unit`, `window_start`, `window_end`, `frequency`,
  `benchmark_ref`, `risk_free_rate`, `target_return`, `confidence_level`.
- `holdings/v1` (CSV): `holder_ref`, `held_ref`, `as_of`, `amount`, `currency`, `quantity`, `weight`,
  `position_kind`, `source_document_id`.
- `identity-map/v1` (JSON): `schema_version`, `entity_type`, `publisher`, `published_at`,
  `entries[] {canonical_id, resolved, aliases, native_keys, supersedes_ids, confidence}`.
- `document-registry/v1` (CSV): `document_id`, `sha256`, `doc_key`, `doc_type`, `as_of`, `page_count`,
  `pages_with_text`, `text_basis`, `supersedes`, `media_type`, `relative_path`.

## Appendix C — Example run folder (Stage 1)

```
out/
  run.json              run-contract/v1: repo, tool, run_id, status, inputs, outputs, provenance, warnings
  manifest.json         artifact-manifest/v1: one entry per file below, with its sha256
  facts.json            fact-set/v1: the fact records, typed values, zero-based pages
  evidence-<id>.json    evidence-object/v1, one per source location; the name the validator looks for today
  source/<name>.pdf     the document read, so a renderer can link to it
  review.html           deliverable for people; every figure links to the source at its page
```
