"""Exercise the consumer PR 46 job gates with the authored workflow."""

import json
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CONSUMER = ROOT / "templates/consumer-repo/.github/workflows/pr-46-dependency-repair-contract.yml"
TRUST_LABELS = ["dependency:repair-promotion", "workflow:source-dependabot"]
# Issue #6687 reproduction anchor on main before this PR merges.
_MAIN_PRE_FIX_SHA = "97dfb3e85d660d55aba0ed4a1b66b7ab07eb5354"
_MAIN_PRE_FIX_WORKFLOW = (
    "templates/consumer-repo/.github/workflows/pr-46-dependency-repair-contract.yml"
)

# Replay the JS-compatible subset of Actions expressions against a PR event.
# Read the conditions, dependencies, step scripts and output mappings from YAML.
REPLAY = r"""
const [jobs, resolveSource, whitespace, labels, headRepo, headRef] =
  JSON.parse(process.argv[1]);
const { spawnSync } = require('node:child_process');
const { buildPromotionMarker, parsePromotionMarker } =
  require('./.github/scripts/dependency-repair-contract.js');
const metadata = {
  source_pr: 123, source_base_sha: '1'.repeat(40),
  source_head_sha: '2'.repeat(40), promotion_base_sha: '3'.repeat(40),
};
const body = whitespace === null ? 'Routine dependency update'
  : buildPromotionMarker(metadata).replace('<!-- ', '<!--' + whitespace);
const pull_request = {
  number: 456, body, labels: labels.map(name => ({ name })),
  user: { login: 'contributor' }, head: { repo: { full_name: headRepo }, ref: headRef },
};
const github = { repository: 'example/consumer', event: { pull_request } };
const context = { payload: github.event };
const scriptOutputs = script => {
  const outputs = {};
  const core = { setOutput: (key, value) => { outputs[key] = String(value); } };
  new Function('context', 'core', script)(context, core);
  return outputs;
};
const lower = value => String(value ?? '').toLowerCase();
const contains = (values, value) => Array.isArray(values)
  ? values.some(item => lower(item) === lower(value)) : lower(values).includes(lower(value));
function evaluate(expression, needs, steps) {
  const code = expression.trim().replace(/^\$\{\{([\s\S]+)\}\}$/, '$1')
    .replaceAll('github.event.pull_request.labels.*.name', 'labelNames')
    .replace(/needs\.([\w-]+)/g, "needs['$1']");
  return new Function('github', 'needs', 'steps', 'labelNames', 'contains', 'startsWith',
    'cancelled', 'return (' + code + ')')(
      github, needs, steps, labels, contains,
      (value, prefix) => lower(value).startsWith(lower(prefix)), () => false,
    );
}
let report = '';
function runJob(name) {
  const job = jobs[name];
  const dependencies = [job.needs ?? []].flat();
  const needs = Object.fromEntries(dependencies.map(id => [id, runJob(id)]));
  const condition = job.if ?? 'true';
  const success = Object.values(needs).every(job => job.result === 'success');
  if ((!success && !condition.includes('cancelled()')) || !evaluate(condition, needs, {})) {
    return { result: 'skipped', outputs: {} };
  }
  const steps = {};
  for (const step of job.steps ?? []) {
    if (!evaluate(step.if ?? 'true', needs, steps)) continue;
    if (step.with?.script) steps[step.id] = { outputs: scriptOutputs(step.with.script) };
    if (step.run) {
      const execution = spawnSync('bash', ['-c', step.run], { encoding: 'utf8' });
      if (execution.error) throw execution.error;
      report = execution.stdout;
      if (execution.status !== 0) return { result: 'failure', outputs: {} };
    }
  }
  const outputs = Object.fromEntries(Object.entries(job.outputs ?? {})
    .map(([key, expression]) => [key, evaluate(expression, needs, steps)]));
  return { result: 'success', outputs };
}
const contract = runJob('contract').result;
const guard = runJob('unauthorized-promotion-marker').result;
console.log(JSON.stringify({
  parsed: parsePromotionMarker(body)?.source_pr ?? null,
  resolved: scriptOutputs(resolveSource).source_pr,
  contract, guard, report,
}));
"""


@pytest.mark.parametrize(
    "whitespace", [" ", "", "\t", "\n", "  "], ids=["space", "none", "tab", "newline", "spaces"]
)
@pytest.mark.parametrize(
    "labels",
    [TRUST_LABELS, TRUST_LABELS[:1], TRUST_LABELS[1:], []],
    ids=["trusted", "partial-labels", "source-only", "no-labels"],
)
def test_pr46_promotion_marker_routes_parser_accepted_whitespace(
    whitespace: str, labels: list[str]
) -> None:
    result = _replay(whitespace, labels)
    assert result["parsed"] == 123
    assert result["resolved"] == "123"
    if labels == TRUST_LABELS:
        assert result["contract"] == "success"
        assert not result["report"]
    else:
        assert result["contract"] == "skipped"
        assert result["guard"] == "failure"
        assert "without both controlled promotion labels" in result["report"]


@pytest.mark.parametrize(
    ("whitespace", "head_repo", "head_ref", "contract"),
    [
        (None, "example/consumer", "feature/update", "skipped"),
        ("\t", "example/fork", "feature/update", "skipped"),
        (None, "example/consumer", "dependabot/update", "success"),
    ],
    ids=["non-promotion", "fork", "dependency-branch"],
)
def test_pr46_promotion_marker_control(
    whitespace: str | None, head_repo: str, head_ref: str, contract: str
) -> None:
    result = _replay(whitespace, TRUST_LABELS, head_repo, head_ref)
    assert result["contract"] == contract
    assert not result["report"]


def test_pr46_promotion_marker_main_pre_fix_exact_space_job_gates() -> None:
    """Anchor #6687: pre-fix main gated on one exact space, not parser whitespace."""
    obj = f"{_MAIN_PRE_FIX_SHA}:{_MAIN_PRE_FIX_WORKFLOW}"
    probe = subprocess.run(
        ["git", "cat-file", "-e", obj],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if probe.returncode != 0:
        pytest.skip(f"{obj} not available (shallow clone or missing ref)")
    proc = subprocess.run(
        ["git", "show", obj],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    workflow = proc.stdout
    assert (
        "contains(github.event.pull_request.body || '', '<!-- dependency-repair-promotion:v1')"
        in workflow
    )
    assert "/<!--\\s*dependency-repair-promotion:v1/i" not in workflow


def _replay(
    whitespace: str | None,
    labels: list[str],
    head_repo: str = "example/consumer",
    head_ref: str = "feature/promotion",
) -> dict:
    jobs = yaml.safe_load(CONSUMER.read_text())["jobs"]
    reusable = jobs["contract"]["uses"].split("@")[0].removeprefix("stranske/Workflows/")
    steps = yaml.safe_load((ROOT / reusable).read_text())["jobs"]["contract"]["steps"]
    resolver = next(step["with"]["script"] for step in steps if step.get("id") == "source")
    result = subprocess.run(
        [
            "node",
            "-e",
            REPLAY,
            json.dumps([jobs, resolver, whitespace, labels, head_repo, head_ref]),
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)
