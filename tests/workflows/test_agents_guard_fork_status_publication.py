import json
import pathlib
import subprocess

import pytest
import yaml

ROOT = pathlib.Path(__file__).parents[2]
HELPER = ROOT / ".github/scripts/agents-guard-fork-status-publication.js"
TEMPLATE_HELPER = (
    ROOT / "templates/consumer-repo/.github/scripts/agents-guard-fork-status-publication.js"
)
WORKFLOW = ROOT / ".github/workflows/agents-guard-fork-status.yml"
TEMPLATE_WORKFLOW = ROOT / "templates/consumer-repo/.github/workflows/agents-guard-fork-status.yml"
SUPPORTED_GUARD_NAMES = ("guard",)


def _decide(run, jobs, changed_files):
    for job in jobs:
        if job.get("name") == "guard" and "steps" not in job:
            job["steps"] = [
                {"name": "Check event eligibility", "status": "completed", "conclusion": "success"},
                {
                    "name": "Evaluate protected file changes",
                    "status": "completed",
                    "conclusion": "success",
                },
            ]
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
    initial_run_override=None,
    same_repo=False,
    replay=False,
    guard_name="guard",
    base_ref="main",
    status_read_drift=None,
    publisher_attempt="2",
    deny_write=False,
    run_pull_requests=None,
    open_prs=None,
    statuses=None,
    labels=None,
    files=None,
    target_run=None,
    target_lookup_error=False,
    evaluate_status="completed",
    evaluate_conclusion="success",
    run_conclusion="success",
    job_conclusion="success",
    evaluated_labels=None,
    policy_receipt_step=True,
    policy_receipt_steps=None,
    final_labels=None,
    registry_text=None,
    registry_mode=None,
):
    initial_run = {
        "id": 9,
        "workflow_id": 7,
        "event": "pull_request",
        "name": "Health 45 Agents Guard",
        "repository": {"id": 1},
        "head_repository": {"id": 1 if same_repo else 2},
        "head_sha": "abc",
        "run_attempt": 1,
        "run_number": 5,
        "status": "completed",
        "conclusion": run_conclusion,
        "html_url": "https://example.test/runs/9",
        "pull_requests": run_pull_requests if run_pull_requests is not None else [{"number": 4}],
    }
    pr = {
        "number": 4,
        "state": "open",
        "changed_files": 1,
        "labels": [] if labels is None else labels,
        "base": {"repo": {"id": 1}, "ref": base_ref, "sha": "b" * 40},
        "head": {"repo": {"id": 1 if same_repo else 2}, "sha": "abc"},
    }
    scenario = {
        "initialRun": initial_run_override or initial_run,
        "finalRun": final_run or initial_run_override or initial_run,
        "pr": pr,
        "statuses": (
            statuses
            if statuses is not None
            else (
                [
                    {
                        "context": "Health 45 Agents Guard / guard",
                        "state": "success",
                        "description": "[guard-pr:4] Trusted Agents Guard completed succes... [guard-policy-sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855]",
                        "target_url": "https://example.test/runs/9",
                    }
                ]
                if replay
                else []
            )
        ),
        "statusReadDrift": status_read_drift,
        "jobs": [
            {
                "name": guard_name,
                "status": "completed",
                "conclusion": job_conclusion,
                "steps": [
                    {
                        "name": "Check event eligibility",
                        "status": "completed",
                        "conclusion": "success",
                    },
                    {
                        "name": "Evaluate protected file changes",
                        "status": evaluate_status,
                        "conclusion": evaluate_conclusion,
                    },
                ],
            }
        ],
        "denyWrite": deny_write,
        "openPrs": open_prs,
        "files": files,
        "targetRun": target_run,
        "targetLookupError": target_lookup_error,
        "evaluatedLabels": evaluated_labels,
        "policyReceiptStep": policy_receipt_step,
        "policyReceiptSteps": policy_receipt_steps,
        "finalLabels": final_labels,
        "registryMode": registry_mode,
        "registryText": (
            registry_text
            if registry_text is not None
            else (ROOT / ".github/agents/registry.yml").read_text()
        ),
    }
    source = f"""
const helper = require({json.dumps(str(HELPER))});
const scenario = {json.dumps(scenario)};
if (scenario.policyReceiptStep) {{
  const labels = scenario.evaluatedLabels === null ? scenario.pr.labels : scenario.evaluatedLabels;
  const routing = helper.routingLabelsFromRegistry(scenario.registryText);
  const names = [...new Set(labels.map(label => {{const raw=label.name;const key=raw.trim().toLowerCase();return routing.has(key)?key:raw.toLowerCase()==='agents:allow-change'?'agents:allow-change':'';}}).filter(Boolean))].sort();
  const digest = require('crypto').createHash('sha256').update(names.join(String.fromCharCode(10))).digest('hex');
  scenario.jobs[0].steps.push({{name:'Evaluated policy labels sha256:'+digest,status:'completed',conclusion:'success'}});
}}
scenario.jobs[0].steps.push(...(scenario.policyReceiptSteps || []));
process.env.GITHUB_RUN_ATTEMPT = {json.dumps(publisher_attempt)};
let runReads = 0;
let statusRead = false;
let currentRun = scenario.finalRun;
let currentPr = scenario.pr;
const writes = [];
const receipts = [];
const endpoint = value => async () => ({{data: value}});
const github = {{
  paginate: async (method, params) => (await method(params)).data,
  rest: {{
    actions: {{
      getWorkflowRun: async params => {{
        if (Number(params.run_id) !== 9 && scenario.targetLookupError) throw Error('target lookup failed');
        return {{data: Number(params.run_id) === 9
          ? (runReads++ === 0 ? scenario.initialRun : currentRun)
          : scenario.targetRun}};
      }},
      getWorkflow: endpoint({{id: 7, path: '.github/workflows/agents-guard.yml'}}),
      listJobsForWorkflowRunAttempt: endpoint(scenario.jobs),
      listWorkflowRuns: async () => ({{data: statusRead && scenario.statusReadDrift === 'newer-run'
        ? [scenario.initialRun, {{...scenario.initialRun, id: 10, run_number: 6}}]
        : statusRead && scenario.statusReadDrift === 'same-id-newer-attempt'
          ? [scenario.initialRun, {{...scenario.initialRun, run_attempt: 2}}]
          : [scenario.initialRun]}}),
    }},
    pulls: {{
      get: async () => ({{data: currentPr}}),
      list: endpoint(scenario.openPrs === null ? [scenario.pr] : scenario.openPrs),
      listFiles: async () => {{
        if (scenario.finalLabels !== null) currentPr = {{...currentPr, labels: scenario.finalLabels}};
        return {{data:scenario.files || [{{filename:'src/app.js',status:'modified'}}]}};
      }},
    }},
    repos: {{
      getContent: async params => {{if(scenario.registryMode === 'denied') throw Object.assign(Error('registry unavailable'), {{status:404}}); if(scenario.registryMode === 'malformed') return {{data:{{type:'file',encoding:'none'}}}}; if(params.ref !== 'b'.repeat(40) || params.path !== '.github/agents/registry.yml') throw Error('untrusted registry ref');return {{data:{{type:'file',encoding:'base64',content:Buffer.from(scenario.registryText).toString('base64')}}}};}},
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
      createCommitStatus: async params => {{ writes.push(params); if (scenario.denyWrite) throw Error('denied status write'); return {{data: {{...params, id: 123}}}}; }},
    }},
  }},
}};
const core = {{info: text => {{if (text.startsWith('AGENTS_GUARD_FORK_STATUS_RECEIPT=')) receipts.push(JSON.parse(text.split('=')[1]));}}, notice: () => {{}}}};
(async () => {{
  try {{
    const result = await helper.publishGuardForkStatus({{
      github,
      core,
      context: {{
        repo: {{owner: 'stranske', repo: 'Workflows'}},
        runId: 99,
        payload: {{workflow_run: {{id: 9}}, repository: {{id: 1, default_branch: 'main'}}}},
      }},
    }});
    process.stdout.write(JSON.stringify({{result, writes, receipts}}));
  }} catch (error) {{
    process.stdout.write(JSON.stringify({{error: error.message, writes}}));
  }}
}})();
"""
    completed = subprocess.run(["node", "-e", source], check=True, capture_output=True, text=True)
    return json.loads(completed.stdout)


def test_agents_guard_fork_status_publisher_has_trusted_minimal_permissions():
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert data["permissions"] == {"actions": "read", "contents": "read"}
    assert data["jobs"]["classify"]["permissions"] == {"actions": "read"}
    assert data["jobs"]["publish"]["permissions"] == {
        "actions": "read",
        "contents": "read",
        "pull-requests": "read",
        "statuses": "write",
    }
    setup = data["jobs"]["classify"]["steps"][0]
    assert (
        setup["uses"]
        == "stranske/Workflows/.github/actions/setup-api-client@ab8017a10e387869e0f73ee07f3b7f634e45ea07"
    )
    assert setup["with"] == {"github_token": "${{ github.token }}", "skip_deps": True}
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
    assert "Same-repository PR reconciliation" in helper
    assert "createTokenAwareRetry" in helper
    assert "env: {}" in helper
    assert "maxRetries: 0" in helper


@pytest.mark.parametrize("guard_name", SUPPORTED_GUARD_NAMES)
def test_agents_guard_fork_status_requires_explicit_success_and_complete_guard(guard_name):
    jobs = [{"name": guard_name, "status": "completed", "conclusion": "success"}]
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
            [{"name": guard_name, "status": "completed", "conclusion": "failure"}],
            ["src/app.py"],
        )["state"]
        == "failure"
    )


@pytest.mark.parametrize("guard_name", SUPPORTED_GUARD_NAMES)
def test_agents_guard_fork_status_publishes_success_once_for_bound_evidence(guard_name):
    outcome = _publish_scenario(guard_name=guard_name)
    assert outcome["result"]["state"] == "success"
    assert len(outcome["writes"]) == 1
    assert outcome["writes"][0]["sha"] == "abc"
    assert outcome["writes"][0]["context"] == "Health 45 Agents Guard / guard"


@pytest.mark.parametrize(
    "jobs",
    [
        [],
        [
            {"name": "guard", "status": "completed", "conclusion": "success"},
            {"name": "guard", "status": "completed", "conclusion": "success"},
        ],
        [
            {"name": "guard-other", "status": "completed", "conclusion": "success"},
            {"name": "guard-other", "status": "completed", "conclusion": "success"},
        ],
        [
            {"name": "guard", "status": "completed", "conclusion": "success"},
            {"name": "guard-other", "status": "completed", "conclusion": "success"},
        ],
        [{"name": "Guard", "status": "completed", "conclusion": "success"}],
        [{"name": "Guard-Other", "status": "completed", "conclusion": "success"}],
        [{"name": " gate-guard ", "status": "completed", "conclusion": "success"}],
        [{"name": "gate-guard (3.12)", "status": "completed", "conclusion": "success"}],
        [
            {
                "name": "Health 45 Agents Guard / guard-guard",
                "status": "completed",
                "conclusion": "success",
            }
        ],
    ],
)
def test_agents_guard_fork_status_rejects_missing_ambiguous_or_lookalike_guard(jobs):
    result = _decide({"status": "completed", "conclusion": "success"}, jobs, ["src/app.py"])
    assert result["state"] == "error"
    assert result["description"] == "Agents Guard job set is missing or incomplete"


def test_agents_guard_fork_status_source_and_template_helpers_match():
    assert HELPER.read_bytes() == TEMPLATE_HELPER.read_bytes()
    root_data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    template_data = yaml.safe_load(TEMPLATE_WORKFLOW.read_text(encoding="utf-8"))
    assert root_data["name"] == template_data["name"]
    assert root_data["permissions"] == template_data["permissions"]
    root_on = root_data.get("on", root_data.get(True, {}))
    template_on = template_data.get("on", template_data.get(True, {}))
    assert root_on["workflow_run"] == template_on["workflow_run"]
    assert "workflow_dispatch" not in template_on
    root_classify = {k: v for k, v in root_data["jobs"]["classify"].items() if k != "if"}
    assert root_classify == template_data["jobs"]["classify"]
    assert root_data["jobs"]["publish"] == template_data["jobs"]["publish"]
    assert set(template_data["jobs"]) == {"classify", "publish"}


def test_agents_guard_fork_status_revalidates_replayed_status_before_returning():
    final_run = {
        "id": 9,
        "workflow_id": 7,
        "event": "pull_request",
        "name": "Health 45 Agents Guard",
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
    assert outcome["error"] == "Agents Guard run is not completed"
    assert outcome["writes"] == []


@pytest.mark.parametrize("replay", [False, True])
@pytest.mark.parametrize(
    ("drift", "message"),
    [
        ("same-run-attempt", "Agents Guard run attempt changed before publication"),
        ("newer-run", "Agents Guard run 9 was superseded by 10"),
        ("pr-head", "PR head no longer matches Agents Guard head"),
    ],
)
def test_agents_guard_fork_status_revalidates_after_status_pagination(replay, drift, message):
    outcome = _publish_scenario(replay=replay, status_read_drift=drift)
    if drift == "same-run-attempt":
        assert outcome["error"] == "Agents Guard run is not completed"
    else:
        assert outcome["error"] == message
    assert outcome["writes"] == []


def test_agents_guard_fork_status_resolves_empty_workflow_run_prs_only_when_head_is_unique():
    unique = _publish_scenario(run_pull_requests=[], open_prs=None)
    assert unique["result"]["state"] == "success"
    assert len(unique["writes"]) == 1

    no_match = _publish_scenario(run_pull_requests=[], open_prs=[])
    assert no_match["error"] == "Expected one open PR at Agents Guard head abc; found 0"
    assert no_match["writes"] == []

    ambiguous = _publish_scenario(
        run_pull_requests=[],
        open_prs=[
            {"number": 4, "state": "open", "head": {"sha": "abc"}},
            {"number": 5, "state": "open", "head": {"sha": "abc"}},
        ],
    )
    assert ambiguous["error"] == "Expected one open PR at Agents Guard head abc; found 2"
    assert ambiguous["writes"] == []


def test_agents_guard_fork_status_skips_same_repo_and_reuses_identical_status():
    same_repo = _publish_scenario(same_repo=True)
    assert same_repo["result"] == {
        "state": "skipped",
        "description": "Same-repository PR reconciliation",
    }
    # Reconciliation must not manufacture a required success when none exists.
    assert same_repo["writes"] == []

    replay = _publish_scenario(replay=True)
    assert replay["result"]["state"] == "success"
    assert replay["writes"] == []


def test_agents_guard_fork_status_rejects_non_default_base_branch():
    outcome = _publish_scenario(base_ref="release")
    assert outcome["error"] == "PR base is not the trusted default branch"
    assert outcome["writes"] == []


def test_agents_guard_fork_status_rejects_base_bound_label_event_and_denied_write():
    source = f"""
const helper = require({json.dumps(str(HELPER))});
for (const event of ['pull_request_target', 'workflow_dispatch']) {{
  try {{
    helper.validateBinding({{
      run: {{event, name: 'Health 45 Agents Guard', workflow_id: 7, repository: {{id: 1}}, head_repository: {{id: 2}}, head_sha: 'abc'}},
      workflow: {{id: 7, path: '.github/workflows/agents-guard.yml'}},
      pr: {{state: 'open', base: {{repo: {{id: 1}}, ref: 'main'}}, head: {{repo: {{id: 2}}, sha: 'abc'}}}},
      repository: {{id: 1, default_branch: 'main'}},
    }});
    process.stdout.write('accepted\\n');
  }} catch (error) {{ process.stdout.write(error.message + '\\n'); }}
}}
"""
    completed = subprocess.run(["node", "-e", source], check=True, capture_output=True, text=True)
    assert completed.stdout.splitlines() == [
        "Unexpected Agents Guard event pull_request_target",
        "Unexpected Agents Guard event workflow_dispatch",
    ]
    outcome = _publish_scenario(deny_write=True)
    assert outcome["error"] == "denied status write"
    assert len(outcome["writes"]) == 1


def test_agents_guard_fork_status_blocks_changed_control_surface():
    jobs = [{"name": "guard", "status": "completed", "conclusion": "success"}]
    result = _decide(
        {"status": "completed", "conclusion": "success"},
        jobs,
        [".github/workflows/agents-guard.yml"],
    )
    assert result["state"] == "error"
    assert "controls changed" in result["description"]


def test_agents_guard_fork_status_blocks_renamed_control_surface():
    collected = _collect_changed_paths(
        {"changed_files": 1},
        [
            {
                "filename": "docs/renamed.yml",
                "previous_filename": ".github/workflows/agents-guard.yml",
                "status": "renamed",
            }
        ],
    )
    assert collected == {"result": ["docs/renamed.yml", ".github/workflows/agents-guard.yml"]}
    jobs = [{"name": "guard", "status": "completed", "conclusion": "success"}]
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
def test_agents_guard_fork_status_rejects_incomplete_or_malformed_file_evidence(pr, files, message):
    assert message in _collect_changed_paths(pr, files)["error"]


def test_agents_guard_fork_status_accepts_complete_3000_file_listing():
    files = [{"filename": f"src/{index}.py"} for index in range(3000)]
    assert _collect_changed_paths({"changed_files": 3000}, files)["result"] == [
        file["filename"] for file in files
    ]


def test_agents_guard_fork_status_binding_rejects_stale_head_sha():
    source = f"""
const helper = require({json.dumps(str(HELPER))});
try {{
  helper.validateBinding({{
    run: {{event: 'pull_request', name: 'Health 45 Agents Guard', workflow_id: 7, repository: {{id: 1}}, head_repository: {{id: 2}}, head_sha: 'old'}},
    workflow: {{id: 7, path: '.github/workflows/agents-guard.yml'}},
    pr: {{state: 'open', base: {{repo: {{id: 1}}, ref: 'main'}}, head: {{repo: {{id: 2}}, sha: 'new'}}}},
    repository: {{id: 1, default_branch: 'main'}},
  }});
  process.exit(2);
}} catch (error) {{
  process.stdout.write(error.message);
}}
"""
    completed = subprocess.run(["node", "-e", source], check=True, capture_output=True, text=True)
    assert completed.stdout == "PR head no longer matches Agents Guard head"


def test_agents_guard_fork_status_rejects_attempt_or_status_drift_before_write():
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
        "Agents Guard run attempt changed before publication",
        "Agents Guard run status changed before publication",
    ]


def test_publisher_receipt_binds_status_and_both_run_attempts():
    result = _publish_scenario()
    assert result["receipts"] == [
        {
            "schema": "agents-guard-fork-status/v1",
            "repository": "stranske/Workflows",
            "head": "abc",
            "pr": 4,
            "guard_run_id": 9,
            "guard_run_attempt": 1,
            "publisher_run_id": 99,
            "publisher_run_attempt": 2,
            "status_id": 123,
        }
    ]
    assert result["writes"][0]["description"].endswith(
        "[guard-policy-sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855]"
    )
    assert _publish_scenario(replay=True)["receipts"] == []


@pytest.mark.parametrize("publisher_attempt", ["", "0", "not-an-attempt"])
def test_publisher_requires_real_environment_attempt_before_writing(publisher_attempt):
    result = _publish_scenario(publisher_attempt=publisher_attempt)
    assert "error" in result
    assert "Publisher run attempt is missing or invalid" in result["error"]
    assert result["writes"] == []


def test_agents_guard_fork_status_noop_preserves_existing_failure_but_evaluated_success_can_replace_it():
    previous_failure = [
        {
            "context": "Health 45 Agents Guard / guard",
            "state": "failure",
            "target_url": "https://example.test/runs/old",
        }
    ]
    no_op = _publish_scenario(
        statuses=previous_failure, evaluate_status="completed", evaluate_conclusion="skipped"
    )
    assert no_op["result"]["state"] == "success"
    assert no_op["writes"] == []

    evaluated = _publish_scenario(statuses=previous_failure)
    assert evaluated["result"]["state"] == "success"
    assert len(evaluated["writes"]) == 1


def test_agents_guard_fork_status_noop_creates_missing_required_status():
    no_op = _publish_scenario(evaluate_status="completed", evaluate_conclusion="skipped")
    assert no_op["result"]["state"] == "success"
    # A trusted fork no-op establishes the initially missing required context.
    assert len(no_op["writes"]) == 1


def test_agents_guard_fork_noop_requires_current_ineligible_policy_when_context_is_absent():
    routing_labels = [{"name": "agent:codex"}]
    newly_eligible = _publish_scenario(
        labels=routing_labels,
        evaluate_status="completed",
        evaluate_conclusion="skipped",
    )
    assert newly_eligible["result"]["state"] == "failure"
    assert [write["state"] for write in newly_eligible["writes"]] == ["failure"]
    assert "routing is now eligible" in newly_eligible["writes"][0]["description"]

    still_ineligible = _publish_scenario(
        labels=[], evaluate_status="completed", evaluate_conclusion="skipped"
    )
    assert still_ineligible["result"]["state"] == "success"
    assert [write["state"] for write in still_ineligible["writes"]] == ["success"]

    current_failure = _publish_scenario(
        labels=routing_labels,
        statuses=[
            {
                "context": "Health 45 Agents Guard / guard",
                "state": "failure",
                "target_url": "https://example.test/runs/B",
            }
        ],
        evaluate_status="completed",
        evaluate_conclusion="skipped",
    )
    assert current_failure["writes"] == []

    missing_receipt_success = _publish_scenario(
        labels=routing_labels,
        statuses=[
            {
                "context": "Health 45 Agents Guard / guard",
                "state": "success",
                "target_url": "https://example.test/runs/old-noop",
            }
        ],
        evaluate_status="completed",
        evaluate_conclusion="skipped",
    )
    assert missing_receipt_success["result"]["state"] == "failure"
    assert [write["state"] for write in missing_receipt_success["writes"]] == ["failure"]

    matched_current_success = _publish_scenario(
        labels=routing_labels,
        statuses=[
            {
                "context": "Health 45 Agents Guard / guard",
                "state": "success",
                "description": (
                    "[guard-pr:4] Trusted Agents Guard completed successfully "
                    "[guard-policy-sha256:c452d2e1354da626e39606d53f8d0a7ed810181ce30d59b21051fed08695779b]"
                ),
                "target_url": "https://example.test/runs/B",
            }
        ],
        evaluate_status="completed",
        evaluate_conclusion="skipped",
    )
    assert matched_current_success["writes"] == []


@pytest.mark.parametrize(
    "steps",
    [
        [],
        [{"name": "Check event eligibility", "status": "completed", "conclusion": "success"}],
        [
            {"name": "Check event eligibility", "status": "completed", "conclusion": "success"},
            {
                "name": "Evaluate protected file changes",
                "status": "completed",
                "conclusion": "success",
            },
            {
                "name": "Evaluate protected file changes",
                "status": "completed",
                "conclusion": "success",
            },
        ],
        [
            {"name": "Check event eligibility", "status": "skipped", "conclusion": "skipped"},
            {
                "name": "Evaluate protected file changes",
                "status": "completed",
                "conclusion": "success",
            },
        ],
    ],
)
def test_agents_guard_fork_status_requires_unambiguous_step_evidence(steps):
    result = _decide(
        {"status": "completed", "conclusion": "success"},
        [{"name": "guard", "status": "completed", "conclusion": "success", "steps": steps}],
        ["src/app.py"],
    )
    assert result["state"] == "error"
    assert "evaluation evidence" in result["description"]


def test_agents_guard_fork_status_rejects_noncompleted_run_before_status_write():
    run = {
        "id": 9,
        "workflow_id": 7,
        "event": "pull_request",
        "name": "Health 45 Agents Guard",
        "repository": {"id": 1},
        "head_repository": {"id": 2},
        "head_sha": "abc",
        "run_attempt": 1,
        "run_number": 5,
        "status": "in_progress",
        "conclusion": None,
        "html_url": "https://example.test/runs/9",
        "pull_requests": [{"number": 4}],
    }
    outcome = _publish_scenario(initial_run_override=run, final_run=run)
    assert outcome["error"] == "Agents Guard run is not completed"
    assert outcome["writes"] == []


def test_agents_guard_fork_status_replays_only_the_newest_context_status_for_reruns():
    same_run = "https://example.test/runs/9"
    failure_after_success = _publish_scenario(
        run_conclusion="failure",
        job_conclusion="failure",
        statuses=[
            {
                "context": "Health 45 Agents Guard / guard",
                "state": "success",
                "target_url": same_run,
            },
            {
                "context": "Health 45 Agents Guard / guard",
                "state": "failure",
                "target_url": same_run,
            },
        ],
    )
    assert failure_after_success["result"]["state"] == "failure"
    assert [write["state"] for write in failure_after_success["writes"]] == ["failure"]

    success_after_failure = _publish_scenario(
        statuses=[
            {
                "context": "Health 45 Agents Guard / guard",
                "state": "failure",
                "target_url": same_run,
            },
            {
                "context": "Health 45 Agents Guard / guard",
                "state": "success",
                "target_url": same_run,
            },
        ]
    )
    assert success_after_failure["result"]["state"] == "success"
    assert [write["state"] for write in success_after_failure["writes"]] == ["success"]


def test_native_pending_label_corrective_survives_same_repo_or_fork_noop_publisher():
    # The publisher does not share the label-writer scheduler: it cannot replace
    # B while A is running and B is the pending revocation corrective.
    same_repo = _publish_scenario(same_repo=True)
    assert same_repo["writes"] == []

    prior_failure = [
        {
            "context": "Health 45 Agents Guard / guard",
            "state": "failure",
            "target_url": "https://example.test/runs/B",
        }
    ]
    fork_noop = _publish_scenario(
        statuses=prior_failure,
        evaluate_status="completed",
        evaluate_conclusion="skipped",
    )
    assert fork_noop["result"]["state"] == "success"
    assert fork_noop["writes"] == []

    protected = _decide(
        {"status": "completed", "conclusion": "success"},
        [{"name": "guard", "status": "completed", "conclusion": "success"}],
        [".github/workflows/agents-guard.yml"],
    )
    assert protected == {
        "state": "error",
        "description": "Agents Guard controls changed; trusted review required",
        "evaluated": False,
    }


def test_evaluated_fork_success_preserves_only_canonical_direct_corrective_failure():
    direct_failure = [
        {
            "context": "Health 45 Agents Guard / guard",
            "state": "failure",
            "target_url": "https://github.com/stranske/Workflows/actions/runs/10",
        }
    ]
    direct_target = {
        "id": 10,
        "workflow_id": 7,
        "event": "pull_request_target",
        "name": "Health 45 Agents Guard",
        "repository": {"id": 1},
        "html_url": "https://github.com/stranske/Workflows/actions/runs/10",
    }
    # The direct publisher observed a policy change and wrote failure before P
    # publishes an old evaluated fork success.
    preserved = _publish_scenario(statuses=direct_failure, target_run=direct_target)
    assert preserved["result"]["state"] == "skipped"
    assert preserved["writes"] == []

    direct_success = _publish_scenario(
        statuses=[
            {
                "context": "Health 45 Agents Guard / guard",
                "state": "success",
                "description": (
                    "[guard-pr:4] Health 45 Agents Guard passed. "
                    "[guard-policy-sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855]"
                ),
                "target_url": "https://github.com/stranske/Workflows/actions/runs/10",
            }
        ],
        target_run=direct_target,
        run_conclusion="failure",
        job_conclusion="failure",
    )
    assert direct_success["result"]["state"] == "skipped"
    assert direct_success["writes"] == []

    unavailable_direct_failure = _publish_scenario(
        statuses=direct_failure,
        target_run=direct_target,
        target_lookup_error=True,
    )
    assert unavailable_direct_failure["result"]["state"] == "skipped"
    assert unavailable_direct_failure["writes"] == []

    old_fork_failure = _publish_scenario(
        statuses=[
            {
                "context": "Health 45 Agents Guard / guard",
                "state": "failure",
                "target_url": "https://example.test/runs/old-fork",
            }
        ]
    )
    assert old_fork_failure["result"]["state"] == "success"
    assert [write["state"] for write in old_fork_failure["writes"]] == ["success"]


def test_old_protected_fork_run_preserves_newer_authoritative_guard_verdict():
    receipt = "[guard-pr:4] Health 45 Agents Guard passed. [guard-policy-sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855]"
    protected_files = [{"filename": ".github/workflows/agents-guard.yml", "status": "modified"}]
    later_direct_success = [
        {
            "context": "Health 45 Agents Guard / guard",
            "state": "success",
            "description": receipt,
            "target_url": "https://github.com/stranske/Workflows/actions/runs/10",
        }
    ]
    direct_target = {
        "id": 10,
        "workflow_id": 7,
        "event": "pull_request_target",
        "name": "Health 45 Agents Guard",
        "repository": {"id": 1},
        "html_url": "https://github.com/stranske/Workflows/actions/runs/10",
    }
    # B has already written a policy-bound success before old fork publisher P
    # reaches its protected-control-path decision.
    preserved_success = _publish_scenario(
        statuses=later_direct_success, files=protected_files, target_run=direct_target
    )
    assert preserved_success["result"]["state"] == "skipped"
    assert preserved_success["writes"] == []

    for invalid_target in (
        None,
        {**direct_target, "event": "pull_request"},
        {**direct_target, "repository": {"id": 2}},
        {**direct_target, "html_url": "https://github.com/stranske/Workflows/actions/runs/11"},
    ):
        untrusted = _publish_scenario(
            statuses=later_direct_success, files=protected_files, target_run=invalid_target
        )
        assert untrusted["result"]["state"] == "error"
        assert [write["state"] for write in untrusted["writes"]] == ["error"]

    lookup_error = _publish_scenario(
        statuses=later_direct_success,
        files=protected_files,
        target_run=direct_target,
        target_lookup_error=True,
    )
    assert lookup_error["result"]["state"] == "error"
    assert [write["state"] for write in lookup_error["writes"]] == ["error"]

    preserved_failure = _publish_scenario(
        statuses=[
            {
                "context": "Health 45 Agents Guard / guard",
                "state": "failure",
                "target_url": "https://github.com/stranske/Workflows/actions/runs/10",
            }
        ],
        files=protected_files,
        target_run=direct_target,
    )
    assert preserved_failure["result"]["state"] == "skipped"
    assert preserved_failure["writes"] == []

    absent = _publish_scenario(statuses=[], files=protected_files)
    assert absent["result"]["state"] == "error"
    assert [write["state"] for write in absent["writes"]] == ["error"]

    stale_success = _publish_scenario(
        statuses=[{**later_direct_success[0], "description": "old success without receipt"}],
        files=protected_files,
    )
    assert [write["state"] for write in stale_success["writes"]] == ["failure"]

    pending = _publish_scenario(
        statuses=[
            {
                "context": "Health 45 Agents Guard / guard",
                "state": "pending",
                "target_url": "https://example.test/runs/direct-B",
            }
        ],
        files=protected_files,
    )
    assert [write["state"] for write in pending["writes"]] == ["error"]


def test_reconciliation_uses_policy_receipt_not_writer_description_and_corrects_stale_noop():
    receipt = "[guard-pr:4] Health 45 Agents Guard passed. [guard-policy-sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855]"
    direct_success = [
        {
            "context": "Health 45 Agents Guard / guard",
            "state": "success",
            "description": receipt,
            "target_url": "https://example.test/runs/direct",
        }
    ]
    matched = _publish_scenario(same_repo=True, statuses=direct_success)
    assert matched["writes"] == []

    for conclusion, job_conclusion in (
        ("success", "success"),
        ("failure", "failure"),
        ("cancelled", "cancelled"),
    ):
        stale_mismatch = _publish_scenario(
            statuses=[{**direct_success[0], "description": "old success without receipt"}],
            evaluate_status="completed",
            evaluate_conclusion="skipped",
            run_conclusion=conclusion,
            job_conclusion=job_conclusion,
            status_read_drift="newer-run",
        )
        assert [write["state"] for write in stale_mismatch["writes"]] == ["failure"]
        assert "policy changed" in stale_mismatch["writes"][0]["description"]

    stale_matched = _publish_scenario(
        statuses=direct_success,
        evaluate_status="completed",
        evaluate_conclusion="skipped",
        status_read_drift="newer-run",
    )
    assert "superseded" in stale_matched["error"]
    assert stale_matched["writes"] == []


def test_agents_guard_fork_status_rejects_same_run_higher_attempt_before_write():
    outcome = _publish_scenario(status_read_drift="same-id-newer-attempt")
    assert "superseded" in outcome["error"]
    assert outcome["writes"] == []


def test_queued_run_reconciles_invalid_current_success_before_stale_result_rejection():
    # A direct corrective B is pending when old fork publisher P observes the
    # queued rerun. P must still replace an unbound green context with failure.
    outcome = _publish_scenario(
        final_run={
            "id": 9,
            "workflow_id": 7,
            "event": "pull_request",
            "name": "Health 45 Agents Guard",
            "repository": {"id": 1},
            "head_repository": {"id": 2},
            "head_sha": "abc",
            "run_attempt": 2,
            "run_number": 5,
            "status": "in_progress",
            "conclusion": None,
            "html_url": "https://example.test/runs/9",
            "pull_requests": [{"number": 4}],
        },
        statuses=[
            {
                "context": "Health 45 Agents Guard / guard",
                "state": "success",
                "description": "legacy green without a PR receipt",
                "target_url": "https://example.test/runs/A",
            }
        ],
    )
    assert outcome["result"]["state"] == "failure"
    assert [write["state"] for write in outcome["writes"]] == ["failure"]


def test_same_sha_other_pr_direct_success_cannot_authorize_resolved_pr():
    # PR A and B can share a commit SHA but have different reviews/author.
    # The current status from A carries guard-pr:3 while P resolved PR B (4).
    outcome = _publish_scenario(
        statuses=[
            {
                "context": "Health 45 Agents Guard / guard",
                "state": "success",
                "description": "[guard-pr:3] Health 45 Agents Guard passed. [guard-policy-sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855]",
                "target_url": "https://github.com/stranske/Workflows/actions/runs/10",
            }
        ],
        target_run={
            "id": 10,
            "workflow_id": 7,
            "event": "pull_request_target",
            "name": "Health 45 Agents Guard",
            "repository": {"id": 1},
            "html_url": "https://github.com/stranske/Workflows/actions/runs/10",
        },
    )
    assert outcome["result"]["state"] == "failure"
    assert [write["state"] for write in outcome["writes"]] == ["failure"]


@pytest.mark.parametrize(
    "evaluated,current",
    [
        ([{"name": "agent:auto"}], []),
        ([], [{"name": "agents:allow-change"}]),
        ([{"name": "agent:cursor"}], []),
        ([], [{"name": "agent:gemini"}]),
    ],
)
def test_fork_success_requires_the_actual_evaluated_policy_labels(evaluated, current):
    result = _publish_scenario(evaluated_labels=evaluated, labels=current)
    assert result["result"]["state"] == "failure"
    assert [write["state"] for write in result["writes"]] == ["failure"]
    assert "evaluated policy labels" in result["writes"][0]["description"].lower()


def test_fork_success_checks_labels_again_after_file_inventory():
    result = _publish_scenario(evaluated_labels=[], final_labels=[{"name": "agent:auto"}])
    assert result["result"]["state"] == "failure"
    assert [write["state"] for write in result["writes"]] == ["failure"]


def test_fork_success_rejects_missing_evaluated_policy_receipt():
    result = _publish_scenario(policy_receipt_step=False)
    assert result["result"]["state"] == "failure"
    assert [write["state"] for write in result["writes"]] == ["failure"]
    assert "receipt" in result["writes"][0]["description"].lower()


def test_fork_matching_evaluated_labels_still_publish_success():
    result = _publish_scenario(
        evaluated_labels=[{"name": " AGENT:AUTO "}],
        labels=[{"name": "agent:auto"}, {"name": "documentation"}],
    )
    assert result["result"]["state"] == "success"
    assert [write["state"] for write in result["writes"]] == ["success"]


@pytest.mark.parametrize(
    "labels,canonical",
    [
        ([], []),
        ([{"name": "agent:cursor"}], ["agent:cursor"]),
        ([{"name": "agent:gemini"}], ["agent:gemini"]),
        (
            [{"name": " AGENT:AUTO "}, {"name": "documentation"}, {"name": "agent:auto"}],
            ["agent:auto"],
        ),
        (
            [{"name": "AGENTS:ALLOW-CHANGE"}, {"name": "agent:codex"}],
            ["agent:codex", "agents:allow-change"],
        ),
    ],
)
def test_actual_producer_policy_digest_is_bound_in_step_metadata(labels, canonical):
    import hashlib

    expected = hashlib.sha256("\n".join(canonical).encode()).hexdigest()
    for workflow in (
        ROOT / ".github/workflows/agents-guard.yml",
        ROOT / "templates/consumer-repo/.github/workflows/agents-guard.yml",
    ):
        data = yaml.safe_load(workflow.read_text())
        steps = data["jobs"]["guard"]["steps"]
        script = next(step for step in steps if step.get("id") == "evaluate")["with"]["script"]
        snippet = script[
            script.index("async function readTrustedRegistry") : script.index(
                "let summary = result.summary;"
            )
        ]
        source = (
            "const labels="
            + json.dumps(labels)
            + "; const outputs={}; const core={setOutput:(k,v)=>outputs[k]=v};"
            + "const baseRef='b'.repeat(40);const owner='owner';const repo='repo';"
            + "const github={rest:{repos:{getContent:async()=>({data:{type:'file',encoding:'base64',content:Buffer.from("
            + json.dumps((ROOT / ".github/agents/registry.yml").read_text())
            + ").toString('base64')}})}}};"
            + "(async()=>{"
            + snippet
            + ";process.stdout.write(JSON.stringify(outputs));})();"
        )
        completed = subprocess.run(
            ["node", "-e", source], check=True, capture_output=True, text=True
        )
        assert json.loads(completed.stdout)["evaluated_policy_sha256"] == expected
        receipts = [
            step for step in steps if step["name"].startswith("Evaluated policy labels sha256:")
        ]
        assert len(receipts) == 1
        assert "steps.evaluate.outputs.evaluated_policy_sha256" in receipts[0]["name"]
        assert receipts[0]["if"] == "${{ steps.evaluate.outcome == 'success' }}"


@pytest.mark.parametrize(
    "steps",
    [
        [],
        [
            {
                "name": "Evaluated policy labels sha256:not-a-digest",
                "status": "completed",
                "conclusion": "success",
            }
        ],
        [
            {
                "name": "Evaluated policy labels sha256:" + "a" * 64,
                "status": "completed",
                "conclusion": "failure",
            }
        ],
        [
            {
                "name": "Evaluated policy labels sha256:" + "a" * 64,
                "status": "completed",
                "conclusion": "success",
            }
        ]
        * 2,
    ],
)
def test_evaluated_policy_metadata_must_be_unique_complete_and_well_formed(steps):
    source = (
        "const h=require("
        + json.dumps(str(HELPER))
        + ");try{h.evaluatedPolicyFingerprint([{name:'guard',steps:"
        + json.dumps(steps)
        + "}]);process.stdout.write('accepted');}catch(e){process.stdout.write(e.message)}"
    )
    result = subprocess.run(["node", "-e", source], check=True, capture_output=True, text=True)
    assert "policy" in result.stdout.lower()
    assert result.stdout != "accepted"


@pytest.mark.parametrize("agent", ["cursor", "gemini", "future-provider"])
def test_registry_backed_routing_detects_drift_and_preserves_matching_policy(agent):
    registry = f"agents:\n  {agent}:\n    enabled: true\n    preflight:\n      enabled: false\n  disabled-agent:\n    enabled: false\n"
    label = {"name": f"agent:{agent}"}
    changed = _publish_scenario(registry_text=registry, evaluated_labels=[label], labels=[])
    assert changed["result"]["state"] == "failure"
    matching = _publish_scenario(registry_text=registry, evaluated_labels=[label], labels=[label])
    assert matching["result"]["state"] == "success"
    disabled = _publish_scenario(
        registry_text=registry, evaluated_labels=[], labels=[{"name": "agent:disabled-agent"}]
    )
    assert disabled["result"]["state"] == "success"


@pytest.mark.parametrize(
    "registry",
    [
        "",
        "agents: {}",
        "agents:\n  test:\n",
        "agents:\n  test:\n    preflight:\n      enabled: true\n",
        "agents:\n  test:\nother: value\n",
        "agents:\n  test:\n  next:\n    enabled: true\n",
        "agents:\n  test:\n    enabled: maybe\n",
        "agents:\n  test:\n  test:\n",
        "agents:\n  test:\n    enabled: true\n    enabled: false\n",
    ],
)
def test_malformed_registry_cannot_publish_success(registry):
    result = _publish_scenario(registry_text=registry, policy_receipt_step=False)
    assert len(result["writes"]) == 1
    assert result["writes"][0]["state"] == "failure"
    assert "registry" in result["writes"][0]["description"].lower()
    assert "guard-policy-sha256" not in result["writes"][0]["description"]


def test_registry_parser_and_receipt_pin_match_all_managed_surfaces():
    helper = HELPER.read_text()
    start = helper.index("function routingLabelsFromRegistry")
    parser = helper[start : helper.index("const PERMISSION_LABEL", start)].strip()
    assert HELPER.read_bytes() == TEMPLATE_HELPER.read_bytes()
    for prefix in (ROOT, ROOT / "templates/consumer-repo"):
        data = yaml.safe_load((prefix / ".github/workflows/agents-guard.yml").read_text())
        steps = data["jobs"]["guard"]["steps"]
        for name in ("Evaluate protected file changes", "Report agents guard commit status"):
            script = next(step for step in steps if step["name"] == name)["with"]["script"]
            assert parser in script
            assert "path: '.github/agents/registry.yml', ref: registryRef" in script
        receipt = next(
            step for step in steps if step["name"].startswith("Evaluated policy labels sha256:")
        )
        assert receipt["uses"] == "actions/github-script@3a2844b7e9c422d3c10d287c895573f7108da1b3"


@pytest.mark.parametrize("agent", ["cursor", "gemini", "future-provider"])
@pytest.mark.parametrize("template", [False, True])
def test_actual_registry_resolver_admits_enabled_provider_events(agent, template):
    prefix = ROOT / "templates/consumer-repo" if template else ROOT
    data = yaml.safe_load((prefix / ".github/workflows/agents-guard.yml").read_text())
    steps = data["jobs"]["guard"]["steps"]
    resolver = next(step for step in steps if step.get("id") == "registry")
    eligibility = next(step for step in steps if step.get("id") == "eligibility")
    assert eligibility["with"]["expected-labels"] == "${{ steps.registry.outputs.routing_labels }}"
    registry = f"agents:\n  {agent}:\n    enabled: true\n    preflight:\n      enabled: false\n"
    source = (
        "const outputs={};const core={setOutput:(k,v)=>outputs[k]=v,setFailed:m=>{throw Error(m)}};"
    )
    source += "const context={repo:{owner:'owner',repo:'repo'},payload:{pull_request:{base:{sha:'b'.repeat(40)}}}};"
    source += "const github={rest:{repos:{getContent:async p=>{if(p.ref!=='b'.repeat(40))throw Error('bad ref');return {data:{type:'file',encoding:'base64',content:Buffer.from("
    source += json.dumps(registry) + ").toString('base64')}};}}}};"
    source += "(async()=>{" + resolver["with"]["script"]
    source += (
        ";const {evaluateEligibility}=require("
        + json.dumps(str(ROOT / ".github/actions/agent-event-eligibility/eligibility.js"))
        + ");"
    )
    source += "const result=evaluateEligibility({eventName:'pull_request',payload:{action:'opened',pull_request:{labels:[{name:"
    source += (
        json.dumps(f"agent:{agent}")
        + "}]}},expectedLabels:outputs.routing_labels,expectedActions:'opened',customPredicate:'pull_request'});process.stdout.write(JSON.stringify(result));})();"
    )
    result = subprocess.run(["node", "-e", source], check=True, capture_output=True, text=True)
    assert json.loads(result.stdout)["shouldRun"] is True


@pytest.mark.parametrize(
    "steps",
    [
        [],
        [
            {
                "name": "Evaluated policy labels sha256:bad",
                "status": "completed",
                "conclusion": "success",
            }
        ],
        [
            {
                "name": "Evaluated policy labels sha256:" + "a" * 64,
                "status": "completed",
                "conclusion": "failure",
            }
        ],
        [
            {
                "name": "Evaluated policy labels sha256:" + "a" * 64,
                "status": "in_progress",
                "conclusion": None,
            }
        ],
        [
            {
                "name": "Evaluated policy labels sha256:" + "a" * 64,
                "status": "completed",
                "conclusion": "success",
            }
        ]
        * 2,
    ],
)
def test_missing_or_ambiguous_latest_receipt_replaces_stale_same_head_success(steps):
    result = _publish_scenario(replay=True, policy_receipt_step=False, policy_receipt_steps=steps)
    assert result["result"]["state"] == "failure"
    assert [write["state"] for write in result["writes"]] == ["failure"]
    assert "receipt" in result["writes"][0]["description"].lower()
    assert result["receipts"][0]["status_id"] == 123


def test_missing_policy_receipt_does_not_turn_denied_failure_write_into_acceptance():
    outcome = _publish_scenario(replay=True, policy_receipt_step=False, deny_write=True)
    assert "denied status write" in outcome["error"]
    assert [write["state"] for write in outcome["writes"]] == ["failure"]
    assert "result" not in outcome


@pytest.mark.parametrize("drift", ["same-run-attempt", "pr-head"])
def test_missing_policy_receipt_preserves_binding_drift_block(drift):
    outcome = _publish_scenario(replay=True, policy_receipt_step=False, status_read_drift=drift)
    assert "error" in outcome
    assert outcome["writes"] == []


@pytest.mark.parametrize("mode", ["denied", "malformed", "missing_enabled", "nested_enabled"])
def test_fork_registry_failure_invalidates_prior_success_after_binding_checks(mode):
    prior = [
        {
            "context": "Health 45 Agents Guard / guard",
            "state": "success",
            "description": "prior green",
            "target_url": "https://github.com/stranske/Workflows/actions/runs/8",
        }
    ]
    registry = {
        "missing_enabled": "agents:\n  codex:\n",
        "nested_enabled": "agents:\n  codex:\n    preflight:\n      enabled: true\n",
    }.get(mode)
    options = {"registry_mode": mode, "statuses": prior}
    if registry is not None:
        options.update(registry_text=registry, policy_receipt_step=False)
    result = _publish_scenario(**options)
    assert len(result["writes"]) == 1
    assert result["writes"][0]["state"] == "failure"
    assert "guard-policy-sha256" not in result["writes"][0]["description"]
    for drift in ["pr-head", "same-run-attempt", "newer-run", "same-id-newer-attempt"]:
        blocked = _publish_scenario(**options, status_read_drift=drift)
        assert blocked["writes"] == []
        assert "error" in blocked


def test_agents_guard_fork_status_readonly_dispatch_job_contract():
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    template_data = yaml.safe_load(TEMPLATE_WORKFLOW.read_text(encoding="utf-8"))
    template_triggers = template_data.get("on", template_data.get(True, {}))
    assert "workflow_dispatch" not in template_triggers
    assert "evaluate_readonly" not in template_data["jobs"]
    assert "publish_dispatch" not in template_data["jobs"]

    triggers = data.get("on", data.get(True, {}))
    assert "workflow_run" in triggers
    assert "workflow_dispatch" in triggers
    inputs = triggers["workflow_dispatch"]["inputs"]
    assert inputs["pr_number"]["required"] is True
    assert inputs["expected_head_sha"]["required"] is True
    assert inputs["publish_status"]["required"] is False
    assert inputs["publish_status"]["type"] == "boolean"
    assert inputs["publish_status"]["default"] is False
    assert data["jobs"]["classify"]["if"] == "${{ github.event_name == 'workflow_run' }}"

    readonly = data["jobs"]["evaluate_readonly"]
    assert readonly["if"] == "${{ github.event_name == 'workflow_dispatch' }}"
    assert readonly["permissions"] == {"contents": "read", "pull-requests": "read"}
    verify_ref, checkout, evaluate = readonly["steps"]
    assert verify_ref["name"] == "Verify default-branch dispatch ref"
    assert "${{" not in verify_ref["with"]["script"]
    ref_check_harness = r"""
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const failures = [];
const core = { setFailed: msg => failures.push(String(msg)) };
const context = { ref: input.ref, payload: { repository: { default_branch: input.defaultBranch } } };
new Function('context', 'core', input.script)(context, core);
process.stdout.write(JSON.stringify({ failures }));
"""
    for ref, default_branch, expect_ok in (
        ("refs/heads/main", "main", True),
        ("refs/heads/feature-branch", "main", False),
        ("refs/tags/v1.0.0", "main", False),
        ("refs/heads/main", "", False),
    ):
        completed = subprocess.run(
            ["node", "-e", ref_check_harness],
            input=json.dumps(
                {
                    "script": verify_ref["with"]["script"],
                    "ref": ref,
                    "defaultBranch": default_branch,
                }
            ),
            text=True,
            capture_output=True,
            check=True,
        )
        failures = json.loads(completed.stdout)["failures"]
        assert (len(failures) == 0) is expect_ok, (ref, default_branch, failures)
    assert checkout["with"]["ref"] == "${{ github.sha }}"
    assert checkout["with"]["persist-credentials"] is False
    assert ".github/scripts/agents-guard.js" in checkout["with"]["sparse-checkout"]
    assert ".github/scripts/agents-guard-readonly-eval.js" in checkout["with"]["sparse-checkout"]
    assert evaluate["env"] == {
        "PR_NUMBER": "${{ inputs.pr_number }}",
        "EXPECTED_HEAD_SHA": "${{ inputs.expected_head_sha }}",
        "PUBLISH_STATUS": "${{ inputs.publish_status }}",
    }
    assert "${{" not in evaluate["with"]["script"]
    assert "evaluatePullRequestFromGitHub" in evaluate["with"]["script"]

    publish_dispatch = data["jobs"]["publish_dispatch"]
    assert publish_dispatch["needs"] == "evaluate_readonly"
    assert "github.event.repository.default_branch != ''" in publish_dispatch["if"]
    assert (
        "github.ref == format('refs/heads/{0}', github.event.repository.default_branch)"
        in publish_dispatch["if"]
    )
    assert "inputs.publish_status == true" in publish_dispatch["if"]
    assert "needs.evaluate_readonly.outputs.head_sha != ''" in publish_dispatch["if"]
    assert publish_dispatch["permissions"] == {
        "contents": "read",
        "pull-requests": "read",
        "statuses": "write",
    }
    assert publish_dispatch["concurrency"] == {
        "group": "${{ format('agents-guard-status-{0}', needs.evaluate_readonly.outputs.head_sha) }}",
        "cancel-in-progress": False,
    }
    pub_checkout, pub_step = publish_dispatch["steps"]
    assert pub_checkout["with"]["ref"] == "${{ github.sha }}"
    assert pub_checkout["with"]["persist-credentials"] is False
    assert (
        ".github/scripts/agents-guard-readonly-eval.js" in pub_checkout["with"]["sparse-checkout"]
    )
    assert pub_step["env"] == {
        "PR_NUMBER": "${{ needs.evaluate_readonly.outputs.pr_number }}",
        "EXPECTED_HEAD_SHA": "${{ needs.evaluate_readonly.outputs.head_sha }}",
    }
    assert "${{" not in pub_step["with"]["script"]
    assert "publishPullRequestGuardStatusFromGitHub" in pub_step["with"]["script"]


def test_fork_publisher_preserves_controls_and_trusted_dispatch_recovers_approved_fork_control_files():
    empty_receipt = (
        "[guard-pr:4] Trusted Agents Guard was ineligible; preserving any existing verdict "
        "[guard-policy-sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855]"
    )
    codex_receipt = (
        "[guard-pr:4] Trusted Agents Guard completed successfully "
        "[guard-policy-sha256:c452d2e1354da626e39606d53f8d0a7ed810181ce30d59b21051fed08695779b]"
    )
    prior_empty = [
        {
            "context": "Health 45 Agents Guard / guard",
            "state": "success",
            "description": empty_receipt,
            "target_url": "https://example.test/runs/8",
        }
    ]
    prior_codex = [
        {
            "context": "Health 45 Agents Guard / guard",
            "state": "success",
            "description": codex_receipt,
            "target_url": "https://example.test/runs/9",
        }
    ]

    # Unchanged workflow_run fork publisher invalidates mismatched policy receipts and blocks control paths.
    mismatched = _publish_scenario(
        statuses=prior_empty,
        labels=[{"name": "agent:codex"}],
        evaluated_labels=[{"name": "agent:codex"}],
    )
    assert mismatched["result"]["state"] == "failure"
    assert [w["state"] for w in mismatched["writes"]] == ["failure"]

    revoked = _publish_scenario(
        statuses=prior_codex,
        labels=[],
        evaluate_status="completed",
        evaluate_conclusion="skipped",
    )
    assert revoked["result"]["state"] == "failure"
    assert [w["state"] for w in revoked["writes"]] == ["failure"]
    assert "policy changed" in revoked["writes"][0]["description"]

    protected = _publish_scenario(
        statuses=[],
        labels=[{"name": "agent:codex"}],
        evaluated_labels=[{"name": "agent:codex"}],
        files=[{"filename": ".github/workflows/agents-guard.yml", "status": "modified"}],
    )
    assert protected["result"]["state"] == "error"
    assert [w["state"] for w in protected["writes"]] == ["error"]

    # Trusted maintainer dispatch recovers an approved fork PR with control-surface edits
    # while still blocking unapproved edits and protected-file deletions.
    readonly_helper = ROOT / ".github/scripts/agents-guard-readonly-eval.js"
    head_sha = "9" * 40
    base_sha = "b" * 40
    registry_text = (ROOT / ".github/agents/registry.yml").read_text(encoding="utf-8")
    source = f"""
const helper = require({json.dumps(str(readonly_helper))});
const registryText = {json.dumps(registry_text)};
const headSha = {json.dumps(head_sha)};
const baseSha = {json.dumps(base_sha)};
const pr = {{
  number: 4, state: 'open', changed_files: 1,
  user: {{login: 'fork-author'}}, author_association: 'NONE',
  head: {{sha: headSha, repo: {{id: 2, full_name: 'fork-author/Workflows'}}}},
  base: {{ref: 'main', sha: baseSha, repo: {{id: 1, full_name: 'stranske/Workflows', default_branch: 'main'}}}},
}};
async function runCase(files, reviews) {{
  const writes = [];
  const github = {{
    paginate: async (method, params) => (await method(params)).data,
    rest: {{
      pulls: {{
        get: async () => ({{data: pr}}),
        listFiles: async () => ({{data: files}}),
        listReviews: async () => ({{data: reviews}}),
      }},
      issues: {{ listLabelsOnIssue: async () => ({{data: [{{name: 'agent:codex'}}]}}) }},
      repos: {{
        getContent: async ({{path}}) => ({{
          data: {{
            type: 'file', encoding: 'base64',
            content: Buffer.from(path.endsWith('registry.yml') ? registryText : '.github/workflows/** @stranske\\n.github/scripts/** @stranske\\n').toString('base64'),
          }},
        }}),
        listCommitStatusesForRef: async () => ({{data: []}}),
        createCommitStatus: async p => {{ writes.push(p); return {{data: {{id: 555, ...p}}}}; }},
      }},
    }},
  }};
  const res = await helper.publishPullRequestGuardStatusFromGitHub({{
    github, owner: 'stranske', repo: 'Workflows', prNumber: 4,
    expectedHeadSha: headSha, actor: 'stranske', runId: 77, runAttempt: 1,
  }});
  return {{state: res.state, blocked: res.blocked, writes}};
}}
(async () => {{
  const approved = await runCase(
    [{{filename: '.github/workflows/agents-guard.yml', status: 'modified'}}],
    [{{user: {{login: 'stranske'}}, state: 'APPROVED', commit_id: headSha}}],
  );
  const unapproved = await runCase(
    [{{filename: '.github/scripts/helper.js', status: 'modified'}}],
    [],
  );
  const removed = await runCase(
    [{{filename: '.github/workflows/agents-guard.yml', status: 'removed'}}],
    [{{user: {{login: 'stranske'}}, state: 'APPROVED', commit_id: headSha}}],
  );
  process.stdout.write(JSON.stringify({{approved, unapproved, removed}}));
}})();
"""
    completed = subprocess.run(["node", "-e", source], check=True, capture_output=True, text=True)
    cases = json.loads(completed.stdout)
    assert cases["approved"]["state"] == "success"
    assert cases["approved"]["blocked"] is False
    assert cases["approved"]["writes"][0]["description"].endswith(
        "[guard-policy-sha256:c452d2e1354da626e39606d53f8d0a7ed810181ce30d59b21051fed08695779b]"
    )
    assert cases["unapproved"]["state"] == "failure"
    assert cases["unapproved"]["blocked"] is True
    assert "guard-policy-sha256" not in cases["unapproved"]["writes"][0]["description"]
    assert cases["removed"]["state"] == "failure"
    assert cases["removed"]["blocked"] is True
    assert "guard-policy-sha256" not in cases["removed"]["writes"][0]["description"]
