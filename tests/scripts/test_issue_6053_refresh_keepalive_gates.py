"""Tests for scripts/issue_6053_refresh_keepalive_gates.py."""

from __future__ import annotations

from scripts import issue_6053_refresh_keepalive_gates as refresh


def test_refresh_dry_run_without_token(monkeypatch) -> None:
    sample = {"body": "## Tasks\n- [ ] open\n\n## Acceptance Criteria\n- [ ] old\n"}
    monkeypatch.setattr(refresh.api_client, "fetch_issue", lambda *a, **k: sample)
    monkeypatch.setattr(refresh, "_open_pull_numbers", lambda *a, **k: [])
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("WORKFLOWS_TOKEN", raising=False)
    assert refresh.main([]) == 0
