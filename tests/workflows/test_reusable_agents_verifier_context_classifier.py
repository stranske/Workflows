"""Verifier context build must classify channels without LLM Python setup."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/reusable-agents-verifier.yml"


def test_context_build_uses_dependency_light_classifier() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "Setup Python for verifier context" not in text
    step = text.split("- name: Build verifier context", 1)[1].split("\n      - name:", 1)[0]
    assert "requirements-llm.txt" not in step
    assert "VERIFIER_EVIDENCE_CLASSIFIER" in step
    assert "classify_collector_required_channels.py" in step
    assert "PYTHONPATH" not in step
