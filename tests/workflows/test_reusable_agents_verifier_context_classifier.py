"""Verifier context build must classify channels without LLM Python setup."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/reusable-agents-verifier.yml"


def test_context_build_uses_dependency_light_classifier() -> None:
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["verifier"]["steps"]
    step_names = [step.get("name", "") for step in steps]
    assert "Setup Python for verifier context" not in step_names

    context_steps = [step for step in steps if step.get("name") == "Build verifier context"]
    assert len(context_steps) == 1
    step = context_steps[0]
    env = step.get("env") or {}
    assert (
        env.get("VERIFIER_EVIDENCE_CLASSIFIER")
        == "python3 scripts/verifier/classify_collector_required_channels.py"
    )
    assert "PYTHONPATH" not in env
    script = str((step.get("with") or {}).get("script") or "")
    assert "requirements-llm.txt" not in script
