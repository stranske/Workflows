# Quick Reference

A two-page operator cheat-sheet for the day-to-day controls of the automation
system. For definitions of the terms used here, see [`GLOSSARY.md`](GLOSSARY.md).
For the authoritative label inventory, see [`LABELS.md`](LABELS.md). Where this
page and those disagree, **they win.**

---

## Pause and resume

Use `agents:paused` to block new hosted keepalive and autofix work on one PR.
The runbook covers [legacy label migration](ops/PAUSE_RESUME_RUNBOOK.md#legacy-alias-agentspause),
[pausing hosted workflows across a repository](ops/PAUSE_RESUME_RUNBOOK.md#repository-wide-pause-disable-agent-workflows),
and the [resume checklist](ops/PAUSE_RESUME_RUNBOOK.md#resume-checklist).

- `agents:max-runs:0` — explicit per-PR hold; prevents any keepalive dispatch.
- `needs-human` — independently confirmed authority blocker on an issue/PR.
  Automation failure, ambiguity, exhausted retries, and design choices are not
  sufficient; the record must name the exact human action and evidence.
- `agents:auto-pilot-pause` — format-guard hold on an issue whose body does not validate; the opener lane rewrites the body and clears it. (The name is from the retired Auto-Pilot.)

---

## How keepalive is driven

Keepalive nudges an agent through a PR until all acceptance criteria are checked
complete. It runs in two complementary ways:

- **Event-driven evaluation.** Workflows uses `agents-keepalive-loop.yml` for eligible
  Gate completions, label additions, removal of `agents:local-loop`, and manual
  dispatch. A consolidated consumer evaluates eligible events through
  `agents-81-gate-followups.yml`. Its PR Event Hub dispatches Gate Followups when
  the local loop removes `agents:local-loop`. The evaluator checks the current
  PR state before dispatching the next round.
- **Hourly sweep** — `agents-keepalive-sweep.yml`, cron `23 * * * *`. A round
  ending with zero commits emits no event, so a stalled PR would never be
  re-evaluated; the sweep re-runs the loop only for open, non-draft PRs with
  `agents:keepalive` and an agent routing label (not `agent:needs-attention`,
  `agent:rate-limited`, or `agent:retry`) to resurface stalls. It makes no
  dispatch decision of its own and honors
  `agents:paused` / `needs-human` / `agents:max-runs:0`.

Ordinary work rounds require an eligible agent route, a passing Gate for the PR
head, and unchecked work. See the [activation guardrails](keepalive/GoalsAndPlumbing.md#1-activation-guardrails)
for bounded Gate repair and retry paths.

Use the [retry route for the PR's repository](LABELS.md#agentretry) to request a
forced retry. For automatic retries and failure thresholds, see the
[keepalive controls](keepalive/GoalsAndPlumbing.md#4-pause--stop-controls).
A possible access or authority boundary adds `agent:needs-attention` and an immediately due
independent challenge; the hourly sweep reads that state and passes its exact
boundary fingerprint into a current-state recheck while ordinary sweep traffic
remains non-forced. Every scheduled sweep wakeup bypasses state debounce so a
zero-event stall is re-evaluated, but ordinary wakeups still honor completed-
runner debounce. Only a due challenge may bypass runner debounce, and only when
its fingerprint carries valid provenance signed with the dedicated
`KEEPALIVE_AUTHORITY_SIGNING_KEY` and bound to the repository, PR, random nonce, and exact sweep run/attempt.
Unsigned or forged claims fail closed as ordinary non-forced rechecks. A replacement boundary is
therefore checked on the next sweep. A green recheck clears
the challenge; only the sweep-selected allowlisted authority projection failing
again records the exact runner-reported action before replacing
`agent:needs-attention` with `needs-human`. A generic manual retry or another
`github-actions[bot]` workflow cannot confirm it.
Confirmed human holds are challenged again after 24 hours by the reviewed-repo
controller so stale assumptions cannot idle a PR.

---

## How to find a verification result

After a PR is **merged**, a `verify:*` label triggers `agents-verifier.yml`,
which posts a **verification report comment on the PR**.

- The verdict is **PASS / CONCERNS / FAIL**.
- **CI-failure hard gate:** if any polled CI workflow concluded `failure` on the
  merge commit, the verdict is floored at **CONCERNS** before the LLM even runs —
  a merge that breaks `main` can never PASS.
- To turn concerns into follow-up work: apply `verify:create-issue` (issue only)
  or `verify:create-new-pr` (issue + bootstrapped PR).

**Fleet/aggregate metrics** are surfaced via the weekly summary tracker (issue `#2211`, posted Mondays 06:00 UTC) and the LangSmith dashboard wired by
`maint-80-langsmith-metrics-dashboard.yml`. See the README "Verification
Pipeline" section.

---

## Key labels at a glance

Canonical definitions: [`LABELS.md`](LABELS.md).

| Label | What it does |
|-------|--------------|
| `agent:codex` / `agent:claude` | Route the issue/PR to that agent runner |
| `agent:auto` | Delegate routing to the auto-delegation policy (capacity-stuck recovery) |
| `agent:retry` | Requests a bounded keepalive retry in Workflows and in consolidated consumers when `agents:keepalive` is present; non-consolidated consumers use [Gate Followups dispatch](LABELS.md#agentretry) |
| `agents:keepalive` | Enable the keepalive loop on a PR |
| `agents:paused` | Pause keepalive on one PR (canonical) |
| `agents:max-runs:<K>` | Cap keepalive rounds; `:0` is an explicit hold |
| `needs-human` | Durable human blocker; stops automation |
| `autofix` / `autofix:clean` | Run the formatting/hygiene repair loop |
| `automerge` | Mark a completed PR for guarded automerge (does not bypass branch protection) |
| `verify:evaluate` / `verify:compare` | Run the post-merge verifier |
| `status:ready` | Historical Belt readiness marker; current starts depend on shared opener admission |
| `status:in-progress` | Existing legacy Belt claim; cleared after merge or reclaimed after 24 hours without a linked open/merged PR |

> Labels trigger on the `labeled` event — **re-applying an already-present label
> does not re-trigger.** Remove and re-add to fire again.

---

## Key consumer-present workflows

These run inside each consumer repo (synced from
`templates/consumer-repo/.github/workflows/`). When a doc cites a workflow not in
the Workflows-root `.github/workflows/`, check the consumer template directory
before assuming drift.

| Workflow | Role |
|----------|------|
| **`pr-00-gate.yml`** (the Gate) | Single PR-required check; its `summary` job publishes the commit status and the consolidated PR comment. Drives keepalive via `workflow_run`. Doc-only PRs skip core CI. |
| **`agents-80-pr-event-hub.yml`** | Consolidated PR event hub (pr-meta + bot-comment handlers); reacts to PR events, comments, and Gate completion. |
| **`agents-81-gate-followups.yml`** | Gate-completion follow-ups: keepalive evaluation plus the Gate-driven **autofix repair** routing (replaces the legacy `agents-autofix-dispatcher.yml` `repository_dispatch` path). |
| `agents-issue-intake.yml`, `agents-verifier.yml`, `autofix.yml`, `ci.yml` | Other current consumer entry points (see [`CLAUDE.md`](../CLAUDE.md)). |

On the **Workflows repo itself**, the equivalent keepalive plumbing is
`agents-keepalive-loop.yml` + `agents-keepalive-sweep.yml`. The [shared opener and closer](ops/LOCAL_LANES.md#lanes-overview) own issue admission and PR promotion.

---

## See also

- [`GLOSSARY.md`](GLOSSARY.md) — term definitions.
- [`LABELS.md`](LABELS.md) — canonical label inventory.
- [`ops/PAUSE_RESUME_RUNBOOK.md`](ops/PAUSE_RESUME_RUNBOOK.md) — pause scopes.
- [`keepalive/GoalsAndPlumbing.md`](keepalive/GoalsAndPlumbing.md) — keepalive contract.
- [`ops/RUNBOOK.md`](ops/RUNBOOK.md) — operational runbook.
