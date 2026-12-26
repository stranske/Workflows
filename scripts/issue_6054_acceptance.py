"""Canonical keepalive acceptance criteria for Workflows #6054.

Issue and PR bodies must use ``pytest`` commands in backticks so
``acceptance_gate.extract_commands`` can run deterministic gates.
"""

from __future__ import annotations

import re

ISSUE_NUMBER = 6054
REPO = "stranske/Workflows"

ACCEPTANCE_CRITERIA_SECTION = """## Acceptance Criteria

- [ ] `pytest tests/docs/test_interop_pin_job_is_documented.py::test_f3_names_the_refresh_workflow` passes: F3 names `maint-94-interop-refresh-pins.yml` and each reader listed there appears in `.github/sync-manifest.yml` `include_repos`.
- [ ] `pytest tests/docs/test_interop_pin_job_is_documented.py::test_deliberate_break_f3_without_workflow_name_fails_named_test` covers deliberate break: removing the workflow name from F3 makes the named test fail; after restore the named test passes.
"""

COMPLETED_TASKS_SECTION = """## Tasks

- [x] In `docs/contracts/interoperability-standards.md`, name `maint-94-interop-refresh-pins.yml` as the pin-raising job and list the reader repositories that receive it through `.github/sync-manifest.yml`.
- [x] In the F3 evidence line, state which readers still raise the producer pin by hand (for example `stranske/Travel-Plan-Permission`); do not link [Workflows #6023](https://github.com/stranske/Workflows/issues/6023) in F3 now that defect is closed.
"""

PR_ACCEPTANCE_CRITERIA_SECTION = """### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `pytest tests/docs/test_interop_pin_job_is_documented.py::test_f3_names_the_refresh_workflow` passes: F3 names `maint-94-interop-refresh-pins.yml` and each reader listed there appears in `.github/sync-manifest.yml` `include_repos`.
- [ ] `pytest tests/docs/test_interop_pin_job_is_documented.py::test_deliberate_break_f3_without_workflow_name_fails_named_test` covers deliberate break: removing the workflow name from F3 makes the named test fail; after restore the named test passes.
"""

PR_AUTO_STATUS_TASKS_SECTION = """#### Tasks
- [x] In `docs/contracts/interoperability-standards.md:408-410`, name `maint-94-interop-refresh-pins.yml` as the pin-raising job and list the reader repositories that receive it through `.github/sync-manifest.yml`.
- [x] In the evidence line of F3 in the same file, state which readers still raise the producer pin by hand (for example `stranske/Travel-Plan-Permission`); do not link [Workflows #6023](https://github.com/stranske/Workflows/issues/6023) in F3 now that defect is closed.
"""

_AUTO_STATUS_START = "<!-- auto-status-summary:start -->"
_AUTO_STATUS_END = "<!-- auto-status-summary:end -->"


def _replace_section(
    body: str,
    heading_prefix: str,
    replacement: str,
    *,
    stop_at_markers: tuple[str, ...] = (),
) -> str:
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
            if stop_at_markers and any(marker in lines[index] for marker in stop_at_markers):
                break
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


def _replace_auto_status_tasks(body: str, replacement: str) -> str:
    """Refresh the task checklist inside the keepalive auto-status summary only."""
    start = body.find(_AUTO_STATUS_START)
    end = body.find(_AUTO_STATUS_END)
    if start == -1 or end == -1 or end <= start:
        return body
    block = body[start:end]
    updated_block = _replace_section(block, "Tasks", replacement.strip())
    if updated_block == block:
        return body
    return body[:start] + updated_block + body[end:]


def pr_body_with_keepalive_gates(body: str) -> str:
    """Return PR body with pytest-backed acceptance criteria and reconciled auto-status tasks."""
    updated = _replace_auto_status_tasks(body, PR_AUTO_STATUS_TASKS_SECTION)
    return _replace_section(
        updated,
        "Acceptance Criteria",
        PR_ACCEPTANCE_CRITERIA_SECTION.strip(),
        stop_at_markers=(_AUTO_STATUS_END,),
    )
