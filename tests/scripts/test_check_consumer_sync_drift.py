import base64
import json
import os
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from scripts.consumer_sync import check_consumer_sync_drift
from scripts.list_registered_consumer_repos import extract_repos
from scripts.sync_manifest_compiler import (
    CompiledManifest,
    DirectorySourceInventory,
    ManifestEntry,
    RemovalEntry,
    SkipRepo,
    compile_manifest,
)


@pytest.mark.parametrize(
    "error_type",
    [
        check_consumer_sync_drift.requests.ConnectionError,
        check_consumer_sync_drift.requests.Timeout,
    ],
)
@pytest.mark.parametrize("failed_stage", ["repo", "tree"])
def test_remote_tree_transport_failure_preserves_unknown(error_type, failed_stage) -> None:
    session = Mock()
    session.get.side_effect = [
        SimpleNamespace(status_code=200, json=lambda: {"default_branch": "release"}),
        error_type("private transport details"),
    ]
    if failed_stage == "repo":
        session.get.side_effect = [error_type("private transport details")]
    operation = "repository access preflight" if failed_stage == "repo" else "repository tree fetch"

    assert check_consumer_sync_drift.fetch_remote_tree(session, "owner/repo") == (
        None,
        f"owner/repo: {operation} failed (requests.{error_type.__name__})",
    )
    expected_urls = [
        "https://api.github.com/repos/owner/repo",
        "https://api.github.com/repos/owner/repo/git/trees/release?recursive=1",
    ]
    assert [call.args[0] for call in session.get.call_args_list] == (
        expected_urls[:1] if failed_stage == "repo" else expected_urls
    )


def test_manual_repo_selection_preserves_valid_fleet_canaries(tmp_path, monkeypatch) -> None:
    configured = Path("config/consumer_sync_canaries.json")
    github_output = tmp_path / "github-output.txt"
    args = SimpleNamespace(
        repos="stranske/trip-planner",
        manifest=".github/sync-manifest.yml",
        canaries=str(configured),
        report_json=str(tmp_path / "report.json"),
        summary=str(tmp_path / "summary.md"),
    )
    read_token = Mock(return_value=(None, {}))
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [])
    monkeypatch.setattr(check_consumer_sync_drift, "select_read_token", read_token)
    monkeypatch.setenv("GITHUB_OUTPUT", str(github_output))

    assert check_consumer_sync_drift.main() == 1
    assert read_token.call_args.kwargs["repos"] == ["stranske/trip-planner"]
    report = json.loads(Path(args.report_json).read_text(encoding="utf-8"))
    assert report["errors"] == ["No GitHub token available for cross-repo reads"]
    assert not github_output.exists() or "comparison_complete=true" not in github_output.read_text(
        encoding="utf-8"
    )


def test_canary_config_validates_authority_before_scoping(tmp_path) -> None:
    registered = ["stranske/trip-planner", "stranske/Template"]
    canaries = tmp_path / "canaries.json"
    canaries.write_text(
        json.dumps({"canaries": [{"repo": "stranske/trip-planner"}]}), encoding="utf-8"
    )
    assert (
        check_consumer_sync_drift.resolve_candidate_repos(
            str(canaries), registered, ["stranske/Template"]
        )
        == set()
    )
    with pytest.raises(ValueError, match="selected consumer repositories must be registered"):
        check_consumer_sync_drift.resolve_candidate_repos(
            str(canaries), registered, ["fixture/not-registered"]
        )

    canaries.write_text(
        json.dumps({"canaries": [{"repo": "fixture/not-registered"}]}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="consumer sync canaries must be registered repositories"):
        check_consumer_sync_drift.resolve_candidate_repos(
            str(canaries), registered, ["stranske/Template"]
        )


def test_main_caches_failed_blob_reads_by_repo_and_sha(tmp_path, monkeypatch) -> None:
    """A cached None is a completed read, including when Gate reuses that blob."""
    source = tmp_path / "managed.yml"
    source.write_text("on:\n  pull_request:\n    types: [opened, synchronize]\n")
    entries = tuple(_make_entry(source=str(source), target=path) for path in ("a.yml", "b.yml"))
    gate = _make_entry(
        source=str(source),
        target=".github/workflows/pr-00-gate.yml",
        sync_mode="create_only",
    )
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": "sha256:" + "a" * 64},
        section=lambda section: (*entries, gate) if section == "workflows" else (),
        removals=(),
    )
    manifest = tmp_path / "manifest.yml"
    manifest.write_text("version: 1\n")
    report_path = tmp_path / "nested" / "report.json"
    summary_path = tmp_path / "nested" / "summary.md"
    repos = ["owner/first", "owner/second"]
    args = SimpleNamespace(
        repos=",".join(repos),
        manifest=str(manifest),
        canaries="unused.json",
        report_json=str(report_path),
        summary=str(summary_path),
    )
    session = object()
    read_blob = Mock(return_value=None)
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [])
    monkeypatch.setattr(check_consumer_sync_drift, "select_read_token", lambda **_: (session, {}))
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_: ([], None))
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_remote_tree",
        lambda *_: (
            {entry.target: {"type": "blob", "sha": "unreadable-sha"} for entry in (*entries, gate)},
            None,
        ),
    )
    monkeypatch.setattr(check_consumer_sync_drift, "remote_blob_text", read_blob)
    github_output = tmp_path / "github-output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(github_output))

    assert check_consumer_sync_drift.main() == 1
    assert Counter(call.args for call in read_blob.call_args_list) == Counter(
        {(session, repo, "unreadable-sha"): 1 for repo in repos}
    )
    assert "comparison_complete=true" in github_output.read_text(encoding="utf-8")
    report = json.loads(report_path.read_text())
    expected_drift = [f"{repo}: {entry.target}" for repo in repos for entry in entries]
    expected_gate = [f"gate triggers: {repo} unknown (Gate unreadable)" for repo in repos]
    assert {key: report[key] for key in ("drift", "missing", "errors", "gate_triggers")} == {
        "drift": expected_drift,
        "missing": [],
        "errors": [],
        "gate_triggers": expected_gate,
    }
    summary = summary_path.read_text()
    for item in (*expected_drift, *expected_gate):
        assert item in summary


def test_registered_gate_cli_preserves_unknowns_without_read_access(tmp_path: Path) -> None:
    """Exercise Health 68's real inputs and entry point, without mocked configuration."""
    root = Path(__file__).resolve().parents[2]
    env = {
        name: value
        for name, value in os.environ.items()
        if name not in check_consumer_sync_drift.TOKEN_ENV_ORDER
    }
    registered = subprocess.run(
        [sys.executable, "scripts/list_registered_consumer_repos.py", "--separator=,"],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=True,
    ).stdout.strip()
    repos = registered.split(",")
    assert repos and all("/" in repo for repo in repos)
    report_path = tmp_path / "report.json"
    summary_path = tmp_path / "summary.md"
    result = subprocess.run(
        [
            sys.executable,
            "scripts/consumer_sync/check_consumer_sync_drift.py",
            "--repos",
            registered,
            "--summary",
            str(summary_path),
            "--report-json",
            str(report_path),
        ],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    report_text = report_path.read_text(encoding="utf-8")
    report = json.loads(report_text)
    assert report["repos"] == repos
    assert report["repo_count"] == len(repos)
    assert report["errors"] == ["No GitHub token available for cross-repo reads"]
    assert report["token_diagnostics"]["error"] == "no_token_candidates"
    gate = next(
        entry
        for entry in compile_manifest(root / ".github/sync-manifest.yml", repo_root=root).section(
            "workflows"
        )
        if entry.target == ".github/workflows/pr-00-gate.yml"
    )
    # Custom skip_repos Gates remain visible; only include_repos narrows FYI scope.
    expected = [
        f"gate triggers: {repo} unknown (Gate/tree unavailable)"
        for repo in repos
        if not gate.include_repos or repo in gate.include_repos
    ]
    assert expected
    assert report["gate_triggers"] == expected
    summary = summary_path.read_text(encoding="utf-8")
    assert [line for line in result.stdout.splitlines() if line.startswith("gate triggers:")] == (
        expected
    )
    for line in expected:
        assert line in summary
    assert "gate triggers: all match" not in result.stdout + result.stderr + report_text + summary


@pytest.mark.parametrize("failed_probe", ["repo", "contents", "credentials"])
def test_read_preflight_reports_unavailable_reads(tmp_path, monkeypatch, capsys, failed_probe):
    """An unavailable GitHub read must produce evidence, without an uncaught exception."""

    class Response:
        status_code = 200

    class Session:
        def __init__(self):
            self.headers = {}

        def get(self, url):
            assert failed_probe != "credentials", "Missing credentials must not issue API requests"
            if failed_probe == "repo" or "/contents/" in url:
                raise check_consumer_sync_drift.requests.ConnectionError("private request details")
            return Response()

    args = SimpleNamespace(
        repos="owner/repo,owner/custom",
        manifest=str(tmp_path / "manifest.yml"),
        canaries="unused.json",
        report_json=str(tmp_path / "report.json"),
        summary=str(tmp_path / "summary.md"),
    )
    Path(args.manifest).write_text("version: 1\n", encoding="utf-8")
    source = tmp_path / "gate.yml"
    source.write_text("on:\n  pull_request:\n    types: [opened, synchronize]\n", encoding="utf-8")
    entry = _make_entry(
        source=str(source),
        target=".github/workflows/pr-00-gate.yml",
        sync_mode="create_only",
        skip_repos=(SkipRepo(repo="owner/custom", reason="Custom Gate"),),
    )
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": "sha256:" + "a" * 64},
        section=lambda section: (entry,) if section == "workflows" else (),
    )
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_: set())
    monkeypatch.setattr(check_consumer_sync_drift, "probe_targets", lambda *_: ["gate.yml"])
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "token_candidates",
        lambda: (
            []
            if failed_probe == "credentials"
            else [{"source": "test-source", "token": "test-value"}]
        ),
    )
    select = check_consumer_sync_drift.select_read_token
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "select_read_token",
        lambda **kwargs: select(**kwargs, session_factory=Session),
    )

    assert check_consumer_sync_drift.main() == 1
    report_text = Path(args.report_json).read_text(encoding="utf-8")
    report = json.loads(report_text)
    assert report["status"] == "drift"
    assert report["counts"]["errors"] == 1
    diagnostics = report["token_diagnostics"]
    assert diagnostics["selected_source"] == ""
    if failed_probe == "credentials":
        assert diagnostics["error"] == "no_token_candidates"
        assert diagnostics["attempted_sources"] == []
        assert diagnostics["rejected"] == []
    else:
        assert diagnostics["error"] == "no_usable_token"
        assert "ConnectionError" in diagnostics["rejected"][0]["reason"]
        assert ("/contents/" in diagnostics["rejected"][0]["reason"]) == (
            failed_probe == "contents"
        )
    output = capsys.readouterr().out
    expected = [
        f"gate triggers: {repo} unknown (Gate/tree unavailable)"
        for repo in ("owner/repo", "owner/custom")
    ]
    assert report["gate_triggers"] == expected
    summary = Path(args.summary).read_text(encoding="utf-8")
    for line in expected:
        assert line in output
        assert line in summary
    assert "gate triggers: all match" not in output + report_text + summary
    for private_detail in ("private request details", "test-value", '"token":'):
        assert private_detail not in output + report_text + summary


@pytest.mark.parametrize("failed_request", ["repo", "tree", "sync_pr"])
def test_post_selection_request_failure_produces_sanitized_report(
    tmp_path, monkeypatch, capsys, failed_request
) -> None:
    """Post-selection request failures must produce sanitized reports and visible uncertainty without uncaught exceptions."""

    class Response:
        status_code = 200

        def json(self):
            # For repo metadata, return default_branch
            # For tree, return tree data
            # For pulls, return []
            return {"default_branch": "main", "tree": [], "truncated": False}

    class FailingSession:
        def __init__(self):
            self.headers = {}
            self.call_count = 0

        def get(self, url, **_kwargs):
            self.call_count += 1
            if failed_request == "repo" and "repos/owner/repo" in url and "/git/trees/" not in url:
                raise check_consumer_sync_drift.requests.ConnectionError(
                    "private connection details"
                )
            if failed_request == "tree" and "/git/trees/main" in url:
                raise check_consumer_sync_drift.requests.Timeout("private timeout details")
            if failed_request == "sync_pr" and "/pulls" in url:
                raise check_consumer_sync_drift.requests.RequestException("private request details")
            return Response()

    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(tmp_path / "manifest.yml"),
        canaries="unused.json",
        report_json=str(tmp_path / "report.json"),
        summary=str(tmp_path / "summary.md"),
    )
    Path(args.manifest).write_text("version: 1\n", encoding="utf-8")
    source = tmp_path / "gate.yml"
    source.write_text("on:\n  pull_request:\n    types: [opened, synchronize]\n", encoding="utf-8")
    entry = _make_entry(
        source=str(source),
        target=".github/workflows/pr-00-gate.yml",
        sync_mode="create_only",
    )
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": "sha256:" + "a" * 64},
        section=lambda section: (entry,) if section == "workflows" else (),
        removals=(),
    )
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_: set())
    monkeypatch.setattr(check_consumer_sync_drift, "probe_targets", lambda *_: ["gate.yml"])
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "token_candidates",
        lambda: [{"source": "test-source", "token": "test-value"}],
    )
    select = check_consumer_sync_drift.select_read_token
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "select_read_token",
        lambda **kwargs: select(**kwargs, session_factory=FailingSession),
    )

    check_consumer_sync_drift.main()
    report_path = Path(args.report_json)
    assert report_path.exists()
    report_text = report_path.read_text(encoding="utf-8")
    report = json.loads(report_text)
    summary_path = Path(args.summary)
    assert summary_path.exists()
    summary = summary_path.read_text(encoding="utf-8")

    output = capsys.readouterr().out

    # For repo and tree failures, errors should be in the errors set
    # For sync_pr failures, errors should be in sync_remediation.lookup_errors
    if failed_request in ("repo", "tree"):
        assert report["errors"]
        # Tree failures prevent gate trigger verification
        assert report["gate_triggers"] == [
            "gate triggers: owner/repo unknown (Gate/tree unavailable)"
        ]
        assert "gate triggers: all match" not in output + report_text + summary
    else:
        # sync_pr failures are in sync_remediation.lookup_errors
        assert report["sync_remediation"]["lookup_errors"]
        # The tree is fetched successfully but is empty, so gate is still unavailable
        assert report["gate_triggers"] == [
            "gate triggers: owner/repo unknown (Gate/tree unavailable)"
        ]
        assert "gate triggers: all match" not in output + report_text + summary

    # Errors are sanitized - no private details or tokens in any output
    for exc_detail in (
        "private connection details",
        "private timeout details",
        "private request details",
        "test-value",
        '"token":',
    ):
        assert exc_detail not in report_text
        assert exc_detail not in summary
        assert exc_detail not in output

    # Gate trigger lines are present in all outputs
    for line in report["gate_triggers"]:
        assert line in output
        assert line in summary


def test_comparable_lines_ignores_leading_comment_and_blank_headers() -> None:
    """maint-68 syncs header-insensitively; the drift checker must match so a
    header-only difference is not reported as eternal drift (review E1)."""
    a = "# header one\n\n# header two\nbody 1\nbody 2\n"
    b = "# a DIFFERENT header\nbody 1\nbody 2\n"
    assert check_consumer_sync_drift.comparable_lines(
        a
    ) == check_consumer_sync_drift.comparable_lines(b)
    # A real body difference is still detected.
    c = "# header\nbody 1\nCHANGED\n"
    assert check_consumer_sync_drift.comparable_lines(
        a
    ) != check_consumer_sync_drift.comparable_lines(c)
    # Only LEADING comment/blank lines are stripped; mid-file comments are kept.
    assert check_consumer_sync_drift.comparable_lines("body\n# mid\nmore\n") == [
        "body",
        "# mid",
        "more",
    ]


def test_build_report_returns_machine_readable_counts() -> None:
    token_diagnostics = {
        "schema": "workflows-drift-token-selection/v1",
        "attempted_sources": ["SERVICE_BOT_PAT"],
        "selected_source": "SERVICE_BOT_PAT",
    }
    report = check_consumer_sync_drift.build_report(
        repos=["owner/b", "owner/a"],
        drift={"owner/b: .github/workflows/a.yml"},
        missing={"owner/a: .github/scripts/a.js"},
        errors=set(),
        obsolete={"owner/a: old.yml"},
        token_diagnostics=token_diagnostics,
    )

    assert report["schema"] == "workflows-consumer-sync-drift/v1"
    assert report["status"] == "drift"
    assert report["repo_count"] == 2
    assert report["counts"] == {
        "drift": 1,
        "missing": 1,
        "errors": 0,
        "obsolete": 1,
        "unmeasured_create_only": 0,
    }
    assert report["repo_summaries"] == {
        "owner/a": {"drift": 0, "missing": 1, "errors": 0, "obsolete": 1},
        "owner/b": {"drift": 1, "missing": 0, "errors": 0, "obsolete": 0},
    }
    assert report["repo_summary_count"] == 2
    assert report["top_repo_gaps"] == [
        {"repo": "owner/a", "total": 2, "drift": 0, "missing": 1, "errors": 0, "obsolete": 1},
        {"repo": "owner/b", "total": 1, "drift": 1, "missing": 0, "errors": 0, "obsolete": 0},
    ]
    assert report["path_prefix_counts"] == {
        "drift": {".github/workflows": 1},
        "missing": {".github/scripts": 1},
        "errors": {},
        "obsolete": {"old.yml": 1},
    }
    assert report["follow_up"] == {
        "workflow": "maint-68-sync-consumer-repos.yml",
        "cadence_note": (
            "Routine template copies wait for the Monday/Thursday 05:00 UTC Maint 68 run. "
            "For an urgent new-source canary outside the schedule, pass "
            "-f urgent_reason=<reason>; open-campaign actions and previews do not need a reason."
        ),
        "all_repos_command": (
            "gh workflow run maint-68-sync-consumer-repos.yml --repo stranske/Workflows --ref main "
            '-f urgent_reason="<why this cannot wait for Monday/Thursday 05:00 UTC>"'
        ),
        "targeted_repos_command": (
            "gh workflow run maint-68-sync-consumer-repos.yml "
            "--repo stranske/Workflows --ref main -f phase=preview "
            "-f repos=owner/a,owner/b"
        ),
    }
    assert report["summary_limits"]["content_error_threshold_per_repo"] == 5
    assert report["sync_remediation"]["state"] == "drift"
    assert report["sync_remediation"]["repo_states"]["owner/a"]["state"] == "untracked_drift"
    assert report["drift"] == ["owner/b: .github/workflows/a.yml"]
    assert report["token_diagnostics"] == token_diagnostics


def test_report_counts_create_only_exclusions(tmp_path, monkeypatch) -> None:
    """Create-only reporting includes repos whose tree retrieval failed."""
    source = tmp_path / ".github" / "workflows" / "example.yml"
    source.parent.mkdir(parents=True)
    source.write_text("name: Example\n", encoding="utf-8")
    manifest = tmp_path / "sync-manifest.yml"
    manifest.write_text("version: 1\n", encoding="utf-8")
    report_path = tmp_path / "report.json"
    entry = _make_entry(
        source=str(source),
        target=".github/workflows/example.yml",
        sync_mode="create_only",
    )
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": "sha256:" + "a" * 64},
        section=lambda section: (entry,) if section == "workflows" else (),
        removals=(),
    )
    args = SimpleNamespace(
        repos="owner/a,owner/b",
        manifest=str(manifest),
        canaries="unused.json",
        report_json=str(report_path),
        summary="",
    )

    monkeypatch.setattr(check_consumer_sync_drift, "COPY_SYNCED_SECTIONS", ("workflows",))
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "select_read_token",
        lambda **_kwargs: (object(), {}),
    )
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_remote_tree",
        lambda _session, repo: (
            ({}, None) if repo == "owner/a" else (None, "owner/b: failed to fetch remote tree")
        ),
    )
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_open_sync_prs",
        lambda _session, _repo: ([], None),
    )

    assert check_consumer_sync_drift.main() == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["counts"]["unmeasured_create_only"] == 2
    assert report["unmeasured_create_only"] == [
        "owner/a: .github/workflows/example.yml",
        "owner/b: .github/workflows/example.yml",
    ]
    assert report["errors"] == ["owner/b: failed to fetch remote tree"]
    assert report["status"] == "drift"


def test_create_only_scope_exclusion_survives_remote_tree_failure(tmp_path, monkeypatch) -> None:
    source = tmp_path / "example.yml"
    source.write_text("name: Example\n", encoding="utf-8")
    manifest = tmp_path / "sync-manifest.yml"
    manifest.write_text("version: 1\n", encoding="utf-8")
    report_path = tmp_path / "report.json"
    entry = _make_entry(
        source=str(source),
        target=".github/workflows/example.yml",
        sync_mode="create_only",
        include_repos=("owner/a",),
    )
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": "sha256:" + "a" * 64},
        section=lambda section: (entry,) if section == "workflows" else (),
        removals=(),
    )
    args = SimpleNamespace(
        repos="owner/a,owner/b",
        manifest=str(manifest),
        canaries="unused.json",
        report_json=str(report_path),
        summary="",
    )
    monkeypatch.setattr(check_consumer_sync_drift, "COPY_SYNCED_SECTIONS", ("workflows",))
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "select_read_token",
        lambda **_kwargs: (object(), {}),
    )
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_remote_tree",
        lambda _session, repo: (
            ({}, None) if repo == "owner/a" else (None, "owner/b: failed to fetch remote tree")
        ),
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))

    assert check_consumer_sync_drift.main() == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["unmeasured_create_only"] == ["owner/a: .github/workflows/example.yml"]
    assert report["skipped"] == [
        "owner/b: .github/workflows/example.yml (Manifest include_repos excludes repo)"
    ]
    assert report["errors"] == ["owner/b: failed to fetch remote tree"]


def test_token_candidates_deduplicates_without_exposing_values() -> None:
    candidates = check_consumer_sync_drift.token_candidates(
        {
            "OWNER_PR_PAT": "same-token",
            "SERVICE_BOT_PAT": "service-token",
            "GH_TOKEN": "same-token",
            "GITHUB_TOKEN": "same-token",
        }
    )

    assert candidates == [
        {"source": "SERVICE_BOT_PAT", "token": "service-token"},
        {"source": "OWNER_PR_PAT", "token": "same-token"},
    ]


class _Response:
    def __init__(self, status_code=200, payload=None, headers=None, json_error=None):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise self._json_error
        return self._payload


class _Session:
    def __init__(self, responses):
        self.responses = iter(responses)

    def get(self, _url, **_kwargs):
        return next(self.responses)


def test_remote_blob_and_response_helpers_cover_api_error_and_decode_paths() -> None:
    encoded = base64.b64encode(b"hello\n").decode()
    assert (
        check_consumer_sync_drift.remote_blob_text(
            _Session([_Response(payload={"encoding": "base64", "content": encoded})]),
            "owner/repo",
            "sha",
        )
        == "hello\n"
    )
    assert (
        check_consumer_sync_drift.remote_blob_text(
            _Session([_Response(payload={"encoding": "utf-8", "content": "hello"})]),
            "owner/repo",
            "sha",
        )
        is None
    )
    assert (
        check_consumer_sync_drift.remote_blob_text(
            _Session([_Response(status_code=500)]), "owner/repo", "sha"
        )
        is None
    )
    assert (
        check_consumer_sync_drift.response_failure_reason(
            _Response(status_code=403, headers={"x-ratelimit-remaining": "0"})
        )
        == "rate_limited"
    )
    assert (
        check_consumer_sync_drift.response_failure_reason(
            _Response(status_code=422, payload={"message": "bad request"})
        )
        == "HTTP 422: bad request"
    )
    assert check_consumer_sync_drift.response_message(_Response(json_error=ValueError())) == ""


def test_probe_targets_and_sync_pr_filtering_cover_manifest_and_api_shapes(tmp_path: Path) -> None:
    directory = tmp_path / "templates"
    directory.mkdir()
    (directory / "child.yml").write_text("name: child\n", encoding="utf-8")
    entries = {
        "workflows": (
            _make_entry(source=str(tmp_path / "missing")),
            _make_entry(source=str(directory), sync_mode="create_only"),
            _make_entry(source=str(directory), target=".github/workflows", is_directory=True),
        )
    }
    compiled = SimpleNamespace(section=lambda section: entries.get(section, ()))
    assert check_consumer_sync_drift.probe_targets(
        compiled, ["workflows"], DirectorySourceInventory(tmp_path)
    ) == [".github/workflows/child.yml"]

    session = _Session(
        [
            _Response(
                payload=[
                    {"head": {"ref": "feature"}},
                    {
                        "number": 7,
                        "title": "sync",
                        "html_url": "https://example/pr/7",
                        "head": {
                            "ref": "sync/workflows-delivery",
                            "repo": {"full_name": "owner/repo"},
                        },
                    },
                    "not-an-object",
                ]
            )
        ]
    )
    prs, error = check_consumer_sync_drift.fetch_open_sync_prs(session, "owner/repo")
    assert error is None
    assert prs == [
        {
            "repo": "owner/repo",
            "number": 7,
            "title": "sync",
            "url": "https://example/pr/7",
            "branch": "sync/workflows-delivery",
            "head_sha": "",
            "head_repo": "owner/repo",
            "created_at": "",
            "updated_at": "",
        }
    ]


def _make_entry(
    source: str = "AGENTS.md",
    target: str | None = None,
    sync_mode: str | None = None,
    include_repos: tuple = (),
    skip_repos: tuple = (),
    overwrite_repos: tuple = (),
    is_directory: bool = False,
    template_sync: str | None = None,
    section: str = "workflows",
) -> ManifestEntry:
    return ManifestEntry(
        source=source,
        resolved_source=source,
        target=target if target is not None else source,
        description="",
        sync_mode=sync_mode,
        include_repos=include_repos,
        skip_repos=skip_repos,
        overwrite_repos=overwrite_repos,
        is_directory=is_directory,
        template_sync=template_sync,
        delivery="copy",
        section=section,
        content_sha256="sha256:" + "a" * 64,
        effect_fingerprint="sha256:" + "b" * 64,
    )


def test_manifest_skip_reason_supports_repo_specific_policy() -> None:
    entry = _make_entry(
        source="AGENTS.md",
        skip_repos=(SkipRepo(repo="owner/custom", reason="Uses historical Agents.md casing"),),
    )

    assert (
        check_consumer_sync_drift.manifest_skip_reason(entry, "owner/custom")
        == "Uses historical Agents.md casing"
    )
    assert check_consumer_sync_drift.manifest_skip_reason(entry, "owner/standard") == ""


@pytest.mark.parametrize(
    ("remote", "expected"),
    [
        (
            "on:\n  pull_request:\n    types: [opened, synchronize, labeled]\n",
            "gate triggers: owner/repo extra=['labeled']",
        ),
        (
            "on:\n  pull_request:\n    types:\n      - opened\n",
            "gate triggers: owner/repo extra=[] missing=['synchronize']",
        ),
        (
            "on:\n  pull_request:\n    types: [synchronize, opened]\njobs: {}\n",
            "gate triggers: all match",
        ),
        (None, "gate triggers: owner/repo unknown (Gate unreadable)"),
        ("on: [", "gate triggers: owner/repo unknown (invalid pull_request.types)"),
        ("on: {}", "gate triggers: owner/repo unknown (invalid pull_request.types)"),
        (
            "on:\n  pull_request:\n    types: opened\n",
            "gate triggers: owner/repo unknown (invalid pull_request.types)",
        ),
    ],
)
def test_gate_trigger_fyi_compares_only_activity_types(tmp_path, remote, expected) -> None:
    source = tmp_path / "gate.yml"
    source.write_text("on:\n  pull_request:\n    types: [opened, synchronize]\n")
    entry = _make_entry(source=str(source), target=".github/workflows/pr-00-gate.yml")
    trees = {"owner/repo": {entry.target: {"type": "blob", "sha": "remote"}}}
    assert check_consumer_sync_drift.gate_trigger_lines(
        ["owner/repo"], entry, trees, lambda *_args: remote
    ) == [expected]


def test_gate_trigger_fyi_respects_exclusions_and_unknowns(tmp_path) -> None:
    source = tmp_path / "gate.yml"
    source.write_text("on:\n  pull_request:\n    types: [opened]\n")
    entry = _make_entry(
        source=str(source),
        target=".github/workflows/pr-00-gate.yml",
        skip_repos=(SkipRepo(repo="owner/custom", reason="Custom Gate"),),
    )
    trees = {
        "owner/match": {
            entry.target: {
                "type": "blob",
                "sha": check_consumer_sync_drift.git_blob_hash(source.read_bytes()),
            }
        }
    }

    def no_fetch(*_args):
        pytest.fail("Identical Gates must not fetch a blob")

    assert check_consumer_sync_drift.gate_trigger_lines(
        ["owner/custom", "owner/match"], entry, trees, no_fetch
    ) == ["gate triggers: owner/custom unknown (Gate/tree unavailable)"]
    trees["owner/custom"] = {entry.target: {"type": "blob", "sha": "custom"}}
    for remote, expected in [
        (
            "on:\n  pull_request:\n    types: [opened, labeled]\n",
            ["gate triggers: owner/custom (custom gate, never overwritten) extra=['labeled']"],
        ),
        (
            "on:\n  pull_request:\n    types: [opened]\njobs: {}\n",
            [
                "gate triggers: owner/custom (custom gate, never overwritten) matches",
                "gate triggers: all match",
            ],
        ),
        (None, ["gate triggers: owner/custom unknown (Gate unreadable)"]),
        ("on: [", ["gate triggers: owner/custom unknown (invalid pull_request.types)"]),
    ]:
        reads = []

        def read_custom(repo, sha, reads=reads, remote=remote):
            reads.append((repo, sha))
            return remote

        assert (
            check_consumer_sync_drift.gate_trigger_lines(
                ["owner/custom", "owner/match"], entry, trees, read_custom
            )
            == expected
        )
        assert reads == [("owner/custom", "custom")]
    trees["owner/custom"] = trees["owner/match"]
    assert check_consumer_sync_drift.gate_trigger_lines(
        ["owner/custom", "owner/match"], entry, trees, no_fetch
    ) == [
        "gate triggers: owner/custom (custom gate, never overwritten) matches",
        "gate triggers: all match",
    ]
    assert check_consumer_sync_drift.gate_trigger_lines(
        ["owner/match", "owner/missing"], entry, trees, no_fetch
    ) == ["gate triggers: owner/missing unknown (Gate/tree unavailable)"]
    source.write_text("on: [")
    assert check_consumer_sync_drift.gate_trigger_lines(
        ["owner/match"], entry, trees, no_fetch
    ) == ["gate triggers: unknown (template unreadable or invalid)"]
    source.unlink()
    assert check_consumer_sync_drift.gate_trigger_lines(
        ["owner/match"], entry, trees, no_fetch
    ) == ["gate triggers: unknown (template unreadable or invalid)"]


@pytest.mark.parametrize(
    ("overwrite", "remote_text", "expected_gate_line"),
    [
        (
            overwrite,
            "on:\n  pull_request:\n    types: [opened, labeled]\n",
            "gate triggers: owner/repo extra=['labeled']",
        )
        for overwrite in (False, True)
    ]
    + [
        pytest.param(
            True,
            None,
            "gate triggers: owner/repo unknown (Gate unreadable)",
            id="cached-unreadable-blob",
        ),
        pytest.param(
            True,
            "",
            "gate triggers: owner/repo unknown (invalid pull_request.types)",
            id="cached-empty-blob",
        ),
    ],
)
def test_main_reports_create_only_gate_fyi_without_authorizing_sync(
    tmp_path, monkeypatch, capsys, overwrite, remote_text, expected_gate_line
) -> None:
    source = tmp_path / "gate.yml"
    source.write_text("on:\n  pull_request:\n    types: [opened]\n")
    entry = _make_entry(
        source=str(source),
        target=".github/workflows/pr-00-gate.yml",
        sync_mode="create_only",
        overwrite_repos=("owner/repo",) if overwrite else (),
    )
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": "sha256:" + "a" * 64},
        section=lambda section: (entry,) if section == "workflows" else (),
        removals=(),
    )
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(tmp_path / "manifest.yml"),
        canaries="unused.json",
        report_json=str(tmp_path / "report.json"),
        summary=str(tmp_path / "summary.md"),
    )
    Path(args.manifest).write_text("version: 1\n")
    monkeypatch.setattr(check_consumer_sync_drift, "COPY_SYNCED_SECTIONS", ("workflows",))
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kw: (object(), {})
    )
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_remote_tree",
        lambda *_args: ({entry.target: {"type": "blob", "sha": "remote"}}, None),
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    calls = []

    def read_blob(*args):
        calls.append(args)
        return remote_text

    monkeypatch.setattr(check_consumer_sync_drift, "remote_blob_text", read_blob)
    assert check_consumer_sync_drift.main() == int(overwrite)
    assert len(calls) == 1, "FYI and regular comparison must share the cached blob"
    report = json.loads(Path(args.report_json).read_text())
    assert report["gate_triggers"] == [expected_gate_line]
    assert expected_gate_line in capsys.readouterr().out
    assert expected_gate_line in Path(args.summary).read_text()
    assert report["counts"]["drift"] == int(overwrite)
    assert report["counts"]["unmeasured_create_only"] == int(not overwrite)


@pytest.mark.parametrize("unreadable_first", [True, False])
def test_main_keeps_unreadable_blob_cache_scoped_to_each_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unreadable_first: bool
) -> None:
    """A failed read must be cached without poisoning another consumer's read."""
    unreadable_repo = "owner/unreadable"
    readable_repo = "owner/readable"
    repos = [unreadable_repo, readable_repo]
    if not unreadable_first:
        repos.reverse()
    source = tmp_path / "gate.yml"
    source.write_text("on:\n  pull_request:\n    types: [opened]\n", encoding="utf-8")
    remote_text = "# Consumer header\n" + source.read_text(encoding="utf-8")
    remote_sha = check_consumer_sync_drift.git_blob_hash(remote_text.encode("utf-8"))
    entry = _make_entry(
        source=str(source),
        target=".github/workflows/pr-00-gate.yml",
        sync_mode="create_only",
        overwrite_repos=tuple(repos),
    )
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": "sha256:" + "a" * 64},
        section=lambda section: (entry,) if section == "workflows" else (),
        removals=(),
    )
    args = SimpleNamespace(
        repos=",".join(repos),
        manifest=str(tmp_path / "manifest.yml"),
        canaries="unused.json",
        report_json=str(tmp_path / "report.json"),
        summary="",
    )
    Path(args.manifest).write_text("version: 1\n", encoding="utf-8")
    session = object()
    monkeypatch.setattr(check_consumer_sync_drift, "COPY_SYNCED_SECTIONS", ("workflows",))
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [object()])
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (session, {})
    )
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_remote_tree",
        lambda *_args: ({entry.target: {"type": "blob", "sha": remote_sha}}, None),
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    calls = []

    def read_blob(actual_session, repo, sha):
        assert actual_session is session
        calls.append((repo, sha))
        return None if repo == unreadable_repo else remote_text

    monkeypatch.setattr(check_consumer_sync_drift, "remote_blob_text", read_blob)

    assert check_consumer_sync_drift.main() == 1
    assert calls == [(repo, remote_sha) for repo in repos]
    report = json.loads(Path(args.report_json).read_text(encoding="utf-8"))
    assert report["drift"] == [f"{unreadable_repo}: {entry.target}"]
    assert report["counts"]["drift"] == 1
    assert report["counts"]["unmeasured_create_only"] == 0
    assert report["gate_triggers"] == [
        f"gate triggers: {unreadable_repo} unknown (Gate unreadable)"
    ]


@pytest.mark.parametrize("template_drift", [False, True])
@pytest.mark.parametrize("trigger_difference", ["extra", "missing", "both", "matching"])
def test_registered_gate_scan_preserves_create_only_and_manifest_exceptions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys,
    template_drift: bool,
    trigger_difference: str,
) -> None:
    """Fleet trigger reporting must not make consumer-owned Gate policy actionable."""
    root = Path(__file__).resolve().parents[2]
    manifest = root / ".github/sync-manifest.yml"
    registered = extract_repos(root / ".github/workflows/maint-68-sync-consumer-repos.yml")
    compiled = compile_manifest(manifest, repo_root=root)
    gate = next(
        entry
        for entry in compiled.section("workflows")
        if entry.target == ".github/workflows/pr-00-gate.yml"
    )
    # Keep the real compiled Gate policy and source; unrelated files are outside this test.
    selected = CompiledManifest(
        version=compiled.version,
        manifest_sha256=compiled.manifest_sha256,
        sections={"workflows": [gate]},
        removals=[],
    )
    source = Path(gate.resolved_source).read_text(encoding="utf-8")
    custom_gate = (
        "on:\n  pull_request:\n"
        "    types: [opened, synchronize, reopened, ready_for_review, labeled]\n"
        "jobs:\n  consumer-policy:\n    runs-on: ubuntu-latest\n    steps: []\n"
    )
    if trigger_difference in {"missing", "both"}:
        # Missing synchronize must remain visible alone and alongside extra labeled.
        custom_gate = custom_gate.replace("synchronize, ", "", 1)
    if trigger_difference in {"missing", "matching"}:
        custom_gate = custom_gate.replace(", labeled", "", 1)
    contents = dict.fromkeys(registered, custom_gate)
    if not template_drift:
        contents["stranske/Template"] = source
    shas = {
        repo: check_consumer_sync_drift.git_blob_hash(text.encode("utf-8"))
        for repo, text in contents.items()
    }
    args = SimpleNamespace(
        repos=",".join(registered),
        manifest=str(manifest),
        canaries=str(root / "config/consumer_sync_canaries.json"),
        report_json=str(tmp_path / "report.json"),
        summary=str(tmp_path / "summary.md"),
    )
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: selected)
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_remote_tree",
        lambda _session, repo: ({gate.target: {"type": "blob", "sha": shas[repo]}}, None),
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    reads = []

    def read_blob(_session, repo, sha):
        assert sha == shas[repo]
        reads.append(repo)
        return contents[repo]

    monkeypatch.setattr(check_consumer_sync_drift, "remote_blob_text", read_blob)

    assert check_consumer_sync_drift.main() == int(template_drift)
    report = json.loads(Path(args.report_json).read_text(encoding="utf-8"))
    assert report["repos"] == registered
    assert report["drift"] == ([f"stranske/Template: {gate.target}"] if template_drift else [])
    assert report["unmeasured_create_only"] == sorted(
        f"{repo}: {gate.target}"
        for repo in registered
        if repo not in {"stranske/Template", "stranske/Manager-Database"}
    )
    assert report["skipped"] == [
        f"stranske/Manager-Database: {gate.target} ({gate.skip_repos[0].reason})"
    ]
    if trigger_difference == "matching":
        # Trigger equality does not require replacing consumer jobs with the template.
        # Template still follows overwrite policy even when its triggers already match.
        expected_lines = [
            "gate triggers: stranske/Manager-Database (custom gate, never overwritten) matches",
            "gate triggers: all match",
        ]
    else:
        expected_lines = [
            f"gate triggers: {repo}"
            + (" (custom gate, never overwritten)" if repo == "stranske/Manager-Database" else "")
            + (" extra=[]" if trigger_difference == "missing" else " extra=['labeled']")
            + (" missing=['synchronize']" if trigger_difference in {"missing", "both"} else "")
            for repo in registered
            if repo != "stranske/Template" or template_drift
        ]
    assert report["gate_triggers"] == expected_lines
    assert sorted(reads) == sorted(
        repo for repo in registered if repo != "stranske/Template" or template_drift
    ), "Every differing Gate must be read once, including skipped and create-only consumers"
    output = capsys.readouterr().out
    summary = Path(args.summary).read_text(encoding="utf-8")
    for line in expected_lines:
        assert line in output and line in summary
    if trigger_difference != "matching":
        assert (
            "gate triggers: all match" not in output + summary + Path(args.report_json).read_text()
        )


def test_manifest_skip_reason_honors_include_repos() -> None:
    entry = _make_entry(source="schema.json", include_repos=("owner/selected",))

    assert check_consumer_sync_drift.manifest_skip_reason(entry, "owner/selected") == ""
    assert (
        check_consumer_sync_drift.manifest_skip_reason(entry, "owner/other")
        == "Manifest include_repos excludes repo"
    )


def test_manifest_skip_reason_uses_default_for_empty_reason() -> None:
    entry = _make_entry(
        source="AGENTS.md",
        skip_repos=(SkipRepo(repo="owner/custom", reason=""),),
    )
    assert (
        check_consumer_sync_drift.manifest_skip_reason(entry, "owner/custom")
        == "Manifest skip for repo"
    )


def test_repo_overwrites_create_only_supports_template_override() -> None:
    entry = _make_entry(sync_mode="create_only", overwrite_repos=("stranske/Template",))

    assert check_consumer_sync_drift.repo_overwrites_create_only(entry, "stranske/Template")
    assert not check_consumer_sync_drift.repo_overwrites_create_only(entry, "stranske/Counter_Risk")


def test_build_report_surfaces_manifest_skips_without_failing() -> None:
    report = check_consumer_sync_drift.build_report(
        repos=["owner/custom"],
        drift=set(),
        missing=set(),
        errors=set(),
        obsolete=set(),
        skipped={"owner/custom: AGENTS.md (Uses historical Agents.md casing)"},
    )

    assert report["status"] == "converged"
    assert report["counts"] == {
        "drift": 0,
        "missing": 0,
        "errors": 0,
        "obsolete": 0,
        "unmeasured_create_only": 0,
    }
    assert report["skip_count"] == 1
    assert report["skipped"] == ["owner/custom: AGENTS.md (Uses historical Agents.md casing)"]
    assert report["sync_remediation"]["state"] == "converged"


def test_build_report_marks_current_sync_pr_as_covered() -> None:
    report = check_consumer_sync_drift.build_report(
        repos=["owner/repo"],
        drift={"owner/repo: .github/workflows/a.yml"},
        missing=set(),
        errors=set(),
        obsolete=set(),
        open_sync_prs=[
            {
                "repo": "owner/repo",
                "number": 12,
                "url": "https://github.com/owner/repo/pull/12",
                "branch": "sync/workflows-delivery",
                "head_repo": "owner/repo",
                "plan_id": "sha256:" + "a" * 64,
                "created_at": "2026-04-26T01:00:00Z",
                "updated_at": "2026-04-26T01:00:00Z",
            }
        ],
        current_plan_id="sha256:" + "a" * 64,
        now=datetime(2026, 4, 26, 2, 0, tzinfo=UTC),
    )

    assert report["status"] == "covered"
    assert report["sync_remediation"]["expected_branch"] == "sync/workflows-delivery"
    assert report["sync_remediation"]["delivery_branch"] == "sync/workflows-delivery"
    assert report["sync_remediation"]["repo_states"]["owner/repo"]["state"] == "covered"


def test_canary_delivery_is_stuck_after_a_day() -> None:
    plan_id = "sha256:" + "a" * 64
    now = datetime(2026, 4, 26, 12, 0, tzinfo=UTC)

    def repo_state(repo: str, *, hours: float, is_canary: bool) -> str:
        branch = "sync/workflows-candidate" if is_canary else "sync/workflows-delivery"
        sync_pr = {
            "repo": repo,
            "number": 99 if is_canary else 100,
            "branch": branch,
            "head_repo": repo,
            "plan_id": plan_id,
            "created_at": (now - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "updated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        report = check_consumer_sync_drift.build_report(
            repos=["owner/canary", "owner/regular"],
            drift={
                "owner/canary: .github/workflows/a.yml",
                "owner/regular: .github/workflows/a.yml",
            },
            missing=set(),
            errors=set(),
            obsolete=set(),
            open_sync_prs=[sync_pr],
            current_plan_id=plan_id,
            candidate_repos={"owner/canary"},
            now=now,
        )
        return report["sync_remediation"]["repo_states"][repo]["state"]

    assert repo_state("owner/canary", hours=23, is_canary=True) == "covered"
    assert repo_state("owner/canary", hours=25, is_canary=True) == "stuck"
    assert repo_state("owner/regular", hours=25, is_canary=False) == "covered"


def test_canary_delivery_watch_keeps_stuck_pr_when_content_compare_is_blocked() -> None:
    plan_id = "sha256:" + "a" * 64
    now = datetime(2026, 4, 26, 12, 0, tzinfo=UTC)
    sync_pr = {
        "repo": "owner/canary",
        "number": 99,
        "branch": "sync/workflows-candidate",
        "head_repo": "owner/canary",
        "plan_id": plan_id,
        "created_at": (now - timedelta(hours=30)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "updated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mergeStateStatus": "BLOCKED",
        "open_review_thread_count": 2,
    }
    report = check_consumer_sync_drift.build_report(
        repos=["owner/canary"],
        drift={"owner/canary: .github/workflows/a.yml"},
        missing=set(),
        errors={"owner/canary: compare .github/workflows/a.yml (HTTP 500)"},
        obsolete=set(),
        open_sync_prs=[sync_pr],
        current_plan_id=plan_id,
        candidate_repos={"owner/canary"},
        now=now,
    )
    state = report["sync_remediation"]["repo_states"]["owner/canary"]["state"]
    watch = report["sync_remediation"]["canary_delivery_watch"]
    assert state == "blocked"
    assert watch["past_limit_count"] == 1
    assert watch["past_limit_with_open_thread_count"] == 1


def test_canary_delivery_watch_preserves_none_open_review_thread_count() -> None:
    plan_id = "sha256:" + "a" * 64
    now = datetime(2026, 4, 26, 12, 0, tzinfo=UTC)
    sync_pr = {
        "repo": "owner/canary",
        "number": 99,
        "branch": "sync/workflows-candidate",
        "head_repo": "owner/canary",
        "plan_id": plan_id,
        "created_at": (now - timedelta(hours=30)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "updated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mergeStateStatus": "BLOCKED",
        "open_review_thread_count": None,
    }
    watch = check_consumer_sync_drift.build_canary_delivery_watch(
        candidate_repos={"owner/canary"},
        remediation_states={},
        open_sync_prs=[sync_pr],
        sync_pr_lookup_errors=[],
        global_errors=[],
        expected_branch="sync/workflows-delivery",
        current_plan_id=plan_id,
        now=now,
    )
    assert watch["pull_requests"][0]["open_review_thread_count"] is None
    assert watch["past_limit_with_open_thread_count"] == 0


def test_canary_delivery_watch_marks_incomplete_on_canary_sync_pr_lookup_errors() -> None:
    plan_id = "sha256:" + "a" * 64
    now = datetime(2026, 4, 26, 12, 0, tzinfo=UTC)
    lookup_error = "owner/canary: open sync pull request lookup failed"
    report = check_consumer_sync_drift.build_report(
        repos=["owner/canary"],
        drift=set(),
        missing=set(),
        errors=set(),
        obsolete=set(),
        open_sync_prs=[],
        sync_pr_lookup_errors=[lookup_error],
        current_plan_id=plan_id,
        candidate_repos={"owner/canary"},
        now=now,
    )
    watch = report["sync_remediation"]["canary_delivery_watch"]
    assert watch["complete"] is False
    assert lookup_error in watch["lookup_errors"]


def test_canary_delivery_watch_line_prints_zero_summary_when_pull_requests_empty() -> None:
    line = check_consumer_sync_drift.canary_delivery_watch_line(
        {
            "max_age_hours": 24,
            "pull_requests": [],
            "past_limit_count": 0,
            "past_limit_with_open_thread_count": 0,
        }
    )
    assert line == "Canary delivery watch: 0 past the 24h limit (0 with open review thread)"


def test_build_report_accepts_the_stable_candidate_branch_only_for_canaries() -> None:
    candidate_pr = {
        "repo": "owner/canary",
        "number": 13,
        "url": "https://github.com/owner/canary/pull/13",
        "branch": "sync/workflows-candidate",
        "head_repo": "owner/canary",
        "plan_id": "sha256:" + "a" * 64,
        "created_at": "2026-04-26T01:00:00Z",
        "updated_at": "2026-04-26T01:00:00Z",
    }
    report = check_consumer_sync_drift.build_report(
        repos=["owner/canary", "owner/regular"],
        drift={
            "owner/canary: .github/workflows/a.yml",
            "owner/regular: .github/workflows/a.yml",
        },
        missing=set(),
        errors=set(),
        obsolete=set(),
        open_sync_prs=[candidate_pr],
        current_plan_id="sha256:" + "a" * 64,
        candidate_repos={"owner/canary"},
        now=datetime(2026, 4, 26, 2, 0, tzinfo=UTC),
    )

    states = report["sync_remediation"]["repo_states"]
    assert states["owner/canary"]["state"] == "covered"
    assert states["owner/canary"]["expected_branch"] == "sync/workflows-candidate"
    assert states["owner/regular"]["state"] == "untracked_drift"
    assert states["owner/regular"]["expected_branch"] == "sync/workflows-delivery"
    assert "-f phase=preview" in report["follow_up"]["targeted_repos_command"]


@pytest.mark.parametrize(
    "case",
    [
        "current",
        "maintenance-source-label",
        "staged-canary",
        "older-plan",
        "wrong-head",
        "visible-text-only",
        "missing-delivery-record",
        "duplicate-delivery-record",
        "conflicting-plans",
        "foreign-source",
        "fork",
        "unlabelled",
        "terminal-record",
    ],
)
def test_sync_coverage_requires_a_current_plan_bound_to_the_api_head(case: str) -> None:
    repo = "stranske/Template"
    plan = "sha256:" + "a" * 64
    head = "e" * 40
    source = "1" * 40
    is_canary = case == "staged-canary"
    branch = "sync/workflows-candidate" if is_canary else "sync/workflows-delivery"
    meta = {
        "schema": "workflows-consumer-sync-pr/v1",
        "consumer_repo": repo,
        "source_repository": "stranske/Workflows" if case != "foreign-source" else "owner/other",
        "source_sha": source,
        "source_commit": source,
        "plan_id": plan,
        "sync_branch": branch,
    }
    record = {
        "schema": "sync-pr-delivery-record/v1",
        "repository": repo,
        "head_observed_sha": head if case != "wrong-head" else "0" * 40,
        "head_observed_at": "2026-11-26T06:42:22Z",
        "source_commit": source,
        "plan_id": plan if case != "conflicting-plans" else "sha256:" + "c" * 64,
        "delivery_state": "staging" if is_canary else "sealed",
        "terminal_disposition": "superseded" if case == "terminal-record" else "",
    }
    source_label = (
        "workflow:source-maintenance"
        if case == "maintenance-source-label"
        else "workflow:source-sync"
    )
    label_names = ["sync", "automated", source_label]
    metadata = f"<!-- workflows-consumer-sync:v1 {json.dumps(meta)} -->"
    delivery = f"<!-- sync-pr-delivery-record:v1 {json.dumps(record)} -->"
    visual = f"**Consumer-sync plan ID:** `{plan}`"
    body = {
        "visible-text-only": visual,
        "missing-delivery-record": f"{visual}\n{metadata}",
        "duplicate-delivery-record": f"{metadata}\n{delivery}\n{delivery}",
    }.get(case, f"{visual}\n{metadata}\n{delivery}")
    item = {
        "number": 1122,
        "body": body,
        "base": {"repo": {"full_name": repo}},
        "head": {
            "ref": branch,
            "sha": head,
            "repo": {"full_name": repo if case != "fork" else "fork/Template"},
        },
        "labels": [{"name": name} for name in label_names if case != "unlabelled"],
        "created_at": "2026-11-26T06:50:31Z",
        "updated_at": "2026-11-26T06:50:31Z",
    }
    session = _Session([_Response(payload=[item])])
    prs, error = check_consumer_sync_drift.fetch_open_sync_prs(session, repo)
    assert error is None
    report = check_consumer_sync_drift.build_report(
        repos=[repo],
        drift={f"{repo}: WORKFLOW_USER_GUIDE.md"},
        missing=set(),
        errors=set(),
        obsolete=set(),
        open_sync_prs=prs,
        current_plan_id=plan if case != "older-plan" else "sha256:" + "b" * 64,
        candidate_repos={repo} if is_canary else set(),
        now=datetime(2026, 11, 26, 9, 41, 55, tzinfo=UTC),
    )
    expected = (
        "covered"
        if case in {"current", "staged-canary", "maintenance-source-label"}
        else "untracked_drift"
    )
    assert report["sync_remediation"]["repo_states"][repo]["state"] == expected


def test_build_report_blocks_unattributed_errors_and_empty_repo_sets() -> None:
    report = check_consumer_sync_drift.build_report(
        repos=["owner/repo"],
        drift={"owner/repo: .github/workflows/a.yml"},
        missing=set(),
        errors={"sync-manifest.yml not found"},
        obsolete=set(),
    )

    assert report["status"] == "drift"
    assert report["sync_remediation"]["repo_states"]["owner/repo"]["state"] == "blocked"
    assert report["sync_remediation"]["global_errors"] == ["sync-manifest.yml not found"]

    # A global error must outrank the "no attributed gaps -> converged" branch,
    # otherwise an unattributable comparison failure reads as a clean repo.
    no_local_drift = check_consumer_sync_drift.build_report(
        repos=["owner/repo"],
        drift=set(),
        missing=set(),
        errors={"sync-manifest.yml not found"},
        obsolete=set(),
    )
    assert no_local_drift["sync_remediation"]["repo_states"]["owner/repo"]["state"] == "blocked"

    empty = check_consumer_sync_drift.build_report(
        repos=[], drift=set(), missing=set(), errors=set(), obsolete=set()
    )
    assert empty["status"] == "drift"
    assert empty["sync_remediation"]["global_errors"] == [
        "no registered consumer repositories supplied"
    ]


def test_build_report_rejects_stale_or_untrusted_coverage() -> None:
    base_pr = {
        "repo": "owner/repo",
        "number": 12,
        "branch": "sync/workflows-delivery",
        "head_repo": "owner/repo",
        "plan_id": "sha256:" + "a" * 64,
    }
    report = check_consumer_sync_drift.build_report(
        repos=["owner/repo"],
        drift={"owner/repo: .github/workflows/a.yml"},
        missing=set(),
        errors=set(),
        obsolete=set(),
        open_sync_prs=[
            {
                **base_pr,
                "created_at": "2026-04-21T01:00:00Z",
                "updated_at": "2026-04-21T01:00:00Z",
            }
        ],
        current_plan_id="sha256:" + "a" * 64,
        now=datetime(2026, 4, 26, 2, 0, tzinfo=UTC),
    )
    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    assert state["state"] == "stuck"
    assert state["blocking"] is True
    assert "121h" in state["reason"]

    untrusted = check_consumer_sync_drift.build_report(
        repos=["owner/repo"],
        drift={"owner/repo: .github/workflows/a.yml"},
        missing=set(),
        errors=set(),
        obsolete=set(),
        open_sync_prs=[
            {
                **base_pr,
                "head_repo": "fork/repo",
                "created_at": "2026-04-26T01:00:00Z",
                "updated_at": "2026-04-26T01:00:00Z",
            }
        ],
        current_plan_id="sha256:" + "a" * 64,
        now=datetime(2026, 4, 26, 2, 0, tzinfo=UTC),
    )
    assert untrusted["sync_remediation"]["repo_states"]["owner/repo"]["state"] == "untracked_drift"


def test_parse_github_timestamp_rejects_naive_values() -> None:
    assert check_consumer_sync_drift.parse_github_timestamp("2026-04-26T01:00:00") is None


@pytest.mark.parametrize(
    ("offset_microseconds", "expected_state", "expected_status"),
    [
        pytest.param(-1, "covered", "covered", id="before-expiry"),
        pytest.param(0, "covered", "covered", id="at-expiry"),
        pytest.param(1, "stuck", "drift", id="after-expiry"),
    ],
)
def test_build_report_sync_pr_coverage_lease_boundary(
    offset_microseconds: int, expected_state: str, expected_status: str
) -> None:
    sync_pr = {
        "repo": "owner/repo",
        "number": 12,
        "branch": "sync/workflows-delivery",
        "head_repo": "owner/repo",
        "plan_id": "sha256:" + "a" * 64,
        "created_at": "2026-04-25T00:00:00Z",
        "updated_at": "2026-04-25T00:00:00Z",
    }
    # Pin the public 108-hour lease independently of the implementation constant.
    now = datetime(2026, 4, 29, 12, tzinfo=UTC) + timedelta(microseconds=offset_microseconds)

    report = check_consumer_sync_drift.build_report(
        repos=["owner/repo"],
        drift={"owner/repo: README.md"},
        missing=set(),
        errors=set(),
        obsolete=set(),
        open_sync_prs=[sync_pr],
        current_plan_id="sha256:" + "a" * 64,
        now=now,
    )

    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    assert state["state"] == expected_state
    assert state["pr"] == sync_pr
    assert state["categories"] == ["drift"]
    assert report["status"] == expected_status
    assert report["drift"] == ["owner/repo: README.md"]


def test_old_delivery_touched_recently_is_stuck() -> None:
    now = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    plan_id = "sha256:" + "a" * 64
    sync_pr = {
        "repo": "owner/repo",
        "number": 42,
        "branch": "sync/workflows-delivery",
        "head_repo": "owner/repo",
        "plan_id": plan_id,
        "created_at": (now - timedelta(hours=148)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "updated_at": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    report = check_consumer_sync_drift.build_report(
        repos=["owner/repo"],
        drift={"owner/repo: README.md"},
        missing=set(),
        errors=set(),
        obsolete=set(),
        open_sync_prs=[sync_pr],
        current_plan_id=plan_id,
        now=now,
    )

    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    assert state["state"] == "stuck"
    assert state["blocking"] is True
    assert "148h" in state["reason"]
    assert state["pr"] == sync_pr
    assert report["status"] == "drift"
    assert report["sync_remediation"]["blocking_repos"] == ["owner/repo"]


def test_recent_delivery_created_ten_hours_ago_is_covered() -> None:
    now = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    plan_id = "sha256:" + "a" * 64
    sync_pr = {
        "repo": "owner/repo",
        "number": 43,
        "branch": "sync/workflows-delivery",
        "head_repo": "owner/repo",
        "plan_id": plan_id,
        "created_at": (now - timedelta(hours=10)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "updated_at": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    report = check_consumer_sync_drift.build_report(
        repos=["owner/repo"],
        drift={"owner/repo: README.md"},
        missing=set(),
        errors=set(),
        obsolete=set(),
        open_sync_prs=[sync_pr],
        current_plan_id=plan_id,
        now=now,
    )

    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    assert state["state"] == "covered"
    assert state["blocking"] is False
    assert state["pr"] == sync_pr
    assert report["status"] == "covered"


@pytest.mark.parametrize(
    "bad_created_at",
    [
        pytest.param(None, id="missing"),
        pytest.param("", id="empty"),
        pytest.param("not-a-timestamp", id="malformed"),
        pytest.param("2026-11-28T11:00:00", id="naive"),
    ],
)
def test_delivery_without_readable_creation_time_is_unknown(bad_created_at: object) -> None:
    now = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    plan_id = "sha256:" + "a" * 64
    sync_pr: dict[str, object] = {
        "repo": "owner/repo",
        "number": 44,
        "branch": "sync/workflows-delivery",
        "head_repo": "owner/repo",
        "plan_id": plan_id,
        "updated_at": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if bad_created_at is not None:
        sync_pr["created_at"] = bad_created_at

    report = check_consumer_sync_drift.build_report(
        repos=["owner/repo"],
        drift={"owner/repo: README.md"},
        missing=set(),
        errors=set(),
        obsolete=set(),
        open_sync_prs=[sync_pr],
        current_plan_id=plan_id,
        now=now,
    )

    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    assert state["state"] == "unknown"
    assert state["blocking"] is True
    assert state["pr"] == sync_pr
    assert report["status"] == "drift"
    assert report["sync_remediation"]["blocking_repos"] == ["owner/repo"]


def test_fetch_open_sync_prs_filters_to_workflows_sync_branches() -> None:
    class Response:
        status_code = 200
        headers: dict[str, str] = {}

        def json(self) -> list[dict[str, object]]:
            return [
                {
                    "number": 5,
                    "title": "ordinary",
                    "html_url": "https://github.com/owner/repo/pull/5",
                    "head": {
                        "ref": "feature/example",
                        "sha": "bad",
                        "repo": {"full_name": "owner/repo"},
                    },
                },
                {
                    "number": 6,
                    "title": "sync",
                    "html_url": "https://github.com/owner/repo/pull/6",
                    "head": {
                        "ref": "sync/workflows-abc123",
                        "sha": "good",
                        "repo": {"full_name": "owner/repo"},
                    },
                    "created_at": "2026-04-26T01:00:00Z",
                    "updated_at": "2026-04-26T02:00:00Z",
                },
                {
                    "number": 7,
                    "title": "newer sync",
                    "html_url": "https://github.com/owner/repo/pull/7",
                    "head": {
                        "ref": "sync/workflows-def456",
                        "sha": "newer",
                        "repo": {"full_name": "owner/repo"},
                    },
                    "created_at": "2026-04-26T03:00:00Z",
                    "updated_at": "2026-04-26T04:00:00Z",
                },
            ]

    class Session:
        requested_urls: list[str] = []

        def get(self, url: str, *, timeout: int) -> Response:
            assert timeout == 30
            self.requested_urls.append(url)
            return Response()

    session = Session()

    prs, error = check_consumer_sync_drift.fetch_open_sync_prs(session, "owner/repo")

    assert error is None
    assert session.requested_urls == [
        "https://api.github.com/repos/owner/repo/pulls?state=open&per_page=50&page=1"
    ]
    assert prs == [
        {
            "repo": "owner/repo",
            "number": 7,
            "title": "newer sync",
            "url": "https://github.com/owner/repo/pull/7",
            "branch": "sync/workflows-def456",
            "head_sha": "newer",
            "head_repo": "owner/repo",
            "created_at": "2026-04-26T03:00:00Z",
            "updated_at": "2026-04-26T04:00:00Z",
        },
        {
            "repo": "owner/repo",
            "number": 6,
            "title": "sync",
            "url": "https://github.com/owner/repo/pull/6",
            "branch": "sync/workflows-abc123",
            "head_sha": "good",
            "head_repo": "owner/repo",
            "created_at": "2026-04-26T01:00:00Z",
            "updated_at": "2026-04-26T02:00:00Z",
        },
    ]


def test_select_read_token_rejects_rate_limited_candidate() -> None:
    class Response:
        def __init__(self, status_code: int, message: str = "", remaining: str = "42") -> None:
            self.status_code = status_code
            self.headers = {"x-ratelimit-remaining": remaining}
            self._message = message

        def json(self) -> dict[str, str]:
            return {"message": self._message}

    class Session:
        def __init__(self) -> None:
            self.headers: dict[str, str] = {}

        def get(self, url: str) -> Response:
            token = self.headers["Authorization"].removeprefix("Bearer ")
            if token == "rate-limited":
                if "/contents/" in url:
                    return Response(403, "API rate limit exceeded", "0")
                return Response(200)
            if token == "service-token":
                return Response(200)
            return Response(403, "Resource not accessible by token")

    session, diagnostics = check_consumer_sync_drift.select_read_token(
        candidates=[
            {"source": "OWNER_PR_PAT", "token": "rate-limited"},
            {"source": "SERVICE_BOT_PAT", "token": "service-token"},
        ],
        repos=["owner/repo"],
        paths=[".github/workflows/agents.yml"],
        session_factory=Session,
    )

    assert session is not None
    assert diagnostics["selected_source"] == "SERVICE_BOT_PAT"
    assert diagnostics["rejected"] == [
        {
            "source": "OWNER_PR_PAT",
            "reason": (
                "content preflight failed for owner/repo/.github/workflows/agents.yml: rate_limited"
            ),
        }
    ]


def test_select_read_token_rejects_candidate_without_fleet_wide_repo_access() -> None:
    """Do not accept a token that reads the first probe repo but not the full fleet."""

    class Response:
        def __init__(self, status_code: int, message: str = "") -> None:
            self.status_code = status_code
            self.headers = {"x-ratelimit-remaining": "42"}
            self._message = message

        def json(self) -> dict[str, str]:
            return {"message": self._message}

    class Session:
        def __init__(self) -> None:
            self.headers: dict[str, str] = {}

        def get(self, url: str) -> Response:
            token = self.headers["Authorization"].removeprefix("Bearer ")
            if token == "github-only-a":
                if url.endswith("/repos/owner/repo-a"):
                    return Response(200)
                if url.endswith("/repos/owner/repo-b"):
                    return Response(404, "Not Found")
                if "/contents/" in url and "/repos/owner/repo-a/" in url:
                    return Response(200)
                return Response(404, "Not Found")
            if token == "service-fleet":
                if url.endswith("/repos/owner/repo-a") or url.endswith("/repos/owner/repo-b"):
                    return Response(200)
                if "/contents/" in url:
                    return Response(200)
                return Response(404, "Not Found")
            return Response(403, "Resource not accessible by token")

    session, diagnostics = check_consumer_sync_drift.select_read_token(
        candidates=[
            {"source": "GITHUB_TOKEN", "token": "github-only-a"},
            {"source": "SERVICE_BOT_PAT", "token": "service-fleet"},
        ],
        repos=["owner/repo-a", "owner/repo-b"],
        paths=[".github/workflows/agents.yml"],
        session_factory=Session,
    )

    assert session is not None
    assert diagnostics["selected_source"] == "SERVICE_BOT_PAT"
    assert diagnostics["rejected"] == [
        {
            "source": "GITHUB_TOKEN",
            "reason": "repo preflight failed for owner/repo-b: HTTP 404: Not Found",
        }
    ]


def test_select_read_token_reports_no_usable_token() -> None:
    class Response:
        status_code = 403
        headers = {"x-ratelimit-remaining": "42"}

        def json(self) -> dict[str, str]:
            return {"message": "Resource not accessible by token"}

    class Session:
        def __init__(self) -> None:
            self.headers: dict[str, str] = {}

        def get(self, _url: str) -> Response:
            return Response()

    session, diagnostics = check_consumer_sync_drift.select_read_token(
        candidates=[{"source": "GITHUB_TOKEN", "token": "repo-token"}],
        repos=["owner/private"],
        paths=[".github/workflows/agents.yml"],
        session_factory=Session,
    )

    assert session is None
    assert diagnostics["error"] == "no_usable_token"
    assert diagnostics["selected_source"] == ""
    assert diagnostics["rejected"] == [
        {
            "source": "GITHUB_TOKEN",
            "reason": (
                "repo preflight failed for owner/private: "
                "HTTP 403: Resource not accessible by token"
            ),
        }
    ]


def test_probe_targets_samples_each_manifest_section(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    workflow = (
        tmp_path
        / "templates"
        / "consumer-repo"
        / ".github"
        / "workflows"
        / "agents-weekly-metrics.yml"
    )
    script = tmp_path / ".github" / "scripts" / "keepalive_gate.js"
    docs = tmp_path / "templates" / "consumer-repo" / "docs" / "AGENT_ISSUE_FORMAT.md"
    workflow.parent.mkdir(parents=True)
    script.parent.mkdir(parents=True)
    docs.parent.mkdir(parents=True)
    workflow.write_text("workflow\n", encoding="utf-8")
    script.write_text("script\n", encoding="utf-8")
    docs.write_text("docs\n", encoding="utf-8")

    manifest_path = tmp_path / ".github" / "sync-manifest.yml"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        "\n".join(
            [
                "version: 1",
                "workflows:",
                "  - source: .github/workflows/agents-weekly-metrics.yml",
                "    description: Metrics",
                "scripts:",
                "  - source: .github/scripts/keepalive_gate.js",
                "    description: Gate",
                "docs:",
                "  - source: docs/AGENT_ISSUE_FORMAT.md",
                "    description: Format",
                "",
            ]
        ),
        encoding="utf-8",
    )
    compiled = compile_manifest(manifest_path)

    assert check_consumer_sync_drift.probe_targets(
        compiled, ["workflows", "scripts", "docs"], DirectorySourceInventory(tmp_path)
    ) == [
        ".github/workflows/agents-weekly-metrics.yml",
        ".github/scripts/keepalive_gate.js",
        "docs/AGENT_ISSUE_FORMAT.md",
    ]


def test_write_report_json_creates_parent_directory(tmp_path) -> None:
    output = tmp_path / "artifacts" / "consumer-sync-drift-report.json"
    report = check_consumer_sync_drift.build_report(
        repos=["owner/repo"],
        drift=set(),
        missing=set(),
        errors=set(),
        obsolete=set(),
    )

    check_consumer_sync_drift.write_report_json(str(output), report)

    loaded = json.loads(output.read_text(encoding="utf-8"))
    assert loaded["schema"] == "workflows-consumer-sync-drift/v1"
    assert loaded["status"] == "converged"


def test_write_summary_markdown_groups_and_bounds_items(tmp_path) -> None:
    output = tmp_path / "summary.md"
    drift = {f"owner/repo: .github/workflows/{index}.yml" for index in range(55)}
    open_sync_prs = [
        {
            "repo": "owner/repo",
            "number": index,
            "url": f"https://github.com/owner/repo/pull/{index}",
            "branch": f"sync/workflows-{index}",
        }
        for index in range(12)
    ]
    report = check_consumer_sync_drift.build_report(
        repos=["owner/repo"],
        drift=drift,
        missing={"owner/repo: scripts/langchain/formatter.py"},
        errors=set(),
        obsolete=set(),
        open_sync_prs=open_sync_prs,
    )

    check_consumer_sync_drift.write_summary_markdown(str(output), report)

    contents = output.read_text(encoding="utf-8")
    assert "### Counts" in contents
    assert "- drift: 55" in contents
    assert "- unmeasured_create_only: 0" in contents
    assert "- owner/repo: drift=55, missing=1, errors=0, obsolete=0" in contents
    assert "- owner/repo: total=56, drift=55, missing=1, errors=0, obsolete=0" in contents
    assert "- drift: .github/workflows=55" in contents
    assert "gh workflow run maint-68-sync-consumer-repos.yml" in contents
    assert "- owner/repo#0: `sync/workflows-0` https://github.com/owner/repo/pull/0" in contents
    assert "- owner/repo#9: `sync/workflows-9` https://github.com/owner/repo/pull/9" in contents
    assert "- owner/repo#10: `sync/workflows-10`" not in contents
    assert "... 2 more in consumer-sync-drift-report.json" in contents
    assert "... 5 more in consumer-sync-drift-report.json" in contents


def test_join_remote_path_normalizes_manifest_directory_targets() -> None:
    assert (
        check_consumer_sync_drift.join_remote_path(
            ".github/scripts/node_modules/minimatch/",
            "dist/commonjs/index.js",
        )
        == ".github/scripts/node_modules/minimatch/dist/commonjs/index.js"
    )
    assert (
        check_consumer_sync_drift.join_remote_path(
            ".github/actions/setup-api-client/",
            "/action.yml",
        )
        == ".github/actions/setup-api-client/action.yml"
    )


def test_git_blob_hash_matches_git_object_hash() -> None:
    assert (
        check_consumer_sync_drift.git_blob_hash(b"hello\n")
        == "ce013625030ba8dba906f756967f9e9ca394464a"
    )


def test_local_path_for_uses_root_for_script_sources(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    root_script = tmp_path / "scripts" / "langchain" / "issue_optimizer.py"
    template_script = (
        tmp_path / "templates" / "consumer-repo" / "scripts" / "langchain" / "issue_optimizer.py"
    )
    root_script.parent.mkdir(parents=True)
    template_script.parent.mkdir(parents=True)
    root_script.write_text("root source\n", encoding="utf-8")
    template_script.write_text("stale template source\n", encoding="utf-8")

    resolved = check_consumer_sync_drift.local_path_for(
        "scripts/langchain/issue_optimizer.py", "scripts"
    )
    assert resolved is not None
    assert resolved.resolve() == root_script


def test_local_path_for_uses_templates_for_workflow_sources(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    root_workflow = tmp_path / ".github" / "workflows" / "agents-issue-optimizer.yml"
    template_workflow = (
        tmp_path
        / "templates"
        / "consumer-repo"
        / ".github"
        / "workflows"
        / "agents-issue-optimizer.yml"
    )
    root_workflow.parent.mkdir(parents=True)
    template_workflow.parent.mkdir(parents=True)
    root_workflow.write_text("orchestrator source\n", encoding="utf-8")
    template_workflow.write_text("consumer template source\n", encoding="utf-8")

    resolved = check_consumer_sync_drift.local_path_for(
        ".github/workflows/agents-issue-optimizer.yml", "workflows"
    )
    assert resolved is not None
    assert resolved.resolve() == template_workflow


def test_local_path_for_falls_back_to_root_for_template_sections(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    root_doc = tmp_path / "docs" / "AGENT_ISSUE_FORMAT.md"
    root_doc.parent.mkdir(parents=True)
    root_doc.write_text("root-only doc\n", encoding="utf-8")

    resolved = check_consumer_sync_drift.local_path_for("docs/AGENT_ISSUE_FORMAT.md", "docs")
    assert resolved is not None
    assert resolved.resolve() == root_doc


def test_local_path_for_without_section_preserves_legacy_fallback(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    root_doc = tmp_path / "docs" / "contract.md"
    template_doc = tmp_path / "templates" / "consumer-repo" / "docs" / "contract.md"
    root_doc.parent.mkdir(parents=True)
    template_doc.parent.mkdir(parents=True)
    root_doc.write_text("root\n", encoding="utf-8")
    template_doc.write_text("template\n", encoding="utf-8")

    resolved = check_consumer_sync_drift.local_path_for("docs/contract.md")
    assert resolved is not None
    assert resolved.resolve() == template_doc

    template_doc.unlink()
    resolved = check_consumer_sync_drift.local_path_for("docs/contract.md")
    assert resolved is not None
    assert resolved.resolve() == root_doc


def test_record_content_error_skips_after_threshold() -> None:
    errors: set[str] = set()
    counts: dict[str, int] = {}
    skipped: set[str] = set()

    for index in range(4):
        check_consumer_sync_drift.record_content_error(
            errors=errors,
            repo_error_counts=counts,
            skipped_repos=skipped,
            repo="owner/repo",
            target=f".github/workflows/{index}.yml",
            status_code=403,
            threshold=3,
        )

    assert counts == {"owner/repo": 3}
    assert skipped == {"owner/repo"}
    assert "owner/repo: .github/workflows/0.yml (HTTP 403)" in errors
    assert (
        "owner/repo: content comparison skipped after 3 HTTP errors; "
        "last path .github/workflows/2.yml (HTTP 403)"
    ) in errors
    assert not any(".github/workflows/3.yml" in item for item in errors)


def test_repo_access_error_reports_single_preflight_failure() -> None:
    class Response:
        status_code = 403

    class Session:
        requested_urls: list[str] = []

        def get(self, url: str) -> Response:
            self.requested_urls.append(url)
            return Response()

    session = Session()

    error = check_consumer_sync_drift.repo_access_error(session, "owner/private-repo")

    assert error == "owner/private-repo: repository access preflight failed (HTTP 403)"
    assert session.requested_urls == ["https://api.github.com/repos/owner/private-repo"]


def test_repo_access_error_allows_readable_repo() -> None:
    class Response:
        status_code = 200

    class Session:
        def get(self, url: str) -> Response:
            return Response()

    assert check_consumer_sync_drift.repo_access_error(Session(), "owner/repo") is None


def test_fetch_remote_tree_uses_default_branch_tree() -> None:
    class Response:
        def __init__(self, status_code: int, payload: dict[str, object]) -> None:
            self.status_code = status_code
            self._payload = payload

        def json(self) -> dict[str, object]:
            return self._payload

    class Session:
        requested_urls: list[str] = []

        def get(self, url: str) -> Response:
            self.requested_urls.append(url)
            if url.endswith("/repos/owner/repo"):
                return Response(200, {"default_branch": "trunk"})
            if url.endswith("/repos/owner/repo/git/trees/trunk?recursive=1"):
                return Response(
                    200,
                    {
                        "tree": [
                            {"path": ".github/workflows/a.yml", "type": "blob", "sha": "abc"},
                            {"path": ".github/workflows", "type": "tree", "sha": "def"},
                        ],
                        "truncated": False,
                    },
                )
            return Response(404, {})

    session = Session()

    tree, error = check_consumer_sync_drift.fetch_remote_tree(session, "owner/repo")

    assert error is None
    assert tree == {
        ".github/workflows/a.yml": {
            "path": ".github/workflows/a.yml",
            "type": "blob",
            "sha": "abc",
        },
        ".github/workflows": {"path": ".github/workflows", "type": "tree", "sha": "def"},
    }
    assert session.requested_urls == [
        "https://api.github.com/repos/owner/repo",
        "https://api.github.com/repos/owner/repo/git/trees/trunk?recursive=1",
    ]


def test_fetch_remote_tree_reports_truncated_tree() -> None:
    class Response:
        status_code = 200

        def json(self) -> dict[str, object]:
            return {"default_branch": "main", "tree": [], "truncated": True}

    class Session:
        def get(self, _url: str) -> Response:
            return Response()

    tree, error = check_consumer_sync_drift.fetch_remote_tree(Session(), "owner/repo")

    assert tree is None
    assert error == "owner/repo: repository tree fetch was truncated"


def test_fetch_remote_tree_reports_rate_limit_reason() -> None:
    class Response:
        status_code = 403
        headers = {"x-ratelimit-remaining": "0"}

        def json(self) -> dict[str, str]:
            return {"message": "API rate limit exceeded"}

    class Session:
        def get(self, _url: str) -> Response:
            return Response()

    tree, error = check_consumer_sync_drift.fetch_remote_tree(Session(), "owner/repo")

    assert tree is None
    assert error == "owner/repo: repository access preflight failed (rate_limited)"


def test_main_writes_actionable_reports_for_early_preflight_failures(tmp_path, monkeypatch) -> None:
    """Every early exit must leave machine-readable evidence for the maintainer."""
    # resolve_repos("") falls back to this variable; a maintainer shell must not change case one.
    monkeypatch.delenv("REGISTERED_CONSUMER_REPOS", raising=False)
    report_path = tmp_path / "report.json"
    args = SimpleNamespace(
        repos="",
        manifest=str(tmp_path / "missing.yml"),
        canaries=str(tmp_path / "canaries.json"),
        report_json=str(report_path),
        summary="",
    )
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)

    assert check_consumer_sync_drift.main() == 1
    assert json.loads(report_path.read_text(encoding="utf-8"))["errors"] == [
        "No repos provided or found in REGISTERED_CONSUMER_REPOS"
    ]

    args.repos = "owner/repo"
    assert check_consumer_sync_drift.main() == 1
    assert json.loads(report_path.read_text(encoding="utf-8"))["errors"] == [
        "sync-manifest.yml not found"
    ]

    manifest = tmp_path / "manifest.yml"
    manifest.write_text("version: 1\n", encoding="utf-8")
    args.manifest = str(manifest)
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": "sha256:" + "a" * 64}, section=lambda _section: ()
    )
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [])
    assert check_consumer_sync_drift.main() == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["errors"] == ["No GitHub token available for cross-repo reads"]
    assert report["token_diagnostics"]["error"] == "no_token_candidates"


def test_main_rejects_invalid_configuration_and_unusable_tokens(tmp_path, monkeypatch) -> None:
    manifest = tmp_path / "manifest.yml"
    manifest.write_text("version: 1\n", encoding="utf-8")
    report_path = tmp_path / "report.json"
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(manifest),
        canaries=str(tmp_path / "canaries.json"),
        report_json=str(report_path),
        summary="",
    )
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": "sha256:" + "a" * 64}, section=lambda _section: ()
    )
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "token"}])

    def invalid_manifest(_path):
        raise check_consumer_sync_drift.ManifestCompileError(["bad manifest"])

    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", invalid_manifest)
    assert check_consumer_sync_drift.main() == 1
    assert json.loads(report_path.read_text(encoding="utf-8"))["errors"] == [
        "Invalid manifest: bad manifest"
    ]

    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: compiled)
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "resolve_candidate_repos",
        lambda *_args: (_ for _ in ()).throw(ValueError("bad canaries")),
    )
    assert check_consumer_sync_drift.main() == 1
    assert json.loads(report_path.read_text(encoding="utf-8"))["errors"] == [
        "Invalid consumer sync canary config: bad canaries"
    ]

    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "select_read_token",
        lambda **_kwargs: (None, {"error": "no_usable_token"}),
    )
    assert check_consumer_sync_drift.main() == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["errors"] == ["No usable GitHub token available for consumer repo contents reads"]
    assert report["token_diagnostics"] == {"error": "no_usable_token"}


def test_main_compares_manifest_files_and_writes_converged_summary(tmp_path, monkeypatch) -> None:
    source = tmp_path / "source.yml"
    source.write_text("name: Example\n", encoding="utf-8")
    summary_path = tmp_path / "summary.md"
    report_path = tmp_path / "report.json"
    entry = _make_entry(source=str(source), target=".github/workflows/example.yml")
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": "sha256:" + "a" * 64},
        section=lambda section: (entry,) if section == "workflows" else (),
        removals=(),
    )
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(tmp_path / "manifest.yml"),
        canaries=str(tmp_path / "canaries.json"),
        report_json=str(report_path),
        summary=str(summary_path),
    )
    Path(args.manifest).write_text("version: 1\n", encoding="utf-8")
    monkeypatch.setattr(check_consumer_sync_drift, "COPY_SYNCED_SECTIONS", ("workflows",))
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "token"}])
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_remote_tree",
        lambda _session, _repo: (
            {
                ".github/workflows/example.yml": {
                    "type": "blob",
                    "sha": check_consumer_sync_drift.git_blob_hash(source.read_bytes()),
                }
            },
            None,
        ),
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))

    assert check_consumer_sync_drift.main() == 0
    assert json.loads(report_path.read_text(encoding="utf-8"))["status"] == "converged"
    assert "No drift detected." in summary_path.read_text(encoding="utf-8")


def test_main_recovers_from_scheduled_repo_access_failure(tmp_path, monkeypatch) -> None:
    # In run 52464161016, the first repo was readable, but Counter_Risk returned 404.
    repos = ["stranske/Travel-Plan-Permission", "stranske/Counter_Risk"]
    source = tmp_path / "source.yml"
    source.write_text("name: Example\n", encoding="utf-8")
    target = ".github/workflows/agents-guard-fork-status.yml"
    entry = _make_entry(source=str(source), target=target)
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": "sha256:" + "a" * 64},
        section=lambda section: (entry,) if section == "workflows" else (),
        removals=(),
    )
    report_path = tmp_path / "report.json"
    summary_path = tmp_path / "summary.md"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "check_consumer_sync_drift.py",
            "--repos",
            ",".join(repos),
            "--summary",
            str(summary_path),
            "--report-json",
            str(report_path),
        ],
    )
    monkeypatch.delenv("CONSUMER_SYNC_DELIVERIES_JSON", raising=False)
    monkeypatch.delenv("CONSUMER_SYNC_UNCOVERED_CLOCK", raising=False)
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "extract_repos", lambda _path: repos)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "token_candidates",
        lambda: [
            {"source": "GITHUB_TOKEN", "token": "job-token"},
            {"source": "SERVICE_BOT_PAT", "token": "fleet-token"},
        ],
    )
    sha = check_consumer_sync_drift.git_blob_hash(source.read_bytes())
    tree = {"tree": [{"path": target, "type": "blob", "sha": sha}]}

    def get(session, url, **_kwargs):
        owner, repo, *suffix = url.removeprefix("https://api.github.com/repos/").split("/", 2)
        endpoint = suffix[0] if suffix else ""
        assert f"{owner}/{repo}" in repos
        if repo == "Counter_Risk" and session.headers["Authorization"] == "Bearer job-token":
            return SimpleNamespace(status_code=404, json=lambda: {"message": "Not Found"})
        if endpoint.startswith("git/trees/"):
            payload = tree
        elif endpoint.startswith("pulls?"):
            payload = []
        else:
            assert endpoint in {"", f"contents/{target}"}
            payload = {"default_branch": "main"}
        return _Response(payload=payload)

    monkeypatch.setattr(check_consumer_sync_drift.requests.Session, "get", get)

    exit_code = check_consumer_sync_drift.main()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert exit_code == 0, report["errors"]
    assert report["status"] == "converged"
    assert report["repos"] == repos
    assert report["token_diagnostics"]["selected_source"] == "SERVICE_BOT_PAT"
    assert "No drift detected." in summary_path.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    (
        "remote_text",
        "tree_error",
        "pr_lookup_pages",
        "page_failure",
        "expected_exit",
        "expected_status",
    ),
    [
        pytest.param(
            "# remote header\nname: Example\n", None, (), None, 0, "converged", id="header-only"
        ),
        pytest.param("name: Changed\n", None, (), None, 1, "drift", id="blocking-drift"),
        pytest.param(
            "name: Changed\n", None, (1,), None, 0, "covered", id="coverage-on-full-final-page"
        ),
        pytest.param(
            "name: Changed\n", None, (1, 2), None, 0, "covered", id="coverage-on-second-page"
        ),
        pytest.param(
            "name: Changed\n",
            None,
            (1, 2, 2),
            _Response(status_code=503),
            0,
            "covered",
            id="coverage-after-second-page-retry",
        ),
        pytest.param(
            "name: Changed\n",
            None,
            (1, 2, 2),
            check_consumer_sync_drift.requests.ReadTimeout(),
            0,
            "covered",
            id="coverage-after-second-page-timeout",
        ),
        pytest.param(
            "name: Changed\n",
            None,
            (1, 2, 2),
            check_consumer_sync_drift.requests.ConnectionError(),
            0,
            "covered",
            id="coverage-after-second-page-connection-error",
        ),
        pytest.param(
            None,
            "owner/repo: repository tree fetch failed",
            (),
            None,
            1,
            "drift",
            id="checker-error",
        ),
    ],
)
def test_main_distinguishes_blocking_drift_from_comparison_errors(
    tmp_path,
    monkeypatch,
    remote_text,
    tree_error,
    pr_lookup_pages,
    page_failure,
    expected_exit,
    expected_status,
) -> None:
    source = tmp_path / "source.yml"
    source.write_text("# local header\nname: Example\n", encoding="utf-8")
    report_path = tmp_path / "report.json"
    github_output = tmp_path / "github-output.txt"
    github_output.touch()
    monkeypatch.setenv("GITHUB_OUTPUT", str(github_output))
    entry = _make_entry(source=str(source), target=".github/workflows/example.yml")
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": _PLAN},
        section=lambda section: (entry,) if section == "workflows" else (),
        removals=(),
    )
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(tmp_path / "manifest.yml"),
        canaries=str(tmp_path / "canaries.json"),
        report_json=str(report_path),
        summary="",
    )
    Path(args.manifest).write_text("version: 1\n", encoding="utf-8")
    monkeypatch.setattr(check_consumer_sync_drift, "COPY_SYNCED_SECTIONS", ("workflows",))
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "token"}])
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    pulls_url = "https://api.github.com/repos/owner/repo/pulls?state=open&per_page=50"
    responses = [_Response(payload=[])]
    if pr_lookup_pages:
        sync_pr = {
            **_sync_pr_item(),
            "number": 1,
            "created_at": datetime.now(UTC).isoformat(),
            "head": {
                "ref": check_consumer_sync_drift.SYNC_DELIVERY_BRANCH,
                "sha": _HEAD_SHA,
                "repo": {"full_name": args.repos},
            },
        }
        ordinary_prs = [{"number": number} for number in range(2, 51)]
        if pr_lookup_pages == (1,):
            responses = [
                _Response(payload=[*ordinary_prs, sync_pr]),
                _Response(status_code=503),
            ]
        else:
            responses = [
                _Response(
                    payload=[*ordinary_prs, {"number": 51}],
                    headers={"Link": f'<{pulls_url}&page=2>; rel="next"'},
                ),
                _Response(payload=[sync_pr], headers={"Link": f'<{pulls_url}&page=1>; rel="prev"'}),
            ]
            if page_failure is not None:
                responses.insert(1, page_failure)
    session = Mock()
    session.get.side_effect = responses
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (session, {})
    )
    remote_tree = {entry.target: {"type": "blob", "sha": "remote-sha"}}
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_remote_tree",
        lambda _session, _repo: (remote_tree if tree_error is None else None, tree_error),
    )
    monkeypatch.setattr(check_consumer_sync_drift, "remote_blob_text", lambda *_args: remote_text)

    assert check_consumer_sync_drift.main() == expected_exit
    report = json.loads(report_path.read_text(encoding="utf-8"))
    expected_drift = [f"{args.repos}: {entry.target}"] if remote_text == "name: Changed\n" else []
    assert report["status"] == expected_status
    assert report["drift"] == expected_drift
    assert report["errors"] == ([tree_error] if tree_error else [])
    assert report["sync_remediation"]["lookup_errors"] == []
    if pr_lookup_pages:
        assert [call.args[0] for call in session.get.call_args_list] == [
            f"{pulls_url}&page={page}" for page in pr_lookup_pages
        ]
    outputs = github_output.read_text(encoding="utf-8").splitlines()
    assert ("comparison_complete=true" in outputs) is (tree_error is None)


def test_drift_cli_and_remote_read_boundaries(tmp_path, monkeypatch) -> None:
    """Exercise fail-closed CLI parsing and remote-content fallback branches."""
    monkeypatch.setattr(
        "sys.argv",
        [
            "check_consumer_sync_drift.py",
            "--repos",
            "owner/a,owner/b",
            "--manifest",
            "manifest.yml",
            "--canaries",
            "canaries.json",
            "--summary",
            "summary.md",
            "--report-json",
            "report.json",
        ],
    )
    args = check_consumer_sync_drift.parse_args()
    assert (args.repos, args.manifest, args.canaries, args.summary, args.report_json) == (
        "owner/a,owner/b",
        "manifest.yml",
        "canaries.json",
        "summary.md",
        "report.json",
    )

    canaries = tmp_path / "canaries.json"
    canaries.write_text('{"canaries": [{"repo": "owner/a"}]}', encoding="utf-8")
    assert check_consumer_sync_drift.resolve_candidate_repos(str(canaries), ["owner/a"]) == {
        "owner/a"
    }
    for contents in ("{}", '{"canaries": []}', '{"canaries": [{"repo": "owner/missing"}]}'):
        canaries.write_text(contents, encoding="utf-8")
        try:
            check_consumer_sync_drift.resolve_candidate_repos(str(canaries), ["owner/a"])
        except ValueError:
            pass
        else:
            raise AssertionError("invalid canary configuration must fail closed")

    class Response:
        def __init__(self, status_code=200, payload=None):
            self.status_code = status_code
            self._payload = payload or {}

        def json(self):
            return self._payload

    class Session:
        def __init__(self, response):
            self.response = response

        def get(self, _url):
            return self.response

    assert (
        check_consumer_sync_drift.remote_blob_text(Session(Response(404)), "owner/a", "sha") is None
    )
    assert (
        check_consumer_sync_drift.remote_blob_text(
            Session(Response(200, {"encoding": "hex"})), "owner/a", "sha"
        )
        is None
    )
    payload = {"encoding": "base64", "content": base64.b64encode(b"name: Example\n").decode()}
    assert (
        check_consumer_sync_drift.remote_blob_text(
            Session(Response(200, payload)), "owner/a", "sha"
        )
        == "name: Example\n"
    )


def test_drift_summary_renders_actionable_nested_report_data(tmp_path: Path) -> None:
    """Do not silently drop malformed optional report sections or open-PR overflow."""
    report_path = tmp_path / "nested" / "summary.md"
    report = {
        "counts": {
            "drift": 12,
            "missing": 0,
            "errors": 0,
            "obsolete": 0,
            "unmeasured_create_only": 0,
        },
        "repos": ["owner/a"],
        "repo_summaries": {
            "owner/a": {"drift": 12, "missing": 0, "errors": 0, "obsolete": 0},
            "bad": [],
        },
        "top_repo_gaps": [
            {"repo": "owner/a", "total": 12, "drift": 12, "missing": 0, "errors": 0, "obsolete": 0},
            "bad",
        ],
        "path_prefix_counts": {"drift": {"scripts": 12}, "bad": []},
        "follow_up": {"all_repos_command": "all", "targeted_repos_command": "targeted"},
        "sync_remediation": {
            "open_prs": [
                {
                    "repo": "owner/a",
                    "number": number,
                    "branch": "sync/workflows-delivery",
                    "url": "u",
                }
                for number in range(11)
            ]
        },
        "drift": [
            f"owner/a: scripts/{number}.py"
            for number in range(check_consumer_sync_drift.SUMMARY_ITEM_LIMIT + 2)
        ],
        "missing": [],
        "errors": [],
        "obsolete": [],
        "skipped": [],
        "unmeasured_create_only": [],
    }
    check_consumer_sync_drift.write_summary_markdown(str(report_path), report)
    rendered = report_path.read_text(encoding="utf-8")
    assert "### Repo summary" in rendered
    assert (
        "- owner/a: drift=12, missing=0, errors=0, obsolete=0, unmeasured_create_only=0" in rendered
    )
    assert "### Highest-impact repos" in rendered
    assert "- owner/a: total=12, drift=12, missing=0, errors=0, obsolete=0" in rendered
    assert "### Path prefixes" in rendered
    assert "- drift: scripts=12" in rendered
    assert "### Follow-up commands" in rendered
    assert "### Open sync PRs" in rendered
    assert "bad" not in rendered
    assert "... 1 more in consumer-sync-drift-report.json" in rendered
    assert "... 2 more in consumer-sync-drift-report.json" in rendered
    check_consumer_sync_drift.write_report_json("", report)


def test_drift_network_helpers_fail_closed_without_readable_probe_targets() -> None:
    """A missing credential or malformed API response must not claim a clean drift check."""
    session, diagnostics = check_consumer_sync_drift.select_read_token(
        candidates=[], repos=["owner/a"], paths=[]
    )
    assert session is None
    assert diagnostics["error"] == "no_token_candidates"
    session, diagnostics = check_consumer_sync_drift.select_read_token(
        candidates=[{"source": "TOKEN", "token": "secret"}], repos=[], paths=[]
    )
    assert session is None
    assert diagnostics["error"] == "no_repos_to_probe"

    class Response:
        status_code = 500
        headers = {}

        def json(self):
            raise ValueError("not-json")

    assert check_consumer_sync_drift.response_message(Response()) == ""
    assert check_consumer_sync_drift.response_failure_reason(Response()) == "HTTP 500"
    assert check_consumer_sync_drift.parse_github_timestamp(None) is None
    assert check_consumer_sync_drift.parse_github_timestamp("not-a-timestamp") is None


def test_probe_targets_skips_missing_and_create_only_entries_then_uses_directory_child(
    tmp_path,
) -> None:
    """The token preflight must choose a real, remotely managed path per section."""
    directory = tmp_path / "scripts"
    directory.mkdir()
    (directory / "nested.py").write_text("print('ok')\n", encoding="utf-8")
    missing = _make_entry(source=str(tmp_path / "missing.yml"), target="missing.yml")
    create_only = _make_entry(
        source=str(directory), target="create-only", sync_mode="create_only", is_directory=True
    )
    managed_directory = _make_entry(
        source=str(directory), target=".github/scripts", is_directory=True
    )
    compiled = SimpleNamespace(
        section=lambda section: (
            (missing, create_only, managed_directory) if section == "scripts" else ()
        )
    )

    assert check_consumer_sync_drift.probe_targets(
        compiled, ["scripts"], DirectorySourceInventory(tmp_path)
    ) == [".github/scripts/nested.py"]


def test_fetch_remote_tree_ignores_malformed_items_but_keeps_valid_entries() -> None:
    """A malformed tree record cannot prevent valid remote paths from being compared."""

    class Response:
        status_code = 200

        def __init__(self, payload):
            self.payload = payload

        def json(self):
            return self.payload

    class Session:
        def __init__(self):
            self.responses = iter(
                [
                    Response({"default_branch": "main"}),
                    Response({"tree": ["bad", {"path": 3}, {"path": "good.yml", "sha": "abc"}]}),
                ]
            )

        def get(self, _url):
            return next(self.responses)

    tree, error = check_consumer_sync_drift.fetch_remote_tree(Session(), "owner/repo")

    assert error is None
    assert tree == {"good.yml": {"path": "good.yml", "sha": "abc"}}


def test_comparable_lines_all_header_comments_yield_empty() -> None:
    assert check_consumer_sync_drift.comparable_lines("# only\n\n# comments\n") == []


def test_remote_blob_text_returns_none_on_decode_errors() -> None:
    class BoomSession:
        def get(self, _url):
            raise check_consumer_sync_drift.requests.RequestException("network")

    assert check_consumer_sync_drift.remote_blob_text(BoomSession(), "owner/repo", "sha") is None

    class BadDecode:
        status_code = 200

        def json(self):
            return {"encoding": "base64", "content": base64.b64encode(b"\xff\xfe").decode()}

    class Session:
        def get(self, _url):
            return BadDecode()

    assert check_consumer_sync_drift.remote_blob_text(Session(), "owner/repo", "sha") is None


def test_gate_trigger_skips_include_repos_exclusions(tmp_path: Path) -> None:
    source = tmp_path / "gate.yml"
    source.write_text(
        "on:\n  pull_request:\n    types: [opened, synchronize]\n",
        encoding="utf-8",
    )
    entry = _make_entry(
        source=str(source),
        target=".github/workflows/pr-00-gate.yml",
        include_repos=["owner/keep"],
    )
    lines = check_consumer_sync_drift.gate_trigger_lines(
        ["owner/keep", "owner/skip"],
        entry,
        {
            "owner/keep": {
                ".github/workflows/pr-00-gate.yml": {
                    "type": "blob",
                    "sha": check_consumer_sync_drift.git_blob_hash(source.read_bytes()),
                }
            }
        },
        lambda *_args: source.read_text(encoding="utf-8"),
    )
    assert lines == ["gate triggers: all match"]


def test_probe_targets_stops_at_token_probe_path_limit(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(check_consumer_sync_drift, "TOKEN_PROBE_PATH_LIMIT", 1)
    files = []
    for index in range(2):
        path = tmp_path / f"file-{index}.yml"
        path.write_text(f"name: {index}\n", encoding="utf-8")
        files.append(path)
    entries = [
        _make_entry(source=str(path), target=f".github/workflows/{path.name}") for path in files
    ]
    compiled = SimpleNamespace(
        section=lambda section: (entries[0],) if section == "a" else (entries[1],)
    )
    assert check_consumer_sync_drift.probe_targets(
        compiled, ["a", "b"], DirectorySourceInventory(tmp_path)
    ) == [".github/workflows/file-0.yml"]


def test_select_read_token_accepts_empty_probe_path() -> None:
    class Response:
        status_code = 200

    class Session:
        def __init__(self):
            self.headers = {}

        def get(self, _url):
            return Response()

    session, diagnostics = check_consumer_sync_drift.select_read_token(
        candidates=[{"source": "TOKEN", "token": "secret"}],
        repos=["owner/repo"],
        paths=[],
        session_factory=Session,
    )
    assert session is not None
    assert diagnostics["selected_source"] == "TOKEN"


def test_path_prefix_handles_unknown_and_nested_roots() -> None:
    assert check_consumer_sync_drift.path_prefix("   ") == "unknown"
    assert check_consumer_sync_drift.path_prefix(".github/workflows/a.yml") == ".github/workflows"
    assert check_consumer_sync_drift.path_prefix("scripts/helpers/a.py") == "scripts/helpers"
    assert check_consumer_sync_drift.path_prefix("README.md") == "README.md"


@pytest.mark.parametrize("successful_first_page", [False, True], ids=["first-page", "second-page"])
@pytest.mark.parametrize(
    "failure, attempts, reason",
    [
        pytest.param(
            _Response(status_code=403, headers={"x-ratelimit-remaining": "0"}),
            1,
            "rate_limited",
            id="rate-limit",
        ),
        pytest.param(_Response(status_code=503), 2, "HTTP 503", id="service-unavailable"),
        pytest.param(
            check_consumer_sync_drift.requests.ReadTimeout(),
            2,
            "requests.ReadTimeout",
            id="timeout",
        ),
    ],
)
def test_fetch_open_sync_prs_reports_page_failures(
    successful_first_page: bool, failure: _Response | Exception, attempts: int, reason: str
) -> None:
    responses = [failure] * attempts
    if successful_first_page:
        first_page = [{"head": {"ref": "sync/workflows-delivery"}}] + [{} for _ in range(49)]
        next_page = "https://api.github.com/repos/owner/repo/pulls?state=open&per_page=50&page=2"
        responses.insert(
            0, _Response(payload=first_page, headers={"Link": f'<{next_page}>; rel="next"'})
        )

    session = Mock()
    session.get.side_effect = responses
    prs, error = check_consumer_sync_drift.fetch_open_sync_prs(session, "owner/repo")
    assert prs == []
    assert error == f"owner/repo: sync PR lookup failed ({reason})"
    assert session.get.call_count == attempts + int(successful_first_page)


def test_write_summary_markdown_partial_follow_up_and_zero_repo_totals(tmp_path: Path) -> None:
    report_path = tmp_path / "summary.md"
    report = {
        "counts": {
            "drift": 1,
            "missing": 0,
            "errors": 0,
            "obsolete": 0,
            "unmeasured_create_only": 0,
        },
        "repos": ["owner/a", "owner/b"],
        "repo_summaries": {
            "owner/a": {"drift": 0, "missing": 0, "errors": 0, "obsolete": 0},
            "owner/b": {"drift": 1, "missing": 0, "errors": 0, "obsolete": 0},
        },
        "top_repo_gaps": [],
        "path_prefix_counts": {"drift": {}},
        "follow_up": {"all_repos_command": "all-only", "targeted_repos_command": ""},
        "sync_remediation": {"open_prs": ["bad", {"repo": "owner/b", "number": 1, "branch": "b"}]},
        "drift": ["owner/b: README.md"],
        "missing": [],
        "errors": [],
        "obsolete": [],
        "skipped": [],
        "unmeasured_create_only": [],
    }
    check_consumer_sync_drift.write_summary_markdown(str(report_path), report)
    rendered = report_path.read_text(encoding="utf-8")
    assert "owner/a:" not in rendered.split("### Repo summary", 1)[-1].split("###", 1)[0]
    assert "- All repos: `all-only`" in rendered
    assert "Top repos:" not in rendered
    assert "owner/b#1" in rendered


def test_main_reports_missing_unexpected_binary_and_directory_drift(
    tmp_path: Path, monkeypatch
) -> None:
    source_dir = tmp_path / "managed"
    source_dir.mkdir()
    text_file = source_dir / "keep.txt"
    text_file.write_text("hello\n", encoding="utf-8")
    binary_file = source_dir / "blob.bin"
    binary_file.write_bytes(b"\xff\xfe\x00")
    report_path = tmp_path / "report.json"
    summary_path = tmp_path / "summary.md"
    entry = _make_entry(source=str(source_dir), target=".github/managed", is_directory=True)
    create_only = _make_entry(
        source=str(text_file),
        target=".github/create-only.txt",
        sync_mode="create_only",
        skip_repos=(SkipRepo(repo="owner/repo", reason="custom"),),
    )
    overwrite_create_only = _make_entry(
        source=str(text_file),
        target=".github/overwrite.txt",
        sync_mode="create_only",
        overwrite_repos=("owner/repo",),
    )
    removal = RemovalEntry(".github/obsolete.yml", "Retired", "sha256:test")
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": "sha256:" + "b" * 64},
        section=lambda section: (
            (entry, create_only, overwrite_create_only) if section == "workflows" else ()
        ),
        removals=(removal,),
    )
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(tmp_path / "manifest.yml"),
        canaries=str(tmp_path / "canaries.json"),
        report_json=str(report_path),
        summary=str(summary_path),
    )
    Path(args.manifest).write_text("version: 1\n", encoding="utf-8")
    monkeypatch.setattr(check_consumer_sync_drift, "COPY_SYNCED_SECTIONS", ("workflows",))
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "token"}])
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )

    remote_tree = {
        ".github/managed/keep.txt": {"type": "tree", "sha": ""},
        ".github/managed/blob.bin": {"type": "blob", "sha": "remote-bin"},
        ".github/overwrite.txt": {
            "type": "blob",
            "sha": check_consumer_sync_drift.git_blob_hash(text_file.read_bytes()),
        },
        ".github/obsolete.yml": {"type": "blob", "sha": "abc"},
    }

    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_remote_tree",
        lambda _session, _repo: (remote_tree, None),
    )
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_open_sync_prs",
        lambda *_args: ([], "owner/repo: sync PR lookup failed"),
    )
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "remote_blob_text",
        lambda *_args: None,
    )

    assert check_consumer_sync_drift.main() == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["missing"] == []
    assert any("unexpected remote tree entry" in item for item in report["errors"])
    assert "owner/repo: .github/managed/blob.bin" in report["drift"]
    assert "owner/repo: .github/obsolete.yml" in report["obsolete"]
    assert any("custom" in item for item in report["skipped"])
    assert report["sync_remediation"]["lookup_errors"]


def test_main_marks_missing_remote_file_and_header_insensitive_match(
    tmp_path: Path, monkeypatch
) -> None:
    source = tmp_path / "source.yml"
    source.write_text("# local\nname: Example\n", encoding="utf-8")
    also_present = tmp_path / "other.yml"
    also_present.write_text("name: Other\n", encoding="utf-8")
    missing_source = tmp_path / "missing-local.yml"
    report_path = tmp_path / "report.json"
    present = _make_entry(source=str(source), target=".github/workflows/example.yml")
    missing_remote = _make_entry(source=str(also_present), target=".github/workflows/other.yml")
    absent_local = _make_entry(source=str(missing_source), target=".github/workflows/gone.yml")
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": "sha256:" + "c" * 64},
        section=lambda section: (
            (present, missing_remote, absent_local) if section == "workflows" else ()
        ),
        removals=(),
    )
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(tmp_path / "manifest.yml"),
        canaries=str(tmp_path / "canaries.json"),
        report_json=str(report_path),
        summary="",
    )
    Path(args.manifest).write_text("version: 1\n", encoding="utf-8")
    monkeypatch.setattr(check_consumer_sync_drift, "COPY_SYNCED_SECTIONS", ("workflows",))
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "token"}])
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_remote_tree",
        lambda _session, _repo: (
            {".github/workflows/example.yml": {"type": "blob", "sha": "remote-sha"}},
            None,
        ),
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "remote_blob_text",
        lambda *_args: "# remote\nname: Example\n",
    )

    assert check_consumer_sync_drift.main() == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert any("missing local file" in item for item in report["errors"])
    assert "owner/repo: .github/workflows/example.yml" not in report["drift"]
    assert "owner/repo: .github/workflows/other.yml" in report["missing"]


def test_response_message_ignores_non_string_message_field() -> None:
    class Response:
        def json(self) -> dict[str, object]:
            return {"message": 429}

    assert check_consumer_sync_drift.response_message(Response()) == ""


def test_fetch_remote_tree_reports_tree_http_failure() -> None:
    class Response:
        def __init__(self, status_code: int, payload: dict[str, object] | None = None) -> None:
            self.status_code = status_code
            self.headers = {}
            self._payload = payload or {}

        def json(self) -> dict[str, object]:
            return self._payload

    class Session:
        def __init__(self) -> None:
            self.calls = 0

        def get(self, url: str) -> Response:
            self.calls += 1
            if "git/trees" in url:
                return Response(502, {"message": "bad gateway"})
            return Response(200, {"default_branch": "main"})

    tree, error = check_consumer_sync_drift.fetch_remote_tree(Session(), "owner/repo")

    assert tree is None
    assert error == "owner/repo: repository tree fetch failed (HTTP 502: bad gateway)"


def test_probe_targets_skips_empty_managed_directories(tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    nested_empty = tmp_path / "nested-empty"
    (nested_empty / "subdir").mkdir(parents=True)
    filled = tmp_path / "filled"
    filled.mkdir()
    (filled / "child.yml").write_text("name: child\n", encoding="utf-8")
    compiled = SimpleNamespace(
        section=lambda section: (
            (
                _make_entry(source=str(empty_dir), target=".github/empty", is_directory=True),
                _make_entry(
                    source=str(nested_empty), target=".github/nested-empty", is_directory=True
                ),
                _make_entry(source=str(filled), target=".github/filled", is_directory=True),
            )
            if section == "workflows"
            else ()
        )
    )

    assert check_consumer_sync_drift.probe_targets(
        compiled, ["workflows"], DirectorySourceInventory(tmp_path)
    ) == [".github/filled/child.yml"]


def test_write_summary_markdown_skips_malformed_optional_sections(tmp_path: Path) -> None:
    report_path = tmp_path / "summary.md"
    report = {
        "counts": {
            "drift": 1,
            "missing": 0,
            "errors": 0,
            "obsolete": 0,
            "unmeasured_create_only": 0,
        },
        "repos": ["owner/a"],
        "repo_summaries": {},
        "top_repo_gaps": [],
        "path_prefix_counts": "not-a-dict",
        "follow_up": "not-a-dict",
        "sync_remediation": "not-a-dict",
        "drift": ["owner/a: README.md"],
        "missing": [],
        "errors": [],
        "obsolete": [],
        "skipped": [],
        "unmeasured_create_only": [],
    }
    check_consumer_sync_drift.write_summary_markdown(str(report_path), report)
    rendered = report_path.read_text(encoding="utf-8")
    assert "### Path prefixes" not in rendered
    assert "### Follow-up commands" not in rendered
    assert "### Open sync PRs" not in rendered


def test_write_summary_markdown_renders_targeted_follow_up_only(tmp_path: Path) -> None:
    report_path = tmp_path / "summary.md"
    report = {
        "counts": {
            "drift": 0,
            "missing": 0,
            "errors": 0,
            "obsolete": 0,
            "unmeasured_create_only": 0,
        },
        "repos": ["owner/a"],
        "repo_summaries": {},
        "top_repo_gaps": [],
        "path_prefix_counts": {},
        "follow_up": {"all_repos_command": "  ", "targeted_repos_command": "only-top"},
        "sync_remediation": {"open_prs": []},
        "drift": [],
        "missing": [],
        "errors": [],
        "obsolete": [],
        "skipped": [],
        "unmeasured_create_only": [],
    }
    check_consumer_sync_drift.write_summary_markdown(str(report_path), report)
    rendered = report_path.read_text(encoding="utf-8")
    assert "### Follow-up commands" in rendered
    assert "All repos:" not in rendered
    assert "- Top repos: `only-top`" in rendered

    blank_follow_up = {
        **report,
        "follow_up": {"all_repos_command": "", "targeted_repos_command": "   "},
    }
    blank_path = tmp_path / "blank.md"
    check_consumer_sync_drift.write_summary_markdown(str(blank_path), blank_follow_up)
    assert "### Follow-up commands" not in blank_path.read_text(encoding="utf-8")


def test_build_remediation_states_ignores_prs_for_unknown_repos() -> None:
    states = check_consumer_sync_drift.build_remediation_states(
        repos=["owner/tracked"],
        drift={"owner/tracked: README.md"},
        missing=set(),
        errors=set(),
        obsolete=set(),
        open_sync_prs=[
            {
                "repo": "owner/other",
                "number": 9,
                "branch": "sync/workflows-delivery",
                "head_repo": "owner/other",
                "updated_at": "2026-04-26T01:00:00Z",
            }
        ],
        sync_pr_lookup_errors=[],
        expected_branch="sync/workflows-delivery",
        current_plan_id="sha256:" + "a" * 64,
        now=datetime(2026, 4, 26, 2, 0, tzinfo=UTC),
    )

    assert set(states) == {"owner/tracked"}
    assert states["owner/tracked"]["state"] == "untracked_drift"
    assert "pr" not in states["owner/tracked"]


def test_main_directory_compare_skips_subdir_entries_and_absent_removals(
    tmp_path: Path, monkeypatch
) -> None:
    """Directory rglob yields subdirs (not files); removals absent remotely are ignored."""
    source_dir = tmp_path / "managed"
    nested = source_dir / "nested"
    nested.mkdir(parents=True)
    leaf = nested / "keep.txt"
    leaf.write_text("hello\n", encoding="utf-8")
    report_path = tmp_path / "report.json"
    entry = _make_entry(source=str(source_dir), target=".github/managed", is_directory=True)
    present_removal = RemovalEntry(".github/obsolete.yml", "Retired", "sha256:test")
    absent_removal = RemovalEntry(".github/already-gone.yml", "Retired", "sha256:test")
    retained_path = ".github/retained.yml"
    scoped_removal = RemovalEntry(
        retained_path,
        "Retained by the first owner",
        "sha256:test",
        skip_repos=(SkipRepo(repo="owner/repo", reason="Local coverage"),),
    )
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": "sha256:" + "d" * 64},
        section=lambda section: ((entry,) if section == "workflows" else ()),
        removals=(present_removal, absent_removal, scoped_removal),
    )
    args = SimpleNamespace(
        repos="owner/repo,owner/other",
        manifest=str(tmp_path / "manifest.yml"),
        canaries=str(tmp_path / "canaries.json"),
        report_json=str(report_path),
        summary="",
    )
    Path(args.manifest).write_text("version: 1\n", encoding="utf-8")
    monkeypatch.setattr(check_consumer_sync_drift, "COPY_SYNCED_SECTIONS", ("workflows",))
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "token"}])
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    remote_tree = {
        ".github/managed/nested/keep.txt": {
            "type": "blob",
            "sha": check_consumer_sync_drift.git_blob_hash(leaf.read_bytes()),
        },
        ".github/obsolete.yml": {"type": "blob", "sha": "abc"},
        retained_path: {"type": "blob", "sha": "retained"},
    }
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_remote_tree",
        lambda _session, _repo: (remote_tree, None),
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "remote_blob_text",
        lambda *_args: "hello\n",
    )

    assert check_consumer_sync_drift.main() == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert "owner/repo: .github/obsolete.yml" in report["obsolete"]
    assert "owner/repo: .github/already-gone.yml" not in report["obsolete"]
    assert f"owner/repo: {retained_path}" not in report["obsolete"]
    assert f"owner/other: {retained_path}" in report["obsolete"]
    assert report["counts"]["drift"] == 0


@pytest.mark.parametrize("tracked_file_present", [True, False])
def test_main_compares_only_deliverable_directory_files(
    tmp_path: Path, monkeypatch, tracked_file_present: bool
) -> None:
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init"], check=True, capture_output=True)
    managed = Path("scripts/runner_lib")
    managed.mkdir(parents=True)
    tracked = managed / "core.py"
    tracked.write_text("pass\n", encoding="utf-8")
    subprocess.run(["git", "add", str(tracked)], check=True, capture_output=True)
    cache = managed / "__pycache__"
    cache.mkdir()
    (cache / "core.cpython-314.pyc").write_bytes(b"generated")
    manifest = Path(".github/sync-manifest.yml")
    manifest.parent.mkdir()
    manifest.write_text(
        "version: 1\nscripts:\n"
        "  - source: scripts/runner_lib/\n"
        "    description: Shared runner library\n"
        "    is_directory: true\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "github-output"
    report_path = tmp_path / "report.json"
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(manifest),
        canaries="unused.json",
        report_json=str(report_path),
        summary="",
    )
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [])
    select_read = Mock(return_value=(object(), {}))
    monkeypatch.setattr(check_consumer_sync_drift, "select_read_token", select_read)
    tracked_target = tracked.as_posix()
    remote_tree = {}
    if tracked_file_present:
        remote_tree[tracked_target] = {
            "type": "blob",
            "sha": check_consumer_sync_drift.git_blob_hash(tracked.read_bytes()),
        }
    monkeypatch.setattr(
        check_consumer_sync_drift, "fetch_remote_tree", lambda *_: (remote_tree, None)
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_: ([], None))

    exit_code = check_consumer_sync_drift.main()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["missing"] == ([] if tracked_file_present else [f"owner/repo: {tracked_target}"])
    assert select_read.call_args.kwargs["paths"] == [tracked_target]
    assert report["status"] == ("converged" if tracked_file_present else "drift")
    assert exit_code == (0 if tracked_file_present else 1)
    assert output_path.read_text(encoding="utf-8") == "comparison_complete=true\n"


# --- Delivery anchor: the measuring window is Maint 68's draining window (round-2 A2) ---

_PLAN = "sha256:" + "a" * 64
_OLD_PLAN = "sha256:" + "b" * 64
_ANCHOR_NOW = datetime(2026, 11, 28, 12, tzinfo=UTC)


def _anchor_report(deliveries, repos=("owner/repo",), drift=True):
    return check_consumer_sync_drift.build_report(
        repos=list(repos),
        drift={f"{repo}: README.md" for repo in repos} if drift else set(),
        missing=set(),
        errors=set(),
        obsolete=set(),
        open_sync_prs=[],
        current_plan_id=_PLAN,
        deliveries=deliveries,
        now=_ANCHOR_NOW,
    )


def _iso(hours_before: float) -> str:
    return (_ANCHOR_NOW - timedelta(hours=hours_before)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_main_moved_after_last_delivery_is_pending_not_drift() -> None:
    report = _anchor_report([{"plan_id": _OLD_PLAN, "created_at": _iso(2)}])
    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    assert state["state"] == "pending_delivery"
    assert state["blocking"] is False
    assert report["status"] == "draining"
    assert report["status"] in check_consumer_sync_drift.PASSING_STATUSES
    assert report["sync_remediation"]["blocking_repo_count"] == 0
    assert report["sync_remediation"]["drainable_repo_count"] == 1


@pytest.mark.parametrize(
    ("delivered_hours_ago", "blocking", "status"),
    [(10, False, "draining"), (108, False, "draining"), (108.01, True, "drift")],
)
def test_delivered_plan_without_pr_blocks_only_past_the_lease(
    delivered_hours_ago, blocking, status
) -> None:
    report = _anchor_report(
        [
            {"plan_id": _PLAN, "created_at": _iso(delivered_hours_ago)},
            {"plan_id": _PLAN, "created_at": _iso(1)},  # a later re-delivery must not reset the age
        ]
    )
    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    assert state["state"] == "untracked_drift"
    assert state["uncovered_since"] == _iso(delivered_hours_ago)
    assert state["blocking"] is blocking
    assert report["status"] == status


@pytest.mark.parametrize(
    "deliveries",
    [
        pytest.param(None, id="history-unreadable"),
        pytest.param([], id="history-empty"),
        pytest.param([{"plan_id": _OLD_PLAN, "created_at": _iso(112)}], id="drain-idle-past-lease"),
    ],
)
def test_no_evidence_the_drain_is_running_blocks_at_once(deliveries) -> None:
    report = _anchor_report(deliveries)
    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    assert state["state"] == "untracked_drift"
    assert state["blocking"] is True
    assert report["status"] == "drift"


def test_gate_line_prints_blocking_and_drainable_including_fully_drained() -> None:
    drained = _anchor_report([{"plan_id": _PLAN, "created_at": _iso(1)}], drift=False)
    assert drained["status"] == "converged"
    # The drained state must be reachable and say so, not read as an unmeasured gate.
    assert check_consumer_sync_drift.gate_line(drained) == (
        "Gate: blocking 0 repo(s) (stuck, unknown, blocked, or uncovered past the 108h lease); "
        "drainable 0 (none); status converged"
    )
    mixed = _anchor_report(
        [{"plan_id": _OLD_PLAN, "created_at": _iso(2)}], repos=("owner/a", "owner/b")
    )
    assert "blocking 0 repo(s)" in check_consumer_sync_drift.gate_line(mixed)
    assert "drainable 2 (pending_delivery=2)" in check_consumer_sync_drift.gate_line(mixed)


def test_read_deliveries_keeps_unreadable_distinct_from_empty(tmp_path) -> None:
    assert check_consumer_sync_drift.read_deliveries("") is None
    assert check_consumer_sync_drift.read_deliveries(str(tmp_path / "missing.json")) is None
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert check_consumer_sync_drift.read_deliveries(str(bad)) is None
    empty = tmp_path / "empty.json"
    empty.write_text("[]", encoding="utf-8")
    assert check_consumer_sync_drift.read_deliveries(str(empty)) == []


def test_parse_maint68_promotions_reads_plan_ids_from_successful_promotes_only() -> None:
    plan = "sha256:" + "c" * 64
    payload = {
        "workflow_runs": [
            {
                "id": 1,
                "conclusion": "success",
                "created_at": "2026-11-28T05:16:33Z",
                "display_title": f"Maint 68 promote auto  {plan}",
            },
            {
                "id": 2,
                "conclusion": "success",
                "created_at": "2026-11-28T05:00:41Z",
                "display_title": "Maint 68 canary auto   source=0aae3bb candidates=* dry=false",
            },
            {
                "id": 3,
                "conclusion": "failure",
                "created_at": "2026-11-28T00:59:54Z",
                "display_title": f"Maint 68 promote full repos=o/r {plan}",
            },
        ]
    }
    assert check_consumer_sync_drift.parse_maint68_promotions(payload) == [
        {"plan_id": plan, "created_at": "2026-11-28T05:16:33Z", "run_id": 1}
    ]
    with pytest.raises(ValueError):
        check_consumer_sync_drift.parse_maint68_promotions({"message": "Bad credentials"})


# --- Uncovered clock: review follow-up on #5452 (scoped promotions / history paging) ---


def _clock_report(deliveries, first_seen, repos=("owner/repo",)):
    return check_consumer_sync_drift.build_report(
        repos=list(repos),
        drift={f"{repo}: README.md" for repo in repos},
        missing=set(),
        errors=set(),
        obsolete=set(),
        open_sync_prs=[],
        current_plan_id=_PLAN,
        deliveries=deliveries,
        uncovered_first_seen=first_seen,
        now=_ANCHOR_NOW,
    )


def test_repeated_promotions_cannot_renew_pending_past_the_lease() -> None:
    # A promotion 1 h ago (scoped or not) would make this pending forever; the clock
    # says the repo has been uncovered for 112 h, so it blocks.
    report = _clock_report(
        [{"plan_id": _OLD_PLAN, "created_at": _iso(1)}], {"owner/repo": _iso(112)}
    )
    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    assert state["state"] == "pending_delivery"
    assert state["blocking"] is True
    assert state["uncovered_since"] == _iso(112)
    assert report["status"] == "drift"


def test_history_paging_cannot_reset_the_age_of_a_delivered_plan() -> None:
    # Only a 10 h re-delivery is visible; the clock remembers 112 h.
    report = _clock_report([{"plan_id": _PLAN, "created_at": _iso(10)}], {"owner/repo": _iso(112)})
    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    assert state["blocking"] is True
    assert report["status"] == "drift"


def test_clock_starts_now_and_drops_repos_that_converged() -> None:
    report = _clock_report(
        [{"plan_id": _OLD_PLAN, "created_at": _iso(2)}],
        {"owner/gone": _iso(50)},
        repos=("owner/repo",),
    )
    clock = report["sync_remediation"]["uncovered_first_seen"]
    assert clock == {"owner/repo": _ANCHOR_NOW.strftime("%Y-%m-%dT%H:%M:%SZ")}
    assert report["sync_remediation"]["repo_states"]["owner/repo"]["blocking"] is False
    assert report["status"] == "draining"


def test_uncovered_clock_round_trips_and_missing_is_none(tmp_path) -> None:
    path = tmp_path / "clock" / "first-seen.json"
    assert check_consumer_sync_drift.read_uncovered_clock(str(path)) is None
    report = _clock_report([{"plan_id": _OLD_PLAN, "created_at": _iso(2)}], None)
    check_consumer_sync_drift.write_uncovered_clock(str(path), report)
    assert check_consumer_sync_drift.read_uncovered_clock(str(path)) == (
        report["sync_remediation"]["uncovered_first_seen"]
    )


# --- Follow-up of #6296 (#6301): remaining sync-marker, clock and delivery paths ---

_HEAD_SHA = "d" * 40
_SOURCE_SHA = "e" * 40


def _marker(name: str, payload: object) -> str:
    return f"<!-- {name} {json.dumps(payload)} -->"


def _sync_pr_item(repo: str = "owner/repo", *, body: object = None) -> dict[str, object]:
    branch = check_consumer_sync_drift.SYNC_DELIVERY_BRANCH
    if body is None:
        body = "\n".join(
            [
                "Sync body",
                _marker(
                    "workflows-consumer-sync:v1",
                    {
                        "schema": "workflows-consumer-sync-pr/v1",
                        "source_repository": "stranske/Workflows",
                        "consumer_repo": repo,
                        "sync_branch": branch,
                        "source_commit": _SOURCE_SHA,
                        "source_sha": _SOURCE_SHA,
                        "plan_id": _PLAN,
                    },
                ),
                _marker(
                    "sync-pr-delivery-record:v1",
                    {
                        "schema": "sync-pr-delivery-record/v1",
                        "repository": repo,
                        "plan_id": _PLAN,
                        "source_commit": _SOURCE_SHA,
                        "head_observed_sha": _HEAD_SHA,
                        "head_observed_at": "2026-11-28T05:00:00Z",
                        "delivery_state": "reviewing",
                    },
                ),
            ]
        )
    return {
        "base": {"repo": {"full_name": repo}},
        "labels": [
            {"name": "sync"},
            {"name": "Automated"},
            {"name": "workflow:source-sync"},
        ],
        "body": body,
    }


def _observe(item: dict[str, object], repo: str = "owner/repo") -> str | None:
    return check_consumer_sync_drift.observed_sync_plan_id(
        item,
        repo=repo,
        branch=check_consumer_sync_drift.SYNC_DELIVERY_BRANCH,
        head_sha=_HEAD_SHA,
        head_repo=repo,
    )


def test_read_sync_marker_reads_exactly_one_canonical_json_object() -> None:
    read = check_consumer_sync_drift.read_sync_marker
    good = _marker("m:v1", {"plan_id": _PLAN})

    assert read(f"intro\n{good}\noutro", "m:v1") == {"plan_id": _PLAN}
    # Absent, duplicated, or unterminated markers are not trusted.
    assert read("no marker here", "m:v1") == {}
    assert read(f"{good}\n{good}", "m:v1") == {}
    assert read('<!-- m:v1 {"plan_id": "x"}', "m:v1") == {}
    # Trailing non-delimiter characters of length 4 would slice to valid JSON without endswith().
    assert read('<!-- m:v1 {"plan_id": "x"} ...', "m:v1") == {}
    # Malformed JSON and non-object JSON are both rejected rather than raising.
    assert read("<!-- m:v1 {not json} -->", "m:v1") == {}
    assert read('<!-- m:v1 ["plan"] -->', "m:v1") == {}


def test_observed_sync_plan_id_binds_valid_producer_metadata() -> None:
    assert _observe(_sync_pr_item()) == _PLAN


class _StringifiesToValidBody:
    """A non-string body whose str() would carry valid markers if it were coerced."""

    def __init__(self, text: str) -> None:
        self._text = text

    def __str__(self) -> str:
        return self._text


def test_observed_sync_plan_id_rejects_non_string_body() -> None:
    item = _sync_pr_item()
    valid = item["body"]
    assert isinstance(valid, str)
    item["body"] = _StringifiesToValidBody(valid)

    # Only a real string body is trusted; coercing other values must not bind a plan.
    assert _observe(item) is None


def test_observed_sync_plan_id_rejects_malformed_metadata_marker() -> None:
    valid = _sync_pr_item()["body"]
    assert isinstance(valid, str)
    broken = valid.replace(valid.splitlines()[1], "<!-- workflows-consumer-sync:v1 {broken -->")

    assert _observe(_sync_pr_item(body=broken)) is None


def test_observed_sync_plan_id_rejects_foreign_head_and_missing_labels() -> None:
    assert (
        check_consumer_sync_drift.observed_sync_plan_id(
            _sync_pr_item(),
            repo="owner/repo",
            branch=check_consumer_sync_drift.SYNC_DELIVERY_BRANCH,
            head_sha=_HEAD_SHA,
            head_repo="fork/repo",
        )
        is None
    )
    unlabeled = _sync_pr_item()
    unlabeled["labels"] = [{"name": "sync"}, {"name": "automated"}]
    assert _observe(unlabeled) is None


def test_update_uncovered_clock_clamps_future_first_seen_to_now() -> None:
    future = (_ANCHOR_NOW + timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    states = {
        "owner/repo": {"state": "pending_delivery", "blocking": False, "reason": "pending"},
        "owner/done": {"state": "converged"},
    }

    first_seen = check_consumer_sync_drift.apply_uncovered_clock(
        states, {"owner/repo": future}, _ANCHOR_NOW
    )

    now_stamp = _ANCHOR_NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
    # A clock from the future cannot postpone the lease; it restarts at now.
    assert first_seen == {"owner/repo": now_stamp}
    assert states["owner/repo"]["uncovered_since"] == now_stamp
    assert states["owner/repo"]["blocking"] is False
    assert "uncovered_since" not in states["owner/done"]


def test_update_uncovered_clock_older_anchor_trips_the_lease() -> None:
    states = {
        "owner/repo": {
            "state": "untracked_drift",
            "blocking": False,
            "reason": "drift",
            "uncovered_since": _iso(200),
        }
    }

    first_seen = check_consumer_sync_drift.apply_uncovered_clock(
        states, {"owner/repo": _iso(3)}, _ANCHOR_NOW
    )

    assert first_seen == {"owner/repo": _iso(3)}
    assert states["owner/repo"]["uncovered_since"] == _iso(200)
    assert states["owner/repo"]["blocking"] is True
    assert states["owner/repo"]["reason"] == (
        f"drift; uncovered since {_iso(200)}, past the coverage lease"
    )


def test_read_uncovered_clock_rejects_non_object_and_empty_path(tmp_path) -> None:
    assert check_consumer_sync_drift.read_uncovered_clock("") is None
    path = tmp_path / "clock.json"
    path.write_text('["owner/repo"]', encoding="utf-8")
    assert check_consumer_sync_drift.read_uncovered_clock(str(path)) is None
    path.write_text('{"owner/repo": 5}', encoding="utf-8")
    assert check_consumer_sync_drift.read_uncovered_clock(str(path)) == {"owner/repo": "5"}


def test_write_uncovered_clock_ignores_empty_path_and_malformed_remediation(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    check_consumer_sync_drift.write_uncovered_clock("", {"sync_remediation": {}})
    assert list(tmp_path.iterdir()) == []

    target = tmp_path / "nested" / "clock.json"
    check_consumer_sync_drift.write_uncovered_clock(str(target), {"sync_remediation": "bad"})
    assert target.read_text(encoding="utf-8") == "{}\n"

    check_consumer_sync_drift.write_uncovered_clock(
        str(target),
        {"sync_remediation": {"uncovered_first_seen": {"b/r": _iso(1), "a/r": _iso(2)}}},
    )
    assert json.loads(target.read_text(encoding="utf-8")) == {"a/r": _iso(2), "b/r": _iso(1)}


def test_delivery_anchor_skips_non_dict_and_undated_records() -> None:
    anchor = check_consumer_sync_drift.delivery_anchor(
        [
            "garbage",
            {"plan_id": _PLAN, "created_at": "not-a-timestamp"},
            {"plan_id": _PLAN, "created_at": _iso(5)},
            {"plan_id": _OLD_PLAN, "created_at": _iso(1)},
        ],
        _PLAN,
    )

    assert anchor["readable"] is True
    assert anchor["current_plan_first_delivered_at"] == _ANCHOR_NOW - timedelta(hours=5)
    assert anchor["last_delivered_at"] == _ANCHOR_NOW - timedelta(hours=1)


class _FakeSession:
    def __init__(self, response=None, error: Exception | None = None) -> None:
        self.headers: dict[str, str] = {}
        self.calls: list[tuple[str, dict]] = []
        self._response = response
        self._error = error

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self._error is not None:
            raise self._error
        return self._response


def test_write_maint68_deliveries_writes_parsed_history(tmp_path, monkeypatch, capsys) -> None:
    plan = "sha256:" + "c" * 64
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "workflow_runs": [
            {
                "id": 9,
                "conclusion": "success",
                "created_at": "2026-11-28T05:16:33Z",
                "display_title": f"Maint 68 promote auto {plan}",
            }
        ]
    }
    session = _FakeSession(response)
    monkeypatch.setattr(check_consumer_sync_drift.requests, "Session", lambda: session)
    target = tmp_path / "out" / "deliveries.json"

    assert check_consumer_sync_drift.write_maint68_deliveries(str(target), "owner/wf", "tok") == 0

    assert json.loads(target.read_text(encoding="utf-8")) == [
        {"plan_id": plan, "created_at": "2026-11-28T05:16:33Z", "run_id": 9}
    ]
    assert session.headers["Authorization"] == "Bearer tok"
    assert session.headers["Accept"] == "application/vnd.github+json"
    url, kwargs = session.calls[0]
    assert url == (
        "https://api.github.com/repos/owner/wf/actions/workflows/"
        "maint-68-sync-consumer-repos.yml/runs?status=success&per_page=100"
    )
    assert kwargs == {"timeout": 30}
    assert capsys.readouterr().out == "Read 1 successful Maint 68 promote run(s).\n"


@pytest.mark.parametrize(
    ("failure", "expected_error"),
    [
        ("transport", "ConnectionError"),
        ("http", "HTTPError"),
        ("payload", "ValueError"),
    ],
    ids=["transport", "http", "payload"],
)
def test_write_maint68_deliveries_leaves_no_file_on_failure(
    tmp_path, monkeypatch, capsys, failure, expected_error
) -> None:
    response = Mock()
    response.raise_for_status.return_value = None
    # Keep the HTTP-error case's JSON body valid so omitting raise_for_status() would
    # wrongly write a file instead of being masked by a downstream ValueError.
    response.json.return_value = (
        {"workflow_runs": []} if failure == "http" else {"message": "Bad credentials"}
    )
    error = None
    if failure == "transport":
        error = check_consumer_sync_drift.requests.ConnectionError("down")
    elif failure == "http":
        response.raise_for_status.side_effect = check_consumer_sync_drift.requests.HTTPError("403")
    session = _FakeSession(response, error)
    monkeypatch.setattr(check_consumer_sync_drift.requests, "Session", lambda: session)
    target = tmp_path / "deliveries.json"

    assert check_consumer_sync_drift.write_maint68_deliveries(str(target), "owner/wf", "") == 0

    assert not target.exists()
    # Without a token no Authorization header is sent.
    assert "Authorization" not in session.headers
    out = capsys.readouterr().out
    assert out == (
        f"::warning::Could not read the Maint 68 delivery history ({expected_error}); "
        "uncovered drift is blocking at once.\n"
    )


def test_read_deliveries_rejects_non_list_and_drops_non_dict_items(tmp_path, capsys) -> None:
    path = tmp_path / "deliveries.json"
    path.write_text('{"plan_id": "x"}', encoding="utf-8")

    assert check_consumer_sync_drift.read_deliveries(str(path)) is None
    assert "delivery history is not a list" in capsys.readouterr().out

    path.write_text('[{"plan_id": "x"}, 3, "y"]', encoding="utf-8")
    assert check_consumer_sync_drift.read_deliveries(str(path)) == [{"plan_id": "x"}]


@pytest.mark.parametrize(
    ("env", "expected_token"),
    [
        ({"GITHUB_TOKEN": "gh-1", "GH_TOKEN": "gh-2"}, "gh-1"),
        ({"GH_TOKEN": "gh-2"}, "gh-2"),
        ({}, ""),
    ],
)
def test_main_write_deliveries_mode_only_fetches_history(
    tmp_path, monkeypatch, env, expected_token
) -> None:
    for name in ("GITHUB_TOKEN", "GH_TOKEN", "GITHUB_REPOSITORY"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    target = str(tmp_path / "deliveries.json")
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "parse_args",
        lambda: SimpleNamespace(write_deliveries=target),
    )
    calls = []

    def fake_write(path, repository, token):
        calls.append((path, repository, token))
        return 0

    def no_repo_resolution(*args, **kwargs):
        raise AssertionError("write-deliveries mode must not scan consumer repos")

    monkeypatch.setattr(check_consumer_sync_drift, "write_maint68_deliveries", fake_write)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_repos", no_repo_resolution)

    assert check_consumer_sync_drift.main() == 0
    assert calls == [(target, "stranske/Workflows", expected_token)]


def test_direct_script_run_falls_back_to_scripts_root_imports(monkeypatch) -> None:
    """Running the file directly (no ``scripts`` package) uses the sys.path fallback."""
    import runpy

    script = Path(check_consumer_sync_drift.__file__)
    monkeypatch.setattr(sys, "path", list(sys.path))
    before = set(sys.modules)
    # Make the package-qualified import fail the way it does under direct execution.
    monkeypatch.setitem(sys.modules, "scripts.list_registered_consumer_repos", None)
    try:
        namespace = runpy.run_path(str(script), run_name="direct_run_probe")
    finally:
        for name in set(sys.modules) - before:
            if name in {"list_registered_consumer_repos", "sync_manifest_compiler"}:
                sys.modules.pop(name, None)

    assert sys.path[0] == str(script.resolve().parents[1])
    assert namespace["extract_repos"].__module__ == "list_registered_consumer_repos"
    assert namespace["compile_manifest"].__module__ == "sync_manifest_compiler"


# --- Oldest undelivered source change: issue #6036 ---


def _anchor_report_with_change(
    deliveries,
    oldest_undelivered_change_at: datetime | None = None,
    oldest_undelivered_change_file: str | None = None,
    repos=("owner/repo",),
    drift=True,
):
    """Helper to create a report with oldest undelivered change info for issue #6036."""
    return check_consumer_sync_drift.build_report(
        repos=list(repos),
        drift={f"{repo}: README.md" for repo in repos} if drift else set(),
        missing=set(),
        errors=set(),
        obsolete=set(),
        open_sync_prs=[],
        current_plan_id=_PLAN,
        deliveries=deliveries,
        now=_ANCHOR_NOW,
        oldest_undelivered_change_at=oldest_undelivered_change_at,
        oldest_undelivered_change_file=oldest_undelivered_change_file,
    )


def test_recent_change_after_quiet_period_is_pending() -> None:
    """Issue #6036: A change 20 minutes ago after a 145h quiet period is pending, not blocking."""
    production_lease = check_consumer_sync_drift.SYNC_COVERAGE_MAX_AGE
    assert production_lease == timedelta(hours=108)
    change_time = _ANCHOR_NOW - timedelta(minutes=20)
    change_iso = change_time.strftime("%Y-%m-%dT%H:%M:%SZ")

    # Last delivery 145 hours ago (> 108h lease) and change 20 minutes ago:
    # measuring from last delivery would block, while measuring from the source
    # change stays pending_delivery and does not block.
    report = _anchor_report_with_change(
        [{"plan_id": _OLD_PLAN, "created_at": _iso(145)}],
        oldest_undelivered_change_at=change_time,
        oldest_undelivered_change_file="tools/requirements-llm.txt",
    )
    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    assert state["state"] == "pending_delivery"
    assert state["blocking"] is False
    assert state["uncovered_since"] == change_iso
    assert "tools/requirements-llm.txt" in state["reason"]
    assert change_iso in state["reason"]
    assert report["status"] == "draining"


def test_change_112_hours_old_blocks_and_40_hours_old_is_pending() -> None:
    """Issue #6036: Under the 108h lease, 112h with no delivery blocks while 40h does not."""
    production_lease = check_consumer_sync_drift.SYNC_COVERAGE_MAX_AGE
    assert production_lease == timedelta(hours=108)

    # 112h (> 108h) with no delivery still blocks.
    past_lease_time = _ANCHOR_NOW - timedelta(hours=112)
    past_lease_iso = past_lease_time.strftime("%Y-%m-%dT%H:%M:%SZ")
    report = _anchor_report_with_change(
        [],  # No deliveries
        oldest_undelivered_change_at=past_lease_time,
        oldest_undelivered_change_file="config/model_registry.json",
    )
    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    assert state["state"] == "untracked_drift"
    assert state["blocking"] is True
    assert state["uncovered_since"] == past_lease_iso
    assert "config/model_registry.json" in state["reason"]
    assert past_lease_iso in state["reason"]
    assert report["status"] == "drift"

    # 40h (<= 108h) with no delivery stays pending_delivery and does not block.
    within_cadence_time = _ANCHOR_NOW - timedelta(hours=40)
    within_cadence_iso = within_cadence_time.strftime("%Y-%m-%dT%H:%M:%SZ")
    within_report = _anchor_report_with_change(
        [],  # No deliveries
        oldest_undelivered_change_at=within_cadence_time,
        oldest_undelivered_change_file="config/model_registry.json",
    )
    within_state = within_report["sync_remediation"]["repo_states"]["owner/repo"]
    assert within_state["state"] == "pending_delivery"
    assert within_state["blocking"] is False
    assert within_state["uncovered_since"] == within_cadence_iso
    assert "config/model_registry.json" in within_state["reason"]
    assert within_cadence_iso in within_state["reason"]
    assert within_report["status"] == "draining"


def test_without_source_change_time_lease_still_follows_last_delivery() -> None:
    """Pre-#6036 path: with no source-change timestamp, a 145h-old last delivery blocks."""
    last_delivery = _ANCHOR_NOW - timedelta(hours=145)
    state = check_consumer_sync_drift.uncovered_state(
        {
            "readable": True,
            "current_plan_first_delivered_at": None,
            "last_delivered_at": last_delivery,
        },
        _ANCHOR_NOW,
    )
    assert state["state"] == "untracked_drift"
    assert state["blocking"] is True
    assert state["uncovered_since"] == last_delivery.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_change_112_hours_old_blocks_even_if_another_plan_delivered_recently() -> None:
    """Non-goal guard: a change older than the production 108h lease is never marked pending."""
    change_time = _ANCHOR_NOW - timedelta(hours=112)
    expected_iso = change_time.strftime("%Y-%m-%dT%H:%M:%SZ")
    report = _anchor_report_with_change(
        [{"plan_id": _OLD_PLAN, "created_at": _iso(2)}],
        oldest_undelivered_change_at=change_time,
        oldest_undelivered_change_file="config/model_registry.json",
    )
    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    assert state["state"] == "untracked_drift"
    assert state["blocking"] is True
    assert state["uncovered_since"] == expected_iso
    assert "config/model_registry.json" in state["reason"]
    assert expected_iso in state["reason"]
    assert report["status"] == "drift"


def test_uncovered_state_direct_args_and_delivered_plan_precedence() -> None:
    """uncovered_state accepts change timing directly and keeps delivered-plan semantics."""
    change_time = _ANCHOR_NOW - timedelta(minutes=20)
    pending = check_consumer_sync_drift.uncovered_state(
        {
            "readable": True,
            "current_plan_first_delivered_at": None,
            "last_delivered_at": _ANCHOR_NOW - timedelta(hours=145),
        },
        _ANCHOR_NOW,
        oldest_undelivered_change_at=change_time,
        oldest_undelivered_change_file="tools/requirements-llm.txt",
    )
    assert pending["state"] == "pending_delivery"
    assert pending["blocking"] is False
    assert pending["uncovered_since"] == change_time.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert "tools/requirements-llm.txt" in str(pending["reason"])

    # Once Maint 68 HAS delivered the current plan, missing PRs remain untracked_drift.
    first_delivered = _ANCHOR_NOW - timedelta(hours=10)
    delivered = check_consumer_sync_drift.uncovered_state(
        {
            "readable": True,
            "current_plan_first_delivered_at": first_delivered,
            "last_delivered_at": first_delivered,
        },
        _ANCHOR_NOW,
        oldest_undelivered_change_at=_ANCHOR_NOW - timedelta(hours=12),
        oldest_undelivered_change_file="tools/requirements-llm.txt",
    )
    assert delivered["state"] == "untracked_drift"
    assert delivered["blocking"] is False
    assert delivered["uncovered_since"] == first_delivered.strftime("%Y-%m-%dT%H:%M:%SZ")


def _git_commit(repo_dir: Path, message: str, commit_date: str) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test Bot",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test Bot",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "GIT_AUTHOR_DATE": commit_date,
        "GIT_COMMITTER_DATE": commit_date,
    }
    subprocess.run(["git", "-C", str(repo_dir), "add", "-A"], check=True, env=env)
    subprocess.run(
        ["git", "-C", str(repo_dir), "commit", "-m", message],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )


def test_main_wires_oldest_undelivered_source_change_into_report(
    tmp_path: Path, monkeypatch
) -> None:
    """Integration test: main() resolves git commit time for only the undelivered file."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    old_converged_time = now - timedelta(days=90)
    recent_change_utc = now - timedelta(minutes=20)
    # Use a non-UTC offset to verify timezone conversion (not .replace(tzinfo=UTC)).
    recent_change_minus_6 = (recent_change_utc - timedelta(hours=6)).strftime(
        "%Y-%m-%dT%H:%M:%S-06:00"
    )
    # Use a last delivery strictly past the current lease so main() == 0 proves the
    # source-change timestamp (not last delivery) kept the repo in pending_delivery.
    last_delivery_iso = (
        now - (check_consumer_sync_drift.SYNC_COVERAGE_MAX_AGE + timedelta(hours=37))
    ).strftime("%Y-%m-%dT%H:%M:%SZ")

    old_file = repo_dir / "AGENTS.md"
    old_file.write_text("stable instructions\n", encoding="utf-8")
    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("version: 1\n", encoding="utf-8")
    _git_commit(repo_dir, "initial stable file", old_converged_time.strftime("%Y-%m-%dT%H:%M:%SZ"))

    changed_file = repo_dir / "tools" / "requirements-llm.txt"
    changed_file.parent.mkdir(parents=True)
    changed_file.write_text("openai==2.0.0\n", encoding="utf-8")
    _git_commit(repo_dir, "bump llm reqs", recent_change_minus_6)

    deliveries_path = tmp_path / "deliveries.json"
    deliveries_path.write_text(
        json.dumps([{"plan_id": _OLD_PLAN, "created_at": last_delivery_iso}]),
        encoding="utf-8",
    )
    report_path = tmp_path / "report.json"

    stable_entry = _make_entry(source=str(old_file), target="AGENTS.md")
    changed_entry = _make_entry(source=str(changed_file), target="tools/requirements-llm.txt")
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": _PLAN},
        section=lambda section: (stable_entry, changed_entry) if section == "workflows" else (),
        removals=(),
    )
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(manifest),
        canaries="unused.json",
        deliveries_json=str(deliveries_path),
        uncovered_clock="",
        report_json=str(report_path),
        summary="",
    )

    monkeypatch.setattr(check_consumer_sync_drift, "COPY_SYNCED_SECTIONS", ("workflows",))
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_remote_tree",
        lambda _session, _repo: (
            {
                "AGENTS.md": {
                    "type": "blob",
                    "sha": check_consumer_sync_drift.git_blob_hash(old_file.read_bytes()),
                },
                "tools/requirements-llm.txt": {
                    "type": "blob",
                    "sha": "stale-remote-sha",
                },
            },
            None,
        ),
    )
    monkeypatch.setattr(
        check_consumer_sync_drift, "remote_blob_text", lambda *_args: "openai==1.0.0\n"
    )

    assert check_consumer_sync_drift.main() == 0
    report = json.loads(report_path.read_text(encoding="utf-8"))
    expected_iso = recent_change_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    assert report["status"] == "draining"
    assert state["state"] == "pending_delivery"
    assert state["blocking"] is False
    assert state["uncovered_since"] == expected_iso
    assert "tools/requirements-llm.txt" in state["reason"]
    assert expected_iso in state["reason"]


def test_main_isolates_recent_change_from_stale_repo_drift_and_repeated_edits(
    tmp_path: Path, monkeypatch
) -> None:
    """Per-repo source aging keeps recent-only repos pending while old/re-edited drift blocks."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    lease = check_consumer_sync_drift.SYNC_COVERAGE_MAX_AGE
    last_delivery_iso = (now - (lease * 2 + timedelta(hours=1))).strftime("%Y-%m-%dT%H:%M:%SZ")
    old_change_utc = now - (lease + timedelta(hours=4))
    re_edit_utc = now - timedelta(minutes=10)
    recent_only_utc = now - timedelta(minutes=20)

    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("version: 1\n", encoding="utf-8")
    stale_file = repo_dir / "config" / "model_registry.json"
    stale_file.parent.mkdir(parents=True)
    stale_file.write_text('{"version": 1}\n', encoding="utf-8")
    _git_commit(repo_dir, "initial old change", old_change_utc.strftime("%Y-%m-%dT%H:%M:%SZ"))

    recent_file = repo_dir / "tools" / "requirements-llm.txt"
    recent_file.parent.mkdir(parents=True)
    recent_file.write_text("openai==2.0.0\n", encoding="utf-8")
    _git_commit(repo_dir, "recent change", recent_only_utc.strftime("%Y-%m-%dT%H:%M:%SZ"))

    # A second edit to stale_file after last_delivered_at must NOT reset the expired lease.
    stale_file.write_text('{"version": 2}\n', encoding="utf-8")
    _git_commit(
        repo_dir, "follow-up edit to stale file", re_edit_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    deliveries_path = tmp_path / "deliveries.json"
    deliveries_path.write_text(
        json.dumps([{"plan_id": _OLD_PLAN, "created_at": last_delivery_iso}]),
        encoding="utf-8",
    )
    report_path = tmp_path / "report.json"

    stale_entry = _make_entry(source=str(stale_file), target="config/model_registry.json")
    recent_entry = _make_entry(source=str(recent_file), target="tools/requirements-llm.txt")
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": _PLAN},
        section=lambda section: (stale_entry, recent_entry) if section == "workflows" else (),
        removals=(),
    )
    args = SimpleNamespace(
        repos="owner/recent-only,owner/has-old-drift",
        manifest=str(manifest),
        canaries="unused.json",
        deliveries_json=str(deliveries_path),
        uncovered_clock="",
        report_json=str(report_path),
        summary="",
    )

    monkeypatch.setattr(check_consumer_sync_drift, "COPY_SYNCED_SECTIONS", ("workflows",))
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))

    stale_sha = check_consumer_sync_drift.git_blob_hash(stale_file.read_bytes())

    def _remote_tree(_session, repo: str):
        if repo == "owner/recent-only":
            return (
                {
                    "config/model_registry.json": {"type": "blob", "sha": stale_sha},
                    "tools/requirements-llm.txt": {"type": "blob", "sha": "old-req-sha"},
                },
                None,
            )
        return (
            {
                "config/model_registry.json": {"type": "blob", "sha": "old-reg-sha"},
                "tools/requirements-llm.txt": {"type": "blob", "sha": "old-req-sha"},
            },
            None,
        )

    monkeypatch.setattr(check_consumer_sync_drift, "fetch_remote_tree", _remote_tree)
    monkeypatch.setattr(check_consumer_sync_drift, "remote_blob_text", lambda *_args: "stale\n")

    assert check_consumer_sync_drift.main() == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["status"] == "drift"

    recent_state = report["sync_remediation"]["repo_states"]["owner/recent-only"]
    recent_iso = recent_only_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert recent_state["state"] == "pending_delivery"
    assert recent_state["blocking"] is False
    assert recent_state["uncovered_since"] == recent_iso
    assert "tools/requirements-llm.txt" in recent_state["reason"]
    assert recent_iso in recent_state["reason"]

    old_state = report["sync_remediation"]["repo_states"]["owner/has-old-drift"]
    old_iso = old_change_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert old_state["state"] == "untracked_drift"
    assert old_state["blocking"] is True
    assert old_state["uncovered_since"] == old_iso
    assert "config/model_registry.json" in old_state["reason"]
    assert old_iso in old_state["reason"]


def test_find_oldest_undelivered_source_change_fails_closed_on_shallow_repo(
    tmp_path: Path,
) -> None:
    """A shallow checkout cannot prove file commit ages and must fail closed to (None, None)."""
    origin_dir = tmp_path / "origin"
    origin_dir.mkdir()
    subprocess.run(["git", "-C", str(origin_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    old_file = origin_dir / "old.txt"
    old_file.write_text("old\n", encoding="utf-8")
    _git_commit(origin_dir, "old commit", (now - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ"))

    other_file = origin_dir / "other.txt"
    other_file.write_text("new\n", encoding="utf-8")
    _git_commit(origin_dir, "recent unrelated commit", now.strftime("%Y-%m-%dT%H:%M:%SZ"))

    shallow_dir = tmp_path / "shallow"
    subprocess.run(
        ["git", "clone", "--depth=1", f"file://{origin_dir}", str(shallow_dir)],
        check=True,
        capture_output=True,
    )

    assert check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [shallow_dir / "old.txt"]
    ) == (None, None)


def test_find_oldest_undelivered_source_change_detects_manifest_removal_move(
    tmp_path: Path,
) -> None:
    """Moving an entry from scripts into removals must age from the retirement commit."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    added_at = now - timedelta(days=90)
    last_delivery = now - timedelta(hours=73)
    retired_at = now - timedelta(minutes=20)

    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        "scripts:\n"
        "  - target: .github/scripts/old_helper.js\n"
        "  - target: .github/scripts/keep.js\n"
        "workflows:\n"
        "  - target: .github/workflows/ci.yml\n"
        "removals:\n"
        "  - target: .github/scripts/ancient.js\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "add helper to manifest", added_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    manifest.write_text(
        "scripts:\n"
        "  - target: .github/scripts/keep.js\n"
        "workflows:\n"
        "  - target: .github/workflows/ci.yml\n"
        "removals:\n"
        "  - target: .github/scripts/ancient.js\n"
        "  - target: .github/scripts/old_helper.js\n",
        encoding="utf-8",
    )
    _git_commit(
        repo_dir, "retire old_helper to removals", retired_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    change_at, change_file = check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [],
        last_delivered_at=last_delivery,
        manifest_path=manifest,
        removal_targets=[".github/scripts/old_helper.js"],
    )
    assert change_at == retired_at
    assert change_file == ".github/sync-manifest.yml (.github/scripts/old_helper.js)"

    # An older untouched removal still ages from its original commit before last_delivery.
    old_at, old_file = check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [],
        last_delivered_at=last_delivery,
        manifest_path=manifest,
        removal_targets=[".github/scripts/ancient.js"],
    )
    assert old_at == added_at
    assert old_file == ".github/sync-manifest.yml (.github/scripts/ancient.js)"


def test_find_oldest_undelivered_source_change_uses_merge_time_on_first_parent(
    tmp_path: Path,
) -> None:
    """A PR committed days earlier but merged 20m ago via merge commit ages from the merge."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(
        ["git", "-C", str(repo_dir), "init", "-b", "main"], check=True, capture_output=True
    )

    now = datetime.now(UTC).replace(microsecond=0)
    base_at = now - timedelta(days=30)
    branch_commit_at = now - timedelta(hours=50)
    last_delivery = now - timedelta(hours=73)
    merge_at = now - timedelta(minutes=20)

    target_file = repo_dir / "tools" / "requirements-llm.txt"
    target_file.parent.mkdir(parents=True)
    target_file.write_text("openai==1.0.0\n", encoding="utf-8")
    _git_commit(repo_dir, "base version", base_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    subprocess.run(
        ["git", "-C", str(repo_dir), "checkout", "-b", "bump-llm"],
        check=True,
        capture_output=True,
    )
    target_file.write_text("openai==2.0.0\n", encoding="utf-8")
    _git_commit(repo_dir, "bump on feature branch", branch_commit_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    subprocess.run(
        ["git", "-C", str(repo_dir), "checkout", "main"], check=True, capture_output=True
    )
    merge_iso = merge_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    merge_env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test Bot",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test Bot",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "GIT_AUTHOR_DATE": merge_iso,
        "GIT_COMMITTER_DATE": merge_iso,
    }
    subprocess.run(
        ["git", "-C", str(repo_dir), "merge", "--no-ff", "bump-llm", "-m", "merge bump-llm"],
        check=True,
        capture_output=True,
        env=merge_env,
    )

    change_at, change_file = check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [target_file],
        last_delivered_at=last_delivery,
    )
    assert change_at == merge_at
    assert change_file == "tools/requirements-llm.txt"


def test_uncovered_state_normalizes_naive_and_offset_timestamps() -> None:
    """Naive or non-UTC datetimes passed directly to uncovered_state normalize cleanly."""
    from datetime import timezone

    naive_now = datetime(2026, 12, 21, 12, 0, 0)
    offset_minus_6 = timezone(timedelta(hours=-6))
    change_minus_6 = datetime(2026, 12, 21, 5, 40, 0, tzinfo=offset_minus_6)

    pending = check_consumer_sync_drift.uncovered_state(
        {
            "readable": True,
            "current_plan_first_delivered_at": None,
            "last_delivered_at": datetime(2026, 12, 18, 5, 0, 0, tzinfo=offset_minus_6),
        },
        naive_now,
        oldest_undelivered_change_at=change_minus_6,
        oldest_undelivered_change_file="config/model_registry.json",
    )
    assert pending["state"] == "pending_delivery"
    assert pending["blocking"] is False
    assert pending["uncovered_since"] == "2026-12-21T11:40:00Z"
    assert "config/model_registry.json" in str(pending["reason"])
    assert "2026-12-21T11:40:00Z" in str(pending["reason"])

    # build_report + apply_uncovered_clock must also normalize naive and non-UTC `now`
    # values so uncovered_since comparisons never raise TypeError and saved first-seen
    # timestamps are serialized in true UTC rather than stamping a local offset with Z.
    offset_now = datetime(2026, 12, 21, 6, 0, 0, tzinfo=offset_minus_6)
    for test_now in (naive_now, offset_now):
        report = check_consumer_sync_drift.build_report(
            repos=["owner/repo"],
            drift={"owner/repo: config/model_registry.json"},
            missing=set(),
            errors=set(),
            obsolete=set(),
            open_sync_prs=[],
            current_plan_id=_PLAN,
            deliveries=[{"plan_id": _OLD_PLAN, "created_at": "2026-12-10T00:00:00Z"}],
            now=test_now,
            oldest_undelivered_change_at=change_minus_6,
            oldest_undelivered_change_file="config/model_registry.json",
        )
        state = report["sync_remediation"]["repo_states"]["owner/repo"]
        assert report["status"] == "draining"
        assert state["state"] == "pending_delivery"
        assert state["blocking"] is False
        assert state["uncovered_since"] == "2026-12-21T11:40:00Z"
        assert report["sync_remediation"]["uncovered_first_seen"] == {
            "owner/repo": "2026-12-21T12:00:00Z"
        }


def test_main_skips_git_source_lookup_when_deliveries_unreadable_or_plan_delivered(
    tmp_path: Path, monkeypatch
) -> None:
    """Avoid unnecessary git lookups when delivery history is unreadable or plan already delivered."""
    source = tmp_path / "managed.yml"
    source.write_text("name: managed\n", encoding="utf-8")
    manifest = tmp_path / "sync-manifest.yml"
    manifest.write_text("version: 1\n", encoding="utf-8")
    entry = _make_entry(source=str(source), target="managed.yml")
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": _PLAN},
        section=lambda section: (entry,) if section == "workflows" else (),
        removals=(),
    )
    lookup_spy = Mock(return_value={})
    monkeypatch.setattr(check_consumer_sync_drift, "COPY_SYNCED_SECTIONS", ("workflows",))
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_remote_tree",
        lambda *_args: ({"managed.yml": {"type": "blob", "sha": "stale"}}, None),
    )
    monkeypatch.setattr(check_consumer_sync_drift, "remote_blob_text", lambda *_args: "old\n")
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "find_oldest_undelivered_changes_by_repo",
        lookup_spy,
    )

    # Case 1: unreadable deliveries_json
    args_unreadable = SimpleNamespace(
        repos="owner/repo",
        manifest=str(manifest),
        canaries="unused.json",
        deliveries_json="",
        uncovered_clock="",
        report_json=str(tmp_path / "report1.json"),
        summary="",
    )
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args_unreadable)
    assert check_consumer_sync_drift.main() == 1
    assert lookup_spy.call_count == 0

    # Case 2: current plan already delivered
    deliveries_path = tmp_path / "deliveries.json"
    deliveries_path.write_text(
        json.dumps(
            [{"plan_id": _PLAN, "created_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}]
        ),
        encoding="utf-8",
    )
    args_delivered = SimpleNamespace(
        repos="owner/repo",
        manifest=str(manifest),
        canaries="unused.json",
        deliveries_json=str(deliveries_path),
        uncovered_clock="",
        report_json=str(tmp_path / "report2.json"),
        summary="",
    )
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args_delivered)
    assert check_consumer_sync_drift.main() == 0
    assert lookup_spy.call_count == 0

    # A promotion to other receivers does not establish this repo's delivery date.
    now = datetime.now(UTC).replace(microsecond=0)
    fleet_delivery = now - timedelta(hours=140)
    scoped_runs = {
        "workflow_runs": [
            {
                "id": 3,
                "conclusion": "success",
                "display_title": f"Maint 68 promote auto repos=owner/a, owner/b {_PLAN}",
                "created_at": (now - timedelta(hours=120)).isoformat(),
            },
            {
                "id": 2,
                "conclusion": "success",
                "display_title": f"Maint 68 promote auto {_OLD_PLAN}",
                "created_at": fleet_delivery.isoformat(),
            },
        ]
    }
    deliveries_path.write_text(
        json.dumps(check_consumer_sync_drift.parse_maint68_promotions(scoped_runs)),
        encoding="utf-8",
    )
    recent = now - timedelta(hours=12)
    lookup_spy.return_value = {"owner/repo": (recent, entry.target)}

    assert check_consumer_sync_drift.main() == 0
    lookup_spy.assert_called_once()
    assert lookup_spy.call_args.kwargs["last_delivered_by_repo"] == {"owner/repo": fleet_delivery}
    report = json.loads(Path(args_delivered.report_json).read_text(encoding="utf-8"))
    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    assert state["state"] == "pending_delivery"
    assert state["uncovered_since"] == recent.strftime("%Y-%m-%dT%H:%M:%SZ")

    args_delivered.repos = "owner/b"
    assert check_consumer_sync_drift.main() == 1
    lookup_spy.assert_called_once()
    report = json.loads(Path(args_delivered.report_json).read_text(encoding="utf-8"))
    state = report["sync_remediation"]["repo_states"]["owner/b"]
    assert state["state"] == "untracked_drift"
    assert state["blocking"] is True


def test_find_oldest_undelivered_source_change_handles_pre_delivery_drift_and_untracked_files(
    tmp_path: Path,
) -> None:
    """Pre-delivery drift falls back to latest commit; untracked files fail closed."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    old_commit_at = now - timedelta(days=10)
    last_delivery = now - timedelta(hours=2)
    recent_commit_at = now - timedelta(minutes=15)

    old_file = repo_dir / "config" / "model_registry.json"
    old_file.parent.mkdir(parents=True)
    old_file.write_text('{"version": 1}\n', encoding="utf-8")
    _git_commit(repo_dir, "old source commit", old_commit_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    recent_file = repo_dir / "tools" / "requirements-llm.txt"
    recent_file.parent.mkdir(parents=True)
    recent_file.write_text("openai==2.0.0\n", encoding="utf-8")
    _git_commit(repo_dir, "recent source commit", recent_commit_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    # File with no commit after last_delivered_at (e.g. consumer-side drift or missed sync)
    # falls back to its latest commit before last_delivered_at.
    assert check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [old_file],
        last_delivered_at=last_delivery,
    ) == (old_commit_at, "config/model_registry.json")

    # Without a prior delivery timestamp, resolves the oldest commit touching the file.
    assert check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [recent_file],
        last_delivered_at=None,
    ) == (recent_commit_at, "tools/requirements-llm.txt")

    # An untracked file must fail closed even when paired with a tracked recent file.
    untracked_file = repo_dir / "tools" / "untracked.txt"
    untracked_file.write_text("local only\n", encoding="utf-8")
    assert check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [recent_file, untracked_file],
        last_delivered_at=last_delivery,
    ) == (None, None)


def test_find_oldest_undelivered_source_change_ignores_backdated_commit_truncation(
    tmp_path: Path,
) -> None:
    """Backdated commits on the first-parent chain must not truncate file or removal lookups."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    last_delivery = now - timedelta(hours=73)
    first_change = now - timedelta(hours=40)
    backdated_commit = now - timedelta(hours=80)
    latest_edit = now - timedelta(minutes=20)

    target_file = repo_dir / "tools" / "requirements-llm.txt"
    target_file.parent.mkdir(parents=True)
    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)

    target_file.write_text("openai==1.0.0\n", encoding="utf-8")
    manifest.write_text(
        "removals:\n  - target: .github/scripts/obsolete.js\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "first change 40h ago", first_change.strftime("%Y-%m-%dT%H:%M:%SZ"))

    target_file.write_text("openai==1.1.0\n", encoding="utf-8")
    manifest.write_text(
        "removals:\n  - target: .github/scripts/obsolete.js\n  - target: .github/scripts/other.js\n",
        encoding="utf-8",
    )
    _git_commit(
        repo_dir,
        "backdated intermediate commit 80h ago",
        backdated_commit.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )

    target_file.write_text("openai==2.0.0\n", encoding="utf-8")
    manifest.write_text(
        "removals:\n  - target: .github/scripts/obsolete.js # note\n"
        "  - target: .github/scripts/other.js\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "recent edit 20m ago", latest_edit.strftime("%Y-%m-%dT%H:%M:%SZ"))

    assert check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [target_file],
        last_delivered_at=last_delivery,
    ) == (first_change, "tools/requirements-llm.txt")

    assert check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [],
        last_delivered_at=last_delivery,
        manifest_path=manifest,
        removal_targets=[".github/scripts/obsolete.js"],
    ) == (first_change, ".github/sync-manifest.yml (.github/scripts/obsolete.js)")


def test_empty_delivery_history_uses_oldest_commit_and_blocks(tmp_path: Path, monkeypatch) -> None:
    """With empty delivery history, a past-lease change (112h) re-edited 20m ago must block."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    old_change_112h = now - timedelta(hours=112)
    recent_edit_20m = now - timedelta(minutes=20)
    pre_delivery_older = now - timedelta(days=20)
    pre_delivery_newer = now - timedelta(days=5)
    known_delivery = now - timedelta(hours=2)

    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    pre_file = repo_dir / "AGENTS.md"
    pre_file.write_text("v1\n", encoding="utf-8")
    _git_commit(repo_dir, "pre-delivery v1", pre_delivery_older.strftime("%Y-%m-%dT%H:%M:%SZ"))
    pre_file.write_text("v2\n", encoding="utf-8")
    _git_commit(repo_dir, "pre-delivery v2", pre_delivery_newer.strftime("%Y-%m-%dT%H:%M:%SZ"))

    source_file = repo_dir / "tools" / "requirements-llm.txt"
    source_file.parent.mkdir(parents=True)
    source_file.write_text("openai==1.0.0\n", encoding="utf-8")
    manifest.write_text(
        "removals:\n  - target: .github/scripts/retired.js\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "initial change 112h ago", old_change_112h.strftime("%Y-%m-%dT%H:%M:%SZ"))

    source_file.write_text("openai==2.0.0\n", encoding="utf-8")
    manifest.write_text(
        "removals:\n  - target: .github/scripts/retired.js # updated\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "follow-up edit 20m ago", recent_edit_20m.strftime("%Y-%m-%dT%H:%M:%SZ"))

    # Without a delivery baseline, both file and removal resolve the oldest commit (112h ago).
    assert check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [source_file],
        last_delivered_at=None,
    ) == (old_change_112h, "tools/requirements-llm.txt")
    assert check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [],
        last_delivered_at=None,
        manifest_path=manifest,
        removal_targets=[".github/scripts/retired.js"],
    ) == (old_change_112h, ".github/sync-manifest.yml (.github/scripts/retired.js)")

    # With a known delivery baseline and no later commit, keep the latest pre-delivery commit.
    assert check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [pre_file],
        last_delivered_at=known_delivery,
    ) == (pre_delivery_newer, "AGENTS.md")

    # End-to-end main() with empty delivery history [] under the unmodified production 108h lease:
    # a 112h-old change blocks even after a 20m-old follow-up edit.
    deliveries_path = tmp_path / "deliveries.json"
    deliveries_path.write_text("[]\n", encoding="utf-8")
    report_path = tmp_path / "report.json"

    entry = _make_entry(source=str(source_file), target="tools/requirements-llm.txt")
    compiled = SimpleNamespace(
        to_plan=lambda: {"plan_id": _PLAN},
        section=lambda section: (entry,) if section == "workflows" else (),
        removals=(),
    )
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(manifest),
        canaries="unused.json",
        deliveries_json=str(deliveries_path),
        uncovered_clock="",
        report_json=str(report_path),
        summary="",
    )
    monkeypatch.setattr(check_consumer_sync_drift, "COPY_SYNCED_SECTIONS", ("workflows",))
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "compile_manifest", lambda _path: compiled)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_remote_tree",
        lambda *_args: ({"tools/requirements-llm.txt": {"type": "blob", "sha": "old-sha"}}, None),
    )
    monkeypatch.setattr(check_consumer_sync_drift, "remote_blob_text", lambda *_args: "old\n")

    assert check_consumer_sync_drift.main() == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    expected_iso = old_change_112h.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert report["status"] == "drift"
    assert state["state"] == "untracked_drift"
    assert state["blocking"] is True
    assert state["uncovered_since"] == expected_iso
    assert "tools/requirements-llm.txt" in state["reason"]
    assert expected_iso in state["reason"]


def test_git_lookup_failures_emit_warnings_before_fallback(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """Git lookup failures emit warnings identifying operation and path before returning None."""
    outside = tmp_path / "not_a_repo"
    outside.mkdir()
    outside_file = outside / "file.txt"
    outside_file.write_text("hello\n", encoding="utf-8")

    # 1. rev-parse --show-toplevel failure outside a git repository.
    assert check_consumer_sync_drift.find_oldest_undelivered_source_change([outside_file]) == (
        None,
        None,
    )
    out = capsys.readouterr().out
    assert "::warning::Git lookup failed (rev-parse --show-toplevel)" in out
    assert str(outside.resolve()) in out

    # Set up a real git repo for shallow-check and git-log failure tests.
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)
    tracked = repo_dir / "tools" / "requirements-llm.txt"
    tracked.parent.mkdir(parents=True)
    tracked.write_text("openai==1.0.0\n", encoding="utf-8")
    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("removals:\n  - target: old.js\n", encoding="utf-8")
    _git_commit(repo_dir, "init", "2026-12-20T00:00:00Z")

    real_check_output = subprocess.check_output

    def _fail_on_shallow(cmd, *args, **kwargs):
        if "--is-shallow-repository" in cmd:
            raise subprocess.CalledProcessError(128, cmd, stderr="fatal: shallow probe broken\n")
        return real_check_output(cmd, *args, **kwargs)

    # 2. rev-parse --is-shallow-repository failure emits warning and fails closed.
    monkeypatch.setattr(check_consumer_sync_drift.subprocess, "check_output", _fail_on_shallow)
    assert check_consumer_sync_drift.find_oldest_undelivered_source_change([tracked]) == (
        None,
        None,
    )
    out = capsys.readouterr().out
    assert "::warning::Git lookup failed (rev-parse --is-shallow-repository)" in out
    assert str(repo_dir.resolve()) in out
    assert "fatal: shallow probe broken" in out
    assert "Git checkout is shallow" not in out

    def _fail_on_log(cmd, *args, **kwargs):
        if "log" in cmd:
            raise subprocess.CalledProcessError(128, cmd, stderr="fatal: bad git log\n")
        return real_check_output(cmd, *args, **kwargs)

    # 3. git log failures for both file and removal lookups emit warnings with operation & path.
    monkeypatch.setattr(check_consumer_sync_drift.subprocess, "check_output", _fail_on_log)
    assert check_consumer_sync_drift.find_oldest_undelivered_source_change([tracked]) == (
        None,
        None,
    )
    out = capsys.readouterr().out
    assert "::warning::Git lookup failed (git log file history)" in out
    assert "tools/requirements-llm.txt" in out
    assert "fatal: bad git log" in out

    assert check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [],
        manifest_path=manifest,
        removal_targets=["old.js"],
    ) == (None, None)
    out = capsys.readouterr().out
    assert "::warning::Git lookup failed (git log removal history)" in out
    assert ".github/sync-manifest.yml (old.js)" in out
    assert "fatal: bad git log" in out


def test_recent_source_change_cannot_reset_expired_uncovered_clock() -> None:
    """A new 20m-old source change must not clear a repo already past the 108h uncovered clock."""
    change_time = _ANCHOR_NOW - timedelta(minutes=20)
    change_iso = change_time.strftime("%Y-%m-%dT%H:%M:%SZ")
    report = check_consumer_sync_drift.build_report(
        repos=["owner/repo"],
        drift={"owner/repo: tools/requirements-llm.txt"},
        missing=set(),
        errors=set(),
        obsolete=set(),
        open_sync_prs=[],
        current_plan_id=_PLAN,
        deliveries=[{"plan_id": _OLD_PLAN, "created_at": _iso(145)}],
        uncovered_first_seen={"owner/repo": _iso(112)},
        now=_ANCHOR_NOW,
        oldest_undelivered_change_at=change_time,
        oldest_undelivered_change_file="tools/requirements-llm.txt",
    )
    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    assert state["state"] == "pending_delivery"
    assert state["blocking"] is True
    assert state["uncovered_since"] == _iso(112)
    assert "tools/requirements-llm.txt" in state["reason"]
    assert change_iso in state["reason"]
    assert "past the coverage lease" in state["reason"]
    assert report["status"] == "drift"


def test_manifest_enrollment_and_scope_changes_start_lease_from_manifest_commit(
    tmp_path: Path, monkeypatch
) -> None:
    """New manifest enrollment/scope changes age from the manifest commit; unrelated edits do not renew."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    old_source_at = now - timedelta(days=30)
    overdue_enroll_at = now - timedelta(hours=120)
    last_delivery_at = now - timedelta(hours=2)
    recent_enroll_at = now - timedelta(minutes=20)
    unrelated_edit_at = now - timedelta(minutes=10)

    # Pre-existing unchanged source files created 30 days ago.
    added_src = repo_dir / "scripts" / "newly_enrolled.py"
    added_src.parent.mkdir(parents=True)
    added_src.write_text("print('newly enrolled')\n", encoding="utf-8")

    scoped_src = repo_dir / "scripts" / "scoped.py"
    scoped_src.write_text("print('scoped')\n", encoding="utf-8")

    overwrite_src = repo_dir / "templates" / "consumer-repo" / ".github" / "workflows" / "gate.yml"
    overwrite_src.parent.mkdir(parents=True)
    overwrite_src.write_text("name: canonical gate\n", encoding="utf-8")

    overdue_src = repo_dir / "scripts" / "overdue.py"
    overdue_src.write_text("print('overdue')\n", encoding="utf-8")

    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        "version: 1\n"
        "workflows:\n"
        "  - source: .github/workflows/gate.yml\n"
        "    description: Gate workflow\n"
        "    sync_mode: create_only\n"
        "scripts:\n"
        "  - source: scripts/scoped.py\n"
        "    description: Scoped helper\n"
        "    include_repos:\n"
        "      - owner/already\n"
        "    skip_repos:\n"
        "      - repo: owner/unskipped\n"
        "        reason: temporary exclusion\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "initial old sources", old_source_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    # Enroll overdue.py 120h ago for owner/overdue-repo.
    manifest.write_text(
        "version: 1\n"
        "workflows:\n"
        "  - source: .github/workflows/gate.yml\n"
        "    description: Gate workflow\n"
        "    sync_mode: create_only\n"
        "scripts:\n"
        "  - source: scripts/scoped.py\n"
        "    description: Scoped helper\n"
        "    include_repos:\n"
        "      - owner/already\n"
        "  - source: scripts/overdue.py\n"
        "    description: Overdue helper\n"
        "    include_repos:\n"
        "      - owner/overdue-repo\n",
        encoding="utf-8",
    )
    _git_commit(
        repo_dir, "enroll overdue.py 120h ago", overdue_enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    # 20m ago: enroll newly_enrolled.py (missing), expand scoped.py include_repos (missing),
    # and add overwrite_repos on create_only gate.yml (drifted with readable AND unreadable blob).
    manifest.write_text(
        "version: 1\n"
        "workflows:\n"
        "  - source: .github/workflows/gate.yml\n"
        "    description: Gate workflow\n"
        "    sync_mode: create_only\n"
        "    overwrite_repos:\n"
        "      - owner/drift-readable\n"
        "      - owner/drift-unreadable\n"
        "scripts:\n"
        "  - source: scripts/newly_enrolled.py\n"
        "    description: Newly enrolled existing source\n"
        "    include_repos:\n"
        "      - owner/new-entry\n"
        "  - source: scripts/scoped.py\n"
        "    description: Scoped helper\n"
        "    include_repos:\n"
        "      - owner/already\n"
        "      - owner/newly-included\n"
        "  - source: scripts/overdue.py\n"
        "    description: Overdue helper\n"
        "    include_repos:\n"
        "      - owner/overdue-repo\n",
        encoding="utf-8",
    )
    _git_commit(
        repo_dir,
        "enroll existing files and widen scope",
        recent_enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )

    # 10m ago: unrelated manifest edit (description only on overdue.py) must NOT renew overdue drift.
    manifest.write_text(
        "version: 1\n"
        "workflows:\n"
        "  - source: .github/workflows/gate.yml\n"
        "    description: Gate workflow\n"
        "    sync_mode: create_only\n"
        "    overwrite_repos:\n"
        "      - owner/drift-readable\n"
        "      - owner/drift-unreadable\n"
        "scripts:\n"
        "  - source: scripts/newly_enrolled.py\n"
        "    description: Newly enrolled existing source\n"
        "    include_repos:\n"
        "      - owner/new-entry\n"
        "  - source: scripts/scoped.py\n"
        "    description: Scoped helper\n"
        "    include_repos:\n"
        "      - owner/already\n"
        "      - owner/newly-included\n"
        "  - source: scripts/overdue.py\n"
        "    description: Overdue helper (doc tweak only)\n"
        "    include_repos:\n"
        "      - owner/overdue-repo\n",
        encoding="utf-8",
    )
    _git_commit(
        repo_dir,
        "unrelated description edit",
        unrelated_edit_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )

    deliveries_path = tmp_path / "deliveries.json"
    deliveries_path.write_text(
        json.dumps(
            [{"plan_id": _OLD_PLAN, "created_at": last_delivery_at.strftime("%Y-%m-%dT%H:%M:%SZ")}]
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "report.json"

    repos = [
        "owner/new-entry",
        "owner/newly-included",
        "owner/drift-readable",
        "owner/drift-unreadable",
        "owner/overdue-repo",
    ]
    args = SimpleNamespace(
        repos=",".join(repos),
        manifest=str(manifest),
        canaries="unused.json",
        deliveries_json=str(deliveries_path),
        uncovered_clock="",
        report_json=str(report_path),
        summary="",
    )

    monkeypatch.chdir(repo_dir)
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))

    def _remote_tree(_session, repo: str):
        if repo in {"owner/drift-readable", "owner/drift-unreadable"}:
            return (
                {".github/workflows/gate.yml": {"type": "blob", "sha": "custom-consumer-sha"}},
                None,
            )
        return ({}, None)

    def _remote_blob(_session, repo: str, _sha: str):
        if repo == "owner/drift-unreadable":
            return None
        return "name: consumer customized gate\n"

    monkeypatch.setattr(check_consumer_sync_drift, "fetch_remote_tree", _remote_tree)
    monkeypatch.setattr(check_consumer_sync_drift, "remote_blob_text", _remote_blob)

    assert check_consumer_sync_drift.main() == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    states = report["sync_remediation"]["repo_states"]

    recent_iso = recent_enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    overdue_iso = overdue_enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ")

    for repo, expected_target in (
        ("owner/new-entry", "scripts/newly_enrolled.py"),
        ("owner/newly-included", "scripts/scoped.py"),
        ("owner/drift-readable", ".github/workflows/gate.yml"),
        ("owner/drift-unreadable", ".github/workflows/gate.yml"),
    ):
        state = states[repo]
        assert state["state"] == "pending_delivery", repo
        assert state["blocking"] is False, repo
        assert state["uncovered_since"] == recent_iso, repo
        assert f".github/sync-manifest.yml ({expected_target})" in state["reason"]
        assert recent_iso in state["reason"]

    overdue_state = states["owner/overdue-repo"]
    assert overdue_state["state"] == "untracked_drift"
    assert overdue_state["blocking"] is True
    assert overdue_state["uncovered_since"] == overdue_iso
    assert ".github/sync-manifest.yml (scripts/overdue.py)" in overdue_state["reason"]
    assert overdue_iso in overdue_state["reason"]


def test_overdue_enrollment_followed_by_recent_source_edit_still_blocks(
    tmp_path: Path, monkeypatch
) -> None:
    """A newer source edit must not renew an overdue manifest enrollment."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    old_source_at = now - timedelta(days=30)
    last_delivery_at = now - timedelta(hours=145)
    overdue_enroll_at = now - timedelta(hours=120)
    recent_edit_at = now - timedelta(minutes=20)

    src = repo_dir / "scripts" / "helper.py"
    src.parent.mkdir(parents=True)
    src.write_text("v = 1\n", encoding="utf-8")
    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("version: 1\nscripts: []\n", encoding="utf-8")
    _git_commit(
        repo_dir, "old source before enrollment", old_source_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    manifest.write_text(
        "version: 1\n"
        "scripts:\n"
        "  - source: scripts/helper.py\n"
        "    description: Helper script\n",
        encoding="utf-8",
    )
    _git_commit(
        repo_dir, "enroll helper 120h ago", overdue_enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    src.write_text("v = 2\n", encoding="utf-8")
    _git_commit(repo_dir, "edit helper 20m ago", recent_edit_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    deliveries_path = tmp_path / "deliveries.json"
    deliveries_path.write_text(
        json.dumps(
            [{"plan_id": _OLD_PLAN, "created_at": last_delivery_at.strftime("%Y-%m-%dT%H:%M:%SZ")}]
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "report.json"
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(manifest),
        canaries="unused.json",
        deliveries_json=str(deliveries_path),
        uncovered_clock="",
        report_json=str(report_path),
        summary="",
    )

    monkeypatch.chdir(repo_dir)
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_remote_tree", lambda *_args: ({}, None))

    assert check_consumer_sync_drift.main() == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    overdue_iso = overdue_enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert state["state"] == "untracked_drift"
    assert state["blocking"] is True
    assert state["uncovered_since"] == overdue_iso


def test_missing_clock_does_not_reset_overdue_target_after_later_edit(
    tmp_path: Path, monkeypatch
) -> None:
    """Without a saved clock, overdue missing/drifted/obsolete targets stay blocking after later edits,
    while consumers already on the previous version stay pending_delivery."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    v0_at = now - timedelta(days=30)
    overdue_at = now - timedelta(hours=160)
    last_delivery_at = now - timedelta(hours=145)
    header_only_at = now - timedelta(hours=130)
    recent_edit_at = now - timedelta(minutes=20)

    drifted_src = repo_dir / "scripts" / "drifted.py"
    drifted_src.parent.mkdir(parents=True)
    v0_content = "# Header v0\nvalue = 0\n"
    drifted_src.write_text(v0_content, encoding="utf-8")

    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        "version: 1\n"
        "scripts:\n"
        "  - source: scripts/drifted.py\n"
        "    description: Drifted helper\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "v0 baseline", v0_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    # 160h ago: add missing.py, update drifted.py to v1, and add obsolete.js removal.
    missing_src = repo_dir / "scripts" / "missing.py"
    missing_src.write_text("missing = 1\n", encoding="utf-8")
    v1_content = "# Header v1\nvalue = 1\n"
    drifted_src.write_text(v1_content, encoding="utf-8")
    manifest.write_text(
        "version: 1\n"
        "scripts:\n"
        "  - source: scripts/drifted.py\n"
        "    description: Drifted helper\n"
        "  - source: scripts/missing.py\n"
        "    description: Missing helper\n"
        "removals:\n"
        "  - target: .github/scripts/obsolete.js\n"
        "    description: Retire obsolete script\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "160h overdue changes", overdue_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    # 130h ago: header-only change on drifted.py (Maint 68 does not rewrite header-only diffs).
    v1_header_content = "# Header v1-reformatted\nvalue = 1\n"
    drifted_src.write_text(v1_header_content, encoding="utf-8")
    _git_commit(repo_dir, "header-only edit", header_only_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    # 20m ago: later edits to missing.py, drifted.py (v2), and a comment on the removal entry.
    missing_src.write_text("missing = 2\n", encoding="utf-8")
    drifted_src.write_text("# Header v2\nvalue = 2\n", encoding="utf-8")
    manifest.write_text(
        "version: 1\n"
        "scripts:\n"
        "  - source: scripts/drifted.py\n"
        "    description: Drifted helper\n"
        "  - source: scripts/missing.py\n"
        "    description: Missing helper\n"
        "removals:\n"
        "  - target: .github/scripts/obsolete.js # note\n"
        "    description: Retire obsolete script\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "20m follow-up edits", recent_edit_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    deliveries_path = tmp_path / "deliveries.json"
    deliveries_path.write_text(
        json.dumps(
            [{"plan_id": _OLD_PLAN, "created_at": last_delivery_at.strftime("%Y-%m-%dT%H:%M:%SZ")}]
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "report.json"

    v0_sha = check_consumer_sync_drift.git_blob_hash(v0_content.encode("utf-8"))
    v1_sha = check_consumer_sync_drift.git_blob_hash(v1_content.encode("utf-8"))
    v1_custom_header = "# Consumer custom header\nvalue = 1\n"
    v1_custom_sha = check_consumer_sync_drift.git_blob_hash(v1_custom_header.encode("utf-8"))
    missing_head_sha = check_consumer_sync_drift.git_blob_hash(missing_src.read_bytes())
    drifted_head_sha = check_consumer_sync_drift.git_blob_hash(drifted_src.read_bytes())

    repos = [
        "owner/still-missing",
        "owner/still-on-v0",
        "owner/still-obsolete",
        "owner/had-v1-exact",
        "owner/had-v1-header-diff",
    ]
    args = SimpleNamespace(
        repos=",".join(repos),
        manifest=str(manifest),
        canaries="unused.json",
        deliveries_json=str(deliveries_path),
        uncovered_clock="",  # No saved uncovered clock!
        report_json=str(report_path),
        summary="",
    )

    monkeypatch.chdir(repo_dir)
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))

    def _remote_tree(_session, repo: str):
        if repo == "owner/still-missing":
            return ({"scripts/drifted.py": {"type": "blob", "sha": drifted_head_sha}}, None)
        if repo == "owner/still-on-v0":
            return (
                {
                    "scripts/missing.py": {"type": "blob", "sha": missing_head_sha},
                    "scripts/drifted.py": {"type": "blob", "sha": v0_sha},
                },
                None,
            )
        if repo == "owner/still-obsolete":
            return (
                {
                    "scripts/missing.py": {"type": "blob", "sha": missing_head_sha},
                    "scripts/drifted.py": {"type": "blob", "sha": drifted_head_sha},
                    ".github/scripts/obsolete.js": {"type": "blob", "sha": "old-obsolete-sha"},
                },
                None,
            )
        if repo == "owner/had-v1-exact":
            return (
                {
                    "scripts/missing.py": {"type": "blob", "sha": missing_head_sha},
                    "scripts/drifted.py": {"type": "blob", "sha": v1_sha},
                },
                None,
            )
        return (
            {
                "scripts/missing.py": {"type": "blob", "sha": missing_head_sha},
                "scripts/drifted.py": {"type": "blob", "sha": v1_custom_sha},
            },
            None,
        )

    blob_map = {
        v0_sha: v0_content,
        v1_sha: v1_content,
        v1_custom_sha: v1_custom_header,
    }
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_remote_tree", _remote_tree)
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "remote_blob_text",
        lambda _session, _repo, sha: blob_map.get(sha),
    )

    assert check_consumer_sync_drift.main() == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    states = report["sync_remediation"]["repo_states"]

    overdue_iso = overdue_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    recent_iso = recent_edit_at.strftime("%Y-%m-%dT%H:%M:%SZ")

    # Overdue targets must block from the 160h commit despite 20m follow-up edits & missing clock.
    for repo, expected_label in (
        ("owner/still-missing", "scripts/missing.py"),
        ("owner/still-on-v0", "scripts/drifted.py"),
        ("owner/still-obsolete", ".github/sync-manifest.yml (.github/scripts/obsolete.js)"),
    ):
        state = states[repo]
        assert state["state"] == "untracked_drift", repo
        assert state["blocking"] is True, repo
        assert state["uncovered_since"] == overdue_iso, repo
        assert expected_label in state["reason"], repo
        assert overdue_iso in state["reason"], repo

    # Consumers already on v1 (exact SHA or header-only diff, even across a header-only commit)
    # remain non-blocking pending_delivery aged from the 20m v2 change.
    for repo in ("owner/had-v1-exact", "owner/had-v1-header-diff"):
        state = states[repo]
        assert state["state"] == "pending_delivery", repo
        assert state["blocking"] is False, repo
        assert state["uncovered_since"] == recent_iso, repo
        assert "scripts/drifted.py" in state["reason"], repo
        assert recent_iso in state["reason"], repo


def test_removal_skip_repos_scope_change_starts_lease_at_scope_commit(
    tmp_path: Path, monkeypatch
) -> None:
    """Removing a repo from removal.skip_repos starts that repo's lease at the scope commit."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    added_at = now - timedelta(days=90)
    last_delivery_at = now - timedelta(hours=2)
    unskipped_at = now - timedelta(minutes=20)

    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        "version: 1\n"
        "removals:\n"
        "  - target: .github/scripts/retired.js\n"
        "    description: Retire helper\n"
        "    skip_repos:\n"
        "      - repo: owner/newly-subject\n"
        "        reason: still importing helper\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "add removal with skip_repos", added_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    manifest.write_text(
        "version: 1\n"
        "removals:\n"
        "  - target: .github/scripts/retired.js\n"
        "    description: Retire helper\n",
        encoding="utf-8",
    )
    _git_commit(
        repo_dir,
        "remove owner/newly-subject from skip_repos",
        unskipped_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )

    deliveries_path = tmp_path / "deliveries.json"
    deliveries_path.write_text(
        json.dumps(
            [{"plan_id": _OLD_PLAN, "created_at": last_delivery_at.strftime("%Y-%m-%dT%H:%M:%SZ")}]
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "report.json"
    args = SimpleNamespace(
        repos="owner/newly-subject,owner/always-subject",
        manifest=str(manifest),
        canaries="unused.json",
        deliveries_json=str(deliveries_path),
        uncovered_clock="",
        report_json=str(report_path),
        summary="",
    )

    monkeypatch.chdir(repo_dir)
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "fetch_remote_tree",
        lambda *_args: (
            {".github/scripts/retired.js": {"type": "blob", "sha": "retired-sha"}},
            None,
        ),
    )

    assert check_consumer_sync_drift.main() == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    states = report["sync_remediation"]["repo_states"]

    newly = states["owner/newly-subject"]
    assert newly["state"] == "pending_delivery"
    assert newly["blocking"] is False
    assert newly["uncovered_since"] == unskipped_at.strftime("%Y-%m-%dT%H:%M:%SZ")

    always = states["owner/always-subject"]
    assert always["state"] == "untracked_drift"
    assert always["blocking"] is True
    assert always["uncovered_since"] == added_at.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_unreadable_remote_blob_matching_pre_header_sha_stays_pending_after_recent_body_change(
    tmp_path: Path,
) -> None:
    """When remote blob text is unavailable, an exact SHA match still skips intermediate header-only commits."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    v1_at = now - timedelta(days=30)
    header_only_at = now - timedelta(hours=160)
    recent_body_at = now - timedelta(minutes=20)

    src = repo_dir / "scripts" / "helper.py"
    src.parent.mkdir(parents=True)
    v1_content = "# Header v1\nvalue = 1\n"
    src.write_text(v1_content, encoding="utf-8")
    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        "version: 1\n"
        "scripts:\n"
        "  - source: scripts/helper.py\n"
        "    description: Helper\n"
        "    include_repos: []\n",
        encoding="utf-8",
    )
    _git_commit(
        repo_dir, "initial v1 with empty include_repos", v1_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    src.write_text("# Header v1 reformatted\nvalue = 1\n", encoding="utf-8")
    manifest.write_text(
        "version: 1\n" "scripts:\n" "  - source: scripts/helper.py\n" "    description: Helper\n",
        encoding="utf-8",
    )
    _git_commit(
        repo_dir, "header-only edit 160h ago", header_only_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    src.write_text("# Header v1 reformatted\nvalue = 2\n", encoding="utf-8")
    _git_commit(repo_dir, "body edit 20m ago", recent_body_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    v1_sha = check_consumer_sync_drift.git_blob_hash(v1_content.encode("utf-8"))
    # Even when remote_text is None (blob fetch failed), exact SHA match to v1 recognizes
    # that the 160h header-only commit did not change comparable_lines, so the lease starts
    # at the 20m body edit.
    item = check_consumer_sync_drift.UndeliveredSourceItem(
        local_file=src,
        remote_target="scripts/helper.py",
        kind="drift",
        entry_target="scripts/helper.py",
        entry_resolved_source="scripts/helper.py",
        entry_is_directory=False,
        remote_sha=v1_sha,
        remote_text=None,
    )
    change_at, change_file = check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [item],
        last_delivered_at=now - timedelta(hours=145),
        manifest_path=manifest,
        repo="owner/repo",
    )
    assert change_at == recent_body_at
    assert change_file == "scripts/helper.py"

    # Historical empty include_repos: [] does not mask an old missing target as newly enrolled.
    missing_item = check_consumer_sync_drift.UndeliveredSourceItem(
        local_file=src,
        remote_target="scripts/helper.py",
        kind="missing",
        entry_target="scripts/helper.py",
        entry_resolved_source="scripts/helper.py",
        entry_is_directory=False,
    )
    missing_at, _missing_file = check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [missing_item],
        last_delivered_at=now - timedelta(hours=145),
        manifest_path=manifest,
        repo="owner/repo",
    )
    assert missing_at == v1_at


def test_uncovered_state_anchor_dict_inputs_and_108h_lease_boundary() -> None:
    """uncovered_state reads change metadata from anchor and enforces the exact 108h boundary."""
    exact_boundary = _ANCHOR_NOW - timedelta(hours=108)
    exact_iso = exact_boundary.strftime("%Y-%m-%dT%H:%M:%SZ")
    at_boundary = check_consumer_sync_drift.uncovered_state(
        {
            "readable": True,
            "current_plan_first_delivered_at": None,
            "last_delivered_at": _ANCHOR_NOW - timedelta(hours=145),
            "oldest_undelivered_change_at": exact_boundary,
            "oldest_undelivered_change_file": "tools/requirements-llm.txt",
        },
        _ANCHOR_NOW,
    )
    assert at_boundary["state"] == "pending_delivery"
    assert at_boundary["blocking"] is False
    assert at_boundary["uncovered_since"] == exact_iso
    assert "tools/requirements-llm.txt" in str(at_boundary["reason"])
    assert exact_iso in str(at_boundary["reason"])

    just_past = _ANCHOR_NOW - timedelta(hours=108, seconds=1)
    just_past_iso = just_past.strftime("%Y-%m-%dT%H:%M:%SZ")
    past_boundary = check_consumer_sync_drift.uncovered_state(
        {
            "readable": True,
            "current_plan_first_delivered_at": None,
            "last_delivered_at": None,
            "oldest_undelivered_change_at": just_past,
            "oldest_undelivered_change_file": "",
        },
        _ANCHOR_NOW,
    )
    assert past_boundary["state"] == "untracked_drift"
    assert past_boundary["blocking"] is True
    assert past_boundary["uncovered_since"] == just_past_iso
    assert just_past_iso in str(past_boundary["reason"])
    assert "exceeded the 108h lease without delivery" in str(past_boundary["reason"])


def test_find_oldest_undelivered_source_change_binary_blob_and_cat_file_failure(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """Binary exact-SHA matches age from the next commit, and git cat-file errors fail closed."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    v1_at = now - timedelta(days=30)
    v2_at = now - timedelta(hours=160)
    v3_at = now - timedelta(minutes=20)

    binary_src = repo_dir / "scripts" / "asset.bin"
    binary_src.parent.mkdir(parents=True)
    v1_bytes = b"\x89PNG\r\n\x1a\n\x00\xffv1"
    binary_src.write_bytes(v1_bytes)
    _git_commit(repo_dir, "binary v1", v1_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    binary_src.write_bytes(b"\x89PNG\r\n\x1a\n\x00\xffv2")
    _git_commit(repo_dir, "binary v2", v2_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    binary_src.write_bytes(b"\x89PNG\r\n\x1a\n\x00\xffv3")
    _git_commit(repo_dir, "binary v3", v3_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    v1_sha = check_consumer_sync_drift.git_blob_hash(v1_bytes)
    binary_item = check_consumer_sync_drift.UndeliveredSourceItem(
        local_file=binary_src,
        remote_target="scripts/asset.bin",
        kind="drift",
        remote_sha=v1_sha,
        remote_text=None,
    )
    change_at, change_file = check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [binary_item],
        last_delivered_at=now - timedelta(hours=145),
        repo="owner/repo",
    )
    assert change_at == v2_at
    assert change_file == "scripts/asset.bin"

    # A git cat-file failure during blob comparison emits a warning and fails closed.
    real_check_output = subprocess.check_output

    def _fail_cat_file(cmd, *args, **kwargs):
        if "cat-file" in cmd:
            raise subprocess.CalledProcessError(128, cmd, stderr=b"fatal: missing blob object\n")
        return real_check_output(cmd, *args, **kwargs)

    monkeypatch.setattr(check_consumer_sync_drift.subprocess, "check_output", _fail_cat_file)
    assert check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [binary_item],
        last_delivered_at=now - timedelta(hours=145),
        repo="owner/repo",
    ) == (None, None)
    out = capsys.readouterr().out
    assert "::warning::Git lookup failed (git cat-file blob)" in out
    assert "fatal: missing blob object" in out


def test_directory_to_file_manifest_entry_preserves_overdue_enrollment(
    tmp_path: Path, monkeypatch
) -> None:
    """Equivalent directory→file manifest rows keep blocking enrollment age."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    old_source_at = now - timedelta(days=30)
    overdue_enroll_at = now - timedelta(hours=160)
    last_delivery_at = now - timedelta(hours=145)
    refactor_at = now - timedelta(minutes=20)

    helper = repo_dir / "scripts" / "lib" / "helper.py"
    helper.parent.mkdir(parents=True)
    helper.write_text("print('helper')\n", encoding="utf-8")
    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("version: 1\nscripts: []\n", encoding="utf-8")
    _git_commit(repo_dir, "seed sources", old_source_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    manifest.write_text(
        "version: 1\n"
        "scripts:\n"
        "  - source: scripts/lib\n"
        "    description: Helper library directory\n"
        "    is_directory: true\n",
        encoding="utf-8",
    )
    _git_commit(
        repo_dir,
        "directory enrollment 160h ago",
        overdue_enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )

    manifest.write_text(
        "version: 1\n"
        "scripts:\n"
        "  - source: scripts/lib/helper.py\n"
        "    description: Helper module\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "refactor to file entry", refactor_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    deliveries_path = tmp_path / "deliveries.json"
    deliveries_path.write_text(
        json.dumps(
            [{"plan_id": _OLD_PLAN, "created_at": last_delivery_at.strftime("%Y-%m-%dT%H:%M:%SZ")}]
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "report.json"
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(manifest),
        canaries="unused.json",
        deliveries_json=str(deliveries_path),
        uncovered_clock="",
        report_json=str(report_path),
        summary="",
    )

    monkeypatch.chdir(repo_dir)
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_remote_tree", lambda *_args: ({}, None))

    assert check_consumer_sync_drift.main() == 1
    state = json.loads(report_path.read_text(encoding="utf-8"))["sync_remediation"]["repo_states"][
        "owner/repo"
    ]
    overdue_iso = overdue_enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert state["state"] == "untracked_drift"
    assert state["blocking"] is True
    assert state["uncovered_since"] == overdue_iso


def test_file_to_directory_manifest_entry_preserves_overdue_enrollment(
    tmp_path: Path, monkeypatch
) -> None:
    """Equivalent file→directory manifest rows keep blocking enrollment age."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    overdue_enroll_at = now - timedelta(hours=160)
    last_delivery_at = now - timedelta(hours=145)
    refactor_at = now - timedelta(minutes=20)

    helper = repo_dir / "scripts" / "lib" / "helper.py"
    helper.parent.mkdir(parents=True)
    helper.write_text("print('helper')\n", encoding="utf-8")
    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        "version: 1\n"
        "scripts:\n"
        "  - source: scripts/lib/helper.py\n"
        "    description: Helper module\n",
        encoding="utf-8",
    )
    _git_commit(
        repo_dir,
        "file enrollment 160h ago",
        overdue_enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )

    manifest.write_text(
        "version: 1\n"
        "scripts:\n"
        "  - source: scripts/lib\n"
        "    description: Helper library directory\n"
        "    is_directory: true\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "refactor to directory entry", refactor_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    deliveries_path = tmp_path / "deliveries.json"
    deliveries_path.write_text(
        json.dumps(
            [{"plan_id": _OLD_PLAN, "created_at": last_delivery_at.strftime("%Y-%m-%dT%H:%M:%SZ")}]
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "report.json"
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(manifest),
        canaries="unused.json",
        deliveries_json=str(deliveries_path),
        uncovered_clock="",
        report_json=str(report_path),
        summary="",
    )

    monkeypatch.chdir(repo_dir)
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_remote_tree", lambda *_args: ({}, None))

    assert check_consumer_sync_drift.main() == 1
    state = json.loads(report_path.read_text(encoding="utf-8"))["sync_remediation"]["repo_states"][
        "owner/repo"
    ]
    overdue_iso = overdue_enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert state["state"] == "untracked_drift"
    assert state["blocking"] is True
    assert state["uncovered_since"] == overdue_iso


def test_new_source_target_pair_starts_enrollment_at_manifest_commit(
    tmp_path: Path, monkeypatch
) -> None:
    """A genuinely new file/target pair starts a new lease at enrollment time."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    old_enroll_at = now - timedelta(hours=160)
    recent_enroll_at = now - timedelta(minutes=20)
    last_delivery_at = now - timedelta(hours=145)

    old_src = repo_dir / "scripts" / "existing.py"
    old_src.parent.mkdir(parents=True)
    old_src.write_text("old\n", encoding="utf-8")
    new_src = repo_dir / "scripts" / "brand_new.py"
    new_src.write_text("new\n", encoding="utf-8")
    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        "version: 1\n"
        "scripts:\n"
        "  - source: scripts/existing.py\n"
        "    description: Old file\n"
        "    include_repos:\n"
        "      - owner/other\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "old enrollment", old_enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    manifest.write_text(
        "version: 1\n"
        "scripts:\n"
        "  - source: scripts/existing.py\n"
        "    description: Old file\n"
        "    include_repos:\n"
        "      - owner/other\n"
        "  - source: scripts/brand_new.py\n"
        "    description: New file\n"
        "    include_repos:\n"
        "      - owner/repo\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "enroll brand-new pair", recent_enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    deliveries_path = tmp_path / "deliveries.json"
    deliveries_path.write_text(
        json.dumps(
            [{"plan_id": _OLD_PLAN, "created_at": last_delivery_at.strftime("%Y-%m-%dT%H:%M:%SZ")}]
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "report.json"
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(manifest),
        canaries="unused.json",
        deliveries_json=str(deliveries_path),
        uncovered_clock="",
        report_json=str(report_path),
        summary="",
    )

    monkeypatch.chdir(repo_dir)
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_remote_tree", lambda *_args: ({}, None))

    check_consumer_sync_drift.main()
    state = json.loads(report_path.read_text(encoding="utf-8"))["sync_remediation"]["repo_states"][
        "owner/repo"
    ]
    recent_iso = recent_enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert state["state"] == "pending_delivery"
    assert state["blocking"] is False
    assert state["uncovered_since"] == recent_iso


@pytest.mark.parametrize(
    ("retarget", "change_age", "previous_target_edited", "shared_baseline", "expected_state"),
    [
        pytest.param(
            True, timedelta(minutes=20), False, False, "pending_delivery", id="recent-retarget"
        ),
        pytest.param(
            False, timedelta(minutes=20), False, False, "pending_delivery", id="recent-target-edit"
        ),
        pytest.param(
            False, timedelta(hours=112), False, False, "untracked_drift", id="overdue-target-edit"
        ),
        pytest.param(
            True,
            timedelta(minutes=20),
            True,
            False,
            "untracked_drift",
            id="retarget-after-overdue-edit",
        ),
        pytest.param(
            True,
            timedelta(minutes=20),
            True,
            True,
            "untracked_drift",
            id="retarget-after-overdue-edit-with-shared-baseline",
        ),
    ],
)
def test_symlink_source_change_starts_delivery_lease(
    tmp_path: Path,
    monkeypatch,
    retarget: bool,
    change_age: timedelta,
    previous_target_edited: bool,
    shared_baseline: bool,
    expected_state: str,
) -> None:
    """Both retargeting a symlink and editing its target can start the lease."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    old_at = now - timedelta(days=30)
    enroll_at = now - timedelta(days=30)
    changed_at = now - change_age
    last_delivery_at = now - timedelta(hours=145)

    impl_a = repo_dir / "implementations" / "a.py"
    impl_b = repo_dir / "implementations" / "b.py"
    impl_a.parent.mkdir(parents=True)
    impl_a.write_text("implementation A\n", encoding="utf-8")
    impl_b.write_text(
        "implementation A\n" if shared_baseline else "implementation B\n", encoding="utf-8"
    )
    link = repo_dir / "scripts" / "canonical.py"
    link.parent.mkdir(parents=True)
    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("version: 1\nscripts: []\n", encoding="utf-8")
    _git_commit(repo_dir, "seed implementations", old_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    os.symlink("../implementations/a.py", link)
    manifest.write_text(
        "version: 1\n"
        "scripts:\n"
        "  - source: scripts/canonical.py\n"
        "    description: Canonical symlinked helper\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "enroll symlink to A", enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    previous_edit_iso = (now - timedelta(hours=112)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if previous_target_edited:
        impl_a.write_text("updated implementation A\n", encoding="utf-8")
        _git_commit(repo_dir, "edit A while it is still linked", previous_edit_iso)

    if shared_baseline:
        impl_b.write_text("implementation B\n", encoding="utf-8")
        unused_target_edit_iso = (now - timedelta(hours=40)).strftime("%Y-%m-%dT%H:%M:%SZ")
        _git_commit(repo_dir, "edit B while A is still linked", unused_target_edit_iso)

    if retarget:
        link.unlink()
        os.symlink("../implementations/b.py", link)
        changed_file = "scripts/canonical.py"
    else:
        impl_a.write_text("updated implementation A\n", encoding="utf-8")
        changed_file = "implementations/a.py"
    changed_iso = changed_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    _git_commit(repo_dir, "change symlinked source", changed_iso)
    if previous_target_edited:
        impl_a.write_text("implementation A\n", encoding="utf-8")
        after_retarget = (now - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
        _git_commit(repo_dir, "restore A after it stopped being linked", after_retarget)
        changed_iso = previous_edit_iso
        changed_file = "implementations/a.py"
    elif expected_state == "untracked_drift":
        impl_a.write_text("updated implementation A again\n", encoding="utf-8")
        recent_iso = (now - timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
        _git_commit(repo_dir, "edit symlink target again", recent_iso)

    deliveries_path = tmp_path / "deliveries.json"
    deliveries_path.write_text(
        json.dumps(
            [{"plan_id": _OLD_PLAN, "created_at": last_delivery_at.strftime("%Y-%m-%dT%H:%M:%SZ")}]
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "report.json"
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(manifest),
        canaries="unused.json",
        deliveries_json=str(deliveries_path),
        uncovered_clock="",
        report_json=str(report_path),
        summary="",
    )

    def _remote_tree(_session, repo: str):
        blob_sha = check_consumer_sync_drift.git_blob_hash(b"implementation A\n")
        return ({"scripts/canonical.py": {"type": "blob", "sha": blob_sha}}, None)

    monkeypatch.chdir(repo_dir)
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_remote_tree", _remote_tree)
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "remote_blob_text",
        lambda *_args: "implementation A\n",
    )

    check_consumer_sync_drift.main()
    state = json.loads(report_path.read_text(encoding="utf-8"))["sync_remediation"]["repo_states"][
        "owner/repo"
    ]
    assert state["state"] == expected_state
    assert state["blocking"] is (expected_state == "untracked_drift")
    assert state["uncovered_since"] == changed_iso
    assert changed_file in state["reason"]
    assert changed_iso in state["reason"]


def test_replacing_source_with_symlink_preserves_overdue_drift(tmp_path: Path) -> None:
    subprocess.run(["git", "-C", str(tmp_path), "init"], check=True, capture_output=True)
    now = _ANCHOR_NOW
    last_delivery = now - timedelta(hours=145)
    overdue_edit = now - timedelta(hours=112)
    source = tmp_path / "canonical.py"
    target = tmp_path / "implementation.py"
    delivered = "delivered implementation\n"
    source.write_text(delivered, encoding="utf-8")
    target.write_text(delivered, encoding="utf-8")
    _git_commit(tmp_path, "seed files", _iso(150))

    source.write_text("overdue source edit\n", encoding="utf-8")
    _git_commit(tmp_path, "edit canonical source", _iso(112))
    target.write_text("current implementation\n", encoding="utf-8")
    _git_commit(tmp_path, "edit unused implementation", _iso(40))
    source.unlink()
    source.symlink_to(target.name)
    replaced_at = now - timedelta(minutes=20)
    _git_commit(tmp_path, "replace regular source with symlink", replaced_at.isoformat())

    change_at, change_file = check_consumer_sync_drift.find_oldest_undelivered_source_change(
        [
            check_consumer_sync_drift.UndeliveredSourceItem(
                local_file=source,
                remote_target=source.name,
                kind="drift",
                remote_text=delivered,
            )
        ],
        last_delivered_at=last_delivery,
    )
    assert (change_at, change_file) == (overdue_edit, source.name)

    state = check_consumer_sync_drift.uncovered_state(
        {"readable": True, "last_delivered_at": last_delivery},
        now,
        oldest_undelivered_change_at=change_at,
        oldest_undelivered_change_file=change_file,
    )
    assert state["state"] == "untracked_drift"
    assert state["blocking"] is True
    assert state["uncovered_since"] == _iso(112)
    assert source.name in str(state["reason"])
    assert _iso(112) in str(state["reason"])


def test_symlink_unmatched_custom_content_anchored_at_enrollment(
    tmp_path: Path, monkeypatch
) -> None:
    """Symlink retargeted to B while consumer has custom content unmatched to any target.

    The symlink was enrolled 160h ago pointing to A, retargeted 20m ago to B.
    Consumer has custom content that doesn't match A or B.
    Expected: state='untracked_drift', blocking=True, anchored at enrollment time.
    """
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    enroll_at = now - timedelta(hours=160)
    retarget_at = now - timedelta(minutes=20)
    last_delivery_at = now - timedelta(hours=145)

    impl_a = repo_dir / "implementations" / "a.py"
    impl_b = repo_dir / "implementations" / "b.py"
    impl_a.parent.mkdir(parents=True)
    impl_a.write_text("implementation A\n", encoding="utf-8")
    impl_b.write_text("implementation B\n", encoding="utf-8")
    link = repo_dir / "scripts" / "canonical.py"
    link.parent.mkdir(parents=True)
    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("version: 1\nscripts: []\n", encoding="utf-8")
    _git_commit(repo_dir, "seed implementations", enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    os.symlink("../implementations/a.py", link)
    manifest.write_text(
        "version: 1\n"
        "scripts:\n"
        "  - source: scripts/canonical.py\n"
        "    description: Canonical symlinked helper\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "enroll symlink to A", enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    link.unlink()
    os.symlink("../implementations/b.py", link)
    _git_commit(repo_dir, "retarget symlink to B", retarget_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    deliveries_path = tmp_path / "deliveries.json"
    deliveries_path.write_text(
        json.dumps(
            [{"plan_id": _OLD_PLAN, "created_at": last_delivery_at.strftime("%Y-%m-%dT%H:%M:%SZ")}]
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "report.json"
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(manifest),
        canaries="unused.json",
        deliveries_json=str(deliveries_path),
        uncovered_clock="",
        report_json=str(report_path),
        summary="",
    )

    def _remote_tree(_session, repo: str):
        custom_content_sha = check_consumer_sync_drift.git_blob_hash(b"custom content\n")
        return ({"scripts/canonical.py": {"type": "blob", "sha": custom_content_sha}}, None)

    monkeypatch.chdir(repo_dir)
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_remote_tree", _remote_tree)
    monkeypatch.setattr(
        check_consumer_sync_drift,
        "remote_blob_text",
        lambda *_args: "custom content\n",
    )

    check_consumer_sync_drift.main()
    state = json.loads(report_path.read_text(encoding="utf-8"))["sync_remediation"]["repo_states"][
        "owner/repo"
    ]
    assert state["state"] == "untracked_drift"
    assert state["blocking"] is True
    assert state["uncovered_since"] == enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_overdue_symlink_missing_stays_blocking_after_retarget(tmp_path: Path, monkeypatch) -> None:
    """Outstanding missing targets stay blocking after a recent symlink retarget."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    old_at = now - timedelta(days=30)
    enroll_at = now - timedelta(hours=160)
    retarget_at = now - timedelta(minutes=20)
    last_delivery_at = now - timedelta(hours=145)

    impl_a = repo_dir / "implementations" / "a.py"
    impl_b = repo_dir / "implementations" / "b.py"
    impl_a.parent.mkdir(parents=True)
    impl_a.write_text("implementation A\n", encoding="utf-8")
    impl_b.write_text("implementation B\n", encoding="utf-8")
    link = repo_dir / "scripts" / "canonical.py"
    link.parent.mkdir(parents=True)
    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("version: 1\nscripts: []\n", encoding="utf-8")
    _git_commit(repo_dir, "seed implementations", old_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    os.symlink("../implementations/a.py", link)
    manifest.write_text(
        "version: 1\n"
        "scripts:\n"
        "  - source: scripts/canonical.py\n"
        "    description: Canonical symlinked helper\n",
        encoding="utf-8",
    )
    _git_commit(repo_dir, "enroll symlink to A", enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    link.unlink()
    os.symlink("../implementations/b.py", link)
    _git_commit(repo_dir, "retarget symlink to B", retarget_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    deliveries_path = tmp_path / "deliveries.json"
    deliveries_path.write_text(
        json.dumps(
            [{"plan_id": _OLD_PLAN, "created_at": last_delivery_at.strftime("%Y-%m-%dT%H:%M:%SZ")}]
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "report.json"
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(manifest),
        canaries="unused.json",
        deliveries_json=str(deliveries_path),
        uncovered_clock="",
        report_json=str(report_path),
        summary="",
    )

    monkeypatch.chdir(repo_dir)
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_remote_tree", lambda *_args: ({}, None))

    assert check_consumer_sync_drift.main() == 1
    state = json.loads(report_path.read_text(encoding="utf-8"))["sync_remediation"]["repo_states"][
        "owner/repo"
    ]
    enroll_iso = enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert state["state"] == "untracked_drift"
    assert state["blocking"] is True
    assert state["uncovered_since"] == enroll_iso


def test_utf16_manifest_snapshots_do_not_abort_report(tmp_path: Path, monkeypatch) -> None:
    """Working and historical UTF-16 manifest encodings parse without aborting main()."""
    repo_dir = tmp_path / "workflows"
    repo_dir.mkdir()
    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)

    now = datetime.now(UTC).replace(microsecond=0)
    enroll_at = now - timedelta(minutes=20)
    last_delivery_at = now - timedelta(hours=145)

    src = repo_dir / "scripts" / "helper.py"
    src.parent.mkdir(parents=True)
    src.write_text("print('helper')\n", encoding="utf-8")
    manifest = repo_dir / ".github" / "sync-manifest.yml"
    manifest.parent.mkdir(parents=True)
    manifest.write_bytes("\ufeffversion: 1\nscripts: []\n".encode("utf-16-le"))
    _git_commit(
        repo_dir, "utf-16 empty manifest", (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    enrolled_manifest = (
        "version: 1\n"
        "scripts:\n"
        "  - source: scripts/helper.py\n"
        "    description: Helper script\n"
    )
    manifest.write_bytes(("\ufeff" + enrolled_manifest).encode("utf-16-le"))
    _git_commit(repo_dir, "utf-16 enroll helper", enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ"))

    manifest.write_text(enrolled_manifest, encoding="utf-8")

    deliveries_path = tmp_path / "deliveries.json"
    deliveries_path.write_text(
        json.dumps(
            [{"plan_id": _OLD_PLAN, "created_at": last_delivery_at.strftime("%Y-%m-%dT%H:%M:%SZ")}]
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "report.json"
    args = SimpleNamespace(
        repos="owner/repo",
        manifest=str(manifest),
        canaries="unused.json",
        deliveries_json=str(deliveries_path),
        uncovered_clock="",
        report_json=str(report_path),
        summary="",
    )

    monkeypatch.chdir(repo_dir)
    monkeypatch.setattr(check_consumer_sync_drift, "parse_args", lambda: args)
    monkeypatch.setattr(check_consumer_sync_drift, "resolve_candidate_repos", lambda *_args: set())
    monkeypatch.setattr(check_consumer_sync_drift, "token_candidates", lambda: [{"token": "x"}])
    monkeypatch.setattr(
        check_consumer_sync_drift, "select_read_token", lambda **_kwargs: (object(), {})
    )
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_open_sync_prs", lambda *_args: ([], None))
    monkeypatch.setattr(check_consumer_sync_drift, "fetch_remote_tree", lambda *_args: ({}, None))

    check_consumer_sync_drift.main()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    state = report["sync_remediation"]["repo_states"]["owner/repo"]
    enroll_iso = enroll_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert state["state"] == "pending_delivery"
    assert state["uncovered_since"] == enroll_iso
