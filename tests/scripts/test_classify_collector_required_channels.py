"""Collector channel classifier matches pr_verifier grammar exports."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLASSIFIER = ROOT / "scripts/verifier/classify_collector_required_channels.py"
GRAMMAR = ROOT / "scripts/verifier/evidence_channel_grammar.py"

REQUIRED_REEXPORTS = (
    "_EVIDENCE_CACHE_MAX_CHARS",
    "_cached_evidence_channels",
    "_cached_evidence_normalization",
    "_cached_evidence_options",
    "_cached_normalized_evidence_channels",
    "_classify_evidence_channels",
    "_classify_normalized_evidence_channels",
    "_normalize_bare_artifact_destinations",
    "_normalize_capability_deliveries",
    "_normalize_evidence_acceptance",
    "_normalize_evidence_source_filename_qualifiers",
    "_normalize_plain_artifact_destinations",
    "_normalize_relative_review_presence",
    "_normalize_review_comment_destinations",
    "_normalize_review_content_qualifiers",
    "_required_evidence_channels",
    "_required_evidence_options",
)


def _classify(acceptance: str) -> list[str]:
    completed = subprocess.run(
        [sys.executable, str(CLASSIFIER)],
        input=acceptance,
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout.strip())


def test_classifier_matches_pr_verifier_for_artifact_and_comment_duties() -> None:
    from scripts.langchain import pr_verifier

    artifact = "- [ ] Evidence must be uploaded as a workflow artifact."
    comment = "- [ ] Evidence must be posted in a PR comment."
    assert _classify(artifact) == ["artifacts"]
    assert _classify(comment) == ["comments"]
    assert pr_verifier._required_evidence_channels(artifact) == {"artifacts"}
    assert pr_verifier._required_evidence_channels(comment) == {"comments"}


def test_grammar_module_is_stdlib_only_and_reexported_by_pr_verifier() -> None:
    from scripts.langchain import pr_verifier
    from scripts.verifier import evidence_channel_grammar

    tree = ast.parse(GRAMMAR.read_text(encoding="utf-8"))
    imported_roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_roots.update(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_roots.add(node.module.split(".", 1)[0])
    assert imported_roots <= sys.stdlib_module_names

    for name in REQUIRED_REEXPORTS:
        assert hasattr(pr_verifier, name), f"pr_verifier missing {name}"
        assert getattr(pr_verifier, name) is getattr(evidence_channel_grammar, name)


def test_classifier_json_array_preserves_nested_optional_heading_scope() -> None:
    section = (
        "## Acceptance Criteria\n\n### Optional evidence\n\n"
        "- [ ] Evidence must be uploaded as a workflow artifact.\n\n"
        "## Required duties\n\n- [ ] Evidence must be posted in a PR comment."
    )
    completed = subprocess.run(
        [sys.executable, str(CLASSIFIER)],
        input=json.dumps([section]),
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(completed.stdout.strip()) == ["comments"]


def test_classifier_preserves_generic_overall_without_mandatory_channel() -> None:
    assert _classify("- [ ] Provide evidence of the fix.") == ["overall"]
