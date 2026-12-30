"""Maint 89 corpus artifact fetch helper for session adjudication."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from tools import verifier_corpus_fetch_run as fetch


def test_build_download_argv():
    argv = fetch.build_download_argv(run_id="52540827258", dest=Path("/tmp/corpus"))
    assert argv == ["gh", "run", "download", "52540827258", "-D", "/tmp/corpus"]


def test_build_download_argv_rejects_bad_run_id():
    with pytest.raises(ValueError, match="numeric"):
        fetch.build_download_argv(run_id="orch/issue-6490", dest=Path("out"))


def test_discover_record_paths_filters_valid_shards(tmp_path: Path):
    (tmp_path / "verifier-shadow-corpus-0").mkdir()
    good = tmp_path / "verifier-shadow-corpus-0" / "corpus-0.json"
    good.write_text(json.dumps([{"corpus": {"case_id": "c1"}}]), encoding="utf-8")
    (tmp_path / "verifier-shadow-corpus-0" / "readme.txt").write_text("x", encoding="utf-8")
    (tmp_path / "corpus-report.json").write_text("{}", encoding="utf-8")
    paths, errors = fetch.discover_record_paths(tmp_path)
    assert paths == [good]
    assert errors == []


def test_run_download_dry_run(capsys):
    rc = fetch.run_download(
        ["gh", "run", "download", "1", "-D", "out"],
        dry_run=True,
    )
    assert rc == 0
    assert "gh run download" in capsys.readouterr().out


def test_main_download_and_prompts(tmp_path: Path, monkeypatch):
    dest = tmp_path / "dl"
    dest.mkdir()
    shard = dest / "verifier-shadow-corpus-1" / "corpus-1.json"
    shard.parent.mkdir(parents=True)
    shard.write_text(json.dumps([{"corpus": {"case_id": "x"}}]), encoding="utf-8")

    monkeypatch.setattr(fetch.shutil, "which", lambda _n: "/usr/bin/gh")
    calls: list[list[str]] = []

    def fake_download(argv, *, dry_run, gh_executable="gh"):  # noqa: ARG001
        calls.append(list(argv))
        return 0

    prompts_dir = tmp_path / "prompts"
    monkeypatch.setattr(fetch, "run_download", fake_download)
    monkeypatch.setattr(
        fetch,
        "prepare_prompts",
        lambda paths, out: print(f"prompts:{len(paths)}:{out}"),
    )

    rc = fetch.main(
        [
            "--run-id",
            "52540827258",
            "--dest",
            str(dest),
            "--prepare-prompts",
            str(prompts_dir),
        ]
    )
    assert rc == 0
    assert calls[0][3] == "52540827258"


def test_print_session_followup_uses_candidate_flags(capsys):
    fetch.print_session_followup(
        [Path("corpus-0.json")],
        "52540827258",
        provider="anthropic",
        model_id="claude-sonnet-5-6",
    )
    out = capsys.readouterr().out
    assert "claude-sonnet-5-6" in out
    assert "--provider anthropic" in out


def test_corpus_artifact_names_includes_shards_and_report():
    artifacts = [
        {"name": "verifier-shadow-corpus-0", "id": 1},
        {"name": "verifier-shadow-corpus-report", "id": 2},
        {"name": "unrelated", "id": 3},
    ]
    assert fetch.corpus_artifact_names(artifacts) == [
        "verifier-shadow-corpus-0",
        "verifier-shadow-corpus-report",
    ]


def test_print_report_status_meets(tmp_path: Path, capsys):
    report_path = tmp_path / "corpus-report.json"
    report_path.write_text(
        json.dumps(
            {
                "candidates": [
                    {
                        "candidate": "anthropic:claude-sonnet-5-6",
                        "status": "MEETS",
                        "adjudicated_runs": 18,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    assert fetch.print_report_status(report_path, candidate="anthropic:claude-sonnet-5-6") == 0
    assert "MEETS" in capsys.readouterr().out


def test_download_run_corpus_artifacts_via_api_dry_run(capsys):
    rc = fetch.download_run_corpus_artifacts_via_api(
        repo="stranske/Workflows",
        run_id="52540827258",
        token="tok",
        dest=Path("/tmp/maint-89-corpus-52540827258"),
        dry_run=True,
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "52540827258" in out and "verifier-shadow-corpus-report" in out


def test_main_via_api_download(tmp_path: Path, monkeypatch):
    dest = tmp_path / "dl"
    shard_parent = dest / "verifier-shadow-corpus-0"
    shard_parent.mkdir(parents=True)
    shard = shard_parent / "corpus-0.json"
    shard.write_text(json.dumps([{"corpus": {"case_id": "x"}}]), encoding="utf-8")
    report_parent = dest / "verifier-shadow-corpus-report"
    report_parent.mkdir()
    (report_parent / "corpus-report.json").write_text(
        json.dumps(
            {
                "candidates": [
                    {
                        "candidate": "anthropic:claude-sonnet-5-6",
                        "status": "DOES NOT MEET",
                        "adjudicated_runs": 0,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(fetch.shutil, "which", lambda _n: None)
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_REPOSITORY", "stranske/Workflows")

    def fake_api(**kwargs):
        kwargs["dest"].mkdir(parents=True, exist_ok=True)
        return 0

    monkeypatch.setattr(fetch, "download_run_corpus_artifacts_via_api", fake_api)
    rc = fetch.main(
        [
            "--run-id",
            "52540827258",
            "--dest",
            str(dest),
            "--candidate",
            "anthropic:claude-sonnet-5-6",
        ]
    )
    assert rc == 1


def test_discover_record_paths_reports_corrupt_shard(tmp_path: Path):
    bad = tmp_path / "corpus-bad.json"
    bad.write_text("{not-json", encoding="utf-8")
    paths, errors = fetch.discover_record_paths(tmp_path)
    assert paths == []
    assert len(errors) == 1
    assert "JSON error" in errors[0]


def test_prepare_prompts_writes_blind_files(tmp_path: Path, monkeypatch):
    import tools.verifier_shadow_corpus as corpus

    shard = tmp_path / "corpus-0.json"
    shard.write_text(
        json.dumps([{"corpus": {"case_id": "case-a"}, "candidates": []}]),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        corpus,
        "corpus_cases",
        lambda: [{"case_id": "case-a", "evaluable": True, "production_snapshot": {}}],
    )
    monkeypatch.setattr(corpus, "write_prompts", lambda records, cases, out: len(records))
    out_dir = tmp_path / "prompts"
    assert fetch.prepare_prompts([shard], out_dir) == 0


def test_main_via_api_dry_run_returns_before_shard_discovery(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr(fetch.shutil, "which", lambda _n: None)
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_REPOSITORY", "stranske/Workflows")
    dest = tmp_path / "dl"

    def fake_api(**kwargs):
        assert kwargs["dry_run"] is True
        return 0

    monkeypatch.setattr(fetch, "download_run_corpus_artifacts_via_api", fake_api)
    rc = fetch.main(
        [
            "--run-id",
            "52540827258",
            "--dest",
            str(dest),
            "--via-api",
            "--dry-run",
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "found" not in out and "corpus shard" not in out


def test_main_candidate_without_report_exits_nonzero(tmp_path: Path, monkeypatch, capsys):
    dest = tmp_path / "dl"
    dest.mkdir()
    shard = dest / "verifier-shadow-corpus-0" / "corpus-0.json"
    shard.parent.mkdir(parents=True)
    shard.write_text("[]", encoding="utf-8")

    monkeypatch.setattr(fetch.shutil, "which", lambda _n: "/usr/bin/gh")
    monkeypatch.setattr(fetch, "run_download", lambda *_a, **_k: 0)

    rc = fetch.main(
        [
            "--run-id",
            "99",
            "--dest",
            str(dest),
            "--candidate",
            "anthropic:claude-sonnet-5-6",
        ]
    )
    assert rc == 2
    assert "corpus-report.json" in capsys.readouterr().err


def test_main_invokes_gh(monkeypatch, tmp_path: Path):
    dest = tmp_path / "out"
    shard = dest / "corpus-0.json"
    dest.mkdir()
    shard.write_text("[]", encoding="utf-8")

    monkeypatch.setattr(fetch.shutil, "which", lambda _n: "/usr/bin/gh")

    def fake_run(cmd, check=False):  # noqa: ARG001
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(fetch.subprocess, "run", fake_run)
    rc = fetch.main(["--run-id", "99", "--dest", str(dest)])
    assert rc == 0
