"""Verifier collector bindings for Gate deliberate-break artifacts."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CONTEXT_JS = ROOT / ".github/scripts/agents_verifier_context.js"

_NODE = """
const {buildGateContextSourceObligations}=require(process.argv[1]);
const acceptance=JSON.parse(require('fs').readFileSync(0,'utf8'));
process.stdout.write(JSON.stringify(buildGateContextSourceObligations(acceptance)));
"""


def _collector_bindings(acceptance_sections: list[str]) -> list[dict]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node required")
    completed = subprocess.run(
        [node, "-e", _NODE, str(CONTEXT_JS)],
        input=json.dumps(acceptance_sections),
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=True,
    )
    return json.loads(completed.stdout)


def test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present() -> None:
    acceptance = [
        "## Acceptance Criteria\n"
        "- [ ] Deliberate-break → revert: `pytest tests/foo.py::test_bar` fails under break.\n"
        "<!-- deliberate-break: test=tests/foo.py::test_bar "
        "test-file=tests/foo.py break-file=src/x.py -->\n"
    ]
    bindings = _collector_bindings(acceptance)
    assert bindings == [
        {
            "artifact_family": "gate-deliberate-break",
            "artifact_name": "gate-deliberate-break",
            "artifact_filename": "gate-deliberate-break.json",
            "workflow_path": ".github/workflows/pr-00-gate.yml",
            "job_id": "test-quality",
            "required": True,
        }
    ]


def test_gate_deliberate_break_bindings_absent_without_deliberate_break_criterion() -> None:
    assert (
        _collector_bindings(
            ["## Acceptance Criteria\n- [ ] `pytest tests/foo.py::test_bar` passes.\n"]
        )
        == []
    )
