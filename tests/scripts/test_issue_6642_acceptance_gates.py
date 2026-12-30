"""Issue #6642 acceptance criteria must expose extractable deterministic gates."""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path

from scripts.issue_6642_acceptance import (
    EVALUATE_DISPATCH_GATE,
    ISSUE_6642_ACCEPTANCE_CRITERIA,
    ISSUE_6642_PR_ACCEPTANCE_CRITERIA,
    ISSUE_6642_TASK_TRACKING,
    LIVE_STREAK_OBSERVATION_GATE,
    STREAK_REGRESSION_GATE,
    SUMMARY_GATE_WAIT_GATE,
    TASK_CHECKBOX_LINK_GATE,
    _gate_command,
    all_documented_gates_pass,
    issue_body_with_keepalive_gates,
    pr_body_with_keepalive_gates,
    pr_body_with_reconciled_passing_gates,
)
from scripts.runner_lib.acceptance_gate import (
    Command,
    extract_commands,
    resolve_acceptance_markdown,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

ISSUE_6642_LEGACY_ACCEPTANCE_CRITERIA = """
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Run the **streak regression test for three Gate waits without an agent run**: complete one agent round that ticks a task, then go through three Gate waits with no agent run. Capture the streak line from the next agent prompt and record whether it shows the expected `0` or reproduces `Rounds without ticking a task: 4`. If it shows another value, record that value.
- [ ] Verify that each of the two separate PR checkboxes links to either a fix with a dedicated test that fails before and passes after the fix, or code or a test showing that the behavior tracked by that checkbox is not a defect.
"""


def test_issue_6642_acceptance_exposes_node_gates() -> None:
    assert extract_commands(ISSUE_6642_ACCEPTANCE_CRITERIA) == [
        Command(0, STREAK_REGRESSION_GATE),
        Command(1, LIVE_STREAK_OBSERVATION_GATE),
        Command(2, TASK_CHECKBOX_LINK_GATE),
        Command(3, SUMMARY_GATE_WAIT_GATE),
        Command(4, EVALUATE_DISPATCH_GATE),
    ]


def test_issue_6642_pr_acceptance_exposes_node_gates() -> None:
    assert extract_commands(ISSUE_6642_PR_ACCEPTANCE_CRITERIA) == [
        Command(0, STREAK_REGRESSION_GATE),
        Command(1, LIVE_STREAK_OBSERVATION_GATE),
        Command(2, TASK_CHECKBOX_LINK_GATE),
        Command(3, SUMMARY_GATE_WAIT_GATE),
        Command(4, EVALUATE_DISPATCH_GATE),
    ]


def test_issue_6642_patch_adds_task_tracking_and_gates() -> None:
    legacy = ISSUE_6642_LEGACY_ACCEPTANCE_CRITERIA + "\n### Tasks\n- [x] one\n"
    patched = pr_body_with_keepalive_gates(legacy)
    assert "codex #6460 streak findings" in patched
    assert extract_commands(patched) == extract_commands(ISSUE_6642_PR_ACCEPTANCE_CRITERIA)


def test_issue_6642_legacy_acceptance_yields_no_deterministic_gates() -> None:
    assert extract_commands(ISSUE_6642_LEGACY_ACCEPTANCE_CRITERIA) == []


def test_issue_6642_legacy_task_link_ac_maps_to_checkbox_gate() -> None:
    """Legacy 'two separate PR checkboxes' AC resolves to TASK_CHECKBOX_LINK_GATE."""
    resolved = resolve_acceptance_markdown(ISSUE_6642_LEGACY_ACCEPTANCE_CRITERIA, 6642)
    commands = extract_commands(resolved)
    assert commands[2].command == TASK_CHECKBOX_LINK_GATE
    gate_env = {**os.environ}
    gate_env.pop("PYTEST_ADDOPTS", None)
    completed = subprocess.run(
        shlex.split(_gate_command(TASK_CHECKBOX_LINK_GATE)),
        cwd=REPO_ROOT,
        shell=False,
        check=False,
        env=gate_env,
    )
    assert completed.returncode == 0


def test_issue_6642_legacy_acceptance_resolves_to_passing_regression_gates() -> None:
    """Legacy prose-only AC resolves to canonical gates; all documented commands pass."""
    resolved = resolve_acceptance_markdown(ISSUE_6642_LEGACY_ACCEPTANCE_CRITERIA, 6642)
    commands = extract_commands(resolved)
    assert len(commands) == 5
    assert commands == extract_commands(ISSUE_6642_PR_ACCEPTANCE_CRITERIA)
    gate_env = {**os.environ}
    gate_env.pop("PYTEST_ADDOPTS", None)
    for command in commands:
        completed = subprocess.run(
            shlex.split(_gate_command(command.command)),
            cwd=REPO_ROOT,
            shell=False,
            check=False,
            env=gate_env,
        )
        assert completed.returncode == 0, command.command


def test_issue_6642_documented_gate_commands_pass() -> None:
    for gate in (
        STREAK_REGRESSION_GATE,
        LIVE_STREAK_OBSERVATION_GATE,
        TASK_CHECKBOX_LINK_GATE,
        SUMMARY_GATE_WAIT_GATE,
        EVALUATE_DISPATCH_GATE,
    ):
        gate_env = {**os.environ}
        gate_env.pop("PYTEST_ADDOPTS", None)
        completed = subprocess.run(
            shlex.split(_gate_command(gate)),
            cwd=REPO_ROOT,
            shell=False,
            check=False,
            env=gate_env,
        )
        assert completed.returncode == 0, gate


def test_issue_6642_codex_task_checkboxes_link_to_fix_and_test() -> None:
    tracking = ISSUE_6642_TASK_TRACKING
    assert "210bc146e" in tracking
    assert "issue 6642 summary preserves streak on gate-pending" in tracking
    assert "issue 6642 evaluate does not pre-increment streak" in tracking
    assert tracking.count("deliberate-break:") == 2
    legacy_tasks = (
        "- [x] Test the streak increment on Gate waits with no agent run at "
        "`.github/scripts/keepalive_loop.js:5046`. Track it in a separate PR checkbox.\n"
        "- [x] Test the additional streak increment before dispatch at "
        "`.github/scripts/keepalive_loop.js:4158`. Track it in a separate PR checkbox.\n"
    )
    patched = pr_body_with_keepalive_gates(f"### Tasks\n{legacy_tasks}")
    assert "210bc146e" in patched
    assert patched.count("deliberate-break:") >= 2


def test_issue_6642_live_streak_observation_recorded() -> None:
    observation = REPO_ROOT / "agents" / "cursor-6642.md"
    text = observation.read_text(encoding="utf-8")
    assert "Rounds without ticking a task:" in text
    assert "three gate waits after a task tick" in text
    assert "keepalive iteration 12" in text
    assert "keepalive iteration 13" in text
    assert "Rounds without ticking a task: 0" in text
    assert "| 13 | **Rounds without ticking a task: 0** |" in text


def test_issue_6642_patch_issue_body_yields_gates() -> None:
    patched = issue_body_with_keepalive_gates("## Tasks\n- [x] Review streak\n")
    assert extract_commands(patched) == extract_commands(ISSUE_6642_ACCEPTANCE_CRITERIA)


def test_issue_6642_documented_gates_all_pass() -> None:
    assert all_documented_gates_pass()


def test_issue_6642_pr_body_reconciles_when_gates_pass() -> None:
    legacy_tasks = (
        "- [x] Test the streak increment on Gate waits with no agent run at "
        "`.github/scripts/keepalive_loop.js:5046`. Track it in a separate PR checkbox.\n"
        "- [x] Test the additional streak increment before dispatch at "
        "`.github/scripts/keepalive_loop.js:4158`. Track it in a separate PR checkbox.\n"
    )
    body = ISSUE_6642_LEGACY_ACCEPTANCE_CRITERIA + f"\n### Tasks\n{legacy_tasks}"
    reconciled = pr_body_with_reconciled_passing_gates(body, gates_pass=True)
    assert "210bc146e" in reconciled
    assert reconciled.count("deliberate-break:") >= 2
    acceptance = reconciled.split("### Acceptance Criteria", 1)[1].split("### Recently", 1)[0]
    assert "- [ ]" not in acceptance.split("### Tasks")[0]
    assert STREAK_REGRESSION_GATE in reconciled
