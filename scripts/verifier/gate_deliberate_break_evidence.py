#!/usr/bin/env python3
"""Gate deliberate-break artifact binding shared by Gate, the verifier collector, and pr_verifier."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

SCHEMA = "gate-deliberate-break/v1"
ARTIFACT_NAME = "gate-deliberate-break"
ARTIFACT_FILENAME = "gate-deliberate-break.json"
ARTIFACT_FAMILY = "gate-deliberate-break"
GATE_WORKFLOW_PATH = ".github/workflows/pr-00-gate.yml"
GATE_JOB_ID = "test-quality"

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def acceptance_cites_deliberate_break_pytest(acceptance: str | list[str]) -> bool:
    from scripts.check_deliberate_break import parse_deliberate_break_spec  # noqa: E402

    sections = acceptance if isinstance(acceptance, list) else [acceptance]
    for section in sections:
        if not isinstance(section, str) or not section.strip():
            continue
        try:
            if parse_deliberate_break_spec(section) is not None:
                return True
        except ValueError:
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


def workflow_uploads_artifact(source: str, artifact_name: str) -> bool | None:
    """Recognize a named upload step, or return None if the workflow is unreadable."""
    import yaml

    unreadable_workflow_errors = (yaml.YAMLError, AttributeError, KeyError, TypeError)
    try:
        workflow = yaml.safe_load(source)
        for job in workflow["jobs"].values():
            for step in job.get("steps", []):
                uses = step.get("uses", "")
                if (
                    uses.lower().startswith("actions/upload-artifact@")
                    and step.get("with", {}).get("name") == artifact_name
                ):
                    return True
    except unreadable_workflow_errors:
        return None
    return False


def main() -> None:
    raw = sys.stdin.read()
    if len(sys.argv) == 3 and sys.argv[1] == "--workflow-uploads-artifact":
        print(json.dumps(workflow_uploads_artifact(raw, sys.argv[2])))
        return
    try:
        parsed = json.loads(raw)
    except ValueError:
        parsed = raw
    if isinstance(parsed, list):
        cited = acceptance_cites_deliberate_break_pytest(parsed)
    else:
        cited = acceptance_cites_deliberate_break_pytest(str(parsed))
    print(json.dumps(collector_gate_artifact_bindings(required=cited)))


if __name__ == "__main__":
    main()
