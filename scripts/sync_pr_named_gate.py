"""Query a consumer sync pull request for a named GitHub check conclusion.

Replaces per-issue ``*_named_gate.py`` helpers: pass repository, PR number, and the
exact check run display name(s) to verify clearance after Maint 68 regeneration.

CLI::

    python -m scripts.sync_pr_named_gate --repo stranske/Deliverable-Render --pr 196 \\
        --check-name "python ci / lint-ruff"
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts import api_client

_SOURCE_SHA_RE = re.compile(r"\*\*Source SHA:\*\*\s*`([0-9a-f]{40})`", re.IGNORECASE)


@dataclass(frozen=True)
class NamedCheckGate:
    repository: str
    pr_number: int
    check_names: tuple[str, ...]
    head_sha: str
    source_sha: str | None
    checks: tuple[dict[str, Any], ...]
    pr_state: str | None = None

    @property
    def named_gate_passed(self) -> bool:
        """All requested check runs completed successfully."""
        if len(self.checks) != len(self.check_names):
            return False
        return all(
            run.get("status") == "completed" and run.get("conclusion") == "success"
            for run in self.checks
        )


def github_token() -> str | None:
    for key in ("GITHUB_TOKEN", "GH_TOKEN", "WORKFLOWS_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    return None


def parse_source_sha(pr_body: str) -> str | None:
    match = _SOURCE_SHA_RE.search(pr_body)
    return match.group(1).lower() if match else None


def annotations_to_github_log(annotations: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for entry in annotations:
        path = entry.get("path") or ""
        message = entry.get("message") or ""
        if not path.endswith(".py") or not message:
            continue
        lines.append(f"::error file={path}::{message}")
    return "\n".join(lines) + ("\n" if lines else "")


def source_is_post_fix(
    source_sha: str | None,
    *,
    fix_sha: str,
    stale_sha: str | None = None,
    repo_root: Path | None = None,
) -> bool:
    """True when ``source_sha`` is at or after the named Workflows fix revision."""
    if not source_sha:
        return False
    prefix = fix_sha[:8]
    if source_sha.startswith(prefix):
        return True
    if stale_sha and source_sha == stale_sha:
        return False
    root = repo_root or Path(__file__).resolve().parents[1]
    check = subprocess.run(
        ["git", "merge-base", "--is-ancestor", fix_sha, source_sha],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return check.returncode == 0


def source_post_fix_ancestry(
    source_sha: str | None,
    *,
    fix_sha: str,
    repo_root: Path | None = None,
) -> bool | None:
    """True when post-fix, False when pre-fix, None when local history lacks ``source_sha``."""
    if not source_sha:
        return False
    if source_sha.startswith(fix_sha[:8]):
        return True
    root = repo_root or Path(__file__).resolve().parents[1]
    verify = subprocess.run(
        ["git", "cat-file", "-e", f"{source_sha}^{{commit}}"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if verify.returncode != 0:
        return None
    check = subprocess.run(
        ["git", "merge-base", "--is-ancestor", fix_sha, source_sha],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if check.returncode == 0:
        return True
    if check.returncode == 1:
        return False
    return None


def fetch_named_check_gate(
    repository: str,
    pr_number: int,
    *check_names: str,
    token: str | None = None,
) -> NamedCheckGate:
    if not check_names:
        raise ValueError("at least one check name is required")
    owner, repo = repository.split("/", 1)
    auth = token if token is not None else github_token()
    pull = api_client.fetch_pull_request(repository, pr_number, auth)
    head_sha = pull["head"]["sha"]
    source_sha = parse_source_sha(pull.get("body") or "")

    payload = api_client.fetch_commit_check_runs(owner, repo, head_sha, auth)
    all_runs = payload.get("check_runs", [])
    matched: list[dict[str, Any]] = []
    for name in check_names:
        run = next((item for item in all_runs if item.get("name") == name), None)
        if run is None:
            matched.append({"name": name, "status": None, "conclusion": None, "id": None})
        else:
            matched.append(run)

    return NamedCheckGate(
        repository=repository,
        pr_number=pr_number,
        check_names=check_names,
        head_sha=head_sha,
        source_sha=source_sha,
        checks=tuple(matched),
        pr_state=pull.get("state"),
    )


def fetch_check_run_annotations(
    repository: str,
    check_run: dict[str, Any],
    *,
    token: str | None = None,
) -> list[dict[str, Any]]:
    run_id = check_run.get("id")
    if not run_id:
        return []
    owner, repo = repository.split("/", 1)
    auth = token if token is not None else github_token()
    return api_client.fetch_check_run_annotations(owner, repo, int(run_id), auth)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Exit 0 when all named check runs on a sync PR completed successfully."
    )
    parser.add_argument(
        "--repo",
        required=True,
        help="GitHub repository slug (owner/name), e.g. stranske/Deliverable-Render",
    )
    parser.add_argument("--pr", type=int, required=True, help="Pull request number")
    parser.add_argument(
        "--check-name",
        action="append",
        dest="check_names",
        metavar="NAME",
        required=True,
        help="Exact check run display name (repeat for multiple checks)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print gate state as JSON on stdout (exit code still reflects clearance)",
    )
    args = parser.parse_args(argv)
    try:
        gate = fetch_named_check_gate(args.repo, args.pr, *args.check_names)
    except (urllib.error.URLError, OSError, RuntimeError, ValueError) as exc:
        print(f"sync-pr-named-gate: {exc}", file=sys.stderr)
        return 2

    payload = {
        "cleared": gate.named_gate_passed,
        "repository": gate.repository,
        "pr_number": gate.pr_number,
        "head_sha": gate.head_sha,
        "source_sha": gate.source_sha,
        "pr_state": gate.pr_state,
        "checks": [
            {
                "name": gate.check_names[index],
                "id": run.get("id"),
                "status": run.get("status"),
                "conclusion": run.get("conclusion"),
            }
            for index, run in enumerate(gate.checks)
        ],
    }
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif gate.named_gate_passed:
        names = ", ".join(gate.check_names)
        print(f"cleared: {gate.repository}#{gate.pr_number} ({names})")
    else:
        print(
            f"pending: {gate.repository}#{gate.pr_number} " f"checks={payload['checks']!r}",
            file=sys.stderr,
        )
    return 0 if gate.named_gate_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
