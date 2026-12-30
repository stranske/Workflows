# Metrics Developer Guide

This guide explains how to add new metrics to the dashboard pipeline, from
emitting per-repo NDJSON to updating aggregation, dashboards, and tests.

## Pipeline overview

1. Per-repo metrics are logged as NDJSON (one JSON object per line).
2. `scripts/aggregate_repo_metrics.py` combines per-repo logs into a single
   NDJSON file and writes a summary JSON.
3. `scripts/metrics_dashboard_generator.py` reads the combined NDJSON and
   produces a markdown dashboard at its configured output path (see
   `--output` / `output_path` in the generator; the file is generated and is not
   committed to this repository).

## Metric record format

Each metrics entry should be a flat JSON object with a timestamp and numeric
fields. The aggregator adds `repo` tags and emits aggregate entries for grouped
fields.

Minimal example:

```json
{"timestamp": "2024-01-01T00:00:00Z", "metric_name": "ci_runtime", "workflow": "ci", "dimension": "total", "duration_ms": 120000, "success_rate": 98.5}
```

Recommended fields:

- `timestamp` (ISO 8601; the dashboard also recognizes `recorded_at`, `created_at`,
  `time`, or `run_started_at`)
- `metric_name`, `workflow`, `dimension` (used for grouping aggregate output)
- One or more numeric fields (float/int values, or numeric strings)

## LangSmith fleet artifact format

Repos participating in the cross-repo LangSmith dashboard should emit a
`langsmith-fleet.ndjson` artifact that follows
`docs/contracts/langsmith-fleet-v1.md`. Workflows validates these records with
`scripts/langsmith_fleet.py` and the rollout registry in
`config/langsmith_fleet_registry.json`.

The fleet artifact status model is intentionally separate from generic numeric
metrics:

- `missing`: a registered repo/surface did not emit an artifact.
- `invalid`: records exist but fail the shared contract or domain-field
  requirements.
- `stale`: the latest valid record is older than the registry freshness window.
- `valid`: at least one current record validates for the repo/surface.

This lets the dashboard show adoption and freshness even before every repo has
enough numeric observations for trend charts.

## Where metrics live

- Per-repo logs live under the metrics directory (default `repo-metrics/`) and
  are named `owner__repo.ndjson`.
- The aggregate step writes:
  - Combined NDJSON: `combined-repo-metrics.ndjson`
  - Summary JSON: `repo-metrics-summary.json`
- The dashboard generator writes markdown to the path you pass via `--output` or
  `output_path` (see `scripts/metrics_dashboard_generator.py` for the default).

## Adding a new metric

1. **Emit the metric** in the metrics producer so it appears in the per-repo
   NDJSON. Use numeric values for fields that should be charted.
2. **Aggregate the metric** by passing `--numeric-field <field>` to
   `scripts/aggregate_repo_metrics.py` (repeatable). If you omit numeric fields,
   the script infers them from the data.
3. **Update dashboard fields** by passing `--fields <field>` to
   `scripts/metrics_dashboard_generator.py`, or set `numeric_fields` in the
   optional config JSON file.
4. **Add thresholds** (optional) by adding a `thresholds` block in the config
   file so the dashboard status column renders `OK/WARN/FAIL`.
5. **Update fixtures and tests** so the E2E pipeline remains deterministic.

## Dashboard configuration

The dashboard generator accepts an optional JSON config file with these keys:

- `metrics_path`: path to the combined NDJSON
- `output_path`: path to the markdown dashboard
- `numeric_fields`: list of numeric field names to display
- `thresholds`: map of field name to `ok`, `warn`, and `higher_is_better`

Example config:

```json
{
  "metrics_path": "combined-repo-metrics.ndjson",
  "output_path": "docs/metrics/WEEKLY_DASHBOARD.md",
  "numeric_fields": ["duration_ms", "success_rate", "failed_jobs"],
  "thresholds": {
    "success_rate": {"ok": 98, "warn": 95, "higher_is_better": true},
    "duration_ms": {"ok": 120000, "warn": 150000, "higher_is_better": false}
  }
}
```

## Updating tests

- Add new fixture values in `tests/metrics/sample_metrics.json`.
- Update the [dashboard pipeline test](../tests/metrics/test_metrics_dashboard.py)
  assertions if the new metric is required for the pipeline.
- For dashboard logic changes, update unit tests in
  [dashboard generator unit tests](../tests/metrics/test_metrics_dashboard_generator.py).

Run the grouped metrics tests from the repo root with `python -m pytest -q tests/metrics`.

## Python imports from a full checkout

The metrics helpers live in `scripts/metrics/` next to the CLIs that use them (moved from
`src/` on 2026-11-28). Import them qualified, such as
`from scripts.metrics.ndjson_parser import read_ndjson_file`, with the repository root on
`PYTHONPATH`. Commands that use the bare names can set an explicit path for a single
invocation:

```sh
workflows_root=/absolute/path/to/Workflows
workflows_python=/absolute/path/to/selected/python
PYTHONPATH="$workflows_root/scripts/metrics:$workflows_root" \
  "$workflows_python" -B -P -c 'import aggregator, cli_parser, ndjson_parser, percentile_calculator'
```

Use both paths: the `aggregator` module itself uses the qualified
`scripts.metrics.percentile_calculator` import. The `-P` flag keeps the working directory
from taking precedence over those paths. The examples replace the inherited
`PYTHONPATH` for the command. Use the interpreter with your dependencies
installed. Python's `-I` and `-E` ignore
`PYTHONPATH`. The reusable verifier uses its own sparse checkout with
`PYTHONPATH=.workflows-lib`. Use a full checkout for the bare imports.

If a command needs the original startup hook, use this pinned checkout for
that command. If your checkout is shallow and lacks this revision, first
fetch it with `git -C "$workflows_root" fetch --depth=1 origin 84ebfe746f68b6a42805609580da5e1125df3218`.

```sh
legacy_parent=$(mktemp -d)
git -C "$workflows_root" worktree add --detach "$legacy_parent/Workflows" 84ebfe746f68b6a42805609580da5e1125df3218
PYTHONPATH="$legacy_parent/Workflows" \
  "$workflows_python" -B -P -c 'import aggregator, cli_parser, ndjson_parser, percentile_calculator, trend_analysis'
git -C "$workflows_root" worktree remove "$legacy_parent/Workflows"
```

## Quick validation

From the repo root:

```bash
python scripts/aggregate_repo_metrics.py --repos owner/repo --metrics-dir repo-metrics \
  --output combined-repo-metrics.ndjson --summary-output repo-metrics-summary.json \
  --numeric-field duration_ms
python scripts/metrics_dashboard_generator.py --path combined-repo-metrics.ndjson \
  --output docs/metrics/WEEKLY_DASHBOARD.md --fields duration_ms
python scripts/langsmith_fleet.py tests/fixtures/langsmith_fleet/valid.ndjson \
  --summary --format markdown
```
