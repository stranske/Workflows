from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / ".github/scripts/repeated_failure_alert.js"
ISSUE_FORMAT = REPO / ".github/scripts/issue_format.py"

WATCHED = (
    "Merge Sync PRs",
    "Maint 52 Sync Dev Versions",
)


def _node_eval(script: str) -> str:
    env = {**os.environ}
    install = Path("/tmp/wf6438-nm/node_modules")
    if install.is_dir():
        env["NODE_PATH"] = str(install.parent / "node_modules")
    proc = subprocess.run(
        ["node", "-e", script],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc.stdout


def _sample_failures() -> list[dict]:
    return [
        {
            "id": 1,
            "conclusion": "failure",
            "head_branch": "main",
            "created_at": "2026-12-01T00:00:00Z",
            "html_url": "https://github.com/stranske/Workflows/actions/runs/1",
        },
        {
            "id": 2,
            "conclusion": "failure",
            "head_branch": "main",
            "created_at": "2026-12-01T01:00:00Z",
            "html_url": "https://github.com/stranske/Workflows/actions/runs/2",
        },
        {
            "id": 3,
            "conclusion": "failure",
            "head_branch": "main",
            "created_at": "2026-12-01T02:00:00Z",
            "html_url": "https://github.com/stranske/Workflows/actions/runs/3",
        },
    ]


def _compose_body(workflow_name: str) -> str:
    failures = json.dumps(_sample_failures())
    out = _node_eval(
        f"""
const mod = require({json.dumps(str(SCRIPT))});
const cfg = mod.WATCHED_WORKFLOWS[{json.dumps(workflow_name)}];
const body = mod.composeIssueBody({{
  config: cfg,
  workflowName: {json.dumps(workflow_name)},
  failuresOldestFirst: {failures},
}});
process.stdout.write(body);
""",
    )
    return out


def _issue_title(workflow_name: str) -> str:
    return _node_eval(
        f"""
const mod = require({json.dumps(str(SCRIPT))});
process.stdout.write(mod.issueTitle({json.dumps(workflow_name)}));
""",
    ).strip()


def _validate_issue_format(body: str, tmp_path: Path) -> None:
    body_path = tmp_path / ".tmp-issue-body.md"
    body_path.write_text(body, encoding="utf-8")
    subprocess.run(
        [sys.executable, str(ISSUE_FORMAT), str(body_path)],
        cwd=REPO,
        check=True,
    )


@pytest.mark.parametrize("workflow_name", WATCHED)
def test_created_alert_issue_matches_agent_format(workflow_name: str, tmp_path: Path) -> None:
    body = _compose_body(workflow_name)
    title = _issue_title(workflow_name)
    assert not title.startswith("Sync")
    for heading in ("## Why", "## Tasks", "## Acceptance Criteria", "## Non-Goals"):
        assert heading in body
    _validate_issue_format(body, tmp_path)


def test_validate_issue_format_does_not_write_repo_root(tmp_path: Path) -> None:
    root_artifact = REPO / ".tmp-issue-body.md"
    assert not root_artifact.exists()
    _validate_issue_format(_compose_body(WATCHED[0]), tmp_path)
    assert not root_artifact.exists()


def test_create_issue_labels_are_priority_high_only() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    create_chunks = text.split("octokit.rest.issues.create")
    assert len(create_chunks) >= 2
    for chunk in create_chunks[1:]:
        label_slice = chunk.split("}", 1)[0]
        if "labels:" not in label_slice:
            continue
        assert "priority:high" in label_slice
        assert "automated" not in label_slice


def test_update_preserves_ticked_tasks_and_extra_labels() -> None:
    failures = json.dumps(_sample_failures())
    updated = _node_eval(
        f"""
const mod = require({json.dumps(str(SCRIPT))});
const workflowName = 'Merge Sync PRs';
const cfg = mod.WATCHED_WORKFLOWS[workflowName];
const original = mod.composeIssueBody({{
  config: cfg,
  workflowName,
  failuresOldestFirst: {failures},
}});
const body = original.replace('- [ ] Read the log', '- [x] Read the log');
const replaced = mod.replaceStreakSection(
  body,
  {failures}.concat([{{
    id: 4,
    conclusion: 'failure',
    head_branch: 'main',
    created_at: '2026-12-01T03:00:00Z',
    html_url: 'https://github.com/stranske/Workflows/actions/runs/4',
  }}]),
);
process.stdout.write(JSON.stringify({{ body: replaced, hasTick: replaced.includes('- [x] Read the log'), hasMarker: replaced.includes(cfg.marker) }}));
""",
    )
    payload = json.loads(updated)
    assert payload["hasTick"]
    assert payload["hasMarker"]
    assert "Failures in a row:** 4" in payload["body"]


def test_maint52_alert_issue_targets_python_pytest_suite(tmp_path: Path) -> None:
    workflow_name = "Maint 52 Sync Dev Versions"
    body = _compose_body(workflow_name)
    assert "tests/scripts/" in body
    assert "pytest" in body
    assert "test_sync_dev_dependencies.py" in body
    assert ".github/scripts/__tests__/" not in body
    assert "node --test" not in body
    _validate_issue_format(body, tmp_path)


def test_github_token_refusal_node_case_passes() -> None:
    node_test = REPO / ".github/scripts/__tests__/repeated-failure-alert.test.js"
    env = {**os.environ}
    node_modules = Path("/tmp/wf6438-nm/node_modules")
    if node_modules.is_dir():
        env["NODE_PATH"] = str(node_modules)
    proc = subprocess.run(
        ["node", "--test", str(node_test), "--test-name-pattern", "403"],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
