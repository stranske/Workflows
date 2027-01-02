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
      const warnings = [];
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
                throw new Error(`unexpected run query ${JSON.stringify(params)}`);
              }
              return { data: input.gate_runs || [] };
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
        core: { info() {}, warning: (text) => warnings.push(text) },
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
      process.stdout.write(JSON.stringify({ writes, warnings }));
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
    gate_runs: list[dict[str, Any]] | None = None,
    gate_reports_before_write: dict[int, dict[str, Any]] | None = None,
    warnings: list[str] | None = None,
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
        "gate_runs": gate_runs or [],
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
    if warnings is not None:
        warnings.extend(result["warnings"])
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
    assert pending["permissions"] == {"statuses": "write"}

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


def test_a_head_without_a_gate_run_shows_a_pending_gate() -> None:
    writes = _run_pending_script("a" * 40, [])
    assert len(writes) == 1
    assert writes[0]["state"] == "pending"
    assert writes[0]["context"] == "Gate / gate"
    assert writes[0]["description"] == "Gate has not reported yet"
    assert writes[0]["sha"] == "a" * 40

    for state in ("success", "failure"):
        assert _run_pending_script("b" * 40, [_verdict(state, "prior")]) == []


def test_deliberate_break_without_absent_status_guard_fails_named_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#6573: the named acceptance test itself fails when the guard is taken out."""
    script = _extract_step_script(PENDING_WORKFLOW, STEP_NAME)
    broken = script.replace("if ((await gateStatuses()).length > 0) {", "if (false) {")
    assert broken != script, "agents-gate-pending absent-status guard changed shape"
    monkeypatch.setitem(globals(), "_extract_step_script", lambda *_: broken)
    with pytest.raises(AssertionError):
        test_a_head_without_a_gate_run_shows_a_pending_gate()


def test_gate_and_pending_status_use_one_context() -> None:
    assert _gate_context_from_pending_script() == _gate_context_from_gate_template()


def _verdict(state: str, description: str) -> dict[str, Any]:
    return {
        "context": "Gate / gate",
        "state": state,
        "description": description,
        "target_url": "https://github.com/stranske/Orchestrator/actions/runs/1",
    }


def test_the_placeholder_never_copies_a_verdict() -> None:
    """A copied success could cover a newer failure, so only `pending` is ever written."""
    for reports in (
        {0: _verdict("success", "Gate passed")},
        {0: _verdict("success", "first run"), 1: _verdict("failure", "second run")},
    ):
        warnings: list[str] = []
        writes = _run_pending_script(
            "c" * 40, [], gate_reports_before_write=reports, warnings=warnings
        )
        assert [write["state"] for write in writes] == ["pending"]
        assert len(warnings) == 1
        assert "c" * 40 in warnings[0]
        assert _verdict("success", "")["target_url"] in warnings[0]


def test_a_running_gate_is_left_to_report_its_own_verdict() -> None:
    """#7003: a Gate about to report could be covered for good where nothing publishes it again."""
    writes = _run_pending_script(
        "e" * 40,
        [],
        gate_runs=[{"status": "in_progress", "conclusion": None}],
        gate_reports_before_write={0: _verdict("success", "Gate passed")},
    )
    assert writes == []


@pytest.mark.parametrize(
    "run",
    [
        {"status": "completed", "conclusion": "action_required"},
        {"status": "completed", "conclusion": "cancelled"},
        {"status": "queued", "conclusion": None},
        {"status": "waiting", "conclusion": None},
    ],
    ids=["held", "cancelled", "queued", "waiting"],
)
def test_a_gate_that_is_not_running_still_gets_the_placeholder(run: dict[str, Any]) -> None:
    writes = _run_pending_script("e" * 40, [], gate_runs=[run])
    assert [write["state"] for write in writes] == ["pending"]


def test_the_placeholder_may_read_gate_runs() -> None:
    (job,) = yaml.safe_load(PENDING_WORKFLOW.read_text(encoding="utf-8"))["jobs"].values()
    assert job["permissions"] == {"actions": "read", "statuses": "write"}


def test_the_placeholder_waits_in_the_queue_of_the_verdict_publisher() -> None:
    """#6935: without one queue, both could finish and leave `pending` on top of the verdict."""

    def queue(concurrency: dict[str, Any], event: str) -> str:
        assert concurrency["cancel-in-progress"] is False
        return str(concurrency["group"]).replace(event, "HEAD")

    pending = yaml.safe_load(PENDING_WORKFLOW.read_text(encoding="utf-8"))
    (job,) = pending["jobs"].values()
    publisher = yaml.safe_load(FORK_STATUS_WORKFLOW.read_text(encoding="utf-8"))
    shared = queue(job["concurrency"], "github.event.pull_request.head.sha")
    assert shared == queue(publisher["concurrency"], "github.event.workflow_run.head_sha")
    # By default GitHub keeps one waiting run and cancels it for the next: the verdict could go.
    assert job["concurrency"]["queue"] == publisher["concurrency"]["queue"] == "max"
    # GitHub cancels a run whose workflow and job ask for the same group.
    assert queue(pending["concurrency"], "github.event.pull_request.head.sha") != shared


RECEIVER = "stranske/Manager-Diagnostics"
# What the publisher that Manager-Diagnostics was seeded with (blob e953dead) has in place of the
# current job condition. Its script is the same; its concurrency has no `queue`.
SEEDED_PUBLISHER_IF = """
    github.event.workflow_run.event == 'pull_request' &&
    (!github.event.repository.id ||
     github.event.workflow_run.head_repository.id != github.event.repository.id ||
     github.event.workflow_run.pull_requests[0].head.repo.id != github.event.repository.id ||
     github.event.workflow_run.pull_requests[1].number)
"""

RACE_JS = textwrap.dedent(r"""
    const path = require('path');
    const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
    const AsyncFunction = (async () => {}).constructor;
    const sha = 'a'.repeat(40);
    const repository = { id: 1, default_branch: 'main' };
    const head = { sha, repo: { id: 1 } };
    const pr = {
      number: 4, state: 'open', changed_files: 1, head, base: { ref: 'main', repo: { id: 1 } },
    };
    const run = {
      id: 9, workflow_id: 7, name: 'Gate', event: 'pull_request', repository: { id: 1 },
      head_repository: { id: 1 }, head_sha: sha, run_attempt: 1, run_number: 5,
      html_url: 'https://example.test/runs/9', pull_requests: [pr],
      ...input.first_lookup,
    };
    const verdict = input.verdict;
    const jobs = verdict ? [{ name: 'summary', status: 'completed', conclusion: verdict }] : [];
    const statuses = [];  // newest first, as GitHub lists them
    const data = (value) => async () => ({ data: value });
    const github = {
      paginate: async (method, params) => (await method(params)).data,
      rest: {
        actions: {
          getWorkflow: data({ id: 7, path: '.github/workflows/pr-00-gate.yml' }),
          getWorkflowRun: async () => ({ data: { ...run } }),
          listJobsForWorkflowRunAttempt: data(jobs),
          listWorkflowRuns: async () => ({ data: [{ ...run }] }),
        },
        pulls: { get: data(pr), list: data([pr]) },
        repos: {
          listCommitStatusesForRef: async () => ({ data: [...statuses] }),
          createCommitStatus: async (params) => {
            if (verdict && run.status !== 'completed') {
              // The Gate starts after the first lookup and reports just before this write lands.
              Object.assign(run, { status: 'completed', conclusion: verdict });
              statuses.unshift({
                context: 'Gate / gate', state: verdict, target_url: run.html_url,
              });
            }
            const row = { id: statuses.length + 1, ...params };
            statuses.unshift(row);
            return { data: row };
          },
        },
      },
    };
    const core = { info() {}, notice() {}, warning() {}, setFailed: (m) => { throw Error(m); } };
    const execute = (script, payload) =>
      new AsyncFunction('github', 'context', 'core', 'require', script)(
        github, { repo: { owner: 'stranske', repo: 'R' }, runId: 99, payload }, core,
        (name) => require(path.join(input.root, name)),
      );

    (async () => {
      process.env.GITHUB_RUN_ATTEMPT = '1';
      await execute(input.placeholder, { pull_request: pr, repository });
      const covered = statuses.map((status) => status.state);
      // The publisher waited in the queue of the placeholder and starts now.
      const event = { workflow_run: { ...run }, repository };
      // A missing property is null in an Actions expression, not an error.
      const condition = input.publisher_if.replace(/\[(\d+)\]/g, '?.[$1]').replace(/\.(?=[a-z])/g, '?.');
      if (new Function('github', `return (${condition});`)({ event })) {
        await execute(input.publisher, event);
      }
      process.stdout.write(JSON.stringify({ covered, latest: statuses[0] }));
    })().catch((error) => { console.error(error); process.exit(1); });
    """)


def _receiver_publisher() -> dict[str, Any]:
    """The publisher Manager-Diagnostics runs after a sync with the manifest on this branch."""
    from scripts.consumer_sync.check_consumer_sync_drift import (
        manifest_skip_reason,
        repo_overwrites_create_only,
    )
    from scripts.sync_manifest_compiler import compile_manifest

    manifest = compile_manifest(REPO_ROOT / ".github/sync-manifest.yml", repo_root=REPO_ROOT)
    target = f".github/workflows/{FORK_STATUS_WORKFLOW.name}"
    (entry,) = (entry for entry in manifest.section("workflows") if entry.target == target)
    publisher = yaml.safe_load((REPO_ROOT / entry.resolved_source).read_text(encoding="utf-8"))
    delivered = not manifest_skip_reason(entry, RECEIVER) and (
        entry.sync_mode != "create_only" or repo_overwrites_create_only(entry, RECEIVER)
    )
    return dict(publisher) if delivered else _seeded(publisher)


def _seeded(publisher: dict[str, Any]) -> dict[str, Any]:
    (job,) = publisher["jobs"].values()
    concurrency = {k: v for k, v in publisher["concurrency"].items() if k != "queue"}
    return {
        **publisher,
        "concurrency": concurrency,
        "jobs": {"publish": {**job, "if": SEEDED_PUBLISHER_IF}},
    }


def _race(
    publisher: dict[str, Any], first_lookup: dict[str, Any], verdict: str | None
) -> dict[str, Any]:
    """Run the placeholder, then the publisher that waited in its queue, on one status history."""
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            pytest.fail("node is required to execute the Gate status workflows")
        pytest.skip("node is required to execute the Gate status workflows")
    (job,) = publisher["jobs"].values()
    payload = {
        "root": str(REPO_ROOT / "templates" / "consumer-repo"),
        "placeholder": _extract_step_script(PENDING_WORKFLOW, STEP_NAME),
        "publisher": job["steps"][-1]["with"]["script"],
        "publisher_if": job["if"].strip(),
        "first_lookup": first_lookup,
        "verdict": verdict,
    }
    completed = subprocess.run(
        [node, "-e", RACE_JS], input=json.dumps(payload), capture_output=True, text=True
    )
    assert completed.returncode == 0, completed.stderr
    return dict(json.loads(completed.stdout))


QUEUED = {"status": "queued", "conclusion": None}
HELD = {"status": "completed", "conclusion": "action_required"}


@pytest.mark.parametrize("verdict", ["success", "failure"])
def test_the_receiver_publishes_a_verdict_again_that_the_placeholder_covered(verdict: str) -> None:
    """#7003: the Gate is queued at the first lookup and reports just before the pending write."""
    publisher = _receiver_publisher()
    outcome = _race(publisher, QUEUED, verdict)
    assert outcome["covered"] == ["pending", verdict]
    assert outcome["latest"]["state"] == verdict
    assert outcome["latest"]["target_url"] == "https://example.test/runs/9"

    # The order above holds only if the publisher waits for the placeholder and is not dropped.
    (job,) = yaml.safe_load(PENDING_WORKFLOW.read_text(encoding="utf-8"))["jobs"].values()
    group = job["concurrency"]["group"].replace("pull_request.head.sha", "workflow_run.head_sha")
    assert publisher["concurrency"] == {**job["concurrency"], "group": group}


def test_the_receiver_keeps_a_held_gate_pending() -> None:
    outcome = _race(_receiver_publisher(), HELD, None)
    assert outcome["covered"] == ["pending"]
    assert outcome["latest"]["state"] == "pending"


def test_the_seeded_receiver_publisher_left_the_verdict_covered() -> None:
    """Shows that the race above is real: with the old job condition nothing lifts the pending."""
    outcome = _race(_seeded(_receiver_publisher()), QUEUED, "failure")
    assert outcome["covered"] == ["pending", "failure"]
    assert outcome["latest"]["state"] == "pending"


def test_the_placeholder_runs_only_for_pull_requests_to_the_default_branch() -> None:
    """For another base the publisher is silent, so nothing would lift a late placeholder."""
    pending = yaml.safe_load(PENDING_WORKFLOW.read_text(encoding="utf-8"))
    (job,) = pending["jobs"].values()
    conditions = [part.strip() for part in job["if"].split("&&")]
    base = "github.event.pull_request.base.ref == github.event.repository.default_branch"
    assert base in conditions


def test_every_receiver_gets_the_placeholder() -> None:
    """Without it, a Gate that never ran does not hold up an automatic merge (#6573)."""
    from scripts.consumer_sync.check_consumer_sync_drift import manifest_skip_reason
    from scripts.list_registered_consumer_repos import extract_repos
    from scripts.sync_manifest_compiler import compile_manifest

    manifest = compile_manifest(REPO_ROOT / ".github/sync-manifest.yml", repo_root=REPO_ROOT)
    (entry,) = (
        entry for entry in manifest.section("workflows") if entry.target == PENDING_WORKFLOW_TARGET
    )
    repos = extract_repos(MAINT68)
    assert {"stranske/Manager-Database", "stranske/Manager-Diagnostics"} <= set(repos)
    assert [repo for repo in repos if manifest_skip_reason(entry, repo)] == []


def test_an_undisturbed_placeholder_warns_about_nothing() -> None:
    warnings: list[str] = []
    placeholder = {**_verdict("pending", "Gate has not reported yet"), "target_url": None}
    assert len(_run_pending_script("d" * 40, [], warnings=warnings)) == 1
    assert _run_pending_script("d" * 40, [placeholder], warnings=warnings) == []
    assert warnings == []


def test_the_status_of_another_check_does_not_count_as_a_gate_report() -> None:
    other = {**_verdict("success", "x"), "context": "ci / tests"}
    assert [w["state"] for w in _run_pending_script("f" * 40, [other])] == ["pending"]


def test_forks_are_left_to_the_workflow_that_publishes_for_them() -> None:
    pending = yaml.safe_load(PENDING_WORKFLOW.read_text(encoding="utf-8"))
    (job,) = pending["jobs"].values()
    conditions = [part.strip() for part in job["if"].split("&&")]
    assert "github.event.pull_request.head.repo.full_name == github.repository" in conditions

    publisher = yaml.safe_load(FORK_STATUS_WORKFLOW.read_text(encoding="utf-8"))
    triggers = publisher.get("on", publisher.get(True))
    assert triggers["workflow_run"]["workflows"] == ["Gate"]
    assert {"requested", "completed"} <= set(triggers["workflow_run"]["types"])
