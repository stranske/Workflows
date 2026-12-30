"""Canonical keepalive acceptance criteria for Workflows #6358."""

from __future__ import annotations

import re

ISSUE_NUMBER = 6358
REPO = "stranske/Workflows"

# Nested gate runs load under xdist CI; disable unraisableexception so Python 3.14
# tmp_path teardown cannot flip an otherwise-green child run to exit 1 (see #6358).
_ISSUE_6358_GATE_ADDOPTS = '-m "not slow" -o addopts= -p no:unraisableexception'

MONTHLY_EXTEND_GATE = (
    "pytest tests/scripts/repo_review/test_repo_review_round2_runner.py::"
    f"test_monthly_extend_candidates_stay_off_auto_queue_for_extend_pick {_ISSUE_6358_GATE_ADDOPTS}"
)
DELIBERATE_BREAK_GATE = (
    "pytest tests/scripts/repo_review/test_repo_review_round2_runner.py::"
    f"test_monthly_extend_deliberate_break_without_merge_strip_fails {_ISSUE_6358_GATE_ADDOPTS}"
)

ISSUE_6358_ACCEPTANCE_CRITERIA = f"""
## Acceptance Criteria

- [ ] `{MONTHLY_EXTEND_GATE}` passes: monthly extensions stay in ``extend_candidates`` (``--extend-pick`` upload path), not ``converged_candidates``.
- [ ] `{DELIBERATE_BREAK_GATE}` deliberate-break proof: disabling ``_resolution_without_extend_merge`` fails the gate test. <!-- deliberate-break: test=tests/scripts/repo_review/test_repo_review_round2_runner.py::test_monthly_extend_candidates_stay_off_auto_queue_for_extend_pick test-file=tests/scripts/repo_review/test_repo_review_round2_runner.py break-file=scripts/repo_review_round2_runner.py -->
"""

ISSUE_6358_PR_ACCEPTANCE_CRITERIA = f"""
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `{MONTHLY_EXTEND_GATE}` passes: monthly extensions stay in ``extend_candidates`` (``--extend-pick`` upload path), not ``converged_candidates``.
- [ ] `{DELIBERATE_BREAK_GATE}` deliberate-break proof: disabling ``_resolution_without_extend_merge`` fails the gate test. <!-- deliberate-break: test=tests/scripts/repo_review/test_repo_review_round2_runner.py::test_monthly_extend_candidates_stay_off_auto_queue_for_extend_pick test-file=tests/scripts/repo_review/test_repo_review_round2_runner.py break-file=scripts/repo_review_round2_runner.py -->
"""

ACCEPTANCE_CRITERIA_SECTION = ISSUE_6358_ACCEPTANCE_CRITERIA.strip()
PR_ACCEPTANCE_CRITERIA_SECTION = ISSUE_6358_PR_ACCEPTANCE_CRITERIA.strip()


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
