# Workflow Audit Report - December 2026

**Generated:** 2026-12-01T06:23:26Z by [Maint 66 run 46590028906](https://github.com/stranske/Workflows/actions/runs/46590028906) at `9a082dbc9`
**Audit period:** Last 30 days through generation
**Investigated:** 2026-12-01, against GitHub Actions run history and logs
**Source issue:** [#5627](https://github.com/stranske/Workflows/issues/5627) · previous audit [#4770](https://github.com/stranske/Workflows/issues/4770), [November report](WORKFLOW_AUDIT_2026-11-19.md)

## Executive summary

| Metric | Count |
|--------|------:|
| Total runs | 187,481 |
| Successful | 127,118 |
| Literal `failure` | 6,977 |
| Failed outcomes (ranking numerator) | 7,022 |
| Decisive outcomes (ranking denominator) | 134,140 |
| Other conclusions (not decisive: cancelled, skipped, neutral, pending; total minus decisive) | 53,341 |
| Success rate (success / all runs, descriptive only) | 67% |

The issue body's 53,386 "other" figure is total minus `success` minus literal `failure`, so it double-counts the 45 `timed_out`/`startup_failure`/`action_required` runs already in the failed outcomes; this table uses total minus decisive. The rates in this report are the issue's: failed outcomes divided by decisive outcomes over the window. Two things limit them. A rate covers all 30 days, so a failure class fixed mid-window still ranks. Run listings return at most 1,000 runs per query, so for the three highest-volume workflows (Keepalive Loop Reporter, Maint 46, Health 68) this report samples recent failures and gives per-day counts from the filtered failure listing, not a full replay.

**Result.** Of the five workflows above 50%, four were already fixed or retired on `main` before the audit ran: their last failure predates the fixing commit. The fifth is GitHub's Dependabot security-update job, which this repository's files do not define. Maint 66 labelled that job with its last run title. Two repo-local defects were reproducible and are fixed in this PR:

1. **Agents 63 Issue Intake** failed red on issue events that request no routing. In a sample of every sixth failed run since 2026-11-01 (20 of 121), this cause accounted for 17.
2. **Maint 66** printed GitHub-managed dynamic jobs under their per-run title. It also listed retired or renamed workflow files as if they were live. This is why Maint 93 appeared both as ranked and as not run.

| Item | Disposition |
|------|-------------|
| API wrapper guard | `python scripts/check_api_wrapper_guard.py --all` on `main` at `9a082dbc9`: exit 0, "No API guard violations detected." |
| Agents 63 Issue Intake | **Fixed in this PR**: an `issues` event with no `agent:*` label sets `no_agent=true` and skips the bridge, as the consumer `check_labels` gate already does |
| Maint 66 ranking labels | **Fixed in this PR**: `dynamic/` jobs are labelled by definition path, and ranked rows whose `.github/workflows/` file is absent say "definition absent from default branch (retired or renamed)" |
| Maint 65 Sync Label Docs | Retired in [#5385](https://github.com/stranske/Workflows/pull/5385); entry added to [`ARCHIVE_WORKFLOWS.md`](../ARCHIVE_WORKFLOWS.md#maint-65-sync-label-docs) |
| Duplicate Detection, Keepalive Loop Reporter, Maint - Sync pyproject | Already fixed on `main` before this audit; see the rows below |

## Workflows above 50% failed decisive outcomes

| Workflow (id) | File | Rate | Root cause | Disposition |
|---------------|------|------|------------|-------------|
| Dependabot `npm_and_yarn` security update (220057697) | `dynamic/dependabot/dependabot-updates` (GitHub-managed, no file in this repository) | 8/8 | All 8 failures from 2026-11-05 to 2026-11-15, for example [43750454571](https://github.com/stranske/Workflows/actions/runs/43750454571). Dependabot reported `security_update_not_possible` and `dependency_file_not_supported` for fast-xml-parser, glob and minimatch across `/.github/scripts` and the vendored `verifier_correction_artifact_sdk` trees. No run since 2026-11-15. | **External, not repo-local.** Renovate owns dependency updates here. Maint 66 already grouped these runs under one `workflow_id`, as the November report required, but labelled the row with the last run's title. **Fixed in this PR:** the row now reads `Dynamic job dynamic/dependabot/dependabot-updates`. |
| Maint 65 Sync Label Docs (218736776) | `maint-65-sync-label-docs.yml` (deleted) | 6/6 | Every run failed in "Sync to consumer repos". For example, [46083444615](https://github.com/stranske/Workflows/actions/runs/46083444615) got `GH013: Repository rule violations` pushing directly to `stranske/Portable-Alpha-Extension-Model` `main`. | **Retired** in [#5385](https://github.com/stranske/Workflows/pull/5385) (merged 2026-11-28 02:24 UTC). The last run, at 2026-11-27 23:36 UTC, predates the merge. No branch-only runs exist: all six were `push` on `main`. Replacement: consumer `docs/LABELS.md` arrives through the Maint 68 manifest sync, and Workflows-Integration-Tests receives it through Maint 69. Recorded in [`ARCHIVE_WORKFLOWS.md`](../ARCHIVE_WORKFLOWS.md#maint-65-sync-label-docs) and [`WORKFLOWS.md`](../../ci/WORKFLOWS.md). |
| Duplicate Detection (222110652) | `agents-dedup.yml` | 119/143 | Every failure in the window falls between 2026-10-17 and 2026-11-21 04:26 UTC. The last one, [44866108165](https://github.com/stranske/Workflows/actions/runs/44866108165), shows `ModuleNotFoundError: No module named 'tools.embedding_provider'`, the sparse-checkout gap that [#4927](https://github.com/stranske/Workflows/pull/4927) fixed. | **Already fixed on `main`.** The last 200 runs show 0 failures since 2026-11-21, and 24 successes from 2026-11-25 onward. No regression was reproduced, so `scripts/langchain/issue_dedup.py` is unchanged. `tests/workflows/test_agents_dedup_sparse_checkout.py` now rebuilds the job's sparse checkout and imports the matcher from it, so a dropped path fails CI instead of every issue-open run. |
| Maint - Sync pyproject from versions.env (220057686) | `maint-sync-env-from-pyproject.yml` (old path, now deleted) → `maint-93-sync-pyproject-from-env.yml` (id 433917684) | 6/8 | The six failures were `push` runs on `main` from 2026-11-03 to 2026-11-09. For example, [42622854064](https://github.com/stranske/Workflows/actions/runs/42622854064) got `GH013 … push declined due to repository rule violations` committing pins back to `main`. | **Already fixed on `main`.** [#4989](https://github.com/stranske/Workflows/pull/4989) (2026-11-22) limited it to manual dispatch on a non-default branch, and the two later runs succeeded. **Why it was both ranked and "not run":** [#5548](https://github.com/stranske/Workflows/pull/5548) (2026-11-28) renamed the file. GitHub gave the new path a new `workflow_id` with zero runs, so the not-run check (which matches exact paths) listed it. The old id still carried the failures. **Fixed in this PR:** the ranked row now says its definition is absent from the default branch. |
| Keepalive Loop Reporter (227032001) | `agents-keepalive-loop-reporter.yml` | 800/1248 | By day, from the filtered failure listing: 785 failures on 2026-11-02 to 2026-11-18, 2 on 2026-11-21, then 42 on 2026-11-25 to 2026-11-27. Runs sampled on 2026-11-06, 11-17 and 11-27 ([42311869274](https://github.com/stranske/Workflows/actions/runs/42311869274), [44199313268](https://github.com/stranske/Workflows/actions/runs/44199313268), [46082463098](https://github.com/stranske/Workflows/actions/runs/46082463098)) all failed with an unhandled `HttpError: Not Found` from `GET git/ref/heads/keepalive-authority-state`. Workflows has never created that branch. | **Already fixed on `main`.** [#5383](https://github.com/stranske/Workflows/pull/5383) (merged 2026-11-28 01:07 UTC) treats a proven-absent authority branch as "no replay state". In the 500 most recent runs (2026-11-28 to 2026-12-01) there are 7 failures, 167 successes and 326 skips. The 7 are the deliberate alarm from [#5384](https://github.com/stranske/Workflows/pull/5384): an upstream round that *failed* without a verifiable dispatch classification keeps the reporter red (`unassociated run has no verified dispatch classification`, for example [46481111086](https://github.com/stranske/Workflows/actions/runs/46481111086)). They mirror real upstream failures and are not a reporter bug. No change. |

## Workflows from 20% through 50%

The issue gave two reusable workflows by display name. Their files are `reusable-11-ci-node.yml` and `reusable-10-ci-python.yml`; the paths `reusable-node-ci.yml` and `reusable-ci.yml` do not exist.

| Workflow (id) | File | Rate | Root cause | Disposition |
|---------------|------|------|------------|-------------|
| Reusable 11 Node CI (217702254) | `reusable-11-ci-node.yml` | 4/8 | All four were manual `workflow_dispatch` validation runs on 2026-11-25 and 11-26, two on `cleanup/node-quality-1805` and two on `main`. [45676925366](https://github.com/stranske/Workflows/actions/runs/45676925366) failed "Check formatting (Prettier)". Each was followed within minutes by a green run on the same ref ([45677049995](https://github.com/stranske/Workflows/actions/runs/45677049995), [45882340385](https://github.com/stranske/Workflows/actions/runs/45882340385)). | Expected signal from operator validation during cleanup PRs. Not reproducible on `main`. Keep. |
| Agents 63 Issue Intake (216399410) | `agents-63-issue-intake.yml` | 123/275 | 120 of the 121 failures listed since 2026-11-01 were `issues` events. A sample of every sixth run (20) found 17 failing `bridge_preflight` with `Expected exactly one agent:* label; found 0`. Two were `Unknown agent key: vibe`, a deliberate fail-closed result for an unregistered agent label, which this PR keeps. One was a manual dispatch. The job's `if:` admits any label containing `agent:`/`agents:`, which includes control labels (`agents:format`, `agents:formatted`, `agents:paused`) and the `unlabeled` event for the last agent label. Reproduced from issue timelines. On #5554, `agent:cursor` was removed at 23:04:39 and [46321290534](https://github.com/stranske/Workflows/actions/runs/46321290534) went red. On #5557, `agents:paused` was removed with no agent label present and [46564380494](https://github.com/stranske/Workflows/actions/runs/46564380494) went red. On #5525, `agents:format` was swapped for `agents:formatted` and [46151100247](https://github.com/stranske/Workflows/actions/runs/46151100247) went red. | **Fixed in this PR.** An `issues` event with no agent label now sets `no_agent=true`, logs `bridge not started` and exits green, and `agent_bridge` requires `no_agent != 'true'`. This matches the consumer template's `check_labels` gate. A manual dispatch with no agent label, and any event with two agent labels, still fail. Tests: `agent-delegation-policy-intake.test.js` and `test_issue_intake_label_contract.py`. |
| Health 40 Repo Selfcheck (216399427) | `health-40-repo-selfcheck.yml` | 4/9 | Three scheduled runs (2026-11-02, 11-09 and 11-16, for example [43819301872](https://github.com/stranske/Workflows/actions/runs/43819301872)) failed with `Unlisted file(s) at repo root are not on config/root-allowlist.txt`. That is the check doing its job. One manual run on 2026-11-28 ([46125715333](https://github.com/stranske/Workflows/actions/runs/46125715333)) hit `API rate limit exceeded for installation`. | Real signal plus an external API budget. The last three runs succeeded, including the 2026-11-30 schedule. Keep. |
| Maint 46 Post CI (216399435) | `maint-46-post-ci.yml` | 1211/2877 | All 13 failures sampled across 2026-11-26 to 11-30 failed in "Gate failure issue and snapshot" with `HttpError: API rate limit exceeded for installation`, for example [46327797843](https://github.com/stranske/Workflows/actions/runs/46327797843). This is the same class the November audit recorded. | External: the shared installation API budget was exhausted during fleet bursts. Failures fell from 72 on 2026-11-28 to 2 on 2026-11-30, and the 2026-12-01 runs are green. No repo-local bug was reproduced. Keep and monitor at the next audit. |
| Reusable 10 Python CI (216399444) | `reusable-10-ci-python.yml` | 2/5 | Both were manual dispatches on 2026-11-25 on cleanup branches (`cleanup/reusable10-dispatch-timeout` and `cleanup/verifier-python-scope-0504`, [45572577030](https://github.com/stranske/Workflows/actions/runs/45572577030)) testing in-flight definitions. Each branch went green on its next dispatch. | Operator validation of branch definitions. Not reproducible on `main`. Keep. |
| Maint 84 Prune Agent Stubs (295517146) | `maint-84-prune-agent-stubs.yml` | 2/7 | Scheduled runs on 2026-11-09 and 11-16 ([43830898674](https://github.com/stranske/Workflows/actions/runs/43830898674)) failed in "Commit deleted stubs" with `GH013: Repository rule violations` on direct push to `main`. | Already resolved: the four runs since 2026-11-20 all succeeded (latest [46379899887](https://github.com/stranske/Workflows/actions/runs/46379899887)). Keep. |
| Health 68 Consumer Sync Drift Check (224626610) | `health-68-consumer-sync-drift.yml` | 581/2500 | Most sampled failures fail "Compare consumer repos to templates" with the `Consumer repo drift detected` warning and publish a drift alert. That is the check's purpose. Two `push` runs on 2026-11-28 ([46126041203](https://github.com/stranske/Workflows/actions/runs/46126041203)) failed with `No usable GitHub token available for consumer repo contents reads`, during the same installation rate-limit burst. | Signal. Drift is repaired through Maint 68, not by patching consumers (non-goal). The latest 100 runs (2026-11-28 to 12-01) contain no failure: 7 successes and 93 skips. Keep. |

## Fewer than five decisive outcomes

| Workflow | File | Failed / decisive | Classification |
|----------|------|-------------------|----------------|
| Maint 45 Cosmetic Repair | `maint-45-cosmetic-repair.yml` | 3/4 | Manual dispatches on 2026-11-25 and 11-26 (`main` and two fix branches): nested pytest did not use the job's venv. Fixed by [#5165](https://github.com/stranske/Workflows/pull/5165), and the next dispatch [45742682797](https://github.com/stranske/Workflows/actions/runs/45742682797) succeeded. Manual utility, keep. |
| Create Issue from Verification (Enhanced) | `agents-verify-to-issue-v2.yml` | 3/3 | Three `startup_failure` runs on 2026-11-09 (`pull_request_target` from three PR branches at once). Later runs are label-gated skips with no startup failure. Event-driven, keep. |
| Create New PR from Verification | `agents-verify-to-new-pr.yml` | 3/3 | The same three PRs on 2026-11-09, also `startup_failure`. No recurrence. Event-driven, keep. |
| Health 41 Repo Health | `health-41-repo-health.yml` (deleted) | 2/4 | The 2026-11-02 and 11-09 schedules reported that `main` no longer required `Gate / gate`. Retired, with Health 40 as its replacement, per [`ARCHIVE_WORKFLOWS.md`](../ARCHIVE_WORKFLOWS.md#health-41-repo-health-cohesion-review-round-2-d9). |
| Agents 64 Verify Agent Assignment | `agents-64-verify-agent-assignment.yml` | 1/2 | Manual dispatch on 2026-11-21: issue #4684 had an agent label but no valid assignee. That is the check working, and a dispatch 40 seconds later succeeded. Manual utility, keep. |
| Maint 66 Monthly Audit | `maint-66-monthly-audit.yml` | 1/4 | The 2026-11-01 schedule exited 5, before the November ranking fix. The December schedule (run 46590028906) succeeded. Scheduled, keep. |
| Maint 86 Model Promotion Prepare | `maint-86-model-promotion-prepare.yml` | 1/1 | Manual dispatch on 2026-11-25: `input error: expected an evaluated benchmark report` (exit 2), which is an operator input. Manual utility, keep. |

## Workflows not run this period

| Workflow | Trigger | Classification |
|----------|---------|----------------|
| `agents-model-profile-trial.yml` | `workflow_dispatch` only (trial bridge inputs) | **Manual.** This is the Orchestrator-dispatched single-arm trial shim. 8 runs in total, the last on 2026-09-04. Keep while the trial plumbing is registered in `.github/agents/registry.yml`. |
| `maint-93-sync-pyproject-from-env.yml` | `workflow_dispatch` only, non-default branch | **Manual, renamed.** Zero runs under its new id because [#5548](https://github.com/stranske/Workflows/pull/5548) renamed it on 2026-11-28. Its runs before that are under the old `maint-sync-env-from-pyproject.yml` id, ranked above. Keep. |
| `agents-keepalive-branch-sync.yml` | `workflow_dispatch` only; fallback dispatch from `keepalive_post_work.js` | **Unused to date.** GitHub reports 0 runs ever. The keepalive post-work fallback that dispatches it has never fired in Workflows. Not removed, because the dispatcher still references it (non-goal). Recorded as a removal candidate in the [cleanup tracker](../../reports/workflows-cleanup-tracker.md). |

## Parallelism, runtime and caching

No workflow runtime or caching change was in scope for #5627. The failure classes found here are rate-limit bursts (Maint 46, Health 40, Health 68) and event-gate noise (Agents 63). Neither is a runtime or caching problem. Going by the sample, the Agents 63 fix removes roughly 100 red runs a month.

## Documentation

| Surface | Change |
|---------|--------|
| [`ARCHIVE_WORKFLOWS.md`](../ARCHIVE_WORKFLOWS.md) | Maint 65 retirement and replacement path |
| [`docs/ci/WORKFLOWS.md`](../../ci/WORKFLOWS.md) | Maint 65 note links the archive entry |
| [`WORKFLOW_AUDIT_PROCEDURE.md`](../../ci/WORKFLOW_AUDIT_PROCEDURE.md) | December report linked; dynamic and absent-definition labels described |
| [`docs/keepalive/Agents.md`](../../keepalive/Agents.md) | Root preflight's no-agent-label behaviour on issue events |
| `docs/LABELS.md`, `docs/WORKFLOW_GUIDE.md` | No change. Label triggers and operator procedures are unchanged: the agent-label contract is the same, and only the red run on no-agent events is gone. |
| Consumer sync | Not required. Both fixes are root-only (`agents-63-issue-intake.yml` and Maint 66); the consumer intake already skipped. |

## Validation

```text
python scripts/check_api_wrapper_guard.py --all
→ exit 0, "No API guard violations detected."

pytest tests/langchain/test_issue_dedup.py tests/scripts/test_issue_dedup_smoke.py \
  tests/scripts/test_check_api_wrapper_guard.py \
  tests/workflows/test_maint66_monthly_audit_stats.py \
  tests/workflows/test_maint66_monthly_audit_issue_body.py
→ 142 passed. The issue names tests/scripts/test_issue_dedup.py; that suite moved to
  tests/langchain/test_issue_dedup.py in #5426, so the old path collects nothing.

python scripts/validate_workflow_yaml.py
→ exit 0
pytest tests/scripts/test_validate_workflow_yaml.py tests/workflows/test_workflows_doc_links_resolve.py
→ 8 passed
```

---

*Archived 2026-12-01. At the next Maint 66 run, check that Agents 63 has left the review band and that no ranked row is labelled with a Dependabot run title.*
