"""Issue #6642 acceptance criteria must expose extractable deterministic gates."""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from scripts import issue_6642_acceptance
from scripts.issue_6642_acceptance import (
    _DOCUMENTED_GATES,
    EVALUATE_DISPATCH_GATE,
    ISSUE_6642_ACCEPTANCE_CRITERIA,
    ISSUE_6642_PR_ACCEPTANCE_CRITERIA,
    ISSUE_6642_TASK_TRACKING,
    LIVE_STREAK_OBSERVATION_GATE,
    STREAK_REGRESSION_GATE,
    SUMMARY_GATE_WAIT_GATE,
    TASK_CHECKBOX_LINK_GATE,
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
_SELF_PYTEST_GATE_PREFIX = "pytest tests/scripts/test_issue_6642_acceptance_gates.py::"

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
    assert TASK_CHECKBOX_LINK_GATE in _DOCUMENTED_GATES
    assert callable(globals().get(TASK_CHECKBOX_LINK_GATE.removeprefix(_SELF_PYTEST_GATE_PREFIX)))


def test_issue_6642_legacy_acceptance_resolves_to_passing_regression_gates() -> None:
    """Legacy prose-only AC resolves to canonical gates matching _DOCUMENTED_GATES."""
    resolved = resolve_acceptance_markdown(ISSUE_6642_LEGACY_ACCEPTANCE_CRITERIA, 6642)
    commands = extract_commands(resolved)
    assert len(commands) == 5
    assert commands == extract_commands(ISSUE_6642_PR_ACCEPTANCE_CRITERIA)
    assert [command.command for command in commands] == list(_DOCUMENTED_GATES)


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


def _assert_documented_gates_pass(collected_test_names: set[str] | None = None) -> None:
    """Run external documented gates once without spawning pytest for same-file tests."""
    collected = collected_test_names or set()
    external_gates: list[str] = []
    for gate in issue_6642_acceptance._DOCUMENTED_GATES:
        if gate.startswith(_SELF_PYTEST_GATE_PREFIX):
            test_name = gate.removeprefix(_SELF_PYTEST_GATE_PREFIX)
            test_fn = globals().get(test_name)
            assert callable(
                test_fn
            ), f"Expected same-file pytest gate {test_name!r} to exist in {__name__}"
            if test_name not in collected:
                test_fn()
            continue
        external_gates.append(gate)
    result = all_documented_gates_pass(gates=tuple(external_gates))
    assert result, result.message


def test_issue_6642_documented_gates_all_pass(request: pytest.FixtureRequest) -> None:
    collected_names = {item.name for item in request.session.items}
    _assert_documented_gates_pass(collected_names)


def test_issue_6642_documented_gates_reports_false_command_and_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    replaced = ("false", *issue_6642_acceptance._DOCUMENTED_GATES[1:])
    monkeypatch.setattr(issue_6642_acceptance, "_DOCUMENTED_GATES", replaced)
    with pytest.raises(AssertionError) as exc_info:
        test_issue_6642_documented_gates_all_pass(request)
    message = str(exc_info.value)
    assert "false" in message
    assert "exit 1" in message


def test_issue_6642_all_documented_gates_pass_reports_output_tail() -> None:
    failing_command = (
        f"{shlex.quote(sys.executable)} -c "
        '"import sys; '
        "[print(f'line-{i}') for i in range(60)]; "
        "sys.stdout.flush(); "
        "print('final stderr marker', file=sys.stderr); "
        'sys.exit(7)"'
    )
    result = all_documented_gates_pass(gates=(failing_command,))
    assert not result
    assert result.passed is False
    assert len(result.failures) == 1
    failure = result.failures[0]
    assert failure.command == failing_command
    assert failure.exit_code == 7
    assert "final stderr marker" in failure.output_tail
    assert "line-59" in failure.output_tail
    assert "line-0" not in failure.output_tail
    assert failing_command in result.message
    assert "exit 7" in result.message
    assert "final stderr marker" in result.message


def test_issue_6642_documented_gates_runs_each_external_gate_once_without_nested_pytest(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    recorded_argvs: list[list[str]] = []

    def fake_run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded_argvs.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout="")

    monkeypatch.setattr(issue_6642_acceptance.subprocess, "run", fake_run)
    test_issue_6642_documented_gates_all_pass(request)
    expected_external = [
        gate
        for gate in issue_6642_acceptance._DOCUMENTED_GATES
        if not gate.startswith(_SELF_PYTEST_GATE_PREFIX)
    ]
    assert len(recorded_argvs) == len(expected_external) == 3
    assert all("pytest" not in argv for argv in recorded_argvs)
    assert recorded_argvs == [issue_6642_acceptance._gate_argv(gate) for gate in expected_external]


def test_issue_6642_pytest_gate_uses_active_interpreter_without_cacheprovider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_argvs: list[list[str]] = []

    def fake_run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded_argvs.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout="")

    monkeypatch.setattr(issue_6642_acceptance.subprocess, "run", fake_run)
    result = all_documented_gates_pass(gates=(TASK_CHECKBOX_LINK_GATE,))
    expected_argv = [
        sys.executable,
        "-m",
        "pytest",
        "-p",
        "no:cacheprovider",
        TASK_CHECKBOX_LINK_GATE.removeprefix("pytest "),
        "-m",
        "not slow",
    ]
    assert result
    assert issue_6642_acceptance._gate_argv(TASK_CHECKBOX_LINK_GATE) == expected_argv
    assert recorded_argvs == [expected_argv]


def test_issue_6642_all_documented_gates_pass_reports_launch_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(2, "No such file or directory", argv[0])

    monkeypatch.setattr(issue_6642_acceptance.subprocess, "run", fake_run)
    result = all_documented_gates_pass(gates=("missing-gate-tool --flag",))
    assert not result
    assert result.passed is False
    assert len(result.failures) == 1
    failure = result.failures[0]
    assert failure.command == "missing-gate-tool --flag"
    assert failure.exit_code == 127
    assert "No such file or directory" in failure.output_tail
    assert "missing-gate-tool" in failure.output_tail
    assert "missing-gate-tool --flag" in result.message
    assert "exit 127" in result.message


def test_issue_6642_all_documented_gates_pass_truncates_chars_and_marks_blank_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    long_output = "HEAD-MARKER-" + ("x" * 2500) + "-TAIL-MARKER"
    responses = iter(
        [
            subprocess.CompletedProcess(["noisy-gate"], 4, stdout=long_output),
            subprocess.CompletedProcess(["silent-gate"], 3, stdout="   \n\t\n"),
        ]
    )

    def fake_run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        return next(responses)

    monkeypatch.setattr(issue_6642_acceptance.subprocess, "run", fake_run)

    char_limited = all_documented_gates_pass(gates=("noisy-gate",))
    assert not char_limited
    assert len(char_limited.failures) == 1
    char_failure = char_limited.failures[0]
    assert char_failure.exit_code == 4
    assert len(char_failure.output_tail) == 2000
    assert char_failure.output_tail == long_output[-2000:]
    assert "HEAD-MARKER" not in char_failure.output_tail
    assert char_failure.output_tail.endswith("-TAIL-MARKER")
    assert "-TAIL-MARKER" in char_limited.message

    blank_result = all_documented_gates_pass(gates=("silent-gate",))
    assert not blank_result
    assert len(blank_result.failures) == 1
    blank_failure = blank_result.failures[0]
    assert blank_failure.exit_code == 3
    assert blank_failure.output_tail == "<no output>"
    assert "<no output>" in blank_result.message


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
