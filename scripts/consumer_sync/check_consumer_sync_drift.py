#!/usr/bin/env python3
"""Check consumer repos for drift against manifest-defined templates."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import groupby
from pathlib import Path, PurePosixPath

import requests
import yaml

try:
    from scripts.list_registered_consumer_repos import extract_repos
    from scripts.sync_manifest_compiler import (
        COPY_SYNCED_SECTIONS,
        REPO_RE,
        ROOT_SOURCE_SECTIONS,
        CompiledManifest,
        DirectorySourceInventory,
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
        REPO_RE,
        ROOT_SOURCE_SECTIONS,
        CompiledManifest,
        DirectorySourceInventory,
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


def probe_targets(
    compiled: CompiledManifest, sections: list[str], directories: DirectorySourceInventory
) -> list[str]:
    targets: list[str] = []
    for section in sections:
        section_target = ""
        for entry in compiled.section(section):
            if entry.sync_mode == "create_only":
                continue
            local_path = directories.root / entry.resolved_source
            if not local_path.exists():
                continue
            if entry.is_directory or local_path.is_dir():
                children = directories.files(local_path)
                if children:
                    section_target = join_remote_path(
                        entry.target, children[0].relative_to(local_path)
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
        for repo in repos:
            try:
                repo_response = session.get(f"https://api.github.com/repos/{repo}")
            except requests.RequestException as exc:
                # Exception messages may contain request headers or other private details.
                first_failure = first_failure or (
                    f"repo preflight failed for {repo}: request failed ({type(exc).__name__})"
                )
                break
            if repo_response.status_code >= 400:
                first_failure = (
                    first_failure
                    or f"repo preflight failed for {repo}: {response_failure_reason(repo_response)}"
                )
                break
        if first_failure:
            rejected.append({"source": source, "reason": first_failure})
            continue
        for repo in repos[:TOKEN_PROBE_REPO_LIMIT]:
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
    """Find open Workflows sync PRs, including older PRs on later pages."""
    page = 1
    items: list[object] = []
    while True:
        url = f"https://api.github.com/repos/{repo}/pulls?state=open&per_page=50&page={page}"
        try:
            # Retry the same page before declaring coverage unreadable.
            for attempt in range(2):
                try:
                    response = session.get(url, timeout=30)
                except (requests.ConnectionError, requests.Timeout):
                    if attempt == 0:
                        continue
                    raise
                if attempt == 1 or response.status_code not in {502, 503, 504}:
                    break
            if response.status_code >= 400:
                return [], f"{repo}: sync PR lookup failed ({response_failure_reason(response)})"
            batch = response.json()
        except requests.RequestException as exc:
            return [], f"{repo}: sync PR lookup failed (requests.{type(exc).__name__})"
        if not isinstance(batch, list):
            return [], f"{repo}: sync PR lookup failed (expected a list of pull requests)"
        items.extend(batch)
        links = requests.utils.parse_header_links(response.headers.get("Link", ""))
        if not any(link.get("rel") == "next" for link in links):
            break
        page += 1

    prs: list[dict[str, object]] = []
    for item in items:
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
    oldest_undelivered_change_at: datetime | None = None,
    oldest_undelivered_change_file: str | None = None,
    oldest_undelivered_changes: dict[str, tuple[datetime, str]] | None = None,
) -> dict[str, dict[str, object]]:
    """Classify drift using the current compiler-plan branch, not PR presence alone.

    Every non-converged state carries ``blocking``. Open current-plan sync PRs are aged
    from ``created_at`` (never ``updated_at``), so recent touches cannot keep a stuck PR
    in ``covered``. Uncovered drift uses the draining window: Maint 68 is the drain, and
    uncovered drift asks for action only once the drain has had ``SYNC_COVERAGE_MAX_AGE``
    to cover it (see ``delivery_anchor``). If an oldest undelivered source change is
    provided (globally or per repo), the lease is measured from that change rather than
    from the last delivery.
    """
    current_time = _normalize_utc(now) if now is not None else datetime.now(UTC)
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
            repo_change = (oldest_undelivered_changes or {}).get(repo)
            if repo_change is not None:
                change_at, change_file = repo_change
            else:
                change_at, change_file = (
                    oldest_undelivered_change_at,
                    oldest_undelivered_change_file,
                )
            states[repo] = {
                **uncovered_state(
                    delivery_anchor(deliveries, current_plan_id, repo=repo),
                    current_time,
                    oldest_undelivered_change_at=change_at,
                    oldest_undelivered_change_file=change_file,
                ),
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
    now_utc = _normalize_utc(now)
    previous = previous or {}
    first_seen: dict[str, str] = {}
    for repo, item in states.items():
        if item.get("state") not in UNCOVERED_STATES:
            continue
        seen = parse_github_timestamp(previous.get(repo)) or now_utc
        if seen > now_utc:
            seen = now_utc
        anchor = parse_github_timestamp(item.get("uncovered_since"))
        since = min(seen, anchor) if anchor is not None else seen
        first_seen[repo] = seen.strftime("%Y-%m-%dT%H:%M:%SZ")
        item["uncovered_since"] = since.strftime("%Y-%m-%dT%H:%M:%SZ")
        if now_utc - since > SYNC_COVERAGE_MAX_AGE and item.get("blocking") is not True:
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
    deliveries: list[dict[str, object]] | None, current_plan_id: str, *, repo: str | None = None
) -> dict[str, object]:
    """Read the delivery dates for one repo, or for fleet-wide promotions alone.

    ``deliveries`` is None when the history could not be read. That is kept distinct from
    a readable history with no matching run: only the second is a measurement.
    """
    if deliveries is None:
        return {"readable": False}
    stamps: list[tuple[str, datetime]] = []
    for item in deliveries:
        if not isinstance(item, dict):
            continue
        if "repos" in item:
            scope = item["repos"]
            if repo is None or not isinstance(scope, list) or repo not in scope:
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


def _run_git_lookup(
    cwd: Path,
    args: list[str],
    *,
    operation: str,
    target: str,
) -> str | None:
    """Run a read-only git lookup, emitting a warning before returning None on failure."""
    raw = _run_git_lookup_bytes(cwd, args, operation=operation, target=target)
    if raw is None:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        print(
            f"::warning::Git lookup returned non-UTF-8 output ({operation}) for {target}; "
            "falling back to Maint 68 delivery timestamps"
        )
        return None


def _run_git_lookup_bytes(
    cwd: Path,
    args: list[str],
    *,
    operation: str,
    target: str,
) -> bytes | None:
    """Run a read-only git lookup, returning raw bytes or None after warning on failure."""
    try:
        return subprocess.check_output(
            ["git", "-C", str(cwd), *args],
            stderr=subprocess.PIPE,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = ""
        if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
            stderr_text = (
                exc.stderr.decode("utf-8", errors="replace")
                if isinstance(exc.stderr, bytes)
                else str(exc.stderr)
            )
            stderr_lines = [line.strip() for line in stderr_text.splitlines() if line.strip()]
            if stderr_lines:
                detail = stderr_lines[0]
        if not detail:
            detail = str(exc) or type(exc).__name__
        print(
            f"::warning::Git lookup failed ({operation}) for {target}: {detail}; "
            "falling back to Maint 68 delivery timestamps"
        )
        return None


def _resolve_git_repo_root(
    path: Path,
    *,
    root_cache: dict[Path, Path | None],
    shallow_cache: dict[Path, bool],
) -> Path | None:
    """Return the non-shallow git repository root containing ``path``, or None."""
    resolved = path.resolve()
    directory = resolved if resolved.is_dir() else resolved.parent
    if directory in root_cache:
        return root_cache[directory]

    toplevel_output = _run_git_lookup(
        directory,
        ["rev-parse", "--show-toplevel"],
        operation="rev-parse --show-toplevel",
        target=str(directory),
    )
    toplevel = toplevel_output.strip() if toplevel_output is not None else ""
    if not toplevel:
        root_cache[directory] = None
        return None

    root = Path(toplevel).resolve()
    if root not in shallow_cache:
        shallow_output = _run_git_lookup(
            root,
            ["rev-parse", "--is-shallow-repository"],
            operation="rev-parse --is-shallow-repository",
            target=str(root),
        )
        if shallow_output is None:
            shallow_cache[root] = True
        else:
            is_shallow = shallow_output.strip().lower() == "true"
            shallow_cache[root] = is_shallow
            if is_shallow:
                print(
                    "::warning::Git checkout is shallow; skipping source-change commit timestamps "
                    "and falling back to Maint 68 delivery timestamps"
                )

    if shallow_cache[root]:
        root_cache[directory] = None
        return None

    root_cache[directory] = root
    return root


def _parse_git_commit_timestamps(output: str) -> list[datetime]:
    timestamps: list[datetime] = []
    for line in output.splitlines():
        parsed = parse_github_timestamp(line.strip())
        if parsed is not None:
            timestamps.append(parsed)
    return timestamps


def _normalize_utc(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def _escape_git_ere(value: str) -> str:
    return re.sub(r"([\\.^$*+?()|{}\[\]])", r"\\\1", value)


@dataclass(frozen=True)
class UndeliveredSourceItem:
    """One undelivered copy-synced target recorded for a consumer repository."""

    local_file: Path
    remote_target: str
    kind: str  # "missing" | "drift"
    entry_target: str | None = None
    entry_resolved_source: str | None = None
    entry_is_directory: bool = False
    remote_sha: str | None = None
    remote_text: str | None = None


@dataclass(frozen=True)
class _FileCommit:
    sha: str
    committed_at: datetime
    old_blob: str
    new_blob: str
    new_mode: str
    status: str


@dataclass(frozen=True)
class _ManifestEntrySnapshot:
    target: str
    resolved_source: str
    is_directory: bool
    sync_mode: str | None
    include_repos: frozenset[str] | None
    skip_repos: frozenset[str]
    overwrite_repos: frozenset[str]


@dataclass(frozen=True)
class _ManifestRemovalSnapshot:
    target: str
    skip_repos: frozenset[str]


@dataclass(frozen=True)
class _ManifestSnapshot:
    entries_by_target: dict[str, tuple[_ManifestEntrySnapshot, ...]]
    removals_by_target: dict[str, _ManifestRemovalSnapshot]


def _normalize_manifest_posix(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    value = raw.strip()
    if not value:
        return ""
    return PurePosixPath(value).as_posix()


def _parse_manifest_repo_set(raw: object) -> frozenset[str]:
    if not isinstance(raw, list):
        return frozenset()
    return frozenset(item.strip() for item in raw if isinstance(item, str) and item.strip())


def _parse_manifest_skip_set(raw: object) -> frozenset[str]:
    if not isinstance(raw, list):
        return frozenset()
    repos: set[str] = set()
    for item in raw:
        if isinstance(item, str) and item.strip():
            repos.add(item.strip())
        elif isinstance(item, dict):
            repo = item.get("repo")
            if isinstance(repo, str) and repo.strip():
                repos.add(repo.strip())
    return frozenset(repos)


def _parse_manifest_snapshot(raw_payload: bytes | str) -> _ManifestSnapshot | None:
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    try:
        data = yaml.load(raw_payload, Loader=loader)
    except yaml.YAMLError:
        return None
    if data is None:
        return _ManifestSnapshot(entries_by_target={}, removals_by_target={})
    if not isinstance(data, dict):
        return None

    entries_by_target: dict[str, list[_ManifestEntrySnapshot]] = {}
    for section in COPY_SYNCED_SECTIONS:
        raw_entries = data.get(section)
        if not isinstance(raw_entries, list):
            continue
        for raw in raw_entries:
            if not isinstance(raw, dict):
                continue
            if raw.get("delivery", "copy") != "copy":
                continue
            source = _normalize_manifest_posix(raw.get("source"))
            if not source:
                continue
            target = _normalize_manifest_posix(raw.get("target", source))
            if not target:
                continue
            raw_tree = raw.get("source_tree")
            if isinstance(raw_tree, str) and raw_tree in {"root", "template"}:
                source_tree = raw_tree
            else:
                source_tree = "root" if section in ROOT_SOURCE_SECTIONS else "template"
            resolved_source = (
                source if source_tree == "root" else f"templates/consumer-repo/{source}"
            )
            raw_mode = raw.get("sync_mode")
            sync_mode = raw_mode if isinstance(raw_mode, str) else None
            parsed_include_repos = _parse_manifest_repo_set(raw.get("include_repos"))
            include_repos = parsed_include_repos or None
            snapshot_entry = _ManifestEntrySnapshot(
                target=target,
                resolved_source=resolved_source,
                is_directory=bool(raw.get("is_directory", False)),
                sync_mode=sync_mode,
                include_repos=include_repos,
                skip_repos=_parse_manifest_skip_set(raw.get("skip_repos")),
                overwrite_repos=_parse_manifest_repo_set(raw.get("overwrite_repos")),
            )
            entries_by_target.setdefault(target, []).append(snapshot_entry)

    removals_by_target: dict[str, _ManifestRemovalSnapshot] = {}
    raw_removals = data.get("removals")
    if isinstance(raw_removals, list):
        for raw in raw_removals:
            if not isinstance(raw, dict):
                continue
            target = _normalize_manifest_posix(raw.get("target"))
            if not target:
                continue
            removals_by_target[target] = _ManifestRemovalSnapshot(
                target=target,
                skip_repos=_parse_manifest_skip_set(raw.get("skip_repos")),
            )

    return _ManifestSnapshot(
        entries_by_target={key: tuple(value) for key, value in entries_by_target.items()},
        removals_by_target=removals_by_target,
    )


def _manifest_entry_applies_to_repo(entry: _ManifestEntrySnapshot, repo: str | None) -> bool:
    if repo:
        if entry.include_repos is not None and repo not in entry.include_repos:
            return False
        if repo in entry.skip_repos:
            return False
        if entry.sync_mode == "create_only" and repo not in entry.overwrite_repos:
            return False
    elif entry.sync_mode == "create_only":
        return False
    return True


def _manifest_entry_covers_concrete_pair(
    entry: _ManifestEntrySnapshot,
    *,
    consumer_target: str,
    concrete_source_rel: str,
) -> bool:
    """Return whether ``entry`` syncs the given concrete source and consumer target."""
    consumer_target = _normalize_manifest_posix(consumer_target)
    concrete_source_rel = _normalize_manifest_posix(concrete_source_rel)
    entry_target = _normalize_manifest_posix(entry.target)
    entry_source = _normalize_manifest_posix(entry.resolved_source)
    if entry.is_directory:
        source_prefix = entry_source.rstrip("/")
        target_prefix = entry_target.rstrip("/")
        if concrete_source_rel == source_prefix and consumer_target == target_prefix:
            return True
        source_child = f"{source_prefix}/"
        target_child = f"{target_prefix}/"
        if not concrete_source_rel.startswith(source_child):
            return False
        if not consumer_target.startswith(target_child):
            return False
        source_suffix = concrete_source_rel[len(source_prefix) + 1 :]
        target_suffix = consumer_target[len(target_prefix) + 1 :]
        return PurePosixPath(source_suffix) == PurePosixPath(target_suffix)
    return entry_source == concrete_source_rel and entry_target == consumer_target


def _snapshot_matches_source(
    snapshot: _ManifestSnapshot,
    *,
    repo: str | None,
    consumer_target: str,
    concrete_source_rel: str,
) -> bool:
    for entries in snapshot.entries_by_target.values():
        for entry in entries:
            if not _manifest_entry_applies_to_repo(entry, repo):
                continue
            if _manifest_entry_covers_concrete_pair(
                entry,
                consumer_target=consumer_target,
                concrete_source_rel=concrete_source_rel,
            ):
                return True
    return False


def _snapshot_matches_removal(
    snapshot: _ManifestSnapshot,
    *,
    repo: str | None,
    target: str,
) -> bool:
    removal = snapshot.removals_by_target.get(target)
    if removal is None:
        return False
    return not (repo and repo in removal.skip_repos)


def _parse_git_commit_lines(output: str) -> list[tuple[str, datetime]]:
    commits: list[tuple[str, datetime]] = []
    for line in output.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            continue
        parsed = parse_github_timestamp(parts[1].strip())
        if parsed is not None:
            commits.append((parts[0], parsed))
    return commits


class _ManifestHistoryCache:
    """Cache parsed manifest snapshots and commit histories across repos."""

    def __init__(self) -> None:
        self._working: dict[Path, _ManifestSnapshot | None] = {}
        self._commits: dict[
            tuple[Path, str], tuple[list[tuple[str, datetime]], list[datetime]] | None
        ] = {}
        self._snapshots: dict[tuple[Path, str, str], _ManifestSnapshot | None] = {}

    def _load_working(self, manifest_path: Path) -> _ManifestSnapshot | None:
        resolved = manifest_path.resolve()
        if resolved not in self._working:
            try:
                raw_bytes = resolved.read_bytes()
            except OSError:
                self._working[resolved] = None
            else:
                self._working[resolved] = _parse_manifest_snapshot(raw_bytes)
        return self._working[resolved]

    def _load_commits(
        self,
        repo_root: Path,
        rel: str,
        *,
        operation: str,
        target_label: str,
    ) -> tuple[list[tuple[str, datetime]], list[datetime]] | None:
        key = (repo_root, rel)
        if key not in self._commits:
            output = _run_git_lookup(
                repo_root,
                ["log", "--first-parent", "--format=%H %cI", "--", rel],
                operation=operation,
                target=target_label,
            )
            if output is None:
                self._commits[key] = None
            else:
                commits = _parse_git_commit_lines(output)
                if not commits:
                    self._commits[key] = None
                else:
                    suffix_max: list[datetime] = [commits[-1][1]] * len(commits)
                    running = commits[-1][1]
                    for idx in range(len(commits) - 2, -1, -1):
                        ts = commits[idx][1]
                        if ts > running:
                            running = ts
                        suffix_max[idx] = running
                    self._commits[key] = (commits, suffix_max)
        return self._commits[key]

    def _load_commit_snapshot(
        self, repo_root: Path, sha: str, rel: str
    ) -> _ManifestSnapshot | None:
        key = (repo_root, sha, rel)
        if key not in self._snapshots:
            output = _run_git_lookup_bytes(
                repo_root,
                ["show", f"{sha}:{rel}"],
                operation="git show manifest snapshot",
                target=f"{sha[:12]}:{rel}",
            )
            if output is None:
                self._snapshots[key] = None
            else:
                snapshot = _parse_manifest_snapshot(output)
                if snapshot is None:
                    print(
                        f"::warning::Failed to parse manifest snapshot {sha[:12]}:{rel}; "
                        "falling back to Maint 68 delivery timestamps"
                    )
                self._snapshots[key] = snapshot
        return self._snapshots[key]

    def enrollment_time(
        self,
        manifest_path: Path,
        repo_root: Path,
        *,
        predicate: Callable[[_ManifestSnapshot], bool],
        floor_ts: datetime | None = None,
        operation: str = "git log manifest history",
        target_label: str | None = None,
    ) -> tuple[str, datetime | None]:
        """Return when ``predicate`` became continuously true on ``manifest_path``.

        Returns:
        - ``("absent", None)`` when the working-tree manifest does not satisfy
          ``predicate`` (e.g., stub manifest in a unit test with mocked compilation).
        - ``("error", None)`` when git history cannot be read/parsed or when the
          working-tree requirement is not yet committed on HEAD.
        - ``("ok", enrolled_at)`` with the commit timestamp of the oldest commit in the
          contiguous first-parent suffix satisfying ``predicate`` (or an upper bound
          ``<= floor_ts`` when ``floor_ts`` is provided and all remaining commits are
          at or before ``floor_ts``).
        """
        working = self._load_working(manifest_path)
        if working is None or not predicate(working):
            return "absent", None

        try:
            rel = manifest_path.resolve().relative_to(repo_root).as_posix()
        except ValueError:
            return "error", None

        loaded = self._load_commits(
            repo_root,
            rel,
            operation=operation,
            target_label=target_label or rel,
        )
        if loaded is None:
            return "error", None
        commits, suffix_max = loaded

        enrolled_at: datetime | None = None
        for idx, (sha, committed_at) in enumerate(commits):
            snapshot = self._load_commit_snapshot(repo_root, sha, rel)
            if snapshot is None:
                return "error", None
            if not predicate(snapshot):
                if idx == 0:
                    return "error", None
                break
            enrolled_at = committed_at
            if floor_ts is not None and suffix_max[idx] <= floor_ts:
                break

        if enrolled_at is None:
            return "error", None
        return "ok", enrolled_at


def _repo_relative_git_path(file_path: Path, repo_root: Path) -> str | None:
    """Return a repo-relative git path without resolving symlink components."""
    try:
        return file_path.absolute().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return None


def _path_has_symlink_component(path: Path, repo_root: Path) -> bool:
    root = repo_root.resolve()
    current = path.absolute()
    while current != root and current != current.parent:
        if current.is_symlink():
            return True
        current = current.parent
    return path.is_symlink()


def _link_target_introduced_at(file_history: list[_FileCommit]) -> datetime | None:
    """Return when the current HEAD link target first appeared in ``file_history``."""
    if not file_history:
        return None
    target_blob = file_history[0].new_blob
    introduced = file_history[0].committed_at
    for commit in file_history[1:]:
        if commit.new_mode != "120000" or commit.new_blob != target_blob:
            break
        introduced = commit.committed_at
    return introduced


def _requirement_anchor_at(
    local_file: Path,
    repo_root: Path,
    file_history: list[_FileCommit],
    enrolled_at: datetime | None,
    *,
    kind: str,
) -> datetime:
    file_created_at = file_history[-1].committed_at
    if enrolled_at is not None:
        return max(enrolled_at, file_created_at)
    return file_created_at


def _git_file_history(
    file_path: Path,
    repo_root: Path,
    history_cache: dict[tuple[Path, str, str], list[_FileCommit] | None],
    *,
    revision: str = "HEAD",
) -> list[_FileCommit] | None:
    """Return first-parent blob history for the file's lifetime at ``revision``."""
    rel = _repo_relative_git_path(file_path, repo_root)
    if rel is None:
        return None

    key = (repo_root, rel, revision)
    if key in history_cache:
        return history_cache[key]

    output = _run_git_lookup(
        repo_root,
        [
            "log",
            "--first-parent",
            "-m",
            "--raw",
            "--no-abbrev",
            "--format=COMMIT %H %cI",
            revision,
            "--",
            rel,
        ],
        operation="git log file history",
        target=rel,
    )
    if output is None:
        history_cache[key] = None
        return None

    commits: list[_FileCommit] = []
    current_sha = ""
    current_ts: datetime | None = None
    current_old = ""
    current_new = ""
    current_mode = ""
    current_status = ""

    def _flush() -> bool:
        if not current_sha or current_ts is None:
            return True
        if current_status.startswith("D"):
            return False
        commits.append(
            _FileCommit(
                sha=current_sha,
                committed_at=current_ts,
                old_blob=current_old,
                new_blob=current_new,
                new_mode=current_mode,
                status=current_status,
            )
        )
        return True

    for line in output.splitlines():
        if line.startswith("COMMIT "):
            if not _flush():
                break
            parts = line[len("COMMIT ") :].strip().split(None, 1)
            current_sha = parts[0] if len(parts) == 2 else ""
            current_ts = parse_github_timestamp(parts[1].strip()) if len(parts) == 2 else None
            current_old = ""
            current_new = ""
            current_mode = ""
            current_status = ""
        elif line.startswith(":") and "\t" in line:
            meta, _rest = line[1:].split("\t", 1)
            fields = meta.split()
            if len(fields) >= 5:
                mode = fields[1]
                if mode == "120000" or not current_new:
                    current_old = fields[2]
                    current_new = fields[3]
                    current_mode = mode
                    current_status = fields[4]
    else:
        _flush()

    history_cache[key] = commits
    return commits


def _git_blob_comparable_lines(
    repo_root: Path,
    blob_sha: str,
    blob_cache: dict[tuple[Path, str], tuple[str, list[str] | None]],
) -> tuple[str, list[str] | None]:
    """Read ``blob_sha`` from git and return ``("ok", comparable_lines)``, ``("binary", None)``, or ``("error", None)``."""
    key = (repo_root, blob_sha)
    if key in blob_cache:
        return blob_cache[key]
    try:
        raw = subprocess.check_output(
            ["git", "-C", str(repo_root), "cat-file", "-p", blob_sha],
            stderr=subprocess.PIPE,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = ""
        if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
            stderr_text = (
                exc.stderr.decode("utf-8", errors="replace")
                if isinstance(exc.stderr, bytes)
                else str(exc.stderr)
            )
            stderr_lines = [line.strip() for line in stderr_text.splitlines() if line.strip()]
            if stderr_lines:
                detail = stderr_lines[0]
        if not detail:
            detail = str(exc) or type(exc).__name__
        print(
            f"::warning::Git lookup failed (git cat-file blob) for {blob_sha}: {detail}; "
            "falling back to Maint 68 delivery timestamps"
        )
        blob_cache[key] = ("error", None)
        return blob_cache[key]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        blob_cache[key] = ("binary", None)
        return blob_cache[key]
    blob_cache[key] = ("ok", comparable_lines(text))
    return blob_cache[key]


def _find_matched_commit_index(
    file_history: list[_FileCommit],
    *,
    remote_sha: str | None,
    remote_text: str | None,
    repo_root: Path,
    blob_cache: dict[tuple[Path, str], tuple[str, list[str] | None]],
    include_latest: bool = False,
) -> tuple[str, int | None]:
    """Locate the most recent historical commit matching a consumer's current file.

    Checks commits newest-to-oldest, skipping the latest snapshot by default, using
    exact blob SHA first and header-insensitive ``comparable_lines`` second, so an
    intermediate header-only commit cannot mask a converged consumer. Returns
    ``("ok", index)`` when a match is found, ``("none", None)`` when no historical
    commit matches, or ``("error", None)`` on a git read error.
    """
    remote_lines = comparable_lines(remote_text) if remote_text is not None else None
    start = 0 if include_latest else 1
    for idx in range(start, len(file_history)):
        blob_sha = file_history[idx].new_blob
        if not blob_sha or set(blob_sha) == {"0"}:
            continue
        if remote_sha and blob_sha == remote_sha:
            if remote_lines is None and idx > start:
                status, matched_lines = _git_blob_comparable_lines(repo_root, blob_sha, blob_cache)
                if status == "error":
                    return "error", None
                if status == "ok" and matched_lines is not None:
                    for newer_idx in range(start, idx):
                        newer_blob = file_history[newer_idx].new_blob
                        if not newer_blob or set(newer_blob) == {"0"}:
                            continue
                        newer_status, newer_lines = _git_blob_comparable_lines(
                            repo_root, newer_blob, blob_cache
                        )
                        if newer_status == "error":
                            return "error", None
                        if newer_status == "ok" and newer_lines == matched_lines:
                            return "ok", newer_idx
            return "ok", idx
        if remote_lines is not None:
            status, lines = _git_blob_comparable_lines(repo_root, blob_sha, blob_cache)
            if status == "error":
                return "error", None
            if status == "ok" and lines == remote_lines:
                return "ok", idx
    return "none", None


def _select_undelivered_commit_time(
    commits: list[datetime],
    last_delivered_at: datetime | None,
) -> datetime | None:
    """Select the oldest undelivered commit time from complete first-parent history.

    - When ``last_delivered_at`` is known, picks the oldest commit strictly after that
      delivery (filtering over the full traversal so backdated commits cannot truncate
      history). If no commit landed after ``last_delivered_at`` (consumer-side drift or
      an older missed sync), falls back to the latest commit touching the item.
    - When ``last_delivered_at`` is None (no delivery baseline), returns the oldest
      commit touching the item so repeated edits cannot postpone an undelivered change.
    """
    if not commits:
        return None
    if last_delivered_at is not None:
        last_utc = _normalize_utc(last_delivered_at)
        after_commits = [ts for ts in commits if ts > last_utc]
        if after_commits:
            return min(after_commits)
        return commits[0]
    return min(commits)


def _git_oldest_undelivered_file_time(
    file_path: Path,
    repo_root: Path,
    last_delivered_at: datetime | None,
) -> datetime | None:
    """Return the commit time of the oldest undelivered change to ``file_path``.

    Follows ``--first-parent`` across the full file history (without ``--after`` so
    backdated commits cannot truncate traversal) so merge commits age from when the
    change landed on the target branch. With a known ``last_delivered_at``, returns the
    oldest commit strictly after that delivery (falling back to the latest commit when no
    later commit exists). With no delivery baseline, returns the oldest commit touching
    the file so repeated edits cannot reset an expired lease.
    """
    rel = _repo_relative_git_path(file_path, repo_root)
    if rel is None:
        return None

    output = _run_git_lookup(
        repo_root,
        ["log", "--first-parent", "--format=%cI", "--", rel],
        operation="git log file history",
        target=rel,
    )
    if output is None:
        return None
    return _select_undelivered_commit_time(
        _parse_git_commit_timestamps(output),
        last_delivered_at,
    )


def _git_oldest_undelivered_removal_time(
    manifest_path: Path,
    removal_target: str,
    repo_root: Path,
    last_delivered_at: datetime | None,
) -> datetime | None:
    """Return the commit time for an undelivered manifest removal entry.

    Uses ``-G`` over the full ``--first-parent`` history (without ``--after`` so backdated
    commits cannot truncate traversal) so moving an existing target from a copy-synced
    section into ``removals`` resolves to the retirement commit when a delivery baseline
    exists, and fails closed to the oldest matching commit when no baseline exists.
    """
    try:
        rel = manifest_path.resolve().relative_to(repo_root).as_posix()
    except ValueError:
        return None

    pattern = f"(^|[^A-Za-z0-9_./-]){_escape_git_ere(removal_target)}([^A-Za-z0-9_./-]|$)"
    output = _run_git_lookup(
        repo_root,
        ["log", "--first-parent", "-m", "--format=%cI", "-G", pattern, "--", rel],
        operation="git log removal history",
        target=f"{rel} ({removal_target})",
    )
    if output is None:
        return None
    commits = _parse_git_commit_timestamps(output)
    if commits:
        return _select_undelivered_commit_time(commits, last_delivered_at)
    return _git_oldest_undelivered_file_time(manifest_path, repo_root, last_delivered_at)


def _find_previous_symlink_source_match(
    file_history: list[_FileCommit],
    item: UndeliveredSourceItem,
    file_label: str,
    repo_root: Path,
    blob_cache: dict[tuple[Path, str], tuple[str, list[str] | None]],
    file_history_cache: dict[tuple[Path, str, str], list[_FileCommit] | None],
) -> tuple[datetime, str] | None:
    """Find when matching contents last disappeared from the current symlink's path."""
    next_snapshot: _FileCommit | None = None
    for (is_symlink, target_blob), commits in groupby(
        file_history, key=lambda commit: (commit.new_mode == "120000", commit.new_blob)
    ):
        introduced = list(commits)[-1]
        next_change = next_snapshot
        next_snapshot = introduced
        if next_change is None:
            continue

        if not is_symlink:
            if introduced.new_mode.startswith("100"):
                _, matched_idx = _find_matched_commit_index(
                    [introduced],
                    remote_sha=item.remote_sha,
                    remote_text=item.remote_text,
                    repo_root=repo_root,
                    blob_cache=blob_cache,
                    include_latest=True,
                )
                if matched_idx is not None:
                    return next_change.committed_at, file_label
            continue

        try:
            raw = subprocess.check_output(
                ["git", "-C", str(repo_root), "cat-file", "-p", target_blob],
                stderr=subprocess.DEVNULL,
            )
            target_path_str = raw.decode("utf-8", errors="replace").strip()
        except (subprocess.CalledProcessError, OSError):
            continue

        symlink_parent = item.local_file.parent.resolve()
        try:
            resolved_target = (symlink_parent / target_path_str).resolve()
            resolved_target.relative_to(repo_root.resolve())
        except (ValueError, OSError):
            continue

        target_history = _git_file_history(
            resolved_target, repo_root, file_history_cache, revision=f"{next_change.sha}^1"
        )
        if not target_history:
            continue

        # Include the contents present when this link was introduced and the
        # edits while it was active. Commit ancestry keeps the interval intact
        # when commits have equal or backdated timestamps.
        initial_history = _git_file_history(
            resolved_target, repo_root, file_history_cache, revision=introduced.sha
        )
        if initial_history is None:
            continue
        if initial_history:
            for index, commit in enumerate(target_history):
                if commit.sha == initial_history[0].sha:
                    target_history = target_history[: index + 1]
                    break

        match_status, matched_idx = _find_matched_commit_index(
            target_history,
            remote_sha=item.remote_sha,
            remote_text=item.remote_text,
            repo_root=repo_root,
            blob_cache=blob_cache,
            include_latest=True,
        )
        if match_status == "ok" and matched_idx is not None:
            if matched_idx == 0:
                return next_change.committed_at, file_label
            target_label = _repo_relative_git_path(resolved_target, repo_root)
            if target_label is not None:
                return target_history[matched_idx - 1].committed_at, target_label

    return None


def _resolve_source_item_change(
    item: UndeliveredSourceItem,
    *,
    repo: str | None,
    last_delivered_at: datetime | None,
    manifest_path: Path | None,
    root_cache: dict[Path, Path | None],
    shallow_cache: dict[Path, bool],
    manifest_cache: _ManifestHistoryCache,
    file_history_cache: dict[tuple[Path, str, str], list[_FileCommit] | None],
    blob_cache: dict[tuple[Path, str], tuple[str, list[str] | None]],
) -> tuple[datetime, str] | None:
    if not item.local_file.is_file():
        return None
    repo_root = _resolve_git_repo_root(
        item.local_file, root_cache=root_cache, shallow_cache=shallow_cache
    )
    if repo_root is None:
        return None
    file_label = _repo_relative_git_path(item.local_file, repo_root)
    if file_label is None:
        return None

    file_history = _git_file_history(item.local_file, repo_root, file_history_cache)
    if not file_history:
        return None
    file_created_at = file_history[-1].committed_at

    manifest_label: str | None = None
    manifest_root: Path | None = None
    can_check_manifest = (
        manifest_path is not None
        and manifest_path.is_file()
        and bool(item.entry_target)
        and bool(item.entry_resolved_source)
    )
    if can_check_manifest and manifest_path is not None:
        manifest_root = _resolve_git_repo_root(
            manifest_path, root_cache=root_cache, shallow_cache=shallow_cache
        )
        if manifest_root is None:
            return None
        try:
            manifest_label = manifest_path.resolve().relative_to(manifest_root).as_posix()
        except ValueError:
            return None

    def _lookup_enrollment(floor_ts: datetime | None) -> tuple[str, datetime | None]:
        if not can_check_manifest or manifest_path is None or manifest_root is None:
            return "absent", None
        consumer_target = _normalize_manifest_posix(item.remote_target)
        concrete_source_rel = _normalize_manifest_posix(file_label)
        return manifest_cache.enrollment_time(
            manifest_path,
            manifest_root,
            predicate=lambda snap: _snapshot_matches_source(
                snap,
                repo=repo,
                consumer_target=consumer_target,
                concrete_source_rel=concrete_source_rel,
            ),
            floor_ts=floor_ts,
        )

    def _label_for(selected_at: datetime, enrolled_at: datetime | None) -> str:
        if (
            enrolled_at is not None
            and selected_at == enrolled_at
            and manifest_label is not None
            and not any(commit.committed_at == selected_at for commit in file_history)
        ):
            return f"{manifest_label} ({item.remote_target})"
        return file_label

    if item.kind == "missing":
        status, enrolled_at = _lookup_enrollment(file_created_at)
        if status == "error":
            return None
        first_required_at = _requirement_anchor_at(
            item.local_file, repo_root, file_history, enrolled_at, kind=item.kind
        )
        return first_required_at, _label_for(first_required_at, enrolled_at)

    if item.kind == "drift":
        content_history = file_history
        content_label = file_label
        link_at = None
        is_symlink = item.local_file.is_symlink()
        if is_symlink:
            # The consumer receives the target's contents. The symlink blob only
            # records its path, which still bounds when those contents applied.
            resolved_file = item.local_file.resolve()
            resolved_label = _repo_relative_git_path(resolved_file, repo_root)
            if resolved_label is not None:
                target_history = _git_file_history(resolved_file, repo_root, file_history_cache)
                if target_history is None:
                    return None
                if target_history:
                    content_history = target_history
                    content_label = resolved_label
                    link_at = _link_target_introduced_at(file_history)
        match_status, matched_idx = _find_matched_commit_index(
            content_history,
            remote_sha=item.remote_sha,
            remote_text=item.remote_text,
            repo_root=repo_root,
            blob_cache=blob_cache,
        )
        if match_status == "error":
            return None
        matched_change = None
        if matched_idx is not None:
            source_at = content_history[matched_idx - 1].committed_at
            if link_at is not None and link_at >= source_at:
                matched_change = (link_at, file_label)
            else:
                matched_change = (source_at, content_label)
        if is_symlink and (matched_change is None or matched_change[0] == link_at):
            # A match predating the link may never have been synced through it.
            # Check the earlier contents of this source path.
            previous_match = _find_previous_symlink_source_match(
                file_history,
                item,
                file_label,
                repo_root,
                blob_cache,
                file_history_cache,
            )
            if previous_match is not None:
                matched_change = previous_match
        if matched_change is not None:
            source_at, source_label = matched_change
            status, enrolled_at = _lookup_enrollment(source_at)
            if status == "error":
                return None
            selected_at = max(enrolled_at, source_at) if enrolled_at is not None else source_at
            label = (
                source_label if selected_at == source_at else _label_for(selected_at, enrolled_at)
            )
            return selected_at, label
        if item.remote_text is not None or item.remote_sha is None:
            # Readable remote file matched no historical canonical commit (consumer-side
            # drift): anchor from when this requirement first applied rather than letting
            # a newer source edit renew the lease.
            status, enrolled_at = _lookup_enrollment(file_created_at)
            if status == "error":
                return None
            first_required_at = _requirement_anchor_at(
                item.local_file, repo_root, file_history, enrolled_at, kind=item.kind
            )
            return first_required_at, _label_for(first_required_at, enrolled_at)
        # Remote blob text could not be fetched/decoded and raw SHA did not match: bound
        # file history by manifest applicability and fall back to delivery-anchored selection.
        status, enrolled_at = _lookup_enrollment(file_created_at)
        if status == "error":
            return None
        first_required_at = _requirement_anchor_at(
            item.local_file, repo_root, file_history, enrolled_at, kind=item.kind
        )
        effective_commits = [
            commit.committed_at
            for commit in file_history
            if commit.committed_at > first_required_at
        ]
        effective_commits.append(first_required_at)
        selected_at = _select_undelivered_commit_time(effective_commits, last_delivered_at)
        if selected_at is None:
            return None
        return selected_at, _label_for(selected_at, enrolled_at)

    selected_at = _select_undelivered_commit_time(
        [commit.committed_at for commit in file_history],
        last_delivered_at,
    )
    if selected_at is None:
        return None
    return selected_at, file_label


def find_oldest_undelivered_source_change(
    source_files: Iterable[Path | UndeliveredSourceItem],
    *,
    last_delivered_at: datetime | None = None,
    manifest_path: Path | None = None,
    removal_targets: Iterable[str] = (),
    repo: str | None = None,
    _root_cache: dict[Path, Path | None] | None = None,
    _shallow_cache: dict[Path, bool] | None = None,
    _commit_cache: dict[tuple[str, str], datetime | None] | None = None,
    _manifest_cache: _ManifestHistoryCache | None = None,
    _file_history_cache: dict[tuple[Path, str, str], list[_FileCommit] | None] | None = None,
    _blob_cache: dict[tuple[Path, str], tuple[str, list[str] | None]] | None = None,
) -> tuple[datetime | None, str | None]:
    """Find the oldest undelivered source commit among drifted/missing/obsolete items.

    Returns ``(oldest_commit_time, repo_relative_file_label)``. Fails closed to
    ``(None, None)`` if the repository is shallow or any undelivered item's commit
    timestamp cannot be resolved from git, so unknown-age drift is never masked by a
    newer tracked file.
    """
    path_files: list[Path] = []
    source_items: list[UndeliveredSourceItem] = []
    for item in source_files:
        if isinstance(item, UndeliveredSourceItem):
            source_items.append(item)
        else:
            path_files.append(Path(item))

    files = sorted(set(path_files), key=str)
    unique_items = sorted(
        set(source_items),
        key=lambda entry: (
            str(entry.local_file),
            entry.remote_target,
            entry.kind,
            entry.entry_target or "",
            entry.entry_resolved_source or "",
            entry.remote_sha or "",
        ),
    )
    removals = sorted({str(target) for target in removal_targets if target})
    if not files and not unique_items and not removals:
        return None, None

    root_cache = _root_cache if _root_cache is not None else {}
    shallow_cache = _shallow_cache if _shallow_cache is not None else {}
    commit_cache = _commit_cache if _commit_cache is not None else {}
    manifest_cache = _manifest_cache if _manifest_cache is not None else _ManifestHistoryCache()
    file_history_cache = _file_history_cache if _file_history_cache is not None else {}
    blob_cache = _blob_cache if _blob_cache is not None else {}

    oldest: tuple[datetime, str] | None = None

    for file_path in files:
        if not file_path.is_file():
            return None, None
        repo_root = _resolve_git_repo_root(
            file_path, root_cache=root_cache, shallow_cache=shallow_cache
        )
        if repo_root is None:
            return None, None
        try:
            label = file_path.resolve().relative_to(repo_root).as_posix()
        except ValueError:
            return None, None
        cache_key = ("file", str(file_path.resolve()))
        if cache_key not in commit_cache:
            commit_cache[cache_key] = _git_oldest_undelivered_file_time(
                file_path, repo_root, last_delivered_at
            )
        commit_time = commit_cache[cache_key]
        if commit_time is None:
            return None, None
        candidate = (commit_time, label)
        if oldest is None or candidate < oldest:
            oldest = candidate

    for source_item in unique_items:
        resolved_candidate = _resolve_source_item_change(
            source_item,
            repo=repo,
            last_delivered_at=last_delivered_at,
            manifest_path=manifest_path,
            root_cache=root_cache,
            shallow_cache=shallow_cache,
            manifest_cache=manifest_cache,
            file_history_cache=file_history_cache,
            blob_cache=blob_cache,
        )
        if resolved_candidate is None:
            return None, None
        if oldest is None or resolved_candidate < oldest:
            oldest = resolved_candidate

    if removals:
        if manifest_path is None or not manifest_path.is_file():
            return None, None
        manifest_root = _resolve_git_repo_root(
            manifest_path, root_cache=root_cache, shallow_cache=shallow_cache
        )
        if manifest_root is None:
            return None, None
        try:
            manifest_label = manifest_path.resolve().relative_to(manifest_root).as_posix()
        except ValueError:
            return None, None
        for removal_target in removals:
            cache_key = ("removal", f"{manifest_path.resolve()}::{repo or ''}::{removal_target}")
            if cache_key not in commit_cache:
                status, enrolled_at = manifest_cache.enrollment_time(
                    manifest_path,
                    manifest_root,
                    predicate=lambda snap, target_key=removal_target: _snapshot_matches_removal(
                        snap,
                        repo=repo,
                        target=target_key,
                    ),
                    operation="git log removal history",
                    target_label=f"{manifest_label} ({removal_target})",
                )
                if status == "ok":
                    commit_cache[cache_key] = enrolled_at
                elif status == "error":
                    commit_cache[cache_key] = None
                else:
                    commit_cache[cache_key] = _git_oldest_undelivered_removal_time(
                        manifest_path, removal_target, manifest_root, last_delivered_at
                    )
            commit_time = commit_cache[cache_key]
            if commit_time is None:
                return None, None
            candidate = (commit_time, f"{manifest_label} ({removal_target})")
            if oldest is None or candidate < oldest:
                oldest = candidate

    return oldest if oldest is not None else (None, None)


def find_oldest_undelivered_changes_by_repo(
    undelivered_sources_by_repo: Mapping[str, Iterable[Path | UndeliveredSourceItem]],
    undelivered_removals_by_repo: Mapping[str, Iterable[str]],
    *,
    last_delivered_by_repo: Mapping[str, datetime | None],
    manifest_path: Path | None = None,
) -> dict[str, tuple[datetime, str]]:
    """Resolve the oldest undelivered source change per consumer repository."""
    root_cache: dict[Path, Path | None] = {}
    shallow_cache: dict[Path, bool] = {}
    commit_cache: dict[tuple[str, str], datetime | None] = {}
    manifest_cache = _ManifestHistoryCache()
    file_history_cache: dict[tuple[Path, str, str], list[_FileCommit] | None] = {}
    blob_cache: dict[tuple[Path, str], tuple[str, list[str] | None]] = {}
    results: dict[str, tuple[datetime, str]] = {}

    for repo, last_delivered_at in sorted(last_delivered_by_repo.items()):
        change_at, change_file = find_oldest_undelivered_source_change(
            undelivered_sources_by_repo.get(repo, ()),
            last_delivered_at=last_delivered_at,
            manifest_path=manifest_path,
            removal_targets=undelivered_removals_by_repo.get(repo, ()),
            repo=repo,
            _root_cache=root_cache,
            _shallow_cache=shallow_cache,
            _commit_cache=commit_cache,
            _manifest_cache=manifest_cache,
            _file_history_cache=file_history_cache,
            _blob_cache=blob_cache,
        )
        if change_at is not None and change_file is not None:
            results[repo] = (change_at, change_file)
    return results


def uncovered_state(
    anchor: dict[str, object],
    now: datetime,
    oldest_undelivered_change_at: datetime | None = None,
    oldest_undelivered_change_file: str | None = None,
) -> dict[str, object]:
    """Classify drift that no open current-plan sync PR covers.

    - Maint 68 delivered the current plan and still no PR covers the repo: uncovered
      since that first delivery; blocking once that is older than the lease.
    - The current plan has not been delivered yet and the oldest undelivered source
      change is known: the lease starts at that commit time (``pending_delivery`` while
      within the lease, whatever the age of the last delivery; blocking ``untracked_drift``
      once past the lease).
    - Without source-change timing, falls back to Maint 68's last delivery time:
      ``pending_delivery`` if Maint 68 delivered within the lease, otherwise blocking.
    - Unreadable delivery history always blocks at once.
    """
    now_utc = _normalize_utc(now)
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
    if isinstance(first, datetime):
        first_utc = _normalize_utc(first)
        first_iso = first_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        return {
            "state": "untracked_drift",
            "blocking": now_utc - first_utc > SYNC_COVERAGE_MAX_AGE,
            "uncovered_since": first_iso,
            "reason": (
                "no open sync PR matches the current compiler plan, which Maint 68 "
                f"first delivered at {first_iso}"
            ),
        }

    change_at = oldest_undelivered_change_at
    if change_at is None:
        raw_change_at = anchor.get("oldest_undelivered_change_at")
        if isinstance(raw_change_at, datetime):
            change_at = raw_change_at
    change_file = oldest_undelivered_change_file
    if change_file is None:
        raw_change_file = anchor.get("oldest_undelivered_change_file")
        if isinstance(raw_change_file, str) and raw_change_file:
            change_file = raw_change_file

    if isinstance(change_at, datetime):
        change_utc = _normalize_utc(change_at)
        change_iso = change_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        file_info = f" ({change_file})" if change_file else ""
        if now_utc - change_utc <= SYNC_COVERAGE_MAX_AGE:
            return {
                "state": "pending_delivery",
                "blocking": False,
                "uncovered_since": change_iso,
                "reason": (
                    f"oldest undelivered source change{file_info} at {change_iso}; "
                    "the next Maint 68 run will deliver it"
                ),
            }
        return {
            "state": "untracked_drift",
            "blocking": True,
            "uncovered_since": change_iso,
            "reason": (
                f"oldest undelivered source change{file_info} at {change_iso} "
                f"exceeded the {lease_hours}h lease without delivery"
            ),
        }

    last = anchor.get("last_delivered_at")
    if isinstance(last, datetime):
        last_utc = _normalize_utc(last)
        last_iso = last_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        if now_utc - last_utc <= SYNC_COVERAGE_MAX_AGE:
            return {
                "state": "pending_delivery",
                "blocking": False,
                "uncovered_since": None,
                "reason": (
                    f"main moved after the last Maint 68 delivery ({last_iso}); "
                    "the next run delivers the current plan"
                ),
            }
        return {
            "state": "untracked_drift",
            "blocking": True,
            "uncovered_since": last_iso,
            "reason": (
                "the current compiler plan was never delivered, and Maint 68 has not delivered "
                f"anything within the {lease_hours}h lease"
            ),
        }
    return {
        "state": "untracked_drift",
        "blocking": True,
        "uncovered_since": None,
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
    global_errors: list[str],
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
        raw_thread_count = pr.get("open_review_thread_count")
        open_threads = None if raw_thread_count is None else int(raw_thread_count)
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
        item
        for item in past_limit_entries
        if isinstance(item.get("open_review_thread_count"), (int, float))
        and item["open_review_thread_count"] > 0
    ]
    canary_lookup_errors = sorted(
        item for item in sync_pr_lookup_errors if item.split(":", 1)[0] in candidate_repos
    )
    watch_lookup_errors = sorted([*canary_lookup_errors, *global_errors])
    return {
        "max_age_hours": int(CANARY_DELIVERY_MAX_AGE.total_seconds() // 3600),
        "pull_requests": entries,
        "past_limit_count": len(past_limit_entries),
        "past_limit_with_open_thread_count": len(with_open_thread),
        "lookup_errors": watch_lookup_errors,
        "complete": not canary_lookup_errors and not global_errors,
    }


def canary_delivery_watch_line(watch: dict[str, object]) -> str:
    if not isinstance(watch, dict) or not watch:
        return ""
    if "max_age_hours" not in watch and "pull_requests" not in watch:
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
    oldest_undelivered_change_at: datetime | None = None,
    oldest_undelivered_change_file: str | None = None,
    oldest_undelivered_changes: dict[str, tuple[datetime, str]] | None = None,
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
        oldest_undelivered_change_at=oldest_undelivered_change_at,
        oldest_undelivered_change_file=oldest_undelivered_change_file,
        oldest_undelivered_changes=oldest_undelivered_changes,
    )
    current_time = now or datetime.now(UTC)
    first_seen = apply_uncovered_clock(remediation_states, uncovered_first_seen, current_time)
    canary_delivery_watch = build_canary_delivery_watch(
        candidate_repos=candidate_repos or set(),
        remediation_states=remediation_states,
        open_sync_prs=open_sync_prs,
        sync_pr_lookup_errors=sync_pr_lookup_errors,
        global_errors=global_errors,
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
        delivery = {
            "plan_id": match.group(0) if match else None,
            "created_at": run.get("created_at"),
            "run_id": run.get("id"),
        }
        # Maint 68 includes the requested receivers before the plan ID in scoped run names.
        prefix = title[: match.start()] if match else title.partition(" source=")[0]
        _, scoped, requested = prefix.partition(" repos=")
        if scoped:
            repos = [repo.strip() for repo in requested.split(",")]
            if not all(REPO_RE.fullmatch(repo) for repo in repos):
                continue
            delivery["repos"] = repos
        deliveries.append(delivery)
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

    directories = DirectorySourceInventory(manifest_path.resolve().parent.parent)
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
        paths=probe_targets(compiled, sections, directories),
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
    undelivered_sources_by_repo: dict[str, set[UndeliveredSourceItem]] = {
        repo: set() for repo in repos
    }
    undelivered_removals_by_repo: dict[str, set[str]] = {repo: set() for repo in repos}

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

    def _check_file(
        local_file: Path,
        remote_target: str,
        repo: str,
        *,
        entry: ManifestEntry | None = None,
    ) -> None:
        """Compare a single local file against its remote counterpart."""
        entry_target = entry.target if entry is not None else None
        entry_resolved_source = entry.resolved_source if entry is not None else None
        entry_is_directory = bool(entry.is_directory) if entry is not None else False
        remote_entry = remote_trees.get(repo, {}).get(remote_target)
        if remote_entry is None:
            missing.add(f"{repo}: {remote_target}")
            undelivered_sources_by_repo[repo].add(
                UndeliveredSourceItem(
                    local_file=local_file,
                    remote_target=remote_target,
                    kind="missing",
                    entry_target=entry_target,
                    entry_resolved_source=entry_resolved_source,
                    entry_is_directory=entry_is_directory,
                )
            )
            return
        if remote_entry.get("type") != "blob" or not remote_entry.get("sha"):
            errors.add(f"{repo}: {remote_target} (unexpected remote tree entry)")
            return
        local_bytes = local_file.read_bytes()
        remote_sha = str(remote_entry["sha"])
        if remote_sha == git_blob_hash(local_bytes):
            return
        # Raw bytes differ -- but maint-68 syncs using a header-insensitive comparison
        # (comparable_lines), so a difference only in leading comment/blank headers is
        # something the syncer will NEVER rewrite; reporting it as drift would be an
        # eternal false positive (review E1). Confirm real drift the same way before
        # flagging. On any fetch/decode failure, fall back to the raw-bytes verdict.
        remote_text = read_blob(repo, remote_sha)
        try:
            local_text = local_bytes.decode("utf-8")
        except UnicodeDecodeError:
            local_text = None
        if remote_text is None or local_text is None:
            drift.add(f"{repo}: {remote_target}")
            undelivered_sources_by_repo[repo].add(
                UndeliveredSourceItem(
                    local_file=local_file,
                    remote_target=remote_target,
                    kind="drift",
                    entry_target=entry_target,
                    entry_resolved_source=entry_resolved_source,
                    entry_is_directory=entry_is_directory,
                    remote_sha=remote_sha,
                    remote_text=remote_text,
                )
            )
            return
        if comparable_lines(local_text) != comparable_lines(remote_text):
            drift.add(f"{repo}: {remote_target}")
            undelivered_sources_by_repo[repo].add(
                UndeliveredSourceItem(
                    local_file=local_file,
                    remote_target=remote_target,
                    kind="drift",
                    entry_target=entry_target,
                    entry_resolved_source=entry_resolved_source,
                    entry_is_directory=entry_is_directory,
                    remote_sha=remote_sha,
                    remote_text=remote_text,
                )
            )

    for section in sections:
        for entry in compiled.section(section):
            local_path = directories.root / entry.resolved_source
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

            is_directory = entry.is_directory or local_path.is_dir()
            if is_directory:
                # Use the compiler's source inventory for the same files Maint 68 delivers.
                directory_files = directories.files(local_path)

            for repo in remote_trees:
                skip_reason = manifest_skip_reason(entry, repo)
                if skip_reason:
                    skipped.add(f"{repo}: {entry.target} ({skip_reason})")
                    continue
                if entry.sync_mode == "create_only" and not repo_overwrites_create_only(
                    entry, repo
                ):
                    continue
                if is_directory:
                    for child in directory_files:
                        rel = child.relative_to(local_path)
                        remote_target = join_remote_path(entry.target, rel)
                        _check_file(child, remote_target, repo, entry=entry)
                else:
                    _check_file(local_path, entry.target, repo, entry=entry)

    for removal in compiled.removals:
        skip_repos = {rule.repo for rule in removal.skip_repos}
        for repo, remote_tree in remote_trees.items():
            if repo not in skip_repos and removal.target in remote_tree:
                obsolete.add(f"{repo}: {removal.target}")
                undelivered_removals_by_repo[repo].add(removal.target)

    deliveries = read_deliveries(getattr(args, "deliveries_json", ""))
    last_delivered_by_repo: dict[str, datetime | None] = {}
    if deliveries is not None:
        for repo in repos:
            if not (undelivered_sources_by_repo[repo] or undelivered_removals_by_repo[repo]):
                continue
            anchor = delivery_anchor(deliveries, current_plan_id, repo=repo)
            if anchor.get("current_plan_first_delivered_at") is None:
                last_delivered_at = anchor.get("last_delivered_at")
                last_delivered_by_repo[repo] = (
                    last_delivered_at if isinstance(last_delivered_at, datetime) else None
                )
    oldest_undelivered_changes = (
        find_oldest_undelivered_changes_by_repo(
            undelivered_sources_by_repo,
            undelivered_removals_by_repo,
            last_delivered_by_repo=last_delivered_by_repo,
            manifest_path=manifest_path,
        )
        if last_delivered_by_repo
        else {}
    )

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
        deliveries=deliveries,
        uncovered_first_seen=read_uncovered_clock(getattr(args, "uncovered_clock", "")),
        oldest_undelivered_changes=oldest_undelivered_changes,
    )
    if gate_entry is not None:
        gate_lines = gate_trigger_lines(repos, gate_entry, remote_trees, read_blob)
        report["gate_triggers"] = gate_lines
        for line in gate_lines:
            print(line)
    write_report_json(args.report_json, report)
    write_uncovered_clock(getattr(args, "uncovered_clock", ""), report)
    write_summary_markdown(args.summary, report)
    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output and not report.get("errors"):
        with open(github_output, "a", encoding="utf-8") as handle:
            handle.write("comparison_complete=true\n")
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
