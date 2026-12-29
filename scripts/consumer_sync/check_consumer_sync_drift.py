#!/usr/bin/env python3
"""Check consumer repos for drift against manifest-defined templates."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import requests
import yaml

try:
    from scripts.list_registered_consumer_repos import extract_repos
    from scripts.sync_manifest_compiler import (
        COPY_SYNCED_SECTIONS,
        CompiledManifest,
        ManifestCompileError,
        ManifestEntry,
        compile_manifest,
        resolve_source_path,
    )
except ImportError:  # Direct run: put the root of scripts/ on sys.path.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from list_registered_consumer_repos import extract_repos  # type: ignore[no-redef]
    from sync_manifest_compiler import (  # type: ignore[no-redef]
        COPY_SYNCED_SECTIONS,
        CompiledManifest,
        ManifestCompileError,
        ManifestEntry,
        compile_manifest,
        resolve_source_path,
    )

CONSUMER_REGISTRY = (
    Path(__file__).resolve().parents[2] / ".github/workflows/maint-68-sync-consumer-repos.yml"
)
REPORT_SCHEMA = "workflows-consumer-sync-drift/v1"
SUMMARY_ITEM_LIMIT = 50
CONTENT_ERROR_THRESHOLD = 5
SYNC_BRANCH_PREFIX = "sync/workflows-"
SYNC_CANDIDATE_BRANCH = "sync/workflows-candidate"
SYNC_DELIVERY_BRANCH = "sync/workflows-delivery"
# Longest scheduled gap between Monday 05:00 UTC and Thursday 05:00 UTC Maint 68
# runs is 96 hours (Thursday to Monday), plus 12 hours delivery margin = 108 hours.
SYNC_COVERAGE_MAX_AGE = timedelta(hours=108)
CANARY_DELIVERY_MAX_AGE = timedelta(hours=24)
# "draining": pending delivery or uncovered within the lease; Maint 68 is still the drain.
PASSING_STATUSES = frozenset({"converged", "covered", "draining"})
TOKEN_ENV_ORDER = (
    "DRIFT_TOKEN",
    "SERVICE_BOT_PAT",
    "OWNER_PR_PAT",
    "ACTIONS_BOT_PAT",
    "AGENTS_AUTOMATION_PAT",
    "GITHUB_TOKEN",
    "GH_TOKEN",
)
TOKEN_PROBE_REPO_LIMIT = 3
TOKEN_PROBE_PATH_LIMIT = 16


def join_remote_path(base: str, *parts: object) -> str:
    """Join manifest target fragments without creating API paths with doubled slashes."""
    fragments = [str(base).strip("/")]
    fragments.extend(str(part).strip("/") for part in parts if str(part))
    return "/".join(fragment for fragment in fragments if fragment)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check consumer repos for drift against Workflows templates and manifest entries."
    )
    parser.add_argument(
        "--repos",
        help="Comma-separated list of repos to check (owner/name).",
    )
    parser.add_argument(
        "--manifest",
        default=".github/sync-manifest.yml",
        help="Path to sync manifest.",
    )
    parser.add_argument(
        "--canaries",
        default="config/consumer_sync_canaries.json",
        help="Path to the configured consumer sync canary set.",
    )
    parser.add_argument(
        "--summary",
        default=os.environ.get("GITHUB_STEP_SUMMARY", ""),
        help="Optional path to write a summary markdown.",
    )
    parser.add_argument(
        "--deliveries-json",
        default=os.environ.get("CONSUMER_SYNC_DELIVERIES_JSON", ""),
        help=(
            "JSON list of successful Maint 68 promote runs ({plan_id, created_at}). "
            "Without it, uncovered drift is blocking at once (the pre-delivery-anchor rule)."
        ),
    )
    parser.add_argument(
        "--uncovered-clock",
        default=os.environ.get("CONSUMER_SYNC_UNCOVERED_CLOCK", ""),
        help="JSON file holding when each repo was first seen uncovered; read, then rewritten.",
    )
    parser.add_argument(
        "--write-deliveries",
        default="",
        help="Only write the Maint 68 delivery history to this path, then exit.",
    )
    parser.add_argument(
        "--report-json",
        default=os.environ.get("CONSUMER_SYNC_DRIFT_REPORT_JSON", ""),
        help="Optional path to write a machine-readable drift report.",
    )
    return parser.parse_args()


def resolve_repos(raw: str | None) -> list[str]:
    if raw:
        return [item.strip() for item in raw.split(",") if item.strip()]
    env_repos = os.environ.get("REGISTERED_CONSUMER_REPOS", "")
    repos = [item.strip() for item in env_repos.splitlines() if item.strip()]
    return repos


def resolve_candidate_repos(
    path: str, registered_repos: list[str], requested_repos: list[str] | None = None
) -> set[str]:
    """Validate fleet canaries, then select those in the requested comparison scope."""
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    canaries = config.get("canaries") if isinstance(config, dict) else None
    if not isinstance(canaries, list):
        raise ValueError("consumer sync canary config has no canaries list")
    repos = {
        str(item.get("repo", ""))
        for item in canaries
        if isinstance(item, dict) and item.get("repo")
    }
    registered = set(registered_repos)
    if not repos or not repos <= registered:
        raise ValueError("consumer sync canaries must be registered repositories")
    if requested_repos is None:
        return repos
    requested = set(requested_repos)
    if not requested <= registered:
        raise ValueError("selected consumer repositories must be registered")
    return repos & requested


def local_path_for(source: str, section: str | None = None) -> Path | None:
    """Compatibility wrapper around the compiler's canonical resolver."""
    return resolve_source_path(source, section, repo_root=Path("."))


def git_blob_hash(content: bytes) -> str:
    """Return the Git object SHA for file content without fetching the remote blob."""
    header = f"blob {len(content)}\0".encode()
    return hashlib.sha1(header + content).hexdigest()


def comparable_lines(text: str) -> list[str]:
    """Lines after leading comment/blank header lines, matching maint-68's
    `comparable_lines`. The syncer compares files header-insensitively, so a
    difference only in leading blank/`#` lines is something it never rewrites.
    EOL-insensitive via splitlines()."""
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if stripped == "" or stripped.startswith("#"):
            index += 1
            continue
        break
    return lines[index:]


def remote_blob_text(session: requests.Session, repo: str, sha: str) -> str | None:
    """Fetch a remote blob's UTF-8 text by SHA, or None if it can't be fetched or
    decoded (e.g. binary, API error) -- caller falls back to the raw-bytes verdict."""
    try:
        response = session.get(f"https://api.github.com/repos/{repo}/git/blobs/{sha}")
        if response.status_code != 200:
            return None
        data = response.json()
        if data.get("encoding") != "base64":
            return None
        return base64.b64decode(data.get("content", "")).decode("utf-8")
    except (ValueError, UnicodeDecodeError, requests.RequestException):
        return None


def sorted_items(values: set[str]) -> list[str]:
    return sorted(values)


def manifest_skip_reason(entry: ManifestEntry, repo: str) -> str:
    """Return the manifest-declared ineligibility reason for a repo, if any."""
    if entry.include_repos and repo not in entry.include_repos:
        return "Manifest include_repos excludes repo"
    for skip in entry.skip_repos:
        if skip.repo == repo:
            return skip.reason or "Manifest skip for repo"
    return ""


def repo_overwrites_create_only(entry: ManifestEntry, repo: str) -> bool:
    """Return whether repo should be drift-checked for create_only entries."""
    return repo in entry.overwrite_repos


def gate_pull_request_types(text: str) -> set[str]:
    """Read activity types without YAML 1.1 interpreting the `on` key as True."""
    try:
        workflow = yaml.load(text, Loader=yaml.BaseLoader)
        types = workflow["on"]["pull_request"]["types"]
    except (yaml.YAMLError, KeyError, TypeError) as exc:
        raise ValueError("invalid or absent pull_request.types") from exc
    if not isinstance(types, list) or not types or not all(isinstance(t, str) for t in types):
        raise ValueError("invalid or absent pull_request.types")
    return set(types)


def gate_trigger_lines(
    repos: list[str],
    entry: ManifestEntry,
    remote_trees: dict[str, dict[str, dict[str, object]]],
    read_blob: Callable[[str, str], str | None],
) -> list[str]:
    """Report trigger drift as FYI, including create-only Gates, without sync authority."""
    source = Path(entry.resolved_source)
    try:
        local_bytes = source.read_bytes()
        expected = gate_pull_request_types(local_bytes.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return ["gate triggers: unknown (template unreadable or invalid)"]

    lines: list[str] = []
    checked = 0
    all_match = True
    for repo in repos:
        if entry.include_repos and repo not in entry.include_repos:
            continue
        custom_gate = any(skip.repo == repo for skip in entry.skip_repos)
        label = f"gate triggers: {repo}"
        if custom_gate:
            label += " (custom gate, never overwritten)"
        checked += 1
        remote = remote_trees.get(repo, {}).get(entry.target)
        if not remote or remote.get("type") != "blob" or not remote.get("sha"):
            lines.append(f"gate triggers: {repo} unknown (Gate/tree unavailable)")
            all_match = False
            continue
        if remote["sha"] == git_blob_hash(local_bytes):
            if custom_gate:
                lines.append(f"{label} matches")
            continue
        text = read_blob(repo, str(remote["sha"]))
        if text is None:
            lines.append(f"gate triggers: {repo} unknown (Gate unreadable)")
            all_match = False
            continue
        try:
            actual = gate_pull_request_types(text)
        except ValueError:
            lines.append(f"gate triggers: {repo} unknown (invalid pull_request.types)")
            all_match = False
            continue
        extra, missing = sorted(actual - expected), sorted(expected - actual)
        if extra or missing:
            all_match = False
            line = f"{label} extra={extra}"
            if missing:
                line += f" missing={missing}"
            lines.append(line)
        elif custom_gate:
            lines.append(f"{label} matches")
    if all_match:
        lines.append("gate triggers: all match" if checked else "gate triggers: no eligible repos")
    return lines


def token_candidates(env: dict[str, str] | None = None) -> list[dict[str, str]]:
    """Return deduplicated token candidates without exposing token values."""
    values = env if env is not None else os.environ
    candidates: list[dict[str, str]] = []
    seen: set[str] = set()
    for source in TOKEN_ENV_ORDER:
        token = str(values.get(source, "")).strip()
        if not token or token in seen:
            continue
        seen.add(token)
        candidates.append({"source": source, "token": token})
    return candidates


def response_message(response: object) -> str:
    try:
        payload = response.json()  # type: ignore[attr-defined]
    except Exception:
        return ""
    if isinstance(payload, dict):
        message = payload.get("message")
        if isinstance(message, str):
            return message
    return ""


def response_failure_reason(response: object) -> str:
    status_code = getattr(response, "status_code", "unknown")
    headers = getattr(response, "headers", {}) or {}
    remaining = str(headers.get("x-ratelimit-remaining", ""))
    message = response_message(response)
    if str(status_code) == "403" and remaining == "0":
        return "rate_limited"
    if message:
        return f"HTTP {status_code}: {message}"
    return f"HTTP {status_code}"


def session_for_token(token: str, session_factory=requests.Session) -> requests.Session:
    session = session_factory()
    session.headers.update(
        {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
        }
    )
    return session


def probe_targets(compiled: CompiledManifest, sections: list[str]) -> list[str]:
    targets: list[str] = []
    for section in sections:
        section_target = ""
        for entry in compiled.section(section):
            if entry.sync_mode == "create_only":
                continue
            local_path = Path(entry.resolved_source)
            if not local_path.exists():
                continue
            if entry.is_directory or local_path.is_dir():
                first_child = next(
                    (child for child in sorted(local_path.rglob("*")) if child.is_file()), None
                )
                if first_child:
                    section_target = join_remote_path(
                        entry.target, first_child.relative_to(local_path)
                    )
            else:
                section_target = entry.target
            if section_target:
                targets.append(section_target)
                break
        if len(targets) >= TOKEN_PROBE_PATH_LIMIT:
            return targets
    return targets


def select_read_token(
    *,
    candidates: list[dict[str, str]],
    repos: list[str],
    paths: list[str],
    session_factory=requests.Session,
) -> tuple[requests.Session | None, dict[str, object]]:
    """Select a token that can read consumer repo contents, with safe diagnostics."""
    diagnostics: dict[str, object] = {
        "schema": "workflows-drift-token-selection/v1",
        "attempted_sources": [candidate["source"] for candidate in candidates],
        "selected_source": "",
        "rejected": [],
        "probe_repos": repos[:TOKEN_PROBE_REPO_LIMIT],
        "probe_paths": paths[:TOKEN_PROBE_PATH_LIMIT],
    }
    rejected = diagnostics["rejected"]
    assert isinstance(rejected, list)

    if not candidates:
        diagnostics["error"] = "no_token_candidates"
        return None, diagnostics
    if not repos:
        diagnostics["error"] = "no_repos_to_probe"
        return None, diagnostics

    probe_paths = paths[:TOKEN_PROBE_PATH_LIMIT] or [""]
    for candidate in candidates:
        source = candidate["source"]
        session = session_for_token(candidate["token"], session_factory=session_factory)
        first_failure = ""
        for repo in repos[:TOKEN_PROBE_REPO_LIMIT]:
            try:
                repo_response = session.get(f"https://api.github.com/repos/{repo}")
            except requests.RequestException as exc:
                # Exception messages may contain request headers or other private details.
                first_failure = first_failure or (
                    f"repo preflight failed for {repo}: request failed ({type(exc).__name__})"
                )
                continue
            if repo_response.status_code >= 400:
                first_failure = (
                    first_failure
                    or f"repo preflight failed for {repo}: {response_failure_reason(repo_response)}"
                )
                continue
            for path in probe_paths:
                if not path:
                    diagnostics["selected_source"] = source
                    return session, diagnostics
                try:
                    content_response = session.get(
                        f"https://api.github.com/repos/{repo}/contents/{path}"
                    )
                except requests.RequestException as exc:
                    first_failure = first_failure or (
                        f"content preflight failed for {repo}/contents/{path}: "
                        f"request failed ({type(exc).__name__})"
                    )
                    continue
                if content_response.status_code in {200, 404}:
                    diagnostics["selected_source"] = source
                    diagnostics["probe_repo"] = repo
                    diagnostics["probe_path"] = path
                    return session, diagnostics
                first_failure = (
                    first_failure
                    or f"content preflight failed for {repo}/{path}: "
                    f"{response_failure_reason(content_response)}"
                )
        rejected.append({"source": source, "reason": first_failure or "no readable probe target"})

    diagnostics["error"] = "no_usable_token"
    return None, diagnostics


def split_report_item(item: str) -> tuple[str, str]:
    repo, separator, detail = item.partition(": ")
    if not separator:
        return "", item
    return repo, detail


def path_prefix(detail: str) -> str:
    path = detail.split(" (", 1)[0].strip()
    parts = [part for part in path.split("/") if part]
    if not parts:
        return "unknown"
    if parts[0] == ".github" and len(parts) > 1:
        return "/".join(parts[:2])
    if len(parts) > 1 and parts[0] in {"scripts", "tools", "docs", "templates"}:
        return "/".join(parts[:2])
    return parts[0]


def build_repo_summaries(
    *,
    repos: list[str],
    drift: set[str],
    missing: set[str],
    errors: set[str],
    obsolete: set[str],
) -> dict[str, dict[str, int]]:
    summaries = {
        repo: {"drift": 0, "missing": 0, "errors": 0, "obsolete": 0} for repo in sorted(repos)
    }
    for category, items in (
        ("drift", drift),
        ("missing", missing),
        ("errors", errors),
        ("obsolete", obsolete),
    ):
        for item in items:
            repo, _detail = split_report_item(item)
            if not repo:
                continue
            summaries.setdefault(repo, {"drift": 0, "missing": 0, "errors": 0, "obsolete": 0})
            summaries[repo][category] += 1
    return summaries


def build_prefix_counts(items: set[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        _repo, detail = split_report_item(item)
        prefix = path_prefix(detail)
        counts[prefix] = counts.get(prefix, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def build_top_repo_gaps(
    repo_summaries: dict[str, dict[str, int]], limit: int = 10
) -> list[dict[str, object]]:
    gaps: list[dict[str, object]] = []
    for repo, counts in repo_summaries.items():
        total = sum(
            int(counts.get(category, 0)) for category in ("drift", "missing", "errors", "obsolete")
        )
        if total <= 0:
            continue
        gaps.append({"repo": repo, "total": total, **counts})
    return sorted(gaps, key=lambda item: (-int(item["total"]), str(item["repo"])))[:limit]


def read_sync_marker(body: str, marker: str) -> dict[str, object]:
    """Read one producer-owned JSON comment using its canonical line format."""
    prefix = f"<!-- {marker} "
    lines = [line for line in body.splitlines() if line.startswith(prefix)]
    if len(lines) != 1 or not lines[0].endswith(" -->"):
        return {}
    try:
        value = json.loads(lines[0][len(prefix) : -4])
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def observed_sync_plan_id(
    item: dict[str, object], *, repo: str, branch: str, head_sha: object, head_repo: object
) -> str | None:
    """Bind existing producer metadata to the API's same-repository PR head."""
    base = item.get("base")
    base_repo = base.get("repo") if isinstance(base, dict) else None
    if (
        branch not in {SYNC_CANDIDATE_BRANCH, SYNC_DELIVERY_BRANCH}
        or head_repo != repo
        or not isinstance(base_repo, dict)
        or base_repo.get("full_name") != repo
        or not isinstance(head_sha, str)
        or not re.fullmatch(r"[0-9a-f]{40}", head_sha)
    ):
        return None
    labels = item.get("labels")
    label_names = (
        {str(label.get("name", "")).lower() for label in labels if isinstance(label, dict)}
        if isinstance(labels, list)
        else set()
    )
    if not {"sync", "automated"} <= label_names or label_names.isdisjoint(
        {
            "workflow:source-sync",
            "workflow_source_sync",
            "workflow:source-maintenance",
            "workflow_source_maintenance",
        }
    ):
        return None
    body = item.get("body")
    if not isinstance(body, str):
        return None

    metadata = read_sync_marker(body, "workflows-consumer-sync:v1")
    delivery = read_sync_marker(body, "sync-pr-delivery-record:v1")
    plan_id = metadata.get("plan_id")
    source_commit = metadata.get("source_commit")
    if (
        metadata.get("schema") == "workflows-consumer-sync-pr/v1"
        and metadata.get("source_repository") == "stranske/Workflows"
        and metadata.get("consumer_repo") == repo
        and metadata.get("sync_branch") == branch
        and isinstance(source_commit, str)
        and re.fullmatch(r"[0-9a-f]{40}", source_commit)
        and metadata.get("source_sha") == source_commit
        and isinstance(plan_id, str)
        and re.fullmatch(r"sha256:[0-9a-f]{64}", plan_id)
        and delivery.get("schema") == "sync-pr-delivery-record/v1"
        and delivery.get("repository") == repo
        and delivery.get("plan_id") == plan_id
        and delivery.get("source_commit") == source_commit
        and delivery.get("head_observed_sha") == head_sha
        and parse_github_timestamp(delivery.get("head_observed_at")) is not None
        and delivery.get("delivery_state") in ("staging", "reviewing", "sealed")
        and not delivery.get("terminal_disposition")
    ):
        return plan_id
    return None


def fetch_open_sync_prs(
    session: requests.Session, repo: str
) -> tuple[list[dict[str, object]], str | None]:
    """Return open Workflows sync PRs for a consumer repo, or a non-fatal lookup error."""
    try:
        response = session.get(f"https://api.github.com/repos/{repo}/pulls?state=open&per_page=50")
    except requests.RequestException as exc:
        return [], f"{repo}: sync PR lookup failed (requests.{type(exc).__name__})"
    if response.status_code >= 400:
        return [], f"{repo}: sync PR lookup failed ({response_failure_reason(response)})"

    prs: list[dict[str, object]] = []
    for item in response.json() or []:
        if not isinstance(item, dict):
            continue
        head = item.get("head") if isinstance(item.get("head"), dict) else {}
        branch = str(head.get("ref", "")).strip()
        if not branch.startswith(SYNC_BRANCH_PREFIX):
            continue
        head_repo = head.get("repo") if isinstance(head.get("repo"), dict) else {}
        plan_id = observed_sync_plan_id(
            item,
            repo=repo,
            branch=branch,
            head_sha=head.get("sha"),
            head_repo=head_repo.get("full_name"),
        )
        prs.append(
            {
                "repo": repo,
                "number": item.get("number"),
                "title": item.get("title", ""),
                "url": item.get("html_url", ""),
                "branch": branch,
                "head_sha": head.get("sha", ""),
                "head_repo": head_repo.get("full_name", ""),
                "created_at": item.get("created_at", ""),
                "updated_at": item.get("updated_at", ""),
                **({"plan_id": plan_id} if plan_id else {}),
            }
        )
    prs.sort(
        key=lambda item: (
            str(item.get("repo", "")),
            str(item.get("created_at", "")),
            int(item.get("number") or 0),
        ),
        reverse=True,
    )
    return prs, None


def sync_pr_coverage_max_age(repo: str, candidate_repos: set[str]) -> timedelta:
    """Open current-plan sync PR lease: 24h for configured canaries, 108h for everyone else."""
    if repo in candidate_repos:
        return CANARY_DELIVERY_MAX_AGE
    return SYNC_COVERAGE_MAX_AGE


_PR_HOLD_STATE_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      mergeStateStatus
      reviewThreads(first: 100, after: $cursor) {
        pageInfo { hasNextPage endCursor }
        nodes { isResolved isOutdated }
      }
    }
  }
}
"""


def fetch_pull_request_hold_state(
    session: requests.Session, repo: str, number: int
) -> dict[str, object]:
    """Read mergeStateStatus and unresolved review-thread count for a consumer sync PR."""
    owner, name = repo.split("/", 1)
    cursor: str | None = None
    merge_state: object = None
    open_threads = 0
    while True:
        payload = {
            "query": _PR_HOLD_STATE_QUERY,
            "variables": {"owner": owner, "name": name, "number": number, "cursor": cursor},
        }
        try:
            response = session.post("https://api.github.com/graphql", json=payload, timeout=30)
            response.raise_for_status()
            data = response.json()
        except (requests.RequestException, ValueError):
            return {}
        if not isinstance(data, dict) or data.get("errors"):
            return {}
        pull = (
            data.get("data", {}).get("repository", {}).get("pullRequest")
            if isinstance(data.get("data"), dict)
            else None
        )
        if not isinstance(pull, dict):
            return {}
        merge_state = pull.get("mergeStateStatus")
        threads = pull.get("reviewThreads")
        nodes = threads.get("nodes") if isinstance(threads, dict) else None
        if isinstance(nodes, list):
            for thread in nodes:
                if (
                    isinstance(thread, dict)
                    and not thread.get("isResolved")
                    and not thread.get("isOutdated")
                ):
                    open_threads += 1
        page = threads.get("pageInfo") if isinstance(threads, dict) else None
        if isinstance(page, dict) and page.get("hasNextPage") and page.get("endCursor"):
            cursor = str(page["endCursor"])
            continue
        break
    return {
        "mergeStateStatus": merge_state,
        "open_review_thread_count": open_threads,
    }


def enrich_canary_sync_pr_hold_state(
    session: requests.Session,
    prs: list[dict[str, object]],
    candidate_repos: set[str],
) -> None:
    """Attach merge/review hold facts to open sync PRs in configured canary repositories."""
    for pr in prs:
        repo = str(pr.get("repo", ""))
        if repo not in candidate_repos:
            continue
        number = pr.get("number")
        if not isinstance(number, int):
            continue
        if pr.get("mergeStateStatus") is not None and "open_review_thread_count" in pr:
            continue
        pr.update(fetch_pull_request_hold_state(session, repo, number))


def parse_github_timestamp(value: object) -> datetime | None:
    """Parse GitHub's UTC timestamp shape without making malformed data current."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


def build_remediation_states(
    *,
    repos: list[str],
    drift: set[str],
    missing: set[str],
    errors: set[str],
    obsolete: set[str],
    open_sync_prs: list[dict[str, object]],
    sync_pr_lookup_errors: list[str],
    expected_branch: str,
    current_plan_id: str,
    candidate_repos: set[str] | None = None,
    global_errors: list[str] | None = None,
    deliveries: list[dict[str, object]] | None = None,
    now: datetime | None = None,
) -> dict[str, dict[str, object]]:
    """Classify drift using the current compiler-plan branch, not PR presence alone.

    Every non-converged state carries ``blocking``. Open current-plan sync PRs are aged
    from ``created_at`` (never ``updated_at``), so recent touches cannot keep a stuck PR
    in ``covered``. Uncovered drift uses the draining window: Maint 68 is the drain, and
    uncovered drift asks for action only once the drain has had ``SYNC_COVERAGE_MAX_AGE``
    to cover it (see ``delivery_anchor``).
    """
    current_time = now or datetime.now(UTC)
    anchor = delivery_anchor(deliveries, current_plan_id)
    candidate_repos = candidate_repos or set()
    gaps_by_repo: dict[str, list[str]] = {repo: [] for repo in repos}
    for category, items in (
        ("drift", drift),
        ("missing", missing),
        ("errors", errors),
        ("obsolete", obsolete),
    ):
        for item in items:
            repo, _detail = split_report_item(item)
            if repo in gaps_by_repo:
                gaps_by_repo[repo].append(category)

    global_errors = global_errors or []
    lookup_failed = {item.split(":", 1)[0] for item in sync_pr_lookup_errors}
    prs_by_repo: dict[str, list[dict[str, object]]] = {repo: [] for repo in repos}
    for pr in open_sync_prs:
        repo = str(pr.get("repo", ""))
        if repo in prs_by_repo:
            prs_by_repo[repo].append(pr)

    states: dict[str, dict[str, object]] = {}
    for repo in repos:
        repo_expected_branch = SYNC_CANDIDATE_BRANCH if repo in candidate_repos else expected_branch
        categories = sorted(set(gaps_by_repo[repo]))
        if global_errors:
            states[repo] = {
                "state": "blocked",
                "blocking": True,
                "reason": "global comparison error",
                "categories": categories,
                "global_errors": global_errors,
            }
            continue
        if not categories:
            states[repo] = {"state": "converged", "reason": "no drift detected"}
            continue
        if repo in lookup_failed or "errors" in categories:
            states[repo] = {
                "state": "blocked",
                "blocking": True,
                "reason": "lookup or content error",
                "categories": categories,
            }
            continue

        current = [
            pr
            for pr in prs_by_repo[repo]
            if pr.get("branch") == repo_expected_branch
            and pr.get("head_repo") == repo
            and bool(current_plan_id)
            and pr.get("plan_id") == current_plan_id
        ]
        fresh: list[dict[str, object]] = []
        stuck: list[tuple[timedelta, dict[str, object]]] = []
        unknown_age: list[dict[str, object]] = []
        coverage_max_age = sync_pr_coverage_max_age(repo, candidate_repos)
        for pr in current:
            created = parse_github_timestamp(pr.get("created_at"))
            if created is None:
                unknown_age.append(pr)
                continue
            age = current_time - created
            if age <= coverage_max_age:
                fresh.append(pr)
            else:
                stuck.append((age, pr))
        if fresh:
            states[repo] = {
                "state": "covered",
                "blocking": False,
                "reason": "current compiler-plan sync PR is open",
                "expected_branch": repo_expected_branch,
                "pr": fresh[0],
                "categories": categories,
            }
        elif stuck:
            age, oldest_stuck = max(stuck, key=lambda item: item[0])
            age_hours = int(age.total_seconds() // 3600)
            lease_hours = int(coverage_max_age.total_seconds() // 3600)
            states[repo] = {
                "state": "stuck",
                "blocking": True,
                "reason": (
                    f"current compiler-plan sync PR has been open for {age_hours}h "
                    f"(exceeds {lease_hours}h coverage lease)"
                ),
                "expected_branch": repo_expected_branch,
                "pr": oldest_stuck,
                "categories": categories,
            }
        elif unknown_age:
            states[repo] = {
                "state": "unknown",
                "blocking": True,
                "reason": "current compiler-plan sync PR has no readable creation time",
                "expected_branch": repo_expected_branch,
                "pr": unknown_age[0],
                "categories": categories,
            }
        else:
            states[repo] = {
                **uncovered_state(anchor, current_time),
                "expected_branch": repo_expected_branch,
                "categories": categories,
            }
    return states


UNCOVERED_STATES = frozenset({"pending_delivery", "untracked_drift"})


def apply_uncovered_clock(
    states: dict[str, dict[str, object]],
    previous: dict[str, str] | None,
    now: datetime,
) -> dict[str, str]:
    """Age uncovered repos from when Health 68 FIRST saw them uncovered.

    The clock survives between runs (an Actions cache file), resets only when the repo
    is converged or covered, and is never renewed by a later or scoped Maint 68
    promotion or by delivery history falling off the listed page. A repo uncovered
    for longer than the lease is blocking whatever the delivery history says.
    ``previous`` None means no saved clock: every uncovered repo starts now.
    """
    previous = previous or {}
    first_seen: dict[str, str] = {}
    for repo, item in states.items():
        if item.get("state") not in UNCOVERED_STATES:
            continue
        seen = parse_github_timestamp(previous.get(repo)) or now
        if seen > now:
            seen = now
        anchor = parse_github_timestamp(item.get("uncovered_since"))
        since = min(seen, anchor) if anchor is not None else seen
        first_seen[repo] = seen.strftime("%Y-%m-%dT%H:%M:%SZ")
        item["uncovered_since"] = since.strftime("%Y-%m-%dT%H:%M:%SZ")
        if now - since > SYNC_COVERAGE_MAX_AGE and item.get("blocking") is not True:
            item["blocking"] = True
            item["reason"] = (
                f"{item.get('reason', '')}; uncovered since {item['uncovered_since']}, "
                "past the coverage lease"
            ).lstrip("; ")
    return first_seen


def read_uncovered_clock(path: str) -> dict[str, str] | None:
    """Load the saved first-seen clock; None when absent or unreadable (start now)."""
    if not path:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    return {str(key): str(value) for key, value in data.items()}


def write_uncovered_clock(path: str, report: dict[str, object]) -> None:
    if not path:
        return
    remediation = report.get("sync_remediation", {})
    clock = remediation.get("uncovered_first_seen", {}) if isinstance(remediation, dict) else {}
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(clock, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def delivery_anchor(
    deliveries: list[dict[str, object]] | None, current_plan_id: str
) -> dict[str, object]:
    """Read when Maint 68 (the drain) last delivered, and when it first delivered this plan.

    ``deliveries`` is None when the history could not be read. That is kept distinct from
    a readable history with no matching run: only the second is a measurement.
    """
    if deliveries is None:
        return {"readable": False}
    stamps: list[tuple[str, datetime]] = []
    for item in deliveries:
        if not isinstance(item, dict):
            continue
        created = parse_github_timestamp(item.get("created_at"))
        if created is not None:
            stamps.append((str(item.get("plan_id") or ""), created))
    current = [ts for plan_id, ts in stamps if current_plan_id and plan_id == current_plan_id]
    return {
        "readable": True,
        "current_plan_first_delivered_at": min(current) if current else None,
        "last_delivered_at": max(ts for _plan_id, ts in stamps) if stamps else None,
    }


def uncovered_state(anchor: dict[str, object], now: datetime) -> dict[str, object]:
    """Classify drift that no open current-plan sync PR covers.

    - The current plan has not been through Maint 68 yet, and Maint 68 delivered within
      the lease: main moved after the last delivery, and the next run delivers it
      (``pending_delivery``, not blocking).
    - Maint 68 delivered the current plan and still no PR covers the repo: uncovered
      since that first delivery; blocking once that is older than the lease.
    - The delivery history is unreadable, empty, or older than the lease: blocking now,
      because nothing shows the drain is running.
    """
    lease_hours = int(SYNC_COVERAGE_MAX_AGE.total_seconds() // 3600)
    if not anchor.get("readable"):
        return {
            "state": "untracked_drift",
            "blocking": True,
            "uncovered_since": None,
            "reason": (
                "no open sync PR matches the current compiler plan, and the Maint 68 "
                "delivery history could not be read"
            ),
        }
    first = anchor.get("current_plan_first_delivered_at")
    last = anchor.get("last_delivered_at")
    if isinstance(first, datetime):
        return {
            "state": "untracked_drift",
            "blocking": now - first > SYNC_COVERAGE_MAX_AGE,
            "uncovered_since": first.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "reason": (
                "no open sync PR matches the current compiler plan, which Maint 68 "
                f"first delivered at {first.strftime('%Y-%m-%dT%H:%M:%SZ')}"
            ),
        }
    if isinstance(last, datetime) and now - last <= SYNC_COVERAGE_MAX_AGE:
        return {
            "state": "pending_delivery",
            "blocking": False,
            "uncovered_since": None,
            "reason": (
                "main moved after the last Maint 68 delivery "
                f"({last.strftime('%Y-%m-%dT%H:%M:%SZ')}); the next run delivers the current plan"
            ),
        }
    return {
        "state": "untracked_drift",
        "blocking": True,
        "uncovered_since": (
            last.strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(last, datetime) else None
        ),
        "reason": (
            "the current compiler plan was never delivered, and Maint 68 has not delivered "
            f"anything within the {lease_hours}h lease"
        ),
    }


def record_content_error(
    *,
    errors: set[str],
    repo_error_counts: dict[str, int],
    skipped_repos: set[str],
    repo: str,
    target: str,
    status_code: int,
    threshold: int = CONTENT_ERROR_THRESHOLD,
) -> None:
    if repo in skipped_repos:
        return
    repo_error_counts[repo] = repo_error_counts.get(repo, 0) + 1
    if repo_error_counts[repo] >= threshold:
        errors.add(
            f"{repo}: content comparison skipped after {threshold} HTTP errors; "
            f"last path {target} (HTTP {status_code})"
        )
        skipped_repos.add(repo)
        return
    errors.add(f"{repo}: {target} (HTTP {status_code})")


def current_plan_sync_pr_for_repo(
    repo: str,
    open_sync_prs: list[dict[str, object]],
    *,
    candidate_repos: set[str],
    expected_branch: str,
    current_plan_id: str,
    now: datetime,
) -> dict[str, object] | None:
    """Return the oldest-age current-plan sync PR for a repo, if any."""
    repo_expected_branch = SYNC_CANDIDATE_BRANCH if repo in candidate_repos else expected_branch
    current = [
        pr
        for pr in open_sync_prs
        if str(pr.get("repo", "")) == repo
        and pr.get("branch") == repo_expected_branch
        and pr.get("head_repo") == repo
        and bool(current_plan_id)
        and pr.get("plan_id") == current_plan_id
    ]
    if not current:
        return None
    oldest: tuple[timedelta, dict[str, object]] | None = None
    for pr in current:
        created = parse_github_timestamp(pr.get("created_at"))
        age = timedelta(0) if created is None else now - created
        if oldest is None or age > oldest[0]:
            oldest = (age, pr)
    return oldest[1] if oldest is not None else None


def build_canary_delivery_watch(
    *,
    candidate_repos: set[str],
    remediation_states: dict[str, dict[str, object]],
    open_sync_prs: list[dict[str, object]],
    sync_pr_lookup_errors: list[str],
    expected_branch: str,
    current_plan_id: str,
    now: datetime,
) -> dict[str, object]:
    """Summarize open current-plan canary delivery PRs and who is past the 24h lease."""
    lookup_failed = {item.split(":", 1)[0] for item in sync_pr_lookup_errors}
    entries: list[dict[str, object]] = []
    for repo in sorted(candidate_repos):
        if repo in lookup_failed:
            continue
        pr = current_plan_sync_pr_for_repo(
            repo,
            open_sync_prs,
            candidate_repos=candidate_repos,
            expected_branch=expected_branch,
            current_plan_id=current_plan_id,
            now=now,
        )
        if not isinstance(pr, dict):
            state = remediation_states.get(repo, {})
            if isinstance(state, dict) and isinstance(state.get("pr"), dict):
                pr = state["pr"]
            else:
                continue
        if not isinstance(pr, dict):
            continue
        created = parse_github_timestamp(pr.get("created_at"))
        age = now - created if created is not None else None
        age_hours = int(age.total_seconds() // 3600) if age is not None else None
        past_limit = age is not None and age > CANARY_DELIVERY_MAX_AGE
        open_threads = int(pr.get("open_review_thread_count") or 0)
        entries.append(
            {
                "repo": repo,
                "number": pr.get("number"),
                "age_hours": age_hours,
                "past_limit": past_limit,
                "mergeStateStatus": pr.get("mergeStateStatus"),
                "open_review_thread_count": open_threads,
            }
        )
    past_limit_entries = [item for item in entries if item.get("past_limit") is True]
    with_open_thread = [
        item for item in past_limit_entries if int(item.get("open_review_thread_count") or 0) > 0
    ]
    return {
        "max_age_hours": int(CANARY_DELIVERY_MAX_AGE.total_seconds() // 3600),
        "pull_requests": entries,
        "past_limit_count": len(past_limit_entries),
        "past_limit_with_open_thread_count": len(with_open_thread),
    }


def canary_delivery_watch_line(watch: dict[str, object]) -> str:
    if not isinstance(watch, dict) or not watch.get("pull_requests"):
        return ""
    return (
        f"Canary delivery watch: {watch.get('past_limit_count', 0)} past the "
        f"{watch.get('max_age_hours', 0)}h limit "
        f"({watch.get('past_limit_with_open_thread_count', 0)} with open review thread)"
    )


def build_report(
    *,
    repos: list[str],
    drift: set[str],
    missing: set[str],
    errors: set[str],
    obsolete: set[str],
    unmeasured_create_only: set[str] | None = None,
    skipped: set[str] | None = None,
    open_sync_prs: list[dict[str, object]] | None = None,
    sync_pr_lookup_errors: list[str] | None = None,
    token_diagnostics: dict[str, object] | None = None,
    current_plan_id: str = "",
    candidate_repos: set[str] | None = None,
    deliveries: list[dict[str, object]] | None = None,
    uncovered_first_seen: dict[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, object]:
    unmeasured_create_only = unmeasured_create_only or set()
    skipped = skipped or set()
    open_sync_prs = open_sync_prs or []
    sync_pr_lookup_errors = sync_pr_lookup_errors or []
    counts = {
        "drift": len(drift),
        "missing": len(missing),
        "errors": len(errors),
        "obsolete": len(obsolete),
        "unmeasured_create_only": len(unmeasured_create_only),
    }
    expected_branch = SYNC_DELIVERY_BRANCH if current_plan_id.startswith("sha256:") else ""
    known_repos = set(repos)
    global_errors = sorted(
        item
        for item in [*errors, *sync_pr_lookup_errors]
        if split_report_item(item)[0] not in known_repos
    )
    if not repos:
        global_errors.append("no registered consumer repositories supplied")
    remediation_states = build_remediation_states(
        repos=repos,
        drift=drift,
        missing=missing,
        errors=errors,
        obsolete=obsolete,
        open_sync_prs=open_sync_prs,
        sync_pr_lookup_errors=sync_pr_lookup_errors,
        expected_branch=expected_branch,
        current_plan_id=current_plan_id,
        candidate_repos=candidate_repos,
        global_errors=global_errors,
        deliveries=deliveries,
        now=now,
    )
    current_time = now or datetime.now(UTC)
    first_seen = apply_uncovered_clock(remediation_states, uncovered_first_seen, current_time)
    canary_delivery_watch = build_canary_delivery_watch(
        candidate_repos=candidate_repos or set(),
        remediation_states=remediation_states,
        open_sync_prs=open_sync_prs,
        sync_pr_lookup_errors=sync_pr_lookup_errors,
        expected_branch=expected_branch,
        current_plan_id=current_plan_id,
        now=current_time,
    )
    state_values = {str(item["state"]) for item in remediation_states.values()}
    blocking_repos = sorted(
        repo for repo, item in remediation_states.items() if item.get("blocking") is True
    )
    drainable_repos = sorted(
        repo
        for repo, item in remediation_states.items()
        if item.get("state") != "converged" and item.get("blocking") is False
    )
    if global_errors or blocking_repos:
        status = "drift"
    elif state_values <= {"converged"}:
        status = "converged"
    elif state_values <= {"converged", "covered"}:
        status = "covered"
    else:
        # Pending delivery or uncovered within the lease: the drain is still running.
        status = "draining"
    repo_summaries = build_repo_summaries(
        repos=repos,
        drift=drift,
        missing=missing,
        errors=errors,
        obsolete=obsolete,
    )
    top_repo_gaps = build_top_repo_gaps(repo_summaries)
    targeted_repos = [str(item["repo"]) for item in top_repo_gaps]
    open_sync_repo_count = len({str(item.get("repo", "")) for item in open_sync_prs if item})
    latest_open_sync_pr = open_sync_prs[0] if open_sync_prs else None
    remediation_state = status
    report: dict[str, object] = {
        "schema": REPORT_SCHEMA,
        "status": status,
        "repo_count": len(repos),
        "repos": repos,
        "counts": counts,
        "repo_summaries": repo_summaries,
        "repo_summary_count": len(repo_summaries),
        "top_repo_gaps": top_repo_gaps,
        "path_prefix_counts": {
            "drift": build_prefix_counts(drift),
            "missing": build_prefix_counts(missing),
            "errors": build_prefix_counts(errors),
            "obsolete": build_prefix_counts(obsolete),
        },
        "follow_up": {
            "workflow": "maint-68-sync-consumer-repos.yml",
            "cadence_note": (
                "Routine template copies wait for the Monday/Thursday 05:00 UTC Maint 68 run. "
                "For an urgent new-source canary outside the schedule, pass "
                "-f urgent_reason=<reason>; open-campaign actions and previews do not need a reason."
            ),
            "all_repos_command": (
                "gh workflow run maint-68-sync-consumer-repos.yml "
                "--repo stranske/Workflows --ref main "
                '-f urgent_reason="<why this cannot wait for Monday/Thursday 05:00 UTC>"'
            ),
            "targeted_repos_command": (
                "gh workflow run maint-68-sync-consumer-repos.yml "
                "--repo stranske/Workflows --ref main -f phase=preview "
                f"-f repos={','.join(targeted_repos)}"
                if targeted_repos
                else ""
            ),
        },
        "summary_limits": {
            "content_error_threshold_per_repo": CONTENT_ERROR_THRESHOLD,
            "max_items_per_section": SUMMARY_ITEM_LIMIT,
        },
        "sync_remediation": {
            "state": remediation_state,
            "plan_id": current_plan_id,
            "expected_branch": expected_branch,
            "candidate_branch": SYNC_CANDIDATE_BRANCH,
            "delivery_branch": SYNC_DELIVERY_BRANCH,
            "coverage_lease_hours": int(SYNC_COVERAGE_MAX_AGE.total_seconds() // 3600),
            "blocking_repo_count": len(blocking_repos),
            "blocking_repos": blocking_repos,
            "drainable_repo_count": len(drainable_repos),
            "drainable_repos": drainable_repos,
            "delivery_anchor": render_delivery_anchor(delivery_anchor(deliveries, current_plan_id)),
            "repo_states": remediation_states,
            "uncovered_first_seen": first_seen,
            "uncovered_clock": "restored" if uncovered_first_seen is not None else "new",
            "global_errors": global_errors,
            "open_pr_count": len(open_sync_prs),
            "repo_count": open_sync_repo_count,
            "latest_open_pr": latest_open_sync_pr,
            "stale_open_pr_count": max(0, len(open_sync_prs) - open_sync_repo_count),
            "open_prs": open_sync_prs,
            "lookup_errors": sync_pr_lookup_errors,
            "canary_delivery_watch": canary_delivery_watch,
        },
        "skip_count": len(skipped),
        "skipped": sorted_items(skipped),
        "drift": sorted_items(drift),
        "missing": sorted_items(missing),
        "errors": sorted_items(errors),
        "obsolete": sorted_items(obsolete),
        "unmeasured_create_only": sorted_items(unmeasured_create_only),
    }
    if token_diagnostics:
        report["token_diagnostics"] = token_diagnostics
    return report


def render_delivery_anchor(anchor: dict[str, object]) -> dict[str, object]:
    """JSON-safe copy of ``delivery_anchor`` (timestamps as ISO strings)."""
    rendered: dict[str, object] = {}
    for key, value in anchor.items():
        rendered[key] = (
            value.strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(value, datetime) else value
        )
    return rendered


def gate_line(report: dict[str, object]) -> str:
    """Blocking AND drainable counts, printed together (the latched-gate runtime rule)."""
    remediation = report.get("sync_remediation", {})
    if not isinstance(remediation, dict):
        return "Gate: unmeasured (no remediation state in the report)"
    states = remediation.get("repo_states", {})
    states = states if isinstance(states, dict) else {}
    by_state: dict[str, int] = {}
    for item in states.values():
        if isinstance(item, dict) and item.get("blocking") is False:
            key = str(item.get("state", "unknown"))
            by_state[key] = by_state.get(key, 0) + 1
    detail = ", ".join(f"{key}={count}" for key, count in sorted(by_state.items())) or "none"
    lease = remediation.get("coverage_lease_hours", 0)
    return (
        f"Gate: blocking {remediation.get('blocking_repo_count', 0)} repo(s) "
        f"(stuck, unknown, blocked, or uncovered past the {lease}h lease); "
        f"drainable {remediation.get('drainable_repo_count', 0)} ({detail}); "
        f"status {report.get('status', 'unknown')}"
    )


def write_summary_markdown(path: str, report: dict[str, object]) -> None:
    if not path:
        return
    summary_path = Path(path)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    counts = report.get("counts", {})
    repos = report.get("repos", [])
    with summary_path.open("a", encoding="utf-8") as handle:
        handle.write("## Consumer Sync Drift Check\n")
        handle.write(f"Checked repos: {', '.join(str(repo) for repo in repos)}\n\n")
        gate_lines = report.get("gate_triggers", [])
        if isinstance(gate_lines, list) and gate_lines:
            for line in gate_lines:
                handle.write(f"- {line}\n")
            handle.write("\n")
        handle.write(f"{gate_line(report)}\n\n")
        handle.write("### Counts\n")
        for category in ("drift", "missing", "errors", "obsolete", "unmeasured_create_only"):
            handle.write(f"- {category}: {counts.get(category, 0)}\n")
        handle.write("\n")

        repo_summaries = report.get("repo_summaries", {})
        if isinstance(repo_summaries, dict) and repo_summaries:
            handle.write("### Repo summary\n")
            for repo, repo_counts in repo_summaries.items():
                if not isinstance(repo_counts, dict):
                    continue
                total = sum(int(repo_counts.get(category, 0)) for category in counts)
                if total <= 0:
                    continue
                details = ", ".join(
                    f"{category}={repo_counts.get(category, 0)}" for category in counts
                )
                handle.write(f"- {repo}: {details}\n")
            handle.write("\n")

        top_repo_gaps = report.get("top_repo_gaps", [])
        if isinstance(top_repo_gaps, list) and top_repo_gaps:
            handle.write("### Highest-impact repos\n")
            for item in top_repo_gaps[:10]:
                if not isinstance(item, dict):
                    continue
                handle.write(
                    "- {repo}: total={total}, drift={drift}, missing={missing}, "
                    "errors={errors}, obsolete={obsolete}\n".format(
                        repo=item.get("repo", "unknown"),
                        total=item.get("total", 0),
                        drift=item.get("drift", 0),
                        missing=item.get("missing", 0),
                        errors=item.get("errors", 0),
                        obsolete=item.get("obsolete", 0),
                    )
                )
            handle.write("\n")

        path_prefix_counts = report.get("path_prefix_counts", {})
        if isinstance(path_prefix_counts, dict) and path_prefix_counts:
            handle.write("### Path prefixes\n")
            for category, prefixes in path_prefix_counts.items():
                if not isinstance(prefixes, dict) or not prefixes:
                    continue
                rendered = ", ".join(f"{prefix}={count}" for prefix, count in prefixes.items())
                handle.write(f"- {category}: {rendered}\n")
            handle.write("\n")

        follow_up = report.get("follow_up", {})
        if isinstance(follow_up, dict):
            cadence_note = str(follow_up.get("cadence_note", "")).strip()
            all_repos_command = str(follow_up.get("all_repos_command", "")).strip()
            targeted_repos_command = str(follow_up.get("targeted_repos_command", "")).strip()
            if cadence_note or all_repos_command or targeted_repos_command:
                handle.write("### Follow-up commands\n")
                if cadence_note:
                    handle.write(f"- Cadence: {cadence_note}\n")
                if all_repos_command:
                    handle.write(f"- All repos: `{all_repos_command}`\n")
                if targeted_repos_command:
                    handle.write(f"- Top repos: `{targeted_repos_command}`\n")
                handle.write("\n")

        sync_remediation = report.get("sync_remediation", {})
        if isinstance(sync_remediation, dict):
            open_prs = sync_remediation.get("open_prs", [])
            if isinstance(open_prs, list) and open_prs:
                open_pr_limit = 10
                handle.write("### Open sync PRs\n")
                for item in open_prs[:open_pr_limit]:
                    if not isinstance(item, dict):
                        continue
                    repo = item.get("repo", "unknown")
                    number = item.get("number", "")
                    branch = item.get("branch", "")
                    url = item.get("url", "")
                    handle.write(f"- {repo}#{number}: `{branch}` {url}\n")
                remaining = len(open_prs) - open_pr_limit
                if remaining > 0:
                    handle.write(f"- ... {remaining} more in consumer-sync-drift-report.json\n")
                handle.write("\n")

        for title, key in (
            ("Drift detected for", "drift"),
            ("Missing files", "missing"),
            ("Errors", "errors"),
            ("Obsolete files present (should be removed)", "obsolete"),
            ("Skipped by manifest policy", "skipped"),
            ("Create-only positions not measured", "unmeasured_create_only"),
        ):
            items = report.get(key, [])
            if not isinstance(items, list) or not items:
                if key == "drift":
                    handle.write("✅ No drift detected.\n\n")
                continue
            handle.write(f"### {title}\n")
            for item in items[:SUMMARY_ITEM_LIMIT]:
                handle.write(f"- {item}\n")
            remaining = len(items) - SUMMARY_ITEM_LIMIT
            if remaining > 0:
                handle.write(f"- ... {remaining} more in consumer-sync-drift-report.json\n")
            handle.write("\n")


def write_report_json(path: str, report: dict[str, object]) -> None:
    if not path:
        return
    report_path = Path(path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def repo_access_error(session: requests.Session, repo: str) -> str | None:
    """Return a concise access error for an unreadable repo, or None when readable."""
    url = f"https://api.github.com/repos/{repo}"
    response = session.get(url)
    if response.status_code < 400:
        return None
    return f"{repo}: repository access preflight failed (HTTP {response.status_code})"


def fetch_remote_tree(
    session: requests.Session, repo: str
) -> tuple[dict[str, dict[str, object]] | None, str | None]:
    """Fetch a repo's default-branch tree once so file comparisons are cheap."""
    try:
        repo_response = session.get(f"https://api.github.com/repos/{repo}")
    except requests.RequestException as exc:
        return (
            None,
            f"{repo}: repository access preflight failed (requests.{type(exc).__name__})",
        )
    if repo_response.status_code >= 400:
        return (
            None,
            f"{repo}: repository access preflight failed ({response_failure_reason(repo_response)})",
        )

    repo_data = repo_response.json()
    default_branch = str(repo_data.get("default_branch") or "main")
    try:
        tree_response = session.get(
            f"https://api.github.com/repos/{repo}/git/trees/{default_branch}?recursive=1"
        )
    except requests.RequestException as exc:
        return (
            None,
            f"{repo}: repository tree fetch failed (requests.{type(exc).__name__})",
        )
    if tree_response.status_code >= 400:
        return (
            None,
            f"{repo}: repository tree fetch failed ({response_failure_reason(tree_response)})",
        )

    tree_data = tree_response.json()
    if tree_data.get("truncated"):
        return None, f"{repo}: repository tree fetch was truncated"

    entries: dict[str, dict[str, object]] = {}
    for item in tree_data.get("tree", []) or []:
        if not isinstance(item, dict):
            continue
        path = item.get("path")
        if isinstance(path, str) and path:
            entries[path] = item
    return entries, None


MAINT_68_WORKFLOW_FILE = "maint-68-sync-consumer-repos.yml"
_PLAN_ID_IN_TITLE = re.compile(r"sha256:[0-9a-f]{64}")


def parse_maint68_promotions(payload: object) -> list[dict[str, object]]:
    """Successful Maint 68 promote runs, with the plan id each run name carries."""
    runs = payload.get("workflow_runs") if isinstance(payload, dict) else None
    if not isinstance(runs, list):
        raise ValueError("Maint 68 run listing has no workflow_runs list")
    deliveries: list[dict[str, object]] = []
    for run in runs:
        if not isinstance(run, dict) or run.get("conclusion") != "success":
            continue
        title = str(run.get("display_title") or "")
        if " promote " not in f" {title} ":
            continue
        match = _PLAN_ID_IN_TITLE.search(title)
        deliveries.append(
            {
                "plan_id": match.group(0) if match else None,
                "created_at": run.get("created_at"),
                "run_id": run.get("id"),
            }
        )
    return deliveries


def write_maint68_deliveries(path: str, repository: str, token: str) -> int:
    """Write Maint 68's delivery history for the comparison; leave no file on failure."""
    session = requests.Session()
    if token:
        session.headers["Authorization"] = f"Bearer {token}"
    session.headers["Accept"] = "application/vnd.github+json"
    url = (
        f"https://api.github.com/repos/{repository}/actions/workflows/"
        f"{MAINT_68_WORKFLOW_FILE}/runs?status=success&per_page=100"
    )
    try:
        response = session.get(url, timeout=30)
        response.raise_for_status()
        deliveries = parse_maint68_promotions(response.json())
    except (requests.RequestException, ValueError) as exc:
        print(
            f"::warning::Could not read the Maint 68 delivery history ({type(exc).__name__}); "
            "uncovered drift is blocking at once."
        )
        return 0
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(deliveries, indent=2) + "\n", encoding="utf-8")
    print(f"Read {len(deliveries)} successful Maint 68 promote run(s).")
    return 0


def read_deliveries(path: str) -> list[dict[str, object]] | None:
    """Load the Maint 68 delivery history; None means unreadable, never 'no deliveries'."""
    if not path:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(
            f"::warning::Maint 68 delivery history unreadable ({type(exc).__name__}); "
            "uncovered drift is blocking at once"
        )
        return None
    if not isinstance(data, list):
        print(
            "::warning::Maint 68 delivery history is not a list; uncovered drift is blocking at once"
        )
        return None
    return [item for item in data if isinstance(item, dict)]


def main() -> int:
    args = parse_args()
    if getattr(args, "write_deliveries", ""):
        return write_maint68_deliveries(
            args.write_deliveries,
            os.environ.get("GITHUB_REPOSITORY", "stranske/Workflows"),
            os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "",
        )
    repos = resolve_repos(args.repos)
    if not repos:
        print("::error::No repos provided or found in REGISTERED_CONSUMER_REPOS")
        write_report_json(
            args.report_json,
            build_report(
                repos=[],
                drift=set(),
                missing=set(),
                errors={"No repos provided or found in REGISTERED_CONSUMER_REPOS"},
                obsolete=set(),
            ),
        )
        return 1

    manifest_path = Path(args.manifest)
    if not manifest_path.exists():
        print("::error::sync-manifest.yml not found")
        write_report_json(
            args.report_json,
            build_report(
                repos=repos,
                drift=set(),
                missing=set(),
                errors={"sync-manifest.yml not found"},
                obsolete=set(),
            ),
        )
        return 1

    try:
        compiled = compile_manifest(manifest_path)
    except ManifestCompileError as exc:
        print(f"::error::Manifest is invalid — refusing to run drift check:\n{exc}")
        write_report_json(
            args.report_json,
            build_report(
                repos=repos,
                drift=set(),
                missing=set(),
                errors={f"Invalid manifest: {exc.problems[0]}"},
                obsolete=set(),
            ),
        )
        return 1

    sections = list(COPY_SYNCED_SECTIONS)
    current_plan_id = str(compiled.to_plan()["plan_id"])
    try:
        registered_repos = extract_repos(CONSUMER_REGISTRY)
        candidate_repos = resolve_candidate_repos(args.canaries, registered_repos, repos)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"::error::Invalid consumer sync canary config: {exc}")
        write_report_json(
            args.report_json,
            build_report(
                repos=repos,
                drift=set(),
                missing=set(),
                errors={f"Invalid consumer sync canary config: {exc}"},
                obsolete=set(),
            ),
        )
        return 1

    gate_entry = next(
        (
            entry
            for entry in compiled.section("workflows")
            if entry.target == ".github/workflows/pr-00-gate.yml"
        ),
        None,
    )
    candidates = token_candidates()
    session, token_diagnostics = select_read_token(
        candidates=candidates,
        repos=repos,
        paths=probe_targets(compiled, sections),
    )
    if session is None:
        read_error = (
            "No usable GitHub token available for consumer repo contents reads"
            if candidates
            else "No GitHub token available for cross-repo reads"
        )
        print(f"::error::{read_error}")
        report = build_report(
            repos=repos,
            drift=set(),
            missing=set(),
            errors={read_error},
            obsolete=set(),
            token_diagnostics=token_diagnostics,
        )
        if gate_entry is not None:
            # No consumer tree was read; preserve that uncertainty in every output.
            gate_lines = gate_trigger_lines(repos, gate_entry, {}, lambda *_args: None)
            report["gate_triggers"] = gate_lines
            for line in gate_lines:
                print(line)
        write_report_json(args.report_json, report)
        write_summary_markdown(args.summary, report)
        return 1

    drift: set[str] = set()
    missing: set[str] = set()
    errors: set[str] = set()
    obsolete: set[str] = set()
    unmeasured_create_only: set[str] = set()
    skipped: set[str] = set()

    remote_trees: dict[str, dict[str, dict[str, object]]] = {}
    blob_text_cache: dict[tuple[str, str], str | None] = {}

    def read_blob(repo: str, sha: str) -> str | None:
        key = (repo, sha)
        if key not in blob_text_cache:
            blob_text_cache[key] = remote_blob_text(session, repo, sha)
        return blob_text_cache[key]

    open_sync_prs: list[dict[str, object]] = []
    sync_pr_lookup_errors: list[str] = []
    for repo in repos:
        remote_tree, tree_error = fetch_remote_tree(session, repo)
        if tree_error:
            errors.add(tree_error)
        else:
            remote_trees[repo] = remote_tree or {}
        repo_sync_prs, sync_pr_error = fetch_open_sync_prs(session, repo)
        open_sync_prs.extend(repo_sync_prs)
        if sync_pr_error:
            sync_pr_lookup_errors.append(sync_pr_error)

    enrich_canary_sync_pr_hold_state(session, open_sync_prs, candidate_repos)

    def _check_file(local_file: Path, remote_target: str, repo: str) -> None:
        """Compare a single local file against its remote counterpart."""
        remote_entry = remote_trees.get(repo, {}).get(remote_target)
        if remote_entry is None:
            missing.add(f"{repo}: {remote_target}")
            return
        if remote_entry.get("type") != "blob" or not remote_entry.get("sha"):
            errors.add(f"{repo}: {remote_target} (unexpected remote tree entry)")
            return
        local_bytes = local_file.read_bytes()
        if str(remote_entry["sha"]) == git_blob_hash(local_bytes):
            return
        # Raw bytes differ -- but maint-68 syncs using a header-insensitive comparison
        # (comparable_lines), so a difference only in leading comment/blank headers is
        # something the syncer will NEVER rewrite; reporting it as drift would be an
        # eternal false positive (review E1). Confirm real drift the same way before
        # flagging. On any fetch/decode failure, fall back to the raw-bytes verdict.
        remote_text = read_blob(repo, str(remote_entry["sha"]))
        try:
            local_text = local_bytes.decode("utf-8")
        except UnicodeDecodeError:
            local_text = None
        if remote_text is None or local_text is None:
            drift.add(f"{repo}: {remote_target}")
            return
        if comparable_lines(local_text) != comparable_lines(remote_text):
            drift.add(f"{repo}: {remote_target}")

    for section in sections:
        for entry in compiled.section(section):
            local_path = Path(entry.resolved_source)
            if not local_path.exists():
                errors.add(f"{section}: missing local file for {entry.source}")
                continue

            # Create-only entries intentionally are not compared against consumer
            # trees. Count the full selected manifest surface before remote
            # retrieval outcomes can remove a repository from ``remote_trees``.
            if entry.sync_mode == "create_only":
                for repo in repos:
                    skip_reason = manifest_skip_reason(entry, repo)
                    if skip_reason:
                        skipped.add(f"{repo}: {entry.target} ({skip_reason})")
                        continue
                    if not repo_overwrites_create_only(entry, repo):
                        unmeasured_create_only.add(f"{repo}: {entry.target}")

            for repo in remote_trees:
                skip_reason = manifest_skip_reason(entry, repo)
                if skip_reason:
                    skipped.add(f"{repo}: {entry.target} ({skip_reason})")
                    continue
                if entry.sync_mode == "create_only" and not repo_overwrites_create_only(
                    entry, repo
                ):
                    continue
                if entry.is_directory or local_path.is_dir():
                    # Recursively compare all files within the directory
                    for child in sorted(local_path.rglob("*")):
                        if child.is_file():
                            rel = child.relative_to(local_path)
                            remote_target = join_remote_path(entry.target, rel)
                            _check_file(child, remote_target, repo)
                else:
                    _check_file(local_path, entry.target, repo)

    for removal in compiled.removals:
        skip_repos = {rule.repo for rule in removal.skip_repos}
        for repo, remote_tree in remote_trees.items():
            if repo not in skip_repos and removal.target in remote_tree:
                obsolete.add(f"{repo}: {removal.target}")

    report = build_report(
        repos=repos,
        drift=drift,
        missing=missing,
        errors=errors,
        obsolete=obsolete,
        unmeasured_create_only=unmeasured_create_only,
        skipped=skipped,
        open_sync_prs=open_sync_prs,
        sync_pr_lookup_errors=sync_pr_lookup_errors,
        token_diagnostics=token_diagnostics,
        current_plan_id=current_plan_id,
        candidate_repos=candidate_repos,
        deliveries=read_deliveries(getattr(args, "deliveries_json", "")),
        uncovered_first_seen=read_uncovered_clock(getattr(args, "uncovered_clock", "")),
    )
    if gate_entry is not None:
        gate_lines = gate_trigger_lines(repos, gate_entry, remote_trees, read_blob)
        report["gate_triggers"] = gate_lines
        for line in gate_lines:
            print(line)
    write_report_json(args.report_json, report)
    write_uncovered_clock(getattr(args, "uncovered_clock", ""), report)
    write_summary_markdown(args.summary, report)
    print(gate_line(report))
    remediation = report.get("sync_remediation", {})
    watch = remediation.get("canary_delivery_watch", {}) if isinstance(remediation, dict) else {}
    watch_line = canary_delivery_watch_line(watch if isinstance(watch, dict) else {})
    if watch_line:
        print(watch_line)

    if report["status"] not in PASSING_STATUSES:
        print("::warning::Consumer repo drift detected")
        return 1

    print("Consumer repos are in sync.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
