import json
import pathlib
import subprocess

import pytest
import yaml

ROOT = pathlib.Path(__file__).parents[2]
HELPER = ROOT / ".github/scripts/gate-fork-status-publication.js"
TEMPLATE_HELPER = ROOT / "templates/consumer-repo/.github/scripts/gate-fork-status-publication.js"
WORKFLOW = ROOT / ".github/workflows/pr-00-gate-fork-status.yml"
SUPPORTED_SUMMARY_NAMES = ("summary", "gate-summary")


def _decide(run, jobs, changed_files):
    source = f"""
const helper = require({json.dumps(str(HELPER))});
const result = helper.publicationState({json.dumps({"run": run, "jobs": jobs, "changedFiles": changed_files})});
process.stdout.write(JSON.stringify(result));
"""
    completed = subprocess.run(["node", "-e", source], check=True, capture_output=True, text=True)
    return json.loads(completed.stdout)


def _collect_changed_paths(pr, files):
    source = f"""
const helper = require({json.dumps(str(HELPER))});
try {{
  const result = helper.collectChangedPaths({json.dumps(pr)}, {json.dumps(files)});
  process.stdout.write(JSON.stringify({{result}}));
}} catch (error) {{
  process.stdout.write(JSON.stringify({{error: error.message}}));
}}
"""
    completed = subprocess.run(["node", "-e", source], check=True, capture_output=True, text=True)
    return json.loads(completed.stdout)


def _publish_scenario(
    *,
    final_run=None,
    same_repo=False,
    replay=False,
    bound_state: str | None = None,
    hidden_by_placeholder=False,
    summary_name="summary",
    summary_conclusion="success",
    base_ref="main",
    status_read_drift=None,
    publisher_attempt="2",
    pull_requests=None,
    open_prs=None,
    pr=None,
    run_fields=None,
    status_created_at=None,
    extra_jobs=(),
    publisher_script=HELPER,
):
    if pr is None:
        pr = {
            "number": 4,
            "state": "open",
            "changed_files": 1,
            "base": {"repo": {"id": 1}, "ref": base_ref},
            "head": {"repo": {"id": 1 if same_repo else 2}, "sha": "abc"},
        }
    initial_run = {
        "id": 9,
        "workflow_id": 7,
        "event": "pull_request",
        "name": "Gate",
        "repository": {"id": 1},
        "head_repository": {"id": 1 if same_repo else 2},
        "head_sha": "abc",
        "run_attempt": 1,
        "run_number": 5,
        "status": "completed",
        "conclusion": "success",
        "html_url": "https://example.test/runs/9",
        "pull_requests": [{"number": 4}] if pull_requests is None else pull_requests,
        **(run_fields or {}),
    }
    scenario = {
        "initialRun": initial_run,
        "finalRun": final_run or initial_run,
        "pr": pr,
        "openPrs": [pr] if open_prs is None else open_prs,
        "statuses": (
            [
                {
                    "context": "Gate / gate",
                    "state": bound_state if bound_state is not None else "success",
                    "target_url": "https://example.test/runs/9",
                    "created_at": status_created_at,
                }
            ]
            if replay or bound_state is not None
            else []
        ),
        "statusReadDrift": status_read_drift,
    }
    if hidden_by_placeholder:
        # Newest first, as GitHub lists them. The placeholder names no run.
        scenario["statuses"].insert(
            0,
            {
                "context": "Gate / gate",
                "state": "pending",
                "description": "Gate has not reported yet",
                "target_url": None,
            },
        )
    source = f"""
const helper = require({json.dumps(str(publisher_script))});
const scenario = {json.dumps(scenario)};
process.env.GITHUB_RUN_ATTEMPT = {json.dumps(publisher_attempt)};
let runReads = 0;
let statusRead = false;
let currentRun = scenario.finalRun;
let currentPr = scenario.pr;
const writes = [];
const prReads = [];
const jobReads = [];
const receipts = [];
const endpoint = value => async () => ({{data: value}});
const github = {{
  paginate: async (method, params) => (await method(params)).data,
  rest: {{
    actions: {{
      getWorkflowRun: async () => ({{data: runReads++ === 0 ? scenario.initialRun : currentRun}}),
      getWorkflow: endpoint({{id: 7, path: '.github/workflows/pr-00-gate.yml'}}),
      listJobsForWorkflowRunAttempt: async ({{run_id, attempt_number}}) => {{
        jobReads.push([run_id, attempt_number]);
        return {{data: [
          {{name: {json.dumps(summary_name)}, status: 'completed', conclusion: {json.dumps(summary_conclusion)}}},
          ...{json.dumps(list(extra_jobs))},
        ]}};
      }},
      listWorkflowRuns: async () => ({{data: statusRead && scenario.statusReadDrift === 'newer-run'
        ? [scenario.initialRun, {{...scenario.initialRun, id: 10, run_number: 6}}]
        : [scenario.initialRun]}}),
    }},
    pulls: {{
      get: async () => {{ prReads.push('get'); return {{data: currentPr}}; }},
      list: async () => {{ prReads.push('list'); return {{data: scenario.openPrs}}; }},
      listFiles: endpoint([{{filename: 'src/app.js', status: 'modified'}}]),
    }},
    repos: {{
      listCommitStatusesForRef: async () => {{
        statusRead = true;
        if (scenario.statusReadDrift === 'same-run-attempt') {{
          currentRun = {{...currentRun, run_attempt: 2, status: 'in_progress', conclusion: null}};
        }}
        if (scenario.statusReadDrift === 'pr-head') {{
          currentPr = {{...currentPr, head: {{...currentPr.head, sha: 'new'}}}};
        }}
        return {{data: scenario.statuses}};
      }},
      createCommitStatus: async params => {{ writes.push(params); return {{data: {{...params, id: 123}}}}; }},
    }},
  }},
}};
const core = {{info: text => {{if (text.startsWith('GATE_FORK_STATUS_RECEIPT=')) receipts.push(JSON.parse(text.split('=')[1]));}}, notice: () => {{}}}};
(async () => {{
  try {{
    const result = await helper.publishGateForkStatus({{
      github,
      core,
      context: {{
        repo: {{owner: 'stranske', repo: 'Workflows'}},
        runId: 99,
        payload: {{workflow_run: {{id: 9}}, repository: {{id: 1, default_branch: 'main'}}}},
      }},
    }});
    process.stdout.write(JSON.stringify({{result, writes, receipts, prReads, jobReads}}));
  }} catch (error) {{
    process.stdout.write(JSON.stringify({{error: error.message, writes}}));
  }}
}})();
"""
    completed = subprocess.run(["node", "-e", source], check=True, capture_output=True, text=True)
    return json.loads(completed.stdout)


def test_fork_gate_status_publisher_has_trusted_minimal_permissions():
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert data["permissions"] == {
        "actions": "read",
        "contents": "read",
        "pull-requests": "read",
        "statuses": "write",
    }
    source = WORKFLOW.read_text(encoding="utf-8")
    assert "ref: ${{ github.sha }}" in source
    assert "persist-credentials: false" in source
    assert "pull_request_target" not in source
    assert "zizmor: ignore[dangerous-triggers]" in source
    for dependency in (
        "error_classifier.js",
        "github-api-with-retry.js",
        "github-rate-limited-wrapper.js",
        "token_load_balancer.js",
    ):
        assert dependency in source
    helper = HELPER.read_text(encoding="utf-8")
    assert "deferred publication waits for completion" in helper
    assert "publishBoundCommitStatus" in helper
    assert "createTokenAwareRetry" in helper
    assert "env: {}" in helper
    assert "maxRetries: 0" in helper


@pytest.mark.parametrize("summary_name", SUPPORTED_SUMMARY_NAMES)
def test_fork_gate_status_requires_explicit_success_and_complete_summary(summary_name):
    jobs = [{"name": summary_name, "status": "completed", "conclusion": "success"}]
    assert (
        _decide({"status": "completed", "conclusion": "success"}, jobs, ["src/app.py"])["state"]
        == "success"
    )
    assert (
        _decide({"status": "completed", "conclusion": "neutral"}, jobs, ["src/app.py"])["state"]
        == "error"
    )
    assert (
        _decide({"status": "completed", "conclusion": "success"}, [], ["src/app.py"])["state"]
        == "error"
    )
    assert (
        _decide(
            {"status": "completed", "conclusion": "failure"},
            [{"name": summary_name, "status": "completed", "conclusion": "failure"}],
            ["src/app.py"],
        )["state"]
        == "failure"
    )


@pytest.mark.parametrize("summary_name", SUPPORTED_SUMMARY_NAMES)
def test_fork_gate_status_publishes_success_once_for_bound_evidence(summary_name):
    outcome = _publish_scenario(summary_name=summary_name)
    assert outcome["result"]["state"] == "success"
    assert len(outcome["writes"]) == 1
    assert outcome["writes"][0]["sha"] == "abc"
    assert outcome["writes"][0]["context"] == "Gate / gate"


@pytest.mark.parametrize(
    "jobs",
    [
        [],
        [
            {"name": "summary", "status": "completed", "conclusion": "success"},
            {"name": "summary", "status": "completed", "conclusion": "success"},
        ],
        [
            {"name": "gate-summary", "status": "completed", "conclusion": "success"},
            {"name": "gate-summary", "status": "completed", "conclusion": "success"},
        ],
        [
            {"name": "summary", "status": "completed", "conclusion": "success"},
            {"name": "gate-summary", "status": "completed", "conclusion": "success"},
        ],
        [{"name": "Summary", "status": "completed", "conclusion": "success"}],
        [{"name": "Gate-Summary", "status": "completed", "conclusion": "success"}],
        [{"name": " gate-summary ", "status": "completed", "conclusion": "success"}],
        [{"name": "gate-summary (3.12)", "status": "completed", "conclusion": "success"}],
        [{"name": "Gate / gate-summary", "status": "completed", "conclusion": "success"}],
    ],
)
def test_fork_gate_status_rejects_missing_ambiguous_or_lookalike_summary(jobs):
    result = _decide({"status": "completed", "conclusion": "success"}, jobs, ["src/app.py"])
    assert result == {"state": "error", "description": "Gate job set is missing or incomplete"}


def test_fork_gate_status_source_and_template_helpers_match():
    assert HELPER.read_bytes() == TEMPLATE_HELPER.read_bytes()


def test_fork_gate_status_revalidates_replayed_status_before_returning():
    final_run = {
        "id": 9,
        "workflow_id": 7,
        "event": "pull_request",
        "name": "Gate",
        "repository": {"id": 1},
        "head_repository": {"id": 2},
        "head_sha": "abc",
        "run_attempt": 2,
        "run_number": 5,
        "status": "in_progress",
        "conclusion": None,
        "html_url": "https://example.test/runs/9",
        "pull_requests": [{"number": 4}],
    }
    outcome = _publish_scenario(final_run=final_run, replay=True)
    assert outcome["error"] == "Gate run attempt changed before publication"
    assert outcome["writes"] == []


@pytest.mark.parametrize("replay", [False, True])
@pytest.mark.parametrize(
    ("drift", "message"),
    [
        ("same-run-attempt", "Gate run attempt changed before publication"),
        ("newer-run", "Gate run 9 was superseded by 10"),
        ("pr-head", "PR head no longer matches Gate head"),
    ],
)
def test_fork_gate_status_revalidates_after_status_pagination(replay, drift, message):
    outcome = _publish_scenario(replay=replay, status_read_drift=drift)
    assert outcome["error"] == message
    assert outcome["writes"] == []


def test_fork_gate_status_deferred_same_repo_publishes_missing_status():
    missing = _publish_scenario(same_repo=True)
    assert missing["result"]["state"] == "success"
    assert len(missing["writes"]) == 1
    assert missing["writes"][0]["sha"] == "abc"

    bound = _publish_scenario(same_repo=True, replay=True)
    assert bound["result"]["state"] == "success"
    assert bound["writes"] == []

    fork_replay = _publish_scenario(replay=True)
    assert fork_replay["result"]["state"] == "success"
    assert fork_replay["writes"] == []


def test_fork_gate_status_upgrades_pending_status_bound_to_same_run_url():
    """In-progress fork publication uses the run URL; completion must not replay-suppress."""
    outcome = _publish_scenario(bound_state="pending")
    assert outcome["result"]["state"] == "success"
    assert len(outcome["writes"]) == 1
    assert outcome["writes"][0]["state"] == "success"
    assert outcome["writes"][0]["target_url"] == "https://example.test/runs/9"


def test_fork_gate_status_replaces_terminal_status_bound_to_same_run_url():
    """A rerun keeps the run URL; its changed final verdict must not replay-suppress."""
    for stale_state in ("failure", "error"):
        outcome = _publish_scenario(bound_state=stale_state)
        assert outcome["result"]["state"] == "success", outcome
        assert len(outcome["writes"]) == 1, outcome
        assert outcome["writes"][0]["state"] == "success", outcome


def test_same_repo_leaves_bound_status_alone_when_state_differs_from_final_verdict():
    for differing_state in ("failure", "error"):
        outcome = _publish_scenario(same_repo=True, bound_state=differing_state)
        assert outcome["result"]["state"] == "success", outcome
        assert outcome["writes"] == [], outcome


@pytest.mark.parametrize("conclusion", ["success", "failure"])
def test_same_repo_replaces_a_fallback_pending_of_a_finished_run(conclusion):
    """The Gate falls back to pending without a verdict; nothing else would replace it."""
    outcome = _publish_scenario(
        same_repo=True, bound_state="pending", run_fields={"conclusion": conclusion}
    )
    assert [write["state"] for write in outcome["writes"]] == [conclusion], outcome


@pytest.mark.parametrize(
    "case",
    [
        {"run_fields": {"conclusion": "cancelled"}},
        {
            "run_fields": {"conclusion": "failure"},
            "extra_jobs": [{"name": "test", "status": "completed", "conclusion": "cancelled"}],
        },
    ],
)
def test_same_repo_keeps_the_pending_of_a_cancelled_run_that_awaits_a_rerun(case):
    outcome = _publish_scenario(same_repo=True, bound_state="pending", **case)
    assert outcome["writes"] == [], outcome


@pytest.mark.parametrize("publisher_script", [HELPER, TEMPLATE_HELPER], ids=["source", "consumer"])
@pytest.mark.parametrize("same_repo", [False, True], ids=["fork", "same-repository"])
@pytest.mark.parametrize(
    ("previous_verdict", "verdict"),
    [("success", "success"), ("failure", "success"), ("failure", "failure")],
)
def test_a_status_from_an_earlier_attempt_does_not_stand_for_the_rerun(
    publisher_script, same_repo, previous_verdict, verdict
):
    """A rerun keeps the run ID and URL, so only the status time tells the attempts apart."""
    rerun = {
        "run_attempt": 2,
        "run_started_at": "2027-01-01T01:00:00Z",
        "conclusion": verdict,
    }
    before = _publish_scenario(
        publisher_script=publisher_script,
        same_repo=same_repo,
        bound_state=previous_verdict,
        summary_conclusion=verdict,
        run_fields=rerun,
        status_created_at="2027-01-01T00:59:59Z",
        publisher_attempt="3",
    )
    assert before["jobReads"] == [[9, 2]], before
    assert [(write["sha"], write["state"], write["target_url"]) for write in before["writes"]] == [
        ("abc", verdict, "https://example.test/runs/9")
    ], before
    assert before["receipts"] == [
        {
            "schema": "gate-fork-status/v1",
            "repository": "stranske/Workflows",
            "head": "abc",
            "pr": 4,
            "gate_run_id": 9,
            "gate_run_attempt": 2,
            "publisher_run_id": 99,
            "publisher_run_attempt": 3,
            "status_id": 123,
        }
    ], before

    during = _publish_scenario(
        publisher_script=publisher_script,
        same_repo=same_repo,
        bound_state=verdict,
        summary_conclusion=verdict,
        run_fields=rerun,
        # GitHub can report the run start and the status creation in the same second.
        status_created_at=rerun["run_started_at"],
        publisher_attempt="3",
    )
    assert during["result"]["state"] == verdict, during
    assert during["writes"] == [], during
    assert during["receipts"] == [], during


@pytest.mark.parametrize("same_repo", [False, True], ids=["fork", "same-repository"])
def test_a_status_without_a_creation_time_cannot_suppress_rerun_publication(same_repo):
    outcome = _publish_scenario(
        same_repo=same_repo,
        bound_state="success",
        run_fields={"run_attempt": 2, "run_started_at": "2027-01-01T01:00:00Z"},
    )

    assert [write["state"] for write in outcome["writes"]] == ["success"], outcome
    assert [(r["gate_run_attempt"], r["status_id"]) for r in outcome["receipts"]] == [(2, 123)]


def test_a_rerun_in_progress_replaces_the_earlier_green_status_on_a_fork():
    outcome = _publish_scenario(
        bound_state="success",
        run_fields={
            "run_attempt": 2,
            "run_started_at": "2027-01-01T01:00:00Z",
            "status": "in_progress",
            "conclusion": None,
        },
        status_created_at="2027-01-01T00:30:00Z",
    )
    assert [write["state"] for write in outcome["writes"]] == ["pending"], outcome


def test_a_verdict_hidden_by_the_pending_placeholder_is_published_again():
    """This is what clears the placeholder of agents-gate-pending.yml (#6573)."""
    outcome = _publish_scenario(same_repo=True, replay=True, hidden_by_placeholder=True)
    assert [(write["state"], write["target_url"]) for write in outcome["writes"]] == [
        ("success", "https://example.test/runs/9")
    ], outcome


def test_publish_bound_commit_status_revalidates_after_rate_limit_wait():
    source = f"""
const helper = require({json.dumps(str(HELPER))});
let attempts = 0;
let validations = 0;
const failures = [];
const rateLimit = Object.assign(new Error('API rate limit exceeded'), {{
  status: 403,
  response: {{ headers: {{ 'x-ratelimit-reset': String(Math.floor(Date.now() / 1000) + 2) }} }},
}});
const retry = {{
  withRetry: async (fn) => {{
    attempts += 1;
    if (attempts === 1) throw rateLimit;
    return fn({{ rest: {{ repos: {{ createCommitStatus: async params => ({{data: {{id: 7, ...params}}}}) }} }} }});
  }},
}};
const core = {{ warning() {{}}, setFailed(msg) {{ failures.push(String(msg)); }} }};
const params = {{
  owner: 'stranske', repo: 'Workflows', sha: 'abc', state: 'success',
  context: 'Gate / gate', description: 'ok', target_url: 'https://example.test/runs/9',
}};
(async () => {{
  try {{
    await helper.publishBoundCommitStatus({{
      retry, core, params,
      validationFn: async () => {{
        validations += 1;
        throw new Error('Gate run 9 was superseded by 10');
      }},
    }});
    process.stdout.write(JSON.stringify({{error: 'expected validation failure'}}));
  }} catch (error) {{
    process.stdout.write(JSON.stringify({{error: error.message, attempts, validations, failures}}));
  }}
}})();
"""
    completed = subprocess.run(["node", "-e", source], check=True, capture_output=True, text=True)
    outcome = json.loads(completed.stdout)
    assert outcome["error"] == "Gate run 9 was superseded by 10"
    assert outcome["attempts"] == 1
    assert outcome["validations"] == 1
    assert len(outcome["failures"]) == 1
    assert "aborted after quota reset wait" in outcome["failures"][0]


def test_fork_gate_status_same_repo_workflow_change_preserves_and_publishes_success():
    """Same-repo PRs modifying workflow/script controls must not be overwritten with error."""
    jobs = [{"name": "summary", "status": "completed", "conclusion": "success"}]
    source = f"""
const helper = require({json.dumps(str(HELPER))});
const run = {{
  id: 9,
  workflow_id: 7,
  event: 'pull_request',
  name: 'Gate',
  repository: {{id: 1}},
  head_repository: {{id: 1}},
  head_sha: 'abc',
  run_attempt: 1,
  run_number: 5,
  status: 'completed',
  conclusion: 'success',
  html_url: 'https://example.test/runs/9',
  pull_requests: [{{number: 4}}],
}};
const pr = {{
  number: 4,
  state: 'open',
  changed_files: 1,
  base: {{repo: {{id: 1}}, ref: 'main'}},
  head: {{repo: {{id: 1}}, sha: 'abc'}},
}};
async function runCase(existingStatuses) {{
  process.env.GITHUB_RUN_ATTEMPT = '2';
  const writes = [];
  let listFilesCalls = 0;
  const github = {{
    paginate: async (method, params) => (await method(params)).data,
    rest: {{
      actions: {{
        getWorkflowRun: async () => ({{data: run}}),
        getWorkflow: async () => ({{data: {{id: 7, path: '.github/workflows/pr-00-gate.yml'}}}}),
        listJobsForWorkflowRunAttempt: async () => ({{data: {json.dumps(jobs)}}}),
        listWorkflowRuns: async () => ({{data: [run]}}),
      }},
      pulls: {{
        get: async () => ({{data: pr}}),
        list: async () => ({{data: [pr]}}),
        listFiles: async () => {{
          listFilesCalls += 1;
          return {{data: [{{filename: '.github/workflows/pr-00-gate.yml', status: 'modified'}}]}};
        }},
      }},
      repos: {{
        listCommitStatusesForRef: async () => ({{data: existingStatuses}}),
        createCommitStatus: async params => {{
          writes.push(params);
          return {{data: {{...params, id: 123}}}};
        }},
      }},
    }},
  }};
  const core = {{info() {{}}, warning() {{}}, notice() {{}}, setFailed() {{}}}};
  const result = await helper.publishGateForkStatus({{
    github,
    core,
    context: {{
      repo: {{owner: 'stranske', repo: 'Workflows'}},
      runId: 99,
      payload: {{workflow_run: {{id: 9}}, repository: {{id: 1, default_branch: 'main'}}}},
    }},
  }});
  return {{result, writes, listFilesCalls}};
}}
(async () => {{
  const missing = await runCase([]);
  const existing = await runCase([{{
    context: 'Gate / gate',
    state: 'success',
    target_url: 'https://example.test/runs/9',
  }}]);
  const direct = helper.publicationState({{
    run: {{status: 'completed', conclusion: 'success'}},
    jobs: {json.dumps(jobs)},
    changedFiles: ['.github/workflows/pr-00-gate.yml'],
    sameRepository: true,
  }});
  process.stdout.write(JSON.stringify({{missing, existing, direct}}));
}})();
"""
    completed = subprocess.run(["node", "-e", source], check=True, capture_output=True, text=True)
    outcome = json.loads(completed.stdout)
    assert outcome["direct"]["state"] == "success"
    assert outcome["missing"]["result"]["state"] == "success"
    assert len(outcome["missing"]["writes"]) == 1
    assert outcome["missing"]["writes"][0]["state"] == "success"
    assert outcome["missing"]["listFilesCalls"] == 0
    assert outcome["existing"]["result"]["state"] == "success"
    assert outcome["existing"]["writes"] == []


def test_fork_gate_status_waits_once_for_quota_reset_on_reads_and_skips_if_published_during_wait():
    """Quota recovery suppresses duplicate writes only for the current Gate attempt."""
    source = f"""
const helper = require({json.dumps(str(HELPER))});
const run = {{
  id: 9,
  workflow_id: 7,
  event: 'pull_request',
  name: 'Gate',
  repository: {{id: 1}},
  head_repository: {{id: 1}},
  head_sha: 'abc',
  run_attempt: 2,
  run_started_at: '2027-01-01T01:00:00Z',
  run_number: 5,
  status: 'completed',
  conclusion: 'success',
  html_url: 'https://example.test/runs/9',
  pull_requests: [{{number: 4}}],
}};
const pr = {{
  number: 4,
  state: 'open',
  changed_files: 1,
  base: {{repo: {{id: 1}}, ref: 'main'}},
  head: {{repo: {{id: 1}}, sha: 'abc'}},
}};
function rateLimitError() {{
  return Object.assign(new Error('API rate limit exceeded'), {{
    status: 403,
    response: {{
      headers: {{
        'x-ratelimit-remaining': '0',
        'x-ratelimit-reset': String(Math.floor(Date.now() / 1000)),
      }},
    }},
  }});
}}
async function runScenario(mode, statusAfterWriteFailure = null) {{
  process.env.GITHUB_RUN_ATTEMPT = '2';
  let runReads = 0;
  let writeAttempts = 0;
  const writes = [];
  const warnings = [];
  const failures = [];
  const receipts = [];
  const github = {{
    paginate: async (method, params) => (await method(params)).data,
    rest: {{
      actions: {{
        getWorkflowRun: async () => {{
          runReads += 1;
          if (mode === 'read-rate-limit-then-ok' && runReads === 1) throw rateLimitError();
          if (mode === 'always-rate-limited') throw rateLimitError();
          return {{data: run}};
        }},
        getWorkflow: async () => ({{data: {{id: 7, path: '.github/workflows/pr-00-gate.yml'}}}}),
        listJobsForWorkflowRunAttempt: async () => ({{
          data: [{{name: 'summary', status: 'completed', conclusion: 'success'}}],
        }}),
        listWorkflowRuns: async () => ({{data: [run]}}),
      }},
      pulls: {{
        get: async () => ({{data: pr}}),
        list: async () => ({{data: [pr]}}),
        listFiles: async () => ({{data: [{{filename: 'src/app.js', status: 'modified'}}]}}),
      }},
      repos: {{
        listCommitStatusesForRef: async () => {{
          if (statusAfterWriteFailure && writeAttempts === 1) {{
            return {{data: [{{
              context: 'Gate / gate',
              state: 'success',
              target_url: 'https://example.test/runs/9',
              created_at: statusAfterWriteFailure,
            }}]}};
          }}
          return {{data: []}};
        }},
        createCommitStatus: async params => {{
          writeAttempts += 1;
          if (statusAfterWriteFailure && writeAttempts === 1) {{
            throw rateLimitError();
          }}
          writes.push(params);
          return {{data: {{...params, id: 123}}}};
        }},
      }},
    }},
  }};
  const core = {{
    info(msg) {{
      const prefix = 'GATE_FORK_STATUS_RECEIPT=';
      if (msg.startsWith(prefix)) receipts.push(JSON.parse(msg.slice(prefix.length)));
    }},
    warning(msg) {{ warnings.push(String(msg)); }},
    notice() {{}},
    error() {{}},
    setFailed(msg) {{ failures.push(String(msg)); }},
  }};
  try {{
    const result = await helper.publishGateForkStatus({{
      github,
      core,
      context: {{
        repo: {{owner: 'stranske', repo: 'Workflows'}},
        runId: 99,
        payload: {{workflow_run: {{id: 9}}, repository: {{id: 1, default_branch: 'main'}}}},
      }},
    }});
    return {{result, writes, writeAttempts, runReads, warnings, failures, receipts}};
  }} catch (error) {{
    return {{error: error.message, writes, writeAttempts, runReads, warnings, failures}};
  }}
}}
(async () => {{
  const readRecovered = await runScenario('read-rate-limit-then-ok');
  const skippedAfterWait = await runScenario('write-rate-limit', '2027-01-01T01:10:00Z');
  const publishedAfterWait = await runScenario('write-rate-limit', '2027-01-01T00:30:00Z');
  const stillLimited = await runScenario('always-rate-limited');
  process.stdout.write(JSON.stringify({{readRecovered, skippedAfterWait, publishedAfterWait, stillLimited}}));
}})();
"""
    completed = subprocess.run(["node", "-e", source], check=True, capture_output=True, text=True)
    outcome = json.loads(completed.stdout)

    recovered = outcome["readRecovered"]
    assert recovered["result"]["state"] == "success", recovered
    assert len(recovered["writes"]) == 1, recovered
    assert any("waiting" in warning for warning in recovered["warnings"]), recovered
    assert recovered["failures"] == [], recovered

    skipped = outcome["skippedAfterWait"]
    assert skipped["result"]["state"] == "success", skipped
    assert skipped["writeAttempts"] == 1, skipped
    assert skipped["writes"] == [], skipped
    assert skipped["receipts"] == [], skipped
    assert skipped["failures"] == [], skipped

    published = outcome["publishedAfterWait"]
    assert published["writeAttempts"] == 2, published
    assert [write["state"] for write in published["writes"]] == ["success"], published
    assert [
        (receipt["gate_run_attempt"], receipt["status_id"]) for receipt in published["receipts"]
    ] == [(2, 123)], published
    assert published["failures"] == [], published

    failed = outcome["stillLimited"]
    assert failed["error"] == "API rate limit exceeded", failed
    assert failed["runReads"] == 2, failed
    assert len(failed["failures"]) == 1, failed
    assert "still rate limited after quota reset wait" in failed["failures"][0], failed


def test_fork_gate_status_skips_same_repo_when_no_matching_pr_head():
    outcome = _publish_scenario(same_repo=True, pull_requests=[], open_prs=[])
    assert outcome["result"] == {
        "state": "skipped",
        "description": "No open PR at Gate head",
    }
    assert outcome["writes"] == []
    assert outcome["prReads"] == ["list"]


def test_fork_gate_status_skips_when_zero_open_prs_match_head_sha():
    outcome = _publish_scenario(same_repo=False, pull_requests=[], open_prs=[])
    assert outcome["result"] == {
        "state": "skipped",
        "description": "No open PR at Gate head",
    }
    assert outcome["writes"] == []


def test_fork_gate_status_skips_when_associated_pr_head_differs_and_zero_matching_open_prs():
    mismatched_pr = {
        "number": 4,
        "state": "open",
        "changed_files": 1,
        "base": {"repo": {"id": 1}, "ref": "main"},
        "head": {"repo": {"id": 2}, "sha": "subsequent-commit-sha"},
    }
    outcome = _publish_scenario(
        same_repo=False,
        pull_requests=[{"number": 4}],
        pr=mismatched_pr,
        open_prs=[],
    )
    assert outcome["result"] == {
        "state": "skipped",
        "description": "No open PR at Gate head",
    }
    assert outcome["writes"] == []


def test_fork_gate_status_rejects_ambiguous_matching_open_prs():
    pr2 = {
        "number": 5,
        "state": "open",
        "changed_files": 1,
        "base": {"repo": {"id": 1}, "ref": "main"},
        "head": {"repo": {"id": 2}, "sha": "abc"},
    }
    outcome = _publish_scenario(
        same_repo=False,
        pull_requests=[],
        open_prs=[
            {
                "number": 4,
                "state": "open",
                "changed_files": 1,
                "base": {"repo": {"id": 1}, "ref": "main"},
                "head": {"repo": {"id": 2}, "sha": "abc"},
            },
            pr2,
        ],
    )
    assert outcome["error"] == "Expected one open PR at Gate head abc; found 2"
    assert outcome["writes"] == []


def test_fork_gate_status_rejects_non_default_base_branch():
    outcome = _publish_scenario(base_ref="release")
    assert outcome["error"] == "PR base is not the trusted default branch"
    assert outcome["writes"] == []


def test_fork_gate_status_blocks_changed_control_surface():
    jobs = [{"name": "summary", "status": "completed", "conclusion": "success"}]
    result = _decide(
        {"status": "completed", "conclusion": "success"},
        jobs,
        [".github/workflows/pr-00-gate.yml"],
    )
    assert result["state"] == "error"
    assert "controls changed" in result["description"]


def test_fork_gate_status_blocks_renamed_control_surface():
    collected = _collect_changed_paths(
        {"changed_files": 1},
        [
            {
                "filename": "docs/renamed.yml",
                "previous_filename": ".github/workflows/pr-00-gate.yml",
                "status": "renamed",
            }
        ],
    )
    assert collected == {"result": ["docs/renamed.yml", ".github/workflows/pr-00-gate.yml"]}
    jobs = [{"name": "summary", "status": "completed", "conclusion": "success"}]
    result = _decide(
        {"status": "completed", "conclusion": "success"},
        jobs,
        collected["result"],
    )
    assert result["state"] == "error"


@pytest.mark.parametrize(
    ("pr", "files", "message"),
    [
        ({"changed_files": 2}, [{"filename": "src/a.py"}], "incomplete"),
        (
            {"changed_files": 2},
            [{"filename": "src/a.py"}, {"filename": "src/a.py"}],
            "malformed or duplicated",
        ),
        (
            {"changed_files": 1},
            [{"filename": "src/new.py", "status": "renamed"}],
            "previous_filename",
        ),
    ],
)
def test_fork_gate_status_rejects_incomplete_or_malformed_file_evidence(pr, files, message):
    assert message in _collect_changed_paths(pr, files)["error"]


def test_fork_gate_status_accepts_complete_3000_file_listing():
    files = [{"filename": f"src/{index}.py"} for index in range(3000)]
    assert _collect_changed_paths({"changed_files": 3000}, files)["result"] == [
        file["filename"] for file in files
    ]


def test_fork_gate_status_binding_rejects_stale_head_sha():
    source = f"""
const helper = require({json.dumps(str(HELPER))});
try {{
  helper.validateBinding({{
    run: {{event: 'pull_request', name: 'Gate', workflow_id: 7, repository: {{id: 1}}, head_repository: {{id: 2}}, head_sha: 'old'}},
    workflow: {{id: 7, path: '.github/workflows/pr-00-gate.yml'}},
    pr: {{state: 'open', base: {{repo: {{id: 1}}, ref: 'main'}}, head: {{repo: {{id: 2}}, sha: 'new'}}}},
    repository: {{id: 1, default_branch: 'main'}},
  }});
  process.exit(2);
}} catch (error) {{
  process.stdout.write(error.message);
}}
"""
    completed = subprocess.run(["node", "-e", source], check=True, capture_output=True, text=True)
    assert completed.stdout == "PR head no longer matches Gate head"


def test_fork_gate_status_rejects_attempt_or_status_drift_before_write():
    source = f"""
const helper = require({json.dumps(str(HELPER))});
const first = {{id: 9, workflow_id: 7, head_sha: 'abc', run_attempt: 1, status: 'completed', conclusion: 'success'}};
for (const changed of [
  {{...first, run_attempt: 2}},
  {{...first, status: 'in_progress', conclusion: null}},
]) {{
  try {{
    helper.assertRunUnchanged(helper.runSnapshot(first), changed);
    process.stdout.write('accepted\\n');
  }} catch (error) {{
    process.stdout.write(error.message + '\\n');
  }}
}}
"""
    completed = subprocess.run(["node", "-e", source], check=True, capture_output=True, text=True)
    lines = completed.stdout.splitlines()
    assert lines == [
        "Gate run attempt changed before publication",
        "Gate run status changed before publication",
    ]


def test_publisher_receipt_binds_status_and_both_run_attempts():
    result = _publish_scenario()
    assert result["receipts"] == [
        {
            "schema": "gate-fork-status/v1",
            "repository": "stranske/Workflows",
            "head": "abc",
            "pr": 4,
            "gate_run_id": 9,
            "gate_run_attempt": 1,
            "publisher_run_id": 99,
            "publisher_run_attempt": 2,
            "status_id": 123,
        }
    ]
    assert _publish_scenario(replay=True)["receipts"] == []


@pytest.mark.parametrize("publisher_attempt", ["", "0", "not-an-attempt"])
def test_publisher_requires_real_environment_attempt_before_writing(publisher_attempt):
    result = _publish_scenario(publisher_attempt=publisher_attempt)
    assert "error" in result
    assert "Publisher run attempt is missing or invalid" in result["error"]
    assert result["writes"] == []


@pytest.mark.parametrize(
    "run_conclusion,summary_conclusion",
    [("cancelled", "success"), ("success", "cancelled"), ("cancelled", "skipped")],
)
def test_fork_gate_status_never_publishes_success_for_cancelled_current_run(
    run_conclusion, summary_conclusion
):
    result = _decide(
        {"status": "completed", "conclusion": run_conclusion},
        [{"name": "summary", "status": "completed", "conclusion": summary_conclusion}],
        ["src/app.py"],
    )
    assert result["state"] == "failure"
