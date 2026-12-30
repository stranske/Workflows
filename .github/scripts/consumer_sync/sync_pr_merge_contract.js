'use strict';

const REPORT_SCHEMA = 'workflows-sync-pr-merge/v1';
const SYNC_BRANCH_PREFIX = 'sync/workflows-';
const SYNC_CANDIDATE_BRANCH = `${SYNC_BRANCH_PREFIX}candidate`;
const SYNC_DELIVERY_BRANCH = `${SYNC_BRANCH_PREFIX}delivery`;
const SYNC_CAMPAIGN_SELECTOR = 'campaign';
const DEV_TOOL_SYNC_BRANCH_PREFIX = 'deps/sync-dev-versions-';
const DEV_TOOL_SYNC_SELECTOR = 'dev-tool';
const GENERATED_DELIVERY_BRANCH_PREFIXES = [SYNC_BRANCH_PREFIX, DEV_TOOL_SYNC_BRANCH_PREFIX];
const POST_PUSH_REVIEW_WINDOW_MS = 7 * 60 * 1000;
const { parseDeliveryRecord, mergeEligibility } = require('../sync_pr_lease_contract');

function normalizeSyncHash(value) {
  const raw = String(value || '').trim();
  if (!raw) {
    return '';
  }
  return raw.startsWith(SYNC_BRANCH_PREFIX) ? raw.slice(SYNC_BRANCH_PREFIX.length) : raw;
}

function parsePromotionEvidenceFromCommitMessage(message = '') {
  const match = String(message || '').match(
    /^Canary evidence JSON \(base64\): ([A-Za-z0-9+/]+={0,2})$/m,
  );
  if (!match || match[1].length % 4 !== 0) return null;
  try {
    const parsed = JSON.parse(Buffer.from(match[1], 'base64').toString('utf8'));
    return parsed && typeof parsed === 'object' ? parsed : null;
  } catch (_) {
    return null;
  }
}

function syncBranchForHash(syncHash) {
  const normalized = normalizeSyncHash(syncHash);
  return normalized ? `${SYNC_BRANCH_PREFIX}${normalized}` : '';
}

function syncSelectorForRepository({ syncHash = '', repository = '', canaryRepos = [] } = {}) {
  const normalized = normalizeSyncHash(syncHash);
  if (normalized !== SYNC_CAMPAIGN_SELECTOR) return normalized;
  return new Set(canaryRepos || []).has(String(repository || '').trim())
    ? 'candidate'
    : 'delivery';
}

function isStableSyncBranchName(value) {
  const branch = branchNameFromRef(value);
  return branch === SYNC_CANDIDATE_BRANCH || branch === SYNC_DELIVERY_BRANCH;
}

function candidateEvidenceAllowsMutation({ branch, evidenceOnly, authorized } = {}) {
  return branchNameFromRef(branch) !== syncBranchForHash('candidate')
    || Boolean(evidenceOnly)
    || Boolean(authorized);
}

function branchNameFromRef(value) {
  return String(value || '')
    .trim()
    .replace(/^refs\/heads\//, '')
    .replace(/^heads\//, '');
}

function isSyncBranchName(value) {
  return branchNameFromRef(value).startsWith(SYNC_BRANCH_PREFIX);
}

function generatedDeliveryLane(value) {
  const branch = branchNameFromRef(value);
  if (branch.startsWith(SYNC_BRANCH_PREFIX)) return 'sync';
  if (branch.startsWith(DEV_TOOL_SYNC_BRANCH_PREFIX)) return 'dev-tool-sync';
  return '';
}

function generatedDeliveryRequiresVerifiedHead(value) {
  return generatedDeliveryLane(value) === 'sync';
}

function isGeneratedDeliveryBranchName(value) {
  return Boolean(generatedDeliveryLane(value));
}

function isTrustedSyncPr(pr, trustedActors = []) {
  const actor = String(pr?.user?.login || '').trim();
  return isSyncBranchName(pr?.head?.ref) && new Set(trustedActors).has(actor);
}

function isTrustedGeneratedDeliveryPr(pr, trustedActors = []) {
  const actor = String(pr?.user?.login || '').trim();
  return isGeneratedDeliveryBranchName(pr?.head?.ref) && new Set(trustedActors).has(actor);
}

const AUTO_RESOLVE_SYNC_BOT_THREADS_COMMAND = 'auto-resolve-sync-bot-threads-and-file-upstream';
const REVIEW_POLICY_UNAVAILABLE_COMMAND = 'repair-consumer-sync-review-policy';

function normalizeLogin(login) {
  return String(login || '').trim().toLowerCase();
}

function syncBotReviewerLogins(reviewerProfiles = []) {
  return new Set(
    (reviewerProfiles || [])
      .flatMap((profile) => Array.isArray(profile?.logins) ? profile.logins : [])
      .map(normalizeLogin)
      .filter(Boolean),
  );
}

function isSyncBotReviewer(login, reviewerProfiles = []) {
  return syncBotReviewerLogins(reviewerProfiles).has(normalizeLogin(login));
}

const ROOT_MANIFEST_SOURCE_SECTIONS = new Set(['scripts', 'templates']);

function manifestSourceTreeForSection(section) {
  return ROOT_MANIFEST_SOURCE_SECTIONS.has(section) ? 'root' : 'template';
}

function isSafeRelativeManifestPath(value) {
  if (typeof value !== 'string' || !value || value.startsWith('/') || value.endsWith('/')) {
    return false;
  }
  if (value.includes('\\') || value.includes('\0')) return false;
  return value.split('/').every((part) => Boolean(part) && part !== '.' && part !== '..');
}

function isManifestDirectoryEntry(entry, key = '') {
  return Boolean(
    entry
    && (entry.isDirectory === true
      || entry.is_directory === true
      || String(entry.target || key || '').endsWith('/')
      || String(entry.source || '').endsWith('/')),
  );
}

function stripManifestDirectorySlashes(value) {
  return String(value || '').trim().replace(/^\.\//, '').replace(/\/+$/, '');
}

function parseManifestSyncedSourceEntries(yamlText = '') {
  const entries = new Map();
  let section = '';
  let current = null;

  const flush = () => {
    if (!current?.source) return;
    const sourceTree = current.source_tree || manifestSourceTreeForSection(section);
    const target = current.target || current.source;
    const isDirectory = /^true(?:\s+#.*)?$/i.test(current.is_directory || '')
      || target.endsWith('/')
      || current.source.endsWith('/');
    const entry = { source: current.source, sourceTree, target };
    if (isDirectory) entry.isDirectory = true;
    entries.set(target, entry);
  };

  for (const line of String(yamlText || '').split('\n')) {
    const sectionMatch = line.match(/^([A-Za-z][A-Za-z0-9_]*):\s*$/);
    if (sectionMatch) {
      flush();
      current = null;
      section = sectionMatch[1];
      continue;
    }
    const sourceMatch = line.match(/^\s*-\s*source:\s*(.+?)\s*$/);
    if (sourceMatch) {
      flush();
      current = { source: sourceMatch[1].trim() };
      continue;
    }
    const fieldMatch = line.match(/^\s+(source_tree|target|is_directory):\s*(.+?)\s*$/);
    if (fieldMatch && current) current[fieldMatch[1]] = fieldMatch[2].trim();
  }
  flush();
  return entries;
}

function parseManifestSyncedSources(yamlText = '') {
  return new Set(parseManifestSyncedSourceEntries(yamlText).keys());
}

function isManifestSyncedPath(path, manifestSources = new Set()) {
  const cleanPath = String(path || '').trim().replace(/^\.\//, '');
  return Boolean(cleanPath) && manifestSources.has(cleanPath);
}

function resolveManifestSyncedSource(path, manifestSourceEntries = new Map()) {
  const cleanPath = String(path || '').trim().replace(/^\.\//, '');
  if (!cleanPath) return null;
  const entry = manifestSourceEntries.get(cleanPath);
  if (entry && !isManifestDirectoryEntry(entry, cleanPath)) {
    return {
      ...entry,
      sourcePath: entry.sourceTree === 'template'
        ? `templates/consumer-repo/${entry.source}`
        : entry.source,
    };
  }
  if (!isSafeRelativeManifestPath(cleanPath)) return null;
  let bestMatch = null;
  for (const [key, candidate] of manifestSourceEntries.entries()) {
    if (!isManifestDirectoryEntry(candidate, key)) continue;
    const targetPrefix = stripManifestDirectorySlashes(candidate.target || key);
    const sourcePrefix = stripManifestDirectorySlashes(candidate.source);
    if (!isSafeRelativeManifestPath(targetPrefix) || !isSafeRelativeManifestPath(sourcePrefix)) continue;
    if (cleanPath === targetPrefix) return null;
    if (!cleanPath.startsWith(`${targetPrefix}/`)) continue;
    const relativePath = cleanPath.slice(targetPrefix.length + 1);
    if (!isSafeRelativeManifestPath(relativePath)) continue;
    if (!bestMatch || targetPrefix.length > bestMatch.targetPrefix.length) {
      bestMatch = { entry: candidate, targetPrefix, sourcePrefix, relativePath };
    }
  }
  if (!bestMatch) return null;
  const resolvedSource = `${bestMatch.sourcePrefix}/${bestMatch.relativePath}`;
  return {
    ...bestMatch.entry,
    isDirectory: true,
    sourcePath: bestMatch.entry.sourceTree === 'template'
      ? `templates/consumer-repo/${resolvedSource}`
      : resolvedSource,
  };
}

function normalizeActiveReviewThreads(reviewThreads = [], reviewerProfiles = []) {
  const syncBotLogins = syncBotReviewerLogins(reviewerProfiles);
  return (reviewThreads || [])
    .filter((thread) => thread && !thread.isResolved && !thread.isOutdated)
    .map((thread) => {
      const comments = thread.comments?.nodes || thread.comments || [];
      const firstComment = comments[0] || {};
      const authors = comments.map((comment) => comment.author?.login || comment.user?.login || '');
      const author = authors[0] || thread.author?.login || '';
      return {
        id: thread.id || '',
        path: String(thread.path || firstComment.path || '').trim(),
        author: String(author).trim(),
        botAuthored: comments.length > 0
          && authors.every((commentAuthor) => syncBotLogins.has(normalizeLogin(commentAuthor))),
      };
    });
}

const FINDING_DISPOSITION_SCHEMA = 'sync-finding-disposition/v1';
const SYNC_FINDING_DISPOSITION_ACTORS = Object.freeze(['stranske', 'stranske-automation-bot']);
const FINDING_DISPOSITION_MARKER = /^<!-- sync-finding-disposition:v1 (\{[^]*\}) -->$/;

// Hash the actual finding and conversation, not merely its path or reviewer.
// A new/edited reply invalidates a previously recorded causal classification.
function syncFindingFingerprint(thread) {
  return require('crypto').createHash('sha256').update(JSON.stringify({
    id: thread.id, path: thread.path,
    comments: (thread.comments?.nodes || []).map((comment) => ({
      id: comment.id, body_sha256: typeof comment.body === 'string'
        ? require('crypto').createHash('sha256').update(comment.body).digest('hex') : comment.body_sha256,
      updatedAt: comment.updatedAt,
      author: comment.author?.login,
    })),
  })).digest('hex');
}

function parseSyncFindingDisposition(comment) {
  const match = String(comment?.body || '').trim().match(FINDING_DISPOSITION_MARKER);
  if (!match) return null;
  try { return JSON.parse(match[1]); } catch (_) { return null; }
}

function hasCompleteSyncFindingBinding(binding) {
  return Boolean(binding && /^[\w.-]+\/[\w.-]+$/.test(binding.repository || '')
    && Number.isInteger(binding.pr) && binding.pr > 0
    && /^[a-f0-9]{40}$/.test(binding.head_sha || '')
    && /^[a-f0-9]{40}$/.test(binding.source_commit || '')
    && binding.plan_id && binding.delivery_generation);
}

// comments and handoffs must be authenticated API snapshots, collected by the
// executor. Never populate them from fields inside a disposition record itself.
function evaluateSyncFindingDispositions({
  binding = {}, reviewThreads = [], activeReviewThreadCount,
  comments = [], handoffs = [], trustedActors = SYNC_FINDING_DISPOSITION_ACTORS,
  evidenceComplete = activeReviewThreadCount === 0,
  now = Date.now(), evidenceFormat = 'full',
} = {}) {
  const count = activeReviewThreadCount;
  const active = Array.isArray(reviewThreads) ? reviewThreads.filter(
    (thread) => thread && thread.isResolved === false && thread.isOutdated === false,
  ) : [];
  const errors = [];
  // Active-debt exemptions need an explicit complete-read receipt. Retain the
  // legacy empty-read path, which has no classification exemption to validate.
  if (evidenceComplete !== true || !Number.isInteger(count) || count < 0
    || !Array.isArray(reviewThreads) || active.length !== count
    || reviewThreads.some((thread) => typeof thread?.isResolved !== 'boolean'
      || typeof thread?.isOutdated !== 'boolean')) errors.push('review_evidence_incomplete');
  if (count > 0 && !hasCompleteSyncFindingBinding(binding)) errors.push('delivery_binding_incomplete');
  const ids = active.map((thread) => thread.id);
  if (new Set(ids).size !== ids.length) errors.push('duplicate_finding_identity');
  if (!Array.isArray(comments) || !Array.isArray(handoffs) || !Array.isArray(trustedActors)) {
    errors.push('classification_evidence_incomplete');
  }
  const sourceComments = Array.isArray(comments) ? comments : [];
  const sourceHandoffs = Array.isArray(handoffs) ? handoffs : [];
  const trusted = new Set((Array.isArray(trustedActors) ? trustedActors : []).map(normalizeLogin));
  const findings = active.map((thread) => {
    const finding = { thread_id: thread.id, path: thread.path,
      author: thread.comments?.nodes?.[0]?.author?.login || '',
      url: thread.comments?.nodes?.[0]?.url || '', disposition: 'unknown', errors: [] };
    if (!thread.id || !thread.path || thread.comments?.pageInfo?.hasNextPage !== false
      || !Array.isArray(thread.comments?.nodes) || thread.comments.nodes.length === 0
      || thread.comments.nodes.some((comment) => !comment?.id
        || (typeof comment.body !== 'string' && !(evidenceFormat === 'compact/v1'
          && /^[a-f0-9]{64}$/.test(comment.body_sha256 || '')))
        || !comment.author?.login || !comment.url || !Number.isFinite(Date.parse(comment.updatedAt)))) {
      finding.errors.push('finding_conversation_incomplete');
      return finding;
    }
    const candidates = sourceComments.map((comment) => ({ comment, record: parseSyncFindingDisposition(comment) }))
      .filter(({ record }) => record?.thread_id === thread.id && record.head_sha === binding.head_sha);
    if (candidates.length !== 1) {
      finding.errors.push(candidates.length ? 'conflicting_dispositions' : 'classification_missing_or_stale');
      return finding;
    }
    const { comment, record } = candidates[0];
    finding.record = record;
    finding.authority_url = comment.html_url;
    const commentUrl = `https://github.com/${binding.repository}/pull/${binding.pr}#issuecomment-${comment.id}`;
    if (!trusted.has(normalizeLogin(comment.user?.login)) || comment.html_url !== commentUrl
      || !Number.isFinite(Date.parse(comment.updated_at))
      || record.schema !== FINDING_DISPOSITION_SCHEMA) finding.errors.push('untrusted_provenance');
    for (const key of ['repository', 'pr', 'head_sha', 'source_commit', 'plan_id', 'delivery_generation']) {
      if (record[key] !== binding[key]) finding.errors.push(`binding_mismatch:${key}`);
    }
    if (record.thread_fingerprint !== syncFindingFingerprint(thread)) finding.errors.push('finding_changed');
    if (!Number.isFinite(Date.parse(record.expires_at)) || Date.parse(record.expires_at) <= now) {
      finding.errors.push('classification_expired');
    }
    if (typeof record.rationale !== 'string' || record.rationale.trim().length < 20
      || typeof record.remediation_owner !== 'string' || !record.remediation_owner.trim()
      || !Array.isArray(record.evidence_urls) || !record.evidence_urls.length
      || record.evidence_urls.some((url) => typeof url !== 'string'
        || !/^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\//.test(url))) {
      finding.errors.push('causal_evidence_or_owner_missing');
    }
    if (!['shared-source', 'sync-caused', 'unrelated', 'unknown'].includes(record.disposition)) {
      finding.errors.push('invalid_disposition');
    }
    if (record.disposition === 'unrelated') {
      const localIssue = `https://github.com/${binding.repository}/issues/`;
      const matching = sourceHandoffs.filter((issue) => issue?.html_url === record.handoff_url);
      const issue = matching[0];
      if (!String(record.handoff_url || '').startsWith(localIssue)
        || !/^[1-9]\d*$/.test(String(record.handoff_url || '').slice(localIssue.length))
        || matching.length !== 1 || !issue || issue.pull_request || issue.state !== 'open'
        || !issue.title || !Array.isArray(issue.assignees)
        || !issue.assignees.some((assignee) => normalizeLogin(assignee.login)
          === normalizeLogin(record.remediation_owner))) finding.errors.push('durable_local_handoff_unverified');
      else finding.handoff = issue;
    }
    if (!finding.errors.length) finding.disposition = record.disposition;
    return finding;
  });
  const unknown = findings.filter((finding) => finding.disposition === 'unknown');
  const blocking = findings.filter((finding) => finding.disposition !== 'unrelated');
  const nonblocking = findings.filter((finding) => finding.disposition === 'unrelated');
  const dispositionThreadIds = {
    'shared-source': findings.filter((finding) => finding.disposition === 'shared-source')
      .map((finding) => finding.thread_id),
    'sync-caused': findings.filter((finding) => finding.disposition === 'sync-caused')
      .map((finding) => finding.thread_id),
    unrelated: nonblocking.map((finding) => finding.thread_id),
    unknown: unknown.map((finding) => finding.thread_id),
  };
  const aggregates = {
    blocking: blocking.length,
    nonblocking: nonblocking.length,
    unknown: unknown.length,
    by_disposition: {
      'shared-source': dispositionThreadIds['shared-source'].length,
      'sync-caused': dispositionThreadIds['sync-caused'].length,
      unrelated: dispositionThreadIds.unrelated.length,
      unknown: dispositionThreadIds.unknown.length,
    },
  };
  return { schema: 'sync-finding-evaluation/v1', binding, raw_active_count: count,
    blocked: errors.length > 0 || blocking.length > 0, errors, findings, aggregates,
    disposition_thread_ids: dispositionThreadIds,
    blocking_thread_ids: blocking.map((finding) => finding.thread_id),
    nonblocking_thread_ids: nonblocking.map((finding) => finding.thread_id),
    unknown_thread_ids: unknown.map((finding) => finding.thread_id),
    unrelated_handoffs: nonblocking
      .map((finding) => ({ thread_id: finding.thread_id, owner: finding.record.remediation_owner,
        url: finding.record.handoff_url })),
  };
}

// Full finding text remains in the executor's artifact. Dispatch transports
// content digests and only API fields the same evaluator actually consumes.
function compactSyncFindingEvidence(packet) {
  if (!packet) return packet;
  if (!Array.isArray(packet.reviewThreads) || !Array.isArray(packet.comments)
    || !Array.isArray(packet.handoffs)
    || packet.reviewThreads.some((thread) => !Array.isArray(thread?.comments?.nodes))) {
    return { evidenceComplete: false, evidenceFormat: 'compact/v1', error: 'incomplete_finding_packet' };
  }
  const result = { binding: packet.binding, evidenceComplete: packet.evidenceComplete,
    evidenceFormat: 'compact/v1',
    reviewThreads: (packet.reviewThreads || []).map((thread) => ({
      id: thread.id, path: thread.path, isResolved: thread.isResolved, isOutdated: thread.isOutdated,
      comments: { pageInfo: thread.comments?.pageInfo,
        nodes: (thread.comments?.nodes || []).map((comment) => ({ id: comment.id,
          body_sha256: typeof comment.body === 'string'
            ? require('crypto').createHash('sha256').update(comment.body).digest('hex') : comment.body_sha256,
          updatedAt: comment.updatedAt, author: comment.author, url: comment.url })),
      },
    })),
    comments: (packet.comments || []).map((comment) => ({ id: comment.id, body: comment.body,
      user: { login: comment.user?.login }, html_url: comment.html_url, updated_at: comment.updated_at })),
    handoffs: (packet.handoffs || []).map((issue) => ({ html_url: issue.html_url,
      title: issue.title ? 'present' : '', state: issue.state,
      ...(issue.pull_request ? { pull_request: {} } : {}),
      assignees: issue.assignees?.map((assignee) => ({ login: assignee.login })),
    })),
  };
  if (Buffer.byteLength(JSON.stringify(result), 'utf8') > 16000) {
    result.evidenceComplete = false;
    result.error = 'finding_packet_too_large';
  }
  return result;
}

function classifyReviewBlockedDisposition({
  activeReviewThreadCount,
  reviewThreads = [],
  manifestSources = new Set(),
  reviewerProfiles = [],
  reviewPolicyLoaded = true,
  findingEvidence = null,
} = {}) {
  const emptyAggregates = {
    blocking: 0,
    nonblocking: 0,
    unknown: 0,
    by_disposition: {
      'shared-source': 0,
      'sync-caused': 0,
      unrelated: 0,
      unknown: 0,
    },
  };
  if (!reviewPolicyLoaded) {
    return {
      disposition: 'review-blocked',
      blocker_owner: 'closer',
      next_command: REVIEW_POLICY_UNAVAILABLE_COMMAND,
      raw_active_count: Number.isFinite(Number(activeReviewThreadCount))
        ? Number(activeReviewThreadCount)
        : -1,
      aggregates: emptyAggregates,
    };
  }

  // An absent or malformed count is unknown evidence, never a coerced zero
  // or an unrelated exemption borrowed through boolean/string conversion.
  const reviewThreadCount = activeReviewThreadCount;
  if (!Number.isInteger(reviewThreadCount) || reviewThreadCount < 0) {
    return {
      disposition: 'review-blocked',
      blocker_owner: 'closer',
      next_command: 'retry-review-thread-query',
      raw_active_count: Number.isFinite(reviewThreadCount) ? reviewThreadCount : -1,
      aggregates: emptyAggregates,
    };
  }
  const findingDisposition = evaluateSyncFindingDispositions({
    ...(findingEvidence || {}), reviewThreads: findingEvidence?.reviewThreads || reviewThreads,
    // Evidence carries observations, not permission to replace the source's
    // authority list or replay an earlier classification clock.
    trustedActors: SYNC_FINDING_DISPOSITION_ACTORS, now: Date.now(),
    activeReviewThreadCount: reviewThreadCount,
  });
  // Nonblocking relevance (all verified unrelated, or zero active debt) stays
  // falsy for callers that treat a return as a delivery review block. Raw
  // counts and aggregates remain on findingDisposition for audit consumers.
  if (!findingDisposition.blocked) return null;

  const audit = {
    raw_active_count: findingDisposition.raw_active_count,
    aggregates: findingDisposition.aggregates,
    disposition_thread_ids: findingDisposition.disposition_thread_ids,
    finding_disposition: findingDisposition,
  };
  const activeThreads = normalizeActiveReviewThreads(reviewThreads, reviewerProfiles);
  if (
    activeThreads.length > 0
    && activeThreads.every(
      (thread) => thread.botAuthored && isManifestSyncedPath(thread.path, manifestSources),
    )
  ) {
    return {
      disposition: 'review-blocked',
      blocker_owner: 'maint-71',
      // A bot finding on generated, manifest-synced content is a source
      // repair/re-review gate, not permission to resolve the thread. The
      // exact generated head must remain blocked until regeneration or the
      // originating reviewer explicitly accepts the fix.
      next_command: 'repair-upstream-and-request-reviewer-disposition',
      ...audit,
    };
  }

  return {
    disposition: 'review-blocked',
    blocker_owner: 'closer',
    next_command: 'resolve-active-review-threads',
    ...audit,
  };
}

function classifyGeneratedPr({
  pr = {},
  checkState = {},
  activeReviewThreadCount = 0,
  reviewThreads = [],
  manifestSources = null,
  reviewerProfiles = [],
  reviewPolicyLoaded = true,
  findingEvidence = null,
  now,
} = {}) {
  const record = parseDeliveryRecord(pr.body || '');
  const lane = generatedDeliveryLane(pr?.head?.ref || pr?.headRefName);
  if (!lane) {
    return {
      disposition: 'owner-decision',
      blocker_owner: 'source',
      next_command: 'owner-decision-required',
    };
  }
  if (!record) return {
    disposition: 'owner-decision',
    blocker_owner: 'source',
    next_command: 'attach-or-infer-delivery-record',
  };
  const eligibility = mergeEligibility(record, { now });
  if (eligibility.reason === 'lease_expired') {
    return { disposition: 'expired', blocker_owner: 'maint-71', next_command: 'close-expired-delivery' };
  }
  if (!eligibility.eligible) {
    return { disposition: 'superseded', blocker_owner: 'maint-71', next_command: 'close-or-refresh-delivery' };
  }
  const reviewThreadCount = activeReviewThreadCount;
  if (!reviewPolicyLoaded) {
    return classifyReviewBlockedDisposition({
      activeReviewThreadCount: reviewThreadCount,
      reviewThreads,
      manifestSources: manifestSources || new Set(),
      reviewerProfiles,
      reviewPolicyLoaded,
    });
  }
  if (!Number.isInteger(reviewThreadCount) || reviewThreadCount < 0) {
    return classifyReviewBlockedDisposition({
      activeReviewThreadCount: reviewThreadCount,
      reviewThreads,
      manifestSources: manifestSources || new Set(),
      reviewerProfiles,
      reviewPolicyLoaded,
    });
  }
  {
    const reviewBlock = classifyReviewBlockedDisposition({
      activeReviewThreadCount: reviewThreadCount,
      reviewThreads,
      manifestSources: manifestSources || new Set(),
      reviewerProfiles,
      reviewPolicyLoaded,
      // A packet can be internally valid while belonging to an older head or
      // delivery. Bind pre-seal evaluation to the selected PR, as the final
      // merge collector and canary row validation do at their boundaries.
      findingEvidence: findingEvidence ? {
        ...findingEvidence,
        binding: {
          repository: record.repository, pr: pr.number,
          head_sha: pr.head?.sha || pr.headRefOid,
          source_commit: record.source_commit, plan_id: record.plan_id,
          delivery_generation: record.generation,
        },
      } : null,
    });
    if (reviewBlock) return reviewBlock;
  }
  if (checkState.status === 'checks_pending') {
    return { disposition: 'awaiting-checks', blocker_owner: 'ci', next_command: 'await-required-checks' };
  }
  if (checkState.status === 'checks_failed') {
    const failureScope = String(checkState.failure_scope || '').trim().toLowerCase();
    if (failureScope === 'shared-source' || checkState.shared_source === true) {
      return {
        disposition: 'shared-source-failure',
        blocker_owner: 'source',
        next_command: 'repair-shared-source-and-redeliver',
      };
    }
    return { disposition: 'repo-local-failure', blocker_owner: 'repo', next_command: 'repair-required-checks' };
  }
  return { disposition: 'current', blocker_owner: 'maint-71', next_command: 'merge-current-delivery' };
}

function parseBooleanInput(value, defaultValue = false) {
  if (value === undefined || value === null || String(value).trim() === '') {
    return Boolean(defaultValue);
  }
  const normalized = String(value).trim().toLowerCase();
  if (['true', '1', 'yes', 'y'].includes(normalized)) {
    return true;
  }
  if (['false', '0', 'no', 'n'].includes(normalized)) {
    return false;
  }
  return Boolean(defaultValue);
}

function evaluatePostPushReviewWindow(
  pr = {},
  now = new Date().toISOString(),
  windowMs = POST_PUSH_REVIEW_WINDOW_MS,
) {
  const headSha = String(pr?.head?.sha || '').trim();
  const observedHeadSha = String(
    pr?.head?.observed_sha || pr?.head?.observedSha || '',
  ).trim();
  const observationMatchesHead = Boolean(headSha && observedHeadSha === headSha);
  const pushTimestamps = (
    observationMatchesHead
      ? [pr?.head?.observed_at, pr?.head?.observedAt]
      : []
  )
    .map((value) => new Date(value || '').getTime())
    .filter(Number.isFinite);
  const fallbackTimestamps = [
    pr?.updated_at,
    pr?.updatedAt,
    pr?.created_at,
    pr?.createdAt,
  ]
    .map((value) => new Date(value || '').getTime())
    .filter(Number.isFinite);
  const observedAt = new Date(now).getTime();
  // A producer-recorded exact-head observation is the push-specific anchor. PR
  // updated_at also changes for body edits, labels, comments, and thread
  // resolution; using it after an exact-head observation is available would
  // restart the post-push window without a push. A mismatched/missing head
  // observation falls back conservatively to PR lifecycle timestamps.
  const timestamps = pushTimestamps.length > 0 ? pushTimestamps : fallbackTimestamps;
  if (timestamps.length === 0 || !Number.isFinite(observedAt)) {
    return {
      ready: false,
      reason: 'missing_review_window_timestamp',
      eligible_at: '',
    };
  }
  const anchor = Math.max(...timestamps);
  const eligibleAt = anchor + Number(windowMs);
  const ready = observedAt >= eligibleAt;
  return {
    ready,
    reason: ready ? 'review_window_elapsed' : 'review_window_pending',
    anchor_at: new Date(anchor).toISOString(),
    eligible_at: new Date(eligibleAt).toISOString(),
  };
}

function normalizeReviewerId(value) {
  return String(value || '')
    .trim()
    .toLowerCase()
    .replace(/\[bot\]$/, '');
}

function reviewerProfileForLogin(login, reviewerProfiles = []) {
  const normalizedLogin = normalizeReviewerId(login);
  return (reviewerProfiles || []).find((profile) =>
    (profile.logins || []).some((candidate) => normalizeReviewerId(candidate) === normalizedLogin),
  )?.id || '';
}

function reviewerStatusLineMatches(body = '', patterns = []) {
  const statusLines = String(body || '')
    .split(/\r?\n/)
    .map((line) => line
      .trim()
      .replace(/^(?:[>\s]*[-*#`_:]+|[>\s]*[⚠️ℹ️🚫⏭️]+)\s*/u, '')
      .toLowerCase())
    .filter(Boolean);
  return (patterns || []).some((pattern) => {
    const literal = String(pattern || '').trim().toLowerCase();
    if (!literal) return false;
    return statusLines.some((line) => (
      line === literal
      || line.startsWith(`${literal}:`)
      || line.startsWith(`${literal} -`)
      || line.startsWith(`${literal} —`)
      || line.startsWith(`${literal}.`)
      || line.startsWith(`${literal} because `)
      || line.startsWith(`${literal} due to `)
      || line.startsWith(`${literal} for `)
    ));
  });
}

function isReviewerCapacitySignal(body = '', capacityPatterns = []) {
  return reviewerStatusLineMatches(body, capacityPatterns);
}

function isReviewerNonResponseSignal(body = '', nonResponsePatterns = []) {
  return reviewerStatusLineMatches(body, nonResponsePatterns);
}

function generatedPrsForSyncSelector(prs = [], syncHash = '') {
  const normalized = normalizeSyncHash(syncHash);
  if (!normalized) return prs;
  if (normalized === DEV_TOOL_SYNC_SELECTOR) {
    return prs.filter((pr) => generatedDeliveryLane(pr?.head?.ref) === 'dev-tool-sync');
  }
  // A sync hash names a sync/workflows-* branch. Dev-tool deliveries share
  // Maint 71 but are a separate generated lane; their presence must not turn
  // an otherwise complete workflow-delivery pass into target_missing.
  return prs.filter((pr) => generatedDeliveryLane(pr?.head?.ref) === 'sync');
}

function evaluateReviewerSettlement({
  reviewStartedAt = '',
  now = new Date().toISOString(),
  configuredReviewers = [],
  respondedReviewers = [],
  unavailableReviewers = [],
  minimumResponses = 1,
  quietPeriodMs = POST_PUSH_REVIEW_WINDOW_MS,
  maxWaitMs = 15 * 60 * 1000,
} = {}) {
  const startedAt = new Date(reviewStartedAt).getTime();
  const observedAt = new Date(now).getTime();
  if (!Number.isFinite(startedAt) || !Number.isFinite(observedAt)) {
    return { ready: false, reason: 'missing_review_started_at', eligible_at: '' };
  }
  const configured = new Set((configuredReviewers || []).map(normalizeReviewerId).filter(Boolean));
  const responded = new Set((respondedReviewers || []).map(normalizeReviewerId).filter(Boolean));
  const unavailable = new Set((unavailableReviewers || []).map(normalizeReviewerId).filter(Boolean));
  const parsedQuietPeriodMs = Number(quietPeriodMs);
  const parsedMaxWaitMs = Number(maxWaitMs);
  const parsedMinimumResponses = Number(minimumResponses);
  const safeQuietPeriodMs = Number.isFinite(parsedQuietPeriodMs) && parsedQuietPeriodMs >= 0
    ? parsedQuietPeriodMs
    : POST_PUSH_REVIEW_WINDOW_MS;
  const safeMaxWaitMs = Number.isFinite(parsedMaxWaitMs) && parsedMaxWaitMs >= 0
    ? parsedMaxWaitMs
    : 15 * 60 * 1000;
  const safeMinimumResponses = Number.isFinite(parsedMinimumResponses) && parsedMinimumResponses >= 0
    ? parsedMinimumResponses
    : 1;
  const quietEligibleAt = startedAt + safeQuietPeriodMs;
  const timeoutEligibleAt = startedAt + Math.max(safeMaxWaitMs, safeQuietPeriodMs);
  if (observedAt < quietEligibleAt) {
    return {
      ready: false,
      reason: 'review_quiet_period_pending',
      eligible_at: new Date(quietEligibleAt).toISOString(),
      responded: [...responded].sort(),
      unavailable: [...unavailable].sort(),
    };
  }
  if (responded.size >= safeMinimumResponses) {
    return {
      ready: true,
      reason: 'review_quorum_met',
      degraded: false,
      responded: [...responded].sort(),
      unavailable: [...unavailable].sort(),
    };
  }
  const everyConfiguredUnavailable = configured.size > 0
    && [...configured].every((reviewer) => unavailable.has(reviewer));
  if (everyConfiguredUnavailable) {
    return {
      ready: true,
      reason: 'review_capacity_degraded',
      degraded: true,
      responded: [...responded].sort(),
      unavailable: [...unavailable].sort(),
    };
  }
  if (observedAt >= timeoutEligibleAt) {
    return {
      ready: true,
      reason: 'review_timeout_degraded',
      degraded: true,
      responded: [...responded].sort(),
      unavailable: [...unavailable].sort(),
    };
  }
  return {
    ready: false,
    reason: 'review_quorum_pending',
    eligible_at: new Date(timeoutEligibleAt).toISOString(),
    responded: [...responded].sort(),
    unavailable: [...unavailable].sort(),
  };
}

function requiresStrictGateBranchUpdate({ pr = {}, requiredContexts = [], willMerge = false } = {}) {
  const requiredCount = requiredContexts instanceof Set
    ? requiredContexts.size
    : Array.isArray(requiredContexts)
      ? requiredContexts.length
      : 0;
  return Boolean(
    willMerge
    && requiredCount > 0
    && String(pr.mergeable_state || '').toLowerCase() === 'behind'
  );
}

function isBlockingSyncSystemFailure(status) {
  return [
    'branch_update_failed',
    'delivery_promotion_evidence_missing',
    'error',
    'head_commit_unverified',
    'merge_failed',
    'pr_refresh_failed',
    'stale_close_failed',
    'target_missing',
  ].includes(status);
}

function commitSignatureAllowsMerge(signature = {}) {
  return Boolean(
    signature?.isValid === true
    && signature?.state === 'VALID'
  );
}

function collectDeletableSyncBranches({
  branches = [],
  openPullRequests = [],
  closedPullRequests = [],
} = {}) {
  const openBranches = new Set(
    (openPullRequests || [])
      .map((pr) => branchNameFromRef(pr?.head?.ref || pr?.headRefName || pr?.branch))
      .filter(isGeneratedDeliveryBranchName),
  );
  const closedBranches = new Set(
    (closedPullRequests || [])
      .map((pr) => branchNameFromRef(pr?.head?.ref || pr?.headRefName || pr?.branch))
      .filter(isGeneratedDeliveryBranchName),
  );

  return (branches || [])
    .map((branch) => branchNameFromRef(branch?.name || branch?.ref || branch))
    .filter(isGeneratedDeliveryBranchName)
    .filter((branch) => !openBranches.has(branch))
    .filter((branch) => closedBranches.has(branch))
    .sort();
}

function normalizeStringSet(values) {
  if (!values) {
    return new Set();
  }
  const items = values instanceof Set ? [...values] : values;
  if (!Array.isArray(items)) {
    return new Set();
  }
  return new Set(items.map((value) => String(value || '').trim()).filter(Boolean));
}

function checkRunTimestamp(check) {
  const timestamp = new Date(
    check?.started_at || check?.completed_at || check?.created_at || 0,
  ).getTime();
  return Number.isFinite(timestamp) ? timestamp : 0;
}

function latestCheckRunsByName(checkRuns = []) {
  const orderedChecks = [...(checkRuns || [])].sort(
    (a, b) => checkRunTimestamp(b) - checkRunTimestamp(a),
  );
  const latestChecksByName = new Map();
  for (const check of orderedChecks) {
    const name = String(check?.name || '').trim();
    if (name && !latestChecksByName.has(name)) {
      latestChecksByName.set(name, check);
    }
  }
  return [...latestChecksByName.values()];
}

function isFallbackDeniedCheck(checkName, fallbackDenylist) {
  return [...fallbackDenylist].some((deniedName) => checkName.includes(deniedName));
}

function rulesetRefPatternMatches(pattern, branch) {
  const normalizedPattern = String(pattern || '').trim();
  const normalizedBranch = branchNameFromRef(branch);
  if (!normalizedPattern || !normalizedBranch) return false;
  if (normalizedPattern === '~ALL' || normalizedPattern === '~DEFAULT_BRANCH') return true;
  const ref = `refs/heads/${normalizedBranch}`;
  if (normalizedPattern === normalizedBranch || normalizedPattern === ref) return true;
  const globPattern = normalizedPattern.startsWith('refs/')
    ? normalizedPattern
    : `refs/heads/${normalizedPattern}`;
  const escaped = globPattern
    .replace(/[.+^${}()|[\]\\]/g, '\\$&')
    .replace(/\*\*/g, '\u0000')
    .replace(/\*/g, '[^/]*')
    .replace(/\?/g, '[^/]')
    .replace(/\u0000/g, '.*');
  return new RegExp(`^${escaped}$`).test(ref);
}

function requiredContextsFromRulesets(rulesets = [], branch = '') {
  const requiredContexts = new Set();
  for (const ruleset of rulesets || []) {
    if (String(ruleset?.enforcement || '').toLowerCase() !== 'active') continue;
    const refName = ruleset?.conditions?.ref_name || {};
    const excludes = Array.isArray(refName.exclude) ? refName.exclude : [];
    if (excludes.some((pattern) => rulesetRefPatternMatches(pattern, branch))) continue;
    const includes = Array.isArray(refName.include) ? refName.include : [];
    if (
      includes.length > 0 &&
      !includes.some((pattern) => rulesetRefPatternMatches(pattern, branch))
    ) {
      continue;
    }
    for (const rule of ruleset.rules || []) {
      if (rule?.type !== 'required_status_checks') continue;
      for (const check of rule?.parameters?.required_status_checks || []) {
        const contextName = String(check?.context || '').trim();
        if (contextName) requiredContexts.add(contextName);
      }
    }
  }
  return requiredContexts;
}

function selectSyncPrGatingChecks({
  checkRuns = [],
  requiredContexts = [],
  fallbackDenylist = [],
} = {}) {
  const requiredContextSet = normalizeStringSet(requiredContexts);
  const fallbackDenylistSet = normalizeStringSet(fallbackDenylist);
  const latestChecks = latestCheckRunsByName(checkRuns);
  return requiredContextSet.size > 0
    ? latestChecks.filter((check) => requiredContextSet.has(String(check?.name || '').trim()))
    : latestChecks.filter(
        (check) => !isFallbackDeniedCheck(String(check?.name || ''), fallbackDenylistSet),
      );
}

// Workflows-owned / template-propagated gates. Consumer app test names stay repo-local.
// Keep these identities deliberately narrow: an aggregate Gate only reports that a
// consumer required context failed; it does not identify the failed Gate leg.
const SHARED_SOURCE_CHECK_RE =
  /^(?:health\s+\d+(?:\s|$)|consumer\s+sync(?:\s|$)|sync\s+templates?(?:\s|$))/i;

function isSharedSourceFailedCheck(check = {}) {
  const name = String(check?.name || check?.context || '').trim();
  const explicitScope = String(check?.failure_scope || check?.source || '').trim().toLowerCase();
  return check?.shared_source === true ||
    explicitScope === 'shared-source' ||
    (Boolean(name) && SHARED_SOURCE_CHECK_RE.test(name));
}

// A consumer declares the checks every generated delivery must pass in the file
// its Gate summary already reads for "required contexts". Branch protection is
// the owner's setting and also binds direct pushes to main; this file is the
// consumer's own, so it is the place a repo opts its CI into delivery gating.
const CONSUMER_REQUIRED_CONTEXTS_PATH = '.github/config/required-contexts.json';

// Three states, never one sentinel for two meanings: no file is "none", a file
// that cannot be read as a list of names is "unparseable", and a readable file
// is "declared" even when its list is empty.
function parseConsumerRequiredContexts(text) {
  let payload;
  try {
    payload = JSON.parse(String(text || ''));
  } catch (error) {
    return { state: 'unparseable', contexts: new Set(), error: `invalid JSON: ${error.message}` };
  }
  let names = payload;
  if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
    names = Array.isArray(payload.required_contexts) ? payload.required_contexts : payload.contexts;
  }
  if (!Array.isArray(names) || names.some((name) => typeof name !== 'string')) {
    return {
      state: 'unparseable',
      contexts: new Set(),
      error: 'expected a list of check names, or an object with a required_contexts list',
    };
  }
  return { state: 'declared', contexts: normalizeStringSet(names), error: '' };
}

// GitHub enforces neither presence nor success of a declared context, so this
// is Maint 71's own rule. A declared check that FAILED blocks, and one still
// running is awaited. A declared check with no run blocks even after every
// Actions run settles. The never-started diagnosis identifies a path filter,
// renamed job or held workflow for owner repair; it never waives presence.
function isGitHubActionsCheckRun(check) {
  return String(check?.app?.slug || '').trim() === 'github-actions';
}

function classifyDeclaredContexts({ checkRuns = [], declaredContexts = [] } = {}) {
  const latestChecks = latestCheckRunsByName(checkRuns);
  const latestByName = new Map(
    latestChecks.map((check) => [String(check?.name || '').trim(), check]),
  );
  const actionsStillRunning = latestChecks.some(
    (check) => isGitHubActionsCheckRun(check) && check?.status !== 'completed',
  );
  const allowedConclusions = new Set(['success', 'skipped', 'neutral']);
  const failed = [];
  const pending = [];
  const neverStarted = [];
  const passed = [];
  for (const name of [...normalizeStringSet(declaredContexts)].sort()) {
    const check = latestByName.get(name);
    if (!check) {
      if (actionsStillRunning) {
        pending.push({ name, status: 'not_started' });
      } else {
        neverStarted.push(name);
      }
    } else if (check.status !== 'completed') {
      pending.push(check);
    } else if (!allowedConclusions.has(String(check.conclusion || '').toLowerCase())) {
      failed.push(check);
    } else {
      passed.push(name);
    }
  }
  return { passed, failed, pending, neverStarted };
}

function describeConsumerDeclaredContexts({ declared = {}, classification = {} } = {}) {
  const where = CONSUMER_REQUIRED_CONTEXTS_PATH;
  if (declared.state === 'none') return `Consumer-declared delivery checks: none (${where} absent)`;
  if (declared.state === 'unparseable') {
    return `Consumer-declared delivery checks: MERGE BLOCKED, ${where} is unreadable ` +
      `(${declared.error || 'unknown error'})`;
  }
  const outcome = classification.declared_contexts || {};
  const passed = outcome.passed || [];
  const failed = outcome.failed || [];
  const pending = outcome.pending || [];
  const neverStarted = outcome.never_started || [];
  const alsoRequired = outcome.also_required || [];
  const total = passed.length + failed.length + pending.length + neverStarted.length;
  const parts = [];
  if (failed.length) parts.push(`${failed.length} failed: ${failed.join(', ')}`);
  if (pending.length) parts.push(`${pending.length} running: ${pending.join(', ')}`);
  if (neverStarted.length) {
    parts.push(`${neverStarted.length} never started, merge blocked: ${neverStarted.join(', ')}`);
  }
  if (alsoRequired.length) parts.push(`${alsoRequired.length} also required, gated as required`);
  const verdict = total === 0
    ? `${where} declares 0 beyond the required checks`
    : `${passed.length} of ${total} passed`;
  const tail = failed.length || pending.length || neverStarted.length ? '' : ' (all satisfied)';
  return `Consumer-declared delivery checks: ${verdict}${tail}` +
    (parts.length ? `; ${parts.join('; ')}` : '');
}

function classifySyncPrChecks({
  checkRuns = [],
  requiredContexts = [],
  fallbackDenylist = [],
  declaredContexts = [],
} = {}) {
  const gatingChecks = selectSyncPrGatingChecks({
    checkRuns,
    requiredContexts,
    fallbackDenylist,
  });
  const allowedConclusions = new Set(['success', 'skipped', 'neutral']);
  // A declared name that the required set already gates keeps the required
  // rule. Only the rest is judged by the declared rule, and the decision and
  // the report both read that one result, so they cannot disagree.
  const gatedNames = new Set([
    ...normalizeStringSet(requiredContexts),
    ...gatingChecks.map((check) => String(check?.name || '').trim()),
  ]);
  const declaredNames = [...normalizeStringSet(declaredContexts)].sort();
  const declared = classifyDeclaredContexts({
    checkRuns,
    declaredContexts: declaredNames.filter((name) => !gatedNames.has(name)),
  });
  const failed = gatingChecks.filter((check) => {
    if (check?.status !== 'completed') {
      return false;
    }
    return !allowedConclusions.has(String(check?.conclusion || '').toLowerCase());
  }).concat(declared.failed);
  const pending = gatingChecks
    .filter((check) => check?.status !== 'completed')
    .concat(declared.pending);
  const declared_contexts = {
    passed: declared.passed,
    failed: declared.failed.map((check) => check.name),
    pending: declared.pending.map((check) => check.name),
    never_started: declared.neverStarted,
    also_required: declaredNames.filter((name) => gatedNames.has(name)),
  };

  if (failed.length > 0) {
    const failure_scope = failed.some(isSharedSourceFailedCheck) ? 'shared-source' : 'repo-local';
    return { status: 'checks_failed', failure_scope, failed, pending: [], declared_contexts };
  }
  if (pending.length > 0) {
    return { status: 'checks_pending', failed: [], pending, declared_contexts };
  }
  // A settled workflow with a missing declared result is UNKNOWN, not PASS.
  // Retain never_started as durable diagnosis; only an actual result clears it.
  if (declared.neverStarted.length > 0) {
    return { status: 'checks_pending', failed: [],
      pending: declared.neverStarted.map((name) => ({ name, status: 'not_started' })),
      declared_contexts };
  }
  return { status: 'ready', failed: [], pending: [], declared_contexts };
}

function sortSyncPrs(prs) {
  return [...(prs || [])].sort((a, b) => {
    const aTime = new Date(a.created_at || a.createdAt || 0).getTime();
    const bTime = new Date(b.created_at || b.createdAt || 0).getTime();
    return aTime - bTime;
  });
}

function isStaleSyncPrCandidate(candidate, active) {
  if (!candidate || !active || candidate.number === active.number) return false;
  const activeBranch = branchNameFromRef(active?.head?.ref);
  const candidateBranch = branchNameFromRef(candidate?.head?.ref);
  const activeLane = generatedDeliveryLane(activeBranch);
  if (!activeLane || generatedDeliveryLane(candidateBranch) !== activeLane) return false;
  if (activeLane === 'dev-tool-sync') return true;

  // Distinct stable delivery branches (candidate vs delivery) represent
  // independent delivery tracks and never supersede each other by age or
  // selector alone.
  if (isStableSyncBranchName(candidateBranch) && candidateBranch !== activeBranch) {
    return false;
  }

  const activePlanId = parseDeliveryRecord(active?.body || '')?.plan_id || '';
  const candidatePlanId = parseDeliveryRecord(candidate?.body || '')?.plan_id || '';
  // When either sync PR carries a delivery record, supersession requires the
  // same plan_id; never infer ownership from age alone across unrelated plans
  // or between leased and unleased deliveries.
  if (activePlanId || candidatePlanId) {
    return Boolean(activePlanId && candidatePlanId && activePlanId === candidatePlanId);
  }

  return true;
}

function selectActiveSyncPr(prs, syncHash = '') {
  const ordered = sortSyncPrs(prs);
  if (normalizeSyncHash(syncHash) === DEV_TOOL_SYNC_SELECTOR) {
    const devToolPrs = ordered.filter(
      (pr) => generatedDeliveryLane(pr?.head?.ref) === 'dev-tool-sync',
    );
    const active = devToolPrs[devToolPrs.length - 1] || null;
    return {
      active,
      stale: active
        ? devToolPrs.filter((pr) => isStaleSyncPrCandidate(pr, active))
        : [],
      expectedBranch: '',
      missingExpected: false,
    };
  }
  const expectedBranch = syncBranchForHash(syncHash);
  if (!expectedBranch) {
    const active = ordered[ordered.length - 1] || null;
    return {
      active,
      stale: active
        ? ordered.filter((pr) => isStaleSyncPrCandidate(pr, active))
        : [],
      expectedBranch: '',
      missingExpected: false,
    };
  }

  const active = ordered.find((pr) => pr.head && pr.head.ref === expectedBranch) || null;
  return {
    active,
    stale: active
      ? ordered.filter((pr) => isStaleSyncPrCandidate(pr, active))
      : [],
    expectedBranch,
    missingExpected: !active,
  };
}

function selectMergeEligibleSyncPr(
  prs,
  { syncHash = '', now, planId = '', repository = '', desiredTreeHash = '' } = {},
) {
  const expectedPlanId = String(planId || '').trim();
  const selection = selectActiveSyncPr(prs, syncHash);
  if (!selection.active) return { ...selection, eligibility: null };
  const record = parseDeliveryRecord(selection.active.body || '');
  // A plan-bound retry owns only that plan. A stable branch may already carry
  // a successor campaign; a mismatch is not proof that the delivery is stale.
  const foreignPlan = Boolean(expectedPlanId && record && record.plan_id !== expectedPlanId);
  if (foreignPlan) {
    return { ...selection, stale: [], deliveryRecord: record, foreignPlan,
      eligibility: { eligible: false, reason: 'plan_mismatch' } };
  }
  if (expectedPlanId) {
    selection.stale = selection.stale.filter(
      (pr) => parseDeliveryRecord(pr.body || '')?.plan_id === expectedPlanId,
    );
  }
  if (!record) {
    const stale = generatedDeliveryLane(selection.active?.head?.ref) === 'dev-tool-sync'
      ? selection.stale
      : [];
    return {
      ...selection,
      stale,
      deliveryRecord: null,
      eligibility: { eligible: false, reason: 'missing_delivery_record' },
    };
  }
  const eligibility = mergeEligibility(record, {
    now, planId: expectedPlanId, repository, desiredTreeHash,
  });
  return { ...selection, deliveryRecord: record, eligibility };
}

function selectLatestMergedSyncPr(
  prs,
  trustedActors = [],
  {
    branch = '',
    planId = '',
    sourceCommit = '',
    prNumber = 0,
    headSha = '',
  } = {},
) {
  const expectedBranch = branchNameFromRef(branch);
  const expectedPlanId = String(planId || '').trim();
  const expectedSourceCommit = String(sourceCommit || '').trim().toLowerCase();
  const expectedHeadSha = String(headSha || '').trim().toLowerCase();
  const expectedPr = Number(prNumber) || 0;
  const mergedRows = (prs || []).filter((pr) => {
    if (
      !Boolean(pr?.merged_at || pr?.mergedAt)
      || !isTrustedGeneratedDeliveryPr(pr, trustedActors)
    ) {
      return false;
    }
    if (expectedBranch && branchNameFromRef(pr?.head?.ref) !== expectedBranch) return false;
    if (expectedPr && Number(pr?.number) !== expectedPr) return false;
    if (
      expectedHeadSha
      && String(pr?.head?.sha || '').trim().toLowerCase() !== expectedHeadSha
    ) {
      return false;
    }
    const record = parseDeliveryRecord(pr.body || '');
    if (expectedPlanId && record?.plan_id !== expectedPlanId) return false;
    if (
      expectedSourceCommit
      && String(record?.source_commit || '').trim().toLowerCase() !== expectedSourceCommit
    ) {
      return false;
    }
    return true;
  });
  return mergedRows.sort((a, b) => {
    const aTime = new Date(a.merged_at || a.mergedAt || a.updated_at || 0).getTime();
    const bTime = new Date(b.merged_at || b.mergedAt || b.updated_at || 0).getTime();
    return bTime - aTime;
  })[0] || null;
}

function selectLatestMergedCandidatePr(
  prs,
  trustedActors = [],
  { planId = '', sourceCommit = '' } = {},
) {
  return selectLatestMergedSyncPr(prs, trustedActors, {
    branch: SYNC_CANDIDATE_BRANCH,
    planId,
    sourceCommit,
  });
}

function campaignAuthorizationRowForRepository(authorization = {}, repository = '') {
  if (authorization?.schema !== 'workflows.sync-campaign-commit-authorization/v1') return null;
  return (authorization.rows || []).find((item) => item.repository === repository) || null;
}

function validateExpectedCandidateIdentity({
  metadata = null,
  deliveryRecord = null,
  expectedPlanId = '',
  expectedPlanScope = 'full',
  expectedScopeBaseSha = '',
  expectedSourceCommit = '',
  repository = '',
} = {}) {
  const expected = {
    planId: String(expectedPlanId || '').trim(),
    planScope: String(expectedPlanScope || '').trim() || 'full',
    scopeBaseSha: String(expectedScopeBaseSha || '').trim().toLowerCase(),
    sourceCommit: String(expectedSourceCommit || '').trim().toLowerCase(),
    repository: String(repository || '').trim(),
  };
  const errors = [];
  if (!expected.planId) errors.push('missing_expected_plan_id');
  if (!expected.sourceCommit) errors.push('missing_expected_source_commit');
  if (!metadata) errors.push('missing_sync_metadata');
  if (!deliveryRecord) errors.push('missing_delivery_record');
  if (errors.length > 0) return { ok: false, errors };

  if (String(metadata.plan_id || '').trim() !== expected.planId) {
    errors.push('metadata_plan_id_mismatch');
  }
  if (String(deliveryRecord.plan_id || '').trim() !== expected.planId) {
    errors.push('delivery_plan_id_mismatch');
  }
  if ((String(metadata.plan_scope || '').trim() || 'full') !== expected.planScope) {
    errors.push('metadata_plan_scope_mismatch');
  }
  if (
    String(metadata.scope_base_sha || '').trim().toLowerCase()
    !== expected.scopeBaseSha
  ) {
    errors.push('metadata_scope_base_sha_mismatch');
  }
  if (
    String(metadata.source_commit || '').trim().toLowerCase()
    !== expected.sourceCommit
  ) {
    errors.push('metadata_source_commit_mismatch');
  }
  if (
    String(metadata.source_sha || '').trim().toLowerCase()
    !== expected.sourceCommit
  ) {
    errors.push('metadata_source_sha_mismatch');
  }
  if (
    String(deliveryRecord.source_commit || '').trim().toLowerCase()
    !== expected.sourceCommit
  ) {
    errors.push('delivery_source_commit_mismatch');
  }
  if (
    expected.repository
    && String(metadata.consumer_repo || '').trim() !== expected.repository
  ) {
    errors.push('metadata_repository_mismatch');
  }
  if (
    expected.repository
    && String(deliveryRecord.repository || '').trim() !== expected.repository
  ) {
    errors.push('delivery_repository_mismatch');
  }
  return { ok: errors.length === 0, errors };
}

function canaryReviewDebtIsBlocking(row) {
  const packet = row.review_disposition;
  // Legacy zero-debt rows need no exemption. An attached snapshot must still
  // agree with the raw count and be complete, including when that count is zero.
  if (row.active_review_thread_count === 0 && packet === undefined) return false;
  const binding = { repository: row.repo, pr: row.pr, head_sha: row.head_sha,
    source_commit: row.source_commit, plan_id: row.plan_id,
    delivery_generation: row.delivery_generation };
  // Empty snapshots carry provenance too. Replacing their binding before
  // checking it would let evidence from another delivery appear current.
  if (!hasCompleteSyncFindingBinding(binding) || !packet?.binding
    || Object.keys(binding).some((key) => packet.binding[key] !== binding[key])) return true;
  return evaluateSyncFindingDispositions({ ...(packet || {}),
    trustedActors: SYNC_FINDING_DISPOSITION_ACTORS, now: Date.now(),
    binding,
    activeReviewThreadCount: row.active_review_thread_count,
    evidenceComplete: packet?.evidenceComplete === true,
  }).blocked;
}

function validateCanaryEvidence(evidence = [], expectedRepos = []) {
  const expected = new Set((expectedRepos || []).map((repo) => String(repo || '').trim()).filter(Boolean));
  const rowsByRepo = new Map();
  const errors = [];
  for (const row of evidence || []) {
    const repo = String(row?.repo || '').trim();
    if (!expected.has(repo)) {
      errors.push(`unexpected_canary_evidence:${repo || '<missing-repo>'}`);
      continue;
    }
    if (rowsByRepo.has(repo)) {
      errors.push(`duplicate_canary_evidence:${repo}`);
      continue;
    }
    rowsByRepo.set(repo, row);
  }
  for (const repo of expected) {
    const row = rowsByRepo.get(repo);
    if (!row) {
      errors.push(`missing_canary_evidence:${repo}`);
      continue;
    }
    if (row.required_check_state !== 'success') {
      errors.push(`required_checks_not_green:${repo}`);
    }
    if (canaryReviewDebtIsBlocking(row)) errors.push(`active_review_debt:${repo}`);
  }
  const planIds = new Set(
    [...rowsByRepo.values()].map((row) => String(row?.plan_id || '').trim()).filter(Boolean),
  );
  if (planIds.size !== 1) {
    errors.push('missing_or_mixed_canary_plan');
  }
  const planScopes = new Set(
    [...rowsByRepo.values()].map((row) => String(row?.plan_scope || 'full').trim()),
  );
  if (planScopes.size !== 1) {
    errors.push('missing_or_mixed_canary_plan_scope');
  }
  const planScope = planScopes.size === 1 ? [...planScopes][0] : '';
  if (planScope && !['full', 'source-delta'].includes(planScope)) {
    errors.push('unsupported_canary_plan_scope');
  }
  let scopeBaseSha = '';
  let sourceCommit = '';
  if (planScope === 'source-delta') {
    const sourceDeltaRows = [...rowsByRepo.values()];
    const missingBase = sourceDeltaRows.some(
      (row) => !String(row?.scope_base_sha || '').trim(),
    );
    const missingSource = sourceDeltaRows.some(
      (row) => !String(row?.source_commit || '').trim(),
    );
    const bases = new Set(
      sourceDeltaRows
        .map((row) => String(row?.scope_base_sha || '').trim())
        .filter(Boolean),
    );
    const sourceCommits = new Set(
      sourceDeltaRows
        .map((row) => String(row?.source_commit || '').trim())
        .filter(Boolean),
    );
    if (missingBase || bases.size !== 1) errors.push('missing_or_mixed_canary_scope_base');
    if (missingSource || sourceCommits.size !== 1) {
      errors.push('missing_or_mixed_canary_source_commit');
    }
    scopeBaseSha = bases.size === 1 ? [...bases][0] : '';
    sourceCommit = sourceCommits.size === 1 ? [...sourceCommits][0] : '';
    const shaPattern = /^[0-9a-f]{40,64}$/i;
    if (scopeBaseSha && !shaPattern.test(scopeBaseSha)) {
      errors.push('invalid_canary_scope_base');
    }
    if (sourceCommit && !shaPattern.test(sourceCommit)) {
      errors.push('invalid_canary_source_commit');
    }
  }
  return {
    ok: errors.length === 0,
    errors,
    plan_id: planIds.size === 1 ? [...planIds][0] : '',
    plan_scope: planScope,
    scope_base_sha: scopeBaseSha,
    source_commit: sourceCommit,
  };
}

function validateSourceDeltaEvidenceBinding({ metadata = {}, deliveryRecord = {}, commitMessage = '' } = {}) {
  if (String(metadata.plan_scope || 'full').trim() !== 'source-delta') {
    return { ok: true, errors: [] };
  }
  const record = deliveryRecord && typeof deliveryRecord === 'object' ? deliveryRecord : {};
  const expected = {
    plan_id: String(metadata.plan_id || '').trim(),
    scope_base_sha: String(metadata.scope_base_sha || '').trim(),
    source_commit: String(metadata.source_commit || metadata.source_sha || '').trim(),
  };
  const errors = [];
  if (!expected.plan_id || expected.plan_id !== String(record.plan_id || '').trim()) {
    errors.push('source_delta_plan_record_mismatch');
  }
  if (
    !expected.source_commit
    || expected.source_commit !== String(record.source_commit || '').trim()
  ) {
    errors.push('source_delta_commit_record_mismatch');
  }
  const immutableFields = {};
  for (const line of String(commitMessage || '').split(/\r?\n/)) {
    const match = line.match(
      /^(Consumer-sync plan ID|Plan scope|Scope base SHA|Source commit):\s*(.+)\s*$/,
    );
    if (match) immutableFields[match[1]] = match[2].trim();
  }
  if (immutableFields['Consumer-sync plan ID'] !== expected.plan_id) {
    errors.push('source_delta_plan_commit_mismatch');
  }
  if (immutableFields['Plan scope'] !== 'source-delta') {
    errors.push('source_delta_scope_commit_mismatch');
  }
  if (immutableFields['Scope base SHA'] !== expected.scope_base_sha) {
    errors.push('source_delta_base_commit_mismatch');
  }
  if (immutableFields['Source commit'] !== expected.source_commit) {
    errors.push('source_delta_source_commit_mismatch');
  }
  return { ok: errors.length === 0, errors };
}

function summarizeResults(results) {
  const counts = {
    no_prs: 0,
    target_missing: 0,
    stale_closed: 0,
    stale_close_failed: 0,
    branch_deleted: 0,
    branch_delete_failed: 0,
    checks_failed: 0,
    checks_pending: 0,
    candidate_evidence_required: 0,
    review_window_pending: 0,
    review_window_started: 0,
    reviewer_settlement_pending: 0,
    delivery_review_not_started: 0,
    delivery_sealed_checks_pending: 0,
    gate_label_fallback: 0,
    delivery_promotion_evidence_missing: 0,
    sealed_head_mismatch: 0,
    stable_base_refresh_required: 0,
    dev_tool_base_refresh_required: 0,
    head_changed: 0,
    head_commit_unverified: 0,
    review_blocked: 0,
    merge_blocked_repository_policy: 0,
    ready: 0,
    dry_run_merge: 0,
    dry_run_review_start: 0,
    dry_run_unrequested_seal: 0,
    dry_run_seal: 0,
    merge_blocked_runtime_ac: 0,
    merged: 0,
    merge_failed: 0,
    delivery_contract_blocked: 0,
    delivery_handoff_repin: 0,
    delivery_plan_handoff: 0,
    evidence_recovered: 0,
    error: 0,
  };
  for (const result of results || []) {
    if (result.gate_request?.mode === 'label-fallback') counts.gate_label_fallback += 1;
    if (Object.prototype.hasOwnProperty.call(counts, result.status)) {
      counts[result.status] += 1;
    }
  }
  return counts;
}

function deriveHandoffCheckState(result = {}) {
  const explicit = String(result.check_state || '').trim();
  if (explicit) return explicit;
  const status = String(result.status || '');
  if (status === 'checks_pending') return 'checks_pending';
  if (
    status === 'candidate_evidence_required'
    || status === 'review_window_pending'
    || status === 'review_window_started'
    || status === 'reviewer_settlement_pending'
    || status === 'delivery_review_not_started'
    || status === 'dry_run_unrequested_seal'
    || status === 'delivery_sealed_checks_pending'
    || status === 'sealed_head_mismatch'
    || status === 'stable_base_refresh_required'
    || status === 'dev_tool_base_refresh_required'
    || status === 'delivery_handoff_repin'
    || status === 'head_changed'
  ) {
    return 'checks_pending';
  }
  if (status === 'checks_failed' || status === 'head_commit_unverified') {
    return 'checks_failed';
  }
  if (
    status === 'ready'
    || status === 'dry_run_merge'
    || status === 'dry_run_seal'
    || status === 'merged'
    || status === 'review_blocked'
    || status === 'merge_blocked_runtime_ac'
  ) {
    return 'ready';
  }
  if (status === 'stale_closed' || status === 'delivery_contract_blocked') {
    return 'not-applicable';
  }
  return status || 'unknown';
}

function deriveHandoffReviewState(result = {}) {
  const explicit = String(result.review_state || '').trim();
  if (explicit) return explicit;
  const status = String(result.status || '');
  const threadCount = Number(result.active_review_thread_count);
  if (status === 'review_blocked' || (Number.isFinite(threadCount) && threadCount > 0)) {
    return 'blocked';
  }
  if (status === 'stale_closed' || status === 'delivery_contract_blocked') {
    return 'not-applicable';
  }
  return 'clear';
}

function continuationLaneForBranch(value) {
  const branch = branchNameFromRef(value);
  if (branch === SYNC_CANDIDATE_BRANCH) return 'candidate';
  if (branch === SYNC_DELIVERY_BRANCH) return 'delivery';
  if (branch.startsWith(DEV_TOOL_SYNC_BRANCH_PREFIX)) return 'dev-tool';
  return '';
}

function continuationKey(record = {}) {
  const crypto = require('node:crypto');
  const fields = [
    record.lane,
    record.repository,
    record.pr,
    record.head_sha,
    record.reason,
    record.resume_after,
    record.plan_id,
  ].map((value) => String(value || '').trim());
  return crypto.createHash('sha256').update(fields.join('\n')).digest('hex').slice(0, 20);
}

function parseResumeAfter(result = {}, observedAt = new Date().toISOString()) {
  const explicit = String(result.review_window_eligible_at || '').trim();
  if (Number.isFinite(Date.parse(explicit))) return new Date(explicit).toISOString();
  const nextCommand = String(result.next_command || '');
  const commandMatch = nextCommand.match(/^rerun-after:(.+)$/);
  if (commandMatch && Number.isFinite(Date.parse(commandMatch[1]))) {
    return new Date(commandMatch[1]).toISOString();
  }
  const observed = Number.isFinite(Date.parse(observedAt))
    ? new Date(observedAt)
    : new Date();
  const delayMinutes = {
    checks_pending: 10,
    delivery_sealed_checks_pending: 5,
    head_changed: 7,
    review_window_pending: 7,
    review_window_started: 7,
    reviewer_settlement_pending: 7,
    stable_base_refresh_required: 10,
    dev_tool_base_refresh_required: 10,
    delivery_handoff_repin: 0,
  }[String(result.status || '')] ?? 10;
  return new Date(observed.getTime() + delayMinutes * 60 * 1000).toISOString();
}

function classifyDeliveryContinuation(result = {}, observedAt = new Date().toISOString()) {
  const status = String(result.status || '');
  const lane = String(result.continuation_lane || '').trim()
    || continuationLaneForBranch(result.branch);
  const terminal = new Set(['merged', 'stale_closed', 'evidence_recovered', 'campaign_prepared']);
  const transient = new Set([
    'candidate_evidence_required',
    'delivery_plan_handoff',
    'checks_pending',
    'delivery_review_not_started',
    'delivery_sealed_checks_pending',
    'head_changed',
    'review_window_pending',
    'review_window_started',
    'reviewer_settlement_pending',
    'stable_base_refresh_required',
    'dev_tool_base_refresh_required',
    'delivery_handoff_repin',
  ]);
  if (terminal.has(status)) {
    return { class: 'terminal', lane, reason: status, resume_after: '' };
  }
  if (lane && transient.has(status)) {
    return {
      class: 'transient',
      lane,
      reason: status,
      resume_after: parseResumeAfter(result, observedAt),
    };
  }
  return { class: 'actionable', lane, reason: status || 'unknown', resume_after: '' };
}

const REFRESHED_SOURCE_ERRORS = new Set([
  'metadata_source_commit_mismatch',
  'metadata_source_sha_mismatch',
  'delivery_source_commit_mismatch',
]);
const CANARY_REFRESH_TITLE = /^Maint 68 canary (?:full|auto|source-delta)\s+source=([a-f0-9]{40}) candidates=(\S+) dry=false(?: drift=[a-f0-9]{64})?(?: guard=delivery-v1)?$/;

// The handoff follows the refresh (owner decision 2026-11-06, Workflows#4466). When the only identity
// errors are the three source fields, the candidate names ONE other source consistently (metadata and
// delivery record agree, so Maint 68 wrote both), and a successful Maint 68 canary run on the default
// branch produced exactly that source for this consumer, the candidate is an accepted refresh that moved
// past the campaign handoff; Maint 82 must re-pin to it instead of Maint 71 refusing every run until the
// daily compile happens to agree. Anything else stays a contract block.
function refreshedSourceRepin({
  metadata = null,
  deliveryRecord = null,
  identityErrors = [],
  expectedPlanId = '',
  expectedPlanScope = 'full',
  expectedScopeBaseSha = '',
  expectedSourceCommit = '',
  repository = '',
  branch = '',
  refreshRuns = [],
  defaultBranch = 'main',
} = {}) {
  // Only a canary-phase candidate is produced by a canary refresh run. A promoted delivery PR with
  // the same three source errors is not re-pinned: a canary run proves nothing about a delivery.
  if (branchNameFromRef(branch) !== SYNC_CANDIDATE_BRANCH) return null;
  if (!metadata || !deliveryRecord) return null;
  if (String(metadata.sync_phase || '').trim() !== 'canary') return null;
  const errors = (Array.isArray(identityErrors) ? identityErrors : []).map((error) => String(error));
  if (errors.length === 0 || !errors.every((error) => REFRESHED_SOURCE_ERRORS.has(error))) return null;
  const refreshed = String(metadata.source_commit || '').trim().toLowerCase();
  if (!/^[a-f0-9]{40}$/.test(refreshed)) return null;
  if (String(metadata.source_sha || '').trim().toLowerCase() !== refreshed) return null;
  if (String(deliveryRecord.source_commit || '').trim().toLowerCase() !== refreshed) return null;
  const expected = String(expectedSourceCommit || '').trim().toLowerCase();
  if (!expected || refreshed === expected) return null;
  const repo = String(repository || '').trim();
  const producer = (Array.isArray(refreshRuns) ? refreshRuns : []).find((run) => {
    const title = String(run?.display_title || '').trim().replace(/\s+/g, ' ');
    const match = title.match(CANARY_REFRESH_TITLE);
    if (!match || match[1] !== refreshed) return false;
    if (run.status !== 'completed' || run.conclusion !== 'success') return false;
    if (String(run.head_branch || '') !== defaultBranch) return false;
    const candidates = match[2] === '*' ? null : match[2].split(',').map((item) => item.trim());
    return candidates === null || !repo || candidates.includes(repo);
  });
  if (!producer) return null;
  return {
    plan_id: String(expectedPlanId || '').trim(),
    plan_scope: String(expectedPlanScope || '').trim() || 'full',
    scope_base_sha: String(expectedScopeBaseSha || '').trim().toLowerCase(),
    source_commit: refreshed,
    repinned_from: expected,
    refresh_run_id: Number(producer.id) || null,
  };
}

function candidateRefreshDecision({ report = {} } = {}) {
  const errors = [];
  if (!['candidate', SYNC_CAMPAIGN_SELECTOR].includes(
    normalizeSyncHash(report?.inputs?.sync_hash),
  )) {
    errors.push('merge report is not a candidate-selector report');
  }
  const repositories = [...new Set((Array.isArray(report?.results) ? report.results : [])
    .filter((result) => (
      branchNameFromRef(result.branch) === SYNC_CANDIDATE_BRANCH
      && ((String(result.status || '') === 'stable_base_refresh_required'
        && String(result.next_command || '') === 'dispatch-maint-68-phase-canary-no-filter')
        || (String(result.status || '') === 'delivery_contract_blocked'
          && String(result.next_command || '') === 'refresh-candidate-from-exact-plan'))
    ))
    .map((result) => `${result.owner || ''}/${result.repo || ''}`.replace(/^\//, ''))
    .filter(Boolean))].sort();
  if (repositories.length === 0) {
    errors.push('candidate report has no stable base refresh request');
  }
  return {
    eligible: errors.length === 0,
    errors,
    repositories,
  };
}

function deliveryRefreshDecision({ report = {}, expectedCanaries = [] } = {}) {
  const errors = [];
  if (!['delivery', SYNC_CAMPAIGN_SELECTOR].includes(
    normalizeSyncHash(report?.inputs?.sync_hash),
  )) {
    errors.push('merge report is not a delivery-selector report');
  }
  const requests = (Array.isArray(report?.results) ? report.results : []).filter((result) => (
    branchNameFromRef(result.branch) === SYNC_DELIVERY_BRANCH
    && String(result.status || '') === 'stable_base_refresh_required'
    && String(result.next_command || '') === 'rerun-maint-68-phase-promote-with-same-evidence'
  ));
  // An empty request list is not missing canary evidence. Validating null
  // evidence here made completed campaign merges look like canary holds.
  if (requests.length === 0) {
    errors.push('delivery report has no stable base refresh request');
    return { eligible: false, errors, plan_id: '', evidence: null, repositories: [] };
  }
  const firstEvidence = requests[0]?.promotion_evidence || null;
  const validation = validateCanaryEvidence(
    Array.isArray(firstEvidence) ? firstEvidence : firstEvidence?.results,
    expectedCanaries,
  );
  errors.push(...validation.errors);
  for (const request of requests) {
    if (String(request.plan_id || '') !== validation.plan_id) {
      errors.push(`${request.owner || ''}/${request.repo || ''}: delivery plan mismatch`);
    }
    const requestEvidence = request.promotion_evidence || null;
    const requestValidation = validateCanaryEvidence(
      Array.isArray(requestEvidence) ? requestEvidence : requestEvidence?.results,
      expectedCanaries,
    );
    if (!requestValidation.ok || requestValidation.plan_id !== validation.plan_id) {
      errors.push(`${request.owner || ''}/${request.repo || ''}: promotion evidence mismatch`);
    }
  }
  return {
    eligible: requests.length > 0 && validation.ok && errors.length === 0,
    errors,
    plan_id: validation.plan_id || '',
    evidence: firstEvidence,
    registeredRepositories: report.inputs?.registered_repos,
    priorNoChangeEvidence: requests[0].campaign_no_change_evidence_json || '',
    repositories: requests
      .map((result) => `${result.owner || ''}/${result.repo || ''}`.replace(/^\//, ''))
      .filter(Boolean)
      .sort(),
  };
}

function devToolBaseRefreshDecision({ report = {} } = {}) {
  const errors = [];
  if (![DEV_TOOL_SYNC_SELECTOR, ''].includes(normalizeSyncHash(report?.inputs?.sync_hash))) {
    errors.push('merge report is not a dev-tool or unscoped report');
  }
  if (report?.inputs?.auto_merge !== true || report?.inputs?.dry_run !== false) {
    errors.push('merge report is not an active merge attempt');
  }
  const requests = (Array.isArray(report?.results) ? report.results : []).filter(
    (result) => String(result.status || '') === 'dev_tool_base_refresh_required'
      && `${result.owner || ''}/${result.repo || ''}`.toLowerCase() !== 'stranske/collab-admin',
  );
  if (requests.length === 0) errors.push('report has no dev-tool base refresh request');
  const repositories = new Set();
  const sources = new Map();
  for (const request of requests) {
    const repository = `${request.owner || ''}/${request.repo || ''}`;
    if (
      request.delivery_lane !== 'dev-tool-sync'
      || !branchNameFromRef(request.branch).startsWith(DEV_TOOL_SYNC_BRANCH_PREFIX)
      || request.blocker_owner !== 'maint-52'
      || request.next_command !== 'dispatch-maint-52-scoped'
      || !/^stranske\/[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(repository)
      || !/^[0-9a-f]{40}$/.test(String(request.source_commit || ''))
    ) {
      errors.push(`${repository}: invalid dev-tool producer handoff`);
      continue;
    }
    repositories.add(repository);
    if (!sources.has(request.source_commit)) sources.set(request.source_commit, new Set());
    sources.get(request.source_commit).add(repository);
  }
  return {
    eligible: requests.length > 0 && errors.length === 0,
    errors,
    repositories: [...repositories].sort(),
    source_requests: [...sources].sort(([left], [right]) => left.localeCompare(right))
      .map(([source_commit, repos]) => ({ source_commit, repositories: [...repos].sort() })),
  };
}

function candidatePromotionDecision({ report = {}, evidence = {}, expectedCanaries = [] } = {}) {
  const rows = Array.isArray(evidence) ? evidence : evidence.results;
  const validation = validateCanaryEvidence(rows, expectedCanaries);
  const errors = [...validation.errors];
  const selector = normalizeSyncHash(report?.inputs?.sync_hash);
  if (!['candidate', SYNC_CAMPAIGN_SELECTOR].includes(selector)) {
    errors.push('merge report is not a candidate or campaign-selector report');
  }
  const results = Array.isArray(report?.results) ? report.results : [];
  for (const repository of expectedCanaries) {
    const row = (Array.isArray(rows) ? rows : []).find((item) => item.repo === repository);
    const terminal = results.some((result) =>
      row && result.plan_id === row.plan_id
      && result.source_commit === row.source_commit
      && result.head_sha === row.head_sha && result.pr === row.pr
      && `${result.owner || ''}/${result.repo || ''}`.replace(/^\//, '') === repository
      && branchNameFromRef(result.branch) === SYNC_CANDIDATE_BRANCH
      && ['campaign_prepared', 'evidence_recovered'].includes(String(result.status || '')),
    );
    if (!terminal) errors.push(`${repository}: candidate was not prepared or recovered`);
  }
  return {
    eligible: validation.ok && errors.length === 0,
    errors,
    plan_id: validation.plan_id || '',
  };
}

function hasBlockingCampaignCheckEvidence(result) {
  const disposition = String(result.delivery_disposition || '').trim().toLowerCase();
  const failureScope = String(result.failure_scope || '').trim().toLowerCase();
  const blockerOwner = String(result.blocker_owner || '').trim().toLowerCase();
  return disposition === 'shared-source-failure'
    || failureScope === 'shared-source'
    || blockerOwner === 'source'
    || (result.status === 'checks_failed' && disposition === 'check-failed');
}

function isCampaignAuthorizationDeferredDeliveryChecksFailure(matches, planId, sourceCommit) {
  const meaningful = matches.filter(
    (result) => String(result.status || '') !== 'consumer_actions_disabled',
  );
  if (meaningful.length === 0) {
    return false;
  }
  return meaningful.every((result) => {
    const status = String(result.status || '');
    if (status !== 'checks_failed' && status !== 'head_commit_unverified') {
      return false;
    }
    if (
      !(Number(result.pr) > 0)
      || String(result.plan_id || '') !== String(planId || '')
      || String(result.source_commit || '') !== String(sourceCommit || '')
      || hasBlockingCampaignCheckEvidence(result)
    ) {
      return false;
    }
    const branch = branchNameFromRef(result.branch);
    if (branch === SYNC_CANDIDATE_BRANCH) {
      return false;
    }
    const disposition = String(result.delivery_disposition || '').toLowerCase();
    const failureScope = String(result.failure_scope || '').toLowerCase();
    const blockerOwner = String(result.blocker_owner || '');
    const repoLocalEvidence = failureScope === 'repo-local'
      || disposition === 'repo-local-failure'
      || blockerOwner === 'repo';
    if (!repoLocalEvidence) {
      return false;
    }
    return branch === SYNC_DELIVERY_BRANCH || branch.startsWith(DEV_TOOL_SYNC_BRANCH_PREFIX);
  });
}

function buildCampaignCommitAuthorization({
  report = {},
  expectedRepositories = [],
  expectedCanaries = [],
  planId = '',
  sourceCommit = '',
  generatedAt = new Date().toISOString(),
} = {}) {
  const errors = [];
  const selector = normalizeSyncHash(report?.inputs?.sync_hash);
  if (selector !== SYNC_CAMPAIGN_SELECTOR) {
    errors.push('merge report is not a campaign-selector report');
  }
  if (!String(planId || '').trim()) errors.push('campaign plan id is missing');
  if (!String(sourceCommit || '').trim()) errors.push('campaign source commit is missing');
  const expected = [...new Set((expectedRepositories || []).map(String).filter(Boolean))].sort();
  const canaries = new Set(
    (Array.isArray(expectedCanaries) ? expectedCanaries : [])
      .map((value) => String(value || '').trim()).filter(Boolean),
  );
  for (const repository of canaries) {
    if (!expected.includes(repository)) errors.push(`${repository}: canary is missing from the campaign roster`);
  }
  const resultRows = Array.isArray(report?.results) ? report.results : [];
  const rows = [];
  const notDelivered = [];
  const notReady = [];
  for (const repository of expected) {
    const matches = resultRows.filter(
      (result) => `${result.owner || ''}/${result.repo || ''}`.replace(/^\//, '') === repository,
    );
    // An unreadable Actions permission is reported as an error and still blocks (#6311).
    if (!canaries.has(repository) && matches.length > 0 && matches.every(
      (result) => String(result.status || '') === 'consumer_actions_disabled',
    )) {
      notDelivered.push({ repository, reason: 'consumer_actions_disabled' });
      continue;
    }
    const actionable = matches.filter((result) => Number(result.pr) > 0);
    const prepared = actionable.find(
      (result) => String(result.status || '') === 'campaign_prepared',
    );
    const alreadyMerged = actionable.find(
      (result) => String(result.status || '') === 'merged',
    );
    const terminalRow = prepared || alreadyMerged;
    if (terminalRow) {
      if (!isStableSyncBranchName(terminalRow.branch)) {
        errors.push(`${repository}: prepared row is not a stable sync branch`);
        continue;
      }
      if (!terminalRow.head_sha || !terminalRow.delivery_generation) {
        errors.push(`${repository}: prepared row lacks exact delivery identity`);
        continue;
      }
      if (planId && String(terminalRow.plan_id || '') !== String(planId)) {
        errors.push(`${repository}: prepared row plan mismatch`);
        continue;
      }
      if (sourceCommit && String(terminalRow.source_commit || '') !== String(sourceCommit)) {
        errors.push(`${repository}: prepared row source mismatch`);
        continue;
      }
      rows.push({
        repository,
        pr: Number(terminalRow.pr),
        branch: branchNameFromRef(terminalRow.branch),
        head_sha: String(terminalRow.head_sha),
        delivery_generation: String(terminalRow.delivery_generation),
      });
      continue;
    }
    const noChange = matches.some(
      (result) => String(result.status || '') === 'campaign_no_change_verified',
    );
    if (noChange && actionable.length === 0) {
      const verified = matches.find(
        (result) => String(result.status || '') === 'campaign_no_change_verified',
      );
      if (
        verified
        && (
          String(verified.plan_id || '') !== String(planId || '')
          || String(verified.source_commit || '') !== String(sourceCommit || '')
        )
      ) {
        errors.push(`${repository}: no-change row source binding mismatch`);
        continue;
      }
      rows.push({ repository, no_change: true });
      continue;
    }
    if (
      !canaries.has(repository)
      && isCampaignAuthorizationDeferredDeliveryChecksFailure(matches, planId, sourceCommit)
    ) {
      notDelivered.push({ repository, reason: 'delivery_checks_failed' });
      continue;
    }
    // An unfinished delivery covers its repository without authorizing its head.
    if (canaries.size > 0 && !canaries.has(repository) && !matches.some(hasBlockingCampaignCheckEvidence)) {
      const unfinished = actionable.find((result) =>
        branchNameFromRef(result.branch) === SYNC_DELIVERY_BRANCH
        && String(result.plan_id || '') === String(planId || '')
        && String(result.source_commit || '') === String(sourceCommit || '')
        && result.status && !isBlockingSyncSystemFailure(result.status)
        && ![
          'stale_closed', 'branch_deleted', 'branch_delete_failed',
          'campaign_no_change_verified', 'consumer_actions_disabled',
          'delivery_contract_blocked', 'delivery_plan_handoff',
          'merge_blocked_repository_policy', 'merge_blocked_runtime_ac',
          'sealed_head_mismatch', 'head_changed', 'unknown', 'no_prs',
          'candidate_evidence_required', 'campaign_authorization_required',
          'closed unmerged', 'cancelled',
        ].includes(String(result.status)),
      );
      if (unfinished) {
        notReady.push({ repository, status: unfinished.status });
        continue;
      }
    }
    const statuses = [...new Set(matches.map((result) => String(result.status || '')))];
    errors.push(`${repository}: campaign is not prepared (${statuses.join(', ') || 'missing'})`);
  }
  return {
    schema: 'workflows.sync-campaign-commit-authorization/v1',
    authorized: errors.length === 0 && rows.length + notDelivered.length + notReady.length === expected.length,
    generated_at: generatedAt,
    plan_id: String(planId || ''),
    source_commit: String(sourceCommit || ''),
    rows,
    not_delivered: notDelivered,
    not_ready: notReady,
    errors,
  };
}

function formatCampaignAuthorizationLogLine(authorization) {
  const notReady = (Array.isArray(authorization?.not_ready) ? authorization.not_ready : [])
    .map((row) => `${row.repository}=${row.status}`);
  const notReadyText = notReady.length ? notReady.join(',') : 'none';
  if (authorization?.authorized) {
    return `Authorized exact-head fleet commit for ${authorization.plan_id}; not_ready=${notReadyText}`;
  }
  const errors = Array.isArray(authorization?.errors) ? authorization.errors.join(', ') : '';
  return `Fleet commit remains held: ${errors}; not_ready=${notReadyText}`;
}

function hasCampaignCommitAuthorization(authorization) {
  return authorization?.schema === 'workflows.sync-campaign-commit-authorization/v1'
    && authorization?.authorized === true
    && Array.isArray(authorization?.rows)
    && authorization.rows.length > 0;
}

function formatCampaignCommitSummary({ report, authorization, expectedRepositories }) {
  const roster = new Set(expectedRepositories);
  const registered = report.inputs?.registered_repos;
  if (!roster.size || !Array.isArray(registered) || !registered.length) {
    return 'Fleet commit preflight: awaiting merge unknown, drainable now 0 (registered roster unavailable).';
  }
  if (roster.size !== new Set(registered).size || registered.some(repo => !roster.has(repo))) {
    return 'Fleet commit preflight: awaiting merge unknown, drainable now 0 (registered roster mismatch).';
  }

  const results = report.results || [];
  const byRepository = new Map(results.map(result => [`${result.owner}/${result.repo}`, result]));
  const notDelivered = (Array.isArray(authorization.not_delivered) ? authorization.not_delivered : [])
    .filter(row => roster.has(row.repository));
  const notReady = (Array.isArray(authorization.not_ready) ? authorization.not_ready : [])
    .filter(row => roster.has(row.repository));
  const coveredRepositories = new Set([
    ...authorization.rows.map(row => row.repository),
    ...notDelivered.map(row => row.repository),
    ...notReady.map(row => row.repository),
  ]);
  const prepared = authorization.rows.filter(row => !row.no_change && results.some(result =>
    result.status === 'campaign_prepared' && `${result.owner}/${result.repo}` === row.repository
    && Number(result.pr) === row.pr && result.head_sha === row.head_sha
    && branchNameFromRef(result.branch) === row.branch
    && result.delivery_generation === row.delivery_generation)).length;
  const noChange = authorization.rows.filter(row => row.no_change).length;
  const merged = authorization.rows.length - prepared - noChange;
  const drainable = authorization.authorized && coveredRepositories.size === roster.size ? prepared : 0;
  const lines = [
    `Fleet commit preflight: awaiting merge ${prepared}/${roster.size}, drainable now ${drainable}/${roster.size}, `
    + `already merged ${merged}, verified no change ${noChange}, not delivered ${notDelivered.length}, `
    + `not ready ${notReady.length}.`,
  ];
  for (const row of notDelivered) {
    if (row.reason === 'delivery_checks_failed') {
      lines.push(
        `- ${row.repository}: not delivered (${row.reason}); owner=repo; next=repair-required-checks`,
      );
    } else {
      lines.push(
        `- ${row.repository}: not delivered (${row.reason}); owner=repository-owner; next=enable-consumer-actions`,
      );
    }
  }
  for (const row of notReady) {
    lines.push(`- ${row.repository}: ${row.status}`);
  }
  if (drainable) lines.push('Drainable heads still require their final exact-head merge check.');
  if (!authorization.authorized) {
    for (const repository of roster) {
      if (coveredRepositories.has(repository)) continue;
      const result = byRepository.get(repository);
      // Earlier reports used a seal-stage placeholder for active review debt.
      const awaitingReviewer = result?.status === 'review_blocked'
        && result.next_command === 'settle-review-and-seal-exact-head';
      const owner = awaitingReviewer ? 'originating-reviewer' : result?.blocker_owner || 'maint-71';
      const next = awaitingReviewer ? 'obtain-exact-reviewer-disposition'
        : result?.next_command || 'recover-exact-plan-repository-evidence';
      const subject = result?.pr ? `${repository}#${result.pr}` : repository;
      lines.push(`- ${subject}: ${result?.status || 'missing exact-plan evidence'}; owner=${owner}; next=${next}`);
    }
    if (coveredRepositories.size === roster.size) {
      lines.push('- Fleet authorization denied; owner=maint-71; next=reconcile-exact-plan-authorization');
    }
  }
  return lines.join('\n');
}

function campaignAuthorizationAllowsMerge({ authorization = {}, result = {} } = {}) {
  if (!hasCampaignCommitAuthorization(authorization)) return false;
  const repository = `${result.owner || ''}/${result.repo || ''}`.replace(/^\//, '');
  const row = (authorization.rows || []).find((item) => item.repository === repository);
  return Boolean(
    row
      && !row.no_change
      && Number(row.pr) === Number(result.pr)
      && branchNameFromRef(row.branch) === branchNameFromRef(result.branch)
      && String(row.head_sha || '') === String(result.head_sha || '')
      && String(row.delivery_generation || '') === String(result.delivery_generation || ''),
  );
}

function buildDeliveryHandoff(result = {}, observedAt = new Date().toISOString()) {
  if (!result.pr) return null;
  const status = String(result.status || '');
  if (result.dry_run && status === 'stale_closed') return null;
  // Branch-delete rows are companions to the merged row; emit one terminal handoff only.
  if (status === 'branch_deleted' || status === 'branch_delete_failed') {
    return null;
  }
  const headSha = String(result.head_sha || '');
  const deliveryGeneration = String(result.delivery_generation || '');
  if (!headSha || !deliveryGeneration) return null;

  let disposition = String(result.delivery_disposition || status || '');
  let blockerOwner = String(result.blocker_owner || '');
  let nextCommand = String(result.next_command || '');
  let checkState = deriveHandoffCheckState(result);
  let reviewState = deriveHandoffReviewState(result);

  // After a successful merge/close, rewrite pre-merge restart fields so consumers
  // do not keep seeing merge-current-delivery for an already-terminal PR.
  if (status === 'merged') {
    disposition = 'merged';
    blockerOwner = 'none';
    nextCommand = 'none';
    checkState = checkState === 'unknown' ? 'ready' : checkState;
    reviewState = reviewState === 'not-applicable' ? 'clear' : reviewState;
  } else if (status === 'stale_closed') {
    if (!disposition || disposition === 'stale_closed') {
      disposition = 'closed';
    }
    blockerOwner = 'none';
    nextCommand = 'none';
  }

  if (!disposition || !blockerOwner || !nextCommand || !checkState || !reviewState) {
    return null;
  }

  const continuation = classifyDeliveryContinuation(result, observedAt);
  const repository = `${result.owner || ''}/${result.repo || ''}`.replace(/^\//, '');
  const continuationWithKey = {
    ...continuation,
    key: continuationKey({
      ...continuation,
      repository,
      pr: Number(result.pr),
      head_sha: headSha,
      plan_id: result.plan_id,
    }),
  };

  return {
    schema: 'workflows-generated-delivery-handoff/v1',
    repository,
    pr: Number(result.pr),
    branch: branchNameFromRef(result.branch),
    head_sha: headSha,
    delivery_generation: deliveryGeneration,
    lane: generatedDeliveryLane(result.branch),
    disposition,
    blocker_owner: blockerOwner,
    next_command: nextCommand,
    check_state: checkState,
    review_state: reviewState,
    plan_id: String(result.plan_id || ''),
    plan_scope: String(result.plan_scope || ''),
    scope_base_sha: String(result.scope_base_sha || ''),
    source_commit: String(result.source_commit || ''),
    canary_baseline_evidence_json: String(result.canary_baseline_evidence_json || ''),
    campaign_no_change_evidence_json: String(result.campaign_no_change_evidence_json || ''),
    ...(typeof result.cleanup_branches === 'boolean'
      ? { cleanup_branches: result.cleanup_branches } : {}),
    continuation: continuationWithKey,
    observed_at: observedAt,
  };
}

function buildMergeReport({
  results = [],
  registeredRepos = [],
  targetRepos = [],
  autoMerge = true,
  dryRun = false,
  cleanupBranches = true,
  syncHash = '',
  run = {},
  generatedAt = new Date().toISOString(),
} = {}) {
  const normalizedSyncHash = normalizeSyncHash(syncHash);
  const summary = summarizeResults(results);
  if (normalizedSyncHash === SYNC_CAMPAIGN_SELECTOR) {
    summary.campaign_prepared = results.filter(result => result.status === 'campaign_prepared').length;
  }
  return {
    schema: REPORT_SCHEMA,
    generated_at: generatedAt,
    run,
    inputs: {
      repos: targetRepos,
      registered_repos: registeredRepos,
      auto_merge: Boolean(autoMerge),
      dry_run: Boolean(dryRun),
      cleanup_branches: Boolean(cleanupBranches),
      sync_hash: normalizedSyncHash,
      expected_branch: normalizedSyncHash === SYNC_CAMPAIGN_SELECTOR
        ? ''
        : syncBranchForHash(normalizedSyncHash),
    },
    summary,
    results,
    handoff_records: (results || [])
      .map((result) => buildDeliveryHandoff({ ...result, cleanup_branches: Boolean(cleanupBranches) }, generatedAt))
      .filter(Boolean),
  };
}

function buildMarkdownSummary(report) {
  const summary = report.summary || {};
  const inputs = report.inputs || {};
  const lines = [
    '### Sync PR Merge Summary',
    '',
    `Schema: \`${report.schema || REPORT_SCHEMA}\``,
    `Processed repos: ${Array.isArray(inputs.repos) ? inputs.repos.length : 0}`,
    `Auto-merge: ${inputs.auto_merge ? 'true' : 'false'}`,
    `Dry run: ${inputs.dry_run ? 'true' : 'false'}`,
  ];
  if (inputs.expected_branch) {
    lines.push(`Expected branch: \`${inputs.expected_branch}\``);
  }
  lines.push(
    '',
    '| Status | Count |',
    '| --- | ---: |',
  );
  for (const [status, count] of Object.entries(summary)) {
    if (count) {
      lines.push(`| ${status} | ${count} |`);
    }
  }
  const results = report.results || [];
  if (normalizeSyncHash(inputs.sync_hash) === SYNC_CAMPAIGN_SELECTOR && summary.campaign_prepared) {
    const blockers = results.filter(result => result.status === 'review_blocked');
    if (blockers.length) {
      lines.push('', `Ready but held by fleet authorization: ${summary.campaign_prepared}`);
      for (const row of blockers) {
        lines.push(`- ${row.owner}/${row.repo}#${row.pr}: review blocked; owner=${row.blocker_owner}; next=${row.next_command}`);
      }
    }
  }
  for (const result of results) {
    const restage = result.gate_request?.forced_restage;
    if (restage) lines.push('', `seal: ${result.owner ? `${result.owner}/` : ''}${result.repo}#${result.pr_number || result.pr} rerun refused; forced restage ${restage.state} run=${restage.run_id || 'unknown'}${restage.reason ? ` (${restage.reason})` : ''}`);
  }
  
  // Historical observations are separate from actions performed by this run.
  for (const row of report.dev_tool_candidates || []) {
    const dispositions = row.candidates.map(candidate => `#${candidate.pr} ${candidate.status}`).join(', ');
    const noneOpen = row.status === 'complete' && !row.candidates.some(candidate => candidate.status === 'open');
    lines.push('', `${row.repository} dev-tool: ${noneOpen ? 'none open; ' : ''}` +
      `${dispositions || (row.status === 'complete' ? 'no candidates' : 'inventory unavailable')}` +
      `${row.status === 'complete' ? '' : `; accounting ${row.status}`}`);
  }

  // Retain dispositions for candidates acted on during this run.
  const devToolByRepo = new Map();
  for (const result of report.results || []) {
    if ((result.delivery_lane || generatedDeliveryLane(result.branch)) === 'dev-tool-sync' && result.pr) {
      const repoKey = `${result.owner}/${result.repo}`;
      if (!devToolByRepo.has(repoKey)) {
        devToolByRepo.set(repoKey, []);
      }
      devToolByRepo.get(repoKey).push({
        pr: result.pr,
        status: result.status,
        dry_run: result.dry_run,
      });
    }
  }
  for (const [repo, candidates] of devToolByRepo) {
    if (candidates.length > 0) {
      const dispositions = candidates.map(c => {
        const statusLabel = c.status === 'merged' ? 'merged' :
                          c.status === 'stale_closed' ? (c.dry_run ? 'would close unmerged' : 'closed unmerged') :
                          c.status;
        return `#${c.pr} ${statusLabel}`;
      }).join(', ');
      lines.push('', `${repo} dev-tool: ${dispositions}`);
    }
  }
  
  lines.push('', 'Artifact: `sync-pr-merge-report`');
  return `${lines.join('\n')}\n`;
}

// Campaign no-change evidence pins each repository's default-branch head, and a busy consumer's main moves
// faster than evidence reaches the merge (2026-11-11: Orchestrator main moved 41x/24h, median gap 8 min; two
// campaign passes failed target_missing on the same stale pin while four sync PRs sat CLEAN). Maint 68's
// no-change verdict reads the consumer only at the plan's managed paths (entry targets, removals, the full-plan
// .gitignore block), so the verdict carries from the evidence head to a newer head when the newer head strictly
// descends from it and no commit in between touches a managed path. Anything unknown refuses (old behaviour).
const NO_CHANGE_CARRY_MAX_FILES = 300; // GitHub's compare API lists at most 300 files

function noChangeCarriesToHead({ comparison, managed, fromSha = '', toSha = '' } = {}) {
  const from = String(fromSha || '').toLowerCase();
  const to = String(toSha || '').toLowerCase();
  if (!managed || !Array.isArray(managed.paths) || !Array.isArray(managed.directories)) {
    return { ok: false, reason: 'plan_paths_unavailable' };
  }
  if (!/^[0-9a-f]{40}$/.test(from) || !/^[0-9a-f]{40}$/.test(to)) {
    return { ok: false, reason: 'head_invalid' };
  }
  if (!comparison || comparison.status !== 'ahead') {
    return { ok: false, reason: `history_${comparison?.status || 'unknown'}` };
  }
  if (String(comparison.merge_base_commit?.sha || '').toLowerCase() !== from) {
    return { ok: false, reason: 'merge_base_mismatch' };
  }
  const files = comparison.files;
  if (!Array.isArray(files) || files.length >= NO_CHANGE_CARRY_MAX_FILES) {
    return { ok: false, reason: 'diff_unbounded' };
  }
  const directories = managed.directories
    .map((dir) => String(dir || '').replace(/\/+$/, ''))
    .filter(Boolean);
  const exact = new Set([...managed.paths.map(String), ...directories]);
  const prefixes = directories.map((dir) => `${dir}/`);
  for (const file of files) {
    for (const name of [file?.filename, file?.previous_filename].filter(Boolean).map(String)) {
      if (exact.has(name) || prefixes.some((prefix) => name.startsWith(prefix))) {
        return { ok: false, reason: `managed_path_changed:${name}` };
      }
    }
  }
  return { ok: true, reason: 'no_managed_path_changed', files_checked: files.length };
}

module.exports = {
  NO_CHANGE_CARRY_MAX_FILES,
  noChangeCarriesToHead,
  FINDING_DISPOSITION_SCHEMA,
  SYNC_FINDING_DISPOSITION_ACTORS,
  syncFindingFingerprint,
  parseSyncFindingDisposition,
  evaluateSyncFindingDispositions,
  canaryReviewDebtIsBlocking,
  compactSyncFindingEvidence,
  AUTO_RESOLVE_SYNC_BOT_THREADS_COMMAND,
  REVIEW_POLICY_UNAVAILABLE_COMMAND,
  REPORT_SCHEMA,
  SYNC_BRANCH_PREFIX,
  SYNC_CANDIDATE_BRANCH,
  SYNC_DELIVERY_BRANCH,
  DEV_TOOL_SYNC_BRANCH_PREFIX,
  DEV_TOOL_SYNC_SELECTOR,
  GENERATED_DELIVERY_BRANCH_PREFIXES,
  branchNameFromRef,
  classifyGeneratedPr,
  classifyReviewBlockedDisposition,
  isManifestSyncedPath,
  isSyncBotReviewer,
  normalizeActiveReviewThreads,
  parseManifestSyncedSourceEntries,
  parseManifestSyncedSources,
  resolveManifestSyncedSource,
  syncBotReviewerLogins,
  CONSUMER_REQUIRED_CONTEXTS_PATH,
  classifyDeclaredContexts,
  classifySyncPrChecks,
  describeConsumerDeclaredContexts,
  parseConsumerRequiredContexts,
  candidateEvidenceAllowsMutation,
  buildCampaignCommitAuthorization,
  formatCampaignAuthorizationLogLine,
  formatCampaignCommitSummary,
  hasCampaignCommitAuthorization,
  campaignAuthorizationAllowsMerge,
  campaignAuthorizationRowForRepository,
  collectDeletableSyncBranches,
  generatedDeliveryLane,
  generatedDeliveryRequiresVerifiedHead,
  generatedPrsForSyncSelector,
  isGeneratedDeliveryBranchName,
  isStableSyncBranchName,
  isSyncBranchName,
  isTrustedGeneratedDeliveryPr,
  isTrustedSyncPr,
  isBlockingSyncSystemFailure,
  commitSignatureAllowsMerge,
  evaluatePostPushReviewWindow,
  evaluateReviewerSettlement,
  isReviewerCapacitySignal,
  isReviewerNonResponseSignal,
  normalizeReviewerId,
  reviewerProfileForLogin,
  requiresStrictGateBranchUpdate,
  normalizeSyncHash,
  syncBranchForHash,
  syncSelectorForRepository,
  parseBooleanInput,
  parsePromotionEvidenceFromCommitMessage,
  requiredContextsFromRulesets,
  rulesetRefPatternMatches,
  selectSyncPrGatingChecks,
  sortSyncPrs,
  selectActiveSyncPr,
  selectMergeEligibleSyncPr,
  selectLatestMergedCandidatePr,
  selectLatestMergedSyncPr,
  refreshedSourceRepin,
  validateExpectedCandidateIdentity,
  validateCanaryEvidence,
  validateSourceDeltaEvidenceBinding,
  summarizeResults,
  buildMergeReport,
  buildDeliveryHandoff,
  candidateRefreshDecision,
  deliveryRefreshDecision,
  devToolBaseRefreshDecision,
  candidatePromotionDecision,
  classifyDeliveryContinuation,
  continuationLaneForBranch,
  buildMarkdownSummary,
};
