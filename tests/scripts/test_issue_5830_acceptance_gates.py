"""Workflows#5830 acceptance criteria must expose runnable gates for keepalive and Gate.

Keepalive reads the linked issue body (not this module). ``ISSUE_5830_ACCEPTANCE_CRITERIA``
must stay paste-aligned with that issue: name ``pytest …`` commands in checkbox backticks
so ``acceptance_gate.py`` does not report 0/0 deterministic gates (#4260).

The trip-planner#2131 lock-repair fix is proven by the named regression test and by
``check_deliberate_break`` against a self-contained temporary git repository whose base
commit lacks the helper (or its lock persistence), so the copied named test fails there.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from scripts.check_deliberate_break import VERDICT_PASS, parse_deliberate_break_spec, verify_spec
from scripts.runner_lib.acceptance_gate import (
    Command,
    extract_commands,
)
from scripts.runner_lib.acceptance_gate import (
    run as run_acceptance_gates,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

# Paste-aligned acceptance section for the orchestrator PR body (keepalive reads live body).
ISSUE_5830_ACCEPTANCE_CRITERIA = """
## Acceptance Criteria

- [ ] Named gate: the check `Dependency resolution failure in cross-repo-full-product on sync PR st` passes on the regenerated sync PR stranske/trip-planner#2131 (verify with `gh run view <run-id>` on the Evidence run) and `pytest tests/scripts/test_pair_cross_repo_producer_issue_5830.py tests/scripts/test_pair_cross_repo_producer.py -m "not slow"` passes locally.
- [ ] Deliberate-break → revert: `pytest tests/scripts/test_issue_5830_acceptance_gates.py::test_issue_5830_deliberate_break_gate_passes_on_branch` confirms the named regression fails on pre-fix base; `pytest tests/scripts/test_pair_cross_repo_producer.py::test_deliberate_break_issue_5830_named_test_fails_without_lock_persist` reintroduces unpersisted lock repair (manual revert: restore lock persistence in `scripts/pair_cross_repo_producer.py`).
- [ ] Live: the next sync-core round classifies stranske/trip-planner#2131 without this finding.

<!-- deliberate-break: test=tests/scripts/test_pair_cross_repo_producer_issue_5830.py::test_issue_5830_repairs_lock_when_dev_pins_already_co_resolve test-file=tests/scripts/test_pair_cross_repo_producer_issue_5830.py break-file=scripts/pair_cross_repo_producer.py -->
"""

LOCAL_GATE = (
    "pytest tests/scripts/test_pair_cross_repo_producer_issue_5830.py "
    'tests/scripts/test_pair_cross_repo_producer.py -m "not slow"'
)
DELIBERATE_BREAK_GATE = (
    "pytest tests/scripts/test_issue_5830_acceptance_gates.py::"
    "test_issue_5830_deliberate_break_gate_passes_on_branch"
)
IN_REPO_DELIBERATE_BREAK_GATE = (
    "pytest tests/scripts/test_pair_cross_repo_producer.py::"
    "test_deliberate_break_issue_5830_named_test_fails_without_lock_persist"
)
# PR task appendix often omits pytest backticks; keepalive reads the linked issue instead.
PR_BODY_ACCEPTANCE_WITHOUT_PYTEST = """
### Acceptance Criteria
- [ ] Named gate: the check `Dependency resolution failure in cross-repo-full-product on sync PR st` passes on the regenerated sync PR stranske/trip-planner#2131 (verify with `gh run view <run-id>` on the Evidence run) and the repository's test command passes locally.
- [ ] Deliberate-break → revert: re-introduce the reported behaviour → confirm the named test FAILS → revert.
"""
NAMED_TEST_ID = (
    "tests/scripts/test_pair_cross_repo_producer_issue_5830.py::"
    "test_issue_5830_repairs_lock_when_dev_pins_already_co_resolve"
)
BREAK_FILE = "scripts/pair_cross_repo_producer.py"


def test_issue_5830_acceptance_exposes_pytest_gate() -> None:
    assert extract_commands(ISSUE_5830_ACCEPTANCE_CRITERIA) == [
        Command(0, LOCAL_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(1, IN_REPO_DELIBERATE_BREAK_GATE),
    ]


def test_issue_5830_pr_appendix_without_pytest_yields_zero_gates() -> None:
    """Regression: paste ISSUE_5830_ACCEPTANCE_CRITERIA onto Workflows#5830, not the PR appendix."""
    assert extract_commands(PR_BODY_ACCEPTANCE_WITHOUT_PYTEST) == []


def test_issue_5830_named_local_gates_execute_green() -> None:
    """All extractable pytest gates pass via acceptance_gate.run (keepalive parity)."""
    commands = extract_commands(ISSUE_5830_ACCEPTANCE_CRITERIA)
    results = run_acceptance_gates(commands, REPO_ROOT)
    failures = [result for result in results if result.exit_code != 0]
    assert not failures, [(result.command, result.output) for result in failures]


def test_issue_5830_deliberate_break_marker_parses() -> None:
    spec = parse_deliberate_break_spec(ISSUE_5830_ACCEPTANCE_CRITERIA)
    assert spec is not None
    assert spec.test_id == NAMED_TEST_ID
    assert spec.break_file == BREAK_FILE
    assert spec.test_file == "tests/scripts/test_pair_cross_repo_producer_issue_5830.py"


# Files the named test needs to import ``scripts.pair_cross_repo_producer`` in isolation.
_PACKAGE_FILES = ("scripts/__init__.py", "tests/__init__.py", "tests/scripts/__init__.py")
_LOCK_PERSIST_LINE = '            lockfile.write_text(plan.lock_text, encoding="utf-8")\n'


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def _deliberate_break_repo(tmp_path: Path, base_helper: str | None) -> Path:
    """Commit a pre-fix base, then the fixed helper and named test as HEAD."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    for rel in _PACKAGE_FILES:
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / rel, repo / rel)
    if base_helper is not None:
        (repo / BREAK_FILE).write_text(base_helper, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "pre-fix base")
    shutil.copy2(REPO_ROOT / BREAK_FILE, repo / BREAK_FILE)
    named_test = NAMED_TEST_ID.split("::", 1)[0]
    shutil.copy2(REPO_ROOT / named_test, repo / named_test)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "fix")
    return repo


def test_issue_5830_deliberate_break_gate_passes_on_branch(tmp_path: Path) -> None:
    """Mirror Gate test-quality: head green, base archive run fails with PR test only."""
    spec = parse_deliberate_break_spec(ISSUE_5830_ACCEPTANCE_CRITERIA)
    assert spec is not None
    repo = _deliberate_break_repo(tmp_path, base_helper=None)
    result = verify_spec(spec, base="HEAD~1", head="HEAD", cwd=repo)
    assert result["verdict"] == VERDICT_PASS
    assert result.get("reason") == "head-passed-base-failed"


def test_issue_5830_deliberate_break_pre_fix_base_fails(tmp_path: Path) -> None:
    """A base whose co-resolve path does not persist the lock repair fails the named test."""
    spec = parse_deliberate_break_spec(ISSUE_5830_ACCEPTANCE_CRITERIA)
    assert spec is not None
    fixed = (REPO_ROOT / BREAK_FILE).read_text(encoding="utf-8")
    assert fixed.count(_LOCK_PERSIST_LINE) == 1
    repo = _deliberate_break_repo(tmp_path, base_helper=fixed.replace(_LOCK_PERSIST_LINE, ""))
    result = verify_spec(spec, base="HEAD~1", head="HEAD", cwd=repo)
    assert result["verdict"] == VERDICT_PASS
    payload = json.dumps(result)
    assert "repairing requirements.lock" in payload or "head-passed-base-failed" in payload
