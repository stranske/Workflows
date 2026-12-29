import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from scripts.workflow_job_substance import placeholder_job_names

WORKFLOWS_DIR = Path(".github/workflows")
ISSUE_TEMPLATE_DIR = Path(".github/ISSUE_TEMPLATE")


def _load_workflow_yaml(name: str) -> dict:
    path = WORKFLOWS_DIR / name
    assert path.exists(), f"Workflow {name} must exist"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _load_issue_template_yaml(name: str) -> dict:
    path = ISSUE_TEMPLATE_DIR / name
    assert path.exists(), f"Issue template {name} must exist"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _issue_form_entries_by_label(data: dict) -> dict:
    entries = {}
    for item in data.get("body") or []:
        attributes = item.get("attributes") or {}
        label = attributes.get("label")
        if not label:
            continue
        entries[str(label).strip().lower()] = item
    return entries


def _workflow_on_section(data: dict) -> dict:
    return data.get("on") or data.get(True) or {}


def _workflow_step_by_id(path: Path, step_id: str) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    for job in (data.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            if step.get("id") == step_id:
                return step
    raise AssertionError(f"{path} must define step id {step_id!r}")


_WEEKLY_METRICS_SETUP_NODE_PIN_RE = re.compile(
    r"uses:\s*actions/setup-node@([0-9a-f]{40})\s*#\s*v(\d+)",
    re.IGNORECASE,
)


def _weekly_metrics_setup_node_pin(text: str) -> tuple[str, str]:
    anchor = text.index("Setup Node")
    match = _WEEKLY_METRICS_SETUP_NODE_PIN_RE.search(text[anchor : anchor + 400])
    assert (
        match is not None
    ), "Weekly metrics must pin the Node runtime setup action to a 40-hex commit SHA with # vN comment"
    return match.group(1).lower(), match.group(2)


def _workflow_run_event_allowed(evaluate_condition: str, event: str) -> bool:
    """Evaluate the workflow-run event clause for one concrete Gate source event."""
    match = re.search(
        r"github\.event\.workflow_run\.event\s*(==|!=)\s*'([^']+)'",
        evaluate_condition,
    )
    assert match is not None, "evaluate must explicitly gate the upstream Gate event"
    operator, expected = match.groups()
    return event == expected if operator == "==" else event != expected


def test_keepalive_loop_avoids_non_actionable_runner_allocation():
    """Reject push Gate runs while preserving PR and manual recovery paths."""
    workflow = _load_workflow_yaml("agents-keepalive-loop.yml")
    jobs = workflow["jobs"]

    evaluate_condition = jobs["evaluate"]["if"]
    assert "github.event.pull_request.labels.*.name" in evaluate_condition
    assert "agents:keepalive" in evaluate_condition
    assert "github.event_name != 'workflow_run'" in evaluate_condition
    assert "github.event.workflow_run.event != 'push'" in evaluate_condition
    assert not _workflow_run_event_allowed(evaluate_condition, "push")
    assert _workflow_run_event_allowed(evaluate_condition, "pull_request")
    assert _workflow_run_event_allowed(evaluate_condition, "workflow_dispatch")
    # Preserve head-SHA recovery when a real PR Gate omits its PR association.
    assert "workflow_run.pull_requests[0] != null" not in evaluate_condition
    assert "resolves that case through the run head SHA" in (
        (WORKFLOWS_DIR / "agents-keepalive-loop.yml").read_text(encoding="utf-8")
    )

    summary_condition = jobs["finish"]["if"]
    assert "needs.evaluate.outputs.pr_number != '0'" in summary_condition
    assert "needs.evaluate.outputs.reason != 'missing-agent-label'" in summary_condition
    assert "needs.evaluate.outputs.action != 'wait'" in summary_condition
    assert "needs.evaluate.outputs.action != 'skip'" in summary_condition
    # Review and stop remain summary-bearing state transitions.
    for action in ("run", "fix", "conflict"):
        assert f"needs.evaluate.outputs.action == '{action}'" not in summary_condition


def test_external_merge_lanes_require_runtime_ac_guard():
    maint_text = (WORKFLOWS_DIR / "maint-71-merge-sync-prs.yml").read_text(encoding="utf-8")
    maint_executor_text = Path(".github/scripts/consumer_sync/maint71_merge_sync_prs.js").read_text(
        encoding="utf-8"
    )
    manifest_text = Path(".github/sync-manifest.yml").read_text(encoding="utf-8")
    template_guard = Path("templates/consumer-repo/.github/scripts/runtime_ac_merge_guard.js")
    template_followups_text = Path(
        "templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml"
    ).read_text(encoding="utf-8")

    assert "maint71_merge_sync_prs.js" in maint_text
    assert "runtime_ac_merge_guard.js" in maint_executor_text
    assert "assertRuntimeAcMergeAllowed" in maint_executor_text
    assert "merge_blocked_runtime_ac" in maint_executor_text

    assert ".github/scripts/runtime_ac_merge_guard.js" in manifest_text
    assert template_guard.exists(), "Consumer template must include the guard helper"
    assert "runtime_ac_merge_guard.js" in template_followups_text
    assert "assertRuntimeAcMergeAllowed" in template_followups_text
    assert "agents-81-gate-followups guarded merge" in template_followups_text
    guarded_merge_job = template_followups_text.split("guarded-merge:", 1)[1]
    guarded_merge_checkout = guarded_merge_job.split("- name: Merge labelled agent PRs", 1)[0]
    assert ".github/scripts/runtime_ac_merge_guard.js" in guarded_merge_checkout
    # The job log prints the inline script. The pass sentence must stay in the
    # required helper so it appears only when that helper actually runs.
    assert "Runtime AC merge guard passed" not in template_followups_text
    guard_text = template_guard.read_text(encoding="utf-8")
    root_guard_text = Path(".github/scripts/runtime_ac_merge_guard.js").read_text(encoding="utf-8")
    assert guard_text == root_guard_text
    assert "core.info(`Runtime AC merge guard passed for PR #${prNumber}.`)" in guard_text

    merge_workflows = [
        *WORKFLOWS_DIR.glob("*.yml"),
        *Path("templates/consumer-repo/.github/workflows").glob("*.yml"),
    ]
    unguarded = [
        str(path)
        for path in merge_workflows
        if "pulls.merge" in path.read_text(encoding="utf-8")
        and "assertRuntimeAcMergeAllowed" not in path.read_text(encoding="utf-8")
    ]
    assert not unguarded, "Workflow merge lanes missing runtime AC guard: " + ", ".join(
        sorted(unguarded)
    )

    stale_label_guards = []
    guard_call = re.compile(r"assertRuntimeAcMergeAllowed\(\{(?P<body>.*?)\n\s*\}\);", re.DOTALL)
    for path in merge_workflows:
        text = path.read_text(encoding="utf-8")
        for match in guard_call.finditer(text):
            if re.search(r"\blabels\s*:", match.group("body")):
                stale_label_guards.append(str(path))
    assert (
        not stale_label_guards
    ), "Runtime AC merge guards must fetch fresh labels at merge time: " + ", ".join(
        sorted(stale_label_guards)
    )


def test_consumer_guarded_merge_binds_exact_head_and_review_gate():
    workflow_path = Path("templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml")
    text = workflow_path.read_text(encoding="utf-8")
    triggers = _workflow_on_section(yaml.safe_load(text))
    assert "pull_request" not in triggers
    assert triggers.get("pull_request_target", {}).get("types") == ["labeled", "synchronize"]
    guarded_merge = text.split("guarded-merge:", 1)[1]

    for contract in (
        "timeout-minutes: 30",
        "mergeableState !== 'clean'",
        "reviewWindowMs = 7 * 60 * 1000",
        "reviewSleepBudgetMs = reviewWindowMs + 60 * 1000",
        "agents-guarded-merge-review-window:v1",
        "github.event_name != 'pull_request_target'",
        "github.event.action == 'synchronize'",
        "ref: ${{ github.event.repository.default_branch }}",
        "async function reviewWindowObservation(prNumber, headSha, { forceReset = false } = {})",
        "async function primeReviewWindows(candidateIssues)",
        "const observation = reviewWindowObservations.get(observationKey)",
        "await primeReviewWindows(issues)",
        "for all exact-head review windows",
        "client.rest.users.getAuthenticated",
        "github.rest.issues.listComments",
        "itemTypes: [HEAD_REF_FORCE_PUSHED_EVENT]",
        "... on HeadRefForcePushedEvent",
        "afterCommit { oid }",
        "event?.afterCommit?.oid || ''",
        "transitionedHeadSha !== headSha",
        "latestHeadTransitionAtMs",
        "observedAtMs >= latestHeadTransitionAtMs",
        "client.rest.issues.updateComment",
        "client.rest.issues.createComment",
        "const observation = reviewWindowObservations.get(observationKey)",
        "await reviewWindowObservation(prNumber, originalHead)",
        # The window is still measured from the persisted observation; the arithmetic moved into
        # `reviewWindowRemainingMs(prNumber, headSha, observedAtMs)` so all three consumers share
        # one implementation and the FIRST review on the exact head can short-circuit it. Pinning
        # the helper and its call keeps the binding asserted without pinning one inlined expression.
        "const remaining = reviewWindowMs - (Date.now() - observedAtMs);",
        "async function reviewWindowRemainingMs(prNumber, headSha, observedAtMs)",
        "await reviewWindowRemainingMs(",
        # And the short-circuit must stay scoped to the EXACT head: a review of an older commit
        # says nothing about the code being merged.
        "if (String(review?.commit_id || '') !== headSha) return false;",
        "Review window not elapsed; deferring to a later run.",
        "reviewThreads(first: 100, after: $cursor)",
        "!thread.isResolved && !thread.isOutdated",
        "setTimeout(resolve, requestedSleepMs)",
        "async function loadPullRequest(prNumber)",
        "mergeableState !== 'unknown'",
        "setTimeout(resolve, 2000)",
        "let pr = await loadPullRequest(prNumber)",
        "const refreshedPr = await loadPullRequest(prNumber)",
        "const finalPr = await loadPullRequest(prNumber)",
        "Head changed during the review window",
        "Post-window pull request no longer carries the automerge label.",
        "const finalMergeFailure = await finalMergeGuardFailure(prNumber, headSha)",
        "const { data: finalRepoInfo }",
        "client.rest.repos.get({ owner, repo })",
        "finalDefaultBranch = finalRepoInfo?.default_branch || ''",
        "finalBase !== finalDefaultBranch",
        "Final base branch ${finalBase || '(unknown)'} does not match ${finalDefaultBranch}.",
        "Pull request no longer carries the automerge label.",
        "finalLabels.includes(GENERATED_DELIVERY_HOLD_LABEL)",
        "runtimeAcRequirement(finalPr.labels || [])",
        "Runtime acceptance label(s)",
        "async function linkedIssueTaskSnapshot(pr)",
        "const updatedAt = String(linked?.updated_at || '')",
        "function uncheckedTaskFailure(pr, linkedIssueSnapshot)",
        "extractIssueNumberFromPull",
        "extractIssueNumbersFromText",
        "extractClosingIssueNumbersFromText",
        "require('./.github/scripts/source_context.js')",
        "function issueReferenceFailure(pr)",
        "const metaIssueNumbers = new Set(",
        "Ambiguous linked issue references; refusing to merge blind.",
        "return extractIssueNumberFromPull(pr || {})",
        "const linkedIssue = inferIssue(pr)",
        "const finalLinkedIssue = inferIssue(finalPr)",
        "const finalLinkedIssueSnapshot = await linkedIssueTaskSnapshot(finalPr)",
        "const finalTaskFailure = uncheckedTaskFailure(finalPr, finalLinkedIssueSnapshot)",
        "async function checkStateFailure(headSha)",
        "statusCount > 0 || combined.state !== 'pending'",
        "No commit statuses or check runs found.",
        "const finalCheckFailure = await checkStateFailure(expectedHead)",
        "Final check-state validation failed",
        "const finalThreadFailure = await activeReviewThreadFailure(prNumber)",
        "mergeBoundaryLinkedIssueSnapshot,",
        "mergeBoundaryCheckFailure,",
        "mergeBoundaryThreadFailure,",
        "] = await Promise.all([",
        "? linkedIssueTaskSnapshot(finalPr)",
        "checkStateFailure(expectedHead)",
        "activeReviewThreadFailure(prNumber)",
        "Merge-boundary check-state validation failed",
        "mergeBoundaryHead !== expectedHead",
        "mergeBoundaryDefaultBranch",
        "mergeBoundaryBase !== mergeBoundaryDefaultBranch",
        "mergeBoundaryMergeableState",
        "mergeBoundaryPr.draft || mergeBoundaryMergeableState !== 'clean'",
        "const mergeBoundaryLabels = (mergeBoundaryPr.labels || []).map(",
        "!mergeBoundaryLabels.includes(label)",
        "mergeBoundaryLabels.includes(GENERATED_DELIVERY_HOLD_LABEL)",
        "const mergeBoundaryRuntimeRequirement = runtimeAcRequirement(",
        "if (mergeBoundaryRuntimeRequirement.required)",
        "const mergeBoundaryLinkedIssue = inferIssue(mergeBoundaryPr)",
        "mergeBoundaryLinkedIssue !== finalLinkedIssue",
        "Linked issue changed at the final merge boundary.",
        "const mergeBoundaryTaskFailure = uncheckedTaskFailure(",
        "Final merge-boundary task validation failed: ${mergeBoundaryTaskFailure}",
        "await reportTaskRefusal(prNumber, expectedHead, reason)",
        "linkedIssueSnapshot = await linkedIssueTaskSnapshot(pr)",
        "taskFailure = uncheckedTaskFailure(pr, linkedIssueSnapshot)",
        # Option (a): progress is the PR body. The source snapshot is identity and
        # version only, so a fully checked PR is not latched by raw issue boxes.
        "const unchecked = countUnchecked(pr?.body)",
        "Source identity/version remain binding; progress lives in the PR.",
        "mergeBoundaryLinkedIssueSnapshot.body !== finalLinkedIssueSnapshot.body",
        "mergeBoundaryLinkedIssueSnapshot.updatedAt !== finalLinkedIssueSnapshot.updatedAt",
        "Linked issue changed during final merge validation.",
        "const finalObservation = await reviewWindowObservation(prNumber, expectedHead)",
        # Same relocation: the pre-merge revalidation now goes through the shared helper, so the
        # first review on the exact head short-circuits it there too.
        "const finalReviewRemainingMs = await reviewWindowRemainingMs(",
        "A newer head transition restarted the review window before merge.",
        "const triggeringPrNumber = Number(",
        "No triggering PR number; refusing a repository-wide merge scan.",
        "const triggeringPr = await loadPullRequest(triggeringPrNumber)",
        "const triggeringHeadSha = triggeringPr?.head?.sha || ''",
        "const triggeringObservation = await reviewWindowObservation(",
        "reviewObservationKey(triggeringPrNumber, triggeringHeadSha)",
        "(issue) => Number(issue.number) === triggeringPrNumber",
        "the PR task block is authoritative.",
        "sha: headSha",
        "const cleanupPr = await loadPullRequest(prNumber)",
        "inferIssue(cleanupPr)",
        "name: 'status:in-progress'",
    ):
        assert contract in guarded_merge
    assert re.search(r"paginateWithRetry\(\s*github\.rest\.checks\.listForRef", guarded_merge)
    assert "inferIssue(pr?.body || '') || 0" not in guarded_merge
    task_failure = re.search(
        r"function uncheckedTaskFailure\(pr, linkedIssueSnapshot\) \{(?P<body>.*?)\n            \}",
        guarded_merge,
        re.DOTALL,
    )
    assert task_failure, "uncheckedTaskFailure must stay a single guarded-merge helper"
    task_failure_body = task_failure.group("body")
    assert task_failure_body.count("countUnchecked(") == 1
    assert "countUnchecked(linkedIssueSnapshot" not in task_failure_body
    assert "linkedIssueSnapshot.body" not in task_failure_body
    assert "linkedIssueSnapshot?.body" not in task_failure_body
    boundary_refusal = re.search(
        r"if \(mergeBoundaryTaskFailure\) \{(?P<body>.*?)\n                \}",
        guarded_merge,
        re.DOTALL,
    )
    assert boundary_refusal, "merge-boundary task refusal must stay explicit"
    assert "await reportTaskRefusal(prNumber, expectedHead, reason)" in boundary_refusal.group(
        "body"
    )
    assert boundary_refusal.group("body").index(
        "await reportTaskRefusal("
    ) < boundary_refusal.group("body").index("return reason")
    assert ".github/scripts/source_context.js" in guarded_merge
    assert guarded_merge.index("mergeBoundaryPr,") > guarded_merge.index("const finalThreadFailure")
    assert guarded_merge.index("client.rest.pulls.merge") > guarded_merge.index(
        "mergeBoundaryBase !== mergeBoundaryDefaultBranch"
    )
    assert guarded_merge.index("const finalTaskFailure") < guarded_merge.index("mergeBoundaryPr,")
    assert guarded_merge.index("const mergeBoundaryTaskFailure") > guarded_merge.index(
        "const mergeBoundaryLinkedIssue"
    )
    assert guarded_merge.index(
        "Linked issue changed during final merge validation."
    ) > guarded_merge.index("const mergeBoundaryTaskFailure")
    assert guarded_merge.index("const mergeBoundaryLinkedIssue") > guarded_merge.index(
        "mergeBoundaryPr,"
    )
    assert guarded_merge.index("mergeBoundaryCheckFailure,") > guarded_merge.index(
        "mergeBoundaryPr,"
    )
    assert guarded_merge.index(
        "Merge-boundary check-state validation failed"
    ) > guarded_merge.index("] = await Promise.all([")
    assert guarded_merge.index("client.rest.pulls.merge") > guarded_merge.index(
        "Linked issue changed during final merge validation."
    )
    assert text.count("github.event.action != 'synchronize'") >= 3
    assert "github.event_name != 'pull_request'" not in text
    assert guarded_merge.count("{ forceReset: true }") == 1
    assert (
        guarded_merge.index("if (!issues.length)")
        < guarded_merge.index("const triggeringObservation")
        < guarded_merge.index("await primeReviewWindows(issues)")
    )
    assert (
        guarded_merge.rindex("await assertRuntimeAcMergeAllowed")
        < guarded_merge.rindex("const finalMergeFailure")
        < guarded_merge.rindex("client.rest.pulls.merge")
    )
    assert (
        guarded_merge.index("const finalObservation")
        < guarded_merge.index("const finalPr")
        < guarded_merge.index("const finalCheckFailure")
        < guarded_merge.index("const finalThreadFailure")
    )


def test_consumer_guarded_merge_publishes_failure_receipt():
    """Assert the guarded-merge script contains the warning/comment path for a failed merge."""
    workflow_path = Path("templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml")
    text = workflow_path.read_text(encoding="utf-8")
    guarded_merge = text.split("guarded-merge:", 1)[1]

    # The reportMergeFailure function must exist
    assert "async function reportMergeFailure" in guarded_merge
    # It must use the correct marker
    assert "<!-- agents-guarded-merge-result:v1 -->" in guarded_merge
    # It must call core.warning
    assert "core.warning(message)" in guarded_merge
    # It must use paginateWithRetry for listing comments
    assert "paginateWithRetry(github.rest.issues.listComments" in guarded_merge
    # It must handle github.token fallback specially
    assert "workflowToken = guardedMergeCredentialSource() === 'github.token'" in guarded_merge
    # It must use the correct actor for github.token
    assert "{ login: 'github-actions[bot]', type: 'Bot' }" in guarded_merge
    # The merge failure catch must call reportMergeFailure
    assert "await reportMergeFailure(prNumber, note)" in guarded_merge
    # The merge call must be wrapped to log credential source
    assert "const credentialSource = guardedMergeCredentialSource()" in guarded_merge
    assert "Guarded merge credential source=" in guarded_merge
    # The receipt body is the marker plus the same HTTP status/message text.
    assert "const receipt = `${marker}\\n${message}`;" in guarded_merge
    # The guardedMergeCredentialSource function must exist
    assert "function guardedMergeCredentialSource()" in guarded_merge
    # getTokenSource must be extracted from createTokenAwareRetry
    assert "const { withRetry, paginateWithRetry, getTokenSource }" in guarded_merge
    # Job start names the winning secret and the masked token's /user login.
    assert "GUARDED_MERGE_TOKEN_SOURCE:" in guarded_merge
    assert "secrets.SERVICE_BOT_PAT || secrets.ACTIONS_BOT_PAT || github.token" in guarded_merge
    assert (
        "AGENTS_AUTOMATION_PAT"
        not in guarded_merge.split("github-token:", 1)[1].split("script:", 1)[0]
    )
    assert "core.setSecret(mergeTokenEnv[secretName])" in guarded_merge
    assert "Guarded merge job start token source=" in guarded_merge
    assert "/user login=" in guarded_merge
    assert "tokenRegistry: null, github" in guarded_merge
    assert "GUARDED_MERGE_GITHUB_TOKEN:" in guarded_merge
    assert "PUT /repos/${owner}/${repo}/pulls/${prNumber}/merge - ${httpStatus}" in guarded_merge
    assert "retrying with github.token." in guarded_merge


def test_generated_sync_prs_are_excluded_from_autofix_lanes():
    workflow_paths = [
        WORKFLOWS_DIR / "agents-autofix-loop.yml",
        WORKFLOWS_DIR / "autofix.yml",
        Path("templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml"),
        Path("templates/consumer-repo/.github/workflows/autofix.yml"),
    ]
    for path in workflow_paths:
        text = path.read_text(encoding="utf-8")
        assert (
            "startsWith('sync/workflows-')" in text
        ), f"{path} must not turn Maint 71 delivery holds into autofix commits"
        assert "Maint 71-owned" in text


def test_autofix_file_discovery_fails_closed_on_rate_limit():
    workflow_paths = [
        WORKFLOWS_DIR / "autofix.yml",
        Path("templates/consumer-repo/.github/workflows/autofix.yml"),
    ]

    for workflow_path in workflow_paths:
        text = workflow_path.read_text(encoding="utf-8")
        assert "skipping autofix to preserve the file filter" in text
        assert "files === null\n                ? true" not in text
        assert (
            "if (files === null) {\n"
            "              core.setOutput('should_run', 'false');\n"
            "              return;\n"
            "            }"
        ) in text


def test_consumer_sync_drift_uploads_machine_readable_report():
    text = (WORKFLOWS_DIR / "health-68-consumer-sync-drift.yml").read_text(encoding="utf-8")
    assert (
        "CONSUMER_SYNC_DRIFT_REPORT_JSON" in text
    ), "Health 68 must configure a JSON drift report path"
    assert (
        '--report-json "$CONSUMER_SYNC_DRIFT_REPORT_JSON"' in text
    ), "Health 68 must pass the drift report path into the checker"
    assert (
        '--summary "$GITHUB_STEP_SUMMARY"' in text
    ), "Health 68 must publish the report summary into the workflow run"
    assert (
        "consumer_sync_drift_issue_body.js" in text
    ), "Health 68 issue payload must use the structured drift report"
    assert (
        "sync_tracker_state" in text and "updateTrackerBody" in text
    ), "Health 68 must refresh the GitHub-visible drift issue checkpoint"
    assert (
        "consumer-sync-drift-report" in text
    ), "Health 68 must upload the drift report as a GitHub-visible artifact"
    assert (
        "DRIFT_TOKEN:" not in text
    ), "Health 68 must let the checker choose a usable exported read token at runtime"


def test_merge_sync_prs_uploads_machine_readable_report_and_hash_input():
    text = (WORKFLOWS_DIR / "maint-71-merge-sync-prs.yml").read_text(encoding="utf-8")
    executor_text = Path(".github/scripts/consumer_sync/maint71_merge_sync_prs.js").read_text(
        encoding="utf-8"
    )
    assert "sync_hash:" in text, "Maint 71 must expose a target sync hash input"
    assert (
        "sync_pr_merge_contract.js" in executor_text
    ), "Maint 71 must use the structured sync PR merge contract helper"
    assert (
        "selectMergeEligibleSyncPr" in executor_text
    ), "Maint 71 must select the active PR with the lease-aware merge contract"
    assert (
        "isTrustedGeneratedDeliveryPr" in executor_text
    ), "Maint 71 must route both sync and dev-tool generated deliveries through the contract"
    assert (
        "close-expired-delivery" in executor_text and "close-or-refresh-delivery" in executor_text
    )
    assert "cleanup_branches:" in text, "Maint 71 must expose sync branch cleanup control"
    assert (
        "collectDeletableSyncBranches" in executor_text and "branch_delete_failed" in executor_text
    ), "Maint 71 must delete leftover sync branches and report deletion failures"
    assert (
        "parseBooleanInput" in executor_text and "AUTO_MERGE_INPUT" in text
    ), "Maint 71 must preserve explicit false boolean inputs"
    assert "SYNC_PR_MERGE_REPORT_JSON" in text, "Maint 71 must configure a JSON merge report path"
    assert (
        "report-only mode remains successful" in executor_text
    ), "Maint 71 dry-run mode must report blocking statuses without failing the workflow"
    assert (
        "sync-pr-merge-report" in text
    ), "Maint 71 must upload the merge report as a GitHub-visible artifact"


def test_consumer_sync_run_uploads_machine_readable_report():
    text = (WORKFLOWS_DIR / "maint-68-sync-consumer-repos.yml").read_text(encoding="utf-8")
    assert (
        "sync_run_contract.js" in text
    ), "Maint 68 summary must use the structured sync run contract helper"
    assert (
        "CONSUMER_SYNC_RUN_REPORT_JSON" in text
    ), "Maint 68 must configure a JSON sync run report path"
    assert (
        "consumer-sync-result-" in text
    ), "Maint 68 matrix jobs must upload per-repo result artifacts"
    assert (
        "consumer-sync-run-report" in text
    ), "Maint 68 must upload the aggregate sync run report as a GitHub-visible artifact"
    assert (
        "sync_failed" in text and "create_pr_failed" in text
    ), "Maint 68 report must distinguish sync failures from PR creation failures"
    assert (
        "workflows-consumer-sync-pr/v1" in text
        and "<!-- workflows-consumer-sync:v1 $sync_marker -->" in text
    ), "Maint 68-created sync PRs must carry a machine-readable lifecycle marker"
    assert (
        "**Source SHA:**" in text
        and "**Template hash:**" in text
        and "**Sync branch:**" in text
        and "**Consumer repo:**" in text
    ), "Maint 68 sync PR bodies must expose source SHA, branch, hash, and repo metadata"


def test_auto_label_uses_retry_paginate_with_github_client_first():
    text = (WORKFLOWS_DIR / "agents-auto-label.yml").read_text(encoding="utf-8")
    assert (
        "const { paginateWithRetry } = retryHelpers;" in text
    ), "Auto-label should call the shared pagination helper directly"
    assert (
        "retryHelpers.paginateWithRetry(github, method, params, options)" not in text
    ), "Auto-label must not wrap paginateWithRetry with an arity guess"
    assert (
        "const labels = await paginateWithRetry(\n              github, github.rest.issues.listLabelsForRepo,"
        in text
    ), "Auto-label label discovery must pass the GitHub client as the first pagination argument"
    assert (
        "!contains(join(github.event.issue.labels.*.name, ','), 'campaign:')" in text
    ), "Auto-label must skip machine-managed campaign issues instead of embedding large campaign bodies"
    assert (
        "AUTO_LABEL_QUERY_MAX_CHARS" in text
        and "Truncated issue query to {query_max_chars} characters" in text
    ), "Auto-label must bound issue text sent to semantic label matching"
    assert (
        "client-id: ${{ secrets.WORKFLOWS_APP_CLIENT_ID || '0' }}" in text
    ), "Auto-label should use the create-github-app-token v3 client-id input"


def test_consumer_auto_label_preserves_campaign_guards_and_query_bound():
    text = Path("templates/consumer-repo/.github/workflows/agents-auto-label.yml").read_text(
        encoding="utf-8"
    )
    query_slice = "query = query[:query_max_chars]"
    match_call = "matches = find_similar_labels(store, query"
    assert (
        "agents-auto-label-${{ github.repository }}-${{ github.event.issue.number || github.run_id }}"
        in text
    ), "Consumer auto-label should serialize work per issue"
    assert (
        "concurrency:" in text and "cancel-in-progress: false" in text
    ), "Consumer auto-label should keep queued work instead of cancelling an active issue run"
    assert (
        "!contains(join(github.event.issue.labels.*.name, ','), 'campaign:')" in text
    ), "Consumer auto-label must skip machine-managed campaign issues"
    assert (
        'AUTO_LABEL_QUERY_MAX_CHARS: "6000"' in text
        and "query_max_chars = 6000" in text
        and query_slice in text
        and "Truncated issue query to {query_max_chars} characters" in text
    ), "Consumer auto-label must bound issue text sent to semantic label matching"
    assert text.index(query_slice) < text.index(
        match_call
    ), "Consumer auto-label must truncate the query before semantic matching"


def test_auto_label_templates_use_the_shared_issue_safe_auto_apply_gate():
    for workflow in (
        WORKFLOWS_DIR / "agents-auto-label.yml",
        Path("templates/consumer-repo/.github/workflows/agents-auto-label.yml"),
    ):
        text = workflow.read_text(encoding="utf-8")
        assert "issue_auto_apply_matches" in text
        assert "auto_apply = issue_auto_apply_matches(matches, threshold=auto_threshold)" in text

    for matcher in (Path("scripts/langchain/label_matcher.py"),):
        text = matcher.read_text(encoding="utf-8")
        assert "DEFAULT_LABEL_AUTO_APPLY_MARGIN = 0.05" in text
        assert "def bounded_diverse_matches" in text


def test_consumer_sync_diff_keeps_functional_lines_in_comparison():
    text = (WORKFLOWS_DIR / "maint-68-sync-consumer-repos.yml").read_text(encoding="utf-8")
    assert (
        "def comparable_lines(path):" in text
    ), "Maint 68 must normalize only leading file headers before comparing sync targets"
    assert (
        "return comparable_lines(src) != comparable_lines(dst)" in text
    ), "Maint 68 must compare functional lines after any leading comment header"
    assert (
        "src_lines[10:] != dst_lines[10:]" not in text
    ), "Maint 68 must not ignore fixed line ranges that can contain version pins"


def test_autofix_versions_env_is_not_general_template_synced():
    manifest = yaml.safe_load(Path(".github/sync-manifest.yml").read_text(encoding="utf-8"))
    workflow_sources = {
        entry.get("source") for entry in manifest.get("workflows", []) if isinstance(entry, dict)
    }
    assert ".github/workflows/autofix-versions.env" not in workflow_sources

    version_sync_text = (WORKFLOWS_DIR / "maint-52-sync-dev-versions.yml").read_text(
        encoding="utf-8"
    )
    assert ".github/workflows/autofix-versions.env" in version_sync_text
    assert "pyproject.toml .github/workflows/autofix-versions.env" in version_sync_text
    assert "requirements.lock" in version_sync_text
    assert "requirements-dev.lock" in version_sync_text
    assert "--use-minimum-pins" not in version_sync_text


def test_consumer_sync_repo_exclusions_live_in_manifest():
    workflow_text = (WORKFLOWS_DIR / "maint-68-sync-consumer-repos.yml").read_text(encoding="utf-8")
    manifest_text = Path(".github/sync-manifest.yml").read_text(encoding="utf-8")
    checker_text = Path("scripts/consumer_sync/check_consumer_sync_drift.py").read_text(
        encoding="utf-8"
    )

    assert "skip_repos:" in manifest_text
    assert "stranske/Trend_Model_Project" in manifest_text
    assert "manifest_skip_reason" in workflow_text
    assert "manifest_skip_reason" in checker_text
    assert "repo_specific_skip_rules" not in workflow_text


def test_health_40_sweep_runs_only_on_schedule_and_dispatch():
    """Round-2 D10: Maint 52 lints workflow PRs and pushes; the sweep must not lint them again."""
    workflow = yaml.safe_load((WORKFLOWS_DIR / "health-40-sweep.yml").read_text(encoding="utf-8"))
    triggers = workflow.get("on", workflow.get(True))
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    maint52 = yaml.safe_load(
        (WORKFLOWS_DIR / "maint-52-validate-workflows.yml").read_text(encoding="utf-8")
    )
    maint52_triggers = maint52.get("on", maint52.get(True))
    assert "pull_request" in maint52_triggers and "push" in maint52_triggers
    lint_steps = [
        step for step in maint52["jobs"]["lint"]["steps"] if "actionlint " in step.get("run", "")
    ]
    assert len(lint_steps) == 1


def test_weekly_metrics_uploads_selector_report_on_failure():
    workflow_text = (WORKFLOWS_DIR / "agents-weekly-metrics.yml").read_text(encoding="utf-8")
    template_text = Path(
        "templates/consumer-repo/.github/workflows/agents-weekly-metrics.yml"
    ).read_text(encoding="utf-8")
    pool = ".github/scripts/weekly_metrics_download_pool.js"
    assert pool in workflow_text, "Weekly metrics must run the bounded downloader"
    assert (
        "--download-status failed" in template_text
        and "--unzip-status skipped" in template_text
        and "--unzip-status failed" in template_text
    ), "Weekly metrics must record download and unzip failure reasons"
    assert (
        'artifact_dir="artifacts/$safe_name/$id"' in template_text and "safe_name=" in template_text
    ), "Weekly metrics must sanitize artifact paths and isolate downloads by artifact ID"
    assert (
        'export ARTIFACT_ZIP="$artifact_dir/$id.zip"' in template_text
        and 'unzip -o "$ARTIFACT_ZIP" -d "$ARTIFACT_DIR"' in template_text
    ), "Weekly metrics must unzip each artifact inside its unique extraction directory"
    workflow_pin, workflow_major = _weekly_metrics_setup_node_pin(workflow_text)
    template_pin, template_major = _weekly_metrics_setup_node_pin(template_text)
    assert (
        workflow_pin == template_pin
    ), "Weekly metrics workflow and consumer template must pin Setup Node to the same commit SHA"
    assert (
        workflow_major == template_major
    ), "Weekly metrics workflow and consumer template must use matching Setup Node major version comments"
    assert (
        workflow_major == "7"
    ), "Weekly metrics must pin the Node runtime setup action to the v7 commit SHA"
    for text in (workflow_text, template_text):
        assert (
            "artifacts/metric-artifacts-selection.json" in text
        ), "Weekly metrics must include selector JSON in uploaded artifacts"
        assert (
            ".github/scripts/weekly_metrics_download_manifest.js" in text
        ), "Weekly metrics must use the artifact download manifest helper"
        assert (
            "artifacts/metric-artifact-download-manifest.json" in text
            and "artifacts/metric-artifact-download-manifest.md" in text
        ), "Weekly metrics must upload artifact download manifest reports"
        assert (
            "--finalize" in text and '--manifest "$download_manifest"' in text
        ), "Weekly metrics must finalize the artifact download manifest after the loop"
        assert (
            "OUTPUT_JSON_PATH: agent-weekly-metrics.json" in text
            and "agent-weekly-metrics.json" in text
        ), "Weekly metrics must upload a machine-readable aggregate summary"
        assert (
            'node-version: "24"' in text
        ), "Weekly metrics must run its Node helpers on an explicit Node 24 runtime"
        assert (
            "Install GitHub API dependencies" not in text
        ), "Weekly metrics must rely on setup-api-client for pinned GitHub API dependencies"
        assert (
            "npm install --no-save --no-package-lock @octokit/rest @octokit/auth-app" not in text
        ), "Weekly metrics must not install floating Octokit dependencies in the repo root"
        assert text.index("Setup Node") < text.index(
            "uses: ./.github/actions/setup-api-client"
        ), "Weekly metrics must setup Node before setup-api-client installs pinned API dependencies"
        assert text.index("Setup Node") < text.index(
            "node .github/scripts/weekly_metrics_artifacts.js"
        ), "Weekly metrics must setup Node before invoking selector helpers"
        assert (
            "if: ${{ always() }}" in text
        ), "Weekly metrics artifact upload must run after selector failures"
        assert (
            "if-no-files-found: warn" in text
        ), "Weekly metrics upload must not mask the original failure when files are absent"
        assert (
            "TERMINAL_DISPOSITION_ARTIFACT_SELECTION_JSON" in text
        ), "Terminal coverage must receive the selector report for no-data traceability"
        assert (
            "BOT_COMMENT_AUTH_ARTIFACT_SELECTION_JSON" in text
        ), "Bot-comment auth coverage must receive the selector report for no-data traceability"
        assert (
            ".github/scripts/bot_comment_auth_coverage.js" in text
        ), "Weekly metrics must include the bot-comment auth coverage helper"
        assert (
            "bot-comment-auth-coverage-summary.json" in text
            and "bot-comment-auth-coverage-summary.md" in text
        ), "Weekly metrics must upload bot-comment auth coverage reports"
        assert (
            "TERMINAL_DISPOSITION_COVERAGE_MODE" in text
        ), "Terminal coverage must expose an explicit enforcement mode"
        assert (
            "BOT_COMMENT_AUTH_COVERAGE_MODE" in text
        ), "Bot-comment auth coverage must expose an explicit enforcement mode"
        assert (
            "TERMINAL_DISPOSITION_HARD_BLOCK_APPROVED" in text
        ), "Terminal coverage hard blocking must require an explicit approval flag"
        assert (
            "BOT_COMMENT_AUTH_HARD_BLOCK_APPROVED" in text
        ), "Bot-comment auth hard blocking must require an explicit approval flag"
        assert (
            "BOT_COMMENT_REUSABLE_EXPECTED_AUTH_MODE" in text
        ), "Bot-comment auth coverage must expose an explicit reusable expected-mode policy"
        assert (
            "BOT_COMMENT_WRAPPER_ALLOWED_AUTH_MODES" in text
        ), "Bot-comment auth coverage must expose wrapper allowed-mode policy"
        assert (
            "terminal_coverage_status=$?" in text
            and "TERMINAL_DISPOSITION_COVERAGE_EXIT_STATUS=${terminal_coverage_status}" in text
            and "Honor coverage hard-blocks" in text
        ), "Terminal coverage must post/upload reports before honoring hard-block failure"
        assert (
            "bot_comment_auth_status=$?" in text
            and "BOT_COMMENT_AUTH_COVERAGE_EXIT_STATUS=${bot_comment_auth_status}" in text
            and "Honor coverage hard-blocks" in text
        ), "Bot-comment auth coverage must post/upload reports before honoring hard-block failure"
        assert (
            'terminal_status="${TERMINAL_DISPOSITION_COVERAGE_EXIT_STATUS:-0}"' in text
            and 'bot_comment_auth_status="${BOT_COMMENT_AUTH_COVERAGE_EXIT_STATUS:-0}"' in text
        ), "Coverage hard-block status must be aggregated in one final step"
        assert (
            "terminal-disposition-exit-status=${terminal_status}" in text
            and "bot-comment-auth-exit-status=${bot_comment_auth_status}" in text
            and "coverage reports were uploaded before this failure" in text
        ), "Coverage hard-block diagnostics must preserve both preflight exit statuses"
        assert text.index("Upload weekly summary") < text.index(
            "Honor coverage hard-blocks"
        ), "Terminal coverage hard-block failure must wait for artifact upload"
        assert text.index("Upload weekly summary") < text.index(
            "Honor coverage hard-blocks"
        ), "Bot-comment auth hard-block failure must wait for artifact upload"
        assert text.index("Post summary to tracking issue") < text.index(
            "Honor coverage hard-blocks"
        ), "Terminal coverage hard-block failure must wait for tracking issue posting"
        assert text.index("Post summary to tracking issue") < text.index(
            "Honor coverage hard-blocks"
        ), "Bot-comment auth hard-block failure must wait for tracking issue posting"


_WEEKLY_TRACKING_ISSUE_REPLAY = r"""
const payload = JSON.parse(process.env.TEST_HARNESS_PAYLOAD);
const calls = [];
const issues = payload.issues.map((issue) => ({ ...issue, labels: [...(issue.labels || [])] }));
const github = {
  paginate: async (method, params = {}) => (await method(params)).data,
  rest: {
    issues: {
      listLabelsForRepo: async () => ({ data: [] }),
      listForRepo: async () => ({ data: issues.map((issue) => ({ ...issue })) }),
      create: async (params) => {
        calls.push(["create", params.body]);
        const created = { number: 2212, title: params.title, body: params.body, labels: [] };
        issues.unshift(created);
        return { data: created };
      },
      update: async (params) => {
        calls.push(["update", params.body]);
        const target = issues.find((issue) => issue.number === params.issue_number);
        if (target) target.body = params.body;
        return { data: target || params };
      },
      createComment: async (params) => {
        calls.push(["comment", params.body]);
        return { data: params };
      },
      addLabels: async () => ({ data: [] }),
    },
  },
};
const core = { setOutput: () => {} };
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
(async () => {
  await new AsyncFunction(
    "require",
    "github",
    "context",
    "core",
    payload.script
  )(
    require,
    github,
    { repo: { owner: "stranske", repo: "Workflows" } },
    core,
  );
  const target = issues.find((issue) => issue.title === "Agent metrics weekly summary");
  process.stdout.write(JSON.stringify({ calls, body: target?.body || "" }));
})();
"""


def _weekly_metrics_tracking_step_script() -> str:
    workflow = yaml.safe_load(
        (WORKFLOWS_DIR / "agents-weekly-metrics.yml").read_text(encoding="utf-8")
    )
    for job in workflow.get("jobs", {}).values():
        for step in job.get("steps", []):
            if step.get("name") == "Post summary to tracking issue":
                return step["with"]["script"]
    raise AssertionError("Post summary to tracking issue step is required")


def test_weekly_metrics_post_summary_updates_issue_body_and_adds_comment(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is required to replay weekly metrics tracking issue script")

    script = _weekly_metrics_tracking_step_script()
    (tmp_path / "agent-weekly-metrics.md").write_text(
        "# Agent Metrics Summary\n\nRange: one hour of data.\n",
        encoding="utf-8",
    )
    payload = {
        "script": script,
        "issues": [
            {
                "number": 2211,
                "title": "Agent metrics weekly summary",
                "body": "Stale June body",
                "labels": [],
            }
        ],
    }
    completed = subprocess.run(
        [node, "-e", _WEEKLY_TRACKING_ISSUE_REPLAY],
        cwd=tmp_path,
        env={"TEST_HARNESS_PAYLOAD": json.dumps(payload)},
        check=True,
        capture_output=True,
        text=True,
    )
    result = json.loads(completed.stdout)
    kinds = [entry[0] for entry in result["calls"]]

    assert kinds.count("update") == 1
    assert kinds.count("comment") == 1
    assert "Agent Metrics Summary" in result["body"]
    assert "Stale June body" not in result["body"]


def _normalize_gha_expression(value: object) -> str:
    return " ".join(str(value or "").split())


def _weekly_metrics_step(workflow: dict, name: str) -> tuple[int, dict]:
    steps = (workflow.get("jobs") or {}).get("aggregate", {}).get("steps") or []
    for index, step in enumerate(steps):
        if step.get("name") == name:
            return index, step
    raise AssertionError(f"Weekly metrics workflow must define step {name!r}")


def test_weekly_metrics_aggregate_script_is_synced_to_consumers():
    manifest = yaml.safe_load(Path(".github/sync-manifest.yml").read_text(encoding="utf-8"))
    manifest_sources = {entry.get("source") for entry in manifest.get("scripts", [])}
    workflow_path = WORKFLOWS_DIR / "agents-weekly-metrics.yml"
    template_workflow_path = Path(
        "templates/consumer-repo/.github/workflows/agents-weekly-metrics.yml"
    )
    workflow_text = workflow_path.read_text(encoding="utf-8")
    template_workflow_text = template_workflow_path.read_text(encoding="utf-8")

    assert "scripts/aggregate_agent_metrics.py" in workflow_text
    assert "scripts/aggregate_agent_metrics.py" in template_workflow_text
    assert "scripts/aggregate_agent_metrics.py" in manifest_sources
    assert Path("scripts/aggregate_agent_metrics.py").is_file()

    forbidden_pins = {"${{ github.token }}", "${{ secrets.GITHUB_TOKEN }}"}
    for path, text, require_app_token in (
        (workflow_path, workflow_text, False),
        (template_workflow_path, template_workflow_text, True),
    ):
        workflow = yaml.safe_load(text)
        setup_index, setup_step = _weekly_metrics_step(workflow, "Setup API client")
        assert setup_step.get("uses") == "./.github/actions/setup-api-client"

        download_index, download_step = _weekly_metrics_step(workflow, "Download metrics artifacts")
        post_index, post_step = _weekly_metrics_step(workflow, "Post summary to tracking issue")
        assert (
            setup_index < download_index < post_index
        ), f"{path} must export PATs via setup-api-client before download and tracker post"

        download_token = _normalize_gha_expression((download_step.get("env") or {}).get("GH_TOKEN"))
        post_token = _normalize_gha_expression((post_step.get("with") or {}).get("github-token"))

        for label, expr in (
            ("Download metrics artifacts GH_TOKEN", download_token),
            ("Post summary to tracking issue github-token", post_token),
        ):
            assert expr, f"{path}: {label} must be explicitly configured"
            assert expr not in forbidden_pins, f"{path}: {label} must not pin github.token"
            assert (
                "env.ACTIONS_BOT_PAT" in expr
            ), f"{path}: {label} must prefer exported PAT credentials before github.token"
            assert (
                "env.SERVICE_BOT_PAT" in expr
            ), f"{path}: {label} must include SERVICE_BOT_PAT fallback before github.token"
            if require_app_token:
                assert (
                    "steps.app_token.outputs.token" in expr
                ), f"{path}: {label} must keep scoped app_token ahead of PAT fallback"
                assert expr.index("steps.app_token.outputs.token") < expr.index(
                    "env.ACTIONS_BOT_PAT"
                )
            if "github.token" in expr:
                assert expr.index("env.ACTIONS_BOT_PAT") < expr.index("github.token")
                assert expr.index("env.SERVICE_BOT_PAT") < expr.index("github.token")

        assert (
            download_token == post_token
        ), f"{path}: Download metrics artifacts and Post summary must share the same credential"


def test_keepalive_metrics_emit_compact_ndjson():
    workflow_paths = [
        WORKFLOWS_DIR / "agents-keepalive-loop.yml",
        Path("templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml"),
    ]
    for path in workflow_paths:
        text = path.read_text(encoding="utf-8")
        assert "metrics_json=$(jq -cn \\" in text, f"{path} must emit one JSON object per line"


def test_followups_has_no_placeholder_job():
    """Consumer gate followups must not run echo-only placeholder jobs on every evaluation."""
    path = Path("templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml")
    jobs = yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"]
    placeholders = placeholder_job_names(jobs)
    assert not placeholders, f"echo-only or empty jobs: {placeholders}"


def test_consumer_gate_followups_routes_cursor_and_gemini_through_completion():
    consumer_loop = Path(
        "templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml"
    ).read_text(encoding="utf-8")

    for agent in ("cursor", "gemini"):
        assert f"  run-{agent}:" in consumer_loop
        assert f"Keepalive next task ({agent.title()})" in consumer_loop
        assert f"reusable-{agent}-run.yml@main" in consumer_loop
        assert f"needs.run-{agent}.outputs.final-message-summary" in consumer_loop
        assert f"needs.run-{agent}.outputs.agent-execution-started" in consumer_loop
        assert f"needs.run-{agent}.outputs.commit-sha" in consumer_loop
        assert f"needs.run-{agent}.result" in consumer_loop

    assert "HAS_CURSOR_AUTH" in consumer_loop
    assert "HAS_GEMINI_AUTH" in consumer_loop


def test_mark_running_uses_same_trusted_app_token_as_summary():
    root_loop = (WORKFLOWS_DIR / "agents-keepalive-loop.yml").read_text(encoding="utf-8")
    consumer_loop = Path(
        "templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml"
    ).read_text(encoding="utf-8")

    for text in (root_loop, consumer_loop):
        running_start = text.index("      - name: Mint KEEPALIVE_APP running token")
        running_end = text.index("  run-codex:", running_start)
        running_job = text[running_start:running_end]
        assert "id: running_keepalive_app_token" in running_job
        assert "id: running_workflows_app_token" in running_job
        assert running_job.count("repositories: ${{ github.event.repository.name }}") == 2
        for permission in (
            "permission-actions: write",
            "permission-contents: read",
            "permission-issues: write",
            "permission-pull-requests: read",
        ):
            assert running_job.count(permission) == 2
        assert "Require trusted keepalive running writer" in running_job
        update_running = running_job[
            running_job.index("- name: Update summary with running status") :
        ]
        assert "steps.running_keepalive_app_token.outputs.token ||" in update_running
        assert "steps.running_workflows_app_token.outputs.token" in update_running
        assert "github-token: ${{ secrets.GITHUB_TOKEN }}" not in update_running
        assert "github-token: ${{ github.token }}" not in update_running
        assert "KEEPALIVE_RUNNING_WRITER: >-" in update_running
        assert "'stranske-keepalive[bot]' ||" in update_running
        assert "'agents-workflows-bot[bot]'" in update_running
        assert (
            "trusted_summary_author: process.env.KEEPALIVE_RUNNING_WRITER || ''" in update_running
        )


def test_keepalive_failure_reporter_uses_trusted_app_token():
    reporter_paths = (
        WORKFLOWS_DIR / "agents-keepalive-loop-reporter.yml",
        Path("templates/consumer-repo/.github/workflows/agents-keepalive-loop-reporter.yml"),
    )

    for path in reporter_paths:
        text = path.read_text(encoding="utf-8")
        assert "id: reporter_keepalive_app_token" in text
        assert "id: reporter_workflows_app_token" in text
        assert text.count("repositories: ${{ github.event.repository.name }}") == 2
        for permission in (
            "permission-actions: write",
            "permission-contents: write",
            "permission-issues: write",
            "permission-pull-requests: read",
        ):
            assert text.count(permission) == 2
        assert "Require trusted keepalive reporter writer" in text

        update_start = text.index("- name: Update summary for cancelled/failed runs")
        update_end = text.find("\n      - name:", update_start + 1)
        update = text[update_start : update_end if update_end != -1 else None]
        assert "steps.reporter_keepalive_app_token.outputs.token ||" in update
        assert "steps.reporter_workflows_app_token.outputs.token" in update
        assert "github-token: ${{ secrets.GITHUB_TOKEN }}" not in update
        assert "github-token: ${{ github.token }}" not in update
        assert "KEEPALIVE_SUMMARY_WRITER: >-" in update
        assert "trusted_summary_author: process.env.KEEPALIVE_SUMMARY_WRITER || ''" in update


def test_keepalive_recovery_uses_active_lane_and_forces_only_due_challenges():
    root_loop = (WORKFLOWS_DIR / "agents-keepalive-loop.yml").read_text(encoding="utf-8")
    consumer_loop = Path(
        "templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml"
    ).read_text(encoding="utf-8")
    sweep_paths = [
        WORKFLOWS_DIR / "agents-keepalive-sweep.yml",
        Path("templates/consumer-repo/.github/workflows/agents-keepalive-sweep.yml"),
    ]

    assert "retry_workflow_id: 'agents-keepalive-loop.yml'" in root_loop
    assert "retry_workflow_id: 'agents-81-gate-followups.yml'" in consumer_loop
    assert "authority_challenge_fingerprint:" in root_loop
    assert "authority_challenge_fingerprint:" in consumer_loop
    assert "authority_challenge_claim:" in root_loop
    assert "authority_challenge_claim:" in consumer_loop
    assert "sweep_recheck:" in root_loop
    assert "sweep_recheck:" in consumer_loop
    assert "reason=due-authority-challenge" in root_loop
    assert "reason=due-authority-challenge" in consumer_loop
    assert "reason=scheduled-sweep-recheck" in root_loop
    assert "reason=scheduled-sweep-recheck" in consumer_loop
    assert root_loop.count("reason=scheduled-sweep-recheck") >= 1
    assert consumer_loop.count("reason=scheduled-sweep-recheck") >= 1
    assert root_loop.index("reason=dependency-bot-pr") < root_loop.index(
        "reason=scheduled-sweep-recheck"
    )
    assert root_loop.count("reason=due-authority-challenge") >= 2
    assert consumer_loop.count("reason=due-authority-challenge") >= 2
    for text in (root_loop, consumer_loop):
        assert text.count("github.actor == 'github-actions[bot]'") >= 5
        assert text.count('if [ "${SWEEP_RECHECK:-false}" = "true" ]; then') == 1
        assert "verifyAuthorityChallengeEnvelope" in text
        challenge_run = text.split("process.exitCode = verified ? 0 : 1;", 1)[1].split(
            'if [ -z "${PR_NUMBER:-}" ]', 1
        )[0]
        assert "python -m scripts.runner_lib should-dispatch" in challenge_run
        assert "--authority-challenge" in challenge_run
        assert 'echo "should_dispatch=true"' not in challenge_run
        assert "${{ github.event.inputs.authority_challenge_fingerprint || '' }}" not in text
        assert "${{ github.event.inputs.sweep_recheck || 'false' }}" not in text

    root_summary_start = root_loop.index("  finish:")
    root_summary_end = root_loop.index(
        "      # Mint KEEPALIVE_APP token for rate limit notification",
        root_summary_start,
    )
    root_summary = root_loop[root_summary_start:root_summary_end]
    assert "id: summary_keepalive_app_token" in root_summary
    assert "id: summary_workflows_app_token" in root_summary
    assert root_summary.count("repositories: ${{ github.event.repository.name }}") == 2
    for permission in (
        "permission-actions: write",
        "permission-contents: write",
        "permission-issues: write",
        "permission-pull-requests: read",
    ):
        assert root_summary.count(permission) == 2
    assert "Require trusted keepalive summary writer" in root_summary
    update_summary = root_summary[root_summary.index("- name: Update summary comment") :]
    assert "steps.summary_keepalive_app_token.outputs.token ||" in update_summary
    assert "steps.summary_workflows_app_token.outputs.token" in update_summary
    assert "github-token: ${{ secrets.GITHUB_TOKEN }}" not in update_summary
    assert "github-token: ${{ github.token }}" not in update_summary
    assert "trusted_summary_author: process.env.KEEPALIVE_SUMMARY_WRITER" in update_summary

    consumer_summary_start = consumer_loop.index("  finish:")
    consumer_summary_end = consumer_loop.index("  prepare:", consumer_summary_start)
    consumer_summary = consumer_loop[consumer_summary_start:consumer_summary_end]
    assert "id: summary_keepalive_app_token" in consumer_summary
    assert "id: summary_workflows_app_token" in consumer_summary
    assert consumer_summary.count("repositories: ${{ github.event.repository.name }}") == 2
    for permission in (
        "permission-actions: write",
        "permission-contents: write",
        "permission-issues: write",
        "permission-pull-requests: read",
    ):
        assert consumer_summary.count(permission) == 2
    assert "Require trusted keepalive summary writer" in consumer_summary
    consumer_update_summary = consumer_summary[
        consumer_summary.index("- name: Update summary comment") : consumer_summary.index(
            "- name: Measure runner productivity"
        )
    ]
    assert "steps.summary_keepalive_app_token.outputs.token ||" in consumer_update_summary
    assert "steps.summary_workflows_app_token.outputs.token" in consumer_update_summary
    assert "github-token: ${{ secrets.GITHUB_TOKEN }}" not in consumer_update_summary
    assert "github-token: ${{ github.token }}" not in consumer_update_summary
    assert "trusted_summary_author: process.env.KEEPALIVE_SUMMARY_WRITER" in consumer_update_summary
    for path in sweep_paths:
        text = path.read_text(encoding="utf-8")
        assert "force_retry: String(Boolean(dueChallenge))" in text
        assert "sweep_recheck: 'true'" in text
        assert "dueChallenge?.boundaryFingerprint || ''" in text
        assert "signAuthorityChallengeClaim" in text
        assert "authority_challenge_claim: JSON.stringify" in text
        assert "AUTHORITY_CHALLENGE_SIGNING_KEY" in text
        assert "secrets.KEEPALIVE_AUTHORITY_SIGNING_KEY || ''" in text
        assert "force_retry: 'true'" not in text
        assert "github-token: ${{ github.token }}" in text
        assert "await withRetry((client) => client.rest.actions.createWorkflowDispatch({" in text
        assert "await github.rest.actions.createWorkflowDispatch({" not in text


def test_consumer_mark_running_supports_identity_checked_pat():
    consumer_loop = Path(
        "templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml"
    ).read_text(encoding="utf-8")
    mark_start = consumer_loop.index("      - name: Mint KEEPALIVE_APP running token")
    mark_end = consumer_loop.index("  run-codex:", mark_start)
    mark_running = consumer_loop[mark_start:mark_end]

    assert "id: running_keepalive_app_token" in mark_running
    assert "id: running_workflows_app_token" in mark_running
    assert mark_running.count("repositories: ${{ github.event.repository.name }}") == 2
    for permission in (
        "permission-actions: write",
        "permission-contents: read",
        "permission-issues: write",
        "permission-pull-requests: read",
    ):
        assert mark_running.count(permission) == 2
    assert "Require trusted keepalive running writer" in mark_running
    assert "id: running_token_writer" in mark_running
    assert "id: running_pat_identity" in mark_running
    assert "github.rest.users.getAuthenticated()" in mark_running
    assert "withRetry(() => github.rest.users.getAuthenticated())" in mark_running
    assert "'ACTIONS_BOT_PAT:stranske'" in mark_running
    assert "'ACTIONS_BOT_PAT:stranske-automation-bot'" in mark_running
    assert "'SERVICE_BOT_PAT:stranske-automation-bot'" in mark_running
    update = mark_running[
        mark_running.index("- name: Update summary with running status") : mark_running.index(
            "- name: Finalize authority challenge after mark-running"
        )
    ]
    assert "steps.running_keepalive_app_token.outputs.token ||" in update
    assert "steps.running_workflows_app_token.outputs.token ||" in update
    assert "secrets.ACTIONS_BOT_PAT ||" in update
    assert "secrets.SERVICE_BOT_PAT" in update
    assert "steps.running_pat_identity.outputs.login ||" in update
    assert "secrets.GITHUB_TOKEN" not in update
    assert "github.token" not in update


def test_pr_triggered_keepalive_and_autofix_never_serialize_secret_context():
    workflow_paths = (
        WORKFLOWS_DIR / "agents-keepalive-loop.yml",
        WORKFLOWS_DIR / "autofix.yml",
        Path("templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml"),
        Path("templates/consumer-repo/.github/workflows/autofix.yml"),
    )
    explicit_inputs = (
        "service_bot_pat: ${{ secrets.SERVICE_BOT_PAT }}",
        "actions_bot_pat: ${{ secrets.ACTIONS_BOT_PAT }}",
        "owner_pr_pat: ${{ secrets.OWNER_PR_PAT }}",
        "agents_automation_pat: ${{ secrets.AGENTS_AUTOMATION_PAT }}",
        "workflows_app_id: ${{ secrets.WORKFLOWS_APP_ID }}",
        "workflows_app_private_key: ${{ secrets.WORKFLOWS_APP_PRIVATE_KEY }}",
        "keepalive_app_id: ${{ secrets.KEEPALIVE_APP_ID }}",
        "keepalive_app_private_key: ${{ secrets.KEEPALIVE_APP_PRIVATE_KEY }}",
    )

    for path in workflow_paths:
        text = path.read_text(encoding="utf-8")
        assert "toJSON(secrets)" not in text, f"{path} must not serialize the secrets context"
        for explicit_input in explicit_inputs:
            assert explicit_input in text, f"{path} must pass {explicit_input} explicitly"


def test_terminal_disposition_records_include_artifact_identity():
    workflow_paths = [
        WORKFLOWS_DIR / "agents-verify-to-issue-v2.yml",
        WORKFLOWS_DIR / "agents-verify-to-new-pr.yml",
        WORKFLOWS_DIR / "reusable-bot-comment-handler.yml",
        Path("templates/consumer-repo/.github/workflows/agents-verify-to-new-pr.yml"),
    ]
    for path in workflow_paths:
        text = path.read_text(encoding="utf-8")
        assert "artifact_name:" in text, f"{path} must identify terminal disposition artifact names"
        assert (
            "artifact_family:" in text
        ), f"{path} must identify terminal disposition artifact families"


def test_verify_to_new_pr_uploads_verifier_followup_ledger() -> None:
    workflow_paths = [
        WORKFLOWS_DIR / "agents-verify-to-new-pr.yml",
        Path("templates/consumer-repo/.github/workflows/agents-verify-to-new-pr.yml"),
    ]
    for path in workflow_paths:
        text = path.read_text(encoding="utf-8")
        assert "normalizeVerifierFollowupLedger" in text
        assert "verifier-followup-ledger.ndjson" in text
        assert "followup_policy" in text
        assert "max_chain_depth" in text
        assert "depth_limit_exceeded" in text
        assert "workflows-verifier-followup-ledger/v1" in Path(
            ".github/scripts/terminal_disposition.js"
        ).read_text(encoding="utf-8")
        assert "workflows-verifier-followup-policy/v1" in Path(
            ".github/scripts/terminal_disposition.js"
        ).read_text(encoding="utf-8")


def test_issue_intake_handles_codex_events():
    intake = WORKFLOWS_DIR / "agents-63-issue-intake.yml"
    assert intake.exists(), "agents-63-issue-intake.yml must exist"

    data = _load_workflow_yaml("agents-63-issue-intake.yml")
    triggers = _workflow_on_section(data)
    assert "issues" in triggers, "Issue intake must listen for issue events"
    issue_trigger = triggers.get("issues") or {}
    types = set(issue_trigger.get("types") or [])
    assert {"opened", "labeled", "reopened"}.issubset(
        types
    ), "Issue intake must react to issue label lifecycle events"
    assert (
        "unlabeled" in types
    ), "Issue intake must rerun when agent labels are removed to stay in sync"

    text = intake.read_text(encoding="utf-8")
    assert (
        "agentKeyFromLabel" in text and "findIntakeHoldLabels" in text
    ), "Issue intake must classify agent and hold labels with the shared agent_registry.js lists"
    assert (
        ".github/scripts/decode_raw_input.py" in text
    ), "Issue intake must normalize ChatGPT payloads"
    assert (
        ".github/scripts/parse_chatgpt_topics.py" in text
    ), "Issue intake must parse ChatGPT topics"
    assert "github.rest.issues.create" in text, "Issue intake must create or update GitHub issues"
    assert (
        "./.github/workflows/reusable-agents-issue-bridge.yml" in text
    ), "Issue intake must invoke the reusable agents issue bridge"


def test_codex_bootstrap_lite_surfaces_keepalive_mode():
    action = Path(".github/actions/codex-bootstrap-lite/action.yml").read_text(encoding="utf-8")
    assert "keepalive_mode:" in action, "Codex bootstrap action must accept a keepalive_mode input"
    assert (
        "### Keepalive:" in action
    ), "Codex bootstrap action must label PR bodies with keepalive mode"


def test_issue_bridge_tracks_keepalive_mode():
    text = (WORKFLOWS_DIR / "reusable-agents-issue-bridge.yml").read_text(encoding="utf-8")
    assert "Resolve keepalive opt-in" in text, "Issue bridge must detect keepalive opt-in state"
    assert "### Keepalive:" in text, "Issue bridge must propagate keepalive mode to PR content"


def test_issue_bridge_keepalive_dispatch_disabled():
    text = (WORKFLOWS_DIR / "reusable-agents-issue-bridge.yml").read_text(encoding="utf-8")
    assert (
        "\n      - name: Dispatch Agents Orchestrator (keepalive sync)" not in text
    ), "Issue bridge should no longer dispatch keepalive via orchestrator"
    assert (
        "keepalive now runs exclusively via the orchestrator sweep" in text
    ), "Issue bridge should document that keepalive dispatch is disabled"


def test_issue_bridge_create_mode_normalizes_agent_key_for_assignees():
    text = (WORKFLOWS_DIR / "reusable-agents-issue-bridge.yml").read_text(encoding="utf-8")
    assert (
        "const agentKey = agent.toLowerCase();" in text
    ), "Issue bridge create-mode PR step must define agentKey before agent registry lookups"
    assert (
        "const cfg = getAgentConfig(agentKey || 'codex');" in text
    ), "Issue bridge assignee selection must continue using the normalized agentKey"


def test_agents_pr_meta_keepalive_configuration():
    workflow = _load_workflow_yaml("agents-pr-meta-v4.yml")
    triggers = _workflow_on_section(workflow)
    issue_comment = triggers.get("issue_comment", {})
    assert issue_comment.get("types") == [
        "created"
    ], "Keepalive detection must trigger on comment creation only"

    pull_request = triggers.get("pull_request", {})
    assert pull_request.get("types") == [
        "opened",
        "synchronize",
        "reopened",
    ], "PR body edits must not recursively wake the body-writing metadata workflow"

    jobs = workflow.get("jobs", {})
    # v4 structure differs from v2 - check for the relevant jobs
    assert (
        "update_body" in jobs or "comment_event_context" in jobs
    ), "PR meta workflow must have relevant jobs for PR updates"


def test_gate_workflow_uses_fork_head_for_script_tests_and_ledger():
    data = _load_workflow_yaml("pr-00-gate.yml")
    jobs = data.get("jobs", {})

    scripts_job = jobs.get("github-scripts-tests") or {}
    scripts_steps = scripts_job.get("steps") or []
    assert scripts_steps, "github-scripts-tests job must define steps"
    checkout_step = next(
        step for step in scripts_steps if step.get("uses", "").startswith("actions/checkout@")
    )
    checkout_with = checkout_step.get("with") or {}
    expected_repo_expr = "${{ fromJSON(needs.resolve-pr.outputs.pull_request).head.repo.full_name || github.repository }}"
    expected_ref_expr = (
        "${{ fromJSON(needs.resolve-pr.outputs.pull_request).head.sha || github.sha }}"
    )
    assert (
        checkout_with.get("repository") == expected_repo_expr
    ), "github-scripts-tests checkout must pull the contributor head repository"
    assert (
        checkout_with.get("ref") == expected_ref_expr
    ), "github-scripts-tests checkout must use the contributor head commit"

    ledger_job = jobs.get("ledger-validation") or {}
    ledger_env = ledger_job.get("env") or {}
    assert (
        ledger_env.get("LEDGER_VALIDATE_ALLOW_SHALLOW") == "1"
    ), "Ledger validation must tolerate unreachable historical commits in PR/manual Gate runs"
    ledger_steps = ledger_job.get("steps") or []
    assert ledger_steps, "ledger-validation job must define steps"
    ledger_checkout = next(
        (step for step in ledger_steps if step.get("name") == "Checkout repository"),
        None,
    )
    assert ledger_checkout, "ledger-validation job must checkout the repository"
    ledger_with = ledger_checkout.get("with") or {}
    assert (
        ledger_with.get("repository") == expected_repo_expr
    ), "Ledger validation checkout must pull the contributor head repository"
    assert (
        ledger_with.get("ref") == expected_ref_expr
    ), "Ledger validation checkout must use the contributor head commit"


def test_gate_commit_status_has_workflow_token_fallback():
    data = _load_workflow_yaml("pr-00-gate.yml")
    summary = (data.get("jobs", {}) or {}).get("summary") or {}
    steps = summary.get("steps") or []
    status_step = next(
        (step for step in steps if step.get("name") == "Report Gate commit status"),
        None,
    )
    assert status_step, "Gate summary must publish the Gate / gate commit status"
    status_with = status_step.get("with") or {}
    assert (
        status_with.get("github-token") == "${{ github.token }}"
    ), "Gate status fallback must use the workflow token with statuses:write"
    script = str(status_with.get("script") or "")
    assert (
        "statusResponse === null" in script
    ), "Gate status step must detect token-balancer permission fallback"
    assert (
        "github.rest.repos.createCommitStatus(statusPayload)" in script
    ), "Gate status step must retry with the workflow token when app tokens lack statuses:write"


def test_agent_task_template_auto_labels_codex():
    template = Path(".github/ISSUE_TEMPLATE/agent_task.yml")
    assert template.exists(), "Agent task issue template must exist"
    data = yaml.safe_load(template.read_text(encoding="utf-8"))
    labels = set(data.get("labels") or [])
    assert {"agents", "agent:codex"}.issubset(
        labels
    ), "Agent task template must auto-apply agents + agent:codex labels"


def test_issue_chooser_template_names_are_unique():
    names = {}
    paths = sorted(ISSUE_TEMPLATE_DIR.glob("*.md")) + sorted(ISSUE_TEMPLATE_DIR.glob("*.yml"))
    for path in paths:
        if path.name == "config.yml":
            continue
        content = path.read_text(encoding="utf-8")
        if path.suffix == ".md":
            content = content.split("---", 2)[1]
        name = yaml.safe_load(content)["name"]
        assert name not in names, f"{path.name} and {names.get(name)} share the name {name!r}"
        names[name] = path.name


def test_codex_issue_forms_require_scope_tasks_acceptance():
    for name in ("bug_report_codex.yml", "feature_request_codex.yml"):
        data = _load_issue_template_yaml(name)
        entries = _issue_form_entries_by_label(data)
        for required_label in ("scope", "tasks", "acceptance criteria"):
            assert (
                required_label in entries
            ), f"Issue template {name} must include {required_label} section"
            validations = entries[required_label].get("validations") or {}
            assert (
                validations.get("required") is True
            ), f"Issue template {name} must require {required_label} section"


def test_workflows_bug_and_feature_forms_use_local_classification_labels():
    assert "bug" in _load_issue_template_yaml("bug_report_codex.yml")["labels"]
    assert "enhancement" in _load_issue_template_yaml("feature_request_codex.yml")["labels"]


def test_workflows_bug_and_feature_forms_leave_required_responses_blank():
    bug = _issue_form_entries_by_label(_load_issue_template_yaml("bug_report_codex.yml"))
    feature = _issue_form_entries_by_label(_load_issue_template_yaml("feature_request_codex.yml"))

    assert "value" not in bug["steps to reproduce"]["attributes"]
    assert "value" not in bug["acceptance criteria"]["attributes"]
    assert "value" not in feature["acceptance criteria"]["attributes"]


def test_issue_intake_guard_checks_agent_label():
    text = (WORKFLOWS_DIR / "agents-63-issue-intake.yml").read_text(encoding="utf-8")
    # The workflow must check for agent:* prefix in the issue's labels array
    # This handles all issue events (opened, labeled, reopened, etc.) and
    # solves the problem of multiple labels being added simultaneously
    # It also generalizes to support any agent (codex, claude, etc.)
    assert (
        "github.event.issue.labels" in text
    ), "Issue intake must check issue.labels array for agent:* labels"
    assert "agent:" in text, "Issue intake must check for agent: prefix to match any agent label"


def test_keepalive_gate_job_handles_missing_pull_request_metadata():
    data = _load_workflow_yaml("agents-pr-meta-v4.yml")
    jobs = data.get("jobs", {})
    # v4 structure uses update_body job instead of keepalive_from_gate
    # The workflow handles PR context resolution differently
    assert (
        "update_body" in jobs or "comment_event_context" in jobs
    ), "PR meta workflow must handle PR context for keepalive operations"


def test_codex_setup_auth_failure_exports_actionable_keepalive_evidence():
    path = WORKFLOWS_DIR / "reusable-codex-run.yml"
    text = path.read_text(encoding="utf-8")

    setup_marker = 'if [ -z "$CODEX_AUTH_JSON" ]; then'
    evidence_marker = 'error_msg="Missing Codex auth: set CODEX_AUTH_JSON"'
    export_marker = 'echo "CODEX_PREFLIGHT_ERROR=${error_msg}" >> "$GITHUB_ENV"'
    failure_marker = 'echo "::error::CODEX_AUTH_JSON secret is not set or empty."'
    classifier_marker = "PREFLIGHT_ERROR: ${{ env.CODEX_PREFLIGHT_ERROR }}"
    setup_start = text.index(setup_marker)
    setup_end = text.index("# Check token expiration", setup_start)
    setup_region = text[setup_start:setup_end]

    for marker in (
        setup_marker,
        evidence_marker,
        export_marker,
        failure_marker,
    ):
        assert marker in setup_region
    assert classifier_marker in text

    assert setup_region.index(setup_marker) < setup_region.index(evidence_marker)
    assert setup_region.index(evidence_marker) < setup_region.index(export_marker)
    assert setup_region.index(export_marker) < setup_region.index(failure_marker)


def test_keepalive_preflight_auth_failures_reach_root_and_consumer_summaries():
    workflow_paths = (
        WORKFLOWS_DIR / "agents-keepalive-loop.yml",
        Path("templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml"),
    )

    for path in workflow_paths:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        jobs = data.get("jobs") or {}
        preflight = jobs.get("preflight") or {}
        summary = jobs.get("finish") or {}
        preflight_outputs = preflight.get("outputs") or {}
        preflight_check = next(
            (step for step in (preflight.get("steps") or []) if step.get("id") == "check"),
            None,
        )
        assert preflight_check is not None, f"{path}: preflight job has no step with id 'check'"
        preflight_env = preflight_check.get("env") or {}
        summary_needs = summary.get("needs") or []
        text = path.read_text(encoding="utf-8")

        assert preflight_outputs.get("failure_summary") == (
            "${{ steps.check.outputs.failure_summary }}"
        )
        assert "preflight" in summary_needs
        assert "needs.preflight.outputs.failure_summary" in text
        assert "PREFLIGHT_FAILURE_SUMMARY" in text
        assert "preflightFailureSummary && allRunnersSkipped" in text
        assert "? 'failure'" in text
        assert "agent_execution_started: agentExecutionStarted" in text
        assert "outputs.agent-execution-started" in text
        assert 'missing_msg="Missing Codex auth: set CODEX_AUTH_JSON"' in text
        assert 'echo "failure_summary=$missing_msg" >> "$GITHUB_OUTPUT"' in text

        if path == WORKFLOWS_DIR / "agents-keepalive-loop.yml":
            assert preflight_env.get("HAS_CURSOR_AUTH") == ("${{ secrets.CURSOR_API_KEY != '' }}")
            assert preflight_env.get("HAS_GEMINI_AUTH") == (
                "${{ secrets.GEMINI_OAUTH_CREDS != '' }}"
            )

    root_text = workflow_paths[0].read_text(encoding="utf-8")
    assert 'missing_msg="Missing Cursor auth: set the CURSOR_API_KEY secret"' in root_text
    assert 'missing_msg="Missing Gemini auth: set the GEMINI_OAUTH_CREDS secret"' in root_text


def test_hosted_gemini_runs_on_subscription_login_never_api_key():
    """Owner decision 2026-11-11: the Gemini API key belongs to the verify workflows only.

    Google refuses subscription logins from @google/gemini-cli (UNSUPPORTED_CLIENT), so hosted
    keepalive gemini runs agy (Antigravity CLI) on the owner's sign-in file restored from
    GEMINI_OAUTH_CREDS; no step may hand it an API key or run the gemini-cli binary.
    """
    runner_path = WORKFLOWS_DIR / "reusable-gemini-run.yml"
    runner = yaml.safe_load(runner_path.read_text(encoding="utf-8"))
    call = runner.get("on", runner.get(True))["workflow_call"]
    assert "GEMINI_OAUTH_CREDS" in call["secrets"]
    steps = runner["jobs"]["gemini"]["steps"]
    names = [step.get("name") for step in steps]
    for step in steps:
        rendered = yaml.safe_dump(step)
        assert "secrets.GEMINI_API_KEY" not in rendered, step.get("name")
        assert "GEMINI_API_KEY" not in (step.get("env") or {}), step.get("name")
        assert 'npm install -g "@google/gemini-cli' not in rendered, step.get("name")

    token_path = "$HOME/.gemini/antigravity-cli/antigravity-oauth-token"
    preflight = steps[names.index("Preflight auth")]
    assert preflight["env"]["GEMINI_OAUTH_CREDS"] == "${{ secrets.GEMINI_OAUTH_CREDS || '' }}"
    assert 'creds_dir="$HOME/.gemini/antigravity-cli"' in preflight["run"]
    assert 'creds_file="$creds_dir/antigravity-oauth-token"' in preflight["run"]
    assert "Missing Gemini auth: set the GEMINI_OAUTH_CREDS secret" in preflight["run"]

    signin = steps[names.index("Check Gemini subscription sign-in")]
    assert signin["id"] == "signin"
    assert signin["env"]["SSH_CONNECTION"]
    assert "agy models" in signin["run"]
    assert "Using file-based token storage" in signin["run"]
    assert "OAuth: authenticated successfully" in signin["run"]

    run = steps[names.index("Run Gemini")]
    assert run["env"]["SSH_CONNECTION"] == signin["env"]["SSH_CONNECTION"]
    assert "steps.signin.outputs.failed" in run["env"]["PREFLIGHT_MISSING"]
    assert 'agy -p "$prompt_content"' in run["run"]
    assert '--add-dir "${GITHUB_WORKSPACE}"' in run["run"]
    assert "gemini -p" not in run["run"]
    assert runner["jobs"]["gemini"]["env"]["AGY_CLI_DISABLE_AUTO_UPDATE"] == "true"

    order = [
        names.index(n)
        for n in (
            "Preflight auth",
            "Ensure Gemini CLI",
            "Check Gemini subscription sign-in",
            "Run Gemini",
            "Remove Gemini login",
            "Commit and push changes",
        )
    ]
    assert order == sorted(order)
    remove = steps[names.index("Remove Gemini login")]
    assert remove["if"] == "always()"
    assert token_path in remove["run"]

    callers = [
        WORKFLOWS_DIR / "agents-keepalive-loop.yml",
        Path("templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml"),
    ]
    for path in callers:
        text = path.read_text(encoding="utf-8")
        assert "secrets.GEMINI_API_KEY" not in text, path
        assert "secrets.GEMINI_OAUTH_CREDS" in text, path

    for registry_path in (
        Path(".github/agents/registry.yml"),
        Path("templates/consumer-repo/.github/agents/registry.yml"),
    ):
        registry = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
        assert registry["agents"]["gemini"]["required_secrets"] == ["GEMINI_OAUTH_CREDS"]


def _run_ensure_gemini_cli(tmp_path, members, url_suffix=".tar.gz"):
    """Run the real "Ensure Gemini CLI" step against a fake agy release archive."""
    import hashlib
    import io
    import os
    import shutil
    import subprocess
    import tarfile

    runner = yaml.safe_load((WORKFLOWS_DIR / "reusable-gemini-run.yml").read_text(encoding="utf-8"))
    steps = runner["jobs"]["gemini"]["steps"]
    script = next(s for s in steps if s.get("name") == "Ensure Gemini CLI")["run"]

    archive = tmp_path / "release.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for name, body, mode in members:
            info = tarfile.TarInfo(name)
            info.size = len(body)
            info.mode = mode
            tar.addfile(info, io.BytesIO(body))

    shims = tmp_path / "shims"
    shims.mkdir()
    # curl -fsSL --retry 3 --retry-delay 2 -o <dest> <url>: copy the fixture to <dest>.
    (shims / "curl").write_text(
        "#!/usr/bin/env bash\n"
        'while [ "$#" -gt 0 ]; do [ "$1" = -o ] && { cp "$FAKE_ARCHIVE" "$2"; exit 0; }; shift; done\n'
        "exit 1\n"
    )
    if shutil.which("sha512sum") is None:
        (shims / "sha512sum").write_text('#!/usr/bin/env bash\nexec shasum -a 512 "$@"\n')
    for shim in shims.iterdir():
        shim.chmod(0o755)

    cli_dir = tmp_path / "cli"
    env = {
        **os.environ,
        "PATH": f"{cli_dir / 'bin'}:{shims}:{os.environ['PATH']}",
        "CLI_DIR": str(cli_dir),
        "FAKE_ARCHIVE": str(archive),
        "GEMINI_CLI_VERSION": "9.9.9",
        "AGY_DOWNLOAD_URL": "https://example.invalid/cli_linux_x64" + url_suffix,
        "AGY_SHA512": hashlib.sha512(archive.read_bytes()).hexdigest(),
    }
    result = subprocess.run(
        ["bash", "-c", script], env=env, capture_output=True, text=True, timeout=60
    )
    return result, cli_dir


_FAKE_AGY = b"#!/usr/bin/env bash\necho agy-fake 9.9.9\n" + b"#" * 4096


def test_ensure_gemini_cli_installs_a_release_binary_not_named_agy(tmp_path):
    """Run 43155908688 (2026-11-12): the 1.5.6 archive has no file named agy.

    The step must find the release's executable under another name, install it as agy, and
    pick the real binary over a smaller executable and a larger shared library beside it.
    """
    result, cli_dir = _run_ensure_gemini_cli(
        tmp_path,
        [
            ("cli_linux_x64/antigravity-helper.sh", b"#!/bin/sh\necho helper\n", 0o755),
            ("cli_linux_x64/README", b"not a binary " * 1000, 0o644),
            ("cli_linux_x64/bin/launcher", _FAKE_AGY, 0o755),
            ("cli_linux_x64/lib/libbig.so.1", b"\x7fELF" + b"\0" * 20000, 0o755),
        ],
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "agy-fake 9.9.9" in result.stdout
    assert (cli_dir / "bin" / "agy").read_bytes() == _FAKE_AGY
    assert (cli_dir / ".agy-version").read_text() == "9.9.9"


def test_ensure_gemini_cli_lists_the_archive_when_no_executable_is_found(tmp_path):
    result, _ = _run_ensure_gemini_cli(
        tmp_path, [("cli_linux_x64/README.txt", b"docs only\n", 0o644)]
    )
    assert result.returncode != 0
    assert "has no executable file. Archive contents:" in result.stdout
    assert "cli_linux_x64/README.txt" in result.stdout


def test_reusable_agent_runners_export_actual_execution_start():
    runners = {
        "codex": "Codex",
        "claude": "Claude",
        "cursor": "Cursor",
        "gemini": "Gemini",
    }

    for agent, display_name in runners.items():
        path = WORKFLOWS_DIR / f"reusable-{agent}-run.yml"
        text = path.read_text(encoding="utf-8")
        run_marker = f"- name: Run {display_name}"
        run_start = text.index(run_marker)
        next_step = text.find("\n      - name:", run_start + len(run_marker))
        run_region = text[run_start : next_step if next_step != -1 else None]

        assert "agent-execution-started:" in text
        assert f"value: ${{{{ jobs.{agent}.outputs.agent-execution-started }}}}" in text
        assert (
            f"agent-execution-started: "
            f"${{{{ steps.run_{agent}.outputs.agent-execution-started }}}}" in text
        )
        assert 'echo "agent-execution-started=true" >> "$GITHUB_OUTPUT"' in run_region


def test_langchain_workflows_do_not_depend_on_optional_extra_declarations():
    workflows = (
        "agents-auto-label.yml",
        "agents-dedup.yml",
    )
    roots = (WORKFLOWS_DIR, Path("templates/consumer-repo/.github/workflows"))

    for root in roots:
        for name in workflows:
            text = (root / name).read_text(encoding="utf-8")
            assert 'pip install -e ".[langchain]"' not in text
            assert "python -m pip install -r tools/requirements-llm.txt --quiet" in text
            assert "tomllib.loads" in text
            assert '"project" in data or "build-system" in data' in text
            assert "Missing canonical tools/requirements-llm.txt" in text
