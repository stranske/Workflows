#!/usr/bin/env python3
"""Report Maint 89 corpus-trial progress for a PR branch (dispatch vs
adjudication vs MEETS).

The labelled corpus trial is a two-step operator process after Maint 77
holds a registry selection pin: workflow dispatch judges every case;
blind session adjudication grades them. This helper uses the public
Actions API for run/artifact presence and, when GH_TOKEN is set,
downloads corpus-report.json to read candidate status.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, NamedTuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.api_client import request_json_once  # noqa: E402
from tools import verifier_corpus_fetch_run as fetch  # noqa: E402
from tools.dispatch_verifier_corpus_trial import WORKFLOW_FILE  # noqa: E402

REPORT_ARTIFACT = fetch.REPORT_ARTIFACT_NAME
MAINT89_WORKFLOW_PATH = f".github/workflows/{WORKFLOW_FILE}"


class CandidateReportProbe(NamedTuple):
    """Outcome of downloading and parsing corpus-report.json for one candidate."""

    status: str | None
    adjudicated_runs: int | None
    reason: str


def _api_get_json(path: str, *, token: str = "") -> Any:
    return request_json_once("GET", path, token.strip() or None)


def list_workflow_dispatches(
    *,
    repo: str,
    branch: str,
    token: str = "",
    limit: int = 30,
) -> list[dict[str, Any]]:
    if not repo or "/" not in repo:
        raise ValueError("repo must be owner/name")
    ref = branch.strip()
    if not ref:
        raise ValueError("branch must be non-empty")
    query = urlencode(
        {
            "branch": ref,
            "event": "workflow_dispatch",
            "per_page": str(min(max(limit, 1), 100)),
        }
    )
    path = f"/repos/{repo}/actions/workflows/{WORKFLOW_FILE}/runs?{query}"
    payload = _api_get_json(path, token=token)
    runs = payload.get("workflow_runs")
    if not isinstance(runs, list):
        raise ValueError("unexpected workflow_runs in API response")
    return [entry for entry in runs if isinstance(entry, dict)]


def run_has_corpus_report_artifact(*, repo: str, run_id: str, token: str = "") -> bool:
    path = f"/repos/{repo}/actions/runs/{run_id.strip()}/artifacts?per_page=100"
    payload = _api_get_json(path, token=token)
    artifacts = payload.get("artifacts")
    if not isinstance(artifacts, list):
        return False
    return any(str(entry.get("name", "")).strip() == REPORT_ARTIFACT for entry in artifacts)


def fetch_workflow_run(*, repo: str, run_id: str, token: str) -> dict[str, Any]:
    if not str(run_id).strip().isdigit():
        raise ValueError("run_id must be a numeric Actions run id")
    path = f"/repos/{repo}/actions/runs/{run_id.strip()}"
    payload = _api_get_json(path, token=token)
    if not isinstance(payload, dict):
        raise ValueError("unexpected workflow run payload")
    return payload


def run_is_maint89_corpus_dispatch(run: dict[str, Any]) -> bool:
    workflow_path = str(run.get("path", "")).strip()
    if not workflow_path:
        return False
    return workflow_path == MAINT89_WORKFLOW_PATH or workflow_path.endswith(f"/{WORKFLOW_FILE}")


def validate_explicit_corpus_run(
    *,
    repo: str,
    run_id: str,
    token: str,
) -> tuple[dict[str, Any] | None, str | None]:
    """When ``--run-id`` is set, ensure the run is Maint 89 with corpus artifacts."""
    if not token.strip():
        return None, "missing_token"
    run = fetch_workflow_run(repo=repo, run_id=run_id, token=token)
    if not run_is_maint89_corpus_dispatch(run):
        return None, "wrong_workflow"
    if not run_has_corpus_report_artifact(repo=repo, run_id=run_id, token=token):
        return None, "missing_corpus_artifacts"
    return run, None


def find_latest_corpus_dispatch_run(
    *,
    repo: str,
    branch: str,
    token: str = "",
) -> dict[str, Any] | None:
    for run in list_workflow_dispatches(repo=repo, branch=branch, token=token):
        run_id = str(run.get("id", "")).strip()
        if not run_id.isdigit():
            continue
        if str(run.get("status", "")).strip() != "completed":
            continue
        if str(run.get("conclusion", "")).strip() != "success":
            continue
        if not run_has_corpus_report_artifact(repo=repo, run_id=run_id, token=token):
            continue
        return run
    return None


def registry_selection_model(*, registry_path: Path, provider: str, profile: str) -> str | None:
    try:
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    provider_norm = provider.strip().lower()
    for sel in registry.get("selections", []):
        if (
            str(sel.get("profile", "")).strip() == profile
            and str(sel.get("provider", "")).strip().lower() == provider_norm
        ):
            return str(sel.get("model_id", "")).strip() or None
    return None


def report_candidate_status(
    *,
    repo: str,
    run_id: str,
    candidate: str,
    token: str,
    dest: Path | None = None,
) -> CandidateReportProbe:
    """Download corpus-report.json and read the candidate row when possible."""
    if not token.strip():
        return CandidateReportProbe(None, None, "missing_token")
    owns_dest = dest is None
    target = dest or Path(tempfile.mkdtemp(prefix="maint-89-status-"))
    try:
        rc = fetch.download_run_corpus_artifacts_via_api(
            repo=repo,
            run_id=run_id,
            token=token,
            dest=target,
            dry_run=False,
        )
        if rc != 0:
            return CandidateReportProbe(None, None, "download_error")
        report_path = fetch.discover_report_path(target)
        if report_path is None:
            return CandidateReportProbe(None, None, "missing_report")
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return CandidateReportProbe(None, None, "missing_report")
        row = fetch.candidate_report_row(report, candidate=candidate)
        if row is None:
            return CandidateReportProbe(None, None, "missing_candidate")
        status = str(row.get("status", "")).strip() or None
        adjudicated = row.get("adjudicated_runs")
        adj_int = int(adjudicated) if isinstance(adjudicated, int) else None
        return CandidateReportProbe(status, adj_int, "ok")
    finally:
        if owns_dest:
            try:
                shutil.rmtree(target)
            except OSError as exc:
                print(
                    f"warning: failed to remove temporary directory {target}: {exc}",
                    file=sys.stderr,
                )


def evaluate_status(
    *,
    repo: str,
    branch: str,
    candidate: str,
    model_id: str,
    registry_path: Path,
    profile: str,
    provider: str,
    run_id: str | None,
    token: str,
) -> tuple[str, dict[str, Any]]:
    """Return phase name and detail dict."""
    promoted = registry_selection_model(
        registry_path=registry_path, provider=provider, profile=profile
    )
    if promoted == model_id:
        return "promoted", {"registry_model_id": promoted}

    explicit_run_id = (run_id or "").strip()
    effective_run_id = explicit_run_id
    run_meta: dict[str, Any] | None = None
    if explicit_run_id:
        run_meta, validation_error = validate_explicit_corpus_run(
            repo=repo,
            run_id=explicit_run_id,
            token=token,
        )
        if validation_error == "missing_token":
            return "missing_token", {
                "run_id": explicit_run_id,
                "registry_model_id": promoted,
                "report_probe": "missing_token",
            }
        if validation_error is not None:
            return "invalid_run", {
                "run_id": explicit_run_id,
                "registry_model_id": promoted,
                "run_validation": validation_error,
            }
    elif not effective_run_id:
        run_meta = find_latest_corpus_dispatch_run(repo=repo, branch=branch, token=token)
        if run_meta is not None:
            effective_run_id = str(run_meta.get("id", "")).strip()

    if not effective_run_id:
        return "dispatch_needed", {"registry_model_id": promoted}

    probe = report_candidate_status(
        repo=repo,
        run_id=effective_run_id,
        candidate=candidate,
        token=token,
    )
    details: dict[str, Any] = {
        "run_id": effective_run_id,
        "registry_model_id": promoted,
        "report_status": probe.status,
        "adjudicated_runs": probe.adjudicated_runs,
        "report_probe": probe.reason,
    }
    if run_meta is not None:
        details["run_url"] = run_meta.get("html_url")
        details["run_created_at"] = run_meta.get("created_at")

    if probe.reason == "missing_token":
        return "missing_token", details
    if probe.reason != "ok":
        return "report_unavailable", details

    if (
        probe.status == "MEETS"
        and probe.adjudicated_runs is not None
        and probe.adjudicated_runs > 0
    ):
        return "meets_ready", details
    if (
        probe.adjudicated_runs is not None
        and probe.adjudicated_runs > 0
        and probe.status != "MEETS"
    ):
        return "adjudication_incomplete", details
    return "adjudication_pending", details


def phase_exit_code(phase: str) -> int:
    if phase == "promoted":
        return 0
    if phase == "meets_ready":
        return 0
    if phase == "adjudication_pending":
        return 1
    if phase == "adjudication_incomplete":
        return 1
    if phase == "missing_token":
        return 2
    if phase == "invalid_run":
        return 2
    if phase == "report_unavailable":
        return 2
    if phase == "dispatch_needed":
        return 2
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", required=True, help="Branch or ref Maint 89 was dispatched on")
    parser.add_argument(
        "--repo",
        default=fetch.default_github_repository() or "stranske/Workflows",
        help="owner/repo (default: GITHUB_REPOSITORY or stranske/Workflows)",
    )
    parser.add_argument(
        "--candidate",
        default="anthropic:claude-sonnet-5-6",
        help="provider:model row to read from corpus-report.json",
    )
    parser.add_argument(
        "--model-id",
        default="",
        help="Promoted model id in registry (default: suffix of --candidate)",
    )
    parser.add_argument(
        "--registry",
        type=Path,
        default=_REPO_ROOT / "config" / "model_registry.json",
    )
    parser.add_argument("--profile", default="verifier-balanced")
    parser.add_argument("--provider", default="anthropic")
    parser.add_argument("--run-id", default="", help="Specific Maint 89 workflow run id")
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable status on stdout",
    )
    args = parser.parse_args(argv)

    cand = args.candidate.strip()
    model_id = (args.model_id or "").strip() or cand.split(":", 1)[-1].strip()
    token = fetch.github_api_token()

    try:
        phase, details = evaluate_status(
            repo=args.repo.strip(),
            branch=args.ref.strip(),
            candidate=cand,
            model_id=model_id,
            registry_path=args.registry,
            profile=args.profile.strip(),
            provider=args.provider.strip(),
            run_id=args.run_id.strip() or None,
            token=token,
        )
    except (HTTPError, URLError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    payload = {"phase": phase, **details}
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"phase: {phase}")
        for key, value in details.items():
            print(f"{key}: {value}")
        if phase == "dispatch_needed":
            print(
                "\nNext: python3 tools/dispatch_verifier_corpus_trial.py "
                f"--ref {args.ref.strip()} --candidates {cand} --print-runbook",
                file=sys.stderr,
            )
        elif phase in {"adjudication_pending", "adjudication_incomplete"}:
            rid = details.get("run_id", "<RUN_ID>")
            print(
                "\nNext: blind session adjudication (docs/ops/VERIFIER_SHADOW.md), then:\n"
                f"  python3 tools/verifier_corpus_fetch_run.py --run-id {rid} "
                f"--prepare-prompts prompts/ --provider {args.provider.strip()} "
                f"--model-id {model_id}",
                file=sys.stderr,
            )
        elif phase == "meets_ready":
            rid = details.get("run_id", "<RUN_ID>")
            print(
                "\nNext: python3 tools/apply_verifier_corpus_registry_promotion.py "
                f"--report-json maint-89-run-{rid}-report.json --run-id {rid} "
                f"--provider {args.provider.strip()} --model-id {model_id} --write",
                file=sys.stderr,
            )

    return phase_exit_code(phase)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
