# Durable Tracking Issues

A small number of GitHub issues in this repo are **durable trackers**: a single
issue that an automation re-uses across many cycles. These issues stay open by
design. They are not work items to be triaged, assigned, or closed during normal
sweeps — they are dashboards or queues whose lifetime is tied to the underlying
controller, not to a single fix. Failure notifications such as the integration
sync alert are transient and do not belong in this inventory.

This page lists the current durable trackers, explains how to recognize them,
and tells automations and humans how to treat them.

---

## Why this exists

Several scheduled workflows produce a recurring report (drift, queue state,
metrics summary). Without a tracker convention each run would either:

- Open a fresh issue every cycle (rapidly creating dozens of duplicates), or
- Have no surfaced state at all.

The trackers below solve this by reusing one issue per controller. The bot may
append a comment, rewrite the body in place, or combine a body marker with
transition comments. Check the `Update style` column before assuming how a
tracker carries current state. Either way, **the issue itself is the dashboard**:
keep it open during routine triage. Maint 82 updates the open campaign queue
listed below. Closing it interrupts the handoff to the local watcher.

---

## Current durable trackers

| Issue | Title | Source workflow | Cadence | Update style |
|-------|-------|-----------------|---------|--------------|
| [#2211](https://github.com/stranske/Workflows/issues/2211) | Agent metrics weekly summary | [`agents-weekly-metrics.yml`](../../.github/workflows/agents-weekly-metrics.yml) | Mondays 06:00 UTC | New comment per run |
| [#499](https://github.com/stranske/Counter_Risk/issues/499) | Agent metrics weekly summary | [`agents-weekly-metrics.yml`](https://github.com/stranske/Counter_Risk/blob/main/.github/workflows/agents-weekly-metrics.yml) | Mondays 06:00 UTC | New comment per run |
| [#330](https://github.com/stranske/Inv-Man-Intake/issues/330) | Agent metrics weekly summary | [`agents-weekly-metrics.yml`](https://github.com/stranske/Inv-Man-Intake/blob/main/.github/workflows/agents-weekly-metrics.yml) | Mondays 06:00 UTC | New comment per run |
| [#343](https://github.com/stranske/Pension-Data/issues/343) | Agent metrics weekly summary | [`agents-weekly-metrics.yml`](https://github.com/stranske/Pension-Data/blob/main/.github/workflows/agents-weekly-metrics.yml) | Mondays 06:00 UTC | New comment per run |
| [#3926](https://github.com/stranske/Workflows/issues/3926) | Sync/Dependency campaign queue | [`maint-82-sync-dependency-campaign.yml`](../../.github/workflows/maint-82-sync-dependency-campaign.yml) + [`.github/scripts/consumer_sync/sync_dependency_campaign.js`](../../.github/scripts/consumer_sync/sync_dependency_campaign.js) | Every 10 minutes + Mondays 10:30 UTC | Body rewritten in place; due transient delivery lanes are serialized, while actionable delivery blockers do not suppress corrective candidate work |
| [#2897](https://github.com/stranske/Workflows/issues/2897) | Dependency/sync maintenance-efficiency advisory report | [`health-83-dependency-sync-efficiency.yml`](../../.github/workflows/health-83-dependency-sync-efficiency.yml) | Weekly Mondays 11:15 UTC + `workflow_dispatch` | Comment appended only on material-evidence fingerprint change |
| [#2415](https://github.com/stranske/Workflows/issues/2415) | 📊 LangSmith Trace Coverage Dashboard | [`maint-80-langsmith-metrics-dashboard.yml`](../../.github/workflows/maint-80-langsmith-metrics-dashboard.yml) | Mondays 09:00 UTC + manual dispatch | Body rewritten in place |
| [#2905](https://github.com/stranske/Workflows/issues/2905) | LLM model registry needs evidence review | [`maint-77-model-registry-freshness.yml`](../../.github/workflows/maint-77-model-registry-freshness.yml) | Mondays 05:20 UTC + manual dispatch | Body rewritten in place while findings persist; comment appended only when a provider added a model since the recorded baseline, or on a structural finding |
| [#3123](https://github.com/stranske/Workflows/issues/3123) | 🔭 LangSmith Observability Health | [`health-84-langsmith-observability.yml`](../../.github/workflows/health-84-langsmith-observability.yml) | Daily 10:15 UTC + manual dispatch | Body rewritten in place; comment appended on health transition |
| [#3218](https://github.com/stranske/Workflows/issues/3218) | [health] repository self-check | [`health-40-repo-selfcheck.yml`](../../.github/workflows/health-40-repo-selfcheck.yml) | Mondays 06:20 UTC + manual dispatch | Body rewritten in place and issue kept pinned |
| [#3249](https://github.com/stranske/Workflows/issues/3249) | Health 68 comparison liveness tracker | [`health-68-consumer-sync-drift.yml`](../../.github/workflows/health-68-consumer-sync-drift.yml) | Daily 06:15 UTC + scheduled Maint 68 pass + manual dispatch | Comment appended on Health 71 execution-liveness failure |

The signal flow each tracker carries:

- **#2211** — health check on the weekly metrics pipeline. Healthy state is `Parse errors: 0` and non-zero terminal disposition records. A regression here usually means a producer is emitting a malformed artifact, not that the dashboard itself is broken.
- **Consumer metrics trackers (#499, #330, #343)** — Health 71 checks each consumer's scheduled `agents-weekly-metrics.yml` independently. A tracker comment includes the last successful write plus the count of held/missed zero-job runs; the hold diagnosis is emitted by [`scripts/check_durable_tracker_liveness.py`](../../scripts/check_durable_tracker_liveness.py) and is not a quiet week. To remediate: open the affected consumer workflow run in the GitHub web UI, choose **Approve and run**, and confirm the next scheduled Monday run appends a new tracker comment. GitHub's suspicious-workflow protection re-arms whenever `agents-weekly-metrics.yml` changes (including a template sync), so repeat that approval after each edit before relying on the next scheduled write.
- **#3926** — work queue for items the local Codex watcher should claim. The body holds the live queue state with a sync hash, repo counts, and per-item status. Active campaigns must not be closed; the controller treats a closed campaign as "stop work."
- **#2897** — Health 83 dependency/sync maintenance-efficiency advisory evidence. Comments append only when the material-evidence fingerprint changes; the campaign queue has its own tracker.
- **#2905** — model-registry freshness and provider-catalog evidence. Catalog
  additions are review candidates, not approved selections. Maint 77 records
  each observed catalog as the new baseline through an auto-merging PR, so an
  addition is announced once and the registry-wide review date renews while
  every catalog is read. The body says what clears each finding. Health 71 counts only scheduled and
  manually dispatched Maint 77 runs for tracker liveness; pull-request runs
  validate registry edits but do not publish this evidence issue.
- **#2415** — LangSmith fleet observability status. Read the evidence mode as
  well as the status: `valid`/`missing`/`stale`/`invalid` are artifact-backed;
  `direct` means Workflows-owned direct tracing with no repo-local artifact;
  and `not-applicable` is an explicit allowlist state for maintenance-only
  consumers. Only artifact-backed `missing`, `stale`, or `invalid` rows are
  actionable coverage debt. A missing row means the dashboard lacks evidence,
  not that the tracker itself should be closed.
- **#3123** — independent LangSmith observability sentinel. The body is the
  current health snapshot. A degraded state carries `needs-human` and
  `agent:needs-attention`; a healthy transition removes those labels but does
  not close the tracker.
- **#3218** — repository governance snapshot. The body records label inventory,
  branch-protection, and privileged-enforcement state, and the controller keeps
  the issue pinned for operator visibility.
- **#3249** — Health 68 execution liveness, not consumer drift. Health 71 appends
  here when no recent run executed the compare step (or the executing run is outside
  the 48h cadence). The transient drift alert (#2210) remains independently owned
  by Health 68.

### Leased generated delivery attempts

Maint 68 consumer sync and Maint 52 dev-tool sync PRs carry a
`sync-pr-delivery-record/v1` marker. The marker names the durable campaign
issue, plan/generation, consumer repository, desired tree hash, source commit,
and a 72-hour lease. Stable consumer deliveries also record `staging`,
`reviewing`, or `sealed`, the review start/evidence, and the exact sealed head.
Maint 71 may merge only a current, unexpired exact-head-sealed record;
markerless, stale, or expired attempts are reported for terminal disposition
rather than becoming an immortal coordination queue.
### Superseded tracker numbers

A controller re-mints its tracker if the previous one is closed, so tracker
numbers change over time. Numbers that appear in older comments and commits:

| Controller | Superseded | Current |
|------------|-----------|---------|
| `agents-weekly-metrics.yml` | [#1796](https://github.com/stranske/Workflows/issues/1796) — closed 2026-08-01 as a duplicate; last comment 2026-05-25 | [#2211](https://github.com/stranske/Workflows/issues/2211) |
| `maint-82-sync-dependency-campaign.yml` | [#1836](https://github.com/stranske/Workflows/issues/1836), closed October 16, 2026 | [#3926](https://github.com/stranske/Workflows/issues/3926) |

Delivery records that name #1836 still bind their verification to comments on that issue.
Use #3926 for the live queue and its liveness alerts.

When a controller replaces a tracker, update the current and superseded rows
and the matching issue in [the liveness configuration](../../config/durable_tracker_liveness.yml).

---

## How automations should treat these

Automations that scan open issues for triage, assignment, or "stale" closure
should **filter out** durable trackers. Recommended filters in order of
robustness:

1. `label:tracker:durable` — applied to all current trackers as a stable
   programmatic signal.
2. `label:automated` or `label:automation` — broader, catches other auto-bot
   issues too. Useful as a safety net when `tracker:durable` is missing.
3. Title prefix conventions (`🔄`, `⚠️`) and repeating titles — least reliable;
   use only as a backstop.

When adding a new automation that creates a durable tracker, apply
`tracker:durable` at issue creation and add a row to the table above in the
same change.

---

## How humans should treat these

- **Do not close them as part of routine triage**, even if the latest comment
  looks "stale" — the controller may have nothing to report on a quiet day.
  Close only when retiring the underlying controller, or when the tracker is a
  proven duplicate of a newer one for the same controller (see *Superseded
  tracker numbers* above — the surviving tracker must stay open).
- **Read the latest comment / body**, not the original creation body. The
  original snapshot is frozen at issue creation; current state lives further
  down (or in the rewritten body for `#3926`).
- **A red signal** (parse errors > 0 in `#2211`,
  unclaimed `needs-local-codex` items in `#3926`) means the underlying system
  needs attention — but the fix lands in code or in another repo, not by
  closing the tracker.
- **The tracker is not the work item.** If you discover real follow-up work from
  reading a tracker, file a *new* issue against the affected workflow or script
  and reference the tracker; do not co-opt the tracker for that work.

---

## Distinguishing trackers from transient alerts

Some auto-bot issues *are* normal work items and should be closed when
addressed. Examples:

- **Integration sync failure alerts** — `maint-69-sync-integration-repo.yml`
  creates or refreshes one open alert while its push to
  `Workflows-Integration-Tests` is failing. The next successful non-dry run
  removes any legacy durable marker/label, adds recovery evidence, and closes
  the alert as completed. A later incident creates a new alert.

- **#2210 / Health 68 consumer drift alerts** — fan-out alerts across registered
  consumer repos. Health 68 creates or refreshes one open issue only while drift
  is actionable and closes it on the next clean comparison. A later incident
  creates a new issue instead of reopening a permanent red dashboard. Since
  #2878 the checker classifies each consumer as `converged`, `covered`,
  `pending_delivery`, `blocked`, `untracked_drift`, `stuck`, or `unknown`. Since round-2 A2
  (2026-11-28) Health 68 measures on Maint 68's cadence (the daily schedule and
  the scheduled Maint 71 pass), not on every push, and ages uncovered drift from
  Maint 68's own delivery history:

  | State | Meaning | Exit code | Opens or refreshes an alert |
  |-------|---------|-----------|-----------------------------|
  | `converged` | No drift against the compiled plan | 0 | No |
  | `covered` | Drift exists, but an open stable candidate/delivery PR matches the current plan and its creation time is inside the 108-hour coverage lease | 0 | No |
  | `pending_delivery` | The current plan has not been delivered yet and the oldest undelivered source change is within the lease (falling back to the last Maint 68 promote when git history is unavailable), so the next delivery covers it | 0 | No |
  | `stuck` | A plan-matching sync PR is open, but its `created_at` age exceeded the coverage lease (even if recently updated) | non-zero | Yes |
  | `unknown` | A plan-matching sync PR is open, but it has no readable `created_at` timestamp | non-zero | Yes |
  | `blocked` | A global comparison error, or a per-repo lookup/content error, prevented classification | non-zero | Yes |
  | `untracked_drift` | Drift with no open PR on the current plan's branch. Uncovered since Maint 68 first delivered the current plan: within the lease it drains (exit 0, no alert); past the lease, or when the delivery history cannot be read, it is blocking | non-zero once blocking | Only when blocking |

  The run summary prints the gate as one line: blocking repos AND drainable repos
  (covered, pending delivery, or uncovered within the lease) with the status.
  Health 68 also keeps an "uncovered clock" (an Actions cache file): when it first
  saw each repo uncovered, reset only when the repo is converged or covered. A repo
  uncovered past the lease by that clock is blocking even if a later or scoped
  Maint 68 promotion would otherwise call it `pending_delivery`.

  Drift alone is not a red signal: expected in-flight propagation is `covered`,
  exits zero, and is deliberately silent. A gap in comments means "nothing
  actionable," not that the workflow stopped running. Confirm liveness from the
  workflow run history and the `workflow-liveness` job in
  [`health-40-sweep.yml`](../../.github/workflows/health-40-sweep.yml). The full
  state and SLO contract lives in
  [`CONSUMER_REPO_MAINTENANCE.md`](CONSUMER_REPO_MAINTENANCE.md#drift-coverage-states).
  Health 68 also reports `counts.unmeasured_create_only`; those positions remain
  visibility-only and do not change the exit code.

- `⚠️ CODEX_AUTH_JSON expires in N hours` — transient alert, fresh issue per
  expiry window. Close after token rotation.
- `🔴 Integration CI failed (run N)` — single-incident issue, close after the
  branch / fix lands.
- `📊 LangSmith Trace Coverage Report - Week of <date>` — **retired format.**
  `maint-80-langsmith-metrics-dashboard.yml` used to mint one issue per
  schedule; it now upserts the single
  [#2415](https://github.com/stranske/Workflows/issues/2415)
  `📊 LangSmith Trace Coverage Dashboard` instead. The dashboard lookup matches
  that exact title, so leftover `Report - Week of …` issues are unreachable by
  the controller and were closed on 2026-08-01 (#2213, #2247; #2194 earlier).

Rule of thumb: if the title carries a counter or a fixed timestamp ("expires
in 39 hours", "run 235"), it is **transient**. If the title is generic and the
body is a recurring snapshot ("queue", "summary", "drift detected"), it is
**durable**.

---

## See also

- [`CONSUMER_REPO_MAINTENANCE.md`](CONSUMER_REPO_MAINTENANCE.md) — context for `#2210` (consumer drift) and the `Maint 68` sync surface.
- [`REPO_REVIEW_PROCESS.md`](REPO_REVIEW_PROCESS.md) — the repo-review pipeline emits its own evidence trail; it does not currently use a durable tracker, but the same "do not triage automated review evidence as work" rule applies.
