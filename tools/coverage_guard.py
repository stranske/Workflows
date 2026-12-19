#!/usr/bin/env python3
"""Coverage guard script for maintaining baseline breach issues.

This script compares current coverage against a baseline and creates/updates
a tracking issue when coverage falls below the threshold.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_FILE_JSON_ERRORS = (FileNotFoundError, json.JSONDecodeError)
_OVERFLOW_VALUE_ERRORS = (OverflowError, ValueError)
_RUNTIME_SUBPROCESS_ERRORS = (RuntimeError, subprocess.CalledProcessError)


DEFAULT_TREND_PATH = Path("coverage-trend.json")
DEFAULT_COVERAGE_PATH = Path("coverage.json")
DEFAULT_BASELINE_PATH = Path("config/coverage-baseline.json")
DEFAULT_HISTORY_PATH = Path("coverage-trend-history.ndjson")
DEFAULT_BASELINE = 80.0
DEFAULT_WARN_DROP = 1.0
DEFAULT_RECOVERY_DAYS = 3


@dataclass(frozen=True)
class BaselineConfig:
    """Coverage baseline settings used by guard comments and issue policy."""

    baseline: float
    warn_drop: float
    recovery_days: int


@dataclass(frozen=True)
class CoverageSnapshot:
    """Current coverage state relative to the configured baseline."""

    current: float
    baseline: float
    delta: float


@dataclass(frozen=True)
class FileCoverage:
    """Coverage details for a file that needs attention."""

    path: str
    percent: float
    covered: int
    total: int
    missing: int


def _load_json(path: Path) -> dict[str, Any]:
    """Load JSON from a file, returning empty dict on error."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except _FILE_JSON_ERRORS:
        return {}
    return payload if isinstance(payload, dict) else {}


def _load_ndjson(path: Path) -> list[dict[str, Any]]:
    """Load newline-delimited JSON records from a file."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    records = []
    for line in lines:
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            records.append(payload)
    return records


def _to_float(value: Any, default: float = 0.0) -> float:
    """Return a finite float for numeric-ish values."""
    parsed = _parse_finite_float(value)
    return parsed if parsed is not None else default


def _parse_finite_float(value: Any) -> float | None:
    """Parse a finite float or return None for missing/invalid values."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        parsed = float(value)
    elif isinstance(value, str):
        try:
            parsed = float(value)
        except _OVERFLOW_VALUE_ERRORS:
            return None
    else:
        return None
    return parsed if math.isfinite(parsed) else None


def _to_int(value: Any, default: int = 0) -> int:
    """Return an integer for numeric-ish values."""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return default
        return int(value)
    if isinstance(value, str):
        try:
            parsed = float(value)
            if not math.isfinite(parsed):
                return default
            return int(parsed)
        except _OVERFLOW_VALUE_ERRORS:
            return default
    return default


def load_baseline(path: Path) -> BaselineConfig:
    """Load baseline configuration with conservative defaults."""
    payload = _load_json(path)
    baseline = _to_float(payload.get("line", payload.get("coverage")), DEFAULT_BASELINE)
    warn_drop = _to_float(payload.get("warn_drop"), DEFAULT_WARN_DROP)
    recovery_days = max(
        DEFAULT_RECOVERY_DAYS,
        _to_int(
            payload.get(
                "recovery_days",
                payload.get("recovery_window", payload.get("recovery_runs")),
            ),
            DEFAULT_RECOVERY_DAYS,
        ),
    )
    return BaselineConfig(
        baseline=baseline,
        warn_drop=warn_drop,
        recovery_days=recovery_days,
    )


def is_coverage_breach(current: float, baseline: float, warn_drop: float) -> bool:
    """Return whether coverage falls more than ``warn_drop`` points below baseline."""
    return current < baseline - warn_drop


def compute_top_files(coverage_data: dict[str, Any], limit: int = 15) -> list[FileCoverage]:
    """Return the most useful file-level coverage rows for issue comments."""
    files = coverage_data.get("files", {})
    if not isinstance(files, dict) or limit <= 0:
        return []

    rows: list[FileCoverage] = []
    for filepath, data in files.items():
        if not isinstance(filepath, str) or not isinstance(data, dict):
            continue
        summary = data.get("summary", {})
        if not isinstance(summary, dict):
            continue
        percent = _parse_finite_float(summary.get("percent_covered"))
        if percent is None:
            continue
        covered = _to_int(summary.get("covered_lines"))
        missing = _to_int(summary.get("missing_lines"))
        total = _to_int(summary.get("num_statements"), covered + missing)
        if total <= 0:
            total = covered + missing
        rows.append(
            FileCoverage(
                path=filepath,
                percent=percent,
                covered=covered,
                total=total,
                missing=missing,
            )
        )

    if any(row.missing > 0 for row in rows):
        rows = [row for row in rows if row.missing > 0]
        rows.sort(key=lambda row: (-row.missing, row.percent, row.path))
    else:
        rows.sort(key=lambda row: (-row.total, row.percent, row.path))
    return rows[:limit]


def build_update_comment(
    snapshot: CoverageSnapshot,
    config: BaselineConfig,
    *,
    below_baseline: bool,
    date: dt.date,
    run_url: str,
    recovery_progress: str | None,
    top_files: list[FileCoverage],
) -> str:
    """Build the durable coverage issue update comment."""
    status = "Below baseline" if below_baseline else "At or above baseline"
    lines = [
        "## Coverage guard update",
        "",
        f"Date: {date.isoformat()}",
        f"Status: {status}",
        f"Current coverage: {snapshot.current:.2f}%",
        f"Baseline coverage: {snapshot.baseline:.2f}%",
        f"Delta vs baseline: {snapshot.delta:+.2f} pts",
        f"Warning threshold: {config.warn_drop:.2f} pts",
        f"Recovery window: {config.recovery_days} days",
    ]
    if recovery_progress:
        lines.append(f"Recovery progress: {recovery_progress}")
    if run_url:
        lines.append(f"Run: {run_url}")

    lines.extend(["", "### Top changed files"])
    if top_files:
        lines.extend(
            [
                "",
                "| File | Coverage | Covered | Missing | Total |",
                "| --- | ---: | ---: | ---: | ---: |",
            ]
        )
        for item in top_files:
            lines.append(
                f"| `{item.path}` | {item.percent:.2f}% | {item.covered} | "
                f"{item.missing} | {item.total} |"
            )
    else:
        lines.append("")
        lines.append("Top changed files unavailable.")
    return "\n".join(lines)


def build_recovered_comment(
    snapshot: CoverageSnapshot,
    config: BaselineConfig,
    date: dt.date,
) -> str:
    """Build the comment used when closing a recovered coverage issue."""
    return "\n".join(
        [
            "Coverage recovered above baseline.",
            "",
            f"Date: {date.isoformat()}",
            f"Current coverage: {snapshot.current:.2f}%",
            f"Baseline coverage: {snapshot.baseline:.2f}%",
            f"Delta vs baseline: {snapshot.delta:+.2f} pts",
            f"Recovered for {config.recovery_days} consecutive days.",
            "",
            "Closing this issue.",
        ]
    )


def _get_hotspots(coverage_data: dict[str, Any], limit: int = 15) -> list[dict[str, Any]]:
    """Extract files with lowest coverage from coverage.json."""
    files = coverage_data.get("files", {})
    if not isinstance(files, dict):
        return []
    hotspots = []

    for filepath, data in files.items():
        if not isinstance(data, dict):
            continue
        summary = data.get("summary", {})
        if not isinstance(summary, dict):
            continue
        percent = _parse_finite_float(summary.get("percent_covered"))
        if percent is None:
            continue
        missing = _to_int(summary.get("missing_lines"))
        hotspots.append(
            {
                "file": filepath,
                "coverage": percent,
                "missing_lines": missing,
            }
        )

    # Sort by coverage ascending (lowest first)
    hotspots.sort(key=lambda x: x["coverage"])
    return hotspots[:limit]


def _format_issue_body(
    current: float,
    baseline: float,
    delta: float,
    hotspots: list[dict[str, Any]],
    run_url: str,
) -> str:
    """Format the issue body with coverage summary and hotspots."""
    status_emoji = "✅" if current >= baseline else "❌"

    body = f"""## Coverage Baseline Breach Report

{status_emoji} **Current Coverage: {current:.2f}%** (baseline: {baseline:.2f}%, delta: {delta:+.2f}%)

### Summary

| Metric | Value |
|--------|-------|
| Current | {current:.2f}% |
| Baseline | {baseline:.2f}% |
| Delta | {delta:+.2f}% |
| Status | {"Pass ✅" if current >= baseline else "Below baseline ❌"} |

### Low Coverage Hotspots

These files have the lowest coverage and are candidates for additional tests:

| File | Coverage | Missing Lines |
|------|----------|---------------|
"""

    for spot in hotspots:
        body += f"| `{spot['file']}` | {spot['coverage']:.1f}% | {spot['missing_lines']} |\n"

    if not hotspots:
        body += "| _(no files with low coverage)_ | - | - |\n"

    source_section = (
        f"\n### Source\n\n[Gate Workflow Run]({run_url})\n"
        if run_url
        else "\n### Source\n\nRun URL unavailable.\n"
    )

    body += f"""

### Actions

- [ ] Review hotspot files and add tests for uncovered code
- [ ] Update baseline once coverage improves
{source_section}

---
_This issue is automatically updated by the coverage guard workflow._
"""
    return body


def _format_recovery_body(
    current: float,
    baseline: float,
    recovery_threshold: float,
    delta: float,
    run_url: str,
) -> str:
    """Format a concise recovery comment for closing a breach issue."""
    source_line = f"\n\n[Gate Workflow Run]({run_url})" if run_url else ""
    if current >= baseline:
        headline = "Coverage has recovered to or above the configured baseline."
    else:
        headline = "Coverage has recovered to the configured warning threshold."
    return f"""{headline}

| Metric | Value |
|--------|-------|
| Current | {current:.2f}% |
| Baseline | {baseline:.2f}% |
| Recovery threshold | {recovery_threshold:.2f}% |
| Delta | {delta:+.2f}% |

Closing the coverage baseline breach issue.{source_line}
"""


def _normalize_labels(labels: list[str] | None) -> list[str]:
    """Return non-empty labels with stable order and duplicates removed."""
    normalized = []
    seen = set()
    for label in labels or []:
        value = label.strip()
        if not value or value in seen:
            continue
        normalized.append(value)
        seen.add(value)
    return normalized


def _find_existing_issue(
    repo: str,
    title: str,
    labels: list[str] | None = None,
) -> dict[str, Any] | None:
    """Find an existing issue by title using gh CLI."""
    escaped_title = title.replace("\\", "\\\\").replace('"', '\\"')
    search_query = f'"{escaped_title}" in:title'
    normalized_labels = _normalize_labels(labels)
    label_args = []
    for label in normalized_labels:
        label_args.extend(["--label", label])
    for state in ("open", "all"):
        search_result = subprocess.run(
            [
                "gh",
                "issue",
                "list",
                "--repo",
                repo,
                "--state",
                state,
                "--search",
                search_query,
                *label_args,
                "--json",
                "number,title,state",
                "--limit",
                "200",
            ],
            capture_output=True,
            text=True,
        )

        if search_result.returncode != 0:
            error_message = search_result.stderr.strip() or "unknown gh error"
            if label_args:
                print(
                    "Failed to search for labeled existing issues; retrying title-only search: "
                    f"{error_message}",
                    file=sys.stderr,
                )
                return _find_existing_issue(repo, title, labels=[])
            print(f"Failed to search for existing issues: {error_message}", file=sys.stderr)
            raise RuntimeError("gh issue list failed")

        try:
            existing_issues = (
                json.loads(search_result.stdout) if search_result.stdout.strip() else []
            )
        except json.JSONDecodeError as exc:
            print("Failed to parse gh issue list output as JSON.", file=sys.stderr)
            if search_result.stderr.strip():
                print(search_result.stderr.strip(), file=sys.stderr)
            raise RuntimeError("gh issue list returned invalid JSON") from exc

        for issue in existing_issues:
            if issue.get("title") == title:
                return issue

    if label_args:
        print(
            "No exact labeled coverage issue match found; retrying title-only search",
            file=sys.stderr,
        )
        return _find_existing_issue(repo, title, labels=[])

    return None


def _find_or_create_issue(repo: str, title: str, body: str, labels: list[str]) -> None:
    """Find existing issue or create a new one using gh CLI."""
    labels = _normalize_labels(labels)
    existing_issue = _find_existing_issue(repo, title, labels=labels)

    if existing_issue:
        issue_number = existing_issue["number"]
        if str(existing_issue.get("state", "")).upper() == "CLOSED":
            subprocess.run(
                ["gh", "issue", "reopen", str(issue_number), "--repo", repo],
                check=True,
            )
        subprocess.run(
            ["gh", "issue", "edit", str(issue_number), "--repo", repo, "--body", body],
            check=True,
        )
        print(f"Updated issue #{issue_number}")
    else:
        # Create new issue
        label_args = []
        for label in labels:
            label_args.extend(["--label", label])

        create_command = [
            "gh",
            "issue",
            "create",
            "--repo",
            repo,
            "--title",
            title,
            "--body",
            body,
            *label_args,
        ]
        try:
            subprocess.run(create_command, check=True, capture_output=True, text=True)
        except subprocess.CalledProcessError as exc:
            if not label_args:
                raise
            details = exc.stderr.strip() or exc.stdout.strip() or str(exc)
            print(
                f"Failed to create coverage issue with labels; retrying without labels: {details}",
                file=sys.stderr,
            )
            subprocess.run(
                [
                    "gh",
                    "issue",
                    "create",
                    "--repo",
                    repo,
                    "--title",
                    title,
                    "--body",
                    body,
                ],
                check=True,
            )
        print(f"Created new issue: {title}")


def _close_existing_issue(
    repo: str,
    title: str,
    body: str,
    labels: list[str] | None = None,
) -> None:
    """Close the existing baseline breach issue after coverage recovers."""
    existing_issue = _find_existing_issue(repo, title, labels=labels)
    if not existing_issue:
        print("Coverage recovered; no existing breach issue found")
        return

    issue_number = existing_issue["number"]
    if str(existing_issue.get("state", "")).upper() == "CLOSED":
        print(f"Coverage recovered; issue #{issue_number} is already closed")
        return

    subprocess.run(
        ["gh", "issue", "comment", str(issue_number), "--repo", repo, "--body", body],
        check=True,
    )
    subprocess.run(
        [
            "gh",
            "issue",
            "close",
            str(issue_number),
            "--repo",
            repo,
            "--reason",
            "completed",
        ],
        check=True,
    )
    print(f"Closed recovered issue #{issue_number}")


def _coverage_value_for_recovery(record: dict[str, Any]) -> float | None:
    """Return the best available coverage value for recovery-window checks."""
    for key in (
        "current",
        "line",
        "lines",
        "worst_job_coverage",
        "avg_coverage",
        "coverage",
        "percent_covered",
    ):
        value = _parse_finite_float(record.get(key))
        if value is not None:
            return value
    return None


def _recovery_window_satisfied(
    trend_data: dict[str, Any],
    baseline: float,
    recovery_window: int,
    history_records: list[dict[str, Any]] | None = None,
) -> bool:
    """Return whether recent coverage samples satisfy the configured recovery window."""
    if recovery_window <= 1:
        return True
    history = history_records if history_records is not None else trend_data.get("history")
    if not isinstance(history, list):
        history = []
    records = [record for record in history if isinstance(record, dict)]
    latest_key = _coverage_record_key(records[-1]) if records else None
    trend_key = _coverage_record_key(trend_data)
    if latest_key != trend_key:
        records.append(trend_data)
    if len(records) < recovery_window:
        return False
    recent = records[-recovery_window:]
    for record in recent:
        current = _coverage_value_for_recovery(record)
        if current is None or current < baseline:
            return False
    return True


def _coverage_record_key(record: dict[str, Any]) -> tuple[str, str | float | None]:
    """Return a stable identity for a coverage sample."""
    for key in ("run_id", "run_url", "workflow_run_id", "head_sha", "sha", "timestamp", "date"):
        value = record.get(key)
        if value not in (None, ""):
            return (key, str(value))
    return ("coverage", _coverage_value_for_recovery(record))


def _accumulate_recovery_history(
    trend_data: dict[str, Any],
    history_records: list[dict[str, Any]] | None,
    run_url: str,
    *,
    recovery_window: int = 1,
) -> list[dict[str, Any]]:
    """Retain the configured window (at least 30), replacing repeated run identities."""
    previous = history_records if history_records is not None else trend_data.get("history", [])
    sample = {key: value for key, value in trend_data.items() if key != "history"}
    if run_url:
        sample.setdefault("run_url", run_url)
    records: list[dict[str, Any]] = []
    for record in [*(previous if isinstance(previous, list) else []), sample]:
        if not isinstance(record, dict):
            continue
        key = _coverage_record_key(record)
        if key[0] != "coverage":
            records = [item for item in records if _coverage_record_key(item) != key]
        elif record is sample and records and _coverage_record_key(records[-1]) == key:
            records.pop()
        records.append(record)
    return records[-max(30, recovery_window) :]


def main(args: list[str] | None = None) -> int:
    """Main entry point for coverage guard."""
    parser = argparse.ArgumentParser(description="Coverage guard - maintain baseline breach issues")
    parser.add_argument("--repo", required=True, help="Repository (owner/repo)")
    parser.add_argument(
        "--trend-path",
        type=Path,
        default=DEFAULT_TREND_PATH,
        help="Path to coverage-trend.json",
    )
    parser.add_argument(
        "--coverage-path",
        type=Path,
        default=DEFAULT_COVERAGE_PATH,
        help="Path to coverage.json",
    )
    parser.add_argument(
        "--baseline-path",
        type=Path,
        default=DEFAULT_BASELINE_PATH,
        help="Path to coverage-baseline.json",
    )
    parser.add_argument(
        "--history-path",
        type=Path,
        default=DEFAULT_HISTORY_PATH,
        help="Path to coverage-trend-history.ndjson",
    )
    parser.add_argument("--run-url", default="", help="URL to the workflow run")
    parser.add_argument("--issue-title", default="[coverage] baseline breach", help="Issue title")
    parser.add_argument(
        "--issue-label",
        action="append",
        dest="issue_labels",
        default=None,
        help=(
            "Label to apply to coverage breach issues. Repeat for multiple labels; "
            "pass an empty value to disable default labels."
        ),
    )
    parser.add_argument(
        "--recovery-window",
        type=int,
        default=None,
        help="Number of consecutive recovered samples required before closing",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print issue body without creating")
    parsed = parser.parse_args(args)

    # Load trend data
    trend_data = {}
    if parsed.trend_path and parsed.trend_path.exists():
        trend_data = _load_json(parsed.trend_path)

    # Load coverage data for hotspots
    coverage_data = {}
    if parsed.coverage_path and parsed.coverage_path.exists():
        coverage_data = _load_json(parsed.coverage_path)

    # Load baseline
    baseline_data = {}
    if parsed.baseline_path and parsed.baseline_path.exists():
        baseline_data = _load_json(parsed.baseline_path)

    history_records = None
    if parsed.history_path and parsed.history_path.exists():
        history_records = _load_ndjson(parsed.history_path)

    if not trend_data:
        print("No coverage trend payload found; skipping coverage guard update")
        return 0

    # Extract values
    current = _parse_finite_float(trend_data.get("current"))
    if current is None:
        print("Coverage trend payload has no finite current value; skipping coverage guard update")
        return 0
    baseline = _parse_finite_float(baseline_data.get("line", baseline_data.get("coverage")))
    if baseline is None:
        baseline = _parse_finite_float(trend_data.get("baseline"))
    if baseline is None:
        print(
            "Coverage trend payload has no explicit finite baseline; "
            "skipping coverage guard issue update"
        )
        return 0
    delta = current - baseline
    baseline_config = load_baseline(parsed.baseline_path)
    warn_drop = baseline_config.warn_drop
    recovery_threshold = baseline - warn_drop
    configured_recovery_window = max(
        1,
        _to_int(
            (
                parsed.recovery_window
                if parsed.recovery_window is not None
                else baseline_data.get(
                    "recovery_window",
                    baseline_data.get("recovery_runs", baseline_data.get("recovery_days")),
                )
            ),
            baseline_config.recovery_days,
        ),
    )
    issue_labels = (
        _normalize_labels(parsed.issue_labels)
        if parsed.issue_labels is not None
        else ["coverage", "automated"]
    )

    # Get hotspots
    hotspots = _get_hotspots(coverage_data)

    # Format issue body
    body = _format_issue_body(current, baseline, delta, hotspots, parsed.run_url)

    if parsed.dry_run:
        print("=" * 60)
        print(f"Issue Title: {parsed.issue_title}")
        print("=" * 60)
        print(body)
        return 0

    history_records = _accumulate_recovery_history(
        trend_data, history_records, parsed.run_url, recovery_window=configured_recovery_window
    )
    parsed.history_path.parent.mkdir(parents=True, exist_ok=True)
    parsed.history_path.write_text(
        "".join(json.dumps(record) + "\n" for record in history_records), encoding="utf-8"
    )

    # Create or update issue
    if is_coverage_breach(current, baseline, warn_drop):
        try:
            _find_or_create_issue(
                repo=parsed.repo,
                title=parsed.issue_title,
                body=body,
                labels=issue_labels,
            )
        except _RUNTIME_SUBPROCESS_ERRORS as exc:
            print(f"Failed to create or update coverage issue: {exc}", file=sys.stderr)
            return 1
    else:
        if current < baseline:
            print(
                f"Coverage {current:.2f}% has not fallen more than {warn_drop:.2f} points "
                f"below baseline {baseline:.2f}% - evaluating recovery-window closure"
            )
        else:
            print(f"Coverage {current:.2f}% meets baseline {baseline:.2f}% - no open issue needed")
        recovery_check_threshold = baseline if current >= baseline else recovery_threshold
        if not _recovery_window_satisfied(
            history_records[-1],
            recovery_check_threshold,
            configured_recovery_window,
            history_records,
        ):
            recovered_records = sum(
                (value := _coverage_value_for_recovery(record)) is not None
                and value >= recovery_check_threshold
                for record in history_records[-configured_recovery_window:]
            )
            threshold_name = "baseline" if current >= baseline else "warning threshold"
            print(
                f"Coverage recovered, {recovered_records} of {configured_recovery_window} "
                f"records at or above the {threshold_name}; "
                "configured recovery window is not satisfied; "
                "leaving any breach issue open"
            )
            return 0
        try:
            _close_existing_issue(
                parsed.repo,
                parsed.issue_title,
                _format_recovery_body(
                    current,
                    baseline,
                    recovery_threshold,
                    delta,
                    parsed.run_url,
                ),
                labels=issue_labels,
            )
        except _RUNTIME_SUBPROCESS_ERRORS as exc:
            print(f"Failed to close recovered coverage issue: {exc}", file=sys.stderr)
            return 1

    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    sys.exit(main())
