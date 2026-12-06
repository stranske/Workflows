"""Round-2 negotiation runner.

Coordinates the round-2 negotiation between Codex and Claude Code for one
repo. Given that round-1 findings already exist on disk, this script:

  1. Builds the canonical round-2 prompt (per-agent variable substitution).
  2. Spawns both agents in parallel for the current turn (skips if the turn
     output already exists on disk — idempotent).
  3. Validates each agent's turn output against the round-2 schema.
  4. Computes convergence per-candidate and per-meta.
  5. Repeats turns up to `--max-turns` if anything is still pending.
  6. Synthesizes `converged.json` and writes it.

The protocol is documented in `docs/ops/REPO_REVIEW_ROUND2_PROTOCOL.md`; the
prompt template is `docs/ops/REPO_REVIEW_ROUND2_PROMPT.md`.

Production cron will invoke this once per repo after both round-1 sessions
have written findings.json files. Stall recovery is per-agent-per-turn:
if an agent fails or times out, that single (agent, turn) pair is retried
up to `--retries` times before being marked as `abstain` for the rest of
the negotiation.

Default invocation:

    python scripts/repo_review_round2_runner.py \\
        --repo stranske/Manager-Database \\
        --output-dir docs/reports/repo-review

Useful flags:

    --dry-run                Synthesize converged.json from existing turn
                             outputs only; never spawn agents.
    --max-turns 3            Stop after this many turns even if pending.
    --retries 2              Per-agent-per-turn retry budget.
    --turn-timeout 1800      Seconds to wait for an agent's turn output.
    --agents codex,claude    Override the agent set (default: codex,claude).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    from scripts.repo_review_evaluator import load_registry
    from scripts.repo_review_round2_schema import (
        validate_converged_set,
        validate_turn_output,
    )
    from scripts.repo_review_state import (
        begin_attempt,
        finish_attempt,
        load_state,
        record_round2_converged,
        save_state,
        transition,
    )
except ModuleNotFoundError:  # pragma: no cover - direct script execution
    from repo_review_evaluator import load_registry  # type: ignore[no-redef]
    from repo_review_round2_schema import (  # type: ignore[no-redef]
        validate_converged_set,
        validate_turn_output,
    )
    from repo_review_state import (  # type: ignore[no-redef]
        begin_attempt,
        finish_attempt,
        load_state,
        record_round2_converged,
        save_state,
        transition,
    )


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

WORKFLOWS_STEWARD = Path(
    os.environ.get("REPO_REVIEW_STEWARD_ROOT") or Path(__file__).resolve().parent.parent
)
PROMPT_FILE = WORKFLOWS_STEWARD / "docs/ops/REPO_REVIEW_ROUND2_PROMPT.md"
PROTOCOL_FILE = WORKFLOWS_STEWARD / "docs/ops/REPO_REVIEW_ROUND2_PROTOCOL.md"
SCHEMA_FILE = WORKFLOWS_STEWARD / "docs/ops/REPO_REVIEW_ROUND2_SCHEMA.md"
SCHEMA_VALIDATOR = WORKFLOWS_STEWARD / "scripts/repo_review_round2_schema.py"
DEFAULT_AGENTS = ("codex", "claude")
DEFAULT_MAX_TURNS = 3
DEFAULT_TURN_TIMEOUT_SECONDS = 1800  # 30 min
DEFAULT_RETRIES = 2
META_PATTERN_OVERLAP_FLOOR = 0.5  # ≥ half the supporting refs in common
DEFAULT_PROVIDER_CAPACITY_WAIT_MAX_SECONDS = 6 * 60 * 60
CAPACITY_BACKUP_PROFILES = (
    ("cursor", "cursor-composer-2.5", "composer-2.5"),
    ("gemini", "gemini-4-carbon-high", "gemini-4-carbon-high"),
)
CAPACITY_BACKUP_TIMEOUT_SECONDS = 8 * 60
# Local git snapshot staging shares one deadline; ~3.7k blobs took ~50s to stage.
CAPACITY_BACKUP_STAGING_SECONDS = 180
CAPACITY_BACKUP_DISPATCH_GRACE_SECONDS = 45  # dispatcher startup beyond the agent timeout
CAPACITY_BACKUP_OVERHEAD_SECONDS = (
    CAPACITY_BACKUP_STAGING_SECONDS + CAPACITY_BACKUP_DISPATCH_GRACE_SECONDS
)
PROVIDER_CAPACITY_WAIT_GRACE_SECONDS = 90
_CLAUDE_CAPACITY_MARKERS = (
    "you've hit your session limit",
    "you've hit your weekly limit",
    "you've hit your usage limit",
    "you have hit your session limit",
    "you have hit your weekly limit",
    "you have hit your usage limit",
    "usage limit reached",
)
_CLAUDE_RESET_RE = re.compile(
    r"""
    resets?\s+
    (?:(?P<day_hint>today|tomorrow)|
       (?P<date_hint>
          (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|
             mon|tue|wed|thu|fri|sat|sun)\b|
          (?:january|february|march|april|may|june|july|august|september|
             october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|oct|nov|dec)
          \s+\d{1,2}(?:,?\s+\d{4})?|
          \d{4}-\d{2}-\d{2}
       )
    )?
    \s*,?\s*(?:at\s+)?
    (?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<meridiem>am|pm)
    (?:\s*\((?P<timezone>[^)]+)\))?
    """,
    re.IGNORECASE | re.VERBOSE,
)


# ---------------------------------------------------------------------------
# Lightweight types
# ---------------------------------------------------------------------------


@dataclass
class AgentTurnResult:
    agent: str
    turn: int
    output_path: Path
    succeeded: bool
    spawned: bool  # True if we actually invoked the agent (vs. reused existing)
    error: str = ""


@dataclass
class CandidateKey:
    source_agent: str
    candidate_index: int

    def __hash__(self) -> int:
        return hash((self.source_agent, self.candidate_index))


@dataclass
class CandidateResolution:
    key: CandidateKey
    status: (
        str  # "converged-keep" | "converged-merge" | "converged-drop" | "pending" | "deadlocked"
    )
    marks_history: list[dict[str, Any]] = field(default_factory=list)
    merge_proposal: dict[str, Any] | None = None
    revision_proposal: dict[str, Any] | None = None
    drop_reason: str = ""


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------


def safe_repo_name(repo: str) -> str:
    return repo.replace("/", "__")


def round1_findings_path(output_dir: Path, agent: str, repo: str) -> Path:
    return output_dir / "round1" / agent / safe_repo_name(repo) / "findings.json"


def round2_turn_path(output_dir: Path, repo: str, turn: int, agent: str) -> Path:
    return output_dir / "round2" / safe_repo_name(repo) / f"turn-{turn}" / f"{agent}.json"


def round2_converged_path(output_dir: Path, repo: str) -> Path:
    return output_dir / "round2" / safe_repo_name(repo) / "converged.json"


def round2_input_manifest_path(turn_path: Path) -> Path:
    """Return the attestation sidecar for one agent's round-2 turn output."""
    return (
        turn_path.parent.parent
        / "input-manifests"
        / f"{turn_path.parent.name}-{turn_path.stem}.json"
    )


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def round2_input_manifest(
    *,
    repo: str,
    turn: int,
    agent: str,
    round1_paths: dict[str, Path],
    prior_turn_paths: tuple[Path, ...] | list[Path] = (),
) -> tuple[dict[str, Any] | None, str]:
    """Bind a reusable turn to exact round-1 and protocol inputs.

    A turn is valid only for the findings/provenance bytes and the canonical
    negotiation documents the agent was asked to read.  The provenance payload
    additionally establishes that both round-1 agents reviewed one source
    commit, rather than merely hashing an arbitrary sidecar.
    """
    round1_inputs: dict[str, dict[str, str]] = {}
    source_commits: set[str] = set()
    for round1_agent, findings_path in sorted(round1_paths.items()):
        provenance_path = findings_path.with_name("findings.provenance.json")
        try:
            provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return None, f"cannot read {round1_agent} findings provenance: {exc}"
        if not isinstance(provenance, dict):
            return None, f"{round1_agent} findings provenance must be an object"
        for key, expected in (
            ("schema", "repo-review-round1-provenance/v1"),
            ("repo", repo),
            ("agent", round1_agent),
        ):
            if provenance.get(key) != expected:
                return None, (
                    f"{round1_agent} findings provenance {key}={provenance.get(key)!r}, "
                    f"expected {expected!r}"
                )
        source_commit = provenance.get("source_commit")
        if not isinstance(source_commit, str) or not source_commit:
            return None, f"{round1_agent} findings provenance source_commit is missing"
        try:
            round1_inputs[round1_agent] = {
                "findings_sha256": _sha256_file(findings_path),
                "provenance_sha256": _sha256_file(provenance_path),
                "source_commit": source_commit,
            }
        except OSError as exc:
            return None, f"cannot read {round1_agent} findings input: {exc}"
        source_commits.add(source_commit)
    if len(source_commits) != 1:
        return None, "round-1 findings provenance source commits do not match"

    canonical_paths = {
        "prompt_sha256": PROMPT_FILE,
        "protocol_sha256": PROTOCOL_FILE,
        "schema_sha256": SCHEMA_FILE,
    }
    try:
        canonical_inputs = {key: _sha256_file(path) for key, path in canonical_paths.items()}
    except OSError as exc:
        return None, f"cannot read canonical round-2 input: {exc}"
    try:
        prior_turn_inputs = [
            {"path": f"{path.parent.name}/{path.name}", "sha256": _sha256_file(path)}
            for path in prior_turn_paths
        ]
    except OSError as exc:
        return None, f"cannot read prior turn input: {exc}"
    return (
        {
            "schema": "repo-review-round2-inputs/v1",
            "repo": repo,
            "turn": turn,
            "agent": agent,
            "round1": round1_inputs,
            "prior_turns": prior_turn_inputs,
            "canonical": canonical_inputs,
            "prompt_preamble_sha256": hashlib.sha256(PROMPT_PREAMBLE.encode("utf-8")).hexdigest(),
        },
        "",
    )


def reusable_turn_output(*, out_path: Path, expected_manifest: dict[str, Any]) -> tuple[bool, str]:
    """Return whether an existing output has an exact, valid input binding."""
    manifest_path = round2_input_manifest_path(out_path)
    try:
        saved = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, f"missing or malformed input manifest: {exc}"
    if not isinstance(saved, dict):
        return False, "input manifest must be an object"
    output_sha256 = saved.pop("output_sha256", None)
    execution = saved.pop("execution", None)
    if execution is not None and (
        not isinstance(execution, dict)
        or execution.get("output_sha256") != output_sha256
        or not execution.get("run_id")
        or execution.get("outcome_uncertain")
        or expected_manifest.get("agent") != "claude"
        or execution.get("source_commit")
        != expected_manifest.get("round1", {}).get("claude", {}).get("source_commit")
        or not any(
            execution.get("profile_id") == profile
            and execution.get("requested_model") == model
            and (execution.get("served_model") or execution.get("cli_selected_model")) == model
            for _, profile, model in CAPACITY_BACKUP_PROFILES
        )
    ):
        return False, "invalid backup execution receipt"
    if saved != expected_manifest:
        return False, "input manifest does not match current round-1/protocol inputs"
    if not isinstance(output_sha256, str) or not output_sha256:
        return False, "input manifest is missing output_sha256"
    try:
        current_output_sha256 = _sha256_file(out_path)
    except OSError as exc:
        return False, f"cannot read cached turn output: {exc}"
    if output_sha256 != current_output_sha256:
        return False, "cached turn output does not match its input manifest receipt"
    return True, ""


def verify_turn_input_binding(
    *,
    repo: str,
    turn: int,
    agent: str,
    out_path: Path,
    round1_paths: dict[str, Path],
    prior_turn_paths: tuple[Path, ...] | list[Path] = (),
) -> list[str]:
    """Return cache-binding errors without mutating outputs or manifests."""
    expected_manifest, manifest_error = round2_input_manifest(
        repo=repo,
        turn=turn,
        agent=agent,
        round1_paths=round1_paths,
        prior_turn_paths=prior_turn_paths,
    )
    if expected_manifest is None:
        return [manifest_error]
    reusable, reuse_error = reusable_turn_output(
        out_path=out_path,
        expected_manifest=expected_manifest,
    )
    return [] if reusable else [reuse_error]


def write_turn_input_manifest(
    *,
    out_path: Path,
    input_manifest: dict[str, Any],
    execution: dict[str, Any] | None = None,
) -> None:
    """Record the exact inputs and output bytes that make a turn reusable."""
    receipt = {**input_manifest, "output_sha256": _sha256_file(out_path)}
    if execution is not None:
        receipt["execution"] = {**execution, "output_sha256": receipt["output_sha256"]}
    manifest_path = round2_input_manifest_path(out_path)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


def preserve_stale_turn_output(*, output_dir: Path, repo: str, out_path: Path) -> str:
    """Move stale turn artifacts out of the active negotiation path."""
    manifest_path = round2_input_manifest_path(out_path)
    stale_paths: list[Path] = []
    if out_path.is_file():
        stale_paths.append(out_path)
        if manifest_path.is_file():
            stale_paths.append(manifest_path)
    elif manifest_path.is_file():
        stale_paths.append(manifest_path)
    if not stale_paths:
        return ""
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    destination = (
        output_dir
        / "repairs"
        / "round2-stale"
        / safe_repo_name(repo)
        / timestamp
        / out_path.parent.name
    )
    try:
        destination.mkdir(parents=True, exist_ok=True)
        for path in stale_paths:
            path.replace(destination / path.name)
    except OSError as exc:
        return f"cannot preserve stale turn artifacts: {exc}"
    return ""


# ---------------------------------------------------------------------------
# Round-1 findings discovery
# ---------------------------------------------------------------------------


def discover_round1_agents(output_dir: Path, repo: str) -> dict[str, Path]:
    """Return {agent_label: round1_findings_path} for every round-1 dir present.

    Production cron will pin the agents to {codex, claude}; this helper
    accommodates pilot identifiers like `pilot-claude` while the production
    flow stabilizes.
    """
    safe = safe_repo_name(repo)
    round1_root = output_dir / "round1"
    if not round1_root.is_dir():
        return {}
    found: dict[str, Path] = {}
    for agent_dir in round1_root.iterdir():
        if not agent_dir.is_dir():
            continue
        candidate = agent_dir / safe / "findings.json"
        if candidate.is_file():
            found[agent_dir.name] = candidate
    return found


def resolve_negotiation_agents(
    output_dir: Path, repo: str, requested: tuple[str, ...]
) -> dict[str, Path]:
    """Map requested agent labels to round-1 findings paths.

    Each requested label can be an exact match (`codex`, `claude`) or a
    prefix that matches a single round-1 dir (e.g. `claude` matching the
    pilot dir `pilot-claude`). This makes the runner usable both for the
    production cron and for pilot runs without renaming files.
    """
    available = discover_round1_agents(output_dir, repo)
    resolved: dict[str, Path] = {}
    for label in requested:
        if label in available:
            resolved[label] = available[label]
            continue
        suffix_matches = [
            (name, path)
            for name, path in available.items()
            if name == label or name.endswith(f"-{label}") or name.endswith(label)
        ]
        if len(suffix_matches) == 1:
            actual_label, path = suffix_matches[0]
            resolved[actual_label] = path
            continue
        if len(suffix_matches) > 1:
            options = ", ".join(name for name, _ in suffix_matches)
            raise SystemExit(
                f"Round-1 findings for agent {label!r} are ambiguous: matches {options}. "
                f"Use the exact label."
            )
        raise SystemExit(
            f"No round-1 findings for agent {label!r} under {output_dir}/round1/. "
            f"Available: {sorted(available.keys()) or 'none'}."
        )
    return resolved


def validate_reviewed_source_commit(repo_path: Path, round1_paths: dict[str, Path]) -> str:
    """Ensure round 2 negotiates the same checkout attested by round 1."""
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_path), "rev-parse", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"cannot resolve reviewed repo HEAD: {exc}"
    head = result.stdout.strip()
    if result.returncode != 0 or not head:
        return "cannot resolve reviewed repo HEAD"
    for agent, findings_path in round1_paths.items():
        try:
            provenance = json.loads(
                findings_path.with_name("findings.provenance.json").read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError) as exc:
            return f"cannot read {agent} round-1 provenance: {exc}"
        if not isinstance(provenance, dict) or provenance.get("source_commit") != head:
            return f"{agent} round-1 source commit does not match reviewed repo HEAD {head}"
    return ""


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------


PROMPT_PREAMBLE = """You are running turn {turn} of round-2 negotiation for **{repo}**. Read the canonical \
prompt and procedure at:

  {prompt_file}

Read the protocol and schema docs:

  {protocol_file}
  {schema_file}

Your variables for this run:

- `<REPO>` = `{repo}`
- `<TURN_NUMBER>` = `{turn}`
- `<MY_AGENT>` = `{my_agent}`
- `<OTHER_AGENT>` = `{other_agent}`
- `<TURN_OUTPUT_PATH>` = `{turn_output_path}`
- `<REVIEWED_REPO_PATH>` = `{repo_path}`

Inputs you must read in order:

1. The canonical round-2 prompt, protocol, and schema files above.
2. Your own round-1 findings: `{my_findings}`
3. The counterpart's round-1 findings: `{other_findings}`
{prior_turns_section}
4. The repo at `<REVIEWED_REPO_PATH>`, plus the GitNexus map (use `gitnexus query` and Cypher fallbacks per the canonical prompt's GitNexus section). The runner starts at the workspace root: inspect and cite only `<REVIEWED_REPO_PATH>`, and use `git -C <REVIEWED_REPO_PATH>` for git commands. Verify any `disagree-*` mark with concrete evidence from its actual files, not the counterpart's claims about them.

Procedure:

1. **Per-candidate marks** — for EVERY round-1 candidate from BOTH agents, record exactly one mark (agree-keep | agree-merge | disagree-drop | disagree-revise | abstain) with a substantive reason ≥30 chars. `disagree-drop` reasons must cite a file ref, test ref, open issue, or merged PR. `agree-merge` requires `merge_proposal`; `disagree-revise` requires `revision_proposal`.
2. **Own-candidate revisions** — if reading the counterpart's findings made you re-evaluate one of your own round-1 candidates, record the revision under `own_candidates_revisions`.
3. **Meta-candidate detection** — look across the union of all candidates for a systemic pattern (≥2 candidates pointing to the same class of bug, the same architectural seam, or the same incomplete migration). The validator enforces: `scope=audit`, ≥3 tasks (enumerate, classify, file follow-up issues), ≥3 acceptance criteria (must reference an audit-report artifact path AND per-instance follow-up filing), ≥1 non-goal explicitly forbidding bundling per-instance fixes into a single PR, priority=normal-or-low, confidence=medium-or-lower (high requires ≥4 supporting candidates). If you don't see a pattern, set `proposed: false`. Do NOT invent a pattern.
4. **Write turn output** to `<TURN_OUTPUT_PATH>` conforming to the round-2 schema. The runner validates with `python {schema_validator} <TURN_OUTPUT_PATH>` and rejects malformed output.

Out of scope: do NOT modify the repo, do NOT commit, do NOT touch the counterpart's round-1 findings, do NOT write anywhere besides `<TURN_OUTPUT_PATH>`.

When you finish, return a SHORT message (under 200 words) reporting: count of marks by type, whether you proposed a meta-candidate (yes + theme, or no), and the path you wrote to. Do NOT paste the JSON."""


def build_prompt(
    *,
    repo: str,
    turn: int,
    my_agent: str,
    other_agent: str,
    my_findings: Path,
    other_findings: Path,
    repo_path: Path,
    turn_output_path: Path,
    prior_turn_paths: list[Path],
) -> str:
    if prior_turn_paths:
        prior_lines = ["", "Prior-turn outputs (read these for the negotiation history):"]
        for path in prior_turn_paths:
            prior_lines.append(f"   - `{path}`")
        prior_section = "\n".join(prior_lines)
    else:
        prior_section = ""
    return PROMPT_PREAMBLE.format(
        repo=repo,
        turn=turn,
        my_agent=my_agent,
        other_agent=other_agent,
        my_findings=my_findings,
        other_findings=other_findings,
        repo_path=repo_path.resolve(),
        turn_output_path=turn_output_path,
        prompt_file=PROMPT_FILE,
        protocol_file=PROTOCOL_FILE,
        schema_file=SCHEMA_FILE,
        schema_validator=SCHEMA_VALIDATOR,
        prior_turns_section=prior_section,
    )


# ---------------------------------------------------------------------------
# Agent invocation
# ---------------------------------------------------------------------------


try:
    from scripts.repo_review_heartbeat import run_with_heartbeat
except ModuleNotFoundError:  # pragma: no cover - direct script execution
    from repo_review_heartbeat import run_with_heartbeat  # type: ignore[no-redef]


# Stall detection thresholds — overrideable via env so cron operators can
# loosen them without redeploying. Defaults are conservative for cron use.
_HEARTBEAT_INTERVAL = int(os.environ.get("REPO_REVIEW_HEARTBEAT_INTERVAL", "60"))
_STALL_THRESHOLD = int(os.environ.get("REPO_REVIEW_STALL_THRESHOLD", "900"))  # 15 min


def invoke_codex(
    prompt: str,
    *,
    cwd: Path,
    log_file: Path,
    timeout: int,
    progress_files: tuple[Path, ...] = (),
    purpose: str = "review",
) -> tuple[bool, str]:
    codex_bin = shutil.which("codex")
    if codex_bin is None:
        return False, "codex CLI not on PATH"
    # `--ephemeral` is critical when this runner is itself spawned from inside
    # another `codex exec` (the cron pattern). Without it, the nested codex
    # tries to write session files at `~/.codex/sessions/`, which the outer
    # codex's workspace-write sandbox blocks (EPERM). With `--ephemeral`,
    # session state lives only in memory and the nested codex starts cleanly.
    try:
        help_result = subprocess.run(
            [codex_bin, "exec", "--help"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"could not inspect codex exec capabilities: {exc}"
    help_text = "\n".join([help_result.stdout, help_result.stderr])
    if help_result.returncode != 0:
        return False, "codex exec --help failed; refusing an unverified invocation"
    if "--approve-for-me" in help_text:
        automation_flag = "--approve-for-me"
    elif "--full-auto" in help_text:
        automation_flag = "--full-auto"
    else:
        return False, "codex exec exposes no supported non-interactive approval flag"

    # Review and issue-body writing share this invoker but need different models.
    if purpose == "review":
        model_setting = "REPO_REVIEW_CODEX_MODEL"
        effort_setting = "REPO_REVIEW_CODEX_REASONING_EFFORT"
        default_model, default_effort = "gpt-6-astra", "high"
    elif purpose == "body-writer":
        model_setting = "REPO_REVIEW_BODY_WRITER_CODEX_MODEL"
        effort_setting = "REPO_REVIEW_BODY_WRITER_CODEX_REASONING_EFFORT"
        default_model, default_effort = "gpt-5.6-terra", "medium"
    else:
        return False, f"unknown repo-review Codex purpose: {purpose}"
    model = os.environ.get(model_setting, default_model).strip()
    reasoning_effort = os.environ.get(effort_setting, default_effort).strip()
    if not model or not reasoning_effort:
        return False, "repo-review Codex model and reasoning effort must be non-empty"
    if model == "gpt-6-astra":
        try:
            version_result = subprocess.run(
                [codex_bin, "--version"],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, f"could not verify Codex CLI compatibility with {model}: {exc}"
        version_text = "\n".join([version_result.stdout, version_result.stderr])
        version_match = re.search(r"\bcodex-cli\s+(\d+)\.(\d+)\.(\d+)\b", version_text)
        if version_result.returncode != 0 or version_match is None:
            return False, f"could not verify Codex CLI compatibility with {model}"
        version = tuple(int(part) for part in version_match.groups())
        if version < (0, 153, 2):
            return False, f"{model} requires codex-cli >= 0.153.2; found {version_match.group(0)}"

    cmd = [
        codex_bin,
        "exec",
        automation_flag,
        "--skip-git-repo-check",
        "--ephemeral",
        "-C",
        str(cwd),
        "--model",
        model,
        "-c",
        f"model_reasoning_effort={json.dumps(reasoning_effort)}",
    ]
    result = run_with_heartbeat(
        cmd,
        prompt=prompt,
        cwd=cwd,
        env=None,
        log_file=log_file,
        timeout=timeout,
        heartbeat_interval=_HEARTBEAT_INTERVAL,
        stall_threshold=_STALL_THRESHOLD,
        label="codex",
        progress_files=progress_files,
    )
    if result.succeeded:
        return True, str(log_file)
    if result.stuck:
        return (
            False,
            f"codex stuck (no tracked activity for >{_STALL_THRESHOLD}s; terminated): {log_file}",
        )
    if result.timed_out:
        return False, f"codex timed out after {timeout}s (log: {log_file})"
    return False, f"codex exited {result.returncode} ({result.note}; log: {log_file})"


def _resolve_claude_binary() -> str | None:
    """Return the path to the Claude Desktop-bundled claude CLI binary.

    The cron MUST use the bundled binary, not whatever's on PATH:

    - `/opt/homebrew/bin/claude` (the homebrew package) is older (2.1.45)
      and its OAuth/keychain auth path is broken — it returns 401 even
      with a clean env. Empirically tested 2026-05-07.
    - `~/Library/Application Support/Claude/claude-code/<version>/claude.app/
      Contents/MacOS/claude` (the bundled binary) authenticates fine when
      invoked with a clean env. This is what Claude Desktop spawns.

    Resolution order:
      1. `CLAUDE_CODE_EXECPATH` env var (set by Claude Desktop when nested,
         points at the bundled binary).
      2. Newest version under `~/Library/Application Support/Claude/claude-code/`.
      3. `shutil.which("claude")` as a last resort (may 401 on auth — log a warning).
    """
    env_path = os.environ.get("CLAUDE_CODE_EXECPATH")
    if env_path and Path(env_path).is_file():
        return env_path
    bundled_root = Path(os.path.expanduser("~/Library/Application Support/Claude/claude-code"))
    if bundled_root.is_dir():
        # Sort versions newest-first using a tuple-of-ints key (e.g. "2.1.128"
        # → (2, 1, 128)) so 2.1.128 sorts higher than 2.1.45 (which is the
        # whole point of skipping the homebrew install).
        def _version_key(p: Path) -> tuple[int, ...]:
            try:
                return tuple(int(x) for x in p.name.split("."))
            except ValueError:
                return (0,)

        candidates = sorted(
            (p for p in bundled_root.iterdir() if p.is_dir()),
            key=_version_key,
            reverse=True,
        )
        for ver_dir in candidates:
            binary = ver_dir / "claude.app" / "Contents" / "MacOS" / "claude"
            if binary.is_file():
                return str(binary)
    fallback = shutil.which("claude")
    return fallback


CLAUDE_OAUTH_TOKEN_FILE = Path(
    os.path.expanduser(
        "~/.codex/automations/reviewed-repo-weekly-design-review/claude-oauth-token.txt"
    )
)


def _read_claude_oauth_token() -> str | None:
    """Read the long-lived OAuth token written by `claude setup-token`.

    Returns the token string if the file exists and is readable, else None.
    Empty files are treated as None.
    """
    try:
        if not CLAUDE_OAUTH_TOKEN_FILE.is_file():
            return None
        token = CLAUDE_OAUTH_TOKEN_FILE.read_text(encoding="utf-8").strip()
        return token or None
    except OSError:
        return None


def _build_claude_env() -> dict[str, str]:
    """Return a minimal env for nested claude invocations, including OAuth token.

    Empirical findings (2026-05-07 / 2026-05-13):

    - Inheriting `CLAUDECODE`, `CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST`,
      `CLAUDE_CODE_ENTRYPOINT`, `CLAUDE_AGENT_SDK_VERSION`, etc. causes
      "401 Invalid authentication credentials" — those vars signal "the host
      Claude Desktop manages auth" and steer claude away from its own
      auth path.
    - Inheriting `USER` ALSO causes 401. Reason unknown — likely some
      internal multi-user detection in claude. Other identity-style vars
      (LOGNAME, SHELL) do NOT cause this.
    - All other "neutral" env vars (PATH, HOME, TMPDIR, LANG, TZ, TERM,
      LOGNAME, SHELL, LC_ALL) are fine.

    Auth strategy: `CLAUDE_CODE_OAUTH_TOKEN`. After Claude Desktop 2.1.138
    the OAuth-refresh path requires an XPC connection to Desktop that's
    unreachable from inside `codex exec`'s sandbox (the API returns 401
    on every nested call). The supported workaround is `claude setup-token`,
    which generates a long-lived OAuth token (~1 year TTL) tied to the
    user's Claude subscription. The token is read from the file documented
    on `CLAUDE_OAUTH_TOKEN_FILE` and injected as the
    `CLAUDE_CODE_OAUTH_TOKEN` env var. With this var set, claude skips
    OAuth refresh and authenticates directly — works in any context.

    If the file is absent the env var isn't set and claude falls back to
    its normal auth path. That path WILL fail in cron context (the whole
    reason for the token file), but the function still returns a usable
    env so manual / interactive runs (where OAuth is healthy) keep working.
    """
    keep = ("HOME", "PATH", "LOGNAME", "LANG", "LC_ALL", "TMPDIR", "TERM", "SHELL", "TZ")
    env = {k: v for k, v in os.environ.items() if k in keep}
    token = _read_claude_oauth_token()
    if token:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = token
    return env


def provider_capacity_wait_max_seconds() -> int:
    """Return the bounded provider-capacity deferral budget.

    A provider reset is availability, not a bad review attempt.  The limit is
    deliberately environment-configurable so a scheduled run can wait for a
    normal session-window reset without waiting indefinitely for a weekly or
    account-level outage.
    """
    raw = os.environ.get("REPO_REVIEW_CAPACITY_WAIT_MAX_SECONDS", "").strip()
    if not raw:
        return DEFAULT_PROVIDER_CAPACITY_WAIT_MAX_SECONDS
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_PROVIDER_CAPACITY_WAIT_MAX_SECONDS
    return max(0, value)


def claude_capacity_reset_at(
    log_file: Path,
    *,
    now: datetime | None = None,
) -> datetime | None:
    """Parse a stated Claude session-limit reset from the invocation log.

    Returns an aware UTC datetime only for a recognized capacity message with
    a concrete reset time.  Authentication, malformed-output, and ordinary
    nonzero exits remain normal failures and consume the existing retry budget.
    """
    try:
        text = log_file.read_text(encoding="utf-8", errors="replace")[-16_000:]
    except OSError:
        return None
    lowered = text.lower()
    if not any(marker in lowered for marker in _CLAUDE_CAPACITY_MARKERS):
        return None
    match = _CLAUDE_RESET_RE.search(text)
    if match is None:
        return None

    day_hint = match.group("day_hint")
    date_hint = match.group("date_hint")
    hour_text = match.group("hour")
    minute_text = match.group("minute")
    meridiem = match.group("meridiem")
    timezone_name = match.group("timezone")
    hour = int(hour_text) % 12
    if meridiem.lower() == "pm":
        hour += 12
    minute = int(minute_text or "0")
    if hour > 23 or minute > 59:
        return None

    current_utc = now or datetime.now(UTC)
    if current_utc.tzinfo is None:
        current_utc = current_utc.replace(tzinfo=UTC)
    try:
        zone = ZoneInfo(timezone_name) if timezone_name else current_utc.astimezone().tzinfo
    except ZoneInfoNotFoundError:
        return None
    if zone is None:
        zone = UTC
    local_now = current_utc.astimezone(zone)
    reset_local = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    normalized_day = (day_hint or "").lower()
    if normalized_day == "tomorrow":
        reset_local += timedelta(days=1)
    elif date_hint:
        normalized_date = date_hint.strip()
        weekday_names = {
            "mon": 0,
            "tue": 1,
            "wed": 2,
            "thu": 3,
            "fri": 4,
            "sat": 5,
            "sun": 6,
        }
        weekday = weekday_names.get(normalized_date[:3].lower())
        if weekday is not None:
            days_ahead = (weekday - local_now.weekday()) % 7
            reset_local += timedelta(days=days_ahead)
            if reset_local < local_now - timedelta(minutes=5):
                reset_local += timedelta(days=7)
        else:
            parsed_date: datetime | None = None
            has_year = bool(re.search(r"\b\d{4}\b", normalized_date))
            formats = (
                ("%Y-%m-%d", normalized_date),
                ("%b %d, %Y", normalized_date),
                ("%B %d, %Y", normalized_date),
                ("%b %d %Y", normalized_date),
                ("%B %d %Y", normalized_date),
                ("%b %d %Y", f"{normalized_date} 2000"),
                ("%B %d %Y", f"{normalized_date} 2000"),
            )
            for date_format, date_text in formats:
                try:
                    parsed_date = datetime.strptime(date_text, date_format)
                    break
                except ValueError:
                    continue
            if parsed_date is None:
                return None
            if has_year:
                try:
                    reset_local = local_now.replace(
                        year=parsed_date.year,
                        month=parsed_date.month,
                        day=parsed_date.day,
                        hour=hour,
                        minute=minute,
                        second=0,
                        microsecond=0,
                    )
                except ValueError:
                    return None
                if reset_local < local_now - timedelta(minutes=5):
                    return None
            else:
                next_reset: datetime | None = None
                for candidate_year in range(local_now.year, local_now.year + 9):
                    try:
                        candidate = local_now.replace(
                            year=candidate_year,
                            month=parsed_date.month,
                            day=parsed_date.day,
                            hour=hour,
                            minute=minute,
                            second=0,
                            microsecond=0,
                        )
                    except ValueError:
                        continue
                    if candidate >= local_now - timedelta(minutes=5):
                        next_reset = candidate
                        break
                if next_reset is None:
                    return None
                reset_local = next_reset
    elif reset_local < local_now - timedelta(minutes=5):
        reset_local += timedelta(days=1)
    if reset_local < local_now:
        reset_local = local_now
    return reset_local.astimezone(UTC)


def capacity_wait_path(log_file: Path) -> Path:
    return log_file.with_name(log_file.name + ".capacity-wait.json")


def defer_for_claude_capacity(
    log_file: Path,
    reset_at: datetime,
    *,
    now: datetime | None = None,
) -> tuple[bool, str]:
    """Preserve capacity evidence and wait for the stated reset when bounded."""
    current = now or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    wait_seconds = max(0, int((reset_at - current.astimezone(UTC)).total_seconds()))
    wait_seconds += PROVIDER_CAPACITY_WAIT_GRACE_SECONDS
    max_wait = provider_capacity_wait_max_seconds()
    timestamp = current.astimezone(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    preserved_log = log_file.with_name(f"{log_file.name}.capacity-{timestamp}")
    try:
        shutil.copy2(log_file, preserved_log)
    except OSError as exc:
        return False, f"cannot preserve Claude capacity evidence: {exc}"

    wait_file = capacity_wait_path(log_file)
    payload: dict[str, Any] = {
        "schema_version": "v1",
        "provider": "claude",
        "detected_at": current.astimezone(UTC).isoformat(),
        "reset_at": reset_at.astimezone(UTC).isoformat(),
        "wait_seconds": wait_seconds,
        "max_wait_seconds": max_wait,
        "preserved_log": str(preserved_log),
    }
    if wait_seconds > max_wait:
        note = (
            f"claude capacity resets at {reset_at.isoformat()}, requiring {wait_seconds}s "
            f"which exceeds the configured {max_wait}s deferral budget"
        )
        payload["state"] = "rejected"
        payload["reason"] = note
        try:
            wait_file.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            return False, f"cannot record rejected Claude capacity deferral: {exc}"
        return False, note

    payload["state"] = "waiting"
    try:
        wait_file.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        return False, f"cannot record Claude capacity deferral: {exc}"

    print(
        f"[provider-capacity] claude unavailable until {reset_at.isoformat()}; "
        f"waiting {wait_seconds}s without consuming an agent retry "
        f"(evidence: {preserved_log})",
        file=sys.stderr,
        flush=True,
    )
    time.sleep(wait_seconds)
    payload["state"] = "resuming"
    payload["resumed_at"] = datetime.now(UTC).isoformat()
    with suppress(OSError):
        wait_file.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return True, f"deferred until {reset_at.isoformat()}"


def claude_model_limit_reached(log_file: Path) -> bool:
    """Recognize a provider model-limit response without inventing a reset time."""
    try:
        message = log_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return bool(
        re.search(
            r"^You've reached your [\w .-]{1,64} limit\. Switch to another model\b",
            message,
            re.MULTILINE,
        )
    )


def claude_capacity_exhausted(log_file: Path) -> bool:
    """Check if the log contains any recognized Claude capacity exhaustion marker."""
    try:
        text = log_file.read_text(encoding="utf-8", errors="replace")[-16_000:]
    except OSError:
        return False
    lowered = text.lower()
    return any(marker in lowered for marker in _CLAUDE_CAPACITY_MARKERS)


def invoke_claude(
    prompt: str,
    *,
    cwd: Path,
    additional_dirs: list[Path],
    log_file: Path,
    timeout: int,
    progress_files: tuple[Path, ...] = (),
    capacity_backup: Callable[[], bool] | None = None,
) -> tuple[bool, str]:
    binary = _resolve_claude_binary()
    if binary is None:
        return (
            False,
            "claude CLI not found (no CLAUDE_CODE_EXECPATH, no Claude Desktop bundle, not on PATH)",
        )
    cmd = [
        binary,
        "-p",
        "--permission-mode",
        "bypassPermissions",
        "--no-session-persistence",
    ]
    for extra in additional_dirs:
        cmd.extend(["--add-dir", str(extra)])
    env = _build_claude_env()
    capacity_deferred = False
    while True:
        result = run_with_heartbeat(
            cmd,
            prompt=prompt,
            cwd=cwd,
            env=env,
            log_file=log_file,
            timeout=timeout,
            heartbeat_interval=_HEARTBEAT_INTERVAL,
            stall_threshold=_STALL_THRESHOLD,
            label="claude",
            progress_files=progress_files,
        )
        if result.succeeded or capacity_deferred:
            break
        reset_at = claude_capacity_reset_at(log_file)
        should_try_backup = claude_model_limit_reached(log_file) or claude_capacity_exhausted(
            log_file
        )
        if capacity_backup is not None and should_try_backup and capacity_backup():
            return True, f"validated review backup after Claude capacity limit: {log_file}"
        if reset_at is not None:
            deferred, note = defer_for_claude_capacity(log_file, reset_at)
            if not deferred:
                return False, note
            capacity_deferred = True
        else:
            break
    if result.succeeded:
        return True, str(log_file)
    if result.stuck:
        return (
            False,
            f"claude stuck (no tracked activity for >{_STALL_THRESHOLD}s; terminated): {log_file}",
        )
    if result.timed_out:
        return False, f"claude timed out after {timeout}s (log: {log_file})"
    return False, f"claude exited {result.returncode} ({result.note}; log: {log_file})"


def invoke_agent(
    agent_label: str,
    prompt: str,
    *,
    cwd: Path,
    additional_dirs: list[Path],
    log_file: Path,
    timeout: int,
    progress_files: tuple[Path, ...] = (),
    codex_purpose: str = "review",
    capacity_backup: Callable[[], bool] | None = None,
) -> tuple[bool, str]:
    """Dispatch to the right invoker by agent_label.

    Pilot identifiers like `pilot-claude` route to the corresponding base
    agent (`claude`); the production cron uses bare `codex` / `claude`.
    """
    base = agent_label
    if agent_label.startswith("pilot-"):
        base = agent_label[len("pilot-") :]
    if base == "codex":
        return invoke_codex(
            prompt,
            cwd=cwd,
            log_file=log_file,
            timeout=timeout,
            progress_files=progress_files,
            purpose=codex_purpose,
        )
    if base == "claude":
        return invoke_claude(
            prompt,
            cwd=cwd,
            additional_dirs=additional_dirs,
            log_file=log_file,
            timeout=timeout,
            progress_files=progress_files,
            **({"capacity_backup": capacity_backup} if capacity_backup is not None else {}),
        )
    return False, f"unknown agent label {agent_label!r} (base {base!r})"


def _dispatch_capacity_backup(
    *,
    dispatcher_dir: Path,
    workspace_root: Path,
    stage: Path,
    agent: str,
    profile: str,
    prompt: str,
    repo: str,
    timeout: int,
) -> dict[str, Any]:
    """Use the audited Orchestrator API and retain its model and outcome receipt."""
    adapter = """
import json
import sys
from dispatcher import offload

request = json.load(sys.stdin)
print(json.dumps(offload(**request), default=str))
"""
    result = subprocess.run(
        [sys.executable, "-c", adapter],
        cwd=dispatcher_dir,
        input=json.dumps(
            {
                "agent": agent,
                "profile_id": profile,
                "prompt": prompt,
                "cwd": str(stage),
                "timeout": timeout,
                "task_type": "review",
                "subject_id": repo,
                "write_boundary": {"protect": [str(workspace_root)], "allow": []},
                "max_network_retries": 0,
            }
        ),
        capture_output=True,
        text=True,
        check=True,
        timeout=timeout + CAPACITY_BACKUP_DISPATCH_GRACE_SECONDS,
    )
    lines = result.stdout.splitlines()
    receipt = json.loads(lines[-1]) if lines else None
    if not isinstance(receipt, dict):
        raise ValueError("Orchestrator returned no backup receipt")
    return receipt


class SnapshotStagingTimeout(Exception):
    """Local snapshot staging exceeded its deadline before any backup was dispatched."""


def _staging_remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise SnapshotStagingTimeout("snapshot staging deadline exceeded")
    return remaining


def _materialize_git_commit_snapshot(
    repo_path: Path,
    source_commit: str,
    snapshot: Path,
    timeout: float = CAPACITY_BACKUP_STAGING_SECONDS,
) -> None:
    """Materialize regular blobs from an exact commit without archive export.

    Every git call shares one ``timeout`` deadline; exceeding it raises
    ``SnapshotStagingTimeout`` so callers can tell it apart from a dispatch timeout.
    """
    deadline = time.monotonic() + timeout
    try:
        _stage_git_commit_blobs(repo_path, source_commit, snapshot, deadline)
    except subprocess.TimeoutExpired as exc:
        raise SnapshotStagingTimeout(f"snapshot staging timed out: {exc}") from exc


def _stage_git_commit_blobs(
    repo_path: Path, source_commit: str, snapshot: Path, deadline: float
) -> None:
    listing = subprocess.run(
        ["git", "-C", str(repo_path), "ls-tree", "-r", "-z", source_commit],
        check=True,
        capture_output=True,
        timeout=_staging_remaining(deadline),
    )
    root = snapshot.resolve()
    for entry in listing.stdout.split(b"\0"):
        if not entry:
            continue
        meta, _, path_bytes = entry.partition(b"\t")
        if not path_bytes:
            continue
        parts = meta.split()
        if len(parts) < 3 or parts[0] not in (b"100644", b"100755") or parts[1] != b"blob":
            continue
        relative = Path(path_bytes.decode("utf-8", errors="surrogateescape"))
        destination = (snapshot / relative).resolve()
        if not destination.is_relative_to(root):
            raise ValueError(f"git tree path escapes snapshot: {relative}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        blob = subprocess.run(
            ["git", "-C", str(repo_path), "show", f"{source_commit}:{relative.as_posix()}"],
            check=True,
            capture_output=True,
            timeout=_staging_remaining(deadline),
        )
        with destination.open("xb") as handle:
            handle.write(blob.stdout)


def run_review_artifact_backup(
    *,
    repo: str,
    phase: str,
    workspace_root: Path,
    repo_path: Path,
    source_commit: str,
    out_path: Path,
    log_file: Path,
    timeout: int,
    prepare: Callable[[Path, Path], str],
    validate: Callable[[Path], list[str]],
    prior_receipts: tuple[Path, ...] = (),
    replace_existing: bool = False,
    relative_output: Path | None = None,
) -> dict[str, Any] | None:
    """Accept a model-attributed artifact from an isolated exact source snapshot."""
    dispatcher_dir = workspace_root / "Orchestrator" / "src"
    if not (dispatcher_dir / "dispatcher.py").is_file():
        return None
    if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", source_commit):
        return None
    if out_path.is_symlink() or out_path.exists() != replace_existing:
        return None
    expected_bytes = out_path.read_bytes() if replace_existing else None
    previous_receipts = (
        *prior_receipts,
        *log_file.parent.glob(f"{log_file.name}.backup-*.json"),
    )
    for previous in previous_receipts:
        try:
            if json.loads(previous.read_text(encoding="utf-8")).get("outcome_uncertain"):
                return None
        except (AttributeError, OSError, ValueError):
            return None
    timeout = min(timeout, CAPACITY_BACKUP_TIMEOUT_SECONDS)
    for agent, profile, model in CAPACITY_BACKUP_PROFILES:
        receipt_path = log_file.with_name(f"{log_file.name}.backup-{profile}.json")
        try:
            with tempfile.TemporaryDirectory(prefix="repo-review-backup-") as directory:
                stage = Path(directory)
                snapshot = stage / "source"
                snapshot.mkdir()
                _materialize_git_commit_snapshot(repo_path, source_commit, snapshot)
                staged_output = stage / (relative_output or out_path.name)
                if not staged_output.resolve().is_relative_to(stage.resolve()):
                    raise ValueError("backup output path escapes the isolated workspace")
                staged_output.parent.mkdir(parents=True, exist_ok=True)
                if expected_bytes is not None:
                    staged_output.write_bytes(expected_bytes)
                prompt = prepare(stage, staged_output)
                print(f"[{phase}] {repo}: trying {profile} after Claude capacity limit")
                result = _dispatch_capacity_backup(
                    dispatcher_dir=dispatcher_dir,
                    workspace_root=workspace_root,
                    stage=stage,
                    agent=agent,
                    profile=profile,
                    prompt=prompt,
                    repo=repo,
                    timeout=timeout,
                )
                receipt = {
                    key: result.get(key)
                    for key in (
                        "exit",
                        "run_id",
                        "log",
                        "requested_model",
                        "served_model",
                        "cli_selected_model",
                        "outcome_uncertain",
                        "usage",
                        "error",
                    )
                }
                receipt.update(profile_id=profile, source_commit=source_commit)
                if result.get("outcome_uncertain"):
                    receipt_path.write_text(json.dumps(receipt) + "\n", encoding="utf-8")
                    return None
                exact_model_completed = (
                    result.get("exit") == 0
                    and result.get("run_id")
                    and result.get("requested_model") == model
                    and (result.get("served_model") or result.get("cli_selected_model")) == model
                )
                safe_artifact = (
                    staged_output.resolve().is_relative_to(stage.resolve())
                    and not staged_output.is_symlink()
                    and staged_output.is_file()
                )
                if exact_model_completed and not safe_artifact:
                    receipt["validation_errors"] = [
                        f"missing regular backup artifact: {staged_output.relative_to(stage)}"
                    ]
                elif exact_model_completed:
                    errors = validate(staged_output)
                    if not errors:
                        receipt_path.write_text(json.dumps(receipt) + "\n", encoding="utf-8")
                        if expected_bytes is not None:
                            if out_path.is_symlink() or out_path.read_bytes() != expected_bytes:
                                return None
                            with tempfile.NamedTemporaryFile(
                                dir=out_path.parent, delete=False
                            ) as pending:
                                pending_path = Path(pending.name)
                                try:
                                    pending.write(staged_output.read_bytes())
                                    pending.flush()
                                    pending_path.replace(out_path)
                                finally:
                                    pending_path.unlink(missing_ok=True)
                        else:
                            with out_path.open("xb") as handle:
                                handle.write(staged_output.read_bytes())
                        print(f"[{phase}] {repo}: accepted backup {profile}")
                        return receipt
                    receipt["validation_errors"] = errors
                receipt_path.write_text(json.dumps(receipt) + "\n", encoding="utf-8")
        except SnapshotStagingTimeout as exc:
            # Nothing was dispatched, so the outcome is known and a retry stays safe.
            receipt_path.write_text(json.dumps({"error": str(exc)}) + "\n", encoding="utf-8")
        except subprocess.TimeoutExpired as exc:
            receipt_path.write_text(
                json.dumps({"error": str(exc), "outcome_uncertain": True}) + "\n",
                encoding="utf-8",
            )
            return None
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            receipt_path.write_text(json.dumps({"error": str(exc)}) + "\n", encoding="utf-8")
    return None


def run_capacity_backup(
    *,
    repo: str,
    turn: int,
    agent_slot: str,
    workspace_root: Path,
    repo_path: Path,
    round1_paths: dict[str, Path],
    prior_turn_paths: list[Path],
    source_commit: str,
    out_path: Path,
    log_file: Path,
    timeout: int,
) -> dict[str, Any] | None:
    """Recover a capacity-limited Claude slot with an isolated, validated turn."""
    expected_marks = set(index_round1_candidates(round1_paths))

    def prepare(stage: Path, staged_output: Path) -> str:
        staged_paths = {
            path: stage / path.name for path in (PROMPT_FILE, PROTOCOL_FILE, SCHEMA_FILE)
        }
        staged_paths.update(
            {path: stage / f"findings-{label}.json" for label, path in round1_paths.items()}
        )
        staged_paths.update(
            {path: stage / f"{path.parent.name}-{path.name}" for path in prior_turn_paths}
        )
        for source, destination in staged_paths.items():
            shutil.copyfile(source, destination)
        inputs = ", ".join(path.name for path in staged_paths.values())
        return (
            f"Complete turn {turn} for {repo} at {source_commit} as an explicit backup "
            f"for the {agent_slot} protocol slot. Read the canonical protocol and schema, "
            f"then both findings and negotiation history: {inputs}. Verify evidence "
            "against the isolated tracked source under source/. The map is unavailable "
            "in this snapshot. Do not clone, use GitHub, or alter the source or inputs. "
            f'Write only {staged_output.name}, using "agent": "{agent_slot}" as the protocol slot '
            "identifier. Record exactly one justified mark per candidate from both findings."
        )

    def validate(path: Path) -> list[str]:
        data = load_turn(path)
        errors = validate_turn_output(data, expected_repo=repo)
        if errors:
            return errors
        marks = [
            CandidateKey(mark["source_agent"], mark["candidate_index"]) for mark in data["marks"]
        ]
        if (
            data["agent"] != agent_slot
            or data["turn"] != turn
            or len(marks) != len(expected_marks)
            or set(marks) != expected_marks
        ):
            return ["slot, turn or mark coverage mismatch"]
        return []

    return run_review_artifact_backup(
        repo=repo,
        phase="round2",
        workspace_root=workspace_root,
        repo_path=repo_path,
        source_commit=source_commit,
        out_path=out_path,
        log_file=log_file,
        timeout=timeout,
        prepare=prepare,
        validate=validate,
        prior_receipts=tuple(
            log_file.parent.glob(f"{agent_slot}-turn-{turn}-attempt-*.log.backup-*.json")
        ),
    )


# ---------------------------------------------------------------------------
# Per-turn orchestration
# ---------------------------------------------------------------------------


def run_one_turn(
    *,
    repo: str,
    turn: int,
    output_dir: Path,
    repo_path: Path,
    workspace_root: Path,
    agents: dict[str, Path],
    additional_dirs: list[Path],
    timeout: int,
    retries: int,
    dry_run: bool,
    log_dir: Path,
) -> dict[str, AgentTurnResult]:
    """Spawn both agents in parallel for one turn (or reuse existing outputs)."""
    results: dict[str, AgentTurnResult] = {}
    prior_turn_paths = sorted(
        path
        for path in (output_dir / "round2" / safe_repo_name(repo)).glob("turn-*/*.json")
        if (
            path.name in {f"{agent}.json" for agent in agents}
            and "turn-" in path.parts[-2]
            and int(path.parts[-2].rsplit("-", 1)[-1]) < turn
        )
    )

    def task(agent_label: str) -> AgentTurnResult:
        agent_other = next(other for other in agents if other != agent_label)
        out_path = round2_turn_path(output_dir, repo, turn, agent_label)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        expected_manifest, manifest_error = round2_input_manifest(
            repo=repo,
            turn=turn,
            agent=agent_label,
            round1_paths=agents,
            prior_turn_paths=prior_turn_paths,
        )
        if expected_manifest is None:
            return AgentTurnResult(
                agent=agent_label,
                turn=turn,
                output_path=out_path,
                succeeded=False,
                spawned=False,
                error=manifest_error,
            )
        if out_path.is_file():
            reusable, reuse_error = reusable_turn_output(
                out_path=out_path,
                expected_manifest=expected_manifest,
            )
            if reusable:
                return AgentTurnResult(
                    agent=agent_label,
                    turn=turn,
                    output_path=out_path,
                    succeeded=True,
                    spawned=False,
                )
            if dry_run:
                return AgentTurnResult(
                    agent=agent_label,
                    turn=turn,
                    output_path=out_path,
                    succeeded=False,
                    spawned=False,
                    error=f"dry-run: existing turn output is not reusable: {reuse_error}",
                )
            preserve_error = preserve_stale_turn_output(
                output_dir=output_dir,
                repo=repo,
                out_path=out_path,
            )
            if preserve_error:
                return AgentTurnResult(
                    agent=agent_label,
                    turn=turn,
                    output_path=out_path,
                    succeeded=False,
                    spawned=False,
                    error=preserve_error,
                )
        if dry_run:
            return AgentTurnResult(
                agent=agent_label,
                turn=turn,
                output_path=out_path,
                succeeded=False,
                spawned=False,
                error="dry-run: turn output absent and agent spawn skipped",
            )
        prompt = build_prompt(
            repo=repo,
            turn=turn,
            my_agent=agent_label,
            other_agent=agent_other,
            my_findings=agents[agent_label],
            other_findings=agents[agent_other],
            repo_path=repo_path,
            turn_output_path=out_path,
            prior_turn_paths=prior_turn_paths,
        )
        last_error = ""
        for attempt in range(1, retries + 2):
            log_file = log_dir / f"{agent_label}-turn-{turn}-attempt-{attempt}.log"
            execution: dict[str, Any] | None = None

            def capacity_backup(
                manifest: dict[str, Any] = expected_manifest,
                attempt_log: Path = log_file,
            ) -> bool:
                nonlocal execution
                execution = run_capacity_backup(
                    repo=repo,
                    turn=turn,
                    agent_slot=agent_label,
                    workspace_root=workspace_root,
                    repo_path=repo_path,
                    round1_paths=agents,
                    prior_turn_paths=prior_turn_paths,
                    source_commit=manifest["round1"][agent_label]["source_commit"],
                    out_path=out_path,
                    log_file=attempt_log,
                    timeout=timeout,
                )
                return execution is not None

            ok, info = invoke_agent(
                agent_label,
                prompt,
                cwd=workspace_root,
                additional_dirs=additional_dirs,
                log_file=log_file,
                timeout=timeout,
                progress_files=(out_path,),
                **({"capacity_backup": capacity_backup} if agent_label == "claude" else {}),
            )
            if ok and out_path.is_file():
                current_manifest, current_manifest_error = round2_input_manifest(
                    repo=repo,
                    turn=turn,
                    agent=agent_label,
                    round1_paths=agents,
                    prior_turn_paths=prior_turn_paths,
                )
                if current_manifest is None:
                    last_error = current_manifest_error
                    preserve_error = preserve_stale_turn_output(
                        output_dir=output_dir,
                        repo=repo,
                        out_path=out_path,
                    )
                    if preserve_error:
                        last_error = preserve_error
                        break
                    continue
                if current_manifest != expected_manifest:
                    last_error = "round-1/protocol inputs changed while agent was running"
                    preserve_error = preserve_stale_turn_output(
                        output_dir=output_dir,
                        repo=repo,
                        out_path=out_path,
                    )
                    if preserve_error:
                        last_error = preserve_error
                        break
                    expected_manifest = current_manifest
                    continue
                try:
                    write_turn_input_manifest(
                        out_path=out_path,
                        input_manifest=current_manifest,
                        execution=execution,
                    )
                except OSError as exc:
                    last_error = f"cannot write round-2 input manifest: {exc}"
                    continue
                return AgentTurnResult(
                    agent=agent_label,
                    turn=turn,
                    output_path=out_path,
                    succeeded=True,
                    spawned=True,
                )
            last_error = info if not ok else f"agent did not write {out_path}"
            time.sleep(2)
        return AgentTurnResult(
            agent=agent_label,
            turn=turn,
            output_path=out_path,
            succeeded=False,
            spawned=True,
            error=last_error,
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(agents)) as executor:
        futures = {executor.submit(task, label): label for label in agents}
        for future in concurrent.futures.as_completed(futures):
            label = futures[future]
            results[label] = future.result()

    # A peer may retry against changed inputs after an earlier worker has already
    # returned success. Validate every consumed receipt against one shared final
    # generation, rather than allowing independent successful worker generations.
    shared_agent = next(iter(agents))
    shared_manifest, shared_error = round2_input_manifest(
        repo=repo,
        turn=turn,
        agent=shared_agent,
        round1_paths=agents,
        prior_turn_paths=prior_turn_paths,
    )
    binding_errors: dict[str, str] = {}
    for label, result in results.items():
        if not result.succeeded:
            continue
        if shared_manifest is None:
            binding_errors[label] = shared_error
            continue
        reusable, error = reusable_turn_output(
            out_path=result.output_path,
            expected_manifest={**shared_manifest, "agent": label},
        )
        if not reusable:
            binding_errors[label] = error
    final_manifest, final_error = round2_input_manifest(
        repo=repo,
        turn=turn,
        agent=shared_agent,
        round1_paths=agents,
        prior_turn_paths=prior_turn_paths,
    )
    if final_manifest is None or final_manifest != shared_manifest:
        for label, result in results.items():
            if result.succeeded:
                binding_errors[label] = final_error or "inputs changed during pair validation"
    for label, error in binding_errors.items():
        result = results[label]
        result.succeeded = False
        result.error = f"pair input binding: {error}"
        if not dry_run:
            preserve_error = preserve_stale_turn_output(
                output_dir=output_dir,
                repo=repo,
                out_path=result.output_path,
            )
            if preserve_error:
                result.error += f"; {preserve_error}"
    return results


# ---------------------------------------------------------------------------
# Validation + convergence computation
# ---------------------------------------------------------------------------


def load_turn(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_or_die(turn_data: dict[str, Any], path: Path, expected_repo: str) -> None:
    errors = validate_turn_output(turn_data, expected_repo=expected_repo)
    if errors:
        formatted = "\n".join(f"  - {e}" for e in errors)
        raise SystemExit(f"Turn output {path} failed schema validation:\n{formatted}")


def index_round1_candidates(
    round1_paths: dict[str, Path],
) -> dict[CandidateKey, dict[str, Any]]:
    """Build a map of (source_agent, candidate_index) -> round-1 candidate dict."""
    index: dict[CandidateKey, dict[str, Any]] = {}
    for agent, path in round1_paths.items():
        data = json.loads(path.read_text(encoding="utf-8"))
        for i, candidate in enumerate(data.get("candidates") or [], start=1):
            if isinstance(candidate, dict):
                index[CandidateKey(agent, i)] = candidate
    return index


def collect_marks_per_candidate(
    turn_outputs: list[dict[str, Any]],
) -> dict[CandidateKey, list[dict[str, Any]]]:
    """Group all marks across all turns by the candidate they target."""
    by_candidate: dict[CandidateKey, list[dict[str, Any]]] = {}
    for turn_out in turn_outputs:
        for mark in turn_out.get("marks", []) or []:
            key = CandidateKey(mark["source_agent"], int(mark["candidate_index"]))
            by_candidate.setdefault(key, []).append(
                {
                    "from_agent": turn_out["agent"],
                    "turn": int(turn_out["turn"]),
                    "mark": mark["mark"],
                    "reason": mark.get("reason", ""),
                    "merge_proposal": mark.get("merge_proposal"),
                    "revision_proposal": mark.get("revision_proposal"),
                }
            )
    return by_candidate


def compute_convergence(
    candidate_keys: list[CandidateKey],
    marks_by_candidate: dict[CandidateKey, list[dict[str, Any]]],
    expected_marker_agents: set[str],
) -> dict[CandidateKey, CandidateResolution]:
    """Decide each candidate's negotiation state from the latest marks.

    A candidate is resolved when all expected agents have marked it AND the
    marks combine to a defined outcome:
      - both `agree-keep` (or `agree-merge` with compatible proposals) → converged
      - both `disagree-drop` → dropped
      - mixed → pending (carries to next turn)

    The latest mark from each agent (highest turn) is what counts.

    **Implicit source-agent endorsement**: a candidate's source agent has
    already declared "this is a real gap" by submitting it in round 1. If
    that agent never issues an explicit turn-N mark on its own candidate,
    we treat its submission as an implicit `agree-keep` at turn 0. Without
    this, the common case (agent A submits, agent B agree-keeps in turn 1,
    agent A doesn't bother to re-affirm) gets stuck in `pending` forever
    and ends up `deadlocked` — even though both agents endorse it.
    Surfaced 2026-05-13 by 2 candidates in attempt-9 (TPP + Inv-Man-Intake)
    that were real, fully-traced gaps misclassified as deadlocked.

    If the source agent issues a real later-turn mark (e.g., revises or
    drops their own candidate), the latest-turn rule preserves that —
    the implicit turn-0 mark is overridden by the explicit one.
    """
    resolutions: dict[CandidateKey, CandidateResolution] = {}
    for key in candidate_keys:
        history = marks_by_candidate.get(key, [])
        latest_per_agent: dict[str, dict[str, Any]] = {}
        for entry in history:
            existing = latest_per_agent.get(entry["from_agent"])
            if existing is None or entry["turn"] > existing["turn"]:
                latest_per_agent[entry["from_agent"]] = entry

        # Inject the implicit source-agent agree-keep iff the source agent
        # hasn't issued any explicit mark. Turn 0 < any real turn, so an
        # explicit later-turn mark from the source agent always wins.
        if key.source_agent and key.source_agent not in latest_per_agent:
            latest_per_agent[key.source_agent] = {
                "from_agent": key.source_agent,
                "turn": 0,
                "mark": "agree-keep",
                "reason": (
                    "(implicit) candidate was sourced by this agent in round 1; "
                    "submission counts as an agree-keep until explicitly revised."
                ),
                "merge_proposal": None,
                "revision_proposal": None,
            }

        missing = expected_marker_agents - set(latest_per_agent.keys())
        if missing:
            resolutions[key] = CandidateResolution(key=key, status="pending", marks_history=history)
            continue

        marks = {a: entry["mark"] for a, entry in latest_per_agent.items()}
        unique = set(marks.values())

        if unique == {"agree-keep"}:
            resolutions[key] = CandidateResolution(
                key=key, status="converged-keep", marks_history=history
            )
        elif unique == {"agree-merge"}:
            # Both sides proposed merges; converged-merge with combined framing.
            merge_a = next(
                e["merge_proposal"] for e in latest_per_agent.values() if e.get("merge_proposal")
            )
            resolutions[key] = CandidateResolution(
                key=key,
                status="converged-merge",
                marks_history=history,
                merge_proposal=merge_a,
            )
        elif unique <= {"agree-keep", "agree-merge"}:
            # One agent agrees-keep, the other proposes merge — accept the merge framing.
            merge_proposal = next(
                (e["merge_proposal"] for e in latest_per_agent.values() if e.get("merge_proposal")),
                None,
            )
            resolutions[key] = CandidateResolution(
                key=key,
                status="converged-merge",
                marks_history=history,
                merge_proposal=merge_proposal,
            )
        elif unique == {"disagree-drop"}:
            reason = "; ".join(
                str(e.get("reason", "")).strip()
                for e in latest_per_agent.values()
                if e.get("reason")
            )
            resolutions[key] = CandidateResolution(
                key=key,
                status="converged-drop",
                marks_history=history,
                drop_reason=reason or "Both agents agreed to drop.",
            )
        else:
            resolutions[key] = CandidateResolution(key=key, status="pending", marks_history=history)
    return resolutions


# ---------------------------------------------------------------------------
# Meta-candidate convergence
# ---------------------------------------------------------------------------


def meta_proposals(turn_outputs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Return {agent: latest_meta_proposal} across all turns (latest by turn)."""
    latest: dict[str, dict[str, Any]] = {}
    for turn_out in turn_outputs:
        meta = turn_out.get("meta_candidate_proposal") or {}
        if not isinstance(meta, dict):
            continue
        agent = turn_out["agent"]
        existing = latest.get(agent)
        if existing is None or turn_out["turn"] > existing.get("__turn", 0):
            entry = dict(meta)
            entry["__turn"] = turn_out["turn"]
            latest[agent] = entry
    return latest


def supporting_set(meta: dict[str, Any]) -> set[tuple[str, int]]:
    items = meta.get("supporting_candidate_indexes") or []
    out: set[tuple[str, int]] = set()
    for item in items:
        if isinstance(item, dict):
            agent = str(item.get("agent", ""))
            idx = item.get("candidate_index")
            if agent and isinstance(idx, int):
                out.add((agent, idx))
    return out


def converge_meta(
    meta_by_agent: dict[str, dict[str, Any]],
    expected_marker_agents: set[str],
) -> tuple[dict[str, Any] | None, str]:
    """Return (converged_meta, status_label).

    Status values:
      - "converged"   : both agents proposed compatible meta-candidates.
      - "single-side" : only one agent proposed (no rejection).
      - "deadlocked"  : agents disagree on whether a pattern exists.
      - "absent"      : neither agent proposed.

    Compatibility = supporting-set overlap ≥ META_PATTERN_OVERLAP_FLOOR of the
    smaller set.
    """
    proposing = {
        agent: meta for agent, meta in meta_by_agent.items() if meta.get("proposed") is True
    }
    if not proposing:
        return None, "absent"
    if expected_marker_agents - set(meta_by_agent.keys()):
        return None, "single-side"
    rejecting = [agent for agent, meta in meta_by_agent.items() if meta.get("proposed") is False]
    if proposing and rejecting:
        # Deadlocked: one (or more) agent proposed a meta-candidate; one (or
        # more) explicitly rejected. Per the protocol, surface the rejected
        # meta to the human packet rather than silently dropping it. Returning
        # the proposing-side proposal lets the synthesizer record it in the
        # converged.json under deadlocked_meta with both agents' positions.
        only = next(iter(proposing.values()))
        only["__rejected_by"] = list(rejecting)
        return only, "deadlocked"
    if len(proposing) == 1:
        only = next(iter(proposing.values()))
        return only, "single-side"

    # Both agents proposed. Check supporting-set compatibility.
    sets = {agent: supporting_set(meta) for agent, meta in proposing.items()}
    sizes = sorted((len(s) for s in sets.values()), reverse=True)
    union = set().union(*sets.values())
    intersection = set.intersection(*sets.values())
    if not sizes or sizes[-1] == 0:
        return None, "deadlocked"
    overlap = len(intersection) / sizes[-1]
    if overlap < META_PATTERN_OVERLAP_FLOOR:
        return None, "deadlocked"

    # Compatible. Pick the proposal with the longer pattern + more tasks; it's
    # the more concrete one. Preserve the alternative title in the merged meta.
    def proposal_score(meta: dict[str, Any]) -> int:
        pattern_len = len(str(meta.get("pattern", "")))
        task_count = len(meta.get("tasks", []) or [])
        accept_count = len(meta.get("acceptance_criteria", []) or [])
        return pattern_len + task_count * 30 + accept_count * 30

    primary_agent, primary = max(proposing.items(), key=lambda kv: proposal_score(kv[1]))
    alternative_titles = [
        {"agent": a, "title": m.get("title", "")}
        for a, m in proposing.items()
        if a != primary_agent
    ]
    merged = dict(primary)
    merged.pop("__turn", None)
    merged["compatible_alternative_proposals"] = alternative_titles
    merged["primary_source_agent"] = primary_agent
    merged["supporting_candidate_indexes"] = [
        {"agent": agent, "candidate_index": idx} for agent, idx in sorted(union)
    ]
    return merged, "converged"


# ---------------------------------------------------------------------------
# Synthesis
# ---------------------------------------------------------------------------


def candidate_for_resolution(
    resolution: CandidateResolution,
    round1_index: dict[CandidateKey, dict[str, Any]],
) -> dict[str, Any]:
    base = round1_index.get(resolution.key)
    if base is None:
        # Should not happen — every key comes from a round-1 finding.
        raise SystemExit(f"BUG: round-1 candidate {resolution.key} missing from index")
    cand = dict(base)
    cand["scope"] = "fix"
    cand["origin"] = {
        "source_agent": resolution.key.source_agent,
        "round1_index": resolution.key.candidate_index,
        "merged_from": None,
    }
    if resolution.status == "converged-merge" and resolution.merge_proposal:
        # Apply the merge proposal on top of the base — preserves design refs
        # etc. while letting the merged framing override title/gap/etc.
        cand.update({k: v for k, v in resolution.merge_proposal.items() if v is not None})
        cand["origin"]["merged_from"] = [resolution.merge_proposal.get("source", "")]
    return cand


def meta_to_candidate(
    meta: dict[str, Any],
    primary_agent: str,
    round1_index: dict[CandidateKey, dict[str, Any]],
) -> dict[str, Any]:
    """Convert a round-2 meta proposal into a converged candidate dict.

    The meta-candidate inherits design/implementation/test refs from the
    supporting per-instance candidates so the auto-derived evidence trace has
    non-empty ref lists; without that the quality gate's
    `review_evidence_trace_errors` check fails on missing refs.
    """
    merged_from = [{"agent": primary_agent, "turn": 1}]
    for alt in meta.get("compatible_alternative_proposals", []) or []:
        merged_from.append({"agent": alt.get("agent", ""), "turn": 1})

    def _union_refs(field: str) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for ref in meta.get("supporting_candidate_indexes") or []:
            if not isinstance(ref, dict):
                continue
            key = CandidateKey(str(ref.get("agent", "")), int(ref.get("candidate_index", 0)))
            base = round1_index.get(key) or {}
            for value in base.get(field) or []:
                value_str = str(value)
                if value_str and value_str not in seen:
                    seen.add(value_str)
                    out.append(value_str)
        return out

    return {
        "title": meta.get("title", ""),
        "gap": meta.get("pattern", ""),
        "current_state": meta.get("rationale", ""),
        "required_change": (
            "Enumerate every site matching the pattern, classify each, file "
            "follow-up issues for non-converged instances, and add a regression-"
            "prevention gate."
        ),
        "design_refs": _union_refs("design_refs"),
        "implementation_refs": _union_refs("implementation_refs"),
        "test_refs": _union_refs("test_refs"),
        "acceptance_criteria": list(meta.get("acceptance_criteria") or []),
        "non_goals": list(meta.get("non_goals") or []),
        "tasks": list(meta.get("tasks") or []),
        "priority": meta.get("priority", "normal"),
        "confidence": meta.get("confidence", "medium"),
        "scope": "audit",
        "origin": {
            "source_agent": "merged",
            "round1_index": None,
            "merged_from": merged_from,
        },
        "supporting_per_instance_candidates": [
            {"agent": ref["agent"], "candidate_index": ref["candidate_index"]}
            for ref in meta.get("supporting_candidate_indexes") or []
            if isinstance(ref, dict)
        ],
        "compatible_alternative_proposals": list(
            meta.get("compatible_alternative_proposals") or []
        ),
    }


def _collect_no_new_work_justifications(
    round1_paths: dict[str, Path],
) -> list[dict[str, str]]:
    """Read each round-1 finding's `no_new_work_justification` for packet display.

    Returns a list of {agent, justification} dicts (empty string when absent).
    Only meaningful when round-1 produced 0 candidates on at least one side.
    """
    out: list[dict[str, str]] = []
    for agent, path in round1_paths.items():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        justification = str(data.get("no_new_work_justification") or "").strip()
        out.append(
            {
                "agent": agent,
                "candidate_count": len(data.get("candidates") or []),
                "justification": justification,
            }
        )
    return out


def synthesize_converged(
    *,
    repo: str,
    output_dir: Path,
    round1_paths: dict[str, Path],
    turn_outputs: list[dict[str, Any]],
    turns_completed: int,
    final_resolutions: dict[CandidateKey, CandidateResolution],
    meta_proposal: dict[str, Any] | None,
    meta_status: str,
    deadlocked_reason_max_turns_exhausted: bool,
) -> dict[str, Any]:
    round1_index = index_round1_candidates(round1_paths)

    converged_candidates: list[dict[str, Any]] = []
    deadlocked_candidates: list[dict[str, Any]] = []
    dropped_candidates: list[dict[str, Any]] = []

    # Track merge-proposal titles we've already emitted so that paired
    # agree-merge marks (Codex C2 + Claude C2 → same gap) collapse to one
    # converged entry, not two duplicates. Iteration 3 (Inv-Man-Intake)
    # surfaced this — the design intent of agree-merge is "the two round-1
    # candidates describe the same gap; ship one merged result."
    merge_title_to_index: dict[str, int] = {}

    for key, resolution in final_resolutions.items():
        if resolution.status in ("converged-keep", "converged-merge"):
            cand = candidate_for_resolution(resolution, round1_index)
            if resolution.status == "converged-merge":
                merge_title = (
                    str(resolution.merge_proposal.get("title") or "").strip()
                    if resolution.merge_proposal
                    else ""
                )
                if merge_title and merge_title in merge_title_to_index:
                    # Same merge target as a prior resolution — fold this
                    # round-1 source into the existing entry's merged_from list
                    # and skip emitting a duplicate.
                    existing = converged_candidates[merge_title_to_index[merge_title]]
                    merged_from = existing["origin"].get("merged_from") or []
                    if not isinstance(merged_from, list):
                        merged_from = [merged_from]
                    addition = {
                        "agent": key.source_agent,
                        "round1_index": key.candidate_index,
                    }
                    if addition not in merged_from:
                        merged_from.append(addition)
                    existing["origin"]["merged_from"] = merged_from
                    continue
                if merge_title:
                    merge_title_to_index[merge_title] = len(converged_candidates)
                cand["origin"]["merged_from"] = [
                    {
                        "agent": key.source_agent,
                        "round1_index": key.candidate_index,
                    }
                ]
            converged_candidates.append(cand)
        elif resolution.status == "converged-drop":
            base = round1_index[key]
            dropped_candidates.append(
                {
                    "title": base.get("title", ""),
                    "source_agent": key.source_agent,
                    "round1_index": key.candidate_index,
                    "drop_reason": resolution.drop_reason,
                }
            )
        else:  # pending — became deadlocked because we ran out of turns
            base = round1_index[key]
            deadlocked_candidates.append(
                {
                    "title": base.get("title", ""),
                    "source_agent": key.source_agent,
                    "round1_index": key.candidate_index,
                    "marks_history": resolution.marks_history,
                }
            )

    meta_candidate: dict[str, Any] | None = None
    deadlocked_meta: dict[str, Any] | None = None
    if meta_proposal is not None and meta_status in ("converged", "single-side"):
        primary_agent = meta_proposal.get("primary_source_agent") or next(
            (
                tout["agent"]
                for tout in turn_outputs
                if (tout.get("meta_candidate_proposal") or {}).get("proposed") is True
            ),
            "merged",
        )
        meta_candidate = meta_to_candidate(meta_proposal, primary_agent, round1_index)
    elif meta_proposal is not None and meta_status == "deadlocked":
        # One agent proposed, the other rejected. Surface the proposal to the
        # human packet as a deadlocked meta-candidate so the human can break
        # the tie rather than the rejected proposal getting silently dropped.
        proposing_agent = next(
            (
                tout["agent"]
                for tout in turn_outputs
                if (tout.get("meta_candidate_proposal") or {}).get("proposed") is True
            ),
            "unknown",
        )
        rejecting_agents = list(meta_proposal.get("__rejected_by", []) or [])
        rejection_reasons: dict[str, str] = {}
        for tout in turn_outputs:
            mp = tout.get("meta_candidate_proposal") or {}
            if mp.get("proposed") is False:
                rejection_reasons[tout["agent"]] = str(
                    mp.get("rationale", "") or mp.get("reason", "") or "no rationale recorded"
                )
        deadlocked_meta = {
            "proposed_by": proposing_agent,
            "rejected_by": rejecting_agents,
            "rejection_reasons": rejection_reasons,
            "title": meta_proposal.get("title", ""),
            "pattern": meta_proposal.get("pattern", ""),
            "rationale": meta_proposal.get("rationale", ""),
            "supporting_candidate_indexes": list(
                meta_proposal.get("supporting_candidate_indexes") or []
            ),
            "priority": meta_proposal.get("priority", "low"),
            "confidence": meta_proposal.get("confidence", "low"),
        }

    return {
        "schema_version": "v1",
        "repo": repo,
        "turns_completed": turns_completed,
        "round1_sources": [
            {
                "agent": agent,
                "path": str(path.resolve()),
                "candidate_count": len(
                    json.loads(path.read_text(encoding="utf-8")).get("candidates") or []
                ),
            }
            for agent, path in round1_paths.items()
        ],
        "converged_candidates": converged_candidates,
        "deadlocked_candidates": deadlocked_candidates,
        "dropped_candidates": dropped_candidates,
        "meta_candidate": meta_candidate,
        "meta_status": meta_status,
        "deadlocked_meta": deadlocked_meta,
        # When both round-1 sides produced 0 candidates, both agents wrote a
        # `no_new_work_justification` arguing the active backlog is sufficient.
        # Carry both forward so the human packet can show them side-by-side
        # and the human can verify the justifications match the actual repo
        # state before accepting "no new work" as the cycle outcome.
        "no_new_work_justifications": _collect_no_new_work_justifications(round1_paths),
        "negotiation_log": [
            str(round2_turn_path(output_dir, repo, t["turn"], t["agent"]).resolve())
            for t in turn_outputs
        ],
        "synthesized_at": datetime.now(UTC).isoformat(),
    }


# ---------------------------------------------------------------------------
# Main runner
# ---------------------------------------------------------------------------


def run(args: argparse.Namespace) -> int:
    output_dir = Path(args.output_dir).resolve()
    repo = args.repo
    workspace_root, _excluded, registry_repos, _archive_paths = load_registry(Path(args.registry))
    repo_config = next((item for item in registry_repos if item.repo == repo), None)
    if repo_config is None:
        print(f"[round2] {repo}: repo is missing from registry", file=sys.stderr)
        return 2
    repo_path = (workspace_root / repo_config.local_path).resolve()
    if not repo_path.is_dir():
        print(f"[round2] {repo}: reviewed repo path is missing: {repo_path}", file=sys.stderr)
        return 2
    requested_agents = tuple(a.strip() for a in args.agents.split(",") if a.strip())
    if len(requested_agents) != 2:
        raise SystemExit("--agents must list exactly two labels (e.g. codex,claude)")

    round1_paths = resolve_negotiation_agents(output_dir, repo, requested_agents)
    source_error = validate_reviewed_source_commit(repo_path, round1_paths)
    if source_error:
        print(f"[round2] {repo}: {source_error}", file=sys.stderr)
        return 2
    expected_marker_agents = set(round1_paths.keys())
    print(
        f"[round2] {repo}: round-1 findings resolved → "
        + ", ".join(f"{k}={v}" for k, v in round1_paths.items())
    )

    log_dir = output_dir / "round2" / safe_repo_name(repo) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    additional_dirs = sorted(
        {
            output_dir,
            repo_path,
            WORKFLOWS_STEWARD,
            *(p.parent.parent.parent.parent for p in round1_paths.values()),
        }
    )

    turn_outputs: list[dict[str, Any]] = []
    candidate_keys = list(index_round1_candidates(round1_paths).keys())
    final_resolutions: dict[CandidateKey, CandidateResolution] = {}
    turns_completed = 0
    fully_converged = False
    meta_status = "absent"
    meta_proposal: dict[str, Any] | None = None

    # When both round-1 sides produced 0 candidates, round-2 has nothing to
    # negotiate: no marks to record, no meta possible (the schema requires
    # ≥2 supporting candidates). Short-circuit to direct synthesis with
    # converged_candidates=[] and both agents' no_new_work_justifications
    # carried forward to the human packet via deadlocked-meta-style records.
    if not candidate_keys:
        print(f"[round2] {repo}: both round-1 findings empty — skipping negotiation")
        fully_converged = True
        # No marks, no meta — synthesize a convergence record that carries the
        # round-1 justifications through to the human packet.
        turns_completed = 0
        meta_status = "absent"
        meta_proposal = None
        # Fall through to synthesis with empty resolutions / turn_outputs.
        turn_outputs = []
        final_resolutions = {}

    for turn in range(1, args.max_turns + 1) if candidate_keys else ():
        print(f"[round2] {repo}: turn {turn} starting")
        turn_results = run_one_turn(
            repo=repo,
            turn=turn,
            output_dir=output_dir,
            repo_path=repo_path,
            workspace_root=workspace_root,
            agents=round1_paths,
            additional_dirs=additional_dirs,
            timeout=args.turn_timeout,
            retries=args.retries,
            dry_run=args.dry_run,
            log_dir=log_dir,
        )
        for label, result in turn_results.items():
            status = "succeeded" if result.succeeded else f"failed: {result.error}"
            spawned = "spawned" if result.spawned else "reused"
            print(f"[round2] {repo}: turn {turn} {label} → {status} ({spawned})")
        if not all(r.succeeded for r in turn_results.values()):
            failures = [
                f"{label}: {r.error}" for label, r in turn_results.items() if not r.succeeded
            ]
            print(
                f"[round2] {repo}: turn {turn} aborted — " + "; ".join(failures),
                file=sys.stderr,
            )
            if args.dry_run:
                # A dry-run may inspect only runner-attested matching outputs.
                # In particular, it must not synthesize a result from an old
                # turn after round-1 or protocol inputs changed.
                return 2
            return 2

        turns_completed = turn
        # Load + validate
        for label in round1_paths:
            path = round2_turn_path(output_dir, repo, turn, label)
            data = load_turn(path)
            validate_or_die(data, path, expected_repo=repo)
            turn_outputs.append(data)

        marks_by_candidate = collect_marks_per_candidate(turn_outputs)
        final_resolutions = compute_convergence(
            candidate_keys, marks_by_candidate, expected_marker_agents
        )
        meta_by_agent = meta_proposals(turn_outputs)
        meta_proposal, meta_status = converge_meta(meta_by_agent, expected_marker_agents)

        pending = [r for r in final_resolutions.values() if r.status == "pending"]
        meta_pending = meta_status not in ("converged", "absent", "deadlocked", "single-side")
        if not pending and not meta_pending:
            print(
                f"[round2] {repo}: fully converged after turn {turn} "
                f"({len(final_resolutions)} candidates, meta_status={meta_status})"
            )
            fully_converged = True
            break
        print(
            f"[round2] {repo}: after turn {turn}, {len(pending)} pending, meta_status={meta_status}"
        )

    converged = synthesize_converged(
        repo=repo,
        output_dir=output_dir,
        round1_paths=round1_paths,
        turn_outputs=turn_outputs,
        turns_completed=turns_completed,
        final_resolutions=final_resolutions,
        meta_proposal=meta_proposal,
        meta_status=meta_status,
        deadlocked_reason_max_turns_exhausted=not fully_converged,
    )
    errors = validate_converged_set(converged, expected_repo=repo)
    if errors:
        formatted = "\n".join(f"  - {e}" for e in errors)
        print(
            f"[round2] {repo}: synthesized converged set failed validation:\n{formatted}",
            file=sys.stderr,
        )
        return 3

    converged_path = round2_converged_path(output_dir, repo)
    converged_path.parent.mkdir(parents=True, exist_ok=True)
    converged_path.write_text(json.dumps(converged, indent=2) + "\n", encoding="utf-8")

    # Repo-scoped state update — never touches global state. If anything goes
    # wrong with this repo, remediation work stays inside its directory.
    if not args.dry_run:
        state = load_state(output_dir, repo)
        attempt = begin_attempt(state, phase="round-2", agent="runner")
        finish_attempt(
            state,
            attempt,
            succeeded=True,
            notes=(
                f"turns={turns_completed} converged={len(converged['converged_candidates'])} "
                f"deadlocked={len(converged['deadlocked_candidates'])} "
                f"meta={'present' if converged['meta_candidate'] else 'absent'}"
            ),
        )
        record_round2_converged(state, converged_path)
        # A deadlocked meta is still a human-resolution case — surface it as
        # round2-deadlocked even when converged_candidates is clean.
        if converged["deadlocked_candidates"] or converged.get("deadlocked_meta"):
            transition(state, status="round2-deadlocked")
        else:
            transition(state, status="round2-converged")
        save_state(output_dir, state)

    print(
        f"[round2] {repo}: wrote {converged_path} "
        f"(turns={turns_completed}, "
        f"converged={len(converged['converged_candidates'])}, "
        f"deadlocked={len(converged['deadlocked_candidates'])}, "
        f"dropped={len(converged['dropped_candidates'])}, "
        f"meta={'present' if converged['meta_candidate'] else 'none'})"
    )
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="owner/name of the repo")
    parser.add_argument(
        "--output-dir",
        required=True,
        help="evaluator output directory containing round1/ and round2/ subtrees",
    )
    parser.add_argument(
        "--registry",
        default=str(WORKFLOWS_STEWARD / "config/repo_review_registry.json"),
        help="registry used to resolve the exact local checkout",
    )
    parser.add_argument(
        "--agents",
        default=",".join(DEFAULT_AGENTS),
        help=f"Comma-separated agent labels (default: {','.join(DEFAULT_AGENTS)})",
    )
    parser.add_argument(
        "--max-turns",
        type=int,
        default=DEFAULT_MAX_TURNS,
        help=f"Maximum negotiation turns (default {DEFAULT_MAX_TURNS})",
    )
    parser.add_argument(
        "--turn-timeout",
        type=int,
        default=DEFAULT_TURN_TIMEOUT_SECONDS,
        help=f"Per-agent per-turn timeout, seconds (default {DEFAULT_TURN_TIMEOUT_SECONDS})",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=DEFAULT_RETRIES,
        help=f"Retries per (agent, turn) on failure (default {DEFAULT_RETRIES})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Synthesize converged.json from existing turn outputs only; never spawn agents.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
