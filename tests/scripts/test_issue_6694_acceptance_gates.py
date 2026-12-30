"""Issue #6694 acceptance criteria must expose extractable deterministic gates.

Corpus-trial helper regressions are enforced via one named pytest gate; operator
adjudication and conditional registry promotion stay outside keepalive gates.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from scripts.runner_lib.acceptance_gate import (
    Command,
    extract_commands,
    resolve_acceptance_markdown,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

_CORPUS_HELPER_TESTS = (
    "tests/tools/test_apply_verifier_corpus_registry_promotion.py "
    "tests/tools/test_verifier_corpus_fetch_run.py "
    "tests/tools/test_verifier_corpus_trial_status.py "
    "tests/tools/test_dispatch_verifier_corpus_trial.py "
    "tests/tools/test_check_model_pins.py"
)
CORPUS_HELPER_REGRESSION_GATE = f"python3 -m pytest {_CORPUS_HELPER_TESTS}"

ISSUE_6694_PR_ACCEPTANCE_CRITERIA = f"""
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] `{CORPUS_HELPER_REGRESSION_GATE}` passes with regression tests for all four helper fixes.
"""

ISSUE_6694_LEGACY_ACCEPTANCE_NO_GATES = """
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Blind session adjudication is applied and `config/model_registry.json:selections[1]` may promote when the corpus report MEETS.
"""


def test_issue_6694_pr_acceptance_exposes_pytest_gate() -> None:
    assert extract_commands(ISSUE_6694_PR_ACCEPTANCE_CRITERIA) == [
        Command(0, CORPUS_HELPER_REGRESSION_GATE),
    ]


def test_issue_6694_legacy_acceptance_without_gates_resolves_to_pytest_gate() -> None:
    resolved = resolve_acceptance_markdown(ISSUE_6694_LEGACY_ACCEPTANCE_NO_GATES, 6694)
    assert extract_commands(resolved) == [Command(0, CORPUS_HELPER_REGRESSION_GATE)]


def test_issue_6694_documented_regression_gate_passes() -> None:
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    completed = subprocess.run(
        CORPUS_HELPER_REGRESSION_GATE,
        cwd=REPO_ROOT,
        shell=True,
        check=False,
        env=gate_env,
    )
    assert completed.returncode == 0, CORPUS_HELPER_REGRESSION_GATE
