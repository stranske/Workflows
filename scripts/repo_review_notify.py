#!/usr/bin/env python3
"""Surface the weekly repo-review cycle's outcome to the human reviewer.

The cron writes the packet + queue, but does NOT auto-upload — humans must
review the packet, optionally update `config/repo_review_feedback.json`, then
run `upload_repo_review_issues.py --apply`. Without an active reminder, the
packet sits unread.

This helper produces two surfaces:

A. macOS user notification (osascript "display notification") with a one-line
   summary the moment the cycle ends. Lands in Notification Center; visible
   if the user is at their desk.

B. Persistent desktop file at `~/Desktop/REPO-REVIEW-ACTION-NEEDED.md`. Stays
   until the user deletes it (typically after running --apply). Survives any
   away period, can't be missed when the user opens their desk.

Both surfaces highlight agreed candidates awaiting a decision and issues ready
to upload. The desktop file includes the packet path and the commands to run,
and is overwritten each weekly cycle.

Usage (from coordinator or manually):

    python scripts/repo_review_notify.py \
        --output-dir docs/reports/repo-review \
        --queue docs/reports/repo-review/approved-issue-queue.json
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

try:
    from scripts import product_user_session as _product_user_session
    from scripts.repo_review_publication.issue_quality import issue_title_match_key
except ModuleNotFoundError:  # pragma: no cover - supports direct script execution.
    import product_user_session as _product_user_session  # type: ignore[no-redef]
    from repo_review_publication.issue_quality import issue_title_match_key

DESKTOP_FILENAME = "REPO-REVIEW-ACTION-NEEDED.md"
UNREADABLE_CONVERGED_STATUS = "could_not_read"
PRODUCT_SESSIONS_NOT_RECORDED = "product sessions: not recorded"
USER_REVIEW_REPORT_MAX_AGE_SECONDS = 48 * 3600
USER_REVIEW_VERDICT_MEANINGS: dict[str, str] = {
    "PASS": "may be widened to all product changes",
    "STOP": (
        "the rule in #6171 says: switch off with USER_REVIEW_ENABLED=false; "
        "nothing does this by itself"
    ),
    "HOLD": "stays as it is",
}


def product_sessions_summary_line(
    output_dir: Path,
    workflows_steward_root: Path | None = None,
) -> str:
    """Return the last line of product user session ``report``, or not-recorded notice."""
    state_path = output_dir / "product-sessions.json"
    if not state_path.is_file():
        return PRODUCT_SESSIONS_NOT_RECORDED
    try:
        state = _product_user_session.load_state(state_path)
    except (OSError, ValueError, KeyError):
        return PRODUCT_SESSIONS_NOT_RECORDED
    if not state.get("attempts"):
        return PRODUCT_SESSIONS_NOT_RECORDED

    candidates: list[Path] = []
    if workflows_steward_root is not None:
        candidates.append(workflows_steward_root / "config" / "product_user_sessions.json")
    candidates.append(
        Path(__file__).resolve().parent.parent / "config" / "product_user_sessions.json"
    )
    config_path = next((p for p in candidates if p.is_file()), None)
    if config_path is None:
        return PRODUCT_SESSIONS_NOT_RECORDED
    try:
        config = _product_user_session.load_json(config_path)
        queues = _product_user_session.queues_from_state(state)
        report = _product_user_session.build_report(config, queues, issues_by_repo={}, state=state)
        lines = _product_user_session.format_report(report).splitlines()
    except (OSError, ValueError, KeyError):
        return PRODUCT_SESSIONS_NOT_RECORDED
    return lines[-1] if lines else PRODUCT_SESSIONS_NOT_RECORDED


def _approved_title_counts(queue: dict[str, Any] | None) -> Counter[tuple[str, str]]:
    counts: Counter[tuple[str, str]] = Counter()
    if not isinstance(queue, dict):
        return counts
    for field in ("issues", "held_approved_issues"):
        for item in queue.get(field, []) or []:
            if not isinstance(item, dict):
                continue
            repo = str(item.get("repo") or "").strip().lower()
            title = issue_title_match_key(str(item.get("title") or ""))
            if repo and title:
                counts[(repo, title)] += 1
    return counts


def summarize_undecided_candidates(
    output_dir: Path,
    queue: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Read `<output_dir>/round2/*/converged.json` and count undecided candidates.

    Counts `converged_candidates` per repository that are not already present
    in `queue["issues"]` (or `queue["held_approved_issues"]`).

    When `<output_dir>/round2` is missing, contains no `converged.json` files,
    or any file is missing or malformed, returns `status="could_not_read"`,
    `readable=False`, and `total=None` (never reports unreadable state as `0`).
    """
    round2_dir = output_dir / "round2"
    if not round2_dir.is_dir():
        return {
            "status": UNREADABLE_CONVERGED_STATUS,
            "readable": False,
            "total": None,
            "known_total": 0,
            "by_repo": {},
            "unreadable": [
                {
                    "repo": None,
                    "path": str(round2_dir),
                    "reason": "round2 directory missing",
                }
            ],
            "files_read": 0,
        }

    try:
        repo_dirs = sorted(
            p for p in round2_dir.iterdir() if p.is_dir() and not p.name.startswith(".")
        )
    except OSError as exc:
        return {
            "status": UNREADABLE_CONVERGED_STATUS,
            "readable": False,
            "total": None,
            "known_total": 0,
            "by_repo": {},
            "unreadable": [
                {
                    "repo": None,
                    "path": str(round2_dir),
                    "reason": f"cannot list round2 directory: {exc}",
                }
            ],
            "files_read": 0,
        }

    if not repo_dirs:
        return {
            "status": UNREADABLE_CONVERGED_STATUS,
            "readable": False,
            "total": None,
            "known_total": 0,
            "by_repo": {},
            "unreadable": [
                {
                    "repo": None,
                    "path": str(round2_dir),
                    "reason": "no round2/*/converged.json files found",
                }
            ],
            "files_read": 0,
        }

    approved_counts = _approved_title_counts(queue)
    by_repo: dict[str, int] = {}
    unreadable: list[dict[str, Any]] = []
    files_read = 0

    for repo_dir in repo_dirs:
        inferred_repo = repo_dir.name.replace("__", "/")
        converged_path = repo_dir / "converged.json"
        if not converged_path.is_file():
            unreadable.append(
                {
                    "repo": inferred_repo,
                    "path": str(converged_path),
                    "reason": "converged.json missing",
                }
            )
            continue

        try:
            raw_text = converged_path.read_text(encoding="utf-8")
            data = json.loads(raw_text)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            unreadable.append(
                {
                    "repo": inferred_repo,
                    "path": str(converged_path),
                    "reason": f"malformed or unreadable converged.json: {exc}",
                }
            )
            continue

        if not isinstance(data, dict):
            unreadable.append(
                {
                    "repo": inferred_repo,
                    "path": str(converged_path),
                    "reason": "converged.json root must be a JSON object",
                }
            )
            continue

        if "converged_candidates" not in data or not isinstance(
            data.get("converged_candidates"), list
        ):
            unreadable.append(
                {
                    "repo": str(data.get("repo") or inferred_repo),
                    "path": str(converged_path),
                    "reason": "converged_candidates must be a list",
                }
            )
            continue

        candidates = data["converged_candidates"]
        if any(not isinstance(candidate, dict) for candidate in candidates):
            unreadable.append(
                {
                    "repo": str(data.get("repo") or inferred_repo),
                    "path": str(converged_path),
                    "reason": "converged_candidates contains non-object entry",
                }
            )
            continue

        files_read += 1
        repo_name = str(data.get("repo") or "").strip() or inferred_repo
        repo_key = repo_name.lower()
        undecided_for_repo = 0
        for candidate in candidates:
            title_key = issue_title_match_key(str(candidate.get("title") or ""))
            if title_key and approved_counts[(repo_key, title_key)] > 0:
                approved_counts[(repo_key, title_key)] -= 1
                continue
            undecided_for_repo += 1

        if undecided_for_repo > 0:
            by_repo[repo_name] = by_repo.get(repo_name, 0) + undecided_for_repo

    known_total = sum(by_repo.values())
    if unreadable or files_read == 0:
        return {
            "status": UNREADABLE_CONVERGED_STATUS,
            "readable": False,
            "total": None,
            "known_total": known_total,
            "by_repo": by_repo,
            "unreadable": unreadable,
            "files_read": files_read,
        }

    return {
        "status": "ok",
        "readable": True,
        "total": known_total,
        "known_total": known_total,
        "by_repo": by_repo,
        "unreadable": [],
        "files_read": files_read,
    }


def _undecided_state(
    undecided_summary: dict[str, Any],
) -> tuple[bool, int | None, int, dict[str, int], list[dict[str, Any]], bool]:
    readable = bool(
        undecided_summary.get("readable", False)
        and undecided_summary.get("status") == "ok"
        and isinstance(undecided_summary.get("total"), int)
    )
    total = undecided_summary["total"] if readable else None
    by_repo = dict(undecided_summary.get("by_repo") or {})
    known_total = (
        total
        if readable and total is not None
        else int(undecided_summary.get("known_total", sum(by_repo.values())) or 0)
    )
    unreadable = list(undecided_summary.get("unreadable") or [])
    verified_zero = readable and total == 0
    return readable, total, known_total, by_repo, unreadable, verified_zero


def load_queue(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"issues": [], "skipped": []}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"issues": [], "skipped": []}


def summarize_queue(queue: dict[str, Any]) -> dict[str, Any]:
    issues = queue.get("issues", []) or []
    skipped = queue.get("skipped", []) or []
    by_repo: dict[str, int] = {}
    for issue in issues:
        repo = str(issue.get("repo", "?"))
        by_repo[repo] = by_repo.get(repo, 0) + 1
    return {
        "total": len(issues),
        "held_count": len(queue.get("held_approved_issues", []) or []),
        "scope_conflict_count": len(queue.get("approval_scope_conflicts", []) or []),
        "by_repo": by_repo,
        "skipped_count": len(skipped),
        "issue_titles": [str(i.get("title", "?"))[:80] for i in issues],
    }


def display_notification(title: str, subtitle: str, message: str) -> None:
    """Show a macOS user notification via osascript.

    Best-effort: failures are logged and ignored — notification is a courtesy
    surface, not a hard dependency.
    """
    if not shutil.which("osascript"):
        print("[notify] osascript not on PATH; skipping macOS notification", file=sys.stderr)
        return

    # Escape double quotes for AppleScript string
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace('"', '\\"')

    script = (
        f'display notification "{esc(message)}" '
        f'with title "{esc(title)}" '
        f'subtitle "{esc(subtitle)}" '
        f'sound name "Glass"'
    )
    try:
        subprocess.run(
            ["osascript", "-e", script],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"[notify] osascript failed: {exc}", file=sys.stderr)


def load_backlog_scan(path: Path | None) -> dict[str, Any]:
    """Load the backlog-scan.json output, or return empty if absent/malformed."""
    if path is None or not path.is_file():
        return {"items": []}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"items": []}


def format_auto_labeled_section(backlog: dict[str, Any]) -> str:
    """Return a brief info section listing items the cron auto-labeled this week.

    No action required from the user — this is FYI. The cron added the label
    (when --apply was passed); the opener will pick these up on its next pass.
    """
    items = backlog.get("auto_labeled", []) or []
    if not items:
        return ""
    apply_mode = backlog.get("apply_mode", False)
    note = (
        "These were auto-labeled by the cron (the opener will pick them up on its next pass)."
        if apply_mode
        else "These WOULD be auto-labeled if the cron ran with --apply (the "
        "current run was dry-run only — the labels are NOT on the issues yet)."
    )
    header = (
        f"\n\n## Auto-labeled this week ({len(items)} item"
        f"{'s' if len(items) != 1 else ''}) — FYI, no action required\n\n"
        f"{note}\n\n"
    )
    lines: list[str] = []
    for item in items:
        repo = item["repo"]
        num = item["number"]
        title = item["title"]
        age = item.get("age_days", 0)
        prio = item.get("applied_priority", "priority:?").replace("priority:", "")
        applied = item.get("applied", False)
        applied_marker = "" if applied else " _(dry-run; not yet applied)_"
        lines.append(
            f"- {repo}#{num} → **{prio}**{applied_marker} — _{title[:80]}_ ({age:.0f}d stale)"
        )
    return header + "\n".join(lines) + "\n"


def format_needs_human_section(backlog: dict[str, Any]) -> str:
    """Return a markdown section for items the cron declined to auto-label.

    These are typically umbrella/epic-shaped or blocked issues. Each gets the
    EXACT three gh commands to promote / deprioritize / close, so the user can
    resolve every entry inline.
    """
    items = backlog.get("needs_human", []) or backlog.get("items", []) or []
    if not items:
        return ""

    threshold = backlog.get("stale_days_threshold", 7)
    header = (
        f"\n\n## Backlog needing your decision ({len(items)} item"
        f"{'s' if len(items) != 1 else ''})\n\n"
        f"These open issues are stale (>{threshold}d) and labeled "
        "`enhancement`/`feature` without priority. The cron declined to "
        "auto-label them because each looks like an umbrella/epic, has a "
        "blocked label, or shows another signal that human judgment is "
        "required. Decide each: **promote**, **deprioritize**, or **close**.\n\n"
    )

    lines: list[str] = []
    for item in items:
        repo = item["repo"]
        num = item["number"]
        title = item["title"]
        age = item.get("age_days", 0)
        url = item.get("url", "")
        reason = item.get("surface_reason", "")
        labels = item.get("labels", []) or []
        relevant = [label for label in labels if label not in {"enhancement", "feature"}][:2]
        label_hint = (
            f"  _(also labeled: {', '.join(f'`{label}`' for label in relevant)})_\n"
            if relevant
            else ""
        )
        reason_line = f"  _Surface reason: {reason}_\n" if reason else ""
        lines.append(
            f"### {repo}#{num}: {title}\n"
            f"  ({age:.0f} days since last update — {url})\n"
            f"{label_hint}"
            f"{reason_line}"
            f"  - Promote: `gh issue edit {num} --repo {repo} --add-label priority:normal`\n"
            f"  - Deprioritize: `gh issue edit {num} --repo {repo} --add-label priority:low`\n"
            f'  - Close: `gh issue close {num} --repo {repo} --comment "Out of scope; closing per backlog scan."`\n'
        )

    return header + "\n".join(lines) + "\n"


def format_backlog_section(backlog: dict[str, Any]) -> str:
    """Combined backlog section: auto-labeled FYI + needs-human action items."""
    return format_auto_labeled_section(backlog) + format_needs_human_section(backlog)


def load_docs_drift_scan(path: Path | None) -> dict[str, Any]:
    """Load the docs-drift-scan.json output, or return empty if absent/malformed."""
    if path is None or not path.is_file():
        return {"by_repo": []}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"by_repo": []}


def format_docs_drift_section(drift: dict[str, Any]) -> str:
    """Render the docs-drift section: ONE bundled remediation block per repo
    with non-empty drift, with a ready-to-paste ``gh issue create`` snippet.

    Repos with only accurate-no-drift instances are not shown (the audit
    trail lives in the JSON output for those). Repos with errors but no
    drift are surfaced briefly so the human knows the scan ran.
    """
    by_repo = drift.get("by_repo") or []
    drifting = [b for b in by_repo if b.get("drift_instances")]
    error_only = [b for b in by_repo if b.get("errors") and not b.get("drift_instances")]

    if not drifting and not error_only:
        return ""

    parts: list[str] = []
    if drifting:
        plural = "s" if len(drifting) != 1 else ""
        parts.append(
            f"\n\n## Doc drift detected ({len(drifting)} repo{plural})\n\n"
            "The weekly doc-drift scanner flagged source-of-truth docs that "
            "no longer reflect current implementation. Each repo gets ONE "
            "bundled remediation issue (drifting docs as task checkboxes); "
            "do not file per-doc issues.\n"
        )
        for bucket in drifting:
            repo = bucket["repo"]
            instances = bucket["drift_instances"]
            doc_list = sorted({inst["doc_path"] for inst in instances})
            instance_count = len(instances)
            inst_plural = "s" if instance_count != 1 else ""
            doc_plural = "s" if len(doc_list) != 1 else ""
            parts.append(
                f"\n### {repo} -- {instance_count} drift instance{inst_plural} "
                f"across {len(doc_list)} doc{doc_plural}\n"
            )
            for inst in instances:
                cls = inst["classification"]
                claim = inst["claim"][:160]
                src = inst["authoritative_source"][:160]
                parts.append(f"  - **{cls}** _{inst['doc_path']}_: {claim}\n")
                if src:
                    parts.append(f"    Authoritative source: `{src}`\n")
            body_lines = "\n".join(f"- [ ] {p}" for p in doc_list)
            title = f"Remediate doc drift across {len(doc_list)} source-of-truth doc{doc_plural}"
            body_arg = (
                f"## Drift detected by weekly doc-drift scanner\n\n"
                f"Affected docs:\n\n{body_lines}\n\n"
                f"See `<output_dir>/docs-drift-scan.json` for per-claim detail."
            )
            parts.append(
                f"\n  Bundled remediation snippet:\n\n"
                f"  ```\n"
                f"  gh issue create --repo {repo} \\\n"
                f'      --title "{title}" \\\n'
                f"      --label priority:normal \\\n"
                f"      --body {json.dumps(body_arg)}\n"
                f"  ```\n"
            )

    if error_only:
        plural = "s" if len(error_only) != 1 else ""
        parts.append(
            f"\n\n## Doc-drift scan errors ({len(error_only)} repo{plural})\n\n"
            "The scanner ran but couldn't classify the listed docs. No "
            "drift was detected in the docs it COULD scan -- the errors "
            "may be transient (claude unavailable, doc moved, etc.).\n"
        )
        for bucket in error_only:
            parts.append(f"- **{bucket['repo']}**: {len(bucket['errors'])} doc(s) errored\n")

    return "".join(parts)


def summarize_docs_drift(docs_drift: dict[str, Any]) -> tuple[int, int]:
    """Return (drift_count, error_count) with a by_repo fallback.

    Older/malformed payloads may omit aggregate counters; derive them from
    by_repo so reminder headline logic still reflects real scan output.
    """
    drift_count = int((docs_drift or {}).get("total_drift_instances", 0) or 0)
    error_count = int((docs_drift or {}).get("total_errors", 0) or 0)
    if drift_count == 0 and error_count == 0:
        by_repo = (docs_drift or {}).get("by_repo") or []
        drift_count = sum(len(bucket.get("drift_instances") or []) for bucket in by_repo)
        error_count = sum(len(bucket.get("errors") or []) for bucket in by_repo)
    return drift_count, error_count


try:
    from scripts.repo_review_scorecard import load_scorecard_scan as _load_scorecard_scan_impl
except ModuleNotFoundError:  # pragma: no cover - direct script execution
    from repo_review_scorecard import (
        load_scorecard_scan as _load_scorecard_scan_impl,  # type: ignore[no-redef]
    )


def load_scorecard_scan(path: Path | None) -> dict[str, Any]:
    """Load scorecard-scan.json, or return empty when absent/malformed."""
    loaded = _load_scorecard_scan_impl(path)
    if loaded is None:
        return {"by_repo": [], "total_findings": 0, "total_errors": 0}
    return loaded


def summarize_scorecard(scorecard: dict[str, Any]) -> tuple[int, int]:
    """Return (finding_count, error_count) with by_repo fallback."""
    finding_count = int((scorecard or {}).get("total_findings", 0) or 0)
    error_count = int((scorecard or {}).get("total_errors", 0) or 0)
    if finding_count == 0 and error_count == 0:
        by_repo = (scorecard or {}).get("by_repo") or []
        finding_count = sum(len(bucket.get("findings") or []) for bucket in by_repo)
        error_count = sum(len(bucket.get("errors") or []) for bucket in by_repo)
    return finding_count, error_count


def format_scorecard_section(scorecard: dict[str, Any]) -> str:
    """Render one human-action section per repo with approval snippets."""
    by_repo = scorecard.get("by_repo") or []
    actionable = [
        bucket
        for bucket in by_repo
        if isinstance(bucket, dict) and (bucket.get("findings") or bucket.get("errors"))
    ]
    if not actionable:
        return ""

    parts: list[str] = [
        "\n\n## Scorecard findings need explicit approval\n\n",
        "Low-scoring OpenSSF Scorecard checks were scanned from the public API. ",
        "They do **not** enter `approved-issue-queue.json` until you edit ",
        "`config/repo_review_feedback.json` and list explicit `approved_findings` ",
        "under each repo's `scorecard` decision. Do not create issues directly from ",
        "this section.\n",
    ]
    for bucket in actionable:
        repo = str(bucket.get("repo") or "?")
        findings = bucket.get("findings") or []
        errors = bucket.get("errors") or []
        parts.append(f"\n### {repo}\n")
        if errors and not findings:
            parts.append(f"- Scan errors: {len(errors)} (see `scorecard-scan.json`)\n")
            continue
        for finding in findings:
            if not isinstance(finding, dict):
                continue
            finding_id = str(finding.get("finding_id") or "")
            check = str(finding.get("check") or "")
            score = finding.get("score", "?")
            reason = str(finding.get("reason") or "")[:200]
            doc_url = str(finding.get("documentation_url") or "")
            parts.append(f"- **{finding_id}** — score `{score}` — {reason}\n")
            if doc_url:
                parts.append(f"  - Docs: {doc_url}\n")
            snippet = {
                "decision": "approve",
                "approved_findings": [finding_id],
                "dropped_findings": [],
                "priority": finding.get("priority", "normal"),
                "priority_overrides": {},
                "notes": f"Explicit approval for {check} after human review.",
            }
            parts.append(
                f'\n  Paste under `decisions["{repo}"].scorecard` in '
                f"`config/repo_review_feedback.json`:\n\n"
                f"  ```json\n"
                f"{json.dumps(snippet, indent=2)}\n"
                f"  ```\n"
            )
    parts.append(
        "\nAfter editing feedback, rerun the evaluator to regenerate the queue:\n\n"
        "```bash\n"
        "python scripts/repo_review_evaluator.py \\\n"
        "  --output-dir docs/reports/repo-review \\\n"
        "  --skip-gitnexus-preflight\n"
        "```\n"
    )
    return "".join(parts)


def _sanitize_single_line(text: str) -> str:
    return " ".join(text.split())


def _parse_iso_utc(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    normalized = raw.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _latest_archived_cycle_mtime(output_dir: Path | None) -> datetime | None:
    if output_dir is None:
        return None
    archive_root = output_dir / "archive"
    if not archive_root.is_dir():
        return None
    latest: float | None = None
    try:
        for path in archive_root.glob("*/round2/*/converged.json"):
            if not path.is_file():
                continue
            mtime = path.stat().st_mtime
            if latest is None or mtime > latest:
                latest = mtime
    except OSError:
        return None
    if latest is None:
        return None
    return datetime.fromtimestamp(latest, tz=UTC)


def _extract_unreadable_products(payload: dict[str, Any], stats: dict[str, Any]) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    sources = (
        payload.get("unreadable"),
        payload.get("unreadable_repos"),
        stats.get("unreadable"),
        stats.get("unreadable_repos"),
    )
    for source in sources:
        if not isinstance(source, list):
            continue
        for item in source:
            name = ""
            if isinstance(item, dict):
                name = str(item.get("repo") or "").strip()
            elif isinstance(item, (list, tuple)) and item:
                name = str(item[0] or "").strip()
            elif isinstance(item, str):
                name = item.strip()
            if name and name not in seen:
                seen.add(name)
                names.append(name)
    return names


def load_user_review_report(
    path: Path | None,
    *,
    output_dir: Path | None = None,
    now: datetime | None = None,
    max_age_seconds: int = USER_REVIEW_REPORT_MAX_AGE_SECONDS,
) -> dict[str, Any]:
    """Load and validate user-review-report.json for the current weekly run."""
    if path is None:
        return {"measured": False, "reason": "no report for this run"}
    if not path.is_file():
        return {"measured": False, "reason": "report file missing"}

    current_time = now.astimezone(UTC) if now is not None else datetime.now(tz=UTC)
    try:
        report_mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
    except OSError as exc:
        return {"measured": False, "reason": f"cannot stat report: {exc}"}

    archived_mtime = _latest_archived_cycle_mtime(output_dir)
    if archived_mtime is not None and report_mtime < archived_mtime:
        return {"measured": False, "reason": "report predates archived prior cycle"}
    if (current_time - report_mtime).total_seconds() > max_age_seconds:
        return {"measured": False, "reason": "report is stale and not from this run"}

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"measured": False, "reason": f"report file unreadable: {exc}"}
    if not isinstance(payload, dict):
        return {"measured": False, "reason": "report root must be a JSON object"}

    if "generated_at" in payload and payload["generated_at"] is not None:
        generated_at = _parse_iso_utc(payload["generated_at"])
        if generated_at is None:
            return {"measured": False, "reason": "report has invalid generated_at timestamp"}
        if (current_time - generated_at).total_seconds() > max_age_seconds:
            return {"measured": False, "reason": "report is stale and not from this run"}

    stats = payload["total"] if isinstance(payload.get("total"), dict) else payload
    status = str(payload.get("status") or stats.get("status") or "").strip()
    if not status:
        return {"measured": False, "reason": "report missing status"}

    def _nonneg_int(mapping: dict[str, Any], key: str) -> int | None:
        value = mapping.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return None
        return value

    reviewed_prs = _nonneg_int(stats, "reviewed_prs")
    answered_with_code_change = _nonneg_int(stats, "answered_with_code_change")
    answered_as_wrong = _nonneg_int(stats, "answered_as_wrong")
    raw_limit = stats.get("limit", 40)
    limit = (
        raw_limit
        if (not isinstance(raw_limit, bool) and isinstance(raw_limit, int) and raw_limit > 0)
        else None
    )
    if (
        reviewed_prs is None
        or answered_with_code_change is None
        or answered_as_wrong is None
        or limit is None
    ):
        return {"measured": False, "reason": "report missing required counts"}

    explicit_settled = _nonneg_int(stats, "settled_prs")
    if explicit_settled is not None:
        settled_prs = explicit_settled
    elif isinstance(stats.get("open_prs"), list):
        settled_prs = max(0, reviewed_prs - len(stats["open_prs"]))
    else:
        open_prs_int = _nonneg_int(stats, "open_prs")
        settled_prs = (
            max(0, reviewed_prs - open_prs_int) if open_prs_int is not None else reviewed_prs
        )

    unreadable_products = _extract_unreadable_products(payload, stats)
    return {
        "measured": True,
        "status": status,
        "reviewed_prs": reviewed_prs,
        "settled_prs": settled_prs,
        "limit": limit,
        "answered_with_code_change": answered_with_code_change,
        "answered_as_wrong": answered_as_wrong,
        "unreadable_products": unreadable_products,
    }


def format_user_review_line(summary: dict[str, Any] | None) -> str:
    """Format the single informational user-review line for the owner's packet."""
    if not summary or not summary.get("measured"):
        reason = _sanitize_single_line(
            str((summary or {}).get("reason") or "no report for this run")
        )
        return f"user review: not measured ({reason})"

    status = _sanitize_single_line(str(summary["status"]))
    meaning = USER_REVIEW_VERDICT_MEANINGS.get(status.upper())
    status_part = f"{status} ({meaning})" if meaning else status
    limit = summary["limit"]
    parts = [
        f"user review: {status_part}",
        f"reviewed {summary['reviewed_prs']}/{limit}",
        f"settled {summary['settled_prs']}/{limit}",
        f"answered with a code change: {summary['answered_with_code_change']}",
        f"answered as wrong: {summary['answered_as_wrong']}",
    ]
    unreadable = [
        _sanitize_single_line(str(name))
        for name in (summary.get("unreadable_products") or [])
        if str(name).strip()
    ]
    if unreadable:
        parts.append(f"could not read: {', '.join(unreadable)}")
    return " | ".join(parts)


def write_desktop_reminder(
    *,
    queue_summary: dict[str, Any],
    backlog: dict[str, Any],
    docs_drift: dict[str, Any],
    scorecard: dict[str, Any],
    packet_path: Path,
    queue_path: Path,
    output_dir: Path,
    workflows_steward_root: Path,
    undecided_summary: dict[str, Any] | None = None,
    improvements: Path | None = None,
    product_sessions_line: str | None = None,
    user_review_line: str | None = None,
) -> Path:
    """Write a persistent reminder file to the user's desktop.

    Overwrites any prior file (we keep only the latest cycle's reminder).
    Includes both upload-ready issues AND the unaddressed backlog (issues
    that fell between the opener and the design-vs-impl review).
    """
    desktop = Path(os.path.expanduser("~/Desktop"))
    target = desktop / DESKTOP_FILENAME
    try:
        desktop.mkdir(parents=True, exist_ok=True)
    except OSError:
        output_dir.mkdir(parents=True, exist_ok=True)
        target = output_dir / DESKTOP_FILENAME

    if undecided_summary is None:
        undecided_summary = summarize_undecided_candidates(output_dir, load_queue(queue_path))

    today = datetime.now(tz=UTC).strftime("%Y-%m-%d")
    total = queue_summary["total"]
    by_repo = queue_summary["by_repo"]
    skipped_count = queue_summary["skipped_count"]
    titles = queue_summary["issue_titles"]
    auto_labeled_count = len(backlog.get("auto_labeled", []) or [])
    needs_human_count = len(backlog.get("needs_human", []) or [])
    backlog_count = auto_labeled_count + needs_human_count
    docs_drift_count, docs_drift_error_count = summarize_docs_drift(docs_drift)
    docs_drift_signal_count = docs_drift_count + docs_drift_error_count
    scorecard_count, scorecard_error_count = summarize_scorecard(scorecard)
    scorecard_signal_count = scorecard_count + scorecard_error_count
    (
        undecided_readable,
        _undecided_total,
        undecided_count,
        undecided_by_repo,
        undecided_unreadable,
        undecided_verified_zero,
    ) = _undecided_state(undecided_summary)

    held_count = queue_summary.get("held_count", 0)
    conflict_count = queue_summary.get("scope_conflict_count", 0)
    count_prefix = "" if undecided_readable else "at least "
    candidate_label = (
        f"{count_prefix}{undecided_count} agreed candidate{'s' if undecided_count != 1 else ''}"
    )
    waiting_suffix = f" · {candidate_label} awaiting decision" if undecided_count else ""
    repo_count = len(undecided_by_repo)
    repository_label = f"{repo_count} repositor{'ies' if repo_count != 1 else 'y'}"
    undecided_repo_lines = "\n".join(
        f"- **{r}**: {n}" for r, n in sorted(undecided_by_repo.items())
    )
    if held_count or conflict_count:
        headline = (
            f"## Review approvals remain held: {held_count} approval(s), "
            f"{conflict_count} unresolved scope conflict(s){waiting_suffix}\n\n"
            "Review the packet and reconcile scope conflicts before releasing intake. "
            "Preserve original approvals; do not upload while the queue is held.\n"
        )
    elif total > 0:
        upload_label = f"{total} issue{'s' if total != 1 else ''} ready to upload"
        label = f"{candidate_label.capitalize()} awaiting decision · " if undecided_count else ""
        headline = f"## {label}{upload_label}\n"
    elif undecided_count > 0:
        headline = (
            f"## {candidate_label.capitalize()} waiting for your decision across {repository_label}\n\n"
            f"{undecided_repo_lines}\n"
        )
        if not undecided_readable:
            unreadable_lines = "\n".join(
                f"- `{entry['path']}`: {entry['reason']}" for entry in undecided_unreadable
            )
            headline += (
                "\n> Warning: some `round2/*/converged.json` files could not be read; "
                "actual waiting count may be higher:\n\n"
                f"{unreadable_lines}\n"
            )
    elif not undecided_readable:
        unreadable_lines = "\n".join(
            f"- `{entry['path']}`: {entry['reason']}" for entry in undecided_unreadable
        )
        if needs_human_count == 0 and docs_drift_signal_count == 0 and scorecard_signal_count == 0:
            headline = (
                "## Could not read agreed candidates — review required\n\n"
                "Unable to verify whether agreed candidates are waiting because "
                "`round2/*/converged.json` could not be read (not reported as zero):\n\n"
                f"{unreadable_lines}\n"
            )
        elif backlog_count == 0 and docs_drift_signal_count > 0 and scorecard_signal_count == 0:
            headline = (
                f"## {docs_drift_signal_count} doc-drift item"
                f"{'s' if docs_drift_signal_count != 1 else ''} need review "
                "(agreed candidates unreadable)\n\n"
                "Could not read `round2/*/converged.json` to verify agreed candidates "
                "(not reported as zero). Review the packet and the doc-drift section below:\n\n"
                f"{unreadable_lines}\n"
            )
        else:
            detail_parts = []
            if needs_human_count:
                detail_parts.append(
                    f"{needs_human_count} backlog item{'s' if needs_human_count != 1 else ''}"
                )
            if docs_drift_signal_count:
                detail_parts.append(
                    f"{docs_drift_signal_count} doc-drift item"
                    f"{'s' if docs_drift_signal_count != 1 else ''}"
                )
            if scorecard_signal_count:
                detail_parts.append(
                    f"{scorecard_signal_count} scorecard item"
                    f"{'s' if scorecard_signal_count != 1 else ''}"
                )
            detail = " and ".join(detail_parts)
            headline = (
                f"## {detail} need your decision\n\n"
                "Could not read `round2/*/converged.json` to verify agreed candidates "
                "(not reported as zero). Review the packet and the sections below:\n\n"
                f"{unreadable_lines}\n"
            )
    elif (
        undecided_verified_zero
        and backlog_count == 0
        and docs_drift_signal_count == 0
        and scorecard_signal_count == 0
    ):
        headline = (
            "## ✓ Clean week — no action required\n\n"
            "No fresh design-vs-implementation gaps, no unaddressed "
            "enhancement issues across the fleet. The system will run "
            "again next Wednesday."
        )
    elif (
        undecided_verified_zero
        and backlog_count == 0
        and docs_drift_signal_count > 0
        and scorecard_signal_count == 0
    ):
        headline = (
            f"## {docs_drift_signal_count} doc-drift item"
            f"{'s' if docs_drift_signal_count != 1 else ''} need review\n\n"
            "No fresh design-vs-implementation gaps or backlog decisions, "
            "but the docs-drift scan found remediation work or scan errors. "
            "See the doc-drift section below."
        )
    elif (
        undecided_verified_zero
        and needs_human_count == 0
        and docs_drift_signal_count == 0
        and scorecard_signal_count == 0
    ):
        headline = (
            f"## ✓ Clean week ({auto_labeled_count} backlog item"
            f"{'s' if auto_labeled_count != 1 else ''} auto-labeled)\n\n"
            "No fresh design-vs-implementation gaps. The cron found "
            f"{auto_labeled_count} stale unaddressed enhancement"
            f"{'s' if auto_labeled_count != 1 else ''} and labeled them with "
            "priority — no action required from you, see the FYI section below."
        )
    else:
        detail_parts = []
        if needs_human_count:
            detail_parts.append(
                f"{needs_human_count} backlog item{'s' if needs_human_count != 1 else ''}"
            )
        if docs_drift_signal_count:
            detail_parts.append(
                f"{docs_drift_signal_count} doc-drift item"
                f"{'s' if docs_drift_signal_count != 1 else ''}"
            )
        if scorecard_signal_count:
            detail_parts.append(
                f"{scorecard_signal_count} scorecard item"
                f"{'s' if scorecard_signal_count != 1 else ''}"
            )
        detail = " and ".join(detail_parts)
        headline = (
            f"## {detail} need your decision\n\n"
            "No fresh design-vs-implementation gaps this week, but the cron "
            "found items that need review before the queue is clean. See the "
            "backlog and doc-drift sections below."
        )

    if held_count or conflict_count or total > 0:
        if undecided_count > 0:
            headline += (
                "\n### Agreed candidates awaiting decision by repository\n\n"
                f"{undecided_repo_lines}\n"
            )
        if not undecided_readable:
            unreadable_lines = "\n".join(
                f"- `{entry['path']}`: {entry['reason']}" for entry in undecided_unreadable
            )
            headline += (
                f"\n> Warning: could not read {len(undecided_unreadable)} converged file(s). "
                "Check these files for additional candidates awaiting decision.\n\n"
                f"{unreadable_lines}\n"
            )
        if total > 0 and not (held_count or conflict_count):
            if undecided_count:
                headline += "\n### Issues ready to upload by repository\n"
            repo_lines = "\n".join(
                f"- **{repo}**: {count}" for repo, count in sorted(by_repo.items())
            )
            title_lines = "\n".join(f"  - {t}" for t in titles)
            headline += f"\n{repo_lines}\n\n### Titles\n{title_lines}\n"

    skipped_note = (
        f"\n_{skipped_count} repo decision(s) skipped uploading (defer / no-new-work / sync failure)._\n"
        if skipped_count
        else ""
    )

    backlog_section = format_backlog_section(backlog)
    docs_drift_section = format_docs_drift_section(docs_drift)
    scorecard_section = format_scorecard_section(scorecard)

    decision_action = (
        "\n## Next action — decide on the agreed candidates\n\n"
        "Use the decision packet above to review the waiting proposals. Record your decisions "
        "in `config/repo_review_feedback.json`, then rerun the evaluator to refresh the "
        "approved queue.\n"
        if undecided_count
        else ""
    )
    upload_action = (
        ""
        if total == 0 or held_count or conflict_count
        else f"""

## Next action — upload the queued issues

1. Open the packet to review the candidate set:

   ```
   open "{packet_path}"
   ```

2. (Optional) edit `config/repo_review_feedback.json` to revise/drop/defer specific candidates.

3. Upload the approved issues to the remote repos:

   ```
   cd "{workflows_steward_root}"
   python scripts/upload_repo_review_issues.py \\
       --queue "{queue_path}" \\
       --apply
   ```
"""
    )

    if product_sessions_line is None:
        product_sessions_line = product_sessions_summary_line(output_dir, workflows_steward_root)
    improvements_link = (
        f"- Monthly product improvements: `{improvements}`\n" if improvements else ""
    )
    resolved_user_review_line = (
        _sanitize_single_line(user_review_line)
        if user_review_line is not None
        else format_user_review_line(None)
    )
    body = f"""# Weekly repo-review packet ready — {today}

- Decision packet: `{packet_path}`

{resolved_user_review_line}

{headline}
{skipped_note}{decision_action}{upload_action}{backlog_section}{docs_drift_section}{scorecard_section}
## When you're done

Delete this file once you've handled the items above:

```
rm "{target}"
```

---

## Cycle artifacts

- Packet: `{packet_path}`
- Queue: `{queue_path}`
- {product_sessions_line}
{improvements_link}- Output dir: `{output_dir}`
- Generated: {today} (UTC)

If this file isn't deleted by next Wednesday's cron run, that run will overwrite it with the next cycle's summary.
"""
    target.write_text(body, encoding="utf-8")
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="path to <output_dir>/ (where packet + queue live)",
    )
    parser.add_argument(
        "--queue",
        type=Path,
        required=True,
        help="path to approved-issue-queue.json",
    )
    parser.add_argument(
        "--workflows-steward-root",
        type=Path,
        default=None,
        help="path to Workflows-steward checkout (default: 3 parents up from --output-dir, i.e. <root>/docs/reports/repo-review/.. = <root>/docs/reports = .. = <root>/docs = .. = <root>)",
    )
    parser.add_argument(
        "--backlog-scan",
        type=Path,
        default=None,
        help="path to backlog-scan.json from scripts/repo_review_backlog_scan.py "
        "(default: <output_dir>/backlog-scan.json if present); when present, "
        "adds a 'Backlog needing your attention' section to the desktop file",
    )
    parser.add_argument(
        "--docs-drift-scan",
        type=Path,
        default=None,
        help="path to docs-drift-scan.json from scripts/repo_review_docs_drift_scan.py "
        "(default: <output_dir>/docs-drift-scan.json if present); when present, "
        "adds a 'Doc drift detected' section to the desktop file",
    )
    parser.add_argument(
        "--scorecard-scan",
        type=Path,
        default=None,
        help="path to scorecard-scan.json from scripts/repo_review_scorecard.py "
        "(default: <output_dir>/scorecard-scan.json if present); when present, "
        "adds a 'Scorecard findings need explicit approval' section to the desktop file",
    )
    parser.add_argument(
        "--skip-notification",
        action="store_true",
        help="suppress the macOS notification (still writes the desktop file)",
    )
    parser.add_argument(
        "--skip-desktop",
        action="store_true",
        help="suppress the desktop file (still shows the notification)",
    )
    parser.add_argument("--improvements", type=Path, help="Link to the separate monthly list.")
    parser.add_argument(
        "--user-review-report",
        type=Path,
        default=None,
        help="path to user-review-report.json from scripts/user_review_report.py "
        "for this run; prints one informational user review line in the owner's packet",
    )
    args = parser.parse_args()

    output_dir = args.output_dir.resolve()
    queue_path = args.queue.resolve()
    improvements_path = args.improvements.resolve() if args.improvements else None
    packet_path = output_dir / "human-decision-packet.md"
    # output_dir is typically <root>/docs/reports/repo-review/, so the steward
    # root is 3 levels up. Walk parents safely instead of guessing.
    workflows_steward_root = (
        args.workflows_steward_root.resolve()
        if args.workflows_steward_root
        else output_dir.parent.parent.parent.resolve()
    )

    queue = load_queue(queue_path)
    summary = summarize_queue(queue)
    undecided = summarize_undecided_candidates(output_dir, queue)
    (
        undecided_readable,
        _undecided_total,
        undecided_count,
        undecided_by_repo,
        undecided_unreadable,
        undecided_verified_zero,
    ) = _undecided_state(undecided)

    # Default backlog path is alongside the queue; coordinator writes it there.
    backlog_path = (
        args.backlog_scan if args.backlog_scan is not None else output_dir / "backlog-scan.json"
    )
    backlog = load_backlog_scan(backlog_path)

    docs_drift_path = (
        args.docs_drift_scan
        if args.docs_drift_scan is not None
        else output_dir / "docs-drift-scan.json"
    )
    docs_drift = load_docs_drift_scan(docs_drift_path)
    scorecard_path = (
        args.scorecard_scan
        if args.scorecard_scan is not None
        else output_dir / "scorecard-scan.json"
    )
    scorecard = load_scorecard_scan(scorecard_path)
    user_review_report = load_user_review_report(
        args.user_review_report,
        output_dir=output_dir,
    )
    user_review_line = format_user_review_line(user_review_report)
    auto_labeled_count = len(backlog.get("auto_labeled", []) or [])
    needs_human_count = len(backlog.get("needs_human", []) or [])
    backlog_count = auto_labeled_count + needs_human_count

    total = summary["total"]
    by_repo_str = ", ".join(
        f"{r.split('/')[-1]} ({n})" for r, n in sorted(summary["by_repo"].items())
    )
    undecided_by_repo_str = ", ".join(
        f"{repo} ({count})" for repo, count in sorted(undecided_by_repo.items())
    )

    # Auto-labeled items are FYI — they don't trigger an action-required ping.
    held_count = summary["held_count"]
    conflict_count = summary["scope_conflict_count"]
    action_required = (
        (total > 0)
        or (not undecided_verified_zero)
        or (needs_human_count > 0)
        or held_count > 0
        or conflict_count > 0
    )

    if not args.skip_notification:
        count_prefix = "" if undecided_readable else "at least "
        candidate_label = (
            f"{count_prefix}{undecided_count} agreed candidate{'s' if undecided_count != 1 else ''}"
        )
        waiting_text = f"{candidate_label} awaiting decision"
        if held_count or conflict_count:
            subtitle = f"{held_count} held approval(s), {conflict_count} scope conflict(s)"
            if undecided_count:
                subtitle += f" · {waiting_text} · {undecided_by_repo_str}"
            if not undecided_readable:
                subtitle += f" · {len(undecided_unreadable)} unreadable"
            decision_message = f"Decide on {candidate_label}. " if undecided_count else ""
            display_notification(
                title="Repo-review: approvals remain held",
                subtitle=subtitle,
                message=(
                    f"{decision_message}Review {packet_path} before releasing intake. "
                    "Do not upload held approvals."
                ),
            )
        elif not action_required and backlog_count == 0:
            display_notification(
                title="Repo-review: clean week",
                subtitle="No fresh gaps, no backlog rot",
                message="No action required. Next run: next Wednesday.",
            )
        elif not action_required:
            display_notification(
                title="Repo-review: clean week",
                subtitle=f"Auto-labeled {auto_labeled_count} stale backlog item{'s' if auto_labeled_count != 1 else ''}",
                message="No action required — opener will pick them up next.",
            )
        elif undecided_count > 0:
            extras = []
            subtitle = undecided_by_repo_str
            message = f"Decide on {candidate_label} in {packet_path}."
            if total:
                extras.append(f"{total} issue{'s' if total != 1 else ''} to upload")
                subtitle += f" awaiting decision · {by_repo_str} ready to upload"
                message += " See the desktop reminder for uploads."
            if not undecided_readable:
                extras.append(f"{len(undecided_unreadable)} unreadable")
                message += " Some convergence results could not be read."
            if needs_human_count:
                extras.append(f"{needs_human_count} backlog")
            if auto_labeled_count:
                extras.append(f"{auto_labeled_count} auto-labeled")
            suffix = f" (+{', '.join(extras)})" if extras else ""
            display_notification(
                title=f"Repo-review: {waiting_text}{suffix}",
                subtitle=subtitle,
                message=message,
            )
        elif total == 0 and not undecided_readable:
            display_notification(
                title="Repo-review: could not read agreed candidates",
                subtitle=f"{len(undecided_unreadable)} converged file(s) missing or malformed",
                message=f"Action required — review {packet_path} and ~/Desktop/{DESKTOP_FILENAME}",
            )
        elif total == 0:
            display_notification(
                title=f"Repo-review: {needs_human_count} backlog decision{'s' if needs_human_count != 1 else ''} needed",
                subtitle="No fresh upload queue this week",
                message="Action required — see ~/Desktop/REPO-REVIEW-ACTION-NEEDED.md",
            )
        else:
            extras = []
            if not undecided_readable:
                extras.append(f"{len(undecided_unreadable)} unreadable")
            if needs_human_count:
                extras.append(f"{needs_human_count} backlog")
            if auto_labeled_count:
                extras.append(f"{auto_labeled_count} auto-labeled")
            suffix = f" (+{', '.join(extras)})" if extras else ""
            display_notification(
                title=f"Repo-review: {total} issue{'s' if total != 1 else ''} to upload{suffix}",
                subtitle=by_repo_str or "Review packet for details",
                message=f"Action required — review {packet_path} and ~/Desktop/{DESKTOP_FILENAME}",
            )

    product_sessions_line = product_sessions_summary_line(output_dir, workflows_steward_root)

    if not args.skip_desktop:
        target = write_desktop_reminder(
            queue_summary=summary,
            backlog=backlog,
            docs_drift=docs_drift,
            scorecard=scorecard,
            packet_path=packet_path,
            queue_path=queue_path,
            output_dir=output_dir,
            workflows_steward_root=workflows_steward_root,
            undecided_summary=undecided,
            improvements=improvements_path,
            product_sessions_line=product_sessions_line,
            user_review_line=user_review_line,
        )
        print(f"[notify] wrote {target}")

    docs_drift_total = (docs_drift or {}).get("total_drift_instances", 0) or 0
    docs_drift_repos = sum(
        1 for b in (docs_drift or {}).get("by_repo") or [] if b.get("drift_instances")
    )
    scorecard_total = (scorecard or {}).get("total_findings", 0) or 0
    scorecard_repos = sum(1 for b in (scorecard or {}).get("by_repo") or [] if b.get("findings"))
    undecided_summary_str = (
        f"{undecided_count} undecided agreed candidate(s) across {len(undecided_by_repo)} repo(s)"
        if undecided_readable
        else (
            f"could not read undecided agreed candidates "
            f"({undecided_count} known, {len(undecided_unreadable)} unreadable)"
        )
    )
    print(
        f"[notify] {held_count} held approval(s), {conflict_count} scope conflict(s), {total} issue(s) ready, "
        f"{undecided_summary_str}, {summary['skipped_count']} repo decision(s) skipped, "
        f"{auto_labeled_count} backlog auto-labeled, {needs_human_count} backlog need decision, "
        f"{docs_drift_total} doc-drift instance(s) across {docs_drift_repos} repo(s), "
        f"{scorecard_total} scorecard finding(s) across {scorecard_repos} repo(s)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
