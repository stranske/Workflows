"""Unit tests for post-merge consumer-template code-scanning alert counter."""

from __future__ import annotations

from scripts.runner_lib import shell_gate_aliases


def test_resolve_shell_gate_post_merge_code_scanning() -> None:
    command = (
        'gh api --paginate "repos/stranske/Workflows/code-scanning/alerts?tool_name=zizmor'
        '&state=open&per_page=100" --jq '
        '\'.[]|select(.rule.id=="zizmor/excessive-permissions" and '
        '(.most_recent_instance.location.path|test("^templates/consumer-repo/")))|.number\' | wc -l'
    )
    resolved = shell_gate_aliases.resolve_shell_gate(command)
    assert resolved == (
        "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
        "test_post_merge_consumer_template_zizmor_code_scanning_alerts_zero"
    )


def test_resolve_checkbox_prose_post_merge_owner_record() -> None:
    resolved = shell_gate_aliases.resolve_checkbox_prose(
        "Post-merge owner record (after Health 51 re-scan; target 16 -> 0)"
    )
    assert resolved == (
        "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
        "test_post_merge_consumer_template_zizmor_code_scanning_alerts_zero"
    )
