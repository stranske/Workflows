#!/usr/bin/env python3
"""Report interop join status for fleet reader repositories."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
# sys.path bootstrap: tested by test_direct_script_without_pythonpath when PYTHONPATH is unset
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import api_client  # noqa: E402

DEFAULT_READERS_CONFIG = ROOT / "config" / "interop_readers.json"
STAGE_FIXTURES = "fixtures"
STAGE_REAL_DOCUMENTS = "real_documents"
COUNTED_STAGES = frozenset({STAGE_FIXTURES, STAGE_REAL_DOCUMENTS})
_HTTP_ERROR_RE = re.compile(r"GitHub API error (\d+): (.*)", re.DOTALL)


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


def _github_response(
    method: str,
    path: str,
    *,
    accept: str = "application/vnd.github+json",
    payload: dict[str, Any] | None = None,
) -> tuple[int, str]:
    """Return HTTP status and response body text."""
    token = _api_token()
    url = f"{api_client.GITHUB_API}{path}"
    try:
        response = api_client._request_response(
            method,
            url,
            token,
            payload,
            accept=accept,
        )
        return response.status_code, response.text
    except RuntimeError as exc:
        match = _HTTP_ERROR_RE.match(str(exc))
        if match:
            return int(match.group(1)), match.group(2)
        raise


def _split_repo(repo: str) -> tuple[str, str]:
    owner, name = repo.split("/", 1)
    return owner, name


def read_joins(repo: str) -> dict[str, Any] | None:
    """Return joins payload, None when the repo declares no joins (HTTP 404)."""
    owner, name = _split_repo(repo)
    path = f"/repos/{owner}/{name}/contents/interop/joins.json"
    try:
        status, body = _github_response(
            "GET",
            path,
            accept="application/vnd.github.raw",
        )
    except RuntimeError as exc:
        raise ReaderUnreadable(repo, f"reading interop/joins.json failed: {exc}") from exc
    if status == 404:
        return None
    if status != 200:
        raise ReaderUnreadable(repo, f"HTTP {status} reading interop/joins.json: {body}")
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ReaderUnreadable(repo, f"interop/joins.json is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ReaderUnreadable(repo, "interop/joins.json body is not a JSON object")
    joins = payload.get("joins")
    if not isinstance(joins, list):
        raise ReaderUnreadable(repo, "interop/joins.json missing a joins list")
    for index, join in enumerate(joins):
        if not isinstance(join, dict):
            raise ReaderUnreadable(repo, f"interop/joins.json joins[{index}] is not an object")
        stage = join.get("stage")
        if stage is not None and not isinstance(stage, str):
            raise ReaderUnreadable(
                repo, f"interop/joins.json joins[{index}].stage must be a string"
            )
    return payload


def path_exists(repo: str, path: str, *, ref: str | None = None) -> bool:
    owner, name = _split_repo(repo)
    api_path = f"/repos/{owner}/{name}/contents/{path}"
    if ref:
        api_path = f"{api_path}?ref={quote(ref, safe='')}"
    try:
        status, body = _github_response("GET", api_path)
    except RuntimeError as exc:
        raise ReaderUnreadable(repo, f"checking path {path} failed: {exc}") from exc
    if status == 404:
        return False
    if status != 200:
        raise ReaderUnreadable(repo, f"HTTP {status} checking path {path}")
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ReaderUnreadable(repo, f"path {path} response is not valid JSON: {exc}") from exc
    if isinstance(payload, list):
        return False
    if not isinstance(payload, dict) or not isinstance(payload.get("type"), str):
        raise ReaderUnreadable(repo, f"path {path} response is not a file metadata object")
    return payload.get("type") == "file"


def main_state(repo: str) -> tuple[str, str]:
    owner, name = _split_repo(repo)
    query = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    defaultBranchRef {
      target {
        ... on Commit {
          oid
          statusCheckRollup { state }
        }
      }
    }
  }
}
"""
    try:
        status, body = _github_response(
            "POST",
            "/graphql",
            payload={"query": query, "variables": {"owner": owner, "name": name}},
        )
    except RuntimeError as exc:
        raise ReaderUnreadable(repo, f"GraphQL main state failed: {exc}") from exc
    if status != 200:
        raise ReaderUnreadable(repo, f"GraphQL HTTP {status}: {body}")
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ReaderUnreadable(repo, f"GraphQL response is not valid JSON: {exc}") from exc

    if not isinstance(payload, dict):
        raise ReaderUnreadable(repo, "GraphQL response is not a JSON object")
    if payload.get("errors"):
        raise ReaderUnreadable(repo, f"GraphQL errors: {payload['errors']}")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ReaderUnreadable(repo, "GraphQL response missing data object")
    repository = data.get("repository")
    if not isinstance(repository, dict):
        raise ReaderUnreadable(repo, "GraphQL returned no repository")
    default_ref = repository.get("defaultBranchRef")
    if not isinstance(default_ref, dict):
        raise ReaderUnreadable(repo, "GraphQL defaultBranchRef missing")
    target = default_ref.get("target")
    if not isinstance(target, dict):
        raise ReaderUnreadable(repo, "GraphQL default branch target missing")
    oid = target.get("oid")
    if not isinstance(oid, str) or not oid:
        raise ReaderUnreadable(repo, "GraphQL default branch commit oid missing")
    rollup = target.get("statusCheckRollup")
    if rollup is None and "statusCheckRollup" in target:
        return "NO_STATUS", oid
    if not isinstance(rollup, dict):
        raise ReaderUnreadable(repo, "GraphQL statusCheckRollup missing")
    state = rollup.get("state")
    if not isinstance(state, str):
        raise ReaderUnreadable(repo, "default branch statusCheckRollup.state missing")
    return state, oid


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
            state, ref_sha = main_state(repo)
        except ReaderUnreadable as exc:
            unreadable.append({"repo": repo, "reason": exc.reason})
            reader_rows.append({"repo": repo, "kind": "unreadable", "reason": exc.reason})
            continue

        joins = joins_payload["joins"]
        declared = 0
        passing = 0
        main_ok = state == "SUCCESS"
        reader_broke = False
        stage_deltas = {
            STAGE_REAL_DOCUMENTS: {"declared": 0, "passing": 0},
            STAGE_FIXTURES: {"declared": 0, "passing": 0},
        }

        for join in joins:
            if not isinstance(join, dict):
                continue
            stage = join.get("stage")
            if stage not in COUNTED_STAGES:
                continue
            declared += 1
            stage_deltas[stage]["declared"] += 1
            test_ref = join.get("test")
            if not isinstance(test_ref, str):
                continue
            if not main_ok:
                continue
            try:
                if path_exists(repo, _test_file_path(test_ref), ref=ref_sha):
                    passing += 1
                    stage_deltas[stage]["passing"] += 1
            except ReaderUnreadable as exc:
                unreadable.append({"repo": repo, "reason": exc.reason})
                reader_rows.append({"repo": repo, "kind": "unreadable", "reason": exc.reason})
                reader_broke = True
                break

        if reader_broke:
            continue

        for counted_stage in COUNTED_STAGES:
            totals[counted_stage]["declared"] += stage_deltas[counted_stage]["declared"]
            totals[counted_stage]["passing"] += stage_deltas[counted_stage]["passing"]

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
