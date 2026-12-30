"""Exercise fresh seal metadata across the runner's per-action event reset."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
GATES = [
    ROOT / ".github/workflows/pr-00-gate.yml",
    ROOT / "templates/consumer-repo/.github/workflows/pr-00-gate.yml",
]
LINUX_MAX_ARG_STRLEN = 131_072
GITHUB_PR_BODY_LIMIT = 65_536
_EXPR_PATTERN = re.compile(r"\$\{\{\s*(.*?)\s*\}\}", re.DOTALL)


@pytest.mark.parametrize("gate", GATES)
@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ("fresh", 0),
        ("unsealed", 9),
        ("missing", 9),
        ("head", 1),
        ("repo", 1),
        ("number", 1),
        ("malformed", 1),
        ("null_repo", 9),
        ("resolved_null_repo", 1),
        ("null_original_repo", 1),
    ],
)
def test_summary_refresh_and_helper_share_actual_runner_action(
    tmp_path: Path, gate: Path, change: str, expected: int
) -> None:
    workflow = yaml.safe_load(gate.read_text(encoding="utf-8"))
    job = workflow["jobs"]["summary"]
    assert "resolve-pr" in job["needs"]
    assert job["env"]["GATE_PR_JSON"] == "${{ needs.resolve-pr.outputs.pull_request }}"
    step = next(s for s in job["steps"] if "gate_summary.py" in str(s.get("run", "")))
    sha = "a" * 40
    record = {
        "schema": "sync-pr-delivery-record/v1",
        "delivery_state": "sealed",
        "sealed_head_sha": sha,
        "repository": "stranske/test",
        "lease_expires_at": "2099-01-01T00:00:00+00:00",
    }
    pr = {
        "number": 7,
        "head": {
            "ref": "sync/workflows-delivery",
            "sha": sha,
            "repo": {"full_name": "stranske/test"},
        },
        "base": {"repo": {"full_name": "stranske/test"}},
        "body": "<!-- sync-pr-delivery-record:v1 " + json.dumps(record) + " -->",
    }
    if change in {"null_repo", "null_original_repo"}:
        pr["head"]["repo"] = None
    # GitHub restores this original payload immediately before the summary action.
    # A previous github-script hydration cannot change this reset boundary.
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": dict(pr, body=pr["body"].replace(sha, "b" * 40))}))
    if change == "unsealed":
        pr["body"] = pr["body"].replace('"sealed"', '"staging"')
    elif change == "head":
        pr["head"]["sha"] = "c" * 40
    elif change == "repo":
        pr["head"]["repo"]["full_name"] = "stranske/foreign"
    elif change == "number":
        pr["number"] = 8
    if change == "resolved_null_repo":
        pr["head"]["repo"] = None
    elif change == "null_original_repo":
        pr["head"]["repo"] = {"full_name": "stranske/test"}
    raw = "null" if change == "missing" else "{" if change == "malformed" else json.dumps(pr)
    helper = ROOT / ".github/scripts/gate_summary.py"
    probe = (
        "import importlib.util,sys,os,pathlib; "
        f"s=importlib.util.spec_from_file_location('boundary_summary',{str(helper)!r}); "
        "m=importlib.util.module_from_spec(s); sys.modules[s.name]=m; s.loader.exec_module(m); "
        "sys.exit(0 if m._delivery_seal_from_event("
        "pathlib.Path(os.environ['GITHUB_EVENT_PATH']))[1] else 9)"
    )
    command = step["run"].replace(
        "python .github/scripts/gate_summary.py",
        shlex.quote(sys.executable) + " -c " + shlex.quote(probe),
    )
    result = subprocess.run(
        ["bash", "-e", "-c", command],
        capture_output=True,
        text=True,
        env={**os.environ, "GITHUB_EVENT_PATH": str(event), "GATE_PR_JSON": raw},
        check=False,
    )
    assert result.returncode == expected, result.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="Gate expression replay requires Node")
@pytest.mark.parametrize(
    ("selected", "package", "old_quality", "docs_guard", "expected"),
    [
        ("false", "skipped", "skipped", "success", "success"),
        ("false", "failure", "skipped", "success", "success"),
        ("true", "success", "skipped", "success", "success"),
        ("true", "failure", "skipped", "success", "failure"),
        ("true", "cancelled", "skipped", "success", "pending"),
        ("true", "skipped", "skipped", "success", "failure"),
        ("true", "success", "failure", "success", "failure"),
        ("true", "cancelled", "skipped", "failure", "failure"),
    ],
)
def test_baseline_kit_uses_the_existing_required_gate_verdict(
    tmp_path: Path, selected: str, package: str, old_quality: str, docs_guard: str, expected: str
) -> None:
    workflow = yaml.safe_load(GATES[0].read_text(encoding="utf-8"))
    job = workflow["jobs"]["summary"]
    assert "packages-app-baseline-kit" in job["needs"]
    step = next(step for step in job["steps"] if step.get("id") == "summarize")
    keys = ("DOC_ONLY", "RUN_CORE", "PYTHON_REQUIRED", "TEST_QUALITY_RESULT")
    expressions = {key: step["env"][key].strip()[3:-2].strip() for key in keys}
    needs = {
        "detect": {
            "outputs": {
                "doc_only": "true",
                "run_core": "false",
                "app_baseline_kit_required": selected,
            }
        },
        "packages-app-baseline-kit": {"result": package},
        "acceptance-criteria-label": {"result": "skipped"},
        "test-quality": {"result": old_quality},
    }
    # This narrow expression subset uses only string comparisons and short-circuit logic.
    expression_replay = r"""
      const { needs, expressions } = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
      const results = Object.entries(expressions).map(([key, text]) => {
        const expression = text.replace(/needs\.([\w-]+)/g, (_, job) => 'needs[' + JSON.stringify(job) + ']');
        if (!/^[\w"' .()\[\]|!=&\s-]+$/.test(expression)) throw Error(expression);
        return [key, String(new Function('needs', 'return (' + expression + ')')(needs))];
      });
      process.stdout.write(JSON.stringify(Object.fromEntries(results)));
    """
    resolved = json.loads(
        subprocess.check_output(
            ["node", "-e", expression_replay],
            input=json.dumps({"needs": needs, "expressions": expressions}),
            text=True,
        )
    )
    assert resolved["DOC_ONLY"] == ("false" if selected == "true" else "true")
    assert resolved["PYTHON_REQUIRED"] == "false"
    output = tmp_path / "outputs"
    subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", step["run"]],
        cwd=ROOT,
        env={
            **os.environ,
            **resolved,
            "GATE_PR_JSON": "",
            "GITHUB_EVENT_PATH": "",
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
            "GATE_ARTIFACTS_ROOT": str(tmp_path / "artifacts"),
            "PYTHON_RESULT": "skipped",
            "DOCS_GUARD_RESULT": docs_guard,
        },
        check=True,
    )
    receipt = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert receipt["state"] == expected


@pytest.mark.skipif(shutil.which("node") is None, reason="Gate script replay requires Node")
@pytest.mark.parametrize("selected", ["false", "true"])
def test_docs_fast_pass_does_not_publish_before_selected_package(
    selected: str,
) -> None:
    workflow = yaml.safe_load(GATES[0].read_text(encoding="utf-8"))
    step = next(
        step for step in workflow["jobs"]["summary"]["steps"] if step.get("id") == "docs_only"
    )
    assert step["env"]["APP_BASELINE_KIT_REQUIRED"] == (
        "${{ needs.detect.outputs.app_baseline_kit_required }}"
    )
    harness = """
      const execute = new (Object.getPrototypeOf(async function () {}).constructor)(
        'core', 'require', SCRIPT
      );
      const output = {};
      execute({setOutput: (key, value) => { output[key] = value; }}, require)
        .then(() => { process.stdout.write(JSON.stringify(output)); })
        .catch(error => { console.error(error); process.exitCode = 1; });
    """
    output = json.loads(
        subprocess.check_output(
            [
                "node",
                "-e",
                "const SCRIPT = " + json.dumps(step["with"]["script"]) + ";\n" + harness,
            ],
            cwd=ROOT,
            env={**os.environ, "APP_BASELINE_KIT_REQUIRED": selected, "REASON": "docs_only"},
            text=True,
        )
    )
    if selected == "true":
        assert output == {}
    else:
        assert output["state"] == "success"
        assert "docs-only change" in output["comment_body"]


def _build_near_64k_quote_heavy_pr_json() -> str:
    """Build a valid (<64 KiB body) quote-heavy PR payload that fits in GATE_PR_JSON
    under Linux MAX_ARG_STRLEN (131,072 bytes) but inflates past it when double-JSON-escaped
    inside toJSON(needs)."""
    body = json.dumps(
        {"entries": [{"a": "1", "b": "2"} for _ in range(3500)]},
        separators=(",", ":"),
    )
    assert len(body.encode("utf-8")) <= GITHUB_PR_BODY_LIMIT
    pr = {
        "number": 6639,
        "state": "open",
        "title": "Large quote-heavy pull request body",
        "body": body,
        "head": {
            "ref": "feature/large-body",
            "sha": "a" * 40,
            "repo": {"full_name": "stranske/Workflows"},
        },
        "base": {
            "ref": "main",
            "repo": {"full_name": "stranske/Workflows"},
        },
        "labels": [],
    }
    pr_json = json.dumps(pr, separators=(",", ":"))
    assert len(f"GATE_PR_JSON={pr_json}\0".encode()) < LINUX_MAX_ARG_STRLEN
    return pr_json


def _lookup_needs_path(needs: dict[str, dict[str, object]], path: str) -> object:
    current: object = needs
    tokens = re.findall(r"\['([^']+)'\]|\[\"([^\"]+)\"\]|([^.\[\]]+)", path)
    parts = [next(part for part in token if part) for token in tokens]
    assert parts and parts[0] == "needs", f"Unsupported expression path: {path!r}"
    for part in parts[1:]:
        assert (
            isinstance(current, dict) and part in current
        ), f"Expression {path!r} references missing key {part!r}"
        current = current[part]
    return current


def _eval_actions_expr(expr: str, needs: dict[str, dict[str, object]]) -> str:
    expr = expr.strip()
    if expr.startswith("toJSON(") and expr.endswith(")"):
        inner = expr[len("toJSON(") : -1].strip()
        value = needs if inner == "needs" else _lookup_needs_path(needs, inner)
        return json.dumps(value, indent=2)
    if "||" in expr:
        lhs, rhs = (part.strip() for part in expr.split("||", 1))
        if lhs.startswith("vars."):
            return rhs.strip("'\"")
        val = _eval_actions_expr(lhs, needs)
        return val if val else rhs.strip("'\"")
    if expr.startswith("needs.") or expr.startswith("needs["):
        value = _lookup_needs_path(needs, expr)
        return "" if value is None else str(value)
    raise AssertionError(f"Unsupported GitHub Actions expression in env: {expr!r}")


def _resolve_step_env(
    job_env: dict[str, object],
    step_env: dict[str, object],
    needs: dict[str, dict[str, object]],
) -> dict[str, str]:
    merged = {**job_env, **step_env}
    resolved: dict[str, str] = {}
    for key, raw_value in merged.items():
        text = str(raw_value)
        resolved[key] = _EXPR_PATTERN.sub(
            lambda match: _eval_actions_expr(match.group(1), needs),
            text,
        )
    return resolved


def _run_needs_verdict(
    step_run: str,
    step_env: dict[str, str],
    output_path: Path,
) -> dict[str, str]:
    output_path.write_text("", encoding="utf-8")
    completed = subprocess.run(
        ["bash", "-e", "-c", step_run],
        env={**os.environ, **step_env, "GITHUB_OUTPUT": str(output_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return dict(
        line.split("=", 1) for line in output_path.read_text(encoding="utf-8").splitlines() if line
    )


@pytest.mark.parametrize("gate", GATES)
def test_evaluate_upstream_job_results_stays_below_linux_max_arg_strlen(
    tmp_path: Path, gate: Path
) -> None:
    """Evaluate upstream job results must not pass unbounded needs outputs across execve."""
    workflow = yaml.safe_load(gate.read_text(encoding="utf-8"))
    summary = workflow["jobs"]["summary"]
    needs_jobs = list(summary["needs"])
    steps = summary["steps"]
    verdict_idx = next(
        idx for idx, step in enumerate(steps) if step.get("name") == "Evaluate upstream job results"
    )
    checkout_idx = next(
        idx for idx, step in enumerate(steps) if step.get("name") == "Checkout workflow helpers"
    )
    assert verdict_idx < checkout_idx

    verdict_step = steps[verdict_idx]
    assert verdict_step.get("id") == "needs_verdict"
    job_env = summary.get("env") or {}
    step_env_templates = verdict_step.get("env") or {}

    pr_json = _build_near_64k_quote_heavy_pr_json()
    detect_outputs = {
        "doc_only": "false",
        "run_core": "true",
        "reason": "code_changes",
        "docker_changed": "false",
        "coverage": "true",
        "workflow_changed": "true",
        "classification_rationale": "workflow file modified",
    }

    def build_needs(results: dict[str, str]) -> dict[str, dict[str, object]]:
        payload: dict[str, dict[str, object]] = {}
        for job_name in needs_jobs:
            entry: dict[str, object] = {"result": results[job_name], "outputs": {}}
            if job_name == "resolve-pr":
                entry["outputs"] = {"pull_request": pr_json}
            elif job_name == "detect":
                entry["outputs"] = dict(detect_outputs)
            payload[job_name] = entry
        return payload

    all_pass_needs = build_needs(
        {
            job: ("skipped" if idx % 2 == 1 and job != "resolve-pr" else "success")
            for idx, job in enumerate(needs_jobs)
        }
    )
    # Confirm the synthetic payload genuinely reproduces the toJSON(needs) E2BIG overflow.
    inflated_needs_json = json.dumps(all_pass_needs, indent=2)
    assert (
        len(f"NEEDS_JSON={inflated_needs_json}\0".encode()) > LINUX_MAX_ARG_STRLEN
    ), "Synthetic payload must exceed Linux MAX_ARG_STRLEN when serialized via toJSON(needs)"

    resolved_env = _resolve_step_env(job_env, step_env_templates, all_pass_needs)
    for key, value in resolved_env.items():
        entry_bytes = len(f"{key}={value}\0".encode())
        assert entry_bytes < LINUX_MAX_ARG_STRLEN, (
            f"{gate.relative_to(ROOT)}: Evaluate upstream job results env var {key!r} is "
            f"{entry_bytes} bytes (>= Linux MAX_ARG_STRLEN {LINUX_MAX_ARG_STRLEN}) and "
            "triggers E2BIG before Checkout workflow helpers"
        )

    pass_out = _run_needs_verdict(verdict_step["run"], resolved_env, tmp_path / "pass.out")
    assert pass_out["state"] == "success"
    assert pass_out["failed_jobs"] == ""
    assert pass_out["cancelled_jobs"] == ""

    # Every upstream job in summary.needs must still fail Gate when its result is failure.
    for failed_job in needs_jobs:
        results = {job: ("failure" if job == failed_job else "success") for job in needs_jobs}
        fail_env = _resolve_step_env(job_env, step_env_templates, build_needs(results))
        fail_out = _run_needs_verdict(
            verdict_step["run"], fail_env, tmp_path / f"fail-{failed_job}.out"
        )
        assert fail_out["state"] == "failure", (gate, failed_job, fail_out)
        assert fail_out["failed_jobs"] == failed_job
        assert failed_job in fail_out["description"]

    # Cancelled upstream job yields pending, and failure takes precedence over cancellation.
    cancelled_job = needs_jobs[-1]
    cancelled_results = {
        job: ("cancelled" if job == cancelled_job else "success") for job in needs_jobs
    }
    cancelled_env = _resolve_step_env(job_env, step_env_templates, build_needs(cancelled_results))
    cancelled_out = _run_needs_verdict(
        verdict_step["run"], cancelled_env, tmp_path / "cancelled.out"
    )
    assert cancelled_out["state"] == "pending"
    assert cancelled_out["cancelled_jobs"] == cancelled_job
    assert cancelled_job in cancelled_out["description"]

    mixed_results = {
        job: (
            "failure"
            if job == "github-scripts-tests"
            else ("cancelled" if job == cancelled_job else "success")
        )
        for job in needs_jobs
    }
    mixed_env = _resolve_step_env(job_env, step_env_templates, build_needs(mixed_results))
    mixed_out = _run_needs_verdict(verdict_step["run"], mixed_env, tmp_path / "mixed.out")
    assert mixed_out["state"] == "failure"
    assert mixed_out["failed_jobs"] == "github-scripts-tests"
    assert mixed_out["cancelled_jobs"] == cancelled_job
    assert "github-scripts-tests" in mixed_out["description"]


@pytest.mark.parametrize("gate", GATES)
@pytest.mark.parametrize("malformed_needs_results", ["", "   \n", "detect", "=success"])
def test_evaluate_upstream_job_results_fails_closed_on_malformed_or_empty_input(
    tmp_path: Path, gate: Path, malformed_needs_results: str
) -> None:
    """needs_verdict must fail closed on empty or malformed NEEDS_RESULTS entries."""
    workflow = yaml.safe_load(gate.read_text(encoding="utf-8"))
    verdict_step = next(
        step for step in workflow["jobs"]["summary"]["steps"] if step.get("id") == "needs_verdict"
    )
    output_path = tmp_path / "malformed.out"
    output_path.write_text("", encoding="utf-8")
    completed = subprocess.run(
        ["bash", "-e", "-c", verdict_step["run"]],
        env={
            **os.environ,
            "NEEDS_RESULTS": malformed_needs_results,
            "GITHUB_OUTPUT": str(output_path),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode != 0, (
        f"{gate.relative_to(ROOT)} accepted malformed NEEDS_RESULTS={malformed_needs_results!r}: "
        f"stdout={completed.stdout!r} stderr={completed.stderr!r}"
    )
    output_text = output_path.read_text(encoding="utf-8")
    assert "state=success" not in output_text
    assert output_text == ""
