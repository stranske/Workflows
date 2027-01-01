"""Helpers for building the consolidated post-CI run summary.

Originally wired to the legacy post-CI follower, the helper now powers the
inline `summary` job in `pr-00-gate.yml`. Unit tests keep coverage without
requiring the full workflow to run on GitHub.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Mapping, MutableSequence, Sequence
from dataclasses import dataclass
from html import unescape
from pathlib import Path
from typing import Any, NotRequired, TypedDict
from urllib.parse import urlsplit

_TYPE_VALUE_ERRORS = (TypeError, ValueError)


try:
    from tools.ci_failure_triage import triage_ci_failure
except ModuleNotFoundError as exc:
    missing_name = exc.name or ""
    if missing_name != "tools" and not missing_name.startswith("tools."):
        raise
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.modules.pop("tools", None)
    from tools.ci_failure_triage import triage_ci_failure


@dataclass(frozen=True)
class JobRecord:
    name: str
    state: str | None
    url: str | None
    highlight: bool


class RequiredJobGroup(TypedDict):
    label: str
    patterns: list[str]
    require_all: NotRequired[bool]


DEFAULT_REQUIRED_JOB_GROUPS: list[RequiredJobGroup] = [
    {
        "label": "python ci (3.13)",
        "patterns": [r"(python\s*ci|core\s*(tests?)?).*(3\.13|py\.?313)"],
    },
    {
        "label": "python ci (3.14)",
        "patterns": [r"(python\s*ci|core\s*(tests?)?).*(3\.14|py\.?314)"],
    },
    {"label": "docker smoke", "patterns": [r"docker.*smoke|smoke.*docker"]},
    {"label": "gate", "patterns": [r"gate"]},
]


REQUIRED_CONTEXTS_PATH = Path(".github/config/required-contexts.json")


def _copy_required_groups(
    groups: Sequence[RequiredJobGroup],
) -> list[RequiredJobGroup]:
    return [{"label": group["label"], "patterns": list(group["patterns"])} for group in groups]


def _badge(state: str | None) -> str:
    if not state:
        return "⏳"
    normalized = state.lower()
    if normalized == "success":
        return "✅"
    if normalized in {"failure", "cancelled", "timed_out", "action_required"}:
        return "❌"
    if normalized == "skipped":
        return "⏭️"
    if normalized in {"in_progress", "queued", "waiting", "requested"}:
        return "⏳"
    return "⏳"


def _display_state(state: str | None) -> str:
    if not state:
        return "pending"
    text = str(state).strip()
    if not text:
        return "pending"
    return text.replace("_", " ").lower()


def _priority(state: str | None) -> int:
    normalized = (state or "").lower()
    if normalized in {"failure", "cancelled", "timed_out", "action_required"}:
        return 0
    if normalized in {"in_progress", "queued", "waiting", "requested"}:
        return 1
    if normalized == "success":
        return 2
    if normalized == "skipped":
        return 3
    return 4


def _combine_states(states: Iterable[str | None], *, require_all: bool = False) -> str:
    normalized = [state.lower() if isinstance(state, str) else "" for state in states]
    lowered = [state for state in normalized if state]
    if not lowered:
        return "missing"
    for candidate in ("failure", "cancelled", "timed_out", "action_required"):
        if candidate in lowered:
            return candidate
    for candidate in ("in_progress", "queued", "waiting", "requested"):
        if candidate in lowered:
            return candidate
    if require_all and any(state not in {"success", "skipped"} for state in normalized):
        return "pending"
    if "skipped" in lowered and (require_all or all(state == "skipped" for state in lowered)):
        return "skipped"
    if "success" in lowered:
        return "success"
    return lowered[0]


def _slugify(value: str) -> str:
    collapsed = re.sub(r"[^a-z0-9]+", "-", value.casefold())
    return re.sub(r"-+", "-", collapsed).strip("-")


class RequiredJobRule(TypedDict):
    key: str
    label: str
    slug_variants: list[list[str]]
    fallback_patterns: list[str]


REQUIRED_JOB_RULES: list[RequiredJobRule] = [
    {
        "key": "core313",
        "label": "core tests (3.13)",
        "slug_variants": [
            ["core", "3-13"],
            ["core", "313"],
            ["py313"],
            ["3-13", "tests"],
        ],
        "fallback_patterns": [r"core\s*(tests?)?.*(3\.13|py\.?313)"],
    },
    {
        "key": "core314",
        "label": "core tests (3.14)",
        "slug_variants": [
            ["core", "3-14"],
            ["core", "314"],
            ["py314"],
            ["3-14", "tests"],
        ],
        "fallback_patterns": [r"core\s*(tests?)?.*(3\.14|py\.?314)"],
    },
    {
        "key": "docker",
        "label": "docker smoke",
        "slug_variants": [["docker", "smoke"], ["smoke", "docker"]],
        "fallback_patterns": [r"docker.*smoke|smoke.*docker"],
    },
    {
        "key": "gate",
        "label": "gate",
        "slug_variants": [["gate"], ["aggregator", "gate"]],
        "fallback_patterns": [r"gate"],
    },
]


DOC_ONLY_JOB_KEYS: tuple[str, ...] = ("core313", "core314", "docker")
PYTHON_GATE_LEAF = re.compile(r"python ci(?: grammar)? / python 3\.(13|14)", re.IGNORECASE)


def _matches_slug(slug: str, variants: Sequence[Sequence[str]]) -> bool:
    segments = set(slug.split("-"))
    return any(
        all(part in segments for token in option for part in token.split("-"))
        for option in variants
    )


def _classify_job_key(name: str) -> str | None:
    matrix = PYTHON_GATE_LEAF.fullmatch(name)
    if matrix:
        return f"core3{matrix[1]}"
    slug = _slugify(name)
    for rule in REQUIRED_JOB_RULES:
        if _matches_slug(slug, rule["slug_variants"]):
            return rule["key"]
    return None


def _derive_required_groups_from_runs(
    runs: Sequence[Mapping[str, object]],
) -> list[RequiredJobGroup]:
    job_names: list[tuple[str, str | None]] = []
    for run in runs:
        if not isinstance(run, Mapping):
            continue
        jobs = run.get("jobs")
        if not isinstance(jobs, Sequence):
            continue
        for job in jobs:
            if not isinstance(job, Mapping):
                continue
            name_value = job.get("name")
            if not isinstance(name_value, str):
                continue
            name = name_value.strip()
            if not name:
                continue
            job_names.append((name, _classify_job_key(name)))

    groups: list[RequiredJobGroup] = []
    used: set[str] = set()
    for rule in REQUIRED_JOB_RULES:
        matches: list[str] = []
        for original, key in job_names:
            if key == rule["key"]:
                lowered = original.casefold()
                if lowered in used:
                    continue
                used.add(lowered)
                matches.append(original)
        if matches:
            patterns = [rf"^{re.escape(match)}$" for match in matches]
            group: RequiredJobGroup = {"label": matches[0], "patterns": patterns}
            if any(PYTHON_GATE_LEAF.fullmatch(name) for name in matches):
                group["label"] = rule["label"]
                group["require_all"] = True
            groups.append(group)
        else:
            groups.append(
                {
                    "label": rule["label"],
                    "patterns": list(rule["fallback_patterns"]),
                }
            )
    return groups


def _collect_category_states(
    runs: Sequence[Mapping[str, object]],
) -> dict[str, tuple[str, str | None]]:
    states: dict[str, tuple[str, str | None]] = {}
    for run in runs:
        if not isinstance(run, Mapping) or not run.get("present"):
            continue
        display = str(
            run.get("displayName") or run.get("display_name") or run.get("key") or "workflow"
        )
        jobs = run.get("jobs")
        if not isinstance(jobs, Sequence):
            continue
        for job in jobs:
            if not isinstance(job, Mapping):
                continue
            name_value = job.get("name")
            if not isinstance(name_value, str):
                continue
            name = name_value.strip()
            if not name:
                continue
            key = _classify_job_key(name)
            if not key:
                continue
            state_value = job.get("conclusion") or job.get("status")
            state_str = str(state_value) if state_value is not None else None
            label = f"{display} / {name}" if display else name
            existing = states.get(key)
            if existing is None or _priority(state_str) < _priority(existing[1]):
                states[key] = (label, state_str)
    return states


def _is_docs_only_fast_pass(
    category_states: Mapping[str, tuple[str, str | None]],
) -> bool:
    seen_skipped = False
    for key in DOC_ONLY_JOB_KEYS:
        record = category_states.get(key)
        if record is None:
            return False
        state = record[1] or ""
        normalized = state.lower()
        if normalized != "skipped":
            return False
        seen_skipped = True
    return seen_skipped


def _load_required_groups(
    env_value: str | None, runs: Sequence[Mapping[str, object]]
) -> list[RequiredJobGroup]:
    if not env_value:
        derived = _derive_required_groups_from_runs(runs)
        if derived:
            return derived
        return _copy_required_groups(DEFAULT_REQUIRED_JOB_GROUPS)
    try:
        parsed = json.loads(env_value)
    except json.JSONDecodeError:
        derived = _derive_required_groups_from_runs(runs)
        if derived:
            return derived
        return _copy_required_groups(DEFAULT_REQUIRED_JOB_GROUPS)
    if not isinstance(parsed, list):
        derived = _derive_required_groups_from_runs(runs)
        if derived:
            return derived
        return _copy_required_groups(DEFAULT_REQUIRED_JOB_GROUPS)
    result: list[RequiredJobGroup] = []
    for item in parsed:
        if not isinstance(item, Mapping):
            continue
        label = str(item.get("label") or item.get("name") or "").strip()
        patterns = item.get("patterns")
        if not label or not isinstance(patterns, Sequence) or isinstance(patterns, (str, bytes)):
            continue
        cleaned: list[str] = [p for p in patterns if isinstance(p, str) and p]
        if not cleaned:
            continue
        result.append({"label": label, "patterns": cleaned})
    if result:
        return result
    derived = _derive_required_groups_from_runs(runs)
    if derived:
        return derived
    return _copy_required_groups(DEFAULT_REQUIRED_JOB_GROUPS)


def _load_required_contexts(
    config_path: str | os.PathLike[str] | None = None,
) -> list[str]:
    candidate = Path(config_path or os.getenv("REQUIRED_CONTEXTS_FILE") or REQUIRED_CONTEXTS_PATH)
    try:
        payload = json.loads(candidate.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except json.JSONDecodeError:
        return []

    if isinstance(payload, Mapping):
        contexts_value = payload.get("required_contexts") or payload.get("contexts")
    else:
        contexts_value = payload

    contexts: list[str] = []
    if isinstance(contexts_value, Iterable) and not isinstance(contexts_value, (str, bytes)):
        for item in contexts_value:
            if isinstance(item, str):
                value = item.strip()
                if value:
                    contexts.append(value)
    return contexts


def _load_gate_summary_records(artifacts_root: Path) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    base = artifacts_root / "downloads"
    if not base.exists():
        return records
    for path in sorted(base.rglob("summary.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            records.append(data)
    return records


def _append_line(lines: list[str], line: str, limit: int) -> None:
    if len(lines) >= limit:
        return
    cleaned = line.strip()
    if cleaned:
        lines.append(cleaned)


def _append_text(lines: list[str], text: str, limit: int) -> None:
    for raw in text.splitlines():
        if len(lines) >= limit:
            break
        _append_line(lines, raw, limit)


def _collect_junit_failures(artifacts_root: Path, limit: int) -> list[str]:
    failures: list[str] = []
    base = artifacts_root / "downloads"
    if not base.exists():
        return failures

    for path in sorted(base.rglob("pytest-junit.xml")):
        try:
            xml_text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for case in _iter_junit_testcase_blocks(xml_text):
            case_attrs = _parse_xml_attributes(case["attrs"])
            file_attr = case_attrs.get("file")
            line_attr = case_attrs.get("line")
            if file_attr:
                line_suffix = f", line {line_attr}" if line_attr else ""
                _append_line(failures, f'File "{file_attr}"{line_suffix}', limit)
            for tag in ("failure", "error"):
                for node in _iter_xml_tag_blocks(case["body"], tag):
                    attrs = _parse_xml_attributes(node["attrs"])
                    message = attrs.get("message")
                    if message:
                        _append_text(failures, message, limit)
                    if node["body"]:
                        _append_text(failures, _strip_xml_tags(node["body"]), limit)
            if len(failures) >= limit:
                return failures
    return failures


_TESTCASE_RE = re.compile(
    r"<testcase\b(?P<attrs>[^>]*)>(?P<body>.*?)</testcase>",
    re.IGNORECASE | re.DOTALL,
)
_XML_ATTR_RE = re.compile(
    r"(?P<name>[A-Za-z_:][A-Za-z0-9_.:-]*)\s*=\s*" r"(?P<quote>['\"])(?P<value>.*?)(?P=quote)",
    re.DOTALL,
)
_XML_TAG_RE_CACHE: dict[str, re.Pattern[str]] = {}


def _iter_junit_testcase_blocks(xml_text: str) -> Iterable[dict[str, str]]:
    for match in _TESTCASE_RE.finditer(xml_text):
        yield {"attrs": match.group("attrs"), "body": match.group("body")}


def _iter_xml_tag_blocks(xml_text: str, tag: str) -> Iterable[dict[str, str]]:
    pattern = _XML_TAG_RE_CACHE.get(tag)
    if pattern is None:
        escaped = re.escape(tag)
        pattern = re.compile(
            rf"<{escaped}\b(?P<attrs>[^>]*)>(?P<body>.*?)</{escaped}>",
            re.IGNORECASE | re.DOTALL,
        )
        _XML_TAG_RE_CACHE[tag] = pattern
    for match in pattern.finditer(xml_text):
        yield {"attrs": match.group("attrs"), "body": match.group("body")}


def _parse_xml_attributes(raw_attrs: str) -> dict[str, str]:
    return {
        match.group("name"): unescape(match.group("value"))
        for match in _XML_ATTR_RE.finditer(raw_attrs)
    }


def _strip_xml_tags(xml_text: str) -> str:
    return unescape(re.sub(r"<[^>]+>", "", xml_text))


def _collect_check_failure_lines(records: Sequence[Mapping[str, object]]) -> list[str]:
    lines: list[str] = []

    def _outcome_is_failure(outcome: object) -> bool:
        normalized = str(outcome or "").strip().lower()
        return normalized in {"failure", "cancelled", "timed_out", "error", "action_required"}

    for record in records:
        checks = record.get("checks")
        if not isinstance(checks, Mapping):
            continue

        type_check = checks.get("type_check") if isinstance(checks, Mapping) else None
        if isinstance(type_check, Mapping) and _outcome_is_failure(type_check.get("outcome")):
            lines.append("mypy type check failed")

        tests = checks.get("tests") if isinstance(checks, Mapping) else None
        if isinstance(tests, Mapping):
            outcome = str(tests.get("outcome") or "").strip().lower()
            if outcome != "cancelled" and _outcome_is_failure(outcome):
                lines.append("= FAILURES =")

        coverage_min = checks.get("coverage_minimum") if isinstance(checks, Mapping) else None
        if isinstance(coverage_min, Mapping) and _outcome_is_failure(coverage_min.get("outcome")):
            lines.append("coverage failure: coverage minimum check failed")

    return lines


def _playbook_link(playbook_url: str, head_sha: str | None) -> str:
    """Render only safe absolute URLs or repository-local playbooks as links."""
    invalid = "unavailable playbook URL"
    if any(ord(char) < 32 or char.isspace() for char in playbook_url):
        return invalid
    if playbook_url.startswith(("https://", "http://")):
        if not re.fullmatch(r"https?://[^<>()[\]`]+", playbook_url):
            return invalid
        try:
            parsed = urlsplit(playbook_url)
            _ = parsed.port
            if not parsed.hostname or parsed.username or parsed.password:
                return invalid
        except ValueError:
            return invalid
        return f"[playbook]({playbook_url})"
    path, _, _ = playbook_url.partition("#")
    if not re.fullmatch(r"docs/[A-Za-z0-9_./-]+(?:#[A-Za-z0-9_-]+)?", playbook_url):
        return invalid
    if any(part in {".", ".."} for part in path.split("/")):
        return invalid
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        return invalid
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    try:
        parsed_server = urlsplit(server)
        _ = parsed_server.port
        if (
            parsed_server.scheme not in {"http", "https"}
            or not parsed_server.hostname
            or parsed_server.username
            or parsed_server.password
            or parsed_server.path
            or parsed_server.query
            or parsed_server.fragment
            or any(char in server for char in "<>()[ ]`")
        ):
            return invalid
    except ValueError:
        return invalid
    ref = head_sha if head_sha and re.fullmatch(r"[0-9a-fA-F]{40}", head_sha) else "main"
    return f"[{playbook_url}]({server}/{repository}/blob/{ref}/{playbook_url})"


def _format_triage_block(log_text: str, *, head_sha: str | None = None) -> list[str]:
    report = triage_ci_failure(log_text)
    if not report.findings:
        return []

    lines = ["### Failure triage", report.summary]
    for finding in report.findings:
        lines.append(f"- error_type: {finding.error_type}")
        lines.append(f"  root_cause: {finding.root_cause}")
        lines.append(f"  suggested_fix: {finding.suggested_fix}")
        if finding.relevant_files:
            files = ", ".join(finding.relevant_files)
            lines.append(f"  relevant_files: {files}")
        if finding.playbook_url:
            lines.append(f"  playbook_url: {_playbook_link(finding.playbook_url, head_sha)}")
    return lines


def _collect_triage_block(artifacts_root: Path, *, head_sha: str | None = None) -> list[str]:
    if not artifacts_root.exists():
        return []

    records = _load_gate_summary_records(artifacts_root)
    lines: list[str] = []
    limit = 200

    lines.extend(_collect_check_failure_lines(records))
    lines.extend(_collect_junit_failures(artifacts_root, limit))

    if not lines:
        return []

    deduped: list[str] = []
    seen: set[str] = set()
    for line in lines:
        if line in seen:
            continue
        seen.add(line)
        deduped.append(line)
        if len(deduped) >= limit:
            break

    log_text = "\n".join(deduped)
    return _format_triage_block(log_text, head_sha=head_sha)


def _dedupe_runs(runs: Sequence[Mapping[str, object]]) -> list[Mapping[str, object]]:
    deduped: list[Mapping[str, object]] = []
    index_by_key: dict[str, int] = {}

    for run in runs:
        if not isinstance(run, Mapping):
            continue

        key_value = run.get("key")
        key_str: str | None
        if isinstance(key_value, str):
            key_str = key_value.strip() or None
        elif key_value is None:
            key_str = None
        else:
            key_str = str(key_value)

        if not key_str:
            deduped.append(run)
            continue

        existing_index = index_by_key.get(key_str)
        if existing_index is None:
            index_by_key[key_str] = len(deduped)
            deduped.append(run)
            continue

        existing = deduped[existing_index]
        existing_present = bool(existing.get("present"))
        candidate_present = bool(run.get("present"))

        if candidate_present and not existing_present:
            deduped[existing_index] = run
            continue

        if candidate_present == existing_present:
            existing_state_value = existing.get("conclusion") or existing.get("status")
            candidate_state_value = run.get("conclusion") or run.get("status")

            existing_state = str(existing_state_value) if existing_state_value is not None else None
            candidate_state = (
                str(candidate_state_value) if candidate_state_value is not None else None
            )

            if (candidate_state and not existing_state) or (
                _priority(candidate_state) < _priority(existing_state)
            ):
                deduped[existing_index] = run

    return deduped


def _build_job_rows(runs: Sequence[Mapping[str, object]]) -> list[JobRecord]:
    rows: list[JobRecord] = []
    for run in runs:
        if not isinstance(run, Mapping):
            continue
        present = bool(run.get("present"))
        if not present:
            continue
        display = str(
            run.get("displayName") or run.get("display_name") or run.get("key") or "workflow"
        )
        jobs = run.get("jobs")
        if not isinstance(jobs, Sequence):
            continue
        for job in jobs:
            if not isinstance(job, Mapping):
                continue
            name = str(job.get("name") or "").strip()
            if not name:
                continue
            state = job.get("conclusion") or job.get("status")
            state_str = str(state) if state is not None else None
            highlight = bool(
                state_str
                and state_str.lower() in {"failure", "cancelled", "timed_out", "action_required"}
            )
            label = f"{display} / {name}"
            if highlight:
                label = f"**{label}**"
            rows.append(
                JobRecord(
                    name=label,
                    state=state_str,
                    url=str(job.get("html_url")) if job.get("html_url") else None,
                    highlight=highlight,
                )
            )
    rows.sort(key=lambda record: (_priority(record.state), record.name))
    return rows


def _format_jobs_table(rows: Sequence[JobRecord]) -> list[str]:
    header = [
        "| Workflow / Job | Result | Logs |",
        "|----------------|--------|------|",
    ]
    if not rows:
        return header + ["| _(no jobs reported)_ | ⏳ pending | — |"]
    body = []
    for record in rows:
        state_display = _display_state(record.state)
        link = f"[logs]({record.url})" if record.url else "—"
        body.append(f"| {record.name} | {_badge(record.state)} {state_display} | {link} |")
    return header + body


def _format_percent(value: Any) -> str | None:
    try:
        return f"{float(value):.2f}%"
    except _TYPE_VALUE_ERRORS:
        return None


def _format_delta_pp(value: Any, *, signed: bool = True) -> str | None:
    try:
        number = float(value)
    except _TYPE_VALUE_ERRORS:
        return None
    if not signed:
        return f"{abs(number):.2f} pp"
    sign = "+" if number > 0 else ""
    return f"{sign}{number:.2f} pp"


def _collect_required_segments(
    runs: Sequence[Mapping[str, object]],
    groups: Sequence[RequiredJobGroup],
) -> list[str]:
    segments: list[str] = []
    job_sources: list[Mapping[str, object]] = []
    for run in runs:
        if not isinstance(run, Mapping) or not run.get("present"):
            continue
        jobs = run.get("jobs")
        if isinstance(jobs, Sequence):
            job_sources.append(run)

    for group in groups:
        label = group.get("label", "").strip()
        patterns = group.get("patterns", [])
        if not label or not isinstance(patterns, Sequence):
            continue

        regexes = []
        for pattern in patterns:
            if not isinstance(pattern, str):
                continue
            try:
                regexes.append(re.compile(pattern, re.IGNORECASE))
            except re.error:
                continue
        if not regexes:
            continue

        matched_states: list[str | None] = []
        matched_names: list[str] = []
        for run in job_sources:
            jobs = run.get("jobs")
            if not isinstance(jobs, Sequence):
                continue
            for job in jobs:
                if not isinstance(job, Mapping):
                    continue
                name = str(job.get("name") or "")
                if not name:
                    continue
                if any(regex.search(name) for regex in regexes):
                    matched_names.append(name)
                    state_value = job.get("conclusion") or job.get("status")
                    matched_states.append(str(state_value) if state_value is not None else None)

        require_all = group.get("require_all", False)
        state = _combine_states(matched_states, require_all=require_all) if matched_states else None
        display_label = matched_names[0] if matched_names and not require_all else label
        segments.append(f"{display_label}: {_badge(state)} {_display_state(state)}")

    return segments


def _format_latest_runs(runs: Sequence[Mapping[str, object]]) -> str:
    parts: list[str] = []
    for run in runs:
        if not isinstance(run, Mapping):
            continue
        display = (
            str(
                run.get("displayName") or run.get("display_name") or run.get("key") or "workflow"
            ).strip()
            or "workflow"
        )

        state = run.get("conclusion") or run.get("status")
        state_str = str(state) if state is not None else None
        badge = _badge(state_str)
        state_display = _display_state(state_str)

        if not run.get("present"):
            parts.append(f"{badge} {state_display} — {display}")
            continue

        run_id = run.get("id")
        attempt = run.get("run_attempt")
        attempt_suffix = f" (attempt {attempt})" if isinstance(attempt, int) and attempt > 1 else ""
        label = f"{display} (#{run_id}{attempt_suffix})" if run_id else display
        url = run.get("html_url")
        if url:
            label = f"[{label}]({url})"

        parts.append(f"{badge} {state_display} — {label}")
    return " · ".join(parts)


def _format_coverage_lines(stats: Mapping[str, object] | None) -> list[str]:
    if not isinstance(stats, Mapping):
        return []

    lines: list[str] = []
    avg_latest = _format_percent(stats.get("avg_latest"))
    avg_delta = _format_delta_pp(stats.get("avg_delta"))
    avg_parts = [part for part in (avg_latest, f"Δ {avg_delta}" if avg_delta else None) if part]
    if avg_parts:
        lines.append(f"- Coverage (jobs): {' | '.join(avg_parts)}")

    worst_latest = _format_percent(stats.get("worst_latest"))
    worst_delta = _format_delta_pp(stats.get("worst_delta"))
    worst_parts = [
        part for part in (worst_latest, f"Δ {worst_delta}" if worst_delta else None) if part
    ]
    if worst_parts:
        lines.append(f"- Coverage (worst job): {' | '.join(worst_parts)}")

    history_len = stats.get("history_len")
    if isinstance(history_len, int):
        lines.append(f"- Coverage history entries: {history_len}")
    return lines


def _format_coverage_delta_lines(
    delta: Mapping[str, object] | None,
) -> list[str]:
    if not isinstance(delta, Mapping):
        return []

    head_value = _format_percent(delta.get("current"))
    baseline_value = _format_percent(delta.get("baseline"))
    delta_value = _format_delta_pp(delta.get("delta"))
    drop_value = _format_delta_pp(delta.get("drop"), signed=False)
    threshold_value = _format_delta_pp(delta.get("threshold"), signed=False)

    parts: list[str] = []
    if head_value:
        parts.append(f"head {head_value}")
    if baseline_value:
        parts.append(f"base {baseline_value}")
    elif str(delta.get("status")) == "no-baseline":
        parts.append("base — (no baseline)")
    if delta_value:
        parts.append(f"Δ {delta_value}")
    if drop_value:
        parts.append(f"drop {drop_value}")
    if threshold_value:
        parts.append(f"threshold {threshold_value}")

    status = str(delta.get("status") or "").strip()
    if status:
        parts.append(f"status {status}")

    return [f"- Coverage delta: {' | '.join(parts)}"] if parts else []


BLOCKER_HEADING = "## Why this pull request is not merged"
BLOCKER_API_CALL_BUDGET = 18
GATE_STATUS_CONTEXT = "Gate / gate"
_ERROR_LINE_PREFIXES = ("error:", "ERROR:", "FAILED ", "E  ")
_LOG_EXCERPT_BOUNDARIES = ("=====", "##[")
_MAX_FAILING_TEST_CASES = 5
_MAX_ERROR_CHARS = 1200
# A parameter label may hold spaces, so a node ID ends at its closing bracket, not at a space.
_FAILED_PYTEST_LINE = re.compile(r"^FAILED ([^\s\[]+(?:\[.*?\](?= - |\s*$))?)")
_PATH_IN_ERROR = re.compile(r"(?:[\w.-]+/)*[\w.-]+\.[\w]+")
_RUNNER_CHECKOUT = re.compile(r"^(?:.*/)?work/([^/]+)/\1/")
_LOG_TIMESTAMP = re.compile(r"^\ufeff?\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z ?")
_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_FAILED_STATES = {
    "failure",
    "failed",
    "error",
    "cancelled",
    "timed_out",
    "action_required",
    "startup_failure",
}
# GitHub allows the merge in these states, even when an optional check has failed.
_MERGEABLE_STATES = {"clean", "has_hooks", "unstable"}
_WAITING_STATES = {"pending", "queued", "in_progress", "waiting", "requested", "expected"}


def _strip_log_timestamp(line: str) -> str:
    without_ts = _LOG_TIMESTAMP.sub("", line.rstrip("\r"), count=1)
    return _ANSI_ESCAPE.sub("", without_ts)


def _truncate_error_text(text: str, *, limit: int = _MAX_ERROR_CHARS) -> str:
    clean = text.rstrip()
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def _iter_pytest_failures(log_text: str) -> Iterable[tuple[str, str]]:
    lines = [_strip_log_timestamp(line) for line in log_text.splitlines()]
    index = 0
    while index < len(lines):
        match = _FAILED_PYTEST_LINE.match(lines[index])
        if not match:
            index += 1
            continue
        test_id = match.group(1)
        error_lines = [lines[index]]
        index += 1
        while index < len(lines):
            stripped = lines[index].strip()
            if _FAILED_PYTEST_LINE.match(lines[index]) or stripped.startswith(
                _LOG_EXCERPT_BOUNDARIES
            ):
                break
            error_lines.append(lines[index])
            index += 1
        yield test_id, _truncate_error_text("\n".join(error_lines))


def _collect_pytest_failures_from_runs(
    runs: Sequence[Mapping[str, object]],
    *,
    limit: int = _MAX_FAILING_TEST_CASES,
) -> list[tuple[str, str]]:
    seen: set[str] = set()
    failures: list[tuple[str, str]] = []
    for run in runs:
        if not isinstance(run, Mapping):
            continue
        jobs = run.get("jobs")
        if not isinstance(jobs, Sequence) or isinstance(jobs, str | bytes):
            continue
        for job in jobs:
            if not isinstance(job, Mapping):
                continue
            state = _job_state(job)
            if state not in _FAILED_STATES:
                continue
            log_text = _read_job_log(job)
            if not log_text:
                continue
            for test_id, error in _iter_pytest_failures(log_text):
                if test_id in seen:
                    continue
                seen.add(test_id)
                failures.append((test_id, error))
                if len(failures) >= limit:
                    return failures
    return failures


def _error_path_names_file(token: str, filename: str) -> bool:
    path = _RUNNER_CHECKOUT.sub("", token)
    if path == filename:
        return True
    # A bare name could be a file in any folder, so it matches only a root-level file.
    return ("/" in path and filename.endswith(f"/{path}")) or (
        "/" in filename and path.endswith(f"/{filename}")
    )


def _pr_files_named_in_errors(
    errors: Iterable[str],
    pr_files: Sequence[str],
) -> list[str]:
    if not pr_files:
        return []
    normalized_files = [str(name) for name in pr_files if str(name).strip()]
    if not normalized_files:
        return []
    matches: set[str] = set()
    for error in errors:
        if not error:
            continue
        for token in _PATH_IN_ERROR.findall(error):
            for filename in normalized_files:
                if _error_path_names_file(token, filename):
                    matches.add(filename)
    return sorted(matches)


def _source_issue_fact_lines(source_issue: Mapping[str, object] | None) -> list[str]:
    if not isinstance(source_issue, Mapping):
        return ["- Source issue: not read."]
    if not source_issue.get("read"):
        reason = _safe_text(source_issue.get("reason")) or "not read"
        return [f"- Source issue: {reason}."]
    number = source_issue.get("number")
    label = f"#{number}" if number is not None else "linked issue"
    state = _safe_text(source_issue.get("state")) or "unknown"
    if state == "closed":
        closer = source_issue.get("closed_by_pr")
        if closer:
            return [f"- Source issue {label} is closed; PR #{closer} closed it."]
        return [f"- Source issue {label} is closed."]
    return [f"- Source issue {label} is {state}."]


def _failing_tests_fact_lines(failures: Sequence[tuple[str, str]]) -> list[str]:
    if not failures:
        return []
    lines: list[str] = ["- Failing tests:"]
    for test_id, error in failures:
        lines.append(f"  - `{test_id}`:")
        lines.append("    ```text")
        lines.extend(f"    {line}".replace("```", "'''") for line in error.splitlines())
        lines.append("    ```")
    return lines


def _first_log_error(log_text: str) -> str | None:
    """Return the first error line and up to two more lines before a log boundary."""

    lines = [_strip_log_timestamp(line) for line in log_text.splitlines()]
    for index, line in enumerate(lines):
        if line.startswith(_ERROR_LINE_PREFIXES):
            excerpt = [line]
            for following_line in lines[index + 1 : index + 3]:
                if following_line.lstrip().startswith(_LOG_EXCERPT_BOUNDARIES):
                    break
                excerpt.append(following_line)
            return _truncate_error_text("\n".join(excerpt))
    return None


def _read_job_log(job: Mapping[str, object]) -> str | None:
    log_file = job.get("log_file")
    if not isinstance(log_file, str) or not log_file:
        return None
    try:
        return Path(log_file).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _job_state(job: Mapping[str, object]) -> str | None:
    conclusion = job.get("conclusion")
    if isinstance(conclusion, str) and conclusion:
        return conclusion.lower()
    status = job.get("status")
    if isinstance(status, str) and status and status.lower() != "completed":
        return status.lower()
    return None


def _safe_text(value: object) -> str:
    return str(value or "").replace("\n", " ").replace("`", "'").strip()


def _merge_conflict_line(mergeable: Mapping[str, object] | None) -> str | None:
    if not isinstance(mergeable, Mapping):
        return None
    state = str(mergeable.get("mergeable_state") or "").lower()
    if state != "dirty" and mergeable.get("mergeable") is not False:
        return None
    base_ref = _safe_text(mergeable.get("base_ref")) or "main"
    return f"- ⚠️ The branch conflicts with `{base_ref}` and must be updated before it can merge."


def _collect_blocker_section(
    runs: Sequence[Mapping[str, object]],
    *,
    commit_statuses: Sequence[Mapping[str, object]] | None = None,
    check_runs: Sequence[Mapping[str, object]] | None = None,
    mergeable: Mapping[str, object] | None = None,
    gate_verdict: Mapping[str, object] | None = None,
    pr_files: Sequence[str] | None = None,
    source_issue: Mapping[str, object] | None = None,
    include_waiting: bool = True,
) -> list[str]:
    """Build the "Why this pull request is not merged" section, or [] when nothing blocks."""
    reported_states = _FAILED_STATES | (_WAITING_STATES if include_waiting else set())

    failed_entries: list[tuple[str, str | None]] = []
    waiting_jobs: list[str] = []
    for run in runs:
        if not isinstance(run, Mapping):
            continue
        jobs = run.get("jobs")
        if not isinstance(jobs, Sequence) or isinstance(jobs, str | bytes):
            continue
        for job in jobs:
            if not isinstance(job, Mapping):
                continue
            name = _safe_text(job.get("name"))
            state = _job_state(job)
            if not name or state is None:
                continue
            if state in _FAILED_STATES:
                log_text = _read_job_log(job)
                error = _first_log_error(log_text) if log_text else None
                failed_entries.append((name, error))
            elif state in reported_states:
                waiting_jobs.append(name)

    has_non_summary_failure = any(name.casefold() != "summary" for name, _ in failed_entries)
    failed_groups: dict[str | None, list[str]] = {}
    for name, error in failed_entries:
        # After a failed Gate run, the completed `summary` aggregator job fails
        # only because it enforces explicit Gate success; omit it when it has no
        # error line of its own and another job already failed.
        if has_non_summary_failure and name.casefold() == "summary" and error is None:
            continue
        failed_groups.setdefault(error, []).append(name)

    has_gate_verdict = isinstance(gate_verdict, Mapping) and bool(
        str(gate_verdict.get("state") or "").strip()
    )
    statuses: list[Mapping[str, object]] = [
        status
        for status in commit_statuses or []
        if isinstance(status, Mapping)
        and not (has_gate_verdict and status.get("context") == GATE_STATUS_CONTEXT)
    ]
    if has_gate_verdict and isinstance(gate_verdict, Mapping):
        statuses.append({"context": GATE_STATUS_CONTEXT, **gate_verdict})

    lines: list[str] = []
    for error, names in sorted(failed_groups.items(), key=lambda item: item[0] is None):
        label = ", ".join(f"**{name}**" for name in names)
        verb = "fail" if len(names) > 1 else "fails"
        if error is None:
            lines.append(
                f"- ❌ {label} {verb}; no log line starts with "
                "`error:`, `ERROR:`, `FAILED ` or `E  ` (open the job log)."
            )
            continue
        lines.append(f"- ❌ {label} {verb} with the first error:")
        lines.append("  ```text")
        lines.extend(f"  {line}".replace("```", "'''") for line in error.splitlines())
        lines.append("  ```")
    lines.extend(f"- ⏳ **{name}** has not finished." for name in waiting_jobs)

    for status in statuses:
        state = str(status.get("state") or "").lower()
        if state not in reported_states:
            continue
        badge = "❌" if state in _FAILED_STATES else "⏳"
        context = _safe_text(status.get("context")) or "status"
        description = _safe_text(status.get("description")) or "no description"
        lines.append(f"- {badge} Status **{context}** is {state}: {description}")

    for check in check_runs or []:
        if not isinstance(check, Mapping):
            continue
        state = _job_state(check)
        if state is None or state not in reported_states:
            continue
        badge = "❌" if state in _FAILED_STATES else "⏳"
        name = _safe_text(check.get("name")) or "check"
        summary = _safe_text(check.get("title") or check.get("summary"))
        suffix = f": {summary}" if summary else ""
        lines.append(f"- {badge} Check **{name}** is {_display_state(state)}{suffix}")

    conflict = _merge_conflict_line(mergeable)
    if conflict:
        lines.append(conflict)

    pytest_failures = _collect_pytest_failures_from_runs(runs)
    if not lines and not pytest_failures:
        return []

    error_texts = [error for _, error in pytest_failures if error]
    error_texts.extend(error for error, _ in failed_groups.items() if error)
    named_files = _pr_files_named_in_errors(error_texts, list(pr_files or []))
    if pr_files is None:
        lines.append("- Files in this pull request named in the error text: not read.")
    elif named_files:
        formatted = ", ".join(f"`{name}`" for name in named_files)
        lines.append(f"- Files in this pull request named in the error text: {formatted}")
    elif error_texts:
        lines.append("- Files in this pull request named in the error text: none named.")

    lines.extend(_failing_tests_fact_lines(pytest_failures))
    lines.extend(_source_issue_fact_lines(source_issue))

    return [BLOCKER_HEADING, *lines]


def build_blocker_comment(
    *,
    runs: Sequence[Mapping[str, object]],
    commit_statuses: Sequence[Mapping[str, object]] | None = None,
    check_runs: Sequence[Mapping[str, object]] | None = None,
    mergeable: Mapping[str, object] | None = None,
    gate_verdict: Mapping[str, object] | None = None,
    pr_files: Sequence[str] | None = None,
    source_issue: Mapping[str, object] | None = None,
) -> str:
    gate_passed = str((gate_verdict or {}).get("state") or "").lower() == "success"
    merge_state = str((mergeable or {}).get("mergeable_state") or "").lower()
    if gate_passed and merge_state in _MERGEABLE_STATES:
        return ""
    blocker_lines = _collect_blocker_section(
        runs,
        commit_statuses=commit_statuses,
        check_runs=check_runs,
        mergeable=mergeable,
        gate_verdict=gate_verdict,
        pr_files=pr_files,
        source_issue=source_issue,
        # This comment is refreshed only when Gate finishes. After a passing Gate, nothing would
        # remove a line about a check that was still running.
        include_waiting=not gate_passed,
    )
    return "\n".join(blocker_lines)


def build_summary_comment(
    *,
    runs: Sequence[Mapping[str, object]],
    head_sha: str | None,
    coverage_stats: Mapping[str, object] | None,
    coverage_section: str | None,
    coverage_delta: Mapping[str, object] | None,
    required_groups_env: str | None,
    triage_block: Sequence[str] | None = None,
    commit_statuses: Sequence[Mapping[str, object]] | None = None,
    check_runs: Sequence[Mapping[str, object]] | None = None,
    mergeable: Mapping[str, object] | None = None,
    gate_verdict: Mapping[str, object] | None = None,
) -> str:
    deduped_runs = _dedupe_runs(runs)
    category_states = _collect_category_states(deduped_runs)
    docs_only_fast_pass = _is_docs_only_fast_pass(category_states)
    rows = _build_job_rows(deduped_runs)
    job_table_lines = _format_jobs_table(rows)
    groups = _load_required_groups(required_groups_env, deduped_runs)
    required_segments = _collect_required_segments(deduped_runs, groups)
    contexts = _load_required_contexts(None)
    latest_runs_line = _format_latest_runs(deduped_runs)
    coverage_lines = _format_coverage_lines(coverage_stats)
    coverage_delta_lines = _format_coverage_delta_lines(coverage_delta)
    coverage_table = ""
    if isinstance(coverage_stats, Mapping):
        table_value = coverage_stats.get("coverage_table_markdown")
        if isinstance(table_value, str):
            coverage_table = table_value.strip()

    coverage_block: list[str] = []
    coverage_section_clean = (coverage_section or "").strip()
    if coverage_lines or coverage_delta_lines:
        coverage_block.append("### Coverage Overview")
    if coverage_delta_lines:
        coverage_block.append("\n".join(coverage_delta_lines))
    if coverage_lines:
        coverage_block.append("\n".join(coverage_lines))
    if coverage_table:
        if not coverage_block:
            coverage_block.append("### Coverage Overview")
        coverage_block.append(coverage_table)
    if coverage_section_clean:
        if not coverage_block:
            coverage_block.append("### Coverage Overview")
        coverage_block.append(coverage_section_clean)
    if docs_only_fast_pass:
        note = "Docs-only fast-pass: coverage artifacts were not refreshed for this run."
        if coverage_block:
            coverage_block.append(note)
        else:
            coverage_block.extend(["### Coverage Overview", note])

    blocker_lines = _collect_blocker_section(
        deduped_runs,
        commit_statuses=commit_statuses,
        check_runs=check_runs,
        mergeable=mergeable,
        gate_verdict=gate_verdict,
        pr_files=None,
        source_issue=None,
    )
    body_parts: MutableSequence[str] = []
    if blocker_lines:
        body_parts.extend([*blocker_lines, ""])
    body_parts.append("## Automated Status Summary")
    if head_sha:
        body_parts.append(f"**Head SHA:** {head_sha}")
    if latest_runs_line:
        body_parts.append(f"**Latest Runs:** {latest_runs_line}")
    if contexts:
        body_parts.append(f"**Required contexts:** {', '.join(contexts)}")
    if required_segments:
        body_parts.append(f"**Required:** {', '.join(required_segments)}")
    body_parts.append("")
    body_parts.extend(job_table_lines)
    body_parts.append("")
    if docs_only_fast_pass:
        body_parts.append("Docs-only change detected; heavy checks skipped.")
        body_parts.append("")
    body_parts.extend(part for part in coverage_block if part)
    if coverage_block:
        body_parts.append("")
    if triage_block:
        body_parts.extend(triage_block)
        body_parts.append("")
    body_parts.append(
        "_Snapshot at publication. See the linked run and required checks for final results._"
    )

    return "\n".join(part for part in body_parts if part is not None)


def _load_json_from_env(value: str | None) -> Mapping[str, object] | None:
    if not value:
        return None
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, Mapping) else None


def _load_string_list_from_env(value: str | None) -> list[str] | None:
    if value is None:
        return None
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return None
    if parsed is None:
        return None
    if not isinstance(parsed, list):
        return None
    return [str(item) for item in parsed if str(item).strip()]


def _load_json_list_from_env(value: str | None) -> list[Mapping[str, object]]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, Mapping)]


def _gate_verdict_from_env() -> Mapping[str, object] | None:
    state = (os.environ.get("GATE_STATE") or "").strip().lower()
    if not state:
        return None
    return {"state": state, "description": os.environ.get("GATE_DESCRIPTION") or ""}


def main() -> None:
    runs_value = os.environ.get("RUNS_JSON", "[]")
    try:
        runs = json.loads(runs_value)
    except json.JSONDecodeError:
        runs = []
    if not isinstance(runs, list):
        runs = []

    head_sha = os.environ.get("HEAD_SHA") or None
    coverage_stats = _load_json_from_env(os.environ.get("COVERAGE_STATS"))
    coverage_section = os.environ.get("COVERAGE_SECTION")
    coverage_delta = _load_json_from_env(os.environ.get("COVERAGE_DELTA"))
    required_groups_env = os.environ.get("REQUIRED_JOB_GROUPS_JSON")
    artifacts_root = Path(os.environ.get("GATE_ARTIFACTS_ROOT", "gate_artifacts"))
    triage_block = _collect_triage_block(artifacts_root, head_sha=head_sha)
    pr_files = _load_string_list_from_env(os.environ.get("PR_FILES_JSON"))
    source_issue = _load_json_from_env(os.environ.get("SOURCE_ISSUE_JSON"))
    statuses = _load_json_list_from_env(os.environ.get("COMMIT_STATUSES_JSON"))
    checks = _load_json_list_from_env(os.environ.get("CHECK_RUNS_JSON"))
    mergeable = _load_json_from_env(os.environ.get("MERGEABLE_JSON"))
    gate_verdict = _gate_verdict_from_env()

    blocker_only = (os.environ.get("BLOCKER_ONLY") or "").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    if blocker_only:
        body = build_blocker_comment(
            runs=runs,
            commit_statuses=statuses,
            check_runs=checks,
            mergeable=mergeable,
            gate_verdict=gate_verdict,
            pr_files=pr_files,
            source_issue=source_issue,
        )
        output_path = os.environ.get("GITHUB_OUTPUT")
        if output_path:
            handle_path = Path(output_path)
            with handle_path.open("a", encoding="utf-8") as handle:
                handle.write(f"body<<EOF\n{body}\nEOF\n")
        else:
            print(body)
        return

    body = build_summary_comment(
        runs=runs,
        head_sha=head_sha,
        coverage_stats=coverage_stats,
        coverage_section=coverage_section,
        coverage_delta=coverage_delta,
        required_groups_env=required_groups_env,
        triage_block=triage_block,
        commit_statuses=statuses,
        check_runs=checks,
        mergeable=mergeable,
        gate_verdict=gate_verdict,
    )

    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        handle_path = Path(output_path)
        with handle_path.open("a", encoding="utf-8") as handle:
            handle.write(f"body<<EOF\n{body}\nEOF\n")
    else:
        print(body)


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    main()
