"""Guard against reintroducing per-sync-PR gate or clearance scripts (#6053)."""

from __future__ import annotations

import re
from pathlib import Path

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
    assert not violations, f"single-issue gate scripts found: {violations}"
