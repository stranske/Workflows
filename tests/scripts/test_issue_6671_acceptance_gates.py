"""Issue #6671 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match ``acceptance_gate.COMMAND_PREFIX``.
When linked issue/PR prose has no runnable gates, ``resolve_acceptance_markdown`` loads
``ISSUE_6671_ACCEPTANCE_CRITERIA`` from this module (``acceptance_gate`` whitelist).

Manual break-and-revert for ``test_core_labels_are_documented`` is recorded in
``agents/cursor-6671.md``. In-repo guards
``test_registration_table_missing_maint68_row_is_reported`` and
``test_missing_sync_delivery_label_is_reported`` prove removed registration and
``sync:delivery-*`` rows are reported.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from scripts.runner_lib.acceptance_gate import (
    Command,
    extract_commands,
    resolve_acceptance_markdown,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _git_ref_available(ref: str) -> bool:
    completed = subprocess.run(
        ["git", "rev-parse", "--verify", f"{ref}^{{commit}}"],
        cwd=REPO_ROOT,
        capture_output=True,
        check=False,
    )
    return completed.returncode == 0


_REGISTRATION_GATE = (
    "python -m pytest tests/docs/test_labels_template_sync.py::"
    "test_registration_table_lists_maint68_scoped_receipt"
)
_CORE_LABELS_GATE = (
    "python -m pytest tests/docs/test_operating_facts_match_code.py::"
    "test_core_labels_are_documented"
)
_SYNC_LABEL_GUARD = (
    "python -m pytest tests/docs/test_operating_facts_match_code.py::"
    "test_missing_sync_delivery_label_is_reported[sync:delivery-staging]"
)
_OPERATOR_LINKS_GATE = 'python -m pytest tests/docs/test_operator_doc_links.py -m "not slow"'
_REGISTRATION_BREAK_GUARD = (
    "python -m pytest tests/docs/test_labels_template_sync.py::"
    "test_registration_table_missing_maint68_row_is_reported"
)
_REGISTRATION_DELIBERATE_BREAK_MARKER = (
    "<!-- deliberate-break: "
    "test=tests/docs/test_labels_template_sync.py::"
    "test_registration_table_lists_maint68_scoped_receipt "
    "test-file=tests/docs/test_labels_template_sync.py "
    "break-file=docs/ops/CONSUMER_REPO_MAINTENANCE.md -->"
)
# Base ref before #6678 added the Maint 68 scoped receipt registration row (merged on main).
_REGISTRATION_DELIBERATE_BREAK_BASE = "412ad472b^"

ISSUE_6671_ACCEPTANCE_CRITERIA = f"""
## Acceptance Criteria

- [ ] `{_REGISTRATION_GATE}` passes: the Maint 68 scoped receipt helper and unit test appear in the `Registration updates and checks` table, and `{_REGISTRATION_BREAK_GUARD}` proves a removed registration row is reported (break-and-revert transcript in `agents/cursor-6671.md`).
- [ ] `{_CORE_LABELS_GATE}` passes on `main`, and `{_SYNC_LABEL_GUARD}` proves a removed `sync:delivery-staging` row is reported (break-and-revert transcript in `agents/cursor-6671.md`).
- [ ] `{_OPERATOR_LINKS_GATE}` passes after updating stale script references in the cited operator documents.
"""

ISSUE_6671_PR_ACCEPTANCE_CRITERIA = f"""
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `{_REGISTRATION_GATE}` passes: the Maint 68 scoped receipt helper and unit test appear in the `Registration updates and checks` table, and `{_REGISTRATION_BREAK_GUARD}` proves a removed registration row is reported (break-and-revert transcript in `agents/cursor-6671.md`).
- [ ] `{_CORE_LABELS_GATE}` passes on `main`, and `{_SYNC_LABEL_GUARD}` proves a removed `sync:delivery-staging` row is reported (break-and-revert transcript in `agents/cursor-6671.md`).
- [ ] `{_OPERATOR_LINKS_GATE}` passes after updating stale script references in the cited operator documents.
"""

ISSUE_6671_LEGACY_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria

- [ ] `docs/ops/CONSUMER_REPO_MAINTENANCE.md` `Registration updates and checks` table includes `.github/scripts/consumer_sync/maint68_scoped_receipt.js` and `maint68-scoped-receipt.test.js`.
- [ ] `python -m pytest tests/docs/test_operating_facts_match_code.py::test_core_labels_are_documented` passes on `main` and fails when one core label entry is temporarily removed from `docs/LABELS.md` (break-and-revert transcript recorded).
- [ ] `python -m pytest tests/docs/test_operator_doc_links.py` passes after updating the stale script references in the cited docs.
"""

ISSUE_6671_LEGACY_ACCEPTANCE_NO_GATES = """
## Acceptance Criteria

- [ ] `docs/ops/CONSUMER_REPO_MAINTENANCE.md` registration table includes maint68 scoped receipt helper paths.
- [ ] Core labels must stay documented in `docs/LABELS.md` with manual break-and-revert proof.
- [ ] Operator runbook documents must not cite removed scripts or missing paths.
"""


def test_issue_6671_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6671_ACCEPTANCE_CRITERIA) == [
        Command(0, _REGISTRATION_GATE),
        Command(0, _REGISTRATION_BREAK_GUARD),
        Command(1, _CORE_LABELS_GATE),
        Command(1, _SYNC_LABEL_GUARD),
        Command(2, _OPERATOR_LINKS_GATE),
    ]


def test_issue_6671_pr_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6671_PR_ACCEPTANCE_CRITERIA) == [
        Command(0, _REGISTRATION_GATE),
        Command(0, _REGISTRATION_BREAK_GUARD),
        Command(1, _CORE_LABELS_GATE),
        Command(1, _SYNC_LABEL_GUARD),
        Command(2, _OPERATOR_LINKS_GATE),
    ]


def test_issue_6671_legacy_acceptance_yields_partial_deterministic_gates() -> None:
    assert extract_commands(ISSUE_6671_LEGACY_ACCEPTANCE_CRITERIA) == [
        Command(1, _CORE_LABELS_GATE),
        Command(2, "python -m pytest tests/docs/test_operator_doc_links.py"),
    ]


def test_issue_6671_legacy_acceptance_no_gates() -> None:
    assert extract_commands(ISSUE_6671_LEGACY_ACCEPTANCE_NO_GATES) == []


def test_issue_6671_legacy_acceptance_no_gates_resolves_to_passing_gates() -> None:
    resolved = resolve_acceptance_markdown(ISSUE_6671_LEGACY_ACCEPTANCE_NO_GATES, 6671)
    commands = extract_commands(resolved)
    assert [command.command for command in commands] == [
        _REGISTRATION_GATE,
        _REGISTRATION_BREAK_GUARD,
        _CORE_LABELS_GATE,
        _SYNC_LABEL_GUARD,
        _OPERATOR_LINKS_GATE,
    ]
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    for command in commands:
        completed = subprocess.run(
            command.command,
            cwd=REPO_ROOT,
            shell=True,
            check=False,
            env=gate_env,
        )
        assert completed.returncode == 0, command.command


def test_issue_6671_legacy_acceptance_resolves_to_passing_gates() -> None:
    """Partial legacy gates (2/4) must upgrade to the full canonical gate set."""
    resolved = resolve_acceptance_markdown(ISSUE_6671_LEGACY_ACCEPTANCE_CRITERIA, 6671)
    commands = extract_commands(resolved)
    assert [command.command for command in commands] == [
        _REGISTRATION_GATE,
        _REGISTRATION_BREAK_GUARD,
        _CORE_LABELS_GATE,
        _SYNC_LABEL_GUARD,
        _OPERATOR_LINKS_GATE,
    ]
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    for command in commands:
        completed = subprocess.run(
            command.command,
            cwd=REPO_ROOT,
            shell=True,
            check=False,
            env=gate_env,
        )
        assert completed.returncode == 0, command.command


def test_issue_6671_documented_gate_commands_pass() -> None:
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    for gate in (
        _REGISTRATION_GATE,
        _REGISTRATION_BREAK_GUARD,
        _CORE_LABELS_GATE,
        _SYNC_LABEL_GUARD,
        _OPERATOR_LINKS_GATE,
    ):
        completed = subprocess.run(
            gate,
            cwd=REPO_ROOT,
            shell=True,
            check=False,
            env=gate_env,
        )
        assert completed.returncode == 0, gate


def test_issue_6671_registration_break_guard_passes() -> None:
    """In-repo guard replaces the archival deliberate-break marker (now hollow on main)."""
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    completed = subprocess.run(
        _REGISTRATION_BREAK_GUARD,
        cwd=REPO_ROOT,
        shell=True,
        check=False,
        env=gate_env,
    )
    assert completed.returncode == 0, _REGISTRATION_BREAK_GUARD


@pytest.mark.skipif(
    not _git_ref_available("origin/main"),
    reason="deliberate-break archive needs origin/main (unavailable in Gate shallow checkout)",
)
def test_issue_6671_registration_deliberate_break_marker_passes(tmp_path: Path) -> None:
    pr_body = (
        "## Acceptance Criteria\n\n"
        f"- [ ] `{_REGISTRATION_GATE}` with table row present. {_REGISTRATION_DELIBERATE_BREAK_MARKER}\n"
    )
    body_file = tmp_path / "pr-body.md"
    body_file.write_text(pr_body, encoding="utf-8")
    github_output = tmp_path / "github-output"
    completed = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "check_deliberate_break.py"),
            "--pr-body-file",
            str(body_file),
            "--base",
            _REGISTRATION_DELIBERATE_BREAK_BASE,
            # Tamper-check needs base..head history; Gate shallow checkout is depth-1.
            "--no-tamper-check",
        ],
        cwd=REPO_ROOT,
        env={**os.environ, "GITHUB_OUTPUT": str(github_output)},
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    payload = json.loads(completed.stdout)
    assert payload["verdict"] == "PASS", payload
    assert github_output.read_text(encoding="utf-8").splitlines() == [
        "has_marker=true",
        "verdict=PASS",
    ]
