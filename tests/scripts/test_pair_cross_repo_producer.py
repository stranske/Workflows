"""Maint 52 must not publish a dev-tool wave its pinned cross-repo producer rejects.

Reproduces stranske/trip-planner#2131 (Workflows#5828): the wave bumped trip-planner to
``ruff==0.17.6`` while ``TPP_PINNED_REF`` still pointed at a Travel-Plan-Permission
commit pinning ``ruff==0.17.5``, so Cross-Repo Smoke failed with ResolutionImpossible.

Workflows#5830: dev pins already matched, but ``requirements.lock`` still pinned
``opentelemetry-api==1.45.3`` under a producer runtime range of ``>=1.46,<1.47``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from scripts import pair_cross_repo_producer as pair

REPO_ROOT = Path(__file__).resolve().parents[2]
MAINT52 = REPO_ROOT / ".github/workflows/maint-52-sync-dev-versions.yml"

PRODUCER = "stranske/Travel-Plan-Permission"
OLD = "50992156e4a1f97c1115b6c7af84a219a3b9aae7"
HEAD = "d74324624ca411369b277e48e0df30b952e0a206"
# Producer revision trip-planner#2131 pinned by hand (Workflows#5830 evidence).
PINNED_NEW = "16701a184b33af6896f6cc891f3f04fcc1392905"

WORKFLOW = f"""\
name: Cross-Repo Smoke

env:
  TPP_PINNED_REF: {OLD}
  SECTION15_EVIDENCE_DIR: ${{{{ github.workspace }}}}/section15-evidence

jobs:
  cross-repo-full-product:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout trip-planner (PR head)
        uses: actions/checkout@v7
        with:
          path: trip-planner
      - name: Checkout Travel-Plan-Permission at pinned ref
        uses: actions/checkout@v7
        with:
          repository: {PRODUCER}
          ref: ${{{{ env.TPP_PINNED_REF }}}}
          path: Travel-Plan-Permission
"""


def _pyproject(ruff: str, black: str, otel: str = "opentelemetry-api>=1.45,<1.47") -> str:
    return (
        "[project]\n"
        f'dependencies = ["{otel}"]\n'
        "[project.optional-dependencies]\n"
        f'dev = ["ruff=={ruff}", "black=={black}", "mypy==2.4.1"]\n'
    )


# What the #2131 wave wrote into trip-planner, and the two producer revisions.
CONSUMER_AFTER_WAVE = _pyproject("0.17.6", "26.12.0")
PRODUCER_AT_OLD = _pyproject("0.17.5", "26.10.1")
PRODUCER_AT_HEAD = _pyproject("0.17.6", "26.12.0")
DOC_LINE = f"Real routes; `.github/workflows/cross-repo-smoke.yml` pins TPP `{OLD}`.\n"
HISTORY_LINE = f"Issue #2038 snapshot {OLD} is kept for history.\n"


def _consumer(tmp_path: Path) -> Path:
    (tmp_path / ".github/workflows").mkdir(parents=True)
    (tmp_path / ".github/workflows/cross-repo-smoke.yml").write_text(WORKFLOW)
    (tmp_path / "pyproject.toml").write_text(CONSUMER_AFTER_WAVE)
    (tmp_path / "requirements.lock").write_text("ruff==0.17.6\n    # via x\n")
    snapshot = tmp_path / "tests/fixtures/tpp_dev_pins" / OLD / "pyproject.toml"
    snapshot.parent.mkdir(parents=True)
    snapshot.write_text(PRODUCER_AT_OLD)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/design-coverage-map.md").write_text(DOC_LINE + HISTORY_LINE)
    return tmp_path


def _fetcher(head_text: str):
    texts = {OLD: PRODUCER_AT_OLD, HEAD: head_text}
    return (
        lambda repository, ref: (repository == PRODUCER or pytest.fail(repository)) and texts[ref]
    )


def test_finds_sha_pinned_producer_and_ignores_unpinned_checkouts() -> None:
    assert pair.find_pinned_producers(WORKFLOW) == [
        pair.PinnedProducer("TPP_PINNED_REF", PRODUCER, OLD)
    ]
    template = REPO_ROOT / "templates/consumer-repo/.github/workflows/cross-repo-smoke.yml"
    assert pair.find_pinned_producers(template.read_text()) == []


def test_issue_2131_wave_conflicts_with_the_pinned_producer() -> None:
    assert pair.find_pin_conflicts(CONSUMER_AFTER_WAVE, PRODUCER_AT_OLD) == [
        "black: consumer 'black==26.12.0' vs producer 'black==26.10.1'",
        "ruff: consumer 'ruff==0.17.6' vs producer 'ruff==0.17.5'",
    ]
    assert pair.find_pin_conflicts(CONSUMER_AFTER_WAVE, PRODUCER_AT_HEAD) == []


def test_wave_advances_the_pin_when_producer_head_co_resolves(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _consumer(tmp_path)
    touched: list[str] = []

    status = pair.pair(root, _fetcher(PRODUCER_AT_HEAD), lambda repo: HEAD, touched)

    assert status == 0
    workflow = (root / ".github/workflows/cross-repo-smoke.yml").read_text()
    assert f"TPP_PINNED_REF: {HEAD}\n" in workflow and OLD not in workflow
    # The pinned commit now co-resolves, so a regenerated wave is a no-op.
    assert pair.find_pinned_producers(workflow)[0].ref == HEAD
    new_snapshot = root / "tests/fixtures/tpp_dev_pins" / HEAD / "pyproject.toml"
    assert new_snapshot.read_text() == PRODUCER_AT_HEAD
    assert (root / "tests/fixtures/tpp_dev_pins" / OLD / "pyproject.toml").is_file()
    doc = (root / "docs/design-coverage-map.md").read_text()
    assert doc == DOC_LINE.replace(OLD, HEAD) + HISTORY_LINE
    assert touched == [
        ".github/workflows/cross-repo-smoke.yml",
        f"tests/fixtures/tpp_dev_pins/{HEAD}/pyproject.toml",
        "docs/design-coverage-map.md",
    ]
    assert "blocking=2 pairable=2" in capsys.readouterr().out


def test_wave_is_held_when_producer_head_still_conflicts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _consumer(tmp_path)
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}

    status = pair.pair(root, _fetcher(PRODUCER_AT_OLD), lambda repo: HEAD)

    assert status == pair.EXIT_DEFERRED == 3
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before
    out = capsys.readouterr().out
    assert "DEFERRED" in out and "blocking=2 pairable=0" in out
    assert f"Clears when {PRODUCER} merges its dev-tool sync" in out


def test_co_resolving_pin_is_left_alone(tmp_path: Path) -> None:
    root = _consumer(tmp_path)
    (root / "pyproject.toml").write_text(PRODUCER_AT_OLD)
    calls: list[str] = []

    status = pair.pair(root, _fetcher(PRODUCER_AT_HEAD), lambda repo: calls.append(repo) or HEAD)

    assert status == 0 and calls == []
    assert OLD in (root / ".github/workflows/cross-repo-smoke.yml").read_text()


def test_issue_5830_deliberate_break_stale_lock_still_conflicts() -> None:
    """Deliberate-break guard: unpersisted lock repair leaves producer conflicts (#5830)."""
    lock = "opentelemetry-api==1.45.3\n"
    producer = _pyproject("0.17.6", "26.12.0", otel="opentelemetry-api>=1.46,<1.47")
    assert pair.find_lock_conflicts(lock, producer)
    repaired, fixes = pair.repair_lock_conflicts(lock, producer)
    assert fixes and pair.find_lock_conflicts(repaired, producer) == []
    with pytest.raises(AssertionError):
        assert pair.find_lock_conflicts(lock, producer) == []


def test_uv_lock_via_comments_stay_attached_after_otel_repair() -> None:
    """Trip-planner uses uv pip compile locks (no hashes) with indented # via lines."""
    lock = (
        "opentelemetry-api==1.45.3\n"
        "    # via trip-planner (pyproject.toml)\n"
        "ruff==0.17.6\n"
        "    # via trip-planner (pyproject.toml)\n"
    )
    producer = _pyproject("0.17.6", "26.12.0", otel="opentelemetry-api>=1.46,<1.47")

    repaired, fixes = pair.repair_lock_conflicts(lock, producer)

    assert fixes
    assert "opentelemetry-api==1.46\n" in repaired
    assert "    # via trip-planner (pyproject.toml)\n" in repaired
    assert pair.find_lock_conflicts(repaired, producer) == []


def test_lock_conflict_with_new_pin_is_repaired(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _consumer(tmp_path)
    (root / "requirements.lock").write_text("opentelemetry-api==1.45.3\n")
    head = _pyproject("0.17.6", "26.12.0", otel="opentelemetry-api>=1.46,<1.47")

    assert pair.pair(root, _fetcher(head), lambda repo: HEAD) == 0
    out = capsys.readouterr().out
    assert "repaired lock" in out
    assert "opentelemetry-api==1.46" in (root / "requirements.lock").read_text()
    assert "WARNING lock conflict" not in out


def _issue_5830_prepared_root(tmp_path: Path) -> tuple[Path, pair.Fetch]:
    """Consumer already pinned to PINNED_NEW; dev pins co-resolve; lock still at 1.45.3."""
    root = _consumer(tmp_path)
    pinned = _pyproject("0.17.6", "26.12.0", otel="opentelemetry-api>=1.46,<1.47")
    (root / ".github/workflows/cross-repo-smoke.yml").write_text(WORKFLOW.replace(OLD, PINNED_NEW))
    (root / "pyproject.toml").write_text(PRODUCER_AT_HEAD)
    (root / "requirements.lock").write_text("opentelemetry-api==1.45.3\n")

    def fetch(repository: str, ref: str) -> str:
        assert repository == PRODUCER
        return {PINNED_NEW: pinned}[ref]

    return root, fetch


def test_issue_5830_repairs_lock_when_dev_pins_already_co_resolve(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Trip-planner#2131 advanced TPP_PINNED_REF by hand while the lock stayed at 1.45.3."""
    root, fetch = _issue_5830_prepared_root(tmp_path)

    assert pair.pair(root, fetch, lambda repo: HEAD) == 0
    assert "dev co-resolves; repairing requirements.lock" in capsys.readouterr().out
    assert "opentelemetry-api==1.46" in (root / "requirements.lock").read_text()


def test_deliberate_break_issue_5830_named_test_fails_without_lock_persist(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Acceptance: unpersisted lock repair reintroduces the #5830 failure mode."""

    def apply_without_persist(
        root: Path, producer_text: str, touched: list[str]
    ) -> tuple[list[str], list[str]]:
        lockfile = root / pair.LOCKFILE_FILE
        if not lockfile.is_file():
            return [], []
        original = lockfile.read_text(encoding="utf-8")
        remaining = pair.find_lock_conflicts(original, producer_text)
        if remaining and pair._lockfile_uses_hashes(original):
            return [], remaining
        repaired, fixes = pair.repair_lock_conflicts(original, producer_text)
        remaining = pair.find_lock_conflicts(repaired, producer_text)
        return fixes, remaining

    monkeypatch.setattr(pair, "_apply_lock_repairs", apply_without_persist)
    root, fetch = _issue_5830_prepared_root(tmp_path)

    assert pair.pair(root, fetch, lambda repo: HEAD) == 0
    capsys.readouterr()
    with pytest.raises(AssertionError):
        assert "opentelemetry-api==1.46" in (root / "requirements.lock").read_text()


def test_unrepairable_lock_conflict_defers_the_wave(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _consumer(tmp_path)
    (root / "pyproject.toml").write_text(PRODUCER_AT_HEAD)
    (root / "requirements.lock").write_text("opentelemetry-api==1.45.3\n")
    pinned = _pyproject("0.17.6", "26.12.0", otel="opentelemetry-api<1.40")

    assert pair.pair(root, _fetcher(pinned), lambda repo: HEAD) == pair.EXIT_DEFERRED
    assert "lock blocking=" in capsys.readouterr().out


def test_hashed_lock_conflict_defers_instead_of_partial_repair(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lock = (
        "opentelemetry-api==1.45.3 \\\n"
        "    --hash=sha256:aaaa \\\n"
        "    --hash=sha256:bbbb\n"
        "    # via x\n"
        "ruff==0.17.6 --hash=sha256:cccc\n"
    )
    root = _consumer(tmp_path)
    (root / "pyproject.toml").write_text(PRODUCER_AT_HEAD)
    (root / "requirements.lock").write_text(lock)
    pinned = _pyproject("0.17.6", "26.12.0", otel="opentelemetry-api>=1.46,<1.47")

    assert pair.pair(root, _fetcher(pinned), lambda repo: HEAD) == pair.EXIT_DEFERRED
    assert (root / "requirements.lock").read_text() == lock
    assert "lock blocking=" in capsys.readouterr().out


def test_lock_repair_preserves_environment_markers() -> None:
    lock = 'demo==1.0; python_version < "3.12"\n'
    producer_text = (
        "[project]\n"
        'dependencies = ["demo>=2.0"]\n'
        "[project.optional-dependencies]\n"
        'dev = ["ruff==0.17.6"]\n'
    )

    repaired, fixes = pair.repair_lock_conflicts(lock, producer_text)

    assert fixes
    assert 'demo==2.0; python_version < "3.12"' in repaired


def test_hashed_lock_conflict_is_reported_not_raised() -> None:
    lock = (
        "opentelemetry-api==1.45.3 \\\n"
        "    --hash=sha256:aaaa \\\n"
        "    --hash=sha256:bbbb\n"
        "    # via x\n"
        "ruff==0.17.6 --hash=sha256:cccc\n"
    )
    producer = _pyproject("0.17.6", "26.12.0", otel="opentelemetry-api>=1.46,<1.47")

    conflicts = pair.find_lock_conflicts(lock, producer)

    assert len(conflicts) == 1 and conflicts[0].startswith("opentelemetry-api:")


def test_maint52_runs_pairing_and_holds_the_wave_on_exit_3() -> None:
    text = MAINT52.read_text(encoding="utf-8")
    assert text.count("scripts/pair_cross_repo_producer.py") >= 3  # checkout, hash, artifact
    sync = text[text.index("- name: Sync versions (existing dev deps)") :]
    sync = sync[: sync.index("- name: Add dev dependencies")]
    assert re.search(r"pair_cross_repo_producer\.py --touched-out \.\./pair_touched\.txt", sync)
    held = sync[sync.index('if [ "$pair_status" -eq 3 ]') :]
    assert held.index('echo "has_changes=false"') < held.index('echo "has_changes=true"')
    assert "git add --pathspec-from-file=../pair_touched.txt" in text
