"""Classify whether sync-core still reports trip-planner#2098 backplane Python pin findings.

Sync-core shipment rounds quote the consumer ``Python CI / python 3.15`` job when
``tests/test_backplane_conformance_python.py`` catches a 3.14 emit-reference-run pin
against trip-planner's ``requires-python >=3.15,<3.16`` (Workflows#5848 / #5859).

CLI::

    python scripts/sync_core_trip_planner_backplane_finding.py path/to/python-315.log
    python scripts/sync_core_trip_planner_backplane_finding.py - < path/to/python-315.log
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from scripts.sync_core_consumer_ruff_finding import normalize_job_log

# Pinned from trip-planner Gate run 48326697255 / job 148385222734 (public CI log).
TP2098_EMIT_REFERENCE_RUN_VIOLATION = (
    "emit-reference-run Python (3, 14) violates requires-python '>=3.15,<3.16'"
)
TP2098_BACKPLANE_TEST_NODE = (
    "tests/test_backplane_conformance_python.py::test_emit_reference_run_python_satisfies_requires_python"
)


def reports_trip_planner_python_315_backplane_finding(log_text: str) -> bool:
    """Return True when a python 3.15 job log still carries the #5848 backplane failure."""
    normalized = normalize_job_log(log_text)
    if TP2098_EMIT_REFERENCE_RUN_VIOLATION in normalized:
        return True
    if TP2098_BACKPLANE_TEST_NODE in normalized and "AssertionError" in normalized:
        return True
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Exit 0 when trip-planner#2098 python 3.15 backplane findings are cleared; "
            "exit 1 when sync-core would still report them."
        )
    )
    parser.add_argument(
        "log_path",
        type=Path,
        help="Path to a python 3.15 job log or excerpt, or '-' for stdin",
    )
    args = parser.parse_args(argv)
    if str(args.log_path) == "-":
        log_text = sys.stdin.read()
    else:
        log_text = args.log_path.read_text(encoding="utf-8")
    if reports_trip_planner_python_315_backplane_finding(log_text):
        print(
            "still-reported: trip-planner#2098 Python CI / python 3.15 backplane pin finding",
            file=sys.stderr,
        )
        return 1
    print("cleared: trip-planner backplane python 3.15 finding absent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())