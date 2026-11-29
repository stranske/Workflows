#!/usr/bin/env python3
"""Print consumer-template zizmor/excessive-permissions error count (issue #5557 shell gate)."""

from __future__ import annotations

from scripts.runner_lib.zizmor_consumer_scan import main

if __name__ == "__main__":
    raise SystemExit(main())
