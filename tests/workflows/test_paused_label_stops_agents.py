"""Exercise all three dispatchers to prove `agents:paused` / `agents:pause` halts dispatch.

Runs the shipped inline scripts from:
- `templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml` (autofix `prepare`)
- `.github/workflows/agents-autofix-loop.yml` (autofix `prepare`)
- `.github/workflows/reusable-bot-comment-handler.yml` (`collect` / `Detect agent from PR labels`)

against Node with only the GitHub API boundary stubbed, loading the real
`.github/scripts/agent_registry.js` and `.github/scripts/bot-comment-handler.js`.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
AGENT_REGISTRY = ROOT / ".github/scripts/agent_registry.js"
GATE_FOLLOWUPS = ROOT / "templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml"
AUTOFIX_LOOP = ROOT / ".github/workflows/agents-autofix-loop.yml"
BOT_COMMENT_HANDLER = ROOT / ".github/workflows/reusable-bot-comment-handler.yml"

PAUSE_LABELS = ("agents:paused", "agents:pause")
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node is required for workflow scripts")

HARNESS = r"""
const fs = require('node:fs');
const path = require('node:path');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));

const headSha = 'a'.repeat(40);
const run = {
  id: 77,
  run_attempt: 1,
  workflow_id: 9,
  status: 'completed',
  conclusion: 'failure',
  event: 'pull_request',
  head_sha: headSha,
  html_url: 'https://example.test/runs/77',
  pull_requests: [{ number: 12 }],
  actor: { login: 'someone' },
};
const pr = {
  number: 12,
  state: 'open',
  draft: false,
  body: '',
  head: { sha: headSha, ref: 'codex/issue-6035', repo: { full_name: 'octo/repo' } },
  labels: input.labels.map((name) => ({ name })),
};

const calls = [];
const named = (name, value) => {
  const fn = async () => {
    calls.push(name);
    return value;
  };
  fn.apiName = name;
  return fn;
};

const github = {
  rest: {
    actions: {
      getWorkflowRun: named('actions.getWorkflowRun', { data: run }),
      listJobsForWorkflowRun: named('actions.listJobsForWorkflowRun', {}),
      listJobsForWorkflowRunAttempt: named('actions.listJobsForWorkflowRunAttempt', {}),
      listWorkflowRuns: named('actions.listWorkflowRuns', {}),
    },
    pulls: {
      get: named('pulls.get', { data: pr }),
    },
    issues: {
      addLabels: named('issues.addLabels', {}),
      removeLabel: named('issues.removeLabel', {}),
      createComment: named('issues.createComment', {}),
    },
  },
  paginate: async (method) => {
    calls.push(`paginate:${method.apiName}`);
    if (
      method.apiName === 'actions.listJobsForWorkflowRun' ||
      method.apiName === 'actions.listJobsForWorkflowRunAttempt'
    ) {
      return [
        {
          id: 1,
          name: 'python ci',
          conclusion: 'failure',
          steps: [{ name: 'pytest', conclusion: 'failure' }],
        },
      ];
    }
    if (method.apiName === 'actions.listWorkflowRuns') {
      return [run];
    }
    return [];
  },
};

const retry = {
  withRetry: (fn) => fn(github),
  paginateWithRetry: (...args) =>
    args.length >= 3 ? args[0].paginate(args[1], args[2]) : github.paginate(args[0], args[1]),
};
retry.createTokenAwareRetry = async () => retry;

function localRequire(id) {
  if (id === 'fs') return { ...fs, existsSync: () => true };
  if (id.endsWith('github-api-with-retry.js')) return retry;
  if (id.endsWith('agent_registry.js')) return require(input.registry);
  if (id.startsWith('./')) return require(path.join(input.root, id));
  return require(id);
}

const outputs = {};
const core = {
  info() {},
  warning() {},
  debug() {},
  notice() {},
  setFailed: (message) => {
    outputs.__failed = message;
  },
  setOutput: (key, value) => {
    outputs[key] = value;
  },
};

const context = {
  repo: { owner: 'octo', repo: 'repo' },
  payload: { workflow_run: run },
  actor: 'someone',
  eventName: 'workflow_run',
};

Object.assign(process.env, input.env);
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
new AsyncFunction('require', 'github', 'context', 'core', input.script)(
  localRequire,
  github,
  context,
  core,
)
  .then(() => console.log(JSON.stringify({ outputs, calls })))
  .catch((error) => {
    console.error(error);
    process.exit(1);
  });
"""


def _load_workflow(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _step_script(workflow_path: Path, job_name: str, *, step_id: str) -> str:
    workflow = _load_workflow(workflow_path)
    steps = workflow["jobs"][job_name]["steps"]
    step = next(item for item in steps if item.get("id") == step_id)
    return step["with"]["script"]


def _run_dispatcher(
    workflow_path: Path,
    job_name: str,
    step_id: str,
    labels: list[str],
    *,
    env: dict[str, str] | None = None,
) -> dict[str, object]:
    script = _step_script(workflow_path, job_name, step_id=step_id)
    result = subprocess.run(
        [NODE, "-e", HARNESS],
        cwd=ROOT,
        input=json.dumps(
            {
                "script": script,
                "labels": labels,
                "env": {"MANUAL_GATE_RUN_ID": "77", "PR_NUMBER": "12", **(env or {})},
                "registry": str(AGENT_REGISTRY),
                "root": str(ROOT),
            }
        ),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_each_dispatcher_honors_agents_paused() -> None:
    """Every autofix and bot-comment dispatcher stops with agents_paused when paused."""
    autofix_dispatchers = (
        ("agents-81-gate-followups", GATE_FOLLOWUPS, "prepare", "evaluate"),
        ("agents-autofix-loop", AUTOFIX_LOOP, "prepare", "evaluate"),
    )

    for pause_label in PAUSE_LABELS:
        for name, workflow_path, job_name, step_id in autofix_dispatchers:
            result = _run_dispatcher(workflow_path, job_name, step_id, ["agent:codex", pause_label])
            outputs = result["outputs"]
            calls = result["calls"]

            assert "__failed" not in outputs, f"{name} failed on {pause_label}: {outputs}"
            assert outputs["should_run"] == "false", f"{name} dispatched on {pause_label}"
            assert outputs["stop_reason"] == "agents_paused", f"{name} wrong stop_reason"
            assert outputs["agent_type"] == "", f"{name} selected an agent while paused"
            side_effects = [
                call for call in calls if call.startswith("issues.") or "listJobs" in call
            ]
            assert side_effects == [], f"{name} performed work after pause: {side_effects}"

        bot_result = _run_dispatcher(
            BOT_COMMENT_HANDLER, "collect", "agent", ["agent:codex", pause_label]
        )
        bot_outputs = bot_result["outputs"]
        assert "__failed" not in bot_outputs, f"bot-comment failed on {pause_label}: {bot_outputs}"
        assert bot_outputs["should_run"] == "false", f"bot-comment dispatched on {pause_label}"
        assert bot_outputs["stop_reason"] == "agents_paused"
        assert bot_outputs["agent"] == ""
        assert bot_outputs["workflow"] == ""

    # Confirm the reusable bot-comment workflow itself prevents downstream collection and dispatch.
    bot_workflow = _load_workflow(BOT_COMMENT_HANDLER)
    collect_steps = bot_workflow["jobs"]["collect"]["steps"]
    collect_step = next(step for step in collect_steps if step.get("id") == "collect")
    upload_context_step = next(
        step for step in collect_steps if step.get("name") == "Upload bot comment thread context"
    )
    assert "steps.agent.outputs.stop_reason != 'agents_paused'" in collect_step.get("if", "")
    assert "steps.agent.outputs.stop_reason != 'agents_paused'" in upload_context_step.get("if", "")
    assert "needs.collect.outputs.stop_reason != 'agents_paused'" in bot_workflow["jobs"][
        "prepare"
    ].get("if", "")
    assert "needs.collect.outputs.stop_reason != 'agents_paused'" in bot_workflow["jobs"][
        "dispatch"
    ].get("if", "")


def test_each_dispatcher_without_pause_label_behaves_as_before() -> None:
    """Without agents:paused or agents:pause, each dispatcher resolves and proceeds normally."""
    for name, workflow_path, job_name, step_id in (
        ("agents-81-gate-followups", GATE_FOLLOWUPS, "prepare", "evaluate"),
        ("agents-autofix-loop", AUTOFIX_LOOP, "prepare", "evaluate"),
    ):
        result = _run_dispatcher(workflow_path, job_name, step_id, ["agent:codex"])
        outputs = result["outputs"]
        assert "__failed" not in outputs, f"{name} failed without pause label: {outputs}"
        assert outputs["should_run"] == "true", f"{name} should run without pause label"
        assert outputs["agent_type"] == "codex"
        assert outputs["stop_reason"] == ""

    bot_codex = _run_dispatcher(BOT_COMMENT_HANDLER, "collect", "agent", ["agent:codex"])
    assert "__failed" not in bot_codex["outputs"]
    assert bot_codex["outputs"]["should_run"] == "true"
    assert bot_codex["outputs"]["stop_reason"] == ""
    assert bot_codex["outputs"]["agent"] == "codex"
    assert bot_codex["outputs"]["workflow"] == "reusable-codex-run.yml"

    bot_claude = _run_dispatcher(BOT_COMMENT_HANDLER, "collect", "agent", ["agent:claude"])
    assert "__failed" not in bot_claude["outputs"]
    assert bot_claude["outputs"]["should_run"] == "true"
    assert bot_claude["outputs"]["stop_reason"] == ""
    assert bot_claude["outputs"]["agent"] == "claude"
    assert bot_claude["outputs"]["workflow"] == "reusable-claude-run.yml"
