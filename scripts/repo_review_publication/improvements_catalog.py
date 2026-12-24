"""Monthly extend proposals surfaced as a short human pick list."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

try:
    from scripts.repo_review_publication.approval_ledger import finding_id
except ModuleNotFoundError:  # pragma: no cover - direct script execution
    from repo_review_publication.approval_ledger import finding_id  # type: ignore[no-redef]

SCHEMA = "repo-review-improvements/v1"
MAX_SUMMARY_WORDS = 60
DEFAULT_EXPIRY_DAYS = 31
EXTEND_SCOPE = "extend"


def word_count(text: str) -> int:
    return len(re.findall(r"\S+", text.strip()))


def truncate_words(text: str, max_words: int = MAX_SUMMARY_WORDS) -> str:
    words = re.findall(r"\S+", str(text or "").strip())
    if len(words) <= max_words:
        return " ".join(words)
    return " ".join(words[:max_words])


def extend_summary(candidate: dict[str, Any]) -> str:
    parts = [
        str(candidate.get("title") or "").strip(),
        str(candidate.get("gap") or "").strip(),
        str(candidate.get("required_change") or "").strip(),
    ]
    combined = " ".join(part for part in parts if part)
    return truncate_words(combined or str(candidate.get("title") or "Extend proposal"))


def expires_after_date(generated_on: str, *, days: int = DEFAULT_EXPIRY_DAYS) -> str:
    base = date.fromisoformat(generated_on)
    return (base + timedelta(days=days)).isoformat()


def parse_calendar_day(value: str) -> date:
    return date.fromisoformat(str(value).strip())


def extend_pick_expired(expires_after: str, *, as_of: str | None = None) -> bool:
    """True when ``as_of`` is strictly after the last valid pick day."""
    today = parse_calendar_day(as_of) if as_of else datetime.now(tz=UTC).date()
    return today > parse_calendar_day(expires_after)


def extend_entry_from_candidate(
    repo: str,
    candidate: dict[str, Any],
    *,
    candidate_index: int,
    generated_on: str,
) -> dict[str, Any]:
    title = str(candidate.get("title") or "").strip()
    entry_id = finding_id(repo, title)
    return {
        "id": entry_id,
        "repo": repo,
        "title": title,
        "scope": EXTEND_SCOPE,
        "candidate_index": candidate_index,
        "summary": extend_summary(candidate),
        "expires_after": expires_after_date(generated_on),
        "product_contract_line": str(candidate.get("product_contract_line") or ""),
        "closest_existing_code": str(candidate.get("closest_existing_code") or ""),
    }


def collect_extend_entries(
    states: list[dict[str, Any]],
    generated_on: str,
) -> tuple[list[dict[str, Any]], list[str]]:
    entries: list[dict[str, Any]] = []
    warnings: list[str] = []
    seen_repos: set[str] = set()

    for state in states:
        repo = str(state.get("repo") or "").strip()
        if not repo:
            continue
        converged = state.get("round2_converged")
        if not isinstance(converged, dict):
            continue
        candidates = converged.get("converged_candidates") or []
        if not isinstance(candidates, list):
            continue
        for index, candidate in enumerate(candidates, start=1):
            if not isinstance(candidate, dict):
                continue
            if str(candidate.get("scope") or "").strip() != EXTEND_SCOPE:
                continue
            if repo in seen_repos:
                warnings.append(
                    f"{repo}: multiple scope=extend converged candidates; keeping the first only."
                )
                break
            summary = extend_summary(candidate)
            if word_count(summary) > MAX_SUMMARY_WORDS:
                warnings.append(
                    f"{repo}: extend summary exceeds {MAX_SUMMARY_WORDS} words after truncation."
                )
            entries.append(
                extend_entry_from_candidate(
                    repo, candidate, candidate_index=index, generated_on=generated_on
                )
            )
            seen_repos.add(repo)
            break

    entries.sort(key=lambda item: (str(item["repo"]).lower(), str(item["id"])))
    return entries, warnings


def build_improvements_catalog(
    states: list[dict[str, Any]],
    generated_on: str,
) -> dict[str, Any]:
    entries, warnings = collect_extend_entries(states, generated_on)
    return {
        "schema": SCHEMA,
        "generated_on": generated_on,
        "entries": entries,
        "warnings": warnings,
    }


def render_improvements_markdown(catalog: dict[str, Any]) -> str:
    generated_on = str(catalog.get("generated_on") or "")
    lines = [
        f"# Monthly capability proposals — {generated_on}",
        "",
        "At most one extend proposal per product repository. Each entry expires after its "
        "`expires_after` date. File an extend item only with "
        "`scripts/upload_repo_review_issues.py --extend-pick <id>`.",
        "",
    ]
    entries = catalog.get("entries") or []
    if not entries:
        lines.extend(["No extend proposals converged this cycle.", ""])
        return "\n".join(lines)

    for entry in entries:
        lines.extend(
            [
                f"## {entry['repo']}",
                "",
                f"- **ID:** `{entry['id']}`",
                f"- **Expires after:** {entry['expires_after']}",
                f"- **Title:** {entry['title']}",
                "",
                entry["summary"],
                "",
            ]
        )
    warnings = catalog.get("warnings") or []
    if warnings:
        lines.extend(["## Warnings", ""])
        for warning in warnings:
            lines.append(f"- {warning}")
        lines.append("")
    return "\n".join(lines)


def validate_improvements_catalog(catalog: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if catalog.get("schema") != SCHEMA:
        errors.append(f"schema: must be {SCHEMA!r}")
    if not isinstance(catalog.get("entries"), list):
        errors.append("entries: must be a list")
        return errors

    seen_repos: set[str] = set()
    for index, entry in enumerate(catalog["entries"]):
        prefix = f"entries[{index}]"
        if not isinstance(entry, dict):
            errors.append(f"{prefix}: must be an object")
            continue
        repo = str(entry.get("repo") or "").strip()
        if not repo:
            errors.append(f"{prefix}.repo: required")
        elif repo in seen_repos:
            errors.append(f"{prefix}.repo: duplicate repository {repo!r}")
        else:
            seen_repos.add(repo)
        summary = str(entry.get("summary") or "")
        if word_count(summary) > MAX_SUMMARY_WORDS:
            errors.append(
                f"{prefix}.summary: must be at most {MAX_SUMMARY_WORDS} words "
                f"(got {word_count(summary)})"
            )
        expires_after = str(entry.get("expires_after") or "").strip()
        if not expires_after:
            errors.append(f"{prefix}.expires_after: required")
        else:
            try:
                parse_calendar_day(expires_after)
            except ValueError:
                errors.append(f"{prefix}.expires_after: must be YYYY-MM-DD")
    return errors


def load_improvements_catalog(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: improvements catalog must be a JSON object")
    errors = validate_improvements_catalog(data)
    if errors:
        raise ValueError(f"{path}: invalid improvements catalog: {'; '.join(errors)}")
    return data


def lookup_extend_entry(catalog: dict[str, Any], pick_id: str) -> dict[str, Any] | None:
    for entry in catalog.get("entries") or []:
        if isinstance(entry, dict) and str(entry.get("id")) == pick_id:
            return entry
    return None


def write_improvements_catalog(
    output_dir: Path,
    states: list[dict[str, Any]],
    generated_on: str,
) -> dict[str, Any]:
    catalog = build_improvements_catalog(states, generated_on)
    errors = validate_improvements_catalog(catalog)
    if errors:
        raise ValueError("Refusing to write invalid improvements catalog: " + "; ".join(errors))
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "improvements.json").write_text(
        json.dumps(catalog, indent=2) + "\n", encoding="utf-8"
    )
    (output_dir / "improvements.md").write_text(
        render_improvements_markdown(catalog) + "\n", encoding="utf-8"
    )
    return catalog
