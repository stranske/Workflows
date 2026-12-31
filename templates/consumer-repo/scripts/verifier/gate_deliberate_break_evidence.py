#!/usr/bin/env python3
"""Gate deliberate-break artifact binding shared by Gate, the verifier collector, and pr_verifier."""

from __future__ import annotations

import json
import re
import sys
from typing import Any

SCHEMA = "gate-deliberate-break/v1"
ARTIFACT_NAME = "gate-deliberate-break"
ARTIFACT_FILENAME = "gate-deliberate-break.json"
ARTIFACT_FAMILY = "gate-deliberate-break"
GATE_WORKFLOW_PATH = ".github/workflows/pr-00-gate.yml"
GATE_JOB_ID = "test-quality"

_MARKER_RE = re.compile(
    r"(?:<!--\s*)?deliberate-break:\s*(?P<body>.*?)(?:\s*-->)?$",
    re.IGNORECASE | re.MULTILINE,
)
_PYTEST_COMMAND_RE = re.compile(
    r"\b(?:python\s+-m\s+)?pytest\b[^\n`]*",
    re.IGNORECASE,
)


def acceptance_cites_deliberate_break_pytest(acceptance: str | list[str]) -> bool:
    sections = acceptance if isinstance(acceptance, list) else [acceptance]
    for section in sections:
        if not isinstance(section, str) or not section.strip():
            continue
        if _MARKER_RE.search(section):
            return True
        lowered = section.lower()
        if (
            "deliberate-break" in lowered or "deliberate break" in lowered
        ) and _PYTEST_COMMAND_RE.search(section):
            return True
    return False


def build_gate_artifact_document(
    result: dict[str, Any],
    *,
    pull_number: int | None,
    head_sha: str | None,
) -> dict[str, Any]:
    verdict = result.get("verdict")
    verdicts: list[dict[str, Any]] = []
    if result.get("test_id") or result.get("verdict"):
        entry: dict[str, Any] = {"verdict": verdict}
        for key in ("test_id", "test_file", "break_file", "reason", "command"):
            if key in result and result[key] is not None:
                entry[key] = result[key]
        verdicts.append(entry)
    return {
        "schema": SCHEMA,
        "pull_number": pull_number,
        "head_sha": head_sha,
        "verdicts": verdicts,
        "overall_verdict": verdict,
    }


def collector_gate_artifact_bindings(*, required: bool) -> list[dict[str, Any]]:
    if not required:
        return []
    return [
        {
            "artifact_family": ARTIFACT_FAMILY,
            "artifact_name": ARTIFACT_NAME,
            "artifact_filename": ARTIFACT_FILENAME,
            "workflow_path": GATE_WORKFLOW_PATH,
            "job_id": GATE_JOB_ID,
            "required": True,
        }
    ]


def main() -> None:
    raw = sys.stdin.read()
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        parsed = raw
    if isinstance(parsed, list):
        cited = acceptance_cites_deliberate_break_pytest(parsed)
    else:
        cited = acceptance_cites_deliberate_break_pytest(str(parsed))
    print(json.dumps(collector_gate_artifact_bindings(required=cited)))


if __name__ == "__main__":
    main()
