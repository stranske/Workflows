"""Sequential per-repo coordinator for the weekly repo-review system.

Drives the full Phase-4 production flow:

1. Run the evaluator preflight (produces review-inputs.md + remote-progress.md
   + archive-progress.md per repo).
2. For each active repo, sequentially:
   a. **Skip-this-cycle gate**: borrowed from the Workflows campaign-controller
      pattern. Compare round-1 candidate fingerprint to the prior cycle's
      converged set. If materially identical, skip round-2 + upload and
      surface a "no fresh signal — coverage stable" note. Saves real compute
      on stable repos.
   b. Round-1 runner — refresh map, fan out Codex + Claude in parallel.
   c. Round-2 runner — negotiate, synthesize converged.json.
   d. Update per-repo state file.
3. Final evaluator pass produces the human-decision-packet.md with all repos'
   sections rendered.

Sequential execution is intentional (per the user's "1 repo per hour" rate-
limit-conservative cadence). Inter-repo state is held in per-repo state.json
files; there is NO global state file.

Usage:

    python scripts/repo_review_coordinator.py \\
        --output-dir docs/reports/repo-review \\
        --registry config/repo_review_registry.json

Optional `--repos REPO [REPO ...]` runs only the named subset; default is all
`active` repos in the registry.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tomllib
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import yaml

try:
    from scripts.repo_review_evaluator import load_registry
    from scripts.repo_review_round1_schema import validate_findings
    from scripts.repo_review_round2_schema import validate_converged_set
    from scripts.repo_review_state import (
        STATE_SCHEMA_VERSION,
        begin_attempt,
        finish_attempt,
        load_state,
        save_state,
        transition,
    )
except ModuleNotFoundError:  # pragma: no cover - direct script execution
    from repo_review_evaluator import load_registry  # type: ignore[no-redef]
    from repo_review_round1_schema import validate_findings  # type: ignore[no-redef]
    from repo_review_round2_schema import validate_converged_set  # type: ignore[no-redef]
    from repo_review_state import (  # type: ignore[no-redef]
        STATE_SCHEMA_VERSION,
        begin_attempt,
        finish_attempt,
        load_state,
        save_state,
        transition,
    )


# ---------------------------------------------------------------------------
# Skip-this-cycle gate
# ---------------------------------------------------------------------------


DEFAULT_PROVIDER_CAPACITY_WAIT_MAX_SECONDS = 6 * 60 * 60
DEFAULT_DOCS_DRIFT_PER_DOC_TIMEOUT = 600
DEFAULT_DOCS_DRIFT_MIN_TIMEOUT = 1800
DEFAULT_DOCS_DRIFT_BUFFER_SECONDS = 900
DEFAULT_USER_REVIEW_REPORT_TIMEOUT = 600


def _user_review_report_supports_fleet(script_path: Path, *, cwd: Path | None = None) -> bool:
    """Return True when ``script_path`` advertises a ``--fleet`` CLI option."""
    if not script_path.is_file():
        return False
    probe_cwd = cwd if cwd is not None else script_path.parent.parent
    try:
        completed = subprocess.run(
            [sys.executable, str(script_path), "--help"],
            cwd=probe_cwd,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if completed.returncode != 0:
        return False
    return bool(
        re.search(
            r"^\s{1,4}(?:-\w,\s*)?--fleet(?:\s|,|=|$)",
            completed.stdout or "",
            re.MULTILINE,
        )
    )


def build_user_review_report_cmd(
    workflows_steward_root: Path,
    output_path: Path,
) -> list[str]:
    """Build the ``user_review_report.py`` command matching the CLI's supported flags."""
    script_path = workflows_steward_root / "scripts" / "user_review_report.py"
    cmd = [sys.executable, str(script_path)]
    if _user_review_report_supports_fleet(script_path, cwd=workflows_steward_root):
        cmd.append("--fleet")
    cmd.extend(["--json", "--output", str(output_path)])
    return cmd


def provider_capacity_wait_max_seconds() -> int:
    """Mirror the child runner's bounded provider-capacity wait budget."""
    raw = os.environ.get("REPO_REVIEW_CAPACITY_WAIT_MAX_SECONDS", "").strip()
    if not raw:
        return DEFAULT_PROVIDER_CAPACITY_WAIT_MAX_SECONDS
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_PROVIDER_CAPACITY_WAIT_MAX_SECONDS
    return max(0, value)


def configured_repair_attempts(config_path: Path | None = None) -> int:
    """Return the repository-configured repair budget, with a safe default."""
    path = config_path or (
        Path(__file__).resolve().parent.parent / "config" / "repo_review_automation.toml"
    )
    try:
        with path.open("rb") as handle:
            value = tomllib.load(handle)["automation"]["timeouts"]["repair_attempts_per_phase"]
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError):
        return 2
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 2
    return value


def configured_docs_drift_timeout_values(
    config_path: Path | None = None,
) -> tuple[int, int, int]:
    """Return per-doc, minimum, and buffer timeout values from repo config."""
    path = config_path or (
        Path(__file__).resolve().parent.parent / "config" / "repo_review_automation.toml"
    )
    try:
        timeouts = tomllib.loads(path.read_text(encoding="utf-8"))["automation"]["timeouts"]
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError):
        return (
            DEFAULT_DOCS_DRIFT_PER_DOC_TIMEOUT,
            DEFAULT_DOCS_DRIFT_MIN_TIMEOUT,
            DEFAULT_DOCS_DRIFT_BUFFER_SECONDS,
        )
    if not isinstance(timeouts, dict):
        return (
            DEFAULT_DOCS_DRIFT_PER_DOC_TIMEOUT,
            DEFAULT_DOCS_DRIFT_MIN_TIMEOUT,
            DEFAULT_DOCS_DRIFT_BUFFER_SECONDS,
        )

    def positive_int(name: str, default: int) -> int:
        value = timeouts.get(name)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            return default
        return value

    return (
        positive_int("docs_drift_per_doc_seconds", DEFAULT_DOCS_DRIFT_PER_DOC_TIMEOUT),
        positive_int("docs_drift_minimum_seconds", DEFAULT_DOCS_DRIFT_MIN_TIMEOUT),
        positive_int("docs_drift_buffer_seconds", DEFAULT_DOCS_DRIFT_BUFFER_SECONDS),
    )


def nonnegative_int(value: str) -> int:
    """Argparse type for counts that may be zero but never negative."""
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be greater than or equal to zero")
    return parsed


def configured_docs_drift_doc_count(
    docs_config_path: Path,
    target_repos: list[str],
) -> int:
    """Count configured documents that the current coordinator run will scan."""
    try:
        from scripts.repo_review_docs_drift_scan import load_docs_config
    except ModuleNotFoundError:  # pragma: no cover - direct script execution
        from repo_review_docs_drift_scan import load_docs_config  # type: ignore[no-redef]

    try:
        docs_config = load_docs_config(docs_config_path)
    except (OSError, ValueError, yaml.YAMLError):
        # The child scanner reports the actionable config error. Keep a bounded
        # minimum outer timeout so that failure can reach the coordinator.
        return 0

    selected = set(target_repos)
    return sum(
        1
        for repo, repo_config in docs_config.items()
        if repo in selected and isinstance(repo_config, dict)
        for doc in (repo_config.get("docs") or [])
        if isinstance(doc, dict) and str(doc.get("path") or "").strip()
    )


def docs_drift_subprocess_timeout(
    docs_config_path: Path,
    target_repos: list[str],
    *,
    per_doc_timeout: int | None = None,
    minimum: int | None = None,
    buffer: int | None = None,
    automation_config_path: Path | None = None,
) -> int:
    """Return an honest outer bound for the sequential per-document scan."""
    configured_per_doc, configured_minimum, configured_buffer = (
        configured_docs_drift_timeout_values(automation_config_path)
    )
    per_doc_timeout = configured_per_doc if per_doc_timeout is None else per_doc_timeout
    minimum = configured_minimum if minimum is None else minimum
    buffer = configured_buffer if buffer is None else buffer
    doc_count = configured_docs_drift_doc_count(docs_config_path, target_repos)
    return max(minimum, doc_count * per_doc_timeout + buffer)


def validate_docs_drift_output(
    path: Path,
    *,
    expected_doc_count: int,
) -> tuple[bool, str]:
    """Require a fresh, complete, error-free docs-drift result before publish."""
    if not path.is_file():
        return False, f"scanner did not produce {path.name}"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return False, f"cannot parse {path.name}: {exc}"
    if not isinstance(payload, dict):
        return False, f"{path.name} root must be an object"
    generated_on = payload.get("generated_on")
    if not isinstance(generated_on, str) or not generated_on.strip():
        return False, f"{path.name} missing generated_on"
    scanned = payload.get("total_docs_scanned")
    errors = payload.get("total_errors")
    if isinstance(scanned, bool) or not isinstance(scanned, int):
        return False, f"{path.name} total_docs_scanned must be an integer"
    if isinstance(errors, bool) or not isinstance(errors, int):
        return False, f"{path.name} total_errors must be an integer"
    if scanned != expected_doc_count:
        return False, (
            f"incomplete docs coverage: scanned {scanned}, expected {expected_doc_count}"
        )
    if errors:
        return False, f"docs-drift scan recorded {errors} error(s)"
    return True, f"scanned {scanned} configured document(s) with zero errors"


def candidate_fingerprint(candidates: list[dict[str, Any]]) -> tuple[tuple[str, ...], ...]:
    """Stable fingerprint: sorted tuple of (title, gap, primary_design_ref) tuples.

    Round-2 framing nuances (origin, source-detail, etc.) are deliberately
    NOT in the fingerprint — semantic identity should match across cycles
    even if the runner relabels the source agent.
    """
    out: list[tuple[str, ...]] = []
    for cand in candidates:
        title = str(cand.get("title") or "").strip()
        gap = str(cand.get("gap") or "").strip()
        design_refs = cand.get("design_refs") or []
        primary_ref = str(design_refs[0]) if design_refs else ""
        out.append((title, gap, primary_ref))
    return tuple(sorted(out))


def archive_prior_cycle(output_dir: Path) -> dict[str, Any]:
    """Move the previous cycle's `round1/`, `round2/`, and queue artifacts into
    `<output_dir>/archive/<YYYY-MM-DD>/` so the skip-this-cycle gate has a prior
    fingerprint and the new cycle starts on a clean slate.

    The archived date is inferred from the newest `converged.json`'s mtime in
    the prior `round2/` tree. If no `round2/converged.json` exists, archiving
    is a no-op (nothing to preserve). Idempotent: re-running on an already-
    archived cycle is a no-op once the source dirs are gone.

    Returns a dict with `archived` (bool), `archive_date` (str or None),
    `moved_paths` (list of str), and `notes` (str).
    """
    import shutil

    summary: dict[str, Any] = {
        "archived": False,
        "archive_date": None,
        "moved_paths": [],
        "notes": "",
    }

    round2_dir = output_dir / "round2"
    if not round2_dir.is_dir():
        summary["notes"] = "no prior round2/ to archive"
        return summary

    # Find the newest converged.json under round2/<repo>/
    converged_paths = list(round2_dir.glob("*/converged.json"))
    if not converged_paths:
        summary["notes"] = "round2/ exists but contains no converged.json files"
        return summary

    newest_mtime = max(p.stat().st_mtime for p in converged_paths)
    archive_date = datetime.fromtimestamp(newest_mtime, tz=UTC).strftime("%Y-%m-%d")

    archive_dir = output_dir / "archive" / archive_date
    archive_dir.mkdir(parents=True, exist_ok=True)

    # If the archive target already has round2/, append a suffix so we don't clobber
    # a same-day re-run. (Multiple runs on the same day get -01, -02 suffixes.)
    if (archive_dir / "round2").exists():
        suffix = 1
        while (output_dir / "archive" / f"{archive_date}-{suffix:02d}").exists():
            suffix += 1
        archive_dir = output_dir / "archive" / f"{archive_date}-{suffix:02d}"
        archive_dir.mkdir(parents=True, exist_ok=True)
        archive_date = archive_dir.name

    moved: list[str] = []
    for name in ("round1", "round2"):
        src = output_dir / name
        if src.exists():
            dst = archive_dir / name
            shutil.move(str(src), str(dst))
            moved.append(str(dst.relative_to(output_dir)))

    queue = output_dir / "approved-issue-queue.json"
    if queue.is_file():
        dst = archive_dir / "approved-issue-queue.json"
        shutil.move(str(queue), str(dst))
        moved.append(str(dst.relative_to(output_dir)))

    summary["archived"] = True
    summary["archive_date"] = archive_date
    summary["moved_paths"] = moved
    summary["notes"] = (
        f"archived prior cycle (mtime-inferred date={archive_date}) — moved {len(moved)} paths"
    )
    return summary


def prior_converged_for_skip_check(output_dir: Path, repo: str) -> dict[str, Any] | None:
    """Look for a previously-archived converged.json for this repo to compare against.

    Convention: prior cycles' converged sets are archived under
    `<output_dir>/archive/<YYYY-MM-DD>/round2/<repo_safe>/converged.json`.
    If no archive exists, returns None and the gate cannot fire.
    """
    safe = repo.replace("/", "__")
    archive_root = output_dir / "archive"
    if not archive_root.is_dir():
        return None
    candidates: list[tuple[str, Path]] = []
    for cycle_dir in sorted(archive_root.iterdir(), reverse=True):
        if not cycle_dir.is_dir():
            continue
        path = cycle_dir / "round2" / safe / "converged.json"
        if path.is_file():
            candidates.append((cycle_dir.name, path))
            break  # newest only (we sorted reverse)
    if not candidates:
        return None
    try:
        return json.loads(candidates[0][1].read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def round1_fingerprint_from_findings(
    output_dir: Path, repo: str, agents: list[str]
) -> tuple[tuple[str, ...], ...] | None:
    """Compute the round-1 fingerprint by reading both agents' findings.json.

    Includes both ordinary candidates and extend_proposal in the fingerprint to
    ensure that new proposals trigger a full review cycle rather than being
    silently skipped.
    """
    safe = repo.replace("/", "__")
    fingerprints: list[tuple[str, ...]] = []
    for agent in agents:
        path = output_dir / "round1" / agent / safe / "findings.json"
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        for cand in data.get("candidates") or []:
            title = str(cand.get("title") or "").strip()
            gap = str(cand.get("gap") or "").strip()
            design_refs = cand.get("design_refs") or []
            primary_ref = str(design_refs[0]) if design_refs else ""
            fingerprints.append((title, gap, primary_ref))
        # Include extend_proposal in fingerprint to prevent skip when proposal changes
        proposal = data.get("extend_proposal")
        if proposal is not None and isinstance(proposal, dict):
            title = str(proposal.get("title") or "").strip()
            gap = str(proposal.get("gap") or "").strip()
            design_refs = proposal.get("design_refs") or []
            primary_ref = str(design_refs[0]) if design_refs else ""
            fingerprints.append((title, gap, primary_ref))
    return tuple(sorted(fingerprints))


def round1_findings_have_extend_proposal(output_dir: Path, repo: str, agents: list[str]) -> bool:
    """True when any agent's round-1 findings include an extend_proposal dict."""
    safe = repo.replace("/", "__")
    for agent in agents:
        path = output_dir / "round1" / agent / safe / "findings.json"
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        proposal = data.get("extend_proposal")
        if proposal is not None and isinstance(proposal, dict):
            return True
    return False


def should_skip_cycle(
    output_dir: Path,
    repo: str,
    agents: list[str],
) -> tuple[bool, str]:
    """Decide whether to short-circuit round-2 + upload for this repo.

    Returns (should_skip, reason). Skip fires only when:
      - prior converged set exists, AND
      - round-1 fingerprint is identical to prior converged + meta + deadlocked
        candidate set fingerprint, AND
      - prior wasn't itself a skip outcome (don't compound).
    """
    prior = prior_converged_for_skip_check(output_dir, repo)
    if prior is None:
        return False, "no prior cycle to compare against"
    if prior.get("synthesized_via_skip_gate"):
        return False, "prior cycle was itself a skip outcome — re-run to confirm"

    prior_candidates = list(prior.get("converged_candidates") or [])
    prior_meta = prior.get("meta_candidate")
    if isinstance(prior_meta, dict):
        prior_candidates.append(prior_meta)
    for dl in prior.get("deadlocked_candidates") or []:
        if isinstance(dl, dict):
            prior_candidates.append(dl)
    # Include extend_candidates in prior fingerprint to match round1_fingerprint_from_findings
    for ext in prior.get("extend_candidates") or []:
        if isinstance(ext, dict):
            prior_candidates.append(ext)

    prior_fp = candidate_fingerprint(prior_candidates)
    current_fp = round1_fingerprint_from_findings(output_dir, repo, agents)
    if current_fp is None:
        return False, "round-1 findings missing — cannot compute fingerprint"
    if not current_fp:
        return False, "round-1 produced 0 candidates — handle via no-new-work path, not skip"
    if prior_fp == current_fp:
        return True, (
            f"round-1 fingerprint matches prior cycle ({len(current_fp)} candidate(s) unchanged)"
        )
    return False, (
        f"round-1 fingerprint differs from prior cycle "
        f"(prior={len(prior_fp)}, current={len(current_fp)} candidate(s))"
    )


def write_skip_converged(output_dir: Path, repo: str, reason: str) -> Path:
    """Synthesize a 'skip-this-cycle' converged.json so downstream evaluator
    surfaces a clear note instead of empty round-2 state."""
    safe = repo.replace("/", "__")
    converged_path = output_dir / "round2" / safe / "converged.json"
    converged_path.parent.mkdir(parents=True, exist_ok=True)
    round1_sources = [
        {"agent": agent_dir.name, "path": str(findings.resolve())}
        for agent_dir in sorted((output_dir / "round1").glob("*"))
        if agent_dir.is_dir()
        for findings in [agent_dir / safe / "findings.json"]
        if findings.is_file()
    ]
    # Preserve at most one already-confirmed extend_candidates item from prior converged state
    # instead of raw unconfirmed round-1 extend_proposal objects. This ensures skip output
    # passes validate_converged_set and write_improvements.
    prior = prior_converged_for_skip_check(output_dir, repo)
    prior_extend = prior.get("extend_candidates") if prior else None
    extend_candidates = prior_extend[:1] if prior_extend and isinstance(prior_extend, list) else []
    payload = {
        "schema_version": "v1",
        "repo": repo,
        "turns_completed": 0,
        "round1_sources": round1_sources,
        "converged_candidates": [],
        "extend_candidates": extend_candidates,
        "deadlocked_candidates": [],
        "dropped_candidates": [],
        "meta_candidate": None,
        "meta_status": "absent",
        "deadlocked_meta": None,
        "no_new_work_justifications": [],
        "negotiation_log": [],
        "synthesized_at": datetime.now(UTC).isoformat(),
        "synthesized_via_skip_gate": True,
        "skip_reason": reason,
    }
    converged_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return converged_path


# ---------------------------------------------------------------------------
# Subprocess wrappers
# ---------------------------------------------------------------------------


@dataclass
class StepResult:
    name: str
    succeeded: bool
    duration_seconds: float
    notes: str = ""


def run_subprocess(
    cmd: list[str],
    *,
    cwd: Path,
    log_path: Path,
    name: str,
    timeout: int,
) -> StepResult:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    started = datetime.now(UTC)
    with log_path.open("w", encoding="utf-8") as fh:
        try:
            result = subprocess.run(
                cmd,
                cwd=cwd,
                stdout=fh,
                stderr=subprocess.STDOUT,
                check=False,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            duration = (datetime.now(UTC) - started).total_seconds()
            return StepResult(
                name=name,
                succeeded=False,
                duration_seconds=duration,
                notes=f"timed out after {timeout}s; log: {log_path}",
            )
    duration = (datetime.now(UTC) - started).total_seconds()
    if result.returncode != 0:
        return StepResult(
            name=name,
            succeeded=False,
            duration_seconds=duration,
            notes=f"exit {result.returncode}; log: {log_path}",
        )
    return StepResult(
        name=name,
        succeeded=True,
        duration_seconds=duration,
        notes=f"log: {log_path}",
    )


def prepare_phase_retry(
    *,
    phase: str,
    repo: str,
    output_dir: Path,
    failed_log: Path,
    repair_number: int,
) -> dict[str, Any]:
    """Preserve a failed attempt and remove only poisoned derived outputs.

    The repair is deliberately repo-scoped. Valid round-1 findings remain in
    place so a successful peer is reused. Round-2 turn outputs are quarantined
    because the runner treats an existing JSON file as reusable before schema
    validation; one malformed partial file would otherwise poison every retry.
    """
    safe = repo.replace("/", "__")
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    repair_dir = output_dir / "repairs" / safe / f"{timestamp}-{phase}-{repair_number}"
    repair_dir.mkdir(parents=True, exist_ok=False)
    preserved: list[str] = []
    quarantined: list[str] = []

    if failed_log.is_file():
        destination = repair_dir / failed_log.name
        shutil.copy2(failed_log, destination)
        preserved.append(str(destination))

    related_logs: list[Path] = []
    if phase == "round-1":
        related_logs.extend((output_dir / "logs" / "round1").glob(f"*-{safe}.log*"))
    elif phase == "round-2":
        repo_round2 = output_dir / "round2" / safe
        for path in sorted(repo_round2.glob("turn-*")):
            destination = repair_dir / path.name
            shutil.move(str(path), str(destination))
            quarantined.append(str(destination))
        for name in ("converged.json", "logs"):
            path = repo_round2 / name
            if path.exists():
                destination = repair_dir / name
                shutil.move(str(path), str(destination))
                quarantined.append(str(destination))
    elif phase == "body-writer":
        related_logs.extend((output_dir / "logs" / "body-writer").glob(f"*-{safe}.log*"))
        repo_round2 = output_dir / "round2" / safe
        repo_round2.mkdir(parents=True, exist_ok=True)
        converged = repo_round2 / "converged.json"
        baseline = repo_round2 / "converged.pre-body-writer.json"
        if converged.exists():
            destination = repair_dir / converged.name
            shutil.move(str(converged), str(destination))
            quarantined.append(str(destination))
        if baseline.is_file():
            shutil.copy2(baseline, converged)
            preserved.append(str(baseline))
        feedback = repo_round2 / "body-writer-repair-feedback.txt"
        diagnostic = ""
        if failed_log.is_file():
            with suppress(OSError):
                diagnostic = failed_log.read_text(encoding="utf-8", errors="replace")[-12_000:]
        feedback.write_text(
            "The previous body-writer attempt failed deterministic validation.\n"
            "Correct every failure below; schema-only validation is insufficient.\n\n" + diagnostic,
            encoding="utf-8",
        )

    for path in related_logs:
        if not path.is_file():
            continue
        destination = repair_dir / path.name
        if destination.exists():
            continue
        shutil.copy2(path, destination)
        preserved.append(str(destination))

    actions = {
        "phase": phase,
        "repo": repo,
        "repair_number": repair_number,
        "created_at": datetime.now(UTC).isoformat(),
        "repair_dir": str(repair_dir),
        "preserved": preserved,
        "quarantined": quarantined,
    }
    (repair_dir / "repair.json").write_text(json.dumps(actions, indent=2) + "\n", encoding="utf-8")

    state = load_state(output_dir, repo)
    attempt = begin_attempt(state, phase=f"{phase}-repair", agent="coordinator")
    notes = (
        f"repair {repair_number}: preserved={len(preserved)} "
        f"quarantined={len(quarantined)} at {repair_dir}"
    )
    finish_attempt(state, attempt, succeeded=True, notes=notes)
    save_state(output_dir, state)
    return actions


def run_subprocess_with_repairs(
    cmd: list[str],
    *,
    cwd: Path,
    log_path: Path,
    name: str,
    timeout: int,
    repo: str,
    output_dir: Path,
    repair_attempts: int,
    stop_retry_when: Callable[[Path], bool] | None = None,
) -> tuple[StepResult, list[dict[str, Any]], list[dict[str, Any]]]:
    """Run a repo phase and perform a recorded, bounded repair before retry."""
    attempts: list[dict[str, Any]] = []
    repairs: list[dict[str, Any]] = []
    result = StepResult(name=name, succeeded=False, duration_seconds=0.0)
    for attempt_number in range(1, repair_attempts + 2):
        result = run_subprocess(
            cmd,
            cwd=cwd,
            log_path=log_path,
            name=name,
            timeout=timeout,
        )
        attempts.append(
            {
                "attempt": attempt_number,
                "succeeded": result.succeeded,
                "duration_seconds": result.duration_seconds,
                "notes": result.notes,
            }
        )
        if result.succeeded or attempt_number > repair_attempts:
            break
        if stop_retry_when is not None and stop_retry_when(log_path):
            break
        try:
            repair = prepare_phase_retry(
                phase=name,
                repo=repo,
                output_dir=output_dir,
                failed_log=log_path,
                repair_number=attempt_number,
            )
        except OSError as exc:
            result = StepResult(
                name=name,
                succeeded=False,
                duration_seconds=result.duration_seconds,
                notes=f"repair preparation failed: {exc}",
            )
            repairs.append(
                {
                    "phase": name,
                    "repo": repo,
                    "repair_number": attempt_number,
                    "succeeded": False,
                    "diagnostic": str(exc),
                }
            )
            break
        repairs.append(repair)
        print(
            f"[coordinator] {repo}: {name} failed; repair {attempt_number} "
            f"recorded at {repair['repair_dir']}; retrying"
        )
    return result, attempts, repairs


HEAD_DRIFT_MARKERS = (
    "does not match origin/main",
    "exact-head mismatch",
    "exact head mismatch",
    "source commit mismatch",
    "round-1 source commit does not match reviewed repo head",
    "source_commit mismatch",
)


def log_indicates_head_drift(log_path: Path) -> bool:
    """Return whether a failed phase used a source head that is now stale."""
    try:
        diagnostic = log_path.read_text(encoding="utf-8", errors="replace").lower()
    except OSError:
        return False
    return any(marker in diagnostic for marker in HEAD_DRIFT_MARKERS)


def prepare_head_drift_restart(
    *,
    repo: str,
    output_dir: Path,
    log_dir: Path,
    restart_number: int,
    failed_phase: str,
) -> dict[str, Any]:
    """Quarantine all repo-scoped analysis before restarting from round 1.

    A later phase cannot repair findings produced from an obsolete commit.  A
    full repo restart deliberately discards only derived analysis for that repo;
    the next round-1 sync then establishes a new exact-head provenance chain and
    rebuilds GitNexus when necessary.
    """
    safe = repo.replace("/", "__")
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    repair_dir = output_dir / "repairs" / safe / f"{timestamp}-head-drift-{restart_number}"
    repair_dir.mkdir(parents=True, exist_ok=False)
    preserved: list[str] = []
    quarantined: list[str] = []

    repo_log_dir = log_dir / safe
    if repo_log_dir.is_dir():
        log_destination = repair_dir / "coordinator-logs"
        shutil.copytree(repo_log_dir, log_destination)
        preserved.append(str(log_destination))

    round1_root = output_dir / "round1"
    for agent_dir in sorted(round1_root.iterdir()) if round1_root.is_dir() else []:
        source = agent_dir / safe
        if not source.exists():
            continue
        destination = repair_dir / "round1" / agent_dir.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(destination))
        quarantined.append(str(destination))

    repo_round2 = output_dir / "round2" / safe
    if repo_round2.exists():
        destination = repair_dir / "round2"
        shutil.move(str(repo_round2), str(destination))
        quarantined.append(str(destination))

    repo_preflight = output_dir / "repos" / safe
    if repo_preflight.exists():
        destination = repair_dir / "preflight"
        shutil.move(str(repo_preflight), str(destination))
        quarantined.append(str(destination))

    actions = {
        "phase": "head-drift-restart",
        "failed_phase": failed_phase,
        "repo": repo,
        "restart_number": restart_number,
        "created_at": datetime.now(UTC).isoformat(),
        "repair_dir": str(repair_dir),
        "preserved": preserved,
        "quarantined": quarantined,
    }
    (repair_dir / "repair.json").write_text(
        json.dumps(actions, indent=2) + "\n",
        encoding="utf-8",
    )

    state = load_state(output_dir, repo)
    attempt = begin_attempt(state, phase="head-drift-restart", agent="coordinator")
    finish_attempt(
        state,
        attempt,
        succeeded=True,
        notes=f"restart {restart_number}: stale {failed_phase} analysis moved to {repair_dir}",
    )
    save_state(output_dir, state)
    return actions


def failed_repo_phase(report: dict[str, Any]) -> str | None:
    """Return the first failed required phase, or ``None`` for a valid repo result."""
    if not (report.get("round1") or {}).get("succeeded"):
        return "round-1"
    if report.get("skip_gate_fired"):
        return None
    if not (report.get("round2") or {}).get("succeeded"):
        return "round-2"
    if not (report.get("body_writer") or {}).get("succeeded"):
        return "body-writer"
    return None


AGGREGATE_OUTPUT_NAMES = (
    "approved-issue-queue.json",
    "approved-issue-queue.md",
    "docs-drift-scan.json",
    "human-decision-packet.md",
    "repo-review-summary.json",
)


TERMINAL_SEMANTIC_REVIEW_STATUSES = frozenset({"round2-converged", "round2-deadlocked"})
ROUND1_PROVENANCE_SCHEMA = "repo-review-round1-provenance/v1"


def _load_json_object(path: Path, *, label: str) -> tuple[dict[str, Any] | None, str | None]:
    """Load a JSON object or return one concise, artifact-specific error."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return None, f"cannot read {label}: {exc}"
    if not isinstance(data, dict):
        return None, f"{label} must be a JSON object"
    return data, None


def current_repo_head(repo_path: Path) -> tuple[str | None, str | None]:
    """Return the exact checked-out commit for final provenance comparison."""
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_path), "rev-parse", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"cannot resolve current HEAD: {exc}"
    head = result.stdout.strip()
    if result.returncode != 0 or not head:
        diagnostic = (result.stderr or result.stdout).strip()[:300]
        return None, f"cannot resolve current HEAD: {diagnostic or 'git rev-parse failed'}"
    return head, None


def validate_fleet_provenance(
    *,
    output_dir: Path,
    repo_configs: list[Any],
    agents: list[str],
    workspace_root: Path,
) -> dict[str, Any]:
    """Fail closed when semantic review artifacts no longer describe current heads.

    This guard deliberately runs immediately before and after final evaluation.
    The evaluator renders stored findings but does not attest their sidecars, so
    a source advance after a repo's round-1 pass must never publish a packet.
    """
    checked_at = datetime.now(UTC).isoformat()
    repo_reports: list[dict[str, Any]] = []
    for repo_config in repo_configs:
        repo = str(repo_config.repo)
        safe = repo.replace("/", "__")
        errors: list[str] = []
        repo_path = workspace_root / str(repo_config.local_path)
        head, head_error = current_repo_head(repo_path)
        if head_error:
            errors.append(head_error)

        state_path = output_dir / "round2" / safe / "state.json"
        try:
            state = load_state(output_dir, repo)
        except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
            errors.append(f"cannot load terminal review state at {state_path}: {exc}")
        else:
            if state.schema_version != STATE_SCHEMA_VERSION:
                errors.append(
                    f"state schema_version={state.schema_version!r}, "
                    f"expected {STATE_SCHEMA_VERSION!r}"
                )
            if state.repo != repo:
                errors.append(f"state repo={state.repo!r}, expected {repo!r}")
            if state.status not in TERMINAL_SEMANTIC_REVIEW_STATUSES:
                errors.append(
                    f"semantic review state is {state.status!r}, expected one of "
                    f"{sorted(TERMINAL_SEMANTIC_REVIEW_STATUSES)}"
                )

        converged_path = output_dir / "round2" / safe / "converged.json"
        converged, converged_error = _load_json_object(converged_path, label="converged.json")
        if converged_error:
            errors.append(converged_error)
        elif converged is not None:
            errors.extend(validate_converged_set(converged, expected_repo=repo))

        for agent in agents:
            findings_path = output_dir / "round1" / agent / safe / "findings.json"
            findings, findings_error = _load_json_object(
                findings_path, label=f"{agent} findings.json"
            )
            if findings_error:
                errors.append(findings_error)
            elif findings is not None:
                errors.extend(
                    f"{agent} findings schema: {error}"
                    for error in validate_findings(findings, expected_repo=repo)
                )

            provenance_path = findings_path.with_name("findings.provenance.json")
            provenance, provenance_error = _load_json_object(
                provenance_path, label=f"{agent} findings provenance"
            )
            if provenance_error:
                errors.append(provenance_error)
            elif provenance is not None:
                expected = {
                    "schema": ROUND1_PROVENANCE_SCHEMA,
                    "repo": repo,
                    "agent": agent,
                    "source_commit": head,
                }
                for key, value in expected.items():
                    if provenance.get(key) != value:
                        errors.append(
                            f"{agent} provenance {key}={provenance.get(key)!r}, expected {value!r}"
                        )

        repo_reports.append({"repo": repo, "head": head, "errors": errors})
    return {
        "ok": not any(report["errors"] for report in repo_reports),
        "checked_at": checked_at,
        "repos": repo_reports,
    }


def desktop_action_needed_path() -> Path:
    """Return the persistent notification surface that must not outlive a failure."""
    return Path.home() / "Desktop" / "REPO-REVIEW-ACTION-NEEDED.md"


def fail_for_fleet_provenance(*, output_dir: Path, phase: str, audit: dict[str, Any]) -> None:
    """Quarantine publishable artifacts and leave concrete drift evidence."""
    failed = next((item for item in audit["repos"] if item["errors"]), None)
    repo = str((failed or {}).get("repo") or "fleet")
    desktop_notice = desktop_action_needed_path()
    quarantined_outputs = quarantine_aggregate_outputs(
        output_dir,
        repo=repo,
        phase=phase,
        extra_paths=(desktop_notice,),
    )
    (output_dir / "repo-review-run-failure.json").write_text(
        json.dumps(
            {
                "schema": "repo-review-run-failure/v1",
                "failed_at": datetime.now(UTC).isoformat(),
                "repo": repo,
                "phase": phase,
                "quarantined_aggregate_outputs": quarantined_outputs,
                "provenance_audit": audit,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def quarantine_aggregate_outputs(
    output_dir: Path,
    *,
    repo: str,
    phase: str,
    extra_paths: tuple[Path, ...] = (),
) -> list[str]:
    """Move stale publishable outputs aside when a required phase fails."""
    candidates = [output_dir / name for name in AGGREGATE_OUTPUT_NAMES]
    candidates.extend(extra_paths)
    existing = list(dict.fromkeys(path for path in candidates if path.is_file()))
    if not existing:
        return []
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    safe = repo.replace("/", "__")
    quarantine_dir = output_dir / "failed-runs" / f"{timestamp}-{safe}-{phase}"
    quarantine_dir.mkdir(parents=True, exist_ok=False)
    moved: list[str] = []
    for source in existing:
        destination = quarantine_dir / source.name
        shutil.move(str(source), str(destination))
        moved.append(str(destination.relative_to(output_dir)))
    return moved


# ---------------------------------------------------------------------------
# Per-repo coordinator
# ---------------------------------------------------------------------------


def round2_subprocess_timeout(
    round2_timeout: int,
    max_turns: int,
    n_agents: int,
    buffer: int = 1500,
) -> int:
    """Return the subprocess wrapper timeout for the full multi-turn round-2 budget.

    ``round2_timeout`` is the per-agent-turn budget (passed as ``--turn-timeout``
    to the runner).  The runner's legitimate worst-case runtime is
    ``max_turns * n_agents * round2_timeout`` plus the bounded provider reset
    waits and a fixed buffer for synthesis and overhead.
    """
    return (
        max_turns * n_agents * round2_timeout
        + max_turns * provider_capacity_wait_max_seconds()
        + buffer
    )


def coordinate_repo(
    *,
    repo: str,
    output_dir: Path,
    workflows_steward_root: Path,
    registry_path: Path,
    agents: list[str],
    log_dir: Path,
    round1_timeout: int,
    round2_timeout: int,
    max_turns: int,
    skip_gate_enabled: bool,
    extend_due: bool = False,
    repair_attempts: int = 2,
) -> dict[str, Any]:
    """Run the full Phase-4 flow for one repo. Returns a small report dict."""
    safe = repo.replace("/", "__")
    repo_log_dir = log_dir / safe
    repo_log_dir.mkdir(parents=True, exist_ok=True)

    report: dict[str, Any] = {
        "repo": repo,
        "started_at": datetime.now(UTC).isoformat(),
        "round1": None,
        "round2": None,
        "body_writer": None,
        "skip_gate_fired": False,
        "skip_reason": "",
    }

    # 1. Round-1 fan-out (refreshes map + spawns Codex + Claude in parallel).
    r1_cmd = [
        sys.executable,
        str(workflows_steward_root / "scripts" / "repo_review_round1_runner.py"),
        "--repo",
        repo,
        "--output-dir",
        str(output_dir),
        "--registry",
        str(registry_path),
        "--agents",
        *agents,
        "--turn-timeout",
        str(round1_timeout),
    ]
    if extend_due:
        r1_cmd.append("--extend")
    r1_result, r1_attempts, r1_repairs = run_subprocess_with_repairs(
        r1_cmd,
        cwd=workflows_steward_root,
        log_path=repo_log_dir / "round1-runner.log",
        name="round-1",
        timeout=(2 * round1_timeout) + provider_capacity_wait_max_seconds() + 1500,
        repo=repo,
        output_dir=output_dir,
        repair_attempts=repair_attempts,
    )
    report["round1"] = {
        "succeeded": r1_result.succeeded,
        "duration_seconds": r1_result.duration_seconds,
        "notes": r1_result.notes,
        "attempts": r1_attempts,
        "repairs": r1_repairs,
    }
    if not r1_result.succeeded:
        return report

    # 2. Skip-this-cycle gate (after round-1, before round-2).
    if skip_gate_enabled:
        should_skip, reason = should_skip_cycle(output_dir, repo, agents)
        if (
            should_skip
            and extend_due
            and round1_findings_have_extend_proposal(output_dir, repo, agents)
        ):
            should_skip = False
            reason = (
                "extend-due monthly review with extend_proposal — "
                "bypass unchanged-cycle shortcut"
            )
        report["skip_gate_fired"] = should_skip
        report["skip_reason"] = reason
        if should_skip:
            converged_path = write_skip_converged(output_dir, repo, reason)
            state = load_state(output_dir, repo)
            transition(
                state,
                status="round2-converged",
                note=f"skip-this-cycle gate fired: {reason}",
            )
            save_state(output_dir, state)
            print(
                f"[coordinator] {repo}: SKIP gate fired ({reason}); "
                f"converged.json written at {converged_path.name}"
            )
            return report

    # 3. Round-2 negotiation + synthesis.
    # NB: round-2 runner takes `--agents` as a SINGLE comma-separated string
    # (`"codex,claude"`), unlike round-1 runner which takes `nargs="+"`. Don't
    # spread `*agents` here — that becomes positional args round-2 rejects.
    r2_cmd = [
        sys.executable,
        str(workflows_steward_root / "scripts" / "repo_review_round2_runner.py"),
        "--repo",
        repo,
        "--output-dir",
        str(output_dir),
        "--registry",
        str(registry_path),
        "--agents",
        ",".join(agents),
        "--turn-timeout",
        str(round2_timeout),
    ]
    r2_result, r2_attempts, r2_repairs = run_subprocess_with_repairs(
        r2_cmd,
        cwd=workflows_steward_root,
        log_path=repo_log_dir / "round2-runner.log",
        name="round-2",
        timeout=round2_subprocess_timeout(round2_timeout, max_turns, len(agents)),
        repo=repo,
        output_dir=output_dir,
        repair_attempts=repair_attempts,
        stop_retry_when=log_indicates_head_drift,
    )
    report["round2"] = {
        "succeeded": r2_result.succeeded,
        "duration_seconds": r2_result.duration_seconds,
        "notes": r2_result.notes,
        "attempts": r2_attempts,
        "repairs": r2_repairs,
    }
    if not r2_result.succeeded:
        return report

    # A body-writer retry must start from the converged round-2 data. The
    # writer deliberately leaves nonempty bodies alone, so retrying against a
    # malformed or quality-gate-failed body would reproduce the same failure.
    converged_path = output_dir / "round2" / safe / "converged.json"
    baseline_path = converged_path.with_name("converged.pre-body-writer.json")
    repair_feedback = converged_path.with_name("body-writer-repair-feedback.txt")
    repair_feedback.unlink(missing_ok=True)
    if converged_path.is_file():
        shutil.copy2(converged_path, baseline_path)

    # 4. Body-writer pass (iter-9 lesson): convert structured candidates into
    #    AGENT_ISSUE_FORMAT.md-compliant agent-ready issue bodies. The local
    #    repo is already at origin head from the round-1-runner sync step.
    bw_cmd = [
        sys.executable,
        str(workflows_steward_root / "scripts" / "repo_review_body_writer.py"),
        "--repo",
        repo,
        "--output-dir",
        str(output_dir),
        "--registry",
        str(registry_path),
        # `claude` is required (not `codex`) when the body-writer runs nested
        # under `codex exec` — codex's `apply_patch` and `exec_command` tools
        # both go through a fs sandbox helper that calls `sandbox-exec` to
        # apply a sub-sandbox profile. macOS does not allow nested
        # `sandbox-exec` calls and the helper fails with status 71:
        # "sandbox_apply: Operation not permitted". The body-writer specifically
        # needs to MODIFY an existing converged.json (round-1/round-2 agents
        # write fresh files and lucked through with apply_patch retries; the
        # body-writer's update-file path consistently EPERMs). Claude's Edit
        # tool writes directly without sandbox-exec wrapping and works in the
        # nested context. Empirically verified 2026-05-07 (attempt-7).
        "--agent",
        "claude",
        "--timeout",
        str(min(round2_timeout, 60 * 60)),
    ]
    bw_result, bw_attempts, bw_repairs = run_subprocess_with_repairs(
        bw_cmd,
        cwd=workflows_steward_root,
        log_path=repo_log_dir / "body-writer.log",
        name="body-writer",
        timeout=(2 * min(round2_timeout, 60 * 60) + provider_capacity_wait_max_seconds() + 600),
        repo=repo,
        output_dir=output_dir,
        repair_attempts=repair_attempts,
        # Restoring the same converged baseline cannot cure source-head drift.
        # Return control immediately so the outer loop can restart this repo at
        # round 1 and re-establish exact-head provenance.
        stop_retry_when=log_indicates_head_drift,
    )
    report["body_writer"] = {
        "succeeded": bw_result.succeeded,
        "duration_seconds": bw_result.duration_seconds,
        "notes": bw_result.notes,
        "attempts": bw_attempts,
        "repairs": bw_repairs,
    }

    return report


def coordinate_repo_with_restarts(
    *,
    repo: str,
    output_dir: Path,
    workflows_steward_root: Path,
    registry_path: Path,
    agents: list[str],
    log_dir: Path,
    round1_timeout: int,
    round2_timeout: int,
    max_turns: int,
    skip_gate_enabled: bool,
    extend_due: bool = False,
    repair_attempts: int = 2,
) -> dict[str, Any]:
    """Coordinate a repo, restarting the full provenance chain on head drift."""
    restarts: list[dict[str, Any]] = []
    prior_attempts: list[dict[str, Any]] = []
    report: dict[str, Any] = {}

    for restart_number in range(repair_attempts + 1):
        report = coordinate_repo(
            repo=repo,
            output_dir=output_dir,
            workflows_steward_root=workflows_steward_root,
            registry_path=registry_path,
            agents=agents,
            log_dir=log_dir,
            round1_timeout=round1_timeout,
            round2_timeout=round2_timeout,
            max_turns=max_turns,
            skip_gate_enabled=skip_gate_enabled,
            extend_due=extend_due,
            repair_attempts=repair_attempts,
        )
        failed_phase = failed_repo_phase(report)
        if failed_phase is None:
            break

        phase_log_name = {
            "round-1": "round1-runner.log",
            "round-2": "round2-runner.log",
            "body-writer": "body-writer.log",
        }[failed_phase]
        phase_log = log_dir / repo.replace("/", "__") / phase_log_name
        if not log_indicates_head_drift(phase_log) or restart_number >= repair_attempts:
            break

        prior_attempts.append(report)
        try:
            repair = prepare_head_drift_restart(
                repo=repo,
                output_dir=output_dir,
                log_dir=log_dir,
                restart_number=restart_number + 1,
                failed_phase=failed_phase,
            )
        except OSError as exc:
            report["head_drift_restart_error"] = f"repair preparation failed: {exc}"
            print(
                f"[coordinator] {repo}: head-drift restart preparation failed: {exc}",
                file=sys.stderr,
            )
            break
        restarts.append(repair)

        # The review brief is source-derived too. Regenerate active-repo inputs
        # after quarantine so round 1 cannot consume an inventory or GitNexus
        # status captured from the obsolete commit. Aggregate files written by
        # this preflight are provisional and will be replaced by the final pass.
        restart_preflight_log = (
            log_dir / repo.replace("/", "__") / f"preflight-restart-{restart_number + 1}.log"
        )
        restart_preflight = run_subprocess(
            [
                sys.executable,
                str(workflows_steward_root / "scripts" / "repo_review_evaluator.py"),
                "--registry",
                str(registry_path),
                "--output-dir",
                str(output_dir),
                "--status",
                "active",
                "--skip-gitnexus-preflight",
            ],
            cwd=workflows_steward_root,
            log_path=restart_preflight_log,
            name="head-drift-preflight",
            timeout=1200,
        )
        repair["preflight"] = {
            "succeeded": restart_preflight.succeeded,
            "duration_seconds": restart_preflight.duration_seconds,
            "notes": restart_preflight.notes,
        }
        try:
            (Path(repair["repair_dir"]) / "repair.json").write_text(
                json.dumps(repair, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            report["head_drift_restart_error"] = f"repair evidence update failed: {exc}"
            print(
                f"[coordinator] {repo}: head-drift repair evidence update failed: {exc}",
                file=sys.stderr,
            )
            break
        if not restart_preflight.succeeded:
            report["head_drift_restart_error"] = restart_preflight.notes
            print(
                f"[coordinator] {repo}: head-drift preflight refresh failed: "
                f"{restart_preflight.notes}",
                file=sys.stderr,
            )
            break
        print(
            f"[coordinator] {repo}: {failed_phase} detected source-head drift; "
            f"restart {restart_number + 1} recorded at {repair['repair_dir']}; "
            "restarting from round 1"
        )

    if restarts:
        report["head_drift_restarts"] = restarts
        report["prior_stale_head_attempts"] = prior_attempts
    return report


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def run(args: argparse.Namespace) -> int:
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    failure_marker = output_dir / "repo-review-run-failure.json"
    failure_marker.unlink(missing_ok=True)
    registry_path = Path(args.registry).resolve()
    workflows_steward_root = registry_path.parent.parent

    workspace_root, _excluded, repos, _archive_paths = load_registry(registry_path)
    target_repos: list[str]
    if args.repos:
        active_registry_set = {r.repo for r in repos if r.status == "active"}
        registered_set = {r.repo for r in repos}
        target_repos = [repo for repo in args.repos if repo in active_registry_set]
        unregistered = [repo for repo in args.repos if repo not in registered_set]
        inactive = [
            repo
            for repo in args.repos
            if repo in registered_set and repo not in active_registry_set
        ]
        if unregistered:
            print(
                f"[coordinator] skipping unregistered: {', '.join(unregistered)}",
                file=sys.stderr,
            )
        if inactive:
            print(
                f"[coordinator] skipping non-active: {', '.join(inactive)}",
                file=sys.stderr,
            )
    else:
        target_repos = [r.repo for r in repos if r.status == "active"]

    if not target_repos:
        print("[coordinator] no active repos to process", file=sys.stderr)
        return 2

    log_dir = output_dir / "logs" / "coordinator"
    log_dir.mkdir(parents=True, exist_ok=True)

    print(
        f"[coordinator] processing {len(target_repos)} repo(s) sequentially: "
        f"{', '.join(target_repos)}"
    )

    # 0. Auto-archive the prior cycle so the skip-this-cycle gate has a prior
    #    fingerprint and the new cycle starts clean. No-op if `<output_dir>/round2/`
    #    is absent or empty. Skip with --skip-auto-archive.
    # Focused runs are diagnostic only. They must retain the other active
    # repositories' evidence because the evaluator still renders fleet-wide
    # output and the fleet guard therefore audits that same scope.
    if not args.skip_auto_archive and not args.repos:
        archive_summary = archive_prior_cycle(output_dir)
        if archive_summary["archived"]:
            print(
                f"[coordinator] auto-archive: {archive_summary['notes']} → "
                f"archive/{archive_summary['archive_date']}/"
            )
    else:
        if args.repos and not args.skip_auto_archive:
            print("[coordinator] auto-archive: skipped — focused diagnostic run")
        else:
            print("[coordinator] auto-archive: skipped by --skip-auto-archive")

    # 0b. User-review report: run after archiving and before preflight so the
    #     final validate_fleet_provenance check remains directly before notify.
    #     Failures are non-fatal and never change the review exit code.
    user_review_report_path = output_dir / "user-review-report.json"
    if not args.repos:
        user_review_report_path.unlink(missing_ok=True)
        print("[coordinator] running user-review report")
        user_review_cmd = build_user_review_report_cmd(
            workflows_steward_root,
            user_review_report_path,
        )
        user_review_result = run_subprocess(
            user_review_cmd,
            cwd=workflows_steward_root,
            log_path=log_dir / "user-review-report.log",
            name="user-review-report",
            timeout=DEFAULT_USER_REVIEW_REPORT_TIMEOUT,
        )
        if not user_review_result.succeeded:
            print(
                f"[coordinator] user-review-report FAILED (non-fatal): {user_review_result.notes}",
                file=sys.stderr,
            )

    # 1. Evaluator preflight (produces review-inputs.md, remote-progress.md, etc.).
    if not args.skip_preflight:
        print("[coordinator] running evaluator preflight")
        preflight_cmd = [
            sys.executable,
            str(workflows_steward_root / "scripts" / "repo_review_evaluator.py"),
            "--registry",
            str(registry_path),
            "--output-dir",
            str(output_dir),
        ]
        if args.skip_gitnexus_preflight:
            preflight_cmd.append("--skip-gitnexus-preflight")
        preflight_result = run_subprocess(
            preflight_cmd,
            cwd=workflows_steward_root,
            log_path=log_dir / "preflight.log",
            name="preflight",
            timeout=1200,
        )
        if not preflight_result.succeeded:
            print(
                f"[coordinator] preflight FAILED: {preflight_result.notes}",
                file=sys.stderr,
            )
            return 1

    try:
        from scripts.repo_review_improvements import (
            active_improvements_markdown,
            monthly_review_due,
            write_improvements,
        )
    except ModuleNotFoundError:
        from repo_review_improvements import (  # type: ignore[no-redef]
            active_improvements_markdown,
            monthly_review_due,
            write_improvements,
        )
    run_date = date.today()
    improvements_path = output_dir / "improvements.json"
    extend_due = monthly_review_due(improvements_path, run_date)

    # 2. Per-repo sequential coordination.
    reports: list[dict[str, Any]] = []
    for repo in target_repos:
        print(f"[coordinator] {repo}: starting per-repo flow")
        report = coordinate_repo_with_restarts(
            repo=repo,
            output_dir=output_dir,
            workflows_steward_root=workflows_steward_root,
            registry_path=registry_path,
            agents=list(args.agents),
            log_dir=log_dir,
            round1_timeout=args.round1_timeout,
            round2_timeout=args.round2_timeout,
            max_turns=args.max_turns,
            skip_gate_enabled=not args.disable_skip_gate,
            extend_due=extend_due,
            repair_attempts=getattr(args, "repair_attempts", 2),
        )
        reports.append(report)
        failed_phase = failed_repo_phase(report)
        if failed_phase:
            quarantined_outputs = quarantine_aggregate_outputs(
                output_dir,
                repo=repo,
                phase=failed_phase,
            )
            failure_marker.write_text(
                json.dumps(
                    {
                        "schema": "repo-review-run-failure/v1",
                        "failed_at": datetime.now(UTC).isoformat(),
                        "repo": repo,
                        "phase": failed_phase,
                        "quarantined_aggregate_outputs": quarantined_outputs,
                        "report": report,
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            print(
                f"[coordinator] {repo}: {failed_phase} exhausted repair budget; "
                f"aborting before aggregate outputs (failure: {failure_marker})",
                file=sys.stderr,
            )
            return 1

    # The evaluator renders every active registry entry even when a focused
    # coordinator invocation selected a subset. Audit that same publication
    # scope; a focused run may be diagnostic, but it must never publish a
    # packet that silently contains stale evidence for another active repo.
    aggregate_repo_configs = [repo for repo in repos if repo.status == "active"]

    # The per-repo runners attest findings to their current source commit, but
    # another sync can advance a repository after its turn and before the
    # fleet packet is rendered. Validate every selected repository now, before
    # any evaluator output can be treated as current.
    pre_evaluator_provenance = validate_fleet_provenance(
        output_dir=output_dir,
        repo_configs=aggregate_repo_configs,
        agents=list(args.agents),
        workspace_root=workspace_root,
    )
    if not pre_evaluator_provenance["ok"]:
        fail_for_fleet_provenance(
            output_dir=output_dir,
            phase="fleet-provenance-pre-evaluator",
            audit=pre_evaluator_provenance,
        )
        print(
            "[coordinator] fleet provenance FAILED before aggregate evaluation; "
            "publishable outputs quarantined",
            file=sys.stderr,
        )
        return 1

    # 3. Scorecard scan: surface low-scoring OpenSSF checks for human approval.
    #     Same non-fatal pattern as backlog-scan -- failures are logged but don't
    #     abort the cycle. Output is consumed by the final evaluator and notify.
    scorecard_path = output_dir / "scorecard-scan.json"
    scorecard_config = workflows_steward_root / "config" / "source_of_truth_docs.yml"
    if scorecard_config.is_file():
        scorecard_cmd = [
            sys.executable,
            str(workflows_steward_root / "scripts" / "repo_review_scorecard.py"),
            "--registry",
            str(registry_path),
            "--docs-config",
            str(scorecard_config),
            "--out",
            str(scorecard_path),
        ]
        scorecard_result = run_subprocess(
            scorecard_cmd,
            cwd=workflows_steward_root,
            log_path=log_dir / "scorecard-scan.log",
            name="scorecard-scan",
            timeout=300,
        )
        if not scorecard_result.succeeded:
            print(
                f"[coordinator] scorecard-scan FAILED (non-fatal): {scorecard_result.notes}",
                file=sys.stderr,
            )
    else:
        print(
            f"[coordinator] scorecard-scan: skipping -- config not found at {scorecard_config}",
            file=sys.stderr,
        )

    # 4. Final evaluator pass: refreshes human-decision-packet.md AND is the SOLE
    #    producer of approved-issue-queue.json (evaluator.write_approved_issue_queue).
    print("[coordinator] running final evaluator pass to refresh packet")
    final_cmd = [
        sys.executable,
        str(workflows_steward_root / "scripts" / "repo_review_evaluator.py"),
        "--registry",
        str(registry_path),
        "--output-dir",
        str(output_dir),
        "--skip-gitnexus-preflight",  # maps already refreshed by round-1
    ]
    final_result = run_subprocess(
        final_cmd,
        cwd=workflows_steward_root,
        log_path=log_dir / "final-evaluator.log",
        name="final-evaluator",
        timeout=600,
    )
    if not final_result.succeeded:
        quarantined_outputs = quarantine_aggregate_outputs(
            output_dir,
            repo="cycle",
            phase="final-evaluator",
        )
        failure_marker.write_text(
            json.dumps(
                {
                    "schema": "repo-review-run-failure/v1",
                    "failed_at": datetime.now(UTC).isoformat(),
                    "repo": "cycle",
                    "phase": "final-evaluator",
                    "quarantined_aggregate_outputs": quarantined_outputs,
                    "report": {
                        "succeeded": final_result.succeeded,
                        "duration_seconds": final_result.duration_seconds,
                        "notes": final_result.notes,
                    },
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(
            f"[coordinator] final evaluator FAILED; aborting before post-processing "
            f"(failure: {failure_marker})",
            file=sys.stderr,
        )
        return 1

    # Close the publication interval: final evaluation performs substantial
    # filesystem and remote inspection, so re-attest every selected source
    # immediately afterwards before any post-processing or notification.
    post_evaluator_provenance = validate_fleet_provenance(
        output_dir=output_dir,
        repo_configs=aggregate_repo_configs,
        agents=list(args.agents),
        workspace_root=workspace_root,
    )
    if not post_evaluator_provenance["ok"]:
        fail_for_fleet_provenance(
            output_dir=output_dir,
            phase="fleet-provenance-post-evaluator",
            audit=post_evaluator_provenance,
        )
        print(
            "[coordinator] fleet provenance FAILED after final evaluation; "
            "publishable outputs quarantined",
            file=sys.stderr,
        )
        return 1

    # 5. Backlog scan: surface enhancement/feature issues that fell between
    #    the opener (selects by priority:* label) and the design-vs-impl review
    #    (selects by traced gap). Without this safety net, manually-created
    #    enhancement issues with no priority label sit invisible indefinitely
    #    (the Inv-Man-Intake #25/#26/#27 case from 2026-05-07).
    backlog_scan_path = output_dir / "backlog-scan.json"
    backlog_cmd = [
        sys.executable,
        str(workflows_steward_root / "scripts" / "repo_review_backlog_scan.py"),
        "--registry",
        str(registry_path),
        "--out",
        str(backlog_scan_path),
        # --apply means the cron actually adds the priority labels (default
        # priority:normal, or priority:low if the issue was created >90 days
        # ago with no milestone). Umbrellas/epics/blocked items are NOT
        # auto-labeled — they get surfaced for human decision instead.
        "--apply",
    ]
    backlog_result = run_subprocess(
        backlog_cmd,
        cwd=workflows_steward_root,
        log_path=log_dir / "backlog-scan.log",
        name="backlog-scan",
        timeout=300,  # 9 repos x roughly 30s of GitHub API time
    )
    if not backlog_result.succeeded:
        print(
            f"[coordinator] backlog-scan FAILED (non-fatal): {backlog_result.notes}",
            file=sys.stderr,
        )

    # 5b. Docs-drift scan: classify load-bearing claims in source-of-truth
    #     operational docs (README/AGENTS/CLAUDE/docs/ops/...) for drift vs
    #     current implementation. The scanner is sequential per document, so
    #     its outer timeout must cover the configured workload. Its output is
    #     required publication evidence: incomplete/error-bearing results fail
    #     closed and prevent the notifier from presenting a stale success.
    docs_drift_path = output_dir / "docs-drift-scan.json"
    docs_drift_attempt_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    docs_drift_attempt_path = (
        output_dir / f".docs-drift-scan.{docs_drift_attempt_id}.in-progress.json"
    )
    docs_drift_config = workflows_steward_root / "config" / "source_of_truth_docs.yml"
    if docs_drift_config.is_file():
        expected_doc_count = configured_docs_drift_doc_count(
            docs_drift_config,
            target_repos,
        )
        docs_drift_per_doc, docs_drift_minimum, docs_drift_buffer = (
            configured_docs_drift_timeout_values()
        )
        docs_drift_cmd = [
            sys.executable,
            str(workflows_steward_root / "scripts" / "repo_review_docs_drift_scan.py"),
            "--registry",
            str(registry_path),
            "--docs-config",
            str(docs_drift_config),
            "--out",
            str(docs_drift_attempt_path),
            "--workspace-root",
            str(workspace_root),
            "--timeout",
            str(docs_drift_per_doc),
            "--repos",
            *target_repos,
        ]
        configured_timeout = getattr(args, "docs_drift_timeout", None)
        docs_drift_timeout = (
            configured_timeout
            if configured_timeout is not None
            else docs_drift_subprocess_timeout(
                docs_drift_config,
                target_repos,
                per_doc_timeout=docs_drift_per_doc,
                minimum=docs_drift_minimum,
                buffer=docs_drift_buffer,
            )
        )
        docs_drift_result = run_subprocess(
            docs_drift_cmd,
            cwd=workflows_steward_root,
            log_path=log_dir / "docs-drift-scan.log",
            name="docs-drift-scan",
            timeout=docs_drift_timeout,
        )
        output_valid, output_notes = validate_docs_drift_output(
            docs_drift_attempt_path,
            expected_doc_count=expected_doc_count,
        )
        docs_drift_failed = not docs_drift_result.succeeded or not output_valid
        failure_notes = docs_drift_result.notes if not docs_drift_result.succeeded else output_notes
    else:
        expected_doc_count = 0
        docs_drift_timeout = 0
        docs_drift_failed = True
        failure_notes = f"required config not found at {docs_drift_config}"
        docs_drift_result = StepResult(
            name="docs-drift-scan",
            succeeded=False,
            duration_seconds=0.0,
            notes=failure_notes,
        )

    if docs_drift_failed:
        quarantined_outputs = quarantine_aggregate_outputs(
            output_dir,
            repo="cycle",
            phase="docs-drift-scan",
            extra_paths=(docs_drift_attempt_path,),
        )
        failure_marker.write_text(
            json.dumps(
                {
                    "schema": "repo-review-run-failure/v1",
                    "failed_at": datetime.now(UTC).isoformat(),
                    "repo": "cycle",
                    "phase": "docs-drift-scan",
                    "quarantined_aggregate_outputs": quarantined_outputs,
                    "report": {
                        "succeeded": docs_drift_result.succeeded,
                        "duration_seconds": docs_drift_result.duration_seconds,
                        "notes": failure_notes,
                        "expected_doc_count": expected_doc_count,
                        "outer_timeout_seconds": docs_drift_timeout,
                    },
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(
            f"[coordinator] docs-drift-scan FAILED: {failure_notes}; aborting before "
            f"notify (failure: {failure_marker})",
            file=sys.stderr,
        )
        return 1

    docs_drift_attempt_path.replace(docs_drift_path)
    print(f"[coordinator] docs-drift-scan: ok -- {output_notes}")

    # Backlog and docs-drift work can take several minutes after final
    # evaluation. Recheck the entire eventual publication scope immediately
    # before the notifier writes the persistent Desktop action surface.
    pre_notify_provenance = validate_fleet_provenance(
        output_dir=output_dir,
        repo_configs=aggregate_repo_configs,
        agents=list(args.agents),
        workspace_root=workspace_root,
    )
    if not pre_notify_provenance["ok"]:
        fail_for_fleet_provenance(
            output_dir=output_dir,
            phase="fleet-provenance-pre-notify",
            audit=pre_notify_provenance,
        )
        print(
            "[coordinator] fleet provenance FAILED before notify; publishable outputs quarantined",
            file=sys.stderr,
        )
        return 1

    # 5.5 Publish the monthly improvements report if due.
    num_improvements = (
        write_improvements(improvements_path, target_repos, run_date) if extend_due else 0
    )
    improvements_md_path = active_improvements_markdown(improvements_path, run_date)
    if num_improvements > 0:
        print(f"[coordinator] published {num_improvements} improvement(s) to {improvements_path}")

    # 6. Surface the cycle outcome to the human reviewer (macOS notification +
    #    persistent desktop file). The cron does NOT auto-upload; humans must
    #    review the packet and run upload_repo_review_issues.py --apply. The
    #    desktop file includes both the upload queue AND the backlog scan so
    #    the human has one place to act each week.
    notify_cmd = [
        sys.executable,
        str(workflows_steward_root / "scripts" / "repo_review_notify.py"),
        "--output-dir",
        str(output_dir),
        "--queue",
        str(output_dir / "approved-issue-queue.json"),
        "--backlog-scan",
        str(backlog_scan_path),
        "--docs-drift-scan",
        str(docs_drift_path),
        "--scorecard-scan",
        str(scorecard_path),
        "--workflows-steward-root",
        str(workflows_steward_root),
    ]
    if not args.repos:
        notify_cmd.extend(["--user-review-report", str(user_review_report_path)])
    if improvements_md_path is not None:
        notify_cmd.extend(["--improvements", str(improvements_md_path)])
    notify_result = run_subprocess(
        notify_cmd,
        cwd=workflows_steward_root,
        log_path=log_dir / "notify.log",
        name="notify",
        timeout=60,
    )
    if not notify_result.succeeded:
        print(
            f"[coordinator] notify FAILED (non-fatal): {notify_result.notes}",
            file=sys.stderr,
        )

    # 6. Summary report on stderr (cron will capture).
    print("[coordinator] summary:")
    for report in reports:
        repo = report["repo"]
        if report.get("skip_gate_fired"):
            print(f"  - {repo}: SKIP gate fired ({report['skip_reason']})")
            continue
        r1 = report.get("round1") or {}
        r2 = report.get("round2") or {}
        body_writer = report.get("body_writer") or {}
        r1_label = "ok" if r1.get("succeeded") else "FAIL"
        r2_label = "ok" if r2.get("succeeded") else ("FAIL" if r2 else "n/a")
        body_writer_label = (
            "ok" if body_writer.get("succeeded") else ("FAIL" if body_writer else "n/a")
        )
        print(
            f"  - {repo}: round1={r1_label} round2={r2_label} "
            f"body-writer={body_writer_label} "
            f"(r1 {int(r1.get('duration_seconds') or 0)}s, "
            f"r2 {int((r2 or {}).get('duration_seconds') or 0)}s)"
        )
    print(f"[coordinator] final evaluator: {'ok' if final_result.succeeded else 'FAIL'}")
    return (
        0
        if all(
            (r.get("round1") or {}).get("succeeded")
            and (
                r.get("skip_gate_fired")
                or (
                    (r.get("round2") or {}).get("succeeded")
                    and (r.get("body_writer") or {}).get("succeeded")
                )
            )
            for r in reports
        )
        and final_result.succeeded
        else 1
    )


PRODUCT_USER_SESSIONS_TIMEOUT_SECONDS = 90 * 60
PRODUCT_USER_SESSIONS_TERM_GRACE_SECONDS = 30


def _terminate_subprocess_group(
    proc: subprocess.Popen[bytes],
    *,
    term_grace_seconds: int,
) -> bool:
    """Send SIGTERM to the child's process group, then SIGKILL if needed.

    Returns ``True`` when SIGKILL was required after the grace period.
    """
    if proc.poll() is not None:
        return False
    try:
        pgid = os.getpgid(proc.pid)
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        with suppress(ProcessLookupError, OSError):
            proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=term_grace_seconds)
        return False
    except subprocess.TimeoutExpired:
        with suppress(ProcessLookupError, OSError):
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except ProcessLookupError:
        with suppress(ProcessLookupError, OSError):
            proc.kill()
    with suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=5)
    return True


def run_product_user_sessions(args: argparse.Namespace) -> StepResult | None:
    """Run due product user sessions as one bounded subprocess after ``run()`` returns."""
    if args.repos:
        print(
            "[coordinator] product-user-sessions: skipped (--repos subset specified)",
            file=sys.stderr,
        )
        return None
    output_dir = Path(args.output_dir).resolve()
    registry_path = Path(args.registry).resolve()
    workflows_steward_root = registry_path.parent.parent
    script_path = workflows_steward_root / "scripts" / "product_user_session.py"
    if not script_path.is_file():
        script_path = Path(__file__).resolve().parent / "product_user_session.py"
    cmd = [
        sys.executable,
        str(script_path),
        "run",
        "--output-dir",
        str(output_dir),
    ]
    config_path = workflows_steward_root / "config" / "product_user_sessions.json"
    if config_path.is_file():
        cmd.extend(["--config", str(config_path)])
    if registry_path.is_file():
        cmd.extend(["--registry", str(registry_path)])
    agents = getattr(args, "agents", None) or []
    if len(agents) == 2:
        cmd.extend(["--agents", ",".join(agents)])
    log_path = output_dir / "logs" / "coordinator" / "product-user-sessions.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    cwd = workflows_steward_root if workflows_steward_root.is_dir() else Path.cwd()
    started = datetime.now(UTC)
    timed_out = False
    killed = False
    with log_path.open("w", encoding="utf-8") as fh:
        popen_kwargs: dict[str, Any] = {
            "cwd": cwd,
            "stdout": fh,
            "stderr": subprocess.STDOUT,
        }
        if os.name == "posix":
            popen_kwargs["start_new_session"] = True
        proc = subprocess.Popen(cmd, **popen_kwargs)
        try:
            proc.wait(timeout=PRODUCT_USER_SESSIONS_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            timed_out = True
            killed = _terminate_subprocess_group(
                proc,
                term_grace_seconds=PRODUCT_USER_SESSIONS_TERM_GRACE_SECONDS,
            )
    duration = (datetime.now(UTC) - started).total_seconds()
    if timed_out:
        suffix = " (SIGKILL after grace period)" if killed else " (terminated via SIGTERM)"
        result = StepResult(
            name="product-user-sessions",
            succeeded=False,
            duration_seconds=duration,
            notes=(
                f"timed out after {PRODUCT_USER_SESSIONS_TIMEOUT_SECONDS}s{suffix}; "
                f"log: {log_path}"
            ),
        )
    elif proc.returncode != 0:
        result = StepResult(
            name="product-user-sessions",
            succeeded=False,
            duration_seconds=duration,
            notes=f"exit {proc.returncode}; log: {log_path}",
        )
    else:
        result = StepResult(
            name="product-user-sessions",
            succeeded=True,
            duration_seconds=duration,
            notes=f"log: {log_path}",
        )
    if not result.succeeded:
        print(
            f"[coordinator] product-user-sessions FAILED (non-fatal): {result.notes}",
            file=sys.stderr,
        )
    else:
        print(f"[coordinator] product-user-sessions: ok ({result.notes})")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        required=True,
        help="output dir, e.g. docs/reports/repo-review",
    )
    parser.add_argument(
        "--registry",
        default="config/repo_review_registry.json",
        help="path to repo_review_registry.json",
    )
    parser.add_argument(
        "--repos",
        nargs="*",
        default=[],
        help="optional explicit repo subset (default: all active in registry)",
    )
    parser.add_argument(
        "--agents",
        nargs="+",
        default=["codex", "claude"],
        help="agent identifiers to use (default: codex claude)",
    )
    parser.add_argument(
        "--skip-preflight",
        action="store_true",
        help="skip the initial evaluator preflight (use existing inputs)",
    )
    parser.add_argument(
        "--skip-gitnexus-preflight",
        action="store_true",
        help="skip the GitNexus preflight inside the evaluator (round-1 still refreshes)",
    )
    parser.add_argument(
        "--round1-timeout",
        type=int,
        default=90 * 60,
        help="hard timeout per round-1 agent in seconds (default: 5400)",
    )
    parser.add_argument(
        "--round2-timeout",
        type=int,
        default=45 * 60,
        help="hard timeout per round-2 agent-turn in seconds (default: 2700)",
    )
    parser.add_argument(
        "--max-turns",
        type=int,
        default=3,
        help="maximum negotiation turns per round-2 run (default: 3)",
    )
    parser.add_argument(
        "--repair-attempts",
        type=nonnegative_int,
        default=configured_repair_attempts(),
        help="repo-scoped repair-and-retry attempts per failed phase (default: config)",
    )
    parser.add_argument(
        "--docs-drift-timeout",
        type=int,
        default=None,
        help=(
            "docs-drift scan outer timeout in seconds (default: selected configured "
            "document count x the TOML per-doc budget, plus its buffer and minimum)"
        ),
    )
    parser.add_argument(
        "--disable-skip-gate",
        action="store_true",
        help="run round-2 even when round-1 fingerprint matches prior cycle",
    )
    parser.add_argument(
        "--skip-auto-archive",
        action="store_true",
        help="do not move the prior cycle's round1/round2/queue into archive/<date>/ "
        "before starting (useful for re-running a cycle in place)",
    )
    args = parser.parse_args()
    rc = run(args)
    run_product_user_sessions(args)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
