"""Issue #5557 acceptance criteria must expose extractable deterministic gates.

Keepalive runs ``COMMAND_PREFIX`` gates directly; legacy shell ``pipx``/``actionlint``/drift
lines in the PR body normalize to the pytest suite in
``tests/workflows/test_issue_5557_consumer_zizmor_permissions.py`` via
``shell_gate_aliases``.
"""

from __future__ import annotations

from scripts.runner_lib.acceptance_gate import Command, extract_commands

ISSUE_5557_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria
- [ ] `pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::test_zizmor_consumer_template_excessive_permissions_count_is_zero` passes.
- [ ] `pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::test_changed_consumer_workflows_actionlint_clean` passes.
- [ ] `pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::test_health_74_template_drift_exits_zero` passes.
- [ ] `pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::test_zizmor_deliberate_break_pre_fix_agents_80_raises_count` passes.
- [ ] Post-merge owner record (after Health 51 re-scan): `pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::test_post_merge_consumer_template_zizmor_code_scanning_alerts_zero` passes (tracked in `#3218`).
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
POST_MERGE_GATE = (
    "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
    "test_post_merge_consumer_template_zizmor_code_scanning_alerts_zero"
)


def test_issue_5557_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_5557_ACCEPTANCE_CRITERIA) == [
        Command(0, ZIZMOR_GATE),
        Command(1, ACTIONLINT_GATE),
        Command(2, DRIFT_GATE),
        Command(3, DELIBERATE_BREAK_GATE),
        Command(4, POST_MERGE_GATE),
    ]


ISSUE_5557_SHELL_ACCEPTANCE = """
## Acceptance Criteria
- [ ] Pre-merge `zizmor` gate prints `0`: `pipx run zizmor --config .github/zizmor.yml --format sarif .github/workflows templates/consumer-repo/.github/workflows templates/integration-repo/.github/workflows | jq '[.runs[0].results[]|select(.ruleId=="zizmor/excessive-permissions" and .level=="error" and (.locations[0].physicalLocation.artifactLocation.uri|test("^templates/consumer-repo/")))]|length'` outputs `0`.
- [ ] `actionlint .github/workflows/*.yml templates/consumer-repo/.github/workflows/*.yml` exits with status `0` and produces zero error or warning diagnostics.
- [ ] `python scripts/check_template_drift.py` exits with status `0`.
- [ ] Deliberate-break verification: temporarily restoring the original workflow-level `actions: write` line at `templates/consumer-repo/.github/workflows/agents-80-pr-event-hub.yml:38` causes the `pipx run zizmor` query above to print `1` or more, and reverting that line restores `0`.
"""


def test_issue_5557_shell_acceptance_aliases_to_pytest_gates() -> None:
    zizmor_shell = (
        "pipx run zizmor --config .github/zizmor.yml --format sarif .github/workflows "
        "templates/consumer-repo/.github/workflows templates/integration-repo/.github/workflows "
        '| jq \'[.runs[0].results[]|select(.ruleId=="zizmor/excessive-permissions" and '
        '.level=="error" and '
        '(.locations[0].physicalLocation.artifactLocation.uri|test("^templates/consumer-repo/")))]|length\''
    )
    actionlint_shell = (
        "actionlint .github/workflows/*.yml templates/consumer-repo/.github/workflows/*.yml"
    )
    post_merge_shell = (
        'gh api --paginate "repos/stranske/Workflows/code-scanning/alerts?tool_name=zizmor'
        '&state=open&per_page=100" --jq '
        '\'.[]|select(.rule.id=="zizmor/excessive-permissions" and .rule.severity=="error" and '
        '(.most_recent_instance.location.path|test("^templates/consumer-repo/")))|.number\' | wc -l'
    )
    post_merge_criteria = f"""
## Acceptance Criteria
- [ ] Post-merge owner record: `{post_merge_shell}` prints `0`.
"""
    assert extract_commands(post_merge_criteria) == [Command(0, POST_MERGE_GATE, post_merge_shell)]
    assert extract_commands(ISSUE_5557_SHELL_ACCEPTANCE) == [
        Command(0, ZIZMOR_GATE, zizmor_shell),
        Command(1, ACTIONLINT_GATE, actionlint_shell),
        Command(2, DRIFT_GATE, "python scripts/check_template_drift.py"),
        Command(3, DELIBERATE_BREAK_GATE, None),
    ]


def test_post_merge_alerts_script_aliases_to_pytest_gate() -> None:
    from scripts.runner_lib import shell_gate_aliases

    resolved = shell_gate_aliases.resolve_shell_gate(
        "python scripts/check_consumer_template_zizmor_alerts.py"
    )
    assert resolved == POST_MERGE_GATE
