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
TEMPLATE_CONTEXT_PATH = Path("templates/consumer-repo/.github/scripts/agents_verifier_context.js")

_NODE_COLLECT = """
const {fetchVerifierEvidence} = require(process.argv[1]);
const {acceptance, artifactName} = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const head = 'a'.repeat(40);
const emptyComments = async () => ({ data: [] });
const workflowQueries = [];
const warnings = [];
const gateWorkflow = [
  'jobs:',
  '  test-quality:',
  '    steps:',
  '      - uses: actions/upload-artifact@v7',
  '        with:',
  `          name: ${artifactName}`,
  '',
].join('\\n');
const github = { rest: {
  actions: { listWorkflowRuns: async ({ workflow_id, head_sha }) => {
    workflowQueries.push({ workflow_id, head_sha });
    return { data: { total_count: 0, workflow_runs: [] } };
  } },
  issues: { listComments: emptyComments },
  pulls: { listReviewComments: emptyComments, listReviews: emptyComments },
  repos: { getContent: async () => ({ data: {
    encoding: 'base64',
    content: Buffer.from(gateWorkflow).toString('base64'),
  } }) },
} };
fetchVerifierEvidence({
  github, core: { warning: msg => warnings.push(msg), info: () => {} },
  owner: 'octo', repo: 'product', pullNumber: 1,
  evidenceTexts: acceptance, pullRequestBody: acceptance.join('\\n'),
  associatedCommitShas: [head], pullRequest: { base: { sha: 'b'.repeat(40) }, head: { sha: head } },
  workflows: ['ci.yml'],
  requiredEvidenceChannels: new Set(['comments']),
}).then(evidence => process.stdout.write(JSON.stringify({ evidence, workflowQueries, warnings }))).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
"""

_NODE_CLASSIFY = """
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


def _run_collector_script(script: str, payload: object, context_js: Path = CONTEXT_JS):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node required")
    completed = subprocess.run(
        [node, "-e", script, str(context_js)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=True,
    )
    return json.loads(completed.stdout)


def _collector_bindings(acceptance_sections: list[str]) -> list[dict]:
    return _run_collector_script(_NODE_CLASSIFY, acceptance_sections)


def _collect_gate_evidence(artifact_name: str) -> dict:
    acceptance = [
        "## Acceptance Criteria\n"
        "- [ ] Named test: run `python -m pytest -q tests/test_feature.py::test_feature`.\n"
        "- [ ] Deliberate-break → revert: temporarily revert `src/feature.py` and confirm "
        "the named test fails, then restore the implementation.\n"
    ]
    return _run_collector_script(
        _NODE_COLLECT,
        {"acceptance": acceptance, "artifactName": artifact_name},
        ROOT / TEMPLATE_CONTEXT_PATH,
    )


def test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present() -> None:
    result = _collect_gate_evidence("gate-deliberate-break")
    assert result["warnings"] == []
    evidence = result["evidence"]
    diagnostics = evidence["diagnostics"]
    failures = diagnostics["failures"]
    assert all(failure["kind"] != "gate_context_classification" for failure in failures), failures
    bindings = diagnostics.get("gate_context_sources", [])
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
    assert result["workflowQueries"] == [
        {"workflow_id": "ci.yml", "head_sha": "a" * 40},
        {"workflow_id": "pr-00-gate.yml", "head_sha": "a" * 40},
    ]
    assert any(
        failure["kind"] == "gate_deliberate_break"
        and failure["artifact_family"] == "gate-deliberate-break"
        and failure["required_material"] is True
        for failure in failures
    )
    assert evidence["artifacts"]["status"] == "unavailable"
    assert evidence["artifacts"]["complete"] is False


def test_gate_deliberate_break_artifact_is_optional_when_gate_uploads_unrelated_artifact() -> None:
    result = _collect_gate_evidence("test-results")
    diagnostics = result["evidence"]["diagnostics"]
    assert diagnostics["gate_deliberate_break_not_produced"] == ".github/workflows/pr-00-gate.yml"
    assert not diagnostics.get("gate_context_sources")
    assert result["warnings"] == []
    assert result["workflowQueries"] == [{"workflow_id": "ci.yml", "head_sha": "a" * 40}]


_NAMED_TEST = (
    "tests/workflows/test_verifier_gate_deliberate_break_evidence.py::"
    "test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present"
)
_REGISTRATION = (
    "  const gateBindingsResolved = resolveGateDeliberateBreakBindings(evidenceTexts);\n"
)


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
    shutil.copytree(ROOT / TEMPLATE_CONTEXT_PATH.parent, tmp_path / TEMPLATE_CONTEXT_PATH.parent)
    for relative in (
        "scripts/check_deliberate_break.py",
        "scripts/verifier/gate_deliberate_break_evidence.py",
        "tests/workflows/test_verifier_gate_deliberate_break_evidence.py",
    ):
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, target)
    module = tmp_path / TEMPLATE_CONTEXT_PATH
    original = module.read_text(encoding="utf-8")
    assert original.count(_REGISTRATION) == 1

    module.write_text(
        original.replace(_REGISTRATION, "  const gateBindingsResolved = [];\n"), encoding="utf-8"
    )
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
    return _run_collector_script(_NODE_BINDING, case)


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
