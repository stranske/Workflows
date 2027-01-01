"""Classify whether sync-core still reports Counter_Risk#1309 ``Python CI / lint-ruff`` N816/N806 findings.

Sync-core shipment rounds quote the consumer Gate job diagnostic for mixedCase ``*_ERRORS``
tuple aliases across synced scripts (Workflows#5816). A later round clears that
shipment-caused finding only when no N816/N806 ``*_ERRORS`` lines remain in the job log.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")

_N816_N806_ERRORS_LINE_RE = re.compile(
    r": (N816|N806) Variable `[^`]*_ERRORS` in (global scope|function) should not be "
    r"(mixedCase|lowercase)"
)


def normalize_job_log(log_text: str) -> str:
    return _ANSI_ESCAPE_RE.sub("", log_text)


def reports_counter_risk_lint_ruff_n816_n806(log_text: str) -> bool:
    normalized = normalize_job_log(log_text)
    return any(_N816_N806_ERRORS_LINE_RE.search(line) for line in normalized.splitlines())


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
