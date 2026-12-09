"""Classify whether sync-core still reports the Deliverable-Render#196 lint-ruff finding.

Sync-core shipment rounds quote the consumer ``Python CI / lint-ruff`` diagnostic for
mixedCase except-tuple aliases in ``scripts/check_deliberate_break.py`` (Workflows#5811).
A later round clears that shipment-caused finding only when the N816 fingerprint is
absent from the job log.

GitHub Actions job logs prefix each line with a timestamp and often wrap command echo
lines in ANSI color codes. Normalize before matching so sanitized excerpts and raw
downloaded job logs classify the same way::

    python scripts/sync_core_consumer_ruff_finding.py path/to/lint-ruff.log
    python scripts/sync_core_consumer_ruff_finding.py - < path/to/lint-ruff.log
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# Verbatim Ruff N816 text sync-core quoted for stranske/Deliverable-Render#196 (issue #5811).
DR196_CHECK_DELIBERATE_BREAK_N816 = (
    "N816 Variable `_subpsubpImpoOSEr_ERRORS` in global scope should not be mixedCase"
)

# CSI / OSC-style escapes commonly present in downloaded Actions job logs.
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


def normalize_job_log(log_text: str) -> str:
    """Strip ANSI escapes so fingerprint matching survives colored raw job logs."""
    return _ANSI_ESCAPE_RE.sub("", log_text)


def reports_dr196_check_deliberate_break_n816(log_text: str) -> bool:
    """Return True when a consumer lint-ruff log still carries the #5811 fingerprint."""
    normalized = normalize_job_log(log_text)
    if DR196_CHECK_DELIBERATE_BREAK_N816 not in normalized:
        return False
    return "check_deliberate_break.py" in normalized


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Exit 0 when the Deliverable-Render#196 lint-ruff N816 finding is cleared; "
            "exit 1 when sync-core would still report it."
        )
    )
    parser.add_argument(
        "log_path",
        type=Path,
        help="Path to a lint-ruff job log or excerpt, or '-' for stdin",
    )
    args = parser.parse_args(argv)
    if str(args.log_path) == "-":
        log_text = sys.stdin.read()
    else:
        log_text = args.log_path.read_text(encoding="utf-8")
    if reports_dr196_check_deliberate_break_n816(log_text):
        print(f"still-reported: {DR196_CHECK_DELIBERATE_BREAK_N816}", file=sys.stderr)
        return 1
    print("cleared: check_deliberate_break N816 fingerprint absent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
