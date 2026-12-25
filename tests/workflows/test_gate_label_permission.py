"""Gate labels a deliberate-break PR from a blocking job that can write PR labels and runs no PR-head code.

stranske/Orchestrator#1354 (2026-11-12) and #1382 (2026-11-15): with only `issues: write` effective
(the job log printed Issues: write, PullRequests: read), "Apply runtime acceptance-criteria label"
failed "Resource not accessible by integration". Granting pull-requests write to test-quality would
hand PR-mutation authority to the PR-head code that job runs (review on stranske/Workflows#4688), so
the label step lives in its own job, which holds that scope and checks nothing out.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

LABEL_STEP = "Apply runtime acceptance-criteria label"
FILES = [
    ".github/workflows/pr-00-gate.yml",
    "templates/consumer-repo/.github/workflows/pr-00-gate.yml",
]


def _jobs(path):
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))["jobs"]


@pytest.mark.parametrize("path", FILES)
def test_the_label_job_can_write_pull_requests_and_runs_no_pr_code(path):
    jobs = _jobs(path)
    holders = [
        name
        for name, job in jobs.items()
        if any(step.get("name") == LABEL_STEP for step in job.get("steps") or [])
    ]
    assert holders == ["acceptance-criteria-label"], holders
    job = jobs["acceptance-criteria-label"]
    assert job["permissions"] == {"issues": "write", "pull-requests": "write"}
    assert not any("checkout" in str(step.get("uses", "")) for step in job["steps"])
    assert "test-quality" in job["needs"]
    assert "deliberate_break_marker" in job["if"]
    # Blocking (review on stranske/Orchestrator#1415): the runtime-AC merge guard keys on this label, so a
    # failed write must fail Gate, reported as a test-quality failure as it was inside test-quality.
    step = next(s for s in job["steps"] if s.get("name") == LABEL_STEP)
    assert not step.get("continue-on-error")
    assert "catch" not in step["with"]["script"]
    summary = jobs["summary"]
    assert "acceptance-criteria-label" in summary["needs"]
    summarize = next(s for s in summary["steps"] if s.get("id") == "summarize")
    assert (
        "needs.acceptance-criteria-label.result == 'failure'"
        in summarize["env"]["TEST_QUALITY_RESULT"]
    )


@pytest.mark.parametrize("path", FILES)
def test_test_quality_keeps_pull_requests_read_and_exports_the_marker(path):
    job = _jobs(path)["test-quality"]
    assert job["permissions"]["pull-requests"] == "read"
    assert job["outputs"]["deliberate_break_marker"] == (
        "${{ steps.deliberate_break.outputs.has_marker }}"
    )
    assert any(step.get("id") == "deliberate_break" for step in job["steps"])


GITHUB_TOKEN_CHAIN = (
    "${{ steps.app_token.outputs.token || secrets.ACTIONS_BOT_PAT"
    " || secrets.SERVICE_BOT_PAT || github.token }}"
)
PERMISSION_ERROR = "Resource not accessible by integration"

# Runs the step's inline github-script body against a mock `github` client and reports every call.
_NODE_HARNESS = """
const fs = require('fs');
const { script, env, issueLabels, failOn, failWith } = JSON.parse(fs.readFileSync(0, 'utf8'));
Object.assign(process.env, env);
const calls = [];
const maybeFail = (operation) => {
  if (operation === failOn) {
    throw new Error(failWith);
  }
};
const github = {
  rest: {
    issues: {
      get: async (args) => {
        calls.push(['get', args]);
        maybeFail('get');
        return { data: { labels: issueLabels } };
      },
      addLabels: async (args) => {
        calls.push(['addLabels', args]);
        maybeFail('addLabels');
        return { data: {} };
      },
    },
  },
};
const context = { repo: { owner: 'octo', repo: 'repo' } };
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
new AsyncFunction('github', 'context', script)(github, context).then(
  () => console.log(JSON.stringify({ ok: true, calls })),
  (error) => console.log(JSON.stringify({ ok: false, error: error.message, calls }))
);
"""


def _label_step(path):
    job = _jobs(path)["acceptance-criteria-label"]
    return next(s for s in job["steps"] if s.get("name") == LABEL_STEP)


def _run_label_script(path, *, pr_labels, issue_labels=(), fail_on=None):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is required to execute the github-script body")
    pr = None if pr_labels is None else {"number": 7, "labels": pr_labels}
    payload = {
        "script": _label_step(path)["with"]["script"],
        "env": {"PR_NUMBER": "7", "GATE_PR_JSON": json.dumps(pr)},
        "issueLabels": list(issue_labels),
        "failOn": fail_on,
        "failWith": PERMISSION_ERROR,
    }
    result = subprocess.run(
        [node, "-e", _NODE_HARNESS],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


@pytest.mark.parametrize("path", FILES)
def test_label_step_uses_scoped_token_fallback_chain_without_swallowing_errors(path):
    job = _jobs(path)["acceptance-criteria-label"]
    step = _label_step(path)
    assert step["with"]["github-token"] == GITHUB_TOKEN_CHAIN
    assert not step.get("continue-on-error")
    assert "catch" not in step["with"]["script"]
    assert not any("checkout" in str(s.get("uses", "")) for s in job["steps"])
    assert job["permissions"] == {"issues": "write", "pull-requests": "write"}


@pytest.mark.parametrize("path", FILES)
def test_label_job_mints_a_scoped_app_token_before_the_label_step(path):
    steps = _jobs(path)["acceptance-criteria-label"]["steps"]
    mint = next(s for s in steps if s.get("id") == "app_token")
    assert mint["name"] == "Mint GitHub App Token"
    assert mint["uses"].startswith("actions/create-github-app-token@")
    # A missing/invalid App secret must fall through to the PAT / github.token chain.
    assert mint["continue-on-error"] is True
    with_inputs = mint["with"]
    assert with_inputs["repositories"] == "${{ github.event.repository.name }}"
    assert with_inputs["owner"] == "${{ github.repository_owner }}"
    assert {k: v for k, v in with_inputs.items() if k.startswith("permission-")} == {
        "permission-issues": "write",
        "permission-pull-requests": "write",
    }
    assert steps.index(mint) < steps.index(_label_step(path))


@pytest.mark.parametrize("path", FILES)
def test_label_removed_after_pr_resolution_is_restored(path):
    outcome = _run_label_script(path, pr_labels=[{"name": "acceptance-criteria"}])
    assert outcome["ok"] is True
    assert [name for name, _ in outcome["calls"]] == ["get", "addLabels"]


@pytest.mark.parametrize("path", FILES)
@pytest.mark.parametrize("pr_labels", [None, [], [{"name": "bug"}]])
def test_missing_label_in_gate_pr_json_adds_it(path, pr_labels):
    outcome = _run_label_script(path, pr_labels=pr_labels, issue_labels=[{"name": "bug"}])
    assert outcome["ok"] is True
    assert [name for name, _ in outcome["calls"]] == ["get", "addLabels"]
    assert outcome["calls"][1][1] == {
        "owner": "octo",
        "repo": "repo",
        "issue_number": 7,
        "labels": ["acceptance-criteria"],
    }


@pytest.mark.parametrize("path", FILES)
def test_label_already_on_live_issue_is_not_re_added(path):
    label = {"name": "acceptance-criteria"}
    outcome = _run_label_script(path, pr_labels=[label], issue_labels=[label])
    assert outcome["ok"] is True
    assert [name for name, _ in outcome["calls"]] == ["get"]


@pytest.mark.parametrize("path", FILES)
@pytest.mark.parametrize("fail_on", ["get", "addLabels"])
def test_permission_errors_still_reject_the_label_step(path, fail_on):
    outcome = _run_label_script(path, pr_labels=[{"name": "acceptance-criteria"}], fail_on=fail_on)
    assert outcome["ok"] is False
    assert outcome["error"] == PERMISSION_ERROR
