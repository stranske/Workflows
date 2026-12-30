# Auxiliary Model Selection Policy

> **Status:** Authoritative for `config/model_registry.json` and
> `config/llm_slots.json`
> **Policy version:** `auxiliary-verifier-model-selection-v1`
> **Policy text reviewed:** 2026-10-02. This does not refresh registry decisions.
> **Registry deadlines:** use `config/model_registry.json` `review_by` fields.
> The global date is the catalog review and is renewed by maint-77's recorded
> baseline (see [Catalog Discovery](#catalog-discovery)); each selection's date
> is an owner decision.

## Decision Principle

Provider positioning and list price are model facts, not workload-quality
evidence. A model can be selected **provisionally** from a small paired comparison
and human review. Statistical **approval** still requires the frozen,
adjudicated verifier corpus and all approval-stage gates.

**Retired for `verifier-balanced` (owner decision 2026-10-30).** Automatic approval never approved
a model: zero-error Wilson bounds on a corpus this size approve only a perfect judge
(`docs/ops/VERIFIER_STANDARDS_ANALYSIS.md`). `approval_stage.status` is `retired`, so MAINT-78
reports the approval path as `owner_trial` and lists the corpus shortfalls as information, not
blockers, and `scripts/model_eval/prepare_model_promotion.py` prepares rollbacks on a gate breach but no
promotions. A verifier selection changes when the owner decides after a corpus trial
(`docs/ops/VERIFIER_SHADOW.md`, "Trialling a new candidate"), as gpt-6.1-sol did on 2026-10-30 and gpt-6.2-sol on 2026-12-13.
The `approval_stage` fields still drive corpus generation (controlled mutations, stable-merge PASS
cases). Set `status` to `active` to restore automatic approval.

Selection is constrained optimization, not a weighted score:

1. For a provisional decision, reject observed false PASS, schema errors, and
   candidates less accurate than the incumbent on the paired screen and API check.
2. Among those candidates, compare cost per accepted review from measured tokens,
   then review a reversible selection. A false PASS by the incumbent can justify
   advancing a safer candidate even if it costs more.
3. For statistical approval, pass every configured Wilson and paired quality gate;
   among passing models, minimize observed cost per accepted review and then latency.

This avoids arbitrary normalized quality, cost, and speed numbers. It also
prevents an inexpensive model from offsetting an unacceptable false-PASS rate.

## Data Boundaries

`config/model_registry.json` keeps three kinds of data separate:

- **Facts:** provider ID, lifecycle, observed catalog date, source URL, and list
  pricing as of a date.
- **Evidence:** a catalog review or a versioned repository workload benchmark.
- **Decision:** one provider/profile model, status, rationale, evidence IDs,
  decision date, and review deadline.

`config/llm_slots.json` keeps consumer-specific provider preferences but carries
only a workload profile. Model versions resolve from the registry decision.
Older consumer files may still contain `gpt-5.2` or `gpt-5.4` OpenAI pins
because this file is create-only in the sync manifest. Those two bundled legacy
pins are advisory; the reviewed `verifier-balanced` registry decision selects
the runtime model. Other current bundled pins and an explicitly supplied
`LANGCHAIN_SLOT_CONFIG` file remain overrides.

## Benchmark Protocol

Run MAINT-78 `capture`, `screen`, and `confirm` from the matching
`stranske/Workflows` checkout and its `maint-78-model-evaluation-pilot.yml`
workflow. This policy is copied to consumers for guidance, but its
`scripts.model_eval.create_model_eval_snapshot` helper, candidate inputs, and dispatch
workflow are Workflows-owned and are not installed in consumer checkouts.

The `verifier-balanced` policy is defined in
`config/model_selection_policy.json`.

### Fast provisional decision

MAINT-78's automatic run is a no-spend plan. The existing 51 historical cases
meet the candidate-stage count and category minima, but their labels reflect
later issue disposition and the pilot supplied raw PR text rather than the
production verifier's context and diff summary. The October 2 CLI diagnostic
exposed this mismatch: GPT-6 Luna matched Terra's total score by rejecting
every PASS example. That result does not justify a model change or a paid
confirmation. A separate balanced eight-case set is now adjudicated against
captured verifier inputs, so the plan can enable the fast screen. Its cases
include retrospective captures and two marked controlled defects; neither
kind grows the long-term statistical corpus.

The next small screen requires independently adjudicated PASS and NON_PASS
cases tied to captured production verifier inputs. The comparison artifact
now includes the exact context, diff summary, and identity manifest.
Capture them before any model verdict or later disposition comment can enter
them; record their hashes and merge heads, and review each expected outcome
against the acceptance criteria at that point. A controlled defect variant of
a captured input may supply a NON_PASS case when natural failures are scarce;
mark it `controlled_defect`, describe the mutation, and keep the original
capture provenance. The screen report must identify such cases as synthetic
evidence, and the final change needs monitoring on real verifier work. Use a
balanced eight-case paired set once available; there is no need to wait for
the statistical approval sample.

To start immediately, manual MAINT-78 `capture` mode accepts up to eight
merged `owner/repo#PR` targets and rebuilds context with the production context
builder without calling a model. These artifacts are marked
`retrospective`: issue bodies and CI history can differ from the original
merge-time view. Review the captured text for leaked outcomes and adjudicate
the *captured input* explicitly before using it. Prefer fresh comparison
artifacts marked `production` as they become available; retain the capture
kind in screen and confirmation reports. A provisional change based mainly
on retrospective or controlled cases needs closer live monitoring.

Download a completed comparison artifact and use
`python -m scripts.model_eval.create_model_eval_snapshot ARTIFACT_DIR --case-id ID
--expected-verdict PASS --category clean-pass --adjudication-evidence URL
--adjudicated-by REVIEWER --adjudication-rationale TEXT --output case.json`
to verify the captured hashes and prepare a case for review. For a controlled
defect, supply both `--context-override` and `--diff-summary-override` plus
`--mutation-note`. If the capture has a full diff, also supply
`--diff-override` containing a complete code patch; a diff summary or patch
header alone is rejected. The tool preserves hashes of the original capture. Add
reviewed cases to the separate `screen_cases` list, choose eight IDs in
`screen_case_ids`, and set
`screen_input_status` to `production_context_adjudicated`. The zero-spend plan
then validates the selected set before enabling a manual screen.
Screen cases, including controlled defects, never enter the statistical
`cases` list or its Wilson denominator.
The fast screen covers clean PASS, missing-acceptance, and follow-up-required
examples that the supplied verifier context can show. The broader statistical
corpus retains stale-verifier-claim and review-thread-debt categories, which
depend on evidence outside a standalone verifier prompt.
The manual `screen` compares the incumbent and up to three priced models
through Codex subscription auth with no API-key calls. A finalist must have
zero observed false PASS and schema errors, at least 50% PASS recall, no
regression in either verdict class relative to the incumbent, and lower
modeled cost per accepted review (or replace an incumbent with an observed
false PASS). These are small-sample safeguards, not confidence claims.
The CLI disables shell and web search, and any remaining tool event invalidates
the screen. An invalid or inconclusive screen leaves the incumbent in place and
never dispatches an API confirmation.

### Decision horizon

MAINT-78 should produce a useful **retain-or-advance** result within the model
cycle. After a catalog, price, verifier prompt, or workload change, run the
no-spend readiness plan promptly and screen the incumbent against relevant
available candidates on the same eight reviewed inputs. If no candidate clears
the screen, record `retain_incumbent_on_screen` with the observed failures and
stop. If one does, run only the capped paired API confirmation and prepare a
reversible provisional selection for human review. Do not wait for the
30-day historical-case stability window, the 75-case approval floor, or the
120-case best-case Wilson denominator before producing this decision. Those
numbers govern separate statistical approval, not the current model choice.

A separate manual `confirm` dispatch supplies that screen's run ID. The workflow
refuses a stale or incomplete screen by checking input and verifier-harness
fingerprints, plus the hash of each prompt rebuilt from its pinned snapshot
**before** any API call. It also rejects unaligned inputs. It applies the configured provisional-stage thresholds at both
stages. It compares only the incumbent and finalist
on the same eight cases through the OpenAI API, disables SDK retries, and reserves
at most $5 in worst-case standard-rate cost before each pair. The estimate uses
measured API token counts but is not the provider invoice. If the paired result
meets the same observed-case safeguards, it produces a provisional proposal for
human review; it does not change `model_registry.json` itself. The owner may
approve a reversible provisional registry PR and monitor live verifier outcomes,
reverting on a false PASS or material quality regression. The small comparison
does not establish a population false-PASS rate. An API-only model absent from
the pinned CLI catalog (currently GPT-6.1 Sol) may be named explicitly in a
manual `confirm` dispatch. It reuses the completed screen's eight paired cases,
checks that the model is priced and actually absent from the catalog, and obeys
the same $5/16-call cap. Its report labels the CLI-stage exception.

This gives a usable decision during a model update cycle. The larger sample
requirements below remain the bar for a statistical `approved` status, not a
blocker to provisional selection.

### Statistical approval

Retired for `verifier-balanced` on 2026-10-30 (see Decision Principle); kept for profiles that
re-activate it.

Evaluate a case-level paired run with:

```bash
python tools/evaluate_model_benchmark.py benchmark.json --output benchmark-evidence.json
```

The evaluator computes the confidence bounds and recommendation from case-level
records. Do not hand-enter aggregate rates or recommendation rankings.

- Use a frozen, versioned corpus with owner-adjudicated expected outcomes.
- Run every candidate and baseline on the same cases and prompt version.
  The backend screen rejects a baseline before any model call unless its unique case IDs,
  expected verdicts and per-case prompt hashes exactly match the selected case set. Rerun
  the baseline on the same selected cases when using `--cases all` or `--cases evaluable`.
  Do not reuse an eight-case baseline; results from a smaller set cannot establish an
  accuracy improvement on a larger set.
- Use at least 30 cases to retain a candidate and at least 75 cases, with 10 per
  required failure category, to approve it. Categories that cannot be labelled
  from realized downstream outcomes — `stale-verifier-claim`,
  `review-thread-debt`, `missing-acceptance-criterion` — are exempted from the
  10-case floor via `approval_stage.minimum_cases_per_category_overrides` and
  need only be *represented* (≥1 adjudicated case). `scripts/verifier/harvest_verifier_corpus.py`
  can never produce them, so holding them to the machine-harvestable floor made
  approval unreachable without hand-labelling roughly 22 cases. The 75-case total
  and every statistical gate still apply to the whole corpus; raise these floors
  toward 10 as owner-labelled cases accumulate. See issue #2819.

  **Owner decision 2026-10-18 (making approval reachable).** The false-PASS gate is
  computed over expected-NON_PASS cases, so at zero errors it needs 73 of them, while
  realized outcomes supply about 8% (4 of 51), and the weekly harvest promoted nothing
  in eight consecutive runs (the verifier-decision marker it joins on is only emitted
  since about 2026-10-15, plus a 30-day stability wait). Three parameter changes follow:
  (1) `approval_stage.controlled_mutation`: cases with `provenance: controlled-mutation`
  (a real PASS PR whose evidence for one acceptance criterion is removed, objectively
  NON_PASS) count toward the NON_PASS total and the false-PASS bound, are reported
  apart from real cases, and may not replace them (at least
  `minimum_real_non_pass_cases`, now 3, real NON_PASS cases must exist; set
  `counts_toward_false_pass_bound` to false to go back to real evidence only);
  (2) `missing-acceptance-criterion` is raised from 1 to 10 because mutations supply it
  mechanically; (3) `follow-up-required` is lowered from 10 to 3 (representation)
  because resolved verifier follow-ups are too rare to reach 10. `plan_model_eval`
  reports `real_non_pass_cases` and `controlled_mutation_non_pass_cases` separately. Human approval
  of any promotion is unchanged.

  **Generated cases (issue #4113).** `scripts/verifier/generate_mutation_cases.py` builds them from captured
  verifier inputs with two mutations: `drop-named-file` removes the diff of a file the plan requires
  (a newly added file named anywhere in Tasks or Acceptance Criteria, or a modified source file a
  Tasks line names with a change verb; a modified file merely named in a run command is never
  dropped because the base commit may already satisfy it), and `fail-ci-row` turns one passing CI row
  into a failure, which the verifier input itself says disqualifies a PASS verdict. Source snapshots
  live gzipped in `config/model_eval_snapshots/`; mutant cases are recipes (`mutation_recipe`) that
  `load_case` re-derives, so they cost no storage and cannot drift from their source. Any merged PR
  with a captured input can be a mutation source, because the mutant's NON_PASS truth does not depend
  on the source's own verdict; sources outside the corpus are never corpus cases. Mutants are capped
  at two file drops plus one CI failure per PR. `max_corpus_size` rises from 150 to 200 to hold them.

  **Evaluable cases only (correction, 2026-10-18).** Scoring a judge needs an input the production
  prompt itself calls sufficient. Its coverage check flags most retrospective captures as
  insufficient (required acceptance evidence is not in the capture, or the local diff is
  incomplete), and a correct judge then answers `UNVERIFIABLE_INPUT`: that measures the capture. In the
  first generated corpus every strong judge "caught" every mutant, but with `UNVERIFIABLE_INPUT`
  rather than by finding the defect, and 7 of 8 real PASS cases were rejected the same way. The
  generator therefore keeps only mutants whose own input is sufficient (`coverage_sufficient`), the
  planner counts only evaluable PASS and NON_PASS cases against the zero-error floors
  (`evaluable_pass_cases`, `evaluable_non_pass_cases`), and the approval blockers say how many are
  missing. Measured then: 27 of 128 captured sources (21%) were sufficient; 38 evaluable mutants,
  41 evaluable NON_PASS and 16 evaluable PASS against floors of 73 and 35.

  **Practical bounds (owner direction 2026-10-18).** Meeting 73 and 35 would have needed about
  110 more captured PRs and a month of waiting for joined PASS cases, and the instruction was to make approval
  achievable. At 95% confidence a zero-error run needs 73 cases for a 0.05 bound, 35 for 0.10, 22
  for 0.15 and 16 for 0.20, so the approval gates are now false PASS <= 0.10 and false FAIL <= 0.20,
  which the corpus meets today (41 evaluable NON_PASS against 35, 16 evaluable PASS against 16). A bound
  states what the sample cannot rule out; approval stays a reversible, human-approved provisional
  selection with rollback on any false PASS and live monitoring. The false-PASS bound stays tighter
  because a false PASS costs safety and a false FAIL costs rework. Tighten both as evaluable cases
  accumulate (`bounds_note` in the policy).

  **Diagnostic-only mutants (2026-10-18).** The 22 failed-CI mutants carry `diagnostic_only: true` and
  count toward no floor: `reusable-agents-verifier.yml` already floors the verdict at CONCERNS whenever a
  CI workflow concluded `failure`, so a model that misses a red row costs nothing in production, and the
  mutation omits the "CI gate" paragraph the real input adds. They stay in the corpus for reporting
  (`--include-diagnostic` runs them). That leaves 19 evaluable NON_PASS cases (16 dropped-file mutants
  and 3 real) against a 35-case floor at the 0.10 bound; the benchmark remains a screening aid under the shadow promotion decision below.

  **Shadow promotion (owner decision 2026-10-22).** The benchmark route above is superseded for verifier judges by a 7-day production shadow with criteria fixed in advance: `docs/ops/VERIFIER_SHADOW.md`, `config/verifier_shadow.json`. The benchmark and its bounds remain a screening aid.
- Report Wilson 95% confidence intervals for task success, false PASS, false
  FAIL, and schema errors.
- Require the configured bounds and a paired success result no more than two
  percentage points below the baseline.
- Record input/output tokens, actual billed cost, and latency per case. Compare
  cost per accepted review, not provider list price alone.
- Treat prompt, schema, reasoning-effort, and retry-policy changes as new
  benchmark versions. Do not combine unlike runs.

An approved evidence record uses `kind: workload-benchmark` and
`status: passed`. The freshness gate rejects an approved decision without it.

### Advisory vs. blocking findings

`tools/check_model_registry_freshness.py` separates its findings into two
classes, and by default only one of them fails the gate:

- **Blocking (structural):** a malformed registry, a selection or slot that
  points at an absent or blocked model, or an *approved* selection with no
  passing workload-benchmark evidence. These mean work could be wrong, so they
  fail the gate (exit 1).
- **Advisory (cadence):** a review whose `review_by` date has simply passed
  (`review_overdue`, `provisional_overdue`, `selection_review_overdue`). A due
  review is not a danger signal — the provisional incumbents remain a valid
  runtime baseline — so it never fails the default gate and never blocks
  unrelated work. It is surfaced instead by the `maint-77` scheduled run, which
  opens a non-blocking tracking issue.

Pass `--strict` to fail on *any* finding (used where a PR itself edits model
configuration and should be proven fresh before merging).

## Incumbents and Candidates

The existing OpenAI, Anthropic, and GitHub Models verifier choices are recorded
as provisional incumbents. They remain the runtime baseline while the pilot is
assembled and run; catalog discovery can add candidates but cannot change a
selection. A replacement requires paired workload evidence that passes every
quality gate and an explicit approval update.

### Prepared promotions and rollbacks

`scripts/model_eval/prepare_model_promotion.py` (run by `maint-86`) can *prepare* a selection
change from a passing benchmark, but never applies one on its own. Candidates
must pass every benchmark quality gate and have known, finite, nonnegative costs.
Same-family candidates (e.g. openai `gpt-5.x`, anthropic `claude-<line>`) costing
**≤** the incumbent receive `preparation_mode=bounded`. Cross-family or pricier
candidates receive `preparation_mode=approval-required` and explicit
`approval_reasons`. The tool selects at most one candidate per provider, preferring
bounded changes, then lower cost and latency. Both modes retain
`human_approval_required=true`; preparation metadata does not authorize auto-merge.
The tool writes the registry mutation (recording the prior selection in
`selection_history`) for the workflow to open as a PR; merging that PR is the
human approval this policy requires — `human_approval_required`
stays true. The inverse path prepares a rollback to the prior selection when the
active model shows a failed workload-benchmark (a quality-gate breach).

## Catalog Discovery

Run:

```bash
python tools/discover_model_catalog.py --output model-catalog-discovery.json
```

OpenAI, Anthropic and Google (Gemini API) discovery is enabled when their API
keys are available (GitHub Models discovery was retired with that provider on
2026-10-31). Google reads `VERIFIER_GEMINI_API_KEY`, else `GEMINI_API_KEY`; a
provider read for the first time is recorded as its baseline
(`first_observation`), not reported as a list of new models. The
weekly maint-77 workflow rewrites its tracking issue's body with the diff and
comments only when a provider added a model since the recorded baseline (or on
a structural finding).

Scheduled and manual maint-77 runs then record what they observed into
`catalog_baselines` (`--record-baselines`) through an auto-merging PR on the
`model-catalog-baselines/auto` branch, the same merge path as maint-79. Each
addition is therefore reported once. When the OpenAI and Anthropic catalogs
were read (the selections' providers, `REVIEW_PROVIDERS`), the
same PR renews the registry-wide `review_by` by 30 days, once fewer than 14
remain: that date covers the catalog review, which the run has just done. A
catalog that could not be read is not renewed, so the date lapses and the
finding appears. An unread Gemini catalog does not hold the selection review;
the pin check names it instead (below). Selection `review_by` dates are owner decisions and are never
renewed automatically.

Maint 77 then runs `tools/check_model_pins.py` on every pinned model, on both
pathways: `cli` pins (the model table and agent registry, run by the Codex and
Claude CLIs) and `api` pins (verifier selections, verifier shadow candidates,
LLM slots and their backup chain, the paired-verify policy, LangChain scripts),
plus model defaults in workflows and evaluation tools. A pin is stale when its
model is retiring, when its provider lists a newer version of the same family,
or, for an `api` pin only, when the provider's API catalog read in that run no
longer lists it. Stale pins become the "Move pinned models to current catalog
versions" issue (owner decision 2026-12-06 on #5356: every model moves to its
current version, repo-wide). agy (Gemini CLI) ids are reported as unchecked:
the Orchestrator checks them against agy's advertised models. Paired-screen
model lists (`SELECTION_FOLLOWER_SOURCES`) must name the registry incumbent, so
there the incumbent follows its selection: only the evidence-gated selection
pin reports it stale, and the other ids on those lines are still checked. A file that names
a model must be declared in the tool's `JSON_PIN_SOURCES`, `TEXT_PIN_SOURCES`
or `NOT_PIN_SOURCES`, or `tests/tools/test_check_model_pins.py` fails.

The same run checks the fleet repositories' own code. Maint 77 shallow-clones
each repository named in `config/fleet_model_pins.json` and reads the pin
sources declared there (all `api`: the apps call provider APIs). Stale pins in a
repository go on a "Move pinned models to current catalog versions" issue in
that repository, opened, rewritten or closed each week with `OWNER_PR_PAT`.
In a declared JSON file every model id is read, with or without a `provider`
beside it, except text under a prose key (`JSON_PROSE_KEYS`, such as `why`) or
a string marked `model-pin: not-a-pin`.
Files Workflows overwrites on every sync are checked here at their source;
`create_only` files such as `config/llm_slots.json` belong to the consumer
after the first sync and are declared per repository. A fleet file that names a
model without being declared, a declared file that is gone, and a repository
that could not be cloned go on this repository's issue as declaration tasks:
unknown is reported, never counted as current. OpenAI ids with no named family
(`gpt-5.2`, `gpt-4o-mini`) move within their own family (`gpt-5.5`,
`gpt-5.4-mini`).

A newly observed model becomes a candidate. It never changes a selection until
the benchmark and human-approval rules are satisfied. This is the mechanism
that keeps the system current without converting a provider release into an
unreviewed production change.

## Review Triggers

Review at least every 30 days and immediately after any of:

- provider catalog or durable pricing change;
- material prompt, output schema, workload, or retry-policy change;
- observed quality-gate breach;
- selected model lifecycle or availability change.

Update the facts and catalog baseline first, run the paired benchmark, attach
evidence, then update the explicit selection. Maint-68 propagates the registry;
consumer slot provider preferences remain intact.

### Replayable corpus evidence

`maint-79` harvests only PR outcomes joined to a bot-published
`verifier-corpus-decision/v1` record. The comparison verifier records the PR head,
evaluated merge SHA, repository/PR, run ID and attempt beside the durable report.
A candidate retains that decision and its comment URL. A stable merge without a
matching decision is excluded; a NON_PASS decision cannot become a clean PASS
just because the PR merged. Provider errors and unavailable reviews are not
benchmark verdicts. A failed merge CI check floors the structured verdict to
NON_PASS even when every provider says PASS. Missing or invalid CI-gate context
suppresses publication rather than creating unverifiable benchmark evidence.
Historical reports without these fields are not backfilled
from merge metadata. They can enter future harvests after fresh verification.

Case identity includes repository, PR, head and verifier run/attempt. Replaying
the same evidence does not duplicate a case. Existing adjudicated corpus entries
keep their historical identifiers. The staging file is FYI-only; a staging-only
PR does not grow approval metrics. Only additions to `model_eval_pilot.json` count
as promotions, and existing category/size caps and model approval policy remain.

### Optional native capacity facts

`config/model_registry.json` retains schema v2 and existing selection decisions.
A model row may additionally contain `native_capacity`, consumed only by expanded
verifier preflight through `tools.llm_registry.native_capacity_facts_for`. This
optional metadata does not promote, select or route a model. Only exact Terra and
Sonnet 5.5 rows currently have reviewed facts. A selected entry without valid facts
fails closed; existing shared builders and standard verification remain unchanged.
See [consumer maintenance](https://github.com/stranske/Workflows/blob/main/docs/ops/CONSUMER_REPO_MAINTENANCE.md) for the closed field
schema, official provenance and finite code-owned native transport constraints.
Catalog discovery must not synthesize capacity facts or infer future model support.
