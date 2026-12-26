"""Canonical keepalive acceptance criteria for Workflows #6199.

Issue and PR bodies must use ``pytest`` commands in backticks so
``acceptance_gate.extract_commands`` can run deterministic gates.
"""

from __future__ import annotations

import re

ISSUE_NUMBER = 6199
REPO = "stranske/Workflows"

WINDOW_VALUE_FAIL_GATES = (
    "pytest tests/scripts/test_validate_run_contract.py::"
    "test_window_value_without_return_basis_fails",
    "pytest tests/scripts/test_validate_run_contract.py::"
    "test_annualised_window_under_one_year_fails",
)
WINDOW_VALUE_PASS_GATES = (
    "pytest tests/scripts/test_validate_run_contract.py::test_one_year_window_with_basis_passes",
    "pytest tests/scripts/test_validate_run_contract.py::"
    "test_drawdown_window_under_one_year_passes",
)
LOCATION_GATE = (
    "pytest tests/scripts/test_issue_6199_acceptance_gates.py::"
    "test_window_value_tests_are_implemented_in_contracts_module"
)
DELIBERATE_BREAK_GATE = (
    "pytest tests/contracts/test_validate_run_contract.py::"
    "test_deliberate_break_window_value_return_basis_guard"
)

ACCEPTANCE_CRITERIA_SECTION = f"""## Acceptance Criteria

- [ ] `{WINDOW_VALUE_FAIL_GATES[0]}` rejects `window_value` facts missing `return_basis`.
- [ ] `{WINDOW_VALUE_FAIL_GATES[1]}` rejects annualised `window_value` with window 2025-06-01 to 2026-04-30.
- [ ] `{WINDOW_VALUE_PASS_GATES[0]}` accepts a one-year window (2025-05-01 to 2026-04-30, net, USD).
- [ ] `{WINDOW_VALUE_PASS_GATES[1]}` accepts `perf.max_drawdown` on a sub-year window.
- [ ] `{LOCATION_GATE}` confirms window_value validator tests live under `tests/contracts/`.
- [ ] `{DELIBERATE_BREAK_GATE}` covers deliberate break: without the `return_basis` check, missing `return_basis` validates.
"""

PR_ACCEPTANCE_CRITERIA_SECTION = f"""### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `{WINDOW_VALUE_FAIL_GATES[0]}` rejects `window_value` facts missing `return_basis`.
- [ ] `{WINDOW_VALUE_FAIL_GATES[1]}` rejects annualised `window_value` with window 2025-06-01 to 2026-04-30.
- [ ] `{WINDOW_VALUE_PASS_GATES[0]}` accepts a one-year window (2025-05-01 to 2026-04-30, net, USD).
- [ ] `{WINDOW_VALUE_PASS_GATES[1]}` accepts `perf.max_drawdown` on a sub-year window.
- [ ] `{LOCATION_GATE}` confirms window_value validator tests live under `tests/contracts/`.
- [ ] `{DELIBERATE_BREAK_GATE}` covers deliberate break: without the `return_basis` check, missing `return_basis` validates.
"""


def _replace_section(body: str, heading_prefix: str, replacement: str) -> str:
    """Replace a ``## Heading`` section up to the next heading of the same or higher level."""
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
    """Return issue body with pytest-backed acceptance criteria."""
    return _replace_section(body, "Acceptance Criteria", ACCEPTANCE_CRITERIA_SECTION.strip())


def pr_body_with_keepalive_gates(body: str) -> str:
    """Return PR body with pytest-backed ``### Acceptance Criteria`` checkboxes."""
    return _replace_section(body, "Acceptance Criteria", PR_ACCEPTANCE_CRITERIA_SECTION.strip())
