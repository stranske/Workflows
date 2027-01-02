# Sync/Dependency Campaign Contract

The durable coordination surface for generated dependency and consumer-sync
work is the campaign issue, not an individual generated pull request. A pull
request is a leased delivery attempt and must carry the
`sync-pr-delivery-record:v1` marker (schema `sync-pr-delivery-record/v1`) with its durable issue, plan, generation,
repository, desired tree hash, source commit, expiry, and lineage.
For a pending sync, start with the [consumer sync entry points](#consumer-sync-entry-points).

Maint 71 is the sole merge/close reconciler. It applies the same contract to
both `sync/workflows-*` consumer-sync branches and
`deps/sync-dev-versions-*` shared dev-tool propagation branches:

- current attempts with passing required checks and no active review threads
  may be merged;
- pending checks, active reviews, repository-local failures, and shared-source
  failures retain a precise owner and next command;
- expired or superseded attempts are closed rather than revived; and
- legacy attempts without a record require an explicit, one-time provenance
  decision before any merge.

Consumer sync uses two stable lanes: `sync/workflows-candidate` for configured
canaries and `sync/workflows-delivery` for promoted non-canaries. Maint 68
updates those ready-for-review PRs in place. Before changing a head it disables
auto-merge and applies `sync:delivery-staging` without changing readiness; an
exact base/tree no-op preserves the existing lifecycle instead of restarting review.

When a full canary run reports that another plan owns the open PRs, follow the listed PRs through closure and recheck the full plan. Two plans can render the same source files while selecting different files for delivery. Verify the expected file hashes on the receiving default branches.

Maint 71 advances a stable PR from `staging` to `reviewing` and finally
`sealed`. Reviewer capacity is explicitly bounded: one configured reviewer
response is sufficient after seven minutes, all-capacity-unavailable may
degrade after that quiet period, and a zero-response window degrades after
fifteen minutes. None of these paths permits an active non-outdated review
thread; findings on unchanged source files are filed and resolved before they are
counted (see "Findings on source files"). Sealing binds the record to the exact head and triggers a fresh Gate via
`sync:delivery-ready`. The Gate summary rejects an unsealed stable delivery and
the shared merger guard rejects `sync:delivery-staging`; only Maint 71 may
override that label after independently verifying the seal, checks, head, and
live threads.

For the candidate lane, Maint 71 must upload a complete, green, review-clear
`sync-canary-evidence-premerge` artifact before it merges any candidate PR.
Lifecycle transitions may occur before that artifact because they are
reversible and produce the exact-head evidence; the irreversible merge may not.
Operators and local closers must not call `gh pr merge` or arm auto-merge on
stable sync PRs directly. This ordering keeps a GitHub
`action_required` pre-job approval hold or an artifact failure recoverable
instead of consuming the only evidence-bearing PRs.
Maint 71 derives candidate scope from `config/consumer_sync_canaries.json`; it
must not scan the complete consumer registry in candidate mode because an
unrelated non-canary delivery branch cannot be allowed to block canary evidence.
Every generated delivery must also remain on one exact head for at least seven
full minutes. Maint 71 re-reads that head and live non-outdated review threads
immediately before its merge call; a changed head restarts the window.
Candidate mode is normalized from workflow-call, manual, and repository-dispatch
selectors. The executor refuses to merge a selected stable candidate unless
the same job's evidence-validation and pre-merge artifact steps both succeeded;
an unscoped scheduled run therefore cannot merge candidates implicitly.

Maint 82 (`maint-82-sync-dependency-campaign.yml`) owns the durable campaign
state and only requests local agent work when an actionable exception
fingerprint materially changes. Timestamps alone do not constitute new work.
Local watchers consume the normalized handoff record and do not independently
decide merge or close disposition.

Per registered consumer, discovery performs one open-PR listing per pass. It
scans a repository only when that listing includes an open PR on the same
repository whose head branch matches `sync/workflows-*`, `dependabot/`, or
`renovate/`; unrelated head names stop after that single listing.

The same marker is the timed continuation queue. Maint 71 classifies every
handoff as `transient`, `actionable`, or `terminal`, names its candidate,
delivery, or dev-tool lane, and records an immutable `resume_after` for
transient states. Maint 82 checks that queue every ten minutes and dispatches at
most one due run per lane, suppressing a new candidate while a promoted delivery
is active. Consumer `agents-81-gate-followups.yml` sends the event-driven wakeup
when a generated branch's Gate finishes; the timed queue covers quiet-period
expiration and lost/delayed events. Pending checks and review windows therefore
advance automatically, while failed checks and review findings keep their named
owner instead of being disguised as timer retries.

One exception (#4636): an `actionable` handoff whose reason is
`checks_failed` returns to Maint 71 once its checks pass on the same head.
Maint 82 already reads each retained handoff's PR. When that PR is still open
on the recorded head and GitHub reports `mergeable_state` `clean`, `unstable`
(only a non-required check is not green) or `has_hooks`, Maint 82
re-plans the handoff as a transient `checks_recovered` continuation. Before
this, checks that finished after a Maint 71 pass left the PR waiting for the
daily schedule (2026-11-10: about 20 hours). Each head is re-planned at most
once: `checks_recovery_head` marks it, and the mark carries onto Maint 71's
next report for that head. If Maint 71 fails the PR again, the PR keeps its
named owner instead of looping. A new head clears the mark.

Candidate PRs merge only in a campaign commit. A delivery handoff at
`campaign_prepared` wakes the campaign selector, but candidate preparation
is terminal: it is evidence for that commit. So when every delivery of a
plan merged on its own (the delivery lane or the scheduled pass), nothing
woke the commit, and the prepared candidates waited for a manual campaign
dispatch (2026-11-08 to 2026-11-11). Maint 82 now plans one `campaign`
continuation, reason `candidate_commit_ready`, as soon as every candidate
handoff of a plan is sealed and green (`campaign_prepared` with
`merge-current-delivery`), without waiting for non-candidate deliveries of
that plan to finish. An unsealed or unprepared candidate still holds the
commit until the plan's candidates are sealed and green. Its key binds the
candidates' exact heads. An acknowledged run is therefore not repeated until
a head changes. If the commit is held, for example because a candidate fell
behind its base, Maint 71 reclassifies that candidate and its own transient
path takes over.

Every transient classification has a non-zero retry delay and becomes eligible
only after that due time has passed. Dev-tool wakes use the explicit `dev-tool`
selector, which reconciles the newest dev-tool PR per registered non-admin repo
without allowing a newer workflow-sync PR to hide it.

A stable candidate that falls behind its consumer base is also transient.
Maint 71 returns it to staging and dispatches one deduplicated, no-filter Maint
68 `phase=canary` refresh; it never sends non-canaries through that phase and it
will not start the refresh while a canary or promotion run is active. The timer
queue retains the candidate continuation if that dispatch is lost.

Promotion binds the exact canary evidence into every Workflows-App-signed
delivery commit. If a stable delivery falls behind during review, Maint 71
restages it, extracts and validates that signed evidence against the delivery
plan, and replays Maint 68 `phase=promote` with `delivery_scope=auto`. Mutable
consumer PR text is not an evidence source. Missing or unverifiable signed
evidence is actionable and fails closed instead of becoming a retry loop.

Once every configured candidate has green, review-clear evidence for the same
plan and source, Maint 71 can promote sealed PRs in `campaign_prepared` state.
It can also recover an earlier merged candidate by matching its immutable
identity. Maint 71 passes the evidence to Maint 68 `phase=promote`, which
opens or refreshes the non-canary PRs and dispatches Maint 71's `campaign`
selector. Receiving defaults change at merge. Neither chain permits an explicit non-canary repo
through `phase=canary`, and `stranske/Collab-Admin` is excluded from default
fleet reconciler targets. Its administration-surface delivery may be processed
only by a `workflow_dispatch` Maint 71 request whose normalized inputs are
exactly `repos=stranske/Collab-Admin` and `active_sync_hash=delivery`; it never
contributes to candidate or campaign evidence. Scheduled, repository-dispatch,
workflow-call, mixed-repository, unscoped, candidate, campaign, and dev-tool
requests continue to exclude it.

#### Findings on source files

Owner decision, 1 January 2027: a configured automatic reviewer's finding on a
delivered file that is the same as in Workflows does not block the delivery. Before
it reads the queue, each real Maint 82 pass on main (`sync_source_findings.js`)
records such findings in one open Workflows issue per file, answers each thread
with the issue link, and resolves it. The step writes the issue first, so a failed
write leaves the thread blocking. Its log line gives the active, filed and still
blocking counts with the reasons. It runs in Maint 82 and not in Maint 71, because
Maint 82 does not start Maint 71 for a plan with active threads.

"The same" means that the delivery manifest (`.github/sync-manifest.yml`) at the
delivery's source commit maps that target path for that receiver to a copy-synced
source file whose Git blob matches the file at the pull request head, and that
source commit is on main. Before resolving a thread, the step rechecks both the
thread comments and the pull request head so a head replacement by Maint 68 or a
new answer leaves the thread blocking. These keep blocking: failed checks, a file
that is not delivered by the manifest for that receiver, a file that the receiver
changed or that is generated per receiver, a thread with any answer that this step
did not write, and every finding in a private receiver, because Workflows issues
are public. To undo the decision, revert the change that added the step.

Any other active review thread remains a hard merge block. For those threads, bot
authorship on a manifest-managed consumer path does not authorize automatic
resolution. Repair the Workflows source, regenerate through Maint 68, and obtain originating-reviewer
disposition on the exact head. A trusted dispatcher supplies Maint 71 with
`review_resolution_json`, a `workflows-sync-review-resolution/v1` proof for the
active thread, PR, head, source fix and reviewer. For an inline response, the acceptance URL
identifies the reviewer's in-thread `<!-- sync-review-accepted:<full-head-sha> -->`
comment. For a policy-enabled native conversation, use
`acceptance_mode=native-conversation-disposition` and the reviewer's bound PR
conversation reply. If a targeted reassessment yields no finding disposition, follow the
[independent finding-verification procedure](CONSUMER_REPO_MAINTENANCE.md#independent-automated-finding-verification-fallback)
for an eligible policy-backed assessment and its durable acceptance URL.
Maint 71 validates the proof for the selected mode and rechecks the head,
thread and source-fix ancestry before resolution.
General source ancestry, a newer wave, or passing CI alone never clears review
debt.

Proof application is a dedicated resolution-only prepass: it may resolve only
the named verified thread and cannot merge, close, restage, or seal a PR. Maint
71 then performs its read-only evidence pass and explicitly validates that the
persisted premerge artifact contains every configured canary on one green,
review-clear plan. Upload success without complete evidence cannot authorize a
candidate merge; normal lifecycle transitions may still advance for the next
pass.

## Consumer sync entry points

Maint 68 ([Maint 68 Consumer Sync](../../.github/workflows/maint-68-sync-consumer-repos.yml)) delivers
template copies on a twice-weekly schedule: **Monday and Thursday at 05:00 UTC** (`0 5 * * 1,4`).
Routine changes to copied files wait for the next Monday or Thursday run; shared reusable workflows
called at `@main` take effect immediately. See the
[Health 68 drift coverage rules](CONSUMER_REPO_MAINTENANCE.md#drift-coverage-states)
for when delayed delivery becomes actionable.

To send an urgent new-source canary outside the Monday/Thursday schedule, dispatch Maint 68 with an
explicit `urgent_reason`:

```bash
gh workflow run maint-68-sync-consumer-repos.yml \
  --repo stranske/Workflows --ref main \
  -f urgent_reason="<why this cannot wait for Monday/Thursday 05:00 UTC>"
```

A dispatched canary for a source commit with no open campaign stops with a notice naming the next
scheduled run unless `urgent_reason` is set, and urgent dispatches print the reason in the run
summary. Promotion, repair, refresh, and recovery of an already-open campaign (including Maint 71's
candidate refreshes and promotion replays) and preview/dry-run dispatches do not require
`urgent_reason`.

[Maint 71 Merge Sync PRs](../../.github/workflows/maint-71-merge-sync-prs.yml) checks the plan and reconciles its PRs.
If a delivery is waiting, inspect the campaign issue and [Maint 82 Sync/Dependency Campaign](../../.github/workflows/maint-82-sync-dependency-campaign.yml) for its recorded reason and next action.

The [original `manage_sync_prs.sh`](https://github.com/stranske/Workflows/blob/7634796c870bd01ba51f5e80fc0d1e5afa42af69/manage_sync_prs.sh) is preserved in Git.
Its blob ID is `2ab68d7f249590f02c94ccb29478df145561a982` and its SHA-256 is `49340c315bc597736a9ab5f2f88c0533255a7727e552b88a181c13966d0dfc12`.

## Remote delivery handoff schema (`workflows-generated-delivery-handoff/v1`)

Maint 71 emits normalized result records (artifact + best-effort
`repository_dispatch` payload field `delivery_handoff_records`). Maint 82
persists them in the campaign marker as `delivery_handoffs`.

Required fields:

| Field | Meaning |
| --- | --- |
| `schema` | Always `workflows-generated-delivery-handoff/v1` |
| `repository` | `owner/repo` for the generated PR |
| `pr` | Generated PR number |
| `head_sha` | Head commit SHA observed at reconciliation |
| `delivery_generation` | Lease/delivery generation from the PR record |
| `disposition` | One of: `current`, `awaiting-checks`, `review-blocked`, `repo-local-failure`, `shared-source-failure`, `superseded`, `expired`, `owner-decision` (terminal rewrite may set `merged` / `closed`) |
| `blocker_owner` | Exact owner for the next action (`maint-71`, `ci`, `closer`, `repo`, `source`, …) |
| `next_command` | Exact resume command/token for opener/closer |
| `check_state` | Check summary (`ready`, `checks_pending`, `checks_failed`, …) |
| `review_state` | Review summary (`clear`, `blocked`, …) |

Optional fields retained when present: `branch`, `lane` (`sync` /
`dev-tool-sync`), `observed_at`, and `continuation` (`class`, `lane`, `reason`,
`resume_after`).

Exception fingerprints used for local Codex handoff include repository, PR
number, head SHA, and active review-thread identity. `updated_at` is metadata
only and must not create a new fingerprint or claim generation.

## Local-consumer migration (operator follow-up)

Repository automation publishes the remote handoff schema above. Updating any
local watcher / opener / closer consumer to read `delivery_handoffs` (instead of
re-deriving merge/close policy) is an **operator follow-up**, not additional
repository implementation work for this contract.
