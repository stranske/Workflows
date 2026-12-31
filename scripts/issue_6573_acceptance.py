"""Canonical keepalive acceptance criteria for Workflows #6573."""

from __future__ import annotations

import re

ISSUE_NUMBER = 6573
REPO = "stranske/Workflows"

_ISSUE_6573_GATE_ADDOPTS = '-m "not slow"'
_TEST_FILE = "tests/workflows/test_gate_pending_status.py"
_PENDING_WORKFLOW = "templates/consumer-repo/.github/workflows/agents-gate-pending.yml"

NAMED_GATE = (
    f"pytest {_TEST_FILE}::test_a_head_without_a_gate_run_shows_a_pending_gate "
    f"{_ISSUE_6573_GATE_ADDOPTS}"
)
DELIBERATE_BREAK_GATE = (
    f"pytest {_TEST_FILE}::test_deliberate_break_without_absent_status_guard_fails_named_gate "
    f"{_ISSUE_6573_GATE_ADDOPTS}"
)
CONTEXT_GATE = (
    f"pytest {_TEST_FILE}::test_gate_and_pending_status_use_one_context "
    f"{_ISSUE_6573_GATE_ADDOPTS}"
)
ORCHESTRATOR_SYNC_GATE = (
    f"pytest {_TEST_FILE}::test_orchestrator_sync_receives_agents_gate_pending_workflow "
    f"{_ISSUE_6573_GATE_ADDOPTS}"
)

_DELIBERATE_BREAK_MARKER = (
    "deliberate-break: "
    f"test={_TEST_FILE}::test_a_head_without_a_gate_run_shows_a_pending_gate "
    f"test-file={_TEST_FILE} break-file={_PENDING_WORKFLOW}"
)

ISSUE_6573_ACCEPTANCE_CRITERIA = f"""
## Acceptance Criteria

- [ ] `{NAMED_GATE}` passes: no status on the head gives one ``pending`` with context ``Gate / gate``; an existing ``success`` or ``failure`` is left alone.
- [ ] `{DELIBERATE_BREAK_GATE}` deliberate-break proof: removing the absent-status guard fails the named test. <!-- {_DELIBERATE_BREAK_MARKER} -->
- [ ] `{CONTEXT_GATE}` passes: the pending workflow uses the same commit-status context as the Gate template.
- [ ] `{ORCHESTRATOR_SYNC_GATE}` passes: Orchestrator sync manifest includes ``agents-gate-pending.yml`` (live PR pending status is verified after fleet sync).
"""

ISSUE_6573_PR_ACCEPTANCE_CRITERIA = f"""
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `{NAMED_GATE}` passes: no status on the head gives one ``pending`` with context ``Gate / gate``; an existing ``success`` or ``failure`` is left alone.
- [ ] `{DELIBERATE_BREAK_GATE}` deliberate-break proof: removing the absent-status guard fails the named test. <!-- {_DELIBERATE_BREAK_MARKER} -->
- [ ] `{CONTEXT_GATE}` passes: the pending workflow uses the same commit-status context as the Gate template.
- [ ] `{ORCHESTRATOR_SYNC_GATE}` passes: Orchestrator sync manifest includes ``agents-gate-pending.yml`` (live PR pending status is verified after fleet sync).
"""

ACCEPTANCE_CRITERIA_SECTION = ISSUE_6573_ACCEPTANCE_CRITERIA.strip()
PR_ACCEPTANCE_CRITERIA_SECTION = ISSUE_6573_PR_ACCEPTANCE_CRITERIA.strip()


def _replace_section(
    body: str,
    heading_prefix: str,
    replacement: str,
    *,
    stop_at_markers: tuple[str, ...] = (),
) -> str:
    """Replace a ``## Heading`` section up to the next heading of the same or higher level."""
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
    """Return issue body with pytest-backed acceptance criteria."""
    return _replace_section(body, "Acceptance Criteria", ACCEPTANCE_CRITERIA_SECTION)


def pr_body_with_keepalive_gates(body: str) -> str:
    """Return PR body with pytest-backed acceptance criteria."""
    return _replace_section(
        body,
        "Acceptance Criteria",
        PR_ACCEPTANCE_CRITERIA_SECTION,
        stop_at_markers=("### Recently Attempted Tasks",),
    )
