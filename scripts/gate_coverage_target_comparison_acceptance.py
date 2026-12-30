"""Canonical keepalive acceptance for Python 3.14 Gate target comparison (issue #6719)."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

ISSUE_NUMBER = 6719
REPO = "stranske/Workflows"

# Nested gate runs load under xdist CI; disable unraisableexception so Python 3.14
# tmp_path teardown cannot flip an otherwise-green child run to exit 1 (see #6358).
_GATE_ADDOPTS = '-m "not slow" -o addopts= -p no:unraisableexception'

_GATE_SUBPROCESS_ENV_KEYS_TO_DROP = (
    "PYTEST_XDIST_WORKER",
    "PYTEST_XDIST_WORKER_COUNT",
    "PYTEST_XDIST_TESTRUNUID",
)

RECORDED_COMPARISON_GATE = (
    "python -m pytest "
    "tests/scripts/test_gate_coverage_target_summary.py::"
    "test_authoritative_recorded_inventories_cover_seven_targets "
    "tests/scripts/test_gate_coverage_target_summary.py::test_recorded_python314_gate_parent_baseline_totals "
    "tests/scripts/test_gate_coverage_target_summary.py::test_recorded_origin_main_python314_gate_target_counts "
    "tests/scripts/test_gate_coverage_target_summary.py::"
    "test_recorded_main_vs_merge_parent_reduction_reproduces_shortfall "
    "tests/scripts/test_gate_coverage_target_summary.py::"
    "test_recorded_pr6327_head_matches_advisory_panel_reduction "
    f"{_GATE_ADDOPTS}"
)

DELIBERATE_BREAK_GATE = (
    "python -m pytest tests/scripts/test_issue_6719_gate_coverage_deliberate_break.py::"
    f"test_issue_6719_reduction_regression_passes_after_restoring_branch_units {_GATE_ADDOPTS}"
)

ISSUE_COMMENT_NA_GATE = (
    "python -m pytest tests/scripts/test_issue_6719_acceptance_gates.py::"
    f"test_issue_6719_shortfall_reproduces_issue_comment_criterion_not_applicable {_GATE_ADDOPTS}"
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

- [ ] `{RECORDED_COMPARISON_GATE}` passes: records merge-parent baseline 52 missing units (30+9 sync drift, 1+2 docs drift, 3+2 langchain_client, 1+2 post_ci_summary, 1+1 registry freshness), origin/main final 305 missing units (143+114 sync drift, 29+19 post_ci_summary), reduction −253 versus baseline (shortfall below 93 overturn threshold); PR #6327 head inventory shows 52→3 (−49) versus the same parent.
- [ ] `{DELIBERATE_BREAK_GATE}` passes: recorded transcript shows the PR #6327 reduction regression failing when ``TargetCounts.missing_units`` counts lines only, and passing after restore. {_DELIBERATE_BREAK_COMMENT}
- [ ] `{ISSUE_COMMENT_NA_GATE}` passes: recorded inventories reproduce the shortfall (reduction below 93), so an issue comment for non-reproduction is not required.
"""

ISSUE_6719_PR_ACCEPTANCE_CRITERIA = f"""
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `{RECORDED_COMPARISON_GATE}` passes: records merge-parent baseline 52 missing units (30+9 sync drift, 1+2 docs drift, 3+2 langchain_client, 1+2 post_ci_summary, 1+1 registry freshness), origin/main final 305 missing units (143+114 sync drift, 29+19 post_ci_summary), reduction −253 versus baseline (shortfall below 93 overturn threshold); PR #6327 head inventory shows 52→3 (−49) versus the same parent.
- [ ] `{DELIBERATE_BREAK_GATE}` passes: recorded transcript shows the PR #6327 reduction regression failing when ``TargetCounts.missing_units`` counts lines only, and passing after restore. {_DELIBERATE_BREAK_COMMENT}
- [ ] `{ISSUE_COMMENT_NA_GATE}` passes: recorded inventories reproduce the shortfall (reduction below 93), so an issue comment for non-reproduction is not required.
"""

ACCEPTANCE_CRITERIA_SECTION = ISSUE_6719_ACCEPTANCE_CRITERIA.strip()
PR_ACCEPTANCE_CRITERIA_SECTION = ISSUE_6719_PR_ACCEPTANCE_CRITERIA.strip()

_LEGACY_GATE_SUITE_MARKER = "Python 3.14 Gate"
_DOCUMENTED_GATES = (RECORDED_COMPARISON_GATE, DELIBERATE_BREAK_GATE, ISSUE_COMMENT_NA_GATE)
_CHECKBOX_LINE_RE = re.compile(r"^- \[[ xX]\] ")
_REPO_ROOT = Path(__file__).resolve().parents[1]


def should_patch_body(body: str) -> bool:
    """Legacy #6719 prose names the Gate suite without runnable pytest gates."""
    from scripts.runner_lib.acceptance_gate import extract_commands as _extract_commands

    return _LEGACY_GATE_SUITE_MARKER in body and _extract_commands(body) == []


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


def _set_checkbox(line: str, checked: bool) -> str:
    match = _CHECKBOX_LINE_RE.match(line)
    if not match:
        return line
    prefix = "- [x] " if checked else "- [ ] "
    return prefix + line[match.end() :]


def _gate_subprocess_env(env: dict[str, str] | None = None) -> dict[str, str]:
    gate_env = {**os.environ, **(env or {})}
    gate_env["PYTEST_ADDOPTS"] = ""
    repo_root = str(_REPO_ROOT)
    existing = gate_env.get("PYTHONPATH", "")
    if existing:
        parts = [part for part in existing.split(os.pathsep) if part]
        if repo_root not in parts:
            gate_env["PYTHONPATH"] = os.pathsep.join([repo_root, *parts])
    else:
        gate_env["PYTHONPATH"] = repo_root
    for key in _GATE_SUBPROCESS_ENV_KEYS_TO_DROP:
        gate_env.pop(key, None)
    return gate_env


def all_documented_gates_pass(env: dict[str, str] | None = None) -> bool:
    """Return True when every canonical #6719 acceptance gate command exits 0."""
    gate_env = _gate_subprocess_env(env)
    for gate in _DOCUMENTED_GATES:
        completed = subprocess.run(
            gate,
            cwd=_REPO_ROOT,
            shell=True,
            check=False,
            env=gate_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if completed.returncode != 0:
            return False
    return True


def pr_body_with_reconciled_passing_gates(body: str, *, gates_pass: bool | None = None) -> str:
    """Patch PR prose to canonical gates and check acceptance when all gates pass."""
    patched = pr_body_with_keepalive_gates(body)
    if gates_pass is None:
        gates_pass = all_documented_gates_pass()
    if not gates_pass:
        return patched
    updated: list[str] = []
    for line in patched.splitlines():
        if _CHECKBOX_LINE_RE.match(line) and ("`" in line or _LEGACY_GATE_SUITE_MARKER in line):
            updated.append(_set_checkbox(line, True))
        else:
            updated.append(line)
    suffix = "\n" if body.endswith("\n") else ""
    return "\n".join(updated) + suffix
