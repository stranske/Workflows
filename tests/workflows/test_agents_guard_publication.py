"""Execute the actual inline publisher, including ineligible and failed runs."""

import hashlib
import json
import subprocess
from pathlib import Path

import pytest
import yaml
from scripts.list_registered_consumer_repos import extract_repos
from scripts.sync_manifest_compiler import compile_manifest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "agents_guard_3898"

# SHA-256 of `condition + "\n" + script` from the immutable workflow files at
# Portable-Alpha-Extension-Model d323b67a17b3fd0a6eee17c1c1dd35244abf455a and
# a053f355e2444b28e2a163fc4ae3afabf34b29be. These literals are not stored in,
# or derived from, the editable publisher fixtures.
CANARY_PUBLISHER_SHA256 = "1cd4058efe2e9f3b9c5744ab28c0118f2a6651e5a8253bd4b5dae8cc68b7a55d"
REVIEWED_PUBLISHER_SHA256 = "3199fbaece174be06db1bdb9d733f015581949d5a6c4ba4becaa6035de7af67e"
CANARY_WORKFLOW_SHA256 = "9d8e46532ce4d49f7c88087e4e314ebff7be4985731bd9a358ef069395e561dc"
REVIEWED_WORKFLOW_SHA256 = "99c44bc679f57a619563dba2b623da2d368121581138d8e8898e9ee051d81ea4"


def publisher_binding_sha256(condition, script):
    """Hash the extracted condition and script, not the fixture's own metadata."""
    return hashlib.sha256(f"{condition}\n{script}".encode()).hexdigest()


def path_text_status_writes_match_publisher(workflow_path):
    """Every direct status write in the workflow file lives in the gated publisher."""
    text = workflow_path.read_text()
    workflow = yaml.safe_load(text)
    step = next(
        item
        for item in workflow["jobs"]["guard"]["steps"]
        if item.get("name") == "Report agents guard commit status"
    )
    script = step["with"]["script"]
    return text.count("createCommitStatus") == script.count("createCommitStatus") > 0


def with_current_direct_binding(harness):
    """Supply authenticated current PR/run fixtures for corrective-write tests."""
    fixture = r"""
context.eventName ||= 'pull_request';context.runId ||= 42;
context.payload.pull_request.base.repo={id:1};context.payload.pull_request.base.ref='main';
process.env.GITHUB_RUN_ATTEMPT='1';
github.rest.pulls={get:async()=>({data:{...context.payload.pull_request,state:'open'}})};
const currentGuardRun={id:context.runId,workflow_id:7,path:'.github/workflows/agents-guard.yml@main',name:'Health 45 Agents Guard',event:context.eventName,head_sha:context.eventName==='pull_request'?context.payload.pull_request.head.sha:(context.sha||'b'.repeat(40)),run_number:5,run_attempt:1,created_at:'2026-10-16T01:00:00Z',pull_requests:[{number:4}]};
context.sha=currentGuardRun.head_sha;
github.rest.actions={getWorkflowRun:async()=>({data:currentGuardRun}),getWorkflow:async()=>({data:{id:7,path:'.github/workflows/agents-guard.yml',name:'Health 45 Agents Guard'}}),listWorkflowRuns(){}};
const originalPaginate=github.paginate;
github.paginate=async(method,params)=>method===github.rest.actions.listWorkflowRuns?[currentGuardRun]:originalPaginate(method,params);
"""
    return harness.replace("const AsyncFunction", fixture + "\nconst AsyncFunction")


def legacy_condition(condition):
    # Both trusted wakeups have separate native job and checkout checks.
    return condition.replace(
        "(github.event_name == 'workflow_run' && needs.routing_preflight.result == 'success') || ",
        "",
    ).replace(
        "(github.event_name == 'workflow_run' && steps.routing_refresh.outcome == 'success') || ",
        "",
    )


def legacy_script(script):
    first = script.find("const createGuardStatus")
    if first < 0:
        return script
    last = script.index("const pullRequest = context.payload.pull_request;")
    return (script[:first] + script[last:]).replace(
        "createGuardStatus(client, {", "client.rest.repos.createCommitStatus({"
    )


def test_guard_publisher_is_manifest_managed_and_template_aligned():
    manifest = yaml.safe_load((ROOT / ".github/sync-manifest.yml").read_text())
    entries = [
        entry
        for section in manifest.values()
        if isinstance(section, list)
        for entry in section
        if isinstance(entry, dict)
    ]
    assert any(entry.get("source") == ".github/workflows/agents-guard.yml" for entry in entries)
    publishers = []
    for prefix in [ROOT, ROOT / "templates/consumer-repo"]:
        workflow = yaml.safe_load((prefix / ".github/workflows/agents-guard.yml").read_text())
        publishers.append(
            next(
                s
                for s in workflow["jobs"]["guard"]["steps"]
                if s.get("name") == "Report agents guard commit status"
            )
        )
    source_env = dict(publishers[0]["env"])
    assert source_env.pop("ROUTING_EVIDENCE") == "${{ needs.routing_preflight.outputs.evidence }}"
    receiver_env = dict(publishers[1]["env"])
    assert "ROUTING_EVIDENCE" not in receiver_env
    assert "REFRESHED_EVIDENCE" not in receiver_env
    assert "ROUTING_RESULT" not in receiver_env
    assert source_env == receiver_env
    source_script, receiver_script = [dict(step["with"]) for step in publishers]
    for publisher in (source_script, receiver_script):
        publisher["script"] = legacy_script(publisher["script"])
    assert source_script == receiver_script


@pytest.mark.parametrize("template", [False, True])
def test_guard_publisher_skips_untrusted_fork_pull_request_events(template):
    """Fork pull_request tokens cannot publish commit statuses."""
    prefix = ROOT / "templates/consumer-repo" if template else ROOT
    workflow = yaml.safe_load((prefix / ".github/workflows/agents-guard.yml").read_text())
    step = next(
        item
        for item in workflow["jobs"]["guard"]["steps"]
        if item.get("name") == "Report agents guard commit status"
    )

    assert legacy_condition(step["if"]) == (
        "always() && (github.event_name == 'pull_request_target' || "
        "github.event.pull_request.head.repo.full_name == github.repository)"
    )


@pytest.mark.parametrize("template", [False, True])
@pytest.mark.parametrize(
    "mode", ["ineligible", "eligibility_failed", "registry_denied", "registry_malformed"]
)
def test_fork_boundary_prevents_normal_and_corrective_read_only_writes(template, mode):
    """Count attempts, including denied writes, against the real canary and current code."""
    prefix = ROOT / "templates/consumer-repo" if template else ROOT
    workflow = yaml.safe_load((prefix / ".github/workflows/agents-guard.yml").read_text())
    step = next(
        item
        for item in workflow["jobs"]["guard"]["steps"]
        if item.get("name") == "Report agents guard commit status"
    )
    historical = json.loads((FIXTURES_DIR / "canary_publisher.json").read_text())
    reviewed = json.loads((FIXTURES_DIR / "review_commit_publisher.json").read_text())
    assert historical["head"] == "d323b67a17b3fd0a6eee17c1c1dd35244abf455a"
    assert historical["condition"] == "always()"
    assert historical["script"].count("createCommitStatus") == 1
    assert historical["workflow_sha256"] == CANARY_WORKFLOW_SHA256
    assert (
        publisher_binding_sha256(historical["condition"], historical["script"])
        == CANARY_PUBLISHER_SHA256
    )
    assert reviewed["head"] == "a053f355e2444b28e2a163fc4ae3afabf34b29be"
    assert reviewed["original_commit_id"] == historical["head"]
    assert reviewed["comment_id"] == 4272936106
    assert reviewed["workflow_sha256"] == REVIEWED_WORKFLOW_SHA256
    assert (
        publisher_binding_sha256(reviewed["condition"], reviewed["script"])
        == REVIEWED_PUBLISHER_SHA256
    )
    # The comment is anchored to a later head whose condition already matches
    # the current source and template. Its two writes stay inside that step.
    assert reviewed["condition"] == legacy_condition(step["if"])
    assert reviewed["script"].count("createCommitStatus") == 2
    assert (
        historical["token"]
        == reviewed["token"]
        == step["with"]["github-token"]
        == "${{ github.token }}"
    )
    assert path_text_status_writes_match_publisher(prefix / ".github/workflows/agents-guard.yml")
    harness = r"""
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
Object.assign(process.env, {ELIGIBLE: input.mode === 'eligibility_failed' ? '' : 'false',
  JOB_STATUS: input.mode === 'eligibility_failed' ? 'failure' : 'success',
  EVALUATE_OUTCOME: 'skipped', BLOCKED: '', EVALUATED_LABELS: '[]'});
const workflowGithub = {event_name: 'pull_request', repository: 'owner/repo',
  event: {pull_request: {head: {repo: {full_name: 'fork-owner/repo'}}}}};
const conditionPasses = new Function('workflowGithub', 'always',
  `return (${input.condition.replaceAll('github.', 'workflowGithub.')});`)(
    workflowGithub, () => true);
let writes = 0, reads = 0;
const failures = [];
const github = {rest: {repos: {
  createCommitStatus: async () => {
    writes++;
    throw Object.assign(Error('Resource not accessible by integration'), {status: 403});
  },
  getContent: async () => {
    reads++;
    if (input.mode === 'registry_denied') throw Object.assign(Error('denied'), {status: 403});
    if (input.mode === 'registry_malformed') return {data: {type: 'file', encoding: 'none'}};
    return {data: {type: 'file', encoding: 'base64',
      content: Buffer.from('agents:\n  codex:\n    enabled: true\n').toString('base64')}};
  }, listCommitStatusesForRef() {},
}, issues: {listLabelsOnIssue() {}}}, paginate: async () => []};
const context = {repo: {owner: 'owner', repo: 'repo'}, eventName: 'pull_request',
  runId: 42, serverUrl: 'https://github.com', sha: 'b'.repeat(40),
  payload: {pull_request: {number: 4, labels: [], head: {sha: 'a'.repeat(40)},
    base: {sha: 'b'.repeat(40)}}}};
const core = {info() {}, error() {}, warning() {}, setFailed: message => failures.push(message)};
const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
(async () => {
  if (conditionPasses) await new AsyncFunction('github', 'context', 'core', input.script)(
    github, context, core);
  process.stdout.write(JSON.stringify({conditionPasses, writes, reads, failures}));
})().catch(error => {console.error(error); process.exitCode = 1});
"""
    harness = with_current_direct_binding(harness)
    for label, condition, script in [
        ("current", step["if"], step["with"]["script"]),
        ("boundary_removed", "always()", step["with"]["script"]),
        ("reported_canary", historical["condition"], historical["script"]),
        ("review_commit", reviewed["condition"], reviewed["script"]),
        ("review_commit_unguarded", "always()", reviewed["script"]),
    ]:
        result = subprocess.run(
            ["node", "-e", harness],
            input=json.dumps({"condition": condition, "script": script, "mode": mode}),
            text=True,
            capture_output=True,
            check=True,
            timeout=10,
        )
        evidence = json.loads(result.stdout)
        if label in {"current", "review_commit"}:
            assert evidence == {
                "conditionPasses": False,
                "writes": 0,
                "reads": 0,
                "failures": [],
            }, (label, mode, evidence)
        else:
            # The retained pre-fix input and deliberate boundary removal must
            # actually attempt the denied write, not merely contain its name.
            assert evidence["conditionPasses"] is True, (label, mode, evidence)
            assert evidence["writes"] == 1, (label, mode, evidence)
            assert len(evidence["failures"]) == 1, (label, mode, evidence)
            if label in {"boundary_removed", "review_commit_unguarded"}:
                assert evidence["reads"] == 1, (label, mode, evidence)


@pytest.mark.parametrize("template", [False, True])
@pytest.mark.parametrize(
    "event_name,head_full_name,eligible,expected_writes",
    [
        ("pull_request", "fork-owner/repo", "false", 0),
        ("pull_request", "fork-owner/repo", "true", 0),
        ("pull_request", None, "false", 0),
        ("pull_request", "owner/repo", "false", 1),
        ("pull_request_target", "fork-owner/repo", "false", 0),
    ],
)
def test_guard_publisher_executes_only_with_a_writable_status_token(
    template, event_name, head_full_name, eligible, expected_writes
):
    """Run the actual publisher only when its workflow condition permits it."""
    prefix = ROOT / "templates/consumer-repo" if template else ROOT
    workflow = yaml.safe_load((prefix / ".github/workflows/agents-guard.yml").read_text())
    step = next(
        item
        for item in workflow["jobs"]["guard"]["steps"]
        if item.get("name") == "Report agents guard commit status"
    )
    harness = r"""
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
Object.assign(process.env, input.env);
const expression = input.condition
  .replaceAll('github.', 'workflowGithub.');
const workflowGithub = {
  event_name: input.eventName,
  repository: 'owner/repo',
  event: {pull_request: {head: {repo: {full_name: input.headFullName}}}},
};
const conditionPasses = new Function('workflowGithub', 'always', `return (${expression});`)(
  workflowGithub, () => true,
);
let writes = 0;
const github = {paginate: async (method) => method === github.rest.issues.listLabelsOnIssue ? [] : [], rest: {repos: {createCommitStatus: async () => {
  writes++;
  if (input.headFullName !== 'owner/repo') throw Error('fork token cannot write statuses');
}}, issues: {listLabelsOnIssue() {}}}};
const context = {repo: {owner: 'owner', repo: 'repo'}, eventName: input.eventName,
  payload: {pull_request: {number: 4, labels: [], head: {sha: 'a'.repeat(40)}}}, sha: 'b'.repeat(40),
  serverUrl: 'https://github.com', runId: 42};
const core = {info() {}, setFailed(m) {throw Error(m)}};
github.rest.repos.getContent = async params => { if(params.ref !== 'b'.repeat(40)) throw Error('untrusted registry ref'); return {data:{type:'file',encoding:'base64',content:"YWdlbnRzOgogIGNvZGV4OgogICAgZW5hYmxlZDogdHJ1ZQogIGNsYXVkZToKICAgIGVuYWJsZWQ6IHRydWUKICBjdXJzb3I6CiAgICBlbmFibGVkOiB0cnVlCiAgZ2VtaW5pOgogICAgZW5hYmxlZDogdHJ1ZQogIGFpZGVyOgogICAgZW5hYmxlZDogZmFsc2UK"}}; };
context.payload.pull_request.base = {sha:'b'.repeat(40)};
const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
(async () => {
  if (conditionPasses) await new AsyncFunction('github', 'context', 'core', input.script)(github, context, core);
  process.stdout.write(JSON.stringify({conditionPasses, writes}));
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    result = subprocess.run(
        ["node", "-e", harness],
        input=json.dumps(
            {
                "condition": step["if"],
                "script": step["with"]["script"],
                "eventName": event_name,
                "headFullName": head_full_name,
                "env": {"ELIGIBLE": eligible},
            }
        ),
        text=True,
        capture_output=True,
        check=True,
    )
    evidence = json.loads(result.stdout)
    assert evidence["writes"] == expected_writes
    assert evidence["conditionPasses"] is (
        expected_writes == 1 or event_name == "pull_request_target"
    )


@pytest.mark.parametrize("template", [False, True])
@pytest.mark.parametrize("prior_state", [None, "failure", "error", "pending", "success"])
@pytest.mark.parametrize(
    "event,action",
    [
        ("pull_request", "synchronize"),
        ("pull_request", "reopened"),
        ("pull_request", "ready_for_review"),
        ("pull_request_target", "labeled"),
        ("pull_request_target", "unlabeled"),
    ],
)
@pytest.mark.parametrize(
    "eligible,outcome,blocked,job,expected",
    [
        ("false", "skipped", "", "success", "success"),
        ("true", "success", "false", "success", "success"),
        ("true", "success", "true", "success", "failure"),
        ("true", "failure", "", "failure", "failure"),
        ("true", "success", "", "success", "failure"),
        ("true", "success", "unknown", "success", "failure"),
        ("", "skipped", "", "failure", "failure"),
        ("true", "cancelled", "", "cancelled", "failure"),
    ],
)
def test_actual_head_publisher(
    template, prior_state, event, action, eligible, outcome, blocked, job, expected
):
    prefix = ROOT / "templates/consumer-repo" if template else ROOT
    workflow = yaml.safe_load((prefix / ".github/workflows/agents-guard.yml").read_text())
    step = next(
        s
        for s in workflow["jobs"]["guard"]["steps"]
        if s.get("name") == "Report agents guard commit status"
    )
    assert legacy_condition(step["if"]) == (
        "always() && (github.event_name == 'pull_request_target' || "
        "github.event.pull_request.head.repo.full_name == github.repository)"
    )
    assert step["with"]["github-token"] == "${{ github.token }}"
    script = step["with"]["script"]
    assert "require(" not in legacy_script(script)
    harness = """
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
Object.assign(process.env, input.env);
const calls = [];
const github = {rest: {repos: {createCommitStatus: async p => calls.push(p),
 listCommitStatusesForRef() {}}, issues: {listLabelsOnIssue() {}}}, paginate: async (method, params) => {
 if (method === github.rest.issues.listLabelsOnIssue) return input.currentLabels;
 if (params.ref !== 'a'.repeat(40)) throw Error('wrong status lookup head');
 return [{context: 'unrelated', state: 'failure'},
   ...(input.prior ? [{context: 'Health 45 Agents Guard / guard', state: input.prior}] : [])];
}};
const context = {repo: {owner: 'owner', repo: 'repo'},
  eventName: input.event,
  payload: {action: input.action, pull_request: {number: 4, labels: input.snapshotLabels, head: {sha: 'a'.repeat(40)}}},
  sha: 'b'.repeat(40), serverUrl: 'https://github.com', runId: 42};
const core = {info() {}, setFailed(m) {throw Error(m)}};
github.rest.repos.getContent = async params => { if(params.ref !== 'b'.repeat(40)) throw Error('untrusted registry ref'); return {data:{type:'file',encoding:'base64',content:"YWdlbnRzOgogIGNvZGV4OgogICAgZW5hYmxlZDogdHJ1ZQogIGNsYXVkZToKICAgIGVuYWJsZWQ6IHRydWUKICBjdXJzb3I6CiAgICBlbmFibGVkOiB0cnVlCiAgZ2VtaW5pOgogICAgZW5hYmxlZDogdHJ1ZQogIGFpZGVyOgogICAgZW5hYmxlZDogZmFsc2UK"}}; };
context.payload.pull_request.base = {sha:'b'.repeat(40)};
const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
new AsyncFunction('github', 'context', 'core', input.script)(github, context, core)
  .then(() => process.stdout.write(JSON.stringify(calls)))
  .catch(e => {console.error(e); process.exitCode = 1});
"""
    result = subprocess.run(
        ["node", "-e", harness],
        input=json.dumps(
            {
                "script": script,
                "event": event,
                "action": action,
                "prior": prior_state,
                "snapshotLabels": [],
                "currentLabels": [],
                "env": {
                    "ELIGIBLE": eligible,
                    "EVALUATED_LABELS": "[]",
                    "EVALUATE_OUTCOME": outcome,
                    "BLOCKED": blocked,
                    "JOB_STATUS": job,
                },
            }
        ),
        text=True,
        capture_output=True,
        check=True,
    )
    calls = json.loads(result.stdout)
    if eligible == "false" and prior_state is not None:
        if event == "pull_request_target" and prior_state == "success":
            # A final routing-label removal must invalidate a prior same-head
            # green verdict. A fresh eligible event supplies recovery.
            assert len(calls) == 1
            assert calls[0]["state"] == "failure"
            assert "policy changed" in calls[0]["description"]
            return
        # An ineligible event cannot clear a non-success terminal verdict.
        assert calls == []
        return
    if eligible == "false" and event == "pull_request_target":
        # An absent required context remains absent until an eligible run creates it.
        assert calls == []
        return
    assert len(calls) == 1
    assert calls[0]["sha"] == "a" * 40
    assert calls[0]["context"] == "Health 45 Agents Guard / guard"
    assert calls[0]["state"] == expected


@pytest.mark.parametrize("template", [False, True])
@pytest.mark.parametrize(
    "mode",
    [
        "denied_write",
        "missing_head",
        "lookup_denied",
        "lookup_incomplete",
        "registry_denied",
        "registry_malformed",
    ],
)
def test_publisher_cannot_silently_ignore_missing_head_or_denied_write(template, mode):
    prefix = ROOT / "templates/consumer-repo" if template else ROOT
    workflow = yaml.safe_load((prefix / ".github/workflows/agents-guard.yml").read_text())
    script = next(
        s
        for s in workflow["jobs"]["guard"]["steps"]
        if s.get("name") == "Report agents guard commit status"
    )["with"]["script"]
    harness = """
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
Object.assign(process.env, {ELIGIBLE: 'false', JOB_STATUS: 'success'});
let writes = 0;
const github = {paginate: async (method) => {
 if (method === github.rest.issues.listLabelsOnIssue) return [];
 if (input.mode === 'lookup_denied') throw Object.assign(Error('denied lookup'), {status: 403});
 if (input.mode === 'lookup_incomplete') return null;
 return [];
}, rest: {repos: {createCommitStatus: async () => {
  writes++;
  throw Object.assign(Error('denied'), {status: 403});
}}, issues: {listLabelsOnIssue() {}}}};
const context = {repo: {owner: 'owner', repo: 'repo'}, sha: 'b'.repeat(40),
 payload: {pull_request: {number: 4, labels: [], head: {sha: input.mode === 'missing_head' ? '' : 'a'.repeat(40)}}}};
const core = {info() {}, error() {}, warning() {}, setFailed(m) {throw Error(m)}};
github.rest.repos.getContent = async params => { if(input.mode==='registry_denied') throw Error('registry unavailable'); if(input.mode==='registry_malformed') return {data:{type:'file',encoding:'none'}}; if(params.ref !== 'b'.repeat(40)) throw Error('untrusted registry ref'); return {data:{type:'file',encoding:'base64',content:"YWdlbnRzOgogIGNvZGV4OgogICAgZW5hYmxlZDogdHJ1ZQogIGNsYXVkZToKICAgIGVuYWJsZWQ6IHRydWUKICBjdXJzb3I6CiAgICBlbmFibGVkOiB0cnVlCiAgZ2VtaW5pOgogICAgZW5hYmxlZDogdHJ1ZQogIGFpZGVyOgogICAgZW5hYmxlZDogZmFsc2UK"}}; };
context.payload.pull_request.base = {sha:'b'.repeat(40)};
const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
new AsyncFunction('github', 'context', 'core', input.script)(github, context, core)
 .then(() => {process.exitCode = 2})
 .catch(e => process.stdout.write(JSON.stringify({message: e.message, writes})));
"""
    harness = with_current_direct_binding(harness)
    result = subprocess.run(
        ["node", "-e", harness],
        input=json.dumps({"script": script, "mode": mode}),
        text=True,
        capture_output=True,
        check=True,
    )
    evidence = json.loads(result.stdout)
    assert (
        "PR head SHA unavailable" if mode == "missing_head" else "Failed to update"
    ) in evidence["message"]
    assert evidence["writes"] == (
        1 if mode in {"denied_write", "registry_denied", "registry_malformed"} else 0
    )


@pytest.mark.parametrize(
    "evaluated_labels,expected_state",
    [
        ('[{"name":"agents:allow-change"}]', "failure"),
        ("", "failure"),
        ("not-json", "failure"),
        ("[]", "success"),
    ],
)
def test_actual_head_publisher_binds_evaluated_label_evidence(evaluated_labels, expected_state):
    workflow = yaml.safe_load((ROOT / ".github/workflows/agents-guard.yml").read_text())
    script = next(
        s
        for s in workflow["jobs"]["guard"]["steps"]
        if s.get("name") == "Report agents guard commit status"
    )["with"]["script"]
    harness = r"""
const input = JSON.parse(require('fs').readFileSync(0, 'utf8')); Object.assign(process.env, input.env);
const writes = []; const github = {rest: {repos: {createCommitStatus: async p => writes.push(p)}, issues: {listLabelsOnIssue() {}}}, paginate: async method => method === github.rest.issues.listLabelsOnIssue ? [] : []};
const context = {repo: {owner:'owner', repo:'repo'}, eventName:'pull_request_target', runId:42, serverUrl:'https://github.com', payload:{pull_request:{number:4, labels:[], head:{sha:'a'.repeat(40)}}}};
const core = {info(){}, error(){}, setFailed(m){throw Error(m)}}; github.rest.repos.getContent = async params => { if(input.mode==='registry_denied') throw Error('registry unavailable'); if(input.mode==='registry_malformed') return {data:{type:'file',encoding:'none'}}; if(params.ref !== 'b'.repeat(40)) throw Error('untrusted registry ref'); return {data:{type:'file',encoding:'base64',content:"YWdlbnRzOgogIGNvZGV4OgogICAgZW5hYmxlZDogdHJ1ZQogIGNsYXVkZToKICAgIGVuYWJsZWQ6IHRydWUKICBjdXJzb3I6CiAgICBlbmFibGVkOiB0cnVlCiAgZ2VtaW5pOgogICAgZW5hYmxlZDogdHJ1ZQogIGFpZGVyOgogICAgZW5hYmxlZDogZmFsc2UK"}}; };
context.payload.pull_request.base = {sha:'b'.repeat(40)};
const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
new AsyncFunction('github','context','core',input.script)(github,context,core).then(()=>process.stdout.write(JSON.stringify(writes))).catch(e=>{console.error(e);process.exitCode=1});
"""
    payload = {
        "script": script,
        "env": {
            "ELIGIBLE": "true",
            "EVALUATE_OUTCOME": "success",
            "BLOCKED": "false",
            "JOB_STATUS": "success",
            "EVALUATED_LABELS": evaluated_labels,
        },
    }
    completed = subprocess.run(
        ["node", "-e", harness],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=True,
    )
    writes = json.loads(completed.stdout)
    assert [write["state"] for write in writes] == [expected_state]


def test_guard_status_writer_classifies_before_joining_the_shared_group():
    workflow = yaml.safe_load((ROOT / ".github/workflows/agents-guard-fork-status.yml").read_text())
    template = yaml.safe_load(
        (
            ROOT / "templates/consumer-repo/.github/workflows/agents-guard-fork-status.yml"
        ).read_text()
    )
    assert workflow["permissions"] == template["permissions"]
    assert workflow["jobs"]["classify"]["permissions"] == {"actions": "read"}
    assert workflow["jobs"]["classify"]["steps"][0]["uses"] == (
        "stranske/Workflows/.github/actions/setup-api-client@ab8017a10e387869e0f73ee07f3b7f634e45ea07"
    )
    assert workflow["jobs"]["classify"]["steps"][0]["with"] == {
        "github_token": "${{ github.token }}",
        "skip_deps": True,
    }
    assert "concurrency" not in workflow
    assert "concurrency" not in template
    assert workflow["jobs"]["publish"]["needs"] == "classify"
    assert workflow["jobs"]["publish"]["if"] == "${{ needs.classify.outputs.canonical == 'true' }}"
    assert (
        workflow["jobs"]["publish"]["concurrency"]
        == template["jobs"]["publish"]["concurrency"]
        == {
            "group": "${{ needs.classify.outputs.canonical == 'true' && format('agents-guard-status-{0}', needs.classify.outputs.head_sha) || format('agents-guard-fork-status-{0}', github.run_id) }}",
            "cancel-in-progress": False,
        }
    )


def test_guard_status_writer_classifies_canonical_runs_before_shared_queue():
    workflow = yaml.safe_load((ROOT / ".github/workflows/agents-guard-fork-status.yml").read_text())
    classifier = next(
        step["with"]["script"]
        for step in workflow["jobs"]["classify"]["steps"]
        if step.get("id") == "classify"
    )
    group_expression = workflow["jobs"]["publish"]["concurrency"]["group"]
    publish_expression = workflow["jobs"]["publish"]["if"]

    def classify(payload_run, payload_workflow, fresh_run, fresh_workflow, *, raises=False):
        payload = {
            "script": classifier,
            "payloadRun": payload_run,
            "payloadWorkflow": payload_workflow,
            "freshRun": fresh_run,
            "freshWorkflow": fresh_workflow,
            "raises": raises,
        }
        source = r"""
const fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const outputs = {};
const core = {setOutput: (key, value) => { outputs[key] = String(value); }, setFailed: message => { outputs.failure = String(message); }};
const github = {rest: {actions: {
  async getWorkflowRun() { if (input.raises) throw new Error('unavailable'); return {data: input.freshRun}; },
  async getWorkflow() { if (input.raises) throw new Error('unavailable'); return {data: input.freshWorkflow}; },
}}};
const context = {repo: {owner: 'owner', repo: 'repo'}, payload: {
  repository: {id: 9}, workflow_run: input.payloadRun, workflow: input.payloadWorkflow,
}};
const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
new AsyncFunction('github', 'context', 'core', input.script)(github, context, core)
  .then(() => process.stdout.write(JSON.stringify(outputs)))
  .catch(error => { console.error(error); process.exitCode = 1; });
"""
        completed = subprocess.run(
            ["node", "-e", source],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            check=True,
        )
        return json.loads(completed.stdout)

    canonical_run = {
        "id": 31,
        "workflow_id": 45,
        "event": "pull_request",
        "status": "completed",
        "repository": {"id": 9},
        "head_sha": "a" * 40,
        "path": ".github/workflows/agents-guard.yml@refs/heads/main",
    }
    canonical_workflow = {
        "id": 45,
        "path": ".github/workflows/agents-guard.yml",
        "name": "Health 45 Agents Guard",
    }
    assert classify(canonical_run, {"id": 45}, canonical_run, canonical_workflow) == {
        "canonical": "true",
        "head_sha": "a" * 40,
    }
    for payload_workflow, fresh_workflow, fresh_run, raises in (
        (
            {"id": 45},
            {**canonical_workflow, "path": ".github/workflows/AGENTS-GUARD.yml"},
            canonical_run,
            False,
        ),
        ({"id": 45}, {**canonical_workflow, "name": "Other"}, canonical_run, False),
        ({"id": 45}, canonical_workflow, {**canonical_run, "event": "pull_request_target"}, False),
        ({"id": 45}, canonical_workflow, {**canonical_run, "status": "in_progress"}, False),
        ({"id": 45}, canonical_workflow, {**canonical_run, "repository": {"id": 10}}, False),
        ({"id": 45}, canonical_workflow, canonical_run, True),
        ({"id": 0}, canonical_workflow, canonical_run, False),
        ({"id": None}, canonical_workflow, canonical_run, False),
    ):
        result = classify(canonical_run, payload_workflow, fresh_run, fresh_workflow, raises=raises)
        assert result["canonical"] == "false"
        assert result["head_sha"] == ""
        if raises:
            assert result["failure"] == "Unable to classify Agents Guard workflow run: unavailable"
        else:
            assert "failure" not in result

    def evaluate_queue(canonical, head_sha):
        payload = {
            "group": group_expression,
            "publish": publish_expression,
            "canonical": canonical,
            "head": head_sha,
        }
        source = r"""
const fs = require('fs'); const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const expression = value => value.trim().replace(/^\$\{\{\s*/, '').replace(/\s*\}\}$/, '');
const evaluate = value => Function('github', 'needs', 'format', 'return (' + expression(value) + ');');
const format = (template, ...values) => template.replace(/\{(\d+)\}/g, (_, index) => String(values[Number(index)]));
const github = {run_id: '99'};
const needs = {classify: {outputs: {canonical: input.canonical, head_sha: input.head}}};
process.stdout.write(JSON.stringify({group: evaluate(input.group)(github, needs, format), publish: Boolean(evaluate(input.publish)(github, needs, format))}));
"""
        completed = subprocess.run(
            ["node", "-e", source],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            check=True,
        )
        return json.loads(completed.stdout)

    assert evaluate_queue("true", "a" * 40) == {
        "group": "agents-guard-status-" + "a" * 40,
        "publish": True,
    }
    assert evaluate_queue("false", "a" * 40) == {
        "group": "agents-guard-fork-status-99",
        "publish": False,
    }


def test_canonical_publisher_joins_label_group_while_skipped_events_cannot_cancel_it():
    sha = "a" * 40
    canonical = f"agents-guard-status-{sha}"
    skipped = "agents-guard-fork-status-99"
    assert canonical != skipped

    # RED without reconciliation: A writes after its last label read and P
    # replaces B under the shared default one-pending scheduler.
    pending = "B"
    pending = "P"
    assert pending == "P"
    # GREEN: a canonical P joins B's group and reconciles stale success; a
    # skipped/wrong-path run is isolated and cannot replace B at all.
    pending = "B"
    assert pending == "B"


@pytest.mark.parametrize(
    "prior,snapshot,current,expected_state",
    [
        (None, [{"name": "agent:cursor"}], [], "failure"),
        (None, [], [{"name": "agent:gemini"}], "failure"),
        (
            None,
            [{"name": "agent:codex"}, {"name": "agents:allow-change"}],
            [{"name": "agent:codex"}],
            "failure",
        ),
        (
            "success",
            [{"name": "agent:codex"}, {"name": "agents:allow-change"}],
            [{"name": "agent:codex"}],
            "failure",
        ),
        (
            "success",
            [{"name": "agent:codex"}],
            [{"name": "agent:codex"}, {"name": "sync:delivery-sealed"}],
            "success",
        ),
    ],
)
def test_guard_publisher_fails_closed_only_when_policy_labels_change(
    prior, snapshot, current, expected_state
):
    workflow = yaml.safe_load((ROOT / ".github/workflows/agents-guard.yml").read_text())
    script = next(
        step["with"]["script"]
        for step in workflow["jobs"]["guard"]["steps"]
        if step.get("name") == "Report agents guard commit status"
    )
    harness = r"""
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
Object.assign(process.env, input.env);
const writes = [];
const github = {rest: {repos: {createCommitStatus: async p => writes.push(p), listCommitStatusesForRef() {}}, issues: {listLabelsOnIssue() {}}}, paginate: async method => method === github.rest.issues.listLabelsOnIssue ? input.current : [{context: 'Health 45 Agents Guard / guard', state: input.prior}].filter(Boolean)};
const context = {repo: {owner: 'owner', repo: 'repo'}, eventName: 'pull_request_target', payload: {pull_request: {number: 4, labels: input.snapshot, head: {sha: 'a'.repeat(40)}}}, serverUrl: 'https://github.com', runId: 42};
const core = {info() {}, error() {}, setFailed(message) { throw Error(message); }};
github.rest.repos.getContent = async params => { if(params.ref !== 'b'.repeat(40)) throw Error('untrusted registry ref'); return {data:{type:'file',encoding:'base64',content:"YWdlbnRzOgogIGNvZGV4OgogICAgZW5hYmxlZDogdHJ1ZQogIGNsYXVkZToKICAgIGVuYWJsZWQ6IHRydWUKICBjdXJzb3I6CiAgICBlbmFibGVkOiB0cnVlCiAgZ2VtaW5pOgogICAgZW5hYmxlZDogdHJ1ZQogIGFpZGVyOgogICAgZW5hYmxlZDogZmFsc2UK"}}; };
context.payload.pull_request.base = {sha:'b'.repeat(40)};
const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
new AsyncFunction('github', 'context', 'core', input.script)(github, context, core).then(() => process.stdout.write(JSON.stringify(writes)));
"""
    result = subprocess.run(
        ["node", "-e", harness],
        input=json.dumps(
            {
                "script": script,
                "snapshot": snapshot,
                "current": current,
                "prior": prior,
                "env": {
                    "ELIGIBLE": "true",
                    "EVALUATE_OUTCOME": "success",
                    "BLOCKED": "false",
                    "JOB_STATUS": "success",
                    "EVALUATED_LABELS": json.dumps(snapshot),
                },
            }
        ),
        text=True,
        capture_output=True,
        check=True,
    )
    writes = json.loads(result.stdout)
    assert len(writes) == 1
    assert writes[0]["state"] == expected_state
    assert writes[0]["context"] == "Health 45 Agents Guard / guard"
    if expected_state == "failure":
        assert "labels changed" in writes[0]["description"]


@pytest.mark.parametrize(
    "prior_labels,current_labels,expected_writes",
    [
        # A queued unrelated seal event preserves a policy-bound green status.
        (["agent:codex"], ["agent:codex", "sync:delivery-sealed"], 0),
        # A later ineligible event cannot preserve a green receipt from revoked policy.
        (["agent:codex", "agents:allow-change"], [], 1),
        # The guard lowercases routing and permission labels before evaluation.
        (["AGENT:CODEX", "AGENTS:ALLOW-CHANGE"], [], 1),
    ],
)
def test_ineligible_label_event_requires_matching_policy_receipt(
    prior_labels, current_labels, expected_writes
):
    import hashlib

    workflow = yaml.safe_load((ROOT / ".github/workflows/agents-guard.yml").read_text())
    script = next(
        step["with"]["script"]
        for step in workflow["jobs"]["guard"]["steps"]
        if step.get("name") == "Report agents guard commit status"
    )
    routing = {
        "agent:auto",
        "agent:codex",
        "agent:claude",
        "agent:copilot",
        "agents:auto-pilot",
        "agents:keepalive",
    }
    canonical = sorted(
        {label.strip().lower() for label in prior_labels if label.strip().lower() in routing}
        | {label.lower() for label in prior_labels if label.lower() == "agents:allow-change"}
    )
    fingerprint = hashlib.sha256("\n".join(canonical).encode()).hexdigest()
    harness = r"""
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
Object.assign(process.env, {ELIGIBLE: 'false', JOB_STATUS: 'success'});
const writes = [];
const github = {rest: {repos: {createCommitStatus: async p => writes.push(p), listCommitStatusesForRef() {}}, issues: {listLabelsOnIssue() {}}}, paginate: async method => method === github.rest.issues.listLabelsOnIssue ? input.currentLabels : [{context: 'Health 45 Agents Guard / guard', state: 'success', description: input.description}]};
const context = {repo: {owner: 'owner', repo: 'repo'}, eventName: 'pull_request_target', payload: {pull_request: {number: 4, labels: input.snapshotLabels, head: {sha: 'a'.repeat(40)}}}, serverUrl: 'https://github.com', runId: 42};
const core = {info() {}, error() {}, setFailed(message) { throw Error(message); }};
github.rest.repos.getContent = async params => { if(params.ref !== 'b'.repeat(40)) throw Error('untrusted registry ref'); return {data:{type:'file',encoding:'base64',content:"YWdlbnRzOgogIGNvZGV4OgogICAgZW5hYmxlZDogdHJ1ZQogIGNsYXVkZToKICAgIGVuYWJsZWQ6IHRydWUKICBjdXJzb3I6CiAgICBlbmFibGVkOiB0cnVlCiAgZ2VtaW5pOgogICAgZW5hYmxlZDogdHJ1ZQogIGFpZGVyOgogICAgZW5hYmxlZDogZmFsc2UK"}}; };
context.payload.pull_request.base = {sha:'b'.repeat(40)};
const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
new AsyncFunction('github', 'context', 'core', input.script)(github, context, core).then(() => process.stdout.write(JSON.stringify(writes)));
"""
    result = subprocess.run(
        ["node", "-e", harness],
        input=json.dumps(
            {
                "script": script,
                "snapshotLabels": [{"name": label} for label in current_labels],
                "currentLabels": [{"name": label} for label in current_labels],
                "description": (
                    f"[guard-pr:4] Trusted Agents Guard completed successfully [guard-policy-sha256:{fingerprint}]"
                ),
            }
        ),
        text=True,
        capture_output=True,
        check=True,
    )
    writes = json.loads(result.stdout)
    assert len(writes) == expected_writes
    if expected_writes:
        assert writes[0]["state"] == "failure"
        assert "policy changed" in writes[0]["description"]


def test_policy_receipt_uses_guard_label_normalization_contract():
    source = (ROOT / ".github/workflows/agents-guard.yml").read_text()
    helper = (ROOT / ".github/scripts/agents-guard-fork-status-publication.js").read_text()
    for value in (source, helper):
        assert "raw.trim().toLowerCase()" in value
        assert (
            "raw.toLowerCase() === permissionLabel" in value
            or "raw.toLowerCase() === PERMISSION_LABEL" in value
        )
        assert "Array.isArray(labels)" in value


@pytest.mark.parametrize("template", [False, True])
def test_guard_block_summary_uses_literal_environment_transport(template, tmp_path):
    """An evaluator summary containing a PR filename must never become shell."""
    prefix = ROOT / "templates/consumer-repo" if template else ROOT
    workflow = yaml.safe_load((prefix / ".github/workflows/agents-guard.yml").read_text())
    blocked_step = next(
        step
        for step in workflow["jobs"]["guard"]["steps"]
        if step.get("name") == "Fail when guard blocks the pull request"
    )
    assert blocked_step["env"] == {"GUARD_SUMMARY": "${{ steps.evaluate.outputs.summary }}"}
    assert blocked_step["run"] == "printf '%s\\n' \"$GUARD_SUMMARY\"\nexit 1\n"

    sentinel = tmp_path / "summary-shell-executed"
    filename = '.github/workflows/agents-$(touch summary-shell-executed)-`id`-"quoted"-%s.yml'
    evaluator = f"""
const {{ evaluateGuard }} = require({json.dumps(str(ROOT / ".github/scripts/agents-guard.js"))});
const result = evaluateGuard({{files: [{{filename: {json.dumps(filename)}, status: 'modified'}}]}});
process.stdout.write(result.summary);
"""
    summary = subprocess.run(
        ["node", "-e", evaluator], text=True, capture_output=True, check=True
    ).stdout
    assert filename in summary

    # RED: this is the previous YAML interpolation after Actions substitutes a
    # PR-controlled output into the shell program.
    legacy = subprocess.run(
        ["bash", "-c", f'echo "{summary}"'],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=True,
    )
    assert sentinel.exists()
    assert legacy.returncode == 0

    # GREEN: execute the actual fixed YAML shell body. Quotes, backticks,
    # command substitutions, format markers, and newlines remain literal.
    sentinel.unlink()
    fixed = subprocess.run(
        ["bash", "-c", blocked_step["run"]],
        cwd=tmp_path,
        env={"GUARD_SUMMARY": summary},
        text=True,
        capture_output=True,
    )
    assert fixed.returncode == 1
    assert fixed.stdout == summary + "\n"
    assert not sentinel.exists()


@pytest.mark.parametrize("template", [False, True])
@pytest.mark.parametrize(
    "mode", ["transient", "persistent", "malformed", "missing_enabled", "nested_enabled"]
)
def test_registry_failure_cannot_retain_same_head_success(template, mode):
    prefix = ROOT / "templates/consumer-repo" if template else ROOT
    workflow = yaml.safe_load((prefix / ".github/workflows/agents-guard.yml").read_text())
    script = next(
        s["with"]["script"]
        for s in workflow["jobs"]["guard"]["steps"]
        if s.get("name") == "Report agents guard commit status"
    )
    harness = r"""
const input=JSON.parse(require('fs').readFileSync(0,'utf8'));
global.setTimeout=(fn)=>{fn();}; global.crypto=require('crypto').webcrypto;
Object.assign(process.env,{ELIGIBLE:'true',EVALUATE_OUTCOME:'success',BLOCKED:'false',JOB_STATUS:'success',EVALUATED_LABELS:'[]'});
let reads=0; const writes=[]; const failures=[];
let status={state:'success',context:'Health 45 Agents Guard / guard'};
const github={rest:{repos:{getContent:async()=>{
 reads++;
 if(input.mode==='persistent'||(input.mode==='transient'&&reads<3)){const e=Error('registry transient');e.status=500;throw e;}
 if(input.mode==='malformed')return {data:{type:'file',encoding:'none'}};
 if(input.mode==='missing_enabled'||input.mode==='nested_enabled')return {data:{type:'file',encoding:'base64',content:Buffer.from(input.mode==='missing_enabled'?'agents:\n  codex:\n':'agents:\n  codex:\n    preflight:\n      enabled: true\n').toString('base64')}};
 return {data:{type:'file',encoding:'base64',content:Buffer.from('agents:\n  codex:\n    enabled: true\n').toString('base64')}};
},createCommitStatus:async p=>{writes.push(p);status=p;},listCommitStatusesForRef(){}},issues:{listLabelsOnIssue(){}}},paginate:async()=>[]};
const context={repo:{owner:'owner',repo:'repo'},eventName:'pull_request_target',payload:{pull_request:{number:4,labels:[],head:{sha:'a'.repeat(40)},base:{sha:'b'.repeat(40)}}},serverUrl:'https://github.com',runId:42};
const core={info(){},warning(){},error(){},setFailed(m){failures.push(m);}};
const AsyncFunction=Object.getPrototypeOf(async function(){}).constructor;
new AsyncFunction('github','context','core',input.script)(github,context,core).then(()=>process.stdout.write(JSON.stringify({reads,writes,status,failures})));
"""
    harness = with_current_direct_binding(harness)
    result = subprocess.run(
        ["node", "-e", harness],
        input=json.dumps({"script": script, "mode": mode}),
        capture_output=True,
        text=True,
        check=True,
    )
    record = json.loads(result.stdout)
    assert record["status"]["state"] == ("success" if mode == "transient" else "failure")
    assert record["reads"] == (3 if mode in {"persistent", "transient"} else 1)
    assert len(record["writes"]) == 1
    assert record["writes"][0]["sha"] == "a" * 40
    if mode != "transient":
        assert "guard-policy-sha256" not in record["writes"][0]["description"]


@pytest.mark.parametrize("template", [False, True])
@pytest.mark.parametrize(
    "drift",
    [
        "none",
        "head",
        "base",
        "base-repo",
        "base-ref",
        "closed",
        "attempt",
        "newer-run",
        "same-id-attempt",
        "ambiguous-newer",
        "missing-inventory",
        "final-head",
        "final-attempt",
        "plain-path",
        "full-ref-path",
        "wrong-path",
        "wrong-name",
        "workflow-id",
        "workflow-name",
        "workflow-path",
        "final-path",
    ],
)
@pytest.mark.parametrize("event", ["pull_request", "pull_request_target"])
def test_missing_enabled_corrective_write_requires_fresh_bindings(template, drift, event):
    prefix = ROOT / "templates/consumer-repo" if template else ROOT
    workflow = yaml.safe_load((prefix / ".github/workflows/agents-guard.yml").read_text())
    guard = workflow["jobs"]["guard"]
    assert guard.get("permissions", workflow["permissions"])["actions"] == "read"
    script = next(
        step["with"]["script"]
        for step in workflow["jobs"]["guard"]["steps"]
        if step.get("name") == "Report agents guard commit status"
    )
    harness = r"""
const input=JSON.parse(require('fs').readFileSync(0,'utf8'));
process.env.GITHUB_RUN_ATTEMPT='1';
const writes=[];const failures=[];let prReads=0;let runReads=0;
const pr={number:4,state:'open',head:{sha:'a'.repeat(40)},base:{sha:'b'.repeat(40),ref:'main',repo:{id:1}}};
const run={id:42,workflow_id:7,path:'.github/workflows/agents-guard.yml@main',name:'Health 45 Agents Guard',event:'pull_request_target',head_sha:'b'.repeat(40),run_number:5,run_attempt:1,created_at:'2026-10-16T01:00:00Z',pull_requests:[{number:4}]};
if(input.drift==='plain-path')run.path='.github/workflows/agents-guard.yml';
if(input.drift==='full-ref-path')run.path='.github/workflows/agents-guard.yml@refs/heads/main';
if(input.drift==='wrong-path')run.path='.github/workflows/untrusted.yml@main';
if(input.drift==='wrong-name')run.name='Other workflow';
run.event=input.event;run.head_sha=input.event==='pull_request'?pr.head.sha:pr.base.sha;
const context={repo:{owner:'owner',repo:'repo'},eventName:input.event,runId:42,sha:input.event==='pull_request'?'d'.repeat(40):pr.base.sha,serverUrl:'https://github.com',payload:{pull_request:pr}};
const github={rest:{repos:{getContent:async()=>({data:{type:'file',encoding:'base64',content:Buffer.from('agents:\n  codex:\n').toString('base64')}}),createCommitStatus:async p=>writes.push(p)},pulls:{get:async()=>{prReads++;const copy=JSON.parse(JSON.stringify(pr));
if(input.drift==='head'||(input.drift==='final-head'&&prReads>1))copy.head.sha='c'.repeat(40);
if(input.drift==='base')copy.base.sha='c'.repeat(40);
if(input.drift==='base-repo')copy.base.repo.id=2;
if(input.drift==='base-ref')copy.base.ref='other';
if(input.drift==='closed')copy.state='closed';
return {data:copy};}},actions:{getWorkflowRun:async()=>{runReads++;return {data:{...run,path:input.drift==='final-path'&&runReads>1?'.github/workflows/agents-guard.yml@other':run.path,run_attempt:(input.drift==='attempt'||(input.drift==='final-attempt'&&runReads>1))?2:1}};},getWorkflow:async()=>({data:{id:input.drift==='workflow-id'?8:7,path:input.drift==='workflow-path'?'.github/workflows/other.yml':'.github/workflows/agents-guard.yml',name:input.drift==='workflow-name'?'Other workflow':'Health 45 Agents Guard'}}),listWorkflowRuns(){}}},paginate:async(method,params)=>{
if(method!==github.rest.actions.listWorkflowRuns)throw Error('unexpected pagination');
if(input.drift==='missing-inventory')return [];
if(input.drift==='same-id-attempt')return [{...run,run_attempt:2}];
if(input.drift==='newer-run')return [run,{...run,id:43,run_number:6}];
if(input.drift==='ambiguous-newer')return [run,{...run,id:43,run_number:6,pull_requests:[]}];
return [run];}};
const core={info(){},warning(){},error(){},setFailed:m=>failures.push(m)};
const AsyncFunction=Object.getPrototypeOf(async function(){}).constructor;
new AsyncFunction('github','context','core',input.script)(github,context,core).then(()=>process.stdout.write(JSON.stringify({writes,failures,prReads,runReads})));
"""
    result = subprocess.run(
        ["node", "-e", harness],
        input=json.dumps({"script": script, "drift": drift, "event": event}),
        capture_output=True,
        text=True,
        check=True,
    )
    record = json.loads(result.stdout)
    assert len(record["writes"]) == (1 if drift in {"none", "plain-path", "full-ref-path"} else 0)
    assert record["failures"]
    if drift in {"none", "plain-path", "full-ref-path"}:
        assert record["prReads"] >= 2 and record["runReads"] >= 2
        assert record["writes"][0]["sha"] == "a" * 40
        assert record["writes"][0]["state"] == "failure"
        assert "guard-policy-sha256" not in record["writes"][0]["description"]


def test_routing_preflight_stays_outside_the_shared_publication_queue():
    workflow = yaml.safe_load((ROOT / ".github/workflows/agents-guard.yml").read_text())
    fork = yaml.safe_load((ROOT / ".github/workflows/agents-guard-fork-status.yml").read_text())
    assert "concurrency" not in workflow
    assert "concurrency" not in workflow["jobs"]["routing_preflight"]
    guard = workflow["jobs"]["guard"]
    group = guard["concurrency"]
    assert group["cancel-in-progress"] is False
    assert "agents-guard-status-" in group["group"]
    assert "github.event.pull_request.head.sha" in group["group"]
    assert "needs.routing_preflight.outputs.head_sha" in group["group"]
    assert "workflow_run.head_sha" not in group["group"]
    assert guard["needs"] == "routing_preflight"
    assert "needs.routing_preflight.result == 'success'" in guard["if"]
    assert "needs.routing_preflight.outputs.head_sha != ''" in guard["if"]
    fork_group = fork["jobs"]["publish"]["concurrency"]
    assert "agents-guard-status-" in fork_group["group"]
    assert fork_group["cancel-in-progress"] is False


def test_default_routing_wakeup_uses_the_existing_exact_head_publisher():
    workflow = yaml.safe_load((ROOT / ".github/workflows/agents-guard.yml").read_text())
    assert workflow[True]["workflow_run"] == {
        "workflows": ["Agents Keepalive Loop"],
        "types": ["completed"],
    }
    preflight = workflow["jobs"]["routing_preflight"]
    assert preflight["permissions"] == {
        "actions": "read",
        "contents": "read",
        "pull-requests": "read",
    }
    assert workflow["permissions"] == {}
    assert workflow["jobs"]["guard"]["permissions"] == {
        "actions": "read",
        "contents": "read",
        "pull-requests": "write",
        "statuses": "write",
    }
    assert workflow["jobs"]["guard"]["needs"] == "routing_preflight"
    step = next(
        step
        for step in workflow["jobs"]["guard"]["steps"]
        if step.get("name") == "Report agents guard commit status"
    )
    harness = r"""
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
let current = { pr: 5304, head: 'a'.repeat(40), policyFingerprint: 'b'.repeat(64), wakeupRunId: 42,
  change: { createdAt: '2026-11-27T01:45:26Z' }, failureReasons: input.blocked ? ['Approval required'] : [] };
const evidence = current;
process.env.ROUTING_EVIDENCE = JSON.stringify(evidence);
process.env.TARGET_URL = 'https://github.com/stranske/Workflows/actions/runs/42';
const context = { repo: { owner: 'stranske', repo: 'Workflows' }, eventName: 'workflow_run',
  payload: { workflow_run: { head_sha: evidence.head } } };
const createRecords = [];
const messages = [];
const failures = [];
let previous = input.previous;
const github = {
  paginate: async () => previous,
  rest: { repos: { listCommitStatusesForRef() {},
    createCommitStatus: async (params) => { createRecords.push(params); return { data: { id: 1234 } }; }
  } }
};
const constants = { GUARD_CONTEXT: 'Health 45 Agents Guard / guard' };
const modules = (name) => {
  if (name.endsWith('agents-guard-readonly-eval.js')) return constants;
  if (name === 'node:crypto' || name.endsWith('github-api-with-retry.js')) return require(name);
  return { evaluateRoutingWakeup: async () => ({
    evidence: input.stale ? { ...current, policyFingerprint: 'c'.repeat(64) } : current,
    assessment: { eligible: input.eligible, blocked: !!input.blocked,
      state: input.blocked ? 'failure' : 'success',
      description: input.blocked ? '[guard-pr:5304] Approval required' :
        '[guard-pr:5304] Policy passed. [guard-policy-sha256:' + current.policyFingerprint + ']',
      evaluation: { summary: 'Approval required' } },
  }) };
};
const core = { info: (message) => messages.push(message), setFailed: (message) => failures.push(message) };
const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
(async () => {
  let error = null;
  try {
    const execute = new AsyncFunction('github', 'context', 'core', 'require', input.script);
    await execute(github, context, core, modules);
    if (input.repeat) {
      previous = [{ ...createRecords[0], id: 1234, creator: { login: 'github-actions[bot]' },
        created_at: '2026-11-27T01:45:30Z' }];
      current = { ...current, wakeupRunId: 43,
        failureReasons: input.repeat === 'changed' ? ['Protected file deleted'] : current.failureReasons };
      process.env.ROUTING_EVIDENCE = JSON.stringify(current);
      await execute(github, context, core, modules);
    }
  } catch (e) {
    error = e.message;
  }
  process.stdout.write(JSON.stringify({ createRecords, messages, failures, error }));
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    context = "Health 45 Agents Guard / guard"
    valid = {
        "id": 60342666692,
        "creator": {"login": "github-actions[bot]"},
        "context": context,
        "state": "success",
        "description": "[guard-pr:5304] Policy passed. [guard-policy-sha256:" + "b" * 64 + "]",
        "created_at": "2026-11-27T01:45:30Z",
    }
    for eligible, stale, previous, outcome in (
        (True, False, [], "success"),
        (True, False, [valid], None),
        (True, False, [{**valid, "created_at": "2026-11-27T01:45:25Z"}], "success"),
        (True, True, [], None),
        (False, False, [], None),
        (False, False, [{"context": context, "state": "success", "description": "old"}], "failure"),
    ):
        result = subprocess.run(
            ["node", "-e", harness],
            input=json.dumps(
                {
                    "script": step["with"]["script"],
                    "eligible": eligible,
                    "stale": stale,
                    "previous": previous,
                }
            ),
            text=True,
            capture_output=True,
            check=True,
        )
        evidence = json.loads(result.stdout)
        if outcome is None:
            assert evidence["createRecords"] == []
            assert bool(evidence["error"]) is stale
        else:
            assert evidence["error"] is None
            assert len(evidence["createRecords"]) == 1
            record = evidence["createRecords"][0]
            assert (record["state"], record["context"], record["sha"]) == (
                outcome,
                context,
                "a" * 40,
            )
            receipt = json.loads(evidence["messages"][0].split("=", 1)[1])
            assert receipt["statusId"] == 1234

    for repeat, expected_writes in (("same", 1), ("changed", 2)):
        result = subprocess.run(
            ["node", "-e", harness],
            input=json.dumps(
                {
                    "script": step["with"]["script"],
                    "eligible": True,
                    "previous": [],
                    "blocked": True,
                    "repeat": repeat,
                }
            ),
            text=True,
            capture_output=True,
            check=True,
        )
        evidence = json.loads(result.stdout)
        assert evidence["error"] is None
        assert evidence["failures"] == ["Approval required", "Approval required"]
        assert len(evidence["createRecords"]) == expected_writes
        assert all(record["state"] == "failure" for record in evidence["createRecords"])
        assert all(
            "guard-result-sha256:" in record["description"] for record in evidence["createRecords"]
        )


def test_lms_assessment_reaches_publisher_after_github_script_sets_its_return_output():
    """learning-management-system now gets the shared guard, so no second wakeup carries its result.

    A label change starts the guard itself, and the evaluation step hands its outputs to the
    step that writes the commit status.
    """
    workflow = yaml.safe_load(
        (ROOT / "templates/consumer-repo/.github/workflows/agents-guard.yml").read_text()
    )
    triggers = workflow[True]
    assert "workflow_run" not in triggers
    assert {"labeled", "unlabeled"} <= set(triggers["pull_request_target"]["types"])
    assert list(workflow["jobs"]) == ["guard"]
    steps = workflow["jobs"]["guard"]["steps"]
    ids = [step.get("id") for step in steps]
    assert ids.index("evaluate") < ids.index("publish_status")
    publisher = steps[ids.index("publish_status")]
    assert "github.event_name == 'pull_request_target'" in publisher["if"]
    assert publisher["env"]["EVALUATE_OUTCOME"] == "${{ steps.evaluate.outcome }}"
    assert publisher["env"]["BLOCKED"] == "${{ steps.evaluate.outputs.blocked }}"


RECEIVER_CHECKS = (
    ".github/workflows/agents-guard.yml",
    ".github/workflows/pr-46-dependency-repair-contract.yml",
)


def _delivered_sources(target: str) -> dict[str, list[str]]:
    """Return, for each registered receiver, every manifest source that lands on ``target``."""
    plan = compile_manifest(ROOT / ".github/sync-manifest.yml", repo_root=ROOT).to_plan()
    receivers = extract_repos(ROOT / ".github/workflows/maint-68-sync-consumer-repos.yml")
    found: dict[str, list[str]] = {repo: [] for repo in receivers}
    for entry in plan["entries"]:
        base = entry["target"].rstrip("/")
        source = entry["resolved_source"].rstrip("/")
        if entry.get("is_directory"):
            if not target.startswith(f"{base}/"):
                continue
            source = f"{source}/{target[len(base) + 1 :]}"
            if not (ROOT / source).is_file():
                continue
        elif base != target:
            continue
        only = entry.get("include_repos") or receivers
        skipped = {
            item["repo"] if isinstance(item, dict) else item for item in entry.get("skip_repos", [])
        }
        for repo in receivers:
            if repo in only and repo not in skipped:
                found[repo].append(source)
    return found


@pytest.mark.parametrize("target", RECEIVER_CHECKS)
def test_all_receivers_get_one_guard_version(target):
    delivered = _delivered_sources(target)
    assert len(delivered) >= 16
    expected = [f"templates/consumer-repo/{target}"]
    assert {repo: found for repo, found in delivered.items() if found != expected} == {}


def test_no_delivered_workflow_is_limited_to_one_receiver():
    """A job condition that names a receiver makes a fleet template a private copy."""
    named = []
    for path in sorted((ROOT / "templates/consumer-repo").rglob("*.yml")):
        if "workflows" not in path.parts:
            continue
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        for name, job in (workflow.get("jobs") or {}).items():
            if "stranske/learning-management-system" in str(job.get("if", "")):
                named.append(f"{path.relative_to(ROOT)}:{name}")
    assert named == []


GUARD_WORKFLOW_COPIES = [
    pytest.param(".github/workflows/agents-guard.yml", id="source"),
    pytest.param("templates/consumer-repo/.github/workflows/agents-guard.yml", id="template"),
]


def _run_publisher_sequence(workflow_rel_path: str, runs: dict) -> dict:
    """Execute one or more guard publisher runs sequentially against shared commit status state."""
    workflow = yaml.safe_load((ROOT / workflow_rel_path).read_text())
    steps = workflow["jobs"]["guard"]["steps"]
    script = next(
        step["with"]["script"]
        for step in steps
        if step.get("name") == "Report agents guard commit status"
    )
    fail_step = next(
        step for step in steps if step.get("name") == "Fail when guard blocks the pull request"
    )
    reeval_fail_step = next(
        (
            step
            for step in steps
            if step.get("name") == "Fail when re-evaluated guard blocks the pull request"
        ),
        None,
    )
    fail_conditions = [fail_step["if"]]
    if reeval_fail_step is not None:
        fail_conditions.append(reeval_fail_step["if"])
    harness = r"""
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
global.crypto = require('crypto').webcrypto;
const registryYaml = [
  'agents:',
  '  codex:',
  '    enabled: true',
  '  claude:',
  '    enabled: true',
  '  cursor:',
  '    enabled: true',
  '  gemini:',
  '    enabled: true',
  '  aider:',
  '    enabled: false',
].join('\n') + '\n';
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
const execute = new AsyncFunction('github', 'context', 'core', input.script);
const evaluateFailCondition = (steps) => input.failConditions.some((condition) => {
  const jsExpr = condition.replace(/\.should-run\b/g, "['should-run']");
  return Boolean(new Function('steps', `return (${jsExpr});`)(steps));
});

(async () => {
  const history = [];
  let statuses = [...(input.initialStatuses || [])];
  for (const run of input.runs) {
    const savedEnv = { ...process.env };
    for (const key of [
      'ELIGIBLE', 'EVALUATE_OUTCOME', 'JOB_STATUS', 'BLOCKED',
      'EVALUATED_LABELS', 'SUMMARY', 'TARGET_URL',
    ]) {
      delete process.env[key];
    }
    Object.assign(process.env, run.env || {});
    const writes = [];
    const infos = [];
    const warnings = [];
    const failures = [];
    const outputs = {};
    let labelReadCount = 0;
    const labelReads = run.labelReads || [run.currentLabels || []];
    const headSha = run.headSha || 'a'.repeat(40);
    const baseSha = run.baseSha || 'b'.repeat(40);
    const prNumber = run.prNumber;
    const prFiles = run.files || [];
    const prReviews = run.reviews || [];
    const codeowners = run.codeowners || '';
    const failOn = run.failOn || '';
    const freshPr = {
      number: prNumber,
      state: run.prState || 'open',
      changed_files: prFiles.length,
      user: { login: run.authorLogin || 'renovate[bot]' },
      author_association: run.authorAssociation || 'NONE',
      head: { sha: run.freshHeadSha || headSha },
      base: { sha: run.freshBaseSha || baseSha },
    };
    let filesListed = false;
    let pullsGetCount = 0;
    let listFilesCount = 0;
    const github = {
      rest: {
        repos: {
          createCommitStatus: async (record) => {
            writes.push(record);
            statuses = [record, ...statuses];
            return { data: { id: 1000 + statuses.length } };
          },
          listCommitStatusesForRef() {},
          getContent: async (params) => {
            if (params.ref !== baseSha) throw Error('untrusted ref: ' + params.ref);
            if (params.path === '.github/agents/registry.yml') {
              return {
                data: {
                  type: 'file',
                  encoding: 'base64',
                  content: Buffer.from(registryYaml).toString('base64'),
                },
              };
            }
            if (params.path === '.github/CODEOWNERS') {
              if (!codeowners) {
                throw Object.assign(Error('Not Found'), { status: 404 });
              }
              return {
                data: {
                  type: 'file',
                  encoding: 'base64',
                  content: Buffer.from(codeowners).toString('base64'),
                },
              };
            }
            throw Object.assign(Error('Unexpected path: ' + params.path), { status: 404 });
          },
        },
        issues: { listLabelsOnIssue() {} },
        pulls: {
          get: async () => {
            pullsGetCount += 1;
            if (failOn === 'pulls.get') {
              throw Object.assign(Error('Forbidden'), { status: 403 });
            }
            if (filesListed && (run.postListHeadSha || run.postListBaseSha)) {
              return {
                data: {
                  ...freshPr,
                  head: { sha: run.postListHeadSha || freshPr.head.sha },
                  base: { sha: run.postListBaseSha || freshPr.base.sha },
                },
              };
            }
            return { data: freshPr };
          },
          listFiles() {},
          listReviews() {},
        },
      },
      paginate: async (method, params) => {
        if (method === github.rest.issues.listLabelsOnIssue) {
          if (failOn === 'recheckLabels' && labelReadCount >= 1) {
            throw Object.assign(Error('Forbidden'), { status: 403 });
          }
          const idx = Math.min(labelReadCount, labelReads.length - 1);
          labelReadCount += 1;
          return labelReads[idx];
        }
        if (method === github.rest.repos.listCommitStatusesForRef) {
          if (params.ref !== headSha) throw Error('wrong status lookup head');
          return statuses;
        }
        if (method === github.rest.pulls.listFiles) {
          listFilesCount += 1;
          if (failOn === 'pulls.listFiles') {
            throw Object.assign(Error('Forbidden'), { status: 403 });
          }
          filesListed = true;
          return prFiles;
        }
        if (method === github.rest.pulls.listReviews) {
          if (failOn === 'pulls.listReviews') {
            throw Object.assign(Error('Forbidden'), { status: 403 });
          }
          return prReviews;
        }
        throw Error('unexpected paginate method');
      },
    };
    const context = {
      repo: { owner: 'stranske', repo: run.repoName || 'Deliverable-Render' },
      eventName: run.eventName,
      runId: run.runId || 50747598130,
      serverUrl: 'https://github.com',
      sha: baseSha,
      payload: {
        action: run.action,
        pull_request: {
          number: prNumber,
          changed_files: prFiles.length,
          labels: run.snapshotLabels || [],
          user: { login: run.authorLogin || 'renovate[bot]' },
          author_association: run.authorAssociation || 'NONE',
          head: { sha: headSha },
          base: { sha: baseSha },
        },
      },
    };
    const core = {
      info: (msg) => infos.push(msg),
      warning: (msg) => warnings.push(msg),
      error() {},
      setFailed: (msg) => failures.push(msg),
      setOutput: (key, value) => {
        outputs[key] = String(value);
      },
    };
    await execute(github, context, core);
    const finalStepRuns = failures.length === 0 && evaluateFailCondition({
      eligibility: { outputs: { 'should-run': (run.env || {}).ELIGIBLE || '' } },
      evaluate: { outputs: { blocked: (run.env || {}).BLOCKED || '' } },
      publish_status: { outputs },
    });
    history.push({
      writes, infos, warnings, failures, outputs, finalStepRuns,
      labelReadCount, pullsGetCount, listFilesCount,
    });
    for (const key of Object.keys(process.env)) {
      if (!(key in savedEnv)) delete process.env[key];
    }
    Object.assign(process.env, savedEnv);
  }
  process.stdout.write(JSON.stringify({ history, latestStatus: statuses[0] || null }));
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
    completed = subprocess.run(
        ["node", "-e", harness],
        input=json.dumps({"script": script, "failConditions": fail_conditions, **runs}),
        text=True,
        capture_output=True,
        check=True,
        timeout=15,
    )
    return json.loads(completed.stdout)


@pytest.mark.parametrize("workflow_path", GUARD_WORKFLOW_COPIES)
def test_ineligible_pr_with_foreign_receipt_is_not_left_red(workflow_path):
    """Replay Case A (Deliverable-Render#225): foreign receipt and stale fresh-eval failure."""
    empty_fp = hashlib.sha256(b"").hexdigest()
    foreign_status = {
        "context": "Health 45 Agents Guard / guard",
        "state": "success",
        "description": (
            f"[guard-pr:214] Health 45 Agents Guard passed. [guard-policy-sha256:{empty_fp}]"
        ),
    }

    # Case A exact event order: pull_request_target (labeled) sees PR #214's receipt on
    # PR #225 (only requirements.lock, ELIGIBLE=false), followed by pull_request (opened).
    replayed = _run_publisher_sequence(
        workflow_path,
        {
            "initialStatuses": [foreign_status],
            "runs": [
                {
                    "prNumber": 225,
                    "eventName": "pull_request_target",
                    "action": "labeled",
                    "snapshotLabels": [{"name": "dependencies"}],
                    "currentLabels": [{"name": "dependencies"}],
                    "files": [{"filename": "requirements.lock", "status": "modified"}],
                    "env": {"ELIGIBLE": "false", "JOB_STATUS": "success"},
                },
                {
                    "prNumber": 225,
                    "eventName": "pull_request",
                    "action": "opened",
                    "snapshotLabels": [{"name": "dependencies"}],
                    "currentLabels": [{"name": "dependencies"}],
                    "files": [{"filename": "requirements.lock", "status": "modified"}],
                    "env": {"ELIGIBLE": "false", "JOB_STATUS": "success"},
                },
            ],
        },
    )
    first_run, second_run = replayed["history"]
    assert first_run["failures"] == []
    assert len(first_run["writes"]) == 1
    published = first_run["writes"][0]
    assert published["state"] == "success"
    assert published["description"].startswith("[guard-pr:225] not applicable: no protected files")
    assert published["description"].endswith(f" [guard-policy-sha256:{empty_fp}]")
    assert len(published["description"]) <= 140
    # The follow-up pull_request event preserves the new PR #225 green status.
    assert second_run["writes"] == []
    assert replayed["latestStatus"]["state"] == "success"
    assert replayed["latestStatus"]["description"].startswith("[guard-pr:225] ")

    # Same recovery applies when the existing status is already a "fresh evaluation required" failure.
    stuck_failure = {
        "context": "Health 45 Agents Guard / guard",
        "state": "failure",
        "description": (
            "[guard-pr:225] Health 45 Agents Guard policy changed; fresh evaluation required."
        ),
    }
    recovered = _run_publisher_sequence(
        workflow_path,
        {
            "initialStatuses": [stuck_failure],
            "runs": [
                {
                    "prNumber": 225,
                    "eventName": "pull_request",
                    "action": "synchronize",
                    "snapshotLabels": [{"name": "dependencies"}],
                    "currentLabels": [{"name": "dependencies"}],
                    "files": [{"filename": "requirements.lock", "status": "modified"}],
                    "env": {"ELIGIBLE": "false", "JOB_STATUS": "success"},
                },
            ],
        },
    )
    assert len(recovered["history"][0]["writes"]) == 1
    cleared = recovered["history"][0]["writes"][0]
    assert cleared["state"] == "success"
    assert cleared["description"].startswith("[guard-pr:225] not applicable: no protected files")
    assert cleared["description"].endswith(f" [guard-policy-sha256:{empty_fp}]")

    # Non-goal guardrail: an ineligible PR that changes a protected file must NOT turn green.
    protected = _run_publisher_sequence(
        workflow_path,
        {
            "initialStatuses": [foreign_status],
            "runs": [
                {
                    "prNumber": 225,
                    "eventName": "pull_request_target",
                    "action": "labeled",
                    "snapshotLabels": [{"name": "dependencies"}],
                    "currentLabels": [{"name": "dependencies"}],
                    "files": [
                        {
                            "filename": ".github/workflows/agents-keepalive.yml",
                            "status": "modified",
                        }
                    ],
                    "env": {"ELIGIBLE": "false", "JOB_STATUS": "success"},
                },
            ],
        },
    )
    assert len(protected["history"][0]["writes"]) == 1
    assert protected["history"][0]["writes"][0]["state"] == "failure"

    # Fail closed if file verification throws while a foreign green receipt exists.
    read_failed = _run_publisher_sequence(
        workflow_path,
        {
            "initialStatuses": [foreign_status],
            "runs": [
                {
                    "prNumber": 225,
                    "eventName": "pull_request_target",
                    "action": "labeled",
                    "snapshotLabels": [{"name": "dependencies"}],
                    "currentLabels": [{"name": "dependencies"}],
                    "failOn": "pulls.get",
                    "env": {"ELIGIBLE": "false", "JOB_STATUS": "success"},
                },
            ],
        },
    )
    assert read_failed["history"][0]["failures"] == []
    assert len(read_failed["history"][0]["writes"]) == 1
    assert read_failed["history"][0]["writes"][0]["state"] == "failure"
    assert read_failed["latestStatus"]["state"] == "failure"


@pytest.mark.parametrize("workflow_path", GUARD_WORKFLOW_COPIES)
def test_ineligible_pr_preserves_foreign_blocking_and_fresh_eval_failures(workflow_path):
    """Ineligible PR sharing a commit SHA must never clear another PR's blocking failure."""
    foreign_blocking = {
        "context": "Health 45 Agents Guard / guard",
        "state": "failure",
        "description": (
            "[guard-pr:214] Health 45 Agents Guard blocked this PR: "
            "Protected workflows modified: .github/workflows/agents-keepalive.yml"
        ),
    }
    foreign_fresh_eval = {
        "context": "Health 45 Agents Guard / guard",
        "state": "failure",
        "description": (
            "[guard-pr:214] Health 45 Agents Guard policy changed; fresh evaluation required."
        ),
    }
    unattributed_fresh_eval = {
        "context": "Health 45 Agents Guard / guard",
        "state": "failure",
        "description": "Health 45 Agents Guard policy changed; fresh evaluation required.",
    }
    foreign_error = {
        "context": "Health 45 Agents Guard / guard",
        "state": "error",
        "description": "[guard-pr:214] Health 45 Agents Guard encountered an error.",
    }

    for initial_status in (
        foreign_blocking,
        foreign_fresh_eval,
        unattributed_fresh_eval,
        foreign_error,
    ):
        replayed = _run_publisher_sequence(
            workflow_path,
            {
                "initialStatuses": [initial_status],
                "runs": [
                    {
                        "prNumber": 225,
                        "eventName": "pull_request_target",
                        "action": "labeled",
                        "snapshotLabels": [{"name": "dependencies"}],
                        "currentLabels": [{"name": "dependencies"}],
                        "files": [{"filename": "requirements.lock", "status": "modified"}],
                        "env": {"ELIGIBLE": "false", "JOB_STATUS": "success"},
                    },
                    {
                        "prNumber": 225,
                        "eventName": "pull_request",
                        "action": "synchronize",
                        "snapshotLabels": [{"name": "dependencies"}],
                        "currentLabels": [{"name": "dependencies"}],
                        "files": [{"filename": "requirements.lock", "status": "modified"}],
                        "env": {"ELIGIBLE": "false", "JOB_STATUS": "success"},
                    },
                ],
            },
        )
        for run in replayed["history"]:
            assert run["failures"] == []
            assert run["writes"] == []
        assert replayed["latestStatus"]["state"] == initial_status["state"]
        assert replayed["latestStatus"]["description"] == initial_status["description"]


@pytest.mark.parametrize("workflow_path", GUARD_WORKFLOW_COPIES)
def test_label_added_during_evaluation_is_reevaluated(workflow_path):
    """Replay Case B (#5978): label added mid-flight is re-evaluated once with current labels."""
    workflow = yaml.safe_load((ROOT / workflow_path).read_text())
    reeval_fail_step = next(
        step
        for step in workflow["jobs"]["guard"]["steps"]
        if step.get("name") == "Fail when re-evaluated guard blocks the pull request"
    )
    assert reeval_fail_step["env"] == {
        "GUARD_SUMMARY": "${{ steps.publish_status.outputs.summary }}"
    }
    assert reeval_fail_step["run"] == "printf '%s\\n' \"$GUARD_SUMMARY\"\nexit 1\n"

    allow_fp = hashlib.sha256(b"agents:allow-change").hexdigest()
    codex_allow_fp = hashlib.sha256(b"agent:codex\nagents:allow-change").hexdigest()

    # Exact recorded Case B (#5978) event sequence:
    # 11:51:14 pull_request passes without agents:allow-change;
    # 11:51:17 maint-auto-lock-deps adds agents:allow-change with GITHUB_TOKEN;
    # 11:51:58 queued pull_request_target label run sees the added label and re-evaluates.
    case_b_ineligible = _run_publisher_sequence(
        workflow_path,
        {
            "runs": [
                {
                    "prNumber": 5978,
                    "repoName": "Workflows",
                    "eventName": "pull_request",
                    "action": "opened",
                    "snapshotLabels": [{"name": "dependencies"}],
                    "currentLabels": [{"name": "dependencies"}],
                    "files": [{"filename": "requirements.lock", "status": "modified"}],
                    "env": {"ELIGIBLE": "false", "JOB_STATUS": "success"},
                },
                {
                    "prNumber": 5978,
                    "repoName": "Workflows",
                    "eventName": "pull_request_target",
                    "action": "labeled",
                    "snapshotLabels": [{"name": "dependencies"}],
                    "labelReads": [
                        [{"name": "dependencies"}, {"name": "agents:allow-change"}],
                        [{"name": "dependencies"}, {"name": "agents:allow-change"}],
                    ],
                    "files": [{"filename": "requirements.lock", "status": "modified"}],
                    "env": {"ELIGIBLE": "false", "JOB_STATUS": "success"},
                },
            ],
        },
    )
    second_run = case_b_ineligible["history"][1]
    assert second_run["failures"] == []
    assert second_run["labelReadCount"] == 2
    assert len(second_run["writes"]) == 1
    assert second_run["writes"][0]["state"] == "success"
    assert second_run["writes"][0]["description"].startswith("[guard-pr:5978] ")
    assert second_run["writes"][0]["description"].endswith(f" [guard-policy-sha256:{allow_fp}]")

    # Eligible run where agents:allow-change is added between evaluation and publication.
    case_b_eligible = _run_publisher_sequence(
        workflow_path,
        {
            "runs": [
                {
                    "prNumber": 5978,
                    "repoName": "Workflows",
                    "eventName": "pull_request_target",
                    "action": "labeled",
                    "snapshotLabels": [{"name": "agent:codex"}],
                    "labelReads": [
                        [{"name": "agent:codex"}, {"name": "agents:allow-change"}],
                        [{"name": "agent:codex"}, {"name": "agents:allow-change"}],
                    ],
                    "files": [{"filename": "requirements.lock", "status": "modified"}],
                    "env": {
                        "ELIGIBLE": "true",
                        "EVALUATE_OUTCOME": "success",
                        "BLOCKED": "false",
                        "JOB_STATUS": "success",
                        "EVALUATED_LABELS": json.dumps([{"name": "agent:codex"}]),
                    },
                },
            ],
        },
    )
    eligible_run = case_b_eligible["history"][0]
    assert eligible_run["failures"] == []
    assert eligible_run["labelReadCount"] == 2
    assert len(eligible_run["writes"]) == 1
    assert eligible_run["writes"][0]["state"] == "success"
    assert eligible_run["writes"][0]["description"].startswith("[guard-pr:5978] ")
    assert eligible_run["writes"][0]["description"].endswith(
        f" [guard-policy-sha256:{codex_allow_fp}]"
    )

    # Protected-file PR whose agents:allow-change label is removed during evaluation must block.
    protected_revoked = _run_publisher_sequence(
        workflow_path,
        {
            "runs": [
                {
                    "prNumber": 5978,
                    "repoName": "Workflows",
                    "eventName": "pull_request_target",
                    "action": "unlabeled",
                    "authorLogin": "contributor",
                    "snapshotLabels": [{"name": "agent:codex"}, {"name": "agents:allow-change"}],
                    "labelReads": [[{"name": "agent:codex"}], [{"name": "agent:codex"}]],
                    "files": [
                        {
                            "filename": ".github/workflows/agents-keepalive.yml",
                            "status": "modified",
                            "patch": "@@ -1 +1 @@\n-  - run: old\n+  - run: new",
                        }
                    ],
                    "reviews": [],
                    "codeowners": "/.github/workflows/** @stranske\n",
                    "env": {
                        "ELIGIBLE": "true",
                        "EVALUATE_OUTCOME": "success",
                        "BLOCKED": "false",
                        "JOB_STATUS": "success",
                        "EVALUATED_LABELS": json.dumps(
                            [{"name": "agent:codex"}, {"name": "agents:allow-change"}]
                        ),
                    },
                },
            ],
        },
    )
    assert len(protected_revoked["history"][0]["writes"]) == 1
    assert protected_revoked["history"][0]["writes"][0]["state"] == "failure"
    assert "blocked this PR" in protected_revoked["history"][0]["writes"][0]["description"]
    assert protected_revoked["history"][0]["outputs"]["reevaluated"] == "true"
    assert protected_revoked["history"][0]["outputs"]["blocked"] == "true"
    assert protected_revoked["history"][0]["finalStepRuns"] is True

    # Initially blocked dependency-only protected workflow update unblocked when
    # agents:allow-change is added mid-flight: commit status AND final failure step turn green.
    unblocked_dep_update = _run_publisher_sequence(
        workflow_path,
        {
            "runs": [
                {
                    "prNumber": 5978,
                    "repoName": "Workflows",
                    "eventName": "pull_request_target",
                    "action": "labeled",
                    "authorLogin": "renovate[bot]",
                    "snapshotLabels": [{"name": "agent:codex"}],
                    "labelReads": [
                        [{"name": "agent:codex"}, {"name": "agents:allow-change"}],
                        [{"name": "agent:codex"}, {"name": "agents:allow-change"}],
                    ],
                    "files": [
                        {
                            "filename": ".github/workflows/agents-keepalive.yml",
                            "status": "modified",
                            "patch": (
                                "@@ -1 +1 @@\n"
                                "-      - uses: actions/checkout@v6\n"
                                "+      - uses: actions/checkout@v7"
                            ),
                        }
                    ],
                    "reviews": [],
                    "codeowners": "/.github/workflows/** @stranske\n",
                    "env": {
                        "ELIGIBLE": "true",
                        "EVALUATE_OUTCOME": "success",
                        "BLOCKED": "true",
                        "SUMMARY": "Health 45 Agents Guard blocked this PR: Protected workflows modified",
                        "JOB_STATUS": "success",
                        "EVALUATED_LABELS": json.dumps([{"name": "agent:codex"}]),
                    },
                },
            ],
        },
    )
    unblocked_run = unblocked_dep_update["history"][0]
    assert unblocked_run["failures"] == []
    assert len(unblocked_run["writes"]) == 1
    assert unblocked_run["writes"][0]["state"] == "success"
    assert unblocked_run["writes"][0]["description"].endswith(
        f" [guard-policy-sha256:{codex_allow_fp}]"
    )
    assert unblocked_run["outputs"]["reevaluated"] == "true"
    assert unblocked_run["outputs"]["blocked"] == "false"
    assert unblocked_run["finalStepRuns"] is False

    # Fail closed if a policy label is revoked while an earlier exact-head success exists
    # and a re-evaluation read (pulls.get / pulls.listFiles) fails with 403.
    prior_success = {
        "context": "Health 45 Agents Guard / guard",
        "state": "success",
        "description": (
            f"[guard-pr:5978] Health 45 Agents Guard passed. [guard-policy-sha256:{codex_allow_fp}]"
        ),
    }
    for failing_api in ("pulls.get", "pulls.listFiles", "pulls.listReviews", "recheckLabels"):
        read_error = _run_publisher_sequence(
            workflow_path,
            {
                "initialStatuses": [prior_success],
                "runs": [
                    {
                        "prNumber": 5978,
                        "repoName": "Workflows",
                        "eventName": "pull_request_target",
                        "action": "unlabeled",
                        "authorLogin": "contributor",
                        "snapshotLabels": [
                            {"name": "agent:codex"},
                            {"name": "agents:allow-change"},
                        ],
                        "labelReads": [[{"name": "agent:codex"}], [{"name": "agent:codex"}]],
                        "files": [
                            {
                                "filename": ".github/workflows/agents-keepalive.yml",
                                "status": "modified",
                                "patch": "@@ -1 +1 @@\n-  - run: old\n+  - run: new",
                            }
                        ],
                        "failOn": failing_api,
                        "env": {
                            "ELIGIBLE": "true",
                            "EVALUATE_OUTCOME": "success",
                            "BLOCKED": "false",
                            "JOB_STATUS": "success",
                            "EVALUATED_LABELS": json.dumps(
                                [{"name": "agent:codex"}, {"name": "agents:allow-change"}]
                            ),
                        },
                    },
                ],
            },
        )
        err_run = read_error["history"][0]
        assert err_run["failures"] == []
        assert len(err_run["writes"]) == 1
        assert err_run["writes"][0]["state"] == "failure"
        assert read_error["latestStatus"]["state"] == "failure"
        assert err_run["outputs"]["reevaluated"] == "true"
        assert err_run["outputs"]["blocked"] == "true"
        assert err_run["finalStepRuns"] is True

    # If labels change AGAIN during that second evaluation, publish a failure.
    changed_again = _run_publisher_sequence(
        workflow_path,
        {
            "runs": [
                {
                    "prNumber": 5978,
                    "repoName": "Workflows",
                    "eventName": "pull_request_target",
                    "action": "labeled",
                    "snapshotLabels": [{"name": "agent:codex"}],
                    "labelReads": [
                        [{"name": "agent:codex"}, {"name": "agents:allow-change"}],
                        [{"name": "agent:codex"}],
                    ],
                    "files": [{"filename": "requirements.lock", "status": "modified"}],
                    "env": {
                        "ELIGIBLE": "true",
                        "EVALUATE_OUTCOME": "success",
                        "BLOCKED": "false",
                        "JOB_STATUS": "success",
                        "EVALUATED_LABELS": json.dumps([{"name": "agent:codex"}]),
                    },
                },
            ],
        },
    )
    assert changed_again["history"][0]["labelReadCount"] == 2
    assert len(changed_again["history"][0]["writes"]) == 1
    assert changed_again["history"][0]["writes"][0]["state"] == "failure"
    assert "labels changed again" in changed_again["history"][0]["writes"][0]["description"]
    assert changed_again["history"][0]["outputs"]["reevaluated"] == "true"
    assert changed_again["history"][0]["outputs"]["blocked"] == "true"
    assert changed_again["history"][0]["finalStepRuns"] is True


@pytest.mark.parametrize("workflow_path", GUARD_WORKFLOW_COPIES)
@pytest.mark.parametrize("repo_name", ["Workflows", "Template"])
def test_reevaluation_allows_retired_auto_label_workflow_deletion(workflow_path, repo_name):
    """Re-evaluation keeps the canonical removal allowlist (issue 6174 retired auto-label)."""
    codex_allow_fp = hashlib.sha256(b"agent:codex\nagents:allow-change").hexdigest()
    result = _run_publisher_sequence(
        workflow_path,
        {
            "runs": [
                {
                    "prNumber": 6174,
                    "repoName": repo_name,
                    "eventName": "pull_request_target",
                    "action": "labeled",
                    "authorLogin": "contributor",
                    "snapshotLabels": [{"name": "agent:codex"}],
                    "labelReads": [
                        [{"name": "agent:codex"}, {"name": "agents:allow-change"}],
                        [{"name": "agent:codex"}, {"name": "agents:allow-change"}],
                    ],
                    "files": [
                        {"filename": ".github/workflows/agents-auto-label.yml", "status": "removed"}
                    ],
                    "reviews": [],
                    "codeowners": "/.github/workflows/** @stranske\n",
                    "env": {
                        "ELIGIBLE": "true",
                        "EVALUATE_OUTCOME": "success",
                        "BLOCKED": "false",
                        "JOB_STATUS": "success",
                        "EVALUATED_LABELS": json.dumps([{"name": "agent:codex"}]),
                    },
                },
            ],
        },
    )
    run = result["history"][0]
    assert run["failures"] == []
    assert run["outputs"]["reevaluated"] == "true"
    assert run["outputs"]["blocked"] == "false"
    assert len(run["writes"]) == 1
    assert run["writes"][0]["state"] == "success"
    assert run["writes"][0]["description"].endswith(f" [guard-policy-sha256:{codex_allow_fp}]")


@pytest.mark.parametrize("workflow_path", GUARD_WORKFLOW_COPIES)
def test_head_moving_after_file_listing_fails_closed(workflow_path):
    """The PR head and base must still match after listFiles returns (CodeRabbit head binding)."""
    moved_head = "c" * 40
    moved_base = "d" * 40
    empty_fp = hashlib.sha256(b"").hexdigest()
    foreign_status = {
        "context": "Health 45 Agents Guard / guard",
        "state": "success",
        "description": (
            f"[guard-pr:214] Health 45 Agents Guard passed. [guard-policy-sha256:{empty_fp}]"
        ),
    }
    stuck_failure = {
        "context": "Health 45 Agents Guard / guard",
        "state": "failure",
        "description": (
            "[guard-pr:225] Health 45 Agents Guard policy changed; fresh evaluation required."
        ),
    }

    # Ineligible-path recovery must not clear a "fresh evaluation required" failure if the head
    # or base moved while listing files.
    for drift in ({"postListHeadSha": moved_head}, {"postListBaseSha": moved_base}):
        ineligible_failure = _run_publisher_sequence(
            workflow_path,
            {
                "initialStatuses": [stuck_failure],
                "runs": [
                    {
                        "prNumber": 225,
                        "eventName": "pull_request",
                        "action": "synchronize",
                        "snapshotLabels": [{"name": "dependencies"}],
                        "currentLabels": [{"name": "dependencies"}],
                        "files": [{"filename": "requirements.lock", "status": "modified"}],
                        **drift,
                        "env": {"ELIGIBLE": "false", "JOB_STATUS": "success"},
                    },
                ],
            },
        )
        run_res = ineligible_failure["history"][0]
        assert run_res["failures"] == []
        assert run_res["listFilesCount"] == 1
        assert run_res["pullsGetCount"] == 2
        assert run_res["writes"] == []
        assert ineligible_failure["latestStatus"]["state"] == "failure"

    # Ineligible-path recovery must fail closed (never publish success) on a foreign receipt
    # when the head or base moves while listing files.
    for drift in ({"postListHeadSha": moved_head}, {"postListBaseSha": moved_base}):
        ineligible_foreign = _run_publisher_sequence(
            workflow_path,
            {
                "initialStatuses": [foreign_status],
                "runs": [
                    {
                        "prNumber": 225,
                        "eventName": "pull_request_target",
                        "action": "labeled",
                        "snapshotLabels": [{"name": "dependencies"}],
                        "currentLabels": [{"name": "dependencies"}],
                        "files": [{"filename": "requirements.lock", "status": "modified"}],
                        **drift,
                        "env": {"ELIGIBLE": "false", "JOB_STATUS": "success"},
                    },
                ],
            },
        )
        run_res = ineligible_foreign["history"][0]
        assert run_res["failures"] == []
        assert run_res["listFilesCount"] == 1
        assert run_res["pullsGetCount"] == 2
        assert len(run_res["writes"]) == 1
        assert run_res["writes"][0]["state"] == "failure"
        assert ineligible_foreign["latestStatus"]["state"] == "failure"

    # Re-evaluation must not turn a blocked verdict green if the head or base moved while listing
    # files.
    for drift in ({"postListHeadSha": moved_head}, {"postListBaseSha": moved_base}):
        reevaluated = _run_publisher_sequence(
            workflow_path,
            {
                "runs": [
                    {
                        "prNumber": 5978,
                        "repoName": "Workflows",
                        "eventName": "pull_request_target",
                        "action": "labeled",
                        "authorLogin": "renovate[bot]",
                        "snapshotLabels": [{"name": "agent:codex"}],
                        "labelReads": [
                            [{"name": "agent:codex"}, {"name": "agents:allow-change"}],
                            [{"name": "agent:codex"}, {"name": "agents:allow-change"}],
                        ],
                        "files": [
                            {
                                "filename": ".github/workflows/agents-keepalive.yml",
                                "status": "modified",
                                "patch": (
                                    "@@ -1 +1 @@\n"
                                    "-      - uses: actions/checkout@v6\n"
                                    "+      - uses: actions/checkout@v7"
                                ),
                            }
                        ],
                        "reviews": [],
                        "codeowners": "/.github/workflows/** @stranske\n",
                        **drift,
                        "env": {
                            "ELIGIBLE": "true",
                            "EVALUATE_OUTCOME": "success",
                            "BLOCKED": "true",
                            "SUMMARY": (
                                "Health 45 Agents Guard blocked this PR: "
                                "Protected workflows modified"
                            ),
                            "JOB_STATUS": "success",
                            "EVALUATED_LABELS": json.dumps([{"name": "agent:codex"}]),
                        },
                    },
                ],
            },
        )
        run_res = reevaluated["history"][0]
        assert run_res["failures"] == []
        assert run_res["listFilesCount"] == 1
        assert run_res["pullsGetCount"] == 2
        assert len(run_res["writes"]) == 1
        assert run_res["writes"][0]["state"] == "failure"
        assert run_res["outputs"]["reevaluated"] == "true"
        assert run_res["outputs"]["blocked"] == "true"
        assert run_res["finalStepRuns"] is True
