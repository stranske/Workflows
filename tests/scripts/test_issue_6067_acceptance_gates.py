"""Issue #6067 acceptance criteria must expose extractable deterministic gates."""

from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

import pytest
from scripts import check_deliberate_break as deliberate_break
from scripts import issue_6067_acceptance as acceptance
from scripts.check_deliberate_break import VERDICT_PASS
from scripts.runner_lib.acceptance_gate import Command, extract_commands

REPO_ROOT = Path(__file__).resolve().parents[2]
# main immediately before #6254 landed the comparison_verdict fix. Once the fix is on
# origin/main, comparing against origin/main can only read HOLLOW, so the proof is
# bound to this immutable pre-fix revision (CI deepens history past it).
PRE_FIX_BASE = "bdb5f4e5a2a93784d6f52c801e04248a008ce393"

CONCERN_SURVIVES_GATE = (
    "pytest tests/scripts/pr_verifier/test_pr_verifier_file_chunks.py::"
    'test_recorded_concern_survives_an_unparseable_sibling_reply -m "not slow"'
)
UNPARSEABLE_NO_CONCERNS_GATE = (
    "pytest tests/scripts/pr_verifier/test_pr_verifier_file_chunks.py::"
    'test_unparseable_reply_without_concerns_stays_unverifiable -m "not slow"'
)
DELIBERATE_BREAK_GATE = (
    "pytest tests/scripts/test_issue_6067_acceptance_gates.py::"
    'test_issue_6067_deliberate_break_proof -m "not slow"'
)


def test_issue_6067_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(acceptance.PR_ACCEPTANCE_CRITERIA_SECTION) == [
        Command(0, CONCERN_SURVIVES_GATE),
        Command(1, UNPARSEABLE_NO_CONCERNS_GATE),
        Command(2, DELIBERATE_BREAK_GATE),
    ]


def test_issue_6067_legacy_named_test_wording_yields_no_gates() -> None:
    legacy = """
### Acceptance Criteria
- [ ] Named test: `tests/scripts/pr_verifier/test_pr_verifier_file_chunks.py::test_recorded_concern_survives_an_unparseable_sibling_reply` asserts CONCERNS.
"""
    assert extract_commands(legacy) == []


def test_issue_6067_pr_body_patch_replaces_acceptance_section() -> None:
    legacy = """
### Tasks
- [x] Fix comparison_verdict.

### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Named test: `tests/scripts/pr_verifier/test_pr_verifier_file_chunks.py::test_recorded_concern_survives_an_unparseable_sibling_reply` asserts CONCERNS.
- [ ] Named test: `tests/scripts/pr_verifier/test_pr_verifier_file_chunks.py::test_unparseable_reply_without_concerns_stays_unverifiable`.
- [ ] Deliberate break and revert — require `not result.error` again; the first named test fails; restore the change and it passes.
"""
    patched = acceptance.pr_body_with_keepalive_gates(legacy)
    assert extract_commands(patched) == [
        Command(0, CONCERN_SURVIVES_GATE),
        Command(1, UNPARSEABLE_NO_CONCERNS_GATE),
        Command(2, DELIBERATE_BREAK_GATE),
    ]
    assert "Deliberate break and revert" not in patched


@pytest.mark.parametrize(
    "command",
    [CONCERN_SURVIVES_GATE, UNPARSEABLE_NO_CONCERNS_GATE],
)
def test_issue_6067_canonical_gate_commands_pass_on_repository(command: str) -> None:
    completed = subprocess.run(
        [*shlex.split(command), "-q"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr


def _fix_already_on_base(base: str) -> bool:
    """True once #6067's change is in ``base``, which leaves no pre-fix base to break."""
    probe = subprocess.run(
        ["git", "cat-file", "-e", f"{base}:scripts/issue_6067_acceptance.py"],
        cwd=REPO_ROOT,
        capture_output=True,
        check=False,
    )
    return probe.returncode == 0


def test_issue_6067_deliberate_break_proof() -> None:
    if _fix_already_on_base("origin/main"):
        pytest.skip(
            "#6067 fix is on origin/main; the base-vs-head break proof applies pre-merge only"
        )
    spec = deliberate_break.parse_deliberate_break_spec(acceptance.PR_ACCEPTANCE_CRITERIA_SECTION)
    assert spec is not None
    result = deliberate_break.verify_spec(
        spec,
        base=PRE_FIX_BASE,
        head="HEAD",
        cwd=REPO_ROOT,
        enforce_tamper=False,
    )
    assert result.get("verdict") == VERDICT_PASS, result
