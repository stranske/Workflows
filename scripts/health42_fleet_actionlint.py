#!/usr/bin/env python3
"""CLI for Health 42 allowlisted fleet actionlint (issue #5557 acceptance A2)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.workflow_lint.health42_actionlint import (  # noqa: E402
    actionlint_extra_args,
    actionlint_pin_version,
    resolve_actionlint_binary,
    run_health42_fleet_actionlint,
    verify_issue_5557_actionlint_a2,
)


def main() -> int:
    argv = sys.argv[1:]
    mode = "fleet"
    if argv and argv[0] in {"fleet", "a2"}:
        mode = argv[0]
        argv = argv[1:]
    if argv:
        print(f"unexpected arguments: {argv!r}", file=sys.stderr)
        return 2
    try:
        resolve_actionlint_binary()
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 2
    if not actionlint_extra_args():
        print(
            f"missing allowlist entries in {ROOT / '.github/actionlint-allowlist.txt'}",
            file=sys.stderr,
        )
        return 2
    pin = actionlint_pin_version()
    try:
        if mode == "a2":
            summary = verify_issue_5557_actionlint_a2()
        else:
            run_health42_fleet_actionlint()
            summary = {"bare_clean": None, "bare_diagnostic_count": None}
    except AssertionError as exc:
        print(exc, file=sys.stderr)
        return 1
    if mode == "a2":
        bare_count = summary["bare_diagnostic_count"]
        if summary["bare_clean"]:
            print(
                f"actionlint A2 clean without allowlist "
                f"(pin {pin}; shell glob and bare fleet diagnostics: 0)"
            )
        else:
            print(
                f"actionlint A2 satisfied via Health 42 allowlist "
                f"(pin {pin}; bare fleet has {bare_count} diagnostics)"
            )
        return 0
    print(f"actionlint fleet clean (pin {pin}, Health 42 allowlist)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
