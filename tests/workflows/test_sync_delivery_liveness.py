import ast
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import yaml


def _maint68_result_script() -> str:
    repo_root = Path(__file__).resolve().parents[2]
    workflow = yaml.load(
        (repo_root / ".github/workflows/maint-68-sync-consumer-repos.yml").read_text(),
        Loader=yaml.BaseLoader,
    )
    code = next(
        step["run"]
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
        if step.get("name") == "Write sync result artifact"
    )
    return code.split("<< 'RESULT_SCRIPT'\n", 1)[1].split("\nRESULT_SCRIPT", 1)[0]


def _maint68_step_script(step_name: str, marker: str) -> str:
    root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load(
        (root / ".github/workflows/maint-68-sync-consumer-repos.yml").read_text(encoding="utf-8")
    )
    code = next(
        step["run"]
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
        if step.get("name") == step_name
    )
    return code.split(f"<< '{marker}'\n", 1)[1].split(f"\n{marker}", 1)[0]


def _top_level_concurrency(source: str) -> tuple[str, str]:
    workflow = yaml.load(source, Loader=yaml.BaseLoader)
    concurrency = workflow.get("concurrency", {})
    assert "group" in concurrency, "workflow must declare the stable-PR writer concurrency contract"
    assert concurrency["queue"] == "max", "an arriving writer must preserve pending deliveries"
    return concurrency["group"], concurrency["cancel-in-progress"]


def test_maint68_and_maint71_serialize_stable_pr_writers_across_final_read_patch_window():
    maint68 = Path(".github/workflows/maint-68-sync-consumer-repos.yml").read_text()
    maint71 = Path(".github/workflows/maint-71-merge-sync-prs.yml").read_text()
    maint68_group, maint68_cancel = _top_level_concurrency(maint68)
    maint71_group, maint71_cancel = _top_level_concurrency(maint71)

    maint68_writer_group = "consumer-sync-stable-pr-writers-${{ github.repository }}"
    assert maint68_group == (
        "${{ (inputs.no_impact_preview || inputs.native_scope_run_id) && "
        "format('consumer-sync-receipt-{0}', github.run_id) || "
        "format('consumer-sync-stable-pr-writers-{0}', github.repository) }}"
    )
    # Maint 71 keeps every writer run in the shared group; only the request-only
    # reassessment event (no body/head write) is routed to its own group so the next
    # Maint 82 dispatch cannot silently replace a queued request (2026-11-06).
    # Guard recovery remains a writer even when a reusable caller inherits that event.
    assert maint71_group == (
        "${{ inputs.agents_guard_recovery_json == '' && "
        "github.event.action == 'maint71-review-reassessment' && "
        "format('maint71-review-reassessment-dispatch-{0}', github.repository) || "
        "format('consumer-sync-stable-pr-writers-{0}', github.repository) }}"
    )
    maint71_writer_group = "consumer-sync-stable-pr-writers-${{ github.repository }}"
    assert maint68_cancel == maint71_cancel == "false"
    for partition in (
        "github.workflow",
        "github.ref",
        "active_sync_hash",
        "sync_hash",
        "phase",
        "plan",
        "generation",
        "head",
    ):
        assert partition not in maint68_group
        assert partition not in maint71_group

    # Model GitHub's repository-scoped concurrency semantics with the group
    # parsed from production YAML. Maint 68 is queued precisely after Maint 71's
    # final identity read; it must not reach its read/write section until Maint
    # 71 releases the shared group after PATCH.
    locks: dict[str, threading.Lock] = {}
    final_read = threading.Event()
    release_maint71 = threading.Event()
    maint68_attempting = threading.Event()
    maint68_mutated = threading.Event()

    def group_lock(group: str) -> threading.Lock:
        return locks.setdefault(group, threading.Lock())

    def maint71_writer() -> None:
        with group_lock(maint71_writer_group):
            final_read.set()
            assert release_maint71.wait(timeout=2)

    def maint68_writer() -> None:
        assert final_read.wait(timeout=2)
        maint68_attempting.set()
        with group_lock(maint68_writer_group):
            maint68_mutated.set()

    lifecycle = threading.Thread(target=maint71_writer)
    refresh = threading.Thread(target=maint68_writer)
    lifecycle.start()
    refresh.start()
    assert maint68_attempting.wait(timeout=2)
    assert not maint68_mutated.wait(timeout=0.05)
    release_maint71.set()
    lifecycle.join(timeout=2)
    refresh.join(timeout=2)
    assert not lifecycle.is_alive()
    assert not refresh.is_alive()
    assert maint68_mutated.is_set()


def test_maint68_receipt_preview_never_enters_delivery_jobs():
    source = Path(".github/workflows/maint-68-sync-consumer-repos.yml").read_text()
    workflow = yaml.load(source, Loader=yaml.BaseLoader)
    jobs = workflow["jobs"]
    title = workflow["run-name"]
    assert title.startswith(
        "${{ inputs.no_impact_preview && 'Maint 68 verified no-impact preview' || "
    )
    assert (
        "format('Maint 68 {0} {1}', inputs.phase || 'canary', inputs.delivery_scope || 'auto')"
        in title
    )
    assert title.count("${{ !inputs.no_impact_preview && !inputs.native_scope_run_id && ") == 5
    assert "(!inputs.no_impact_preview && !inputs.native_scope_run_id && format('source=" in title
    receipt = jobs["verify-scope-receipt"]
    assert "github.event_name == 'workflow_dispatch'" in receipt["if"]
    assert "inputs.native_scope_run_id != ''" in receipt["if"]
    assert "github.event.repository.default_branch" in receipt["if"]
    assert receipt["permissions"] == {"actions": "read", "contents": "read"}
    assert "secrets." not in str(receipt)
    for action in (step["uses"] for step in receipt["steps"] if "uses" in step):
        pin = action.partition("@")[2]
        assert len(pin) == 40 and set(pin) <= set("0123456789abcdef"), action
    assert "env: {}" in receipt["steps"][1]["with"]["script"]
    assert "readNoImpactPreview" in receipt["steps"][1]["with"]["script"]
    assert "qualifySourceDelta" in receipt["steps"][1]["with"]["script"]
    assert workflow["permissions"] == {"contents": "read"}
    assert jobs["prepare"]["steps"][0]["if"] == "inputs.no_impact_preview"
    for name, job in jobs.items():
        if name != "prepare":
            assert "!inputs.no_impact_preview" in job["if"], name
    for name, job in jobs.items():
        if name != "verify-scope-receipt":
            assert "inputs.native_scope_run_id == ''" in job["if"], name


def test_stable_writer_concurrency_documents_pending_replacement_and_replay():
    maintenance_guide = Path("docs/ops/CONSUMER_REPO_MAINTENANCE.md").read_text()
    topology_guide = Path("docs/ci/WORKFLOWS.md").read_text()
    maint82 = Path(".github/workflows/maint-82-sync-dependency-campaign.yml").read_text()

    assert "`queue: max` to retain pending deliveries" in maintenance_guide
    assert "`queue: max`" in topology_guide
    assert "rerun" in maintenance_guide
    assert "the original normal selector with the same immutable inputs" in maintenance_guide
    assert "persisted transient handoffs" in maintenance_guide
    assert "not a lossless cross-workflow queue" in topology_guide
    assert "consumer-sync-stable-pr-writers-${{ github.repository }}" in topology_guide
    assert "planMaint71Continuations" in maint82
    assert "Dispatch due Maint 71 continuations" in maint82


def test_maint71_has_proof_bound_review_resolution_and_exact_evidence_promotion():
    workflow = Path(".github/workflows/maint-71-merge-sync-prs.yml").read_text()
    executor = Path(".github/scripts/consumer_sync/maint71_merge_sync_prs.js").read_text()
    maintenance_guide = Path("docs/ops/CONSUMER_REPO_MAINTENANCE.md").read_text()
    campaign_contract = Path("docs/ops/SYNC_DEPENDENCY_CAMPAIGN.md").read_text()

    assert "review_resolution_json:" in workflow
    assert "github.event.client_payload.review_resolution_json" not in workflow
    assert "Apply proof-bound candidate review resolutions" in workflow
    assert 'RESOLUTION_ONLY_INPUT: "true"' in workflow
    assert "Validate complete pre-merge canary evidence" in workflow
    assert "CANDIDATE_EVIDENCE_AUTHORIZED:" in workflow
    assert "steps.candidate_evidence_validation.outputs.authorized" in workflow
    promotion = workflow.split("      - name: Promote complete exact-plan canary evidence")[1]
    assert "steps.candidate_evidence_validation.outputs.authorized" not in promotion
    assert "steps.merge_artifact.outcome == 'success'" in promotion
    assert "PREPARE_ONLY_INPUT:" in workflow
    assert "CAMPAIGN_COMMIT_AUTHORIZATION_JSON:" in workflow
    assert "Authorize exact-head fleet commit" in workflow
    assert "Commit prepared sync campaign" in workflow
    assert "dryRun && !resolutionOnly" in executor
    assert "workflows-sync-review-resolution/v1" in executor
    assert "resolveReviewThread" in executor
    assert "source_fix_not_in_delivery_source" in executor
    assert "candidatePromotionDecision" in executor
    assert "await dispatchCanaryPromotion({" in workflow
    assert "candidateRefreshDecision" in workflow
    assert "deliveryRefreshDecision" in workflow
    assert "Refresh stale candidate bases" in workflow
    assert "Refresh stale delivery bases" in workflow
    candidate_refresh = workflow.split("      - name: Refresh stale candidate bases")[1].split(
        "      - name: Refresh stale delivery bases"
    )[0]
    assert "await dispatchCandidateRefreshFromReport({" in candidate_refresh
    assert "trustedActors:" in candidate_refresh
    assert "withRetry, context, core, report" in candidate_refresh
    assert "createWorkflowDispatch" not in candidate_refresh
    delivery_refresh = workflow.split("      - name: Refresh stale delivery bases")[1].split(
        "      - name: Promote complete exact-plan canary evidence"
    )[0]
    assert "await dispatchDeliveryRefresh({" in delivery_refresh
    assert "createWorkflowDispatch" not in delivery_refresh
    assert "per_page: 20" not in delivery_refresh
    assert "scope_head_sha: state.sha" in executor
    assert "phase: 'canary', delivery_scope: 'full'" in executor
    assert "canary_evidence_json: JSON.stringify(built.evidence)" in executor
    assert "cancel-in-progress: false" in workflow
    assert "EXCLUDED_REPOS_INPUT: stranske/Collab-Admin" in workflow
    assert "MANUAL_RECONCILIATION_REPOS_INPUT: stranske/Collab-Admin" in workflow
    assert "selectReconciliationTargets" in executor
    for document in (maintenance_guide, campaign_contract):
        assert "repos=stranske/Collab-Admin" in document
        assert "active_sync_hash=delivery" in document
        assert "workflow_dispatch" in document
    assert "['candidate', 'campaign', 'delivery', 'dev-tool']" in workflow
    assert "/^[0-9a-f]{12,64}$/i.test(selector)" in workflow
    assert "active sync selector must be candidate, campaign, delivery, dev-tool, " in workflow
    assert "'stale_closed'" in workflow
    assert "paginateWithRetry(api.rest.actions.listWorkflowRuns" in workflow
    assert "Maint 71 requires OWNER_PR_PAT" in executor
    assert "retryHelpers.withRetry(fn" in executor
    assert "createTokenAwareRetry" in executor
    assert "const withReviewReadRetry" in executor
    # Mutations run on the owner-pinned client; listed REST reads may be answered by the Workflows
    # App (createAppReadRouter, pinned in maint71-app-read-router.test.js).
    assert "const ownerWithRetry = (fn, options = {}) => retryHelpers.withRetry" in executor
    assert "MAINT71_APP_READ_TOKEN: ${{ steps.read_app_token.outputs.token" in workflow
    # Only permissions the installation grants: one it lacks fails the whole mint with a 422.
    mint_steps = workflow.split("Mint Workflows App read token", 1)[1]
    mint_steps = mint_steps.split("Check and merge sync PRs", 1)[0]
    assert "permission-checks: read" in mint_steps
    assert "permission-statuses" not in mint_steps
    assert "sha: pr.head.sha" in executor
    # The bounded Guard-only recovery job also needs the cross-repository owner token.
    assert workflow.count("github-token: ${{ secrets.OWNER_PR_PAT }}") == 6


def test_maint71_reviewer_reassessment_is_trusted_request_only_dispatch():
    workflow = Path(".github/workflows/maint-71-merge-sync-prs.yml").read_text()
    executor = Path(".github/scripts/consumer_sync/maint71_merge_sync_prs.js").read_text()
    executor_tests = Path(".github/scripts/__tests__/maint71_merge_sync_prs.test.js").read_text()
    policy = Path("config/consumer_sync_review_policy.json").read_text()
    guide = Path("docs/ops/CONSUMER_REPO_MAINTENANCE.md").read_text()

    assert "types: [merge-sync-prs, maint71-review-reassessment]" in workflow
    assert "github.event.action != 'maint71-review-reassessment'" in workflow
    assert "github.event.client_payload.review_reassessment_json" in workflow
    assert "github.ref == 'refs/heads/main'" in workflow
    assert "ref: main" in workflow
    assert "runReviewReassessment" in workflow
    assert "maint71-review-reassessment-${{ github.repository }}" in workflow
    assert "Never rotate a cross-repository read/comment onto GITHUB_TOKEN" in workflow
    assert "maint71-review-reassessment/v1" in executor
    assert "client.rest.issues.createComment" in executor
    assert "isStableSyncBranchName" in executor
    assert "sync/workflows-candidate" in executor_tests
    assert "sync/workflows-delivery" in executor_tests
    assert '"reassessment_comment": "@codex please reassess this specific finding"' in policy
    assert '"disposition_comment": "@codex address that feedback"' in policy
    assert "client.rest.pulls.createReplyForReviewComment" in executor
    assert "comment_id: originId" in executor
    assert '"reassessment_comment": "@coderabbitai please reassess this specific finding"' in policy
    assert '"reassessment_task_transport": "pr-conversation"' in policy
    assert (
        '"reassessment_task_comment": "@coderabbitai please answer this specific finding"' in policy
    )
    assert "workflow-sync candidate and delivery" in guide
    assert "A reviewer request is not itself thread acceptance" in guide


def test_maint71_serializes_automatic_and_dispatched_reassessment_writes():
    parsed = yaml.load(
        Path(".github/workflows/maint-71-merge-sync-prs.yml").read_text(),
        Loader=yaml.BaseLoader,
    )
    merge_concurrency = parsed["jobs"]["merge_sync_prs"]["concurrency"]
    reassess_concurrency = parsed["jobs"]["review_reassessment"]["concurrency"]
    expected_group = "maint71-review-reassessment-${{ github.repository }}"
    assert merge_concurrency == {
        "group": expected_group,
        "cancel-in-progress": "false",
        "queue": "max",
    }
    assert reassess_concurrency == {
        "group": expected_group,
        "cancel-in-progress": "false",
        "queue": "max",
    }

    locks: dict[str, threading.Lock] = {}
    entered_merge = threading.Event()
    release_merge = threading.Event()
    dispatch_waiting = threading.Event()
    dispatch_entered = threading.Event()

    def group_lock(group: str) -> threading.Lock:
        return locks.setdefault(group, threading.Lock())

    def merge_pass() -> None:
        with group_lock(merge_concurrency["group"]):
            entered_merge.set()
            assert release_merge.wait(timeout=2)

    def dispatched_reassessment() -> None:
        assert entered_merge.wait(timeout=2)
        dispatch_waiting.set()
        with group_lock(reassess_concurrency["group"]):
            dispatch_entered.set()

    t1 = threading.Thread(target=merge_pass)
    t2 = threading.Thread(target=dispatched_reassessment)
    t1.start()
    t2.start()
    assert dispatch_waiting.wait(timeout=2)
    assert not dispatch_entered.wait(timeout=0.05)
    release_merge.set()
    t1.join(timeout=2)
    t2.join(timeout=2)
    assert not t1.is_alive()
    assert not t2.is_alive()
    assert dispatch_entered.is_set()


def test_sync_lifecycle_chains_and_has_event_plus_timer_fallbacks():
    maint68 = Path(".github/workflows/maint-68-sync-consumer-repos.yml").read_text()
    maint82 = Path(".github/workflows/maint-82-sync-dependency-campaign.yml").read_text()
    followups = Path(
        "templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml"
    ).read_text()

    assert "Start generated delivery reconciliation" in maint68
    assert "Canary evidence JSON (base64)" in maint68
    assert "activeSyncHash = phase === 'canary' ? 'candidate' : 'campaign'" in maint68
    assert 'cron: "*/10 * * * *"' in maint82
    assert "planMaint71Continuations" in maint82
    assert "Dispatch due Maint 71 continuations" in maint82
    assert "const selector = continuation.lane" in maint82
    assert "value.startsWith('Merge Sync PRs [delivery]')" in maint82
    assert "continuation_key" in maint82
    assert "immutable_handoff_json" in maint82
    assert "Wake generated delivery reconciler" in followups
    assert "github.event.workflow_run.head_branch == 'sync/workflows-candidate'" in followups
    assert "event_type: 'merge-sync-prs'" in followups
    assert ": 'dev-tool';" in followups


def test_maint68_holds_stable_generation_when_a_legacy_sync_pr_is_open():
    maint68 = Path(".github/workflows/maint-68-sync-consumer-repos.yml").read_text()

    assert "const legacyInFlight = await isConsumerOpenPr" in maint68
    assert "!exists && await isConsumerOpenPr" not in maint68
    assert "/^sync\\/workflows-[0-9a-f]{12}$/i" in maint68
    assert "legacy_in_flight" in maint68
    assert "must reach terminal disposition before migration" in maint68
    assert "steps.open_pr.outputs.legacy_in_flight != 'true'" in maint68
    assert 'elif legacy_in_flight:\n              status = "legacy_hold"' in maint68
    assert "Stop reconciliation when a legacy sync PR holds generation" in maint68
    assert r"present=${held.length ? 'true' : 'false'}\n" in maint68
    assert r"present=${held.length ? 'true' : 'false'}\\n" not in maint68
    assert "steps.legacy_hold.outputs.present != 'true'" in maint68
    assert "steps.sync.outcome == 'success' && inputs.dry_run != true" in maint68


def test_canary_digest_guard_runs_before_consumer_mutation_and_tracks_real_receipts():
    workflow = Path(".github/workflows/maint-68-sync-consumer-repos.yml").read_text()
    executor = Path(".github/scripts/consumer_sync/maint71_merge_sync_prs.js").read_text()
    guard = workflow.split("      - name: Check content refresh guard")[1].split(
        "      - name: Build phase-gated repo matrix"
    )[0]
    assert (
        workflow.index("      - name: Compile typed consumer sync plan")
        < workflow.index("      - name: Select full or exact source-delta plan")
        < workflow.index("      - name: Check content refresh guard")
    )
    assert "readCanaryRefreshState" in guard
    assert "ignoreRunId: context.runId" in guard
    assert "sourceSha: process.env.SOURCE_COMMIT" in guard
    assert "createWorkflowDispatch" not in guard
    assert "refresh_allowed: ${{ steps.refresh.outputs.allowed }}" in workflow
    assert "needs.prepare.outputs.refresh_allowed != 'false'" in workflow
    assert "Authorize canary payload mutation" in guard
    assert "step.name === 'Authorize canary payload mutation'" in executor
    assert "step.conclusion === 'success'" in executor
    assert "deliveryPayload.readDeliveryPayload(record.source_commit" in executor
    assert "deliveryDigest: payload?.digest" in executor
    assert "CANARY_SEALED_REFRESH_WAIT_MS" in executor
    trusted = workflow.split("      - name: Checkout delivery guard at workflow ref")[1].split(
        "      - name: Check content refresh guard"
    )[0]
    assert "ref: ${{ github.sha }}" in trusted
    assert "persist-credentials: false" in trusted
    assert (
        "require('./.delivery-tools/.github/scripts/consumer_sync/maint71_merge_sync_prs')" in guard
    )


def test_maint71_provisions_the_shared_manifest_renderer_runtime():
    workflow = Path(".github/workflows/maint-71-merge-sync-prs.yml").read_text()
    assert "name: Setup delivery renderer Python" in workflow
    assert "run: python -m pip install pyyaml" in workflow
    assert workflow.index("name: Setup delivery renderer Python") < workflow.index(
        "name: Check and merge sync PRs"
    )


def test_ordinary_sync_keeps_mode_when_only_the_mode_differs(tmp_path):
    workflow = yaml.load(
        Path(".github/workflows/maint-68-sync-consumer-repos.yml").read_text(),
        Loader=yaml.BaseLoader,
    )
    step = next(step for step in workflow["jobs"]["sync"]["steps"] if step.get("id") == "sync")
    script = step["run"].split("\n", 1)[1].rsplit("\nSYNC_SCRIPT", 1)[0]
    names = {"comparable_lines", "files_differ", "sync_file"}
    functions = [
        node
        for node in ast.parse(script).body
        if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    assert {node.name for node in functions} == names

    def reconcile_copy(src, dst):
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return True

    namespace = {
        "Path": Path,
        "shutil": shutil,
        "current_repo": "stranske/learning-management-system",
        "manifest_skip_reason": lambda *_: None,
        "reconcile_copy": reconcile_copy,
        "record_product_edit_checked": lambda *_: None,
        "force": False,
        "dry_run": False,
        "changes": [],
        "skipped": [],
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), "maint68-sync", "exec"), namespace)
    source, receiver = tmp_path / "source.yml", tmp_path / "receiver.yml"
    source.write_bytes(b"agents: {}\n")
    source.chmod(0o755)
    receiver.write_bytes(source.read_bytes())
    receiver.chmod(0o644)

    assert namespace["sync_file"](source, receiver, "Registry") is False
    assert receiver.stat().st_mode & 0o777 == 0o644
    source.write_bytes(b"agents: {updated: true}\n")
    assert namespace["sync_file"](source, receiver, "Registry") is True
    assert receiver.read_bytes() == source.read_bytes()
    assert receiver.stat().st_mode & 0o777 == 0o755


def test_one_failed_consumer_does_not_stop_the_handover():
    """Maint 71 must start when at least one repository delivered, not when the matrix is green."""
    repo_root = Path(__file__).resolve().parents[2]
    maint68 = (repo_root / ".github/workflows/maint-68-sync-consumer-repos.yml").read_text()
    workflow = yaml.load(maint68, Loader=yaml.BaseLoader)
    continuation = workflow["jobs"]["continue-delivery"]
    summary = workflow["jobs"]["summary"]
    cond = continuation["if"]

    assert set(continuation["needs"]) == {"prepare", "sync", "summary"}
    assert "needs.sync.result=='success'" not in cond.replace(" ", "")
    assert "needs.summary.outputs.has_delivered_repositories == 'true'" in cond
    assert summary["outputs"]["has_delivered_repositories"] == (
        "${{ steps.sync_run_report.outputs.has_delivered_repositories }}"
    )
    assert summary["outputs"]["failed_repositories"] == (
        "${{ steps.sync_run_report.outputs.failed_repositories }}"
    )
    assert "id: sync_run_report" in maint68
    assert "Fail when sync repositories did not all succeed" in maint68
    assert "Record partial-sync failures in handover summary" in maint68
    assert "Maint 71 handover proceeds after sync failures" in maint68

    snippet = """
    const { buildSyncRunReport } = require('./.github/scripts/consumer_sync/sync_run_contract');
    const partial = buildSyncRunReport({
      targetRepos: ['stranske/Ready', 'stranske/Orchestrator'],
      results: [
        { repo: 'stranske/Ready', status: 'created_pr' },
        { repo: 'stranske/Orchestrator', status: 'sync_failed' },
      ],
    });
    const none = buildSyncRunReport({
      targetRepos: ['stranske/Orchestrator'],
      results: [{ repo: 'stranske/Orchestrator', status: 'sync_failed' }],
    });
    console.log(JSON.stringify({
      partial_handover: partial.has_delivered_repositories,
      none_handover: none.has_delivered_repositories,
      partial_failed: partial.failed_repositories,
    }));
    """
    proc = subprocess.run(
        ["node", "-e", snippet],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["partial_handover"] is True
    assert payload["none_handover"] is False
    assert payload["partial_failed"] == ["stranske/Orchestrator"]


def test_pre_sync_and_job_failures_record_sync_failed_not_no_changes(tmp_path: Path):
    """Skipped sync after clone failure must not be classified as no_changes (#6428)."""
    repo_root = Path(__file__).resolve().parents[2]
    maint68 = (repo_root / ".github/workflows/maint-68-sync-consumer-repos.yml").read_text()
    write_step = next(
        step
        for job in yaml.load(maint68, Loader=yaml.BaseLoader)["jobs"].values()
        for step in job.get("steps", [])
        if step.get("name") == "Write sync result artifact"
    )
    assert write_step["env"]["JOB_STATUS"] == "${{ job.status }}"
    assert write_step["env"]["OPEN_PR_OUTCOME"] == "${{ steps.open_pr.outcome || 'skipped' }}"

    result_script = _maint68_result_script()
    (tmp_path / "artifacts/consumer-sync-results").mkdir(parents=True)
    clone_fail_env = {
        **os.environ,
        "REPO": "stranske/CloneFailed",
        "SYNC_OUTCOME": "skipped",
        "JOB_STATUS": "failure",
        "OPEN_PR_OUTCOME": "skipped",
        "LABELS_OUTCOME": "skipped",
        "CREATE_PR_OUTCOME": "skipped",
        "DRY_RUN": "false",
        "HAS_CHANGES": "false",
    }
    completed = subprocess.run(
        [sys.executable, "-B", "-c", result_script],
        cwd=tmp_path,
        env=clone_fail_env,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout
    artifact = json.loads(
        (tmp_path / "artifacts/consumer-sync-results/stranske-CloneFailed.json").read_text(
            encoding="utf-8"
        )
    )
    assert artifact["status"] == "sync_failed"

    plan_id = f"sha256:{'a' * 64}"
    source_commit = "b" * 40
    head_sha = "c" * 40
    delivered = {
        "repo": "stranske/Delivered",
        "status": "no_changes",
        "plan_id": plan_id,
        "plan_scope": "full",
        "scope_base_sha": "",
        "source_commit": source_commit,
        "consumer_head_sha": head_sha,
    }
    clone_failed = {"repo": "stranske/CloneFailed", "status": "sync_failed"}
    snippet = f"""
    const {{
      buildSyncRunReport,
      buildNoChangeEvidence,
    }} = require('./.github/scripts/consumer_sync/sync_run_contract');
    const planId = {json.dumps(plan_id)};
    const sourceCommit = {json.dumps(source_commit)};
    const partial = buildSyncRunReport({{
      targetRepos: ['stranske/Delivered', 'stranske/CloneFailed'],
      results: [{json.dumps(delivered)}, {json.dumps(clone_failed)}],
    }});
    const allFailed = buildSyncRunReport({{
      targetRepos: ['stranske/CloneFailed', 'stranske/OtherFailed'],
      results: [
        {{ repo: 'stranske/CloneFailed', status: 'sync_failed' }},
        {{ repo: 'stranske/OtherFailed', status: 'sync_failed' }},
      ],
    }});
    const delivery = buildNoChangeEvidence({{
      results: [{json.dumps(delivered)}, {json.dumps(clone_failed)}],
      expectedRepositories: ['stranske/Delivered', 'stranske/CloneFailed'],
      planId,
      planScope: 'full',
      scopeBaseSha: '',
      sourceCommit,
    }});
    console.log(JSON.stringify({{
      partial_handover: partial.has_delivered_repositories,
      partial_failed: partial.failed_repositories,
      all_failed_handover: allFailed.has_delivered_repositories,
      delivery_ok: delivery.ok,
      delivery_repos: delivery.evidence.results.map((row) => row.repo),
      delivery_errors: delivery.errors,
    }}));
    """
    proc = subprocess.run(
        ["node", "-e", snippet],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["partial_handover"] is True
    assert payload["partial_failed"] == ["stranske/CloneFailed"]
    assert payload["all_failed_handover"] is False
    assert payload["delivery_ok"] is True
    assert payload["delivery_repos"] == ["stranske/Delivered"]
    assert not any("no_change_delivery_head_invalid" in err for err in payload["delivery_errors"])


def test_failed_clone_skipped_sync_not_recorded_as_no_change_for_promote_handover(tmp_path):
    """Partial promote run: clone failure must not masquerade as no-change delivery evidence."""
    repo_root = Path(__file__).resolve().parents[2]
    result_script = _maint68_step_script("Write sync result artifact", "RESULT_SCRIPT")
    artifacts = tmp_path / "artifacts/consumer-sync-results"
    artifacts.mkdir(parents=True)
    plan_id = "sha256:" + "a" * 64
    source_commit = "b" * 40
    scope_base_sha = "c" * 40
    delivered_head = "d" * 40
    common_env = {
        "TEMPLATE_HASH": "e" * 12,
        "PLAN_ID": plan_id,
        "PLAN_SCOPE": "full",
        "SCOPE_BASE_SHA": scope_base_sha,
        "SOURCE_COMMIT": source_commit,
        "SYNC_PHASE": "promote",
        "DRY_RUN": "false",
        "FORCE": "false",
        "LABELS_OUTCOME": "skipped",
        "CREATE_PR_OUTCOME": "skipped",
        "LEGACY_IN_FLIGHT": "false",
    }

    def write_result(
        repo: str,
        *,
        sync_outcome: str,
        status_hint: str,
        consumer_head_sha: str,
        has_changes: str,
    ) -> dict:
        env = {
            **os.environ,
            **common_env,
            "REPO": repo,
            "SYNC_OUTCOME": sync_outcome,
            "CREATE_PR_STATUS": status_hint,
            "CONSUMER_HEAD_SHA": consumer_head_sha,
            "HAS_CHANGES": has_changes,
            "CHANGES_COUNT": "1" if has_changes == "true" else "0",
            "PR_NUMBER": "99" if status_hint == "created_pr" else "",
            "PR_URL": f"https://github.com/{repo}/pull/99" if status_hint == "created_pr" else "",
        }
        completed = subprocess.run(
            [sys.executable, "-B", "-c", result_script],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
        )
        assert completed.returncode == 0, completed.stderr + completed.stdout
        safe_repo = repo.replace("/", "-")
        return json.loads((artifacts / f"{safe_repo}.json").read_text(encoding="utf-8"))

    orchestrator = write_result(
        "stranske/Orchestrator",
        sync_outcome="skipped",
        status_hint="",
        consumer_head_sha="",
        has_changes="false",
    )
    ready = write_result(
        "stranske/Ready",
        sync_outcome="success",
        status_hint="created_pr",
        consumer_head_sha=delivered_head,
        has_changes="true",
    )
    assert orchestrator["status"] == "sync_failed"
    assert ready["status"] == "created_pr"

    node_snippet = """
    const fs = require('fs');
    const path = require('path');
    const {
      buildSyncRunReport,
      buildNoChangeEvidence,
    } = require('./.github/scripts/consumer_sync/sync_run_contract.js');
    const resultsDir = process.argv[1];
    const planId = process.argv[2];
    const sourceCommit = process.argv[3];
    const scopeBaseSha = process.argv[4];
    const results = fs.readdirSync(resultsDir)
      .filter((name) => name.endsWith('.json'))
      .sort()
      .map((name) => JSON.parse(fs.readFileSync(path.join(resultsDir, name), 'utf8')));
    const targetRepos = ['stranske/Ready', 'stranske/Orchestrator'];
    const report = buildSyncRunReport({ targetRepos, results });
    const noChange = buildNoChangeEvidence({
      results,
      expectedRepositories: targetRepos,
      planId,
      planScope: 'full',
      scopeBaseSha,
      sourceCommit,
    });
    console.log(JSON.stringify({
      failed: report.failed_repositories,
      delivered: report.has_delivered_repositories,
      no_change_ok: noChange.ok,
      no_change_errors: noChange.errors,
    }));
    """
    proc = subprocess.run(
        ["node", "-e", node_snippet, str(artifacts), plan_id, source_commit, scope_base_sha],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["failed"] == ["stranske/Orchestrator"]
    assert payload["delivered"] is True
    assert payload["no_change_ok"] is True
    assert payload["no_change_errors"] == []


def test_source_findings_are_filed_by_the_timer_before_the_queue_is_read() -> None:
    """Maint 71 is not started for a plan with active threads, so the step that clears them runs here."""
    timer = Path(".github/workflows/maint-82-sync-dependency-campaign.yml").read_text(
        encoding="utf-8"
    )
    start = timer.index("- name: File findings on source files and resolve their threads")
    end = timer.index("- name: Refresh campaign issue")
    step = timer[start:end]
    assert timer.index("id: inputs") < start < end
    assert "steps.inputs.outputs.dry_run == 'false'" in step
    assert "github.ref == 'refs/heads/main'" in step
    assert "continue-on-error: true" in step
    assert "github-token: ${{ secrets.OWNER_PR_PAT }}" in step
    # A token registry could replace the owner's client with one that may not write issues.
    assert "createTokenAwareRetry" not in step
    merger = Path(".github/workflows/maint-71-merge-sync-prs.yml").read_text(encoding="utf-8")
    assert "fileSourceFindings" not in merger
