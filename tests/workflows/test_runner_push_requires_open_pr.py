"""Hosted agent runners must refuse to push after the target PR closes (#6555)."""

from __future__ import annotations

import json
import os
import subprocess
import urllib.error
from pathlib import Path

import pytest
import yaml
from scripts import push_agent_changes as pac

ROOT = Path(__file__).resolve().parents[2]
RUNNER_WORKFLOWS = sorted(ROOT.glob(".github/workflows/reusable-*-run.yml"))
OPEN_CHECK_MARKERS = (
    "check-target-pr",
    ".rest.pulls.get(",
    "assert_open_target_pr_for_push",
    "assert-open-target-pr",
)
PUSH_GUARD_CURSOR = "steps.target_pr.outputs.push_allowed == 'true'"
PUSH_GUARD = "steps.target_pr.outputs.push-allowed == 'true'"


def _push_guard(path: Path) -> str:
    if path.name == "reusable-cursor-run.yml":
        return PUSH_GUARD_CURSOR
    return PUSH_GUARD


def _workflow_steps(path: Path) -> list[dict]:
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    return next(iter(workflow["jobs"].values()))["steps"]


def _pushes(step: dict) -> bool:
    run = step.get("run", "")
    return any(
        token in run
        for token in (
            "git push ",
            "push_agent_changes.py push",
            "push_agent_changes.py publish",
        )
    )


def _step_blob(step: dict) -> str:
    return json.dumps(step)


def test_every_hosted_runner_checks_open_state_before_push() -> None:
    assert len(RUNNER_WORKFLOWS) >= 5
    for path in RUNNER_WORKFLOWS:
        steps = _workflow_steps(path)
        ids = [step.get("id") for step in steps]
        assert "target_pr" in ids, f"missing target_pr step in {path.name}"
        target_index = ids.index("target_pr")
        blob = _step_blob(steps[target_index])
        assert any(marker in blob for marker in OPEN_CHECK_MARKERS), path.name
        assert "preserve_blocked" in ids, path.name
        pushing = [index for index, step in enumerate(steps) if _pushes(step)]
        assert ids.index("commit") in pushing, path.name
        for index in pushing:
            step = steps[index]
            if path.name == "reusable-codex-run.yml" and step.get("id") != "commit":
                # The publisher and the pre-timeout watchdog run before the check step; the
                # publisher they share asks for the state itself, in every mode.
                continue
            assert index > target_index, f"{path.name}: {step.get('name')} runs before the check"
            assert _push_guard(path) in step.get("if", ""), f"{path.name}: {step.get('name')}"


def test_codex_publisher_checks_the_state_before_its_direct_push() -> None:
    text = (ROOT / ".github/workflows/reusable-codex-run.yml").read_text(encoding="utf-8")
    direct = text[text.index('if [ "$mode" != keepalive ]') :]
    assert direct.index("assert-open-target-pr") < direct.index("git push ")


def test_runners_ask_receivers_for_no_issue_permission() -> None:
    """A called workflow may not ask for more than its caller grants, or GitHub starts no run.

    Receivers call these files at ``main``, and their own copies grant ``issues`` to the Cursor
    runner only. The notice on the source issue is posted with the push token instead.
    """
    for path in RUNNER_WORKFLOWS:
        if path.name == "reusable-cursor-run.yml":
            continue
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        scopes = [workflow, *workflow["jobs"].values()]
        for scope in scopes:
            assert "issues" not in (scope.get("permissions") or {}), path.name


def test_notice_is_posted_with_the_push_token(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    monkeypatch.setattr(pac, "_extract_issue_number_from_pull", lambda _pull: 5)

    def fake_gh(token: str, *_args: str, stdin: str | None = None) -> str:
        seen.append(token)
        return ""

    monkeypatch.setattr(pac, "_gh_with_token", fake_gh)
    pac.notify_blocked_delivery("o/r", {}, token="push-token", body="b", marker="m")
    assert seen == ["push-token", "push-token"]


def _init_repo(path: Path) -> str:
    subprocess.check_call(["git", "init", "-q"], cwd=path)
    subprocess.check_call(["git", "config", "user.name", "fixture"], cwd=path)
    subprocess.check_call(["git", "config", "user.email", "fixture@example.invalid"], cwd=path)
    subprocess.check_call(["git", "config", "commit.gpgsign", "false"], cwd=path)
    subprocess.check_call(
        ["git", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "base", "--allow-empty"],
        cwd=path,
    )
    start = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=path, text=True).strip()
    subprocess.check_call(
        ["git", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "agent", "--allow-empty"],
        cwd=path,
    )
    return start


def test_replay_merged_pr_skips_push_and_preserves_artifact(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    start = _init_repo(repo)
    output = tmp_path / "github_output"
    output.write_text("", encoding="utf-8")
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    closed = {"state": "closed", "merged": True, "body": "Closes #6555"}

    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("PUSH_TOKEN", "test-token")
    monkeypatch.setenv("RUNNER_TEMP", str(runner_temp))
    monkeypatch.chdir(repo)
    monkeypatch.setattr(pac, "notify_blocked_delivery", lambda *args, **kwargs: None)
    monkeypatch.setattr(pac, "lookup_target_pull", lambda *args, **kwargs: closed)

    status = pac.main(
        [
            "check-target-pr",
            "--repo",
            "stranske/Workflows",
            "--pr-number",
            "42",
            "--start-sha",
            start,
            "--recovery-artifact",
            "gemini-blocked-delivery-9-1",
            "--marker-prefix",
            "gemini-target-closed",
        ]
    )
    assert status == 0
    assert "push-allowed=false" in output.read_text(encoding="utf-8")
    preserve = ROOT / "scripts/runner_lib/preserve_blocked_delivery.sh"
    subprocess.run(
        ["bash", str(preserve)],
        cwd=repo,
        env={
            **os.environ,
            "START_SHA": start,
            "RECOVERY_ARTIFACT": "gemini-blocked-delivery-9-1",
            "BLOCKED_DELIVERY_DIR": "gemini-blocked-delivery",
            "GITHUB_OUTPUT": str(tmp_path / "preserve_out"),
            "RUNNER_TEMP": str(runner_temp),
        },
        check=True,
        capture_output=True,
        text=True,
    )
    bundle = runner_temp / "gemini-blocked-delivery" / "commits.bundle"
    assert bundle.is_file()


def test_preserved_delivery_restores_every_kind_of_work(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(cwd: Path, *args: str) -> str:
        command = ["git", "-c", "core.hooksPath=/dev/null", *args]
        return subprocess.check_output(command, cwd=cwd, text=True)

    git(repo, "init", "-q", "-b", "main")
    for key, value in (("user.name", "a"), ("user.email", "a@example.invalid")):
        git(repo, "config", key, value)
    for name in ("committed.txt", "staged.txt", "unstaged.txt"):
        (repo / name).write_text("base\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    start = git(repo, "rev-parse", "HEAD").strip()
    restored = tmp_path / "restored"
    git(tmp_path, "clone", "-q", str(repo), str(restored))

    (repo / "committed.txt").write_text("committed\n", encoding="utf-8")
    git(repo, "commit", "-qam", "agent")
    (repo / "staged.txt").write_text("staged\n", encoding="utf-8")
    (repo / "staged.bin").write_bytes(bytes(range(256)))
    git(repo, "add", "staged.txt", "staged.bin")
    (repo / "unstaged.txt").write_text("unstaged\n", encoding="utf-8")
    (repo / "new dir").mkdir()
    (repo / "new dir/untracked file.bin").write_bytes(b"\x00\xff\n")

    subprocess.run(
        ["bash", str(ROOT / "scripts/runner_lib/preserve_blocked_delivery.sh")],
        cwd=repo,
        env={
            **os.environ,
            "START_SHA": start,
            "RECOVERY_ARTIFACT": "blocked-1-1",
            "GITHUB_OUTPUT": str(tmp_path / "out"),
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
            "RUNNER_TEMP": str(tmp_path),
        },
        check=True,
        capture_output=True,
    )

    saved = tmp_path / "blocked-delivery"
    git(restored, "fetch", "-q", str(saved / "commits.bundle"), "HEAD")
    git(restored, "reset", "-q", "--hard", "FETCH_HEAD")
    git(restored, "apply", "--index", str(saved / "staged.patch"))
    git(restored, "apply", str(saved / "unstaged.patch"))
    subprocess.run(["tar", "-xzf", str(saved / "untracked.tar.gz")], cwd=restored, check=True)

    def contents(root: Path) -> dict[str, bytes]:
        files = (path for path in root.rglob("*") if path.is_file())
        return {
            str(path.relative_to(root)): path.read_bytes()
            for path in files
            if ".git" not in path.relative_to(root).parts
        }

    assert contents(restored) == contents(repo)
    assert git(restored, "write-tree") == git(repo, "write-tree")
    assert git(restored, "status", "--porcelain") == git(repo, "status", "--porcelain")


def test_replay_open_pr_pushes_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    remote = tmp_path / "remote.git"
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    subprocess.check_call(["git", "config", "user.email", "a@b.c"], cwd=work)
    subprocess.check_call(["git", "config", "user.name", "a"], cwd=work)
    subprocess.check_call(["git", "commit", "-qm", "base", "--allow-empty"], cwd=work)
    subprocess.check_call(["git", "push", "-q", str(remote), "HEAD:refs/heads/main"], cwd=work)
    subprocess.check_call(["git", "commit", "-qm", "agent", "--allow-empty"], cwd=work)
    output = tmp_path / "github_output"
    output.write_text("", encoding="utf-8")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("PUSH_TOKEN", "token")
    monkeypatch.chdir(work)
    monkeypatch.setattr(
        pac,
        "lookup_target_pull",
        lambda *args, **kwargs: {"state": "open", "body": "Closes #1"},
    )
    assert (
        pac.main(
            [
                "check-target-pr",
                "--repo",
                "stranske/Workflows",
                "--pr-number",
                "7",
            ]
        )
        == 0
    )
    assert "push-allowed=true" in output.read_text(encoding="utf-8")
    patch = tmp_path / "patch"
    pushes = 0
    real_push = pac.push_once

    def counted_push(remote: str, branch: str) -> tuple[bool, str]:
        nonlocal pushes
        pushes += 1
        return real_push(remote, branch)

    monkeypatch.setattr(pac, "push_once", counted_push)
    assert pac.push_agent_changes(str(remote), "main", patch, attempts=1, sleep_seconds=0.0) == 0
    assert pushes == 1


def test_replay_rate_limited_lookup_withholds_push(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "github_output"
    output.write_text("", encoding="utf-8")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("PUSH_TOKEN", "token")
    monkeypatch.chdir(tmp_path)

    def fail_lookup(*_args, **_kwargs):
        raise pac.PushError("rate limited")

    monkeypatch.setattr(pac, "lookup_target_pull", fail_lookup)
    assert (
        pac.main(
            [
                "check-target-pr",
                "--repo",
                "stranske/Workflows",
                "--pr-number",
                "42",
            ]
        )
        == 1
    )
    assert "push-allowed=false" in output.read_text(encoding="utf-8")


def test_lookup_target_pull_retries_transient_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"count": 0}

    def fake_request(_method, _path, _token):
        calls["count"] += 1
        if calls["count"] == 1:
            raise urllib.error.HTTPError("url", 502, "bad", hdrs=None, fp=None)
        return {"state": "open", "body": ""}

    monkeypatch.setattr(pac, "request_json_once", fake_request)
    pull = pac.lookup_target_pull("o/r", 1, "tok", attempts=2, delay_ms=0)
    assert pull["state"] == "open"
    assert calls["count"] == 2
