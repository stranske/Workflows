"""Canonical keepalive acceptance criteria for Workflows #6172 (test-reversal guard).

Issue and PR bodies must use ``pytest`` commands in backticks so
``acceptance_gate.extract_commands`` can run deterministic gates.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts.runner_lib.acceptance_gate import extract_commands  # noqa: E402

ISSUE_NUMBER = 6172
REPO = "stranske/Workflows"

GATE_ALTERED_ASSERTION = (
    "pytest tests/scripts/test_check_test_reversal.py::test_altered_assertion_is_reported"
)
GATE_ORDINARY_REPAIRS = (
    "pytest tests/scripts/test_check_test_reversal.py::test_ordinary_repairs_pass"
)
GATE_UNREADABLE_FILE = (
    "pytest tests/scripts/test_check_test_reversal.py::test_unreadable_file_is_not_a_pass"
)
GATE_DELIBERATE_BREAK = (
    "pytest tests/scripts/test_check_test_reversal.py::"
    "test_deliberate_break_assertion_count_only_fails_altered_assertion_report"
)

GATE_COMMANDS = (
    GATE_ALTERED_ASSERTION,
    GATE_ORDINARY_REPAIRS,
    GATE_UNREADABLE_FILE,
    GATE_DELIBERATE_BREAK,
)


def _acceptance_criteria_lines(*, completed: bool) -> list[str]:
    mark = "x" if completed else " "
    return [
        f"- [{mark}] `{GATE_ALTERED_ASSERTION}` passes: an existing test with ``assert code == 1`` weakened to ``assert code == 0`` exits 1 and names the test.",
        f"- [{mark}] `{GATE_ORDINARY_REPAIRS}` passes: a new test, a new assertion in an old test, a reformatted assertion, a renamed test with the same body, and changed set-up each exit 0.",
        f"- [{mark}] `{GATE_UNREADABLE_FILE}` passes: an unparseable test file yields exit 2, not 0.",
        f"- [{mark}] `{GATE_DELIBERATE_BREAK}` passes: comparing only assertion counts (not content) would let a weakened assertion slip through; the named regression fails when comparison is hollowed out and passes when restored.",
    ]


def format_acceptance_criteria_section(*, completed: bool = False, pr: bool = False) -> str:
    """Build acceptance criteria markdown with optional checkboxes marked complete."""
    if pr:
        lines = [
            "### Acceptance Criteria",
            "The PR is complete when ALL of these are satisfied:",
            "",
            *_acceptance_criteria_lines(completed=completed),
        ]
    else:
        lines = ["## Acceptance Criteria", "", *_acceptance_criteria_lines(completed=completed)]
    return "\n".join(lines)


ACCEPTANCE_CRITERIA_SECTION = format_acceptance_criteria_section(completed=False, pr=False)
PR_ACCEPTANCE_CRITERIA_SECTION = format_acceptance_criteria_section(completed=False, pr=True)

COMPLETED_TASKS_SECTION = """## Tasks

- [x] Add `scripts/check_test_reversal.py BASE HEAD [--json]`. For each Python test function that exists at both commits, compare its assertions (`assert` statements, `pytest.raises`, `pytest.warns`) after parsing, so that formatting does not count. Report an assertion that is gone or altered, and a test that was removed. A test whose body moved unchanged to another name or file counts as kept. Exit 0 with `0 of N assertions changed` when clean, 1 when something changed, 2 when a file cannot be parsed.
- [x] Add a job to `templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml` that runs it when new commits arrive on an agent pull request with a thread marked `<!-- user-review:v1 -->`. `BASE` is the commit that was reviewed.
- [x] In `agents-81-gate-followups.yml`, when the script reports a change, reply on each marked thread, once for each head commit: the test, the assertion before and after, and this rule: restore it and answer with the test that decides, or show in the linked issue where the change is asked for. Leave the thread open.
- [x] Register the script in `.github/sync-manifest.yml` and describe the rule in `docs/ci/WORKFLOWS.md`.
"""


def _replace_section(body: str, heading_prefix: str, replacement: str) -> str:
    """Replace a markdown heading section up to the next heading of the same or higher level."""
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


_LEGACY_ACCEPTANCE_LINE = re.compile(
    r"^\s*(?:[-*+]|\d+[.)])\s+\[[ xX]\]\s+"
    r"(?:Named test:|`tests/scripts/test_check_test_reversal|Deliberate break and revert)",
    re.IGNORECASE,
)


def _strip_legacy_acceptance_lines(body: str) -> str:
    lines = [line for line in body.splitlines() if not _LEGACY_ACCEPTANCE_LINE.match(line)]
    return "\n".join(lines).rstrip() + "\n"


def _ensure_pytest_acceptance_section(body: str, acceptance: str) -> str:
    """Guarantee runnable pytest gates even when no ``Acceptance Criteria`` heading matched."""
    updated = _replace_section(body, "Acceptance Criteria", acceptance)
    if extract_commands(updated):
        return updated
    if not legacy_prose_acceptance(body) and "test_check_test_reversal" not in body.lower():
        return updated
    cleaned = _strip_legacy_acceptance_lines(updated)
    return f"{cleaned.rstrip()}\n\n{acceptance}\n"


def issue_body_with_keepalive_gates(body: str, *, acceptance_complete: bool = False) -> str:
    """Return issue body with completed tasks and pytest-backed acceptance checkboxes."""
    updated = _replace_section(body, "Tasks", COMPLETED_TASKS_SECTION.strip())
    acceptance = format_acceptance_criteria_section(
        completed=acceptance_complete,
        pr=False,
    )
    return _ensure_pytest_acceptance_section(updated, acceptance)


def pr_body_with_keepalive_gates(body: str, *, acceptance_complete: bool = False) -> str:
    """Return PR body with pytest-backed ``Acceptance Criteria`` checkboxes."""
    acceptance = format_acceptance_criteria_section(
        completed=acceptance_complete,
        pr=True,
    )
    return _ensure_pytest_acceptance_section(body, acceptance)


def legacy_prose_acceptance(body: str) -> bool:
    """True when acceptance checkboxes name bare node ids instead of runnable pytest commands."""
    return "Named test:" in body


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--patch-issue-body",
        action="store_true",
        help="Read an issue body on stdin; write patched body on stdout",
    )
    parser.add_argument(
        "--patch-pr-body",
        action="store_true",
        help="Read a pull-request body on stdin; write patched body on stdout",
    )
    args = parser.parse_args(argv)
    if args.patch_issue_body:
        sys.stdout.write(issue_body_with_keepalive_gates(sys.stdin.read()))
        return 0
    if args.patch_pr_body:
        sys.stdout.write(pr_body_with_keepalive_gates(sys.stdin.read()))
        return 0
    parser.error("choose --patch-issue-body or --patch-pr-body")


if __name__ == "__main__":
    raise SystemExit(main())
