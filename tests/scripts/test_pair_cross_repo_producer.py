"""Maint 52 must not publish a dev-tool wave its pinned cross-repo producer rejects.

Reproduces stranske/trip-planner#2131 (Workflows#5828): the wave bumped trip-planner to
``ruff==0.17.6`` while ``TPP_PINNED_REF`` still pointed at a Travel-Plan-Permission
commit pinning ``ruff==0.17.5``, so Cross-Repo Smoke failed with ResolutionImpossible.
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
    dynamic_repo_workflow = WORKFLOW.replace(PRODUCER, "${{ vars.PRODUCER_REPO }}")
    assert pair.find_pinned_producers(dynamic_repo_workflow) == []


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


def test_lock_conflict_with_new_pin_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _consumer(tmp_path)
    (root / "requirements.lock").write_text("opentelemetry-api==1.45.3\n")
    head = _pyproject("0.17.6", "26.12.0", otel="opentelemetry-api>=1.46,<1.47")

    assert pair.pair(root, _fetcher(head), lambda repo: HEAD) == 0
    assert "WARNING lock conflict" in capsys.readouterr().out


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


def test_lock_conflicts_skip_inactive_markers_and_strip_inline_comments() -> None:
    lock = (
        "opentelemetry-api==1.45.3 ; python_version < '2.0'\n" "ruff==0.17.5  # inline pin note\n"
    )
    producer = _pyproject("0.17.6", "26.12.0", otel="opentelemetry-api>=1.46,<1.47")

    conflicts = pair.find_lock_conflicts(lock, producer)

    assert len(conflicts) == 1 and conflicts[0].startswith("ruff:")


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


def test_maint52_runs_pairing_and_holds_the_wave_on_exit_3() -> None:
    text = MAINT52.read_text(encoding="utf-8")
    assert text.count("scripts/pair_cross_repo_producer.py") >= 3  # checkout, hash, artifact
    sync = text[text.index("- name: Sync versions (existing dev deps)") :]
    sync = sync[: sync.index("- name: Add dev dependencies")]
    assert re.search(r"pair_cross_repo_producer\.py --touched-out \.\./pair_touched\.txt", sync)
    held = sync[sync.index('if [ "$pair_status" -eq 3 ]') :]
    assert held.index('echo "has_changes=false"') < held.index('echo "has_changes=true"')
    assert "git add --pathspec-from-file=../pair_touched.txt" in text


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


def test_find_pinned_producers_ignores_malformed_jobs_and_steps() -> None:
    assert pair.find_pinned_producers(f"env:\n  TPP_PINNED_REF: {OLD}\njobs: []\n") == []
    assert (
        pair.find_pinned_producers(
            f"env:\n  TPP_PINNED_REF: {OLD}\njobs:\n  smoke:\n    steps: not-a-list\n"
        )
        == []
    )


def test_invalid_head_sha_is_rejected_without_touching_files(tmp_path: Path) -> None:
    root = _consumer(tmp_path)
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}

    with pytest.raises(ValueError, match="expected 40-hex HEAD SHA"):
        pair.pair(root, _fetcher(PRODUCER_AT_HEAD), lambda repo: "null")

    with pytest.raises(ValueError, match="expected 40-hex commit SHA"):
        pair.advance_pin(
            root,
            pair.PinnedProducer("TPP_PINNED_REF", PRODUCER, OLD),
            "../escape",
            PRODUCER_AT_HEAD,
        )

    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before


def test_deferred_wave_at_producer_head_does_not_refetch_same_sha(tmp_path: Path) -> None:
    root = _consumer(tmp_path)
    fetched: list[tuple[str, str]] = []

    def fetch(repository: str, ref: str) -> str:
        fetched.append((repository, ref))
        assert repository == PRODUCER and ref == OLD
        return PRODUCER_AT_OLD

    status = pair.pair(root, fetch, lambda repo: OLD)

    assert status == pair.EXIT_DEFERRED
    assert fetched == [(PRODUCER, OLD)]
