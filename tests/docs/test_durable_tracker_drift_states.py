"""Verify the Health 68 drift contract and the tracker link to it."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
TRACKER_DOC = REPO_ROOT / "docs" / "ops" / "DURABLE_TRACKING_ISSUES.md"
DRIFT_DOC = TRACKER_DOC.with_name("CONSUMER_REPO_MAINTENANCE.md")
CHECKER = REPO_ROOT / "scripts" / "consumer_sync" / "check_consumer_sync_drift.py"
HEALTH_68 = REPO_ROOT / ".github" / "workflows" / "health-68-consumer-sync-drift.yml"

_SECTION_2210 = re.compile(
    r"- \*\*#2210(?: / [^*]+)?\*\* —.*?(?=\n- \*\*#|\n### |\n## |\Z)",
    re.DOTALL,
)


def _section_2210(text: str) -> str:
    match = _SECTION_2210.search(text)
    assert match, "DURABLE_TRACKING_ISSUES.md is missing the #2210 alert section"
    return match.group(0)


def _drift_coverage_section() -> str:
    text = DRIFT_DOC.read_text(encoding="utf-8")
    start = text.index("### Drift coverage states\n")
    end = text.index("\n### ", start + 1)
    return text[start:end]


def _per_repo_states() -> set[str]:
    """Every value the checker assigns to a per-repo `state` key."""
    source = CHECKER.read_text(encoding="utf-8")
    return set(re.findall(r"[\"']state[\"']:\s*[\"']([a-z_]+)[\"']", source))


def test_drift_guide_documents_every_state_the_checker_emits() -> None:
    section = _drift_coverage_section()
    documented = set(re.findall(r"\| `([a-z_]+)` \|", section))
    emitted = _per_repo_states() | {"converged"}

    assert emitted == {
        "blocked",
        "converged",
        "covered",
        "pending_delivery",
        "stuck",
        "unknown",
        "untracked_drift",
    }, "the checker state contract changed; update this gate and the alert documentation"
    assert documented == emitted, (
        f"doc/code state mismatch in the drift coverage table: "
        f"extra={sorted(documented - emitted)} missing={sorted(emitted - documented)}"
    )


def test_alert_doc_and_workflow_define_clean_run_closure() -> None:
    section = _section_2210(TRACKER_DOC.read_text(encoding="utf-8"))
    workflow = HEALTH_68.read_text(encoding="utf-8")
    assert "schedule:" in workflow, "Health 68 must declare a daily schedule trigger"
    assert "CONSUMER_REPO_MAINTENANCE.md#drift-coverage-states" in section
    assert "A clean fleet comparison closes the alert." in " ".join(
        _drift_coverage_section().split()
    )
    assert "resolve-drift:" in workflow
    assert "inputs.repos == ''" in workflow.split("resolve-drift:", 1)[1]
    assert "state: 'closed'" in workflow


def test_drift_guide_states_that_covered_drift_is_silent() -> None:
    section = _drift_coverage_section()
    assert re.search(r"^\| `covered` \|[^\n|]+\| No \|", section, re.MULTILINE)
    assert "Covered drift exits zero and stays out of alert comments." in section


def test_drift_guide_red_signal_includes_comparison_errors() -> None:
    section = _drift_coverage_section()
    assert re.search(r"^\| `blocked` \|[^\n|]+comparison[^\n|]+\| Yes \|", section, re.MULTILINE)
    assert "Blocking drift fails the comparison" in section
