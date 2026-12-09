"""Named acceptance test for Workflows#5830 (trip-planner#2131 lock repair).

Kept in a dedicated module so Gate's deliberate-break job can copy this file onto the
base archive without importing ``pair_cross_repo_producer`` at collection time when the
script is not yet on ``main``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

PRODUCER = "stranske/Travel-Plan-Permission"
OLD = "50992156e4a1f97c1115b6c7af84a219a3b9aae7"
HEAD = "d74324624ca411369b277e48e0df30b952e0a206"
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


PRODUCER_AT_HEAD = _pyproject("0.17.6", "26.12.0")


def _issue_5830_prepared_root(tmp_path: Path):
    from scripts import pair_cross_repo_producer as pair  # noqa: PLC0415

    root = tmp_path
    (root / ".github/workflows").mkdir(parents=True)
    pinned = _pyproject("0.17.6", "26.12.0", otel="opentelemetry-api>=1.46,<1.47")
    (root / ".github/workflows/cross-repo-smoke.yml").write_text(WORKFLOW.replace(OLD, PINNED_NEW))
    (root / "pyproject.toml").write_text(PRODUCER_AT_HEAD)
    (root / "requirements.lock").write_text("opentelemetry-api==1.45.3\n")

    def fetch(repository: str, ref: str) -> str:
        assert repository == PRODUCER
        return {PINNED_NEW: pinned}[ref]

    return root, fetch, pair


def test_issue_5830_repairs_lock_when_dev_pins_already_co_resolve(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Trip-planner#2131 advanced TPP_PINNED_REF by hand while the lock stayed at 1.45.3."""
    root, fetch, pair = _issue_5830_prepared_root(tmp_path)

    assert pair.pair(root, fetch, lambda repo: HEAD) == 0
    assert "dev co-resolves; repairing requirements.lock" in capsys.readouterr().out
    assert "opentelemetry-api==1.46" in (root / "requirements.lock").read_text()
