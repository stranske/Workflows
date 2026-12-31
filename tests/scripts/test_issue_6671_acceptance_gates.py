"""Issue #6671 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match ``acceptance_gate.COMMAND_PREFIX``.
When linked issue/PR prose has no runnable gates, ``resolve_acceptance_markdown`` loads
``ISSUE_6671_ACCEPTANCE_CRITERIA`` from this module (``acceptance_gate`` whitelist).

Manual break-and-revert for ``test_core_labels_are_documented`` is recorded in
``agents/cursor-6671.md``. In-repo guards
``test_registration_table_missing_maint68_row_is_reported`` and
``test_missing_sync_delivery_label_is_reported`` prove removed registration and
``sync:delivery-*`` rows are reported. The Maint 68 registration gate shipped on
``main`` in #6678; its former deliberate-break marker was retired once ``origin/main``
satisfied ``test_registration_table_lists_maint68_scoped_receipt``.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from scripts.runner_lib.acceptance_gate import (
    Command,
    extract_commands,
    resolve_acceptance_markdown,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

# Gate subprocesses must not inherit CI PYTEST_ADDOPTS (xdist/loadgroup); see issue #6130.
_PYTEST_GATE_ADDOPTS = "-o addopts="

pytestmark = pytest.mark.xdist_group("issue-6671-acceptance-gates")

_REGISTRATION_GATE = (
    "python -m pytest tests/docs/test_labels_template_sync.py::"
    f"test_registration_table_lists_maint68_scoped_receipt {_PYTEST_GATE_ADDOPTS}"
)
_CORE_LABELS_GATE = (
    "python -m pytest tests/docs/test_operating_facts_match_code.py::"
    f"test_core_labels_are_documented {_PYTEST_GATE_ADDOPTS}"
)
_SYNC_LABEL_GUARD = (
    "python -m pytest tests/docs/test_operating_facts_match_code.py::"
    f'test_missing_sync_delivery_label_is_reported[sync:delivery-staging] {_PYTEST_GATE_ADDOPTS}'
)
_ISSUE_OPERATOR_LINKS_GATE = (
    f"python -m pytest tests/docs/test_operator_doc_links.py {_PYTEST_GATE_ADDOPTS}"
)
_RUNTIME_AC_OPERATOR_LINKS_GATE = (
    f"python3 -m pytest -p no:cov tests/docs/test_operator_doc_links.py {_PYTEST_GATE_ADDOPTS}"
)
_OPERATOR_LINKS_GATE = (
    f'python -m pytest tests/docs/test_operator_doc_links.py -m "not slow" {_PYTEST_GATE_ADDOPTS}'
)
_REGISTRATION_BREAK_GUARD = (
    "python -m pytest tests/docs/test_labels_template_sync.py::"
    f"test_registration_table_missing_maint68_row_is_reported {_PYTEST_GATE_ADDOPTS}"
)


def _gate_subprocess_env() -> dict[str, str]:
    return {**os.environ, "PYTEST_ADDOPTS": ""}

ISSUE_6671_ACCEPTANCE_CRITERIA = f"""
## Acceptance Criteria

- [ ] `{_REGISTRATION_GATE}` passes: the Maint 68 scoped receipt helper and unit test appear in the `Registration updates and checks` table, and `{_REGISTRATION_BREAK_GUARD}` proves a removed registration row is reported (break-and-revert transcript in `agents/cursor-6671.md`).
- [ ] `{_CORE_LABELS_GATE}` passes on `main`, and `{_SYNC_LABEL_GUARD}` proves a removed `sync:delivery-staging` row is reported (break-and-revert transcript in `agents/cursor-6671.md`).
- [ ] `{_ISSUE_OPERATOR_LINKS_GATE}` passes after updating stale script references in the cited operator documents.
- [ ] `{_RUNTIME_AC_OPERATOR_LINKS_GATE}` passes (Orchestrator runtime acceptance command).
"""

ISSUE_6671_PR_ACCEPTANCE_CRITERIA = f"""
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `{_REGISTRATION_GATE}` passes: the Maint 68 scoped receipt helper and unit test appear in the `Registration updates and checks` table, and `{_REGISTRATION_BREAK_GUARD}` proves a removed registration row is reported (break-and-revert transcript in `agents/cursor-6671.md`).
- [ ] `{_CORE_LABELS_GATE}` passes on `main`, and `{_SYNC_LABEL_GUARD}` proves a removed `sync:delivery-staging` row is reported (break-and-revert transcript in `agents/cursor-6671.md`).
- [ ] `{_ISSUE_OPERATOR_LINKS_GATE}` passes after updating stale script references in the cited operator documents.
- [ ] `{_RUNTIME_AC_OPERATOR_LINKS_GATE}` passes (Orchestrator runtime acceptance command).
"""

ISSUE_6671_LEGACY_ACCEPTANCE_CRITERIA = f"""
## Acceptance Criteria

- [ ] `docs/ops/CONSUMER_REPO_MAINTENANCE.md` `Registration updates and checks` table includes `.github/scripts/consumer_sync/maint68_scoped_receipt.js` and `maint68-scoped-receipt.test.js`.
- [ ] `{_CORE_LABELS_GATE}` passes on `main` and fails when one core label entry is temporarily removed from `docs/LABELS.md` (break-and-revert transcript recorded).
- [ ] `{_ISSUE_OPERATOR_LINKS_GATE}` passes after updating the stale script references in the cited docs.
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
        Command(2, _ISSUE_OPERATOR_LINKS_GATE),
        Command(3, _RUNTIME_AC_OPERATOR_LINKS_GATE),
    ]


def test_issue_6671_pr_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6671_PR_ACCEPTANCE_CRITERIA) == [
        Command(0, _REGISTRATION_GATE),
        Command(0, _REGISTRATION_BREAK_GUARD),
        Command(1, _CORE_LABELS_GATE),
        Command(1, _SYNC_LABEL_GUARD),
        Command(2, _ISSUE_OPERATOR_LINKS_GATE),
        Command(3, _RUNTIME_AC_OPERATOR_LINKS_GATE),
    ]


def test_issue_6671_legacy_acceptance_yields_partial_deterministic_gates() -> None:
    assert extract_commands(ISSUE_6671_LEGACY_ACCEPTANCE_CRITERIA) == [
        Command(1, _CORE_LABELS_GATE),
        Command(2, _ISSUE_OPERATOR_LINKS_GATE),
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
        _ISSUE_OPERATOR_LINKS_GATE,
        _RUNTIME_AC_OPERATOR_LINKS_GATE,
    ]
    for command in commands:
        completed = subprocess.run(
            command.command,
            cwd=REPO_ROOT,
            shell=True,
            check=False,
            env=_gate_subprocess_env(),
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
        _ISSUE_OPERATOR_LINKS_GATE,
        _RUNTIME_AC_OPERATOR_LINKS_GATE,
    ]
    for command in commands:
        completed = subprocess.run(
            command.command,
            cwd=REPO_ROOT,
            shell=True,
            check=False,
            env=_gate_subprocess_env(),
        )
        assert completed.returncode == 0, command.command


def test_issue_6671_runtime_ac_and_registration_gates_remain_extractable() -> None:
    commands = extract_commands(ISSUE_6671_ACCEPTANCE_CRITERIA)
    by_command = {command.command for command in commands}
    assert _REGISTRATION_GATE in by_command
    assert _RUNTIME_AC_OPERATOR_LINKS_GATE in by_command
    assert _ISSUE_OPERATOR_LINKS_GATE in by_command


def test_issue_6671_documented_gate_commands_pass() -> None:
    for gate in (
        _REGISTRATION_GATE,
        _REGISTRATION_BREAK_GUARD,
        _CORE_LABELS_GATE,
        _SYNC_LABEL_GUARD,
        _ISSUE_OPERATOR_LINKS_GATE,
        _RUNTIME_AC_OPERATOR_LINKS_GATE,
        _OPERATOR_LINKS_GATE,
    ):
        completed = subprocess.run(
            gate,
            cwd=REPO_ROOT,
            shell=True,
            check=False,
            env=_gate_subprocess_env(),
        )
        assert completed.returncode == 0, gate


def test_issue_6671_registration_break_guard_passes() -> None:
    """In-repo guard replaces the archival deliberate-break marker (retired on main)."""
    completed = subprocess.run(
        _REGISTRATION_BREAK_GUARD,
        cwd=REPO_ROOT,
        shell=True,
        check=False,
        env=_gate_subprocess_env(),
    )
    assert completed.returncode == 0, _REGISTRATION_BREAK_GUARD
