"""Maint 89 corpus trial dispatch helper."""

from __future__ import annotations

import base64
import io
import json
import subprocess
import urllib.request
from urllib.error import HTTPError

import pytest
from tools import dispatch_verifier_corpus_trial as dispatch

_REAL_LOAD_REGISTRY_AT_REF = dispatch.load_registry_at_ref


@pytest.fixture(autouse=True)
def _stable_production_judges(monkeypatch):
    import json

    import tools.verifier_shadow_corpus as corpus

    monkeypatch.setattr(
        corpus,
        "production_judges",
        lambda: [
            {"provider": "openai", "model": "gpt-6.2-sol"},
            {"provider": "anthropic", "model": "claude-sonnet-5-5"},
        ],
    )
    monkeypatch.setattr(
        dispatch,
        "load_registry_at_ref",
        lambda _ref, **_: json.loads(_registry_json()),
    )
    monkeypatch.delenv("GITHUB_SERVER_URL", raising=False)


def _registry_json() -> str:
    return (
        '{"selections": ['
        '{"profile": "verifier-balanced", "provider": "openai", "model_id": "gpt-6.2-sol"},'
        '{"profile": "verifier-balanced", "provider": "anthropic", "model_id": "claude-sonnet-5-5"}'
        "]}"
    )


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
    import json

    monkeypatch.setattr(
        dispatch,
        "load_registry_at_ref",
        lambda _ref, **_: json.loads(_registry_json()),
    )
    with pytest.raises(ValueError, match="already in the production pair"):
        dispatch.validate_corpus_dispatch("anthropic:claude-sonnet-5-5", "orch/issue-6490")


def test_validate_corpus_dispatch_accepts_incumbent_pair(monkeypatch):
    import json

    monkeypatch.setattr(
        dispatch,
        "load_registry_at_ref",
        lambda _ref, **_: json.loads(_registry_json()),
    )
    dispatch.validate_corpus_dispatch("anthropic:claude-sonnet-5-6", "orch/issue-6490")


def test_print_runbook_includes_promotion_step(capsys):
    rc = dispatch.main(
        [
            "--ref",
            "orch/issue-6490",
            "--candidates",
            "anthropic:claude-sonnet-5-6",
            "--repo",
            "github.com/fork-owner/Workflows",
            "--print-runbook",
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "apply_verifier_corpus_registry_promotion.py" in out
    assert "claude-sonnet-5-6" in out
    assert "orch/issue-6490" in out
    assert out.count("--repo github.com/fork-owner/Workflows") == 3


def test_main_skip_preflight_skips_registry_check(monkeypatch):
    monkeypatch.setattr(dispatch.shutil, "which", lambda _name: "/usr/bin/gh")
    monkeypatch.setenv("GITHUB_REPOSITORY", "stranske/Workflows")

    def boom(*_a, **_k):
        raise AssertionError("validate_corpus_dispatch should not run")

    monkeypatch.setattr(dispatch, "validate_corpus_dispatch", boom)
    monkeypatch.setattr(
        dispatch.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a[0], 0),
    )
    rc = dispatch.main(
        [
            "--ref",
            "orch/issue-6490",
            "--candidates",
            "anthropic:claude-sonnet-5-6",
            "--skip-preflight",
        ]
    )
    assert rc == 0


def test_main_value_error_exit(monkeypatch):
    monkeypatch.setattr(dispatch.shutil, "which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(
        dispatch,
        "validate_corpus_dispatch",
        lambda *_a, **_k: (_ for _ in ()).throw(ValueError("bad candidates")),
    )
    rc = dispatch.main(
        ["--ref", "main", "--candidates", "anthropic:claude-sonnet-5-6"],
    )
    assert rc == 2


def test_dispatch_via_api_http_error(monkeypatch):
    def boom(*_a, **_k):
        raise HTTPError("https://api.github.com", 500, "err", {}, None)

    monkeypatch.setattr(dispatch, "post_github_api_no_content", boom)
    rc = dispatch.dispatch_via_github_api(
        repo="stranske/Workflows",
        ref="main",
        inputs={"corpus": "true"},
        token="tok",
        dry_run=False,
    )
    assert rc == 1


def test_openai_runbook_promotion_provider(capsys):
    rc = dispatch.main(
        [
            "--ref",
            "orch/issue-6490",
            "--candidates",
            "openai:gpt-6.3-astra",
            "--print-runbook",
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "--provider openai" in out
    assert "--model-id gpt-6.3-astra" in out


def test_load_registry_at_ref_prefers_github_api(monkeypatch):
    registry = json.loads(_registry_json())
    calls: list[tuple[str, str]] = []

    def fake_request(method: str, path: str, token: str | None = None, **_kw):
        assert method == "GET"
        calls.append((path, token or ""))
        encoded = base64.b64encode(_registry_json().encode()).decode()
        return {"type": "file", "encoding": "base64", "content": encoded}

    monkeypatch.setattr(dispatch, "load_registry_at_ref", _REAL_LOAD_REGISTRY_AT_REF)
    monkeypatch.setattr(dispatch, "request_json_once", fake_request)
    loaded = dispatch.load_registry_at_ref(
        "orch/issue-6490",
        repo="stranske/Workflows",
        token="tok",
    )
    assert loaded == registry
    assert calls[0][0].startswith("/repos/stranske/Workflows/contents/config/model_registry.json")
    assert "ref=orch%2Fissue-6490" in calls[0][0]
    assert calls[0][1] == "tok"


def test_load_registry_at_ref_tokenless_uses_git_fetch(monkeypatch):
    registry = json.loads(_registry_json())
    monkeypatch.setattr(dispatch, "load_registry_at_ref", _REAL_LOAD_REGISTRY_AT_REF)

    def fake_fetch(*, host: str, repo: str, ref: str):
        assert host == "github.com"
        assert repo == "stranske/Workflows"
        assert ref == "main"
        return registry

    monkeypatch.setattr(dispatch, "_load_registry_after_git_fetch", fake_fetch)
    loaded = dispatch.load_registry_at_ref("main", repo="stranske/Workflows", token="")
    assert loaded == registry


def test_load_registry_at_ref_without_repo_uses_git_show(monkeypatch):
    registry = json.loads(_registry_json())
    monkeypatch.setattr(dispatch, "load_registry_at_ref", _REAL_LOAD_REGISTRY_AT_REF)
    monkeypatch.setattr(dispatch, "_load_registry_via_git_show", lambda ref: registry)
    loaded = dispatch.load_registry_at_ref("orch/issue-6490", repo="", token="")
    assert loaded == registry


def test_load_registry_at_ref_repo_api_failure_skips_unverified_git_show(monkeypatch):
    monkeypatch.setattr(dispatch, "load_registry_at_ref", _REAL_LOAD_REGISTRY_AT_REF)

    def fail_show(_ref: str):
        raise AssertionError("unverified local git show must not run when repo is set")

    monkeypatch.setattr(dispatch, "_load_registry_via_git_show", fail_show)

    def boom(*_a, **_k):
        raise HTTPError("https://api.github.com/", 404, "missing", hdrs=None, fp=None)

    monkeypatch.setattr(dispatch, "request_json_once", boom)
    with pytest.raises(ValueError, match=r"^cannot load") as excinfo:
        dispatch.load_registry_at_ref("main", repo="stranske/Workflows", token="tok")
    message = str(excinfo.value)
    assert "GitHub API" in message


def test_load_registry_at_ref_repo_fetch_failure_raises_cannot_load(monkeypatch):
    monkeypatch.setattr(dispatch, "load_registry_at_ref", _REAL_LOAD_REGISTRY_AT_REF)

    def fail_fetch(*, host: str, repo: str, ref: str):
        raise ValueError(f"git fetch origin {ref!r} failed: nope")

    monkeypatch.setattr(dispatch, "_load_registry_after_git_fetch", fail_fetch)
    with pytest.raises(ValueError, match=r"^cannot load") as excinfo:
        dispatch.load_registry_at_ref("main", repo="stranske/Workflows", token="")
    assert "git fetch origin 'main' failed: nope" in str(excinfo.value)


def test_load_registry_at_ref_local_git_show_failure_raises_cannot_load(monkeypatch):
    monkeypatch.setattr(dispatch, "load_registry_at_ref", _REAL_LOAD_REGISTRY_AT_REF)

    def fail_show(_ref: str):
        raise ValueError("git show failed locally")

    monkeypatch.setattr(dispatch, "_load_registry_via_git_show", fail_show)
    with pytest.raises(ValueError, match=r"^cannot load") as excinfo:
        dispatch.load_registry_at_ref("main", repo="", token="")
    assert "git show failed locally" in str(excinfo.value)


def test_parse_origin_owner_repo_accepts_https_and_ssh():
    assert dispatch._parse_origin_owner_repo("https://github.com/stranske/Workflows.git") == (
        "github.com",
        "stranske",
        "workflows",
    )
    assert dispatch._parse_origin_owner_repo("git@github.com:stranske/Workflows.git") == (
        "github.com",
        "stranske",
        "workflows",
    )


def test_local_origin_matches_repo_rejects_non_github_host(monkeypatch):
    monkeypatch.setattr(
        dispatch.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0],
            0,
            "https://gitlab.com/stranske/Workflows.git",
            "",
        ),
    )
    assert dispatch._local_origin_matches_repo("stranske/Workflows") is False


def test_local_origin_matches_repo_rejects_substring_collision(monkeypatch):
    monkeypatch.setattr(
        dispatch.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0],
            0,
            "https://github.com/acme-mirror/Workflows-tools.git",
            "",
        ),
    )
    assert dispatch._local_origin_matches_repo("acme/Workflows") is False


def test_load_registry_from_github_api_rejects_non_file(monkeypatch):
    monkeypatch.setattr(dispatch, "load_registry_at_ref", _REAL_LOAD_REGISTRY_AT_REF)
    monkeypatch.setattr(
        dispatch,
        "request_json_once",
        lambda *_a, **_k: {"type": "dir", "encoding": "base64", "content": ""},
    )
    with pytest.raises(ValueError, match="not a file"):
        dispatch.load_registry_from_github_api(
            repo="stranske/Workflows",
            ref="main",
            token="tok",
        )


def test_validate_corpus_dispatch_uses_remote_registry(monkeypatch):
    import json as json_mod

    seen: dict[str, str] = {}

    def fake_load_ref(ref: str, *, repo: str = "", token: str = "", host: str):
        seen["ref"] = ref
        seen["repo"] = repo
        seen["token"] = token
        seen["host"] = host
        return json_mod.loads(_registry_json())

    monkeypatch.setattr(dispatch, "load_registry_at_ref", fake_load_ref)
    dispatch.validate_corpus_dispatch(
        "anthropic:claude-sonnet-5-6",
        "orch/issue-6490",
        repo="stranske/Workflows",
        token="gh",
    )
    assert seen == {
        "ref": "orch/issue-6490",
        "repo": "stranske/Workflows",
        "token": "gh",
        "host": "github.com",
    }


def test_main_preflight_passes_dispatch_repo(monkeypatch):
    seen: dict[str, str] = {}

    def capture(candidates: str, ref: str, *, repo: str = "", token: str = "", host: str):
        seen["candidates"] = candidates
        seen["ref"] = ref
        seen["repo"] = repo
        seen["token"] = token
        seen["host"] = host

    monkeypatch.setattr(dispatch, "validate_corpus_dispatch", capture)
    monkeypatch.setattr(dispatch.shutil, "which", lambda _name: None)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_REPOSITORY", "stranske/Workflows")
    monkeypatch.setattr(dispatch, "dispatch_via_github_api", lambda **_kw: 0)
    rc = dispatch.main(
        [
            "--ref",
            "orch/issue-6490",
            "--candidates",
            "anthropic:claude-sonnet-5-6",
            "--via-api",
        ]
    )
    assert rc == 0
    assert seen["repo"] == "stranske/Workflows"
    assert seen["token"] == "tok"
    assert seen["host"] == "github.com"


def test_main_invokes_gh(monkeypatch):
    calls: list[list[str]] = []

    def fake_run(cmd, check=False):  # noqa: ARG001
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setenv("GITHUB_REPOSITORY", "stranske/Workflows")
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


def test_main_gh_without_env_repo_validates_remote_origin_not_stale_local_git_show(
    monkeypatch, capsys
):
    """Default gh path must not validate a stale local branch when GITHUB_REPOSITORY is unset."""
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    monkeypatch.delenv("GH_REPO", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(dispatch, "load_registry_at_ref", _REAL_LOAD_REGISTRY_AT_REF)
    monkeypatch.setattr(dispatch.shutil, "which", lambda _name: "/usr/bin/gh")

    stale_local = json.loads(_registry_json())
    remote_promoted = {
        "selections": [
            {"profile": "verifier-balanced", "provider": "openai", "model_id": "gpt-6.2-sol"},
            {
                "profile": "verifier-balanced",
                "provider": "anthropic",
                "model_id": "claude-sonnet-5-6",
            },
        ]
    }
    monkeypatch.setattr(dispatch, "_load_registry_via_git_show", lambda _ref, **_k: stale_local)

    fetch_calls: list[tuple[str, str, str]] = []

    def fake_fetch(*, host: str, repo: str, ref: str):
        fetch_calls.append((host, repo, ref))
        return remote_promoted

    monkeypatch.setattr(dispatch, "_load_registry_after_git_fetch", fake_fetch)

    gh_calls: list[list[str]] = []

    def fake_run(cmd, *args, **kwargs):  # noqa: ARG001
        if cmd[:3] == ["git", "remote", "get-url"]:
            return subprocess.CompletedProcess(
                cmd, 0, "https://github.com/stranske/Workflows.git\n", ""
            )
        gh_calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)

    rc = dispatch.main(
        [
            "--ref",
            "main",
            "--candidates",
            "anthropic:claude-sonnet-5-6",
        ]
    )
    assert rc == 2
    assert fetch_calls == [("github.com", "stranske/Workflows", "main")]
    assert gh_calls == []
    assert "already in the production pair" in capsys.readouterr().err


def test_main_gh_passes_explicit_repo_flag_to_gh(monkeypatch):
    """When --repo is supplied on the gh path, gh must dispatch to that same repository."""
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    monkeypatch.delenv("GH_REPO", raising=False)
    monkeypatch.setattr(dispatch.shutil, "which", lambda _name: "/usr/bin/gh")

    preflight_seen: dict[str, str] = {}

    def capture_preflight(candidates: str, ref: str, *, repo: str = "", token: str = "", host: str):
        preflight_seen["candidates"] = candidates
        preflight_seen["ref"] = ref
        preflight_seen["repo"] = repo
        preflight_seen["token"] = token
        preflight_seen["host"] = host

    monkeypatch.setattr(dispatch, "validate_corpus_dispatch", capture_preflight)

    gh_calls: list[list[str]] = []

    def fake_run(cmd, check=False):  # noqa: ARG001
        gh_calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)

    rc = dispatch.main(
        [
            "--ref",
            "main",
            "--candidates",
            "anthropic:claude-sonnet-5-6",
            "--repo",
            "fork-owner/Workflows",
        ]
    )
    assert rc == 0
    assert preflight_seen["repo"] == "fork-owner/Workflows"
    assert preflight_seen["host"] == "github.com"
    assert len(gh_calls) == 1
    cmd = gh_calls[0]
    assert "--repo" in cmd
    assert cmd[cmd.index("--repo") + 1] == "github.com/fork-owner/Workflows"


def test_main_gh_fails_closed_when_target_repo_unresolvable(monkeypatch, capsys):
    """Without --repo, env repo, or GitHub origin, preflight must fail closed instead of local git show."""
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    monkeypatch.delenv("GH_REPO", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(dispatch, "load_registry_at_ref", _REAL_LOAD_REGISTRY_AT_REF)
    monkeypatch.setattr(dispatch.shutil, "which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(
        dispatch,
        "_load_registry_via_git_show",
        lambda *_a, **_k: json.loads(_registry_json()),
    )

    gh_calls: list[list[str]] = []

    def fake_run(cmd, *args, **kwargs):  # noqa: ARG001
        if cmd[:3] == ["git", "remote", "get-url"]:
            return subprocess.CompletedProcess(cmd, 1, "", "fatal: No such remote 'origin'")
        gh_calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)

    rc = dispatch.main(
        [
            "--ref",
            "main",
            "--candidates",
            "anthropic:claude-sonnet-5-6",
        ]
    )
    assert rc == 2
    assert gh_calls == []
    assert "target GitHub repository" in capsys.readouterr().err


def test_main_gh_honors_gh_repo_env_for_both_preflight_and_dispatch(monkeypatch):
    """GH_REPO must align both preflight registry validation and gh workflow run --repo."""
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    monkeypatch.setenv("GH_REPO", "other-owner/Workflows")
    monkeypatch.setattr(dispatch.shutil, "which", lambda _name: "/usr/bin/gh")

    preflight_seen: dict[str, str] = {}

    def capture_preflight(candidates: str, ref: str, *, repo: str = "", token: str = "", host: str):
        preflight_seen["repo"] = repo
        preflight_seen["host"] = host

    monkeypatch.setattr(dispatch, "validate_corpus_dispatch", capture_preflight)

    gh_calls: list[list[str]] = []

    def fake_run(cmd, check=False):  # noqa: ARG001
        gh_calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)

    rc = dispatch.main(
        [
            "--ref",
            "main",
            "--candidates",
            "anthropic:claude-sonnet-5-6",
        ]
    )
    assert rc == 0
    assert preflight_seen["repo"] == "other-owner/Workflows"
    assert preflight_seen["host"] == "github.com"
    assert "--repo" in gh_calls[0]
    assert gh_calls[0][gh_calls[0].index("--repo") + 1] == "github.com/other-owner/Workflows"


def test_load_registry_at_ref_rejects_malformed_repo_without_local_fallback(monkeypatch):
    monkeypatch.setattr(dispatch, "load_registry_at_ref", _REAL_LOAD_REGISTRY_AT_REF)

    def fail_show(_ref: str):
        raise AssertionError("local git show must not run for malformed repo")

    monkeypatch.setattr(dispatch, "_load_registry_via_git_show", fail_show)
    with pytest.raises(ValueError, match="repo must be owner/name"):
        dispatch.load_registry_at_ref("main", repo="invalid-repo", token="")


def test_main_gh_pins_preflight_host_despite_conflicting_gh_host(monkeypatch):
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GH_HOST", "github.example.com")
    monkeypatch.setenv("GH_TOKEN", "tok")
    monkeypatch.setattr(dispatch.shutil, "which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(dispatch, "load_registry_at_ref", _REAL_LOAD_REGISTRY_AT_REF)
    calls = []

    def request(req, *, timeout):
        assert timeout > 0
        calls.append((req.method, req.full_url, req.get_header("Authorization")))
        encoded = base64.b64encode(_registry_json().encode()).decode()
        payload = {"type": "file", "encoding": "base64", "content": encoded}
        return io.BytesIO(json.dumps(payload).encode())

    def run(cmd, *, check):
        assert check is False
        calls.append((cmd[0], cmd[cmd.index("--repo") + 1]))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(urllib.request, "urlopen", request)
    monkeypatch.setattr(dispatch.subprocess, "run", run)

    assert (
        dispatch.main(
            [
                "--ref",
                "main",
                "--candidates",
                "anthropic:claude-sonnet-5-6",
                "--repo",
                "github.com/fork-owner/Workflows",
            ]
        )
        == 0
    )
    assert calls == [
        (
            "GET",
            "https://api.github.com/repos/fork-owner/Workflows/contents/config/model_registry.json?ref=main",
            "Bearer tok",
        ),
        ("gh", "github.com/fork-owner/Workflows"),
    ]


@pytest.mark.parametrize(
    ("origin", "expected_rc"),
    [
        ("https://github.example.com/fork-owner/Workflows.git", 0),
        ("https://github.com/fork-owner/Workflows.git", 2),
        ("https://github.example.com:8443/fork-owner/Workflows.git", 2),
    ],
)
def test_main_gh_enterprise_requires_matching_origin(monkeypatch, capsys, origin, expected_rc):
    monkeypatch.setenv("GH_HOST", "github.com")
    monkeypatch.setenv("GH_TOKEN", "public-token")
    monkeypatch.setenv("GITHUB_REPOSITORY", "stranske/Workflows")
    monkeypatch.setattr(dispatch.shutil, "which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(dispatch, "load_registry_at_ref", _REAL_LOAD_REGISTRY_AT_REF)
    calls = []

    def fail_request(*_args, **_kwargs):
        pytest.fail("enterprise preflight must not call the public REST API")

    def run(cmd, **_kwargs):
        calls.append(cmd)
        if cmd[:4] == ["git", "remote", "get-url", "origin"]:
            return subprocess.CompletedProcess(cmd, 0, origin)
        if cmd[:2] == ["git", "show"]:
            return subprocess.CompletedProcess(cmd, 0, _registry_json())
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(dispatch, "request_json_once", fail_request)
    monkeypatch.setattr(dispatch.subprocess, "run", run)

    assert (
        dispatch.main(
            [
                "--ref",
                "main",
                "--candidates",
                "anthropic:claude-sonnet-5-6",
                "--repo",
                "github.example.com/fork-owner/Workflows",
            ]
        )
        == expected_rc
    )
    assert calls[0] == ["git", "remote", "get-url", "origin"]
    if expected_rc == 0:
        assert calls[1:3] == [
            ["git", "fetch", "--quiet", "origin", "main"],
            ["git", "show", "FETCH_HEAD:config/model_registry.json"],
        ]
        assert len(calls) == 4
        cmd = calls[3]
        assert cmd[0] == "gh"
        assert cmd[cmd.index("--repo") + 1] == "github.example.com/fork-owner/Workflows"
    else:
        assert len(calls) == 1
        assert "local origin does not match dispatch repo" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("repo", "options", "gh_path", "message"),
    [
        ("github.com//Workflows", [], "/usr/bin/gh", "repo must be owner/name or host/owner/name"),
        (
            "github.example.com/fork-owner/Workflows",
            ["--via-api"],
            "/usr/bin/gh",
            "--via-api only supports github.com",
        ),
        (
            "github.example.com/fork-owner/Workflows",
            [],
            None,
            "--via-api only supports github.com",
        ),
    ],
)
def test_main_rejects_unsupported_target_before_network(
    monkeypatch, capsys, repo, options, gh_path, message
):
    monkeypatch.setenv("GH_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_REPOSITORY", "stranske/Workflows")
    monkeypatch.setattr(dispatch.shutil, "which", lambda _name: gh_path)
    monkeypatch.setattr(dispatch, "load_registry_at_ref", _REAL_LOAD_REGISTRY_AT_REF)

    def fail_request(*_args, **_kwargs):
        pytest.fail("unsupported target must be rejected before any API request or subprocess")

    monkeypatch.setattr(dispatch, "request_json_once", fail_request)
    monkeypatch.setattr(dispatch, "post_github_api_no_content", fail_request)
    monkeypatch.setattr(dispatch.subprocess, "run", fail_request)

    assert (
        dispatch.main(
            [
                "--ref",
                "main",
                "--candidates",
                "anthropic:claude-sonnet-5-6",
                "--repo",
                repo,
                *options,
            ]
        )
        == 2
    )
    assert message in capsys.readouterr().err
