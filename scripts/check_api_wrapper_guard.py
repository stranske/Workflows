#!/usr/bin/env python3
"""Guardrail check for GitHub API usage in workflows and scripts."""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET_DIRS = (
    ROOT / ".github" / "workflows",
    ROOT / ".github" / "scripts",
    ROOT / "scripts",
)

SKIP_FILES = {
    ROOT / ".github" / "scripts" / "github-api-with-retry.js",
    ROOT / "templates" / "consumer-repo" / ".github" / "scripts" / "github-api-with-retry.js",
    ROOT / ".github" / "scripts" / "token_load_balancer.js",
    ROOT / ".github" / "actions" / "codex-bootstrap-lite" / "action.yml",
    ROOT / "scripts" / "check_api_wrapper_guard.py",
    ROOT / "scripts" / "consumer_sync" / "check_consumer_sync_drift.py",
    ROOT / "scripts" / "api_client.py",
    # Offline provenance validation compares frozen URL strings; it performs no API calls.
    ROOT / "docs" / "evidence" / "issue-4369" / "observe-maint68.js",
    ROOT / "docs" / "evidence" / "issue-4623" / "verify-observation.js",
    ROOT / "tools" / "verifier_proof_resource_plan.py",
    ROOT / "tools" / "enforce_gate_branch_protection.py",
    # Maintainer 89 operator CLIs: stdlib urllib against api.github.com (no Actions rate-limit wrapper).
    ROOT / "tools" / "dispatch_verifier_corpus_trial.py",
    ROOT / "tools" / "verifier_corpus_fetch_run.py",
    ROOT / "tools" / "verifier_corpus_trial_status.py",
    ROOT / ".github" / "workflows" / "maint-80-langsmith-metrics-dashboard.yml",
    # Health/diagnostic workflows that intentionally test raw API auth
    ROOT / ".github" / "workflows" / "health-keepalive-auth-diagnostic.yml",
    ROOT / ".github" / "workflows" / "health-claude-cli-auth-debug.yml",
    ROOT / "archives" / "diagnostics" / "health-keepalive-auth-diagnostic.yml",
    ROOT / "archives" / "diagnostics" / "health-claude-cli-auth-debug.yml",
}

DIRECT_PATTERNS = [
    (re.compile(r"\bgh\s+api\b", re.IGNORECASE), "direct gh api usage"),
    (re.compile(r"api\.github\.com", re.IGNORECASE), "direct api.github.com usage"),
]

API_CALL_PATTERNS = [
    re.compile(r"\b(?:github|client)\.rest\.", re.IGNORECASE),
    re.compile(r"\b(?:github|client)\.paginate\(", re.IGNORECASE),
    re.compile(r"\b(?:github|client)\.request\(", re.IGNORECASE),
    re.compile(r"\boctokit\.request\(", re.IGNORECASE),
]

WRAPPER_HINTS = (
    "ensureRateLimitWrapped",
    "github-rate-limited-wrapper.js",
    "createTokenAwareRetry",
    "paginateWithRetry",
    "withRetry",
    "github-api-with-retry.js",
)

# Accept either the old or new action name
LOAD_BALANCER_HINTS = {"export-load-balancer-tokens", "setup-api-client"}


def _run_git(args: list[str], allow_exit_codes: set[int] | None = None) -> str:
    allowed = {0} if allow_exit_codes is None else allow_exit_codes
    result = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode not in allowed:
        raise RuntimeError(result.stderr.strip() or "git command failed")
    return result.stdout


def _rev_exists(revision: str) -> bool:
    try:
        _run_git(["rev-parse", "--verify", revision])
    except RuntimeError:
        return False
    return True


def _resolve_base_ref(base_ref: str, base_remote: str) -> str | None:
    candidate = f"{base_remote}/{base_ref}"
    if _rev_exists(candidate):
        return candidate
    with contextlib.suppress(RuntimeError):
        _run_git(["fetch", "--depth", "1", base_remote, base_ref])
    if _rev_exists(candidate):
        return candidate
    if _rev_exists(base_ref):
        return base_ref
    return None


def _collect_changed_files(base_ref: str, base_remote: str) -> list[Path]:
    base = _resolve_base_ref(base_ref, base_remote)
    if not base:
        raise RuntimeError(
            f"Unable to resolve base ref '{base_ref}' from '{base_remote}'. "
            "Ensure the base ref is fetched before running the guard."
        )
    if base:
        try:
            output = _run_git(
                ["diff", "--name-only", "--diff-filter=d", f"{base}..HEAD"],
                allow_exit_codes={0, 1},
            )
            return [ROOT / line.strip() for line in output.splitlines() if line.strip()]
        except RuntimeError:
            pass
    if _rev_exists("HEAD~1"):
        try:
            output = _run_git(
                ["diff", "--name-only", "--diff-filter=d", "HEAD~1..HEAD"],
                allow_exit_codes={0, 1},
            )
            return [ROOT / line.strip() for line in output.splitlines() if line.strip()]
        except RuntimeError:
            pass
    return _collect_all_files()


def _collect_all_files() -> list[Path]:
    files: list[Path] = []
    for directory in TARGET_DIRS:
        if not directory.exists():
            continue
        for path in directory.rglob("*"):
            # Skip node_modules directories (dependencies, not project code)
            if "node_modules" in path.parts:
                continue
            if path.is_file():
                files.append(path)
    return files


def _is_target_file(path: Path) -> bool:
    # Skip node_modules directories (dependencies, not project code)
    if "node_modules" in path.parts:
        return False
    # Skip test directories — tests use mock github objects, not real API clients
    if "__tests__" in path.parts or "tests" in path.parts:
        return False
    # Skip agent ledger files (task tracking, not API usage)
    if path.parent.name == ".agents" and path.stem.endswith("-ledger"):
        return False
    return path not in SKIP_FILES and path.suffix.lower() in {
        ".yml",
        ".yaml",
        ".js",
        ".ts",
        ".py",
    }


def _scan_file(path: Path) -> list[str]:
    try:
        content = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return [f"{path}: unable to read file"]

    violations: list[str] = []
    for pattern, label in DIRECT_PATTERNS:
        for match in pattern.finditer(content):
            line_no = content[: match.start()].count("\n") + 1
            violations.append(f"{path.relative_to(ROOT)}:{line_no}: {label}")

    has_api_calls = any(p.search(content) for p in API_CALL_PATTERNS)
    has_wrapper = any(hint in content for hint in WRAPPER_HINTS)

    if has_api_calls and not has_wrapper:
        for line_no, line in enumerate(content.splitlines(), start=1):
            if any(p.search(line) for p in API_CALL_PATTERNS):
                violations.append(
                    f"{path.relative_to(ROOT)}:{line_no}: API call without createTokenAwareRetry"
                )

    if (
        path.suffix.lower() in {".yml", ".yaml"}
        and has_api_calls
        and not any(hint in content for hint in LOAD_BALANCER_HINTS)
    ):
        violations.append(
            f"{path.relative_to(ROOT)}: missing export-load-balancer-tokens or setup-api-client step"
        )

    return violations


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check for unwrapped GitHub API usage in workflows/scripts."
    )
    parser.add_argument("--base-ref", default=os.environ.get("GITHUB_BASE_REF", "main"))
    parser.add_argument("--base-remote", default=os.environ.get("BASE_REMOTE", "origin"))
    parser.add_argument("--all", action="store_true", help="Scan all files, not just diffs.")
    parser.add_argument("--output", help="Write report to the given file.")
    args = parser.parse_args()

    if args.all:
        candidates = _collect_all_files()
    else:
        candidates = _collect_changed_files(args.base_ref, args.base_remote)

    files = [path for path in candidates if _is_target_file(path)]

    if not files:
        if args.output:
            Path(args.output).write_text("No matching files to scan.\n", encoding="utf-8")
        return 0

    issues: list[str] = []
    for path in files:
        issues.extend(_scan_file(path))

    report_lines = []
    if issues:
        report_lines.append("API guard violations detected:\n")
        report_lines.extend(f"- {issue}" for issue in issues)
    else:
        report_lines.append("No API guard violations detected.")

    report = "\n".join(report_lines) + "\n"

    if args.output:
        Path(args.output).write_text(report, encoding="utf-8")
    else:
        sys.stdout.write(report)

    return 1 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
