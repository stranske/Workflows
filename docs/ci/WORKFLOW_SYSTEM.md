# Workflow System Overview

Use the [dependency map](#topology-at-a-glance) to trace what wakes a workflow,
which evidence it reads, and who owns the next action. The
[workflow catalog](WORKFLOWS.md) lists active YAML entry points, and the
[workflow outputs reference](WORKFLOW_OUTPUTS.md) lists values reusable jobs
expose to their callers.

> 📌 **Where this document fits.** The [workflow catalog](WORKFLOWS.md) and
> [`docs/CONTRIBUTING.md`](../CONTRIBUTING.md) pair with this page as the
> canonical map of what runs where. Keep this guide side by side with
> [AGENTS_POLICY.md](../AGENTS_POLICY.md) whenever you are evaluating workflow
> edits—the policy spells out the guardrails, while this page traces the
> topology those guardrails protect. Both documents now call out the universal
> ruleset context **`summary`** (Gate's aggregate job), the duplicate **`Gate / gate`**
> commit status the summary job still posts, and—separately—**Health 45 Agents Guard /
> guard** on eligible events. A missing status or skipped job gives no Guard verdict.
> The guides link back to the enforcement workflow
> [`health-44-gate-branch-protection.yml`](../../.github/workflows/health-44-gate-branch-protection.yml)
> so you can verify branch protection without guessing.

> 🧾 **One-minute orientation.**
> - Start at [Topology at a glance](#topology-at-a-glance) for workflow
>   dependencies and ownership.
> - Use the [Bucket quick reference](#bucket-quick-reference) or
>   [Workflow summary table](#workflow-summary-table) when you need the
>   trigger/purpose/required matrix for a review or incident response.
> - Keep [How to change a workflow safely](#how-to-change-a-workflow-safely)
>   open next to [AGENTS_POLICY.md](../AGENTS_POLICY.md) before editing any
>   workflow so you never bypass the guardrails.

> 🧭 **Use this map to stay oriented.**
> - Start with the [quick orientation](#quick-orientation-for-new-contributors)
>   checklist when you are new or returning so you know which buckets will
>   react to your work.
> - Reference the [workflow summary table](#workflow-summary-table) for
>   triggers, required signals, and log links before you brief a reviewer or
>   rerun a check manually.
> - Follow [How to change a workflow safely](#how-to-change-a-workflow-safely)
>   alongside [AGENTS_POLICY.md](../AGENTS_POLICY.md) whenever you update
>   `.github/workflows/` so you never bypass the guardrails.
> - Keep the [How to verify required checks](#how-to-verify-required-checks)
>   routine handy—it mirrors the policy view and points straight to the
>   Health 44 snapshots that list the enforced contexts.

### Contents

- [Quick orientation for new contributors](#quick-orientation-for-new-contributors)
- [Onboarding checklist (save for future you)](#onboarding-checklist-save-for-future-you)
- [Scenario cheat sheet](#scenario-cheat-sheet)
- [Bucket quick reference](#bucket-quick-reference)
- [Bucket guardrails at a glance](#bucket-guardrails-at-a-glance)
- [Observability surfaces by bucket](#observability-surfaces-by-bucket)
- [Topology at a glance](#topology-at-a-glance)
- [Buckets and canonical workflows](#buckets-and-canonical-workflows)
- [Lifecycle example: from pull request to follow-up automation](#lifecycle-example-from-pull-request-to-follow-up-automation)
- [Workflow summary table](#workflow-summary-table)
- [Policy](#policy)
- [Final topology (keep vs retire)](#final-topology-keep-vs-retire)
- [How to change a workflow safely](#how-to-change-a-workflow-safely)
- [Verification checklist](#verification-checklist)
- [Branch protection playbook](#branch-protection-playbook)

### How the buckets interact in practice

A PR can start Gate and protected-file evaluation independently. Gate calls
applicable CI and publishes the aggregate check before merge. Its completion
wakes keepalive, repair, and recovery listeners. After merge, the verifier reads
push CI for the merge commit. The [dependency map](#topology-at-a-glance) traces
these paths and the independent delivery and health workflows.

### Quick orientation for new contributors

When you first land on the project:

1. **Skim the [Topology at a glance](#topology-at-a-glance) table and the bucket
   summaries below** to understand which workflows will react to your pull
   request or scheduled automation.
2. **Use the [workflow catalog](WORKFLOWS.md)** to find an active workflow and its definition.
   Use the [workflow summary table](#workflow-summary-table) and
   [observability surfaces](#observability-surfaces-by-bucket) to find the run
   or artifact bundle you need for a status update. If you
   need to know which rules you must follow before editing a YAML file, jump
   straight to [Bucket guardrails at a glance](#bucket-guardrails-at-a-glance)
   for the enforcement summary, then finish the deep dive in
   [How to change a workflow safely](#how-to-change-a-workflow-safely).
3. **Review [How to change a workflow safely](#how-to-change-a-workflow-safely)**
   before editing any YAML. It enumerates the guardrails, labels, and approval
   steps you must follow.
4. **Cross-reference the [Workflow Catalog](WORKFLOWS.md)** for deeper YAML
   specifics (inputs, permissions, job layout) once you know which surface you
   are touching.

### Onboarding checklist (save for future you)

Run through this sequence when you are new to the automation surface or when you
return after a break:

1. **Bookmark the [Agents Workflow Protection Policy](../AGENTS_POLICY.md)** so
   you can confirm label and review requirements before touching protected
   workflows. The checklist below assumes you have read that policy once.
2. **Open the latest [Gate run](https://github.com/stranske/Workflows/actions/workflows/pr-00-gate.yml)** and skim the
   Summary tab. It shows which reusable jobs fire for typical PRs and highlights
   the docs-only path so you know what to expect for lightweight changes.
3. **Review the most recent [Gate run](https://github.com/stranske/Workflows/actions/workflows/pr-00-gate.yml)**
   and inspect its aggregate job, artifacts, and PR comment when available.
   Use the exact PR head and run attempt to identify the applicable result.
4. **Practice finding the agents guardrails** by visiting the
  [Health 45 Agents Guard history](https://github.com/stranske/Workflows/actions/workflows/agents-guard.yml)
   and reading a recent run summary. It confirms how the label and review gates
   manifest in CI when protected files change.
5. **Walk through a dry-run change**: open this document, the Workflow Catalog,
   and the policy side by side. Trace how you would update a workflow safely and
   which checks would block an unsafe edit. Doing this once keeps the guardrails
   fresh when you work on the real issue queue.

### Scenario cheat sheet

Use these scenarios to find the right entry point for a common task.

- **Opening or updating a feature PR?** Expect the [PR checks bucket](#pr-checks-gate--autofix)
  (Gate + optional Autofix) to run automatically and to fan out into the
  reusable CI topology.
- **Gate is red on your PR?** Expand the Gate summary comment to spot the
  failing lane, then open the linked workflow run. The reusable jobs expose a
  dedicated "Reusable CI" job section; download the attached artifact when
  Gate mentions one so you can compare the logs locally before re-running the
  check.
- **Investigating a nightly or weekend regression?** Start with the
  [Maintenance & repo health](#maintenance--repo-health) workflows—they collect
  the scheduled hygiene runs and post-merge follow-ups.

### Spotlight: the six guardrails everyone touches

These six workflows are the ones every contributor encounters first. Keep the
summary below handy when you need to brief a reviewer, triage a failing run, or
explain why a particular status appears in the Checks tab.

| Workflow | Primary triggers | Merge impact | Status context / where to look | Quick rerun path |
| --- | --- | --- | --- | --- |
| **Gate** (`pr-00-gate.yml`) | Every pull request (`pull_request`), manual dispatch (`workflow_dispatch`) | ✅ Required status | Ruleset requires **`summary`** per `.github/config/required-contexts.json`; **`Gate / gate`** is the duplicate commit status the summary job still posts | Checks tab → **Gate** → **Re-run jobs** (failed or all) |
| **Gate summary job** (`pr-00-gate.yml`, job `summary`) | Runs automatically after the Gate jobs finish | ✅ Required status | **`summary`** in PR checks, plus a timeline comment and coverage/status artifacts | Re-run the Gate workflow (the summary job runs automatically) |
| **Health 40 Sweep** (`health-40-sweep.yml`) | Monday 05:05 UTC and daily 06:25 UTC schedules, manual dispatch | ❌ Informational hygiene | Actionlint on the weekly run or manual dispatch. Liveness and [stale issue claim cleanup](#stale-issue-claim-cleanup) on both schedules and manual dispatch. | Actions tab → workflow → **Run workflow** |
| **Health 42 Actionlint** (`health-42-actionlint.yml`) | Manual dispatch (or via `workflow_call` from the sweep) | ❌ Informational linting | Check annotations in the associated workflow run | Actions tab → workflow → **Run workflow** (set the `HEALTH42_REPORTER` repository variable first to change the reporter) |
| **Health 44 Gate Branch Protection** (`health-44-gate-branch-protection.yml`) | Pull requests to `main`, reusable calls, and dispatches including from Health 40 Repo Selfcheck | Ruleset audit and enforcement | [Health 44 run history](https://github.com/stranske/Workflows/actions/workflows/health-44-gate-branch-protection.yml) and the run's protection snapshots | Actions tab → workflow → **Run workflow** |
| **Health 45 Agents Guard** (`agents-guard.yml`) | PR lifecycle and label events. The eligibility step reads the routing labels from the registry. | Policy check for eligible PRs | Commit status **`Health 45 Agents Guard / guard`** | Check the event, exact head and protected-file evaluation in the Guard job. For a zero-job label event, inspect the run annotation. |
> ℹ️ **Merge-gating recap.**
> - Gate's **`summary`** job blocks every pull request by default. Gate also
>   publishes the duplicate **`Gate / gate`** commit status.
> - Eligible PRs publish **`Health 45 Agents Guard / guard`** for the agent-surface policy.
> - The Gate summary comment appears in the PR timeline. Repo Health, Actionlint,
>   and Agents automation workflows report under the Actions tab.
> - Cross-reference the [Agents Workflow Protection
>   Policy](../AGENTS_POLICY.md#required-checks-and-status-contexts) for the
>   enforcement rationale behind the required checks.

#### Gate (`pr-00-gate.yml`)

- **When it runs.** PR open, synchronize, reopen, and ready-for-review events,
  plus manual dispatch.
- **What it enforces.** Detects docs-only diffs, orchestrates Python
  3.13/3.14/3.15 CI and the Docker smoke test, publishes coverage bundles, and produces the
  required **`summary`** check.
- **Merge impact.** Required on every PR; branch protection blocks merges until
  the `summary` job is green (docs-only fast-pass still reports success).

#### Gate summary job (`pr-00-gate.yml`, job `summary`)

- **When it runs.** Executes after the detect/python/docker jobs complete in the
  Gate workflow. It always runs (`if: ${{ always() }}`) so even failing Gate runs
  produce diagnostics and a status update.
- **What it does.** Aggregates the Gate jobs, uploads available coverage and
  diagnostics, updates the PR summary comment where permitted, and can label an
  eligible cosmetic failure for Autofix. Maint 46 owns the independent
  failure-tracker path.
- **Merge impact.** The ruleset requires the `summary` job. The job also
  publishes the duplicate `Gate / gate` commit status and the CI summary comment.

#### Health 40 Sweep (`health-40-sweep.yml`)

- **When it runs.** Monday 05:05 UTC, daily 06:25 UTC, and manual dispatch.
  Maint 52 Validate Workflows handles Actionlint on pull requests and pushes.
- **What it does.** The weekly run and manual dispatch call Health 42 for
  Actionlint. Both schedules and manual dispatch check for zero-job approval
  holds and run [stale issue claim cleanup](#stale-issue-claim-cleanup).
  Health 40 Repo Selfcheck reads branch protection every
  Monday and dispatches Health 44 (the only writer) when it finds drift.
- **Merge impact.** Informational; it adds no required contexts.

#### Health 42 Actionlint (`health-42-actionlint.yml`)

- **When it runs.** Manual dispatch or via `workflow_call` when the sweep needs
  the Actionlint leg.
- **What it does.** Runs Actionlint with the repository allowlist and sends its
  diagnostics to Reviewdog. Fork PRs use runner annotations in place of inline
  review comments. The job fails on an Actionlint error or a reporter error.
  If both fail, the job preserves the Actionlint exit code.
  Health 42 and Maint 52 use Actionlint 1.7.3, pinned once in
  `.github/config/workflow-linters.env`. Its [versioned manual](https://github.com/rhysd/actionlint/tree/4e683ab8014a63fafa117492a0c6053758e6d593/docs) covers checks, configuration and installation.
- **Merge impact.** Informational; use the annotations to fix workflow schema
  errors before Gate runs.

#### Health 45 Agents Guard (`agents-guard.yml`)

- **When it runs.** Every pull request (`pull_request`) plus label changes via
  `pull_request_target` (`labeled`, `unlabeled`) when the PR carries a trusted
  registry routing label from `.github/agents/registry.yml`. Protected-file
  authorization labels such as `agents:allow-change` do not start
  protected-file evaluation unless a trusted routing label is also present.
- **What it enforces.** Evaluates authorization and prohibited deletions or
  renames on eligible protected-file changes. The guard accepts Code Owner
  authorship or approval. For changes limited to `uses: owner/action@ref`,
  it accepts `agents:allow-change` from Dependabot, Renovate, or repository
  owner/member/collaborator authors. The
  [policy](../AGENTS_POLICY.md#protection-layers) defines each authorization path.
- **Fork status publication.** The trusted publisher writes fork PR-head statuses. `agents-guard-fork-status.yml` is a trusted default-branch `workflow_run` publisher that validates the exact run, current fork head, latest attempt, and completed `guard` job before publishing `Health 45 Agents Guard / guard`; it never checks out PR code.
- **Same-head routing changes.** On Workflows, the ordinary Keepalive PR event wakes the trusted default-branch Guard. Its writer repeats the read-only policy evaluation before publishing. [Source publication](https://github.com/stranske/Workflows/actions/runs/47160600933/job/144468606530)
- **Consumer routing changes.** Every receiver, including LMS, gets the same Health 45 Guard. It runs on `pull_request_target` when a label is added or removed, so a label change on an unchanged head starts a run. The run evaluates protected files only when [event eligibility](../../.github/actions/agent-event-eligibility/eligibility.js) finds a trusted registry routing label still on the PR. [Receiver delivery and verification](../ops/CONSUMER_REPO_MAINTENANCE.md#what-gets-synced)
  - **Last routing label removed.** The evaluation is skipped, but the [Guard's status step](../../templates/consumer-repo/.github/workflows/agents-guard.yml) still runs. It replaces this PR's earlier success on that head with a failure, because the success was recorded under the old labels. The run itself can still finish green. Push a commit or add a routing label to clear the failure.
  - **Other existing statuses.** A missing status stays missing. A failed status stays failed, unless it asked for a fresh evaluation and no protected file changed. If the PR's policy labels change again while the run is in progress, the status step checks the files itself and publishes that result.
- **Merge impact.** The effective main ruleset requires the Gate `summary`.
  Health 45 applies its protected-file policy on eligible events. Inspect the
  exact head and selected job to distinguish a pass, a failure, and a skip.
  Missing trusted evidence can also fail evaluation. [Agents Workflow
  Protection Policy](../AGENTS_POLICY.md#how-to-verify-required-checks)

A public repository’s Actions event policy can prevent the Guard label listener or
the PR 46 dependency repair contract from starting. Inspect the original run’s
**Annotations** before requesting a rerun. On a label change, check that the
policy evaluation actually ran on that head. A successful Guard run from before
the label change cannot confirm that evaluation. For an eligible dependency PR,
look for the contract job on its current head. [Startup failure diagnostic](../INTEGRATION_GUIDE.md#startup-failure-no-error-message)

### How to re-run only these workflows

- **Gate.** From the PR Checks tab choose **Gate → Re-run jobs → Re-run failed
  jobs** (or **Re-run all jobs**). CLI alternative: `gh run rerun <gate-run-id>`.
- **Gate summary job.** Re-run the Gate workflow and let the summary job
  complete. It inherits the original artifacts and cannot be dispatched
  independently; a successful rerun posts a fresh timeline summary with updated
  coverage links after Gate turns green. CLI alternative: `gh run rerun
  <gate-run-id>`.
- **Health 42 Actionlint.** Actions tab → **Health 42 Actionlint → Run
  workflow** (set `REPORTER` inputs via repository variables). CLI:
  `gh workflow run health-42-actionlint.yml`.
- **Agent PR promotion.** Inspect the exact-head decision in the [shared closer](../ops/LOCAL_LANES.md#lanes-overview) run.
- **Health 45 Agents Guard.** From the PR Checks tab, expand **Health 45 Agents Guard** and choose
  **Re-run** after updating labels or reviews. On `pull_request_target`
  `labeled`/`unlabeled` events, the guard re-evaluates protected-file changes
  only when the PR carries a trusted registry routing label (including when
  protected-file authorization labels such as `agents:allow-change` are toggled
  on a routing-labelled PR). CLI alternative: `gh run rerun <agents-guard-run-id>` once the
  rerun appears under **Actions → Health 45 Agents Guard**.
- **Gate summary flagged drift?** Follow the summary comment back to the
  workflow run, review the uploaded artifact bundle, and check the linked
  follow-up issue before you retry. The summary verdict reflects the applicable
  Gate jobs for that PR head.
- **Working on labelled agent issues or Codex escalations?** Review the
  [Issue / agents automation](#issue--agents-automation) guardrails so you know
  which workflows dispatch work and which checks must stay green.
- **Editing YAML under `.github/workflows/`?** Read [How to change a workflow
  safely](#how-to-change-a-workflow-safely) before committing; it lists the
  approvals, labels, and verification steps Gate will enforce.
- **Need to run lint, type checking, or container tests by hand?** Use the
  [Error checking, linting, and testing topology](#error-checking-linting-and-testing-topology)
  section to find the reusable entry points and confirm which callers already
  exercise the matrix.
- **Working on JS/TS packages?** Reuse `.github/workflows/reusable-11-ci-node.yml` for lint/format/typecheck/test coverage, including multi-version Node matrices.

### Lifecycle example: from pull request to follow-up automation

1. Opening or updating a PR starts Gate for the new head. The applicable CI
   jobs finish and the Gate summary job publishes the aggregate check. Review
   the [Gate job map](WORKFLOWS.md#gate-job-map) for docs-only handling and the
   results expected on code changes.
2. Eligible completion listeners can begin formatting repair or agent work.
   A push to the PR branch can start Gate again, giving the next run a new
   head and its own evidence.
3. After guarded merge, the closer can request verification on the merged
   PR. The verifier selects push CI for the merge SHA, publishes its result,
   and gives the closer evidence for issue disposition.

### Bucket quick reference

Use this cheat sheet when you need the quickest possible answer about “what
fires where” without diving into the full tables:

- **PR checks.** Open the [Gate job map](WORKFLOWS.md#gate-job-map) for required CI and the [Autofix routes](WORKFLOWS.md#autofix-routes) for repair logs and formatting artifacts.
- **Maintenance & repo health**
  - **Primary workflows.** Gate summary job inside `pr-00-gate.yml`,
    `maint-46-post-ci.yml`, `maint-coverage-guard.yml`,
    `maint-45-cosmetic-repair.yml`,
    and the health guardrails (`health-40`, `health-42`, `health-44`, and `agents-guard` as Health 45; `health-43-ci-signature-guard.yml` archived).
  - **Triggers.** Gate aggregates within its own run. Maint 46 listens for
    Gate completion, while health workflows use their respective schedules,
    PR events, and manual dispatches.
  - **Purpose.** Keep the default branch stable after merges, surface drift,
    and enforce branch-protection expectations without waiting for the next PR.
  - **Where to inspect logs.** Gate summary job: [Gate workflow history](https://github.com/stranske/Workflows/actions/workflows/pr-00-gate.yml).
    Maint 46: [workflow history](https://github.com/stranske/Workflows/actions/workflows/maint-46-post-ci.yml).
    Maint 45: [workflow history](https://github.com/stranske/Workflows/actions/workflows/maint-45-cosmetic-repair.yml).
    Health guardrails: the [Health 40–45 dashboards](https://github.com/stranske/Workflows/actions?query=workflow%3AHealth+40+repo+OR+workflow%3AHealth+42+Actionlint+OR+workflow%3AHealth+44+Gate+Branch+Protection+OR+workflow%3AHealth+45+Agents+Guard) (Health 43 retired; signature-verify fixture validation moved into `pr-00-gate.yml` and `selftest-ci.yml` after `health-43-ci-signature-guard.yml` was archived).
- **Issue / agents automation**
  - **Primary workflows.** `agents-keepalive-loop.yml`, `agents-keepalive-sweep.yml`,
    the [shared opener and closer](../ops/LOCAL_LANES.md#lanes-overview),
    the shared intake (`agents-63-issue-intake.yml`), `agents-pr-meta-v4.yml`, and
    `agents-guard.yml`. Agents 64 provides a separate callable or manual assignment audit.
  - **Triggers.** Gate `workflow_run` and hourly sweep schedules for keepalive;
    shared lane runs, labelled issues, and protected pull request edits.
  - **Purpose.** Convert tracked issues into automation tasks while preserving
    the immutable agents surface behind Code Owners, labels, and guard checks.
  - **Where to inspect logs.** Keepalive:
    [workflow history](https://github.com/stranske/Workflows/actions/workflows/agents-keepalive-loop.yml).
    See the [shared lane procedure](../ops/LOCAL_LANES.md#lanes-overview) for agent PR promotion.
  - **Keepalive sweeps.** The [sweep eligibility and dispatch row](#issue-intake-pr-events-and-keepalive)
    lists the routing labels and the destination for each repository.
  - **Agents 63 intake.** [workflow history](https://github.com/stranske/Workflows/actions/workflows/agents-63-issue-intake.yml).
  - **Health 45 Agents Guard.** [workflow history](https://github.com/stranske/Workflows/actions/workflows/agents-guard.yml).
- **Error checking, linting, and testing topology**
  - **Primary workflows.** `reusable-10-ci-python.yml`, `reusable-11-ci-node.yml`, `reusable-12-ci-docker.yml`, `reusable-13-cross-repo-smoke.yml`,
    `reusable-18-autofix.yml`, `reusable-19-dependency-repair-contract.yml`, `reusable-20-pr-meta.yml`, `reusable-agents-issue-bridge.yml`, `reusable-agents-pr-health.yml`, `reusable-agents-verifier.yml`, `reusable-backplane-conformance.yml`, `reusable-bot-comment-handler.yml`, `reusable-claude-run.yml`, `reusable-codex-run.yml`, `reusable-model-profile-trial.yml`, `reusable-cursor-run.yml`, `reusable-gemini-run.yml`, `reusable-muse-run.yml`, `reusable-pr-context.yml`, and `selftest-reusable-ci.yml`.
  - **Triggers.** Invoked via `workflow_call` by Gate, Autofix and other CI callers, including manual reruns. The [self-test catalog](WORKFLOWS.md#self-test-harness) covers the reusable CI harness.
  - **Purpose.** Provide a consistent lint/type/test/container matrix so every
    caller sees identical results.
  - **Codex entry point.** `reusable-codex-run.yml` centralizes prompt-file execution,
    default sandbox settings, and post-run commit/push handling so keepalive and autofix
    callers share the same behavior. The verifier runs its own pinned Codex CLI in
    `reusable-agents-verifier.yml`.
  - **Claude entry point.** `reusable-claude-run.yml` provides the same prompt-file entry surface for Claude CLI runs so callers can reuse consistent preflight, output capture, and artifact handling.
  - **Cursor entry point.** `reusable-cursor-run.yml` provides the same prompt-file entry surface for `cursor-agent` CLI runs (API-key auth via `CURSOR_API_KEY`), reusing the shared preflight, output capture, commit/push, and artifact handling.
  - **Muse entry point.** `reusable-muse-run.yml` provides the same prompt-file entry surface for `muse exec` runs (auth via `META_API_KEY`, the console key from the Muse Code subscription login), keeping the Muse sandbox on and failing closed when bubblewrap cannot start.
  - **Gemini entry point.** `reusable-gemini-run.yml` provides the same prompt-file entry surface for Google Antigravity CLI (`agy`) runs (subscription sign-in file restored from `GEMINI_OAUTH_CREDS`; never an API key), reusing the shared preflight, output capture, commit/push, and artifact handling.
  - **Where to inspect logs.** Reusable Python CI:
    [workflow history](https://github.com/stranske/Workflows/actions/workflows/reusable-10-ci-python.yml).
    Docker CI:
    [workflow history](https://github.com/stranske/Workflows/actions/workflows/reusable-12-ci-docker.yml).
    Self-test workflow:
    [workflow history](https://github.com/stranske/Workflows/actions/workflows/selftest-reusable-ci.yml).

### Bucket guardrails at a glance

Use this table when you need a snapshot of the non-negotiable rules that govern
each automation surface. Every line links back to the policy or workflow that
enforces the guardrail so you know where to confirm compliance:

| Bucket | Guardrails you must respect | Where it is enforced |
| --- | --- | --- |
| PR checks | Gate is required on every PR; docs-only detection happens inside Gate; Autofix runs on eligible lint failures or an autofix label; label requests cancel duplicates per PR. | Gate workflow protection + [branch protection](#branch-protection-playbook) keep the check mandatory. |
| Maintenance & repo health | Gate summary runs on success and failure. Health 40 Repo Selfcheck reads branch protection, and Health 44 owns enforcement. Maint 45 is manual. | Gate job results, Health 40 and 44 run history, and Maint 45 run permissions. |
| Issue / agents automation | The shared opener owns admission and starts. Keepalive applies its own eligibility and pause controls to open PRs. Health 45 evaluates protected-file authorization on eligible PRs. | [Lane operations](../ops/LOCAL_LANES.md#lanes-overview), [keepalive contract](../keepalive/GoalsAndPlumbing.md), and [Agents Workflow Protection Policy](../AGENTS_POLICY.md#protection-layers). |
| Error checking, linting, and testing topology | Callers invoke the shared reusable workflows (`./.github/workflows/reusable-*.yml` in-repo, `@main` in consumer templates, or an exact commit SHA where required such as `reusable-model-profile-trial.yml`) rather than forking or bypassing them; `selftest-reusable-ci.yml` exercises a consumer fixture on Python 3.13/3.14 on PR path filters, nightly schedule, and manual dispatch. | `maint-52-validate-workflows.yml` / Health 42 Actionlint, `health-73-template-completeness.yml` / `health-74-template-drift.yml`, Gate’s workflow contract tests (`test_reusable_ci_no_hardcoded_ref_main.py`, `test_python_matrix_contract.py`, `test_model_profile_trial_workflows.py`), and the reusable workflow permissions blocks. (The `signature-verify` fixture test in Gate and Selftest CI verifies only failure-signature hash stability against `.github/signature-fixtures/`, not reusable workflow references.) |

### Observability surfaces by bucket

Think of these run histories, dashboards, and artifacts as the canonical places
to verify that automation worked—or to capture a permalink for post-mortems and
status updates:

- **PR checks**
  - *Gate summary comment.* Appears automatically on every pull request and is
    the first line of evidence when a contributor wants to share status.
  - *Gate workflow run.* The Checks tab links to
    [pr-00-gate.yml history](https://github.com/stranske/Workflows/actions/workflows/pr-00-gate.yml),
    which exposes reusable job logs and uploaded artifacts for failing runs.
  - *Autofix artifacts.* When the `autofix:clean` label is applied, the workflow
    uploads the formatted patch or commit diff for reviewers to inspect before
    merging.
- **Maintenance & repo health**
  - *Maint 46 recovery and failure tracker.* Inspect the summary recovery job
    and the separate failure snapshot for the monitored Gate run and attempt.
  - *Health dashboards.* Health 40 reports sweep and selfcheck results.
    Health 42 and 44 show lint and ruleset evidence for their respective runs.
- **Issue / agents automation**
  - *Keepalive loop timeline.* [agents-keepalive-loop.yml history](https://github.com/stranske/Workflows/actions/workflows/agents-keepalive-loop.yml)
    shows worker dispatch rounds and run-cap decisions per PR.
  - *Agent promotion.* Check the [shared closer](../ops/LOCAL_LANES.md#lanes-overview) decision for the exact PR head.
  - *Health 45 Agents Guard status.* Inspect
    [agents-guard.yml](https://github.com/stranske/Workflows/actions/workflows/agents-guard.yml)
    whenever a protected YAML edit lands; it should be green before merge.
  - *Agents 63 bridge logs.* These runs attach trace logs showing which issues
    were synced or bootstrapped, invaluable when debugging missed escalations.
- **Error checking, linting, and testing topology**
  - *Reusable job logs.* Because the reusable workflows emit job-level logs for
    each caller, you can open the workflow run from Gate or Gate summary job and expand
    the “Reusable CI” job to see the full lint/test output.
    - *Self-test runner nightly summary.* The scheduled run appends the
      verification table to the job summary so regressions surface without
      paging maintainers.
    - *Self-test runner history artifact.* Manual dispatch uploads the combined
      test report so local reproductions can be compared against CI output.

## Topology at a glance

A **call** is a job-level `uses` reference to a reusable workflow. The
calling run owns job results, declared outputs, and artifacts. A **listener**
selects the upstream YAML's `name:` in `on.workflow_run.workflows` and runs
separately with the upstream run ID and attempt in its event. The displayed
`run-name:` can carry evidence correlation, such as the Gate run and attempt
encoded in `keepalive-gate/v1`. A **dispatch**
explicitly queues a separate run with inputs or a repository event. A **state
handoff** relies on a later reader finding evidence in GitHub or in a lane
ledger. A label change can also emit a native event when the receiving workflow
subscribes to it.

Workflows-owned paths below are relative to [`.github/workflows/`](../../.github/workflows).
Consumer caller paths are relative to [`templates/consumer-repo/.github/workflows/`](../../templates/consumer-repo/.github/workflows).
The consumer templates use the shared workflows at `@main`.

### CI, fork checks and repair

| Upstream → downstream | Mechanism and evidence |
| --- | --- |
| PR → `pr-00-gate.yml` → reusable Python and Docker CI → Gate `summary` | PR open, synchronize, reopen, or ready-for-review starts Gate. Manual dispatch also supports a PR. Gate selects the applicable jobs and calls `reusable-10-ci-python.yml` and `reusable-12-ci-docker.yml` when their conditions hold. The `summary` job aggregates results in that run and publishes the required `summary` check. The duplicate commit status is `Gate / gate`. |
| `Gate` → `pr-00-gate-fork-status.yml` | Listener for requested, in-progress, and completed runs. The trusted publisher independently binds the run and attempt to the current fork PR head and publishes `Gate / gate`. |
| `Agents Keepalive Loop` → `Health 45 Agents Guard` | A completed Workflows-only label-event run wakes the ordinary Guard. The default-branch Guard verifies native routing evidence, reads current policy and uses its existing status writer. |
| `Health 45 Agents Guard` → `agents-guard-fork-status.yml` | Guard evaluates protected-file policy on eligible PR and label events. The completion listener publishes the separate `Health 45 Agents Guard / guard` context for the validated fork head and attempt. |
| `Gate` → `maint-46-post-ci.yml` | Workflows completion listener. The summary path recovers missing publication on PR runs. The separate failure tracker classifies validated Gate evidence and writes the failure snapshot. |
| `Gate`, `CI`, `Python CI` → `autofix.yml` → `reusable-18-autofix.yml` | The formatting workflow listens for completion and has a label entry point. It calls the reusable only for eligible targets. Workflows also has a separate `agents-autofix-loop.yml` listener scoped to Gate failures. Follow the [repair and formatting routes](WORKFLOWS.md#autofix-routes) to the selected caller and its result. |

### Issue intake, PR events and keepalive

| Upstream → downstream | Mechanism and evidence |
| --- | --- |
| Issue events / import dispatch → Workflows `agents-63-issue-intake.yml` or consumer `agents-issue-intake.yml` | Both select import or bridge work. The consumer shim calls Agents 63 for imports and `reusable-agents-issue-bridge.yml` for eligible issue events. Agents 63 also calls the issue bridge for its bridge route. The [shared opener and closer](../ops/LOCAL_LANES.md#lanes-overview) consume GitHub issue and PR state on controller passes. The opener owns admission and starts, and the closer owns disposition. |
| `Gate` → Workflows `agents-pr-meta-v4.yml` and `agents-keepalive-loop.yml` | These are independent completion listeners. Eligible Workflows PR-meta commands emit a `codex-pr-comment-command` repository dispatch to `agents-keepalive-dispatch-handler.yml`, which can request the branch-sync helper for fallback. The loop uses exact-head Gate and PR evidence to evaluate eligibility and call the selected reusable runner. |
| `Gate` → consumer `agents-80-pr-event-hub.yml` and `agents-81-gate-followups.yml` | The Hub calls PR-context plus applicable PR-meta and bot-comment jobs. The Gate Followups workflow owns consumer keepalive, including eligible label and synchronize wakeups, and calls the registry-selected reusable runner. Runner outputs and PR timeline markers feed completion and subsequent re-evaluation. |
| Local Orchestrator loop → hosted Keepalive | The local writer adds `agents:keepalive` and `autofix`, then removes `agents:local-loop`. In Workflows, that removal wakes the loop directly. The job guard checks for an agent label. The evaluator needs an eligible `agent:*` routing label before it can dispatch a worker. On a consolidated consumer, PR Event Hub's `keepalive_handoff` dispatches Gate Followups for the open, same-repository PR. Followups evaluates the PR with ordinary deduplication. Check the evaluator's reason and the selected runner to see whether work started. [Handoff label contract](../LABELS.md#agentslocal-loop) |
| `agents-keepalive-sweep.yml` → Workflows Keepalive Loop or consumer Gate Followups | The hourly or manual sweep selects open, non-draft PRs carrying both `agents:keepalive` and an eligible `agent:*` routing label. Control labels such as `agent:needs-attention` alone do not qualify. For those PRs it can dispatch the applicable workflow to re-evaluate the PR or dispatch `agents-keepalive-loop-reporter.yml` for eligible authority replay. The reporter also listens for keepalive completion and can recover terminal reporting on non-success, non-skipped runs. Follow the [keepalive contract](../keepalive/GoalsAndPlumbing.md) for exact-head, pause, and retry decisions. |

### Post-merge verification

| Upstream → downstream | Mechanism and evidence |
| --- | --- |
| Closer or operator → `agents-verifier.yml` → `reusable-agents-verifier.yml` | A merged-PR `verify:checkbox`, `verify:evaluate`, or `verify:compare` label event or explicit dispatch starts verification. The shim validates the PR and calls the reusable. The reusable polls post-merge CI by workflow filename and merge SHA. Workflows configures `pr-11-ci-smoke.yml` and `selftest-ci.yml`; the consumer template configures `ci.yml`. |
| Verifier → closer or follow-up workflow | The caller consumes declared outputs and retained artifacts for its acceptance-gate recovery path. The closer consumes the exact merged-PR result for issue disposition. `verify:create-issue` and `verify:create-new-pr` are separate follow-up label events that read the earlier verification record. Verify to New PR also has a dispatch path. Follow the [verdict and dependency references](../workflow-integration-guide.md) for verification evidence and follow-up behavior. |

### Distribution and drift

| Upstream → downstream | Mechanism and evidence |
| --- | --- |
| Merged Workflows source → consumers | Reusable behavior is resolved through `@main` at consumer call time. File copies move through the [sync manifest](../../.github/sync-manifest.yml) and [Maint 68's scheduled or dispatched delivery](../ops/SYNC_DEPENDENCY_CAMPAIGN.md#consumer-sync-entry-points). The consumer Gate is create-only and `ci.yml` is repo-specific. |
| Maint 68 → Maint 71 → Maint 68 promotion | A successful eligible write wave prepares stable, ready-for-review PRs. Maint 68 dispatches Maint 71 with the plan ID and source commit. Maint 71 validates candidate heads, records them in `sync-pr-merge-and-canary-evidence`, and can dispatch promotion with complete evidence. For delivery it seals the immutable heads, validates consumer checks and owns the sync merge. |
| Maint 68 no-impact preview → native receipt reader | Produces a read-only receipt for an exact source delta targeting an approved receiver. Both runs verify all registered default heads and declared dependencies, protected canary checks with their publishers, and unchanged, disjoint candidate ownership. The receipt is diagnostic and carries no deployment or merge authority. |
| Maint 71 ↔ Maint 82 and sync-core | Maint 82 reads durable Maint 71 continuation evidence and dispatches due, authorized rechecks. Maint 71 can send an optional completion wake event for a named continuation. Sync-core reads PR and report state, files actionable handoffs, and can request a refresh or reconciliation. See the [consumer sync contract](../ops/CONSUMER_REPO_MAINTENANCE.md) and the [lane contract](../ops/LOCAL_LANES.md#lanes-overview). |
| `Merge Sync PRs` → Health 68 | The completion listener compares drift after a successful scheduled Maint 71 run on main. Separate scheduled and manual comparisons also read delivered state, pending delivery, and actionable drift. |
| Maint 68 run history & fleet schedules → Health 71 | The scheduled or manual health check monitors recent `Maint 68` delivery runs, checks durable tracker liveness, and scans scheduled workflows across `Workflows` and registered consumers (using `OWNER_PR_PAT`) to open up to 3 `priority:normal` dead-schedule issues per day and auto-close them on recovery, deletion, or disablement. |
| Merge Sync PRs / Maint 52 completions → Health 86 | Each completed run on `main` for `Merge Sync PRs` or `Maint 52 Sync Dev Versions` triggers the repeated-failure alert. Three consecutive failures open or refresh one agent-ready issue; the next success closes it. Uses only `github.token` (`actions:read`, `issues:write`). |
| Maint 69 → integration harness → Health 67 | Maint 69 applies integration template files to Workflows-Integration-Tests separately from the consumer matrix. Health 67 listens to canonical main completion of `Maint 69 Sync Integration Repo` and compares harness state. It also accepts template PRs, the harness dispatch event, schedule, and manual runs. |

### Maintenance and health

| Upstream → downstream | Mechanism and evidence |
| --- | --- |
| Health 40 Sweep → Health 42 Actionlint | Direct reusable call for the weekly lint leg and eligible manual runs. The sweep also runs liveness and claim-reclaim jobs on its own cadence. Maint 52 Validate Workflows has its own PR and push triggers. |
| Health 40 Repo Selfcheck → Health 44 Gate Branch Protection | Selfcheck reads current ruleset state on its weekly/manual run and dispatches Health 44 when a missing context or strictness drift can be repaired. Health 44 owns enforcement, also supports read-only PR checks, and uploads its ruleset snapshots. |
| Gate artifacts → Maint Coverage Guard | Scheduled or manual guard reads coverage by prior Gate run and compares it to the configured baseline. |
| Integration fixtures → Maint 62 → reusable Python CI | Maint 62 calls the shared CI workflow against fixture scenarios on schedule, relevant PRs, release publication, or dispatch. See the [workflow summary table](#workflow-summary-table) for standalone maintenance and health triggers. |

Keep this table handy when you are triaging automation: it confirms which workflows wake up on which events, the YAML files to inspect, and the safety purpose each bucket serves.

## Buckets and canonical workflows

### PR checks (Gate + Autofix)
- **Gate** – `.github/workflows/pr-00-gate.yml`
  - Required on every pull request. Detects docs-only diffs (the entire
    `docs/` tree and root-level Markdown) and skips the heavier Python and
    Docker matrices when nothing executable changed. Gate logs the short skip
    notice and adds it to the step summary while publishing the final combined
    status.
  - Requests `pull-requests: write` and `statuses: write` scopes so the summary
    and status appear with the correct phrasing, and to maintain the
    docs-only comment. A passing docs-only PR gets one marker comment, updated
    in place; Gate removes it when the PR no longer qualifies.
- **Autofix.** Use the [Autofix routes](WORKFLOWS.md#autofix-routes) to locate both callers.

### Maintenance & repo health
- **Gate summary job** – the `summary` job within `pr-00-gate.yml` consolidates
  CI results and uploads the Gate artifacts.
- **Maint Coverage Guard** – `.github/workflows/maint-coverage-guard.yml`
  downloads the latest Gate coverage payload plus the trend artifact and
  compares them against `config/coverage-baseline.json`, surfacing notices when
  coverage dips outside the allowed guard band.
- **Maint 91 Metrics Retention** – `.github/workflows/maint-91-metrics-retention.yml`
  runs `scripts/metrics_retention.py` by manual dispatch with
  `config/retention-policy.json`, uploads `metrics-retention.ndjson` as an
  artifact, and writes the storage reduction percentage to the step summary.
  Pull-request triggers activate `--dry-run` mode automatically. The prior
  02:00 UTC nightly cron was removed because fresh checkouts have no metrics
  artifacts to retain; fresh checkouts still produce a successful zero-file
  no-op summary for PR validation.
  - Coverage reports intentionally exclude CLI-only entry points (for example,
    `if __name__ == "__main__"` blocks marked with `# pragma: no cover`).
- **Maint 46 Post CI** – `.github/workflows/maint-46-post-ci.yml` is a recovery
  summary shim plus an independent failure-tracker job. Summary recovery skips
  when the Gate `summary` job succeeded and only downloads artifacts, rebuilds the summary
  (including coverage deltas), and refreshes the commit status when Gate failed
  to publish its own summary.
- **Maint 92 Sync Action Versions** – `.github/workflows/maint-92-sync-action-versions.yml`
  syncs action version pins from `.github/workflows` into workflow templates after
  Dependabot updates land.
- **Maint 39 Test LLM Providers** – `.github/workflows/maint-39-test-llm-providers.yml`
  is a manual workflow that smoke-tests OpenAI credentials and reports Anthropic
  and regex fallback availability via `tools.llm_provider.check_providers()`
  (retired GitHub Models is excluded from dispatch and smoke testing). Used to test the task completion analysis fallback chain.
- **Maint 93 Sync Pyproject from Versions Env** – `.github/workflows/maint-93-sync-pyproject-from-env.yml`
  repairs source pin drift on a maintainer-selected topic branch by manual dispatch.
  It aligns `pyproject.toml`, templates, and direct `requirements.lock` pins to
  `autofix-versions.env` and pushes changes to that topic. Gate checks alignment before merge.
- **Maint 52 Validate Workflows** – `.github/workflows/maint-52-validate-workflows.yml`
  dry-parses every workflow YAML using `yq`, hydrates the shared actionlint
  allowlist, and runs `actionlint` so malformed syntax or unapproved action
  usage breaks fast before landing on the default branch (PRs and main pushes).
- **Maint 52 Sync Dev Versions** – `.github/workflows/maint-52-sync-dev-versions.yml`
  syncs dev tool versions (ruff, mypy, black, isort, pytest) from
  `autofix-versions.env` to consumer repository `pyproject.toml` files
  weekly or when version changes are detected.
- **Maint Auto-Update PyPI Versions** – `.github/workflows/maint-auto-update-pypi-versions.yml`
  is the sole Monday 03:00 UTC source-proposal lane for routine dev-tool pins,
  opening or refreshing one mutable PR and accepting an explicit security
  override outside that window before consumer propagation.
- **Maint 62 Integration Consumer** – `.github/workflows/maint-62-integration-consumer.yml`
  exercises the reusable Python CI template against the `templates/integration-repo`
  scenarios on a daily schedule (05:05 UTC), on release publication, or via
  manual dispatch, then reports the outcome in the job summary and manages the
  integration failure tracker issue when needed.
- **Label guide delivery** – the consumer-specific
  `templates/consumer-repo/docs/LABELS.md` reaches consumer `docs/LABELS.md`
  through the Maint 68 manifest sync and Workflows-Integration-Tests through
  the Maint 69 apply step. The direct-push Maint 65 sync was retired.
- **Maint 66 Monthly Audit** – `.github/workflows/maint-66-monthly-audit.yml`
  performs a comprehensive monthly audit of workflow health (1st of each month
  at 06:00 UTC), collecting run statistics, identifying high-failure workflows,
  listing never-run workflows, and creating/updating a tracking issue with an
  actionable checklist.
- **Maint 48 Docs Drift Audit** – `.github/workflows/maint-48-docs-drift-audit.yml`
  seeds one scoped docs-drift audit issue per month (1st at 07:00 UTC, deduped)
  so the lane fleet diffs the canonical docs against the current tree and opens
  fix PRs. Doc-rot is the audit's most pervasive defect class.
- **Maint 87 Docs Drift Fix Agent** – `.github/workflows/maint-87-docs-drift-fix-agent.yml`
  runs the deterministic docs-drift detector weekly over every living doc under
  `docs/` (keeping references to files that once existed in the repo) and uploads
  bounded repair plans. The weekly schedule also files a repair issue (labelled
  `documentation` + `priority:normal`) in every repository except `stranske/Template`: the page
  with the most findings, one open repair per repository at a time. Explicit apply dispatches and
  scheduled applies share one non-cancelling concurrency lane.
- **Maint 45 Cosmetic Repair** – `.github/workflows/maint-45-cosmetic-repair.yml`
  is a manual workflow. It runs pytest and the guardrail fixers, then opens a
  labelled PR if changes are needed.
- **Health checks** – recurring workflows that keep the repo honest:
  - `health-40-repo-selfcheck.yml` (weekly pulse, Mondays 06:20 UTC),
  - `health-42-actionlint.yml` (actionlint enforcement),
  - `health-44-gate-branch-protection.yml` (required check enforcement; signature-verify fixture validation moved into `pr-00-gate.yml` and `selftest-ci.yml` after `health-43-ci-signature-guard.yml` was archived),
  - `health-46-codex-auth-check.yml` (Codex auth token expiration monitoring),
  - `health-77-cursor-auth-check.yml` (Cursor key presence check),
  - `health-79-muse-auth-check.yml` (Muse key presence, CLI and sandbox check, no model call), and
  - `agents-guard.yml` (immutable agents surface guardrail).

### Issue / agents automation
- **Retired Agents 70 stack (qualified historical).** The orchestrator init/main
  pair and `reusable-16-agents.yml` are removed from the active control plane; see
  [Agents Workflow Protection Policy](../AGENTS_POLICY.md). Agents 61/62 consumer
  shims stay retired.
- **Issue admission and PR promotion.** The [shared opener and closer](../ops/LOCAL_LANES.md#lanes-overview) claim eligible issues, open agent PRs, and verify the exact PR head before promotion.
- **Agents PR meta manager** – `.github/workflows/agents-pr-meta-v4.yml` is
  the canonical PR meta manager using external scripts to stay under GitHub
  workflow parser limits. Manages PR metadata and the Automated Status Summary
  that tracks issue acceptance criteria completion. It intentionally ignores
  PR-body edit events because it writes that surface itself; structural PR,
  comment, and Gate-completion events provide the bounded wakeups. (Legacy
  v1/v2/v3 versions are retired.)
- **Keepalive loop (Gate workflow_run).** The `agents-keepalive-loop.yml` workflow
  evaluates PR guardrails after Gate completes, runs registry-backed agents when
  eligible, and repeats on subsequent Gate completions until tasks are done.
  The loop’s eligible worker jobs call the selected reusable runner.
- **Keepalive loop reporter.** The `agents-keepalive-loop-reporter.yml` workflow
  fires on keepalive completion and posts the final summary when the keepalive
  run fails or is cancelled before the summary job can execute.
- **Keepalive dispatch handler.** The workflow
  `agents-keepalive-dispatch-handler.yml` receives the Workflows PR-meta
  command as a `codex-pr-comment-command` repository event. Its post-work helper
  can dispatch `agents-keepalive-branch-sync.yml` for fallback recovery.
- **Keepalive pause/resume control.** `agents:paused` blocks new keepalive and
  hosted autofix dispatches for the PR. See the [pause and resume runbook](../ops/PAUSE_RESUME_RUNBOOK.md#one-pr-agentspaused).
- **Agents 63 Issue Intake** – `.github/workflows/agents-63-issue-intake.yml`
  handles ChatGPT imports and the issue bridge. The consumer intake shim
  calls Agents 63 for imports and calls the reusable issue bridge for
  eligible issue events.
- **Agents 64 Verify Agent Assignment** – [the workflow](../../.github/workflows/agents-64-verify-agent-assignment.yml)
  accepts one issue through a reusable call or manual dispatch and reports
  whether a labelled issue has an approved assignee.
- **Agents 66 Moderate Connector Comments** – `.github/workflows/agents-moderate-connector.yml`
  moderates connector-authored pull-request comments using repository allow and
  deny lists, deleting posts when necessary and tagging the configured debug label.
- **Guardrail** – Health 45 Agents Guard uses CODEOWNERS to evaluate eligible
  protected-file edits. The main ruleset separately requires the Gate
  `summary` status. See the [Agents Workflow Protection Policy](../AGENTS_POLICY.md)
  for the change allowlist and override procedure.

#### Stale issue claim cleanup

[Health 40 Sweep](../../.github/workflows/health-40-sweep.yml) still runs the
job named **reclaim stale belt claims**. The
[cleanup helper](../../.github/scripts/belt_claim_reclaim.js) can remove
`status:in-progress` from a claim more than 24 hours old when it finds no linked
open or merged PR. It records the claim timestamp in an audit comment and
checks the claim again before removing the label. The
[shared opener](../ops/LOCAL_LANES.md#lanes-overview) owns issue admission.

#### Historical sync-core first-opportunity pilot

The pilot below documents the retired Auto-Pilot fallback. The
[shared opener](../ops/LOCAL_LANES.md#lanes-overview) owns admitted issue starts.

Operators could enroll one receiving repository once its default branch had
the managed `agents-auto-pilot.yml` gate and the producer and opener had been
verified together. Operators set the `sync:opener-first`
label and the Actions variable `SYNC_CORE_OPENER_FIRST_ISSUER_ID`. Both that
variable and the `opener_first_repos` entry in sync-core used the GitHub account
ID of the controller's authenticated producer. The producer checked the
receiver workflow, label, variable, and its authenticated identity before filing.

The producer's issue kept `agents:auto-pilot`, `sync`, and `automated`. Its
`sync:opener-first` label and versioned body receipt identified the reservation.
The initial Auto-Pilot event yielded only when the GitHub issue author, event
sender, receipt, and scoped labels matched. The opener read the producer
ledger before using the reservation. Existing human pauses, assignments, live
claims, and linked PRs took precedence.

After a confirmed no-start decision, the opener checked current ownership and
used the configured issuer to remove only `sync:opener-first`. The
label-removal event from that issuer resumed Auto-Pilot, which checked current
issue state and existing work before dispatch. For an uncertain start, recovery
read live claims, the issue timeline, and linked PRs before any fallback.
Manual recovery required the same no-start evidence and the configured
issuer's label removal under the shared controller's ownership. The legacy
label and any owner pause remained in place. Withdrawal disabled new
enrollments before resolving existing reservations and removing the receiver's
issuer variable.

### Error checking, linting, and testing topology
- **Reusable Python CI** – `reusable-10-ci-python.yml` runs ruff and mypy as
  single jobs and fans out pytest across the interpreter matrix. It reads `python_version` (currently `"3.13"`)
  from `pyproject.toml` and pins the mypy job accordingly.
- **Reusable Docker CI** – `reusable-12-ci-docker.yml` builds the container
  image and exercises the smoke tests Gate otherwise short-circuits for
  docs-only changes.
- For a failed [Reusable Cross-Repo Smoke](WORKFLOWS.md#reusable-cross-repo-smoke) check, open the run in the calling repository and inspect the logged dependency SHA.
- **Reusable Autofix** – See the [formatting caller and its results](WORKFLOWS.md#autofix-routes).
- **Reusable Model Profile Trial** – `reusable-model-profile-trial.yml` runs one
  immutable read-only Astra/Sol/Terra/Luna plumbing arm from a separately pinned
  helper checkout. It requires current remote `main` before auth and emits v2
  quarantine telemetry with GitHub provenance and bounded source manifests;
  `agents-model-profile-trial.yml` is its manual shim.
- **Selftest: Reusables** – Use the [dispatch options and scenario matrix](SELFTESTS.md#triggers) to run the consumer fixture or publish results on a PR. For custom run labels, use `summary_title` and `comment_title`.
  - Gate summary job now serves as the canonical Gate follow-up comment. The
    legacy wrappers `maint-43-selftest-pr-comment.yml`,
    `pr-20-selftest-pr-comment.yml`, and `selftest-pr-comment.yml` were retired
    in Issue #2720 so PR annotations flow through either Gate summary job or this
    manual workflow. See [`docs/ci/SELFTESTS.md`](SELFTESTS.md) for the scenario
    matrix and artifact expectations.
- **Selftest CI** – `selftest-ci.yml` preserves its Python Tests check with the
  nine-case slow autofix/PyPI compatibility matrix; Gate owns the full PR suite
  with its 70% guard, and Selftest
  calls the same canonical Python suite on main pushes/manual dispatches. JavaScript,
  package tests, linting and YAML validation retain their push/PR triggers.
- **Keepalive E2E** – `health-keepalive-e2e.yml` path-filtered E2E test for
  the keepalive system. Runs only when keepalive-related files change.

### Keepalive and CLI troubleshooting

- Inspect the failed [Keepalive E2E](https://github.com/stranske/Workflows/actions/workflows/health-keepalive-e2e.yml) run for orchestration evidence and the Codex ping result when that job was selected. The scheduled [Codex Auth Check](https://github.com/stranske/Workflows/actions/workflows/health-46-codex-auth-check.yml) checks the stored Codex token's structure and expiry.
- For a failing Claude execution, inspect **Preflight auth** and **Run Claude** in the existing caller's run. [Reusable Claude workflow](../../.github/workflows/reusable-claude-run.yml)
- [Health 75 API Rate Diagnostic](https://github.com/stranske/Workflows/actions/workflows/health-75-api-rate-diagnostic.yml) reports API credential-pool quota. For a failed App-backed push, inspect the actual [keepalive branch-sync run](https://github.com/stranske/Workflows/actions/workflows/agents-keepalive-branch-sync.yml). A successful push using a fallback credential leaves the preferred App unverified. The retired combined auth harness has no maintained one-for-one replacement.
- Historical source is available for the [Keepalive Auth Diagnostic](https://github.com/stranske/Workflows/blob/67c2558643792c08e2063bbd0c4133c561fb009e/archives/diagnostics/health-keepalive-auth-diagnostic.yml) and the [Claude CLI Auth Debug](https://github.com/stranske/Workflows/blob/67c2558643792c08e2063bbd0c4133c561fb009e/archives/diagnostics/health-claude-cli-auth-debug.yml). Both were retired from GitHub Actions in February 2026.

## Workflow summary table

**Legend.** `✅` means the workflow must succeed before the associated change can merge; `⚪` covers opt-in, scheduled, or manual automation that supplements the required guardrails.

| Workflow | Trigger | Purpose | Required? | Artifacts / logs |
| --- | --- | --- | --- | --- |
| **Gate** (`pr-00-gate.yml`, PR checks bucket) | `pull_request`, `workflow_dispatch` | Detect docs-only diffs, orchestrate CI fan-out, and publish the combined status. | ✅ Always | [Gate workflow history](https://github.com/stranske/Workflows/actions/workflows/pr-00-gate.yml) |
| **Gate summary job** (`pr-00-gate.yml`, job `summary`) | After the Gate CI jobs | Report the combined result and request follow-up for eligible failures. | ✅ Required | [Gate job map](WORKFLOWS.md#gate-job-map) |
| [PR 11 - Minimal invariant CI](WORKFLOWS.md#minimal-invariant-ci) | Push and PR to `main`, manual dispatch | Inspect workflow YAML and script syntax failures. | ⚪ Supplemental | [Workflow runs](https://github.com/stranske/Workflows/actions/workflows/pr-11-ci-smoke.yml) |
| **PR 46 Dependency Repair Contract** (`pr-46-dependency-repair-contract.yml`, PR checks bucket) | Workflows uses default-branch evaluation after Gate, controlled-label reconciliation or exact-head operator dispatch. The installed legacy consumer template uses `pull_request_target`. | Keep bot branches classified and verify the bot-delta first commit before agent repair commits. | ✅ Required for dependency repair lanes | [Dependency repair contract runs](https://github.com/stranske/Workflows/actions/workflows/pr-46-dependency-repair-contract.yml) |
| **Auto-lock dependency PRs** (`maint-auto-lock-deps.yml`, maintenance bucket) | `pull_request_target` for opens and `pull_request` for lock-input changes to main | The trusted open event applies `agents:allow-change` to Dependabot and Renovate PRs without checking out code. The separate lock path regenerates `requirements.lock` from its recorded command and publishes only to the checked same-repository bot head. | ⚪ Supplemental | [Dependency PR runs](https://github.com/stranske/Workflows/actions/workflows/maint-auto-lock-deps.yml) |
| **Maint 93 Sync Pyproject from Versions Env** (`maint-93-sync-pyproject-from-env.yml`, maintenance bucket) | `workflow_dispatch` on a selected non-default branch | Align source files to `autofix-versions.env` and commit any repairs back to that branch. Gate checks source alignment before merge. | ⚪ Manual topic-branch repair | [Maint sync env runs](https://github.com/stranske/Workflows/actions/workflows/maint-93-sync-pyproject-from-env.yml) |
| **Maint 52 Validate Workflows** (`maint-52-validate-workflows.yml`, maintenance bucket) | `pull_request`, `push` (`main`) | Parse every workflow file with `yq`, honour the Actionlint allowlist, and fail fast when syntax errors or lint violations appear. | ⚪ Automatic on PR/main | [Maint 52 workflow validations](https://github.com/stranske/Workflows/actions/workflows/maint-52-validate-workflows.yml) |
| **Maint 52 Sync Dev Versions** (`maint-52-sync-dev-versions.yml`, maintenance bucket) | post-settled-source-commit `push` (`autofix-versions.env` on `main`), drift catch-up `schedule`, `workflow_dispatch` | Propagate already-validated canonical source pins from `autofix-versions.env` to consumer `pyproject.toml`/lock files in two data-driven stages (`config/consumer_dev_pin_pairs.json`), delivering producers before paired consumers and advancing or deferring paired producer SHAs/snapshots against accepted default-branch HEAD; never independently proposes newer PyPI versions. | ⚪ Propagation after settled source | [Sync dev versions runs](https://github.com/stranske/Workflows/actions/workflows/maint-52-sync-dev-versions.yml) |
| **Maint Auto-Update PyPI Versions** (`maint-auto-update-pypi-versions.yml`, maintenance bucket) | `schedule` (Mondays 03:00 UTC), `workflow_dispatch` | Sole source proposal for routine dev-tool pins; opens or refreshes one weekly PR, with an explicit security override. | ⚪ Scheduled | [Auto-update PyPI versions runs](https://github.com/stranske/Workflows/actions/workflows/maint-auto-update-pypi-versions.yml) |
| **Maint Coverage Guard** (`maint-coverage-guard.yml`, maintenance bucket) | `schedule` (`45 6 * * *`), `workflow_dispatch` | Audit the latest Gate coverage trend artifact and compare it against the baseline, opening or updating a tracking issue when coverage regresses beyond the guard threshold. | ⚪ Scheduled | [Maint Coverage Guard runs](https://github.com/stranske/Workflows/actions/workflows/maint-coverage-guard.yml) |
| **Maint 46 Post CI** (`maint-46-post-ci.yml`, maintenance bucket) | `workflow_run` (Gate, `completed`) | Recovery-only: inspect the Gate run for a missing or failed `summary` job; when recovery is needed, collect the Gate artifacts, render the consolidated CI summary with coverage deltas, publish a markdown preview, and refresh the Gate commit status. After a failed Gate run it also refreshes the PR's `gate-summary` comment from the finished run, including the "Why this pull request is not merged" section. Its independent trusted failure-tracker job processes both failed and healthy same-repository PR Gate runs and uploads the exact issue snapshot path. | ⚪ Automatic follow-up | [Maint 46 runs](https://github.com/stranske/Workflows/actions/workflows/maint-46-post-ci.yml) |
| **Maint 45 Cosmetic Repair** (`maint-45-cosmetic-repair.yml`, maintenance bucket) | `workflow_dispatch` | Run pytest + fixers manually and open a labelled PR when changes are required. | ⚪ Manual | [Maint 45 manual entry](https://github.com/stranske/Workflows/actions/workflows/maint-45-cosmetic-repair.yml) |
| **Health 40 Repo Selfcheck** (`health-40-repo-selfcheck.yml`, maintenance bucket) | `schedule` (weekly, Mondays 06:20 UTC), `workflow_dispatch` | Capture repository pulse metrics. | ⚪ Scheduled | [Health 40 summary](https://github.com/stranske/Workflows/actions/workflows/health-40-repo-selfcheck.yml) |
| **Health 40 Sweep** (`health-40-sweep.yml`, maintenance bucket) | `schedule` (weekly + daily), `workflow_dispatch` | Checks workflow liveness and [stale issue claims](#stale-issue-claim-cleanup) on both schedules and manual dispatch. Runs Actionlint on the weekly run and manual dispatch. | ⚪ Scheduled/manual | [Health 40 sweep history](https://github.com/stranske/Workflows/actions/workflows/health-40-sweep.yml) |
| **Health 42 Actionlint** (`health-42-actionlint.yml`, maintenance bucket) | `workflow_dispatch`, `workflow_call` | Provide the reusable Actionlint leg for sweeps or focused rehearsals. | ⚪ Manual/reusable | [Health 42 logs](https://github.com/stranske/Workflows/actions/workflows/health-42-actionlint.yml) |
| **Health 44 Gate Branch Protection** (`health-44-gate-branch-protection.yml`, maintenance bucket) | `pull_request`, `workflow_dispatch`, `workflow_call` | Verify the configured default-branch status contexts. | ⚪ Selfcheck dispatch / manual / PR verification | [Health 44 enforcement logs](https://github.com/stranske/Workflows/actions/workflows/health-44-gate-branch-protection.yml) |
| **Health 50 Security Scan** (`health-50-security-scan.yml`, maintenance bucket) | `push`, `pull_request`, `schedule` (weekly) | Run CodeQL security analysis on Python code to detect vulnerabilities. | ⚪ Automatic/scheduled | [Security scan runs](https://github.com/stranske/Workflows/actions/workflows/health-50-security-scan.yml) |
| **Health 51 Actions SAST (zizmor)** (`health-51-zizmor.yml`, maintenance bucket) | `push`, `pull_request`, `schedule` (weekly) | Static-analyze the GitHub Actions YAML shipped to consumer repos (zizmor) for injection/permission issues; upload findings to code scanning. | ⚪ Automatic/scheduled | [zizmor runs](https://github.com/stranske/Workflows/actions/workflows/health-51-zizmor.yml) |
| **Health 52 Semgrep Scan** (`health-52-semgrep.yml`, maintenance bucket) | `push`, `pull_request`, `schedule` (weekly) | Run advisory Semgrep CE analysis for Python, GitHub Actions, default, and secrets rulesets; upload SARIF to code scanning when available. | ⚪ Automatic/scheduled | [Semgrep runs](https://github.com/stranske/Workflows/actions/workflows/health-52-semgrep.yml) |
| **Health 53 Scorecard** (`health-53-scorecard.yml`, maintenance bucket) | `push` (main), `branch_protection_rule`, `schedule` (weekly), `workflow_dispatch` | Run the OpenSSF Scorecard supply-chain posture scan (report-only/advisory) and upload findings to code scanning. Published API results are consumed by the weekly repo-review Scorecard scan (`scorecard-scan.json`) as a human-gated candidate source. | ⚪ Automatic/scheduled | [Scorecard runs](https://github.com/stranske/Workflows/actions/workflows/health-53-scorecard.yml) |
| **Health 67 Integration Sync Check** (`health-67-integration-sync-check.yml`, maintenance bucket) | `workflow_run` (`Maint 69 Sync Integration Repo` on `main`), `pull_request` (templates), `repository_dispatch`, `schedule` (daily), `workflow_dispatch` | Validate that Workflows-Integration-Tests repo stays in sync with templates after `Maint 69` completes (avoiding push-to-`main` sync races). Non-PR runs create or close `integration-sync` issues as drift appears or clears; PR runs summarize differences without mutating issues. | ⚪ Automatic/scheduled | [Integration sync runs](https://github.com/stranske/Workflows/actions/workflows/health-67-integration-sync-check.yml) |
| **Health 68 Consumer Sync Drift Check** (`health-68-consumer-sync-drift.yml`, maintenance bucket) | `workflow_run` (successful scheduled `Merge Sync PRs` pass on `main`), `schedule` (daily), `workflow_dispatch` | Detects template and manifest drift across registered consumers. Opens or refreshes a transient alert for [actionable drift](../ops/CONSUMER_REPO_MAINTENANCE.md#drift-coverage-states) and closes it on the next clean comparison. | ⚪ Automatic/scheduled | [Consumer drift runs](https://github.com/stranske/Workflows/actions/workflows/health-68-consumer-sync-drift.yml) |
| **Health 70 Validate Sync Manifest** (`health-70-validate-sync-manifest.yml`, maintenance bucket) | `pull_request`, `push` | Validate that sync-manifest.yml includes all sync-able files. Fails PRs that add workflows/prompts/scripts without updating manifest. | ⚪ Required on PRs | [Manifest validation runs](https://github.com/stranske/Workflows/actions/workflows/health-70-validate-sync-manifest.yml) |
| **Health 71 Sync Health Check** (`health-71-sync-health-check.yml`, maintenance bucket) | `schedule` (daily), `workflow_dispatch` | Monitor `Maint 68` sync health, assert durable tracker liveness, and scan fleet scheduled workflows (with `OWNER_PR_PAT`) to open up to 3 `priority:normal` dead-schedule issues per UTC day and auto-close them on recovery, deletion, or disablement. See [Health 71 catalog details](WORKFLOWS.md#repository-health-checks). | ⚪ Scheduled/manual | [Sync health check runs](https://github.com/stranske/Workflows/actions/workflows/health-71-sync-health-check.yml) |
| **Health 72 Template Sync** (`health-72-template-sync.yml`, maintenance bucket) | `pull_request`, `push` (exact-sync sources/templates) | Validate that manifest-declared exact template-sync files match their `templates/consumer-repo/` copies. | ⚪ Required on PRs | [Template sync validation runs](https://github.com/stranske/Workflows/actions/workflows/health-72-template-sync.yml) |
| **Health 73 Template Completeness** (`health-73-template-completeness.yml`, maintenance bucket) | `pull_request`, `push` (`.github/workflows/`, `templates/`, manifest) | Validate that consumer-intended workflows exist in template and manifest. Prevents workflows added to .github/workflows/ without being synced to consumer repos. | ⚪ Required on PRs | [Template completeness runs](https://github.com/stranske/Workflows/actions/workflows/health-73-template-completeness.yml) |
| **Health 74 Template Drift** (`health-74-template-drift.yml`, maintenance bucket) | `pull_request`, `push` (any `.github/workflows/*.yml`, templates, drift checker config) | Check normalized content drift between main workflows with consumer template counterparts and their `templates/consumer-repo/` copies. Fails on unallowlisted drift; permits only fingerprinted baseline differences in `config/template-drift-allowlist.txt`. | ⚪ Required on matching PRs | [Template drift runs](https://github.com/stranske/Workflows/actions/workflows/health-74-template-drift.yml) |
| **Health 75 API Rate Diagnostic** (`health-75-api-rate-diagnostic.yml`, maintenance bucket) | `schedule` (hourly), `workflow_dispatch` | Monitor API rate limit utilization across GITHUB_TOKEN, PATs, and GitHub Apps. Alerts when usage exceeds 85%, tracks consumer repo workflow activity, and provides load balancing analysis. | ⚪ Scheduled/manual | [API rate diagnostic runs](https://github.com/stranske/Workflows/actions/workflows/health-75-api-rate-diagnostic.yml) |
| **Health 76 Codex CLI Freshness** (`health-76-codex-cli-freshness.yml`, maintenance bucket) | `schedule` (weekly), `workflow_dispatch` | Compare the verifier `@openai/codex` install pin with the latest npm release and upload a machine-readable update-path contract for deliberate CLI upgrades. | ⚪ Scheduled/manual | [Codex CLI freshness runs](https://github.com/stranske/Workflows/actions/workflows/health-76-codex-cli-freshness.yml) |
| **Health 78 Backplane Contract Integrity** (`health-78-backplane-contract.yml`, maintenance bucket) | `pull_request`, `push` (contract set: schemas, registry, validator, fixtures), `schedule` (weekly), `workflow_dispatch` | Workflows-internal gate over the run-contract/v1 contract set: asserts every schema in `docs/contracts/schemas/` loads as valid draft 2020-12 JSON Schema, `config/backplane_participants.json` keeps the required shape, and the bundled valid/invalid fixtures behave (validator self-smoke). | ⚪ Required on contract PRs | [Backplane contract integrity runs](https://github.com/stranske/Workflows/actions/workflows/health-78-backplane-contract.yml) |
| **Health 83 Dependency Sync Efficiency** (`health-83-dependency-sync-efficiency.yml`, maintenance bucket) | `schedule` (weekly), `workflow_dispatch` | Publishes advisory lane, amplification, stale/replacement, agent-exception, and stable-delivery convergence evidence for dependency and generated sync work. The trailing window is fully paginated, while all-time collection remains explicitly incomplete; a new tracker comment is posted only on a result fingerprint change; otherwise the latest comment and the issue summary are updated in place. | ⚪ Scheduled/manual | [Dependency sync efficiency runs](https://github.com/stranske/Workflows/actions/workflows/health-83-dependency-sync-efficiency.yml) |
| **Health 84 LangSmith Observability** (`health-84-langsmith-observability.yml`, maintenance bucket) | `schedule` (daily), `workflow_dispatch` | Checks weekly workflow cadence, `workflows-agents` cloud trace freshness, and pause review metadata; uploads evidence and upserts a durable issue with human-attention labels while degraded. | ⚪ Scheduled/manual | [LangSmith observability health runs](https://github.com/stranske/Workflows/actions/workflows/health-84-langsmith-observability.yml) |
| **Health 85 CI Time Budget** (`health-85-ci-time-budget.yml`, maintenance bucket) | `schedule` (daily, 11:35 UTC), `workflow_dispatch` | Publishes trailing-seven-day Gate p50/p90, exponential resource share and recovery history to `docs/reports/ci-budget.json` on the dedicated `ci-time-budget` branch and as an artifact. Files/updates budget issues (code-only acceptance criteria) while over target, closes after seven consecutive healthy daily p50s, and holds refiling for one series window after a fix closes an issue; advisory only, never a merge gate. See [CI budget control](WORKFLOWS.md#daily-ci-time-budget-health-85) for formula, report consumption and credentials. | ⚪ Scheduled/manual | [CI time budget runs](https://github.com/stranske/Workflows/actions/workflows/health-85-ci-time-budget.yml) |
| **Reusable Backplane Conformance** (`reusable-backplane-conformance.yml`, reusable bucket) | `workflow_call` | Validate a participating repo's emitted run-contract/v1 envelope (producer/bridge) or ingested satellite object (consumer) against the canonical Workflows-owned schemas plus the opt-in participant registry. The caller repo identity is bound to the registry lookup. The Inv-Man opt-in policy additionally verifies evidence-object files, manifest hashes, and two-way evidence-reference closure. No-op for non-participants. | ⚪ Reusable (opt-in) | [Backplane conformance runs](https://github.com/stranske/Workflows/actions/workflows/reusable-backplane-conformance.yml) |
| **Maint 68 Sync Consumer Repos** (`maint-68-sync-consumer-repos.yml`, maintenance bucket) | `schedule`, `workflow_dispatch` | Coalesce copied-file changes into stable ready-for-review candidate and promoted-delivery PRs. Scheduled runs use the full typed manifest; bounded repairs may select an exact base/head source delta that Maint 71 evidence preserves through promotion. Exact-plan evidence gates promotion; successful write waves dispatch the matching Maint 71 selector; staging labels and disabled auto-merge precede every head mutation without changing PR readiness; unchanged deliveries retain their review state. Explicit repo filters cannot bypass the canary boundary. | ⚪ Automatic/manual | [Consumer sync runs](https://github.com/stranske/Workflows/actions/workflows/maint-68-sync-consumer-repos.yml) |
| **Maint 69 Sync Integration Repo** (`maint-69-sync-integration-repo.yml`, maintenance bucket) | `push` (templates), `schedule` (daily 05:41 UTC), `workflow_dispatch` | Sync integration-repo templates to Workflows-Integration-Tests repository. Resolves drift detected by Health 67. Supports dry-run mode; failed-sync alerts close automatically after the next successful non-dry run. | ⚪ Automatic/manual | [Integration sync runs](https://github.com/stranske/Workflows/actions/workflows/maint-69-sync-integration-repo.yml) |
| **Maint 69 Sync Labels** (`maint-69-sync-labels.yml`, maintenance bucket) | `push` (labels-core.yml, belt-labels.json), `schedule` (`17 4 * * *`), `workflow_dispatch` | Sync core functional labels from labels-core.yml to consumer repositories. Distinguishes functional workflow labels from informational repo-specific labels. Supports dry-run mode. | ⚪ Automatic/manual | [Label sync runs](https://github.com/stranske/Workflows/actions/workflows/maint-69-sync-labels.yml) |
| **Maint 71 Auto-Fix Integration Test Failures** (`maint-71-auto-fix-integration.yml`, maintenance bucket) | `issues` (opened or reopened), `issue_comment` (owner failure report), `workflow_dispatch` | Checks the linked Integration-Tests run and applies Black and Ruff formatting changes when needed. | 🟢 Automated | [Auto-fix runs](https://github.com/stranske/Workflows/actions/workflows/maint-71-auto-fix-integration.yml) |
| **Merge Sync PRs** (`maint-71-merge-sync-prs.yml`, maintenance bucket) | `schedule`, `repository_dispatch`, `workflow_dispatch`, `workflow_call` | Sole merge/close reconciler for generated sync delivery. Stable PRs advance through the configured integration-only review path, exact-head sealing, and a fresh required Gate. Active review threads still require disposition, including exact-head source-fix proof where applicable. A request-only dispatch can ask the originating reviewer to reassess one exact active thread on a dev-tool, `sync/workflows-candidate`, or stable `sync/workflows-delivery` branch without resolving or reconciling it. Candidate mode validates and uploads plan-bound evidence before merge, then dispatches exact-plan promotion only when every canary is terminal. | ⚪ Scheduled/manual/callable | [Merge sync runs](https://github.com/stranske/Workflows/actions/workflows/maint-71-merge-sync-prs.yml) |
| **Maint 72 Fix PR Body Conflicts** (`maint-72-fix-pr-body-conflicts.yml`, maintenance bucket) | `workflow_dispatch`, `schedule` (weekly) | Previews PR-body cleanup by default. Explicit apply repairs unprotected `main` directly and opens a reviewable cleanup PR for protected `main`. | ⚪ Manual/scheduled | [PR body fix runs](https://github.com/stranske/Workflows/actions/workflows/maint-72-fix-pr-body-conflicts.yml) |
| **Maint 74 Ledger Base Sync** (`maint-74-ledger-base-sync.yml`, maintenance bucket) | `workflow_dispatch`, `schedule` (Mondays 06:00 UTC) | Align `.agents` ledger base entries to the repository default branch. | ⚪ Manual/scheduled | [Ledger base sync runs](https://github.com/stranske/Workflows/actions/workflows/maint-74-ledger-base-sync.yml) |
| **Maint 77 Model Registry Freshness** (`maint-77-model-registry-freshness.yml`, maintenance bucket) | `schedule` (Mondays 05:20 UTC), `workflow_dispatch`, `pull_request` (registry/slot/policy/checker paths) | Validates explicit model decisions, evidence, lifecycle, and profile slots offline. Scheduled/manual runs add credential-gated provider-catalog drift and refresh one review issue; catalog changes never auto-select a model. | ⚪ Scheduled/manual + PR gate | [Model registry freshness runs](https://github.com/stranske/Workflows/actions/workflows/maint-77-model-registry-freshness.yml) |
| **Maint 78 Verifier Model Cost and Quality** (`maint-78-model-evaluation-pilot.yml`, maintenance bucket) | Catalog dispatch, relevant push, or manual dispatch | Automatic runs publish a no-spend plan. The eight-case screen set is adjudicated, so the manual subscription screen can run; paid confirmation stays blocked until prompt coverage is complete. A manual zero-model-call capture can replay merged PR context across repos immediately, marked retrospective. Then a balanced Codex subscription screen can identify finalists; a separate paired API confirmation is capped at two models, eight cases, no retries, and a $5 worst-case standard-rate estimate. Automatic statistical approval is retired. Separate `verify-paired` mode supplies a source-held, read-only two-case native API screen; see [its fixed packet and proposed caps](../ops/VERIFY_PAIRED_API_SCREEN.md). | ⚪ No-spend plan / capture / gated screen and confirmation | [Model evaluation runs](https://github.com/stranske/Workflows/actions/workflows/maint-78-model-evaluation-pilot.yml) |
| **Maint 79 Verifier Corpus Harvest** (`maint-79-verifier-corpus-harvest.yml`, maintenance bucket) | `schedule` (weekly), `workflow_dispatch` | Grows the frozen verifier evaluation corpus from realized PR outcomes. High-confidence cases auto-promote only after an unchanged-head seven-minute review window, passing required checks, and zero active review threads; ambiguous cases stage FYI-only and auto-expire. The exact Workflows-local `verifier-corpus-harvest/auto` PR with controlled `automation` and `model-selection` labels skips post-merge issue-acceptance verification because this recurring data job is governed by those Maint 79 gates and must not verify itself. Never changes a selection. | 🟢 Scheduled | [Verifier corpus harvest runs](https://github.com/stranske/Workflows/actions/workflows/maint-79-verifier-corpus-harvest.yml) |
| **Maint 86 Model Promotion Prepare** (`maint-86-model-promotion-prepare.yml`, maintenance bucket) | `workflow_dispatch` | Evaluates a benchmark and opens a registry-change PR for a gate-breach rollback. Automatic promotion is retired. Not auto-merged — a human merges to approve. Dispatch-only. | ⚪ Manual/prepared | [Model promotion prepare runs](https://github.com/stranske/Workflows/actions/workflows/maint-86-model-promotion-prepare.yml) |
| **Maint 80 LangSmith Metrics Dashboard** (`maint-80-langsmith-metrics-dashboard.yml`, maintenance bucket) | `workflow_dispatch`, `schedule` (Mondays 09:00 UTC) | Generates weekly LangSmith trace coverage dashboard by downloading verifier metrics artifacts, computing coverage, and creating issue reports. | ⚪ Manual/scheduled | [LangSmith metrics runs](https://github.com/stranske/Workflows/actions/workflows/maint-80-langsmith-metrics-dashboard.yml) |
| **Maint 82 Sync/Dependency Campaign** (`maint-82-sync-dependency-campaign.yml`, maintenance bucket) | `schedule` (10-minute continuation sweep), `workflow_dispatch`, `repository_dispatch` | Refreshes the GitHub-visible campaign issue and persists Maint 71 handoffs as a durable queue. Due transient review/check holds can dispatch one authorized continuation per sweep. Actionable review or source failures remain assigned. | ⚪ Scheduled/manual | [Sync/Dependency campaign runs](https://github.com/stranske/Workflows/actions/workflows/maint-82-sync-dependency-campaign.yml) |
| **Maint 83 Bootstrap Consumer** (`maint-83-bootstrap-consumer.yml`, maintenance bucket) | `schedule` (Mondays 06:17 UTC), `workflow_dispatch` | Runs weekly read-only settings verification across registered consumers and applies the manual GitHub-settings bootstrap a freshly-registered consumer needs: workflow permissions, required variables, the automation-bot collaborator invite, and the load-bearing `priority:high` / `priority:normal` / `priority:low` opener-routing labels. Manual dispatch is dry-run by default; execute mode performs cross-repository settings and label writes through `scripts/bootstrap_consumer_settings.py`. | ⚪ Scheduled/manual | [Bootstrap consumer runs](https://github.com/stranske/Workflows/actions/workflows/maint-83-bootstrap-consumer.yml) |
| **Maint 84 Prune Agent Stubs** (`maint-84-prune-agent-stubs.yml`, maintenance bucket) | `schedule` (Mondays 08:00 UTC), `workflow_dispatch` | Garbage-collects `agents/<agent>-<N>.md` bootstrap stubs whose issue `#N` is closed via `scripts/prune_agent_stubs.py`, preventing unbounded accumulation; dry-run by default on manual dispatch. | ⚪ Scheduled/manual | [Prune agent stubs runs](https://github.com/stranske/Workflows/actions/workflows/maint-84-prune-agent-stubs.yml) |
| **Maint 85 Keepalive Durability Export** (`maint-85-keepalive-durability-export.yml`, maintenance bucket) | `schedule` (Mondays 08:30 UTC, before Maint 80 at 09:00), `workflow_dispatch` | Classifies merged keepalive PRs after a grace period and emits Workflows-owned `langsmith-fleet/v1` durability records for Orchestrator outcome ingest. | ⚪ Scheduled/manual | [Keepalive durability export runs](https://github.com/stranske/Workflows/actions/workflows/maint-85-keepalive-durability-export.yml) |
| **Maint 60 Release** (`maint-60-release.yml`, maintenance bucket) | `push` (tags `v*`) | Move the floating `v1` tag to each new `v1.x` tag (release-please writes the release). | ⚪ Tag-triggered | [Release workflow runs](https://github.com/stranske/Workflows/actions/workflows/maint-60-release.yml) |
| **Maint 61 Release Please** (`maint-61-release-please.yml`, maintenance bucket) | `push` (`main`) | Open or update the release-please Release PR from Conventional Commits using the manifest seeded at `1.1.2`; merges create changelog updates, tags, and GitHub releases. | ⚪ Automatic on main | [Release Please runs](https://github.com/stranske/Workflows/actions/workflows/maint-61-release-please.yml) |
| **Agents Guard** (`agents-guard.yml`, agents bucket) | `pull_request` (`opened`, `reopened`, `synchronize`, `ready_for_review`); `pull_request_target` (`labeled`, `unlabeled`) when the PR carries a trusted registry routing label from `.github/agents/registry.yml` (protected-file authorization labels such as `agents:allow-change` do not start evaluation unless a routing label is also present); `workflow_run` (Agents Keepalive Loop completed) | Evaluate protected-file policy on eligible events. Inspect failures for missing policy requirements or trusted registry evidence. | Policy status **`Health 45 Agents Guard / guard`** | [Agents Guard run history](https://github.com/stranske/Workflows/actions/workflows/agents-guard.yml) |
| **Agents Issue Format Guard** (`agents-issue-format-guard.yml`, agents bucket) | `issues`, `workflow_dispatch` | Validates non-exempt issues against `AGENT_ISSUE_FORMAT` and dispatches `agents-issue-optimizer.yml` format passes within a bounded retry budget. | ⚪ Event-driven | [Issue format guard runs](https://github.com/stranske/Workflows/actions/workflows/agents-issue-format-guard.yml) |
| **Agents Issue Optimizer** (`agents-issue-optimizer.yml`, agents bucket) | `issues` (labeled), `workflow_dispatch` | Runs issue `analyze`, `apply`, or `format` passes for `agents:optimize`, `agents:apply-suggestions`, and `agents:format`. | ⚪ Event-driven | [Issue optimizer runs](https://github.com/stranske/Workflows/actions/workflows/agents-issue-optimizer.yml) |
| **Duplicate Detection** (`agents-dedup.yml`, agents bucket) | `issues` (`opened`) | Detects duplicate issues using semantic similarity analysis and posts findings as a comment. | ⚪ Event-driven | [Duplicate detection runs](https://github.com/stranske/Workflows/actions/workflows/agents-dedup.yml) |
| **Agents Verify to Issue v2** (`agents-verify-to-issue-v2.yml`, agents bucket) | `pull_request_target` (labeled `verify:create-issue`) | Enhanced follow-up issue creation using LangChain LLM for multi-round analysis. | ⚪ Event-driven | [Verify-to-issue v2 runs](https://github.com/stranske/Workflows/actions/workflows/agents-verify-to-issue-v2.yml) |
| **Agents Verify to New PR** (`agents-verify-to-new-pr.yml`, agents bucket) | `pull_request_target` (labeled `verify:create-new-pr`), `workflow_dispatch` | Record an eligible follow-up issue from retained verification feedback or collect an authenticated correction request on explicit dispatch. The shared opener owns admission. | ⚪ Event-driven | [Verify-to-new-pr runs](https://github.com/stranske/Workflows/actions/workflows/agents-verify-to-new-pr.yml) |
| **Agents Bot Comment Handler** (`agents-bot-comment-handler.yml`, agents bucket) | `pull_request` (labeled), `workflow_run` (Gate, `completed`), `workflow_dispatch` | Dispatch the reusable bot-comment handler to resolve automated review comments after Gate or manual triggers. | ⚪ Event-driven | [Bot comment handler runs](https://github.com/stranske/Workflows/actions/workflows/agents-bot-comment-handler.yml) |
| **Agents Verifier** (`agents-verifier.yml`, agents bucket) | `pull_request_target` (labeled `verify:*`), `workflow_dispatch` | Build acceptance-context prompt (PR + linked issues), execute the requested verifier mode (`checkbox`, `evaluate`, or `compare`), and post a verdict; follow-up issues remain label-triggered via `verify:create-issue` / `verify:create-new-pr`. | ⚪ Event-driven / manual | [Agents verifier runs](https://github.com/stranske/Workflows/actions/workflows/agents-verifier.yml) |
| **agents-weekly-metrics** (`agents-weekly-metrics.yml`, agents bucket) | `schedule` (weekly), `workflow_dispatch` | Aggregate agent metrics (keepalive, autofix, verifier) and generate markdown summary. | ⚪ Scheduled weekly | [Weekly metrics runs](https://github.com/stranske/Workflows/actions/workflows/agents-weekly-metrics.yml) |
| **Agents Model Profile Trial** (`agents-model-profile-trial.yml`, agents bucket) | `workflow_dispatch` | Dispatch exactly one pinned, read-only Astra/Sol/Terra/Luna instrumentation arm with a frozen packet/source identity. | ⚪ Manual canary | [Model profile trial runs](https://github.com/stranske/Workflows/actions/workflows/agents-model-profile-trial.yml) |
| **Agents 63 Issue Intake** (`agents-63-issue-intake.yml`, agents bucket) | `issues`, `workflow_call`, `workflow_dispatch` | Evaluates eligible issue events for the issue bridge and handles ChatGPT imports through the shared normalization pipeline. | ⚪ Automation intake | [Issue intake runs](https://github.com/stranske/Workflows/actions/workflows/agents-63-issue-intake.yml) |
| **Agents 64 Verify Agent Assignment** (`agents-64-verify-agent-assignment.yml`, agents bucket) | `workflow_call`, `workflow_dispatch` | Inspect one issue's routing labels and assignees and report the result. | ⚪ Reusable/manual | [Agents 64 audit history](https://github.com/stranske/Workflows/actions/workflows/agents-64-verify-agent-assignment.yml) |
| **Agents 66 Moderate Connector Comments** (`agents-moderate-connector.yml`, agents bucket) | `issue_comment` (`created`) | Guard connector-authored comments on PR threads using allow/deny lists and optional debug labelling. | ⚪ Event-driven | [Moderation workflow runs](https://github.com/stranske/Workflows/actions/workflows/agents-moderate-connector.yml) |
| **CI Autofix Loop** (`autofix.yml`, agents bucket) | `workflow_run`, `pull_request_target` (`labeled`) | Apply formatting fixes to eligible same-repository PRs after a relevant lint failure, or when `autofix` or `autofix:clean` is applied. | ⚪ Triggered by Gate failures / label | [Autofix workflow runs](https://github.com/stranske/Workflows/actions/workflows/autofix.yml) |
| **Reusable Python CI** (`reusable-10-ci-python.yml`, error-checking bucket) | `workflow_call`, `workflow_dispatch` | Provide shared lint/type/test matrix for Gate and manual callers. | ✅ When invoked | [Reusable Python CI runs](https://github.com/stranske/Workflows/actions/workflows/reusable-10-ci-python.yml) |
| **Reusable Node CI** (`reusable-11-ci-node.yml`, error-checking bucket) | `workflow_call`, `workflow_dispatch` | Provide shared Node.js/TypeScript lint/format/typecheck/test matrix for JS/TS callers. | ✅ When invoked | [Reusable Node CI runs](https://github.com/stranske/Workflows/actions/workflows/reusable-11-ci-node.yml) |
| **Reusable Docker CI** (`reusable-12-ci-docker.yml`, error-checking bucket) | `workflow_call` | Build and smoke-test container images. | ✅ When invoked | [Reusable Docker runs](https://github.com/stranske/Workflows/actions/workflows/reusable-12-ci-docker.yml) |
| **Reusable Cross-Repo Smoke** (`reusable-13-cross-repo-smoke.yml`, error-checking bucket) | `workflow_call` | Check out host repository plus a pinned dependency ref and run a caller-supplied cross-repo smoke command. | ✅ When invoked | [Reusable Cross-Repo Smoke runs](https://github.com/stranske/Workflows/actions/workflows/reusable-13-cross-repo-smoke.yml) |
| **Reusable Autofix** (`reusable-18-autofix.yml`, error-checking bucket) | `workflow_call` | Centralise formatter + fixer execution. | ✅ When invoked | [Reusable Autofix runs](https://github.com/stranske/Workflows/actions/workflows/reusable-18-autofix.yml) |
| **Reusable Dependency Repair Contract** (`reusable-19-dependency-repair-contract.yml`, error-checking bucket) | `workflow_call` | Validate dependency repair provenance without executing pull-request code. | ✅ When invoked | [Dependency repair contract runs](https://github.com/stranske/Workflows/actions/workflows/reusable-19-dependency-repair-contract.yml) |
| **Reusable Model Profile Trial** (`reusable-model-profile-trial.yml`, agents bucket) | `workflow_call` | Execute one immutable read-only Codex trial arm and upload a strict quarantine artifact. | ✅ When invoked | [Reusable model profile trial runs](https://github.com/stranske/Workflows/actions/workflows/reusable-model-profile-trial.yml) |
| **Maint 88 Verifier Runtime Comparison** (`maint-88-verifier-runtime-comparison.yml`, maintenance bucket) | `workflow_dispatch` | Finite #3904 baseline/candidate experiment with immutable inputs, common dependencies, explicit cold application caches, raw JUnit/coverage and source hashes. Retains ordinary Gate acceptance. | ⚪ Manual | [Comparison runs](https://github.com/stranske/Workflows/actions/workflows/maint-88-verifier-runtime-comparison.yml) |
| **Maint 89 Verifier Shadow Report** (`maint-89-verifier-shadow-report.yml`, maintenance bucket) | `schedule`, `workflow_dispatch` | The daily shadow report is off (`enabled: false` in `config/verifier_shadow.json`): scheduled runs only renew the 90-day ledger and close an open report issue. Manual dispatch with `corpus` set runs corpus trials of candidate verifier judges. Records only; no gate, no promotion. | ⚪ Scheduled/manual | [Verifier shadow report runs](https://github.com/stranske/Workflows/actions/workflows/maint-89-verifier-shadow-report.yml) |
| **Maint 90 Sync Finding Assessment** (`maint-90-sync-finding-assessment.yml`, maintenance bucket) | `schedule`, `workflow_dispatch` | Automatic producer for the Maint 71 finding-verification fallback: a sync-PR finding left unanswered past the policy window gets an independent Codex assessment plus a regression run with a negative control; a PASS is published on the durable issue and Maint 71 is dispatched with the resolution proof, anything else is handed to the owner once per finding and head. Never resolves or merges itself. | ⚪ Scheduled/manual | [Finding assessment runs](https://github.com/stranske/Workflows/actions/workflows/maint-90-sync-finding-assessment.yml) |
| [Selftest: Reusables](WORKFLOWS.md#self-test-harness) | [Triggers and modes](SELFTESTS.md#triggers) | Exercise shared CI against a consumer fixture. | ⚪ Supplemental | [Workflow runs](https://github.com/stranske/Workflows/actions/workflows/selftest-reusable-ci.yml) |

**PR body conflict guard.** `pr_body.md` is PR-specific. It must stay out of `main` and be ignored in consumer repos (`.gitignore` + `merge=ours` in `.gitattributes`). The Codex runner unstages the file before committing. If the file reaches `main`, use Maint 72 with the registered `target_repo` to preview the repair. The weekly run and the default manual run only preview. An explicit manual `dry_run=false` applies the repair directly on confirmed unprotected `main`. On protected `main` it opens a ready-for-review cleanup PR and reports its link. Follow that PR through the consumer repository's normal checks, review, and merge. Verify that `pr_body.md` is absent from the merged default and the ignore rule is present.

## Policy

- **Required checks (universal ruleset).** The default-branch ruleset requires the
  **`summary`** job context on every pull request per
  `.github/config/required-contexts.json`. That job aggregates every other Gate job,
  so requiring `summary` gates the full Gate fan-out. The same job also publishes the
  duplicate **`Gate / gate`** commit status; that duplicate is not listed in the JSON
  file and must not replace `summary` in branch protection.
- **Agents Guard (agents-surface, separate from the ruleset list).** **Health 45 Agents
  Guard / guard** is published for eligible pull requests; it is not part of the universal
  `required_contexts` list in `.github/config/required-contexts.json`. GitHub may
  surface it under **Required** when branch protection or rulesets include that
  context name.

### Required status contexts (default branch)

Keep this table handy when you need the canonical strings for reviews or branch
protection audits—it mirrors the
[Agents Workflow Protection Policy](../AGENTS_POLICY.md#required-checks-and-status-contexts)
list and references the Health 44 enforcement workflow that captures the JSON
snapshots for audit trails.

| Check | Status context | Where to verify |
| --- | --- | --- |
| **Gate summary job (ruleset)** | `summary` | [Health 44 enforcement logs](https://github.com/stranske/Workflows/actions/workflows/health-44-gate-branch-protection.yml), Checks tab → **summary** under **Required**, `.github/config/required-contexts.json`, [Policy quick reference](../AGENTS_POLICY.md#required-checks-and-status-contexts) |
| **Gate (duplicate commit status)** | `Gate / gate` | Checks tab (posted by the summary job; not a substitute for the `summary` ruleset context) |
| **Health 45 Agents Guard (agents-surface)** | `Health 45 Agents Guard / guard` | Checks tab for an eligible event, [Policy quick reference](../AGENTS_POLICY.md#required-checks-and-status-contexts) |

- **Docs-only detection.** Lives exclusively inside Gate—there is no separate
  docs-only workflow.
- **Autofix.** Follow the [Autofix routes](WORKFLOWS.md#autofix-routes) to the repair run or patch artifact.
- **Branch protection.** The default-branch ruleset must require **`summary`** only
  (see `.github/config/required-contexts.json`). Health 44 resolves the current
  default branch via the REST API and either enforces or verifies the rule (requires
  a `BRANCH_PROTECTION_TOKEN` secret with admin scope for enforcement). The Gate
  `summary` job also posts the duplicate **`Gate / gate`** commit status and a
  timeline comment; those surfaces support triage but the ruleset blocks merges on
  **`summary`**, not on the duplicate context alone. **Health 45 Agents Guard /
  guard** is enforced separately on pull requests that touch protected agents
  workflow files.
- **Code Owner reviews.** CODEOWNERS routes notifications. The Workflows main
  ruleset requires zero approvals. Health 45 separately evaluates its own
  protected-file requirements on eligible changes.
- **Types.** When mypy is pinned, run it in the pinned interpreter only to avoid
  stdlib stub drift. `reusable-10-ci-python.yml` reads the desired version from
  `pyproject.toml` and uses it as the interpreter for the single
  `typecheck-mypy` job. Ruff also runs once; pytest runs across the full matrix.
- **Automation labels.** Keep the labels used by automation available:
  `workflows`, `ci`, `devops`, `docs`, `refactor`, `enhancement`, `autofix:clean`,
  `priority:high|normal|low`, `risk:low`, `status:ready|in-progress`,
  `agents`, and `agent:codex`.

## Final topology (keep vs retire)

- **Keep.** `pr-00-gate.yml`, `maint-45-cosmetic-repair.yml`,
  the Gate summary job (inline),
  `maint-coverage-guard.yml`, Health 40/42/44,
  `agents-moderate-connector.yml`, `agents-debug-issue-event.yml`,
  `agents-guard.yml`, reusables 10/12/18, `maint-auto-lock-deps.yml`, and
  `selftest-reusable-ci.yml`.
- **Active issue routes.** [Agents 63 Issue Intake](../../.github/workflows/agents-63-issue-intake.yml)
  handles issue import and bridge events. The [shared opener and closer](../ops/LOCAL_LANES.md#lanes-overview)
  own admission, starts, and PR disposition. [Agents 64 Verify Agent Assignment](../../.github/workflows/agents-64-verify-agent-assignment.yml)
  remains available for a callable or manual audit. Health 40 Sweep runs
  [stale issue claim cleanup](#stale-issue-claim-cleanup).
- **Retired.** `pr-14-docs-only.yml`, `health-43-ci-signature-guard.yml`,
  `maint-47-check-failure-tracker.yml`, `maint-47-disable-legacy-workflows.yml`,
  the Agents 61/62 consumer wrappers, `agents-64-pr-comment-commands.yml`,
  `agents-auto-pilot.yml`, `agents-70-orchestrator.yml`,
  `reusable-16-agents.yml`, `reusable-70-orchestrator-init.yml`,
  `reusable-70-orchestrator-main.yml`, `agents-74-pr-body-writer.yml`, and the
  legacy self-test comment wrappers superseded by Gate summary publication
  and `selftest-reusable-ci.yml`.
- **Retired environment provisioning.** Maint 63 was retired in December 2025
  after environment-management requests returned HTTP 403.
  [Original workflow](https://github.com/stranske/Workflows/blob/31cf87f533482e4a01937457e66a3ee62f3ec192/.github/workflows/maint-63-ensure-environments.yml) · [Final archived revision](https://github.com/stranske/Workflows/blob/0277001ab1894663ecd736faab52a8d827bd98fe/.github/workflows/archived/maint-63-ensure-environments.yml)
  [Gate](../../.github/workflows/pr-00-gate.yml) selects `agent-high-privilege`
  when it detects workflow changes and `agent-standard` otherwise.
  [Keepalive](../../.github/workflows/agents-keepalive-loop.yml) and
  [Agents 67 Autofix Loop](../../.github/workflows/agents-autofix-loop.yml) also use these
  environments. Check the repository's environment settings for the current
  protection rules and required reviewers.

## How to change a workflow safely

1. Start with the [Agents Workflow Protection Policy](../AGENTS_POLICY.md) to
   confirm the change fits the allowlist and review the guardrails.
2. File or link the incident/maintenance issue describing the need for the
   change. Capture the risk assessment and expected blast radius in that issue.
3. For an allowlisted change, a maintainer adds `agents:allow-change` to the
   PR and records the policy context and rollback steps in its body.
4. Check the exact-head Health 45 result when the protected-file evaluation
   applies. Confirm the authorization and any separate branch rules through
   the [policy's verification procedure](../AGENTS_POLICY.md#how-to-verify-required-checks).
5. After merge, remove the label and check any [formatting or repair outcome](WORKFLOWS.md#autofix-routes).
6. Update the entry in the [workflow catalog](WORKFLOWS.md). Update this overview
   when a change affects the relationships, operator procedures or guardrails it describes.

## Verification checklist

The existing Agents Verifier caller and reusable expose a fixed `standard` or
`expanded` evidence profile for inspected input-limit recovery. Consumer callers
fingerprint that profile, and comparison input manifests retain the selected
profile and actual limits. Expanded does not weaken completeness or CI floors.

- PR checks and the default-branch ruleset both require **`summary`**.
- New pull requests list **`summary`** under **Required checks**; missing it is an
  incident that requires running the branch-protection playbook.
- The duplicate **`Gate / gate`** commit status may also appear (posted by the summary
  job); verify it is not the only configured ruleset requirement.
- On an eligible event, inspect the exact-head Health 45 result against the
  [protected-file policy](../AGENTS_POLICY.md#how-to-verify-required-checks).
- Maintainers can point to the most recent [Workflow System Overview](../ci/WORKFLOW_SYSTEM.md) update in pull-request history, demonstrating that contributors can discover the guardrails without escalation.
- Gate runs and passes on docs-only PRs; the **`summary`** job reports success and
  satisfies the ruleset requirement.
- The Health 40 self-check and Health 44 confirm the effective default-branch ruleset requires
  **`summary`** (per `.github/config/required-contexts.json`).
- Gate publishes the consolidated summary. Find formatter commits and artifacts in the [Autofix caller](WORKFLOWS.md#autofix-routes).

### Required vs informational checks on `main`

| Context | What to inspect |
| --- | --- |
| `summary` | Gate’s aggregate job. The effective Workflows main ruleset requires this context. |
| `Gate / gate` | Compatibility status posted by the Gate summary job. |
| `Health 45 Agents Guard / guard` | On an eligible event, read the protected-file policy result for the exact head. A skip or absent status gives no Guard verdict. |

#### UI reference: verifying new pull requests

Open the PR's **Checks** tab. Locate `summary` under **Required**. For a
protected-file edit, open the selected Guard job and check which rule it
evaluated. Fork status publication is a separate trusted workflow.

### How to verify required checks

Read the effective rules for `main` with `gh api repos/stranske/Workflows/rules/branches/main`.
Compare the `required_status_checks` rule with
[`required-contexts.json`](../../.github/config/required-contexts.json).
The [policy verification procedure](../AGENTS_POLICY.md#how-to-verify-required-checks)
also covers a skipped Guard evaluation and a Health 44 run without an artifact.

## Branch protection playbook

Use the [Agents Workflow Protection Policy](../AGENTS_POLICY.md#how-to-verify-required-checks)
for the operator commands and expected contexts. Preserve the single required
`summary` context when repairing the Workflows main ruleset. Read its strictness
and PR approval settings from the same effective rules. The presence of a Guard
result in the Checks tab shows that an event was evaluated.

### Recovery scenarios

- **Required check missing.** Check the effective rules and the Gate summary for
  the current PR head. Inspect Health 44’s job and any uploaded evidence using the
  [policy procedure](../AGENTS_POLICY.md#how-to-verify-required-checks).
- **Gate summary missing or stale.** Open the originating Gate run and re-run its
  failed jobs to regenerate the summary. Confirm the new attempt and head in the PR.
- **Guard status missing.** Check the event, its eligibility, and the publisher
  for the current head. Inspect the [trusted fork Guard publisher](../../.github/workflows/agents-guard-fork-status.yml) for a fork PR.

### Verifier corpus provenance

The reusable verifier publishes `verifier-corpus-decision/v1` beside comparison
reports using the exact PR head and evaluated target captured in its context.
Maint 79 joins this bot-published evidence (run/attempt and report URL included)
to current merged-PR outcomes; missing identities and clean merges with NON_PASS
decisions cannot create PASS benchmark cases. Staging-only PRs do not change
approval metrics. See `docs/MODEL_SELECTION_POLICY.md` for the evidence contract.

The harvester's own recurring PR is not input evidence. `source_context.js`
recognizes it only when the head branch is `verifier-corpus-harvest/auto`, both
repositories are `stranske/Workflows`, and the `automation` plus
`model-selection` labels are present. `agents_verifier_context.js` then exits
before CI polling or issue-acceptance collection, preventing a self-review loop
and preventing the historical design link in the PR body from becoming a
closing-issue claim.
# Fork Gate status publication

`.github/workflows/pr-00-gate-fork-status.yml` is the trusted default-branch
publisher for the duplicate `Gate / gate` commit status on fork pull requests
while the ruleset requires **`summary`**. It binds
the Gate run to the current PR head and latest run attempt, rejects changes to
the Gate control surface, and treats every non-explicit-success outcome as
blocking. The full threat model, live context audit, staged consumer rollout,
and rollback contract are in
[`docs/keepalive/FORK_GATE_STATUS_PUBLICATION.md`](../keepalive/FORK_GATE_STATUS_PUBLICATION.md).


### Maint46 issue and snapshot lifecycle

The summary-recovery early exit does not gate the independent `failure-tracker`
job. That job owns `issues: write`, executes trusted base helpers, validates the
monitored Gate run/attempt/current PR head and paginated job evidence, then
tracks failure or recovery and uploads `artifacts/ci_failures_snapshot.json`.
The [tracker contract](../ci-failure-tracker.md) documents replay and receipt limits.
