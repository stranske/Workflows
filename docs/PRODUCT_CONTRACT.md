# Product Contract

This is the fixed list of the core functions this repository delivers. An audit
exercises every row; a change that retires or moves a function updates its row in
the same pull request.

Each row names who uses the function, what they observe when it works, the command
or production run that shows it working, and the files that own it.
`tests/docs/test_product_contract.py` fails when an owning file no longer exists or a
row has no command or run.

This page records what the product does, not whether it currently passes. Pass and
fail results belong to audit records. Retired workflows are not listed here.

## Core functions

| Function | User | Observable result | Command or production run | Owning files |
|----------|------|-------------------|---------------------------|--------------|
| Compile the sync manifest | Maintainer | A deterministic `workflows.consumer-sync-plan/v1` plan with its copy and removal counts, or a non-zero exit naming the manifest error | `python scripts/sync_manifest_compiler.py --manifest .github/sync-manifest.yml --output-json /tmp/plan.json` | `scripts/sync_manifest_compiler.py`, `.github/sync-manifest.yml` |
| Validate a run envelope | Producer repository | A PASS or a rejection, per fixture or per envelope, against `run-contract/v1` | `python scripts/validate_run_contract.py --self-smoke --registry config/backplane_participants.json --repo stranske/Workflows`; production run: `Health 78` (`health-78-backplane-contract.yml`) | `scripts/validate_run_contract.py`, `config/backplane_participants.json`, `docs/contracts/run-contract-v1.md`, `.github/workflows/health-78-backplane-contract.yml` |
| Read the metrics and health reports | Maintainer | The weekly metrics summary on the durable tracker issue and the health sweep results | Production runs: `gh run list --workflow agents-weekly-metrics.yml` and `gh run list --workflow health-40-sweep.yml` | `.github/workflows/agents-weekly-metrics.yml`, `.github/workflows/health-40-sweep.yml`, `scripts/aggregate_metrics.py`, `docs/metrics-user-guide.md` |
| Receive and run a sync delivery | Consumer repository | A sync pull request in the consumer that carries the managed files and is merged by the sync merge workflow | Production runs: `gh run list --workflow maint-68-sync-consumer-repos.yml`, `gh run list --workflow maint-71-merge-sync-prs.yml`, `gh run list --workflow maint-82-sync-dependency-campaign.yml` | `.github/workflows/maint-68-sync-consumer-repos.yml`, `.github/workflows/maint-71-merge-sync-prs.yml`, `.github/workflows/maint-82-sync-dependency-campaign.yml`, `.github/sync-manifest.yml` |
| Receive the Gate verdict | Pull request author | A `Gate / gate` check on the pull request head with a pass or fail summary | Production run: `gh run list --workflow pr-00-gate.yml` | `.github/workflows/pr-00-gate.yml`, `templates/consumer-repo/.github/workflows/pr-00-gate.yml`, `.github/workflows/reusable-10-ci-python.yml` |
| Take an agent PR to completion with keepalive | Agent PR | Keepalive rounds on the PR until its tasks are checked and the PR is ready to merge, with a status comment per round | Production run: `gh run list --workflow agents-keepalive-loop.yml` | `.github/workflows/agents-keepalive-loop.yml`, `.github/scripts/keepalive_loop.js`, `docs/keepalive/Agents.md` |
| Give a merged PR a verifier verdict | Maintainer of a merged PR | A PASS, CONCERNS or FAIL verdict comment on the merged PR after a `verify:*` label | Production run: `gh run list --workflow agents-verifier.yml` | `.github/workflows/agents-verifier.yml`, `.github/workflows/reusable-agents-verifier.yml`, `scripts/langchain/pr_verifier.py`, `templates/consumer-repo/.github/workflows/agents-verifier.yml` |
| Repair a failed check with autofix | Pull request author | An autofix commit on the PR branch, or a comment explaining why no fix was applied | Production run: `gh run list --workflow autofix.yml` | `.github/workflows/autofix.yml`, `.github/workflows/reusable-18-autofix.yml`, `templates/consumer-repo/.github/workflows/autofix.yml` |
| Check an issue against the agent format | Issue author | A Markdown report of missing or invalid sections, exit 0 when the issue is in format | `python .github/scripts/issue_format.py <issue-body.md>`; production run: `gh run list --workflow agents-issue-format-guard.yml` | `.github/scripts/issue_format.py`, `.github/workflows/agents-issue-format-guard.yml`, `templates/consumer-repo/.github/workflows/agents-issue-format-guard.yml` |
| Receive interop pin updates | Reader repository | A pull request in the reader repository that refreshes its upstream fixture pins | Production run: `gh run list --workflow maint-94-interop-refresh-pins.yml` | `.github/workflows/maint-94-interop-refresh-pins.yml`, `templates/consumer-repo/.github/workflows/maint-94-interop-refresh-pins.yml` |
| Add a new consumer | Maintainer | The new repository's settings and secrets applied and verified, and the repository included in the next sync | `python scripts/bootstrap_consumer_settings.py --repo <owner/name> --verify`; production run: `gh run list --workflow maint-83-bootstrap-consumer.yml` | `scripts/bootstrap_consumer_settings.py`, `scripts/list_registered_consumer_repos.py`, `.github/workflows/maint-83-bootstrap-consumer.yml`, `docs/ops/CONSUMER_REPO_MAINTENANCE.md` |
