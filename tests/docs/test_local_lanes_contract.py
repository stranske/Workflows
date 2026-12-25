"""Contract tests for the Orchestrator boundary documented in LOCAL_LANES.md (issue #6055).

The boundary table is the warning label for the hosted seat: it names every local
file the other repo depends on. These tests read that table so that renaming a
file without updating the doc (or the doc naming a file that is gone) fails here.
"""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LOCAL_LANES = REPO_ROOT / "docs" / "ops" / "LOCAL_LANES.md"
BOUNDARY_HEADING = (
    "What Orchestrator reads from this repo, and what this repo reads from Orchestrator"
)
REQUIRED_LOCAL_PATHS = {
    ".github/agents/model-table.json",
    ".github/scripts/issue_format.py",
    "config/consumer_sync_canaries.json",
}


def _boundary_file_cells() -> list[str]:
    text = LOCAL_LANES.read_text(encoding="utf-8")
    assert BOUNDARY_HEADING in text, "LOCAL_LANES.md must carry the Orchestrator boundary table"
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if BOUNDARY_HEADING in line)
    cells: list[str] = []
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if not stripped.startswith("|"):
            if cells:
                break
            continue
        parts = [part.strip() for part in stripped.strip("|").split("|")]
        if not parts:
            continue
        first = parts[0]
        if first.lower() == "file" or set(first) <= {"-", ":", " "}:
            continue
        cells.append(first)
    return cells


def _local_table_paths() -> list[str]:
    paths: list[str] = []
    for cell in _boundary_file_cells():
        # The exported route weights live on an Orchestrator branch, not here.
        if "not a file in this repo" in cell or "://" in cell or "exports/route-weights" in cell:
            continue
        spans = re.findall(r"`([^`]+)`", cell)
        assert spans, f"boundary table File cell names no path: {cell!r}"
        paths.append(spans[0])
    return paths


def test_boundary_table_paths_exist() -> None:
    local_paths = _local_table_paths()
    missing_required = REQUIRED_LOCAL_PATHS - set(local_paths)
    assert (
        missing_required == set()
    ), f"boundary table must name each local boundary file; missing: {sorted(missing_required)}"
    missing = [path for path in local_paths if not (REPO_ROOT / path).exists()]
    assert missing == [], f"boundary table names local path(s) that do not exist: {missing}"


def test_hosted_seat_is_documented() -> None:
    text = LOCAL_LANES.read_text(encoding="utf-8")
    assert text.count("lane-seat.yml") >= 1, "LOCAL_LANES.md must name the hosted seat workflow"
    assert (
        text.count("stranske/lanes") >= 1
    ), "LOCAL_LANES.md must name where hosted seat state is kept"
