"""Removing agents:local-loop wakes hosted keepalive at once (cohesion cleanup, 2026-11-29).

The Orchestrator local loop hands a PR to hosted keepalive by adding agents:keepalive and
autofix, then removing agents:local-loop (docs/LABELS.md). Hosted keepalive woke only on
labels being added, so when the label-event run read the labels before the removal it
skipped the PR as local-loop owned, and nothing woke it again until the next Gate result or
the hourly sweep (up to about an hour).

Consumers: the PR event hub (agents-80) routes that removal to a Gate Followups (agents-81)
dispatch. Workflows itself runs the split keepalive loop, which now also listens to it.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
HUB = ROOT / "templates/consumer-repo/.github/workflows/agents-80-pr-event-hub.yml"
FOLLOWUPS = ROOT / "templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml"
ROOT_LOOP = ROOT / ".github/workflows/agents-keepalive-loop.yml"
ELIGIBILITY = ROOT / ".github/actions/agent-event-eligibility/eligibility.js"
REGISTRY = ROOT / ".github/scripts/agent_registry.js"


def _load(path: Path) -> dict:
    data = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    return data


def _node(script: str, payload: dict) -> dict:
    result = subprocess.run(
        ["node", "-e", script],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=True,
        cwd=ROOT,
    )
    return json.loads(result.stdout.strip().splitlines()[-1])


def _local_loop_label() -> str:
    script = (
        f"const r = require({json.dumps(str(REGISTRY))});"
        "console.log(JSON.stringify({label: r.LOCAL_LOOP_LABEL}));"
    )
    return _node(script, {})["label"]


def _hub_resolve_steps() -> dict:
    steps = _load(HUB)["jobs"]["resolve"]["steps"]
    return {step.get("id"): step for step in steps if step.get("id")}


def _pr_payload(
    action: str, label: str, labels: list[str], state: str = "open", head: str = "owner/Consumer"
) -> dict:
    return {
        "action": action,
        "label": {"name": label},
        "pull_request": {
            "number": 42,
            "state": state,
            "labels": [{"name": name} for name in labels],
            "head": {"repo": {"full_name": head}},
        },
        "repository": {"default_branch": "main", "full_name": "owner/Consumer"},
    }


HANDED_OFF = ["agent:codex", "agents:keepalive", "autofix"]


@pytest.mark.parametrize(
    ("action", "label", "expected"),
    [
        ("unlabeled", "agents:local-loop", True),
        ("unlabeled", "agents:keepalive", False),
        ("unlabeled", "autofix", False),
        ("labeled", "agents:local-loop", False),
    ],
)
def test_hub_eligibility_admits_only_the_local_loop_removal(action, label, expected):
    step = _hub_resolve_steps()["eligibility"]
    options = {
        "payload": _pr_payload(action, label, HANDED_OFF),
        "eventName": "pull_request",
        "expectedActions": step["with"]["expected-actions"],
        "customPredicate": step["with"]["custom-predicate"],
    }
    script = (
        f"const {{ evaluateEligibility }} = require({json.dumps(str(ELIGIBILITY))});"
        "let raw = ''; process.stdin.on('data', (c) => raw += c);"
        "process.stdin.on('end', () => console.log(JSON.stringify("
        "evaluateEligibility(JSON.parse(raw)))));"
    )
    assert _node(script, options)["shouldRun"] is expected


def _run_resolve(payload: dict) -> dict:
    script_body = _hub_resolve_steps()["resolve"]["with"]["script"]
    runner = (
        "let raw = ''; process.stdin.on('data', (c) => raw += c);"
        "process.stdin.on('end', async () => {"
        " const { payload, body } = JSON.parse(raw);"
        " const outputs = {};"
        " const core = { setOutput: (k, v) => { outputs[k] = v; } };"
        " const context = { eventName: 'pull_request', payload };"
        " const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;"
        " await new AsyncFunction('context', 'core', body)(context, core);"
        " console.log(JSON.stringify(outputs));"
        "});"
    )
    return _node(runner, {"payload": payload, "body": script_body})


@pytest.mark.parametrize(
    ("labels", "state", "head", "expected"),
    [
        (HANDED_OFF, "open", "owner/Consumer", "true"),
        (["agent:codex", "autofix"], "open", "owner/Consumer", "false"),
        (HANDED_OFF, "closed", "owner/Consumer", "false"),
        (HANDED_OFF, "open", "someone/Consumer", "false"),
    ],
    ids=["handed-off", "no-keepalive-label", "closed-pr", "fork-pr"],
)
def test_hub_resolve_flags_a_handoff(labels, state, head, expected):
    payload = _pr_payload("unlabeled", "agents:local-loop", labels, state, head)
    outputs = _run_resolve(payload)
    assert outputs["run_keepalive_handoff"] == expected
    assert outputs["pr_number"] == "42"
    assert outputs["run_pr_meta"] == "false"
    assert outputs["run_bot_comments"] == "false"


def test_hub_resolve_does_not_flag_other_events():
    outputs = _run_resolve(_pr_payload("synchronize", "", HANDED_OFF))
    assert outputs["run_keepalive_handoff"] == "false"
    assert outputs["run_pr_meta"] == "true"


def test_hub_handoff_job_dispatches_an_ordinary_gate_followups_evaluation():
    hub = _load(HUB)
    assert "unlabeled" in hub["on"]["pull_request"]["types"]
    job = hub["jobs"]["keepalive_handoff"]
    assert job["needs"] == "resolve"
    assert "needs.resolve.outputs.run_keepalive_handoff == 'true'" in job["if"]
    assert (
        hub["jobs"]["resolve"]["outputs"]["run_keepalive_handoff"]
        == "${{ steps.resolve.outputs.run_keepalive_handoff }}"
    )
    step = next(s for s in job["steps"] if "github-script" in s.get("uses", ""))
    runner = (
        "let raw = ''; process.stdin.on('data', (c) => raw += c);"
        "process.stdin.on('end', async () => {"
        " const { body } = JSON.parse(raw);"
        " const calls = [];"
        " const github = { rest: { actions: { createWorkflowDispatch: async (p) => calls.push(p) } } };"
        " const context = { repo: { owner: 'stranske', repo: 'Consumer' },"
        "   payload: { repository: { default_branch: 'main' } } };"
        " const core = { info: () => {} };"
        " process.env.PR_NUMBER = '42';"
        " const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;"
        " await new AsyncFunction('require', 'github', 'context', 'core', body)("
        "   require, github, context, core);"
        " console.log(JSON.stringify(calls));"
        "});"
    )
    calls = _node(runner, {"body": step["with"]["script"]})
    assert calls == [
        {
            "owner": "stranske",
            "repo": "Consumer",
            "workflow_id": FOLLOWUPS.name,
            "ref": "main",
            "inputs": {"pr_number": "42", "force_retry": "false"},
        }
    ]
    dispatch_inputs = _load(FOLLOWUPS)["on"]["workflow_dispatch"]["inputs"]
    assert {"pr_number", "force_retry"} <= set(dispatch_inputs)


def test_hub_and_root_loop_name_the_registry_label():
    label = _local_loop_label()
    predicate = _hub_resolve_steps()["eligibility"]["with"]["custom-predicate"]
    assert f"label.name == '{label}'" in predicate
    assert f"github.event.label.name == '{label}'" in _load(ROOT_LOOP)["jobs"]["evaluate"]["if"]


def test_root_keepalive_loop_wakes_on_the_local_loop_removal():
    workflow = _load(ROOT_LOOP)
    assert workflow["on"]["pull_request"]["types"] == ["labeled", "unlabeled"]
    condition = " ".join(workflow["jobs"]["evaluate"]["if"].split())
    # Both label events still need a keepalive-enabled agent PR; any other removal stays out.
    assert "contains(github.event.pull_request.labels.*.name, 'agents:keepalive')" in condition
    assert (
        "(github.event.action == 'labeled' || "
        "github.event.label.name == 'agents:local-loop')" in condition
    )


class _Null:
    """A missing context value: falsy, and every lookup on it is missing too."""

    def __getattr__(self, _name):
        return self

    def __getitem__(self, _key):
        return self

    def __bool__(self):
        return False

    def __eq__(self, other):
        return isinstance(other, _Null)

    def __ne__(self, other):
        return not self.__eq__(other)

    __hash__ = object.__hash__


NULL = _Null()


class _Ctx:
    def __init__(self, value):
        self._value = value

    def _wrap(self, value):
        if isinstance(value, (dict, list)):
            return _Ctx(value)
        return NULL if value is None else value

    def __getattr__(self, name):
        if isinstance(self._value, dict) and name in self._value:
            return self._wrap(self._value[name])
        return NULL

    def __getitem__(self, key):
        try:
            return self._wrap(self._value[key])
        except (IndexError, KeyError, TypeError):
            return NULL


def _concurrency_group(path: Path, github: dict, inputs: dict | None = None) -> str:
    """Evaluate the workflow's concurrency group with GitHub's &&/|| value semantics."""
    group = _load(path)["concurrency"]["group"]
    prefix, _, rest = group.partition("${{")
    expression, _, suffix = rest.rpartition("}}")
    expression = re.sub(r"\bformat\(", "_format(", expression)
    expression = expression.replace("&&", " and ").replace("||", " or ")
    expression = " ".join(expression.split())
    value = eval(  # noqa: S307 - fixed workflow expression from this repository
        expression,
        {
            "__builtins__": {},
            "_format": lambda text, *args: text.format(*args),
            "github": _Ctx(github),
            "inputs": _Ctx(inputs or {}),
        },
    )
    return f"{prefix}{value}{suffix}"


def _label_event(action: str, label: str) -> dict:
    return {
        "run_id": 9001,
        "event": {"action": action, "label": {"name": label}, "pull_request": {"number": 42}},
    }


def test_root_concurrency_keeps_other_label_removals_out_of_the_pr_group():
    assert _concurrency_group(ROOT_LOOP, _label_event("labeled", "agents:keepalive")) == (
        "keepalive-42"
    )
    assert _concurrency_group(ROOT_LOOP, _label_event("unlabeled", "agents:local-loop")) == (
        "keepalive-42"
    )
    assert _concurrency_group(ROOT_LOOP, _label_event("unlabeled", "agent:retry")) == (
        "keepalive-unlabeled-9001"
    )
    gate = {
        "run_id": 9001,
        "event": {"action": "completed", "workflow_run": {"pull_requests": [{"number": 7}]}},
    }
    assert _concurrency_group(ROOT_LOOP, gate) == "keepalive-7"
    dispatch = {"run_id": 9001, "event": {"inputs": {"pr_number": "8"}}}
    assert _concurrency_group(ROOT_LOOP, dispatch) == "keepalive-8"


def test_hub_concurrency_isolates_the_handoff_from_the_comment_that_follows_it():
    assert _concurrency_group(HUB, _label_event("unlabeled", "agents:local-loop")) == (
        "pr-event-hub-handoff-42"
    )
    assert _concurrency_group(HUB, _label_event("unlabeled", "autofix")) == (
        "pr-event-hub-unlabeled-9001"
    )
    assert _concurrency_group(HUB, _label_event("labeled", "agents:keepalive")) == (
        "pr-event-hub-42"
    )
    comment = {"run_id": 9001, "event": {"action": "created", "issue": {"number": 42}}}
    assert _concurrency_group(HUB, comment) == "pr-event-hub-42"
    assert _concurrency_group(HUB, {"run_id": 9001, "event": {}}, {"pr_number": "5"}) == (
        "pr-event-hub-5"
    )
