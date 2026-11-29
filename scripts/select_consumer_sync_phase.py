#!/usr/bin/env python3
"""Select a plan-bound preview, canary, or promotion matrix for Maint 68.

The selector is deliberately read-only.  It turns the already compiled manifest
plan into prospective per-repository evidence, and only permits the promote
matrix when every configured canary has current, green, review-clear evidence
for the exact same plan ID.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any

try:
    from scripts.consumer_sync.sync_integration_manifest_subset import (
        DEFAULT_REPO as INTEGRATION_REPO,
    )
    from scripts.list_registered_consumer_repos import is_owner_excluded
    from scripts.sync_manifest_compiler import PLAN_SCHEMA
except ImportError:
    from consumer_sync.sync_integration_manifest_subset import (  # type: ignore[no-redef]
        DEFAULT_REPO as INTEGRATION_REPO,
    )
    from list_registered_consumer_repos import is_owner_excluded  # type: ignore[no-redef]
    from sync_manifest_compiler import PLAN_SCHEMA  # type: ignore[no-redef]

CANARY_SCHEMA = "workflows.consumer-sync-canaries/v1"
PHASES = {"preview", "canary", "promote"}


class PhaseSelectionError(ValueError):
    """The requested phase cannot safely construct a write matrix."""


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PhaseSelectionError(f"invalid_json:{path}") from exc


def _parse_repos(raw: str) -> list[str]:
    repos = [
        repo.strip() for repo in raw.split(",") if repo.strip() and not is_owner_excluded(repo)
    ]
    if not repos or len(repos) != len(set(repos)):
        raise PhaseSelectionError("registered_repos_must_be_nonempty_and_unique")
    return repos


def _load_canaries(path: Path, registered_repos: list[str]) -> list[dict[str, Any]]:
    config = _read_json(path)
    if not isinstance(config, dict) or config.get("schema") != CANARY_SCHEMA:
        raise PhaseSelectionError("unsupported_canary_config_schema")
    canaries = config.get("canaries")
    if not isinstance(canaries, list):
        raise PhaseSelectionError("canary_config_requires_two_or_three_repos")
    repos: list[str] = []
    normalized: list[dict[str, Any]] = []
    for item in canaries:
        if not isinstance(item, dict):
            raise PhaseSelectionError("invalid_canary_entry")
        repo = item.get("repo")
        capabilities = item.get("capabilities")
        if isinstance(repo, str) and is_owner_excluded(repo):
            continue
        if (
            not isinstance(repo, str)
            or repo not in registered_repos
            or not isinstance(capabilities, list)
            or not capabilities
            or not all(isinstance(capability, str) and capability for capability in capabilities)
        ):
            raise PhaseSelectionError("invalid_canary_entry")
        repos.append(repo)
        normalized.append({"repo": repo, "capabilities": sorted(capabilities)})
    if not 2 <= len(normalized) <= 3:
        raise PhaseSelectionError("canary_config_requires_two_or_three_repos")
    if len(repos) != len(set(repos)):
        raise PhaseSelectionError("duplicate_canary_repo")
    return normalized


def _validate_plan(plan: Any) -> dict[str, Any]:
    if not isinstance(plan, dict) or plan.get("schema") != PLAN_SCHEMA:
        raise PhaseSelectionError("unsupported_consumer_sync_plan")
    if not isinstance(plan.get("plan_id"), str) or not plan["plan_id"].startswith("sha256:"):
        raise PhaseSelectionError("invalid_consumer_sync_plan_id")
    entries = plan.get("entries")
    removals = plan.get("removals")
    if not isinstance(entries, list) or not isinstance(removals, list):
        raise PhaseSelectionError("invalid_consumer_sync_plan_collections")
    return plan


def validate_registered_scopes(plan: Any, registered_repos: list[str]) -> None:
    """Reject stale scoped owners in the full plan before source-delta filtering."""
    plan = _validate_plan(plan)
    unregistered_scopes = sorted(
        {
            repo
            for entry in plan["entries"]
            for repo in entry.get("include_repos", [])
            if repo not in registered_repos and not is_owner_excluded(repo)
        }
    )
    if unregistered_scopes:
        raise PhaseSelectionError(
            "include_repos_contains_unregistered_repository:" + ",".join(unregistered_scopes)
        )
    removal_repos = {*registered_repos, INTEGRATION_REPO}
    unregistered_removal_skips = sorted(
        {
            repo
            for removal in plan["removals"]
            for repo in removal.get("skip_repos", [])
            if repo not in removal_repos and not is_owner_excluded(repo)
        }
    )
    if unregistered_removal_skips:
        raise PhaseSelectionError(
            "removal_skip_repos_contains_unregistered_repository:"
            + ",".join(unregistered_removal_skips)
        )


def _evidence_rows(raw: str) -> list[dict[str, Any]]:
    if not raw.strip():
        return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise PhaseSelectionError("invalid_canary_evidence_json") from exc
    if isinstance(parsed, dict):
        parsed = parsed.get("results")
    if not isinstance(parsed, list) or not all(isinstance(item, dict) for item in parsed):
        raise PhaseSelectionError("invalid_canary_evidence_json")
    return parsed


def _promotion_rejections(
    *, plan_id: str, canary_repos: list[str], evidence: list[dict[str, Any]]
) -> list[str]:
    by_repo: dict[str, dict[str, Any]] = {}
    reasons: list[str] = []
    for item in evidence:
        repo = str(item.get("repo", ""))
        if repo in canary_repos and repo in by_repo:
            reasons.append(f"duplicate_canary_evidence:{repo}")
            continue
        by_repo[repo] = item
    for repo in canary_repos:
        item = by_repo.get(repo)
        if item is None:
            reasons.append(f"missing_canary_evidence:{repo}")
            continue
        if item.get("plan_id") != plan_id:
            reasons.append(f"stale_or_mixed_plan:{repo}")
        if item.get("required_check_state") != "success":
            reasons.append(f"required_checks_not_green:{repo}")
        if (
            item.get("active_review_thread_count") != 0 or "review_disposition" in item
        ) and not _review_debt_is_clear(item):
            reasons.append(f"active_review_debt:{repo}")
    return reasons


def _review_debt_is_clear(item: dict[str, Any]) -> bool:
    """Consume the same source-owned contract as Maint 71; unavailable stays blocked."""
    contract = (
        Path(__file__).resolve().parents[1]
        / ".github/scripts/consumer_sync/sync_pr_merge_contract.js"
    )
    program = (
        "const row=JSON.parse(require('fs').readFileSync(0,'utf8'));"
        "const result=require(process.argv[1]).validateCanaryEvidence([row],[row.repo]);"
        "process.stdout.write(JSON.stringify({ok:result.ok}));"
    )
    try:
        result = subprocess.run(
            ["node", "-e", program, str(contract)],
            input=json.dumps(item),
            text=True,
            capture_output=True,
            timeout=15,
            check=False,
        )
        return result.returncode == 0 and json.loads(result.stdout).get("ok") is True
    except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
        return False


def select_phase(
    plan: Any,
    *,
    phase: str,
    registered_repos: list[str],
    canaries: list[dict[str, Any]],
    evidence: list[dict[str, Any]] | None = None,
    selected_repos: list[str] | None = None,
) -> dict[str, Any]:
    """Return a deterministic matrix plus the evidence needed to audit it."""
    if phase not in PHASES:
        raise PhaseSelectionError("unsupported_sync_phase")
    plan = _validate_plan(plan)
    registered_repos = [repo for repo in registered_repos if not is_owner_excluded(repo)]
    validate_registered_scopes(plan, registered_repos)
    canary_repos = [item["repo"] for item in canaries if not is_owner_excluded(item["repo"])]
    canaries = [item for item in canaries if not is_owner_excluded(item["repo"])]
    if len(canaries) < 2:
        raise PhaseSelectionError("canary_config_requires_two_or_three_repos")
    if selected_repos is not None:
        selected_repos = [repo for repo in selected_repos if not is_owner_excluded(repo)]
    if selected_repos is not None and not set(selected_repos) <= set(registered_repos):
        raise PhaseSelectionError("selected_repos_must_be_registered")
    target_repos = selected_repos if selected_repos is not None else registered_repos

    def affected_paths(repo: str) -> list[str]:
        """List only paths that this repository can actually receive."""
        copy_paths = {
            str(entry["target"])
            for entry in plan["entries"]
            if entry.get("target")
            and (not entry.get("include_repos") or repo in entry["include_repos"])
            and repo not in (entry.get("skip_repos") or [])
        }
        removal_paths = {
            str(item["target"])
            for item in plan["removals"]
            if item.get("target") and repo not in (item.get("skip_repos") or [])
        }
        return sorted(copy_paths | removal_paths)

    prospective = [
        {
            "repo": repo,
            "desired_hash": plan["plan_id"],
            "affected_paths": affected_paths(repo),
            "canary": repo in canary_repos,
        }
        for repo in target_repos
    ]
    if phase == "preview":
        selected = []
    elif phase == "canary":
        if selected_repos is not None:
            non_canaries = [repo for repo in selected_repos if repo not in canary_repos]
            if non_canaries:
                raise PhaseSelectionError(
                    "canary_selection_contains_non_canary:" + ",".join(non_canaries)
                )
            selected = selected_repos
        else:
            selected = canary_repos
    else:
        reasons = _promotion_rejections(
            plan_id=plan["plan_id"],
            canary_repos=canary_repos,
            evidence=evidence or [],
        )
        if reasons:
            raise PhaseSelectionError("promotion_rejected:" + ",".join(reasons))
        selected = [repo for repo in target_repos if repo not in canary_repos]
    return {
        "schema": "workflows.consumer-sync-phase-selection/v1",
        "version": 1,
        "phase": phase,
        "plan_id": plan["plan_id"],
        "canaries": canaries,
        "selected_repos": selected,
        "matrix": {"repo": selected},
        "prospective_diffs": prospective,
        "promotion_allowed": phase == "promote",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--phase", choices=sorted(PHASES), required=True)
    parser.add_argument("--registered-repos", required=True)
    parser.add_argument("--selected-repos", default="")
    parser.add_argument("--canaries", type=Path, required=True)
    parser.add_argument("--canary-evidence-json", default="")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = select_phase(
            _read_json(args.plan),
            phase=args.phase,
            registered_repos=_parse_repos(args.registered_repos),
            canaries=_load_canaries(args.canaries, _parse_repos(args.registered_repos)),
            evidence=_evidence_rows(args.canary_evidence_json),
            selected_repos=_parse_repos(args.selected_repos) if args.selected_repos else None,
        )
    except PhaseSelectionError as exc:
        parser.error(str(exc))
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
