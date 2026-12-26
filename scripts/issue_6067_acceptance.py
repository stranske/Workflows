"""Canonical keepalive acceptance criteria for Workflows #6067.

Issue and PR bodies must use ``pytest`` commands in backticks so
``acceptance_gate.extract_commands`` can run deterministic gates.
"""

from __future__ import annotations

import re

ISSUE_NUMBER = 6067
REPO = "stranske/Workflows"

ACCEPTANCE_CRITERIA_SECTION = """## Acceptance Criteria

- [ ] `pytest tests/scripts/pr_verifier/test_pr_verifier_file_chunks.py::test_recorded_concern_survives_an_unparseable_sibling_reply -m "not slow"` asserts CONCERNS when a provider has recorded concerns and a parse error.
- [ ] `pytest tests/scripts/pr_verifier/test_pr_verifier_file_chunks.py::test_unparseable_reply_without_concerns_stays_unverifiable -m "not slow"` stays UNVERIFIABLE_INPUT when a parse error leaves no concerns.
- [ ] `pytest tests/scripts/test_issue_6067_acceptance_gates.py::test_issue_6067_deliberate_break_proof -m "not slow"` covers deliberate break: reverting `scripts/langchain/pr_verifier.py` comparison_verdict to require `not result.error` makes the first test fail on the pre-fix parent of #6254. <!-- deliberate-break: test=tests/scripts/pr_verifier/test_pr_verifier_file_chunks.py::test_recorded_concern_survives_an_unparseable_sibling_reply test-file=tests/scripts/pr_verifier/test_pr_verifier_file_chunks.py break-file=scripts/langchain/pr_verifier.py -->
"""

COMPLETED_TASKS_SECTION = """## Tasks

- [x] In `comparison_verdict` (`scripts/langchain/pr_verifier.py:6652`), count a `CONCERNS` result when it has at least one concern, whether or not `error` is set. A `CONCERNS` result with an error and no concerns stays `UNVERIFIABLE_INPUT`.
- [x] In `format_comparison_report` (`scripts/langchain/pr_verifier.py`), keep the parse error visible beside the concerns.
"""

PR_ACCEPTANCE_CRITERIA_SECTION = """### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `pytest tests/scripts/pr_verifier/test_pr_verifier_file_chunks.py::test_recorded_concern_survives_an_unparseable_sibling_reply -m "not slow"` asserts CONCERNS when a provider has recorded concerns and a parse error.
- [ ] `pytest tests/scripts/pr_verifier/test_pr_verifier_file_chunks.py::test_unparseable_reply_without_concerns_stays_unverifiable -m "not slow"` stays UNVERIFIABLE_INPUT when a parse error leaves no concerns.
- [ ] `pytest tests/scripts/test_issue_6067_acceptance_gates.py::test_issue_6067_deliberate_break_proof -m "not slow"` covers deliberate break: reverting `scripts/langchain/pr_verifier.py` comparison_verdict to require `not result.error` makes the first test fail on the pre-fix parent of #6254. <!-- deliberate-break: test=tests/scripts/pr_verifier/test_pr_verifier_file_chunks.py::test_recorded_concern_survives_an_unparseable_sibling_reply test-file=tests/scripts/pr_verifier/test_pr_verifier_file_chunks.py break-file=scripts/langchain/pr_verifier.py -->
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
