"""Canonical keepalive acceptance criteria for Workflows #6642."""

from __future__ import annotations

import re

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

ISSUE_6642_TASK_TRACKING = """
### Tasks (codex #6460 streak findings)

- [x] Gate-wait increment at ``keepalive_loop.js`` summary recalculation (``~5046``): fixed in ``210bc146e``; regression gate ``issue 6642 summary preserves streak on gate-pending``.
- [x] Evaluate pre-increment before dispatch (``~4158``): fixed in ``210bc146e``; regression gate ``issue 6642 evaluate does not pre-increment streak``.
"""

ISSUE_6642_ACCEPTANCE_CRITERIA = f"""
## Acceptance Criteria

- [ ] `{STREAK_REGRESSION_GATE}` passes: one agent round ticks a task, three Gate waits without an agent run, then the next dispatch prompt shows ``Rounds without ticking a task: 0`` (not ``4``).
- [ ] `{SUMMARY_GATE_WAIT_GATE}` passes: summary recalculation does not increment ``rounds_without_task_completion`` on ``gate-pending``. <!-- deliberate-break: test=.github/scripts/__tests__/keepalive-loop.test.js::issue 6642 summary preserves streak on gate-pending test-file=.github/scripts/__tests__/keepalive-loop.test.js break-file=.github/scripts/keepalive_loop.js -->
- [ ] `{EVALUATE_DISPATCH_GATE}` passes: evaluate surfaces the persisted streak without pre-increment on dispatch. <!-- deliberate-break: test=.github/scripts/__tests__/keepalive-loop.test.js::issue 6642 evaluate does not pre-increment streak test-file=.github/scripts/__tests__/keepalive-loop.test.js break-file=.github/scripts/keepalive_loop.js -->
"""

ISSUE_6642_PR_ACCEPTANCE_CRITERIA = f"""
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `{STREAK_REGRESSION_GATE}` passes: one agent round ticks a task, three Gate waits without an agent run, then the next dispatch prompt shows ``Rounds without ticking a task: 0`` (not ``4``).
- [ ] `{SUMMARY_GATE_WAIT_GATE}` passes: summary recalculation does not increment ``rounds_without_task_completion`` on ``gate-pending``. <!-- deliberate-break: test=.github/scripts/__tests__/keepalive-loop.test.js::issue 6642 summary preserves streak on gate-pending test-file=.github/scripts/__tests__/keepalive-loop.test.js break-file=.github/scripts/keepalive_loop.js -->
- [ ] `{EVALUATE_DISPATCH_GATE}` passes: evaluate surfaces the persisted streak without pre-increment on dispatch. <!-- deliberate-break: test=.github/scripts/__tests__/keepalive-loop.test.js::issue 6642 evaluate does not pre-increment streak test-file=.github/scripts/__tests__/keepalive-loop.test.js break-file=.github/scripts/keepalive_loop.js -->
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


def issue_body_with_keepalive_gates(body: str) -> str:
    patched = _replace_section(body, "Acceptance Criteria", ACCEPTANCE_CRITERIA_SECTION)
    if "codex #6460 streak findings" not in patched:
        patched = patched.rstrip() + "\n\n" + ISSUE_6642_TASK_TRACKING.strip() + "\n"
    return patched


def pr_body_with_keepalive_gates(body: str) -> str:
    patched = _replace_section(
        body,
        "Acceptance Criteria",
        PR_ACCEPTANCE_CRITERIA_SECTION,
        stop_at_markers=("### Recently Attempted Tasks",),
    )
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
