# Post-merge hosted runner evidence for #6144 / PR #6322

Collected for [Workflows #6318](https://github.com/stranske/Workflows/issues/6318) after [#6322](https://github.com/stranske/Workflows/pull/6322) merged the shared runner refactor for [#6144](https://github.com/stranske/Workflows/issues/6144).

## Merge anchor (#6322)

| Field | Value |
| --- | --- |
| Merge commit | `c036bc7a5815be860bab299adfed2624ae36b043` |
| Merge timestamp (GitHub) | `2026-12-27T05:20:22Z` |
| `origin/main` at collection | `6d42d8ad17a20ad0093c8b1d9c79fdc8e6f9681f` (after `git fetch origin main`, collected `2026-12-27T07:55:25Z`) |
| Merge is ancestor of `origin/main` | yes (`git merge-base --is-ancestor c036bc7a5815be860bab299adfed2624ae36b043 origin/main`) |

Refactored reusables (post-merge at `@main`): `.github/workflows/reusable-cursor-run.yml`, `.github/workflows/reusable-gemini-run.yml`, `.github/workflows/reusable-muse-run.yml`.

Follow-up tracking: [#6318](https://github.com/stranske/Workflows/issues/6318).

## A3 — hosted rounds (Cursor, Gemini, Muse)

Parent workflow for keepalive rounds: `.github/workflows/agents-keepalive-loop.yml` (`workflow_call` targets the three reusables at `@main`, lines ~1131–1224).

Method: `gh run list -R stranske/Workflows -w agents-keepalive-loop.yml`, then `gh api repos/stranske/Workflows/actions/runs/<run_id>/jobs` for job names `Keepalive next task (<agent>)` and conclusions. Successful child jobs show reusable-runner steps such as `Checkout Workflows run-base action` (post-#6322 shared base).

### Cursor — `reusable-cursor-run.yml`

| Field | Value |
| --- | --- |
| Parent run | [52069685690](https://github.com/stranske/Workflows/actions/runs/52069685690) (`keepalive-dispatch/v2 ordinary pr=6263`) |
| `headSha` | `6d42d8ad17a20ad0093c8b1d9c79fdc8e6f9681f` (descendant of merge SHA) |
| Job | `Keepalive next task (Cursor) / Cursor (keepalive)` — **success** (`created_at` `2026-12-27T06:36:58Z`, after merge) |
| Hosted execution | Job executed steps (not `skipped`); artifacts include `cursor-output-6263` |
| Backing reusable | Parent job `run-cursor` calls `stranske/Workflows/.github/workflows/reusable-cursor-run.yml@main` |

### Gemini — `reusable-gemini-run.yml`

| Field | Value |
| --- | --- |
| Parent run | [52073713839](https://github.com/stranske/Workflows/actions/runs/52073713839) (`keepalive-gate/v1 … pr=6327`) |
| `headSha` | `6d42d8ad17a20ad0093c8b1d9c79fdc8e6f9681f` |
| Job | `Keepalive next task (Gemini) / Gemini (keepalive)` — **success** (`created_at` `2026-12-27T07:17:06Z`, after merge) |
| Hosted execution | Job executed steps (not `skipped`); includes `Checkout Workflows run-base action` |
| Backing reusable | Parent job `run-gemini` calls `stranske/Workflows/.github/workflows/reusable-gemini-run.yml@main` |

### Muse — `reusable-muse-run.yml`

**Status: not yet recorded (A3 incomplete for Muse).**

| Observation | Detail |
| --- | --- |
| Post-merge scan | No successful `Keepalive next task (Muse)` job on `stranske/Workflows` with `created_at` after `2026-12-27T05:20:22Z` in the first ~150 `agents-keepalive-loop.yml` runs or ~200 `agents-autofix-loop.yml` runs through `2026-12-27T07:55:25Z`. |
| Fleet context | No open PR on `stranske/Workflows` carried `agent:muse` at collection time; recent keepalive rounds on Cursor/Gemini-tagged PRs show Muse jobs **skipped**. |
| Dispatch attempt | `gh workflow run agents-keepalive-loop.yml -f pr_number=6285 -f force_retry=true` was **refused** by the orchestrator `gh` guard in this opener worktree (production `workflow_dispatch` without `--ref` is not permitted from dispatched agents). |
| Next step | Operator or sync-core dispatch of keepalive on an open `agents:keepalive` PR labeled `agent:muse`, or wait for a non-skipped Muse selection; then record run URL, job conclusion, and `headSha` here and on [#6322](https://github.com/stranske/Workflows/pull/6322). |

GitHub Actions job records were unavailable during the follow-up, so A3 still needs the
API confirmation and a successful Muse round.

Check a candidate from the repository root with
`python -m scripts.keepalive.runner_workflow_evidence cursor 52069685690`.
Use `gemini` or `muse` and the corresponding run ID for the other runners. The
checker reads the parent run and its jobs from GitHub, checks the exact reusable
revision against the merge, and requires the shared checkout and provider steps
to have succeeded.

## A4 — ten post-merge fix commits on runner YAML (churn vs 13/33 baseline)

Baseline from [#6144](https://github.com/stranske/Workflows/issues/6144): **13 of 33** fix commits (1 Aug–24 Dec 2026) touched three or more of `.github/workflows/reusable-{claude,codex,cursor,gemini,muse}-run.yml`.

| Check | Result at `2026-12-27T07:55:25Z` |
| --- | --- |
| Qualifying commits after merge | `git log --oneline c036bc7a5815be860bab299adfed2624ae36b043..origin/main -- '.github/workflows/reusable-*-run.yml'` → **0** commits |
| A4 acceptance | **Blocked** — need ≥10 commits before enumerating the first ten and counting how many touch ≥3 distinct `reusable-*-run.yml` files |

The follow-up checkout had `origin/main` at `40cd5e82422e05083ae503eedf3dea7f660d3f84`.
The merge is an ancestor of that SHA and the local snapshot shows **0** qualifying commits.
The Git metadata was read-only, so `git fetch origin main` could not refresh that snapshot.

When unblocked, use:

```bash
git log --reverse --oneline c036bc7a5815be860bab299adfed2624ae36b043..origin/main -- '.github/workflows/reusable-*-run.yml'
```

For each of the first ten SHAs: `git show --name-only --pretty=format: <sha>` and count commits touching ≥3 distinct files matching `reusable-*-run.yml`, then compare to **13/33**.
After fetching, `python -m scripts.keepalive.runner_workflow_churn` reports the
pinned main SHA and qualifying count. Once ten commits qualify, it also lists the
sample and compares its churn rate with the baseline.

## Acceptance checklist (local probes)

```bash
test -f docs/evidence/issue-6318/verification.md
grep -q 'c036bc7a5815be860bab299adfed2624ae36b043' docs/evidence/issue-6318/verification.md
MERGE=c036bc7a5815be860bab299adfed2624ae36b043; git merge-base --is-ancestor $MERGE origin/main
COMMITS=$(git log --oneline c036bc7a5815be860bab299adfed2624ae36b043..origin/main -- '.github/workflows/reusable-*-run.yml' | wc -l | tr -d ' '); test "$COMMITS" -ge 10  # blocked: 0 as of collection
```
