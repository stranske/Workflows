"""Contract tests for source-of-truth workflow docs."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import yaml
from tools import langchain_client

README = Path("README.md")
WORKFLOWS_DOC = Path("docs/ci/WORKFLOWS.md")
WORKFLOWS_DIR = Path(".github/workflows")
AGENT_REGISTRY = Path(".github/agents/registry.yml")
MULTI_AGENT_ROUTING_DOC = Path("docs/keepalive/MULTI_AGENT_ROUTING.md")
AGENTS_POLICY_DOC = Path("docs/AGENTS_POLICY.md")
CI_AGENTS_POLICY_DOC = Path("docs/ci/AGENTS_POLICY.md")
WORKFLOW_SYSTEM_DOC = Path("docs/ci/WORKFLOW_SYSTEM.md")
WORKFLOW_GUIDE_DOC = Path("docs/WORKFLOW_GUIDE.md")
LABELS_DOC = Path("docs/LABELS.md")
ACTIVE_VERIFIER_DOCS = (
    Path("README.md"),
    WORKFLOW_GUIDE_DOC,
    Path("docs/ci/WORKFLOWS.md"),
    LABELS_DOC,
)


def test_catalog_lists_project_starters_with_their_actions_names() -> None:
    catalog = WORKFLOWS_DOC.read_text(encoding="utf-8")
    section = catalog.partition("\n### Project-owned starters\n")[2].partition("\n## ")[0]
    documented = Counter(
        re.findall(r"^\| ([^|]+?) \| \[.*?\]\(\.\./\.\./(templates/[^)]+)\)", section, re.M)
    )
    expected = Counter()
    for folder in (Path("templates"), Path("templates/workflow-templates")):
        for path in folder.glob("*.y*ml"):
            definition = yaml.safe_load(path.read_text(encoding="utf-8"))
            if isinstance(definition, dict) and "jobs" in definition:
                expected[(definition["name"], path.as_posix())] += 1
    assert documented == expected


def test_gate_job_map_lists_every_workflow_job_once() -> None:
    gate = yaml.safe_load((WORKFLOWS_DIR / "pr-00-gate.yml").read_text(encoding="utf-8"))
    catalog = WORKFLOWS_DOC.read_text(encoding="utf-8")
    section = catalog.partition("\n#### Gate job map\n")[2]
    section = re.split(r"^#{1,6} ", section, maxsplit=1, flags=re.MULTILINE)[0]
    documented = Counter(re.findall(r"^[ \t]*\|[ \t]*`([^`]+)`[ \t]*\|", section, re.MULTILINE))
    expected = set(gate["jobs"])
    missing = sorted(expected - documented.keys())
    unexpected = sorted(documented.keys() - expected)
    duplicated = sorted(job for job, count in documented.items() if count > 1)

    assert not (
        missing or unexpected or duplicated
    ), f"Gate job map mismatch: missing={missing}, unexpected={unexpected}, duplicated={duplicated}"


def _default_compare_models() -> tuple[str, str]:
    slots = {
        slot.provider: slot.model
        for slot in langchain_client._default_slots()  # noqa: SLF001 - docs contract.
    }
    return (
        slots[langchain_client.PROVIDER_OPENAI],
        slots[langchain_client.PROVIDER_ANTHROPIC],
    )


def test_readme_verify_compare_models_match_langchain_defaults() -> None:
    readme = README.read_text(encoding="utf-8")
    openai_model, anthropic_model = _default_compare_models()

    assert "verify:compare" in readme
    assert f"{openai_model} + {anthropic_model}" in readme
    assert "gpt-5.2 + claude-sonnet-4-5" not in readme


def test_readme_compare_profile_semantics() -> None:
    readme = README.read_text(encoding="utf-8")
    guide = Path("docs/WORKFLOW_GUIDE.md").read_text(encoding="utf-8")
    workflow = yaml.load(
        (WORKFLOWS_DIR / "reusable-agents-verifier.yml").read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    assert workflow["on"]["workflow_call"]["inputs"]["evidence_profile"]["default"] == "standard"
    assert "`evidence_profile=standard` requires judges from two provider families" in readme
    assert "a missing or errored judge withholds PASS" in readme
    assert "a configured capacity backup can stand in for it" in readme
    assert "a single completed judge can yield PASS" not in readme
    assert "standard PASS alone does not prove both configured judges ran" in readme
    assert (
        "Reported FAIL/CONCERNS verdicts, unavailable/error results, and CI/evidence floors still withhold PASS"
        in readme
    )
    assert (
        "`evidence_profile=expanded` requires a complete, error-free boolean `used_llm=true` PASS from both provider slots"
        in readme
    )
    assert "only after a real verifier truncation report" in readme
    assert "inspect both provider results before claiming dual-model acceptance" in readme
    assert "PASS does not prove the reports contain no advisory concerns" in readme
    assert "unanimous PASS" not in readme
    # WORKFLOW_GUIDE keeps the README contract link and the real truncation-report gate.
    assert "[README comparison contract](../README.md#verification-pipeline)" in guide
    assert "If an actual verifier report identifies bounded-input truncation" in guide
    assert "inspect both provider results before" in guide
    assert "Standard remains the default" in guide


def test_keepalive_routes_match_the_workflow_docs_and_policy() -> None:
    keepalive_loop = yaml.safe_load(
        (WORKFLOWS_DIR / "agents-keepalive-loop.yml").read_text(encoding="utf-8")
    )
    keepalive_loop_events = keepalive_loop.get("on") or keepalive_loop.get(True) or {}
    assert keepalive_loop_events["workflow_run"]["workflows"] == ["Gate"]
    assert keepalive_loop_events["workflow_run"]["types"] == ["completed"]

    keepalive_sweep = yaml.safe_load(
        (WORKFLOWS_DIR / "agents-keepalive-sweep.yml").read_text(encoding="utf-8")
    )
    keepalive_sweep_events = keepalive_sweep.get("on") or keepalive_sweep.get(True) or {}
    assert {"schedule", "workflow_dispatch"} <= set(keepalive_sweep_events)

    policy = AGENTS_POLICY_DOC.read_text(encoding="utf-8")
    ci_policy = CI_AGENTS_POLICY_DOC.read_text(encoding="utf-8")
    workflows_doc = WORKFLOWS_DOC.read_text(encoding="utf-8")
    workflow_system_doc = WORKFLOW_SYSTEM_DOC.read_text(encoding="utf-8")
    workflow_guide_doc = WORKFLOW_GUIDE_DOC.read_text(encoding="utf-8")

    # Authoritative policy + resolving pointer without divergent active-entrypoint claims.
    assert "(`docs/AGENTS_POLICY.md`) is the single" in policy
    assert "](../AGENTS_POLICY.md)" in ci_policy
    assert (
        CI_AGENTS_POLICY_DOC.parent / "../AGENTS_POLICY.md"
    ).resolve() == AGENTS_POLICY_DOC.resolve()
    for stale_claim in (
        "single dispatch surface for all consumer",
        "as always-on automation",
        "Agents 63 – ChatGPT issue sync",
        "The first two workflows are the only active Agents entry points",
    ):
        assert stale_claim not in policy
        assert stale_claim not in ci_policy

    # Retained protection/override requirements and delete-vs-restore evidence in AGENTS_POLICY.md.
    for required_policy_phrase in (
        "## Required checks and status contexts",
        "## How to verify required checks",
        "## Allowlisted change reasons and label process",
        "## Emergency override procedure",
        "agents:allow-change",
        "uses: owner/action@ref",
    ):
        assert required_policy_phrase in policy

    # Catalog diagram and control-plane description in docs/ci/WORKFLOWS.md must not claim
    # Gate dispatches Agents 70.
    assert (
        'gate["Gate\\n.pr-00-gate.yml"] --> agents70["Agents 70 Orchestrator' not in workflows_doc
    )
    assert not re.search(r"gate\s*-->\s*agents70\b", workflows_doc)
    assert "Successful Gate runs dispatch the [Agents 70 Orchestrator]" not in workflows_doc
    assert "Successful Gate runs dispatch the Agents 70 Orchestrator" not in workflows_doc
    assert (
        'gate["Gate\\n.pr-00-gate.yml"] --> keepaliveLoop["Agents Keepalive Loop' in workflows_doc
    )
    assert (
        'keepaliveSweep["Agents Keepalive Sweep\\n.agents-keepalive-sweep.yml"] --> keepaliveLoop'
        in workflows_doc
    )

    for content in (policy, workflows_doc, workflow_system_doc, workflow_guide_doc):
        assert "agents-keepalive-loop.yml" in content
        assert "agents-keepalive-sweep.yml" in content


def test_workflows_doc_names_gate_autofix_dispatch_path() -> None:
    """Cohesion B2: a failed Gate starts the autofix loop exactly once, via workflow_run."""
    doc = WORKFLOWS_DOC.read_text(encoding="utf-8")
    template_gate = (Path("templates/consumer-repo/.github/workflows/pr-00-gate.yml")).read_text(
        encoding="utf-8"
    )
    gate = (WORKFLOWS_DIR / "pr-00-gate.yml").read_text(encoding="utf-8")
    loop_text = (WORKFLOWS_DIR / "agents-autofix-loop.yml").read_text(encoding="utf-8")
    loop = yaml.safe_load(loop_text)
    loop_events = loop.get("on") or loop.get(True) or {}

    # One start path: Gate's workflow_run. Gate sends no second repository dispatch.
    assert loop_events["workflow_run"]["workflows"] == ["Gate"]
    assert "repository_dispatch" not in loop_events
    assert "autofix_gate_failure" not in gate
    assert "autofix_gate_failure" not in template_gate
    assert "client_payload" not in loop_text

    assert "no longer triggered automatically after Gate completes" not in doc
    assert "agents-autofix-loop.yml" in doc
    assert "shorthand for files under `.github/workflows/`" in doc
    assert 'gate --> autofix["Reusable 18 Autofix' not in doc
    assert not re.search(
        r'gate\s*-->\s*autofix\["Reusable 18 Autofix',
        doc,
    )
    assert "gate --> autofixDispatch" not in doc
    assert 'gate -- "workflow_run (failed)" --> autofixLoop["Agents 67 Autofix Loop' in doc


def test_workflows_doc_explains_coverage_guard_tolerance_and_recovery() -> None:
    doc = WORKFLOWS_DOC.read_text(encoding="utf-8")

    assert "warn_drop" in doc
    assert "defaults to `1.0`" in doc
    assert "current < baseline - warn_drop" in doc
    assert "recovery_days" in doc
    assert "baseline - warn_drop" in doc
    assert "does not reduce the default confirmation window" in doc


def test_agent_routing_doc_covers_enabled_registry_agents() -> None:
    registry = yaml.safe_load(AGENT_REGISTRY.read_text(encoding="utf-8"))
    routing_doc = MULTI_AGENT_ROUTING_DOC.read_text(encoding="utf-8")

    active_runners = {
        agent: config["runner_workflow"]
        for agent, config in registry["agents"].items()
        if config.get("runner_workflow") and config.get("enabled", True) is not False
    }

    assert set(active_runners) == {"codex", "claude", "cursor", "gemini", "muse"}

    missing = [
        f"{agent} ({Path(workflow).name})"
        for agent, workflow in active_runners.items()
        if f"agent:{agent}" not in routing_doc or Path(workflow).name not in routing_doc
    ]

    assert (
        not missing
    ), "docs/keepalive/MULTI_AGENT_ROUTING.md is missing active registry agents: " + ", ".join(
        missing
    )


def test_active_docs_do_not_claim_automatic_verifier_followup() -> None:
    stale_followup_claim = re.compile(
        r"(?i)("
        r"(?:on|when)\s+(?:concerns|fail|failure|verdict is fail)[^.|\n]*"
        r"(?:creates?|opens?|is opened)[^.|\n]*follow-up issue"
        r"|"
        r"follow-up issue is opened[^.|\n]*(?:fail|failure|concerns)"
        r"|"
        r"creates?[^.|\n]*follow-up issues?[^.|\n]*(?:when|on)[^.|\n]*(?:concerns|fail|failure)"
        r"|"
        r"creates?[^.|\n]*follow-up issues?[^.|\n]*gaps"
        r"|"
        r"failures open issues"
        r")"
    )
    manual_label_caveat = re.compile(
        r"(?i)verify:create-(?:issue|new-pr)|label-triggered|manual|maintainers? or automation"
    )

    failures: list[str] = []
    for path in ACTIVE_VERIFIER_DOCS:
        lines = path.read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines):
            if not stale_followup_claim.search(line):
                continue
            context = "\n".join(lines[max(0, index - 2) : index + 3])
            if not manual_label_caveat.search(context):
                failures.append(f"{path}:{index + 1}: {line.strip()}")

    assert not failures, (
        "Active verifier docs imply automatic follow-up issue creation without "
        "the manual verify:create-issue / verify:create-new-pr caveat:\n" + "\n".join(failures)
    )


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def test_guides_apply_verifier_label_after_merge_and_name_the_recovery() -> None:
    caller = yaml.safe_load((WORKFLOWS_DIR / "agents-verifier.yml").read_text(encoding="utf-8"))
    triggers = caller[True]  # YAML 1.1 reads the bare key `on` as a boolean.
    assert triggers["pull_request_target"]["types"] == ["labeled"]
    assert "pull_request.merged == true" in caller["jobs"]["check"]["if"]
    assert {"pr_number", "mode"} <= set(triggers["workflow_dispatch"]["inputs"])

    guide = _flat(WORKFLOW_GUIDE_DOC)
    labels = _flat(LABELS_DOC)
    mode_labels = "`verify:checkbox`, `verify:evaluate` or `verify:compare` after"
    assert f"Apply {mode_labels} the merge" in guide
    assert "the mode label was applied after merge" in guide
    assert "Remove the label and apply it again" in guide
    assert "Dispatch **Agents Verifier** from the Actions tab with `pr_number`" in guide
    assert f"Apply {mode_labels} merge" in labels
    assert "remove it and apply it again" in labels
    assert "dispatch **Agents Verifier** with `pr_number` and `mode`" in labels

    stale = re.compile(
        r"(?i)labels? to the PR before merging|Ensure[^.]*label was applied before merge"
    )
    for path in ACTIVE_VERIFIER_DOCS:
        assert not stale.search(_flat(path)), f"{path} says to label the PR before merge"


def test_docs_hand_the_followup_issue_to_the_shared_opener() -> None:
    workflow = (WORKFLOWS_DIR / "agents-verify-to-new-pr.yml").read_text(encoding="utf-8")
    assert "core.setOutput('issue_number', issue.data.number)" in workflow
    assert "core.setOutput('issue_url', issue.data.html_url)" in workflow
    assert "pulls.create(" not in workflow

    handoff = "the issue number and URL for the shared opener, which may later create a PR"
    stale = re.compile(
        r"(?i)bootstrap(?:s|ped)\b[^.|]*follow-up PR|follow-up issues? (?:and|or) PRs?\b"
    )
    for path in (README, WORKFLOW_GUIDE_DOC, LABELS_DOC):
        text = _flat(path)
        assert handoff in text, f"{path} does not name the issue outputs and the opener"
        assert not stale.search(text), f"{path} promises a PR from the follow-up workflow"
