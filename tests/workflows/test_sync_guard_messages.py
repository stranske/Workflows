"""Guard failures in the sync workflows must print a cause, not a bare exit.

Maint 68's guard-slot/PR-number checks and Maint 52's change-detection exit
used to end with ``|| exit 1`` / a bare ``exit 1`` branch, leaving the log
with no expected value, observed value, or next action.
"""

from __future__ import annotations

import re
import shlex
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAINT_68 = ROOT / ".github" / "workflows" / "maint-68-sync-consumer-repos.yml"
MAINT_52 = ROOT / ".github" / "workflows" / "maint-52-sync-dev-versions.yml"

BARE_OR_EXIT = re.compile(r"\|\|\s*exit 1\b")
BARE_AND_EXIT = re.compile(r"&&\s*exit 1\b")
BARE_BRACE_EXIT = re.compile(r"\|\|\s*\{\s*exit 1\b")
BARE_CASE_EXIT = re.compile(r"^\s*[^\s#][^)]*\)\s*exit 1\b")
BARE_INLINE_BRANCH_EXIT = re.compile(r"(?:;\s*then|\belse)\s+exit 1\b")
STANDALONE_EXIT = re.compile(r"^\s*exit 1(?:\s*;;)?\s*(?:#.*)?$")
BRANCH_OPENERS = (
    re.compile(r"^\s*else\s*$"),
    re.compile(r"\{\s*$"),
    re.compile(r"(?:\|\||&&)\s*$"),
    re.compile(r"^\s*[^\s#][^)]*\)\s*$"),
)
THEN_OPENER = re.compile(r"(?:;\s*then|^\s*then)\s*$")


def _find_bare_exits(text: str, name: str) -> list[str]:
    """Return ``name:line`` entries for bare ``exit 1`` lines or branches."""
    lines = text.splitlines()
    offenders: list[str] = []
    for idx, line in enumerate(lines):
        lineno = idx + 1
        if (
            BARE_OR_EXIT.search(line)
            or BARE_AND_EXIT.search(line)
            or BARE_BRACE_EXIT.search(line)
            or BARE_CASE_EXIT.match(line)
            or BARE_INLINE_BRANCH_EXIT.search(line)
        ):
            offenders.append(f"{name}:{lineno}")
            continue
        if not STANDALONE_EXIT.match(line):
            continue

        prev_idx = idx - 1
        while prev_idx >= 0 and (
            not lines[prev_idx].strip() or lines[prev_idx].lstrip().startswith("#")
        ):
            prev_idx -= 1
        if prev_idx < 0:
            offenders.append(f"{name}:{lineno}")
            continue

        prev_line = lines[prev_idx]
        if any(pattern.search(prev_line) for pattern in BRANCH_OPENERS):
            offenders.append(f"{name}:{lineno}")
            continue

        if THEN_OPENER.search(prev_line):
            # Allow deferred error-flag exits (e.g. ``if [ "$failed" -eq 1 ]; then``)
            # only when the immediately preceding block already emitted ``::error::``.
            window = "\n".join(lines[max(0, prev_idx - 15) : prev_idx])
            if not (re.search(r"\bfailed\b", prev_line) and "::error::" in window):
                offenders.append(f"{name}:{lineno}")
    return offenders


def _helper_definition(text: str, name: str) -> tuple[str, str]:
    match = re.search(rf"(?P<full>{name}\(\) \{{\n(?P<body>.*?)\n\s*\}})", text, re.DOTALL)
    assert match, f"{name} helper is not defined"
    return match.group("full"), match.group("body")


def _call_site_args(text: str, helper: str) -> list[list[str]]:
    call_pattern = re.compile(rf"\b{re.escape(helper)}\s+(?P<rest>.+)$")
    calls: list[list[str]] = []
    for line in text.splitlines():
        if re.search(rf"\b{re.escape(helper)}\(\)", line):
            continue
        match = call_pattern.search(line)
        if not match:
            continue
        rest = re.sub(r"\s*;;\s*$", "", match.group("rest").strip())
        calls.append(shlex.split(rest))
    return calls


def test_guard_failures_print_a_cause() -> None:
    maint_68 = MAINT_68.read_text(encoding="utf-8")
    maint_52 = MAINT_52.read_text(encoding="utf-8")

    for name, text in (("maint-68", maint_68), ("maint-52", maint_52)):
        offenders = _find_bare_exits(text, name)
        assert offenders == [], offenders

    for text, helper in ((maint_68, "guard_fail"), (maint_52, "fail_with_cause")):
        full_def, body = _helper_definition(text, helper)
        assert "::error::" in body
        assert "exit 1" in body
        for field in ("Expected:", "observed:", "next action:"):
            assert field in body, f"{helper} does not print {field}"

        script = (
            f'{full_def}\n{helper} "expected-value" "observed-value" "wait for the other run"\n'
        )
        result = subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 1, f"{helper} did not exit 1"
        assert "::error::" in result.stdout
        assert "expected-value" in result.stdout
        assert "observed-value" in result.stdout
        assert "wait for the other run" in result.stdout

    # All six Maint 68 guard/PR-number sites route through the helper with three arguments
    # and instruct the operator to wait when another run may hold the guard slot.
    assert len(re.findall(r"\|\| guard_fail ", maint_68)) == 4
    maint_68_calls = _call_site_args(maint_68, "guard_fail")
    assert len(maint_68_calls) == 6
    for args in maint_68_calls:
        assert len(args) == 3 and all(arg.strip() for arg in args), args
        assert "wait" in args[2].lower(), args

    # The Maint 52 change-detection failure routes through its helper with three arguments.
    maint_52_calls = _call_site_args(maint_52, "fail_with_cause")
    assert len(maint_52_calls) == 1
    assert len(maint_52_calls[0]) == 3 and all(arg.strip() for arg in maint_52_calls[0])


def test_bare_exit_detector_catches_bare_exits_and_allows_messaged_exits() -> None:
    bare_samples = [
        '[ "$a" = "$b" ] || exit 1',
        '[ "$a" = "$b" ] && exit 1',
        '[ "$a" = "$b" ] || { exit 1; }',
        "  *) exit 1 ;;",
        "  unexpected) exit 1 ;;",
        "else\n  exit 1\nfi",
        "else\n  # no message here\n  exit 1\nfi",
        "cmd || {\n  exit 1\n}",
        "  unexpected)\n    exit 1\n    ;;",
        'if [ "$guard_action" != resume ]; then\n  exit 1\nfi',
        'if [ "$guard_action" != resume ]; then exit 1; fi',
        "if check; then ok; else exit 1; fi",
        '[ "$a" = "$b" ] ||\n  exit 1',
    ]
    for sample in bare_samples:
        assert _find_bare_exits(sample, "sample"), f"failed to catch bare exit in:\n{sample}"

    messaged_samples = [
        '*) echo "::error::bad input"; exit 1 ;;',
        'else\n  echo "::error::unexpected branch"\n  exit 1\nfi',
        'cmd || {\n  echo "::error::command failed"\n  exit 1\n}',
        'if ! check; then\n  echo "::error::check failed"\n  exit 1\nfi',
        '[ "$a" = "$b" ] || guard_fail "a" "b" "wait"',
    ]
    for sample in messaged_samples:
        assert _find_bare_exits(sample, "sample") == [], f"false positive on:\n{sample}"
