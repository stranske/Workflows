# Label Reference Guide

This document describes the main labels that trigger automated workflows or affect CI/CD behavior in repositories using the Workflows system.

## Quick Reference

| Label | Trigger | Effect
|-------|---------|--------
| `autofix` | PR labeled | Triggers automated code fixes
| `autofix:clean` | PR labeled | Triggers clean-mode autofix
| `autofix:applied` | Auto-applied | Records that autofix committed formatting/lint changes to the PR
| `autofix:patch` | Auto-applied | Records that autofix uploaded a patch artifact for the PR
| `agent:codex` | Issue or PR labeled | Routes the issue or PR to the Codex agent
| `agent:claude` | Issue or PR labeled | Routes the issue or PR to the Claude Code agent
| `agent:cursor` | Issue or PR labeled | Routes keepalive (`agents-keepalive-loop.yml` / `agents-81-gate-followups.yml`) and autofix to the Cursor runner
| `agent:muse` | Issue or PR labeled | Routes keepalive (`agents-keepalive-loop.yml` / `agents-81-gate-followups.yml`) and autofix to the Muse runner (subscription login key)
| `agent:gemini` | Issue or PR labeled | Routes keepalive (`agents-keepalive-loop.yml` / `agents-81-gate-followups.yml`) to the Gemini runner
| `agent:vibe` | Issue or PR labeled | Local opener/closer lanes (`stranske/Orchestrator`) recognize the family; no hosted keepalive runner exists in `.github/agents/registry.yml`, so hosted keepalive and autofix refuse the label
| `agent:copilot` | Issue labeled | Synced via `.github/labels-core.yml`, but has no registry entry: no workflow assigns Copilot, and the issue bridge rejects the unknown agent
| `agent:auto` | Issue or PR labeled | Delegates routing to the auto-delegation policy; may sit alongside one concrete `agent:<name>` label, which keepalive routing overrides
| `agent:retry` | PR labeled | Requests a bounded keepalive retry in Workflows and in consolidated consumers (`USE_CONSOLIDATED_WORKFLOWS == 'true'`) when `agents:keepalive` is present; non-consolidated consumers dispatch Gate Followups manually. |
| `agent:rate-limited` | Auto-applied | Marks a PR as backing off from a rate-limit failure
| ~~`agent:codex-invite`~~ | *(deprecated)* | No workflow, script, or tool references this label by name; the generic `agent:<name>-invite` mechanism in `reusable-agents-issue-bridge.yml` still works but this specific label is unmaintained — see detail section below
| `agent:needs-attention` | Auto-applied | Indicates agent needs human intervention
| `status:ready` | Issue labeled | Historical Belt readiness marker; carries no current issue-start trigger
| `agents:format` | Issue labeled | Direct issue formatting
| `agents:formatted` | Auto-applied | Indicates issue has been formatted
| `agents:optimize` | Issue labeled | Analyzes issue and posts suggestions
| `agents:apply-suggestions` | Issue labeled | Applies optimization suggestions
| `agents` | Issue or PR labeled | Marks agent-automation items (synced via `.github/labels-core.yml`)
| `agents:activated` | Auto-applied | Records that agent automation has been activated on an item (synced via `.github/labels-core.yml`)
| `agents:auto-pilot-pause` | Issue labeled | Format-guard hold: the issue body does not validate against AGENT_ISSUE_FORMAT; the opener lane rewrites it and clears the label (name kept from the retired Auto-Pilot)
| `agents:pause` | Issue or PR labeled | Pauses agent work (synced via `.github/labels-core.yml`)
| `agents:paused` | PR labeled | Blocks new hosted keepalive and autofix dispatches on the PR |
| `agent:paused` | PR labeled (local automation) | Closer-core hold: the local closer skips the PR until the label clears (`docs/ops/LOCAL_LANES.md`)
| `intake:held` | Issue labeled (local automation) | Opener-core hold: the opener and range-lane rollout skip intake (`OPENER_HOLD_LABELS` in `stranske/Orchestrator`)
| `do-not-merge` | Issue or PR labeled (local automation) | Opener-core skips starting the issue; closer-core skips driving the PR (`docs/ops/LOCAL_LANES.md`)
| `hold` | PR labeled (local automation) | Closer-core hold alongside other pause labels (`docs/ops/LOCAL_LANES.md`)
| `goal-drift` | Issue labeled (local automation) | Feature-goals ledger owns drift and recovery; closer-core and keepalive supervisor refuse to close the issue as delivered from a mentioning PR (`stranske/Orchestrator` `feature_goals.py`, `keepalive_supervisor.py`; hosted PR-meta preamble rules in `.github/scripts/agents_pr_meta_update_body.js`)
| `tracker:durable` | Issue labeled | Marks a permanently open tracker excluded from backlog counts (detail under Routing Labels below)
| `instrument-finding` | Issue labeled (local automation) | Instrument-findings ledger owns lifecycle; closer-core and keepalive supervisor hold closure (`stranske/Orchestrator` `instrument_findings.py`)
| `agents:auto-pilot` | Issue labeled | Retired Auto-Pilot family marker; excluded from campaign-trial and research feeds (`stranske/Orchestrator`)
| `agents:tried-<agent>` | Auto-applied | `agent:auto` rotation records a runner already attempted on the PR or issue (`stranske/Orchestrator` / keepalive delegation policy)
| `runtime-ac:reopened` | Issue auto-applied | Post-merge runtime AC failed and reopened the linked issue; closer-core stub-repair path (`stranske/Orchestrator` `durability_sweep.py`, `docs/ops/LOCAL_LANES.md`)
| `agents:keepalive` | PR labeled | Enables keepalive loop on PR
| `agents:local-loop` | PR labeled (local automation) | The local Orchestrator keepalive loop owns the PR; hosted keepalive stays off it
| `agents:max-runs:<K>` | PR labeled | Caps keepalive run count; `agents:max-runs:0` is an explicit hold
| `needs-human` | Issue or PR labeled | Blocks automation until a human clears the blocker
| `security:bypass-guard` | Issue or PR labeled | Bypasses prompt-injection guard after explicit approval
| `agents:allow-change` | PR labeled | Allows guarded automation changes that require explicit permission
| `agent-high-privilege` | PR labeled | Selects the `agent-high-privilege` GitHub environment for keepalive and autofix jobs instead of `agent-standard`
| `automerge` | PR labeled | Marks a completed agent PR for Gate Followups' guarded merge (consumer repos; Workflows does not write it)
| `risk:low` / `risk:medium` / `risk:high` | PR labeled | Risk classification labels (`risk:low` is checked by `health-40-repo-selfcheck.yml`)
| `runtime-ac` / runtime verification labels | PR labeled | Blocks external auto-merge until local Orchestrator runtime AC checks pass
| `status:in-progress` | Issue labeled | Records an existing legacy Belt claim; merge or the applicable sweep can clear it
| `from:<agent>` (`from:codex`, `from:claude`, `from:cursor`, `from:muse`, `from:copilot`) | PR labeled | Records the automation agent that produced the PR |
| `runner:<agent>` (`runner:codex`, `runner:claude`, `runner:cursor`, `runner:gemini`, `runner:muse`) | Issue labeled | Retired runner overrides from Auto-Pilot (#5379) |
| `priority:high` / `priority:normal` / `priority:low` | Issue labeled | Opener priority labels used by weekly repo-review and fleet opener selection (synced via `.github/labels-core.yml`)
| `verify:checkbox` | PR labeled | Runs verifier checkbox mode after merge
| `verify:evaluate` | PR labeled | Runs verifier evaluation mode after merge
| `verify:pr-handoff` | Issue labeled | Retired with Auto-Pilot (#5379): nothing writes or reads it
| `verify:compare` | PR labeled | Runs verifier comparison mode after merge
| `verify:create-issue` | PR labeled | Creates follow-up issue from verification
| `verify:create-new-pr` | PR labeled | Creates follow-up issue from verification for the shared opener

## Labels read by the local lanes

`agent:auto`
`agent:claude`
`agent:codex`
`agent:copilot`
`agent:cursor`
`agent:gemini`
`agent:muse`
`agent:paused`
`agent:vibe`
`agents:auto-pilot`
`agents:auto-pilot-pause`
`agents:keepalive`
`agents:local-loop`
`agents:paused`
`agents:tried-<agent>`
`automerge`
`do-not-merge`
`goal-drift`
`hold`
`instrument-finding`
`intake:held`
`needs-human`
`runtime-ac:reopened`
`tracker:durable`

---

### Retired label names

`agents:max-parallel:<K>` is retired and documentation-only. It has never been
implemented; use `agents:max-runs:<K>` to cap concurrent keepalive runs instead; use
the PR's `max_iterations` setting to limit the total round budget.
`agent:codex-invite` is also retired; use the generic `agent:<name>-invite`
mechanism when an invite-mode bridge is explicitly needed.
`agent:aider` is retired (2026-11-11): the Aider agent was removed from the fleet and no runner
or registry entry exists for it.

---

## Routing Labels

These decide which lane picks work up. `backlog.classify()` reads them in a fixed
precedence chain — `cross_repo` > `epic` > `codemod` > `runtime_ac` > `testgen` >
`mechanical` > `implement` — so a label here is not cosmetic: it selects the
dispatch path.

They are synced from `.github/labels-core.yml` by Maint 69, the only label
inventory (the unread `.github/labels.yml` was retired on 2026-11-28).

Documented 2026-08-22. They were created by hand across 12 repos on 2026-08-20 and
appeared in no inventory, so a freshly-onboarded consumer received 41 labels and
none that route work. Found while onboarding `stranske/Orchestrator`.

### `refactor`
Mechanical or codemod-style change. Routes to the codemod lane.

### `cross-repo`
A coordinated change spanning several fleet repos. Highest precedence in the chain,
because a cross-repo change mislabelled as anything else loses its coordination.

### `epic`
A parent issue decomposed into children. Note the parent/child distinction: a title
matching `[Epic #NNN]` is a CHILD and falls through to ordinary handling; only the
`[epic]` parent is treated as a container.

### `testgen`
Test generation or coverage work. Routes to the testgen lane.

### `runtime-ac`
Acceptance criteria that must be verified by executing the runtime, not by reading
the diff. Consumed by the closer's runtime-AC gate rather than the opener.

### `tracker:durable`
A permanently-open tracker: an issue designed never to close (dashboards, health
reports, sync-failure trackers). Excluded from open-issue backlog counts, so a
standing tracker cannot masquerade as unfinished work. Durability is inferred from
recurrence across repos and reconciled by `issue_readiness.reconcile_durable`.
Trackers that close when their backlog drains (for example the Health 78
backplane freshness tracker, `docs/contracts/research-backplane-contract.md`)
must not carry this label.

## Autofix Labels

### `autofix`

**Applies to:** Pull Requests

**Trigger:** When applied to an open, non-draft PR

**Effect:** Initiates the CI Autofix Loop which:
1. Runs linting and formatting checks
2. Automatically commits fixes for:
   - Code formatting using the repository's configured formatters
   - Import organization
   - Trailing whitespace
   - Ruff's automatic lint fixes
3. Posts a summary comment on the PR

**Prerequisites:**
- PR must be from the same repository (not a fork)
- PR must not be in draft state
- PR must be open

**Workflow:** `autofix.yml` (CI Autofix Loop)

---

### `autofix:clean`

**Applies to:** Pull Requests

**Trigger:** When applied to an open, non-draft PR

**Effect:** Triggers a "clean" mode autofix that:
1. Runs the same Ruff and Black fixes as the standard `autofix` label
2. Continues when Black fails, and reports its result separately

**Workflow:** `autofix.yml` (CI Autofix Loop)

---

## Agent Labels

### Whose issues start agent work

An issue wakes the duplicate, format, optimizer and intake workflows only when one of
these holds:

- its author is the repository owner, a member or a collaborator;
- its author is a fleet app (`github-actions[bot]`, `agents-workflows-bot[bot]`, `stranske-keepalive[bot]`,
  `renovate[bot]`, `dependabot[bot]`);
- the repository owner caused the event (for intake, any event except `labeled`);
- for intake on a `labeled` event: anyone but the issue's author added an `agent:*` label,
  which takes triage rights;
- for the optimizer, which reacts only to a label: anyone but the issue's author added it,
  which takes triage rights.

Any other issue stays open and unprocessed until one of these events occurs. Consumer intake skips its routing job entirely until then.
Closing an issue always runs the format guard,
for its label cleanup only.

The shared issue bridge (`reusable-agents-issue-bridge.yml`), which creates the branch and the pull request,
looks at the author alone (the first two rules). A label on someone else's issue can wake the
workflows that react to it but starts no agent; when intake runs, the bridge's run summary says so. To start one, run the intake workflow by hand with
the issue number, which takes write access. To add an account, change the list in every
workflow that `tests/workflows/test_issue_author_gate.py` names; the test fails while they differ.

---

### `agent:codex`

**Applies to:** Issues and Pull Requests

**Trigger:** When applied to an issue or PR

**Effect:**
1. Activates the Codex agent assignment workflow
2. Validates that the issue has exactly one agent label and no intake hold
3. If validated, enables automated code generation for the issue
4. Creates a `codex/issue-<number>` branch for agent work
5. On PRs, routes keepalive evaluation through the local sweep and the registry-backed shared runner

**Prerequisites:**
- Issue must have exactly one `agent:<name>` label
- Issue should have clear requirements in the description

**Workflow:** `agents-63-issue-intake.yml` (or `agents-issue-intake.yml` in consumers); on PRs, `agents-keepalive-loop.yml` (or `agents-81-gate-followups.yml` in consumers) and `agents-keepalive-sweep.yml` route evaluation to the shared registry-backed implementation.

---

### `agent:claude`

**Applies to:** Issues and Pull Requests

**Trigger:** When applied to an issue or PR

**Effect:**
1. Routes the issue or PR to the Claude Code agent, the parallel surface to `agent:codex`
2. On issues, drives the same intake path as `agent:codex`; in Workflows, issue-triggered runs use invite mode, which creates the branch and posts instructions for opening the PR; consumers use create mode, which also opens the PR
3. On PRs, keepalive dispatches work via `reusable-claude-run.yml` per `.github/agents/registry.yml`
4. Branch prefix `claude/issue-<number>` is used for agent work (see `.github/agents/registry.yml`)

**Prerequisites:**
- Repository has a valid `CLAUDE_CODE_OAUTH_TOKEN` or `CLAUDE_AUTH_JSON` secret (per `.github/agents/registry.yml`)
- Issue or PR should have clear requirements

**Lifecycle:** Applied at issue claim / PR creation by an opener that already has Claude capacity. Removed when work completes (PR merged or issue closed). Co-applied with `agents:keepalive` on the PR so keepalive is enabled.

**Workflow:** `agents-keepalive-loop.yml`, `agents-81-gate-followups.yml`, `agents-autofix-loop.yml`, `agents-guard.yml`, `reusable-pr-context.yml`; runner is `reusable-claude-run.yml` per `.github/agents/registry.yml`.

---

### `agent:cursor`

**Applies to:** Issues and Pull Requests

**Trigger:** When applied to an issue or PR

**Effect:**
1. Identifies Cursor as the intended route in registry-aware automation
2. Dispatches the `run-cursor` keepalive job in `agents-keepalive-loop.yml` (Workflows) and `agents-81-gate-followups.yml` (consumers), as well as `autofix-cursor` in `agents-autofix-loop.yml` / `agents-81-gate-followups.yml`
3. Branch prefix `cursor/issue-<number>` is reserved for Cursor work (see `.github/agents/registry.yml`)

**Prerequisites:**
- Repository has a valid `CURSOR_API_KEY` secret (per `.github/agents/registry.yml`)
- Issue or PR should have clear requirements

**Workflow:** `agents-keepalive-loop.yml`, `agents-autofix-loop.yml`, and consumer `agents-81-gate-followups.yml` dispatch `reusable-cursor-run.yml` after registry-backed routing and secret preflight succeed.

---

### `agent:muse`

**Applies to:** Issues and Pull Requests

**Trigger:** When applied to an issue or PR

**Effect:**
1. Identifies Muse as the intended route in registry-aware automation
2. Dispatches the `run-muse` keepalive job in `agents-keepalive-loop.yml` (Workflows) and `agents-81-gate-followups.yml` (consumers), as well as `autofix-muse` in `agents-autofix-loop.yml` / `agents-81-gate-followups.yml`
3. Branch prefix `muse/issue-<number>` is reserved for Muse work (see `.github/agents/registry.yml`)

**Prerequisites:**
- Repository has a valid `META_API_KEY` secret (per `.github/agents/registry.yml`)
- Issue or PR should have clear requirements

**Workflow:** `agents-keepalive-loop.yml`, `agents-autofix-loop.yml`, and consumer `agents-81-gate-followups.yml` dispatch `reusable-muse-run.yml` after registry-backed routing and secret preflight succeed.

---

### `agent:gemini`

**Applies to:** Issues and Pull Requests

**Trigger:** When applied to an issue or PR

**Effect:**
1. Identifies Gemini as the intended route in registry-aware automation
2. Dispatches the `run-gemini` keepalive job in `agents-keepalive-loop.yml` (Workflows) and `agents-81-gate-followups.yml` (consumers)
3. Branch prefix `gemini/issue-<number>` is reserved for Gemini work

**Prerequisites:**
- Repository has a valid `GEMINI_OAUTH_CREDS` secret, the owner's Gemini subscription login (per `.github/agents/registry.yml`); hosted gemini never uses an API key

**Workflow:** `agents-keepalive-loop.yml` and consumer `agents-81-gate-followups.yml` dispatch `reusable-gemini-run.yml` after registry-backed routing and secret preflight succeed.

---

### `agent:auto`

**Applies to:** Issues and Pull Requests

**Trigger:** When applied to an issue or PR

**Effect:**
1. Delegates routing to the auto-delegation policy in `.github/scripts/agent_delegation_policy.js`
2. The policy selects an eligible registered agent using the initial-selection order below, then uses stall/effectiveness signals to decide whether to switch
3. Used to recover from capacity-stuck PRs: **add** `agent:auto` to the PR (alongside the existing `agent:<name>` label); keepalive uses the available concrete label as the initial seed, then routes subsequent choices through auto-delegation
4. Selects a runner through the delegation policy; a switch replaces the concrete `agent:<name>` label and adds `agents:tried-<agent>` for the previous one. If no current agent is recorded, the policy first uses a co-present available concrete `agent:<name>` label, otherwise uses evidence-bearing route weights, and otherwise chooses the default available agent or the first available alternative

**Prerequisites:**
- When `agent:auto` is present, a co-present concrete `agent:<name>` label seeds the first round's agent, and the delegation policy decides after that; `agent:auto` always wins
- Existing delegation state improves switch decisions, but the initial-selection path can choose an agent without a concrete label

**Issue intake:** the intake gates (consumer `check_labels`, root `bridge_preflight`) and the reusable issue bridge read `auto` from the one non-agent label list (`NON_AGENT_LABEL_SUFFIXES` in `.github/scripts/agent_registry.js`), so `agent:auto` beside `agent:codex` starts the bridge for `codex`. `agent:auto` alone starts it for the route-weights chooser's agent.

**Lifecycle:** Applied at PR creation by the opener lane, alongside the concrete `agent:<name>` label that records which seat opened the PR, or manually or by the closer when a PR is capacity-stuck. The delegation policy reads it on keepalive ticks and either keeps the current runner choice or switches the runner decision for that dispatch.

**Workflow:** `agents-keepalive-loop.yml`, `agents-81-gate-followups.yml`, `reusable-pr-context.yml`, `agents-guard.yml`; policy implementation is `.github/scripts/agent_delegation_policy.js`.

---

### `agent:retry`

**Applies to:** Pull Requests

**Trigger:** In Workflows, adding the label to a PR with `agents:keepalive` wakes
the root keepalive loop for a forced evaluation when that loop is enabled. In a
consolidated consumer (`USE_CONSOLIDATED_WORKFLOWS == 'true'`), a
`pull_request_target` `labeled` event for `agent:retry` on a PR with
`agents:keepalive` starts the same forced evaluation in
`agents-81-gate-followups.yml`.

**Effect:**
1. Sets `force_retry=true` for the evaluation path so iteration/failure guards and deferred Gate handling can be bypassed within normal policy limits
2. Attempts to remove both `agent:retry` and `agent:rate-limited` after consumption
3. Does not bypass `needs-human`, `agents:paused`, or other human/operator stop labels

**Prerequisites:**
- PR has a concrete registry-backed `agent:<name>` label (`agent:codex`, `agent:claude`, `agent:cursor`, `agent:muse`, or `agent:gemini`) so a runner can be re-dispatched
- PR has `agents:keepalive`

**Recovery:** In Workflows, add `agent:retry` or dispatch `agents-keepalive-loop.yml`
with `pr_number` and `force_retry=true`. In a consolidated consumer, add
`agent:retry` to a PR with `agents:keepalive`; a non-consolidated consumer must
dispatch `agents-81-gate-followups.yml` with the same inputs.

---

### `agent:rate-limited`

**Applies to:** Pull Requests

**Trigger:** Set by the keepalive loop from persisted provider rate-limit completions, or during GitHub API quota backoff

Provider classification requires a quota or HTTP 429 signal. Retry timing alone
(for example, "Connection reset. Try again in 30 seconds.") does not set this label.

**Effect:**
1. Marks the PR as currently backed off due to API/runner rate limits
2. Used with the matching concrete `agent:<name>` label to flag backoff for the current route; to hand routing to the delegation policy, add `agent:auto` alongside the concrete label (see `agent:auto`)
3. With `agent:auto`, a persisted `completion.reason=rate_limited` bypasses stall history and cooldown in the same evaluate, selecting the next untried runner in route order whose pool is `ok` or `warn` (legacy exports without capacity data treat pools as `ok`). The previous agent receives `agents:tried-<agent>`; no eligible alternative means wait until the receipt expires. Explicit agent routing stays unchanged.
4. The loop automatically clears this marker when the latest persisted completion by any agent reports measured branch or checklist progress (`completion.reason=progressed`, or `workflow_file_refused` when the round still produced work). Provider receipts and their associated tried labels also expire after `RATE_LIMIT_RECEIPT_TTL_HOURS` (default 6, shared by writer and reader); the hourly evaluation makes the original provider eligible again. Measured progress clears tried labels as well. GitHub API quota deferral remains unchanged.

**Prerequisites:**
- Applied automatically; no manual action required

**Lifecycle:** Applied when a dispatch hits a rate limit; automatically cleared after a later progressed completion by any agent. It does not by itself trigger a runner.

**Workflow:** The root keepalive loop and consumer `agents-81-gate-followups.yml` persist the classification through `scripts.runner_lib record-completion`; the next evaluate reconciles the marker and automatic routing.

---

### ~~`agent:codex-invite`~~ *(deprecated)*

> **Deprecated.** `grep -rn codex-invite .github/ scripts/ tools/` returns no matches. The label is not referenced by name in any active workflow, script, or tool. The underlying `-invite` suffix mechanism in `reusable-agents-issue-bridge.yml` remains functional for any `agent:<name>-invite` label, but `agent:codex-invite` specifically is unmaintained. Do not apply this label; use `force_mode: false` at the workflow call site instead if you need invite-mode control.

**Applies to:** Issues (must be paired with `agent:codex`)

**Trigger:** When applied to an issue together with `agent:codex`

**Effect:**
1. The issue-bridge label parser in `.github/workflows/reusable-agents-issue-bridge.yml` strips the `-invite` suffix and records `invite=true` for the base `agent:codex` entry (see the `inviteSuffix` handling around the `parses agent:<name>-invite` block).
2. The mode-resolution step then selects `invite` mode for codex when the calling workflow does not force its input mode (`force_mode: false`). If the caller leaves `force_mode` at its default `true`, the bridge respects the requested input mode instead.
3. Applying `agent:codex-invite` alone (without `agent:codex`) is rejected: the bridge fails with `Invite labels (agent:codex-invite) require a matching base agent:<name>.`

**Workflow:** `.github/workflows/reusable-agents-issue-bridge.yml` (label parser + mode resolution). The generic `agent:<name>-invite` mechanism is implemented in the same file, so the same pattern applies to other concrete agents.

---

### `runner:<agent>`

**Applies to:** Issues

**Status:** Retired with Auto-Pilot (#5379). It selected the runner Auto-Pilot used; no live workflow reads it now, and it never triggered issue intake.

---

### `agent:needs-attention`

**Applies to:** Issues and Pull Requests

**Trigger:** Automatically applied by workflows

**Effect:**
1. Signals that human intervention is required
2. Does not stop hosted keepalive (unlike `needs-human`), so a later agent round can still clear the
   failure; keepalive removes the label it applied itself once a round succeeds
3. Typically applied when:
   - Agent encounters an error
   - CI checks fail repeatedly (autofix adds it when its attempts for a head are exhausted, in both
     `agents-autofix-loop.yml` and consumer `agents-81-gate-followups.yml`)
   - Agent requests clarification

**Action Required:** Review the issue/PR and address concerns. The label does not block hosted keepalive, so removing it is not needed to resume.

**Workflow:** Multiple workflows may apply this label

---

### `status:ready`

**Applies to:** Issues

**Status:** Historical readiness marker from the retired Belt. It supplies no issue-start
authorization, including on an issue with `agent:codex`. The [shared opener](ops/LOCAL_LANES.md#lanes-overview)
owns current issue admission and starts.

---

## Issue Formatting Labels (LangChain Enhancement)

These labels control the LangChain-powered issue formatting pipeline introduced in #484.

### `agents:format`

**Applies to:** Issues

**Trigger:** When applied to an issue

**Effect:**
1. Automatically formats the raw issue body into the AGENT_ISSUE_TEMPLATE structure
2. Uses configured LLM providers (OpenAI / Anthropic via `OPENAI_API_KEY` / `CLAUDE_API_STRANSKE`; GitHub Models is retired) with fallback to regex-based formatting
3. Adds proper sections: Why, Scope, Non-Goals, Tasks, Acceptance Criteria, Implementation Notes
4. Converts task items to checkboxes
5. Replaces the issue body with formatted version
6. Removes `agents:format` label and adds `agents:formatted`

**Use Case:** Quick, one-step formatting without review. Best for issues that are already well-structured but need template compliance.

**Workflow:** `agents-issue-optimizer.yml`, `agents-issue-format-guard.yml`

---

### `agents:formatted`

**Applies to:** Issues

**Trigger:** Automatically applied after formatting completes

**Effect:**
1. Indicates the issue has been formatted to AGENT_ISSUE_TEMPLATE
2. Signals the issue is ready for agent processing
3. Does not block re-formatting: if a later edit makes the body invalid, the format guard removes this label and dispatches the optimizer again

**Note:** This is a result label, not a trigger label. Do not apply manually.

**Workflow:** Applied by `agents-issue-optimizer.yml`; validated and cleared on invalid edits by `agents-issue-format-guard.yml`

---

### `agents:optimize`

**Applies to:** Issues

**Trigger:** When applied to an issue

**Effect:**
1. Analyzes the issue for agent compatibility and formatting quality
2. Posts a comment with suggestions including:
   - Tasks that are too broad (should be split)
   - Tasks the agent cannot complete (with reasons)
   - Subjective acceptance criteria (with objective alternatives)
   - Missing sections or formatting issues
3. Includes embedded JSON with structured suggestions
4. Prompts user to add `agents:apply-suggestions` to apply changes

**Use Case:** Two-step formatting with human review. Best for issues needing significant restructuring.

**Workflow:** `agents-issue-optimizer.yml`

---

### `agents:apply-suggestions`

**Applies to:** Issues

**Trigger:** When applied to an issue that has received optimization suggestions

**Prerequisites:**
- Issue must have a comment with optimization suggestions (from `agents:optimize`)
- The suggestions comment must contain valid JSON in `<!-- suggestions-json: -->` marker

**Effect:**
1. Extracts approved suggestions from the analysis comment
2. Applies all suggestions to reformat the issue body
3. Moves blocked tasks to "## Deferred Tasks (Requires Human)" section
4. Removes `agents:optimize`; keeps `agents:apply-suggestions` for state tracking
5. Adds `agents:formatted` label

**Workflow:** `agents-issue-optimizer.yml`

---

## Workflow Source Labels

These labels let direct GitHub PRs and non-issue-origin PRs integrate with
Workflows source classification without forcing a GitHub issue.

| Label | Applies to | Effect
|-------|------------|--------
| `workflow:source-issue` | Pull Requests | PR source is a GitHub issue.
| `workflow:source-local-request` | Pull Requests | PR source is a local Codex/user request.
| `workflow:source-automation` | Pull Requests | PR source is an automation or workflow run.
| `workflow:source-sync` | Pull Requests | PR source is a sync or maintenance campaign.
| `workflow:source-dependabot` | Pull Requests | PR source is Dependabot or dependency automation.
| `dependency:repair-promotion` | Pull Requests | Agent-owned replacement whose first commit reproduces a classified dependency-bot delta.
| `workflow:source-review-followup` | Pull Requests | PR source is review feedback follow-up.
| `workflow:source-direct-pr` | Pull Requests | PR was started directly on GitHub without a source issue.
| `workflow:no-automation` | Pull Requests | Skips PR-body sync and comment-triggered keepalive dispatch. Does not stop the keepalive loop, autofix or the verifier.
| `workflow:source-needed` | Pull Requests | Source context is missing or ambiguous.

The Workflow Source table is validated as a three-column Markdown table so label
rows do not introduce an extra empty column in GitHub rendering.

Use these labels as a backup to the PR template's Workflow Source section. If a
PR has no linked issue and no valid Workflow Source, the PR metadata automation
posts one repair comment instead of repeatedly treating the PR as issue-delivery
work.

---

## Verifier Labels

Apply `verify:checkbox`, `verify:evaluate` or `verify:compare` after merge to start the
verifier on that PR. If the label was applied before merge, remove it and apply it again
once the PR is merged, or dispatch **Agents Verifier** with `pr_number` and `mode`.

### `verify:checkbox`

**Applies to:** Pull Requests

**Trigger:** When applied to a merged PR

**Effect:** Verifies acceptance criteria checkbox completion and posts a verdict; follow-up issues are triggered manually or by automation via `verify:create-issue` or `verify:create-new-pr`.

**CI failure hard gate:** If any polled CI workflow concludes `failure` on the merge commit, a PASS verdict from the LLM is lowered to CONCERNS, so a merge that breaks `main` can never verify PASS.

**Workflow:** `agents-verifier.yml`

---

### `verify:evaluate`

**Applies to:** Pull Requests

**Trigger:** When applied to a merged PR

**Effect:** Runs an LLM evaluation of the work and posts a report; follow-up issues are triggered via `verify:create-issue` or `verify:create-new-pr`.

**Who applies it:** a person, by hand. Auto-Pilot used to add it after merge and was retired in #5379; no workflow applies it now. The closer lane (`closer-core`) labels merged agent PRs `verify:compare` instead.

**CI failure hard gate:** If any polled CI workflow concludes `failure` on the merge commit, a PASS verdict from the LLM is lowered to CONCERNS, so a merge that breaks `main` can never verify PASS.

**Workflow:** `agents-verifier.yml`

---

### `verify:pr-handoff`

**Applies to:** Issues

**Status:** Retired with Auto-Pilot (#5379). Auto-Pilot wrote it when it labeled a merged source PR; nothing writes or reads it now. The verifier still runs from the PR label.

---

### `verify:compare`

**Applies to:** Pull Requests

**Trigger:** When applied to a merged PR

**Effect:** Runs the verifier across multiple models and posts a comparison report.

**CI failure hard gate:** If any polled CI workflow concludes `failure` on the merge commit, a PASS verdict from the LLM is lowered to CONCERNS, so a merge that breaks `main` can never verify PASS.

**Workflow:** `agents-verifier.yml`

---

### `verify:create-issue`

**Applies to:** Pull Requests

**Trigger:** When applied to a merged PR that has verification feedback

**Prerequisites:**
- PR must be merged
- PR must have a verification comment (from `verify:evaluate` or `verify:compare`)

**Effect:**
1. Extracts concerns and low scores from verification feedback
2. Creates a new follow-up issue with:
   - Link to original PR
   - Extracted concerns from verification
   - Scores below 7/10
   - Suggested tasks for addressing issues
3. Posts comment on original PR linking to new issue
4. Removes the `verify:create-issue` label after completion
5. Adds `agents:optimize` label to new issue for agent formatting

**Use Case:** User-triggered creation of follow-up work from verification feedback. Replaces automatic issue creation which was too aggressive.

**Workflow:** `agents-verify-to-issue-v2.yml`

---

### `verify:create-new-pr`

**Applies to:** Pull Requests

**Trigger:** When applied to a merged PR that has verification feedback

**Prerequisites:**
- PR must be merged
- PR must already have verification context (for example from `verify:evaluate` or `verify:compare`)

**Effect:**
1. Creates a follow-up issue from verification concerns
2. Outputs the issue number and URL for the shared opener, which may later create a PR; this workflow does not create one
3. Removes `verify:create-new-pr` label after processing

**Workflow:** `agents-verify-to-new-pr.yml`

---

## Keepalive Control Labels

### `agents:local-loop`

**Applies to:** Pull Requests

**Set by:** local automation, never by a workflow in this repository. The local opener (`opener-core`) adds it
when the Orchestrator router starts the work on the owner's machine (`router.choose_mode` returns mode `local`).

**Effect:**
1. The Orchestrator's local keepalive loop (`src/local_loop.py` in stranske/Orchestrator, run on every
   controller pass) owns the PR. It re-runs the agent on CI results with the failing lines, gives it the source
   issue's tasks, runs the issue's acceptance commands on a green head, and rotates agents after one
   unproductive round (each agent may stall twice before hand-off).
2. One owner per PR: a PR with this label never carries `agents:keepalive`, and the local label sweep does not
   add hosted labels. The hosted side also enforces the label itself: hosted keepalive (`keepalive_loop.js`)
   ends with `skip`/`local-loop` before any label write, runner reservation or comment, and hosted autofix
   (`agents-81-gate-followups.yml`, `agents-autofix-loop.yml`) stops with `local_loop` before reserving a runner.
   Both read the one constant `LOCAL_LOOP_LABEL` in `.github/scripts/agent_registry.js`.
3. The loop ends either when the PR is done (closer-core merges the green PR, after a judge if the PR edits CI
   workflows) or by handing the PR to hosted keepalive. It hands off when its round cap is reached, no untried
   agent is left, or no local slot frees in time: it adds `agents:keepalive` and `autofix`, then removes
   `agents:local-loop`. The removal itself starts a hosted keepalive evaluation (consumers: the PR event hub
   `agents-80-pr-event-hub.yml` dispatches `agents-81-gate-followups.yml`; Workflows: `agents-keepalive-loop.yml`
   listens to `unlabeled`), so the PR does not wait for the next Gate result or the hourly sweep.

**To hand off by hand:** add `agents:keepalive` and `autofix`, then remove `agents:local-loop`.

---

### `agent:paused`

**Applies to:** Pull Requests (local automation)

**Trigger:** When applied to a PR

**Effect:** The local closer-core lane in `stranske/Orchestrator` skips driving the PR until the label is
removed. Hosted keepalive in this repository is unchanged; use `agents:paused` to pause hosted keepalive on a PR.

**To resume:** Remove the `agent:paused` label (local Orchestrator).

---

### `agents:paused`

**Applies to:** Pull Requests

**Trigger:** Hosted automation checks the label when it evaluates the PR for new work.

**Effect:** Blocks new hosted keepalive and autofix dispatches. Follow the
[pause and resume runbook](ops/PAUSE_RESUME_RUNBOOK.md#one-pr-agentspaused) for
the scope of the hold and the conditions for resuming.

---

### `agents:keepalive`

**Applies to:** Pull Requests

**Trigger:** When applied to a PR

**Effect:**
1. Enables the keepalive loop for the PR
2. Agent continues working until all tasks are complete
3. Tracks progress and updates PR status

**Prerequisites:**
- PR must have an `agent:*` label
- Gate workflow must have completed for the head, except that a merge conflict is dispatched first; a fixable Gate failure dispatches a fix round

**Workflow:** `agents-keepalive-loop.yml` (Workflows) and `agents-81-gate-followups.yml` (consumers)

---

### `agents:max-runs:<K>`

**Applies to:** Pull Requests

**Trigger:** Read during keepalive evaluation

**Effect:**
1. Caps concurrent keepalive runs for a PR; it does not limit the total round budget.
2. `agents:max-runs:0` is an explicit hold and prevents dispatch.
3. Supported nonzero values are `K = 1–5`. Values above 5 are clamped to an effective cap of 5 by `keepalive_gate.js`; `max_iterations` controls total rounds.

**Consumer:** `.github/scripts/keepalive_gate.js` parses the prefix, and
`.github/scripts/keepalive_loop.js` enforces the zero-run hold alongside
`agents:paused` and `needs-human`.

---

### `needs-human`

**Applies to:** Issues and Pull Requests

**Trigger:** Read by agent, keepalive, verifier, and guard workflows

**Effect:**
1. Stops automation until a human removes the label.
2. Marks an independently confirmed policy, product, or external authority
   blocker; automation failure or exhausted retries alone are insufficient.
3. May be applied by verifier follow-up policy, with a comment that gives the
   reason. Keepalive
   failures use automation-owned retry state or `agent:needs-attention` (only a
   confirmed signed authority challenge escalates to `needs-human`), not
   failure-count inference.

**Consumers:** `.github/scripts/keepalive_loop.js`,
`.github/workflows/agents-verify-to-new-pr.yml`.

**Issue intake holds:** issue intake does not start the agent bridge while `needs-human`,
`agents:paused`, `agents:pause`, `agents:auto-pilot-pause` or `intake:held` is on the issue
(`INTAKE_HOLD_LABELS` in `.github/scripts/agent_registry.js`, read by consumer `check_labels` and root
`bridge_preflight`). Removing the hold fires `unlabeled`, which runs intake again.

---

### `security:bypass-guard`

**Applies to:** Issues and Pull Requests

**Trigger:** Prompt-injection guard evaluation

**Effect:**
1. Explicitly bypasses the prompt-injection guard after a trusted reviewer has
   accepted the risk.
2. Should be used narrowly and removed after the guarded action completes.

**Consumer:** `.github/scripts/prompt_injection_guard.js`.

---

### `agents:allow-change`

**Applies to:** Pull Requests

**Trigger:** Agent guard evaluation

**Effect:**
1. Signals maintainer permission for protected automation changes after the
   change has been justified.
2. Allows the guard to pass without Code Owner approval only when every
   protected workflow diff is limited to `uses: owner/action@ref` dependency
   reference updates and the PR author is Dependabot, Renovate, or a repository
   owner/member/collaborator.
3. Does not bypass review for protected workflow logic edits, deletes, renames,
   or dependency changes whose patch cannot be inspected.

**Consumers:** `.github/scripts/agents-guard.js`,
`.github/workflows/maint-auto-lock-deps.yml` (trusted PR-open label job).

---

### Runtime AC merge labels

**Labels:** `runtime-ac`, `runtime-verification`, `acceptance-criteria`,
`verification-spec`, `verification-plan`, `ac-checks`, `runtime-checks`

**Applies to:** Pull Requests

**Trigger:** Runtime acceptance criteria or verification labels applied to a PR.
Prefixed labels such as `verify:runtime-ac` are treated the same as
`runtime-ac`.

**Effect:**
1. Blocks external merge lanes from merging the PR directly.
2. Requires maintainers to merge through the local Orchestrator runtime AC guard
   after the runtime acceptance spec passes.
3. Fails closed if an external merge lane cannot read PR labels.

**Consumers:** `.github/scripts/runtime_ac_merge_guard.js`,
`templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml`.

---

### `automerge`

**Applies to:** Pull Requests

**Trigger:** Guarded merge sweeps

**Effect:**
1. Marks a completed agent PR as eligible for the guarded automerge path.
2. Does not bypass required checks, branch protection, or review policy.
   The `guarded-merge` job also refuses a head whose newest `Gate / gate` status is missing or not `success`.
3. Is applied by keepalive on a tasks-complete success terminal in consumer repos. Workflows' own
   keepalive loop passes `apply_automerge_label: false`: no merger in Workflows reads the label, and the
   local closer merges Workflows' agent PRs. Which merger handles which case:
   [docs/ops/LOCAL_LANES.md](ops/LOCAL_LANES.md) ("Who merges an agent PR").

**Consumers:** `.github/scripts/keepalive_loop.js`,
`templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml`.

---

### `agent-high-privilege`

**Applies to:** Pull Requests

**Trigger:** Keepalive and autofix environment selection (Gate selects its environment from workflow-file changes, not from this label)

**Effect:**
1. Switches eligible jobs from the default `agent-standard` environment to `agent-high-privilege`.
2. Defined in `.github/labels-core.yml` and synced by Maint 69.

**Consumers:** `.github/scripts/keepalive_loop.js`,
`.github/workflows/agents-keepalive-loop.yml`,
`.github/workflows/agents-autofix-loop.yml`,
`templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml`.

---

### `risk:low` / `risk:medium` / `risk:high`

**Applies to:** Pull Requests

**Trigger:** Repo self-check

**Effect:**
1. Classifies PR change risk (`risk:low` = small/safe automerge candidate, `risk:medium` = moderate change, `risk:high` = large or sensitive change).
2. `risk:low` is included in `health-40-repo-selfcheck.yml`'s `REQUIRED_LABELS`. (The `merge_manager.js` automerge check that read it had no caller and was removed on 2026-11-28.)
3. Defined in `.github/labels-core.yml` and synced by Maint 69.

**Consumers:** `.github/workflows/health-40-repo-selfcheck.yml`.

---

### `status:in-progress`

**Applies to:** Issues

**Trigger:** An existing legacy belt claim

**Effect:**
1. Identifies a claim written by the retired belt workflow.
2. In the standard consumer flow, is cleared by Agents 81 after it successfully merges the linked PR.
3. Is reclaimed by the Health 40 sweep after 24 hours when the issue has no linked open or
   merged PR; the sweep writes a timestamp-bearing reclaim-intent comment before removing the
   label, so an interrupted mutation cannot create an unaudited release.

**Consumers:** `.github/workflows/health-40-sweep.yml` reads the shared claim-reclaim window from `.github/scripts/belt_claim_reclaim.js`.

---

### `from:<agent>`

**Applies to:** Pull Requests

**Trigger:** PR creation or verification follow-up creation

**Effect:**
1. Records the automation source that produced a PR, such as `from:codex`,
   `from:claude`, `from:cursor`, `from:muse`, `from:gemini`, `from:copilot`, or `from:auto`.
2. Helps merge and verifier tooling distinguish agent-origin PRs from manual PRs.

**Consumers:** `.github/workflows/agents-verify-to-new-pr.yml`,
`.github/workflows/agents-verify-to-issue-v2.yml`,
`.github/workflows/reusable-agents-verifier.yml`.

---

## Consumer Sync Labels

| Label | Applies to | Effect |
|-------|------------|--------|
| `sync` / `automated` | Generated sync PRs | Identifies automated delivery from Workflows. |
| `sync:delivery-staging` | Generated sync PRs | Marks the delivery as mutable and blocks merge while staging is in progress. |
| `sync:delivery-ready` | Generated sync PRs | Marks a delivery sealed to its exact reviewed head. Maint 71 still requires the consumer's fresh Gate before merge. |

## Informational Labels

These labels are used for categorization but do not trigger workflows.

### `follow-up`

**Applies to:** Issues

**Effect:** Indicates this issue was created as follow-up to another issue or PR.

**Applied by:** `agents-verify-to-issue-v2.yml` workflow

---

### `needs-formatting`

**Applies to:** Issues

**Effect:** Indicates the issue needs formatting to AGENT_ISSUE_TEMPLATE structure.

**Applied by:** Nothing in this repository

---

### `reminder`

**Applies to:** Issues or Pull Requests

**Effect:** Marks an item as a reminder for future action (defined in `.github/labels-core.yml`).

---

## CI/Build Labels

### `skip-ci` (if configured)

**Applies to:** Pull Requests

**Effect:** Some workflows may skip when this label is present. Check individual workflow configurations.

---

## Label Interaction Matrix

| Existing Label | New Label Added | Result
|---------------|-----------------|--------
| (none) | `autofix` | Triggers autofix
| `autofix` | `autofix:clean` | Triggers clean mode
| (none) | `agent:codex` | Triggers agent assignment (Codex runner)
| (none) | `agent:claude` | Triggers agent assignment (Claude runner)
| (none) | `agent:auto` | Delegates routing to `agent_delegation_policy.js`
| `agent:codex` | `agent:auto` | `agent:auto` wins: when no current agent is recorded, the available `agent:codex` label seeds initial selection; subsequent routing uses `agent_delegation_policy.js`; keep both labels
| `agent:claude` | `agent:auto` | `agent:auto` wins: when no current agent is recorded, the available `agent:claude` label seeds initial selection; subsequent routing uses `agent_delegation_policy.js`; keep both labels
| `agent:codex` | `agent:claude` | Invalid mixed routing: two concrete labels resolve no route, so keepalive does not dispatch; keep exactly one concrete label
| `agent:<name>` + `agents:keepalive` | `agent:retry` | Forces keepalive retry with `force_retry=true`; the label is removed when the retry run starts
| `agent:retry` | Manual keepalive dispatch with `force_retry=true` | Same forced retry path (`agents-81-gate-followups.yml` or `agents-keepalive-loop.yml`) without relying on the label event
| `agent:rate-limited` | Later progressed completion | Keepalive automatically removes the provider backoff marker
| `agent:codex` | `agent:codex-invite` | Selects issue-bridge `invite` mode for `agent:codex` when `force_mode: false`; with the default forced input mode, the requested mode still wins
| `agent:codex` | `status:ready` | Historical marker only; start depends on current opener admission
| `agent:needs-attention` | (removed) | No change to hosted keepalive; the label never stopped it
| (none) | `agents:format` | Direct formatting
| (none) | `agents:optimize` | Analyzes and posts suggestions
| `agents:optimize` | `agents:apply-suggestions` | Applies suggestions, adds `agents:formatted`
| `agents:formatted` | `agent:codex` | Issue ready for agent processing
| (none) | `agents:keepalive` | Enables keepalive monitoring for an agent PR
| `agents:keepalive` | `agents:paused` | Pauses keepalive and agent dispatch until resumed
| `agents:paused` | (removed) | Keepalive can resume on the next eligible event
| Merged PR with verifier report | `verify:create-issue` | Creates a verifier follow-up issue
| Merged PR with verifier report | `verify:create-new-pr` | Creates a verifier follow-up issue for the shared opener

---

## Troubleshooting

### Autofix not running

1. Check that the PR is not a draft
2. Verify the PR is from the same repository (not a fork)
3. Check the Actions tab for any failed workflow runs

### Agent not processing issue

1. Verify `agent:codex` label is present
2. Check that the issue carries no intake hold (`needs-human`, a pause label, `agents:auto-pilot-pause` or `intake:held`)
3. Look for `agent:needs-attention` label
4. Review the workflow run logs in the Actions tab

### Label applied but nothing happened

1. Adding a label that is already present does not fire an event; some workflows also react to `unlabeled`
2. Remove and re-add the label to trigger again
3. Check workflow permissions in repository settings

---

## For Repository Administrators

### Configuring Agent Assignees

Valid agent assignees are configured per-repository. Contact your repository administrator to:
1. Add new agent assignees
2. Modify agent permissions
3. Configure agent environments

### Adding New Label Triggers

To add new label-triggered functionality:
1. Update the relevant workflow file
2. Add the label to this documentation
3. Sync documentation to consumer repositories

---

*Last updated: January 1, 2027*

> **Source of truth.** This file is the canonical Workflows-local label inventory. The consumer-specific inventory lives at `templates/consumer-repo/docs/LABELS.md` and is synced via `.github/sync-manifest.yml` (`templates/consumer-repo/docs/LABELS.md` → `docs/LABELS.md`).
*Source of truth: Workflows repository*
