"""Prevent label churn from restarting Gate while commits still supersede runs.

Root and consumer-template Gate workflows must omit pull_request label activity
types (`labeled` / `unlabeled`). Agent routing labels must not start or cancel
Gate; new commits (`synchronize`) still supersede in-flight runs.
"""

import re
from pathlib import Path

import pytest
import yaml
from scripts.consumer_sync.check_consumer_sync_drift import (
    gate_trigger_lines,
    git_blob_hash,
    manifest_skip_reason,
    repo_overwrites_create_only,
)
from scripts.list_registered_consumer_repos import extract_repos
from scripts.sync_manifest_compiler import compile_manifest

ROOT = Path(__file__).resolve().parents[2]
GATE_FILES = (
    ".github/workflows/pr-00-gate.yml",
    "templates/consumer-repo/.github/workflows/pr-00-gate.yml",
)
# Exact allowlist: label activity types are intentionally excluded (#3977 / #3983).
ALLOWED_PULL_REQUEST_TYPES = (
    "opened",
    "synchronize",
    "reopened",
    "ready_for_review",
)
FORBIDDEN_LABEL_TYPES = ("labeled", "unlabeled")


def test_gate_trigger_campaign_preserves_consumer_sync_policy() -> None:
    """Trigger alignment must not grant authority to replace consumer Gate policy."""
    compiled = compile_manifest(ROOT / ".github/sync-manifest.yml", repo_root=ROOT)
    gate = next(entry for entry in compiled.section("workflows") if entry.target == GATE_FILES[0])

    assert Path(gate.resolved_source).resolve() == ROOT / GATE_FILES[1]
    assert gate.sync_mode == "create_only"
    assert gate.overwrite_repos == ("stranske/Template",)
    assert [skip.repo for skip in gate.skip_repos] == ["stranske/Manager-Database"]
    assert gate.skip_repos[0].reason
    assert repo_overwrites_create_only(gate, "stranske/Template")
    assert not manifest_skip_reason(gate, "stranske/Template")
    assert manifest_skip_reason(gate, "stranske/Manager-Database") == gate.skip_repos[0].reason
    assert not repo_overwrites_create_only(gate, "stranske/Manager-Database")
    assert not manifest_skip_reason(gate, "stranske/Doc-Lineage")
    assert not repo_overwrites_create_only(gate, "stranske/Doc-Lineage")


@pytest.mark.parametrize(
    "affected_repo", ["stranske/Template", "stranske/Manager-Database", "stranske/Manager-Mosaic"]
)
@pytest.mark.parametrize("read_result", ["matching", "extra", "missing", "unavailable"])
def test_registered_gate_readback_keeps_sync_exceptions_visible(
    affected_repo: str, read_result: str
) -> None:
    """Real registry/manifest policy must not hide a consumer from trigger readback."""
    repos = extract_repos(ROOT / ".github/workflows/maint-68-sync-consumer-repos.yml")
    compiled = compile_manifest(ROOT / ".github/sync-manifest.yml", repo_root=ROOT)
    gate = next(entry for entry in compiled.section("workflows") if entry.target == GATE_FILES[0])
    template = Path(gate.resolved_source).read_text(encoding="utf-8")
    assert affected_repo in repos
    # Distinct consumer headers force blob reads instead of the equal-SHA shortcut.
    contents = {repo: f"# Consumer: {repo}\n{template}" for repo in repos}
    if read_result == "extra":
        contents[affected_repo] = contents[affected_repo].replace(
            "ready_for_review]", "ready_for_review, labeled]", 1
        )
    elif read_result == "missing":
        contents[affected_repo] = contents[affected_repo].replace("synchronize, ", "", 1)
    trees = {
        repo: {gate.target: {"type": "blob", "sha": git_blob_hash(content.encode("utf-8"))}}
        for repo, content in contents.items()
    }
    reads = []

    def read_blob(repo: str, sha: str) -> str | None:
        reads.append(repo)
        assert sha == trees[repo][gate.target]["sha"]
        if repo == affected_repo and read_result == "unavailable":
            return None
        return contents[repo]

    lines = gate_trigger_lines(repos, gate, trees, read_blob)

    assert reads == repos, "Every registered consumer, including custom Gates, must be read"
    assert ("gate triggers: all match" in lines) == (read_result == "matching")
    label = f"gate triggers: {affected_repo}"
    if manifest_skip_reason(gate, affected_repo):
        label += " (custom gate, never overwritten)"
    if read_result == "extra":
        assert f"{label} extra=['labeled']" in lines
    elif read_result == "missing":
        assert f"{label} extra=[] missing=['synchronize']" in lines
    elif read_result == "unavailable":
        assert f"gate triggers: {affected_repo} unknown (Gate unreadable)" in lines


@pytest.mark.parametrize("workflow_path", GATE_FILES)
def test_gate_trigger_contract(workflow_path: str) -> None:
    workflow = yaml.safe_load((ROOT / workflow_path).read_text(encoding="utf-8"))
    # PyYAML's YAML 1.1 resolver reads the Actions key `on` as boolean True.
    triggers = workflow.get("on", workflow.get(True))
    types = triggers["pull_request"]["types"]

    for label_type in FORBIDDEN_LABEL_TYPES:
        assert label_type not in types, f"{workflow_path}: labels must not restart Gate"
    assert "opened" in types, f"{workflow_path}: new PRs must start Gate"
    assert "synchronize" in types, f"{workflow_path}: new commits must start Gate"
    assert "reopened" in types, f"{workflow_path}: reopened PRs must start Gate"
    assert "ready_for_review" in types, f"{workflow_path}: PRs ready for review must start Gate"
    # Catch extras (e.g. edited) after required-type checks so regressions keep
    # their specific diagnostics.
    assert list(types) == list(
        ALLOWED_PULL_REQUEST_TYPES
    ), f"{workflow_path}: unexpected pull_request types {types!r}"
    assert workflow["concurrency"]["cancel-in-progress"] == (
        "${{ github.event_name != 'workflow_dispatch' }}"
    ), f"{workflow_path}: new commits must still supersede in-flight runs"


@pytest.mark.parametrize("workflow_path", GATE_FILES)
@pytest.mark.parametrize(
    ("activity", "diagnostic"),
    (
        ("labeled", "labels must not restart Gate"),
        ("unlabeled", "labels must not restart Gate"),
        ("opened", "new PRs must start Gate"),
        ("synchronize", "new commits must start Gate"),
        ("reopened", "reopened PRs must start Gate"),
        ("ready_for_review", "PRs ready for review must start Gate"),
    ),
)
def test_gate_trigger_contract_rejects_regressions(
    workflow_path: str, activity: str, diagnostic: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prove the contract detects broken triggers without editing workflow files."""
    target = ROOT / workflow_path
    read_text = Path.read_text
    workflow = yaml.safe_load(target.read_text(encoding="utf-8"))
    triggers = workflow.get("on", workflow.get(True))
    types = triggers["pull_request"]["types"]
    if activity in FORBIDDEN_LABEL_TYPES:
        types.append(activity)
    else:
        types.remove(activity)
    broken_workflow = yaml.safe_dump(workflow)

    def read_workflow(path: Path, *args, **kwargs) -> str:
        if path == target:
            return broken_workflow
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_workflow)
    with pytest.raises(AssertionError, match=re.escape(f"{workflow_path}: {diagnostic}")):
        test_gate_trigger_contract(workflow_path)


def test_gate_triggers_match_template() -> None:
    workflows = [yaml.safe_load((ROOT / path).read_text(encoding="utf-8")) for path in GATE_FILES]
    triggers = [workflow.get("on", workflow.get(True)) for workflow in workflows]
    assert triggers[0] == triggers[1], f"Gate triggers must agree across {GATE_FILES}"


@pytest.mark.parametrize("workflow_path", GATE_FILES)
def test_dispatch_retains_pr_context_and_queues(workflow_path: str) -> None:
    workflow = yaml.safe_load((ROOT / workflow_path).read_text(encoding="utf-8"))
    triggers = workflow.get("on", workflow.get(True))
    assert triggers["workflow_dispatch"]["inputs"]["pr_number"]["type"] == "string"
    assert "inputs.pr_number" in workflow["concurrency"]["group"]
    assert workflow["concurrency"]["cancel-in-progress"] == (
        "${{ github.event_name != 'workflow_dispatch' }}"
    )
    for name in ("issue-consistency", "test-quality"):
        assert "fromJSON(needs.resolve-pr.outputs.pull_request).number" in (
            workflow["jobs"][name]["if"]
        ), f"{workflow_path}: {name} must run for PR dispatches too"
    for name, job in workflow["jobs"].items():
        if name == "resolve-pr":
            continue
        assert "resolve-pr" in job["needs"], f"{workflow_path}: {name} needs resolved PR"
        if "steps" in job:
            assert job["env"]["GATE_PR_JSON"] == "${{ needs.resolve-pr.outputs.pull_request }}"
            assert job["steps"][0]["name"] == "Restore resolved PR event for Gate helpers"


def _resolve_pr_step(workflow: dict, step_id: str) -> dict:
    return next(
        step for step in workflow["jobs"]["resolve-pr"]["steps"] if step.get("id") == step_id
    )


@pytest.mark.parametrize("workflow_path", GATE_FILES)
def test_resolve_pr_mints_scoped_app_token_with_fallback_and_retries(workflow_path: str) -> None:
    workflow = yaml.safe_load((ROOT / workflow_path).read_text(encoding="utf-8"))
    steps = workflow["jobs"]["resolve-pr"]["steps"]
    step_ids = [step.get("id") for step in steps]
    assert "app_token" in step_ids, f"{workflow_path}: resolve-pr must mint a scoped App token"
    assert "resolve" in step_ids, f"{workflow_path}: resolve-pr must keep step id 'resolve'"
    assert step_ids.index("app_token") < step_ids.index("resolve")

    app_token = _resolve_pr_step(workflow, "app_token")
    assert app_token["uses"].split("@", 1)[0] == "actions/create-github-app-token"
    assert app_token.get("continue-on-error") is True
    app_with = app_token["with"]
    assert app_with["client-id"] == "${{ secrets.WORKFLOWS_APP_ID || '0' }}"
    assert app_with["private-key"] == "${{ secrets.WORKFLOWS_APP_PRIVATE_KEY || 'dummy' }}"
    assert app_with["owner"] == "${{ github.repository_owner }}"
    assert app_with["repositories"] == "${{ github.event.repository.name }}"
    permissions = {k: v for k, v in app_with.items() if k.startswith("permission-")}
    assert permissions == {"permission-pull-requests": "read"}

    resolve = _resolve_pr_step(workflow, "resolve")
    assert resolve["with"]["github-token"] == "${{ steps.app_token.outputs.token || github.token }}"
    assert resolve["with"]["retries"] == 3


@pytest.mark.parametrize("workflow_path", GATE_FILES)
def test_dispatch_resolves_current_head_and_rejects_races(workflow_path: str) -> None:
    """Execute the actual workflow resolver against API fixtures, not a copy."""
    import json
    import subprocess

    workflow = yaml.safe_load((ROOT / workflow_path).read_text(encoding="utf-8"))
    script = _resolve_pr_step(workflow, "resolve")["with"]["script"]
    harness = r"""
const assert = require('node:assert/strict');
const execute = new (Object.getPrototypeOf(async function(){}).constructor)(
  'github', 'context', 'core', SCRIPT);
(async () => {
  process.env.PR_NUMBER = '42';
  process.env.GITHUB_REPOSITORY = 'owner/repo';
  const pr = {number: 42, state: 'open', body: 'sealed body',
    head: {sha: 'current-head', repo: {full_name: 'owner/repo'}}};
  const context = {eventName: 'workflow_dispatch', sha: 'current-head',
    payload: {}, repo: {owner: 'owner', repo: 'repo'}};
  const github = {rest: {pulls: {get: async args => {
    assert.equal(args.pull_number, 42); return {data: pr};
  }}}};
  let output;
  const core = {setOutput: (name, value) => {output = JSON.parse(value);}};
  await execute(github, context, core);
  assert.deepEqual(output, pr);
  for (const change of [
    p => {p.head.sha = 'new-head';},
    p => {p.head.repo.full_name = 'fork/repo';},
    p => {p.state = 'closed';},
  ]) {
    const original = structuredClone(pr); change(pr);
    await assert.rejects(execute(github, context, core), /current open same-repository/);
    Object.assign(pr, original);
  }
  process.env.PR_NUMBER = 'oops';
  await assert.rejects(execute(github, context, core), /positive integer/);
  context.eventName = 'pull_request'; context.payload.pull_request = pr;
  await execute(github, context, core);
  assert.deepEqual(output, pr);
  context.eventName = 'workflow_dispatch'; context.payload = {};
  process.env.PR_NUMBER = '';
  await execute(github, context, core);
  assert.equal(output, null);
})().catch(error => {console.error(error); process.exitCode = 1;});
"""
    result = subprocess.run(
        ["node", "-e", "const SCRIPT = " + json.dumps(script) + ";\n" + harness],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("workflow_path", GATE_FILES)
def test_dispatch_restores_event_for_seal_and_summary(workflow_path: str, tmp_path: Path) -> None:
    import json
    import subprocess

    workflow = yaml.safe_load((ROOT / workflow_path).read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    script = jobs["generated-delivery-seal"]["steps"][0]["with"]["script"]
    assert script == jobs["summary"]["steps"][0]["with"]["script"]
    event_path = tmp_path / "event.json"
    event_path.write_text(json.dumps({"inputs": {"pr_number": "42"}}))
    pr = {"number": 42, "body": "fresh sealed body", "head": {"sha": "current-head"}}
    harness = (
        "process.env.GITHUB_EVENT_PATH = " + json.dumps(str(event_path)) + ";\n"
        "process.env.GATE_PR_JSON = " + json.dumps(json.dumps(pr)) + ";\n" + script
    )
    subprocess.run(["node", "-e", harness], check=True, capture_output=True, text=True)
    event = json.loads(event_path.read_text())
    assert event["pull_request"] == pr
    assert event["number"] == 42
    assert event["inputs"] == {"pr_number": "42"}


@pytest.mark.parametrize("workflow_path", GATE_FILES)
def test_base_metadata_is_shell_data(workflow_path: str, tmp_path: Path) -> None:
    """Execute base-ref commands with shell metacharacters in API metadata."""
    import json
    import os
    import subprocess

    workflow = yaml.safe_load((ROOT / workflow_path).read_text(encoding="utf-8"))
    marker = tmp_path / "injected"
    hostile = f"topic/$(touch${{IFS}}{marker})"
    seen = set()
    for job in workflow["jobs"].values():
        for step in job.get("steps", []):
            if step.get("name") not in {
                "Fetch base ref",
                "Check test quality and secret diff",
                "Check deliberate-break acceptance criterion",
            }:
                continue
            seen.add(step["name"])
            script = step["run"]
            assert "${{" not in script, f"{workflow_path}: metadata must not become shell source"
            assert step["env"]["GATE_BASE_REF"] == (
                "${{ fromJSON(needs.resolve-pr.outputs.pull_request).base.ref }}"
            )
            # Replace network/checker commands with argument recorders, retaining
            # the actual workflow shell code and quoting under test.
            # The deliberate-break checker consumes piped PR-body input. The
            # recorder must do the same so pipefail cannot report a fake SIGPIPE.
            command_recorders = (
                'git() { printf "%s\\n" "$@"; };\n'
                "python() {\n"
                '  if [[ "${1:-}" == - ]]; then cat >/dev/null; return 0; fi;\n'
                '  if [[ "${1:-}" == scripts/check_deliberate_break.py ]]; then cat >/dev/null; fi;\n'
                '  printf "%s\\n" "$@";\n'
                "};\n"
            )
            replay_env = {
                **os.environ,
                "GATE_BASE_REF": hostile,
                "GATE_BASE_REPO": hostile,
            }
            if step["name"] == "Check deliberate-break acceptance criterion":
                replay_env.update(
                    {
                        "GATE_PR_JSON": json.dumps(
                            {"body": "", "number": 1, "head": {"sha": "a" * 40}}
                        ),
                        "GATE_PR_NUMBER": "1",
                        "GATE_HEAD_SHA": "a" * 40,
                    }
                )
            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    command_recorders + script,
                ],
                env=replay_env,
                capture_output=True,
                text=True,
                check=True,
            )
            assert hostile in result.stdout
            assert not marker.exists(), f"{workflow_path}: API metadata executed as shell code"
    assert "Fetch base ref" in seen
    assert "Check deliberate-break acceptance criterion" in seen


@pytest.mark.parametrize("workflow_path", GATE_FILES)
def test_pr_rerun_refreshes_same_head_metadata(workflow_path: str) -> None:
    """Execute the authored resolver: reruns retain the old event body."""
    import json
    import subprocess

    workflow = yaml.safe_load((ROOT / workflow_path).read_text())
    script = _resolve_pr_step(workflow, "resolve")["with"]["script"]
    harness = r"""
const assert = require('node:assert/strict');
const execute = new (Object.getPrototypeOf(async function(){}).constructor)(
  'github', 'context', 'core', SCRIPT);
(async () => {
  process.env.PR_NUMBER = '';
  process.env.GITHUB_REPOSITORY = 'owner/repo';
  const original = {number:42,state:'open',title:'old title',body:'staging',
    base:{ref:'main'},head:{ref:'sync/workflows-candidate',sha:'same-head',repo:{full_name:'owner/repo'}}};
  const fresh = structuredClone(original); fresh.body='sealed'; fresh.title='current title';
  const context = {eventName:'pull_request',sha:'synthetic-merge',
    repo:{owner:'owner',repo:'repo'},payload:{pull_request:original}};
  let reads=0; let output;
  const github={rest:{pulls:{get:async args=>{
    reads++; assert.deepEqual(args,{owner:'owner',repo:'repo',pull_number:42});
    return {data:structuredClone(fresh)};
  }}}};
  const core={setOutput:(_name,value)=>{output=JSON.parse(value);}};
  await execute(github,context,core);
  assert.equal(reads,1); assert.equal(output.body,'sealed');
  assert.equal(output.title,'current title');
  assert.equal(original.body,'staging');
  for (const mutate of [
    p=>{p.number=43;},p=>{p.head.ref='changed-branch';},p=>{p.base.ref='changed-base';},
    p=>{p.head.sha='changed-head';},
    p=>{p.head.repo.full_name='foreign/repo';},
    p=>{p.state='closed';},
  ]) {
    const saved=structuredClone(fresh); mutate(fresh); output=undefined;
    await assert.rejects(execute(github,context,core));
    assert.equal(output,undefined); Object.assign(fresh,saved);
  }
  // Ordinary fork PRs retain their read-only identity; dispatch is stricter.
  original.head.repo.full_name='fork/repo'; fresh.head.repo.full_name='fork/repo';
  await execute(github,context,core); assert.equal(output.body,'sealed');
  github.rest.pulls.get=async()=>{throw Error('metadata unavailable');};
  output=undefined; await assert.rejects(execute(github,context,core),/metadata unavailable/);
  assert.equal(output,undefined);
})().catch(error=>{console.error(error);process.exitCode=1;});
"""
    result = subprocess.run(
        ["node", "-e", "const SCRIPT = " + json.dumps(script) + ";\n" + harness],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("workflow_path", GATE_FILES)
def test_resolved_snapshot_drives_both_delivery_guards(workflow_path: str, tmp_path: Path) -> None:
    """Authored resolver/restore plus actual classifier/seal validate one snapshot."""
    import json
    import subprocess

    workflow = yaml.safe_load((ROOT / workflow_path).read_text())
    jobs = workflow["jobs"]
    scripts = {
        "resolve": _resolve_pr_step(workflow, "resolve")["with"]["script"],
        "restore": [
            jobs[name]["steps"][0]["with"]["script"]
            for name in ("detect", "generated-delivery-seal")
        ],
    }
    seal_action = jobs["generated-delivery-seal"]["steps"][1]
    assert seal_action["with"]["pull-request-json"] == (
        "${{ needs.resolve-pr.outputs.pull_request }}"
    )
    for name in ("detect", "generated-delivery-seal"):
        assert "needs.resolve-pr.outputs.pull_request" in jobs[name]["steps"][0]["if"]
        assert "workflow_dispatch" not in jobs[name]["steps"][0]["if"]
    harness = r"""
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const classifier=require(path.join(ROOT,'.github/actions/path-classifier/classify.js'));
const seal=require(path.join(ROOT,'.github/actions/generated-delivery-seal/check.js'));
const contract=require(path.join(ROOT,'.github/scripts/sync_pr_lease_contract.js'));
const execute=new(Object.getPrototypeOf(async function(){}).constructor)(
 'github','context','core',SCRIPTS.resolve);
(async()=>{
 const now='2026-10-25T14:40:00Z',repo='owner/repo',sha='a'.repeat(40);
 const record={durable_issue_url:'https://github.com/owner/Workflows/issues/1',
  plan_id:'sha256:'+'b'.repeat(64),generation:'bbbbbbbbbbbb',repository:repo,
  desired_tree_hash:'c'.repeat(40),source_commit:'d'.repeat(40),
  head_observed_sha:sha,head_observed_at:'2026-10-25T14:30:00Z',
  lease_expires_at:'2026-10-28T14:30:00Z',delivery_state:'staging'};
 const pr={number:42,state:'open',head:{ref:'sync/workflows-candidate',sha,
  repo:{full_name:repo}},base:{repo:{full_name:repo}},body:contract.formatDeliveryRecord(record)};
 const original=structuredClone(pr),fresh=structuredClone(pr);
 fresh.body=contract.formatDeliveryRecord({...record,delivery_state:'sealed',
  review_started_at:'2026-10-25T14:31:00Z',sealed_at:'2026-10-25T14:31:00Z',sealed_head_sha:sha});
 const ctx={event_name:'pull_request',repository:repo,event:{pull_request:original}};
 assert.equal(seal.evaluateDeliverySeal(ctx.event,repo,now).valid,false);
 assert.equal(classifier.stableDeliverySealStatus(ctx,{contract,now}).valid,false);
 process.env.GITHUB_REPOSITORY=repo;process.env.PR_NUMBER='';
 const github={rest:{pulls:{get:async()=>({data:fresh})}}};
 let output;const core={setOutput:(_n,v)=>{output=v;}};
 await execute(github,{eventName:'pull_request',payload:ctx.event,
  repo:{owner:'owner',repo:'repo'},sha:'merge-sha'},core);
 process.env.GATE_PR_JSON=output;process.env.GITHUB_CONTEXT_JSON=JSON.stringify(ctx);
 for (let i=0;i<SCRIPTS.restore.length;i++) {
  process.env.GITHUB_EVENT_PATH=path.join(TEMP,'event-'+i+'.json');
  fs.writeFileSync(process.env.GITHUB_EVENT_PATH,JSON.stringify(ctx.event));
  new Function('require',SCRIPTS.restore[i])(require);
  const restored=JSON.parse(fs.readFileSync(process.env.GITHUB_EVENT_PATH,'utf8'));
  const parsed=classifier.parseGithubContext();
  assert.deepEqual(restored.pull_request,parsed.event.pull_request);
  // GitHub rewrites event.json before the NEXT action. The seal must read
  // its explicit input, not rely on the previous restoration surviving.
  fs.writeFileSync(process.env.GITHUB_EVENT_PATH,JSON.stringify(ctx.event));
  const reset=JSON.parse(fs.readFileSync(process.env.GITHUB_EVENT_PATH,'utf8'));
  assert.equal(seal.evaluateDeliverySeal(reset,repo,now).valid,false);
  const delivered=seal.resolvedSealEvent(reset,process.env.GATE_PR_JSON,
    {repository:repo,eventName:'pull_request',sha:'synthetic-merge'});
  assert.equal(seal.evaluateDeliverySeal(delivered,repo,now).valid,true);
  assert.equal(classifier.stableDeliverySealStatus(parsed,{contract,now}).valid,true);
 }
 for (const mutate of [
  p=>{p.number=43;},p=>{p.head.sha='changed';},
  p=>{p.head.repo.full_name='foreign/repo';},p=>{p.state='closed';},
 ]) {
  const wrong=structuredClone(fresh);mutate(wrong);process.env.GATE_PR_JSON=JSON.stringify(wrong);
  assert.throws(()=>classifier.parseGithubContext());
 }
 process.env.GATE_PR_JSON='{broken';assert.throws(()=>classifier.parseGithubContext());
 // No resolved snapshot retains normal pre-seal refusal; it does not waive it.
 delete process.env.GATE_PR_JSON;
 assert.equal(classifier.stableDeliverySealStatus(classifier.parseGithubContext(),{contract,now}).valid,false);
})().catch(e=>{console.error(e);process.exitCode=1;});
"""
    prefix = (
        "const ROOT="
        + json.dumps(str(ROOT))
        + ";const TEMP="
        + json.dumps(str(tmp_path))
        + ";const SCRIPTS="
        + json.dumps(scripts)
        + ";\n"
    )
    result = subprocess.run(["node", "-e", prefix + harness], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("workflow_path", GATE_FILES)
def test_summary_fails_closed_when_resolver_fails(workflow_path: str) -> None:
    workflow = yaml.safe_load((ROOT / workflow_path).read_text())
    summary = workflow["jobs"]["summary"]
    assert summary["if"] == "${{ always() }}"
    rejection = next(s for s in summary["steps"] if s["name"] == "Reject unresolved PR metadata")
    assert "needs.resolve-pr.result != 'success'" in rejection["if"]
    assert "exit 1" in rejection["run"]
    assert "'failure'" in summary["outputs"]["state"]
    for step in summary["steps"]:
        condition = step.get("if", "")
        if step["name"] != "Report Gate commit status" and (
            "always()" in condition or step["name"] == "Restore resolved PR event for Gate helpers"
        ):
            assert "needs.resolve-pr.result == 'success'" in condition
        for expression in [str(step.get("env", {})), str(step.get("with", {})), condition]:
            assert "fromJSON(needs.resolve-pr.outputs.pull_request)" not in expression


@pytest.mark.parametrize("workflow_path", GATE_FILES)
@pytest.mark.parametrize("resolver_result", ["failure", "cancelled", "skipped", ""])
def test_unresolved_metadata_publishes_only_failure_without_helpers(workflow_path, resolver_result):
    import json
    import subprocess

    workflow = yaml.safe_load((ROOT / workflow_path).read_text())
    step = next(
        s for s in workflow["jobs"]["summary"]["steps"] if s["name"] == "Report Gate commit status"
    )
    assert step["if"] == "${{ always() }}"
    assert step["with"]["retries"] == 3
    harness = r"""
const assert = require('node:assert/strict');
const execute = new (Object.getPrototypeOf(async function(){}).constructor)(
 'github','context','core','require',SCRIPT);
(async()=>{
 process.env.RESOLVER_RESULT=__RESOLVER_VALUE__; process.env.STATE='success';
 const writes=[];
 const github={rest:{repos:{createCommitStatus:async p=>{writes.push(p);}}}};
 const context={repo:{owner:'owner',repo:'repo'},sha:'merge-sha',
  payload:{pull_request:{head:{sha:'original-head'}}}};
 await assert.rejects(execute(github,context,{},()=>{throw Error('helper must not load');}),
  /Gate PR metadata resolution did not succeed/);
 assert.equal(writes.length,1);assert.equal(writes[0].state,'failure');
 assert.equal(writes[0].sha,'original-head');assert.equal(writes[0].context,'Gate / gate');
})().catch(e=>{console.error(e);process.exit(1);});
""".replace("SCRIPT", json.dumps(step["with"]["script"])).replace(
        "__RESOLVER_VALUE__", json.dumps(resolver_result)
    )
    subprocess.run(["node", "-e", harness], check=True, capture_output=True, text=True)


@pytest.mark.parametrize("workflow_path", GATE_FILES)
def test_unresolved_metadata_handles_rate_limit_and_fork_status_errors(
    workflow_path: str,
) -> None:
    import json
    import subprocess

    workflow = yaml.safe_load((ROOT / workflow_path).read_text(encoding="utf-8"))
    step = next(
        s for s in workflow["jobs"]["summary"]["steps"] if s["name"] == "Report Gate commit status"
    )
    harness = r"""
const assert = require('node:assert/strict');
const execute = new (Object.getPrototypeOf(async function(){}).constructor)(
  'github', 'context', 'core', 'require', SCRIPT);

function makeError(status, message, response = null) {
  const err = new Error(message);
  err.status = status;
  if (response !== null) err.response = response;
  return err;
}

async function runCase({ headRepo, baseRepo, error }) {
  process.env.RESOLVER_RESULT = 'failure';
  process.env.STATE = 'success';
  process.env.TARGET_URL = 'https://example.invalid/run';
  const warnings = [];
  const summaryRaw = [];
  let summaryWrites = 0;
  const summary = {
    addHeading() { return summary; },
    addRaw(text) { summaryRaw.push(String(text)); return summary; },
    async write() { summaryWrites += 1; },
  };
  const core = { warning: (msg) => warnings.push(String(msg)), summary };
  const github = {
    rest: {
      repos: {
        createCommitStatus: async () => { throw error; },
      },
    },
  };
  const context = {
    repo: { owner: 'owner', repo: 'repo' },
    sha: 'merge-sha',
    payload: {
      pull_request: {
        head: { sha: 'original-head', repo: { full_name: headRepo } },
        base: { repo: { full_name: baseRepo } },
      },
    },
  };
  let caught = null;
  try {
    await execute(github, context, core, () => {
      throw new Error('helper must not load');
    });
  } catch (err) {
    caught = { status: err.status ?? null, message: String(err.message) };
  }
  return { warnings, summaryWrites, summaryRaw, caught };
}

const FORK = { headRepo: 'outside/repo', baseRepo: 'owner/repo' };
const SAME = { headRepo: 'owner/repo', baseRepo: 'owner/repo' };

(async () => {
  for (const rateErr of [
    makeError(429, 'Too many requests'),
    makeError(403, 'API rate limit exceeded'),
    makeError(403, 'Forbidden', { headers: { 'x-ratelimit-remaining': '0' } }),
    makeError(403, 'Forbidden', { headers: { 'x-ratelimit-remaining': '42', 'retry-after': '60' } }),
    makeError(403, 'Forbidden', { data: { message: 'Secondary rate limit exceeded' } }),
  ]) {
    const res = await runCase({ ...SAME, error: rateErr });
    assert.equal(res.caught?.message, 'Gate PR metadata resolution did not succeed');
    assert.equal(res.caught?.status, null);
    assert.ok(res.warnings.some((w) => /Rate limit/i.test(w)), JSON.stringify(res));
    assert.equal(res.summaryWrites, 0);
  }

  const fork403 = await runCase({
    ...FORK,
    error: makeError(403, 'Resource not accessible by integration'),
  });
  assert.equal(fork403.caught?.message, 'Gate PR metadata resolution did not succeed');
  assert.equal(fork403.caught?.status, null);
  assert.ok(fork403.warnings.some((w) => /read-only/i.test(w) && w.includes('Gate verdict for original-head')));
  assert.equal(fork403.summaryWrites, 1);
  const summaryText = fork403.summaryRaw.join(' ');
  assert.ok(summaryText.includes('original-head'), summaryText);
  assert.ok(summaryText.includes('Gate PR metadata resolution did not succeed'), summaryText);

  const same403 = await runCase({
    ...SAME,
    error: makeError(403, 'Resource not accessible by integration'),
  });
  assert.equal(same403.caught?.status, 403);
  assert.match(same403.caught?.message || '', /Resource not accessible by integration/);
  assert.deepEqual(same403.warnings, []);
  assert.equal(same403.summaryWrites, 0);

  for (const repoPair of [FORK, SAME]) {
    const err500 = await runCase({
      ...repoPair,
      error: makeError(500, 'Internal server error'),
    });
    assert.equal(err500.caught?.status, 500);
    assert.match(err500.caught?.message || '', /Internal server error/);
    assert.deepEqual(err500.warnings, []);
    assert.equal(err500.summaryWrites, 0);
  }
})().catch((err) => { console.error(err); process.exit(1); });
""".replace("SCRIPT", json.dumps(step["with"]["script"]))
    result = subprocess.run(["node", "-e", harness], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("workflow_path", GATE_FILES)
def test_gate_enforcement_treats_description_as_data(workflow_path: str, tmp_path: Path) -> None:
    import os
    import subprocess

    workflow = yaml.safe_load((ROOT / workflow_path).read_text(encoding="utf-8"))
    steps = [step for job in workflow["jobs"].values() for step in job.get("steps", [])]
    step = next(step for step in steps if step.get("name") == "Enforce explicit Gate success")
    assert step["env"]["GATE_SUMMARY_DESCRIPTION"] == (
        "${{ steps.summarize.outputs.description || steps.docs_only.outputs.description }}"
    )
    assert "${{" not in step["run"]
    sentinel = tmp_path / "injected"
    payload = f'$(touch "{sentinel}") `touch "{sentinel}"`\nstate=success'
    completed = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        text=True,
        capture_output=True,
        env={**os.environ, "GATE_SUMMARY_DESCRIPTION": payload},
        check=False,
    )
    assert completed.returncode == 1
    assert payload in completed.stderr
    assert not sentinel.exists()


def test_gate_enforcement_skips_pending_summarize_state() -> None:
    workflow = yaml.safe_load(
        (ROOT / ".github/workflows/pr-00-gate.yml").read_text(encoding="utf-8")
    )
    steps = [step for job in workflow["jobs"].values() for step in job.get("steps", [])]
    step = next(step for step in steps if step.get("name") == "Enforce explicit Gate success")
    condition = " ".join(step["if"].split())
    assert condition != (
        "${{ (steps.summarize.outputs.state || steps.docs_only.outputs.state) != 'success' }}"
    )
    assert "!= 'pending'" in condition
    assert "!= 'success'" in condition
