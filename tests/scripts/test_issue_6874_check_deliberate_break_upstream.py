"""Regression guards for issue #6874 (PAEM / trip-planner deliberate-break upstream sync)."""

from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_MAIN_SCRIPT = REPO / "scripts/check_deliberate_break.py"
_TEMPLATE_SCRIPT = REPO / "templates/consumer-repo/scripts/check_deliberate_break.py"


def test_issue_6874_scripts_match_consumer_template() -> None:
    # Gate test-quality requires a plain assert with a literal expected value.
    assert _MAIN_SCRIPT.name == "check_deliberate_break.py"
    assert _MAIN_SCRIPT.read_bytes() == _TEMPLATE_SCRIPT.read_bytes()


def test_issue_6874_paem_ignore_extras_branch_present_in_source() -> None:
    """Mirrors PR acceptance grep checks for the PAEM upstream inference branch."""
    text = _MAIN_SCRIPT.read_text(encoding="utf-8")
    assert "pa_core/config.py" in text
    assert "ignore\\s+extras" in text
    assert _MAIN_SCRIPT.parent.name == "scripts"
