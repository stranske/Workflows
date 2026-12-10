"""Classify whether sync-core still reports Counter_Risk#1309 ``Python CI / lint-ruff`` N816/N806 findings.

Sync-core shipment rounds quote the consumer Gate job diagnostic for mixedCase ``*_ERRORS``
tuple aliases across synced scripts (Workflows#5816). A later round clears that
shipment-caused finding only when no N816/N806 ``*_ERRORS`` lines remain in the job log.

GitHub Actions job logs prefix each line with a timestamp and often wrap command echo
lines in ANSI color codes. Normalize before matching so sanitized excerpts and raw
downloaded job logs classify the same way::

    python -m scripts.sync_core_counter_risk_ruff_finding path/to/lint-ruff.log
    python -m scripts.sync_core_counter_risk_ruff_finding -
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from scripts.sync_core_consumer_ruff_finding import normalize_job_log

# Pinned N816 line from Gate run 48235574400 / job 148071850084 (Counter_Risk#1309).
CR1309_CHECK_DELIBERATE_BREAK_N816 = (
    "N816 Variable `_subpsubpImpoOSEr_ERRORS` in global scope should not be mixedCase"
)

_N816_N806_ERRORS_LINE_RE = re.compile(
    r": N816 Variable `[^`]*_ERRORS` in global scope should not be mixedCase"
    r"|: N806 Variable `[^`]*_ERRORS` in function should be lowercase"
)


def reports_counter_risk_lint_ruff_n816_n806(log_text: str) -> bool:
    """Return True when a Counter_Risk lint-ruff log still carries #5816 N816/N806 findings."""
    normalized = normalize_job_log(log_text)
    return any(_N816_N806_ERRORS_LINE_RE.search(line) for line in normalized.splitlines())


def reports_cr1309_check_deliberate_break_n816(log_text: str) -> bool:
    """Return True when the pinned deliberate-break N816 fingerprint is still present."""
    normalized = normalize_job_log(log_text)
    if CR1309_CHECK_DELIBERATE_BREAK_N816 not in normalized:
        return False
    return "check_deliberate_break.py" in normalized


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Exit 0 when Counter_Risk#1309 lint-ruff N816/N806 *_ERRORS findings are cleared; "
            "exit 1 when sync-core would still report them."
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
    if reports_counter_risk_lint_ruff_n816_n806(log_text):
        print(
            "still-reported: Counter_Risk#1309 Python CI / lint-ruff N816/N806 *_ERRORS",
            file=sys.stderr,
        )
        return 1
    print("cleared: Counter_Risk lint-ruff N816/N806 *_ERRORS findings absent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
