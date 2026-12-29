"""Maint 89 corpus trial dispatch helper."""

from __future__ import annotations

import subprocess

import pytest
from tools import dispatch_verifier_corpus_trial as dispatch


def test_build_gh_argv_defaults():
    argv = dispatch.build_gh_argv(
        ref="orch/issue-6490",
        candidates="anthropic:claude-sonnet-5-6",
        corpus_fresh=True,
        adjudicator="session",
    )
    assert argv[:5] == [
        "gh",
        "workflow",
        "run",
        dispatch.WORKFLOW_TITLE,
        "--ref",
    ]
    assert "orch/issue-6490" in argv
    assert "-f" in argv and "corpus=true" in argv
    assert "corpus_candidates=anthropic:claude-sonnet-5-6" in argv
    assert "corpus_adjudicator=session" in argv
    assert "corpus_fresh=true" in argv


def test_build_gh_argv_accepts_multiple_candidates():
    argv = dispatch.build_gh_argv(
        ref="main",
        candidates="anthropic:claude-sonnet-5-6,openai:gpt-6.2-sol",
        corpus_fresh=False,
        adjudicator="api",
    )
    joined = " ".join(argv)
    assert "anthropic:claude-sonnet-5-6,openai:gpt-6.2-sol" in joined
    assert "corpus_fresh=false" in joined
    assert "corpus_adjudicator=api" in joined


def test_build_gh_argv_rejects_bad_candidate():
    with pytest.raises(ValueError, match="invalid candidate"):
        dispatch.build_gh_argv(
            ref="main",
            candidates="anthropic claude-sonnet-5-6",
            corpus_fresh=True,
            adjudicator="session",
        )


def test_dispatch_dry_run_prints_command(capsys):
    rc = dispatch.dispatch(
        ["gh", "workflow", "run", "Maint 89", "--ref", "x", "-f", "corpus=true"],
        dry_run=True,
    )
    assert rc == 0
    out = capsys.readouterr().out.strip()
    assert out.startswith("gh workflow run")


def test_main_dry_run(capsys):
    rc = dispatch.main(
        [
            "--ref",
            "orch/issue-6490",
            "--candidates",
            "anthropic:claude-sonnet-5-6",
            "--dry-run",
        ]
    )
    assert rc == 0
    assert "corpus_candidates=anthropic:claude-sonnet-5-6" in capsys.readouterr().out


def test_main_missing_gh(monkeypatch):
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(dispatch.shutil, "which", lambda _name: None)
    rc = dispatch.main(
        ["--ref", "main", "--candidates", "anthropic:claude-sonnet-5-6"],
    )
    assert rc == 2


def test_workflow_dispatch_inputs():
    inputs = dispatch.workflow_dispatch_inputs(
        candidates="anthropic:claude-sonnet-5-6",
        corpus_fresh=True,
        adjudicator="session",
    )
    assert inputs == {
        "corpus": "true",
        "corpus_candidates": "anthropic:claude-sonnet-5-6",
        "corpus_adjudicator": "session",
        "corpus_fresh": "true",
    }


def test_dispatch_via_api_dry_run(capsys):
    rc = dispatch.dispatch_via_github_api(
        repo="stranske/Workflows",
        ref="orch/issue-6490",
        inputs=dispatch.workflow_dispatch_inputs(
            candidates="anthropic:claude-sonnet-5-6",
            corpus_fresh=True,
            adjudicator="session",
        ),
        token="test-token",
        dry_run=True,
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "POST" in out and "orch/issue-6490" in out


def test_main_via_api_when_gh_missing(monkeypatch):
    monkeypatch.setattr(dispatch.shutil, "which", lambda _name: None)
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_REPOSITORY", "stranske/Workflows")
    calls: list[dict[str, object]] = []

    def fake_api(**kwargs):
        calls.append(kwargs)
        return 0

    monkeypatch.setattr(dispatch, "dispatch_via_github_api", fake_api)
    rc = dispatch.main(
        [
            "--ref",
            "orch/issue-6490",
            "--candidates",
            "anthropic:claude-sonnet-5-6",
        ]
    )
    assert rc == 0
    assert calls[0]["repo"] == "stranske/Workflows"
    assert calls[0]["ref"] == "orch/issue-6490"


def test_validate_corpus_dispatch_rejects_production_overlap(monkeypatch):
    import tools.verifier_shadow_corpus as corpus

    monkeypatch.setattr(
        corpus,
        "production_judges",
        lambda: [
            {"provider": "openai", "model": "gpt-6.2-sol"},
            {"provider": "anthropic", "model": "claude-sonnet-5-5"},
        ],
    )
    with pytest.raises(ValueError, match="already in the production pair"):
        dispatch.validate_corpus_dispatch("anthropic:claude-sonnet-5-5")


def test_validate_corpus_dispatch_accepts_incumbent_pair(monkeypatch):
    import tools.verifier_shadow_corpus as corpus

    monkeypatch.setattr(
        corpus,
        "production_judges",
        lambda: [
            {"provider": "openai", "model": "gpt-6.2-sol"},
            {"provider": "anthropic", "model": "claude-sonnet-5-5"},
        ],
    )
    dispatch.validate_corpus_dispatch("anthropic:claude-sonnet-5-6")


def test_print_runbook_includes_promotion_step(capsys):
    rc = dispatch.main(
        [
            "--ref",
            "orch/issue-6490",
            "--candidates",
            "anthropic:claude-sonnet-5-6",
            "--print-runbook",
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "apply_verifier_corpus_registry_promotion.py" in out
    assert "claude-sonnet-5-6" in out
    assert "orch/issue-6490" in out


def test_main_invokes_gh(monkeypatch):
    calls: list[list[str]] = []

    def fake_run(cmd, check=False):  # noqa: ARG001
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(dispatch.shutil, "which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    rc = dispatch.main(
        [
            "--ref",
            "orch/issue-6490",
            "--candidates",
            "anthropic:claude-sonnet-5-6",
        ]
    )
    assert rc == 0
    assert calls[0][0] == "gh"
    assert "corpus_fresh=true" in calls[0]
