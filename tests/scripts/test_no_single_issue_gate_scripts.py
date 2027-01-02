"""Guard against reintroducing per-issue scripts under scripts/ (#6431)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_ROOT = REPO_ROOT / "scripts"

_ALLOWED_NAMED_GATE = "sync_pr_named_gate.py"
_ISSUE_NUMBER_IN_BASENAME = re.compile(r"issue_\d+", re.IGNORECASE)
_ISSUE_CLEARANCE = re.compile(r"^.*/issue_\d+_.*_clearance\.py$")

# Remaining scripts whose basename holds a GitHub issue number (issue_<n>).
_ALLOWED_LEGACY_ISSUE_NAMED_SCRIPTS: dict[str, str] = {
    "scripts/issue_4284_completion.py": (
        "Retained for scripts/health85_followup.py (Workflows#6431 non-goal)."
    ),
    "scripts/reconcile_issue_4426_coverage.py": (
        "Operator-run coverage replay CLI documented in docs/STRUCTURE.md (Workflows#6431 non-goal)."
    ),
    "scripts/issue_6358_acceptance.py": (
        "Canonical keepalive acceptance for open #6358 until monthly extend --extend-pick gates ship."
    ),
    "scripts/issue_6642_acceptance.py": (
        "Canonical keepalive acceptance for open #6642 until streak regression gates ship."
    ),
}


def _is_forbidden_named_gate(path: Path) -> bool:
    name = path.name
    if not name.endswith("_named_gate.py") or name == _ALLOWED_NAMED_GATE:
        return False
    return any(char.isdigit() for char in name[: -len("_named_gate.py")])


def _runner_lib_issue_module_violations() -> list[str]:
    runner_lib = SCRIPTS_ROOT / "runner_lib"
    if not runner_lib.is_dir():
        return []
    hits: list[str] = []
    for path in sorted(runner_lib.glob("*.py")):
        if _ISSUE_NUMBER_IN_BASENAME.search(path.name):
            hits.append(path.relative_to(REPO_ROOT).as_posix())
    return hits


def _narrow_violations() -> list[str]:
    """Legacy guard shapes from #6053 before the #6431 basename rule."""
    hits: list[str] = []
    for path in sorted(SCRIPTS_ROOT.rglob("*.py")):
        relative = path.relative_to(REPO_ROOT).as_posix()
        if _is_forbidden_named_gate(path) or _ISSUE_CLEARANCE.match(relative):
            hits.append(relative)
    hits.extend(_runner_lib_issue_module_violations())
    return hits


def _issue_named_script_violations() -> list[str]:
    hits: list[str] = []
    for path in sorted(SCRIPTS_ROOT.rglob("*.py")):
        if not _ISSUE_NUMBER_IN_BASENAME.search(path.name):
            continue
        relative = path.relative_to(REPO_ROOT).as_posix()
        if relative in _ALLOWED_LEGACY_ISSUE_NAMED_SCRIPTS:
            continue
        hits.append(relative)
    return hits


def _violations() -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for item in _narrow_violations() + _issue_named_script_violations():
        if item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered


def test_no_script_name_holds_an_issue_number(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Repository is clean; a new scripts/issue_9999_anything.py is rejected."""
    violations = _issue_named_script_violations()
    assert violations == [], (
        "issue-numbered script basenames under scripts/ (allowed legacy excluded): " f"{violations}"
    )

    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "issue_9999_anything.py").write_text("# stub\n", encoding="utf-8")
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.SCRIPTS_ROOT", scripts)
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.REPO_ROOT", tmp_path)
    assert _issue_named_script_violations() == ["scripts/issue_9999_anything.py"]


def test_deliberate_break_narrow_rule_misses_generic_issue_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pre-#6431 narrow shapes miss generic issue_<n>_*.py under scripts/."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "issue_9999_anything.py").write_text("# stub\n", encoding="utf-8")
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.SCRIPTS_ROOT", scripts)
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.REPO_ROOT", tmp_path)
    assert _narrow_violations() == []
    assert _issue_named_script_violations() == ["scripts/issue_9999_anything.py"]


def test_no_script_is_named_for_one_pull_request() -> None:
    violations = _violations()
    assert violations == [], f"forbidden scripts found: {violations}"


def test_deliberate_break_restore_numbered_named_gate_is_forbidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deliberate-break guard: reintroducing dl240_named_gate.py is rejected."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "dl240_named_gate.py").write_text("# clearance stub\n", encoding="utf-8")
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.SCRIPTS_ROOT", scripts)
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.REPO_ROOT", tmp_path)
    assert _violations() == ["scripts/dl240_named_gate.py"]


def test_deliberate_break_restore_issue_clearance_is_forbidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deliberate-break guard: reintroducing issue_*_*_clearance.py is rejected."""
    scripts = tmp_path / "scripts"
    clearance_dir = scripts / "consumer_sync"
    clearance_dir.mkdir(parents=True)
    (clearance_dir / "issue_5811_dr196_sync_core_clearance.py").write_text(
        "# stub\n", encoding="utf-8"
    )
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.SCRIPTS_ROOT", scripts)
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.REPO_ROOT", tmp_path)
    assert _violations() == ["scripts/consumer_sync/issue_5811_dr196_sync_core_clearance.py"]


def test_deliberate_break_restore_runner_lib_issue_acceptance_is_forbidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deliberate-break guard: issue-specific acceptance modules must not live in runner_lib."""
    runner_lib = tmp_path / "scripts" / "runner_lib"
    runner_lib.mkdir(parents=True)
    (runner_lib / "issue_6053_acceptance.py").write_text("# stub\n", encoding="utf-8")
    monkeypatch.setattr(
        "tests.scripts.test_no_single_issue_gate_scripts.SCRIPTS_ROOT", tmp_path / "scripts"
    )
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.REPO_ROOT", tmp_path)
    assert _violations() == ["scripts/runner_lib/issue_6053_acceptance.py"]


def test_issue_number_anywhere_in_basename_is_forbidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue refs embedded mid-basename (not only issue_<n>_*.py) are rejected."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "reconcile_issue_9999_coverage.py").write_text("# stub\n", encoding="utf-8")
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.SCRIPTS_ROOT", scripts)
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.REPO_ROOT", tmp_path)
    assert _issue_named_script_violations() == ["scripts/reconcile_issue_9999_coverage.py"]


def test_sync_pr_named_gate_is_allowed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Generic sync_pr_named_gate.py must not be flagged."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "sync_pr_named_gate.py").write_text("# generic helper\n", encoding="utf-8")
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.SCRIPTS_ROOT", scripts)
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.REPO_ROOT", tmp_path)
    assert _violations() == []


def test_deliberate_break_restore_issue_6672_acceptance_is_forbidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deliberate-break guard: scripts/issue_6672_acceptance.py must stay migrated (#6698)."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "issue_6672_acceptance.py").write_text("# stub\n", encoding="utf-8")
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.SCRIPTS_ROOT", scripts)
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.REPO_ROOT", tmp_path)
    assert _violations() == ["scripts/issue_6672_acceptance.py"]


def test_canonical_6672_acceptance_module_is_not_under_scripts_issue_basename() -> None:
    forbidden_path = SCRIPTS_ROOT / "issue_6672_acceptance.py"
    canonical_path = SCRIPTS_ROOT / "keepalive_cancelled_gate_rate_limit_acceptance.py"
    assert not forbidden_path.is_file()
    assert canonical_path.is_file()


def test_deliberate_break_restore_issue_6719_gate_acceptance_is_forbidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deliberate-break guard: scripts/issue_6719_gate_acceptance.py must stay migrated (#6729)."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "issue_6719_gate_acceptance.py").write_text("# stub\n", encoding="utf-8")
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.SCRIPTS_ROOT", scripts)
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.REPO_ROOT", tmp_path)
    assert _violations() == ["scripts/issue_6719_gate_acceptance.py"]


def test_canonical_6719_acceptance_module_is_not_under_scripts_issue_basename() -> None:
    forbidden_path = SCRIPTS_ROOT / "issue_6719_gate_acceptance.py"
    canonical_path = SCRIPTS_ROOT / "gate_coverage_target_comparison_acceptance.py"
    assert not forbidden_path.is_file()
    assert canonical_path.is_file()


def test_deliberate_break_restore_issue_6868_acceptance_is_forbidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deliberate-break guard: scripts/issue_6868_acceptance.py must not be added (#7056)."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "issue_6868_acceptance.py").write_text("# stub\n", encoding="utf-8")
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.SCRIPTS_ROOT", scripts)
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.REPO_ROOT", tmp_path)
    assert _violations() == ["scripts/issue_6868_acceptance.py"]


def test_canonical_6868_acceptance_module_is_not_under_scripts_issue_basename() -> None:
    forbidden_path = SCRIPTS_ROOT / "issue_6868_acceptance.py"
    canonical_path = SCRIPTS_ROOT / "gate_deliberate_break_evidence_acceptance.py"
    assert not forbidden_path.is_file()
    assert canonical_path.is_file()
