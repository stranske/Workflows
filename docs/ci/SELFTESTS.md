# Self-Test Workflow Overview

Choose the workflow by what you need to verify.

| Workflow | When it runs | What it checks |
| --- | --- | --- |
| [Selftest: Reusables](../../.github/workflows/selftest-reusable-ci.yml) | Matching PR paths, nightly at 06:30 UTC, or manual dispatch | Calls [Reusable 10 Python CI](../../.github/workflows/reusable-10-ci-python.yml) with the selected optional-feature profiles. Each profile uses a small consumer fixture on Python 3.13 and 3.14 by default. |
| [Selftest CI](../../.github/workflows/selftest-ci.yml) | PRs targeting main, pushes to main, or manual dispatch | Checks the Workflows repository. Gate owns the full Python suite on PRs. Selftest CI runs the applicable post-push or manual checks and publishes a Gate tracker replay receipt on manual dispatch. |

## Stage 4 qualification in Selftest CI

On the default branch, dispatch Selftest CI with `stage4_qualification` enabled to run only the three independent jobs. Use `gh workflow run selftest-ci.yml --ref main -f stage4_qualification=true` or select the input in the Actions UI. A same-repository PR to `main` from a `codex/stage4-hosted-qualification-*` branch also exercises candidate changes before merge. The jobs use read-only checkouts without saved checkout credentials.

- **Standalone Autofix fixture** calls the published composite directly on a small editable fixture. It consumes `changed`, `remaining_issues`, and `new_issues` and checks the exact tracked diff.
- **Optional token-export controls** call the published exporter with `token_rotation_json` and `token_rotation_env_keys` omitted and then with masked inert values. The downstream checks verify absence, exact bytes, and selection by the offline rotation consumer.
- **Managed fallback report** compares the source and portable emitter bytes and runs the authored Reusable 18 report step in a temporary consumer directory that lacks a resident emitter. It validates the managed emitter's enriched JSON and retains `autofix_report.json` in `stage4-managed-autofix-report`.

Read the three jobs and the fallback archive on the same Selftest CI run. These results qualify the exercised paths with synthetic inputs. Operator adoption and live Autofix publication have separate production evidence.

The remaining sections describe **Selftest: Reusables**.

## Triggers

| Trigger | Description |
|---------|-------------|
| Pull request | Changes to the paths named in the workflow trigger a run. The changed files determine which scenarios run. |
| Nightly cron | Executes at 06:30 UTC and records the verification table in the run summary. |
| Manual dispatch | Allows custom run reasons, comment mode, and optional report retrieval through the workflow inputs. |

Manual runs support three presentation modes:
- `summary` (default) – write the condensed matrix table to the run summary.
- `comment` – post the same table as a pull-request comment (requires `post_to: pr-number` and a PR ID).
- `dual-runtime` – backward-compatible alias for the default parallel Python 3.13/3.14 matrix.

## Scenario Matrix

The workflow defines six scenarios. It runs the selected profiles with `strategy.fail-fast: false` so a failure in one leaves the others running. Each scenario prefixes artifacts with `sf-<scenario>-`.

| Scenario | Metrics | History | Classification | Coverage Δ | Soft Gate | Notes |
|----------|---------|---------|----------------|------------|-----------|-------|
| `minimal` | ❌ | ❌ | ❌ | ❌ | ❌ | Smoke validation of the reusable CI executor. |
| `metrics_only` | ✅ | ❌ | ❌ | ❌ | ❌ | Exercises metrics collection without history uploads. |
| `metrics_history` | ✅ | ✅ | ❌ | ❌ | ❌ | Adds report-history artifacts. |
| `classification_only` | ❌ | ❌ | ✅ | ❌ | ❌ | Validates classification exports in isolation. |
| `coverage_delta` | ❌ | ❌ | ❌ | ✅ | ❌ | Checks coverage comparison thresholds (baseline 65%, alert drop 2%). |
| `full_soft_gate` | ✅ | ✅ | ✅ | ✅ | ✅ | Full verification including soft gate enforcement artifacts. |

Each profile runs the six actual branch-coverage cases in
`tests/fixtures/reusable_ci_consumer`, with four workers and a 70% minimum for that
fixture. Its requirements include the common root lock rather than copying pins.
`sample_contract.py` is discovered only by the fixture's own pytest configuration;
it does not add cases to the repository's canonical suite. All six feature/artifact
on/off combinations and the 65% baseline/2% alert-drop controls remain unchanged.
Fixture or root-lock edits select all six profiles for integration validation.

The meaningful full-repository 70% guard moves from the old repeated broad-suite
profiles to both canonical Python runtimes. The separate slow compatibility matrix
retains the three autofix and six PyPI integration cases excluded by canonical
`not quarantine and not slow` selection. PyPI checks retain their original network
and skip behavior; they are not replaced by the consumer fixture.

## Runtime and History Controls

- **Python versions** – leave blank for Python 3.13/3.14 in parallel. An explicit JSON array, such as `["3.12"]`, takes precedence and remains a supported compatibility override. `dual-runtime` retains its input spelling as an alias for the default pair.
- **History toggle** – set the `enable_history` input to `true` when launching manually if you want the workflow to download the generated `selftest-report` artifact automatically.
- **Run reason** – optionally describe why the self-test was dispatched; this string is echoed back in both the run summary and any PR comment the workflow posts.

## Outputs and Summary

The `Aggregate & Verify` job collects artifacts for every scenario, renders a compact table, and uploads a consolidated `selftest-report.json` artifact. The report captures:
- Workflow run identifier.
- Python versions used for the matrix.
- Scenario-by-scenario status plus any missing or unexpected artifacts.
- Total artifact count and failure tally.

The same data is written to `GITHUB_STEP_SUMMARY` as a Markdown table so the Actions UI always exposes a quick status snapshot. When comment mode is selected, the workflow posts that table (and overall status) directly on the target pull request.

## Maintenance Notes

- This document replaces the legacy self-test workflow guidance that referenced `selftest-runner.yml` and the `maint-4x` wrappers. Historical context remains in [`ARCHIVE_WORKFLOWS.md`](../archive/ARCHIVE_WORKFLOWS.md).
- The reusable workflow contract lives in `.github/workflows/reusable-10-ci-python.yml`. Update the scenario expectations here whenever the reusable job starts producing additional artifacts.
- From the Workflows root, run `python -m pytest tests/workflows/test_workflow_selftest_consolidation.py` to check the scenario runner and its documented contracts. The [completed consolidation plan](../archive/plans/selftest_runner_plan.md) records why the comment wrappers were retired.
- Keep the artifact prefixes stable (`sf-<scenario>-...`) so verification logic continues to match expected uploads.
