"""The consumer template must lint clean under the rules consumers actually select.

Consumer repos select the pep8-naming rules (`N`) in their own pyproject.toml; Workflows' own ruff
selection has no `N`, so a template file that Workflows lints green can turn `lint-ruff` red on
`main` in every consumer after a sync (2026-10-16: scripts/langchain/pr_verifier.py N806 in seven
repos). This test runs the consumer selection, isolated from any local config, on that file.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from tests.test_consumer_sync_ruff_naming import COUNTER_RISK_RUFF_PYPROJECT

ROOT = Path(__file__).resolve().parents[2]
# Counter_Risk#1309 shipment title names ``scripts/check_d*`` (drift + deliberate-break).
SHIPMENT_CHECK_D_PATHS = (
    "scripts/check_deliberate_break.py",
    "scripts/check_docs_drift.py",
)
# Consumers receive the root copy through the sync manifest (no template shadow since C1).
TEMPLATE = ROOT / "scripts" / "langchain" / "pr_verifier.py"
CONSUMER_SELECT = "E,F,I,N,W,UP,B,C4,SIM"


def test_consumer_template_passes_the_consumer_ruff_selection() -> None:
    assert TEMPLATE.is_file(), TEMPLATE
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--isolated",
            "--select",
            CONSUMER_SELECT,
            "--ignore",
            "E501",
            "--line-length",
            "100",
            "--target-version",
            "py312",
            str(TEMPLATE),
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, result.stdout + result.stderr


SYNCED_SCRIPTS_WITH_ERROR_TUPLES = [
    "scripts/check_deliberate_break.py",
    "scripts/check_docs_drift.py",
    "scripts/docs_drift_fix_agent.py",
    "scripts/langchain/issue_pr_context.py",
    "scripts/langchain/progress_reviewer.py",
    "scripts/ledger_validate.py",
    "scripts/runner_lib/core.py",
    "scripts/sync_status_file_ignores.py",
    "scripts/sync_test_dependencies.py",
    "tools/llm_provider.py",
    "templates/consumer-repo/scripts/check_deliberate_break.py",
]


def test_synced_error_tuples_pass_consumer_naming_rules() -> None:
    """Regression for Workflows#5816: mixedCase ``*_ERRORS`` tuples failed N816/N806 in consumers."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--isolated",
            "--select",
            "N816,N806",
            *[str(ROOT / p) for p in SYNCED_SCRIPTS_WITH_ERROR_TUPLES],
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_shipment_check_d_scripts_pass_counter_risk_ruff_config(tmp_path: Path) -> None:
    """Counter_Risk#1309: full consumer ``lint-ruff`` selection on the titled paths."""
    docs_drift = (ROOT / "scripts/check_docs_drift.py").read_text(encoding="utf-8")
    deliberate_break = (ROOT / "scripts/check_deliberate_break.py").read_text(encoding="utf-8")
    assert "_OSERROR_SUBPROCESS_TIMEOUT_ERRORS" in docs_drift
    assert "_OSERROR_UNICODE_INDEX_ERRORS" in deliberate_break
    assert "_SUBPROCESS_IMPORT_OS_ERRORS" in deliberate_break
    for broken in ("_OSErsubp_ERRORS", "_OSErUnicInde_ERRORS", "_subpsubpImpoOSEr_ERRORS"):
        assert broken not in docs_drift + deliberate_break

    workspace = tmp_path / "counter-risk-check-d"
    workspace.mkdir()
    (workspace / "pyproject.toml").write_text(COUNTER_RISK_RUFF_PYPROJECT, encoding="utf-8")
    for rel_path in SHIPMENT_CHECK_D_PATHS:
        destination = workspace / rel_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text((ROOT / rel_path).read_text(encoding="utf-8"), encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "."],
        cwd=workspace,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_selftest_job_installs_the_consumer_lint_prerequisite():
    import yaml
    from scripts.sync_tool_versions import parse_env_file

    workflow = yaml.safe_load((ROOT / ".github/workflows/selftest-ci.yml").read_text())
    job = workflow["jobs"]["autofix-compatibility"]
    install = next(
        step["run"] for step in job["steps"] if step.get("name") == "Install dependencies"
    )
    assert "--requirement requirements.lock" in install
    pins = parse_env_file(ROOT / ".github/workflows/autofix-versions.env")
    assert f"ruff=={pins['RUFF_VERSION']}" in (ROOT / "requirements.lock").read_text()
