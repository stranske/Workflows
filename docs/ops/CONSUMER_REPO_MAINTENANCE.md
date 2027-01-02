# Consumer Repository Maintenance Guide

## Canceled ordinary Agents Guard recovery

For a sealed generated PR with a missing or failed qualified
`Health 45 Agents Guard / guard` context, Maint 71 inspects the original
`pull_request` event on the exact current head. Only a terminal cancellation
with a complete zero-job attempt may request a full rerun of that original
event. Label-triggered `pull_request_target` results cannot replace it.
Changed heads, active Guard writers, partial or unreadable inventories, failed
or security-held runs and cancellations with jobs do not authorize this repair.

A trusted PR comment binds each rerun claim to repository, PR, head, original
run/attempt and frozen plan/source. It is written before the non-retried API
request. Later rounds retain that claim and reread the original attempt instead
of posting again. An uncertain response never releases a claim. Its drain is
readback of the original attempt and durable native request report; admission or
publication failures require repair of the named original workflow step. Three
successive canceled attempts require workflow-admission repair and a new PR
event. A real current-attempt PR-qualified success is required before recovery
clears; neither a rerun request nor an ordinary workflow success grants merge.
Inspection also covers a raw Guard result without its qualified context, even
when branch protection names only Gate: a label event's successful `guard` job
can otherwise conceal the canceled ordinary event. This does not add a new
required-context policy; the original-event proof still controls any request.
Actionable refusal hints reach the handoff without replacing independent check
or review blockers. Recovery always uses the writer mutex, including reusable
calls inherited from a review-reassessment event.

The optional `agents_guard_recovery_json` Maint 71 input accepts up to ten exact
`repository`, `pr` and `head_sha` targets. It runs only from deployed `main`,
shares the native stable-PR writer mutex, saves an `agents-guard-recovery`
artifact and skips the normal merge/source-refresh job. `dry_run` inspects
without writing. This bounded mode supports operational verification and repair
without advancing another delivery's lifecycle.

## Legacy canary history reconciliation

A terminal historical UNKNOWN is retained as UNKNOWN. It no longer blocks a
scoped refresh solely because its old native artifact is incomplete when a
later accepted baseline accounts for the selected files in every canary.
Its authenticated compiled plan must deliver those paths for that repository;
unselected, excluded and create-only preserved files do not establish coverage.
The native reader verifies the original attempt versions, the latest merged
signed native canary PRs and their authenticated producer/plan bindings, merge
ancestry, current default-tree blobs and modes, stable refs and active writers.
The baseline merge must follow every covered attempt's terminal observation.
Changed or retired files, missing evidence, a rerun or active writer fail closed.

Coverage is a process-local observation bound to the current request and payload;
saved reports and caller-supplied flags cannot grant admission. Current refs and
attempts are reread before the observation is accepted. A newer open delivery
for another source/plan remains its own blocker, with the drain to follow that
existing delivery rather than replace it. Reconciliation never rewrites an old
receipt, declares cancellation to mean no writes, releases a lock or reopens a
completed campaign. Diagnostics report historical UNKNOWNs, baseline coverage
and current ownership separately.

Maint 71 caches positive terminal Maint 68 receipts across its steps and later
trusted default-branch runs. Current Actions run inventory is still read; a new
attempt, head or update invalidates the cached receipt. Active or unknown
outcomes are never cached as completed. Cache keys include repository, canary
roster, default branch and reader version; corrupt entries fall back to native
verification. This does not discard old unknown writers or expire their custody.

Saved refresh diagnostics deduplicate historical run lists and retain compact
run/attempt/head/disposition records. Compiled plan bodies are referenced by
identity and digest; their original producer artifact ID and archive digest
remain in the receipt. These diagnostic references do not authorize mutations:
the executor uses the complete live/native state before serialization.

This document outlines the process for maintaining workflow system consistency across consumer repositories and debugging issues that may affect multiple repos.

## Integration repository manifest subset

Maint 69 delivers manifest-declared scripts and their JSON runtime dependencies
under `.github/scripts/`, the coverage guard, and retired workflow/script file
removals to Workflows-Integration-Tests. Both string and mapped `skip_repos`
exclusions apply. Copies use the declared `source_tree`, defaulting to root for
scripts and the consumer template for workflows, with no fallback to another
tree. The sparse checkout includes the template coverage guard. Validation
loads the delivered keepalive module from an empty target and compares the
delivered guard bytes to its template source before shipment.
Integration's coverage guard reads the Full 3.14 report and trend from a single successful
default-branch CI push attempt. Changes to the guard template trigger Maint 69 on main.
Maint 69 passes an absolute workspace path to the API setup action so its
vendored dependency preparation and cleanup resolve the same directory after
the action changes into it.

## Non-package test dependency declarations

The managed `scripts/sync_test_dependencies.py` audits `[project]` dependencies
and extras when that table exists. A repository without `[project]` may instead
use its canonical `requirements.lock` in the same configuration root. This
fallback accepts blank/comment lines and unconditional `name==version` pins
only. Includes, editable installs, URLs, pip options, extras, ranges, wildcard
versions and environment markers fail the audit; the script does not follow or
execute them. Run the check from the repository root to find imports missing
from the selected declarations:

```sh
python scripts/sync_test_dependencies.py --verify
```

In a package repository, add missing test dependencies to the `dev` extra in
`pyproject.toml` with:

```sh
python scripts/sync_test_dependencies.py --fix
```

Review the declaration changes, then regenerate the lock using that
repository's recorded command. For Workflows, use the command in the
[lock header](../../requirements.lock). Rerun the verification command after
regenerating the lock.

For non-package repositories, `--fix` succeeds without changes when imports are
already declared. Otherwise it refuses to rewrite the lock or create a package
project table: maintain the pins through the repository's existing dependency
process, then rerun the audit. A lock file cannot mask an undeclared package
project dependency.

## Dependency candidate runtime and evidence preservation

Workflows Renovate candidates retain the shared Python 3.14 runtime ceiling;
advancing to Python 3.15 requires a coordinated runtime-policy migration.
Frozen reviewed packets under `config/verify_paired/` are excluded from dependency
rewrites so their authenticated byte digests remain reproducible. Dependency
updates must align explicit action-pin assertions with the selected revisions.
The #4271 delivery retains the existing app-token revision, Maint 68 producer,
and ordinary verifier-follow-up workflows: those surfaces have reviewed
whole-file or job-byte identity contracts. Their dependency revisions need a
separate coordinated provenance update. The internal backplane-contract workflow
also retains its existing revision; its registry lifecycle failures predate this
dependency shipment.

The #4271 promotion also aligns mypy 2.4.1 and pytest 9.2.0 across source,
consumer/integration mirrors and the requirements lock after the required
compatibility suite reported those two stale pins. AnyIO is constrained to
4.15.1 or newer because older pytest plugins import the deprecated `CallSpec2`
alias and fail at startup under pytest 9.2 with warnings treated as errors.
The lock resolves that supported plugin version; warning enforcement remains
unchanged. The existing CI expression `not quarantine` is now declared in
the pytest marker registry, as pytest 9.2 validates marker expressions even when
no collected test carries that marker. No test is newly quarantined or skipped.
Python stays at 3.14.

Gate test-quality installs declared development extras before running acceptance
tests, then removes the head project distribution before testing archived base
code. This supplies test imports without allowing the installed head to mask base
behavior.

## Delivery scope and production checks

Maint 71 unscoped and `dev-tool` reports account for recent trusted same-repository
`deps/sync-dev-versions-*` candidates, including merged and closed-unmerged PRs.
A read-only GraphQL search per target follows cursors for at most three pages
(100 candidates per page, 300 total), de-duplicating repeated PRs. The JSON
report retains these observations under `dev_tool_candidates`; repository-qualified
disposition lines appear in both the run log and job summary. Unavailable or
truncated history is explicitly marked and cannot establish `none open`.
These historical observations do not enter merge selection, branch cleanup,
handoffs, or counts of actions performed by the current run.

Sync and dev-tool/dependency maintenance distribute a fixed source revision and
payload to a finite consumer roster. Main advancing or a new incidental finding
does not change that shipment. Complete it with actual merged/no-change results,
recording material exceptions separately from passing functional validation.

Block only affected consumers/components for concrete shipment-caused production
breakage: installation/resolution failures, required imports/build/tests, workflow
or agent execution, access/security, or critical correctness failures. Use current
logs and focused compatibility checks. Preserve required checks, exact head/source
bindings, repository protection, permissions and single-writer ownership. Missing
required production evidence stays blocking; an optional provider report or broad
source-issue acceptance is not a separate condition for qualified delivery.

Incidental lint/style, pre-existing defects and improvements are handed off once
to their repository owner. Classify findings by demonstrated delivery impact, not
by a review badge or the mere presence of a thread. The authorized owner can record
and resolve an evidence-backed nonblocking disposition without pretending the
reviewer accepted a fix. No automatic source repair, repeated general review,
verifier follow-up PR or capacity-extension loop belongs in this delivery task.
A separately authorized repair remains bounded; exhaustion stops engineering,
not ready delivery. Isolate an unfit component or retain its known-good version.

`config/consumer_sync_review_policy.json` selects `integration-only` for generated
deliveries: Maint71 prepares the immutable payload for consumer Gate checks without
requesting another general review or waiting through a synthetic review interval.
It records `integration_checks_required`, never a fabricated reviewer PASS. Current
required CI, active findings, head/source/plan bindings and final merge checks are
still enforced. An incidental active thread needs an explicit owner disposition;
it is not silently ignored. Consumers' branch protection is never weakened.
Legacy review mode remains available when `generated_delivery_review` is absent.

### Shipment branch cleanup

Maint 68 accepts `cleanup_branches` (default `true` for existing maintenance).
Set it to `false` for a shipment that must preserve branches. The explicit
policy is retained by Maint 71 reports, durable handoffs, grouped continuations,
canary refresh and promotion. A same-plan false restriction cannot be widened
by another continuation row. It disables obsolete-branch cleanup, stale-duplicate branch deletion and the
explicit post-merge deletion call. Missing legacy fields keep their existing
default; malformed typed handoff values cannot authorize a continuation.
Repository-configured automatic deletion on merge is independent; these workers
do not change repository settings or recreate automatically deleted refs.

### Sealed Gate recovery

Maint71 requests a full PR-event Gate rerun when authenticated seal-only failure
proof shows that the metadata snapshot predates the current exact-head seal.
A failed-jobs rerun can reuse the successful pre-seal resolver; the workflow-level
start time alone does not prove that the current seal was read. For resolver-based
Gates, use the latest attempt's unique successful exact-head resolver timestamps.
Missing, conflicting or unreadable resolver evidence never proves freshness. A
legacy first event created before sealing proves only an old snapshot; a later
start time cannot make it fresh. Repeated legacy attempts require migration,
rather than another automatic request.
Active runs are not duplicated, fresh post-seal test failures remain blocking,
and workflow security approval holds require their own authorized review.
Previously accepted unchanged-payload canary qualification is retained.

A newest exact-head `pull_request` Gate that ended `cancelled` reached no
verdict. Consumers whose Gate runs on `labeled` with a cancel-in-progress
concurrency group cancel that run when the seal's own Gate rerun takes the
group, often before its resolver starts, so its freshness can never be proven.
Maint 71 requests a full rerun of that run and prints
`seal: <repo>#<n> gate cancelled run=<id> attempt=<k>; drainable by rerun`. An
older successful run is never accepted in its place. Any active exact-head Gate
attempt, including a rerun of an older run ID, is awaited instead, because a new
rerun would cancel it. At `CANCELLED_GATE_MAX_ATTEMPT` (3) the request stops and
prints `cancelled Gate rerun exhausted (<k>/3); drainable=0`. Only a new head
event or the owner can clear it after that.

Every completed exact-head Gate prints
`seal: <repo>#<n> gate run=<id> conclusion=<c> attempt=<k>/<bound> drainable=<d>`.
Re-runs of a completed Gate on one head stop at `PASSING_GATE_MAX_ATTEMPT` (6),
well below GitHub's 50-attempt limit. When the bound is reached, or the latest
attempt ended `startup_failure` (no resolver job, so freshness can never be
proven), `evaluateSealedGate` returns status `base_refresh_required` instead of
`unknown`, and Maint 71 reports `stable_base_refresh_required` for Maint 68. The
refresh creates a new head, which resets the count. A Gate that already
evaluated the current seal is still accepted; an older one never is.

A strict-checks restage of a behind delivery records the head it was requested
for in `review_evidence.base_refresh_head_sha`. While that head is unchanged and
still behind, the integration-only staging pass reports
`stable_base_refresh_required` again (with promotion evidence on a promoted
branch) and does not reseal or re-run the Gate. Maint 71 never calls
`updateBranch` on a generated delivery; Maint 68 owns its head.

Gate summaries that read `GITHUB_EVENT_PATH` must refresh that file from the
identity-checked `resolve-pr` snapshot in the **same `run` action** that invokes
`gate_summary.py`. The runner restores the original event between actions, so a
separate `github-script` hydration is insufficient. Customized summary jobs need
the direct resolver dependency and `GATE_PR_JSON` environment binding; preserve
all existing required tests, coverage policy and exact-head seal checks.


### Finding relevance evidence

`evaluateSyncFindingDispositions` in [the sync PR merge contract](../../.github/scripts/consumer_sync/sync_pr_merge_contract.js) is the shared
pre-seal, final-merge and canary relevance contract. Its four dispositions are
`shared-source`, `sync-caused`, `unrelated`, and `unknown`. Only `unrelated` is
nonblocking at this layer. A consumer-owned path can still be a sync-caused
incompatibility; bot identity and manifest membership never establish causality.

An authorized publisher (`stranske` or `stranske-automation-bot`, the existing
source-owned resolution authority) records a completed causal assessment as one
PR conversation comment whose entire body is:

```text
<!-- sync-finding-disposition:v1 {JSON object} -->
```

The object uses schema `sync-finding-disposition/v1` and requires:

- `repository`, integer `pr`, full `head_sha` and `source_commit`, `plan_id`,
  and `delivery_generation`, all matching the current delivery record.
- `thread_id` and `thread_fingerprint`, computed with
  `syncFindingFingerprint` over the complete thread identity, path, comment IDs,
  bodies, authors and update times. New or edited conversation invalidates it.
- `disposition`, a concrete `rationale`, nonempty `evidence_urls`, an explicit
  `remediation_owner`, and a future ISO `expires_at`.
- For `unrelated`, `handoff_url` names an existing open issue in that same
  consumer repository, assigned to `remediation_owner`. Maint 71 fetches it;
  deleted, inaccessible, closed, unassigned or PR references fail closed.

The publisher owns the substantive causal judgment. The executor authenticates
the publisher and comment URL through GitHub, validates the complete binding,
fetches the handoff, and rereads the head, delivery identity and full finding
conversation afterward. Before sealing, the classifier derives the expected
binding from the selected PR and delivery record; an internally valid packet
from a different head, PR, repository, source, plan or generation cannot exempt
that delivery. A head change requires a renewed owner classification.
Pre-seal validation uses the source-owned authority list and current clock;
packet-supplied validation controls cannot authorize an author or renew an expired record.
Arbitrary PR prose, quoted protocol examples, supplied
`verified` booleans, stale records, conflicting current records, incomplete
pagination and missing policy cannot grant an exemption. Publishing a record
does not run a repair, create a local issue, resolve a thread or impersonate the
originating reviewer.

Canary evidence retains `active_review_thread_count` unchanged, the delivery
generation, and a `review_disposition` packet with authenticated comment and
handoff snapshots and full findings in the executor artifact. Promotion inputs
carry a compact packet: review body content digests plus comment identity, author
and update metadata, complete owner records, and only the handoff fields the
evaluator consumes. Each packet must fit 16,000 UTF-8 bytes; aggregate dispatch
inputs must fit 60,000 bytes before any API call. Oversized owner records fail
closed with a concrete size hold rather than a repeated remote dispatch failure.
The shared validator recomputes eligibility;
it never trusts a stored `blocked: false` summary or a supplied trusted-actor
list. Maint 68's phase selector calls this same JavaScript validator for nonzero
review debt; an unavailable Node runtime or invalid response blocks promotion.
These snapshots are evidence under the existing authenticated source/artifact
provenance boundary, not signatures that make caller-invented JSON authoritative.
Mixed findings retain every shared-source, sync-caused and unknown blocker.
An active-debt exemption requires `evidenceComplete: true`; a missing flag or
any nonboolean value blocks at both pre-seal and canary validation.
Review counts must be nonnegative integers; null, boolean, string and array
values remain unknown and blocked rather than being converted to zero or one.
An attached disposition packet is validated even when the reported active count
is zero: active findings or incomplete snapshots contradicting that count block
promotion. Legacy zero-debt rows without a disposition packet remain valid.
An attached packet must retain a complete binding matching its canary row's
repository, PR, head, source, plan and generation even when its finding snapshot
is empty. Substituting the row's identity cannot renew another delivery's evidence.

Required checks, approvals, security, delivery integrity and branch protection
remain independent gates. GitHub may still require all conversations resolved
after the relevance contract accepts an unrelated handoff. Maint 71 reads the
applicable active branch rules and legacy protection when unresolved threads
remain, including outdated conversations. Both fleet preparation and the final
exact-head boundary refuse before merge when resolution is required. Unknown
policy reads retain an explicit retry action; a resolved inventory needs no
policy read. The drain is the worker's evidence-backed disposition and truthful
thread resolution, never treating `isOutdated` as `isResolved`. A refused merge is
also reported as `merge_blocked_repository_policy` when GitHub names comments or conversations;
there is no admin bypass or automatic resolution. This correction neither clears
the existing shared-code blockers nor adds a campaign #1836 prerequisite, opens
a campaign, or authorizes any consumer message or modification.

For an unresolved outdated finding on any delivered file (workflow, script, or
doc) that repository protection requires resolved, Maint 71 automatically issues
the same bound `request_stage: outdated-reassessment` request during its pass
whenever required conversation resolution blocks merge and no bound request yet
exists for that thread and head (the trusted manual `maint71-review-reassessment`
dispatch also remains supported; both jobs share the `maint71-review-reassessment-${{ github.repository }}`
job-level concurrency group with `queue: max` so automatic and dispatched
reassessment writes serialize and never post duplicate markers). Supply (or derive from Workflows history) the
existing exact delivery binding, the merged Workflows `source_fix_pr` number,
and the SHA-256 `finding_sha256` of the original in-thread comment body. The
merged source PR (base `main`, repository `stranske/Workflows`) must have a
merge commit equal to or an ancestor of the delivery's `source_commit` and must
have changed the consumer template (`templates/consumer-repo/<path>`) or
manifest-declared root source for the finding. The generated head must carry
that source's exact blob, and the original finding commit must carry a different
blob. Maint 71 checks the live conversation policy, re-reads the head and
finding, and posts at most one bound inline request. An existing exact request
is reused. If the POST outcome is uncertain, inspect the original thread for its
durable marker before retrying. The request supplies no disposition or merge
authority. The originating reviewer's exact acceptance or the existing
independent verification contract still governs resolution.

Maint82 retains its bounded ten-minute continuation sweep: consumer CI completion
does not yet provide a native event wakeup for every delivery stage. The local
worker follows active CI in the same run; the sweep is recovery and does not
license dormant actionable work. Closed campaigns stay closed.
Maint 82 compares active Maint 71 continuation titles after collapsing whitespace,
because native run names may contain a newline before the continuation key.
Maint 71 uses the existing repository-dispatch path to announce a completion
run ID; the notification itself grants no authority. Maint 82 reads the exact
canonical run if absent from the bounded history page. An early wake retains
the pending run ID in the campaign marker until terminal success or failure;
only observed success can acknowledge a key. Successful exact-key acknowledgments
are persisted in the existing campaign marker for as long as that key remains
queued. They survive process restarts and workflow-history eviction; replaced
or terminal intents retire their acknowledgments. Only successful canonical
Maint 71 runs on the default branch can supply them. Failed attempts and new
material-state/due keys remain eligible. Acknowledged rows are removed before
lane selection so they cannot starve a newer due key. The same observed history
is reused for active-writer checks. Completed delivery does not count as an
active writer for candidate priority.

Maint 68 checks frozen source identity before honoring `force`. An unbound
refresh of an existing same-plan signed candidate inherits that candidate's
source and requests an exact-plan replay before any consumer mutation. Every
downstream job in the replay therefore uses the frozen source; tooling revision
is reported separately. An explicit expected-plan/source tuple remains the
supported recovery input, including correction of a wrongly bound candidate.
`force` bypasses the content-digest guard only. It cannot implicitly select a
new release source merely because Workflows main advanced.


## Post-merge verifier security boundary

The root verifier caller intentionally uses its repository-specific post-merge CI
and has no coarse state fingerprint. The consumer caller retains checkbox
fingerprinting; model modes use the shared reusable collector's authoritative
verification-event/assessment deduplication after collection. Both callers expose
and forward the same repeat-event inputs and preserve identical immutable
acceptance-command gates. These reviewed differences are fingerprinted in
`config/template-drift-allowlist.txt` pair 14; they are not permission to diverge
shared lifecycle semantics.

The source and consumer `agents-verifier.yml` callers intentionally retain
`pull_request_target: labeled`: verification of an already merged fork PR needs
base-repository secrets. A job-level gate rejects unmerged PRs and every label
except the exact `verify:checkbox`, `verify:evaluate`, and `verify:compare` set
before checkout or secret use. Manual dispatch still rechecks the PR's merged
state through the API. Applying these labels requires repository label permission;
manual dispatch requires workflow authorization. A fork author's identity alone
does not authorize verification.

Caller helper checkouts and the reusable caller-repository checkout explicitly
use `github.sha`, the base commit for `pull_request_target`, never a PR head ref.
The separate Workflows helper checkout uses the existing resolved default branch.
All these checkouts disable credential persistence. PR descriptions, diffs,
comments and artifacts remain untrusted input data for verification, never a
source of executable workflow helpers. Merging code admits it to the trusted
base; this contract does not protect against malicious code a maintainer merges
or a privileged user dispatches from a branch they control.

Workflow defaults grant no permissions. The source caller check job reads contents
and PRs; the consumer check job also reads issues to bind linked-source Tasks and
Acceptance Criteria into its existing changed-input fingerprint. Both use their
workflow token without PAT/App rotation. Unchanged plan inputs still skip, and
incomplete linked-source discovery fails closed rather than hashing a partial plan.
The verifier job
reads contents, issues, Actions and Models and writes PR comments; the consumer
fingerprint store alone also needs PR write. Issues write is unnecessary because
the legacy automatic issue-creation step is disabled; enabling that behavior
requires a separate permission review. The optional checkout App token is scoped
to contents read on the caller repository; the public Workflows helper checkout
uses the workflow token. Existing API retry plumbing still accepts the declared
App credentials; installation permissions and credential rotation remain a
separate shared-library contract.
The reusable call passes exactly its six declared secrets, including the existing
lowercase `workflows_app_id` and `workflows_app_private_key` keys. No repository
secret inheritance is permitted. Fingerprint outputs enter shell steps through
quoted environment variables; the standard v2 and expanded v7 fingerprint
contracts and success-only persistence remain unchanged.

The two inline `zizmor: ignore[dangerous-triggers]` comments disposition only
the necessary trigger nodes on these callers. They do not waive injection,
permissions, credentials, secret inheritance, or other workflows. The production
YAML security tests exercise merged/fork/exact-label boundaries, reject manual
verification of unmerged PRs, check the executable checkout refs and declared
secret mapping, and execute shell injection payloads as inert data. Removing
`pull_request_target` would prevent the intended post-merge fork secret access;
expanding this exception requires an independent trust-boundary review.

## Verifier canary review recovery

Named review-evidence destinations include both PR body and PR description.
Their editor, field, textarea and preview suffixes use one shared grammar in
channel recognition and destination alternatives: an explicit `or` permits
either channel, while `and` retains both obligations. This does not turn UI
product requirements into reviewer-delivery obligations.
Optional presence predicates use the shared delivery-modality grammar before
checklist fallback, so expanding alternatives cannot revive residual evidence
nouns as mandatory overall evidence. Independent mandatory clauses still gate.
Mandatory checklist noun phrases such as `Test evidence in a PR comment`
retain their destination even without a delivery verb. Optional/prohibited
evidence, product behavior and quoted examples remain subject to the shared
polarity, modality and literal boundary rules.

Reusable Python CI scope includes Python modules at the repository root and
under arbitrary flat-layout package directories, not only `src/`, `scripts/`,
`tools/` and `tests/`. This conservative language-level scope avoids silently
skipping application changes in packages such as `pa_core/` or `dashboard/`;
requirements*.lock inputs also select Python scenarios because lock-only
dependency graph changes are test inputs. Documentation-only and unrelated
JavaScript lock changes still select no Python scenarios.

### Bounded input-limit recovery

After inspecting an actual incomplete verifier report, manual `Agents Verifier`
dispatch may select `evidence_profile=expanded`. Standard remains the default;
this is not an automatic retry or a verdict override. Expanded permits 1,000
retained review records and 1 MiB of combined comment text, with at most ten
collected pages per comment endpoint, plus one bounded re-read of those pages
when pagination was needed. Associated-run discovery follows at most two pages
per exact head/merge SHA, retaining at most 200 distinct runs globally. Artifact
lists follow at most four pages per run, within a global 400-record ceiling.
A full page without count or Link metadata requires another bounded read to prove
completeness. Short pages with a remaining count or next link also require another
read. Changing, appearing, disappearing or malformed totals, missing IDs or IDs
that are not positive safe integers, repeated IDs, oversized pages and empty nonterminal pages
cannot establish completeness. A failed later page preserves earlier findings.
Reference-bearing body, comments and linked issues must all be complete before
explicit exact-head references can skip unrelated associated-run discovery.
Missing comment content cannot be replaced by associated jobs.
Paginated comment records require positive stable identities, checked before
body filtering. Each channel tracks its own IDs and observed monotonic direction;
duplicate IDs, direction changes or missing paginated identities keep discovery
unavailable while retaining earlier findings. Both ascending and descending
stable listings are supported because endpoint ordering differs.
Duplicate-free ordering alone cannot detect deletion-induced boundary shifts.
Before declaring a multi-page comment source complete, re-read every collected
page once, including its terminal link boundary, and compare SHA-256 signatures
of ordered identities, bodies, authors, URLs and next-page presence. Changes,
malformed responses and transport failures retain earlier findings but mark
the source unavailable and prevent an incomplete explicit reference union from
suppressing associated-run discovery. This bounded stability observation is not
a transactional API snapshot and performs no retry loop or unbounded recovery.

Archives retain the 4 MiB compressed, 80-entry and 128,000-rendered-character
per-archive bounds. Collection also has global 32 MiB downloaded, 64 MiB extracted
and 4 MiB rendered-text ceilings. Declared sizes are checked before download and
actual buffer sizes afterward; an oversize response fails closed. Extraction
charges raw stdout bytes before UTF-8 decoding or rendering (including invalid
UTF-8), and headings/separators count toward characters.
NDJSON is supported alongside JSONL. Unsupported payloads, expired artifacts,
entry overflow and read/extraction failures remain actionable gaps alongside any
complete siblings. The context records separate page, record, character, archive,
entry, unsupported-payload and provenance counters and failure reasons.

Expanded prompt allocation is 16,384 context, 1,048,576 diff and 131,072 evidence
estimated tokens (four characters per allocation unit). The existing 8 MiB diff
fetch and 300,000-character context-diff ceiling remain. These allocation units
are **not model token counts**. Only for explicit expanded recovery, before each
evaluation, comparison arm and schema repair generation, the verifier counts the entire native request through the
resolved client's SDK token-count endpoint and reserves its complete actual request
output ceiling (including thinking). It requires the source-owned exact-model contract's
positive independent input, context and output limits, enforcing
input <= input limit, input + actual output <= context limit, and actual output
<= output limit. An input-only ceiling never reserves output a second time.
No approximate tokenizer, automatic truncation, stateful unseen context or model
replacement is allowed on capacity failure. Native counter or profile absence is
NON_PASS, including authentication failure while counting; it never authorizes
an alternate judge. Capacity receipts are retained as `verifier-capacity-checks.jsonl`
for both evaluate and compare, including failed generation attempts.
Workflow artifact extraction accepts `.patch` and `.diff` as untrusted text,
including the verifier's own `verifier-pr-diff.patch` in comparison archives.
The existing filename safety checks and finite entry, byte and character limits
still apply; oversized patches and unsupported siblings remain incomplete.
The managed `tools/verifier_capture_obligation_manifest.py` dependency names
every captured changed-code and acceptance source in a v1 obligation manifest.
The Python CLI records this manifest before evaluation, embedding it as
`capture_obligations` in an existing input snapshot only after its raw context
SHA-256 matches. Existing conflicting obligations or stale snapshot identity
abort evaluation without repairing the identity. Context, diff and summary
captures are not rewritten. A standalone manifest is emitted beside the context;
the existing comparison snapshot upload retains the embedded inventory.
The CLI also emits `verifier-capture-byte-inventory.json` and embeds
`capture_byte_inventory` in existing snapshots. Its v1 contract indexes all raw
context and supplied diff bytes in deterministic 65,536-byte ranges with half-open
offsets, whole-input hashes and input/hash/offset range identities. Empty inputs
have zero ranges and retain their whole-input hash. Existing conflicting range
inventories fail closed before snapshot writes; they are never silently rebound.
These binary ranges may split UTF-8 characters and must be reassembled before
decoding. They are a reassembly foundation, not semantic obligation packages,
provider requests or evidence-completeness claims. Truncated and unavailable
proof remains insufficient even when every captured byte is indexed. Cross-proof
obligation binding, semantic partition acceptance and live native acceptance remain
outstanding.
The CLI now also emits `verifier-capture-reassembly-contract.json` and embeds
`capture_reassembly_contract` in existing input snapshots. This v1 contract binds
the canonical obligation manifest and complete byte inventory by SHA-256. Every
obligation and gap receives a stable identity tied to both hashes and its original
position/value. The shared `required_range_ids` list is a conservative global
dependency floor: every obligation and gap depends on **all captured inputs**.
Changing any captured byte or gap changes the contract identity. An existing
conflicting contract fails before any snapshot or sidecar is rewritten and before
provider evaluation. JSON boolean and integer values are distinct during validation.
This freezes the evidence floor without claiming semantic independence or
recovering unavailable bytes. A later planner must prove any narrower package,
including governing source, RED/restoration/GREEN evidence and cross-proof
findings; it must not split arbitrary ranges into independently accepted proofs.
The contract preserves capture insufficiency and all gaps. It does not authorize
acceptance-bearing partition execution, alternate judges, reduced output reserves
or partial-arm PASS.

The offline `python3 -m tools.verifier_proof_resource_plan` diagnostic takes
`--context`, optional `--diff`, `--inventory`, and a fresh `--output` path.
The inventory contains `expected_archives`, `archive_paths`, and `metadata_paths`.
Each expected archive binds its artifact ID, repository, run ID, head SHA, raw
archive SHA-256/byte count, and retained authenticated metadata SHA-256. Paths are
keyed by artifact ID. Metadata identities and raw archive hashes are checked
before every member occurrence is listed in original directory order. Duplicate
names/content remain separate provenance occurrences. This function does not
authenticate GitHub; its caller must retain the authenticated collection packet.

The planner charges all ZIP member sizes against one unchanged cumulative 64 MiB
extraction ceiling, including repeated content and unsupported members. It never
decompresses members, resets counters per package, renders proof, or calls a
provider. CRCs and sizes are declared ZIP metadata, not verified member-content
hashes. The complete capture contract (including all original gaps) remains
global. Output is always `admitted=false`, with explicit semantic-closure and
native-result-matrix blockers even when resource accounting fits. A resource
plan is not a semantic package; it adds an executable admission boundary before
the still-outstanding governing/code/RED-restoration-GREEN cross-proof planner.
Finite archive/member metadata bounds reject the whole plan rather than returning
a clean subset. Existing output receipts are never overwritten. Native fit,
exact judge execution, proof sufficiency, and whole-source acceptance remain
unproven; the verifier execution path and its NON_PASS floor are unchanged.

Expanded preflight derives obligations from the builder-owned pre-CI inventory,
checks complete prompt coverage and exact prepared-prompt equality, and retains
both inventories in the capacity receipt. Missing, malformed, unavailable,
omitted or truncated required sources block before native counting or generation.
An exact-model overflow retains the obligations and full counted request outcome;
semantic partition acceptance remains unimplemented. Neither this manifest nor
ordinary workflow success closes the unresolved authenticated live-capture gaps.

For local diagnostic recovery, set `VERIFIER_EVIDENCE_PROFILE=expanded` and
`VERIFIER_PARTITION_RECOVERY=diagnostic` on the existing evaluate/compare CLI,
and use `--json` to retain the complete `partition_recovery` report. Recovery
starts only after a complete captured request has an exact native overflow;
capture gaps, prompt clipping and unavailable counters still block immediately.
Each range repeats the complete global obligation/gap dependency contract.
Each request also repeats the full builder-owned plan section as untrusted
captured text, including scope, tasks, criteria and linked-issue bodies. The
`governing_sources` report binds that section's character count and UTF-8 hash;
quoted headings inside fenced plan text cannot end the governing section.
An absent plan blocks before native counting. A plan that cannot fit alongside
the dependency contract and range identity exhausts the existing finite planning
bounds and blocks all generation; it is never summarized or clipped to admit a
range. Repeating the plan supplies governing context for findings without
establishing that a range has all evidence needed to discharge an obligation.
Native counts, including those instructions and the actual output reserve, drive
bisection. Bounds are 8 MiB of loaded UTF-8 input, 64 ranges, 127 planning counts
and one additional count per generation (at most 64 generation calls per arm).
Adapter/SDK retry settings retain their existing transport behavior. No provider,
model or output reserve is changed, and schema repair/config fallback adds no
extra generation calls. All requests must fit before the first generation; an
unfittable header, exhausted bound or later planning failure blocks the whole plan.
The JSON plan records `planning_attempts` with each native receipt, including
overflow and counter failures, and `planning_preflights` with the attempted count.
A plan blocked during native counting retains `planning_failure` and ordered
`pending_ranges`: combined
with fitted `ranges`, these cover every loaded input character exactly once.
Overflowed parent ranges remain in the attempt history rather than duplicating
the coverage inventory after bisection. No pending range is treated as reviewed.
Each request is counted again immediately before generation and must match its
planned request hash. Native receipt I/O retains its existing warning behavior.

Diagnostic range offsets index loaded Unicode strings; SHA-256 binds their UTF-8
bytes. This explicitly uses `binding_scope=loaded-evaluation-inputs`: CLI newline
normalization may differ from the independently frozen raw-byte snapshot, which
is never rewritten or claimed to have the same identity. Every input character
is assigned to an ordered, contiguous range, including context and supplied diff
copies of code. Ranges may split proofs or code and are **not** independently
accepted obligations. Complete diagnostic execution retains every concern,
summary and raw output, preserves any FAIL and always withholds PASS. Malformed
outputs remain in the report with errors; a generation failure retains prior
findings and all planned but unreviewed ranges. All cross-range obligations remain
unresolved, so this advances recovery without completing semantic partitioning or
the owner-local live-capture acceptance task. Standard and default expanded
invocations keep their current behavior.
The expanded v7 evidence allocation retains the observed 315,891-character
acceptance-evidence capture that v6 clipped at 262,144 characters. Its finite
524,288-character ceiling still reports larger evidence as truncated and
NON_PASS; it does not discard older comments or weaken collection completeness.
Raising this allocation is not a capacity receipt or an acceptance verdict: the
unchanged native preflight must count the resulting complete request again, and
both comparison arms must independently produce their actual verdicts.
The evaluate receipt upload uses a full action commit pin; its regression rejects
mutable tags without changing upload eligibility or retention.
Receipt open, write or close failures emit a warning without replacing the
preflight result or entering provider authentication fallback. The structured
capacity decision remains in the job log; a failed receipt write means the JSONL
artifact may be absent or incomplete and must not be claimed as retained proof.
A profile's absent output ceiling cannot make an unknown reserve zero.
The selected `VERIFIER_EVIDENCE_PROFILE` is a job-level environment value inherited
by the actual Python processes, not just the allocation and snapshot steps.

Expanded recovery supports `evaluate` and `compare`. The ancillary checkbox CLI
has no native input-count contract here, so expanded compare skips it and expanded
checkbox dispatch rejects before invocation.
Every expanded mode other than exact `evaluate` or `compare` rejects before
profile exports or generation, including empty, mistyped and whitespace modes.
The existing comparison verdict and CI/coverage floors remain authoritative.
No human-only gate is introduced.

SDK-bundled profiles vary by installed version and do not establish the native
counting contract by themselves. Hosted `langchain-openai==1.4.1` supplies Terra
profile facts; the observed local Sonnet adapter profile is absent, which is not
a claim about every SDK version. Terra's original Chat Completions adapter lacks
the required native message counter independently of profile availability.
Expanded recovery now prepares only
exact `gpt-5.6-terra` as a shallow verifier-local copy with Responses enabled,
retaining the authenticated SDK objects, credentials, endpoint, timeout and retry
settings. An unset Terra output ceiling becomes the documented 128,000; explicit
ceilings are preserved and checked against the model maximum. The source-owned
[Terra facts](https://developers.openai.com/api/docs/models/gpt-5.6-terra)
(owner-fetched 2026-10-10) are context 1,050,000, input 922,000, output 128,000.
Expanded preflight independently requires native input <= 922,000, native input
+ the actual request output ceiling <= 1,050,000, and output <= 128,000.
The input-only bound does not reserve output a second time: at the full output
ceiling, 922,000 input tokens fit exactly. An explicitly smaller output ceiling
is preserved without relaxing the independent input bound.

Exact `claude-sonnet-5-5` retains its Messages adapter and 128,000 configured ceiling.
Each preflight queries the same authenticated SDK's
[Models API](https://platform.claude.com/docs/en/api/models/retrieve), requires an
identical model ID and positive integer `max_input_tokens`/`max_tokens`. It enforces
that exact native input bound independently of the
[Sonnet nonbatch facts](https://platform.claude.com/docs/en/models/sonnet-5-5/overview)
(context 1,000,000, output 128,000; owner-fetched 2026-10-10). Metadata failure is
NON_PASS, never permission to guess a profile. Input + the actual request output
ceiling must fit the documented 1,000,000 context, and output must fit both the
native and documented output ceilings. All real native contracts supply explicit
positive integer input/context/output facts; missing or malformed facts fail
closed. Legacy synthetic unit fixtures without a context fact alone retain the
old conservative input + output <= input-bound fallback.

The existing managed `config/model_registry.json` v2 model rows now carry optional
`native_capacity` facts for exactly these two provider/model pairs. The exact
`tools/llm_registry.py::native_capacity_facts_for` lookup is used by standard and
expanded native-capable routes and uses
`LANGCHAIN_MODEL_REGISTRY_CONFIG` (the existing empty-value default-path convention
is retained). Missing/unreadable/malformed configuration, duplicate JSON keys or
exact identities, blocked/unregistered selected entries and invalid limits/provenance
raise `ValueError` and fail closed. A registered model omitting the optional
`native_capacity` record raises `NativeCapacityUnavailable`; null, malformed or
incomplete facts remain `ValueError`. Optional facts do not select or promote a model.
Registered standard routes without facts retain their original transport without
claiming native-count assurance; expanded execution fails closed there. Future
native-capable models require separately reviewed exact official facts
and a compatible implemented native protocol, never a name/prefix guess.

The closed facts object requires `transport`, `api_root`, `count_endpoint`,
`input_limit_source`, `max_context_tokens`, `max_output_tokens`, `provenance`,
`as_of` (ISO date) and `source_urls` (ordered exact official URLs).
OpenAI additionally requires a positive integer
`max_input_tokens`; Anthropic must obtain that independent positive integer from
its exact native Models API response on every preflight and cannot substitute a
configured input guess. Boolean, float, string, null, missing and nonpositive limits
are invalid. Only the implemented `openai-responses`/`documented` and
`anthropic-messages`/`models-api` combinations are accepted for their exact providers.
The helper checks official roots/endpoints and model-bound source URLs against
code-owned protocol constraints; configuration cannot import SDK types, select
custom endpoints or invent counter methods. These checks validate configuration
structure and provenance bindings, not the truth of new provider claims: capacity
maintenance still requires official evidence and review. The existing facts and
provenance were relocated unchanged; no new capacity assertion was introduced.

Both contracts require the exact native adapter/SDK type and official API root;
custom endpoints, counter/client mismatches, query extensions, mismatched payload
models, stateful input, truncation and unsupported input fields fail closed. OpenAI
messages can never be routed to Anthropic's counter. The native counters receive
all supported input fields (including instructions/system, tools, reasoning/thinking
and response formats). The receipt binds provider, exact model, provenance,
endpoint, independent input/context/output limits, actual output reserve and full
generation-request SHA256, and a changed request after counting
blocks generation. Native metadata/count failures and expanded generation failures
cannot trigger alternate-provider resolution. SDK retries keep their existing bound.

Standard remains the default. Where exact native facts are declared, standard,
comparison, chunk/synthesis and schema-repair requests all require native capacity
admission. Registered standard routes without those optional facts preserve their
original invocation and schema-repair transport without native capacity claims.
No caller client is mutated. Unknown future models do not inherit capabilities by prefix.
Retrieval completeness, required evidence and changed-code coverage floors apply
unconditionally in both profiles. Local simulated transport tests establish source
behavior only. Inspect actual new retrieval, authenticated capacity receipts and
both provider verdicts; workflow success alone is not acceptance.
The input snapshot records every bound, and the consumer fingerprint includes the
profile plus `bounded-native-capacity-v10` (standard retains `bounded-native-capacity-v2`), so a previously fingerprinted expanded
evaluation cannot suppress this changed expanded contract. Existing manifest entries already manage the repaired verifier; no file
addition, rename or delivery scope change requires a new manifest entry.

Expanded comparison requires exactly one complete result for each of the first two
configured comparison slots, resolved from the shared registry/slot configuration
before credential or client availability filtering. Provider and exact model must
match those slots (including explicit model overrides), each `used_llm` must be
boolean `true`, each verdict must be `PASS`, and neither arm may carry an error.
Missing, duplicate, extra, malformed or fallback-provider/model arms withhold PASS;
so do native capacity/count failures and unsupported native inputs. An available
judge's PASS cannot hide an unavailable judge. A strictly valid, used result from
a configured provider/exact-model slot with verdict `FAIL` remains `FAIL`, even
when its sibling is absent, malformed, duplicated, unused or errored. Invalid,
unbound or unused results still withhold PASS and cannot impersonate a configured
judge. This is aggregation of captured results, not authentication of provider output
or proof of semantic partition closure. The existing standard aggregation
and all CI, retrieval, acceptance-evidence and changed-code floors remain in force.
The v6 fingerprint also invalidates expanded receipts predating registry validation; it does
not turn local tests or prior capacity-function reviews into hosted acceptance.

Expanded comparison loads its verdict helper from the checked-out Workflows
source, not the caller's potentially older `scripts` package. Python stdin
otherwise prioritizes caller cwd over `PYTHONPATH`. The reusable parser requires
the authoritative verifier file and places that checkout first before importing
the helper; a missing checkout stays CONCERNS rather than falling back to caller
code. Relative comparison-result files remain in the caller workspace. This
boundary is required because reusable source becomes active before consumer
template deliveries are atomic; standard aggregation remains unchanged.

Workflows#3802's immutable expanded capture reproduces 4/7 complete files and
127,635/257,099 included code characters with the old allocation. The new expanded
allocation represents 7/7 files and all 257,099 characters, while still withholding
PASS for unavailable captured evidence. Proposed retrieval bounds do not prove
that omitted comments, archives or live provider capacity fit. Unsupported archive
entries remain unresolved; no exclusion or batching is introduced. Post-merge
comparison and campaign regeneration remain separate owner work.

Workflows#3822's actual standard post-merge report retained only 17,867 of
3,185,288 changed-code characters: 31 complete, 37 truncated and 115 omitted
files out of 183. The former expanded allocation still truncated 92 files.
Expanded v8 raises only the diff allocation to 1,048,576 four-character budgeting
units (4,194,304 characters), retaining every proof XML/log/JSON/Markdown file
rather than filtering required evidence. This is a finite prompt allocation, not
a native token count, model-capacity assertion or permission to generate.
Full diff inclusion is required; meeting the 50-percent minimum alone cannot
override truncated-code NON_PASS. Standard defaults remain unchanged.
The existing input manifest records the actual allocation. Fresh collection must
also repair the captured unavailable review/reference/run discovery; replaying
old unavailable evidence with a larger budget remains NON_PASS. Count the full
fresh request for each configured judge with its actual output reservation;
overflow, unavailable counting, payload drift and either non-PASS provider result
still block acceptance. A source assessment or offline complete-diff replay is
not a whole-PR provider verdict. A separate partitioning design is considered
only if actual complete native requests cannot fit, not assumed in advance.

For Workflows#3774, the standard report clipped 89,554 changed-code characters
to 63,401 and exceeded the 40,000-character review collection limit. Its reported
CONCERNS remains CONCERNS until a complete expanded evaluation actually passes.
The explicit recovery uses the same merged PR and acceptance criteria, rather
than weakening the obligations or requiring a human reply.

Correct verifier findings in the Workflows source and copy-managed templates,
then regenerate through Maint 68/71. An unsealed staging canary cannot be
promoted merely because a reconciliation run completed successfully.

Unavailable or truncated linked-issue discovery is a required completeness gap
even for a PR not already classified as issue-backed: a failed query does not
prove that its linked acceptance set is empty. A complete, empty query for a
non-issue PR remains non-required; this does not invent an issue or human reply
gate. Retry or repair the discovery source before claiming a complete verdict.

Doc-Lineage#81 also reported that omitted-file diagnostics could exceed the
verifier's diff budget. The source fits text excerpts first, then uses the remaining budget for a
count-only diagnostic, including the separator after a partial line.
Complete omitted paths remain in coverage metadata. Binary descriptors and
diff summaries cannot provide sufficient changed-code coverage. This file is
copy-delivered from `scripts/langchain/pr_verifier.py` to the same consumer path
by the `scripts` entry in `.github/sync-manifest.yml`, which includes Doc-Lineage.
Active `as an artifact` deliveries and explicit `PR review comment` / `inline review comment`
destinations share the same channel grammar as workflow artifacts and PR comments.

For merged PRs, the context builder retrieves original first-commit metadata
and uses the historical merge parent to anchor the local full diff. An unchanged
rebase uses the original commit count to recover the full range; ambiguous
partial rebases fail closed. The current API `base.sha` may already
contain the head after merging or a later base advance. Missing commit metadata
fails closed instead of replacing the range with an empty or bounded API patch.

Coverage uses Git's `rename to`/`copy to` metadata for destination filenames with
embedded ` b/` tokens. Explicit attach, upload, and include instructions naming
a PR comment require comment evidence. Passive product uploads through a UI or
by an application actor do not require GitHub workflow artifacts; a separate
review-evidence instruction still applies.

Common `submit`, `deliver`, and finite `report`, `reports`, `reported`, and
`reporting` evidence verbs normalize through the same obligation, optionality,
negation, literal and destination rules as `record`.
The same shared alias mapping also precedes passive actor binding: supplied,
shared, written, placed, submitted, delivered, reported, pasted and put retain
an explicit reviewer or product actor before or after the complete destination
list.
Human AND/OR deliveries and product-component alternatives retain independent
reviewer/artifact obligations and actual missing/unavailable-channel floors;
canonical recorded, optional, prohibited and quoted controls remain unchanged.
Recognized availability relatives also stay attached to bounded product
components while passive actor binding reads the complete destination list.
Moving the qualifier after that list preserves a mandatory bare sibling in
either order and with AND/OR, without turning the component into a delivery.
An independent artifact duty cannot satisfy a missing bare review channel.
Component content relatives use the same bounded presence grammar as bare
channels, but do not create a separate review delivery: their parent governor
and full destination list remain authoritative. Bare-channel relative duties
remain independent. Passive binding reads both attachment kinds before channel
classification, and independent reviewer/artifact clauses remain intact. This
normalization changes only delivery classification, not the original criterion
supplied to the substantive review prompt.
Delivery recognition and product recipients share a bounded modifier grammar
rather than an adjective allowlist. Active human/product past-tense subjects
remain operations; participial evidence adjectives do not become new deliveries.
The product capability `let users post PR comments` uses a bare infinitive
(unlike `allow users to post`) and does not require discussion evidence.
A separate reviewer delivery clause still requires its specified channel;
capability inheritance cannot hide that independent obligation.
Progressive auxiliaries and bounded adverbs (`is currently letting`, `has been
letting`, `supports reliably letting`) obey the same product-only and independent
reviewer boundaries. Qualified delivery actors, including assigned reviewers and
automation agents/runners, retain active past-tense delivery requirements; an
earlier governing display/output operation cannot turn a participle into a delivery.
Actor normalization ignores only the existing list/checklist prefix syntax, without
changing whether the acceptance item is mandatory. Product artifact capabilities
use the shared client/user/consumer recipient grammar rather than a users-only rule.
A single progressive-capability normalizer feeds both comment and artifact
classification; channel-specific copies must not diverge on auxiliary/adverb forms.
Negated capability auxiliaries (`must not`, `does not`, `cannot`) are normalized
only for product recognition. The original criterion and any separate positive
reviewer delivery retain their obligation/negation semantics.
The cross-channel regression matrix combines negated progressive/perfect
auxiliaries, users/clients/consumers, and an optional independent reviewer delivery.
Comment capabilities share quantified and possessive recipients (`all clients`,
`any consumers`, `each user`, `our clients`) with artifact capabilities.
Recognized capability delivery spans are removed before channel classification:
`lets users submit evidence` and `let clients upload validation artifacts` remain
product behavior. Only that operation/object span is excluded; a separate reviewer
delivery is classified from the residual criterion, including its evidence qualifiers.
An object used by an attached mandatory delivery (`artifacts that the reviewer
must upload`, or `artifacts must be uploaded`) remains as that delivery's
antecedent. Before suppressing a capability span, bind its attached mandatory
predicate, original actor, polarity and immediate review destination together.
Common proof objects (test/validation results, logs and outputs, CI/build/execution
logs, artifact-provenance proof delivered to an explicit review destination, screenshots
including before/after screenshots, and recordings) with an explicit review
destination in the same clause normalize into this same evidence grammar before
channel classification. Explicit concrete destination alternatives (a PR comment
or workflow artifact, including `in either`, punctuated OR lists and repeated prepositions) need one present alternative;
`and` and independent clauses still require every obligation. Expansion preserves
the full criterion and its actor, polarity and modality in every alternative,
including overlapping independently required destinations. Mixed conjunctions or
more than 32 combinations retain strict legacy requirements, never a permissive
any-channel shortcut. Only builder-owned present statuses satisfy a branch;
Partially recognized branches retain strict original and recognized requirements,
never disable evidence enforcement. Comma-only lists are not implicit ORs.
absent/unavailable statuses and quoted status-looking content cannot do so.
Artifact provenance is otherwise a property noun: enforcing existing exact-head
or workflow artifact provenance does not demand a new artifact, even in a checked
criterion. A qualified property cannot be its own review destination. Independent
enforcement of provenance within workflow-artifact storage is likewise a property,
not a proof delivery. Independent
actual artifact deliveries remain required; explicit active/passive provenance
delivery uses the same polarity, actor and destination grammar.
Quoted labels/examples cannot supply destinations or clause boundaries, except
exact quoted review-destination names (for example, `workflow artifacts` or
`PR body`) in actual delivery instructions. Parser-operation examples remain
opaque before that narrow destination-name normalization.
Normalization stops at independently governed coordinated actor
clauses, reusing the existing shared actor-role heads (including developers,
testers, auditors, automation agents, runners and bots) and recipient-role heads
rather than maintaining a narrower independent role list. An explicit
pronoun delivery in the next actor clause retains the introduced proof as an
antecedent; an unrelated body update does not canonicalize that proof. Its actor
boundary accepts the shared delivery operations and aliases as finite predicates
and the existing shared delivery-governor grammar for perfect/progressive and
optional/negative actions, not a narrower auxiliary subset. Its destination uses the same shared
preposition grammar (in, into, to, within, for, as, through and via) as ordinary
delivery, including bounded proof qualifiers, rather than a narrower duplicate.
The ordinary classifier still decides actual obligation, negation and product
behavior after normalization. The
antecedent predicate shares the canonical delivery operations and record-alias
map with ordinary delivery; bounded alias-plus-pronoun review destinations
normalize before resolution, retaining governing negation and modality. They
skip shared quoted literal spans before common-proof substitution, not only
before PR-contained comment substitution. The shared independent-predicate
boundary includes negative requirement governors, so an unrelated actor's
optional or excluded PR-body update cannot become the proof's destination.
Explicit next-actor pronoun deliveries retain their introduced proof across
semicolon and sentence boundaries as well as coordination; unrelated updates
and negative or optional deliveries remain nongating. They
canonicalize contracted governors before all normalization while leaving quoted
input intact. Contextual proof binding uses an offset-preserving literal-free
projection, so quoted destinations or actors cannot govern unquoted proof nouns.
Common proof nouns share a bounded object qualifier before explicit delivery
destinations or governors, retaining active qualified-recording body delivery
without converting the progressive recording verb into an object. The qualifier
boundary uses the existing shared delivery governors, negative governors and
destination prepositions; finite operations end the qualifier only when followed
by a bound review destination, so operation-like adjectives remain part of the
object. Neither qualifier repetition nor its final token may consume the actual
governor or operation. Bare participial descriptors retain the ordinary canonical
evidence policy rather than acquiring a new body-specific gate. Direct upload
and pronoun upload use the same PR-body operation grammar; neither may fall back
to generic overall evidence when the body is explicitly required. Body matching
must leave a nounless attached predicate with its antecedent for the shared
attached-delivery pass, preventing an orphaned product object from creating an
extra generic requirement. They
therefore retain negative/optional governors,
quoted-literal and product-capability exclusions, and independent reviewer
obligations; a mandatory PR-body proof cannot bypass the coverage floor when
body retrieval is absent or unavailable.
PR-subject inclusion predicates (`the PR must include/contain/have a comment`)
normalize to PR-comment obligations while preserving their original governor.
A present PR body cannot satisfy that comment channel; negative and optional
inclusion stays nongating. This normalization skips the shared straight/curly
quoted and backtick literal spans before substituting a PR-comment noun, so
parser/documentation examples remain nongating while an independent reviewer
delivery still requires its own channel.
Comment inclusion requires a delivered noun boundary (end/punctuation or an
object qualifier, destination or coordination), not an open-ended feature-noun
blocklist. Compounds such as comment button, form, count, thread and parser are
product features, not delivered comment objects.
Qualified singular `recording of ...` proof nouns use a bounded noun qualifier
ending before the original governor; verbal `is recording evidence` is not a
proof noun. Product link capabilities (`allow users to link`, `let users link`)
share the base operation vocabulary with direct product-owned links.
Bare mandatory `be in` presence shares the same polarity-aware normalized
delivery grammar as `appear` and `be present`, including PR-body destinations.
Product-governed `link` operations use the same UI/API actor classification as
other field operations. A separate reviewer-governed link or comment-delivery
clause remains a real evidence obligation.
Apply this binding before both capability and product-response suppression.
Classify that isolated obligation with the shared destination and channel grammar,
including every declared passive aspect (`be`, `have been`, `have been being`);
bounded predicate/coordination adverbs (`also`, `now`, `still`, ordinary `-ly`
modifiers) cannot break this binding or restore inheritance across a new actor.
An explicit comment/body/artifact destination selects that channel, not an extra
artifact channel merely because the antecedent is an artifact. A generic PR
destination continues to use object-specific classification.
Mandatory evidence that must `appear` or `be present` in a declared review
destination requires that channel; a present body or artifact cannot substitute
for absent or unavailable comments. Optional, prohibited and product capability statements
do not create that obligation.
These presence predicates normalize to the existing passive-record grammar
before polarity and modality classification, only when the mandatory auxiliary
directly governs that predicate. Bare `be in` destinations consume the shared
negative requirement governor.
Presence normalization preserves negative governors for body, comment and
artifact destinations, including `Evidence must not appear as workflow artifacts`.
For negative `No`/`Neither` presence clauses, normalization consumes the full
bounded coordinated destination list (including qualified recipients), not just
its first channel; leftover checklist destinations must not invent an obligation.
The shared destination list stops before a destination-shaped noun governed by
an independent predicate, using the shared mandatory auxiliary vocabulary,
bounded delivery adverbs, and attached `that`/`which` prefixes. Body-subject
delivery predicates recognize the same prefixes rather than losing the channel.
For example, `No evidence is required to appear in a PR comment, and workflow
artifacts must contain command output` still requires the artifacts channel.
Quoted presence text remains literal during normalization. An explicit quote
instruction does not turn its quoted example into an evidence obligation;
independent delivery instructions outside that example retain their channel.
Product capability `permit` shares the bounded `allow`/`enable`/`support`
classification; reviewer `share` and its inflections share the existing record
delivery alias grammar, including negation and independent destinations.
Thus `Command output is not expected to be in a PR comment` and `is not
supposed to be in` impose no comment requirement; a separate affirmative
delivery before or after either clause still selects its destination and floors
PASS when that channel is absent or unavailable.
Preserve
subject-level `No` and coordinated `neither … nor`, exclude collection/product-preview clauses, and normalize
equivalent `comments on/in the PR` destinations before matching presence.
Bare and qualified artifact nouns share that grammar: validation artifacts
required in a PR comment need comment evidence, not merely retrieved artifacts.
The bounded lexical aliases `put` and `place` share the record-delivery
grammar, including negation, body/comment destinations and product storage.
Active-past `placed` with a declared reviewer/author actor is delivery, not an
evidence-object modifier; bare active product persistence remains nongating.
Bounded conjunction/relative clause boundaries isolate the active-past subject
before alias normalization. Perfect product persistence (`has/had placed`,
`has put`, `will have placed`) is also excluded through its immediate
storage destination without discarding a separate reviewer obligation.
Sentence terminators (`.`, `!`, `?`) also isolate that subject. Future
perfect persistence permits negation and the shared delivery adverbs both
before `have` and afterward; those modifiers cannot manufacture a review
evidence obligation from product storage.
Product output exclusions reuse the complete shared response vocabulary,
including `include`, `contain` and `have`; an independent reviewer
delivery remains mandatory after the product clause is excluded.
Thus `not expected`, `not supposed`, `no evidence` and `no longer required`
cannot become affirmative floors.
The same bounded adverbs apply to ordinary coordinated capability actions,
prohibited predicates and modifiers inside perfect passive auxiliaries. Definite
future (`will`) attached delivery retains its obligation. Conditional body records
(`if available`, `when present` and the declared availability conditions) are
optional before channel accumulation; a separate required reviewer clause remains.
This also applies after a structural product component and its coordinated review
destination: leading `either` retains the mandatory alternative, while trailing
`if available`/other declared availability conditions qualify the full list.
Single, body-first and body-last structural destinations share that bounded
availability binding for both product and human deliveries; an independent
reviewer clause retains its own mandatory channels.
Component spans are bounded to one through three same-line words and stop at
shared clause/list/availability boundaries, not an expanding UI noun allowlist.
Declared temporal qualifiers also terminate an already recognized component
(for example, `settings panel before merge` or `field today`). A temporal
qualifier alone after bare `PR description` does not create a product component;
human and independent reviewer deliveries remain mandatory.
Relative markers `that`, `which` and `where` likewise cannot start component
names and terminate an already matched component before its relative clause.
Named checklist shorthand accepts the same declared temporal and relative continuation
after its destination (`Test evidence in a PR comment before merge` remains
mandatory comment evidence). Optional and negative delivery governors keep
their own polarity; an independent artifact cannot replace the named channel.
Postposed `only`/`solely if`/`when` conditions do not become unconditional
checklist deliveries. Postposed negative requirement adjectives reuse the shared
negative-governor vocabulary, retaining their adverb qualifier rather than
turning `currently not required` into a positive imperative.
Qualified checklist continuations use the same independent-actor grammar as
proof-object recognition, including `and`/`or`/`but` forms; a conditional or
negative clause cannot govern a later mandatory reviewer. This normalization
does not rewrite unrelated product clauses, and capability verbs cannot become
recipient adjectives that split repeated product capabilities into deliveries.
Relative optional/prohibited delivery predicates reuse shared adverbs before
their governor as well as the shared governors and delivery operations. Attached simple
copular availability (`that is available`) stays inside the destination branch.
Simple copular qualifiers reuse the shared adverbs before and after `is`/`are`
(`that now is available` and `that is now available` are equivalent).
Both channel classification and destination-OR expansion use that same span.
Body predicates reuse the shared delivery-operation grammar rather than a
separate verb list: linking or generating proof has the same destination and
polarity contract as posting it, and AND still requires both destinations.
This is the canonical operation grammar after context-bound alias normalization,
not the broader alias vocabulary that could mistake an evidence-object word for
another actor. Shared negative adjective governors retain modifiers before the
copula, after it, and after negation (`that is not currently required`), without
turning an optional/prohibited relative checklist into an imperative.
The existing additive contrasts `not only`, `not merely`, and `not just` are
not negative adjective governors, even with supported intervening modifiers;
they cannot erase a mandatory checklist destination.
Product-side generation uses the same governing-actor classification as other
delivery operations. A bounded structural body/description/comment component
remains product-owned for generation, linking, posting and recording, while a
bare explicit review destination and independent reviewer duties stay authoritative.
The shared modifier grammar includes `always`, so `that must always remain available`
stays attached to its existing OR destination rather than becoming a new duty.
Governing product operations reuse the canonical delivery-operation grammar,
including `prove`. Coordinated destinations are classified individually: a
structural comment component cannot consume a bare body/description sibling,
and a structural body component cannot require a bare comment's product channel.
Both orders retain mandatory bare destinations, optional/prohibited governors,
conditional suffixes and independent reviewer artifacts.
OR expansion classifies each bounded structural member with its governing
prefix before trailing independent duties are added. A product-only branch is
not an alternative evidence delivery; an unrelated artifact duty cannot make
that branch satisfy a missing bare review destination.
Both paths also share the independent review-predicate exclusion: an actor
such as `the PR description that must contain command output` is not consumed
as another destination of an earlier prohibited delivery. OR expansion cannot
invent an overall-evidence requirement by splitting that independent actor.
An attached `that`/`which` availability qualifier using `remain`/`stay`/`be`
and `available`/`accessible`/`present` is not a new delivery predicate. It keeps
body/comment OR branches alternative; a relative requirement to contain proof
remains independent and authoritative under the existing shared grammar.
A comma may introduce a declared availability condition. Human body/comment ORs
retain genuine alternatives; a product-only component cannot erase a coordinated
mandatory review delivery, even when an independent artifact keeps every expanded
variant nonempty.
Independent-clause recognition uses those same bounded predicate modifiers, so
availability cannot spill into a later named reviewer obligation. Bind attached
delivery to the noun itself (including a coordinated object), not only an
operation/object pair. Isolated obligations are classified once with rebinding
disabled, preventing recursive re-extraction of passive antecedents.
Punctuated `, which` relative clauses retain the same noun binding. Capability
recombination requires a new recognized evidence object in the incoming fragment;
an explicit reviewer clause using `it`/`them` stays separate for antecedent resolution.
Bounded demonstratives `these`, `those` and `both` share that same resolver.
Bound spans cannot overlap: skip nouns already consumed by an earlier binding,
and do not parse a bare evidence noun qualifier as the attached predicate's actor.
Qualified actor names select the delivery owner, not the evidence object: isolate
the bound object, predicate and destination before classification so an `artifact
reviewer` uploading transcripts to a generic PR retains the overall-evidence floor.
Resolved plural pronoun uploads into the PR body are classified as body delivery,
including bounded coordinated noun lists; attached relative-body uploads remain
owned by the noun binder rather than consumed a second time as body records.
The noun `command outputs` is not command execution behavior when its delivery
has an explicit review destination. Test every declared evidence-object channel
and the absent-evidence coverage floor, not only the original artifact example.
active/passive wording and bare/qualified artifacts must not select different
preposition rules. Missing required evidence still lowers a supplied PASS to CONCERNS.
Coordinated capability actions consume only a complete recognized
preceding object, never an unknown intervening predicate. Recipient modifiers
such as `authenticated users` and `enterprise clients` use one bounded grammar
across channels. Contracted modal negations (`won't`, `couldn't`, `mustn't`) are
canonicalized only for product recognition and cannot erase reviewer requirements.
Attached active reviewer delivery must bind bare `artifacts` as well as
`validation artifacts` to its explicit PR destination. Clause recombination uses
the same evidence/artifact/output/comment object vocabulary as capability-chain
recognition, so changing the final channel cannot change product-only semantics.
Capability recipients reuse the bounded qualifier prefix for supported review
roles too (`assigned reviewers`, `authorized maintainers`). This does not make
review roles product-output destinations. A repeated capability verb after a
recognized object and coordination starts its own bare/`to` complement under
the same product subject; a new human subject or unknown predicate cannot inherit it.

Regression gates: `python3 -m pytest tests/scripts/pr_verifier/test_pr_verifier_prompt_coverage.py
tests/scripts/pr_verifier/test_pr_verifier_sync_manifest.py -q --no-cov` and
`node --test .github/scripts/__tests__/agents-verifier-context.test.js`.
The latter exercises real merge, squash, and rebase histories with a later base
advance. Keep exact-head canary reviews and seals pending until the source fix
has been merged and delivered; do not manually resolve consumer threads.

## Keepalive authority recovery

Manifest-managed keepalive authority scripts preserve exact-attempt safety across
pre-worker failures. If the summary rewrites `challenge-due` to
`automation-retry` before the failed-run reporter settles the receipt, it keeps
the originating owner attempt and prior generation as non-authorizing recovery
markers. The reporter projects recovery only when those markers match the
authoritative receipt lineage. An available released state rotates when its
boundary fingerprint changes or its due window expires, but retains the settled
receipt and generation lineage so delayed reporters remain safe and idempotent.
Repair this contract in Workflows and distribute it through Maint 68/71; never
patch a generated consumer PR directly.

The manifest-managed runner comment storage queries only GraphQL
`fullDatabaseId` for issue comments. Selecting the legacy 32-bit `databaseId`
in the same query can fail the entire response for current comment IDs, even
when the full-width field is available. It queries `databaseId` only on older
GitHub endpoints that explicitly reject `fullDatabaseId`; keep this repair in
Workflows source and distribute it through Maint 68/71.

---

## Verdict confidence normalization

The manifest-managed `scripts/langchain/verdict_policy.py` treats non-finite
confidence values (NaN and positive/negative infinity, including overflowing
numeric strings) as zero. This applies to markdown parsing and direct policy
calls, including provider rows in JSON output. Verdict text and severity are
preserved: a CONCERNS or FAIL verdict is not converted to PASS. Invalid
confidence cannot manufacture a high-confidence split-verdict hold. Finite
values without a percent sign use fractional form at or below `1` (`0.9` is
90%); values with a percent sign always use percentage points (`0.9%` is 0.9%,
not 90%). Parsing and direct-policy adapters must preserve that unit distinction.
The existing review threshold is unchanged.
Repair this shared policy in Workflows, then deliver it through Maint 68/71;
do not patch generated consumer branches.

## Embedding input alignment

The manifest-managed `tools/embedding_provider.py` preserves one output vector
per input in the same order, including blank and whitespace-only strings.
The local fallback uses its normal 256-dimensional zero vector for blank inputs.
OpenAI requests omit blank strings, then restore their positions with zero
vectors matching the returned dimensionality. An all-blank OpenAI batch makes
no SDK call and needs no credentials: it returns one empty vector per input
with unknown dimensionality. A truly empty batch returns no vectors. Repair
this contract in Workflows and distribute it through Maint 68/71, not by editing
generated consumer PRs.

The manifest-managed `scripts/langchain/semantic_matcher.py` wrapper also keeps
blank positions, including with an injected client: an all-blank request returns
empty vectors without selecting a provider, while a mixed request embeds only
nonblank strings and restores zero vectors in the original positions.

## Inv-Man emitted evidence ownership

`scripts/validate_run_contract.py` is manifest-managed and Workflows-owned.
Inv-Man-Intake keeps its producer-specific local wrapper under
`src/inv_man_intake/emit/validate_evidence.py`; that wrapper preserves local
validation and tests but is not the authoritative reusable conformance gate.
The canonical gate selects `manifest-evidence-closure/v1` from the Workflows
participant registry and validates the downloaded `evidence-*.json` objects,
manifest hashes, and `evidence_refs` closure in the shared validator. Repair
shared behavior here first and distribute the managed validator through the
normal Maint 68 candidate/promotion and Maint 71 reconciliation flow. Never
patch the generated Inv-Man sync PR directly. The policy is valid only for an
`emitting` or `conformant` producer/bridge, so it cannot silently skip closure.


### Gate reruns and current PR metadata

A rerun retains its original pull-request event body. Its later start time does
not prove that it evaluated a seal subsequently written by Maint 71. Gate's
resolver reads current metadata while preserving the original PR number, head
SHA and head repository. The classifier consumes that snapshot from the job environment and the seal
action receives it through its explicit `pull-request-json` input. The runner
rewrites `event.json` before every action, so file restoration alone cannot
carry the snapshot across that boundary. Both guards validate the same snapshot;
a changed head, repository, closed PR or unavailable read refuses the evaluation.
An ordinary fork PR keeps its original read-only identity. PR-bound manual
runs retain their existing same-repository/head restrictions.

`pr-00-gate.yml` is create-only because consumers own their runtime, coverage
and additional jobs. Older consumer Gates need a reviewed wiring alignment of
the resolver and the classifier/seal snapshot transport before they can recover
these stale-event holds. Preserve their existing jobs, policy and required-check
identities. Consumers that lack the named seal job must expose the existing seal
precondition through the canonical seal action so Maint 71 can authenticate a
seal-only hold. A reviewed immutable Workflows classifier-action pin can carry
the corrected classifier while managed copies finish normal delivery; it must
retain the consumer checkout/configuration and exact resolved PR identity.
Repeatedly rerunning the old event, an unbound branch dispatch,
changing the seal/head to manufacture freshness, or a replacement green status
cannot establish integration acceptance.

## Registered Consumer Repos

Consumer repositories are synced by the workflow
`.github/workflows/maint-68-sync-consumer-repos.yml`.

The list of registered repos lives in that workflow (env var
`REGISTERED_CONSUMER_REPOS`). Avoid duplicating the list here; it changes over time and
the workflow is the source of truth.

### Drift coverage states

Health 68 compares the fleet daily at 06:15 UTC, after a successful scheduled
Maint 71 pass on `main` (scheduled at 05:30 UTC), and on manual dispatch. A
dispatched Maint 71 continuation leaves the comparison job skipped.

The drift coverage lease is 108 hours (`SYNC_COVERAGE_MAX_AGE` in the
[drift checker](../../scripts/consumer_sync/check_consumer_sync_drift.py)). That
allows delivery across the longest [scheduled Maint 68 gap](SYNC_DEPENDENCY_CAMPAIGN.md#consumer-sync-entry-points)
plus a delivery margin. A covering PR must belong to the consumer and match the
current compiled plan. Configured canaries use `sync/workflows-candidate` and
promoted non-canaries use `sync/workflows-delivery`.

| State | Meaning | Actionable |
|-------|---------|------------|
| `converged` | The consumer matches the compiled plan. | No |
| `covered` | A matching PR is open and its `created_at` age is within the lease. | No |
| `pending_delivery` | Maint 68 has yet to deliver the current plan and the oldest undelivered source change is within the lease. When Git cannot establish the change time, the checker falls back to the last successful Maint 68 promotion. | If the cached uncovered clock exceeds the lease |
| `stuck` | A matching PR is open past the lease, measured from `created_at`. | Yes |
| `unknown` | A matching PR has no readable `created_at`. | Yes |
| `blocked` | A comparison, lookup, or content error prevented classification. | Yes |
| `untracked_drift` | No PR covers the drift, and Maint 68 already delivered the current plan, the undelivered change has exceeded the lease, or the checker lacks enough history to establish coverage. | Past the lease, or immediately if delivery history is unreadable or neither a source-change time nor a recent delivery is available for an undelivered plan |

Before the first delivery of a plan, the checker uses the oldest undelivered
source change for each consumer, regardless of the age of the last promotion.
When it finds the source change, the report names the file and its commit time.
After the first delivery, the checker uses that delivery time for the plan.

Covered drift exits zero and stays out of alert comments. Fleet comparisons
cache when each repository was first observed uncovered. That
clock resets when the repo is `converged` or `covered`. The checker uses the
earlier of this clock and the timestamp from source or delivery history where
both exist, so a later or scoped promotion cannot renew an expired lease. The
run summary lists blocking and drainable repos. Blocking drift fails the comparison.
A blocking fleet comparison opens or refreshes one transient alert. A clean
fleet comparison closes the alert. The report's
`counts.unmeasured_create_only` is informational.

### Adding a New Consumer Repo

1. Add the repo to `REGISTERED_CONSUMER_REPOS` in
   `.github/workflows/maint-68-sync-consumer-repos.yml` (Phase 10 in the
   [consumer setup checklist](../../templates/consumer-repo/docs/SETUP_CHECKLIST.md#phase-10-register-for-automatic-sync-recommended)). Maint 52 and most fleet
   tooling derive from this list via `scripts/list_registered_consumer_repos.py`.
2. Update the inventories and complete the applicable manual reviews in the table below.
3. Run the bootstrap plan, including the load-bearing priority labels:

   ```bash
   python scripts/bootstrap_consumer_settings.py --repo stranske/NEW_REPO --execute
   ```

4. Ensure bot collaborator access (see [Bot Access](#bot-collaborator-access)).
5. Regenerate `renovate-presets/consumer-managed-paths.json` (`python3
   scripts/generate_consumer_renovate_ownership.py`) and commit the preset.
6. Run the sync workflow manually to verify (`gh workflow run "Maint 68 Sync
   Consumer Repos"` with `-f phase=preview` for a dry-run on a non-canary repo;
   see the setup checklist §10.4).

#### Registration updates and checks

The table identifies what the automated
tests verify, what to review manually, and which changes depend on the consumer.

| Surface | Path | Check |
|---------|------|-------|
| Consumer sync registry | `.github/workflows/maint-68-sync-consumer-repos.yml` | Register the repo here. `tests/scripts/test_fleet_list_single_source.py` verifies that label cleanup and LangSmith tooling derive their consumer lists from Maint 68. |
| Maint 68 scoped receipt | `.github/scripts/consumer_sync/maint68_scoped_receipt.js` and `.github/scripts/__tests__/maint68-scoped-receipt.test.js` | Automated. The scoped receipt helper verifies plan ID, scope, and source commit before Maint 71 or canary promotion trusts a Maint 68 artifact. Run `node --test .github/scripts/__tests__/maint68-scoped-receipt.test.js` when changing admission or receipt parsing. |
| LangSmith classification | `config/langsmith_fleet_registry.json` **or** `config/langsmith_fleet_allowlist.json` | Automated. `tests/scripts/test_langsmith_fleet.py` requires every managed consumer to appear in exactly one of these files. |
| Model-pin fleet coverage | `config/fleet_model_pins.json` | Automated. `tests/tools/test_check_model_pins.py` requires every registered consumer to appear in either `repos` or `not_covered_here`. |
| Source-of-truth doc index | `config/source_of_truth_docs.yml` | Automated. `tests/workflows/test_target_work_environment_template.py` requires a `docs/TARGET_WORK_ENVIRONMENT.md` entry with the expected focus for each registered consumer. |
| Weekly repo-review registry | `config/repo_review_registry.json` | `tests/scripts/repo_review/test_repo_review_registry_active_code_repos.py::test_every_registered_consumer_is_reviewed` checks membership for the whole registered fleet. |
| Repo-review profiles and active-code expectations | `config/repo_review_profiles.json` and `ACTIVE_CODE_REPOS` in `tests/scripts/repo_review/test_repo_review_registry_active_code_repos.py` | For an active code repo, provide its review profile and review the `ACTIVE_CODE_REPOS` expectations. `test_recent_product_code_repos_are_in_weekly_review` checks profiles, active status, weekly cadence, and decision anchors for the repos named there. |
| First-party consumer list | `README.md` | Update the list. `tests/workflows/test_registered_consumer_repos_helper.py::test_manager_diagnostics_is_registered_everywhere` checks the Manager-Diagnostics entry. |
| Product user sessions | `config/product_user_sessions.json` | For an active product, update the session inventory. `tests/scripts/test_product_user_session.py::test_shipped_config_lists_the_fifteen_products_and_due_order` checks its membership against the active review roster, excluding Workflows and Orchestrator. Update its expected count and due order when those expectations change. |
| Renovate ownership preset | `renovate-presets/consumer-managed-paths.json` (generated) | Run `python3 scripts/generate_consumer_renovate_ownership.py` and commit the preset. `tests/scripts/test_generate_consumer_renovate_ownership.py` checks the committed preset against generator output. `tests/workflows/test_dependency_bot_conditions.py` checks Renovate ownership for specific workflow paths. |
| Routing labels (Maint 69) | `.github/labels-core.yml` | Manual. Confirm the shared routing labels are defined here for Maint 69 to sync. |
| Agent-runner contract (manifest source) | `docs/contracts/agent-runner-output.md` | Manual, if the contract needs a change. Edit the manifest-selected root document. |
| Optional context skip | `.github/sync-manifest.yml` (`skip_repos` on `CLAUDE.md` / `AGENTS.md`) | Conditional, based on manual review. Add a skip with a reason if the consumer must keep its own context file. |
| Explicit LangSmith dashboard allowlist | `tests/workflows/test_langsmith_metrics_dashboard.py` | Conditional and automated. Update the expected membership only when adding a deliberate observability exemption. |

`scripts/cleanup_labels.py` and `scripts/langsmith_fleet.py` already read
maint-68 via `extract_repos` (`MANAGED_CONSUMER_REPOS` is derived); do not add a
second literal list in either script (`tests/scripts/test_fleet_list_single_source.py`).

For a consumer that hosts fleet tooling, review which detectors derive their
subject list from the sync registry. For example, `consumer_sync_artifact_ingest`
derives its drift cohort from Maint 68. Exclude the host from its detector's
subject list when self-measurement would feed its own promotion gate.

#### Priority labels are an opener reachability contract

Every registered consumer must define `priority:high`, `priority:normal`, and
`priority:low` with the colors and descriptions emitted by
`scripts/bootstrap_consumer_settings.py`. The opener uses those labels for
ordering. It still discovers unlabelled delivery issues, but losing the family
makes intended priority unavailable and can indefinitely defer a new
repository behind established labelled queues.

Do not assume a repository created from `stranske/Template` inherits the
Template repository's live labels: GitHub template creation copies repository
content, not repository label metadata. Keep the three labels on Template so it
remains a safe `gh label clone` donor, and run the bootstrap command for every
new consumer. `--labels-only --execute` repairs just this contract without
changing workflow permissions, variables, collaborators, or existing issue
priorities. Existing label metadata is verified and never overwritten
silently.

Audit the current registered fleet without mutating it:

```bash
python scripts/bootstrap_consumer_settings.py --health-check
```

The health report prints one row per registered consumer, including explicit
zeroes. `implementation` counts open non-PR delivery issues independently of
priority, while `priority_labelled` counts those carrying at least one exact
supported priority label and `unprioritized` is the difference. Explicit
durable trackers and narrowly recognized generated dependency/sync bookkeeping
are reported as exclusions; bot authorship alone never hides delivery work.
Missing labels return exit 1. Authentication, rate-limit, malformed-response,
or incomplete-read failures return exit 2 and render affected values as
`UNKNOWN` rather than a false healthy zero.

When cloning labels between repositories, use a donor that has the full
priority family and verify all three definitions afterward. Never infer a
priority for existing issues merely to make counts look healthy.

### Repos with Custom Configurations

`Manager-Database` maintains a custom Gate with `docker compose`,
`pre-commit`, and a custom test setup. It is the manifest's `pr-00-gate.yml`
skip exception. Any custom Gate must include an independent
`generated-delivery-seal` job that invokes the commit-pinned
`stranske/Workflows/.github/actions/generated-delivery-seal` action, and its
aggregate `Gate / gate` must require that job. Invoking the exact-synced
`.github/actions/path-classifier` is not sufficient because a sync PR can
modify that local action. The Workflows-owned action evaluates the event's
exact head and delivery marker outside the mutable consumer checkout and
fails closed until Maint 71 seals that head.

Other scoped consumer exceptions do not imply a custom Gate:

- `Trend_Model_Project` skips the synced `AGENTS.md` file and keeps its local
  `Agents.md` to avoid a case-only path collision on case-insensitive
  filesystems.
- `Orchestrator` skips the synced `AGENTS.md` and `CLAUDE.md` files and keeps
  its local terminal-merge and orchestration safety rules. In particular,
  `AGENTS.md` requires `src/merge_guard.py`; overwriting it failed
  `tests/test_merge_entrypoint_contract.py` on workflow-sync PR #399.
  It also skips the synced `.github/scripts/gate_summary.py`. Orchestrator
  shards its Gate Python legs (6 shards on Python 3.13 and 3.14, to keep each
  under 10 minutes), and its local renderer fails the Gate when any shard's
  receipt is missing, keeps the newest rerun receipt, and reports the combined
  `verify.py` coverage without inferring a pass. The template renderer has none
  of this; overwriting it failed `tests/test_delivery_required_contexts.py` on
  the 2026-10-30 workflow-sync delivery. Restore shared ownership once the
  template renderer validates shard receipts for sharded Gates and stays a
  no-op for unsharded ones.
- `trip-planner` skips the synced `.github/scripts/package.json` and vendored
  `.github/scripts/node_modules/` entries so its lockfile-based dependency
  policy remains intact. It also skips `.github/workflows/backplane-conformance.yml`
  and `.github/workflows/ci-python-versions.env` because it enforces a Python
  3.15-only runtime (`requires-python = ">=3.15,<3.16"`) and pins
  `emit-reference-run` to Python `3.15`; overwrite-syncing the shared 3.14
  defaults broke `emit-reference-run` and
  `tests/test_backplane_conformance_python.py` on workflow-sync PR #2098.
- `Fine-Art-Archive` keeps archive-specific reverse-image-search guidance in
  its local `AGENTS.md` and `CLAUDE.md`; both are excluded from overwrite-sync.
  It still receives the managed `.github/renovate.json`; its
  `jsonschema<4.23.0` exception is centralized in `renovate-presets/fleet.json`
  with a repository-scoped package rule.

Other files listed in the sync manifest continue to sync normally; these
exceptions are limited to the named repositories and files.

`.github/workflows/agents-gate-pending.yml` has no exception. When the Gate has
not reported and is not running, for example because it is held, it posts a
pending `Gate / gate` (#6573). That status is optional, so what it holds up
depends on who merges (#7003):

- **Renovate's own merge waits for it.** Renovate waits for every reported status
  and check, required or not, and never merges in the run that opens the pull
  request.
- **GitHub's native auto-merge does not.** It waits only for required checks.
  `renovate-presets/fleet.json` therefore sets `platformAutomerge: false` and turns
  it on only for the listed repositories whose `main` requires the Gate. Add a
  repository there after its `main` requires the Gate, and remove it before that
  requirement is dropped. `gh api repos/OWNER/REPO/branches/main` (branch
  protection) and `gh api repos/OWNER/REPO/rules/branches/main` (rulesets) show
  what is required.
- **A person or another tool can still merge.** Only a required check stops that.

The placeholder is not written while a Gate is running. A Gate that starts after
that check can still report just before the placeholder is written.
`.github/workflows/pr-00-gate-fork-status.yml` repairs this: it waits in the same
queue for the head, and publishes the verdict of the finished run again. A held
run has no verdict, so its status stays pending. That workflow is `create_only`,
with two differences:

- `Manager-Diagnostics` is in its `overwrite_repos`, because the copy it was
  seeded with skipped the repository's own pull requests.
- `Manager-Database` is in its `skip_repos`. It has kept its own copy since
  stranske/Manager-Database#2135, which also ends without a failure for a pull
  request to another base and for a superseded Gate run.

Maint 68 implements these exceptions through each entry's typed manifest
`skip_repos` rules. There is no separate hard-coded custom-Gate list in the
sync script.

### Fleet Renovate intake policy

All registered consumers extend `renovate-presets/fleet.json`. Routine dependency
work is limited to Monday (all day, America/Chicago), two commits per hour, and
three concurrent branches/PRs. The window is a whole day because the hosted Mend
app's runs can be 12 hours apart; on 2026-11-23 none fell inside the earlier
01:00–05:00 window. Routine releases wait three days, and the PR opens as soon as
its branch exists (`prCreation: immediate`: consumer Gate runs only on PRs, so a
branch never gets checks of its own); vulnerability alerts bypass each routine delay. Trusted GitHub Actions
digest, pin, minor, and patch updates are grouped for green automerge (by GitHub where `main` requires the Gate, otherwise by Renovate itself), while majors
stay visible in the Dependency Dashboard until explicitly approved. Lock-file
maintenance is grouped into the same weekly maintenance window.

---

### Keepalive authority state delivery

The authority challenge helper is source-owned by Workflows and declared in `.github/sync-manifest.yml`. Sync the helper, consumer sweep, Gate Followups, and reporter workflow together through Maint 71 before enabling v2 challenge dispatch in a consumer. The sweep needs `contents: read`; Gate Followups and its reporter need `contents: write` to initialize and conditionally update the `keepalive-authority-state` branch. No operator-created branch or secret is needed beyond `KEEPALIVE_AUTHORITY_SIGNING_KEY`; a missing branch is initialized on the first new challenge. A missing file for a generation already projected in the trusted summary is an error and must be repaired from authoritative evidence, never from the comment alone.

## Bug Triage Process

The shared `tools/ci_failure_triage.py` links to
`docs/CI_FAILURE_PLAYBOOK.md`, delivered by the same sync manifest. Keep
playbook paths and anchors valid in both Workflows and consumer checkouts;
Workflows-only documentation paths are not consumer-local playbook links.

Default deliberate-break pytest commands clear suite-wide `addopts` for the
named head/base test proof. Other repository pytest configuration remains active,
and explicit author-provided commands are unchanged. Full-suite CI retains its
normal coverage and plugin options; this does not weaken that separate gate.

For pytest deliberate-break proof, a base-function marker such as
`tests/test_x.py::test_case` accepts an executed parametrized node of that same
function, such as `tests/test_x.py::test_case[param]`. A marker that explicitly
names a parameter remains exact: another parameter, function, or file cannot
qualify. Collection diagnostics still require evidence that the selected node ran.
When collection diagnostics are present, that selected node must be reported as
`FAILED`; a matching `PASSED` node cannot turn an unrelated collection error into
deliberate-break proof.

The deliberate-break assertion-tamper check rejects removed assertions,
including an old assertion replaced by a stronger one. The former temporary
Deliverable-Render issue #36 exception is retired now that the stronger
assertion is on the base branch. PR-authored issue markers cannot authorize
assertion removal. The head/base deliberate-break proof must pass separately
before Gate accepts the PR.

Signed keepalive recovery challenges must reserve their current workflow attempt
before starting a runner. Shared `should-dispatch --authority-challenge` verifies
the existing signed envelope and persists primary state before granting dispatch;
denied storage is a failed reservation, not an invisible successful recovery run.

Repository-variable runner storage must surface denied writes: HTTP 401/403
cannot count as a successful reservation or recorded completion. The shared
runner source propagates these errors to its caller, while a missing variable
(PATCH 404) still uses POST creation. Explicit best-effort reads are unchanged.

When a bug is identified in workflow templates:

### Step 1: Classify the Bug

| Category | Scope | Example |
|----------|-------|---------|
| **Template bug** | All repos using template | Logical expression `|| 'true'` always true |
| **Reusable workflow bug** | All repos calling the workflow | Missing output parameter |
| **Consumer-specific** | Single repo | Wrong CI workflow name in verifier |

### Step 2: Assess Impact

```bash
# Check which repos have the affected file
for repo in Template Travel-Plan-Permission trip-planner Manager-Database; do
  echo "=== $repo ==="
  curl -s -H "Authorization: token $TOKEN" \
    "https://api.github.com/repos/stranske/$repo/contents/.github/workflows/FILENAME" | \
    jq -r '.content' | base64 -d | grep -E "PATTERN" | head -5
done
```

### Step 3: Fix Strategy

| Bug Type | Fix Location | Propagation |
|----------|-------------|-------------|
| Template bug | `templates/consumer-repo/` | Auto-sync to registered repos |
| Reusable workflow | `.github/workflows/reusable-*.yml` | Immediate (all callers) |
| Consumer-specific | Consumer repo directly | Manual PR |

### Step 4: Create Fix Tracking Issue

For bugs affecting multiple repos, create a tracking issue with:
- [ ] Bug description and root cause
- [ ] List of affected repos
- [ ] Fix commits/PRs for each location
- [ ] Verification steps

> Not to be confused with the **transient alert** for actionable consumer-sync
> drift ([#2210](https://github.com/stranske/Workflows/issues/2210)), which
> `Health 68 Consumer Sync Drift` refreshes while the incident persists and
> closes after a clean comparison. See
> [`DURABLE_TRACKING_ISSUES.md`](DURABLE_TRACKING_ISSUES.md).

---

## Common Bug Patterns

### Logical Expression Bugs

**Pattern**: `${{ inputs.flag && 'true' || 'true' }}`  
**Problem**: Always evaluates to 'true', input cannot disable feature  
**Fix**: `${{ inputs.flag && 'true' || 'false' }}`

**Affected files** (historically):
- `agents-orchestrator.yml`: `enable_watchdog`, `enable_keepalive`
- `agents-issue-intake.yml`: `post_agent_comment`

### Missing Event Handlers

**Pattern**: Workflow has trigger but no corresponding job  
**Example**: `workflow_run` trigger without handler job  
**Detection**: Search for trigger in `on:` block, verify matching job exists

### Sparse checkout state leaking into a later checkout

**Pattern**: A job checks out one local action with `sparse-checkout`, then runs a
second `actions/checkout` into the same workspace and expects the complete
repository to be present.

**Problem**: The later checkout can retain the first checkout's sparse worktree
configuration. A subsequent local action then fails before useful work begins
with `Can't find 'action.yml'`, even though the action is present on the
repository's default branch.

**Fix**: Put the preliminary sparse checkout in a dedicated `path:` and invoke
the local action from that path. Reserve the workspace root for the later full
checkout. The auto-label workflows use `eligibility-source/` for this reason.

### Hardcoded Values

**Pattern**: Repository-specific values in templates  
**Examples**:
- `allowed_keepalive_logins: 'stranske'`
- `ci_workflows: '["ci.yml"]'`
- Bot account names in comments

**Fix**: Use variables or empty defaults with clear documentation

### Workflow input typing mismatches

**Pattern**: passing a string into a reusable workflow input declared as `number`.

**Fix**: pass an actual number expression (often via `fromJSON(...)`) so the workflow
template validator and runtime typing agree.

### Action Version Inconsistencies

**Pattern**: Mixed versions of same action across workflows  
**Example**: `actions/github-script@v7` in some files, `@v8` in others  
**Fix**: Standardize on single version, update all files together

---

## Bot Collaborator Access

The `stranske-automation-bot` account needs push access to consumer repos for:
- Autofix commits
- Agent-created PRs

### Checking Access

```bash
curl -s -H "Authorization: token $TOKEN" \
  "https://api.github.com/repos/stranske/REPO/collaborators/stranske-automation-bot/permission" | \
  jq '{permission}'
```

### Granting Access

```bash
curl -s -X PUT \
  -H "Authorization: token $TOKEN" \
  "https://api.github.com/repos/stranske/REPO/collaborators/stranske-automation-bot" \
  -d '{"permission": "push"}'
```

**Note**: The bot must accept the invitation. Check pending invitations at:
`https://github.com/notifications`

---

## Sync Workflow Details

### What Gets Synced

Maint 68 is manifest-driven:

- **What** gets synced is declared in `.github/sync-manifest.yml`.
- **Where** files come from is either `templates/consumer-repo/` (most items) or
  repository-level directories like `.github/scripts/` (for shared scripts).
- **Which repos** receive updates are listed in `REGISTERED_CONSUMER_REPOS`.

The fleet-wide docs registry and scorecard settings remain in the Workflows
root `config/source_of_truth_docs.yml`. The manifest resolves the same target
from `templates/consumer-repo/` for consumers, where the file names only the
local README and agent guidance (with case-insensitive `AGENTS.md` discovery).
Do not distribute the fleet registry to consumers or add repo-specific fleet
entries to the consumer template.

#### Manifest Schema and Compiler

`.github/sync-manifest.yml` is parsed by a **typed, deterministic compiler**
(`scripts/sync_manifest_compiler.py`) before any consumer mutation can happen.
The compiler resolves source ownership once, validates every entry, and raises
one aggregated `ManifestCompileError` before sync fan-out so invalid entries
never reach the sync or drift-check loops. It emits the deterministic
`workflows.consumer-sync-plan/v1` JSON consumed by sync, drift, validation, and
template hashing. Its machine-readable schema is
[`consumer-sync-plan-v1.schema.json`](../contracts/schemas/consumer-sync-plan-v1.schema.json).

Validated fields for each sync entry:

| Field | Type | Notes |
|-------|------|-------|
| `source` | safe relative path, required | Resolved once from its declared source tree |
| `source_tree` | `"template"` or `"root"`, optional | Defaults to the section owner; selects exactly one source tree with no fallback |
| `target` | safe relative path, optional | Defaults to `source`; effective targets must be unique |
| `description` | str, required | Included in the plan for operator summaries |
| `sync_mode` | `"create_only"` or absent | `None` = always overwrite |
| `include_repos` | non-empty list of `owner/repo`, optional | Omitted = fleet-wide; limits delivery to named consumers and cannot overlap `skip_repos` |
| `skip_repos` | list of str or `{repo, reason}` dicts | Repo-specific exclusions |
| `overwrite_repos` | list of str | Repos that ignore `create_only` |
| `is_directory` | bool, optional | Defaults to `False` |
| `prune` | bool, optional | Delete tracked consumer files absent from an explicitly managed directory. Defaults to false. The three vendored npm packages opt in. Repository filters still apply, and the dry run lists each removal. |
| `template_sync` | `"exact"` or absent | Controls template validator |
| `delivery` | `"copy"` or absent | Runtime-fetched files belong under `runtime_fetched`, not a copy section |
| `requires` | list of manifest targets, optional | Transitive co-delivery dependencies for source-delta plans; targets must exist and cycles are rejected |

### Product-edit upstream decisions

**#6877 — `templates/consumer-repo/.github/workflows/agents-guard.yml` (product-only stale pins).** Maint 68 reported pin lag in stranske/Portable-Alpha-Extension-Model, stranske/Travel-Plan-Permission, and stranske/trip-planner. Each upstream diff is limited to `actions/create-github-app-token@` and `stranske/Workflows/.github/actions/setup-api-client@` `uses:` pin lines (plus existing `#3185` comments). Do not downgrade the Workflows template to product SHAs `f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc` or `b6480b8b191f7443c0c69765e50c1f8873734eb7`; keep fleet pins `acaece7d8da19e4b5d04e168913c70a76932682e` and `dff9aaf44b5578eb72fa972412cc0e2e3e3b6d92` on current `main`.

**Agents guard and PR 46 contract.** Every receiver gets the same [Health 45 Guard](../../templates/consumer-repo/.github/workflows/agents-guard.yml) and [PR 46 contract](../../templates/consumer-repo/.github/workflows/pr-46-dependency-repair-contract.yml). Both run on `pull_request_target`, including when a label is added or removed, so a routing-label change on an unchanged head produces a new guard result. The trial in learning-management-system that kept a second copy ended with #6559; the comparison is in [workflow decisions](../reports/workflow-decisions.md#one-version-of-the-two-receiver-checks-29-december-2026).

**Agents-guard.yml pin-only product-edit drift.** When Maint 68 files an upstream issue titled exactly `Carry product edit upstream: templates/consumer-repo/.github/workflows/agents-guard.yml` and the reported diff is pin-only (for example stale `actions/create-github-app-token` or `stranske/Workflows/.github/actions/setup-api-client` SHAs in a consumer copy), treat it as **product-only** drift. Keep or refresh the canonical fleet pins in the Workflows consumer template; do not adopt older SHAs from Portable-Alpha-Extension-Model, Travel-Plan-Permission, trip-planner, or other products. Those receivers realign on the next Maint 68 sync once they no longer hold a qualifying product edit for that manifest path.

**`SIM108` in `tools/resolve_mypy_pin.py`.** Workflows carries trip-planner's no-inline-`# noqa: SIM108` intent using `output_version = mypy_version or (matrix_version or "3.14")`, which needs no suppression or per-file ignore, so Ruff `SIM108` passes here and in `SIM`-enabled consumers. `stranske/trip-planner`'s `if`/`else` without `# noqa: SIM108` behaves the same; product repos may keep that form for byte alignment with trip-planner. It is treated as product-only and is not adopted, because SIM-enabled consumers would fail on it. Maint 68 sees trip-planner's copy as a conflicting edit. It writes the Workflows version only while an open issue titled exactly `Carry product edit upstream: tools/resolve_mypy_pin.py` names trip-planner and records that diff. Keep that issue open, and do not use a closing keyword, until the sync PR carrying the replacement has merged in trip-planner and `detect()` in `scripts/consumer_sync/detect_product_edits.py` returns `not_edited` for its copy. Maint 68 keeps a replaced entry recorded on later syncs and does not close the issue itself, so then close it by hand with the product-only reason.

For the reviewed LMS Health 45 source range `8048bdff..1cbb2e93`, start Maint 71 on the default branch with the ordinary `candidate` selector, the immutable source-delta handoff and `cleanup_branches=false`. Its native preview binds the one Guard file, the current receiving base, and all three canary policies. The ordinary signer advances the merged LMS #895 ref using its observed head. If publication was interrupted after signing, rerunning the same stage recovers the matching signed head. Maint 71 applies the usual seal, review, checks and commit authorization. A changed canary or receiver requires fresh qualification. [Source qualification](https://github.com/stranske/Workflows/actions/runs/47234426287)

Removal targets are typed separately and cannot collide with a copy target.
A removal can declare `skip_repos` using the same repository names or
`{repo, reason}` mappings as a copy. Maint 68 omits skipped paths from both
staging and removal, Maint 69 honors its own repository selection, and drift
checks do not classify retained paths as obsolete. Use the canonical spelling of
a registered consumer or the integration repository. A skip leaves existing
bytes under receiver ownership. It cannot reinstall a file already removed. Trend
retains four helpers for two kinds of keepalive coverage, belt scans, and
checkout selection (Workflows #5525). Other recipients still remove the helpers.
`excluded:` and `runtime_fetched:` remain metadata-only sections.

Each normalized copy record adds its resolved `source_tree`, `resolved_source`,
`content_sha256`, and a stable `effect_fingerprint`; the plan adds
`manifest_sha256` and `plan_id`.
Directory content hashes are computed from a sorted relative-path/content
inventory, so identical inputs produce byte-identical JSON.

#### Canary-Gated Fan-out

Maint 68 separates a sync plan into `preview`, `canary`, and `promote` phases.
An ordinary scheduled or manual no-filter run defaults to `canary` (release
publication deliberately does not start a second sync cycle):
it can open sync PRs only for the three representative repositories declared in
`config/consumer_sync_canaries.json`. Those canaries span runtime/build shapes
and the fleet's automated-review profiles; at least one must exercise the Codex
review profile before promotion. The selection artifact records the exact
compiled `plan_id`, desired hash, and prospective affected paths for every
registered repository before any consumer write.

For a retained one-receiver source delta, invoke the native receipt reader
from Workflows main with its original run ID and exact compiled plan ID:

```bash
gh workflow run maint-68-sync-consumer-repos.yml --repo stranske/Workflows \
  --ref main -f phase=preview -f native_scope_run_id=<original-run-id> \
  -f expected_plan_id=<full-sha256-plan-id>
```

Download `native-no-impact-canary-receipt` from the preview run and check
`run_id`, `run_attempt`, `archive_sha256`, the source range, and the enumerated
canary projection. The preview runs only the reader and uses its own history
title even when rejected. A verified no-start receipt does not supply required
checks or promotion evidence. Normal Maint 71 ownership and exact-plan
canary evidence still govern any later signed delivery.

The one-delivery LMS PR 46 pilot was retired after the signed workflow from
[LMS #894](https://github.com/stranske/learning-management-system/pull/894)
was installed and exercised on native Gate events. The completed plan remains
readable through this preview. Its exact archived identity is refused by the
writer and continuation paths. Later LMS changes use normal managed delivery.

Maint 68 supports two immutable plan scopes. `full` compiles every manifest
entry and is the scheduled drift-reconciliation default. `source-delta`
compiles the same typed manifest, then selects only entries whose resolved
source changed in an exact Workflows commit range. This lets a dependency-only
source repair reach consumers without absorbing unrelated, unpromoted workflow
drift. Directory entries match changed descendants. Dependencies are declared
by a selected entry's typed `requires` field and expanded transitively. The
path-classifier action therefore carries its lease-contract bootstrap dependency, so a
consumer whose base predates that contract can still evaluate its initial
staged delivery safely. Manifest operational changes and unknown fields fail
closed and require `full`. Comments and descriptions on known copy/removal
entries may accompany a source delta only when the selector reads both immutable
Git manifests, rejects ambiguous YAML, and proves all other raw selector fields
and compiler-derived effects identical against the same clean source checkout.
The supplied full plan must match that actual compiler output. Changed source,
target, delivery mode, repository policy, dependencies, create-only/overwrite
behavior, removal declarations, manifest mode, or unrecognized metadata retain
the full-scope refusal. Description equality never substitutes for payload proof.
Historical removals are never replayed by a source delta, even when their
operator descriptions change. The uploaded `sync-plan-scope.json` records both
plan IDs, the exact base/head, changed paths, selected targets, dependencies and
ignored paths; admitted metadata changes also record native manifest hashes,
source tree/mode, selector digest and compiled operational digest.

Maint 68 executes its compiler/selector from its frozen source commit. A selector
repair therefore needs a newly reviewed source snapshot that contains that
repair; dispatching an older source SHA still runs the older selector. Freeze the
new source packet through the existing delivery process while retaining the
reviewed payload blob, mode, exact target scope and normal canary guards. This
is not permission to submit a full plan containing unrelated targets.
If no manifest-managed source matches the range, Maint 68 records the empty
scope and skips the consumer fan-out entirely.
Changes to the status-ignore reconciler, its consumer copy, or the consumer
`.gitignore` template require `full` scope because that managed block is applied
only by plan-wide reconciliation; the scope selector fails closed if such a
range is requested as `source-delta`.

Start a bounded source-delta candidate with the source repair's exact first
parent and merged head:

```bash
gh workflow run maint-68-sync-consumer-repos.yml \
  --repo stranske/Workflows \
  --ref main \
  -f phase=canary \
  -f delivery_scope=source-delta \
  -f scope_base_sha=<repair-first-parent> \
  -f scope_head_sha=<repair-merge-commit>
```

Maint 71 writes that same scope, source commit, and immutable range into every
canary evidence row. Every `phase=promote` run recovers the exact source commit
from the evidence; a source-delta promotion also recovers its exact base. The
workflow checks out that historical source head and recompiles the same plan.
A later commit on `main` therefore cannot silently join an authorized delivery,
including a full-plan promotion. Do not substitute a moving branch name for
either source-delta SHA.
Before any checked-out source script runs, Maint 68 requires the resolved source
commit to be an ancestor of the workflow dispatch ref and the scope base to be
an ancestor of that source. New source-delta delivery commits also bind the full
plan ID, scope, range, and source commit into their immutable GitHub-signed
commit message; Maint 71 rejects canary evidence when PR-body metadata does not
match that commit and the validated delivery record.

An explicit `repos` input may narrow a canary run to a subset of those configured
canaries, but it cannot expand a canary run into non-canary repositories. The
selector fails closed with `canary_selection_contains_non_canary` if an operator
tries. Canary corrections refresh the stable `sync/workflows-candidate` branch
and its existing PR instead of opening another hash-named PR for every candidate
plan. Promotion likewise refreshes one stable `sync/workflows-delivery` PR per
non-canary; immutable plan and desired-tree identity live in the delivery
record instead of the branch name.

For a stable canary with a seal-only failure, Maint 71 may continue to the
existing seal lifecycle when the exact-head `Gate / gate` run, complete job
list, generated-seal annotations, and classifier log prove the expected
`delivery_not_sealed` or `sealed_head_mismatch` hold. This includes a stale
seal and a failed Gate that started before the current seal was written (using
the attempt's start time for reruns). This is lifecycle continuation only: the
original failed check classification remains failed, every other failed or
nonterminal job still blocks, and only a fresh Gate after sealing can satisfy
the required check for merge. Missing, incomplete, mismatched, or unreadable
workflow evidence keeps the base-refresh path blocked as before.

Do not wait for consumer CI in that workflow. Maint 71's
`active_sync_hash=candidate` pass publishes `sync-canary-evidence.json` and
uses the existing API client token to dispatch Maint 68 with `phase=promote`,
`delivery_scope=auto` (infer from evidence), and that artifact's JSON as
`canary_evidence_json` once the exact-head gate authorizes it. For manual
recovery, use the same immutable evidence and inputs. Promotion rejects absent, stale or
mixed-plan evidence, failed required checks, and active non-outdated review
threads. A successful promotion targets all registered non-canary repositories
once every configured canary has current, green, review-clear evidence for the
same plan.

The normal chain is automatic: Maint 68 dispatches the candidate selector after
writing canary PRs; Maint 71 dispatches `phase=promote` only after the persisted
evidence is complete and every candidate exact head is prepared or safely
recovered. Candidate PRs stay open. A successful promotion dispatches the
`campaign` selector, which prepares the stable candidate and delivery PRs for
the same plan across the entire registered non-admin fleet. Every configured
canary must be exact-head ready, already merged for that plan, or proven
unchanged. An open, unfinished non-canary delivery for that plan covers its
repository in the preflight. Maint 71 lists it under `not_ready` with its
current status and leaves it open to finish independently. A missing PR without
verified no-change or merge evidence still blocks authorization. Maint 71
rechecks each authorized head before merging it.

A non-canary whose GitHub Actions is disabled cannot produce a Gate result.
Maint 71 records it as `consumer_actions_disabled`, excludes it from the
required set, lists it under `not_delivered`, and names it in the step summary
(`owner=repository-owner; next=enable-consumer-actions`).
The permission is read afresh on every pass and never cached, so a repository
whose Actions is enabled again rejoins the next pass with no manual step. A
permission that cannot be read does not exclude anything: the repository keeps
its ordinary `error` row, which still blocks, with the read failure in
`actions_permission_error`. Generated-branch Gate
completions provide event-driven wakeups through the synced Gate-followups hub.
Maint 68 binds that handoff to the exact plan ID, plan scope, source range, and
source commit. A canary that already matches the plan contributes explicit
`no-change-canary` evidence containing its observed default-branch SHA; Maint 71
accepts it only while that SHA is still the live default-branch head and its
active-ruleset required checks are green. Recovery
from a previously merged candidate is likewise restricted to the dispatching
plan and source commit. Thus a no-diff run cannot silently recycle an older
merged candidate and promote stale content. If no open candidate, current
no-change evidence, or same-plan merged candidate exists, the evidence pass
fails closed. The remediation is to rerun Maint 68 for the intended immutable
full plan or source range, never to reuse an older evidence artifact. These
Maint 68 reads its existing native plan artifact through
[the scoped receipt helper](../../.github/scripts/consumer_sync/maint68_scoped_receipt.js),
which verifies the plan ID, scope, and source commit before any receipt is
trusted. These
rules are enforced by [the sync run contract](../../.github/scripts/consumer_sync/sync_run_contract.js),
[the Maint 71 merge helper](../../.github/scripts/consumer_sync/maint71_merge_sync_prs.js)
and [the sync PR merge contract](../../.github/scripts/consumer_sync/sync_pr_merge_contract.js).
The workflow carries the immutable fields between those boundaries.

The promotion evidence builder requires a nonempty string `plan_id` and immutable
`source_commit` on every canary row, with matching plan, scope, range, green
required checks and zero active review threads. Non-string plan IDs are held
before API calls, matching Maint 68's jq evidence parser. Merged-canary recovery also
matches the report's PR, head, plan and source to that evidence. Prepared sealed
canaries remain eligible: requiring them to merge first would deadlock the
fleet prepare/commit contract. Read-only or auto-merge-disabled passes cannot
dispatch. Maint 71 writes the held, waiting, dispatched or already-promoted
disposition to its summary. Dispatch is request evidence only; it does not
establish a successful promotion or merged consumer delivery.

Maint 68 promotion run titles include the evidence's exact plan ID and source
commit. Maint 71 suppresses a duplicate after a successful default-branch run
with that binding, and defers only while a promotion with the same plan/source is active.
Each plan/source gets one initial dispatch and at most two redispatches; failed
or cancelled runs consume that allowance. Exhaustion appears with the plan ID
in the health line and fails the independent check, requiring owner repair.
Promotion uses the persisted final reconciliation evidence and report, not the
pre-merge snapshot's authorization flag: reconciliation may seal/prepare a head
after that snapshot. Fresh failed checks, active threads, or missing canaries
still hold dispatch. Run-history reads paginate and refuse incomplete GitHub
search results rather than silently authorizing a duplicate.

Maint 68's Generate summary job reports
`plans sealed awaiting promotion: N, oldest: <age>` and lists each pending
plan/source binding. It observes trusted current open canary delivery records,
or the latest merged candidate when there is no open successor; superseded
closed attempts do not accumulate. A plan is pending from its earliest current
seal until a successful default-branch promotion with its exact plan/source
binding is observed. Partial sealing is included so a stalled chain stays
visible. A queued, dispatched or failed promotion does not clear the count.
Legacy run titles without a plan/source binding cannot prove completion for
this check; rerun with revalidated evidence to establish a bound receipt.
An independent `health-71` check fails when the oldest seal exceeds 48 hours or
observation is unavailable. The summary publishes it with the native workflow
App token and job-local `checks: write`; cross-repo reads retain the API client.
The check verdict does not fail the promotion workflow itself: otherwise an
overdue promotion could never succeed and clear its own alert. API/read failures
report `UNKNOWN`, never zero. A successful promotion is still separate from the
later fleet commit and consumer acceptance.

The focused local gate is
`node --test .github/scripts/__tests__/maint71_promote_dispatch.test.js`, which Gate
and Selftest CI run through their `__tests__` glob. Its
parser regression executes the actual Maint 68 scope-resolution shell and jq
filters for both evidence envelopes and both immutable plan scopes.
Maint 82 matches configured review-bot identities case-insensitively after
removing an optional terminal `[bot]` suffix from both the configured identity
and the observed login. This reconciles REST and GraphQL representations without
expanding the configured reviewer allowlist; original author logins remain in
finding evidence. Resolved, outdated and ignored-path threads remain excluded.
An empty discovered queue is not completion evidence when discovery is incomplete.

Maint 82 retains every transient Maint 71 handoff with an immutable plan binding,
idempotency key, and due time and supplies a ten-minute fallback for
candidate/campaign evidence holds, delivery-review startup,
pending checks, changed heads, review windows, reviewer settlement, sealed Gate
checks, and stable candidate base refreshes, so an absent event cannot strand
the lifecycle. It does not retry actionable CI failures, unresolved review
findings, or a dry-run-only sealed-head mismatch as if they were timer states.
Successful Maint 71 stale closures publish terminal handoffs from the closed
PR's own head, generation, and plan identity; a dry-run closure does not.
If the close response has a different head or branch from the selected PR,
Maint 71 records the closure without that selected identity and emits no
terminal handoff for the superseded head.
Maint 82 also checks retained nonterminal handoffs against the live PR. A
confirmed closed PR on the retained branch retires that PR's old queue item.
If its head changed, the old immutable head stays intact, the observed closed
head is recorded separately, and the disposition is only `closed`, never a
claim that the old head merged. Open PRs, changed branches, and API failures
remain unresolved; no record borrows evidence from a replacement delivery.
Delayed older handoffs cannot revive a terminal record or retire a later
reopened record for the same immutable delivery. A later observed Maint 71
handoff can revive it if the PR is reopened without changing head or
generation. Maint 82 verifies every incoming nonterminal handoff against the
currently open PR's branch and head before planning it, including when the
previous record was also nonterminal. A newer report timestamp alone is not
open-PR proof. Verification errors are recorded as warning evidence and
exclude the affected PR from that run's continuation selector.
Malformed incoming handoffs are rejected before their PR keys can suppress
live reconciliation of retained records; identifiable keys are blocked from
continuation for that run.
Stale-close handoffs are also checked against the currently closed PR before
acceptance; an old close report cannot retire a PR reopened on a new head or
generation. Source observation times are ordered across the whole PR, not
only within one generation.
A retained nonterminal record whose live open PR moved to a new head is also
withheld from continuation until its owner publishes a matching handoff.
For a trusted same-repository dev-tool PR on the same generated branch, Maint 82
also persists a scoped current-head reconciliation request. It preserves the old
handoff identity and grants no seal, merge, or source authority. Maint 71 reads
and validates the replacement through its normal native path. Forks, drafts,
unknown identities, and full-sync source changes do not gain this wake-up.
The request key binds head, consumer base, and mergeability; successful native
receipts remain acknowledged while that request is queued. Fresh matching
handoffs and closure retire it. Maint 82 dispatches one due writer per sweep and
leaves all other intents durable while a Maint 71 writer is active or queued.
`campaign_prepared` delivery records are stored as terminal evidence but
schedule campaign authorization; Maint 82 therefore verifies their live open
PR and reconciles closure before scheduling that continuation.
The owner exclusion for `stranske/Collab-Admin` is case-insensitive and applies
before registered or explicit campaign discovery, limits, API calls, cached
items, handoffs, reconciliation errors, blocker keys, counts and reports.
Historical receipts remain append-only; only the active campaign projection is
pruned. Scheduled Maint 82 continuations therefore exclude that repository.
The `delivery` selector targets only registered `sync/workflows-delivery`
handoffs with the selected immutable plan, scope, base and source; candidate-only
repositories are not sent to that lane as false `target_missing` failures.
Maint 68 and Maint 71 share one repository-scoped GitHub Actions concurrency
group for every stable-PR writer run. The boundary starts before either workflow
reads consumer PR state and remains held through branch publication, review
request reconciliation, lifecycle body replacement, merge, and cleanup. The
group is intentionally not partitioned by workflow, selector, phase, plan,
generation, head, or ref: candidate and campaign selectors can target the same
stable PR, and Maint 68 can refresh that PR while Maint 71 advances its review
lifecycle. The group admits only one running writer, so a writer paused after
its final identity read cannot race another writer into a whole-body PATCH.
The shared writer group uses `queue: max` to retain pending deliveries. Maint 82 replays persisted transient handoffs from their immutable
bindings. If a request was displaced before its handoff was persisted, rerun
the original normal selector with the same immutable inputs. After any failed
or cancelled writer, the next holder re-reads the durable
plan/generation/head record and reconciles any partial comment, body, branch,
or label state.

The `campaign` selector retains the non-manual fleet scope needed for exact-head
authorization.
Promoted delivery commits carry their exact canary evidence in the verified
commit message so Maint 71 can replay the same promotion if a consumer base
advances during review; editable PR body fields never authorize that replay.

Maint 71 persists and validates the `sync-canary-evidence-premerge` artifact
before promotion is allowed to run. A GitHub pre-job approval hold, a cancelled
evidence step, or an artifact-upload failure therefore leaves the
candidate PRs open and recoverable. If an older operator merged the stable
candidate PRs before evidence was durable, Maint 71 may reconstruct evidence
only from the latest trusted, actually merged `sync/workflows-candidate` PR in
each configured canary, rechecking that exact head's required checks and live
review threads. Maint 68 still rejects a stale or mixed recovered plan.
Candidate mode derives its repository scope from
`config/consumer_sync_canaries.json`; non-canary delivery branches are excluded
and cannot create false `target_missing` failures.
Maint 71 reads required contexts from legacy branch protection when available,
then from active repository and inherited organization rulesets. It fails
closed if neither protection surface is visible. A successful ruleset query
that returns no required checks is authoritative for ordinary repository-local
contexts. Generated sync deliveries additionally require `Gate / gate`, even
when the consumer ruleset is empty, and Maint 71 rechecks that context on the
exact head immediately before every merge attempt. Cancelled informational
jobs therefore do not become invented required failures, while the shared
delivery contract cannot merge around a failed or missing Gate.
A consumer whose own CI runs outside Gate declares it in
`.github/config/required-contexts.json` on its default branch, the same file
the Gate summary reads (`{"required_contexts": ["<check run name>", ...]}`;
the file is repo-owned and never synced). Maint 71 reads it from the
delivery's base branch, so a delivery cannot loosen it, and applies it to
generated deliveries only. A declared check that failed, was cancelled or
timed out blocks the merge as a `repo-local-failure`; one still running is
awaited. A declared check with no run on the exact head is awaited only while
some GitHub Actions run on that head is unfinished; once every Actions run has
finished it never started (path filter, renamed job, held workflow), so it is
reported as `never started, merge blocked` and remains `checks_pending`.
An absent mandatory result is UNKNOWN, never PASS: repair the producer or
correct the consumer-owned declaration through its source owner, then obtain
fresh exact-head evidence. An unreadable declaration is `MERGE BLOCKED`, not
an empty mandatory set; any read error other than a 404 fails that repository's pass. Every
delivery row in the merge report carries `consumer_declared_contexts` with the
declared checks by outcome. Undeclared checks still never block, so agent
event jobs that fail on sync PRs stay non-blocking. Added after
stranske/Orchestrator#530 merged with its own `verify.py` red, because that
repository has no branch protection and `Gate / gate` was green.

Health 45 publishes `Health 45 Agents Guard / guard` on the event PR's full
head SHA independently of agent-label eligibility for normal PR events.
Ineligible normal PR events initialize an explicit successful no-op only after
the eligibility action succeeds and a complete paginated exact-head status read
proves no guard verdict exists. Reopened/ready events preserve an existing
same-head verdict; failed or incomplete lookup fails closed.
Ineligible label/unlabel events publish
nothing when the existing same-head verdict is non-success or absent, and
invalidate an existing same-head success when the policy receipt no longer
matches; an absent verdict remains missing and blocks delivery. Removing the
last agent label must never clear an evaluated failure. Failed
evaluation, a failed or missing eligibility check output (as opposed to an
explicit `should-run=false` ineligible label/unlabel event with no existing
success verdict), cancellation or blocked changes publish failure.
The independent `guard` job remains mandatory where declared: its successful
base-bound label-event result cannot replace a failed or absent PR-head status.
The inline publisher uses only the workflow token and never imports checked-out
code or pooled secrets. A denied status write fails the job; fork/token restrictions
do not authorize bypassing a missing result. Consumer templates keep the existing
`pull_request_target` label trigger, privileged base checkout, and safety validator
unchanged (delivery stays with Maint 68/71). Workflows #5665 proposes read-only
manual evaluation on its default branch. For label events and fork control-file
changes see the [Guard publication contract](../keepalive/FORK_GATE_STATUS_PUBLICATION.md#health-45-agents-guard-bridge)
and verify any published verdict on the exact head.
Evaluated policy receipts and both status publishers derive provider routing
labels from the enabled top-level entries in `.github/agents/registry.yml`,
read through the contents API at the PR's immutable base SHA. Nested preflight
flags do not disable providers that route PR keepalive. Existing generic switches
and the legacy Copilot guard label remain covered. Registry read/shape failures
fail closed; no PR checkout code or downloaded code executes in a publisher.
The trusted fork publisher revalidates the base SHA along with the head and run
attempt before publication. Newly enabled registry providers therefore invalidate
an old success when their routing labels change. Eligibility uses the same trusted-registry-derived routing output before guard
evaluation, including providers whose issue-intake preflight is disabled. Registry
read/parse failures enter the existing publication failure diagnostic handler.
The evaluated-digest metadata
step uses the repository-approved immutable github-script v9 commit on both
source and template; this does not establish hosted execution or review acceptance.

Review-thread and final exact-head GraphQL reads use a separate read-only
token-aware path, selecting the service-bot quota by its GraphQL (not REST-core)
budget when it is eligible and rotating away from an exhausted identity.
Response/error rate headers update the resource they identify, and headerless
GraphQL calls decrement the GraphQL budget rather than the REST-core budget;
rotation therefore cannot reselect a token whose GraphQL quota just reached zero.
A partial response that explicitly reports zero remaining is authoritative even
without a limit header; other incomplete snapshots use a one-call estimate.
Reviewer-response and proof-bound thread reads use the same path; incomplete
reviewer evidence cannot satisfy the settlement window. Cross-repository
PR mutations remain pinned to `OWNER_PR_PAT`; a missing, partial, denied,
paginated, or rate-limited review response is unknown and blocks sealing or
merge. The final merge request also supplies the expected head SHA.

Maint 68 creates stable deliveries ready for review with
`sync:delivery-staging` and disables auto-merge before every real head update.
If a later run computes the same base and desired tree, it preserves the PR's
current review/seal state; metadata-only refreshes therefore cannot restart
review forever.

Before a source-delta run rotates an open stable PR, Maint 68 clones the
consumer with complete commit history but omits historical blobs from the
initial transfer. A depth-1 clone followed by unshallowing failed on some
existing stable branches with Git's `shallow file has changed` error. Maint 68
fetches the stable head and uses the full PR merge-base to compare unmerged
file changes with the paths actually staged for the new plan and current
consumer base. Manifest targets skipped for this consumer, including existing
`create_only` files, do not count as staged. If an omitted file is not already
present on that base with the same Git tree entry (mode, type, and content),
it fails closed with
`source_delta_drops_unmerged_targets`; rerun
a full-scope canary instead. A narrow refresh must not silently discard schema
or other prerequisites staged by an earlier, still-unmerged plan.

Created and refreshed deliveries also carry the `sync`, `automated`, and
`workflow:source-sync` labels plus the `workflow-source:sync_campaign` marker.
For compatibility, consumer event handlers accept the underscore sync alias
(`workflow_source_sync`) and the colon or underscore maintenance variants
(`workflow:source-maintenance` or `workflow_source_maintenance`) as the same
controlled source label. Generated sync provenance is authoritative over
issue-like text in a file summary only when one of those controlled source
labels appears with both `sync` and `automated`, the stable
`sync/workflows-candidate` or `sync/workflows-delivery` branch, the canonical
Workflows producer, and a complete immutable consumer-sync marker. Removing
any binding restores ordinary explicit-issue precedence.

Every real head update is fail-closed on commit identity. Maint 68 mints a
repository-scoped Workflows GitHub App installation token, uploads the staged
blobs/tree through GitHub's Git database API, and creates the commit without
custom author, committer, or signature fields. GitHub therefore signs the App
commit. The same repository-scoped App token verifies both an existing stable
head and the newly published head, so an exhausted owner PAT cannot interrupt
signed-delivery proof. Maint 68 compares the returned tree to `git write-tree`,
requires a `verified=true` / `reason=valid` signature, and only then atomically
publishes the stable branch with `--force-with-lease`. An existing exact-tree delivery
with an unsigned head is replaced rather than treated as a no-op. Maint 71
independently requires a valid cryptographic signature on the exact workflow-
sync PR head before merge. This accepts GitHub App, GPG, SSH, and S/MIME
signatures that GitHub validates while still rejecting unsigned generated
heads. The sibling dev-tool sync lane is excluded until its producer gains the
same signed-commit contract. This prevents synced workflow files from reaching
consumer `main` through an unsigned automation commit and avoids GitHub's
subsequent workflow trust approval hold.

Maint 71 starts bounded reviewer settlement while the PR remains ready. Before
starting its clock it posts the review request configured in
`config/consumer_sync_review_policy.json` (currently `@codex review`) on the
exact generated head. A plan/generation/head marker makes retries reuse only
a request bearing the configured command from the authenticated owner-token
writer; a generic Actions bot comment is not sufficient. Formal reviews and
inline replies count only when their commit matches the requested head, while
ordinary PR comments must name that full head. The initial reviewing transition
revalidates the PR after the request is posted and preserves the latest observed
delivery body or fails closed on drift. An old `reviewing` record without a
request is repaired and cannot time out into sealing. Dry-run,
evidence-only, and resolution-only passes inspect an existing request and
reviewer evidence, report missing requests or clock repairs, and preview seal
readiness without posting comments or changing PR bodies.
Already-sealed open deliveries also require a durable exact-head request whose
timestamp is no later than the settlement clock. A legacy timeout seal without
that request is preserved in the reconciliation report and restaged by Maint 71;
it cannot authorize canary promotion or merge. Fresh review then starts through
the normal source-owned request and seal sequence. Restaging checks the
current head and plan/generation before any hold mutation and again before
rewriting a mutable delivery, so a concurrent Maint 68 rotation observed at
either read fails closed instead of
being restaged using an older seal.
An already-sealed delivery found draft or with auto-merge enabled is restaged
through the same guarded owner path, which restores ready state and disables
auto-merge before another review attempt. The request lookup re-reads the PR
after scanning request comments so readiness changes during pagination are
included in that decision; an identity change fails closed.
These reads do not make GitHub's PR-body update conditionally atomic, so the
shared Maint 68/Maint 71 writer group covers the final-read-to-PATCH window.
Exact-head plan, seal, and Gate guards still deny authorization when drift is
observed, including work replayed after a pending run was replaced.
Dry-run reports count an unrequested legacy seal explicitly without mutating it.
The policy requires one response, not all configured reviewers, after a
seven-minute quiet period. If every reviewer
reports capacity unavailability, settlement degrades after the quiet period;
if nobody responds, it degrades after fifteen minutes. Active non-outdated
review threads are never waived by either fallback. Reviewer statuses and
comments that explicitly say a review was skipped, excluded, review-disabled,
or not performed are unavailable signals and cannot satisfy the one-response
quorum. A completed negative verdict with substantive review output still
counts as a response; settlement is evidence of reviewer participation, not
approval.
Maint 71 then seals the
exact head, applies the lifecycle label `sync:delivery-ready`, and explicitly
dispatches `pr-00-gate.yml` on the PR head branch with `pr_number`. Labels do not
restart Gate; existing create-only consumer Gates must adopt the dispatch input
contract before this wakeup can work. The
Gate summary rejects an unsealed stable delivery, while the shared merge guard
rejects `sync:delivery-staging` for every merger except Maint 71's verified
sealed path. The staging hold remains until the merge succeeds.

For workflow syncs, a sealed candidate is not merged immediately: it remains
the stable delivery PR while promotion prepares the non-canaries. Only the
campaign-wide exact-head authorization releases the candidate and delivery PRs
for Maint 71's final per-PR merge gate. This preserves one update-in-place
review surface without letting ordinary PR minimization merge it before fleet
delivery is complete.

When a consumer still has an open legacy generation-named
`sync/workflows-*` pull request, Maint 68 holds the stable candidate/delivery
branch rather than creating a parallel replacement. The legacy attempt must
reach terminal disposition before the stable branch becomes its successor; a
release source commit is not authority to replace an in-flight review surface.

The standard Gate's generated-delivery job invokes the Workflows-owned
`generated-delivery-seal` action directly. It does not execute seal policy from
the consumer pull request checkout, so a candidate that changes the local path
classifier or lease-contract copy cannot redefine its own acceptance rule. The
local classifier retains its trusted-base and add-only bootstrap checks as
defense in depth, but it is not the authoritative seal boundary. Maint 71
remains the final boundary and independently requires the exact generated head
to carry a valid GitHub-recognized signature before merge.

Generated `sync/workflows-*` PRs are excluded from both the basic and agent
autofix lanes. Their intentional pre-seal Gate failure is a delivery hold, not
a request for a consumer-branch repair commit; Maint 71 advances the record and
shared defects return to Workflows source before the stable PR is refreshed.
On older consumers, branch protection also requires `gate-summary` alongside
the legacy `Gate / gate` status. Maint 71 treats that exact failed pair as one
pre-seal hold only when both point to the same exact-head Gate run and its
complete job and seal-annotation proof matches. Direct required checks named
`generated delivery seal`, `classify changed paths`/`detect changed files`, and
`gate-summary`/`summary` may describe that same hold, but must bind to the same
exact-head Gate run. The classifier job log must show the same seal exception
and no other error; generic exit annotations alone are insufficient. An extra
failed required check, unrelated classifier error, incomplete evidence, or API
failure still blocks sealing.

Seal-only failures use the single exported `SEAL_PRECONDITION_REASONS` vocabulary
in `sync_pr_lease_contract.js`, shared by the seal action and Maint 71:
`delivery_not_sealed:staging`, `delivery_not_sealed:reviewing`,
`delivery_not_sealed:legacy`, and `sealed_head_mismatch`. An annotation from a
legacy PR-body snapshot does not waive the current record's staging/reviewing/
sealed validation. Invalid records, terminal dispositions, expired leases,
repository mismatches and forked stable heads are not seal preconditions.
Proven seal-only failures are reported as
`seal_pending`, never a repo-local repair request. A stale seal is restaged and
uses the existing configured reviewer settlement policy; active threads and the
bounded review wait still hold it. Integration-only delivery continues to reuse
source review under the existing policy. After settlement, Maint 71 writes the
exact-head seal once and requests a fresh Gate, retaining failed raw check
evidence until the new evaluation succeeds. If the head is already sealed and
the failed run predates that seal, Maint 71 requests fresh Gate evaluation
without rewriting the seal. This applies to canaries and promoted delivery PRs
(`sync/workflows-delivery`, staging/ready labels). Restage, readiness recovery,
and reviewer-request validation precede any Gate recovery; a head about to be
restaged must never be rerun. Maint 71 selects the latest exact-head
`pull_request` run of the consumer's `pr-00-gate.yml` and calls
`actions.reRunWorkflowFailedJobs`, printing
`seal: <repo>#<n> gate rerun run=<id>`. This preserves the PR-only seal,
classification, and summary jobs that a dispatch skips. Queued/in-progress
attempts and completed post-seal evaluations suppress repeat requests. The
shared seal-time comparison treats equality as pre-seal for the original
attempt (timestamps have second precision); a rerun attempt at equality counts
as a fresh evaluation. A completed failure after the seal remains blocking.
When no exact-head PR run exists, or GitHub refuses a rerun with HTTP 403
(`cannot be retried`) or 422, Maint 71 prints `gate dispatch fallback` and
dispatches on the PR branch with `pr_number`. It polls once for the fallback
run and prints `gate requested run=<id>` only upon observing a matching run.
Other 403 failures remain errors.
A refused rerun prints `seal: <repo>#<n> blocked(rerun-refused)` and records the
original status/reason in `gate_request`, even if the fallback fails. Observed
fallbacks also print `gate rerun refused; dispatched run=<id>`. A queued or
post-seal dispatch on the same branch/head suppresses another dispatch.
A dispatched Gate can supply canary evidence, but skips PR-only jobs and cannot
establish merge readiness. The blocker remains visible beside the drainable
count until a fresh PR Gate is available. After a refused rerun, even an observed
dispatch cannot produce the required PR-only jobs. Maint 71 requests one forced
regeneration via `maint-68-sync-consumer-repos.yml`, with `force=true`,
`repos=<owner/repo>` and phase `canary` for candidate PRs or `promote` for delivery
PRs. It retains the source binding and source-delta scope; promotion reuses the
verified head's canary evidence and Maint 68 still validates it. Forced sync
rebuilds the signed delivery from its base and selected payload even when its
tree matches the existing PR, resetting settlement and seal for the new head.
The resulting push starts a fresh `pull_request` Gate, handled by the normal
seal/rerun flow. Metadata-only restaging cannot wake that Gate.
Under the shared stable-writer mutex, a durable PR comment claim records the
repository, head, plan ID and source commit before dispatch. `MAX_FORCED_RESTAGES`
is 2 across all heads for that plan/source binding. At the cap, Maint 71 prints
`seal: <repo>#<n> forced restage exhausted (<k>/<max>); drainable=0 — needs owner or a new plan`.
A new plan or source binding resets the budget. Only markers authored by
`TRUSTED_REVIEW_RESOLUTION_ACTORS` (default `stranske,stranske-automation-bot`)
or the authenticated token's own login count; malformed JSON markers are skipped
with a warning. Credential rotation among trusted writers retains the budget.
Legacy head-only claims resolve their plan/source from the claimed commit;
an unreadable binding blocks further requests rather than replenishing the budget.
On an unchanged head, a definitive dispatch rejection can retry on a later pass.
A bound dispatched run must have completed at least `CLAIM_EXPIRY` (two hours)
ago to retry; active runs and recent completions retain their claims. Claims
without a receipt or with `run_id: null` expire two hours after the timestamp in
`claim.id`, including ambiguous 5xx dispatch failures and runs not yet observed.
Legacy claims without an ID expire from the comment's `created_at` time.
Every suppressed duplicate prints
`seal: <repo>#<n> forced restage already requested <age>; expires in <t>`;
ages and remaining times use milliseconds, with unknown timing explicit for
active runs or unavailable timestamps. Every retry consumes the same budget and prints
`claim stale, head unchanged; retrying (<k>/<max>)`. Receipts persist dispatch
failure or the observed run ID; an unobserved run ID is explicitly `unknown`.
The log prints `seal: <repo>#<n> rerun refused; forced restage requested run=<id>`;
`gate_request.forced_restage` and the Markdown report retain the drain receipt.
Recovery must not close/reopen a PR or push an empty commit.
Dispatch or lookup failures print `gate request failed: <status> <message>` and
remain in the report's `gate_request`; an accepted dispatch whose run is not yet
visible reports that uncertainty explicitly. The delivery stays
`awaiting-sealed-gate` for retry on the next Maint 71 pass. There is no label
wakeup fallback: `sync:delivery-ready` records lifecycle state only. Existing
required-check and review blockers still apply. A failed evaluation created after the current seal
remains blocking. Gate rerun/dispatch alone does not update the branch; forced regeneration changes
the head through Maint 68 and grants no merge authority.

Each canary prints `seal: <repo>#<n> sealed|pending(<reason>)|blocked(<check names>)`.
`canaries: red=` counts only non-seal failures; `drainable` counts proven
seal-only holds without active threads that can progress through settlement
and fresh checks. A new
seal can therefore print `red=0 drainable=1` while promotion remains held.
After fresh checks and exact-head evidence are green, the existing promotion
path runs and the drained summary prints `red=0` and `drainable=0`.
Maint 68 also writes `autofix: false` into every generated PR body. The shared
reusable autofix workflow independently rejects `sync/workflows-*` heads, so an
older consumer caller cannot mutate the transition PR while the updated local
caller is still waiting to land. The body directive protects the agent lane;
the synced caller branch exclusion becomes the durable local guard after the
generated PR lands.

Maint 71 also enforces the seven-minute exact-head post-push window and performs a final
head plus active-review-thread query immediately before each generated merge.
If repository policy disables the first merge method, Maint 71 tries the remaining
GitHub-supported methods in order and repeats that exact-head/review-thread gate before
each fallback. Other merge failures remain terminal and are not retried as policy drift.
Maint 68 records the exact head and its post-publication observation time in the
delivery record. That SHA-bound observation anchors the window; PR body edits,
labels, comments, and review-thread resolution do not restart it, while a
mismatched or missing observation fails back to the conservative PR timestamp.
Workflow-call, manual, and repository-dispatch candidate selectors normalize to
the same gate. The executor requires same-job campaign authorization bound to
every PR number, delivery generation, branch, and head SHA, so scheduled or
malformed paths cannot merge a candidate implicitly.

Campaign hold states have explicit recovery paths. For
`campaign_authorization_required`, rerun the prepare pass for the same immutable
plan and source commit, then authorize the exact prepared heads. A
`campaign_prepared` row is intentionally waiting for that authorization and
must not be merged by an unscoped pass. A `campaign_no_change_verified` row is
already terminal evidence and needs no PR mutation. Promotion-produced
`no-change-delivery` evidence carries an explicit exact-tree validation marker;
Maint 71 rechecks its immutable plan/source binding and recorded default-branch
head, then treats it as terminal without dispatching a redundant Gate for an
unchanged repository. When that recorded head is no longer current, the
evidence may carry over to the live head under one condition. The live head
must strictly descend from the recorded one (compare status `ahead`, merge base
equal to the recorded head). The compare must list fewer than 300 files. No
changed file, including a rename's old name, may be one the exact plan manages:
an entry target, a file under a directory target, a removal, a `requires` path,
or `.gitignore`. That path set is compiled from the plan's own source commit
and must hash to the expected plan id
(`scripts/consumer_sync/campaign_plan_managed_paths.py`). This campaign-wide set conservatively
includes each removal that can apply to any recipient, including paths retained
by a removal exception in a particular repository. Maint 68 reads a consumer
only within that set, so the no-change verdict still holds. The row records
`no_change_carried_from`. Any refusal keeps `target_missing` and names its
`carry_over_refusal`. Before this rule, a consumer whose main moved every few
minutes held every campaign merge (2026-11-11: Orchestrator, two failed passes
while four sync PRs sat CLEAN). Canary no-change evidence retains the live required-check
revalidation that authorized promotion. If a required PR-only context is absent
from the current default commit, Maint 71 can use its actual merged PR's checked
head only after native reads prove the exact merge SHA, same repository/base,
and identical whole Git trees (all bytes and modes). The required checks on that
exact PR head must be green; complete current/default and PR-head check/status
inventories, the merged PR and the live default ref are rechecked. A present
failed, pending or uncertain required context cannot use this fallback. The
result retains the checked head, default head, tree, PR and required contexts as
explicit check provenance; no status is fabricated or branch protection waived.
For `target_missing` with
reason `campaign_pr_and_no_change_evidence_missing`, regenerate the stable
delivery for the same plan; if a partial commit pass already merged it, resume
the prepare pass so Maint 71 rebuilds authorization from trusted closed merged
history. `stranske/Collab-Admin` is excluded from campaign authorization because
it is the generated fleet dashboard/control repository, not a reviewed consumer
delivery target. A narrow operational recovery remains available for an
already-generated administration-surface delivery: manually dispatch
`maint-71-merge-sync-prs.yml` with exactly
`repos=stranske/Collab-Admin` and `active_sync_hash=delivery`. The exception is
accepted only for `workflow_dispatch` with that one normalized repository; it
does not add Collab-Admin to the registry, candidate or campaign evidence, or
scheduled, repository-dispatch, workflow-call, mixed-repository, unscoped, or
other selector runs. Maint 71 still applies the normal exact-head, review,
required-check, seal, and signature gates before any merge.

A plan-bound retry leaves a stable PR carrying a different plan untouched. A
plan ID mismatch establishes lack of ownership, not supersession: Maint 71 reports
`delivery_plan_handoff` with the expected and observed plan IDs and persists a
transient Maint 82 continuation bound to the owning plan, source, scope and head. Stale-PR cleanup is likewise restricted to the selected plan.
This prevents a delayed prior campaign from closing a newer candidate or delivery.

The handoff follows the refresh. When a candidate carries the expected plan but
a different source commit, consistently in its sync metadata and delivery record,
and a successful `Maint 68 canary … source=<that commit>` run on the default
branch produced it for that consumer, Maint 71 reports `delivery_handoff_repin`
(`source-repinned`, owner `maint-82`, next command
`rerun-with-repinned-handoff`) with the refreshed source instead of
`delivery_contract_blocked`. Maint 82 retains that newer record for the PR and
pins the next candidate continuation to the refreshed source, so an accepted
refresh that moved past the handoff is re-bound on the following run rather
than refused until the daily compile re-pins it. An inconsistent candidate, or
one no Maint 68 run produced, stays `delivery_contract_blocked`.

Active non-outdated findings remain visible and pass the shared relevance
contract above; unknown and shared/sync-caused findings block. When a shared source
repair proves a finding obsolete on the current generated head, an authenticated
operator may pass `review_resolution_json` to Maint 71.
Bot authorship and a manifest-synced path alone never authorize Maint 71 to
auto-resolve a finding. A bot finding on generated content stays blocked for
Workflows-source repair, regeneration and originating-reviewer disposition
or the explicitly enabled independent finding-verification fallback below;
sealing or a passing Gate is not evidence of reviewer satisfaction.

Each `workflows-sync-review-resolution/v1` proof names one thread, PR, exact head,
Workflows source-fix SHA, evidence URL, originating reviewer ID, exact in-thread
reviewer acceptance URL, and reason. The originating reviewer's comment must
be on that thread and exact commit and contain
`<!-- sync-review-accepted:<full-head-sha> -->`; Maint 71 verifies the reviewer
identity, comment, and contained source fix before resolving. Proof-bound
resolution may also clear an outdated
thread that branch protection still treats as unresolved; that path does not
waive the relevance contract or GitHub's conversation policy. A source fix
without this exact proof, a later candidate plan, or a
passing Gate never resolves the current PR's review debt.

### Known issue sources and verifier discovery

An explicitly declared non-issue source (marker, source block, checked source
choice, or recognized source label) takes precedence over coordination relations
and incidental title references in both body synchronization and verifier source
resolution. Those relations must not import an unrelated campaign contract.
Explicit closing keywords or `meta:issue` can still select an issue contract;
inferred non-issue provenance alone does not suppress a genuine issue source.

An issue-backed PR may use a non-closing relationship such as `Related to #123`
or a source marker. The verifier retrieves the known same-repository source issue
identified by `resolvePrSourceContext`, even when GitHub's
`closingIssuesReferences` is empty. A successfully retrieved source contract is
included in the acceptance plan and issue-number outputs, without converting the
relationship into a closing keyword. Already retrieved closing issues are
deduplicated; an unrelated closing issue cannot substitute for the known source.
An explicit closing title such as `Fixes #123` retains closing provenance when
body sync generates its issue preamble, including after an earlier same-issue
relation preamble. Incidental title mentions remain non-closing. Multiple closing
title targets are ambiguous. An unambiguous closing title takes precedence over
incidental non-closing body mentions, even when they name other issues; genuinely
conflicting closing targets across title and body are ambiguous. Explicit
`meta:issue` source metadata pins synchronized body text, including incidental
closing references copied from the source issue. A different explicit closing
target in the PR title conflicts with that metadata: the resolver selects neither
issue and verifier acceptance discovery remains required and unavailable. Matching
title/metadata targets and titles without closing intent retain the metadata
binding. Negated title phrases such as `Does not fix #123` do not express closing
intent or create a conflict; negation cannot suppress a later affirmative
directive or cross a line boundary. For a mention/title-derived PR without explicit closing intent in its
title, one generated
`meta:related-issue` binding precedes incidental synchronized body references,
including closing keywords embedded in that issue text. Duplicate identical
markers are idempotent; distinct related markers remain ambiguous. The binding
retains mention provenance and does not manufacture a closing relationship.
Explicit closing-title/body conflicts still fail closed.
Repeated source/template body syncs preserve
this distinction.

This extra lookup does not conceal unavailable or truncated closing discovery.
A failed or malformed source lookup (including a pull-request response or a
different issue number) keeps required discovery unavailable. Incomplete discovery
continues to withhold PASS. Source and consumer-template builders share the same
retrieval behavior and regression controls.

### Independent automated finding-verification fallback

After one targeted reassessment completes without explicit finding disposition,
do not turn repeated generic reviews into a two-hour wait loop. An authorized
source owner may obtain a separate, read-only finding assessment through the
shared model-allocation ledger and publish its completed result on the delivery
record's durable Workflows issue. This is an owner attestation of an independent
assessment, not an originating-bot response; its authority comes from the explicit
fallback policy. A human reply in a consumer review thread is not required.

The owner must read the actual assessor result, confirm complete current-head
evidence and finding-specific PASS, retain the receipt/result and their SHA-256,
and preserve regression command results plus deliberate pre-fix failure proof.
UNKNOWN, interrupted, partial, generic clean reviews, source-wide CI alone,
or an assessment of a different head may never be published as acceptance.
Publish one result per finding with a single hidden
`maint71-finding-verification:v1` JSON marker whose schema is
`workflows-sync-finding-verification/v1`. It binds repository, numeric PR,
head, thread, original finding-body SHA-256, plan, generation, delivery source,
contained source fix, merged source evidence URL and originating reviewer.
It records `verdict=PASS`, `status=completed`, `coverage=complete`,
`verifier_profile`, `assessment_id`, `result_sha256`, `completed_at`,
a substantive rationale, the existing targeted request URL and originating
completion URL, and nonempty `validation` entries containing command,
`exit_code=0` and `negative_control=failed-before-fix`.

For a finding fixed by an already merged receiver PR, provide `receiver_fix`
in both the resolution proof and its independent result. It contains the
receiver's `repository`, numeric `pr`, target `base_ref`, and full `merge_sha`.
Use the canonical receiver PR URL for `evidence_url` and omit `source_fix_sha`
from both records. The result still binds the original Workflows delivery
source, plan and generation. Maint 71 reads the fix in the selected receiver
and requires the same repository on both PR sides, the same target branch as
the generated PR, and the merged commit in the exact generated head's ancestry.
It rechecks the receiver PR and assessment immediately before resolution.

An authenticated Codex stock receipt in the original outdated thread can prove
targeted review completion for this independent assessment. Maint 71 checks the
configured bot account ID, the original finding and sole bound owner request,
native reply relationships, and the exact commits of both enclosing PR reviews.
GitHub must also resolve the receipt's reviewed-commit reference to the same
full head. The inline commit remains the older diff anchor. Finding acceptance
still requires the separate trusted assessment, complete inventory and
unchanged-head checks. After the additional native lookups, Maint 71 refreshes
both reviewer inventories and rejects changed thread or delivery evidence. GitHub
does not provide a transaction between the final read and thread resolution.

When the originating reviewer is out of capacity (Copilot most months), its
finding must not latch. If the targeted reassessment request has stood for
`finding_verification_fallback.unanswered_reassessment_minutes` (policy) and
the originating reviewer has supplied no disposition or substantive feedback in
that thread since the request, the result may record `reviewer_unanswered=true` with
`originating_completion_url=null`; Maint 71 then accepts it without an
originating completion. The configured marked Codex stock receipt counts as
generic review activity. A reviewer answer in the thread after the request
refuses this path (`originating_reviewer_answered`), and an earlier assessment
refuses it (`reassessment_window_open`). The other binding, validation,
freshness and re-read checks still apply.

The window counts from the FIRST trusted reassessment request in that thread for
the same repository, PR, thread and originating reviewer, on any head. A canary
whose base moves is refreshed every hour or two, and a window measured from the
current head's request could never elapse (trip-planner#1957, 2026-11-06). The
current head still needs its own bound request, and the assessment itself stays
exact-head. Substantive feedback after that first request refuses the path.

**Automatic producer (Maint 90).** Until 2026-11-27 nothing produced these
results, so every unanswered finding waited for a person: four sync PRs in
November (trip-planner#1957, Portable-Alpha-Extension-Model#2454 and #2536,
Trend_Model_Project#6250) held the fleet for 8 hours to 7 days and all were
cleared by hand. `maint-90-sync-finding-assessment.yml` now runs twice an hour.
It selects unresolved threads whose first targeted request is older than the
window, with a bound request on the current head and no substantive reviewer
reply. It runs an independent `codex-6.1-sol-medium` assessment in a read-only
sandbox. Then, in a job with no secrets, it runs the named test with the fix
and with the fix's code reverted, reading per-test JUnit results from both. The
fixed run must pass cleanly; the reverted run must exit 1 with no collection or
setup errors, and a test that passed with the fix must fail without it. The
named test files are restored from the fixed tree after the revert, so a fix
that adds its own test still runs it. When later commits edited the fix's files
and `git revert` conflicts, the runner instead puts every file the fix changed,
except the named tests, back to its content at the fix's parent
(`without_fix.method: restore-fix-parent`). That also drops later edits to those
files, so a third tree, run by its own user, holds the same files at the fix
commit itself (`fix_point`): the two differ by exactly the fix, and the test must
pass there and fail at the parent (otherwise `negative_control_not_isolated`).
Python trees install the first
`test`, `tests` or `dev` extra their `pyproject.toml` declares (`-e ".[dev]"`
for Workflows, as its own CI does). The runner prepares both trees with
trusted git before any code under test runs; each tree is installed and tested
by its own unprivileged user, whose processes are killed before its report is
read, so neither run can reach the other, the trees' preparation or the
evidence file. `npm test --` commands give no per-test results and are handed
to the owner. Commands are
limited to `python -m pytest`, `pytest`, `node --test` and `npm test --` and run
without a shell. A PASS is checked against the production validators, published
on the durable issue and dispatched to Maint 71 with the resolution proof.
Maint 71 still performs every check above and remains the only resolver.
A FAIL, a broken negative control, unverifiable fix provenance or a rejected
proof becomes one `maint71-finding-assessment-attempt:v1` hand-off comment for
that finding and head; a new head gets a new assessment. Each attempt records
the `harness` version (`ASSESSMENT_HARNESS` in `maint71_finding_assessment.js`);
only an attempt by the current harness ends retries, so a harness repair
assesses each handed-off finding once more (a verification posted before that
older hand-off is not re-dispatched; the new assessment publishes its own).
Harness 4 compares tests by their file's path inside the tree. Node 24.12 and later
write the absolute path in the JUnit report, and the trees are different directories,
so no `node --test` command could give a negative control before.
Harness 3 asks the assessment for a test that the fix commit alone makes pass
(the bracket the runner applies when the revert conflicts; named test files stay
at head). The assessment's sandbox is read-only, so it checks this by reading
`git diff <fix> HEAD -- <path>` for the fix's files, not by running the test. The
named test files are matched in git's spelling (`./tests/x.py` is
`tests/x.py`), so the fallback never stages them back to the fix commit. A published
verification is re-dispatched while Maint 71 is busy and handed off after two
Maint 71 runs evaluated its proof and left the thread open. Each dispatch
leaves a `maint90-maint71-dispatch:v1` receipt naming its run. Maint 71 writes
a `maint71-proof-receipt:v1` comment on the same durable issue for each Maint 90
proof it evaluated on the PR (`resolved`, or `rejected` with its own reason),
from the resolution step when that ran and otherwise from the merge step. Only
runs with such a receipt spend the budget, so a run that never reached the PR
(refresh failure, review window, cancelled, unrelated) is not an attempt, and
the hand-off quotes Maint 71's rejection reasons. After four dispatch receipts
without enough proof receipts, the finding is handed off as
`maint71_runs_unconfirmed`. The Codex connector rotates
the cheer after its stock summary, so the known cheers are listed in
`inline_targeted_stock_completion.summary_variants`. It also has more than one
ending below the reviewed commit; `details` holds the first and
`details_variants` each further one, line by line. A receipt-shaped reply with
an unlisted cheer or ending still counts as an answer, and Maint 90 reports it
as `unknown_stock_summary` so the lists can be extended. Maint 90 prints
`findings held N, drainable now M` on every run.

Pass the normal resolution proof with
`acceptance_mode=independent-verification` and
`reviewer_acceptance_url=<durable-issue>#issuecomment-<id>`. Maint 71 fetches
that actual comment; it checks the configured trusted publisher and verifier
profile, exact complete binding, request and same-head originating completion,
chronological order and a 24-hour freshness limit. Both review-thread connections
and each thread's comments are cursor-paginated to completion. Stock top-level
completion comments are collected through the paginated issue-comment API; their
short reviewed-commit references must resolve through GitHub to the exact full
head, rather than merely matching its prefix. Missing, duplicate, forged,
stale, incomplete or non-PASS results fail closed. New originating feedback after
the assessment invalidates it. Immediately before resolution Maint 71 re-reads
the PR head, lease, source/plan and complete thread inventory, fetches the current
attestation again (including publisher withdrawal or deletion), and validates again.
Only Maint 71 resolves generated threads. Successful resolution still cannot
waive exact-head checks, the seven-minute review floor, canary staging, sealing,
promotion or full-fleet/Health 83 evidence.

The immediately-pre-resolution record guard is lane-aware: Maint 52 dev-tool
records need not invent a workflow-delivery head-observation pair. Their fresh
REST and GraphQL PR heads must still equal the selected full head, their current
branch names must be unchanged (including every review-pagination snapshot),
and the entire parsed delivery record (including
desired tree, repository, durable issue, source, plan, generation and lease)
must remain identical across both reads with a live lease. A present observed
head must agree even for dev-tool deliveries. Stable workflow deliveries still
require that observation; unknown branches, changed bindings, incomplete review
evidence and changed/withdrawn attestation are not recoverable through this
exception. This is a record-schema distinction, never a merge or review waiver.

The operator continues through those owning stages in the same run when evidence
becomes ready; the recurring two-hour schedule is recovery, not the normal
continuation mechanism. A failed assessment causes a concrete repair or explicit
UNKNOWN checkpoint, never a fabricated acceptance or another generic review loop.

Verifier file summaries retain human-readable add/delete labels and an exact JSON
destination in a `verifier-file-path:v1` marker. Coverage consumes that destination,
so literal filenames ending in ` (added)` or ` (deleted)` and containing ` -> `
cannot be mistaken for generated status or rename metadata. Display labels escape
line breaks, marker metadata escapes HTML delimiters and Unicode line separators,
and the final JSON-string marker is authoritative. Malformed marker metadata makes
coverage UNKNOWN and withholds PASS, never silently removing a file. Legacy summaries retain
their existing parser for compatibility; generated contexts always emit the marker.

Patch normalization removes only Git's terminal LF, never content carriage
returns or filename-significant spaces in final rename/copy metadata. Summary parsing,
formatted diff text and changed-code inventory share these canonical bytes and
character offsets; whitespace-only input remains unavailable. Real-Git rename
regressions cover trailing spaces, with/without a final newline, and exact
included/truncated inventory boundaries. Each public path normalizes the original
patch exactly once, including binary patches with two terminal LFs; binary code
remains unavailable even when its character inventory is exact.

Verifier acceptance classification distinguishes product output and product fields from
review deliverables: a command that must output a transcript, response evidence links or
records, and endpoint/service/CLI/renderer PR-comment fields do not require reviewing-PR
evidence. Reports and exports use the same product-operation vocabulary. A separate
required delivery clause remains authoritative.
Explicit `comment on/in the PR` destinations normalize to the PR-comment channel;
evidence required `as an artifact` keeps the artifact channel, using the shared
mandatory auxiliary vocabulary (`must`, `shall`, `need to`, `required to`, `have to`)
for passive upload destinations. Ordinary, perfect, and progressive passive
aspects use the same prefix in positive obligations and prohibitions, so adding
`have been` cannot restore a negated obligation. Present evidence in
another channel cannot satisfy either requirement, and optional/negated forms
retain their existing exemption.
Product fields also preserve reversed noun order (`links to evidence`, `records of
evidence`): the exemption applies only to the immediate object of the response
operation, never a later reviewer linking/recording predicate. Mixed-order and
comma-separated field lists use one bounded object classifier; reports and exports
share the same subject vocabulary during clause coalescing and classification.
Bare `records`/`links` are nouns only at a field-list boundary, not before a finite
evidence-recording or linking destination.
Comment operations are classified by their subject head: an API reviewer or reviewer of an endpoint remains
a review actor, while an endpoint used by reviewers remains a product actor. Actor
classification alone cannot exempt real comment delivery: posting, adding or leaving
comments by a service, endpoint, CLI or renderer retains the evidence floor unless
the object is a product field/destination or nested user capability. Each comment
uses its own destination; a later response field cannot exempt an earlier delivery.
Coordinated or temporal clauses with their own review actor and delivery predicate
cannot inherit an earlier product capability exemption.
After a complete comment object, only recognized shared infinitive coordination
retains that exemption; unknown attachments fail closed rather than relying on a
connector whitelist. Negative `can't`/`cannot` forms do not require a delivery.
Capability exemption validates every link: the initial supported actor-to-base-verb
infinitive and subsequent optional-comma `and`/`or` base verbs, `to` base verbs, or
supported actor-to-base-verb infinitives. Supported actors are users, clients,
reviewers, maintainers, authors and operators, optionally determined and API/UI
qualified. Arbitrary modifiers or finite predicates are not accepted as actors.
An unknown link declines exemption immediately and no later recognized link can
restore it. Clause splitting preserves bare shared verbs only after positive chain
recognition; semicolon-separated deliveries stay independent. Negated outer
allow/enable/support capability is operation-local and cannot erase another delivery.
Qualified
product subjects have no arbitrary word-count ceiling. An embedded product description
cannot veto an independently mandatory comment; unresolved subject attachment retains
the evidence floor. Initial human subject heads remain authoritative across unlisted
modifiers, and negative contractions are normalized before obligation classification.
Fronted adjunct extraction is a partial recognizer: the entire discarded span must
match a supported complete construction before choosing the governing subject.
Unsupported or ambiguous introductions retain the evidence floor and cannot fall
through to a last-product-noun exemption, including unlisted human subject roles.
Reviewer modal verify/check/assert predicates use their nested operation's subject
with or without an explicit `that`/`whether`; infinitive check qualifiers cannot
replace the reviewer actor, and a nested human delivery still requires comments.
Negated delivery never removes a separate mandatory clause. Diff hunk contents cannot
replace path metadata. Instructions to add
or leave a PR comment, including passive command-output requirements in that comment,
require comment evidence and cannot pass when it is absent or unavailable. Git diff
parse failures use a non-filename state; every valid filename, including
`__invalid_git_path__`, remains eligible for complete coverage.

When verifier runs collect acceptance evidence, empty or whitespace-only review bodies
must not count as PR-comment evidence. Single-provider non-PASS text/file output
must carry the post-processed `Verdict: CONCERNS` or `Verdict: FAIL` line so the
downstream artifact parser retains a terminal outcome rather than a partial run.
Overall retrieval availability includes the independently bounded PR body,
comments and artifacts. A present body can supply generic retrieval availability
when other channels are completely inspected and absent, not unavailable.
Availability alone does not identify or satisfy the required evidence. Complete, provenance-validated
explicit workflow-run references in typed evidence inputs or locally labelled
evidence/validation/artifact/test-result lines define the artifact retrieval set when both
reference-bearing body and comment channels were fully inspected. Unrelated
associated head/merge jobs and incidental status URLs cannot exhaust that set's
run budget. Select the deduplicated union of typed and positively labelled explicit IDs
before budget accounting and provenance validation. Prose labels bind within
period/semicolon/contrastive-but clauses: `not evidence` and `no validation` do not
select diagnostic links as current proof. Negation extends through compound labels
and diagnostic continuations; only a fresh affirmative label such as `but Evidence:`
reopens that scope. Earlier genuine positive proof is retained. An independent positive declaration
remains selected, and original comment bytes remain fully captured. Without a
complete positive set, existing incidental/associated discovery still applies. Without complete
explicit references, bounded associated-run discovery remains fail-closed.
Incidental body/comment URLs, including status-table `View run` links, do not
select an exclusive evidence set: when no explicit set exists, continue exact-head associated-run discovery
so an unrelated no-artifact status job cannot hide the actual validation artifact.
Production PR and linked-issue bodies are reference-bearing prose, not typed
evidence inputs. Keep them in their own source channels; a duplicate body passed
through the legacy evidence input must not promote incidental URLs to explicit
scope. Labelled evidence in those sources still participates in scope selection.
Generated status rows ending in a result column and `View run` link are excluded before
keyword labelling, even when the workflow name contains `Validation` or
`Artifact` or includes unescaped pipe separators. When no explicit set exists, their URLs receive provenance inspection
and do not suppress associated-run discovery. With an explicit set, incidental
URLs are outside the selected scope. A completely inspected explicit set with
zero artifacts remains absent; do not search unrelated runs for substitute proof.
Wrong-head selected references, excess selected runs, incomplete reference-bearing
sources, partial artifact pages, expired
archives and truncated contents still make artifacts unavailable; scope selection
does not prove that any particular acceptance criterion was satisfied.
Any unavailable eligible channel keeps destination-free aggregate retrieval
unavailable, even if another channel is present: availability alone does not
identify the required evidence, and a requirement-only body cannot mask an
uninspected comment/artifact channel. Channel-specific obligations still use
their own statuses without an unrelated-channel veto. Acceptance-list splitting accepts
`-`, `*`, `+`, and numbered `1.` / `1)` markers, including checkboxes, so an
optional item cannot swallow the next independent required item.
This availability record is not proof of criterion
satisfaction. Channel-specific comment/artifact requirements still use their
own retrieval statuses and cannot be satisfied by body presence.
PR-body evidence has its own builder-owned `PR body` retrieval channel. An
affirmative body-delivery obligation is required, not merely a mention of the
body. Negative obligations and product UI body-editor output do not create a
review-evidence requirement; equivalent passive/existential obligations do,
and a later independent reviewer delivery retains its own destination floor.
Body obligations are classified as bounded occurrences, sharing polarity and
aspect handling across active, passive, existential, body-subject and adjectival
forms. They share bounded evidence-object modifiers with delivery aliases.
Qualified objects such
as `validation evidence`, `test transcript` and `validation command output`
retain the explicit body destination: present comments or artifacts cannot
satisfy a missing required body. Optional/prohibited deliveries and recognized
product UI body-editor capabilities retain their existing exemptions.
Each recognized occurrence contributes its own required destinations and
consumes only its matched span; residual clauses still undergo ordinary evidence
classification. Product-editor output is exempt only for a recognized product
actor and the immediate body-editor destination. Actual delivery into the PR body,
human actors, negative merge prerequisites and independent comment/artifact
obligations retain their evidence floors. Unrecognized wording is not exempted.
The product-editor exemption applies only to that destination, not coordinated
actual PR comments or workflow artifacts; both destination orders are retained.
Recognized comma/and/or lists keep the shared delivery predicate across all
listed destinations before clause splitting. Bare body mentions such as summary
or formatting requirements do not become review-evidence obligations.
Repeated destination prepositions retain the same list binding. Explicit exclusion
verbs are prohibitions (their negated forms preserve the positive floor), and
nested allow/enable/support product capabilities recognize show/contain consistently.
An optional artifact suffix does not erase a recognized mandatory body obligation.
A fully retrieved bounded body is fenced as untrusted material, an empty body is absent,
and missing/invalid/oversized bodies are unavailable. Body presence cannot satisfy
a required PR comment or artifact. Generic comment/artifact retrieval status does
not veto a complete specifically required body; `VERIFIER_EVIDENCE_BODY_CHARS`
bounds this channel without broadening the other evidence caps. Existential
requirements such as `There must be a PR comment` retain the comment floor.
Application recording/capture/attachment/generation into database or audit-log
storage is product behavior; separate reviewer deliveries remain mandatory.
Product `links to the evidence` noun fields stay product fields.
Body requirements emitted by `docs_drift_fix_agent.py` retain their producer
wording: `record the before/after evidence in the pull request body` is a body
delivery obligation. Determiners and the before/after modifier are independent;
integration tests call that producer and verify present/absent/unavailable body
floors with other evidence channels absent, instead of testing a simplified phrase.
The same modifier grammar preserves `no before/after evidence` prohibitions;
separate reviewer-comment deliveries remain required.
Paste/write delivery verbs are canonicalized once before obligation, negation,
destination and product-boundary classification, so those grammar surfaces cannot
silently recognize different aliases. Product-provided command output and bounded
supporting/execution/validation evidence-link modifiers remain product behavior.
Preposed destinations such as `Evidence in the PR body is required` consume the
whole predicate; they do not leave a second generic comment/artifact requirement.
Negated optionality (`not`, `never`, or `no longer optional`) is mandatory, not
prohibited. Canonical record/write/paste output to explicit product recipients
(clients, users or consumers) remains product behavior; PR destinations and
independent reviewer deliveries do not inherit that exemption.
An explicit mandatory PR-comment destination also takes precedence in reverse
word order (`Command output must be provided in a PR comment by the service`);
the later product actor cannot erase that required evidence channel.
Product-operation shortcuts cannot erase an immediate positive artifact or
generic-evidence delivery into PR content. Destination binding excludes later
prohibited pronoun clauses; product-only UI artifact display remains exempt.
Non-modal prohibitions (`Evidence is not written`, `Never write evidence`) retain
their polarity after alias normalization. Reverse product-output matching binds
record/write/paste to the recipient after the verb, not a second object noun.
Body delivery uses the same response-operation vocabulary as product delivery:
return/display/emit/render/expose evidence in the PR body is a body obligation.
Forward and reverse product delivery share recipient grammar, including determined
recipients such as `the clients`, `its users`, and `all its consumers`; an
independent reviewer-comment obligation remains required.
Passive PR deliveries share the mandatory auxiliary and passive-prefix grammar,
including `needs to be`, `has to be`, and `is required to be`; a later product
actor cannot erase those review obligations.
Alias normalization is limited to evidence-object or destination-bearing delivery
uses, preserving command names such as `write` and `paste`. Immediate workflow-
artifact delivery shares explicit review-destination binding with PR delivery;
product-only rendering of an artifact is not itself a delivery requirement.
Quoted literals and qualified command-name spans are preserved before alias
normalization. Product recipients and explicit review destinations share a bounded
destination-list grammar across body recognition and product exemptions. A
recipient does not erase coordinated PR/body/comment/workflow-artifact delivery;
independent or negated predicates are not absorbed into that list. Product body
editors remain product surfaces while coordinated artifact/comment deliveries
retain their own channels.
Shared destination spans survive clause splitting unless a destination starts a
new independent predicate (for example, `the PR body must describe the change`).
Participial modifiers such as `written evidence` under a product display verb do
not become an independent record operation. The outer requirement gate shares
passive obligation auxiliaries with destination recognition; negated `does not
have to be` clauses remain non-obligations. CI, GitHub Actions and workflow
artifact destinations use the same recognition and channel vocabulary.
Named workflow/CI/GitHub Actions artifacts directly provided as delivery objects
remain review artifacts even when the actor is a product service. Past-participle
aliases canonicalize only after a governing obligation or passive auxiliary, not
by enumerating all possible verbs before adjectival `written`/`pasted` evidence.
Explicit evidence-object-to-comment bindings commit the comment channel for the
shared response operations; bare product-comment storage remains exempt. Modal
`must not be optional` uses the same mandatory-auxiliary grammar as preposed body
requirements. Destination-bound object modifiers are bounded tokens that exclude
new predicates and conjunctions, not an independently growing adjective list.
Perfect/modal passive prohibitions retain polarity after alias normalization,
including intervening adverbs admitted by the alias grammar.
Active perfect delivery negation (`has/have/had not`, contracted forms and
`will not have`) uses shared delivery operations/adverbs across body, comments
and artifacts, including intervening `yet`. Product-storage objects reuse the
same bounded evidence modifiers as delivery objects rather than bare nouns only.
Negated active-perfect operations are removed before body occurrences are classified. Independent required
delivery clauses remain affirmative; negative merge gates still retain their
existing required-evidence contract.
Product storage also retains straight/curly contracted future-perfect auxiliaries
(`won't have` / `won’t have`), including those shared adverbs, without erasing
an independent reviewer delivery clause.
An `and`-coordinated bare evidence object with a bounded review destination
inherits the previous delivery predicate (including negation); independent
finite predicates and semicolon-separated clauses do not inherit it.
Alias destination normalization accepts the same `both` prefix as coordinated
destination recognition. Optional delivery modals (`may`, `can`, `could`,
`would`, `should`) share one vocabulary across body, residual, product and
coordinated-storage classification and do not become hard evidence obligations
after alias normalization. Straight and curly `couldn't`/`wouldn't` contractions
normalize before classification just like the other supported auxiliaries;
independent required clauses retain their own channels.
Negated optional modals use that same optional-delivery grammar. Hyphenated
evidence-object qualifiers such as `optional-case` do not make their governing
delivery optional. Product storage and client delivery bind the bounded actor,
perfect/progressive/passive aspect, evidence object and destination together;
passive forms require the explicit product actor. A coordinated second review
destination retains its shared governing verb rather than being consumed with
the product destination. Independent reviewer clauses remain required.
The fallback storage path applies the same coordination guard. Product database
storage followed by a shared review destination retains the governing predicate
before body/comment/artifact classification, with an explicit or inherited
destination preposition. Passive put/place aliases normalize only through their
bounded explicit-actor storage/client destination, rather than requiring a
following evidence object that is already the passive subject.
Finite passive auxiliaries (`is`, `are`, `was`, `were`) share the same alias
normalization and bounded adverb/polarity vocabulary. Negated finite progressive
and passive delivery is removed before both body and residual channel
classification; an independent affirmative reviewer clause retains its channel.
Straight and curly contracted finite auxiliaries retain passive alias identity
before clause-level contraction normalization.
Non-clausal subject parentheticals of up to twelve words retain the actor
before active-past alias classification. Governing auxiliaries, explicit
obligation/polarity terms, merge-gate conditions, actual evidence-delivery
predicates, and review destinations prevent stripping a parenthetical that
could contain a separate requirement. Evidence nouns in non-clausal validation
qualifiers retain the outer actor; complete-word matching bounds the scan
without repeatedly partitioning a rejected word into smaller matches.
Review-related nouns inside validation qualifiers do not erase the outer
actor. A comma-led shared destination is protected at the start of an aside
(including its conjunction), while actual evidence-delivery predicates and
governing terms remain protected throughout its bounded word sequence.
An explicit new governor after an elided-subject coordination starts an
independent delivery predicate. The shared finite auxiliary vocabulary bounds
that reset before optionality/polarity classification; a broad body match
cannot hide it, and shared noun-only object inheritance cannot prepend a
previous predicate to it. Bare product-field nouns such as `records` do not
become independent predicates through this governor-only boundary.
Named actors after a conjunction use the same complete governor, aspect and
operation grammar as elided actors. The boundary and broad-destination span
guards must agree: an optional reviewer delivery cannot absorb a separate
maintainer's mandatory, perfect or progressive delivery. Regression controls
cover qualified actors, all three destination channels and genuine prohibitions.
Sentence-ending period, exclamation and question marks share that boundary.
Bare active-past delivery predicates also reset the actor rather than inheriting
a preceding optional modal. The shared operation grammar retains `prove`;
`supply`, `supplies`, `supplied` and `supplying` normalize to the same
record grammar in active/passive, polarity and product-recipient paths.
The bare active-past branch requires a recognized qualified actor and shares
the bounded adverb grammar. Participial evidence modifiers such as
`previously published evidence` do not introduce an independent actor.
Supply aliases require a verbal governor, qualified actor or list-normalized
imperative; object nouns such as `power supply evidence` are not deliveries.
The actor alternative starts at the clause subject and permits only bounded
role qualifiers (assigned, responsible, authorized, experienced, designated,
senior, lead, primary, current, CI or API), not an arbitrary preceding predicate.
Thus `the reviewer checks the service supply evidence` cannot turn an object
compound into an independent service delivery.
The same bounded subject guard applies to active-past placed/submitted/delivered/
supplied aliases. Independent finite-present delivery predicates share that actor
and operation grammar across conjunctions and sentence endings; they cannot inherit
a preceding actor's optional modal.
Base supply/supplies after bare has/have/had possession is not a verbal alias;
progressive supplying retains be-family governors, while supplied retains perfect
governors. Bounded optional inspect/review/check-whether clauses about product
possession of supply evidence are nongating across review destinations and checklist
markers, including shared bounded adverbs before and after has/have/had;
bounded possession modifiers also retain not/never/no-longer polarity there;
independently required reviewer deliveries remain authoritative.
Elided active-perfect review deliveries admit the shared bounded adverbs before
and after have, retaining the same actor/governor inheritance as passive actions.
Active-past and finite-present aliases share the qualified actor vocabulary:
assigned/responsible/authorized/experienced/designated/senior/lead/primary/current,
CI/API, and release/security/compliance/quality/platform/infrastructure/deployment/
operations/finance/data/privacy/audit/risk/project/independent. Up to three such
modifiers may qualify the existing role heads; this is finite compound-role support,
not arbitrary English parsing. Full-prefix subject matching rejects inspection
predicates such as audits/observes/tests before object service/API actors.
Delivery prohibitions reuse the shared governor and operation vocabulary,
including do/does/did and prove, with not/never/no-longer polarity. A required
delivery in another independent clause remains authoritative. Supply alias
classification inspects contracted negative governors before clause expansion;
bare never/no-longer delivery predicates remain negative in either clause order.
Contrastive not-only/not-merely/not-just deliveries are additive, not prohibitions,
using the same bounded delivery operation/aspect grammar and preserving quoted
literal bytes. A negative
governor cannot be discarded by matching an embedded need-to/has-to substring.
These guards share the passive aspect vocabulary, including residual been/being
after a finite has/had/is governor and the same governed aspect in immediate
review-destination recognition. A short negative requirement match consumes
its complete optional passive or active-perfect action instead of leaving
to-be-recorded or to-have-supplied text behind as a new delivery. Body predicates,
negative action removal, and elided-passive inheritance share the complete
negative requirement governor vocabulary. A coordinated elided passive
review delivery inherits only the preceding evidence object and governor;
optional/negative governors remain optional/negative, and a new actor or product
storage predicate cannot supply that inheritance.
An explicit contrastive but boundary retains the inherited modality but does not
copy its negation to the contrasting delivery; and/or retain the negative governor.
Checklist syntax cannot reclassify object nouns left by a recognized negative
delivery as mandatory evidence. Explicit independent positive predicates and
required body records remain authoritative, including their real evidence floor.
An immediate single-line checklist continuation retains its delivery context;
a blank paragraph ends that context. Bare allowed/permitted evidence-presence
clauses remain nongating. Optional or negative presence alternatives also retain
their governor when `either` precedes the destination preposition, including
PR description components and independently required deliveries.
Checklist shorthand uses the same `-`, `*`, `+`, and numbered `1.` / `1)`
markers as criterion parsing. A terminal component noun after body/description
is product-owned only when its governing subject and operation establish that
ownership; an unlisted UI noun is not automatically an evidence destination.
Human deliveries, prepositional continuations, and independent positive clauses
remain authoritative.
When a product-owned body component is followed by coordinated destinations,
the shared governor remains authoritative: optional UI behavior cannot create a
mandatory comment/artifact obligation. Structural component nouns consume the
same coordinated destination grammar as named components; a separate mandatory
reviewer delivery remains required.
Active-perfect elided deliveries retain their bounded actor and complete governor,
including optional/negative and contrastive paths, through the same splitting and
inheritance predicate as passive delivery. Their explicit evidence objects are
not mistaken for passive subjects or ungoverned checklist deliverables.
Comment presence/containment predicates share the complete mandatory auxiliary
grammar, including `has/have to`, with existing polarity controls.
Do-supported product storage (`do`, `does`, `did`) shares the finite auxiliary
grammar and does not create a review obligation. Comma-separated and conjunctive
shared storage/review destinations reuse the delivery-list separator grammar,
including inherited prepositions and channel-symmetric active/passive forms.
The shared literal grammar recognizes
single-quote delimiters only outside words, retains apostrophes inside quoted
contractions, and cannot swallow an independent mandatory delivery between two
ordinary contractions. Parser examples and quoted inputs remain protected.
Repeated active internal-storage predicates inherit their explicit product actor
and complete governing modality/aspect/polarity before clause splitting. The
bounded normalizer preserves each evidence object and its shared review
destinations; an explicit new governor or independent reviewer clause ends
inheritance. It protects parser examples and literals rather than deleting
unrecognized text. Internal `and`/`or` storage chains are supported; alternative
review-destination semantics and nested/passive coordination are not inferred.
An explicit new mandatory governor also ends optionality after a single storage
predicate, without requiring an intervening inherited storage member.
Definite-future `will` uses that same reset; active-past reviewer subjects retain
up to three shared delivery adverbs before alias classification.
Single explicit-actor passive storage/client clauses retain shared review
destinations, including inherited prepositions. The reverse product shortcut
cannot consume a predicate with a following review destination; passive-perfect
body classification retains the shared aspect and polarity grammar.
Regression controls independently cover negation, optional versus mandatory
delivery, three storage predicates, governor resets, and all review channels.
Explicit passive delivery agents are normalized before both destination and
alternative classification. The same finite actor, operation, aspect, polarity,
and destination grammar stops at unquoted list-item and paragraph boundaries.
Soft wraps within one criterion and quoted multiline examples remain intact;
criterion splitting protects complete quoted literals before recognizing list
items or blank paragraphs. Embedded apparent duties cannot create an evidence
requirement, while independent delivery clauses outside the literal still apply.
bare list markers are not evidence-object adjectives. An adjective such as
`optional` inside an explicitly mandatory delivery object does not change its
governor, while optional modals and post-object availability conditions remain
authoritative. The component start and terminal guards share the full
destination-preposition vocabulary, so `via automation` is a qualifier of a
bare review destination, not a component name. A real named product component
can terminate before the same qualifier without inventing a review obligation.
The component start and terminal guards also share the finite content-predicate
vocabulary: containing, including, showing, displaying, summarizing, presenting,
listing and describing. Such a predicate qualifies the destination's content,
not its component name. Bare mandatory destinations retain their evidence duty;
a real named component before the predicate remains product functionality.
Polarity, passive agents and independent artifact duties retain their own scope.
Both classifiers normalize the same bounded, literal-safe content-object spans
before proof-alias and alternative expansion, so a qualifier cannot invent an
additional overall obligation or hide a following destination alternative.
Conditional and relative boundaries remain outside the content-object span.
Content-object adjectives reuse the shared negative-modality grammar: `not
expected`, `not supposed`, and `no longer required` describe that object, not
the mandatory delivery governor. Passive agents after such content do not
create an additional overall evidence obligation. Literal, conditional, and
independently governed delivery boundaries remain authoritative.
The same finite actor, operation, aspect, polarity,
and destination grammar applies whether `by the reviewer` or `by the UI` occurs
before or after the destination. Agent text cannot become a component name or
detach a bare sibling review obligation. A bare explicit `in a PR comment`
delivery remains review evidence even for a product linking operation; a named
PR-comment settings panel remains product functionality. Regression cases cover
ordinary, perfect, and progressive passive forms and the actual evidence floors.
The explicit delivery guard requires a named evidence object after the operation:
product functionality that merely links to PR comments remains nongating.
Shared delivery operations include their ordinary progressive inflections,
including dropped-e forms such as generating, providing and storing. Perfect
aspect `have` is not a second product operation; possession of an evidence
object remains distinct. An explicit body/description relative predicate with
its own governor is classified independently of an enclosing optional or
prohibited delivery, retaining its own polarity rather than inheriting the
parent's. Product alternatives, bare sibling duties and independent artifacts
are validated across ordinary, perfect, progressive and passive forms.
The supported irregular `leave`/`left` operation shares those same guards.
Active-perfect coordinated deliveries reuse the same supported participle guard,
including irregular `left`, when inheriting a bounded actor and governor. A
repeated operation does not reset product ownership: coordinated body/comment
components retain their product actor and polarity, while bare review siblings
and independently governed artifact duties remain distinct. Alternative review
deliveries are not converted into conjunctive obligations by that inheritance.
This bounded restoration also retains qualified product actors, repeated
perfect/progressive aspects, and repeated capability predicates with qualified
recipients. An explicit repeated aspect replaces only the inherited aspect,
never its actor, modality, or negation. Tests reuse one coverage-fixture module
and exercise the actual floor; caching does not remove destination assertions.
Storage, qualified product recipients and named components use that same product
actor grammar. A repeated explicit governor replaces the inherited governor but
does not invent a new actor; bare destinations still require their own evidence.
Chains of three or more operations carry forward the latest explicit governor
and aspect, not the original head's stale state. A mandatory middle predicate
cannot be made optional by an earlier `may`, nor can an optional middle
predicate borrow an earlier `must` for a later bare review destination.
Product-only AND/OR members preserve that state without inventing proof
alternatives. Once a bare review destination participates, genuine destination
OR still permits either channel; it is not converted to mandatory AND.
Shared negative-governor controls include `not expected`, `not supposed`, and
`no longer required`, alongside optional and direct prohibited deliveries.
Product storage and qualified client/user destinations reuse the canonical
delivery operations and passive agent binding in either position. They do not
invent a generic overall-evidence duty; independently governed artifact and
bare-comment deliveries remain required even when overall retrieval is absent
or unavailable. Reviewer actors are not reclassified as product actors.
Passive destination lists accept the shared `both` and `either` quantifiers
on either side of their leading preposition before actor binding; a product
component cannot erase a mandatory bare sibling.
Bare body, description and comment relative presence duties are separated from
their enclosing delivery before channel and alternative classification. Their
independent governor retains polarity, while the parent's genuine AND/OR list
retains its own semantics. Availability relatives and named product components
are not independent presence deliveries; quoted parser examples stay opaque.
Relative normalization stops at a blank paragraph, including CRLF and
whitespace-only blank lines. Soft single-line wrapping remains supported and
quoted examples spanning paragraphs remain opaque; a later paragraph cannot
become a relative delivery or disappear as an earlier component property.
First-member relative qualifiers preserve the complete bounded parent
destination tail, including repeated prepositions, before independent presence
duties are separated. Recognized attached availability is kept with that whole
AND/OR list rather than hiding its following members. Availability metadata is
removed only from delivery classification, never relocated across a trailing
parent condition. A condition after the complete parent list stays on that
delivery; it cannot migrate to an independently mandatory bare-channel relative
predicate. A condition immediately attached to that relative retains its own
scope. When availability metadata ends the destination list, its trailing
condition remains on the parent delivery instead of disappearing with that
nongating metadata. Both attachment positions
are covered for nominal evidence, reviewer and product actors, channel aliases,
independent artifact duties and actual missing-channel satisfaction.
Negative content normalization consumes a condition attached to that discarded
content; it must not migrate onto the parent's mandatory destination list.
Conditions after the complete parent list retain their original scope.
The same shared `if`/`when` evidence-condition vocabulary stays attached to a
relative presence predicate before its parent destination tail is restored;
comma-delimited conditions cannot sever or make optional a parent's sibling.
Comma-delimited relative clauses use that same attachment path, including their
closing comma before a following destination. Existing `only if`/`solely when`
condition prefixes remain attached to the relative duty rather than consuming
the parent's list. Both first/final positions retain actual AND/OR floors.
Nominal negation includes `No need exists to`, `No requirement exists to`, and
`No obligation exists to` in the same shared governor as the forms without
`exists`. A PR/inline review-comment UI, API or renderer acting as the product
subject does not itself require reviewing-PR evidence. Independent positive
delivery clauses remain authoritative in both cases.
Negated obligations use the same delivery-operation grammar as positive
delivery. An explicitly excluded PR-comment destination (`outside`, `rather
than`, `instead of`) is not a required comment channel; generic evidence and
independent positive deliveries still retain their coverage floors.
Active proof delivery also recognizes `as an artifact`, including evidence,
coverage reports and common validation outputs. Bare standalone `in an artifact` /
`into an artifact` destinations normalize to the shared workflow-artifact
channel before classifier expansion; compound product nouns such as
`artifact registry` are not rewritten into that channel. PR review comments and inline
review comments share the ordinary PR-comment destination grammar before both
channel classification and destination-OR expansion; quoted input stays literal.
A bounded evidence-source filename qualifier (`evidence from results.json`,
including a quoted filename or path-prefixed `./out/results.json` /
`/tmp/results.json`) does not consume the following quantified
destination list: `both in a PR comment and in an artifact` still requires
every named destination, and `either in a PR comment or in an artifact` still
accepts one alternative. An unquoted filename does not absorb a
sentence-ending period, so a following independent clause cannot inherit the
prior delivery's destinations. Actor, polarity, optionality, product-capability and
quoted-example scope are unchanged by that qualifier strip. Independent
reviewer duties in separate clauses remain separate obligations.
Bare `review comment` has the same discovery and OR semantics as qualified
PR/inline aliases, including standalone required comments. Copy/copied/copying
use the shared record-delivery grammar rather than a separate positive matcher.
Destination-first `- [ ] PR comment with test evidence` is normalized to the
existing noun-first checklist grammar, retaining trailing optionality, negation,
product-capability boundaries and independent reviewer obligations.
This normalization precedes destination-OR expansion too. Repeated identical
delivery verbs retain their shared optional or negative governor, while negative
adjectives on the evidence object do not erase a mandatory delivery. Product
capability complements include passive proof objects (`allow evidence to be
attached as an artifact`) and coordinated bare PR destinations in either order;
neither boundary can suppress an independent reviewer delivery. An attached
`which may be skipped` qualifier keeps that delivery optional, not its siblings.
Passive product-capability complements are canonicalized before both channel
classification and OR expansion, so mixed artifact/PR alternatives retain the
same product governor rather than inventing a mandatory artifact or overall floor.
Mandatory OR destination lists accept both plain `an artifact` and qualified
workflow artifacts, in either order with a PR-body/comment alternative. At least
one allowed delivery and every independent mandatory clause must remain present.
Each OR member retains its explicit preposition; `as an artifact` is not
rewritten to `in an artifact` merely because the first member uses `in`.
Bounded plain artifact destinations normalize before both classifiers, so AND
lists retain both required destinations too. A complete product-capability
destination list remains nongating in either order; independently governed
reviewer duties and relative presence predicates are not consumed by that list.
Independent coordinated clauses use the shared bounded recipient-prefix grammar,
including possessive determiners and qualified actors. Comma-separated `and`,
`but` and `while` preserve the boundary in both directions: a product capability
cannot invent an artifact duty beside a reviewer, and an independent product
clause cannot inherit an earlier evidence-delivery governor. Same-subject
product predicates likewise do not borrow an earlier delivery:
destination-list prepositions, fresh evidence deliveries and explicit delivery
pronouns retain their scope, but a following domain operation does not. Qualified
`pull-request review comment` aliases normalize atomically with their unhyphenated
counterparts; bare-alias rewriting cannot discard their mandatory comment floor.
Product API nouns and quoted literals remain nongating. Bare artifact and
review-comment aliases still require evidence-delivery or standalone requirement
context; API/component domain nouns are not review evidence. Negative content
qualifiers do not impose presence, while affirmative relative presence survives.
Artifact evidence and review-comment aliases must complete the delivered object,
not prefix product compounds such as evidence metadata, records or provenance,
or review-comment state and fields. Both normalizers share the bounded object
completion rule. Evidence files, bundles and packages are delivery payloads;
review-comment content introduced by `about`, `regarding` or `concerning` remains
content rather than a product component. Genuine prepositions, adverbs, content
qualifiers, alternatives and independent reviewer deliveries retain their evidence
floors, including mandatory, optional and negative delivery polarity. Payload
nouns use the shared proof-object aliases, and bounded review-content qualifiers
are consumed before destination lists: every AND sibling retains its floor and
each OR alternative remains independently sufficient in either destination order.
Bare trailing artifacts inherit a preposition only after an actual review
destination, never from object conjunctions such as `evidence and artifacts`.
Prepositional content consumes up to16words through the next concrete destination
or independent clause, including ordinary `test coverage` and `implementation
details` descriptions. Product capability normalization retains a proof antecedent
for an independent reviewer pronoun delivery to a PR or artifact destination.
Destination nouns cannot replace that proof antecedent. Product actors use one
shared grammar in normalization and channel suppression, including app, parser,
schema and module capabilities; independent reviewer deliveries remain binding.
Artifact payload relatives in destination lists keep the parent delivery modality;
mandatory content does not invent presence under an optional or negative parent.
PR-body/comment relative-presence conditions keep their independent semantics.
Pure grammar results use
a bounded 512-entry cache for criteria up to 8192 characters; callers receive
fresh containers, and evidence availability and provider results are never cached.
Checklist shorthand accepts the common test/validation proof nouns, so
`Validation output in a PR comment` retains comments as its required channel.
Negative, optional and product-capability clauses keep their existing semantics.
A present PR body cannot satisfy missing or unavailable comments or artifacts.
The four fresh canary findings are tested through the actual coverage floor with
present, absent and unavailable evidence plus independent reviewer-delivery controls.

Non-PASS CLI and file text includes the final verdict, summary, structured concerns and
distinct raw model detail, so concise summaries do not discard actionable gaps.
Embedded structured PASS objects, including prose/code-fence wrappers after a
failed schema repair, are removed from non-PASS diagnostic detail by exact object
span; surrounding actionable prose is retained even for incidental schema examples.
These rules are source-owned and regression-tested before consumer regeneration.
Product UI criteria that allow/enable/support users to upload artifacts likewise
do not require workflow artifacts; separate PR-comment evidence remains required.
Mode-only diffs must preserve identical filenames containing embedded ` b/`
tokens even when Git supplies no rename or `+++` destination metadata.

For a dev-tool delivery or stable workflow-sync candidate and delivery whose
owner has fixed a review finding but whose originating reviewer has not
reassessed it, send the Maint 71
`maint71-review-reassessment` repository-dispatch event with a
`client_payload.review_reassessment_json` string. The versioned JSON object must contain
`schema=maint71-review-reassessment/v1`, `repository`, numeric `pr`, exact
`head_sha`, active `thread_id`, `plan_id`, `generation`, `source_commit`, and
`originating_reviewer` (the configured reviewer ID, such as `codex`). Maint 71
checks the registered repository, trusted generated branch and author, current
delivery lease and immutable bindings, complete review-thread inventory and
originating reviewer, then posts the policy-configured review command once.
Workflow-sync reassessment is restricted to the stable
`sync/workflows-candidate` and `sync/workflows-delivery` branches; another
`sync/workflows-*` branch fails closed.
After the general exact-head review, reassessment posts the configured targeted
command as a reply in the original review thread, including the finding, source
commit, exact generated head, acceptance marker, and prohibition on unrelated
edits or merge actions. A general top-level review request is not an in-thread
disposition task and cannot suppress this targeted request.
The request comment records a plan/generation/head/thread marker and URL; a
repeat dispatch reuses that evidence. An ambiguous POST must be inspected by
marker before retry. This dispatch runs a separate request-only job: it never
resolves a thread, seals, merges, closes, or otherwise reconciles the PR. The
ordinary Maint 71 run later rechecks the same head, reviewer disposition,
checks, and merge gates. A reviewer request is not itself thread acceptance.

A reviewer profile may configure `reassessment_task_transport=pr-conversation`
and `reassessment_task_comment` to deliver the initial finding task through a
supported conversation channel. The bound inline request remains the readable
authority. Re-dispatch recovers an existing unanswered inline request and creates
at most one `maint71-reassessment-task:v1` conversation task for its canonical
plan/generation/head/thread/request binding. Discovery is paginated and the current
head, live lease and original inline request are revalidated before POST; an
ambiguous POST requires marker reconciliation. This initial bridge does not
require a completed general review. It requests only an exact finding answer,
never edits, resolution, sealing or merge, and grants no reviewer acceptance.
The CodeRabbit profile uses this finding-only conversation path instead of a
full-review command. Existing Codex disposition/retry preconditions are unchanged.
A profile may also list `reassessment_review_request` logins; with the initial
in-thread request, Maint 71 asks those accounts for a review once, best effort
(the result reports `review_requested`); its failure never blocks, since the
thread drains through the unanswered-reassessment window. The Copilot profile
does not use it (owner decision 2026-12-02): every Copilot review on a sync PR
spends GitHub AI credits on the owner's personal account, so Copilot findings
on sync PRs get only the in-thread request and otherwise drain through that
window.


If the originating provider reports a terminal failure instead of completing
the targeted request, the same binding may use `request_stage=retry` once.
The source-owned request-only job requires exactly one trusted original request
and one fully discovered originating-provider activity summary with a single
configured failure row. Its failure time must follow the request, its reported
commit must resolve through GitHub to the exact full head, and the summary's
update time must corroborate that failure. Pending/completed activity, mixed
activity rows, ambiguous summaries, forged authors and old heads fail closed.
All sibling-thread comment inventories must also be complete. Explicit
originating replies that start with ACCEPT/REJECT suppress retry just as stock completion does;
quoted instructions or statements such as "I cannot ACCEPT or REJECT yet" do not.
neither is treated as acceptance by the request-only job. Re-read the delivery,
lease, active thread and original request after summary/commit discovery and
before posting; a newly appeared retry marker aborts the POST for recovery.
Repaginate provider conversation comments after the fresh binding read too:
an edited failure summary aborts retry, and a newly posted completion suppresses it.
Revalidate bindings again after that pagination; do not authorize from a stale snapshot.
The canonical `maint71-review-retry:v1` marker makes repeated dispatches reuse
one request rather than creating a retry loop. Retry grants no reviewer
acceptance, resolution, sealing or merge authority; an automated reply remains
sufficient under the existing acceptance contract, without a human-reply gate.

If that exact request completes with a same-head Codex stock no-major-issues
reply but leaves the finding active, send the same binding with optional
`request_stage=disposition`. Maint 71 requires the trusted original request and
the subsequent originating-reviewer completion on that exact head, using a
complete inventory even when the reviewer posts its summary in a sibling
thread. The disposition task itself still replies in the original thread. It then
also recognizes a trusted top-level completion from a fully paginated PR-comment
inventory, but only after resolving its reported commit ID through GitHub to the
exact requested full head; an ambiguous or different commit fails closed. It
posts one separately idempotent `@codex address that feedback` disposition-only
task, requesting an explicit accept/reject and exact-head acceptance marker in
the existing thread. It cannot run while the first review is pending, on a
changed head, or as a duplicate stage. This grants no resolution or merge
authority and imposes no mandatory human reply.

An inline mention is not proof that a disposition cloud task executed. When
the originating provider returns another stock summary, its configured
`disposition_task_transport=pr-conversation` bridges the existing authenticated
in-thread request to one top-level task mention. The bridge binds the same
repository, PR, head, thread, plan, generation, source and reviewer plus the
verified inline request ID and URL.
The canonical binding is SHA-256 hashed in a `maint71-disposition-task:v1`
marker. The policy task command is `@codex answer this specific finding` and
points to the existing inline acceptance instructions rather than repeating
review-command/schema text in the cloud entry. A live top-level diagnostic
question executed as a cloud task while an address-that-feedback request
returned a stock summary; the connector routing internals remain unknown.
Actual originating in-thread output is still required, regardless of command.
A repeated disposition dispatch recovers that request without reposting it
and reuses one trusted bridge after fully
paginating PR comments. Changed bindings, duplicate trusted bridges, incomplete
inventories and uncertain POST outcomes fail closed. The task must answer in
the original thread; top-level answers, generic summaries and task completion
alone cannot satisfy acceptance or authorize resolution. The supported
top-level task entry is documented, but successful in-thread output remains
unqualified until actual originating-reviewer evidence demonstrates it.
This source-owned request-only transport grants no generated mutation authority
beyond posting the bound request and never introduces a mandatory human reply.

Some configured native reviewers cannot reply to an inline review thread but can
write a normal PR-conversation comment.  Such a provider may opt into the
separate `request_stage=conversation-disposition` protocol only through its
source-owned `conversation_disposition` policy entry.  Maint 71 posts a new,
idempotent in-thread authority and one bound conversation task.  Its SHA-256
marker covers the repository, PR, exact head, active thread, plan, generation,
source commit, original finding ID and digest, and the new inline-request ID
and URL.  A later resolution proof can name a native top-level answer only when
the configured originating login posts it after the trusted task using the
registry-selected protocol. For v1, the first three visible nonempty lines are
plain `ACCEPT`, the exact-head acceptance token, and the v1 task marker. The
configured CodeRabbit entry now uses v2: its first four visible nonempty lines
are the exact task-author mention (plain `@login` or exact backtick-wrapped
`@login`), plain `ACCEPT`, the exact-head acceptance token, and the v2 task marker.
No other author mention or introductory prose is allowed. Automatic hidden/status
wrappers may precede either prefix; explanations may follow it. The protocol
version is included in both the binding hash and marker, so a v1 task or earlier
unsupported answer cannot satisfy v2. An ordinary PR-conversation reply is
sufficient; inline posting is not required. If the finding is not satisfied,
the reviewer must instead provide `REJECT` with concrete evidence and no
acceptance tokens. Provider status HTML, quoted text, fenced text, details blocks,
generic summaries, unsupported transport notices, stale heads, other authors,
and replayed comments are not acceptance.  `REJECT` remains a blocker and can
only prevent duplicate task delivery; neither outcome resolves, seals, or
merges during this request-only dispatch.  The ordinary resolution path
re-reads the lease, head, task, answer, and complete thread inventory before it
can resolve the separately supplied proof.

A non-empty workflow-sync selector applies only to the `sync/workflows-*` lane.
An open sibling `deps/sync-dev-versions-*` delivery is therefore ignored for
the selector's expected-branch check instead of producing a false
`target_missing` system failure; an unscoped Maint 71 pass reconciles the
dev-tool lane independently.

When open sync PRs exist but none matches the selected branch, Maint 71 reports
`no_active_sync_pr` in its decision log and the JSON row's `delivery_reason`,
alongside `expected_branch` and `active_sync_hash`; the status remains
`target_missing`. `missing_delivery_record` means a selected PR exists but its
body lacks a delivery record. An empty selector still selects the newest
candidate; it does not itself imply either error. The final exact-head seal
check also retains `missing_delivery_record` when an existing PR loses its record.

Use `preview` to produce the plan/evidence artifact without a write matrix.
There is no direct-repository promotion bypass. Security and production-break
fixes may use an expedited canary run, but still require exact-plan evidence
before `phase=promote` can write to non-canaries.

To validate the manifest locally:

```bash
python scripts/sync_manifest_compiler.py \
  --manifest .github/sync-manifest.yml \
  --output-json /tmp/consumer-sync-plan.json
```

This is also run automatically as the first step of both `maint-68-sync-consumer-repos.yml`
(before any PR creation) and `health-70-validate-sync-manifest.yml` (on every PR
that touches the manifest).

Custom Gate repos are a special-case skip: their `pr-00-gate.yml` stays local,
but their Gate must retain the exact-synced path classifier or an equivalent
exact-head delivery-seal check.

The `Template` repository is the canonical source for new consumer repos, so it
must not preserve stale copies of files that are `create_only` for real
consumers. Manifest entries can set `overwrite_repos: [stranske/Template]` to
keep those files aligned in Template while still preserving customizations in
production consumers.

### Reusable Workflow Versioning

First-party consumer repos currently call reusable workflows via `@main`.
That is the active standard reflected in the consumer templates and integration
guide. For repos that need extra stability, pin to a specific commit SHA instead
of following the first-party default.

If a reusable workflow fix must ship immediately, trigger:
- `Maint 68 Sync Consumer Repos` only if template files changed

### Sync PR Branch Cleanup

`maint-71-merge-sync-prs.yml` owns routine cleanup for `sync/workflows-*`
branches. In addition to closing stale duplicate sync PRs and merging the active
passing sync PR, it deletes same-repo sync branches that are connected to closed
or merged sync PRs and no longer have an open PR. Use the `cleanup_branches`
manual input to disable workflow branch deletion for diagnostics or for a shipment
that must preserve its branches. Existing repository automatic branch-deletion
settings remain independent of this workflow policy.

### Verify dependency updates

Use each repository's tracked dependency declarations and the command recorded
at the top of its lock file when rebuilding dependencies. For Workflows, the
[lock header](../../requirements.lock) records the Python target, extras and
input files. The [fleet Renovate preset](../../renovate-presets/fleet.json)
enables in-PR lock regeneration and periodic lock maintenance. The
[Workflows-only backstop](../../.github/workflows/maint-auto-lock-deps.yml)
replays the header command for eligible dependency-bot PRs. Use the
[dependency repair guide](DEPENDENCY_REPAIR_PROMOTION.md) when a bot update
needs an agent repair.

From the Workflows checkout, use the project's Python environment with the dev
dependencies installed to run the
[dependency alignment tests](../../tests/test_dependency_version_alignment.py):

```sh
python -m pytest -q tests/test_dependency_version_alignment.py
```

These tests check the tracked lock against the project declarations, the source
dev-tool pins and the delivered tool-update path. In a consuming repository, use
that repository's lock inputs and alignment checks.

### Autofix Tool Version Ownership

Workflows owns shared autofix/dev-tool pins in
`.github/workflows/autofix-versions.env`. Treat that file as the source of truth
for `ruff`, `black`, `mypy`, `pytest`, `coverage`, `isort`, and `docformatter`.
The matching `pyproject.toml`, consumer template, integration template, and
direct `requirements.lock` pins must move in the same Workflows PR. Maint 52
also updates managed `.pre-commit-config.yaml` hook revisions and direct tool pins in a consumer's `requirements-dev.lock` when that
additional generated lockfile exists. When `.github/workflows/pages-wasm-demo.yml`
exists, the same apply rewrites quoted exact pins of those managed tools in that
workflow, and the dev-tool commit stages the file. That keeps the WASM
contract-test install on the development pytest pin. Other consumer-owned
workflows stay untouched, and Maint 68 still does not copy this workflow.

Direct pin replacement is not lock regeneration. Maint 52 applies
`sync_dev_dependencies.py --apply --pre-commit --resolve-locks` before publishing
a changed dependency tree. For generated uv requirements locks, this replays the
recorded repository-local compile inputs and supported extras/platform options
as an argument vector (never a shell command), permitting upgrades of managed
tools and resolving their changed transitive requirements. Existing unrelated
output pins remain resolver preferences. Unsupported provenance or a solver
failure stops publication with a concrete error; it must not leave a knowingly
unsatisfiable generated delivery marked ready to merge. Manually authored
`requirements-dev.txt` without uv provenance remains a direct-pin surface.
Repository-local baseline `.txt` inputs and uv's plural `--constraints` and
`--overrides` options retain their scope. Hashed requirement continuations still
receive canonical tool constraints; previously recorded managed upgrade options
are replaced by the current canonical version. Escaped input/output destinations
fail closed. A successful unchanged lock is a no-op, not an update receipt.
Implicit group inputs use the local `pyproject.toml`; an explicit group path
must validate its own existing repository-local project, not an unrelated root
file. Before any direct apply write, validate all potential output destinations
against repository containment, including resolved symlink targets. Canonical
pyproject updates keep dependency extras before the version and preserve markers.
Inline dependency arrays recognize quoted extras brackets as requirement content,
not the end of the array, and are tested through the full pyproject update path.
Repeated marker-qualified entries are evaluated together: a canonical last entry
must not hide an earlier stale version or non-exact operator. Update every
matching occurrence while preserving its extras and environment marker; a second
apply must be a no-op.
Both apply branches derive publication readiness from the final tree diff; dry
runs perform the same resolution in the disposable checkout without publishing.
The final apply output, rather than the preliminary direct-pin check, supplies
the preview and PR change summary for transitive-only updates.
The propagation-script digest participates in the wave hash, so this repair
produces a replacement wave even when the canonical tool versions are unchanged.

Maint 52 installs uv 0.9.25 or later at every lock-refresh entrypoint. That is
the first version that parses the generated `[tool.uv.exclude-newer-package]`
table; an older uv can warn and continue without applying the age-limit policy.

Consumer repos receive those pins through `maint-52-sync-dev-versions.yml`, not
the general `maint-68-sync-consumer-repos.yml` template sync. Keep
`.github/workflows/autofix-versions.env` out of `.github/sync-manifest.yml` so a
workflow-template sync PR cannot update the env file without the matching
`pyproject.toml`, managed `.pre-commit-config.yaml` hook revisions, `requirements.lock`, and supported `requirements-dev.lock`
changes.

If a leased dev-tool PR falls behind its consumer default branch, Maint 71
reports `dev_tool_base_refresh_required` in either a dev-tool or unscoped pass
and dispatches one scoped Maint 52 producer run. If another Maint 52 run is
active, Maint 71 records the exact-head handoff in Maint 82's durable campaign
queue; its ten-minute scheduled continuation retries the dispatch after the
producer finishes. Failure to submit that handoff makes this reconciliation
fail visibly instead of silently losing the request. It must not call GitHub's
branch-update endpoint on that generated PR: a merge commit changes the whole
tree without reminting the recorded `desired_tree_hash`. Maint 52 regenerates
the delivery against the current base and records a fresh lease; then Maint 71
rechecks the new exact head, required checks, review threads, mergeability, and
seven-minute review window. An active producer run or missing API evidence is a
held handoff, not permission to overwrite the lease or merge the stale head.

Producer refresh retains the original `source_commit`. Maint 71 groups requests
by that immutable SHA and dispatches one group at a time using Maint 52's
`source_sha` input; other groups remain in the durable handoff. Maint 52 checks
out that exact source for its pin file, propagation script and wave hash, then
regenerates against the current consumer base. Omitting `source_sha` selects the
trigger's source commit for a new wave. A moving ref or malformed SHA is rejected.

#### Paired cross-repo dev-pin waves

When a consumer repository pins a producer repository's commit SHA for joint
`[dev]` dependency installation (declared as data in
`config/consumer_dev_pin_pairs.json`, currently
`stranske/Travel-Plan-Permission` -> `stranske/trip-planner`), Maint 52 orders
delivery into two stages via `scripts/pair_dev_pin_wave.py`:

1. **Primary stage (`sync`)**: delivers producers and all unpaired consumers
   first, opening `stranske/Travel-Plan-Permission`'s dev-tool PR before any
   paired consumer runs.
2. **Paired stage (`sync-paired`, `needs: [prepare, sync]`)**: after syncing
   dev pins and regenerating locks in the paired consumer, checks whether the
   currently pinned producer commit still co-resolves with the consumer's
   updated `pyproject.toml` and `requirements.lock`.
   - If it conflicts, Maint 52 resolves the producer's **accepted default-branch
     HEAD** (never an unmerged PR head). When that merged commit co-resolves
     with both `pyproject.toml` and `requirements.lock`, Maint 52 advances the
     configured workflow pin (`TPP_PINNED_REF`), writes the new verbatim
     producer snapshot (`tests/fixtures/tpp_dev_pins/<sha>/pyproject.toml`,
     preserving older snapshots), updates configured doc mirror lines citing
     that workflow, and stages all of them in the same dev-tool PR.
   - If the producer's default-branch HEAD still conflicts (for example because
     the producer's dev-tool PR from the same wave has not yet merged),
     `scripts/pair_dev_pin_wave.py pair` exits `3` and Maint 52 defers
     publication (`has_changes=false`) instead of opening a failing consumer PR.

**Ownership and triggers when a wave cannot land in one pass:**

- **Producer pin merge**: `stranske/Workflows` (Maint 52) opens the producer's
  dev-tool PR; `stranske/Travel-Plan-Permission` CI and Maint 71 own merging it
  onto the producer's default branch.
- **Consumer pin and snapshot raise**: `stranske/Workflows` (Maint 52
  `sync-paired`) owns raising `TPP_PINNED_REF`, writing the producer snapshot,
  and updating `docs/design-coverage-map.md` in `stranske/trip-planner`'s
  dev-tool PR once `stranske/Travel-Plan-Permission`'s default branch carries
  co-resolving pins.
- **Triggers**: once the producer PR merges, the deferred consumer wave drains
  on either a scoped Maint 52 dispatch
  (`gh workflow run maint-52-sync-dev-versions.yml -f repos=stranske/trip-planner -f source_sha=<settled_source_sha>`)
  or the weekly Sunday 05:00 UTC Maint 52 schedule.
- **Runtime lock conflicts**: if `requirements.lock` still conflicts with the
  producer's merged default-branch HEAD on a non-dev-tool runtime package (such
  as `opentelemetry-api`), Maint 52 stays deferred and `stranske/trip-planner`
  owns updating its runtime lock before the dev-tool wave publishes.

For a tool-only `pyproject.toml` with no package declaration (as in Orchestrator),
Maint 52 leaves the file's tool configuration alone instead of adding
`[project.optional-dependencies]`. It still synchronizes any supported direct
requirements lockfile and managed pre-commit hooks that exist in that repo.
Package-shaped projects without `[project]`, including legacy `setup.py` or
`setup.cfg` consumers, remain an error requiring explicit integration rather
than a synthetic package declaration.

Managed pre-commit revisions are an explicit Maint 52 propagation surface. The
workflow passes `sync_dev_dependencies.py --pre-commit`; the script's default
check intentionally omits that surface so a Maint 68 workflow-template candidate
does not fail while the separate canonical dependency wave is still pending.

Dependabot should not be merged when it only bumps one of those shared tool pins
in `pyproject.toml`; route that change through the Workflows source pin update
path instead. Runtime dependency bumps remain normal Dependabot work.

Consumer alignment must not wait for unrelated PyPI freshness. The
`maint-52-sync-dev-versions.yml` workflow reports whether newer PyPI versions
exist, but continues syncing the canonical pins from Workflows. The
`maint-auto-update-pypi-versions.yml` workflow is the sole source-proposal lane:
it batches routine updates into one Monday UTC PR and accepts a reviewed manual
security override when needed. Updating
`.github/workflows/autofix-versions.env` needs workflow-write credentials, which
the default Actions token lacks. The lane mints the Workflows App token
(`WORKFLOWS_APP_ID` / `WORKFLOWS_APP_PRIVATE_KEY`, with `contents`,
`pull-requests` and `workflows: write`) and uses it for checkout, push and the
proposal PR. `OWNER_PR_PAT` is a fallback only when that token cannot be
minted, and must then be a classic PAT with `repo` and `workflow` scopes, which
the workflow checks before editing pins. With neither credential it fails
closed. Its freshness report (formerly the separate Maint 50) never creates a
competing issue or proposal. Each consumer wave records the settled Workflows
source commit so propagation can be traced back to the validated source change.

### Renovate vs Maint 68 Path Ownership

Maint 68 overwrites every manifest-managed path in a consumer on each sync. If
that consumer's own Renovate opens a PR touching one of those paths, the change
is discarded on the next sync — consumer Renovate PRs against
`.github/workflows/agents-guard.yml` and
`.github/workflows/maint-76-claude-code-review.yml` (Inv-Man-Intake#838,
Manager-Database#1347) were both closed unmerged for exactly this reason.
The `anthropics/claude-code-action` digest in `maint-76-claude-code-review.yml`
is therefore updated in the Workflows consumer template, then delivered through
Maint 68 and Maint 71; a Renovate PR against a consumer copy is not the source
of that update. The pinned `v1` digest was refreshed to the tag's v1.0.233
commit in September 2026.

`renovate-presets/consumer-managed-paths.json` encodes the boundary. It is
**generated** from `.github/sync-manifest.yml` and the registered consumer list,
and `renovate-presets/fleet.json` extends it, so every consumer inherits it
without a re-sync. Ownership follows the same rules Maint 68 applies:

| Manifest state | Owner | Renovate |
| --- | --- | --- |
| No `sync_mode` (overwrite-managed) | Workflows | disabled in consumers |
| `sync_mode: create_only` | consumer, after first seed | enabled |
| `sync_mode: create_only` + repo in `overwrite_repos` | Workflows | disabled in that repo |
| Repo omitted by non-empty `include_repos` | consumer | enabled in that repo |
| Repo listed in `skip_repos` | consumer | enabled in that repo |

`include_repos` is a non-empty, validated owner/repo allowlist for one manifest
entry; omission means fleet-wide delivery. It may not contain duplicates or
overlap `skip_repos`. Maint 68 excludes ineligible targets from copying,
`sync_targets.txt` staging, and per-repository preview paths; plan/effect
fingerprints include the list. The compiler rejects a `requires` edge when its
required target is not delivered to every repository eligible for the dependent
entry, including future consumers of a fleet-wide entry. Before a plan can be
published, Maint 68 validates every `include_repos` value in the full compiled
plan against the registered consumer fleet, before source-delta filtering; phase
selection also checks the selected plan. The v1 plan schema retains optional
`include_repos` for compatibility with already published plans.

The preset matches consumer repositories only. `stranske/Workflows` is the sync
source, so its canonical files stay fully Renovate-managed and dependency bumps
still land here first, then reach consumers through Maint 68.

Note that `.github/workflows/autofix.yml` has no `sync_mode`, which makes it
overwrite-managed and therefore disabled for consumer Renovate. `ci.yml` and
`pr-00-gate.yml` are `create_only` and stay consumer-owned.

Regenerate after any manifest change:

```bash
python scripts/generate_consumer_renovate_ownership.py          # rewrite the preset
python scripts/generate_consumer_renovate_ownership.py --check  # fail on drift
```

`scripts/dev_check.sh` runs `--check` (and regenerates under `--fix`), and
`tests/scripts/test_generate_consumer_renovate_ownership.py` fails when a new
overwrite-managed path becomes visible to consumer Renovate.

### Monorepo Package Dependencies (`app-baseline-kit`)

Shared packages that live in this repo under `packages/` (currently
`app-baseline-kit`, which ships the `baseline_kit` import) are consumed by
other repos via an **unpinned** git URL in `pyproject.toml`:

```toml
"app-baseline-kit @ git+https://github.com/stranske/Workflows.git#subdirectory=packages/app-baseline-kit"
```

That URL resolves to **Workflows `main` HEAD** at install time, which is the
intended `@main` consumer default. The hazard is the compiled lockfile: by
default `uv pip compile` freezes that dependency to whatever commit `main`
pointed at when the lock was generated, e.g.

```
app-baseline-kit @ git+https://github.com/stranske/Workflows.git@<sha>#subdirectory=packages/app-baseline-kit
```

CI installs the lock **and** the editable project together
(`uv pip install -r requirements.lock -e .[app,dev]`), so the same package is
declared twice — pinned (lock) and unpinned (project). They agree only while
`main` stays at `<sha>`. The next Workflows `main` advance makes the unpinned
URL resolve to a different commit, and uv aborts the install:

```
Requirements contain conflicting URLs for package `app-baseline-kit`
```

This silently breaks every downstream consumer's CI on an unrelated Workflows
merge (it broke trip-planner CI after the `py.typed` PR #2204). Refreshing the
lock fixes it only until the next advance, so it is not a stable answer.

**Convention: exclude monorepo `@main` packages from the lock.** In each
consuming repo's `pyproject.toml`, add:

```toml
[tool.uv.pip]
no-emit-package = ["app-baseline-kit"]
```

Then regenerate the lock with the repo's documented `uv pip compile` command.
The dependency drops out of `requirements.lock` (every other, versioned package
stays pinned), the editable project install resolves it from `@main`, and there
is no frozen SHA to keep refreshed — the conflict class is gone permanently. uv
reads `[tool.uv.pip]` from `pyproject.toml`, so the lock generator and the
lockfile-freshness check use the same configuration. The
[dependency lock preview](../../templates/README.md#dependency-lock-preview)
shows how to run the project's documented command in a disposable checkout.

If the repo has a dependency-alignment test (`tests/test_dependency_version_alignment.py`,
which asserts every `pyproject.toml` dependency is pinned in `requirements.lock`),
make it read the same `no-emit-package` list and subtract those names from the
expected set — otherwise it fails on the now-absent package. Drive it from the
config, not a hardcoded name, so the two never drift:

```python
no_emit = {
    n.split(" @ ")[0].split("[")[0].strip().lower()
    for n in pyproject.get("tool", {}).get("uv", {}).get("pip", {}).get("no-emit-package", [])
}
declared -= no_emit
```

Applied to `trip-planner` and `Counter_Risk`; apply the same `pyproject.toml`,
lock-regen, and alignment-test changes whenever a new repo adopts
`app-baseline-kit` (or any future `packages/` member referenced by an unpinned
`@main` URL). These are per-repo `pyproject.toml`/`requirements.lock`/test
changes, not synced template files.

### Manual Sync Trigger

```bash
gh workflow run "Maint 68 Sync Consumer Repos" \
  --repo stranske/Workflows \
  -f phase=preview \
  -f repos="stranske/Travel-Plan-Permission" \
  -f dry_run=true
```

Omit `repos` for the normal configured canary run. A write run targeting any
non-canary must use `phase=promote` with Maint 71's exact-plan
`canary_evidence_json`; `phase=canary -f repos=<fleet>` is rejected. Reconcile
promoted PRs with Maint 71 using `active_sync_hash=delivery`.

### Drift Detection

Workflows runs **Health 68 Consumer Sync Drift Check** to detect divergence between
templates and manifest entries and the registered consumer repos. See
[Drift coverage states](#drift-coverage-states) for its triggers and alert rules.

- Files marked with `sync_mode: create_only` are excluded, except for repos
  listed in the entry's `overwrite_repos` override.
- Gate `on.pull_request.types` is compared separately even for create-only Gates,
  including consumers in the manifest's `skip_repos` (while retaining `include_repos`
  scope). Logs, step summary, and the report's `gate_triggers` list show FYI lines
  `gate triggers: <repo> extra=<list>` (plus `missing=<list>` when needed).
  Skipped consumers show `(custom gate, never overwritten)` before the comparison,
  including an explicit `matches` when aligned. `gate triggers: all match` appears
  only after every in-scope consumer, including skipped consumers, matches.
  Unreadable or invalid Gates are reported as unknown and prevent all-match.
  Unknown lines also appear in logs, JSON, and the step summary when read preflight
  fails before consumer trees can be fetched, including when no read credential
  is available. The comparison lines do not fail Health 68, create an alert,
  or authorize overwriting a Gate.
- The [WF#4082 campaign record](../evidence/issue-4082/VERIFICATION_SUMMARY_4522.md)
  preserves the completed 48-hour Gate cancellation observation and offline recount.
- The uploaded `consumer-sync-drift-report` artifact uses
  `workflows-consumer-sync-drift/v1` and includes safe
  `token_diagnostics` (`workflows-drift-token-selection/v1`) so permission or
  rate-limit failures are distinguishable from real file drift.
- **Workflows-Integration-Tests** is **not** a consumer repo and is validated by
  [Health 67 Integration Sync Check](../../.github/workflows/health-67-integration-sync-check.yml).

---

## Verification Checklist

After fixing a template bug:

- [ ] Fix applied to `templates/consumer-repo/`
- [ ] Fix applied to reusable workflow (if applicable)
- [ ] Sync workflow triggered or PR created for registered repos
- [ ] Unregistered repos identified and PRs created
- [ ] Bot review comments addressed in PRs
- [ ] CI passing in all affected repos

### Keepalive reservation credential recovery

The managed Agents 81 debounce step uses `SERVICE_BOT_PAT` before the default
workflow token because an empty authoritative PR-comment store requires one
fail-closed read of the legacy repository Actions variable. Verify the PAT's
identity and repository access without printing the token. It must be able to
read Actions variables and read/write PR comments as a trusted marker author.
If a run reports `authoritative-storage-unavailable` with HTTP 401/403, repair
that credential boundary and rerun the exact-head Gate followup. Do not treat
the denied legacy lookup as an empty record, delete state, or force-dispatch a
worker. A healthy retry either reserves the primary comment store or returns a
non-storage debounce reason.

---

## Version History

| Date | Change |
|------|--------|
| 2025-12-27 | Initial document based on trip-planner/Manager-Database setup learnings |

## Generated delivery ownership

For dependency and consumer-sync delivery, the campaign issue is durable and
each generated PR is a leased attempt. Maint 71 alone decides merge or close
disposition for `sync/workflows-*` and `deps/sync-dev-versions-*`; operators
and local watchers must consume its recorded owner/next-command handoff rather
than reimplementing that policy. See
[`SYNC_DEPENDENCY_CAMPAIGN.md`](SYNC_DEPENDENCY_CAMPAIGN.md).

## Vendored JavaScript security updates

The shared script dependency tree remains vendored: minimatch is a
`file:node_modules/minimatch` dependency, not a registry-install migration.
Use the upstream stable release version in vendored package and lock metadata;
adding `-vendored` changes semantic version ordering and can falsely retain a
patched-release advisory. Strip upstream development/lifecycle scripts, preserve
runtime exports and licenses, and update the source and consumer template trees
together before Maint 68/71 delivery. The current patched chain is minimatch
10.2.6, brace-expansion 5.0.12 and balanced-match 4.0.4. Brace-expansion requires
Node 20 or >=22; the current Actions runtime supports that floor, not Node 18.

Setup API Client installs its pinned API dependencies in a temporary npm
project, then copies the installed packages into the requested scripts
directory. This keeps the scripts manifest, lock and vendored packages out of
npm's install resolution, including when a sparse checkout lacks vendor files.
The Workflows Renovate config disables periodic lock maintenance for the
scripts lock. The canonical minimatch lock resolution is
`file:node_modules/minimatch`. Use `node .github/scripts/ensure-vendored-npm-lock.js`
to repair the known alias paths in a previously generated lock.

Evidence destination parsing preserves non-sentence periods in filenames and
versions. Bounded prose payloads retain punctuation and opaque quoted literals
without hiding an independently required sibling destination. Standalone review
comment requirements must govern the channel itself; product nouns such as a
parser or support for review comments do not create reviewing-PR evidence duties.

Standalone review-comment requirements accept bounded count and descriptive
modifiers and a complete obligation predicate. Product complements such as
required schema fields remain product requirements. Destination list quantifiers
`both` and `either` may precede the first preposition; existing AND/OR evidence
floors remain authoritative for each destination.

Coordinated count modifiers such as `one or more` retain the same required
comment duty and are not destination alternatives. Bounded maintainer
attributions before a standalone predicate retain that duty. Active bare
artifact delivery must govern a recognized proof payload; product publications
to product recipients stay nongating unless a separate reviewer duty exists.

### Active command-output send delivery

Active `send`/`sends`/`sending` shares the bounded evidence-delivery operation
grammar with passive `sent`. A mandatory author or reviewer instruction to send
command output to a PR comment, body, or artifact therefore creates the same
channel floor; optional, direct prohibitions, quoted wording, and product capability
wording without an explicit PR delivery do not. Capability clauses that prevent,
disallow, or use their finite forms before users send delivery evidence are likewise
nongating, while an
independent reviewer delivery remains required. A direct product operation with
an explicit PR destination follows the shared delivery grammar. Coordinated send
and existing delivery predicates retain every explicitly named destination.

Maint68 removes owner-excluded repositories from its authoritative registered
consumer list and filters direct phase-selection inputs and canaries before
constructing matrices. Excluded manifest include scopes do not become eligible
through unregistered-scope validation. Compact source-history records are
filtered using their matching item identity or PR URL, even without a repo field.

Product storage criteria using `save`, `persist`, or `log` with a product actor and an immediate database/audit-log destination do not create review-evidence obligations. An independent reviewer delivery clause still requires its stated channel. When that stored evidence also has an explicit shared review destination, only the bound storage predicate is normalized to the existing review-delivery operation so that its channel remains mandatory. An artifact-valued proof object is neutralized locally to evidence for that bound classification, preserving its modifiers and the original criterion text.

### Diagnostic partition admission failures

An expanded diagnostic recovery rejected at its initial byte or capture-gap
check retains a compact blocked receipt: loaded-input UTF-8 hashes and byte
counts, pending character ranges, the failure reason, and zero planning counts.
Capture-gap failures also retain the original obligation manifest. This avoids
losing input identity before detailed partition planning starts; it does not
raise the 8 MiB diagnostic bound, recover missing proof, establish semantic
independence, or permit PASS. Evaluate and compare retain the original native
overflow receipt alongside this admission failure without invoking generation.


### Archive identity receipts during verifier recovery

The context builder retains `diagnostics.archive_inventory` and the same
`artifact_capture_inventory` in source coverage. Each enumerated artifact binds
repository, authenticated run/head, artifact ID and, when downloaded, raw archive
SHA256/byte count. Expired or budget-rejected artifacts stay unavailable. A read
failure does not remove the already enumerated identity.

Every eligible member after a character or extraction-byte stop is explicitly
unavailable with that stop reason; no enumerated member remains pending.
Archive extraction retains member occurrences in listing order, raw byte counts
and SHA256 for successfully read members, and separate unsupported, duplicate,
entry-bound, rendering-omitted and unavailable statuses. Duplicate names are not
passed to `unzip -p`, which would concatenate occurrences. Raw hashes describe
bytes before UTF-8 decoding or whitespace trimming; rendered text is not claimed
to be a lossless raw member copy. The expanded metadata ledger has a 4096-member
ceiling per archive within the existing bounded listing: its full listing digest,
total count and explicit incomplete suffix remain recorded. This ceiling blocks
completeness; it does not relax extraction or generation limits.

Native diagnostic byte-limit rejection also retains the original obligation
manifest and every known gap before range planning. None of these receipts proves
semantic independence, restores unavailable proof, authorizes provider PASS, or
resets cumulative archive/extraction limits. Source3820 still requires semantic
closure and complete original-proof/native acceptance on the existing key PR.


### Acceptance-bearing semantic comparison

Expanded compare uses a source-owned semantic rule registry, frozen configured
judge slots and a complete slot-by-package request matrix. Captured flags and
provider JSON cannot authorize decomposition or execution. Rules bind complete
governing hashes and raw capture identities. Unknown governing text retains an
all-input residual joint obligation; transitive dependencies, cycles and n-way
joint groups remain together. Byte ranges alone never establish independence.

Reviewed decompositions load only from `config/verifier_semantic_rules.json`
in the authoritative source checkout. Entries bind the complete capture/head,
governing hash and raw hashes, account for every byte exactly once, declare
shared-span joins and copy global governing clauses into each affected package. A join may name multiple shared spans; each member must declare exactly the same package owners, and every shared span must belong to a validated join.
Each closed package receives its complete dependency bytes, without the legacy
character-budget clipping. Unknown captures retain the all-input residual and
may remain over capacity; the registry never infers English independence.
The native matrix has a16-cell and20-minute bound. SDK clients are constructed
with zero retries, and the underlying SDK setting is verified before invocation.

All matrix requests must pass actual native input/output capacity preflight
before any generation. The runner binds request/response identities and count
receipts separately from provider text, with no fallback generation or schema
repair. Synthetic test receipts cannot establish native acceptance. Missing,
duplicate, malformed, untrusted or incomplete cells retain CONCERNS; a valid
configured FAIL survives incomplete siblings. Historical unavailable inputs and
global resource denials remain NON_PASS.

The comparison CLI emits a versioned semantic acceptance envelope. Expanded
semantic workflow admission authenticates that envelope with an ephemeral
32-byte runner key held outside provider input and uploaded artifacts. The key
is deleted when the comparison step ends; modified, unsigned or replayed JSON
cannot establish native acceptance. Admission cannot fall back to an
arm-only PASS when it is missing. Native execution and the complete original
proof still require actual observed evidence; helper tests alone do not satisfy
provider acceptance or campaign completion.


The generated Renovate ownership preset must be regenerated whenever managed
manifest paths change. Owner-excluded targets are removed before ownership
routing; the preset carries no path rules for them, including cached registration
entries. Manifest/compiler and generated-preset checks validate the same eligible
consumer contract.

Verifier input files are decoded from their exact UTF-8 bytes without universal
newline conversion. Semantic hashes, package inputs and capture inventories
retain CRLF, including line-ending-only changes. Snapshot recording rejects
byte changes between loading and recording even when normalized text matches.

Native conversation binding uses the REST review comment `html_url` browser permalink when present; GraphQL review comments supply the equivalent `url`. REST API endpoint URLs never become reviewer authority. The same durable inline request is reused after a transport failure, retaining its exact identity and task digest.

### Lossless verifier patch provenance

The verifier context can render only a bounded changed-code excerpt, while its
`verifier-pr-diff.patch` remains the captured full patch. Source coverage binds
that artifact to its UTF-8 byte count, SHA-256, and each changed-file span's
canonical offset and SHA-256. Capture admission treats a truncated or omitted
rendered changed-code record as complete only when the locally recorded raw
patch matches all of those bindings. Metadata alone never waives an obligation.

Git diff bytes must decode as strict UTF-8. Invalid bytes make the diff channel
unavailable and preserve the resulting capture gap; they are never
replacement-decoded, guessed as another encoding, or silently normalized. This
keeps raw identity and CRLF evidence intact without changing the existing patch
size or native provider bounds.

Artifact members use the same rule: their raw byte count and SHA-256 remain in
the archive ledger, but only strict UTF-8 text without NUL bytes is rendered.
Invalid UTF-8 and UTF-16/binary-looking members stay unavailable with their
raw provenance and retain the aggregate capture gap.


A successful fork attempt with missing, malformed, incomplete or duplicate evaluated-policy receipt metadata publishes a required failure status after the existing exact-head, attempt, base and policy checks. It replaces a stale same-head success instead of aborting before publication. A valid current direct guard verdict remains authoritative; a denied status write remains a delivery failure, never a claimed receipt.

Agents Guard reads its trusted base registry with at most three retryable API attempts. The direct publisher must replace any same-head prior success with failure if registry retrieval/type/parsing remains unavailable, without a success policy receipt. This is separate from evaluated-attempt metadata validation; current-head CI and native acceptance remain mandatory.

The privileged fork publisher also replaces prior success when registry evidence is unavailable, only after fresh PR/head/base/run/latest-attempt binding checks. Registry failure never grants success or bypasses a newer producer.
Verifier explicit-evidence labels also exclude an immediately preceding run URL when its own trailing predicate says it is/was not evidence (including Markdown links). Independently positive earlier URLs remain selected; historical comment bytes remain fully captured. See issue3820 positive-evidence-clauses native finding4289392041 proof.

A trailing negative evidence predicate binds its complete comma/and/or coordinated run-URL subject; it does not preserve an earlier URL merely because the predicate is plural. Independent earlier affirmative clauses remain selected.

Negative workflow-run references remain filtered from incidental fallback even when no explicit positive URL survives. Typed references retain their explicit union. Common introductory However/Separately/Instead/Also labels can start an independent positive declaration. Singular and bare/dash negative predicates bind the immediate URL; explicit plural are/were predicates bind coordinated URL subjects.

Negative run-URL predicates use the same referenced run identity for ordinary job/attempt/query/fragment links, retaining query-key underscores and filtering the negated run before incidental fallback.

No/not evidence predicates retain intervening word modifiers such as current, the current acceptance and valid standalone. Additive Not only/Not just/Not the only declarations remain positive. The same predicate classification filters incidental fallback.

If a prose source contains a negative evidence diagnostic, Markdown hard breaks do not restore its unlabelled historical links through incidental fallback. Independently positive declarations and typed references remain; actual-head discovery remains available. Negative URL subjects accept angle-autolink wrappers, including plural lists.

Markdown Evidence/Validation section labels bind following reference-only lines across blanks, including headings, bold labels, bullets, Markdown links, code spans and angle links. Narrative or a different heading closes inherited scope; historical negative diagnostics remain excluded. Source and identical consumer tests retain the original native4289793470 counterexample and independent positive/negative section controls.

Reference-only section lines normalize Markdown unordered -, + and * bullets, ordered N./N) markers, checked/unchecked task markers and quote prefixes before checking that no narrative remains. Native4289891467 causal list controls fail before the correction; full source/template suite155PASS afterward.

Markdown section labels and reference lines both normalize quote prefixes. Reference-only lines accept terminal punctuation without treating it as narrative. The finite cross-product covers plain/nested quotes, plain/heading/bold section labels, eight list/task styles, three link forms and four punctuation styles (864 combinations), each on source/template with and without an independent body anchor. Native4289922529/4289922535 controls are causal RED, full155test suite GREEN.

Fallback filtering is local to the negative diagnostic and its governed clause/reference. Incidental sibling links before/after independent diagnostic lines or labels survive; anaphoric This/That/It negative diagnoses exclude the immediately preceding unlabelled run reference, without erasing other links in the source. Native4289959546 original counterexample and same-line/clause-order controls are causal RED; full156source/template tests PASS. Explicit typed/positive selection and exact-head provenance remain unchanged.

Anaphoric diagnostic subjects permit bounded modifier/noun phrases between This/That/It/These/Those and the copula. Cross-line filtering removes the last governed unlabelled reference clause while retaining sibling clauses; the same local filter runs again so removal cannot restore an earlier negative reference. Native4290009208/4290009212 original combined sibling cases are RED; full156source/template tests PASS, including already-filtered preceding negatives.

Cross-line anaphoric diagnostics normalize unordered/ordered/task/quote prefixes. Local clauses retain independent comma-while/whereas/but/and siblings when excluding the governed historical run. Native4290041240/4290041250 causal RED and full156source/template PASS retained.

Evidence selection and incidental fallback share one clause classification with the same negative URL-subject spans and independent clause boundaries. Comma-and/or joins between URL subjects stay coordinated; independent non-URL clauses and while/whereas/but contrasts retain their own scope. Cross-line anaphoric cleanup consumes those same boundaries. Native4290073005 causal RED and the1072-case source/template anchored/unanchored coordination matrix are retained, with full157tests PASS. No typed-union, raw-comment, exact-head provenance or channel-completeness floor changes.

Coordinated negative subjects use shared descriptor-aware URL tokens and a bounded scan of separators, avoiding repeated regex partitions. Commas cannot be URL-token content; run/workflow-run descriptors are subject members, while colon-labelled descriptive evidence declarations reopen affirmative scope. Oversized32768-character prose lines make reference-scope/artifact completeness unavailable before classification; raw body/comments and typed evidence remain preserved. Native4290325535/4290325565, CodeRabbit4290327270, real earlier-head timeout and cap RED controls plus full160tests/16892coordination checks are retained.

### Stable canary refresh clock

Review-blocked canaries route each active synced-file finding to the latest
merged Workflows PR in that manifest source path's history, including when newer
changes were direct commits. The lookup paginates past direct commits; only a
path with no merged source PR falls back to a comment on its newest commit.
Existing authenticated-writer markers suppress duplicate comments on retries.
Each comment links the consumer thread; the original finding remains blocking.

Maint 71 counts stale producer observations independently of overlapping check
and review blockers. A bound review snapshot does not suppress the stale count:
an old review-blocked canary contributes to both `review_blocked` and `stale`.
Healthy green canaries and expected pre-seal Gate holds retain their existing
age exemptions.
An unreadable live default-branch tip does not erase known blocker counts or
the held plan from the summary. Refresh for that plan stays blocked, including
requests from its siblings, and the live-tip read error still fails the run.

Full-scope report refreshes retain the verified campaign source commit and pass
its expected plan ID to Maint 68. The in-loop stable refresh does the same
when the canary carries that sha256 plan and source, including when current
main has moved ahead; mixed campaign sources refuse before dispatch. An
immutable-identity block may request
`refresh-candidate-from-exact-plan` only with a complete full-scope campaign
tuple and a freshly authenticated candidate for the same compiled plan. Mixed
plan/source requests refuse before dispatch. A later same-payload Maint 68
success retires an older failure or cancellation, so that stale non-success
does not hold a new recovery key for the rest of the six-hour window. A
guarded success that skipped `Authorize canary payload mutation` is not that
delivery: it does not consume the recovery key. A non-success newer than every
authorizing success still holds. The refresh step persists
`canary_refresh.refresh_dispatched`, `held_plans`, and `drainable` in the merge
report after dispatch. It also emits a `candidate refresh receipt:` line in
the refresh step's logs and summary, binding those counts to `source_commit`
and `plan_id`. This line remains observable when the workflow uploaded its
report artifact before refresh; the earlier artifact lacks the new accounting.
A held or failed dispatch emits no success receipt. This receipt is not
production completion. Confirm the next Maint 71 run reaches the review/seal
path without an identity mismatch.

A canary row with no candidate PR (`candidate_pr_and_no_change_evidence_missing`,
for example after a subset or source-delta plan opened a candidate in only one
canary) has no native subject to derive a plan from. When every refresh row is of
that shape, Maint 71 requests one full, unfiltered canary run from the default
branch through the same refresh guard (debounce, active writer, unchanged digest)
and prints `candidate refresh: no candidate PR for <repos>`. Any other row without
an authenticated subject still fails with `canary_refresh_report_subject_unknown`.


Maint 71 uses `STALE_CANARY_HOURS = 6` against the producer's
`head_observed_at` to recover blocked or non-mergeable canaries. Green,
mergeable canaries follow the normal exact-head merge and campaign evidence
gates regardless of age. Maint 68 records the current UTC observation on a
successful verified unchanged-base/tree run too, preserving its review
lifecycle and head. This canary producer runs while promotion is held; it
does not require the promotion evidence it helps unblock. Comments do not
reset the clock. Maint 71 groups refresh reasons by plan, but dispatches at
most one configured-candidate refresh per invocation. A consumed recovery for
one canary's payload/head or live tip/head does not suppress a sibling's new
recovery key in that plan; active writers still hold the entire candidate set.
Full-scope refresh keeps
its existing **rendered delivery digest** identity across source SHAs.
The Maint 68 preparation guard hashes rendered delivery intent for **every registered
consumer**, not only the configured canaries, via
`scripts/consumer_sync/consumer_delivery_digest.py:render_payload`. A manifest entry whose
`include_repos` names only non-canary repositories still advances refresh when that
rendered payload changes.
When only non-canary repositories change (and no canary has an open candidate PR), Maint 68
switches to `phase=promote` scoped to those repositories, states that no canary receives the
files, supplies canary stand-in evidence from each canary's exact default-branch required
checks (unioning classic protection and all active rulesets across check runs and commit
statuses, failing closed on unreadable classic protection), and dispatches Maint 71 on the
narrowed `delivery` lane for that exact roster rather than widening back to a fleet `campaign`.
If a canary's required checks cannot be proven on its exact default-branch head, Maint 68 does
not accept weaker evidence and falls back to the standard `phase=canary` route (or holds on
unreadable protection policy). The skip notice prints two counts: repositories whose rendered
payload changed and repositories the run will deliver to.
`scripts/consumer_sync/consumer_delivery_digest.py:delivery_digest` hashes full delivery intent
for refresh, Maint 68 preparation, and the seal writer.
It hashes manifest copies at their consumer target paths, directory children,
repository inclusion/exclusion and create-only effects, removals, and the generated
status-file `.gitignore` block. Source SHA, descriptions and manifest comments
are absent from the payload identity. Consumer-local files remain outside this
intent digest; all integration, review, signature and exact-head gates still apply.
The seal stores the same helper's per-repository digest in
`review_evidence.delivery_digest`; changing main alone never rewrites that seal
or the immutable source/plan of the in-flight PR.

For full scope, digest renderer or Git snapshot failures print
`refresh: digest unavailable (<reason>); falling back to sha key` and use the
previous source-SHA decision, retaining active-writer and debounce protection.
This legacy fallback also applies to the full-scope Maint 68 preparation guard.

Source-delta refresh instead binds the exact compiled plan ID, scope, base SHA
and source commit. Maint 68 compiles and selects the plan before checking its
refresh guard; prior full-scope success cannot satisfy that scoped request.
The scoped renderer retains only the actual selected targets and their copy
policy, without turning unselected paths or the managed ignore block into
removals. Scoped recovery derives its tuple from the verified native generated
head and current delivery record, retaining the original base/source and
`cleanup_branches` value. Its `expected_plan_id` constraint is checked against
the actual compiler result before force or mutation admission. An unverified
or headerless legacy head cannot establish that tuple and remains held; it
is never silently converted into a full-scope request.

Scoped completion is read from the existing native Actions attempt, successful
prepare authorization and all selected consumer jobs, plus the retained
`sync-plan-and-prospective-diffs` artifact and its exact plan/scope/phase joins.
Skipped authorization with skipped consumer jobs is confirmed not started;
missing, expired, ambiguous or mismatched current-source evidence remains
unknown. Missing history for another source can be excluded only by a fresh
native attempt joined to the complete reviewed workflow bytes. No title or
caller JSON alone proves completion. Scoped execution never falls back to a
source-only key. A current rerun with prior attempts, or a historical rerun
whose latest attempt is merely not started, remains unknown until its prior
possible effects are reconciled; it cannot silently start another writer.
A later delivery to overlapping canaries invalidates an older completion,
including a positively source-bound other-source attempt whose effects are
unknown. Such an attempt does not complete the requested plan or globally
block a new request for the original plan. A later confirmed-not-started
attempt does not count as an overwrite. Expired current-source artifacts
remain an explicit recovery hold; retaining a compiled plan alone cannot
prove the earlier effects. Native receipt reads use the controller's existing
token-aware client with at most two outer retries and a 15-second timeout
per request, without discovering additional tokens.
Red, review-blocked and stale canaries remain eligible for one recovery per
payload and observed head even when the payload is unchanged. Recovery uses a
`refresh_key`; producer success alone never certifies consumer health.

A complete set of canaries with matching payloads prints
`refresh: skipped (delivery digest <d> unchanged since <sha>)` and preserves the
existing PR heads and review lifecycles. One already-current canary is not a
full-set delivery receipt: remaining missing or outdated candidates may still
receive the pinned payload. This does not release a protected sealed cycle in
any other canary, grant merge authority, or authorize rewriting an identical
head. Operator `force: true` bypasses this
payload guard, authorizes mutation, and prints
`refresh: forced (digest guard bypassed)`.
REST history metadata is collected across source SHAs (up to 100 pages, failing
closed on truncation), then receipts are read in execution-time order using
`run_started_at`, with `run_attempt` and run ID as tie breakers. Rerunning an older
run ID can therefore supersede a newer run's payload; historical successful
payloads cannot mask a later different delivery. Maint 68 marks guarded runs with
`guard=delivery-v1`; only a successful `Authorize canary payload mutation` step
counts as a full-scope delivery receipt, so a successful run that queued/skipped
its mutation cannot falsely claim delivery. Source-delta completion additionally
requires the exact native artifact binding and successful selected consumer jobs.
Scheduled and source-delta producers use the same guard before any consumer sync job. Guard code comes from the immutable workflow
ref; the rendered payload comes from the separately pinned source commit.

If payload content changes during an exact-head sealed cycle, Maint 71 compares
changed consumer targets with the complete canary diff (including rename origins
and deletions). Overlap can refresh immediately. Disjoint changes print
`refresh: queued (... wait_remaining_ms=<n>, clears at <iso>)` until the cycle merges, a fresh post-seal PR Gate fails,
or `CANARY_SEALED_REFRESH_WAIT_MS` (one hour) elapses. The seal timestamp is the
durable wait clock; successive main commits and observations do not reset it.
A pre-seal failure cannot release this hold. Behind/non-mergeable heads cannot
finish their cycle and may refresh immediately. A full-set producer waits for
all protected sealed canaries, even if another canary permits refresh.

A behind canary still adds its repository and current consumer default-branch
tip/head pair as a SHA-256 `refresh_key` (`drift=` in the title). The live branches
API supplies the tip, cached once per behind consumer per run. Unknown tip/head,
diff, configuration, or bounded history evidence fails closed. Active canary or
promotion writers hold refresh across all plans. Failed producer retries use
`CANARY_REFRESH_DEBOUNCE_MS` (six hours). One infrastructure failure per plan,
source, and candidate set does not. The guard classifies it from that run's
`actions.listJobsForWorkflowRunAttempt` jobs: `Prepare sync from manifest` failed
and no `Sync <repo>` job started (rate limit, or a runner or transport failure
before any consumer job), or every unsuccessful Sync job failed only at
`Create sync PR` after all earlier steps succeeded. A second consecutive
infrastructure failure for the same key keeps the six-hour debounce, as does
a consumer sync failure outside that exception. `canaryRefreshDiagnostics`
records each classified run as `infrastructure` or `consumer` without native
error text. A cancelled run whose jobs show no `Sync <repo>` job started, or
whose receipt says it never started, is not an attempt and never holds the
next refresh; the stable-writer queue replaces pending Maint 68 runs, and such
a run is reported as `cancelled_before_sync`.
Missing job evidence keeps the six-hour hold. Source-delta, dry-run, other-branch or
subset runs cannot supply full-set success. No canary uses `pulls.updateBranch`.
Producer success never substitutes for passing consumer CI, settled review,
valid signatures or an exact-head sealed Gate before promotion/merge.

No-change recovery retains the plan, source, and head in both the report and
evidence artifact so the promotion handoff can compare their immutable identity.
Promotion reports `promote: blocked <reason>; canaries green <n>/<m>; drainable <k>`
on one line. Green counts configured canaries with successful required checks
and zero active review threads; drainable counts their prepared/recovered,
identity-matching evidence rows. A promotion already active/completed, disabled
mutation, or exhausted retries has zero remaining drainable work in that run.
Completed promotion prints `promote: drained; canaries green <n>/<m>; drainable 0`.
Missing evidence prints `drainable UNKNOWN (unmeasurable)` rather than a measured zero.
A held promotion also prints `missing <k> (drainable <j>): <repo>=<status> ...`
for each canary without evidence. A canary counts as drainable only when its
report row shows a Gate run or rerun in flight (`drainable-by-rerun`,
`awaiting-gate`, or `checks_pending` as `awaiting-checks`). Otherwise it prints
`no-drain` with the Gate request's reason, or only the row's status.
A producer success alone never supplies these quantities or authorizes promotion.

Delivery-base refresh replays the same immutable promotion evidence through the
shared helper: all active-writer states are scanned independently of source SHA,
and exact-plan promotion runs are paginated. A named subset refreshes immediately
when the writer is free. Maint 68 keeps the original canary evidence and forwards
existing exact no-change evidence for untouched repositories to fleet reconciliation.
Recent full promotions hold another full replay for `CANARY_REFRESH_DEBOUNCE_MS`.
The hold reports its remaining time and repository count. Unreadable or truncated
history fails closed. Health 71 reports the native run history.

Upstream finding markers suppress duplicate comments only when authored by
the authenticated Maint 71 writer. When drained, the summary is
`canaries: red=0 review_blocked=0 stale=0 refresh_dispatched=0 held_plan=none drainable=0`.


### Incidental coverage database evidence

Automatic CI artifact discovery does not make every coverage database an
acceptance obligation. A safely named coverage.py SQLite sidecar that passes
bounded native ZIP extraction, SQLite format checks and an immutable read-only
stdlib SQLite structural check is classified as
`unrenderable_coverage_sqlite`, an availability limit. It is not rendered as
text or treated as proof of coverage results or completed acceptance criteria.
The optional probe uses the existing Python runtime without inherited
credentials; missing runtime, failed checks and timeouts retain the existing
unsupported-payload hold. Existing artifact, entry, extraction and prompt limits remain in
force. Unknown payloads, unsafe paths, duplicate members and corrupt archives
retain integrity failures.

Only an already optional evidence channel may omit this unavailable content.
Explicitly selected unrenderable members retain a hard
`required_member_unrenderable` failure, even when extraction produces no text
record. Required evidence channels remain blocked. Original Tasks and
acceptance criteria, including pending execution and publication proof, are
unchanged. This prospective classification does not change a retained
`UNVERIFIABLE_INPUT` result into a model judgment or grant closure authority.

### Scoped refresh refusal diagnostics

Maint 71 preflights every requested report subject before native API reads.
Absent or invalid PR/head identities emit `canary-refresh-subject-refusal` in
the log and step summary, with blocking counts, zero drainable requests, and
at most eight configured repository names and fixed refusal reasons. Unknown
repository text is omitted. The original refusal code remains unchanged; the
owner must recover the missing subjects without borrowing another candidate's
identity or treating this diagnostic as delivery evidence.

The content refresh guard and recovery controller emit `canary-refresh-diagnostics`
notices and step summaries for scoped requests. These identify the blocking native
run and attempt, source-owned refusal code, available plan/source identities and
whether the native source join succeeded. Inventory counts and at most eight
refusal rows are retained. Raw native error messages, artifact bodies and request
payloads are omitted. These diagnostics do not change admission: an unresolved
native receipt still holds mutation, and a diagnostic source identity is not a
replacement for the native receipt checks.

Historical refresh receipt refusals retain a bounded structured diagnostic:
reason code, native run/attempt/head, authenticated source identity when known,
plan identity when retained, and counts of held/no-start/possible-overwrite
receipts. The guard and recovery caller publish the same diagnostic without
raw API error text or artifact contents. Only eight receipt rows are printed;
the total and omitted counts remain explicit.

Three exact reviewed historical producer versions preserve the same resolved
source checkout. Their native source steps and complete workflow hashes may
prove that an unavailable receipt belongs to another source. The receipt stays
UNKNOWN and remains a possible-overwrite barrier; it does not complete the
requested scoped shipment. Known scheduled producers must have their exact
native auto/default-source/default-candidates shape, with source equal to the
native head. Arbitrary titles and unknown workflow versions grant no proof.

A separate narrow bootstrap no-start proof applies to the reviewed DAG whose
prepare job never received a runner: attempt one, explicit runner ID zero and
empty steps, complete matching terminal job inventory, every possible consumer
or reconciliation job unstarted, and no summary effect step executed. The
summary must retain its exact known native step/status profile, and the whole
native source tree must equal the audited historical commit (including the
cancelled local setup composite and its filesystem-only helper). The executed
report module must also match its reviewed pure source. No
artifacts may contradict bootstrap cancellation, and fresh native readback
must retain the same cancelled attempt. Missing fields, null/nonzero prepare
runner IDs, executed steps, changed attempts or unknown source remain UNKNOWN.
This proves no delivery started; it fabricates neither a plan tuple nor a
completed delivery. Older unknown effects are not discarded by age or merely
because a later workflow reported success.

### Fleet preparation held by exact-head review

A Maint 71 campaign report names the review blocker, its owner and ready peers
when the full-plan commit remains held. Maint 82 leaves the campaign queued
while review is open. After it reads the exact current PR head, live delivery
record and complete review clearance, it can wake the campaign once. Maint 71
then performs normal preparation, including any seal and exact-head Gate still
due. The wake leaves the full-plan commit authorization and all merge checks
in force.

### No-change qualification across campaign stages

Candidate qualification and campaign prepare, commit and re-entry use the same
no-change check predicate. When a required PR-only context is absent on a merged
default-head commit, the existing native merged-PR check proof applies only when
that exact merge commit and the checked PR head have the identical whole Git tree.
Each stage repeats the native check inventories and head/linkage reads. A present
failed, pending or unknown required context remains blocking. Generated delivery
PRs and their final merge guard continue to require their own exact-head checks;
this no-change fallback does not apply to them.

### Maint 71 inventory when REST is exhausted

Maint 71 retries PR inventory through the separately budgeted GraphQL interface
when REST reports primary rate-limit exhaustion after credential rotation. The
fallback paginates every open PR and retrieves the latest closed stable candidate
and delivery heads needed for recovery. It preserves exact PR/head/base identity,
author, lifecycle body and labels; an incomplete identity or label inventory is an
error, never an empty or ready result. Permission errors and secondary limits do
not invoke this fallback. Subsequent delivery operations retain their existing
required checks, source/plan bindings and merge guards; inventory fallback alone
does not authorize a merge or claim that REST-only operations are available.

## Reusing completed Gate job measurements

Health 85 refreshes the completed-run inventory daily, then reuses fully observed job snapshots for the exact repository, run ID, attempt, head SHA and update revision. Changed attempts/updates, incomplete jobs and invalid cache records require a fresh read. Failed reads never become successful measurements. The Actions cache retains completed snapshots even when another repository's measurement fails, reducing repeated job-list reads across daily runs. The ten-minute target and seven consecutive genuine daily measurements are unchanged.

## Idempotent sync branch cleanup

GitHub may delete a merged sync branch before Maint 71's explicit cleanup. On a delete 404/422, Maint 71 re-reads the ref and confirms repository access. Only a missing ref with accessible repository is reported as successful cleanup (`branch_deleted`, `already_absent: true`). An existing/protected ref, inaccessible repository or uncertain write remains a failure. Dry runs and all publication/merge gates retain their existing behavior.

## Starting a missing required Python matrix

When a generated delivery declares required Gate Python contexts that never started, a successful ordinary PR Gate can still have skipped its Python parent job. Maint 71 requests the supported exact-head `pr-00-gate.yml` dispatch with that PR number instead of repeatedly rerunning the same skipped PR event. It preserves the current source, plan, seal and all mandatory checks. An active PR Gate or an existing same-head dispatch is reused; a completed dispatch does not authorize merging while a required context remains absent. This recovery applies only to the declared `python ci ... / python X.Y` contexts, and keeps other missing requirements unchanged.

### Health85 sustained evidence

The existing daily Health85 workflow retains source-bound `daily_observations` in
`ci-time-budget:docs/reports/ci-budget.json`. `python -m scripts.health85_followup
--apply` evaluates seven genuine dated trailing-seven-day Gate p50s (<=600s),
confirms completed native run identities, records the same series on #4284, and
opens one ready evidence PR for #4501. Normal CI/review/closer guards deliver it.
The next daily invocation reconciles completed sources; its own in-progress run
cannot certify itself. Missing dates, failed reads, and over-target values remain
incomplete. Numeric history without native sources cannot qualify. The command
without `--apply` supports a bounded local report check and writes no GitHub state.
