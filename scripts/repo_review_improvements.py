"""Publish the monthly product list and resolve explicit picks."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

try:
    from scripts.repo_review_queue_builder import labels_for, trace_for
    from scripts.repo_review_round2_schema import validate_extend_candidate
except ModuleNotFoundError:  # pragma: no cover - direct script execution
    from repo_review_queue_builder import labels_for, trace_for  # type: ignore[no-redef]
    from repo_review_round2_schema import validate_extend_candidate  # type: ignore[no-redef]


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(content)
            handle.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def _unpicked_cycles(path: Path, report: dict[str, Any]) -> int:
    if not report["entries"]:
        return report.get("prior_unpicked_cycles", 0)
    if any(
        (path.parent / "improvements-details" / f"{entry['id']}.picked").is_file()
        for entry in report["entries"]
    ):
        return 0
    return report.get("prior_unpicked_cycles", 0) + 1


def monthly_review_due(path: Path, today: date) -> bool:
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return True
    expires_on_raw = report.get("expires_on")
    if expires_on_raw is None:
        return True
    try:
        expires_on = date.fromisoformat(expires_on_raw)
    except (ValueError, TypeError):
        return True
    return today > expires_on and _unpicked_cycles(path, report) < 2


def active_improvements_markdown(path: Path, today: date) -> Path | None:
    """Return the active report link and refresh Markdown from the published JSON."""
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    expires_on_raw = report.get("expires_on")
    if expires_on_raw is None:
        return None
    try:
        expires_on = date.fromisoformat(expires_on_raw)
    except (ValueError, TypeError):
        return None
    if today > expires_on:
        return None
    markdown = path.with_suffix(".md")
    content = _render_markdown(report)
    try:
        current = markdown.read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError):
        current = None
    if current != content:
        _write(markdown, content)
    return markdown


def _markdown_text(value: str) -> str:
    return re.sub(r"([\\`*_\\[\]<>~&])", r"\\\1", value)


def _render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Monthly product improvements",
        "",
        f"Published {report['generated_on']}. Picks expire after {report['expires_on']}.",
        "",
    ]
    entries = report["entries"]
    for entry in entries:
        identifier = entry["id"]
        lines.append(
            f"- [`{identifier}`](improvements-details/{identifier}.json) · "
            f"**{_markdown_text(entry['repo'])}** · **{_markdown_text(entry['title'])}** · "
            f"{_markdown_text(entry['summary'])}"
        )
    if entries:
        lines.extend(
            [
                "",
                "Run `python scripts/upload_repo_review_issues.py --extend-pick <id> --apply` to file a pick.",
            ]
        )
    else:
        lines.append("No proposals were confirmed this month.")
    return "\n".join(lines) + "\n"


def write_improvements(path: Path, repos: list[str], today: date) -> int:
    """Publish proposal details, the pick list, and its Markdown rendering in order."""
    if not monthly_review_due(path, today):
        return 0
    next_month = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
    expires_on = (next_month - timedelta(days=1)).isoformat()
    previous = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    entries = []
    proposal_payloads: dict[str, str] = {}
    for repo in sorted(set(repos)):
        converged_path = path.parent / "round2" / repo.replace("/", "__") / "converged.json"
        try:
            converged = json.loads(converged_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            continue
        candidates = converged.get("extend_candidates", [])
        if not isinstance(candidates, list) or len(candidates) > 1:
            raise ValueError(f"{repo}: expected at most one extend proposal")
        if not candidates:
            continue
        candidate = candidates[0]
        errors = validate_extend_candidate(candidate, "extend_candidates[0]")
        if errors:
            raise ValueError(f"{repo}: {'; '.join(errors)}")
        details = {"repo": repo, "expires_on": expires_on, "candidate": candidate}
        payload = json.dumps(details, indent=2, sort_keys=True) + "\n"
        identifier = "extend-" + hashlib.sha256(payload.encode()).hexdigest()[:16]
        proposal_payloads[identifier] = payload
        title = " ".join(candidate["title"].split()[:20])
        words = candidate["required_change"].split()
        summary = " ".join(words[:34]) + ("…" if len(words) > 34 else "")
        entries.append({"id": identifier, "repo": repo, "title": title, "summary": summary})

    report = {
        "generated_on": today.isoformat(),
        "expires_on": expires_on,
        "prior_unpicked_cycles": _unpicked_cycles(path, previous) if previous is not None else 0,
        "entries": entries,
    }
    for identifier, payload in proposal_payloads.items():
        _write(path.parent / "improvements-details" / f"{identifier}.json", payload)
    _write(path, json.dumps(report, indent=2) + "\n")
    _write(path.with_suffix(".md"), _render_markdown(report))
    return len(entries)


def resolve_extend_pick(path: Path, identifier: str, today: date) -> dict[str, Any]:
    if not re.fullmatch(r"extend-[a-f0-9]{16}", identifier):
        raise ValueError(f"Invalid extend identifier: {identifier}")
    proposal_path = path.parent / "improvements-details" / f"{identifier}.json"
    payload = proposal_path.read_text(encoding="utf-8")
    if identifier != "extend-" + hashlib.sha256(payload.encode()).hexdigest()[:16]:
        raise ValueError(f"Proposal evidence changed for {identifier}")
    details = json.loads(payload)
    expires_on = details["expires_on"]
    if today > date.fromisoformat(expires_on):
        raise ValueError(f"{identifier} expired after {expires_on}")
    report = json.loads(path.read_text(encoding="utf-8"))
    if not any(entry["id"] == identifier for entry in report["entries"]):
        raise ValueError(f"{identifier} is absent from the published monthly list")
    candidate = details["candidate"]
    errors = validate_extend_candidate(candidate, identifier)
    if errors:
        raise ValueError(f"Invalid proposal {identifier}: {'; '.join(errors)}")
    check = candidate["live_check"]
    tasks = "\n".join(f"- [ ] {task}" for task in candidate["tasks"])
    acceptance = "\n".join(f"- [ ] {item}" for item in candidate["acceptance_criteria"])
    non_goals = "\n".join(f"- {item}" for item in candidate["non_goals"])
    searches = "\n".join(f"- {search}" for search in candidate["searches"])
    body = f"""## Why

{candidate["gap"]}

## Scope

{candidate["required_change"]}

## Non-Goals

{non_goals}

## Tasks

{tasks}

## Acceptance Criteria

{acceptance}
- [ ] Run the live check with {check["input"]} and verify the output is {check["expected_output"]}.

## Implementation Notes

- Product contract: `{candidate["product_contract"]}`
- Closest implementation: `{candidate["closest_code"]}`
- Strongest reason to defer: {candidate["strongest_objection"]}

Search evidence:
{searches}
"""
    return {
        "scope": "extend",
        "extend_id": identifier,
        "repo": details["repo"],
        "title": candidate["title"],
        "body": body,
        "labels": labels_for(candidate),
        "review_evidence_trace": trace_for(candidate),
    }


def record_extend_pick(path: Path, identifier: str) -> None:
    _write(path.parent / "improvements-details" / f"{identifier}.picked", "picked\n")
