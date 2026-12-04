# Issue #5669 acceptance evidence for Workflows #5655

Collected at the timestamps recorded in
[`acceptance_evidence.json`](../../../tests/fixtures/issue_5669/acceptance_evidence.json).

## Source fix

- [PR #5657](https://github.com/stranske/Workflows/pull/5657) merged at
  `2026-12-03T08:05:09Z` as `41a38b415c31e013220c263fbd2f8336efc5c383`.

## Task replay

### Exact-source pytest

- Command: `python3 -m pytest -q tests/` on a checkout whose merge base includes
  the #5657 merge commit.
- Local full-suite attempt:
  [`pytest-local-full-attempt.log`](../../evidence/issue-5669/pytest-local-full-attempt.log)
  (28 failures on this macOS validation venv at collection time).
- Regression slice for #5657:
  [`pytest-tracked-variable-regression.log`](../../evidence/issue-5669/pytest-tracked-variable-regression.log)
- Gate also recorded a green **Python Tests** job on the #5657 merge path
  ([run 47042204570](https://github.com/stranske/Workflows/actions/runs/47042204570)).

### Maint 68 delivery record

- Preview run
  [47067835918](https://github.com/stranske/Workflows/actions/runs/47067835918)
  compiled a plan at source `41a38b415c31e013220c263fbd2f8336efc5c383` with
  `docs/contracts/tracked-variable-v1.md` in the
  `stranske/Portable-Alpha-Extension-Model` prospective diff (`dry=true`).
- Consumer PR
  [Portable-Alpha-Extension-Model#2569](https://github.com/stranske/Portable-Alpha-Extension-Model/pull/2569)
  head remained `d6979b7fb76d4b74b2566db150e438a28fa6cbb5` at collection, still
  rendering the legacy relative Validation section.

### Maint 71 report and #5655 comments

- Two successful
  [`maint-71-merge-sync-prs.yml`](https://github.com/stranske/Workflows/actions/workflows/maint-71-merge-sync-prs.yml)
  runs completed after the merge (`47190319362`, `47192676623`) but their reports
  did not include Portable-Alpha-Extension-Model#2569.
- The last completed report that still bound #2569 was
  [47041117724](https://github.com/stranske/Workflows/actions/runs/47041117724)
  (before merge); it listed review thread
  [r4778936543](https://github.com/stranske/Portable-Alpha-Extension-Model/pull/2569#discussion_r4778936543).
- Issue #5655 had no sync-core handoff comments after the merge; only opener and
  closer automation comments.

## Acceptance status at collection

| Criterion | Status |
| --- | --- |
| `python3 -m pytest -q tests/` exits 0 without exclusions | **Not observed** on a hosted full-suite run at merge SHA; local attempt exited 1 |
| Completed maint-71 report on refreshed #2569 without r4778936543 | **Not observed** — consumer head not refreshed post-merge |
| Original finding cleared; no sync-core bump on #5655 | Thread still unresolved; no post-merge sync-core bump |

## Keepalive round 3 readback (`2026-12-04T00:45:47Z`)

- **A1:** [`pytest-exact-source.log`](../../evidence/issue-5669/pytest-exact-source.log)
  still records no hosted log for the literal `python3 -m pytest -q tests/` with
  empty exclusions at the #5657 merge SHA. PR #5707 Gate passed with marker-scoped
  python-ci jobs ([run 47232450900](https://github.com/stranske/Workflows/actions/runs/47232450900)).
- **A2:** Three additional successful
  [`maint-71-merge-sync-prs.yml`](https://github.com/stranske/Workflows/actions/workflows/maint-71-merge-sync-prs.yml)
  runs (`47230373567`, `47230751777`, `47231813051`) processed campaign evidence
  but did not bind open consumer PR
  [Portable-Alpha-Extension-Model#2569](https://github.com/stranske/Portable-Alpha-Extension-Model/pull/2569).
  Head remains `d6979b7fb76d4b74b2566db150e438a28fa6cbb5`; the last report that
  included #2569 is still
  [47041117724](https://github.com/stranske/Workflows/actions/runs/47041117724)
  with thread
  [r4778936543](https://github.com/stranske/Portable-Alpha-Extension-Model/pull/2569#discussion_r4778936543).
  No post-#5657 Maint 68 promote refreshed that PR head (`post_fix_promote_observed: false`).
- **A3:** GraphQL readback shows review thread `PRRT_kwDOO15QxM6-8He4` / r4778936543
  still unresolved. Issue #5655 has no sync-core comments after the merge (only the
  two automation comments captured in the fixture).

## Keepalive round 4 readback (`2026-12-04T01:01:05Z`)

- **A1:** Unchanged — no hosted full-suite log for literal `python3 -m pytest -q tests/`
  with empty exclusions at the #5657 merge SHA
  ([`pytest-exact-source.log`](../../evidence/issue-5669/pytest-exact-source.log)).
- **A2:** No new successful
  [`maint-71-merge-sync-prs.yml`](https://github.com/stranske/Workflows/actions/workflows/maint-71-merge-sync-prs.yml)
  run since round 3; consumer PR
  [Portable-Alpha-Extension-Model#2569](https://github.com/stranske/Portable-Alpha-Extension-Model/pull/2569)
  head still `d6979b7fb76d4b74b2566db150e438a28fa6cbb5`. Last #2569-bound report remains
  [47041117724](https://github.com/stranske/Workflows/actions/runs/47041117724) with thread
  [r4778936543](https://github.com/stranske/Portable-Alpha-Extension-Model/pull/2569#discussion_r4778936543).
- **A3:** Thread r4778936543 still unresolved; no post-merge sync-core comments on #5655.
- **CI:** Maint 52
  [47238654956](https://github.com/stranske/Workflows/actions/runs/47238654956) on
  `6a26ed91` concluded **cancelled** (not a reported actionlint/API-guard violation).
  Prior Maint 52 on this branch succeeded in 18s
  ([47232450488](https://github.com/stranske/Workflows/actions/runs/47232450488)).
  Round 4 push retriggers validation.

## Keepalive round 5 readback (`2026-12-04T01:32:00Z`)

- **A1:** Unchanged — no hosted full-suite log for literal `python3 -m pytest -q tests/`
  with empty exclusions at the #5657 merge SHA.
- **A2:** Consumer PR #2569 head still `d6979b7fb76d4b74b2566db150e438a28fa6cbb5`;
  no completed maint-71 report on a refreshed head without r4778936543.
- **A3:** Thread r4778936543 still unresolved; zero post-merge sync-core comments on
  #5655 recorded separately. Acceptance for **no bump after the next same-head
  sync-core round** stays **pending** until a refreshed head and that round exist
  (`no_sync_core_bump_after_same_head_round: false`).
- **CI:** Head `04051298` showed **Parse and lint workflows** and **python ci /
  Validate inputs** as failed checks, but job API readback concludes both were
  **cancelled** (concurrency retriggers), not actionlint or input-validation
  errors (runs [47240625597](https://github.com/stranske/Workflows/actions/runs/47240625597),
  job [144739867089](https://github.com/stranske/Workflows/actions/runs/47240625764)).

## Keepalive round 6 readback (`2026-12-04T01:46:20Z`)

- **A1:** Still **open** — no hosted log for literal `python3 -m pytest -q tests/` with empty
  exclusions at the #5657 merge SHA
  ([`pytest-exact-source.log`](../../evidence/issue-5669/pytest-exact-source.log)).
  PR #5707 Gate on head `65cc2f30a` is green ([run 47244050163](https://github.com/stranske/Workflows/actions/runs/47244050163))
  but skips the canonical full-suite job.
- **A2:** `gh run list -w maint-71-merge-sync-prs.yml` shows no new completed runs since round 5;
  consumer PR #2569 head remains `d6979b7fb76d4b74b2566db150e438a28fa6cbb5`. Last #2569-bound
  report is still [47041117724](https://github.com/stranske/Workflows/actions/runs/47041117724)
  with thread [r4778936543](https://github.com/stranske/Portable-Alpha-Extension-Model/pull/2569#discussion_r4778936543).
- **A3:** GraphQL readback: thread r4778936543 / `PRRT_kwDOO15QxM6-8He4` still unresolved; issue #5655
  still has zero post-merge sync-core comments. No same-head sync-core round observed after a
  refreshed consumer head.
- **CI:** Maint 52 [47244049813](https://github.com/stranske/Workflows/actions/runs/47244049813) on
  head `65cc2f30a` concluded **success** (17s).

## Keepalive round 7 readback (`2026-12-04T02:03:17Z`)

- **A1:** Still **open** — no hosted log for literal `python3 -m pytest -q tests/` with empty
  exclusions at the #5657 merge SHA
  ([`pytest-exact-source.log`](../../evidence/issue-5669/pytest-exact-source.log)).
  PR #5707 Gate on head `a733d777` is green ([run 47246350822](https://github.com/stranske/Workflows/actions/runs/47246350822))
  but skips the canonical full-suite job.
- **A2:** `gh run list -w maint-71-merge-sync-prs.yml` shows no completed runs since
  `2026-12-03T23:56:00Z`; consumer PR #2569 head remains `d6979b7fb76d4b74b2566db150e438a28fa6cbb5`.
  Last #2569-bound report is still [47041117724](https://github.com/stranske/Workflows/actions/runs/47041117724)
  with thread [r4778936543](https://github.com/stranske/Portable-Alpha-Extension-Model/pull/2569#discussion_r4778936543).
  No post-#5657 Maint 68 promote refreshed that head (`post_fix_promote_observed: false`).
- **A3:** GraphQL readback: thread r4778936543 / `PRRT_kwDOO15QxM6-8He4` still unresolved; issue #5655
  still has zero post-merge sync-core comments (only closer-core followup at collection). No same-head
  sync-core round observed after a refreshed consumer head.
- **CI:** Maint 52 [47246350576](https://github.com/stranske/Workflows/actions/runs/47246350576) on
  head `a733d777` concluded **success**.

## Keepalive round 8 readback (`2026-12-04T02:17:50Z`)

- **A1:** Still **open** — `full_suite_tested_sha` is null in
  [`pytest-exact-source.log`](../../evidence/issue-5669/pytest-exact-source.log);
  no hosted log for literal `python3 -m pytest -q tests/` with empty exclusions at the #5657 merge SHA.
  PR #5707 Gate on head `686bfa27` is green ([run 47248662638](https://github.com/stranske/Workflows/actions/runs/47248662638))
  but skips the canonical full-suite job. Local full-suite attempt SHA remains unknown (opener worktree removed).
- **A2:** New successful maint-71 candidate run [47250246639](https://github.com/stranske/Workflows/actions/runs/47250246639)
  post-dates round 7 but still does not bind open consumer PR #2569 into its merge report.
  Head remains `d6979b7fb76d4b74b2566db150e438a28fa6cbb5`; last #2569-bound report is still
  [47041117724](https://github.com/stranske/Workflows/actions/runs/47041117724) with thread
  [r4778936543](https://github.com/stranske/Portable-Alpha-Extension-Model/pull/2569#discussion_r4778936543).
- **A3:** GraphQL readback: thread r4778936543 / `PRRT_kwDOO15QxM6-8He4` still unresolved; issue #5655
  still has zero post-merge sync-core comments. No same-head sync-core round observed after a refreshed consumer head.
- **Data integrity:** `pytest_exact_source.tested_sha` is null; Gate head is recorded separately as
  `evidence_branch_sha` (CodeRabbit 4794246236).
- **CI:** Maint 52 [47248662323](https://github.com/stranske/Workflows/actions/runs/47248662323) on
  head `686bfa27` concluded **success**.

## Keepalive round 9 readback (`2026-12-04T02:33:30Z`)

- **A1:** Still **open** — `full_suite_tested_sha` is null in
  [`pytest-exact-source.log`](../../evidence/issue-5669/pytest-exact-source.log);
  no hosted log for literal `python3 -m pytest -q tests/` with empty exclusions at the #5657 merge SHA.
  PR #5707 Gate on head `fddc6b7` is green ([run 47250520450](https://github.com/stranske/Workflows/actions/runs/47250520450))
  but skips the canonical full-suite job (marker-scoped **Python Tests** only).
- **A2:** New successful maint-71 campaign runs [47251552364](https://github.com/stranske/Workflows/actions/runs/47251552364)
  and [47250653320](https://github.com/stranske/Workflows/actions/runs/47250653320) post-date round 8 but still
  do not bind open consumer PR #2569 into their merge reports (PAEM processed as no-change canary
  `09af563a…`, not sync PR head `d6979b7…`). Last #2569-bound report is still
  [47041117724](https://github.com/stranske/Workflows/actions/runs/47041117724) with thread
  [r4778936543](https://github.com/stranske/Portable-Alpha-Extension-Model/pull/2569#discussion_r4778936543).
- **A3:** GraphQL readback: thread r4778936543 / `PRRT_kwDOO15QxM6-8He4` still unresolved; issue #5655
  still has zero post-merge sync-core comments. No same-head sync-core round observed after a refreshed consumer head.
- **CI:** Maint 52 [47250520223](https://github.com/stranske/Workflows/actions/runs/47250520223) on
  head `fddc6b7` concluded **success**.

## Keepalive round 10 readback (`2026-12-04T03:00:00Z`)

- **A1:** Still **open** — `full_suite_tested_sha` is null in
  [`pytest-exact-source.log`](../../evidence/issue-5669/pytest-exact-source.log);
  no hosted log for literal `python3 -m pytest -q tests/` with empty exclusions at the #5657 merge SHA.
  PR #5707 Gate on head `62ac75dd` is green ([run 47252452939](https://github.com/stranske/Workflows/actions/runs/47252452939))
  but skips the canonical full-suite job (marker-scoped **Python Tests** only).
- **A2:** `gh run list -w maint-71-merge-sync-prs.yml` shows **no new** completed runs since round 9;
  latest successes remain [47251552364](https://github.com/stranske/Workflows/actions/runs/47251552364) and
  [47250653320](https://github.com/stranske/Workflows/actions/runs/47250653320), neither binding refreshed
  consumer PR #2569 without thread [r4778936543](https://github.com/stranske/Portable-Alpha-Extension-Model/pull/2569#discussion_r4778936543).
  Head still `d6979b7fb76d4b74b2566db150e438a28fa6cbb5`; last #2569-bound report is still
  [47041117724](https://github.com/stranske/Workflows/actions/runs/47041117724).
- **A3:** GraphQL readback: thread r4778936543 / `PRRT_kwDOO15QxM6-8He4` still **unresolved**; issue #5655
  still has only two comments (opener-core start, closer-core followup) and **zero** post-merge sync-core handoff.
  No same-head sync-core round observed after a refreshed consumer head.
- **CI:** Maint 52 [47252452381](https://github.com/stranske/Workflows/actions/runs/47252452381) on
  head `62ac75dd` concluded **success**.

## Keepalive round 11 readback (`2026-12-04T03:17:45Z`)

- **A1:** Still **open** — `full_suite_tested_sha` is null in
  [`pytest-exact-source.log`](../../evidence/issue-5669/pytest-exact-source.log);
  no hosted log for literal `python3 -m pytest -q tests/` with empty exclusions at the #5657 merge SHA.
  PR #5707 Gate on head `e307ccaa` is green ([run 47255880663](https://github.com/stranske/Workflows/actions/runs/47255880663))
  but skips the canonical full-suite job (marker-scoped **Python Tests** only).
- **A2:** `gh run list -w maint-71-merge-sync-prs.yml` shows **no new** completed runs since round 10;
  latest successes remain [47251552364](https://github.com/stranske/Workflows/actions/runs/47251552364) and
  [47250653320](https://github.com/stranske/Workflows/actions/runs/47250653320), neither binding refreshed
  consumer PR #2569 without thread [r4778936543](https://github.com/stranske/Portable-Alpha-Extension-Model/pull/2569#discussion_r4778936543).
  Head still `d6979b7fb76d4b74b2566db150e438a28fa6cbb5`; last #2569-bound report is still
  [47041117724](https://github.com/stranske/Workflows/actions/runs/47041117724).
- **A3:** GraphQL readback: thread r4778936543 / `PRRT_kwDOO15QxM6-8He4` still **unresolved**; issue #5655
  still has only two comments (opener-core start, closer-core followup) and **zero** post-merge sync-core handoff.
  No same-head sync-core round observed after a refreshed consumer head.
- **CI:** Maint 52 [47255880383](https://github.com/stranske/Workflows/actions/runs/47255880383) on
  head `e307ccaa` concluded **success**.

## Keepalive round 12 readback (`2026-12-04T03:31:04Z`)

- **A1:** Still **open** — `full_suite_tested_sha` is null in
  [`pytest-exact-source.log`](../../evidence/issue-5669/pytest-exact-source.log);
  no hosted log for literal `python3 -m pytest -q tests/` with empty exclusions at the #5657 merge SHA.
  PR #5707 Gate on head `86843956` is green ([run 47258142743](https://github.com/stranske/Workflows/actions/runs/47258142743))
  but skips the canonical full-suite job (marker-scoped **Python Tests** only).
- **A2:** `gh run list -w maint-71-merge-sync-prs.yml` shows **no new** completed runs since round 11;
  latest successes remain [47251552364](https://github.com/stranske/Workflows/actions/runs/47251552364) and
  [47250653320](https://github.com/stranske/Workflows/actions/runs/47250653320), neither binding refreshed
  consumer PR #2569 without thread [r4778936543](https://github.com/stranske/Portable-Alpha-Extension-Model/pull/2569#discussion_r4778936543).
  Head still `d6979b7fb76d4b74b2566db150e438a28fa6cbb5`; last #2569-bound report is still
  [47041117724](https://github.com/stranske/Workflows/actions/runs/47041117724).
- **A3:** GraphQL readback: thread r4778936543 / `PRRT_kwDOO15QxM6-8He4` still **unresolved**; issue #5655
  still has only two comments (opener-core start, closer-core followup) and **zero** post-merge sync-core handoff.
  No same-head sync-core round observed after a refreshed consumer head.
- **CI:** Maint 52 [47258142460](https://github.com/stranske/Workflows/actions/runs/47258142460) on
  head `86843956` concluded **success**.

Validation:

```bash
.venv/bin/python3 -m pytest -q tests/scripts/test_issue_5669_acceptance_evidence.py
```