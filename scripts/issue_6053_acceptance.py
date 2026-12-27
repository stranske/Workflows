"""Canonical keepalive acceptance criteria for Workflows #6053.

Issue and PR bodies must use ``pytest`` commands in backticks so
``acceptance_gate.extract_commands`` can run deterministic gates.
"""

from __future__ import annotations

import re

ISSUE_NUMBER = 6053
REPO = "stranske/Workflows"

ACCEPTANCE_CRITERIA_SECTION = """## Acceptance Criteria

- [ ] `pytest tests/scripts/test_no_single_issue_gate_scripts.py::test_no_script_is_named_for_one_pull_request` passes: no file under `scripts/` matches `*_named_gate.py` with a digit or `issue_<number>_*_clearance.py`.
- [ ] `pytest tests/scripts/test_no_single_issue_gate_scripts.py::test_deliberate_break_restore_numbered_named_gate_is_forbidden` covers deliberate break: restoring a numbered `*_named_gate.py` is rejected.
- [ ] `pytest tests/scripts/test_no_single_issue_gate_scripts.py::test_deliberate_break_restore_issue_clearance_is_forbidden` covers deliberate break: restoring `issue_<number>_*_clearance.py` is rejected.
"""

COMPLETED_TASKS_SECTION = """## Tasks

- [x] Confirm with `git grep` that no workflow, manifest entry or consumer file names the scripts, then delete `scripts/dl240_named_gate.py`, `scripts/tp2098_named_gate.py`, `scripts/cr1309_named_gate.py`, `scripts/dr196_named_gate.py`, the four clearance files, `scripts/maint68_post_5850_gate.py` and their tests.
- [x] If the check is still wanted, keep one script `scripts/sync_pr_named_gate.py` that takes the repository, PR and test names as arguments.
- [x] Update the lists in `tests/test_consumer_sync_ruff_naming.py` and `tests/test_backplane_conformance_python.py`.
"""

PR_ACCEPTANCE_CRITERIA_SECTION = """### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `pytest tests/scripts/test_no_single_issue_gate_scripts.py::test_no_script_is_named_for_one_pull_request` passes: no file under `scripts/` matches `*_named_gate.py` with a digit or `issue_<number>_*_clearance.py`.
- [ ] `pytest tests/scripts/test_no_single_issue_gate_scripts.py::test_deliberate_break_restore_numbered_named_gate_is_forbidden` covers deliberate break: restoring a numbered `*_named_gate.py` is rejected.
- [ ] `pytest tests/scripts/test_no_single_issue_gate_scripts.py::test_deliberate_break_restore_issue_clearance_is_forbidden` covers deliberate break: restoring `issue_<number>_*_clearance.py` is rejected.
"""


def _replace_section(body: str, heading_prefix: str, replacement: str) -> str:
    """Replace a `## Heading` section up to the next `##` heading of the same or higher level."""
    lines = body.splitlines()
    heading_re = re.compile(rf"^(#{{1,6}})\s+{heading_prefix}\s*$", re.IGNORECASE)
    out: list[str] = []
    index = 0
    while index < len(lines):
        match = heading_re.match(lines[index])
        if not match:
            out.append(lines[index])
            index += 1
            continue
        level = len(match.group(1))
        index += 1
        while index < len(lines):
            next_heading = re.match(r"^(#{1,6})\s+", lines[index])
            if next_heading and len(next_heading.group(1)) <= level:
                break
            index += 1
        out.extend(replacement.rstrip().splitlines())
        out.append("")
    if not out:
        return replacement.strip() + "\n\n" + body.strip() + "\n"
    return "\n".join(out).rstrip() + "\n"


def issue_body_with_keepalive_gates(body: str) -> str:
    """Return issue body with completed tasks and pytest-backed acceptance criteria."""
    updated = _replace_section(body, "Tasks", COMPLETED_TASKS_SECTION.strip())
    return _replace_section(updated, "Acceptance Criteria", ACCEPTANCE_CRITERIA_SECTION.strip())


def pr_body_with_keepalive_gates(body: str) -> str:
    """Return PR body with pytest-backed ``### Acceptance Criteria`` checkboxes."""
    return _replace_section(body, "Acceptance Criteria", PR_ACCEPTANCE_CRITERIA_SECTION.strip())
