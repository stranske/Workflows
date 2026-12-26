"""Guard the source/template delivery boundary for single-use authority claims."""

import hashlib
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml
from scripts.runner_lib import core as runner_core

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "templates/consumer-repo"


def _multiline_shell_commands(script: str, prefix: str) -> list[str]:
    """Return backslash-continued shell commands beginning with ``prefix``."""
    lines = script.splitlines()
    commands: list[str] = []
    for index, line in enumerate(lines):
        if line.strip() != f"{prefix} \\":
            continue
        command = [line.strip()]
        while command[-1].endswith("\\"):
            index += 1
            command.append(lines[index].strip())
        commands.append("\n".join(command))
    return commands


def _run_debounce_with_failed_reservation(
    script: str, tmp_path: Path, *, signed_authority: bool
) -> subprocess.CompletedProcess[str]:
    """Run a parsed debounce script with verification controlled and reservation denied."""
    bin_dir = tmp_path / ("signed-bin" if signed_authority else "ordinary-bin")
    bin_dir.mkdir(parents=True)
    node = bin_dir / "node"
    node.write_text(f"#!/bin/sh\nexit {0 if signed_authority else 1}\n")
    node.chmod(0o755)
    python = bin_dir / "python"
    python.write_text("#!/bin/sh\nexit 23\n")
    python.chmod(0o755)
    output = tmp_path / ("signed-output" if signed_authority else "ordinary-output")

    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "GITHUB_OUTPUT": str(output),
        "GITHUB_REPOSITORY": "owner/repo",
        "PR_NUMBER": "42",
        "HEAD_SHA": "exact-head",
        "PROVIDER": "codex",
        "TASK_PROGRESS_BEFORE": "1/2",
        "AUTHORITY_CHALLENGE_FINGERPRINT": "boundary",
        "AUTHORITY_CHALLENGE_CLAIM": "signed" if signed_authority else "",
        "RAW_AUTHORITY_CHALLENGE_CLAIM": "",
        "AUTHORITY_CHALLENGE_SIGNING_KEY": "redacted-test-key",
    }
    result = subprocess.run(
        ["bash", "-c", script],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert not output.exists() or output.read_text() == ""
    return result


def test_authority_helpers_are_manifested_and_byte_aligned() -> None:
    manifest = yaml.safe_load((ROOT / ".github/sync-manifest.yml").read_text())
    sources = {entry["source"] for entry in manifest["scripts"]}
    for name in (
        "keepalive_authority_state.js",
        "keepalive_challenge_due.js",
        "keepalive_loop.js",
        "keepalive_worker_evidence.js",
        "keepalive_state.js",
    ):
        source = Path(".github/scripts") / name
        assert source.as_posix() in sources
        source_bytes = (ROOT / source).read_bytes()
        template_bytes = (TEMPLATE / source).read_bytes()
        # Compare digests first to avoid difflib assertion hangs on large scripts like keepalive_loop.js (Workflows#4619).
        digests_match = (
            hashlib.sha256(source_bytes).hexdigest() == hashlib.sha256(template_bytes).hexdigest()
        )
        assert digests_match, "managed source and template SHA-256 digests differ"
        assert source_bytes == template_bytes


def test_every_sweep_mode_checks_the_ledger_before_signing() -> None:
    for path, modes in (
        (ROOT / ".github/workflows/agents-keepalive-sweep.yml", 1),
        (TEMPLATE / ".github/workflows/agents-keepalive-sweep.yml", 2),
    ):
        text = path.read_text()
        assert text.count("readAuthorityState(") == modes
        assert text.count("state.head_sha !== pr.head.sha") == modes
        assert text.count("generation: dueChallenge.generation") == modes * 2
        assert text.count(".github/scripts/keepalive_authority_state.js") == modes * 2


def test_gate_paths_deny_invalid_claims_and_reporters_can_persist_generation() -> None:
    for path in (
        ROOT / ".github/workflows/agents-keepalive-loop.yml",
        TEMPLATE / ".github/workflows/agents-81-gate-followups.yml",
    ):
        text = path.read_text()
        assert "RAW_AUTHORITY_CHALLENGE_CLAIM" in text
        assert "reason=invalid-signed-authority-challenge" in text
        assert (
            "dispatch_should_run: ${{ steps.runner_dispatch.outputs.should_dispatch || 'false' }}"
            in text
        )
        assert "headSha: process.env.HEAD_SHA" in text
        assert text.count("permission-contents: write") >= 2
        assert text.count("always() && (failure() || cancelled()) &&") >= 2
        assert (
            text.index("Update summary with running status")
            < text.index("Finalize authority challenge after mark-running")
            < text.index("Release prepared challenge after mark-running failure")
        )
        cleanup = text.split("- name: Release prepared challenge after mark-running failure", 1)[1]
        assert "AUTHORITY_CHALLENGE_FINGERPRINT:" in cleanup.split("run: |", 1)[0]
    for path in (
        ROOT / ".github/workflows/agents-keepalive-loop-reporter.yml",
        TEMPLATE / ".github/workflows/agents-keepalive-loop-reporter.yml",
    ):
        workflow = yaml.safe_load(path.read_text())
        assert "concurrency" not in workflow
        assert workflow[True]["workflow_dispatch"]["inputs"]["pr_number"]["required"] is True
        resolver = workflow["jobs"]["resolve-target"]
        assert resolver["permissions"] == {
            "actions": "read",
            "contents": "read",
            "issues": "read",
            "pull-requests": "read",
        }
        assert set(resolver["outputs"]) == {
            "skip",
            "lock_pr_number",
            "pr_number",
            "ordinary_target",
            "outcome",
        }
        resolver_names = [step["name"] for step in resolver["steps"]]
        assert resolver_names == [
            "Checkout reporter classifier",
            "Classify unassociated dispatch",
        ]
        resolver_text = path.read_text().split("  report:", 1)[0]
        assert "core.setOutput('lock_pr_number'" in resolver_text
        assert "result.prNumber || associated" in resolver_text
        assert "result.targetSource === 'ordinary-run-name'" in resolver_text
        assert "github.run_id" not in resolver_text
        assert resolver["steps"][0]["with"]["persist-credentials"] is False
        report = workflow["jobs"]["report"]
        assert report["needs"] == "resolve-target"
        report_condition = report["if"]
        assert "needs.resolve-target.result == 'success'" in report_condition
        assert "needs.resolve-target.outputs.skip != 'true'" in report_condition
        assert "needs.resolve-target.outputs.lock_pr_number != ''" in report_condition
        assert "github.event.workflow_run.conclusion != 'success'" in report_condition
        assert "github.event.workflow_run.conclusion != 'skipped'" in report_condition
        report_concurrency = workflow["jobs"]["report"]["concurrency"]
        assert report_concurrency == {
            "group": "keepalive-loop-reporter-${{ needs.resolve-target.outputs.lock_pr_number }}",
            "cancel-in-progress": False,
        }
        steps = workflow["jobs"]["report"]["steps"]
        names = [step["name"] for step in steps]
        assert "Classify unassociated dispatch" not in names
        assert steps[0]["with"]["persist-credentials"] is False
        assert names.index("Checkout keepalive scripts") < names.index(
            "Mint KEEPALIVE_APP reporter token"
        )
        assert "keepalive_reporter_applicability.js" in path.read_text()
        assert "core.setOutput('pr_number'" in path.read_text()
        assert "core.setOutput('ordinary_target'" in path.read_text()
        assert "needs.resolve-target.outputs.pr_number" in path.read_text()
        assert "needs.resolve-target.outputs.ordinary_target" in path.read_text()
        assert "CLASSIFIED_PR_NUMBER:" in path.read_text()
        assert "CLASSIFIED_ORDINARY_TARGET:" in path.read_text()
        assert "state?.running_owner_attempt !== ownerAttempt" in path.read_text()
        assert workflow["permissions"]["contents"].startswith("read")

        assert path.read_text().count("permission-contents: write") == 2
        assert (
            "head_sha: authorityTarget?.state?.head_sha || run.head_sha || ''" in path.read_text()
        )
        assert "authority_owner_attempt:" in path.read_text()
        assert "const ownerAttempt = authorityRecovery.ownerAttempt;" in path.read_text()
        assert "getWorkerExecutionEvidence(" in path.read_text()
        assert "run.head_sha || ''" in path.read_text()
        assert ".github/agents/registry.yml" in path.read_text()
        assert "if (workerEvidence === 'unknown')" in path.read_text()
        assert "retry this reporter" in path.read_text()
        assert "Require PR association for failed originating run" not in path.read_text()
        assert "agent_execution_started: false" not in path.read_text()
        assert "replayReporterAuthority" in path.read_text()
        assert "Authority replay outcomes" in path.read_text()
        assert "context.eventName === 'workflow_dispatch'" in path.read_text()

    applicability = (ROOT / ".github/scripts/keepalive_reporter_applicability.js").read_text()
    assert "run.id}:${run.run_attempt || 1}" in applicability
    assert "projectRecovery = projectRecoveredAuthorityState" in applicability
    assert "const projection = await projectRecovery(" in applicability
    assert "lookupTarget = findAuthorityPrForAttempt" in applicability
    assert "No PR association or authoritative attempt target" in applicability
    assert "async function replayReporterAuthority" in applicability
    assert "readAuthorityStateForReplay" in applicability
    assert "deferred-active-attempt" in applicability
    assert "actions/runs/{run_id}/attempts/{attempt_number}" in applicability
    assert "worker evidence is unknown" in applicability

    authority = (ROOT / ".github/scripts/keepalive_authority_state.js").read_text()
    assert "async function readAuthorityStateForReplay" in authority
    assert "tree?.truncated !== false" in authority

    for sweep in (
        ROOT / ".github/workflows/agents-keepalive-sweep.yml",
        TEMPLATE / ".github/workflows/agents-keepalive-sweep.yml",
    ):
        text = sweep.read_text()
        assert "workflow_id: 'agents-keepalive-loop-reporter.yml'" in text
        assert "authority replay dispatch failed" in text

    for producer in (
        ROOT / ".github/workflows/agents-keepalive-loop.yml",
        TEMPLATE / ".github/workflows/agents-81-gate-followups.yml",
    ):
        run_name = yaml.safe_load(producer.read_text())["run-name"]
        assert "keepalive-dispatch/v2" in run_name
        assert "pr={1}" in run_name
        assert "inputs.pr_number" in run_name
        assert "authority_challenge_claim" in run_name
        assert "authority_challenge_fingerprint" in run_name


EXPECTED_RESERVATION_WORKFLOW_PATHS = (
    ROOT / ".github/workflows/autofix.yml",
    ROOT / ".github/workflows/agents-autofix-loop.yml",
    ROOT / ".github/workflows/agents-keepalive-loop.yml",
    TEMPLATE / ".github/workflows/autofix.yml",
    TEMPLATE / ".github/workflows/agents-81-gate-followups.yml",
)
RESERVATION_COMMAND = re.compile(
    r"(?<!\S)(?:(?P<option_quote>['\"]?)-m(?P=option_quote)"
    r"[ \t]*(?P<module_quote>['\"]?)scripts\.runner_lib(?P=module_quote)"
    r"|(?P<attached_quote>['\"])-mscripts\.runner_lib(?P=attached_quote))"
    r"[ \t]+(?P<command_quote>['\"]?)should-dispatch(?P=command_quote)(?=[ \t\r\n;&|()<>]|$)"
)


def _runs_reservation_command(script: str) -> bool:
    logical_line = ""
    for line in script.splitlines(keepends=True):
        # A standalone shell comment ends at the newline even if it ends in a backslash.
        if not logical_line and line.lstrip().startswith("#"):
            continue
        if line.endswith("\\\n"):
            logical_line += line[:-2]
            continue
        if RESERVATION_COMMAND.search(logical_line + line):
            return True
        logical_line = ""
    return bool(RESERVATION_COMMAND.search(logical_line))


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        ("python -m scripts.runner_lib should-dispatch --storage auto", True),
        ("python -mscripts.runner_lib should-dispatch --storage auto", True),
        ("python '-m' scripts.runner_lib should-dispatch", True),
        ('python "-mscripts.runner_lib" should-dispatch', True),
        ("python -m 'scripts.runner_lib' \\\n  \"should-dispatch\" --storage auto", True),
        ("python -m scripts.runner_lib should-\\\ndispatch", True),
        ("python -m scripts.runner_lib\nshould-dispatch", False),
        ("python -m scripts.runner_lib should-dispatch-other", False),
        ("# python -m scripts.runner_lib should-dispatch", False),
        (
            "# A comment ending in a backslash \\\npython -m scripts.runner_lib should-dispatch",
            True,
        ),
        ("python -m scripts.runner_lib should-dispatch\\\n#suffix", False),
    ],
)
def test_reservation_command_discovery(script: str, expected: bool) -> None:
    assert _runs_reservation_command(script) is expected


def _workflow_files_in_scope() -> list[Path]:
    """Return the workflow definitions in the root and template repositories."""
    root_workflows = (ROOT / ".github/workflows").glob("*.y*ml")
    template_workflows = (ROOT / "templates").glob("**/.github/workflows/*.y*ml")
    return sorted({*root_workflows, *template_workflows})


def _reservation_steps(path: Path) -> list[dict[str, object]]:
    workflow = yaml.safe_load(path.read_text())
    if not isinstance(workflow, dict):
        return []
    steps: list[dict[str, object]] = []
    for job in (workflow.get("jobs") or {}).values():
        if not isinstance(job, dict):
            continue
        for step in job.get("steps") or []:
            if not isinstance(step, dict):
                continue
            run = step.get("run")
            if isinstance(run, str) and _runs_reservation_command(run):
                steps.append(step)
    return steps


def test_reservation_step_discovery_collects_all_callers_across_jobs(tmp_path: Path) -> None:
    path = tmp_path / "workflow.yml"
    ordinary = {"run": "python -m scripts.runner_lib should-dispatch --storage auto"}
    continued = {"run": "python -m scripts.runner_\\\nlib should-dispatch"}
    autofix = {"run": "python -m scripts.runner_lib should-dispatch --provider autofix"}
    workflow = {
        "jobs": {
            "dispatch": {
                "steps": [ordinary, {"run": "python -m scripts.runner_lib --help"}, continued]
            },
            "reuse": {"uses": "./.github/workflows/shared.yml"},
            "autofix": {"steps": [autofix]},
        }
    }
    path.write_text(yaml.safe_dump(workflow, sort_keys=False))

    assert _reservation_steps(path) == [ordinary, continued, autofix]


def _discover_reservation_cases() -> list[tuple[str, dict[str, object] | None]]:
    cases: list[tuple[str, dict[str, object] | None]] = []
    paths = sorted({*_workflow_files_in_scope(), *EXPECTED_RESERVATION_WORKFLOW_PATHS})
    for path in paths:
        workflow = path.relative_to(ROOT).as_posix()
        steps = _reservation_steps(path) if path.is_file() else []
        for index, step in enumerate(steps, start=1):
            cases.append((f"{workflow}:{index}:{step.get('name', 'unnamed')}", step))
        if not steps and path in EXPECTED_RESERVATION_WORKFLOW_PATHS:
            cases.append((workflow, None))
    return cases


RESERVATION_CASES = _discover_reservation_cases()


def _assert_reservation_alias(caller: str, step: dict[str, object] | None, alias: str) -> None:
    expected = "${{ secrets.SERVICE_BOT_PAT || secrets.GITHUB_TOKEN }}"
    if step is None:
        pytest.fail(f"no should-dispatch caller found in {caller}", pytrace=False)
    env = step.get("env", {})
    if not isinstance(env, dict):
        pytest.fail(f"{caller} has non-mapping env", pytrace=False)
    actual = " ".join(str(env.get(alias, "")).split())
    if actual != expected:
        pytest.fail(f"{caller} uses an unexpected expression for {alias}", pytrace=False)


@pytest.mark.parametrize(
    ("caller", "step"),
    RESERVATION_CASES,
    ids=[caller for caller, _ in RESERVATION_CASES],
)
@pytest.mark.parametrize("alias", ("GH_TOKEN", "GITHUB_TOKEN"))
def test_every_reservation_caller_uses_the_service_bot_token(
    caller: str, step: dict[str, object] | None, alias: str
) -> None:
    _assert_reservation_alias(caller, step, alias)


@pytest.mark.parametrize(
    ("changed_alias", "unchanged_alias"),
    [("GH_TOKEN", "GITHUB_TOKEN"), ("GITHUB_TOKEN", "GH_TOKEN")],
)
def test_reservation_check_rejects_a_change_to_either_alias(
    changed_alias: str, unchanged_alias: str
) -> None:
    path = ROOT / ".github/workflows/autofix.yml"
    step = _reservation_steps(path)[0]
    env = step["env"]
    assert isinstance(env, dict)
    env[changed_alias] = "unexpected-reservation-expression"

    _assert_reservation_alias(path.name, step, unchanged_alias)
    with pytest.raises(pytest.fail.Exception, match=f"unexpected expression for {changed_alias}"):
        _assert_reservation_alias(path.name, step, changed_alias)


def test_runner_reservation_uses_service_bot_token_without_weakening_storage(
    tmp_path: Path,
) -> None:
    expected_token = "${{ secrets.SERVICE_BOT_PAT || secrets.GITHUB_TOKEN }}"
    workflow_paths = (
        ROOT / ".github/workflows/agents-keepalive-loop.yml",
        TEMPLATE / ".github/workflows/agents-81-gate-followups.yml",
    )
    token_environments: list[dict[str, str]] = []
    for path in workflow_paths:
        workflow = yaml.safe_load(path.read_text())
        step = next(
            step
            for step in workflow["jobs"]["evaluate"]["steps"]
            if step.get("name") == "Check runner dispatch debounce"
        )
        token_environment = {alias: step["env"][alias] for alias in ("GH_TOKEN", "GITHUB_TOKEN")}
        assert token_environment == {
            "GH_TOKEN": expected_token,
            "GITHUB_TOKEN": expected_token,
        }
        token_environments.append(token_environment)
        assert "continue-on-error" not in step

        commands = _multiline_shell_commands(
            step["run"], "python -m scripts.runner_lib should-dispatch"
        )
        assert len(commands) == 2
        signed_authority, ordinary = commands
        assert signed_authority.count("--storage auto") == 1
        assert "--authority-challenge" in signed_authority
        assert ordinary.count("--storage auto") == 1
        assert "--authority-challenge" not in ordinary
        for signed_authority in (True, False):
            result = _run_debounce_with_failed_reservation(
                step["run"], tmp_path / path.name, signed_authority=signed_authority
            )
            assert result.returncode == 23
        assert (
            workflow["jobs"]["evaluate"]["outputs"]["dispatch_should_run"]
            == "${{ steps.runner_dispatch.outputs.should_dispatch || 'false' }}"
        )

    assert token_environments[0] == token_environments[1]

    class EmptyPrimaryStorage:
        def __init__(self) -> None:
            self.writes: list[dict[str, object]] = []

        def read_record(self, pr_number: int, provider: str) -> None:
            return None

        def write_record(self, pr_number: int, provider: str, record: dict[str, object]) -> None:
            self.writes.append(record)

    class DeniedLegacyApi:
        repo = "owner/repo"

        def __init__(self, status: int) -> None:
            self.status = status

        def request(self, method: str, path: str) -> object:
            assert method == "GET"
            assert "/actions/variables/" in path
            raise RuntimeError(f"GitHub API GET failed: {self.status} denied")

    for status in (401, 403):
        primary = EmptyPrimaryStorage()
        fallback = runner_core.RepoVariableRunnerStorage(DeniedLegacyApi(status))  # type: ignore[arg-type]
        decision = runner_core.should_dispatch(
            42,
            "exact-head",
            "codex",
            storage=runner_core.FallbackRunnerStorage(primary, fallback),  # type: ignore[arg-type]
        )
        assert decision.should_dispatch is False
        assert decision.reason == "authoritative-storage-unavailable"
        assert primary.writes == []

    root_reporter = (ROOT / ".github/workflows/agents-keepalive-loop-reporter.yml").read_text()
    assert '"Agents Keepalive Loop"' in root_reporter
    root_steps = yaml.safe_load(root_reporter)["jobs"]["report"]["steps"]
    for name in ("Set up Node.js", "Setup API client"):
        step = next(step for step in root_steps if step["name"] == name)
        assert "needs.resolve-target.outputs.skip != 'true'" in step["if"]
    consumer_reporter = (
        TEMPLATE / ".github/workflows/agents-keepalive-loop-reporter.yml"
    ).read_text()
    consumer_reporter_workflow = yaml.safe_load(consumer_reporter)
    assert "USE_CONSOLIDATED_WORKFLOWS" not in consumer_reporter_workflow["jobs"]["report"]["if"]
    assert '"run_id": int(run.get("id") or 0)' in consumer_reporter
    assert '"run_attempt": int(run.get("run_attempt") or 1)' in consumer_reporter
    consumer_steps = {
        step["name"]: step for step in consumer_reporter_workflow["jobs"]["report"]["steps"]
    }
    assert consumer_steps["Compute state fingerprint"]["if"] == (
        "needs.resolve-target.outputs.skip != 'true'"
    )
    assert consumer_steps["Report unchanged state skip"]["if"] == (
        "steps.fingerprint.outputs.should_run == 'false'"
    )
    assert consumer_steps["Mint KEEPALIVE_APP reporter token"]["if"] == (
        "steps.fingerprint.outputs.should_run == 'true' && "
        "github.event.workflow_run.conclusion != 'success' && "
        "env.KEEPALIVE_APP_ID != '' && env.KEEPALIVE_APP_PRIVATE_KEY != ''"
    )
    assert consumer_steps["Mint WORKFLOWS_APP reporter token"]["if"] == (
        "steps.fingerprint.outputs.should_run == 'true' && "
        "github.event.workflow_run.conclusion != 'success' && "
        "steps.reporter_keepalive_app_token.outputs.token == '' && "
        "env.WORKFLOWS_APP_ID != '' && env.WORKFLOWS_APP_PRIVATE_KEY != ''"
    )
    assert consumer_steps["Require trusted keepalive reporter writer"]["if"] == (
        "steps.fingerprint.outputs.should_run == 'true' && "
        "github.event.workflow_run.conclusion != 'success'"
    )
    assert consumer_steps["Update summary for cancelled/failed runs"]["if"] == (
        "steps.fingerprint.outputs.should_run == 'true' && "
        "github.event.workflow_run.conclusion != 'success'"
    )
    assert consumer_steps["Persist state fingerprint"]["if"] == (
        "steps.fingerprint.outputs.should_run == 'true' && "
        "steps.fingerprint.outputs.current_hash != '' && "
        "steps.update-summary.outcome == 'success'"
    )
