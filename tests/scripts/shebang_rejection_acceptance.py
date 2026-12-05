"""Shared pytest -k selector for issue-3743 shebang-rejection PR acceptance."""

from __future__ import annotations

ACCEPTANCE_PYTEST_K = (
    "test_shebang_rejection_acceptance_run or test_shebang_rejection_archive_bindings "
    "or test_shebang_rejection_delivered_archives or test_shebang_rejection_ignores_new_workflows"
)

REQUIRED_ACCEPTANCE_MODULE_STEMS = (
    "test_shebang_rejection_acceptance_run",
    "test_shebang_rejection_archive_bindings",
    "test_shebang_rejection_delivered_archives",
    "test_shebang_rejection_ignores_new_workflows",
)

# Acceptance criterion 3: Gate success on the same verified head as the focused pytest run.
GATE_HEAD_ACCEPTANCE_PYTEST = (
    "python -m pytest -q tests/scripts/test_shebang_rejection_gate_head.py -p no:asyncio"
)
