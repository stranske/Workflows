# Workflow Catalog

Use the Actions workflow name or YAML filename to find its definition and purpose. The [Workflows repository inventory](#ci--agents-quick-catalog) covers root workflows, including shared `workflow_call` implementations. The [consumer and integration template inventory](#template-workflow-index) lists the files that run in receiving repositories. The same filename can have different implementations or Actions names in those repositories. The [project-owned starters](#project-owned-starters) are installed separately.

Update this catalog when a workflow is added, renamed or retired. The [system overview](WORKFLOW_SYSTEM.md) explains how workflows interact. The [archive](../archive/ARCHIVE_WORKFLOWS.md) records retirements and their verification.

Maint 66’s **Workflows Not Run This Period** section matches **workflow paths** (`.github/workflows/<file>.yml`), not expanded `run-name` or quoted `name:` headers. Callable-only definitions with no independent `on:` trigger are skipped, same as the `workflow_inventory_audit` helper (`scripts/workflow_inventory_audit.py`). The [November 2026 audit](../archive/audits/WORKFLOW_AUDIT_2026-11-19.md) classified the former ~100 false-positive rows; the only confirmed retirement from that review is Maint 47 disable-legacy-workflows ([#4771](https://github.com/stranske/Workflows/pull/4771)) (see [archive ledger](../archive/ARCHIVE_WORKFLOWS.md#november-2026-retirement-issue-4770--pr-4771)).

## Archived workflows

Recent retirements documented in the [archive ledger](../archive/ARCHIVE_WORKFLOWS.md):

| Workflow | Retired | Notes |
| --- | --- | --- |
| Maint 47 disable legacy sweep | 2026-11 ([#4771](https://github.com/stranske/Workflows/pull/4771)) | Removed inert manual disable helper — see [archive](../archive/ARCHIVE_WORKFLOWS.md) |
| Agents 70 orchestrator stack (Agents 70 + Reusable 16 / 70) | 2026-11 ([#5167](https://github.com/stranske/Workflows/pull/5167)) | Retired orchestrator init/main and Reusable 16 — see [archive](../archive/ARCHIVE_WORKFLOWS.md#agents-70-retirement) |

<a name="target-layout"></a>

## Workflows repository event paths

```mermaid
flowchart LR
    gate["Gate\n.pr-00-gate.yml"] --> keepaliveLoop["Agents Keepalive Loop\n.agents-keepalive-loop.yml"]
    keepaliveSweep["Agents Keepalive Sweep\n.agents-keepalive-sweep.yml"] --> keepaliveLoop
    gate -- "workflow_run (failed)" --> autofixLoop["Agents 67 Autofix Loop\n.agents-autofix-loop.yml"]
    gate -- "workflow_run (completed)" --> formatter["CI Autofix Loop\n.autofix.yml"]
    formatter -- "eligible formatting repair" --> autofix["Reusable 18 Autofix\n.reusable-18-autofix.yml"]
```

Diagram labels that start with `.` are shorthand for files under `.github/workflows/`.

- **PR checks:** [Gate](../../.github/workflows/pr-00-gate.yml) selects the Python CI, GitHub scripts, docs, package and Docker jobs that apply to the PR. The **Gate summary job** (`summary`) publishes the commit status and updates the PR comment with the latest artifacts.
- **Fork PR status:** [Gate Fork Status Publisher](../../.github/workflows/pr-00-gate-fork-status.yml) and [Agents Guard Fork Status Publisher](../../.github/workflows/agents-guard-fork-status.yml) validate trusted default-branch runs, current fork PR heads, latest attempts, protected controls, and complete attempt-bound evidence before writing their required contexts. See the [trust and rollout contract](../keepalive/FORK_GATE_STATUS_PUBLICATION.md).
- Follow the [Autofix routes](#autofix-routes) to find the run that handled a Gate failure or produced a formatter patch.
- **Agents control plane:** Completed non-push Gate `workflow_run` events trigger [Agents Keepalive Loop](../../.github/workflows/agents-keepalive-loop.yml), and the hourly [Agents Keepalive Sweep](../../.github/workflows/agents-keepalive-sweep.yml) (`23 * * * *`) re-dispatches that loop only for open, non-draft PRs carrying `agents:keepalive` plus an agent routing label; `agent:needs-attention`, `agent:rate-limited`, and `agent:retry` alone do not qualify. The [shared opener and closer](../ops/LOCAL_LANES.md#lanes-overview) own issue claims and guarded exact-head promotion. PR-meta keepalive commands dispatch workers directly ([#5162](https://github.com/stranske/Workflows/pull/5162)); measured worker capacity at dispatch ([#5163](https://github.com/stranske/Workflows/pull/5163)). The retired Agents 70 orchestrator stack is qualified history in [AGENTS_POLICY.md](../AGENTS_POLICY.md).
- **Health checks:** The [health inventory](#repository-health-checks) covers security scanning, token health, branch protection and sync drift. Each workflow has its own trigger.

Parser CLI tests use per-test temporary working directories. This isolates
`input.txt` and `topics.json` across workers and separate invocations even when
a caller selects a scheduler that does not honor module grouping markers.
No tests or coverage requirements are omitted for this isolation.

Gate treats PR-body delivery metadata and failure descriptions as untrusted data.
Invalid delivery states produce fixed diagnostics, multiline descriptions use
delimited runner outputs, and the final enforcement shell receives descriptions
through its environment. These boundaries do not relax exact-head seals or checks.

The shared Python reusable's `logs_summary` job runs after ordinary success or
failure, but uses `always() && !cancelled()` to skip optional log diagnostics when
the workflow is cancelled. This avoids retaining an obsolete queued/running tail
inside the caller's concurrency group. Step-level cleanup and artifact uploads
keep their existing conditions. Gate's primary `summary` job remains on
`always()`: it must publish a non-success result for cancelled reruns rather than
leave an older same-head success visible. Required checks, coverage thresholds,
and concurrency policy are unchanged. Primary status publication may still extend
cancellation latency. A hosted timing reduction for optional diagnostics requires
a subsequent observed cancellation.

Start with the [Workflow System Overview](WORKFLOW_SYSTEM.md) for the
bucket-level summary, the [keep vs retire roster](WORKFLOW_SYSTEM.md#final-topology-keep-vs-retire), and policy checklist. Return
here for the detailed trigger, permission, and operational notes per workflow.

## CI & agents quick catalog

The table identifies the merge gate and its status publishers. The sections below list
the Workflows repository's CI, agents, maintenance, health and self-test workflows.
Workflow links open the YAML that defines triggers, permissions and jobs.

### Required merge gate

| Workflow | File | Trigger(s) | Permissions | Required? | Purpose |
| --- | --- | --- | --- | --- | --- |
| **Gate** | [`pr-00-gate.yml`](../../.github/workflows/pr-00-gate.yml) | `pull_request`, `workflow_dispatch` | Job-scoped. Summary uses `actions: read`, `contents: write`, `pull-requests: write`, `statuses: write`. | **Yes** – the [required `summary` check](../../.github/config/required-contexts.json) must pass. | Runs PR validation and publishes the aggregate result. Docs-only and empty diffs can skip the heavier jobs while retaining applicable validation. |
| **Gate Fork Status Publisher** | [`pr-00-gate-fork-status.yml`](../../.github/workflows/pr-00-gate-fork-status.yml) | `workflow_run` for Gate requested/in-progress/completed | `actions: read`, `contents: read`, `pull-requests: read`, `statuses: write` | Publishes the `Gate / gate` commit status for fork PRs, and for same-repository PRs whose Gate status was missed. Workflows requires `summary`. | Trusted default-branch publisher; never checks out PR code and fails closed on stale heads, changed controls, missing jobs, or ambiguous conclusions. |
| **Agents Guard Fork Status Publisher** | [`agents-guard-fork-status.yml`](../../.github/workflows/agents-guard-fork-status.yml) | `workflow_run` for completed Health 45 Agents Guard runs; proposed Workflows-only `workflow_dispatch` (read-only evaluation) | Read-only defaults, with job-scoped `statuses: write` for publication. | Publishes `Health 45 Agents Guard / guard` for fork agent PRs. | Validates the exact Guard run, attempt, PR head and complete `guard` job without executing PR code; The proposed manual trial reads authoritative GitHub API records. |
| [PR 11 - Minimal invariant CI](#minimal-invariant-ci) | [`pr-11-ci-smoke.yml`](../../.github/workflows/pr-11-ci-smoke.yml) | Pushes and PRs targeting `main`, manual dispatch | `contents: read` | Supplemental | Workflow YAML and Python script syntax. |

For an unfinished upstream PR run, the publisher skips runner allocation when the event
identifies one PR and both its head repository and the run head repository match the
receiving repository. Completed same-repository runs do use a runner, so a missed Gate
status can be published later. Other PR runs go through the trusted publication checks below.

The fork publisher checks out the immutable default-branch `github.sha` for its
`workflow_run`, rather than a moving branch name. A successful status write logs
`GATE_FORK_STATUS_RECEIPT` v1 with the returned status ID, PR head, original Gate
run/attempt and publisher run/attempt. No receipt is emitted for replay suppression.
The exact-head reporter collects these runs separately from PR-event topology,
validates the audited workflow/helper hashes and authenticated suite/check/job,
and requires the status timestamp inside the successful publication step. Missing,
old-schema, ambiguous, stale-attempt or mismatched evidence stays UNKNOWN. Updating
this producer contract requires updating both templates, the sync manifest and the
reporter's audited hashes together. Historical statuses are not retroactively
certified by a new producer; a fresh legitimate publication is required.

#### Gate job map

Use this map to trace each job in the [Workflows Gate YAML](../../.github/workflows/pr-00-gate.yml).
The `summary` job waits for every other job to finish or skip. Its aggregate
evaluates the result of every one of those jobs: a failed job fails Gate and a
cancelled job leaves it pending. A selected app-baseline-kit result and a failed
acceptance-criteria label job also contribute to test quality.

The Workflows Gate and create-only consumer Gate template omit REST `_links`
from resolved PR metadata. The deliberate-break step reads the body from that
snapshot at runtime and passes it to the checker through standard input. The
failure tracker skips runner `GATE_PR_JSON` environment lines and echoed step
script lines when selecting a stack token. If no error or traceback line
remains, it uses the first runner `##[error]` annotation other than the exit
code.

| Job ID | Display name | Purpose | Selection | Artifacts / outputs |
| --- | --- | --- | --- | --- |
| `resolve-pr` | resolve Gate PR context | Binds PR identity and head, then reads the current title, body, and labels. | Every run. A numbered dispatch must target the open, current, same-repository PR head. | `pull_request` JSON, or `null` for a dispatch without a PR. |
| `detect` | detect changed files | Classifies paths and computes which checks to run. | After PR context resolves. Manual dispatch forces full path classification. | Docs-only and core flags, Docker and app-baseline-kit selection, Python toggles, and classification details. |
| `environment-gate` | privilege environment gate | Enters the selected GitHub environment before dependent jobs run. | After change detection. Workflow changes select `agent-high-privilege`; other changes select `agent-standard`. | Environment selection in job logs. |
| `generated-delivery-seal` | generated delivery seal | Checks the exact-head delivery seal for generated sync PRs. | After PR context resolves. The action determines whether the seal applies. | Seal result and diagnostics in job logs. |
| `python-ci` | python ci | Runs core tests on Python 3.13, 3.14 and 3.15, with Ruff, Mypy, and coverage when enabled. | Non-docs-only runs with core CI selected. | `gate-coverage`, `gate-coverage-summary`, and `gate-coverage-trend`. Coverage under `coverage/runtimes/<python>` uses Python 3.14 as the reference. |
| `python-ci-grammar` | python ci grammar | Runs the three verifier grammar suites on all three runtimes with coverage disabled. Together the Python jobs cover the canonical selection. | Same selection as `python-ci`. | `grammar-*` test artifacts. |
| `docs-guard` | docs guard | Checks documented reusable workflow inputs and outputs wherever their tests are installed. In Workflows, the [tracked-variable guide tests](../../tests/docs/test_tracked_variable_v1_doc.py) also check links and the checkout used by the validation commands. Warns on stale managed AGENTS.md references. | After the environment gate, including docs-only runs. | Guard diagnostics in job logs and stale-reference annotations. |
| `github-scripts-tests` | github scripts tests | Runs `.github/scripts/__tests__/*.test.js` with Node.js 24 and any Python suites in `tests/workflows/github_scripts`. Selftest CI uses the same JavaScript entry points. | Non-docs-only runs. The runner installs the `requirements.txt` pydantic pin into its `python3` for verifier tests that spawn it. | Test results in job logs. |
| `packages-pdf-extract` | stranske-pdf-extract package tests | Installs the PDF extraction package with its development dependencies and runs its tests. | Non-docs-only runs. | Test results in job logs. |
| `packages-app-baseline-kit` | app-baseline-kit package tests | Installs the package into a fresh virtual environment and tests the installation. | Runs when change detection requires the package check, including when it cannot rule out a change. | Test results in job logs. |
| `issue-consistency` | issue consistency | Checks the PR title and source diff for consistent issue references when the Workflows checker is present. | Runs with a resolved PR number. | Checker or skip result in job logs. |
| `test-quality` | test-quality | Checks test quality and secrets in the diff, replays a claimed deliberate break, and checks open sync-manifest issue citations when the test exists. | Non-docs-only runs with a resolved PR number. | Check logs and the `deliberate_break_marker` output. |
| `acceptance-criteria-label` | acceptance-criteria label | Adds the `acceptance-criteria` label for the runtime merge guard without running PR-head code. | Runs when `test-quality` emits a true deliberate-break marker. | PR label and job logs. |
| `docker-smoke` | docker smoke | Builds the project image and executes the smoke command through `reusable-12-ci-docker.yml`. | Non-docs-only runs with core CI selected and Docker inputs changed. | Image-build and smoke-test results in job logs. |
| `ledger-validation` | ledger validation | Validates issue ledgers when `.agents/issue-*-ledger.yml` files are present. | Non-docs-only runs. | Validation or skip result in job logs. |
| `summary` | summary | Evaluates the aggregate results above, computes coverage deltas, and maintains the consolidated PR comment where permitted. | Always runs after its dependencies, including failures and skips. | Ruleset-required **`summary`** check, `Gate / gate` commit status where permitted, job summary, and applicable `gate-summary.md`, `gate-coverage.json`, `gate-coverage-delta.json`, and `gate-coverage-summary.md` artifacts. |

This diagram shows selected dependencies. The table lists every job.

```mermaid
flowchart TD
    pr00["pr-00-gate.yml"] --> pythonCi["python ci\n3.13 + 3.14 + 3.15 matrix\n gate-coverage artifact"]
    pr00 --> grammar["python ci grammar\n3.13 + 3.14 + 3.15 matrix"]
    pr00 --> scripts["github scripts tests\nNode.js and Python"]
    pr00 --> dockerSmoke["docker smoke\nimage build logs"]
    pythonCi --> summaryJob["summary job\naggregates artifacts"]
    grammar --> summaryJob
    scripts -- "completion dependency" --> summaryJob
    dockerSmoke --> summaryJob
    summaryJob --> status["Required Gate status\nblocks/permits merge"]
```

```
pull_request ──▶ Gate ──▶ Summary comment & status
                    └─▶ Selected checks (Python, GitHub scripts, docs, packages, Docker)
```

### Reusable workflow outputs (caller-facing)

The authoritative output catalog (including types, descriptions, and usage examples) lives in
[`docs/ci/WORKFLOW_OUTPUTS.md`](WORKFLOW_OUTPUTS.md). Use that reference when chaining reusable
workflows or consuming outputs in dependent jobs.

## Template workflow index

These Actions names and paths describe the files as authored in Workflows. In a
receiving repository, open the corresponding path under `.github/workflows/`
to check its current name, version and triggers.

### Registered consumers

[Maint 68](../../.github/workflows/maint-68-sync-consumer-repos.yml) stages managed
changes in consumer PRs according to the [sync manifest](../../.github/sync-manifest.yml).
**Managed** entries can update an existing file. **Create-only** entries seed an
absent file and the receiver owns its existing copy. The manifest expressly keeps
the `stranske/Template` copies of Gate, Gate Fork Status Publisher and CI aligned,
and skips both Gate files for the custom Gate in Manager-Database. The repository
owns `.github/workflows/autofix-versions.env` and its coverage baseline. The
shared `.github/workflows/ci-python-versions.env` is managed.

| Actions name | Consumer template file | Delivery | Purpose |
| --- | --- | --- | --- |
| Agents PR Event Hub | [`agents-80-pr-event-hub.yml`](../../templates/consumer-repo/.github/workflows/agents-80-pr-event-hub.yml) | Managed | Routes PR metadata updates, bot review threads and issue-only verifier follow-ups in consolidated mode. |
| Agents Gate Followups | [`agents-81-gate-followups.yml`](../../templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml) | Managed | Evaluates keepalive and agent repairs after Gate, handles eligible PR wakeups and dispatches selected workers. |
| Agents Gate Pending | [`agents-gate-pending.yml`](../../templates/consumer-repo/.github/workflows/agents-gate-pending.yml) | Managed | On `pull_request_target`, posts a pending `Gate / gate` commit status on the PR head when Gate has not reported yet and is not running, so branch protection and bots see a wait state before Gate starts. It never writes a verdict. The Gate overwrites it when it finishes; should it still hide a verdict, [`pr-00-gate-fork-status.yml`](../../templates/consumer-repo/.github/workflows/pr-00-gate-fork-status.yml) publishes the verdict of the finished run again. Manager-Database keeps its own copy of that workflow. |
| Duplicate Detection | [`agents-dedup.yml`](../../templates/consumer-repo/.github/workflows/agents-dedup.yml) | Managed | Finds similar open issues and reports likely duplicates. |
| Agents Guard Fork Status Publisher | [`agents-guard-fork-status.yml`](../../templates/consumer-repo/.github/workflows/agents-guard-fork-status.yml) | Managed | Publishes the Guard commit status for the verified fork PR head and run attempt. |
| Health 45 Agents Guard | [`agents-guard.yml`](../../templates/consumer-repo/.github/workflows/agents-guard.yml) | Managed | Enforces agent routing registry and protected workflow policy on PRs. |
| Agents Issue Format Guard | [`agents-issue-format-guard.yml`](../../templates/consumer-repo/.github/workflows/agents-issue-format-guard.yml) | Managed | Validates issue format, rechecks hold changes and dispatches formatting for eligible issues. |
| Agents Issue Intake | [`agents-issue-intake.yml`](../../templates/consumer-repo/.github/workflows/agents-issue-intake.yml) | Managed | Routes eligible labeled issues to the agent bridge and supports manual bulk issue intake. |
| Agents Issue Optimizer | [`agents-issue-optimizer.yml`](../../templates/consumer-repo/.github/workflows/agents-issue-optimizer.yml) | Managed | Suggests, applies or rewrites issue formatting under the appropriate labels. |
| Keepalive Loop Reporter | [`agents-keepalive-loop-reporter.yml`](../../templates/consumer-repo/.github/workflows/agents-keepalive-loop-reporter.yml) | Managed | Reconciles completion or reports an attributed diagnostic when an attempt's normal summary is missing. |
| Agents Keepalive Sweep | [`agents-keepalive-sweep.yml`](../../templates/consumer-repo/.github/workflows/agents-keepalive-sweep.yml) | Managed | Rechecks eligible open PRs periodically and wakes Agents Gate Followups. |
| Agents PR Health | [`agents-pr-health.yml`](../../templates/consumer-repo/.github/workflows/agents-pr-health.yml) | Managed | Calls shared PR health scanning for conflicts and failing checks. |
| Agents User Review | [`agents-user-review.yml`](../../templates/consumer-repo/.github/workflows/agents-user-review.yml) | Managed | Reviews product PRs skipped when CodeRabbit hits its spending cap using read-only Claude execution and posts `<!-- user-review:v1 -->` threads (advisory, non-gating). |
| Agents Verifier | [`agents-verifier.yml`](../../templates/consumer-repo/.github/workflows/agents-verifier.yml) | Managed | Runs checkbox, evaluate and compare modes against a merged PR and records the evidence-bound result. |
| Create New PR from Verification | [`agents-verify-to-new-pr.yml`](../../templates/consumer-repo/.github/workflows/agents-verify-to-new-pr.yml) | Managed | Publishes or reuses a deduplicated follow-up issue for shared opener intake. |
| agents-weekly-metrics | [`agents-weekly-metrics.yml`](../../templates/consumer-repo/.github/workflows/agents-weekly-metrics.yml) | Managed | Aggregates agent activity into a weekly report. |
| Autofix | [`autofix.yml`](../../templates/consumer-repo/.github/workflows/autofix.yml) | Managed | Calls the shared formatter for eligible failed checks or explicit autofix labels. |
| Backplane Conformance | [`backplane-conformance.yml`](../../templates/consumer-repo/.github/workflows/backplane-conformance.yml) | Managed | Checks contract conformance for opted-in producer and consumer repositories. |
| Interop self-check | [`interop-self-check.yml`](../../templates/consumer-repo/.github/workflows/interop-self-check.yml) | Managed | Report-only Level 0–2 interoperability grading when `interop/producer.json` is present. |
| CI | [`ci.yml`](../../templates/consumer-repo/.github/workflows/ci.yml) | Create-only | Runs repository-configured Python checks on main pushes and manual dispatch. Gate owns PR CI. |
| Cross-Repo Smoke | [`cross-repo-smoke.yml`](../../templates/consumer-repo/.github/workflows/cross-repo-smoke.yml) | Create-only | Exercises an opted-in host against its configured dependency ref. |
| List LLM Models | [`list-llm-models.yml`](../../templates/consumer-repo/.github/workflows/list-llm-models.yml) | Managed | Lists available model identifiers on demand for verifier setup. |
| Claude Code Review (Opt-in) | [`maint-76-claude-code-review.yml`](../../templates/consumer-repo/.github/workflows/maint-76-claude-code-review.yml) | Managed | Runs a Claude review when the PR is explicitly opted in or the workflow is manually dispatched. |
| Maint 87 Docs Drift Fix Agent | [`maint-87-docs-drift-fix-agent.yml`](../../templates/consumer-repo/.github/workflows/maint-87-docs-drift-fix-agent.yml) | Managed | Reports documentation drift weekly and files the worst page's repair issue, one open repair at a time. |
| Maint 94 Interop Refresh Pins | [`maint-94-interop-refresh-pins.yml`](../../templates/consumer-repo/.github/workflows/maint-94-interop-refresh-pins.yml) | Managed | Refreshes pinned upstream interop fixtures at upstream main and opens one compatibility pull request per reader. |
| Maint Coverage Guard | [`maint-coverage-guard.yml`](../../templates/consumer-repo/.github/workflows/maint-coverage-guard.yml) | Managed | Checks Gate coverage against a repository-owned baseline and tracks breaches and recovery. |
| Gate Fork Status Publisher | [`pr-00-gate-fork-status.yml`](../../templates/consumer-repo/.github/workflows/pr-00-gate-fork-status.yml) | Create-only; managed in Template and Manager-Diagnostics | Publishes the Gate commit status for the verified PR head and run attempt: for forks, and for a finished same-repository run whose verdict is missing or covered. |
| Gate | [`pr-00-gate.yml`](../../templates/consumer-repo/.github/workflows/pr-00-gate.yml) | Create-only | Runs PR CI and publishes the aggregate summary and status under the receiver's policy. |
| PR 46 Dependency Repair Contract | [`pr-46-dependency-repair-contract.yml`](../../templates/consumer-repo/.github/workflows/pr-46-dependency-repair-contract.yml) | Managed | Checks bot ownership and agent promotion provenance on dependency PRs. |
| Reusable PR Context Fetcher | [`reusable-pr-context.yml`](../../templates/consumer-repo/.github/workflows/reusable-pr-context.yml) | Managed | Exposes PR metadata and check context to callers via `workflow_call`. |

#### Agents User Review (consumer fallback for CodeRabbit cap notices)

The consumer template [`agents-user-review.yml`](../../templates/consumer-repo/.github/workflows/agents-user-review.yml) runs on `issue_comment` (`created`, `edited`) and starts a runner only when the comment belongs to a pull request, its author is `coderabbitai[bot]`, and its body contains `rate limited by coderabbit.ai`. It is advisory and never a required merge check. The `prepare` job stops with a printed reason when the PR is closed or a draft, comes from another repository, was opened by a dependency or sync bot, carries a sync label from `.coderabbit.yaml`, or already has a `<!-- user-review:v1 -->` review/comment for the same head commit. The model job (`review`) runs pinned `anthropics/claude-code-action` with `contents: read` only, no write token, credential-free head checkout, and read-only tools (`Read`, `Grep`, `Glob`) using `.github/codex/prompts/user_review.md`; a separate `post-review` job validates the JSON and posts threads via `.github/scripts/post_user_review.js`.

- **Switch (`USER_REVIEW_ENABLED`):** Set the repository variable `USER_REVIEW_ENABLED` to `false` to disable the consumer workflow cleanly (it prints the stop reason and skips the model run).
- **Pass number and stop rule:** Measure outcomes across the first 40 reviewed pull requests across the product fleet with `scripts/user_review_report.py --fleet` (counting from `count_from` in `config/user_review.json`). Pass requires at least 20 points answered with a code change before merge over the first 40 reviewed PRs once all 40 are merged or closed. If fewer than 8 points are answered with a code change, or more than 1 in 5 points are answered as wrong, set `USER_REVIEW_ENABLED` to `false`.
- **Weekly review reporting:** The weekly repo review (`scripts/repo_review_coordinator.py` and `scripts/repo_review_notify.py`) runs `scripts/user_review_report.py --fleet --json --output user-review-report.json` and prints the one-line `user review:` number in the owner's weekly packet. It is informational only and switches nothing on or off automatically. To start a new count, set a later `count_from` date in `config/user_review.json`.

### Integration test repository

[Maint 69](../../.github/workflows/maint-69-sync-integration-repo.yml) applies the
integration template to Workflows-Integration-Tests. This template exercises the
reusables under different consumer inputs. The integration repository also
receives a [separate consumer manifest subset](../orchestrator/consumer-sync-contract-map.md).

| Actions name | Integration template file | Purpose |
| --- | --- | --- |
| CI (integration) | [ci.yml](../../templates/integration-repo/.github/workflows/ci.yml) | Runs basic, full coverage and typecheck-only Python CI scenarios, then notifies Workflows of failures. |
| Notify Workflows on Change | [notify-workflows.yml](../../templates/integration-repo/.github/workflows/notify-workflows.yml) | Validates integration configuration against its template and notifies Workflows when CI configuration changes on main. |

### Project-owned starters

These five workflows run when a project installs them under its own `.github/workflows/`. Choose one CI entry point for the project. The two starters named **CI** serve different runtimes. Before changing an installed name, check the receiver's completion listeners and required checks. The [installation guide](../../templates/README.md) covers customization and the organization gallery.

| Actions name | Template | What the installed workflow runs |
| --- | --- | --- |
| CI | [ci-basic.yml](../../templates/ci-basic.yml) | Runs Python lint, formatting, type checks and tests in the project on pull requests, pushes to main and manual requests. |
| CI Full | [ci-full.yml](../../templates/ci-full.yml) | Runs smoke, lint, type-check and test jobs. Its local CI gate depends on all four. |
| CI | [ci-node-basic.yml](../../templates/ci-node-basic.yml) | Calls [Reusable 11 CI Node](../../.github/workflows/reusable-11-ci-node.yml) for Node.js and TypeScript checks. |
| Cosmetic Repair | [cosmetic-repair.yml](../../templates/cosmetic-repair.yml) | On manual dispatch, runs the configured formatters. The write-enabled path can propose the changes in a PR. |
| Python CI (Workflows) | [python-ci.yml](../../templates/workflow-templates/python-ci.yml) | The gallery starter calls [Reusable 10 CI Python](../../.github/workflows/reusable-10-ci-python.yml) on pushes to main, PRs targeting main and manual requests. Its companion metadata and icon belong with the gallery copy. |

## Pull Request Gate

Labels do not restart or cancel Gate. New commits (`synchronize`) still supersede
older runs. After sealing a generated delivery, Maint 71 uses its existing API
client token to dispatch `pr-00-gate.yml` on the PR head branch with `pr_number`.
Gate resolves the open same-repository PR, verifies that its current head matches
the dispatched commit, and uses that PR context for the existing checks and
status reporting. Dispatches queue in the same `pr-<N>-gate` concurrency group
without cancelling an in-flight Gate; a later synchronize can still supersede them.
Existing consumers need the updated Gate dispatch input before this wakeup works:
the Gate template is create-only, so normal sync does not overwrite custom Gates.

* [`Gate`](../../.github/workflows/pr-00-gate.yml) orchestrates the fast-path vs full CI decision, evaluates coverage artifacts, and reports commit status back to the PR. Gate listens on `pull_request` types `opened`, `synchronize`, `reopened`, and `ready_for_review` only; label-only events do not start or cancel an in-flight Gate run. Agent routing, verify, autofix, and keepalive labels therefore cannot churn the per-PR Gate concurrency group. Use `workflow_dispatch` with `pr_number` when a label-only wakeup must re-run Gate at the current head. `tests/workflows/test_gate_trigger_contract.py` locks the root and consumer-template trigger contract.
* **Reusable 10 Python CI** ([`reusable-10-ci-python.yml`](../../.github/workflows/reusable-10-ci-python.yml)) drives the primary test matrix (lint, type-check, tests, coverage) for PR builds. Direct dispatch and reusable calls each default the Python test job to 60 minutes and accept a numeric override.
  When the consumer-regeneration linkage test is present, its test job fetches the fixed historical source since 2026-10-14 with a two-minute timeout and checks #3900 ancestry before pytest. Missing history fails required validation instead of silently skipping the proof.
    * Workflows Gate and the new-consumer Gate template select **3.13, 3.14 and 3.15 in parallel**, with identical full-suite selection, identical markers, the same dependency lock, branch coverage on 3.14 only, and four pytest workers using `loadgroup`. No runtime selects a reduced suite. Python >=3.13 is the package floor (3.12 is retired); consumer Gates are create-only, so each consumer moves its own explicit overrides.
    * The reusable's test matrix exports `TMPDIR=$RUNNER_TEMP` through `GITHUB_ENV` in its first shell step, before Python starts. Pytest and inherited child tools use the runner-owned disk temporary directory, avoiding the Ubuntu 26.04 `/tmp` tmpfs user quota ([runner-images #14777](https://github.com/actions/runner-images/issues/14777)). This applies only to the reusable Python test job; it does not remount filesystems, delete evidence, change pytest retention, or alter test selection and limits.
    * Shared defaults in `.github/workflows/ci-python-versions.env` (`CI_PYTHON_VERSION=3.14` at line 5; pins at lines 6–15) load first; repo-owned `.github/workflows/autofix-versions.env` overrides and remains authoritative (for example `MYPY_VERSION`, `PYTEST_VERSION`, `COVERAGE_VERSION` and `RUFF_VERSION`). Effective hosted pins therefore follow `autofix-versions.env`, not the stale Ruff/coverage literals still mirrored in `ci-python-versions.env`. Keep paired packages compatible (for example, align `pydantic` with `pydantic-core`).
    * The shared CI env has an identical consumer mirror and an overwrite-capable sync-manifest entry. Existing consumer Gates remain **create-only**: delivering the env does not change an authored `python-versions` override or migrate every consumer Gate automatically.
    * Duration diagnosis on 2026-10-17: Gate runs [39044680807](https://github.com/stranske/Workflows/actions/runs/39044680807) and [39046298918](https://github.com/stranske/Workflows/actions/runs/39046298918) each selected 51,018 tests on both versions, with identical markers, four workers and matching lock hashes. Job durations (3.13 / 3.14) were 14m52s / 5m27s and 15m27s / 9m06s; pytest alone took 845.60s / 294.76s and 889.95s / 513.45s. Both versions restored their runtime-specific dependency and pytest caches. Coverage used `CTracer` on 3.13 and `SysMonitor` on 3.14; the first run's active worker records confirm branch coverage on both, with different runner CPU models. This is evidence of instrumentation/runner asymmetry, not unequal suite selection. [Coverage cannot monitor branches through `sys.monitoring` before Python 3.14](https://coverage.readthedocs.io/en/latest/messages.html#warning-no-sysmon); measure branch coverage on 3.14 and run plain pytest on 3.13. The exact contribution of each cause is not isolated by these runs.
    * Run `python -m pytest tests/workflows/test_python_matrix_contract.py -q` to enforce the matrix, common workload and shared-env delivery contract. Hosted acceptance still requires this PR's own green Gate and a duration gap no greater than 20%; equivalent workloads alone do not prove that timing target. Check the seven-day Gate p90 (<15 minutes) after merge; local tests cannot establish it.
    * Non-package consumers are supported. `coverage: true` no longer requires a `pyproject.toml`: `--cov-config` is passed only when that file exists, otherwise coverage falls back to its own `.coveragerc` / `setup.cfg` / `tox.ini` discovery. Passing a missing path is fatal (`Couldn't read 'pyproject.toml' as a config file`) and kills collection before any test runs.
    * The editable `-e .[app,dev]` install is gated on the repo actually declaring a distribution — `[project]`, `[build-system]` or `[tool.poetry]` in `pyproject.toml`, or a `setup.cfg` / `setup.py`. A `pyproject.toml` that carries only tool configuration (e.g. `[tool.coverage]`) is therefore not mistaken for an installable package, so a consumer can hold tool config without CI trying to install it.
* **Reusable 11 Node CI** ([`reusable-11-ci-node.yml`](../../.github/workflows/reusable-11-ci-node.yml)) runs lint/format/typecheck/test legs for Node projects with optional multi-version matrices.
* **Reusable 12 Docker Smoke** ([`reusable-12-ci-docker.yml`](../../.github/workflows/reusable-12-ci-docker.yml)) executes the container smoke test whenever Docker-related files change.

The gate uses the shared `.github/scripts/detect-changes.js` helper to decide when documentation-only changes can skip heavy jobs and when Docker smoke tests must run.

### Minimal invariant CI

[PR 11 - Minimal invariant CI](../../.github/workflows/pr-11-ci-smoke.yml) installs PyYAML on the shared `CI_PYTHON_VERSION` runtime. The **YAML syntax + script imports** job parses the root workflow YAML files and compiles the Python scripts in `scripts/` and `scripts/consumer_sync/` whose names do not begin with an underscore. It publishes the PR source context in the run summary and uploads JSON and Markdown in the `pr-source-context` artifact.

### Reusable Cross-Repo Smoke

**Reusable 13 Cross-Repo Smoke** ([`reusable-13-cross-repo-smoke.yml`](../../.github/workflows/reusable-13-cross-repo-smoke.yml)) runs on `workflow_call`. It checks out the host repository and a dependency at the requested ref (default `main`), logs the resolved dependency SHA, runs any caller-supplied install commands, then runs the smoke command from the host workspace.

For installation, required variables and the dependency read token, see the [cross-repository smoke setup guide](../INTEGRATION_GUIDE.md#cross-repo-smoke-opt-in).

## Coverage Guardrails & Follow-ups

* Gate's `summary` job now emits the consolidated PR comment, uploads `gate-summary.md`, and publishes `gate-coverage.json` / `gate-coverage-delta.json` for downstream consumers.
* **Maint 93 Sync Pyproject from Versions Env** ([`maint-93-sync-pyproject-from-env.yml`](../../.github/workflows/maint-93-sync-pyproject-from-env.yml)) is the manual topic-branch repair for source pin drift. Use the [tool version guide](TOOL_VERSION_MANAGEMENT.md) to choose between repairing a topic branch, opening a canonical update PR, and propagating settled pins.
* **Maint Coverage Guard** ([`maint-coverage-guard.yml`](../../.github/workflows/maint-coverage-guard.yml)) runs on a daily cron plus manual dispatch, monitors Gate coverage artifacts against `config/coverage-baseline.json`, and relies on the shared API client with a rate-limit gate (no extra GitHub App mint).
* **The coverage baseline is per-repo and is NOT synced** (`config/coverage-baseline.json`; see `.github/sync-manifest.yml` exclusions). The percentage may be keyed `line` or `coverage` — both `tools/coverage_trend.py` and `tools/coverage_guard.py` accept either, and `line` wins when both are present. A repo with no baseline file reports `baseline: null` with a `baseline_status` of `absent`/`unreadable`/`no_recognised_key`, and **no delta at all**; it is never reported as a baseline of `0.00%`, because a delta measured against nothing renders as a large improvement on every run and can never fail.
* **A guard breach is deliberately less sensitive than the baseline itself.** `warn_drop` is a percentage-point allowance below the configured baseline; it defaults to `1.0` when omitted. The guard creates or updates a breach issue only when `current < baseline - warn_drop`, so a result that is below baseline but inside that allowance is a successful no-op, not a broken monitor. Set `warn_drop` explicitly in `config/coverage-baseline.json` when a repository needs a different tolerance.
* **Recovery retains its configured window.** An existing breach issue closes only after coverage reaches the same `baseline - warn_drop` recovery threshold for the configured `recovery_days`/`recovery_window` (default three) consecutive samples. The warning allowance changes the recovery threshold; it does not reduce the default confirmation window.
* **Coverage rows measured outside the project root are reported, not silently averaged in.** A test that copies the source tree into a tmpdir makes coverage.py record each module twice — once real, once as a barely-executed duplicate that sorts to the top of every hotspot table. `coverage-trend.json` carries `foreign_file_count`, `foreign_files` and `current_project_only` alongside the unmodified `current`, and the summary names `[tool.coverage.run] omit` as the fix. `current` is deliberately left as coverage.py computed it so the record still agrees with `coverage.xml` and the delta job.
* **Maint 91 Metrics Retention** ([`maint-91-metrics-retention.yml`](../../.github/workflows/maint-91-metrics-retention.yml)) runs manually or validates changes to the retention script, policy, or workflow on pull requests. Pull requests always run in preview mode. The job reports storage reduction in the step summary and keeps `metrics-retention.ndjson` as the `metrics-retention-log` artifact for 90 days. A checkout without metrics logs reports zero files. For retention that preserves archives, [run the CLI in a checkout with your metrics data](../agent-automation.md#metrics-retention).
* **Maint 46 Post CI** ([`maint-46-post-ci.yml`](../../.github/workflows/maint-46-post-ci.yml)) wakes on `workflow_run` after Gate completes, inspects the Gate `summary` job first, and only checks out helpers or installs the token-balanced API client when that leg failed—keeping the default token pool free unless recovery is required. When recovery runs, it validates workflow syntax with `actionlint`, downloads Gate artifacts, rebuilds the consolidated CI summary (including coverage deltas), and republishes the commit status. Recovery uses the originating Gate run and attempt. It skips publication when the event's PR association has advanced beyond the tested head. A verified effective merge can still identify its authored head through the recorded base and head parents. After a failed Gate run it also re-renders the summary from the finished run (failed-job first log errors, commit statuses, check runs and mergeable state) and refreshes the PR's `gate-summary` comment for the live head, keeping the appended keepalive checklist; the commit status is still republished only on recovery.

## Autofix & Maintenance

* **Fleet Renovate intake** — `renovate-presets/fleet.json` bounds routine dependency work to Monday, all day America/Chicago (two commits per hour, three concurrent branches/PRs; a whole day because Mend's hosted runs can be 12 hours apart). Trusted GitHub Actions digest/pin/minor/patch updates share the green-automerge lane; routine releases wait three days and open their PR as soon as the branch exists (`prCreation: immediate`); major updates require explicit Dependency Dashboard approval. Vulnerability alerts bypass those delays, and grouped lock-file maintenance uses the same explicit weekly window.

### Autofix routes

| What happened | Where to look |
|---|---|
| A Workflows PR failed Gate | [Agents 67 Autofix Loop](../../.github/workflows/agents-autofix-loop.yml) starts once from the completed [Gate](../../.github/workflows/pr-00-gate.yml) run (`workflow_run`), reads the Gate run, PR number and head SHA from that event, and checks repair eligibility. Gate no longer sends the `autofix_gate_failure` repository dispatch: it started a second loop run for every failed Gate and cancelled the first. |
| A formatter ran or produced a patch | [CI Autofix Loop](../../.github/workflows/autofix.yml) checks completed Gate, CI and Python CI runs and PR labeling events. Eligible runs call [Reusable 18 Autofix](../../.github/workflows/reusable-18-autofix.yml). Open the caller’s run for the commit, patch artifact or no-change result. |

For a skipped formatter, open **Resolve Context** in the CI Autofix Loop run. On
failed or timed-out CI runs it checks for a relevant lint failure and Python
changes on the PR. To request formatting directly, apply `autofix` or
`autofix:clean` to an open, non-draft PR from the same repository with Python
changes. GitHub's case-insensitive label comparison governs both concurrency and
eligibility, so registered spellings such as `Autofix:Clean` request the same
cosmetic-only mode as `autofix:clean`. Other label names get a separate
concurrency group per run, which protects pending and running formatting
requests. Maint 71 handles generated sync PRs.

For an admitted run, inspect the reusable job for the repair commit on the PR
branch. If the job reports patch delivery, download `autofix-patch-pr-<number>`
from the caller's run artifacts.

In consumers, [Agents Gate Followups](../../templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml) evaluates repairs after Gate completes when consolidated workflows are enabled. The receiving repository's formatter caller appears as [Autofix](../../templates/consumer-repo/.github/workflows/autofix.yml).

The optional `user-review-test-reversal` job in Gate Followups is not a required check: it runs only on `pull_request_target` `synchronize` for agent-labelled pull requests that already carry review threads marked `<!-- user-review:v1 -->`. It compares [`scripts/check_test_reversal.py`](../../scripts/check_test_reversal.py) between the reviewed commit and the new head; when an existing `assert`, `pytest.raises`, or `pytest.warns` assertion is gone or altered, it replies once per head on each marked thread with the test name, the assertion before and after, and the rule to restore the assertion or cite the linked issue. The thread stays open.

Reusable Autofix stages eligible changes before publishing its consolidated result.
Dependency-install changes under any `node_modules` directory and the helper
checkout at `workflows-lib` are excluded before target validation and delivery;
when nothing remains staged, the run reports no changes and skips commits, pushes,
patch artifacts, and applied-change labels. Eligible source fixes still commit, and
commit failures remain failures rather than producing a patch for an older commit.
Change detection compares against HEAD so staged edits and deletions undergo the
same scope validation as unstaged edits. Published file lists and enriched reports
reflect the filtered staged index.
Final outputs advertise a patch only after its artifact upload succeeds, including
when an earlier commit, patch, or push step failed.

* **Reusable PR Context Fetcher** ([`reusable-pr-context.yml`](../../.github/workflows/reusable-pr-context.yml)) fetches comprehensive PR context via a single GraphQL query (60-80% API reduction vs REST). Returns PR metadata, labels, files, reviews, comments, and CI status as job outputs for downstream consumption.
* **Reusable Codex Run** ([`reusable-codex-run.yml`](../../.github/workflows/reusable-codex-run.yml)) supplies prompt-file input, sandbox settings, artifact upload, and commit and push handling for keepalive and autofix callers. It defaults to `gpt-6.2-sol` at high effort with `gpt-6.1-terra` as the fallback. When available, the shared model table resolves the model, effort, and fallback for the selected work kind or execution profile. The `codex-pinned-canary` job runs `tests/workflows/test_subscription_llm_pinned_cli_canary.py` with `@openai/codex@0.177.1` to verify runtime confinement.
* **Reusable Model Profile Trial** ([`reusable-model-profile-trial.yml`](../../.github/workflows/reusable-model-profile-trial.yml)) is a separate immutable, read-only worker for one Astra/Sol/Terra/Luna instrumentation arm. A pinned helper checkout validates a target checkout that must equal current remote `main` before auth. It installs exactly Codex CLI 0.153.2, enforces high reasoning and the registry-backed `codex-standard` capacity mapping, and emits a strict v2 quarantine artifact with requested/CLI-reported identity and reasoning, GitHub provenance, and bounded source manifests before/after. It never commits, pushes, comments, refreshes auth, invokes an evaluator, or executes target-checkout code after auth; provider-resolved identity is explicitly null. Ordinary agent and Keepalive lanes reject these `lifecycle: trial` profiles.
* Optional exported Orchestrator skill context for opener/closer Codex lanes is documented in [`ORCHESTRATOR_SKILL_CONTEXT.md`](ORCHESTRATOR_SKILL_CONTEXT.md). Repos opt in via `.github/orchestrator_skill.json`; remote runs receive exported instructions only, not local Orchestrator runtime access.
* **Reusable Claude Run** ([`reusable-claude-run.yml`](../../.github/workflows/reusable-claude-run.yml)) exposes a reusable Claude runner that builds a prompt from a file + optional appendix, runs the configured Claude CLI, and publishes the output and summary as artifacts.
* **Reusable Cursor Run** ([`reusable-cursor-run.yml`](../../.github/workflows/reusable-cursor-run.yml)) (27 caller-facing `workflow_call` outputs) exposes a reusable Cursor runner that builds a prompt from a file + optional appendix, runs the `cursor-agent` CLI headlessly (`-p --force --output-format text`, authenticated via `CURSOR_API_KEY`), and publishes the output and summary as artifacts. Keepalive routes `agent:cursor` PRs here.
* **Reusable Muse Run** ([`reusable-muse-run.yml`](../../.github/workflows/reusable-muse-run.yml)) (28 caller-facing `workflow_call` outputs, including `duration-seconds`) exposes a reusable Muse runner that builds a prompt from a file + optional appendix, runs `muse exec` headlessly (`--disable-approval`, sandbox kept ON, never `--yolo`; authenticated via `META_API_KEY`, the console key from the Muse Code subscription login, never a pay-as-you-go key), and publishes the output and summary as artifacts. Keepalive and autofix route `agent:muse` PRs here.
* **Reusable Gemini Run** ([`reusable-gemini-run.yml`](../../.github/workflows/reusable-gemini-run.yml)) (27 caller-facing `workflow_call` outputs) exposes a reusable Gemini runner that builds a prompt from a file + optional appendix, runs Google's Antigravity CLI `agy` headlessly (`-p --dangerously-skip-permissions --add-dir <checkout>`, text output, authenticated by the owner's Gemini subscription sign-in file restored from `GEMINI_OAUTH_CREDS`; never an API key; gemini-cli is refused for subscriptions since 2026-11-11), and publishes the output and summary as artifacts. Keepalive routes `agent:gemini` PRs here.
* Completion checkpoint comments from `reusable-codex-run.yml` should only run when Codex detected at least one task or acceptance completion, e.g. `if: steps.commit.outputs.changes-made == 'true' && inputs.pr_number != '' && steps.llm_analysis.outputs.has-completions == 'true'`.
* **Reusable Agents PR Health** ([`reusable-agents-pr-health.yml`](../../.github/workflows/reusable-agents-pr-health.yml)) periodically scans open PRs for merge conflicts and failing checks, auto-resolves trivial conflicts via rebase, and dispatches the appropriate coding agent (Codex or Claude) for complex conflict resolution or re-triggered CI failures.
* **Reusable Agents Verifier** ([`reusable-agents-verifier.yml`](../../.github/workflows/reusable-agents-verifier.yml)) provides post-merge verification for consumer repos, waits for CI workflows to complete, then builds context and optionally runs Codex to verify acceptance criteria were met. Checkbox verification defaults to `gpt-6.3-astra` with `gpt-6.1-terra` fallback. It posts verifier verdicts but does not automatically open follow-up issues; maintainers or automation apply `verify:create-issue` or `verify:create-new-pr` when a non-PASS verdict needs follow-up work. Evaluate and compare receive the full PR diff, never a summary fallback; malformed/garbled patches and malformed quoted paths are unavailable code, while a genuine empty patch remains no change. Required acceptance evidence has an independent bounded prompt section; excluded non-directory archive payload entries and unavailable or truncated changed code floor PASS. The context builder discovers bounded workflow artifacts associated with the exact PR head or merge commit even without a pasted run URL. **CI-failure hard gate:** the context build (`agents_verifier_context.js`) emits a `ci_failed` output when any polled CI workflow concludes `failure` on the merge commit; the `Set unified verdict` step then floors the verdict at CONCERNS, overriding a PASS, so a merge that breaks `main` can never verify PASS regardless of the LLM's acceptance-criteria review. The context builder deliberately exits before CI and acceptance collection for the exact Workflows-local Maint 79 corpus-harvest PR: the head branch must be `verifier-corpus-harvest/auto`, both head and base repositories must be `stranske/Workflows`, and the controlled `automation` plus `model-selection` labels must be present. That bounded recurring data job is reviewed by Maint 79's own merge gates rather than generating a self-referential acceptance verdict.
* **Reusable Bot Comment Handler** ([`reusable-bot-comment-handler.yml`](../../.github/workflows/reusable-bot-comment-handler.yml)) queries active, non-outdated review threads from known bot authors (Copilot, CodeRabbit, Codex, etc.), writes size-bounded exact-head controller comments, revalidates the complete active-thread set immediately before triggering the configured agent, and keeps human-replied threads active until reviewer disposition. Manual callers retain their trigger label when snapshot revalidation aborts.
* **Reusable Backplane Conformance** ([`reusable-backplane-conformance.yml`](../../.github/workflows/reusable-backplane-conformance.yml)) validates a participating repo's emitted run-contract/v1 envelope (producer/bridge) or ingested satellite object (consumer) against the canonical Workflows-owned schemas plus the opt-in participant registry. No-op (`conformant=true`) for repos absent from `config/backplane_participants.json` or with status none/candidate. It binds an explicit `repo` input to the caller's repository; a mismatch fails. The opt-in `manifest-evidence-closure/v1` producer policy additionally verifies `evidence-object/v1` files, manifest SHA-256 values, and two-way `evidence_refs` closure. Inv-Man-Intake is the initial emitting participant using that policy.
* **Reusable 18 Autofix** ([`reusable-18-autofix.yml`](../../.github/workflows/reusable-18-autofix.yml)) provides the shared jobs used by autofix callers to stage, classify, and report automatic fixes. For same-repository fixes, the reusable workflow supplies the residual history and trend scripts alongside the PR comment action. It stores `ci/autofix/history.json` in the caller's `autofix-history-pr-<number>` artifact and reads the generated trend when building the comment.
* **Reusable 19 Dependency Repair Contract** ([`reusable-19-dependency-repair-contract.yml`](../../.github/workflows/reusable-19-dependency-repair-contract.yml)) validates dependency-bot and marked agent-repair provenance without executing pull-request code.
* **Reusable 20 PR Meta** ([`reusable-20-pr-meta.yml`](../../.github/workflows/reusable-20-pr-meta.yml)) manages PR body section updates for consumer repositories. (Its keepalive comment dispatch lane was removed 2026-11-28; no consumer listened for the `codex-pr-comment-command` dispatch it sent.)
* **GitHub API caching** – `.github/scripts/github-api-cache*.js` caches PR metadata, labels, and file lists for 60s by default to reduce repeated API calls across keepalive and PR-meta runs. Configure TTL via `GITHUB_API_CACHE_TTL_MS` or `GITHUB_API_CACHE_TTL_SECONDS`; the backend defaults to in-memory (`GITHUB_API_CACHE_BACKEND=memory`). Cache entries are invalidated on PR-related webhook events, and hit/miss metrics are logged as `GitHub API cache: hits=...`.
* **Maint 45 Cosmetic Repair** ([`maint-45-cosmetic-repair.yml`](../../.github/workflows/maint-45-cosmetic-repair.yml)) lets maintainers preview or repair a guarded pytest tolerance or snapshot. See the [cosmetic repair guide](../ops/cosmetic-repair.md).
* **Maint 92 Sync Action Versions** ([`maint-92-sync-action-versions.yml`](../../.github/workflows/maint-92-sync-action-versions.yml)) syncs action version pins from `.github/workflows` into the workflow templates after Dependabot updates land.
* The weekly PyPI freshness report for every CI/autofix tool pinned in `autofix-versions.env` (the list is derived from that file through `scripts/sync_dev_dependencies.py:DEV_TOOL_PACKAGES`) is the "Tool version report" step of [`maint-auto-update-pypi-versions.yml`](../../.github/workflows/maint-auto-update-pypi-versions.yml). It ran as a separate Maint 50 workflow until 2026-11-28.
* **Maint 39 Test LLM Providers** ([`maint-39-test-llm-providers.yml`](../../.github/workflows/maint-39-test-llm-providers.yml)) smoke-tests OpenAI credentials for task completion analysis and reports configured Anthropic and regex fallback availability through `tools.llm_provider.check_providers()`. Retired GitHub Models is excluded from dispatch and smoke testing but remains in the availability report.
* **Maint 93 Sync Pyproject from Versions Env** ([`maint-93-sync-pyproject-from-env.yml`](../../.github/workflows/maint-93-sync-pyproject-from-env.yml)) runs only by manual dispatch on a selected non-default branch. It aligns source files, including `pyproject.toml`, templates, and direct `requirements.lock` pins, to the canonical `autofix-versions.env` file and commits any changes back to that topic. Gate checks source alignment before merge.
* **Maint 52 Validate Workflows** ([`maint-52-validate-workflows.yml`](../../.github/workflows/maint-52-validate-workflows.yml)) dry-parses every workflow with `yq`, runs `actionlint` with the repository allowlist, and fails fast when malformed YAML or unapproved actionlint findings slip in.
* **Maint 52 Sync Dev Versions** ([`maint-52-sync-dev-versions.yml`](../../.github/workflows/maint-52-sync-dev-versions.yml)) propagates already-validated canonical source pins (ruff, mypy, black, isort, pytest, pytest-cov, pytest-xdist, hypothesis, coverage, and docformatter) from the settled `autofix-versions.env` commit to consumer `pyproject.toml` files, managed pre-commit hook revisions, and direct pins in `requirements.lock` and `requirements-dev.lock`; it never independently proposes newer upstream versions. The workflow reports source pin freshness, discovers consumers with `scripts/list_registered_consumer_repos.py`, orders producer repos before paired consumers using `config/consumer_dev_pin_pairs.json` and `scripts/pair_dev_pin_wave.py` (advancing a paired consumer's producer SHA/snapshot when the producer's merged default branch co-resolves, or deferring publication with exit 3 until it does), and uses `REPO_TOKEN` for cross-repository writes. Changing the pins, propagation script, or pairing config starts a new wave.
* **Maint Auto-Update PyPI Versions** ([`maint-auto-update-pypi-versions.yml`](../../.github/workflows/maint-auto-update-pypi-versions.yml)) is the sole Monday source-proposal lane for `autofix-versions.env`, batching routine updates into one mutable PR and permitting an explicit security override outside the weekly window. Because it changes a `.github/workflows` file, its proposal push needs workflow-write credentials: it mints the Workflows App token (`WORKFLOWS_APP_ID` / `WORKFLOWS_APP_PRIVATE_KEY`, with `contents`, `pull-requests` and `workflows: write`, the same App Maint 68 uses to write consumer workflow files) and uses it for checkout, push and the PR. `OWNER_PR_PAT` is only a fallback when the App token cannot be minted, and must then be a classic PAT with `repo` and `workflow` scopes; with neither credential the lane fails closed before pin edits. When a proposal fails at "Require workflow-capable proposal token", check the App installation's permissions first.
* **Maint 62 Integration Consumer** ([`maint-62-integration-consumer.yml`](../../.github/workflows/maint-62-integration-consumer.yml)) exercises the reusable Python CI against the integration fixture. Daily runs at 05:05 UTC, published releases, and manual dispatches run the full scenario matrix. Relevant PRs run the affected scenarios. The workflow maintains the `integration-test` failure issue.
* The consumer-specific label guide `templates/consumer-repo/docs/LABELS.md` reaches consumer `docs/LABELS.md` through the Maint 68 manifest sync (a reviewed PR in each consumer) and reaches Workflows-Integration-Tests through the Maint 69 apply step. The direct-push Maint 65 label sync was retired on 2026-11-28 after 20 of its last 20 runs failed on branch protection; see the [retirement ledger](../archive/ARCHIVE_WORKFLOWS.md#maint-65-sync-label-docs).
* **Maint 66 Monthly Audit** ([`maint-66-monthly-audit.yml`](../../.github/workflows/maint-66-monthly-audit.yml)) performs comprehensive monthly workflow health audits, collecting statistics and creating actionable tracking issues; operator checklist in [`WORKFLOW_AUDIT_PROCEDURE.md`](WORKFLOW_AUDIT_PROCEDURE.md).
* **Maint 48 Docs Drift Audit** ([`maint-48-docs-drift-audit.yml`](../../.github/workflows/maint-48-docs-drift-audit.yml)) seeds a monthly scoped docs-drift audit issue (deduped) for the lane fleet to diff the canonical docs against reality and open fix PRs.
* **Maint 87 Docs Drift Fix Agent** ([`maint-87-docs-drift-fix-agent.yml`](../../.github/workflows/maint-87-docs-drift-fix-agent.yml)) runs the deterministic docs-drift check weekly and turns its output into bounded, agent-ready repair batches via `scripts/docs_drift_fix_agent.py`. Complements maint-48: that seeds an LLM semantic diff, this proves mechanical drift (dangling refs, workflow-inventory omissions). It scans the configured source-of-truth docs plus every living Markdown file under `docs/` (dated records such as archives, evidence snapshots, reports and plans are excluded) and keeps a dangling reference only when the cited file once existed in the repository's git history, so references to other repositories' files are dropped and counted. The weekly scheduled run also files a repair in every repository except `stranske/Template` (owner decision 2026-12-25): one issue for the page with the most findings, labelled `documentation` and `priority:normal` so the opener can rank it, and nothing while a docs-drift repair issue is still open there. Findings on pages whose name marks a dated record (a PR evaluation, an issue plan, a progress log) are counted and never filed. Scheduled runs and explicit `apply` dispatches share one non-cancelling concurrency lane. Workflows retains the fleet-wide docs registry; each consumer receives only a local README/agent-guidance config.
* **Maint 94 Interop Refresh Pins** ([`maint-94-interop-refresh-pins.yml`](../../.github/workflows/maint-94-interop-refresh-pins.yml)) refreshes pinned upstream interop fixture copies at each upstream `main` commit in Manager-Mosaic and Deliverable-Render, opens or updates one compatibility pull request per reader, and merges that pull request on a later run when required checks succeed.
* **Maint 95 Interop Recipes** ([`maint-95-interop-recipes.yml`](../../.github/workflows/maint-95-interop-recipes.yml)) runs every JSON recipe in `recipes/` in its own job. It runs daily at 10:17 UTC, on manual dispatch, and on pull requests and pushes to `main` that change recipes, the recipe runner, or this workflow. `scripts/interop_status.py` counts its completed schedule and push runs on `main` toward `recipes passing`.
* **Maint 60 Release** ([`maint-60-release.yml`](../../.github/workflows/maint-60-release.yml)) runs on `v*` tags and moves the legacy floating `v1` tag when `github.ref_name` matches `v1.*`. It no longer writes the release: release-please (maint-61) does. Consumers use `@main`.
* **Maint 61 Release Please** ([`maint-61-release-please.yml`](../../.github/workflows/maint-61-release-please.yml)) runs release-please on pushes to `main` with the Workflows GitHub App token (required: a mint failure fails the run, because a tag pushed with `github.token` would not trigger maint-60), to maintain the Conventional Commits-driven Release PR, changelog, tags, and GitHub releases from the manifest seeded at `1.1.2`.
Maint 68 dispatch input `cleanup_branches=false` preserves that restriction through
canary qualification, promotion, Maint 71 recovery and explicit post-merge cleanup.
Existing maintenance defaults remain enabled; repository automatic deletion on merge
is a separate existing setting.

Maint 68 and Maint 71 compare the rendered consumer delivery digest across main
commits before refreshing canaries. Their shared renderer uses the manifest
compiler, copied payload, repository scopes/removals and generated status-ignore
block. Maint 71 provisions Python/PyYAML explicitly for this renderer. A disjoint
payload change waits for the sealed cycle to finish, fail, or reach the one-hour
bound; unchanged content preserves its reviewed head and seal. See the
[refresh contract](../ops/CONSUMER_REPO_MAINTENANCE.md) for receipt and queue rules.

## Agents Control Plane

Manual Agents Verifier dispatch supports `evidence_profile=expanded` for a
documented input-limit recovery. It uses fixed larger code/comment/evidence
limits, keeps standard defaults and all non-PASS floors, and participates in
the consumer caller's unchanged-state fingerprint. Native input-capacity preflight
runs in both profiles for native routes with registry capacity facts, including schema
repair. Standard routes without those facts normally keep their existing client behavior
and make no capacity claim. Only expanded checks the complete raw capture; evidence
and coverage floors remain unconditional. Both Python modes retain expanded capacity
receipts even when generation fails.
The Python entry point records capture obligations inside the existing input
snapshot, after validating its context hash. Expanded preflight retains this
inventory alongside prompt coverage in capacity receipts and rejects incomplete
capture or clipped prompts before native counting and generation. Standalone
manifest emission is local; comparison uploads retain the embedded inventory
through their existing snapshot path.
OpenAI models with registry capacity facts use a verifier-local Responses adapter copy; Sonnet's native
Models API supplies exact-model limits before its Messages count. Unsupported
models/transports or unavailable counts remain NON_PASS. Native input limits and
combined input/output context limits are independent; Terra no longer reserves
output twice against its input-only bound. The expanded fingerprint uses
`bounded-native-capacity-v10`; standard keeps `bounded-native-capacity-v2`.
Expanded diff allocation is bounded to 4,194,304 characters; this is not a native
token limit or a capacity verdict. Complete retrieval and native counting still gate generation.
See the bounded input-limit
recovery contract in `docs/ops/CONSUMER_REPO_MAINTENANCE.md`.

The agent workflows coordinate Codex and chat orchestration across topics:

Consumer default note: `agents-pr-meta-v4.yml` is a Workflows-repo service workflow. The default consumer installation uses the consumer-template [`agents-80-pr-event-hub.yml`](../../templates/consumer-repo/.github/workflows/agents-80-pr-event-hub.yml) PR event hub and [`agents-81-gate-followups.yml`](../../templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml) workflows (plus `agents-verifier.yml`, `pr-00-gate.yml`, `AGENTS.md`, and `CLAUDE.md`).

To find hosted workflows that read PR context, run `python scripts/workflow_pr_context_audit.py --only-pr-context` from the repository root.

* **Agents Model Profile Trial** ([`agents-model-profile-trial.yml`](../../.github/workflows/agents-model-profile-trial.yml)) is the manual single-arm dispatch shim for the frozen Astra/Sol/Terra/Luna plumbing canary (`profile_id` choices include `codex-6-astra-high` at lines 26–30). The shim calls only the exact reusable-workflow commit recorded in `.github/agents/registry.yml` (for example `runner_ref: …reusable-model-profile-trial.yml@b06c6d16…` at line 24); three-arm ordering and capacity reservation remain Orchestrator responsibilities.
* **Agents Keepalive Loop** ([`agents-keepalive-loop.yml`](../../.github/workflows/agents-keepalive-loop.yml)) evaluates non-push Gate completions, eligible PR label events and manual dispatches in Workflows. It can recover the PR from the Gate head SHA when the event omits the association. Removing `agents:local-loop` wakes evaluation after the local writer hands back an opted-in PR. The evaluator reads the current head, checklist, Gate and hold state. Its decision selects the action and registry-backed runner. The workflow defaults to `contents: read`; individual jobs declare the permissions they need. The final summary records the outcome, and a possible authority failure starts a bounded recovery challenge. [Runner selection](../keepalive/MULTI_AGENT_ROUTING.md) · [Consumer handoff](WORKFLOW_SYSTEM.md#issue-intake-pr-events-and-keepalive)
* **Agents Keepalive Sweep** ([`agents-keepalive-sweep.yml`](../../.github/workflows/agents-keepalive-sweep.yml)) is an hourly level-based resync (#2267): it re-dispatches the active keepalive workflow only for open, non-draft PRs with `agents:keepalive` and an agent routing label; `agent:needs-attention`, `agent:rate-limited`, and `agent:retry` alone do not qualify. This lets a silent zero-commit round (which emits no follow-up event) be re-evaluated instead of stalling. Every scheduled sweep wakeup bypasses state debounce, but ordinary PRs retain completed-runner debounce and remain non-forced. Only a due automation-owned authority challenge gets `force_retry` plus its exact boundary-fingerprint provenance. The sweep signs that claim with the dedicated `KEEPALIVE_AUTHORITY_SIGNING_KEY`, binding it to the repository, PR, random nonce, and exact sweep run/attempt without reusing a GitHub App identity key. The receiving workflow verifies the HMAC before allowing the due challenge to bypass runner debounce, and refuses runner dispatch when a supplied claim cannot be verified. Without a signing key the sweep sends only an ordinary non-forced recheck, so another workflow sharing the `github-actions[bot]` actor cannot confirm a public fingerprint. A green recheck clears the challenge, while only the signed sweep-selected allowlisted authority projection failing again records its constrained human action and applies `needs-human`; arbitrary runner text never enters durable state. Confirmed `needs-human` blockers remain preserved.
* Progress review feedback in `agents-keepalive-loop.yml` is skipped when `review_result.json` is missing or empty via `node .github/scripts/should-post-review.js review_result.json` (`.github/scripts/keepalive_review_guard.js`) and `if: steps.review_guard.outputs.should_post_review == 'true'`. The guard treats the review as empty when `.review` is `null` or `""`, or when `.review.score`, `.review.feedback`, and `.review.suggestions` are all `null`, `""`, empty arrays, or missing; an equivalent `jq` check for nested `.review` payloads is `jq -e '(.review? | type == "object") and ([.review.score, .review.feedback, .review.suggestions] | any(. != null and (if type == "string" then (gsub("^\\s+|\\s+$"; "") | length > 0) elif type == "array" then (length > 0) else true end)))' review_result.json`.
* **Keepalive Loop Reporter** ([`agents-keepalive-loop-reporter.yml`](../../.github/workflows/agents-keepalive-loop-reporter.yml)) posts the keepalive summary comment when the keepalive run is cancelled or fails before the summary job can execute, preserving the final status for triage. The consumer reporter remains active in both consolidated and non-consolidated mode because both sweep paths can dispatch Gate Followups attempts whose receipts require reconciliation.
* **Agents 67 Autofix Loop** ([`agents-autofix-loop.yml`](../../.github/workflows/agents-autofix-loop.yml)) evaluates failed Gate runs and supports a manual Gate-run selection. It checks PR ownership, opt-in, failure type, attempt limits and the selected agent's `pr_autofix` capability before reserving a runner. Local-loop PRs return to their local writer. Generated `sync/workflows-*` PRs follow Maint 71's delivery process. [Repair and formatting routes](#autofix-routes)
* **Keepalive Branch Sync** ([`agents-keepalive-branch-sync.yml`](../../.github/workflows/agents-keepalive-branch-sync.yml)) issues short-lived sync branches, merges the reconciliation PR automatically, and tears down the branch once the update lands so keepalive can clear branch drift without human intervention.
* **Keepalive Dispatch Handler** ([`agents-keepalive-dispatch-handler.yml`](../../.github/workflows/agents-keepalive-dispatch-handler.yml)) listens for keepalive `repository_dispatch` payloads and replays them so keepalive actions stay aligned with branch-sync repairs.
* **Agents PR meta manager** ([`agents-pr-meta-v4.yml`](../../.github/workflows/agents-pr-meta-v4.yml)) is the Workflows-repo PR meta manager, using external scripts to stay under GitHub workflow parser limits. It responds to open, synchronize, reopen, comment, and Gate-completion events, but not PR-body edits: because this workflow writes the body, observing those edits can turn metadata-only check URLs into a self-trigger loop. It skips release-please release PRs because release-please owns those PR bodies and must parse them after merge. Consumer repos should use the current consumer-template PR event hub and Gate followups workflow pair unless they are intentionally maintaining a legacy compatibility file. The shared status renderer excludes the legacy metadata manager and current Agents PR Event Hub from derived run tables. PR 46 Dependency Repair Contract retains its last completed exact-head provenance result without its changing run URL; a newer pending run does not replace that result. If only pending contract runs remain on the latest page, one completed-run lookup constrained to the same head recovers the result. Missing evidence points to PR checks instead of claiming that an intentionally filtered observer never started. Current in-flight results and merge authority remain in PR checks. Both observer exclusion and contract recognition match display names and workflow paths so renaming cannot restore the URL feedback loop. Both recent-page and recovered runs must carry the requested implementation head; an absent head causes no lookup. If those runs crowd Gate out of the latest 100 exact-head runs, the renderer makes one targeted `pr-00-gate.yml` lookup for the same head; a missing workflow remains unknown and API failures do not become success. Real Gate state changes and task checkboxes remain visible. This is display-loop prevention, not permission to skip required checks or merge reviews.
* **Agents Bot Comment Handler** ([`agents-bot-comment-handler.yml`](../../.github/workflows/agents-bot-comment-handler.yml)) dispatches the reusable bot comment handler after Gate success, manual dispatch, or the `autofix:bot-comments` label to address bot review comments.
* **Agents 63 Issue Intake** ([`agents-63-issue-intake.yml`](../../.github/workflows/agents-63-issue-intake.yml)) is the canonical front door. It now listens for `agent:codex` labels directly and routes both label triggers and ChatGPT sync requests through the shared normalization pipeline.
* **Agents 64 Verify Agent Assignment** ([`agents-64-verify-agent-assignment.yml`](../../.github/workflows/agents-64-verify-agent-assignment.yml)) validates that labelled issues retain an approved agent assignee and publishes the verification outputs.
* **Agents Issue Optimizer** ([`agents-issue-optimizer.yml`](../../.github/workflows/agents-issue-optimizer.yml)) runs issue optimization and formatting passes when `agents:optimize`, `agents:apply-suggestions`, or `agents:format` labels are applied (or via `workflow_dispatch` with `phase`: `analyze`, `apply`, or `format`).
* **Agents Issue Format Guard** ([`agents-issue-format-guard.yml`](../../.github/workflows/agents-issue-format-guard.yml)) validates opened, edited, reopened, closed, hold/exemption-label changes, and manual dispatch against `AGENT_ISSUE_FORMAT`; durable, wontfix, automated, and bot-authored issues remain exempt. Applying one of those exemption labels wakes the guard, and an exempt issue immediately releases any stale `agents:format` lease. A closed issue also clears `agents:auto-pilot-pause`, but only after a fresh issue-state read confirms it has not reopened. The validator requires the `Tasks` and `Acceptance Criteria` structure plus concrete task/verification evidence, preserves nested Markdown subsections, and reports `Why`, `Scope`, `Implementation Notes`, and `Non-Goals` as advisory. When a checkout is available, it also rejects three or more non-create path citations that resolve nowhere in that repository; only paths that are direct objects of explicit file-creation phrases are exempt, while modification phrases such as “add validation to path” still require that path to resolve. Quoted and contract-accepted unquoted task paths are checked, while absolute and parent-relative paths never count as evidence. `agents:auto-pilot-pause` and `needs-human` hold optimizer dispatch. Any invalid non-exempt issue change on those triggers (opened, edited, reopened, eligible hold/exemption label events, or manual dispatch) clears a stale `agents:formatted` marker; hold removal revalidates before restoring it. Non-conforming unheld work is dispatched to the optimizer's `format` phase, whose formatter feeds the validator's report back to the model (`rewrite_until_valid` in `.github/scripts/issue_format.py`); a rewrite that still fails posts `<!-- issue-optimizer:rewrite-failed -->` and counts as a real attempt, while an optimizer crash is counted separately. After three real attempts, three crashes, or six dispatches for one unchanged body, the guard applies `agents:auto-pilot-pause`, releases `agents:format`, and says that the opener lane (opener-core) rewrites and re-validates paused issues automatically and no human action is required; removing the pause label forces an earlier retry with a fresh budget. The optimizer also releases that lease immediately when its live eligibility recheck skips format work.
* **Agents 66 Moderate Connector Comments** ([`agents-moderate-connector.yml`](../../.github/workflows/agents-moderate-connector.yml)) skips human-authored PR comments before runner allocation and moderates connector-authored comments, enforcing repository allow/deny lists and applying the debugging label when deletions occur.
* **Health 45 Agents Guard** ([`agents-guard.yml`](../../.github/workflows/agents-guard.yml)) applies repository-level guardrails before agent workflows run.
* **PR 46 Dependency Repair Contract** ([source](../../.github/workflows/pr-46-dependency-repair-contract.yml)) binds an eligible dependency or promotion PR to its exact head and records a read-only provenance verdict. The source runs from the default branch after Gate, on recent promotion-label changes or on an exact-head operator request. Its resolver job reads the Gate run and workflow metadata with the workflow token at `actions: read`, alongside `contents: read` and `pull-requests: read`. See the [operator guide](../ops/DEPENDENCY_REPAIR_PROMOTION.md#finding-the-provenance-verdict) for receiving-template behavior.
* **Duplicate Detection** ([`agents-dedup.yml`](../../.github/workflows/agents-dedup.yml)) detects duplicate issues using semantic similarity analysis and posts findings as a comment.
* **Create Issue from Verification (Enhanced)** ([`agents-verify-to-issue-v2.yml`](../../.github/workflows/agents-verify-to-issue-v2.yml)) creates issue-only follow-up work from verification feedback when `verify:create-issue` is applied to a merged PR with a non-PASS verifier report. The legacy v1 issue workflow has been removed.
* **Create New PR from Verification** ([`agents-verify-to-new-pr.yml`](../../.github/workflows/agents-verify-to-new-pr.yml)) checks terminal verification and chain depth, reuses an existing follow-up for the same source PR or files one issue with the `follow-up` label, and records the disposition. The shared opener discovers the open issue and owns worker selection. Issue publication prefers the scoped Workflows App, then the owner PAT, service PAT and workflow token.
* **Auto-lock dependency PRs** ([`maint-auto-lock-deps.yml`](../../.github/workflows/maint-auto-lock-deps.yml)) grants `agents:allow-change` to Dependabot and Renovate PRs on a trusted open event. A separate PR event path regenerates and publishes `requirements.lock` when a same-repository dependency bot updates an input. This is the Workflows-local backstop to the fleet Renovate pip-compile manager.
* **Agents Verifier** ([`agents-verifier.yml`](../../.github/workflows/agents-verifier.yml)) runs when `verify:*` labels are applied to a pull request (or via manual dispatch) to assemble acceptance/task context, execute LLM-based verifier modes, and post a verdict. `checkbox` mode uses the Codex CLI to drive checklist-style verification, while `evaluate` and `compare` run non-Codex verifier flows. In `compare` mode, two configured LLM providers (`gpt-6.2-sol` + `claude-sonnet-5-5`, per `config/model_registry.json` and `config/llm_slots.json`) evaluate independently; the default `evidence_profile=standard` aggregates available result rows without requiring both slots (while `evidence_profile=expanded` requires complete `used_llm=true` PASS from both slots). On CONCERNS or FAIL, maintainers or follow-up automation can apply `verify:create-issue` for an issue-only follow-up or `verify:create-new-pr` to trigger `agents-verify-to-new-pr.yml`, which uses a 4-round LLM pipeline to generate a follow-up issue when chain-depth policy allows it. The `verify:create-new-pr` path enforces the follow-up chain-depth cap, records policy/disposition metadata, and applies `needs-human` at the limit. See [`docs/analysis/verify-compare-40pr-evaluation-feb-2026.md`](../analysis/verify-compare-40pr-evaluation-feb-2026.md) for the Feb 2026 evaluation baseline.
* **agents-weekly-metrics** ([`agents-weekly-metrics.yml`](../../.github/workflows/agents-weekly-metrics.yml)) aggregates agent metrics (keepalive, autofix, verifier) on a weekly schedule and generates a markdown summary.
### Issue label diagnostic

* **Agents 65 Debug Issue Event** ([`agents-debug-issue-event.yml`](../../.github/workflows/agents-debug-issue-event.yml)) inspects an issue’s current labels on demand. Supply its number and, to inspect a historical label change, the issue event ID. Run `gh api --paginate repos/stranske/Workflows/issues/NUMBER/events --jq '.[] | select(.event == "labeled" or .event == "unlabeled") | [.id, .event, .label.name] | @tsv'` to find the ID. Then run `gh workflow run agents-debug-issue-event.yml -f issue_number=NUMBER -f event_id=ID` and open the “Inspect issue and label event” step in its run log. Omit `event_id` for current labels alone.
* **CI Autofix Loop** ([`autofix.yml`](../../.github/workflows/autofix.yml)) resolves the PR from failed or timed-out CI runs and eligible autofix label events, then calls Reusable 18 Autofix for formatter and lint repairs. See the [autofix routes](#autofix-routes) for eligibility and output.
* **Reusable Agents Issue Bridge** ([`reusable-agents-issue-bridge.yml`](../../.github/workflows/reusable-agents-issue-bridge.yml)) provides reusable agent bootstrap steps for creating PRs from GitHub issues across multiple agent types.

## Repository Health Checks

Health workflows monitor scheduled conditions, validate changes or provide callable checks.

* **Health 40 Repo Selfcheck** ([`health-40-repo-selfcheck.yml`](../../.github/workflows/health-40-repo-selfcheck.yml)) runs Monday at 06:20 UTC or by manual dispatch. It inventories required labels, reports default-branch protection and publishes its status table in the run summary and health snapshot issue. With an admin probe token, it compares protection to the required contexts file and dispatches Health 44 when that workflow can apply a fix. Extra contexts require operator review. Health 44 writes branch protection. Health snapshot issue updates are best-effort and use registered issue-capable credentials.
* **Health 40 Sweep** ([`health-40-sweep.yml`](../../.github/workflows/health-40-sweep.yml)) runs liveness and stale claim checks on both the daily 06:25 UTC and Monday 05:05 UTC schedules. The Monday run also runs Actionlint, and manual dispatch runs all three jobs. The claim job rereads open issues with `status:in-progress` and releases claims older than 24 hours when no linked open or merged PR exists. See the [Health 40 runbook](WORKFLOW_SYSTEM.md#health-40-sweep-health-40-sweepyml).
* **Health 77 Cursor Auth Check** ([`health-77-cursor-auth-check.yml`](../../.github/workflows/health-77-cursor-auth-check.yml)) checks daily for the presence of the `CURSOR_API_KEY` secret.
* **Health 79 Muse Auth Check** ([`health-79-muse-auth-check.yml`](../../.github/workflows/health-79-muse-auth-check.yml)) checks daily for the presence of the `META_API_KEY` secret and that Muse starts (`muse exec` with the echo provider); it runs no shell command beyond that startup probe.
* **Health 42 Actionlint** ([`health-42-actionlint.yml`](../../.github/workflows/health-42-actionlint.yml)) provides the reusable Actionlint leg for the sweep or ad-hoc rehearsals.
* **Health 44 Gate Branch Protection** ([`health-44-gate-branch-protection.yml`](../../.github/workflows/health-44-gate-branch-protection.yml)) ensures branch protection stays aligned with Gate expectations.
* **Health 46 Codex Auth Check** ([`health-46-codex-auth-check.yml`](../../.github/workflows/health-46-codex-auth-check.yml)) checks `CODEX_AUTH_JSON` twice daily via `scripts/codex_auth_alert.py`, lists open `CODEX_AUTH_JSON` `auth-expiring` issues before running, opens an alert when remaining lifetime drops below 48h, has expired, or is missing/invalid/undecodable, and updates the open alert's title, body, and adds one status-change comment when the status transitions (or refreshes the issue on `workflow_dispatch` `force_check` without posting a duplicate comment); missing, malformed, or undecodable auth fails the health run instead of reporting success.
* **Health 50 Security Scan** ([`health-50-security-scan.yml`](../../.github/workflows/health-50-security-scan.yml)) runs CodeQL security analysis on Python code (push, PR, weekly schedule).
* **Health 51 Actions SAST (zizmor)** ([`health-51-zizmor.yml`](../../.github/workflows/health-51-zizmor.yml)) runs zizmor static analysis over the shipped GitHub Actions YAML (both template dirs + this repo) and uploads findings to code scanning (push, PR, weekly schedule).
* **Health 52 Semgrep Scan** ([`health-52-semgrep.yml`](../../.github/workflows/health-52-semgrep.yml)) runs advisory Semgrep CE analysis for Python, GitHub Actions, default, and secrets rulesets, then uploads SARIF to code scanning when a report is produced (push, PR, weekly schedule).
* **Health 53 Scorecard** ([`health-53-scorecard.yml`](../../.github/workflows/health-53-scorecard.yml)) runs the OpenSSF Scorecard supply-chain posture scan (report-only/advisory) and uploads findings to code scanning (push to main, `branch_protection_rule`, weekly schedule, manual dispatch). The weekly repo-review coordinator also consumes the published Scorecard API results as a human-gated supplemental candidate source (`scorecard-scan.json`).
* **Health 67 Integration Sync Check** ([`health-67-integration-sync-check.yml`](../../.github/workflows/health-67-integration-sync-check.yml)) compares `templates/integration-repo/` to Workflows-Integration-Tests (`workflow_run` after [`maint-69-sync-integration-repo.yml`](../../.github/workflows/maint-69-sync-integration-repo.yml) succeeds on `main`, PR, `repository_dispatch`, daily schedule, manual dispatch). Waiting for `Maint 69` via `workflow_run` avoids racing sync pushes on merge to `main`, and pull-request runs report comparison results in the job summary without opening or closing `integration-sync` drift issues before merged `main` changes sync. Manual dispatch can toggle CI/versions/input checks individually to avoid cloning or running sections that are not needed while still filing drift issues on non-PR runs when enabled checks detect problems.
* **Health 68 Consumer Sync Drift Check** ([`health-68-consumer-sync-drift.yml`](../../.github/workflows/health-68-consumer-sync-drift.yml)) compares registered consumer repos with the compiled sync plan. The [drift coverage states](../ops/CONSUMER_REPO_MAINTENANCE.md#drift-coverage-states) define its triggers and transient alerts. Gate activity-type differences are reported separately for visibility, including for create-only Gates.
* **Health 70 Validate Sync Manifest** ([`health-70-validate-sync-manifest.yml`](../../.github/workflows/health-70-validate-sync-manifest.yml)) checks that consumer-managed files are declared in the sync manifest on matching pushes and PRs.
* **Health 71 Sync Health Check** ([`health-71-sync-health-check.yml`](../../.github/workflows/health-71-sync-health-check.yml)) runs daily at 06:00 UTC and on manual dispatch across three checks:
  1. **Consumer sync health**: monitors recent `maint-68-sync-consumer-repos` runs, opens or updates a `sync-failure,automated` issue when all recent runs failed or sync is stale, and closes it on recovery. Manual dispatches can set `lookback_runs` / `max_age_hours` and reuse `scripts/list_registered_consumer_repos.py` for the repo list.
  2. **Durable tracker liveness**: runs `scripts/check_durable_tracker_liveness.py --comment-on-failure` against `config/durable_tracker_liveness.yml` to alert when durable tracker source workflows miss their configured cadence.
  3. **Fleet-wide dead scheduled workflows**: runs `scripts/check_durable_tracker_liveness.py --dead-schedules` across every registered consumer repository from `scripts/list_registered_consumer_repos.py` plus `stranske/Workflows` (skipping repositories with Actions disabled such as `Counter_Risk` and disabled workflows). Requires `OWNER_PR_PAT` via `GH_TOKEN` (failing closed in GitHub Actions without falling back to `GITHUB_TOKEN`). Queries failed `schedule` runs over the last 8 days once per enabled repository and inspects the last successful `schedule` run only for workflows with failures; a workflow is dead when its last 2+ scheduled runs failed (after the last good scheduled run) and it has had no good scheduled run for at least 3 days (daily or more frequent schedules) or 8 days (all other schedules), or never succeeded. Unreadable API responses are reported as `not read` and never count as healthy or dead. Opens at most 3 `AGENT_ISSUE_FORMAT`-compliant issues per UTC day fleet-wide (oldest failure first), counting all marked issues created that day (open and closed) toward the budget, in each owning repository with label `priority:normal` (omitting `automated`), failing job/step, last good run, failure count, last 15 log lines, post-merge check under `Effect to look for after the merge`, and a hidden marker (`<!-- health-71:dead-schedule:workflow=<file> -->`) for deduplication. Closes open Health 71-owned marked issues automatically (after verifying the immutable issue creator matches the authenticated `OWNER_PR_PAT` actor without an unrelated GitHub App, along with the exact Health 71 title and leading marker, failing closed if actor identity cannot be verified) with an explanatory comment on the first good scheduled run after the issue was opened, when the workflow file is gone, or when the workflow is switched off. Prints the counts (`scheduled workflows looked at`, `dead N`, `issue already open`, `opened today`, `closed today`, `not read`) to the job summary, continues past individual repository errors, and exits non-zero if any fleet read or write was refused.
* **Health 72 Template Sync** ([`health-72-template-sync.yml`](../../.github/workflows/health-72-template-sync.yml)) checks manifest-declared source and template pairs on relevant PRs and pushes. On same-repository PRs it runs `scripts/consumer_sync/sync_templates.sh` and pushes any template corrections before validating with `scripts/consumer_sync/validate_template_sync.py`.
* **Health 73 Template Completeness** ([`health-73-template-completeness.yml`](../../.github/workflows/health-73-template-completeness.yml)) validates that consumer-intended workflows exist in the template directory and sync manifest - prevents workflows from being added to .github/workflows/ without being synced to consumer repos (PR, push on workflow/template changes).
* **Health 74 Template Drift** ([`health-74-template-drift.yml`](../../.github/workflows/health-74-template-drift.yml)) checks normalized content drift between main workflows that have consumer template counterparts and their `templates/consumer-repo/` copies. It fails on unallowlisted drift and permits only fingerprinted baseline differences recorded in `config/template-drift-allowlist.txt` (PR, push on any `.github/workflows/*.yml`, template workflow, checker, or allowlist change).
* **Health 75 API Rate Diagnostic** ([`health-75-api-rate-diagnostic.yml`](../../.github/workflows/health-75-api-rate-diagnostic.yml)) checks PAT and GitHub App rate-limit usage hourly and alerts above 85%. Use `include_consumer_repos`, `run_load_sharing_checks` and `verify_actions_access` to choose the checks in a manual run.
* **Health 76 Codex CLI Freshness** ([`health-76-codex-cli-freshness.yml`](../../.github/workflows/health-76-codex-cli-freshness.yml)) emits a weekly machine-readable freshness contract for the verifier `@openai/codex` CLI pin and uploads the deliberate update path as an artifact (scheduled weekly, manual dispatch).
* **Health 78 Backplane Contract Integrity** ([`health-78-backplane-contract.yml`](../../.github/workflows/health-78-backplane-contract.yml)) validates the run-contract/v1 schemas, participant registry and bundled valid and invalid fixtures. It runs on relevant PRs and main pushes, Mondays at 06:43 UTC, and manual dispatch.
* **Health 83 Dependency Sync Efficiency** ([`health-83-dependency-sync-efficiency.yml`](../../.github/workflows/health-83-dependency-sync-efficiency.yml)) publishes a weekly, fixture-backed advisory report for dependency-bot, consumer-sync, and dev-tool-sync maintenance and also runs once for each completed immutable sync plan. Its source-only `dependency_sync_run_window.js` collector subdivides dense created-time intervals before GitHub's filtered 1,000-run ceiling, deduplicates inclusive boundaries, validates page completeness, and reconciles parent counts and observed identities with child unions. This is consistency-checked API observation, not an atomic historical snapshot: undetectable same-count changes to unseen identities cannot be ruled out. A failed, inconsistent or unsplittable interval makes `window_complete=false` and advisory state `unknown`; partial collection is not completion evidence. It measures stable-delivery force pushes, draft/ready cycles, reviewer events, and review-to-seal convergence; all-time history remains explicitly incomplete. The dedicated efficiency tracker (`#2897`) gets a new comment only when the result fingerprint changes; otherwise the latest comment and the issue summary are updated in place.
* **Health 84 LangSmith Observability** ([`health-84-langsmith-observability.yml`](../../.github/workflows/health-84-langsmith-observability.yml)) independently monitors LangSmith dashboard/conformance cadence, cloud trace freshness, and intentional pause review dates. It upserts one durable health issue and adds `agent:needs-attention` while degraded, and `needs-human` only when cloud credentials are unavailable (daily schedule, manual dispatch).
* **Health 85 CI Time Budget** ([`health-85-ci-time-budget.yml`](../../.github/workflows/health-85-ci-time-budget.yml)) measures Gate bottlenecks daily, publishes the fleet's CI budget, and files/updates/closes `ci-budget` issues using the recovery control below.
* **Health 86 Repeated Failure Alert** ([`health-86-repeated-failure-alert.yml`](../../.github/workflows/health-86-repeated-failure-alert.yml)) opens a ready `priority:high` agent issue when `Merge Sync PRs` or `Maint 52 Sync Dev Versions` fails three times in a row on `main`, updates only the streak section on later failures, and closes on the next success (`workflow_run` after each completion on `main`).

* **Maint 68 Sync Consumer Repos** ([`maint-68-sync-consumer-repos.yml`](../../.github/workflows/maint-68-sync-consumer-repos.yml)) coalesces workflow-template updates into stable ready-for-review `sync/workflows-candidate` and `sync/workflows-delivery` PRs. Scheduled reconciliation uses the full typed manifest; a bounded source repair may use an exact base/head source-delta plan, whose immutable scope and transitive manifest-declared `requires` targets are carried through Maint 71 canary evidence into promotion. Every promotion reconstructs its exact source commit from that evidence; source-delta promotion also reconstructs the exact base, so a later `main` commit cannot join either plan scope. Manifest edits and status-ignore reconciler/template changes require full scope because managed `.gitignore` blocks are plan-wide. Explicit repo filters cannot broaden the canary phase; non-canaries are written only by a plan-bound `promote` run carrying green, review-clear Maint 71 evidence or, when only non-canary payloads change and no canary PR is open, stand-in evidence from the canaries' default-branch required checks. A successful candidate write wave dispatches the Maint 71 candidate selector; promotion dispatches the fleet campaign selector. Actual head changes restore the staging label and disable auto-merge without changing PR readiness, while exact base/tree no-ops preserve the current review lifecycle. Mutating jobs use one repository-scoped Workflows App token for stable-head verification, GitHub-verified commit creation, and post-publication verification, so an exhausted owner PAT cannot interrupt signed-delivery proof. They fail before publication if the API result is unsigned or its tree differs from the staged tree.
* Maint 68 can also check a one-receiver source delta without reserving the writer queue. Dispatch the default branch with `phase=preview`, `no_impact_preview=true`, `delivery_scope=source-delta`, and the exact `scope_base_sha`, `scope_head_sha`, and `expected_plan_id`. The initial allowlist is LMS. Independently check the retained preview with a second `phase=preview` run using `native_scope_run_id` and the same `expected_plan_id`. Receipt expiry, changed files or heads, and changed native Gate or candidate evidence require a fresh preview. A changed peer dependency requires the ordinary canary path.
* Health 68 follows the scheduled Maint 71 janitor by 45 minutes and also runs when that scheduled janitor pass completes; dispatched Maint 71 continuations end its run `skipped` at the job level, so no run concludes `success` without comparing (the Actions-cache debounce that did so was removed in round-2 A2). Health 68 and Maint 71 retain distinct concurrency groups because GitHub concurrency keeps only one pending run and is not a lossless cross-workflow queue for immutable campaign handoffs. By contrast, the mutating Maint 68 and Maint 71 workflows share `consumer-sync-stable-pr-writers-${{ github.repository }}` across their whole runs: that group serializes stable-PR writers and retains pending arrivals with `queue: max`. Persisted handoffs recover interrupted deliveries from their original inputs. The request-only `maint71-review-reassessment` repository-dispatch event is the one Maint 71 run outside that workflow-level group: it never patches a PR body or head (it reads the bound delivery and posts a thread reply), and in the shared group a queued request was silently replaced by the next Maint 82 dispatch, so it uses its own workflow-level dispatch group (`queue: max`) while sharing the `maint71-review-reassessment-${{ github.repository }}` job-level writer group (`queue: max`, `cancel-in-progress: false`) with `merge_sync_prs` so automatic and dispatched reassessment writes never overlap. Maint 71 completely paginates open PRs, bounds merged-history reads to the two known stable heads, and circuit-breaks the remaining repo loop as soon as primary token rotation is exhausted. Both lanes upload append-only, redacted `rate-limit-incident/v1` evidence after their final API call; primary exhaustion fails immediately, while secondary throttling keeps bounded backoff.
* **Maint 69 Sync Integration Repo** ([`maint-69-sync-integration-repo.yml`](../../.github/workflows/maint-69-sync-integration-repo.yml)) syncs integration-repo templates to Workflows-Integration-Tests repository (template push, daily schedule at 05:41 UTC, manual dispatch with dry-run support). Failed-sync alerts are transient and close after the next successful non-dry run. It regenerates the integration lock from the updated tool pins when the project has a `pyproject.toml`.
* **Maint 69 Sync Labels** ([`maint-69-sync-labels.yml`](../../.github/workflows/maint-69-sync-labels.yml)) syncs core functional labels from `.github/labels-core.yml` to receiving repositories. Runs daily, on main pushes that change core or belt-label configuration, and on manual dispatch with dry-run support.
* **Maint 71 Auto-Fix Integration Test Failures** ([`maint-71-auto-fix-integration.yml`](../../.github/workflows/maint-71-auto-fix-integration.yml)) checks the linked Integration-Tests run when an `Integration CI failed` issue opens or reopens. An owner-authored notifier comment beginning `Another failure detected:` checks the new run linked in that comment. For an operator retry, dispatch the workflow with the Integration-Tests run ID. Formatting changes are pushed only for a failed run when a write token is available.
* **Merge Sync PRs** ([`maint-71-merge-sync-prs.yml`](../../.github/workflows/maint-71-merge-sync-prs.yml)) is the sole sync-PR merge/close reconciler. `OWNER_PR_PAT` is mandatory and is the only credential for its cross-repository mutations, which fail closed without rotating to a narrower token. Allowlisted REST reads use a read-only Workflows App token first and fall back to `OWNER_PR_PAT`; review-thread reads prefer `SERVICE_BOT_PAT`. Stable deliveries use an exact-head staging/reviewing/sealed lifecycle and a capacity-aware policy: one reviewer response suffices after seven minutes; all-capacity-unavailable and zero-response cases degrade after bounded waits, but active review threads never do. It does not require all configured reviewers. A proof-bound resolution input can clear a named unresolved thread on the named exact head after verifying that its Workflows source fix is contained in the delivery, including an outdated thread that branch protection still counts as unresolved. Ordinary merge eligibility still requires zero active non-outdated threads. A separate request-only dispatch can ask the originating reviewer to reassess one plan- and exact-head-bound active thread on a dev-tool delivery or stable workflow-sync candidate/delivery without resolving the thread or entering reconciliation. Sealing triggers a fresh required Gate, and the shared staging hold blocks every other merger. The final exact-head query also requires a valid GitHub-generated signature; unsigned sync heads are never merged. Candidate mode uploads complete plan-bound evidence and automatically dispatches exact-plan promotion while candidate PRs remain open. The campaign selector prepares both stable lanes and creates an exact-head fleet authorization before any merge pass. Exact-tree `no-change-delivery` evidence is terminal while its recorded default-branch head is current. It also carries to a newer head when every commit in between touches no path the exact plan manages (`noChangeCarriesToHead`, paths from `scripts/consumer_sync/campaign_plan_managed_paths.py`). It does not trigger a redundant Gate on an unchanged consumer. Canary no-change evidence is still rechecked against live required contexts. Required contexts come from legacy branch protection or active repository/inherited organization rulesets (scheduled/manual/callable).
* **Maint 72 Fix PR Body Conflicts** ([`maint-72-fix-pr-body-conflicts.yml`](../../.github/workflows/maint-72-fix-pr-body-conflicts.yml)) previews tracked `pr_body.md` cleanup across registered consumers on the weekly schedule and by default on manual dispatch. Explicit manual apply repairs unprotected `main` directly. For protected `main`, the workflow opens a ready cleanup PR for the consumer repository's normal review, checks, and merge.
* **Maint 74 Ledger Base Sync** ([`maint-74-ledger-base-sync.yml`](../../.github/workflows/maint-74-ledger-base-sync.yml)) runs `scripts/ledger_migrate_base.py` to align `.agents` ledger base entries to the repository default branch on a weekly schedule or manual dispatch.
* **Maint 77 Model Registry Freshness** ([`maint-77-model-registry-freshness.yml`](../../.github/workflows/maint-77-model-registry-freshness.yml)) checks the canonical LLM registry for overdue or unproved decisions, invalid lifecycle/evidence references, and profile/slot drift. Scheduled and manual runs also perform credential-gated provider catalog discovery; catalog additions become review candidates and never auto-promote. Those runs record the observed catalogs into `catalog_baselines` through an auto-merging PR (the Maint 79 merge path), so each addition is reported once, and comment on the tracking issue only for additions or structural findings (scheduled weekly, manual dispatch, PR gate for registry/slot/policy/checker changes).
* **Maint 78 Verifier Model Cost and Quality** ([`maint-78-model-evaluation-pilot.yml`](../../.github/workflows/maint-78-model-evaluation-pilot.yml)) publishes a no-spend plan automatically. The historical cases cannot support a trustworthy screen: their outcomes reflect later disposition and their reconstructed prompts differ from production verifier inputs. The separate, balanced eight-case set of captured verifier inputs is adjudicated, so manual screen can run; the plan still blocks confirmation while that set's prompt coverage is incomplete. Comparison artifacts now include context and diff summary; manual `capture` mode can rebuild up to eight merged PR contexts across repos without model calls, marked retrospective because issue bodies may have changed. The separate screen cases never count toward the statistical Wilson sample. Manual `screen` mode uses Codex subscription auth on eight paired cases across the incumbent and up to three candidates. It requires zero observed false PASS and schema errors, at least 50% PASS recall, no verdict-class regression against the incumbent, and a modeled cost advantage (or fewer false PASS errors) before naming a finalist. Manual `confirm` then compares the incumbent and one finalist on the same cases via the API, with no SDK retries, at most 16 calls, and a $5 worst-case standard-rate reservation. A matching result supports a reversible provisional selection for human review and live monitoring. Automatic statistical approval was retired on 2026-10-30; the owner changes a selection after a corpus trial. No stage auto-changes the registry. A priced model absent from the pinned CLI catalog can use the explicit API-only confirmation exception after a valid screen.
* **Maint 79 Verifier Corpus Harvest** ([`maint-79-verifier-corpus-harvest.yml`](../../.github/workflows/maint-79-verifier-corpus-harvest.yml)) grows the frozen verifier evaluation corpus from realized PR outcomes (stable merge, revert, resolved follow-up). High-confidence cases auto-promote only after the PR head is unchanged for seven minutes, required checks report and pass (a required check not reported yet is waited for up to 40 minutes, then watched up to 20; `.github/scripts/wait_for_required_checks.sh`), and no active review threads remain; ambiguous cases land in an auto-expiring staging file. Its exact `verifier-corpus-harvest/auto` PR, bound to the Workflows repository and the controlled `automation` plus `model-selection` labels, skips post-merge issue-acceptance verification so the data job cannot verify itself or inherit the historical design issue mentioned in its body. It only narrows/expands the corpus; it cannot approve or migrate a model.
* **Maint 86 Model Promotion Prepare** ([`maint-86-model-promotion-prepare.yml`](../../.github/workflows/maint-86-model-promotion-prepare.yml)) prepares a verifier-model rollback when benchmark evidence shows the active selection breached its gates, writes it to the registry and opens it as a PR. Automatic promotion was retired on 2026-10-30, so `promote` mode prepares no change. The PR is **not** auto-merged — a human merges it to approve, so `human_approval_required` stays true. Dispatch-only.
* **Maint 80 LangSmith Metrics Dashboard** ([`maint-80-langsmith-metrics-dashboard.yml`](../../.github/workflows/maint-80-langsmith-metrics-dashboard.yml)) generates weekly LangSmith trace coverage dashboard - downloads verifier metrics artifacts, computes coverage, creates issue report (scheduled Monday 9AM UTC, manual dispatch). Its `Build fleet conformance report` step validates the downloaded fleet artifacts against `config/langsmith_fleet_registry.json` and reports missing/stale/invalid records (manual dispatch `enforce_conformance` fails on non-valid rows); this replaced maint-81.
* **Maint 82 Sync/Dependency Campaign** ([`maint-82-sync-dependency-campaign.yml`](../../.github/workflows/maint-82-sync-dependency-campaign.yml)) refreshes a GitHub-visible sync/dependency campaign issue, persists plan-bound Maint 71 continuation handoffs, and wakes due generated-delivery lanes with idempotency keys. A transient delivery continuation is serialized ahead of candidate work, but an actionable delivery blocker does not suppress a corrective candidate wave.
* **Maint 83 Bootstrap Consumer** ([`maint-83-bootstrap-consumer.yml`](../../.github/workflows/maint-83-bootstrap-consumer.yml)) applies the manual GitHub-settings bootstrap a freshly-registered consumer needs and runs a weekly read-only verification across every registered consumer (Mondays 06:17 UTC): `default_workflow_permissions=write`, `USE_CONSOLIDATED_WORKFLOWS` + `ALLOWED_KEEPALIVE_LOGINS` variables, the `stranske-automation-bot` push-collaborator invite, and the load-bearing `priority:high` / `priority:normal` / `priority:low` labels used by opener selection. The workflow calls `scripts/bootstrap_consumer_settings.py` and performs cross-repository settings and label writes only when its manual dispatch leaves dry-run mode.
* **Maint 84 Prune Agent Stubs** ([`maint-84-prune-agent-stubs.yml`](../../.github/workflows/maint-84-prune-agent-stubs.yml)) runs `scripts/prune_agent_stubs.py` each Monday at 08:00 UTC. When issues close, it opens or updates one reviewable PR from `maint/prune-closed-agent-stubs` to remove the corresponding `agents/<agent>-<N>.md` files. Manual dispatch defaults to preview. Apply mode runs on the default branch and uses `OWNER_PR_PAT` so the PR triggers the required checks.
* **Maint 85 Keepalive Durability Export** ([`maint-85-keepalive-durability-export.yml`](../../.github/workflows/maint-85-keepalive-durability-export.yml)) exports post-merge `agents:keepalive` PR durability labels into a Workflows-owned `langsmith-fleet.ndjson` artifact after the grace window, so downstream learners can distinguish durable merges from reverted or reopened work (scheduled Monday 08:30 UTC, before Maint 80 reads it at 09:00; manual dispatch).

Health 83 subdivides saturated Actions API totals before paging. The explicit
`2,500+` total requires a complete child union above that bound; an observed
numeric `2500` cap requires at least 2,500. Both retain parent-observed
identities and timestamps; other numeric totals reconcile exactly and malformed
totals remain unknown.

### Daily CI time budget (Health 85)

At 11:35 UTC daily (also manual dispatch), `python -m scripts.ci_time_budget`
reads the registered consumers from `scripts/list_registered_consumer_repos.py`
plus Workflows. For completed `pr-00-gate.yml` runs created in the trailing seven
days, it paginates jobs and measures each run's longest executed job in minutes.
The p50/p90 use linear interpolation over those per-run bottlenecks; short
setup/summary jobs do not dilute matrix-job durations. Cancelled and skipped
runs/jobs are excluded. `longest_job` names and links the longest observed job.
These are job execution durations, excluding queue time and inter-job overhead,
not total PR-to-merge or workflow wall-clock latency. Dense run windows are
subdivided before the Actions API's 1,000-result filtered-query ceiling.

The Workflows row also reports advisory `gate_wall_clock` minutes from original
workflow-run creation to completion of the top-level `summary` job in the latest
attempt. This includes setup and gaps between jobs; for reruns it includes the
wait from initial creation, with `matched_rerun_count` shown separately. It is
not a measurement of queue time alone or of time to merge. It uses the same
runs and cached jobs as the existing budget. Of the `eligible_count` runs with
a longest-job sample, `sample_count` have a unique, executed summary with valid
timing in the window; cancelled runs do not enter this denominator. The report
shows p50/p90 and the count and fraction strictly over ten minutes among matched
runs. If no run matches, the percentiles and fraction are null. This field does
not affect the resource share, recovery history, issue automation, Closer, or
merge eligibility, and it is not populated for consumer repositories.

`target=10` minutes, `distance=max(0, p50/target - 1)`. At or below target,
`share=0`. Above target, `share=min(0.5, BASE_SHARE *
2**(distance/DOUBLING_DISTANCE - 1))`, where `BASE_SHARE=0.05` and
`DOUBLING_DISTANCE=0.25` are defined once in `scripts/ci_time_budget.py`.
This follows #4046's listed curve: 5% at 25% over, 10% at 50%, 20% at 75%,
40% at 100%, capped at 50%. The issue's unshifted formula conflicts with those
examples; the exponent subtracts one to reproduce the listed values.

The published report is
[`docs/reports/ci-budget.json` on `ci-time-budget`](https://github.com/stranske/Workflows/blob/ci-time-budget/docs/reports/ci-budget.json),
and the same path is uploaded in the daily `ci-time-budget-<run_id>` artifact.
The dedicated branch avoids daily changes to production `main`. It stores each
repo's `p50`, `p90`, `target`, `longest_job`, `distance`, `share`, `drainable_in`,
dated `p50_series`, and issue/filing evidence. Consumers of the report must read
that branch (not `main`) and check `measured_at` and `status`. The coordinator's
local opener rule reserves `ceil(share * cap)` slots for `ci-budget` issues in
each over-target repo before other materializations; this workflow exposes the
field and does not change the opener. Under-target repos reserve zero slots.

Backfill: each run's executed jobs are stored once in the row's `run_summaries`, so
later invocations read only runs they have not seen. One invocation discovers windows
in least-recently-attempted order (deferring any repo whose previous listing itself
halted on budget or quota behind non-halting peers with an equal or older attempt),
then reads the least recently attempted repos first (fewest unread runs first within a
tie), four job lists at a time, until `BACKFILL_WALL_CLOCK_BUDGET_SECONDS`,
`BACKFILL_READ_LIMIT` or the API quota reserve stops it. Already-listed repos whose
eligible runs are all cached still measure from `run_summaries` without extra reads.
A fixed order let one large backlog take every read
while the repos after it stayed at zero samples (#6921).
`backfill` in each row gives `eligible_runs` and
`pending_runs` together: a measured row has zero pending, an unknown row states what
is still unread, and `null` means the window itself could not be listed. These
limits apply to one invocation only, and the next daily run continues from the stored
summaries. The JSON is published without indentation to keep it uploadable; read it
with the raw media type and `jq`.

When over target, one open issue labelled `ci-budget` and `priority:high` is
created if none exists. Existing checklists are preserved; measurements are
updated in daily comments. First detection is persisted before issue writes,
and `first_over_target_at`, `issue_filed_at`, `filing_latency_hours`, and
`filed_under_24h` make the campaign's under-24-hour filing criterion observable
in both JSON and the job summary. Failure to file is an error, not success.

The issue's acceptance criteria are the code slice only, checkable on the fix PR
itself: a change to the named job, its called workflow or the tests it runs;
`pr-00-gate.yml` passing on the PR head with the base branch's required check
names (`gh pr checks`); and the job's duration from the PR head's own Gate run
(`gh run view <run-id> --json jobs`) next to the linked over-target run. The
multi-day series is Health 85's observation, stated in a separate
`Observation (Health 85 owns it; not an acceptance criterion)` section with no
checkbox. The closer judges every acceptance criterion at merge, and no agent PR
can produce a seven-day series; before this split (owner decision 2026-11-28)
the closer closed the issue at merge and the job refiled it the next morning
(Workflows#4619 closed 2026-11-11 01:47, #4642 filed 11:49), or the closer filed
a duplicate `[backlog]` observation (Ready#703 to Ready#711).

Refile hold: when a repo is over target with no open `ci-budget` issue, the job
reads the newest closed `ci-budget` issue that was closed as completed
(`not_planned` and `duplicate` closes had no fix). If that close was the job's
own recovery close, nothing holds. That is read from GitHub, not from the report:
after its recovery PATCH succeeds, the job records the exact `closed_at` that
PATCH produced in the report row (`recovery_closes`) and in a comment
(`<!-- ci-time-budget:recovery-close closed_at=... -->`). Only a close with that
`closed_at` is a recovery close, and either record proves it, so a failed final
publish or a failed comment alone does not lose it. A fix close of a reopened
issue has a different `closed_at`, and a recovery comment whose PATCH failed has
no record, so both start a hold. If both records fail, the close is treated as a
fix close: the refile waits at most one window, and the run fails visibly. If the close is a fix close less than one series
window old, the job does not refile: the trailing p50 still holds pre-fix runs. The closer closes at merge, so `closed_at` is at or after the merge
and the hold ends at or after merge plus one window. The report row carries
`refile_hold` (`previous_issue`, `fix_closed_at`, `window_days`,
`remaining_days`, `clears_at`) and the log prints
`refile held: ci-budget #N closed <time> (fix merged); series window 7 d; hold
<remaining> d; clears_at=<time>`. After the window, a repo still over target is
refiled citing the previous issue, and the log prints
`hold 0 d (series window after #N ended); refiled #M`. `SERIES_WINDOW_DAYS` is
defined once in `scripts/ci_time_budget.py` and is the trailing measurement
window, the consecutive healthy days that close an issue, and the refile hold.

Latched-gate answers:

- **What decrements?** Falling trailing-seven-day p50 sets `share=0`; each
  consecutive healthy UTC date reduces `drainable_in` from seven to zero.
- **Runs while over target?** Yes, daily, with increasing resource share.
- **One window?** The same trailing-seven-day p50 drives both filing and
  recovery. Seven consecutive daily observations at or below target close the
  issue with a comment quoting all seven dated p50 values. Reruns on one date
  do not accelerate the drain; gaps, unknowns and renewed breaches reset it.
- **Drained print?** `share=0, issue closed` in the log after confirmed closure and
  `share=0`, `drainable_in=0`, empty `issue_numbers` in the report.
- **Refile hold: what clears it?** The same daily Health 85 run that measures
  the p50, once `clears_at` (fix close plus `SERIES_WINDOW_DAYS`) has passed.
  It clears while held, because holding forbids only filing, not measuring. The
  hold and the trailing window are one constant. Held, it prints the remaining
  days and `clears_at` together; cleared, it prints `hold 0 d ... refiled #M`,
  or nothing is held because `share=0`.

Missing/failed API evidence yields `status=unknown`, null metrics/share and no
issue mutations; it never counts toward recovery. Other repos still proceed,
the partial report is published, and the health job fails visibly. It does not
fail Gate or block merges. Runs prioritize least-recently-attempted repositories (breaking ties in favor of
`stranske/Workflows`) while rotating stalled repositories last so a 35-minute
backfill cutoff cannot starve the rest of the fleet. The PAT (`OWNER_PR_PAT`, otherwise `SERVICE_BOT_PAT`)
needs fleet Actions read and Issues write, plus Workflows Contents write for
the report branch. When `OWNER_PR_PAT` is rate-limited, checkpoint publication
falls back to `CHECKPOINT_GH_TOKEN` (`SERVICE_BOT_PAT` when distinct) and
otherwise uses a dedicated publish wait budget within the job's post-backfill
headroom. A missing credential fails explicitly; it does not fall back to the
source-only workflow token. Publication uses expected file SHAs and the
workflow serializes executions. A failed state read/write prevents unsafe
issue reconciliation; a later run resumes from the persisted measurements.

### CI signature guard fixtures

The Workflows Gate scripts job and main Selftest run
`test_signature_verify_action_matches_committed_fixture`. The test executes
the signature-verify action's verification command against the checked-in
jobs JSON and expected hash. It checks the static fixture pair. Health 44
still reads the same pair for its guard summary.

Run the focused check from the repository root with the project interpreter:

```sh
python -m pytest -q tests/workflows/github_scripts/test_health_summarize.py::test_signature_verify_action_matches_committed_fixture
```

See [Archived CI signature guard](../archive/ARCHIVE_WORKFLOWS.md#ci-signature-guard)
for the former standalone workflow and recovery instructions.

## Self-test Harness

Gate issue-consistency scans file headers from the net base-to-head diff, not
first-parent merge history. Integrating current main cannot make an unchanged
release changelog's historical issue references part of the repair's contract.
Commit-message checks retain their independent first-parent semantics; missing
base references retain the existing explicitly marked fallback behavior.

* **Selftest: Reusables** ([`selftest-reusable-ci.yml`](../../.github/workflows/selftest-reusable-ci.yml)) exercises the shared Python CI workflow with a consumer fixture. Matching PR paths select affected scenarios. Nightly and manual runs exercise the full matrix with inherited secrets. Choose a run summary, PR comment or dual-runtime check using the [dispatch options and scenario matrix](SELFTESTS.md#triggers).

* **Selftest CI** ([`selftest-ci.yml`](../../.github/workflows/selftest-ci.yml)) checks the repository on PRs to main, pushes to main and manual dispatch. Its jobs use the default workflow token. Gate owns the full PR suite, including the LangChain verdict, verifier and structured-output contracts. Main pushes and manual runs also call the canonical Python suite.
* **Keepalive E2E** ([`health-keepalive-e2e.yml`](../../.github/workflows/health-keepalive-e2e.yml)) path-filtered E2E test for the keepalive system. Runs only when keepalive-related files change. Supports two modes: orchestration-only (default) and real Codex ping (via `e2e:codex-ping` label).

### Verifier corpus provenance

The reusable verifier publishes `verifier-corpus-decision/v1` beside comparison
reports using the exact PR head and evaluated target captured in its context.
Maint 79 joins this bot-published evidence (run/attempt and report URL included)
to current merged-PR outcomes; missing identities and clean merges with NON_PASS
decisions cannot create PASS benchmark cases. Staging-only PRs do not change
approval metrics. See `docs/MODEL_SELECTION_POLICY.md` for the evidence contract.

* **Maint 88 Verifier Runtime Comparison** ([`maint-88-verifier-runtime-comparison.yml`](../../.github/workflows/maint-88-verifier-runtime-comparison.yml)) is a manual, finite #3904 experiment. It compares immutable baseline/candidate commits with one common dependency lock and four coverage-instrumented workers. It does not replace Gate or run on a schedule. It compares on Python 3.13 (baseline) and 3.14 with an explicit reviewed source pair; the #4462 continuation's original 3.12 receipts are retained as history under `docs/evidence/issue-3904/`; dispatch the validated workflow commit as requested, then retain its run identity. See [the measurement protocol](verifier-grammar-matrices.md#controlled-hosted-comparison).
* **Maint 89 Verifier Shadow Report** ([`maint-89-verifier-shadow-report.yml`](../../.github/workflows/maint-89-verifier-shadow-report.yml)) runs daily and on demand. The daily shadow is off (`enabled: false` in `config/verifier_shadow.json`, owner decision 2026-10-30), so the daily run only renews the 90-day ledger artifact and closes an open "Verifier shadow report" issue. Dispatch with `corpus=true` to trial candidate judges on the labelled corpus. When enabled, the daily run also collects shadow records, applies the pre-registered criteria and updates that issue. It never blocks anything and never promotes a model. See `docs/ops/VERIFIER_SHADOW.md`.
* **Maint 90 Sync Finding Assessment** ([`maint-90-sync-finding-assessment.yml`](../../.github/workflows/maint-90-sync-finding-assessment.yml)) runs twice an hour and on demand. It is the automatic producer for the Maint 71 finding-verification fallback (`finding_verification_fallback` in `config/consumer_sync_review_policy.json`). When a sync-PR finding's targeted reassessment has gone unanswered (silence or a listed stock receipt) for the policy window, it runs an independent `gpt-6.2-sol` medium-effort assessment (recorded under the `codex-6.1-sol-medium` profile label), then runs the named test with the fix (must pass) and with the fix reverted (must fail) in a job with no secrets. A PASS becomes a `maint71-finding-verification:v1` comment on the delivery's durable issue and a Maint 71 dispatch carrying the resolution proof; anything else is handed to the owner once per finding and head. Its summary prints `findings held N, drainable now M`. See `docs/ops/CONSUMER_REPO_MAINTENANCE.md`.

### Python runtime and suite ownership

Gate runs Python 3.13, 3.14 and 3.15 as concurrent jobs, with four pytest workers per
runtime and the same full discovery, `not quarantine and not slow and not requires_network` selection,
`requirements.lock`, and branch-coverage configuration, enforcing the full-suite
70% minimum formerly repeated by six optional-feature profiles. Non-doc workflow, shell,
and config PRs retain the Python assertions formerly duplicated in Selftest CI;
Gate therefore does not additionally require a Python-classified path.
Python 3.14 is the coverage-reference runtime (`COVERAGE_REFERENCE_RUNTIME` in `pr-00-gate.yml`). No version waits for another.

Selftest CI retains its `Python Tests` check. On PRs, Gate owns the full suite;
Selftest runs the nine slow compatibility cases excluded by Gate: three autofix
and six PyPI integration cases.
Those cases run on both versions with the common lock and four workers, with
required tool imports preventing missing autofix dependencies from silently skipping
those cases. PyPI tests retain their existing network/skip behavior.
On main pushes and Selftest manual dispatches, Selftest calls the canonical reusable
suite because Gate has no push trigger. A first-attempt main push that only updates
the root release manifest and changelog can reuse both runtimes' exact successful
coverage from its immediate predecessor. The versions and compare link must agree.
An interrupted or unverifiable predecessor requires both runtime jobs on the release
push. Malformed release metadata fails the normal Python Tests check. The existing
workflow concurrency and release publisher still govern their respective runs.
An ordinary main push that only
edits both operator guides in place runs the full suite and coverage on Python
3.14 and the guide-owning tests on 3.13. The required `Python Tests` check requires
both jobs for that push. JavaScript tests, package tests, lint, validation, and
security gates keep their existing ownership.

Coverage uses the same automatic-core policy on both versions. When measured at
7.17.4, coverage selected CTracer on 3.13 and SysMonitor on 3.14; the execution-context log records
the selected branch-capable core, version, CPU count/affinity, and worker request.
Hosted pytest startup must also confirm four actual workers and overlapping matrix
job times; local collection and isolated execution do not prove hosted overlap.

The package contract is Python >=3.13 (3.14 first, 3.13 backup; 3.12 is retired).
Ruff/Black syntax targets and the universal lock's compile baseline follow that floor.
Reusable calls with an explicit `python-version` still select only that runtime;
only omitted runtime inputs adopt the 3.13/3.14 default matrix. New Gate templates
select 3.13, 3.14 and 3.15 explicitly. Existing create-only consumer Gates retain their explicit
runtime policy until a separately reviewed consumer migration; do not overwrite
those callers as part of this first-party change. Historical comparison refs and
commands remain immutable.

Selftest: Reusables retains all six optional-feature/artifact profiles on a small
six-case consumer fixture, with the same default parallel Python pair, four workers,
common lock and a fixture-specific 70% guard. It no longer repeats the full repository
suite six times. See [the profile contract](SELFTESTS.md) for ownership and overrides.

### Python runtime and coverage policy

Workflows' own Gate passes `-n auto --dist load` through `pytest_args`.
It also splits the suite across two parallel reusable calls: `python-ci` ignores
the three verifier grammar suites (`tests/scripts/pr_verifier/test_pr_verifier_delivery_destinations.py`,
`test_pr_verifier_prompt_coverage.py`, `test_pr_verifier_body_overall_integration.py`)
and `python-ci-grammar` runs exactly those files on all three runtimes, with coverage off
and the `grammar-` artifact prefix so the summary's `gate-*` merge never sees them.
At the time of the split, they held about 35,600 cases and 38% of the suite's
worker time. The combined pytest step took 6.7–13.3 minutes (Workflows#3904).
When Gate selects the Python jobs, both must pass. `tests/workflows/test_ci_gate_budget.py`
checks that the ignore list and grammar call's files match, preserving full discovery. Coverage
percentages therefore exclude lines only those suites reach. In addition,
parity checks on large managed files (such as `scripts/langchain/pr_verifier.py`,
`.github/scripts/keepalive_loop.js`, and `.github/scripts/verification_event.js`)
assert content digests before byte equality so assertion failures cannot trigger
multi-minute difflib stalls during Gate runs (Workflows#4619).
The reusable appends `-n 4 --dist=loadgroup`, which remain effective; these
caller flags do not establish an auto/load speedup. The temporary #4258 timing
flags were removed after hosted measurement. Test-design changes retain the
70% coverage minimum and real prompt/floor assertions; see
[the matrix branch analysis](verifier-grammar-matrices.md#issue-4258-alias-products).
Consumer create-only Gate policy and action pins remain unchanged. Acceptance
still requires five successful PR Gate runs with the 3.14 job at most ten minutes.

Gate runs the same selected tests with four xdist workers on Python 3.13,
3.14 and 3.15. `coverage-python-version: '3.14'` instruments only 3.14; the others
run plain pytest. Branch coverage cannot use coverage.py's sysmon core on Python 3.13.
The reusable's optional coverage runtime selector defaults to all runtimes, so
existing callers retain coverage unless they opt in. Coverage thresholds remain
in force on the instrumented runtime. The ten-minute target requires hosted
run measurements; the CI time budget guard is maintained separately in #4050.

The reusable reads `CI_PYTHON_VERSION` from its checked-out shared
`.github/workflows/ci-python-versions.env` for the default lint, formatting,
typing and primary artifact runtime when it belongs to the selected matrix.
Explicit `primary-python-version` takes precedence; an explicit matrix without
the shared runtime uses its first member. Repository-owned autofix tool pins
continue to override the shared fallback pins.

### Verifier settlement failure trace

A manual `selftest-ci.yml` dispatch additionally runs the read-only
`verifier-settlement-smoke` job. Its intentionally missing upload is tolerated
only by that probe. The harness executes the authored production settlement
shell, metrics Python and terminal JavaScript for all verifier modes, then
retains seven JSON event-to-sink traces in `verifier-settlement-failure-trace`.
These are controlled failure-path evidence; they do not claim a provider or
post-merge production verification completed.

### Maint46 failure tracking

[Maint46](../../.github/workflows/maint-46-post-ci.yml) keeps summary recovery
separate from its independent Gate failure issue/snapshot job. Only the latter
job has `issues: write`; trusted current run/attempt/head validation precedes all
writes. Both failure and recovery retain the exact snapshot path. The existing
[Selftest CI](../../.github/workflows/selftest-ci.yml) dispatch-only tracker replay
job publishes synthetic issue/snapshot receipts without live issue mutations.
See the [tracker contract](../ci-failure-tracker.md).

### Typed gzip verification evidence

The existing verifier collector can retain added regular Git evidence assets
under `docs/verification/` ending in `.log.gz`, `.txt.gz` or `.xml.gz`. It resolves
the path from the target repository's immutable merged tree, validates the Git
blob identity, and retains compressed originals and decoded UTF-8 sidecars in
`verifier-evidence/`. The real Git patch is unchanged. A labelled derived view
is included in the same prompt coverage, chunking and native capacity admission
as other evidence; capture does not establish acceptance PASS.

Each asset binds repository, merged revision, exact Unicode path, Git blob SHA,
compressed and decoded SHA256, byte counts, codec and original binary patch
span. The single-member gzip decoder validates CRC and EOF and rejects trailing
or concatenated members, invalid UTF-8, NUL and symlinks. Per asset limits are
4 MiB compressed and 4 MiB decoded; aggregate limits are 32 MiB and 64 MiB, with
at most 80 captured assets. If the inventory exceeds that bound, every asset
remains explicitly unavailable with a count-limit cause; the collector does not
abort the surrounding context or silently discard paths. These are transport
bounds, not inferred proof requirements.
Failures remain explicit per asset. Other binary code remains unavailable;
modified, renamed and deleted assets are unsupported until both required Git
sides can be bound. Identical content at different paths retains distinct path
identities.

The existing `verification_material` input additionally accepts
`{"kind":"git_blob","path":"docs/verification/example.log.gz"}` to name required
proof. It accepts no caller repository, revision or hash override.
Only explicitly selected required content participates in verification-event
material identity; optional retrieval progress does not create a new event.
Otherwise necessity is unknown: a recognized filename alone does not establish that proof
is optional or mandatory. The original requirements remain in every review.
Verbose logs do not create new acceptance criteria. Raw and decoded assets are
retained for evaluate and compare executions without changing the result or
publication lifecycle.
