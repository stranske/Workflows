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

import pytest
from scripts.align_workflows_issue_acceptance import aligned_body, replace_markdown_section
from scripts.check_deliberate_break import VERDICT_PASS, parse_deliberate_break_spec, verify_spec
from scripts.issue_acceptance import workflows_5830
from scripts.issue_acceptance.resolve_for_gates import effective_markdown_for_gates
from scripts.runner_lib.acceptance_gate import (
    Command,
    extract_commands,
)
from scripts.runner_lib.acceptance_gate import (
    run as run_acceptance_gates,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

ISSUE_5830_ACCEPTANCE_CRITERIA = workflows_5830.ISSUE_5830_ACCEPTANCE_CRITERIA
LOCAL_GATE = workflows_5830.LOCAL_GATE
CONSUMER_LIVE_GATE = workflows_5830.CONSUMER_LIVE_GATE
DELIBERATE_BREAK_GATE = workflows_5830.DELIBERATE_BREAK_GATE
IN_REPO_DELIBERATE_BREAK_GATE = workflows_5830.IN_REPO_DELIBERATE_BREAK_GATE
NAMED_TEST_ID = workflows_5830.NAMED_TEST_ID
BREAK_FILE = workflows_5830.BREAK_FILE

# PR task appendix often omits pytest backticks; keepalive reads the linked issue instead.
PR_BODY_ACCEPTANCE_WITHOUT_PYTEST = """
### Acceptance Criteria
- [ ] Named gate: the check `Dependency resolution failure in cross-repo-full-product on sync PR st` passes on the regenerated sync PR stranske/trip-planner#2131 (verify with `gh run view <run-id>` on the Evidence run) and the repository's test command passes locally.
- [ ] Deliberate-break → revert: re-introduce the reported behaviour → confirm the named test FAILS → revert.
"""


def test_issue_5830_acceptance_exposes_pytest_gate() -> None:
    assert extract_commands(ISSUE_5830_ACCEPTANCE_CRITERIA) == [
        Command(0, CONSUMER_LIVE_GATE),
        Command(0, LOCAL_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(1, IN_REPO_DELIBERATE_BREAK_GATE),
    ]


def test_issue_5830_pr_appendix_without_pytest_yields_zero_gates() -> None:
    """Regression: paste ISSUE_5830_ACCEPTANCE_CRITERIA onto Workflows#5830, not the PR appendix."""
    assert extract_commands(PR_BODY_ACCEPTANCE_WITHOUT_PYTEST) == []


def test_issue_5830_vague_issue_body_resolves_for_keepalive_gates() -> None:
    """Keepalive must not report 0/0 when the linked issue still has PR-appendix wording."""
    vague = "## Why\n\nx\n\n## Acceptance Criteria\n\n" + PR_BODY_ACCEPTANCE_WITHOUT_PYTEST.strip()
    resolved = effective_markdown_for_gates(5830, vague)
    assert extract_commands(resolved) == [
        Command(0, CONSUMER_LIVE_GATE),
        Command(0, LOCAL_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(1, IN_REPO_DELIBERATE_BREAK_GATE),
    ]


def test_issue_5830_stale_issue_gates_upgrade_to_current_canonical() -> None:
    """Registered issues pick up new deterministic gates without repasting the issue body."""
    stale = (
        "## Acceptance Criteria\n\n"
        "- [ ] Named gate: "
        f"`{LOCAL_GATE}` passes locally.\n"
        f"- [ ] Deliberate-break → revert: `{DELIBERATE_BREAK_GATE}`; "
        f"`{IN_REPO_DELIBERATE_BREAK_GATE}`.\n"
    )
    resolved = effective_markdown_for_gates(5830, stale)
    assert extract_commands(resolved) == extract_commands(ISSUE_5830_ACCEPTANCE_CRITERIA)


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


def test_issue_5830_align_acceptance_exposes_pytest_gates() -> None:
    body = "## Why\nx\n\n## Acceptance Criteria\n\n- [ ] vague gate only\n"
    aligned = aligned_body(5830, body)
    assert aligned is not None
    assert extract_commands(aligned) == [
        Command(0, CONSUMER_LIVE_GATE),
        Command(0, LOCAL_GATE),
        Command(1, DELIBERATE_BREAK_GATE),
        Command(1, IN_REPO_DELIBERATE_BREAK_GATE),
    ]


def test_replace_markdown_section_preserves_siblings() -> None:
    body = "## Tasks\n\n- [ ] one\n\n## Acceptance Criteria\n\nold\n\n## Notes\n\ntail\n"
    replaced = replace_markdown_section(
        body, "## Acceptance Criteria", "## Acceptance Criteria\n\nnew"
    )
    assert (
        "## Tasks" in replaced
        and "## Notes" in replaced
        and "new" in replaced
        and "old" not in replaced
    )


def test_issue_5830_named_consumer_check_matches_truncated_ci_title() -> None:
    title = "Dependency resolution failure in cross-repo-full-product on sync PR st"
    assert workflows_5830.is_named_consumer_check(title)


def test_issue_5830_named_consumer_gate_status_from_status_check_rollup() -> None:
    checks = [
        {"name": "Python CI / python 3.15", "conclusion": "SUCCESS"},
        {
            "name": "Dependency resolution failure in cross-repo-full-product on sync PR st",
            "conclusion": "SUCCESS",
        },
    ]
    assert workflows_5830.named_consumer_gate_status(checks) == "success"
    failing = [{**checks[1], "conclusion": "FAILURE"}]
    assert workflows_5830.named_consumer_gate_status(failing) == "failure"
    assert workflows_5830.named_consumer_gate_status(checks[:1]) == "missing"


def test_issue_5830_require_named_consumer_gate_success(monkeypatch: pytest.MonkeyPatch) -> None:
    head = "abc123" * 5 + "abcde"
    checks_payload = [
        {
            "head_sha": head,
            "name": "Dependency resolution failure in cross-repo-full-product on sync PR st",
            "conclusion": "success",
            "status": "completed",
        }
    ]

    def fake_pr(*_args: object, **_kwargs: object) -> dict[str, object]:
        return {"head": {"sha": head}}

    def fake_runs(repo: str, head_sha: str, token: str) -> list[dict[str, object]]:
        assert repo == workflows_5830.CONSUMER_REPO
        assert head_sha == head
        assert token == "tok"
        return checks_payload

    monkeypatch.setattr(workflows_5830.api_client, "fetch_pull_request", fake_pr)
    monkeypatch.setattr(workflows_5830.api_client, "fetch_commit_check_runs", fake_runs)
    summaries = workflows_5830.require_named_consumer_gate_success("tok")
    assert summaries[0]["name"] == checks_payload[0]["name"]


def _github_token_for_live_gate() -> str | None:
    import os

    for key in ("GITHUB_TOKEN", "GH_TOKEN", "WORKFLOWS_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    return None


def test_issue_5830_live_named_consumer_gate() -> None:
    """Live gate for trip-planner#2131; skipped locally when no GitHub token is set."""
    token = _github_token_for_live_gate()
    if not token:
        pytest.skip("GitHub token required for live trip-planner#2131 consumer gate")
    workflows_5830.require_named_consumer_gate_success(token)


def test_issue_5830_require_named_consumer_gate_raises_when_red(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    head = "deadbeef" * 5
    monkeypatch.setattr(
        workflows_5830.api_client,
        "fetch_pull_request",
        lambda *_a, **_k: {"head": {"sha": head}},
    )
    monkeypatch.setattr(
        workflows_5830.api_client,
        "fetch_commit_check_runs",
        lambda *_a, **_k: [
            {
                "head_sha": head,
                "name": "Dependency resolution failure in cross-repo-full-product on sync PR st",
                "conclusion": "failure",
            }
        ],
    )
    with pytest.raises(workflows_5830.NamedConsumerGateError, match="failure"):
        workflows_5830.require_named_consumer_gate_success("tok")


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
