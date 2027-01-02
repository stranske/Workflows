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

import pytest

from tests.test_consumer_sync_ruff_naming import (
    COUNTER_RISK_RUFF_PYPROJECT,
    DOC_LINEAGE_RUFF_NAMING_PATHS,
)

ROOT = Path(__file__).resolve().parents[2]
# Counter_Risk#1309 shipment title names ``scripts/check_d*`` (drift + deliberate-break).
SHIPMENT_CHECK_D_PATHS = (
    "scripts/check_deliberate_break.py",
    "scripts/check_docs_drift.py",
)
# Consumers receive the root copy through the sync manifest (no template shadow since C1).
TEMPLATE = ROOT / "scripts" / "langchain" / "pr_verifier.py"
CONSUMER_SELECT = "E,F,I,N,W,UP,B,C4,SIM"
# Shipment paths that failed `python ci / lint-ruff` on stranske/Deliverable-Render#196 (issue #5811).
# Pre-fix Workflows main revision shipped to Deliverable-Render#196.
_ISSUE_5811_PRE_FIX_PARENT = "a6ba22107f981e9531d41c71fbf39ae9530e3279"
# Open sync PR stranske/Deliverable-Render#196 (2026-12-09) recorded this source_commit in its tip.
_DR196_STALE_SOURCE_COMMIT = "a6ba22107f981e9531d41c71fbf39ae9530e3279"
_ISSUE_5811_FIX_SOURCE_COMMIT = "ee72a0d9"
DELIVERED_RUFF_PATHS = DOC_LINEAGE_RUFF_NAMING_PATHS


def _run_ci_black_check(*paths: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "black",
            "--check",
            "--line-length",
            "100",
            "--exclude",
            r"(\.venv|\.workflows-lib|node_modules)",
            *(str(path) for path in paths),
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )


def _git_object_available(ref: str) -> bool:
    probe = subprocess.run(
        ["git", "cat-file", "-e", ref],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return probe.returncode == 0


def _git_show_file(commit: str, rel_path: str) -> str:
    obj = f"{commit}:{rel_path}"
    if not _git_object_available(obj):
        pytest.skip(f"{obj} not available (shallow clone or missing ref)")
    shown = subprocess.run(
        ["git", "show", obj],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return shown.stdout


def _materialize_shipment_tree(tmp_path: Path, commit: str) -> list[Path]:
    paths: list[Path] = []
    for rel in DELIVERED_RUFF_PATHS:
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_git_show_file(commit, rel), encoding="utf-8")
        paths.append(target)
    return paths


def _run_consumer_ruff(*paths: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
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
            *(str(path) for path in paths),
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )


def test_consumer_template_passes_the_consumer_ruff_selection() -> None:
    assert TEMPLATE.is_file(), TEMPLATE
    result = _run_consumer_ruff(TEMPLATE)
    assert result.returncode == 0, result.stdout + result.stderr


def test_delivered_scripts_pass_consumer_ruff_selection() -> None:
    """Guard sync shipment paths that consumers lint with pep8-naming (`N`)."""
    paths = [ROOT / rel for rel in DELIVERED_RUFF_PATHS]
    for path in paths:
        assert path.is_file(), path
    result = _run_consumer_ruff(*paths)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("rel_path", DELIVERED_RUFF_PATHS)
def test_each_delivered_path_passes_consumer_ruff_selection(rel_path: str) -> None:
    """Pin Deliverable-Render#196 / issue #5811 lint-ruff failures to a single shipment file."""
    path = ROOT / rel_path
    assert path.is_file(), path
    result = _run_consumer_ruff(path)
    assert result.returncode == 0, f"{rel_path}:\n{result.stdout}{result.stderr}"


def test_delivered_scripts_pass_ci_black_format() -> None:
    """Guard sync shipment paths against `python ci / lint-format` (black --check)."""
    paths = [ROOT / rel for rel in DELIVERED_RUFF_PATHS]
    for path in paths:
        assert path.is_file(), path
    result = _run_ci_black_check(*paths)
    assert result.returncode == 0, result.stdout + result.stderr


def test_deliberate_break_collapsed_except_tuple_fails_ci_black(tmp_path: Path) -> None:
    """Deliberate-break guard: one-line multi-type tuples fail lint-format (#5811)."""
    source = ROOT / "scripts/check_deliberate_break.py"
    broken = source.read_text(encoding="utf-8").replace(
        "_SUBPROCESS_IMPORT_OS_ERRORS = (\n"
        "    subprocess.TimeoutExpired,\n"
        "    subprocess.CalledProcessError,\n"
        "    ImportError,\n"
        "    OSError,\n"
        ")",
        "_SUBPROCESS_IMPORT_OS_ERRORS = (subprocess.TimeoutExpired, subprocess.CalledProcessError, ImportError, OSError)",
    )
    target = tmp_path / "check_deliberate_break.py"
    target.write_text(broken, encoding="utf-8")
    result = _run_ci_black_check(target)
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "would reformat" in output
    assert "check_deliberate_break.py" in output


def test_dr196_stale_sync_source_fails_consumer_ruff(tmp_path: Path) -> None:
    """Deliverable-Render#196 lint-ruff stays red until Maint 68 re-syncs past the N816 fix."""
    paths = _materialize_shipment_tree(tmp_path, _DR196_STALE_SOURCE_COMMIT)
    broken = _run_consumer_ruff(*paths)
    output = broken.stdout + broken.stderr
    assert broken.returncode != 0, output
    assert "N816" in output


def test_issue_5811_fix_source_passes_consumer_ruff(tmp_path: Path) -> None:
    """Consumer lint-ruff passes once sync ships from Workflows at or after #5819."""
    paths = _materialize_shipment_tree(tmp_path, _ISSUE_5811_FIX_SOURCE_COMMIT)
    fixed = _run_consumer_ruff(*paths)
    assert fixed.returncode == 0, fixed.stdout + fixed.stderr


def test_issue_5811_fix_commit_is_ancestor_of_origin_main() -> None:
    """Consumer lint-ruff passes once sync ships from Workflows at or after #5819."""
    if not _git_object_available("origin/main"):
        pytest.skip("origin/main not available (shallow clone or missing ref)")
    if not _git_object_available(_ISSUE_5811_FIX_SOURCE_COMMIT):
        pytest.skip(f"{_ISSUE_5811_FIX_SOURCE_COMMIT} not available (shallow clone)")
    is_ancestor = subprocess.run(
        ["git", "merge-base", "--is-ancestor", _ISSUE_5811_FIX_SOURCE_COMMIT, "origin/main"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert is_ancestor.returncode == 0, (is_ancestor.stderr, _ISSUE_5811_FIX_SOURCE_COMMIT)


def test_origin_main_shipment_passes_consumer_ruff(tmp_path: Path) -> None:
    """Main carries the #5819 naming fix; open sync PRs fail until Maint 68 re-ships."""
    if not _git_object_available("origin/main"):
        pytest.skip("origin/main not available (shallow clone or missing ref)")
    main_sha = subprocess.run(
        ["git", "rev-parse", "origin/main"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout.strip()
    paths = _materialize_shipment_tree(tmp_path, main_sha)
    result = _run_consumer_ruff(*paths)
    assert result.returncode == 0, result.stdout + result.stderr


def test_issue_5811_pre_fix_check_deliberate_break_fails_consumer_ruff(tmp_path: Path) -> None:
    """Pre-fix shipment from git reproduces Deliverable-Render#196 lint-ruff; fixed tree passes."""
    pre_fix = _git_show_file(_ISSUE_5811_PRE_FIX_PARENT, "scripts/check_deliberate_break.py")
    assert "_subpsubpImpoOSEr_ERRORS" in pre_fix
    target = tmp_path / "check_deliberate_break.py"
    target.write_text(pre_fix, encoding="utf-8")
    broken = _run_consumer_ruff(target)
    output = broken.stdout + broken.stderr
    assert broken.returncode != 0, output
    assert "N816" in output
    assert "_subpsubpImpoOSEr_ERRORS" in output

    fixed = _run_consumer_ruff(ROOT / "scripts/check_deliberate_break.py")
    assert fixed.returncode == 0, fixed.stdout + fixed.stderr


def test_deliberate_break_mixedcase_except_tuple_fails_consumer_ruff(tmp_path: Path) -> None:
    """Deliberate-break guard: mixedCase except tuple aliases fail consumer lint-ruff (#5811)."""
    source = ROOT / "scripts/check_deliberate_break.py"
    broken = source.read_text(encoding="utf-8").replace(
        "_SUBPROCESS_IMPORT_OS_ERRORS",
        "_subpsubpImpoOSEr_ERRORS",
    )
    target = tmp_path / "check_deliberate_break.py"
    target.write_text(broken, encoding="utf-8")
    result = _run_consumer_ruff(target)
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "N816" in output
    assert "_subpsubpImpoOSEr_ERRORS" in output


SYNCED_SCRIPTS_WITH_ERROR_TUPLES = [
    "scripts/check_deliberate_break.py",
    "scripts/check_docs_drift.py",
    "scripts/docs_drift_fix_agent.py",
    "scripts/langchain/issue_pr_context.py",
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


@pytest.mark.parametrize(
    "lint_args",
    [
        pytest.param(
            ["--select", "B007", "--ignore-noqa", "--config", 'lint.dummy-variable-rgx="^$"'],
            id="unused-loop-binding",
        ),
        pytest.param(["--select", "B007,RUF100"], id="unused-lint-suppression"),
    ],
)
def test_ledger_validator_passes_b007_without_inline_suppression(lint_args: list[str]) -> None:
    """Reject unused bindings even when their names start with an underscore."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--isolated",
            *lint_args,
            str(ROOT / "scripts/ledger_validate.py"),
        ],
        capture_output=True,
        text=True,
        timeout=30,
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
