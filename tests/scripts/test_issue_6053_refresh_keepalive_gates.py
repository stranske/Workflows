"""Tests for scripts/issue_6053_refresh_keepalive_gates.py."""

from __future__ import annotations

import pytest
from scripts import issue_6053_refresh_keepalive_gates as refresh
from scripts.runner_lib import issue_6053_acceptance as acceptance
from scripts.runner_lib.acceptance_gate import extract_commands


def _live_open_pr_head_branch(repo: str) -> tuple[str, int]:
    """Pick an open PR head branch from the public pulls list (no auth)."""
    pulls = refresh.api_client.request_json_once(
        "GET",
        f"/repos/{repo}/pulls?state=open&per_page=10",
        "",
    )
    if not isinstance(pulls, list):
        pytest.skip("could not list open pulls without a token")
    for pull in pulls:
        if not isinstance(pull, dict):
            continue
        number = pull.get("number")
        head = pull.get("head")
        ref = head.get("ref") if isinstance(head, dict) else None
        if isinstance(number, int) and isinstance(ref, str) and ref.strip():
            return ref.strip(), number
    pytest.skip("no open pull requests to probe unauthenticated branch lookup")


def test_resolve_pull_numbers_discovers_head_branch_without_token() -> None:
    head_branch, expected_number = _live_open_pr_head_branch(acceptance.REPO)
    numbers = refresh.resolve_pull_numbers(
        acceptance.REPO,
        acceptance.ISSUE_NUMBER,
        "",
        head_branch=head_branch,
        pull_numbers=None,
    )
    assert expected_number in numbers, (
        f"expected PR #{expected_number} for head branch {head_branch!r}, got {numbers}"
    )


def test_refresh_dry_run_without_token(monkeypatch) -> None:
    sample = {"body": "## Tasks\n- [ ] open\n\n## Acceptance Criteria\n- [ ] old\n"}
    monkeypatch.setattr(refresh.api_client, "fetch_issue", lambda *a, **k: sample)
    monkeypatch.setattr(
        refresh.api_client, "fetch_pull_request", lambda *a, **k: {"body": sample["body"]}
    )
    monkeypatch.setattr(refresh, "resolve_pull_numbers", lambda *a, **k: [6167])
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("WORKFLOWS_TOKEN", raising=False)
    assert refresh.main([]) == 0


def test_refresh_dry_run_patches_pr_acceptance_for_extractable_gates(monkeypatch, capsys) -> None:
    issue_body = "## Tasks\n- [ ] open\n\n## Acceptance Criteria\n- [ ] old\n"
    pr_body = """
#### Acceptance criteria
- [ ] Named test: `tests/scripts/test_no_single_issue_gate_scripts.py::test_no_script_is_named_for_one_pull_request` asserts forbidden patterns.
"""
    monkeypatch.setattr(refresh.api_client, "fetch_issue", lambda *a, **k: {"body": issue_body})
    monkeypatch.setattr(refresh.api_client, "fetch_pull_request", lambda *a, **k: {"body": pr_body})
    monkeypatch.setattr(refresh, "resolve_pull_numbers", lambda *a, **k: [99])
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert refresh.main([]) == 0
    captured = capsys.readouterr()
    assert "--- PR #99 body ---" in captured.out
    assert extract_commands(captured.out)
