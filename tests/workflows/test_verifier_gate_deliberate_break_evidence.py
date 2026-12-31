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

_NODE_BINDING = """
const {gateDeliberateBreakArtifactBindingFailure}=require(process.argv[1]);
const payload=JSON.parse(require('fs').readFileSync(0,'utf8'));
process.stdout.write(JSON.stringify(
  gateDeliberateBreakArtifactBindingFailure(payload) || null
));
"""

_ACCEPTANCE_WITH_DELIBERATE_BREAK_CRITERION = [
    "## Acceptance Criteria\n"
    "- [ ] Deliberate-break → revert: `pytest tests/foo.py::test_bar` fails under break.\n"
    "<!-- deliberate-break: test=tests/foo.py::test_bar "
    "test-file=tests/foo.py break-file=src/x.py -->\n"
]

_EXPECTED_GATE_DELIBERATE_BREAK_BINDINGS = [
    {
        "artifact_family": "gate-deliberate-break",
        "artifact_name": "gate-deliberate-break",
        "artifact_filename": "gate-deliberate-break.json",
        "workflow_path": ".github/workflows/pr-00-gate.yml",
        "job_id": "test-quality",
        "required": True,
    }
]


def _collector_bindings(
    acceptance_sections: list[str],
    *,
    context_js: Path = CONTEXT_JS,
) -> list[dict]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node required")
    completed = subprocess.run(
        [node, "-e", _NODE, str(context_js)],
        input=json.dumps(acceptance_sections),
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=True,
    )
    return json.loads(completed.stdout)


def test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present() -> None:
    bindings = _collector_bindings(_ACCEPTANCE_WITH_DELIBERATE_BREAK_CRITERION)
    assert bindings == _EXPECTED_GATE_DELIBERATE_BREAK_BINDINGS


def test_deliberate_break_skipping_gate_deliberate_break_bindings_fails_named_test(
    tmp_path: Path,
) -> None:
    """Acceptance for #6868: skipping Gate deliberate-break registration must fail binding checks."""
    stub_js = tmp_path / "stub_agents_verifier_context.js"
    stub_js.write_text(
        "function resolveGateDeliberateBreakBindings() { return []; }\n"
        "function buildGateContextSourceObligations(acceptanceCriteriaTexts) {\n"
        "  return resolveGateDeliberateBreakBindings(acceptanceCriteriaTexts);\n"
        "}\n"
        "module.exports = { buildGateContextSourceObligations };\n",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError):
        assert (
            _collector_bindings(_ACCEPTANCE_WITH_DELIBERATE_BREAK_CRITERION, context_js=stub_js)
            == _EXPECTED_GATE_DELIBERATE_BREAK_BINDINGS
        )

    assert (
        _collector_bindings(_ACCEPTANCE_WITH_DELIBERATE_BREAK_CRITERION)
        == _EXPECTED_GATE_DELIBERATE_BREAK_BINDINGS
    )


def _binding_failure_case(case: dict) -> str | None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node required")
    completed = subprocess.run(
        [node, "-e", _NODE_BINDING, str(CONTEXT_JS)],
        input=json.dumps(case),
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=True,
    )
    return json.loads(completed.stdout)


def test_gate_deliberate_break_artifact_rejects_mismatched_pr_and_head() -> None:
    head = "a" * 40
    binding = {
        "workflow_path": ".github/workflows/pr-00-gate.yml",
        "artifact_filename": "gate-deliberate-break.json",
    }
    payload = {
        "schema": "gate-deliberate-break/v1",
        "pull_number": 999,
        "head_sha": head,
        "overall_verdict": "PASS",
    }
    assert (
        _binding_failure_case(
            {
                "binding": binding,
                "runHeadSha": head,
                "runWorkflowPath": ".github/workflows/pr-00-gate.yml",
                "pullNumber": 1,
                "pullHeadSha": head,
                "payload": payload,
            }
        )
        == "payload_pull_number"
    )
    payload["pull_number"] = 1
    payload["head_sha"] = "b" * 40
    assert (
        _binding_failure_case(
            {
                "binding": binding,
                "runHeadSha": head,
                "runWorkflowPath": ".github/workflows/pr-00-gate.yml",
                "pullNumber": 1,
                "pullHeadSha": head,
                "payload": payload,
            }
        )
        == "payload_head_sha"
    )


def test_gate_deliberate_break_artifact_accepts_exact_head_bindings() -> None:
    head = "c" * 40
    assert (
        _binding_failure_case(
            {
                "binding": {"workflow_path": ".github/workflows/pr-00-gate.yml"},
                "runHeadSha": head,
                "runWorkflowPath": ".github/workflows/pr-00-gate.yml",
                "pullNumber": 42,
                "pullHeadSha": head,
                "payload": {
                    "schema": "gate-deliberate-break/v1",
                    "pull_number": 42,
                    "head_sha": head,
                    "overall_verdict": "PASS",
                },
            }
        )
        is None
    )


def test_gate_deliberate_break_payload_requires_overall_verdict() -> None:
    head = "d" * 40
    assert (
        _binding_failure_case(
            {
                "binding": {"workflow_path": ".github/workflows/pr-00-gate.yml"},
                "runHeadSha": head,
                "runWorkflowPath": ".github/workflows/pr-00-gate.yml",
                "pullNumber": 42,
                "pullHeadSha": head,
                "payload": {
                    "schema": "gate-deliberate-break/v1",
                    "pull_number": 42,
                    "head_sha": head,
                },
            }
        )
        == "payload_overall_verdict"
    )


def test_gate_deliberate_break_bindings_skip_documentation_placeholder() -> None:
    assert (
        _collector_bindings(["<!-- deliberate-break: test=... test-file=... break-file=... -->"])
        == []
    )


def test_gate_deliberate_break_bindings_skip_checklist_prose() -> None:
    assert _collector_bindings(["Deliberate-break: revert the feature branch"]) == []


def test_gate_deliberate_break_bindings_require_invalid_marker() -> None:
    bindings = _collector_bindings(
        ["deliberate-break: test=tests/foo.py::test_bar test-file=tests/foo.py"]
    )
    assert bindings and bindings[0]["required"] is True


def test_gate_deliberate_break_bindings_absent_without_deliberate_break_criterion() -> None:
    assert (
        _collector_bindings(
            ["## Acceptance Criteria\n- [ ] `pytest tests/foo.py::test_bar` passes.\n"]
        )
        == []
    )
