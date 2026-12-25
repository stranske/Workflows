"""Guard failures in the sync workflows must print a cause, not a bare exit.

Maint 68's guard-slot/PR-number checks and Maint 52's change-detection exit
used to end with ``|| exit 1`` / a bare ``exit 1`` branch, leaving the log
with no expected value, observed value, or next action.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAINT_68 = ROOT / ".github" / "workflows" / "maint-68-sync-consumer-repos.yml"
MAINT_52 = ROOT / ".github" / "workflows" / "maint-52-sync-dev-versions.yml"

BARE_OR_EXIT = re.compile(r"\|\|\s*exit 1\b")
BARE_CASE_EXIT = re.compile(r"^\s*\*\)\s*exit 1\b")
BARE_ELSE_EXIT = re.compile(r"else\s*\n\s*exit 1\b")


def _helper_body(text: str, name: str) -> str:
    match = re.search(rf"{name}\(\) \{{\n(?P<body>.*?)\n\s*\}}", text, re.DOTALL)
    assert match, f"{name} helper is not defined"
    return match.group("body")


def test_guard_failures_print_a_cause():
    maint_68 = MAINT_68.read_text(encoding="utf-8")
    maint_52 = MAINT_52.read_text(encoding="utf-8")

    for name, text in (("maint-68", maint_68), ("maint-52", maint_52)):
        offenders = [
            f"{name}:{n}"
            for n, line in enumerate(text.splitlines(), 1)
            if BARE_OR_EXIT.search(line) or BARE_CASE_EXIT.match(line)
        ]
        assert offenders == [], offenders
        assert not BARE_ELSE_EXIT.search(text), f"{name}: bare else exit 1 branch"

    for text, helper in ((maint_68, "guard_fail"), (maint_52, "fail_with_cause")):
        body = _helper_body(text, helper)
        assert "::error::" in body
        for field in ("Expected:", "observed:", "next action:"):
            assert field in body, f"{helper} does not print {field}"

    # All six Maint 68 guard/PR-number sites route through the helper.
    assert len(re.findall(r"\|\| guard_fail ", maint_68)) == 4
    assert maint_68.count("guard_fail ") >= 6
    # The Maint 52 change-detection failure routes through its helper.
    assert "fail_with_cause " in maint_52
