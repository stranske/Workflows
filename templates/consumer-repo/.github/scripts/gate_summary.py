from __future__ import annotations

import json
import os
import re
import sys
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


@dataclass(slots=True)
class SummaryContext:
    doc_only: bool
    run_core: bool
    reason: str
    python_result: str
    docker_result: str
    docker_changed: bool
    artifacts_root: Path
    summary_path: Path | None
    output_path: Path | None
    python_required: bool = True
    docs_guard_result: str = "success"
    test_quality_result: str = "skipped"
    needs_json: str = ""
    delivery_seal_required: bool = False
    delivery_seal_valid: bool = True
    delivery_seal_reason: str = ""


@dataclass(slots=True)
class NeedsVerdict:
    state: str
    description: str
    failed_jobs: tuple[str, ...] = ()
    cancelled_jobs: tuple[str, ...] = ()


@dataclass(slots=True)
class SummaryResult:
    lines: list[str]
    state: str
    description: str
    cosmetic_failure: bool = False
    failure_checks: tuple[str, ...] = ()
    format_failure: bool = False


PRIORITY: dict[str, int] = {
    "failure": 0,
    "timed_out": 1,
    "cancelled": 2,
    "success": 3,
    "skipped": 4,
    "pending": 5,
}

STABLE_SYNC_BRANCHES = {"sync/workflows-candidate", "sync/workflows-delivery"}
DELIVERY_RECORD_PATTERN = re.compile(r"<!--\s*sync-pr-delivery-record:v1\s+([\s\S]*?)\s*-->")
_EVENT_PAYLOAD_READ_ERRORS = (OSError, json.JSONDecodeError)
_SUMMARY_JOB_PATH_ERRORS = (IndexError, ValueError)


def _delivery_seal_from_event(event_path: Path | None) -> tuple[bool, bool, str]:
    """Return whether a stable generated delivery is sealed to its exact head."""
    if event_path is None or not event_path.is_file():
        return False, True, ""
    try:
        payload = json.loads(event_path.read_text(encoding="utf-8"))
    except _EVENT_PAYLOAD_READ_ERRORS:
        return False, True, ""
    pull_request = payload.get("pull_request")
    if not isinstance(pull_request, Mapping):
        return False, True, ""
    head = pull_request.get("head")
    branch = str(head.get("ref") or "") if isinstance(head, Mapping) else ""
    if branch not in STABLE_SYNC_BRANCHES:
        return False, True, ""
    head_repository = (
        str(head.get("repo", {}).get("full_name") or "")
        if isinstance(head, Mapping) and isinstance(head.get("repo"), Mapping)
        else ""
    )
    base_repository = str(pull_request.get("base", {}).get("repo", {}).get("full_name") or "")
    if not head_repository or not base_repository or head_repository != base_repository:
        return True, False, "stable delivery must originate from the base repository"
    head_sha = str(head.get("sha") or "") if isinstance(head, Mapping) else ""
    body = str(pull_request.get("body") or "")
    match = DELIVERY_RECORD_PATTERN.search(body)
    if not match:
        return True, False, "missing delivery record"
    try:
        record = json.loads(match.group(1))
    except json.JSONDecodeError:
        return True, False, "invalid delivery record"
    if record.get("schema") != "sync-pr-delivery-record/v1":
        return True, False, "invalid delivery schema"
    if record.get("terminal_disposition"):
        return True, False, "terminal delivery record"
    delivery_state = record.get("delivery_state")
    if delivery_state != "sealed":
        # PR-body data must never become an output-file instruction or shell source.
        reason = (
            f"delivery state is {delivery_state}"
            if isinstance(delivery_state, str) and delivery_state in {"staging", "reviewing"}
            else "delivery state is missing or invalid"
        )
        return True, False, reason
    if not head_sha or record.get("sealed_head_sha") != head_sha:
        return True, False, "sealed head does not match the PR head"
    repository = base_repository
    if record.get("repository") != repository:
        return True, False, "delivery repository does not match the PR"
    try:
        lease_expires_at = datetime.fromisoformat(
            str(record.get("lease_expires_at") or "").replace("Z", "+00:00")
        )
    except ValueError:
        return True, False, "delivery lease is invalid"
    if lease_expires_at.tzinfo is None:
        return True, False, "delivery lease is invalid"
    if lease_expires_at <= datetime.now(UTC):
        return True, False, "delivery lease expired"
    return True, True, "exact head sealed"


def _normalize(value: str | None, default: str = "unknown") -> str:
    if value is None:
        return default
    stripped = value.strip().lower()
    return stripped or default


def _emoji(outcome: str) -> str:
    return {
        "success": "✅",
        "skipped": "⏭️",
        "failure": "❌",
        "cancelled": "⏹️",
        "timed_out": "⏱️",
        "pending": "⏳",
    }.get(outcome, "❔")


def _friendly(outcome: str) -> str:
    return outcome.replace("_", " ") if outcome else "unknown"


def evaluate_needs_verdict(needs: Mapping[str, Mapping[str, object]]) -> NeedsVerdict:
    """Fail when any upstream Gate job failed; treat skipped as passed."""
    failed: list[str] = []
    cancelled: list[str] = []
    for job_name in sorted(needs):
        job = needs[job_name]
        if not isinstance(job, Mapping):
            continue
        result = _normalize(str(job.get("result") or ""), "")
        if result == "failure":
            failed.append(job_name)
        elif result == "cancelled":
            cancelled.append(job_name)
    if failed:
        label = ", ".join(failed)
        return NeedsVerdict(
            state="failure",
            description=f"Gate job failed: {label}.",
            failed_jobs=tuple(failed),
            cancelled_jobs=tuple(cancelled),
        )
    if cancelled:
        label = ", ".join(cancelled)
        return NeedsVerdict(
            state="pending",
            description=f"Gate job cancelled: {label}; waiting for rerun.",
            cancelled_jobs=tuple(cancelled),
        )
    return NeedsVerdict(state="success", description="All Gate jobs succeeded.")


def evaluate_needs_verdict_json(raw: str) -> NeedsVerdict:
    if not raw or raw == "null":
        return NeedsVerdict(state="success", description="All Gate jobs succeeded.")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return NeedsVerdict(state="success", description="All Gate jobs succeeded.")
    if isinstance(payload, Mapping):
        return evaluate_needs_verdict(payload)
    return NeedsVerdict(state="success", description="All Gate jobs succeeded.")


def _write_needs_verdict_outputs(verdict: NeedsVerdict) -> None:
    output_path = _resolve_path("GITHUB_OUTPUT")
    if output_path is None:
        return
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("a", encoding="utf-8") as handle:
        handle.write(f"state={verdict.state}\n")
        handle.write(f"description={verdict.description}\n")
        if verdict.failed_jobs:
            handle.write("failed_jobs=" + ",".join(verdict.failed_jobs) + "\n")
        else:
            handle.write("failed_jobs=\n")


def _needs_verdict_from_context(context: SummaryContext) -> NeedsVerdict | None:
    if not context.needs_json:
        return None
    verdict = evaluate_needs_verdict_json(context.needs_json)
    if verdict.state == "success":
        return None
    return verdict


def _should_inspect_cosmetic_artifacts(
    context: SummaryContext,
    *,
    needs_verdict: NeedsVerdict | None = None,
) -> bool:
    python_result = _normalize(context.python_result or "success")
    if python_result not in ("success", "skipped"):
        return True
    if needs_verdict is None:
        return False
    return any(job in needs_verdict.failed_jobs for job in ("python-ci", "python-ci-grammar"))


def _cosmetic_repair_classification(
    context: SummaryContext,
) -> tuple[bool, tuple[str, ...], bool]:
    records = _load_summary_records(context.artifacts_root)
    cosmetic_failure, failure_checks = _detect_cosmetic_failure(records)
    return cosmetic_failure, failure_checks, "format" in failure_checks


def _summary_result_for_needs_verdict(
    context: SummaryContext,
    needs_verdict: NeedsVerdict,
    *,
    lines: list[str] | None = None,
) -> SummaryResult:
    cosmetic_failure = False
    failure_checks: tuple[str, ...] = ()
    format_failure = False
    if _should_inspect_cosmetic_artifacts(context, needs_verdict=needs_verdict):
        cosmetic_failure, failure_checks, format_failure = _cosmetic_repair_classification(context)
    return SummaryResult(
        lines=lines if lines is not None else ["### Gate status", needs_verdict.description],
        state=needs_verdict.state,
        description=needs_verdict.description,
        cosmetic_failure=cosmetic_failure,
        failure_checks=failure_checks,
        format_failure=format_failure,
    )


def _pick_best(outcomes: Iterable[str]) -> str:
    best = "pending"
    for outcome in outcomes:
        candidate = outcome or "pending"
        if PRIORITY.get(candidate, 99) < PRIORITY.get(best, 99):
            best = candidate
    return best


def _aggregate(entries: Iterable[tuple[str, str]]) -> tuple[str, str]:
    pairs = list(entries)
    best = _pick_best([outcome for _, outcome in pairs])
    detail = ", ".join(f"{runtime}: {_friendly(outcome)}" for runtime, outcome in sorted(pairs))
    return best, detail or "no runs"


def _normalize_check_outcome(section: Mapping[str, object] | None) -> str:
    if isinstance(section, Mapping):
        outcome = section.get("outcome")
        if isinstance(outcome, str):
            return _normalize(outcome)
    return "unknown"


def _load_summary_records(artifacts_root: Path) -> list[dict]:
    records: list[dict] = []
    base = artifacts_root / "downloads"
    if not base.exists():
        return records

    for path in sorted(base.rglob("**/summary.json")):
        try:
            job_name = path.relative_to(artifacts_root).parts[1]
        except _SUMMARY_JOB_PATH_ERRORS:
            job_name = "unknown"

        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue

        if isinstance(data, dict):
            data.setdefault("job_name", job_name)
            records.append(data)

    return records


def _detect_cosmetic_failure(
    records: Iterable[Mapping[str, object]],
) -> tuple[bool, tuple[str, ...]]:
    allowed_failures = {"format", "lint"}
    benign_outcomes = {"success", "skipped", "pending"}
    cosmetic_hits: set[str] = set()
    has_records = False

    for record in records:
        if not isinstance(record, Mapping):
            continue
        has_records = True
        checks = record.get("checks")
        if not isinstance(checks, Mapping):
            return False, ()

        for name, section in checks.items():
            outcome = _normalize_check_outcome(section if isinstance(section, Mapping) else None)
            if outcome in benign_outcomes:
                continue
            if name in allowed_failures and outcome == "failure":
                cosmetic_hits.add(str(name))
                continue
            return False, ()

    if not has_records or not cosmetic_hits:
        return False, ()

    return True, tuple(sorted(cosmetic_hits))


def _collect_table(
    records: Iterable[Mapping[str, object]],
) -> tuple[
    list[str],
    list[tuple[str, str]],
    list[tuple[str, str]],
    list[tuple[str, str]],
    list[tuple[str, str]],
    list[str],
    dict[str, list[str]],
]:
    table = [
        "| Runtime | Lint | Type | Tests | Coverage min | Coverage % |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    lint_entries: list[tuple[str, str]] = []
    type_entries: list[tuple[str, str]] = []
    test_entries: list[tuple[str, str]] = []
    coverage_entries: list[tuple[str, str]] = []
    coverage_percents: list[str] = []
    job_results: dict[str, list[str]] = {}

    for record in sorted(records, key=lambda item: str(item.get("python_version", ""))):
        runtime = str(record.get("python_version", "unknown"))
        job_name = str(record.get("job_name") or runtime)
        checks = record.get("checks") if isinstance(record.get("checks"), Mapping) else {}

        def _check(name: str, checks_map=checks) -> str:
            return _normalize_check_outcome(
                checks_map.get(name) if isinstance(checks_map, Mapping) else None
            )

        lint = _check("lint")
        typing = _check("type_check")
        tests = _check("tests")
        coverage_min = _check("coverage_minimum")

        lint_entries.append((runtime, lint))
        type_entries.append((runtime, typing))
        test_entries.append((runtime, tests))
        coverage_entries.append((runtime, coverage_min))
        job_results.setdefault(job_name, []).extend([lint, typing, tests, coverage_min])

        coverage_info = (
            record.get("coverage") if isinstance(record.get("coverage"), Mapping) else {}
        )
        percent = coverage_info.get("percent") if isinstance(coverage_info, Mapping) else None
        if isinstance(percent, (int, float)):
            coverage_percents.append(f"{runtime}: {percent:.2f}%")
            percent_display = f"{percent:.2f}%"
        else:
            percent_display = "—"

        row = (
            f"| {runtime}"
            f" | {_emoji(lint)} {_friendly(lint)}"
            f" | {_emoji(typing)} {_friendly(typing)}"
            f" | {_emoji(tests)} {_friendly(tests)}"
            f" | {_emoji(coverage_min)} {_friendly(coverage_min)}"
            f" | {percent_display} |"
        )
        table.append(row)

    return (
        table,
        lint_entries,
        type_entries,
        test_entries,
        coverage_entries,
        coverage_percents,
        job_results,
    )


def _doc_only_lines(reason: str, docs_guard_result: str = "success") -> list[str]:
    if not reason:
        reason = "docs_only"
    note = (
        "Docs-only change detected; heavy checks skipped."
        if reason == "docs_only"
        else f"Docs-only change detected; heavy checks skipped ({reason})."
    )
    lines = [
        "### Gate status",
        note,
        "Docs-only fast-pass engaged; heavy jobs were skipped.",
        "| Job | Result |",
        "| --- | --- |",
        "| docs-only | success |",
        f"| docs-guard | {_friendly(docs_guard_result)} |",
    ]
    return lines


def _append_job_table(
    lines: list[str],
    job_results: Mapping[str, Iterable[str]],
    docs_guard_result: str,
    docker_result: str,
    test_quality_result: str,
) -> None:
    lines.append("")
    lines.append("| Job | Result |")
    lines.append("| --- | --- |")
    for job_name, outcomes in sorted(job_results.items()):
        result = _pick_best(outcomes)
        lines.append(f"| {job_name} | {_friendly(result)} |")
    lines.append(f"| docs-guard | {_friendly(docs_guard_result)} |")
    lines.append(f"| docker-smoke | {_friendly(docker_result)} |")
    lines.append(f"| test-quality | {_friendly(test_quality_result)} |")


def _active_lines(
    table: list[str],
    lint_entries: Iterable[tuple[str, str]],
    type_entries: Iterable[tuple[str, str]],
    test_entries: Iterable[tuple[str, str]],
    coverage_entries: Iterable[tuple[str, str]],
    coverage_percents: Iterable[str],
    job_results: Mapping[str, list[str]],
    docs_guard_result: str = "success",
    docker_result: str = "skipped",
    test_quality_result: str = "skipped",
) -> list[str]:
    lines = ["### Gate status", *table]
    _append_job_table(lines, job_results, docs_guard_result, docker_result, test_quality_result)

    lint_status, lint_detail = _aggregate(lint_entries)
    type_status, type_detail = _aggregate(type_entries)
    test_status, test_detail = _aggregate(test_entries)
    coverage_status, coverage_detail = _aggregate(coverage_entries)

    lines.append("")
    lines.append(f"- Lint: {_emoji(lint_status)} {_friendly(lint_status)} ({lint_detail})")
    lines.append(f"- Type check: {_emoji(type_status)} {_friendly(type_status)} ({type_detail})")
    lines.append(f"- Tests: {_emoji(test_status)} {_friendly(test_status)} ({test_detail})")
    cov_emoji = _emoji(coverage_status)
    cov_text = _friendly(coverage_status)
    lines.append(f"- Coverage minimum: {cov_emoji} {cov_text} ({coverage_detail})")
    coverage_summary = list(coverage_percents)
    if coverage_summary:
        lines.append(f"- Reported coverage: {', '.join(coverage_summary)}")

    return lines


def summarize(context: SummaryContext) -> SummaryResult:
    docs_guard_result = _normalize(context.docs_guard_result or "success")

    needs_verdict = _needs_verdict_from_context(context)
    if needs_verdict is not None:
        return _summary_result_for_needs_verdict(context, needs_verdict)

    if context.delivery_seal_required and not context.delivery_seal_valid:
        reason = context.delivery_seal_reason or "exact-head seal missing"
        return SummaryResult(
            lines=[
                "### Gate status",
                f"Generated delivery hold: {_emoji('failure')} {reason}.",
                "Maint 71 must complete bounded review settlement and seal this exact head.",
            ],
            state="failure",
            description=f"Generated delivery is not sealed: {reason}.",
        )

    if context.doc_only or not context.run_core:
        lines = _doc_only_lines(context.reason, docs_guard_result)
        description = (
            "Gate fast-pass: docs-only change detected; heavy checks skipped."
            if context.reason == "docs_only"
            else f"Docs-only change; heavy checks skipped ({context.reason or 'docs_only'})."
        )
        if docs_guard_result == "cancelled":
            return SummaryResult(
                lines=lines,
                state="pending",
                description="Docs guard cancelled; waiting for rerun.",
            )
        if docs_guard_result not in ("success", "skipped"):
            return SummaryResult(
                lines=lines,
                state="failure",
                description=f"Docs guard result: {docs_guard_result}.",
            )
        needs_verdict = _needs_verdict_from_context(context)
        if needs_verdict is not None:
            return _summary_result_for_needs_verdict(context, needs_verdict, lines=lines)
        test_quality_result = _normalize(context.test_quality_result or "skipped")
        if test_quality_result == "cancelled":
            return SummaryResult(
                lines=lines,
                state="pending",
                description="Test-quality cancelled; waiting for rerun.",
            )
        if test_quality_result not in ("success", "skipped"):
            return SummaryResult(
                lines=lines,
                state="failure",
                description=f"Test-quality result: {test_quality_result}.",
            )
        return SummaryResult(lines=lines, state="success", description=description)

    records = _load_summary_records(context.artifacts_root)
    has_records = bool(records)

    (
        table,
        lint_entries,
        type_entries,
        test_entries,
        coverage_entries,
        coverage_percents,
        job_results,
    ) = _collect_table(records)

    lines = _active_lines(
        table,
        lint_entries,
        type_entries,
        test_entries,
        coverage_entries,
        coverage_percents,
        job_results,
        docs_guard_result,
        context.docker_result,
        context.test_quality_result,
    )

    state = "success"
    description = "All Gate checks succeeded."

    python_result = _normalize(context.python_result or "success")
    optional_python_skipped = not context.python_required and python_result == "skipped"
    docker_result_norm = _normalize(context.docker_result or "skipped")
    test_quality_result = _normalize(context.test_quality_result or "skipped")
    cosmetic_failure = False
    failure_checks: tuple[str, ...] = ()
    format_failure = False

    if docs_guard_result == "cancelled":
        state = "pending"
        description = "Docs guard cancelled; waiting for rerun."
    elif docs_guard_result not in ("success", "skipped"):
        state = "failure"
        description = f"Docs guard result: {docs_guard_result}."
    # Python CI skipped is OK when path classification says no Python-relevant
    # files changed.
    elif optional_python_skipped:
        lines.append("- Python CI skipped: no Python-code changes detected.")
    elif python_result in {"cancelled", "abandoned"}:
        state = "pending"
        description = f"Python CI {python_result}; waiting for rerun."
    elif python_result not in ("success", "skipped") or (
        python_result == "skipped" and context.run_core
    ):
        if python_result == "skipped" and context.run_core and not has_records:
            state = "pending"
            description = "Python CI skipped; waiting for rerun."
        else:
            state = "failure"
            description = f"Python CI result: {python_result}."
            cosmetic_failure, failure_checks = _detect_cosmetic_failure(records)
            format_failure = "format" in failure_checks
    elif not context.docker_changed:
        lines.append("- Docker smoke skipped: no Docker-related changes detected.")

    if (
        state == "success"
        and context.docker_changed
        and (not optional_python_skipped or docker_result_norm in {"failure", "cancelled"})
    ):
        if docker_result_norm == "cancelled":
            state = "pending"
            description = "Docker smoke cancelled; waiting for rerun."
        elif docker_result_norm != "success":
            state = "failure"
            description = f"Docker smoke result: {docker_result_norm}."

    if state == "success":
        if test_quality_result == "cancelled":
            state = "pending"
            description = "Test-quality cancelled; waiting for rerun."
        elif test_quality_result not in ("success", "skipped"):
            state = "failure"
            description = f"Test-quality result: {test_quality_result}."

    adjusted_lines = []
    for line in lines:
        if line.startswith("| docker-smoke"):
            adjusted_lines.append(f"| docker-smoke | {_friendly(docker_result_norm)} |")
        elif line.startswith("| test-quality"):
            adjusted_lines.append(f"| test-quality | {_friendly(test_quality_result)} |")
        else:
            adjusted_lines.append(line)

    return SummaryResult(
        lines=adjusted_lines,
        state=state,
        description=description,
        cosmetic_failure=cosmetic_failure,
        failure_checks=failure_checks,
        format_failure=format_failure,
    )


def _resolve_path(env_var: str) -> Path | None:
    value = os.environ.get(env_var)
    if not value:
        return None
    return Path(value)


def build_context() -> SummaryContext:
    doc_only = _normalize(os.environ.get("DOC_ONLY"), "false") == "true"
    run_core = _normalize(os.environ.get("RUN_CORE"), "true") == "true"
    reason = os.environ.get("REASON") or ""
    python_result = os.environ.get("PYTHON_RESULT") or "skipped"
    docs_guard_result = os.environ.get("DOCS_GUARD_RESULT") or "success"
    docker_result = os.environ.get("DOCKER_RESULT") or "skipped"
    test_quality_result = os.environ.get("TEST_QUALITY_RESULT") or "skipped"
    docker_changed = _normalize(os.environ.get("DOCKER_CHANGED"), "false") == "true"
    python_required = _normalize(os.environ.get("PYTHON_REQUIRED"), "true") == "true"
    artifacts_root = Path(os.environ.get("GATE_ARTIFACTS_ROOT", "gate_artifacts"))
    summary_path = _resolve_path("GITHUB_STEP_SUMMARY")
    output_path = _resolve_path("GITHUB_OUTPUT")
    delivery_seal_required, delivery_seal_valid, delivery_seal_reason = _delivery_seal_from_event(
        _resolve_path("GITHUB_EVENT_PATH")
    )
    if _normalize(os.environ.get("DELIVERY_SEAL_RESULT"), "success") == "failure":
        # Keep the event's reason only when it is itself a failure; a valid body record
        # reports "exact head sealed", which must not explain a failed seal job.
        if not delivery_seal_required or delivery_seal_valid:
            delivery_seal_reason = "generated delivery seal job failed"
        delivery_seal_required = True
        delivery_seal_valid = False

    return SummaryContext(
        doc_only=doc_only,
        run_core=run_core,
        reason=reason,
        python_result=python_result,
        docs_guard_result=docs_guard_result,
        docker_result=docker_result,
        test_quality_result=test_quality_result,
        needs_json=os.environ.get("GATE_NEEDS_JSON") or "",
        docker_changed=docker_changed,
        artifacts_root=artifacts_root,
        summary_path=summary_path,
        output_path=output_path,
        python_required=python_required,
        delivery_seal_required=delivery_seal_required,
        delivery_seal_valid=delivery_seal_valid,
        delivery_seal_reason=delivery_seal_reason,
    )


def _write_summary(result: SummaryResult, summary_path: Path | None) -> None:
    if summary_path is None:
        return
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    with summary_path.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(result.lines) + "\n")


def _write_outputs(result: SummaryResult, output_path: Path | None) -> None:
    if output_path is None:
        return
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("a", encoding="utf-8") as handle:
        handle.write(f"state={result.state}\n")
        description = result.description
        if "\n" in description or "\r" in description:
            delimiter = f"gate_description_{uuid.uuid4().hex}"
            while delimiter in description:
                delimiter = f"gate_description_{uuid.uuid4().hex}"
            handle.write(f"description<<{delimiter}\n{description}\n{delimiter}\n")
        else:
            handle.write(f"description={description}\n")
        handle.write(f"cosmetic_failure={'true' if result.cosmetic_failure else 'false'}\n")
        if result.failure_checks:
            handle.write("failure_checks=" + ",".join(result.failure_checks) + "\n")
        else:
            handle.write("failure_checks=\n")
        handle.write(f"format_failure={'true' if result.format_failure else 'false'}\n")


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--needs-verdict":
        verdict = evaluate_needs_verdict_json(os.environ.get("GATE_NEEDS_JSON") or "")
        _write_needs_verdict_outputs(verdict)
        return 0
    context = build_context()
    result = summarize(context)
    _write_summary(result, context.summary_path)
    _write_outputs(result, context.output_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
