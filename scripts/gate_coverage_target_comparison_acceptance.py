"""Canonical keepalive acceptance for Python 3.14 Gate target comparison (issue #6729)."""

from __future__ import annotations

import re

ISSUE_NUMBER = 6719
REPO = "stranske/Workflows"

_GATE_ADDOPTS = '-m "not slow"'

REVISION_REPORT_GATE = (
    "python -m pytest tests/scripts/test_gate_coverage_target_summary.py::"
    f"test_compare_revisions_uses_final_gate_selection_for_both_worktrees {_GATE_ADDOPTS}"
)
_VERIFY_GATE_REPORTS = (
    "python -m pytest tests/scripts/test_gate_coverage_target_summary.py::"
    "test_live_revision_gate_reports -m slow -s"
)
_MEASURE_GATE_REPORTS = (
    "python3.14 -m scripts.gate_coverage_target_summary compare-revisions "
    "--final origin/main --write-report gate-coverage-report.json"
)
_REPORT_CRITERION = (
    f"`{REVISION_REPORT_GATE}` passes using a temporary report to verify the shared test "
    "selection, revision and suite validation, and recalculated verdict."
)
_LIVE_REPORT_STEP = (
    "Live acceptance requires fresh Python 3.14 Gate coverage for both resolved revisions. "
    f"From a checkout with an up-to-date `origin/main` and the merge parent, run "
    f"`{_MEASURE_GATE_REPORTS}` and then `{_VERIFY_GATE_REPORTS}`. "
    "Record the verified revision SHAs, uncovered statements and branches across the seven "
    "targets, and verdict. A reduction of at least 93 uncovered units overturns the finding. "
    "A smaller reduction reproduces the shortfall."
)

DELIBERATE_BREAK_GATE = (
    "python -m pytest tests/scripts/test_issue_6719_gate_coverage_deliberate_break.py::"
    f"test_issue_6719_reduction_regression_passes_after_restoring_branch_units {_GATE_ADDOPTS}"
)

_DELIBERATE_BREAK_COMMENT = (
    "<!-- deliberate-break: "
    "test=tests/scripts/test_issue_6719_gate_coverage_deliberate_break.py::"
    "test_issue_6719_named_reduction_regression_passes_on_head "
    "test-file=tests/scripts/test_issue_6719_gate_coverage_deliberate_break.py "
    "break-file=scripts/gate_coverage_target_summary.py -->"
)

ISSUE_6719_ACCEPTANCE_CRITERIA = f"""
## Acceptance Criteria

- [ ] {_REPORT_CRITERION}
- [ ] `{DELIBERATE_BREAK_GATE}` passes: recorded transcript shows the PR #6327 reduction regression failing when ``TargetCounts.missing_units`` counts lines only, and passing after restore. {_DELIBERATE_BREAK_COMMENT}

{_LIVE_REPORT_STEP}
"""

ISSUE_6719_PR_ACCEPTANCE_CRITERIA = f"""
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] {_REPORT_CRITERION}
- [ ] `{DELIBERATE_BREAK_GATE}` passes: recorded transcript shows the PR #6327 reduction regression failing when ``TargetCounts.missing_units`` counts lines only, and passing after restore. {_DELIBERATE_BREAK_COMMENT}

{_LIVE_REPORT_STEP}
"""

ACCEPTANCE_CRITERIA_SECTION = ISSUE_6719_ACCEPTANCE_CRITERIA.strip()
PR_ACCEPTANCE_CRITERIA_SECTION = ISSUE_6719_PR_ACCEPTANCE_CRITERIA.strip()

_LEGACY_GATE_SUITE_MARKER = "Python 3.14 Gate"


def should_patch_body(body: str) -> bool:
    """Upgrade prose-only, snapshot-based, and live-only #6719 acceptance gates."""
    from scripts.runner_lib.acceptance_gate import extract_commands as _extract_commands

    commands = _extract_commands(body)
    superseded_tests = (
        "::test_recorded_origin_main_python314_gate_target_counts",
        "::test_recorded_main_vs_merge_parent_reduction_reproduces_shortfall",
        "::test_live_revision_gate_reports",
    )
    return (_LEGACY_GATE_SUITE_MARKER in body and not commands) or any(
        test in command.command for command in commands for test in superseded_tests
    )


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
