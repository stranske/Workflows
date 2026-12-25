"""Tests for scripts/issue_6053_refresh_keepalive_gates.py."""

from __future__ import annotations

from scripts import api_client
from scripts import issue_6053_refresh_keepalive_gates as refresh
from scripts.runner_lib import issue_6053_acceptance as acceptance
from scripts.runner_lib.acceptance_gate import extract_commands


def test_resolve_pull_numbers_discovers_head_branch_without_token() -> None:
    # Pinning a fixed branch (e.g. cursor/issue-6053) breaks once that PR merges.
    # Use any open PR head so the unauthenticated pulls-list discovery stays exercised.
    pulls = api_client.request_json_once(
        "GET",
        f"/repos/{acceptance.REPO}/pulls?state=open&per_page=1",
        "",
    )
    assert isinstance(pulls, list) and pulls, "expected at least one open PR in the fleet repo"
    head_branch = pulls[0]["head"]["ref"]
    numbers = refresh.resolve_pull_numbers(
        acceptance.REPO,
        acceptance.ISSUE_NUMBER,
        "",
        head_branch=head_branch,
        pull_numbers=None,
    )
    assert numbers, f"expected an open PR for head branch {head_branch!r}"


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
