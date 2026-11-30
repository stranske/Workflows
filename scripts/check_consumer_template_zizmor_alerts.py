#!/usr/bin/env python3
"""Print open consumer-template zizmor code-scanning alert count (issue #5557 post-merge gate)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.runner_lib.zizmor_code_scanning_alerts import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
