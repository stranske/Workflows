# Bounded verifier grammar regression matrices

Issue #3904 changes test design, not production verifier behavior or delivery gates.
The source base is `12cea89599a67c3004d1d469d669c2daa33dfd35`.

## Round 3: remaining full-Cartesian matrices

Eighteen functions that still kept their full original Cartesian product now use
the same `_semantic_matrix` decomposition. Each has an entry in
`verifier-grammar-matrices.json`, and the existing inventory audit checks
every declared semantic and lexical projection against the emitted cases. They fall
from 7,980 to 2,676 cases. The destination inventory falls from 29,777 to 24,473,
and the three grammar files from 35,644 to 30,340 collected cases.

The semantic axes follow the earlier rounds: governor and polarity, voice and agent
position, actor class, destination identity and order, AND/OR, condition
attachment, independent duties and checklist markers. Lexical sweeps cover the
spellings of operations, participles, roles, modifiers, prepositions, relative
pronouns, adverbs, quotes and destination aliases. Each lexical axis is crossed with
its named semantic spine. Matrices whose lexical axes could interact with one
another also set `pairwise`, which crosses every pair of dimensions.

| Function | Old cases | Retained cases |
| --- | ---: | ---: |
| `test_availability_first_final_retains_parent_condition` | 432 | 180 |
| `test_relative_qualifier_preserves_parent_and_local_condition_scope` | 648 | 240 |
| `test_component_availability_comma_retains_actual_floor` | 324 | 126 |
| `test_content_object_polarity_across_passive_agents` | 576 | 216 |
| `test_compound_review_roles_retain_active_past_delivery` | 576 | 119 |
| `test_product_delivery_operations_share_storage_recipient_and_voice_guards` | 648 | 216 |
| `test_relative_presence_preserves_parent_mandatory_alternatives` | 720 | 390 |
| `test_optional_predicate_cannot_suppress_named_actor_delivery` | 360 | 210 |
| `test_component_alternatives_preserve_optional_negative_floor` | 512 | 128 |
| `test_repeated_product_operations_keep_component_ownership` | 432 | 108 |
| `test_component_options_and_actual_floor_are_order_symmetric` | 384 | 76 |
| `test_destination_list_cannot_consume_independent_affirmative_actor` | 504 | 150 |
| `test_transport_qualifier_is_not_a_product_component` | 384 | 104 |
| `test_multiline_quoted_criteria_cannot_create_delivery` | 160 | 65 |
| `test_passive_both_preposition_order_retains_actor_and_destinations` | 288 | 120 |
| `test_body_delivery_uses_shared_operation_and_polarity` | 384 | 60 |
| `test_common_proof_pronoun_cross_actor_delivery` | 324 | 96 |
| `test_finite_aspect_additive_contrast_preserves_both_channels` | 324 | 72 |

Left unchanged on purpose:

- `test_component_relative_presence_preserves_parent_actual_floor` keeps the
  absent/unavailable pairs on one worker, which its own test pins.
- `test_comma_relative_attachments_preserve_parent_floor` and
  `test_independent_delivery_prohibition_uses_shared_operation_grammar` would
  need `independent` or a negation form treated as lexical.

All assertion bodies are unchanged.

Evidence (local, Python 3.14.3, 8 xdist workers):

- **Whole three-file run.** Line and branch coverage of `scripts/langchain/pr_verifier.py`
  shows the same 2,133 executed lines and 764 executed branches before and after.
- **Each changed function alone.** Run serially, every changed function reaches the
  same arcs before and after: none are lost and none are gained. Do not
  attribute arcs per test through coverage contexts. The verifier's
  `lru_cache` normalizers execute only on a cache miss, so context attribution
  follows worker scheduling: it reported 17 "lost" arcs that the solo run reaches.
  Contexts also need `COVERAGE_CORE=ctrace` on Python 3.14.
- **Deliberate breaks.** Two temporary production mutations were applied, then the
  source was restored byte for byte:
  - `_required_evidence_channels` returns an empty set. 2,315 of the 2,676 retained
    cases fail, and the 18 functions that detect it are the same 18 as before.
  - `_apply_coverage_floor` returns the incoming PASS. 278 retained cases fail,
    and the nine functions that detect it are the same nine as before.

  The other nine functions expect PASS or do not call the floor, in both versions.
  After restoration, all 2,676 cases pass.

Summed JUnit worker time for the three files fell from 250.8 s to 213.4 s
locally. That is an observation on a loaded machine, not a controlled hosted timing.
In the Gate these files run in the parallel `python ci grammar` call. That call is
not the critical path, so this change reduces runner work but not Gate wall time.

## Follow-up: passive aliases and component availability

The retained inventory now has 29,777 destination cases. The passive-alias
classifier retains 420 cases (formerly 600), and component availability retains
702 (formerly 1,350). Both still assert required channels and required options.
Their classifier inputs omit `missing`, which affects retrieval state only.
The JSON records that historical axis under `floor_only_dimensions` so original
counts remain auditable without emitting duplicate classifier rows.

Shared criterion builders feed `test_passive_aliases_real_floor` (120 cases) and
`test_component_availability_real_floor` (24 cases). They retain both channel
directions, mandatory/optional/prohibited governors, independent artifact duties,
and absent/unavailable retrieval. The passive matrix also retains human AND/OR
and product AND/OR options. Each case checks all four body/comment presence sets
with artifacts present. The audit compares every emitted classifier outcome with
the actual floor dispatch for both missing states. Alias spelling, agent placement,
availability wording, destination aliases, order and coordination remain crossed
in the classifier matrices; the floor witnesses use canonical wording.

These families run 576 full prompt/floor checks instead of 7,800. Comma-attachment
and relative-presence regressions still use the complete shared assertion helper,
including every original classifier assertion and all four floor presence sets.
Other per-row floor exceptions remain unchanged. These are execution counts,
not measured hosted timings; the broader task and runtime evidence remain open.

Validate these changes with:

```sh
pytest tests/scripts/pr_verifier/test_pr_verifier_grammar_inventory.py tests/scripts/pr_verifier/test_pr_verifier_relative_presence_groups.py tests/scripts/pr_verifier/test_pr_verifier_delivery_destinations.py tests/scripts/pr_verifier/test_pr_verifier_body_overall_integration.py -q -m "not slow"
```

## PR #4456: body-clause classifier/floor split

Against main `7b92760527da7c9a7a5282005009b75f7d01cd2e`, this PR changes
only the body-clause tests and their inventory audit. Both
`_required_evidence_channels` and `_required_evidence_options` are asserted for
all 107 wording cases × two checklist prefixes × four comment positions
(856 classifier cases). `test_body_clause_matrix_controls_real_coverage_floor`
retains one witness for each of six distinct required-channel outcomes, crossed
with present/absent/unavailable and body/comments/artifacts (54 cases, formerly
963). This saves 909 floor executions; the destination inventory falls from
31,370 to 30,461 cases. These counts do not establish a hosted runtime speedup.

The inventory marks this floor test `integration_floor_split`; it is an explicit
exception to the unchanged Cartesian dimensions outside the matrix JSON. The
audit verifies the emitted outcomes against the full wording corpus, exact
status/channel values and the 54-case product. Other classifier/floor families,
production code, CI and the matrix JSON remain unchanged from current main.
Per-row floor checks elsewhere remain intact; this is no claim of a global split.
Issue #3904 stays open for the broader reductions and evidence work.

The following sections record earlier deliveries (#3904 and #4258). Their counts
are historical; the JSON inventory and the current split above describe this PR.

## Retained regression map

All 356 original test function names remain. Seventeen changed functions retain
their original assertion bodies; the product/component function retains its
classifier assertions and moves its real prompt/floor assertions to the explicitly
mapped `test_product_component_coordination_real_floor`. Its criterion builder is
shared, rather than copied. That integration matrix has 288 cases crossing
active/passive agent placement, mandatory/optional/prohibited governor, attached
availability, independent duty, destination, AND/OR, and destination order.

The adjacent prompt-coverage and overall-integration files are unchanged. Their
existing literal, unavailable, body, artifact, conjunction, and coverage-floor
boundary cases remain required. No test is skipped or moved to nightly.

`verifier-grammar-matrices.json` is the machine-readable map: original dimension
values and counts, full semantic dimensions, lexical interaction axes, retained
counts, and source base. The helper in the destination test file implements only
this small local case construction; it is not a new test runner or framework.

[`verifier-grammar-inventory.json`](verifier-grammar-inventory.json) inventories
every original named regression, including generated fixtures: original parameter
groups and their sizes, original counts, and retained counts. An original count
of zero identifies post-baseline additions, including the real-floor integration
test and the section-boundary regressions described below. The 338 unchanged
functions retain every original combination, so no independence assumption or
semantic/lexical decomposition is applied to them. For the 18 bounded functions,
join on `function` with `verifier-grammar-matrices.json` for the explicit semantic
dimensions and lexical interactions. The focused tests in
`tests/scripts/pr_verifier/test_pr_verifier_grammar_inventory.py` check the inventory against
the actual decorators and verify that every declared semantic and lexical
projection has an emitted case. They enumerate only bounded witnesses, without
executing another grammar cross-product. Run them with:

```sh
python -m pytest tests/scripts/pr_verifier/test_pr_verifier_grammar_inventory.py -q -m "not slow"
```

When intentionally changing parametrizations, update the retained inventory and
interaction map together and review any newly omitted interaction. This audit
does not establish equivalence of deleted joint lexical combinations or replace
the production mutation and branch/line comparisons below.

| Named regression | Old cases | Retained cases |
| --- | ---: | ---: |
| `test_participial_content_is_not_a_component_name` | 1536 | 304 |
| `test_product_chain_inherits_latest_explicit_governor_and_aspect` | 2304 | 960 |
| `test_product_coordination_preserves_recipients_and_explicit_governor_reset` | 1008 | 546 |
| `test_product_generation_uses_shared_delivery_operations` | 3312 | 450 |
| `test_product_component_coordination_preserves_bare_other_channel` | 11520 | 668 |
| `test_passive_delivery_agent_position_preserves_actor_and_floor` | 4608 | 732 |
| `test_passive_aliases_preserve_actor_options_and_actual_floor` | 3240 | 600 |
| `test_component_availability_preserves_bare_sibling_and_passive_actor` | 3888 | 1350 |
| `test_relative_checklist_delivery_reuses_negative_optional_governor` | 2700 | 335 |
| `test_attached_availability_relative_preserves_destination_or` | 4608 | 380 |
| `test_possession_auxiliary_cannot_make_supply_noun_a_delivery` | 6318 | 140 |
| `test_prohibition_polarity_is_clause_order_and_alias_symmetric` | 1620 | 600 |
| `test_negative_passive_coordination_respects_contrast` | 2025 | 225 |
| `test_active_perfect_elided_delivery_retains_actor_and_governor` | 10206 | 756 |
| `test_optional_review_predicate_cannot_suppress_elided_mandatory_delivery` | 2160 | 540 |
| `test_passive_product_storage_shared_review_destination` | 1008 | 189 |
| `test_common_proof_pronoun_reuses_shared_finite_destination_grammar` | 1728 | 648 |
| `test_qualified_common_proof_reuses_shared_governor_boundary` | 1920 | 512 |

The changed matrices fall from 65,709 to 9,935 cases. With the 288 explicitly
mapped full-integration cases, the destination file falls from 90,550 to 35,064
cases (55,486 fewer, 61.28%). The other 338 original functions retain their full
parametrizations. This count reduction is not a measured runtime speedup.

## What the decomposition preserves and does not prove

For each original Cartesian row, project its semantic coordinates onto a retained
core row, using the first value for lexical dimensions. Then, for each lexical
axis, project that axis and its declared interaction coordinates onto a retained
lexical row. All these witnesses must exist. The full semantic cross-product,
every original lexical value, and every declared lexical/semantic interaction
therefore remain inspectable without enumerating their joint Cartesian product.
This is a decomposition map, not a claim that every deleted tuple is equivalent.

Polarity, actor class, destination identity/order, AND/OR, condition attachment,
independent duties, aspect and agent position remain semantic axes where they
change the grammar. Lexical sweeps deliberately retain operation × voice ×
governor × destination, irregular participle × governor × contrast, adverb ×
position × governor, and availability predicate × actor × attachment interactions.
The manifest states each target's exact axes rather than relying on random or
pairwise sampling. Role, spelling, and marker combinations outside these explicit
spines are no longer exhaustive. A concrete regression requiring another joint
interaction must add a named case or expand that target's declared spine.

Full branch/line coverage comparison and causal production mutants are separate
checks. Equal aggregate coverage alone would not establish grammar equivalence.
Any lost production branch needs a specific retained regression or documented
justification before source acceptance; unresolved losses keep #3904 open.

## Collection and JUnit growth receipts

The existing reusable Python CI pytest step records selected node IDs on the
controller (including xdist) into `pytest-collection.json`. It reports total and
per-file selected collection counts, largest parametrized functions, and elapsed
startup/collection to the first complete worker collection. It does not run tests
twice, change their selection, or suppress failures. Pytest itself checks xdist
worker collection consistency.

The existing **Record CI summary** step stages that receipt beside each runtime's
JUnit/coverage payload and publishes `test_growth` in summary.json and the job
summary. JUnit timings are summed worker-seconds, explicitly distinct from wall
time. Reported JUnit case count can differ from collection (interruptions, setup
errors, or an early exit); missing/malformed receipts stay unknown and preserve
the real test outcome.

A function above 1,000 cases or file above 50,000 cases raises a nonblocking review
signal. Review the new semantic interaction, retained lexical axes, before/after
node counts, dominant JUnit cost and causal regression proof. A deliberate
exception needs that rationale in the PR; do not raise a timeout or remove gates.
The 1,350-case component-availability core is intentional: missing state, independent
duty, governor, availability attachment, order, conjunction, destination and voice
are retained jointly. Its signal remains visible rather than being hidden by a
special exemption. These are bounded review budgets, not arbitrary test-failure
thresholds or an authorization to relax existing coverage/security/merge checks.

## Reproduction and remaining acceptance

Use the application's selected Python 3.12+ environment, with repository test
requirements and pytest-cov/xdist installed. In this app the verified interpreter
is `/opt/anaconda3/bin/python3`; other installations should supply their selected
absolute executable. Use identical interpreters, dependency versions, four workers,
loadgroup scheduling, coverage configuration and commands for both source heads:

```sh
"$WF_PYTHON" -m pytest tests/scripts/pr_verifier/test_pr_verifier_delivery_destinations.py tests/scripts/pr_verifier/test_pr_verifier_prompt_coverage.py tests/scripts/pr_verifier/test_pr_verifier_body_overall_integration.py -q -n 4 --dist loadgroup --cov --cov-config=pyproject.toml --cov-report=json:coverage.json --cov-report= --junitxml=pytest-junit.xml
"$WF_PYTHON" -m pytest --collect-only -q tests/scripts/pr_verifier/test_pr_verifier_delivery_destinations.py tests/scripts/pr_verifier/test_pr_verifier_prompt_coverage.py tests/scripts/pr_verifier/test_pr_verifier_body_overall_integration.py
"$WF_PYTHON" -m pytest tests/workflows/test_ci_test_growth.py tests/workflows/test_reusable_ci_workflow.py -q
```

Retain the commands, source/test/config hashes, JUnit, coverage JSON and raw logs.
Compare executed lines and arcs in the unchanged production classifier/floor
functions, not just percentages. The private proof must return assertion RED
when `_required_evidence_channels` returns an empty set and when
`_apply_coverage_floor` returns the incoming PASS unchanged, followed by GREEN on
byte-identical source restoration. The latter uses the explicitly mapped real-floor
test, not merely a classifier expectation.

The before Gate is https://github.com/stranske/Workflows/actions/runs/38938420079
(dispatched against main for the verified base; verify the actual run head).
The implementation PR's required Gate supplies after evidence. Compare Python
3.12 and 3.13 separately using actual runner/worker/dependency/coverage settings,
scoped JUnit counts and costs, collection time, reporting and total job wall time.
The local baseline and candidate run concurrently, so their elapsed times are observational and not a controlled speedup measurement. A local run does not establish hosted performance. Do not close #3904 or claim a
sub-10-minute Gate until controlled hosted evidence supports that claim. If the
runtime target remains unmet, name the measured residual bottlenecks and gap.


### Collection and timing receipt integrity

The controller clears the previous collection receipt before pytest starts. It
publishes selected counts only after successful serial collection or matching
xdist worker collections without collection errors. Test failures retain valid
collection counts; collection/startup failures do not become complete receipts.
The always-run summary validates parsed receipt shapes before aggregation.
JUnit case counts survive invalid durations, while rankings remain explicitly
UNKNOWN until all durations are finite and nonnegative. Defused XML parsing
rejects entities. The reusable workflow embeds the source `junit_report` helper
so consumers require no new synced helper file; the tests enforce source parity.
Selftest installs pinned xdist and defusedxml for these actual workflow paths.

Focused gate: `python -m pytest tests/workflows/test_ci_test_growth.py -q -o addopts=`.
The tests execute the actual workflow Python/shell paths, including serial/xdist
collection errors, stale startup evidence, malformed JSON, invalid durations,
and entity rejection. The implementation PR retains RED/GREEN command output;
these controls do not replace the original matched coverage and hosted timing
acceptance for issue #3904.

## Controlled hosted comparison

`scripts/gate_runtime_evidence.py` reads downloaded Gate runtime artifacts and
job JSON without dispatching workflows. Its source and focused tests are restored
from pre-reduction commit `d5c12fec48816701c24635dcc83ce1032d88c4b2` for #4462.
The reader requires an explicit `success` job conclusion to report green jobs.
Every compared after-runtime must have valid wall timestamps before the
ten-minute target can be evaluated; incomplete walls yield an `UNKNOWN` target
status and no slowest-job measurement. JSON keeps unknown measurements as null,
and Markdown renders them as `UNKNOWN`.

Controlled phase timing also requires measured startup, pytest, summary/post-test,
collection, controller, worker and scoped JUnit intervals in both arms. Missing
phases, invalid resource clocks (including booleans, negative or nonfinite values),
unknown CPU models and incomplete cache flags populate `timing_gaps` with explicit
`UNKNOWN` diagnostics and withhold `timing_controlled`. All worker clocks must be
valid before worker extrema or an in-pytest reporting remainder can be measured;
real zero durations remain valid. Job-wall target status remains independent of
these finer phase measurements.

Scoped JUnit worker time requires exact scheduled-versus-observed case counts
for each of the three files, with finite nonnegative durations for every row.
Zero scheduled cases and zero observed rows measure zero; unknown scheduling,
missing or extra rows, unreadable XML and invalid timings remain unknown.
Coverage deltas require explicit executed-line and branch lists with valid
integer entries; absent or malformed lists cannot establish zero branch loss.
The aggregate `verifier_branch_loss` is null when an active coverage comparison
is unavailable (or no comparison is available), false only for available loss-free
comparisons, and true when any available comparison proves a loss. Markdown names
each unavailable runtime's branch comparison as `UNKNOWN`.

Pass `--repo /path/to/checkout` to verify source identity. `build_report` checks
the common tested SHA for every runtime against the verifier, lock, pytest
configuration, Gate inputs and reusable pytest invocation. Missing identity or
invocation markers and differing inputs withhold configuration/control claims.
Only full lowercase hexadecimal 40- or 64-character object IDs reach Git.
The CLI's omitted, matching and mismatched repository identity paths are tested.
This reader validation does not establish hosted timing or Python 3.12/3.13
acceptance; retain those execution receipts separately.
Report metadata lists the actual uploaded runtime versions and separately lists
explicit ACTIVE coverage probes for each arm. Missing coverage probes render
as UNKNOWN; a listed runtime does not establish that the requested matrix is
complete. Python 3.12/3.13 receipts are never labeled as the current Gate matrix.

```bash
python -m pytest tests/scripts/test_gate_runtime_evidence.py --cov=scripts.gate_runtime_evidence --cov-report=term-missing -q -m 'not slow'
python scripts/gate_runtime_evidence.py --help
```

`maint-88-verifier-runtime-comparison.yml` is a finite manual experiment for #3904,
not a new PR gate or recurring benchmark service. It runs on Python 3.13 (the
baseline runtime) and 3.14 over the reviewed PR #4527 source pair. The #4462
continuation's original Python 3.12 receipts stay under `docs/evidence/issue-3904/`
as history; the owner retired the 3.12 arm on 2026-11-08.
Dispatch once from the validated harness/workflow commit and retain its identity.
Within each job, both arms share the exact interpreter, installed dependency set,
four loadgroup workers, markers, coverage configuration, commands and runner.
The workflow passes explicit `prepare --baseline` and `--candidate` IDs:
baseline PR base `00f43f81e51c4f8b9a057ac51f7e3c2d870d7769` and reviewed
candidate `8c0afc3ef0263cf85949b6167435ceabed5dd2a3`. The candidate's common
lock is byte-identical to the baseline lock. No moving merge ref or `main`
supplies measured source. The harness refuses unequal production verifier bytes
or unequal pytest/coverage configuration. This isolates the test-design change
under a common candidate environment; it does not compare historical installations.

To prepare a different reviewed source pair, pass both `--baseline FULL_COMMIT_ID`
and `--candidate FULL_COMMIT_ID` to the harness's `prepare` command. Each must be
a full lowercase 40- or 64-character hexadecimal ID naming a commit already
available in the checkout. Branches, abbreviated IDs, revision expressions and
non-commit objects are rejected before extraction. Omitting both arguments retains
the historical defaults (`2f9eb2de718d1a561bce6fc0bff46fe8b9867905` and
`999ffe5fa00ac9c8ae8a807447f053277032b670`). Selection is recorded in the existing manifest;
`run` consumes that manifest and refuses source-selection arguments. The same
verifier/configuration identity checks and common candidate lock remain required.
These arguments do not update the protected workflow's fetches or runtime matrix.

Before either arm executes, `run` rehashes the three scoped test files, production
verifier, pytest/coverage configuration and dependency lock in both prepared arms.
Missing files, missing manifest hashes or changed bytes produce a failed
`result.json` receipt without running pytest. The same six inputs are checked
again after both arms finish. `source_integrity` retains the observed hashes and
gaps at each boundary; changed inputs fail the measurement and leave
`verifier_coverage: null` with an UNKNOWN diagnostic, while preserving raw JUnit,
coverage and console artifacts. These checks cover the six manifest inputs;
they do not assert that every imported file or the entire checkout is unchanged.

No artifact or dependency cache restore runs. Each arm starts in a fresh source
archive with pytest cache disabled, bytecode writes disabled, and its own temporary
directory. OS page-cache effects are not controlled. The harness runs baseline first
on Python 3.13 and candidate first on other versions, so the scheduled
versions use opposite arm orders. These are one pair per interpreter, not repeated
trials sufficient to estimate variability. Dependency installation is outside the
timed arms. This experiment therefore cannot claim that removing the former
423-second artifact-discovery stall caused a test-execution speedup.

The uploaded manifest records source commits/tree IDs, suite/source/configuration
hashes, dependency lock hash, reviewed workflow SHA/hash and harness hash. Results
retain actual package versions before/after both arms, exact commands, outer wall
time, JUnit elapsed and summed worker timings, raw consoles and branch coverage.
Startup/collection/reporting are included in outer wall time, not separately inferred.
Any pytest failure, environment drift, missing coverage, or lost executed verifier
line/branch fails the measurement job; no coverage threshold or required Gate is
changed. Retain and adjudicate losses rather than treating aggregate percentage
equality as equivalence. Passing this experiment does not establish all removed
lexical tuples equivalent, all required jobs under ten minutes, or closure of #3904.

The harness also requires observed passing JUnit cases in each of the three scoped
suites in both arms. Missing/empty scope, skipped cases, failures, errors or
conflicting case outcomes cannot certify successful scoped execution, even when
the process reports exit zero. Per-suite outcome counts are retained in the arm
receipts and `outcome_comparison` records the decision and gaps. Unreadable JUnit
leaves an UNKNOWN diagnostic while both arms and their raw artifacts are retained.
Every declared `tests`, `failures`, `errors` and `skipped` total on a JUnit suite
or enclosing suite group must match its descendant case rows. Invalid counters
or mismatches leave outcomes and timing UNKNOWN and fail the measurement, even
when all scoped suites have some passing rows and pytest reports exit zero.
This detects inconsistent or truncated reports; matching declared totals alone
do not prove that every intended test was collected.
JUnit outcome accounting is independent of timing validity. Each suite retains
`timed_cases`, `untimed_cases` and `timing_status`; absent, invalid, negative or
nonfinite durations and overflowing sums produce `worker_seconds: null`, never
zero or a partial sum. Explicit finite zero remains measured. The separate
`timing_comparison` requires known worker time in every scoped suite in both
arms; incomplete timing fails the measurement without erasing passing outcomes
or relaxing existing exit/package/coverage checks. Known JUnit worker time alone
does not establish controlled hosted phases or a wall-time speedup.
Coverage comparison validates explicit executed-line/branch lists before taking
set differences, including integer types and negative branch exits. Both JSON
receipts must explicitly declare boolean `meta.branch_coverage: true`; missing
metadata, disabled branch mode and truthy non-boolean values cannot establish a
branch comparison even when both executed-branch lists are empty. Missing,
unreadable or malformed coverage leaves `verifier_coverage: null` with a
`coverage_error` UNKNOWN diagnostic and fails the job. These checks establish
receipt validity; they do not supply missing hosted measurements or assert
equivalence of deliberately removed parameter rows.

Local checks before review:

```bash
python -m pytest tests/scripts/pr_verifier/test_measure_verifier_runtime.py tests/workflows/test_workflow_naming.py -q
python scripts/measure_verifier_runtime.py prepare --output /tmp/issue3904-prepared-unique
```

The second command validates and hashes the actual immutable inputs without
executing the large suites. The real hosted pair runs only after the new workflow
is reviewed and available on the default branch. Rollback is to remove this manual
workflow and harness; production Gate/reusable CI have no dependency on either.

## Relative-presence cache locality

`test_component_relative_presence_preserves_parent_actual_floor` retains every
original Cartesian row and assertion: 648 cases, 2,592 classifier/options pairs,
and 10,368 real prompt/floor evaluations. The target and shared component-helper
argument lists and assertion bodies are unchanged. No semantic or lexical
integration combinations are omitted, and the 35,064-case inventory is unchanged.

Only xdist scheduling changes. Six non-missing parameter axes receive short,
family-specific `xdist_group` marks. Existing xdist 3.8 combines these marks into
324 distinct two-case work units. Each unit has one identical criterion across
`absent` and `unavailable` status, so both execute together on the same worker.
Each still crosses all four relative attachment strings and all four body/comment
presence sets. Every operation, voice, destination alias/direction, order,
conjunction and governor retains its original full product with both statuses.
The groups are exclusive to this family and do not serialize the whole family.
Serial execution also retains all original checks.

This exploits the existing process-local 512-entry pure-classifier LRU without
changing production code or cache capacity. Previously the two status blocks put
1,296 distinct attachment criteria between identical classifier inputs; cache
entries could expire before reuse. The paired cases share classifier results,
while still building and checking real evidence contexts for both missing states.
The optimization relies on the classifier's existing purity/cache contract;
missing status is an evidence input, never an acceptance-criterion input.

`tests/scripts/pr_verifier/test_pr_verifier_relative_presence_groups.py` checks the actual
parameter marks form exactly 324 pairs with identical non-status coordinates,
that no other destination regression uses the family group namespace, and that
all 2,592 unique helper dispatches remain. The existing helper's four presence
states are also observed through the real floor for both missing statuses, with
all four body/comment pairs and their verdicts checked directly. This scheduling
change leaves production verifier bytes, runtime selection,
coverage configuration and required gates unchanged.

A matched sequential LOCAL Python 3.12.2 observation used four loadgroup workers,
standard repository markers/coverage configuration, JUnit and coverage JSON, with
only the optional rerunfailures plugin disabled. Before/after both passed all 648
cases: wall time was 75.598 / 60.668 seconds, summed JUnit worker time was
249.617 / 191.287 seconds, and child CPU time was 278.062 / 219.546 seconds.
Temporary read-only instrumentation on both runs recorded identical worker
collections and verified all 324 pairs stayed together. Candidate worker case
counts were 164, 162, 160 and 162. Executed production lines and arcs were
identical across all measured files. Source/config hashes, unchanged test-body
and signature AST hashes, raw logs, group/worker receipts, JUnit and coverage
JSON are retained in `/tmp/relative-floor-evidence-20261017` for local review.
This shared-Mac observation does not establish hosted speedup. Normal hosted
validation on the selected runtime matrix remains required. Merged PR #4016 sets
default CI to parallel Python 3.13/3.14 while retaining explicit 3.12 overrides.

Private required-channel-empty and coverage-floor-bypass mutations both failed
a retained assertion, then passed after restoring byte-identical production
source; their test/source hashes and logs are retained with the local receipts.

A second matched LOCAL observation used the selected default runtimes, the same
lockfile, four loadgroup workers and branch coverage. Archived baseline
`e33d5091255dcaa82ed748963d7935c473bc2bc1` and locality candidate
`f3960dd434be13bc1f57adc1e02bd0f6eb5765d0` ran sequentially:

| Runtime | Wall seconds before / after | Summed worker seconds before / after |
| --- | ---: | ---: |
| Python 3.13.13 | 16.370 / 14.555 | 28.857 / 22.513 |
| Python 3.14.3 | 12.158 / 10.489 | 19.258 / 13.496 |

All four runs passed 648 cases. Both candidates retained all 324 intact pairs
across four workers, identical original node IDs (apart from xdist group suffixes),
and identical executed production lines/arcs. Source, lockfile, package versions,
commands and raw receipts are recorded in
`/tmp/relative-floor-evidence-20261017/parity313-314/summary.json`.
These single-pair local observations do not establish a hosted speedup or a
sub-ten-minute full Gate. The immutable historical comparison is unchanged.


## Per-worker resource observations

The existing dynamic `ci_test_growth` observer also writes one compact,
atomic JSON record per pytest process into a fresh runner-temp directory.
The controller exclusively claims that directory before tests run; only its xdist
nodes receive the invocation token. Nested pytest controllers and their workers
cannot replace the outer invocation's records. The workflow-tail regression uses
its own GitHub environment file so its child resource directory cannot redirect
the later hosted summary step.
`Record CI summary` validates these records after artifact staging clears the
restored runtime tree, then includes `pytest-resources.json` and
`summary.json.worker_resources` in the existing runtime artifact. Coverage-disabled
pytest runs retain resource observations too; missing, crashed or malformed
worker records remain `UNKNOWN`. These best-effort observations never change
pytest outcomes, collection receipts, coverage configuration, thresholds or gates.
`COMPLETE` means the process records are accounted for; unavailable context fields
remain null and do not establish causal acceptance.

Worker records contain the runtime, worker ID, actual `call` report count,
monotonic session elapsed time, and process SELF user/system CPU deltas.
The interval is pytest session start through session finish, including collection;
it is distinct from JUnit worker-seconds and from runner job wall time. Setup skips
have no call report. The controller is labeled separately; its forwarded reports
are not additional worker execution. Expected workers come from xdist's actual
node setup, including `auto`, rather than a guessed worker count.
SELF CPU excludes child-process CPU and cannot by itself identify host contention.

Active coverage core and branch mode are sampled from `Coverage.current()` after
all session-start hooks and again after collection, and only accepted when that
instance is pytest-cov's controller instance. The session-start hook also runs on
the xdist controller, which does not perform collection. No new coverage object is created or started. Disabled/unavailable
coverage is `UNKNOWN`; the separate existing pre-test branch probe is never used
as a worker's active core. The controller records the actual checkout's
`git rev-parse HEAD` before test execution, a bounded CPU-model string, and explicit
cache-action outputs: uv/pytest `cache-hit`, artifact-cache `cache-hit` and
`artifact-found`. Unavailable outputs stay null, not guessed misses or hits.
There is no environment dump, hostname, PID, token, cache key or filesystem-path
payload. No additional hosted benchmark or workflow run is introduced.

The retained-input repair adds seven section-boundary regression functions (49 cases).
These are recorded with `original_count: 0` because they postdate the pinned original
corpus. The original 356 functions and 90,550-case baseline remain unchanged; the
current retained inventory contains 35,113 cases.

## Issue #4258 alias products

The PR's own measurement Gate (40270010180, head `a49c62d`) selected
35,113 destination cases. Six remaining full products are now semantic cores,
lexical interaction spines and **all pairs of original dimensions**. The
inventory/projection tests enumerate witnesses, including grouped dimensions;
assertion bodies and all explicit named regression cases are unchanged.

| Function suffix (`test_`) | Before | After |
| --- | ---: | ---: |
| repeated_product_predicate_shares_aspect_recipient_and_qualified_actor | 864 | 204 |
| relative_negative_adjective_shares_internal_adverbs | 864 | 295 |
| temporal_checklist_shorthand_preserves_named_delivery | 840 | 238 |
| checklist_suffix_cannot_promote_conditional_or_negative_delivery | 840 | 292 |
| negative_active_perfect_governor_preserves_independent_delivery | 900 | 218 |
| review_related_actor_aside_preserves_delivery | 810 | 126 |

Together: 5,118 -> 1,373; whole file: 35,113 -> 31,368 (3,745 fewer,
10.67%). All other matrices retain their prior cases. This is a bounded first
reduction of the measured aggregate hotspot, not a promise of a ten-minute job.

### Branch analysis

The unchanged production file is `scripts/langchain/pr_verifier.py`.
`_classify_evidence_channels` normalizes checklist qualification before delivery
classification; `_classify_evidence_options` shares those normalizations before
expanding alternatives. `_apply_coverage_floor` consumes channel options and
retrieval states. The following full cores retain higher-order behavior, rather
than relying on pairwise sampling for it:

- Repeated product predicate: full form × governor × AND/OR × destination
  order. Form includes ordinary, perfect, progressive, capability, qualified
  recipient, permit and let grammar. Each operation/irregular participle triple
  and each actor spelling is crossed with form × governor. Product actor
  recognition (`_EVIDENCE_ACTOR_QUALIFIER`) is independent of destination order;
  operation inflection depends on form, and conjunction/polarity remains joint.
- Relative negative adjective: full adjective × negation × adverb position ×
  destination × independent duty. This also retains the assertion's special
  `required`/`not` real-floor branch. Both relative pronouns and both adverb
  spellings cross adjective × negation × position. The checklist regex captures
  the negative governor and internal adverbs before the callback handles it;
  no channel/independent-duty distinction is collapsed.
- Temporal shorthand: full suffix × destination × independent duty. Marker and
  proof noun each cross suffix × destination. Checklist marker recognition is
  a prefix alternation, proof is a captured noun, and temporal/relative suffixes
  delimit the destination. Channel identity, coincident artifact duty and the
  real floor remain joint. Every emitted case still checks all three optional
  and negative governor strings in the original assertion body.
- Conditional/negative checklist suffix: full suffix × destination × independent
  duty × joiner. Marker crosses suffix × joiner. Thus conditional vs negative
  qualification, semicolon/sentence/conjunction scope and explicit later duty
  are still tested jointly. Marker spelling cannot select the callback's
  `conditional`, `negative` or following-clause branches.
- Negative active perfect: full governor × destination × clause order. Each
  irregular participle crosses governor × destination; marker crosses governor
  × order. The shared negative-governor/action regex consumes these before
  channel extraction; positive-first and negative-first scope is retained for
  every governor/channel. The independent positive body duty stays asserted.
- Review actor aside: full qualifier × object × destination; operation and role
  each cross qualifier × destination. Auxiliary crosses qualifier × object,
  exactly the inputs used by the separate product-storage assertion. The comma
  aside is stripped before subject/delivery recognition; object spelling does
  not govern the delivery channel. Auxiliary is absent from the positive
  criterion, while role/operation/destination are absent from the negative
  criterion. Their original Cartesian multiplication repeats identical inputs.

Every value and every pair is additionally retained even outside these spines.
The machine-readable map specifies the exact axes; the audit checks actual
emitted rows, not just counts. All absent/unavailable, classifier/options, real
prompt and floor assertions remain. No production code, coverage threshold,
markers or suite selection change.

Branch/line comparison of baseline and candidate is an additional check, not a
proof about arbitrary grammar strings or future implementations. These bounded
spines must expand if a new branch couples previously independent lexical axes.
The existing adjacent integration suites and named regressions remain required.
