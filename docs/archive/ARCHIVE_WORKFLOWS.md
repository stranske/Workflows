# Workflow retirements and renames

Use this ledger to translate an old filename or identify what replaced a retired workflow. The [current catalog](../ci/WORKFLOWS.md) gives the Actions name, source and purpose of each maintained workflow.

## November 2026 WFv1 filename changes

These six workflows moved within Workflows. Use the new filename for a CLI dispatch or Actions link. Historical run receipts retain the filename used at the time. The [pre-migration tree](https://github.com/stranske/Workflows/tree/114af08b46ed714e139691b6691d465fb16ac567/.github/workflows) preserves their original definitions.

| Previous filename | Current filename |
| --- | --- |
| `health-codex-auth-check.yml` | [`health-46-codex-auth-check.yml`](../../.github/workflows/health-46-codex-auth-check.yml) |
| `health-cursor-auth-check.yml` | [`health-77-cursor-auth-check.yml`](../../.github/workflows/health-77-cursor-auth-check.yml) |
| `health-muse-auth-check.yml` | [`health-79-muse-auth-check.yml`](../../.github/workflows/health-79-muse-auth-check.yml) |
| `maint-metrics-retention.yml` | [`maint-91-metrics-retention.yml`](../../.github/workflows/maint-91-metrics-retention.yml) |
| `maint-sync-action-versions.yml` | [`maint-92-sync-action-versions.yml`](../../.github/workflows/maint-92-sync-action-versions.yml) |
| `maint-sync-env-from-pyproject.yml` | [`maint-93-sync-pyproject-from-env.yml`](../../.github/workflows/maint-93-sync-pyproject-from-env.yml) |

## Archived

### Registered workflows after retirement

From a checkout of the repository, list its registered workflow paths and states.

```sh
gh api --paginate 'repos/{owner}/{repo}/actions/workflows' --jq '.workflows[] | [.path, .state] | @tsv'
```

Compare a path against the default branch and the workflow’s run history before changing its state. Entries can belong to another branch.

Maint 47 previously advertised a disable sweep. Its [manual workflow](https://github.com/stranske/Workflows/blob/6e8e0b35ba6ff0afc8caf47cd016ca1f4f576a39/.github/workflows/maint-47-disable-legacy-workflows.yml) invoked a [helper](https://github.com/stranske/Workflows/blob/6e8e0b35ba6ff0afc8caf47cd016ca1f4f576a39/tools/disable_legacy_workflows.py) with stubbed list and update methods and no command-line entry point. GitHub reported zero runs before retirement.

### November 2026 retirement (Issue #4770 / PR #4771)

| Removed workflow | Reason | Replacement |
|------------------|--------|-------------|
| `maint-47-disable-legacy-workflows.yml` | Inert manual “disable legacy” sweep; helper never implemented end-to-end | Individual retirements continue via this ledger plus `gh workflow disable` |

Verification (2026-11-21): the YAML file is absent from `.github/workflows/`. The November Maint 66 “not run” audit classified the remaining fleet via [`scripts/workflow_inventory_audit.py`](../../scripts/workflow_inventory_audit.py) and recorded dispositions in [`audits/WORKFLOW_AUDIT_2026-11-19.md`](audits/WORKFLOW_AUDIT_2026-11-19.md).

### Maint 65 Sync Label Docs

`maint-65-sync-label-docs.yml` pushed `templates/consumer-repo/docs/LABELS.md` directly to each consumer's default branch. Branch rules rejected those pushes (`GH013: Repository rule violations`), and all 6 runs in the December 2026 audit window failed ([audit report](audits/WORKFLOW_AUDIT_2026-12-01.md)). [PR #5385](https://github.com/stranske/Workflows/pull/5385) retired it on 2026-11-28. No run exists after the merge.

Replacement: consumer `docs/LABELS.md` arrives through the Maint 68 manifest sync ([`maint-68-sync-consumer-repos.yml`](../../.github/workflows/maint-68-sync-consumer-repos.yml)) as a reviewed PR in each consumer. Workflows-Integration-Tests receives it through the Maint 69 apply step ([`maint-69-sync-integration-repo.yml`](../../.github/workflows/maint-69-sync-integration-repo.yml)).

The [original workflow](https://github.com/stranske/Workflows/blob/013aa699f80a6afa09749c7a016a1279b7fe9c70/.github/workflows/maint-65-sync-label-docs.yml)
has SHA-256 `774dd6db6d840cbe977c1ab0f2c728907c278e17d898da4035dd26e9c1ea4bad`.
Recover it from Git:

```sh
git show 013aa699f80a6afa09749c7a016a1279b7fe9c70:.github/workflows/maint-65-sync-label-docs.yml
```

### December 2026 retirements

Recorded by the [January 2027 audit](audits/WORKFLOW_AUDIT_2027-01-01.md). All three files are absent from `.github/workflows/` on `main`.

| Removed workflow | Reason | Replacement |
|------------------|--------|-------------|
| `maint-68-lms-pr46-handoff.yml` | One-time LMS handoff, completed. Added and removed on 2026-12-03 ([PR #5700](https://github.com/stranske/Workflows/pull/5700)) | None needed; its one run [succeeded](https://github.com/stranske/Workflows/actions/runs/47189947159) |
| `agents-capability-check.yml` | The opener and closer lanes decide what an agent can start and what is checked after the merge. Retired 2026-12-24 ([PR #6180](https://github.com/stranske/Workflows/pull/6180)) | Opener and closer lanes; the consumer copy is removed through the [sync manifest](../../.github/sync-manifest.yml) |
| `agents-auto-label.yml` | Issue filers set routing and priority labels directly. Retired 2026-12-29 ([PR #6451](https://github.com/stranske/Workflows/pull/6451)) | Labels set at filing; the consumer copy is removed through the [sync manifest](../../.github/sync-manifest.yml) |

Recover a file from Git and compare its SHA-256:

```sh
git show 5174e07c81665a1b23f7dd70fc3371f484f66a71:.github/workflows/maint-68-lms-pr46-handoff.yml
git show 082bb780b392526e9cb76925e6e98b816592e0ae:.github/workflows/agents-capability-check.yml
git show 26b737890a4ebf64a19328415420a50bcf7c0d98:.github/workflows/agents-auto-label.yml
```

| Filename | SHA-256 |
| --- | --- |
| `maint-68-lms-pr46-handoff.yml` | `973dff6fb505d2dc133b9ac6426aeefad26047005ec5cb0141b6736c82fdc56b` |
| `agents-capability-check.yml` | `430026f317f429572c9f618bdece84813ccf8826fd0d2f813d27e6e5f21a0230` |
| `agents-auto-label.yml` | `07e2adefe162b7b53abdc98d1987cfad0df2e5b8d73022a63d5824317d853b8c` |

### CI signature guard

The standalone `health-43-ci-signature-guard.yml` verified a static fixture pair
on selected PRs and main pushes. [PR #4934](https://github.com/stranske/Workflows/pull/4934)
added the same verification command and committed fixtures to the ordinary
[fixture test suite](../ci/WORKFLOWS.md#ci-signature-guard-fixtures) in
`pr-00-gate.yml` and `selftest-ci.yml`.
Health 44 continues to read the shared fixtures for its summary.

The [original workflow](https://github.com/stranske/Workflows/blob/5fcd51d31705496c1d8d18d264dfce72767a1ba4/.github/workflows/health-43-ci-signature-guard.yml)
has SHA-256 `d17dd0fc3785320ba919bd83b04f31fe772db623d33e687f68cf831d3a4fb70e`.
Recover it from Git:

```sh
git show 5fcd51d31705496c1d8d18d264dfce72767a1ba4:.github/workflows/health-43-ci-signature-guard.yml
```

### Health 41 Repo Health (cohesion review round 2, D9)

`health-41-repo-health.yml` wrote a Monday table of stale branches, stale pull
requests and unassigned issues to its run summary, which nothing read, and
repeated the default-branch protection check that the
[Health 40 self-check](../../.github/workflows/health-40-repo-selfcheck.yml)
already reports on its tracker issue. It spent one API call per branch on each
run. Its only failure path (`health_tracker_issue.js`) was removed with it. The
self-check replaces it: `health-41-repo-health.yml` → `health-40-repo-selfcheck.yml`.

The [original workflow](https://github.com/stranske/Workflows/blob/27f69f05fff0ff215fd0d8e63d9389bb7bb529be/.github/workflows/health-41-repo-health.yml)
has SHA-256 `c60c392527ad3f17be82c434b012e3f9891ca59d376ddcf0ce7d4a323f536df3`.
Recover it from Git:

```sh
git show 27f69f05fff0ff215fd0d8e63d9389bb7bb529be:.github/workflows/health-41-repo-health.yml
```

### Legacy verify-to-issue v1

The disabled [v1 definition](https://github.com/stranske/Workflows/blob/d884606ce6ec93b67029bf081ad509a25fdbe39c/archives/deprecated-workflows/agents-verify-to-issue.yml) is preserved in Git at `d884606ce6ec93b67029bf081ad509a25fdbe39c`. Its SHA-256 is `f9409273791aec983766cb9562d8fb36dd519bd3ce9da9c677977173afc95b63`. Recover the original bytes with `git show d884606ce6ec93b67029bf081ad509a25fdbe39c:archives/deprecated-workflows/agents-verify-to-issue.yml`.

In Workflows, [verify-to-issue v2](../../.github/workflows/agents-verify-to-issue-v2.yml) handles the `verify:create-issue` label on merged pull requests. Managed consumer repositories receive that route through the [PR Event Hub](../../templates/consumer-repo/.github/workflows/agents-80-pr-event-hub.yml).

### Maintenance sweep (Issue #2823)
- `ci.yml` → [`pr-00-gate.yml`](../../.github/workflows/pr-00-gate.yml) — Gate now fans out to the reusable Python matrix so the standalone CI wrapper is redundant.
- `docker.yml` → [`pr-00-gate.yml`](../../.github/workflows/pr-00-gate.yml) — The Gate workflow’s Docker smoke job replaces the legacy bespoke Docker entry point.
- `gate.yml` → [`pr-00-gate.yml`](../../.github/workflows/pr-00-gate.yml) — Consolidated Gate orchestrator supersedes the historical aggregator wrapper.
- `docs-only.yml` → [`pr-00-gate.yml`](../../.github/workflows/pr-00-gate.yml) — Gate’s docs-only detection and summary comment absorb the bespoke notice workflow.
- `pr-14-docs-only.yml` → [`pr-00-gate.yml`](../../.github/workflows/pr-00-gate.yml) — The numbered docs-only fast path stays removed; Gate enforces the same checks.
- `pr-status-summary.yml` → Gate summary job (`.github/workflows/pr-00-gate.yml`, job `summary`) — The inline summary now owns the single PR comment, eliminating duplicate reporting.
- `ci-matrix-summary.yml` → Gate summary job (`.github/workflows/pr-00-gate.yml`, job `summary`) — Coverage and failure rollups ride the Gate summary instead of the retired matrix helper.
- `check-failure-tracker.yml` → Gate summary job (`.github/workflows/pr-00-gate.yml`, job `summary`) — The post-CI summary now maintains the failure-tracker issue directly.
- `repo-health-self-check.yml` → [`health-40-repo-selfcheck.yml`](../../.github/workflows/health-40-repo-selfcheck.yml) — The WFv1 “health 40” refactor replaced the ad-hoc repo self-check job.
- `repo-health-nightly.yml` moved to [Health 41](https://github.com/stranske/Workflows/blob/faef44e7b4f9d621cd4b34b9401c8b3b8b87d50b/.github/workflows/health-41-repo-health.yml) before its retirement. [Health 40 Repo Selfcheck](../../.github/workflows/health-40-repo-selfcheck.yml) now checks required contexts. The weekly stale-branch, pull-request and unassigned-issue tables ended with Health 41.
- `ci-signature-guard.yml` first moved to the numbered health guard. The [signature fixture test](../ci/WORKFLOWS.md#ci-signature-guard-fixtures) now runs in Gate and main Selftest.
- `agents-47-verify-codex-bootstrap-matrix.yml` → `agents-70-orchestrator.yml` (historical successor, see the recovery table below) — Orchestrator dispatch verifies bootstrap compatibility via the reusable agents toolkit.
- `assign-to-agents.yml` → [`agents-63-issue-intake.yml`](../../.github/workflows/agents-63-issue-intake.yml) + `agents-70-orchestrator.yml` (historical successor, see the recovery table below) — Label-driven intake and orchestrator now assign Codex issues without the standalone helper.

### Legacy agent watchdog
- **Removed file**: `agent-watchdog.yml` (retired with the Issue #1419 consolidation sweep).
- **Replacement**: watchdog coverage now ships as the `enable_watchdog` switch inside `Agents 70 Orchestrator`, so both the 20-minute schedule and ad-hoc manual runs execute the same reusable watchdog path.
- **Verification (2026-10-18, Issue #2562)**: Confirmed the standalone workflow remains absent, the orchestrator forwards `enable_watchdog` exclusively to the reusable job, and the reusable `watchdog` job stays gated behind `inputs.enable_watchdog == 'true'` with its repository sanity check intact. No dedicated secrets or environment variables remained unique to the retired workflow.

### Retired self-tests
- **Archived files**: Historical copies of `maint-90-selftest.yml` and `reusable-99-selftest.yml` now live exclusively in git history. Their on-disk archive home (`Old/workflows/`) was removed during Issue #2728 once the consolidated runner proved stable.
- **Replacement**: Manual verification now runs through `selftest-reusable-ci.yml`, which delegates every scenario to `reusable-10-ci-python.yml` via `jobs.<id>.uses`. Earlier wrappers (`selftest-80-pr-comment.yml`, `selftest-82-pr-comment.yml`, `selftest-83-pr-comment.yml`, `selftest-84-reusable-ci.yml`, `selftest-88-reusable-ci.yml`, `selftest-81-reusable-ci.yml`) persist only in history for reference.
- **Comment wrappers retired (Issue #2720)**: The redundant PR comment helpers `maint-43-selftest-pr-comment.yml`, `pr-20-selftest-pr-comment.yml`, and `selftest-pr-comment.yml` were deleted once the consolidated runner and Gate summary comment proved stable. Historical references now live exclusively in this ledger; rely on the `Selftest: Reusables` workflow comment mode or the Gate summary for PR annotations.
- **Historical note (2026-11-15, Issue #2728)**: `selftest-reusable-ci.yml` was previously removed in favour of scheduling `selftest-runner.yml` directly. The nightly cron continued to run through the runner’s summary mode until the Issue #2814 consolidation restored the reusable entry point.
- **2025-10-19 disablement (Issue #2728)**: Legacy workflow entries (`selftest-pr-comment.yml`, `maint-43-selftest-pr-comment.yml`, `maint-44-selftest-reusable-ci.yml`, `maint-48-selftest-reusable-ci.yml`, `pr-20-selftest-pr-comment.yml`) were manually disabled via `gh workflow disable` so that, among self-test workflows, only the **Selftest Runner** remains visible in the Actions UI.
- **Issue #2814 consolidation (2026-12-09)**: `selftest-runner.yml` was superseded by `selftest-reusable-ci.yml`, restoring the canonical workflow name “Selftest: Reusables,” keeping the nightly cron at `30 6 * * *`, and trimming the run summary down to a compact matrix table in `GITHUB_STEP_SUMMARY`. Documentation now points to [`docs/ci/SELFTESTS.md`](../ci/SELFTESTS.md) and [`docs/ci/issue-2814-plan.md`](../ci/issue-2814-plan.md) for scenario details and completion evidence.

## Removed Legacy Files (Cleanup PR for Issue #1259)
All deprecated agent automation workflows were deleted from `.github/workflows/` on 2025-09-21 once the stabilization window for the reusable equivalents closed. Historical copies formerly lived under `.github/workflows/archive/` but that directory was removed on 2026-10-07 as part of the Issue #1669 cleanup. Retrieve any prior YAML from git history when needed.

| Legacy Workflow | Historical Archive Path | Replacement Path | Replacement Mode |
|-----------------|-------------------------|------------------|------------------|
| `agent-readiness.yml` | `archive/agent-readiness.yml` (deleted 2026-10-07) | `reuse-agents.yml` → `agents-70-orchestrator.yml` | `enable_readiness=true` |
| `agent-watchdog.yml` | `archive/agent-watchdog.yml` (deleted 2026-10-07) | `reuse-agents.yml` → `agents-70-orchestrator.yml` | `enable_watchdog=true` |
| `codex-preflight.yml` | `archive/codex-preflight.yml` (deleted 2026-10-07) | `reuse-agents.yml` (legacy) | `enable_preflight=true` |
| `codex-bootstrap-diagnostic.yml` | `archive/codex-bootstrap-diagnostic.yml` (deleted 2026-10-07) | `reuse-agents.yml` (legacy) | `enable_diagnostic=true` |
| `verify-agent-task.yml` | `archive/verify-agent-task.yml` (deleted 2026-10-07) | `reuse-agents.yml` (legacy) | `enable_verify_issue=true` |

## Additional Archived Workflows
- (2026-02-07) `codex-issue-bridge.yml`, `reuse-agents.yml`, and the legacy `agents-consumer.yml` moved to the archive before the assigner/watchdog consolidation. The WFv1 renumbering landed in 2026-09 (`agents-40-consumer.yml`, `agents-41-assign-and-watch.yml`, wrappers, plus `reusable-90-agents.yml`) and was superseded by Issue #2190 (`agents-70-orchestrator.yml`, `reusable-16-agents.yml`). Issue #2493 temporarily reintroduced the consumer shim (as `agents-61-consumer-compat.yml`) for manual dispatch, but it has now been retired alongside `agents-62-consumer.yml` in favour of the orchestrator-only surface.
- (2026-10-12) Issue #2466 removed the last on-disk copy of the historical slug; Issue #2493 restored the workflow with the corrected `jobs.<id>.uses` contract and a concurrency guard to prevent repeated manual triggers from piling up.
- (2026-10-20) Issue #2650 confirmed `.github/workflows/agents-62-consumer.yml` remains deleted and refreshed docs/tests so the Codex issue bridge feeds only the orchestrator entry point.
- (2026-11-07) Issue #2656 final check confirmed README, CONTRIBUTING, and docs/ci/WORKFLOWS.md route through the Workflow System Overview and that references to retired consumer shims now live solely in this ledger.
- (2026-11-08) Issue #2656 documentation alignment refresh ensured README.md, CONTRIBUTING.md, `docs/ci/WORKFLOWS.md`, `docs/WORKFLOW_GUIDE.md`, and `docs/ops/codex-bootstrap-facts.md` point historical lookups back to this archive.
- (2026-11-09) Issue #2656 verification confirmed Agents.md now defers to the archive and reiterates that the orchestrator is the sole automation entry point.
- (2026-11-10) Issue #2656 documentation sweep scrubbed remaining references to retired consumer wrappers so they are mentioned exclusively in this ledger.
- (2026-11-11) Issue #2656 follow-up removed the stale `reusable-90-ci-python.yml` reference from `docs/ci-workflow.md` and reiterated that matrix verification now runs through `reusable-10-ci-python.yml` or the consolidated `selftest-reusable-ci.yml` workflow.
- (2026-11-12) Issue #2656 completion audit verified README.md, CONTRIBUTING.md, `docs/ci/WORKFLOWS.md`, and `docs/ci/WORKFLOW_SYSTEM.md` all route readers through the overview first, now link directly to the keep vs retire roster anchor, and confirm that references to retired workflows remain confined to this archive.
- (2026-09-30) Standalone `gate.yml` wrapper deleted (Issue #1657). The subsequent consolidation (Issue #2195) folded the aggregator logic into the single `ci / python` job inside `pr-10-ci-python.yml`; no archived copy retained because the YAML was invalid.
- (2026-10-05) `autoapprove.yml` and `enable-automerge.yml` permanently retired once `maint-45-merge-manager.yml` proved stable (guard test asserts documentation coverage).
- (2026-10-05) `guard-no-reuse-pr-branches.yml` and `lint-verification.yml` removed after governance documentation and branch protection policies caught up with the consolidated CI stack.
- (2026-10-05) Remaining stub archives under `Old/.github/workflows/` were deleted; historical copies are available via git history and the references below.
- (2026-10-07) `.github/workflows/archive/` removed entirely; Issue #1669 ledger (this file) is now the canonical index for prior workflow names.
- (2026-10-08) Issue #1669 verification sweep confirmed both archive directories remain absent and no additional workflows required archival.
- (2026-10-09) Follow-up audit reran the guard suite and filesystem checks; `.github/workflows/archive/` and `Old/.github/workflows/` remain deleted with inventory logged in [`docs/ci/WORKFLOW_SYSTEM.md`](../ci/WORKFLOW_SYSTEM.md).
- (2026-10-10) Latest verification re-ran the workflow guard tests and filesystem sweep—no archived directories reappeared.
- (2026-10-14) Issue #2463 confirmed the standalone `agent-watchdog.yml` workflow remains removed and documentation now directs contributors to the orchestrator `enable_watchdog` toggle.
- (2026-11-18) Guard consolidation removed `health-45-agents-guard.yml` and `agents-critical-guard.yml`, replacing both with the unified [`agents-guard.yml`](../../.github/workflows/agents-guard.yml) workflow so protected surfaces stay enforced without duplicate guard contexts.
- (2026-10-13) Issue #2494 revalidated that `agent-watchdog.yml` stays deleted, recorded the orchestrator manual-dispatch watchdog run, and refreshed contributor docs to reference the orchestrator-only path.
- (2026-10-12) Issue #2378 relocated the remaining self-test wrappers to `Old/workflows/` (`maint-90-selftest.yml`, `reusable-99-selftest.yml`) and updated docs to reference their archival home.

## Archived in Issue #2378

- `maint-90-selftest.yml` – moved to `Old/workflows/maint-90-selftest.yml`.
- `reusable-99-selftest.yml` – moved to `Old/workflows/reusable-99-selftest.yml`; reinstated in `.github/workflows/` by Issue #2379 after being rewritten to use `jobs.<id>.uses`.

_(Historical note: the `Old/workflows/` directory was removed in Issue #2728; retrieve these YAML files from git history when needed.)_
- `selftest-83-pr-comment.yml` – originally removed; reintroduced in Issue #2525 as a manual-only maintenance comment helper.
- `selftest-84-reusable-ci.yml` – initially removed when coverage shifted to the reusable matrix; restored in Issue #2525 as a
  manual summary wrapper delegating to `selftest-81-reusable-ci.yml` (historical name for the matrix now embedded in `selftest-reusable-ci.yml`).
- `selftest-88-reusable-ci.yml` – short-lived experimental matrix retired in 2025, reinstated by Issue #2525 to exercise dual
  runtime scenarios on demand.
- `selftest-82-pr-comment.yml` – previously deleted PR comment bot; revived in Issue #2525 with workflow_dispatch-only semantics.

_(2026-11-04 update) The Issue #2651 consolidation removed the reinstated wrappers above and replaced them with the single `selftest-reusable-ci.yml` entry point. The notes remain for historical tracking only._

## Retired Autofix Wrapper
- Legacy `pr-02-autofix.yml` (pre-2025) was deleted during the earlier cleanup. As of 2026-02-15 the consolidated Gate summary job (previously `maint-32-autofix.yml`) began handling small fixes and trivial failure remediation. In 2026-10 the streamlined PR-facing `pr-02-autofix.yml` workflow was reinstated (Issue #2380) and delegated to the same reusable composite used by the summary job; it has since been removed again so the Gate summary job remains the only autofix entry point.

## Rationale
The 2025 cleanup centralized agent probe, diagnostic, and verification logic into `reuse-agents.yml`. In 2026 this was further simplified: `agents-41-assign-and-watch.yml` and its wrappers gave way to the single `agents-70-orchestrator.yml` entry point that calls `reusable-16-agents.yml`.

## Rollback Procedure
If a regression is traced to consolidation:
1. Re-enable the specific archived YAML by copying its historical content from git history (pre-archival commit) back into `.github/workflows/`.
2. File an issue documenting the gap vs the reusable job’s behavior.
3. Re-run a targeted `workflow_dispatch` on the restored file for confirmation.

## Follow-Up Tasks
| Task | Owner | Priority |
|------|-------|----------|
| Monitor assigner/watchdog telemetry and add readiness probing only if gap resurfaces | TBD | P3 |

## Verification Checklist
- [x] Archive index maintained: `docs/archive/ARCHIVE_WORKFLOWS.md`
- [x] Stub headers inserted in original workflows marking ARCHIVED status
- [x] Replacements confirmed operational (`agents-70-orchestrator.yml` present; legacy wrappers retired)
- [x] 2026-10-08 audit logged (see "Verification log" in [`docs/ci/WORKFLOW_SYSTEM.md`](../ci/WORKFLOW_SYSTEM.md))

---
Generated as part of workflow hygiene initiative.

## Agents 70 retirement

The keepalive loop now counts its active workers directly. PR-meta forwards admitted commands to the registered command handler. The belt retains its queue selector and conveyor. To recover a former workflow, run `git show 2a2803c1dedc29a4ea0d740fcb7fd12723d6454d:.github/workflows/FILENAME` and compare its SHA-256 below.

| Filename | SHA-256 |
| --- | --- |
| `agents-70-orchestrator.yml` | `1276569986467b67c6272a99d989c4517d6ff0993288cb57be3833ba8a061827` |
| `reusable-70-orchestrator-init.yml` | `110e5d2c3d9b4132e7407b1660b6c6d7249c47b9704488684f2bd49665cd7c92` |
| `reusable-70-orchestrator-main.yml` | `677ed3a0f161fe28d05a2db0be0afbc9be9bb1d81145bf94735a4806330e62ea` |
| `reusable-16-agents.yml` | `80d2d16b97a4002b33a531c52a223e70a6b379e8ec53222bc1714df39667266c` |

## Historical workflow test suites

The retired ledger membership check and former agent-wrapper checks can be read
in the original suites below. The current archival inventory still guards the
retired root workflow paths. The workflow naming suite owns the dedicated
Gate docs-only check. The archival suite retains the CI signature guard's
exact recovery locator and digest.

Recover the original test sources from Git; these are read-only historical
copies. Compare the extracted files to their SHA-256 digests before inspecting
or replaying the original test definitions.

```sh
git show af2c77119bec5b81e34965b99ceb5b415e83265e:tests/workflows/test_workflow_archival_issue2823.py
git show af2c77119bec5b81e34965b99ceb5b415e83265e:tests/workflows/test_workflow_agents_consolidation.py
```

| Test source | SHA-256 |
| --- | --- |
| `test_workflow_archival_issue2823.py` | `4e8c06fdf4baac90f0bb8a7c7d062f859d6d2902f67912bf49270d26a87d8ba5` |
| `test_workflow_agents_consolidation.py` | `7d8821d64619d3aa87ee8fc138de1823d46907581f1505d21d7561c2f02d7306` |
