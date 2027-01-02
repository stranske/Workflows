"""Exercise the Gate upload condition with and without a checker verdict."""

import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ".github/workflows/pr-00-gate.yml"


def _evaluate_artifact_upload(tree: str, verdict: str) -> str:
    workflow = yaml.safe_load((ROOT / tree / WORKFLOW).read_text(encoding="utf-8"))
    upload = next(
        step
        for step in workflow["jobs"]["test-quality"]["steps"]
        if step.get("with", {}).get("name") == "gate-deliberate-break"
    )
    expression = upload["if"].removeprefix("${{").removesuffix("}}").strip()
    result = subprocess.run(
        [
            "node",
            "-e",
            """
const [expression, verdict] = process.argv.slice(1);
const steps = { deliberate_break: { outputs: { verdict } } };
const evaluate = new Function('steps', 'always', `return Boolean(${expression})`);
console.log(evaluate(steps, () => true));
""",
            expression,
            verdict,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


@pytest.mark.parametrize("tree", ["", "templates/consumer-repo"], ids=["root", "consumer"])
@pytest.mark.parametrize("verdict", ["", "SKIPPED"], ids=["empty", "skipped"])
def test_gate_skips_artifact_without_verdict(tree: str, verdict: str) -> None:
    assert _evaluate_artifact_upload(tree, verdict) == "false"


@pytest.mark.parametrize("tree", ["", "templates/consumer-repo"], ids=["root", "consumer"])
@pytest.mark.parametrize("verdict", ["PASS", "FAIL_BROKEN"])
def test_gate_uploads_artifact_with_verdict(tree: str, verdict: str) -> None:
    assert _evaluate_artifact_upload(tree, verdict) == "true"
