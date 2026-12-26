from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

WORKFLOWS_DIR = Path(".github/workflows")
ISSUE_OPTIMIZER = WORKFLOWS_DIR / "agents-issue-optimizer.yml"
VERIFIER = WORKFLOWS_DIR / "reusable-agents-verifier.yml"
VERIFY_TO_ISSUE = WORKFLOWS_DIR / "agents-verify-to-issue-v2.yml"
REUSABLE_CODEX_RUN = WORKFLOWS_DIR / "reusable-codex-run.yml"
CODEX_AUTH_HEALTH = WORKFLOWS_DIR / "health-46-codex-auth-check.yml"
REUSABLE_CLAUDE_RUN = WORKFLOWS_DIR / "reusable-claude-run.yml"
REFERENCE_PACK_ACTION = Path(".github/actions/agent-reference-packs/action.yml")
REFERENCE_PACK_RUNNER_USES = "./.workflows-lib/.github/actions/agent-reference-packs"
REFERENCE_PACK_FIXTURES = Path("tests/workflows/fixtures/reference_packs")
MIN_CODEX_CLI_BY_RUN_MODEL = {
    "gpt-6.1-sol": (0, 160, 0),
    "gpt-6.1-terra": (0, 160, 0),
    "gpt-6.2-sol": (0, 169, 0),
    # gpt-6.2-astra: the previous hosted runner pin (0.169.0), the floor recorded for gpt-6.2-sol from
    # the same 2026-11-18 table release; not a measured lower bound.
    "gpt-6.2-astra": (0, 169, 0),
    "gpt-6.3-astra": (0, 177, 1),
    "gpt-6-astra": (0, 153, 2),
    "gpt-6-luna": (0, 160, 0),
    "gpt-5.6-sol": (0, 153, 2),
    "gpt-5.6-terra": (0, 144, 1),
    "gpt-5.5": (0, 125, 0),
}
ACTIONS_CACHE_V6_REF = "actions/cache@55cc8345863c7cc4c66a329aec7e433d2d1c52a9"
LLM_REGISTRY_MODULE = "tools/llm_registry.py"
LLM_CONFIG_PATHS = (Path("config/llm_slots.json"), Path("config/model_registry.json"))
LANGCHAIN_ENTRYPOINT_DIR = "scripts/langchain"
VERIFY_TO_NEW_PR = WORKFLOWS_DIR / "agents-verify-to-new-pr.yml"
CONSUMER_WORKFLOWS_DIR = Path("templates/consumer-repo/.github/workflows")
CONSUMER_VERIFY_TO_NEW_PR = CONSUMER_WORKFLOWS_DIR / "agents-verify-to-new-pr.yml"
CONSUMER_ISSUE_OPTIMIZER = CONSUMER_WORKFLOWS_DIR / "agents-issue-optimizer.yml"
CONSUMER_PR_EVENT_HUB = CONSUMER_WORKFLOWS_DIR / "agents-80-pr-event-hub.yml"
LLM_CLIENT_WORKFLOW_DIRS = (WORKFLOWS_DIR, CONSUMER_WORKFLOWS_DIR)
KNOWN_LLM_CLIENT_WORKFLOWS = (
    VERIFIER,
    VERIFY_TO_ISSUE,
    VERIFY_TO_NEW_PR,
    CONSUMER_VERIFY_TO_NEW_PR,
    CONSUMER_ISSUE_OPTIMIZER,
    CONSUMER_PR_EVENT_HUB,
)


def _load_text(path: Path) -> str:
    assert path.exists(), f"Workflow {path.name} must exist"
    return path.read_text(encoding="utf-8")


def _load_workflow(path: Path) -> dict:
    return yaml.safe_load(_load_text(path))


def _parse_version_tuple(value: str) -> tuple[int, int, int]:
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", value)
    assert match, f"Could not parse semantic version from: {value!r}"
    return tuple(int(part) for part in match.groups())


def _workflow_call_inputs(workflow: dict) -> dict:
    on_block = workflow.get("on") or workflow.get(True)
    return on_block["workflow_call"]["inputs"]


def _resolve_codex_fallback_models(resolve_step: dict, inputs: dict) -> list[str]:
    fallback_value = resolve_step["env"]["FALLBACK_CODEX_MODELS"]
    input_expression = "${{ inputs.codex_fallback_models }}"
    if fallback_value == input_expression:
        fallback_value = inputs["codex_fallback_models"]["default"]
    return fallback_value.split()


def _codex_run_model_candidates(resolve_step: dict, inputs: dict) -> list[str]:
    default_model = resolve_step["env"]["DEFAULT_CODEX_MODEL"]
    fallback_models = _resolve_codex_fallback_models(resolve_step, inputs)
    return [default_model, *fallback_models]


def _assert_pinned_install(text: str, expected: str, name: str, minimum: int = 1) -> None:
    count = text.count(expected)
    assert (
        count >= minimum
    ), f"{name} must include `{expected}` at least {minimum} time(s); found {count}."


def _assert_no_floating_langchain(text: str, name: str) -> None:
    # Match lines that do `pip install ... langchain*` without -r (requirements file).
    # Lines using `pip install -r <file>` are safe even if the requirements
    # file itself is named with "langchain" in the path.
    pattern = re.compile(
        r"^[^#]*\bpip\s+install\b(?!.*\s+-r\s).*\blangchain[\w-]*",
        re.IGNORECASE | re.MULTILINE,
    )
    match = pattern.search(text)
    assert match is None, f"{name} contains floating langchain install: `{match.group(0).strip()}`"


def _iter_steps(workflow: dict) -> list[dict]:
    steps: list[dict] = []
    for job in (workflow.get("jobs") or {}).values():
        job_steps = job.get("steps") or []
        if isinstance(job_steps, list):
            steps.extend(step for step in job_steps if isinstance(step, dict))
    return steps


def _sparse_checkout_paths(step: dict) -> list[str]:
    raw = str((step.get("with") or {}).get("sparse-checkout", ""))
    return [line.strip() for line in raw.splitlines() if line.strip()]


def _workflows_library_checkout_steps(workflow: dict) -> list[dict]:
    steps = []
    for step in _iter_steps(workflow):
        with_block = step.get("with") or {}
        if with_block.get("repository") == "stranske/Workflows" and "sparse-checkout" in with_block:
            steps.append(step)
    return steps


def _discover_llm_client_workflows() -> list[Path]:
    """Workflows that vendor `tools` and then run the LangChain client from it.

    Discovery rather than an explicit list: any future workflow that vendors the
    client inherits the config-vendoring requirement automatically. The consumer
    template directory is scanned too, because those workflows are synced into
    the consumer repos and vendor the same client from the same remote tree.
    """
    candidates: list[Path] = []
    for directory in LLM_CLIENT_WORKFLOW_DIRS:
        candidates.extend(sorted(directory.glob("*.yml")))
        candidates.extend(sorted(directory.glob("*.yaml")))

    matches = []
    for path in candidates:
        text = path.read_text(encoding="utf-8")
        if LANGCHAIN_ENTRYPOINT_DIR not in text:
            continue
        workflow = yaml.safe_load(text)
        if not isinstance(workflow, dict):
            continue
        if any(
            "tools" in _sparse_checkout_paths(step)
            for step in _workflows_library_checkout_steps(workflow)
        ):
            matches.append(path)
    return matches


def _find_step_by_name(workflow: dict, step_name: str) -> dict:
    for step in _iter_steps(workflow):
        if step.get("name") == step_name:
            return step
    raise AssertionError(f"Missing workflow step: {step_name}")


def _reference_pack_action_script() -> str:
    action = _load_workflow(REFERENCE_PACK_ACTION)
    step = _find_step_by_name(
        {"jobs": {"action": {"steps": action["runs"]["steps"]}}},
        "Validate and materialize reference packs",
    )
    return str(step.get("run", ""))


def _assert_pip_cache(workflow: dict, hash_path: str, name: str) -> None:
    expected_hash = f"hashFiles('{hash_path}')"
    expected_hash_alt = f'hashFiles("{hash_path}")'
    for step in _iter_steps(workflow):
        if step.get("uses") != ACTIONS_CACHE_V6_REF:
            continue
        with_block = step.get("with") or {}
        key = str(with_block.get("key", ""))
        if (expected_hash in key or expected_hash_alt in key) and "python-version" in key:
            return
    raise AssertionError(
        f"{name} must include {ACTIONS_CACHE_V6_REF} step with key using python-version and hashFiles('{hash_path}')."
    )


def _materialize_reference_pack_directories(
    workspace: Path,
    checkout_plan: list[dict],
    fixture_repo_root: Path,
) -> None:
    for entry in checkout_plan:
        pack_name = entry["name"]
        checkout_path = workspace / entry["checkout_path"]
        source_root = fixture_repo_root / pack_name
        assert source_root.exists(), f"Fixture source missing for pack: {pack_name}"
        checkout_path.mkdir(parents=True, exist_ok=True)

        for rel_path in entry["paths"]:
            source = source_root / rel_path
            destination = checkout_path / rel_path
            if source.is_dir():
                shutil.copytree(source, destination, dirs_exist_ok=True)
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)


def _render_prompt_with_assemble_step(
    tmp_path: Path,
    workflow: dict,
    *,
    base_prompt_text: str,
    appendix: str = "",
    mode: str = "autofix",
    pr_number: str = "",
    orchestrator_skill_summary_path: str = "",
    agents_text: str | None = None,
) -> str:
    assemble_step = _find_step_by_name(workflow, "Assemble prompt")
    run_script = str(assemble_step.get("run", ""))
    base_prompt = tmp_path / "base_prompt.md"
    base_prompt.write_text(base_prompt_text, encoding="utf-8")
    if agents_text is not None:
        (tmp_path / "AGENTS.md").write_text(agents_text, encoding="utf-8")
    github_output = tmp_path / "github_output.txt"
    github_output.write_text("", encoding="utf-8")

    env = os.environ.copy()
    env.update(
        {
            "BASE_PROMPT": str(base_prompt),
            "APPENDIX": appendix,
            "PR_NUMBER": pr_number,
            "MODE": mode,
            "GITHUB_OUTPUT": str(github_output),
            "GITHUB_WORKSPACE": str(Path.cwd()),
            "ORCHESTRATOR_SKILL_SUMMARY_PATH": orchestrator_skill_summary_path,
        }
    )

    result = subprocess.run(
        ["bash", "-c", run_script],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0, result.stderr

    output_file = None
    for line in github_output.read_text(encoding="utf-8").splitlines():
        if line.startswith("file="):
            output_file = line.split("=", 1)[1].strip()
            break
    assert output_file, "Assemble prompt step must write file=<path> to GITHUB_OUTPUT"

    return (tmp_path / output_file).read_text(encoding="utf-8")


def test_agents_issue_optimizer_llm_install_is_pinned() -> None:
    text = _load_text(ISSUE_OPTIMIZER)
    _assert_pinned_install(
        text,
        "python -m pip install -r tools/requirements-llm.txt",
        ISSUE_OPTIMIZER.name,
    )
    _assert_no_floating_langchain(text, ISSUE_OPTIMIZER.name)


def test_reusable_agents_verifier_llm_install_is_pinned_for_modes() -> None:
    text = _load_text(VERIFIER)
    _assert_pinned_install(
        text,
        "pip install -r .workflows-lib/tools/requirements-llm.txt",
        VERIFIER.name,
        minimum=2,
    )
    _assert_no_floating_langchain(text, VERIFIER.name)


def test_reusable_agents_verifier_pip_cache_is_configured() -> None:
    workflow = _load_workflow(VERIFIER)
    _assert_pip_cache(workflow, ".workflows-lib/tools/requirements-llm.txt", VERIFIER.name)


def test_llm_client_workflow_discovery_covers_the_known_verifier_surfaces() -> None:
    discovered = set(_discover_llm_client_workflows())
    missing = [path.as_posix() for path in KNOWN_LLM_CLIENT_WORKFLOWS if path not in discovered]
    assert not missing, (
        f"Discovery no longer sees {missing}; the config-vendoring guard below would "
        "silently stop covering them."
    )


@pytest.mark.parametrize(
    "workflow_path", _discover_llm_client_workflows(), ids=lambda path: path.as_posix()
)
def test_llm_workflows_vendor_the_model_registry_config(workflow_path: Path) -> None:
    workflow = _load_workflow(workflow_path)
    checkouts = _workflows_library_checkout_steps(workflow)
    assert checkouts, f"{workflow_path.as_posix()} must sparse-checkout stranske/Workflows"

    vendors_tools = False
    for step in checkouts:
        paths = _sparse_checkout_paths(step)
        if "tools" not in paths:
            continue
        vendors_tools = True
        missing = [entry for entry in ("config",) if entry not in paths]
        assert not missing, (
            f"{workflow_path.as_posix()} vendors `tools` but not {missing}; "
            f"{LLM_REGISTRY_MODULE} resolves {', '.join(str(p) for p in LLM_CONFIG_PATHS)} "
            "relative to the vendored tree, so every judge slot resolves to no model and "
            'compare mode reports "available families: none".'
        )

    assert vendors_tools, f"{workflow_path.as_posix()} must vendor `tools` for the LLM client"


def test_bundled_llm_config_resolves_two_cross_family_judges(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slots_path, registry_path = LLM_CONFIG_PATHS
    for config_path in LLM_CONFIG_PATHS:
        assert config_path.is_file(), f"Vendored LLM config {config_path} must exist"

    from tools import llm_registry
    from tools.llm_registry import load_slot_config

    # Pin resolution to the bundled files so an ambient override cannot make this pass.
    monkeypatch.delenv(llm_registry.ENV_SLOT_CONFIG, raising=False)
    monkeypatch.delenv(llm_registry.ENV_MODEL_REGISTRY_CONFIG, raising=False)
    monkeypatch.setattr(llm_registry, "DEFAULT_SLOT_CONFIG_PATH", slots_path.resolve())
    monkeypatch.setattr(llm_registry, "DEFAULT_MODEL_REGISTRY_CONFIG_PATH", registry_path.resolve())

    families = {slot.provider for slot in load_slot_config() if slot.model}
    assert len(families) >= 2, (
        "Compare mode needs two cross-family judges; the bundled config resolved "
        f"models for {sorted(families) or 'no provider'}."
    )


def test_reusable_codex_run_persists_refreshed_auth_bundle_with_app_token() -> None:
    workflow = _load_workflow(REUSABLE_CODEX_RUN)
    step = _find_step_by_name(workflow, "Persist refreshed Codex auth secret")

    assert step.get("id") == "persist_codex_auth"
    assert "steps.codex_auth.outcome == 'success'" in str(step.get("if", ""))
    assert step.get("continue-on-error") is True

    env = step.get("env") or {}
    assert env.get("GH_TOKEN") == "${{ steps.run_base.outputs.push_token }}"
    assert env.get("INITIAL_AUTH_SHA") == "${{ steps.codex_auth.outputs.auth_sha }}"

    run_script = str(step.get("run", ""))
    required_snippets = [
        'echo "reason=no-app-token" >> "$GITHUB_OUTPUT"',
        'echo "reason=missing-auth-file" >> "$GITHUB_OUTPUT"',
        'echo "reason=invalid-refreshed-auth" >> "$GITHUB_OUTPUT"',
        'auth.get("tokens", {}).get("access_token", "")',
        'raise ValueError("access token is expired")',
        'echo "reason=unchanged" >> "$GITHUB_OUTPUT"',
        'gh secret set CODEX_AUTH_JSON --repo "$GITHUB_REPOSITORY" < "$source_auth"',
        'echo "reason=updated" >> "$GITHUB_OUTPUT"',
    ]
    missing = [snippet for snippet in required_snippets if snippet not in run_script]
    assert not missing, f"Persist step missing required snippets: {missing}"


def test_codex_auth_health_fails_when_secret_is_unusable() -> None:
    workflow = _load_workflow(CODEX_AUTH_HEALTH)
    check_step = _find_step_by_name(workflow, "Check token expiration")
    plan_step = _find_step_by_name(workflow, "Plan auth alert transition")
    issue_step = _find_step_by_name(workflow, "Create or update auth alert issue")
    step = _find_step_by_name(workflow, "Fail on unusable auth")

    assert "if" not in check_step, "Auth health must run even when a warning issue exists"
    plan_condition = str(plan_step.get("if", ""))
    issue_condition = str(issue_step.get("if", ""))
    assert "steps.existing.outputs.result != 'true'" not in plan_condition
    assert "steps.existing.outputs.result != 'true'" not in issue_condition
    for status in ("expiring-soon", "expired", "missing", "invalid", "error"):
        assert f"'{status}'" in plan_condition
        assert f"'{status}'" in issue_condition

    assert str(step.get("if", "")) == "always()"
    run_script = str(step.get("run", ""))
    for status in ("missing", "invalid", "error"):
        assert status in run_script

    assert "Codex workflows cannot authenticate" in run_script
    assert "exit 1" in run_script


def test_reusable_codex_run_prefers_latest_sol_high_with_non_codex_fallback() -> None:
    workflow = _load_workflow(REUSABLE_CODEX_RUN)
    inputs = _workflow_call_inputs(workflow)
    resolve_step = _find_step_by_name(workflow, "Resolve Codex run model")
    run_step = _find_step_by_name(workflow, "Run Codex")

    assert inputs["codex_model"]["default"] == "gpt-6.2-sol"
    assert inputs["codex_reasoning_effort"]["default"] == "high"
    assert inputs["codex_cli_version"]["default"] == "0.177.1"
    assert resolve_step.get("id") == "codex_model"
    assert resolve_step["env"]["DEFAULT_CODEX_MODEL"] == "gpt-6.2-sol"
    assert inputs["codex_fallback_models"]["default"] == "gpt-6.1-terra"
    assert resolve_step["env"]["FALLBACK_CODEX_MODELS"] == "${{ inputs.codex_fallback_models }}"
    assert "fallback-unsupported-chatgpt-codex-model" in resolve_step["run"]
    assert "*-codex*" in resolve_step["run"]
    assert 'printf \'%s\\n\' "$model" "${fallback_models[@]}"' in resolve_step["run"]
    assert 'printf \'%s\\n\' "$DEFAULT_CODEX_MODEL" "${fallback_models[@]}"' in resolve_step["run"]
    assert "awk 'NF && !seen[$0]++" in resolve_step["run"]
    assert "gpt-5.3-codex" not in resolve_step["run"]

    assert "CODEX_MODEL_CANDIDATES" in run_step["env"]
    assert 'for codex_model in "${codex_models[@]}"; do' in run_step["run"]
    assert '--model "$codex_model"' in run_step["run"]
    assert 'REASONING_EFFORT="${REASONING_EFFORT:-high}"' in run_step["run"]
    assert '-c "model_reasoning_effort=\\"$REASONING_EFFORT\\""' in run_step["run"]
    assert "runtime-fallback-model-unavailable" in run_step["run"]


def _codex_fallback_helpers() -> str:
    run_script = _find_step_by_name(_load_workflow(REUSABLE_CODEX_RUN), "Run Codex")["run"]
    start = run_script.index('unavailable_model_re="model')
    verdict = run_script.index("model_fallback_verdict() {", start)
    return run_script[start : run_script.index("\n}\n", verdict) + 2]


def _run_fallback_helpers(command: str, cwd: Path, tmp_path: Path) -> str:
    result = subprocess.run(
        ["bash", "-c", "set -euo pipefail\n" + _codex_fallback_helpers() + "\n" + command],
        cwd=cwd,
        env={**os.environ, "RUNNER_TEMP": str(tmp_path), "GIT_CEILING_DIRECTORIES": str(tmp_path)},
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def _git_checkout(tmp_path: Path) -> Path:
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(tmp_path)}

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.email", "runner@example.invalid")
    git("config", "user.name", "runner")
    (repo / ".gitignore").write_text("build/\n", encoding="utf-8")
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    git("add", ".gitignore", "a.txt")
    git("commit", "-qm", "base")
    return repo


REFUSED_SESSION = (
    '{"type":"thread.started","thread_id":"t-1"}\n'
    '{"type":"turn.started"}\n'
    '{"type":"error","message":"The \'gpt-x\' model is not supported when using Codex '
    'with a ChatGPT account."}\n'
    '{"type":"turn.failed","error":{"message":"The \'gpt-x\' model is not supported."}}\n'
)
WORK_THEN_MATCHING_TEXT = (
    '{"type":"thread.started","thread_id":"t-1"}\n'
    '{"type":"turn.started"}\n'
    '{"type":"item.started","item":{"id":"item_1","type":"command_execution",'
    '"command":"mkdir -p build && echo out > build/out.txt","status":"in_progress"}}\n'
    '{"type":"item.completed","item":{"id":"item_2","type":"agent_message",'
    '"text":"The model gpt-x is not available in this registry."}}\n'
    '{"type":"turn.failed","error":{"message":"stream disconnected"}}\n'
)


def test_codex_model_fallback_reruns_only_on_a_refusal_before_agent_work() -> None:
    # The unavailable-model pattern also matches text the agent read or printed, so the next
    # model may rerun the prompt only on evidence that the model was refused before any work.
    run_script = _find_step_by_name(_load_workflow(REUSABLE_CODEX_RUN), "Run Codex")["run"]
    snapshot_at = run_script.index('attempt_workspace="$(workspace_snapshot)"')
    assert snapshot_at < run_script.index('"${cmd[@]}" "$prompt_content"')
    retry = run_script[run_script.index('if [ "$attempt" -lt "$model_count" ]; then') :]
    retry = retry[: retry.index("\ndone\n")]
    assert 'model_fallback_verdict "$attempt_session" "$attempt_workspace"' in retry
    assert retry.count("continue") == 1
    assert retry.index('[ "$fallback_verdict" = "allowed" ]') < retry.index("continue")
    assert 'grep -Eiq "$unavailable_model_re" "$attempt_session"' not in run_script


@pytest.mark.parametrize(
    ("session", "agent_file", "verdict"),
    [
        (REFUSED_SESSION, None, "allowed"),
        (
            REFUSED_SESSION + '{"type":"item.completed","item":{"id":"item_0","type":"error",'
            '"message":"model gpt-x is unavailable"}}\n',
            None,
            "allowed",
        ),
        ("ERROR: model gpt-x is not supported\n", None, "allowed"),
        # The reviewer's case: real work, an ignored file, so the checkout looks unchanged.
        (WORK_THEN_MATCHING_TEXT, "build/out.txt", "agent work had already started"),
        (
            '{"type":"item.completed","item":{"id":"item_1","type":"reasoning","text":"plan"}}\n'
            + REFUSED_SESSION,
            None,
            "agent work had already started",
        ),
        (REFUSED_SESSION, "a.txt", "the checkout changed or could not be compared"),
        ('{"type":"turn.failed","error":{"message":"stream disconnected"}}\n', None, "no-refusal"),
    ],
)
def test_codex_fallback_verdict_needs_a_refusal_before_agent_work(
    tmp_path: Path, session: str, agent_file: str | None, verdict: str
) -> None:
    repo = _git_checkout(tmp_path)
    before = _run_fallback_helpers("workspace_snapshot", repo, tmp_path)
    if agent_file is not None:
        target = repo / agent_file
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("written by the agent\n", encoding="utf-8")
    (repo / "codex-session-attempt-1.jsonl").write_text(session, encoding="utf-8")
    got = _run_fallback_helpers(
        f'model_fallback_verdict codex-session-attempt-1.jsonl "{before}"', repo, tmp_path
    )
    assert got.strip() == verdict


def test_codex_fallback_verdict_refuses_an_unreadable_session_or_checkout(tmp_path: Path) -> None:
    repo = _git_checkout(tmp_path)
    (repo / "s.jsonl").write_text(REFUSED_SESSION, encoding="utf-8")
    assert _run_fallback_helpers("model_fallback_verdict s.jsonl unmeasured", repo, tmp_path) == (
        "the checkout changed or could not be compared\n"
    )
    assert _run_fallback_helpers("model_fallback_verdict missing.jsonl x", repo, tmp_path) == (
        "no-refusal\n"
    )


FAKE_CODEX = """#!/usr/bin/env bash
# Stands in for `codex exec`: logs the model and whether the sandbox network retry is on, then
# replays the scenario file for that run, writes an ignored or a tracked file if asked, and
# exits as told.
model=""; net=no; prev=""
for arg in "$@"; do
  [ "$prev" = "--model" ] && model="$arg"
  [ "$arg" = "sandbox_workspace_write.network_access=true" ] && net=yes
  prev="$arg"
done
echo "$model $net" >> "$FAKE_CODEX_DIR/calls.log"
run="$model"; [ "$net" = yes ] && run="$model-network"
cat "$FAKE_CODEX_DIR/$run.out" 2>/dev/null || true
if [ -f "$FAKE_CODEX_DIR/$run.ignored" ]; then mkdir -p build && echo work > build/out.txt; fi
if [ -f "$FAKE_CODEX_DIR/$run.tracked" ]; then echo edit >> a.txt; fi
exit "$(cat "$FAKE_CODEX_DIR/$run.exit" 2>/dev/null || echo 0)"
"""
BWRAP_LINE = "bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted\n"
REASONING_ITEM = (
    '{"type":"item.completed","item":{"id":"item_0","type":"reasoning","text":"Run the tests."}}\n'
)
FAILED_COMMAND_ITEM = (
    '{"type":"item.completed","item":{"id":"item_1","type":"command_execution",'
    '"command":"pytest -q","aggregated_output":"","exit_code":1,"status":"failed"}}\n'
)


def _run_codex_attempt_loop(tmp_path: Path, runs: dict[str, tuple[str, int, str]]) -> list[str]:
    """Run the workflow's attempt loop over models a and b; return the fake codex calls."""
    run_script = _find_step_by_name(_load_workflow(REUSABLE_CODEX_RUN), "Run Codex")["run"]
    start = run_script.index('unavailable_model_re="model')
    loop = run_script.index("\nattempt=0\n", start)
    body = run_script[start : run_script.index("\ndone\n", loop) + len("\ndone\n")]
    repo = _git_checkout(tmp_path)
    fake = tmp_path / "fake"
    (fake / "bin").mkdir(parents=True)
    (fake / "bin" / "codex").write_text(FAKE_CODEX, encoding="utf-8")
    (fake / "bin" / "codex").chmod(0o755)
    for run, (out, code, writes) in runs.items():
        (fake / f"{run}.out").write_text(out, encoding="utf-8")
        (fake / f"{run}.exit").write_text(str(code), encoding="utf-8")
        if writes:
            (fake / f"{run}.{writes}").write_text("", encoding="utf-8")
    prelude = """set -euo pipefail
SESSION_JSONL=codex-session.jsonl
OUTPUT_FILE=codex-output.md
SANDBOX=workspace-write
SANDBOX_STARTUP_FAILURE_RE='^bwrap: '
REASONING_EFFORT=high
EXTRA_ARGS=()
prompt_content=prompt
codex_models=(model-a model-b)
model_count=2
selected_reason=input
selected_model=""
CODEX_EXIT=1
: > "$SESSION_JSONL"
"""
    subprocess.run(
        ["bash", "-c", prelude + body],
        cwd=repo,
        env={
            **os.environ,
            "PATH": f"{fake / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "FAKE_CODEX_DIR": str(fake),
            "GITHUB_OUTPUT": str(tmp_path / "github-output"),
            "RUNNER_TEMP": str(tmp_path),
            "GIT_CEILING_DIRECTORIES": str(tmp_path),
        },
        capture_output=True,
        text=True,
        check=True,
    )
    return (fake / "calls.log").read_text(encoding="utf-8").splitlines()


def test_codex_loop_falls_back_after_a_refusal_with_no_work(tmp_path: Path) -> None:
    # Control: the loop does reach the next model when the first is refused before any work,
    # so the refusals below are the guard, not a harness that can never fall back.
    calls = _run_codex_attempt_loop(
        tmp_path, {"model-a": (REFUSED_SESSION, 1, ""), "model-b": ("", 0, "")}
    )
    assert calls == ["model-a no", "model-b no"]


def test_codex_loop_retries_a_real_sandbox_startup_failure(tmp_path: Path) -> None:
    # A real startup failure (#3438): the model reasoned and tried a command that died before
    # it ran, and codex exited 0. The checkout is unchanged, so the network retry still runs.
    calls = _run_codex_attempt_loop(
        tmp_path,
        {
            "model-a": (REASONING_ITEM + FAILED_COMMAND_ITEM + BWRAP_LINE, 0, ""),
            "model-a-network": ("", 0, ""),
            "model-b": ("", 0, ""),
        },
    )
    assert calls == ["model-a no", "model-a yes"]


def test_codex_loop_does_not_retry_the_sandbox_after_a_checkout_change(tmp_path: Path) -> None:
    # A run that changed the checkout and then reported a sandbox failure is not rerun.
    calls = _run_codex_attempt_loop(
        tmp_path,
        {
            "model-a": (FAILED_COMMAND_ITEM + BWRAP_LINE, 0, "tracked"),
            "model-a-network": ("", 0, ""),
            "model-b": ("", 0, ""),
        },
    )
    assert calls == ["model-a no"]


def test_codex_loop_keeps_work_seen_before_a_sandbox_retry(tmp_path: Path) -> None:
    # The sandbox network retry overwrites the attempt's session. The first run's items show
    # the model ran, so a refusal reported by the retry must not start the next model.
    calls = _run_codex_attempt_loop(
        tmp_path,
        {
            "model-a": (REASONING_ITEM + FAILED_COMMAND_ITEM + BWRAP_LINE, 0, ""),
            "model-a-network": (REFUSED_SESSION, 1, ""),
            "model-b": ("", 0, ""),
        },
    )
    assert calls == ["model-a no", "model-a yes"]


def test_codex_loop_falls_back_after_a_sandbox_retry_with_no_work(tmp_path: Path) -> None:
    calls = _run_codex_attempt_loop(
        tmp_path,
        {
            "model-a": (BWRAP_LINE, 0, ""),
            "model-a-network": (REFUSED_SESSION, 1, ""),
            "model-b": ("", 0, ""),
        },
    )
    assert calls == ["model-a no", "model-a yes", "model-b no"]


def test_codex_workspace_snapshot_sees_agent_work_but_not_runner_files(tmp_path: Path) -> None:
    repo = _git_checkout(tmp_path)

    def snapshot(cwd: Path) -> str:
        return _run_fallback_helpers("workspace_snapshot", cwd, tmp_path)

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)

    base = snapshot(repo)
    assert base not in ("", "unmeasured")
    (repo / "codex-output.md").write_text("reply", encoding="utf-8")
    (repo / "codex-session-attempt-1.jsonl").write_text("{}\n", encoding="utf-8")
    assert snapshot(repo) == base
    (repo / "a.txt").write_text("edited\n", encoding="utf-8")
    assert snapshot(repo) != base
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    assert snapshot(repo) == base
    (repo / "new.py").write_text("x = 1\n", encoding="utf-8")
    assert snapshot(repo) != base
    (repo / "new.py").unlink()
    git("commit", "--allow-empty", "-qm", "agent commit")
    assert snapshot(repo) != base
    plain = tmp_path / "plain"
    plain.mkdir()
    assert snapshot(plain) == "unmeasured"


@pytest.mark.parametrize(
    ("requested_effort", "expected_effort"),
    [("", "high"), ("xhigh", "xhigh"), ("max", "max")],
)
def test_reusable_codex_run_accepts_old_registry_empty_effort_and_manual_escalation(
    requested_effort: str, expected_effort: str
) -> None:
    workflow = _load_workflow(REUSABLE_CODEX_RUN)
    run_script = _find_step_by_name(workflow, "Run Codex")["run"]
    start = run_script.index('REASONING_EFFORT="${REASONING_EFFORT:-high}"')
    end = run_script.index("esac", start) + len("esac")
    result = subprocess.run(
        ["bash", "-c", run_script[start:end] + '\nprintf "%s" "$REASONING_EFFORT"'],
        env={**os.environ, "REASONING_EFFORT": requested_effort},
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout == expected_effort


def test_reusable_codex_run_model_cli_compatibility_contract() -> None:
    workflow = _load_workflow(REUSABLE_CODEX_RUN)
    inputs = _workflow_call_inputs(workflow)
    resolve_step = _find_step_by_name(workflow, "Resolve Codex run model")

    installed_cli = _parse_version_tuple(inputs["codex_cli_version"]["default"])
    candidates = _codex_run_model_candidates(resolve_step, inputs)
    unreviewed_models = [model for model in candidates if model not in MIN_CODEX_CLI_BY_RUN_MODEL]
    assert not unreviewed_models, (
        "Reusable Codex run model candidates need an explicit reviewed minimum CLI mapping: "
        + ", ".join(unreviewed_models)
    )

    for model in candidates:
        minimum_cli = MIN_CODEX_CLI_BY_RUN_MODEL[model]
        assert installed_cli >= minimum_cli, (
            f"Codex run model {model} requires @openai/codex >= {minimum_cli}, "
            f"but reusable-codex-run.yml defaults to {installed_cli}."
        )


def test_valid_reference_pack_config_materializes_populated_directories(tmp_path: Path) -> None:
    fixture_config = REFERENCE_PACK_FIXTURES / "valid_reference_packs.json"
    fixture_repo_root = REFERENCE_PACK_FIXTURES / "repo_contents"
    assert fixture_config.exists(), "Reference pack fixture config must exist"
    assert fixture_repo_root.exists(), "Reference pack fixture repository data must exist"

    config_dir = tmp_path / ".github"
    config_dir.mkdir(parents=True)
    config_path = config_dir / "reference_packs.json"
    config_path.write_text(fixture_config.read_text(encoding="utf-8"), encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "scripts/reference_packs.py", "--workspace", str(tmp_path)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr

    payload = json.loads(result.stdout)
    assert payload["exists"] is True
    checkout_plan = payload["checkout_plan"]
    assert checkout_plan, "Checkout plan should contain at least one pack for valid config"

    _materialize_reference_pack_directories(tmp_path, checkout_plan, fixture_repo_root)

    expected_file = tmp_path / ".reference" / "trend-streamlit" / "apps" / "streamlit" / "app.py"
    expected_doc = tmp_path / ".reference" / "trend-streamlit" / "langchain" / "README.md"
    assert expected_file.exists()
    assert expected_doc.exists()
    assert expected_file.read_text(encoding="utf-8").strip() == 'print("reference pack app")'


def test_malformed_reference_pack_config_fails_with_parse_error_before_execution(
    tmp_path: Path,
) -> None:
    fixture_config = REFERENCE_PACK_FIXTURES / "malformed_reference_packs.json"
    assert fixture_config.exists(), "Malformed reference pack fixture config must exist"

    config_dir = tmp_path / ".github"
    config_dir.mkdir(parents=True)
    config_path = config_dir / "reference_packs.json"
    config_path.write_text(fixture_config.read_text(encoding="utf-8"), encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "scripts/reference_packs.py", "--workspace", str(tmp_path)],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 2
    assert "Reference packs config error:" in result.stderr
    assert "Malformed JSON" in result.stderr
    assert "line " in result.stderr and " column " in result.stderr
    assert result.stdout.strip() == ""
    assert not (tmp_path / ".reference").exists()


def test_reference_pack_config_missing_required_key_fails_before_execution(
    tmp_path: Path,
) -> None:
    fixture_config = REFERENCE_PACK_FIXTURES / "missing_required_key_reference_packs.json"
    assert fixture_config.exists(), "Missing-key reference pack fixture config must exist"

    config_dir = tmp_path / ".github"
    config_dir.mkdir(parents=True)
    config_path = config_dir / "reference_packs.json"
    config_path.write_text(fixture_config.read_text(encoding="utf-8"), encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "scripts/reference_packs.py", "--workspace", str(tmp_path)],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 2
    assert "Reference packs config error:" in result.stderr
    assert "Invalid config in" in result.stderr
    assert "repo must be a non-empty string" in result.stderr
    assert result.stdout.strip() == ""
    assert not (tmp_path / ".reference").exists()


def test_reusable_codex_prompt_step_includes_reference_pack_section_when_file_exists(
    tmp_path: Path,
) -> None:
    workflow = _load_workflow(REUSABLE_CODEX_RUN)
    reference_text = "# Pack Title\n- item one\n- item two\n"
    reference_path = tmp_path / ".reference" / "REFERENCE_PACKS.md"
    reference_path.parent.mkdir(parents=True, exist_ok=True)
    reference_path.write_text(reference_text, encoding="utf-8")

    rendered = _render_prompt_with_assemble_step(
        tmp_path,
        workflow,
        base_prompt_text="Base prompt content\n",
    )

    assert "## Reference Packs\n" in rendered
    assert "# Pack Title" in rendered
    assert "- item one" in rendered
    assert "- item two" in rendered


def test_reusable_codex_prompt_step_skips_reference_pack_section_when_file_missing(
    tmp_path: Path,
) -> None:
    workflow = _load_workflow(REUSABLE_CODEX_RUN)
    rendered = _render_prompt_with_assemble_step(
        tmp_path,
        workflow,
        base_prompt_text="Base prompt content\n",
    )

    # Missing file should not error and should not add a reference section.
    assert "## Reference Packs\n" not in rendered


def test_reusable_codex_prompt_step_includes_repository_guidance_when_agents_md_exists(
    tmp_path: Path,
) -> None:
    workflow = _load_workflow(REUSABLE_CODEX_RUN)
    agents_text = (
        "# AGENTS.md - Workflows Repository Context\n\n"
        "<!-- BEGIN orch-playbook -->\n"
        "## Orchestrator Repo Playbook (stranske/Workflows)\n\n"
        "- Route-weight codemod/refactor issues must produce the requested code or "
        "test change for the closer lane to validate.\n"
        "<!-- END orch-playbook -->\n"
    )

    rendered = _render_prompt_with_assemble_step(
        tmp_path,
        workflow,
        base_prompt_text="Base prompt content\n",
        agents_text=agents_text,
    )

    assert "## Repository Guidance\n" in rendered
    assert "<!-- BEGIN orch-playbook -->" in rendered
    assert "Route-weight codemod/refactor issues" in rendered
    assert "closer lane to validate" in rendered


def test_reusable_codex_prompt_step_skips_repository_guidance_when_agents_md_missing(
    tmp_path: Path,
) -> None:
    workflow = _load_workflow(REUSABLE_CODEX_RUN)
    rendered = _render_prompt_with_assemble_step(
        tmp_path,
        workflow,
        base_prompt_text="Base prompt content\n",
    )

    assert "## Repository Guidance\n" not in rendered


def test_reusable_codex_prompt_step_skips_stale_orchestrator_skill_section_when_file_exists(
    tmp_path: Path,
) -> None:
    workflow = _load_workflow(REUSABLE_CODEX_RUN)
    orchestrator_text = (
        "Read and apply the materialized Orchestrator skill files before coordinating work.\n"
    )
    orchestrator_path = tmp_path / ".reference" / "ORCHESTRATOR_SKILL.md"
    orchestrator_path.parent.mkdir(parents=True, exist_ok=True)
    orchestrator_path.write_text(orchestrator_text, encoding="utf-8")

    rendered = _render_prompt_with_assemble_step(
        tmp_path,
        workflow,
        base_prompt_text="Base prompt content\n",
    )

    assert "## Orchestrator Skill Context\n" not in rendered
    assert "Read and apply the materialized Orchestrator skill files" not in rendered


def test_reusable_codex_prompt_step_includes_active_orchestrator_skill_section(
    tmp_path: Path,
) -> None:
    workflow = _load_workflow(REUSABLE_CODEX_RUN)
    orchestrator_text = (
        "Read and apply the materialized Orchestrator skill files before coordinating work.\n"
    )
    orchestrator_path = tmp_path / ".reference" / "ORCHESTRATOR_SKILL.md"
    orchestrator_path.parent.mkdir(parents=True, exist_ok=True)
    orchestrator_path.write_text(orchestrator_text, encoding="utf-8")

    rendered = _render_prompt_with_assemble_step(
        tmp_path,
        workflow,
        base_prompt_text="Base prompt content\n",
        orchestrator_skill_summary_path=str(orchestrator_path),
    )

    assert "## Orchestrator Skill Context\n" in rendered
    assert "Read and apply the materialized Orchestrator skill files" in rendered


def test_reusable_codex_prompt_step_skips_orchestrator_skill_section_when_file_missing(
    tmp_path: Path,
) -> None:
    workflow = _load_workflow(REUSABLE_CODEX_RUN)
    rendered = _render_prompt_with_assemble_step(
        tmp_path,
        workflow,
        base_prompt_text="Base prompt content\n",
    )

    assert "## Orchestrator Skill Context\n" not in rendered


def test_reusable_codex_workflow_passes_orchestrator_skill_overrides_to_reference_pack_action() -> (
    None
):
    workflow = _load_workflow(REUSABLE_CODEX_RUN)
    step = _find_step_by_name(workflow, "Validate and materialize reference packs")
    assert step.get("uses") == REFERENCE_PACK_RUNNER_USES
    with_block = step.get("with") or {}
    assert with_block.get("orchestrator_skill_pack") == "${{ inputs.orchestrator_skill_pack }}"
    assert (
        with_block.get("orchestrator_skill_enabled") == "${{ inputs.orchestrator_skill_enabled }}"
    )


@pytest.mark.parametrize("workflow_path", [REUSABLE_CODEX_RUN, REUSABLE_CLAUDE_RUN])
def test_reusable_runner_workflow_has_reference_pack_validation_step(
    workflow_path: Path,
) -> None:
    workflow = _load_workflow(workflow_path)
    step = _find_step_by_name(workflow, "Validate and materialize reference packs")
    assert step.get("uses") == REFERENCE_PACK_RUNNER_USES
    run_script = _reference_pack_action_script()
    # Shared action must validate config with reference_packs.py
    assert "reference_packs.py" in run_script
    # Shared action must no-op when config file is absent
    assert "reference_packs.json" in run_script
    # Step must be positioned before Assemble prompt
    steps = _iter_steps(workflow)
    step_names = [s.get("name", "") for s in steps]
    ref_idx = step_names.index("Validate and materialize reference packs")
    prompt_idx = step_names.index("Assemble prompt")
    run_step_name = "Run Codex" if workflow_path == REUSABLE_CODEX_RUN else "Run Claude"
    run_idx = step_names.index(run_step_name)
    assert (
        ref_idx < prompt_idx < run_idx
    ), "Reference pack validation must come before Assemble prompt and the runner"


def test_reusable_codex_reference_pack_step_handles_sha_refs() -> None:
    """The materialization script must detect full 40-char hex SHAs and use
    clone+fetch+checkout instead of --branch, and suppress stderr on clone
    commands to avoid leaking tokens."""
    run_script = _reference_pack_action_script()
    # Must detect full 40-char hex SHAs (case-insensitive)
    assert (
        "[0-9a-fA-F]{40}" in run_script
    ), "SHA regex must match full 40-char hex (case-insensitive)"
    # Must use fetch+checkout path for SHAs
    assert (
        "fetch" in run_script and "origin" in run_script
    ), "SHA path must use git fetch origin <sha>"
    assert "--no-checkout" in run_script, "SHA path must clone with --no-checkout"
    # Must suppress stderr on clone to avoid leaking tokens
    assert "stderr=subprocess.DEVNULL" in run_script, "Clone stderr must be suppressed"
    # Must use sparse-checkout reapply (not bare git checkout)
    assert (
        "sparse-checkout" in run_script and "reapply" in run_script
    ), "Must use sparse-checkout reapply instead of bare git checkout"
