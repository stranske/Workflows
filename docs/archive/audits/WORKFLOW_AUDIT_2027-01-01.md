# Workflow Audit Report - January 2027

**Generated:** 2027-01-01T06:16:10Z by [Maint 66 run 53099363916](https://github.com/stranske/Workflows/actions/runs/53099363916) at `f2f4d7a05`
**Audit period:** 2026-12-02T00:00:00Z through generation (Maint 66 rounds the 30-day start down to midnight)
**Investigated:** 2027-01-02 UTC, against the run's artifact, GitHub Actions run history and job logs
**Source issue:** [#6944](https://github.com/stranske/Workflows/issues/6944) · previous audit [#5627](https://github.com/stranske/Workflows/issues/5627), [December report](WORKFLOW_AUDIT_2026-12-01.md)

## Result

Nine workflows ranked and three had failures below the minimum sample. Of these twelve:

- Six have had no failure since a named fix or policy change.
- Merge Sync PRs failed in two long bursts that have ended. It has failed once since the window.
- Two are not workflow defects: GitHub's Dependabot job, and Gate rejecting pull requests.
- Maint 79 failed once for a reason its log does not record.
- Two are open:
  1. **Agents Verifier loses verdicts when the API quota is exhausted.** All 31 `failure` runs are on merged pull requests, and none has a later successful run on its branch. No open issue was found for this. See [Open item](#open-item-verifier-verdicts-lost-to-quota).
  2. **Health 68** still reports real consumer drift on its schedule. [#6942](https://github.com/stranske/Workflows/issues/6942) owns it.

No workflow was archived by this audit. Three that were retired during the window had no entry in the retirement ledger; the entries are [added](../ARCHIVE_WORKFLOWS.md#december-2026-retirements).

## Reconciliation with the artifact

`gh run view 53099363916` reports `completed` / `success` on `f2f4d7a05a9f57b75b82f43458399ca0395f407a`, with one job, [Generate workflow audit](https://github.com/stranske/Workflows/actions/runs/53099363916/job/164428616274). `gh run download 53099363916 -n monthly-audit-details` succeeded, so the checks below use the artifact.

| Check | `workflow_stats.json` | Issue | Match |
|---|---:|---:|---|
| Total runs | 201,366 | 201,366 | yes |
| Success | 117,739 | 117,739 | yes |
| Literal `failure` | 5,168 | 5,168 | yes |
| Failed outcomes | 6,236 | 6,236 | yes |
| Decisive outcomes | 123,975 | 123,975 | yes |
| Workflows | 89 | 66 shown + 23 omitted | yes |
| Above 50% / above 20% through 50% / small sample | 6 / 3 / 3 | 6 / 3 / 3 | yes, recomputed from the counts |

Two discrepancies in the issue text:

- **Wrong ID.** The conclusion table gives Health 70 Validate Sync Manifest as `216399177`. The artifact and the original report text both say `219161177`. The counts are right.
- **"Other conclusions" is overstated.** 78,459 is total minus success minus literal `failure`, so it includes the 1,068 `startup_failure` runs already counted as failed outcomes. Total minus decisive is 77,391. The December report recorded the same double count.

The 23 rows omitted from the issue contain no additional ranked workflow. Those with failures are Health 83 (2/15), MAINT-78 (1/12), and the three small-sample rows below.

## How runs were sampled

All failed runs of the twelve workflows were listed per workflow ID through the Actions API (`failure`, `startup_failure`, `timed_out`, `action_required`). Jobs and logs were then read for:

| Workflow | Runs read |
|---|---|
| Startup-failure cohorts | first, middle and last of each, plus the head SHA and time of every run |
| Health 86, Reusable Codex Run, Health 68 | 10 each, evenly spaced |
| Merge Sync PRs | up to 4 on each of the 10 days with failures |
| Agents Verifier `failure` runs | failing step and later comments for all 31; 10 logs |
| Gate | failing job names for 60, evenly spaced; 10 logs |
| Small-sample rows | every failed run, except one of the three Dependabot runs |

A cause is stated for the sampled runs, not proven for every run.

## Startup-failure cohorts

| Workflow ID | Count | First | Last |
|---|---:|---|---|
| `221849251` | 160 | 2026-12-03T00:15:50Z | 2026-12-05T22:22:48Z |
| `226257783` | 160 | 2026-12-03T00:15:51Z | 2026-12-05T22:22:49Z |
| `218468868` | 160 | 2026-12-03T00:15:49Z | 2026-12-05T22:22:50Z |
| `296105698` | 73 | 2026-12-03T00:15:38Z | 2026-12-05T18:07:01Z |

**One shared cause, by inference.** All 553 runs are `pull_request_target`, and the sampled runs created zero jobs and no log. The first three cohorts have the same 82 head SHAs. Auto-lock shares 42 of its 73 with them.

GitHub blocks `pull_request_target` in a public repository until an Actions policy allows it. This repository's policy, "Allow pull_request_target for named agent workflows" (ID 24832), was created at 2026-12-06T15:14:39Z, after the last failure. None of the four has failed at startup since. The [cleanup tracker](../../reports/workflows-cleanup-tracker.md) recorded the block on December 3, and [#6455](https://github.com/stranske/Workflows/issues/6455) confirmed the same cause in a consumer from the run page annotation.

`scripts/workflow_startup_failure_diagnostic.py` found no file error on the last run of each cohort and named this policy as the next check. The annotation itself was not read for these runs, which is why this stays an inference.

Health 45 (184), PR 46 (168) and CI Autofix Loop (157) also had startup failures in this window. They are outside the ranked set and were not sampled.

## Above 50% failed decisive outcomes

| Workflow (ID) | Failed / decisive | Event, run and job | Failing step | Disposition |
|---|---:|---|---|---|
| Create Issue from Verification (Enhanced) (`221849251`), `agents-verify-to-issue-v2.yml` | 160/160 | `pull_request_target`, `startup_failure`: [47001809501](https://github.com/stranske/Workflows/actions/runs/47001809501), [47280021696](https://github.com/stranske/Workflows/actions/runs/47280021696), [47576556424](https://github.com/stranske/Workflows/actions/runs/47576556424) | None: zero jobs, no log | **Resolved by the Actions policy.** The rate is 100% because the other runs were skipped or cancelled, which are not decisive. Keep. |
| Create New PR from Verification (`226257783`), `agents-verify-to-new-pr.yml` | 160/160 | `pull_request_target`, `startup_failure`: [47001811006](https://github.com/stranske/Workflows/actions/runs/47001811006), [47280027421](https://github.com/stranske/Workflows/actions/runs/47280027421), [47576557560](https://github.com/stranske/Workflows/actions/runs/47576557560) | None: zero jobs, no log | **Resolved by the Actions policy**, same reading as above. Keep. |
| Auto-lock dependency PRs (`296105698`), `maint-auto-lock-deps.yml` | 74/112 | 73 `pull_request_target`, `startup_failure`: [47001780650](https://github.com/stranske/Workflows/actions/runs/47001780650), [47551765111](https://github.com/stranske/Workflows/actions/runs/47551765111). One `pull_request`, `failure`: [49705220005](https://github.com/stranske/Workflows/actions/runs/49705220005) ([job](https://github.com/stranske/Workflows/actions/runs/49705220005/job/153112076150)) | 73: zero jobs. One: "Regenerate requirements.lock from its recorded header command" | **Resolved by the Actions policy.** The single `failure` is a correct refusal: the Renovate branch pinned `langchain-core==1.9.1` while `langchain` 1.6 needs 1.9.4 or later. Keep. |
| Health 86 Repeated Failure Alert (`471145648`), `health-86-repeated-failure-alert.yml` | 137/229 | `workflow_run`, `failure`: [52233668727](https://github.com/stranske/Workflows/actions/runs/52233668727) ([job](https://github.com/stranske/Workflows/actions/runs/52233668727/job/161526983690)) through [52666599115](https://github.com/stranske/Workflows/actions/runs/52666599115) ([job](https://github.com/stranske/Workflows/actions/runs/52666599115/job/162987583347)) | "Evaluate workflow streak": `Unknown watched workflow: Merge Sync PRs […]` in all 10 | **Fixed** by [#6616](https://github.com/stranske/Workflows/pull/6616), merged 2026-12-30T05:03Z, which looks the workflow up by file path. Last failure 2026-12-30T02:54Z. After the window: 43 successes, 0 failures. |
| Reusable Codex Run (`218462181`), `reusable-codex-run.yml` | 131/243 | `push`, `failure`: [51925327043](https://github.com/stranske/Workflows/actions/runs/51925327043) and 33 others on `main`; [52088873616](https://github.com/stranske/Workflows/actions/runs/52088873616) is the last | None: zero jobs in all 10, no log | **Fixed** by [#6284](https://github.com/stranske/Workflows/pull/6284), merged 2026-12-26T19:16Z, which brought an inline script back under GitHub's expression limit. Last failure on `main` 2026-12-26T17:57Z. Later ones, to 2026-12-27T09:34Z, are on topic branches. After the window: 4 successes, 0 failures. |
| Merge Sync PRs (`221137962`), `maint-71-merge-sync-prs.yml` | 918/1748 | 913 `workflow_dispatch`, 4 `repository_dispatch`, 1 `schedule`, all `failure`; see the table below | "Check and merge sync PRs" in most samples | **Bursts ended.** 9 failures after 2026-12-27T04:47Z, none from 2026-12-30 to the end of the window. Keep, and watch `target_missing`. |

### Merge Sync PRs by burst

| Dates | Failures | Sampled error | Run and job |
|---|---:|---|---|
| 2026-12-03 | 9 | API quota exhausted (3 of 4); `native_no_impact_promotion_evidence_mismatch` from the LMS handoff (1 of 4) | [47021618003](https://github.com/stranske/Workflows/actions/runs/47021618003) ([job](https://github.com/stranske/Workflows/actions/runs/47021618003/job/143964470084)), [47191645522](https://github.com/stranske/Workflows/actions/runs/47191645522) ([job](https://github.com/stranske/Workflows/actions/runs/47191645522/job/144558480376)) |
| 2026-12-05 to 12-06 | 515 | `13 blocking sync-system failure(s): target_missing`, all 8 samples | [47565978453](https://github.com/stranske/Workflows/actions/runs/47565978453) ([job](https://github.com/stranske/Workflows/actions/runs/47565978453/job/145817699122)) |
| 2026-12-09 to 12-23 | 12 | `target_missing` mostly; one quota, one refused reviewer reassessment | [48325372403](https://github.com/stranske/Workflows/actions/runs/48325372403) ([job](https://github.com/stranske/Workflows/actions/runs/48325372403/job/148378971348)) |
| 2026-12-26 to 12-27 | 377 | `1 blocking sync-system failure(s): error`, all 8 samples; one also logs quota exhaustion | [51944014277](https://github.com/stranske/Workflows/actions/runs/51944014277) ([job](https://github.com/stranske/Workflows/actions/runs/51944014277/job/160600810057)) |
| 2026-12-28 to 12-29 | 5 | `target_missing` (3), quota (1), refused reviewer reassessment (1) | [52629695103](https://github.com/stranske/Workflows/actions/runs/52629695103) ([job](https://github.com/stranske/Workflows/actions/runs/52629695103/job/162864613841)) |

Each long burst repeats one error, so the 892 failures in them look like two held states being re-dispatched, not 892 faults. The December 26 burst fell from 373 failures before [#6314](https://github.com/stranske/Workflows/pull/6314) merged (2026-12-27T04:47Z) to 4 later that day. That change stops one unreadable consumer from ending the pass. The timing fits, but the logs read here give only a summary status, so the link is an inference. What ended the December 5 burst was not established. After the window there is one failure in 43 decisive runs: [53186745352](https://github.com/stranske/Workflows/actions/runs/53186745352), `merge_failed`.

## Above 20% through 50%

| Workflow (ID) | Failed / decisive | Event, run and job | Failing step | Disposition |
|---|---:|---|---|---|
| Health 68 Consumer Sync Drift Check (`224626610`), `health-68-consumer-sync-drift.yml` | 30/62 | `schedule`, `failure`: [52694457174](https://github.com/stranske/Workflows/actions/runs/52694457174) ([job](https://github.com/stranske/Workflows/actions/runs/52694457174/job/163078792203)). `workflow_run`, `failure`: [53095267095](https://github.com/stranske/Workflows/actions/runs/53095267095) ([job](https://github.com/stranske/Workflows/actions/runs/53095267095/job/164415719485)) | "Compare consumer repos to templates" in all 10 | **Owned by [#6942](https://github.com/stranske/Workflows/issues/6942).** See below. |
| Agents Verifier (`218468868`), `agents-verifier.yml` | 191/483 | `pull_request_target`. 160 `startup_failure`: [47001807538](https://github.com/stranske/Workflows/actions/runs/47001807538). 31 `failure`: [52415294984](https://github.com/stranske/Workflows/actions/runs/52415294984) ([job](https://github.com/stranske/Workflows/actions/runs/52415294984/job/162139287503)) | 160: zero jobs. 31: "Record verification event pending" (27), "Record verification event terminal" (2), "Close eligible source issues with rule receipt" (2) | 160 **resolved by the Actions policy**. 31 **open**, see [Open item](#open-item-verifier-verdicts-lost-to-quota). |
| Gate (`216399442`), `pr-00-gate.yml` | 547/2671 | 545 `pull_request`, 2 `workflow_dispatch`, `failure`: [52792382486](https://github.com/stranske/Workflows/actions/runs/52792382486) ([job](https://github.com/stranske/Workflows/actions/runs/52792382486/job/163411285176)), [53095472415](https://github.com/stranske/Workflows/actions/runs/53095472415) ([job](https://github.com/stranske/Workflows/actions/runs/53095472415/job/164416492516)) | Of 60 sampled: Python tests alone 38, lint-format alone 6, `test-quality` with Python tests 3, "resolve Gate PR context" 3, script tests alone 2, other combinations 8 | **Mostly expected signal.** No failed run is on `main`; Gate is rejecting pull request heads. Keep. One of the 10 logs read shows a 180-second timeout in `agents-verifier-context.test.js`. |

**The verifier row's name.** The snapshot labels ID `218468868` "Verifier PR #6928 `head=3a60de7c9089f1bf35d9a5604284f65d4f72ff79`" because Maint 66 uses the latest run title. [PR #6928](https://github.com/stranske/Workflows/pull/6928), `Claude bootstrap for #6905`, has that head and was closed without merging at 2027-01-01T06:49:52Z. It is not among the 31 failures.

**Health 68, scheduled runs against the full window.** The 30 failures are 15 `schedule` and 15 `workflow_run`. Scheduled runs split 15 failed and 15 successful; the other events split 15 failed and 17 successful. Scheduled failures come in groups (December 6 to 8, 12, 16 to 18, 21 to 22, and every day since December 26), so the check does pass at times. #6942 says "Last good scheduled run: never", but run history shows scheduled successes on 15 days, the latest being [51739226947](https://github.com/stranske/Workflows/actions/runs/51739226947) on December 25. The December 30 log reads `blocking 7 repo(s) … drainable 10 (pending_delivery=10); status drift`.

## Fewer than five decisive outcomes

| Workflow (ID) | Failed / decisive | Event, run and job | Failing step | Disposition |
|---|---:|---|---|---|
| Dependabot updates (`220057697`), `dynamic/dependabot/dependabot-updates` | 3/3 | `dynamic`, `failure`: [47022004245](https://github.com/stranske/Workflows/actions/runs/47022004245) ([job](https://github.com/stranske/Workflows/actions/runs/47022004245/job/143965776142)), [47015521008](https://github.com/stranske/Workflows/actions/runs/47015521008) ([job](https://github.com/stranske/Workflows/actions/runs/47015521008/job/143943913471)), [46818150509](https://github.com/stranske/Workflows/actions/runs/46818150509) (log not read) | "Run Dependabot": `security_update_not_possible` for minimatch in `/.github/scripts` | **External, still recurring.** GitHub manages this job, so there is no file to repair or archive. It failed twice more on 2027-01-01, for example [53212473685](https://github.com/stranske/Workflows/actions/runs/53212473685). Same class as December. |
| agents-weekly-metrics (`218568807`), `agents-weekly-metrics.yml` | 1/4 | `schedule`, `failure`: [52237928819](https://github.com/stranske/Workflows/actions/runs/52237928819) ([job](https://github.com/stranske/Workflows/actions/runs/52237928819/job/161540472515)) | "Post summary to tracking issue": API quota exhausted | **Fixed, not yet exercised.** [#6610](https://github.com/stranske/Workflows/pull/6610) (2026-12-29) stopped pinning that step to `github.token`. No scheduled run had followed at the time of the audit. |
| Maint 79 Verifier Corpus Harvest (`320495689`), `maint-79-verifier-corpus-harvest.yml` | 1/4 | `schedule`, `failure`: [47758300062](https://github.com/stranske/Workflows/actions/runs/47758300062) ([job](https://github.com/stranske/Workflows/actions/runs/47758300062/job/146426599786)) | "Harvest realized-outcome cases": `gh pr list` exited non-zero | **Cause not recorded.** The next three schedules passed. `_gh_json` in `scripts/verifier/harvest_verifier_corpus.py` captures stderr and does not print it, so the log cannot say why. Keep. |

## Open item: verifier verdicts lost to quota

- **Evidence.** All 10 sampled logs show `API rate limit exceeded for installation`. By day: 1 on December 9, 4 on December 23, 4 on December 25, 1 on December 26, 5 on December 27, 15 on December 28, 1 on December 29. After the window there are 19 successes and 0 failures, but no change was found that handles this case.
- **Effect.** 27 of the 31 pull requests have no verifier marker comment from the failed run or later. The other four have a `pending` marker and no terminal one.
- **Why one burst costs a verdict.** "Record verification event pending" calls `createTokenAwareRetry` with `env: {}` (`.github/workflows/reusable-agents-verifier.yml:529`), so it has no second token. If it fails, the job stops there, and no later run was found that picked the event up.
- **Why it is not repaired here.** Other callers use `env: {}` deliberately, to keep a write on the workflow token. Whether the marker's readers depend on that author needs checking first. That is a design change to a fleet-wide verifier, outside this audit's tasks.
- **Recovery check for a repair.** In a test, a quota error on that step must leave a state that is retried. In production, every merged pull request whose verifier run failed must later get a terminal marker. Today 0 of 31 have one.

## Workflows with no runs

"Last run" is GitHub's record for the file's current workflow ID. Each file is described in [`WORKFLOWS.md`](../../ci/WORKFLOWS.md), and decisions are in [`workflow-decisions.md`](../../reports/workflow-decisions.md).

| Workflow | Trigger or caller | Last run | Disposition |
|---|---|---|---|
| `maint-39-test-llm-providers.yml` | `workflow_dispatch` | 2026-11-25 | **Keep.** Manual credential check. |
| `maint-48-docs-drift-audit.yml` | `schedule` `0 7 1 * *`, `workflow_dispatch` | 2027-01-01, [53104837934](https://github.com/stranske/Workflows/actions/runs/53104837934) | **Keep; not idle.** It is scheduled for 07:00 on the 1st, after this snapshot. After a 31-day month, the 30-day window misses both runs, so it will be listed again. |
| `agents-keepalive-dispatch-handler.yml` | `repository_dispatch` `codex-pr-comment-command`, sent by `.github/scripts/agents_pr_meta_orchestrator.js` | 2026-11-05 | **Keep.** `agents-pr-meta-v4.yml` still loads the sender, and the decision register names this as the event's only hosted listener. |
| `agents-keepalive-branch-sync.yml` | `workflow_dispatch`, from the fallback in `.github/scripts/keepalive_post_work.js` | never | **Unresolved archive candidate.** Blocker: that fallback still dispatches the file by name, so both must be retired together. Follow-up: [cleanup tracker](../../reports/workflows-cleanup-tracker.md). |
| `maint-91-metrics-retention.yml` | `workflow_dispatch`; `pull_request` on its own script, policy and workflow files | 2026-11-30 | **Keep.** None of those files changed on `main` during the window. |
| `maint-45-cosmetic-repair.yml` | `workflow_dispatch` | 2026-11-26 | **Keep.** Manual repair tool with an [operator guide](../../ops/cosmetic-repair.md). |
| `maint-86-model-promotion-prepare.yml` | `workflow_dispatch` | 2026-11-25 (`failure`, operator input) | **Keep.** Manual rollback preparation. |
| `maint-93-sync-pyproject-from-env.yml` | `workflow_dispatch` on a non-default branch | never under this ID | **Keep.** Manual pin repair, described in [tool version management](../../ci/TOOL_VERSION_MANAGEMENT.md). Renamed in November, so earlier runs sit under the old ID. |
| `agents-model-profile-trial.yml` | `workflow_dispatch` from the Orchestrator trial bridge | 2026-09-04 | **Keep** while the trial profiles are registered, per the [cleanup tracker](../../reports/workflows-cleanup-tracker.md). |
| `agents-debug-issue-event.yml` | `workflow_dispatch` | 2026-11-19 | **Keep.** Manual diagnostic. |
| `maint-88-verifier-runtime-comparison.yml` | `workflow_dispatch` | 2026-11-07 | **Keep.** Its experiment, [#3904](https://github.com/stranske/Workflows/issues/3904), closed on 2026-11-09. The decision register keeps it and notes that a 3.13/3.14 comparison has not been run. |

## Workflows added and removed in the window

From the history of `.github/workflows/` on `main` during the window.

| Workflow | Change | Trigger | Runs in the window |
|---|---|---|---|
| `maint-94-interop-refresh-pins.yml` | Added in [#5686](https://github.com/stranske/Workflows/pull/5686) | `schedule` `30 8 * * 1`, `workflow_dispatch` | 4, all successful, latest [52257773647](https://github.com/stranske/Workflows/actions/runs/52257773647) |
| `maint-95-interop-recipes.yml` | Added in [#5897](https://github.com/stranske/Workflows/pull/5897) | `schedule` `17 10 * * *`, `workflow_dispatch`, and `push` to `main` or `pull_request` on recipe paths | 59, 2 failed, latest [52947348985](https://github.com/stranske/Workflows/actions/runs/52947348985) success |
| `health-86-repeated-failure-alert.yml` | Added in [#6480](https://github.com/stranske/Workflows/pull/6480) | `workflow_run` | 229, ranked above |
| `maint-68-lms-pr46-handoff.yml` | Added in [#5698](https://github.com/stranske/Workflows/pull/5698), removed in [#5700](https://github.com/stranske/Workflows/pull/5700) | `workflow_dispatch` | 1, [47189947159](https://github.com/stranske/Workflows/actions/runs/47189947159) success |
| `agents-capability-check.yml` | Removed in [#6180](https://github.com/stranske/Workflows/pull/6180) | | 356 |
| `agents-auto-label.yml` | Removed in [#6451](https://github.com/stranske/Workflows/pull/6451) | | 7,282 |

The three added workflows that remain are in the [catalog](../../ci/WORKFLOWS.md).

## Parallelism, runtime and caching

Timings come from up to 8 recent successful runs per workflow. These are proposals; no workflow was changed.

| Workflow | Evidence | Finding |
|---|---|---|
| Gate | Wall time 620 to 876 s. In [53099237374](https://github.com/stranske/Workflows/actions/runs/53099237374), 2,597 job-seconds ran in 774 s; [Python 3.14](https://github.com/stranske/Workflows/actions/runs/53099237374/job/164428432593) took 689 s, of which pytest was 639 s. The uv cache hit (524 MB). | Jobs already run in parallel. The slowest Python test job sets the wall time, so that is where a cut would shorten Gate. |
| Reusable 10 (called by Gate) | The same job: `Cache not found for input keys: mypy-Linux -3.14 -…, mypy-Linux-3.14-, mypy-Linux-` | **Proposal.** The folded YAML key contains spaces (`mypy-Linux -3.14`) and the restore keys do not, so the fallback cannot match. Build the key on one line. |
| Merge Sync PRs | [Job](https://github.com/stranske/Workflows/actions/runs/53097854627/job/164423818230), 192 s: receipt cache not found, then `Path(s) specified … do(es) not exist, hence no cache is being saved` | **Proposal.** Skip the save when no receipt was written. This removes a warning; no time saving was measured. |
| Agents Verifier | [Job](https://github.com/stranske/Workflows/actions/runs/53064735962/job/164318397048), 118 s; wall time 221 to 748 s. pip cache not found on any key. | One run only. Check the hit rate over several runs before changing the key. |
| Selftest CI | Wall time 141 to 207 s. [JavaScript Tests](https://github.com/stranske/Workflows/actions/runs/53099237382/job/164428332598) is the longest job at 149 s. | No change. Its Python jobs' cache lines were not read. |
| Maint 52 | 11 to 17 s, [job](https://github.com/stranske/Workflows/actions/runs/53099237259/job/164428227654); linter cache hit | No change. |
| Health 68 | 33 to 141 s. Its first-seen state cache was not found in [53095267095](https://github.com/stranske/Workflows/actions/runs/53095267095). | State cache, not a speed cache. Left to #6942. |
| Health 86 | 14 to 24 s, [job](https://github.com/stranske/Workflows/actions/runs/53098191109/job/164424873385); no cache lines in the log | No change. |

**Not measured:** the startup-failure runs have no jobs to time. Dependabot, weekly metrics, Maint 79, Auto-lock and Reusable Codex Run were not timed.

## Documentation

| Surface | Result |
|---|---|
| [`ARCHIVE_WORKFLOWS.md`](../ARCHIVE_WORKFLOWS.md#december-2026-retirements) | **Updated.** Adds the three December retirements with reasons and recovery commands. |
| [`ARCHIVE_PLANS.md`](../ARCHIVE_PLANS.md#workflow-audit-reports), [procedure](../../ci/WORKFLOW_AUDIT_PROCEDURE.md), [cleanup tracker](../../reports/workflows-cleanup-tracker.md) | **Updated** with this report and the carried-forward candidate. |
| [`LABELS.md`](../../LABELS.md) | **No change needed.** It names neither removed workflow; #6451 removed the Auto-Label references with the file. |
| [`WORKFLOW_GUIDE.md`](../../WORKFLOW_GUIDE.md) | **No change needed.** It names neither removed workflow. |
| Consumer sync | This audit changes no synced file. `templates/consumer-repo/docs/LABELS.md` did change in the window. It matches in Manager-Database and trip-planner and differs in Counter_Risk, so delivery is incomplete there; [#6261](https://github.com/stranske/Workflows/issues/6261) tracks that drift. Both removed workflows are gone from all three. Other consumers were not checked. |
| API wrapper guard | `python scripts/check_api_wrapper_guard.py --all`: "No API guard violations detected." |
