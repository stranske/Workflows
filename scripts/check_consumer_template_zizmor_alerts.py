#!/usr/bin/env python3
"""Print open consumer-template zizmor code-scanning alert count (issue #5557 post-merge gate)."""

from __future__ import annotations

from scripts.runner_lib.zizmor_code_scanning_alerts import main

if __name__ == "__main__":
    raise SystemExit(main())
