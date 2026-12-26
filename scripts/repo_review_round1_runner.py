"""Round-1 fan-out runner for the weekly repo-review system.

Per repo, this runner:

1. Refreshes the GitNexus map BEFORE spawning agents (iter-2 lesson #1: avoid
   FTS lock contention while agents are querying).
2. Spawns Codex + Claude in parallel via ThreadPoolExecutor — different API
   backends, no shared rate limit.
3. Each agent gets a hard timeout (default 90 min). On timeout, the runner
   marks the agent's attempt failed and retries up to `--retries` times.
4. After both agents land, validates each findings.json against the round-1
   schema. Validation failure triggers retry.
5. Updates the per-repo state file (`<output_dir>/round2/<repo_safe>/state.json`)
   to `round1-complete` (both validated), `round1-failed` (any agent failed
   past retries), or leaves at `round1-running` if interrupted mid-flight.

The runner re-uses the agent-invocation primitives (`invoke_codex`,
`invoke_claude`) from `repo_review_round2_runner.py` so behavior stays
consistent across rounds.

Usage:

    python scripts/repo_review_round1_runner.py \\
        --repo stranske/Manager-Database \\
        --output-dir docs/reports/repo-review \\
        --registry config/repo_review_registry.json

CLI flags mirror the round-2 runner where applicable.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

# Re-use agent invocation + state primitives from sibling scripts.
try:
    from scripts.repo_review_evaluator import (
        collect_gitnexus_map,
        load_registry,
        run_gitnexus_analyze,
    )
    from scripts.repo_review_round1_schema import validate_candidate, validate_findings
    from scripts.repo_review_round2_runner import (
        invoke_agent,
    )
    from scripts.repo_review_round2_schema import validate_extend_candidate
    from scripts.repo_review_state import (
        begin_attempt,
        finish_attempt,
        load_state,
        record_round1_finding,
        save_state,
        transition,
    )
except ModuleNotFoundError:  # pragma: no cover - direct script execution
    from repo_review_evaluator import (  # type: ignore[no-redef]
        collect_gitnexus_map,
        load_registry,
        run_gitnexus_analyze,
    )
    from repo_review_round1_schema import (  # type: ignore[no-redef]
        validate_candidate,
        validate_findings,
    )
    from repo_review_round2_runner import (  # type: ignore[no-redef]
        invoke_agent,
    )
    from repo_review_round2_schema import validate_extend_candidate  # type: ignore[no-redef]
    from repo_review_state import (  # type: ignore[no-redef]
        begin_attempt,
        finish_attempt,
        load_state,
        record_round1_finding,
        save_state,
        transition,
    )


PRODUCTION_AGENTS: tuple[str, ...] = ("codex", "claude")
DEFAULT_TURN_TIMEOUT_SECONDS = 90 * 60  # 90 min hard ceiling per agent


@dataclass
class AgentResult:
    agent: str
    findings_path: Path
    log_path: Path
    succeeded: bool
    error: str = ""
    spawned: bool = False


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------


def round1_findings_path(output_dir: Path, agent: str, repo: str) -> Path:
    safe = repo.replace("/", "__")
    return output_dir / "round1" / agent / safe / "findings.json"


def findings_provenance_path(findings_path: Path) -> Path:
    return findings_path.with_name("findings.provenance.json")


def validate_findings_provenance(
    findings_path: Path, *, repo: str, agent: str, source_commit: str, extend: bool = False
) -> list[str]:
    path = findings_provenance_path(findings_path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"cannot validate findings provenance: {exc}"]
    if not isinstance(data, dict):
        return ["findings provenance must be an object"]
    errors: list[str] = []
    if data.get("extend", False) is not extend:
        errors.append("provenance extend mode does not match this run")
    for key, expected in (
        ("schema", "repo-review-round1-provenance/v1"),
        ("repo", repo),
        ("agent", agent),
        ("source_commit", source_commit),
    ):
        if data.get(key) != expected:
            errors.append(f"provenance {key}={data.get(key)!r}, expected {expected!r}")
    return errors


def write_findings_provenance(
    findings_path: Path, *, repo: str, agent: str, source_commit: str, extend: bool = False
) -> None:
    path = findings_provenance_path(findings_path)
    path.write_text(
        json.dumps(
            {
                "schema": "repo-review-round1-provenance/v1",
                "repo": repo,
                "agent": agent,
                "source_commit": source_commit,
                **({"extend": True} if extend else {}),
                "recorded_at": datetime.now(UTC).isoformat(),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def preserve_stale_findings(findings_path: Path) -> None:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    for path in (findings_path, findings_provenance_path(findings_path)):
        if path.is_file():
            path.replace(path.with_name(f"{path.stem}.stale-{timestamp}{path.suffix}"))


def review_inputs_path(output_dir: Path, repo: str) -> Path:
    safe = repo.replace("/", "__")
    return output_dir / "repos" / safe / "review-inputs.md"


def round1_prompt_template_path() -> Path:
    """Locate the canonical round-1 prompt template.

    Resolution order: ``REPO_REVIEW_PROMPT_DIR`` env var, then a couple of
    plausible repo-relative defaults. Returning a missing path is acceptable;
    the caller will surface a clear error.
    """
    import os

    env_dir = os.environ.get("REPO_REVIEW_PROMPT_DIR")
    candidates = []
    if env_dir:
        candidates.append(Path(env_dir) / "REPO_REVIEW_ROUND1_PROMPT.md")
    here = Path(__file__).resolve().parent.parent  # scripts/.. → repo root
    candidates.extend(
        [
            here / "docs" / "ops" / "REPO_REVIEW_ROUND1_PROMPT.md",
            Path.cwd() / "docs" / "ops" / "REPO_REVIEW_ROUND1_PROMPT.md",
        ]
    )
    for path in candidates:
        if path.is_file():
            return path
    return candidates[0]


# ---------------------------------------------------------------------------
# GitNexus refresh (pre-fan-out)
# ---------------------------------------------------------------------------


def sync_repo_to_origin(
    repo_path: Path,
    *,
    timeout: int = 120,
    preserve_checkout: bool = False,
) -> tuple[bool, str]:
    """Sync the local working tree to the exact fetched default-branch commit.

    Per the iter-9 lesson: round-1 reviewers MUST run against current main, not
    a stale local checkout. A stale checkout silently produces false negatives
    (cited files no longer exist locally → INSUFFICIENT_EVIDENCE) and false
    positives (gaps that have already shipped in unpulled PRs get re-raised).

    Procedure: stash any dirty changes (preserved as a stash entry), fetch
    the fetched origin default branch, and detach at that exact commit when the current checkout
    does not already point there. ``preserve_checkout`` is reserved for the
    executing Workflows steward, whose documented source remains ``origin/main``:
    replacing the files beneath the live runner would make later phases load a
    different implementation. Detaching avoids
    two recurring local-only failures: ``main`` may be owned by a sibling
    worktree, and a damaged ``ORIG_HEAD`` can make ``git pull`` fail even after
    a successful fetch.
    Returns (ok, summary). Dirty tracked and untracked files, including local
    ``workloop-state.md`` lane scratch, are retained in a named stash before a
    checkout can change the working tree.
    """
    import subprocess

    def _git(args: list[str], check: bool = False) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", "-C", str(repo_path), *args],
            check=check,
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    notes: list[str] = []
    try:
        # 1. Fetch all refs from origin so origin/main is fresh.
        result = _git(["fetch", "origin", "--quiet"])
        if result.returncode != 0:
            return False, f"git fetch failed: {result.stderr.strip()[:200]}"

        # 2. The executing Workflows steward deliberately remains pinned to
        # origin/main. Other repositories follow the advertised remote default
        # branch, refreshing the cached origin/HEAD alias after fetch so a
        # default-branch rename cannot leave review provenance on an old branch.
        if preserve_checkout:
            target = "origin/main"
        else:
            set_head = _git(["remote", "set-head", "origin", "--auto"])
            if set_head.returncode != 0:
                diagnostic = (set_head.stderr or set_head.stdout).strip()[:200]
                return False, (
                    "git remote set-head origin --auto failed: " f"{diagnostic or 'unknown error'}"
                )

            default_ref = _git(["symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"])
            target = default_ref.stdout.strip()
            if default_ref.returncode != 0 or not target.startswith("origin/"):
                diagnostic = (default_ref.stderr or default_ref.stdout).strip()[:200]
                return False, (
                    "could not resolve refreshed origin/HEAD: "
                    f"{diagnostic or 'invalid symbolic ref'}"
                )
        default_branch = target.removeprefix("origin/")
        check = _git(["rev-parse", "--verify", target])
        if check.returncode != 0:
            return False, f"fetched default branch {target} does not exist"

        current = _git(["rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()
        current_head = _git(["rev-parse", "HEAD"]).stdout.strip()
        origin_head = check.stdout.strip()
        # The live coordinator may keep executing only when it already uses the
        # exact fetched source. A stale self-review would attest findings to a
        # different commit, so it must fail for an operator to restart from a
        # clean detached checkout.
        if preserve_checkout and current_head != origin_head:
            return False, (
                "executing steward HEAD "
                f"({current_head[:12]}) does not match fetched default branch "
                f"{target} ({origin_head[:12]}); restart from an exact-head checkout"
            )

        # 3. Preserve ignored workloop state with a bounded pathspec before a
        # checkout could overwrite it. Do not use a repository-wide `-a`: that
        # would also stash large ignored GitNexus maps and generated reports.
        workloop_state = repo_path / "workloop-state.md"
        if workloop_state.is_file():
            workloop_stash = _git(
                [
                    "stash",
                    "push",
                    "-a",
                    "-m",
                    "round1-runner sync: protect workloop state",
                    "--",
                    "workloop-state.md",
                ]
            )
            if workloop_stash.returncode != 0:
                diagnostic = (workloop_stash.stderr or workloop_stash.stdout).strip()[:200]
                return (
                    False,
                    f"git stash failed preserving workloop state: {diagnostic or 'unknown error'}",
                )
            notes.append("stashed workloop-state.md")

        # Stash remaining tracked and untracked user work so checkout is safe.
        # `-u` intentionally excludes unrelated ignored caches and reports.
        dirty = _git(["status", "--short", "--untracked-files=all"])
        if dirty.returncode != 0:
            diagnostic = (dirty.stderr or dirty.stdout).strip()[:200]
            return (
                False,
                f"git status failed while checking dirty tree: {diagnostic or 'unknown error'}",
            )
        if dirty.stdout.strip():
            stash = _git(
                [
                    "stash",
                    "push",
                    "-m",
                    "round1-runner sync: stash before sync to origin head",
                    "-u",
                ]
            )
            if stash.returncode != 0:
                diagnostic = (stash.stderr or stash.stdout).strip()[:200]
                return False, f"git stash failed: {diagnostic or 'unknown error'}"
            notes.append("stashed dirty changes")

        if preserve_checkout:
            notes.append(
                "preserved executing steward checkout "
                f"at {current_head[:12]} ({target} {origin_head[:12]})"
            )
            return True, "; ".join(notes)

        # 4. Review the exact fetched commit without acquiring or advancing a
        #    local branch. If the checkout is already on main at that commit,
        #    leave it alone; otherwise detach at origin/main.
        if current != default_branch or current_head != origin_head:
            checkout = _git(["checkout", "--detach", target])
            if checkout.returncode != 0:
                return False, (
                    f"checkout --detach {target} failed: {checkout.stderr.strip()[:200]}"
                )
            notes.append(f"detached at {target} (was {current or 'unknown'})")

        head = _git(["rev-parse", "--short", "HEAD"]).stdout.strip()
        location = target if current != default_branch or current_head != origin_head else current
        notes.append(f"HEAD now {head} on {location}")
        return True, "; ".join(notes)
    except subprocess.TimeoutExpired:
        return False, f"sync timed out after {timeout}s"


def refresh_map_blocking(
    repo_path: Path,
    *,
    gitnexus_bin: str,
    timeout: int = 1200,
    repair_root: Path | None = None,
) -> tuple[bool, str]:
    """Refresh the GitNexus map for `repo_path` BEFORE spawning agents.

    Per the iter-2 lesson, the refresh must complete before agents start
    querying — otherwise FTS/embedding rebuild contends with their reads.
    Always passes `--force --embeddings`: forces rebuild on commit-current
    maps when embeddings are absent (otherwise analyze short-circuits).
    """
    cache_dir = repo_path / ".gitnexus"
    repair_root = repair_root or repo_path.parent / ".repo-review-repairs"
    repair_notes: list[str] = []

    def find_conflict_artifacts() -> list[Path]:
        return sorted(
            path
            for path in cache_dir.glob("**/*")
            if path.is_file() and "conflicted copy" in path.name.casefold()
        )

    def quarantine_cache(reason: str) -> Path | None:
        if not cache_dir.exists():
            return None
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
        destination = repair_root / repo_path.name / timestamp / ".gitnexus"
        destination.parent.mkdir(parents=True, exist_ok=False)
        shutil.move(str(cache_dir), str(destination))
        repair_notes.append(f"quarantined GitNexus cache ({reason}) at {destination}")
        return destination

    def quarantine_conflict_artifacts(paths: list[Path], reason: str) -> Path | None:
        if not paths:
            return None
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
        destination = repair_root / repo_path.name / timestamp / "conflicted-artifacts"
        for path in paths:
            relative = path.relative_to(cache_dir)
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), str(target))
        repair_notes.append(
            f"quarantined {len(paths)} GitNexus conflicted-copy artifact(s) "
            f"({reason}) at {destination}"
        )
        return destination

    conflict_artifacts = find_conflict_artifacts()
    if conflict_artifacts:
        try:
            quarantine_cache(
                "Dropbox-conflicted derived WAL artifact: "
                + ", ".join(path.name for path in conflict_artifacts[:3])
            )
        except OSError as exc:
            return False, f"GitNexus cache quarantine failed: {exc}"

    ok, output = run_gitnexus_analyze(
        repo_path, gitnexus_bin, with_embeddings=True, force=True, timeout=timeout
    )
    if not ok and "corruption detected" in output.casefold():
        try:
            quarantine_cache("analyzer reported database corruption")
        except OSError as exc:
            return False, f"GitNexus cache quarantine failed: {exc}"
        ok, output = run_gitnexus_analyze(
            repo_path,
            gitnexus_bin,
            with_embeddings=True,
            force=True,
            timeout=timeout,
        )

    if not ok:
        return False, "; ".join([*repair_notes, output])

    # Dropbox can recreate conflicted WAL copies while the analyzer is writing.
    # They are not inputs to the completed primary database, so retain the
    # verified cache and quarantine only those late artifacts before consumers
    # query it.
    try:
        quarantine_conflict_artifacts(find_conflict_artifacts(), "created during analyzer rebuild")
    except OSError as exc:
        return False, f"GitNexus artifact quarantine failed: {exc}"

    meta_path = cache_dir / "meta.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if not isinstance(meta, dict) or not isinstance(meta.get("stats"), dict):
            raise ValueError("meta.json and meta.stats must be objects")
        indexed_commit = str(meta.get("lastCommit") or "")
        embeddings = int(meta["stats"].get("embeddings") or 0)
    except (OSError, json.JSONDecodeError, TypeError, ValueError, AttributeError) as exc:
        return False, "; ".join([*repair_notes, f"rebuilt GitNexus meta.json is invalid: {exc}"])

    import subprocess

    try:
        head_result = subprocess.run(
            ["git", "-C", str(repo_path), "rev-parse", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
            timeout=min(timeout, 120),
        )
    except subprocess.TimeoutExpired:
        return False, "; ".join([*repair_notes, "GitNexus rebuild HEAD verification timed out"])
    head_commit = head_result.stdout.strip()
    if head_result.returncode != 0 or not head_commit or indexed_commit != head_commit:
        return False, "; ".join(
            [
                *repair_notes,
                "GitNexus rebuild did not index the current HEAD "
                f"(indexed={indexed_commit or 'missing'}, head={head_commit or 'unknown'})",
            ]
        )
    if embeddings <= 0:
        return True, "; ".join(
            [*repair_notes, output or "GitNexus structural map verified; embeddings unavailable"]
        )

    return True, "; ".join([*repair_notes, output or "GitNexus map verified clean"])


# ---------------------------------------------------------------------------
# Prompt assembly
# ---------------------------------------------------------------------------


def build_agent_prompt(
    *,
    agent: str,
    repo: str,
    repo_path: Path,
    review_inputs: Path,
    findings_out: Path,
    template_path: Path,
    workflows_steward_root: Path,
    extend: bool = False,
) -> str:
    """Render the round-1 prompt by appending the per-run variables.

    The canonical procedure lives in the template. We prepend a small
    variable-binding header so the spawned agent sees its repo, paths, and
    agent identity unambiguously.
    """
    if template_path.is_file():
        template = template_path.read_text(encoding="utf-8")
    else:
        template = (
            "<!-- prompt template missing at "
            f"{template_path} — proceed using the protocol your training has -->"
        )
    header = (
        f"You are running round 1 of the weekly design-vs-implementation review for "
        f"**{repo}**.\n\n"
        f"Variables for this run:\n\n"
        f"- `<REPO>` = `{repo}`\n"
        f"- `<REVIEWED_REPO_PATH>` = `{repo_path.resolve()}`\n"
        f"- `<REVIEW_INPUTS_PATH>` = `{review_inputs}`\n"
        f"- `<FINDINGS_OUT_PATH>` = `{findings_out}`\n"
        f"- Your agent identifier: `{agent}` (use exactly this in the JSON `agent` field).\n\n"
        f"- `<TOOLING_ROOT>` = `{workflows_steward_root.resolve()}`\n"
        f"- Round-1 schema: `{(workflows_steward_root / 'docs/ops/REPO_REVIEW_ROUND1_SCHEMA.md').resolve()}`\n\n"
        "The runner starts at the workspace root. Inspect only `<REVIEWED_REPO_PATH>` "
        "for every citation; use `git -C <REVIEWED_REPO_PATH>` for git commands and do not "
        "substitute the tooling checkout. Read your canonical "
        "procedure (the rest of this prompt) carefully. "
        "Apply defensive-write semantics: produce a substantive draft "
        "findings.json early and refine in place; do not leave the write for "
        "the end. The runner enforces a hard timeout; defensive writes ensure "
        "partial output survives if the timeout fires.\n\n"
        "When done, return a SHORT (under 200 words) report: candidate count, "
        "deeper_review_needed (yes/no), one-sentence honest confidence summary, "
        "and the path written to.\n\n"
        "---\n\n"
    )
    if extend:
        header += (
            "**Monthly product proposal**: in addition to the usual findings, set "
            '`extend_proposal` to null or one candidate object with `"scope": "extend"`. '
            "Finish a capability the product code almost implements and size it for at most "
            "two weeks. Bug fixes, tests and documentation are ineligible as proposals. "
            "Keep this object outside `candidates` and keep the weekly summaries and "
            "no-new-work justification focused on repairs. Include the ordinary candidate "
            "fields, at least four concrete tasks and three verifiable acceptance criteria. "
            "Add `product_contract` (`docs/PRODUCT_CONTRACT.md:line`), `closest_code` "
            "(`file:line`), `searches` (commands and results showing the capability is "
            "missing), `live_check` (one real `input` and `expected_output`), and "
            "`strongest_objection` (the strongest reason to skip it). Return null if "
            "the repository is tooling or the evidence does not support a proposal.\n\n"
        )
    return header + template


# ---------------------------------------------------------------------------
# Per-agent invocation with retries
# ---------------------------------------------------------------------------


def invoke_round1_agent(
    *,
    agent: str,
    repo: str,
    repo_path: Path,
    output_dir: Path,
    workspace_root: Path,
    template_path: Path,
    log_dir: Path,
    timeout: int,
    retries: int,
    workflows_steward_root: Path,
    source_commit: str,
    extend: bool = False,
) -> AgentResult:
    findings_path = round1_findings_path(output_dir, agent, repo)
    findings_path.parent.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"round1-{agent}-{repo.replace('/', '__')}.log"
    review_inputs = review_inputs_path(output_dir, repo)

    prompt = build_agent_prompt(
        agent=agent,
        repo=repo,
        repo_path=repo_path,
        review_inputs=review_inputs,
        findings_out=findings_path,
        template_path=template_path,
        workflows_steward_root=workflows_steward_root,
        extend=extend,
    )
    prompt = (
        f"Runner-attested review source commit for `{repo_path.resolve()}`: `{source_commit}`. "
        f"Base every citation and conclusion on `{repo_path.resolve()}`.\n\n" + prompt
    )

    additional_dirs = sorted(
        {
            workflows_steward_root,
            output_dir,
            repo_path,
        }
    )

    last_error = ""
    for attempt in range(retries + 1):
        if findings_path.is_file():
            # Maybe a prior attempt completed (or this is a re-run). Validate
            # before reusing — a stale or malformed findings.json should not
            # be silently accepted.
            errors = [
                *_validate_findings_file(findings_path, expected_repo=repo, extend=extend),
                *validate_findings_provenance(
                    findings_path,
                    repo=repo,
                    agent=agent,
                    source_commit=source_commit,
                    extend=extend,
                ),
            ]
            if not errors:
                return AgentResult(
                    agent=agent,
                    findings_path=findings_path,
                    log_path=log_path,
                    succeeded=True,
                    spawned=False,
                )
            # Otherwise fall through to spawn (overwrite invalid file).
            last_error = "existing findings.json is not reusable: " + "; ".join(errors[:3])
            try:
                preserve_stale_findings(findings_path)
            except OSError as exc:
                return AgentResult(
                    agent=agent,
                    findings_path=findings_path,
                    log_path=log_path,
                    succeeded=False,
                    error=f"cannot preserve stale findings: {exc}",
                )

        ok, message = invoke_agent(
            agent,
            prompt,
            cwd=workspace_root,
            additional_dirs=additional_dirs,
            log_file=log_path,
            timeout=timeout,
            progress_files=(findings_path,),
        )
        if not ok:
            last_error = f"attempt {attempt + 1}: {message}"
            if findings_path.is_file():
                errors = _validate_findings_file(findings_path, expected_repo=repo, extend=extend)
                if not errors:
                    try:
                        write_findings_provenance(
                            findings_path,
                            repo=repo,
                            agent=agent,
                            source_commit=source_commit,
                            extend=extend,
                        )
                    except OSError as exc:
                        last_error += f"; cannot attest defensive findings: {exc}"
                    else:
                        return AgentResult(
                            agent=agent,
                            findings_path=findings_path,
                            log_path=log_path,
                            succeeded=True,
                            spawned=True,
                        )
            continue

        if not findings_path.is_file():
            last_error = (
                f"attempt {attempt + 1}: agent exited cleanly but did not write "
                f"findings.json at {findings_path}"
            )
            continue

        errors = _validate_findings_file(findings_path, expected_repo=repo, extend=extend)
        if errors:
            last_error = (
                f"attempt {attempt + 1}: findings.json failed schema validation: "
                + "; ".join(errors[:3])
            )
            try:
                preserve_stale_findings(findings_path)
            except OSError as exc:
                last_error += f"; cannot preserve invalid findings: {exc}"
                break
            continue

        try:
            write_findings_provenance(
                findings_path,
                repo=repo,
                agent=agent,
                source_commit=source_commit,
                extend=extend,
            )
        except OSError as exc:
            last_error = f"attempt {attempt + 1}: cannot write findings provenance: {exc}"
            continue

        return AgentResult(
            agent=agent,
            findings_path=findings_path,
            log_path=log_path,
            succeeded=True,
            spawned=True,
        )

    return AgentResult(
        agent=agent,
        findings_path=findings_path,
        log_path=log_path,
        succeeded=False,
        error=last_error or "unknown failure",
    )


def _validate_findings_file(path: Path, *, expected_repo: str, extend: bool = False) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"cannot parse JSON: {exc}"]
    errors = validate_findings(data, expected_repo=expected_repo)
    if errors:
        return errors
    if any(candidate.get("scope") == "extend" for candidate in data["candidates"]):
        errors.append("extend candidates belong in extend_proposal")
    proposal = data.get("extend_proposal")
    if extend and "extend_proposal" not in data:
        errors.append("extend_proposal: provide one proposal or null")
    if proposal is not None:
        if not extend or not isinstance(proposal, dict) or proposal.get("scope") != "extend":
            errors.append("extend_proposal: must be an extend object in --extend mode")
        else:
            errors.extend(validate_candidate(proposal, 0))
            errors.extend(validate_extend_candidate(proposal, "extend_proposal"))
            for field, minimum in (("tasks", 4), ("acceptance_criteria", 3)):
                items = proposal.get(field)
                if not isinstance(items, list) or len(items) < minimum:
                    errors.append(f"extend_proposal.{field}: requires at least {minimum} items")
    return errors


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def run(args: argparse.Namespace) -> int:
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    registry_path = Path(args.registry).resolve()
    workspace_root, _excluded, repos, _archive_paths = load_registry(registry_path)

    repo_config = next((r for r in repos if r.repo == args.repo), None)
    if repo_config is None:
        print(
            f"[round1] {args.repo}: not in registry {registry_path}; nothing to do",
            file=sys.stderr,
        )
        return 2

    repo_path = workspace_root / repo_config.local_path
    if not repo_path.is_dir():
        print(
            f"[round1] {args.repo}: local path {repo_path} not found; cannot review",
            file=sys.stderr,
        )
        return 2

    workflows_steward_root = registry_path.parent.parent

    review_inputs = review_inputs_path(output_dir, args.repo)
    if not review_inputs.is_file():
        print(
            f"[round1] {args.repo}: missing review-inputs at {review_inputs}; "
            "run the evaluator preflight first",
            file=sys.stderr,
        )
        return 2

    state = load_state(output_dir, args.repo)
    transition(state, status="round1-running", note=f"round-1 runner started for {args.repo}")
    save_state(output_dir, state)

    # 0. Sync local repo to origin head BEFORE anything else (iter-9 lesson:
    #    stale checkouts produce false negatives + false positives in review).
    if not args.skip_local_sync:
        attempt = begin_attempt(state, phase="round-1-sync", agent="runner")
        save_state(output_dir, state)
        ok, message = sync_repo_to_origin(
            repo_path,
            preserve_checkout=repo_path.resolve() == workflows_steward_root.resolve(),
        )
        finish_attempt(state, attempt, succeeded=ok, notes=message[:400])
        save_state(output_dir, state)
        if not ok:
            print(
                f"[round1] {args.repo}: local sync to origin failed: {message}",
                file=sys.stderr,
            )
            transition(
                state,
                status="round1-failed",
                note=f"local sync failed: {message[:200]}",
            )
            save_state(output_dir, state)
            return 1
        print(f"[round1] {args.repo}: synced to origin ({message})")

    # 1. Refresh map BLOCKING before fan-out (iter-2 lesson #1).
    if not args.skip_map_refresh:
        attempt = begin_attempt(state, phase="round-1-map-refresh", agent="runner")
        save_state(output_dir, state)
        ok, message = refresh_map_blocking(
            repo_path,
            gitnexus_bin=args.gitnexus_bin,
            timeout=args.map_refresh_timeout,
            repair_root=output_dir / "repairs" / "gitnexus",
        )
        finish_attempt(state, attempt, succeeded=ok, notes=message[:400])
        save_state(output_dir, state)
        if not ok:
            print(
                f"[round1] {args.repo}: map refresh failed: {message}",
                file=sys.stderr,
            )
            transition(
                state,
                status="round1-failed",
                note=f"map refresh failed: {message[:200]}",
            )
            save_state(output_dir, state)
            return 1
        gn_map = collect_gitnexus_map(workspace_root, repo_path, repo_config)
        embeddings = (gn_map.get("stats") or {}).get("embeddings", 0)
        print(
            f"[round1] {args.repo}: map refreshed "
            f"(embeddings={embeddings}, indexed={(gn_map.get('indexed_commit') or '')[:12]})"
        )

    try:
        head_result = subprocess.run(
            ["git", "-C", str(repo_path), "rev-parse", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        head_result = None
        head_error = str(exc)
    else:
        head_error = (head_result.stderr or head_result.stdout).strip()[:200]
    source_commit = (
        head_result.stdout.strip() if head_result and head_result.returncode == 0 else ""
    )
    if not source_commit:
        transition(
            state,
            status="round1-failed",
            note=f"cannot resolve review source commit: {head_error}",
        )
        save_state(output_dir, state)
        print(
            f"[round1] {args.repo}: cannot resolve review source commit: {head_error}",
            file=sys.stderr,
        )
        return 1

    # 2. Fan out: Codex + Claude in parallel.
    template_path = round1_prompt_template_path()
    if not template_path.is_file():
        print(
            f"[round1] {args.repo}: prompt template missing at {template_path}; "
            "agent prompts will lack the canonical procedure",
            file=sys.stderr,
        )

    log_dir = output_dir / "logs" / "round1"
    log_dir.mkdir(parents=True, exist_ok=True)

    agents = list(args.agents)
    extend = getattr(args, "extend", False) and (repo_path / "docs/PRODUCT_CONTRACT.md").is_file()
    print(
        f"[round1] {args.repo}: spawning {len(agents)} agent(s) in parallel: "
        f"{', '.join(agents)} (timeout={args.turn_timeout}s)"
    )

    results: dict[str, AgentResult] = {}
    with ThreadPoolExecutor(max_workers=len(agents) or 1) as exe:
        futures = {
            agent: exe.submit(
                invoke_round1_agent,
                agent=agent,
                repo=args.repo,
                repo_path=repo_path,
                output_dir=output_dir,
                workspace_root=workspace_root,
                template_path=template_path,
                log_dir=log_dir,
                timeout=args.turn_timeout,
                retries=args.retries,
                workflows_steward_root=workflows_steward_root,
                source_commit=source_commit,
                extend=extend and agent == agents[0],
            )
            for agent in agents
        }
        for agent, future in futures.items():
            try:
                results[agent] = future.result()
            except Exception as exc:  # pragma: no cover - defensive
                results[agent] = AgentResult(
                    agent=agent,
                    findings_path=round1_findings_path(output_dir, agent, args.repo),
                    log_path=log_dir / f"round1-{agent}-{args.repo.replace('/', '__')}.log",
                    succeeded=False,
                    error=f"runner exception: {exc}",
                )

    # 3. Update state.
    successes: list[str] = []
    failures: list[tuple[str, str]] = []
    for agent, result in results.items():
        attempt = begin_attempt(state, phase="round-1-fan-out", agent=agent)
        finish_attempt(
            state,
            attempt,
            succeeded=result.succeeded,
            notes=(result.error if not result.succeeded else f"spawned={result.spawned}"),
        )
        if result.succeeded:
            successes.append(agent)
            record_round1_finding(state, agent, result.findings_path)
        else:
            failures.append((agent, result.error))
        spawn = "spawned" if result.spawned else "reused"
        status = "succeeded" if result.succeeded else f"failed: {result.error[:200]}"
        print(f"[round1] {args.repo}: {agent} → {status} ({spawn})")

    if failures:
        # Even partial success isn't enough — round 2 needs both findings.
        transition(
            state,
            status="round1-failed",
            note="; ".join(f"{a}={e[:120]}" for a, e in failures)[:400],
        )
        save_state(output_dir, state)
        print(
            f"[round1] {args.repo}: round-1 FAILED ({len(successes)} of {len(agents)} agents succeeded)",
            file=sys.stderr,
        )
        return 1

    transition(
        state,
        status="round1-complete",
        note=f"both agents validated: {', '.join(successes)}",
    )
    save_state(output_dir, state)
    print(
        f"[round1] {args.repo}: round-1 COMPLETE "
        f"({len(successes)} of {len(agents)} agents validated)"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--extend", action="store_true", help="Request one monthly product proposal."
    )
    parser.add_argument("--repo", required=True, help="owner/name from the registry")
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
        "--agents",
        nargs="+",
        default=list(PRODUCTION_AGENTS),
        help="agent identifiers to spawn (default: codex claude)",
    )
    parser.add_argument(
        "--gitnexus-bin",
        default="gitnexus",
        help="gitnexus CLI binary name on PATH",
    )
    parser.add_argument(
        "--skip-local-sync",
        action="store_true",
        help="skip the git-fetch + checkout-main + ff-pull pre-step (NOT recommended)",
    )
    parser.add_argument(
        "--skip-map-refresh",
        action="store_true",
        help="skip the GitNexus map refresh (use cached map as-is)",
    )
    parser.add_argument(
        "--map-refresh-timeout",
        type=int,
        default=1200,
        help="seconds to allow for the map refresh (default: 1200)",
    )
    parser.add_argument(
        "--turn-timeout",
        type=int,
        default=DEFAULT_TURN_TIMEOUT_SECONDS,
        help="hard timeout per agent in seconds (default: 5400 = 90 min)",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=1,
        help="retry budget per agent on validation/timeout failure (default: 1)",
    )
    args = parser.parse_args()
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
