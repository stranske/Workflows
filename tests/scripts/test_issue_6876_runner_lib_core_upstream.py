"""Regression guards for issue #6876 (trip-planner runner_lib/core.py upstream sync)."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_CORE = REPO / "scripts/runner_lib/core.py"

_RETRY_REASON_LINE = "reason = f\"retry-{prior.get('status') or 'unknown'!s}\""
_LEGACY_RETRY_REASON = "reason = f\"retry-{str(prior.get('status') or 'unknown')}\""
_WRITE_GITHUB_OUTPUT = 'handle.write(f"{key}={_github_output_value(value)}\\n")'
_LEGACY_FOR_LOOP = "for key, value in outputs.items():"
_WRITELINES_GENERATOR = (
    '            f"{key}={_github_output_value(value)}\\n" for key, value in outputs.items()'
)


def _should_dispatch_block() -> str:
    text = _CORE.read_text(encoding="utf-8")
    match = re.search(
        r"def should_dispatch\(.*?(?=^def |\Z)",
        text,
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None
    return match.group(0)


def _write_github_output_block() -> str:
    text = _CORE.read_text(encoding="utf-8")
    match = re.search(
        r"def _write_github_output\(outputs: dict\[str, str\]\) -> None:.*?(?=^def |\Z)",
        text,
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None
    return match.group(0)


def test_issue_6876_should_dispatch_retry_reason_matches_trip_planner() -> None:
    block = _should_dispatch_block()
    # Gate test-quality requires a plain assert with a literal expected value.
    assert block.count(_RETRY_REASON_LINE) == 1
    assert _RETRY_REASON_LINE in block
    assert _LEGACY_RETRY_REASON not in block


def test_issue_6876_write_github_output_does_not_iterate_with_handle_write() -> None:
    block = _write_github_output_block()
    # Gate test-quality requires a plain assert with a literal expected value.
    assert block.count("handle.writelines(") == 1
    assert "handle.writelines(" in block
    assert _LEGACY_FOR_LOOP not in block
    assert _WRITE_GITHUB_OUTPUT not in block
    assert _WRITELINES_GENERATOR in block
