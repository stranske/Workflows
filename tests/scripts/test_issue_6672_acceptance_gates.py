"""Issue #6672 acceptance criteria must expose extractable deterministic gates.

Legacy prose named only the node named test inside backticks, so keepalive ran a
pass-only gate and never exercised the deliberate-break proof. Canonical copy
names the pytest that records baseline pass, whole-log scan fail, and restore pass.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from scripts.keepalive_cancelled_gate_rate_limit_acceptance import (
    DELIBERATE_BREAK_GATE,
    ISSUE_6672_PR_ACCEPTANCE_CRITERIA,
    issue_body_with_keepalive_gates,
    pr_body_with_keepalive_gates,
)
from scripts.runner_lib.acceptance_gate import (
    Command,
    extract_commands,
    resolve_acceptance_markdown,
)
from scripts.runner_lib.keepalive_canonical_acceptance import patch_pr_body_for_extractable_gates

REPO_ROOT = Path(__file__).resolve().parents[2]

ISSUE_6672_LEGACY_ACCEPTANCE = """
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

- [ ] Recorded transcript shows `node --test --test-name-pattern="script text in a cancelled Gate log is not a rate limit" .github/scripts/__tests__/keepalive-loop.test.js` passes on `main`, fails under the deliberate break, and passes after restore.
"""


def test_issue_6672_legacy_acceptance_exposes_only_node_gate() -> None:
    assert extract_commands(ISSUE_6672_LEGACY_ACCEPTANCE) == [
        Command(
            0,
            'node --test --test-name-pattern="script text in a cancelled Gate log is not a rate limit" .github/scripts/__tests__/keepalive-loop.test.js',
        )
    ]


def test_issue_6672_pr_acceptance_exposes_pytest_deliberate_break_gate() -> None:
    assert extract_commands(ISSUE_6672_PR_ACCEPTANCE_CRITERIA) == [
        Command(0, DELIBERATE_BREAK_GATE),
    ]


def test_patch_pr_6672_legacy_acceptance_upgrades_to_pytest_gate() -> None:
    patched = patch_pr_body_for_extractable_gates(6672, ISSUE_6672_LEGACY_ACCEPTANCE)
    assert patched != ISSUE_6672_LEGACY_ACCEPTANCE
    assert extract_commands(patched) == [Command(0, DELIBERATE_BREAK_GATE)]


def test_resolve_acceptance_markdown_upgrades_issue_6672_legacy_prose() -> None:
    resolved = resolve_acceptance_markdown(ISSUE_6672_LEGACY_ACCEPTANCE, 6672)
    assert extract_commands(resolved) == [Command(0, DELIBERATE_BREAK_GATE)]


def test_issue_6672_documented_gate_command_passes() -> None:
    gate_env = {**os.environ, "PYTEST_ADDOPTS": ""}
    completed = subprocess.run(
        DELIBERATE_BREAK_GATE,
        cwd=REPO_ROOT,
        shell=True,
        check=False,
        env=gate_env,
    )
    assert completed.returncode == 0, DELIBERATE_BREAK_GATE


def test_issue_6672_issue_and_pr_patchers_agree_on_gate() -> None:
    legacy = "## Acceptance Criteria\n" + ISSUE_6672_LEGACY_ACCEPTANCE.strip().split("\n", 3)[-1]
    issue_patched = issue_body_with_keepalive_gates(legacy)
    pr_patched = pr_body_with_keepalive_gates(ISSUE_6672_LEGACY_ACCEPTANCE)
    assert extract_commands(issue_patched) == extract_commands(pr_patched)
