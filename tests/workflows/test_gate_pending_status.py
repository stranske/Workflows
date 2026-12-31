"""Execute agents-gate-pending.yml against a fake GitHub client (issue #6573)."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
PENDING_WORKFLOW = (
    REPO_ROOT / "templates" / "consumer-repo" / ".github" / "workflows" / "agents-gate-pending.yml"
)
GATE_TEMPLATE = (
    REPO_ROOT / "templates" / "consumer-repo" / ".github" / "workflows" / "pr-00-gate.yml"
)
WORKFLOWS_GATE = REPO_ROOT / ".github" / "workflows" / "pr-00-gate.yml"
GATE_TARGET = ".github/workflows/pr-00-gate.yml"
PENDING_WORKFLOW_TARGET = ".github/workflows/agents-gate-pending.yml"
FOLLOWUPS_WORKFLOW = (
    REPO_ROOT
    / "templates"
    / "consumer-repo"
    / ".github"
    / "workflows"
    / "agents-81-gate-followups.yml"
)
FORK_STATUS_WORKFLOW = PENDING_WORKFLOW.with_name("pr-00-gate-fork-status.yml")
MAINT68 = REPO_ROOT / ".github" / "workflows" / "maint-68-sync-consumer-repos.yml"
STEP_NAME = "Ensure pending Gate / gate when absent"
GATE_STATUS_STEP = "Report Gate commit status"

RUNNER_JS = textwrap.dedent(r"""
    const fs = require('fs');
    const vm = require('vm');

    async function main() {
      const input = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
      const src = fs.readFileSync(process.argv[3], 'utf8');
      const writes = [];
      const statuses = input.statuses.map((status, index) => ({ id: index + 1, ...status }));
      let clock = Date.parse('2026-06-01T00:00:00Z');
      const add = (status) => {
        clock += 1000;
        const row = {
          id: statuses.length + 1,
          created_at: new Date(clock).toISOString(),
          ...status,
        };
        statuses.push(row);
        return row;
      };
      const githubStub = {
        rest: {
          actions: {
            listWorkflowRuns: async (params) => {
              if (params.workflow_id !== 'pr-00-gate.yml' || params.head_sha !== input.head_sha) {
                throw new Error('asked for the runs of something else');
              }
              const workflow_runs = input.runs || [];
              // What the Gate reports just after its runs were read.
              if (input.gate_reports_after_runs_read) add(input.gate_reports_after_runs_read);
              return { data: { workflow_runs } };
            },
          },
          repos: {
            listCommitStatusesForRef: async () => ({ data: [...statuses].reverse() }),
            createCommitStatus: async (payload) => {
              // What the Gate reports just before this write lands.
              const raced = (input.gate_reports_before_write || {})[String(writes.length)];
              if (raced) add(raced);
              writes.push(payload);
              return { data: add(payload) };
            },
          },
        },
        paginate: async (method, params) => (await method(params)).data,
      };

      const sandbox = {
        console: { log() {} },
        core: { info() {} },
        context: {
          repo: { owner: 'stranske', repo: 'Orchestrator' },
          payload: {
            pull_request: {
              head: { sha: input.head_sha },
            },
          },
        },
        github: githubStub,
      };

      vm.createContext(sandbox);
      await vm.runInContext('(async () => {\n' + src + '\n})()', sandbox);
      process.stdout.write(JSON.stringify({ writes }));
    }

    main().catch((error) => {
      console.error(error);
      process.exit(1);
    });
    """).strip()


def _extract_step_script(workflow: Path, step_name: str) -> str:
    document = yaml.safe_load(workflow.read_text(encoding="utf-8"))
    for job in document["jobs"].values():
        for step in job.get("steps") or []:
            if step.get("name") == step_name:
                return str(step["with"]["script"])
    raise AssertionError(f"{workflow} no longer defines a {step_name!r} step")


def _run_pending_script(
    head_sha: str,
    statuses: list[dict[str, Any]],
    *,
    gate_reports_before_write: dict[int, dict[str, Any]] | None = None,
    gate_reports_after_runs_read: dict[str, Any] | None = None,
    runs: list[dict[str, Any]] | None = None,
    script_override: str | None = None,
) -> list[dict[str, Any]]:
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            pytest.fail("node is required to execute agents-gate-pending github-script")
        pytest.skip("node is required to execute agents-gate-pending github-script")

    script = script_override or _extract_step_script(PENDING_WORKFLOW, STEP_NAME)
    payload: dict[str, Any] = {
        "head_sha": head_sha,
        "statuses": statuses,
        "runs": runs or [],
        "gate_reports_after_runs_read": gate_reports_after_runs_read,
    }
    if gate_reports_before_write is not None:
        payload["gate_reports_before_write"] = gate_reports_before_write

    with tempfile.TemporaryDirectory(prefix="gate-pending-runner-") as tmp_dir:
        workdir = Path(tmp_dir)
        script_path = workdir / "step.js"
        runner_path = workdir / "runner.js"
        input_path = workdir / "input.json"
        script_path.write_text(script, encoding="utf-8")
        runner_path.write_text(RUNNER_JS, encoding="utf-8")
        input_path.write_text(json.dumps(payload), encoding="utf-8")

        completed = subprocess.run(
            [node, str(runner_path), str(input_path), str(script_path)],
            capture_output=True,
            text=True,
            check=False,
        )
    assert completed.returncode == 0, completed.stderr
    result = json.loads(completed.stdout)
    return list(result["writes"])


def _gate_context_from_pending_script() -> str:
    script = _extract_step_script(PENDING_WORKFLOW, STEP_NAME)
    match = re.search(r"const GATE_CONTEXT = '([^']+)'", script)
    assert match, "pending workflow must declare GATE_CONTEXT"
    return match.group(1)


def _assert_gate_publishes_commit_status(workflow: Path) -> str:
    """Return Gate / gate context after asserting the workflow publishes it."""
    assert _job_step_names(workflow, GATE_STATUS_STEP) == [GATE_STATUS_STEP]
    script = _extract_step_script(workflow, GATE_STATUS_STEP)
    match = re.search(r"context:\s*'([^']+)'", script)
    assert match, f"{workflow} must publish a commit-status context"
    gate_context = match.group(1)
    assert gate_context == "Gate / gate"
    assert "github.rest.repos.createCommitStatus" in script
    assert f"context: '{gate_context}'" in script
    return gate_context


def _gate_context_from_gate_template() -> str:
    script = _extract_step_script(GATE_TEMPLATE, GATE_STATUS_STEP)
    match = re.search(r"context:\s*'([^']+)'", script)
    assert match, "Gate template must publish a commit-status context"
    return match.group(1)


def _pull_request_target_types(workflow: Path) -> set[str]:
    document = yaml.safe_load(workflow.read_text(encoding="utf-8"))
    triggers = document.get("on", document.get(True))
    pr_target = triggers.get("pull_request_target") or {}
    if not isinstance(pr_target, dict):
        return set()
    return set(pr_target.get("types") or [])


def _job_step_names(workflow: Path, step_substring: str) -> list[str]:
    document = yaml.safe_load(workflow.read_text(encoding="utf-8"))
    names: list[str] = []
    for job in document.get("jobs", {}).values():
        for step in job.get("steps") or []:
            if step_substring in str(step.get("name", "")):
                names.append(str(step["name"]))
    return names


def test_gate_pending_placeholder_is_a_separate_workflow_from_gate_followups() -> None:
    """Pending placeholder must not live in agents-81 gate followups (#6573)."""
    assert PENDING_WORKFLOW.name == "agents-gate-pending.yml"
    assert PENDING_WORKFLOW != FOLLOWUPS_WORKFLOW

    pending_types = _pull_request_target_types(PENDING_WORKFLOW)
    assert {"opened", "reopened", "synchronize"}.issubset(pending_types)

    followups_types = _pull_request_target_types(FOLLOWUPS_WORKFLOW)
    assert "opened" not in followups_types
    assert "labeled" in followups_types

    pending = yaml.safe_load(PENDING_WORKFLOW.read_text(encoding="utf-8"))
    followups = yaml.safe_load(FOLLOWUPS_WORKFLOW.read_text(encoding="utf-8"))
    pending_group = str(pending["concurrency"]["group"])
    followups_group = str(followups["concurrency"]["group"])
    assert "head.sha" in pending_group
    assert "pull_request.number" in followups_group
    assert pending["concurrency"]["cancel-in-progress"] is False
    assert followups["concurrency"]["cancel-in-progress"] is False
    assert pending["permissions"] == {"actions": "read", "statuses": "write"}

    for job in pending["jobs"].values():
        for step in job.get("steps") or []:
            uses = str(step.get("uses", "")).lower()
            assert "checkout" not in uses
            assert uses.startswith("actions/github-script")

    followups_text = FOLLOWUPS_WORKFLOW.read_text(encoding="utf-8")
    assert "Gate has not reported yet" not in followups_text
    assert "agents-gate-pending.yml" not in followups_text


@pytest.mark.parametrize(
    "workflow_path",
    [WORKFLOWS_GATE, GATE_TEMPLATE],
    ids=["workflows-root", "consumer-template"],
)
def test_gate_commit_status_overwrites_pending_placeholder_context(workflow_path: Path) -> None:
    """Gate clears the placeholder by publishing a verdict on the same context."""
    _assert_gate_publishes_commit_status(workflow_path)


def test_orchestrator_sync_receives_agents_gate_pending_workflow() -> None:
    """The sync configuration on this branch includes the file for Orchestrator (#6573).

    This reads configuration only. That a real pull request shows the pending status can be
    seen after the sync has run, not here.
    """
    from scripts.consumer_sync.check_consumer_sync_drift import manifest_skip_reason
    from scripts.list_registered_consumer_repos import extract_repos
    from scripts.sync_manifest_compiler import compile_manifest

    repos = extract_repos(MAINT68)
    assert "stranske/Orchestrator" in repos

    compiled = compile_manifest(REPO_ROOT / ".github/sync-manifest.yml", repo_root=REPO_ROOT)
    pending_entry = next(
        entry for entry in compiled.section("workflows") if entry.target == PENDING_WORKFLOW_TARGET
    )
    assert manifest_skip_reason(pending_entry, "stranske/Orchestrator") == ""
    template_path = REPO_ROOT / "templates" / "consumer-repo" / pending_entry.target
    assert template_path.is_file()
    document = yaml.safe_load(template_path.read_text(encoding="utf-8"))
    triggers = document.get("on", document.get(True))
    assert isinstance(triggers, dict)
    pr_target = triggers.get("pull_request_target") or {}
    assert isinstance(pr_target, dict)
    assert {"opened", "reopened", "synchronize"}.issubset(set(pr_target.get("types") or []))


def test_registered_fleet_gate_copies_include_report_commit_status_step() -> None:
    """Maint-68 consumers inherit or retain Gate / gate publication (#6573)."""
    from scripts.consumer_sync.check_consumer_sync_drift import manifest_skip_reason
    from scripts.list_registered_consumer_repos import extract_repos
    from scripts.sync_manifest_compiler import compile_manifest

    compiled = compile_manifest(REPO_ROOT / ".github/sync-manifest.yml", repo_root=REPO_ROOT)
    gate_entry = next(
        entry for entry in compiled.section("workflows") if entry.target == GATE_TARGET
    )
    repos = extract_repos(MAINT68)
    assert len(repos) >= 10

    _assert_gate_publishes_commit_status(GATE_TEMPLATE)

    skipped = [repo for repo in repos if manifest_skip_reason(gate_entry, repo)]
    assert skipped == ["stranske/Manager-Database"]
    standard_repos = [repo for repo in repos if not manifest_skip_reason(gate_entry, repo)]
    assert len(standard_repos) >= 10


LIVE_FLEET_SKIP = "GH_TOKEN or GITHUB_TOKEN required to read fleet Gate workflows from GitHub"


@pytest.mark.slow
@pytest.mark.skipif(
    not (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")),
    reason=LIVE_FLEET_SKIP,
)
def test_live_fleet_gate_workflows_publish_report_gate_commit_status() -> None:
    """Every registered consumer Gate on main still defines Report Gate commit status."""
    from scripts.list_registered_consumer_repos import extract_repos

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    assert token
    repos = extract_repos(MAINT68)
    missing: list[str] = []

    for repo in repos:
        owner, name = repo.split("/", 1)
        try:
            encoded = subprocess.check_output(
                [
                    "gh",
                    "api",
                    "--method",
                    "GET",
                    f"repos/{owner}/{name}/contents/{GATE_TARGET}",
                    "-f",
                    "ref=main",
                    "-q",
                    ".content",
                ],
                text=True,
                env={**os.environ, "GH_TOKEN": token},
                stderr=subprocess.PIPE,
            )
        except subprocess.CalledProcessError as exc:
            missing.append(f"{repo} (unreadable: {exc.stderr.strip() or exc})")
            continue

        workflow_text = base64.b64decode("".join(encoded.split())).decode("utf-8")
        document = yaml.safe_load(workflow_text)
        step_names = [
            str(step["name"])
            for job in (document.get("jobs") or {}).values()
            for step in (job.get("steps") or [])
            if isinstance(step, dict) and step.get("name") == GATE_STATUS_STEP
        ]
        if step_names != [GATE_STATUS_STEP]:
            missing.append(repo)

    assert not missing, f"fleet Gate workflows without {GATE_STATUS_STEP!r}: {missing}"


def _script_without_absent_status_guard() -> str:
    """Break the workflow step by always posting pending, even when Gate / gate exists."""
    script = _extract_step_script(PENDING_WORKFLOW, STEP_NAME)
    old = """if (statuses.length === 0) {
  await write({ state: 'pending', description: PENDING_DESCRIPTION });
  statuses = await gateStatuses();
}"""
    new = """{
  await write({ state: 'pending', description: PENDING_DESCRIPTION });
  statuses = await gateStatuses();
}"""
    broken = script.replace(old, new)
    assert broken != script, "agents-gate-pending absent-status guard block changed shape"
    return broken


def _writes_over_verdicts(script_override: str | None = None) -> list[list[dict[str, Any]]]:
    """What the script writes when the Gate has already reported success, then failure."""
    return [
        _run_pending_script("b" * 40, [_verdict(state, "prior")], script_override=script_override)
        for state in ("success", "failure")
    ]


def test_a_head_without_a_gate_run_shows_a_pending_gate() -> None:
    writes = _run_pending_script("a" * 40, [])
    assert len(writes) == 1
    assert writes[0]["state"] == "pending"
    assert writes[0]["context"] == "Gate / gate"
    assert writes[0]["description"] == "Gate has not reported yet"
    assert writes[0]["sha"] == "a" * 40

    assert _writes_over_verdicts() == [[], []]


def test_deliberate_break_without_absent_status_guard_fails_named_gate() -> None:
    """#6573: without the guard, the assertion of the named acceptance test no longer holds."""
    broken = _writes_over_verdicts(_script_without_absent_status_guard())
    assert [writes[0]["state"] for writes in broken] == ["pending", "pending"]
    with pytest.raises(AssertionError):
        assert broken == [[], []]


def test_gate_and_pending_status_use_one_context() -> None:
    assert _gate_context_from_pending_script() == _gate_context_from_gate_template()


def _verdict(state: str, description: str, run: int = 1) -> dict[str, Any]:
    return {
        "context": "Gate / gate",
        "state": state,
        "description": description,
        "target_url": f"https://github.com/stranske/Orchestrator/actions/runs/{run}",
    }


def _run(number: int, status: str, started: str = "2026-01-01T00:00:00Z") -> dict[str, Any]:
    return {"id": number, "status": status, "run_started_at": started}


PLACEHOLDER = {
    "context": "Gate / gate",
    "state": "pending",
    "description": "Gate has not reported yet",
    "created_at": "2026-01-01T00:00:05Z",
}


@pytest.mark.parametrize("own_run", ["completed", "in_progress"])
def test_a_verdict_hidden_by_the_placeholder_is_put_back(own_run: str) -> None:
    """A run is still unfinished for a moment after it has reported."""
    verdict = _verdict("success", "Gate passed")
    writes = _run_pending_script(
        "c" * 40, [], gate_reports_before_write={0: verdict}, runs=[_run(1, own_run)]
    )
    assert [write["state"] for write in writes] == ["pending", "success"]
    assert {key: writes[1][key] for key in verdict} == verdict


def test_a_rerun_finishes_an_interrupted_repair() -> None:
    """The first run wrote its placeholder over a verdict and died before the repair."""
    verdict = {**_verdict("failure", "Gate failed"), "created_at": "2026-01-01T00:00:00Z"}
    writes = _run_pending_script("d" * 40, [verdict, PLACEHOLDER], runs=[_run(1, "completed")])
    assert [write["state"] for write in writes] == ["failure"]
    assert _run_pending_script("d" * 40, [PLACEHOLDER]) == []


@pytest.mark.parametrize(
    "still_to_report",
    [
        _run(2, "in_progress"),
        _run(2, "queued"),
        _run(2, "waiting"),
        _run(1, "in_progress", started="2026-12-31T00:00:00Z"),  # a rerun keeps its id
    ],
)
def test_no_verdict_is_put_back_while_another_can_arrive(still_to_report: dict[str, Any]) -> None:
    """An older success could then cover a newer failure; the awaited run reports by itself."""
    writes = _run_pending_script(
        "e" * 40,
        [],
        gate_reports_before_write={0: _verdict("success", "first run")},
        runs=[still_to_report, _run(1, "completed")][: 2 if still_to_report["id"] == 2 else 1],
    )
    assert [write["state"] for write in writes] == ["pending"]


def test_a_verdict_that_arrives_after_the_runs_were_read_is_the_one_that_counts() -> None:
    first = {**_verdict("success", "first run"), "created_at": "2026-01-01T00:00:00Z"}
    writes = _run_pending_script(
        "b" * 40,
        [first, PLACEHOLDER],
        runs=[_run(2, "in_progress"), _run(1, "completed")],
        gate_reports_after_runs_read=_verdict("failure", "second run", run=2),
    )
    assert writes == []


def test_the_newest_of_two_hidden_verdicts_is_put_back() -> None:
    """Also when it is the pending one the Gate writes after a cancelled run."""
    first = {**_verdict("success", "first run"), "created_at": "2026-01-01T00:00:00Z"}
    for state in ("failure", "pending"):
        second = _verdict(state, "Required jobs were cancelled; awaiting a rerun", run=2)
        writes = _run_pending_script(
            "d" * 40,
            [first, {**second, "created_at": "2026-01-01T00:00:01Z"}, PLACEHOLDER],
            runs=[_run(2, "completed"), _run(1, "completed")],
        )
        assert [(write["state"], write["target_url"]) for write in writes] == [
            (state, second["target_url"])
        ]


def test_forks_are_left_to_the_workflow_that_publishes_for_them() -> None:
    pending = yaml.safe_load(PENDING_WORKFLOW.read_text(encoding="utf-8"))
    condition = "github.event.pull_request.head.repo.full_name == github.repository"
    assert [job["if"] for job in pending["jobs"].values()] == [condition]

    publisher = yaml.safe_load(FORK_STATUS_WORKFLOW.read_text(encoding="utf-8"))
    triggers = publisher.get("on", publisher.get(True))
    assert triggers["workflow_run"]["workflows"] == ["Gate"]
    assert {"requested", "completed"} <= set(triggers["workflow_run"]["types"])


def test_foreign_contexts_and_foreign_pending_states_are_left_alone() -> None:
    other = {**_verdict("success", "x"), "context": "ci / tests"}
    assert [w["state"] for w in _run_pending_script("f" * 40, [other])] == ["pending"]
    running = {**PLACEHOLDER, "description": "Gate is running"}
    older = {**_verdict("success", "old"), "created_at": "2026-01-01T00:00:00Z"}
    assert _run_pending_script("f" * 40, [older, running]) == []
