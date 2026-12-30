"""Canonical keepalive acceptance criteria for Workflows #6642."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

ISSUE_NUMBER = 6642
REPO = "stranske/Workflows"

_KEEPALIVE_LOOP_TEST = ".github/scripts/__tests__/keepalive-loop.test.js"

STREAK_REGRESSION_GATE = (
    "node --test --test-name-pattern='three gate waits after a task tick' "
    f"{_KEEPALIVE_LOOP_TEST}"
)
SUMMARY_GATE_WAIT_GATE = (
    "node --test --test-name-pattern='issue 6642 summary preserves streak on gate-pending' "
    f"{_KEEPALIVE_LOOP_TEST}"
)
EVALUATE_DISPATCH_GATE = (
    "node --test --test-name-pattern='issue 6642 evaluate does not pre-increment streak' "
    f"{_KEEPALIVE_LOOP_TEST}"
)
_STREAK_FIX_COMMIT = "210bc146e"
_BREAK_FILE = ".github/scripts/keepalive_loop.js"


def _deliberate_break_marker(*, test_node_id: str, node_command: str) -> str:
    return (
        f"deliberate-break: test='{test_node_id}' "
        f"test-file={_KEEPALIVE_LOOP_TEST} break-file={_BREAK_FILE} "
        f"command='{node_command}'"
    )


_STREAK_TEST_NODE = (
    f"{_KEEPALIVE_LOOP_TEST}::three gate waits after a task tick "
    "do not inflate the next agent prompt streak"
)
_STREAK_DELIBERATE_BREAK = _deliberate_break_marker(
    test_node_id=_STREAK_TEST_NODE,
    node_command=(
        'node --test --test-name-pattern="three gate waits after a task tick" '
        f"{_KEEPALIVE_LOOP_TEST}"
    ),
)
_SUMMARY_DELIBERATE_BREAK = _deliberate_break_marker(
    test_node_id=f"{_KEEPALIVE_LOOP_TEST}::issue 6642 summary preserves streak on gate-pending",
    node_command=(
        'node --test --test-name-pattern="issue 6642 summary preserves streak on gate-pending" '
        f"{_KEEPALIVE_LOOP_TEST}"
    ),
)
_EVALUATE_DELIBERATE_BREAK = _deliberate_break_marker(
    test_node_id=f"{_KEEPALIVE_LOOP_TEST}::issue 6642 evaluate does not pre-increment streak",
    node_command=(
        'node --test --test-name-pattern="issue 6642 evaluate does not pre-increment streak" '
        f"{_KEEPALIVE_LOOP_TEST}"
    ),
)
_PYTEST_GATE_ADDOPTS = "-m not slow"
TASK_CHECKBOX_LINK_GATE = (
    "pytest tests/scripts/test_issue_6642_acceptance_gates.py::"
    "test_issue_6642_codex_task_checkboxes_link_to_fix_and_test"
)
LIVE_STREAK_OBSERVATION_GATE = (
    "pytest tests/scripts/test_issue_6642_acceptance_gates.py::"
    "test_issue_6642_live_streak_observation_recorded"
)

ISSUE_6642_TASK_TRACKING = f"""
### Tasks (codex #6460 streak findings)

- [x] Gate-wait increment at ``keepalive_loop.js`` summary recalculation (``~5046``): fixed in ``{_STREAK_FIX_COMMIT}``; regression gate ``issue 6642 summary preserves streak on gate-pending``. <!-- {_SUMMARY_DELIBERATE_BREAK} -->
- [x] Evaluate pre-increment before dispatch (``~4158``): fixed in ``{_STREAK_FIX_COMMIT}``; regression gate ``issue 6642 evaluate does not pre-increment streak``. <!-- {_EVALUATE_DELIBERATE_BREAK} -->
"""

_GATE_WAIT_TASK_RE = re.compile(
    r"^- \[x\] Test the streak increment on Gate waits with no agent run at.*5046.*$",
    re.MULTILINE,
)
_DISPATCH_TASK_RE = re.compile(
    r"^- \[x\] Test the additional streak increment before dispatch at.*4158.*$",
    re.MULTILINE,
)
_PATCHED_GATE_WAIT_TASK = (
    "- [x] Test the streak increment on Gate waits with no agent run at "
    "``.github/scripts/keepalive_loop.js:5046``: fixed in "
    f"``{_STREAK_FIX_COMMIT}``; regression gate ``issue 6642 summary preserves streak on gate-pending``. "
    f"<!-- {_SUMMARY_DELIBERATE_BREAK} -->"
)
_PATCHED_DISPATCH_TASK = (
    "- [x] Test the additional streak increment before dispatch at "
    "``.github/scripts/keepalive_loop.js:4158``: fixed in "
    f"``{_STREAK_FIX_COMMIT}``; regression gate ``issue 6642 evaluate does not pre-increment streak``. "
    f"<!-- {_EVALUATE_DELIBERATE_BREAK} -->"
)

ISSUE_6642_ACCEPTANCE_CRITERIA = f"""
## Acceptance Criteria

- [ ] `{STREAK_REGRESSION_GATE}` passes: one agent round ticks a task, three Gate waits without an agent run, then the next dispatch prompt shows ``Rounds without ticking a task: 0`` (not ``4``). <!-- {_STREAK_DELIBERATE_BREAK} -->
- [ ] `{LIVE_STREAK_OBSERVATION_GATE}` passes (with ``PYTEST_ADDOPTS={_PYTEST_GATE_ADDOPTS}``): ``agents/cursor-6642.md`` records the live keepalive prompt streak line after this PR's agent rounds (automated regression covers the controlled three-Gate-wait protocol).
- [ ] `{TASK_CHECKBOX_LINK_GATE}` passes (with ``PYTEST_ADDOPTS={_PYTEST_GATE_ADDOPTS}``): each codex #6460 task checkbox links to fix ``{_STREAK_FIX_COMMIT}`` and a dedicated regression gate.
- [ ] `{SUMMARY_GATE_WAIT_GATE}` passes: summary recalculation does not increment ``rounds_without_task_completion`` on ``gate-pending``. <!-- {_SUMMARY_DELIBERATE_BREAK} -->
- [ ] `{EVALUATE_DISPATCH_GATE}` passes: evaluate surfaces the persisted streak without pre-increment on dispatch. <!-- {_EVALUATE_DELIBERATE_BREAK} -->
"""

ISSUE_6642_PR_ACCEPTANCE_CRITERIA = f"""
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `{STREAK_REGRESSION_GATE}` passes: one agent round ticks a task, three Gate waits without an agent run, then the next dispatch prompt shows ``Rounds without ticking a task: 0`` (not ``4``). <!-- {_STREAK_DELIBERATE_BREAK} -->
- [ ] `{LIVE_STREAK_OBSERVATION_GATE}` passes (with ``PYTEST_ADDOPTS={_PYTEST_GATE_ADDOPTS}``): ``agents/cursor-6642.md`` records the live keepalive prompt streak line after this PR's agent rounds (automated regression covers the controlled three-Gate-wait protocol).
- [ ] `{TASK_CHECKBOX_LINK_GATE}` passes (with ``PYTEST_ADDOPTS={_PYTEST_GATE_ADDOPTS}``): each codex #6460 task checkbox links to fix ``{_STREAK_FIX_COMMIT}`` and a dedicated regression gate.
- [ ] `{SUMMARY_GATE_WAIT_GATE}` passes: summary recalculation does not increment ``rounds_without_task_completion`` on ``gate-pending``. <!-- {_SUMMARY_DELIBERATE_BREAK} -->
- [ ] `{EVALUATE_DISPATCH_GATE}` passes: evaluate surfaces the persisted streak without pre-increment on dispatch. <!-- {_EVALUATE_DELIBERATE_BREAK} -->
"""

ACCEPTANCE_CRITERIA_SECTION = ISSUE_6642_ACCEPTANCE_CRITERIA.strip()
PR_ACCEPTANCE_CRITERIA_SECTION = ISSUE_6642_PR_ACCEPTANCE_CRITERIA.strip()


def _replace_section(
    body: str,
    heading_prefix: str,
    replacement: str,
    *,
    stop_at_markers: tuple[str, ...] = (),
) -> str:
    lines = body.splitlines()
    heading_re = re.compile(rf"^(#{{1,6}})\s+{heading_prefix}\s*$", re.IGNORECASE)
    out: list[str] = []
    index = 0
    heading_matched = False
    while index < len(lines):
        match = heading_re.match(lines[index])
        if not match:
            out.append(lines[index])
            index += 1
            continue
        heading_matched = True
        level = len(match.group(1))
        index += 1
        while index < len(lines):
            if stop_at_markers and any(marker in lines[index] for marker in stop_at_markers):
                break
            next_heading = re.match(r"^(#{1,6})\s+", lines[index])
            if next_heading and len(next_heading.group(1)) <= level:
                break
            index += 1
        out.extend(replacement.rstrip().splitlines())
        out.append("")
    if not heading_matched:
        return body.rstrip() + "\n\n" + replacement.strip() + "\n"
    if not out:
        return replacement.strip() + "\n\n" + body.strip() + "\n"
    return "\n".join(out).rstrip() + "\n"


_CODEX_TASK_SECTION_RE = re.compile(
    r"(?ms)^#{3,4} Tasks \(codex #6460 streak findings\)\s*\n.*?(?=^#{1,4} |\Z)"
)


def _refresh_codex_task_tracking(body: str) -> str:
    if not _CODEX_TASK_SECTION_RE.search(body):
        return body
    return _CODEX_TASK_SECTION_RE.sub(ISSUE_6642_TASK_TRACKING.strip() + "\n\n", body, count=1)


_PR_BODY_START_RE = re.compile(
    r"^(### Keepalive|<!-- meta:issue|<!-- pr-preamble|## Automated Status)"
)


def _strip_leading_test_runner_output(body: str) -> str:
    """Remove gate subprocess noise prepended to a PR body by a polluted patch pipe."""
    lines = body.splitlines()
    for index, line in enumerate(lines):
        if _PR_BODY_START_RE.match(line):
            suffix = "\n" if body.endswith("\n") else ""
            return "\n".join(lines[index:]) + suffix
    return body


def issue_body_with_keepalive_gates(body: str) -> str:
    patched = _replace_section(body, "Acceptance Criteria", ACCEPTANCE_CRITERIA_SECTION)
    patched = _refresh_codex_task_tracking(patched)
    if "codex #6460 streak findings" not in patched:
        patched = patched.rstrip() + "\n\n" + ISSUE_6642_TASK_TRACKING.strip() + "\n"
    return patched


def _patch_linked_pr_task_checkboxes(body: str) -> str:
    patched = _GATE_WAIT_TASK_RE.sub(_PATCHED_GATE_WAIT_TASK, body)
    return _DISPATCH_TASK_RE.sub(_PATCHED_DISPATCH_TASK, patched)


def pr_body_with_keepalive_gates(body: str) -> str:
    body = _strip_leading_test_runner_output(body)
    patched = _replace_section(
        body,
        "Acceptance Criteria",
        PR_ACCEPTANCE_CRITERIA_SECTION,
        stop_at_markers=("### Recently Attempted Tasks",),
    )
    patched = _patch_linked_pr_task_checkboxes(patched)
    patched = _refresh_codex_task_tracking(patched)
    if "codex #6460 streak findings" not in patched:
        marker = "### Tasks"
        if marker in patched:
            patched = patched.replace(
                marker,
                ISSUE_6642_TASK_TRACKING.strip() + "\n\n" + marker,
                1,
            )
        else:
            patched = patched.rstrip() + "\n\n" + ISSUE_6642_TASK_TRACKING.strip() + "\n"
    return patched


_CHECKBOX_LINE_RE = re.compile(r"^(- \[[ xX]\]) ")
_LEGACY_STREAK_AC_MARKER = "streak regression test for three Gate waits"
_LEGACY_TASK_LINK_AC_MARKER = "two separate PR checkboxes links"

_DOCUMENTED_GATES = (
    STREAK_REGRESSION_GATE,
    LIVE_STREAK_OBSERVATION_GATE,
    TASK_CHECKBOX_LINK_GATE,
    SUMMARY_GATE_WAIT_GATE,
    EVALUATE_DISPATCH_GATE,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_OUTPUT_TAIL_LINES = 40
_OUTPUT_TAIL_CHARS = 2000


@dataclass(frozen=True)
class GateFailure:
    """Details captured when a canonical #6642 acceptance gate command fails."""

    command: str
    exit_code: int
    output_tail: str

    def format(self) -> str:
        return (
            f"Documented gate failed (exit {self.exit_code}): {self.command}\n"
            f"{self.output_tail}"
        )


@dataclass(frozen=True)
class GateCheckResult:
    """Boolean-compatible result of running canonical #6642 acceptance gates."""

    passed: bool
    failures: tuple[GateFailure, ...] = ()

    def __bool__(self) -> bool:
        return self.passed

    @property
    def message(self) -> str:
        if self.passed:
            return ""
        return "\n\n".join(failure.format() for failure in self.failures)

    def __str__(self) -> str:
        return self.message


def _tail_output(
    output: str,
    *,
    max_lines: int = _OUTPUT_TAIL_LINES,
    max_chars: int = _OUTPUT_TAIL_CHARS,
) -> str:
    stripped = output.strip()
    if not stripped:
        return "<no output>"
    tail = "\n".join(stripped.splitlines()[-max_lines:])
    if len(tail) > max_chars:
        tail = tail[-max_chars:]
    return tail


def _set_checkbox(line: str, checked: bool) -> str:
    match = _CHECKBOX_LINE_RE.match(line)
    if not match:
        return line
    prefix = "- [x] " if checked else "- [ ] "
    return prefix + line[match.end() :]


def _gate_command(gate: str) -> str:
    """Return a shell command for ``gate``, adding pytest markers without PYTEST_ADDOPTS."""
    if gate.startswith("pytest "):
        return f'{gate} -m "not slow"'
    return gate


def _gate_argv(gate: str) -> list[str]:
    argv = shlex.split(_gate_command(gate))
    if argv and argv[0] == "pytest":
        return [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *argv[1:]]
    return argv


def all_documented_gates_pass(
    env: dict[str, str] | None = None,
    *,
    gates: Sequence[str] | None = None,
) -> GateCheckResult:
    """Run canonical #6642 acceptance gate commands and report any failure details."""
    gate_env = {**os.environ, **(env or {})}
    gate_env.pop("PYTEST_ADDOPTS", None)
    selected_gates = _DOCUMENTED_GATES if gates is None else gates
    for gate in selected_gates:
        try:
            completed = subprocess.run(
                _gate_argv(gate),
                cwd=_REPO_ROOT,
                shell=False,
                check=False,
                env=gate_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
            )
        except OSError as exc:
            return GateCheckResult(
                passed=False,
                failures=(
                    GateFailure(
                        command=gate,
                        exit_code=127,
                        output_tail=_tail_output(str(exc)),
                    ),
                ),
            )
        if completed.returncode != 0:
            return GateCheckResult(
                passed=False,
                failures=(
                    GateFailure(
                        command=gate,
                        exit_code=completed.returncode,
                        output_tail=_tail_output(completed.stdout or ""),
                    ),
                ),
            )
    return GateCheckResult(passed=True)


def pr_body_with_reconciled_passing_gates(body: str, *, gates_pass: bool | None = None) -> str:
    """Patch PR prose to canonical gates and check acceptance when all gates pass."""
    patched = pr_body_with_keepalive_gates(body)
    if gates_pass is None:
        gates_pass = bool(all_documented_gates_pass())
    if not gates_pass:
        return patched
    updated: list[str] = []
    for line in patched.splitlines():
        if _CHECKBOX_LINE_RE.match(line) and (
            "`" in line or _LEGACY_STREAK_AC_MARKER in line or _LEGACY_TASK_LINK_AC_MARKER in line
        ):
            updated.append(_set_checkbox(line, True))
        else:
            updated.append(line)
    suffix = "\n" if body.endswith("\n") else ""
    return "\n".join(updated) + suffix
