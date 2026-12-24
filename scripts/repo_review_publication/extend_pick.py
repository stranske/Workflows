"""Materialize a single scope=extend candidate only when explicitly picked."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

try:
    from scripts.repo_review_evaluator import (
        PRIORITY_ORDER,
        build_agent_issue_body,
        issue_candidate_records,
        normalize_issue_title,
        normalize_priority,
        review_evidence_trace_for_candidate,
    )
    from scripts.repo_review_publication.improvements_catalog import (
        extend_pick_expired,
        load_improvements_catalog,
        lookup_extend_entry,
    )
    from scripts.repo_review_publication.issue_quality import (
        ISSUE_BODY_REQUIRED_SECTIONS,
        issue_body_quality_errors,
    )
    from scripts.repo_review_round2_schema import EXTEND_SCOPE, validate_extend_scope_fields
except ModuleNotFoundError:  # pragma: no cover - direct script execution
    from repo_review_evaluator import (  # type: ignore[no-redef]
        PRIORITY_ORDER,
        build_agent_issue_body,
        issue_candidate_records,
        normalize_issue_title,
        normalize_priority,
        review_evidence_trace_for_candidate,
    )
    from repo_review_publication.improvements_catalog import (  # type: ignore[no-redef]
        extend_pick_expired,
        load_improvements_catalog,
        lookup_extend_entry,
    )
    from repo_review_publication.issue_quality import (  # type: ignore[no-redef]
        ISSUE_BODY_REQUIRED_SECTIONS,
        issue_body_quality_errors,
    )
    from repo_review_round2_schema import EXTEND_SCOPE, validate_extend_scope_fields  # type: ignore[no-redef]

EXTEND_PICK_REFUSAL_PREFIX = "extend pick refused"


def load_review_states(path: Path) -> dict[str, dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: repo-review summary must be a JSON object")
    repos = data.get("repos")
    if not isinstance(repos, list):
        raise ValueError(f"{path}: summary is missing a repos list")
    states: dict[str, dict[str, Any]] = {}
    for item in repos:
        if isinstance(item, dict):
            repo = str(item.get("repo") or "").strip()
            if repo:
                states[repo] = item
    return states


def converged_extend_candidate(state: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    converged = state.get("round2_converged")
    if not isinstance(converged, dict):
        raise ValueError(f"{entry['repo']}: round-2 converged set is missing for extend pick")
    candidates = converged.get("converged_candidates") or []
    if not isinstance(candidates, list):
        raise ValueError(f"{entry['repo']}: converged_candidates is missing for extend pick")
    try:
        index = int(entry.get("candidate_index", 0))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{entry.get('id')}: invalid candidate_index") from exc
    if index < 1 or index > len(candidates):
        raise ValueError(
            f"{entry.get('id')}: candidate_index {index} is out of range for converged set"
        )
    candidate = candidates[index - 1]
    if not isinstance(candidate, dict):
        raise ValueError(f"{entry.get('id')}: converged candidate {index} is not an object")
    if str(candidate.get("scope") or "").strip() != EXTEND_SCOPE:
        raise ValueError(
            f"{entry.get('id')}: candidate {index} is not scope=extend "
            f"(got {candidate.get('scope')!r})"
        )
    return candidate


def extend_pick_validation_errors(
    entry: dict[str, Any],
    candidate: dict[str, Any],
    *,
    as_of: str | None = None,
) -> list[str]:
    errors: list[str] = []
    expires_after = str(entry.get("expires_after") or "").strip()
    if expires_after and extend_pick_expired(expires_after, as_of=as_of):
        errors.append(
            f"extend pick {entry.get('id')} expired after {expires_after}; "
            "refresh the monthly improvements catalog before filing."
        )
    index = int(entry.get("candidate_index") or 1)
    errors.extend(
        validate_extend_scope_fields(candidate, index, field_prefix="converged_candidates")
    )
    return errors


def build_extend_pick_issue(
    state: dict[str, Any],
    entry: dict[str, Any],
    *,
    priority: str = "normal",
    as_of: str | None = None,
) -> dict[str, Any]:
    candidate_raw = converged_extend_candidate(state, entry)
    errors = extend_pick_validation_errors(entry, candidate_raw, as_of=as_of)
    if errors:
        raise ValueError(f"{EXTEND_PICK_REFUSAL_PREFIX}: {'; '.join(errors)}")

    records = issue_candidate_records(state, max_items=None)
    candidate = next(
        (
            record
            for record in records
            if record.get("candidate_index") == entry.get("candidate_index")
            and str(record.get("scope") or "") == EXTEND_SCOPE
        ),
        None,
    )
    if candidate is None:
        raise ValueError(f"{entry.get('id')}: could not resolve extend candidate record")

    normalized_priority = normalize_priority(priority)
    evidence_trace = review_evidence_trace_for_candidate(state, candidate)
    if evidence_trace is None:
        raise ValueError(
            f"{EXTEND_PICK_REFUSAL_PREFIX}: no review evidence trace matches extend candidate "
            f"{candidate['candidate_index']}: {candidate['title']}"
        )

    body = build_agent_issue_body(state, candidate, normalized_priority)
    quality_errors = issue_body_quality_errors(body)
    if quality_errors:
        raise ValueError(
            f"{EXTEND_PICK_REFUSAL_PREFIX}: extend candidate "
            f"{candidate['candidate_index']} needs issue-body revision: "
            + "; ".join(quality_errors[:5])
        )

    return {
        "repo": str(state["repo"]),
        "local_path": state.get("local_path", ""),
        "priority": normalized_priority,
        "priority_rank": PRIORITY_ORDER[normalized_priority],
        "candidate_index": int(candidate["candidate_index"]),
        "source_type": candidate["type"],
        "source": f"extend pick ({entry['id']})",
        "title": normalize_issue_title(str(candidate["title"])),
        "labels": ["repo-review-approved", f"priority:{normalized_priority}"],
        "body_format": list(ISSUE_BODY_REQUIRED_SECTIONS),
        "body_valid": True,
        "body_quality_errors": [],
        "review_evidence_trace": evidence_trace,
        "body": body,
        "feedback_notes": f"Explicit extend pick: {entry['id']}",
        "gitnexus_status": (state.get("gitnexus_map") or {}).get("status"),
        "scope": EXTEND_SCOPE,
        "extend_pick_id": entry["id"],
    }


def resolve_extend_pick_issues(
    pick_ids: list[str],
    *,
    improvements_path: Path,
    review_summary_path: Path,
    priority: str = "normal",
    as_of: str | None = None,
) -> list[dict[str, Any]]:
    catalog = load_improvements_catalog(improvements_path)
    states = load_review_states(review_summary_path)
    issues: list[dict[str, Any]] = []
    for pick_id in pick_ids:
        entry = lookup_extend_entry(catalog, pick_id)
        if entry is None:
            raise ValueError(f"{EXTEND_PICK_REFUSAL_PREFIX}: unknown extend pick id {pick_id!r}")
        repo = str(entry.get("repo") or "").strip()
        state = states.get(repo)
        if state is None:
            raise ValueError(
                f"{EXTEND_PICK_REFUSAL_PREFIX}: no repo-review state for {repo!r} "
                f"(extend pick {pick_id})"
            )
        issues.append(build_extend_pick_issue(state, entry, priority=priority, as_of=as_of))
    return issues
