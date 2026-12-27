"""Canonical keepalive acceptance criteria for Workflows #6358.

Issue and PR bodies must use ``pytest`` commands in backticks so
``acceptance_gate.extract_commands`` can run deterministic gates.

Enforcement lives in ``scripts/repo_review_round2_runner.py``:
``_resolution_without_extend_merge`` (extend merges cannot enter the auto queue)
and ``synthesize_converged`` (``scope: extend`` → ``extend_candidates`` only).
Monthly picks require ``upload_repo_review_issues --extend-pick``.
"""

from __future__ import annotations

import re

ISSUE_NUMBER = 6358
REPO = "stranske/Workflows"

_MONTHLY_EXTEND_GATE = (
    "pytest tests/scripts/repo_review/test_repo_review_round2_runner.py::"
    'test_monthly_extend_candidates_stay_off_auto_queue_for_extend_pick -m "not slow"'
)
_DELIBERATE_BREAK_GATE = (
    "pytest tests/scripts/repo_review/test_repo_review_round2_runner.py::"
    'test_monthly_extend_deliberate_break_without_merge_strip_fails -m "not slow"'
)

ACCEPTANCE_CRITERIA_SECTION = f"""## Acceptance Criteria

- [ ] `{_MONTHLY_EXTEND_GATE}` passes: monthly extensions stay in ``extend_candidates`` (``--extend-pick`` upload path), not ``converged_candidates``.
- [ ] `{_DELIBERATE_BREAK_GATE}` deliberate-break proof: disabling ``_resolution_without_extend_merge`` fails the gate test. <!-- deliberate-break: test=tests/scripts/repo_review/test_repo_review_round2_runner.py::test_monthly_extend_candidates_stay_off_auto_queue_for_extend_pick test-file=tests/scripts/repo_review/test_repo_review_round2_runner.py break-file=scripts/repo_review_round2_runner.py -->
"""

COMPLETED_TASKS_SECTION = """## Tasks

- [x] Test whether `scripts/repo_review_round2_runner.py` requires `--extend-pick` for monthly extensions on current `main`.
- [x] If enforcement is missing, fix `scripts/repo_review_round2_runner.py` and add a regression test for the gate.
"""

PR_ACCEPTANCE_CRITERIA_SECTION = f"""### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `{_MONTHLY_EXTEND_GATE}` passes: monthly extensions stay in ``extend_candidates`` (``--extend-pick`` upload path), not ``converged_candidates``.
- [ ] `{_DELIBERATE_BREAK_GATE}` deliberate-break proof: disabling ``_resolution_without_extend_merge`` fails the gate test. <!-- deliberate-break: test=tests/scripts/repo_review/test_repo_review_round2_runner.py::test_monthly_extend_candidates_stay_off_auto_queue_for_extend_pick test-file=tests/scripts/repo_review/test_repo_review_round2_runner.py break-file=scripts/repo_review_round2_runner.py -->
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
