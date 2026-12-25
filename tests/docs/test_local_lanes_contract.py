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


def _boundary_table_rows() -> list[tuple[str, str, str]]:
    text = LOCAL_LANES.read_text(encoding="utf-8")
    assert BOUNDARY_HEADING in text, "LOCAL_LANES.md must carry the Orchestrator boundary table"
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if BOUNDARY_HEADING in line)
    rows: list[tuple[str, str, str]] = []
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if stripped.startswith("#"):
            break
        if not stripped.startswith("|"):
            if rows:
                break
            continue
        parts = [part.strip() for part in stripped.strip("|").split("|")]
        if not parts:
            continue
        first = parts[0]
        if first.lower() == "file" or set(first) <= {"-", ":", " "}:
            continue
        assert len(parts) == 3, f"boundary table row must have 3 columns: {line!r}"
        assert all(parts), f"boundary table row has an empty column: {line!r}"
        rows.append((parts[0], parts[1], parts[2]))
    return rows


def _hosted_seat_entry() -> str:
    lines = LOCAL_LANES.read_text(encoding="utf-8").splitlines()
    start = next(
        (i for i, line in enumerate(lines) if line.lstrip().startswith("- **Hosted seat**")),
        None,
    )
    assert start is not None, "LOCAL_LANES.md must include a '- **Hosted seat**' entry"
    block = [lines[start]]
    for line in lines[start + 1 :]:
        stripped = line.lstrip()
        if stripped.startswith("- **") or stripped.startswith("#") or not stripped:
            break
        block.append(line)
    return "\n".join(block)


def _local_table_paths(rows: list[tuple[str, str, str]]) -> list[str]:
    paths: list[str] = []
    for cell, _, _ in rows:
        # The exported route weights live on an Orchestrator branch, not here.
        if "not a file in this repo" in cell or "://" in cell or "exports/route-weights" in cell:
            continue
        spans = re.findall(r"`([^`]+)`", cell)
        assert spans, f"boundary table File cell names no path: {cell!r}"
        paths.append(spans[0])
    return paths


def test_boundary_table_paths_exist() -> None:
    rows = _boundary_table_rows()
    local_paths = _local_table_paths(rows)
    # Check filesystem existence first so changing any listed path to a missing
    # file fails directly on the existence assertion rather than only on the
    # required-set check below.
    missing = [path for path in local_paths if not (REPO_ROOT / path).exists()]
    assert missing == [], f"boundary table names local path(s) that do not exist: {missing}"
    missing_required = REQUIRED_LOCAL_PATHS - set(local_paths)
    assert (
        missing_required == set()
    ), f"boundary table must name each local boundary file; missing: {sorted(missing_required)}"
    route_weights_rows = [cell for cell, _, _ in rows if "route-weights.json" in cell]
    assert (
        len(route_weights_rows) >= 1
    ), "boundary table must include the exported route-weights.json row"


def test_hosted_seat_is_documented() -> None:
    entry = _hosted_seat_entry()
    assert entry.count("lane-seat.yml") >= 1, "Hosted seat entry must name lane-seat.yml"
    assert (
        entry.count("stranske/lanes") >= 1
    ), "Hosted seat entry must name where hosted seat state is kept"
    assert entry.count("45 minutes") >= 1, "Hosted seat entry must state the 45-minute cadence"
    assert (
        entry.count("cannot start local agents") >= 1
    ), "Hosted seat entry must state that the hosted seat cannot start local agents"
    assert entry.count("`config`") >= 1, "Hosted seat entry must name checked-out path `config`"
    assert (
        entry.count("`.github/agents`") >= 1
    ), "Hosted seat entry must name checked-out path `.github/agents`"
    assert (
        entry.count("`.github/scripts`") >= 1
    ), "Hosted seat entry must name checked-out path `.github/scripts`"
