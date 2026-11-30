"""Map documented shell acceptance commands to runnable pytest gates (Workflows#5557)."""

from __future__ import annotations

import re

_ISSUE_5557 = "tests/workflows/test_issue_5557_consumer_zizmor_permissions.py"

# Human-authored PR bodies still name pipx/jq and fleet actionlint; keepalive only runs
# COMMAND_PREFIX gates unless we normalize these known patterns to the pytest suite in
# tests/workflows/test_issue_5557_consumer_zizmor_permissions.py (issue #5557).
ZIZMOR_CONSUMER_TEMPLATE_COUNT = re.compile(
    r"^pipx run zizmor\b.*templates/consumer-repo/",
    re.DOTALL,
)
ZIZMOR_CONSUMER_TEMPLATE_SCRIPT = re.compile(
    r"^python scripts/check_consumer_template_zizmor\.py\b"
)
POST_MERGE_ALERTS_SCRIPT = re.compile(
    r"^python scripts/check_consumer_template_zizmor_alerts\.py\b"
)
ACTIONLINT_CONSUMER_FLEET = re.compile(
    r"^actionlint \.github/workflows/\*\.yml templates/consumer-repo/",
)
TEMPLATE_DRIFT = re.compile(
    r"^python scripts/(?:check_template_drift|consumer_sync/check_template_drift)\.py\b"
)
DELIBERATE_BREAK_CHECKBOX = re.compile(r"Deliberate-break verification", re.IGNORECASE)
POST_MERGE_CODE_SCANNING = re.compile(
    r"^gh\s+api --paginate\b.*code-scanning/alerts.*templates/consumer-repo/",
    re.DOTALL,
)
POST_MERGE_CHECKBOX = re.compile(r"Post-merge owner record", re.IGNORECASE)


def resolve_shell_gate(candidate: str) -> str | None:
    """Return a pytest command when a backticked shell gate is a known alias."""
    normalized = candidate.strip()
    if ZIZMOR_CONSUMER_TEMPLATE_COUNT.search(normalized) or ZIZMOR_CONSUMER_TEMPLATE_SCRIPT.match(
        normalized
    ):
        return (
            f"pytest {_ISSUE_5557}::"
            "test_zizmor_consumer_template_excessive_permissions_count_is_zero"
        )
    if POST_MERGE_ALERTS_SCRIPT.match(normalized):
        return (
            f"pytest {_ISSUE_5557}::"
            "test_post_merge_consumer_template_zizmor_code_scanning_alerts_zero"
        )
    if ACTIONLINT_CONSUMER_FLEET.match(normalized):
        return f"pytest {_ISSUE_5557}::test_changed_consumer_workflows_actionlint_clean"
    if TEMPLATE_DRIFT.match(normalized):
        return f"pytest {_ISSUE_5557}::test_health_74_template_drift_exits_zero"
    if POST_MERGE_CODE_SCANNING.search(normalized):
        return (
            f"pytest {_ISSUE_5557}::"
            "test_post_merge_consumer_template_zizmor_code_scanning_alerts_zero"
        )
    return None


def resolve_checkbox_prose(checkbox_text: str) -> str | None:
    """Return a pytest gate when the checkbox prose names a criterion without a shell command."""
    if DELIBERATE_BREAK_CHECKBOX.search(checkbox_text):
        return (
            f"pytest {_ISSUE_5557}::" "test_zizmor_deliberate_break_pre_fix_agents_80_raises_count"
        )
    if POST_MERGE_CHECKBOX.search(checkbox_text):
        return (
            f"pytest {_ISSUE_5557}::"
            "test_post_merge_consumer_template_zizmor_code_scanning_alerts_zero"
        )
    return None
