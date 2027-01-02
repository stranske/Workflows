"""Static guard: the reusable agent runner workflows share a single setup
surface via the ``agent-run-base`` composite action.

Background — why this test exists
=================================
Issue #2341: ``reusable-claude-run.yml`` and ``reusable-codex-run.yml`` carried
~684 duplicated lines and had **already started diverging** — e.g. the claude
runner gained the ``@octokit/rest`` blobless-clone guard while codex kept its
own ``codex_jsonl_parser`` handling, and the reference-pack heredoc broke in one
runner but not the other (#2263 / #2287). Every shared-step fix had to be
applied twice.

PR #2345 extracted the reference-pack materializer into
``.github/actions/agent-reference-packs``. This follow-up extracts the
agent-agnostic *setup* block — App-token minting, auth-token selection,
checkout of the target repo, Node.js setup, the API client, and the
``.workflows-lib`` scripts checkout — into ``.github/actions/agent-run-base``
so it is maintained in one place.

This test asserts every runner (found by file pattern) calls the shared composite
exactly once. Issue #6144 moved the Cursor, Gemini and Muse runners onto it, along
with ``agent-reference-packs`` and the shared scripts under ``scripts/runner_lib/``. The
target checkout deliberately remains in each runner and must happen before the
trusted local-action checkout so the root checkout cannot erase local action
metadata needed during post-job cleanup.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]

# Every agent runner, found by file pattern so a new runner is covered without editing this
# list (stranske/Workflows#6144: Cursor, Gemini and Muse were added later and skipped the base).
REUSABLE_RUN_WORKFLOWS = sorted(
    path.relative_to(ROOT).as_posix()
    for path in (ROOT / ".github/workflows").glob("reusable-*-run.yml")
)
# Runners whose target checkout keeps its token persisted for authenticated pre-run fetches
# ("Surface merge conflicts" fetches from origin); Cursor removes it before the agent starts.
PERSISTED_TARGET_CREDENTIALS = {
    ".github/workflows/reusable-cursor-run.yml",
    ".github/workflows/reusable-gemini-run.yml",
    ".github/workflows/reusable-muse-run.yml",
}
REFPACK_USE_BASES = {
    "./.workflows-lib/.github/actions/agent-reference-packs",
    "stranske/Workflows/.github/actions/agent-reference-packs",
}
REFPACK_STEP_NAME = "Validate and materialize reference packs"
# Steps moved to scripts under scripts/runner_lib/ and called from every runner.
SHARED_SCRIPT_STEPS = {
    "Install Python dependencies": "bash .workflows-lib/scripts/runner_lib/install_python_deps.sh",
    "Surface merge conflicts": "bash .workflows-lib/scripts/runner_lib/surface_merge_conflicts.sh",
}
# Common runner checkouts. Claude, Gemini, and Muse also load their publisher
# from the reusable job revision to match the CLI used by the workflow.
RUNNER_OWNED_CHECKOUTS = {"Checkout target repository", "Checkout Workflows run-base action"}
GUARDED_PUBLISHER_RUNNERS = {
    ".github/workflows/reusable-claude-run.yml",
    ".github/workflows/reusable-gemini-run.yml",
    ".github/workflows/reusable-muse-run.yml",
}
RUN_BASE_ACTION = ".github/actions/agent-run-base/action.yml"
RUN_BASE_CHECKOUT_PATH = ".workflows-actions"
RUN_BASE_USE_BASES = {
    f"./{RUN_BASE_CHECKOUT_PATH}/.github/actions/agent-run-base",
    "stranske/Workflows/.github/actions/agent-run-base",
}

# Step names the composite must run, in order. Behaviour parity with the
# pre-extraction inline block depends on this exact sequence.
EXPECTED_STEP_NAMES = [
    "Mint GitHub App token",
    "Select auth token",
    "Checkout",
    "Set up Node.js",
    "Setup API client",
    "Checkout Workflows scripts",
]


def _workflow_steps(workflow_rel: str) -> list[dict]:
    data = yaml.safe_load((ROOT / workflow_rel).read_text())
    jobs = data["jobs"]
    job = jobs[next(iter(jobs))]
    return [step for step in job["steps"] if isinstance(step, dict)]


def _uses_base(step: dict) -> str:
    return str(step.get("uses") or "").split("@", 1)[0]


def test_run_base_action_exists_and_parses() -> None:
    path = ROOT / RUN_BASE_ACTION
    assert path.exists(), f"missing action file: {RUN_BASE_ACTION}"

    data = yaml.safe_load(path.read_text())
    assert (
        data.get("runs", {}).get("using") == "composite"
    ), f"{RUN_BASE_ACTION}: expected a composite action"

    steps = data["runs"]["steps"]
    names = [s.get("name") for s in steps]
    assert names == EXPECTED_STEP_NAMES, (
        f"{RUN_BASE_ACTION}: step sequence drifted from the extracted block; "
        f"got {names}, expected {EXPECTED_STEP_NAMES}"
    )

    # The shared block must still reach setup-api-client and the sparse
    # Workflows scripts checkout — the whole point of the extraction.
    src = path.read_text()
    app_token_step = next(s for s in steps if s.get("name") == "Mint GitHub App token")
    assert _uses_base(app_token_step) == "actions/create-github-app-token"
    assert "push_allowed" in src
    assert "env_name_pattern='^[A-Za-z_][A-Za-z0-9_]*$'" in src
    assert '[[ ! "$MODE_ENV_NAME" =~ $env_name_pattern ]]' in src
    assert '[[ ! "$PR_NUMBER_ENV_NAME" =~ $env_name_pattern ]]' in src
    assert "uses: ./.github/actions/setup-api-client" in src
    assert "sparse-checkout" in src
    checkout_step = next(s for s in steps if s.get("name") == "Checkout")
    assert checkout_step["with"]["clean"] is False
    assert checkout_step["if"] == "inputs.target_checkout_ready != 'true'"


def test_run_base_app_token_is_scoped_without_workflow_write() -> None:
    """Issue #6667: runtime App token must not inherit blanket installation scopes."""
    data = yaml.safe_load((ROOT / RUN_BASE_ACTION).read_text(encoding="utf-8"))
    app_token_step = next(s for s in data["runs"]["steps"] if s.get("id") == "app_token")
    assert _uses_base(app_token_step) == "actions/create-github-app-token"
    with_inputs = app_token_step.get("with") or {}
    assert with_inputs.get("owner") == "${{ github.repository_owner }}"
    assert with_inputs.get("repositories") == "${{ github.event.repository.name }}"
    assert with_inputs.get("permission-contents") == "write"
    assert with_inputs.get("permission-pull-requests") == "read"
    assert "permission-workflows" not in with_inputs
    permissions = {
        key: value for key, value in with_inputs.items() if key.startswith("permission-")
    }
    assert permissions == {
        "permission-contents": "write",
        "permission-pull-requests": "read",
    }


@pytest.mark.parametrize("workflow_rel", REUSABLE_RUN_WORKFLOWS)
def test_every_runner_clears_workflows_token_in_agent_step(workflow_rel: str) -> None:
    """Issue #6667: hosted agent steps must not inherit WORKFLOWS_TOKEN from GITHUB_ENV."""
    agent = Path(workflow_rel).name.removeprefix("reusable-").removesuffix("-run.yml")
    step_id = f"run_{agent}"
    step = next(s for s in _workflow_steps(workflow_rel) if s.get("id") == step_id)
    assert (
        step.get("env", {}).get("WORKFLOWS_TOKEN") == ""
    ), f"{workflow_rel} step {step_id} must explicitly clear WORKFLOWS_TOKEN"


@pytest.mark.parametrize(
    ("mode_env_name", "pr_number_env_name", "expected_returncode", "expected_error"),
    [
        ("RUNNER_MODE", "RUNNER_PR_NUMBER", 0, ""),
        ("MODE-NAME", "RUNNER_PR_NUMBER", 1, "Invalid mode_env_name"),
        ("RUNNER_MODE", "PR-NUMBER", 1, "Invalid pr_number_env_name"),
    ],
)
def test_run_base_auth_token_step_validates_environment_variable_names(
    tmp_path: Path,
    mode_env_name: str,
    pr_number_env_name: str,
    expected_returncode: int,
    expected_error: str,
) -> None:
    """Execute the composite's shell step to protect its env-name guard."""
    action = yaml.safe_load((ROOT / RUN_BASE_ACTION).read_text())
    step = next(item for item in action["runs"]["steps"] if item.get("id") == "auth_token")
    env = os.environ | {
        "APP_TOKEN": "",
        "GITHUB_TOKEN_VALUE": "github-token",
        "RUNNER_MODE": "codex",
        "RUNNER_PR_NUMBER": "123",
        "MODE_ENV_NAME": mode_env_name,
        "PR_NUMBER_ENV_NAME": pr_number_env_name,
        "GITHUB_OUTPUT": str(tmp_path / "github-output"),
        "GITHUB_ENV": str(tmp_path / "github-env"),
    }

    result = subprocess.run(
        ["bash", "-c", step["run"]],
        check=False,
        capture_output=True,
        env=env,
        text=True,
    )

    assert result.returncode == expected_returncode
    assert expected_error in result.stderr


def test_runner_discovery_finds_every_agent_runner() -> None:
    # A glob that silently matched nothing would make every parametrized check vacuous.
    names = {Path(rel).name for rel in REUSABLE_RUN_WORKFLOWS}
    assert {
        "reusable-claude-run.yml",
        "reusable-codex-run.yml",
        "reusable-cursor-run.yml",
        "reusable-gemini-run.yml",
        "reusable-muse-run.yml",
    } <= names


@pytest.mark.parametrize("workflow_rel", REUSABLE_RUN_WORKFLOWS)
def test_every_runner_calls_the_shared_base(workflow_rel: str) -> None:
    """Each runner calls agent-run-base and agent-reference-packs exactly once, and does not
    carry the steps those actions own inline beside them (stranske/Workflows#6144)."""
    steps = _workflow_steps(workflow_rel)
    run_base_calls = [step for step in steps if _uses_base(step) in RUN_BASE_USE_BASES]
    refpack_calls = [step for step in steps if _uses_base(step) in REFPACK_USE_BASES]
    assert len(run_base_calls) == 1, f"{workflow_rel}: must call agent-run-base exactly once"
    assert len(refpack_calls) == 1, f"{workflow_rel}: must call agent-reference-packs exactly once"
    assert run_base_calls[0]["with"]["target_checkout_ready"] is True
    assert (
        refpack_calls[0]["with"]["checkout_token"] == "${{ steps.run_base.outputs.checkout_token }}"
    )

    checkouts = [step for step in steps if _uses_base(step) == "actions/checkout"]
    allowed_checkouts = RUNNER_OWNED_CHECKOUTS
    if workflow_rel in GUARDED_PUBLISHER_RUNNERS:
        publisher_name = "Checkout guarded publisher"
        publishers = [step for step in checkouts if step.get("name") == publisher_name]
        assert len(publishers) == 1, f"{workflow_rel}: expected one guarded publisher checkout"
        publisher = publishers[0]["with"]
        assert publisher["repository"] == "${{ fromJSON(toJSON(job)).workflow_repository }}"
        assert publisher["ref"] == "${{ fromJSON(toJSON(job)).workflow_sha }}"
        assert publisher["path"] == ".workflows-actions/publisher"
        assert publisher["persist-credentials"] is False
        allowed_checkouts = allowed_checkouts | {publisher_name}

    inline_checkouts = [
        step.get("name") for step in checkouts if step.get("name") not in allowed_checkouts
    ]
    assert not inline_checkouts, (
        f"{workflow_rel}: unexpected inline checkout steps {inline_checkouts}; "
        f"allowed checkouts: {sorted(allowed_checkouts)}"
    )
    inline_named = [
        step.get("name")
        for step in steps
        if step.get("name") in EXPECTED_STEP_NAMES
        or (step.get("name") == REFPACK_STEP_NAME and "run" in step)
    ]
    assert not inline_named, f"{workflow_rel}: shared steps carried inline: {inline_named}"
    assert steps.index(run_base_calls[0]) < steps.index(refpack_calls[0])


@pytest.mark.parametrize("workflow_rel", REUSABLE_RUN_WORKFLOWS)
@pytest.mark.parametrize("step_name", sorted(SHARED_SCRIPT_STEPS))
def test_every_runner_calls_the_shared_scripts(workflow_rel: str, step_name: str) -> None:
    matches = [step for step in _workflow_steps(workflow_rel) if step.get("name") == step_name]
    assert len(matches) == 1, f"{workflow_rel}: expected one '{step_name}' step"
    command = SHARED_SCRIPT_STEPS[step_name]
    assert matches[0]["run"].strip() == command, f"{workflow_rel}: '{step_name}' is not shared"
    script = ROOT / command.split(" ", 1)[1].replace(".workflows-lib/", "", 1)
    assert script.is_file(), f"missing shared script: {script}"


@pytest.mark.parametrize("workflow_rel", REUSABLE_RUN_WORKFLOWS)
def test_reusable_runners_use_shared_run_base(workflow_rel: str) -> None:
    path = ROOT / workflow_rel
    assert path.exists(), f"missing workflow file: {workflow_rel}"

    steps = _workflow_steps(workflow_rel)
    run_base_calls = sum(1 for step in steps if _uses_base(step) in RUN_BASE_USE_BASES)
    assert (
        run_base_calls == 1
    ), f"{workflow_rel}: must call the shared agent-run-base composite exactly once"


@pytest.mark.parametrize("workflow_rel", REUSABLE_RUN_WORKFLOWS)
def test_extracted_setup_steps_not_duplicated_in_runners(workflow_rel: str) -> None:
    path = ROOT / workflow_rel
    src = path.read_text()
    steps = _workflow_steps(workflow_rel)
    target_checkout_steps = [
        step
        for step in steps
        if step.get("name") == "Checkout target repository"
        and _uses_base(step) == "actions/checkout"
    ]
    run_base_checkout_steps = [
        step
        for step in steps
        if step.get("name") == "Checkout Workflows run-base action"
        and _uses_base(step) == "actions/checkout"
    ]

    assert len(target_checkout_steps) == 1
    assert len(run_base_checkout_steps) == 1
    target_checkout = target_checkout_steps[0]
    target_with = target_checkout["with"]
    assert target_with["fetch-depth"] == 0
    assert target_with["ref"] == "${{ inputs.pr_ref || github.ref }}"
    assert target_with["token"] == "${{ steps.bootstrap_app_token.outputs.token || github.token }}"
    if workflow_rel in PERSISTED_TARGET_CREDENTIALS:
        # Documented exception: these runners keep the checkout default (persisted). Every
        # other runner must still set persist-credentials: false explicitly.
        assert "persist-credentials" not in target_with
        target_with = {**target_with, "persist-credentials": False}
    assert target_with["persist-credentials"] is False
    assert target_with["clean"] is False
    assert steps.index(target_checkout) < steps.index(run_base_checkout_steps[0]), (
        f"{workflow_rel}: target checkout must precede the nested local-action "
        "checkout so post-job metadata survives"
    )
    checkout_with = run_base_checkout_steps[0]["with"]
    assert checkout_with["path"] == RUN_BASE_CHECKOUT_PATH
    assert ".github/actions/agent-run-base" in checkout_with["sparse-checkout"]
    assert checkout_with["sparse-checkout-cone-mode"] is False
    assert ".workflows-actions" in src
    assert (
        checkout_with["token"] == "${{ steps.bootstrap_app_token.outputs.token || github.token }}"
    )
    assert checkout_with["persist-credentials"] is False
    run_base_step = next(step for step in steps if _uses_base(step) in RUN_BASE_USE_BASES)
    assert run_base_step["with"]["target_checkout_ready"] is True

    bootstrap_token_steps = [
        step
        for step in steps
        if step.get("name") == "Mint Workflows bootstrap app token"
        and _uses_base(step) == "actions/create-github-app-token"
    ]
    assert len(bootstrap_token_steps) == 1, (
        f"{workflow_rel}: private/internal Workflows consumers need an App "
        "token before the sparse checkout that loads agent-run-base"
    )
    assert bootstrap_token_steps[0].get("continue-on-error") is True

    # Runtime auth selection and the Workflows scripts checkout remain shared in
    # the composite; the target checkout is intentionally caller-owned.
    assert "repository: stranske/Workflows" in src
    assert sum(_uses_base(step) == "actions/create-github-app-token" for step in steps) == 1, (
        f"{workflow_rel}: only the run-base bootstrap checkout may mint an App "
        "token in the runner; shared runtime auth still belongs in "
        f"{RUN_BASE_ACTION}"
    )
    assert "steps.auth_token.outputs" not in src, (
        f"{workflow_rel}: auth-token selection was extracted to {RUN_BASE_ACTION}; "
        "runner code should consume steps.run_base.outputs instead"
    )
    assert "path: .workflows-lib" not in src, (
        f"{workflow_rel}: the .workflows-lib sparse checkout was extracted to "
        f"{RUN_BASE_ACTION}; it should not reappear verbatim in the runner"
    )
    # The remaining setup-api-client call is the .workflows-lib one (install_dir);
    # the bare one was extracted, so exactly one reference should remain.
    assert src.count("uses: ./.github/actions/setup-api-client") == 1, (
        f"{workflow_rel}: expected exactly one setup-api-client call to remain "
        "(the .workflows-lib install); the bare call was extracted"
    )


RUNNER_LIB_SCRIPTS = [
    "scripts/runner_lib/install_python_deps.sh",
    "scripts/runner_lib/surface_merge_conflicts.sh",
]


@pytest.mark.parametrize("missing_script", RUNNER_LIB_SCRIPTS)
@pytest.mark.parametrize("workflow_rel", REUSABLE_RUN_WORKFLOWS)
def test_validate_tooling_fails_closed_on_missing_runner_lib_script_in_e2e_mode(
    tmp_path: Path, workflow_rel: str, missing_script: str
) -> None:
    """A missing runner_lib script must fail the run even when e2e-test relaxes other checks."""
    step = next(
        s for s in _workflow_steps(workflow_rel) if s.get("name") == "Validate workflows tooling"
    )
    agent = Path(workflow_rel).name.removeprefix("reusable-").removesuffix("-run.yml")
    lib = tmp_path / ".workflows-lib"
    (lib / ".github/scripts/node_modules").mkdir(parents=True)
    (lib / "tools").mkdir()
    (lib / "tools/codex_jsonl_parser.py").write_text("")
    for script in RUNNER_LIB_SCRIPTS:
        if script != missing_script:
            (lib / script).parent.mkdir(parents=True, exist_ok=True)
            (lib / script).write_text("")
    env = os.environ | {f"{agent.upper()}_MODE": "e2e-test", "WORKFLOWS_REF": "old-ref"}

    result = subprocess.run(
        ["bash", "-c", step["run"]],
        check=False,
        capture_output=True,
        cwd=tmp_path,
        env=env,
        text=True,
    )

    assert result.returncode != 0, f"{workflow_rel}: missing {missing_script} did not fail"
    assert f"::error::workflows_ref (old-ref) must include {missing_script}" in result.stdout
