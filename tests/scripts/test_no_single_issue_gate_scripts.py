"""Guard against reintroducing per-sync-PR gate or clearance scripts (#6053)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_ROOT = REPO_ROOT / "scripts"

_ALLOWED_NAMED_GATE = "sync_pr_named_gate.py"
_ISSUE_CLEARANCE = re.compile(r"^.*/issue_\d+_.*_clearance\.py$")


def _is_forbidden_named_gate(path: Path) -> bool:
    name = path.name
    if not name.endswith("_named_gate.py") or name == _ALLOWED_NAMED_GATE:
        return False
    return any(char.isdigit() for char in name[: -len("_named_gate.py")])


def _violations() -> list[str]:
    hits: list[str] = []
    for path in sorted(SCRIPTS_ROOT.rglob("*.py")):
        relative = path.relative_to(REPO_ROOT).as_posix()
        if _is_forbidden_named_gate(path) or _ISSUE_CLEARANCE.match(relative):
            hits.append(relative)
    return hits


def test_no_script_is_named_for_one_pull_request() -> None:
    violations = _violations()
    assert violations == [], f"single-issue gate scripts found: {violations}"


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


def test_sync_pr_named_gate_is_allowed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Generic sync_pr_named_gate.py must not be flagged."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "sync_pr_named_gate.py").write_text("# generic helper\n", encoding="utf-8")
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.SCRIPTS_ROOT", scripts)
    monkeypatch.setattr("tests.scripts.test_no_single_issue_gate_scripts.REPO_ROOT", tmp_path)
    assert _violations() == []
