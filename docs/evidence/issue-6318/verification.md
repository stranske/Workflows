# Post-merge hosted runner evidence for #6144 / PR #6322

Collected for [Workflows #6318](https://github.com/stranske/Workflows/issues/6318) after [#6322](https://github.com/stranske/Workflows/pull/6322) merged the shared runner refactor for [#6144](https://github.com/stranske/Workflows/issues/6144).

## Merge anchor (#6322)

| Field | Value |
| --- | --- |
| Merge commit | `c036bc7a5815be860bab299adfed2624ae36b043` |
| Merge timestamp (GitHub) | `2026-12-27T05:20:22Z` |
| Initial `origin/main` at collection | `6d42d8ad17a20ad0093c8b1d9c79fdc8e6f9681f` (collected `2026-12-27T07:55:25Z`) |
| Latest `origin/main` (complete checkout) | `8096a6daea037d38b102a8d1573b59738939527b` (after `git fetch origin main`, non-shallow) |
| Merge is ancestor of `origin/main` | yes (`git merge-base --is-ancestor c036bc7a5815be860bab299adfed2624ae36b043 origin/main`) |

Refactored reusables (post-merge at `@main`): `.github/workflows/reusable-cursor-run.yml`, `.github/workflows/reusable-gemini-run.yml`, `.github/workflows/reusable-muse-run.yml`.

Follow-up tracking: [#6318](https://github.com/stranske/Workflows/issues/6318) (keep open until A3 and A4 are complete; PR [#6339](https://github.com/stranske/Workflows/pull/6339) carried `Closes #6318` and closed `#6318` early, so remaining A3/A4 work moved to [#6391](https://github.com/stranske/Workflows/issues/6391) — enforce readiness with `python -m scripts.keepalive.runner_workflow_evidence closure` before using a closing keyword).

## A3 — hosted rounds (Cursor, Gemini, Muse)

Parent workflow for keepalive rounds: `.github/workflows/agents-keepalive-loop.yml` (`workflow_call` targets the three reusables at `@main`, lines ~1131–1224); autofix rounds may also use `.github/workflows/agents-autofix-loop.yml`.

Method: verify each candidate with `python -m scripts.keepalive.runner_workflow_evidence <agent> [<run_id>]` from the repository root. The collector reads the parent run, its attempt-bound jobs (`repos/stranske/Workflows/actions/runs/<run_id>/jobs`), and the selected job's log (`repos/stranske/Workflows/actions/jobs/<job_id>/logs`). It requires:

- timezone-aware timestamps with parent `created_at` after `2026-12-27T05:20:22Z` and actual `job_created_at` falling between parent `created_at` and `job_started_at`;
- parent `head_sha` and the resolved reusable workflow revision descending from `c036bc7a5815be860bab299adfed2624ae36b043`;
- `Checkout Workflows run-base action`, `Run <Agent>`, and `Commit and push changes` succeeding; and
- a runtime push receipt (`##[notice]Push succeeded (SHA: <40-hex>)`) emitted by `Commit and push changes` for that exact job and attempt, distinct from the parent run's input `head_sha` (echoed script text and step success alone are never accepted). Known no-change rounds are rejected as ineligible; unavailable logs or missing receipts are reported as unknown.

### Cursor — `reusable-cursor-run.yml`

**Status: verified (push receipt confirmed by collector).**

| Field | Value |
| --- | --- |
| Parent run | [52069685690](https://github.com/stranske/Workflows/actions/runs/52069685690) (`keepalive-dispatch/v2 ordinary pr=6263`, attempt `1`, parent `created_at` `2026-12-27T06:35:28Z`) |
| Parent `headSha` | `6d42d8ad17a20ad0093c8b1d9c79fdc8e6f9681f` (descendant of merge SHA) |
| Job | `Keepalive next task (Cursor) / Cursor (keepalive)` (job ID `161001861775`) — **success** (`job_created_at` `2026-12-27T06:36:53Z`, `job_started_at` `2026-12-27T06:36:58Z`, both after merge) |
| Pushed commit SHA | `1878fc462519f3121f44a1070cf5b0ad0cbce76b` (runtime log receipt `##[notice]Push succeeded (SHA: 1878fc462519f3121f44a1070cf5b0ad0cbce76b)` pushed to `cursor/issue-6258` for PR #6263) |
| Hosted execution | `Checkout Workflows run-base action`, `Run Cursor`, and `Commit and push changes` all succeeded; artifacts include `cursor-output-6263` |
| Backing reusable | `stranske/Workflows/.github/workflows/reusable-cursor-run.yml@main` at `6d42d8ad17a20ad0093c8b1d9c79fdc8e6f9681f` |

### Gemini — `reusable-gemini-run.yml`

**Status: push receipt pending (A3 incomplete for Gemini).**

| Field | Value |
| --- | --- |
| Parent run | [52073713839](https://github.com/stranske/Workflows/actions/runs/52073713839) (`keepalive-gate/v1 … pr=6327`, attempt `1`, parent `created_at` `2026-12-27T07:14:34Z`) |
| Parent `headSha` | `6d42d8ad17a20ad0093c8b1d9c79fdc8e6f9681f` (descendant of merge SHA) |
| Job | `Keepalive next task (Gemini) / Gemini (keepalive)` (job ID `161014912748`) — **success** (`job_created_at` `2026-12-27T07:16:52Z`, `job_started_at` `2026-12-27T07:17:06Z`, both after merge) |
| Pushed commit SHA | **Pending** — job `161014912748` completed as a no-change round (`##[notice]No non-artifact changes to commit after filtering.`) and pushed no commit; `runner_workflow_evidence.py gemini 52073713839` rejects it (`The runner round completed without pushing a commit`). |
| Hosted execution | Job executed `Checkout Workflows run-base action`, `Run Gemini`, and `Commit and push changes`, but did not produce a pushed commit. |
| Backing reusable | `stranske/Workflows/.github/workflows/reusable-gemini-run.yml@main` at `6d42d8ad17a20ad0093c8b1d9c79fdc8e6f9681f` |
| Next step | Collect a post-merge hosted Gemini round whose job log contains a verified runtime push receipt, then record its run URL, exact job creation time, and pushed commit SHA here and on [#6322](https://github.com/stranske/Workflows/pull/6322). |

### Muse — `reusable-muse-run.yml`

**Status: pending (A3 incomplete for Muse).**

| Observation | Detail |
| --- | --- |
| Post-merge scan | No successful `Keepalive next task (Muse)` job on `stranske/Workflows` with `created_at` after `2026-12-27T05:20:22Z` and a verified push receipt recorded yet. |
| Fleet context | No open PR on `stranske/Workflows` carried `agent:muse` at initial collection time; recent keepalive rounds on Cursor/Gemini-tagged PRs show Muse jobs **skipped**. |
| Dispatch attempt | `gh workflow run agents-keepalive-loop.yml -f pr_number=6285 -f force_retry=true` was **refused** by the orchestrator `gh` guard in the opener worktree (production `workflow_dispatch` without `--ref` is not permitted from dispatched agents). |
| Next step | Operator or sync-core dispatch of keepalive on an open `agents:keepalive` PR labeled `agent:muse`, or wait for a non-skipped Muse round that pushes a commit; then confirm with `python -m scripts.keepalive.runner_workflow_evidence muse <run_id>` and record run URL, job creation time, parent `headSha`, and pushed commit SHA here and on [#6322](https://github.com/stranske/Workflows/pull/6322). |

Re-verify a candidate from the repository root with:

```bash
python -m scripts.keepalive.runner_workflow_evidence cursor 52069685690
```

Use `gemini` or `muse` and the corresponding run ID (or omit `<run_id>` to search) once production push receipts exist.

## A4 — ten post-merge fix commits on runner YAML (churn vs 13/33 baseline)

Baseline from [#6144](https://github.com/stranske/Workflows/issues/6144): **13 of 33** fix commits (1 Aug–24 Dec 2026) touched three or more of `.github/workflows/reusable-{claude,codex,cursor,gemini,muse}-run.yml`.

| Check | Result at latest complete checkout (`8096a6daea037d38b102a8d1573b59738939527b`) |
| --- | --- |
| Complete history check | `git rev-parse --is-shallow-repository` → `false` |
| Qualifying commits after merge | `git log --oneline c036bc7a5815be860bab299adfed2624ae36b043..origin/main -- '.github/workflows/reusable-*-run.yml'` → **0** commits |
| A4 acceptance | **Pending** — need ≥10 qualifying commits on `main` after `#6322` before enumerating the first ten and counting how many touch ≥3 distinct `reusable-*-run.yml` files |

When unblocked, run from a complete (non-shallow) checkout after `git fetch origin main`:

```bash
git log --reverse --oneline c036bc7a5815be860bab299adfed2624ae36b043..origin/main -- '.github/workflows/reusable-*-run.yml'
```

To enumerate changed paths per sampled commit without dropping clean merge commits whose parents touched different runner workflows, compare sampled merges explicitly against their first parent (`git show --diff-merges=first-parent --name-only --format= -z <sha>`), count how many of the first ten qualifying commits touch ≥3 distinct files matching `reusable-*-run.yml`, and compare to **13/33**.

Running `python -m scripts.keepalive.runner_workflow_churn` enforces complete (non-shallow) history before walking `git log`, preserves the literal `git log --reverse` sample rule above, uses `--diff-merges=first-parent` when listing touched paths, and compares the ten-commit churn rate against the **13/33** baseline once ten commits qualify.

## Acceptance checklist (local probes)

```bash
test -f docs/evidence/issue-6318/verification.md
grep -q 'c036bc7a5815be860bab299adfed2624ae36b043' docs/evidence/issue-6318/verification.md
MERGE=c036bc7a5815be860bab299adfed2624ae36b043; git merge-base --is-ancestor $MERGE origin/main
COMMITS=$(git log --oneline c036bc7a5815be860bab299adfed2624ae36b043..origin/main -- '.github/workflows/reusable-*-run.yml' | wc -l | tr -d ' '); test "$COMMITS" -ge 10  # pending: 0 as of collection
python -m scripts.keepalive.runner_workflow_evidence closure --cursor-run-id 52069685690 --gemini-run-id 52073713839  # exits non-zero while A3 or A4 is incomplete
```
