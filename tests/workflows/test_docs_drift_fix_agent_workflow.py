from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/maint-87-docs-drift-fix-agent.yml"
TEMPLATE = ROOT / "templates/consumer-repo/.github/workflows/maint-87-docs-drift-fix-agent.yml"


def test_docs_drift_workflow_is_exact_synced_and_pinned() -> None:
    source = WORKFLOW.read_text(encoding="utf-8")

    assert TEMPLATE.read_text(encoding="utf-8") == source
    workflow = yaml.safe_load(source)
    uses = [
        step["uses"]
        for job in workflow["jobs"].values()
        for step in job["steps"]
        if "uses" in step and not step["uses"].startswith("./")
    ]
    assert uses
    assert all(re.fullmatch(r".+@[0-9a-f]{40}", reference) for reference in uses)
    assert 'python -m pip install "pyyaml==6.0.3"' in source


def test_docs_drift_workflow_preserves_expected_findings_exit() -> None:
    source = WORKFLOW.read_text(encoding="utf-8")

    assert "agent_status=$?" in source
    assert 'if [ "${agent_status}" -gt 1 ]; then' in source
    assert "cat docs-drift-plan.json" in source


def test_docs_drift_apply_lane_is_not_cancelled() -> None:
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    concurrency = workflow["concurrency"]

    assert APPLY_TRIGGER in concurrency["group"] and "&& 'apply' || 'plan'" in concurrency["group"]
    assert concurrency["cancel-in-progress"] == "${{ !(" + APPLY_TRIGGER + ") }}"
    steps = workflow["jobs"]["docs-drift-fix-agent"]["steps"]
    apply_step = next(step for step in steps if step["name"] == "Create repair issues")
    assert APPLY_TRIGGER in apply_step["if"]
    assert "steps.plan.outputs.findings != '0'" in apply_step["if"]


# Owner decision 2026-12-08: the weekly schedule applies in stranske/Workflows only. Consumer repos
# get this file byte-identical (test above) and must stay report-only on schedule.
APPLY_TRIGGER = (
    "(github.event_name == 'workflow_dispatch' && inputs.apply) || "
    "(github.event_name == 'schedule' && github.repository == 'stranske/Workflows')"
)


def test_scheduled_apply_is_limited_to_workflows_and_labels_a_priority() -> None:
    source = WORKFLOW.read_text(encoding="utf-8")
    steps = yaml.safe_load(source)["jobs"]["docs-drift-fix-agent"]["steps"]
    apply_step = next(step for step in steps if step["name"] == "Create repair issues")
    assert "github.repository == 'stranske/Workflows'" in apply_step["if"]
    assert apply_step["if"].count("github.event_name == 'schedule'") == 1
    assert '--priority-label "priority:normal"' in apply_step["run"]
    assert 'gh label create "priority:normal"' in apply_step["run"]


def test_workflow_scans_all_docs_with_full_history() -> None:
    source = WORKFLOW.read_text(encoding="utf-8")
    steps = yaml.safe_load(source)["jobs"]["docs-drift-fix-agent"]["steps"]
    checkout = next(step for step in steps if step["name"] == "Checkout")
    assert checkout["with"]["fetch-depth"] == 0
    plan_step = next(step for step in steps if step["name"] == "Build repair plan (report-only)")
    apply_step = next(step for step in steps if step["name"] == "Create repair issues")
    for step in (plan_step, apply_step):
        assert step["run"].count("--all-docs") == 1
        assert step["run"].count("--require-history") == 1
