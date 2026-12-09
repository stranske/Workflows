"""The consumer template must lint clean under the rules consumers actually select.

Consumer repos select the pep8-naming rules (`N`) in their own pyproject.toml; Workflows' own ruff
selection has no `N`, so a template file that Workflows lints green can turn `lint-ruff` red on
`main` in consumers after a sync. These tests run the relevant consumer rules on the delivery
sources, isolated from the Workflows configuration.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Consumers receive the root copy through the sync manifest (no template shadow since C1).
TEMPLATE = ROOT / "scripts" / "langchain" / "pr_verifier.py"
CONSUMER_SELECT = "E,F,I,N,W,UP,B,C4,SIM"


def _assert_ruff_clean(paths: tuple[Path, ...], rules: str) -> None:
    for path in paths:
        assert path.is_file(), path
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--isolated",
            "--select",
            rules,
            "--ignore",
            "E501",
            "--line-length",
            "100",
            "--target-version",
            "py312",
            *(str(path) for path in paths),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_consumer_template_passes_the_consumer_ruff_selection() -> None:
    _assert_ruff_clean((TEMPLATE,), CONSUMER_SELECT)


def test_synced_exception_tuples_pass_consumer_naming_rules() -> None:
    # Sources behind the N806/N816 diagnostics on stranske/Template#1144.
    paths = (
        "scripts/check_deliberate_break.py",
        "scripts/langchain/issue_pr_context.py",
        "scripts/langchain/progress_reviewer.py",
        "scripts/ledger_validate.py",
        "scripts/runner_lib/core.py",
        "scripts/sync_status_file_ignores.py",
        "scripts/sync_test_dependencies.py",
        "tools/llm_provider.py",
        "templates/consumer-repo/scripts/check_deliberate_break.py",
    )
    _assert_ruff_clean(tuple(ROOT / path for path in paths), "N806,N816")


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
