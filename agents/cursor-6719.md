<!-- bootstrap for cursor on issue #6719 run:52735998415-1 -->

## Python 3.14 Gate measurement transcript (2026-12-30)

Environment: hosted-equivalent local run via `python -m scripts.gate_coverage_target_summary measure` with
Python 3.14.11 and the `python-ci` marker from `.github/workflows/pr-00-gate.yml`.

| Revision | SHA | Total missing units (seven targets) |
| --- | --- | --- |
| Merge parent (#6327) | `cb2fb37f8f903393372d8c0da979982a3d8e336f` | 52 |
| `origin/main` | `edfac6e18b2e1803c39f598155f25598ffb6c6fb` | 305 |
| PR #6327 head (recorded from runs 52111104153 / 52113061255) | `ea901f84074f7cdcd459baefea3e2cea662d3a0a` | 3 |

### Per-target counts (missing_lines / missing_branches)

**Merge parent (`cb2fb37f8`)**

| Target | Lines | Branches |
| --- | ---: | ---: |
| `scripts/consumer_sync/check_consumer_sync_drift.py` | 30 | 9 |
| `scripts/check_docs_drift.py` | 1 | 2 |
| `tools/langchain_client.py` | 3 | 2 |
| `tools/post_ci_summary.py` | 1 | 2 |
| `tools/check_model_registry_freshness.py` | 1 | 1 |
| other #6301 targets | 0 | 0 |

**`origin/main` (`edfac6e18`)**

| Target | Lines | Branches |
| --- | ---: | ---: |
| `scripts/consumer_sync/check_consumer_sync_drift.py` | 143 | 114 |
| `tools/post_ci_summary.py` | 29 | 19 |
| other #6301 targets | 0 | 0 |

**Reduction vs merge parent:** 52 − 305 = **−253** (regression; does not overturn the advisory — need ≥93).

**PR #6327 head vs same parent:** 52 − 3 = **49** (< 93, shortfall reproduces).

Shortfall reproduces; no issue comment required for the “does not reproduce” acceptance branch.
Evidence: `tests/scripts/test_gate_coverage_target_summary.py` recorded tests and
`tests/scripts/test_issue_6719_gate_coverage_deliberate_break.py` deliberate-break transcript.

### Deliberate-break (reduction regression)

```text
$ python -m pytest tests/scripts/test_issue_6719_gate_coverage_deliberate_break.py::test_issue_6719_reduction_regression_passes_after_restoring_branch_units -m "not slow" -q
# Baseline: pass
# Break: TargetCounts.missing_units returns lines only → regression test fails (exit 1)
# Restore: pass
```