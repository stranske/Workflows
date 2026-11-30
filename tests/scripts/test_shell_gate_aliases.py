"""Unit tests for shell → pytest acceptance gate normalization."""

from __future__ import annotations

from scripts.runner_lib import shell_gate_aliases


def test_resolve_shell_gate_zizmor_consumer_templates() -> None:
    command = (
        "pipx run zizmor --config .github/zizmor.yml --format sarif "
        "templates/consumer-repo/.github/workflows | jq '.'"
    )
    resolved = shell_gate_aliases.resolve_shell_gate(command)
    assert resolved == (
        "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
        "test_zizmor_consumer_template_excessive_permissions_count_is_zero"
    )


def test_resolve_shell_gate_check_consumer_template_zizmor_script() -> None:
    resolved = shell_gate_aliases.resolve_shell_gate(
        "python scripts/check_consumer_template_zizmor.py"
    )
    assert resolved == (
        "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
        "test_zizmor_consumer_template_excessive_permissions_count_is_zero"
    )


def test_resolve_shell_gate_check_consumer_template_zizmor_alerts_script() -> None:
    resolved = shell_gate_aliases.resolve_shell_gate(
        "python scripts/check_consumer_template_zizmor_alerts.py"
    )
    assert resolved == (
        "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
        "test_post_merge_consumer_template_zizmor_code_scanning_alerts_zero"
    )


def test_resolve_checkbox_prose_deliberate_break() -> None:
    resolved = shell_gate_aliases.resolve_checkbox_prose(
        "Deliberate-break verification: restore actions: write at line 38"
    )
    assert resolved == (
        "pytest tests/workflows/test_issue_5557_consumer_zizmor_permissions.py::"
        "test_zizmor_deliberate_break_pre_fix_agents_80_raises_count"
    )
