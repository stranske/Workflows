"""Issue #6745 acceptance criteria expose extractable deterministic pytest gates.

Keepalive can tick acceptance when skip detection and break-file inference regressions
stay green via the named ``-k`` selectors in the PR acceptance criteria.
"""

from __future__ import annotations

import os
import runpy
import subprocess
from pathlib import Path

import pytest
import scripts.check_deliberate_break as deliberate_break
from scripts.runner_lib.acceptance_gate import Command, extract_commands

REPO_ROOT = Path(__file__).resolve().parents[2]

SKIPPED_ON_RUNNER_GATE = (
    "pytest tests/scripts/test_check_deliberate_break.py -k skipped_on_this_runner"
)
BREAK_FILE_OUTSIDE_REPO_GATE = (
    "pytest tests/scripts/test_check_deliberate_break.py -k break_file_outside_the_repository"
)

ISSUE_6745_PR_ACCEPTANCE_CRITERIA = f"""
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `{SKIPPED_ON_RUNNER_GATE}` passes: a test with `pytest.skip` gives the reason `test-skipped-on-this-runner`. With the exit code alone it fails.
- [ ] `{BREAK_FILE_OUTSIDE_REPO_GATE}` passes: criteria that name `/dev/null` before `src/example.py` give `src/example.py`.
"""


def test_issue_6745_pr_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6745_PR_ACCEPTANCE_CRITERIA) == [
        Command(0, SKIPPED_ON_RUNNER_GATE),
        Command(1, BREAK_FILE_OUTSIDE_REPO_GATE),
    ]


def test_issue_6745_skipped_on_runner_gate_passes() -> None:
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    completed = subprocess.run(
        SKIPPED_ON_RUNNER_GATE,
        cwd=REPO_ROOT,
        shell=True,
        check=False,
        env=gate_env,
    )
    assert completed.returncode == 0, SKIPPED_ON_RUNNER_GATE


def test_issue_6745_break_file_outside_repository_gate_passes() -> None:
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    completed = subprocess.run(
        BREAK_FILE_OUTSIDE_REPO_GATE,
        cwd=REPO_ROOT,
        shell=True,
        check=False,
        env=gate_env,
    )
    assert completed.returncode == 0, BREAK_FILE_OUTSIDE_REPO_GATE


@pytest.mark.parametrize(
    "helper",
    [
        vars(deliberate_break),
        runpy.run_path(
            str(REPO_ROOT / "templates/consumer-repo/scripts/check_deliberate_break.py")
        ),
    ],
    ids=["root", "template"],
)
@pytest.mark.parametrize(
    "command_field",
    [
        'command="node --test tests/proof.test.js"',
        "command=\"node --test 'tests/my proof.test.js' --name=it\\'s\"",
        "",
    ],
    ids=["custom", "custom-with-quoting", "default-pytest"],
)
def test_failure_marker_hint_keeps_a_custom_command(helper, command_field) -> None:
    spec = helper["parse_deliberate_break_spec"](
        "deliberate-break: test=tests/proof.test.js test-file=tests/proof.test.js "
        f"break-file=src/proof.js {command_field}"
    )
    assert spec is not None

    hint = helper["_format_marker_hint"](spec)

    assert helper["parse_deliberate_break_spec"](hint) == spec
    assert (" command=" in hint) is bool(command_field)
