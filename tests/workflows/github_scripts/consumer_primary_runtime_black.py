"""Shared helpers for consumer primary-runtime Black checks (Python 3.15, no target-version)."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]

CONSUMER_BLACK_PYPROJECT = """\
[project]
requires-python = ">=3.15,<3.16"

[tool.black]
line-length = 100
extend-exclude = '''
(
  /\\.venv/
| /\\.workflows-lib/
| /node_modules/
)
'''
"""

# Black failures from trip-planner PR #2098, run 47481794661 job 145554693874 (sync paths).
TRIP_PLANNER_BLACK_SHIPMENT_PATHS: tuple[str, ...] = (
    "scripts/check_docs_drift.py",
    "scripts/check_deliberate_break.py",
    "scripts/aggregate_agent_metrics.py",
    "scripts/docs_drift_fix_agent.py",
    "scripts/langchain/issue_formatter.py",
    "scripts/langchain/issue_pr_context.py",
    "scripts/langchain/progress_reviewer.py",
    "scripts/langchain/trace_utils.py",
    "scripts/ledger_validate.py",
    "scripts/runner_lib/acceptance_gate.py",
    "scripts/sync_status_file_ignores.py",
    "scripts/sync_test_dependencies.py",
    "scripts/runner_lib/core.py",
    "scripts/langchain/pr_verifier.py",
    "tools/discover_model_catalog.py",
    "tools/coverage_trend.py",
    "tools/coverage_guard.py",
    "tools/llm_registry.py",
    "tools/subscription_llm.py",
    "tools/llm_provider.py",
    "tools/post_ci_summary.py",
    "tools/verifier_capture_obligation_manifest.py",
)


def primary_runtime_python_with_black() -> Path | None:
    for name in ("python3.15", "python3.14"):
        found = shutil.which(name)
        if not found:
            continue
        probe = subprocess.run(
            [found, "-m", "black", "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
        if probe.returncode == 0:
            return Path(found)
    return None


def run_consumer_black_check(workspace: Path, python: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            str(python),
            "-m",
            "black",
            "--check",
            "--line-length",
            "100",
            "--exclude",
            r"(\.workflows-lib|node_modules)",
            ".",
        ],
        cwd=workspace,
        capture_output=True,
        text=True,
        check=False,
    )


def write_consumer_black_workspace(
    tmp_path: Path,
    relative_paths: tuple[str, ...],
    *,
    mutate: Callable[[Path, str], str] | None = None,
) -> Path:
    workspace = tmp_path / "consumer"
    workspace.mkdir()
    (workspace / "pyproject.toml").write_text(CONSUMER_BLACK_PYPROJECT, encoding="utf-8")
    for relative in relative_paths:
        source = REPO_ROOT / relative
        destination = workspace / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        text = source.read_text(encoding="utf-8")
        if mutate is not None:
            text = mutate(destination, text)
        destination.write_text(text, encoding="utf-8")
    return workspace
