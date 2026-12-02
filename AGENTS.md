# AGENTS.md - Workflows Repository Context

> Read this before changing workflows, templates, or consumer sync behavior.

## Working Stance — Critical Evaluator (read first)

Your job is correct judgment, not agreement. Evaluate claims, designs, and instructions on the merits before agreeing — including the orchestrator's and the user's. When something is wrong, weaker than an alternative, or missing, say so plainly and lead with the strongest objection. Separate "this is correct" from "I'll do as asked." State your confidence and what would change your mind; flag what you are unsure of. Do not soften a real problem to be agreeable, and do not manufacture disagreement to seem rigorous — calibrated dissent, not maximal.

## Repository Role

This repository is the source of truth for:

- Reusable workflows in `.github/workflows/reusable-*.yml`
- First-party orchestration workflows used to operate and test the system
- Consumer repo templates in `templates/consumer-repo/`
- Shared scripts and composite actions used by those workflows

## Read These Docs First

Start with the current docs instead of inferring behavior from old comments:

1. [Architecture](docs/ARCHITECTURE.md) and [repository map](docs/STRUCTURE.md) - system boundaries, code ownership and where new work belongs
2. `docs/ci/WORKFLOWS.md` - authoritative inventory of active workflows
3. `docs/WORKFLOW_GUIDE.md` - workflow naming, agent routing and operator procedures
4. `docs/INTEGRATION_GUIDE.md` - consumer integration and versioning policy
5. `docs/ops/CONSUMER_REPO_MAINTENANCE.md` - sync mechanics and consumer exceptions
6. `docs/keepalive/Agents.md` and `docs/keepalive/GoalsAndPlumbing.md` - keepalive contract

## Current Consumer Defaults

- First-party consumers and the consumer templates currently reference reusable workflows with `@main`.
- Do not introduce new `@v1` guidance unless the versioning policy changes across the templates, README, integration guide, and consumer docs together.
- Consumer-managed files are defined by `.github/sync-manifest.yml`. If a consumer-facing file is not declared there, it is not centrally managed.
- `ci.yml` and `autofix-versions.env` remain repo-specific in consumer repos.
- `pr-00-gate.yml` is distributed as a create-only starting point. Consumers should stay aligned to the standard gate unless they have an explicitly documented exception.

## Pull Request Readiness Invariant

- Automation-created pull requests must be opened ready for review. Do not create drafts or convert ready pull requests back to draft.
- Draft state is not a staging, dependency, stack-order, or opener-cap control. Use explicit labels, PR-body lifecycle state, disabled auto-merge, required checks, and exact-head merge guards instead.
- Before handing off or ending work, verify every pull request created or changed by the run is open and has `isDraft=false`. Convert a pre-existing draft to ready as a recovery action.
- Do not close an otherwise valid pull request merely to free automation capacity; preserve its branch and route the real blocker or dependency explicitly.

## Sync and dependency scope

Deliver the fixed selected source/dependency payload; do not turn distribution
into an open-ended repair campaign. Apply the production-impact and incidental-
finding rules in `docs/ops/CONSUMER_REPO_MAINTENANCE.md`. Reuse shared source review,
validate consumer integration, and preserve real production and security checks.

## Editing Rules

- Changes to reusable workflows affect consumers immediately.
- Changes to consumer-facing workflows, prompts, scripts, or docs must be made in the Workflows source, not patched ad hoc in a consumer repo.
- Update `templates/consumer-repo/` and `.github/sync-manifest.yml` together when a consumer-facing file is added, removed, renamed, or re-scoped.
- If you find consumer drift that is not intentional, fix Workflows first and then align the consumer.
- If a consumer exception is necessary, document it in `docs/ops/CONSUMER_REPO_MAINTENANCE.md`.

## Keepalive And Agent Surfaces

- Keepalive, autofix, and the verifier are multi-agent surfaces. Do not hard-code provider-specific behavior where routing should come from registry/config.
- Read `docs/keepalive/Agents.md` before touching keepalive logic.
- Read `docs/guides/ADD_NEW_AGENT.md` before adding or changing agent support.
- The current consumer default entry points are `agents-issue-intake.yml`, `agents-80-pr-event-hub.yml`, `agents-81-gate-followups.yml`, `agents-verifier.yml`, `autofix.yml`, `ci.yml`, and `pr-00-gate.yml`.

## Lane Design

The local automation lanes that drive this fleet (controller seats, opener-core, closer-core, sync-core, the
local loop, holds, and the model families in `.github/agents/model-table.json`) are described in the owner's lane
design document, `Audits/closer-lane-2026-11/design/lane-design.html` (+ `.pdf`) in the owner's workspace, and
summarised in `stranske/Orchestrator` `ARCHITECTURE.md` (external-boundary section). This repo is their system of
record on GitHub: keepalive, Gate, runner receipts, and Maint 68/71/82 for sync.

## Optional GitNexus Context

- GitNexus is an optional local MCP/indexing layer for cross-repo search and impact checks. Read `docs/ops/GITNEXUS.md` before changing its setup.
- Use GitNexus opportunistically for workflow/template drift, reusable workflow blast-radius checks, and Workflows-vs-consumer ownership questions when the MCP server is available and indexes are fresh.
- Treat `.gitnexus/` and `~/.gitnexus/` as local derived cache. Do not commit indexes or make CI, remote workflows, or correctness depend on GitNexus output.
- `Template` is part of the canonical GitNexus fleet because new repos are cloned from it. `Workflows-steward` is a load-bearing linked worktree for repo-review outputs; keep it ignored by GitNexus indexing, but arrange it as detached HEAD at `origin/main` so it does not lock the canonical clone's `main` branch. See `docs/ops/LOCAL_LANES.md`.
- If GitNexus is unavailable or stale, continue with normal `rg`, git, and test-based repository exploration.

## Workflow PR Checklist

1. Start with the [repository map](docs/STRUCTURE.md). Choose the owner of the behavior and look for an existing workflow or helper in that family before adding a file. The [architecture](docs/ARCHITECTURE.md) distinguishes a shared reusable workflow from a distributed wrapper and a receiver-owned check.
2. Update the docs that define the changed contract.
3. If consumers are affected, update the template files and the sync manifest in the same PR.
4. For an Actions change, check the [WFv1 naming scheme](docs/WORKFLOW_GUIDE.md#wfv1-naming-scheme) and [dependency map](docs/ci/WORKFLOW_SYSTEM.md#topology-at-a-glance). Trace filename callers, display-name listeners, required check contexts and receiver-specific wrappers. Run `python -m pytest tests/workflows/test_workflow_naming.py tests/docs/test_workflow_source_docs.py tests/docs/test_workflow_catalog_consumer_defaults.py`. Update the catalog when an identity or purpose changes and the map when a handoff changes.
5. If consumer templates changed, trigger sync and use the merge workflow for resulting sync PRs.

## Agent-Specific Note

This file is the agent-generic contract. Keep it materially aligned with `CLAUDE.md`; differences between the two should only be agent-specific execution notes, not different repository rules.

<!-- BEGIN orch-playbook -->
<!-- exported by repo_knowledge.py; owner: Orchestrator; freshness owner: keepalive -->

## Orchestrator Repo Playbook (stranske/Workflows)

- Summary: Shared automation source for the fleet; workflow changes usually need docs and registry surfaces.

### Definition Of Done

- For a workflow addition or rename, update the authoritative roster in `docs/ci/WORKFLOWS.md` and the expected name in the workflow naming tests. Run the naming and catalog tests. Update `docs/ci/WORKFLOW_SYSTEM.md` only when workflow relationships, operator procedures, or guardrails change.
- Consumer-facing files usually need sync-manifest/template coverage, not just the root copy.
- Route-weight codemod/refactor issues must produce the requested code or test change for the closer lane to validate; campaign plans, backfill plans, or analysis artifacts are not completion unless the issue explicitly asks for them. (tasks: codemod)
- Epic or cross-repo documentation issues must create the named Markdown artifact at the requested path; dry-run rollout JSON or execution plans alone do not satisfy documentation acceptance criteria. (tasks: epic, cross_repo)

### Validation

- Run the narrow workflow/template tests named by the touched surface; include the command/result in the PR body.
- For testgen issues, target the issue's named test file and source surface first; adjacent helper tests or generated gate artifacts are not a substitute for the requested coverage. (tasks: testgen)

<!-- END orch-playbook -->
