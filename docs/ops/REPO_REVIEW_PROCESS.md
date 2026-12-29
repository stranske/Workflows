# Repo Review Process

This process exists to standardize periodic design-vs-implementation reviews across active repos. Issue generation is an output of the review, not the review itself.

The weekly packet must answer one core question for each active repo:

> What does the repo intend to be, how much of that design is actually implemented, and what gaps block testing or live use?

## Review Order

1. Read the registry decision anchor and the repo design sources.
2. Inspect the implementation areas named by the packet.
3. Compare design commitments to real behavior, tests, integrations, persistence, and workflow handoffs.
4. For features, reports, dashboards, or pipelines described as implemented, wired, scheduled, or automated, query the actual sink/output and require a real recent row, artifact, smoke result, dashboard sample, or equivalent upstream-to-sink evidence.
5. Use archived review conversations as precedent for the review standard and known project intent.
6. Identify gaps that block testing, live implementation, or product completeness.
7. Draft issues only for verified gaps, with evidence and acceptance gates.
8. Queue one human decision packet before creating remote issues.
9. After human approval, upload approved drafts to the target repos with duplicate checks.

## Registry

The repo roster lives in `config/repo_review_registry.json`.

Statuses:

- `active`: included in the scheduled design-vs-implementation review.
- `paused`: tracked, but not normally reviewed until reactivated.
- `ignored`: deliberately out of the current review lane.
- `needs-human`: blocked until a human resolves the recorded ambiguity.

The registry excludes repos named `stranske` and `collab-deliverables`.

Before each weekly cycle, compare the roster with recent pull requests across the owner's
repositories. A repository with substantive product or tooling code being merged or actively
developed belongs in `active`, even if its original scaffold or research milestone is still
described as pending. Generated workflow sync, dependency bumps, dashboards, and model-pin
updates alone do not establish active design work. Keep explicit owner exclusions such as
`Collab-Admin` and `Workflows-Integration-Tests` intact unless the owner changes that scope.
Every newly active repository needs an existing writable checkout at its `local_path`, a
decision anchor, and a review profile before the coordinator runs. A missing checkout is a
preflight defect to repair, not a reason to silently leave active code outside the review.

Repo-specific review interpretation lives in `config/repo_review_profiles.json`. The evaluator uses these profiles for human-usable progress summaries, readiness summaries, review focus, and known concerns. Generic code-existence statements are not acceptable as the final human packet summary when a profile exists.

Human feedback from the weekly packet lives in `config/repo_review_feedback.json`. This file records per-repo decisions, priority, selected candidate indexes, dropped candidate indexes, and routing rules. It is the source for the approved issue queue consumed by coding-agent opener lanes.

## Standard Dimensions

Every active repo review uses the same dimensions:

- `design_contract`: identify the intended product or workflow from README/docs and the registry decision anchor.
- `implementation_coverage`: distinguish real working behavior from scaffolds, seams, fixtures, or advisory-only outputs.
- `test_and_live_readiness`: determine whether tests or smoke paths prove the user journey required by the design.
- `integration_and_state`: check cross-repo contracts, external providers, persistence, reload behavior, source authority, generated artifacts, and workflow handoffs.
- `liveness_evidence`: for any feature or pipeline claimed as implemented, wired, scheduled, or automated, require real sink/output evidence before accepting the claim as done.
- `issue_generation`: convert verified gaps into issue drafts with evidence, non-goals, tasks, acceptance criteria, and tests that would fail before the fix.
- `dynamic_run_evidence`: real run-outcome evidence the static review cannot see — reverted/abandoned agent PRs and recurring failure patterns from the week's runs. This dimension is **automated and locally sourced**: the evaluator shells to the Orchestrator feedback Brain (`keepalive_evidence.py`) and the dimension is present only when that local store is reachable. It degrades silently (the dimension is omitted, never an error) wherever the Brain is absent, e.g. CI. A reverted PR raises a `material` gap; an abandoned PR or recurring failure raises `needs human decision`; a candidate whose linked issue is still open is flagged as already-tracked rather than net-new.

## Weekly Run

Run from the Workflows repo:

```bash
python scripts/repo_review_coordinator.py \
    --output-dir docs/reports/repo-review \
    --registry config/repo_review_registry.json
```

The coordinator is the Phase-4 entry point. It runs the evaluator preflight,
then for each `active` repo drives the skip-this-cycle gate, round-1 fan-out
(Codex + Claude in parallel), round-2 negotiation, and per-repo state update,
before a final evaluator pass renders `human-decision-packet.md`. Pass
`--repos <repo> [<repo> ...]` to run the full Phase-4 flow against only the
named subset of `active` repos:

After parallel round-two workers finish, the runner checks every successful
output receipt against one shared current input manifest before convergence.
If a peer retried after findings, provenance, protocol, or prior-turn inputs
changed, an earlier stale success is rejected and its output and receipt are
preserved under `repairs/round2-stale/`. Output-byte changes also invalidate the
receipt. Matching outputs remain reusable on retry; dry-run reports stale
bindings without relocating artifacts or invoking providers.

```bash
python scripts/repo_review_coordinator.py \
    --output-dir docs/reports/repo-review \
    --registry config/repo_review_registry.json \
    --repos stranske/Manager-Database stranske/trip-planner
```

On POSIX hosts, the GitNexus launcher and its respawned analyzer run in an
owned process group. A timeout or interrupted communication signals that whole
group, allows a five-second shutdown grace period, and kills remaining group
members even if the launcher has already exited or its children closed their
output pipes.
Pipes remain binary during cleanup. Malformed bytes are replaced only when
decoding diagnostics afterward, so decoding cannot bypass cleanup.
Captured analyzer output is retained in the timeout failure, and other exceptions
are re-raised after cleanup. This prevents a phase retry from leaving the
previous analyzer writing the same database.

Every repo phase runs through a bounded repair loop (two repair attempts by
default, configurable with `--repair-attempts`). Before a retry, the
coordinator preserves the failed log and a machine-readable `repair.json`
under `docs/reports/repo-review/repairs/<owner>__<repo>/`. It keeps validated
round-1 work, but quarantines existing round-2 turn outputs because a malformed
partial JSON file would otherwise be reused on every retry. A body-writer
retry receives the exact deterministic validator errors from the prior failed
attempt and must pass the body/path validator, not only the JSON schema. If a
later phase discovers that `origin/main` advanced after round 1, the
coordinator does not retry stale findings. It moves all repo-scoped round-1 and
round-2 outputs into the repair directory, copies the repo's coordinator logs
there as evidence, and restarts the repository at round 1. The stale per-repo
preflight brief is also quarantined and the active-repo preflight is regenerated
before round 1. The fresh run re-syncs the checkout, refreshes or
rebuilds GitNexus, and establishes a new exact-head provenance chain. Full
repo restarts are bounded by the same `--repair-attempts` budget. This can
increase the worst-case per-repo wall time by up to three times at the default
budget, but keeps the recovery limit aligned with phase repair and avoids a
second operator-tuned control. If a
required round-1, round-2, or body-writer phase exhausts its repair budget, the
coordinator aborts immediately before later repos or aggregate producers run.
It writes `repo-review-run-failure.json` with the failed repo, phase, timestamp,
per-phase report, and any quarantined aggregate paths. Existing publishable
outputs (`approved-issue-queue.json`, `approved-issue-queue.md`,
`docs-drift-scan.json`, `human-decision-packet.md`, and
`repo-review-summary.json`) move to a timestamped
`failed-runs/` directory so a stale queue cannot be uploaded as the failed
cycle's result. A final-evaluator failure also fails closed before downstream
scans and notification.

The semantic docs-drift scan is also required cycle evidence. It runs
sequentially, so its outer timeout is derived from the selected configured
document count (up to 600 seconds per document plus a 900-second buffer,
minimum 1800 seconds) instead of a fixed fleet-wide 30-minute cap. The scanner
writes to an in-progress path and the coordinator publishes it atomically only
after proving that every selected configured document is present and
`total_errors` is zero. Timeout, missing inputs, malformed output, incomplete
coverage, or any per-document error writes the same failure marker, quarantines
publishable outputs, and stops before the desktop notification.

To recover, inspect `repo-review-run-failure.json`, the referenced phase report,
and the repo-scoped `repairs/<owner>__<repo>/` evidence; repair the underlying
tool, repository, or GitNexus state; then rerun the full coordinator command.
An optional `--repos <owner>/<repo> --skip-preflight --skip-auto-archive
--disable-skip-gate` run may verify the affected repo, but its outputs are
diagnostic only: complete recovery still requires a successful all-active-repo
run. Do not run `upload_repo_review_issues.py --apply` until the failure marker
is absent and the full run has regenerated every publishable output.

Round-1 sync reviews the exact fetched `origin/main` commit. When the local
checkout is not already at that commit it detaches there instead of acquiring
or advancing the local `main` branch. This permits the Workflows steward
checkout to remain detached and avoids failures from a sibling worktree owning
`main` or from damaged local pull bookkeeping such as `ORIG_HEAD`. When the
repo under review is the executing Workflows steward itself, round 1 preserves
that checkout for the lifetime of the coordinator; replacing live script files
mid-cycle could otherwise make round 2 load a different implementation. The
body-writer applies the same exception to its exact-origin check for that one
checkout; consumer repos must still match `origin/main`.

`python scripts/repo_review_evaluator.py` remains valid as a standalone
preflight step: it produces the per-repo `review-inputs.md` artifacts without
running the multi-agent round-1/round-2 negotiation. Use it when you only need
fresh evaluator inputs (for example, regenerating evidence before a human
review pass); use the coordinator when you need the complete weekly packet
with converged candidates and human-decision sections.

The default weekly run performs a GitNexus preflight for active repos before
the packet is generated. It checks map freshness and refreshes stale or missing
active maps with `gitnexus analyze <repo> --skip-agents-md` when the CLI is
available. Use `--no-refresh-stale-gitnexus` to report stale maps without
refreshing, or `--skip-gitnexus-preflight` only when GitNexus is deliberately
out of scope for that run.

Round-1 treats GitNexus corruption text as failure even when the analyzer exits
zero. Dropbox-conflicted WAL artifacts or analyzer corruption signatures cause
the derived `.gitnexus` directory to be moved into the repo's repair archive,
followed by a forced rebuild with embeddings. The rebuild is accepted only
when `meta.json` is valid, its indexed commit equals the reviewed `HEAD`, and
the embedding count is positive. GitNexus remains optional discovery context;
repo-review correctness still falls back to direct files, `rg`, Git history,
and tests.

### Docs-drift fix-agent

The weekly semantic docs-drift scanner and monthly `maint-48-docs-drift-audit`
issue find stale operational claims, but they do not repair the docs directly.
Use the deterministic fix-agent to turn drift findings into bounded PR-ready
repair briefs:

```bash
python scripts/docs_drift_fix_agent.py \
    --repo-root . \
    --scan-json docs/reports/repo-review/docs-drift-scan.json \
    --out-dir docs/reports/docs-drift-fix-agent
```

The command is read-only by default. It writes `plan.json`, one repair prompt,
one issue body, and one PR plan per bounded batch. Give the repair prompt to an
agent lane to open a docs-only fix PR, or pass `--apply` only when you want the
tool to create one GitHub issue per batch. The fix-agent composes existing scan
outputs; it does not launch a new Claude review and it does not edit files.

### Phase-4 Components

The coordinator orchestrates five Phase-4 scripts under `scripts/`:

- `repo_review_coordinator.py` — sequential per-repo orchestrator that drives
  evaluator preflight → skip-this-cycle gate → round-1 → round-2 → body-writer
  → final evaluator pass.
- `repo_review_round1_runner.py` — round-1 fan-out runner that refreshes the
  GitNexus map and spawns Codex + Claude in parallel for the initial
  design-vs-implementation pass.
- `repo_review_round2_runner.py` — round-2 negotiation runner that coordinates
  per-turn agent calls, validates schema, and synthesizes `converged.json`.
  Protocol details: [`REPO_REVIEW_ROUND2_PROTOCOL.md`](REPO_REVIEW_ROUND2_PROTOCOL.md).
- `repo_review_heartbeat.py` — heartbeat-aware subprocess runner that polls
  agent log mtime and terminates stuck agents before the wall timeout so the
  retry budget can fire on a fresh process.
- `repo_review_body_writer.py` — body-writer pass that converts round-2
  converged candidates into `AGENT_ISSUE_FORMAT.md`-compliant issue bodies
  with concrete file:line refs, tasks, and acceptance criteria.

Round-1 schema and round-2 protocol references:
[`REPO_REVIEW_ROUND1_SCHEMA.md`](REPO_REVIEW_ROUND1_SCHEMA.md) and
[`REPO_REVIEW_ROUND2_PROTOCOL.md`](REPO_REVIEW_ROUND2_PROTOCOL.md).

Outputs are written to `docs/reports/repo-review/`:

- `repo-review-run-failure.json`: present after a required repo phase exhausts
  repairs or required cycle evidence fails validation; blocks publication until
  the underlying problem is fixed and a full rerun succeeds. Any stale
  publishable outputs named by
  `quarantined_aggregate_outputs` are preserved under `failed-runs/`.
- `human-decision-packet.md`: one review queue across active repos.
- `repo-review-summary.json`: machine-readable summary.
- `approved-issue-queue.json`: machine-readable queue of approved, prioritized, agent-formatted issue bodies. Written by exactly one producer — the final evaluator pass (`repo_review_evaluator.write_approved_issue_queue`), which applies the priority-tiering and cycle-binding guards (#2272). The approved count is recorded as `approved_issue_count` in `logs/coordinator/final-evaluator.log`. Scorecard findings enter this queue only after explicit human approval in `config/repo_review_feedback.json`.
- `approved-issue-queue.md`: human-readable rendering of the approved issue queue, deeper-review items, and dropped candidates.
- `scorecard-scan.json`: machine-readable OpenSSF Scorecard scan output for configured repos. Low-scoring checks are surfaced in the notify desktop reminder; they do not become queue issues until a human sets `decisions.<repo>.scorecard.decision = "approve"` and lists explicit `approved_findings` IDs, then reruns the evaluator.
- `repos/<owner>__<repo>/decision-brief.md`: human-facing progress, readiness, issue-set, and feedback brief.
- `repos/<owner>__<repo>/review-execution.md`: automated evidence gathering and preliminary gap classification.
- `repos/<owner>__<repo>/design-review.md`: standardized review worksheet for that repo.
- `repos/<owner>__<repo>/state.md`: repo state, sources, implementation areas, and local signals.
- `repos/<owner>__<repo>/issue-drafts.md`: existing draft inputs and archive-derived candidate inputs.

For a standalone diagnostic of feedback and candidate-body eligibility, run
`python scripts/repo_review_queue_builder.py --help`. Write the preview to a
scratch path. The preview uses its own eligibility rules, so its count can differ
from the evaluator's cycle-bound approved count.

The `docs/reports/repo-review/` directory is ephemeral output and is ignored by git.

## Product User Sessions

The weekly review reads the products; a product user session uses one. On 2026-12-24
agents used eight products as their owner would, with their own inputs and the right
answers worked out separately. All eight gave a wrong or missing result, nearly always
with exit code 0 and no warning, and the review's queue had not listed the main faults.
The session complements the weekly review; it does not replace it.

Roster and policy live in `config/product_user_sessions.json`: the 15 product
repositories (the active registry repos except `stranske/Workflows` and
`stranske/Orchestrator`), each with `last_session` (`null` when never used) and
`pinned_commit` (historical field; `run` always fetches the current commit of the
default branch), plus `enabled`, `interval_days` (28), `max_products_per_run` (3)
and `stop_rule`. Attempt history (start, end, date, commit, result, reason and queue
file) is written by the parent process under an exclusive lock to
`docs/reports/repo-review/product-sessions.json`, which is the default state file
for `run`, `next` and `report`.

After `repo_review_coordinator.py` finishes `run()` (whatever its exit code),
`main()` starts `python scripts/product_user_session.py run --output-dir <output-dir>`
as one subprocess with a 90-minute timeout. The coordinator's exit code stays as it
was, and `--repos` skips this step (logging why). A full review started by hand runs
the sessions that are due, no more than the weekly run would. `repo_review_notify.py`
prints the last line of `report` in the owner's weekly packet (or
`product sessions: not recorded`); because notify runs before `main()` launches the
current week's sessions, each week's packet shows the sessions from the week before.

What `scripts/product_user_session.py run --output-dir D` does for each product from
`due_products` (side by side, 30 minutes per agent, no capacity-wait deferral):

1. `due_products` puts `stop_rule.products` first until each has a finished session
   on or after `stop_rule.decided` or is `not measured` (fewest attempts first); the
   28-day interval applies only after that, and attempts, failures and sessions before
   `stop_rule.decided` do not count. `python scripts/product_user_session.py next`
   prints the due products or `0 products due` with the reason when none are due.
2. For each due product, `run` fetches the current commit of the default branch once
   (not `pinned_commit`), clones it into a fresh folder, and installs what the product
   needs. A failed install ends the attempt with the reason `environment`.
3. The user agent gets `docs/ops/PRODUCT_USER_SESSION_PROMPT.md` (with the absolute
   path to `scripts/product_user_session.py` filled in and a progress file passed in
   `progress_files`) through `invoke_agent` with capacity waiting switched off (a
   capacity limit ends the attempt with the reason `capacity`). In the scratch clone,
   with invented data, no network service and no real records, it reads only the
   README and linked user documents (never issues or reviews), writes scenarios and
   expected results before the first run, varies one input at a time, appends a line to
   the progress file after each scenario, and records each wrong or missing result as
   a claim in a `product-user-session/v1` file with `scenarios_run >= 1`.
4. `run` validates the session file with `check` (refusing sessions with zero run
   scenarios or incomplete claims), then starts a second tester from a different agent
   family with `docs/ops/PRODUCT_SECOND_TESTER_PROMPT.md` in a second fresh clone at
   the same commit and a stripped session file holding only `repo`, `commit`, `date`
   and `claims`. It tries to disprove each claim with its own input and records
   `confirmed`, `partly_confirmed` (with `confirmed_part`) or `refuted`, plus
   `intended_by` (`path:line` or `null`).
5. `run` validates the pair with `check` and writes review items with `queue` in the
   uploader's queue format (`issues` list, quality-checked). It leaves out claims the
   second tester did not confirm, claims a document declares intended, and claims
   matching an open issue (per-item marker, exact title, or an issue citing the same
   file with at least half of the claim's distinctive title words). A partly confirmed
   claim is queued as its confirmed part only. A claim matching only a closed issue is
   kept, because it reproduced again: the item names the closed issue in its title and
   body, so the uploader's marker and exact-title checks do not treat it as already
   filed. Reasons for every left-out claim are kept in the queue file's `left_out` list.
6. At the limit of a session, `run` terminates its install and agent processes before
   recording the attempt as failed. A second `run` that finds the lock taken exits
   immediately with that reason.
7. Confirmed items reach GitHub through the same `scripts/upload_repo_review_issues.py
   --top-up` job that files the approved review queue. That mode reads finished session
   queue files from `product-sessions.json`, shares the per-product limit of two open
   repo-review issues, and is blocked by the approved queue's intake hold, upload
   permission, and scope conflicts—not by a separate `--queue` upload.

`python scripts/product_user_session.py report` (reading
`docs/reports/repo-review/product-sessions.json` by default, or explicit `--queue`
files) prints products used, claims, confirmed, already known (matched an open issue),
new (queued), filed (an issue carries the item's marker) and closed with a merged pull
request, per product and in total, followed by the stop-rule result.

**Stop rule.** The owner decided on 2026-12-24 that the six products not yet used go first
(Doc-Lineage, Fine-Art-Archive, learning-management-system, Manager-Database, Ready,
trip-planner). For the stop rule `report` counts the first finished session of each
named product on or after `stop_rule.decided`. After three failed attempts (`capacity`
does not count), a product is `not measured`: it counts as 0 new faults and `report`
names it with its last reason so it cannot block the verdict. When only `capacity`
holds a product back, `report` says `waiting for capacity since <date>` and the next
review tries again. Sessions continue monthly only if those six give at least 4 new
confirmed faults (`stop_rule.min_new_confirmed_faults`); a fault that reproduced after
its issue closed counts as new. `report` prints `pass: continue monthly`, `pending`
while some of the six are unresolved, or
`below the pass number: sessions stopped until stop_rule.decided changes`.

**Switching it off.** Sessions stop automatically when the stop rule fails: `report`
prints `below the pass number: sessions stopped until stop_rule.decided changes`, and
`next` prints `0 products due (below the pass number: sessions stopped until stop_rule.decided changes)`
so `run` starts nothing until `stop_rule.decided` is updated to a later date. To
switch sessions off manually at any time, set `"enabled": false` in
`config/product_user_sessions.json` (`next` prints `0 products due (switched off: enabled is false)`
and `run` starts no session). Setting `"enabled": true` resumes (and updating
`stop_rule.decided` starts a fresh stop-rule window). Passing `--repos` to
`repo_review_coordinator.py` skips product user sessions for that focused run.

Measured cost on 2026-12-24: 3 to 18 minutes and about 100,000 to 300,000 tokens per
product, plus the second tester.

## Local Signals

Local changes are split by how they affect the review:

- `Issues.txt` is a helper/queue file. Changes there are review inputs, not blockers.
- Generated output such as `docs/reports/` is ephemeral and does not block review.
- Other non-generated local changes are surfaced as review-blocking until they are understood, because they may change the implementation being evaluated.
- `workloop-state.md` is local opener/closer lane scratch, not a review input or deliverable; it should not be tracked. See [`LOCAL_LANES.md`](LOCAL_LANES.md) for the lane state/retention/steward contract that the opener (which consumes this review's approved queue) operates under.

Local `.gitnexus/` maps are review inputs, not blockers. The evaluator reads only `.gitnexus/meta.json` to report map freshness, indexed commit, and index size. It does not parse the binary local map. For deeper semantic review, especially repos marked `deeper-review`, use the GitNexus MCP query/context tools against the repo design target, review focus, and implementation paths surfaced in the packet. If a natural-language GitNexus query returns no processes, fall back to Cypher community/process listings before concluding the map has no useful signal.

Refresh GitNexus maps:

- before each weekly review for active repos, which the evaluator now does by default for stale or missing maps;
- after significant local or remote implementation updates land on a repo's default branch;
- before any deeper semantic review where issue generation depends on current call-flow evidence;
- after pushing Workflows changes that alter review automation, templates, or agent handoff behavior.

Use the fleet helper when working from Workflows:

```bash
scripts/gitnexus_fleet.sh index <local-repo-name>
```

If natural-language GitNexus query returns no processes and the repo map has `embeddings: 0`, treat that as a search-mode limitation, not as evidence that no relevant code exists. Use Cypher to list communities and processes, then inspect exact symbols with `context()`.

`pending standardized review` means the worksheet has been queued and evidence still needs to be gathered. It does not mean the design-vs-implementation review has already been completed.

`standard review executed; human decision queued` means the automated evidence pass has run and the repo is ready for the single human decision point.

`decision-brief.md` is the human review surface. It summarizes current progress against the design anchor, readiness for testing/live implementation, candidate issue set, and a compact feedback slot for approve/revise/defer/drop/deeper-review decisions.

`review-execution.md` is the automated execution phase. It gathers evidence for each standard dimension and classifies obvious automated gaps such as missing design sources, missing implementation surfaces, missing tests/workflows, or absent smoke/live-readiness markers. When the local Orchestrator feedback Brain is reachable it also adds the `dynamic_run_evidence` dimension — reverted/abandoned PRs and recurring failures observed in the week's runs — which the static design-vs-implementation pass structurally cannot detect. Dimensions marked `needs human decision` still require semantic review before issue approval.

The liveness dimension exists to catch dry seams: a feature can have code, docs, tests, and a schedule while its durable sink still has zero real rows or no recent output. Do not mark such work complete until the review can trace a real upstream event into the claimed sink/output.

## Archive Use

Archived conversations are not just a source of issue text. They are review precedent:

- what design goal was previously stated;
- what implementation shortcuts were rejected;
- what testing/live-readiness gates were expected;
- what follow-up issues were considered valuable.

Archive-derived candidates still require the standardized review before approval. They should not be copied into remote issues without checking current code and docs.

## Human Decision Point

The human reviews `human-decision-packet.md` and each relevant `design-review.md`, then chooses per repo:

- approve selected issue drafts after the review;
- edit drafts before issue creation;
- request another implementation inspection;
- pause the repo;
- mark the repo `needs-human` with a blocking question;
- ignore the repo for now.

Only approved drafts should flow into the remote issue-intake workflow. After feedback is recorded
and the evaluator has regenerated `approved-issue-queue.json`, upload the approved issue set with:

```bash
python scripts/upload_repo_review_issues.py \
  --queue docs/reports/repo-review/approved-issue-queue.json \
  --apply
```

Without `--apply`, the uploader performs a dry run. With `--apply`, it creates missing labels,
skips open issues with exact matching titles, adds missing review labels to skipped duplicates,
and creates the remaining approved issues in the individual repos. Deeper-review repos are not
uploaded until the deeper review produces a new candidate set and the human approves it.

### Optional local batch authoring

On an applied upload, the uploader first validates the approved queue and removes
already-materialized candidates. It consults the local Orchestrator mirror once
for that remaining batch on `repo-review-uploader`. When `role-prompt` is offered
for at least three new items, it invokes the prompt role with `--output issue_body
--dispatch`, preserving the approved body and evidence trace as authoring context.
The role never files issues. Titles, labels, evidence traces and stable item
markers remain owned by the uploader.

Each role body must pass the weekly quality checks and the fleet's issue-format
validator, and preserve the approved content. The deterministic approval guard
permits prose whitespace formatting only; every word, requirement, evidence
reference, and code span must remain unchanged. It intentionally falls back on
substantive rewrites instead of guessing semantic equivalence or expanding the
owner-approved queue. A rejected, missing, unreadable or invalid body falls back independently
to its already-validated approved body, including when the role exits nonzero
because only part of its batch failed. Failed author output stays in the role's
`manifest.json` with its failed-body/raw-output files. The uploader retains advice,
command output, body-selection reasons and per-created-issue capability receipts in
`upload-authoring.json`. Pass `--authoring-dir PATH` to choose the evidence parent;
the default is `docs/reports/repo-review/prompt-authoring`.

No advisor mirror means the original upload path. A partial mirror still receives
one advisor consult; missing authoring or propensity tools preserve the original
bodies and retain a precondition decline, including its exit status. A failed
decline is local failure evidence, not proof the experiment recorded it.
A smaller or unoffered batch records a
reasoned decline when the advisor supplies an experiment ID. Successful body use
records a trigger against each actual created `owner/repo#N`; it does not claim
later opener pickup, merge, or durability. Dry runs, intake holds and approval
scope conflicts do not invoke a prompt role or bypass their existing gates.

Approved drafts flow through `approved-issue-queue.json`. Opener-lane automations should select from that queue by priority, using `high` before `normal` before `low`, while respecting the repo recorded on each item. Closer-lane automations should continue to sweep PRs, review comments, merge readiness, and verifier status across all active repos rather than focusing on a fixed two-repo list.

### Scorecard approval flow

OpenSSF Scorecard findings are a supplemental candidate source, not an automatic issue creator:

1. The coordinator runs `scripts/repo_review_scorecard.py` and writes `scorecard-scan.json`.
2. `scripts/repo_review_notify.py` surfaces low-scoring checks in `~/Desktop/REPO-REVIEW-ACTION-NEEDED.md`, grouped by repo, with ready-to-paste approval snippets for `config/repo_review_feedback.json`.
3. The human edits `config/repo_review_feedback.json` and sets `decisions.<repo>.scorecard.decision = "approve"` plus explicit `approved_findings` IDs (for example `["scorecard:Branch-Protection"]`). Blanket `approved_candidates: "all"` and `"approved_findings": "all"` do **not** approve Scorecard findings.
4. The human reruns `scripts/repo_review_evaluator.py` to regenerate `approved-issue-queue.json`.
5. Only then may `upload_repo_review_issues.py --apply` publish the approved Scorecard queue items.

The final evaluator pass remains the sole producer of `approved-issue-queue.json`.

## Issue Gate

No issue should be approved unless it states:

- the design commitment or readiness goal;
- the current evidence from code, docs, tests, or archives;
- what behavior is missing;
- for completion or automation claims, the real sink/output evidence that proves the data or user-visible result actually flowed;
- non-goals that prevent scaffold-only completion claims;
- tasks a coding agent can complete;
- acceptance criteria with a failing test, smoke test, or documented live-verification gate.

Approved issue bodies must follow the required agent issue sections from `templates/consumer-repo/docs/AGENT_ISSUE_FORMAT.md`:

- `## Tasks`
- `## Acceptance Criteria`

The weekly queue also includes the recommended sections:

- `## Why`
- `## Scope`
- `## Non-Goals`
- `## Implementation Notes`

Consumer repo reviews must not generate issues for Workflows maintenance, template sync, or cross-repo lane-management work unless that work directly implements repo-local behavior required by the consumer repo design. Those maintenance tasks belong in `stranske/Workflows`.

Completion audits should still use the issue-completion audit workflow before declaring issue work fully done: review feedback, merge state, verifier outcomes, and non-PASS follow-up disposition all matter.

## Approval identity and backlog reconciliation

Candidate positions belong to one negotiated source set. All approval selectors,
including explicit indexes and title patterns, obey the recorded cycle binding.
Every converged-set approval requires an exact per-repository
`approved_converged_synthesized_at` pin, including title selectors and blanket
approval. Changing a global feedback date cannot rebind approval to another
source set. Only an explicit `auto_approve_new` opt-in authorizes unattended
cross-cycle approval; existing high-stakes gates still apply.
An explicit `approved_title_patterns` field is authoritative: empty, invalid or
unmatched patterns select nothing and never fall back to old numeric positions.
An approval pinned to a different `synthesized_at` remains historical approval;
it does not authorize newly reordered or expanded candidates.

Keep historical approvals in `docs/reports/repo-review/approval-ledger.json` using
schema `repo-review-approval-ledger/v1`. The ledger binds an immutable original
approved queue by SHA-256 and accounts for every approved item using repository,
normalized title identity, original item digest and filing evidence. Queue
regeneration imports only unfiled approved snapshots, with their original bodies,
priorities and evidence intact. Filed and unknown-filing entries remain in the
backlog and never re-enter the upload queue. Malformed, incomplete or changed
approval snapshots stop regeneration rather than silently dropping approvals.
Only active repositories are eligible for restoration; pausing a repository preserves
its ledger approvals without placing them in the upload queue. A later independently
approved same-title item with changed body, evidence, priority or labels is retained
under `approval_scope_conflicts` and in the Markdown queue for explicit reconciliation,
including when the original finding is filed or its filing state is unknown. It is
never silently discarded or substituted for the historically approved scope.
Unresolved changed-scope approvals are also retained in
`approval-scope-conflicts.json`, with immutable item digests, so a later cycle
that no longer selects them cannot erase them. Repeated generation is idempotent;
a human resolution must retain the record, mark it `resolved`, and include
`resolution.authority` and `resolution.accepted_item_sha256`, selecting the exact original or changed snapshot. To replace an earlier accepted revision, retain that record with disposition `superseded`, explicit resolution authority, and `resolution.superseded_by_item_sha256` pointing to the newer stored snapshot. References must be present and acyclic; an unresolved successor still holds intake. An accepted changed snapshot replaces the historical scope in future queue regenerations; intake holds still suppress materialization. The store uses a nonblocking writer lock and atomic
replacement, and preserves records for currently inactive repositories. Every retained snapshot and supersession chain is validated before any store replacement, including inactive repositories; routing eligibility is applied only after history validation. Valid paused findings remain preserved without entering the active queue or conflict reminders.
The ledger is local report state and must not be committed with personal reviews.

A reconciled backlog should retain both weeks' source occurrences, identify same-gap
recurrences separately from related or expanded scopes, and preserve pending policy
choices. Similar titles alone do not transfer approval to a new body. Closed issue
status records filing/lifecycle state; it does not prove verifier acceptance.

When the ledger's `intake_hold.active` is true, regenerated queues carry the hold
and `upload_allowed: false`. Approved snapshots are retained in
`held_approved_issues`, while `issues` is empty so older consumers cannot
materialize held work by ignoring the new metadata. The uploader refuses `--apply` before any GitHub
operation. Preserve the owner's hold until explicitly released; approval and intake
authority are separate decisions. Dry-run remains read-only. No weekly review or
reconciliation uploads issues automatically.

## Automatic top-up filing (product repositories)

`config/repo_review_feedback.json` may declare a `top_up` block with `target` (open
repo-review issues per repository) and `repositories` (fleet slug list). The
uploader's `--top-up` mode counts **open** issues that embed the
`<!-- repo-review-item: … -->` marker, then files eligible approved queue items
in candidate-priority order until each listed repository reaches the target. It
skips `priority:low` items, audit-scope candidates, deadlock-derived items, and
items whose tasks name only paths under `tests/`, `docs/`, or `*.md` files. In
this mode deduplication uses marker and exact-title matches only; semantic
near-duplicates are reported to stdout but still filed. Progress prints one line
per repository (`open`, `target`, `filed_now`, `agreed_left`); repositories with
no remaining eligible work end with `0 agreed items left to file`.

Run a dry run first, then apply with the weekly approved queue and ledger paths:

```bash
python scripts/upload_repo_review_issues.py \
  --queue docs/reports/repo-review/approved-issue-queue.json \
  --feedback config/repo_review_feedback.json \
  --ledger docs/reports/repo-review/approval-ledger.json \
  --top-up

python scripts/upload_repo_review_issues.py ... --top-up --apply
```

`--top-up --apply` still refuses queues when `intake_hold.active` is true,
`upload_allowed` is false, or `approval_scope_conflicts` is unresolved, before
any GitHub mutation; it validates issue bodies like the ordinary upload path.
Filed items are recorded
in the approval ledger only after GitHub creation succeeds. Unfiled ledger rows
for top-up repositories are replaced each cycle rather than preserved across
regeneration. A later approval whose scope differs from an item top-up already
filed is recorded in `approval_scope_conflicts`, not dropped. Repeated slugs in
`top_up.repositories` are counted once.

Overlapping `--top-up --apply` runs are unsupported: each run reads the open
count before filing, so two concurrent runs can file past `target`. Run one at
a time (the scheduled job is the only writer).

To stop automatic top-up for a repository, remove it from `top_up.repositories`
(and commit the config change). To pause the entire mode, clear the repository
list or remove the `top_up` block.

Unresolved approved-scope conflicts are a separate materialization hold: they
keep `upload_allowed` false and `issues` empty even after the intake hold is
released. The uploader also rejects such queues before any GitHub mutation.

If a conflict store or reconciled backlog exists but its approval ledger is
missing, regeneration fails closed before replacing the approved queue. Restore
the ledger from its preserved approval evidence; absence is not approval to
ignore the reconciliation hold.
