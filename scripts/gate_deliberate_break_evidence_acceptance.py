"""Canonical keepalive acceptance criteria for Gate deliberate-break evidence."""

from __future__ import annotations

import re

ISSUE_NUMBER = 6868
REPO = "stranske/Workflows"

MANDATORY_ARTIFACT_GATE = (
    "python -m pytest -q "
    "tests/workflows/test_verifier_gate_deliberate_break_evidence.py::"
    "test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present"
)
DELIBERATE_BREAK_REGISTRATION_GATE = (
    "python -m pytest -q "
    "tests/workflows/test_verifier_gate_deliberate_break_evidence.py::"
    "test_deliberate_break_skipping_gate_deliberate_break_bindings_fails_named_test"
)
GATE_LABEL_PERMISSION_GATE = (
    "python -m pytest -q "
    "tests/workflows/test_gate_label_permission.py::"
    "test_test_quality_keeps_pull_requests_read_and_exports_the_marker"
)

_CANONICAL_GATES = frozenset(
    {
        MANDATORY_ARTIFACT_GATE,
        DELIBERATE_BREAK_REGISTRATION_GATE,
        GATE_LABEL_PERMISSION_GATE,
    }
)
_LEGACY_NAMED_TEST_MARKER = (
    "test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present"
)
_LEGACY_COLLECTOR_MARKER = "agents_verifier_context.js"
_LEGACY_PERMISSION_TEST_MARKER = "test_test_quality_keeps_pull_requests_read_and_exports_the_marker"

_ACCEPTANCE_ITEMS = (
    f"- [ ] `{MANDATORY_ARTIFACT_GATE}` asserts the collector marks the Gate artifact as "
    "required when acceptance criteria cite a deliberate-break pytest command.\n"
    f"- [ ] `{DELIBERATE_BREAK_REGISTRATION_GATE}` covers deliberate-break proof: skipping "
    "Gate deliberate-break registration in agents_verifier_context.js fails the named test; "
    "restoring registration passes. <!-- deliberate-break: "
    "test=tests/workflows/test_verifier_gate_deliberate_break_evidence.py::"
    "test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present "
    "test-file=tests/workflows/test_verifier_gate_deliberate_break_evidence.py "
    "break-file=templates/consumer-repo/.github/scripts/agents_verifier_context.js -->\n"
    f"- [ ] `{GATE_LABEL_PERMISSION_GATE}` exits 0.\n"
)

ISSUE_6868_ACCEPTANCE_CRITERIA = "\n## Acceptance Criteria\n\n" + _ACCEPTANCE_ITEMS

ISSUE_6868_PR_ACCEPTANCE_CRITERIA = (
    "\n### Acceptance Criteria\n"
    "The PR is complete when ALL of these are satisfied:\n\n" + _ACCEPTANCE_ITEMS
)

ACCEPTANCE_CRITERIA_SECTION = ISSUE_6868_ACCEPTANCE_CRITERIA.strip()
PR_ACCEPTANCE_CRITERIA_SECTION = ISSUE_6868_PR_ACCEPTANCE_CRITERIA.strip()


def should_patch_body(body: str) -> bool:
    """Upgrade legacy prose when at most the label-permission gate is extractable."""
    from scripts.runner_lib.acceptance_gate import extract_commands as _extract_commands

    extracted = {command.command for command in _extract_commands(body)}
    if _CANONICAL_GATES.issubset(extracted):
        return False
    if extracted and not all(_LEGACY_PERMISSION_TEST_MARKER in cmd for cmd in extracted):
        return False
    return _LEGACY_NAMED_TEST_MARKER in body and _LEGACY_COLLECTOR_MARKER in body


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
    return _replace_section(
        body,
        "Acceptance Criteria",
        PR_ACCEPTANCE_CRITERIA_SECTION,
        stop_at_markers=("<!-- auto-status-summary:end -->",),
    )
