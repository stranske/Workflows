"""Execute agents-gate-pending.yml against a fake GitHub client (issue #6573)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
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
STEP_NAME = "Ensure pending Gate / gate when absent"
GATE_STATUS_STEP = "Report Gate commit status"

RUNNER_JS = textwrap.dedent(r"""
    const fs = require('fs');
    const vm = require('vm');

    async function main() {
      const input = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
      const src = fs.readFileSync(process.argv[3], 'utf8');
      const writes = [];

      const githubStub = {
        rest: {
          repos: {
            listCommitStatusesForRef: async () => ({ data: input.statuses }),
            createCommitStatus: async (payload) => {
              writes.push(payload);
              return { data: payload };
            },
          },
        },
        paginate: async (method, params) => {
          if (method === githubStub.rest.repos.listCommitStatusesForRef) {
            const page = await githubStub.rest.repos.listCommitStatusesForRef(params);
            return page.data;
          }
          throw new Error(`unexpected paginate call: ${method}`);
        },
      };

      const sandbox = {
        console: { log() {} },
        core: { info() {} },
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
      process.stdout.write(JSON.stringify({ writes }));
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


def _run_pending_script(head_sha: str, statuses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            pytest.fail("node is required to execute agents-gate-pending github-script")
        pytest.skip("node is required to execute agents-gate-pending github-script")

    script = _extract_step_script(PENDING_WORKFLOW, STEP_NAME)
    workdir = Path(os.environ.get("PYTEST_CURRENT_TEST", "gate-pending"))
    workdir = REPO_ROOT / ".pytest_cache" / "gate-pending-runner"
    workdir.mkdir(parents=True, exist_ok=True)
    script_path = workdir / "step.js"
    runner_path = workdir / "runner.js"
    input_path = workdir / "input.json"
    script_path.write_text(script, encoding="utf-8")
    runner_path.write_text(RUNNER_JS, encoding="utf-8")
    input_path.write_text(
        json.dumps({"head_sha": head_sha, "statuses": statuses}),
        encoding="utf-8",
    )

    completed = subprocess.run(
        [node, str(runner_path), str(input_path), str(script_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    return list(payload["writes"])


def _gate_context_from_pending_script() -> str:
    script = _extract_step_script(PENDING_WORKFLOW, STEP_NAME)
    match = re.search(r"const GATE_CONTEXT = '([^']+)'", script)
    assert match, "pending workflow must declare GATE_CONTEXT"
    return match.group(1)


def _gate_context_from_gate_template() -> str:
    script = _extract_step_script(GATE_TEMPLATE, GATE_STATUS_STEP)
    match = re.search(r"context:\s*'([^']+)'", script)
    assert match, "Gate template must publish a commit-status context"
    return match.group(1)


def test_a_head_without_a_gate_run_shows_a_pending_gate() -> None:
    writes = _run_pending_script("a" * 40, [])
    assert len(writes) == 1
    assert writes[0]["state"] == "pending"
    assert writes[0]["context"] == "Gate / gate"
    assert writes[0]["description"] == "Gate has not reported yet"
    assert writes[0]["sha"] == "a" * 40

    for existing_state in ("success", "failure"):
        prior = [{"context": "Gate / gate", "state": existing_state, "description": "prior"}]
        writes = _run_pending_script("b" * 40, prior)
        assert writes == []


def test_gate_and_pending_status_use_one_context() -> None:
    assert _gate_context_from_pending_script() == _gate_context_from_gate_template()
