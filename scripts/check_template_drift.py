#!/usr/bin/env python3
"""Legacy CLI path for template drift checks (delegates to consumer_sync)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.consumer_sync.check_template_drift import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
