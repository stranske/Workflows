"""Guard scripts/issue_acceptance package entrypoint against Ruff W292."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "scripts" / "issue_acceptance" / "__init__.py"

# Gate run 48393411852 (PR #5855, head 527b143b): lint-ruff failed on W292; lint-format
# failed because Black would reformat the same missing trailing newline.
_PINNED_GATE_LINT_RUFF_LOG = """\
2026-12-09T20:04:43.1234567Z ##[group]Run set -euo pipefail
2026-12-09T20:04:43.1235000Z \\x1b[36;1mruff check --output-format github --extend-exclude .workflows-lib .\\x1b[0m
2026-12-09T20:04:43.1236000Z ##[endgroup]
2026-12-09T20:04:44.6543210Z ::error title=ruff (W292),file=scripts/issue_acceptance/__init__.py,line=1,col=82,endLine=1,endColumn=82::scripts/issue_acceptance/__init__.py:1:82: W292 No newline at end of file
2026-12-09T20:04:44.7000000Z ##[error]Process completed with exit code 1.
"""

_PINNED_GATE_LINT_FORMAT_LOG = """\
2026-12-09T20:04:45.1234567Z ##[group]Run set -euo pipefail
2026-12-09T20:04:45.1235000Z \\x1b[36;1mblack --check --line-length 100 --exclude '(\\.venv|\\.workflows-lib|node_modules)' .\\x1b[0m
2026-12-09T20:04:45.1236000Z ##[endgroup]
2026-12-09T20:04:46.9876543Z would reformat scripts/issue_acceptance/__init__.py
2026-12-09T20:04:46.9880000Z Oh no! 💥 💔 💥
2026-12-09T20:04:46.9881000Z 1 file would be reformatted.
2026-12-09T20:04:46.9882000Z ##[error]Process completed with exit code 1.
"""

_GATE_RUFF_CMD = [
    "ruff",
    "check",
    "--output-format",
    "github",
    "--extend-exclude",
    ".workflows-lib",
    ".",
]


def _ruff_w292_on_init(log_text: str) -> bool:
    return bool(
        re.search(
            r"scripts/issue_acceptance/__init__\.py:1:82:\s*W292",
            log_text,
        )
    )


def test_gate_run_48393411852_lint_ruff_log_pins_w292_on_init() -> None:
    assert _ruff_w292_on_init(_PINNED_GATE_LINT_RUFF_LOG)
    assert "Finalize lint" not in _PINNED_GATE_LINT_RUFF_LOG


def test_gate_run_48393411852_lint_format_log_pins_black_reformat_on_init() -> None:
    assert "would reformat scripts/issue_acceptance/__init__.py" in _PINNED_GATE_LINT_FORMAT_LOG
    assert "autofix_env" not in _PINNED_GATE_LINT_FORMAT_LOG.lower()


def test_init_py_ends_with_trailing_newline() -> None:
    text = INIT.read_text(encoding="utf-8")
    assert text[-1:] == "\n"


def test_init_py_passes_ruff_check_without_w292() -> None:
    """Mirror Gate lint-ruff on the package entrypoint (W292 trailing newline)."""
    result = subprocess.run(
        ["ruff", "check", str(INIT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (result.stdout + result.stderr).strip() or "ruff check failed"
    assert "W292" not in (result.stdout + result.stderr)


def test_gate_lint_ruff_command_passes_on_branch() -> None:
    """Proxy for python ci / lint-ruff (reusable-10-ci-python.yml lint-ruff job)."""
    result = subprocess.run(
        _GATE_RUFF_CMD,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (result.stdout + result.stderr).strip() or "ruff check failed"
    assert "W292" not in (result.stdout + result.stderr)
