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

Validation:

```bash
pytest -q tests/scripts/test_issue_5669_acceptance_evidence.py
```