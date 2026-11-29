#!/usr/bin/env python3
"""Legacy CLI path for template drift checks (delegates to consumer_sync)."""

from __future__ import annotations

try:
    from scripts.consumer_sync.check_template_drift import main
except ModuleNotFoundError:  # Direct script execution puts scripts/ on sys.path.
    from consumer_sync.check_template_drift import main  # type: ignore[no-redef]

if __name__ == "__main__":
    raise SystemExit(main())
