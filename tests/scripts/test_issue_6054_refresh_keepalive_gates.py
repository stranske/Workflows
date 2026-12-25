"""Tests for scripts/issue_6054_refresh_keepalive_gates.py."""

from __future__ import annotations

from scripts import issue_6054_refresh_keepalive_gates as refresh
from scripts.runner_lib.acceptance_gate import extract_commands


def test_refresh_dry_run_patches_pr_acceptance_for_extractable_gates(monkeypatch, capsys) -> None:
    issue_body = "## Tasks\n- [ ] open\n\n## Acceptance Criteria\n- [ ] old\n"
    pr_body = """
#### Acceptance criteria
- [ ] Named test: `tests/docs/test_interop_pin_job_is_documented.py::test_f3_names_the_refresh_workflow` asserts F3 names the workflow.
"""
    monkeypatch.setattr(refresh.api_client, "fetch_issue", lambda *a, **k: {"body": issue_body})
    monkeypatch.setattr(refresh.api_client, "fetch_pull_request", lambda *a, **k: {"body": pr_body})
    monkeypatch.setattr(refresh, "resolve_pull_numbers", lambda *a, **k: [99])
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert refresh.main([]) == 0
    captured = capsys.readouterr()
    assert "--- PR #99 body ---" in captured.out
    assert extract_commands(captured.out)
