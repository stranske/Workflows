"""Canonical keepalive acceptance for cancelled-Gate line-level rate-limit scanning (#6672 / #6432)."""

from __future__ import annotations

import re

ISSUE_NUMBER = 6672
REPO = "stranske/Workflows"

_ISSUE_6672_GATE_ADDOPTS = '-m "not slow"'

DELIBERATE_BREAK_GATE = (
    "pytest tests/workflows/test_issue_6672_keepalive_cancelled_gate_rate_limit_filter.py::"
    f"test_issue_6672_named_test_passes_after_restoring_line_level_scan {_ISSUE_6672_GATE_ADDOPTS}"
)

ISSUE_6672_ACCEPTANCE_CRITERIA = f"""
## Acceptance Criteria

- [ ] `{DELIBERATE_BREAK_GATE}` passes: recorded transcript shows the named keepalive-loop test (script text in a cancelled Gate log is not a rate limit) passing at baseline, failing after reverting logContainsRateLimit to a whole-log scan (exit 1, true !== false), and passing after restore. <!-- deliberate-break: test=tests/workflows/test_issue_6672_keepalive_cancelled_gate_rate_limit_filter.py::test_issue_6672_named_gate_log_rate_limit_regression_passes_on_head test-file=tests/workflows/test_issue_6672_keepalive_cancelled_gate_rate_limit_filter.py break-file=.github/scripts/keepalive_loop.js -->
"""

ISSUE_6672_PR_ACCEPTANCE_CRITERIA = f"""
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `{DELIBERATE_BREAK_GATE}` passes: recorded transcript shows the named keepalive-loop test (script text in a cancelled Gate log is not a rate limit) passing at baseline, failing after reverting logContainsRateLimit to a whole-log scan (exit 1, true !== false), and passing after restore. <!-- deliberate-break: test=tests/workflows/test_issue_6672_keepalive_cancelled_gate_rate_limit_filter.py::test_issue_6672_named_gate_log_rate_limit_regression_passes_on_head test-file=tests/workflows/test_issue_6672_keepalive_cancelled_gate_rate_limit_filter.py break-file=.github/scripts/keepalive_loop.js -->
"""

ACCEPTANCE_CRITERIA_SECTION = ISSUE_6672_ACCEPTANCE_CRITERIA.strip()
PR_ACCEPTANCE_CRITERIA_SECTION = ISSUE_6672_PR_ACCEPTANCE_CRITERIA.strip()

_LEGACY_RECORDED_TRANSCRIPT_MARKER = "Recorded transcript shows"
_LEGACY_NAMED_TEST_MARKER = "cancelled Gate log is not a rate limit"


def should_patch_body(body: str) -> bool:
    """Legacy #6672 prose extracted only the node gate, not the deliberate-break proof."""
    return _LEGACY_RECORDED_TRANSCRIPT_MARKER in body and _LEGACY_NAMED_TEST_MARKER in body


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
    return _replace_section(body, "Acceptance Criteria", ACCEPTANCE_CRITERIA_SECTION)


def pr_body_with_keepalive_gates(body: str) -> str:
    return _replace_section(body, "Acceptance Criteria", PR_ACCEPTANCE_CRITERIA_SECTION)
