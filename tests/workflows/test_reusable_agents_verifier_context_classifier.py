"""Verifier context build must classify channels without LLM Python setup."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/reusable-agents-verifier.yml"


def test_context_build_uses_dependency_light_classifier() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert text.count("Setup Python for verifier context") == 0
    step = text.split("- name: Build verifier context", 1)[1].split("\n      - name:", 1)[0]
    assert step.count("requirements-llm.txt") == 0
    assert step.count("VERIFIER_EVIDENCE_CLASSIFIER") == 1
    assert step.count("classify_collector_required_channels.py") == 1
    assert step.count("PYTHONPATH") == 0
