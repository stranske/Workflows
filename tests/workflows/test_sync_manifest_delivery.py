"""Delivery-channel invariants for .github/sync-manifest.yml (issue #2347).

Background
----------
LangChain helper scripts were being delivered to consumer repos two ways at
once: copy-synced into the consumer tree by ``maint-68-sync-consumer-repos.yml``
*and* fetched at runtime by the consumer-template workflows that use them (which
sparse-checkout ``stranske/Workflows`` ``scripts/langchain`` as a whole directory
and run the script straight from that fetched tree). During the daily sync
window the two channels can disagree for ~30 minutes, a latent version skew.

Fix
---
Every LangChain manifest entry now carries a ``delivery:`` channel:

* ``copy``    -- physically copy-synced into the consumer tree and read from the
  consumer's own working directory at runtime.
* ``runtime`` -- NOT copy-synced; delivered only via the runtime sparse-checkout.

Entries marked ``runtime`` live in the dedicated ``runtime_fetched:`` section,
which is intentionally absent from the section lists processed by the sync
engine and the drift checker, so they are never copied and never drift-probed.

These tests assert the load-bearing invariant: **no manifest entry is both
``delivery: runtime`` and present in a copy-synced section** (that would
re-create the double delivery this issue removes).
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import yaml
from scripts.list_registered_consumer_repos import extract_repos
from scripts.select_consumer_sync_phase import select_phase
from scripts.sync_manifest_compiler import compile_manifest

REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = REPO_ROOT / ".github" / "sync-manifest.yml"
SYNC_WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "maint-68-sync-consumer-repos.yml"
REUSABLE_AUTOFIX_PATH = REPO_ROOT / ".github" / "workflows" / "reusable-18-autofix.yml"
DRIFT_CHECK_PATH = REPO_ROOT / "scripts" / "consumer_sync" / "check_consumer_sync_drift.py"
CANARY_REPOS = (
    "stranske/Travel-Plan-Permission",
    "stranske/trip-planner",
    "stranske/Portable-Alpha-Extension-Model",
)

# Manifest sections whose entries are physically copied into consumer repos by
# maint-68-sync-consumer-repos.yml. Kept in lockstep with that workflow's
# add_target() loop and the per-section sync_file/sync_directory calls. The
# `runtime_fetched:` section is deliberately NOT in this set.
COPY_SYNCED_SECTIONS = (
    "workflows",
    "prompts",
    "scripts",
    "codex_config",
    "copilot_config",
    "templates",
    "actions",
    "docs",
    "llm_config",
    "git_config",
    "issue_templates",
    "user_docs",
)


def _load_manifest() -> dict:
    return yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8")) or {}


def _sources_in_sections(manifest: dict, sections: tuple[str, ...]) -> set[str]:
    sources: set[str] = set()
    for section in sections:
        entries = manifest.get(section)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if isinstance(entry, dict) and entry.get("source"):
                sources.add(str(entry["source"]))
    return sources


def _runtime_sources(manifest: dict) -> set[str]:
    sources: set[str] = set()
    for value in manifest.values():
        if not isinstance(value, list):
            continue
        for entry in value:
            if (
                isinstance(entry, dict)
                and entry.get("delivery") == "runtime"
                and entry.get("source")
            ):
                sources.add(str(entry["source"]))
    return sources


def _run_scope_resolution(
    tmp_path: Path,
    *,
    evidence: list[dict[str, Any]] | None,
    requested_scope: str = "auto",
    input_base_sha: str = "",
    input_head_sha: str = "",
    github_sha: str = "b" * 40,
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    workflow = yaml.safe_load(SYNC_WORKFLOW_PATH.read_text(encoding="utf-8"))
    step = next(
        item
        for item in workflow["jobs"]["prepare"]["steps"]
        if item.get("name") == "Resolve immutable plan scope"
    )
    output_path = tmp_path / "github-output"
    env = os.environ.copy()
    env.update(
        {
            "REQUESTED_SCOPE": requested_scope,
            "INPUT_BASE_SHA": input_base_sha,
            "INPUT_HEAD_SHA": input_head_sha,
            "REQUESTED_PHASE": "promote",
            "CANARY_EVIDENCE_JSON": "" if evidence is None else json.dumps(evidence),
            "GITHUB_SHA": github_sha,
            "GITHUB_OUTPUT": str(output_path),
        }
    )
    completed = subprocess.run(
        ["bash", "-c", step["run"]],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    outputs: dict[str, str] = {}
    if output_path.exists():
        outputs = dict(
            line.split("=", 1) for line in output_path.read_text(encoding="utf-8").splitlines()
        )
    return completed, outputs


def _promotion_evidence(
    *,
    plan_scope: str = "full",
    source_commits: tuple[str, str, str] | None = None,
    base_shas: tuple[str, str, str] | None = None,
) -> list[dict[str, str]]:
    source_commits = source_commits or ("a" * 40,) * 3
    base_shas = base_shas or ("",) * 3
    return [
        {
            "repo": repo,
            "plan_id": "sha256:" + "d" * 64,
            "plan_scope": plan_scope,
            "scope_base_sha": base_shas[index],
            "source_commit": source_commits[index],
        }
        for index, repo in enumerate(CANARY_REPOS)
    ]


def test_no_entry_is_both_runtime_and_copy_synced() -> None:
    """The crux invariant: a runtime-delivered entry must not also be copy-synced."""
    manifest = _load_manifest()
    copy_sources = _sources_in_sections(manifest, COPY_SYNCED_SECTIONS)
    runtime_sources = _runtime_sources(manifest)

    double_delivered = sorted(copy_sources & runtime_sources)
    assert not double_delivered, (
        "These entries are delivery: runtime but still present in a copy-synced "
        f"section (double delivery, the skew this issue removes): {double_delivered}"
    )


def test_workflows_app_installation_grants_runtime_fetched_20261223() -> None:
    """Issue #6094: grants JSON is runtime-fetched for reusable-bot-comment-handler dispatch."""
    manifest = _load_manifest()
    source = "config/workflows_app_installation_permissions.json"

    copy_sources = _sources_in_sections(manifest, COPY_SYNCED_SECTIONS)
    assert source not in copy_sources, f"{source} must not be copy-synced"

    runtime_entries = {
        e["source"]: e
        for e in (manifest.get("runtime_fetched") or [])
        if isinstance(e, dict) and e.get("source")
    }
    assert source in runtime_entries, f"{source} must be declared under runtime_fetched:"
    assert runtime_entries[source].get("delivery") == "runtime"


def test_followup_issue_generator_is_runtime_only() -> None:
    """The proven runtime-fetched langchain script is dropped from copy-sync.

    followup_issue_generator.py is invoked only from a runtime sparse-checkout of
    scripts/langchain in agents-80-pr-event-hub.yml and agents-verify-to-new-pr.yml
    (both check out stranske/Workflows into the workspace root with no `path:`).
    No consumer-delivered workflow reads it from the copy-synced tree.
    """
    manifest = _load_manifest()
    source = "scripts/langchain/followup_issue_generator.py"

    copy_sources = _sources_in_sections(manifest, COPY_SYNCED_SECTIONS)
    assert source not in copy_sources, f"{source} must not be copy-synced"

    runtime_entries = {
        e["source"]: e
        for e in (manifest.get("runtime_fetched") or [])
        if isinstance(e, dict) and e.get("source")
    }
    assert source in runtime_entries, f"{source} must be declared under runtime_fetched:"
    assert runtime_entries[source].get("delivery") == "runtime"


VERIFY_TO_NEW_PR_PATH = ".github/workflows/agents-verify-to-new-pr.yml"
VERIFY_TO_NEW_PR_PYTHON_SCOPE_MARKERS = (
    "const pythonScopePrefix = `Address verification concerns from PR #${prNumber} related to `;",
    "line.startsWith(pythonScopePrefix) && line.endsWith('.')",
)


def test_verify_to_new_pr_copy_sync_delivers_python_scope_dedup() -> None:
    """Maint 68 must copy the consumer template workflow with Python-scope dedup."""
    manifest = _load_manifest()
    copy_sources = _sources_in_sections(manifest, COPY_SYNCED_SECTIONS)
    assert (
        VERIFY_TO_NEW_PR_PATH in copy_sources
    ), f"{VERIFY_TO_NEW_PR_PATH} must stay in a copy-synced manifest section"

    root = REPO_ROOT / VERIFY_TO_NEW_PR_PATH
    template = REPO_ROOT / "templates" / "consumer-repo" / VERIFY_TO_NEW_PR_PATH
    assert (
        root.read_bytes() == template.read_bytes()
    ), "consumer template must match Workflows source before maint-68 can refresh PAEM"
    missing = [
        marker for marker in VERIFY_TO_NEW_PR_PYTHON_SCOPE_MARKERS if marker not in root.read_text()
    ]
    assert not missing, f"{VERIFY_TO_NEW_PR_PATH} missing Python-scope dedup markers: {missing}"


def test_copy_dependent_langchain_scripts_stay_copy_synced() -> None:
    """Regression guard against an over-aggressive future drop.

    The consumer issue optimizer uses the local issue formatter and optimizer.
    It imports scripts.langchain.structured_output from the same tree.
    """
    manifest = _load_manifest()
    copy_sources = _sources_in_sections(manifest, COPY_SYNCED_SECTIONS)
    for required in (
        "scripts/langchain/issue_formatter.py",
        "scripts/langchain/issue_optimizer.py",
        "scripts/langchain/structured_output.py",
    ):
        assert required in copy_sources, (
            f"{required} is a consumer issue optimizer dependency and "
            "must stay in a copy-synced section"
        )


def test_langchain_client_registry_dependency_stays_copy_synced() -> None:
    """The copy-synced LangChain client imports tools.llm_registry in consumers."""
    manifest = _load_manifest()
    copy_sources = _sources_in_sections(manifest, COPY_SYNCED_SECTIONS)

    assert "tools/langchain_client.py" in copy_sources
    assert "tools/llm_registry.py" in copy_sources


def test_all_langchain_entries_have_a_delivery_channel() -> None:
    """Every scripts/langchain/* entry must declare its delivery channel."""
    manifest = _load_manifest()
    missing: list[str] = []
    for value in manifest.values():
        if not isinstance(value, list):
            continue
        for entry in value:
            if not isinstance(entry, dict):
                continue
            source = str(entry.get("source", ""))
            if source.startswith("scripts/langchain/") and entry.get("delivery") not in {
                "copy",
                "runtime",
            }:
                missing.append(source)
    assert (
        not missing
    ), f"scripts/langchain/* entries missing a delivery: channel: {sorted(missing)}"


def test_runtime_fetched_section_is_not_copy_processed() -> None:
    """`runtime_fetched` must not be wired into the sync engine or drift checker.

    If a future change adds `runtime_fetched` to either consumer of the section
    list, entries here would start being copied/drift-probed -- re-introducing the
    double delivery. This test fails loudly in that case.
    """
    sync_text = SYNC_WORKFLOW_PATH.read_text(encoding="utf-8")
    drift_text = DRIFT_CHECK_PATH.read_text(encoding="utf-8")
    assert (
        "runtime_fetched" not in sync_text
    ), "maint-68 must not process the runtime_fetched section (would copy-deliver it)"
    assert (
        "runtime_fetched" not in drift_text
    ), "check_consumer_sync_drift must not probe the runtime_fetched section"


def test_prepare_checkout_includes_manifest_owned_github_roots() -> None:
    """Maint-68 must hash root-owned manifest sources, not stale template copies."""
    workflow = yaml.safe_load(SYNC_WORKFLOW_PATH.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["prepare"]["steps"]
    checkout = next(step for step in steps if step.get("name") == "Checkout")
    sparse_checkout = checkout["with"]["sparse-checkout"]

    # The registry is owned at the Workflows root even though a consumer template
    # copy also exists. Without this root, the manifest compiler silently reads
    # the stale template copy during a sync run.
    assert ".github/agents" in sparse_checkout
    assert ".gitattributes" in {
        line.strip() for line in sparse_checkout.splitlines() if line.strip()
    }


def test_consumer_gitattributes_preserves_windows_launcher_crlf() -> None:
    """The template-owned attributes must retain native Windows line endings."""
    consumer_gitattributes = (
        REPO_ROOT / "templates" / "consumer-repo" / ".gitattributes"
    ).read_text(encoding="utf-8")

    assert "*.cmd text eol=crlf" in consumer_gitattributes.splitlines()


def test_sync_fanout_is_canary_gated_and_promotion_is_plan_bound() -> None:
    workflow = yaml.safe_load(SYNC_WORKFLOW_PATH.read_text(encoding="utf-8"))
    dispatch_inputs = workflow.get("on", workflow.get(True))["workflow_dispatch"]["inputs"]
    prepare = workflow["jobs"]["prepare"]
    sync = workflow["jobs"]["sync"]
    continuation = workflow["jobs"]["continue-delivery"]
    source = SYNC_WORKFLOW_PATH.read_text(encoding="utf-8")

    assert dispatch_inputs["phase"]["default"] == "canary"
    assert set(dispatch_inputs["phase"]["options"]) == {"preview", "canary", "promote"}
    assert "canary_evidence_json" in dispatch_inputs
    assert set(dispatch_inputs["delivery_scope"]["options"]) == {
        "auto",
        "full",
        "source-delta",
    }
    assert "scope_base_sha" in dispatch_inputs
    assert "scope_head_sha" in dispatch_inputs
    assert prepare["outputs"]["phase"] == "${{ steps.repos.outputs.phase }}"
    assert prepare["outputs"]["sync_branch"] == "${{ steps.repos.outputs.sync_branch }}"
    assert prepare["outputs"]["has_plan_items"] == "${{ steps.manifest.outputs.has_plan_items }}"
    assert sync["if"] == (
        "${{ !inputs.no_impact_preview && inputs.native_scope_run_id == '' && "
        "needs.prepare.outputs.phase != 'preview' && "
        "needs.prepare.outputs.has_plan_items == 'true' && "
        "needs.prepare.outputs.refresh_allowed != 'false' && "
        "needs.prepare.outputs.cadence_allowed != 'false' }}"
    )
    assert "scope_consumer_sync_plan.py" in source
    assert prepare["permissions"] == {"contents": "read", "issues": "read"}
    manifest_step = next(
        step
        for step in prepare["steps"]
        if step.get("name") == "Select full or exact source-delta plan"
    )
    assert manifest_step["env"]["GH_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"
    assert "upstream_held_sources" in source
    assert "Validate immutable source reachability" in source
    assert 'git merge-base --is-ancestor "$SOURCE_COMMIT" "$GITHUB_SHA"' in source
    assert "Consumer-sync plan ID: $PLAN_ID" in source
    assert "Source commit: $PLAN_SOURCE_COMMIT" in source
    assert "select_consumer_sync_phase.py" in source
    assert 'sync_branch="sync/workflows-candidate"' in source
    assert 'sync_branch="sync/workflows-delivery"' in source
    assert "const branchName = process.env.SYNC_BRANCH;" in source
    assert "github-token: ${{ steps.workflows_app_token.outputs.token }}" in source
    assert 'branch_name="$SYNC_BRANCH"' in source
    assert "stable_plan_rotation" in source
    assert "expectedStableBranch" in source
    assert "--draft" not in source
    assert "sync:delivery-staging" in source
    assert "sync:delivery-ready" in source
    # Maint 68 only checks that its sync labels exist; labels-core.yml is their definition.
    assert '"workflow:source-sync"' in source
    labels_core = Path(".github/labels-core.yml").read_text(encoding="utf-8")
    assert (
        '- name: workflow:source-sync\n  color: "1d76db"\n'
        "  description: PR source is a sync or maintenance campaign"
    ) in labels_core
    assert "<!-- workflow-source:sync_campaign -->" in source
    assert '--add-label "sync,automated,workflow:source-sync"' in source
    assert '--label "sync,automated,workflow:source-sync"' in source
    continuation_names = [step.get("name") for step in continuation["steps"]]
    assert "Build exact no-change canary evidence" in continuation_names
    assert "Record exact consumer base" in [step.get("name") for step in sync["steps"]]
    assert "immutable_handoff_json: JSON.stringify({" in source
    assert "plan_id: process.env.PLAN_ID" in source
    assert "source_commit: process.env.SOURCE_COMMIT" in source
    assert "canary_baseline_evidence_json" in source
    assert '"consumer_head_sha": os.environ.get("CONSUMER_HEAD_SHA", "")' in source
    assert "autofix: false" in source
    reusable_autofix = REUSABLE_AUTOFIX_PATH.read_text(encoding="utf-8")
    assert '[[ "$head_ref" == sync/workflows-* ]]' in reusable_autofix
    assert "generated sync PR is Maint 71-owned" in reusable_autofix
    assert "release" not in workflow.get("on", workflow.get(True))
    upload = next(
        step for step in prepare["steps"] if step.get("uses") == "actions/upload-artifact@v7"
    )
    download = next(
        step for step in sync["steps"] if step.get("uses") == "actions/download-artifact@v8"
    )
    assert upload["with"]["name"] == "sync-plan-and-prospective-diffs"
    assert download["with"]["name"] == upload["with"]["name"]

    config = json.loads((REPO_ROOT / "config" / "consumer_sync_canaries.json").read_text())
    assert config["schema"] == "workflows.consumer-sync-canaries/v1"
    assert 2 <= len(config["canaries"]) <= 3


def test_full_plan_promotion_preserves_evidence_source_commit(tmp_path: Path) -> None:
    """A later workflow ref must not replace the source authorized by canaries."""
    canary_source = "a" * 40
    later_main = "b" * 40
    completed, outputs = _run_scope_resolution(
        tmp_path,
        evidence=_promotion_evidence(),
        github_sha=later_main,
    )

    assert completed.returncode == 0, completed.stderr
    assert outputs == {
        "plan_scope": "full",
        "scope_base_sha": "",
        "source_commit": canary_source,
    }


def test_source_delta_promotion_preserves_evidence_range(tmp_path: Path) -> None:
    source_commit = "a" * 40
    base_sha = "c" * 40
    completed, outputs = _run_scope_resolution(
        tmp_path,
        evidence=_promotion_evidence(
            plan_scope="source-delta",
            source_commits=(source_commit,) * 3,
            base_shas=(base_sha,) * 3,
        ),
    )

    assert completed.returncode == 0, completed.stderr
    assert outputs == {
        "plan_scope": "source-delta",
        "scope_base_sha": base_sha,
        "source_commit": source_commit,
    }


def test_promotion_without_canary_evidence_fails_closed(tmp_path: Path) -> None:
    completed, outputs = _run_scope_resolution(tmp_path, evidence=None)

    assert completed.returncode != 0
    assert "Promotion requires canary evidence" in completed.stdout
    assert outputs == {}


def test_promotion_rejects_explicit_scope_conflict(tmp_path: Path) -> None:
    completed, outputs = _run_scope_resolution(
        tmp_path,
        evidence=_promotion_evidence(),
        requested_scope="source-delta",
    )

    assert completed.returncode != 0
    assert "does not match promotion evidence scope" in completed.stdout
    assert outputs == {}


def test_promotion_rejects_missing_or_mixed_source_commits(tmp_path: Path) -> None:
    missing, missing_outputs = _run_scope_resolution(
        tmp_path / "missing",
        evidence=_promotion_evidence(source_commits=("",) * 3),
    )
    mixed, mixed_outputs = _run_scope_resolution(
        tmp_path / "mixed",
        evidence=_promotion_evidence(source_commits=("a" * 40, "d" * 40, "a" * 40)),
    )

    assert missing.returncode != 0
    assert "missing or mixed promotion source commit" in missing.stderr
    assert missing_outputs == {}
    assert mixed.returncode != 0
    assert "missing or mixed promotion source commit" in mixed.stderr
    assert mixed_outputs == {}


def test_source_delta_promotion_rejects_missing_or_mixed_bases(tmp_path: Path) -> None:
    missing, missing_outputs = _run_scope_resolution(
        tmp_path / "missing",
        evidence=_promotion_evidence(plan_scope="source-delta"),
    )
    mixed, mixed_outputs = _run_scope_resolution(
        tmp_path / "mixed",
        evidence=_promotion_evidence(
            plan_scope="source-delta",
            base_shas=("c" * 40, "e" * 40, "c" * 40),
        ),
    )

    assert missing.returncode != 0
    assert "missing or mixed source-delta base SHA" in missing.stderr
    assert missing_outputs == {}
    assert mixed.returncode != 0
    assert "missing or mixed source-delta base SHA" in mixed.stderr
    assert mixed_outputs == {}


def test_full_plan_promotion_rejects_source_range_base(tmp_path: Path) -> None:
    completed, outputs = _run_scope_resolution(
        tmp_path,
        evidence=_promotion_evidence(base_shas=("c" * 40,) * 3),
    )

    assert completed.returncode != 0
    assert "Full-plan promotion evidence must not contain a source-range base" in completed.stdout
    assert outputs == {}


def test_maint_71_emits_canary_evidence_with_review_debt() -> None:
    # Canary evidence fields live in the externalized Maint 71 executor JS;
    # the workflow only uploads the artifact path.
    workflow = (REPO_ROOT / ".github" / "workflows" / "maint-71-merge-sync-prs.yml").read_text(
        encoding="utf-8"
    )
    executor = (
        REPO_ROOT / ".github" / "scripts" / "consumer_sync" / "maint71_merge_sync_prs.js"
    ).read_text(encoding="utf-8")
    assert "sync-canary-evidence.json" in workflow
    assert "active_review_thread_count" in executor
    assert "required_check_state" in executor
    assert "plan_id" in executor


def test_maint_71_persists_validated_candidate_evidence_before_merge() -> None:
    workflow_path = REPO_ROOT / ".github" / "workflows" / "maint-71-merge-sync-prs.yml"
    workflow = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    dispatch_inputs = workflow.get("on", workflow.get(True))["workflow_dispatch"]["inputs"]
    steps = workflow["jobs"]["merge_sync_prs"]["steps"]
    names = [step.get("name") for step in steps]

    assert "active_sync_hash" in dispatch_inputs
    assert "immutable_handoff_json" in dispatch_inputs
    assert "canary_baseline_evidence_json" in dispatch_inputs
    assert "sync_hash" not in dispatch_inputs
    resolve_index = names.index("Resolve immutable handoff inputs")
    candidate_mode_index = names.index("Resolve candidate evidence mode")
    assert resolve_index < candidate_mode_index
    collect_index = names.index("Collect and validate canary evidence before merge")
    persist_index = names.index("Persist pre-merge canary evidence")
    merge_index = names.index("Check and merge sync PRs")
    authorize_index = names.index("Authorize exact-head fleet commit")
    campaign_commit_index = names.index("Commit prepared sync campaign")
    assert resolve_index < collect_index < persist_index < merge_index
    assert merge_index < authorize_index < campaign_commit_index
    assert steps[persist_index]["with"]["name"] == "sync-canary-evidence-premerge"
    assert steps[persist_index]["with"]["if-no-files-found"] == "error"
    merge_condition = steps[merge_index]["if"]
    assert "steps.repos.outcome == 'success'" in merge_condition
    assert "steps.candidate_mode.outcome == 'success'" in merge_condition

    source = workflow_path.read_text(encoding="utf-8")
    assert 'AUTO_MERGE_INPUT: "false"' in source
    assert 'EVIDENCE_ONLY_INPUT: "true"' in source
    assert "ACTIVE_SYNC_HASH_INPUT" in source
    assert "github.event.client_payload.active_sync_hash" in source
    assert "github.event.client_payload.sync_hash" in source
    assert "CANDIDATE_EVIDENCE_AUTHORIZED" in source
    assert "steps.candidate_evidence_validation.outputs.authorized" in source
    assert "CANDIDATE_ARTIFACT_RESULT" in source
    assert "sync-campaign-commit-authorization.json" in source
    assert "EXPECTED_PLAN_ID_INPUT" in source
    assert "EXPECTED_SOURCE_COMMIT_INPUT" in source
    assert "CANARY_BASELINE_EVIDENCE_JSON" in source
    assert "actions/github-script@3a2844b7e9c422d3c10d287c895573f7108da1b3" in source
    assert "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9" in source


def test_maint68_reuses_stable_delivery_pr_without_resetting_an_unchanged_head() -> None:
    """Stable PRs retain review state unless Maint 68 actually changes the head."""
    source = SYNC_WORKFLOW_PATH.read_text(encoding="utf-8")

    credential_idx = source.index('git config credential.helper "$credential_helper"')
    fetch_idx = source.index('git fetch origin "$branch_name"')
    assert credential_idx < fetch_idx

    assert 'git fetch origin "$branch_name"' in source
    assert 'existing_base=$(git merge-base "$existing_head" "$base_sha")' in source
    assert 'existing_tree=$(git rev-parse "${existing_head}^{tree}")' in source
    assert "desired_tree_hash=$(git write-tree)" in source
    assert "existing_refreshable=false" in source
    assert "parseDeliveryRecord" in source
    assert "mergeEligibility" in source
    assert "status=existing_pr_not_refreshable" in source
    assert '[ "$existing_refreshable" = "true" ]' in source
    assert '[ "$existing_base" = "$base_sha" ]' in source
    assert '[ "$existing_tree" = "$desired_tree_hash" ]' in source
    assert '[ "$existing_verified" = "true" ]' in source
    assert "matching_existing=true" in source
    assert "migrating_legacy_lifecycle=true" in source
    assert "migrating its legacy metadata into the staged delivery lifecycle" in source
    assert "preserving its review lifecycle" in source
    assert "delivery_state=$(jq -r" in source
    assert "hold_ready_pr()" in source
    assert "--json state,headRefOid,isDraft,autoMergeRequest" in source
    assert 'gh pr ready "$pr_number"' in source
    assert 'gh pr merge "$pr_number" --disable-auto' in source
    assert "pr_has_auto_merge=$(jq -r '.autoMergeRequest != null'" in source
    assert source.count('hold_ready_pr "$existing_pr" "$existing_head"') == 2
    assert 'gh pr ready "$existing_pr" --undo' not in source
    assert '--force-with-lease="refs/heads/$branch_name:$existing_head"' in source
    assert source.count("--json number,headRefName,isCrossRepository") == 2
    assert source.count(".isCrossRepository == false") == 2
    commit_push_guard = source.index('if [ "$matching_existing" != "true" ]; then')
    assert (
        source.index(
            "create_signed_sync_commit.js",
            commit_push_guard,
        )
        > commit_push_guard
    )
    assert "actions/create-github-app-token@acaece7d8da19e4b5d04e168913c70a76932682e # v3" in source
    assert "permission-contents: write" in source
    assert "permission-pull-requests: read" in source
    assert "permission-workflows: write" in source
    assert "gh api" not in source
    assert 'git config user.name "github-actions[bot]"' not in source
    assert "published_verified=$(jq -r" in source
    assert "published_reason=$(jq -r" in source
    source_lines = source.splitlines()
    signed_helper_lines = [
        index for index, line in enumerate(source_lines) if "create_signed_sync_commit.js" in line
    ]
    assert len(signed_helper_lines) == 4
    assert all(
        source_lines[index - 1].strip() == 'GH_TOKEN="$SIGNED_COMMIT_TOKEN" node \\'
        for index in signed_helper_lines
    )
    assert "existing_verification=$(node" not in source
    assert "published_verification=$(node" not in source
    assert 'head_observed_sha="$signed_commit_sha"' in source
    assert "head_observed_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)" in source
    assert '--arg head_observed_sha "$head_observed_sha"' in source
    assert '--arg head_observed_at "$head_observed_at"' in source
    assert (
        source.index(
            '--force-with-lease="refs/heads/$branch_name:$existing_head"',
            commit_push_guard,
        )
        > commit_push_guard
    )


def test_maint71_anchors_review_window_to_producer_head_observation() -> None:
    source = Path(".github/scripts/consumer_sync/maint71_merge_sync_prs.js").read_text(
        encoding="utf-8"
    )

    assert "selection.deliveryRecord?.head_observed_sha === pr.head.sha" in source
    assert "selection.deliveryRecord.head_observed_at" in source
    assert "observed_sha: pr?.head?.observed_sha" in source
    assert "observed_at: pr?.head?.observed_at" in source
    assert "selectedHeadCommit?.committer?.date" not in source


def test_maint71_holds_ready_delivery_before_staging_mutations() -> None:
    source = Path(".github/scripts/consumer_sync/maint71_merge_sync_prs.js").read_text(
        encoding="utf-8"
    )

    helper = source.index("async function holdReadyStableDelivery")
    disable = source.index("disablePullRequestAutoMerge", helper)
    ready = source.index("markPullRequestReadyForReview", disable)
    verification = source.index("Auto-merge remains enabled", ready)
    begin = source.index("async function beginStableDeliveryReview", verification)
    restage = source.index("async function restageStableDelivery", begin)
    assert helper < disable < ready < verification < begin < restage
    assert (
        "await holdReadyStableDelivery({ owner, repo, pr, expectedRecord: record });"
        in source[begin:restage]
    )
    assert "const latestBody = replaceDeliveryRecord(latest.body || '', {" in source[begin:restage]
    assert (
        "const current = await holdReadyStableDelivery({ owner, repo, pr, expectedRecord: record });"
        in source[restage:]
    )


def test_gate_and_shared_mergers_hold_mutable_stable_deliveries() -> None:
    gate = (REPO_ROOT / ".github" / "workflows" / "pr-00-gate.yml").read_text(encoding="utf-8")
    template_gate = (
        REPO_ROOT / "templates" / "consumer-repo" / ".github" / "workflows" / "pr-00-gate.yml"
    ).read_text(encoding="utf-8")
    seal_action = (
        REPO_ROOT / ".github" / "actions" / "generated-delivery-seal" / "action.yml"
    ).read_text(encoding="utf-8")
    seal_check = (
        REPO_ROOT / ".github" / "actions" / "generated-delivery-seal" / "check.js"
    ).read_text(encoding="utf-8")
    gate_summary = (REPO_ROOT / ".github" / "scripts" / "gate_summary.py").read_text(
        encoding="utf-8"
    )
    merger_guard = (REPO_ROOT / ".github" / "scripts" / "runtime_ac_merge_guard.js").read_text(
        encoding="utf-8"
    )

    assert "generated-delivery-seal" in gate
    action_ref = (
        "stranske/Workflows/.github/actions/generated-delivery-seal"
        "@b9310ccb83f073b38c5f1150bdf3145f05620b4c"
    )
    assert action_ref in gate
    assert action_ref in template_gate
    assert (
        "uses: ./.github/actions/path-classifier"
        not in gate.split("generated-delivery-seal:", 1)[1].split("\n  python-ci:", 1)[0]
    )
    assert "using: composite" in seal_action
    assert "requireSealed: true" in seal_check
    assert "pullRequest?.head?.sha" in seal_check
    assert "DELIVERY_SEAL_RESULT" in gate
    assert "sync/workflows-delivery" in gate_summary
    assert "sealed_head_sha" in gate_summary
    assert "sync:delivery-staging" in merger_guard
    assert "allowSealedSyncDelivery" in merger_guard


def test_delivery_lease_contract_is_copy_synced_with_the_gate() -> None:
    manifest = _load_manifest()
    copy_sources = _sources_in_sections(manifest, COPY_SYNCED_SECTIONS)
    source = ".github/scripts/sync_pr_lease_contract.js"

    assert source in copy_sources
    assert (REPO_ROOT / "templates" / "consumer-repo" / source).read_bytes() == (
        REPO_ROOT / source
    ).read_bytes()


def _skip_repo_reasons(entry: dict) -> dict[str, str]:
    """Map repo -> reason for an entry's skip_repos, tolerating bare-string rules."""
    reasons: dict[str, str] = {}
    for rule in entry.get("skip_repos") or []:
        if isinstance(rule, dict):
            reasons[str(rule.get("repo"))] = str(rule.get("reason") or "")
        elif isinstance(rule, str):
            reasons[rule] = ""
    return reasons


def test_fine_art_archive_context_files_are_skip_synced() -> None:
    """Regression for Workflows#3275: sync commit faee7246 (2026-08-25) overwrote
    Fine-Art-Archive's AGENTS.md and CLAUDE.md, deleting 60 lines of repo-owned
    guidance, because the docs section is overwrite-synced and neither entry named
    the repo in skip_repos. Both entries must skip stranske/Fine-Art-Archive, and
    the reason must cite the incident commit so the rule stays auditable."""
    manifest = _load_manifest()
    docs = manifest.get("docs") or []
    for source in ("AGENTS.md", "CLAUDE.md"):
        entries = [
            entry for entry in docs if isinstance(entry, dict) and entry.get("source") == source
        ]
        assert len(entries) == 1, f"expected exactly one docs entry for {source}"
        reasons = _skip_repo_reasons(entries[0])
        assert "stranske/Fine-Art-Archive" in reasons, (
            f"{source}: stranske/Fine-Art-Archive missing from skip_repos - the next "
            "template sync would overwrite the consumer's repo-owned guidance again "
            "(incident faee7246, Workflows#3275)"
        )
        assert (
            "faee7246" in reasons["stranske/Fine-Art-Archive"]
        ), f"{source}: the Fine-Art-Archive skip reason must cite incident commit faee7246"


def test_retired_capability_helper_is_removed_with_its_composer() -> None:
    """A full sync must not remove the dependency while retaining its importer."""
    manifest = _load_manifest()
    targets = {entry["target"] for entry in manifest.get("removals", [])}
    assert {
        ".github/scripts/keepalive_prompt_composer.js",
        ".github/scripts/capability_bundle.js",
    } <= targets
    assert ".github/scripts/capability_bundle.js" not in _sources_in_sections(
        manifest, COPY_SYNCED_SECTIONS
    )
    assert (REPO_ROOT / ".github/scripts/capability_bundle.js").is_file()


TREND_TESTED_REMOVAL_SKIP_TARGETS = {
    ".github/scripts/checkout_source.js": "checkout_source.test.js",
    ".github/scripts/agents_belt_scan.js": "agents-belt-scan.test.js",
    ".github/scripts/agents_pr_meta_keepalive.js": "agents-pr-meta-keepalive.test.js",
}


def test_trend_tested_helpers_skip_removal_while_other_consumers_retire_them() -> None:
    """Regression for Workflows#5527 / Trend_Model_Project#6265:
    Trend_Model_Project retains receiver-owned `.github/scripts/__tests__` suites
    that require these three helpers at file scope. Each helper must stay out of
    copy-synced sections, remain in `removals:` for other consumers, and skip
    `stranske/Trend_Model_Project` with an explicit test-suite citation."""
    manifest = _load_manifest()
    copy_sources = _sources_in_sections(manifest, COPY_SYNCED_SECTIONS)
    removals = [entry for entry in (manifest.get("removals") or []) if isinstance(entry, dict)]

    for target, suite_name in TREND_TESTED_REMOVAL_SKIP_TARGETS.items():
        assert target not in copy_sources, f"{target} must not be copy-synced"
        matching = [entry for entry in removals if entry.get("target") == target]
        assert len(matching) == 1, f"expected exactly one removal entry for {target}"
        reasons = _skip_repo_reasons(matching[0])
        assert "stranske/Trend_Model_Project" in reasons, (
            f"{target}: stranske/Trend_Model_Project missing from removal skip_repos "
            f"(breaks {suite_name} with MODULE_NOT_FOUND; Workflows#5527)"
        )
        assert suite_name in reasons["stranske/Trend_Model_Project"]

    compiled = compile_manifest(MANIFEST_PATH, repo_root=REPO_ROOT).to_plan()
    registered = extract_repos(SYNC_WORKFLOW_PATH, require_block=True)
    canaries = json.loads(
        (REPO_ROOT / "config" / "consumer_sync_canaries.json").read_text(encoding="utf-8")
    )["canaries"]
    preview = select_phase(
        compiled,
        phase="preview",
        registered_repos=registered,
        canaries=canaries,
    )
    for row in preview["prospective_diffs"]:
        affected = set(row["affected_paths"])
        for target in TREND_TESTED_REMOVAL_SKIP_TARGETS:
            assert (target in affected) == (row["repo"] != "stranske/Trend_Model_Project")


TRIP_PLANNER_PYTHON_315_SKIP_ENTRIES = (
    (
        "workflows",
        ".github/workflows/backplane-conformance.yml",
        "test_backplane_conformance_python.py",
    ),
    ("templates", ".github/workflows/ci-python-versions.env", "3.15"),
)


def test_trip_planner_python_315_surfaces_are_skip_synced() -> None:
    """Regression for Workflows#5848 / trip-planner#2098:
    trip-planner enforces Python >=3.15,<3.16 and pins emit-reference-run to 3.15.
    Overwrite-syncing the shared 3.14 backplane-conformance.yml and
    ci-python-versions.env broke emit-reference-run and
    tests/test_backplane_conformance_python.py. Both entries must skip
    stranske/trip-planner while continuing to sync to all other registered consumers."""
    manifest = _load_manifest()
    for section, source, expected_token in TRIP_PLANNER_PYTHON_315_SKIP_ENTRIES:
        entries = [
            entry
            for entry in (manifest.get(section) or [])
            if isinstance(entry, dict) and entry.get("source") == source
        ]
        assert len(entries) == 1, f"expected exactly one {section} entry for {source}"
        reasons = _skip_repo_reasons(entries[0])
        assert "stranske/trip-planner" in reasons, (
            f"{source}: stranske/trip-planner missing from skip_repos - the next "
            "template sync would revert trip-planner's Python 3.15 pin to 3.14 "
            "(Workflows#5848)"
        )
        assert "3.15" in reasons["stranske/trip-planner"]
        assert expected_token in reasons["stranske/trip-planner"]

    compiled = compile_manifest(MANIFEST_PATH, repo_root=REPO_ROOT).to_plan()
    registered = extract_repos(SYNC_WORKFLOW_PATH, require_block=True)
    canaries = json.loads(
        (REPO_ROOT / "config" / "consumer_sync_canaries.json").read_text(encoding="utf-8")
    )["canaries"]
    preview = select_phase(
        compiled,
        phase="preview",
        registered_repos=registered,
        canaries=canaries,
    )
    assert any(row["repo"] == "stranske/trip-planner" for row in preview["prospective_diffs"])
    for row in preview["prospective_diffs"]:
        affected = set(row["affected_paths"])
        for _, target, _ in TRIP_PLANNER_PYTHON_315_SKIP_ENTRIES:
            assert (target in affected) == (row["repo"] != "stranske/trip-planner")


def _run_maint68_detect_and_apply(
    workdir: Path,
    *,
    plan: dict[str, Any],
    repo: str,
    consumer_files: dict[str, str],
) -> tuple[Path, set[str], str]:
    """Execute maint-68's actual 'Detect and apply changes' step in workdir."""
    workflow = yaml.safe_load(SYNC_WORKFLOW_PATH.read_text(encoding="utf-8"))
    step = next(
        item
        for item in workflow["jobs"]["sync"]["steps"]
        if item.get("name") == "Detect and apply changes"
    )
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "manifest.json").write_text(json.dumps(plan), encoding="utf-8")
    (workdir / "workflows").symlink_to(REPO_ROOT, target_is_directory=True)
    (workdir / ".product-edit-tools").symlink_to(REPO_ROOT, target_is_directory=True)
    consumer = workdir / "consumer"
    consumer.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=consumer, check=True)
    for rel_path, content in consumer_files.items():
        dst = consumer / rel_path
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content, encoding="utf-8")
    if consumer_files:
        subprocess.run(["git", "add", *consumer_files], cwd=consumer, check=True)
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.com",
                "commit",
                "-q",
                "-m",
                "seed",
            ],
            cwd=consumer,
            check=True,
        )
    github_output = workdir / "github-output"
    github_output.write_text("", encoding="utf-8")
    result = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", step["run"]],
        cwd=workdir,
        env={
            **os.environ,
            "CURRENT_REPO": repo,
            "DRY_RUN": "false",
            "FORCE": "true",
            "GITHUB_OUTPUT": str(github_output),
        },
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"maint-68 sync failed:\n{result.stdout}\n{result.stderr}"
    targets = set((workdir / "sync_targets.txt").read_text(encoding="utf-8").splitlines())
    summary = (workdir / "sync_summary.md").read_text(encoding="utf-8")
    return consumer, targets, summary


def test_maint68_detect_and_apply_preserves_trip_planner_python_315_pins(
    tmp_path: Path,
) -> None:
    """End-to-end regression for Workflows#5848 / trip-planner#2098:
    running maint-68's actual 'Detect and apply changes' step (even under FORCE=true)
    must leave stranske/trip-planner's Python 3.15 backplane-conformance.yml and
    ci-python-versions.env untouched and out of sync_targets.txt, while still syncing
    the shared 3.14 templates into standard consumers such as stranske/Template."""
    plan = compile_manifest(MANIFEST_PATH, repo_root=REPO_ROOT).to_plan()
    template_backplane = (
        REPO_ROOT
        / "templates"
        / "consumer-repo"
        / ".github"
        / "workflows"
        / "backplane-conformance.yml"
    ).read_text(encoding="utf-8")
    trip_planner_backplane = template_backplane.replace(
        "python-version: '3.14'",
        "python-version: '3.15'",
        1,
    )
    assert "python-version: '3.15'" in trip_planner_backplane
    trip_planner_env = "CI_PYTHON_VERSIONS=3.15\nCI_PYTHON_VERSION=3.15\n"
    seeded_files = {
        ".github/workflows/backplane-conformance.yml": trip_planner_backplane,
        ".github/workflows/ci-python-versions.env": trip_planner_env,
    }

    tp_consumer, tp_targets, tp_summary = _run_maint68_detect_and_apply(
        tmp_path / "trip-planner",
        plan=plan,
        repo="stranske/trip-planner",
        consumer_files=seeded_files,
    )
    synced_backplane = yaml.safe_load(
        (tp_consumer / ".github" / "workflows" / "backplane-conformance.yml").read_text(
            encoding="utf-8"
        )
    )
    setup_steps = [
        s
        for s in synced_backplane["jobs"]["emit-reference-run"]["steps"]
        if "setup-python" in str(s.get("uses", ""))
    ]
    assert len(setup_steps) == 1
    assert str(setup_steps[0]["with"]["python-version"]) == "3.15"
    assert (tp_consumer / ".github" / "workflows" / "ci-python-versions.env").read_text(
        encoding="utf-8"
    ) == trip_planner_env
    for _, target, _ in TRIP_PLANNER_PYTHON_315_SKIP_ENTRIES:
        assert target not in tp_targets
        assert f"- {target}:" in tp_summary

    template_seeded = {
        ".github/workflows/backplane-conformance.yml": template_backplane,
        ".github/workflows/ci-python-versions.env": "CI_PYTHON_VERSIONS=3.14\nCI_PYTHON_VERSION=3.14\n",
    }
    tpl_consumer, tpl_targets, _ = _run_maint68_detect_and_apply(
        tmp_path / "template",
        plan=plan,
        repo="stranske/Template",
        consumer_files=template_seeded,
    )
    tpl_backplane = yaml.safe_load(
        (tpl_consumer / ".github" / "workflows" / "backplane-conformance.yml").read_text(
            encoding="utf-8"
        )
    )
    tpl_setup_steps = [
        s
        for s in tpl_backplane["jobs"]["emit-reference-run"]["steps"]
        if "setup-python" in str(s.get("uses", ""))
    ]
    assert str(tpl_setup_steps[0]["with"]["python-version"]) == "3.14"
    assert "CI_PYTHON_VERSION=3.14" in (
        tpl_consumer / ".github" / "workflows" / "ci-python-versions.env"
    ).read_text(encoding="utf-8")
    for _, target, _ in TRIP_PLANNER_PYTHON_315_SKIP_ENTRIES:
        assert target in tpl_targets


def test_retired_lms_promotion_stops_before_selecting_any_writer(tmp_path: Path) -> None:
    workflow = yaml.safe_load(SYNC_WORKFLOW_PATH.read_text(encoding="utf-8"))
    step = next(
        item
        for item in workflow["jobs"]["prepare"]["steps"]
        if item.get("name") == "Build phase-gated repo matrix"
    )
    output = tmp_path / "github-output"
    run = subprocess.run(
        ["bash", "-e", "-c", step["run"].replace("${{ github.event_name }}", "workflow_dispatch")],
        cwd=tmp_path,
        env={
            **os.environ,
            "COMPILED_PLAN_ID": "sha256:85d52756110e5b601217807165f26daad2dcf0f8f9d50a6df6c84e184882a2f1",
            "REQUESTED_PHASE": "promote",
            "REPOS_INPUT": "stranske/learning-management-system",
            "GITHUB_OUTPUT": str(output),
        },
        check=False,
        capture_output=True,
        text=True,
    )
    assert run.returncode == 2
    assert output.read_text() == "input_refusal=retired_lms_pr46_delivery\n"
    assert not (tmp_path / "sync-phase-selection.json").exists()
    assert not SYNC_WORKFLOW_PATH.with_name("maint-68-lms-pr46-handoff.yml").exists()
