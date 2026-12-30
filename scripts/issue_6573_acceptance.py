"""Canonical keepalive acceptance criteria for Workflows #6573."""

from __future__ import annotations

import re

ISSUE_NUMBER = 6573
REPO = "stranske/Workflows"

_NOT_SLOW = '-m "not slow"'
_GATE_PENDING = "tests/workflows/test_gate_pending_status.py"

SEPARATION_GATE = (
    f"python -m pytest {_GATE_PENDING}::"
    "test_gate_pending_placeholder_is_a_separate_workflow_from_gate_followups "
    f"-q {_NOT_SLOW}"
)
PENDING_SCRIPT_GATE = (
    f"python -m pytest {_GATE_PENDING}::test_a_head_without_a_gate_run_shows_a_pending_gate "
    f"-q {_NOT_SLOW}"
)
DELIBERATE_BREAK_GATE = (
    f"python -m pytest {_GATE_PENDING}::"
    "test_deliberate_break_skipping_existing_gate_guard_writes_over_terminal "
    f"-q {_NOT_SLOW}"
)
CONTEXT_GATE = (
    f"python -m pytest {_GATE_PENDING}::test_gate_and_pending_status_use_one_context "
    f"-q {_NOT_SLOW}"
)
CLEARING_GATE = (
    f"python -m pytest {_GATE_PENDING}::test_gate_commit_status_overwrites_pending_placeholder_context "
    f"{_GATE_PENDING}::test_registered_fleet_gate_copies_include_report_commit_status_step "
    f"-q {_NOT_SLOW}"
)
ORCHESTRATOR_SYNC_GATE = (
    f"python -m pytest {_GATE_PENDING}::test_orchestrator_sync_receives_agents_gate_pending_workflow "
    f"-q {_NOT_SLOW}"
)

ISSUE_6573_ACCEPTANCE_CRITERIA = f"""
## Acceptance Criteria
- [ ] `{PENDING_SCRIPT_GATE}` passes: no status on the head yields one pending `Gate / gate`; existing success/failure is unchanged.
- [ ] `{DELIBERATE_BREAK_GATE}` passes: removing the existing-status guard would overwrite terminal Gate statuses again.
- [ ] `{CONTEXT_GATE}` passes: pending workflow and Gate template share one commit-status context.
- [ ] `{ORCHESTRATOR_SYNC_GATE}` passes: maint-68 sync delivers `agents-gate-pending.yml` to `stranske/Orchestrator`, so new PR heads can show pending `Gate / gate` before Gate starts.
- [ ] `{SEPARATION_GATE}` passes: placeholder is its own workflow, not agents-81 gate followups.
- [ ] `{CLEARING_GATE}` passes: Gate workflows publish `Report Gate commit status` on `Gate / gate`.
"""

ISSUE_6573_PR_ACCEPTANCE_CRITERIA = f"""
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `{PENDING_SCRIPT_GATE}` passes: no status on the head yields one pending `Gate / gate`; existing success/failure is unchanged.
- [ ] `{DELIBERATE_BREAK_GATE}` passes: removing the existing-status guard would overwrite terminal Gate statuses again.
- [ ] `{CONTEXT_GATE}` passes: pending workflow and Gate template share one commit-status context.
- [ ] `{ORCHESTRATOR_SYNC_GATE}` passes: maint-68 sync delivers `agents-gate-pending.yml` to `stranske/Orchestrator`, so new PR heads can show pending `Gate / gate` before Gate starts.
- [ ] `{SEPARATION_GATE}` passes: placeholder is its own workflow, not agents-81 gate followups.
- [ ] `{CLEARING_GATE}` passes: Gate workflows publish `Report Gate commit status` on `Gate / gate`.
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
    return _replace_section(body, "Acceptance Criteria", PR_ACCEPTANCE_CRITERIA_SECTION)
