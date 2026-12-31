"""Replay the failure tracker against GitHub runner output from issue consistency."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("relative_root", [".", "templates/consumer-repo"])
def test_deliberate_break_receives_body_without_echoing_it(
    relative_root: str, tmp_path: Path
) -> None:
    workflow_path = ROOT / relative_root / ".github/workflows/pr-00-gate.yml"
    gate = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    step = next(
        step
        for step in gate["jobs"]["test-quality"]["steps"]
        if step.get("id") == "deliberate_break"
    )
    assert "PR_BODY" not in step["env"]

    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "check_deliberate_break.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "argv = sys.argv\n"
        "body_arg = argv[argv.index('--pr-body-file') + 1]\n"
        "Path('received').write_bytes(Path(body_arg).read_bytes())\n",
        encoding="utf-8",
    )
    python = tmp_path / "python"
    python.symlink_to(sys.executable)
    body = '## Acceptance criteria\nDiscuss GATE_PR_JSON: {"_links" and café.\n\n'
    pr = {"number": 6871, "body": body, "head": {"sha": "a" * 40}}
    result = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "GATE_BASE_REF": "main",
            "GATE_PR_JSON": json.dumps(pr),
            "GATE_PR_NUMBER": str(pr["number"]),
            "GATE_HEAD_SHA": pr["head"]["sha"],
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "received").read_bytes() == body.encode()
    assert 'GATE_PR_JSON: {"_links"' not in result.stdout + result.stderr


@pytest.mark.parametrize("relative_root", [".", "templates/consumer-repo"])
def test_gate_snapshot_omits_rest_link_relations(relative_root: str) -> None:
    workflow_path = ROOT / relative_root / ".github/workflows/pr-00-gate.yml"
    gate = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    resolver = next(
        step["with"]["script"]
        for step in gate["jobs"]["resolve-pr"]["steps"]
        if step.get("id") == "resolve"
    )
    script = r"""
const assert = require('node:assert/strict');
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
const execute = new AsyncFunction('github', 'context', 'core', RESOLVER);
const expected = {
  number: 5877, state: 'open', title: 'Evidence for #5859', body: 'Closes #5859',
  head: { sha: 'current-head', ref: 'orch/issue-5859', repo: { full_name: 'stranske/Workflows' } },
  base: { ref: 'main' }, labels: [],
};
const pr = { _links: { self: { href: 'https://api.github.com/repos/stranske/Workflows/pulls/5877' } }, ...expected };
const github = { rest: { pulls: { get: async () => ({ data: pr }) } } };
const core = { setOutput: (key, value) => {
  assert.equal(key, 'pull_request');
  assert.deepEqual(JSON.parse(value), expected);
} };
async function replay() {
  const repo = { owner: 'stranske', repo: 'Workflows' };
  process.env.GITHUB_REPOSITORY = 'stranske/Workflows';
  process.env.PR_NUMBER = '5877';
  await execute(github, { eventName: 'workflow_dispatch', sha: 'current-head', payload: {}, repo }, core);
  const stale = { ...pr, title: 'old title', body: 'old body' };
  await execute(github, { eventName: 'pull_request', payload: { pull_request: stale }, repo }, core);
  assert.ok(pr._links);
}
replay().catch(error => { console.error(error); process.exitCode = 1; });
"""
    result = subprocess.run(
        ["node", "-e", f"const RESOLVER = {json.dumps(resolver)};\n{script}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_stack_token_uses_checker_error_after_pr_environment_dump() -> None:
    script = r"""
const assert = require('node:assert/strict');
const { updateFailureTracker } = require('./.github/scripts/maint-post-ci');

const logs = [
  '2026-12-10T10:36:40.3828531Z env:',
  '2026-12-10T10:36:40.3895129Z   GATE_PR_JSON: {"_links":{},"body":"Error: quoted text"}',
  '2026-12-10T10:36:41.2791058Z Error: File headers reference issue numbers that do not match PR title: script.py',
].join('\n');
let issueBody;
const github = { rest: {
  actions: { downloadJobLogsForWorkflowRun: async () => ({ data: Buffer.from(logs) }) },
  issues: {
    listForRepo: async () => ({ data: [] }),
    create: async ({ body }) => { issueBody = body; return { data: { number: 5876 } }; },
  },
} };
const context = {
  repo: { owner: 'stranske', repo: 'Workflows' },
  payload: { workflow_run: { id: 48526663662, name: 'Gate' } },
};
const core = { info() {}, warning() {} };
process.env.DISABLE_FAILURE_ISSUES = 'false';
process.env.STACK_TOKENS_ENABLED = 'true';
process.env.STACK_TOKEN_RAW = 'false';
updateFailureTracker({ github, context, core, jobs: [
  { id: 149083361316, name: 'issue consistency', conclusion: 'failure' },
] }).then(() => {
  assert.match(issueBody, /Stack token: Error: File headers reference issue numbers/);
  assert.doesNotMatch(issueBody, /GATE_PR_JSON/);
}).catch(error => { console.error(error); process.exitCode = 1; });
"""
    result = subprocess.run(
        ["node", "-e", script], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_stack_token_skips_runner_script_echo() -> None:
    # Lines from Gate run 48536964291, job python ci / lint-ruff.
    script = r"""
const assert = require('node:assert/strict');
const { updateFailureTracker } = require('./.github/scripts/maint-post-ci');

const logs = [
  '2026-12-10T11:36:45.4839034Z \u001b[36;1m    echo "Error: ${tool} must be pinned in ${autofix_env}; refusing to install unpinned tooling." >&2\u001b[0m',
  '2026-12-10T11:36:46.1272334Z ##[error]scripts/sync_core_trip_planner_backplane_finding.py:35:5: SIM103 Return the condition directly',
  '2026-12-10T11:36:46.1286143Z ##[error]Process completed with exit code 1.',
].join('\n');
let issueBody;
const github = { rest: {
  actions: { downloadJobLogsForWorkflowRun: async () => ({ data: Buffer.from(logs) }) },
  issues: {
    listForRepo: async () => ({ data: [] }),
    create: async ({ body }) => { issueBody = body; return { data: { number: 5876 } }; },
  },
} };
const context = {
  repo: { owner: 'stranske', repo: 'Workflows' },
  payload: { workflow_run: { id: 48536964291, name: 'Gate' } },
};
const core = { info() {}, warning() {} };
process.env.DISABLE_FAILURE_ISSUES = 'false';
process.env.STACK_TOKENS_ENABLED = 'true';
process.env.STACK_TOKEN_RAW = 'false';
updateFailureTracker({ github, context, core, jobs: [
  { id: 149119107989, name: 'python ci / lint-ruff', conclusion: 'failure' },
] }).then(() => {
  assert.match(issueBody, /Stack token: scripts\/sync_core_trip_planner_backplane_finding\.py:35:5: SIM103/);
  assert.doesNotMatch(issueBody, /must be pinned/);
}).catch(error => { console.error(error); process.exitCode = 1; });
"""
    result = subprocess.run(
        ["node", "-e", script], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr
