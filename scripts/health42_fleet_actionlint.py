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
)


def main() -> int:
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
        run_health42_fleet_actionlint()
    except AssertionError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"actionlint fleet clean (pin {pin}, Health 42 allowlist)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
