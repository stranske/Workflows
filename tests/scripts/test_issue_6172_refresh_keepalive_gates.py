"""Tests for scripts/issue_6172_refresh_keepalive_gates.py."""

from __future__ import annotations

from scripts import issue_6172_acceptance as acceptance
from scripts import issue_6172_refresh_keepalive_gates as refresh
from scripts.runner_lib.acceptance_gate import extract_commands


def test_resolve_pull_numbers_discovers_head_branch_without_token(monkeypatch) -> None:
    calls: list[tuple[str, str, str]] = []

    def fake_request(method: str, path: str, token: str = "") -> list[dict[str, int]]:
        calls.append((method, path, token))
        return [{"number": 6224}]

    monkeypatch.setattr(refresh.api_client, "request_json_once", fake_request)
    numbers = refresh.resolve_pull_numbers(
        acceptance.REPO,
        acceptance.ISSUE_NUMBER,
        "",
        head_branch=refresh.DEFAULT_HEAD_BRANCH,
        pull_numbers=None,
    )
    assert numbers == [6224]
    owner = acceptance.REPO.split("/", 1)[0]
    expected_path = (
        f"/repos/{acceptance.REPO}/pulls"
        f"?state=open&head={owner}:{refresh.DEFAULT_HEAD_BRANCH}&per_page=10"
    )
    assert calls == [("GET", expected_path, "")]


def test_refresh_dry_run_patches_issue_and_pr_for_extractable_gates(monkeypatch, capsys) -> None:
    issue_body = """## Tasks
- [x] Add checker.

## Acceptance Criteria
- [ ] Named test: `tests/scripts/test_check_test_reversal.py::test_altered_assertion_is_reported` ...
"""
    pr_body = issue_body.replace("## Acceptance Criteria", "### Acceptance Criteria")
    monkeypatch.setattr(
        refresh.api_client,
        "fetch_issue",
        lambda *a, **k: {"body": issue_body},
    )
    monkeypatch.setattr(
        refresh.api_client,
        "fetch_pull_request",
        lambda *a, **k: {"body": pr_body},
    )
    monkeypatch.setattr(refresh, "resolve_pull_numbers", lambda *a, **k: [6224])
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert refresh.main([]) == 0
    captured = capsys.readouterr()
    assert "--- issue body ---" in captured.out
    assert "--- PR #6224 body ---" in captured.out
    assert extract_commands(captured.out)
    assert "- [x] `" in captured.out
