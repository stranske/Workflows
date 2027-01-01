#!/usr/bin/env python3
"""Create GitHub issues from the approved weekly repo-review queue.

The script is intentionally explicit: dry-run is the default, and `--apply`
is required before it writes to GitHub. Creation is idempotent: each created
issue carries a stable per-item marker (`<!-- repo-review-item: <repo>#<hash> -->`)
and dedup consults open AND recently-closed issues by that marker, then by exact
title, then by token-Jaccard similarity — so re-running `--apply` after items
were materialized-and-closed does not recreate them (#2272).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import shlex
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

try:
    from scripts.repo_review_evaluator import (
        PRIORITY_ORDER,
        candidate_is_deadlock_derived,
        candidate_priority,
    )
    from scripts.repo_review_publication.issue_quality import (
        issue_body_quality_errors,
        markdown_section,
        review_evidence_trace_errors,
    )
except ModuleNotFoundError:  # pragma: no cover - supports direct script execution.
    try:
        from repo_review_evaluator import (  # type: ignore[no-redef]
            PRIORITY_ORDER,
            candidate_is_deadlock_derived,
            candidate_priority,
        )
        from repo_review_publication.issue_quality import (  # type: ignore[no-redef]
            issue_body_quality_errors,
            markdown_section,
            review_evidence_trace_errors,
        )
    except ModuleNotFoundError:  # pragma: no cover - module not available
        # Module not available in this environment; functions will be None
        PRIORITY_ORDER = None
        candidate_is_deadlock_derived = None
        candidate_priority = None
        issue_body_quality_errors = None
        markdown_section = None
        review_evidence_trace_errors = None


# Import repo_review_improvements separately to isolate its fallback.
# This ensures repo_review_evaluator and issue_quality symbols are never silently
# set to None just because repo_review_improvements is missing.
try:
    from scripts.repo_review_improvements import record_extend_pick, resolve_extend_pick
except ModuleNotFoundError:  # pragma: no cover - supports direct script execution.
    try:
        from repo_review_improvements import (  # type: ignore[no-redef]
            record_extend_pick,
            resolve_extend_pick,
        )
    except ModuleNotFoundError:  # pragma: no cover - module not available
        record_extend_pick = None
        resolve_extend_pick = None

LABELS = {
    "repo-review-approved": {
        "color": "5319e7",
        "description": "Approved by weekly design-vs-implementation repo review",
    },
    "repo-review-meta-audit": {
        "color": "8957a0",
        "description": "Audit-scope candidate from weekly repo review (produce a report + follow-ups, not a single fix)",
    },
    "priority:high": {
        "color": "b60205",
        "description": "High-priority weekly repo-review work",
    },
    "priority:normal": {
        "color": "fbca04",
        "description": "Normal-priority weekly repo-review work",
    },
    "priority:low": {
        "color": "0e8a16",
        "description": "Low-priority weekly repo-review work",
    },
}
ORCHESTRATOR_MIRROR = Path.home() / ".codex" / "orchestrator-mirror"
DEFAULT_PRODUCT_SESSIONS_STATE = Path("docs/reports/repo-review/product-sessions.json")
TOP_UP_ORIGIN_APPROVED = "approved_queue"
TOP_UP_ORIGIN_SESSION = "product_session"
PRODUCT_SESSION_SOURCE = "product-user-session"
SESSION_TOP_UP_MAX_AGE_DAYS = 28

SEMANTIC_DUPLICATE_LABEL = "repo-review-approved"
SEMANTIC_DUPLICATE_THRESHOLD = 0.20
SEMANTIC_DUPLICATE_MARGIN = 0.08
SEMANTIC_DUPLICATE_STOPWORDS = {
    "acceptance",
    "add",
    "after",
    "and",
    "are",
    "before",
    "behavior",
    "code",
    "complete",
    "coverage",
    "criteria",
    "current",
    "database",
    "design",
    "docs",
    "documentation",
    "document",
    "existing",
    "file",
    "files",
    "finish",
    "fix",
    "for",
    "from",
    "goals",
    "implementation",
    "implement",
    "into",
    "issue",
    "issues",
    "local",
    "manager",
    "mode",
    "non",
    "notes",
    "path",
    "paths",
    "readiness",
    "relevant",
    "repo",
    "review",
    "reviewed",
    "scope",
    "should",
    "tasks",
    "test",
    "tests",
    "than",
    "that",
    "the",
    "this",
    "use",
    "using",
    "why",
    "with",
    "without",
}


def run_command(args: list[str], *, check: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, check=check, capture_output=True, text=True)


def run_command_with_retry(
    args: list[str], *, attempts: int = 2, label: str = ""
) -> subprocess.CompletedProcess[str]:
    """Run `gh` with one retry on non-zero exit. The pilot upload hit two
    transient subprocess failures (one on `gh issue list` for a repo with
    1000+ issues, one on `gh issue create`) that succeeded on retry. We
    don't want the entire weekly upload to crash on a one-off network or
    rate-limit blip — retry once, then surface the failure if it persists.
    """
    last_result: subprocess.CompletedProcess[str] | None = None
    for attempt in range(1, attempts + 1):
        result = subprocess.run(args, check=False, capture_output=True, text=True)
        if result.returncode == 0:
            return result
        last_result = result
        if attempt < attempts:
            print(
                f"[upload] {label or args[1] if len(args) > 1 else 'gh'} attempt {attempt}/{attempts} "
                f"failed (rc={result.returncode}); retrying. stderr: {result.stderr.strip()[:200]}",
                file=sys.stderr,
            )
    assert last_result is not None
    raise subprocess.CalledProcessError(
        last_result.returncode,
        last_result.args,
        output=last_result.stdout,
        stderr=last_result.stderr,
    )


def gh_command(prefix: list[str], *args: str) -> list[str]:
    return [*prefix, *args]


def load_queue(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    issues = data.get("issues", [])
    if not isinstance(issues, list):
        raise ValueError(f"{path} does not contain an issues list")
    loaded = [
        issue
        for issue in issues
        if isinstance(issue, dict) and issue.get("scope") != "extend" and "extend_id" not in issue
    ]
    validate_issue_queue(loaded)
    return loaded


def validate_issue_queue(issues: list[dict[str, Any]]) -> None:
    failures: list[str] = []
    for index, issue in enumerate(issues, start=1):
        repo = str(issue.get("repo") or "<missing repo>")
        title = str(issue.get("title") or "<missing title>")
        body = str(issue.get("body") or "")
        if not repo or repo == "<missing repo>":
            failures.append(f"issue {index} is missing repo")
        if not title or title == "<missing title>":
            failures.append(f"issue {index} is missing title")
        for error in issue_body_quality_errors(body):
            failures.append(f"{repo} :: {title}: {error}")
        for error in review_evidence_trace_errors(issue.get("review_evidence_trace")):
            failures.append(f"{repo} :: {title}: {error}")
    if failures:
        joined = "\n- ".join(failures)
        raise ValueError(f"approved issue queue failed quality validation:\n- {joined}")


ITEM_MARKER_RE = re.compile(r"<!--\s*repo-review-item:\s*(\S+?)\s*-->")


def item_hash(repo: str, title: str) -> str:
    """Stable short hash identifying a repo-review item by repo + candidate title.

    Materialization ledger (#2272): the same approved candidate must hash to the
    same value across re-runs and across cycles, so re-materialization can be
    detected from the marker alone. Title is lowercased/whitespace-collapsed so
    trivial formatting differences don't change the identity.
    """
    norm_title = re.sub(r"\s+", " ", str(title or "").strip().lower())
    digest = hashlib.sha256(f"{repo}\x00{norm_title}".encode()).hexdigest()
    return digest[:12]


def item_marker(repo: str, title: str) -> str:
    """The per-item HTML-comment marker embedded in created issue bodies."""
    return f"<!-- repo-review-item: {repo}#{item_hash(repo, title)} -->"


def body_has_item_marker(body: str, marker: str) -> bool:
    """True when an existing issue body already carries this exact item marker."""
    target = ITEM_MARKER_RE.search(marker)
    target_id = target.group(1) if target else marker
    return any(found.group(1) == target_id for found in ITEM_MARKER_RE.finditer(str(body or "")))


def find_marker_duplicate(
    issue: dict[str, Any], existing_issues: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """Find an existing (open OR closed) issue already materialized for this item.

    Consults the per-item marker (#2272) so a re-run after the issue was closed
    finds it by identity even if the title was edited. Returns the matching
    existing issue, or None.
    """
    marker = item_marker(str(issue.get("repo", "")), str(issue.get("title", "")))
    for existing in existing_issues:
        if body_has_item_marker(str(existing.get("body") or ""), marker):
            return existing
    return None


def fetch_open_issues(repo: str, prefix: list[str]) -> list[dict[str, Any]]:
    """Fetch issues to dedup against.

    Materialization ledger (#2272): dedup must see recently-CLOSED issues, not
    just open ones. The steady state within days of a weekly cycle is that every
    approved item is already materialized AND closed; re-running ``--apply`` on a
    queue that still lists those titles would otherwise recreate the whole batch
    (the open-only blindness that produced duplicate storms). We therefore query
    ``--state all`` and also pull each issue ``body`` so the per-item marker
    (see ``item_marker``) can be matched exactly, independent of title drift.
    The function name is retained for monkeypatch compatibility.
    """
    result = run_command_with_retry(
        gh_command(
            prefix,
            "issue",
            "list",
            "--repo",
            repo,
            "--state",
            "all",
            "--limit",
            "500",
            "--json",
            "number,title,labels,url,body,state",
        ),
        label=f"issue-list[{repo}]",
    )
    return json.loads(result.stdout or "[]")


def fetch_top_up_issues(repo: str, prefix: list[str]) -> list[dict[str, Any]]:
    """Keep recent closed matches and fetch every open issue for the cap."""
    issues_by_number = {
        issue["number"]: issue
        for issue in fetch_open_issues(repo, prefix)
        if issue["state"] == "CLOSED"
    }
    result = run_command_with_retry(
        gh_command(
            prefix,
            "api",
            f"repos/{repo}/issues?state=open&per_page=100",
            "--paginate",
            "--slurp",
        ),
        label=f"open-issue-list[{repo}]",
    )
    for page in json.loads(result.stdout):
        for issue in page:
            if "pull_request" not in issue:
                issues_by_number[issue["number"]] = dict(issue, url=issue["html_url"])
    return list(issues_by_number.values())


def issue_labels(issue: dict[str, Any]) -> set[str]:
    names: set[str] = set()
    for label in issue.get("labels", []):
        if isinstance(label, dict):
            name = label.get("name")
            if name:
                names.add(str(name))
        elif isinstance(label, str) and label:
            names.add(label)
    return names


_REPRODUCED_CLOSED_ISSUE_RE = re.compile(r"#(\d+)")


def _reproduced_closed_issue_number(candidate: dict[str, Any]) -> int | None:
    ref = candidate.get("reproduced_after_closed_issue")
    if not ref:
        return None
    match = _REPRODUCED_CLOSED_ISSUE_RE.search(str(ref))
    return int(match.group(1)) if match else None


def _existing_issues_for_session_semantic(
    candidate: dict[str, Any], existing_issues: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    exempt = _reproduced_closed_issue_number(candidate)
    if exempt is None:
        return existing_issues
    return [issue for issue in existing_issues if int(issue.get("number") or -1) != exempt]


def duplicate_tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9_]+", text.lower())
        if len(token) > 2 and token not in SEMANTIC_DUPLICATE_STOPWORDS
    }


def duplicate_text(issue: dict[str, Any]) -> str:
    title = str(issue.get("title") or "")
    body = str(issue.get("body") or "")
    if issue.get("source") == PRODUCT_SESSION_SOURCE or PRODUCT_SESSION_SOURCE in issue_labels(
        issue
    ):
        # The opening Scope paragraph is the confirmed fault statement in both the
        # queue and GitHub. The rest includes instructions shared by every session item.
        scope = markdown_section(body, "## Scope") if markdown_section is not None else ""
        statement = re.split(r"\n\s*\n", scope, maxsplit=1)[0]
        return f"{title}\n{statement}"

    trace = issue.get("review_evidence_trace") if isinstance(issue, dict) else None
    trace_text = ""
    if isinstance(trace, dict):
        trace_text = " ".join(
            str(value)
            for key in ("gap", "current_state", "required_change")
            for value in [trace.get(key)]
            if value
        )
    return "\n".join([title, body, trace_text])


def duplicate_similarity(candidate: dict[str, Any], existing: dict[str, Any]) -> float:
    candidate_tokens = duplicate_tokens(duplicate_text(candidate))
    existing_tokens = duplicate_tokens(duplicate_text(existing))
    if not candidate_tokens or not existing_tokens:
        return 0.0
    return len(candidate_tokens & existing_tokens) / len(candidate_tokens | existing_tokens)


def load_top_up_config(feedback_path: Path) -> dict[str, Any]:
    data = json.loads(feedback_path.read_text(encoding="utf-8"))
    top_up = data.get("top_up")
    if not isinstance(top_up, dict):
        raise ValueError("feedback config is missing a top_up block")
    target = top_up.get("target")
    repos = top_up.get("repositories")
    if not isinstance(target, int) or target < 0:
        raise ValueError("top_up.target must be a non-negative integer")
    if not isinstance(repos, list) or not repos:
        raise ValueError("top_up.repositories must be a non-empty list")
    return {
        "target": target,
        # Duplicate slugs would plan the same repository's slots twice.
        "repositories": list(dict.fromkeys(str(repo) for repo in repos)),
    }


def count_open_repo_review_markers(existing_issues: list[dict[str, Any]]) -> int:
    """Count open issues that embed a repo-review-item marker."""
    count = 0
    for issue in existing_issues:
        state = str(issue.get("state") or "OPEN").upper()
        if state != "OPEN":
            continue
        if ITEM_MARKER_RE.search(str(issue.get("body") or "")):
            count += 1
    return count


_TASK_PATH_SPAN = re.compile(r"`([^`\n]+)`")
_TASK_UNQUOTED_PATH = re.compile(
    r"(?<![\w./-])((?:\./)?(?:[\w.-]+/)+[\w.-]+|[\w.-]+\.[A-Za-z0-9]+)(?![\w./-])"
)
_TASK_LINE_SUFFIX = re.compile(r":\d+(?:-\d+)?$")
_TASK_NODE_SUFFIX = re.compile(r"::.+$")
_TASK_PATHISH_EXT = (
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".sh",
    ".rb",
    ".go",
    ".rs",
    ".java",
    ".yml",
    ".yaml",
    ".json",
    ".toml",
    ".ini",
    ".cfg",
    ".md",
    ".sql",
    ".html",
    ".css",
    ".xml",
    ".txt",
    ".lock",
    ".env",
)


def _normalise_task_path(raw: str) -> str | None:
    candidate = _TASK_NODE_SUFFIX.sub("", raw.strip())
    candidate = _TASK_LINE_SUFFIX.sub("", candidate)
    if candidate.startswith("./"):
        candidate = candidate[2:]
    if not candidate or " " in candidate:
        return None
    if candidate.startswith("/") or any(part == ".." for part in candidate.split("/")):
        return None
    if "://" in candidate or candidate.startswith(("-", "@", "#", "$")):
        return None
    if any(char in candidate for char in "*?<>|"):
        return None
    if "/" not in candidate and not candidate.endswith(_TASK_PATHISH_EXT):
        return None
    return candidate


def _task_paths_from_body(body: str) -> list[str]:
    paths: list[str] = []
    in_tasks = False
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            in_tasks = stripped.lower().startswith("## tasks")
            continue
        if not in_tasks or not re.search(r"\[\s\]", stripped):
            continue
        seen: set[str] = set()
        for match in _TASK_PATH_SPAN.finditer(stripped):
            if (path := _normalise_task_path(match.group(1))) and path not in seen:
                seen.add(path)
                paths.append(path)
        for match in _TASK_UNQUOTED_PATH.finditer(stripped):
            if (path := _normalise_task_path(match.group(1))) and path not in seen:
                seen.add(path)
                paths.append(path)
    return paths


def _path_is_docs_tests_or_md(path: str) -> bool:
    normalized = path.replace("\\", "/").lstrip("./")
    if normalized.endswith(".md"):
        return True
    return normalized.startswith("tests/") or normalized.startswith("docs/")


def tasks_name_only_docs_tests_or_md(body: str) -> bool:
    paths = _task_paths_from_body(body)
    if not paths:
        return False
    return all(_path_is_docs_tests_or_md(path) for path in paths)


def top_up_item_eligible(issue: dict[str, Any], priority: str) -> bool:
    """Apply top-up exclusion rules before filing."""
    if priority == "low":
        return False
    if str(issue.get("candidate_scope") or "").strip().lower() == "audit":
        return False
    if candidate_is_deadlock_derived(issue):
        return False
    return not tasks_name_only_docs_tests_or_md(str(issue.get("body") or ""))


def format_top_up_repo_line(
    repo: str,
    *,
    open_count: int,
    target: int,
    filed_now: int,
    agreed_left: int,
    session_filed: int = 0,
    session_left: int = 0,
) -> str:
    base: str
    if agreed_left == 0:
        base = (
            f"{repo}: open={open_count} target={target} filed_now={filed_now}; "
            "0 agreed items left to file"
        )
    else:
        base = (
            f"{repo}: open={open_count} target={target} filed_now={filed_now} "
            f"agreed_left={agreed_left}"
        )
    if session_filed or session_left:
        base += f"; session_filed={session_filed} session_left={session_left}"
    return base


def _parse_iso_date(value: Any) -> date | None:
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def load_product_session_top_up_items(
    state_path: Path,
    *,
    today: date,
    allowed_repos: set[str],
    max_age_days: int = SESSION_TOP_UP_MAX_AGE_DAYS,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Return eligible session queue items and skip notices for stdout."""
    if not state_path.is_file():
        return [], []
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"product-sessions unreadable ({state_path}): {exc}")
        return [], []

    notices: list[str] = []
    enriched: list[dict[str, Any]] = []
    seen_queues: set[str] = set()
    for attempt in state.get("attempts") or []:
        if not isinstance(attempt, dict) or attempt.get("result") != "finished":
            continue
        queue_file = attempt.get("queue_file")
        if not queue_file:
            continue
        queue_path = Path(str(queue_file))
        queue_key = str(queue_path.resolve() if queue_path.is_file() else queue_path)
        if queue_key in seen_queues:
            continue
        seen_queues.add(queue_key)
        attempt_date = _parse_iso_date(attempt.get("date"))
        try:
            queue_payload = json.loads(queue_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        session_date = _parse_iso_date(queue_payload.get("session_date")) or attempt_date
        queue_issues = queue_payload.get("issues", [])
        if not isinstance(queue_issues, list):
            continue
        for raw in queue_issues:
            if not isinstance(raw, dict):
                continue
            repo = str(raw.get("repo", ""))
            title = str(raw.get("title", ""))
            if not repo or not title:
                continue
            if repo not in allowed_repos:
                notices.append(f"{repo}: {title}: product not in top_up.repositories")
                continue
            if session_date is None:
                continue
            age = (today - session_date).days
            if age > max_age_days:
                notices.append(f"{repo}: {title}: too old")
                continue
            priority = candidate_priority(raw)
            if not top_up_item_eligible(raw, priority):
                continue
            labels = [label for label in raw.get("labels", []) if not label.startswith("priority:")]
            enriched.append(
                dict(
                    raw,
                    priority=priority,
                    priority_rank=PRIORITY_ORDER[priority],
                    labels=[*labels, f"priority:{priority}"],
                    top_up_origin=TOP_UP_ORIGIN_SESSION,
                    top_up_source_path=queue_path.resolve(),
                    top_up_session_date=session_date,
                )
            )
    return enriched, notices


def merge_top_up_issue_sources(
    approved: list[dict[str, Any]],
    session_items: list[dict[str, Any]],
    *,
    approved_queue_path: Path,
) -> list[dict[str, Any]]:
    """Combine approved and session candidates with origin metadata for ordering."""
    combined: list[dict[str, Any]] = []
    for issue in approved:
        priority = candidate_priority(issue)
        labels = [label for label in issue.get("labels", []) if not label.startswith("priority:")]
        combined.append(
            dict(
                issue,
                priority=priority,
                priority_rank=PRIORITY_ORDER[priority],
                labels=[*labels, f"priority:{priority}"],
                top_up_origin=TOP_UP_ORIGIN_APPROVED,
                top_up_source_path=approved_queue_path.resolve(),
            )
        )
    combined.extend(session_items)
    return combined


def find_semantic_duplicate(
    candidate: dict[str, Any], open_issues: list[dict[str, Any]]
) -> dict[str, Any] | None:
    scored: list[tuple[float, dict[str, Any]]] = []
    for issue in open_issues:
        if SEMANTIC_DUPLICATE_LABEL not in issue_labels(issue):
            continue
        scored.append((duplicate_similarity(candidate, issue), issue))
    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    best_score, best_issue = scored[0]
    next_score = scored[1][0] if len(scored) > 1 else 0.0
    if (
        best_score >= SEMANTIC_DUPLICATE_THRESHOLD
        and best_score - next_score >= SEMANTIC_DUPLICATE_MARGIN
    ):
        return best_issue
    return None


DEFAULT_LABEL_COLOR = "ededed"
DEFAULT_LABEL_DESCRIPTION = "Auto-created by repo-review upload helper."


def ensure_labels(repo: str, labels: list[str], prefix: list[str]) -> None:
    """Create each label on the target repo if missing.

    For labels in the `LABELS` registry, use the canonical color/description.
    For unknown labels (e.g. a future audit-scope label not yet promoted to
    LABELS), create them with neutral defaults rather than crashing — we'd
    rather have a less-pretty label than block 18 issue uploads on a
    schema-registry mismatch. `gh label create` is a no-op if the label
    already exists, so this is idempotent.
    """
    for label in labels:
        config = LABELS.get(
            label,
            {
                "color": DEFAULT_LABEL_COLOR,
                "description": DEFAULT_LABEL_DESCRIPTION,
            },
        )
        run_command(
            gh_command(
                prefix,
                "label",
                "create",
                label,
                "--repo",
                repo,
                "--color",
                config["color"],
                "--description",
                config["description"],
            )
        )


def add_missing_labels(
    repo: str,
    issue_number: int,
    labels: list[str],
    existing_labels: list[dict[str, Any]],
    prefix: list[str],
) -> None:
    existing = {label.get("name") for label in existing_labels}
    missing = [label for label in labels if label not in existing]
    if not missing:
        return
    run_command(
        gh_command(
            prefix,
            "issue",
            "edit",
            str(issue_number),
            "--repo",
            repo,
            "--add-label",
            ",".join(missing),
        ),
        check=True,
    )


def body_with_item_marker(repo: str, title: str, body: str) -> str:
    """Return the issue body with the per-item marker appended (idempotent)."""
    marker = item_marker(repo, title)
    if body_has_item_marker(body, marker):
        return body
    return f"{body.rstrip()}\n\n{marker}\n"


def create_issue(issue: dict[str, Any], prefix: list[str]) -> str:
    labels = [str(label) for label in issue.get("labels", [])]
    repo = str(issue["repo"])
    title = str(issue["title"])
    args = gh_command(
        prefix,
        "issue",
        "create",
        "--repo",
        repo,
        "--title",
        title,
    )
    for label in labels:
        args.extend(["--label", label])
    # Materialization ledger (#2272): stamp the body with a stable per-item
    # marker so future runs can detect this item was already materialized,
    # including after it is closed.
    body = body_with_item_marker(repo, title, str(issue["body"]))
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".md") as body_file:
        body_file.write(body)
        body_file.flush()
        result = run_command_with_retry(
            [*args, "--body-file", body_file.name],
            label=f"issue-create[{issue['repo']}]",
        )
    return result.stdout.strip()


def approval_body_key(body: str) -> tuple[str, ...]:
    """Allow prose whitespace formatting only; code and every approved word stay fixed."""
    return tuple(
        part if index % 2 else re.sub(r"\s+", " ", part).strip()
        for index, part in enumerate(
            re.split(r"(```.*?```|~~~.*?~~~|`[^`]*`)", body, flags=re.DOTALL)
        )
    )


def role_body_errors(body: str, approved_body: str | None = None) -> list[str]:
    """Apply both the weekly quality bar and the fleet's runnable-acceptance contract."""
    errors = issue_body_quality_errors(body)
    if approved_body is not None and approval_body_key(body) != approval_body_key(approved_body):
        errors.append(
            "role body changed approved content; retain the approved scope and evidence verbatim"
        )
    spec = importlib.util.spec_from_file_location(
        "_repo_review_issue_format",
        Path(__file__).resolve().parents[1] / ".github/scripts/issue_format.py",
    )
    if spec is None or spec.loader is None:
        return errors + ["fleet issue-format validator unavailable"]
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    report = module.validate(body)
    return (
        errors
        + list(report.problems)
        + [f"missing section: {name}" for name in report.missing_required]
    )


def author_issue_batch(
    issues: list[dict[str, Any]], *, output_root: Path
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Optional local authoring; validated original bodies remain each item's fallback."""
    mirror = ORCHESTRATOR_MIRROR
    if not (mirror / "capability_advisor.py").is_file():
        return issues, {"state": "mirror-unavailable"}
    try:
        output_root.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix="batch-", dir=output_root)).resolve()
    except OSError as exc:
        return issues, {"state": "evidence-directory-unavailable", "error": str(exc)}
    receipt: dict[str, Any] = {"state": "baseline", "directory": str(directory), "items": []}

    def invoke(name: str, *args: str, timeout: int = 30) -> subprocess.CompletedProcess[str]:
        try:
            if not (mirror / name).is_file():
                raise FileNotFoundError(f"optional mirror tool unavailable: {name}")
            result = subprocess.run(
                [sys.executable, str(mirror / name), *args],
                cwd=mirror,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            result = subprocess.CompletedProcess([name, *args], 1, "", str(exc))
        (directory / f"{name}.stdout.txt").write_text(result.stdout, encoding="utf-8")
        (directory / f"{name}.stderr.txt").write_text(result.stderr, encoding="utf-8")
        return result

    repos = sorted({str(issue["repo"]) for issue in issues})
    advice_result = invoke(
        "capability_advisor.py",
        "--json",
        "--surface",
        "repo-review-uploader",
        "--repository",
        ",".join(repos),
        f"Author {len(issues)} approved issue bodies for {', '.join(repos)}; preserve each "
        "approved scope, acceptance evidence, title and labels, and validate before filing.",
    )
    try:
        advice = json.loads(advice_result.stdout) if advice_result.returncode == 0 else {}
        if not isinstance(advice, dict):
            advice = {}
    except ValueError:
        advice = {}
    experiment = advice.get("experiment_id")
    capabilities = advice.get("capabilities")
    if not isinstance(capabilities, list):
        capabilities = []
    offered = any(
        isinstance(cap, dict) and cap.get("capability_id") == "role-prompt" for cap in capabilities
    )
    receipt["experiment_id"] = experiment
    receipt["offered"] = offered
    reason = "The advisor did not offer role-prompt for this batch."
    kind = "wrong_match"
    manifests: dict[str, dict[str, Any]] = {}
    role_directory = directory / "role"
    targets = [
        f"{item['repo']}#review-{item_hash(str(item['repo']), str(item['title']))}"
        for item in issues
    ]
    missing_tools = [
        name for name in ("roles.py", "capability_propensity.py") if not (mirror / name).is_file()
    ]
    if offered and missing_tools:
        receipt["missing_tools"] = missing_tools
        reason = "Optional prompt-role tools unavailable: " + ", ".join(missing_tools)
        kind = "precondition_unmet"
    elif offered and len(issues) >= 3:
        batch = [
            {
                "target": target,
                "goal": str(item["title"]),
                "repo": str(item["repo"]),
                "context": "Preserve the complete approved body and evidence verbatim. Only adjust prose "
                "whitespace; do not change code, words, requirements or evidence references.\n"
                + str(item["body"])
                + "\n"
                + json.dumps(item.get("review_evidence_trace", {})),
                "constraints": [
                    "Keep every approved word and code span; substantive rewrites fall back to the original.",
                    "Return an issue_body; do not file issues or change titles/labels.",
                ],
            }
            for target, item in zip(targets, issues, strict=True)
        ]
        batch_file = directory / "batch.json"
        batch_file.write_text(json.dumps(batch, indent=2), encoding="utf-8")
        role_result = invoke(
            "roles.py",
            "prompt",
            "--batch",
            str(batch_file),
            "--output",
            "issue_body",
            "--output-dir",
            str(role_directory),
            "--dispatch",
            "--json",
            timeout=600,
        )
        receipt["role_exit"] = role_result.returncode
        # A partial failure exits nonzero but still publishes valid siblings and failed evidence.
        try:
            manifest = json.loads((role_directory / "manifest.json").read_text(encoding="utf-8"))
            for row in manifest.get("items", []):
                if isinstance(row, dict) and row.get("target") in targets:
                    target = row["target"]
                    if target in manifests:
                        raise ValueError("duplicate target in role manifest")
                    manifests[target] = row
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            receipt["manifest_error"] = str(exc)
            manifests = {}
        receipt["role_manifest"] = str(role_directory / "manifest.json")
        reason, kind = "No role-authored body passed uploader validation.", "precondition_unmet"
    elif offered:
        reason, kind = "The upload batch contains fewer than three new items.", "scope_too_small"

    selected = []
    for target, item in zip(targets, issues, strict=True):
        row = manifests.get(target, {})
        errors: list[str] = []
        body = None
        if row.get("valid") is True and not row.get("errors") and not row.get("role_record_error"):
            try:
                path = Path(row["body_file"]).resolve()
                if not path.is_relative_to(role_directory.resolve()):
                    raise ValueError("body file is outside the retained role directory")
                body = path.read_text(encoding="utf-8")
                errors = role_body_errors(body, str(item["body"]))
            except (OSError, ValueError, TypeError, KeyError) as exc:
                errors = [str(exc)]
        else:
            errors = row.get("errors") or ["no valid role body"]
        used = bool(body and not errors)
        selected.append({**item, "body": body if used else item["body"]})
        receipt["items"].append({"target": target, "used_role": used, "errors": errors})
    receipt["state"] = (
        "role-authored" if any(row["used_role"] for row in receipt["items"]) else "baseline"
    )
    if experiment and receipt["state"] == "baseline":
        decline = invoke(
            "capability_propensity.py",
            "decline",
            "--capability",
            "role-prompt",
            "--experiment",
            str(experiment),
            "--surface",
            "repo-review-uploader",
            "--kind",
            kind,
            "--reason",
            reason,
        )
        receipt["decline"] = {"exit": decline.returncode, "kind": kind, "reason": reason}
    (directory / "upload-authoring.json").write_text(
        json.dumps(receipt, indent=2), encoding="utf-8"
    )
    return selected, receipt


def record_authoring_delivery(receipt: dict[str, Any], index: int, url: str) -> None:
    """Join a used role body to the actual issue identity, never to a synthetic queue ID."""
    if not receipt.get("experiment_id") or not receipt.get("items", [])[index]["used_role"]:
        return
    parts = url.rstrip("/").split("/")
    if len(parts) < 5 or parts[-2] != "issues" or not parts[-1].isdigit():
        return
    target = "/".join(parts[-4:-2]) + "#" + parts[-1]
    try:
        result = subprocess.run(
            [
                sys.executable,
                str(ORCHESTRATOR_MIRROR / "capability_propensity.py"),
                "trigger",
                "--capability",
                "role-prompt",
                "--experiment",
                str(receipt["experiment_id"]),
                "--deliverable",
                target,
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        receipt["items"][index]["trigger"] = {
            "exit": result.returncode,
            "deliverable": target,
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        receipt["items"][index]["trigger"] = {"error": str(exc), "deliverable": target}
    (Path(receipt["directory"]) / "upload-authoring.json").write_text(
        json.dumps(receipt, indent=2), encoding="utf-8"
    )


def _top_up_sort_key(item: dict[str, Any]) -> tuple[int, int, int]:
    session_first = 0 if item.get("top_up_origin") == TOP_UP_ORIGIN_SESSION else 1
    return (item["priority_rank"], session_first, int(item.get("candidate_index", 0)))


def _session_involved_semantic_duplicate(
    candidate: dict[str, Any],
    existing_issues: list[dict[str, Any]],
    selected_this_run: list[dict[str, Any]],
) -> dict[str, Any] | None:
    from_session = candidate.get("top_up_origin") == TOP_UP_ORIGIN_SESSION
    semantic_pool = _existing_issues_for_session_semantic(candidate, existing_issues)
    semantic_existing = find_semantic_duplicate(candidate, semantic_pool)
    if semantic_existing and from_session:
        return semantic_existing
    for picked in selected_this_run:
        if not find_semantic_duplicate(candidate, [picked]):
            continue
        if from_session or picked.get("top_up_origin") == TOP_UP_ORIGIN_SESSION:
            return picked
    return None


def upload_top_up_issues(
    issues: list[dict[str, Any]],
    *,
    prefix: list[str],
    apply: bool,
    top_up: dict[str, Any],
    ledger_path: Path | None = None,
    queue_path: Path | None = None,
    source_cycle: str = "top-up",
    authoring_dir: Path | None = None,
    session_skip_notices: list[str] | None = None,
) -> dict[str, Any]:
    """File approved and session items for configured repositories up to the open-issue target."""
    try:
        from scripts.repo_review_publication.approval_ledger import (
            finding_id,
            prepare_top_up_filing,
            record_prepared_top_up_filing,
        )
    except ModuleNotFoundError:  # pragma: no cover
        from repo_review_publication.approval_ledger import (  # type: ignore[no-redef]
            finding_id,
            prepare_top_up_filing,
            record_prepared_top_up_filing,
        )

    target = int(top_up["target"])
    repo_list = list(top_up["repositories"])
    validate_issue_queue(issues)
    by_repo: dict[str, list[dict[str, Any]]] = {repo: [] for repo in repo_list}
    for issue in issues:
        repo = str(issue.get("repo", ""))
        if repo not in by_repo:
            continue
        if issue.get("top_up_origin") == TOP_UP_ORIGIN_SESSION:
            if issue.get("priority") and issue.get("priority_rank") is not None:
                by_repo[repo].append(issue)
            continue
        priority = candidate_priority(issue)
        if not top_up_item_eligible(issue, priority):
            continue
        labels = [label for label in issue.get("labels", []) if not label.startswith("priority:")]
        by_repo[repo].append(
            dict(
                issue,
                priority=priority,
                priority_rank=PRIORITY_ORDER[priority],
                labels=[*labels, f"priority:{priority}"],
                top_up_origin=TOP_UP_ORIGIN_APPROVED,
                top_up_source_path=(
                    issue.get("top_up_source_path")
                    or (queue_path.resolve() if queue_path else None)
                ),
            )
        )

    summary: dict[str, Any] = {
        "mode": "top-up",
        "apply": apply,
        "target": target,
        "created": [],
        "skipped_duplicates": [],
        "would_create": [],
        "repo_lines": [],
        "semantic_reports": [],
    }
    pending: list[dict[str, Any]] = []
    pending_filings: list[tuple[str, dict[str, Any]]] = []
    labels_by_repo: dict[str, list[str]] = {}
    for notice in session_skip_notices or []:
        print(notice)

    for repo in repo_list:
        eligible = sorted(by_repo[repo], key=_top_up_sort_key)
        existing_issues = fetch_top_up_issues(repo, prefix)
        open_count = count_open_repo_review_markers(existing_issues)
        existing_by_title = {item.get("title"): item for item in existing_issues}
        slots = max(0, target - open_count)
        selected = 0
        agreed_left = 0
        session_filed = 0
        session_left = sum(
            1 for item in eligible if item.get("top_up_origin") == TOP_UP_ORIGIN_SESSION
        )
        selected_this_run: list[dict[str, Any]] = []
        if apply and slots:
            labels_by_repo[repo] = sorted(
                {label for issue in eligible for label in issue.get("labels", [])}
            )

        for issue in eligible:
            title = str(issue["title"])
            from_session = issue.get("top_up_origin") == TOP_UP_ORIGIN_SESSION
            existing = find_marker_duplicate(issue, existing_issues) or existing_by_title.get(title)
            if existing:
                summary["skipped_duplicates"].append(
                    {
                        "repo": repo,
                        "title": title,
                        "number": existing.get("number"),
                        "url": existing.get("url"),
                    }
                )
                if from_session:
                    session_left -= 1
                continue
            session_semantic = _session_involved_semantic_duplicate(
                issue, existing_issues, selected_this_run
            )
            if session_semantic:
                print(f"{repo}: {title}: duplicate")
                if from_session:
                    session_left -= 1
                else:
                    agreed_left += 1
                continue
            if selected >= slots:
                if from_session:
                    print(f"{repo}: {title}: no free place")
                    session_left -= 1
                else:
                    agreed_left += 1
                continue
            semantic = find_semantic_duplicate(issue, existing_issues)
            if semantic:
                report = (
                    f"semantic-duplicate: candidate={title!r} existing={semantic.get('title')!r}"
                )
                summary["semantic_reports"].append(report)
                print(report)
            if apply:
                source_path = issue.get("top_up_source_path")
                if source_path:
                    identity = finding_id(repo, title)
                    filing = prepare_top_up_filing(
                        identity=identity,
                        source_queue_path=Path(source_path),
                        source_cycle=source_cycle,
                        authority="repo-review top-up upload",
                        source_origin=issue["top_up_origin"],
                    )
                    pending_filings.append((identity, filing))
                elif ledger_path is not None:
                    raise ValueError(f"Top-up filing requires a source queue for {repo}: {title}")
                pending.append(issue)
            else:
                summary["would_create"].append({"repo": repo, "title": title})
                if not from_session:
                    agreed_left += 1
            selected += 1
            if from_session:
                if apply:
                    session_filed += 1
                session_left -= 1
            selected_this_run.append(issue)
            synthetic = {
                "title": title,
                "body": body_with_item_marker(repo, title, str(issue["body"])),
                "labels": [{"name": label} for label in issue["labels"]],
                "review_evidence_trace": issue.get("review_evidence_trace"),
                "top_up_origin": issue.get("top_up_origin"),
            }
            existing_issues.append(synthetic)
            existing_by_title[title] = synthetic

        line = format_top_up_repo_line(
            repo,
            open_count=open_count,
            target=target,
            filed_now=selected if apply else 0,
            agreed_left=agreed_left,
            session_filed=session_filed,
            session_left=session_left,
        )
        summary["repo_lines"].append(line)

    for repo, labels in labels_by_repo.items():
        ensure_labels(repo, labels, prefix)
    if pending and apply:
        authored, receipt = author_issue_batch(
            pending, output_root=authoring_dir or Path("docs/reports/repo-review/prompt-authoring")
        )
        summary["authoring"] = receipt
        for index, issue in enumerate(authored):
            url = create_issue(issue, prefix)
            summary["created"].append({"repo": issue["repo"], "title": issue["title"], "url": url})
            if ledger_path is not None:
                identity, filing = pending_filings[index]
                record_prepared_top_up_filing(
                    ledger_path, identity=identity, issue_url=url, filing=filing
                )
                summary["ledger_updated"] = True
            record_authoring_delivery(receipt, index, url)
    for line in summary["repo_lines"]:
        print(line)
    return summary


def upload_issues(
    issues: list[dict[str, Any]],
    *,
    prefix: list[str],
    apply: bool,
    repo_filter: set[str] | None = None,
    authoring_dir: Path | None = None,
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "apply": apply,
        "created": [],
        "skipped_duplicates": [],
        "would_create": [],
    }
    by_repo: dict[str, list[dict[str, Any]]] = {}
    validate_issue_queue(issues)
    for issue in issues:
        repo = str(issue.get("repo", ""))
        if not repo:
            continue
        if repo_filter and repo not in repo_filter:
            continue
        by_repo.setdefault(repo, []).append(issue)

    pending: list[dict[str, Any]] = []
    for repo, repo_issues in sorted(by_repo.items()):
        # `existing_issues` now includes recently-closed issues (#2272), so a
        # re-run after items were materialized-and-closed does not recreate them.
        existing_issues = fetch_open_issues(repo, prefix)
        open_by_title = {item.get("title"): item for item in existing_issues}
        labels = sorted({label for issue in repo_issues for label in issue.get("labels", [])})
        if apply:
            ensure_labels(repo, labels, prefix)
        for issue in repo_issues:
            title = str(issue["title"])
            # Dedup precedence: per-item marker (exact identity, open OR closed)
            # > exact title > token-Jaccard semantic match.
            existing = (
                find_marker_duplicate(issue, existing_issues)
                or open_by_title.get(title)
                or find_semantic_duplicate(issue, existing_issues)
            )
            if existing:
                if apply and existing.get("number") is not None:
                    add_missing_labels(
                        repo,
                        int(existing["number"]),
                        [str(label) for label in issue.get("labels", [])],
                        existing.get("labels", []),
                        prefix,
                    )
                summary["skipped_duplicates"].append(
                    {
                        "repo": repo,
                        "title": title,
                        "number": existing.get("number"),
                        "url": existing.get("url"),
                    }
                )
                continue
            if not apply:
                summary["would_create"].append({"repo": repo, "title": title})
                continue
            pending.append(issue)
            # Preserve same-batch duplicate suppression before optional authoring changes wording.
            existing_issues.append(
                {"title": title, "body": body_with_item_marker(repo, title, str(issue["body"]))}
            )
            open_by_title[title] = existing_issues[-1]
    if pending:
        authored, receipt = author_issue_batch(
            pending, output_root=authoring_dir or Path("docs/reports/repo-review/prompt-authoring")
        )
        summary["authoring"] = receipt
        snapshots: dict[str, list[dict[str, Any]]] = {}
        for index, issue in enumerate(authored):
            # Authoring can take minutes; another uploader may have filed the original meanwhile.
            repo_name = str(issue["repo"])
            if repo_name not in snapshots:
                snapshots[repo_name] = fetch_open_issues(repo_name, prefix)
            current = snapshots[repo_name]
            original = pending[index]
            existing = (
                find_marker_duplicate(original, current)
                or next((row for row in current if row.get("title") == original["title"]), None)
                or find_semantic_duplicate(original, current)
            )
            if existing:
                add_missing_labels(
                    str(issue["repo"]),
                    int(existing["number"]),
                    [str(label) for label in issue.get("labels", [])],
                    existing.get("labels", []),
                    prefix,
                )
                summary["skipped_duplicates"].append(
                    {
                        "repo": issue["repo"],
                        "title": issue["title"],
                        "number": existing["number"],
                        "url": existing.get("url"),
                    }
                )
                continue
            url = create_issue(issue, prefix)
            summary["created"].append({"repo": issue["repo"], "title": issue["title"], "url": url})
            record_authoring_delivery(receipt, index, url)
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--queue",
        type=Path,
        default=Path("docs/reports/repo-review/approved-issue-queue.json"),
        help="Path to approved-issue-queue.json (default: the path the "
        "final evaluator pass writes)",
    )
    parser.add_argument(
        "--gh-prefix",
        default="gh",
        help="Command prefix for GitHub CLI calls, e.g. 'gh' or 'detached-net.sh gh'",
    )
    parser.add_argument("--repo", action="append", default=[], help="Limit upload to this repo.")
    parser.add_argument(
        "--authoring-dir", type=Path, help="Retain optional role bodies and failure manifests here."
    )
    parser.add_argument(
        "--feedback",
        type=Path,
        default=Path("config/repo_review_feedback.json"),
        help="Feedback config (top_up block) for --top-up mode.",
    )
    parser.add_argument(
        "--ledger",
        type=Path,
        help="Approval ledger for --top-up --apply (default: approval-ledger.json beside the queue).",
    )
    parser.add_argument(
        "--product-sessions",
        type=Path,
        help=(
            "Product session state for --top-up "
            "(default: docs/reports/repo-review/product-sessions.json)."
        ),
    )
    parser.add_argument(
        "--top-up",
        action="store_true",
        help="Top up open repo-review issues per config/repo_review_feedback.json top_up.",
    )
    parser.add_argument("--apply", action="store_true", help="Create/edit issues on GitHub.")
    parser.add_argument("--extend-pick", metavar="ID", help="Upload only this monthly proposal.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    extend_pick = getattr(args, "extend_pick", None)
    improvements = args.queue.with_name("improvements.json")
    try:
        if extend_pick is not None and resolve_extend_pick is None:
            raise RuntimeError(
                "--extend-pick requires repo_review_improvements module to be available"
            )
        if extend_pick is not None and args.top_up:
            raise ValueError("cannot pass both --extend-pick and --top-up")
        metadata = json.loads(args.queue.read_text(encoding="utf-8"))
        hold = metadata.get("intake_hold", {})
        if not isinstance(hold, dict):
            raise ValueError("Invalid intake hold metadata; upload refused")
        if "active" in hold and not isinstance(hold["active"], bool):
            raise ValueError("Invalid intake hold state; upload refused")
        if "upload_allowed" in metadata and not isinstance(metadata["upload_allowed"], bool):
            raise ValueError("Invalid upload permission; upload refused")
        if args.apply and (hold.get("active") is True or metadata.get("upload_allowed") is False):
            raise ValueError("Owner intake hold active; upload refused before any GitHub mutation")
        if args.apply and metadata.get("approval_scope_conflicts"):
            raise ValueError("Unresolved approved scope conflicts; reconcile before upload")
        if extend_pick is not None:
            picked_issue = resolve_extend_pick(improvements, extend_pick, date.today())
            issues = [picked_issue]
            if args.repo and picked_issue["repo"] not in args.repo:
                raise ValueError(f"{extend_pick} is outside the requested repository filter")
            validate_issue_queue(issues)
            summary = upload_issues(
                issues,
                prefix=shlex.split(args.gh_prefix),
                apply=args.apply,
                repo_filter=set(args.repo) if args.repo else None,
                authoring_dir=getattr(args, "authoring_dir", None),
            )
            if args.apply and (summary["created"] or summary["skipped_duplicates"]):
                record_extend_pick(improvements, extend_pick)
        else:
            issues = load_queue(args.queue)
            if args.top_up:
                top_up = load_top_up_config(args.feedback)
                if args.repo:
                    allowed = set(args.repo)
                    top_up = {
                        **top_up,
                        "repositories": [
                            repo for repo in top_up["repositories"] if repo in allowed
                        ],
                    }
                sessions_path = args.product_sessions or DEFAULT_PRODUCT_SESSIONS_STATE
                session_items, session_notices = load_product_session_top_up_items(
                    sessions_path,
                    today=date.today(),
                    allowed_repos=set(top_up["repositories"]),
                )
                combined = merge_top_up_issue_sources(
                    issues,
                    session_items,
                    approved_queue_path=args.queue,
                )
                summary = upload_top_up_issues(
                    combined,
                    prefix=shlex.split(args.gh_prefix),
                    apply=args.apply,
                    top_up=top_up,
                    ledger_path=args.ledger or args.queue.with_name("approval-ledger.json"),
                    queue_path=args.queue,
                    source_cycle=str(metadata.get("generated_on") or "top-up"),
                    authoring_dir=getattr(args, "authoring_dir", None),
                    session_skip_notices=session_notices,
                )
            else:
                summary = upload_issues(
                    issues,
                    prefix=shlex.split(args.gh_prefix),
                    apply=args.apply,
                    repo_filter=set(args.repo) if args.repo else None,
                    authoring_dir=getattr(args, "authoring_dir", None),
                )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
