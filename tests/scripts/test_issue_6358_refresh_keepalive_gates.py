"""Tests for scripts/issue_6358_refresh_keepalive_gates.py."""

from __future__ import annotations

from scripts import issue_6358_refresh_keepalive_gates as refresh
from scripts.runner_lib.acceptance_gate import extract_commands


def test_refresh_dry_run_patches_pr_acceptance_for_extractable_gates(monkeypatch, capsys) -> None:
    issue_body = "## Tasks\n- [ ] open\n\n## Acceptance Criteria\n- [ ] old\n"
    pr_body = """
Closes #6358

### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Either a merged fix includes a passing regression test for `scripts/repo_review_round2_runner.py` that verifies monthly extensions require `--extend-pick`, or a closing comment cites the code or test showing that monthly extensions already require `--extend-pick`.
"""
    monkeypatch.setattr(refresh.api_client, "fetch_issue", lambda *a, **k: {"body": issue_body})
    monkeypatch.setattr(refresh.api_client, "fetch_pull_request", lambda *a, **k: {"body": pr_body})
    monkeypatch.setattr(refresh, "resolve_pull_numbers", lambda *a, **k: [99])
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert refresh.main([]) == 0
    captured = capsys.readouterr()
    assert "--- PR #99 body ---" in captured.out
    _, pr_section = captured.out.split("--- PR #99 body ---", 1)
    commands = extract_commands(pr_section)
    assert commands
    assert all(cmd.command.startswith("pytest ") for cmd in commands)


def test_refresh_skips_pr_without_closes_issue(monkeypatch, capsys) -> None:
    issue_body = "## Acceptance Criteria\n- [ ] old\n"
    pr_body = "## Acceptance Criteria\n- [ ] unrelated\n\nRelated to #6358\n"
    monkeypatch.setattr(refresh.api_client, "fetch_issue", lambda *a, **k: {"body": issue_body})
    monkeypatch.setattr(refresh.api_client, "fetch_pull_request", lambda *a, **k: {"body": pr_body})
    monkeypatch.setattr(refresh, "resolve_pull_numbers", lambda *a, **k: [77])
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert refresh.main([]) == 0
    captured = capsys.readouterr()
    assert "--- PR #77 body ---" not in captured.out


def test_refresh_dry_run_notes_when_only_pr_needs_gate_refresh(monkeypatch, capsys) -> None:
    from scripts import issue_6358_acceptance as acceptance

    issue_body = acceptance.issue_body_with_keepalive_gates(
        "## Tasks\n- [x] done\n\n## Acceptance Criteria\n- [ ] old\n"
    )
    pr_body = """
Closes #6358

### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Either a merged fix includes a passing regression test for `scripts/repo_review_round2_runner.py` that verifies monthly extensions require `--extend-pick`, or a closing comment cites the code or test showing that monthly extensions already require `--extend-pick`.
"""
    monkeypatch.setattr(refresh.api_client, "fetch_issue", lambda *a, **k: {"body": issue_body})
    monkeypatch.setattr(refresh.api_client, "fetch_pull_request", lambda *a, **k: {"body": pr_body})
    monkeypatch.setattr(refresh, "resolve_pull_numbers", lambda *a, **k: [6370])
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert refresh.main([]) == 0
    captured = capsys.readouterr()
    assert "already has keepalive gate wording" in captured.err
    assert "refreshing PR(s): #6370" in captured.err


def test_refresh_reports_missing_gates_when_body_unchanged(monkeypatch, capsys) -> None:
    body = "## Why\nMonthly extend pick enforcement.\n"
    monkeypatch.setattr(refresh.api_client, "fetch_issue", lambda *a, **k: {"body": body})
    monkeypatch.setattr(refresh, "resolve_pull_numbers", lambda *a, **k: [])
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert refresh.main([]) == 1
    captured = capsys.readouterr()
    assert "no extractable keepalive gates" in captured.err
