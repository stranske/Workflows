"""Verifier collector bindings for Gate deliberate-break artifacts."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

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


_NAMED_TEST = (
    "tests/workflows/test_verifier_gate_deliberate_break_evidence.py::"
    "test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present"
)
_TEMPLATE_SCRIPTS = ROOT / "templates/consumer-repo/.github/scripts"
_REGISTRATION = "    return runClassifier(classifierArgv, acceptance);\n"


def _run_named_test(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", _NAMED_TEST],
        capture_output=True,
        text=True,
        cwd=repo,
        env={**os.environ, "PYTEST_ADDOPTS": ""},
        check=False,
    )


def test_deliberate_break_skipping_gate_deliberate_break_bindings_fails_named_test(
    tmp_path: Path,
) -> None:
    """Disabling only the registration in the real consumer collector fails the named test."""
    if shutil.which("node") is None:
        pytest.skip("node required")
    # The module keeps its relative imports and the classifier it runs.
    shutil.copytree(_TEMPLATE_SCRIPTS, tmp_path / ".github/scripts")
    for relative in (
        "scripts/check_deliberate_break.py",
        "scripts/verifier/gate_deliberate_break_evidence.py",
        "tests/workflows/test_verifier_gate_deliberate_break_evidence.py",
    ):
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, target)
    module = tmp_path / ".github/scripts/agents_verifier_context.js"
    original = module.read_text(encoding="utf-8")
    assert original.count(_REGISTRATION) == 1

    module.write_text(original.replace(_REGISTRATION, "    return [];\n"), encoding="utf-8")
    broken = _run_named_test(tmp_path)
    assert broken.returncode == 1, broken.stdout + broken.stderr
    assert "assert bindings == [" in broken.stdout
    assert "AssertionError: assert [] == [" in broken.stdout
    assert "1 failed" in broken.stdout

    module.write_text(original, encoding="utf-8")
    restored = _run_named_test(tmp_path)
    assert restored.returncode == 0, restored.stdout + restored.stderr
    assert "1 passed" in restored.stdout


@pytest.mark.parametrize(
    "workflow",
    [
        ".github/workflows/pr-00-gate.yml",
        "templates/consumer-repo/.github/workflows/pr-00-gate.yml",
    ],
)
def test_gate_uploads_deliberate_break_report_only_for_an_emitted_verdict(workflow: str) -> None:
    """A step that failed before the checker ran leaves no verdict and no file to upload."""
    job = yaml.safe_load((ROOT / workflow).read_text(encoding="utf-8"))["jobs"]["test-quality"]
    (upload,) = [
        step
        for step in job["steps"]
        if (step.get("with") or {}).get("name") == "gate-deliberate-break"
    ]
    condition = upload["if"].strip().removeprefix("${{").removesuffix("}}")
    clauses = {" ".join(clause.split()) for clause in condition.split("&&")}
    assert clauses == {
        "always()",
        "steps.deliberate_break.outputs.verdict != ''",
        "steps.deliberate_break.outputs.verdict != 'SKIPPED'",
    }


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
