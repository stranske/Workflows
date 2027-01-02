# Keepalive — Goals & Plumbing (Canonical Reference)

> **Audience:** Human maintainers and automation agents responsible for the keepalive workflow. Review this document **before** touching any keepalive logic or dispatch plumbing.

## Quick Navigation
- [Purpose & Scope](#purpose--scope)
- [Lifecycle Overview](#lifecycle-overview)
- [1. Activation Guardrails](#1-activation-guardrails)
- [2. Repeat Contract](#2-repeat-contract)
- [3. Run Cap Enforcement](#3-run-cap-enforcement)
- [4. Pause & Stop Controls](#4-pause--stop-controls)
- [5. No-Noise Policy](#5-no-noise-policy)
- [6. Instruction Prompt Contract](#6-instruction-prompt-contract)
- [7. Agent Routing](#7-agent-routing)
- [8. Capacity Mode Contract](#8-capacity-mode-contract)
- [9. Branch-Sync Gate](#9-branch-sync-gate)
- [10. Orchestrator Invariants](#10-orchestrator-invariants)
- [11. Restart & Success Conditions](#11-restart--success-conditions)
- [12. Issue Context & Status Summary](#12-issue-context--status-summary)
- [13. Progress Detection & Checkbox Reconciliation](#13-progress-detection--checkbox-reconciliation)
- [Appendix: Operator Checklist](#appendix-operator-checklist)

---

## Purpose & Scope

- **Purpose:** Maintain a safe, iterative loop where keepalive nudges an agent through small, verifiable increments on a PR until every acceptance criterion is complete—while guaranteeing predictable behaviour and safety rails.
- **Scope:** Activation requirements, dispatch plumbing, throttling, branch-sync guarantees, and shutdown rules for the GitHub PR keepalive workflow.
- **Applicability:** This contract covers the registry-driven CLI keepalive implementation for Codex, Claude, Cursor, Muse, Gemini, and future agents. The legacy UI connector-bot flow is documented separately in [`Keepalive_Approaches.md`](Keepalive_Approaches.md).
- **Non-goals:** Guidance for automation unrelated to keepalive.

---

## Lifecycle Overview

1. **Wake evaluation.** Gate completion, eligible label events, or a sweep/manual
   dispatch wake the [Workflows loop](../../.github/workflows/agents-keepalive-loop.yml)
   or [consumer Gate Followups](../../templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml).
2. **Admit the round.** [The evaluator](../../.github/scripts/keepalive_loop.js)
   checks the PR's labels, Gate result, task state and retry policy. The
   [runner dispatcher](../../scripts/runner_lib/__main__.py) checks the dispatch
   reservation before preflight checks credentials and records ownership.
3. **Run the selected worker.** The guarded `run-<agent>` job calls its reusable
   workflow with the selected runner profile and task appendix.
4. **Record evidence.** `finish` reconciles tasks, updates the Automated Status
   Summary, measures progress and records the runner completion. The
   [reporter](Observability_Contract.md#persistent-feedback) handles failed or
   cancelled attempts when the normal result is unavailable.
5. **Re-evaluate.** A push can produce a new Gate event, and the hourly sweep
   rechecks unchanged PRs. Completion, pause and retry rules determine the
   next action.

---

### Runner job plumbing

The Workflows repository’s `Agents Keepalive Loop` uses the keepalive chain
`evaluate` → isolated `acceptance-gates` → `preflight` (check credentials, mark
running, finalize authority) → `run-<agent>` → `finish`. The isolated acceptance
job consumes the plan from `evaluate` with read-only permissions and no secrets;
its result is downloaded by the privileged preflight job before marking running.
Preflight retains the dynamically selected environment, so credentials are checked
there after the isolated gate succeeds. This avoids a dependency cycle that would
result from moving the running transition into `evaluate`.

The consumer `Agents Gate Followups` hub uses `evaluate` → `preflight` (check
credentials and mark running) → `run-<agent>` → `finish`. Its unrelated autofix,
automerge, metrics and authority-release jobs retain their own lifecycles.
The contract limits each keepalive chain to four non-`run-*` jobs and four
`setup-api-client` calls. The root chain has four non-runner jobs and the consumer
has three. The consumer hub does not currently define an isolated acceptance job.

When many keepalive rounds pass without any task checkbox being ticked, the
loop dispatches another ordinary agent round and records the streak in the agent
prompt appendix (`rounds_without_task_completion`). Legacy saved state that still
records `last_action: review` from the retired progress-review branch is treated
as `run` on read.

The consumer Codex caller forwards `evaluateKeepaliveLoop`'s authenticated PR
`baseRef` through the evaluation step and job outputs to the reusable runner's
`base_ref` input. This preserves non-default PR bases on `workflow_dispatch`,
where the event has no pull-request base-ref fallback.

`finish` shares one checkout, Node setup and API-client setup. It reconciles tasks
and updates the Automated Status Summary before measuring productivity and
recording the dispatch completion. Its `always()` job condition preserves stop
and failure summaries; the completion steps independently use `always()`
and the original dispatch/runner predicates so summary failures cannot suppress
a matching completion. A failed productivity measurement still prevents recording.
The workflow names, reusable runner inputs, state fingerprint and authority
signing protocol remain unchanged.

The consumer autofix `metrics` job also acknowledges the reservation created by
`prepare`. Its completion step runs after metrics/artifact reporting, including
when artifact upload fails, and requires a dispatched, non-skipped worker and a
successful head-movement measurement. It records the actual workflow attempt;
the keepalive finish job cannot substitute for this independent autofix result.

The shared `.github/scripts/autofix_metrics.js` helper provides explicit
`head_observed` evidence and rejects fallback-only completion measurements before
the runner receipt is written. Its consumer copy is sync-managed. The consumer
`agents-81-gate-followups.yml` `metrics` job checks the helper out, and Collect
metrics calls `observeAutofixHead`, whose returned `head_observed`,
`head_sha_after`, `fix_applied` and `gate_result_after` fields are merged into
`metrics_json`. A failed or malformed PR lookup leaves `head_sha_after` empty and
`head_observed` false. A valid PR head remains observed if subsequent Gate
telemetry or label cleanup fails. Record autofix completion runs only when
`steps.collect.outputs.head_observed == 'true'`, and reads its validated
head/productivity/exit values from the helper's CLI.

The `runner_lib record-completion` CLI also checks the existing `METRICS_JSON`
environment variable before accessing receipt storage: it requires boolean
`head_observed: true` bound to the reserved `head_sha_before`, a valid measured
head, and consistent fix/result values. The command-line head, productivity,
and exit status must match that measurement. Missing or inconsistent evidence,
malformed JSON and fallback-only metrics fail without writing a receipt or
spending an unproductive retry. Callers without `METRICS_JSON` retain their
existing completion contract.

For a historical successful autofix on an already merged PR, run
`python -m scripts.reconcile_runner_completion --repo OWNER/REPO --run-id ID --report`.
The read-only report validates the native workflow/attempt, terminal worker,
digest-bound metrics archive and original reservation. `--apply` appends an
immutable receipt with the original worker completion time and a separately
identified observer. It never impersonates the source workflow, overwrites a
newer reservation, or releases an open PR's writer. Retries reuse the receipt.
This historical acknowledgment proves terminal execution, not that an old head
survived a later rebase or supplied the delivered changes. Missing or ambiguous
evidence fails closed and remains available for evidence-based reconciliation.

## 1. Activation Guardrails

An ordinary implementation round requires these conditions:

1. **PR opt-in:** The PR carries both an `agent:*` routing label (for example, `agent:codex` or `agent:claude`) and `agents:keepalive`.
2. **Gate green:** The Gate workflow for the current head SHA completed successfully.
3. **Tasks present:** The PR body contains unchecked actionable tasks, including visible checkboxes outside the Automated Status Summary.

The evaluator separately admits bounded Gate-fix work, authorized retry paths,
and acceptance verification for a complete checklist. For example, a cancelled
Gate normally waits for a recheck, while a classified rate-limit cancellation
or a permitted forced retry can run with tasks remaining. See
[the implemented decision branches](../../.github/scripts/keepalive_loop.js).
>
> **Root workflow-run filter:** The root keepalive loop rejects push-triggered Gate runs at the job condition before runner allocation. Pull-request and manually dispatched Gate runs remain eligible even when GitHub omits the `pull_requests` association, because `evaluateKeepaliveLoop` can recover the open PR from the run head SHA.
>
> **Multi-Agent Note:** The `agent:*` label determines which agent workflow runs. See [`MULTI_AGENT_ROUTING.md`](MULTI_AGENT_ROUTING.md) for details.

### Periodic re-evaluation (keepalive sweep)

Eligible-but-idle PRs must be re-evaluated even when no Gate completion or label event fires. The hourly `agents-keepalive-sweep.yml` workflow selects every open non-draft PR carrying both an `agent:*` routing label and `agents:keepalive`, then dispatches the PR's registered evaluation workflow:

| Mode | `vars.USE_CONSOLIDATED_WORKFLOWS` | Sweep job | Loop dispatched |
|------|-----------------------------------|-----------|-----------------|
| **Root Workflows repo** | `!= 'true'` (default) | `sweep` | `agents-keepalive-loop.yml` |
| **Consumer consolidated** | `== 'true'` | `sweep_consolidated` | `agents-81-gate-followups.yml` |
| **Consumer non-consolidated** | `!= 'true'` or unset | `sweep_nonconsolidated` | `agents-81-gate-followups.yml` |

To trace a sweep, inspect the dispatched run in the PR's repository. The [Workflows sweep](../../.github/workflows/agents-keepalive-sweep.yml) calls its keepalive loop directly. Both jobs in the [consumer sweep](../../templates/consumer-repo/.github/workflows/agents-keepalive-sweep.yml) dispatch Gate Followups, which evaluates keepalive eligibility. The sweep sends `sweep_recheck=true` and `force_retry=false` for an ordinary
recheck, bypassing state debounce while retaining the evaluator and dispatcher
guards. The consumer template's `name_mode` job shows which sweep path is
active. In a consumer without consolidated mode, `evaluate` can run on manual
dispatch, including a sweep dispatch. Automatic Gate/label wakeups require
`USE_CONSOLIDATED_WORKFLOWS=true`.

`agent:auto` delegation policy reads capacity on **keepalive ticks** ([label policy](../LABELS.md)); those ticks come from the sweep jobs above in each mode, not from a silent workflow skip.

---

## 2. Repeat Contract

Before the next agent run:

- Re-validate the activation guardrails.
- Confirm the concurrent run cap is still available (see Section 3).
- Check failure tracking—after repeated failures, pause the current strategy and
  route automation recovery; do not infer a human requirement.

If any requirement fails, keepalive stays silent—no PR comments. Operators may record the skip reason in run summaries only.

---

## 3. Run Cap Enforcement

- **Default limit:** Maximum of **1** concurrent agent run per PR.
- **Label override:** Respect `agents:max-runs:<K>` when present (integer 1–5); `agents:max-runs:0` is an explicit hold.
- **Enforcement:** Dispatch only when the count of in-progress runs is `< K`. If at cap, exit quietly after updating the run summary.
- **Round budget:** The loop enforces `max_iterations` as the ordinary per-PR round budget. The default is 12 rounds unless overridden by keepalive config.
- **Budget exhaustion:** When the current iteration reaches `max_iterations`, keepalive stops that dispatch strategy, records reason `round-budget-exhausted`, and dispatches one forced recovery lease. The durable state records that lease as issued and consumes it only after an agent runner actually starts and returns a real result. Skipped or cancelled runners, preflight-only failures, temporary operator guards, and failed direct dispatches defer the same lease for a later direct retry. Later ordinary events cannot mint a second lease for the same terminal reason and budget. Raising the budget or making later ordinary progress resets that boundary; the forced run itself may cross the persisted budget once and cannot recursively dispatch itself.

---

## 4. Pause & Stop Controls

- Removing the `agent:*` label halts new dispatches until a label is re-applied and all guardrails pass again.
- `agents:paused`, `needs-human`, and `agents:max-runs:0` block hosted worker
  admission. The evaluator also yields to `agents:local-loop` when the
  [local loop owns the PR](../ops/LOCAL_LANES.md). To return it to hosted
  Keepalive, the local writer adds `agents:keepalive` and `autofix`, then removes
  `agents:local-loop`. With `agents:keepalive` present, the Workflows job guard
  looks for an `agent:` prefix in the label list. A control label can wake
  `evaluate`; a worker requires an eligible routing label, such as `agent:codex`.
  In a consolidated consumer the PR Event Hub dispatches Gate Followups for an open,
  same-repository PR carrying `agents:keepalive`, with `force_retry=false`.
  The evaluator still checks current ownership, head and duplicate work.
  [Source and receiving jobs](../ci/WORKFLOW_SYSTEM.md#issue-intake-pr-events-and-keepalive)
- Every non-transient run/fix failure records automation-owned retry state and explicitly dispatches a bounded retry while below the failure threshold. Below the threshold, that automatic `force_retry=true` retry preserves the same-head, same-agent `agent-run-failed` count so persistent failures accumulate to the threshold instead of resetting. If direct dispatch fails, the durable lease is deferred for the hourly sweep to retry directly; automation does not add a sticky `agent:retry` label.
- After repeated failures (default: 3), the loop pauses the current strategy and dispatches one non-recursive forced recovery lease. While paused at the failure threshold, ordinary Gate wakeups (including verification and scope-enforcement paths targeting the same head and resolved execution agent) evaluate to `wait` / `failure-threshold` and preserve the failure count across transient waits until one of four releases clears the stored counter: a forced retry (`agent:retry` or `workflow_dispatch` with `force_retry=true` in the root loop and in consolidated consumers, where the label also needs `agents:keepalive`; only `workflow_dispatch` of `agents-81-gate-followups.yml` with `force_retry=true` in non-consolidated consumers), that one issued recovery lease (retried by the existing hourly sweep on `wait` / `failure-threshold` if deferred), a new PR head commit, or an execution-agent change. A complete-but-failing Gate uses that lease for one real fix attempt even when its ordinary Gate-fix budget is exhausted; after the forced run consumes the lease, the hourly keepalive sweep owns the next recovery review without minting a second lease.
- A possible access or authority boundary adds `agent:needs-attention` with an immediately due independent challenge. Durable state extracts only a closed allowlist of facts: a credential named by the routed agent's registry-backed `required_secrets` or the registry's shared authority list, a finite permission target, and HTTP 401/403. Its fingerprint and human action are derived only from those facts; arbitrary runner text is never copied or persisted. Every hourly sweep wakeup bypasses state debounce so an unchanged zero-commit round is re-evaluated, while ordinary wakeups retain completed-runner debounce. Both the root and consolidated consumer lanes require a dedicated keepalive or Workflows App token to write the final summary. The root lane also requires one to mark an agent running; the consumer mark-running step additionally accepts an identity-checked `ACTIONS_BOT_PAT` or `SERVICE_BOT_PAT`. Every keepalive reader selects durable state only from a marked summary comment authored by `stranske-keepalive[bot]`, `agents-workflows-bot[bot]`, the identity-checked PAT fallbacks `stranske` and `stranske-automation-bot`, or the migration-only legacy `github-actions[bot]` writer; an arbitrary later commenter cannot replace the preceding trusted state. If a selected App finds a summary from the known legacy writer or the other dedicated App, it migrates the parsed state to a newly created App-owned comment instead of editing the old marker in place, because GitHub preserves the original author. The sweep signs a v2 claim over the current authoritative challenge generation, exact fingerprint and due/expiry times, PR head, repository/PR, nonce, and sweep run/attempt. A matching claim may bypass runner debounce only after a conditional, PR-wide single-use receipt is persisted on `keepalive-authority-state`. Generic retries, old envelopes, and other workflows sharing `github-actions[bot]` cannot consume or confirm the challenge. Missing signing material permits an ordinary recheck without a challenge claim; a supplied invalid claim or unavailable ledger denies the challenge path. A green recheck clears the challenge. Only the signed sweep-selected projection failing again may record its allowlisted credential or permission remedy before replacing `agent:needs-attention` with `needs-human`; a different auth failure starts a new automation-owned challenge that the next sweep can evaluate. The reviewed-repo controller challenges confirmed holds again after 24 hours.
- Agent delegation treats two consecutive zero-progress rounds as stalled. Commit churn is not progress unless it advances checklist state or reaches a green Gate.
- On an `agent:auto` PR with no recorded current agent, `decideNextAgent` first honors an available co-present concrete `agent:<name>` label. Without one, it may consult the Orchestrator route-weights export for the first choice. When an `agent:auto` PR later stalls and switches agents, it may consult the same export (`ROUTE_WEIGHTS_URL`, defaulting to the `exports/route-weights` branch JSON documented in `stranske/Orchestrator`). Any fetch/parse/staleness or insufficient-evidence result falls back to today's static preference without blocking keepalive.

**To resume after failure:**
1. Investigate the failure reason in the keepalive summary comment
2. Route a concrete automation recovery and record its worker
3. Fix the code, prompt, CI, routing, or task decomposition
4. Trigger a forced retry (`agent:retry` or `workflow_dispatch` with `force_retry=true` in the root loop and in consolidated consumers, where the label also needs `agents:keepalive`; only `workflow_dispatch` of `agents-81-gate-followups.yml` with `force_retry=true` in non-consolidated consumers); the next Gate pass will restart the loop

Do not edit the state marker manually. Use the supported `agent:retry` or workflow-dispatch recheck; the dedicated keepalive app then updates or clears the bot-owned recovery state.

---

### Authority challenge ledger (v2)

The dedicated `keepalive-authority-state` branch stores `.github/keepalive-authority/<PR>.json` for each PR and an immutable `.github/keepalive-authority-attempts/<sha256(owner-attempt)>.json` locator for each prepared attempt. The first challenge generation is initialized from the repository default branch by a workflow using a dedicated App token with `contents: write`; the workflow token remains read-only. The locator is created before the conditional PR-ledger preparation (an existing or conflicting one is read and compared) and read back before the grant; it binds the repository, exact attempt, PR, generation, receipt ID, claim digest, provider and head. A conflicting locator denies preparation, and a released attempt cannot prepare again; a new originating attempt is required. The PR ledger, not the locator, remains grant authority. Each generation records its originating PR head as well as the boundary fingerprint, canonical due/expiry times, monotonic revision, and at most one receipt naming the downstream workflow attempt and provider. Sweep signing, preparation, consumption, and confirmation all require that same head. Legacy records without an originating head are readable only for fail-closed migration and cannot be signed or consumed as current authority.

Each update supplies the previous file SHA to the Contents API. The runner conditionally changes `available` to non-authorizing `prepared`, writes and rereads its attempt-bound primary reservation, then conditionally changes `prepared` to `consumed`. A definite reservation refusal may conditionally release only the same preparation before any grant exists. The runner may retry that release after a lost response only for the same head, claim, provider, owner attempt, and recorded preflight failure; the ledger retains the released receipt as idempotency evidence and rejects a replacement preparation. If preparation persisted but its response or later reservation read was lost, initialization may reap it only after expiry and exact validation of the persisted claim, immutable attempt index, current head, automation label, and absence of a hard human blocker. The conditional ledger SHA decides a race with finalization: a preparation that became consumed cannot be released. A conflicting or ambiguous preparation/consumption write grants no run; a consumed receipt is never refunded without positive evidence that its worker did not start. A confirmed receipt cannot be reopened because a hard label disappeared. Ordinary runner completions never write this ledger. Missing or malformed state fails closed, and summary comments or labels cannot restore authority. The owner attempt must have actually started a worker before receipt-backed confirmation may apply `needs-human`. A crash after consumption may leave zero executions, so the guarantee is at most one grant rather than exactly-once execution.

PR head and labels live outside the authority ledger, so their reads and ledger writes cannot form one transaction. After consumption, the consumer rechecks the PR and its reservation and denies a grant if the head, routing labels, or attempt binding changed. Confirmation checks the PR before and after its ledger write. An unavailable read or stale head preserves the existing receipt and hard label for reconciliation; it never rotates confirmed state into fresh execution authority or removes `needs-human`. A fresh same-head read may rotate only when the hard label is already absent. These checks narrow the cross-resource race without claiming atomicity against later PR metadata changes. The original worker attempt retries confirmation once against the same consumed receipt after an ambiguous read or conditional write. That retry cannot grant another execution or remove the hard label.

After a failed or cancelled originating run, the workflow-run reporter reads that run's exact job attempt and the agent registry from that run's exact head commit. A worker step that actually entered is treated as started; a fully terminal skipped worker path is positively not-started; incomplete jobs, API errors, missing job evidence, or unavailable originating registry are unknown. Unknown evidence fails the reporter before summary or fingerprint persistence so a retry remains possible. One unknown is not a failure: when the exact originating attempt (same run ID, attempt and head) is completed with conclusion `cancelled` and its complete jobs listing is empty, it was cancelled before any job existed, as burst label events do to pending runs. The reporter records a not-applicable notice and stops, because every receipt preparation and `running` write happens inside a job. A job of any kind, any other conclusion, a mismatched identity, or an unreadable attempt or job list keeps the failure (`getCancelledBeforeStartEvidence` in `keepalive_worker_evidence.js`). Only the not-started case may reconcile the matching receipt and owner attempt independently of summary `running` state or a fresh authority-failure classification. A prepared receipt can then be released and an unconfirmed consumed receipt can be reopened after a same-head PR read; confirmed receipts remain spent. A retry of an already reopened receipt revalidates the immutable attempt index, exact PR head, soft attention label, and absence of `needs-human` before returning success. If its 24-hour window expired, the retry conditionally rotates the generation and retains the original plus recent recovered generations as bounded lineage; summary projection accepts only that receipt-bound recovered lineage. A fresh preparation clears the lineage so a different attempt cannot inherit it. The reporter's consumed-receipt primitive requires non-start proof, so an ordinary summary or confirmation caller cannot bypass this boundary. Expired initialization is a separate preparation-only recovery: because `prepared` has not granted execution, exact claim/index and PR-state validation plus the conditional SHA are sufficient, while any consumed or conflicting state stays fail-closed. The reporter then projects the settled generation, due/expiry times, and non-running status to a matching trusted summary; retrying a lost projection response is idempotent. A running summary is bound to its exact repository, run ID, and run attempt, so a delayed reporter cannot clear a newer run that happens to share the same generation. Immediately before projection, the reporter re-reads the authoritative ledger and treats any changed or non-available settled receipt as superseded without falling through to the ordinary summary writer. A sweep-triggered run may have no webhook PR association; the reporter reads the exact attempt locator directly and verifies the receipt ID and bindings in the authoritative PR ledger without scanning historical PRs. Missing, conflicting or uncertain lookup fails explicitly for owner reconciliation rather than asserting no worker executed. Associated runs use their known PR directly. Consumer fingerprinting includes run ID and attempt so a rerun cannot be skipped as identical to its predecessor. A missing or inconclusive job read never refunds consumed authority.

Reporter concurrency is only a mutual-exclusion boundary; GitHub may replace an older pending job when several runs share one group. Every reporter wake therefore reconciles the PR ledger's current `receipt`, `released_receipt`, and `recovered_receipt` obligations before handling its triggering event. Each owner attempt is verified through its immutable index, exact run attempt, originating-head registry, and exact worker evidence. The hourly sweep independently dispatches a PR-bound reporter replay before ordinary keepalive evaluation, so a cancelled last reporter or a crash before projection does not require another producer completion. Replay is bounded to three ledger rereads. Only when a ledger is missing, it scans the immutable attempt-index directory from a pinned commit using complete non-recursive trees and SHA-bound blobs to prove whether the PR has any prior attempts; truncated trees, unreadable blobs, or invalid indexes fail closed. Replay does not scan historical indexes for other purposes. It resolves the authority branch to one commit, walks complete non-recursive trees to the PR path, and treats the path's verified absence from that pinned snapshot as a potential no-op. Every tree entry and every present receipt must be structurally valid and repository-bound before absence or replay can be concluded. A confirmed missing ledger is only accepted as a successful no-op after verifying the PR has no attempt indexes (i.e., it is ordinary); a PR with attempt indexes fails closed to prevent silently abandoning reconciliation for one that previously entered the challenge path. A branch that is proven absent means no ledger and no attempt indexes, as in a repository that has never run the challenge path. A GET-ref 404 counts as that proof only when a successful `git/matching-refs` listing contains no exact `refs/heads/keepalive-authority-state`. An inaccessible branch, a 404 that cannot be proven to mean absence, and a missing commit, tree or present blob all fail closed instead of impersonating absence. So does a truncated or malformed tree. A receipt whose exact indexed workflow attempt is still queued or running returns `deferred-active-attempt` without worker-evidence reads, reconciliation, projection, or state writes. Missing runs, unknown worker evidence, unsupported run states, changed heads, hard human holds, inaccessible storage, and an `uncertain` reconciliation fail the replay rather than completing successfully. Consumer fingerprint debounce cannot suppress this manual replay path. The guarantee is eventual reconciliation of current ledger obligations, not an audit acknowledgment for every superseded historical completion.

A target-resolution failure publishes an attributed diagnostic in the reporter run's
job summary before marking resolution failed. It names the repository, originating
run ID/attempt, conclusion, event, head and lookup failure. The resolver's `outcome`
output distinguishes `unresolved` (failed upstream run), `invalid-input` (manual
replay input), `resolved`, and `no-report-needed`. An unresolved target leaves the
PR lock empty, so no writer token or PR-state mutation is permitted. The workflow
remains red; a summary is reporting evidence, not successful PR reconciliation.
If writing the summary itself fails, the error annotation and original resolution
failure remain visible. Unassociated non-dispatch / non-producer failures also
publish the full attribution and remain red with `outcome=unresolved`; a targetless
classifier skip cannot waive this reporter contract. Successful/skipped upstream
runs still skip the resolver. Recover the verified target and retry the
reporter; do not guess a PR from a branch or display title that lacks the existing
classification contract.

[Issue #3839 reporter acceptance](../evidence/issue-3839-reporter/README.md)
retains the named failure and restoration proofs. Run its historical replay
from a disposable checkout at `1cefedd44b599645a78b7b1035fe57cf33345c67`
so the script has the exact workflow guard it mutates.

The [PR #3841 conflict-recovery receipts](https://github.com/stranske/Workflows/tree/1cefedd44b599645a78b7b1035fe57cf33345c67/docs/evidence/issue-3839/closer-conflicts-20261011)
record the original YAML conflict-marker failure and recovery checks. Recover all
seven original files, including the empty actionlint log, from a Workflows clone.

```bash
scratch=$(mktemp -d)
git archive 1cefedd44b599645a78b7b1035fe57cf33345c67 docs/evidence/issue-3839/closer-conflicts-20261011 > "$scratch/receipts.tar" &&
  tar -xf "$scratch/receipts.tar" -C "$scratch"
```

Reporter mutation is serialized by the resolved PR, including for unassociated
`workflow_dispatch` runs. A read-only resolver job classifies the originating
attempt and derives the PR lock before the reporter job can mint writer tokens,
compare or persist fingerprints, reconcile the ledger, or update summaries.
The ordinary-title PR output remains separate from the lock target: an
immutable-index authority run still performs its ledger-bound lookup inside the
reporter, retaining the authoritative head SHA. Failure to resolve a positive
PR number denies the mutating job; a per-run-ID lock is not an acceptable
fallback.

During migration, an expired v2 `prepared` record created before
`prepared_claim` and the immutable attempt index existed may be released only
after fresh open-PR, exact-head, automation-attention, and no-human-blocker
checks. The initializer reads the immutable index, or backfills it from the
persisted receipt (rereading it if that write fails), rechecks the unchanged prepared ledger, and uses the
conditional ledger SHA to rotate it into a fresh available window while
retaining the released receipt and generation lineage. A present but invalid
modern claim, conflicting or unreadable index, unavailable PR evidence, or any
`consumed` or `confirmed` receipt stays fail-closed. Expiry enables this bounded
inspection; expiry alone never grants or refunds authority.

## 5. No-Noise Policy

Read skip reasons in the Actions run and use the marked Automated Status Summary
for durable PR state. For an unlabelled PR without existing keepalive state,
the summary helper suppresses the missing-agent comment and emits metrics only.
An already tracked PR can receive an updated status summary when a round waits
or stops.

---

## 6. Instruction Prompt Contract

When running is allowed:

1. **Task injection:** The prompt includes an appendix with explicitly extracted Scope, Tasks, and Acceptance Criteria from the PR body.
2. **Agent-agnostic prompt:** The base prompt (`.github/codex/prompts/keepalive_next_task.md`) is agent-agnostic—no `@codex` or agent mentions.
3. **Progress tracking:** The appendix includes progress count (e.g., "3/10 tasks complete, 7 remaining").

Example prompt appendix:
```markdown
---
## PR Tasks and Acceptance Criteria

**Progress:** 3/10 tasks complete, 7 remaining

### Scope
Add visibility for CLI agent iterations in the PR body.

### Tasks
Complete these in order. Mark checkbox done ONLY after implementation is verified:

- [x] Add output for `final-message` from the agent action
- [ ] Write iteration summary to GITHUB_STEP_SUMMARY
- [ ] Create new section in PR body for CLI Codex status
...

### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] CLI agent iterations are visible in the PR body
...
---
```

---

## 7. Agent Routing

The keepalive loop routes to agent workflows through `.github/agents/registry.yml` and the shared `agent_registry.js` helpers. Do not hard-code provider names in new orchestration logic unless the code is inside that provider's runner workflow.

| Label | Agent | Workflow |
|-------|-------|----------|
| `agent:codex` | Codex CLI | `reusable-codex-run.yml` |
| `agent:claude` | Claude CLI | `reusable-claude-run.yml` |
| `agent:cursor` | Cursor | `reusable-cursor-run.yml` (root and consumer Gate-followups) |
| `agent:muse` | Muse | `reusable-muse-run.yml` (root and consumer Gate-followups) |
| `agent:gemini` | Gemini | `reusable-gemini-run.yml` (root and consumer Gate-followups) |

The registry supplies the selected execution profile, including the requested Codex model and fallback. See [`MULTI_AGENT_ROUTING.md`](MULTI_AGENT_ROUTING.md) and [`../guides/ADD_NEW_AGENT.md`](../guides/ADD_NEW_AGENT.md) for implementation details and how to add new agents.

---

## 8. Capacity Mode Contract

Capacity mode is a phased operator contract for recording whether automation can safely continue. It is not a universal hard blocker; adopt it first in workflows and workloops that already have a durable state surface such as PR comments, issue markers, run summaries, or metrics artifacts.

Use these values when recording mode:

| Mode | Meaning | Required state fields |
|------|---------|-----------------------|
| `normal` | API quota, auth, and local workspace are sufficient for the next action. | Next action and current owner. |
| `graphql-only` | REST is constrained, but known-safe GraphQL reads or writes remain available. | Quota snapshot, blocked REST command, next GraphQL-safe action. |
| `local-only` | Remote writes are unsafe or unavailable, but local validation can continue. | Blocked remote command, local checks to run, next remote retry condition. |
| `blocked-on-auth` | Required token or agent credential is missing, expired, or lacks scope. | Missing credential/scope, failing command, required human action. |
| `blocked-on-rate-reset` | API quota is exhausted or below the workflow's safety threshold. | Quota snapshot, reset time when known, next safe action after reset. |

When a workflow or automation records a non-`normal` mode, include the exact command or API operation that was blocked, any relevant reset time, and the next safe action. Do not assume GraphQL writes are safe unless that workflow already has a tested GraphQL path.

---

## 9. Branch-Sync Gate

The hosted worker publishes changes through its reusable runner. In `finish`,
`Measure runner productivity` compares the reserved head with the current PR
head and records checklist progress. A new head will need its own Gate
evidence; an unchanged head can still be re-evaluated by the hourly sweep.
When the head is unreadable, completion recording waits for reliable evidence.

A comment-command recovery uses [`keepalive_post_work.js`](../../.github/scripts/keepalive_post_work.js)
via the [dispatch handler](../../.github/workflows/agents-keepalive-dispatch-handler.yml).
Read its `SYNC:` line and re-fetch the current PR head after remediation.
If it applies `agents:sync-required`, resolve the recorded branch failure
and verify a fresh Gate result on the resulting head.

---

## 10. Orchestrator Invariants

- **Concurrency:** Workflows uses `keepalive-<PR>` and the consumer uses `agents-gate-followups-<PR>`, both with `cancel-in-progress: false`. Unbound events fall back to their run ID. The runner reservation supplies a separate writer check.
- **Explicit bails:** For early exits (missing preconditions, run cap reached, Gate not green), write a one-line reason to the run summary.
- **Summary comment:** Update the keepalive summary comment with iteration status, agent output preview, and failure tracking.

---

## 11. Restart & Success Conditions

- Removing and re-applying the `agent:*` label restarts the workflow once the activation guardrails pass again.
- To reset failure count: do not edit the state marker manually—apply `agent:retry` (in the root loop, or on a consolidated consumer PR carrying `agents:keepalive`) or run a `workflow_dispatch` recheck with `force_retry=true` (any topology; required in non-consolidated consumers); the dedicated keepalive App then resets or clears the bot-owned failure state.
- Keepalive stands down when **all acceptance criteria are checked complete**. A complete checklist still needs a successful Gate and any required acceptance verification before ordinary keepalive completes.

For callers that enable deterministic acceptance gates, checked criteria also require
passing command results for the current head and extracted command set. The Python
extractor preserves a pinned interpreter's authored text in `original_command`
alongside the normalized executable `command`, including in execution and setup-failure
results. Checkbox reconciliation matches either form, so a failed normalized gate
unchecks the criterion that names the author's interpreter path or version.
Result lookup also retains authored-command identity when multiple commands in one
criterion normalize to the same executable command. A passing result for one cannot
mask another's failure or missing result. Older results without `original_command`
keep their existing command-and-criterion matching.
The extractor runs asynchronously with a 30-second timeout so the loop can continue
servicing subprocess input and output. A missing interpreter, failed extraction,
or invalid JSON rejects the plan; it never establishes an empty, passing gate set.
Gate preparation and PR commands run in a separate `acceptance-gates` job with
read-only contents permission, no secrets, no API-client setup and no persisted
checkout credentials. Only its results artifact reaches the privileged
`preflight` job. Child processes inherit an explicit environment allowlist;
output retains at most 40 lines and 2 KiB per command, with 8 KiB total.
A changed head or command set skips stale result persistence with a warning;
the next evaluation requires fresh evidence before completion.


### Post-merge verification and source closure

Post-merge acceptance-command jobs allocate plan and result control files in a
unique temporary directory under `RUNNER_TEMP`. Each invocation reads its own
results before retiring those control files; the combined `closure-results.json`
remains available for the normal artifact upload. Parallel jobs and tests never
share fixed `/tmp/closure-*` paths. This isolation does not change command
failure handling, receipt identity, or the credential allowlist.

The verifier preserves the authoritative full patch instead of clipping the
context at 300,000 characters. Standard evaluate and compare review whole file
patches in successive requests using the named `VERIFIER_DIFF_BUDGET_TOKENS`
budget (16,000 tokens, using the existing four-character token estimate). Each
request retains the acceptance sources. At most `MAX_REVIEW_CHUNKS` (64) file
requests plus one global acceptance reconciliation are planned per provider. A text file larger than the budget is sent whole
in its own request. Binary input, an unknown
file inventory, or exhausted capacity remains explicitly unreviewed; no partial
file is silently counted as reviewed. Expanded semantic verification retains its
independent native-capacity and acceptance rules.

An expressly cited historical CI baseline is not current-revision evidence.
The collector may retain it only when the citation identifies a same-repository
run as historical, baseline, or provenance material through an affirmative role
declaration followed by a direct run citation (optionally its immutable success
measurement), or a direct `run is/was/remains/serves as a historical baseline`
assertion under an evidence/validation or historical heading. The existing
`coverage evidence remains CI run` measurement citation is also supported.
Unknown qualifications, negated, uncertain and quoted/example role mentions do
not establish that role; a positive heading never overrides qualified prose. The retained sources must cite a
distinct owning PR, and GitHub's commit-to-PR association plus the merged PR's
exact head/merge authenticate that ownership. A run's explicit PR association
must agree; when absent, the native commit association must identify a unique
owner before considering the authored citation. The run must be a completed
`pull_request` attempt in that repository. Ambiguous, incomplete, wrong-owner or
unavailable provenance still fails closed. Retained artifact records, capture
inventory, source coverage and the prompt identify `historical-baseline` and its
immutable owning PR/run binding. This role grants neither current-code proof nor
acceptance PASS; artifact expiry, extraction limits and retrieval failures keep
their existing honest statuses and required/optional evidence policy. An ordinary
current-revision citation with a mismatched head is not promoted to a baseline.

Gate job log rows in a PR conversation comment with matching GitHub publisher,
PR identity, and generated summary markers are incidental CI navigation.
Comment capture retains the full text, including any authored proof outside the
job table. Explicit source citations and selected comments keep their normal
capture rules. Artifact discovery still checks the exact PR head or merge and
excludes incidental runs on other revisions.

Every evaluation/comparison report prints **files reviewed N of M** and incomplete
results carry `files_not_reviewed`. `UNVERIFIABLE_INPUT` means supplied input could
not support a complete review. A real finding remains **CONCERNS** or **FAIL** and
dominates incomplete input across chunks and providers. A required deliverable
proven absent by a complete lookup also remains CONCERNS. Provider or transport failures during chunk review also yield UNVERIFIABLE_INPUT
with the affected files listed. Input unavailability must never be relabeled provider PASS.
Comparison treats a provider FAIL supported only by explicit artifact/retrieval
unavailability as UNVERIFIABLE_INPUT. It retains the raw provider verdict and
reasons; mixed code findings, proven absent deliverables and unknown failure
reasons retain FAIL. Real CONCERNS from another provider still dominate.
A final acceptance reconciliation reviews every chunk summary before a global
PASS is possible; a missing cross-file implementation remains CONCERNS.
Both per-call token limits and the total chunk-call cap live in
`scripts/langchain/verifier_config.py`.

Single-judge and comparison verification use the same minimum-evidence admission
policy. Optional artifacts do not displace a complete required alternative.
Every retained original requirement reaches the judge unchanged, outside the
optional navigation budget. Native token counting checks the actual request,
including synthesis and schema repair, before generation; an unavailable or
exceeded capacity contract remains an explicit input failure. Expanded mode
keeps its additional complete raw-capture admission requirements.

An investigative checkbox mentioning artifacts is not itself an evidence-upload
duty. Explicit uploads, comments, mandatory requirements and gates remain duties.
Complete text patches can receive a partial review when only binary descriptors
are unavailable. Those binary paths remain explicitly unreviewed, synthesis is
skipped, and the partial result cannot become acceptance PASS.

`reusable-agents-verifier.yml` exports its verdict and immutable target to the
`agents-verifier.yml` caller. The caller applies two source-issue closing rules
and comments the chosen rule and immutable merge SHA before closing:

- `verifier-pass`: the unified verifier verdict is PASS and a non-empty CI set
  contains only successful rows bound to the merge SHA. Missing or stale rows
  refuse closure with `pass-without-ci`; failed, skipped or pending rows also
  refuse closure, including explicitly optional skipped rows.
- `unverifiable-input+gate+ci`: the verdict is UNVERIFIABLE_INPUT,
  every named acceptance command extracted by the #3985 gate passes on the merge
  commit, and every configured post-merge CI workflow concludes success on that same commit.
  Workflows uses the push-triggered PR 11 and Selftest CI; consumers use their
  push-triggered `ci.yml`. PR-only Gate is excluded. The reusable wait selects
  only `pr.merge_commit_sha`; a completed PR-head run cannot satisfy it. Closure
  independently rechecks the exact merge SHA and refuses missing or pending CI.
  Plans and results record `gate_source=acceptance-commands` for extracted commands.
  If none are extractable, they record `gate_source=required-ci`: the caller's
  required post-merge CI workflows on the merge SHA supply the deterministic
  gate input. This is the same non-empty, all-successful CI set checked at closure;
  PR-head checks and PR-only Gate cannot substitute for it. Failed extracted
  commands never fall back to required CI.

Closure-plan lookup or source-hash failures retain a diagnostic entry without
closure authority; verification continues, and the closer reports that issue as
ineligible with `closure-plan-unavailable`.

The latter rule executes gates in a separate job with read-only contents access,
no secrets or API-client setup, and no persisted checkout credentials. A trusted
closure job checks command identities, issue text hash, source/merge bindings and
fresh exact-merge CI. Failed, stale or missing gate results and empty, failed,
stale or missing CI keep the issue open. The closer logs one outcome and deciding
rule per linked issue, even when nothing closes or the verdict is CONCERNS/FAIL.
Gate-job failures retain per-issue diagnostics without granting closure.
CONCERNS and FAIL never use this exception. After merge, the [closer requests verification](../../README.md#verification-pipeline) by applying `verify:compare` to the PR. Operators can request `verify:evaluate` on a merged PR.
The intake seed-replay reopen path recognizes named verifier closure receipts
authored by `github-actions[bot]` and preserves those closed issues; arbitrary
user comments cannot suppress reopening. A merge by itself is insufficient for closure. Consumer
verifier callers receive these jobs through template sync. Only the trusted
closing job grants issue-write access; the shared verifier retains issue-read
access, so existing callers remain compatible while sync is pending.

Local tests establish source behavior only. Acceptance still requires a live
multi-file report after deployment showing M of M reviewed files without clipping,
and the October 24, 2026 campaign measurement: zero truncation-CONCERNS reports
and at least 80% of merged released-issue PRs closed within two hours. Those are
post-merge observations, not outcomes established by the source PR.


---

## 12. Issue Context & Status Summary

The source issue is the task of record. The `auto-status-summary` block is a
machine-owned projection refreshed by PR metadata (`pr-meta` in the event hub).
Issue linkage and closing intent are separate. A relation or title reference uses
`meta:related-issue` and a visible `Related to #N` line, which remains non-closing
on later refreshes. Closing keywords, `meta:issue`, and issue-branch provenance
retain closing intent; active campaign issues retain their non-closing exemption.
A declared non-issue Workflow Source takes precedence over relation wording;
only an explicit closing keyword or `meta:issue` marker can override it.
Release Please's `release-please--branches--*` branches infer an automation
source only when head and base repository identities match and the author matches
`RELEASE_PLEASE_AUTHOR` (default `github-actions[bot]`). Configure that login in the
producer environment when releases use another publisher. Genuine issue lineage
and declared sources retain precedence. Conflicting explicit issue references
remain unresolved and keep verifier acceptance discovery required and unavailable;
branch inference cannot turn ambiguity into automation provenance.
Recorded history such as "the already-merged artifact-discovery fix #N" names
a delivered change, not a new closing directive. Historical noun matching stops
before a subsequent closing verb or coordinated clause, so
`Revert the previous fix and Fix #123` still closes issue #123.
Explicit `Fix #N`, `Closes #N`,
metadata, `Related to #N`, and issue branches retain their existing source
semantics. Verifier context keeps the release's own acceptance criteria and
still fails closed when a genuine required issue cannot be retrieved.
Source-issue edits reach that block on the next metadata refresh, not immediately;
manual edits inside the block can be overwritten on regeneration. Keep durable
source tasks in the source issue. Reviewer-added checkboxes outside the block
remain in the PR body across regeneration, including before the managed preamble.
PR metadata also preserves author prose, numbered lists, and filled Summary or
Testing sections before the first managed marker across repeated refreshes.
It strips a prefix only when removing Workflow Source choice controls leaves
the complete shared unfilled template skeleton in order, allowing HTML comments
and whitespace. Partial, reordered or repeated skeleton headings survive;
absence of a checkbox is never a template signal. The exported
`PR_TEMPLATE_SKELETON_LINES` in `issue_scope_parser.js` is checked against the
shipped PR template, and both scripts are mirrored to consumer templates.

Keepalive includes those visible checkboxes in its dispatch decision, task appendix,
and live progress counts, so a completed summary cannot hide remaining PR work.
Blockquoted reviewer tasks count as visible work. Fenced examples, HTML comments,
placeholder tasks, status metrics, and the standard PR template Workflow Source
choices do not count as additional work. A live recount with outstanding work
removes any stale `automerge` label before publishing progress. Adding an outside checkbox does not mark it complete; it must
be explicitly checked after verification. It is not copied back to the source issue.


The Keepalive workflow depends on the **Automated Status Summary** block in the PR body to extract Scope, Tasks, and Acceptance Criteria.

### Data Flow
1. **Issue Intake:** In consumers, creates a PR with the Issue content embedded. The Workflows intake runs the bridge in `invite` mode, which creates no PR.
2. **PR Meta Update:** `agents-pr-meta-v4.yml` (or `agents-80-pr-event-hub.yml` in consumers) parses the source Issue for Scope/Tasks/Acceptance and generates the Automated Status Summary block.
3. **Keepalive Execution:** The keepalive loop extracts tasks from the Automated Status Summary and injects them into the agent prompt via the task appendix.

### Failure Modes & Recovery
- **Missing Workflow Source:** If the PR lacks a source issue, it may still be valid. For a non-closing reference, add a hidden `<!-- meta:related-issue:<issue_number> -->` marker plus a visible `Related to #<issue_number>` line. For explicit closing intent, add a hidden `<!-- meta:issue:<issue_number> -->` marker plus a visible `Closes #<issue_number>` line. Do not pair `meta:issue` with `Related to`: the marker expresses closing intent and the next body sync writes a closing line for a non-campaign issue. Alternatively, mark another valid source in the PR body/labels. Supported non-issue sources are local request, automation run, sync/maintenance campaign, Dependabot, review follow-up, and direct GitHub PR. Use the non-closing marker and `Related to` for active campaign/controller issues that must remain open.
- **Missing Sections:** If the source Issue lacks "Scope"/"Tasks"/"Acceptance", update the source Issue text.
- **No Tasks:** If no checkboxes are found, keepalive will stop with reason `no-checklists`.

---

## 13. Progress Detection & Checkbox Reconciliation

Keepalive now has two ways to detect task completion and keep PR checkboxes in sync:

1. **Session analysis (preferred):** After an agent run, `scripts/analyze_codex_session.py` analyzes the Codex JSONL session via `tools/codex_session_analyzer.py`. If an LLM provider is available, it returns a list of completed tasks plus quality signals (confidence, data quality, effort score).
2. **Commit/file analysis (fallback):** `.github/scripts/keepalive_loop.js` runs `analyzeTaskCompletion()` to match commits and changed files against unchecked tasks when LLM data is unavailable or incomplete.

### Auto-Update Rules
- **Auto-check only high confidence matches.** Low/medium confidence matches are logged but not applied.
- **Apply only to existing task/acceptance checkboxes.** Scope remains informational and is not mutated.
- **No changes when evidence is weak.** If no high-confidence matches exist, the PR body is left untouched.

### Operational Notes
- The keepalive summary comment flags when files changed but no checkboxes were updated, prompting the next iteration to reconcile tasks.
- The reconciliation step uses the same task text from the Automated Status Summary to avoid accidental mismatch.
- LLM analysis is optional; if unavailable, the commit/file matcher remains active.

### Deliberate-Break Gate

The Gate installs declared project dependencies before the proof, then removes
the installed head distribution so archived-base tests cannot import head code
from site-packages. Its successful pip install report identifies the requested
distribution for both `pyproject.toml` and `setup.py` projects. Missing/ambiguous
report metadata or a failed uninstall stops the job; a warning alone cannot
authorize a potentially contaminated base test. This isolation rule is identical
in the source Gate and the create-only consumer Gate template.

Gate runs an opt-in execution check when the PR body's Acceptance Criteria declares a deliberate-break marker:

```markdown
<!-- deliberate-break: test=tests/test_feature.py::test_runtime_contract test-file=tests/test_feature.py break-file=src/feature.py -->
```

When present, `scripts/check_deliberate_break.py` runs the named test on the PR head, archives the base ref, overlays only the named test file onto that base tree, and reruns the same test. The expected result is green on head and red on base; green on both is reported as `FAIL_HOLLOW`, and red on head is reported as `FAIL_BROKEN`. A base collection failure is not behavioral RED: a missing import during collection is `FAIL_BROKEN` with reason `base-test-not-importable` and the original base stdout/stderr. Pytest exits 2, 3, 4, or 5 (interrupted collection, internal error, usage error, or no tests collected) are `FAIL_BROKEN` with reason `base-test-did-not-run`. Exit 1 can also represent a collection failure with `--continue-on-collection-errors`; collection diagnostics without a result for the selected test are `FAIL_BROKEN` with reason `base-test-did-not-run`, retaining the exit code and both base streams. This collection and exit-code boundary applies to direct, foreign-interpreter, and supported `uv run` pytest commands, independently of dependency-repair ownership. A missing import raised inside the selected test remains a real failure even when captured output contains collection-like text; the selected test's pytest result identifies execution. Custom non-pytest commands retain their declared nonzero-exit contract. If no marker is present, the step logs `skipped: no deliberate-break marker` and exits successfully.

The default command is `python -m pytest <test-id> -o addopts= -v`: the named
head/base proof clears suite-wide pytest `addopts` (for example, full-suite
coverage or optional plugin switches). Other pytest configuration, including
`pythonpath`, stays active. This does not change the separate full-suite CI gate.
If the named test requires a custom option, preserve it with an explicit
`command=` in the marker; explicit commands are used unchanged on head and base:

```markdown
<!-- deliberate-break: test=tests/test_feature.py::test_runtime_contract test-file=tests/test_feature.py break-file=src/feature.py command="python -m pytest tests/test_feature.py::test_runtime_contract --run-integration -q" -->
```

An explicit command also retains repository `addopts` unless it explicitly
overrides them. Ensure the command actually executes the named test rather than
skipping it; otherwise the head/base proof can be hollow.

A separate Gate job, `acceptance-criteria-label`, applies the `acceptance-criteria` label when a marker is present. That label arms the runtime acceptance merge guard so non-CI-verifiable merge lanes defer to the local Orchestrator runtime acceptance path instead of merging on prose evidence alone.

---

## Appendix: Operator Checklist

| Phase | Key Checks |
|-------|------------|
| Activation | `agent:*` and `agents:keepalive` labels present · current-head Gate and task state checked |
| Repeat | Activation guardrails still true · run cap respected · failure threshold not exceeded |
| Routing | Correct registry-backed agent workflow triggered based on label |
| Capacity | Mode recorded when automation is rate-limited, auth-blocked, or local-only |
| Prompt | Task appendix injected · Progress visible |
| Exit | Complete checklist with required Gate and acceptance evidence, or an explicit stop and recovery disposition |

Keep this document in sync with [`MULTI_AGENT_ROUTING.md`](MULTI_AGENT_ROUTING.md) and [`Observability_Contract.md`](Observability_Contract.md) whenever the workflow evolves.

### Runner-dispatch debounce: productive vs. zero-output completions

The debounce that stops a runner being dispatched twice for the same work is keyed on
`(head_sha, provider)`. It used to record **any** finished dispatch as terminal `completed`,
including a run that produced nothing — and the only thing that clears that key is a new head
commit, which only the agent being refused could push. Clearing the gate required the action
the gate forbade (#3433).

That is not hypothetical. codex exits 0 when its Linux sandbox fails to start
(`bwrap: loopback: Failed RTM_NEWADDR`, #3438), reporting a successful turn with no commit and
no tasks done. Two consumer PRs sat frozen at iteration 1/12 for four hours while the hourly
sweep ran past them, because a debounced PR is indistinguishable from a healthy one.

**What the debounce does now:**

| Prior record for this head | Decision |
|---|---|
| `pending`, not yet stale | refuse — wait for the in-flight run |
| `completed`, productive | refuse — a new head commit is the next step |
| `completed`, unchanged head with unfinished checklist | dispatch a bounded continuation even if a checkbox advanced |
| `completed`, unchanged head with missing or changed checklist snapshot | dispatch a bounded continuation; unknown progress is not proof of completion |
| `completed`, zero-output, within the retry allowance | dispatch (`retry-unproductive-completion`) |
| `completed`, zero-output, allowance spent, cooldown running | refuse (`unproductive-cooldown`) |
| `completed`, zero-output, cooldown elapsed | dispatch (`retry-after-unproductive-cooldown`) |

Keepalive reservations persist a checklist baseline using the same visible Tasks and Acceptance
Criteria parser that drives dispatch. After summary reconciliation, completion records the live
PR head and a second checklist snapshot. Python marks the run productive when the head changed or
the same checklist gained at least one completed item. A changed checklist identity, missing
baseline, or failed lookup is **unmeasured**, not zero progress; it cannot manufacture task credit
or reset the bounded zero-output streak. Other callers retain the legacy `--produced-work`
verdict. A completion replay reuses its first persisted observation rather than crediting an
unrelated later body edit.
Productivity and completion are separate: advancing from 0/2 to 1/2 is productive but unfinished,
so the same-head reservation may continue. An attempted measured run with a missing, empty, or
changed after snapshot likewise cannot prove the checklist finished. The persisted
`completion_incomplete` flag and `continuation_completions` counter carry this disposition across
reservations and completion replays; older measured-partial records are recognized from their
stored after snapshot. A later unmeasured completion retains the unfinished disposition rather
than reinstating the same-head latch. The existing allowance and time-based cooldown bound continuations.
A measured fully checked list, an observed new head, or a new reservation head clears the
continuation latch.

GitHub Actions reservations also bind the repository, run ID and run attempt. Completion must
match that binding and head key before writing state; an explicitly productive result from
the owning attempt may report its new head. A late completion from an older run or
rerun attempt returns `recorded=false`, `reason=stale-attempt` without overwriting the newer
reservation. Rerun from the reservation step, not a completion-only job; an unmatched pending
reservation remains recoverable through the existing stale-pending timeout. Existing callers
without GitHub attempt identity retain legacy behavior. This is a workflow-attempt fence,
not an atomic compare-and-swap guarantee from the backing storage.

The authoritative PR-comment backend uses append-only `runner-reservation` markers
with a fresh reservation ID and separate `runner-completion` receipts bound to that
ID. A completion never PATCHes the reservation, so an older completion racing a new
reservation cannot overwrite its pending owner. Readers use the newest GraphQL
comment cursor, walk backward, and stop at the latest authoritative reservation,
joining only a matching trusted marked receipt. Cursor boundaries avoid the
offset-page shift when ordinary comments are deleted during a read. GraphQL
reads use full-width `fullDatabaseId` values for comment ordering and REST
receipt identities, including IDs beyond the legacy `databaseId` Int width.
If an older GHES schema rejects that field, the reader retries only that
unknown-field error with the legacy `databaseId` query; other GraphQL errors
still fail closed. GraphQL's bare `github-actions` login is normalized to the
trusted `github-actions[bot]` identity only when `author.__typename` is `Bot`;
a same-named non-Bot actor gains no marker authority. They use
`GITHUB_GRAPHQL_URL` when available; on GHES the fallback derives
`/api/graphql` from the REST `/api/v3` root. Legacy `runner-dispatch` records remain readable
until a new reservation exists; later writes by old clients cannot supersede the
new marker family. A completion retry reuses its own receipt (or returns without
writing when identical), preventing unbounded growth from retries. Missing or
malformed authority fails closed.

This is completion-write isolation, not serialization of simultaneous dispatch
attempts. Explicit repository-variable storage retains its legacy single-writer
contract; concurrent automation uses the authoritative PR-comment backend through
`--storage auto`. Reservation history is durable evidence; only the matching
completion receipt for an attempt may be updated, never the current reservation.

Signed authority challenges also reserve the current head and workflow attempt
before dispatch. The root and consumer loops invoke `should-dispatch
--authority-challenge` instead of emitting an unconditional permission to run.
That path reuses the existing HMAC envelope verifier and requires a workflow-dispatch
event, the trusted workflow bot, current run/attempt identity, and authoritative
auto storage. It conditionally prepares the head-bound ledger generation, writes
the primary reservation, consumes the exact preparation, and rereads the
attempt-bound reservation before granting. Preparation alone cannot run a worker
or accept completion. A definite reservation failure releases only that preparation;
ambiguous consumption or freshness failures remain spent and refuse dispatch.

With `--storage auto`, completion reads only the primary PR-comment reservation
and writes its matching receipt there, never to an empty or stale repository-variable fallback. A missing primary
reservation returns `recorded=false`, `reason=authoritative-reservation-missing`;
a primary read/write failure returns `reason=authoritative-storage-unavailable`.
These checks apply even when the completing job has no workflow identity. Automatic
dispatch also requires a successful primary read and reservation write. A storage
failure returns `should_dispatch=false`, `reason=authoritative-storage-unavailable`,
with a recovery instruction; it never creates a fallback-only reservation whose
completion could not be committed. If the primary has no record, existing fallback
records are still read for debounce: an older pending run must finish or age out
before the same head can be reserved in the primary. A failed legacy-state read
also refuses dispatch, rather than assuming no earlier run exists. In this migration
lookup, repository-variable HTTP 401/403 errors propagate as unavailable; only a
404 means the variable is absent. Explicit single-store reads retain their historical
best-effort authorization handling. Once the primary contains a record, the fallback
is not consulted or written. Recover by retrying
the reservation step after storage is healthy; no head change or manual state
cleanup is needed. A pending primary reservation retains its
stale-pending timeout. A failed reservation write response can be ambiguous, so
the caller immediately re-reads primary state and grants only if the exact pending
reservation was persisted; otherwise it refuses the dispatch. Explicit single-store callers
retain their existing read behavior. Repository-variable writes propagate
HTTP 401/403 failures instead of treating them as successful no-ops; callers
must not report a reservation or completion as persisted after a denied write.
The PATCH-404 to POST creation path remains supported.

The initial root and consumer reservation steps select `SERVICE_BOT_PAT` for both
`GH_TOKEN` and `GITHUB_TOKEN`, falling back to the workflow token only when the
service credential is absent. The service credential must authenticate as a
trusted marker author and have repository access sufficient to read Actions
variables and read/write pull-request comments. An absent or under-scoped token
does not weaken the migration rule: the legacy read still returns
`authoritative-storage-unavailable` on HTTP 401/403 and no worker is dispatched.
Recovery is to correct the secret's repository/Variables access and rerun the
same exact-head reservation step; never clear or invent a legacy reservation.

Authoritative storage failures also emit a warning on stderr identifying reservation
or completion, the read/write operation, exception and cause types, and HTTP status
when available. For a JSON HTTP error, the warning may also include the response's
string `message` field as `http_message`: a message containing `=`,
`:`, a quote or a credential-related word (so any URL or access-token value) is
omitted entirely. Otherwise whitespace is normalized, recognized GitHub/OpenAI
token forms and bearer values are redacted, and the result is limited to 200
characters. Raw exception text and the remaining
response body are omitted. This pattern-based redaction does not guarantee that
arbitrary sensitive text in a server-provided message will be recognized; keep
upstream messages free of secrets. Missing, malformed or non-string messages
add no message detail. Logging does not change the fail-closed reservation or
completion decision, and a diagnostic message is not evidence of storage access.

**Why the allowance expires into a cooldown rather than a refusal.** Refusing until the head
changes would put the original latch back one step further out. A cooldown is cleared by time
alone — nothing the gate forbids is needed to open it — and the hourly keepalive sweep wakes it.
For the same reason, a `completed_at` that cannot be parsed lets the dispatch through: a gate
that cannot measure itself must fail toward motion, not silence.

Every refusal states its drainable quantity next to its blocking state, so a run log never says
only that dispatch is closed without saying what would open it. A granted dispatch renders that
field empty, which keeps "no drainable path stated" from ever reading as "nothing is blocking".

Constants live in `scripts/runner_lib/core.py`:
`UNPRODUCTIVE_COMPLETION_RETRY_LIMIT` and `UNPRODUCTIVE_COMPLETION_COOLDOWN_SECONDS`.


### Durable missing-ledger attempt presence

The missing-ledger replay guard stores version 2 complete manifests on the
`keepalive-authority-state` branch under
`.github/keepalive-authority-presence-v2/<attempt-index-tree-sha>.json`.
Each manifest binds the repository and immutable attempt subtree to sorted
`{path, blob_sha, pr_number}` entries and their derived sorted positive PR set.
The pointer `checkpoint.json` in that directory names a complete prior manifest;
it is an optimization, never proof of current presence or execution authority.
A fixed create-only `bootstrap.json` stores the first complete v2 manifest before
keyed publication. It is a known recovery base if initial publication/checkpoint
responses are lost and legacy attempts advance before the next invocation.
Existing version 1 positive-only inventories remain untouched and cannot provide
per-entry reuse. One explicit v2 migration validates every legacy index blob.

On a changed tree, the reporter reads the checkpoint and its manifest at the
captured commit, validates complete non-truncated tree correspondence, and reuses
an entry only when its filename and immutable blob SHA match. Only added or
changed blobs are fetched and validated against receipt/repository/filename
bindings. Membership is recomputed from current entries, so replacements and
removals cannot leave stale positive PRs. Unchanged historical blobs are not
refetched. Tree enumeration and manifest size remain O(N); this does not claim
constant total hourly work. Warm reporter calls remain bounded (at most 18 in the
retained production-default fixture), with zero historical index-blob reads.

The manifest is create-only. A racing publisher must read back the identical
complete mapping, not merely the same positive set. Checkpoint advancement uses
the prior file SHA as a conditional write; a stale loser cannot erase a newer
pointer. A 409/422 is accepted only when readback names the same complete tree.
Different-tree races reject and resume through a later independent invocation;
there is no unbounded retry or branch-history scan. If the pointer is missing, the complete pinned bootstrap can recover delta work
and repair the pointer without discovering history or rescanning its old blobs.
An existing v2 directory missing both checkpoint and bootstrap fails closed. A complete manifest published before a
lost response can repair its pointer on a subsequent independently validated read.

Cache reads are pinned to immutable commits. Current subtree checks fence delta
validation, manifest publication, checkpoint publication and both positive and
negative returns. First-directory creation during an absence read is uncertain
and rejects. Partial delta work, malformed/incomplete manifests, unavailable reads,
lost responses and conflicting writes deny the current read. Positive presence
still requires the independent exact ledger/receipt path; missing ledger rejects.
An invalid newly added or replaced index denies both positive and negative
reads before any manifest or checkpoint write, even for a PR already present in
the prior manifest. A later independent reporter validates that delta again;
the previous complete manifest still permits reuse of unchanged blobs. A stale
reporter that loses checkpoint CAS cannot replace a newer complete mapping.
An older writer need only publish its index: changing the attempt subtree forces
delta validation even though that writer knows nothing about manifests.

The existing dedicated reporter App's contents-write permission is required;
read-only classification does not invoke migration. Retained immutable manifests
are not garbage-collected here. This source repair does not establish live fleet
deployment or close broader recovery acceptance. Source/template regressions
include independent Node processes sharing only simulated durable server state,
1,001 bootstrap reads then exactly one read per new legacy attempt, batched
additions, replacements/removals, same-membership mapping conflicts, stale CAS
writers, lost writes, interrupted-bootstrap-plus-churn recovery and positive/negative concurrency fences.

Deterministic gate cache receipts bind the full Tasks and Acceptance Criteria
sections as well as extracted commands. Criterion wording changes invalidate
prior results even when commands remain identical. PASS source closure requires
a nonempty configured CI inventory entirely bound to the evaluated merge SHA,
with no query errors and every result successful; a skipped result, even an
optional one, refuses closure.
Belt task completion requires named artifacts among substantive changed paths
of the cited commit; existing unchanged artifacts cannot establish completion.

GitHub Models retains its existing registry-selected standard chat route; it is
not reinterpreted as the direct OpenAI Responses transport and does not claim a
native-count receipt. Expanded recovery still refuses that route without its
required native capacity facts. This compatibility exception neither changes
provider selection nor clips original requirements.

The same separation applies to explicitly required proof: retain one complete
valid alternative outside the optional evidence budget, choosing the smallest
complete alternative by character count. Native-capable routes count the full
requirements, selected proof and code request before generation; capacity refusal
never clips required evidence or turns a missing input into an acceptance PASS.
Malformed recognized builder headings cannot certify a required-channel projection.

Registered standard OpenAI/Anthropic comparison candidates with no optional
native-capacity record also retain their original transport. A typed absence is
distinct from a malformed declared contract: malformed registries, malformed
facts, unknown identities and unexpected transports remain errors. Expanded
recovery always requires its native contract; no legacy path asserts counting.

Chunk review accounts for exact assigned destination paths. A sibling's absence
from one request is contextual, not evidence that its changed file was omitted
from the PR. Provider-declared omissions of assigned files, unknown paths, failed
requests, binaries and review limits remain non-PASS boundaries. An explicitly
unverifiable response earns code-review credit only for its named `files_reviewed`;
a missing operational acceptance observation never becomes an implementation PASS.

Complete successful chunk sets reconcile global criteria even when local findings
are non-PASS. Raw responses, assigned paths and patch/prompt hashes remain in
`chunk_reviews`. Optional `deferred_concerns` attribution and a matching
`resolved_chunk_concerns` explanation can discharge only a CONCERNS-level sibling
limitation backed by complete reviews of the named sibling files. Untyped findings,
FAIL, unknown input and missing global proof remain conservative floors. The final
summary reflects whole-PR reconciliation without concatenating stale local scope
limitations; an unsuccessful reconciliation cannot erase the original findings.

### Guarded merge task authority

This contract chooses option (a): the PR owns completion state for its implementation,
while the source issue owns task definitions. Writing PR completion back to the issue
could incorrectly complete shared work when multiple PRs refer to that issue.

Keepalive records progress in the PR managed task block and preserves reviewer-added
actionable checkboxes. The guarded merger counts unchecked PR tasks; the raw source
issue's checkbox state is advisory because keepalive does not write completion back
to it. When the PR block is clear and the source issue still has unchecked boxes,
the guarded-merge log says the PR task block is authoritative before the runtime
acceptance guard runs. Source identity, readability and version stability remain required through
the final merge boundary. Completing PR tasks does not waive checks, review threads,
review opportunity, runtime acceptance or post-merge source-issue verification.
A refused task precheck emits a warning and an `agents-guarded-merge-result:v1`
receipt on the PR. A task failure discovered only at the final merge boundary
publishes that same warning and receipt, naming the boundary refusal, before
the merge is blocked. Only the authenticated receipt writer's own comment is
updated; if its identity cannot be resolved, a new receipt is created.

The rest of the workflow still uses `WRITE_TOKEN` (`AGENTS_AUTOMATION_PAT` →
`ACTIONS_BOT_PAT` → `SERVICE_BOT_PAT` → `github.token`). The guarded-merge step does
not. On consumers where all three PAT secrets are set, that expression resolves to
`AGENTS_AUTOMATION_PAT`. Run 41471668770 on stranske/Travel-Plan-Permission#1722
passed that `WRITE_TOKEN` to the merge step, did not log a token-registry switch,
and `PUT /pulls/1722/merge` returned HTTP 403. The same job's review-window comment
was authored by `stranske`, so the effective `/user` login is `stranske`. The job
log kept the status but not the response body. That 403 matches a token grant
missing classic `repo` or fine-grained `contents:write` and `pull_requests:write`:
the job's `GITHUB_TOKEN` permission block already listed Contents: write and Pull
requests: write, and `stranske-automation-bot` (`SERVICE_BOT_PAT`) has repository
write. `AGENTS_AUTOMATION_PAT` is the secret the owner must rotate if any other
lane still uses it to merge. Do not rotate it from inside a workflow.

The merge step's token order is `SERVICE_BOT_PAT`, then `ACTIONS_BOT_PAT`, then
`github.token`. `AGENTS_AUTOMATION_PAT` is not a merge candidate. At job start the
step masks token values with `core.setSecret` and logs the winning secret name, the
`/user` login, and `x-oauth-scopes` when GitHub reports them. A reported scope list
without `repo` warns immediately. For the merge to succeed, the selected token must
have `contents:write` and `pull_requests:write` on the consumer (classic `repo`, or
a fine-grained PAT granting both). `github.token` inherits those permissions from
the job `permissions:` block. A 401 or 403 from the selected PAT is not final: the
step retries the merge once with that job `github.token` and logs
`PUT /repos/<owner>/<repo>/pulls/<N>/merge - <status>` for every attempt. When a merge fails, the job publishes one
`agents-guarded-merge-result:v1` failure receipt as a PR comment with the HTTP status
and message, and emits a workflow warning annotation with the same text so the 403
is visible on the PR and in run annotations instead of only in the job summary.
