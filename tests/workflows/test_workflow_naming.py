import pathlib
import re

import yaml
from scripts.check_docs_drift import WORKFLOWS_DOC, check_workflow_inventory

WORKFLOW_DIR = pathlib.Path(".github/workflows")
WORKFLOW_DIRS = {
    "Workflows": WORKFLOW_DIR,
    "Consumer": pathlib.Path("templates/consumer-repo") / WORKFLOW_DIR,
    "Integration": pathlib.Path("templates/integration-repo") / WORKFLOW_DIR,
}
WFV1_FILENAME = re.compile(
    r"(agents|health|maint|pr|reusable|selftest)-([0-9]{2})-[a-z0-9]+(?:-[a-z0-9]+)*\.yml"
)


def _workflow_paths(directory=WORKFLOW_DIR):
    return sorted(path for path in directory.iterdir() if path.suffix in {".yml", ".yaml"})


def _extract_name_from_lines(data: list[str]) -> str:
    name_line = next((line for line in data if line.startswith("name:")), None)
    assert name_line is not None, "Workflow missing name field"
    value = name_line.split(":", 1)[1].strip()
    if (value.startswith('"') and value.endswith('"')) or (
        value.startswith("'") and value.endswith("'")
    ):
        value = value[1:-1]
    return value


def test_workflow_slugs_follow_wfv1_prefixes():
    guide = pathlib.Path("docs/WORKFLOW_GUIDE.md").read_text(encoding="utf-8")
    section = guide.split("## Published naming exceptions\n", 1)[1].split("\n## ", 1)[0]
    published = set()
    for scopes, filenames in re.findall(r"^\| ([A-Z][^|]+?) \| (`[^|]+?) \|", section, re.M):
        for scope in scopes.split(", "):
            assert scope in WORKFLOW_DIRS
            for filename in re.findall(r"`([^`]+)`", filenames):
                assert (
                    scope,
                    filename,
                ) not in published, f"Duplicate exception: {scope}/{filename}"
                published.add((scope, filename))

    observed = set()
    for scope, directory in WORKFLOW_DIRS.items():
        names = set()
        for path in _workflow_paths(directory):
            name = _extract_name_from_lines(path.read_text(encoding="utf-8").splitlines())
            assert (
                name and name not in names
            ), f"{scope}/{path.name}: empty or duplicate name {name!r}"
            names.add(name)
            match = WFV1_FILENAME.fullmatch(path.name)
            if match:
                area, number = match.groups()
                prefix = f"{'PR' if area == 'pr' else area.title()} {number} "
                if name.startswith(prefix) and name[len(prefix) :].strip():
                    continue
            observed.add((scope, path.name))

    assert observed == published, (
        f"Unregistered WFv1 exceptions: {sorted(observed - published)}; "
        f"remove obsolete guide entries: {sorted(published - observed)}"
    )


def test_archive_directories_removed():
    assert not (
        WORKFLOW_DIR / "archive"
    ).exists(), ".github/workflows/archive/ should be removed (tracked in docs/archive/ARCHIVE_WORKFLOWS.md)"
    legacy_dir = pathlib.Path("Old/.github/workflows")
    assert not legacy_dir.exists(), "Old/.github/workflows/ should remain deleted"


def test_docs_only_fast_path_workflow_removed():
    legacy_fast_path = WORKFLOW_DIR / "pr-14-docs-only.yml"
    assert (
        not legacy_fast_path.exists()
    ), "Legacy docs-only fast path must remain removed; Gate owns the behavior"


def test_gate_docs_only_branching_logic():
    gate_workflow = WORKFLOW_DIR / "pr-00-gate.yml"
    assert gate_workflow.exists(), "Gate workflow must remain present"

    config = yaml.safe_load(gate_workflow.read_text(encoding="utf-8"))
    jobs = config.get("jobs") or {}

    detect = jobs.get("detect") or {}
    outputs = detect.get("outputs") or {}
    assert {
        "doc_only",
        "run_core",
        "reason",
    }.issubset(outputs), "Detect job must expose doc_only, run_core, and reason outputs"

    heavy_jobs = {
        "python-ci",
        "docker-smoke",
    }
    for job_name in heavy_jobs:
        job_config = jobs.get(job_name)
        assert job_config, f"{job_name} job missing from Gate workflow"
        condition = job_config.get("if")
        assert condition, f"{job_name} job missing docs-only guard condition"
        assert (
            "needs.detect.outputs.doc_only != 'true'" in condition
        ), f"{job_name} must skip when docs-only"
        assert (
            "needs.detect.outputs.run_core == 'true'" in condition
        ), f"{job_name} must honor run_core toggle"

    gate_job = jobs.get("summary") or {}
    gate_steps = gate_job.get("steps") or []
    needs_verdict_steps = [
        step for step in gate_steps if isinstance(step, dict) and step.get("id") == "needs_verdict"
    ]
    assert (
        needs_verdict_steps
    ), "Summary job must evaluate upstream needs before docs-only fast-pass"
    needs_verdict_step = needs_verdict_steps[0]
    assert needs_verdict_step.get("run") == "python .github/scripts/gate_summary.py --needs-verdict"
    env_block = needs_verdict_step.get("env") or {}
    assert env_block.get("GATE_NEEDS_JSON") == "${{ toJSON(needs) }}"

    docs_only_steps = [
        step for step in gate_steps if isinstance(step, dict) and step.get("id") == "docs_only"
    ]
    assert docs_only_steps, "Summary job must include docs-only handling step"
    docs_only_step = docs_only_steps[0]
    docs_only_condition = docs_only_step.get("if") or ""
    assert (
        "needs.detect.outputs.doc_only == 'true'" in docs_only_condition
    ), "Docs-only step must run only for doc-only changes"
    assert (
        "steps.needs_verdict.outputs.state == 'success'" in docs_only_condition
    ), "Docs-only fast-pass must not run when an upstream Gate job failed"
    needs_verdict_index = gate_steps.index(needs_verdict_step)
    docs_only_index = gate_steps.index(docs_only_step)
    assert (
        needs_verdict_index < docs_only_index
    ), "Needs verdict must run before docs-only fast-pass"

    script_block = ((docs_only_step.get("with") or {}).get("script")) or ""
    assert "require('./.github/scripts/gate-docs-only.js')" in script_block
    assert "handleDocsOnlyFastPass" in script_block

    helper_path = pathlib.Path(".github/scripts/gate-docs-only.js")
    assert helper_path.exists(), "gate-docs-only helper script must exist"
    helper_source = helper_path.read_text(encoding="utf-8")
    expected_snippets = {
        "state output": "state: 'success'",
        "description output": "description: message",
        "fast-pass message": "Gate fast-pass: docs-only change detected; heavy checks skipped.",
    }
    for label, snippet in expected_snippets.items():
        assert snippet in helper_source, f"Docs-only helper script should define {label}"


def test_health_44_pull_requests_do_not_use_repo_variable_fingerprints():
    workflow = WORKFLOW_DIR / "health-44-gate-branch-protection.yml"
    source = workflow.read_text(encoding="utf-8")

    assert '"${GITHUB_EVENT_NAME}" = "pull_request"' in source
    assert "pull-request-no-repo-variable" in source
    assert "--storage repo-variable" in source
    assert source.index("pull-request-no-repo-variable") < source.index("--storage repo-variable")


def test_health_44_admits_only_the_expected_classification_result():
    workflow = WORKFLOW_DIR / "health-44-gate-branch-protection.yml"
    jobs = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]

    assert jobs["classify"]["if"] == "${{ github.event_name == 'pull_request' }}"
    assert jobs["enforce"]["needs"] == "classify"
    assert " ".join(jobs["enforce"]["if"].split()) == (
        "${{ !cancelled() && "
        "((github.event_name != 'pull_request' && needs.classify.result == 'skipped') || "
        "(github.event_name == 'pull_request' && needs.classify.result == 'success' && "
        "needs.classify.outputs.is_docs_only != 'true')) }}"
    )


def test_health_40_sweep_no_longer_calls_health_44():
    """Round-2 A6: the branch-protection leg failed ten Mondays; the self-check drains drift."""
    sweep = yaml.safe_load((WORKFLOW_DIR / "health-40-sweep.yml").read_text(encoding="utf-8"))
    uses = {job.get("uses") for job in sweep["jobs"].values()}
    assert "./.github/workflows/health-44-gate-branch-protection.yml" not in uses
    assert "branch-protection-verify" not in sweep["jobs"]

    selfcheck = yaml.safe_load(
        (WORKFLOW_DIR / "health-40-repo-selfcheck.yml").read_text(encoding="utf-8")
    )
    assert selfcheck["permissions"]["actions"] == "write"
    steps = selfcheck["jobs"]["repo-health"]["steps"]
    apply = next(step for step in steps if step.get("id") == "protection-apply")
    assert apply["if"] == "${{ steps.protection-snapshot.outcome == 'failure' }}"
    assert "gh workflow run health-44-gate-branch-protection.yml" in apply["run"]
    collect = next(step for step in steps if step.get("id") == "collect")
    assert collect["env"]["PROTECTION_APPLY_OUTCOME"] == "${{ steps.protection-apply.outcome }}"
    assert "next scheduled run" not in collect["with"]["script"]


def test_health_40_and_branch_protection_concurrency_use_distinct_keys():
    sweep = yaml.safe_load((WORKFLOW_DIR / "health-40-sweep.yml").read_text(encoding="utf-8"))
    branch_protection = yaml.safe_load(
        (WORKFLOW_DIR / "health-44-gate-branch-protection.yml").read_text(encoding="utf-8")
    )

    def group(workflow, workflow_name, ref):
        concurrency = workflow["concurrency"]
        assert concurrency["cancel-in-progress"] is True
        return (
            concurrency["group"]
            .replace("${{ github.workflow }}", workflow_name)
            .replace("${{ github.ref }}", ref)
            .casefold()
        )

    # A reusable workflow inherits github.workflow from its caller.
    main_ref = "refs/heads/main"
    sweep_group = group(sweep, sweep["name"], main_ref)
    assert sweep_group == "health 40 sweep-refs/heads/main"
    called_group = group(branch_protection, sweep["name"], main_ref)
    direct_group = group(branch_protection, branch_protection["name"], main_ref)
    pull_request_group = group(branch_protection, branch_protection["name"], "refs/pull/5033/merge")

    assert called_group != sweep_group, "Health 40 run 45116596850 reported this deadlock"
    assert len({sweep_group, called_group, direct_group, pull_request_group}) == 4


def test_health_53_scorecard_uses_verified_release_commit():
    workflow = WORKFLOW_DIR / "health-53-scorecard.yml"
    data = yaml.safe_load(workflow.read_text(encoding="utf-8"))
    uses = [step["uses"] for step in data["jobs"]["scorecard"]["steps"] if "uses" in step]
    scorecard_refs = [action for action in uses if action.startswith("ossf/scorecard-action@")]

    assert len(scorecard_refs) == 1
    assert scorecard_refs == ["ossf/scorecard-action@23f22cd43608bae7a1f1fa2603d7314dee9538a5"]


def test_maint_83_bootstrap_uses_published_action_versions():
    workflow = WORKFLOW_DIR / "maint-83-bootstrap-consumer.yml"
    source = workflow.read_text(encoding="utf-8")
    data = yaml.safe_load(source)
    uses = [step["uses"] for step in data["jobs"]["bootstrap"]["steps"] if "uses" in step]

    assert any(
        action.startswith("actions/checkout@v") and action.rsplit("@v", 1)[1].isdigit()
        for action in uses
    )
    assert any(
        action.startswith("actions/setup-python@v") and action.rsplit("@v", 1)[1].isdigit()
        for action in uses
    )


def test_workflow_catalog_lists_all_workflows():
    assert WORKFLOWS_DOC.is_file(), f"Missing workflow catalog: {WORKFLOWS_DOC}"
    drift = check_workflow_inventory(pathlib.Path.cwd())
    assert not drift, drift


def test_workflow_overview_links_to_catalog():
    overview = WORKFLOWS_DOC.with_name("WORKFLOW_SYSTEM.md")
    assert f"]({WORKFLOWS_DOC.name})" in overview.read_text(encoding="utf-8")


def test_workflow_names_match_filename_convention():
    mismatches = {}
    for path in _workflow_paths():
        expected = EXPECTED_NAMES.get(path.name)
        assert expected, f"Missing expected name mapping for {path.name}"
        data = path.read_text(encoding="utf-8").splitlines()
        actual = _extract_name_from_lines(data)
        if actual != expected:
            mismatches[path.name] = actual
    assert not mismatches, f"Workflow name mismatch detected: {mismatches}"


def test_workflow_display_names_are_unique():
    names_to_files: dict[str, list[str]] = {}
    for path in _workflow_paths():
        data = path.read_text(encoding="utf-8").splitlines()
        display_name = _extract_name_from_lines(data).strip()
        assert display_name, f"Workflow {path.name} missing name field"
        names_to_files.setdefault(display_name, []).append(path.name)

    duplicates = {name: files for name, files in names_to_files.items() if len(files) > 1}
    assert not duplicates, f"Duplicate workflow display names detected: {duplicates}"


EXPECTED_NAMES = {
    "agents-model-profile-trial.yml": "Agents Model Profile Trial",
    "agents-autofix-loop.yml": "Agents 67 Autofix Loop",
    "agents-auto-label.yml": "Auto-Label Issues",
    "agents-bot-comment-handler.yml": "Agents Bot Comment Handler",
    "agents-dedup.yml": "Duplicate Detection",
    "agents-guard.yml": "Health 45 Agents Guard",
    "agents-guard-fork-status.yml": "Agents Guard Fork Status Publisher",
    "maint-auto-lock-deps.yml": "Auto-lock dependency PRs",
    "agents-63-issue-intake.yml": "Agents 63 Issue Intake",
    "agents-64-verify-agent-assignment.yml": "Agents 64 Verify Agent Assignment",
    "agents-issue-format-guard.yml": "Agents Issue Format Guard",
    "agents-issue-optimizer.yml": "Agents Issue Optimizer",
    "agents-verifier.yml": "Agents Verifier",
    "agents-verify-to-issue-v2.yml": "Create Issue from Verification (Enhanced)",
    "agents-verify-to-new-pr.yml": "Create New PR from Verification",
    "agents-weekly-metrics.yml": "agents-weekly-metrics",
    "agents-moderate-connector.yml": "Agents 66 Moderate Connector Comments",
    "agents-debug-issue-event.yml": "Agents 65 Debug Issue Event",
    "agents-keepalive-loop.yml": "Agents Keepalive Loop",
    "agents-keepalive-sweep.yml": "Agents Keepalive Sweep",
    "agents-keepalive-loop-reporter.yml": "Keepalive Loop Reporter",
    "agents-keepalive-branch-sync.yml": "Keepalive Branch Sync",
    "agents-keepalive-dispatch-handler.yml": "Keepalive Dispatch Handler",
    # Note: agents-pr-meta.yml, v2, v3 archived to archives/github-actions/2025-12-02-pr-meta-legacy/
    "agents-pr-meta-v4.yml": "Agents PR meta manager",
    "autofix.yml": "CI Autofix Loop",
    "health-40-repo-selfcheck.yml": "Health 40 Repo Selfcheck",
    "health-40-sweep.yml": "Health 40 Sweep",
    "health-42-actionlint.yml": "Health 42 Actionlint",
    "health-44-gate-branch-protection.yml": "Health 44 Gate Branch Protection",
    "health-46-codex-auth-check.yml": "Health 46 Codex Auth Check",
    "health-77-cursor-auth-check.yml": "Health 77 Cursor Auth Check",
    "health-79-muse-auth-check.yml": "Health 79 Muse Auth Check",
    "health-50-security-scan.yml": "Health 50 Security Scan",
    "health-51-zizmor.yml": "Health 51 Actions SAST (zizmor)",
    "health-52-semgrep.yml": "Health 52 Semgrep Scan",
    "health-53-scorecard.yml": "Health 53 Scorecard",
    "maint-45-cosmetic-repair.yml": "Maint 45 Cosmetic Repair",
    "maint-46-post-ci.yml": "Maint 46 Post CI",
    "maint-48-docs-drift-audit.yml": "Maint 48 Docs Drift Audit",
    "maint-87-docs-drift-fix-agent.yml": "Maint 87 Docs Drift Fix Agent",
    "maint-94-interop-refresh-pins.yml": "Maint 94 Interop Refresh Pins",
    "maint-95-interop-recipes.yml": "Maint 95 Interop Recipes",
    "maint-88-verifier-runtime-comparison.yml": "Maint 88 Verifier Runtime Comparison",
    "maint-89-verifier-shadow-report.yml": "Maint 89 Verifier Shadow Report",
    "maint-90-sync-finding-assessment.yml": "Maint 90 Sync Finding Assessment",
    "maint-92-sync-action-versions.yml": "Maint 92 Sync Action Versions",
    "maint-93-sync-pyproject-from-env.yml": "Maint 93 Sync Pyproject from Versions Env",
    "maint-52-validate-workflows.yml": "Maint 52 Validate Workflows",
    "maint-52-sync-dev-versions.yml": "Maint 52 Sync Dev Versions",
    "maint-auto-update-pypi-versions.yml": "Maint Auto-Update PyPI Versions",
    "maint-62-integration-consumer.yml": "Maint 62 Integration Consumer",
    "maint-66-monthly-audit.yml": "Maint 66 Monthly Audit",
    "health-67-integration-sync-check.yml": "Health 67 Integration Sync Check",
    "health-68-consumer-sync-drift.yml": "Health 68 Consumer Sync Drift Check",
    "health-70-validate-sync-manifest.yml": "Health 70 Validate Sync Manifest",
    "health-71-sync-health-check.yml": "Health 71 Sync Health Check",
    "health-72-template-sync.yml": "Health 72 Template Sync",
    "health-73-template-completeness.yml": "Health 73 Template Completeness",
    "health-74-template-drift.yml": "Health 74 Template Drift",
    "health-75-api-rate-diagnostic.yml": "Health 75 API Rate Diagnostic",
    "health-76-codex-cli-freshness.yml": "Health 76 Codex CLI Freshness",
    "health-78-backplane-contract.yml": "Health 78 Backplane Contract Integrity",
    "health-83-dependency-sync-efficiency.yml": "Health 83 Dependency Sync Efficiency",
    "health-84-langsmith-observability.yml": "Health 84 LangSmith Observability",
    "health-85-ci-time-budget.yml": "Health 85 CI Time Budget",
    "maint-68-sync-consumer-repos.yml": "Maint 68 Sync Consumer Repos",
    "maint-69-sync-integration-repo.yml": "Maint 69 Sync Integration Repo",
    "maint-69-sync-labels.yml": "Maint 69 Sync Labels",
    "maint-60-release.yml": "Maint 60 Release",
    "maint-61-release-please.yml": "Maint 61 Release Please",
    "maint-71-auto-fix-integration.yml": "Maint 71 Auto-Fix Integration Test Failures",
    "maint-71-merge-sync-prs.yml": "Merge Sync PRs",
    "maint-74-ledger-base-sync.yml": "Maint 74 Ledger Base Sync",
    "maint-77-model-registry-freshness.yml": "Maint 77 Model Registry Freshness",
    "maint-78-model-evaluation-pilot.yml": "Maint 78 Verifier Model Cost and Quality",
    "maint-79-verifier-corpus-harvest.yml": "Maint 79 Verifier Corpus Harvest",
    "maint-80-langsmith-metrics-dashboard.yml": "Maint 80 LangSmith Metrics Dashboard",
    "maint-82-sync-dependency-campaign.yml": "Maint 82 Sync/Dependency Campaign",
    "maint-83-bootstrap-consumer.yml": "Maint 83 Bootstrap Consumer",
    "maint-72-fix-pr-body-conflicts.yml": "Maint 72 Fix PR Body Conflicts",
    "maint-85-keepalive-durability-export.yml": "Maint 85 Keepalive Durability Export",
    "maint-86-model-promotion-prepare.yml": "Maint 86 Model Promotion Prepare",
    "maint-coverage-guard.yml": "Maint Coverage Guard",
    "maint-91-metrics-retention.yml": "Maint 91 Metrics Retention",
    "pr-00-gate.yml": "Gate",
    "pr-00-gate-fork-status.yml": "Gate Fork Status Publisher",
    "pr-11-ci-smoke.yml": "PR 11 - Minimal invariant CI",
    "pr-46-dependency-repair-contract.yml": "PR 46 Dependency Repair Contract",
    "reusable-10-ci-python.yml": "Reusable 10 Python CI",
    "reusable-11-ci-node.yml": "Reusable 11 Node CI",
    "reusable-12-ci-docker.yml": "Reusable 12 Docker Smoke",
    "reusable-13-cross-repo-smoke.yml": "Reusable 13 Cross-Repo Smoke",
    "reusable-18-autofix.yml": "Reusable 18 Autofix",
    "reusable-19-dependency-repair-contract.yml": "Reusable 19 Dependency Repair Contract",
    "reusable-claude-run.yml": "Reusable Claude Run",
    "reusable-cursor-run.yml": "Reusable Cursor Run",
    "reusable-gemini-run.yml": "Reusable Gemini Run",
    "reusable-muse-run.yml": "Reusable Muse Run",
    "reusable-codex-run.yml": "Reusable Codex Run",
    "reusable-model-profile-trial.yml": "Reusable Model Profile Trial",
    "reusable-20-pr-meta.yml": "Reusable 20 PR Meta",
    "reusable-agents-issue-bridge.yml": "Reusable Agents Issue Bridge",
    "reusable-agents-pr-health.yml": "Reusable Agents PR Health",
    "reusable-agents-verifier.yml": "Reusable Agents Verifier",
    "reusable-bot-comment-handler.yml": "Reusable Bot Comment Handler",
    "reusable-backplane-conformance.yml": "Reusable Backplane Conformance",
    "reusable-pr-context.yml": "Reusable PR Context Fetcher",
    "selftest-reusable-ci.yml": "Selftest: Reusables",
    "selftest-ci.yml": "Selftest CI",
    "health-keepalive-e2e.yml": "Keepalive E2E",
    "maint-39-test-llm-providers.yml": "Maint 39 Test LLM Providers",
    "maint-84-prune-agent-stubs.yml": "Maint 84 Prune Agent Stubs",
}


def test_semgrep_workflow_display_name_mapping():
    """The Semgrep CE scan workflow must carry its canonical display name."""
    assert EXPECTED_NAMES["health-52-semgrep.yml"] == "Health 52 Semgrep Scan"


def test_scorecard_workflow_display_name_mapping():
    """The OpenSSF Scorecard workflow must carry its canonical display name."""
    assert EXPECTED_NAMES["health-53-scorecard.yml"] == "Health 53 Scorecard"
