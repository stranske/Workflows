'use strict';

const { validateIndependentFindingFromNative, collectFindingReviewState,
  validateNativeConversationDisposition, collectOriginatingCompletions,
  collectBoundInlineStockCompletion, receiverFixIdentity, isReceiverFindingPull,
  readReceiverFix, receiverFixPrecedesHead, proofReceipts } = require('./maint71_finding_verification');

const DEFAULT_REVIEW_POLICY = Object.freeze({
  minimum_responses: 1,
  quiet_period_minutes: 7,
  maximum_wait_minutes: 15,
  non_response_patterns: [],
});

const GENERATED_DELIVERY_REQUIRED_CONTEXTS = Object.freeze(['Gate / gate']);
const MAX_FORCED_RESTAGES = 2;
const CLAIM_EXPIRY = 2 * 60 * 60 * 1000;
const STALE_CANARY_HOURS = 6;
const CANARY_REFRESH_DEBOUNCE_MS = 6 * 60 * 60 * 1000;
const CANARY_SEALED_REFRESH_WAIT_MS = 60 * 60 * 1000;
// A cancelled exact-head Gate reached no verdict. Full reruns may replace it
// until this attempt number; the next one must come from a new head event.
const CANCELLED_GATE_MAX_ATTEMPT = 3;
// A completed exact-head Gate may be re-run for a newer seal on the same head
// until this attempt number. Past it (or after a startup_failure, which leaves
// no resolver job to prove freshness) the only drain is a base refresh from
// Maint 68: the refresh creates a new head, which starts the count again.
// GitHub refuses attempts past 50, so the bound stays well below that.
const PASSING_GATE_MAX_ATTEMPT = 6;
// The named evaluateSealedGate status that asks for a base refresh.
const GATE_BASE_REFRESH_STATUS = 'base_refresh_required';
// review_evidence key naming the head a strict base refresh was requested for.
const BASE_REFRESH_HEAD_EVIDENCE = 'base_refresh_head_sha';
const deliveryPayload = require('./consumer_delivery_digest');
const { reconcileLegacyCanaryHistory, coveredByCurrentBaseline,
  currentBaselineOwnerConflict } = require('./canary_history_reconciliation');
const { SEAL_PRECONDITION_REASONS } = require('../sync_pr_lease_contract');
const { parseBooleanInput } = require('./sync_pr_merge_contract');
const ACTIVE_SYNC_STATES = ['queued', 'in_progress', 'waiting', 'pending', 'requested'];
const LMS_GUARD_PLAN_ID = 'sha256:b7cb0896ec1aaedf1b58a9258e8ac9dfcd327c3e16211864bbc8bf6868c9cbf4';
const LMS_GUARD_RECEIVER = 'stranske/learning-management-system';
const LMS_GUARD_PATH = '.github/workflows/agents-guard.yml';

function matchesLmsGuardShipment(binding, shipment) {
  return ['plan_id', 'plan_scope', 'scope_base_sha', 'source_commit']
    .every(key => binding?.[key] === shipment[key]);
}

function shipmentReconciliation(context, binding, selector, cleanupBranches) {
  if (binding.plan_id === 'sha256:856033459e0c2b6136d7438721e8a489707de3fe35fd2ef6ea528e76403cb104') {
    throw new Error('LMS Guard shipment completed in signed LMS #895');
  }
  if (binding.plan_id !== LMS_GUARD_PLAN_ID) return null;
  const shipment = require('./lms_guard_shipment');
  if (!matchesLmsGuardShipment(binding, shipment.SHIPMENT) || !['candidate', 'campaign'].includes(selector)
    || cleanupBranches || context.eventName !== 'workflow_dispatch' || context.ref !== 'refs/heads/main'
    || `${context.repo?.owner}/${context.repo?.repo}` !== 'stranske/Workflows'
    || context.payload?.repository?.default_branch !== 'main'
    || process.env.GITHUB_WORKFLOW_REF !== 'stranske/Workflows/.github/workflows/maint-71-merge-sync-prs.yml@refs/heads/main') {
    throw new Error('lms_guard_shipment_scope_refused');
  }
  return shipment;
}

function shipmentReportRows(rows, candidate) {
  return rows.map(({ repo: repository, plan_id, source_commit, head_sha }) => {
    const [owner, repo] = repository.split('/');
    return { owner, repo, plan_id, source_commit, observed_head_sha: head_sha,
      ...(candidate ? { head_sha, status: 'evidence_recovered', branch: 'sync/workflows-candidate',
        delivery_disposition: 'no-change-canary-confirmed', active_review_thread_count: 0 }
        : { status: 'campaign_no_change_verified' }) };
  });
}

async function assertLmsGuardDelivery({ withRetry, owner, repo, pr, commit, metadata, canaryEvidence, shipment }) {
  const { parsePromotionEvidenceFromCommitMessage, validateSourceDeltaEvidenceBinding } =
    require('./sync_pr_merge_contract');
  const { parseDeliveryRecord } = require('../sync_pr_lease_contract');
  const record = parseDeliveryRecord(pr.body || '');
  const sourceBinding = validateSourceDeltaEvidenceBinding({
    metadata: shipment, deliveryRecord: record, commitMessage: commit?.message,
  });
  const promotion = parsePromotionEvidenceFromCommitMessage(commit?.message);
  const expected = buildCanaryPromotionEvidence(canaryEvidence.results, shipment.canaries);
  const actual = buildCanaryPromotionEvidence(promotion?.results || [], shipment.canaries);
  const { isDeepStrictEqual } = require('node:util');
  if (pr.head?.repo?.full_name !== shipment.receiver
    || pr.base?.repo?.full_name !== shipment.receiver || pr.base.ref !== 'main'
    || pr.base.sha !== shipment.receiver_base || pr.head.ref !== 'sync/workflows-delivery'
    || commit?.sha !== pr.head.sha || commit.parents?.length !== 1
    || commit.parents[0].sha !== shipment.receiver_base
    || commit.verification?.verified !== true || commit.verification.reason !== 'valid'
    || !sourceBinding.ok || !matchesLmsGuardShipment(metadata, shipment)
    || metadata?.sync_phase !== 'promote' || !expected.ok || !actual.ok
    || promotion?.schema !== expected.evidence.schema || promotion.version !== 1
    || !isDeepStrictEqual(actual.evidence.results, expected.evidence.results)
    || pr.changed_files !== 1) {
    throw new Error('lms_guard_shipment_signed_delivery_mismatch');
  }
  const files = await withRetry(client => client.paginate(client.rest.pulls.listFiles,
    { owner, repo, pull_number: pr.number, per_page: 100 }));
  if (files?.length !== 1 || files[0].filename !== LMS_GUARD_PATH
    || files[0].status !== 'modified' || files[0].sha !== shipment.receiver_blob) {
    throw new Error('lms_guard_shipment_receiver_blob_mismatch');
  }
}

async function recoverCancelledAgentsGuard(args) {
  return require('./maint71_agents_guard_recovery').recoverCancelledAgentsGuard({
    ...args, verifyPlan: verifiedCanaryRefreshPlan });
}

async function runAgentsGuardRecoveryTargets({ withRetry, context, targets, dryRunMode = false }) {
  if (!Array.isArray(targets) || !targets.length || targets.length > 10
    || targets.some(row => !/^stranske\/[\w.-]+$/.test(row?.repository || '')
      || row.repository.toLowerCase() === 'stranske/collab-admin'
      || !Number.isSafeInteger(row.pr) || row.pr < 1 || !/^[a-f0-9]{40}$/.test(row.head_sha || ''))
    || new Set(targets.map(row => `${row.repository}#${row.pr}`)).size !== targets.length) {
    throw new Error('guard_recovery_exact_targets_required');
  }
  const results = [];
  for (const target of targets) {
    const [owner, repo] = target.repository.split('/');
    const { data: pr } = await withRetry(client => client.rest.pulls.get({ owner, repo, pull_number: target.pr }));
    if (pr.head?.sha !== target.head_sha) {
      results.push({ ...target, mode: 'refused', reason: 'guard_requested_head_changed', blocking: 1, drainable: 1 });
      continue;
    }
    results.push({ ...target, ...await recoverCancelledAgentsGuard({ owner, repo, pr,
      withRetry, context, dryRunMode }) });
  }
  return { schema: 'workflows.agents-guard-recovery/v1', source_run_id: context?.runId,
    source_commit: context?.sha, results, requests: results.filter(row => row.mode === 'requested').length,
    blocking: results.filter(row => row.blocking).length };
}

// Share the fleet's existing exhausted-primary-limit policy with Gate readers.
function isPrimaryRateLimitExhausted(error) {
  const retryHelpers = require('../github-api-with-retry');
  const message = String(error?.message || error?.response?.data?.message || '');
  if (/secondary rate limit|abuse/i.test(message)) return false;
  return typeof retryHelpers.isRateLimitError === 'function'
    && typeof retryHelpers.isSecondaryRateLimitError === 'function'
    && retryHelpers.isRateLimitError(error)
    && !retryHelpers.isSecondaryRateLimitError(error);
}

function rethrowPrimaryRateLimit(error) {
  if (isPrimaryRateLimitExhausted(error)) throw error;
}

// GitHub may auto-delete a merged head before this cleanup runs. A failed
// delete is success only when a fresh ref read says absent AND repo access
// still works; a repository-level 404 must never masquerade as a missing ref.
async function deleteSyncBranch({ owner, repo, branch, withRetry }) {
  try {
    await withRetry(client => client.rest.git.deleteRef({ owner, repo, ref: `heads/${branch}` }));
    return { already_absent: false };
  } catch (error) {
    rethrowPrimaryRateLimit(error);
    if (![404, 422].includes(Number(error.status || error.response?.status))) throw error;
    try {
      await withRetry(client => client.rest.git.getRef({ owner, repo, ref: `heads/${branch}` }));
    } catch (readError) {
      rethrowPrimaryRateLimit(readError);
      if (Number(readError.status || readError.response?.status) !== 404) throw readError;
      await withRetry(client => client.rest.repos.get({ owner, repo }));
      return { already_absent: true };
    }
    throw error;
  }
}

function canaryHasBlockingReviewDebt(canary) {
  return require('./sync_pr_merge_contract').canaryReviewDebtIsBlocking({ ...canary,
    repo: canary.owner ? `${canary.owner}/${canary.repo}` : canary.repo });
}

function candidateSet(repositories) {
  return [...new Set(repositories.map((repo) => String(repo).trim()).filter(Boolean))].sort();
}

function canaryDriftKey(canary) {
  if (canary.mergeable_state !== 'behind') return '';
  if (!/^[a-f0-9]{40}$/.test(canary.default_branch_tip_sha || '')
    || !/^[a-f0-9]{40}$/.test(canary.head_sha || '')) {
    throw new Error('canary_refresh_default_tip_head_unknown');
  }
  return require('crypto').createHash('sha256')
    .update(`${canary.owner}/${canary.repo}:${canary.default_branch_tip_sha}:${canary.head_sha}`).digest('hex');
}

// Payload equality never grants health or merge authority. Recovery is bounded
// to the observed head and payload, independently of a prior producer success.
function canaryRecoveryKey(canary, state) {
  if (canary.mergeable_state === 'behind') return canaryDriftKey(canary);
  return require('crypto').createHash('sha256')
    .update(`${canary.owner}/${canary.repo}:${state.delivery_digest || state.sha}:${canary.head_sha}`).digest('hex');
}

function isFullCampaignPlan(plan) {
  return plan?.plan_scope === 'full'
    && /^sha256:[a-f0-9]{64}$/.test(plan.plan_id || '')
    && /^[a-f0-9]{40}$/.test(plan.source_commit || '')
    && !plan.scope_base_sha;
}

// Full-scope recovery must keep the immutable handoff. A verified sha256 plan
// and source are that handoff; anything else stays on the legacy main read.
function campaignBoundRefreshPlan(canary) {
  if (!canary) return null;
  if (canary.refresh_plan?.plan_scope === 'source-delta') return canary.refresh_plan;
  if (isFullCampaignPlan(canary.refresh_plan)) return canary.refresh_plan;
  if (canary.refresh_plan) return canary.refresh_plan;
  if (canary.plan_scope && canary.plan_scope !== 'full') return null;
  if (canary.scope_base_sha) return null;
  if (!isFullCampaignPlan({ plan_scope: 'full', plan_id: canary.plan_id,
    scope_base_sha: '', source_commit: canary.source_commit })) return null;
  return refreshPlanContext({ planId: canary.plan_id, planScope: 'full',
    scopeBaseSha: '', sourceSha: canary.source_commit });
}

function refreshPlanContext({ planId = '', planScope = 'full', scopeBaseSha = '', sourceSha = '', plan } = {}) {
  if (planScope === 'auto') planScope = 'full';
  if (!['full', 'source-delta'].includes(planScope)) throw new Error('canary_refresh_scope_unknown');
  if (planScope === 'source-delta' && (!/^sha256:[a-f0-9]{64}$/.test(planId)
    || !/^[a-f0-9]{40}$/.test(scopeBaseSha) || !/^[a-f0-9]{40}$/.test(sourceSha))) {
    throw new Error('canary_refresh_scoped_identity_unknown');
  }
  if (planScope === 'full' && scopeBaseSha) throw new Error('canary_refresh_full_base_forbidden');
  if (plan && (plan.plan_id !== planId || !Array.isArray(plan.entries) || !Array.isArray(plan.removals))) {
    throw new Error('canary_refresh_compiled_plan_changed');
  }
  return { plan_id: planId, plan_scope: planScope, scope_base_sha: scopeBaseSha,
    source_commit: sourceSha, ...(plan ? { plan } : {}) };
}

async function verifiedCanaryRefreshPlan({ owner, repo, pr, record, metadata, nativeHead, withRetry }) {
  const head = nativeHead || (await withRetry(client => client.rest.repos.getCommit({
    owner, repo, ref: pr.head.sha }))).data;
  const commit = head.commit || head;
  if (head.sha !== pr.head.sha || commit.verification?.verified !== true
    || commit.verification.reason !== 'valid') throw new Error('canary_refresh_native_head_unverified');
  const fields = Object.create(null);
  for (const line of String(commit.message || '').split(/\r?\n/)) {
    const match = line.match(/^(Consumer-sync plan ID|Plan scope|Scope base SHA|Source commit):\s*(.+?)\s*$/);
    if (!match) continue;
    if (Object.hasOwn(fields, match[1])) throw new Error('canary_refresh_duplicate_native_scope');
    fields[match[1]] = match[2];
  }
  const scope = fields['Plan scope'];
  const base = scope === 'full' && fields['Scope base SHA'] === 'full' ? '' : fields['Scope base SHA'];
  if (!record || fields['Consumer-sync plan ID'] !== record.plan_id
    || fields['Source commit'] !== record.source_commit
    || !/^[a-f0-9]{40}$/.test(fields['Source commit'] || '')
    || (record.head_observed_sha && record.head_observed_sha !== pr.head.sha)
    || String(metadata?.plan_scope || 'full') !== scope) throw new Error('canary_refresh_native_scope_mismatch');
  if (scope === 'source-delta') {
    const binding = require('./sync_pr_merge_contract').validateSourceDeltaEvidenceBinding({
      metadata, deliveryRecord: record, commitMessage: commit.message });
    if (!binding.ok) throw new Error(`canary_refresh_native_scope_mismatch:${binding.errors.join(',')}`);
  }
  return refreshPlanContext({ planId: record.plan_id, planScope: scope,
    scopeBaseSha: base, sourceSha: record.source_commit });
}

function sameRefreshPlan(left, right) {
  return ['plan_id', 'plan_scope', 'scope_base_sha', 'source_commit']
    .every(field => left?.[field] === right?.[field]);
}

async function readRefreshPayload(sha, candidates, refreshPlan) {
  try {
    return await deliveryPayload.readDeliveryPayload(sha, candidates,
      refreshPlan?.plan_scope === 'source-delta' ? refreshPlan : null);
  } catch (error) {
    console.log(`refresh: digest unavailable (${error.message || String(error)}); falling back to sha key`);
    return null;
  }
}

function shaRefreshFallback(state, now, runningDelivery = false) {
  if (state.refresh_plan?.plan_scope === 'source-delta') {
    return Object.assign(state, { eligible: false, state: 'unknown', producer_succeeded: false,
      queue_reason: 'scoped payload cannot fall back to a source-only receipt' });
  }
  return Object.assign(state, canaryRefreshDecision({ runs: state.runs || [], sha: state.sha,
    candidates: state.candidates, defaultBranch: state.default_branch || 'main',
    driftKey: state.drift_key, runningDelivery, now }), { queue_reason: undefined });
}

// Only behind canaries need this extra live read. Cache the promise (including
// failures) so the executor and final refresh pass observe one tip per repo/run.
async function readCanaryDefaultTip({ canary, withRetry, consumerTipCache }) {
  if (canary.mergeable_state !== 'behind') return;
  const key = `${canary.owner}/${canary.repo}`;
  if (!consumerTipCache.has(key)) {
    consumerTipCache.set(key, (async () => {
      const location = { owner: canary.owner, repo: canary.repo };
      const branch = canary.default_branch || (await withRetry((client) =>
        client.rest.repos.get(location))).data.default_branch;
      if (!branch) throw new Error('canary_refresh_default_branch_unknown');
      const { data } = await withRetry((client) => client.rest.repos.getBranch({
        ...location, branch,
      }));
      const tip = data.commit?.sha;
      if (!/^[a-f0-9]{40}$/.test(tip || '')) {
        throw new Error('canary_refresh_default_tip_unknown');
      }
      return tip;
    })());
  }
  canary.default_branch_tip_sha = await consumerTipCache.get(key);
}

// Reruns retain their run ID. Execution time must precede ID in receipt order.
// Observability only: never echo native error text or turn these fields into admission proof.
const REFRESH_REASON_CODES = new Set([
  'invalid_native_phase_repositories', 'invalid_native_plan', 'invalid_native_plan_targets',
  'noncanonical_native_plan_json',
  'native_plan_digest_mismatch', 'native_scope_archive_digest', 'native_scope_archive_members',
  'native_scope_artifact_absent_or_ambiguous', 'native_scope_artifact_attempt_window',
  'native_scope_artifact_identity_mismatch', 'native_scope_attempt_changed', 'native_scope_inventory_bound',
  'native_scope_inventory_changed', 'native_scope_inventory_duplicate', 'native_scope_inventory_incomplete',
  'native_scope_inventory_unreadable', 'native_scope_phase_binding', 'native_scope_plan_binding',
  'native_scope_prepare_mismatch', 'native_scope_run_identity_absent', 'native_scope_run_mismatch',
  'native_scope_step_ambiguous', 'native_scope_workflow_blob_mismatch', 'native_scope_workflow_source_unreadable',
  'native_scope_effect_disposition_unknown', 'native_scope_prior_attempt_unknown',
  'native_scope_receipt_identity_absent', 'native_scope_read_failed',
  'native_scope_schedule_workflow_unverified', 'native_scope_schedule_identity_mismatch',
  'native_scope_bootstrap_report_source_unverified', 'native_scope_bootstrap_artifacts_present',
  'native_scope_bootstrap_not_started',
]);
function refreshReceiptDiagnostic(run, receipt = {}, reason = receipt.reason) {
  const result = { state: ['completed', 'not_started', 'unknown'].includes(receipt.state) ? receipt.state : 'unknown',
    reason_code: REFRESH_REASON_CODES.has(reason) ? reason : receipt.state === 'unknown' && !reason
      ? 'native_scope_effect_disposition_unknown' : !reason && ['completed', 'not_started'].includes(receipt.state)
        ? null : 'native_scope_read_failed',
    source_identity_bound: receipt.proof?.source_identity_bound === true };
  for (const [key, value] of Object.entries({ run_id: run.id, run_attempt: run.run_attempt,
    artifact_id: receipt.proof?.artifact_id, prepare_job_id: receipt.proof?.prepare_job_id })) {
    if (Number.isSafeInteger(value) && value > 0) result[key] = value;
  }
  for (const [key, value] of Object.entries({ head_sha: run.head_sha, source_commit: receipt.source_commit,
    scope_base_sha: receipt.scope_base_sha, workflow_blob_sha: receipt.proof?.workflow_blob_sha })) {
    if (typeof value === 'string' && /^[a-f0-9]{40}$/.test(value)) result[key] = value;
  }
  if (result.state === 'not_started' && receipt.proof?.no_impact_canary_projection) {
    result.no_impact_canary_projection = receipt.proof.no_impact_canary_projection;
  }
  const operations = ['actions.getWorkflowRunAttempt', 'actions.listJobsForWorkflowRunAttempt',
    'actions.listWorkflowRunArtifacts', 'actions.getArtifact', 'actions.downloadArtifact',
    'actions.getWorkflowRun', 'repos.getContent.workflow', 'repos.getContent.report',
    'repos.getContent.canaries'];
  if (operations.includes(receipt.proof?.last_read)) result.last_read = receipt.proof.last_read;
  if (Number.isSafeInteger(receipt.proof?.http_status) && receipt.proof.http_status >= 100
    && receipt.proof.http_status <= 599) result.http_status = receipt.proof.http_status;
  if (/^sha256:[a-f0-9]{64}$/.test(receipt.plan_id || '')) result.plan_id = receipt.plan_id;
  if (['full', 'source-delta'].includes(receipt.plan_scope)) result.plan_scope = receipt.plan_scope;
  return result;
}
function syncJobStarted(job) {
  if (!job || typeof job.name !== 'string' || !/^Sync \S/.test(job.name)) return false;
  if (job.conclusion === 'skipped' || job.status === 'skipped' || job.conclusion == null) return false;
  if (job.conclusion === 'cancelled') {
    const steps = Array.isArray(job.steps) ? job.steps : [];
    const executed = steps.some(step => step && step.conclusion && step.conclusion !== 'skipped');
    const runner = (typeof job.runner_name === 'string' && job.runner_name !== '') || Number(job.runner_id) > 0;
    return executed || runner;
  }
  return job.status === 'in_progress' || ['success', 'failure', 'timed_out', 'action_required'].includes(job.conclusion);
}

// A failed Prepare before Sync starts, or a failure confined to PR creation
// in every unsuccessful Sync job, counts as infrastructure.
function canaryRefreshFailureClass(run) {
  if (!run || run.status !== 'completed' || !['failure', 'cancelled'].includes(run.conclusion)) return null;
  const jobs = Array.isArray(run.refresh_jobs) ? run.refresh_jobs : Array.isArray(run.jobs) ? run.jobs : null;
  if (!jobs) return null;
  // A cancelled run that never started a Sync job attempted nothing: the stable
  // writer queue replaced it, or it was stopped before the matrix. Holding the
  // next refresh for it latched the canaries for six hours (2026-11-07 01:39Z,
  // "refresh: skipped (cancelled)" while confirmed_not_started was 2).
  if (run.conclusion === 'cancelled') return jobs.some(syncJobStarted) ? 'consumer' : 'not_started';
  const prepareFailed = jobs.some(job => job?.name === 'Prepare sync from manifest' && job.conclusion === 'failure'
    && job.status !== 'queued' && job.status !== 'in_progress' && job.status !== 'waiting');
  const syncStarted = jobs.some(syncJobStarted);
  if (prepareFailed && !syncStarted) return 'infrastructure';
  const unsuccessfulSyncJobs = jobs.filter(job => syncJobStarted(job) && job.conclusion !== 'success');
  if (unsuccessfulSyncJobs.length > 0 && unsuccessfulSyncJobs.every(job => {
    if (job.conclusion !== 'failure' || !Array.isArray(job.steps)) return false;
    const steps = job.steps;
    const failedStep = steps.findIndex(step => step?.conclusion === 'failure');
    return steps[failedStep]?.name === 'Create sync PR'
      && steps.slice(0, failedStep).every(step => step?.conclusion === 'success')
      && !steps.slice(failedStep + 1).some(step => step?.conclusion === 'failure');
  })) return 'infrastructure';
  if (syncStarted) return 'consumer';
  return null;
}

function canaryRefreshFailureRows(runs) {
  const rows = [];
  for (const run of runs) {
    // Job evidence may be unreadable while a receipt already proves the run never started.
    const classification = canaryRefreshFailureClass(run)
      || (run?.status === 'completed' && run.conclusion === 'cancelled' && run.refresh_not_started
        ? 'not_started' : null);
    if (!['infrastructure', 'consumer', 'not_started'].includes(classification)) continue;
    const row = { classification };
    if (Number.isSafeInteger(run.id) && run.id > 0) row.run_id = run.id;
    const attempt = Number(run.run_attempt);
    if (Number.isSafeInteger(attempt) && attempt > 0) row.run_attempt = attempt;
    rows.push(row);
  }
  return rows;
}

function canaryRefreshDiagnostics(state) {
  const runs = Array.isArray(state.runs) ? state.runs : [];
  const unknown = runs.filter(run => run.refresh_unknown);
  const failureClassification = canaryRefreshFailureRows(runs);
  return { schema: 'workflows.canary-refresh-diagnostics/v1',
    state: ['unknown', 'success', 'unseen', 'writer-active', 'current-delivery-owned', ...ACTIVE_SYNC_STATES,
      'failure', 'cancelled', 'timed_out', 'action_required', 'completed', 'sealed-cycle'].includes(state.state)
      ? state.state : 'unknown', eligible: state.eligible === true,
    inventory: { observed: runs.length, native_receipts: runs.filter(run => run.refresh_receipt).length,
      unknown: unknown.length, potential_overwrites: runs.filter(run => run.refresh_potential_overwrite).length,
      confirmed_not_started: runs.filter(run => run.refresh_not_started).length,
      infrastructure_failures: failureClassification.filter(row => row.classification === 'infrastructure').length,
      consumer_failures: failureClassification.filter(row => row.classification === 'consumer').length,
      cancelled_before_sync: failureClassification.filter(row => row.classification === 'not_started').length },
    failure_classification: failureClassification.slice(0, 8),
    omitted_failure_classifications: Math.max(0, failureClassification.length - 8),
    blocking_receipt: unknown.find(run => run.id === state.run_id)?.refresh_receipt || null,
    ...(state.history_reconciliation ? { history_reconciliation: state.history_reconciliation } : {}),
    refusals: unknown.slice(0, 8).map(run => run.refresh_receipt || refreshReceiptDiagnostic(run)),
    omitted_refusals: Math.max(0, unknown.length - 8) };
}
async function reportCanaryRefreshDiagnostics({ core, state }) {
  // Source-delta always prints (native refusal inventory). Full/auto canary
  // refreshes only print when a failure was classified, so Maint 68 live logs
  // can show why an infrastructure miss did not debounce the next attempt.
  const diagnostic = canaryRefreshDiagnostics(state);
  const scoped = state.refresh_plan?.plan_scope === 'source-delta';
  const classified = diagnostic.inventory.infrastructure_failures > 0
    || diagnostic.inventory.consumer_failures > 0 || diagnostic.inventory.cancelled_before_sync > 0;
  if (!scoped && !classified) return;
  const encoded = JSON.stringify(diagnostic);
  core.notice(`canary-refresh-diagnostics: ${encoded}`);
  await core.summary.addRaw(`\nCanary refresh diagnostics\n\n\`\`\`json\n${encoded}\n\`\`\`\n`).write();
}

function newestRefreshExecution(a, b) {
  const started = run => Date.parse(run.run_started_at || run.created_at) || 0;
  return started(b) - started(a) || Number(b.run_attempt || 1) - Number(a.run_attempt || 1)
    || Number(b.id) - Number(a.id);
}

// The latest delivered payload is reusable across SHAs. Older payload receipts
// cannot mask a rollback after a different payload was delivered. The retry
// window bounds failed producers; an active writer never expires into a second writer.
function canaryRefreshDecision({ runs, sha, candidates, defaultBranch = 'main', driftKey = '', deliveryDigest = '', refreshPlan = null, runningDelivery = false, now = Date.now() }) {
  const key = candidateSet(candidates).join(',');
  const valid = runs.flatMap((run) => {
    const title = String(run.display_title || '').trim().replace(/\s+/g, ' ');
    const match = title.match(/^Maint 68 canary (full|auto|source-delta)\s+source=([a-f0-9]{40}) candidates=(\S+) dry=false(?: drift=([a-f0-9]{64}))?(?: guard=delivery-v1)?$/);
    const exactCandidates = match && (match[3] === '*' || candidateSet(match[3].split(',')).join(',') === key);
    const overlappingCandidates = match && (match[3] === '*'
      || candidateSet(match[3].split(',')).some(repo => candidateSet(candidates).includes(repo)));
    return match && run.head_branch === defaultBranch && /^[a-f0-9]{40}$/.test(run.head_sha || '')
      && (exactCandidates || (refreshPlan?.plan_scope === 'source-delta' && overlappingCandidates))
      && (refreshPlan?.plan_scope === 'source-delta' || match[1] !== 'source-delta')
      ? [{ ...run, source_commit: match[2], refresh_candidates_match: exactCandidates }] : [];
  });
  const matching = valid.filter(run => run.refresh_candidates_match && (refreshPlan?.plan_scope === 'source-delta'
    ? sameRefreshPlan(run.refresh_plan, refreshPlan)
    : deliveryDigest ? run.delivery_digest === deliveryDigest : run.source_commit === sha));
  // A later full/different scoped delivery or authorized run whose reconciliation
  // was suppressed can overwrite stable branches. Keep it as a barrier even when
  // its digest differs or was not rendered for this request.
  const latestSuccess = valid.filter(run => run.refresh_potential_overwrite
    || (run.refresh_reconciliation_suppressed && !run.refresh_not_started && !run.refresh_unknown)
    || (!run.refresh_not_started && !run.refresh_unknown
      && run.status === 'completed' && run.conclusion === 'success'
      && (refreshPlan?.plan_scope === 'source-delta' || !deliveryDigest || run.delivery_digest)))
    .sort(newestRefreshExecution)[0];
  const priorDelivered = refreshPlan?.plan_scope !== 'source-delta' && deliveryDigest
    ? valid.filter((run) => run.refresh_candidates_match && !run.refresh_potential_overwrite
      && !run.refresh_not_started && !run.refresh_reconciliation_suppressed && !run.refresh_unknown
      && run.status === 'completed' && run.conclusion === 'success'
      && Boolean(run.delivery_digest))
      .sort(newestRefreshExecution)[0]
    : null;
  const identityMatches = (run) => !driftKey || String(run.display_title).includes(` drift=${driftKey}`);
  const latestSuccessCleared = Boolean(latestSuccess)
    && !latestSuccess.refresh_potential_overwrite
    && !latestSuccess.refresh_reconciliation_suppressed;
  const successful = matching.find((run) => !run.refresh_not_started && !run.refresh_reconciliation_suppressed
    && (refreshPlan?.plan_scope === 'source-delta'
      ? latestSuccess === run && run.delivery_digest === deliveryDigest
      : latestSuccessCleared && (deliveryDigest
        ? latestSuccess.delivery_digest === deliveryDigest
        : latestSuccess.source_commit === sha))
    && identityMatches(run) && run.status === 'completed' && run.conclusion === 'success');
  const active = matching.find((run) => !run.refresh_ignore_current_writer && ACTIVE_SYNC_STATES.includes(run.status));
  // A Maint 68 run deciding whether to build its own delivery holds the shared
  // concurrency group, so another Maint 68 run that is not yet in_progress is
  // waiting behind it and cannot be writing. Callers that only decide whether
  // to start a run keep counting every active state so they do not queue
  // duplicates.
  const writerStates = runningDelivery ? ['in_progress'] : ACTIVE_SYNC_STATES;
  const writer = runs.find((run) => !run.refresh_ignore_current_writer && writerStates.includes(run.status)
    && /^Maint 68 (canary|promote) /.test(run.display_title || ''));
  // A later same-payload success means the producer ran past an older failure
  // or cancellation. That stale non-success must not hold a new recovery key
  // for the rest of the debounce window. A non-success newer than every
  // matching success still holds, including an unkeyed failure for a new head,
  // except a completed delivery-v1 run that never authorized payload mutation
  // unless job evidence classifies it for the infrastructure debounce policy.
  const observedAt = (run) => Date.parse(run.updated_at || run.created_at);
  const newestSuccessAt = matching.reduce((latest, run) => {
    if (run.refresh_not_started || run.refresh_reconciliation_suppressed || run.refresh_unknown
      || run.status !== 'completed' || run.conclusion !== 'success') return latest;
    const at = observedAt(run);
    return Number.isFinite(at) && at > latest ? at : latest;
  }, 0);
  const recentCandidates = matching.filter((run) => {
    const at = observedAt(run);
    if (!(run.status === 'completed' && run.conclusion !== 'success'
      && canaryRefreshFailureClass(run) !== 'not_started'
      && Number.isFinite(at) && at > newestSuccessAt
      && now - at < CANARY_REFRESH_DEBOUNCE_MS)) return false;
    if (!run.refresh_not_started) return true;
    // Never-authorized runs only occupy the window when job evidence classifies
    // them for the one-miss infrastructure / consumer debounce policy.
    const classification = canaryRefreshFailureClass(run);
    return classification === 'infrastructure' || classification === 'consumer';
  });
  // `matching` is one (plan, source, candidates) key. A single infrastructure
  // failure in that key does not debounce the next attempt. A second consecutive
  // infrastructure failure falls back to this same six-hour hold so an outage
  // cannot dispatch on every observation. Consumer-job failures always hold.
  const infrastructureFailures = recentCandidates.filter(run => canaryRefreshFailureClass(run) === 'infrastructure');
  const exemptInfrastructure = infrastructureFailures.length === 1;
  const recent = recentCandidates.find(run => !exemptInfrastructure
    || canaryRefreshFailureClass(run) !== 'infrastructure');
  const unknown = refreshPlan?.plan_scope === 'source-delta' && runs.find(run => run.refresh_unknown
    && !coveredByCurrentBaseline(run, refreshPlan, deliveryDigest));
  const ownerConflict = currentBaselineOwnerConflict(runs, refreshPlan, deliveryDigest);
  const prior = active || writer || ownerConflict || unknown || successful || recent;
  return { sha, delivery_digest: deliveryDigest, unchanged_since: successful?.source_commit,
    prior_delivered_source: priorDelivered?.source_commit, drift_key: driftKey, runs, candidates: candidateSet(candidates), eligible: !prior,
    producer_succeeded: Boolean(successful) && !unknown && !ownerConflict,
    ...(refreshPlan ? { refresh_plan: refreshPlan } : {}),
    state: active ? active.status : writer ? 'writer-active'
      : ownerConflict?.reason === 'current_ownership_unreadable' ? 'unknown' : ownerConflict ? 'current-delivery-owned'
      : unknown ? 'unknown' : successful ? 'success'
      : recent ? recent.conclusion || 'completed' : 'unseen',
    run_id: prior?.id,
    ...(ownerConflict ? { current_owner: ownerConflict,
      next_action: ownerConflict.reason === 'current_ownership_unreadable'
        ? 'reread-current-delivery-ownership' : 'follow-current-delivery-without-replacing-its-source' } : {}),
    debounce_ms: CANARY_REFRESH_DEBOUNCE_MS };
}

async function listCanaryRefreshAttemptJobs(client, params) {
  const actions = client.rest?.actions;
  if (typeof actions?.listJobsForWorkflowRunAttempt !== 'function') return null;
  const jobs = [];
  for (let page = 1; page <= 10; page++) {
    const response = await actions.listJobsForWorkflowRunAttempt({ ...params, per_page: 100, page });
    const data = response?.data && typeof response.data === 'object' ? response.data : response;
    const chunk = data?.jobs;
    if (!Array.isArray(chunk)) return null;
    jobs.push(...chunk);
    if (chunk.length < 100) return jobs;
    if (Number.isSafeInteger(data.total_count) && jobs.length >= data.total_count) return jobs;
  }
  // A truncated job list could hide a Sync job and look like infrastructure.
  return null;
}

async function attachCanaryRefreshFailureEvidence({ runs, withRetry, location, now }) {
  for (const run of runs) {
    if (run.status !== 'completed' || !['failure', 'cancelled'].includes(run.conclusion)) continue;
    if (Array.isArray(run.refresh_jobs) || Array.isArray(run.jobs)) continue;
    const at = Date.parse(run.updated_at || run.created_at);
    if (!Number.isFinite(at) || now - at >= CANARY_REFRESH_DEBOUNCE_MS) continue;
    const title = String(run.display_title || '').trim().replace(/\s+/g, ' ');
    if (!/^Maint 68 canary (?:full|auto|source-delta)\s+source=[a-f0-9]{40} candidates=\S+ dry=false(?: drift=[a-f0-9]{64})?(?: guard=delivery-v1)?$/.test(title)) continue;
    const runId = Number(run.id);
    const attempt = Number(run.run_attempt || 1);
    if (!Number.isSafeInteger(runId) || runId <= 0 || !Number.isSafeInteger(attempt) || attempt < 1) continue;
    try {
      const jobs = await withRetry(client => listCanaryRefreshAttemptJobs(client, {
        ...location, run_id: runId, attempt_number: attempt,
      }));
      if (Array.isArray(jobs)) run.refresh_jobs = jobs;
    } catch {
      // Unreadable job evidence keeps the six-hour debounce. Do not echo native error text.
    }
  }
}

function maint68ReconciliationDispatched(jobs) {
  if (!Array.isArray(jobs)) return false;
  const continueJobs = jobs.filter((job) => job?.name === 'Start generated delivery reconciliation');
  return continueJobs.some((job) => (
    job.conclusion === 'success'
    && Array.isArray(job.steps)
    && job.steps.some((step) =>
      step?.name === 'Dispatch Maint 71 for the generated lane' && step.conclusion === 'success')
  ));
}

function maint68ReconciliationSuppressed(jobs) {
  if (!Array.isArray(jobs)) return false;
  const continueJobs = jobs.filter((job) => job?.name === 'Start generated delivery reconciliation');
  if (!continueJobs.length) return false;
  return !maint68ReconciliationDispatched(jobs);
}

function maint68HasSyncJob(jobs) {
  if (!Array.isArray(jobs)) return false;
  return jobs.some((job) => typeof job?.name === 'string' && /^Sync \S+$/.test(job.name));
}

function maint68SyncedNonCanaryRepository(jobs, candidates) {
  if (!Array.isArray(jobs)) return false;
  const canarySet = new Set(candidates);
  return jobs.some((job) => {
    if (typeof job?.name !== 'string' || job.conclusion !== 'success') return false;
    const match = job.name.match(/^Sync (\S+)$/);
    return Boolean(match) && !canarySet.has(match[1])
      && match[1].toLowerCase() !== 'stranske/collab-admin';
  });
}

function maint68SyncedAllRepositories(jobs, expectedRepositories) {
  if (!Array.isArray(jobs) || !Array.isArray(expectedRepositories) || !expectedRepositories.length) {
    return false;
  }
  const synced = new Set();
  for (const job of jobs) {
    if (typeof job?.name !== 'string' || job.conclusion !== 'success') continue;
    const match = job.name.match(/^Sync (\S+)$/);
    if (match) synced.add(match[1]);
  }
  return expectedRepositories.every((repo) => synced.has(repo));
}

function maint68SyncedCanaryOnly(jobs, candidates) {
  if (!Array.isArray(jobs)) return false;
  if (maint68SyncedNonCanaryRepository(jobs, candidates)) return false;
  return maint68ReconciliationDispatched(jobs) || maint68HasSyncJob(jobs);
}

function maint68FullPromotionMatchesSource(run, sourceCommit, defaultBranch, expectedPlanId = '') {
  if (!run || run.status !== 'completed' || run.conclusion !== 'success') return false;
  if (run.head_branch !== defaultBranch || !/^[a-f0-9]{40}$/.test(run.head_sha || '')) return false;
  if (run.event && run.event !== 'workflow_dispatch') return false;
  const title = String(run.display_title || '').trim().replace(/\s+/g, ' ');
  const match = title.match(/^Maint 68 promote (?:full|auto) (sha256:[a-f0-9]{64}) ([a-f0-9]{40})$/);
  if (!match || match[2] !== sourceCommit) return false;
  if (expectedPlanId && /^sha256:[a-f0-9]{64}$/.test(expectedPlanId) && match[1] !== expectedPlanId) {
    return false;
  }
  return true;
}

function refreshDigestRepositories({ refreshPlan, candidates, registeredRepositories }) {
  if (refreshPlan?.plan_scope === 'source-delta') return candidates;
  return registeredRepositories?.length ? registeredRepositories : candidates;
}

async function annotateNonCanaryRefreshScope(state, payload, registeredRepositories, candidates, baselineSha) {
  if (state.refresh_plan?.plan_scope === 'source-delta' || !registeredRepositories?.length
    || !payload || !state.delivery_digest) return state;
  const canaryCount = Array.isArray(candidates) ? candidates.length : 0;
  if (!/^[a-f0-9]{40}$/.test(baselineSha || '')) {
    state.delivery_repository_count = state.eligible ? canaryCount : 0;
    return state;
  }
  const canarySet = new Set(candidates);
  const baseline = await readRefreshPayload(baselineSha, registeredRepositories);
  if (!baseline) {
    state.delivery_repository_count = state.eligible ? canaryCount : 0;
    return state;
  }
  const changed = registeredRepositories.filter((repository) =>
    JSON.stringify(baseline.files[repository]) !== JSON.stringify(payload.files[repository]));
  state.changed_repository_count = changed.length;
  const deliveryOnly = changed.filter((repository) => !canarySet.has(repository));
  const canaryChanged = changed.filter((repository) => canarySet.has(repository));
  const hasOpenCanaryPr = Array.isArray(state.open_canary_candidate_repositories)
    && state.open_canary_candidate_repositories.length > 0;
  let suppressedBarrierBlocksPromote = false;
  if (
    deliveryOnly.length
    && !canaryChanged.length
    && state.eligible
    && !state.drift_key
    && !hasOpenCanaryPr
  ) {
    const deliveredBaseline = (state.runs || [])
      .filter((run) => !run.refresh_potential_overwrite && !run.refresh_not_started
        && !run.refresh_reconciliation_suppressed && !run.refresh_unknown
        && run.status === 'completed' && run.conclusion === 'success'
        && Boolean(run.delivery_digest) && run.source_commit === baselineSha)
      .sort(newestRefreshExecution)[0];
    const newerSuppressed = deliveredBaseline
      ? (state.runs || []).filter((run) => (run.refresh_potential_overwrite
        || (run.refresh_reconciliation_suppressed && !run.refresh_not_started && !run.refresh_unknown))
        && newestRefreshExecution(run, deliveredBaseline) < 0)
      : [];
    const deliveryOnlySet = new Set(deliveryOnly);
    const seenSources = new Set();
    for (const run of newerSuppressed) {
      const suppressedSha = String(run.source_commit || '').trim();
      if (!/^[a-f0-9]{40}$/.test(suppressedSha)) {
        suppressedBarrierBlocksPromote = true;
        break;
      }
      if (suppressedSha === state.sha || seenSources.has(suppressedSha)) continue;
      seenSources.add(suppressedSha);
      const suppressedPayload = await readRefreshPayload(suppressedSha, registeredRepositories);
      if (!suppressedPayload) {
        suppressedBarrierBlocksPromote = true;
        break;
      }
      const hasUncoveredOverwrite = registeredRepositories.some((repository) =>
        (canarySet.has(repository) || !deliveryOnlySet.has(repository))
        && JSON.stringify(suppressedPayload.files[repository]) !== JSON.stringify(payload.files[repository]));
      if (hasUncoveredOverwrite) {
        suppressedBarrierBlocksPromote = true;
        break;
      }
    }
  }
  if (
    deliveryOnly.length
    && !canaryChanged.length
    && state.eligible
    && !state.drift_key
    && !hasOpenCanaryPr
    && !suppressedBarrierBlocksPromote
  ) {
    state.delivery_repositories = deliveryOnly;
    state.delivery_repository_count = deliveryOnly.length;
    state.non_canary_promote = true;
    state.canary_digest_unchanged = true;
  } else {
    state.delivery_repository_count = state.eligible ? canaryCount : 0;
  }
  return state;
}

async function loadApplicableRulesetContexts({ withRetry, owner, repo, branch }) {
  const { requiredContextsFromRulesets } = require('./sync_pr_merge_contract');
  const rulesetList = [];
  const seenIds = new Set();
  for (let page = 1; ; page += 1) {
    const response = await withRetry((client) =>
      client.rest.repos.getRepoRulesets({
        owner, repo, includes_parents: true, per_page: 100, page,
      }),
    );
    const pageItems = response?.data;
    if (!Array.isArray(pageItems) || pageItems.length === 0) break;
    let added = 0;
    for (const ruleset of pageItems) {
      const id = ruleset?.id;
      if (id !== undefined && id !== null) {
        if (seenIds.has(id)) continue;
        seenIds.add(id);
      }
      rulesetList.push(ruleset);
      added += 1;
    }
    const linkHeader = String(response?.headers?.link || response?.headers?.Link || '');
    const hasNextLink = /<[^>]+>;\s*rel="next"/i.test(linkHeader);
    if ((!hasNextLink && pageItems.length < 100) || added === 0) break;
    if (page === 100) throw new Error(`non_canary_refresh_rulesets_truncated:${owner}/${repo}`);
  }
  const rulesets = [];
  for (const ruleset of rulesetList) {
    if (Array.isArray(ruleset?.rules) && ruleset?.conditions) {
      rulesets.push(ruleset);
      continue;
    }
    const { data: rulesetDetail } = await withRetry((client) =>
      client.rest.repos.getRepoRuleset({ owner, repo, ruleset_id: ruleset.id }),
    );
    rulesets.push(rulesetDetail);
  }
  return requiredContextsFromRulesets(rulesets, branch);
}

async function resolveRequiredContextsForBranch({
  withRetry, owner, repo, branch, unionRulesets = false,
}) {
  const requiredContexts = new Set();
  let hasBranchProtectionContexts = false;
  try {
    const { data: protection } = await withRetry((client) =>
      client.rest.repos.getBranchProtection({ owner, repo, branch }),
    );
    const requiredStatusChecks = protection?.required_status_checks || {};
    for (const contextName of requiredStatusChecks.contexts || []) {
      const normalized = String(contextName || '').trim();
      if (normalized) requiredContexts.add(normalized);
    }
    for (const check of requiredStatusChecks.checks || []) {
      const normalized = String(check?.context || '').trim();
      if (normalized) requiredContexts.add(normalized);
    }
    hasBranchProtectionContexts = requiredContexts.size > 0;
    if (!unionRulesets && hasBranchProtectionContexts) {
      return { contexts: requiredContexts, source: 'branch-protection' };
    }
    if (!hasBranchProtectionContexts) {
      console.log(
        `Legacy branch protection for ${owner}/${repo}@${branch} has no ` +
          'required checks; checking active repository and organization rulesets',
      );
    }
  } catch (error) {
    const status = error?.status || error?.response?.status;
    if (unionRulesets && status === 403) {
      throw new Error(`non_canary_refresh_branch_protection_unreadable:${owner}/${repo}`);
    }
    if (status === 404 || (!unionRulesets && status === 403)) {
      console.log(
        `Branch protection unavailable for ${owner}/${repo}@${branch} ` +
          `(${status}); checking active repository and organization rulesets`,
      );
    } else {
      throw error;
    }
  }
  const rulesetContexts = await loadApplicableRulesetContexts({ withRetry, owner, repo, branch });
  for (const contextName of rulesetContexts) requiredContexts.add(contextName);
  const hasRulesetContexts = rulesetContexts.size > 0;
  if (hasRulesetContexts) {
    console.log(`Ruleset required checks: ${[...rulesetContexts].join(', ')}`);
  } else if (!hasBranchProtectionContexts) {
    console.log(`No active ruleset requires status checks for ${owner}/${repo}@${branch}`);
  }
  let source = 'rulesets';
  if (hasBranchProtectionContexts && hasRulesetContexts) source = 'branch-protection+rulesets';
  else if (hasBranchProtectionContexts) source = 'branch-protection';
  return { contexts: requiredContexts, source };
}

async function defaultBranchStandInChecks({ withRetry, owner, repo }) {
  const { classifySyncPrChecks, selectSyncPrGatingChecks } = require('./sync_pr_merge_contract');
  const { data: repositoryState } = await withRetry((client) => client.rest.repos.get({ owner, repo }));
  const branch = repositoryState.default_branch;
  const { data: ref } = await withRetry((client) => client.rest.git.getRef({
    owner, repo, ref: `heads/${branch}`,
  }));
  const headSha = String(ref?.object?.sha || '').trim().toLowerCase();
  if (!/^[a-f0-9]{40}$/.test(headSha)) throw new Error(`non_canary_refresh_head_unknown:${owner}/${repo}`);
  const requiredCheckPolicy = await resolveRequiredContextsForBranch({
    withRetry, owner, repo, branch, unionRulesets: true,
  });
  const { contexts: requiredContexts } = requiredCheckPolicy;
  if (!requiredContexts.size) throw new Error(`non_canary_refresh_required_checks_unconfigured:${owner}/${repo}`);
  const { data: combinedStatus } = await withRetry((client) =>
    client.rest.repos.getCombinedStatusForRef({ owner, repo, ref: headSha }),
  );
  const paginatedCheckRuns = await withRetry((client) => client.paginate(client.rest.checks.listForRef, {
    owner, repo, ref: headSha, per_page: 100,
  }));
  const statusAsChecks = (combinedStatus.statuses || []).map(legacyStatusAsCheck);
  // Evaluate check runs and legacy commit statuses independently so a green
  // check run never masks a pending or failing legacy status with the same
  // context name (GitHub requires both result types to pass when both exist).
  const checkClassification = classifySyncPrChecks({
    checkRuns: paginatedCheckRuns,
    requiredContexts,
    declaredContexts: new Set(),
  });
  const statusClassification = classifySyncPrChecks({
    checkRuns: statusAsChecks,
    requiredContexts,
    declaredContexts: new Set(),
  });
  if (checkClassification.status !== 'ready' || statusClassification.status !== 'ready') {
    throw new Error(`non_canary_refresh_checks_not_green:${owner}/${repo}`);
  }
  const gatingCheckRuns = selectSyncPrGatingChecks({
    checkRuns: paginatedCheckRuns,
    requiredContexts,
  });
  const gatingStatuses = selectSyncPrGatingChecks({
    checkRuns: statusAsChecks,
    requiredContexts,
  });
  const gating = [...gatingCheckRuns, ...gatingStatuses];
  const coveredContexts = new Set(
    gating.map((row) => String(row?.name || '').trim()).filter(Boolean),
  );
  if (coveredContexts.size !== requiredContexts.size) {
    throw new Error(`non_canary_refresh_checks_not_green:${owner}/${repo}`);
  }
  if (gating.some((row) => row.status !== 'completed' || row.conclusion !== 'success')) {
    throw new Error(`non_canary_refresh_checks_incomplete:${owner}/${repo}`);
  }
  return { headSha, branch, requiredContexts, checkGateMode: requiredCheckPolicy.source };
}

async function buildCanaryStandInEvidenceForPromotion({
  withRetry, expectedCanaries, planId, planScope = 'full', scopeBaseSha = '', sourceCommit,
}) {
  const rows = [];
  for (const repository of expectedCanaries) {
    const [owner, repo] = repository.split('/');
    const standIn = await defaultBranchStandInChecks({ withRetry, owner, repo });
    rows.push({
      repo: repository,
      plan_id: planId,
      plan_scope: planScope,
      scope_base_sha: scopeBaseSha,
      source_commit: sourceCommit,
      head_sha: standIn.headSha,
      evidence_source: 'no-change-canary',
      required_check_state: 'success',
      active_review_thread_count: 0,
    });
  }
  const built = buildCanaryPromotionEvidence(rows, expectedCanaries);
  if (!built.ok) throw new Error(`non_canary_refresh_canary_evidence:${built.errors.join(',')}`);
  return built.evidence;
}

async function readCanaryRefreshState({ withRetry, context, expectedCanaries, registeredRepositories = [],
  driftKey = '', sourceSha, ignoreRunId, ignoreRunAttempt, writerOnly = false, planId = '', planScope = 'full',
  scopeBaseSha = '', plan, now = Date.now() }) {
  const location = { owner: context.repo.owner, repo: context.repo.repo };
  const branch = context.payload.repository?.default_branch || 'main';
  const { data: source } = await withRetry((client) => client.rest.repos.getCommit({ ...location, ref: sourceSha || branch }));
  if (!/^[a-f0-9]{40}$/.test(source.sha || '')) throw new Error('canary_refresh_main_sha_unknown');
  if (sourceSha && /^[a-f0-9]{40}$/.test(sourceSha) && source.sha !== sourceSha) throw new Error('canary_refresh_source_changed');
  const refreshPlan = refreshPlanContext({ planId, planScope, scopeBaseSha, sourceSha: source.sha, plan });
  // Inside a running Maint 68 the shared concurrency group is held by this run.
  const runningDelivery = Boolean(ignoreRunId);
  if (refreshPlan.plan_scope === 'source-delta' && ignoreRunId
    && (!Number.isSafeInteger(ignoreRunAttempt) || ignoreRunAttempt < 1)) {
    throw new Error('canary_refresh_current_attempt_unknown');
  }
  const { data: file } = await withRetry((client) => client.rest.repos.getContent({
    ...location, path: 'config/consumer_sync_canaries.json', ref: source.sha,
  }));
  const config = JSON.parse(Buffer.from(file.content, 'base64').toString('utf8'));
  const candidates = candidateSet((config.canaries || []).map((row) => row.repo));
  if (!candidates.length || candidates.join(',') !== candidateSet(expectedCanaries).join(',')) {
    throw new Error('canary_refresh_configuration_changed');
  }
  const runs = [];
  // Read active writers independently of SHA; a promotion for an older plan
  // still owns the same stable branches. Paginate rather than losing a success
  // behind the very loop this guard is intended to stop.
  for (const status of ACTIVE_SYNC_STATES) {
    const { data } = await withRetry((client) => client.rest.actions.listWorkflowRuns({
      ...location, workflow_id: 'maint-68-sync-consumer-repos.yml', status, per_page: 100,
    }));
    if (!Array.isArray(data.workflow_runs) || data.workflow_runs.length === 100) {
      throw new Error('canary_refresh_active_history_unreadable');
    }
    runs.push(...data.workflow_runs);
  }
  if (writerOnly) return canaryRefreshDecision({ runs, sha: source.sha, candidates, defaultBranch: branch, now });
  const digestRepositories = refreshDigestRepositories({ refreshPlan, candidates, registeredRepositories });
  let payload = refreshPlan.plan_scope === 'source-delta' && !refreshPlan.plan ? null
    : await readRefreshPayload(source.sha, digestRepositories, refreshPlan);
  const observed = runs.filter(run => Number(run.id) !== Number(ignoreRunId)
    || (refreshPlan.plan_scope === 'source-delta' && Number(run.run_attempt || 1) !== ignoreRunAttempt));
  // The API lists by creation, not latest attempt. Collect metadata before
  // selecting receipts, including older IDs rerun after a newer delivery.
  const history = [];
  for (let page = 1; ; page++) {
    const { data } = await withRetry(client => client.rest.actions.listWorkflowRuns({
      ...location, workflow_id: 'maint-68-sync-consumer-repos.yml', branch, per_page: 100, page,
    }));
    if (!Array.isArray(data.workflow_runs)) throw new Error('canary_refresh_history_unreadable');
    history.push(...data.workflow_runs);
    if (data.workflow_runs.length < 100) break;
    if (page === 100) throw new Error('canary_refresh_history_truncated');
  }
  const sortedHistory = history.sort(newestRefreshExecution);
  const canarySet = new Set(candidates);
  const nonCanaryTargets = registeredRepositories.filter(
    (repo) => !canarySet.has(repo) && repo.toLowerCase() !== 'stranske/collab-admin',
  );
  const hasNonCanaryTargets = nonCanaryTargets.length > 0;
  const requireFleetPromotion = hasNonCanaryTargets && !driftKey;
  const promoteJobsCache = new Map();
  async function hasSucceededFleetPromotion(canaryRun, sourceCommit) {
    const expectedPlanId = sourceCommit === source.sha ? planId : '';
    const matchingPromotes = sortedHistory.filter((candidate) =>
      Number(candidate.id) !== Number(ignoreRunId)
      && newestRefreshExecution(candidate, canaryRun) < 0
      && maint68FullPromotionMatchesSource(candidate, sourceCommit, branch, expectedPlanId));
    for (const promoteRun of matchingPromotes) {
      if (!promoteJobsCache.has(promoteRun.id)) {
        promoteJobsCache.set(promoteRun.id, await withRetry((client) =>
          client.paginate(client.rest.actions.listJobsForWorkflowRun, {
            ...location, run_id: promoteRun.id, per_page: 100,
          })));
      }
      const promoteJobs = promoteJobsCache.get(promoteRun.id);
      if (!maint68ReconciliationDispatched(promoteJobs)) continue;
      if (!maint68SyncedAllRepositories(promoteJobs, nonCanaryTargets)) continue;
      return true;
    }
    return false;
  }
  for (const original of sortedHistory) {
    if (Number(original.id) === Number(ignoreRunId)) {
      if (refreshPlan.plan_scope === 'source-delta' && (Number(original.run_attempt || 1) > 1
        || Number(original.run_attempt || 1) !== ignoreRunAttempt)) {
        observed.push({ ...original, refresh_unknown: true,
          refresh_receipt: refreshReceiptDiagnostic(original, { state: 'unknown' }, 'native_scope_prior_attempt_unknown'),
          refresh_ignore_current_writer: Number(original.run_attempt || 1) === ignoreRunAttempt });
      }
      continue;
    }
    const run = { ...original };
    observed.push(run);
    if (refreshPlan.plan_scope === 'source-delta') {
      const title = String(run.display_title || '').trim().replace(/\s+/g, ' ');
      if (!/^Maint 68 canary (?:full|auto|source-delta)\s+source=[a-f0-9]{40} candidates=\S+ dry=false(?: drift=[a-f0-9]{64})?(?: guard=delivery-v1)?$/.test(title)) continue;
      const receipt = await require('./maint68_scoped_receipt').readScopedCanaryReceipt({
        withRetry, context, run, defaultBranch: branch, candidates });
      run.refresh_receipt = refreshReceiptDiagnostic(run, receipt);
      if (receipt.state === 'unknown') {
        // This proof is produced only by the native reader after joining the
        // original prepare steps to the reviewed workflow source projection.
        if (receipt.proof?.source_identity_bound === true
          && receipt.source_commit !== source.sha) {
          // It cannot be this request's unresolved effect, but it might have
          // partially overwritten an older matching delivery before failing.
          run.refresh_potential_overwrite = true;
          continue;
        }
        run.refresh_unknown = true;
        continue;
      }
      if (receipt.state === 'not_started' && Number(run.run_attempt || 1) > 1) {
        run.refresh_receipt = refreshReceiptDiagnostic(run, { ...receipt, state: 'unknown' }, 'native_scope_prior_attempt_unknown');
        if (receipt.proof?.source_identity_bound === true && receipt.source_commit !== source.sha) {
          run.refresh_potential_overwrite = true;
          continue;
        }
        run.refresh_unknown = true;
        continue;
      }
      if (receipt.state === 'not_started') run.refresh_not_started = true;
      if (receipt.plan_id) {
        run.refresh_candidates = receipt.candidates;
        run.refresh_plan = refreshPlanContext({ planId: receipt.plan_id, planScope: receipt.plan_scope,
          scopeBaseSha: receipt.scope_base_sha, sourceSha: receipt.source_commit, plan: receipt.plan });
        run.source_commit = receipt.source_commit;
        run.refresh_not_started = receipt.state === 'not_started';
        if (sameRefreshPlan(run.refresh_plan, refreshPlan)) {
          if (!refreshPlan.plan && receipt.plan) refreshPlan.plan = receipt.plan;
        }
      } else if (receipt.state !== 'not_started') {
        run.refresh_unknown = true;
        run.refresh_receipt = refreshReceiptDiagnostic(run, { ...receipt, state: 'unknown' }, 'native_scope_receipt_identity_absent');
      }
      continue;
    }
    const match = String(run.display_title || '').trim().replace(/\s+/g, ' ').match(
      /^Maint 68 canary (?:full|auto)\s+source=([a-f0-9]{40}) candidates=(\S+) dry=false(?: drift=([a-f0-9]{64}))?(?: guard=delivery-v1)?$/);
    if (!match || run.head_branch !== branch || !/^[a-f0-9]{40}$/.test(run.head_sha || '')
      || (match[2] !== '*' && candidateSet(match[2].split(',')).join(',') !== candidates.join(','))) continue;
    if (match[2] === '*') {
      const { data: priorConfig } = await withRetry(client => client.rest.repos.getContent({
        ...location, path: 'config/consumer_sync_canaries.json', ref: match[1],
      }));
      const prior = JSON.parse(Buffer.from(priorConfig.content, 'base64').toString('utf8'));
      if (candidateSet((prior.canaries || []).map(row => row.repo)).join(',') !== candidates.join(',')) continue;
    }
    // A guarded producer can succeed after queueing, without delivery. Its
    // explicit authorization step is the receipt, not the run conclusion.
    // A skipped authorization must not consume the recovery key: the next
    // Maint 68 guard would otherwise see a success and refuse the mutation
    // the canaries are still waiting on. A rate-limit failure or a cancel
    // before that step did not write, so it must not occupy the retry window.
    // Older non-successes are already outside the window and do not need
    // another job read.
    const guarded = String(run.display_title).endsWith(' guard=delivery-v1');
    const recentNonSuccess = run.status === 'completed' && run.conclusion !== 'success'
      && Number.isFinite(Date.parse(run.updated_at || run.created_at))
      && now - Date.parse(run.updated_at || run.created_at) < CANARY_REFRESH_DEBOUNCE_MS;
    if (run.status === 'completed' && guarded && (run.conclusion === 'success' || recentNonSuccess)) {
      const jobs = await withRetry(client => client.paginate(client.rest.actions.listJobsForWorkflowRun,
        { ...location, run_id: run.id, per_page: 100 }));
      const authorized = jobs.some(job => job.steps?.some(step => step.name === 'Authorize canary payload mutation'
        && step.conclusion === 'success'));
      if (!authorized) {
        run.refresh_not_started = true;
        if (run.conclusion === 'success') continue;
      }
      if (run.conclusion === 'success' && (maint68ReconciliationSuppressed(jobs)
        || (requireFleetPromotion && maint68SyncedCanaryOnly(jobs, candidates)
          && !(await hasSucceededFleetPromotion(run, match[1]))))) {
        // A legacy hold, skipped reconciliation job, or canary-only run that
        // dispatched Maint 71 in candidate mode without a subsequent succeeded
        // fleet promotion can leave a run green without updating non-canary
        // targets. Exclude it from fleet-delivery credit, but keep its source
        // identity so partial writes remain an overwrite barrier against older
        // deliveries.
        run.refresh_reconciliation_suppressed = true;
        run.source_commit = match[1];
        continue;
      }
    }
    run.source_commit = match[1];
    if (payload) {
      const priorPayload = await readRefreshPayload(match[1], digestRepositories);
      if (!priorPayload) payload = null;
      else run.delivery_digest = priorPayload.digest;
    }
    if (run.status === 'completed' && run.conclusion === 'success') {
      // A later same-payload delivery for another head does not erase this
      // head's recovery receipt. Stop at a changed payload or the exact key.
      const samePayload = payload ? run.delivery_digest === payload.digest : match[1] === source.sha;
      if (!driftKey || String(run.display_title).includes(` drift=${driftKey}`) || !samePayload) {
        break;
      }
    }
  }

  if (refreshPlan.plan_scope === 'source-delta') {
    payload = refreshPlan.plan ? await readRefreshPayload(source.sha, digestRepositories, refreshPlan) : null;
    for (const run of observed) {
      if (sameRefreshPlan(run.refresh_plan, refreshPlan)) run.delivery_digest = payload?.digest;
    }
  }
  await attachCanaryRefreshFailureEvidence({ runs: observed, withRetry, location, now });
  const historyReconciliation = refreshPlan.plan_scope === 'source-delta' && payload
    ? await reconcileLegacyCanaryHistory({ withRetry, context, runs: observed, candidates,
      refreshPlan, payload, verifyPlan: verifiedCanaryRefreshPlan, ignoreRunId, ignoreRunAttempt }) : null;
  const state = canaryRefreshDecision({ runs: observed, sha: source.sha, candidates,
    defaultBranch: branch, driftKey, deliveryDigest: payload?.digest, refreshPlan, runningDelivery, now });
  if (refreshPlan.plan_scope === 'source-delta' && !payload) {
    Object.assign(state, { eligible: false, state: 'unknown', producer_succeeded: false,
      queue_reason: 'compiled scoped payload unavailable' });
  }
  state.default_branch = branch;
  state.registered_repositories = digestRepositories;
  if (historyReconciliation) state.history_reconciliation = historyReconciliation;
  if (state.eligible && payload) await deferSealedCanaryRefresh({ state, payload, withRetry, runningDelivery, now });
  const baselineSha = state.unchanged_since || state.prior_delivered_source;
  await annotateNonCanaryRefreshScope(state, payload, registeredRepositories, candidates, baselineSha);
  return state;
}


// The seal timestamp is a durable queue clock: repeated observations or newer
// main SHAs never restart the wait. A refresh always covers the whole set.
async function deferSealedCanaryRefresh({ state, payload, withRetry, runningDelivery = false, now = Date.now() }) {
  const { parseDeliveryRecord } = require('../sync_pr_lease_contract');
  const waiting = [];
  const openCanaryCandidates = [];
  state.open_canary_candidate_repositories = openCanaryCandidates;
  for (const repository of state.candidates) {
    const [owner, repo] = repository.split('/');
    const { data: prs } = await withRetry(client => client.rest.pulls.list({
      owner, repo, state: 'open', head: `${owner}:sync/workflows-candidate`, per_page: 100,
    }));
    if (!Array.isArray(prs) || prs.length === 100) throw new Error('canary_refresh_pr_history_unknown');
    if (prs.some((row) => row.head?.ref === 'sync/workflows-candidate')) {
      openCanaryCandidates.push(repository);
    }
    for (const row of prs) {
      if (row.head?.ref !== 'sync/workflows-candidate') continue;
      const { data: pr } = await withRetry(client => client.rest.pulls.get({ owner, repo, pull_number: row.number }));
      const record = parseDeliveryRecord(pr.body);
      if (pr.state !== 'open' || !record?.delivery_state
        || record.repository !== repository || record.head_observed_sha !== pr.head?.sha) continue;
      const priorRepos = state.registered_repositories?.length ? state.registered_repositories : state.candidates;
      const prior = await readRefreshPayload(record.source_commit, priorRepos);
      if (!prior) return shaRefreshFallback(state, now, runningDelivery);
      if (state.refresh_plan?.plan_scope !== 'source-delta'
        && prior.digest === payload.digest && !state.drift_key) {
        waiting.push({ reason: 'unchanged', repository, source: record.source_commit,
          planId: record.plan_id, pr: pr.number });
        continue;
      }
      if (record.delivery_state !== 'sealed' || record.sealed_head_sha !== pr.head?.sha
        || pr.mergeable === false || pr.mergeable_state === 'behind') continue;
      const elapsed = now - Date.parse(record.sealed_at);
      if (!Number.isFinite(elapsed)) throw new Error('canary_refresh_seal_time_unknown');
      if (elapsed >= CANARY_SEALED_REFRESH_WAIT_MS) continue;
      const before = prior.files[repository] || {}, after = payload.files[repository] || {};
      const considered = state.refresh_plan?.plan_scope === 'source-delta'
        ? Object.keys(after) : [...Object.keys(before), ...Object.keys(after)];
      const changed = new Set(considered
        .filter(file => JSON.stringify(before[file]) !== JSON.stringify(after[file])));
      const files = [];
      for (let page = 1; ; page++) {
        const { data } = await withRetry(client => client.rest.pulls.listFiles({
          owner, repo, pull_number: pr.number, per_page: 100, page,
        }));
        if (!Array.isArray(data)) throw new Error('canary_refresh_diff_unknown');
        files.push(...data);
        if (data.length < 100) break;
        if (page === 10) throw new Error('canary_refresh_diff_truncated');
      }
      if (pr.changed_files !== undefined && files.length !== pr.changed_files) {
        throw new Error('canary_refresh_diff_incomplete');
      }
      if (files.some(file => changed.has(file.filename) || changed.has(file.previous_filename))) continue;
      const { data: history } = await withRetry(client => client.rest.actions.listWorkflowRuns({
        owner, repo, workflow_id: 'pr-00-gate.yml', head_sha: pr.head.sha,
        event: 'pull_request', per_page: 100,
      }));
      if (!Array.isArray(history.workflow_runs) || history.workflow_runs.length === 100) {
        throw new Error('canary_refresh_gate_history_unknown');
      }
      const latest = history.workflow_runs.filter(run => run.head_sha === pr.head.sha
        && run.event === 'pull_request').sort((a, b) => Number(b.id) - Number(a.id))[0];
      if (latest?.status === 'completed' && await gateRunEvaluatesSeal({
        owner, repo, run: latest, sealedAt: record.sealed_at, withRetry,
      }) === true && ['failure', 'cancelled', 'timed_out', 'action_required'].includes(latest.conclusion)) continue;
      waiting.push({ reason: 'sealed', repository, head: pr.head.sha, sealed_at: record.sealed_at });
    }
  }
  // An overlap/expired wait in one repo must not overwrite a still-owned head
  // in another. A single full-set producer waits for every protected canary.
  // Payload equality is a full-set receipt only when every canary is current;
  // one already-current head cannot suppress delivery to the remaining repos.
  const sealed = waiting.filter(row => row.reason === 'sealed');
  const unchanged = new Set(waiting.filter(row => row.reason === 'unchanged')
    .map(row => row.repository));
  if (sealed.length || (state.candidates.length > 0
    && state.candidates.every(repository => unchanged.has(repository)))) {
    // The same rendered source can back a smaller plan. Keep its open PR in
    // place and retry after it closes, without crediting it to the requested plan.
    if (!sealed.length && state.refresh_plan?.plan_id) {
      const owners = waiting.filter(row => row.planId !== state.refresh_plan.plan_id);
      if (owners.length) {
        Object.assign(state, { eligible: false, state: 'current-delivery-owned', producer_succeeded: false,
          queue_reason: `open canary PRs for another plan: ${owners.map(row => `${row.repository}#${row.pr}`).join(', ')}; recheck after closure` });
        return state;
      }
    }
    const clearsAt = Math.max(...sealed.map(row => Date.parse(row.sealed_at) + CANARY_SEALED_REFRESH_WAIT_MS));
    Object.assign(state, { eligible: false, state: sealed.length ? 'sealed-cycle' : 'success',
      producer_succeeded: !sealed.length, unchanged_since: waiting[0].source,
      queue_reason: sealed.length ? `delivery digest ${payload.digest}; sealed cycle ${sealed.map(row =>
        `${row.repository}@${row.head} since ${row.sealed_at}`).join(',')}; wait_ms=${CANARY_SEALED_REFRESH_WAIT_MS} wait_remaining_ms=${Math.max(0, clearsAt - now)}, clears at ${new Date(clearsAt).toISOString()}` : undefined });
  }
  return state;
}

async function dispatchCanaryRefresh({ withRetry, context, core, expectedCanaries, refreshState, now,
  cleanupBranches = parseBooleanInput(process.env.CLEANUP_BRANCHES_INPUT || context?.payload?.client_payload?.cleanup_branches, true) }) {
  const state = refreshState || await readCanaryRefreshState({ withRetry, context, expectedCanaries, now });
  const line = state.queue_reason ? `refresh: queued (${state.queue_reason})`
    : state.producer_succeeded && state.delivery_digest
      ? `refresh: skipped (delivery digest ${state.delivery_digest} unchanged since ${state.unchanged_since || state.sha})`
    : state.eligible
    ? `refresh: dispatching canary for ${state.sha}`
    : `refresh: skipped (canary for ${state.sha} already ${state.state})`;
  await reportCanaryRefreshDiagnostics({ core, state });
  core.notice(line);
  await core.summary.addRaw(`${line}; candidates=${state.candidates.join(',')}; debounce_ms=${CANARY_REFRESH_DEBOUNCE_MS}\n`).write();
  if (!state.eligible) return { ...state, dispatched: false };
  if (state.refresh_plan?.plan_scope === 'source-delta') {
    const request = state.refresh_plan;
    refreshPlanContext({ planId: request.plan_id, planScope: request.plan_scope,
      scopeBaseSha: request.scope_base_sha, sourceSha: request.source_commit, plan: request.plan });
    if (!request.plan || state.sha !== request.source_commit) throw new Error('canary_refresh_scoped_payload_unknown');
  }
  await withRetry((client) => client.rest.actions.createWorkflowDispatch({
    owner: context.repo.owner, repo: context.repo.repo,
    workflow_id: 'maint-68-sync-consumer-repos.yml',
    ref: context.payload.repository?.default_branch || 'main',
    inputs: { phase: 'canary', delivery_scope: 'full', scope_head_sha: state.sha,
      repos: state.candidates.join(','), dry_run: 'false', force: 'false',
      cleanup_branches: String(cleanupBranches),
      ...(state.refresh_plan?.plan_id ? { expected_plan_id: state.refresh_plan.plan_id } : {}),
      ...(state.refresh_plan?.plan_scope === 'source-delta' ? {
        delivery_scope: 'source-delta', scope_base_sha: state.refresh_plan.scope_base_sha,
        scope_head_sha: state.refresh_plan.source_commit, expected_plan_id: state.refresh_plan.plan_id,
      } : {}),
      ...(isFullCampaignPlan(state.refresh_plan) ? {
        scope_head_sha: state.refresh_plan.source_commit,
        expected_plan_id: state.refresh_plan.plan_id,
      } : {}),
      ...(state.drift_key ? { refresh_key: state.drift_key } : {}) },
  }));
  // Covers a second request in this run before REST exposes the queued run.
  Object.assign(state, { eligible: false, state: 'requested' });
  return { ...state, dispatched: true };
}

// A forced base rebuild may bypass the content-digest debounce, never the
// release identity. An unbound caller inherits the signed existing same-plan
// source. Re-dispatch before mutation so every downstream job uses that source,
// rather than merely rewriting the PR body's provenance after rendering.
async function preserveFrozenCanaryRefresh({ withRetry, context, core, expectedCanaries,
  requestedRepos = '', planId, planScope, scopeBaseSha = '', sourceCommit,
  expectedPlanId = '', explicitSourceCommit = '', force = false, cleanupBranches = true, refreshKey = '' }) {
  if (expectedPlanId) {
    if (expectedPlanId !== planId) throw new Error('canary_refresh_explicit_plan_changed');
    const explicit = String(explicitSourceCommit || '').trim().toLowerCase();
    if (!/^[a-f0-9]{40}$/.test(explicit) || explicit !== sourceCommit) {
      throw new Error('canary_refresh_explicit_source_missing; drainable=retry-original-source-and-plan');
    }
    return { redirected: false, source_commit: sourceCommit };
  }
  // Source-delta requests already carry the exact native source/range and use
  // the compiled scoped receipt contract. The unbound full-plan force path is
  // the path that could silently substitute a newer main for the same payload.
  if (planScope === 'source-delta') return { redirected: false, source_commit: sourceCommit };
  const selected = !requestedRepos || ['all', '*'].includes(requestedRepos)
    ? expectedCanaries : requestedRepos.split(',').map(value => value.trim());
  const candidates = candidateSet(selected);
  if (!candidates.length || candidates.some(repo => !expectedCanaries.includes(repo))) {
    throw new Error('canary_refresh_targets_unknown; drainable=select-configured-canaries');
  }
  const bindings = [];
  const { parseDeliveryRecord } = require('../sync_pr_lease_contract');
  const { isTrustedGeneratedDeliveryPr } = require('./sync_pr_merge_contract');
  for (const repository of candidates) {
    const [owner, repo] = repository.split('/');
    const prs = await withRetry(client => client.paginate(client.rest.pulls.list, {
      owner, repo, state: 'open', head: `${owner}:sync/workflows-candidate`, per_page: 100,
    }));
    if (!Array.isArray(prs)) throw new Error('canary_refresh_inventory_unknown; drainable=retry-pr-inventory');
    const matches = prs.filter(pr => pr.state === 'open' && pr.head?.ref === 'sync/workflows-candidate');
    if (matches.length > 1) throw new Error('canary_refresh_subject_ambiguous; drainable=reconcile-native-candidate');
    if (!matches.length) continue;
    const { data: pr } = await withRetry(client => client.rest.pulls.get({ owner, repo, pull_number: matches[0].number }));
    const record = parseDeliveryRecord(pr.body || '');
    if (record?.plan_id !== planId) continue;
    if (pr.state !== 'open' || pr.head?.sha !== matches[0].head.sha
      || pr.head.repo?.full_name !== repository || pr.base?.repo?.full_name !== repository
      || !isTrustedGeneratedDeliveryPr(pr, ['stranske', 'stranske-automation-bot', 'github-actions[bot]'])) {
      throw new Error('canary_refresh_native_subject_changed; drainable=retry-exact-head-read');
    }
    const markers = [...String(pr.body).matchAll(/<!-- workflows-consumer-sync:v1 ([\s\S]*?) -->/g)];
    if (markers.length !== 1) throw new Error('canary_refresh_metadata_unknown; drainable=reconcile-native-binding');
    const metadata = JSON.parse(markers[0][1]);
    const binding = await verifiedCanaryRefreshPlan({ owner, repo, pr, record, metadata, withRetry });
    if (binding.plan_scope !== planScope || binding.scope_base_sha !== scopeBaseSha) {
      throw new Error('canary_refresh_scope_changed; drainable=retry-original-exact-plan');
    }
    bindings.push(binding);
  }
  const sources = [...new Set(bindings.map(binding => binding.source_commit))];
  if (sources.length > 1) throw new Error('canary_refresh_mixed_frozen_sources; drainable=reconcile-explicit-immutable-handoff');
  if (!sources.length || sources[0] === sourceCommit) return { redirected: false, source_commit: sourceCommit };
  const inputs = { phase: 'canary', delivery_scope: planScope, scope_head_sha: sources[0],
    expected_plan_id: planId, repos: candidates.join(','), dry_run: 'false',
    force: String(force), cleanup_branches: String(cleanupBranches),
    ...(scopeBaseSha ? { scope_base_sha: scopeBaseSha } : {}),
    ...(refreshKey ? { refresh_key: refreshKey } : {}) };
  await withRetry(client => client.rest.actions.createWorkflowDispatch({
    owner: context.repo.owner, repo: context.repo.repo, workflow_id: 'maint-68-sync-consumer-repos.yml',
    ref: context.payload.repository?.default_branch || 'main', inputs,
  }), { maxRetries: 0 });
  core.notice(`refresh: blocking=unbound-source-change drainable=exact-plan-replay-requested `
    + `source_commit=${sources[0]} tooling_revision=${context.sha || 'unknown'} plan_id=${planId}`);
  return { redirected: true, source_commit: sources[0], inputs };
}

async function dispatchCandidateRefreshFromReport({ report, withRetry, context, core, expectedCanaries,
  trustedActors = [] }) {
  const rows = (Array.isArray(report?.results) ? report.results : []).filter(row =>
    (row.status === 'stable_base_refresh_required'
      && row.next_command === 'dispatch-maint-68-phase-canary-no-filter')
    || (row.status === 'delivery_contract_blocked'
      && row.next_command === 'refresh-candidate-from-exact-plan'));
  if (!rows.length) return { eligible: false, state: 'no-refresh-request', dispatched: false };
  const allowed = new Set(expectedCanaries), requests = [], freshCanaries = [];
  // A canary with no candidate PR (a subset or source-delta plan never opened one) has no native
  // subject to derive a plan from. Its drain is the row's own next_command: a full, unfiltered canary
  // run from the default branch, behind the same refresh guard. Throwing here instead latched the
  // candidate lane (2026-11-08 13:36Z, canary_refresh_report_subject_unknown on two rows like this).
  const missing = rows.filter(row => row.status === 'stable_base_refresh_required'
    && row.reason === 'candidate_pr_and_no_change_evidence_missing'
    && row.pr === undefined && row.head_sha === undefined && allowed.has(`${row.owner}/${row.repo}`));
  const subjects = rows.filter(row => !missing.includes(row));
  // Preflight all remaining subjects before any native read or recovery dispatch.
  // Report identities are diagnostic only; native PR/head checks still authorize
  // candidate-specific recovery.
  const unknownSubjects = [];
  for (const row of subjects) {
    const repository = `${row.owner}/${row.repo}`, reasons = [];
    if (!allowed.has(repository)) reasons.push('repository_not_configured');
    if (!Number.isSafeInteger(row.pr) || row.pr < 1) reasons.push('pr_missing_or_invalid');
    if (!/^[a-f0-9]{40}$/.test(row.head_sha || '')) reasons.push('head_missing_or_invalid');
    if (reasons.length) unknownSubjects.push({
      repository: allowed.has(repository) ? repository : null, reasons,
    });
  }
  if (unknownSubjects.length) {
    const diagnostic = { schema: 'workflows.canary-refresh-subject-refusal/v1',
      code: 'canary_refresh_report_subject_unknown', blocking: unknownSubjects.length,
      drainable: 0, next_action: 'owner-recovery-required',
      subjects: unknownSubjects.slice(0, 8), omitted_subjects: Math.max(0, unknownSubjects.length - 8) };
    const encoded = JSON.stringify(diagnostic);
    core.notice(`canary-refresh-subject-refusal: ${encoded}`);
    await core.summary.addRaw(`\nCanary refresh subject refusal\n\n\`\`\`json\n${encoded}\n\`\`\`\n`).write();
    const error = new Error(diagnostic.code);
    error.diagnostic = diagnostic;
    throw error;
  }
  if (!subjects.length) {
    const names = missing.map(row => `${row.owner}/${row.repo}`).join(', ');
    core.notice(`candidate refresh: no candidate PR for ${names}; requesting a full canary run`);
    const refresh = await dispatchCanaryRefresh({ withRetry, context, core, expectedCanaries,
      cleanupBranches: report.inputs?.cleanup_branches });
    if (refresh.dispatched) {
      const prior = report.canary_refresh || {};
      report.canary_refresh = { ...prior,
        refresh_dispatched: (prior.refresh_dispatched || 0) + 1,
        drainable: (prior.drainable || 0) + missing.length };
    }
    return { ...refresh, missing_candidates: missing.length };
  }
  const { parseDeliveryRecord } = require('../sync_pr_lease_contract');
  const { isTrustedGeneratedDeliveryPr } = require('./sync_pr_merge_contract');
  for (const row of subjects) {
    const repository = `${row.owner}/${row.repo}`;
    const { data: pr } = await withRetry(client => client.rest.pulls.get({
      owner: row.owner, repo: row.repo, pull_number: row.pr }));
    if (pr.number !== row.pr || pr.state !== 'open' || pr.draft === true
      || pr.head?.ref !== 'sync/workflows-candidate' || pr.head.sha !== row.head_sha
      || pr.head.repo?.full_name !== repository || pr.base?.repo?.full_name !== repository
      || !isTrustedGeneratedDeliveryPr(pr, trustedActors)) throw new Error('canary_refresh_report_native_subject_changed');
    const matches = [...String(pr.body || '').matchAll(/<!-- workflows-consumer-sync:v1 ([\s\S]*?) -->/g)];
    if (matches.length !== 1) throw new Error('canary_refresh_report_metadata_ambiguous');
    const metadata = JSON.parse(matches[0][1]), record = parseDeliveryRecord(pr.body);
    if (metadata.consumer_repo !== repository || metadata.sync_phase !== 'canary'
      || record?.repository !== repository) throw new Error('canary_refresh_report_native_subject_changed');
    const request = await verifiedCanaryRefreshPlan({ owner: row.owner, repo: row.repo,
      pr, record, metadata, withRetry });
    if (row.status === 'delivery_contract_blocked') {
      // The native candidate is authenticated above, but is bound to the wrong
      // source. Only a complete full-scope campaign tuple may request recovery.
      const desired = row.refresh_plan;
      if (!desired || desired.plan_scope !== 'full' || request.plan_scope !== 'full'
        || !/^sha256:[a-f0-9]{64}$/.test(desired.plan_id || '')
        || !/^[a-f0-9]{40}$/.test(desired.source_commit || '')
        || desired.plan_id !== request.plan_id) throw new Error('canary_refresh_report_scope_changed');
      requests.push(refreshPlanContext({ planId: desired.plan_id, planScope: desired.plan_scope,
        scopeBaseSha: desired.scope_base_sha, sourceSha: desired.source_commit }));
    } else {
      if (!sameRefreshPlan(request, row)) throw new Error('canary_refresh_report_scope_changed');
      requests.push(request);
    }
    freshCanaries.push({ owner: row.owner, repo: row.repo, head_sha: pr.head.sha,
      mergeable_state: pr.mergeable_state, default_branch: pr.base.repo.default_branch });
  }
  if (requests.some(request => !sameRefreshPlan(request, requests[0]))) throw new Error('canary_refresh_mixed_report_plans');
  const request = requests[0];
  const inputs = { sourceSha: request.source_commit, planId: request.plan_id,
    planScope: request.plan_scope, scopeBaseSha: request.scope_base_sha };
  let state = await readCanaryRefreshState({ withRetry, context, expectedCanaries, ...inputs });
  if (state.state !== 'unknown') {
    const recovery = freshCanaries.find(canary => canary.mergeable_state === 'behind') || freshCanaries[0];
    await readCanaryDefaultTip({ canary: recovery, withRetry, consumerTipCache: new Map() });
    state = await readCanaryRefreshState({ withRetry, context, expectedCanaries, ...inputs,
      driftKey: canaryRecoveryKey(recovery, state) });
  }
  const refresh = await dispatchCanaryRefresh({ withRetry, context, core, expectedCanaries, refreshState: state,
    cleanupBranches: report.inputs.cleanup_branches });
  if (refresh.dispatched) {
    const prior = report.canary_refresh || {};
    report.canary_refresh = { ...prior,
      refresh_dispatched: (prior.refresh_dispatched || 0) + 1,
      drainable: (prior.drainable || 0) + subjects.length + missing.length,
      held_plans: [...new Set([...(prior.held_plans || []), request.plan_id])] };
    // The workflow may have uploaded the report before this recovery step.
    // Keep dispatch evidence visible in this step's logs and summary as well.
    const counts = report.canary_refresh;
    const line = `candidate refresh receipt: source_commit=${request.source_commit} plan_id=${request.plan_id} `
      + `refresh_dispatched=${counts.refresh_dispatched} held_plans=${counts.held_plans.join(',')} drainable=${counts.drainable}`;
    core.notice(line);
    await core.summary.addRaw(`${line}\n`).write();
  }
  return refresh;
}

// Age is a recovery trigger for blocked canaries, never a hold on green ones.
// Only a successful producer observation resets the clock; comments do not.
function canaryObservationIsStale(canary, now) {
  const observed = Date.parse(canary.head_observed_at || canary.updated_at || canary.created_at || '');
  return Number(now) - observed > STALE_CANARY_HOURS * 60 * 60 * 1000;
}

function canaryNeedsRefresh(canary, now = Date.now()) {
  if (canary.mergeable_state === 'behind') return 'behind';
  if (canary.check_status === 'checks_failed' && !canary.expected_preseal_gate_hold) {
    return 'checks_failed';
  }
  if (canaryHasBlockingReviewDebt(canary)) return 'review_blocked';
  if (canary.expected_preseal_gate_hold) return null;
  // Leave healthy heads on the normal exact-head merge/evidence path. Unknown
  // mergeability still goes through that path's existing fail-closed gates.
  if (['ready', 'success'].includes(canary.check_status) && canary.mergeable !== false
    && !['dirty', 'blocked', 'unknown', 'draft'].includes(canary.mergeable_state)) return null;
  if (canaryObservationIsStale(canary, now)) return 'stale';
  return null;
}

const EXPECTED_PRESEAL_GATE_JOB_SETS = Object.freeze([
  // Current consumer template.
  Object.freeze(['detect changed files', 'generated delivery seal', 'summary']),
  // Legacy checks still present on already-open stable canaries.
  Object.freeze(['classify changed paths', 'gate-summary', 'generated delivery seal']),
]);
const EXPECTED_PRESEAL_ANNOTATION = 'Process completed with exit code 1.';

function workflowRunIdFromUrl(value, owner, repo) {
  try {
    const url = new URL(String(value || ''));
    if (url.hostname !== 'github.com'
      || url.pathname.split('/').slice(1, 3).join('/') !== `${owner}/${repo}`) return 0;
    const match = url.pathname.match(/\/actions\/runs\/(\d+)(?:\/|$)/);
    return match ? Number(match[1]) : 0;
  } catch {
    return 0;
  }
}

// Equality belongs to the pre-seal side: GitHub timestamps have second precision.
function gateEvaluatesSeal(run, sealedAt) {
  const started = Date.parse(run.run_started_at || run.created_at);
  const sealed = Date.parse(sealedAt);
  if (!Number.isFinite(started) || !Number.isFinite(sealed)) return null;
  return started > sealed || (started === sealed && Number(run.run_attempt) > 1);
}

// A failed-jobs rerun can reuse a successful resolver from before sealing.
// Its run_started_at advances even though the metadata snapshot does not.
async function gateRunEvaluatesSeal({ owner, repo, run, sealedAt, withRetry, jobs }) {
  const sealed = Date.parse(sealedAt);
  if (!Number.isFinite(sealed)) return null;
  let rows = jobs;
  if (!rows) {
    try {
      rows = await withRetry(client => client.paginate(
        client.rest.actions.listJobsForWorkflowRun,
        { owner, repo, run_id: run.id, filter: 'latest', per_page: 100 },
      ));
    } catch (error) {
      console.log(`seal: ${owner}/${repo} run=${run.id} resolver jobs unreadable: status=${error?.status || error?.response?.status || 'unknown'}`);
      rethrowPrimaryRateLimit(error);
      return null;
    }
  }
  if (!Array.isArray(rows) || !rows.length) return null;
  const resolvers = rows.filter(job => job.name === 'resolve Gate PR context');
  if (!resolvers.length) {
    // A legacy first event created before the seal proves an old snapshot,
    // even if queue delay moves its start after sealing. Without a resolver,
    // neither a later creation nor a repeated attempt proves a fresh snapshot.
    const created = Date.parse(run.created_at);
    return Number(run.run_attempt || 1) === 1 && Number.isFinite(created)
      && created <= sealed ? false : null;
  }
  if (resolvers.length !== 1) return null;
  const resolver = resolvers[0];
  if (resolver.status !== 'completed' || resolver.conclusion !== 'success'
    || resolver.head_sha !== run.head_sha
    || Number(resolver.run_attempt) !== Number(run.run_attempt || 1)) return null;
  const started = Date.parse(resolver.started_at);
  const completed = Date.parse(resolver.completed_at);
  if (!Number.isFinite(started) || !Number.isFinite(completed) || completed < started) return null;
  return started > sealed;
}

// Recognize a seal-only hold, including a Gate that read an older PR-body
// snapshot. This permits lifecycle progress, never merge authorization.
async function isExpectedPresealGateFailure({
  owner, repo, headSha, deliveryRecord, deliveryState, classification, allChecks, withRetry,
}) {
  const failed = classification?.failed;
  const allowedNames = new Set(['Gate / gate', ...EXPECTED_PRESEAL_GATE_JOB_SETS.flat()]);
  const gateCheck = Array.isArray(failed)
    ? failed.find((check) => String(check?.name || '').trim() === 'Gate / gate')
      || failed.find((check) => allowedNames.has(String(check?.name || '').trim())) : null;
  if (!['staging', 'reviewing', 'sealed'].includes(deliveryState)
    || !/^[a-f0-9]{40}$/i.test(String(headSha || ''))
    || deliveryRecord?.delivery_state !== deliveryState
    || String(deliveryRecord?.head_observed_sha || '').toLowerCase() !== headSha.toLowerCase()
    || classification?.status !== 'checks_failed'
    || !Array.isArray(failed) || !failed.length
    || failed.some((check) => !allowedNames.has(String(check?.name || '').trim()))
    || !gateCheck
    || String(gateCheck.conclusion || '').toLowerCase() !== 'failure') {
    return false;
  }
  if (!(allChecks || []).includes(gateCheck)) return false;
  const runId = workflowRunIdFromUrl(
    gateCheck?.details_url || gateCheck?.html_url, owner, repo,
  );
  if (!runId) return false;
  // Legacy Gate / gate is a commit status while gate-summary is a branch-
  // protected check run. Some consumers require both. Their two red rows only
  // describe one pre-seal hold when the check run belongs to that same Gate
  // run and exact head; any other failed required context remains a blocker.
  for (const check of failed.filter((row) => String(row?.name || '').trim() !== 'Gate / gate')) {
    if (!(allChecks || []).includes(check)
      || check.status !== 'completed' || check.conclusion !== 'failure'
      || String(check.head_sha || '').toLowerCase() !== headSha.toLowerCase()
      || String(check.app?.slug || '').toLowerCase() !== 'github-actions'
      || workflowRunIdFromUrl(check.details_url || check.html_url, owner, repo) !== runId) return false;
  }
  try {
    const { data: run } = await withRetry((client) => client.rest.actions.getWorkflowRun({
      owner, repo, run_id: runId,
    }));
    if (Number(run?.id) !== runId
      || String(run?.head_sha || '').toLowerCase() !== headSha.toLowerCase()
      || String(run?.name || '').trim() !== 'Gate'
      || String(run?.path || '') !== '.github/workflows/pr-00-gate.yml'
      || run?.status !== 'completed' || run?.conclusion !== 'failure') return false;
    const jobs = await withRetry((client) => client.paginate(
      client.rest.actions.listJobsForWorkflowRun,
      { owner, repo, run_id: runId, filter: 'latest', per_page: 100 },
    ));
    if (!Array.isArray(jobs) || jobs.length === 0) return false;
    // Fresh failed evaluations remain blockers. Only an authenticated old
    // snapshot can wake this sealed head; unknown metadata never permits POST.
    if (deliveryState === 'sealed' && deliveryRecord.sealed_head_sha === headSha
      && await gateRunEvaluatesSeal({ owner, repo, run,
        sealedAt: deliveryRecord.sealed_at, withRetry, jobs }) !== false) return false;
    const failed = jobs.filter((job) => job?.status === 'completed'
      && job?.conclusion === 'failure').map((job) => String(job?.name || '').trim()).sort();
    const expectedJobs = EXPECTED_PRESEAL_GATE_JOB_SETS.find((names) =>
      failed.includes('generated delivery seal') && failed.every((name) => names.includes(name)));
    if (!expectedJobs) return false;
    const proofJobNames = jobs.map((job) => String(job?.name || '').trim())
      .filter((name) => expectedJobs.includes(name));
    if (new Set(proofJobNames).size !== proofJobNames.length) return false;
    if (jobs.some((job) => job?.status !== 'completed'
      || !['success', 'skipped', 'neutral', 'failure'].includes(job?.conclusion)
      || (job.conclusion === 'failure'
        && !expectedJobs.includes(String(job?.name || '').trim())))) return false;
    const sealJob = jobs.find((job) => job?.name === 'generated delivery seal'
      && job?.status === 'completed' && job?.conclusion === 'failure');
    if (!Number.isSafeInteger(Number(sealJob?.id)) || Number(sealJob.id) <= 0) return false;

    const { data: sealCheck } = await withRetry((client) => client.rest.checks.get({
      owner, repo, check_run_id: Number(sealJob.id),
    }));
    if (String(sealCheck?.name || '').trim() !== 'generated delivery seal'
      || String(sealCheck?.head_sha || '').toLowerCase() !== headSha.toLowerCase()
      || sealCheck?.status !== 'completed' || sealCheck?.conclusion !== 'failure'
      || String(sealCheck?.app?.slug || '').toLowerCase() !== 'github-actions'
      || !Number.isSafeInteger(sealCheck?.output?.annotations_count)) return false;
    const annotations = await withRetry((client) => client.paginate(
      client.rest.checks.listAnnotations,
      { owner, repo, check_run_id: Number(sealJob.id), per_page: 100 },
    ));
    if (!Array.isArray(annotations)
      || annotations.length !== sealCheck.output.annotations_count) return false;
    const failures = annotations.filter((row) => row?.annotation_level === 'failure');
    const reasons = Object.values(SEAL_PRECONDITION_REASONS)
      .map((reason) => `Mutable generated delivery is not mergeable: ${reason}. Maint 71 must seal this exact head after bounded reviewer settlement.`);
    const exactReason = failures.find((row) => reasons.includes(String(row?.message || '').trim()))?.message?.trim();
    if (!exactReason) return false;
    if (failures.filter((row) => String(row?.message || '').trim() === exactReason).length !== 1
      || failures.some((row) => ![exactReason, EXPECTED_PRESEAL_ANNOTATION]
        .includes(String(row?.message || '').trim()))) return false;
    // Classifier annotations contain only a generic process exit on legacy
    // Gates. Read its job log to prove the actual exception is the same seal
    // message, rather than allowing a simultaneous unrelated classifier error.
    const classifier = jobs.find((job) => ['classify changed paths', 'detect changed files'].includes(job.name));
    if (classifier?.conclusion === 'success') return true;
    if (!Number.isSafeInteger(Number(classifier?.id)) || Number(classifier.id) <= 0) return false;
    const { data: log } = await withRetry((client) => client.rest.actions.downloadJobLogsForWorkflowRun({
      owner, repo, job_id: Number(classifier.id),
    }));
    if (typeof log !== 'string' || Buffer.byteLength(log) > 2 * 1024 * 1024) return false;
    const errors = log.split(/\r?\n/).map((line) => line.replace(/^\S+Z\s+/, '').trim())
      .filter((line) => /^(?:##\[error\]|\w*Error:)/.test(line));
    if (!errors.some((line) => line === `Error: ${exactReason}` || line === `##[error]${exactReason}`)
      || errors.some((line) => ![`Error: ${exactReason}`, `##[error]${exactReason}`,
        `##[error]${EXPECTED_PRESEAL_ANNOTATION}`].includes(line))) return false;
    return true;
  } catch (error) {
    rethrowPrimaryRateLimit(error);
    // Unavailable proof stays a blocked PR, not a generic repository failure.
    return false;
  }
}

async function routeCanaryReviewUpstream({ canary, manifestEntries, withRetry, context }) {
  const { resolveManifestSyncedSource } = require('./sync_pr_merge_contract');
  const { data: writer } = await withRetry((client) => client.rest.users.getAuthenticated());
  const writerLogin = String(writer?.login || '').trim();
  if (!writerLogin) throw new Error('canary_upstream_writer_unknown');
  const routed = [];
  for (const thread of canary.threads || []) {
    if (thread.isResolved || thread.isOutdated) continue;
    const source = resolveManifestSyncedSource(thread.path, manifestEntries);
    if (!source) continue;
    const origin = thread.comments?.nodes?.[0]?.url;
    if (!origin || !thread.id) throw new Error('canary_review_thread_link_missing');
    const location = { owner: context.repo.owner, repo: context.repo.repo };
    let commit;
    let latest;
    // Direct source commits have no PR association. Walk this path's history
    // until its latest merged PR is found, retaining the newest commit only
    // as a fallback when the entire path history has no merged source PR.
    for (let page = 1; ; page++) {
      const { data: commits } = await withRetry((client) => client.rest.repos.listCommits({
        ...location, sha: context.payload.repository?.default_branch || 'main',
        path: source.sourcePath, per_page: 100, page,
      }));
      commit ||= commits[0]?.sha;
      for (const entry of commits) {
        const prs = await withRetry((client) => client.paginate(
          client.rest.repos.listPullRequestsAssociatedWithCommit,
          { ...location, commit_sha: entry.sha, per_page: 100 },
        ));
        latest = prs.filter((pr) => pr.merged_at && pr.base?.repo?.full_name ===
          `${location.owner}/${location.repo}`)
          .sort((a, b) => Date.parse(b.merged_at) - Date.parse(a.merged_at))[0];
        if (latest) break;
      }
      if (latest || commits.length < 100) break;
    }
    if (!commit) {
      if (source.isDirectory) continue;
      throw new Error(`canary_upstream_source_missing:${source.sourcePath}`);
    }
    const marker = `<!-- maint71-canary-upstream:${canary.owner}/${canary.repo}:${thread.id} -->`;
    const comments = await withRetry((client) => client.paginate(
      latest ? client.rest.issues.listComments : client.rest.repos.listCommentsForCommit,
      { ...location, ...(latest ? { issue_number: latest.number } : { commit_sha: commit }),
        per_page: 100 },
    ));
    if (comments.some((comment) => comment?.user?.login === writerLogin
      && String(comment.body || '').includes(marker))) continue;
    const body = [marker,
      `Maint 71: stable canary ${canary.owner}/${canary.repo}#${canary.pr} is review_blocked.`,
      `Upstream source: \`${source.sourcePath}\` (consumer path \`${thread.path}\`).`,
      `Consumer finding: [${thread.id}](${origin}).`,
      'Repair the shared source and redeliver through Maint 68; consumer review remains blocking.',
    ].join('\n');
    await withRetry((client) => latest
      ? client.rest.issues.createComment({ ...location, issue_number: latest.number, body })
      : client.rest.repos.createCommitComment({ ...location, commit_sha: commit, body }));
    routed.push({ source_path: source.sourcePath, thread_id: thread.id, pr: latest?.number || null });
  }
  return routed;
}

async function refreshStableCanaries({
  canaries, withRetry, context, core, manifestEntries, enabled, expectedCanaries,
  refreshState, consumerTipCache = new Map(), now = Date.now(),
  cleanupBranches = parseBooleanInput(process.env.CLEANUP_BRANCHES_INPUT || context?.payload?.client_payload?.cleanup_branches, true),
}) {
  const counts = { red: 0, drainable: 0, review_blocked: 0, stale: 0, refresh_dispatched: 0 };
  // Preserve every held plan's reasons, but refresh the full candidate set once.
  const plans = new Map();
  const unreadableTipPlans = new Set();
  const errors = [];
  for (const canary of canaries) {
    try {
      await readCanaryDefaultTip({ canary, withRetry, consumerTipCache });
    } catch (error) {
      errors.push(`canary_refresh_tip_unreadable:${canary.owner}/${canary.repo}:${error.message}`);
      // Keep known blockers visible even when branch drift cannot be read.
      // A sibling must not dispatch this plan using an incomplete live-tip read.
      unreadableTipPlans.add(canary.plan_id);
    }
    if (canary.check_status === 'checks_failed' && !canary.expected_preseal_gate_hold) counts.red++;
    if (canary.expected_preseal_gate_hold && !canaryHasBlockingReviewDebt(canary)) counts.drainable++;
    const sealState = canary.seal_state || (canary.check_status === 'checks_failed'
      && !canary.expected_preseal_gate_hold
      ? `blocked(${(canary.failed_check_names || []).join(',') || 'unknown-check'})`
      : `pending(${canary.expected_preseal_gate_hold ? 'seal_pending' : 'checks-or-review'})`);
    const sealLine = `seal: ${canary.owner}/${canary.repo}#${canary.pr} ${sealState}`;
    console.log(sealLine);
    await core.summary.addRaw(`${sealLine}\n`).write();
    if (canaryHasBlockingReviewDebt(canary)) counts.review_blocked++;
    const reason = canaryNeedsRefresh(canary, now);
    // Age accounting is independent of review classification. Reclassifying a
    // synthetic zero-thread row would invalidate its bound review snapshot.
    if (reason && !canary.expected_preseal_gate_hold && canaryObservationIsStale(canary, now)) counts.stale++;
    canary.refresh_reason = reason;
    if (!reason) continue;
    if (!canary.plan_id) {
      errors.push(`canary_refresh_plan_missing:${canary.owner}/${canary.repo}`);
      continue;
    }
    if (!plans.has(canary.plan_id)) plans.set(canary.plan_id, []);
    plans.get(canary.plan_id).push(canary);
  }
  try {
    // Review debt remains source-owned even when the SHA refresh is debounced.
    for (const canary of enabled ? canaries.filter(canaryHasBlockingReviewDebt) : []) {
      try {
        canary.upstream_comments = await routeCanaryReviewUpstream({
          canary, manifestEntries, withRetry, context,
        });
      } catch (error) {
        errors.push(`canary_upstream_routing_failed:${error.message}`);
      }
    }
    if (enabled && refreshState && !refreshState.eligible && !plans.size) {
      await dispatchCanaryRefresh({ withRetry, context, core, expectedCanaries, refreshState, now, cleanupBranches });
    }
    if (enabled && plans.size) {
      // Keep the existing producer-writer guard. A running promotion or
      // refresh owns these stable heads; leave the request visible for retry.
      refreshPlans: for (const [plan, rows] of plans) {
        if (unreadableTipPlans.has(plan)) continue;
        const recovery = rows.find(row => row.mergeable_state === 'behind') || rows[0];
        const request = campaignBoundRefreshPlan(recovery);
        if (rows.some(row => row.plan_scope === 'source-delta' || row.refresh_plan?.plan_scope === 'source-delta')
          && (!request || request.plan_scope !== 'source-delta'
            || rows.some(row => !sameRefreshPlan(row.refresh_plan, request)))) {
          throw new Error('canary_refresh_scoped_native_binding_missing_or_mixed');
        }
        if (request?.plan_scope === 'full'
          && rows.some(row => !sameRefreshPlan(campaignBoundRefreshPlan(row), request))) {
          throw new Error('canary_refresh_mixed_report_plans');
        }
        const inputs = request ? { planId: request.plan_id, planScope: request.plan_scope,
          scopeBaseSha: request.scope_base_sha, sourceSha: request.source_commit, plan: request.plan } : {};
        // A consumed recovery belongs to one payload/head (or live tip/head).
        // Check siblings too, preserving behind priority and one producer write.
        for (const candidate of [recovery, ...rows.filter(row => row !== recovery)]) {
          const fullAligned = (state) => request?.plan_scope === 'full'
            && state?.sha === request.source_commit && sameRefreshPlan(state.refresh_plan, request);
          const reusable = request?.plan_scope === 'full'
            ? (fullAligned(candidate.refresh_state) ? candidate.refresh_state
              : fullAligned(refreshState) ? refreshState : null)
            : (candidate.refresh_state || (request && !sameRefreshPlan(refreshState?.refresh_plan, request)
              ? null : refreshState));
          const baseState = reusable || await readCanaryRefreshState({
            withRetry, context, expectedCanaries, now, ...inputs });
          const recoveryKey = canaryRecoveryKey(candidate, baseState);
          // An eligible cached recovery can be history-only. Recheck the
          // full-plan writer and live sibling seals before requesting Maint 68.
          const recheck = request?.plan_scope === 'full' && reusable && baseState.eligible;
          const state = !recheck && baseState.drift_key === recoveryKey ? baseState
            : await readCanaryRefreshState({ withRetry, context, expectedCanaries, now,
              ...inputs, driftKey: recoveryKey });
          const refresh = await dispatchCanaryRefresh({ withRetry, context, core,
            expectedCanaries, refreshState: state, now, cleanupBranches });
          if (!refresh.dispatched) continue;
          counts.refresh_dispatched++;
          core.notice(`dispatch-maint-68-phase-canary-no-filter: ${plan}; reasons=` +
            rows.map((row) => `${row.owner}/${row.repo}:${row.refresh_reason}`).join(', ') +
            '; completion awaits a successful Maint 68 run');
          // Stable candidate branches have one writer even before REST exposes
          // this newly requested run. Other held plans remain for a later pass.
          break refreshPlans;
        }
      }
    }
  } catch (error) {
    errors.push(`canary_refresh_failed:${error.message}`);
  }
  const line = `canaries: red=${counts.red} review_blocked=${counts.review_blocked} ` +
    `stale=${counts.stale} refresh_dispatched=${counts.refresh_dispatched} ` +
    `held_plan=${[...plans.keys()].join(',') || 'none'} drainable=${counts.drainable}`;
  console.log(line);
  await core.summary.addRaw(`${line}\n`).write();
  for (const error of errors) core.setFailed(error);
  return { ...counts, held_plans: [...plans.keys()], errors, canaries, dispatch_state: refreshState };
}

function enforceGeneratedDeliveryRequiredContexts(contexts = []) {
  const enforced = new Set(
    [...(contexts || [])].map((context) => String(context || '').trim()).filter(Boolean),
  );
  for (const context of GENERATED_DELIVERY_REQUIRED_CONTEXTS) {
    enforced.add(context);
  }
  return enforced;
}

// Read from the BASE branch: the consumer's merged declaration binds its
// deliveries, and a delivery's own head can never loosen it.
async function readConsumerDeclaredContexts({ withRetry, owner, repo, branch }) {
  const {
    CONSUMER_REQUIRED_CONTEXTS_PATH,
    parseConsumerRequiredContexts,
  } = require('./sync_pr_merge_contract.js');
  let file;
  try {
    ({ data: file } = await withRetry((client) => client.rest.repos.getContent({
      owner,
      repo,
      path: CONSUMER_REQUIRED_CONTEXTS_PATH,
      ref: branch,
    })));
  } catch (error) {
    const status = error?.status || error?.response?.status;
    if (status === 404) return { state: 'none', contexts: new Set(), error: '' };
    throw error;
  }
  if (Array.isArray(file) || file?.type !== 'file' || typeof file?.content !== 'string') {
    return { state: 'unparseable', contexts: new Set(), error: 'not a readable file' };
  }
  const encoding = String(file.encoding || 'base64');
  const text = encoding === 'base64'
    ? Buffer.from(file.content, 'base64').toString('utf8')
    : file.content;
  return parseConsumerRequiredContexts(text);
}

// Every exact-head gate reads the checks afresh. The row adopts the latest
// reading, so a declared check that changed between gates is reported as the
// gate that decided saw it, never as an earlier snapshot.
function adoptFinalCheckEvidence(deliveryContext, gate) {
  if (gate.findingDisposition) {
    deliveryContext.review_finding_disposition = gate.findingDisposition;
    deliveryContext.review_state = gate.findingDisposition.blocked
      || deliveryContext.delivery_disposition === 'review-blocked'
      ? 'blocked'
      : 'clear';
  }
  const evidence = gate?.finalCheckEvidence;
  if (!evidence) return;
  deliveryContext.consumer_declared_contexts = {
    state: evidence.declaredContexts?.state || 'none',
    ...(evidence.classification?.declared_contexts || {}),
  };
}

function hasCompleteReviewThreadEvidence(connection) {
  return Boolean(
    connection
    && Array.isArray(connection.nodes)
    && connection.pageInfo?.hasNextPage === false
    && connection.nodes.every((thread) =>
      typeof thread?.isResolved === 'boolean' && typeof thread?.isOutdated === 'boolean'
    )
  );
}

// Outdated describes the diff position, not GitHub's conversation-resolution
// requirement. Keep causal finding classification separate from merge policy.
async function repositoryConversationGate({ connection, owner, repo, branch, read }) {
  const blocked = (reason, extra = {}) => ({ ok: false, reason,
    delivery_disposition: 'repository-conversation-policy-blocked', blocker_owner: 'maint-71',
    next_command: reason === 'repository_conversation_policy_unknown'
      ? 'retry-repository-conversation-policy-read'
      : 'record-evidence-backed-thread-dispositions-and-resolve', ...extra });
  if (!hasCompleteReviewThreadEvidence(connection)) {
    return blocked('repository_conversation_policy_unknown');
  }
  const unresolved = connection.nodes.filter(thread => !thread.isResolved);
  const counts = { unresolved_count: unresolved.length,
    unresolved_outdated_count: unresolved.filter(thread => thread.isOutdated).length,
    unresolved_thread_ids: unresolved.map(thread => thread.id) };
  if (!unresolved.length) return { ok: true, ...counts };
  try {
    // This endpoint includes applicable active repository and organization
    // rules. Complete pagination is required before concluding absence.
    const rules = await read(client => client.paginate(client.rest.repos.getBranchRules,
      { owner, repo, branch, per_page: 100 }));
    if (!Array.isArray(rules)) throw new Error('branch_rules_incomplete');
    let required = rules.some(rule => rule?.type === 'pull_request'
      && rule.parameters?.required_review_thread_resolution === true);
    if (!required) {
      try {
        const { data: protection } = await read(client => client.rest.repos.getBranchProtection(
          { owner, repo, branch }));
        if (!protection || typeof protection !== 'object') throw new Error('branch_protection_incomplete');
        required = protection.required_conversation_resolution?.enabled === true;
      } catch (error) {
        if ((error?.status || error?.response?.status) !== 404) throw error;
      }
    }
    return required ? blocked('merge_blocked_repository_policy', { ...counts, required: true })
      : { ok: true, ...counts, required: false };
  } catch (error) {
    return blocked('repository_conversation_policy_unknown', { ...counts,
      error: String(error?.message || error) });
  }
}

// The only input transport is authenticated PR conversation plus fresh local
// issue reads. A JSON field claiming an owner or a verified handoff is not proof.
async function collectSyncFindingEvidence({ owner, repo, pr, record, threads, read }) {
  const { parseSyncFindingDisposition, SYNC_FINDING_DISPOSITION_ACTORS } = require('./sync_pr_merge_contract');
  const binding = { repository: `${owner}/${repo}`, pr: pr.number,
    head_sha: pr.head.sha, source_commit: record?.source_commit,
    plan_id: record?.plan_id, delivery_generation: record?.generation };
  const packet = { binding, reviewThreads: threads, comments: [], handoffs: [],
    evidenceComplete: true };
  if (!threads.length) return packet;
  try {
    packet.comments = await read((client) => client.paginate(client.rest.issues.listComments,
      { owner, repo, issue_number: pr.number, per_page: 100 }));
    if (!Array.isArray(packet.comments)) throw new Error('disposition_comments_incomplete');
    // Complete pagination establishes absence/conflicts; the artifact retains
    // only relevant protocol records, not unrelated runner logs and PR prose.
    const threadIds = new Set(threads.map((thread) => thread.id));
    packet.comments = packet.comments.filter((comment) => {
      const proof = parseSyncFindingDisposition(comment);
      return proof?.head_sha === binding.head_sha && threadIds.has(proof?.thread_id);
    });
    const references = new Set();
    for (const comment of packet.comments) {
      const proof = parseSyncFindingDisposition(comment);
      if (!SYNC_FINDING_DISPOSITION_ACTORS.includes(comment.user?.login)
        || proof?.head_sha !== binding.head_sha || proof?.repository !== binding.repository
        || proof?.pr !== binding.pr || proof?.disposition !== 'unrelated') continue;
      const prefix = `https://github.com/${binding.repository}/issues/`;
      const number = String(proof.handoff_url || '').slice(prefix.length);
      if (String(proof.handoff_url || '').startsWith(prefix) && /^[1-9]\d*$/.test(number)) {
        references.add(number);
      }
    }
    for (const number of references) {
      const { data: issue } = await read((client) => client.rest.issues.get({
        owner, repo, issue_number: Number(number),
      }));
      if (!issue || !issue.html_url || !Array.isArray(issue.assignees)) {
        throw new Error('handoff_issue_incomplete');
      }
      packet.handoffs.push(issue);
    }
    // External handoff reads must not leave an exemption attached to a head,
    // source binding or finding conversation that moved while we read them.
    const data = await read((client) => client.graphql(`
      query($owner:String!,$repo:String!,$number:Int!) {
        repository(owner:$owner,name:$repo) { pullRequest(number:$number) {
          headRefOid body reviewThreads(first:100) { pageInfo { hasNextPage }
            nodes { id path isResolved isOutdated
              comments(first:100) { pageInfo { hasNextPage }
                nodes { id body url updatedAt author { login } }
              }
            }
          }
        } }
      }`, { owner, repo, number: pr.number }));
    const fresh = data?.repository?.pullRequest;
    const freshRecord = require('../sync_pr_lease_contract').parseDeliveryRecord(fresh?.body || '');
    if (fresh?.headRefOid !== binding.head_sha || !hasCompleteReviewThreadEvidence(fresh?.reviewThreads)
      || freshRecord?.repository !== binding.repository
      || freshRecord?.source_commit !== binding.source_commit
      || freshRecord?.plan_id !== binding.plan_id
      || freshRecord?.generation !== binding.delivery_generation) {
      throw new Error('finding_delivery_changed_or_incomplete');
    }
    packet.reviewThreads = fresh.reviewThreads.nodes.filter(
      (thread) => !thread.isResolved && !thread.isOutdated,
    );
  } catch (error) {
    packet.evidenceComplete = false;
    packet.error = String(error.message || error);
  }
  return packet;
}

// Used at the actual final boundary, independently of pre-seal classification.
async function confirmExactHeadSyncFindingGate(args) {
  const { evaluateSyncFindingDispositions } = require('./sync_pr_merge_contract');
  const packet = await collectSyncFindingEvidence(args);
  const evaluation = evaluateSyncFindingDispositions({ ...packet,
    activeReviewThreadCount: args.threads.length });
  return { ok: !evaluation.blocked, packet, evaluation };
}

function syncMergeFailureDisposition(error, findingDisposition) {
  const message = String(error?.message || error || 'Merge failed');
  if (findingDisposition?.blocked === false
    && /(?:all )?(?:comments?|conversations?) must be resolved|unresolved (?:review )?(?:threads?|conversations?)/i.test(message)) {
    return { status: 'merge_blocked_repository_policy',
      delivery_disposition: 'repository-conversation-policy-blocked', blocker_owner: 'consumer',
      review_state: 'blocked',
      next_command: 'obtain-repository-policy-thread-disposition', error: message };
  }
  return { status: 'merge_failed', error: message };
}

// Keep the last delivery read bound to the selected record and exact PR head.
function independentVerificationDeliveryUnchanged({ previous, current, head, branch, now = Date.now() }) {
  const { generatedDeliveryLane } = require('./sync_pr_merge_contract');
  const { isDeepStrictEqual } = require('node:util');
  const lane = generatedDeliveryLane(branch);
  const devTool = lane === 'dev-tool-sync';
  return Boolean(previous && current
    && /^[a-f0-9]{40}$/.test(head || '')
    && (devTool || lane === 'sync')
    && isDeepStrictEqual(previous, current)
    && Date.parse(current.lease_expires_at) > now
    // Maint52 does not emit an observation pair; its fresh REST/GraphQL PR
    // heads are checked by the caller. Never accept a conflicting observation.
    && (current.head_observed_sha
      ? current.head_observed_sha === head
      : devTool));
}

function confirmedClosedPrIdentity(closedResponse, selectedPr) {
  const closed = closedResponse?.data;
  return closed?.state === 'closed'
    && closed.head?.sha === selectedPr?.head?.sha
    && closed.head?.ref === selectedPr?.head?.ref;
}

function legacyStatusAsCheck(status = {}) {
  const state = String(status.state || '').toLowerCase();
  return {
    name: status.context,
    ...(typeof status.target_url === 'string' && status.target_url.trim()
      ? { details_url: status.target_url.trim() } : {}),
    status: state === 'pending' ? 'in_progress' : 'completed',
    conclusion:
      state === 'success'
        ? 'success'
        : state === 'pending'
          ? null
          : 'failure',
    // Reviewer settlement is anchored to review_started_at. Preserve the
    // legacy status timestamp so a reviewer status posted after that boundary
    // can satisfy the configured one-reviewer quorum.
    completed_at: status.updated_at || status.created_at || '',
    summary: status.description || '',
  };
}

function finiteNonNegative(value, fallback) {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : fallback;
}

function normalizeReviewPolicy(policy = {}) {
  if (!policy || typeof policy !== 'object' || Array.isArray(policy)) {
    throw new Error('consumer sync review policy must be a JSON object');
  }
  return {
    ...policy,
    reviewers: Array.isArray(policy.reviewers) ? policy.reviewers : [],
    capacity_patterns: Array.isArray(policy.capacity_patterns) ? policy.capacity_patterns : [],
    non_response_patterns: Array.isArray(policy.non_response_patterns)
      ? policy.non_response_patterns
      : [],
    minimum_responses: finiteNonNegative(
      policy.minimum_responses,
      DEFAULT_REVIEW_POLICY.minimum_responses,
    ),
    quiet_period_minutes: finiteNonNegative(
      policy.quiet_period_minutes,
      DEFAULT_REVIEW_POLICY.quiet_period_minutes,
    ),
    maximum_wait_minutes: finiteNonNegative(
      policy.maximum_wait_minutes,
      DEFAULT_REVIEW_POLICY.maximum_wait_minutes,
    ),
  };
}

function gateOwnedPythonContexts(names) {
  return Array.isArray(names) ? names.filter(name => typeof name === 'string'
    && /^python ci(?: shard \d+\/\d+)? \/ python \d+\.\d+$/.test(name)) : [];
}

// PR-only checks retain their PR event. A successful event that skipped its
// required Python matrix needs the supported exact-head dispatch instead.
async function evaluateSealedGate({ owner, repo, pr, withRetry, sealedAt, missingDeclaredContexts = [] }) {
  const identity = `seal: ${owner}/${repo}#${pr.number}`;
  const query = { owner, repo, workflow_id: 'pr-00-gate.yml',
    head_sha: pr.head?.sha, per_page: 100 };
  const missingPython = gateOwnedPythonContexts(missingDeclaredContexts).length > 0;
  let refusal = {};
  const receipt = result => ({ ...result, ...refusal });
  try {
    if (!pr.head?.ref || !pr.head?.sha) throw new Error('Gate recovery requires the PR head ref and SHA');
    if (sealedAt !== undefined && !Number.isFinite(Date.parse(sealedAt))) {
      throw new Error('Gate recovery requires a valid seal time');
    }
    const { data } = await withRetry((client) => client.rest.actions.listWorkflowRuns({
      ...query, event: 'pull_request',
    }));
    if (!Array.isArray(data?.workflow_runs)) throw new Error('Gate history unreadable');
    const exact = data.workflow_runs.filter(run => run.id && run.event === 'pull_request'
      && run.head_sha === pr.head.sha).sort((a, b) => Number(b.id) - Number(a.id));
    let latest = exact[0];
    if (missingPython && latest?.status === 'completed' && latest.conclusion === 'success') {
      const active = exact.find(run => run.status !== 'completed');
      if (active) return { mode: 'existing', run_id: active.id };
      console.log(`${identity} required Python matrix never started; use exact-head dispatch`);
      latest = null;
    }
    if (latest) {
      // A queued/in-progress attempt or a completed post-seal evaluation must
      // settle through the ordinary checks path, not create a rerun loop.
      if (latest.status !== 'completed') return { mode: 'existing', run_id: latest.id };
      if (latest.conclusion === 'action_required') return { mode: 'failed',
        run_id: latest.id, status: 'action_required', reason: 'Gate requires workflow security review; no request sent' };
      // An older run's rerun attempt keeps its lower ID; rerunning the newer
      // run would cancel it in a cancel-in-progress concurrency group.
      const active = exact.find(run => run.status !== 'completed');
      if (active) return { mode: 'existing', run_id: active.id };
      const attempt = Number(latest.run_attempt || 1);
      const cancelled = Boolean(sealedAt) && latest.conclusion === 'cancelled';
      const bound = cancelled ? CANCELLED_GATE_MAX_ATTEMPT : PASSING_GATE_MAX_ATTEMPT;
      const startupFailure = latest.conclusion === 'startup_failure';
      const drainable = startupFailure ? 0 : Math.max(0, bound - attempt);
      console.log(`${identity} gate run=${latest.id} conclusion=${latest.conclusion} `
        + `attempt=${attempt}/${bound} drainable=${drainable}`);
      // The same head cannot clear this Gate any more: a startup_failure has no
      // resolver job to prove freshness, and the rerun ceiling forbids another
      // attempt. Ask Maint 68 for a base refresh; its new head resets the count.
      const baseRefresh = why => {
        const reason = `${why} (attempt ${attempt}/${PASSING_GATE_MAX_ATTEMPT}); drainable=0 on this head — base refresh required`;
        console.log(`${identity} ${reason}`);
        return { mode: 'failed', status: GATE_BASE_REFRESH_STATUS, run_id: latest.id,
          attempt, max_attempt: PASSING_GATE_MAX_ATTEMPT, drainable: 0, reason };
      };
      if (startupFailure) return baseRefresh('Gate ended startup_failure');
      if (cancelled) {
        // A superseded event (e.g. a label in a cancel-in-progress group)
        // cancels its resolver before it reads the PR, so its freshness is
        // never provable. It evaluated nothing: a full rerun is its only
        // drain. An older success is never accepted in its place.
        if (!(attempt < CANCELLED_GATE_MAX_ATTEMPT)) {
          const reason = `cancelled Gate rerun exhausted (${attempt}/${CANCELLED_GATE_MAX_ATTEMPT}); drainable=0 — needs a new head event or owner rerun`;
          console.log(`${identity} ${reason}`);
          return { mode: 'failed', status: 'cancelled', run_id: latest.id, reason };
        }
        console.log(`${identity} gate cancelled run=${latest.id} attempt=${attempt}; drainable by rerun`);
      } else if (sealedAt) {
        const evaluated = await gateRunEvaluatesSeal({ owner, repo, run: latest, sealedAt, withRetry });
        if (evaluated === true) return { mode: 'existing', run_id: latest.id };
        if (!(attempt < PASSING_GATE_MAX_ATTEMPT)) return baseRefresh('Gate rerun ceiling reached');
        if (evaluated === null) return { mode: 'failed', status: 'unknown',
          run_id: latest.id, reason: 'Gate resolver freshness unproven; no request sent' };
      } else if (!(attempt < PASSING_GATE_MAX_ATTEMPT)) {
        return baseRefresh('Gate rerun ceiling reached');
      }
      try {
        // Full reruns must execute the resolver again; failed-jobs reruns cache
        // its successful pre-seal output and cannot observe the current seal.
        const response = await withRetry(client => client.rest.actions.reRunWorkflow({
          owner, repo, run_id: latest.id,
        }));
        console.log(`${identity} gate rerun run=${latest.id}`);
        return { mode: 'rerun', status: response.status, run_id: latest.id };
      } catch (error) {
        const status = Number(error?.status || error?.response?.status);
        const reason = error?.response?.data?.message || error.message || '';
        // Permission/rate-limit failures are not evidence of a refused rerun.
        if (status !== 422 && !(status === 403 && /cannot be retried/i.test(reason))) throw error;
        refusal = { blocked: 'rerun-refused', rerun_status: status, rerun_reason: reason };
        console.log(`${identity} blocked(rerun-refused)`);
      }
    }
    // No PR-event run exists, or GitHub refused to retry it. A dispatch provides
    // canary evidence only: it skips PR-only jobs and cannot waive merge checks.
    // Debounce using the same seal boundary, including queued runs.
    if (sealedAt || missingPython) {
      const { data: fallback } = await withRetry(client => client.rest.actions.listWorkflowRuns({
        ...query, event: 'workflow_dispatch',
      }));
      const existing = fallback?.workflow_runs?.find(run => run.id
        && run.event === 'workflow_dispatch' && run.head_sha === pr.head.sha
        && run.head_branch === pr.head.ref
        && (run.status !== 'completed' || !sealedAt || gateEvaluatesSeal(run, sealedAt)));
      if (existing) {
        if (refusal.blocked) console.log(`${identity} gate rerun refused; dispatched run=${existing.id} (existing)`);
        return receipt({ mode: 'existing', run_id: existing.id });
      }
    }
    console.log(`${identity} gate dispatch fallback`);
    const requestedAt = Date.now();
    const response = await withRetry((client) => client.rest.actions.createWorkflowDispatch({
      owner,
      repo,
      workflow_id: 'pr-00-gate.yml',
      ref: pr.head.ref,
      inputs: { pr_number: String(pr.number) },
    }));
    // Dispatch normally returns 204, without a run ID. Poll once, binding the
    // receipt to this branch, exact head, event and request time. Never claim
    // that a label or an older run is proof that this request started Gate.
    const { data: dispatched } = await withRetry((client) => client.rest.actions.listWorkflowRuns({
      ...query, event: 'workflow_dispatch',
    }));
    const run = dispatched?.workflow_runs?.filter((row) => row.id
      && row.event === 'workflow_dispatch' && row.head_branch === pr.head.ref
      && row.head_sha === pr.head.sha
      && Date.parse(row.created_at) >= Math.floor(requestedAt / 1000) * 1000)
      .sort((a, b) => Number(b.id) - Number(a.id))[0];
    if (!run) {
      const reason = 'Gate run not observed after dispatch; retry next Maint 71 run';
      console.log(`${identity} gate request failed: ${response.status} ${reason}`);
      return receipt({ mode: 'dispatch', status: response.status, run_id: null, reason });
    }
    console.log(`${identity} gate requested run=${run.id}`);
    if (refusal.blocked) console.log(`${identity} gate rerun refused; dispatched run=${run.id}`);
    return receipt({ mode: 'dispatch', status: response.status, run_id: run.id });
  } catch (error) {
    rethrowPrimaryRateLimit(error);
    const status = error?.status || error?.response?.status || 'unknown';
    const reason = error?.response?.data?.message || error.message || 'Gate request failed';
    console.log(`${identity} gate request failed: ${status} ${reason}`);
    return receipt({ mode: 'failed', status, reason });
  }
}

// Maint 71 and Maint 68 share the stable-writer mutex. Claim before dispatch:
// ambiguous/unobserved dispatches retain their claim for at most CLAIM_EXPIRY.
async function requestForcedSealRestage({ owner, repo, pr, withRetry, context }) {
  const identity = `seal: ${owner}/${repo}#${pr.number}`;
  const { parseDeliveryRecord } = require('../sync_pr_lease_contract');
  const { data: current } = await withRetry(client => client.rest.pulls.get({
    owner, repo, pull_number: pr.number,
  }));
  if (current.state !== 'open' || current.head?.sha !== pr.head.sha) {
    return { state: 'head-changed' };
  }
  const { data: writer } = await withRetry(client => client.rest.users.getAuthenticated());
  if (!writer?.login) throw new Error('Forced restage writer identity is unknown');
  const record = parseDeliveryRecord(current.body || '');
  if (!record?.source_commit || !record?.plan_id) throw new Error('Forced restage requires a bound delivery record');
  const phase = pr.head.ref === 'sync/workflows-candidate' ? 'canary'
    : pr.head.ref === 'sync/workflows-delivery' ? 'promote' : null;
  if (!phase) throw new Error('Forced restage requires a stable delivery branch');
  const history = [];
  for (let page = 1; ; page++) {
    const { data: comments } = await withRetry(client => client.rest.issues.listComments({
      owner, repo, issue_number: pr.number, per_page: 100, page,
    }));
    if (!Array.isArray(comments)) throw new Error('Forced restage history unreadable');
    history.push(...comments);
    if (comments.length < 100) break;
    if (page === 20) throw new Error('Forced restage history truncated');
  }
  const prefix = `<!-- maint71-forced-restage:${owner}/${repo}:`;
  const trustedWriters = new Set(String(
    process.env.TRUSTED_REVIEW_RESOLUTION_ACTORS || 'stranske,stranske-automation-bot',
  ).split(',').map(login => login.trim()).filter(Boolean));
  trustedWriters.add(writer.login);
  const claims = [];
  for (const row of history) {
    if (!trustedWriters.has(row.user?.login) || !String(row.body || '').includes(prefix)) continue;
    const match = row.body.match(/\nClaim:[ \t]*(.*)/);
    // Resolve old head-only markers from commit provenance below. Trusted
    // writers share the budget across credential rotation.
    let claim;
    try {
      claim = match ? JSON.parse(match[1])
        : { head_sha: row.body.split(prefix)[1].split(' ')[0], legacy: true };
      if (!claim || typeof claim !== 'object' || Array.isArray(claim)
          || (claim.id !== undefined && typeof claim.id !== 'string')) throw new Error('invalid claim object');
    } catch {
      console.log(`${identity} warning: malformed forced restage claim skipped`);
      continue;
    }
    claims.push({ ...claim, writer: row.user.login, created_at: row.created_at });
  }
  for (const claim of claims.filter(row => row.legacy)) {
    const { data: oldCommit } = await withRetry(client => client.rest.repos.getCommit({
      owner, repo, ref: claim.head_sha,
    }));
    const message = oldCommit?.commit?.message || '';
    claim.plan_id = message.match(/^Consumer-sync plan ID: (.+)$/m)?.[1];
    claim.source_commit = message.match(/^Source commit: ([a-f0-9]{40})$/m)?.[1];
    if (!claim.plan_id || !claim.source_commit) throw new Error('Legacy forced restage plan binding unknown');
  }
  const scopedClaims = claims.filter(claim => claim.plan_id === record.plan_id
    && claim.source_commit === record.source_commit);
  if (scopedClaims.length >= MAX_FORCED_RESTAGES) {
    console.log(`${identity} forced restage exhausted (${scopedClaims.length}/${MAX_FORCED_RESTAGES}); drainable=0 — needs owner or a new plan`);
    return { state: 'exhausted', attempts: scopedClaims.length, max: MAX_FORCED_RESTAGES };
  }
  const previous = scopedClaims.filter(claim => claim.head_sha === pr.head.sha).at(-1);
  const query = { owner: context.repo.owner, repo: context.repo.repo,
    workflow_id: 'maint-68-sync-consumer-repos.yml' };
  if (previous) {
    const receiptPrefix = `<!-- maint71-restage-receipt:${previous.id} -->\n`;
    const receiptRow = previous.id && history.find(row => row.user?.login === previous.writer && row.body?.startsWith(receiptPrefix));
    let receipt = null;
    if (receiptRow) {
      try {
        receipt = JSON.parse(receiptRow.body.slice(receiptPrefix.length));
      } catch {
        console.log(`${identity} warning: malformed forced restage receipt skipped`);
      }
    }
    // Claims with no observed run (including ambiguous 5xx dispatches) expire
    // from the request timestamp. Legacy claims use the comment's creation time.
    const now = Date.now();
    const claimedAt = previous.id ? Number(previous.id.split(':')[1]) : Date.parse(previous.created_at);
    const age = Number.isFinite(claimedAt) ? Math.max(0, now - claimedAt) : null;
    let remaining = age === null ? null : Math.max(0, CLAIM_EXPIRY - age);
    let stale = receipt?.state === 'dispatch-failed' || remaining === 0;
    if (receipt?.run_id) {
      const { data: run } = await withRetry(client => client.rest.actions.getWorkflowRun({
        owner: query.owner, repo: query.repo, run_id: receipt.run_id,
      }));
      const finished = Date.parse(run.updated_at);
      remaining = run.status === 'completed' && Number.isFinite(finished)
        ? Math.max(0, CLAIM_EXPIRY - (now - finished)) : null;
      stale = remaining === 0;
    }
    if (!stale) {
      const expiresIn = remaining === null ? 'unknown (awaiting run completion or timestamp)' : `${remaining}ms`;
      console.log(`${identity} forced restage already requested ${age === null ? 'unknown age' : `${age}ms`}; expires in ${expiresIn}`);
      return { state: 'already-requested' };
    }
    console.log(`${identity} claim stale, head unchanged; retrying (${scopedClaims.length + 1}/${MAX_FORCED_RESTAGES})`);
  }
  const inputs = { repos: `${owner}/${repo}`, phase, force: 'true', dry_run: 'false',
    scope_head_sha: record.source_commit, delivery_scope: 'full' };
  const { data: commit } = await withRetry(client => client.rest.repos.getCommit({
    owner, repo, ref: pr.head.sha,
  }));
  if (commit?.commit?.verification?.verified !== true
      || commit.commit.verification.reason !== 'valid') {
    throw new Error('Forced restage requires a verified generated head');
  }
  const message = commit.commit.message || '';
  if (/^Plan scope: source-delta$/m.test(message)) {
    const base = message.match(/^Scope base SHA: ([a-f0-9]{40})$/m)?.[1];
    if (!base) throw new Error('Forced restage source-delta base is missing');
    inputs.delivery_scope = 'source-delta';
    inputs.scope_base_sha = base;
  }
  if (phase === 'promote') {
    const { parsePromotionEvidenceFromCommitMessage } = require('./sync_pr_merge_contract');
    const evidence = parsePromotionEvidenceFromCommitMessage(commit?.commit?.message);
    if (!commit?.commit?.verification?.verified || !evidence) {
      throw new Error('Forced promotion restage requires verified head canary evidence');
    }
    inputs.canary_evidence_json = JSON.stringify(evidence);
    inputs.delivery_scope = 'auto';
  }
  const requestedAt = Date.now();
  const claim = { id: `${pr.head.sha}:${requestedAt}:${scopedClaims.length + 1}`,
    head_sha: pr.head.sha, plan_id: record.plan_id, source_commit: record.source_commit };
  const marker = `${prefix}${pr.head.sha} -->`;
  const writeReceipt = receipt => withRetry(client => client.rest.issues.createComment({
    owner, repo, issue_number: pr.number,
    body: `<!-- maint71-restage-receipt:${claim.id} -->\n${JSON.stringify(receipt)}`,
  }), { maxRetries: 0 });
  await withRetry(client => client.rest.issues.createComment({ owner, repo, issue_number: pr.number,
    body: `${marker}\nClaim: ${JSON.stringify(claim)}`,
  }), { maxRetries: 0 });
  // Never retry non-idempotent dispatch automatically. Only definitive API
  // rejections release the head for a later bounded attempt.
  try {
    await withRetry(client => client.rest.actions.createWorkflowDispatch({ ...query,
      ref: context.payload.repository?.default_branch || 'main', inputs,
    }), { maxRetries: 0 });
  } catch (error) {
    const status = error?.status || error?.response?.status;
    if ([400, 401, 403, 404, 422].includes(status)) await writeReceipt({ state: 'dispatch-failed', status });
    throw error;
  }
  const { data } = await withRetry(client => client.rest.actions.listWorkflowRuns({
    ...query, event: 'workflow_dispatch', per_page: 100,
  }));
  const run = data?.workflow_runs?.filter(row => row.id && row.event === 'workflow_dispatch'
    && row.head_branch === (context.payload.repository?.default_branch || 'main')
    && Date.parse(row.created_at) >= Math.floor(requestedAt / 1000) * 1000
    && String(row.display_title || '').includes(phase === 'canary'
      ? `candidates=${owner}/${repo} ` : ` ${record.plan_id} ${record.source_commit}`))
    .sort((a, b) => Number(b.id) - Number(a.id))[0];
  await writeReceipt({ state: 'dispatched', run_id: run?.id || null });
  console.log(`${identity} rerun refused; forced restage requested run=${run?.id || 'unknown'}`);
  return { state: 'requested', run_id: run?.id || null, head_sha: pr.head.sha };
}

async function requestSealedGate(args) {
  const result = await evaluateSealedGate(args);
  if (result.blocked === 'rerun-refused' && args.context) {
    try {
      result.forced_restage = await requestForcedSealRestage(args);
    } catch (error) {
      result.forced_restage = { state: 'failed', reason: error.message };
      console.log(`seal: ${args.owner}/${args.repo}#${args.pr.number} forced restage failed: ${error.message}`);
    }
  } else if (result.status === GATE_BASE_REFRESH_STATUS && args.context) {
    try {
      result.forced_restage = await requestForcedSealRestage(args);
    } catch (error) {
      result.forced_restage = { state: 'failed', reason: error.message };
      console.log(`seal: ${args.owner}/${args.repo}#${args.pr.number} forced restage failed: ${error.message}`);
    }
  }
  return result;
}

// A strict base refresh was requested for this exact head and the head is
// still behind. Sealing it again re-runs a Gate that cannot make the merge
// result current; only Maint 68's new head can drain it.
function baseRefreshPendingOnHead({ pr, record, requiredContexts, willMerge }) {
  const { requiresStrictGateBranchUpdate } = require('./sync_pr_merge_contract');
  const head = pr?.head?.sha;
  return Boolean(head && record?.review_evidence?.[BASE_REFRESH_HEAD_EVIDENCE] === head
    && requiresStrictGateBranchUpdate({ pr, requiredContexts, willMerge }));
}

// The refresh request row for a stable delivery, with promotion evidence on a
// promoted branch. A promoted head without valid signed evidence cannot be
// replayed by Maint 68 and reports that instead.
async function stableBaseRefreshResult({ owner, repo, pr, metadata, deliveryContext, withRetry, extra = {} }) {
  const { parsePromotionEvidenceFromCommitMessage } = require('./sync_pr_merge_contract');
  let promotionEvidence = null;
  if (metadata?.sync_phase === 'promote') {
    const { data: signedHead } = await withRetry((client) => client.rest.repos.getCommit({
      owner, repo, ref: pr.head.sha,
    }));
    const verification = signedHead?.commit?.verification || {};
    promotionEvidence = parsePromotionEvidenceFromCommitMessage(signedHead?.commit?.message || '');
    if (verification.verified !== true || verification.reason !== 'valid' || !promotionEvidence) {
      return {
        ...deliveryContext,
        delivery_disposition: 'awaiting-promotion-evidence',
        blocker_owner: 'maint-68',
        next_command: 'rerun-phase-promote-from-original-evidence-artifact',
        status: 'delivery_promotion_evidence_missing',
      };
    }
  }
  return {
    ...deliveryContext,
    delivery_disposition: 'awaiting-base-refresh',
    blocker_owner: 'maint-68',
    next_command: metadata?.sync_phase === 'canary'
      ? 'dispatch-maint-68-phase-canary-no-filter'
      : 'rerun-maint-68-phase-promote-with-same-evidence',
    promotion_evidence: promotionEvidence,
    status: 'stable_base_refresh_required',
    ...extra,
  };
}

// One integration-only pass over a staging/reviewing delivery. A head that is
// still waiting for its requested base refresh is reported again instead of
// being resealed, so the Gate is not re-run on an unchanged head.
async function integrationStagingPass({ owner, repo, pr, record, metadata, deliveryContext,
  requiredContexts, willMerge, withRetry, prepare }) {
  if (baseRefreshPendingOnHead({ pr, record, requiredContexts, willMerge })) {
    console.log(`seal: ${owner}/${repo}#${pr.number} base refresh pending on unchanged head `
      + `${pr.head.sha}; not resealing`);
    return { result: await stableBaseRefreshResult({ owner, repo, pr, metadata, deliveryContext,
      withRetry, extra: { refresh_reason: 'strict_base_behind_unchanged_head' } }) };
  }
  return { sealed: await prepare() };
}

// This prepares the exact delivery for consumer CI; it is not a PASS or merge.
// Shared source review is not repeated on each generated copy.
async function prepareIntegrationDelivery({ pr, record, hold, seal, dryRun = false }) {
  const { parseDeliveryRecord } = require('../sync_pr_lease_contract.js');
  if (!['staging', 'reviewing'].includes(record?.delivery_state)
      || !/^[0-9a-f]{40}$/i.test(record?.source_commit || '')) {
    throw new Error('Integration delivery requires a bound source and staging record');
  }
  if (dryRun) return { body: pr.body, dryRun: true };
  const current = await hold();
  const fresh = parseDeliveryRecord(current?.body || '');
  if (current?.state !== 'open' || current.draft || current.auto_merge
      || current?.head?.sha !== pr.head.sha
      || fresh?.head_observed_sha !== pr.head.sha
      || fresh?.plan_id !== record.plan_id || fresh?.generation !== record.generation
      || fresh?.source_commit !== record.source_commit
      || fresh?.delivery_state !== record.delivery_state) {
    throw new Error('Delivery changed before integration checks');
  }
  return seal({ pr: current,
    record: { ...fresh, review_started_at: new Date().toISOString() },
    settlement: { ready: true, reason: 'integration_checks_required', responded: [], unavailable: [] } });
}

function reviewRequestMarker({ planId, generation, headSha, reviewerId }) {
  return `<!-- maint71-review-request:v1 ${JSON.stringify({
    plan_id: planId, generation, head_sha: headSha, reviewer: reviewerId,
  })} -->`;
}

// Only Maint 71 may request review on a generated delivery. Reconcile the
// exact-head marker before posting so a successful POST followed by a failed
// body update does not create a second request on the next pass.
async function ensureExactHeadReviewRequest({
  owner, repo, pr, record, reviewerProfiles, withRetry, dryRunMode = false,
  allowUnready = false,
}) {
  const profile = reviewerProfiles.find((item) =>
    String(item?.request_comment || '').trim());
  if (!profile) throw new Error('No configured generated-delivery review request');
  const { parseDeliveryRecord } = require('../sync_pr_lease_contract.js');
  const { data: writer } = await withRetry((client) => client.rest.users.getAuthenticated());
  const writerLogin = String(writer?.login || '').trim();
  if (!writerLogin || writerLogin === 'github-actions[bot]') {
    throw new Error('Review-request writer identity is unavailable or shared');
  }
  async function readRequestState() {
    const { data: fresh } = await withRetry((client) => client.rest.pulls.get({
      owner, repo, pull_number: pr.number,
    }));
    const freshRecord = parseDeliveryRecord(fresh?.body || '');
    if (
      fresh?.state !== 'open' || (!allowUnready && (fresh?.draft || fresh?.auto_merge))
      || fresh?.head?.sha !== pr.head.sha
      || freshRecord?.plan_id !== record.plan_id
      || freshRecord?.generation !== record.generation
      || freshRecord?.delivery_state !== record.delivery_state
      || freshRecord?.head_observed_sha !== pr.head.sha
    ) {
      throw new Error('Generated delivery changed before exact-head review request');
    }
    return fresh;
  }
  await readRequestState();
  const marker = reviewRequestMarker({
    planId: record.plan_id,
    generation: record.generation,
    headSha: pr.head.sha,
    reviewerId: profile.id,
  });
  for (let page = 1; page <= 20; page++) {
    const { data: comments } = await withRetry((client) =>
      client.rest.issues.listComments({
        owner, repo, issue_number: pr.number, per_page: 100, page,
      }));
    if (!Array.isArray(comments)) throw new Error('Incomplete review-request comments');
    const existing = comments.find((comment) =>
      comment?.user?.login === writerLogin
      && String(comment?.body || '').includes(marker)
      && String(comment?.body || '').split('\n')[0].trim() === profile.request_comment.trim());
    if (existing) {
      if (!existing.id || !Number.isFinite(Date.parse(existing.created_at || ''))) {
        throw new Error('Existing review request lacks durable identity or time');
      }
      const current = await readRequestState();
      return { id: existing.id, requestedAt: existing.created_at, reused: true,
        body: current.body, draft: Boolean(current.draft), autoMerge: Boolean(current.auto_merge) };
    }
    if (comments.length < 100) break;
    if (page === 20) throw new Error('Review-request comment inventory truncated');
  }
  if (dryRunMode) return null;
  const body = [
    String(profile.request_comment).trim(),
    `Maint 71 requests review of exact generated head ${pr.head.sha} for plan ${record.plan_id}.`,
    marker,
  ].join('\n\n');
  // Do not blindly retry an ambiguous POST. A later run reconciles its marker.
  const { data: posted } = await withRetry((client) =>
    client.rest.issues.createComment({
      owner, repo, issue_number: pr.number, body,
    }), { maxRetries: 0 });
  if (!posted?.id || !Number.isFinite(Date.parse(posted.created_at || ''))) {
    throw new Error('Review request posted without durable identity or time');
  }
  const current = await readRequestState();
  return { id: posted.id, requestedAt: posted.created_at, reused: false,
    body: current.body, draft: Boolean(current.draft), autoMerge: Boolean(current.auto_merge) };
}

const REASSESSMENT_SCHEMA = 'maint71-review-reassessment/v1';
const REASSESSMENT_FIELDS = [
  'schema', 'repository', 'pr', 'head_sha', 'thread_id', 'plan_id',
  'generation', 'source_commit', 'originating_reviewer',
];

function parseReviewReassessmentRequest(raw = '') {
  if (typeof raw !== 'string' || !raw.trim() || raw.length > 4096) {
    throw new Error('One bounded reviewer reassessment JSON object is required');
  }
  let request;
  try { request = JSON.parse(raw); } catch (_) {
    throw new Error('Reviewer reassessment input is not valid JSON');
  }
  const outdated = request?.request_stage === 'outdated-reassessment';
  const expectedFields = outdated
    ? [...REASSESSMENT_FIELDS, 'source_fix_pr', 'finding_sha256']
    : REASSESSMENT_FIELDS;
  if (!request || typeof request !== 'object' || Array.isArray(request)
    || Object.keys(request).filter((field) => field !== 'request_stage').sort().join(',')
      !== [...expectedFields].sort().join(',')) {
    throw new Error('Reviewer reassessment input has missing or extra fields');
  }
  if (request.schema !== REASSESSMENT_SCHEMA
    || !/^stranske\/[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(request.repository)
    || !Number.isSafeInteger(request.pr) || request.pr <= 0
    || !/^[0-9a-f]{40}$/.test(request.head_sha)
    || !/^PRRT_[A-Za-z0-9_-]+$/.test(request.thread_id)
    || typeof request.plan_id !== 'string' || !request.plan_id.trim()
    || typeof request.generation !== 'string' || !request.generation.trim()
    || !/^[0-9a-f]{40}$/.test(request.source_commit)
    || typeof request.originating_reviewer !== 'string'
    || !/^[a-z][a-z0-9-]*$/.test(request.originating_reviewer)
    || (request.request_stage !== undefined
      && !['disposition', 'retry', 'conversation-disposition', 'outdated-reassessment'].includes(request.request_stage))
    || (outdated && (!Number.isSafeInteger(request.source_fix_pr) || request.source_fix_pr <= 0
      || !/^[0-9a-f]{64}$/.test(request.finding_sha256)))) {
    throw new Error('Reviewer reassessment input has invalid identity fields');
  }
  return request;
}

function reviewReassessmentMarker(request) {
  const canonical = Object.fromEntries(
    REASSESSMENT_FIELDS.map((field) => [field, request[field]]),
  );
  const kind = request.request_stage === 'retry' ? 'retry'
    : request.request_stage === 'disposition' ? 'disposition'
      : request.request_stage === 'conversation-disposition' ? 'conversation-disposition'
        : 'reassessment';
  return `<!-- maint71-review-${kind}:v1 ${JSON.stringify(canonical)} -->`;
}

function nativeConversationBinding(request, inlineRequest, origin, protocol = 'maint71-native-conversation-disposition/v1') {
  const requestId = String(inlineRequest?.fullDatabaseId || inlineRequest?.id || '');
  const requestUrl = String(inlineRequest?.html_url || inlineRequest?.url || '');
  const originId = String(origin?.fullDatabaseId || origin?.id || '');
  if (!/^[1-9][0-9]*$/.test(requestId) || !/^https:\/\/github\.com\//.test(requestUrl)
    || !/^[1-9][0-9]*$/.test(originId)) throw new Error('Native conversation disposition requires durable inline request and finding identities');
  if (!['maint71-native-conversation-disposition/v1', 'maint71-native-conversation-disposition/v2'].includes(protocol)) {
    throw new Error('Native conversation disposition has an unsupported protocol');
  }
  return { protocol, repository: request.repository, pr: request.pr,
    head_sha: request.head_sha, thread_id: request.thread_id, plan_id: request.plan_id, generation: request.generation,
    source_commit: request.source_commit, originating_reviewer: request.originating_reviewer, inline_request_id: requestId,
    inline_request_url: requestUrl, finding_id: originId, finding_sha256: require('crypto').createHash('sha256').update(String(origin?.body || '')).digest('hex') };
}
function nativeConversationMarker(binding) {
  const protocol = binding?.protocol === 'maint71-native-conversation-disposition/v2' ? 'v2' : 'v1';
  return `<!-- maint71-native-conversation-disposition:${protocol} ${require('crypto').createHash('sha256').update(JSON.stringify(binding)).digest('hex')} -->`;
}

function hasSubsequentExactHeadReviewerAnswer(thread, request, profiles, requestCreatedAt,
  reviewerProfileForLogin) {
  const requestedAt = Date.parse(requestCreatedAt || '');
  if (!Number.isFinite(requestedAt) || thread?.comments?.pageInfo?.hasNextPage
    || !Array.isArray(thread?.comments?.nodes)) return false;
  return thread.comments.nodes.some((item) =>
    reviewerProfileForLogin(item?.author?.login, profiles) === request.originating_reviewer
    && item?.commit?.oid === request.head_sha
    && Date.parse(item?.createdAt || '') > requestedAt
    && ((/^\s*(?:\*\*)?ACCEPT\b/i.test(String(item?.body || ''))
      && String(item?.body || '').includes(`<!-- sync-review-accepted:${request.head_sha} -->`))
      || /^\s*(?:\*\*)?REJECT\b/i.test(String(item?.body || ''))));
}

function isSafeDeliveredTargetPath(targetPath) {
  if (typeof targetPath !== 'string' || !targetPath || targetPath.startsWith('/') || targetPath.endsWith('/')) {
    return false;
  }
  if (targetPath.includes('\\') || targetPath.includes('\0')) return false;
  return targetPath.split('/').every((part) => Boolean(part) && part !== '.' && part !== '..');
}

function loadDefaultManifestSourceEntries() {
  const fs = require('fs');
  const path = require('path');
  const { parseManifestSyncedSourceEntries } = require('./sync_pr_merge_contract.js');
  try {
    const manifestPath = path.join(__dirname, '..', '..', 'sync-manifest.yml');
    return parseManifestSyncedSourceEntries(fs.readFileSync(manifestPath, 'utf8'));
  } catch (_) {
    return new Map();
  }
}

async function compareWorkflowsSourceCommits({ withRetry, base, head }) {
  const source = { owner: 'stranske', repo: 'Workflows' };
  const { data } = await withRetry((client) => (
    typeof client.rest.repos.compareCommitsWithBasehead === 'function'
      ? client.rest.repos.compareCommitsWithBasehead({ ...source, basehead: `${base}...${head}` })
      : client.rest.repos.compareCommits({ ...source, base, head })
  ));
  return data;
}

async function isWorkflowsCommitAtOrBefore({ withRetry, commitSha, sourceCommit }) {
  if (!/^[0-9a-f]{40}$/.test(commitSha || '') || !/^[0-9a-f]{40}$/.test(sourceCommit || '')) {
    return false;
  }
  if (commitSha === sourceCommit) return true;
  let comparison;
  try {
    comparison = await compareWorkflowsSourceCommits({ withRetry, base: commitSha, head: sourceCommit });
  } catch (error) {
    if ((error?.status || error?.response?.status) === 404) return false;
    throw error;
  }
  return ['ahead', 'identical'].includes(String(comparison?.status || ''))
    && !(Number(comparison?.behind_by) > 0);
}

async function readContentBlobSha({ withRetry, owner, repo, path: filePath, ref, allowNotFound = false }) {
  try {
    const { data } = await withRetry((client) => client.rest.repos.getContent({
      owner, repo, path: filePath, ref,
    }));
    return data?.type === 'file' && data.path === filePath && /^[0-9a-f]{40}$/.test(data.sha) ? data.sha : null;
  } catch (error) {
    if (allowNotFound && (error?.status || error?.response?.status) === 404) return null;
    throw error;
  }
}

async function resolveOutdatedSourceTemplate({ targetPath, sourceCommit, withRetry, manifestEntries }) {
  if (!isSafeDeliveredTargetPath(targetPath)) return null;
  const source = { owner: 'stranske', repo: 'Workflows' };
  const templatePath = `templates/consumer-repo/${targetPath}`;
  const templateBlob = await readContentBlobSha({
    withRetry, ...source, path: templatePath, ref: sourceCommit, allowNotFound: true,
  });
  if (templateBlob) return { sourcePath: templatePath, blobSha: templateBlob };
  // Root-owned manifest entries (including root-owned files like docs/contracts/*
  // and root-owned directories like .github/actions/agent-run-base/ and scripts/runner_lib/)
  // have no templates/consumer-repo/ copy; fall back only to a manifest-declared source.
  const { resolveManifestSyncedSource } = require('./sync_pr_merge_contract.js');
  const entries = manifestEntries || loadDefaultManifestSourceEntries();
  const manifestSource = resolveManifestSyncedSource(targetPath, entries);
  if (!manifestSource || manifestSource.sourcePath === templatePath) return null;
  const rootBlob = await readContentBlobSha({
    withRetry, ...source, path: manifestSource.sourcePath, ref: sourceCommit, allowNotFound: true,
  });
  return rootBlob ? { sourcePath: manifestSource.sourcePath, blobSha: rootBlob } : null;
}

function findBoundReassessmentRequest(comments, marker, trustedWriters) {
  let found = null;
  for (const comment of comments || []) {
    if (trustedWriters.has(comment?.author?.login)
      && String(comment?.body || '').includes(marker)) {
      if (found) throw new Error('Duplicate bound reviewer reassessment requests exist');
      found = {
        id: comment.fullDatabaseId ?? comment.id,
        created_at: comment.createdAt || comment.updatedAt || '',
        html_url: comment.url || '',
        user: comment.author,
      };
    }
  }
  return found;
}

async function findSourceFixPrForOutdatedThread({ targetPath, sourceCommit, withRetry, manifestEntries }) {
  const resolvedSource = await resolveOutdatedSourceTemplate({
    targetPath, sourceCommit, withRetry, manifestEntries,
  });
  if (!resolvedSource) return null;
  const { sourcePath } = resolvedSource;
  const source = { owner: 'stranske', repo: 'Workflows' };
  const checkedPrNumbers = new Set();
  for (let page = 1; page <= 5; page += 1) {
    const { data: commits } = await withRetry((client) => client.rest.repos.listCommits({
      ...source, sha: sourceCommit, path: sourcePath, per_page: 100, page,
    }));
    if (!Array.isArray(commits) || commits.length === 0) break;
    for (const entry of commits) {
      if (!/^[0-9a-f]{40}$/.test(entry?.sha || '')) continue;
      const prs = await withRetry((client) => client.paginate(
        client.rest.repos.listPullRequestsAssociatedWithCommit,
        { ...source, commit_sha: entry.sha, per_page: 100 },
      ));
      const candidates = (Array.isArray(prs) ? prs : [])
        .filter((pr) => pr?.state === 'closed' && Boolean(pr.merged_at)
          && pr.base?.ref === 'main'
          && pr.base?.repo?.full_name === 'stranske/Workflows'
          && Number.isSafeInteger(pr.number) && pr.number > 0
          && !checkedPrNumbers.has(pr.number)
          && /^[0-9a-f]{40}$/.test(pr.merge_commit_sha || ''))
        .sort((a, b) => Date.parse(b.merged_at) - Date.parse(a.merged_at));
      for (const candidate of candidates) {
        checkedPrNumbers.add(candidate.number);
        if (!await isWorkflowsCommitAtOrBefore({
          withRetry, commitSha: candidate.merge_commit_sha, sourceCommit,
        })) continue;
        const files = await withRetry((client) => client.paginate(client.rest.pulls.listFiles, {
          ...source, pull_number: candidate.number, per_page: 100,
        }));
        if (Array.isArray(files) && files.some((file) =>
          file.filename === sourcePath && ['added', 'modified'].includes(file.status))) {
          return { sourcePath, sourceFixPr: candidate.number };
        }
      }
    }
    if (commits.length < 100) break;
  }
  return null;
}

async function requireOutdatedReassessmentEvidence({ request, current, owner, repo, withRetry, manifestEntries }) {
  const branch = current.pr.base?.ref;
  if (!branch) throw new Error('Outdated reassessment requires a known consumer base branch');
  const targetPath = current.thread.path;
  const originalCommit = current.thread.comments.nodes[0].originalCommit?.oid;
  if (!isSafeDeliveredTargetPath(targetPath)
    || !/^[0-9a-f]{40}$/.test(originalCommit || '') || originalCommit === request.head_sha) {
    throw new Error('Outdated reassessment requires a mapped delivered finding and original commit');
  }
  const resolvedSource = await resolveOutdatedSourceTemplate({
    targetPath, sourceCommit: request.source_commit, withRetry, manifestEntries,
  });
  if (!resolvedSource) {
    throw new Error('Outdated reassessment requires an existing Workflows template at source commit');
  }
  const { sourcePath } = resolvedSource;
  const source = { owner: 'stranske', repo: 'Workflows' };
  const { data: sourcePr } = await withRetry((client) => client.rest.pulls.get({
    ...source, pull_number: request.source_fix_pr,
  }));
  if (sourcePr?.number !== request.source_fix_pr || sourcePr?.merged !== true
    || sourcePr?.state !== 'closed' || sourcePr.base?.ref !== 'main'
    || sourcePr.base?.repo?.full_name !== 'stranske/Workflows'
    || !await isWorkflowsCommitAtOrBefore({
      withRetry, commitSha: sourcePr.merge_commit_sha, sourceCommit: request.source_commit,
    })) {
    throw new Error('Outdated reassessment requires the exact merged Workflows source PR');
  }
  const files = await withRetry((client) => client.paginate(client.rest.pulls.listFiles, {
    ...source, pull_number: request.source_fix_pr, per_page: 100,
  }));
  if (!Array.isArray(files) || !files.some((file) =>
    file.filename === sourcePath && ['added', 'modified'].includes(file.status))) {
    throw new Error('Outdated reassessment source PR did not change the finding template');
  }
  const blob = async (args) => {
    const { data } = await withRetry((client) => client.rest.repos.getContent(args));
    return data?.type === 'file' && data.path === args.path && /^[0-9a-f]{40}$/.test(data.sha) ? data.sha : null;
  };
  const [corrected, delivered, original] = await Promise.all([
    blob({ ...source, path: sourcePath, ref: request.source_commit }),
    blob({ owner, repo, path: targetPath, ref: request.head_sha }),
    blob({ owner, repo, path: targetPath, ref: originalCommit }),
  ]);
  if (!corrected || corrected !== delivered || !original || original === delivered) {
    throw new Error('Outdated reassessment correction is absent from the exact generated head');
  }
  const gate = await repositoryConversationGate({
    connection: current.connection, owner, repo, branch, read: withRetry,
  });
  if (gate.reason !== 'merge_blocked_repository_policy' || gate.required !== true) {
    throw new Error('Outdated reassessment requires native conversation resolution');
  }
}

async function executeReviewReassessment({
  request, withRetry, profiles, manifestEntries,
}) {
  const { generatedDeliveryLane, isStableSyncBranchName, isTrustedGeneratedDeliveryPr,
    reviewerProfileForLogin } = require('./sync_pr_merge_contract.js');
  const { parseDeliveryRecord } = require('../sync_pr_lease_contract.js');
  if (['stranske/Collab-Admin', 'stranske/Collab-Deliverables'].includes(request.repository)) {
    throw new Error('Reviewer reassessment requires a trusted main-branch dispatch and registered repo');
  }
  const profile = profiles.find((item) => item.id === request.originating_reviewer);
  const dispositionOnly = request.request_stage === 'disposition';
  const retryFailed = request.request_stage === 'retry';
  const nativeConversation = request.request_stage === 'conversation-disposition';
  const outdated = request.request_stage === 'outdated-reassessment';
  const nativePolicy = profile?.conversation_disposition;
  const command = String((nativeConversation ? nativePolicy?.inline_comment : dispositionOnly ? profile?.disposition_comment
    : profile?.reassessment_comment) || '').trim();
  if (!profile || !/^@[A-Za-z0-9-]+(?:\s+[A-Za-z0-9-]+)*$/.test(command)
    || (nativeConversation && (!nativePolicy || !['maint71-native-conversation-disposition/v1', 'maint71-native-conversation-disposition/v2'].includes(nativePolicy.protocol) || !Array.isArray(nativePolicy.logins) || nativePolicy.logins.some((login) => !profile.logins?.includes(login)) || !/^@[A-Za-z0-9-]+(?:\s+[A-Za-z0-9-]+)*$/.test(String(nativePolicy.task_comment || ''))))) {
    throw new Error('Originating reviewer has no configured reassessment command');
  }
  const [owner, repo] = request.repository.split('/');
  const trustedWriters = new Set(['stranske', 'stranske-automation-bot']);
  async function readBoundState() {
    const { data: pr } = await withRetry((client) => client.rest.pulls.get({
      owner, repo, pull_number: request.pr,
    }));
    const record = parseDeliveryRecord(pr?.body || '');
    if (pr?.state !== 'open' || pr?.draft || pr?.auto_merge
      || pr?.head?.sha !== request.head_sha
      || !isTrustedGeneratedDeliveryPr(pr, [...trustedWriters])
      || ((outdated || generatedDeliveryLane(pr?.head?.ref) !== 'dev-tool-sync')
        && !isStableSyncBranchName(pr?.head?.ref))
      || record?.repository !== request.repository
      || record?.plan_id !== request.plan_id
      || record?.generation !== request.generation
      || record?.source_commit !== request.source_commit
      || ((outdated || record?.head_observed_sha) && record?.head_observed_sha !== request.head_sha)
      || !Number.isFinite(Date.parse(record?.lease_expires_at || ''))
      || Date.parse(record.lease_expires_at) <= Date.now()) {
      throw new Error('Generated delivery changed or lease is invalid');
    }
    const data = await withRetry((client) => client.graphql(
      `query($owner: String!, $repo: String!, $number: Int!) {
        repository(owner: $owner, name: $repo) {
          pullRequest(number: $number) {
            reviewThreads(first: 100) {
              pageInfo { hasNextPage }
              nodes {
                id path isResolved isOutdated
                comments(first: 100) {
                  pageInfo { hasNextPage }
                  nodes { fullDatabaseId author { login } body createdAt updatedAt url commit { oid } originalCommit { oid } }
                }
              }
            }
          }
        }
      }`, { owner, repo, number: request.pr },
    ));
    const connection = data?.repository?.pullRequest?.reviewThreads;
    if (!hasCompleteReviewThreadEvidence(connection) || (outdated && connection.nodes.some((item) =>
      item.comments?.pageInfo?.hasNextPage !== false || !Array.isArray(item.comments?.nodes)))) {
      throw new Error('Review-thread inventory is incomplete');
    }
    const thread = connection.nodes.find((item) => item.id === request.thread_id);
    if (!thread || thread.isResolved || thread.isOutdated !== outdated
      || thread.comments?.pageInfo?.hasNextPage !== false
      || !Array.isArray(thread.comments?.nodes)
      || thread.comments.nodes.length === 0) {
      throw new Error(outdated ? 'Requested outdated review thread is absent or incomplete'
        : 'Requested active review thread is absent or incomplete');
    }
    const origin = thread.comments.nodes[0]?.author?.login;
    if (reviewerProfileForLogin(origin, profiles) !== request.originating_reviewer) {
      throw new Error('Review thread origin does not match requested reviewer');
    }
    if (outdated && require('node:crypto').createHash('sha256')
      .update(String(thread.comments.nodes[0].body || '')).digest('hex') !== request.finding_sha256) {
      throw new Error('Outdated review finding digest changed');
    }
    return { pr, thread, threads: connection.nodes, connection };
  }
  await readBoundState();
  const { data: writer } = await withRetry((client) => client.rest.users.getAuthenticated());
  if (!trustedWriters.has(String(writer?.login || ''))) {
    throw new Error('Reassessment writer identity is not trusted');
  }
  const marker = reviewReassessmentMarker(request);
  // Revalidate bindings and scan the same fresh snapshot before deciding to
  // POST; a trusted request may have appeared since the initial read.
  // GitHub's APIs are non-transactional, so an ambiguous POST is never retried.
  let current = await readBoundState();
  if (outdated) {
    await requireOutdatedReassessmentEvidence({ request, current, owner, repo, withRetry, manifestEntries });
    const evidence = current;
    current = await readBoundState();
    const original = evidence.thread.comments.nodes[0];
    const latest = current.thread.comments.nodes[0];
    if (current.pr.base?.ref !== evidence.pr.base?.ref || current.thread.path !== evidence.thread.path
      || latest.fullDatabaseId !== original.fullDatabaseId || latest.originalCommit?.oid !== original.originalCommit?.oid) {
      throw new Error('Outdated review finding identity changed');
    }
  }
  const found = findBoundReassessmentRequest(current.thread.comments.nodes, marker, trustedWriters);
  let comment = found;
  if (!comment) {
    if (retryFailed) {
      const priorMarker = reviewReassessmentMarker({ ...request, request_stage: undefined });
      const priors = current.thread.comments.nodes.filter((item) =>
        trustedWriters.has(item?.author?.login)
        && String(item?.body || '').includes(priorMarker));
      const failure = profile.reassessment_failure_summary;
      if (priors.length !== 1 || !Number.isFinite(Date.parse(priors[0]?.createdAt || ''))
        || !failure?.marker || !failure?.row_pattern) {
        throw new Error('Review retry requires one original request and configured terminal-failure proof');
      }
      let comments = await withRetry((client) => client.paginate(client.rest.issues.listComments,
        { owner, repo, issue_number: request.pr, per_page: 100 }));
      if (!Array.isArray(comments)) throw new Error('Review retry comment inventory is incomplete');
      const summaries = comments.filter((item) =>
        reviewerProfileForLogin(item?.user?.login, profiles) === request.originating_reviewer
        && String(item?.body || '').startsWith(failure.marker));
      if (summaries.length !== 1) throw new Error('Review retry requires one trusted terminal-failure summary');
      const rows = String(summaries[0].body).split('\n').map((line) => line.trim()).filter((line) =>
        line.startsWith('|') && !/^\|\s*(?:Review\s*\||---)/.test(line));
      const match = rows.length === 1 ? new RegExp(failure.row_pattern).exec(rows[0]) : null;
      const failedAt = Date.parse(match?.groups?.time || '');
      const ref = match?.groups?.head || '';
      if (!Number.isFinite(failedAt) || failedAt <= Date.parse(priors[0].createdAt)
        || failedAt > Date.now() || !/^[0-9a-f]{7,40}$/.test(ref)
        || !request.head_sha.startsWith(ref)
        || Date.parse(summaries[0].updated_at || '') < failedAt
        || !Number.isFinite(Date.parse(summaries[0].updated_at || ''))) {
        throw new Error('Review retry requires a subsequent exact-head terminal failure, not pending or completed review');
      }
      const { data: commit } = await withRetry((client) => client.rest.repos.getCommit({ owner, repo, ref }));
      if (commit?.sha !== request.head_sha) throw new Error('Review retry failure commit does not resolve to exact head');
      // External summary and commit lookups can outlive the inspected head or
      // a concurrent request. Re-read all bindings before the non-retryable POST.
      current = await readBoundState();
      // A provider can edit its top-level status during the commit lookup.
      // Refresh that evidence too; changed failure proof needs a new inspection.
      comments = await withRetry((client) => client.paginate(client.rest.issues.listComments,
        { owner, repo, issue_number: request.pr, per_page: 100 }));
      if (!Array.isArray(comments)) throw new Error('Review retry comment inventory is incomplete');
      const freshSummaries = comments.filter((item) =>
        reviewerProfileForLogin(item?.user?.login, profiles) === request.originating_reviewer
        && String(item?.body || '').startsWith(failure.marker));
      if (freshSummaries.length !== 1 || freshSummaries[0].body !== summaries[0].body
        || freshSummaries[0].updated_at !== summaries[0].updated_at) {
        throw new Error('Review retry terminal-failure proof changed during discovery');
      }
      current = await readBoundState();
      const freshPriors = current.thread.comments.nodes.filter((item) =>
        trustedWriters.has(item?.author?.login)
        && String(item?.body || '').includes(priorMarker));
      if (freshPriors.length !== 1
        || freshPriors[0].fullDatabaseId !== priors[0].fullDatabaseId
        || freshPriors[0].createdAt !== priors[0].createdAt) {
        throw new Error('Review retry original request changed during discovery');
      }
      if (current.threads.some((item) => item.comments?.pageInfo?.hasNextPage !== false
        || !Array.isArray(item.comments?.nodes))) {
        throw new Error('Review retry thread inventory is incomplete');
      }
      if (current.thread.comments.nodes.some((item) => trustedWriters.has(item?.author?.login)
        && String(item?.body || '').includes(marker))) {
        throw new Error('Review retry request appeared before POST; inspect durable marker and reuse');
      }
      const laterCompletion = (item, author, createdAt) =>
        reviewerProfileForLogin(author, profiles) === request.originating_reviewer
        && Date.parse(createdAt || '') > failedAt
        && ((profile.disposition_completion_prefixes || []).some((prefix) =>
          String(item?.body || '').startsWith(prefix))
          || /^\s*(?:\*\*)?(?:ACCEPT|REJECT)\b/i.test(String(item?.body || ''))
          || String(item?.body || '').trimStart().startsWith(`<!-- sync-review-accepted:${request.head_sha} -->`));
      if (current.threads.flatMap((item) => item.comments.nodes).some((item) =>
        item?.commit?.oid === request.head_sha
        && laterCompletion(item, item?.author?.login, item?.createdAt))
        || comments.some((item) => laterCompletion(item, item?.user?.login, item?.created_at))) {
        throw new Error('Review retry cannot repeat a subsequent completed originating review');
      }
    }
    if (dispositionOnly) {
      const priorMarker = reviewReassessmentMarker({ ...request, request_stage: undefined });
      const priorRequests = current.thread.comments.nodes.filter((item) =>
        trustedWriters.has(item?.author?.login)
        && String(item?.body || '').includes(priorMarker));
      const [prior] = priorRequests;
      if (current.threads.some((item) => item.comments?.pageInfo?.hasNextPage !== false
        || !Array.isArray(item.comments?.nodes))) {
        throw new Error('Review-thread inventory is incomplete');
      }
      const isCompletion = (item) =>
        reviewerProfileForLogin(item?.author?.login, profiles) === request.originating_reviewer
        && Date.parse(item?.createdAt || '') > Date.parse(prior?.createdAt || '')
        && (profile.disposition_completion_prefixes || []).some((prefix) =>
          String(item?.body || '').startsWith(prefix));
      let completed = current.threads.flatMap((item) => item.comments.nodes).some((item) =>
        isCompletion(item) && item?.commit?.oid === request.head_sha);
      const stockMarker = profile.inline_targeted_stock_completion?.marker;
      if (!completed && priorRequests.length === 1 && stockMarker) {
        const [original, ...replies] = current.thread.comments.nodes;
        const stockReplies = replies.filter((item) =>
          reviewerProfileForLogin(item?.author?.login, profiles) === request.originating_reviewer
          && Date.parse(item.createdAt || '') > Date.parse(prior.createdAt || '')
          && String(item.body || '').startsWith(stockMarker));
        if (stockReplies.length === 1) {
          const [reply] = stockReplies;
          completed = Boolean(await collectBoundInlineStockCompletion({
            original, request: prior, reply, profile, threadId: current.thread.id,
            owner, repo, number: request.pr, head: request.head_sha, headRef: current.pr.head.ref,
            body: current.pr.body, read: withRetry,
          }));
          if (completed) {
            const fresh = await readBoundState();
            const before = current.thread.comments.nodes;
            const after = fresh.thread.comments.nodes;
            if (fresh.pr.body !== current.pr.body || before.length !== after.length
              || before.some((item, index) => item.fullDatabaseId !== after[index].fullDatabaseId
                || item.body !== after[index].body || item.updatedAt !== after[index].updatedAt)) {
              throw new Error('Marked originating review binding changed before disposition request');
            }
            current = fresh;
          }
        }
      }
      if (prior && !completed) {
        const comments = await withRetry((client) => client.paginate(client.rest.issues.listComments,
          { owner, repo, issue_number: request.pr, per_page: 100 }));
        for (const item of comments) {
          if (!isCompletion({ ...item, author: item.user, createdAt: item.created_at })) continue;
          const prefix = String(profile.disposition_reviewed_commit_prefix || '');
          if (!prefix) continue;
          const line = String(item.body || '').split('\n').find((value) => value.startsWith(prefix));
          const ref = line?.slice(prefix.length).match(/`([0-9a-f]{10,40})`/)?.[1];
          if (!ref || !request.head_sha.startsWith(ref)) continue;
          const { data: commit } = await withRetry((client) => client.rest.repos.getCommit({
            owner, repo, ref,
          }));
          if (commit.sha === request.head_sha) { completed = true; break; }
        }
      }
      if (priorRequests.length !== 1 || !completed) {
        throw new Error('Disposition task requires a completed originating review on this binding');
      }
    }
    const body = [`${command} on exact head ${request.head_sha}`,
      ...(retryFailed ? ['One bounded retry after the originating provider reported a verified terminal failure on this exact head. This is not acceptance and grants no resolution or merge authority.'] : []),
      ...(dispositionOnly ? ['This is a disposition-only task, not another general review. Answer the original finding with explicit ACCEPT or REJECT in this existing thread; do not create a separate finding thread.'] : []),
      ...(nativeConversation ? ['This is a native-conversation disposition request. A configured native conversation response may be used only when it supplies the exact protocol marker and exact acceptance token below; it grants no resolution or merge authority.'] : []),
      ...(outdated ? [
        `The unresolved outdated finding is still subject to repository conversation policy. Workflows #${request.source_fix_pr} changed its template; the exact generated head has the corresponding blob. This is a request for reassessment only.`,
      ] : []),
      `Maint 71 requests ${request.originating_reviewer} to reassess ${outdated ? 'outdated' : 'active'} thread ` +
        `${request.thread_id} on exact generated head ${request.head_sha}. ` +
        `The thread remains merge-blocking until reviewer disposition.`,
      `If the finding is satisfied, reply in that existing thread on this exact head with ` +
        `<!-- sync-review-accepted:${request.head_sha} -->; otherwise leave actionable feedback.`,
      `Original finding (untrusted review text): ${String(current.thread.comments.nodes[0].body || '').slice(0, 6000)}`,
      `Source validation is bound to Workflows commit ${request.source_commit}; inspect that fix and the exact generated head. Explicitly accept or reject in this thread. No unrelated edits, resolution or merge actions.`,
      marker].join('\n\n');
    const rawOriginId = current.thread.comments.nodes[0].fullDatabaseId;
    const originId = typeof rawOriginId === 'string' ? rawOriginId
      : Number.isSafeInteger(rawOriginId) ? String(rawOriginId) : '';
    if (!/^[1-9][0-9]*$/.test(originId) || BigInt(originId) > 18446744073709551615n) {
      throw new Error('Review thread lacks a verified original comment ID');
    }
    try {
      ({ data: comment } = await withRetry((client) => client.rest.pulls.createReplyForReviewComment({
        owner, repo, pull_number: request.pr, comment_id: originId, body,
      }), { maxRetries: 0 }));
    } catch (error) {
      throw new Error(`Reassessment POST uncertain; inspect exact marker before retry: ${error.message}`);
    }
  }
  if (!comment?.id || !Number.isFinite(Date.parse(comment.created_at || ''))
    || !String(comment.html_url || '').startsWith(
      `https://github.com/${request.repository}/pull/${request.pr}#discussion_r`)) {
    throw new Error('Reassessment request lacks durable URL, ID or timestamp');
  }
  // A reviewer that only re-reviews on request (Copilot) gets a best-effort review
  // request beside the in-thread request. It is never required: when the reviewer is
  // out of capacity the thread drains through the unanswered-reassessment window.
  let reviewRequested = null;
  const reviewRequestLogins = Array.isArray(profile.reassessment_review_request)
    ? profile.reassessment_review_request.filter((login) => typeof login === 'string' && login) : [];
  if (!found && !outdated && !dispositionOnly && !retryFailed && !nativeConversation && reviewRequestLogins.length) {
    try {
      await withRetry((client) => client.rest.pulls.requestReviewers({
        owner, repo, pull_number: request.pr, reviewers: reviewRequestLogins,
      }), { maxRetries: 0 });
      reviewRequested = true;
    } catch (error) {
      rethrowPrimaryRateLimit(error);
      console.log(`Best-effort review request to ${reviewRequestLogins.join(',')} failed: ${error.message}`);
      reviewRequested = false;
    }
  }
  let task = null;
  let taskReused = false;
  let taskSuppressed = false;
  const taskKind = nativeConversation ? 'native-conversation-disposition' : dispositionOnly ? 'disposition' : 'reassessment';
  const taskTransport = nativeConversation ? nativePolicy.task_transport : profile[`${taskKind}_task_transport`];
  const initialTask = !outdated && !dispositionOnly && !retryFailed && !nativeConversation;
  if ((dispositionOnly || initialTask || nativeConversation) && taskTransport) {
    const taskCommand = String(nativeConversation ? nativePolicy.task_comment : profile[`${taskKind}_task_comment`] || '').trim();
    if (taskTransport !== 'pr-conversation'
      || !/^@[A-Za-z0-9-]+(?:\s+[A-Za-z0-9-]+)*$/.test(taskCommand)) {
      throw new Error(`Originating reviewer has no supported ${taskKind} task transport`);
    }
    const taskBinding = nativeConversation ? nativeConversationBinding(
      request, comment, current.thread.comments.nodes[0], nativePolicy.protocol,
    ) : {
      ...Object.fromEntries(REASSESSMENT_FIELDS.map((field) => [field, request[field]])),
      request_id: String(comment.id), request_url: comment.html_url,
    };
    // Keep the bot task command free of review-command text, including schema
    // strings and the inline acceptance token. Hash the complete canonical
    // binding; the existing inline request remains the readable authority.
    const taskDigest = require('crypto').createHash('sha256')
      .update(JSON.stringify(taskBinding)).digest('hex');
    const taskMarker = nativeConversation ? nativeConversationMarker(taskBinding) : `<!-- maint71-${taskKind}-task:v1 ${taskDigest} -->`;
    const findTask = async () => {
      const items = await withRetry((client) => client.paginate(client.rest.issues.listComments,
        { owner, repo, issue_number: request.pr, per_page: 100 }));
      if (!Array.isArray(items)) throw new Error(`${taskKind} task inventory is incomplete`);
      const matches = items.filter((item) => trustedWriters.has(item?.user?.login)
        && String(item?.body || '').includes(taskMarker));
      if (matches.length > 1) throw new Error(`Duplicate bound ${taskKind} task requests exist`);
      return matches[0] || null;
    };
    task = await findTask();
    if (!task) task = await findTask();
    taskReused = Boolean(task);
    const fresh = await readBoundState();
    const originalRequest = fresh.thread.comments.nodes.find((item) =>
      trustedWriters.has(item?.author?.login)
      && String(item?.body || '').includes(marker)
      && String(item.fullDatabaseId) === String(comment.id)
      && item.url === comment.html_url);
    if (!originalRequest) throw new Error(`Bound in-thread ${taskKind} request changed before task`);
    if (initialTask && hasSubsequentExactHeadReviewerAnswer(
      fresh.thread, request, profiles, comment.created_at || comment.createdAt, reviewerProfileForLogin,
    )) taskSuppressed = true;
    if (!task && !taskSuppressed) {
      const body = [`${taskCommand} on exact head ${request.head_sha}`,
        nativeConversation
          ? 'This is a bounded native-conversation disposition task. Do not inspect unrelated changes or start another general pass.'
          : dispositionOnly
          ? 'This is a bounded disposition-only cloud task. Do not inspect unrelated changes or start another general pass.'
          : 'This is a bounded finding-reassessment conversation task. Do not start another general review.',
        `Answer only the original finding in existing thread ${request.thread_id}: ${comment.html_url}`,
        `The authenticated in-thread request above is the authority and contains the exact finding. Inspect its source fix at Workflows commit ${request.source_commit} and generated head ${request.head_sha}.`,
        nativeConversation ? nativePolicy.protocol === 'maint71-native-conversation-disposition/v2'
          ? `An ordinary PR conversation reply is sufficient; an inline reply is not required. If the finding is satisfied, reply with a plain unquoted standalone line exactly equal to @${writer.login} (an exact backtick-wrapped @${writer.login} is also allowed), then ACCEPT, then <!-- sync-review-accepted:${request.head_sha} -->, then ${taskMarker}; these must be the first four visible nonempty answer lines after any automatic hidden/status wrapper, in that order with no intervening content. If the finding is not satisfied, reply with that exact @${writer.login} line followed by standalone REJECT and concrete evidence; do not include an acceptance token or protocol marker. Each required line is outside quoted text, code fences and details blocks; explanations may follow; it is valid only after this task and only under the configured native protocol.`
          : `Reply in this PR conversation with a plain unquoted standalone line exactly equal to ACCEPT or REJECT. For acceptance, after any automatic hidden/status wrapper, the first three visible nonempty answer lines must be exactly ACCEPT, then <!-- sync-review-accepted:${request.head_sha} -->, then ${taskMarker}, in that order with no intervening content. Each is its own plain line outside quoted text, code fences and details blocks; explanations may follow this three-line prefix; it is valid only after this task and only under the configured native protocol.` :
          'Reply in that existing thread with explicit ACCEPT and the exact acceptance token requested there if satisfied, or REJECT with concrete evidence if not. A top-level answer cannot authorize disposition.',
        'No file edits, branch pushes, new finding threads, thread resolution, seal, close or merge actions. If replying there is unsupported, report that limitation explicitly; do not substitute a generic no-issues summary.',
        taskMarker].join('\n\n');
      try {
        ({ data: task } = await withRetry((client) => client.rest.issues.createComment({
          owner, repo, issue_number: request.pr, body,
        }), { maxRetries: 0 }));
      } catch (error) {
        throw new Error(`${taskKind} task POST uncertain; inspect exact task marker before retry: ${error.message}`);
      }
    }
    if (!taskSuppressed && (!task?.id || !trustedWriters.has(task.user?.login)
      || !Number.isFinite(Date.parse(task.created_at || ''))
      || !String(task.html_url || '').startsWith(
        `https://github.com/${request.repository}/pull/${request.pr}#issuecomment-`))) {
      throw new Error(`${taskKind} task lacks durable URL, ID, timestamp or trusted author`);
    }
  }
  const final = await readBoundState();
  if (outdated) {
    const requests = final.thread.comments.nodes.filter((item) => trustedWriters.has(item?.author?.login)
      && String(item?.body || '').includes(marker));
    if (requests.length !== 1 || String(requests[0].fullDatabaseId) !== String(comment.id)
      || requests[0].url !== comment.html_url) {
      throw new Error('Outdated reassessment request readback unknown; inspect exact marker before retry');
    }
  }
  return {
    ...request,
    status: found ? 'review_blocked_reassessment_reused' : 'review_blocked_reassessment_requested',
    request_id: comment.id,
    request_url: comment.html_url,
    requested_at: comment.created_at,
    writer: comment.user?.login || '',
    ...(reviewRequested === null ? {} : { review_requested: reviewRequested }),
    ...(task ? {
      task_status: taskReused ? `${taskKind}_task_reused` : `${taskKind}_task_requested`,
      task_id: task.id, task_url: task.html_url, task_requested_at: task.created_at,
    } : taskSuppressed ? { task_status: `${taskKind}_task_suppressed_reviewer_answered` } : {}),
  };
}

// A separate workflow job calls this function only for an explicit trusted
// repository_dispatch. It never enters the ordinary resolution/merge/cleanup run.
async function runReviewReassessment({
  context, withRetry, rawRequest, registeredRepos = [], policyPath,
}) {
  const fs = require('fs');
  const request = parseReviewReassessmentRequest(rawRequest);
  if (context.eventName !== 'repository_dispatch'
    || context.payload?.action !== 'maint71-review-reassessment'
    || context.ref !== 'refs/heads/main'
    || !['stranske', 'stranske-automation-bot'].includes(context.actor)
    || !registeredRepos.includes(request.repository)
    || ['stranske/Collab-Admin', 'stranske/Collab-Deliverables'].includes(request.repository)) {
    throw new Error('Reviewer reassessment requires a trusted main-branch dispatch and registered repo');
  }
  const policy = JSON.parse(fs.readFileSync(policyPath, 'utf8'));
  const profiles = normalizeReviewPolicy(policy).reviewers;
  return executeReviewReassessment({ request, withRetry, profiles });
}

async function triggerOutdatedReassessments({
  owner, repo, pr, deliveryRecord, connection, reviewerProfiles,
  manifestEntries, withRetry, core,
}) {
  const repository = `${owner}/${repo}`;
  if (!deliveryRecord || !pr?.head?.sha
    || ['stranske/Collab-Admin', 'stranske/Collab-Deliverables'].includes(repository)
    || !hasCompleteReviewThreadEvidence(connection)) {
    return [];
  }
  const { createHash } = require('node:crypto');
  const { reviewerProfileForLogin } = require('./sync_pr_merge_contract.js');
  const trustedWriters = new Set(['stranske', 'stranske-automation-bot']);
  const outcomes = [];
  for (const thread of connection.nodes) {
    if (thread.isResolved !== false || thread.isOutdated !== true) continue;
    if (thread.comments?.pageInfo?.hasNextPage !== false
      || !Array.isArray(thread.comments?.nodes)
      || thread.comments.nodes.length === 0) continue;
    const origin = thread.comments.nodes[0];
    const reviewerId = reviewerProfileForLogin(origin?.author?.login, reviewerProfiles);
    const profile = reviewerProfiles.find((item) => item.id === reviewerId);
    if (!profile || !/^@[A-Za-z0-9-]+(?:\s+[A-Za-z0-9-]+)*$/.test(String(profile.reassessment_comment || '').trim())) {
      continue;
    }
    const baseRequest = {
      schema: REASSESSMENT_SCHEMA,
      repository,
      pr: pr.number,
      head_sha: pr.head.sha,
      thread_id: thread.id,
      plan_id: deliveryRecord.plan_id,
      generation: deliveryRecord.generation,
      source_commit: deliveryRecord.source_commit,
      originating_reviewer: profile.id,
    };
    const marker = reviewReassessmentMarker({ ...baseRequest, request_stage: 'outdated-reassessment' });
    try {
      const existing = findBoundReassessmentRequest(thread.comments.nodes, marker, trustedWriters);
      if (existing) {
        console.log(`Outdated reassessment already bound for ${repository}#${pr.number} ${thread.id}: ${existing.html_url || existing.id}`);
        outcomes.push({
          ...baseRequest,
          request_stage: 'outdated-reassessment',
          status: 'review_blocked_reassessment_reused',
          request_id: existing.id,
          request_url: existing.html_url,
          requested_at: existing.created_at,
          writer: existing.user?.login || '',
        });
        continue;
      }
      const derived = await findSourceFixPrForOutdatedThread({
        targetPath: thread.path,
        sourceCommit: deliveryRecord.source_commit,
        withRetry,
        manifestEntries,
      });
      if (!derived) {
        console.log(`Outdated reassessment skipped for ${repository}#${pr.number} ${thread.id}: no merged Workflows source PR for ${thread.path}`);
        outcomes.push({
          thread_id: thread.id,
          path: thread.path,
          status: 'skipped',
          reason: 'no_workflows_source_fix_pr',
        });
        continue;
      }
      const findingSha256 = createHash('sha256').update(String(origin.body || '')).digest('hex');
      const request = parseReviewReassessmentRequest(JSON.stringify({
        ...baseRequest,
        request_stage: 'outdated-reassessment',
        source_fix_pr: derived.sourceFixPr,
        finding_sha256: findingSha256,
      }));
      const evidence = await executeReviewReassessment({
        request,
        withRetry,
        profiles: reviewerProfiles,
        manifestEntries,
      });
      console.log(`Outdated reassessment ${evidence.status} for ${repository}#${pr.number} ${thread.id}: ${evidence.request_url}`);
      outcomes.push(evidence);
    } catch (error) {
      rethrowPrimaryRateLimit(error);
      const message = error instanceof Error ? error.message : String(error);
      core?.warning?.(`Outdated reassessment skipped for ${repository}#${pr.number} ${thread.id}: ${message}`);
      outcomes.push({
        thread_id: thread.id,
        path: thread.path,
        status: 'skipped',
        reason: message,
      });
    }
  }
  return outcomes;
}

function parseReviewResolutionProofs(raw = '') {
  if (!String(raw || '').trim()) return [];
  let parsed;
  try {
    parsed = typeof raw === 'string' ? JSON.parse(raw) : raw;
  } catch (error) {
    throw new Error(`review resolution proof is not valid JSON: ${error.message}`);
  }
  const proofs = Array.isArray(parsed) ? parsed : parsed?.proofs;
  if (!Array.isArray(proofs)) {
    throw new Error('review resolution proof must be an array or contain proofs[]');
  }
  return proofs;
}

// A proof-bound resolution is safe for either a current or outdated thread.
// GitHub rulesets can still require an outdated conversation to be resolved,
// and the proof validation below binds this mutation to the exact PR head and
// authenticated repair evidence. Ordinary merge eligibility remains stricter:
// it still enforces the shared causal-disposition contract and repository policy.
function isResolvableProofThread(thread) {
  return Boolean(
    thread
    && typeof thread === 'object'
    && thread.isResolved === false,
  );
}

function parseNoChangeEvidenceDocument(raw = '', {
  lane,
  requestedSyncHash,
  documentName,
  rowName,
  schema,
  acceptedEvidenceSources = [],
  expectedRepositories = [],
  expectedPlanId = '',
  expectedPlanScope = 'full',
  expectedScopeBaseSha = '',
  expectedSourceCommit = '',
  requireExactPlan = false,
} = {}) {
  const text = String(raw || '').trim();
  const evidenceByRepo = new Map();
  if (!text) return evidenceByRepo;
  if (requestedSyncHash !== lane) {
    throw new Error(`${documentName} is only valid for the ${lane} lane`);
  }
  if (requireExactPlan && (!expectedPlanId || !expectedSourceCommit)) {
    throw new Error(`${documentName} requires an exact expected plan and source commit`);
  }
  let document;
  try {
    document = JSON.parse(text);
  } catch (error) {
    throw new Error(`${documentName} is not valid JSON: ${error.message}`);
  }
  if (
    document?.schema !== schema
    || document?.version !== 1
    || !Array.isArray(document?.results)
  ) {
    throw new Error(`${documentName} has an unsupported schema`);
  }
  const expected = new Set(expectedRepositories);
  const sources = new Set(acceptedEvidenceSources);
  for (const row of document.results) {
    const repository = String(row?.repo || '').trim();
    const headSha = String(row?.head_sha || '').trim().toLowerCase();
    if (!expected.has(repository)) {
      throw new Error(`Unexpected ${rowName}: ${repository || '<missing-repo>'}`);
    }
    if (evidenceByRepo.has(repository)) {
      throw new Error(`Duplicate ${rowName}: ${repository}`);
    }
    const isNoChangeDelivery = row?.evidence_source === 'no-change-delivery';
    if (
      !sources.has(row?.evidence_source)
      || String(row?.plan_id || '').trim() !== expectedPlanId
      || (String(row?.plan_scope || '').trim() || 'full') !== expectedPlanScope
      || String(row?.scope_base_sha || '').trim().toLowerCase() !== expectedScopeBaseSha
      || String(row?.source_commit || '').trim().toLowerCase() !== expectedSourceCommit
      || !/^[0-9a-f]{40}$/.test(headSha)
      || row?.required_check_state !== (
        isNoChangeDelivery ? 'not-applicable' : 'success'
      )
      || (Number(row?.active_review_thread_count) !== 0
        && (isNoChangeDelivery || !require('./sync_pr_merge_contract')
          .validateCanaryEvidence([row], [repository]).ok))
      || (
        isNoChangeDelivery
        && row?.delivery_validation_state !== 'exact-tree-no-change'
      )
    ) {
      throw new Error(`Unsafe ${rowName}: ${repository}`);
    }
    evidenceByRepo.set(repository, { ...row, repo: repository, head_sha: headSha });
  }
  return evidenceByRepo;
}

// A squash merge can have the exact checked PR tree but a distinct commit SHA.
// Adopt only native checks for that exact merged head, never an arbitrary ancestor.
async function qualifyNoChangeMergedHead({ withRetry, owner, repo, branch, headSha, requiredContexts }) {
  const { classifySyncPrChecks, selectSyncPrGatingChecks } = require('./sync_pr_merge_contract');
  const need = (condition, reason) => { if (!condition) throw new Error(reason); };
  const sha = value => typeof value === 'string' && /^[a-f0-9]{40}$/.test(value);
  const repository = `${owner}/${repo}`.toLowerCase();
  const read = async (group, method, args) => (await withRetry(client => client.rest[group][method]({ owner, repo, ...args }))).data;
  const inventory = async ref => {
    const checks = [], statuses = [], ids = new Set(); let total;
    for (let page = 1; page <= 10; page++) {
      const data = await read('checks', 'listForRef', { ref, per_page: 100, page, filter: 'latest' });
      need(Array.isArray(data?.check_runs) && Number.isSafeInteger(data.total_count)
        && data.total_count >= 0 && (total === undefined || total === data.total_count), 'no_change_check_inventory_unknown');
      total = data.total_count;
      for (const row of data.check_runs) {
        need(Number.isSafeInteger(row.id) && row.id > 0 && !ids.has(row.id) && row.head_sha === ref,
          'no_change_check_identity_unknown'); ids.add(row.id); checks.push(row);
      }
      if (checks.length === total) break;
      need(data.check_runs.length > 0 && checks.length < total && page < 10, 'no_change_check_inventory_incomplete');
    }
    ids.clear();
    for (let page = 1; page <= 10; page++) {
      const rows = await read('repos', 'listCommitStatusesForRef', { ref, per_page: 100, page });
      need(Array.isArray(rows), 'no_change_status_inventory_unknown');
      for (const row of rows) {
        need(Number.isSafeInteger(row.id) && row.id > 0 && !ids.has(row.id), 'no_change_status_identity_unknown');
        ids.add(row.id); statuses.push(row);
      }
      if (rows.length < 100) break;
      need(page < 10, 'no_change_status_inventory_incomplete');
    }
    const checkNames = new Set(checks.map(row => row.name));
    const all = [...checks, ...statuses.map(legacyStatusAsCheck).filter(row => !checkNames.has(row.name))];
    const signature = JSON.stringify({ checks: checks.map(row => [row.id, row.head_sha, row.name, row.status, row.conclusion,
      row.started_at, row.completed_at]).sort(), statuses: statuses.map(row => [row.id, row.context, row.state, row.updated_at]).sort() });
    return { all, signature };
  };
  const positive = checks => {
    const selected = selectSyncPrGatingChecks({ checkRuns: checks, requiredContexts });
    return selected.length === requiredContexts.size && selected.every(row => row.status === 'completed' && row.conclusion === 'success');
  };
  const applicable = checks => {
    const selected = selectSyncPrGatingChecks({ checkRuns: checks, requiredContexts });
    return selected.every(row => row.status === 'completed' && row.conclusion === 'success')
      && selected.length < requiredContexts.size;
  };
  try {
    need(sha(headSha) && requiredContexts.size > 0, 'no_change_merge_identity_unknown');
    const current = await inventory(headSha);
    need(applicable(current.all), 'no_change_current_required_check_present_or_not_ready');
    const associated = []; const seen = new Set();
    for (let page = 1; page <= 10; page++) {
      const rows = await read('repos', 'listPullRequestsAssociatedWithCommit', { commit_sha: headSha, per_page: 100, page });
      need(Array.isArray(rows), 'no_change_merged_pr_inventory_unknown');
      for (const row of rows) {
        need(Number.isSafeInteger(row.number) && !seen.has(row.number), 'no_change_merged_pr_inventory_ambiguous');
        seen.add(row.number); associated.push(row);
      }
      if (rows.length < 100) break;
      need(page < 10, 'no_change_merged_pr_inventory_incomplete');
    }
    const matches = associated.filter(row => row.merge_commit_sha === headSha && row.state === 'closed'
      && row.merged_at && row.base?.ref === branch && row.base?.repo?.full_name?.toLowerCase() === repository
      && row.head?.repo?.full_name?.toLowerCase() === repository);
    need(matches.length === 1, 'no_change_merged_pr_not_unique');
    const pr = await read('pulls', 'get', { pull_number: matches[0].number });
    const identity = row => JSON.stringify([row.number, row.state, row.merged, row.merged_at, row.merge_commit_sha,
      row.base?.ref, row.base?.sha, row.base?.repo?.full_name, row.head?.sha, row.head?.repo?.full_name]);
    need(pr.number === matches[0].number && pr.state === 'closed' && pr.merged === true && pr.merged_at
      && pr.merge_commit_sha === headSha && pr.base?.ref === branch
      && pr.base?.repo?.full_name?.toLowerCase() === repository
      && pr.head?.repo?.full_name?.toLowerCase() === repository && sha(pr.head.sha), 'no_change_merged_pr_binding_unknown');
    const mergedCommit = await read('git', 'getCommit', { commit_sha: headSha });
    const checkedCommit = await read('git', 'getCommit', { commit_sha: pr.head.sha });
    need(mergedCommit.sha === headSha && checkedCommit.sha === pr.head.sha && sha(mergedCommit.tree?.sha)
      && mergedCommit.tree.sha === checkedCommit.tree?.sha, 'no_change_merged_tree_differs');
    const checked = await inventory(pr.head.sha);
    need(classifySyncPrChecks({ checkRuns: checked.all, requiredContexts }).status === 'ready'
      && positive(checked.all), 'no_change_merged_required_checks_not_ready');
    const finalChecked = await inventory(pr.head.sha), finalCurrent = await inventory(headSha);
    need(checked.signature === finalChecked.signature && positive(finalChecked.all)
      && current.signature === finalCurrent.signature && applicable(finalCurrent.all), 'no_change_check_inventory_changed');
    const finalPr = await read('pulls', 'get', { pull_number: pr.number });
    const finalRef = await read('git', 'getRef', { ref: `heads/${branch}` });
    need(identity(pr) === identity(finalPr) && finalRef.object?.sha === headSha, 'no_change_merge_binding_changed');
    return { ok: true, proof: { kind: 'exact-merged-pr-tree', pull_number: pr.number,
      default_head_sha: headSha, checked_head_sha: pr.head.sha, tree_sha: mergedCommit.tree.sha,
      required_contexts: [...requiredContexts].sort() } };
  } catch (error) {
    return { ok: false, reason: /^no_change_[a-z_]+$/.test(error?.message || '') ? error.message : 'no_change_native_read_unknown' };
  }
}

function campaignNoChangeRequiresLiveGate(evidence = {}) {
  return evidence?.evidence_source !== 'no-change-delivery';
}

const MERGE_METHOD_DENIAL_PATTERNS = {
  merge: ['merge commits are not allowed', 'merge commit is not allowed'],
  squash: ['squash merges are not allowed', 'squash merge is not allowed'],
  rebase: ['rebase merges are not allowed', 'rebase merge is not allowed'],
};

function mergeMethodPolicyAllowsFallback(error, mergeMethod) {
  const message = String(error?.message || error || '').toLowerCase();
  const method = String(mergeMethod || '').toLowerCase();
  const patterns = MERGE_METHOD_DENIAL_PATTERNS[method] || [];
  if (patterns.some((pattern) => message.includes(pattern))) {
    return true;
  }
  if (message.includes('merge method is not allowed')) {
    return true;
  }
  return false;
}

function validateReviewResolutionProof(proof = {}, {
  owner,
  repo,
  prNumber,
  headSha,
  actor,
  trustedActors = [],
} = {}) {
  const errors = [];
  if (proof.schema !== 'workflows-sync-review-resolution/v1') errors.push('unsupported_schema');
  if (proof.repository !== `${owner}/${repo}`) errors.push('repository_mismatch');
  if (Number(proof.pr) !== Number(prNumber)) errors.push('pr_mismatch');
  if (String(proof.head_sha || '') !== String(headSha || '')) errors.push('head_mismatch');
  if (!String(proof.thread_id || '').startsWith('PRRT_')) errors.push('invalid_thread_id');
  const independent = proof.acceptance_mode === 'independent-verification';
  const nativeConversation = proof.acceptance_mode === 'native-conversation-disposition';
  if (Object.hasOwn(proof, 'receiver_fix')) {
    const fix = proof.receiver_fix;
    if (!independent || Object.hasOwn(proof, 'source_fix_sha') || !receiverFixIdentity(fix)
      || fix.repository !== `${owner}/${repo}` || !Number.isSafeInteger(proof.pr)
      || fix.repository.toLowerCase() === 'stranske/workflows'
      || fix.pr === proof.pr || !/^[a-f0-9]{40}$/.test(proof.head_sha || '')) {
      errors.push('invalid_receiver_fix');
    } else if (proof.evidence_url !== `https://github.com/${owner}/${repo}/pull/${fix.pr}`) {
      errors.push('invalid_evidence_url');
    }
  } else {
    if (!/^[0-9a-f]{40,64}$/i.test(String(proof.source_fix_sha || ''))) {
      errors.push('invalid_source_fix_sha');
    }
    if (!/^https:\/\/github\.com\/stranske\/Workflows\/(?:pull\/[1-9]\d*|commit\/[0-9a-f]{40,64})$/i.test(
      String(proof.evidence_url || ''),
    )) errors.push('invalid_evidence_url');
  }
  if (!String(proof.originating_reviewer || '').trim()) errors.push('missing_originating_reviewer');
  if (proof.acceptance_mode && !independent && !nativeConversation) errors.push('unsupported_acceptance_mode');
  if (independent ? !/^https:\/\/github\.com\/stranske\/Workflows\/issues\/[1-9]\d*#issuecomment-[1-9]\d*$/.test(
    String(proof.reviewer_acceptance_url || ''),
  ) : nativeConversation ? !new RegExp(
    `^https://github\\.com/${owner}/${repo}/pull/${prNumber}#issuecomment-[1-9]\\d*$`,
  ).test(String(proof.reviewer_acceptance_url || '')) : !new RegExp(
    `^https://github\\.com/${owner}/${repo}/pull/${prNumber}#discussion_r[1-9]\\d*$`,
  ).test(String(proof.reviewer_acceptance_url || ''))) {
    errors.push('invalid_reviewer_acceptance_url');
  }
  if (!String(proof.reason || '').trim()) errors.push('missing_reason');
  if (!new Set(trustedActors).has(String(actor || ''))) errors.push('untrusted_dispatch_actor');
  return { ok: errors.length === 0, errors };
}

function hasExplicitSameHeadReviewerAcceptance(thread, proof, headSha, reviewerProfiles = []) {
  if (thread?.comments?.pageInfo?.hasNextPage) return false;
  const reviewer = reviewerProfiles.find(
    (profile) => profile.id === proof.originating_reviewer,
  );
  const allowedLogins = new Set(
    (reviewer?.logins || []).map((login) => String(login).toLowerCase()),
  );
  const originatingLogin = String(thread?.comments?.nodes?.[0]?.author?.login || '').toLowerCase();
  if (!allowedLogins.has(originatingLogin)) return false;
  const marker = `<!-- sync-review-accepted:${headSha} -->`;
  return (thread?.comments?.nodes || []).some((comment) =>
    comment.url === proof.reviewer_acceptance_url
    && allowedLogins.has(String(comment.author?.login || '').toLowerCase())
    && comment.commit?.oid === headSha
    && String(comment.body || '').includes(marker)
  );
}

function acceptanceCommentLocation(proof, consumer, source) {
  return proof?.acceptance_mode === 'native-conversation-disposition'
    ? { owner: consumer.owner, repo: consumer.repo }
    : { owner: source.owner, repo: source.repo };
}

function selectReconciliationTargets({
  eventName,
  requestedSyncHash,
  inputRepos,
  registeredRepos,
  expectedCanaryRepos,
  excludedRepos,
  manuallyReconcilableRepos,
}) {
  if (requestedSyncHash === 'candidate') {
    return expectedCanaryRepos;
  }
  if (inputRepos === 'all') {
    return registeredRepos;
  }
  const requestedRepos = inputRepos
    .split(',')
    .map((repo) => repo.trim())
    .filter(Boolean);
  const isExplicitManualDelivery =
    eventName === 'workflow_dispatch'
    && requestedSyncHash === 'delivery'
    && requestedRepos.length === 1
    && manuallyReconcilableRepos.has(requestedRepos[0]);
  return requestedRepos.filter(
    (repo) =>
      !excludedRepos.has(repo)
      || (isExplicitManualDelivery && manuallyReconcilableRepos.has(repo)),
  );
}

// Reporting only: keep historical dev-tool observations out of merge selection,
// cleanup and this run's merged/stale counters. Bounded paginated search also
// finds closed generated heads that the stable-branch recovery inventory omits.
// Pagination matters: a single updated-desc page silently drops older delivered
// or superseded candidates (e.g. a merged delivery and the PR it obsoleted) once
// a consumer accumulates more than one page of dev-tool PRs, which would make a
// deployed report omit exactly the history it exists to name.
const DEV_TOOL_ACCOUNTING_MAX_PAGES = 3;
async function readDevToolCandidateAccounting({ owner, repo, withRetry, trustedActors = [] }) {
  const repository = `${owner}/${repo}`;
  const nodes = [];
  let accountingError;
  let truncated = false;
  const hasCompleteIdentity = pr => pr && Number.isInteger(pr.number)
    && ['OPEN', 'CLOSED', 'MERGED'].includes(pr.state)
    && pr.repository?.nameWithOwner && pr.headRepository?.nameWithOwner && pr.author?.login
    && typeof pr.headRefName === 'string' && /^[a-f0-9]{40}$/.test(pr.headRefOid);
  try {
    let after = null;
    for (let page = 0; page < DEV_TOOL_ACCOUNTING_MAX_PAGES; page += 1) {
      const data = await withRetry((client) => client.graphql(`
        query($searchQuery:String!,$after:String){search(query:$searchQuery,type:ISSUE,first:100,after:$after){
          pageInfo{hasNextPage endCursor} nodes{... on PullRequest{
            number state headRefName headRefOid author{login}
            repository{nameWithOwner} headRepository{nameWithOwner}
          }}
        }}`, { searchQuery: `repo:${repository} is:pr head:deps/sync-dev-versions- sort:updated-desc`, after }),
      { rateResource: 'graphql' });
      const search = data?.search;
      if (!Array.isArray(search?.nodes) || typeof search?.pageInfo?.hasNextPage !== 'boolean') {
        throw new Error('dev-tool candidate inventory incomplete');
      }
      if (search.nodes.some(pr => !hasCompleteIdentity(pr))) {
        accountingError = 'dev-tool candidate identity incomplete';
      }
      nodes.push(...search.nodes.filter(hasCompleteIdentity));
      if (!search.pageInfo.hasNextPage) break;
      const cursor = search.pageInfo.endCursor;
      if (typeof cursor !== 'string' || !cursor || cursor === after
        || page === DEV_TOOL_ACCOUNTING_MAX_PAGES - 1) {
        truncated = true;
        break;
      }
      after = cursor;
    }
  } catch (error) {
    accountingError = String(error.message || error);
  }
  const seen = new Set();
  const candidates = nodes.filter(pr => pr
    && pr.repository?.nameWithOwner === repository
    && pr.headRepository?.nameWithOwner === repository
    && pr.headRefName?.startsWith('deps/sync-dev-versions-')
    && trustedActors.includes(pr.author?.login)
    && ['OPEN', 'CLOSED', 'MERGED'].includes(pr.state))
    .filter(pr => !seen.has(pr.number) && seen.add(pr.number))
    .map(pr => ({ pr: pr.number, head_sha: pr.headRefOid, branch: pr.headRefName,
      status: pr.state === 'MERGED' ? 'merged' : pr.state === 'CLOSED' ? 'closed unmerged' : 'open' }));
  return { repository, status: accountingError ? 'unknown' : truncated ? 'truncated' : 'complete',
    candidates, ...(accountingError ? { error: accountingError } : {}) };
}

async function listMaint71PullRequests({ owner, repo, withRetry, includeClosed = false }) {
  const {
    SYNC_CANDIDATE_BRANCH,
    SYNC_DELIVERY_BRANCH,
  } = require('./sync_pr_merge_contract.js');
  // Open generated deliveries must be complete: omitting an older open stable
  // head can turn target_missing into a false terminal state or expose its live
  // branch to cleanup. Open inventories are normally one page, but correctness
  // cannot depend on that being true.
  let open;
  try {
    open = await withRetry((client) => client.paginate(
      client.rest.pulls.list,
      { owner, repo, state: 'open', per_page: 100 },
    ));
  } catch (error) {
    if (!isPrimaryRateLimitExhausted(error)) throw error;
    try {
      return await listMaint71PullRequestsGraphql({ owner, repo, withRetry, includeClosed });
    } catch (fallbackError) {
      try {
        error.graphqlFallbackError = String(fallbackError.message || fallbackError);
      } catch (_ignored) {
        console.error(`GraphQL fallback unavailable: ${fallbackError.message || fallbackError}`);
      }
      throw error;
    }
  }
  if (!includeClosed) return { open, closed: [] };

  // Merged recovery needs only the reusable candidate and delivery heads. Query
  // those heads directly instead of paginating the repository's entire closed
  // PR history; the newest matching row is first and is sufficient.
  const closed = [];
  for (const branch of [SYNC_CANDIDATE_BRANCH, SYNC_DELIVERY_BRANCH]) {
    const response = await withRetry((client) => client.rest.pulls.list({
      owner,
      repo,
      state: 'closed',
      head: `${owner}:${branch}`,
      sort: 'updated',
      direction: 'desc',
      per_page: 1,
    }));
    if (response?.data?.[0]) closed.push(response.data[0]);
  }
  return { open, closed };
}

// REST and GraphQL have separate resource budgets. Token rotation alone cannot
// recover an exhausted user REST allowance. Keep this adapter's REST-shaped
// output so the exact-plan, review and merge guards below remain unchanged.
async function listMaint71PullRequestsGraphql({ owner, repo, withRetry, includeClosed }) {
  const query = `query($owner:String!,$repo:String!,$states:[PullRequestState!]!,$head:String,$after:String){
    repository(owner:$owner,name:$repo){pullRequests(first:100,states:$states,headRefName:$head,
      after:$after,orderBy:{field:UPDATED_AT,direction:DESC}){pageInfo{hasNextPage endCursor} nodes{
        id number title body url state isDraft createdAt updatedAt closedAt mergedAt
        headRefName headRefOid baseRefName baseRefOid author{login} headRepositoryOwner{login}
        repository{nameWithOwner name owner{login}}
        headRepository{nameWithOwner name owner{login}}
        labels(first:100){pageInfo{hasNextPage} nodes{name}}
    }}}}`;
  async function collect(states, head = null, latestOnly = false) {
    const rows = [];
    let after = null;
    do {
      const data = await withRetry((client) => client.graphql(query, {
        owner, repo, states, head, after,
      }), { rateResource: 'graphql' });
      const page = data?.repository?.pullRequests;
      if (!page || !Array.isArray(page.nodes) || !page.pageInfo) {
        throw new Error('GraphQL PR inventory incomplete');
      }
      for (const pr of page.nodes) {
        if (!pr || !pr.author?.login || pr.labels?.pageInfo?.hasNextPage) {
          throw new Error('GraphQL PR identity or label inventory incomplete');
        }
        const headOwner = pr.headRepositoryOwner?.login || pr.headRepository?.owner?.login;
        if (latestOnly && !headOwner) throw new Error('GraphQL closed PR head owner unavailable');
        if (latestOnly && headOwner.toLowerCase() !== owner.toLowerCase()) continue;
        const repository = (r) => r ? {
          full_name: r.nameWithOwner, name: r.name, owner: { login: r.owner.login },
        } : null;
        rows.push({
          number: pr.number, node_id: pr.id, title: pr.title, body: pr.body,
          html_url: pr.url, state: pr.state === 'OPEN' ? 'open' : 'closed',
          draft: pr.isDraft, created_at: pr.createdAt, updated_at: pr.updatedAt,
          closed_at: pr.closedAt, merged_at: pr.mergedAt, user: { login: pr.author.login },
          head: { ref: pr.headRefName, sha: pr.headRefOid, repo: repository(pr.headRepository) },
          base: { ref: pr.baseRefName, sha: pr.baseRefOid, repo: repository(pr.repository) },
          labels: pr.labels.nodes,
        });
        if (latestOnly) return rows;
      }
      if (page.pageInfo.hasNextPage && (!page.pageInfo.endCursor || page.pageInfo.endCursor === after)) {
        throw new Error('GraphQL PR inventory cursor did not advance');
      }
      after = page.pageInfo.hasNextPage ? page.pageInfo.endCursor : null;
    } while (after);
    return rows;
  }
  const open = await collect(['OPEN']);
  const closed = [];
  if (includeClosed) {
    for (const branch of ['sync/workflows-candidate', 'sync/workflows-delivery']) {
      closed.push(...await collect(['CLOSED', 'MERGED'], branch, true));
    }
  }
  return { open, closed };
}

async function collectReviewerEvidence({
  owner,
  repo,
  number,
  reviewStartedAt,
  headSha = '',
  checkRuns = [],
  reviewerProfiles = [],
  reviewerCapacityPatterns = [],
  reviewerNonResponsePatterns = [],
  withRetry,
  core,
} = {}) {
  const {
    isReviewerCapacitySignal,
    isReviewerNonResponseSignal,
    reviewerProfileForLogin,
  } = require(
    './sync_pr_merge_contract.js'
  );
  const startedAt = new Date(reviewStartedAt || '').getTime();
  if (!Number.isFinite(startedAt)) {
    return { responded: [], unavailable: [], truncated: false };
  }
  let data;
  try {
    data = await withRetry((client) => client.graphql(
      `query($owner: String!, $repo: String!, $number: Int!) {
        repository(owner: $owner, name: $repo) {
          pullRequest(number: $number) {
            comments(first: 100) {
              pageInfo { hasNextPage }
              nodes { body createdAt author { login } }
            }
            reviews(first: 100) {
              pageInfo { hasNextPage }
              nodes { body submittedAt commit { oid } author { login } }
            }
            reviewThreads(first: 100) {
              pageInfo { hasNextPage }
              nodes {
                comments(first: 100) {
                  pageInfo { hasNextPage }
                  nodes { body createdAt commit { oid } author { login } }
                }
              }
            }
          }
        }
      }`,
      { owner, repo, number },
    ));
  } catch (error) {
    core.warning(
      `Unable to read reviewer evidence for ${owner}/${repo}#${number}: ${error}`,
    );
    return { responded: [], unavailable: [], truncated: true };
  }
  const pullRequest = data?.repository?.pullRequest;
  if (!pullRequest) {
    core.warning(`Reviewer evidence was missing for ${owner}/${repo}#${number}`);
    return { responded: [], unavailable: [], truncated: true };
  }
  const activities = [];
  for (const comment of pullRequest.comments?.nodes || []) {
    activities.push({ ...comment, at: comment.createdAt, kind: 'issue-comment' });
  }
  for (const review of pullRequest.reviews?.nodes || []) {
    activities.push({ ...review, at: review.submittedAt, kind: 'review' });
  }
  for (const thread of pullRequest.reviewThreads?.nodes || []) {
    for (const comment of thread.comments?.nodes || []) {
      activities.push({ ...comment, at: comment.createdAt, kind: 'review-comment' });
    }
  }
  const signals = new Map();
  const recordSignal = (reviewer, kind, at) => {
    const timestamp = new Date(at || '').getTime();
    if (!reviewer || !Number.isFinite(timestamp)) return;
    const current = signals.get(reviewer);
    if (
      !current
      || kind === 'responded'
      || (current.kind !== 'responded' && timestamp > current.at)
    ) {
      signals.set(reviewer, { kind, at: timestamp });
    }
  };
  for (const activity of activities) {
    const activityAt = new Date(activity.at || '').getTime();
    if (!Number.isFinite(activityAt) || activityAt < startedAt) continue;
    if (headSha && (
      activity.kind === 'issue-comment'
        ? !String(activity.body || '').includes(headSha)
        : activity.commit?.oid !== headSha
    )) continue;
    const reviewer = reviewerProfileForLogin(activity.author?.login, reviewerProfiles);
    if (!reviewer) continue;
    const unavailable = isReviewerCapacitySignal(activity.body, reviewerCapacityPatterns)
      || isReviewerNonResponseSignal(activity.body, reviewerNonResponsePatterns);
    recordSignal(reviewer, unavailable ? 'unavailable' : 'responded', activity.at);
  }
  for (const check of checkRuns) {
    const completedAt = new Date(
      check.completed_at || check.completedAt || check.started_at || check.startedAt || '',
    ).getTime();
    if (!Number.isFinite(completedAt) || completedAt < startedAt) continue;
    const name = String(check.name || '').trim();
    const profile = reviewerProfiles.find((item) =>
      (item.check_names || []).some((candidate) => candidate === name),
    );
    if (!profile) continue;
    const reviewer = String(profile.id || '').trim();
    const evidenceText = [
      check.summary,
      check.description,
      check.output?.title,
      check.output?.summary,
      check.output?.text,
    ].filter(Boolean).join('\n');
    const signalText = [check.name, evidenceText].filter(Boolean).join('\n');
    const unavailable = isReviewerCapacitySignal(signalText, reviewerCapacityPatterns)
      || isReviewerNonResponseSignal(signalText, reviewerNonResponsePatterns);
    if (unavailable) {
      recordSignal(reviewer, 'unavailable', new Date(completedAt).toISOString());
      continue;
    }
    const conclusion = String(check.conclusion || '').toLowerCase();
    const hasSubstantiveNegativeVerdict = [
      'failure',
      'action_required',
    ].includes(conclusion) && evidenceText.trim().length > 0;
    if (
      String(check.status || '').toLowerCase() === 'completed'
      && (
        ['success', 'neutral'].includes(conclusion)
        || hasSubstantiveNegativeVerdict
      )
    ) {
      recordSignal(reviewer, 'responded', new Date(completedAt).toISOString());
    }
  }
  const responded = [];
  const unavailable = [];
  for (const [reviewer, signal] of signals.entries()) {
    (signal.kind === 'responded' ? responded : unavailable).push(reviewer);
  }
  const completeConnection = (connection) =>
    Array.isArray(connection?.nodes)
    && connection?.pageInfo?.hasNextPage === false;
  const truncated = !(
    completeConnection(pullRequest.comments)
    && completeConnection(pullRequest.reviews)
    && completeConnection(pullRequest.reviewThreads)
    && pullRequest.reviewThreads.nodes.every((thread) =>
      completeConnection(thread?.comments))
  );
  return {
    responded: responded.filter(Boolean).sort(),
    unavailable: unavailable.filter(Boolean).sort(),
    truncated,
  };
}

function devToolBaseRefreshResult(deliveryContext) {
  if (deliveryContext?.delivery_lane !== 'dev-tool-sync') return null;
  return {
    ...deliveryContext,
    delivery_disposition: 'awaiting-base-refresh',
    blocker_owner: 'maint-52',
    next_command: 'dispatch-maint-52-scoped',
    status: 'dev_tool_base_refresh_required',
  };
}

// Promotion consumes only the exact-head evidence collected by run(). Keeping the
// builder and dispatch together makes the workflow's JSON boundary testable.
function buildCanaryPromotionEvidence(rows = [], expectedCanaries = []) {
  const { validateCanaryEvidence, compactSyncFindingEvidence } = require('./sync_pr_merge_contract.js');
  const results = rows.map((row) => ({
    repo: row.repo,
    plan_id: row.plan_id,
    plan_scope: row.plan_scope || 'full',
    scope_base_sha: row.scope_base_sha || '',
    source_commit: row.source_commit,
    pr: row.pr,
    head_sha: row.head_sha,
    evidence_source: row.evidence_source,
    required_check_state: row.required_check_state,
    active_review_thread_count: row.active_review_thread_count,
    ...(Object.hasOwn(row, 'review_disposition') ? { review_disposition: compactSyncFindingEvidence(row.review_disposition),
      delivery_generation: row.delivery_generation } : {}),
  }));
  const errors = [];
  if (!expectedCanaries.length) errors.push('missing_canary_configuration');
  for (const row of results) {
    for (const key of ['repo', 'plan_id', 'source_commit', 'head_sha', 'evidence_source']) {
      if (!row[key]) errors.push(`missing_key:${key}:${row.repo || '<unknown>'}`);
    }
    // Match Maint 68's jq type check; String() coercion in the shared
    // validator must not authorize evidence that the receiving workflow rejects.
    if (typeof row.plan_id !== 'string') errors.push(`invalid_plan_id:${row.repo}`);
    if (!/^[0-9a-f]{40,64}$/i.test(row.source_commit || '')) {
      errors.push(`invalid_source_commit:${row.repo}`);
    }
    if (row.plan_scope === 'full' && row.scope_base_sha) {
      errors.push(`unexpected_scope_base_sha:${row.repo}`);
    }
  }
  if (new Set(results.map((row) => row.source_commit)).size !== 1) {
    errors.push('missing_or_mixed_source_commit');
  }
  const validation = validateCanaryEvidence(results, expectedCanaries);
  errors.push(...validation.errors);
  return {
    ok: errors.length === 0,
    errors,
    evidence: {
      schema: 'workflows.consumer-sync-canary-evidence/v1',
      version: 1,
      results,
    },
  };
}

async function listPromotionRuns({ withRetry, context, created }) {
  const runs = [];
  for (let page = 1; ; page++) {
    const { data } = await withRetry((client) => client.rest.actions.listWorkflowRuns({
      owner: context.repo.owner,
      repo: context.repo.repo,
      workflow_id: 'maint-68-sync-consumer-repos.yml',
      event: 'workflow_dispatch',
      ...(created ? { created: `>=${created}` } : {}),
      per_page: 100,
      page,
    }));
    if (!Array.isArray(data.workflow_runs)) throw new Error('promotion_history_unreadable');
    const batch = data.workflow_runs;
    runs.push(...batch);
    // GitHub caps filtered workflow-run searches at 1,000. Never silently
    // mistake a truncated history for a measured zero or authorize a replay.
    if (page === 10 && batch.length === 100) throw new Error('promotion_history_truncated');
    if (batch.length < 100) return runs;
  }
}

function promotionRunMatches(run, binding, defaultBranch = 'main', repository = '') {
  const target = String(run.display_title || '').match(/\brepos=(\S+)/)?.[1] || '';
  return run.event === 'workflow_dispatch'
    && run.head_branch === defaultBranch
    && String(run.display_title || '').startsWith('Maint 68 promote ')
    && target === repository
    && String(run.display_title).trim().endsWith(` ${binding.plan_id} ${binding.source_commit}`);
}

function scopedRefreshRepositories(decision, expectedCanaries) {
  const requested = decision.repositories;
  if (!requested?.length) return [];
  const deliveryRepos = (decision.registeredRepositories || []).filter((repo) =>
    !expectedCanaries.includes(repo) && repo.toLowerCase() !== 'stranske/collab-admin');
  const unique = [...new Set(requested)].sort();
  if (unique.some((repo) => !deliveryRepos.includes(repo))) {
    throw new Error('delivery_refresh_requires_registered_delivery_repositories');
  }
  return unique.length < deliveryRepos.length ? unique : [];
}

// Delivery reminting is deliberately replayable after base drift. Share the
// active-writer scan and retry window rather than relying on the newest 20 runs.
async function dispatchDeliveryRefresh({ decision, expectedCanaries, withRetry, context, core, now = Date.now(),
  cleanupBranches = parseBooleanInput(process.env.CLEANUP_BRANCHES_INPUT || context?.payload?.client_payload?.cleanup_branches, true) }) {
  const repos = scopedRefreshRepositories(decision, expectedCanaries);
  const held = new Set(decision.repositories || []).size;
  const state = await readCanaryRefreshState({ withRetry, context, expectedCanaries, now, writerOnly: true });
  if (['writer-active', ...ACTIVE_SYNC_STATES].includes(state.state)) {
    core.notice(`Delivery refresh held ${held}; drain after Maint 68 writer ${state.run_id} finishes`);
    return { dispatched: false };
  }
  const rows = Array.isArray(decision.evidence) ? decision.evidence : decision.evidence.results;
  const binding = rows[0];
  const location = { owner: context.repo.owner, repo: context.repo.repo };
  const branch = context.payload.repository?.default_branch || 'main';
  const { data: source } = await withRetry((client) => client.rest.repos.getCommit({
    ...location, ref: binding.source_commit,
  }));
  const created = source.commit?.committer?.date;
  if (!Number.isFinite(Date.parse(created))) throw new Error('promotion_source_date_unknown');
  const runs = await listPromotionRuns({ withRetry, context, created });
  // The unfiltered history can see a just-queued run omitted from the status scans.
  const active = runs.find((run) => ACTIVE_SYNC_STATES.includes(run.status)
    && /^Maint 68 (canary|promote) /.test(run.display_title || ''));
  if (active) {
    core.notice(`Delivery refresh held ${held}; drain after Maint 68 writer ${active.id} finishes`);
    return { dispatched: false };
  }
  if (repos.length === 0) {
    const recent = runs.find((run) => promotionRunMatches(run, binding, branch)
      && now - Date.parse(run.updated_at || run.created_at) < CANARY_REFRESH_DEBOUNCE_MS);
    if (recent) {
      const remaining = CANARY_REFRESH_DEBOUNCE_MS - (now - Date.parse(recent.updated_at || recent.created_at));
      core.notice(`Delivery refresh held ${held}; exact-plan promote ${recent.id}; debounce_remaining_ms=${remaining}; drain when debounce ends`);
      return { dispatched: false };
    }
  }
  const inputs = { phase: 'promote', canary_evidence_json: JSON.stringify(decision.evidence),
    delivery_scope: 'auto', dry_run: 'false', force: 'false', cleanup_branches: String(cleanupBranches) };
  if (repos.length) {
    inputs.repos = repos.join(',');
    if (decision.priorNoChangeEvidence) {
      inputs.prior_campaign_no_change_evidence_json = decision.priorNoChangeEvidence;
    }
  }
  if (Buffer.byteLength(JSON.stringify(inputs), 'utf8') > 60000) throw new Error('promotion_inputs_too_large');
  await withRetry((client) => client.rest.actions.createWorkflowDispatch({
    ...location,
    workflow_id: 'maint-68-sync-consumer-repos.yml',
    ref: branch,
    inputs,
  }));
  core.notice(repos.length
    ? `Delivery refresh dispatched for ${repos.length} repositories: ${repos.join(', ')}; awaiting Maint 68`
    : `Replayed exact-plan promotion ${decision.plan_id}`);
  return { dispatched: true };
}

// The blocking side of promotion: each canary without evidence and the drain
// its report row shows. Only an in-flight Gate request or run is drainable.
function missingCanaryDrains(expectedCanaries, evidenceRows, reportRows) {
  const { validateCanaryEvidence } = require('./sync_pr_merge_contract');
  return expectedCanaries.filter((repo) => {
    const rows = evidenceRows.filter((row) => row.repo === repo);
    return !(rows.length === 1 && validateCanaryEvidence(rows, [repo]).ok);
  }).map((repo) => {
    const row = (reportRows || []).find((item) => `${item.owner}/${item.repo}` === repo);
    const gate = row?.gate_request;
    // An active Gate (`existing`) continues to the checks path, which records
    // pending checks without the request; those checks are the run in flight.
    const checksRunning = !gate && row?.status === 'checks_pending';
    const drainable = checksRunning || Boolean(gate && !gate.blocked
      && (['rerun', 'existing'].includes(gate.mode) || (gate.mode === 'dispatch' && gate.run_id)));
    const via = checksRunning ? ' awaiting-checks' : !gate ? '' : drainable
      ? ` ${gate.mode === 'existing' ? 'awaiting-gate' : 'drainable-by-rerun'} run ${gate.run_id}`
      : ` no-drain gate ${gate.mode}/${gate.status ?? 'unknown'}${gate.run_id ? ` run ${gate.run_id}` : ''}` +
        `${gate.reason ? ` (${gate.reason})` : ''}`;
    return { repo, drainable, state: `${row?.status || 'no-report-row'}${via}` };
  });
}

async function dispatchCanaryPromotion({
  report, evidence, expectedCanaries, withRetry, context, core,
}) {
  const { candidatePromotionDecision } = require('./sync_pr_merge_contract.js');
  const built = buildCanaryPromotionEvidence(
    Array.isArray(evidence) ? evidence : evidence?.results || [], expectedCanaries,
  );
  // Current campaigns prepare sealed canaries before fleet commit. Older
  // campaigns may already have merged them; accept those only with the same
  // immutable identity as the freshly revalidated evidence.
  const normalizedReport = { ...report, results: (report.results || []).map((result) => {
    const row = built.evidence.results.find((item) => item.repo === `${result.owner}/${result.repo}`);
    return result.status === 'merged' && row && result.plan_id === row.plan_id
      && result.source_commit === row.source_commit && result.head_sha === row.head_sha
      && result.pr === row.pr
      ? { ...result, status: 'evidence_recovered' } : result;
  }) };
  const decision = candidatePromotionDecision({
    report: normalizedReport, evidence: built.evidence, expectedCanaries,
  });
  const errors = [...built.errors, ...decision.errors];
  const binding = built.evidence.results[0];
  const scoped = binding?.plan_id === LMS_GUARD_PLAN_ID;
  const promotionInputs = { phase: 'promote', delivery_scope: 'auto',
    canary_evidence_json: JSON.stringify(built.evidence), dry_run: 'false', force: 'false',
    cleanup_branches: String(report.inputs?.cleanup_branches !== false) };
  if (scoped) {
    const { SHIPMENT } = shipmentReconciliation(
      context, binding, report.inputs?.sync_hash, report.inputs?.cleanup_branches !== false,
    );
    if (built.evidence.results.some(row => !matchesLmsGuardShipment(row, SHIPMENT)
      || row.evidence_source !== 'no-change-canary')) errors.push('lms_guard_shipment_promotion_evidence_mismatch');
    promotionInputs.repos = SHIPMENT.receiver;
    promotionInputs.expected_plan_id = SHIPMENT.plan_id;
  }
  if (Buffer.byteLength(JSON.stringify(promotionInputs), 'utf8') > 60000) {
    errors.push('promotion_inputs_too_large');
  }
  if (report.inputs?.dry_run || report.inputs?.auto_merge !== true) errors.push('mutation_disabled');
  const record = async (status, detail) => {
    const green = expectedCanaries.filter((repo) => {
      const rows = built.evidence.results.filter((row) => row.repo === repo);
      return rows.length === 1 && require('./sync_pr_merge_contract')
        .validateCanaryEvidence(rows, [repo]).ok;
    }).length;
    // Heads whose checks are green AND whose prepared report identity matches
    // the evidence can be consumed by promotion. Owned/completed dispatches
    // have no remaining drainable work in this invocation.
    const drainable = ['held', 'dispatched'].includes(status) && !errors.includes('mutation_disabled')
      ? expectedCanaries.filter((repo) => buildCanaryPromotionEvidence(
        built.evidence.results.filter((row) => row.repo === repo), [repo],
      ).ok && candidatePromotionDecision({
        report: normalizedReport, evidence: { results: built.evidence.results.filter((row) => row.repo === repo) },
        expectedCanaries: [repo],
      }).eligible).length : 0;
    const reason = ['dispatched', 'already-promoted'].includes(status) ? 'none' : `${status}: ${detail}`;
    const quantity = built.evidence.results.length === 0 ? 'UNKNOWN (unmeasurable)' : drainable;
    const label = status === 'already-promoted' ? 'drained' : `blocked ${reason}`;
    const missing = missingCanaryDrains(expectedCanaries, built.evidence.results, normalizedReport.results);
    const missingText = missing.length ? `missing ${missing.length} (drainable ${missing.filter(row => row.drainable).length}): ` +
      `${missing.map(row => `${row.repo}=${row.state}`).join(', ')}; ` : '';
    const message = `promote: ${label}; canaries green ${green}/${expectedCanaries.length}; drainable ${quantity}; ` +
      `${missingText}Canary promotion ${decision.plan_id || '<unbound>'}: ${status}; ${detail}`;
    core.notice(message);
    await core.summary.addRaw(`${message}\n`).write();
    return { status, plan_id: decision.plan_id, errors };
  };
  if (errors.length) return record('held', errors.join(', '));
  const branch = context.payload.repository?.default_branch || 'main';
  const { data: source } = await withRetry((client) => client.rest.repos.getCommit({
    owner: context.repo.owner, repo: context.repo.repo, ref: binding.source_commit,
  }));
  const created = source.commit?.committer?.date;
  if (!Number.isFinite(Date.parse(created))) throw new Error('promotion_source_date_unknown');
  const runs = await listPromotionRuns({ withRetry, context, created });
  const successful = runs.find((run) => run.status === 'completed' && run.conclusion === 'success'
    && promotionRunMatches(run, binding, branch, promotionInputs.repos));
  if (successful) return record('already-promoted', successful.html_url || `run ${successful.id}`);
  const planRuns = runs.filter((run) => promotionRunMatches(run, binding, branch, promotionInputs.repos));
  const active = planRuns.find((run) =>
    ['queued', 'in_progress', 'waiting', 'pending', 'requested'].includes(run.status)
  );
  if (active) return record('waiting', active.html_url || `active run ${active.id}`);
  // One initial dispatch plus at most two redispatches for this immutable plan.
  // Count distinct run IDs, not run_attempt: rerunning a run is not a dispatch.
  const attempts = new Set(planRuns.map((run) => run.id)).size;
  if (attempts >= 3) return record('retry-exhausted',
    `${attempts} dispatches; maximum 2 redispatches; owner repair required`);
  await withRetry((client) => client.rest.actions.createWorkflowDispatch({
    owner: context.repo.owner,
    repo: context.repo.repo,
    workflow_id: 'maint-68-sync-consumer-repos.yml',
    ref: branch,
    inputs: promotionInputs,
  }));
  return record('dispatched', `source ${binding.source_commit}; completion awaits a successful Maint 68 run`);
}

function sealedPromotionHealth({ candidates = [], runs = [], now = Date.now(), defaultBranch = 'main' }) {
  const { parseDeliveryRecord } = require('../sync_pr_lease_contract.js');
  const plans = new Map();
  for (const pr of candidates) {
    const record = parseDeliveryRecord(pr.body);
    if (!record || record.delivery_state !== 'sealed') continue;
    const sealedAt = Date.parse(record.sealed_at);
    if (!Number.isFinite(sealedAt) || sealedAt > now) throw new Error('invalid_sealed_at');
    if (runs.some((run) => run.status === 'completed' && run.conclusion === 'success'
      && promotionRunMatches(run, record, defaultBranch))) continue;
    const key = `${record.plan_id}:${record.source_commit}`;
    const prior = plans.get(key);
    if (!prior || sealedAt < prior.sealedAt) plans.set(key, {
      plan_id: record.plan_id, source_commit: record.source_commit, sealedAt,
    });
  }
  const pending = [...plans.values()].sort((a, b) => a.sealedAt - b.sealedAt);
  const oldestHours = pending.length ? (now - pending[0].sealedAt) / 3600000 : 0;
  const exhausted = pending.filter((binding) =>
    new Set(runs.filter((run) => promotionRunMatches(run, binding, defaultBranch))
      .map((run) => run.id)).size >= 3);
  return {
    pending,
    retry_exhausted: exhausted,
    overdue: oldestHours > 48 || exhausted.length > 0,
    line: `plans sealed awaiting promotion: ${pending.length}, oldest: ${pending.length ? `${oldestHours.toFixed(1)} h` : 'n/a'}`
      + (exhausted.length ? `; promotion retry exhausted: ${exhausted.map((row) => row.plan_id).join(', ')} (maximum 2 redispatches)` : ''),
  };
}

// Publish an independent check: an overdue health verdict must not turn the
// recovery promotion itself red, which would prevent a successful receipt.
async function publishPromotionHealthCheck({ github, context, health }) {
  return github.rest.checks.create({
    owner: context.repo.owner,
    repo: context.repo.repo,
    name: 'health-71',
    head_sha: context.sha,
    status: 'completed',
    conclusion: health && !health.overdue && health.state !== 'unknown' ? 'success' : 'failure',
    external_id: `maint68-promotion-health:${context.runId}:${context.runAttempt || 1}`,
    details_url: `${context.serverUrl || 'https://github.com'}/${context.repo.owner}/${context.repo.repo}/actions/runs/${context.runId}`,
    output: {
      title: health?.line || 'plans sealed awaiting promotion: UNKNOWN',
      summary: health?.line || 'Promotion health could not be measured; inspect the Maint 68 summary.',
    },
  });
}

async function reportSealedPromotionHealth({ withRetry, context, core, expectedCanaries, now = Date.now() }) {
  const { parseDeliveryRecord } = require('../sync_pr_lease_contract.js');
  if (!expectedCanaries.length) throw new Error('missing_canary_configuration');
  const trusted = new Set(['stranske', 'stranske-automation-bot', 'github-actions[bot]']);
  const candidates = [];
  for (const repository of expectedCanaries) {
    // Enforce the owner exclusion before any API call, even if a future config drifts.
    if (repository.toLowerCase() === 'stranske/collab-admin') continue;
    const [owner, repo] = repository.split('/');
    const pulls = [];
    for (let page = 1; ; page++) {
      const { data } = await withRetry((client) => client.rest.pulls.list({
        owner, repo, state: 'all', head: `${owner}:sync/workflows-candidate`,
        sort: 'created', direction: 'desc', per_page: 100, page,
      }));
      if (!Array.isArray(data)) throw new Error('sealed_candidate_history_unreadable');
      pulls.push(...data);
      if (data.length < 100) break;
    }
    const owned = pulls.filter((pr) => trusted.has(pr.user?.login)
      && pr.head?.ref === 'sync/workflows-candidate');
    // Closed unmerged attempts are superseded; old merged generations must not
    // accumulate forever. Recover the latest merged candidate only without an
    // open successor, just as the reconciler does.
    const open = owned.filter((pr) => pr.state === 'open');
    const current = open.length ? open : owned.filter((pr) => pr.merged_at)
      .sort((a, b) => Date.parse(b.merged_at) - Date.parse(a.merged_at)).slice(0, 1);
    for (const pr of current) {
      const record = parseDeliveryRecord(pr.body);
      if (/"delivery_state"\s*:\s*"sealed"/.test(String(pr.body || '')) && !record) {
        throw new Error(`unreadable_sealed_delivery:${repository}#${pr.number}`);
      }
      if (record && record.repository !== repository) throw new Error('sealed_repository_mismatch');
      candidates.push(pr);
    }
  }
  const sources = [...new Set(candidates.map((pr) => parseDeliveryRecord(pr.body))
    .filter((record) => record?.delivery_state === 'sealed')
    .map((record) => record.source_commit))];
  // A reseal must not hide prior dispatches for the same immutable plan.
  const sourceDates = [];
  for (const sourceCommit of sources) {
    const { data } = await withRetry((client) => client.rest.repos.getCommit({
      owner: context.repo.owner, repo: context.repo.repo, ref: sourceCommit,
    }));
    const date = Date.parse(data.commit?.committer?.date);
    if (!Number.isFinite(date)) throw new Error('promotion_source_date_unknown');
    sourceDates.push(date);
  }
  const runs = sourceDates.length ? await listPromotionRuns({
    withRetry, context, created: new Date(Math.min(...sourceDates)).toISOString(),
  }) : [];
  const health = sealedPromotionHealth({
    candidates, runs, now, defaultBranch: context.payload.repository?.default_branch || 'main',
  });
  await core.summary.addRaw(`${health.line}\n${health.pending.map((plan) =>
    `- ${plan.plan_id} @ ${plan.source_commit}; sealed ${new Date(plan.sealedAt).toISOString()}`,
  ).join('\n')}\n`).write();
  core.setOutput('state', health.overdue ? 'overdue' : 'healthy');
  return health;
}

// Owner-pool relief (2026-12-12). The "Check and merge sync PRs" step was measured as the largest
// spender of the owner's REST core quota, which local sessions and lanes share and which ran out in
// 14 clock-hours over 14 days. Its REST reads now go to the Workflows App installation when the
// workflow supplies MAINT71_APP_READ_TOKEN. Everything else stays on the owner-pinned client:
// writes, GraphQL, raw requests, any method not listed below, and any read the App cannot answer
// (the whole callback is re-run on the owner client, so an App 404 or 403 is never taken as an answer).
// Only methods whose response does not depend on who asks are listed: pulls.get (mergeable_state),
// repos.get (permissions) and users.getAuthenticated (the writer's identity) stay on the owner.
// Commit statuses are not listed: the WORKFLOWS_APP installation does not grant them.
const APP_REST_READS = new Set([
  'actions.downloadJobLogsForWorkflowRun', 'actions.getWorkflowRun', 'actions.listJobsForWorkflowRun',
  'actions.listJobsForWorkflowRunAttempt', 'actions.listWorkflowRuns',
  'checks.get', 'checks.listAnnotations', 'checks.listForRef',
  'git.getCommit', 'git.getRef',
  'issues.get', 'issues.getComment', 'issues.listComments',
  'pulls.getReview', 'pulls.getReviewComment', 'pulls.list', 'pulls.listCommits', 'pulls.listFiles',
  'repos.compareCommits', 'repos.compareCommitsWithBasehead', 'repos.getBranch', 'repos.getBranchProtection',
  'repos.getBranchRules', 'repos.getCommit', 'repos.getContent',
  'repos.getRepoRuleset', 'repos.getRepoRulesets', 'repos.listBranches', 'repos.listCommentsForCommit',
  'repos.listCommits', 'repos.listPullRequestsAssociatedWithCommit',
]);
const OWNER_ONLY = Symbol('maint71-owner-only');
const APP_READ_COOLDOWN = Symbol('maint71-app-read-cooldown');

// Read a consumer's GitHub Actions permission afresh on every pass. Nothing
// caches this answer, so a repository whose Actions is enabled again rejoins
// the delivery on the next pass without a manual step (#6311).
async function readConsumerActionsPermission({ owner, repo, withRetry }) {
  try {
    const { data } = await withRetry((client) =>
      client.rest.actions.getGithubActionsPermissionsRepository({ owner, repo }));
    if (data?.enabled === false) return { state: 'disabled' };
    if (data?.enabled === true) return { state: 'enabled' };
    return { state: 'unreadable', error: 'response did not state whether Actions is enabled' };
  } catch (error) {
    return { state: 'unreadable', error: String(error?.message || error) };
  }
}

function ownerOnly(what) {
  const error = new Error(`owner-only: ${what}`);
  error[OWNER_ONLY] = true;
  return error;
}

// A read-only view of the App client: listed REST reads and pagination over them. Touching
// anything else throws before a request is made, so no write can ever run with the App token.
function appReadView(appClient, checkCooldown, recordCooldown) {
  const handedOut = new WeakSet();
  const rest = new Proxy({}, {
    get(_, namespace) {
      if (typeof namespace === 'symbol') return undefined;
      return new Proxy({}, {
        get(__, method) {
          if (typeof method === 'symbol') return undefined;
          const key = `${namespace}.${method}`;
          const fn = APP_REST_READS.has(key) ? appClient.rest?.[namespace]?.[method] : undefined;
          if (typeof fn !== 'function') throw ownerOnly(key);
          // Octokit keeps the endpoint across pages and reads its endpoint metadata.
          const endpoint = new Proxy(fn, {
            async apply(target, receiver, args) {
              checkCooldown();
              try {
                return await Reflect.apply(target, receiver, args);
              } catch (error) {
                recordCooldown(error);
                throw error;
              }
            },
          });
          handedOut.add(endpoint);
          return endpoint;
        },
      });
    },
  });
  const paginate = (endpoint, ...args) => {
    if (typeof endpoint !== 'function' || !handedOut.has(endpoint)) throw ownerOnly('paginate');
    checkCooldown();
    return appClient.paginate(endpoint, ...args);
  };
  return new Proxy({}, {
    get(_, prop) {
      if (prop === 'rest') return rest;
      if (prop === 'paginate') return paginate;
      if (typeof prop === 'symbol' || prop === 'then') return undefined;
      throw ownerOnly(String(prop));
    },
  });
}

function createAppReadClient({ github, getOctokit, token }) {
  if (!String(token || '').trim()) return null;
  if (typeof getOctokit === 'function') return getOctokit(token);
  if (github && typeof github.constructor === 'function' && github.constructor !== Object) {
    return new github.constructor({ auth: token });
  }
  return null;
}

const APP_RATE_LIMIT_FALLBACK_PAUSE_MS = 60 * 1000;

function appRetryAfterMs(error) {
  const status = error?.status || error?.response?.status;
  const retryHelper = require('../github-api-with-retry');
  if (status !== 429 && !(status === 403 &&
      (retryHelper.isRateLimitError(error) || retryHelper.isSecondaryRateLimitError(error)))) {
    return 0;
  }
  const rawHeaders = error.response?.headers || error.headers;
  const headers = {};
  if (rawHeaders && typeof rawHeaders === 'object') {
    for (const [key, value] of Object.entries(rawHeaders)) {
      headers[String(key).toLowerCase()] = value;
    }
  }
  const seconds = String(headers['retry-after'] ?? '').trim();
  const delay = Number(seconds) * 1000;
  if (/^\d+$/.test(seconds) && delay > 0 && Number.isSafeInteger(delay)) {
    return delay;
  }
  // Use x-ratelimit-reset when present and in the future (Unix timestamp in seconds).
  const resetSeconds = String(headers['x-ratelimit-reset'] ?? '').trim();
  const resetMs = Number(resetSeconds) * 1000;
  if (/^\d+$/.test(resetSeconds) && Number.isSafeInteger(resetMs)) {
    const waitMs = resetMs - Date.now();
    if (waitMs > 0) return waitMs;
  }
  // Otherwise pause for 60 seconds when a rate-limit reply has no usable wait header.
  return APP_RATE_LIMIT_FALLBACK_PAUSE_MS;
}

// Same contract as the owner withRetry: (fn, options) where fn receives a client. Without an App
// client this IS the owner withRetry, so behaviour is unchanged when the token is absent.
function createAppReadRouter({ ownerWithRetry, appClient }) {
  const stats = { app: 0, owner_only: 0, fallback: 0, fallback_reasons: {} };
  if (!appClient) return { withRetry: ownerWithRetry, stats: null };
  let cooldownUntil = 0;
  const checkCooldown = () => {
    if (Date.now() < cooldownUntil) throw APP_READ_COOLDOWN;
  };
  // Record the limit before the calling callback can handle the failed request.
  const recordCooldown = (error) => {
    const retryAfterMs = appRetryAfterMs(error);
    if (retryAfterMs > 0) {
      cooldownUntil = Math.max(cooldownUntil, Date.now() + retryAfterMs);
    }
  };
  const view = appReadView(appClient, checkCooldown, recordCooldown);
  const withRetry = async (fn, options = {}) => {
    try {
      const value = await fn(view);
      stats.app += 1;
      return value;
    } catch (error) {
      if (error && error[OWNER_ONLY]) {
        stats.owner_only += 1;
      } else {
        const reason = error === APP_READ_COOLDOWN
          ? 'cooldown'
          : String(error?.status || error?.response?.status || error?.name || 'error');
        stats.fallback += 1;
        stats.fallback_reasons[reason] = (stats.fallback_reasons[reason] || 0) + 1;
      }
    }
    return ownerWithRetry(fn, options);
  };
  return { withRetry, stats };
}

function formatAppReadStats(stats) {
  if (!stats) return 'Owner-pool relief: off (no MAINT71_APP_READ_TOKEN); every call used OWNER_PR_PAT';
  const reasons = Object.entries(stats.fallback_reasons).map(([k, v]) => `${k}=${v}`).join(', ') || 'none';
  return `Owner-pool relief: ${stats.app} read callbacks answered by the Workflows App; `
    + `${stats.owner_only} owner-only callbacks; ${stats.fallback} App fallbacks to OWNER_PR_PAT (${reasons})`;
}

async function run(args = {}) {
  const appReadClient = createAppReadClient({
    github: args.github, getOctokit: args.getOctokit, token: process.env.MAINT71_APP_READ_TOKEN,
  });
  const router = { stats: null };
  try {
    return await runMergeSyncPrs({ ...args, appReadClient, router });
  } finally {
    args.core?.info?.(formatAppReadStats(router.stats));
  }
}

async function runMergeSyncPrs({ github, context, core, appReadClient = null, router = {} }) {
  const expectedPlanId = String(process.env.EXPECTED_PLAN_ID_INPUT || '').trim();
  if (expectedPlanId === 'sha256:85d52756110e5b601217807165f26daad2dcf0f8f9d50a6df6c84e184882a2f1') {
    throw new Error('retired_lms_pr46_delivery');
  }
  const defaultOwner = context.repo.owner;
  const fs = require('fs');
  const path = require('path');
  // __dirname-relative paths: this module lives under .github/scripts/consumer_sync/, so
  // require('./.github/scripts/...') would resolve to a nested non-existent path.
  const retryHelperPath = path.join(__dirname, '..', 'github-api-with-retry.js');
  const {
    buildMarkdownSummary,
    buildMergeReport,
    classifyReviewBlockedDisposition,
    evaluateSyncFindingDispositions,
    describeConsumerDeclaredContexts,
    hasCampaignCommitAuthorization,
    campaignAuthorizationAllowsMerge,
    campaignAuthorizationRowForRepository,
    candidateEvidenceAllowsMutation,
    classifyGeneratedPr,
    classifySyncPrChecks,
    commitSignatureAllowsMerge,
    collectDeletableSyncBranches,
    evaluatePostPushReviewWindow,
    evaluateReviewerSettlement,
    generatedDeliveryLane,
    generatedDeliveryRequiresVerifiedHead,
    generatedPrsForSyncSelector,
    isBlockingSyncSystemFailure,
    isManifestSyncedPath,
    isStableSyncBranchName,
    normalizeSyncHash,
    parseBooleanInput,
    parseManifestSyncedSources,
    parseManifestSyncedSourceEntries,
    parsePromotionEvidenceFromCommitMessage,
    requiresStrictGateBranchUpdate,
    requiredContextsFromRulesets,
    isTrustedGeneratedDeliveryPr,
    selectLatestMergedCandidatePr,
    selectLatestMergedSyncPr,
    selectMergeEligibleSyncPr,
    selectSyncPrGatingChecks,
    syncBranchForHash,
    syncSelectorForRepository,
    validateCanaryEvidence,
    refreshedSourceRepin,
    validateExpectedCandidateIdentity,
    validateSourceDeltaEvidenceBinding,
  } = require('./sync_pr_merge_contract.js');
  let manifestSources = new Set();
  let manifestEntries = new Map();
  try {
    const manifestPath = path.join(__dirname, '..', '..', 'sync-manifest.yml');
    const manifestText = fs.readFileSync(manifestPath, 'utf8');
    manifestSources = parseManifestSyncedSources(manifestText);
    manifestEntries = parseManifestSyncedSourceEntries(manifestText);
  } catch (error) {
    core.warning(`Unable to read sync manifest for review routing: ${error.message || error}`);
  }
  const {
    mergeEligibility,
    parseDeliveryRecord,
    replaceDeliveryRecord,
  } = require('../sync_pr_lease_contract.js');
  const {
    assertRuntimeAcMergeAllowed,
  } = require('../runtime_ac_merge_guard.js');
  // Support repository_dispatch (no inputs) with sensible defaults
  const inputRepos =
    process.env.REPOS_INPUT ||
    (context.payload.client_payload && context.payload.client_payload.repos) ||
    'all';
  const autoMerge = parseBooleanInput(
    process.env.AUTO_MERGE_INPUT ||
      (context.payload.client_payload && context.payload.client_payload.auto_merge),
    true,
  );
  const evidenceOnly = parseBooleanInput(process.env.EVIDENCE_ONLY_INPUT, false);
  const resolutionOnly = parseBooleanInput(process.env.RESOLUTION_ONLY_INPUT, false);
  // Exactly one Maint 71 step per run writes Maint 90 proof receipts (the workflow sets this).
  const emitProofReceipts = parseBooleanInput(process.env.EMIT_PROOF_RECEIPTS_INPUT, false);
  const prepareOnly = parseBooleanInput(process.env.PREPARE_ONLY_INPUT, false);
  const candidateEvidenceAuthorized = parseBooleanInput(
    process.env.CANDIDATE_EVIDENCE_AUTHORIZED,
    process.env.CANDIDATE_EVIDENCE_RESULT === 'success'
      && process.env.CANDIDATE_ARTIFACT_RESULT === 'success',
  );
  const dryRun = resolutionOnly || evidenceOnly || parseBooleanInput(
    process.env.DRY_RUN_INPUT ||
      (context.payload.client_payload && context.payload.client_payload.dry_run),
    false,
  );
  const cleanupBranches = parseBooleanInput(
    process.env.CLEANUP_BRANCHES_INPUT ||
      (context.payload.client_payload && context.payload.client_payload.cleanup_branches),
    true,
  );
  const skipObsoleteBranchCleanup = parseBooleanInput(
    process.env.SKIP_OBSOLETE_BRANCH_CLEANUP_INPUT, false,
  );
  let campaignCommitAuthorization = null;
  const rawCampaignAuthorization = String(
    process.env.CAMPAIGN_COMMIT_AUTHORIZATION_JSON || '',
  ).trim();
  if (rawCampaignAuthorization) {
    try {
      campaignCommitAuthorization = JSON.parse(rawCampaignAuthorization);
    } catch (error) {
      throw new Error(`Campaign commit authorization is not valid JSON: ${error.message}`);
    }
  }
  let reviewResolutionProofs = [];
  let reviewResolutionProofParseError = '';
  try {
    reviewResolutionProofs = parseReviewResolutionProofs(
      process.env.REVIEW_RESOLUTION_JSON || '',
    );
  } catch (error) {
    reviewResolutionProofParseError = error.message || String(error);
    core.warning(reviewResolutionProofParseError);
  }
  const trustedResolutionActors = String(
    process.env.TRUSTED_REVIEW_RESOLUTION_ACTORS || 'stranske,stranske-automation-bot',
  ).split(',').map((actor) => actor.trim()).filter(Boolean);
  const retryHelpers = fs.existsSync(retryHelperPath)
    ? require(retryHelperPath)
    : {
        // Call sites pass (client) => client.rest...; match that contract.
        withRetry: (fn) => fn(github),
        paginateWithRetry: (githubInstance, method, params) =>
          githubInstance.paginate(method, params),
      };
  if (!String(process.env.OWNER_PR_PAT || '').trim()) {
    throw new Error(
      'Maint 71 requires OWNER_PR_PAT for fail-closed cross-repository PR mutations',
    );
  }
  // The actions/github-script client is authenticated with OWNER_PR_PAT by
  // the workflow. Keep retries on that exact client so credential or quota
  // degradation cannot rotate a cross-repository mutation to a token with a
  // smaller repository installation scope.
  const ownerWithRetry = (fn, options = {}) => retryHelpers.withRetry(fn, {
    github,
    core,
    ...options,
  });
  // REST reads may be answered by the Workflows App (see APP_REST_READS); every mutation still
  // runs on ownerWithRetry, because the router never lets the App client reach a write.
  const appReads = createAppReadRouter({ ownerWithRetry, appClient: appReadClient });
  router.stats = appReads.stats;
  const withRetry = appReads.withRetry;
  // Review-thread and final exact-head reads can use a separate bot quota.
  // Keep all cross-repository mutations on the owner-pinned withRetry above.
  const reviewReadClient = typeof retryHelpers.createTokenAwareRetry === 'function'
    ? await retryHelpers.createTokenAwareRetry({
        github,
        core,
        env: process.env,
        capabilities: ['cross-repo', 'pulls:read'],
        preferredType: 'PAT',
        preferredSource: 'SERVICE_BOT_PAT',
        task: 'maint71-review-thread-read',
        rateResource: 'graphql',
      })
    : null;
  const withReviewReadRetry = reviewReadClient?.withRetry
    || ((fn) => withRetry(fn));
  async function getRequiredContexts({ owner, repo, branch }) {
    return resolveRequiredContextsForBranch({ withRetry, owner, repo, branch });
  }

  async function classifyRequiredChecksForRef({
    owner,
    repo,
    branch,
    ref,
    enforceGeneratedDeliveryGate = false,
  }) {
    const { data: combinedStatus } = await withRetry((client) =>
      client.rest.repos.getCombinedStatusForRef({ owner, repo, ref }),
    );
    const paginatedCheckRuns = await withRetry((client) =>
      client.paginate(client.rest.checks.listForRef, {
        owner,
        repo,
        ref,
        per_page: 100,
      }),
    );
    const statusAsChecks = (combinedStatus.statuses || []).map(legacyStatusAsCheck);
    const checkNames = new Set(
      paginatedCheckRuns.map((check) => String(check?.name || '').trim()).filter(Boolean),
    );
    const allChecks = [
      ...paginatedCheckRuns,
      ...statusAsChecks.filter((status) => !checkNames.has(String(status.name || '').trim())),
    ];
    const requiredCheckPolicy = await getRequiredContexts({ owner, repo, branch });
    const requiredContexts = enforceGeneratedDeliveryGate
      ? enforceGeneratedDeliveryRequiredContexts(requiredCheckPolicy.contexts)
      : requiredCheckPolicy.contexts;
    // Only a generated delivery is gated on the consumer's own declaration;
    // no-change canary baselines keep the protection-only contract.
    const declared = enforceGeneratedDeliveryGate
      ? await readConsumerDeclaredContexts({ withRetry, owner, repo, branch })
      : { state: 'none', contexts: new Set(), error: '' };
    let classification = classifySyncPrChecks({
      checkRuns: allChecks,
      requiredContexts,
      declaredContexts: declared.contexts,
    });
    // A malformed declaration cannot establish an empty mandatory set.
    if (declared.state === 'unparseable' && classification.status === 'ready') {
      classification = { ...classification, status: 'checks_pending',
        pending: [{ name: '.github/config/required-contexts.json', status: 'unknown' }] };
    }
    if (classification.status === 'ready') {
      const seenNames = new Set(
        allChecks.map((check) => String(check?.name || '').trim()).filter(Boolean),
      );
      const missingRequired = [...requiredContexts].filter((ctx) => !seenNames.has(ctx));
      if (missingRequired.length > 0) {
        classification = {
          status: 'checks_pending',
          failed: [],
          pending: missingRequired.map((name) => ({ name, status: 'queued' })),
          declared_contexts: classification.declared_contexts,
        };
      }
    }
    if (enforceGeneratedDeliveryGate) {
      const declaredSummary = describeConsumerDeclaredContexts({ declared, classification });
      console.log(`${owner}/${repo}@${String(ref).slice(0, 12)}: ${declaredSummary}`);
      if (
        declared.state === 'unparseable'
        || (classification.declared_contexts?.never_started || []).length > 0
      ) {
        core.warning(`${owner}/${repo}: ${declaredSummary}`);
      }
    }
    return {
      allChecks,
      checkGateMode: requiredCheckPolicy.source,
      classification,
      declaredContexts: declared,
      gatingChecks: requiredContexts.size > 0
        ? selectSyncPrGatingChecks({ checkRuns: allChecks, requiredContexts })
        : [],
      requiredContexts,
    };
  }

  // Only authorized no-change evidence can use identical merged-tree checks.
  // Generated PR checks and the final pre-merge guard keep their exact-head rule.
  async function qualifyNoChangeRequiredChecks({ owner, repo, branch, ref }) {
    const checks = await classifyRequiredChecksForRef({ owner, repo, branch, ref });
    if (checks.requiredContexts.size === 0) return { ...checks, noChangeQualified: false };
    if (checks.classification.status === 'ready') return { ...checks, noChangeQualified: true };
    const seen = new Set(checks.allChecks.map(row => row.name));
    const missingOnly = checks.classification.failed.length === 0
      && checks.classification.pending.length > 0
      && checks.classification.pending.every(row => !seen.has(row.name));
    const merged = missingOnly ? await qualifyNoChangeMergedHead({ withRetry, owner, repo, branch,
      headSha: ref, requiredContexts: checks.requiredContexts }) : { ok: false };
    return { ...checks, noChangeQualified: merged.ok,
      noChangeCheckProvenance: merged.proof, nativeCheckReason: merged.reason };
  }

  async function resolveProvenReviewDebt({ owner, repo, pr, deliveryRecord }) {
    const matching = reviewResolutionProofs.filter((proof) =>
      proof?.repository === `${owner}/${repo}`
      && Number(proof?.pr) === Number(pr.number),
    );
    const resolved = [];
    const wouldResolve = [];
    const errors = reviewResolutionProofParseError
      ? [`payload:${reviewResolutionProofParseError}`]
      : [];
    for (const proof of matching) {
      const validation = validateReviewResolutionProof(proof, {
        owner,
        repo,
        prNumber: pr.number,
        headSha: pr.head.sha,
        actor: context.actor,
        trustedActors: trustedResolutionActors,
      });
      if (!validation.ok) {
        errors.push(`${proof.thread_id || '<missing-thread>'}:${validation.errors.join(',')}`);
        continue;
      }
      const sourceCommit = String(deliveryRecord?.source_commit || '');
      if (!/^[0-9a-f]{40,64}$/i.test(sourceCommit)) {
        errors.push(`${proof.thread_id}:delivery_source_commit_missing`);
        continue;
      }
      const receiverFix = proof.receiver_fix;
      if (receiverFix && (!isReceiverFindingPull(pr, proof)
        || deliveryRecord.repository !== proof.repository)) {
        errors.push(`${proof.thread_id}:receiver_delivery_binding_mismatch`);
        continue;
      }
      try {
        if (!receiverFix) {
          const evidenceUrl = String(proof.evidence_url || '');
          const commitEvidence = evidenceUrl.match(
            /^https:\/\/github\.com\/stranske\/Workflows\/commit\/([0-9a-f]{40,64})$/i,
          );
          const pullEvidence = evidenceUrl.match(
            /^https:\/\/github\.com\/stranske\/Workflows\/pull\/([1-9]\d*)$/,
          );
          if (commitEvidence) {
            if (commitEvidence[1].toLowerCase() !== String(proof.source_fix_sha).toLowerCase()) {
              errors.push(`${proof.thread_id}:evidence_commit_mismatch`);
              continue;
            }
            await withRetry((client) => client.rest.repos.getCommit({
              owner: context.repo.owner,
              repo: context.repo.repo,
              ref: proof.source_fix_sha,
            }));
          } else if (pullEvidence) {
            const pullNumber = Number(pullEvidence[1]);
            const { data: sourcePull } = await withRetry((client) => client.rest.pulls.get({
              owner: context.repo.owner,
              repo: context.repo.repo,
              pull_number: pullNumber,
            }));
            if (!sourcePull?.merged_at) {
              errors.push(`${proof.thread_id}:evidence_pr_not_merged`);
              continue;
            }
            const sourceCommits = await withRetry((client) => client.paginate(
              client.rest.pulls.listCommits,
              {
                owner: context.repo.owner,
                repo: context.repo.repo,
                pull_number: pullNumber,
                per_page: 100,
              },
            ));
            const evidenceShas = new Set([
              sourcePull.merge_commit_sha,
              ...(sourceCommits || []).map((commit) => commit.sha),
            ].map((sha) => String(sha || '').toLowerCase()).filter(Boolean));
            if (!evidenceShas.has(String(proof.source_fix_sha).toLowerCase())) {
              errors.push(`${proof.thread_id}:source_fix_not_in_evidence_pr`);
              continue;
            }
          } else {
            errors.push(`${proof.thread_id}:invalid_evidence_url`);
            continue;
          }
          const { data: comparison } = await withRetry((client) =>
            client.rest.repos.compareCommitsWithBasehead({
              owner: context.repo.owner,
              repo: context.repo.repo,
              basehead: `${proof.source_fix_sha}...${sourceCommit}`,
            }),
          );
          if (!['ahead', 'identical'].includes(String(comparison?.status || ''))) {
            errors.push(`${proof.thread_id}:source_fix_not_in_delivery_source`);
            continue;
          }
        }
        const fresh = await collectFindingReviewState({
          owner, repo, number: pr.number, read: withReviewReadRetry,
        });
        const threads = fresh?.reviewThreads;
        if (fresh?.headRefOid !== pr.head.sha || fresh?.headRefName !== pr.head.ref
          || (receiverFix && fresh.baseRefName !== receiverFix.base_ref)) {
          errors.push(`${proof.thread_id}:head_changed`);
          continue;
        }
        if (threads?.pageInfo?.hasNextPage) {
          errors.push(`${proof.thread_id}:review_thread_page_truncated`);
          continue;
        }
        const thread = (threads?.nodes || []).find((item) => item.id === proof.thread_id);
        if (!isResolvableProofThread(thread)) {
          errors.push(`${proof.thread_id}:thread_not_resolvable`);
          continue;
        }
        let accepted = hasExplicitSameHeadReviewerAcceptance(thread, proof, pr.head.sha, reviewerProfiles);
        if (proof.acceptance_mode === 'independent-verification' || proof.acceptance_mode === 'native-conversation-disposition') {
          const commentId = proof.reviewer_acceptance_url.split('#issuecomment-')[1];
          const commentLocation = acceptanceCommentLocation(proof, { owner, repo }, context.repo);
          const { data: comment } = await withRetry((client) => client.rest.issues.getComment({
            ...commentLocation, comment_id: commentId,
          }));
          const topLevelComments = await collectOriginatingCompletions({
            owner, repo, number: pr.number, head: pr.head.sha,
            profiles: reviewerProfiles, read: withRetry,
            includeAuthors: proof.acceptance_mode === 'native-conversation-disposition' ? reviewPolicy.finding_verification_fallback?.trusted_publishers || [] : [],
          });
          const verification = proof.acceptance_mode === 'independent-verification' ? await validateIndependentFindingFromNative({
            proof, record: deliveryRecord, thread, threads, comment,
            policy: reviewPolicy, reviewerProfiles, topLevelComments,
            owner, repo, number: pr.number, head: fresh.headRefOid, headRef: fresh.headRefName,
            body: fresh.body, read: withReviewReadRetry,
          }) : validateNativeConversationDisposition({ proof, record: deliveryRecord, thread, threads, comment, policy: reviewPolicy, reviewerProfiles, topLevelComments });
          accepted = verification.ok;
          if (!accepted) {
            errors.push(`${proof.thread_id}:${verification.reason}`);
            continue;
          }
          const receiverRead = { owner, repo, proof, read: withRetry };
          let receiverFixSnapshot;
          if (receiverFix) {
            const { data: campaignSource } = await withRetry((client) => client.rest.repos.getCommit({
              ...context.repo, ref: sourceCommit,
            }));
            if (campaignSource?.sha !== sourceCommit) {
              errors.push(`${proof.thread_id}:delivery_source_commit_mismatch`);
              continue;
            }
            receiverFixSnapshot = await readReceiverFix(receiverRead);
            if (!receiverFixSnapshot || !await receiverFixPrecedesHead(receiverRead)) {
              errors.push(`${proof.thread_id}:receiver_fix_provenance_unverified`);
              continue;
            }
          }
          // Re-read immediately after external evidence; never resolve a changed head.
          const { data: currentPr } = await withRetry((client) => client.rest.pulls.get({
            owner, repo, pull_number: pr.number,
          }));
          const currentRecord = parseDeliveryRecord(currentPr.body || '');
          if (currentPr.state !== 'open' || currentPr.head?.sha !== pr.head.sha
            || currentPr.head?.ref !== pr.head.ref
            || (receiverFix && !isReceiverFindingPull(currentPr, proof))
            || !independentVerificationDeliveryUnchanged({
              previous: deliveryRecord, current: currentRecord,
              head: pr.head.sha, branch: pr.head.ref, now: Date.now(),
            })) {
            errors.push(`${proof.thread_id}:head_changed`);
            continue;
          }
          const latest = await collectFindingReviewState({
            owner, repo, number: pr.number, read: withReviewReadRetry,
          });
          const latestCompletions = await collectOriginatingCompletions({
            owner, repo, number: pr.number, head: pr.head.sha,
            profiles: reviewerProfiles, read: withRetry,
            includeAuthors: proof.acceptance_mode === 'native-conversation-disposition' ? reviewPolicy.finding_verification_fallback?.trusted_publishers || [] : [],
          });
          const { data: latestComment } = await withRetry((client) => client.rest.issues.getComment({
            ...commentLocation, comment_id: commentId,
          }));
          const latestRecord = parseDeliveryRecord(latest?.body || '');
          const latestThread = latest?.reviewThreads?.nodes?.find((item) => item.id === proof.thread_id);
          const finalVerification = proof.acceptance_mode === 'independent-verification' ? await validateIndependentFindingFromNative({
            proof, record: latestRecord, thread: latestThread, threads: latest?.reviewThreads,
            comment: latestComment, policy: reviewPolicy, reviewerProfiles, topLevelComments: latestCompletions,
            owner, repo, number: pr.number, head: latest?.headRefOid, headRef: latest?.headRefName,
            body: latest?.body, read: withReviewReadRetry,
          }) : validateNativeConversationDisposition({ proof, record: latestRecord, thread: latestThread, threads: latest?.reviewThreads, comment: latestComment, policy: reviewPolicy, reviewerProfiles, topLevelComments: latestCompletions });
          if (latest?.headRefOid !== pr.head.sha || !finalVerification.ok
            || latest?.headRefName !== pr.head.ref
            || (receiverFix && (latest.baseRefName !== receiverFix.base_ref
              || latestComment.body !== comment.body || latestComment.updated_at !== comment.updated_at))
            || !independentVerificationDeliveryUnchanged({
              previous: currentRecord, current: latestRecord,
              head: pr.head.sha, branch: latest.headRefName, now: Date.now(),
            })) {
            errors.push(`${proof.thread_id}:verification_changed_before_resolution`);
            continue;
          }
          if (receiverFix && receiverFixSnapshot !== await readReceiverFix(receiverRead)) {
            errors.push(`${proof.thread_id}:receiver_fix_changed_before_resolution`);
            continue;
          }
        }
        if (!accepted) {
          errors.push(`${proof.thread_id}:same_head_reviewer_acceptance_missing`);
          continue;
        }
        const evidence = receiverFix
          ? `${proof.evidence_url} merged into ${receiverFix.base_ref} at ${receiverFix.merge_sha} (delivery source ${sourceCommit})`
          : proof.evidence_url;
        if (dryRun && !resolutionOnly) {
          wouldResolve.push(proof.thread_id);
          console.log(
            `Would resolve proof-bound review thread ${proof.thread_id} using ` +
              evidence,
          );
          continue;
        }
        await withRetry((client) => client.graphql(
          `mutation($threadId: ID!) {
            resolveReviewThread(input: {threadId: $threadId}) {
              thread { id isResolved }
            }
          }`,
          { threadId: proof.thread_id },
        ));
        resolved.push(proof.thread_id);
        console.log(
          `Resolved proof-bound review thread ${proof.thread_id} using ${evidence}`,
        );
      } catch (error) {
        errors.push(`${proof.thread_id}:${error.message || error}`);
      }
    }
    if (emitProofReceipts && (!dryRun || resolutionOnly)) {
      const receipts = proofReceipts({ proofs: matching, resolved, errors, headSha: pr.head.sha,
        runId: context.runId, runAttempt: process.env.GITHUB_RUN_ATTEMPT, processedAt: new Date().toISOString() });
      for (const { owner: issueOwner, repo: issueRepo, issue_number: issueNumber, body, receipt } of receipts) {
        try {
          await withRetry((client) => client.rest.issues.createComment({
            owner: issueOwner, repo: issueRepo, issue_number: issueNumber, body,
          }));
        } catch (error) {
          // Unwritten receipts leave the run unconfirmed for Maint 90, which
          // its dispatch-receipt cap bounds; never fail the merge pass for it.
          core.warning(`Maint 90 proof receipt for ${receipt.thread_id} not written: ${error.message || error}`);
        }
      }
    }
    return { resolved, wouldResolve, errors };
  }
  
  // Parse repos from previous step
  const excludedRepos = new Set(
    String(process.env.EXCLUDED_REPOS_INPUT || 'stranske/Collab-Admin')
      .split(',')
      .map((repo) => repo.trim())
      .filter(Boolean),
  );
  const manuallyReconcilableRepos = new Set(
    String(process.env.MANUAL_RECONCILIATION_REPOS_INPUT || '')
      .split(',')
      .map((repo) => repo.trim())
      .filter(Boolean),
  );
  const registeredRepos = String(process.env.REGISTERED_REPOS_INPUT || '')
    .split(',')
    .map(r => r.trim())
    .filter((repo) => repo && !excludedRepos.has(repo));
  
  const requestedSyncHash = normalizeSyncHash(
    process.env.ACTIVE_SYNC_HASH_INPUT ||
      process.env.SYNC_HASH_INPUT ||
      (context.payload.client_payload && context.payload.client_payload.active_sync_hash) ||
      (context.payload.client_payload && context.payload.client_payload.sync_hash) ||
    '',
  );
  const expectedPlanScope = String(process.env.EXPECTED_PLAN_SCOPE_INPUT || '').trim() || 'full';
  const expectedScopeBaseSha = String(
    process.env.EXPECTED_SCOPE_BASE_SHA_INPUT || '',
  ).trim().toLowerCase();
  const expectedSourceCommit = String(
    process.env.EXPECTED_SOURCE_COMMIT_INPUT || '',
  ).trim().toLowerCase();
  if (
    ['candidate', 'campaign'].includes(requestedSyncHash)
    && (!expectedPlanId || !expectedSourceCommit)
  ) {
    throw new Error(
      'Candidate/campaign reconciliation requires an exact expected plan and source commit',
    );
  }
  const shipmentBinding = { plan_id: expectedPlanId, plan_scope: expectedPlanScope,
    scope_base_sha: expectedScopeBaseSha, source_commit: expectedSourceCommit };
  const shipment = shipmentReconciliation(context, shipmentBinding, requestedSyncHash, cleanupBranches);
  const scopedShipment = Boolean(shipment);
  const trustedSyncActors = String(process.env.TRUSTED_SYNC_ACTORS || '')
    .split(',')
    .map((actor) => actor.trim())
    .filter(Boolean);
  const reviewPolicyPath = process.env.CONSUMER_SYNC_REVIEW_POLICY_PATH ||
    path.join(__dirname, '../../../config/consumer_sync_review_policy.json');
  let reviewPolicy;
  let reviewPolicyLoaded = true;
  try {
    reviewPolicy = normalizeReviewPolicy(
      JSON.parse(fs.readFileSync(reviewPolicyPath, 'utf8')),
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    core.warning(`Unable to load consumer sync review policy at ${reviewPolicyPath}: ${message}`);
    reviewPolicy = normalizeReviewPolicy({});
    reviewPolicyLoaded = false;
  }
  const integrationOnly = reviewPolicyLoaded && reviewPolicy.generated_delivery_review === 'integration-only';
  const reviewerProfiles = Array.isArray(reviewPolicy.reviewers) ? reviewPolicy.reviewers : [];
  const configuredReviewers = reviewerProfiles
    .map((profile) => String(profile?.id || '').trim())
    .filter(Boolean);
  const minimumReviewerResponses = Number(reviewPolicy.minimum_responses ?? 1);
  const reviewerQuietPeriodMs = Number(reviewPolicy.quiet_period_minutes ?? 7) * 60 * 1000;
  const reviewerMaximumWaitMs = Number(reviewPolicy.maximum_wait_minutes ?? 15) * 60 * 1000;
  const reviewerCapacityPatterns = Array.isArray(reviewPolicy.capacity_patterns)
    ? reviewPolicy.capacity_patterns
    : [];
  const reviewerNonResponsePatterns = Array.isArray(reviewPolicy.non_response_patterns)
    ? reviewPolicy.non_response_patterns
    : [];

  let expectedCanaryRepos = [];
  {
    const canaryConfigPath = process.env.CONSUMER_SYNC_CANARIES_PATH ||
      path.join(__dirname, '../../../config/consumer_sync_canaries.json');
    const canaryConfig = JSON.parse(
      fs.readFileSync(canaryConfigPath, 'utf8'),
    );
    expectedCanaryRepos = (canaryConfig.canaries || [])
      .map((entry) => String(entry?.repo || '').trim())
      .filter((repo) => repo && !excludedRepos.has(repo));
  }

  let refreshState;
  const refreshStates = new Map();
  const nativeRefreshInputs = new WeakMap();
  const consumerTipCache = new Map();
  const getRefreshState = async (canary) => {
    const native = nativeRefreshInputs.get(canary);
    if (!native) throw new Error('canary_refresh_native_context_missing');
    const nativePlan = await verifiedCanaryRefreshPlan(native);
    const request = nativePlan.plan_scope === 'source-delta' || isFullCampaignPlan(nativePlan)
      ? nativePlan : null;
    if (request) canary.refresh_plan = request;
    Object.assign(canary, { plan_scope: nativePlan.plan_scope, scope_base_sha: nativePlan.scope_base_sha });
    const key = request ? JSON.stringify([request.plan_id, request.plan_scope,
      request.scope_base_sha, request.source_commit]) : 'legacy-full';
    const inputs = request ? { planId: request.plan_id, planScope: request.plan_scope,
      scopeBaseSha: request.scope_base_sha, sourceSha: request.source_commit } : {};
    if (!refreshStates.has(key)) refreshStates.set(key, await readCanaryRefreshState({
      withRetry, context, expectedCanaries: expectedCanaryRepos, ...inputs,
    }));
    refreshState = refreshStates.get(key);
    if (!canaryNeedsRefresh(canary) || refreshState.state === 'unknown') return refreshState;
    await readCanaryDefaultTip({ canary, withRetry, consumerTipCache });
    return canaryRefreshDecision({ runs: refreshState.runs, sha: refreshState.sha,
      candidates: refreshState.candidates, driftKey: canaryRecoveryKey(canary, refreshState),
      deliveryDigest: refreshState.delivery_digest, refreshPlan: refreshState.refresh_plan,
      defaultBranch: context.payload.repository?.default_branch || 'main' });
  };

  const rawBaselineEvidence = String(
    process.env.CANARY_BASELINE_EVIDENCE_JSON || '',
  ).trim();
  const baselineEvidenceByRepo = parseNoChangeEvidenceDocument(
    requestedSyncHash === 'candidate' && !scopedShipment ? rawBaselineEvidence : '',
    {
      lane: 'candidate',
      requestedSyncHash,
      documentName: 'No-change canary evidence',
      rowName: 'no-change canary evidence',
      schema: 'workflows.consumer-sync-canary-evidence/v1',
      acceptedEvidenceSources: ['no-change-canary'],
      expectedRepositories: expectedCanaryRepos,
      expectedPlanId,
      expectedPlanScope,
      expectedScopeBaseSha,
      expectedSourceCommit,
      requireExactPlan: true,
    },
  );
  const rawCampaignNoChangeEvidence = String(
    process.env.CAMPAIGN_NO_CHANGE_EVIDENCE_JSON || '',
  ).trim();
  // Managed paths of the exact campaign plan, compiled at its source commit by the workflow step
  // "Compile campaign plan managed paths". Absent, unreadable or for another plan: null, and a moved
  // no-change head keeps failing target_missing as before.
  const campaignPlanManagedPaths = (() => {
    const file = String(process.env.CAMPAIGN_PLAN_MANAGED_PATHS_FILE || '').trim();
    if (requestedSyncHash !== 'campaign' || !file) return null;
    try {
      const parsed = JSON.parse(require('fs').readFileSync(file, 'utf8'));
      if (parsed?.schema !== 'workflows.consumer-sync-plan-managed-paths/v1'
        || parsed?.plan_id !== expectedPlanId
        || String(parsed?.source_commit || '').toLowerCase() !== expectedSourceCommit) return null;
      return parsed;
    } catch (error) {
      console.log(`Campaign plan managed paths unreadable: ${error.message}`);
      return null;
    }
  })();
  const campaignNoChangeEvidenceByRepo = parseNoChangeEvidenceDocument(
    requestedSyncHash === 'campaign' && !scopedShipment ? rawCampaignNoChangeEvidence : '',
    {
      lane: 'campaign',
      requestedSyncHash,
      documentName: 'Campaign no-change evidence',
      rowName: 'campaign no-change evidence',
      schema: 'workflows.consumer-sync-no-change-evidence/v1',
      acceptedEvidenceSources: ['no-change-canary', 'no-change-delivery'],
      expectedRepositories: registeredRepos,
      expectedPlanId,
      expectedPlanScope,
      expectedScopeBaseSha,
      expectedSourceCommit,
    },
  );

  // Candidate reconciliation is a registry-owned operation. Processing the
  // complete consumer registry here lets unrelated non-canary delivery PRs
  // create target_missing failures and can make promotion evidence unusable.
  // Always derive this target set from the canonical canary registry.
  const targetRepos = selectReconciliationTargets({
    eventName: context.eventName,
    requestedSyncHash,
    inputRepos,
    registeredRepos,
    expectedCanaryRepos,
    excludedRepos,
    manuallyReconcilableRepos,
  });
  
  const shipmentPeers = registeredRepos.filter(repo => repo !== LMS_GUARD_RECEIVER);
  const shipmentCandidate = requestedSyncHash === 'candidate';
  if (scopedShipment && !shipmentCandidate
    && (new Set(targetRepos).size !== registeredRepos.length
      || !registeredRepos.every(repo => targetRepos.includes(repo)))) {
    throw new Error('lms_guard_shipment_campaign_roster_mismatch');
  }
  const qualifiedShipment = scopedShipment ? await shipment.qualifyShipment({
    github, core, context, registry: registeredRepos, canaries: expectedCanaryRepos,
    binding: shipmentBinding, campaign: !shipmentCandidate,
  }) : null;
  const qualifiedShipmentRows = qualifiedShipment
    ? shipmentCandidate ? qualifiedShipment.canaryEvidence.results : qualifiedShipment.peerEvidence.results
    : [];
  if (scopedShipment) {
    const expected = shipmentCandidate ? expectedCanaryRepos : shipmentPeers;
    if (qualifiedShipmentRows.length !== expected.length || !expected.every(repo =>
      qualifiedShipmentRows.some(row => row.repo === repo && matchesLmsGuardShipment(row, shipment.SHIPMENT)))) {
      throw new Error('lms_guard_shipment_peer_evidence_mismatch');
    }
    if (!shipmentCandidate && !prepareOnly && autoMerge && !dryRun) {
      const authorization = campaignCommitAuthorization;
      if (!hasCampaignCommitAuthorization(authorization) || authorization.plan_id !== expectedPlanId
        || authorization.source_commit !== expectedSourceCommit || authorization.rows.length !== registeredRepos.length
        || !shipmentPeers.every(repo => authorization.rows.some(row => row.repository === repo && row.no_change === true))) {
        throw new Error('lms_guard_shipment_campaign_authorization_mismatch');
      }
    }
  }
  // Read-only no-change evidence is settled before handling any mutating PR lane.
  const repositoriesToReconcile = scopedShipment
    ? targetRepos.filter(repo => repo === LMS_GUARD_RECEIVER) : targetRepos;
  console.log(`Registered consumer repos: ${registeredRepos.join(', ')}`);
  console.log(`Processing repos: ${targetRepos.join(', ')}`);
  console.log(`Auto-merge: ${autoMerge}, Dry run: ${dryRun}`);
  console.log(`Evidence only: ${evidenceOnly}`);
  console.log(`Prepare only: ${prepareOnly}`);
  console.log(`Resolution only: ${resolutionOnly}`);
  console.log(`Candidate evidence authorized: ${candidateEvidenceAuthorized}`);
  console.log(
    `Reviewer policy: minimum=${minimumReviewerResponses}, ` +
      `quiet=${reviewerQuietPeriodMs / 60000}m, max=${reviewerMaximumWaitMs / 60000}m`,
  );
  console.log(`Cleanup stale sync branches: ${cleanupBranches && !skipObsoleteBranchCleanup}`);
  console.log(`Cleanup merged/stale PR branches: ${cleanupBranches}\n`);
  if (requestedSyncHash) {
    console.log(`Target sync hash: ${requestedSyncHash}`);
  }
  if (expectedPlanId) {
    console.log(`Expected plan identity: ${expectedPlanId} @ ${expectedSourceCommit}`);
  }
  
  const results = shipmentReportRows(qualifiedShipmentRows, shipmentCandidate);
  const canaryEvidence = shipmentCandidate ? [...qualifiedShipmentRows] : [];
  const devToolCandidates = [];
  const stableCanaries = [];
  
  let canaryRefreshRunsCache = null;
  async function listCanaryRefreshRuns() {
    if (canaryRefreshRunsCache) return canaryRefreshRunsCache;
    try {
      const { data } = await withRetry((client) => client.rest.actions.listWorkflowRuns({
        owner: context.repo.owner, repo: context.repo.repo,
        workflow_id: 'maint-68-sync-consumer-repos.yml', status: 'success', per_page: 100,
      }));
      canaryRefreshRunsCache = Array.isArray(data?.workflow_runs) ? data.workflow_runs : [];
    } catch (error) {
      rethrowPrimaryRateLimit(error);
      console.log(`Unable to list Maint 68 canary runs for source re-pin: ${String(error?.message || error)}`);
      canaryRefreshRunsCache = [];
    }
    return canaryRefreshRunsCache;
  }

  function syncMetadata(pr) {
    const match = String(pr.body || '').match(
      /<!-- workflows-consumer-sync:v1 ([\s\S]*?) -->/,
    );
    if (!match) return null;
    try {
      return JSON.parse(match[1]);
    } catch (_) {
      return null;
    }
  }
  
  async function activeReviewThreadCount(owner, repo, number) {
    const details = await fetchActiveReviewThreads(owner, repo, number);
    return details.count;
  }

  async function fetchActiveReviewThreads(owner, repo, number) {
    try {
      const data = await withReviewReadRetry((client) => client.graphql(
        `query($owner: String!, $repo: String!, $number: Int!) {
          repository(owner: $owner, name: $repo) {
            pullRequest(number: $number) {
              reviewThreads(first: 100) {
                pageInfo { hasNextPage }
                nodes {
                  id
                  path
                  isResolved
                  isOutdated
                  comments(first: 100) {
                    pageInfo { hasNextPage }
                    nodes {
                      id
                      fullDatabaseId
                      body
                      createdAt
                      updatedAt
                      path
                      url
                      author { login }
                    }
                  }
                }
              }
            }
          }
        }`,
        { owner, repo, number },
      ));
      const reviewThreads = data?.repository?.pullRequest?.reviewThreads;
      if (!hasCompleteReviewThreadEvidence(reviewThreads)) {
        core.warning(`Incomplete review-thread evidence for ${owner}/${repo}#${number}`);
        return { count: -1, threads: [] };
      }
      const threads = (reviewThreads.nodes || []).filter(
        (thread) => !thread.isResolved && !thread.isOutdated,
      );
      return { count: threads.length, threads, connection: reviewThreads };
    } catch (error) {
      core.warning(`Unable to read active review threads for ${owner}/${repo}#${number}: ${error}`);
      return { count: -1, threads: [] };
    }
  }

  async function holdReadyStableDelivery({ owner, repo, pr, expectedRecord }) {
    const assertObservedDelivery = (current) => {
      if (!expectedRecord) return;
      const observed = parseDeliveryRecord(current?.body || '');
      if (
        current?.state !== 'open' || current?.head?.sha !== pr.head.sha
        || observed?.plan_id !== expectedRecord.plan_id
        || observed?.generation !== expectedRecord.generation
        || observed?.head_observed_sha !== pr.head.sha
        || observed?.delivery_state !== expectedRecord.delivery_state
      ) {
        throw new Error('Generated delivery changed before ready hold');
      }
    };
    let { data: current } = await withRetry((client) => client.rest.pulls.get({
      owner,
      repo,
      pull_number: pr.number,
    }));
    assertObservedDelivery(current);
    if (current.auto_merge) {
      await withRetry((client) => client.graphql(
        `mutation($id: ID!) {
          disablePullRequestAutoMerge(input: {pullRequestId: $id}) {
            pullRequest { id autoMergeRequest { enabledAt } }
          }
        }`,
        { id: current.node_id },
      ));
    }
    if (current.draft) {
      await withRetry((client) => client.graphql(
        `mutation($id: ID!) {
          markPullRequestReadyForReview(input: {pullRequestId: $id}) {
            pullRequest { id isDraft }
          }
        }`,
        { id: current.node_id },
      ));
    }
    ({ data: current } = await withRetry((client) => client.rest.pulls.get({
      owner,
      repo,
      pull_number: pr.number,
    })));
    assertObservedDelivery(current);
    if (current.auto_merge) {
      throw new Error(`Auto-merge remains enabled for staged delivery PR #${pr.number}.`);
    }
    if (current.draft) {
      throw new Error(`Staged delivery PR #${pr.number} remains draft.`);
    }
    return current;
  }

  async function beginStableDeliveryReview({ owner, repo, pr, record, dryRunMode }) {
    if (dryRunMode) {
      return { reviewStartedAt: record.review_started_at || new Date().toISOString(), dryRun: true };
    }
    await holdReadyStableDelivery({ owner, repo, pr, expectedRecord: record });
    const request = await ensureExactHeadReviewRequest({
      owner, repo, pr, record, reviewerProfiles,
      withRetry,
    });
    const reviewStartedAt = request.requestedAt;
    await withRetry((client) => client.rest.issues.addLabels({
      owner,
      repo,
      issue_number: pr.number,
      labels: ['sync:delivery-staging'],
    }));
    // A previous generation can leave this label behind. Clear it while the
    // staging hold is active. This is lifecycle metadata; Gate wakeups use an
    // explicit workflow dispatch after sealing, with a legacy label fallback.
    try {
      await withRetry((client) => client.rest.issues.removeLabel({
        owner,
        repo,
        issue_number: pr.number,
        name: 'sync:delivery-ready',
      }));
    } catch (labelError) {
      if (labelError?.status !== 404) throw labelError;
    }
    const { data: latest } = await withRetry((client) => client.rest.pulls.get({
      owner, repo, pull_number: pr.number,
    }));
    const latestRecord = parseDeliveryRecord(latest?.body || '');
    if (
      latest?.state !== 'open' || latest?.draft || latest?.auto_merge
      || latest?.head?.sha !== pr.head.sha
      || latestRecord?.plan_id !== record.plan_id
      || latestRecord?.generation !== record.generation
      || latestRecord?.head_observed_sha !== pr.head.sha
      || latestRecord?.delivery_state !== 'staging'
    ) {
      throw new Error('Generated delivery changed after exact-head review request');
    }
    const latestBody = replaceDeliveryRecord(latest.body || '', {
      delivery_state: 'reviewing',
      review_started_at: reviewStartedAt,
      sealed_at: '',
      sealed_head_sha: '',
      review_evidence: { request_comment_id: request.id },
    });
    await withRetry((client) => client.rest.pulls.update({
      owner,
      repo,
      pull_number: pr.number,
      body: latestBody,
    }));
    return { reviewStartedAt, body: latestBody, dryRun: false };
  }

  async function restageStableDelivery({ owner, repo, pr, record, dryRunMode, baseRefreshHeadSha = '' }) {
    // A strict base refresh records the head it was requested for, so the next
    // pass reports it again instead of resealing the same head.
    const restagedEvidence = baseRefreshHeadSha
      ? { [BASE_REFRESH_HEAD_EVIDENCE]: baseRefreshHeadSha } : {};
    if (dryRunMode) {
      const body = replaceDeliveryRecord(pr.body || '', {
        delivery_state: 'staging',
        review_started_at: '',
        sealed_at: '',
        sealed_head_sha: '',
        review_evidence: restagedEvidence,
      });
      return { body, dryRun: true };
    }
    const assertRestageIdentity = (current, { requireReady = false } = {}) => {
      const currentRecord = parseDeliveryRecord(current?.body || '');
      if (
        current?.state !== 'open'
        || (requireReady && (current.draft || current.auto_merge))
        || current?.head?.sha !== pr.head.sha
        || currentRecord?.plan_id !== record.plan_id
        || currentRecord?.generation !== record.generation
        || currentRecord?.head_observed_sha !== pr.head.sha
        || currentRecord?.delivery_state !== record.delivery_state
      ) {
        throw new Error('Generated delivery changed before exact-head restage');
      }
    };
    const { data: beforeHold } = await withRetry((client) => client.rest.pulls.get({
      owner, repo, pull_number: pr.number,
    }));
    assertRestageIdentity(beforeHold);
    const current = await holdReadyStableDelivery({ owner, repo, pr, expectedRecord: record });
    assertRestageIdentity(current, { requireReady: true });
    const body = replaceDeliveryRecord(current.body || '', {
      delivery_state: 'staging',
      review_started_at: '',
      sealed_at: '',
      sealed_head_sha: '',
      review_evidence: restagedEvidence,
    });
    await withRetry((client) => client.rest.pulls.update({
      owner,
      repo,
      pull_number: pr.number,
      body,
    }));
    await withRetry((client) => client.rest.issues.addLabels({
      owner,
      repo,
      issue_number: pr.number,
      labels: ['sync:delivery-staging'],
    }));
    try {
      await withRetry((client) => client.rest.issues.removeLabel({
        owner,
        repo,
        issue_number: pr.number,
        name: 'sync:delivery-ready',
      }));
    } catch (labelError) {
      if (labelError?.status !== 404) throw labelError;
    }
    return { body, dryRun: false };
  }

  async function sealStableDelivery({ owner, repo, pr, record, settlement, dryRunMode }) {
    const sealedAt = new Date().toISOString();
    const reviewEvidence = {
      delivery_digest: (await deliveryPayload.readDeliveryPayload(record.source_commit, [`${owner}/${repo}`])).digest,
      policy_schema: reviewPolicy.schema,
      request_comment_id: record.review_evidence?.request_comment_id || null,
      reason: settlement.reason,
      degraded: Boolean(settlement.degraded),
      responded_reviewers: settlement.responded || [],
      unavailable_reviewers: settlement.unavailable || [],
    };
    if (dryRunMode) return { sealedAt, reviewEvidence, body: pr.body, dryRun: true };
    const body = replaceDeliveryRecord(pr.body || '', {
      delivery_state: 'sealed',
      review_started_at: record.review_started_at,
      sealed_at: sealedAt,
      sealed_head_sha: pr.head.sha,
      review_evidence: reviewEvidence,
    });
    await withRetry((client) => client.rest.pulls.update({
      owner,
      repo,
      pull_number: pr.number,
      body,
    }));
    // Mark the lifecycle state, then explicitly request Gate on this head.
    // Labels describe lifecycle state; they do not wake consumer Gates.
    // Keep the staging hold until the Maint 71 exact-head merge completes: generic merge lanes use
    // it as their hard stop, while this workflow's dedicated guard explicitly
    // authorizes the sealed delivery path.
    await withRetry((client) => client.rest.issues.addLabels({
      owner,
      repo,
      issue_number: pr.number,
      labels: ['sync:delivery-ready'],
    }));
    const gateRequest = await requestSealedGate({ owner, repo, pr, withRetry, sealedAt, context });
    return { sealedAt, reviewEvidence, body, gateRequest, dryRun: false };
  }

  async function confirmExactHeadReviewClear({
    owner,
    repo,
    pr,
    expectMerged,
    requireSealedDelivery = false,
    requireVerifiedHead = false,
    requireGeneratedDeliveryGate = false,
  }) {
    const data = await withReviewReadRetry((client) => client.graphql(
      `query($owner: String!, $repo: String!, $number: Int!, $head: GitObjectID!) {
        repository(owner: $owner, name: $repo) {
          object(oid: $head) {
            ... on Commit {
              signature { isValid state wasSignedByGitHub }
            }
          }
          pullRequest(number: $number) {
            state
            mergedAt
            headRefOid
            body
            createdAt
            updatedAt
            reviewThreads(first: 100) {
              pageInfo { hasNextPage }
              nodes {
                id
                path
                isResolved
                isOutdated
                comments(first: 100) {
                  pageInfo { hasNextPage }
                  nodes {
                    id
                    fullDatabaseId
                    body
                    createdAt
                    updatedAt
                    url
                    path
                    author { login }
                  }
                }
              }
            }
          }
        }
      }`,
      { owner, repo, number: pr.number, head: pr.head.sha },
    ));
    const freshPr = data?.repository?.pullRequest;
    if (freshPr?.headRefOid !== pr.head.sha) {
      return {
        ok: false,
        reason: 'head_changed',
        activeReviewThreads: -1,
        freshHeadSha: freshPr?.headRefOid || '',
      };
    }
    if (expectMerged && !(freshPr?.mergedAt || freshPr?.state === 'MERGED')) {
      return {
        ok: false,
        reason: 'merged_state_changed',
        activeReviewThreads: -1,
        freshHeadSha: freshPr?.headRefOid || '',
      };
    }
    if (!expectMerged && freshPr?.state !== 'OPEN') {
      return {
        ok: false,
        reason: 'pr_state_changed',
        activeReviewThreads: -1,
        freshHeadSha: freshPr?.headRefOid || '',
      };
    }
    const signature = data?.repository?.object?.signature;
    if (requireVerifiedHead && !commitSignatureAllowsMerge(signature)) {
      return {
        ok: false,
        reason: 'head_commit_unverified',
        activeReviewThreads: -1,
        freshHeadSha: freshPr?.headRefOid || '',
        signatureState: signature?.state || 'MISSING',
      };
    }
    if (requireSealedDelivery) {
      const freshRecord = parseDeliveryRecord(freshPr?.body || '');
      if (scopedShipment && (freshRecord?.plan_id !== shipment.SHIPMENT.plan_id
        || freshRecord?.source_commit !== shipment.SHIPMENT.source_commit
        || freshRecord?.generation !== parseDeliveryRecord(pr.body || '')?.generation)) {
        return { ok: false, reason: 'lms_guard_shipment_delivery_binding_changed',
          activeReviewThreads: -1, freshHeadSha: freshPr.headRefOid };
      }
      const sealEligibility = freshRecord
        ? mergeEligibility(freshRecord, {
            now: new Date().toISOString(),
            repository: `${owner}/${repo}`,
            requireSealed: true,
            headSha: freshPr.headRefOid,
          })
        : { eligible: false, reason: 'missing_delivery_record' };
      if (!sealEligibility.eligible) {
        return {
          ok: false,
          reason: 'delivery_seal_changed',
          deliveryReason: sealEligibility.reason,
          activeReviewThreads: -1,
          freshHeadSha: freshPr.headRefOid,
        };
      }
    }
    const reviewWindow = evaluatePostPushReviewWindow(
      {
        created_at: freshPr?.createdAt || pr.created_at,
        updated_at: freshPr?.updatedAt || pr.updated_at,
        head: {
          sha: pr?.head?.sha,
          observed_sha: pr?.head?.observed_sha,
          observed_at: pr?.head?.observed_at,
        },
      },
      new Date().toISOString(),
      integrationOnly ? 0 : undefined,
    );
    if (!reviewWindow.ready) {
      return {
        ok: false,
        reason: 'review_window_pending',
        activeReviewThreads: -1,
        freshHeadSha: freshPr.headRefOid,
        reviewWindow,
      };
    }
    const reviewThreads = freshPr?.reviewThreads;
    if (!hasCompleteReviewThreadEvidence(reviewThreads)) {
      return {
        ok: false,
        reason: 'review_thread_query_incomplete',
        activeReviewThreads: -1,
        freshHeadSha: freshPr.headRefOid,
      };
    }
    const activeThreadNodes = reviewThreads.nodes.filter(
      (thread) => !thread.isResolved && !thread.isOutdated,
    );
    const activeReviewThreads = activeThreadNodes.length;
    const freshRecord = parseDeliveryRecord(freshPr.body || '');
    const findingGate = await confirmExactHeadSyncFindingGate({ owner, repo, pr,
      record: freshRecord, threads: activeThreadNodes, read: withReviewReadRetry });
    const { packet: reviewDisposition, evaluation: findingDisposition } = findingGate;
    if (!findingGate.ok) {
      return {
        ok: false,
        reason: 'review_blocked',
        findingDisposition, reviewDisposition,
        activeReviewThreads,
        reviewThreads: activeThreadNodes,
        freshHeadSha: freshPr.headRefOid,
      };
    }
    if (!expectMerged) {
      const conversationGate = await repositoryConversationGate({ connection: reviewThreads,
        owner, repo, branch: pr.base.ref, read: withRetry });
      if (!conversationGate.ok) return { ok: false, reason: 'merge_blocked_repository_policy',
        conversationGate, reviewThreadConnection: reviewThreads, freshRecord,
        activeReviewThreads, freshHeadSha: freshPr.headRefOid };
    }
    // A rerun can turn Gate red without changing the head after the earlier
    // delivery classification. Recheck required contexts at the final merge
    // boundary rather than treating exact-head review evidence as sufficient.
    let finalCheckEvidence = null;
    if (requireGeneratedDeliveryGate) {
      finalCheckEvidence = await classifyRequiredChecksForRef({
        owner,
        repo,
        branch: pr.base.ref,
        ref: pr.head.sha,
        enforceGeneratedDeliveryGate: true,
      });
      if (finalCheckEvidence.classification.status !== 'ready') {
        return {
          ok: false,
          reason: finalCheckEvidence.classification.status,
          activeReviewThreads,
          freshHeadSha: freshPr.headRefOid,
          finalCheckEvidence,
        };
      }
    }
    if (scopedShipment) {
      const { data: base } = await withRetry(client => client.rest.git.getRef({ owner, repo, ref: 'heads/main' }));
      if (base?.object?.sha !== shipment.SHIPMENT.receiver_base) {
        return { ok: false, reason: 'lms_guard_shipment_receiver_base_changed',
          activeReviewThreads, freshHeadSha: freshPr.headRefOid };
      }
    }
    return {
      ok: true,
      reason: 'exact_head_review_clear',
      findingDisposition, reviewDisposition,
      activeReviewThreads,
      freshHeadSha: freshPr.headRefOid,
      freshPr,
      finalCheckEvidence,
    };
  }
  
  for (let repoIndex = 0; repoIndex < repositoriesToReconcile.length; repoIndex += 1) {
    const repoEntry = repositoriesToReconcile[repoIndex];
    const [entryOwner, entryRepo] = repoEntry.includes('/')
      ? repoEntry.split('/')
      : [defaultOwner, repoEntry];
    const owner = entryOwner || defaultOwner;
    const repo = entryRepo;
    const repository = `${owner}/${repo}`;
    const selectedSyncHash = syncSelectorForRepository({
      syncHash: requestedSyncHash,
      repository,
      canaryRepos: expectedCanaryRepos,
    });
  
    console.log(`\n=== ${owner}/${repo} ===`);

    // A consumer with GitHub Actions disabled can never produce a Gate result,
    // so waiting cannot clear it. Record it by name instead of as a generic
    // error that blocks every other repository (#6311).
    const actionsPermission = await readConsumerActionsPermission({ owner, repo, withRetry });
    if (actionsPermission.state === 'disabled') {
      console.log(`✗ ${repository}: GitHub Actions is disabled; not delivered this pass`);
      results.push({
        owner,
        repo,
        status: 'consumer_actions_disabled',
        repository,
        error: `GitHub Actions is disabled for ${repository}; it cannot produce a Gate result`,
        blocker_owner: 'repository-owner',
        next_command: 'enable-consumer-actions',
      });
      continue;
    }

    if (!requestedSyncHash || requestedSyncHash === 'dev-tool') {
      devToolCandidates.push(await readDevToolCandidateAccounting({
        owner, repo, withRetry, trustedActors: trustedSyncActors,
      }));
    }
  
    try {
      const pullRequests = await listMaint71PullRequests({
        owner,
        repo,
        withRetry,
        includeClosed:
          cleanupBranches || selectedSyncHash === 'candidate' || requestedSyncHash === 'campaign',
      });
      const prs = pullRequests.open;
      const syncPRs = prs.filter((pr) => isTrustedGeneratedDeliveryPr(pr, trustedSyncActors));
      const closedPRs = pullRequests.closed;
  
      if (qualifiedShipment?.installedHead) {
        // The installed projection can only produce a read-only completion receipt.
        const branch = syncBranchForHash('delivery');
        const auth = campaignAuthorizationRowForRepository(campaignCommitAuthorization, repository);
        const identity = { branch, planId: expectedPlanId, sourceCommit: expectedSourceCommit };
        if (auth) Object.assign(identity, { prNumber: auth.pr, headSha: auth.head_sha });
        const matches = closedPRs.filter(pr => selectLatestMergedSyncPr([pr], trustedSyncActors, identity));
        if (matches.length !== 1 || (!prepareOnly && !auth) || prs.some(pr => pr.head?.ref === branch)) {
          throw new Error('lms_guard_shipment_recovery_owner_unverified');
        }
        const { data: pr } = await withRetry(client => client.rest.pulls.get({
          owner, repo, pull_number: matches[0].number,
        }));
        const seal = parseDeliveryRecord(pr.body || '');
        if (!pr.merged || pr.state !== 'closed' || !pr.merged_at
          || !selectLatestMergedSyncPr([pr], trustedSyncActors, identity)
          || pr.number !== matches[0].number || pr.head.sha !== matches[0].head.sha
          || seal?.delivery_state !== 'sealed' || seal.sealed_head_sha !== pr.head.sha
          || seal.head_observed_sha !== pr.head.sha || !seal.generation
          || (auth && (auth.no_change || auth.delivery_generation !== seal.generation))) {
          throw new Error('lms_guard_shipment_recovery_seal_mismatch');
        }
        const readCommit = async commit_sha => (await withRetry(client => client.rest.git.getCommit({
          owner, repo, commit_sha,
        }))).data;
        const [commit, merged] = await Promise.all([readCommit(pr.head.sha), readCommit(pr.merge_commit_sha)]);
        await assertLmsGuardDelivery({ withRetry, owner, repo, pr, commit, metadata: syncMetadata(pr),
          canaryEvidence: qualifiedShipment.canaryEvidence, shipment: shipment.SHIPMENT });
        if (!commit.tree?.sha || seal.desired_tree_hash !== commit.tree.sha
          || merged.sha !== pr.merge_commit_sha || merged.tree?.sha !== commit.tree.sha) {
          throw new Error('lms_guard_shipment_recovery_merge_tree_mismatch');
        }
        const current = qualifiedShipment.installedHead;
        if (merged.sha !== current) {
          const { data: compare } = await withRetry(client => client.rest.repos.compareCommitsWithBasehead({
            owner, repo, basehead: merged.sha + '...' + current, per_page: 1,
          }));
          if (compare.status !== 'ahead' || compare.behind_by !== 0 || compare.merge_base_commit?.sha !== merged.sha) {
            throw new Error('lms_guard_shipment_recovery_merge_unreachable');
          }
        }
        const { data: ref } = await withRetry(client => client.rest.git.getRef({ owner, repo, ref: 'heads/main' }));
        if (ref.object?.sha !== current) throw new Error('lms_guard_shipment_recovery_default_moved');
        results.push({ owner, repo, pr: pr.number, branch, head_sha: pr.head.sha, delivery_generation: seal.generation,
          plan_id: expectedPlanId, source_commit: expectedSourceCommit, status: 'merged',
          evidence_source: prepareOnly ? 'campaign-prepare-recovery' : 'campaign-commit-recovery' });
        continue;
      }

      if (cleanupBranches && !skipObsoleteBranchCleanup) {
        try {
          const branches = await withRetry((client) => client.paginate(
            client.rest.repos.listBranches,
            { owner, repo, per_page: 100 },
          ));
          const branchesToDelete = collectDeletableSyncBranches({
            branches,
            // Pass every open PR so an open sync head beyond the filtered set is never deleted.
            openPullRequests: prs,
            closedPullRequests: closedPRs,
          });
  
          if (branchesToDelete.length > 0) {
            console.log(
              `Found ${branchesToDelete.length} closed sync PR branch(es) to clean up`,
            );
          }
  
          for (const branch of branchesToDelete) {
            if (dryRun) {
              console.log(`[DRY RUN] Would delete ${branch}`);
              results.push({
                owner,
                repo,
                branch,
                status: 'branch_deleted',
                dry_run: true,
              });
              continue;
            }
  
            try {
              const cleanup = await deleteSyncBranch({ owner, repo, branch, withRetry });
              console.log(`✓ Deleted leftover branch ${branch}`);
              results.push({ owner, repo, branch, status: 'branch_deleted', ...cleanup });
            } catch (branchErr) {
              rethrowPrimaryRateLimit(branchErr);
              console.log(
                `⚠ Could not delete leftover branch ${branch}: ${branchErr.message}`,
              );
              results.push({
                owner,
                repo,
                branch,
                status: 'branch_delete_failed',
                error: branchErr.message,
              });
            }
          }
        } catch (cleanupErr) {
          rethrowPrimaryRateLimit(cleanupErr);
          console.log(`⚠ Sync branch cleanup failed: ${cleanupErr.message}`);
          results.push({
            owner,
            repo,
            status: 'branch_delete_failed',
            error: cleanupErr.message,
          });
        }
      }

      let candidatePRs = generatedPrsForSyncSelector(syncPRs, selectedSyncHash);
      if (scopedShipment) {
        candidatePRs = candidatePRs.filter(pr => pr.head?.ref === syncBranchForHash('delivery'));
        if (candidatePRs.length > 1) throw new Error('lms_guard_shipment_receiver_ownership_ambiguous');
      }
      let recoveredMergedCandidate = false;
      const hasOpenCandidate = syncPRs.some(
        (pr) => pr?.head?.ref === syncBranchForHash('candidate'),
      );
      const baselineEvidence = baselineEvidenceByRepo.get(`${owner}/${repo}`) || null;
      const campaignNoChangeEvidence = campaignNoChangeEvidenceByRepo.get(
        `${owner}/${repo}`,
      ) || null;
      if (candidatePRs.length === 0 && requestedSyncHash === 'campaign' && campaignNoChangeEvidence) {
        const { data: repositoryState } = await withRetry((client) => client.rest.repos.get({
          owner,
          repo,
        }));
        const { data: defaultRef } = await withRetry((client) => client.rest.git.getRef({
          owner,
          repo,
          ref: `heads/${repositoryState.default_branch}`,
        }));
        const liveHeadSha = String(defaultRef?.object?.sha || '').trim().toLowerCase();
        let noChangeCarriedFrom = '';
        if (liveHeadSha !== campaignNoChangeEvidence.head_sha) {
          let carry = { ok: false, reason: 'plan_paths_unavailable' };
          if (campaignPlanManagedPaths) {
            try {
              const { data: comparison } = await withRetry((client) => client.rest.repos
                .compareCommitsWithBasehead({
                  owner,
                  repo,
                  basehead: `${campaignNoChangeEvidence.head_sha}...${liveHeadSha}`,
                  per_page: 100,
                }));
              carry = require('./sync_pr_merge_contract.js').noChangeCarriesToHead({
                comparison,
                managed: campaignPlanManagedPaths,
                fromSha: campaignNoChangeEvidence.head_sha,
                toSha: liveHeadSha,
              });
            } catch (compareErr) {
              rethrowPrimaryRateLimit(compareErr);
              carry = { ok: false, reason: `compare_failed:${compareErr.status || compareErr.message}` };
            }
          }
          if (!carry.ok) {
            results.push({
              owner,
              repo,
              status: 'target_missing',
              expected_head_sha: campaignNoChangeEvidence.head_sha,
              observed_head_sha: liveHeadSha,
              reason: 'campaign_no_change_head_changed',
              carry_over_refusal: carry.reason,
            });
            continue;
          }
          noChangeCarriedFrom = campaignNoChangeEvidence.head_sha;
          console.log(`✓ Campaign no-change evidence carried from ${noChangeCarriedFrom} to ${liveHeadSha} `
            + `(${carry.files_checked} changed files, none plan-managed)`);
        }
        let noChangeCheckProvenance;
        if (campaignNoChangeRequiresLiveGate(campaignNoChangeEvidence)) {
          const baselineChecks = await qualifyNoChangeRequiredChecks({
            owner,
            repo,
            branch: repositoryState.default_branch,
            ref: liveHeadSha,
          });
          if (
            baselineChecks.requiredContexts.size === 0
            || !baselineChecks.noChangeQualified
          ) {
            results.push({
              owner,
              repo,
              status: baselineChecks.requiredContexts.size === 0
                ? 'checks_failed'
                : baselineChecks.classification.status,
              expected_head_sha: campaignNoChangeEvidence.head_sha,
              observed_head_sha: liveHeadSha,
              reason: 'campaign_no_change_required_checks_not_ready',
              native_check_reason: baselineChecks.nativeCheckReason,
            });
            continue;
          }
          noChangeCheckProvenance = baselineChecks.noChangeCheckProvenance;
        }
        results.push({
          owner,
          repo,
          status: 'campaign_no_change_verified',
          ...(noChangeCheckProvenance ? { check_provenance: noChangeCheckProvenance } : {}),
          ...(noChangeCarriedFrom ? { no_change_carried_from: noChangeCarriedFrom } : {}),
          observed_head_sha: liveHeadSha,
          plan_id: campaignNoChangeEvidence.plan_id,
          source_commit: campaignNoChangeEvidence.source_commit,
        });
        console.log(`✓ Confirmed campaign no-change evidence at ${liveHeadSha}`);
        continue;
      }
      if (!hasOpenCandidate && selectedSyncHash === 'candidate' && baselineEvidence) {
        const { data: repository } = await withRetry((client) => client.rest.repos.get({
          owner,
          repo,
        }));
        const { data: defaultRef } = await withRetry((client) => client.rest.git.getRef({
          owner,
          repo,
          ref: `heads/${repository.default_branch}`,
        }));
        const liveHeadSha = String(defaultRef?.object?.sha || '').trim().toLowerCase();
        if (liveHeadSha !== baselineEvidence.head_sha) {
          console.log(
            `No-change canary baseline moved: ${baselineEvidence.head_sha} -> ` +
              `${liveHeadSha || '<missing>'}`,
          );
          results.push({
            owner,
            repo,
            status: 'target_missing',
            expected_head_sha: baselineEvidence.head_sha,
            observed_head_sha: liveHeadSha,
            reason: 'no_change_canary_head_changed',
          });
          continue;
        }
        const baselineChecks = await qualifyNoChangeRequiredChecks({
          owner,
          repo,
          branch: repository.default_branch,
          ref: liveHeadSha,
        });
        if (baselineChecks.requiredContexts.size === 0) {
          console.log('No-change canary has no authoritative required check contexts');
          results.push({
            owner,
            repo,
            status: 'checks_failed',
            expected_head_sha: baselineEvidence.head_sha,
            observed_head_sha: liveHeadSha,
            reason: 'no_change_canary_required_checks_unconfigured',
          });
          continue;
        }
        const noChangeCheckProvenance = baselineChecks.noChangeCheckProvenance;
        if (!baselineChecks.noChangeQualified) {
          console.log(
            `No-change canary required checks are not green: ` +
              baselineChecks.classification.status,
          );
          results.push({
            owner,
            repo,
            status: baselineChecks.classification.status,
            expected_head_sha: baselineEvidence.head_sha,
            observed_head_sha: liveHeadSha,
            reason: 'no_change_canary_required_checks_not_ready',
            native_check_reason: baselineChecks.nativeCheckReason,
            failed_checks: baselineChecks.classification.failed.map((check) => check.name),
            pending_checks: baselineChecks.classification.pending.map((check) => check.name),
          });
          continue;
        }
        canaryEvidence.push(baselineEvidence);
        results.push({
          owner,
          repo,
          plan_id: baselineEvidence.plan_id,
          source_commit: baselineEvidence.source_commit,
          head_sha: baselineEvidence.head_sha,
          status: 'evidence_recovered',
          delivery_disposition: 'no-change-canary-confirmed',
          ...(noChangeCheckProvenance ? { check_provenance: noChangeCheckProvenance } : {}),
          branch: syncBranchForHash('candidate'),
          observed_head_sha: liveHeadSha,
          active_review_thread_count: 0,
        });
        console.log(`✓ Confirmed exact-head no-change evidence at ${liveHeadSha}`);
        continue;
      }
      if (!hasOpenCandidate && requestedSyncHash === 'candidate') {
        const mergedCandidate = selectLatestMergedCandidatePr(closedPRs, trustedSyncActors, {
          planId: expectedPlanId,
          sourceCommit: expectedSourceCommit,
        });
        if (mergedCandidate) {
          candidatePRs = [mergedCandidate];
          recoveredMergedCandidate = true;
          console.log(
            `Recovering canary evidence from merged PR #${mergedCandidate.number} ` +
              `(${mergedCandidate.head.sha})`,
          );
        }
      }

      if (candidatePRs.length === 0 && requestedSyncHash === 'candidate') {
        results.push({
          owner,
          repo,
          branch: syncBranchForHash('candidate'),
          status: 'stable_base_refresh_required',
          next_command: 'dispatch-maint-68-phase-canary-no-filter',
          reason: 'candidate_pr_and_no_change_evidence_missing',
        });
        continue;
      }

      if (candidatePRs.length === 0 && requestedSyncHash === 'campaign') {
        const repoKey = `${owner}/${repo}`;
        const authRow = campaignAuthorizationRowForRepository(
          campaignCommitAuthorization,
          repoKey,
        );
        const recoveryIdentity = authRow && !authRow.no_change
          ? {
            branch: authRow.branch,
            planId: expectedPlanId,
            sourceCommit: expectedSourceCommit,
            prNumber: authRow.pr,
            headSha: authRow.head_sha,
          }
          : prepareOnly
            ? {
              branch: syncBranchForHash(selectedSyncHash),
              planId: expectedPlanId,
              sourceCommit: expectedSourceCommit,
            }
            : null;
        if (recoveryIdentity) {
          const mergedCampaign = selectLatestMergedSyncPr(
            closedPRs,
            trustedSyncActors,
            recoveryIdentity,
          );
          if (mergedCampaign && !scopedShipment) {
            const mergedDelivery = parseDeliveryRecord(mergedCampaign.body || '');
            const deliveryGeneration = authRow?.delivery_generation
              || mergedDelivery?.generation
              || '';
            if (!deliveryGeneration) {
              console.log(
                `Merged campaign PR #${mergedCampaign.number} lacks delivery generation; ` +
                  'leaving recovery fail-closed',
              );
            } else {
              results.push({
                owner,
                repo,
                pr: mergedCampaign.number,
                branch: mergedCampaign.head.ref,
                head_sha: mergedCampaign.head.sha,
                delivery_generation: deliveryGeneration,
                plan_id: expectedPlanId,
                source_commit: expectedSourceCommit,
                status: 'merged',
                evidence_source: prepareOnly
                  ? 'campaign-prepare-recovery'
                  : 'campaign-commit-recovery',
              });
              console.log(
                `✓ Recovered already-merged campaign row from PR #${mergedCampaign.number} ` +
                  `(${mergedCampaign.head.sha})`,
              );
              continue;
            }
          }
        }
      }

      if (candidatePRs.length === 0 && requestedSyncHash === 'campaign') {
        results.push({
          owner,
          repo,
          branch: syncBranchForHash(selectedSyncHash),
          status: 'target_missing',
          expected_branch: syncBranchForHash(selectedSyncHash),
          reason: 'campaign_pr_and_no_change_evidence_missing',
        });
        continue;
      }

      if (candidatePRs.length === 0) {
        console.log('No sync PRs found');
        results.push({ owner, repo, status: 'no_prs' });
        continue;
      }
  
      let selection = selectMergeEligibleSyncPr(candidatePRs, {
        syncHash: selectedSyncHash,
        now: new Date().toISOString(),
        planId: expectedPlanId,
        repository: `${owner}/${repo}`,
      });
      if (selection.missingExpected) {
        const reason = 'no_active_sync_pr';
        console.log(
          `Delivery contract blocks merge: ${reason} ` +
            `(expected ${selection.expectedBranch}, active hash '${selectedSyncHash}'); leaving ` +
            `${candidatePRs.length} sync PRs untouched`,
        );
        results.push({
          owner,
          repo,
          status: 'target_missing',
          expected_branch: selection.expectedBranch,
          active_sync_hash: selectedSyncHash,
          delivery_reason: reason,
          open_sync_prs: candidatePRs.map((item) => ({
            number: item.number,
            branch: item.head.ref,
            url: item.html_url,
          })),
        });
        continue;
      }
  
      if (selection.foreignPlan) {
        if (scopedShipment) throw new Error('lms_guard_shipment_receiver_owned_by_another_plan');
        const owningMetadata = syncMetadata(selection.active);
        console.log(`Leaving PR #${selection.active.number} untouched: it belongs to another plan`);
        results.push({
          owner, repo, pr: selection.active.number, branch: selection.active.head.ref,
          head_sha: selection.active.head.sha,
          status: 'delivery_plan_handoff', delivery_reason: 'plan_mismatch',
          delivery_generation: selection.deliveryRecord.generation,
          plan_id: selection.deliveryRecord.plan_id,
          plan_scope: owningMetadata?.plan_scope || 'full',
          scope_base_sha: owningMetadata?.scope_base_sha || '',
          source_commit: selection.deliveryRecord.source_commit,
          continuation_lane: selectedSyncHash === 'candidate' ? 'candidate' : requestedSyncHash,
          check_state: 'checks_pending', review_state: 'not-applicable',
          delivery_disposition: 'other-plan', blocker_owner: 'maint-71',
          expected_plan_id: expectedPlanId, observed_plan_id: selection.deliveryRecord.plan_id,
          next_command: 'resume-owning-plan',
        });
        continue;
      }

      const { data: selectedHeadCommit } = await withRetry((client) =>
        client.rest.git.getCommit({
          owner,
          repo,
          commit_sha: selection.active.head.sha,
        }),
      );
      // The general sweep can merge stable deliveries. Preserve this plan for its fleet
      // campaign using the already-read signed commit, independently of mutable PR text.
      if (!scopedShipment && repository === LMS_GUARD_RECEIVER
        && selection.active.head.ref === syncBranchForHash('delivery')
        && String(selectedHeadCommit?.message || '').split(/\r?\n/).includes(`Consumer-sync plan ID: ${LMS_GUARD_PLAN_ID}`)
        && selectedHeadCommit.verification?.verified === true && selectedHeadCommit.verification.reason === 'valid') {
        const { SHIPMENT } = require('./lms_guard_shipment');
        if (validateSourceDeltaEvidenceBinding({ metadata: SHIPMENT, deliveryRecord: SHIPMENT,
          commitMessage: selectedHeadCommit.message }).ok) {
          results.push({ owner, repo, status: 'delivery_contract_blocked',
            delivery_reason: 'lms_guard_shipment_requires_bound_campaign',
            next_command: 'rerun-active-sync-hash-campaign' });
          continue;
        }
      }
      selection = selectMergeEligibleSyncPr(candidatePRs, {
        syncHash: selectedSyncHash,
        now: new Date().toISOString(),
        planId: expectedPlanId,
        repository: `${owner}/${repo}`,
        desiredTreeHash: selectedHeadCommit?.tree?.sha || '',
      });
  
      // If multiple sync PRs exist, close older ones as stale
      if (selection.stale.length > 0) {
        console.log(
          `Found ${candidatePRs.length} sync PRs - closing ` +
            `${selection.stale.length} stale PRs`,
        );
  
        for (const stalePR of selection.stale) {
          console.log(`\nClosing stale PR #${stalePR.number}: ${stalePR.title}`);
          console.log(`Branch: ${stalePR.head.ref}, Created: ${stalePR.created_at}`);
          const staleRecord = parseDeliveryRecord(stalePR.body || '');
          const staleIdentity = staleRecord?.generation && stalePR.head?.sha
            ? {
              head_sha: stalePR.head.sha,
              delivery_generation: staleRecord.generation,
              plan_id: staleRecord.plan_id || '',
              plan_scope: staleRecord.plan_scope || '',
              scope_base_sha: staleRecord.scope_base_sha || '',
              source_commit: staleRecord.source_commit || '',
            }
            : {};

          if (!dryRun) {
            try {
              // Close PR
              const closedResponse = await withRetry((client) => client.rest.pulls.update({
                owner,
                repo,
                pull_number: stalePR.number,
                state: 'closed'
              }));
              const closureMatches = confirmedClosedPrIdentity(closedResponse, stalePR);
              console.log('✓ Closed');
  
              // Delete branch only when this shipment permits cleanup.
              if (cleanupBranches) {
                try {
                  await deleteSyncBranch({ owner, repo, branch: stalePR.head.ref, withRetry });
                  console.log('✓ Branch deleted');
                } catch (delErr) {
                  rethrowPrimaryRateLimit(delErr);
                  console.log(`⚠ Branch delete failed: ${delErr.message}`);
                }
              }
              results.push({
                owner,
                repo,
                pr: stalePR.number,
                branch: stalePR.head.ref,
                status: 'stale_closed',
                ...(closureMatches ? staleIdentity : {}),
              });
            } catch (staleErr) {
              rethrowPrimaryRateLimit(staleErr);
              console.log(`✗ Stale close failed: ${staleErr.message}`);
              results.push({
                owner,
                repo,
                pr: stalePR.number,
                branch: stalePR.head.ref,
                status: 'stale_close_failed',
                error: staleErr.message,
              });
            }
          } else {
            console.log('[DRY RUN] Would close and delete branch');
            results.push({
              owner,
              repo,
              pr: stalePR.number,
              branch: stalePR.head.ref,
              status: 'stale_closed',
              dry_run: true,
            });
          }
        }
      }
  
      if (!selection.eligibility?.eligible) {
        const reason = selection.eligibility?.reason || 'no_active_sync_pr';
        console.log(`Delivery contract blocks merge: ${reason}`);
        const deliveryDisposition = reason === 'lease_expired'
          ? 'expired'
          : selection.deliveryRecord
            ? 'superseded'
            : 'owner-decision';
        const deliveryContext = {
          owner,
          repo,
          pr: selection.active.number,
          branch: selection.active.head.ref,
          head_sha: selection.active.head.sha,
          delivery_generation: selection.deliveryRecord?.generation || '',
          delivery_lane: generatedDeliveryLane(selection.active.head.ref),
          delivery_disposition: deliveryDisposition,
          delivery_reason: reason,
          blocker_owner: deliveryDisposition === 'owner-decision' ? 'source' : 'maint-71',
          next_command: deliveryDisposition === 'expired'
            ? 'close-expired-delivery'
            : deliveryDisposition === 'superseded'
              ? 'close-or-refresh-delivery'
              : 'attach-or-infer-delivery-record',
        };
        if (deliveryDisposition === 'expired' || deliveryDisposition === 'superseded') {
          if (!dryRun) {
            await withRetry((client) => client.rest.issues.createComment({
              owner,
              repo,
              issue_number: selection.active.number,
              body: [
                'Closing this generated delivery as no longer current.',
                `delivery_reason: ${reason}`,
                `delivery_disposition: ${deliveryDisposition}`,
                `next_command: ${deliveryContext.next_command}`,
              ].join('\n'),
            }));
            const closedResponse = await withRetry((client) => client.rest.pulls.update({
              owner,
              repo,
              pull_number: selection.active.number,
              state: 'closed',
            }));
            // A concurrent push can change the head between selection and close.
            // Never emit a terminal handoff for an identity we did not close.
            if (!confirmedClosedPrIdentity(closedResponse, selection.active)) {
              results.push({
                ...deliveryContext,
                head_sha: '',
                delivery_generation: '',
                status: 'stale_closed',
              });
              continue;
            }
          }
          results.push({ ...deliveryContext, status: 'stale_closed', dry_run: dryRun });
          continue;
        }
        results.push({
          ...deliveryContext,
          status: 'delivery_contract_blocked',
          delivery_reason: reason,
        });
        continue;
      }
  
      // Process the selected active PR from a full, revalidated REST payload.
      // List responses omit mergeable_state and can race an intervening push or
      // body edit, so never authorize lifecycle or merge work from the list row.
      let pr = selection.active;
      try {
        const { data: fullPr } = await withRetry((client) => client.rest.pulls.get({
          owner,
          repo,
          pull_number: pr.number,
        }));
        const changedSinceSelection = !fullPr
          || fullPr.number !== pr.number
          || fullPr.head?.ref !== pr.head?.ref
          || fullPr.head?.sha !== pr.head?.sha
          || fullPr.base?.ref !== pr.base?.ref
          || fullPr.user?.login !== pr.user?.login
          || fullPr.body !== pr.body
          || !isTrustedGeneratedDeliveryPr(fullPr, trustedSyncActors);
        if (changedSinceSelection) {
          throw new Error('refreshed PR no longer matches the trusted delivery selection');
        }
        pr = fullPr;
        const observedHeadMatches = selection.deliveryRecord?.head_observed_sha === pr.head.sha;
        pr.head.observed_sha = observedHeadMatches
          ? selection.deliveryRecord.head_observed_sha
          : '';
        pr.head.observed_at = observedHeadMatches
          ? selection.deliveryRecord.head_observed_at
          : '';
      } catch (error) {
        rethrowPrimaryRateLimit(error);
        const message = String(error?.message || error);
        console.log(`Unable to refresh generated PR #${pr.number}: ${message}`);
        results.push({
          owner,
          repo,
          pr: pr.number,
          branch: pr.head.ref,
          head_sha: pr.head.sha,
          status: 'pr_refresh_failed',
          error: `PR refresh before lifecycle decision: ${message}`,
        });
        continue;
      }
      const metadata = syncMetadata(pr);
      if (qualifiedShipment) {
        await assertLmsGuardDelivery({ withRetry, owner, repo, pr, commit: selectedHeadCommit, metadata,
          canaryEvidence: qualifiedShipment.canaryEvidence, shipment: shipment.SHIPMENT });
      }
      if (
        ['candidate', 'campaign'].includes(requestedSyncHash)
        && !recoveredMergedCandidate
      ) {
        const identity = validateExpectedCandidateIdentity({
          metadata,
          deliveryRecord: selection.deliveryRecord,
          expectedPlanId,
          expectedPlanScope,
          expectedScopeBaseSha,
          expectedSourceCommit,
          repository: `${owner}/${repo}`,
        });
        if (!identity.ok) {
          // Workflows#4466: a consistent other source produced by a successful Maint 68 canary run is an
          // accepted refresh; hand the refreshed source back to Maint 82 so the next run's expected
          // identity matches, instead of refusing until the daily compile re-pins by accident.
          const repin = refreshedSourceRepin({
            metadata,
            deliveryRecord: selection.deliveryRecord,
            identityErrors: identity.errors,
            expectedPlanId,
            expectedPlanScope,
            expectedScopeBaseSha,
            expectedSourceCommit,
            repository: `${owner}/${repo}`,
            branch: pr.head.ref,
            refreshRuns: await listCanaryRefreshRuns(),
            // the runs live in THIS repository (Workflows), so its default branch is the one that counts
            defaultBranch: context.payload?.repository?.default_branch || 'main',
          });
          if (repin) {
            console.log(`Candidate source refreshed by Maint 68 run ${repin.refresh_run_id}: re-pinning the campaign handoff `
              + `${repin.repinned_from.slice(0, 12)} -> ${repin.source_commit.slice(0, 12)}`);
            results.push({
              owner,
              repo,
              pr: pr.number,
              branch: pr.head.ref,
              head_sha: pr.head.sha,
              delivery_generation: selection.deliveryRecord?.generation || '',
              status: 'delivery_handoff_repin',
              delivery_disposition: 'source-repinned',
              blocker_owner: 'maint-82',
              next_command: 'rerun-with-repinned-handoff',
              delivery_reason: 'candidate_source_refreshed',
              plan_id: repin.plan_id,
              plan_scope: repin.plan_scope,
              scope_base_sha: repin.scope_base_sha,
              source_commit: repin.source_commit,
              repinned_from: repin.repinned_from,
              refresh_run_id: repin.refresh_run_id,
              // The baseline evidence input is validated against the OLD expected source and would be
              // rejected on the next run; the re-pinned continuation starts without it and Maint 71's
              // normal evidence path (candidate_evidence_required -> Maint 68) reacquires it for the
              // refreshed source when a no-change canary needs it.
              canary_baseline_evidence_json: '',
              identity_errors: identity.errors,
            });
            continue;
          }
          console.log(`Candidate immutable identity mismatch: ${identity.errors.join(', ')}`);
          results.push({
            owner,
            repo,
            pr: pr.number,
            branch: pr.head.ref,
            head_sha: pr.head.sha,
            status: 'delivery_contract_blocked',
            delivery_disposition: 'source-binding-blocked',
            blocker_owner: 'maint-68',
            next_command: 'refresh-candidate-from-exact-plan',
            delivery_reason: 'candidate_immutable_identity_mismatch',
            refresh_plan: refreshPlanContext({ planId: expectedPlanId, planScope: expectedPlanScope,
              scopeBaseSha: expectedScopeBaseSha, sourceSha: expectedSourceCommit }),
            identity_errors: identity.errors,
          });
          continue;
        }
      }
      console.log(`\nProcessing active PR #${pr.number}: ${pr.title}`);
      console.log(`Branch: ${pr.head.ref}`);
      console.log(`Created: ${pr.created_at}`);

      // A stable candidate normally receives this from its delivery marker.
      // During the first reconciliation, derive the same immutable generation
      // from the Maint 68 marker; do not emit a handoff the campaign will drop.
      const handoffDeliveryGeneration = selection.deliveryRecord?.generation
        || metadata?.template_hash
        || '';
      if (!handoffDeliveryGeneration) {
        console.log('Delivery contract blocks handoff: missing delivery generation');
        results.push({
          owner,
          repo,
          pr: pr.number,
          branch: pr.head.ref,
          head_sha: pr.head.sha,
          status: 'delivery_contract_blocked',
          delivery_disposition: 'source-binding-blocked',
          blocker_owner: 'maint-68',
          next_command: 'refresh-candidate-from-exact-plan',
          delivery_reason: 'missing_delivery_generation',
        });
        continue;
      }

      const reviewWindow = evaluatePostPushReviewWindow(pr, new Date().toISOString(),
        integrationOnly ? 0 : undefined);
      if (!reviewWindow.ready) {
        console.log(`Post-push review window remains open until ${reviewWindow.eligible_at || 'unknown'}`);
        results.push({
          owner,
          repo,
          pr: pr.number,
          branch: pr.head.ref,
          head_sha: pr.head.sha,
          delivery_generation: handoffDeliveryGeneration,
          // The review-window result is itself a durable Maint 82 handoff.
          // New stable candidates have no delivery marker yet, so bind it to
          // the exact Maint 68 dispatch identity before the early continue.
          plan_id: selection.deliveryRecord?.plan_id || expectedPlanId,
          plan_scope: metadata?.plan_scope || expectedPlanScope,
          scope_base_sha: metadata?.scope_base_sha || expectedScopeBaseSha,
          source_commit: selection.deliveryRecord?.source_commit
            || metadata?.source_commit
            || expectedSourceCommit,
          canary_baseline_evidence_json: selectedSyncHash === 'candidate'
            ? rawBaselineEvidence
            : '',
          campaign_no_change_evidence_json: requestedSyncHash === 'campaign'
            ? rawCampaignNoChangeEvidence
            : '',
          delivery_lane: generatedDeliveryLane(pr.head.ref),
          continuation_lane: requestedSyncHash === 'campaign' ? 'campaign' : '',
          delivery_disposition: 'awaiting-review-window',
          blocker_owner: 'maint-71',
          next_command: reviewWindow.eligible_at
            ? `rerun-after:${reviewWindow.eligible_at}`
            : 'rerun-after-review-window',
          status: 'review_window_pending',
          review_window_eligible_at: reviewWindow.eligible_at || '',
        });
        continue;
      }
  
      // Combined legacy statuses + every check-run page (paginate returns a flat array).
      const checkEvidence = await classifyRequiredChecksForRef({
        owner,
        repo,
        branch: pr.base.ref,
        ref: pr.head.sha,
        enforceGeneratedDeliveryGate: true,
      });
      const {
        allChecks,
        checkGateMode,
        classification,
        gatingChecks,
        requiredContexts,
      } = checkEvidence;
      const failedChecks = classification.failed;
      const pendingChecks = classification.pending;
      let deliveryRecord = parseDeliveryRecord(pr.body || '');
      let currentGateRequest;
      const reviewResolution = await resolveProvenReviewDebt({
        owner,
        repo,
        pr,
        deliveryRecord,
      });
      const reviewThreadDetails = await fetchActiveReviewThreads(
        owner,
        repo,
        pr.number,
      );
      let activeReviewThreads = reviewThreadDetails.count;
      const findingEvidence = await collectSyncFindingEvidence({ owner, repo, pr,
        record: deliveryRecord, threads: reviewThreadDetails.threads, read: withReviewReadRetry });
      const findingDisposition = evaluateSyncFindingDispositions({ ...findingEvidence,
        activeReviewThreadCount: activeReviewThreads });
      let deliveryState = classifyGeneratedPr({
        pr,
        checkState: classification,
        activeReviewThreadCount: activeReviewThreads,
        reviewThreads: reviewThreadDetails.threads,
        findingEvidence,
        manifestSources,
        reviewerProfiles,
        reviewPolicyLoaded,
        now: new Date().toISOString(),
      });
      const deliveryContext = {
        owner,
        repo,
        pr: pr.number,
        branch: pr.head.ref,
        head_sha: pr.head.sha,
        delivery_generation: deliveryRecord?.generation || handoffDeliveryGeneration,
        // A freshly created stable candidate has no prior delivery marker yet.
        // Preserve the immutable Maint 68 handoff in the durable Maint 82
        // continuation rather than emitting an unbound retry.
        plan_id: deliveryRecord?.plan_id || expectedPlanId,
        plan_scope: metadata?.plan_scope || expectedPlanScope,
        scope_base_sha: metadata?.scope_base_sha || expectedScopeBaseSha,
        source_commit: deliveryRecord?.source_commit || metadata?.source_commit || expectedSourceCommit,
        canary_baseline_evidence_json: selectedSyncHash === 'candidate'
          ? rawBaselineEvidence
          : '',
        campaign_no_change_evidence_json: requestedSyncHash === 'campaign'
          ? rawCampaignNoChangeEvidence
          : '',
        delivery_lane: generatedDeliveryLane(pr.head.ref),
        continuation_lane: requestedSyncHash === 'campaign' ? 'campaign' : '',
        delivery_disposition: deliveryState.disposition,
        blocker_owner: deliveryState.blocker_owner,
        next_command: deliveryState.next_command,
        review_finding_disposition: findingDisposition,
        review_state: findingDisposition.blocked || deliveryState.disposition === 'review-blocked'
          ? 'blocked'
          : 'clear',
        review_resolution_thread_ids: reviewResolution.resolved,
        review_resolution_would_resolve_thread_ids: reviewResolution.wouldResolve,
        review_resolution_errors: reviewResolution.errors,
        // The consumer's declared checks, by outcome, on every row this PR
        // produces, so the merge report shows what blocked or went unenforced.
        consumer_declared_contexts: {
          state: checkEvidence.declaredContexts.state,
          ...(classification.declared_contexts || {}),
        },
      };
      if (!recoveredMergedCandidate && !findingDisposition.blocked) {
        const conversationGate = await repositoryConversationGate({
          connection: reviewThreadDetails.connection, owner, repo, branch: pr.base.ref, read: withRetry });
        deliveryContext.conversation_resolution = conversationGate;
        if (!conversationGate.ok) {
          console.log(`Conversation preflight: blocking=${conversationGate.reason} `
            + `drainable=${conversationGate.next_command} unresolved=${conversationGate.unresolved_count ?? 'unknown'} `
            + `outdated=${conversationGate.unresolved_outdated_count ?? 'unknown'}`);
          const outdatedReassessments = conversationGate.reason === 'merge_blocked_repository_policy'
            && conversationGate.required === true && !dryRun
            ? await triggerOutdatedReassessments({
              owner, repo, pr, deliveryRecord, connection: reviewThreadDetails.connection,
              reviewerProfiles, manifestEntries, withRetry, core,
            })
            : [];
          results.push({ ...deliveryContext, ...conversationGate, review_state: 'blocked',
            status: 'merge_blocked_repository_policy',
            ...(outdatedReassessments.length ? { outdated_reassessments: outdatedReassessments } : {}) });
          continue;
        }
      }
  
      console.log(
        `Checks (${checkGateMode}): ${gatingChecks.length} gating, ` +
          `${failedChecks.length} failed, ${pendingChecks.length} pending`,
      );

      if (autoMerge && !dryRun && !recoveredMergedCandidate
        && deliveryRecord?.delivery_state === 'sealed'
        && require('./maint71_agents_guard_recovery').agentsGuardNeedsInspection(classification, allChecks)) {
        const recovery = await recoverCancelledAgentsGuard({ owner, repo, pr, withRetry, context });
        deliveryContext.agents_guard_request = recovery;
        const explicitGuardHold = require('./maint71_agents_guard_recovery').agentsGuardNeedsRecovery(classification);
        const repairHint = require('./maint71_agents_guard_recovery').agentsGuardRefusalHandoff(
          classification, recovery, findingDisposition.blocked);
        if (['requested', 'wait'].includes(recovery.mode) || (recovery.mode === 'unknown' && explicitGuardHold) || repairHint) {
          results.push({ ...deliveryContext, status: repairHint ? classification.status : 'checks_pending',
            delivery_disposition: repairHint ? deliveryContext.delivery_disposition : 'awaiting-sealed-gate',
            blocker_owner: repairHint ? 'maint-71' : 'ci',
            next_command: repairHint || recovery.next_command,
            raw_check_status: classification.status,
            failed_checks: failedChecks, pending_checks: pendingChecks });
          continue;
        }
      }
  
      const stableDelivery = isStableSyncBranchName(pr.head.ref);
      let canary;
      const expectedPresealGateHold = stableDelivery && !recoveredMergedCandidate
        && classification.status === 'checks_failed'
        && await isExpectedPresealGateFailure({ owner, repo, headSha: pr.head.sha,
          deliveryRecord, deliveryState: deliveryRecord?.delivery_state, classification, allChecks,
          withRetry });
      if (expectedPresealGateHold) {
        Object.assign(deliveryContext, { seal_pending: true, check_status: 'seal_pending',
          raw_check_status: classification.status,
          delivery_disposition: 'seal_pending', blocker_owner: 'maint-71',
          next_command: 'settle-review-and-seal-exact-head' });
      }
      if (stableDelivery && !recoveredMergedCandidate
        && expectedCanaryRepos.includes(`${owner}/${repo}`)
        && metadata?.sync_phase === 'canary') {
        // Keep failed raw evidence while permitting only the seal lifecycle
        // or a fresh evaluation of a seal written after the failed Gate.
        canary = { owner, repo, pr: pr.number, plan_id: deliveryContext.plan_id,
          source_commit: deliveryContext.source_commit,
          default_branch: pr.base?.repo?.default_branch, head_sha: pr.head.sha,
          mergeable_state: pr.mergeable_state, mergeable: pr.mergeable,
          check_status: expectedPresealGateHold ? 'seal_pending' : classification.status,
          raw_check_status: classification.status,
          expected_preseal_gate_hold: expectedPresealGateHold,
          failed_check_names: failedChecks.map((check) => check.name),
          seal_state: classification.status !== 'checks_failed'
            && deliveryRecord?.delivery_state === 'sealed' && deliveryRecord?.sealed_head_sha === pr.head.sha
            ? 'sealed' : undefined,
          active_review_thread_count: activeReviewThreads,
          review_disposition: findingEvidence,
          delivery_generation: deliveryRecord?.generation,
          head_observed_at: deliveryRecord?.head_observed_at,
          updated_at: pr.updated_at, created_at: pr.created_at,
          threads: reviewThreadDetails.threads };
        nativeRefreshInputs.set(canary, { owner, repo, pr, record: deliveryRecord, metadata,
          nativeHead: selectedHeadCommit, withRetry });
        stableCanaries.push(canary);
        // Producer success never certifies consumer health. Recovery retains
        // the active-writer guard and is consumed once per payload/head key.
        if (canaryNeedsRefresh(canary)) canary.refresh_state = await getRefreshState(canary);
        const reason = canaryNeedsRefresh(canary);
        if (reason && !(classification.status === 'checks_failed' && !expectedPresealGateHold)) {
          // Refresh belongs to Maint 68. Do not let review/CI early exits hide
          // the request, or update the stable head without reminting its seal.
          if (deliveryRecord?.delivery_state && autoMerge && !dryRun) {
            await restageStableDelivery({ owner, repo, pr, record: deliveryRecord,
              dryRunMode: false });
          }
          results.push({ ...deliveryContext, status: 'stable_base_refresh_required',
            delivery_disposition: 'awaiting-base-refresh', blocker_owner: 'maint-68',
            next_command: 'dispatch-maint-68-phase-canary-no-filter',
            refresh_reason: reason });
          continue;
        }
      }

      // Only proven seal-dependent failures may advance the seal lifecycle.
      // Preserve every real required-check failure as a repository blocker.
      if (stableDelivery && classification.status === 'checks_failed' && !expectedPresealGateHold) {
        results.push({ ...deliveryContext, status: 'checks_failed',
          failed_checks: failedChecks.map(({ name, conclusion, status }) => ({ name, conclusion, status })) });
        continue;
      }

      if (deliveryState.disposition === 'review-blocked') {
        console.log(`Active review threads block merge: ${activeReviewThreads}`);
        results.push({
          ...deliveryContext,
          status: 'review_blocked',
          delivery_disposition: deliveryState.disposition,
          blocker_owner: requestedSyncHash === 'campaign'
            && deliveryState.next_command === 'repair-upstream-and-request-reviewer-disposition'
            ? 'source' : deliveryState.blocker_owner,
          next_command: deliveryState.next_command,
          active_review_thread_count: activeReviewThreads,
        });
        continue;
      }
  
      // Closed canary PRs may predate the mutable-delivery lifecycle. They are
      // read-only evidence sources, so the staging/sealing contract applies
      // only while a stable delivery PR is still open and mutable.
      if (stableDelivery && !recoveredMergedCandidate) {
        if (!deliveryRecord?.delivery_state) {
          results.push({
            ...deliveryContext,
            delivery_disposition: 'owner-decision',
            blocker_owner: 'source',
            next_command: 'refresh-stable-delivery-record',
            status: 'delivery_contract_blocked',
            delivery_reason: 'stable_delivery_state_missing',
          });
          continue;
        }
        if (expectedPresealGateHold && deliveryRecord.delivery_state === 'sealed'
          && deliveryRecord.sealed_head_sha !== pr.head.sha) {
          const restaged = await restageStableDelivery({ owner, repo, pr, record: deliveryRecord,
            dryRunMode: dryRun || !autoMerge });
          pr.body = restaged.body;
          deliveryRecord = parseDeliveryRecord(pr.body);
        }
        if (integrationOnly && ['staging', 'reviewing'].includes(deliveryRecord.delivery_state)) {
          if (!autoMerge && !dryRun) {
            results.push({ ...deliveryContext, status: 'delivery_review_not_started',
              next_command: 'rerun-with-auto-merge-to-prepare-integration-checks' });
            continue;
          }
          const { keptProductEditsInSyncBody } = require('./sync_run_contract');
          const keptProductEditRows = keptProductEditsInSyncBody(pr.body || '');
          if (keptProductEditRows.length) {
            results.push({
              ...deliveryContext,
              status: 'product_edit_hold',
              delivery_disposition: 'incomplete-payload',
              blocker_owner: 'source',
              next_command: 'carry-upstream-product-edits',
              product_edits_held: keptProductEditRows.length,
            });
            continue;
          }
          const pass = await integrationStagingPass({ owner, repo, pr, record: deliveryRecord,
            metadata, deliveryContext, requiredContexts, willMerge: autoMerge || dryRun, withRetry,
            prepare: () => prepareIntegrationDelivery({ pr, record: deliveryRecord, dryRun,
            hold: async () => {
              await holdReadyStableDelivery({ owner, repo, pr, expectedRecord: deliveryRecord });
              await withRetry((client) => client.rest.issues.addLabels({
                owner, repo, issue_number: pr.number, labels: ['sync:delivery-staging'],
              }));
              try {
                await withRetry((client) => client.rest.issues.removeLabel({
                  owner, repo, issue_number: pr.number, name: 'sync:delivery-ready',
                }));
              } catch (error) {
                if (error?.status !== 404) throw error;
              }
              // Clear the stale lifecycle label before sealing and dispatching Gate.
              return (await withRetry((client) => client.rest.pulls.get({
                owner, repo, pull_number: pr.number,
              }))).data;
            },
            seal: ({ pr: current, record, settlement }) => sealStableDelivery({
              owner, repo, pr: current, record, settlement, dryRunMode: false }),
          }) });
          if (pass.result) {
            results.push(pass.result);
            continue;
          }
          const { sealed } = pass;
          if (canary) canary.seal_state = dryRun ? 'pending(dry-run)'
            : sealed.gateRequest?.blocked ? 'blocked(rerun-refused)' : 'sealed';
          if (sealed.gateRequest?.status === GATE_BASE_REFRESH_STATUS) {
            results.push(await stableBaseRefreshResult({ owner, repo, pr, metadata, deliveryContext,
              withRetry, extra: { gate_request: sealed.gateRequest,
                refresh_reason: 'gate_unclearable_on_head', review_mode: 'integration-only' } }));
            continue;
          }
          results.push({ ...deliveryContext,
            status: dryRun ? 'dry_run_seal' : 'delivery_sealed_checks_pending',
            gate_request: sealed.gateRequest,
            delivery_disposition: 'awaiting-sealed-gate', blocker_owner: 'ci',
            next_command: 'rerun-after-generated-delivery-seal-gate',
            review_mode: 'integration-only',
          });
          continue;
        }
        if (
          deliveryRecord.delivery_state === 'staging'
          || (deliveryRecord.delivery_state === 'reviewing' && pr.draft)
        ) {
          if (!autoMerge && !dryRun) {
            results.push({
              ...deliveryContext,
              delivery_disposition: 'awaiting-review-start',
              blocker_owner: 'maint-71',
              next_command: 'rerun-with-auto-merge-to-start-review',
              status: 'delivery_review_not_started',
            });
            continue;
          }
          const started = await beginStableDeliveryReview({
            owner,
            repo,
            pr,
            record: deliveryRecord,
            dryRunMode: dryRun,
          });
          console.log(
            `${dryRun ? '[DRY RUN] Would start' : 'Started'} bounded delivery review ` +
              `for PR #${pr.number} at ${started.reviewStartedAt}`,
          );
          results.push({
            ...deliveryContext,
            delivery_disposition: 'awaiting-review-settlement',
            blocker_owner: 'reviewers',
            next_command: `rerun-after:${new Date(
              new Date(started.reviewStartedAt).getTime() + reviewerQuietPeriodMs,
            ).toISOString()}`,
            status: dryRun ? 'dry_run_review_start' : 'review_window_started',
            review_started_at: started.reviewStartedAt,
          });
          continue;
        }
        if (deliveryRecord.delivery_state === 'reviewing') {
          let request;
          try {
            request = await ensureExactHeadReviewRequest({
              owner, repo, pr, record: deliveryRecord, reviewerProfiles,
              withRetry, dryRunMode: dryRun,
            });
          } catch (error) {
            rethrowPrimaryRateLimit(error);
            results.push({
              ...deliveryContext,
              delivery_disposition: 'awaiting-review-settlement',
              blocker_owner: 'maint-71',
              next_command: `rerun-after:${new Date(Date.now() + 10 * 60 * 1000).toISOString()}`,
              status: 'reviewer_settlement_pending',
              reason: 'review_request_unconfirmed',
              error: String(error?.message || error),
            });
            continue;
          }
          if (!request) {
            results.push({
              ...deliveryContext,
              delivery_disposition: 'awaiting-review-settlement',
              blocker_owner: 'maint-71',
              next_command: 'rerun-with-auto-merge-to-request-review',
              status: 'reviewer_settlement_pending',
              reason: 'dry_run_review_request_missing',
              dry_run: true,
            });
            continue;
          }
          const freshReviewRecord = parseDeliveryRecord(request.body || '');
          if (freshReviewRecord?.delivery_state !== 'reviewing') {
            results.push({
              ...deliveryContext,
              delivery_disposition: 'awaiting-review-settlement',
              blocker_owner: 'maint-71',
              next_command: `rerun-after:${new Date(Date.now() + 10 * 60 * 1000).toISOString()}`,
              status: 'reviewer_settlement_pending',
              reason: 'review_record_changed',
            });
            continue;
          }
          deliveryRecord = freshReviewRecord;
          pr.body = request.body;
          if (deliveryRecord.review_started_at !== request.requestedAt) {
            if (dryRun) {
              results.push({
                ...deliveryContext,
                delivery_disposition: 'awaiting-review-settlement',
                blocker_owner: 'maint-71',
                next_command: 'rerun-with-auto-merge-to-repair-review-clock',
                status: 'reviewer_settlement_pending',
                reason: 'dry_run_review_clock_repair',
                review_started_at: request.requestedAt,
                dry_run: true,
              });
              continue;
            }
            const body = replaceDeliveryRecord(request.body || '', {
              review_started_at: request.requestedAt,
              review_evidence: { request_comment_id: request.id },
            });
            await withRetry((client) => client.rest.pulls.update({
              owner, repo, pull_number: pr.number, body,
            }));
            pr.body = body;
            deliveryRecord = parseDeliveryRecord(body);
            results.push({
              ...deliveryContext,
              delivery_disposition: 'awaiting-review-settlement',
              blocker_owner: 'reviewers',
              next_command: `rerun-after:${new Date(
                new Date(request.requestedAt).getTime() + reviewerQuietPeriodMs,
              ).toISOString()}`,
              status: 'reviewer_settlement_pending',
              reason: 'review_request_clock_repaired',
              review_started_at: request.requestedAt,
            });
            continue;
          }
          const reviewerEvidence = await collectReviewerEvidence({
            owner,
            repo,
            number: pr.number,
            reviewStartedAt: deliveryRecord.review_started_at,
            headSha: pr.head.sha,
            checkRuns: allChecks,
            reviewerProfiles,
            reviewerCapacityPatterns,
            reviewerNonResponsePatterns,
            withRetry: withReviewReadRetry,
            core,
          });
          if (reviewerEvidence.truncated) {
            results.push({
              ...deliveryContext,
              delivery_disposition: 'awaiting-review-settlement',
              blocker_owner: 'maint-71',
              next_command: `rerun-after:${new Date(Date.now() + 10 * 60 * 1000).toISOString()}`,
              status: 'reviewer_settlement_pending',
              reviewer_evidence_truncated: true,
              reason: 'reviewer_evidence_incomplete',
            });
            continue;
          }
          const settlement = evaluateReviewerSettlement({
            reviewStartedAt: deliveryRecord.review_started_at,
            now: new Date().toISOString(),
            configuredReviewers,
            respondedReviewers: reviewerEvidence.responded,
            unavailableReviewers: reviewerEvidence.unavailable,
            minimumResponses: minimumReviewerResponses,
            quietPeriodMs: reviewerQuietPeriodMs,
            maxWaitMs: reviewerMaximumWaitMs,
          });
          if (!settlement.ready) {
            results.push({
              ...deliveryContext,
              delivery_disposition: 'awaiting-review-settlement',
              blocker_owner: 'reviewers',
              next_command: settlement.eligible_at
                ? `rerun-after:${settlement.eligible_at}`
                : 'rerun-review-settlement',
              status: 'reviewer_settlement_pending',
              reviewer_settlement: settlement,
              reviewer_evidence_truncated: reviewerEvidence.truncated,
            });
            continue;
          }
          const { keptProductEditsInSyncBody } = require('./sync_run_contract');
          const keptProductEditRows = keptProductEditsInSyncBody(pr.body || '');
          if (keptProductEditRows.length) {
            results.push({
              ...deliveryContext,
              status: 'product_edit_hold',
              delivery_disposition: 'incomplete-payload',
              blocker_owner: 'source',
              next_command: 'carry-upstream-product-edits',
              product_edits_held: keptProductEditRows.length,
            });
            continue;
          }
          const sealed = await sealStableDelivery({
            owner,
            repo,
            pr,
            record: deliveryRecord,
            settlement,
            dryRunMode: dryRun,
          });
          if (canary) canary.seal_state = dryRun ? 'pending(dry-run)'
            : sealed.gateRequest?.blocked ? 'blocked(rerun-refused)' : 'sealed';
          if (dryRun) {
            results.push({
              ...deliveryContext,
              delivery_disposition: 'current',
              blocker_owner: 'maint-71',
              next_command: 'rerun-with-auto-merge-to-seal',
              status: 'dry_run_seal',
              reviewer_settlement: settlement,
            });
            continue;
          }
          pr.body = sealed.body;
          deliveryRecord = parseDeliveryRecord(pr.body || '');
          console.log(
            `Sealed exact delivery head ${pr.head.sha} with reviewer result ${settlement.reason}`,
          );
          if (sealed.gateRequest?.status === GATE_BASE_REFRESH_STATUS) {
            results.push(await stableBaseRefreshResult({ owner, repo, pr, metadata, deliveryContext,
              withRetry, extra: { gate_request: sealed.gateRequest,
                refresh_reason: 'gate_unclearable_on_head', reviewer_settlement: settlement } }));
            continue;
          }
          results.push({
            ...deliveryContext,
            delivery_disposition: 'awaiting-sealed-gate',
            blocker_owner: 'ci',
            next_command: 'rerun-after-generated-delivery-seal-gate',
            status: 'delivery_sealed_checks_pending',
            gate_request: sealed.gateRequest,
            reviewer_settlement: settlement,
          });
          continue;
        }
        if (
          deliveryRecord.delivery_state !== 'sealed'
          || deliveryRecord.sealed_head_sha !== pr.head.sha
        ) {
          await restageStableDelivery({
            owner,
            repo,
            pr,
            record: deliveryRecord,
            dryRunMode: dryRun,
          });
          results.push({
            ...deliveryContext,
            delivery_disposition: dryRun
              ? 'awaiting-review-settlement'
              : 'awaiting-review-start',
            blocker_owner: 'maint-71',
            next_command: dryRun
              ? 'restage-changed-delivery-head'
              : 'rerun-with-auto-merge-to-start-review',
            status: dryRun ? 'sealed_head_mismatch' : 'delivery_review_not_started',
          });
          continue;
        }
        // Enforce kept-row hold on freshly read PR body before final promotion,
        // including already-sealed candidates (#6134).
        const { keptProductEditsInSyncBody } = require('./sync_run_contract');
        const keptProductEditRows = keptProductEditsInSyncBody(pr.body || '');
        if (keptProductEditRows.length) {
          results.push({
            ...deliveryContext,
            status: 'product_edit_hold',
            delivery_disposition: 'incomplete-payload',
            blocker_owner: 'source',
            next_command: 'carry-upstream-product-edits',
            product_edits_held: keptProductEditRows.length,
          });
          continue;
        }
        if (!integrationOnly) {
          // A legacy seal can predate the actual reviewer request. A timeout
          // without a request is not reviewer settlement, even on a green head.
          let sealedRequest;
          try {
            sealedRequest = await ensureExactHeadReviewRequest({
              owner, repo, pr, record: deliveryRecord, reviewerProfiles,
              withRetry, dryRunMode: true, allowUnready: true,
            });
          } catch (error) {
            rethrowPrimaryRateLimit(error);
            results.push({
              ...deliveryContext,
              delivery_disposition: 'awaiting-review-settlement',
              blocker_owner: 'maint-71',
              next_command: `rerun-after:${new Date(Date.now() + 10 * 60 * 1000).toISOString()}`,
              status: 'reviewer_settlement_pending',
              reason: 'sealed_review_request_unconfirmed',
              error: String(error?.message || error),
            });
            continue;
          }
          // The request lookup reads the PR again; its readiness is newer than
          // the initial inventory snapshot used to enter this branch.
          const needsReadyRecovery = Boolean(sealedRequest?.draft || sealedRequest?.autoMerge);
          if (
            !sealedRequest
            || needsReadyRecovery
            || !Number.isFinite(Date.parse(deliveryRecord.review_started_at || ''))
            || Date.parse(deliveryRecord.review_started_at) < Date.parse(sealedRequest.requestedAt)
            || (deliveryRecord.review_evidence?.request_comment_id
              && deliveryRecord.review_evidence.request_comment_id !== sealedRequest.id)
          ) {
            const previousSeal = {
              sealed_at: deliveryRecord.sealed_at,
              sealed_head_sha: deliveryRecord.sealed_head_sha,
              review_evidence: deliveryRecord.review_evidence,
            };
            await restageStableDelivery({
              owner, repo, pr, record: deliveryRecord, dryRunMode: dryRun,
            });
            results.push({
              ...deliveryContext,
              delivery_disposition: 'awaiting-review-start',
              blocker_owner: 'maint-71',
              next_command: dryRun
                ? 'rerun-with-auto-merge-to-restage-unrequested-seal'
                : 'rerun-with-auto-merge-to-start-review',
              status: dryRun ? 'dry_run_unrequested_seal' : 'delivery_review_not_started',
              reason: needsReadyRecovery ? 'sealed_hold_restaged' : 'unrequested_seal_restaged',
              previous_seal: previousSeal,
            });
            continue;
          }
        }
        // All restage/readiness/reviewer decisions precede recovery. This
        // applies equally to candidate and promoted delivery branches.
        const gateRequest = autoMerge && !dryRun
          ? await requestSealedGate({ owner, repo, pr, withRetry, sealedAt: deliveryRecord.sealed_at,
            missingDeclaredContexts: classification.declared_contexts?.never_started, context })
          : undefined;
        currentGateRequest = gateRequest;
        if (gateRequest?.status === GATE_BASE_REFRESH_STATUS) {
          // The sealed head cannot clear its Gate. Keep the seal (no reseal,
          // no rerun) and ask Maint 68 for the new head that resets the count.
          if (canary) canary.seal_state = 'sealed';
          results.push(await stableBaseRefreshResult({ owner, repo, pr, metadata, deliveryContext,
            withRetry, extra: { gate_request: gateRequest, refresh_reason: 'gate_unclearable_on_head' } }));
          continue;
        }
        if (expectedPresealGateHold || gateRequest?.blocked || (gateRequest && gateRequest.mode !== 'existing')) {
          if (canary) canary.seal_state = gateRequest?.blocked ? 'blocked(rerun-refused)' : 'sealed';
          results.push({ ...deliveryContext, status: 'delivery_sealed_checks_pending',
            delivery_disposition: 'awaiting-sealed-gate', blocker_owner: 'ci',
            next_command: 'rerun-after-generated-delivery-seal-gate', gate_request: gateRequest });
          continue;
        }
      }

      // A stable PR's own Gate intentionally rejects staging/reviewing
      // delivery records. Advance the bounded review lifecycle first, then
      // enforce the freshly triggered exact-head Gate once the record is
      // sealed. Legacy/hash and dev-tool lanes retain their original ordering.
      if (classification.status === 'checks_failed') {
        console.log('Failed checks:');
        failedChecks.forEach(c => console.log(`  - ${c.name}: ${c.conclusion}`));
        results.push({
          ...deliveryContext,
          status: 'checks_failed',
          failed_checks: failedChecks.map((check) => ({
            name: check.name,
            conclusion: check.conclusion,
            status: check.status,
          })),
        });
        continue;
      }
  
      if (classification.status === 'checks_pending') {
        console.log('Waiting for checks to complete');
        const missingDeclaredContexts = gateOwnedPythonContexts(
          classification.declared_contexts?.never_started,
        );
        const missingGate = missingDeclaredContexts.length
          ? currentGateRequest || (autoMerge && !dryRun && deliveryRecord
            ? await requestSealedGate({ owner, repo, pr, withRetry,
              sealedAt: deliveryRecord.sealed_at || undefined, missingDeclaredContexts, context }) : undefined)
          : undefined;
        results.push({
          ...deliveryContext,
          status: 'checks_pending',
          ...(missingGate ? { gate_request: missingGate,
            next_command: 'rerun-after-missing-declared-python-gate' } : {}),
          pending_checks: pendingChecks.map((check) => ({
            name: check.name,
            conclusion: check.conclusion,
            status: check.status,
          })),
        });
        continue;
      }

      // Stable candidate PRs may advance from staging -> reviewing -> sealed
      // without pre-merge evidence. The evidence artifact authorizes only the
      // irreversible merge, so lifecycle progress cannot deadlock behind the
      // artifact that the sealed state is responsible for producing.
      if (!candidateEvidenceAllowsMutation({
        branch: pr.head.ref,
        evidenceOnly,
        authorized: candidateEvidenceAuthorized
          || prepareOnly
          || hasCampaignCommitAuthorization(campaignCommitAuthorization),
      })) {
        console.log('Candidate merge blocked: pre-merge evidence was not persisted successfully');
        results.push({
          ...deliveryContext,
          delivery_disposition: 'awaiting-canary-evidence',
          blocker_owner: 'maint-71',
          next_command: 'rerun-active-sync-hash-candidate',
          status: 'candidate_evidence_required',
        });
        continue;
      }

      if (
        requestedSyncHash === 'campaign'
        && !prepareOnly
        && !campaignAuthorizationAllowsMerge({
          authorization: campaignCommitAuthorization,
          result: deliveryContext,
        })
      ) {
        console.log('Campaign merge blocked: exact-head fleet authorization is missing or stale');
        results.push({
          ...deliveryContext,
          delivery_disposition: 'awaiting-campaign-authorization',
          blocker_owner: 'maint-71',
          next_command: 'rerun-active-sync-hash-campaign',
          status: 'campaign_authorization_required',
        });
        continue;
      }
  
      // All checks passed. For an actual merge, run the runtime AC guard before
      // the final exact-head/thread query so no intervening network action sits
      // between the hard review gate and the merge call.
      const mergeIntended = autoMerge && !dryRun && !recoveredMergedCandidate;
      const willMerge = mergeIntended && !prepareOnly;
      // Strict required-status-check rules evaluate the merge result. If the
      // head is behind main, every merge strategy creates a new result without
      // the head's Gate context. A leased generated delivery must be refreshed
      // by its producer: updateBranch would change the tree without reminting
      // the immutable desired-tree lease. Ordinary branches may still update.
      if (requiresStrictGateBranchUpdate({
        pr,
        requiredContexts,
        willMerge: mergeIntended,
      })) {
        if (scopedShipment) {
          results.push({ ...deliveryContext, status: 'delivery_contract_blocked',
            delivery_reason: 'lms_guard_shipment_receiver_base_changed' });
          continue;
        }
        try {
          if (stableDelivery) {
            await restageStableDelivery({
              owner,
              repo,
              pr,
              record: deliveryRecord,
              dryRunMode: false,
              baseRefreshHeadSha: pr.head.sha,
            });
            results.push(await stableBaseRefreshResult({
              owner, repo, pr, metadata, deliveryContext, withRetry,
            }));
            continue;
          }
          const devToolRefresh = devToolBaseRefreshResult(deliveryContext);
          if (devToolRefresh) {
            results.push(devToolRefresh);
            continue;
          }
          await withRetry((client) => client.rest.pulls.updateBranch({
            owner,
            repo,
            pull_number: pr.number,
            expected_head_sha: pr.head.sha,
          }));
          console.log(`Requested branch update for behind PR #${pr.number}; awaiting fresh Gate`);
          results.push({
            ...deliveryContext,
            delivery_disposition: 'awaiting-review-window',
            blocker_owner: 'maint-71',
            next_command: 'rerun-after-updated-branch-gate',
            status: 'review_window_pending',
            branch_update_started: true,
          });
        } catch (error) {
          rethrowPrimaryRateLimit(error);
          const message = String(error?.message || error);
          console.log(`Unable to update behind PR #${pr.number}: ${message}`);
          results.push({ ...deliveryContext, status: 'branch_update_failed', error: message });
        }
        continue;
      }
      if (willMerge) {
        try {
          await assertRuntimeAcMergeAllowed({
            github,
            core,
            owner,
            repo,
            prNumber: pr.number,
            withRetry,
            source: 'maint-71-merge-sync-prs',
            allowSealedSyncDelivery: stableDelivery,
          });
        } catch (guardError) {
          rethrowPrimaryRateLimit(guardError);
          const message = String(guardError?.message || guardError);
          console.log(`Runtime AC merge guard blocked PR #${pr.number}: ${message}`);
          results.push({
            ...deliveryContext,
            status: 'merge_blocked_runtime_ac',
            error: message,
          });
          continue;
        }
      }

      const finalGate = await confirmExactHeadReviewClear({
        owner,
        repo,
        pr,
        expectMerged: recoveredMergedCandidate,
        requireSealedDelivery: stableDelivery && !recoveredMergedCandidate,
        requireVerifiedHead: generatedDeliveryRequiresVerifiedHead(pr.head.ref),
        requireGeneratedDeliveryGate: !recoveredMergedCandidate,
      });
      adoptFinalCheckEvidence(deliveryContext, finalGate);
      if (!finalGate.ok) {
        console.log(`Final exact-head review gate blocked delivery: ${finalGate.reason}`);
        if (finalGate.reason === 'review_window_pending') {
          results.push({
            ...deliveryContext,
            delivery_disposition: 'awaiting-review-window',
            blocker_owner: 'maint-71',
            next_command: finalGate.reviewWindow?.eligible_at
              ? `rerun-after:${finalGate.reviewWindow.eligible_at}`
              : 'rerun-after-review-window',
            status: 'review_window_pending',
            review_window_eligible_at: finalGate.reviewWindow?.eligible_at || '',
          });
        } else if (finalGate.reason === 'merge_blocked_repository_policy') {
          const outdatedReassessments = finalGate.conversationGate?.reason === 'merge_blocked_repository_policy'
            && finalGate.conversationGate?.required === true && !dryRun
            ? await triggerOutdatedReassessments({
              owner, repo, pr, deliveryRecord: finalGate.freshRecord || deliveryRecord,
              connection: finalGate.reviewThreadConnection,
              reviewerProfiles, manifestEntries, withRetry, core,
            })
            : [];
          results.push({ ...deliveryContext, ...finalGate.conversationGate,
            conversation_resolution: finalGate.conversationGate,
            review_state: 'blocked', status: 'merge_blocked_repository_policy',
            ...(outdatedReassessments.length ? { outdated_reassessments: outdatedReassessments } : {}) });
        } else if (finalGate.reason === 'review_blocked') {
          const reviewBlock = classifyReviewBlockedDisposition({
            activeReviewThreadCount: finalGate.activeReviewThreads,
            reviewThreads: finalGate.reviewThreads || [],
            findingEvidence: finalGate.reviewDisposition,
            manifestSources,
            reviewerProfiles,
            reviewPolicyLoaded,
          });
          results.push({
            ...deliveryContext,
            delivery_disposition: 'review-blocked',
            blocker_owner: reviewBlock?.blocker_owner || 'closer',
            next_command: reviewBlock?.next_command || (
              finalGate.activeReviewThreads < 0
                ? 'retry-review-thread-query'
                : 'resolve-active-review-threads'
            ),
            status: 'review_blocked',
            active_review_thread_count: finalGate.activeReviewThreads,
          });
        } else if (finalGate.reason === 'delivery_seal_changed') {
          results.push({
            ...deliveryContext,
            delivery_disposition: 'awaiting-review-settlement',
            blocker_owner: 'maint-71',
            next_command: 'restage-changed-delivery-record',
            status: 'sealed_head_mismatch',
            delivery_reason: finalGate.deliveryReason || 'delivery_seal_changed',
          });
        } else if (finalGate.reason === 'head_commit_unverified') {
          results.push({
            ...deliveryContext,
            delivery_disposition: 'unsigned-head-blocked',
            blocker_owner: 'maint-68',
            next_command: 'refresh-with-github-signed-sync-commit',
            status: 'head_commit_unverified',
            observed_head_sha: finalGate.freshHeadSha || '',
            signature_state: finalGate.signatureState || 'MISSING',
          });
        } else if (['checks_failed', 'checks_pending'].includes(finalGate.reason)) {
          const finalClassification = finalGate.finalCheckEvidence?.classification || {};
          results.push({
            ...deliveryContext,
            delivery_disposition: finalGate.reason === 'checks_failed'
              ? 'check-failed'
              : 'awaiting-checks',
            blocker_owner: 'consumer',
            next_command: finalGate.reason === 'checks_failed'
              ? 'repair-failing-gate'
              : 'rerun-after-gate-completes',
            status: finalGate.reason,
            failed_checks: (finalClassification.failed || []).map((check) => check.name),
            pending_checks: (finalClassification.pending || []).map((check) => check.name),
          });
        } else {
          results.push({
            ...deliveryContext,
            delivery_disposition: 'awaiting-exact-head',
            blocker_owner: 'maint-71',
            next_command: 'rerun-exact-head-gate',
            status: 'head_changed',
            observed_head_sha: finalGate.freshHeadSha || '',
            gate_reason: finalGate.reason,
          });
        }
        continue;
      }

      if (metadata?.sync_phase === 'canary' && metadata?.plan_id) {
        const sourceBinding = validateSourceDeltaEvidenceBinding({
          metadata,
          deliveryRecord,
          commitMessage: selectedHeadCommit?.message || '',
        });
        if (!sourceBinding.ok) {
          console.log(
            `Immutable source-delta binding failed: ${sourceBinding.errors.join(', ')}`,
          );
          results.push({
            ...deliveryContext,
            status: 'delivery_contract_blocked',
            delivery_disposition: 'source-binding-blocked',
            blocker_owner: 'maint-68',
            next_command: 'refresh-source-delta-delivery',
            source_binding_errors: sourceBinding.errors,
          });
          continue;
        }
        canaryEvidence.push({
          repo: `${owner}/${repo}`,
          plan_id: deliveryRecord.plan_id,
          plan_scope: metadata.plan_scope || 'full',
          scope_base_sha: metadata.scope_base_sha || '',
          source_commit: deliveryRecord.source_commit,
          pr: pr.number,
          head_sha: pr.head.sha,
          evidence_source: recoveredMergedCandidate
            ? 'merged-candidate-recovery'
            : 'open-candidate',
          required_check_state: 'success',
          active_review_thread_count: finalGate.activeReviewThreads,
          review_disposition: finalGate.reviewDisposition,
          delivery_generation: finalGate.reviewDisposition.binding.delivery_generation,
        });
      }

      if (recoveredMergedCandidate) {
        console.log('✓ Recovered green, review-clear evidence from the merged candidate PR');
        results.push({
          ...deliveryContext,
          status: 'evidence_recovered',
          active_review_thread_count: finalGate.activeReviewThreads,
        });
        continue;
      }


      if (prepareOnly) {
        console.log('✓ Exact head prepared for campaign commit');
        results.push({
          ...deliveryContext,
          status: 'campaign_prepared',
          active_review_thread_count: finalGate.activeReviewThreads,
        });
        continue;
      }

      if (!autoMerge) {
        console.log('✓ Ready to merge (auto-merge disabled)');
        results.push({
          ...deliveryContext,
          status: 'ready',
          active_review_thread_count: finalGate.activeReviewThreads,
        });
        continue;
      }
  
      if (dryRun) {
        console.log('✓ Would merge (dry run)');
        results.push({
          ...deliveryContext,
          status: 'dry_run_merge',
          active_review_thread_count: finalGate.activeReviewThreads,
        });
        continue;
      }
  
      // Merge the PR. The final exact-head and live-thread query above is the
      // immediately preceding network gate for this exact head.
  
      try {
        const mergeMethods = ['merge', 'squash', 'rebase'];
        let merged = false;
        let lastError = null;
  
        for (const [methodIndex, merge_method] of mergeMethods.entries()) {
          try {
            if (methodIndex > 0) {
              const retryGate = await confirmExactHeadReviewClear({
                owner,
                repo,
                pr,
                expectMerged: false,
                requireSealedDelivery: stableDelivery,
                requireVerifiedHead: generatedDeliveryRequiresVerifiedHead(pr.head.ref),
                requireGeneratedDeliveryGate: true,
              });
              adoptFinalCheckEvidence(deliveryContext, retryGate);
              if (!retryGate.ok) {
                throw new Error(`merge retry gate blocked: ${retryGate.reason}`);
              }
            }
            await withRetry(
              (client) => client.rest.pulls.merge({
                owner,
                repo,
                pull_number: pr.number,
                sha: pr.head.sha,
                merge_method,
                commit_title: pr.title,
                commit_message:
                  `Automated merge of sync PR\n\n` +
                  `Sync hash: ${requestedSyncHash || metadata?.sync_hash || 'unknown'}\n` +
                  `Delivery generation: ${selection.deliveryRecord?.generation || 'unknown'}`
              }),
              { maxRetries: 0 },
            );
            console.log(`✓ Merged successfully (method=${merge_method})`);
            merged = true;
            break;
          } catch (e) {
            rethrowPrimaryRateLimit(e);
            lastError = e;
            const message = String(e?.message || 'unknown error');
            console.log(`⚠ Merge attempt failed (method=${merge_method}): ${message}`);
            if (!mergeMethodPolicyAllowsFallback(e, merge_method)) {
              break;
            }
          }
        }
  
        if (!merged) {
          throw lastError || new Error('Merge failed');
        }

        if (stableDelivery) {
          try {
            await withRetry((client) => client.rest.issues.addLabels({
              owner,
              repo,
              issue_number: pr.number,
              labels: ['sync:delivery-ready'],
            }));
            await withRetry((client) => client.rest.issues.removeLabel({
              owner,
              repo,
              issue_number: pr.number,
              name: 'sync:delivery-staging',
            }));
          } catch (labelError) {
            rethrowPrimaryRateLimit(labelError);
            core.notice(
              `Merged PR #${pr.number}, but final delivery-label cleanup failed: ` +
                `${labelError.message || labelError}`,
            );
          }
        }
  
        // Delete the branch only when this shipment explicitly permits cleanup.
        if (cleanupBranches) {
          try {
            const cleanup = await deleteSyncBranch({ owner, repo, branch: pr.head.ref, withRetry });
            console.log('✓ Branch deleted');
            results.push({
              ...deliveryContext,
              status: 'branch_deleted',
              ...cleanup,
            });
          } catch (e) {
            rethrowPrimaryRateLimit(e);
            console.log(`⚠ Could not delete branch: ${e.message}`);
            results.push({
              ...deliveryContext,
              status: 'branch_delete_failed',
              error: e.message,
            });
          }

        }

        results.push({
          ...deliveryContext,
          status: 'merged',
        });
      } catch (e) {
        rethrowPrimaryRateLimit(e);
        console.log(`✗ Merge failed: ${e.message}`);
        results.push({
          ...deliveryContext,
          ...syncMergeFailureDisposition(e, finalGate.findingDisposition),
        });
      }
    } catch (e) {
      const message = e.graphqlFallbackError
        ? `${e.message}; GraphQL fallback unavailable: ${e.graphqlFallbackError}` : e.message;
      // Keep `error` byte-identical to today's value (callers match on it);
      // an unreadable Actions permission is reported in its own field.
      const errorRow = { owner, repo, status: 'error', error: message };
      if (actionsPermission.state === 'unreadable') {
        errorRow.actions_permission_error = `Actions permission could not be read: ${actionsPermission.error}`;
      }
      const permissionNote = errorRow.actions_permission_error ? `; ${errorRow.actions_permission_error}` : '';
      console.log(`✗ Error processing ${repo}: ${message}${permissionNote}`);
      results.push(errorRow);

      // A primary rate-limit error that reaches this outer catch is always
      // terminal: withRetry already tried token rotation and found no
      // alternative (see github-api-with-retry.js), so this credential is
      // exhausted for the remainder of the run. Stop instead of calling every
      // remaining repo with a token that is already known to fail.
      if (isPrimaryRateLimitExhausted(e)) {
        const deferredRepos = repositoriesToReconcile.slice(repoIndex + 1);
        for (const deferredEntry of deferredRepos) {
          const [deferredOwner, deferredRepo] = deferredEntry.includes('/')
            ? deferredEntry.split('/')
            : [defaultOwner, deferredEntry];
          results.push({
            owner: deferredOwner || defaultOwner,
            repo: deferredRepo,
            status: 'deferred_rate_limit',
            error: 'Skipped: primary rate limit exhausted earlier in this run.',
          });
        }
        console.log(
          `✗ Primary rate limit exhausted; deferring ${deferredRepos.length} ` +
            'remaining repo(s) instead of calling them with an exhausted credential.',
        );
        break;
      }
    }
  }

  // Summary
  const canaryRefresh = await refreshStableCanaries({
    consumerTipCache,
    canaries: stableCanaries, withRetry, context, core, manifestEntries, cleanupBranches,
    expectedCanaries: expectedCanaryRepos, refreshState,
    enabled: autoMerge && !dryRun && !resolutionOnly && !evidenceOnly,
  });
  if (canaryRefresh.refresh_dispatched > 0) {
    // A no-filter refresh also services missing candidates discovered earlier
    // in this scan. Do not ask the workflow's legacy refresh step to dispatch
    // a second copy while the newly queued run becomes visible to the API.
    for (const result of results) {
      if (result.status === 'stable_base_refresh_required'
        && result.next_command === 'dispatch-maint-68-phase-canary-no-filter') {
        result.next_command = 'rerun-after-maint-68-canary-refresh';
      }
    }
  }
  console.log('\n=== Summary ===');
  console.log(JSON.stringify(results, null, 2));
  const report = buildMergeReport({
    results,
    registeredRepos,
    targetRepos,
    autoMerge,
    dryRun,
    cleanupBranches,
    syncHash: requestedSyncHash,
    run: {
      repository: `${context.repo.owner}/${context.repo.repo}`,
      run_id: context.runId,
      run_number: context.runNumber,
      workflow: context.workflow,
      ref: context.ref,
      sha: context.sha,
    },
  });
  const reportPath = process.env.SYNC_PR_MERGE_REPORT_JSON || 'artifacts/sync-pr-merge-report.json';
  report.dev_tool_candidates = devToolCandidates;
  report.canary_refresh = require('./sync_refresh_diagnostics').compactCanaryRefresh(canaryRefresh);
  const canaryEvidencePath = 'artifacts/sync-canary-evidence.json';
  fs.mkdirSync(path.dirname(reportPath), { recursive: true });
  fs.mkdirSync(path.dirname(canaryEvidencePath), { recursive: true });
  fs.writeFileSync(reportPath, `${JSON.stringify(report, null, 2)}\n`, 'utf8');
  // Later refresh steps run when this report exists, even if another
  // repository's error fails this step (#6311).
  core.setOutput?.('report_written', 'true');
  fs.writeFileSync(
    canaryEvidencePath,
    `${JSON.stringify({
      schema: 'workflows.consumer-sync-canary-evidence/v1',
      version: 1,
      results: canaryEvidence,
    }, null, 2)}\n`,
    'utf8',
  );
  const evidenceValidation = requestedSyncHash === 'candidate'
    ? validateCanaryEvidence(canaryEvidence, expectedCanaryRepos)
    : { ok: true, errors: [], plan_id: '' };
  if (evidenceOnly && !evidenceValidation.ok) {
    core.notice(
      `Canary evidence is incomplete or unsafe: ${evidenceValidation.errors.join(', ')}`,
    );
  }
  const markdownSummary = buildMarkdownSummary(report);
  console.log(markdownSummary);
  await core.summary.addRaw(markdownSummary).write();
  if (!dryRun && !evidenceOnly && report.handoff_records.length > 0) {
    // Fleet-wide refresh: a targeted Maint 71 repos filter must not cause
    // Maint 82 to stale unscanned repos. Dispatch is best-effort so a
    // permissions/transient failure does not fail the reconciler run.
    try {
      await withRetry((client) => client.rest.repos.createDispatchEvent({
        owner: context.repo.owner,
        repo: context.repo.repo,
        event_type: 'sync-dependabot-campaign',
        client_payload: {
          repos: registeredRepos.join(','),
          delivery_handoff_records: report.handoff_records,
        },
      }));
    } catch (dispatchError) {
      if (report.results.some((result) =>
        result.status === 'dev_tool_base_refresh_required')) {
        throw new Error(
          `Maint 82 durable dev-tool base-refresh handoff failed: ${dispatchError.message}`,
        );
      }
      core.notice(
        `Maint 71 handoff dispatch failed (non-blocking): ${dispatchError.message}`,
      );
    }
  }
  
  const merged = report.summary.merged;
  const stale = report.summary.stale_closed;
  const branchesDeleted = report.summary.branch_deleted;
  // A consumer's own red CI (checks_failed) is outside this workflow's control,
  // so it must NOT fail the fleet janitor run — otherwise one red consumer turns
  // every scheduled flush red and forces re-runs. Only genuine sync-system action
  // failures (merge/cleanup/missing-target) are blocking; consumer CI health is
  // surfaced via the merge report and Health 68 instead.
  const blockingFailures = results.filter((result) =>
    isBlockingSyncSystemFailure(result.status),
  );
  const branchDeleteFailures = results.filter((r) => r.status === 'branch_delete_failed');
  if (branchDeleteFailures.length > 0) {
    core.notice(
      `${branchDeleteFailures.length} sync branch(es) could not be deleted; ` +
        'the next scheduled run retries the cleanup.',
    );
  }
  const checksFailed = results.filter((r) => r.status === 'checks_failed');
  if (checksFailed.length > 0) {
    core.notice(
      `${checksFailed.length} consumer sync PR(s) have failing checks (consumer CI); ` +
        `left open, not treated as a janitor failure.`,
    );
  }
  const failed = dryRun ? 0 : blockingFailures.length;
  const pending = report.summary.checks_pending;
  const ready = report.summary.ready;
  
  console.log(`\nMerged: ${merged}`);
  console.log(`Stale closed: ${stale}`);
  console.log(`Leftover branches deleted: ${branchesDeleted}`);
  console.log(`Failed: ${failed}`);
  console.log(`Pending: ${pending}`);
  console.log(`Ready (not auto-merged): ${ready}`);
  const actionsDisabled = results
    .filter((result) => result.status === 'consumer_actions_disabled')
    .map((result) => `${result.owner}/${result.repo}`);
  const refreshable = results.filter((result) => result.status === 'stable_base_refresh_required');
  const exclusionLine = 'Consumers excluded (Actions disabled): '
    + `${actionsDisabled.length ? actionsDisabled.join(', ') : 'none'}; `
    + `blocking: ${blockingFailures.length}; refreshable: ${refreshable.length}`;
  console.log(exclusionLine);
  if (actionsDisabled.length > 0) core.notice(exclusionLine);
  if (dryRun && blockingFailures.length > 0) {
    core.notice(
      `Dry run observed ${blockingFailures.length} blocking result(s); ` +
        'report-only mode remains successful.',
    );
  }
  
  if (failed > 0) {
    const blockingStatuses = [...new Set(blockingFailures.map((result) => result.status))];
    core.setFailed(
      `${failed} blocking sync-system failure(s): ${blockingStatuses.join(', ')}`,
    );
  }
}

module.exports = {
  readConsumerActionsPermission,
  readDevToolCandidateAccounting,
  runAgentsGuardRecoveryTargets,
  recoverCancelledAgentsGuard,
  reconcileLegacyCanaryHistory,
  deleteSyncBranch,
  preserveFrozenCanaryRefresh,
  repositoryConversationGate,
  syncMergeFailureDisposition,
  confirmExactHeadSyncFindingGate,
  collectSyncFindingEvidence,
  MAX_FORCED_RESTAGES,
  CLAIM_EXPIRY,
  requestForcedSealRestage,
  STALE_CANARY_HOURS,
  CANARY_REFRESH_DEBOUNCE_MS,
  CANARY_SEALED_REFRESH_WAIT_MS,
  CANCELLED_GATE_MAX_ATTEMPT,
  PASSING_GATE_MAX_ATTEMPT,
  GATE_BASE_REFRESH_STATUS,
  BASE_REFRESH_HEAD_EVIDENCE,
  baseRefreshPendingOnHead,
  integrationStagingPass,
  stableBaseRefreshResult,
  deferSealedCanaryRefresh,
  canaryRefreshDecision,
  refreshPlanContext,
  verifiedCanaryRefreshPlan,
  readCanaryRefreshState,
  buildCanaryStandInEvidenceForPromotion,
  refreshReceiptDiagnostic,
  canaryRefreshDiagnostics,
  reportCanaryRefreshDiagnostics,
  dispatchCanaryRefresh,
  dispatchCandidateRefreshFromReport,
  canaryNeedsRefresh,
  isExpectedPresealGateFailure,
  gateRunEvaluatesSeal,
  refreshStableCanaries,
  routeCanaryReviewUpstream,
  buildCanaryPromotionEvidence,
  missingCanaryDrains,
  dispatchCanaryPromotion,
  dispatchDeliveryRefresh,
  reportSealedPromotionHealth,
  publishPromotionHealthCheck,
  sealedPromotionHealth,
  prepareIntegrationDelivery,
  requestSealedGate,
  independentVerificationDeliveryUnchanged,
  adoptFinalCheckEvidence,
  confirmedClosedPrIdentity,
  devToolBaseRefreshResult,
  campaignNoChangeRequiresLiveGate,
  qualifyNoChangeMergedHead,
  collectReviewerEvidence,
  enforceGeneratedDeliveryRequiredContexts,
  ensureExactHeadReviewRequest,
  hasCompleteReviewThreadEvidence,
  hasExplicitSameHeadReviewerAcceptance,
  legacyStatusAsCheck,
  listMaint71PullRequests,
  mergeMethodPolicyAllowsFallback,
  normalizeReviewPolicy,
  nativeConversationBinding,
  nativeConversationMarker,
  acceptanceCommentLocation,
  parseReviewReassessmentRequest,
  readConsumerDeclaredContexts,
  reviewReassessmentMarker,
  runReviewReassessment,
  triggerOutdatedReassessments,
  reviewRequestMarker,
  parseNoChangeEvidenceDocument,
  parseReviewResolutionProofs,
  run,
  APP_REST_READS,
  createAppReadRouter,
  formatAppReadStats,
  selectReconciliationTargets,
  isResolvableProofThread,
  validateReviewResolutionProof,
};
