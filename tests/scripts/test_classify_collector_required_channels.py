"""Collector channel classifier matches pr_verifier grammar exports."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLASSIFIER = ROOT / "scripts/verifier/classify_collector_required_channels.py"


def _classify(acceptance: str) -> list[str]:
    completed = subprocess.run(
        [sys.executable, str(CLASSIFIER)],
        input=acceptance,
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    import json

    return json.loads(completed.stdout.strip())


def test_classifier_matches_pr_verifier_for_artifact_and_comment_duties() -> None:
    from scripts.langchain import pr_verifier

    artifact = "- [ ] Evidence must be uploaded as a workflow artifact."
    comment = "- [ ] Evidence must be posted in a PR comment."
    assert _classify(artifact) == ["artifacts"]
    assert _classify(comment) == ["comments"]
    assert pr_verifier._required_evidence_channels(artifact) == {"artifacts"}
    assert pr_verifier._required_evidence_channels(comment) == {"comments"}
