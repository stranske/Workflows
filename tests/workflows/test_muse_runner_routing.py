"""Muse must be wired everywhere Cursor is: runner, registry, keepalive/autofix/followup routing.

Guards Workflows#3918/#3919: a runner nobody dispatches (or a label nobody routes) is inert.
"""

import os
import re
import shlex
import subprocess
import textwrap
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WF = ROOT / ".github/workflows"
TEMPLATE_WF = ROOT / "templates/consumer-repo/.github/workflows"
ROUTED = [
    WF / "agents-keepalive-loop.yml",
    TEMPLATE_WF / "agents-81-gate-followups.yml",
]


def _jobs(path: Path) -> dict:
    return yaml.safe_load(path.read_text())["jobs"]


def test_runner_is_a_callable_workflow_with_the_subscription_secret():
    doc = yaml.safe_load((WF / "reusable-muse-run.yml").read_text())
    on = doc.get("on") or doc[True]
    assert "META_API_KEY" in on["workflow_call"]["secrets"]
    text = (WF / "reusable-muse-run.yml").read_text()
    assert "--yolo" not in text.replace("never --yolo", "").replace("(this is never --yolo", "")
    assert "GITHUB_ENV" not in re.sub(
        r"#.*", "", text.split("Preflight auth")[1].split("Ensure Muse CLI")[0]
    )


def test_registry_entries_match_in_root_and_template():
    for reg in (
        ROOT / ".github/agents/registry.yml",
        ROOT / "templates/consumer-repo/.github/agents/registry.yml",
    ):
        muse = yaml.safe_load(reg.read_text())["agents"]["muse"]
        assert muse["runner_workflow"].endswith("reusable-muse-run.yml")
        assert muse["branch_prefix"] == "muse/issue-"
        assert "META_API_KEY" in muse["required_secrets"]


def test_every_cursor_job_in_routed_workflows_has_a_muse_twin():
    for path in ROUTED:
        jobs = _jobs(path)
        assert "run-cursor" in jobs and "run-muse" in jobs, path.name
        assert "reusable-muse-run.yml" in jobs["run-muse"]["uses"]
        for job in jobs.values():
            needs = job.get("needs") or []
            needs = [needs] if isinstance(needs, str) else needs
            if "run-cursor" in needs:
                assert "run-muse" in needs, (path.name, "needs list lacks run-muse")


def test_cursor_and_muse_reference_counts_stay_in_step():
    for path in ROUTED:
        text = path.read_text()
        # one extra run-cursor reference is the job's own header
        assert text.count("run-muse") >= text.count("run-cursor") - 1, path.name


def test_autofix_loop_has_a_muse_job_and_accepts_the_agent():
    path = WF / "agents-autofix-loop.yml"
    jobs = _jobs(path)
    assert "reusable-muse-run.yml" in jobs["autofix-muse"]["uses"]
    assert jobs["autofix-muse"]["name"] == "Run Muse autofix"
    assert "'muse'" in re.search(r"const supportedAgents = \[(.*?)\];", path.read_text()).group(1)
    assert "autofix-muse" in jobs["record-autofix-completion"]["needs"]


def test_consumer_template_autofix_has_a_muse_job_feeding_metrics():
    jobs = _jobs(TEMPLATE_WF / "agents-81-gate-followups.yml")
    assert "reusable-muse-run.yml" in jobs["autofix-muse"]["uses"]
    assert "autofix-muse" in jobs["metrics"]["needs"]


def test_run_step_refuses_to_exec_after_a_failed_sandbox_or_prompt_guard():
    text = (WF / "reusable-muse-run.yml").read_text()
    assert "MUSE_CLI_OUTCOME: ${{ steps.ensure_muse.outcome }}" in text
    assert "Muse CLI or sandbox setup failed; muse exec was not run" in text
    # The CLI step must have SUCCEEDED (a skipped step is not a probed sandbox) and the guard
    # must not have failed, checked before the `muse exec` invocation.
    guard = (
        'if [ "${GUARD_OUTCOME:-}" = "failure" ] || [ "${MUSE_CLI_OUTCOME:-}" != "success" ]; then'
    )
    assert guard in text
    assert text.index(guard) < text.index('"$MUSE_BIN" exec')
    assert "grep -cvE '^.. agents/.*\\.md$' || true" in text


def _muse_git_identity(step_id: str = "run_muse") -> dict[str, str]:
    steps = _jobs(WF / "reusable-muse-run.yml")["muse"]["steps"]
    return next(step["env"] for step in steps if step.get("id") == step_id)


def test_run_step_sets_a_muse_git_identity():
    env = _muse_git_identity()
    expected = {
        "GIT_AUTHOR_NAME": "muse",
        "GIT_AUTHOR_EMAIL": "muse@users.noreply.github.com",
        "GIT_COMMITTER_NAME": "muse",
        "GIT_COMMITTER_EMAIL": "muse@users.noreply.github.com",
    }
    for variable, value in expected.items():
        assert variable in env, f"Run Muse env is missing {variable}"
        assert "claude" not in env[variable].casefold(), variable
        assert env[variable] == value, variable


def test_commit_step_preserves_the_run_step_git_identity():
    run_env = _muse_git_identity("run_muse")
    commit_env = _muse_git_identity("commit")
    for variable in (
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
    ):
        assert variable in commit_env, f"Commit and push changes env is missing {variable}"
        assert commit_env[variable] == run_env[variable], variable


def test_commit_step_scopes_bot_identity_to_the_direct_commit():
    steps = _jobs(WF / "reusable-muse-run.yml")["muse"]["steps"]
    script = next(step["run"] for step in steps if step.get("id") == "commit")
    # Join shell continuations so command-scoped overrides can span several lines.
    commands = re.sub(r"\\\n\s*", " ", script)
    identity = r"GIT_(?:AUTHOR|COMMITTER)_(?:NAME|EMAIL)"
    for command in commands.splitlines():
        command = command.strip()
        if not command or command.startswith("#"):
            continue
        assert not re.search(r"\bgit\s+config\b.*\buser\.(?:name|email)\b", command), (
            "Commit step must not persist a bot identity in repository config; "
            "scope any bot override to the direct git commit invocation"
        )
        assert not re.search(
            rf"\b(?:export|unset)\s+{identity}\b", command
        ), "Commit step must preserve the Muse environment for later rebase/merge commands"
        if re.search(rf"\b{identity}=", command):
            lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|")
            lexer.whitespace_split = True
            segments = [[]]
            for token in lexer:
                if token and all(char in ";&|" for char in token):
                    segments.append([])
                else:
                    segments[-1].append(token)
            for segment in segments:
                assignments = [token for token in segment if re.match(rf"{identity}=", token)]
                if assignments:
                    prefix = 0
                    while prefix < len(segment) and re.match(rf"{identity}=", segment[prefix]):
                        prefix += 1
                    assert prefix == len(assignments) and segment[prefix : prefix + 2] == [
                        "git",
                        "commit",
                    ], "Only the direct git commit invocation may override Muse identity"


@pytest.mark.parametrize(
    "variable",
    ["GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"],
)
@pytest.mark.parametrize("mutation", ["missing", "claude"])
def test_run_step_git_identity_deliberate_break_and_restore(monkeypatch, variable, mutation):
    jobs = _jobs(WF / "reusable-muse-run.yml")
    step = next(step for step in jobs["muse"]["steps"] if step.get("id") == "run_muse")
    if mutation == "missing":
        del step["env"][variable]
    else:
        step["env"][variable] = "Claude" if variable.endswith("_NAME") else "Claude@example.com"

    # Mutate the parsed step only; the protected workflow stays untouched on disk.
    with monkeypatch.context() as broken:
        broken.setattr(f"{__name__}._jobs", lambda path: jobs)
        with pytest.raises(AssertionError, match=variable):
            test_run_step_sets_a_muse_git_identity()

    # Re-read the real workflow and prove the same named test is green after restoration.
    test_run_step_sets_a_muse_git_identity()


def test_run_step_identity_overrides_a_cli_default_git_identity(tmp_path, monkeypatch):
    # Exercise real Git without launching Muse or accessing any credential store.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)

    def git(*args, step_id=None):
        step_env = env.copy()
        if step_id is not None:
            step_env.update(
                {
                    key: value
                    for key, value in _muse_git_identity(step_id).items()
                    if key.startswith("GIT_")
                }
            )
        return subprocess.run(
            ["git", *args], cwd=tmp_path, env=step_env, check=True, capture_output=True, text=True
        ).stdout.strip()

    git("init", "--initial-branch=main")
    git("config", "user.name", "Claude")
    git("config", "user.email", "noreply@anthropic.com")
    git("config", "commit.gpgsign", "false")
    git("commit", "--allow-empty", "-m", "base")
    git("checkout", "-b", "muse-feature")
    (tmp_path / "feature.txt").write_text("Muse feature\n")
    git("add", "feature.txt")
    git("commit", "-m", "identity probe", step_id="run_muse")
    expected_identity = "muse|muse@users.noreply.github.com|muse|muse@users.noreply.github.com"
    assert git("show", "-s", "--format=%an|%ae|%cn|%ce", "HEAD") == expected_identity
    feature_sha = git("rev-parse", "HEAD")

    # Advance a distinct main file so Git must replay the feature commit without conflicts.
    git("checkout", "main")
    (tmp_path / "main.txt").write_text("Concurrent main update\n")
    git("add", "main.txt")
    git("commit", "-m", "advance main")
    git("checkout", "muse-feature")
    # GitHub step environments are isolated: Run Muse's overrides cannot leak into this rebase.
    git("rebase", "main", step_id="commit")
    assert git("rev-parse", "HEAD") != feature_sha
    git("merge-base", "--is-ancestor", "main", "HEAD")
    assert (tmp_path / "main.txt").read_text() == "Concurrent main update\n"
    assert (tmp_path / "feature.txt").read_text() == "Muse feature\n"
    assert (
        git("show", "-s", "--format=%an|%ae|%cn|%ce", "HEAD") == expected_identity
    ), "Commit and push changes must preserve Muse author AND committer after rebase"

    # Replay the original feature commit again, deleting only the commit step's committer
    # name. Git must preserve the author and committer email but fall back to Claude's name.
    jobs = _jobs(WF / "reusable-muse-run.yml")
    commit_step = next(step for step in jobs["muse"]["steps"] if step.get("id") == "commit")
    del commit_step["env"]["GIT_COMMITTER_NAME"]
    git("reset", "--hard", feature_sha)
    with monkeypatch.context() as broken:
        broken.setattr(f"{__name__}._jobs", lambda path: jobs)
        git("rebase", "main", step_id="commit")
        delivered_identity = git("show", "-s", "--format=%an|%ae|%cn|%ce", "HEAD")
        with pytest.raises(AssertionError, match="delivered Muse identity"):
            assert delivered_identity == expected_identity, "delivered Muse identity changed"
        assert delivered_identity == (
            "muse|muse@users.noreply.github.com|Claude|muse@users.noreply.github.com"
        )

    # Restore by reading the actual workflow again, then force a fresh replay to prove recovery.
    git("reset", "--hard", feature_sha)
    git("rebase", "main", step_id="commit")
    assert git("rev-parse", "HEAD") != feature_sha
    git("merge-base", "--is-ancestor", "main", "HEAD")
    assert git("show", "-s", "--format=%an|%ae|%cn|%ce", "HEAD") == expected_identity


@pytest.mark.parametrize("separator", [";", " && ", "\n"])
def test_bot_identity_assignment_cannot_leak_past_command(monkeypatch, separator):
    jobs = _jobs(WF / "reusable-muse-run.yml")
    step = next(step for step in jobs["muse"]["steps"] if step.get("id") == "commit")
    step["run"] = f'GIT_COMMITTER_NAME=Claude{separator}git commit -m "$commit_message"'
    monkeypatch.setattr(f"{__name__}._jobs", lambda path: jobs)
    with pytest.raises(AssertionError, match="direct git commit"):
        test_commit_step_scopes_bot_identity_to_the_direct_commit()


def test_every_autofix_capable_agent_can_actually_run_autofix():
    """Registry says pr_autofix: true -> the loop must accept the agent and the template must carry its job."""
    registry = yaml.safe_load((ROOT / ".github/agents/registry.yml").read_text())["agents"]
    autofix_agents = sorted(
        k for k, v in registry.items() if (v.get("capabilities") or {}).get("pr_autofix")
    )
    assert autofix_agents == ["claude", "codex", "cursor", "muse"]
    loop = (WF / "agents-autofix-loop.yml").read_text()
    allowed = re.search(r"const supportedAgents = \[(.*?)\];", loop).group(1)
    template_jobs = _jobs(TEMPLATE_WF / "agents-81-gate-followups.yml")
    root_jobs = _jobs(WF / "agents-autofix-loop.yml")
    for agent in autofix_agents:
        assert f"'{agent}'" in allowed, f"{agent} is autofix-capable but the loop rejects it"
        job = "autofix" if agent == "codex" else f"autofix-{agent}"
        assert job in template_jobs, f"consumer template has no {job} job"
        assert job in root_jobs, f"root autofix loop has no {job} job"


def test_no_agent_runner_exports_a_credential_through_github_env():
    """A key written to GITHUB_ENV is visible to every later step, including third-party actions."""
    offenders = {}
    for runner in sorted(WF.glob("reusable-*-run.yml")):
        text = runner.read_text()
        hits = re.findall(
            r'echo\s+"[A-Z0-9_]*(?:API_KEY|TOKEN|AUTH_JSON|SECRET)[A-Z0-9_]*=\$\{?[A-Z0-9_]+\}?"\s*>>\s*"?\$GITHUB_ENV"?',
            text,
        )
        if hits:
            offenders[runner.name] = hits
    assert offenders == {}, offenders
    assert sorted(p.name for p in WF.glob("reusable-*-run.yml")) == [
        "reusable-claude-run.yml",
        "reusable-codex-run.yml",
        "reusable-cursor-run.yml",
        "reusable-gemini-run.yml",
        "reusable-muse-run.yml",
    ]


def _failure_summary_block() -> str:
    text = (ROOT / ".github/workflows/reusable-muse-run.yml").read_text(encoding="utf-8")
    start = text.index('          parse_input="$output_file"\n')
    end = text.index("          PYTHONPATH=", start)
    return textwrap.dedent(text[start:end])


@pytest.mark.parametrize(
    ("status", "stdout_text", "expect_stderr_summary"),
    [(1, "", True), (1, "  \n", True), (1, "partial answer", False), (0, "", False)],
)
def test_silent_failure_is_summarised_from_muse_error_lines(
    tmp_path, status, stdout_text, expect_stderr_summary
):
    """2026-12-10, Trend_Model_Project#6304: a spent Muse window printed its 429 on stderr only, the summary read
    "No output captured", and the completion was classified "failed" instead of "rate_limited"."""
    output_file = tmp_path / "muse-output.md"
    output_file.write_text(stdout_text, encoding="utf-8")
    stderr_file = tmp_path / "muse-stderr.log"
    stderr_file.write_text(
        "muse: workspace root: /home/runner/work/x/x (cwd default)\n"
        "muse: warning: rules file exists, but the workspace is untrusted\n"
        "agent loop failed: model failed: API error 429 [request_id=abc]: Subscription quota exhausted. "
        "Your usage window resets at 2026-12-14T00:00:00Z. (rate_limit_error)\n",
        encoding="utf-8",
    )
    script = (
        f'status={status}\noutput_file="{output_file}"\nSTDERR_FILE="{stderr_file}"\nRUNNER_TEMP="{tmp_path}"\n'
        + _failure_summary_block()
        + 'printf "%s" "$parse_input"\n'
    )
    chosen = subprocess.run(
        ["bash", "-c", script], check=True, capture_output=True, text=True
    ).stdout
    if expect_stderr_summary:
        summary = Path(chosen).read_text(encoding="utf-8")
        assert "Subscription quota exhausted" in summary
        assert "workspace root" not in summary
    else:
        assert chosen == str(output_file)


def _ensure_muse_sandbox_probe_script() -> str:
    steps = _jobs(WF / "reusable-muse-run.yml")["muse"]["steps"]
    step = next(step for step in steps if step.get("id") == "ensure_muse")
    marker = "# Meta's docs: on Linux the CLI needs a working bubblewrap sandbox"
    return step["run"][step["run"].index(marker) :]


def _run_ensure_muse_sandbox_probe(
    tmp_path: Path,
    *,
    bwrap_body: str,
    sysctl_log: Path,
    sysctl_gate: Path | None = None,
) -> subprocess.CompletedProcess:
    bindir = tmp_path / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    (bindir / "bwrap").write_text(bwrap_body, encoding="utf-8")
    (bindir / "bwrap").chmod(0o755)
    gate_touch = f'  touch "{sysctl_gate}"\n' if sysctl_gate is not None else ""
    sudo_body = (
        "#!/bin/sh\n"
        'if [ "$1" = "sysctl" ]; then\n'
        f'  echo sysctl >>"{sysctl_log}"\n'
        f"{gate_touch}"
        "fi\n"
        "exit 0\n"
    )
    (bindir / "sudo").write_text(sudo_body, encoding="utf-8")
    (bindir / "sudo").chmod(0o755)
    output = tmp_path / "github_output"
    env = {
        **os.environ,
        "PATH": str(bindir) + os.pathsep + os.environ.get("PATH", ""),
        "GITHUB_OUTPUT": str(output),
    }
    return subprocess.run(
        ["bash", "-c", "set -euo pipefail\n" + _ensure_muse_sandbox_probe_script()],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )


def test_muse_probe_needs_a_separate_network(tmp_path):
    """Hosted Muse once reported a green job while bwrap could not bring up loopback (Workflows#6486)."""
    sysctl_log = tmp_path / "sysctl_log"
    sysctl_gate = tmp_path / "sysctl_applied"
    needs_net_until_sysctl = """#!/bin/sh
for arg in "$@"; do
  if [ "$arg" = "--unshare-net" ] && [ ! -f SYSCTL_GATE ]; then
    exit 1
  fi
done
exit 0
""".replace("SYSCTL_GATE", str(sysctl_gate))
    result = _run_ensure_muse_sandbox_probe(
        tmp_path,
        bwrap_body=needs_net_until_sysctl,
        sysctl_log=sysctl_log,
        sysctl_gate=sysctl_gate,
    )
    assert result.returncode == 0, result.stderr
    assert sysctl_log.read_text(encoding="utf-8").strip().splitlines() == ["sysctl"]
    output = (tmp_path / "github_output").read_text(encoding="utf-8")
    assert "sandbox-ok=true" in output

    always_fails = tmp_path / "always_fail"
    result = _run_ensure_muse_sandbox_probe(
        always_fails,
        bwrap_body="#!/bin/sh\nexit 1\n",
        sysctl_log=always_fails / "sysctl_log",
    )
    assert result.returncode == 1, result.stderr
    output = (always_fails / "github_output").read_text(encoding="utf-8")
    assert "sandbox-ok=false" in output
