"""Unit tests for shell → pytest acceptance gate normalization."""

from __future__ import annotations

from scripts.runner_lib import shell_gate_aliases


def test_resolve_shell_gate_zizmor_consumer_templates() -> None:
    command = (
        "pipx run zizmor --config .github/zizmor.yml --format sarif "
        "templates/consumer-repo/.github/workflows | jq '.'"
    )
    resolved = shell_gate_aliases.resolve_shell_gate(command)
    assert resolved is not None
    assert "test_zizmor_consumer_template_excessive_permissions_count_is_zero" in resolved


def test_resolve_checkbox_prose_deliberate_break() -> None:
    resolved = shell_gate_aliases.resolve_checkbox_prose(
        "Deliberate-break verification: restore actions: write at line 38"
    )
    assert resolved is not None
    assert "test_zizmor_deliberate_break_pre_fix_agents_80_raises_count" in resolved
