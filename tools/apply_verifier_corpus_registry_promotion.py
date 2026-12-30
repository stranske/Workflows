#!/usr/bin/env python3
"""Apply a verifier corpus trial MEETS result to config/model_registry.json.

Session adjudication and ``verifier_shadow_corpus report`` produce a
JSON report whose candidate row must read **MEETS**. This helper records
that evidence and advances the matching ``selections`` entry (same
pathway as the 2026-12-13 gpt-6.2-sol promotion). It does not run judges
or adjudicators.
"""

from __future__ import annotations

import argparse
import copy
import datetime as _dt
import json
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

DEFAULT_REGISTRY = _REPO_ROOT / "config" / "model_registry.json"
DEFAULT_TEMPLATE_REGISTRY = (
    _REPO_ROOT / "templates" / "consumer-repo" / "config" / "model_registry.json"
)
DEFAULT_PROFILE = "verifier-balanced"
REVIEW_INTERVAL_DAYS = 30
CORPUS_REPORT_SCHEMA = "verifier-shadow-corpus-report/v1"


def _normalize_provider(provider: str) -> str:
    normalized = (provider or "").strip().lower()
    if normalized in {"anthropic", "claude"}:
        return "anthropic"
    if normalized in {"openai", "azure-openai"}:
        return "openai"
    return normalized


def _profile_selections(registry: dict[str, Any], *, profile: str) -> list[dict[str, Any]]:
    return [
        sel
        for sel in registry.get("selections", [])
        if str(sel.get("profile", "")).strip() == profile
    ]


def _selection(registry: dict[str, Any], *, profile: str, provider: str) -> dict[str, Any] | None:
    provider = _normalize_provider(provider)
    for sel in _profile_selections(registry, profile=profile):
        if _normalize_provider(str(sel.get("provider", ""))) == provider:
            return sel
    return None


def candidate_row(report: dict[str, Any], *, provider: str, model_id: str) -> dict[str, Any]:
    key = f"{_normalize_provider(provider)}:{model_id.strip()}"
    for row in report.get("candidates", []):
        if str(row.get("candidate", "")).strip() == key:
            return row
    raise ValueError(f"report has no candidate row for {key}")


def _adjudication_phrase(corpus_adjudicator: str) -> str:
    mode = (corpus_adjudicator or "session").strip().lower()
    if mode == "api":
        return "rated by blind API adjudication"
    return "rated by blind session adjudication"


def _evidence_notes(
    row: dict[str, Any],
    *,
    run_id: str,
    corpus_candidates: str,
    corpus_adjudicator: str,
    applied_count: int | None,
) -> str:
    applied = applied_count if applied_count is not None else row.get("adjudicated_runs")
    return (
        f"maint-89 corpus run {run_id} (corpus_candidates {corpus_candidates}, "
        f"corpus_adjudicator {corpus_adjudicator}): production pair and trialled candidate on the "
        f"same judgeable recorded production inputs, {_adjudication_phrase(corpus_adjudicator)} "
        f"({applied} adjudicated). Report status MEETS: inaccurate {row.get('inaccurate_share')} "
        f"(production pair {row.get('incumbent_inaccurate_share')}), coverage "
        f"{row.get('criteria_coverage')} ({row.get('incumbent_criteria_coverage')}), usefulness "
        f"{row.get('usefulness')} ({row.get('incumbent_usefulness')}). "
        "Trial evidence on recorded inputs, not production use."
    )


def apply_corpus_promotion(
    registry: dict[str, Any],
    report: dict[str, Any],
    *,
    profile: str,
    provider: str,
    model_id: str,
    run_id: str,
    today: _dt.date,
    corpus_candidates: str,
    corpus_adjudicator: str = "session",
    applied_count: int | None = None,
    issue_ref: str = "stranske/Workflows#5356",
) -> dict[str, Any]:
    """Return a new registry after advancing ``provider``'s selection to
    ``model_id``."""
    row = candidate_row(report, provider=provider, model_id=model_id)
    if str(row.get("status", "")).strip() != "MEETS":
        raise ValueError(
            f"candidate {provider}:{model_id} status is {row.get('status')!r}, not MEETS; "
            "refusing registry promotion"
        )

    provider_norm = _normalize_provider(provider)
    selection = _selection(registry, profile=profile, provider=provider)
    if selection is None:
        raise ValueError(f"no {profile} selection for provider {provider}")
    from_id = str(selection.get("model_id", "")).strip()
    to_id = model_id.strip()

    labels = report.get("labels")
    if not isinstance(labels, dict):
        raise ValueError("report is missing labels for incumbent verification")
    for sel in _profile_selections(registry, profile=profile):
        sel_provider = _normalize_provider(str(sel.get("provider", "")))
        sel_model_id = str(sel.get("model_id", "")).strip()
        incumbent_label = f"production:{sel_provider}:{sel_model_id}"
        if incumbent_label not in labels:
            raise ValueError(f"report labels must include incumbent key {incumbent_label!r}")

    adjudicated = applied_count if applied_count is not None else row.get("adjudicated_runs")
    try:
        adjudicated_n = int(adjudicated)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        adjudicated_n = -1
    if adjudicated_n <= 0:
        raise ValueError(
            f"candidate {provider_norm}:{to_id} has no adjudicated runs ({adjudicated!r}); "
            "refusing registry promotion"
        )

    if from_id == to_id:
        raise ValueError(
            f"selection already at model_id {to_id!r}; refusing no-op registry promotion"
        )

    evidence_id = f"verifier-corpus-trial-{today.isoformat()}-{provider_norm}-{to_id}-run-{run_id}"
    new_registry = copy.deepcopy(registry)
    new_selection = _selection(new_registry, profile=profile, provider=provider)
    assert new_selection is not None

    history = new_registry.setdefault("selection_history", [])
    history.insert(
        0,
        {
            **copy.deepcopy(new_selection),
            "superseded_at": today.isoformat(),
            "superseded_by": to_id,
            "supersede_reason": (
                f"Owner direction 2026-12-06 ({issue_ref}, Maint 77 newer_version): every model moves "
                f"to its current version once the verifier corpus trial supports it. On the "
                f"{today.isoformat()} trial {to_id} met every criterion against this selection."
            ),
        },
    )

    evidence_ids = list(new_selection.get("evidence_ids", []))
    if evidence_id not in evidence_ids:
        evidence_ids.append(evidence_id)
    new_selection["model_id"] = to_id
    new_selection["evidence_ids"] = evidence_ids
    new_selection["decided_at"] = today.isoformat()
    new_selection["review_by"] = (today + _dt.timedelta(days=REVIEW_INTERVAL_DAYS)).isoformat()
    new_selection["rationale"] = (
        f"Owner direction 2026-12-06 ({issue_ref}): move to the current version of the "
        f"line after a verifier corpus trial. maint-89 run {run_id} graded {to_id} **MEETS** against "
        f"the incumbent {from_id} on the labelled corpus. "
        "Trial evidence on recorded inputs, not production use; the revert is the selection_history entry."
    )

    evidence_list = new_registry.setdefault("evidence", [])
    evidence_list.append(
        {
            "evidence_id": evidence_id,
            "kind": "verifier-corpus-trial",
            "measured_at": today.isoformat(),
            "status": "trial",
            "source_ids": [],
            "notes": _evidence_notes(
                row,
                run_id=run_id,
                corpus_candidates=corpus_candidates,
                corpus_adjudicator=corpus_adjudicator,
                applied_count=applied_count,
            ),
        }
    )
    return new_registry


def write_registry(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report-json",
        type=Path,
        required=True,
        help="JSON from: python -m tools.verifier_shadow_corpus report ... --json",
    )
    parser.add_argument(
        "--run-id", required=True, help="maint-89 workflow run id for evidence notes"
    )
    parser.add_argument("--provider", required=True, help="Registry provider (e.g. anthropic)")
    parser.add_argument(
        "--model-id", required=True, help="Promoted model_id (e.g. claude-sonnet-5-6)"
    )
    parser.add_argument(
        "--corpus-candidates",
        default="",
        help="corpus_candidates dispatch input (default: <provider>:<model-id>)",
    )
    parser.add_argument(
        "--corpus-adjudicator",
        default="session",
        choices=["session", "api"],
        help="Adjudication pathway recorded in evidence",
    )
    parser.add_argument(
        "--applied-count",
        type=int,
        default=None,
        help="Session apply count for evidence notes (default: report adjudicated_runs)",
    )
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--template-registry", type=Path, default=DEFAULT_TEMPLATE_REGISTRY)
    parser.add_argument("--profile", default=DEFAULT_PROFILE)
    parser.add_argument("--issue-ref", default="stranske/Workflows#5356")
    parser.add_argument(
        "--write",
        action="store_true",
        help="Write registry and template-registry (otherwise print promoted JSON to stdout)",
    )
    parser.add_argument(
        "--date",
        help="Override today (YYYY-MM-DD) for tests and dry runs",
    )
    args = parser.parse_args(argv)

    today = _dt.date.fromisoformat(args.date) if args.date else _dt.date.today()
    report = json.loads(args.report_json.read_text(encoding="utf-8"))
    registry = json.loads(args.registry.read_text(encoding="utf-8"))
    candidates = (
        args.corpus_candidates.strip() or f"{args.provider.strip()}:{args.model_id.strip()}"
    )

    try:
        updated = apply_corpus_promotion(
            registry,
            report,
            profile=args.profile,
            provider=args.provider,
            model_id=args.model_id,
            run_id=str(args.run_id).strip(),
            today=today,
            corpus_candidates=candidates,
            corpus_adjudicator=args.corpus_adjudicator,
            applied_count=args.applied_count,
            issue_ref=args.issue_ref,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if args.write:
        write_registry(args.registry, updated)
        if args.template_registry.is_file():
            write_registry(args.template_registry, updated)
        print(f"updated {args.registry} (and template copy when present)")
        return 0

    json.dump(updated, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
