"""Issue #6358 acceptance criteria must expose extractable deterministic gates.

Keepalive only runs checkbox backticks that match ``acceptance_gate.COMMAND_PREFIX``.
The PR acceptance section must name runnable ``pytest`` commands (not bare node ids)
so rounds do not record ``0/0`` gates. Keepalive substitutes this module when linked
issue prose has no runnable gates (``acceptance_gate.resolve_acceptance_markdown``).
Copy ``ISSUE_6358_PR_ACCEPTANCE_CRITERIA`` into GitHub issue/PR bodies when refreshing
acceptance manually.

Enforcement: ``scripts/repo_review_round2_runner.py`` — ``_resolution_without_extend_merge``
and ``synthesize_converged`` keep monthly ``scope: extend`` proposals in
``extend_candidates``; upload requires ``--extend-pick``.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

from scripts.issue_6358_acceptance import (
    DELIBERATE_BREAK_GATE,
    ISSUE_6358_ACCEPTANCE_CRITERIA,
    ISSUE_6358_PR_ACCEPTANCE_CRITERIA,
    MONTHLY_EXTEND_GATE,
    issue_body_with_keepalive_gates,
)
from scripts.runner_lib.acceptance_gate import (
    Command,
    extract_commands,
    resolve_acceptance_markdown,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _gate_env(temp_root: Path) -> dict[str, str]:
    """Give the inner pytest its own temp folder.

    With a shared one it fails while both runs clear the same ``pytest-of-<user>`` leftovers.
    """
    root = str(temp_root)
    return {**os.environ, "PYTEST_ADDOPTS": "", "TMPDIR": root, "PYTEST_DEBUG_TEMPROOT": root}


def _run_documented_gate(command: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run a documented ``pytest ...`` gate with the active interpreter."""
    prefix = "pytest "
    if not command.startswith(prefix):
        raise ValueError(f"expected pytest gate command, got: {command!r}")
    args = shlex.split(command[len(prefix) :])
    return subprocess.run(
        [sys.executable, "-m", "pytest", *args],
        cwd=REPO_ROOT,
        check=False,
        env=env,
    )


ISSUE_6358_LEGACY_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria

- [ ] Either a merged fix includes a passing regression test for `scripts/repo_review_round2_runner.py` that verifies monthly extensions require `--extend-pick`, or a closing comment cites the code or test showing that monthly extensions already require `--extend-pick`.
"""


def test_issue_6358_tasks_only_body_yields_pytest_gates() -> None:
    patched = issue_body_with_keepalive_gates("## Tasks\n- [ ] Review\n")
    assert extract_commands(patched) == [
        Command(0, MONTHLY_EXTEND_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_issue_6358_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6358_ACCEPTANCE_CRITERIA) == [
        Command(0, MONTHLY_EXTEND_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_issue_6358_pr_acceptance_exposes_pytest_gates() -> None:
    assert extract_commands(ISSUE_6358_PR_ACCEPTANCE_CRITERIA) == [
        Command(0, MONTHLY_EXTEND_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
    ]


def test_issue_6358_legacy_acceptance_yields_no_deterministic_gates() -> None:
    """Regression: merge-or-comment prose is not runnable as keepalive gates."""
    assert extract_commands(ISSUE_6358_LEGACY_ACCEPTANCE_CRITERIA) == []


def test_the_inner_pytest_keeps_its_temp_files_to_itself(tmp_path: Path) -> None:
    inner = tmp_path / "test_where.py"
    inner.write_text(
        "def test_where(tmp_path):\n    assert tmp_path.parts[:%d] == %r\n"
        % (len(tmp_path.parts), tmp_path.parts),
        encoding="utf-8",
    )
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(inner)]
    result = subprocess.run(command, cwd=tmp_path, env=_gate_env(tmp_path), check=False)
    assert result.returncode == 0


def test_issue_6358_documented_gate_commands_pass(tmp_path: Path) -> None:
    """Keepalive runs the same pytest commands named in ISSUE_6358_ACCEPTANCE_CRITERIA."""
    gate_env = _gate_env(tmp_path)
    for gate in (MONTHLY_EXTEND_GATE, DELIBERATE_BREAK_GATE):
        completed = _run_documented_gate(gate, gate_env)
        assert completed.returncode == 0, gate


def test_issue_6358_legacy_acceptance_resolves_to_passing_regression_gates(tmp_path: Path) -> None:
    """Legacy PR prose ('merged fix includes passing regression test') maps to runnable gates."""
    resolved = resolve_acceptance_markdown(ISSUE_6358_LEGACY_ACCEPTANCE_CRITERIA, 6358)
    commands = extract_commands(resolved)
    assert [command.command for command in commands] == [
        MONTHLY_EXTEND_GATE,
        DELIBERATE_BREAK_GATE,
    ]
    gate_env = _gate_env(tmp_path)
    for command in commands:
        completed = _run_documented_gate(command.command, gate_env)
        assert completed.returncode == 0, command.command
