import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]

MIN_CODEX_CLI_BY_MODEL = {
    # gpt-6.3-astra: CLI 0.177.1 served it on the 2026-12-11 release qualification; 0.174.0 refused
    # it before work started (docs/ops/CODEX_ROLE_ROUTING.md).
    "gpt-6.3-astra": (0, 177, 1),
    # gpt-6.1-terra and gpt-6.2-astra: the CLI the hosted runner pins (0.169.0), the floor recorded
    # for gpt-6.2-sol from the same 2026-11-18 table release; not a measured lower bound.
    "gpt-6.2-astra": (0, 169, 0),
    "gpt-6.1-terra": (0, 169, 0),
    "gpt-6-astra": (0, 153, 2),
    "gpt-5.6-terra": (0, 144, 1),
    "gpt-5.5": (0, 125, 0),
}


def _load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _parse_version_tuple(value: str) -> tuple[int, int, int]:
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", value)
    assert match, f"Could not parse semantic version from: {value!r}"
    return tuple(int(part) for part in match.groups())


def _extract_codex_cli_pin() -> tuple[int, int, int]:
    package_root = ROOT / ".github/actions/verifier-codex-cli"
    package = json.loads((package_root / "package.json").read_text(encoding="utf-8"))
    lockfile = json.loads((package_root / "package-lock.json").read_text(encoding="utf-8"))
    locked_packages = lockfile["packages"]
    declared = package["dependencies"]["@openai/codex"]
    root_pin = locked_packages[""]["dependencies"]["@openai/codex"]
    assert (
        root_pin == declared
    ), "The lockfile root dependency must match the Codex CLI version in package.json"
    locked = locked_packages["node_modules/@openai/codex"]["version"]
    assert (
        declared == locked
    ), "package.json and package-lock.json must agree on the Codex CLI version"
    return _parse_version_tuple(declared)


def _model_candidates(resolve_step: dict) -> list[str]:
    default_model = resolve_step["env"]["DEFAULT_CODEX_MODEL"]
    fallback_models = resolve_step["env"]["FALLBACK_CODEX_MODELS"].split()
    return [default_model, *fallback_models]


def test_reusable_verifier_uploads_terminal_disposition_artifact() -> None:
    workflow = _load_yaml(ROOT / ".github/workflows/reusable-agents-verifier.yml")
    steps = workflow["jobs"]["verifier"]["steps"]

    resolve_step = next(
        step for step in steps if step.get("name") == "Resolve Codex verifier model"
    )
    install_step = next(step for step in steps if step.get("name") == "Install Codex CLI")
    parse_step = next(
        step for step in steps if step.get("name") == "Parse verifier verdict (checkbox mode)"
    )
    run_step = next(step for step in steps if step.get("name") == "Run verifier (checkbox mode)")
    collect_step = next(step for step in steps if step.get("name") == "Collect verifier metrics")
    write_step = next(
        step for step in steps if step.get("name") == "Write verifier terminal disposition"
    )
    upload_step = next(
        step for step in steps if step.get("name") == "Upload verifier terminal disposition"
    )

    assert resolve_step.get("id") == "codex_model"
    assert install_step.get("id") == "codex_cli"
    assert "inputs.verification_recovery == ''" in resolve_step["if"]
    assert (
        "steps.context.outputs.should_run == 'true' && inputs.mode != 'evaluate' && inputs.evidence_profile != 'expanded'"
        in resolve_step["if"]
    )
    cli_pin = _extract_codex_cli_pin()
    expected_cli = "@openai/codex@" + ".".join(map(str, cli_pin))
    assert install_step["env"]["CODEX_CLI_PACKAGE"] == expected_cli
    assert (
        'npm ci --prefix "$codex_cli_prefix" --ignore-scripts' in install_step["run"]
        or "npm ci --prefix .workflows-lib/.github/actions/verifier-codex-cli --ignore-scripts"
        in install_step["run"]
    )
    assert ".workflows-lib/.github/actions/verifier-codex-cli" in install_step["run"]
    assert 'echo "$codex_bin_dir" >> "$GITHUB_PATH"' in install_step["run"]
    assert 'codex_bin_dir="${codex_cli_prefix}/node_modules/.bin"' in install_step["run"]
    assert 'codex_cli="${codex_bin_dir}/codex"' in install_step["run"]
    assert 'echo "CODEX_CLI=${codex_cli}" >> "$GITHUB_ENV"' in install_step["run"]
    assert "CODEX_CLI_PACKAGE" in install_step["run"]  # env used, not dead
    # Run verifier must invoke the pinned local binary, not bare `codex`.
    assert '"$CODEX_CLI" exec' in run_step["run"]
    assert "node_modules/.bin/codex" in run_step["run"]
    assert '[ -z "${CODEX_CLI:-}" ] || [ ! -x "${CODEX_CLI}" ]' in run_step["run"]
    assert re.search(r"(?m)^(?:\s*)codex exec\b", run_step["run"]) is None
    checkout_step = next(
        step
        for step in steps
        if step.get("name") == "Checkout Workflows scripts"
        or (
            isinstance(step.get("with"), dict)
            and step["with"].get("repository") == "stranske/Workflows"
            and "sparse-checkout" in step["with"]
        )
    )
    sparse = str((checkout_step.get("with") or {}).get("sparse-checkout", ""))
    assert ".github/actions/verifier-codex-cli" in sparse
    assert resolve_step["env"]["DEFAULT_CODEX_MODEL"] == "gpt-6.3-astra"
    assert resolve_step["env"]["FALLBACK_CODEX_MODELS"] == "gpt-6.1-terra"
    assert resolve_step["env"]["VERIFIER_MODE"] == "${{ inputs.mode }}"
    assert "fallback-unsupported-chatgpt-codex-model" in resolve_step["run"]
    assert "*-codex*" in resolve_step["run"]
    assert '[ "$model" = "$DEFAULT_CODEX_MODEL" ]' in resolve_step["run"]
    assert 'candidates="$DEFAULT_CODEX_MODEL $FALLBACK_CODEX_MODELS"' in resolve_step["run"]
    assert "Candidate order" in resolve_step["run"]
    assert '[ "${VERIFIER_MODE:-}" = "checkbox" ]' in resolve_step["run"]
    assert "json.load(open(sys.argv[1]))" in parse_step["run"]
    assert "from pathlib import Path" not in parse_step["run"]
    assert "CODEX_MODEL_CANDIDATES" in run_step["env"]
    assert 'for codex_model in "${codex_models[@]}"; do' in run_step["run"]
    assert '--model "$codex_model"' in run_step["run"]
    assert "runtime-fallback-model-unavailable" in run_step["run"]
    assert "steps.unified_verdict.outputs.verdict" in collect_step["env"]["VERDICT"]
    assert collect_step["env"]["CODEX_MODEL"] == (
        "${{ steps.codex.outputs.model || steps.codex_model.outputs.model }}"
    )
    assert " ".join(collect_step["env"]["CODEX_MODEL_SELECTION_REASON"].split()) == (
        "${{ steps.codex.outputs.selection_reason || steps.codex_model.outputs.selection_reason }}"
    )
    assert collect_step["env"]["CODEX_CLI_VERSION"] == "${{ steps.codex_cli.outputs.version }}"
    assert '"codex_cli_version": codex_cli_version' in collect_step["run"]
    assert write_step.get("if") == "always()"
    assert write_step["env"]["CODEX_MODEL"] == (
        "${{ steps.codex.outputs.model || steps.codex_model.outputs.model }}"
    )
    assert " ".join(write_step["env"]["CODEX_MODEL_SELECTION_REASON"].split()) == (
        "${{ steps.codex.outputs.selection_reason || steps.codex_model.outputs.selection_reason }}"
    )
    assert write_step["env"]["CODEX_CLI_VERSION"] == "${{ steps.codex_cli.outputs.version }}"
    assert write_step["env"]["SOURCE_ISSUE_NUMBERS_JSON"] == (
        "${{ steps.context.outputs.issue_numbers || '[]' }}"
    )
    assert "verifier-terminal-disposition" in write_step["run"]
    assert "normalizeVerifierFollowupLedger" in write_step["run"]
    assert "verifier-followup-ledger.ndjson" in write_step["run"]
    assert "followup_policy" in write_step["run"]
    assert "policyAction" in write_step["run"]
    assert "depth_limit_exceeded" in write_step["run"]
    assert "concernsHash" in write_step["run"]
    assert "CHAIN_DEPTH" in write_step["env"]
    assert "llm_model" in write_step["run"]
    assert "model_selection_reason" in write_step["run"]
    assert "llm_cli_version" in write_step["run"]
    assert "source-issue" in write_step["run"]
    assert "pull-request" in write_step["run"]
    assert "verified-pass" in write_step["run"]
    assert "needs-human" in write_step["run"]
    assert upload_step.get("if") == "always()"
    assert (
        upload_step.get("uses")
        == "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"
    )
    assert upload_step["with"]["name"] == "verifier-terminal-disposition-${{ github.run_id }}"
    assert "agent-metrics/verifier-terminal-disposition.ndjson" in upload_step["with"]["path"]
    assert "agent-metrics/verifier-followup-ledger.ndjson" in upload_step["with"]["path"]
    assert upload_step["with"]["if-no-files-found"] == "error"
    assert upload_step["with"]["retention-days"] == 14


def test_reusable_verifier_codex_model_cli_compatibility_contract() -> None:
    workflow = _load_yaml(ROOT / ".github/workflows/reusable-agents-verifier.yml")
    steps = workflow["jobs"]["verifier"]["steps"]
    resolve_step = next(
        step for step in steps if step.get("name") == "Resolve Codex verifier model"
    )
    install_step = next(step for step in steps if step.get("name") == "Install Codex CLI")

    installed_cli = _extract_codex_cli_pin()
    assert install_step["env"]["CODEX_CLI_PACKAGE"] == (
        "@openai/codex@" + ".".join(map(str, installed_cli))
    )
    candidates = _model_candidates(resolve_step)
    unreviewed_models = [model for model in candidates if model not in MIN_CODEX_CLI_BY_MODEL]
    assert not unreviewed_models, (
        "Verifier Codex model candidates need an explicit reviewed minimum CLI mapping: "
        + ", ".join(unreviewed_models)
    )

    for model in candidates:
        minimum_cli = MIN_CODEX_CLI_BY_MODEL[model]
        assert installed_cli >= minimum_cli, (
            f"Verifier model {model} requires @openai/codex >= {minimum_cli}, "
            f"but reusable-agents-verifier.yml installs {installed_cli}."
        )


def test_reusable_verifier_floors_ci_failure_comments_before_posting() -> None:
    workflow = _load_yaml(ROOT / ".github/workflows/reusable-agents-verifier.yml")
    steps = workflow["jobs"]["verifier"]["steps"]
    names = [step.get("name") for step in steps]

    eval_floor = next(
        step
        for step in steps
        if step.get("name") == "Apply CI failure hard gate to LLM evaluation comment"
    )
    compare_floor = next(
        step
        for step in steps
        if step.get("name") == "Apply CI failure hard gate to comparison comment"
    )

    assert names.index(eval_floor["name"]) < names.index("Post LLM evaluation comment")
    assert names.index(compare_floor["name"]) < names.index("Post comparison report comment")
    assert "steps.context.outputs.ci_failed == 'true'" in eval_floor["if"]
    assert "steps.llm_evaluate.outputs.verdict == 'PASS'" in eval_floor["if"]
    assert "evaluation-comment.md" in eval_floor["run"]
    assert "**Verdict:** CONCERNS (CI failure hard gate)" in eval_floor["run"]
    assert "steps.context.outputs.ci_failed == 'true'" in compare_floor["if"]
    assert "steps.llm_compare.outputs.verdict == 'PASS'" in compare_floor["if"]
    assert "comparison-comment.md" in compare_floor["run"]
    assert "Provider rows below are preserved for auditability" in compare_floor["run"]


# --- F48: executable event-to-sink traces for the verifier failure paths -----

import functools  # noqa: E402
import os  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402

import pytest  # noqa: E402

# Nested deliberate-break runs may point at a temp copy; never mutate the
# checked-in workflow under xdist (other workers also read this path).
_WORKFLOW_ENV = "VERIFIER_WORKFLOW_UNDER_TEST"
_DEFAULT_WORKFLOW = ROOT / ".github/workflows/reusable-agents-verifier.yml"


def _nested_pytest_cmd(*extra: str) -> list[str]:
    """Argv for a child pytest run that must not inherit parent addopts/xdist.

    Disable ``unraisableexception`` so Python 3.14 scandir-finalizer
    ``PytestUnraisableExceptionWarning`` noise during nested cleanup cannot flip
    an otherwise-green child suite to exit 1 under a loaded xdist parent.
    """
    return [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-o",
        "addopts=",
        "-p",
        "no:unraisableexception",
        "-p",
        "no:asyncio",
        *extra,
    ]


def _workflow_under_test() -> Path:
    override = os.environ.get(_WORKFLOW_ENV, "").strip()
    return Path(override) if override else _DEFAULT_WORKFLOW


def _verifier_steps() -> dict:
    workflow = _load_yaml(_workflow_under_test())
    return {step.get("name"): step for step in workflow["jobs"]["verifier"]["steps"]}


def _heredoc(run: str, opener: str, terminator: str) -> str:
    start = run.index(opener) + len(opener)
    body = run[start:]
    return body[: body.index(f"\n{terminator}")]


def _resolve_env(step_env: dict, outputs: dict) -> dict:
    """Mimic Actions expression resolution for the unified-verdict wiring."""
    env = {}
    for key, expr in step_env.items():
        expr = str(expr)
        if key == "UNIFIED_VERDICT_OUTCOME":
            env[key] = outputs["outcome"]
        elif key in {"CONTEXT_OUTCOME", "VERIFIER_OUTCOME", "CI_FAILED"}:
            expression = " ".join(expr.removeprefix("${{").removesuffix("}}").split())
            expression = expression.replace("inputs.mode", repr(outputs["mode"]))
            expression = expression.replace(
                "inputs.verification_recovery", repr(outputs.get("verification_recovery", ""))
            )
            expression = expression.replace(
                "steps.context.outputs.ci_failed", repr(str(outputs["ci_failed"]).lower())
            )
            expression = re.sub(
                r"steps\.(\w+)\.outcome",
                lambda match: repr(outputs["step_outcomes"].get(match[1], "")),
                expression,
            )
            env[key] = str(
                eval(
                    expression.replace("&&", " and ").replace("||", " or "),
                    {"__builtins__": {}},
                    {},
                )
            )
        elif key in {"VERDICT", "FINAL_VERDICT"}:
            # Only steps.<id>.outputs.verdict references resolve to a value;
            # skipped/absent steps resolve to the empty string.
            refs = re.findall(r"steps\.(\w+)\.outputs\.verdict", expr)
            env[key] = next(
                (outputs["verdicts"].get(ref, "") for ref in refs if outputs["verdicts"].get(ref)),
                "",
            )
    return env


def _run_sinks(
    tmp_path: Path,
    *,
    should_run: bool | None,
    outcome: str,
    verdicts: dict,
    context_outcome: str = "success",
    verifier_outcome: str = "success",
    ci_failed: bool = False,
    verifier_mode: str = "checkbox",
) -> dict:
    steps = _verifier_steps()
    collect = steps["Collect verifier metrics"]
    write = steps["Write verifier terminal disposition"]
    outputs = {
        "outcome": outcome,
        "verdicts": verdicts,
        "mode": verifier_mode,
        "ci_failed": ci_failed,
        "step_outcomes": {
            "context": context_outcome,
            "verdict": "skipped",
            "llm_evaluate": "skipped",
            "llm_compare": "skipped",
        },
    }
    provider_step = {"checkbox": "verdict", "evaluate": "llm_evaluate", "compare": "llm_compare"}
    outputs["step_outcomes"][provider_step[verifier_mode]] = verifier_outcome
    base = {
        "PATH": os.environ["PATH"],
        "SHOULD_RUN": "" if should_run is None else str(should_run).lower(),
        "CONTEXT_OUTCOME": context_outcome,
        "VERIFIER_OUTCOME": verifier_outcome,
        "CI_FAILED": str(ci_failed).lower(),
        "VERIFIER_MODE": verifier_mode,
        "PR_NUMBER": "7",
        "GITHUB_RUN_ID": "1",
        "GITHUB_OUTPUT": str(tmp_path / "gh_output"),
        "SOURCE_ISSUE_NUMBERS_JSON": "[]",
    }
    (tmp_path / "gh_output").write_text("")
    collect_env = {**base, **_resolve_env(collect["env"], outputs)}
    py = _heredoc(collect["run"], "python3 - <<'PY'\n", "PY")
    subprocess.run(
        [sys.executable, "-I", "-c", py],
        cwd=tmp_path,
        env=collect_env,
        check=True,
        capture_output=True,
    )
    line = next(
        ln
        for ln in (tmp_path / "gh_output").read_text().splitlines()
        if ln.startswith("metrics_json=")
    )
    metrics_json = line.split("=", 1)[1]
    js = _heredoc(write["run"], "node <<'NODE'\n", "NODE")
    lib = tmp_path / ".workflows-lib"
    lib.mkdir()
    (lib / ".github").symlink_to(ROOT / ".github")
    (tmp_path / "agent-metrics").mkdir(exist_ok=True)
    write_env = {**base, **_resolve_env(write["env"], outputs), "METRICS_JSON": metrics_json}
    subprocess.run(["node", "-e", js], cwd=tmp_path, env=write_env, check=True, capture_output=True)
    record = json.loads(
        (tmp_path / "agent-metrics/verifier-terminal-disposition.ndjson")
        .read_text()
        .splitlines()[0]
    )
    ledger = json.loads((tmp_path / "agent-metrics/verifier-followup-ledger.ndjson").read_text())
    result = {"metrics": json.loads(metrics_json), "record": record, "ledger": ledger}
    if trace_dir := os.environ.get("VERIFIER_SETTLEMENT_TRACE_DIR"):
        import hashlib

        trace = {
            "inputs": {
                "should_run": should_run,
                "context_outcome": context_outcome,
                "verifier_outcome": verifier_outcome,
                "settlement_outcome": outcome,
                "verdicts": verdicts,
                "ci_failed": ci_failed,
            },
            "verifier_mode": verifier_mode,
            "upload_probe_outcome": os.environ.get("SETTLEMENT_UPLOAD_OUTCOME", "modeled-failure"),
            "workflow_sha256": hashlib.sha256(_workflow_under_test().read_bytes()).hexdigest(),
            **result,
        }
        destination = Path(trace_dir)
        destination.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(trace, sort_keys=True, indent=2)
        (destination / (hashlib.sha256(payload.encode()).hexdigest() + ".json")).write_text(payload)
    return result


def _run_set_unified_verdict(
    tmp_path: Path,
    *,
    ci_failed: bool,
    checkbox_verdict: str = "PASS",
    llm_verdict: str = "",
    compare_verdict: str = "",
    verifier_mode: str = "checkbox",
) -> str:
    """Execute the workflow's Set unified verdict step with substituted inputs."""
    step = _verifier_steps()["Set unified verdict"]
    script = step["run"]
    substitutions = {
        "${{ steps.verdict.outputs.verdict }}": checkbox_verdict,
        "${{ steps.llm_evaluate.outputs.verdict }}": llm_verdict,
        "${{ steps.llm_compare.outputs.verdict }}": compare_verdict,
        "${{ steps.context.outputs.ci_failed }}": "true" if ci_failed else "false",
    }
    for token, value in substitutions.items():
        script = script.replace(token, value)
    gh_output = tmp_path / "unified_verdict_gh_output"
    gh_output.write_text("")
    env = {
        **os.environ,
        "VERIFIER_MODE": verifier_mode,
        "GITHUB_OUTPUT": str(gh_output),
    }
    subprocess.run(
        ["bash", "-euo", "pipefail", "-c", script],
        cwd=tmp_path,
        env=env,
        check=True,
        capture_output=True,
    )
    for line in gh_output.read_text().splitlines():
        if line.startswith("verdict="):
            return line.split("=", 1)[1]
    raise AssertionError("Set unified verdict produced no verdict= output")


def _needs_node(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        if shutil.which("node") is None:
            pytest.fail("node is required for the event-to-sink trace")
        return func(*args, **kwargs)

    return wrapper


@_needs_node
@pytest.mark.parametrize(
    "verdicts",
    [
        {"verdict": "PASS"},  # raw checkbox PASS never passed through the CI floor
        {"llm_evaluate": "PASS"},
        {},  # nothing resolved at all
    ],
)
def test_terminal_disposition_interrupted_settlement_is_not_unguarded_pass(
    tmp_path: Path, verdicts: dict
) -> None:
    result = _run_sinks(tmp_path, should_run=True, outcome="skipped", verdicts=verdicts)
    assert result["metrics"]["verdict"] == "error"
    assert result["metrics"]["settlement_interrupted"] is True
    assert result["record"]["disposition"] == "verifier-error"
    assert result["record"]["verdict"] == "error"
    assert result["record"]["needs_human"] is True


@_needs_node
def test_terminal_disposition_settled_and_skipped_paths(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    passed = _run_sinks(
        tmp_path / "a",
        should_run=True,
        outcome="success",
        verdicts={"unified_verdict": "PASS"},
    )
    assert passed["record"]["disposition"] == "verified-pass"
    assert passed["metrics"]["settlement_interrupted"] is False

    (tmp_path / "b").mkdir()
    floored_verdict = _run_set_unified_verdict(
        tmp_path / "b", ci_failed=True, checkbox_verdict="PASS"
    )
    assert floored_verdict == "CONCERNS"
    floored = _run_sinks(
        tmp_path / "b",
        should_run=True,
        outcome="success",
        verdicts={"unified_verdict": floored_verdict},
    )
    assert floored["record"]["disposition"] == "needs-human"

    (tmp_path / "c").mkdir()
    skipped = _run_sinks(tmp_path / "c", should_run=False, outcome="skipped", verdicts={})
    assert skipped["record"]["disposition"] == "skipped"
    assert skipped["metrics"]["settlement_interrupted"] is False


def test_terminal_disposition_writers_do_not_fall_back_to_raw_verdicts() -> None:
    steps = _verifier_steps()
    for name, key in (
        ("Collect verifier metrics", "VERDICT"),
        ("Write verifier terminal disposition", "FINAL_VERDICT"),
    ):
        expr = str(steps[name]["env"][key])
        assert "steps.unified_verdict.outputs.verdict" in expr
        for raw in ("steps.verdict.", "steps.llm_evaluate.", "steps.llm_compare."):
            assert raw not in expr, f"{name} must not consume raw outcome {raw}"
        assert steps[name]["env"]["UNIFIED_VERDICT_OUTCOME"] == (
            "${{ steps.unified_verdict.outcome }}"
        )


def _settlement_condition_after_failure(should_run: bool) -> bool:
    """Evaluate this authored condition, including Actions' implicit success()."""
    condition = _verifier_steps()["Set unified verdict"]["if"]
    has_status = bool(re.search(r"\b(always|success|failure|cancelled)\(\)", condition))
    if not has_status:
        return False  # an earlier failed upload makes implicit success() false
    expression = condition.replace("always()", "True").replace("success()", "False")
    expression = expression.replace("failure()", "True").replace("cancelled()", "False")
    expression = expression.replace(
        "steps.context.outputs.should_run", repr(str(should_run).lower())
    )
    expression = expression.replace("&&", " and ").replace("||", " or ")
    return bool(eval(expression, {"__builtins__": {}}, {}))


@_needs_node
@pytest.mark.parametrize("mode", ["checkbox", "evaluate", "compare"])
def test_failed_upload_ci_floor_reaches_all_sinks(tmp_path: Path, mode: str) -> None:
    # Model only the failed upload outcome; run the actual authored settlement
    # shell, metrics Python and terminal JS with their real helper, without providers.
    runs = _settlement_condition_after_failure(True)
    verdict = (
        _run_set_unified_verdict(
            tmp_path,
            ci_failed=True,
            checkbox_verdict="PASS",
            llm_verdict="PASS",
            compare_verdict="PASS",
            verifier_mode=mode,
        )
        if runs
        else ""
    )
    result = _run_sinks(
        tmp_path,
        should_run=True,
        outcome="success" if runs else "skipped",
        verdicts={"unified_verdict": verdict, "verdict": "PASS", "llm_compare": "PASS"},
        ci_failed=True,
        verifier_mode=mode,
    )
    assert result["metrics"]["verdict"].lower() == "concerns"
    assert result["record"]["disposition"] == "needs-human"
    assert result["ledger"]["disposition"] == "needs-human"
    assert result["ledger"]["followup_policy"]["action"] == "needs-human"
    assert result["record"]["needs_human"] is True
    assert _settlement_condition_after_failure(False) is False


@_needs_node
@pytest.mark.parametrize(
    "case", ["missing-context", "missing-verdict", "provider-error", "sink-ci-floor"]
)
def test_terminal_sinks_refuse_incomplete_or_unfloored_evidence(tmp_path: Path, case: str) -> None:
    result = _run_sinks(
        tmp_path,
        should_run=None if case == "missing-context" else True,
        outcome="success",
        context_outcome="failure" if case == "missing-context" else "success",
        verifier_outcome="failure" if case == "provider-error" else "success",
        verdicts={} if case == "missing-verdict" else {"unified_verdict": "PASS"},
        ci_failed=case == "sink-ci-floor",
    )
    expected = "concerns" if case == "sink-ci-floor" else "error"
    assert result["metrics"]["verdict"].lower() == expected
    assert result["record"]["verdict"].lower() == expected
    assert result["record"]["needs_human"] is True
    assert result["ledger"]["disposition"] == "needs-human"
    assert result["ledger"]["followup_policy"]["action"] == "needs-human"


_RAW_VERDICT_FALLBACK = """\
          VERDICT: >-
            ${{
              steps.unified_verdict.outputs.verdict ||
              steps.verdict.outputs.verdict ||
              steps.llm_evaluate.outputs.verdict ||
              steps.llm_compare.outputs.verdict
            }}"""

_SETTLED_VERDICT_ONLY = "          VERDICT: ${{ steps.unified_verdict.outputs.verdict }}"
_SETTLEMENT_ALWAYS = (
    "        if: always() && steps.context.outputs.should_run == 'true'\n"
    "        env:\n"
    "          VERIFIER_MODE: ${{ inputs.mode }}"
)
_SETTLEMENT_IMPLICIT_SUCCESS = (
    "        if: steps.context.outputs.should_run == 'true'\n"
    "        env:\n"
    "          VERIFIER_MODE: ${{ inputs.mode }}"
)


@_needs_node
def test_deliberate_break_restored_raw_verdict_fallback_then_restore(tmp_path: Path) -> None:
    """Acceptance deliberate-break: restore the pre-fix skip+fallback path.

    Recreate the interrupted-upload failure mode by (1) dropping ``always()``
    so a failed preceding upload skips settlement and (2) restoring the raw
    VERDICT ``||`` fallback. The failed-upload suite must then fail against a
    temp workflow copy; the checked-in file is never mutated (xdist-safe).

    Named to avoid the selftest smoke ``-k failed_upload`` filter, which must
    not mutate the workflow under a hosted controlled-failure run.
    """
    original_text = _DEFAULT_WORKFLOW.read_text(encoding="utf-8")
    original_bytes = _DEFAULT_WORKFLOW.read_bytes()
    target = "failed_upload_ci_floor_reaches_all_sinks"
    assert _SETTLED_VERDICT_ONLY in original_text
    assert _SETTLEMENT_ALWAYS in original_text
    broken = original_text.replace(_SETTLEMENT_ALWAYS, _SETTLEMENT_IMPLICIT_SUCCESS, 1)
    broken = broken.replace(_SETTLED_VERDICT_ONLY, _RAW_VERDICT_FALLBACK, 1)
    assert broken != original_text

    child_env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"VERIFIER_SETTLEMENT_TRACE_DIR", "SETTLEMENT_UPLOAD_OUTCOME"}
    }
    with tempfile.TemporaryDirectory(prefix="verifier-deliberate-break-") as tmp:
        broken_path = Path(tmp) / "reusable-agents-verifier.yml"
        broken_path.write_text(broken, encoding="utf-8")
        broken_env = {**child_env, _WORKFLOW_ENV: str(broken_path)}
        broken_run = subprocess.run(
            _nested_pytest_cmd(
                str(Path(__file__).resolve()), "-k", target, "--basetemp", str(tmp_path / "broken")
            ),
            cwd=ROOT,
            env=broken_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert broken_run.returncode != 0, broken_run.stdout + broken_run.stderr
        assert "FAILED" in broken_run.stdout or "failed" in broken_run.stdout

    assert _DEFAULT_WORKFLOW.read_bytes() == original_bytes
    restored_run = subprocess.run(
        _nested_pytest_cmd(
            str(Path(__file__).resolve()), "-k", target, "--basetemp", str(tmp_path / "restored")
        ),
        cwd=ROOT,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert restored_run.returncode == 0, restored_run.stdout + restored_run.stderr


@_needs_node
def test_deliberate_break_children_do_not_publish_acceptance_traces(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    trace_dir = tmp_path / "traces"
    trace_dir.mkdir()
    monkeypatch.setenv("VERIFIER_SETTLEMENT_TRACE_DIR", str(trace_dir))
    monkeypatch.setenv("SETTLEMENT_UPLOAD_OUTCOME", "failed")
    test_deliberate_break_restored_raw_verdict_fallback_then_restore(tmp_path)
    assert not list(trace_dir.iterdir()), "Child mutation traces polluted acceptance evidence"


FOLLOWUP_HANDLERS = [
    (".github/workflows/agents-verify-to-new-pr.yml", "create-new-pr"),
    (".github/workflows/agents-verify-to-issue-v2.yml", "create-issue"),
    ("templates/consumer-repo/.github/workflows/agents-verify-to-new-pr.yml", "create-new-pr"),
    (
        "templates/consumer-repo/.github/workflows/agents-80-pr-event-hub.yml",
        "verify_to_issue",
    ),
]

_FOLLOWUP_ELIGIBILITY_GUARD = "steps.terminal-artifact.outputs.followup_eligible == 'true'"
_PASS_REPLAY_NESTED_TARGET = (
    "followup_paths_select_latest_report_before_gate_and_creation "
    "and templates/consumer-repo and create-new-pr and PASS-True-PASS-False"
)


def _resolve_followup_workflow_path(workflow_path: str) -> Path:
    override = os.environ.get("VERIFIER_FOLLOWUP_WORKFLOW_UNDER_TEST", "").strip()
    if (
        override
        and workflow_path == "templates/consumer-repo/.github/workflows/agents-verify-to-new-pr.yml"
    ):
        return Path(override)
    return ROOT / workflow_path


def _workflow_job_steps(workflow_path: str, job_id: str) -> dict:
    workflow = _load_yaml(_resolve_followup_workflow_path(workflow_path))
    steps = workflow["jobs"][job_id]["steps"]
    return {step.get("name"): step for step in steps}


def _substitute_step_outputs(condition: str, outputs: dict[str, str]) -> str:
    substituted = re.sub(
        r"steps\.([\w-]+)\.outputs\.([\w_]+)",
        lambda match: json.dumps(outputs.get(f"{match.group(1)}.{match.group(2)}", "")),
        condition,
    )
    substituted = re.sub(
        r"steps\.([\w-]+)\.outcome",
        lambda match: json.dumps(outputs.get(f"{match.group(1)}.outcome", "success")),
        substituted,
    )
    return substituted


def _eval_github_if(condition: str, outputs: dict[str, str]) -> bool:
    expression = _substitute_step_outputs(condition, outputs)
    expression = (
        expression.replace("&&", " and ")
        .replace("||", " or ")
        .replace("!=", " != ")
        .replace("==", " == ")
    )
    return bool(eval(expression, {"__builtins__": {}}, {}))


@pytest.mark.parametrize("workflow_path,job_id", FOLLOWUP_HANDLERS)
@pytest.mark.parametrize(
    "latest,terminal,verdict,followup_eligible",
    [
        ("Verdict: PASS", True, "PASS", False),
        ("**Verdict:** PASS", True, "PASS", False),
        ("Evidence still collecting", False, "", False),
        ("Schema repair pending; see older run", False, "", False),
        ("Verdict: FAIL", True, "FAIL", True),
        ("**Verdict:** FAIL", True, "FAIL", True),
        ("Verdict: CONCERNS", True, "CONCERNS", True),
        ("**Verdict:** CONCERNS", True, "CONCERNS", True),
        ("Verdict: FAIL\n\n---\n\n## LLM Evaluation Report\nExample only", True, "FAIL", True),
        (
            "> **CI failure hard gate:** floored to CONCERNS.\n\n"
            "| Provider | Model | Verdict | Confidence |\n"
            "| --- | --- | --- | --- |\n"
            "| openai | gpt-5.2 | PASS | 90% |\n"
            "| anthropic | claude | PASS | 88% |",
            True,
            "PASS",
            True,
        ),
    ],
)
@pytest.mark.parametrize(
    "heading",
    ["## PR Verification Report", "## LLM Evaluation Report", "## Provider Comparison Report"],
)
@_needs_node
def test_followup_paths_select_latest_report_before_gate_and_creation(
    tmp_path: Path,
    workflow_path: str,
    job_id: str,
    latest: str,
    terminal: bool,
    verdict: str,
    followup_eligible: bool,
    heading: str,
) -> None:
    import sys

    by_name = _workflow_job_steps(workflow_path, job_id)
    current = heading + "\n" + latest
    # More than one API page: the incomplete current report must not fall off page one.
    comments = [{"body": "## PR Verification Report\nVerdict: FAIL"}]
    comments += [{"body": "unrelated comment"}] * 100
    comments += [{"body": current}]
    for comment in comments:
        comment["user"] = {"login": "github-actions[bot]", "id": 41898282, "type": "Bot"}
    common = """
      const context = {repo:{owner:'test',repo:'test'}, payload:{pull_request:{number:7,body:'',title:'test',labels:[]}}};
      const core = {info(){},warning(){},setOutput(){},setFailed(message){throw Error(message)}};
    """
    collect = common + """
      const comments = JSON.parse(process.env.TEST_COMMENTS);
      const github = {rest:{issues:{listComments:'comments'}},
        paginate:async(method)=>method==='comments'?comments:[]};
    """
    collect += (
        "(async()=>{"
        + by_name["Collect verification and original issue data"]["with"]["script"]
        + "})().catch(e=>{console.error(e);process.exit(1)});"
    )
    subprocess.run(
        ["node", "-e", collect],
        cwd=tmp_path,
        env={**os.environ, "TEST_COMMENTS": json.dumps(comments)},
        capture_output=True,
        text=True,
        check=True,
    )
    gate = by_name["Validate terminal verifier artifact"]
    output = tmp_path / "outputs"
    subprocess.run(
        [sys.executable, "-c", _heredoc(gate["run"], "python - <<'PY'\n", "PY")],
        cwd=tmp_path,
        env={
            **os.environ,
            "PYTHONPATH": str(ROOT),
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
        },
        check=True,
        capture_output=True,
        text=True,
    )
    result = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert result["terminal"] == str(terminal).lower()
    assert result["verdict"] == verdict
    assert result["followup_eligible"] == str(followup_eligible).lower()
    assert (tmp_path / "verification_data.txt").read_text() == current
    generate = by_name["Generate follow-up issue"]
    assert "--verification-comment verification_data.txt" in generate["run"]
    if "Extract verdict via verdict_policy" in by_name:
        assert (
            "--summary-path verification_data.txt"
            in by_name["Extract verdict via verdict_policy"]["run"]
        )

    gate_outputs = {
        "check-merged.merged": "true",
        "terminal-artifact.terminal": result["terminal"],
        "terminal-artifact.followup_eligible": result["followup_eligible"],
        "terminal-artifact.verdict": result["verdict"],
        "chain-check.exceeded": "false",
        "extract-verdict.needs_human": "false",
        "generate.outcome": "success",
    }
    assert _eval_github_if(generate["if"], gate_outputs) is followup_eligible
    fallback = by_name.get("Fallback to simple extraction")
    if fallback is not None:
        gate_outputs["generate.outcome"] = "failure"
        assert _eval_github_if(fallback["if"], gate_outputs) is followup_eligible

    create = by_name.get("Create follow-up issue") or by_name["Create issue"]
    create_script = common + """
      let mutations=0, labelsSeen=[];
      const github={rest:{issues:{listForRepo:'issues',create:async(args)=>{
        mutations++; labelsSeen=args.labels; return {data:{number:99,html_url:'https://example.test/99'}};
      }}},paginate:async()=>[]};
    """
    create_script += (
        "(async()=>{if("
        + _substitute_step_outputs(create["if"], gate_outputs)
        + "){await(async()=>{"
        + create["with"]["script"]
        + "})();}console.log(mutations);console.log(JSON.stringify(labelsSeen));})()"
        + ".catch(e=>{console.error(e);process.exit(1)});"
    )
    if not (tmp_path / ".github").exists():
        (tmp_path / ".github").symlink_to(ROOT / ".github")
    created = subprocess.run(
        ["node", "-e", create_script],
        cwd=tmp_path,
        env={**os.environ, "ISSUE_TITLE": "follow-up", "ISSUE_BODY": "selected evidence"},
        check=True,
        capture_output=True,
        text=True,
    )
    count_line, labels_json = created.stdout.strip().splitlines()
    assert int(count_line) == int(followup_eligible)
    comment_step = by_name.get("Comment on original PR")
    if comment_step is not None:
        assert _eval_github_if(comment_step["if"], gate_outputs) is followup_eligible
    if followup_eligible and workflow_path.endswith("agents-verify-to-issue-v2.yml"):
        labels = json.loads(labels_json)
        assert labels[0] == "follow-up" and labels[-1] == "agents:optimize"
        assert not any(label.startswith("agents:auto-pilot") for label in labels)


_CHAIN_DEPTH_GUARD = "steps.chain-check.outputs.exceeded != 'true'"
_DEPTH_BLOCKED_HANDLERS = [
    (".github/workflows/agents-verify-to-new-pr.yml", "create-new-pr"),
    ("templates/consumer-repo/.github/workflows/agents-verify-to-new-pr.yml", "create-new-pr"),
]
_DEPTH_REPLAY_NESTED_TARGET = (
    "followup_paths_block_when_chain_depth_exceeded "
    "and templates/consumer-repo and create-new-pr"
)
_CHAIN_CHECK_ELIGIBILITY_GUARD = (
    "        if: >-\n"
    "          steps.check-merged.outputs.merged == 'true' &&\n"
    "          steps.terminal-artifact.outputs.terminal == 'true' &&\n"
    "          steps.terminal-artifact.outputs.followup_eligible == 'true'\n"
    "        uses: actions/github-script@3a2844b7e9c422d3c10d287c895573f7108da1b3 # v9\n"
    "        env:\n"
    "          CHAIN_DEPTH: ${{ steps.collect.outputs.chain_depth }}\n"
)
_CHAIN_CHECK_WITHOUT_ELIGIBILITY_GUARD = (
    "        if: >-\n"
    "          steps.check-merged.outputs.merged == 'true' &&\n"
    "          steps.terminal-artifact.outputs.terminal == 'true'\n"
    "        uses: actions/github-script@3a2844b7e9c422d3c10d287c895573f7108da1b3 # v9\n"
    "        env:\n"
    "          CHAIN_DEPTH: ${{ steps.collect.outputs.chain_depth }}\n"
)
_TERMINAL_PASS_CHAIN_REPLAY_NESTED_TARGET = (
    "test_depth_two_terminal_pass_skips_chain_check_and_depth_limit_disposition"
)
_GENERATE_DEPTH_GUARD = (
    "      - name: Generate follow-up issue\n"
    "        id: generate\n"
    "        if: >-\n"
    "          steps.check-merged.outputs.merged == 'true' &&\n"
    "          steps.terminal-artifact.outputs.terminal == 'true' &&\n"
    "          steps.terminal-artifact.outputs.followup_eligible == 'true' &&\n"
    "          steps.chain-check.outputs.exceeded != 'true' &&\n"
)
_GENERATE_WITHOUT_DEPTH_GUARD = (
    "      - name: Generate follow-up issue\n"
    "        id: generate\n"
    "        if: >-\n"
    "          steps.check-merged.outputs.merged == 'true' &&\n"
    "          steps.terminal-artifact.outputs.terminal == 'true' &&\n"
    "          steps.terminal-artifact.outputs.followup_eligible == 'true' &&\n"
)


@pytest.mark.parametrize("workflow_path,job_id", _DEPTH_BLOCKED_HANDLERS)
@_needs_node
def test_followup_paths_block_when_chain_depth_exceeded(
    workflow_path: str,
    job_id: str,
) -> None:
    by_name = _workflow_job_steps(workflow_path, job_id)
    gate_outputs = {
        "check-merged.merged": "true",
        "terminal-artifact.terminal": "true",
        "terminal-artifact.followup_eligible": "true",
        "terminal-artifact.verdict": "FAIL",
        "chain-check.exceeded": "true",
        "extract-verdict.needs_human": "false",
        "generate.outcome": "success",
    }
    generate = by_name["Generate follow-up issue"]
    assert _CHAIN_DEPTH_GUARD in generate["if"]
    assert _eval_github_if(generate["if"], gate_outputs) is False
    fallback = by_name.get("Fallback to simple extraction")
    if fallback is not None:
        gate_outputs["generate.outcome"] = "failure"
        assert _CHAIN_DEPTH_GUARD in fallback["if"]
        assert _eval_github_if(fallback["if"], gate_outputs) is False
    create = by_name.get("Create follow-up issue") or by_name["Create issue"]
    assert _CHAIN_DEPTH_GUARD in create["if"]
    assert _eval_github_if(create["if"], gate_outputs) is False
    comment_step = by_name.get("Comment on original PR")
    if comment_step is not None:
        assert _CHAIN_DEPTH_GUARD in comment_step["if"]
        assert _eval_github_if(comment_step["if"], gate_outputs) is False


@_needs_node
def test_deliberate_break_followup_eligibility_guard_restored(tmp_path: Path) -> None:
    """Removing the eligibility guard must resurrect PASS follow-up creation."""
    managed = ROOT / "templates/consumer-repo/.github/workflows/agents-verify-to-new-pr.yml"
    original_text = managed.read_text(encoding="utf-8")
    original_bytes = managed.read_bytes()
    assert _FOLLOWUP_ELIGIBILITY_GUARD in original_text
    broken = original_text.replace(
        "          steps.terminal-artifact.outputs.followup_eligible == 'true' &&\n",
        "",
    )
    assert broken != original_text

    child_env = {key: value for key, value in os.environ.items() if not key.startswith("PYTEST_")}
    with tempfile.TemporaryDirectory(prefix="verifier-followup-eligibility-break-") as tmp:
        broken_path = Path(tmp) / "agents-verify-to-new-pr.yml"
        broken_path.write_text(broken, encoding="utf-8")
        broken_run = subprocess.run(
            _nested_pytest_cmd(
                str(Path(__file__).resolve()),
                "-k",
                _PASS_REPLAY_NESTED_TARGET,
                "--basetemp",
                str(tmp_path / "broken"),
            ),
            cwd=ROOT,
            env={
                **child_env,
                "VERIFIER_FOLLOWUP_WORKFLOW_UNDER_TEST": str(broken_path),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        assert broken_run.returncode != 0, broken_run.stdout + broken_run.stderr

    assert managed.read_bytes() == original_bytes
    restored_run = subprocess.run(
        _nested_pytest_cmd(
            str(Path(__file__).resolve()),
            "-k",
            _PASS_REPLAY_NESTED_TARGET,
            "--basetemp",
            str(tmp_path / "restored"),
        ),
        cwd=ROOT,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert restored_run.returncode == 0, restored_run.stdout + restored_run.stderr


@_needs_node
def test_deliberate_break_chain_check_followup_eligible_guard_restored(tmp_path: Path) -> None:
    """chain-check without followup_eligible must re-run depth limit on terminal PASS."""
    managed = ROOT / "templates/consumer-repo/.github/workflows/agents-verify-to-new-pr.yml"
    original_text = managed.read_text(encoding="utf-8")
    original_bytes = managed.read_bytes()
    assert _CHAIN_CHECK_ELIGIBILITY_GUARD in original_text
    broken = original_text.replace(
        _CHAIN_CHECK_ELIGIBILITY_GUARD, _CHAIN_CHECK_WITHOUT_ELIGIBILITY_GUARD, 1
    )
    assert broken != original_text

    child_env = {key: value for key, value in os.environ.items() if not key.startswith("PYTEST_")}
    with tempfile.TemporaryDirectory(prefix="verifier-chain-check-eligibility-break-") as tmp:
        broken_path = Path(tmp) / "agents-verify-to-new-pr.yml"
        broken_path.write_text(broken, encoding="utf-8")
        broken_run = subprocess.run(
            _nested_pytest_cmd(
                str(Path(__file__).resolve()),
                "-k",
                _TERMINAL_PASS_CHAIN_REPLAY_NESTED_TARGET,
                "--basetemp",
                str(tmp_path / "broken"),
            ),
            cwd=ROOT,
            env={
                **child_env,
                "VERIFIER_FOLLOWUP_WORKFLOW_UNDER_TEST": str(broken_path),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        assert broken_run.returncode != 0, broken_run.stdout + broken_run.stderr

    assert managed.read_bytes() == original_bytes
    restored_run = subprocess.run(
        _nested_pytest_cmd(
            str(Path(__file__).resolve()),
            "-k",
            _TERMINAL_PASS_CHAIN_REPLAY_NESTED_TARGET,
            "--basetemp",
            str(tmp_path / "restored"),
        ),
        cwd=ROOT,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert restored_run.returncode == 0, restored_run.stdout + restored_run.stderr


@_needs_node
def test_deliberate_break_followup_chain_depth_guard_restored(tmp_path: Path) -> None:
    """Removing the depth guard must resurrect follow-up creation when depth is exceeded."""
    managed = ROOT / "templates/consumer-repo/.github/workflows/agents-verify-to-new-pr.yml"
    original_text = managed.read_text(encoding="utf-8")
    original_bytes = managed.read_bytes()
    assert _GENERATE_DEPTH_GUARD in original_text
    broken = original_text.replace(_GENERATE_DEPTH_GUARD, _GENERATE_WITHOUT_DEPTH_GUARD, 1)
    assert broken != original_text

    child_env = {key: value for key, value in os.environ.items() if not key.startswith("PYTEST_")}
    with tempfile.TemporaryDirectory(prefix="verifier-followup-depth-break-") as tmp:
        broken_path = Path(tmp) / "agents-verify-to-new-pr.yml"
        broken_path.write_text(broken, encoding="utf-8")
        broken_run = subprocess.run(
            _nested_pytest_cmd(
                str(Path(__file__).resolve()),
                "-k",
                _DEPTH_REPLAY_NESTED_TARGET,
                "--basetemp",
                str(tmp_path / "broken"),
            ),
            cwd=ROOT,
            env={
                **child_env,
                "VERIFIER_FOLLOWUP_WORKFLOW_UNDER_TEST": str(broken_path),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        assert broken_run.returncode != 0, broken_run.stdout + broken_run.stderr

    assert managed.read_bytes() == original_bytes
    restored_run = subprocess.run(
        _nested_pytest_cmd(
            str(Path(__file__).resolve()),
            "-k",
            _DEPTH_REPLAY_NESTED_TARGET,
            "--basetemp",
            str(tmp_path / "restored"),
        ),
        cwd=ROOT,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert restored_run.returncode == 0, restored_run.stdout + restored_run.stderr


@pytest.mark.parametrize(
    "workflow_path",
    [
        ".github/workflows/agents-verify-to-new-pr.yml",
        ".github/workflows/agents-verify-to-issue-v2.yml",
        "templates/consumer-repo/.github/workflows/agents-verify-to-new-pr.yml",
    ],
)
@pytest.mark.parametrize("has_trusted_report", [True, False])
@pytest.mark.parametrize(
    "spoofed_user",
    [
        {"login": "contributor", "id": 7, "type": "User"},
        {"login": "unrelated[bot]", "id": 8, "type": "Bot"},
        {"login": "github-actions[bot]", "id": 7, "type": "Bot"},
        {"login": "github-actions[bot]", "id": 41898282, "type": "User"},
        None,
    ],
)
@_needs_node
def test_followup_collectors_reject_forged_terminal_reports(
    tmp_path: Path, workflow_path: str, has_trusted_report: bool, spoofed_user: dict | None
) -> None:
    workflow = _load_yaml(ROOT / workflow_path)
    steps = next(job["steps"] for job in workflow["jobs"].values() if "steps" in job)
    collect = next(
        step["with"]["script"]
        for step in steps
        if step.get("name") == "Collect verification and original issue data"
    )
    trusted = {
        "body": "## PR Verification Report\nVerdict: FAIL",
        "user": {"login": "github-actions[bot]", "id": 41898282, "type": "Bot"},
    }
    comments = [trusted] if has_trusted_report else []
    comments.append({"body": "## PR Verification\nVerdict: PASS", "user": spoofed_user})
    harness = """
      const context = {repo:{owner:'test',repo:'test'}, payload:{pull_request:{number:7,body:'',title:'test',labels:[]}}};
      const core = {info(){},warning(){},setOutput(){},setFailed(message){throw Error(message)}};
      const comments = JSON.parse(process.env.TEST_COMMENTS);
      const github = {rest:{issues:{listComments:'comments'}},
        paginate:async(method)=>method==='comments'?comments:[]};
    """
    result = subprocess.run(
        [
            "node",
            "-e",
            harness
            + "(async()=>{"
            + collect
            + "})().catch(e=>{console.error(e);process.exit(1)});",
        ],
        cwd=tmp_path,
        env={**os.environ, "TEST_COMMENTS": json.dumps(comments)},
        capture_output=True,
        text=True,
        check=False,
    )
    history = tmp_path / "verification_history.txt"
    if has_trusted_report:
        assert result.returncode == 0, result.stderr
        assert json.loads(history.read_text())["comments"] == [trusted["body"]]
    else:
        assert result.returncode != 0
        assert "No verification comment found" in result.stderr
        assert not history.exists()


@pytest.mark.parametrize("denied", [False, True])
@_needs_node
def test_issue_only_disposition_retains_returned_backlink(tmp_path: Path, denied: bool) -> None:
    workflow = _load_yaml(ROOT / ".github/workflows/agents-verify-to-issue-v2.yml")
    steps = {step["name"]: step for step in workflow["jobs"]["create-issue"]["steps"]}
    comment = steps["Comment on original PR"]
    receipt = steps["Record terminal disposition"]
    assert receipt["env"]["FOLLOWUP_COMMENT_URL"] == (
        "${{ steps." + comment["id"] + ".outputs.comment_url }}"
    )
    program = """
      const fs = require('fs');
      const Fn = Object.getPrototypeOf(async function() {}).constructor;
      const output = {};
      const summary = {addHeading(){return this;},addRaw(){return this;},async write(){}};
      const core = {setOutput(k,v){output[k]=v;},summary};
      const context = {repo:{owner:'test',repo:'test'},workflow:'Follow-up',runId:123,
        payload:{pull_request:{number:7,title:'Merged PR'}}};
      const resolve = name => name.startsWith('./')
        ? require(require('path').join(process.env.TEST_ROOT,name)) : require(name);
      const permalink='https://github.com/test/test/pull/7#issuecomment-1';
      const denied = process.env.TEST_DENIED === 'true';
      let calls = 0;
      const github = {rest:{issues:{createComment:async ()=>{
        calls++;
        if (denied) throw Object.assign(Error('denied'),{status:403});
        return {data:{html_url:permalink}};
      }}}};
      (async()=>{
        try {
          await new Fn('require','github','core','context',process.env.TEST_COMMENT)(
            resolve,github,core,context);
        } catch (error) {
          if (!denied || error.status !== 403) throw error;
        }
        process.env.FOLLOWUP_COMMENT_URL=output.comment_url || '';
        await new Fn('require','core','context',process.env.TEST_RECEIPT)(resolve,core,context);
        const record=JSON.parse(fs.readFileSync('agent-metrics/verifier-terminal-disposition.ndjson'));
        console.log(JSON.stringify([record.comment_url || null,calls,record.followup_issue_number]));
      })().catch(error=>{console.error(error);process.exitCode=1;});
    """
    result = subprocess.run(
        ["node", "-e", program],
        cwd=tmp_path,
        env={
            **os.environ,
            "TEST_COMMENT": comment["with"]["script"],
            "TEST_RECEIPT": receipt["with"]["script"],
            "TEST_ROOT": str(ROOT),
            "TEST_DENIED": str(denied).lower(),
            "ISSUE_NUMBER": "99",
            "FOLLOWUP_ISSUE_NUMBER": "99",
        },
        check=True,
        capture_output=True,
        text=True,
    )
    permalink = None if denied else "https://github.com/test/test/pull/7#issuecomment-1"
    assert json.loads(result.stdout) == [permalink, 1, 99]


def _resolve_workflow_env(step_env: dict[str, object], outputs: dict[str, str]) -> dict[str, str]:
    resolved: dict[str, str] = {}
    for key, value in step_env.items():
        resolved[key] = re.sub(
            r"\$\{\{\s*steps\.([\w-]+)\.outputs\.([\w_]+)\s*\}\}",
            lambda match: outputs.get(f"{match.group(1)}.{match.group(2)}", ""),
            str(value),
        )
    return resolved


def _run_verify_to_new_pr_chain_and_disposition(
    tmp_path: Path,
    workflow_path: str,
    job_id: str,
    *,
    latest_report: str,
    pr_body: str,
    issue_body: str,
) -> dict[str, object]:
    by_name = _workflow_job_steps(workflow_path, job_id)
    if not (tmp_path / ".github").exists():
        (tmp_path / ".github").symlink_to(ROOT / ".github")

    trusted_bot = {"login": "github-actions[bot]", "id": 41898282, "type": "Bot"}
    comments = [
        {"body": "## PR Verification Report\nVerdict: FAIL", "user": trusted_bot},
        {"body": latest_report, "user": trusted_bot},
    ]
    outputs: dict[str, str] = {"check-merged.merged": "true"}

    collect_program = """
      const outputs = {};
      const context = {
        repo: {owner: 'test', repo: 'test'},
        payload: {
          pull_request: {
            number: 7,
            body: process.env.TEST_PR_BODY,
            title: 'Follow-up fix (#42)',
            labels: [],
          },
        },
      };
      const core = {
        info() {},
        warning() {},
        setOutput(k, v) { outputs[k] = String(v); },
        setFailed(message) { throw Error(message); },
      };
      const comments = JSON.parse(process.env.TEST_COMMENTS);
      const github = {
        rest: {
          issues: {
            listComments: 'comments',
            get: async () => ({
              data: {
                body: process.env.TEST_ISSUE_BODY,
                title: 'Original issue',
                labels: [{name: 'follow-up'}],
              },
            }),
          },
        },
        paginate: async (method) => (method === 'comments' ? comments : []),
      };
      (async () => {
        await new (Object.getPrototypeOf(async function() {}).constructor)(
          'require', 'github', 'core', 'context', process.env.TEST_SCRIPT
        )(require, github, core, context);
        console.log(JSON.stringify(outputs));
      })().catch((error) => { console.error(error); process.exit(1); });
    """
    collect_run = subprocess.run(
        ["node", "-e", collect_program],
        cwd=tmp_path,
        env={
            **os.environ,
            "TEST_COMMENTS": json.dumps(comments),
            "TEST_PR_BODY": pr_body,
            "TEST_ISSUE_BODY": issue_body,
            "TEST_SCRIPT": by_name["Collect verification and original issue data"]["with"][
                "script"
            ],
        },
        capture_output=True,
        text=True,
        check=True,
    )
    for key, value in json.loads(collect_run.stdout).items():
        outputs[f"collect.{key}"] = value

    gate = by_name["Validate terminal verifier artifact"]
    gate_output = tmp_path / "terminal_artifact_output"
    subprocess.run(
        [sys.executable, "-c", _heredoc(gate["run"], "python - <<'PY'\n", "PY")],
        cwd=tmp_path,
        env={
            **os.environ,
            "PYTHONPATH": str(ROOT),
            "GITHUB_OUTPUT": str(gate_output),
            "GITHUB_STEP_SUMMARY": str(tmp_path / "terminal_artifact_summary"),
        },
        capture_output=True,
        text=True,
        check=True,
    )
    for line in gate_output.read_text(encoding="utf-8").splitlines():
        key, value = line.split("=", 1)
        outputs[f"terminal-artifact.{key}"] = value

    chain_step = by_name["Check chain depth limit"]
    chain_check_ran = _eval_github_if(chain_step["if"], outputs)
    comments_created: list[dict[str, object]] = []
    labels_added: list[dict[str, object]] = []
    labels_removed: list[dict[str, object]] = []
    if chain_check_ran:
        chain_program = """
          const outputs = {};
          const commentsCreated = [];
          const labelsAdded = [];
          const labelsRemoved = [];
          const context = {
            repo: {owner: 'test', repo: 'test'},
            payload: {pull_request: {number: 7, title: 'Follow-up fix (#42)'}},
          };
          const core = {
            info() {},
            warning() {},
            setOutput(k, v) { outputs[k] = String(v); },
            setFailed(message) { throw Error(message); },
          };
          const github = {
            rest: {
              issues: {
                createComment: async (args) => {
                  commentsCreated.push({issue_number: args.issue_number, body: args.body});
                },
                addLabels: async (args) => {
                  labelsAdded.push({issue_number: args.issue_number, labels: args.labels});
                },
                removeLabel: async (args) => {
                  labelsRemoved.push({issue_number: args.issue_number, name: args.name});
                },
              },
            },
          };
          (async () => {
            await new (Object.getPrototypeOf(async function() {}).constructor)(
              'require', 'github', 'core', 'context', process.env.TEST_SCRIPT
            )(require, github, core, context);
            console.log(JSON.stringify({outputs, commentsCreated, labelsAdded, labelsRemoved}));
          })().catch((error) => { console.error(error); process.exit(1); });
        """
        chain_run = subprocess.run(
            ["node", "-e", chain_program],
            cwd=tmp_path,
            env={
                **os.environ,
                **_resolve_workflow_env(chain_step["env"], outputs),
                "TEST_SCRIPT": chain_step["with"]["script"],
            },
            capture_output=True,
            text=True,
            check=True,
        )
        chain_payload = json.loads(chain_run.stdout)
        for key, value in chain_payload["outputs"].items():
            outputs[f"chain-check.{key}"] = value
        comments_created = chain_payload["commentsCreated"]
        labels_added = chain_payload["labelsAdded"]
        labels_removed = chain_payload["labelsRemoved"]

    extract_step = by_name["Extract verdict via verdict_policy"]
    extract_verdict_ran = _eval_github_if(extract_step["if"], outputs)
    if extract_verdict_ran:
        extract_output = tmp_path / "extract_verdict_output"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.langchain.verdict_extract",
                "--summary-path",
                "verification_data.txt",
                "--policy",
                "worst",
                "--emit",
                "github",
            ],
            cwd=tmp_path,
            env={
                **os.environ,
                "PYTHONPATH": str(ROOT),
                "GITHUB_OUTPUT": str(extract_output),
            },
            capture_output=True,
            text=True,
            check=True,
        )
        for line in extract_output.read_text(encoding="utf-8").splitlines():
            key, value = line.split("=", 1)
            outputs[f"extract-verdict.{key}"] = value

    record_step = by_name["Record terminal disposition"]
    record_condition = record_step["if"].replace("always()", "True")
    assert _eval_github_if(record_condition, outputs) is True
    record_program = """
      const summary = {
        addHeading() { return this; },
        addRaw() { return this; },
        async write() {},
      };
      const core = {info() {}, warning() {}, setOutput() {}, summary};
      const context = {
        repo: {owner: 'test', repo: 'test'},
        workflow: 'Create New PR from Verification',
        runId: 321,
        runAttempt: 1,
        actor: 'github-actions[bot]',
        payload: {pull_request: {number: 7, title: 'Follow-up fix (#42)'}},
      };
      (async () => {
        await new (Object.getPrototypeOf(async function() {}).constructor)(
          'require', 'core', 'context', process.env.TEST_SCRIPT
        )(require, core, context);
      })().catch((error) => { console.error(error); process.exit(1); });
    """
    subprocess.run(
        ["node", "-e", record_program],
        cwd=tmp_path,
        env={
            **os.environ,
            **_resolve_workflow_env(record_step["env"], outputs),
            "TEST_SCRIPT": record_step["with"]["script"],
        },
        capture_output=True,
        text=True,
        check=True,
    )

    disposition_record = json.loads(
        (tmp_path / "agent-metrics/verifier-terminal-disposition.ndjson")
        .read_text(encoding="utf-8")
        .splitlines()[0]
    )
    ledger_record = json.loads(
        (tmp_path / "agent-metrics/verifier-followup-ledger.ndjson")
        .read_text(encoding="utf-8")
        .splitlines()[0]
    )
    return {
        "outputs": outputs,
        "chain_check_ran": chain_check_ran,
        "extract_verdict_ran": extract_verdict_ran,
        "comments_created": comments_created,
        "labels_added": labels_added,
        "labels_removed": labels_removed,
        "disposition_record": disposition_record,
        "ledger_record": ledger_record,
    }


@pytest.mark.parametrize("workflow_path,job_id", _DEPTH_BLOCKED_HANDLERS)
@pytest.mark.parametrize(
    "latest_report",
    [
        "## PR Verification Report\nVerdict: PASS",
        (
            "## Provider Comparison Report\n\n"
            "| Provider | Model | Verdict | Confidence |\n"
            "| --- | --- | --- | --- |\n"
            "| openai | gpt-5.2 | PASS | 90% |\n"
            "| anthropic | claude | PASS | 88% |"
        ),
    ],
    ids=["headline-pass", "comparison-pass"],
)
@_needs_node
def test_depth_two_terminal_pass_skips_chain_check_and_depth_limit_disposition(
    tmp_path: Path, workflow_path: str, job_id: str, latest_report: str
) -> None:
    trace = _run_verify_to_new_pr_chain_and_disposition(
        tmp_path,
        workflow_path,
        job_id,
        latest_report=latest_report,
        pr_body="Closes #42\n<!-- follow-up-depth: 2 -->",
        issue_body="<!-- follow-up-depth: 2 -->\nOriginal follow-up issue",
    )
    outputs = trace["outputs"]
    assert isinstance(outputs, dict)
    assert outputs["collect.chain_depth"] == "2"
    assert outputs["collect.original_issue_number"] == "42"
    assert outputs["terminal-artifact.terminal"] == "true"
    assert outputs["terminal-artifact.verdict"] == "PASS"
    assert outputs["terminal-artifact.followup_eligible"] == "false"

    assert trace["chain_check_ran"] is False
    assert outputs.get("chain-check.exceeded", "") != "true"
    assert trace["comments_created"] == []
    assert trace["labels_added"] == []
    assert trace["labels_removed"] == []

    disposition = trace["disposition_record"]
    ledger = trace["ledger_record"]
    assert isinstance(disposition, dict)
    assert isinstance(ledger, dict)
    assert disposition["disposition"] == "no-follow-up-created"
    assert disposition["needs_human"] is False
    assert ledger["needs_human"] is False
    assert ledger["followup_policy"]["action"] == "skip-follow-up"
    assert ledger["followup_policy"]["depth_limit_exceeded"] is False


@pytest.mark.parametrize("workflow_path,job_id", _DEPTH_BLOCKED_HANDLERS)
@_needs_node
def test_depth_two_terminal_fail_runs_chain_check_and_records_depth_limit(
    tmp_path: Path, workflow_path: str, job_id: str
) -> None:
    trace = _run_verify_to_new_pr_chain_and_disposition(
        tmp_path,
        workflow_path,
        job_id,
        latest_report="## PR Verification Report\nVerdict: FAIL\n### Concerns\n- Missing fix",
        pr_body="Closes #42\n<!-- follow-up-depth: 2 -->",
        issue_body="<!-- follow-up-depth: 2 -->\nOriginal follow-up issue",
    )
    outputs = trace["outputs"]
    assert isinstance(outputs, dict)
    assert outputs["collect.chain_depth"] == "2"
    assert outputs["terminal-artifact.terminal"] == "true"
    assert outputs["terminal-artifact.verdict"] == "FAIL"
    assert outputs["terminal-artifact.followup_eligible"] == "true"

    assert trace["chain_check_ran"] is True
    assert trace["extract_verdict_ran"] is False
    assert outputs["chain-check.exceeded"] == "true"
    assert len(trace["comments_created"]) == 1
    assert "Follow-up chain depth limit reached" in str(trace["comments_created"][0]["body"])
    assert trace["labels_added"] == [
        {"issue_number": 7, "labels": ["needs-human"]},
        {"issue_number": 42, "labels": ["needs-human"]},
    ]
    assert trace["labels_removed"] == [{"issue_number": 7, "name": "verify:create-new-pr"}]

    disposition = trace["disposition_record"]
    ledger = trace["ledger_record"]
    assert isinstance(disposition, dict)
    assert isinstance(ledger, dict)
    assert disposition["disposition"] == "needs-human-depth-limit"
    assert disposition["needs_human"] is True
    assert ledger["needs_human"] is True
    assert ledger["followup_policy"]["action"] == "needs-human"
    assert ledger["followup_policy"]["depth_limit_exceeded"] is True
