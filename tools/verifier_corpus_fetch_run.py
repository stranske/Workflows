#!/usr/bin/env python3
"""Download Maint 89 corpus-trial artifacts for blind session adjudication.

After a ``corpus_adjudicator: session`` dispatch judges every case,
ratings still happen outside Actions (``docs/ops/VERIFIER_SHADOW.md``).
This helper pulls the shard JSON artifacts from a workflow run and can
emit blind prompts for the next step.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
from collections.abc import Sequence
from pathlib import Path
from urllib.error import HTTPError, URLError

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.api_client import fetch_github_api_bytes, request_json_once  # noqa: E402

SHARD_ARTIFACT_PREFIX = "verifier-shadow-corpus-"
REPORT_ARTIFACT_NAME = "verifier-shadow-corpus-report"


def github_api_token() -> str:
    for key in ("GH_TOKEN", "GITHUB_TOKEN"):
        value = (os.environ.get(key) or "").strip()
        if value:
            return value
    return ""


def default_github_repository() -> str:
    return (os.environ.get("GITHUB_REPOSITORY") or "").strip()


def list_workflow_run_artifacts(*, repo: str, run_id: str, token: str) -> list[dict]:
    if not repo or "/" not in repo:
        raise ValueError("repo must be owner/name")
    if not str(run_id).strip().isdigit():
        raise ValueError("run_id must be a numeric Actions run id")
    if not token.strip():
        raise ValueError("token must be non-empty")
    path = f"/repos/{repo}/actions/runs/{run_id.strip()}/artifacts?per_page=100"
    payload = request_json_once("GET", path, token.strip())
    artifacts = payload.get("artifacts")
    if not isinstance(artifacts, list):
        raise ValueError("unexpected artifacts list in API response")
    return [entry for entry in artifacts if isinstance(entry, dict)]


def corpus_artifact_names(artifacts: Sequence[dict]) -> list[str]:
    names: list[str] = []
    for entry in artifacts:
        name = str(entry.get("name", "")).strip()
        if name == REPORT_ARTIFACT_NAME or (
            name.startswith(SHARD_ARTIFACT_PREFIX) and name != REPORT_ARTIFACT_NAME
        ):
            names.append(name)
    return sorted(set(names))


def download_artifact_zip(
    *,
    repo: str,
    artifact_id: int,
    token: str,
    dest_dir: Path,
) -> None:
    path = f"/repos/{repo}/actions/artifacts/{artifact_id}/zip"
    raw = fetch_github_api_bytes("GET", path, token.strip(), timeout=120)
    dest_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        archive.extractall(dest_dir)


def download_run_corpus_artifacts_via_api(
    *,
    repo: str,
    run_id: str,
    token: str,
    dest: Path,
    dry_run: bool,
) -> int:
    if not repo or "/" not in repo:
        print("repo must be owner/name", file=sys.stderr)
        return 2
    if not str(run_id).strip().isdigit():
        print("run_id must be a numeric Actions run id", file=sys.stderr)
        return 2
    if not token.strip() and not dry_run:
        print("token must be non-empty", file=sys.stderr)
        return 2
    if dry_run:
        print(
            f"GET artifacts run={run_id} repo={repo} "
            f"pattern={SHARD_ARTIFACT_PREFIX}* and {REPORT_ARTIFACT_NAME} dest={dest}"
        )
        return 0
    try:
        artifacts = list_workflow_run_artifacts(repo=repo, run_id=run_id, token=token)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (HTTPError, URLError, RuntimeError) as exc:
        print(f"artifact list failed: {exc}", file=sys.stderr)
        return 1
    selected = [
        entry
        for entry in artifacts
        if str(entry.get("name", "")).strip() == REPORT_ARTIFACT_NAME
        or (
            str(entry.get("name", "")).startswith(SHARD_ARTIFACT_PREFIX)
            and str(entry.get("name", "")).strip() != REPORT_ARTIFACT_NAME
        )
    ]
    if not selected:
        print(f"run {run_id} has no verifier corpus artifacts in {repo}", file=sys.stderr)
        return 2
    for entry in selected:
        artifact_id = int(entry["id"])
        name = str(entry.get("name", "")).strip()
        target = dest / name
        try:
            download_artifact_zip(repo=repo, artifact_id=artifact_id, token=token, dest_dir=target)
        except (
            HTTPError,
            URLError,
            OSError,
            ValueError,
            RuntimeError,
            KeyError,
            zipfile.BadZipFile,
        ) as exc:
            print(f"failed to download artifact {name} ({artifact_id}): {exc}", file=sys.stderr)
            return 1
    return 0


def discover_report_path(dest: Path) -> Path | None:
    matches = sorted(dest.glob("**/corpus-report.json"))
    return matches[0] if matches else None


def candidate_report_row(report: dict, *, candidate: str) -> dict | None:
    key = candidate.strip()
    for row in report.get("candidates", []):
        if str(row.get("candidate", "")).strip() == key:
            return row
    return None


def print_report_status(report_path: Path, *, candidate: str | None) -> int:
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"could not read report {report_path}: {exc}", file=sys.stderr)
        return 2
    rows = report.get("candidates", [])
    if not isinstance(rows, list):
        print("report has no candidates list", file=sys.stderr)
        return 2
    cand = (candidate or "").strip()
    if cand:
        row = candidate_report_row(report, candidate=cand)
        if row is None:
            print(f"report has no row for {cand}", file=sys.stderr)
            return 2
        status = str(row.get("status", "")).strip()
        adjudicated = row.get("adjudicated_runs")
        print(f"candidate {cand}: {status} (adjudicated_runs={adjudicated})")
        if status == "MEETS":
            return 0
        failed = row.get("failed_criteria") or []
        if failed:
            print(f"failed_criteria: {failed}", file=sys.stderr)
        return 1
    for row in rows:
        print(
            f"{row.get('candidate')}: {row.get('status')} "
            f"(adjudicated_runs={row.get('adjudicated_runs')})"
        )
    return 0


def build_download_argv(*, run_id: str, dest: Path) -> list[str]:
    if not str(run_id).strip().isdigit():
        raise ValueError("run_id must be a numeric Actions run id")
    if not dest.name:
        raise ValueError("dest must be a non-empty path")
    return ["gh", "run", "download", str(run_id).strip(), "-D", str(dest)]


def discover_record_paths(dest: Path) -> tuple[list[Path], list[str]]:
    """Return corpus shard record files under ``dest`` and read/parse error lines."""
    paths = sorted(
        path for path in dest.glob("**/corpus-*.json") if path.name != "corpus-report.json"
    )
    usable: list[Path] = []
    errors: list[str] = []
    for path in paths:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except OSError as exc:
            errors.append(f"{path}: read error: {exc}")
            continue
        except json.JSONDecodeError as exc:
            errors.append(f"{path}: JSON error: {exc}")
            continue
        if isinstance(payload, list):
            usable.append(path)
        else:
            errors.append(f"{path}: expected JSON array of records")
    return usable, errors


def run_download(
    argv: Sequence[str],
    *,
    dry_run: bool,
    gh_executable: str = "gh",
) -> int:
    cmd = list(argv)
    cmd[0] = gh_executable
    if dry_run:
        print(subprocess.list2cmdline(cmd))
        return 0
    proc = subprocess.run(cmd, check=False)
    return int(proc.returncode)


def prepare_prompts(record_paths: Sequence[Path], out_dir: Path) -> int:
    from tools import verifier_shadow_corpus as corpus

    cases = corpus.corpus_cases()
    every = [r for path in record_paths for r in json.loads(path.read_text(encoding="utf-8"))]
    count = corpus.write_prompts(every, cases, out_dir)
    print(f"wrote {count} blind prompt(s) to {out_dir}")
    return 0


def print_session_followup(
    record_paths: Sequence[Path],
    run_id: str,
    *,
    provider: str | None,
    model_id: str | None,
) -> None:
    joined = " ".join(f'"{p}"' for p in record_paths)
    prov = (provider or "").strip() or "<provider>"
    mid = (model_id or "").strip() or "<model-id>"
    print(
        "\nNext (after filling blind answers under prompts/):\n"
        f"  python -m tools.verifier_shadow_corpus apply {joined} \\\n"
        "    --answers <answers-dir> --adjudicator <model-that-wrote-answers>\n"
        f"  python -m tools.verifier_shadow_corpus report {joined} \\\n"
        f"    --markdown maint-89-run-{run_id}-report.md "
        f"--json maint-89-run-{run_id}-report.json\n"
        "When the report shows **MEETS**, advance config/model_registry.json:\n"
        "  python tools/apply_verifier_corpus_registry_promotion.py \\\n"
        f"    --report-json maint-89-run-{run_id}-report.json --run-id {run_id} \\\n"
        f"    --provider {prov} --model-id {mid} --write\n"
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-id",
        required=True,
        help="GitHub Actions run id from maint-89-verifier-shadow-report (corpus dispatch)",
    )
    parser.add_argument(
        "--dest",
        type=Path,
        default=None,
        help="Directory for downloaded artifacts (default: ./maint-89-corpus-<run-id>)",
    )
    parser.add_argument(
        "--prepare-prompts",
        type=Path,
        default=None,
        metavar="DIR",
        help="After download, write blind session adjudication prompts to DIR",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print gh download command only")
    parser.add_argument(
        "--provider",
        default=None,
        help="Provider for apply_verifier_corpus_registry_promotion (follow-up text only)",
    )
    parser.add_argument(
        "--model-id",
        default=None,
        help="Promoted model_id for apply_verifier_corpus_registry_promotion (follow-up text only)",
    )
    parser.add_argument(
        "--via-api",
        action="store_true",
        help="Download run artifacts via GitHub REST API (uses GH_TOKEN or GITHUB_TOKEN)",
    )
    parser.add_argument(
        "--repo",
        default="",
        help="owner/repo for --via-api (default: GITHUB_REPOSITORY)",
    )
    parser.add_argument(
        "--candidate",
        default="",
        help="After download, print corpus-report status for provider:model (e.g. anthropic:claude-sonnet-5-6)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    dest = args.dest or Path(f"maint-89-corpus-{args.run_id}")
    token = github_api_token()
    use_api = args.via_api or (shutil.which("gh") is None and bool(token))
    if not args.dry_run and not use_api and shutil.which("gh") is None:
        print("gh CLI not found on PATH; set GITHUB_TOKEN and pass --via-api", file=sys.stderr)
        return 2

    if use_api:
        repo = (args.repo or default_github_repository()).strip()
        if not token and not args.dry_run:
            print("GH_TOKEN or GITHUB_TOKEN required for --via-api", file=sys.stderr)
            return 2
        rc = download_run_corpus_artifacts_via_api(
            repo=repo,
            run_id=args.run_id,
            token=token,
            dest=dest,
            dry_run=args.dry_run,
        )
        if rc != 0 or args.dry_run:
            return rc
    else:
        try:
            cmd = build_download_argv(run_id=args.run_id, dest=dest)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2

        rc = run_download(cmd, dry_run=args.dry_run)
        if rc != 0 or args.dry_run:
            return rc

    record_paths, shard_errors = discover_record_paths(dest)
    for line in shard_errors:
        print(line, file=sys.stderr)
    if not record_paths:
        names = sorted(p.name for p in dest.glob("**/*") if p.is_file())
        print(
            f"no corpus-*.json shard records under {dest}; files: {names!r}",
            file=sys.stderr,
        )
        return 2

    print(f"found {len(record_paths)} corpus shard file(s) under {dest}")
    if args.prepare_prompts is not None:
        prepare_prompts(record_paths, args.prepare_prompts)
    print_session_followup(
        record_paths,
        args.run_id,
        provider=args.provider,
        model_id=args.model_id,
    )
    report_path = discover_report_path(dest)
    cand = args.candidate.strip()
    if report_path is not None:
        report_rc = print_report_status(report_path, candidate=cand or None)
        if cand:
            return report_rc
    elif cand:
        print(f"no corpus-report.json under {dest}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
