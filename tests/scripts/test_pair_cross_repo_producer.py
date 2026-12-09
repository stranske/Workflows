"""Maint 52 must not publish a dev-tool wave its pinned cross-repo producer rejects.

Reproduces stranske/trip-planner#2131 (Workflows#5828): the wave bumped trip-planner to
``ruff==0.17.6`` while ``TPP_PINNED_REF`` still pointed at a Travel-Plan-Permission
commit pinning ``ruff==0.17.5``, so Cross-Repo Smoke failed with ResolutionImpossible.

Workflows#5830: dev pins already matched, but ``requirements.lock`` still pinned
``opentelemetry-api==1.45.3`` under a producer runtime range of ``>=1.46,<1.47``.
"""

from __future__ import annotations

import re
import subprocess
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


def test_gt_producer_specifier_suggests_lock_bump_without_type_error() -> None:
    """``>`` lower bounds use release bumps; ``Version + Version`` is invalid."""
    producer = _pyproject("0.17.6", "26.12.0", otel="opentelemetry-api>1.45")
    lock = "opentelemetry-api==1.45\n"

    repaired, fixes = pair.repair_lock_conflicts(lock, producer)

    assert fixes
    assert "opentelemetry-api==1.46" in repaired
    assert pair.find_lock_conflicts(repaired, producer) == []


def test_lock_conflicts_skip_inactive_markers_and_strip_inline_comments() -> None:
    lock = (
        "opentelemetry-api==1.45.3 ; python_version < '2.0'\n" "ruff==0.17.5  # inline pin note\n"
    )
    producer = _pyproject("0.17.6", "26.12.0", otel="opentelemetry-api>=1.46,<1.47")

    conflicts = pair.find_lock_conflicts(lock, producer)

    assert len(conflicts) == 1 and conflicts[0].startswith("ruff:")


def test_repair_lock_conflicts_strip_inline_comments_and_skip_inactive_markers() -> None:
    lock = 'demo==1.0 ; python_version < "2.0"\nruff==0.17.5  # keep this comment trail\n'
    producer_text = (
        "[project]\n"
        'dependencies = ["ruff>=0.17.6"]\n'
        "[project.optional-dependencies]\n"
        'dev = ["black==26.12.0"]\n'
    )

    repaired, fixes = pair.repair_lock_conflicts(lock, producer_text)

    assert fixes and "ruff==0.17.6" in repaired
    assert "# keep this comment trail" in repaired
    assert "demo==1.0" in repaired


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


def test_deliberate_break_issue_5830_named_test_fails_without_lock_persist(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Acceptance: unpersisted lock repair reintroduces the #5830 failure mode."""
    root, fetch = _issue_5830_prepared_root(tmp_path)
    real_write_text = Path.write_text

    def skip_lock_write(self, text, encoding="utf-8"):
        if self.name == pair.LOCKFILE_FILE.name and self.parent == root:
            return None
        return real_write_text(self, text, encoding=encoding)

    monkeypatch.setattr(Path, "write_text", skip_lock_write)
    lockfile = root / pair.LOCKFILE_FILE

    assert pair.pair(root, fetch, lambda repo: HEAD) == 0
    capsys.readouterr()
    with pytest.raises(AssertionError):
        assert "opentelemetry-api==1.46" in lockfile.read_text()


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


def test_wildcard_producer_pin_defers_instead_of_crashing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _consumer(tmp_path)
    (root / "pyproject.toml").write_text(_pyproject("0.17.6", "26.12.0", otel="demo>=1,<3"))
    lock = "demo==1\n"
    (root / "requirements.lock").write_text(lock)
    pinned = _pyproject("0.17.6", "26.12.0", otel="demo==2.*")

    def fetch(repository: str, ref: str) -> str:
        assert repository == PRODUCER
        return {OLD: pinned}[ref]

    assert pair.pair(root, fetch, lambda repo: HEAD) == pair.EXIT_DEFERRED
    assert (root / "requirements.lock").read_text() == lock
    out = capsys.readouterr().out
    assert "DEFERRED" in out and "lock blocking=" in out


def test_incompatible_consumer_and_producer_ranges_defer_without_saving_draft(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _consumer(tmp_path)
    (root / "pyproject.toml").write_text(_pyproject("0.17.6", "26.12.0", otel="demo>=1,<2"))
    lock = "demo==1\n"
    (root / "requirements.lock").write_text(lock)
    pinned = _pyproject("0.17.6", "26.12.0", otel="demo>=2,<3")

    def fetch(repository: str, ref: str) -> str:
        assert repository == PRODUCER
        return {OLD: pinned}[ref]

    assert pair.pair(root, fetch, lambda repo: HEAD) == pair.EXIT_DEFERRED
    assert (root / "requirements.lock").read_text() == lock
    out = capsys.readouterr().out
    assert "DEFERRED" in out and "lock blocking=" in out


def test_failed_uv_regeneration_defers_instead_of_saving_unregenerated_draft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, fetch = _issue_5830_prepared_root(tmp_path)
    lock = "# uv pip compile pyproject.toml -o requirements.lock\nopentelemetry-api==1.45.3\n"
    (root / "requirements.lock").write_text(lock)

    def fail_run(tokens, *, cwd, check, capture_output, text):
        raise subprocess.CalledProcessError(1, tokens, stderr="resolution failed")

    monkeypatch.setattr(pair.subprocess, "run", fail_run)

    assert pair.pair(root, fetch, lambda repo: HEAD) == pair.EXIT_DEFERRED
    assert (root / "requirements.lock").read_text() == lock
    out = capsys.readouterr().out
    assert "DEFERRED" in out and "lock blocking=" in out


def test_uv_regeneration_violating_consumer_defers_and_restores_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, fetch = _issue_5830_prepared_root(tmp_path)
    lock_header = "# uv pip compile pyproject.toml -o requirements.lock\n"
    lock = lock_header + "opentelemetry-api==1.45.3\n"
    (root / "requirements.lock").write_text(lock)
    bad_compiled = lock_header + "opentelemetry-api==1.46.0\nruff==0.17.5\n"

    def bad_run(tokens, *, cwd, check, capture_output, text):
        (cwd / "requirements.lock").write_text(bad_compiled, encoding="utf-8")
        return subprocess.CompletedProcess(tokens, 0, "", "")

    monkeypatch.setattr(pair.subprocess, "run", bad_run)

    assert pair.pair(root, fetch, lambda repo: HEAD) == pair.EXIT_DEFERRED
    assert (root / "requirements.lock").read_text() == lock
    out = capsys.readouterr().out
    assert "DEFERRED" in out and "lock blocking=" in out


def test_lock_repair_preserves_environment_markers() -> None:
    lock = 'demo==1.0; python_version >= "3.12"\n'
    producer_text = (
        "[project]\n"
        'dependencies = ["demo>=2.0"]\n'
        "[project.optional-dependencies]\n"
        'dev = ["ruff==0.17.6"]\n'
    )

    repaired, fixes = pair.repair_lock_conflicts(lock, producer_text)

    assert fixes
    assert 'demo==2.0; python_version >= "3.12"' in repaired


def test_deferred_second_producer_leaves_first_producer_untouched(tmp_path: Path) -> None:
    root = _consumer(tmp_path)
    second_producer = "stranske/Other-Producer"
    second_old = "1111111111111111111111111111111111111111"
    second_head = "2222222222222222222222222222222222222222"
    multi_workflow = (
        WORKFLOW.replace(
            f"  TPP_PINNED_REF: {OLD}\n",
            f"  TPP_PINNED_REF: {OLD}\n  OTHER_PINNED_REF: {second_old}\n",
        )
        + f"""\
      - name: Checkout Other-Producer at pinned ref
        uses: actions/checkout@v7
        with:
          repository: {second_producer}
          ref: ${{{{ env.OTHER_PINNED_REF }}}}
          path: Other-Producer
"""
    )
    (root / ".github/workflows/cross-repo-smoke.yml").write_text(multi_workflow)
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    touched: list[str] = []

    def fetch(repository: str, ref: str) -> str:
        if repository == PRODUCER:
            return {OLD: PRODUCER_AT_OLD, HEAD: PRODUCER_AT_HEAD}[ref]
        if repository == second_producer:
            return {second_old: PRODUCER_AT_OLD, second_head: PRODUCER_AT_OLD}[ref]
        raise AssertionError(repository)

    heads = {PRODUCER: HEAD, second_producer: second_head}
    status = pair.pair(root, fetch, lambda repo: heads[repo], touched)

    assert status == pair.EXIT_DEFERRED
    assert touched == []
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before


def test_two_producers_both_advance_and_deduplicate_shared_paths(tmp_path: Path) -> None:
    root = _consumer(tmp_path)
    second_producer = "stranske/Other-Producer"
    second_old = "1111111111111111111111111111111111111111"
    second_head = "2222222222222222222222222222222222222222"
    second_doc_line = (
        f"Other routes; `.github/workflows/cross-repo-smoke.yml` pins `{second_old}`.\n"
    )
    multi_workflow = (
        WORKFLOW.replace(
            f"  TPP_PINNED_REF: {OLD}\n",
            f"  TPP_PINNED_REF: {OLD}\n  OTHER_PINNED_REF: {second_old}\n",
        )
        + f"""\
      - name: Checkout Other-Producer at pinned ref
        uses: actions/checkout@v7
        with:
          repository: {second_producer}
          ref: ${{{{ env.OTHER_PINNED_REF }}}}
          path: Other-Producer
"""
    )
    (root / ".github/workflows/cross-repo-smoke.yml").write_text(multi_workflow)
    second_snapshot = root / "tests/fixtures/other_dev_pins" / second_old / "pyproject.toml"
    second_snapshot.parent.mkdir(parents=True)
    second_snapshot.write_text(PRODUCER_AT_OLD)
    (root / "docs/design-coverage-map.md").write_text(DOC_LINE + second_doc_line + HISTORY_LINE)
    touched: list[str] = []

    def fetch(repository: str, ref: str) -> str:
        if repository == PRODUCER:
            return {OLD: PRODUCER_AT_OLD, HEAD: PRODUCER_AT_HEAD}[ref]
        if repository == second_producer:
            return {second_old: PRODUCER_AT_OLD, second_head: PRODUCER_AT_HEAD}[ref]
        raise AssertionError(repository)

    heads = {PRODUCER: HEAD, second_producer: second_head}
    status = pair.pair(root, fetch, lambda repo: heads[repo], touched)

    assert status == 0
    workflow = (root / ".github/workflows/cross-repo-smoke.yml").read_text()
    assert f"TPP_PINNED_REF: {HEAD}\n" in workflow and OLD not in workflow
    assert f"OTHER_PINNED_REF: {second_head}\n" in workflow and second_old not in workflow
    assert (root / "tests/fixtures/tpp_dev_pins" / HEAD / "pyproject.toml").read_text() == (
        PRODUCER_AT_HEAD
    )
    assert (
        root / "tests/fixtures/other_dev_pins" / second_head / "pyproject.toml"
    ).read_text() == (PRODUCER_AT_HEAD)
    assert (root / "docs/design-coverage-map.md").read_text() == (
        DOC_LINE.replace(OLD, HEAD)
        + second_doc_line.replace(second_old, second_head)
        + HISTORY_LINE
    )
    assert touched == [
        ".github/workflows/cross-repo-smoke.yml",
        f"tests/fixtures/tpp_dev_pins/{HEAD}/pyproject.toml",
        "docs/design-coverage-map.md",
        f"tests/fixtures/other_dev_pins/{second_head}/pyproject.toml",
    ]


def test_two_producers_with_conflicting_lock_repairs_defer_cleanly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _consumer(tmp_path)
    second_producer = "stranske/Other-Producer"
    second_old = "1111111111111111111111111111111111111111"
    multi_workflow = (
        WORKFLOW.replace(
            f"  TPP_PINNED_REF: {OLD}\n",
            f"  TPP_PINNED_REF: {OLD}\n  OTHER_PINNED_REF: {second_old}\n",
        )
        + f"""\
      - name: Checkout Other-Producer at pinned ref
        uses: actions/checkout@v7
        with:
          repository: {second_producer}
          ref: ${{{{ env.OTHER_PINNED_REF }}}}
          path: Other-Producer
"""
    )
    (root / ".github/workflows/cross-repo-smoke.yml").write_text(multi_workflow)
    (root / "pyproject.toml").write_text(_pyproject("0.17.6", "26.12.0", otel="demo>=1,<4"))
    (root / "requirements.lock").write_text("demo==1\n")
    producer_a = _pyproject("0.17.6", "26.12.0", otel="demo>=2,<4")
    producer_b = _pyproject("0.17.6", "26.12.0", otel="demo>=1,<4,!=2")
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    touched: list[str] = []

    def fetch(repository: str, ref: str) -> str:
        if repository == PRODUCER:
            return {OLD: producer_a}[ref]
        if repository == second_producer:
            return {second_old: producer_b}[ref]
        raise AssertionError(repository)

    status = pair.pair(root, fetch, lambda repo: HEAD, touched)

    assert status == pair.EXIT_DEFERRED
    assert touched == []
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before
    out = capsys.readouterr().out
    assert "DEFERRED" in out and "lock blocking=" in out


def test_find_pinned_producers_ignores_job_and_step_env_overrides() -> None:
    job_override = WORKFLOW.replace(
        "    runs-on: ubuntu-latest\n",
        f"    runs-on: ubuntu-latest\n    env:\n      TPP_PINNED_REF: {HEAD}\n",
    )
    assert pair.find_pinned_producers(job_override) == []

    step_override = WORKFLOW.replace(
        "          path: Travel-Plan-Permission\n",
        f"          path: Travel-Plan-Permission\n        env:\n          tpp_pinned_ref: {HEAD}\n",
    )
    assert pair.find_pinned_producers(step_override) == []

    mixed_jobs = job_override + f"""\
  unshadowed-job:
    runs-on: ubuntu-latest
    env:
      OTHER_VAR: "1"
    steps:
      - name: Checkout Travel-Plan-Permission at top-level ref
        uses: actions/checkout@v7
        with:
          repository: {PRODUCER}
          ref: ${{{{ env.TPP_PINNED_REF }}}}
"""
    assert pair.find_pinned_producers(mixed_jobs) == [
        pair.PinnedProducer("TPP_PINNED_REF", PRODUCER, OLD)
    ]


def test_uv_lock_header_uses_compile_when_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, fetch = _issue_5830_prepared_root(tmp_path)
    lock_header = "# uv pip compile pyproject.toml -o requirements.lock\n"
    (root / "requirements.lock").write_text(lock_header + "opentelemetry-api==1.45.3\n")
    compiled = lock_header + "opentelemetry-api==1.46.0\n    # via trip-planner (pyproject.toml)\n"
    calls: list[list[str]] = []

    def fake_run(tokens, *, cwd, check, capture_output, text):
        calls.append(tokens)
        (cwd / "requirements.lock").write_text(compiled, encoding="utf-8")
        return subprocess.CompletedProcess(tokens, 0, "", "")

    monkeypatch.setattr(pair.subprocess, "run", fake_run)

    assert pair.pair(root, fetch, lambda repo: HEAD) == 0
    assert calls and "--upgrade-package" in calls[0]
    assert "opentelemetry-api==1.46.0" in (root / "requirements.lock").read_text()


def test_two_producers_uv_compile_keeps_both_planned_upgrades(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second producer's uv compile must start from the first producer's planned lock."""
    root = _consumer(tmp_path)
    second_producer = "stranske/Other-Producer"
    second_ref = "1111111111111111111111111111111111111111"
    multi_workflow = (
        WORKFLOW.replace(OLD, PINNED_NEW).replace(
            f"  TPP_PINNED_REF: {PINNED_NEW}\n",
            f"  TPP_PINNED_REF: {PINNED_NEW}\n  OTHER_PINNED_REF: {second_ref}\n",
        )
        + f"""\
      - name: Checkout Other-Producer at pinned ref
        uses: actions/checkout@v7
        with:
          repository: {second_producer}
          ref: ${{{{ env.OTHER_PINNED_REF }}}}
          path: Other-Producer
"""
    )
    (root / ".github/workflows/cross-repo-smoke.yml").write_text(multi_workflow)
    (root / "pyproject.toml").write_text(PRODUCER_AT_HEAD)
    lock_header = "# uv pip compile pyproject.toml -o requirements.lock\n"
    (root / "requirements.lock").write_text(lock_header + "demo==1.0\nopentelemetry-api==1.45.3\n")
    first_text = _pyproject("0.17.6", "26.12.0", otel="opentelemetry-api>=1.46,<1.47")
    second_text = _pyproject("0.17.6", "26.12.0", otel="demo>=2.0")

    def fetch(repository: str, ref: str) -> str:
        if repository == PRODUCER:
            return {PINNED_NEW: first_text}[ref]
        if repository == second_producer:
            return {second_ref: second_text}[ref]
        raise AssertionError(repository)

    def fake_uv(tokens, *, cwd, check, capture_output, text):
        # Like uv pip compile: start from the lockfile on disk, apply the upgrades.
        lockfile = cwd / "requirements.lock"
        upgrades = dict(
            tokens[i + 1].split("==", 1)
            for i, token in enumerate(tokens)
            if token == "--upgrade-package"
        )
        lines = [
            (
                f"{line.split('==', 1)[0]}=={upgrades[line.split('==', 1)[0]]}"
                if line.split("==", 1)[0] in upgrades
                else line
            )
            for line in lockfile.read_text(encoding="utf-8").splitlines()
        ]
        lockfile.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return subprocess.CompletedProcess(tokens, 0, "", "")

    monkeypatch.setattr(pair.subprocess, "run", fake_uv)
    heads = {PRODUCER: PINNED_NEW, second_producer: second_ref}

    assert pair.pair(root, fetch, lambda repo: heads[repo]) == 0
    lock = (root / "requirements.lock").read_text()
    assert "opentelemetry-api==1.46" in lock
    assert "demo==2.0" in lock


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
    assert text.count("scripts/pair_cross_repo_producer.py") >= 4  # checkout, hash, artifact, step
    sync = text[text.index("- name: Sync versions (existing dev deps)") :]
    sync = sync[: sync.index("- name: Add dev dependencies")]
    assert "pair_cross_repo_producer.py" not in sync
    add_deps_idx = text.index("- name: Add dev dependencies")
    pair_idx = text.index("- name: Pair cross-repo producer")
    create_idx = text.index("- name: Create sync PR")
    dry_run_idx = text.index("- name: Dry run summary")
    assert add_deps_idx < pair_idx < create_idx < dry_run_idx
    pair_step = text[pair_idx:create_idx]
    assert "if: steps.check.outputs.has_pyproject == 'true'" in pair_step
    assert "GH_TOKEN: ${{ env.REPO_TOKEN }}" in pair_step
    assert "MATRIX_REPO: ${{ matrix.repo }}" in pair_step
    assert re.search(
        r"pair_cross_repo_producer\.py --touched-out \.\./pair_touched\.txt", pair_step
    )
    held = pair_step[pair_step.index('if [ "$pair_status" -eq 3 ]') :]
    assert held.index('echo "has_changes=false"') < held.index('echo "has_changes=true"')
    create_step = text[create_idx:dry_run_idx]
    assert "steps.pair.outputs.has_changes == 'true'" in create_step
    assert "steps.add_deps.outputs.has_changes" not in create_step
    assert "git add --pathspec-from-file=../pair_touched.txt" in create_step
    dry_run_step = text[dry_run_idx:]
    assert "steps.pair.outputs.has_changes == 'true'" in dry_run_step
    # Maint 71 source_sha replays may predate the helper: hash, upload and
    # pairing must tolerate its absence, keeping exit-3 holds when present.
    hash_step = text[text.index("- name: Compute wave hash") :]
    hash_step = hash_step[: hash_step.index("- name: Record settled canonical source commit")]
    assert "if [ -f scripts/pair_cross_repo_producer.py ]; then" in hash_step
    upload_step = text[text.index("- name: Upload sync script") :]
    upload_step = upload_step[: upload_step.index("  sync:")]
    assert "if-no-files-found: ignore" in upload_step
    guard = "if [ ! -f ../scripts/pair_cross_repo_producer.py ]; then"
    assert guard in pair_step
    absent = pair_step[pair_step.index(guard) : pair_step.index("pair_status=0")]
    assert 'echo "has_changes=true"' in absent and "exit 0" in absent
    assert pair_step.index(guard) < pair_step.index('if [ "$pair_status" -eq 3 ]')


def test_main_writes_touched_manifest_for_the_commit_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _consumer(tmp_path / "consumer")
    manifest = tmp_path / "pair_touched.txt"
    monkeypatch.setattr(pair, "gh_fetch", _fetcher(PRODUCER_AT_HEAD))
    monkeypatch.setattr(pair, "gh_resolve_head", lambda repo: HEAD)

    status = pair.main(["--root", str(root), "--touched-out", str(manifest)])

    assert status == 0
    assert manifest.read_text(encoding="utf-8").splitlines() == [
        ".github/workflows/cross-repo-smoke.yml",
        f"tests/fixtures/tpp_dev_pins/{HEAD}/pyproject.toml",
        "docs/design-coverage-map.md",
    ]


def test_main_writes_empty_manifest_and_exit_3_when_deferred(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _consumer(tmp_path / "consumer")
    manifest = tmp_path / "pair_touched.txt"
    monkeypatch.setattr(pair, "gh_fetch", _fetcher(PRODUCER_AT_OLD))
    monkeypatch.setattr(pair, "gh_resolve_head", lambda repo: HEAD)

    status = pair.main(["--root", str(root), "--touched-out", str(manifest)])

    assert status == pair.EXIT_DEFERRED
    assert manifest.is_file() and manifest.read_text(encoding="utf-8") == ""
