"""Issue #6133 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match acceptance_gate.COMMAND_PREFIX.
Name runnable ``pytest`` commands in the PR acceptance section so rounds do not
record ``0/0`` gates.
"""

from __future__ import annotations

from scripts.runner_lib.acceptance_gate import Command, extract_commands

ISSUE_6133_ACCEPTANCE_CRITERIA = """
## Cross-repo order
1. **Land first:** stranske/Workflows (this PR on ``main``) — canonical ``scripts/validate_run_contract.py`` and ``docs/contracts/run-contract-v1.md``.
2. **Pin:** stranske/Ready consumes the synced copy via Maint manifest sync (``.github/sync-manifest.yml``); no Ready code change is required after Ready#792.
3. **After merge:** run Maint sync to Ready so its copy matches Workflows; Ready#792 tests must stay green on the sync PR.

## Acceptance Criteria
- [ ] `pytest tests/scripts/test_validate_run_contract.py::test_rejected_ingest_diagnostics_omit_values -m "not slow"` passes: marker absent from stdout, stderr, and `--report-json`; validator keyword and JSON pointer present.
- [ ] `pytest tests/scripts/test_validate_run_contract.py::test_deliberate_break_consumer_ingest_restoring_e_message_leaks_marker -m "not slow"` covers the deliberate-break: restoring jsonschema ``e.message`` in consumer ingest diagnostics leaks the marker again.
- [ ] `pytest tests/scripts/test_validate_run_contract.py::test_sync_delivered_validate_run_contract_ready_792_gates -m "not slow"` passes on a maint-68-style copy of ``scripts/validate_run_contract.py`` (Ready#792 sync canary parity).
"""

PRIMARY_GATE = (
    "pytest tests/scripts/test_validate_run_contract.py::"
    'test_rejected_ingest_diagnostics_omit_values -m "not slow"'
)
DELIBERATE_BREAK_GATE = (
    "pytest tests/scripts/test_validate_run_contract.py::"
    'test_deliberate_break_consumer_ingest_restoring_e_message_leaks_marker -m "not slow"'
)
SYNC_READY_792_GATE = (
    "pytest tests/scripts/test_validate_run_contract.py::"
    'test_sync_delivered_validate_run_contract_ready_792_gates -m "not slow"'
)


def test_issue_6133_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6133_ACCEPTANCE_CRITERIA) == [
        Command(0, PRIMARY_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(2, SYNC_READY_792_GATE),
    ]
