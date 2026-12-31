"""Canonical keepalive acceptance for Agents Gate Pending (#6573)."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ISSUE_NUMBER = 6573
REPO = "stranske/Workflows"

_GATE_ADDOPTS = '-m "not slow"'

PRIMARY_GATE = (
    "python -m pytest tests/workflows/test_gate_pending_status.py::"
    "test_a_head_without_a_gate_run_shows_a_pending_gate "
    f"{_GATE_ADDOPTS}"
)
DELIBERATE_BREAK_GATE = (
    "python -m pytest tests/workflows/test_gate_pending_status.py::"
    "test_deliberate_break_without_absent_status_guard_fails_named_gate "
    f"{_GATE_ADDOPTS}"
)
CONTEXT_GATE = (
    "python -m pytest tests/workflows/test_gate_pending_status.py::"
    "test_gate_and_pending_status_use_one_context "
    f"{_GATE_ADDOPTS}"
)

_DOCUMENTED_GATES = (PRIMARY_GATE, DELIBERATE_BREAK_GATE, CONTEXT_GATE)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_CHECKBOX_LINE_RE = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+)\[[ xX]\](\s+.*)$")
_GATE_MARKERS = tuple(gate.split("::", 1)[-1].split()[0] for gate in _DOCUMENTED_GATES)


@dataclass(frozen=True)
class GateFailure:
    command: str
    exit_code: int
    output_tail: str


@dataclass(frozen=True)
class GateCheckResult:
    passed: bool
    failures: tuple[GateFailure, ...] = ()

    def __bool__(self) -> bool:
        return self.passed


def should_patch_body(body: str) -> bool:
    """#6573 PRs already name runnable pytest gates in acceptance criteria."""
    return False


def pr_body_with_keepalive_gates(body: str) -> str:
    return body


def issue_body_with_keepalive_gates(body: str) -> str:
    return body


def _gate_argv(gate: str) -> list[str]:
    argv = shlex.split(gate)
    if len(argv) >= 3 and argv[0] == "python" and argv[1] == "-m" and argv[2] == "pytest":
        return [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *argv[3:]]
    return argv


def all_documented_gates_pass(env: dict[str, str] | None = None) -> GateCheckResult:
    """Run the three deterministic #6573 acceptance pytest gates."""
    gate_env = {**os.environ, **(env or {})}
    gate_env.pop("PYTEST_ADDOPTS", None)
    for gate in _DOCUMENTED_GATES:
        try:
            completed = subprocess.run(
                _gate_argv(gate),
                cwd=_REPO_ROOT,
                shell=False,
                check=False,
                env=gate_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
            )
        except OSError as exc:
            return GateCheckResult(
                passed=False,
                failures=(GateFailure(command=gate, exit_code=127, output_tail=str(exc)),),
            )
        if completed.returncode != 0:
            tail = (completed.stdout or "").strip().splitlines()
            output_tail = "\n".join(tail[-20:]) if tail else "<no output>"
            return GateCheckResult(
                passed=False,
                failures=(
                    GateFailure(
                        command=gate,
                        exit_code=completed.returncode,
                        output_tail=output_tail,
                    ),
                ),
            )
    return GateCheckResult(passed=True)


def _set_checkbox(line: str, checked: bool) -> str:
    match = _CHECKBOX_LINE_RE.match(line)
    if not match:
        return line
    mark = "x" if checked else " "
    return f"{match.group(1)}[{mark}]{match.group(2)}"


def _line_names_documented_gate(line: str) -> bool:
    return any(marker in line for marker in _GATE_MARKERS)


def pr_body_with_reconciled_passing_gates(body: str, *, gates_pass: bool | None = None) -> str:
    """Check pytest-backed acceptance boxes when all three deterministic gates pass."""
    if gates_pass is None:
        gates_pass = bool(all_documented_gates_pass())
    if not gates_pass:
        return body

    lines = body.splitlines()
    in_acceptance = False
    acceptance_level = 0
    for index, line in enumerate(lines):
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if heading:
            title = heading.group(2).strip()
            if re.match(r"^Acceptance [Cc]riteria", title):
                in_acceptance = True
                acceptance_level = len(heading.group(1))
            elif in_acceptance and len(heading.group(1)) <= acceptance_level:
                in_acceptance = False
            continue
        if not in_acceptance or not _CHECKBOX_LINE_RE.match(line):
            continue
        if _line_names_documented_gate(line):
            lines[index] = _set_checkbox(line, True)

    suffix = "\n" if body.endswith("\n") else ""
    return "\n".join(lines) + suffix
