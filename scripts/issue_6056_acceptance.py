"""Canonical keepalive acceptance criteria for Workflows #6056.

Issue and PR bodies must use ``pytest`` commands in backticks so
``acceptance_gate.extract_commands`` can run deterministic gates.
"""

from __future__ import annotations

import re

ISSUE_NUMBER = 6056
REPO = "stranske/Workflows"

ACCEPTANCE_CRITERIA_SECTION = """## Acceptance Criteria

- [ ] `python3 -m pytest tests/docs/test_labels_doc.py::test_lane_labels_are_documented -m "not slow"` passes: each label in ``## Labels read by the local lanes`` has a Quick Reference row in `docs/LABELS.md`.
- [ ] `python3 -m pytest tests/docs/test_labels_doc.py::test_deliberate_break_do_not_merge_row_removed -m "not slow"` passes: removing the `do-not-merge` Quick Reference row would fail the lane-label inventory check.
"""

COMPLETED_TASKS_SECTION = """## Tasks

- [x] In `docs/LABELS.md`, add a row for `do-not-merge`, `goal-drift` and `agent:vibe`: where it is applied, what reads it, and what it stops or starts. For `agent:vibe`, say that no hosted keepalive runner exists (`.github/agents/registry.yml`).
- [x] Add a "Labels read by the local lanes" list to `docs/LABELS.md`, with one line per label, so that a test can read it.
- [x] Add `tests/docs/test_labels_doc.py`, which checks that each label in that list has a row in `docs/LABELS.md`.
"""

PR_ACCEPTANCE_CRITERIA_SECTION = """### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `python3 -m pytest tests/docs/test_labels_doc.py::test_lane_labels_are_documented -m "not slow"` passes: each label in ``## Labels read by the local lanes`` has a Quick Reference row in `docs/LABELS.md`.
- [ ] `python3 -m pytest tests/docs/test_labels_doc.py::test_deliberate_break_do_not_merge_row_removed -m "not slow"` passes: removing the `do-not-merge` Quick Reference row would fail the lane-label inventory check. <!-- deliberate-break: test=tests/docs/test_labels_doc.py::test_lane_labels_are_documented test-file=tests/docs/test_labels_doc.py break-file=docs/LABELS.md -->
"""


def _replace_section(body: str, heading_prefix: str, replacement: str) -> str:
    """Replace a `## Heading` section up to the next `##` heading of the same or higher level."""
    lines = body.splitlines()
    heading_re = re.compile(rf"^(#{{1,6}})\s+{re.escape(heading_prefix)}\s*$", re.IGNORECASE)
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
