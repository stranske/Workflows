"""Tests for scripts/issue_6199_refresh_keepalive_gates.py."""

from __future__ import annotations

from scripts import issue_6199_refresh_keepalive_gates as refresh
from scripts.runner_lib import issue_6199_acceptance as acceptance
from scripts.runner_lib.acceptance_gate import extract_commands


def test_resolve_pull_numbers_discovers_head_branch_without_token(monkeypatch) -> None:
    calls: list[tuple[str, str, str]] = []

    def fake_request(method: str, path: str, token: str = "") -> list[dict[str, int]]:
        calls.append((method, path, token))
        return [{"number": 6202}]

    monkeypatch.setattr(refresh.api_client, "request_json_once", fake_request)
    numbers = refresh.resolve_pull_numbers(
        acceptance.REPO,
        acceptance.ISSUE_NUMBER,
        "",
        head_branch=refresh.DEFAULT_HEAD_BRANCH,
        pull_numbers=None,
    )
    assert numbers == [6202]
    owner = acceptance.REPO.split("/", 1)[0]
    expected_path = (
        f"/repos/{acceptance.REPO}/pulls"
        f"?state=open&head={owner}:{refresh.DEFAULT_HEAD_BRANCH}&per_page=10"
    )
    assert calls == [("GET", expected_path, "")]


def test_refresh_dry_run_without_token(monkeypatch) -> None:
    sample = {"body": "## Why\n\n## Acceptance Criteria\n- [ ] old\n"}
    monkeypatch.setattr(refresh.api_client, "fetch_issue", lambda *a, **k: sample)
    monkeypatch.setattr(
        refresh.api_client, "fetch_pull_request", lambda *a, **k: {"body": sample["body"]}
    )
    monkeypatch.setattr(refresh, "resolve_pull_numbers", lambda *a, **k: [6202])
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("WORKFLOWS_TOKEN", raising=False)
    assert refresh.main([]) == 0


def test_refresh_dry_run_patches_pr_acceptance_for_extractable_gates(monkeypatch, capsys) -> None:
    issue_body = "## Why\n\n## Acceptance Criteria\n- [ ] old\n"
    pr_body = """
### Acceptance Criteria
- [ ] Named test: `tests/scripts/test_validate_run_contract.py::test_window_value_without_return_basis_fails`.
"""
    monkeypatch.setattr(refresh.api_client, "fetch_issue", lambda *a, **k: {"body": issue_body})
    monkeypatch.setattr(refresh.api_client, "fetch_pull_request", lambda *a, **k: {"body": pr_body})
    monkeypatch.setattr(refresh, "resolve_pull_numbers", lambda *a, **k: [6202])
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert refresh.main([]) == 0
    captured = capsys.readouterr()
    assert "--- PR #6202 body ---" in captured.out
    assert extract_commands(captured.out)
