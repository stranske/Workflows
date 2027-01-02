"""Issue #6868 acceptance criteria expose extractable deterministic pytest gates."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

from scripts.gate_deliberate_break_evidence_acceptance import (
    DELIBERATE_BREAK_REGISTRATION_GATE,
    GATE_LABEL_PERMISSION_GATE,
    ISSUE_6868_ACCEPTANCE_CRITERIA,
    ISSUE_6868_PR_ACCEPTANCE_CRITERIA,
    MANDATORY_ARTIFACT_GATE,
    should_patch_body,
)
from scripts.runner_lib.acceptance_gate import (
    Command,
    extract_commands,
    resolve_acceptance_markdown,
)
from scripts.runner_lib.keepalive_canonical_acceptance import (
    patch_issue_body_for_extractable_gates,
    patch_pr_body_for_extractable_gates,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

ISSUE_6868_LEGACY_ACCEPTANCE_CRITERIA = """
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Named test: add `tests/workflows/test_verifier_gate_deliberate_break_evidence.py::test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present` asserting the collector marks the Gate artifact as `required` when acceptance criteria cite a deliberate-break pytest command.
- [ ] Deliberate-break → revert: temporarily skip registering the new artifact family in `agents_verifier_context.js` → confirm the named test FAILS → revert.
- [ ] Run `python -m pytest -q tests/workflows/test_gate_label_permission.py::test_test_quality_keeps_pull_requests_read_and_exports_the_marker` → exit 0.
"""

ISSUE_6868_LEGACY_ISSUE_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria

- Named test: add `tests/workflows/test_verifier_gate_deliberate_break_evidence.py::test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present` asserting the collector marks the Gate artifact as `required` when acceptance criteria cite a deliberate-break pytest command.
- Deliberate-break → revert: temporarily skip registering the new artifact family in `agents_verifier_context.js` → confirm the named test FAILS → revert.
- Run `python -m pytest -q tests/workflows/test_gate_label_permission.py::test_test_quality_keeps_pull_requests_read_and_exports_the_marker` → exit 0.
"""


def _run_documented_gate(command: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    prefix = "python -m pytest "
    if not command.startswith(prefix):
        raise ValueError(f"expected python -m pytest gate command, got: {command!r}")
    args = shlex.split(command[len(prefix) :])
    return subprocess.run(
        [sys.executable, "-m", "pytest", *args],
        cwd=REPO_ROOT,
        check=False,
        env=env,
    )


def test_issue_6868_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6868_ACCEPTANCE_CRITERIA) == [
        Command(0, MANDATORY_ARTIFACT_GATE),
        Command(1, DELIBERATE_BREAK_REGISTRATION_GATE),
        Command(2, GATE_LABEL_PERMISSION_GATE),
    ]


def test_issue_6868_pr_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6868_PR_ACCEPTANCE_CRITERIA) == [
        Command(0, MANDATORY_ARTIFACT_GATE),
        Command(1, DELIBERATE_BREAK_REGISTRATION_GATE),
        Command(2, GATE_LABEL_PERMISSION_GATE),
    ]


def test_issue_6868_legacy_acceptance_yields_only_gate_label_permission_gate() -> None:
    """Regression: node-id and manual deliberate-break prose are not extractable gates."""
    assert extract_commands(ISSUE_6868_LEGACY_ACCEPTANCE_CRITERIA) == [
        Command(2, GATE_LABEL_PERMISSION_GATE),
    ]


def test_resolve_acceptance_markdown_upgrades_issue_6868_legacy_pr_prose() -> None:
    """Partial legacy PR prose (1/3 gates) must upgrade to all three canonical gates."""
    resolved = resolve_acceptance_markdown(ISSUE_6868_LEGACY_ACCEPTANCE_CRITERIA, 6868)
    assert extract_commands(resolved) == [
        Command(0, MANDATORY_ARTIFACT_GATE),
        Command(1, DELIBERATE_BREAK_REGISTRATION_GATE),
        Command(2, GATE_LABEL_PERMISSION_GATE),
    ]


def test_resolve_acceptance_markdown_upgrades_issue_6868_legacy_issue_bullets() -> None:
    """Partial legacy issue bullet prose (1/3 gates) must upgrade to all three canonical gates."""
    resolved = resolve_acceptance_markdown(ISSUE_6868_LEGACY_ISSUE_ACCEPTANCE_CRITERIA, 6868)
    assert extract_commands(resolved) == [
        Command(0, MANDATORY_ARTIFACT_GATE),
        Command(1, DELIBERATE_BREAK_REGISTRATION_GATE),
        Command(2, GATE_LABEL_PERMISSION_GATE),
    ]


def test_patch_6868_legacy_acceptance_is_idempotent_and_preserves_trailing_markers() -> None:
    body = ISSUE_6868_LEGACY_ACCEPTANCE_CRITERIA.rstrip() + "\n\n<!-- auto-status-summary:end -->\n"
    assert should_patch_body(body) is True
    patched = patch_pr_body_for_extractable_gates(6868, body)
    assert "<!-- auto-status-summary:end -->" in patched
    assert extract_commands(patched) == [
        Command(0, MANDATORY_ARTIFACT_GATE),
        Command(1, DELIBERATE_BREAK_REGISTRATION_GATE),
        Command(2, GATE_LABEL_PERMISSION_GATE),
    ]
    assert should_patch_body(patched) is False
    assert patch_pr_body_for_extractable_gates(6868, patched) == patched
    assert (
        patch_issue_body_for_extractable_gates(6868, ISSUE_6868_ACCEPTANCE_CRITERIA)
        == ISSUE_6868_ACCEPTANCE_CRITERIA
    )


def test_issue_6868_documented_gate_commands_pass() -> None:
    """Keepalive runs the same pytest commands named in ISSUE_6868_PR_ACCEPTANCE_CRITERIA."""
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    for gate in (
        MANDATORY_ARTIFACT_GATE,
        DELIBERATE_BREAK_REGISTRATION_GATE,
        GATE_LABEL_PERMISSION_GATE,
    ):
        completed = _run_documented_gate(gate, gate_env)
        assert completed.returncode == 0, gate
