#!/usr/bin/env python3
"""Report interop join status for fleet reader repositories."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_READERS_CONFIG = ROOT / "config" / "interop_readers.json"
STAGE_FIXTURES = "fixtures"
STAGE_REAL_DOCUMENTS = "real_documents"
COUNTED_STAGES = frozenset({STAGE_FIXTURES, STAGE_REAL_DOCUMENTS})


class ReaderUnreadable(Exception):
    """A reader could not be read (not the same as declaring no joins)."""

    def __init__(self, repo: str, reason: str) -> None:
        self.repo = repo
        self.reason = reason
        super().__init__(f"{repo}: {reason}")


def _api_token() -> str:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("GH_TOKEN or GITHUB_TOKEN is required")
    return token


def _api_request(url: str, accept: str = "application/vnd.github+json") -> tuple[int, bytes]:
    token = _api_token()
    request = urllib.request.Request(
        url,
        headers={
            "Accept": accept,
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def _split_repo(repo: str) -> tuple[str, str]:
    owner, name = repo.split("/", 1)
    return owner, name


def read_joins(repo: str) -> dict[str, Any] | None:
    """Return joins payload, None when the repo declares no joins (HTTP 404)."""
    owner, name = _split_repo(repo)
    url = f"https://api.github.com/repos/{owner}/{name}/contents/interop/joins.json"
    status, body = _api_request(url, accept="application/vnd.github.raw")
    if status == 404:
        return None
    if status != 200:
        detail = body.decode("utf-8", errors="replace")
        raise ReaderUnreadable(repo, f"HTTP {status} reading interop/joins.json: {detail}")
    try:
        payload = json.loads(body.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise ReaderUnreadable(repo, f"interop/joins.json is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ReaderUnreadable(repo, "interop/joins.json body is not a JSON object")
    joins = payload.get("joins")
    if not isinstance(joins, list):
        raise ReaderUnreadable(repo, "interop/joins.json missing a joins list")
    return payload


def path_exists(repo: str, path: str) -> bool:
    owner, name = _split_repo(repo)
    url = f"https://api.github.com/repos/{owner}/{name}/contents/{path}"
    status, _body = _api_request(url, accept="application/vnd.github+json")
    if status == 404:
        return False
    if status != 200:
        raise ReaderUnreadable(repo, f"HTTP {status} checking path {path}")
    return True


def main_state(repo: str) -> str:
    owner, name = _split_repo(repo)
    query = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    defaultBranchRef {
      target {
        ... on Commit {
          statusCheckRollup { state }
        }
      }
    }
  }
}
"""
    url = "https://api.github.com/graphql"
    token = _api_token()
    request = urllib.request.Request(
        url,
        data=json.dumps({"query": query, "variables": {"owner": owner, "name": name}}).encode(
            "utf-8"
        ),
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise ReaderUnreadable(repo, f"GraphQL HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise ReaderUnreadable(repo, f"GraphQL main state failed: {exc}") from exc

    if payload.get("errors"):
        raise ReaderUnreadable(repo, f"GraphQL errors: {payload['errors']}")
    repository = payload.get("data", {}).get("repository")
    if not repository:
        raise ReaderUnreadable(repo, "GraphQL returned no repository")
    target = (repository.get("defaultBranchRef") or {}).get("target") or {}
    rollup = target.get("statusCheckRollup") or {}
    state = rollup.get("state")
    if not isinstance(state, str):
        raise ReaderUnreadable(repo, "default branch statusCheckRollup.state missing")
    return state


def _test_file_path(test_ref: str) -> str:
    if "::" in test_ref:
        return test_ref.split("::", 1)[0]
    return test_ref


def _load_readers_config(path: Path) -> list[str]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    readers = payload.get("readers")
    if not isinstance(readers, list) or not all(isinstance(r, str) for r in readers):
        raise SystemExit(f"invalid readers config: {path}")
    return readers


def assess_readers(readers: list[str]) -> dict[str, Any]:
    totals = {
        STAGE_REAL_DOCUMENTS: {"declared": 0, "passing": 0},
        STAGE_FIXTURES: {"declared": 0, "passing": 0},
    }
    reader_rows: list[dict[str, Any]] = []
    unreadable: list[dict[str, str]] = []

    for repo in readers:
        try:
            joins_payload = read_joins(repo)
        except ReaderUnreadable as exc:
            unreadable.append({"repo": repo, "reason": exc.reason})
            reader_rows.append({"repo": repo, "kind": "unreadable", "reason": exc.reason})
            continue

        if joins_payload is None:
            reader_rows.append({"repo": repo, "kind": "none"})
            continue

        try:
            state = main_state(repo)
        except ReaderUnreadable as exc:
            unreadable.append({"repo": repo, "reason": exc.reason})
            reader_rows.append({"repo": repo, "kind": "unreadable", "reason": exc.reason})
            continue

        joins = joins_payload["joins"]
        declared = 0
        passing = 0
        main_ok = state == "SUCCESS"
        reader_broke = False

        for join in joins:
            if not isinstance(join, dict):
                continue
            stage = join.get("stage")
            if stage not in COUNTED_STAGES:
                continue
            declared += 1
            totals[stage]["declared"] += 1
            test_ref = join.get("test")
            if not isinstance(test_ref, str):
                continue
            if not main_ok:
                continue
            try:
                if path_exists(repo, _test_file_path(test_ref)):
                    passing += 1
                    totals[stage]["passing"] += 1
            except ReaderUnreadable as exc:
                unreadable.append({"repo": repo, "reason": exc.reason})
                reader_rows.append({"repo": repo, "kind": "unreadable", "reason": exc.reason})
                reader_broke = True
                break

        if reader_broke:
            continue

        reader_rows.append(
            {
                "repo": repo,
                "kind": "ok",
                "declared": declared,
                "passing": passing,
                "main": state,
            }
        )

    return {
        "real_documents": totals[STAGE_REAL_DOCUMENTS],
        "fixtures": totals[STAGE_FIXTURES],
        "readers": reader_rows,
        "unreadable": unreadable,
    }


def format_text(report: dict[str, Any]) -> str:
    rd = report["real_documents"]
    fx = report["fixtures"]
    first = (
        f"joins passing on real documents {rd['passing']} / {rd['declared']}; "
        f"on reference runs {fx['passing']} / {fx['declared']}"
    )
    unreadable = report["unreadable"]
    if unreadable:
        repos = ", ".join(item["repo"] for item in unreadable)
        first += f"; unreadable {len(unreadable)} ({repos})"

    lines = [first]
    for row in report["readers"]:
        repo = row["repo"]
        kind = row["kind"]
        if kind == "unreadable":
            lines.append(f"{repo}  UNREADABLE: {row['reason']}")
        elif kind == "none":
            lines.append(f"{repo}  declares no joins")
        else:
            lines.append(
                f"{repo}  declared {row['declared']}  passing {row['passing']}  main {row['main']}"
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Interop join status for fleet readers.")
    parser.add_argument(
        "--readers-config",
        type=Path,
        default=DEFAULT_READERS_CONFIG,
        help="Path to interop_readers.json",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--text", action="store_true", help="Print human-readable report (default).")
    group.add_argument("--json", action="store_true", help="Print JSON report.")
    args = parser.parse_args(argv)

    readers = _load_readers_config(args.readers_config)
    report = assess_readers(readers)

    if args.json:
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
    else:
        sys.stdout.write(format_text(report))

    return 2 if report["unreadable"] else 0


if __name__ == "__main__":
    raise SystemExit(main())