'use strict';

const crypto = require('crypto');
const {
  findOrCreateTracker,
  updateTrackerBody,
} = require('../sync_tracker_state.js');
const { mergeEligibility, parseDeliveryRecord } = require('../sync_pr_lease_contract');

const CAMPAIGN_SCHEMA = 'sync-dependabot-campaign/v1';
const CAMPAIGN_MARKER = 'sync-dependabot-campaign:v1';
const CAMPAIGN_TITLE = 'Sync/Dependency campaign queue';
const CAMPAIGN_TITLE_PATTERN = /^Sync\/(?:Dependency|Dependabot) campaign queue$/;
// The persisted schema, dispatch slug, label, and counters retain the historical
// Dependabot name so existing campaign state remains readable across the Renovate
// migration. User-facing text is bot-agnostic because both bot authors are tracked.
const LABEL_CAMPAIGN = 'campaign:sync-dependabot';
const LABEL_ACTIVE = 'campaign:active';
const LABEL_NEEDS_LOCAL_CODEX = 'campaign:needs-local-codex';
const SYNC_BRANCH_PREFIX = 'sync/workflows-';
const DEV_TOOL_SYNC_BRANCH_PREFIX = 'deps/sync-dev-versions-';
const DEFAULT_MAX_ATTEMPTS = 3;
const DEFAULT_MAX_RETAINED_ITEMS = 120;
const DEFAULT_MAX_SOURCE_REVIEW_HISTORY = 80;
const DELIVERY_HANDOFF_SCHEMA = 'workflows-generated-delivery-handoff/v1';
const DEFAULT_MAX_DELIVERY_HANDOFFS = 80;
const MAX_ISSUE_BODY_LENGTH = 60000;
const MAX_MARKER_ITEMS = 80;
const MAX_QUEUE_ROWS = 15;
const MAX_DETAIL_ITEMS = 10;
const MAX_THREADS_PER_ITEM = 4;
const DEFAULT_BOT_AUTHORS = [
  'Copilot',
  'copilot[bot]',
  'copilot-pull-request-reviewer',
  'github-actions[bot]',
  'coderabbitai[bot]',
  'chatgpt-codex-connector[bot]',
];
const DEFAULT_IGNORED_PATHS = ['.agents/'];
const OWNER_EXCLUDED_REPOSITORIES = ['stranske/Collab-Admin'];

const ACTIVE_STATUSES = new Set([
  'needs-local-codex',
  'local-codex-source-fixed-candidate',
  'local-codex-superseded-sync-candidate',
  'local-codex-claimed',
  'retryable-error',
]);

function cleanString(value) {
  return String(value || '').trim();
}

function cleanInteger(value) {
  const number = Number(value);
  return Number.isInteger(number) && number > 0 ? number : null;
}

function cleanArray(values) {
  return Array.isArray(values) ? values.filter(Boolean) : [];
}

function normaliseLogin(value) {
  return cleanString(value).toLowerCase();
}

function repositoryIdentity(value) {
  if (typeof value === 'object' && value) {
    const record = value;
    value = record.repository || record.repo || record.fullName || record.full_name;
    if (!value) {
      const itemId = cleanString(record.matching_item_id);
      const match = itemId.match(/^[^:]+:([^#]+)#\d+:/);
      const pullUrl = cleanString(record.matching_pr_url).match(/^https:\/\/github\.com\/([^/]+\/[^/]+)\/pull\/\d+/i);
      const sourceKey = cleanString(record.source_review_key).match(/^([^:]+\/[^:]+):/);
      value = match ? match[1] : pullUrl ? pullUrl[1] : sourceKey ? sourceKey[1] : '';
    }
  }
  return cleanString(value).split('#', 1)[0].toLowerCase();
}

function excludedRepositorySet(excludedRepos = OWNER_EXCLUDED_REPOSITORIES) {
  return new Set([...OWNER_EXCLUDED_REPOSITORIES, ...cleanArray(excludedRepos)]
    .map(repositoryIdentity).filter(Boolean));
}

function isOwnerExcludedRepository(value, excludedRepos = OWNER_EXCLUDED_REPOSITORIES) {
  return excludedRepositorySet(excludedRepos).has(repositoryIdentity(value));
}

function excludeOwnerBlockedRecords(records = [], excludedRepos = OWNER_EXCLUDED_REPOSITORIES) {
  return cleanArray(records).filter((record) => !isOwnerExcludedRepository(record, excludedRepos));
}

function projectOwnerExclusions(state = {}) {
  let nestedCandidatePruned = false;
  const items = excludeOwnerBlockedRecords(state.items).map((item) => {
    if (!item?.source_fixed_candidate || !isOwnerExcludedRepository(item.source_fixed_candidate)) return item;
    nestedCandidatePruned = true;
    const { source_fixed_candidate: _candidate, ...eligibleItem } = item;
    const projectedItem = item.status === 'local-codex-source-fixed-candidate'
      ? { ...eligibleItem, status: 'needs-local-codex' }
      : eligibleItem;
    // Compact markers retain queue annotations. Recalculate them after removing
    // a candidate so validation and the watcher see the same claimability.
    return annotateLocalCodexQueueState(projectedItem);
  });
  const handoffs = excludeOwnerBlockedRecords(state.delivery_handoffs);
  const errors = excludeOwnerBlockedRecords(state.errors);
  const history = excludeOwnerBlockedRecords(state.source_review_history);
  const reconciliationErrors = excludeOwnerBlockedRecords(state.handoff_reconciliation_errors);
  const blockedKeys = excludeOwnerBlockedRecords(state.handoff_verification_blocked_keys);
  const reassessments = excludeOwnerBlockedRecords(state.handoff_reassessments);
  const cachedClaims = cleanArray(state.stats?.local_codex_claims?.items);
  const claims = excludeOwnerBlockedRecords(cachedClaims);
  const pruned = nestedCandidatePruned || items.length !== cleanArray(state.items).length
    || handoffs.length !== cleanArray(state.delivery_handoffs).length
    || errors.length !== cleanArray(state.errors).length
    || history.length !== cleanArray(state.source_review_history).length
    || reconciliationErrors.length !== cleanArray(state.handoff_reconciliation_errors).length
    || blockedKeys.length !== cleanArray(state.handoff_verification_blocked_keys).length
    || reassessments.length !== cleanArray(state.handoff_reassessments).length
    || claims.length !== cachedClaims.length;
  if (!pruned) return state;
  return {
    ...state,
    // Cached validation describes the unfiltered state and can retain excluded records.
    validation: null,
    items,
    delivery_handoffs: handoffs,
    errors,
    source_review_history: history,
    handoff_reconciliation_errors: reconciliationErrors,
    handoff_verification_blocked_keys: blockedKeys,
    handoff_reassessments: reassessments,
    stats: {
      ...(state.stats || {}),
      ...deriveItemStats(items),
      repos_requested: 'unavailable-after-owner-exclusion',
      repos_checked: 'unavailable-after-owner-exclusion',
      repos_failed: 'unavailable-after-owner-exclusion',
      sync_prs_open: 'unavailable-after-owner-exclusion',
      dependabot_prs_open: 'unavailable-after-owner-exclusion',
      active_review_threads: 'unavailable-after-owner-exclusion',
    },
  };
}

function labelsForPullRequest(pr = {}) {
  return cleanArray(pr.labels).map((label) =>
    typeof label === 'string' ? label : cleanString(label?.name)
  );
}

function parseCsv(value) {
  if (Array.isArray(value)) {
    return value.map(cleanString).filter(Boolean);
  }
  return cleanString(value)
    .split(',')
    .map(cleanString)
    .filter(Boolean);
}

function truncate(value, limit = 280) {
  const text = cleanString(value).replace(/\s+/g, ' ');
  if (text.length <= limit) {
    return text;
  }
  return `${text.slice(0, Math.max(0, limit - 3))}...`;
}

function sha256Short(value, length = 16) {
  return crypto.createHash('sha256').update(String(value)).digest('hex').slice(0, length);
}

function isSyncPullRequest(pr = {}) {
  const headRef = cleanString(pr.head?.ref || pr.headRefName || pr.headRef || pr.head_ref);
  const title = cleanString(pr.title).toLowerCase();
  const body = cleanString(pr.body);
  const labels = labelsForPullRequest(pr).map((label) => label.toLowerCase());
  return (
    headRef.startsWith(SYNC_BRANCH_PREFIX) ||
    headRef.startsWith(DEV_TOOL_SYNC_BRANCH_PREFIX) ||
    title.startsWith('chore: sync workflow templates') ||
    labels.includes('sync') ||
    body.includes('workflows-sync-lifecycle')
  );
}

function isDependabotPullRequest(pr = {}) {
  const login = normaliseLogin(pr.user?.login || pr.author?.login || pr.author);
  const headRef = cleanString(pr.head?.ref || pr.headRefName || pr.headRef || pr.head_ref);
  // Detects both Dependabot and Renovate dependency PRs. Renovate replaces Dependabot fleet-wide;
  // the campaign keeps tracking both under the 'dependabot' classification for backward compatibility.
  return (
    login === 'dependabot[bot]' || login === 'app/dependabot' || headRef.startsWith('dependabot/') ||
    login === 'renovate[bot]' || login === 'app/renovate' || headRef.startsWith('renovate/')
  );
}

function classifyPullRequest(pr = {}) {
  if (isSyncPullRequest(pr)) {
    return 'sync';
  }
  if (isDependabotPullRequest(pr)) {
    return 'dependabot';
  }
  return '';
}

function botAuthorSet(botAuthors = DEFAULT_BOT_AUTHORS) {
  return new Set(parseCsv(botAuthors).map(normaliseBotLogin).filter(Boolean));
}

// REST app logins may include [bot]; GraphQL commonly returns the bare login.
// Canonicalize both sides of this configured reviewer allowlist, not PR authors.
function normaliseBotLogin(value) {
  return normaliseLogin(value).replace(/\[bot\]$/, '');
}

function pathIgnored(path, ignoredPaths = DEFAULT_IGNORED_PATHS) {
  const cleanPath = cleanString(path);
  return parseCsv(ignoredPaths).some((prefix) => cleanPath.startsWith(prefix));
}

function normaliseReviewThread(thread = {}, options = {}) {
  if (thread.isResolved === true || thread.isOutdated === true) {
    return null;
  }

  const authors = botAuthorSet(options.botAuthors);
  const comments = cleanArray(thread.comments?.nodes || thread.comments || []);
  const botComments = comments.filter((comment) =>
    authors.has(normaliseBotLogin(comment.author?.login || comment.user?.login))
  );

  if (!botComments.length) {
    return null;
  }

  const firstBotComment = botComments[0];
  const path = cleanString(thread.path || firstBotComment.path);
  if (pathIgnored(path, options.ignoredPaths)) {
    return null;
  }

  return {
    id: cleanString(thread.id || firstBotComment.id || firstBotComment.databaseId),
    path,
    line: cleanInteger(thread.line || firstBotComment.line || firstBotComment.originalLine),
    url: cleanString(firstBotComment.url || firstBotComment.html_url),
    author: cleanString(firstBotComment.author?.login || firstBotComment.user?.login),
    created_at: cleanString(firstBotComment.createdAt || firstBotComment.created_at),
    body_preview: truncate(firstBotComment.bodyText || firstBotComment.body || '', 160),
    comments_count: comments.length,
    bot_comments_count: botComments.length,
  };
}

function collectActiveBotThreads(reviewThreads = [], options = {}) {
  return reviewThreads
    .map((thread) => normaliseReviewThread(thread, options))
    .filter(Boolean)
    .sort((a, b) => {
      const pathCompare = a.path.localeCompare(b.path);
      if (pathCompare !== 0) {
        return pathCompare;
      }
      return (a.line || 0) - (b.line || 0);
    });
}

function buildQueueItem({
  repoFullName,
  pr,
  threads,
  classification,
  now,
  defaultOwner,
  currentSyncHash = '',
} = {}) {
  const repo = cleanString(repoFullName);
  const prNumber = cleanInteger(pr?.number);
  const headSha = cleanString(pr?.head?.sha || pr?.headSha || pr?.head_sha);
  const headRef = cleanString(pr?.head?.ref || pr?.headRefName || pr?.headRef);
  const threadIds = collectThreadIds(threads);
  const fingerprint = sha256Short(`${repo}#${prNumber}:${headSha}:${threadIds.join(',')}`, 20);
  const resolvedClassification = classification || classifyPullRequest(pr);
  const kind = `${resolvedClassification}-review-comments`;
  const sourceRepo = resolvedClassification === 'sync'
    ? `${defaultOwner || repo.split('/')[0]}/Workflows`
    : repo;
  const reviewSignature = reviewSignatureForThreads(threads);
  const sourceReviewKey = reviewSignature
    ? `${sourceRepo}:${resolvedClassification}:${reviewSignature}`
    : '';
  const preferredWorkdir =
    resolvedClassification === 'sync' ? 'Workflows' : repo.split('/').slice(-1)[0] || '';

  return {
    id: `${kind}:${repo}#${prNumber}:${fingerprint}`,
    status: 'needs-local-codex',
    kind,
    classification: resolvedClassification,
    repo,
    pr_number: prNumber,
    pr_title: cleanString(pr?.title),
    pr_url: cleanString(pr?.html_url || pr?.url),
    head_ref: headRef,
    head_sha: headSha,
    base_ref: cleanString(pr?.base?.ref || pr?.baseRefName || pr?.baseRef),
    source_repo: sourceRepo,
    preferred_workdir: preferredWorkdir,
    source_sync: sourceSyncStateFor(resolvedClassification, headRef, currentSyncHash),
    review_signature: reviewSignature,
    source_review_key: sourceReviewKey,
    review_thread_count: threads.length,
    review_comment_count: threads.reduce((sum, thread) => sum + (thread.comments_count || 0), 0),
    review_thread_ids: threadIds,
    review_threads: threads.slice(0, MAX_THREADS_PER_ITEM).map(compactReviewThread),
    first_seen_at: now,
    updated_at: now,
    attempts: 0,
    lease: null,
  };
}

function compactReviewThread(thread = {}) {
  return {
    id: cleanString(thread.id),
    path: cleanString(thread.path),
    line: cleanInteger(thread.line),
    url: cleanString(thread.url),
    author: cleanString(thread.author),
    body_preview: truncate(thread.body_preview, 120),
    comments_count: Number(thread.comments_count || 0),
    bot_comments_count: Number(thread.bot_comments_count || 0),
  };
}

function collectThreadIds(threads = []) {
  return cleanArray(threads)
    .map((thread) => cleanString(thread.id))
    .filter(Boolean)
    .sort();
}

function normalizeSyncHash(value) {
  const text = cleanString(value);
  if (!text) return '';
  return text.startsWith(SYNC_BRANCH_PREFIX) ? text.slice(SYNC_BRANCH_PREFIX.length) : text;
}

function sourceSyncStateFor(classification, headRef, currentSyncHash) {
  if (classification !== 'sync') {
    return null;
  }
  const cleanHeadRef = cleanString(headRef);
  const pr_sync_hash = cleanHeadRef.startsWith(SYNC_BRANCH_PREFIX)
    ? normalizeSyncHash(cleanHeadRef)
    : '';
  const current_sync_hash = normalizeSyncHash(currentSyncHash);
  let status = 'unknown';
  if (pr_sync_hash && current_sync_hash) {
    status = pr_sync_hash === current_sync_hash ? 'current' : 'superseded';
  }
  return {
    schema: 'sync-dependabot-campaign-source-sync/v1',
    current_sync_hash,
    pr_sync_hash,
    status,
  };
}

function reviewSignatureForThreads(threads = []) {
  const entries = cleanArray(threads)
    .map((thread) => [
      cleanString(thread.path),
      truncate(thread.body_preview || thread.bodyText || thread.body || '', 200),
    ].join(':'))
    .filter((entry) => entry !== ':')
    .sort();
  return entries.length ? sha256Short(entries.join('\n'), 20) : '';
}

function sourceFixedCandidateFor(discovered = {}, finishedBySourceReviewKey = new Map()) {
  const key = cleanString(discovered.source_review_key);
  if (!key) {
    return null;
  }
  const finished = finishedBySourceReviewKey.get(key);
  if (!finished || finished.id === discovered.id) {
    return null;
  }
  return {
    matching_item_id: cleanString(finished.matching_item_id || finished.id),
    matching_pr_url: cleanString(finished.matching_pr_url || finished.pr_url),
    finished_at: cleanString(finished.finished_at),
    result_summary: truncate(finished.result_summary || finished.result?.summary, 180),
  };
}

function compactSourceReviewHistoryEntry(item = {}) {
  const sourceReviewKey = cleanString(item.source_review_key);
  if (!sourceReviewKey) {
    return null;
  }
  return {
    source_review_key: sourceReviewKey,
    review_signature: cleanString(item.review_signature),
    matching_item_id: cleanString(item.matching_item_id || item.id),
    matching_pr_url: cleanString(item.matching_pr_url || item.pr_url),
    finished_at: cleanString(item.finished_at),
    result_summary: truncate(item.result_summary || item.result?.summary, 180),
  };
}

function buildSourceReviewHistory(previousState = {}, previousItems = [], limit = DEFAULT_MAX_SOURCE_REVIEW_HISTORY) {
  const retainedHistory = cleanArray(previousState.source_review_history)
    .map(compactSourceReviewHistoryEntry)
    .filter(Boolean);
  const newlyFinished = cleanArray(previousItems)
    .filter((item) => item.status === 'local-codex-finished')
    .map(compactSourceReviewHistoryEntry)
    .filter(Boolean);
  const byKey = new Map();
  for (const entry of [...retainedHistory, ...newlyFinished]) {
    byKey.set(entry.source_review_key, entry);
  }
  return [...byKey.values()]
    .sort((a, b) => cleanString(b.finished_at).localeCompare(cleanString(a.finished_at)))
    .slice(0, Number(limit) || DEFAULT_MAX_SOURCE_REVIEW_HISTORY);
}

function isLeaseExpired(item = {}, now = new Date()) {
  const expiresAt = cleanString(item.lease?.expires_at);
  if (!expiresAt) {
    return true;
  }
  return new Date(expiresAt).getTime() <= now.getTime();
}

function normalizeDeliveryHandoff(record = {}, observedAt = '') {
  if (cleanString(record.schema) !== DELIVERY_HANDOFF_SCHEMA) return null;
  if (Object.hasOwn(record, 'cleanup_branches') && typeof record.cleanup_branches !== 'boolean') return null;
  const repository = cleanString(record.repository);
  const pr = cleanInteger(record.pr);
  const headSha = cleanString(record.head_sha);
  const generation = cleanString(record.delivery_generation);
  const disposition = cleanString(record.disposition);
  const blockerOwner = cleanString(record.blocker_owner);
  const nextCommand = cleanString(record.next_command);
  const checkState = cleanString(record.check_state);
  const reviewState = cleanString(record.review_state);
  if (!repository || !pr || !headSha || !generation) return null;
  // Require the full restart/routing contract so durable records can classify exceptions.
  if (!disposition || !blockerOwner || !nextCommand || !checkState || !reviewState) return null;
  const continuationRecord = record.continuation && typeof record.continuation === 'object'
    ? record.continuation
    : {};
  const continuation = {
    class: cleanString(continuationRecord.class),
    lane: cleanString(continuationRecord.lane),
    reason: cleanString(continuationRecord.reason),
    resume_after: cleanString(continuationRecord.resume_after),
    key: cleanString(continuationRecord.key),
  };
  return {
    schema: DELIVERY_HANDOFF_SCHEMA,
    repository,
    pr,
    branch: cleanString(record.branch),
    head_sha: headSha,
    delivery_generation: generation,
    lane: cleanString(record.lane),
    plan_id: cleanString(record.plan_id),
    plan_scope: cleanString(record.plan_scope),
    scope_base_sha: cleanString(record.scope_base_sha),
    source_commit: cleanString(record.source_commit),
    canary_baseline_evidence_json: cleanString(record.canary_baseline_evidence_json),
    campaign_no_change_evidence_json: cleanString(record.campaign_no_change_evidence_json),
    ...(typeof record.cleanup_branches === 'boolean'
      ? { cleanup_branches: record.cleanup_branches } : {}),
    disposition,
    blocker_owner: blockerOwner,
    next_command: nextCommand,
    check_state: checkState,
    review_state: reviewState,
    continuation,
    ...(cleanString(record.closure_observed_head_sha)
      ? { closure_observed_head_sha: cleanString(record.closure_observed_head_sha) }
      : {}),
    ...(cleanString(record.checks_recovery_head)
      ? { checks_recovery_head: cleanString(record.checks_recovery_head) }
      : {}),
    ...(cleanString(record.review_recovery_head)
      ? { review_recovery_head: cleanString(record.review_recovery_head) }
      : {}),
    // Preserve Maint 71's source observation time across the campaign reducer.
    // Replacing it with this run's time would make a delayed old handoff look new.
    observed_at: cleanString(record.observed_at || observedAt),
  };
}

function deliveryHandoffIdentity(record = {}, continuation = {}) {
  return [
    cleanString(record.repository),
    cleanInteger(record.pr),
    cleanString(continuation.lane),
    cleanString(continuation.key),
  ].join('\u0000');
}

function summaryValue(value, fallback = '-') {
  const normalized = cleanString(value).replace(/[\u0000-\u001f\u007f]/g, ' ');
  return normalized || fallback;
}

function preparedDeliveryContinuation(record = {}) {
  const continuation = record.continuation || {};
  // A campaign-prepared delivery must resume the campaign selector, not the
  // ordinary delivery selector: only the campaign path rebuilds and supplies
  // the fleet-wide exact-head authorization required before any merge. Candidate
  // preparation remains terminal because it is evidence for that later commit.
  if (
    continuation.class === 'terminal'
    && continuation.lane === 'delivery'
    && continuation.reason === 'campaign_prepared'
    && record.next_command === 'merge-current-delivery'
  ) {
    return {
      ...continuation,
      class: 'transient',
      lane: 'campaign',
      reason: 'campaign_prepared_authorization',
      resume_after: record.observed_at,
    };
  }
  return continuation;
}

// Candidate PRs merge only in a campaign commit, and Maint 82 woke the campaign selector only from a *delivery*
// handoff at campaign_prepared. When every delivery of a plan merged on its own (delivery lane, scheduled pass), the
// prepared candidates were terminal with nothing left to wake the commit: 3 of the 4 candidate batches from
// 2026-11-08 to 2026-11-10 needed a manual campaign dispatch, and on 2026-11-11 PAEM#2493, TPP#1739 and
// trip-planner#2024 sat prepared after all 13 deliveries had merged. This plans ONE campaign continuation per plan
// once every candidate record of the plan is sealed and prepared (campaign_prepared / merge-current-delivery),
// without waiting for non-candidate deliveries of the plan to finish. Its key binds the candidates' exact heads, so
// an acknowledged run is not repeated until a head changes.
function campaignPlanKey(record) {
  return [record.plan_id, record.plan_scope, record.scope_base_sha, record.source_commit].join('\u0000');
}

function heldCampaignPlans(handoffs, blockedKeys) {
  return new Set(handoffs.filter(record =>
    reviewBlockedCampaignHandoff(record) || blockedKeys.has(`${record.repository}#${record.pr}`),
  ).map(campaignPlanKey));
}

function campaignNoChangeEvidenceForPlan(handoffs = [], planKey = '') {
  for (const record of handoffs) {
    if (campaignPlanKey(record) !== planKey) continue;
    const evidence = cleanString(record.campaign_no_change_evidence_json);
    if (evidence) return evidence;
  }
  return '';
}

// A repository whose delivery of this plan already merged or still has an open delivery PR needs no
// no-change evidence: a merged delivery is recovered from the merged PR (status=merged), and an open
// delivery has its own PR rather than a no-change diff. Maint 71 emits campaign_no_change_evidence_json
// only on the campaign lane, so a plan whose non-candidate deliveries ran on the delivery lane would
// otherwise wait on evidence nothing produces (Workflows#6097, Workflows#6415).
function isPlanDeliveryWithPr(record, planKey) {
  if (campaignPlanKey(record) !== planKey
    || record.branch !== 'sync/workflows-delivery'
    || record.continuation?.lane === 'candidate') {
    return false;
  }
  const cls = record.continuation?.class;
  const reason = record.continuation?.reason;
  if (cls === 'terminal') {
    return reason === 'merged' || reason === 'campaign_prepared';
  }
  return cls === 'transient' || cls === 'actionable';
}

function planRequiresCampaignNoChangeEvidence(handoffs = [], planKey = '', candidates = [], registeredRepos = []) {
  const candidateRepos = new Set(candidates
    .map((record) => repositoryIdentity(record.repository))
    .filter(Boolean));
  const deliveredRepos = new Set(handoffs
    .filter((record) => isPlanDeliveryWithPr(record, planKey))
    .map((record) => repositoryIdentity(record.repository))
    .filter(Boolean));
  const registered = cleanArray(registeredRepos)
    .map((repo) => cleanString(repo))
    .filter((repo) => repo && !isOwnerExcludedRepository(repo));
  if (registered.length > 0) {
    return registered.some((repo) => {
      const id = repositoryIdentity(repo);
      return !candidateRepos.has(id) && !deliveredRepos.has(id);
    });
  }
  return handoffs.some((record) => {
    if (campaignPlanKey(record) !== planKey) return false;
    if (record.branch === 'sync/workflows-candidate' || record.continuation?.lane === 'candidate') {
      return false;
    }
    const id = repositoryIdentity(record.repository);
    return Boolean(id)
      && !isOwnerExcludedRepository(record.repository)
      && !candidateRepos.has(id)
      && !deliveredRepos.has(id);
  });
}

function candidateCommitContinuations(handoffs = [], { registeredRepos = [] } = {}) {
  const isCandidate = (record) => record.branch === 'sync/workflows-candidate'
    || record.continuation?.lane === 'candidate';
  const groups = new Map();
  for (const record of handoffs) {
    if (!isCandidate(record) || !record.plan_id || !record.source_commit) continue;
    const key = campaignPlanKey(record);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(record);
  }
  const out = [];
  for (const [key, candidates] of groups) {
    const prepared = candidates.every((record) => record.continuation?.class === 'terminal'
      && record.continuation?.reason === 'campaign_prepared'
      && record.next_command === 'merge-current-delivery');
    if (!prepared) continue;
    const ordered = [...candidates].sort((a, b) => `${a.repository}#${a.pr}`.localeCompare(`${b.repository}#${b.pr}`));
    const latest = ordered.map((record) => record.observed_at).filter(Boolean).sort().at(-1) || '';
    const commitKey = `cand-${crypto.createHash('sha256').update(JSON.stringify([
      ordered[0].plan_id, ordered[0].source_commit,
      ...ordered.map((record) => `${record.repository}#${record.pr}@${record.head_sha}`),
    ])).digest('hex').slice(0, 20)}`;
    // Any candidate's branch-cleanup opt-out holds for the whole commit (review on #4645).
    const cleanupOptOut = ordered.some((record) => record.cleanup_branches === false);
    const campaignNoChangeEvidence = campaignNoChangeEvidenceForPlan(handoffs, key);
    const requiresNoChangeEvidence = planRequiresCampaignNoChangeEvidence(
      handoffs, key, ordered, registeredRepos);
    const continuation = requiresNoChangeEvidence && !campaignNoChangeEvidence
      ? {
        class: 'actionable',
        lane: 'campaign',
        reason: 'no_change_evidence_missing',
        resume_after: '',
        key: commitKey,
      }
      : {
        class: 'transient',
        lane: 'campaign',
        reason: 'candidate_commit_ready',
        resume_after: latest,
        key: commitKey,
      };
    out.push({
      ...ordered[0],
      ...(cleanupOptOut ? { cleanup_branches: false } : {}),
      ...(campaignNoChangeEvidence ? { campaign_no_change_evidence_json: campaignNoChangeEvidence } : {}),
      continuation,
    });
  }
  return out;
}

// An acknowledgment counts only if its run completed at or after the observation that made the intent
// (2026-11-18: run 44243878235 completed 05:25Z without merging; the candidates were re-observed prepared at
// 05:53Z, and the older receipt kept the campaign commit from ever being dispatched again: 18 h idle). A run's own
// observations precede its completion, so the run that does the work still acknowledges it. An intent with no
// readable resume_after keeps the old rule (any receipt) rather than re-dispatching on every tick.
function hasContinuationAcknowledgment(acknowledgments = [], intent = {}) {
  const resumeAfterMs = Date.parse(intent.resume_after);
  return cleanArray(acknowledgments).some((ack) => (
    ack.lane === intent.lane
    && ack.key === intent.continuation_key
    && cleanInteger(ack.run_id)
    && (!Number.isFinite(resumeAfterMs)
      || (Number.isFinite(Date.parse(ack.completed_at)) && Date.parse(ack.completed_at) >= resumeAfterMs))
  ));
}

// Retain success receipts for every still-queued key, independently of Actions
// history retention. Materially replaced/terminal intents retire their receipts.
function mergeContinuationAcknowledgments(previous = [], runs = [], intents = [],
  { repository = 'stranske/Workflows', defaultBranch = 'main' } = {}) {
  const queued = new Set(cleanArray(intents).map(intent => `${intent.lane}:${intent.continuation_key}`));
  const receipts = new Map(cleanArray(previous)
    .filter(ack => queued.has(`${ack.lane}:${ack.key}`) && cleanInteger(ack.run_id))
    .map(ack => [`${ack.lane}:${ack.key}`, ack]));
  for (const run of cleanArray(runs)) {
    if (run.status !== 'completed'
      || run.repository?.full_name !== repository || run.head_branch !== defaultBranch
      || String(run.path || '').split('@')[0] !== '.github/workflows/maint-71-merge-sync-prs.yml'
      || !['workflow_dispatch', 'repository_dispatch', 'schedule'].includes(run.event)
      || !cleanInteger(run.id) || !cleanInteger(run.run_attempt)
      || !Number.isFinite(Date.parse(run.updated_at))) continue;
    const title = cleanString(run.display_title).replace(/\s+/g, ' ');
    const match = title.match(/^Merge Sync PRs \[(candidate|campaign|delivery|dev-tool)\] ([\w-]{1,128})$/);
    if (!match || !queued.has(`${match[1]}:${match[2]}`)) continue;
    // Any observed terminal writer consumes the one review-recovery wake.
    // Ordinary continuations retain their established success-only rule.
    const reviewWake = match[1] === 'campaign' && /^review-[a-f0-9]{20}$/.test(match[2]);
    if (run.conclusion !== 'success' && !reviewWake) continue;
    const ack = { lane: match[1], key: match[2], run_id: run.id,
      run_attempt: run.run_attempt, completed_at: run.updated_at };
    // Keep the latest completion: Actions history is newest-first, and the resume_after guard in
    // hasContinuationAcknowledgment must see the newest receipt, not whichever run was read last.
    const prior = receipts.get(`${ack.lane}:${ack.key}`);
    if (prior && Date.parse(prior.completed_at) >= Date.parse(ack.completed_at)) continue;
    receipts.set(`${ack.lane}:${ack.key}`, ack);
  }
  return [...receipts.values()];
}

function queuedMaint71Intents(records = [], { registeredRepos = [] } = {}) {
  const handoffs = excludeOwnerBlockedRecords(records).map(normalizeDeliveryHandoff).filter(Boolean);
  return [...handoffs, ...candidateCommitContinuations(handoffs, { registeredRepos })]
    .map(record => preparedDeliveryContinuation(record))
    .filter(next => next.class === 'transient')
    .map(next => ({ lane: next.lane, continuation_key: next.key, resume_after: next.resume_after }));
}

async function observeMaint71Runs({ read, owner, repo, workflowRun, completionRunId, pendingRunIds = [] }) {
  const { data } = await read(client => client.rest.actions.listWorkflowRuns({
    owner, repo, workflow_id: 'maint-71-merge-sync-prs.yml', per_page: 40 }));
  if (!Array.isArray(data?.workflow_runs)) throw new Error('maint71_history_unknown; drainable=retry-actions-read');
  const runs = data.workflow_runs;
  // Existing repository-dispatch notifications carry only a run ID. Pending
  // IDs survive an early wake, so later reconciliation can read completion
  // even after unrelated history has pushed that run out of the bounded page.
  const requested = [...new Set([...pendingRunIds, completionRunId, workflowRun?.id]
    .map(cleanInteger).filter(Boolean))];
  for (const id of requested.filter(id => !runs.some(run => run.id === id))) {
    const response = await read(client => client.rest.actions.getWorkflowRun({
      owner, repo, run_id: id }));
    if (response?.data?.id !== id) throw new Error('maint71_completion_identity_changed');
    runs.push(response.data);
  }
  return runs;
}

function planMaint71Continuations(records = [], {
  now = new Date().toISOString(), acknowledgments = [], blockedKeys = [], registeredRepos = [],
} = {}) {
  const nowMs = Date.parse(now);
  if (!Number.isFinite(nowMs)) throw new Error(`invalid continuation time: ${now}`);
  const normalized = excludeOwnerBlockedRecords(records)
    .map((record) => normalizeDeliveryHandoff(record))
    .filter(Boolean);
  const unknown = new Set(blockedKeys);
  const heldPlans = heldCampaignPlans(normalized, unknown);
  const handoffs = [...normalized, ...candidateCommitContinuations(normalized, { registeredRepos })]
    .filter(record => !unknown.has(`${record.repository}#${record.pr}`)
      && (preparedDeliveryContinuation(record).lane !== 'campaign'
        || !heldPlans.has(campaignPlanKey(record))));
  // Recovery is plan-wide. Multiple review rows clearing in one observation
  // share a dispatch key and must wait for the latest verified clearance.
  const recoveryTimes = new Map();
  for (const record of handoffs.filter(record => record.continuation.reason === 'review_recovered')) {
    const previous = recoveryTimes.get(record.continuation.key) || '';
    recoveryTimes.set(record.continuation.key, [previous, record.continuation.resume_after].sort().at(-1));
  }
  const deliveryActive = handoffs.some((record) => {
    const continuation = preparedDeliveryContinuation(record);
    return continuation.lane === 'delivery' && continuation.class === 'transient';
  });
  const dueByLane = new Map();
  for (const record of handoffs) {
    const continuation = preparedDeliveryContinuation(record);
    if (continuation.class !== 'transient') continue;
    if (continuation.lane === 'campaign' && continuation.reason !== 'review_recovered'
      && handoffs.some(other => other.continuation.reason === 'review_recovered'
        && campaignPlanKey(other) === campaignPlanKey(record))) continue;
    const resumeAfter = recoveryTimes.get(continuation.key) || continuation.resume_after || record.observed_at;
    if (hasContinuationAcknowledgment(acknowledgments,
      { lane: continuation.lane, continuation_key: continuation.key, resume_after: resumeAfter })) continue;
    if (!['candidate', 'campaign', 'delivery', 'dev-tool'].includes(continuation.lane)) continue;
    if (deliveryActive && continuation.lane === 'candidate') continue;
    const dueMs = Date.parse(resumeAfter);
    if (!Number.isFinite(dueMs) || dueMs > nowMs) continue;
    const current = dueByLane.get(continuation.lane);
    if (!current || dueMs < Date.parse(current.resume_after)) {
      dueByLane.set(continuation.lane, {
        lane: continuation.lane,
        resume_after: new Date(dueMs).toISOString(),
        reason: continuation.reason,
        repository: record.repository,
        pr: record.pr,
        branch: record.branch,
        head_sha: record.head_sha,
        continuation_key: continuation.key,
        immutable_handoff: {
          plan_id: record.plan_id,
          plan_scope: record.plan_scope,
          scope_base_sha: record.scope_base_sha,
          source_commit: record.source_commit,
        },
        canary_baseline_evidence_json: record.canary_baseline_evidence_json,
        campaign_no_change_evidence_json: record.campaign_no_change_evidence_json,
        ...(typeof record.cleanup_branches === 'boolean'
          ? { cleanup_branches: record.cleanup_branches } : {}),
      });
    }
  }
  for (const planned of dueByLane.values()) {
    if (handoffs.some((record) => preparedDeliveryContinuation(record).lane === planned.lane
      && record.plan_id === planned.immutable_handoff.plan_id
      && record.source_commit === planned.immutable_handoff.source_commit
      && record.cleanup_branches === false)) planned.cleanup_branches = false;
  }
  const order = deliveryActive
    ? ['campaign', 'delivery', 'dev-tool']
    : ['candidate', 'campaign', 'delivery', 'dev-tool'];
  return order.map((lane) => dueByLane.get(lane)).filter(Boolean);
}

function selectMaint71ContinuationRepos(
  continuation = {}, records = [], registeredRepos = [],
  { excludedRepos = ['stranske/Collab-Admin'] } = {},
) {
  const excluded = excludedRepositorySet(excludedRepos);
  const allowed = cleanArray(registeredRepos)
    .map(cleanString)
    .filter((repo) => repo && !excluded.has(repositoryIdentity(repo)));
  if (continuation.reassessment === true) {
    return normalizeHandoffReassessment(continuation) && allowed.includes(continuation.repository)
      ? [continuation.repository] : [];
  }
  if (continuation.lane === 'campaign' || continuation.lane === 'dev-tool') {
    // Campaign authorization deliberately inspects the whole non-manual fleet.
    return allowed;
  }
  if (continuation.lane !== 'delivery') return [];
  const expected = continuation.immutable_handoff || {};
  if (!expected.plan_id || !expected.source_commit || !expected.plan_scope) return [];
  const registered = new Set(allowed);
  return [...new Set(cleanArray(records)
    .map((record) => normalizeDeliveryHandoff(record))
    .filter((record) => record
      && registered.has(record.repository)
      && record.branch === 'sync/workflows-delivery'
      && record.continuation?.lane === 'delivery'
      && record.continuation?.class === 'transient'
      && record.plan_id === expected.plan_id
      && record.plan_scope === expected.plan_scope
      && record.scope_base_sha === (expected.scope_base_sha || '')
      && record.source_commit === expected.source_commit)
    .map((record) => record.repository))];
}

function formatMaint71ContinuationPlannerRows(records = [], {
  now = new Date().toISOString(), acknowledgments = [], blockedKeys = [], registeredRepos = [],
} = {}) {
  const handoffs = excludeOwnerBlockedRecords(records)
    .map((record) => normalizeDeliveryHandoff(record))
    .filter(Boolean);
  const heldPlans = heldCampaignPlans(handoffs, new Set(blockedKeys));
  const plannerOptions = { now, acknowledgments, blockedKeys, registeredRepos };
  const plannedHandoffs = new Set(
    planMaint71Continuations(handoffs, plannerOptions).map((continuation) => deliveryHandoffIdentity(
      continuation,
      { lane: continuation.lane, key: continuation.continuation_key },
    )),
  );
  const rows = handoffs.map((record) => {
    const continuation = preparedDeliveryContinuation(record);
    const planned = plannedHandoffs.has(deliveryHandoffIdentity(record, continuation));
    let verdict = 'planned';
    if (!planned) {
      if (continuation.lane === 'campaign' && heldPlans.has(campaignPlanKey(record))) {
        verdict = 'held:campaign-review-or-identity';
      } else if (continuation.class !== 'transient') {
        verdict = `skipped:class=${continuation.class || 'missing'}:${continuation.reason || 'unknown'}`;
      } else if (!['candidate', 'campaign', 'delivery', 'dev-tool'].includes(continuation.lane)) {
        verdict = `skipped:unsupported-lane:${continuation.lane || 'missing'}`;
      } else {
        const dueMs = Date.parse(continuation.resume_after || record.observed_at);
        verdict = Number.isFinite(dueMs) && dueMs > Date.parse(now)
          ? `skipped:not-due-until:${new Date(dueMs).toISOString()}`
          : 'skipped:another-earlier-handoff-for-lane';
      }
    }
    return {
      repository: record.repository,
      pr: record.pr,
      lane: continuation.lane || '-',
      class: continuation.class || '-',
      status: continuation.reason || '-',
      verdict,
    };
  });
  const syntheticKeys = new Set();
  for (const record of candidateCommitContinuations(handoffs, { registeredRepos })) {
    if (record.continuation?.reason !== 'no_change_evidence_missing') continue;
    const continuation = preparedDeliveryContinuation(record);
    const syntheticKey = `campaign:${continuation.key || campaignPlanKey(record)}`;
    if (syntheticKeys.has(syntheticKey)) continue;
    rows.push({
      repository: record.repository,
      pr: record.pr,
      lane: continuation.lane || '-',
      class: continuation.class || '-',
      status: continuation.reason || '-',
      verdict: 'waiting:no_change_evidence_missing',
    });
    syntheticKeys.add(syntheticKey);
  }
  return rows;
}

function mergeDeliveryHandoffs(previous = [], incoming = [], observedAt = '', limit = DEFAULT_MAX_DELIVERY_HANDOFFS) {
  const byKey = new Map();
  for (const record of cleanArray(previous)) {
    const normalized = normalizeDeliveryHandoff(record);
    if (normalized) byKey.set(`${normalized.repository}#${normalized.pr}`, normalized);
  }
  for (const record of cleanArray(incoming)) {
    const normalized = normalizeDeliveryHandoff(record, observedAt);
    if (!normalized) continue;
    const key = `${normalized.repository}#${normalized.pr}`;
    const retained = byKey.get(key);
    // A delayed pre-close dispatch cannot revive the same immutable delivery,
    // but a genuinely new handoff after the PR is reopened must be accepted.
    const sourceObservedAt = cleanString(record.observed_at);
    const sameIdentity = retained
      && retained.head_sha === normalized.head_sha
      && retained.delivery_generation === normalized.delivery_generation;
    const samePlan = Boolean(retained
      && normalized.plan_id
      && normalized.source_commit
      && campaignPlanKey(retained) === campaignPlanKey(normalized));
    const preserveRetainedWithIncomingEvidence = () => {
      if (samePlan
        && !retained.campaign_no_change_evidence_json
        && normalized.campaign_no_change_evidence_json) {
        byKey.set(key, {
          ...retained,
          campaign_no_change_evidence_json: normalized.campaign_no_change_evidence_json,
        });
      }
    };
    if (retained && Number.isFinite(Date.parse(sourceObservedAt))
      && Number.isFinite(Date.parse(retained.observed_at))
      && Date.parse(sourceObservedAt) < Date.parse(retained.observed_at)) {
      preserveRetainedWithIncomingEvidence();
      continue;
    }
    const newerThanTerminal = Number.isFinite(Date.parse(sourceObservedAt))
      && Date.parse(sourceObservedAt) > Date.parse(retained?.observed_at || '');
    if (retained?.continuation.class === 'terminal'
      && normalized.continuation.class !== 'terminal'
      && sameIdentity
      && !newerThanTerminal) {
      preserveRetainedWithIncomingEvidence();
      continue;
    }
    // A head already re-planned once after its checks recovered stays marked when Maint 71 reports on it
    // again, so a repeated checks_failed verdict on that head cannot re-plan it every ten minutes.
    if (retained?.checks_recovery_head && retained.checks_recovery_head === normalized.head_sha
      && !normalized.checks_recovery_head) {
      normalized.checks_recovery_head = retained.checks_recovery_head;
    }
    if (retained?.review_recovery_head === normalized.head_sha
      && campaignPlanKey(retained) === campaignPlanKey(normalized)
      && retained.delivery_generation === normalized.delivery_generation
      && !normalized.review_recovery_head) {
      normalized.review_recovery_head = retained.review_recovery_head;
    }
    // Maint 71 emits campaign_no_change_evidence_json only on the campaign lane;
    // later delivery- or candidate-lane updates for the same plan must not erase it.
    if (samePlan
      && retained.campaign_no_change_evidence_json
      && !normalized.campaign_no_change_evidence_json) {
      normalized.campaign_no_change_evidence_json = retained.campaign_no_change_evidence_json;
    }
    byKey.set(key, normalized);
  }
  return [...byKey.values()]
    .sort((a, b) => cleanString(b.observed_at).localeCompare(cleanString(a.observed_at)))
    .slice(0, limit);
}

function normalizeHandoffReassessment(value = {}) {
  if (isOwnerExcludedRepository(value) || value.reassessment !== true || value.lane !== 'dev-tool'
    || (Object.hasOwn(value, 'cleanup_branches') && typeof value.cleanup_branches !== 'boolean')
    || !/^[\w.-]+\/[\w.-]+$/.test(value.repository || '') || !cleanInteger(value.pr)
    || !String(value.branch || '').startsWith(DEV_TOOL_SYNC_BRANCH_PREFIX)
    || ![value.head_sha, value.prior_head_sha, value.base_sha].every(sha => /^[a-f0-9]{40}$/.test(sha || ''))
    || value.head_sha === value.prior_head_sha) return null;
  const key = `reconcile-${crypto.createHash('sha256').update(JSON.stringify([
    value.repository, value.pr, value.branch, value.head_sha, value.base_sha,
    cleanString(value.mergeable_state) || 'unknown',
  ])).digest('hex').slice(0, 20)}`;
  if (value.continuation_key && value.continuation_key !== key) return null;
  return { repository: value.repository, pr: value.pr, branch: value.branch,
    head_sha: value.head_sha, prior_head_sha: value.prior_head_sha, base_sha: value.base_sha,
    mergeable_state: cleanString(value.mergeable_state) || 'unknown',
    reassessment: true, lane: 'dev-tool', continuation_key: key,
    ...(typeof value.cleanup_branches === 'boolean' ? { cleanup_branches: value.cleanup_branches } : {}) };
}

function mergeHandoffReassessments(previous = [], incoming = [], blockedKeys = []) {
  const blocked = new Set(blockedKeys);
  const requests = new Map();
  for (const value of [...cleanArray(previous), ...cleanArray(incoming)]) {
    const normalized = normalizeHandoffReassessment(value);
    if (!normalized) continue;
    const key = `${normalized.repository}#${normalized.pr}`;
    if (blocked.has(key)) requests.set(key, normalized);
  }
  return [...requests.values()];
}

// Maint 71 classifies `checks_failed` as actionable (sync_pr_merge_contract.js classifyDeliveryContinuation), and
// planMaint71Continuations plans transient handoffs only, so a PR whose required checks fail during a Maint 71
// pass and then pass on the SAME head was never sent back: it waited for the daily schedule (2026-11-10: Ready#677
// and Trend_Model_Project#6217, about 20 hours; Trend merged 2 minutes after a manual pass). GitHub's
// `mergeable_state: clean` on that unchanged head is the recovery signal. Each head is re-planned at most once:
// `checks_recovery_head` marks it, and mergeDeliveryHandoffs carries the mark onto Maint 71's next report.
const CHECKS_RECOVERY_REASON = 'checks_failed';
// GitHub's view that checks may have recovered: `clean`, `unstable` or `has_hooks`. Without a required check
// on the branch, `unstable` can also mean a failed Gate, so `unstable` alone is not proof of recovery: the
// call site additionally requires `Gate / gate` to be `success` for `unstable`. `unstable` matters: on
// 2026-11-11 four recovered sync PRs (Counter_Risk#1244, Inv-Man-Intake#1073, Manager-Database#1911,
// learning-management-system#827) were held only by cancelled non-required autofix bookkeeping runs.
// `blocked`, `behind`, `dirty` and `unknown` never re-plan. Maint 71 still re-checks the required checks
// itself, and checks_recovery_head bounds this to one re-plan per head.
const CHECKS_RECOVERED_MERGEABLE_STATES = new Set(['clean', 'unstable', 'has_hooks']);

function checksRecoveredHandoff(retained = {}, pr = {}, now = '') {
  const continuation = retained.continuation || {};
  if (continuation.class !== 'actionable' || continuation.reason !== CHECKS_RECOVERY_REASON) return null;
  if (!['candidate', 'campaign', 'delivery', 'dev-tool'].includes(continuation.lane)) return null;
  if (pr.state !== 'open' || pr.draft === true || !CHECKS_RECOVERED_MERGEABLE_STATES.has(pr.mergeable_state)) return null;
  if (pr.head?.sha !== retained.head_sha || pr.head?.ref !== retained.branch) return null;
  if (retained.checks_recovery_head === retained.head_sha) return null;
  const observedAt = cleanString(now) || new Date().toISOString();
  const key = `recovered-${crypto.createHash('sha256').update(JSON.stringify([
    retained.repository, retained.pr, retained.head_sha, continuation.key,
  ])).digest('hex').slice(0, 20)}`;
  return {
    ...retained,
    check_state: 'ready',
    continuation: {
      class: 'transient',
      lane: continuation.lane,
      reason: 'checks_recovered',
      resume_after: observedAt,
      key,
    },
    checks_recovery_head: retained.head_sha,
    observed_at: observedAt,
  };
}

function reviewBlockedCampaignHandoff(record) {
  return record.continuation.lane === 'campaign'
    && record.continuation.class === 'actionable'
    && record.continuation.reason === 'review_blocked';
}

async function readCampaignReview(retained, owner, repo, withRetry, now) {
  const data = await withRetry(client => client.graphql(
    `query($owner:String!, $repo:String!, $pr:Int!) {
      repository(owner:$owner, name:$repo) {
        pullRequest(number:$pr) {
          state
          isDraft
          headRefOid
          headRefName
          baseRefName
          body
          reviewDecision
          reviewThreads(first:100) {
            pageInfo { hasNextPage }
            nodes { id isResolved isOutdated }
          }
        }
      }
    }`,
    { owner, repo, pr: retained.pr },
  ));
  const pr = data?.repository?.pullRequest;
  const threads = pr?.reviewThreads;
  if (pr?.state !== 'OPEN' || pr.isDraft !== false
    || pr.headRefOid !== retained.head_sha || pr.headRefName !== retained.branch
    || ![null, 'APPROVED'].includes(pr.reviewDecision)
    || threads?.pageInfo?.hasNextPage !== false || !Array.isArray(threads?.nodes)
    || !threads.nodes.every(thread => typeof thread?.isResolved === 'boolean'
      && typeof thread?.isOutdated === 'boolean' && (thread.isResolved || thread.isOutdated))) return null;
  const record = parseDeliveryRecord(pr.body);
  if (!record?.delivery_state || record.generation !== retained.delivery_generation
    || record.source_commit !== retained.source_commit || record.head_observed_sha !== retained.head_sha
    || !mergeEligibility(record, { now, planId: retained.plan_id, repository: retained.repository,
      requireSealed: record.delivery_state === 'sealed', headSha: retained.head_sha }).eligible) return null;
  return pr;
}

async function campaignReviewClear(retained, withRetry, now) {
  if (!retained.plan_id || !retained.plan_scope || !retained.source_commit) return false;
  const [owner, repo] = retained.repository.split('/');
  const read = () => readCampaignReview(retained, owner, repo, withRetry, now);
  const pr = await read();
  if (!pr) return false;
  if (pr.reviewThreads.nodes.every(thread => thread.isResolved)) return true;
  if (!pr.baseRefName) return false;
  // Check branch conversation policy for outdated-only debt. The identity and
  // complete review must still agree after those separate API reads.
  const { repositoryConversationGate } = require('./maint71_merge_sync_prs');
  const policy = await repositoryConversationGate({
    connection: pr.reviewThreads, owner, repo, branch: pr.baseRefName, read: withRetry,
  });
  return policy.ok && (await read())?.baseRefName === pr.baseRefName;
}

async function reconcileClosedDeliveryHandoffs(previous = [], incoming = [], api, withRetry, now = '') {
  const records = [];
  const errors = [];
  const blockedKeys = [];
  const reassessments = [];
  const incomingKeys = new Set(excludeOwnerBlockedRecords(incoming).map((row) => `${row.repository}#${row.pr}`));
  for (const retained of excludeOwnerBlockedRecords(previous).map((row) => normalizeDeliveryHandoff(row)).filter(Boolean)) {
    if (preparedDeliveryContinuation(retained).class === 'terminal') continue;
    const key = `${retained.repository}#${retained.pr}`;
    if (incomingKeys.has(key)) continue;
    const [owner, repo] = retained.repository.split('/');
    if (!owner || !repo) {
      errors.push(`${key}: invalid repository identity`);
      blockedKeys.push(key);
      continue;
    }
    try {
      const response = await withRetry((client) => client.rest.pulls.get({
        owner, repo, pull_number: retained.pr,
      }));
      const pr = response.data;
      if (pr.state === 'open') {
        if (pr.head?.sha !== retained.head_sha || pr.head?.ref !== retained.branch) {
          errors.push(`${key}: open PR identity differs from retained delivery handoff`);
          blockedKeys.push(key);
          // A wake request grants no adoption/merge authority. Maint 71 must
          // independently prepare and validate the actual current native head.
          if (retained.lane === 'dev-tool-sync' && pr.draft !== true
            && pr.head?.ref === retained.branch && pr.head?.repo?.full_name === retained.repository
            && pr.base?.repo?.full_name === retained.repository
            && require('./sync_pr_merge_contract').isTrustedGeneratedDeliveryPr(pr,
              [owner, `${owner}-automation-bot`, 'github-actions[bot]'])) {
            const request = normalizeHandoffReassessment({ repository: retained.repository,
              pr: retained.pr, branch: retained.branch, prior_head_sha: retained.head_sha,
              head_sha: pr.head.sha, base_sha: pr.base.sha, mergeable_state: pr.mergeable_state,
              ...(typeof retained.cleanup_branches === 'boolean' ? { cleanup_branches: retained.cleanup_branches } : {}),
              lane: 'dev-tool', reassessment: true });
            if (request) reassessments.push(request);
          }
          continue;
        }
        let recovered = checksRecoveredHandoff(retained, pr, now);
        if (recovered && pr.mergeable_state === 'unstable') {
          // Without a required check, `unstable` also covers a failed `Gate / gate`
          // (GENERATED_DELIVERY_REQUIRED_CONTEXTS in maint71_merge_sync_prs.js), so only a
          // green Gate proves recovery; otherwise leave the head's one retry unspent.
          const { data: combinedStatus } = await withRetry((client) => client.rest.repos.getCombinedStatusForRef({
            owner, repo, ref: retained.head_sha,
          }));
          const gate = (combinedStatus?.statuses || []).find((status) => status?.context === 'Gate / gate');
          if (gate?.state !== 'success') recovered = null;
        }
        if (recovered) records.push(recovered);
        const pendingReviewWake = retained.continuation.reason === 'review_recovered';
        const newReviewWake = reviewBlockedCampaignHandoff(retained)
          && retained.review_recovery_head !== retained.head_sha;
        if (pendingReviewWake || newReviewWake) {
          const observedAt = now || new Date().toISOString();
          if (!await campaignReviewClear(retained, withRetry, observedAt)) {
            // A prior clearance cannot authorize a wake after review or the record changes.
            if (pendingReviewWake) blockedKeys.push(key);
          } else if (newReviewWake) {
            const hash = crypto.createHash('sha256').update(campaignPlanKey(retained)).digest('hex').slice(0, 20);
            records.push({
              ...retained,
              disposition: 'review-cleared-awaiting-preparation',
              blocker_owner: 'maint-71',
              next_command: 'prepare-and-authorize-exact-head-campaign',
              review_state: 'clear',
              continuation: { class: 'transient', lane: 'campaign', reason: 'review_recovered',
                resume_after: observedAt, key: `review-${hash}` },
              review_recovery_head: retained.head_sha,
              observed_at: observedAt,
            });
          }
        }
        continue;
      }
      if (pr.state !== 'closed') {
        errors.push(`${key}: PR state is unavailable for handoff reconciliation`);
        blockedKeys.push(key);
        continue;
      }
      if (pr.head?.ref !== retained.branch || !pr.head?.sha) {
        errors.push(`${key}: closed PR branch differs or head is unavailable`);
        blockedKeys.push(key);
        continue;
      }
      const sameHead = pr.head.sha === retained.head_sha;
      records.push({
        ...retained,
        // A closed PR retires its old queue item even if a later push changed
        // the head. The old immutable identity is not credited as merged.
        disposition: sameHead && pr.merged_at ? 'merged' : 'closed',
        blocker_owner: 'none',
        next_command: 'none',
        continuation: {
          ...retained.continuation,
          class: 'terminal',
          reason: !sameHead ? 'closed-pr-identity-changed'
            : pr.merged_at ? 'merged' : 'closed',
          resume_after: '',
        },
        ...(!sameHead ? { closure_observed_head_sha: pr.head.sha } : {}),
        observed_at: now,
      });
    } catch (error) {
      errors.push(`${key}: ${error.message}`);
      blockedKeys.push(key);
    }
  }
  return { records, errors, blockedKeys, reassessments };
}

async function verifyIncomingDeliveryHandoffs(incoming = [], api, withRetry) {
  const records = [];
  const errors = [];
  const blockedKeys = [];
  for (const record of excludeOwnerBlockedRecords(incoming)) {
    const normalized = normalizeDeliveryHandoff(record);
    if (!normalized) {
      // Do not let a malformed dispatch suppress live reconciliation of a
      // retained handoff for the same PR. Keep its key blocked this run.
      const repository = cleanString(record?.repository);
      const pr = Number(record?.pr);
      const key = repository && Number.isInteger(pr) && pr > 0
        ? `${repository}#${pr}` : '';
      errors.push(`${key || 'incoming handoff'}: invalid delivery handoff`);
      if (key) blockedKeys.push(key);
      continue;
    }
    const key = `${normalized.repository}#${normalized.pr}`;
    const effectiveContinuation = preparedDeliveryContinuation(normalized);
    const closedObservation = effectiveContinuation.class === 'terminal'
      && (normalized.disposition === 'closed'
        || normalized.continuation.reason === 'stale_closed');
    if (effectiveContinuation.class === 'terminal' && !closedObservation) {
      records.push(record);
      continue;
    }
    const [owner, repo] = normalized.repository.split('/');
    if (!owner || !repo) {
      errors.push(`${key}: invalid repository identity for reopen verification`);
      blockedKeys.push(key);
      continue;
    }
    try {
      const response = await withRetry((client) => client.rest.pulls.get({
        owner, repo, pull_number: normalized.pr,
      }));
      const pr = response.data;
      if (closedObservation) {
        if (pr.state === 'closed') records.push(record);
        continue;
      }
      if (pr.state !== 'open') continue;
      if (pr.head?.sha !== normalized.head_sha || pr.head?.ref !== normalized.branch) {
        errors.push(`${key}: open PR identity differs from incoming delivery handoff`);
        blockedKeys.push(key);
        continue;
      }
      records.push(record);
    } catch (error) {
      errors.push(`${key}: reopen verification failed: ${error.message}`);
      blockedKeys.push(key);
    }
  }
  return { records, errors, blockedKeys };
}

function mergeCampaignState(previousState = {}, discoveredItems = [], nowValue, options = {}) {
  const now = cleanString(nowValue) || new Date().toISOString();
  const nowDate = new Date(now);
  const maxAttempts = Number(options.maxAttempts || DEFAULT_MAX_ATTEMPTS);
  const previousItems = excludeOwnerBlockedRecords(previousState.items);
  discoveredItems = excludeOwnerBlockedRecords(discoveredItems);
  const previousById = new Map(previousItems.map((item) => [item.id, item]));
  const discoveredById = new Map(discoveredItems.map((item) => [item.id, item]));
  const sourceReviewHistory = buildSourceReviewHistory(
    { ...previousState, source_review_history: excludeOwnerBlockedRecords(previousState.source_review_history) },
    previousItems,
    options.maxSourceReviewHistory || DEFAULT_MAX_SOURCE_REVIEW_HISTORY
  );
  const finishedBySourceReviewKey = new Map(
    sourceReviewHistory.map((item) => [cleanString(item.source_review_key), item])
  );
  const failedRepos = new Set(parseCsv(options.failedRepos));
  const nextItems = [];
  const exceptionLifecycle = {
    new: 0,
    unchanged: 0,
    resolved: 0,
    re_opened: 0,
  };

  for (const discovered of discoveredItems) {
    const previous = previousById.get(discovered.id);
    const sourceFixedCandidate = sourceFixedCandidateFor(discovered, finishedBySourceReviewKey);
    if (!previous) {
      exceptionLifecycle.new += 1;
      const item = {
        ...discovered,
        status: discovered.status || 'needs-local-codex',
        first_seen_at: discovered.first_seen_at || now,
        updated_at: now,
        attempts: Number(discovered.attempts || 0),
        lease: null,
        source_fixed_candidate: sourceFixedCandidate,
      };
      item.status = localCodexClaimableStatus(item, item.status);
      nextItems.push({
        ...item,
      });
      continue;
    }
    if (ACTIVE_STATUSES.has(previous.status)) {
      exceptionLifecycle.unchanged += 1;
    } else {
      exceptionLifecycle.re_opened += 1;
    }

    // A rediscovered inactive exception is actionable again. Retaining `stale`
    // would report it as re-opened while silently keeping it out of the claim queue.
    let status = ACTIVE_STATUSES.has(previous.status)
      ? previous.status
      : 'needs-local-codex';
    let lease = previous.lease || null;
    const attempts = Number(previous.attempts || 0);

    if (
      status === 'local-codex-source-fixed-candidate' ||
      status === 'local-codex-superseded-sync-candidate'
    ) {
      status = 'needs-local-codex';
    }

    if (status === 'local-codex-claimed' && isLeaseExpired(previous, nowDate)) {
      status = 'needs-local-codex';
      lease = null;
    } else if (status === 'retryable-error') {
      status = attempts >= maxAttempts ? 'blocked' : 'needs-local-codex';
      lease = null;
    }

    const item = {
      ...previous,
      ...discovered,
      status,
      first_seen_at: previous.first_seen_at || discovered.first_seen_at || now,
      updated_at: now,
      attempts,
      lease: status === 'local-codex-claimed' ? lease : null,
      result: previous.result || null,
      source_fixed_candidate: sourceFixedCandidate || null,
    };
    item.status = localCodexClaimableStatus(item, item.status);
    nextItems.push({
      ...item,
    });
  }

  for (const previous of previousItems) {
    if (discoveredById.has(previous.id)) {
      continue;
    }
    if (ACTIVE_STATUSES.has(previous.status) && failedRepos.has(previous.repo)) {
      nextItems.push({
        ...previous,
        preserved_after_scan_error_at: now,
        updated_at: now,
      });
    } else if (ACTIVE_STATUSES.has(previous.status)) {
      exceptionLifecycle.resolved += 1;
      nextItems.push({
        ...previous,
        status: 'stale',
        lease: null,
        stale_at: previous.stale_at || now,
        updated_at: now,
      });
    } else {
      nextItems.push(previous);
    }
  }

  const items = pruneItems(nextItems, options.maxRetainedItems || DEFAULT_MAX_RETAINED_ITEMS)
    .map(annotateLocalCodexQueueState);
  const observedIncomingHandoffs = excludeOwnerBlockedRecords(options.deliveryHandoffRecords)
    .map((record) => normalizeDeliveryHandoff(record, now))
    .filter(Boolean);
  const deliveryHandoffs = mergeDeliveryHandoffs(
    excludeOwnerBlockedRecords(previousState.delivery_handoffs),
    observedIncomingHandoffs,
    now,
    options.maxDeliveryHandoffs,
  );
  return {
    schema: CAMPAIGN_SCHEMA,
    updated_at: now,
    run_id: cleanString(options.runId || previousState.run_id),
    controller: 'maint-82-sync-dependabot-campaign',
    current_sync_hash: normalizeSyncHash(options.currentSyncHash || previousState.current_sync_hash),
    stats: {
      ...buildStats(items, discoveredItems, options),
      // Count only this run's payload observations, not the retained durable total.
      delivery_handoffs_observed: observedIncomingHandoffs.length,
      // Per-run exception lifecycle (new / unchanged / resolved / re-opened).
      exception_lifecycle: exceptionLifecycle,
    },
    source_review_history: sourceReviewHistory,
    delivery_handoffs: deliveryHandoffs,
    continuation_acknowledgments: cleanArray(previousState.continuation_acknowledgments),
    continuation_completion_runs: cleanArray(previousState.continuation_completion_runs),
    handoff_reassessments: cleanArray(previousState.handoff_reassessments),
    items,
  };
}

function pruneItems(items, limit) {
  const active = items.filter((item) => ACTIVE_STATUSES.has(item.status));
  const inactive = items
    .filter((item) => !ACTIVE_STATUSES.has(item.status))
    .sort((a, b) => cleanString(b.updated_at).localeCompare(cleanString(a.updated_at)));
  return [...active, ...inactive].slice(0, limit);
}

function isSourceFixedCandidate(item = {}) {
  return Boolean(item && item.source_fixed_candidate);
}

function isSupersededSyncCandidate(item = {}) {
  return item.classification === 'sync' && cleanString(item.source_sync?.status) === 'superseded';
}

function resultSummaryFor(item = {}) {
  return cleanString(item.result_summary || item.result?.summary);
}

function hasUnpublishedSourceResult(item = {}) {
  if (item.status !== 'local-codex-finished') {
    return false;
  }
  const summary = resultSummaryFor(item).toLowerCase();
  return /\b(did not|didn't|not)\s+(commit|push|commit or push|push or commit)\b/.test(summary) ||
    /\bwithout\s+(committing|pushing)\b/.test(summary) ||
    /\b(not committed|not pushed|unpushed|uncommitted)\b/.test(summary);
}

function localCodexResultState(item = {}) {
  return hasUnpublishedSourceResult(item) ? 'unpublished-source-work' : '';
}

function isActionableLocalCodexItem(item = {}) {
  return item.status === 'needs-local-codex' &&
    !isSourceFixedCandidate(item) &&
    !isSupersededSyncCandidate(item);
}

function localCodexClaimableStatus(item = {}, status = item.status) {
  if (status !== 'needs-local-codex') {
    return status;
  }
  if (isSourceFixedCandidate(item)) return 'local-codex-source-fixed-candidate';
  if (isSupersededSyncCandidate(item)) return 'local-codex-superseded-sync-candidate';
  return status;
}

function isClaimableLocalCodexItem(item = {}) {
  return localCodexClaimableStatus(item) === 'needs-local-codex' &&
    isActionableLocalCodexItem(item);
}

function isVisibleQueueItem(item = {}) {
  return isClaimableLocalCodexItem(item) || item.status === 'local-codex-claimed';
}

function localCodexQueueState(item = {}) {
  const status = cleanString(item.status) || 'unknown';
  if (status === 'needs-local-codex') {
    if (isSourceFixedCandidate(item)) return 'source-fixed-candidate';
    if (isSupersededSyncCandidate(item)) return 'superseded-sync-candidate';
    return 'actionable';
  }
  if (status === 'local-codex-source-fixed-candidate') return 'source-fixed-candidate';
  if (status === 'local-codex-superseded-sync-candidate') return 'superseded-sync-candidate';
  if (status === 'local-codex-claimed') return 'claimed';
  if (status === 'local-codex-finished') return 'finished';
  if (status === 'blocked') return 'blocked';
  if (status === 'stale') return 'stale';
  return status;
}

function localCodexQueueStateCounts(items = []) {
  return cleanArray(items).reduce((counts, item) => {
    const state = localCodexQueueState(item);
    counts[state] = (counts[state] || 0) + 1;
    return counts;
  }, {});
}

function sourceSyncStatusCounts(items = []) {
  return cleanArray(items).reduce((counts, item) => {
    if (item.classification !== 'sync') {
      return counts;
    }
    const status = cleanString(item.source_sync?.status) || 'unknown';
    counts[status] = (counts[status] || 0) + 1;
    return counts;
  }, {});
}

function localCodexClaimSummary(items = []) {
  const claims = cleanArray(items)
    .filter((item) => item.status === 'local-codex-claimed')
    .map((item) => ({
      id: cleanString(item.id),
      repo: cleanString(item.repo),
      pr_number: cleanInteger(item.pr_number),
      claimed_at: cleanString(item.claimed_at),
      lease_owner: cleanString(item.lease?.owner),
      lease_expires_at: cleanString(item.lease?.expires_at),
    }))
    .sort((a, b) => {
      const aExpires = a.lease_expires_at || '9999-12-31T23:59:59Z';
      const bExpires = b.lease_expires_at || '9999-12-31T23:59:59Z';
      if (aExpires !== bExpires) return aExpires.localeCompare(bExpires);
      return a.id.localeCompare(b.id);
    });
  const claimsWithExpiry = claims.filter((claim) => claim.lease_expires_at);
  return {
    count: claims.length,
    leases_with_expires_at: claimsWithExpiry.length,
    missing_lease_count: claims.length - claimsWithExpiry.length,
    next_expires_at: claimsWithExpiry[0]?.lease_expires_at || '',
    items: claims.slice(0, MAX_QUEUE_ROWS),
  };
}

function annotateLocalCodexQueueState(item = {}) {
  const resultState = localCodexResultState(item);
  return {
    ...item,
    local_codex_queue_state: localCodexQueueState(item),
    local_codex_actionable: isActionableLocalCodexItem(item),
    local_codex_claimable: isClaimableLocalCodexItem(item),
    ...(resultState ? { local_codex_result_state: resultState } : {}),
  };
}

function buildStats(items, discoveredItems, options = {}) {
  const statusCounts = items.reduce((counts, item) => {
    counts[item.status] = (counts[item.status] || 0) + 1;
    return counts;
  }, {});
  const sourceFixedCandidateCount = items.filter(isSourceFixedCandidate).length;
  const supersededSyncCandidateCount = items
    .filter((item) => isSupersededSyncCandidate(item) && !isSourceFixedCandidate(item))
    .length;
  const actionableLocalCodexCount = items.filter(isActionableLocalCodexItem).length;
  const claimableLocalCodexCount = items.filter(isClaimableLocalCodexItem).length;
  const unpublishedSourceResultCount = items.filter(hasUnpublishedSourceResult).length;
  return {
    repos_requested: Number(options.reposRequested || 0),
    repos_checked: Number(options.reposChecked || 0),
    repos_failed: Number(options.reposFailed || 0),
    sync_prs_open: Number(options.syncPrsOpen || 0),
    dependabot_prs_open: Number(options.dependabotPrsOpen || 0),
    discovered_review_items: discoveredItems.length,
    active_review_threads: discoveredItems.reduce(
      (sum, item) => sum + Number(item.review_thread_count || 0),
      0,
    ),
    items_needing_local_codex: actionableLocalCodexCount,
    items_actionable_local_codex: actionableLocalCodexCount,
    items_claimable_local_codex: claimableLocalCodexCount,
    items_source_fixed_candidates: sourceFixedCandidateCount,
    items_superseded_sync_candidates: supersededSyncCandidateCount,
    items_claimed: statusCounts['local-codex-claimed'] || 0,
    items_finished: statusCounts['local-codex-finished'] || 0,
    items_blocked: statusCounts.blocked || 0,
    items_unpublished_source_results: unpublishedSourceResultCount,
    status_counts: statusCounts,
    local_codex_queue_state_counts: localCodexQueueStateCounts(items),
    source_sync_status_counts: sourceSyncStatusCounts(items),
    local_codex_claims: localCodexClaimSummary(items),
  };
}

function deriveItemStats(items = []) {
  const queueItems = cleanArray(items);
  const statusCounts = queueItems.reduce((counts, item) => {
    counts[item.status] = (counts[item.status] || 0) + 1;
    return counts;
  }, {});
  const sourceFixedCandidateCount = queueItems.filter(isSourceFixedCandidate).length;
  const supersededSyncCandidateCount = queueItems
    .filter((item) => isSupersededSyncCandidate(item) && !isSourceFixedCandidate(item))
    .length;
  const actionableLocalCodexCount = queueItems.filter(isActionableLocalCodexItem).length;
  const claimableLocalCodexCount = queueItems.filter(isClaimableLocalCodexItem).length;
  const unpublishedSourceResultCount = queueItems.filter(hasUnpublishedSourceResult).length;
  return {
    items_needing_local_codex: actionableLocalCodexCount,
    items_actionable_local_codex: actionableLocalCodexCount,
    items_claimable_local_codex: claimableLocalCodexCount,
    items_source_fixed_candidates: sourceFixedCandidateCount,
    items_superseded_sync_candidates: supersededSyncCandidateCount,
    items_claimed: statusCounts['local-codex-claimed'] || 0,
    items_finished: statusCounts['local-codex-finished'] || 0,
    items_blocked: statusCounts.blocked || 0,
    items_unpublished_source_results: unpublishedSourceResultCount,
    status_counts: statusCounts,
    local_codex_queue_state_counts: localCodexQueueStateCounts(queueItems),
    source_sync_status_counts: sourceSyncStatusCounts(queueItems),
    local_codex_claims: localCodexClaimSummary(queueItems),
  };
}

function validateCampaignState(state = {}) {
  const stats = state.stats || {};
  const derived = deriveItemStats(state.items);
  const blockers = [];
  if (cleanArray(state.handoff_reconciliation_errors).length > 0) {
    blockers.push('handoff-reconciliation-error');
  }
  const fields = [
    'items_needing_local_codex',
    'items_actionable_local_codex',
    'items_claimable_local_codex',
    'items_source_fixed_candidates',
    'items_superseded_sync_candidates',
    'items_claimed',
    'items_finished',
    'items_blocked',
    'items_unpublished_source_results',
  ];
  for (const field of fields) {
    if (Number(stats[field] || 0) !== Number(derived[field] || 0)) {
      blockers.push(`stats-mismatch-${field}`);
    }
  }

  const observedStatuses = new Set([
    ...Object.keys(stats.status_counts || {}),
    ...Object.keys(derived.status_counts || {}),
  ]);
  for (const status of observedStatuses) {
    if (Number(stats.status_counts?.[status] || 0) !== Number(derived.status_counts?.[status] || 0)) {
      blockers.push(`status-count-mismatch-${status}`);
    }
  }

  const observedQueueStates = new Set([
    ...Object.keys(stats.local_codex_queue_state_counts || {}),
    ...Object.keys(derived.local_codex_queue_state_counts || {}),
  ]);
  for (const queueState of observedQueueStates) {
    const actual = Number(stats.local_codex_queue_state_counts?.[queueState] || 0);
    const expected = Number(derived.local_codex_queue_state_counts?.[queueState] || 0);
    if (actual !== expected) {
      blockers.push(`local-codex-queue-state-count-mismatch-${queueState}`);
    }
  }

  const observedSourceSyncStates = new Set([
    ...Object.keys(stats.source_sync_status_counts || {}),
    ...Object.keys(derived.source_sync_status_counts || {}),
  ]);
  for (const sourceSyncState of observedSourceSyncStates) {
    const actual = Number(stats.source_sync_status_counts?.[sourceSyncState] || 0);
    const expected = Number(derived.source_sync_status_counts?.[sourceSyncState] || 0);
    if (actual !== expected) {
      blockers.push(`source-sync-status-count-mismatch-${sourceSyncState}`);
    }
  }

  if (
    JSON.stringify(stats.local_codex_claims || localCodexClaimSummary(state.items)) !==
    JSON.stringify(derived.local_codex_claims)
  ) {
    blockers.push('local-codex-claim-summary-mismatch');
  }

  let queueStateAnnotationMismatch = false;
  let actionableAnnotationMismatch = false;
  let claimableAnnotationMismatch = false;
  for (const item of cleanArray(state.items)) {
    if (
      cleanString(item.local_codex_queue_state) &&
      cleanString(item.local_codex_queue_state) !== localCodexQueueState(item)
    ) {
      queueStateAnnotationMismatch = true;
    }
    if (
      Object.prototype.hasOwnProperty.call(item, 'local_codex_actionable') &&
      Boolean(item.local_codex_actionable) !== isActionableLocalCodexItem(item)
    ) {
      actionableAnnotationMismatch = true;
    }
    if (
      Object.prototype.hasOwnProperty.call(item, 'local_codex_claimable') &&
      Boolean(item.local_codex_claimable) !== isClaimableLocalCodexItem(item)
    ) {
      claimableAnnotationMismatch = true;
    }
  }
  if (queueStateAnnotationMismatch) {
    blockers.push('item-local-codex-queue-state-annotation-mismatch');
  }
  if (actionableAnnotationMismatch) {
    blockers.push('item-local-codex-actionable-annotation-mismatch');
  }
  if (claimableAnnotationMismatch) {
    blockers.push('item-local-codex-claimable-annotation-mismatch');
  }

  return {
    schema: 'sync-dependabot-campaign-validation/v1',
    status: blockers.length > 0 ? 'warning' : 'pass',
    blockers,
    derived_item_stats: derived,
  };
}

function formatCampaignMarker(state) {
  state = projectOwnerExclusions(state);
  const safeJson = JSON.stringify(compactStateForMarker(state)).replace(/--/g, '\\u002d\\u002d');
  return `<!-- ${CAMPAIGN_MARKER} ${safeJson} -->`;
}

function compactStateForMarker(state = {}) {
  const stats = state.stats || {};
  const stateItems = cleanArray(state.items);
  const markerItems = stateItems
    .filter(isMarkerQueueItem)
    .slice(0, MAX_MARKER_ITEMS);
  return {
    schema: state.schema || CAMPAIGN_SCHEMA,
    updated_at: cleanString(state.updated_at),
    run_id: cleanString(state.run_id),
    controller: cleanString(state.controller),
    current_sync_hash: cleanString(state.current_sync_hash),
    stats: {
      ...stats,
      local_codex_queue_state_counts:
        stats.local_codex_queue_state_counts || localCodexQueueStateCounts(state.items),
      source_sync_status_counts:
        stats.source_sync_status_counts || sourceSyncStatusCounts(state.items),
      local_codex_claims:
        stats.local_codex_claims || localCodexClaimSummary(state.items),
      marker_items_retained: markerItems.length,
      marker_items_omitted: Math.max(0, stateItems.length - markerItems.length),
    },
    validation: state.validation || null,
    handoff_reconciliation_errors: cleanArray(state.handoff_reconciliation_errors).slice(0, 20),
    handoff_verification_blocked_keys: cleanArray(state.handoff_verification_blocked_keys).slice(0, 80),
    source_review_history: cleanArray(state.source_review_history)
      .map(compactSourceReviewHistoryEntry)
      .filter(Boolean),
    delivery_handoffs: cleanArray(state.delivery_handoffs).slice(0, DEFAULT_MAX_DELIVERY_HANDOFFS),
    continuation_acknowledgments: cleanArray(state.continuation_acknowledgments),
    continuation_completion_runs: cleanArray(state.continuation_completion_runs),
    handoff_reassessments: cleanArray(state.handoff_reassessments),
    marker_item_filter: 'actionable-claimed-blocked-unpublished',
    items: markerItems.map(compactQueueItemForMarker),
  };
}

function isMarkerQueueItem(item = {}) {
  return isVisibleQueueItem(item) ||
    item.status === 'retryable-error' ||
    item.status === 'blocked' ||
    hasUnpublishedSourceResult(item);
}

function compactQueueItemForMarker(item = {}) {
  const queueState = localCodexQueueState(item);
  const compact = {
    id: cleanString(item.id),
    status: cleanString(item.status),
    kind: cleanString(item.kind),
    classification: cleanString(item.classification),
    repo: cleanString(item.repo),
    pr_number: cleanInteger(item.pr_number),
    pr_title: truncate(item.pr_title, 80),
    pr_url: cleanString(item.pr_url),
    head_ref: cleanString(item.head_ref),
    head_sha: truncate(item.head_sha, 40),
    base_ref: cleanString(item.base_ref),
    source_repo: cleanString(item.source_repo),
    preferred_workdir: cleanString(item.preferred_workdir),
    source_sync: item.source_sync
      ? {
          schema: cleanString(item.source_sync.schema),
          current_sync_hash: cleanString(item.source_sync.current_sync_hash),
          pr_sync_hash: cleanString(item.source_sync.pr_sync_hash),
          status: cleanString(item.source_sync.status),
        }
      : null,
    review_signature: cleanString(item.review_signature),
    source_review_key: cleanString(item.source_review_key),
    source_fixed_candidate: item.source_fixed_candidate
      ? {
          matching_item_id: cleanString(item.source_fixed_candidate.matching_item_id),
          matching_pr_url: cleanString(item.source_fixed_candidate.matching_pr_url),
          finished_at: cleanString(item.source_fixed_candidate.finished_at),
          result_summary: truncate(item.source_fixed_candidate.result_summary, 160),
        }
      : null,
    review_thread_count: Number(item.review_thread_count || 0),
    review_comment_count: Number(item.review_comment_count || 0),
    first_seen_at: cleanString(item.first_seen_at),
    updated_at: cleanString(item.updated_at),
    claimed_at: cleanString(item.claimed_at),
    finished_at: cleanString(item.finished_at),
    stale_at: cleanString(item.stale_at),
    attempts: Number(item.attempts || 0),
    lease: item.lease
      ? {
          owner: cleanString(item.lease.owner),
          expires_at: cleanString(item.lease.expires_at),
        }
      : null,
    result: item.result
      ? {
          exit_code: item.result.exit_code,
          error: truncate(item.result.error, 160),
          log_path: item.result.log_path,
          last_message_path: item.result.last_message_path,
          summary: truncate(item.result.summary, 300),
          workdir: item.result.workdir,
        }
      : null,
    review_threads: cleanArray(item.review_threads).slice(0, 1).map((thread) => ({
      id: cleanString(thread.id),
      path: cleanString(thread.path),
      line: cleanInteger(thread.line),
      url: cleanString(thread.url),
      author: cleanString(thread.author),
      body_preview: truncate(thread.body_preview, 80),
    })),
  };
  if (queueState !== 'actionable' && (queueState !== compact.status || compact.status === 'local-codex-claimed')) {
    compact.local_codex_queue_state = queueState;
    compact.local_codex_actionable = isActionableLocalCodexItem(item);
    compact.local_codex_claimable = isClaimableLocalCodexItem(item);
  }
  if (item.local_codex_result_state) {
    compact.local_codex_result_state = cleanString(item.local_codex_result_state);
  }
  return compact;
}

function parseCampaignMarker(body) {
  const match = String(body || '').match(/<!--\s*sync-dependabot-campaign:v1\s+([\s\S]*?)\s*-->/);
  if (!match) {
    return null;
  }
  try {
    const parsed = JSON.parse(match[1].trim());
    return parsed && parsed.schema === CAMPAIGN_SCHEMA ? parsed : null;
  } catch {
    return null;
  }
}

function replaceCampaignMarker(body, state) {
  const marker = formatCampaignMarker(state);
  const source = String(body || '');
  if (source.match(/<!--\s*sync-dependabot-campaign:v1\s+[\s\S]*?\s*-->/)) {
    return source.replace(/<!--\s*sync-dependabot-campaign:v1\s+[\s\S]*?\s*-->/, marker);
  }
  return `${source.trim()}\n\n${marker}`.trim();
}

function markdownLink(label, url) {
  const cleanLabel = cleanString(label).replace(/\|/g, '\\|') || '-';
  const cleanUrl = cleanString(url);
  return cleanUrl ? `[${cleanLabel}](${cleanUrl})` : cleanLabel;
}

function formatSourceSyncStatusCounts(counts = {}) {
  const parts = ['current', 'superseded', 'unknown']
    .filter((status) => Number(counts[status] || 0) > 0)
    .map((status) => `${status}=${Number(counts[status] || 0)}`);
  return parts.length ? parts.join(', ') : '-';
}

function formatCampaignBody(state, { registeredRepos = [] } = {}) {
  state = projectOwnerExclusions(state);
  const waitingCount = formatMaint71ContinuationPlannerRows(state.delivery_handoffs, {
    now: cleanString(state.updated_at) || new Date().toISOString(),
    acknowledgments: state.continuation_acknowledgments,
    blockedKeys: state.handoff_verification_blocked_keys,
    registeredRepos,
  }).filter((row) => row.verdict === 'waiting:no_change_evidence_missing').length;
  const deliveryBlockers = waitingCount
    ? [`- Campaign commits waiting on no_change_evidence_missing: ${waitingCount} (see Maint 82 run summary).`]
    : [];
  const stats = state.stats || {};
  const claims = stats.local_codex_claims || localCodexClaimSummary(state.items);
  const queueItems = cleanArray(state.items)
    .filter(isVisibleQueueItem)
    .slice(0, MAX_QUEUE_ROWS);
  const rows = queueItems.length
    ? queueItems.map((item) => (
        `| ${item.status} | ${markdownLink(`${item.repo}#${item.pr_number}`, item.pr_url)} | ` +
        `${item.classification} | ${item.review_thread_count || 0} | ${truncate(item.pr_title, 80)} |`
      ))
    : ['| - | - | - | - | No local Codex work is queued. |'];

  const lines = [
    '# Sync/Dependency Campaign Queue',
    '',
    '> **Durable tracker** — see [`docs/ops/DURABLE_TRACKING_ISSUES.md`](https://github.com/stranske/Workflows/blob/main/docs/ops/DURABLE_TRACKING_ISSUES.md). The body below is regenerated each cycle by `maint-82-sync-dependency-campaign.yml`; do not close as part of routine triage.',
    '',
    'Remote GitHub Actions owns discovery for sync-generated and dependency-bot PR rounds (Renovate plus legacy Dependabot). Local Codex should only claim items from this issue when `needs-local-codex` work is queued.',
    '',
    '## Summary',
    '',
    `- Updated: ${state.updated_at}`,
    `- Current sync hash: ${state.current_sync_hash || '-'}`,
    `- Repos checked: ${stats.repos_checked || 0}/${stats.repos_requested || 0}`,
    `- Open sync PRs: ${stats.sync_prs_open || 0}`,
    `- Open dependency PRs: ${stats.dependabot_prs_open || 0}`,
    `- Active review threads queued: ${stats.active_review_threads || 0}`,
    `- Items needing local Codex: ${stats.items_needing_local_codex || 0}`,
    `- Actionable local Codex items: ${stats.items_actionable_local_codex || 0}`,
    `- Claimable local Codex items: ${stats.items_claimable_local_codex || 0}`,
    `- Source-fixed candidates: ${stats.items_source_fixed_candidates || 0}`,
    `- Superseded sync candidates: ${stats.items_superseded_sync_candidates || 0}`,
    `- Exception lifecycle (new/unchanged/resolved/re-opened): ` +
      `${Number(stats.exception_lifecycle?.new || 0)}/` +
      `${Number(stats.exception_lifecycle?.unchanged || 0)}/` +
      `${Number(stats.exception_lifecycle?.resolved || 0)}/` +
      `${Number(stats.exception_lifecycle?.re_opened || 0)}`,
    `- Source sync states: ${formatSourceSyncStatusCounts(stats.source_sync_status_counts)}`,
    `- Finished local results without published source changes: ${stats.items_unpublished_source_results || 0}`,
    ...deliveryBlockers,
    `- Claimed local Codex items: ${claims.count || 0}`,
    `- Next claim lease expires: ${claims.next_expires_at || '-'}`,
    '',
    '## Local Queue',
    '',
    '| Status | PR | Kind | Threads | Title |',
    '| --- | --- | --- | ---: | --- |',
    ...rows,
    '',
    '<details><summary>Queue item details</summary>',
    '',
    ...formatItemDetails(state.items),
    '',
    '</details>',
    '',
    '<details><summary>Source-fixed candidates</summary>',
    '',
    ...formatSourceFixedCandidateDetails(state.items),
    '',
    '</details>',
    '',
    '<details><summary>Superseded sync candidates</summary>',
    '',
    ...formatSupersededSyncCandidateDetails(state.items),
    '',
    '</details>',
    '',
    formatCampaignMarker(state),
  ];
  const body = lines.join('\n');
  if (body.length <= MAX_ISSUE_BODY_LENGTH) {
    return body;
  }
  return formatCompactCampaignBody(state, deliveryBlockers, { fullBodyLength: body.length });
}

function formatItemDetails(items = []) {
  const lines = [];
  const detailItems = cleanArray(items)
    .filter((item) => !isSourceFixedCandidate(item) && !isSupersededSyncCandidate(item));
  for (const item of detailItems.slice(0, MAX_DETAIL_ITEMS)) {
    lines.push(`### ${item.status}: ${item.repo}#${item.pr_number}`);
    lines.push('');
    lines.push(`- Kind: ${item.kind}`);
    lines.push(`- Source repo: ${item.source_repo || '-'}`);
    lines.push(`- Preferred local workdir: ${item.preferred_workdir || '-'}`);
    lines.push(`- Head: \`${item.head_ref || '-'}\` ${item.head_sha ? `(${item.head_sha.slice(0, 12)})` : ''}`);
    if (item.source_sync) {
      lines.push(
        `- Source sync state: ${item.source_sync.status || 'unknown'} ` +
          `(PR ${item.source_sync.pr_sync_hash || '-'} / current ${item.source_sync.current_sync_hash || '-'})`
      );
    }
    lines.push(`- Attempts: ${item.attempts || 0}`);
    if (item.local_codex_result_state) {
      lines.push(`- Local result state: ${item.local_codex_result_state}`);
    }
    if (item.source_fixed_candidate) {
      const candidate = item.source_fixed_candidate;
      lines.push(
        `- Prior source-fix match: ${markdownLink(candidate.matching_item_id, candidate.matching_pr_url)} ` +
          `${candidate.finished_at ? `(${candidate.finished_at})` : ''}`
      );
      if (candidate.result_summary) {
        lines.push(`- Prior source-fix summary: ${truncate(candidate.result_summary, 180)}`);
      }
    }
    for (const thread of cleanArray(item.review_threads).slice(0, 2)) {
      const location = `${thread.path || '-'}${thread.line ? `:${thread.line}` : ''}`;
      lines.push(`  - ${markdownLink(location, thread.url)} (${thread.author || 'bot'}): ${truncate(thread.body_preview, 120)}`);
    }
    lines.push('');
  }
  const remaining = Math.max(0, detailItems.length - MAX_DETAIL_ITEMS);
  if (remaining > 0) {
    lines.push(`Additional retained items omitted from the rendered issue body: ${remaining}.`);
  }
  return lines.length ? lines : ['No retained queue items.'];
}

function formatSourceFixedCandidateDetails(items = []) {
  const lines = [];
  const candidates = cleanArray(items).filter(isSourceFixedCandidate);
  for (const item of candidates.slice(0, MAX_DETAIL_ITEMS)) {
    const candidate = item.source_fixed_candidate || {};
    lines.push(`### ${item.repo}#${item.pr_number}`);
    lines.push('');
    lines.push(`- Status: ${item.status}`);
    lines.push(`- Source repo: ${item.source_repo || '-'}`);
    lines.push(
      `- Prior source-fix match: ${markdownLink(candidate.matching_item_id, candidate.matching_pr_url)} ` +
        `${candidate.finished_at ? `(${candidate.finished_at})` : ''}`
    );
    if (candidate.result_summary) {
      lines.push(`- Prior source-fix summary: ${truncate(candidate.result_summary, 180)}`);
    }
    if (item.local_codex_result_state) {
      lines.push(`- Local result state: ${item.local_codex_result_state}`);
    }
    for (const thread of cleanArray(item.review_threads).slice(0, 2)) {
      const location = `${thread.path || '-'}${thread.line ? `:${thread.line}` : ''}`;
      lines.push(`  - ${markdownLink(location, thread.url)} (${thread.author || 'bot'}): ${truncate(thread.body_preview, 120)}`);
    }
    lines.push('');
  }
  const remaining = Math.max(0, candidates.length - MAX_DETAIL_ITEMS);
  if (remaining > 0) {
    lines.push(`Additional source-fixed candidates omitted from the rendered issue body: ${remaining}.`);
  }
  return lines.length ? lines : ['No source-fixed candidates retained.'];
}

function formatSupersededSyncCandidateDetails(items = []) {
  const lines = [];
  const candidates = cleanArray(items)
    .filter((item) => isSupersededSyncCandidate(item) && !isSourceFixedCandidate(item));
  for (const item of candidates.slice(0, MAX_DETAIL_ITEMS)) {
    lines.push(`### ${item.repo}#${item.pr_number}`);
    lines.push('');
    lines.push(`- Status: ${item.status}`);
    lines.push(`- Source repo: ${item.source_repo || '-'}`);
    lines.push(
      `- Source sync state: ${item.source_sync.status || 'unknown'} ` +
        `(PR ${item.source_sync.pr_sync_hash || '-'} / current ${item.source_sync.current_sync_hash || '-'})`
    );
    if (item.local_codex_result_state) {
      lines.push(`- Local result state: ${item.local_codex_result_state}`);
    }
    for (const thread of cleanArray(item.review_threads).slice(0, 2)) {
      const location = `${thread.path || '-'}${thread.line ? `:${thread.line}` : ''}`;
      lines.push(`  - ${markdownLink(location, thread.url)} (${thread.author || 'bot'}): ${truncate(thread.body_preview, 120)}`);
    }
    lines.push('');
  }
  const remaining = Math.max(0, candidates.length - MAX_DETAIL_ITEMS);
  if (remaining > 0) {
    lines.push(`Additional superseded sync candidates omitted from the rendered issue body: ${remaining}.`);
  }
  return lines.length ? lines : ['No superseded sync candidates retained.'];
}

function formatCompactCampaignBody(state, deliveryBlockers = [], { fullBodyLength = 0 } = {}) {
  const stats = state.stats || {};
  const markerLength = formatCampaignMarker(state).length;
  const claims = stats.local_codex_claims || localCodexClaimSummary(state.items);
  const queueItems = cleanArray(state.items)
    .filter(isVisibleQueueItem)
    .slice(0, 10);
  const rows = queueItems.length
    ? queueItems.map((item) => (
        `| ${item.status} | ${markdownLink(`${item.repo}#${item.pr_number}`, item.pr_url)} | ` +
        `${item.review_thread_count || 0} |`
      ))
    : ['| - | - | - |'];
  return [
    '# Sync/Dependency Campaign Queue',
    '',
    `The full issue body (${fullBodyLength} characters) exceeds the ${MAX_ISSUE_BODY_LENGTH}-character limit; ` +
      `the stored state marker alone is ${markerLength} characters. ` +
      `Queued: ${stats.active_review_threads || 0} review threads, ${stats.items_needing_local_codex || 0} items needing local Codex; ` +
      `drainable: ${stats.items_claimable_local_codex || 0} claimable local Codex items. ` +
      'The marker below retains the compact machine-readable queue for the local watcher.',
    '',
    `- Updated: ${state.updated_at}`,
    `- Current sync hash: ${state.current_sync_hash || '-'}`,
    `- Repos checked: ${stats.repos_checked || 0}/${stats.repos_requested || 0}`,
    `- Open sync PRs: ${stats.sync_prs_open || 0}`,
    `- Open dependency PRs: ${stats.dependabot_prs_open || 0}`,
    `- Active review threads queued: ${stats.active_review_threads || 0}`,
    `- Items needing local Codex: ${stats.items_needing_local_codex || 0}`,
    `- Actionable local Codex items: ${stats.items_actionable_local_codex || 0}`,
    `- Claimable local Codex items: ${stats.items_claimable_local_codex || 0}`,
    `- Source-fixed candidates: ${stats.items_source_fixed_candidates || 0}`,
    `- Superseded sync candidates: ${stats.items_superseded_sync_candidates || 0}`,
    `- Exception lifecycle (new/unchanged/resolved/re-opened): ` +
      `${Number(stats.exception_lifecycle?.new || 0)}/` +
      `${Number(stats.exception_lifecycle?.unchanged || 0)}/` +
      `${Number(stats.exception_lifecycle?.resolved || 0)}/` +
      `${Number(stats.exception_lifecycle?.re_opened || 0)}`,
    `- Source sync states: ${formatSourceSyncStatusCounts(stats.source_sync_status_counts)}`,
    `- Finished local results without published source changes: ${stats.items_unpublished_source_results || 0}`,
    ...deliveryBlockers,
    `- Claimed local Codex items: ${claims.count || 0}`,
    `- Next claim lease expires: ${claims.next_expires_at || '-'}`,
    '',
    '| Status | PR | Threads |',
    '| --- | --- | ---: |',
    ...rows,
    '',
    formatCampaignMarker(state),
  ].join('\n');
}

function normaliseRepoEntry(entry, defaultOwner) {
  const clean = cleanString(entry);
  if (!clean) {
    return null;
  }
  if (clean.includes('/')) {
    const [owner, repo] = clean.split('/');
    return { owner, repo, fullName: `${owner}/${repo}` };
  }
  return { owner: defaultOwner, repo: clean, fullName: `${defaultOwner}/${clean}` };
}

async function sleep(ms) {
  await new Promise((resolve) => setTimeout(resolve, ms));
}

async function createCampaignRetry({ github, core } = {}) {
  try {
    const { createTokenAwareRetry } = require('../github-api-with-retry.js');
    return await createTokenAwareRetry({
      github,
      core,
      env: process.env,
      task: 'maint-82-sync-dependabot-campaign',
      capabilities: ['issues:write', 'pull-requests:read'],
      minRemaining: 100,
    });
  } catch (error) {
    log(core, 'warning', `Token-aware retry setup failed; using default client: ${error.message}`);
    return {
      github,
      withRetry: (fn) => fn(github),
    };
  }
}

async function callWithRetry(fn, label, core, maxRetries = 3, withRetry = null, github = null) {
  if (typeof withRetry === 'function') {
    return withRetry(
      (client) => fn(client || github),
      {
        maxRetries,
        onRetry: (attempt, error, delay) => {
          log(core, 'warning', `${label} failed with ${error.status || error.message}; retrying in ${delay}ms`);
        },
      },
    );
  }

  let lastError = null;
  for (let attempt = 0; attempt <= maxRetries; attempt += 1) {
    try {
      return await fn(github);
    } catch (error) {
      lastError = error;
      const status = error.status || error?.response?.status;
      const retryable = status === 429 || [500, 502, 503, 504].includes(status);
      if (!retryable || attempt === maxRetries) {
        throw error;
      }
      const delay = Math.min(30000, 1000 * (2 ** attempt));
      log(core, 'warning', `${label} failed with ${status || error.message}; retrying in ${delay}ms`);
      await sleep(delay);
    }
  }
  throw lastError;
}

async function paginateWithRetry({ github, core, withRetry, method, params, label }) {
  return callWithRetry(
    (client) => {
      const api = client || github;
      if (!api || typeof api.paginate !== 'function') {
        throw new Error(`${label} requires github.paginate`);
      }
      const endpoint = typeof method === 'function' ? method(api) : method;
      return api.paginate(endpoint, params);
    },
    label,
    core,
    3,
    withRetry,
    github,
  );
}

async function fetchReviewThreads(github, owner, repo, number, core, withRetry = null) {
  const query = `
    query($owner: String!, $repo: String!, $number: Int!, $after: String) {
      repository(owner: $owner, name: $repo) {
        pullRequest(number: $number) {
          reviewThreads(first: 100, after: $after) {
            pageInfo {
              hasNextPage
              endCursor
            }
            nodes {
              id
              isResolved
              isOutdated
              path
              line
              comments(first: 25) {
                nodes {
                  id
                  databaseId
                  url
                  body
                  bodyText
                  createdAt
                  author {
                    login
                  }
                }
              }
            }
          }
        }
      }
    }
  `;
  let after = null;
  const threads = [];
  do {
    const data = await callWithRetry(
      (client) => client.graphql(query, { owner, repo, number, after }),
      `${owner}/${repo}#${number} reviewThreads`,
      core,
      3,
      withRetry,
      github,
    );
    const connection = data?.repository?.pullRequest?.reviewThreads;
    threads.push(...cleanArray(connection?.nodes));
    after = connection?.pageInfo?.hasNextPage ? connection.pageInfo.endCursor : null;
  } while (after);
  return threads;
}

const CAMPAIGN_HEAD_PATTERN = /^(sync\/workflows-|dependabot\/|renovate\/)/;

// Same predicate isConsumerOpenPr applies: a consumer-owned head branch (not a
// fork) whose name marks a sync or dependency PR.
function isConsumerCampaignHead(pr, fullName) {
  const headRef = cleanString(pr?.head?.ref || pr?.headRefName || pr?.head_ref);
  const headRepository = cleanString(
    pr?.head?.repo?.full_name || pr?.head?.repo?.nameWithOwner,
  ).toLowerCase();
  return (
    headRepository === cleanString(fullName).toLowerCase()
    && CAMPAIGN_HEAD_PATTERN.test(headRef)
  );
}

async function discoverRepoWork({
  github,
  core,
  repoEntry,
  now,
  defaultOwner,
  botAuthors,
  ignoredPaths,
  withRetry = null,
  currentSyncHash = '',
}) {
  const { owner, repo, fullName } = repoEntry;
  const result = {
    repo: fullName,
    items: [],
    syncPrsOpen: 0,
    dependabotPrsOpen: 0,
  };

  // One listing per repo per pass (cohesion review round 2, A4). This used to
  // list every open PR twice: once inside isConsumerOpenPr just to answer "is
  // there a campaign PR at all?", then again for the scan below. Both answers
  // now come from the same list.
  const prs = cleanArray(await paginateWithRetry({
    github,
    core,
    withRetry,
    method: (client) => client.rest.pulls.list,
    params: { owner, repo, state: 'open', per_page: 100 },
    label: `${fullName} open pulls`,
  }));
  const hasCampaignPr = prs.some((pr) => isConsumerCampaignHead(pr, fullName));
  log(
    core,
    'info',
    `${fullName}: 1 open-PR listing, ${prs.length} open PRs, campaign PR present: ${hasCampaignPr}`,
  );
  if (!hasCampaignPr) {
    return result;
  }

  for (const pr of prs) {
    const classification = classifyPullRequest(pr);
    if (classification === 'sync') {
      result.syncPrsOpen += 1;
    } else if (classification === 'dependabot') {
      result.dependabotPrsOpen += 1;
    } else {
      continue;
    }

    const reviewThreads = await fetchReviewThreads(github, owner, repo, pr.number, core, withRetry);
    const activeThreads = collectActiveBotThreads(reviewThreads, { botAuthors, ignoredPaths });
    if (!activeThreads.length) {
      continue;
    }
    result.items.push(buildQueueItem({
      repoFullName: fullName,
      pr,
      threads: activeThreads,
      classification,
      now,
      defaultOwner,
      currentSyncHash,
    }));
  }

  return result;
}

async function findCampaignIssue(github, owner, repo, core, withRetry = null) {
  return findOrCreateTracker({
    github,
    owner,
    repo,
    label: LABEL_CAMPAIGN,
    titlePattern: CAMPAIGN_TITLE_PATTERN,
    markerPattern: /sync-dependabot-campaign:v1/,
    createIfMissing: false,
    core,
    withRetry,
  });
}

async function ensureLabel(github, owner, repo, name, color, description, core, withRetry = null) {
  try {
    const response = await callWithRetry(
      (client) => client.rest.issues.getLabel({ owner, repo, name }),
      `${owner}/${repo} label ${name}`,
      core,
      1,
      withRetry,
      github,
    );
    const current = response?.data || {};
    if (
      cleanString(current.color).toLowerCase() !== cleanString(color).toLowerCase() ||
      cleanString(current.description) !== cleanString(description)
    ) {
      await callWithRetry(
        (client) => client.rest.issues.updateLabel({
          owner,
          repo,
          name,
          new_name: name,
          color,
          description,
        }),
        `${owner}/${repo} update label ${name}`,
        core,
        1,
        withRetry,
        github,
      );
    }
  } catch (error) {
    if ((error.status || error?.response?.status) !== 404) {
      throw error;
    }
    await callWithRetry(
      (client) => client.rest.issues.createLabel({ owner, repo, name, color, description }),
      `${owner}/${repo} create label ${name}`,
      core,
      1,
      withRetry,
      github,
    );
  }
}

async function applyCampaignLabels(github, owner, repo, issueNumber, needsLocalCodex, core, withRetry = null) {
  await ensureLabel(github, owner, repo, LABEL_CAMPAIGN, '0e8a16', 'Sync/dependency campaign queue', core, withRetry);
  await ensureLabel(github, owner, repo, LABEL_ACTIVE, '1d76db', 'Active campaign controller issue', core, withRetry);
  await ensureLabel(
    github,
    owner,
    repo,
    LABEL_NEEDS_LOCAL_CODEX,
    'b60205',
    'Local Codex watcher should claim queued work',
    core,
    withRetry,
  );

  const labels = [LABEL_CAMPAIGN, LABEL_ACTIVE];
  if (needsLocalCodex) {
    labels.push(LABEL_NEEDS_LOCAL_CODEX);
  }
  await callWithRetry(
    (client) => client.rest.issues.addLabels({ owner, repo, issue_number: issueNumber, labels }),
    `${owner}/${repo}#${issueNumber} add campaign labels`,
    core,
    1,
    withRetry,
    github,
  );

  if (!needsLocalCodex) {
    try {
      await callWithRetry(
        (client) => client.rest.issues.removeLabel({
          owner,
          repo,
          issue_number: issueNumber,
          name: LABEL_NEEDS_LOCAL_CODEX,
        }),
        `${owner}/${repo}#${issueNumber} remove needs-local label`,
        core,
        1,
        withRetry,
        github,
      );
    } catch (error) {
      if ((error.status || error?.response?.status) !== 404) {
        throw error;
      }
    }
  }
}

function log(core, level, message) {
  if (core && typeof core[level] === 'function') {
    core[level](message);
    return;
  }
  if (level === 'warning') {
    console.warn(message);
  } else if (level === 'error') {
    console.error(message);
  } else {
    console.log(message);
  }
}

function verboseDryRunLoggingEnabled(env = process.env) {
  return (
    cleanString(env.ACTIONS_STEP_DEBUG).toLowerCase() === 'true' ||
    cleanString(env.RUNNER_DEBUG) === '1' ||
    cleanString(env.SYNC_DEPENDABOT_CAMPAIGN_DEBUG_BODY).toLowerCase() === 'true'
  );
}

function formatDryRunSummary(state = {}) {
  state = projectOwnerExclusions(state);
  const stats = state.stats || {};
  return [
    '[dry-run] Campaign issue update suppressed from logs.',
    `repos_checked=${stats.repos_checked || 0}/${stats.repos_requested || 0}`,
    `repos_failed=${stats.repos_failed || 0}`,
    `current_sync_hash=${state.current_sync_hash || '-'}`,
    `sync_prs_open=${stats.sync_prs_open || 0}`,
    `dependabot_prs_open=${stats.dependabot_prs_open || 0}`,
    `items_needing_local_codex=${stats.items_needing_local_codex || 0}`,
    `items_claimable_local_codex=${stats.items_claimable_local_codex || 0}`,
    `items_unpublished_source_results=${stats.items_unpublished_source_results || 0}`,
  ].join(' ');
}

function formatCampaignRunSummaryMarkdown(state = {}, issue = null, { registeredRepos = [] } = {}) {
  state = projectOwnerExclusions(state);
  const stats = state.stats || {};
  const claims = stats.local_codex_claims || localCodexClaimSummary(state.items);
  const errors = cleanArray(state.errors);
  const validation = state.validation || validateCampaignState(state);
  const lines = [
    '## Sync/Dependency Campaign Run',
    '',
    `- Schema: ${state.schema || CAMPAIGN_SCHEMA}`,
    `- Updated: ${cleanString(state.updated_at) || '-'}`,
    `- Run ID: ${cleanString(state.run_id) || '-'}`,
    `- Controller: ${cleanString(state.controller) || 'maint-82-sync-dependabot-campaign'}`,
    `- Current sync hash: ${cleanString(state.current_sync_hash) || '-'}`,
    `- Campaign issue: ${cleanString(issue?.html_url || issue?.url) || '-'}`,
    `- Repos checked: ${stats.repos_checked || 0}/${stats.repos_requested || 0}`,
    `- Repos failed: ${stats.repos_failed || 0}`,
    `- Open sync PRs: ${stats.sync_prs_open || 0}`,
    `- Open dependency PRs: ${stats.dependabot_prs_open || 0}`,
    `- Active review threads queued: ${stats.active_review_threads || 0}`,
    `- Items needing local Codex: ${stats.items_needing_local_codex || 0}`,
    `- Actionable local Codex items: ${stats.items_actionable_local_codex || 0}`,
    `- Claimable local Codex items: ${stats.items_claimable_local_codex || 0}`,
    `- Source-fixed candidates: ${stats.items_source_fixed_candidates || 0}`,
    `- Superseded sync candidates: ${stats.items_superseded_sync_candidates || 0}`,
    `- Exception lifecycle (new/unchanged/resolved/re-opened): ` +
      `${Number(stats.exception_lifecycle?.new || 0)}/` +
      `${Number(stats.exception_lifecycle?.unchanged || 0)}/` +
      `${Number(stats.exception_lifecycle?.resolved || 0)}/` +
      `${Number(stats.exception_lifecycle?.re_opened || 0)}`,
    `- Source sync states: ${formatSourceSyncStatusCounts(stats.source_sync_status_counts)}`,
    `- Finished local results without published source changes: ${stats.items_unpublished_source_results || 0}`,
    `- Items claimed: ${stats.items_claimed || 0}`,
    `- Next claim lease expires: ${claims.next_expires_at || '-'}`,
    `- Items blocked: ${stats.items_blocked || 0}`,
    `- State validation: ${validation.status}`,
  ];

  if (validation.blockers?.length > 0) {
    lines.push(`- Validation blockers: ${validation.blockers.join(', ')}`);
  }

  if (errors.length > 0) {
    lines.push('', '### Scan Errors', '');
    for (const error of errors.slice(0, 10)) {
      lines.push(`- ${cleanString(error.repo) || '-'}: ${truncate(error.error, 180)}`);
    }
  }

  const handoffErrors = cleanArray(state.handoff_reconciliation_errors);
  if (handoffErrors.length > 0) {
    lines.push('', '### Handoff Reconciliation Errors', '');
    for (const error of handoffErrors.slice(0, 10)) {
      lines.push(`- ${truncate(error, 180)}`);
    }
  }

  const continuationRows = formatMaint71ContinuationPlannerRows(state.delivery_handoffs, {
    now: cleanString(state.updated_at) || new Date().toISOString(),
    acknowledgments: state.continuation_acknowledgments,
    blockedKeys: state.handoff_verification_blocked_keys,
    registeredRepos,
  });
  if (continuationRows.length > 0) {
    lines.push('', '### Maint 71 Delivery Handoffs', '');
    for (const row of continuationRows) {
      lines.push(
        `- ${summaryValue(row.repository)}#${summaryValue(row.pr)}: ` +
          `lane=${summaryValue(row.lane)}; class=${summaryValue(row.class)}; ` +
          `status=${summaryValue(row.status)}; planner=${summaryValue(row.verdict)}`,
      );
    }
  }

  return `${lines.join('\n')}\n`;
}

async function runCampaign({
  github,
  context,
  core = console,
  repos = [],
  dryRun = false,
  maxRepos = 0,
  botAuthors = DEFAULT_BOT_AUTHORS,
  ignoredPaths = DEFAULT_IGNORED_PATHS,
  currentSyncHash = '',
  deliveryHandoffRecords = [],
  registeredRepos = [],
  observeContinuations = false,
  now = new Date().toISOString(),
} = {}) {
  if (!github || !context?.repo) {
    throw new Error('runCampaign requires github and context.repo');
  }

  const retryHelpers = await createCampaignRetry({ github, core });
  const api = retryHelpers.github || github;
  const withRetry = retryHelpers.withRetry;
  const campaignOwner = context.repo.owner;
  const campaignRepo = context.repo.repo;
  const repoEntries = parseCsv(repos)
    .map((entry) => normaliseRepoEntry(entry, campaignOwner))
    .filter((entry) => entry && !isOwnerExcludedRepository(entry.fullName));
  const limitedRepoEntries = Number(maxRepos) > 0 ? repoEntries.slice(0, Number(maxRepos)) : repoEntries;

  let campaignIssue = await findCampaignIssue(api, campaignOwner, campaignRepo, core, withRetry);
  let previousState = parseCampaignMarker(campaignIssue?.body) || {};
  const maint71Runs = observeContinuations ? await observeMaint71Runs({
    read: withRetry, owner: campaignOwner, repo: campaignRepo,
    completionRunId: context.payload?.client_payload?.continuation_completion_run_id,
    pendingRunIds: previousState.continuation_completion_runs || [],
  }) : [];
  previousState = {
    ...previousState,
    items: excludeOwnerBlockedRecords(previousState.items),
    source_review_history: excludeOwnerBlockedRecords(previousState.source_review_history),
    delivery_handoffs: excludeOwnerBlockedRecords(previousState.delivery_handoffs),
    handoff_reconciliation_errors: excludeOwnerBlockedRecords(previousState.handoff_reconciliation_errors),
    handoff_verification_blocked_keys: excludeOwnerBlockedRecords(previousState.handoff_verification_blocked_keys),
    errors: excludeOwnerBlockedRecords(previousState.errors),
  };
  const discoveredItems = [];
  const errors = [];
  let syncPrsOpen = 0;
  let dependabotPrsOpen = 0;

  for (const repoEntry of limitedRepoEntries) {
    log(core, 'info', `Discovering campaign work in ${repoEntry.fullName}`);
    try {
      const result = await discoverRepoWork({
        github: api,
        core,
        repoEntry,
        now,
        defaultOwner: campaignOwner,
        botAuthors,
        ignoredPaths,
        withRetry,
        currentSyncHash,
      });
      discoveredItems.push(...result.items);
      syncPrsOpen += result.syncPrsOpen;
      dependabotPrsOpen += result.dependabotPrsOpen;
    } catch (error) {
      errors.push({ repo: repoEntry.fullName, error: error.message });
      log(core, 'warning', `Failed to inspect ${repoEntry.fullName}: ${error.message}`);
    }
  }

  const verifiedIncoming = await verifyIncomingDeliveryHandoffs(
    excludeOwnerBlockedRecords(deliveryHandoffRecords), api, withRetry,
  );
  const closureReconciliation = await reconcileClosedDeliveryHandoffs(
    previousState.delivery_handoffs, verifiedIncoming.records, api, withRetry, now,
  );

  let state = mergeCampaignState(previousState, discoveredItems, now, {
    runId: context.runId || context.run_id,
    currentSyncHash,
    reposRequested: repoEntries.length,
    reposChecked: limitedRepoEntries.length - errors.length,
    reposFailed: errors.length,
    syncPrsOpen,
    dependabotPrsOpen,
    failedRepos: errors.map((error) => error.repo),
    deliveryHandoffRecords: [...verifiedIncoming.records, ...closureReconciliation.records],
  });
  const handoffErrors = [...verifiedIncoming.errors, ...closureReconciliation.errors];
  if (handoffErrors.length) {
    state.handoff_reconciliation_errors = handoffErrors;
  }
  state.handoff_verification_blocked_keys = [...new Set([
    ...verifiedIncoming.blockedKeys, ...closureReconciliation.blockedKeys,
  ])];
  state.handoff_reassessments = mergeHandoffReassessments(previousState.handoff_reassessments,
    closureReconciliation.reassessments, state.handoff_verification_blocked_keys);
  state.continuation_acknowledgments = mergeContinuationAcknowledgments(
    previousState.continuation_acknowledgments, maint71Runs,
    [...queuedMaint71Intents(state.delivery_handoffs, { registeredRepos }), ...state.handoff_reassessments], {
      repository: `${campaignOwner}/${campaignRepo}`,
      defaultBranch: context.payload?.repository?.default_branch || 'main',
    });
  if (observeContinuations) state.continuation_completion_runs = maint71Runs
    .filter(run => run.status !== 'completed' && cleanInteger(run.id)
      && run.repository?.full_name === `${campaignOwner}/${campaignRepo}`
      && run.head_branch === (context.payload?.repository?.default_branch || 'main')
      && String(run.path || '').split('@')[0] === '.github/workflows/maint-71-merge-sync-prs.yml'
      && ['workflow_dispatch', 'repository_dispatch', 'schedule'].includes(run.event))
    .map(run => run.id);
  if (errors.length) {
    state.errors = errors.slice(0, 20);
  }
  // Projection is operational, not presentational: labels, outputs, artifacts,
  // summaries, and the returned state must agree on the eligible queue.
  state = projectOwnerExclusions(state);
  state.validation = validateCampaignState(state);

  const body = formatCampaignBody(state, { registeredRepos });
  const needsLocalCodex = Number(state.stats.items_needing_local_codex || 0) > 0;

  if (dryRun) {
    log(core, 'info', formatDryRunSummary(state));
    if (verboseDryRunLoggingEnabled()) {
      log(core, 'info', '[dry-run] Campaign issue body preview:');
      log(core, 'info', body);
    }
  } else {
    campaignIssue = await findOrCreateTracker({
      github: api,
      owner: campaignOwner,
      repo: campaignRepo,
      label: LABEL_CAMPAIGN,
      titlePattern: CAMPAIGN_TITLE_PATTERN,
      markerPattern: /sync-dependabot-campaign:v1/,
      title: CAMPAIGN_TITLE,
      body,
      labels: [LABEL_ACTIVE],
      core,
      withRetry,
    });
    if (!campaignIssue.sync_tracker_created) {
      campaignIssue = await updateTrackerBody({
        github: api,
        owner: campaignOwner,
        repo: campaignRepo,
        tracker: campaignIssue,
        title: CAMPAIGN_TITLE,
        newBody: body,
        core,
        withRetry,
      });
    }
    await applyCampaignLabels(api, campaignOwner, campaignRepo, campaignIssue.number, needsLocalCodex, core, withRetry);
  }

  if (core && typeof core.setOutput === 'function') {
    const claims = state.stats.local_codex_claims || localCodexClaimSummary(state.items);
    core.setOutput('needs_local_codex', needsLocalCodex ? 'true' : 'false');
    core.setOutput('current_sync_hash', state.current_sync_hash || '');
    core.setOutput('items_needing_local_codex', String(state.stats.items_needing_local_codex || 0));
    core.setOutput('items_actionable_local_codex', String(state.stats.items_actionable_local_codex || 0));
    core.setOutput('items_claimable_local_codex', String(state.stats.items_claimable_local_codex || 0));
    core.setOutput('items_source_fixed_candidates', String(state.stats.items_source_fixed_candidates || 0));
    core.setOutput('items_superseded_sync_candidates', String(state.stats.items_superseded_sync_candidates || 0));
    core.setOutput('items_claimed', String(state.stats.items_claimed || 0));
    core.setOutput('claimed_items_missing_lease', String(claims.missing_lease_count || 0));
    core.setOutput('next_claim_lease_expires_at', claims.next_expires_at || '');
    core.setOutput('items_unpublished_source_results', String(state.stats.items_unpublished_source_results || 0));
    core.setOutput('campaign_issue_url', campaignIssue?.html_url || '');
  }

  return { state, issue: campaignIssue, body, maint71Runs };
}

module.exports = {
  normalizeHandoffReassessment,
  mergeHandoffReassessments,
  hasContinuationAcknowledgment,
  mergeContinuationAcknowledgments,
  queuedMaint71Intents,
  observeMaint71Runs,
  CAMPAIGN_SCHEMA,
  CAMPAIGN_MARKER,
  CAMPAIGN_TITLE,
  CAMPAIGN_TITLE_PATTERN,
  DELIVERY_HANDOFF_SCHEMA,
  LABEL_CAMPAIGN,
  LABEL_ACTIVE,
  LABEL_NEEDS_LOCAL_CODEX,
  DEFAULT_BOT_AUTHORS,
  OWNER_EXCLUDED_REPOSITORIES,
  collectActiveBotThreads,
  buildQueueItem,
  classifyPullRequest,
  discoverRepoWork,
  ensureLabel,
  findCampaignIssue,
  formatCampaignBody,
  formatCampaignMarker,
  formatCampaignRunSummaryMarkdown,
  formatMaint71ContinuationPlannerRows,
  formatDryRunSummary,
  isDependabotPullRequest,
  isOwnerExcludedRepository,
  isSyncPullRequest,
  mergeCampaignState,
  mergeDeliveryHandoffs,
  reconcileClosedDeliveryHandoffs,
  verifyIncomingDeliveryHandoffs,
  normalizeDeliveryHandoff,
  paginateWithRetry,
  parseCampaignMarker,
  candidateCommitContinuations,
  planMaint71Continuations,
  selectMaint71ContinuationRepos,
  replaceCampaignMarker,
  runCampaign,
  validateCampaignState,
  verboseDryRunLoggingEnabled,
};
