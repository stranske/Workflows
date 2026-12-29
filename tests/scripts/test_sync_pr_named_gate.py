"""Unit tests for scripts.sync_pr_named_gate."""

from __future__ import annotations

import json

import pytest
from scripts import sync_pr_named_gate as gate


def test_parse_source_sha_reads_pr_body_metadata() -> None:
    body = "Sync delivery\n\n**Source SHA:** `ee72a0d91d318786dce3908f104766a2f7928ccc`\n"
    assert gate.parse_source_sha(body) == "ee72a0d91d318786dce3908f104766a2f7928ccc"


def test_annotations_to_github_log_formats_ruff_diagnostics() -> None:
    annotations = [
        {
            "path": "scripts/check_deliberate_break.py",
            "message": "scripts/check_deliberate_break.py:23:1: N816 example",
        }
    ]
    pseudo = gate.annotations_to_github_log(annotations)
    assert "file=scripts/check_deliberate_break.py" in pseudo


def test_source_is_post_fix_uses_prefix_and_git_ancestry() -> None:
    fix_sha = "ee72a0d91d318786dce3908f104766a2f7928ccc"
    assert gate.source_is_post_fix(fix_sha, fix_sha=fix_sha)
    assert not gate.source_is_post_fix(
        "a6ba22107f981e9531d41c71fbf39ae9530e3279",
        fix_sha=fix_sha,
        stale_sha="a6ba22107f981e9531d41c71fbf39ae9530e3279",
    )


def test_fetch_named_check_gate_maps_check_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    def _pull(_repo: str, _pr: int, _token: str | None) -> dict:
        return {"head": {"sha": "abc"}, "body": "", "state": "open"}

    def _checks(_owner: str, _repo: str, _sha: str, _token: str | None) -> dict:
        return {
            "check_runs": [
                {
                    "name": "python ci / lint-ruff",
                    "status": "completed",
                    "conclusion": "success",
                    "id": 1,
                }
            ]
        }

    monkeypatch.setattr(gate.api_client, "fetch_pull_request", _pull)
    monkeypatch.setattr(gate.api_client, "fetch_commit_check_runs", _checks)

    result = gate.fetch_named_check_gate(
        "stranske/Deliverable-Render", 196, "python ci / lint-ruff", token="tok"
    )
    assert result.named_gate_passed
    assert result.head_sha == "abc"


def test_fetch_named_check_gate_uses_caller_supplied_pr_not_hardcoded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression for #6651: the gate must query the caller's PR, never a hardcoded one.

    The deleted ``dl240_named_gate`` hardcoded Doc-Lineage #251 as its evidence
    source. Its replacement takes repo/PR/check from the caller, so asking for
    #240 must fetch #240.
    """
    seen: dict[str, object] = {}

    def _pull(repo: str, pr: int, _token: str | None) -> dict:
        seen["repo"] = repo
        seen["pr"] = pr
        return {"head": {"sha": "abc"}, "body": "", "state": "closed"}

    def _checks(owner: str, repo: str, sha: str, _token: str | None) -> dict:
        assert (owner, repo, sha) == ("stranske", "Doc-Lineage", "abc")
        return {
            "check_runs": [
                {
                    "name": "python ci / lint-ruff",
                    "status": "completed",
                    "conclusion": "success",
                    "id": 1,
                }
            ]
        }

    monkeypatch.setattr(gate.api_client, "fetch_pull_request", _pull)
    monkeypatch.setattr(gate.api_client, "fetch_commit_check_runs", _checks)

    result = gate.fetch_named_check_gate(
        "stranske/Doc-Lineage", 240, "python ci / lint-ruff", token="tok"
    )
    assert seen == {"repo": "stranske/Doc-Lineage", "pr": 240}
    assert result.pr_number == 240
    assert result.named_gate_passed


def test_cli_json_exit_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    green = gate.NamedCheckGate(
        repository="stranske/x",
        pr_number=1,
        check_names=("ci",),
        head_sha="h",
        source_sha=None,
        checks=({"status": "completed", "conclusion": "success", "id": 1},),
    )
    monkeypatch.setattr(gate, "fetch_named_check_gate", lambda *a, **k: green)
    assert gate.main(["--repo", "stranske/x", "--pr", "1", "--check-name", "ci", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["cleared"] is True
