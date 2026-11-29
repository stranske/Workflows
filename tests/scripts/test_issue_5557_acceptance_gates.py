"""Issue #5557 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match ``acceptance_gate.COMMAND_PREFIX``.
Shell ``pipx``/``jq``/``actionlint`` lines yield 0/0 gates; pre-merge criteria name
runnable ``pytest`` commands implemented in
``tests/workflows/test_issue_5557_consumer_zizmor_permissions.py``.
"""

from __future__ import annotations

from scripts.runner_lib.acceptance_gate import Command, extract_commands

ISSUE_5557_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria
- [ ] `pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::test_zizmor_consumer_template_excessive_permissions_count_is_zero` passes.
- [ ] `pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::test_changed_consumer_workflows_actionlint_clean` passes.
- [ ] `pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::test_health_74_template_drift_exits_zero` passes.
- [ ] `pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::test_zizmor_deliberate_break_pre_fix_agents_80_raises_count` passes.
- [ ] Post-merge owner record (after Health 51 re-scan): open error-level `zizmor/excessive-permissions` alerts under `templates/consumer-repo/` are `0` (tracked in `#3218`).
"""

ZIZMOR_GATE = (
    "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
    "test_zizmor_consumer_template_excessive_permissions_count_is_zero"
)
ACTIONLINT_GATE = (
    "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
    "test_changed_consumer_workflows_actionlint_clean"
)
DRIFT_GATE = (
    "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
    "test_health_74_template_drift_exits_zero"
)
DELIBERATE_BREAK_GATE = (
    "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
    "test_zizmor_deliberate_break_pre_fix_agents_80_raises_count"
)


def test_issue_5557_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_5557_ACCEPTANCE_CRITERIA) == [
        Command(0, ZIZMOR_GATE),
        Command(1, ACTIONLINT_GATE),
        Command(2, DRIFT_GATE),
        Command(3, DELIBERATE_BREAK_GATE),
    ]


def test_issue_5557_acceptance_ignores_shell_zizmor_jq_backticks() -> None:
    shell_only = """
## Acceptance Criteria
- [ ] `pipx run zizmor --config .github/zizmor.yml | jq '...'` outputs `0`.
- [ ] `actionlint .github/workflows/*.yml` exits with status `0`.
"""
    assert extract_commands(shell_only) == []
