#!/usr/bin/env python3
"""Generate a metrics dashboard from NDJSON logs."""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import math
import sys
from pathlib import Path
from typing import Any

if __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import langsmith_fleet
from scripts.metrics.ndjson_parser import read_ndjson_file
from scripts.metrics.percentile_calculator import summarize_values
from scripts.metrics_format_utils import ascii_sparkline, format_markdown_table

_DEFAULT_METRICS_PATH = "metrics-history.ndjson"
_DEFAULT_OUTPUT_PATH = "docs/metrics/WEEKLY_DASHBOARD.md"
_TIMESTAMP_FIELDS = ("timestamp", "recorded_at", "created_at", "time", "run_started_at")


def _as_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, (int, float)):
            number = float(value)
        elif isinstance(value, str):
            raw = value.strip()
            if not raw:
                return None
            number = float(raw)
        else:
            return None
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _parse_timestamp(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        timestamp = _as_number(value)
        if timestamp is None:
            return None
        try:
            _dt.datetime.fromtimestamp(timestamp, tz=_dt.UTC)
        except (OSError, OverflowError, ValueError):
            return None
        return timestamp
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        if raw.endswith("Z"):
            raw = f"{raw[:-1]}+00:00"
        try:
            parsed = _dt.datetime.fromisoformat(raw)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=_dt.UTC)
        return parsed.timestamp()
    return None


def _extract_timestamp(entry: dict[str, Any]) -> float | None:
    for key in _TIMESTAMP_FIELDS:
        timestamp = _parse_timestamp(entry.get(key))
        if timestamp is not None:
            return timestamp
    return None


def _infer_numeric_fields(entries: list[dict[str, Any]]) -> list[str]:
    fields: set[str] = set()
    for entry in entries:
        for key, value in entry.items():
            if key == "repo" or key in _TIMESTAMP_FIELDS:
                continue
            if _as_number(value) is not None:
                fields.add(key)
    return sorted(fields)


def _group_by_repo(entries: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        repo = entry.get("repo") or "unknown"
        repo_key = str(repo)
        grouped.setdefault(repo_key, []).append(entry)
    return grouped


def _collect_series(entries: list[dict[str, Any]], field: str) -> list[float]:
    points: list[tuple[float, float]] = []
    for idx, entry in enumerate(entries):
        value = _as_number(entry.get(field))
        if value is None:
            continue
        timestamp = _extract_timestamp(entry)
        if timestamp is None:
            timestamp = float(idx)
        points.append((timestamp, value))
    points.sort(key=lambda item: item[0])
    return [value for _, value in points]


def _format_metric_value(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.2f}"


def _format_trend(series: list[float]) -> str:
    if len(series) < 2:
        return "n/a"
    return f"`{ascii_sparkline(series)}`"


def _format_timestamp(timestamp: float | None) -> str:
    if timestamp is None:
        return "n/a"
    return _dt.datetime.fromtimestamp(timestamp, tz=_dt.UTC).isoformat().replace("+00:00", "Z")


def _latest_timestamp(entries: list[dict[str, Any]]) -> float | None:
    timestamps = [_extract_timestamp(entry) for entry in entries]
    values = [timestamp for timestamp in timestamps if timestamp is not None]
    if not values:
        return None
    return max(values)


def _count_numeric_fields(entries: list[dict[str, Any]], fields: list[str]) -> int:
    count = 0
    for field in fields:
        if any(_as_number(entry.get(field)) is not None for entry in entries):
            count += 1
    return count


def _repo_overview_table(grouped: dict[str, list[dict[str, Any]]], fields: list[str]) -> str:
    rows: list[list[object]] = []
    for repo in sorted(grouped):
        entries = grouped[repo]
        rows.append(
            [
                repo,
                len(entries),
                _count_numeric_fields(entries, fields),
                _format_timestamp(_latest_timestamp(entries)),
            ]
        )
    return format_markdown_table(
        ["Repo", "Entries", "Metrics tracked", "Last update"],
        rows,
        alignments=["left", "right", "right", "left"],
    )


def _status_from_threshold(
    value: float | None,
    ok_threshold: float,
    warn_threshold: float,
    *,
    higher_is_better: bool = True,
) -> str:
    if value is None:
        return "n/a"
    if higher_is_better:
        if value >= ok_threshold:
            return "OK"
        if value >= warn_threshold:
            return "WARN"
        return "FAIL"
    if value <= ok_threshold:
        return "OK"
    if value <= warn_threshold:
        return "WARN"
    return "FAIL"


def _status_for_field(
    field: str,
    latest_value: float | None,
    thresholds: dict[str, dict[str, Any]] | None,
) -> str:
    if not thresholds:
        return "n/a"
    rules = thresholds.get(field)
    if not rules:
        return "n/a"
    ok_threshold = _as_number(rules.get("ok"))
    warn_threshold = _as_number(rules.get("warn"))
    if ok_threshold is None or warn_threshold is None:
        return "n/a"
    higher_is_better = rules.get("higher_is_better", True)
    if not isinstance(higher_is_better, bool):
        higher_is_better = True
    return _status_from_threshold(
        latest_value,
        float(ok_threshold),
        float(warn_threshold),
        higher_is_better=higher_is_better,
    )


def _org_summary_table(
    entries: list[dict[str, Any]],
    fields: list[str],
    thresholds: dict[str, dict[str, Any]] | None,
) -> str:
    rows: list[list[object]] = []
    for field in fields:
        series = _collect_series(entries, field)
        summary = summarize_values(series)
        latest_value = series[-1] if series else None
        rows.append(
            [
                field,
                _format_metric_value(summary["mean"]),
                _format_metric_value(summary["p50"]),
                _format_metric_value(summary["p90"]),
                _format_metric_value(summary["p99"]),
                _format_trend(series),
                _status_for_field(field, latest_value, thresholds),
            ]
        )
    return format_markdown_table(
        ["Metric", "Mean", "P50", "P90", "P99", "Trend", "Status"],
        rows,
    )


def _repo_section(
    repo: str,
    entries: list[dict[str, Any]],
    fields: list[str],
    thresholds: dict[str, dict[str, Any]] | None,
) -> str:
    rows: list[list[object]] = []
    for field in fields:
        series = _collect_series(entries, field)
        summary = summarize_values(series)
        latest_value = series[-1] if series else None
        rows.append(
            [
                field,
                _format_metric_value(summary["mean"]),
                _format_metric_value(summary["p50"]),
                _format_metric_value(summary["p90"]),
                _format_metric_value(summary["p99"]),
                _format_trend(series),
                _status_for_field(field, latest_value, thresholds),
            ]
        )

    table = format_markdown_table(
        ["Metric", "Mean", "P50", "P90", "P99", "Trend", "Status"],
        rows,
    )
    return "\n".join(
        [
            f"### {repo}",
            "",
            f"Entries: {len(entries)}",
            "",
            table,
            "",
        ]
    )


def build_dashboard(
    entries: list[dict[str, Any]],
    errors: int,
    numeric_fields: list[str] | None = None,
    thresholds: dict[str, dict[str, Any]] | None = None,
    fleet_summary: dict[str, Any] | None = None,
) -> str:
    fields = numeric_fields or _infer_numeric_fields(entries)
    grouped = _group_by_repo(entries)
    now = _dt.datetime.now(_dt.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    lines = [
        "# Weekly Metrics Dashboard",
        "",
        f"Generated: {now}",
        f"Total entries: {len(entries)}",
        f"Parse errors: {errors}",
        "",
        "## Org Summary",
        "",
        "## Per-Repo Summary",
        "",
    ]

    if not grouped:
        lines.append("No repo metrics found.")
        lines.append("")
        return "\n".join(lines)

    if not fields:
        lines.append("No numeric metrics found.")
        lines.append("")
        return "\n".join(lines)

    lines.append(_org_summary_table(entries, fields, thresholds))
    lines.append("")
    lines.append(_repo_overview_table(grouped, fields))
    lines.append("")
    lines.append("## Repo Details")
    lines.append("")

    for repo in sorted(grouped):
        lines.append(_repo_section(repo, grouped[repo], fields, thresholds))

    if fleet_summary:
        lines.append("## LangSmith Fleet Artifact Status")
        lines.append("")
        counts = fleet_summary.get("status_counts", {})
        lines.append(f"- Registry entries: {fleet_summary.get('total_registry_entries', 0)}")
        lines.append(
            f"- Allowlisted repositories: {fleet_summary.get('total_allowlisted_repos', 0)}"
        )
        lines.append(f"- Valid: {counts.get('valid', 0)}")
        lines.append(f"- Missing: {counts.get('missing', 0)}")
        lines.append(f"- Surface name mismatch: {counts.get('surface name mismatch', 0)}")
        lines.append(f"- Stale: {counts.get('stale', 0)}")
        lines.append(f"- Invalid: {counts.get('invalid', 0)}")
        lines.append(f"- Direct evidence: {counts.get('direct', 0)}")
        lines.append(f"- Not applicable: {counts.get('not-applicable', 0)}")
        lines.append("")
        lines.append("| Repo | Surface | Evidence | Issue | Status | Records | Latest | Detail |")
        lines.append("|------|---------|----------|-------|--------|---------|--------|--------|")
        for row in fleet_summary.get("rows", []):
            lines.append(
                "| {repo} | {surface} | {evidence} | {issue} | {status} | {record_count} | {latest} | {detail} |".format(
                    repo=row["repo"],
                    surface=row["surface"],
                    evidence=row.get("evidence_mode") or "",
                    issue=row.get("issue") or "",
                    status=row["status"],
                    record_count=row["record_count"],
                    latest=row.get("latest_recorded_at") or "",
                    detail=row.get("first_error") or row.get("reason") or "",
                )
            )
        lines.append("")

    return "\n".join(lines)


def build_dashboard_from_path(
    metrics_path: Path,
    numeric_fields: list[str] | None = None,
    thresholds: dict[str, dict[str, Any]] | None = None,
    fleet_records_path: Path | None = None,
    fleet_registry_path: Path | None = None,
    fleet_now: _dt.datetime | None = None,
) -> tuple[str, int]:
    entries, _parse_errors = read_ndjson_file(metrics_path)
    errors = len(_parse_errors)
    fleet_summary = None
    if fleet_records_path:
        fleet_records, fleet_parse_errors = langsmith_fleet.load_ndjson(fleet_records_path)
        registry_path = fleet_registry_path or Path("config/langsmith_fleet_registry.json")
        registry = langsmith_fleet.load_registry(registry_path)
        schema = langsmith_fleet.load_record_schema()
        fleet_validation_errors = langsmith_fleet.validate_records(
            fleet_records,
            registry=registry,
            schema=schema,
        )
        fleet_summary = langsmith_fleet.summarize_fleet_records(
            fleet_records,
            registry=registry,
            now=fleet_now,
        )
        if fleet_parse_errors or fleet_validation_errors:
            rows_by_key = {
                (row["repo"], row["surface"]): row for row in fleet_summary.get("rows", [])
            }
            for error in fleet_parse_errors + fleet_validation_errors:
                matching_record = next(
                    (
                        record
                        for record in fleet_records
                        if int(getattr(record, "source_line", -1)) == int(error.line)
                    ),
                    None,
                )
                if not matching_record:
                    continue
                record_repo = str(matching_record.get("repo", "")).strip()
                record_surface = str(matching_record.get("surface", "")).strip()
                entry = langsmith_fleet.lookup_registry_entry(registry, record_repo, record_surface)
                if entry:
                    key = (
                        str(entry.get("repo", "")).strip(),
                        str(entry.get("surface", "")).strip(),
                    )
                else:
                    key = (record_repo, record_surface)
                row = rows_by_key.get(key)
                if row and not row.get("first_error"):
                    row["first_error"] = error.message
    return build_dashboard(entries, errors, numeric_fields, thresholds, fleet_summary), errors


def _parse_field_list(values: list[str] | None) -> list[str] | None:
    if not values:
        return None
    fields: list[str] = []
    for value in values:
        for item in value.split(","):
            field = item.strip()
            if field:
                fields.append(field)
    return fields or None


def _load_config(config_path: Path | None) -> dict[str, Any]:
    if config_path is None:
        return {}
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")
    payload = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Config must be a JSON object: {config_path}")
    return payload


def _validate_config(config: dict[str, Any]) -> dict[str, Any]:
    validated: dict[str, Any] = {}
    allowed = {
        "metrics_path",
        "output_path",
        "numeric_fields",
        "thresholds",
        "langsmith_fleet_records_path",
        "langsmith_fleet_registry_path",
    }
    extra_keys = set(config) - allowed
    if extra_keys:
        extras = ", ".join(sorted(extra_keys))
        raise ValueError(f"Unsupported config keys: {extras}")

    metrics_path = config.get("metrics_path")
    if metrics_path is not None:
        if not isinstance(metrics_path, str) or not metrics_path.strip():
            raise ValueError("metrics_path must be a non-empty string")
        validated["metrics_path"] = metrics_path.strip()

    output_path = config.get("output_path")
    if output_path is not None:
        if not isinstance(output_path, str) or not output_path.strip():
            raise ValueError("output_path must be a non-empty string")
        validated["output_path"] = output_path.strip()

    langsmith_fleet_records_path = config.get("langsmith_fleet_records_path")
    if langsmith_fleet_records_path is not None:
        if (
            not isinstance(langsmith_fleet_records_path, str)
            or not langsmith_fleet_records_path.strip()
        ):
            raise ValueError("langsmith_fleet_records_path must be a non-empty string")
        validated["langsmith_fleet_records_path"] = langsmith_fleet_records_path.strip()

    langsmith_fleet_registry_path = config.get("langsmith_fleet_registry_path")
    if langsmith_fleet_registry_path is not None:
        if (
            not isinstance(langsmith_fleet_registry_path, str)
            or not langsmith_fleet_registry_path.strip()
        ):
            raise ValueError("langsmith_fleet_registry_path must be a non-empty string")
        validated["langsmith_fleet_registry_path"] = langsmith_fleet_registry_path.strip()

    numeric_fields = config.get("numeric_fields")
    if numeric_fields is not None:
        if isinstance(numeric_fields, str):
            numeric_fields = _parse_field_list([numeric_fields])
        elif isinstance(numeric_fields, list):
            if any(not isinstance(item, str) for item in numeric_fields):
                raise ValueError("numeric_fields must contain only strings")
            numeric_fields = [item.strip() for item in numeric_fields if item.strip()]
        else:
            raise ValueError("numeric_fields must be a list of strings or a string")
        validated["numeric_fields"] = numeric_fields or []

    thresholds = config.get("thresholds")
    if thresholds is not None:
        if not isinstance(thresholds, dict):
            raise ValueError("thresholds must be an object mapping metric names to thresholds")
        validated_thresholds: dict[str, dict[str, Any]] = {}
        for field, raw in thresholds.items():
            if not isinstance(field, str) or not field.strip():
                raise ValueError("thresholds keys must be non-empty strings")
            if not isinstance(raw, dict):
                raise ValueError(f"thresholds for {field} must be an object")
            ok_threshold = _as_number(raw.get("ok"))
            warn_threshold = _as_number(raw.get("warn"))
            if ok_threshold is None or warn_threshold is None:
                raise ValueError(f"thresholds for {field} must include ok and warn values")
            higher_is_better = raw.get("higher_is_better", True)
            if not isinstance(higher_is_better, bool):
                raise ValueError(f"thresholds for {field} higher_is_better must be boolean")
            if higher_is_better and ok_threshold < warn_threshold:
                raise ValueError(
                    f"thresholds for {field} must have ok >= warn when higher_is_better is true"
                )
            if not higher_is_better and ok_threshold > warn_threshold:
                raise ValueError(
                    f"thresholds for {field} must have ok <= warn when higher_is_better is false"
                )
            validated_thresholds[field.strip()] = {
                "ok": float(ok_threshold),
                "warn": float(warn_threshold),
                "higher_is_better": higher_is_better,
            }
        validated["thresholds"] = validated_thresholds

    return validated


def _resolve_config_paths(config: dict[str, Any], config_path: Path) -> dict[str, Any]:
    resolved = dict(config)
    for key in (
        "metrics_path",
        "output_path",
        "langsmith_fleet_records_path",
        "langsmith_fleet_registry_path",
    ):
        value = resolved.get(key)
        if not value:
            continue
        path = Path(value)
        if not path.is_absolute():
            resolved[key] = str((config_path.parent / path).resolve())
    return resolved


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate a weekly metrics dashboard from NDJSON logs."
    )
    parser.add_argument("--path", help="NDJSON metrics path")
    parser.add_argument("--output", help="Markdown output path")
    parser.add_argument(
        "--fields",
        nargs="*",
        help="Optional list of numeric fields to include (comma-separated or space-delimited).",
    )
    parser.add_argument("--config", help="Path to JSON config with defaults.")
    parser.add_argument(
        "--langsmith-fleet-records-path",
        help="Optional NDJSON path for langsmith-fleet/v1 records to append fleet status.",
    )
    parser.add_argument(
        "--langsmith-fleet-registry-path",
        help="Optional registry path for LangSmith fleet records.",
    )
    return parser


def main(argv: list[str]) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    config: dict[str, Any] = {}
    if args.config:
        try:
            config_path = Path(args.config)
            config = _resolve_config_paths(
                _validate_config(_load_config(config_path)),
                config_path,
            )
        except (OSError, ValueError) as exc:
            print(f"metrics_dashboard_generator: {exc}", file=sys.stderr)
            return 1

    metrics_path_value = args.path or config.get("metrics_path") or _DEFAULT_METRICS_PATH
    output_path_value = args.output or config.get("output_path") or _DEFAULT_OUTPUT_PATH
    fields = _parse_field_list(args.fields)
    if fields is None:
        fields = config.get("numeric_fields")
    thresholds = config.get("thresholds")
    fleet_records_path_value = args.langsmith_fleet_records_path or config.get(
        "langsmith_fleet_records_path"
    )
    fleet_registry_path_value = args.langsmith_fleet_registry_path or config.get(
        "langsmith_fleet_registry_path"
    )

    metrics_path = Path(metrics_path_value)
    if not metrics_path.exists():
        print(
            f"metrics_dashboard_generator: metrics file not found: {metrics_path}",
            file=sys.stderr,
        )
        return 1

    dashboard, errors = build_dashboard_from_path(
        metrics_path,
        numeric_fields=fields,
        thresholds=thresholds,
        fleet_records_path=Path(fleet_records_path_value) if fleet_records_path_value else None,
        fleet_registry_path=Path(fleet_registry_path_value) if fleet_registry_path_value else None,
    )
    if errors:
        print(f"metrics_dashboard_generator: parse errors: {errors}", file=sys.stderr)

    output_path = Path(output_path_value)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(dashboard, encoding="utf-8")
    print(f"Wrote metrics dashboard to {output_path}")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main(sys.argv[1:]))
