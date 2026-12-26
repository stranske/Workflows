'use strict';

const { ensureRateLimitWrapped } = require('./github-rate-limited-wrapper.js');
const { readAuthorityState, requester } = require('./keepalive_authority_state.js');

const STATE_MARKER = 'keepalive-state';
const STATE_VERSION = 'v1';
const STATE_REGEX = /<!--\s*keepalive-state(?::([\w.-]+))?\s+(.*?)\s*-->/s;
const LOG_PREFIX = '[keepalive_state]';

class KeepaliveStateReadError extends Error {
  constructor(message, options = {}) {
    super(message, options.cause !== undefined ? { cause: options.cause } : undefined);
    this.name = 'KeepaliveStateReadError';
    if (options.code) {
      this.code = options.code;
    }
    if (options.status !== undefined) {
      this.status = options.status;
    }
    if (options.response !== undefined) {
      this.response = options.response;
    }
  }
}

function isKeepaliveStateReadError(error) {
  return error instanceof KeepaliveStateReadError || error?.name === 'KeepaliveStateReadError';
}
const TRUSTED_KEEPALIVE_STATE_AUTHORS = new Set([
  'stranske-keepalive[bot]',
  'agents-workflows-bot[bot]',
  // Migration-only compatibility for summaries created before dedicated App
  // tokens became mandatory. New workflows do not write state with this bot.
  'github-actions[bot]',
]);
const TRUSTED_KEEPALIVE_STATE_PAT_AUTHORS = new Set([
  // Existing keepalive state includes these verified PAT author identities.
  'stranske',
  'stranske-automation-bot',
]);

function logInfo(message) {
  console.info(`${LOG_PREFIX} ${message}`);
}

function normalise(value) {
  return String(value ?? '').trim();
}

function normaliseLower(value) {
  return normalise(value).toLowerCase();
}

function isTrustedKeepaliveStateComment(comment) {
  const type = normaliseLower(comment?.user?.type);
  const login = normaliseLower(comment?.user?.login);
  return (type === 'bot' && TRUSTED_KEEPALIVE_STATE_AUTHORS.has(login))
    || (type === 'user' && TRUSTED_KEEPALIVE_STATE_PAT_AUTHORS.has(login));
}

function deepMerge(target, source) {
  const base = target && typeof target === 'object' && !Array.isArray(target) ? { ...target } : {};
  const updates = source && typeof source === 'object' && !Array.isArray(source) ? source : {};
  const result = { ...base };

  for (const [key, value] of Object.entries(updates)) {
    if (value && typeof value === 'object' && !Array.isArray(value)) {
      result[key] = deepMerge(base[key], value);
    } else if (value === undefined) {
      continue;
    } else {
      result[key] = value;
    }
  }

  return result;
}

function toNumber(value, fallback = 0) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function resolveTimestampMs(value) {
  if (value instanceof Date) {
    const parsed = value.getTime();
    return Number.isFinite(parsed) ? parsed : null;
  }
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : null;
  }
  const text = normalise(value);
  if (!text) {
    return null;
  }
  if (/^\d+(\.\d+)?$/.test(text)) {
    const parsedNumber = Number(text);
    return Number.isFinite(parsedNumber) ? parsedNumber : null;
  }
  const parsed = Date.parse(text);
  return Number.isFinite(parsed) ? parsed : null;
}

function formatDuration(seconds) {
  const totalSeconds = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const remainingSeconds = totalSeconds % 60;
  const parts = [];
  if (hours > 0) {
    parts.push(`${hours}h`);
  }
  if (hours > 0 || minutes > 0) {
    parts.push(`${minutes}m`);
  }
  parts.push(`${remainingSeconds}s`);
  return parts.join(' ');
}

function calculateElapsedTime(startTime, now) {
  const startMs = resolveTimestampMs(startTime);
  if (!Number.isFinite(startMs)) {
    return '0s';
  }
  const nowMs = resolveTimestampMs(now);
  const resolvedNow = Number.isFinite(nowMs) ? nowMs : Date.now();
  const deltaMs = resolvedNow - startMs;
  if (!Number.isFinite(deltaMs) || deltaMs <= 0) {
    return '0s';
  }
  return formatDuration(deltaMs / 1000);
}

function applyIterationTracking(state) {
  if (!state || typeof state !== 'object') {
    return;
  }
  const nowMs = Date.now();
  const nowIso = new Date(nowMs).toISOString();
  state.current_iteration_at = nowIso;
  const iteration = toNumber(state.iteration, 0);
  if (!state.first_iteration_at && iteration === 1) {
    state.first_iteration_at = nowIso;
  }
}

function formatTimestamp(value = new Date(), { debug = false } = {}) {
  const date = value instanceof Date ? value : new Date(value);
  const iso = date.toISOString();
  if (debug) {
    return iso;
  }
  return iso.replace(/\.\d{3}Z$/, 'Z');
}

function parseStateComment(body) {
  if (typeof body !== 'string' || !body.includes(STATE_MARKER)) {
    return null;
  }
  const match = body.match(STATE_REGEX);
  if (!match) {
    return null;
  }
  const version = normalise(match[1]) || STATE_VERSION;
  const payloadText = normalise(match[2]);
  if (!payloadText) {
    return { version, data: {} };
  }
  try {
    const data = JSON.parse(payloadText);
    if (data && typeof data === 'object') {
      return { version, data };
    }
  } catch (error) {
    // fall through to null
  }
  return { version, data: {} };
}

function hasFiniteNumericValue(value) {
  if (value === null || value === undefined) {
    return false;
  }
  if (typeof value === 'string' && value.trim() === '') {
    return false;
  }
  return Number.isFinite(Number(value));
}

function isLoopState(data) {
  if (!data || typeof data !== 'object') {
    return false;
  }
  if (hasFiniteNumericValue(data.iteration) || hasFiniteNumericValue(data.max_iterations)) {
    return true;
  }
  if (data.tasks && typeof data.tasks === 'object') {
    if (hasFiniteNumericValue(data.tasks.total) || hasFiniteNumericValue(data.tasks.unchecked)) {
      return true;
    }
  }
  if (Object.prototype.hasOwnProperty.call(data, 'keepalive_enabled')) {
    return true;
  }
  if (Object.prototype.hasOwnProperty.call(data, 'autofix_enabled')) {
    return true;
  }
  if (Object.prototype.hasOwnProperty.call(data, 'running')) {
    return true;
  }
  if (data.verification && typeof data.verification === 'object') {
    return true;
  }
  if (data.last_instruction && typeof data.last_instruction === 'object') {
    return true;
  }
  // Delegation state fields (agent:auto mode)
  if (data.current_agent && typeof data.current_agent === 'string') {
    return true;
  }
  if (Array.isArray(data.delegation_log) && data.delegation_log.length > 0) {
    return true;
  }
  if (Array.isArray(data.effectiveness_history) && data.effectiveness_history.length > 0) {
    return true;
  }
  return false;
}

function formatStateComment(data) {
  const payload = data && typeof data === 'object' ? { ...data } : {};
  const version = normalise(payload.version) || STATE_VERSION;
  payload.version = version;
  return `<!-- ${STATE_MARKER}:${version} ${JSON.stringify(payload)} -->`;
}

function upsertStateCommentBody(body, stateComment) {
  const existing = String(body ?? '');
  const marker = String(stateComment ?? '').trim();
  if (!marker) {
    return existing;
  }
  if (!existing.trim()) {
    return marker;
  }
  if (STATE_REGEX.test(existing)) {
    return existing.replace(STATE_REGEX, () => marker);
  }
  const trimmed = existing.trimEnd();
  const separator = trimmed ? '\n\n' : '';
  return `${trimmed}${separator}${marker}`;
}

async function listAllComments({ github, owner, repo, prNumber }) {
  if (!github?.paginate || !github?.rest?.issues?.listComments) {
    throw new KeepaliveStateReadError(
      'Unable to read keepalive state: GitHub client does not support comment listing',
      { code: 'missing-client-method' },
    );
  }
  try {
    const comments = await github.paginate(github.rest.issues.listComments, {
      owner,
      repo,
      issue_number: prNumber,
      per_page: 100,
    });
    if (!Array.isArray(comments)) {
      throw new KeepaliveStateReadError(
        `Unable to read keepalive state: comment listing returned ${typeof comments}`,
        { code: 'invalid-comment-list' },
      );
    }
    return comments;
  } catch (error) {
    if (isKeepaliveStateReadError(error)) {
      throw error;
    }
    throw new KeepaliveStateReadError(
      `Failed to list comments for PR #${prNumber}: ${error?.message || String(error)}`,
      {
        code: 'comment-list-failed',
        cause: error,
        status: error?.status,
        response: error?.response,
      },
    );
  }
}

async function findStateComment({ github, owner, repo, prNumber, trace }) {
  if (!Number.isFinite(prNumber) || prNumber <= 0) {
    return null;
  }
  const comments = await listAllComments({ github, owner, repo, prNumber });
  if (!comments.length) {
    return null;
  }
  const traceNorm = normaliseLower(trace);
  let fallback = null;
  for (let index = comments.length - 1; index >= 0; index -= 1) {
    const comment = comments[index];
    if (!isTrustedKeepaliveStateComment(comment)) {
      continue;
    }
    const parsed = parseStateComment(comment?.body);
    if (!parsed) {
      continue;
    }
    const candidate = parsed.data || {};
    if (traceNorm) {
      const candidateTrace = normaliseLower(candidate.trace);
      if (candidateTrace !== traceNorm) {
        continue;
      }
    } else if (!isLoopState(candidate)) {
      if (!fallback) {
        fallback = {
          comment,
          state: candidate,
          version: parsed.version,
        };
      }
      continue;
    }
    return {
      comment,
      state: candidate,
      version: parsed.version,
    };
  }
  return fallback;
}

async function createKeepaliveStateManager({ github: rawGithub, context, prNumber, trace, round }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, env: process.env });
  } catch (error) {
    console.warn(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const owner = context?.repo?.owner;
  const repo = context?.repo?.repo;
  if (!owner || !repo || !Number.isFinite(prNumber) || prNumber <= 0) {
    return {
      state: {},
      commentId: 0,
      commentUrl: '',
      async save() {
        return { state: {}, commentId: 0, commentUrl: '' };
      },
    };
  }

  const existing = await findStateComment({ github, owner, repo, prNumber, trace });
  let state = existing?.state && typeof existing.state === 'object' ? { ...existing.state } : {};
  let commentId = existing?.comment?.id ? Number(existing.comment.id) : 0;
  let commentUrl = existing?.comment?.html_url || '';
  let commentBody = existing?.comment?.body || '';

  const ensureDefaults = () => {
    if (trace && normalise(state.trace) !== trace) {
      state.trace = trace;
    }
    if (round && normalise(state.round) !== normalise(round)) {
      state.round = normalise(round);
    }
    if (Number.isFinite(prNumber)) {
      state.pr_number = Number(prNumber);
    }
    state.version = STATE_VERSION;
  };

  ensureDefaults();
  applyIterationTracking(state);

  const save = async (updates = {}) => {
    state = deepMerge(state, updates);
    ensureDefaults();
    state.iteration_duration = calculateElapsedTime(state.current_iteration_at);
    const body = formatStateComment(state);

    if (commentId) {
      let latestBody = commentBody;
      if (github?.rest?.issues?.getComment) {
        try {
          const response = await github.rest.issues.getComment({
            owner,
            repo,
            comment_id: commentId,
          });
          if (response?.data?.body) {
            latestBody = response.data.body;
          }
        } catch (error) {
          // fall back to cached body if lookup fails
        }
      }
      const updatedBody = upsertStateCommentBody(latestBody, body);
      await github.rest.issues.updateComment({
        owner,
        repo,
        comment_id: commentId,
        body: updatedBody,
      });
      commentBody = updatedBody;
    } else {
      const { data } = await github.rest.issues.createComment({
        owner,
        repo,
        issue_number: prNumber,
        body,
      });
      commentId = data?.id ? Number(data.id) : 0;
      commentUrl = data?.html_url || '';
      commentBody = body;
    }

    return { state: { ...state }, commentId, commentUrl };
  };

  return {
    state: { ...state },
    commentId,
    commentUrl,
    save,
  };
}

async function saveKeepaliveState({ github: rawGithub, context, prNumber, trace, round, updates }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, env: process.env });
  } catch (error) {
    console.warn(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const manager = await createKeepaliveStateManager({ github, context, prNumber, trace, round });
  return manager.save(updates);
}

async function loadKeepaliveState({ github: rawGithub, context, prNumber, trace }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, env: process.env });
  } catch (error) {
    console.warn(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const owner = context?.repo?.owner;
  const repo = context?.repo?.repo;
  if (!owner || !repo || !Number.isFinite(prNumber) || prNumber <= 0) {
    return { state: {}, commentId: 0, commentUrl: '' };
  }
  const existing = await findStateComment({ github, owner, repo, prNumber, trace });
  if (!existing) {
    return { state: {}, commentId: 0, commentUrl: '' };
  }
  const loadedState = existing.state && typeof existing.state === 'object' ? { ...existing.state } : {};
  applyIterationTracking(loadedState);
  return {
    state: loadedState,
    commentId: existing.comment?.id ? Number(existing.comment.id) : 0,
    commentUrl: existing.comment?.html_url || '',
    commentAuthorLogin: existing.comment?.user?.login || '',
    commentAuthorType: existing.comment?.user?.type || '',
  };
}

function summaryMatchesRecoveredAuthority(state, priorGenerations, recoveredAttempt) {
  if (state?.attention && priorGenerations.has(state.attention.generation)) {
    if (state.running === true) {
      return Boolean(recoveredAttempt) && state.running_owner_attempt === recoveredAttempt;
    }
    return !state.running_owner_attempt || state.running_owner_attempt === recoveredAttempt;
  }
  const attention = state?.attention || {};
  return state?.running === false &&
    attention.owner === 'automation' &&
    attention.disposition === 'automation-retry' &&
    !attention.generation &&
    !attention.boundary_fingerprint &&
    !attention.challenge_due_at &&
    !attention.expires_at &&
    recoveredAttempt &&
    attention.recovery_owner_attempt === recoveredAttempt &&
    priorGenerations.has(attention.recovery_generation);
}

const RECOVERY_RECEIPT_FIELDS = ['id', 'owner_attempt', 'claim_digest', 'head_sha', 'provider'];

function sameRecoveryReceipt(left, right) {
  return Boolean(left && right) &&
    RECOVERY_RECEIPT_FIELDS.every((field) => left[field] === right[field]);
}

function currentSettledRecovery(recovery, current) {
  const receiptField = recovery.status === 'released' ? 'released_receipt' : 'recovered_receipt';
  if (current?.status !== 'available' ||
      current.head_sha !== recovery.state.head_sha ||
      current.boundary_fingerprint !== recovery.state.boundary_fingerprint ||
      !sameRecoveryReceipt(current[receiptField], recovery.state[receiptField])) {
    return null;
  }
  return current;
}

async function projectRecoveredAuthorityState({
  github, context, prNumber, recovery, writerLogin,
  readAuthority = readAuthorityState, makeRequest = requester,
}) {
  if (!['released', 'reopened'].includes(recovery?.status) || !recovery.state) {
    throw new Error('No settled authority recovery to project');
  }
  const repository = `${context.repo.owner}/${context.repo.repo}`;
  const firstAuthorityRead = await readAuthority(makeRequest(github), repository, prNumber);
  let currentRecovery = currentSettledRecovery(recovery, firstAuthorityRead?.state);
  if (!currentRecovery) {
    return { projected: false, reason: 'recovery-superseded' };
  }
  const currentGenerationLineage = recovery.status === 'released'
    ? (currentRecovery.released_generation_lineage || [])
    : (currentRecovery.recovered_generation_lineage || []);
  const priorGenerations = new Set([
    recovery.previousGeneration || recovery.state.generation,
    ...(recovery.previousGenerations || []),
    recovery.state.generation,
    currentRecovery.generation,
    ...currentGenerationLineage,
  ]);
  const recoveredAttempt = (recovery.status === 'released' ? recovery.state.released_receipt :
    recovery.state.recovered_receipt)?.owner_attempt || '';
  const loaded = await loadKeepaliveState({ github, context, prNumber, trace: '' });
  let state = loaded.state;
  if (state?.running === false && recoveredAttempt &&
      state?.attention?.recovery_owner_attempt === recoveredAttempt &&
      state.attention.generation === currentRecovery.generation) {
    return { projected: true, reason: 'already-projected' };
  }
  if (!summaryMatchesRecoveredAuthority(state, priorGenerations, recoveredAttempt)) {
    throw new Error('Trusted summary does not match the recovered generation');
  }
  const sameWriter = loaded.commentId &&
    String(loaded.commentAuthorLogin || '').toLowerCase() === String(writerLogin || '').toLowerCase();
  if (sameWriter) {
    const response = await github.rest.issues.getComment({
      owner: context.repo.owner, repo: context.repo.repo, comment_id: loaded.commentId,
    });
    const latest = parseStateComment(response?.data?.body)?.data;
    if (!summaryMatchesRecoveredAuthority(latest, priorGenerations, recoveredAttempt)) {
      if (latest?.attention?.generation === currentRecovery.generation && latest.running === false &&
          latest.attention.recovery_owner_attempt === recoveredAttempt) {
        return { projected: true, reason: 'already-projected' };
      }
      throw new Error('Trusted summary changed during authority projection');
    }
    state = latest;
  }
  const finalAuthorityRead = await readAuthority(makeRequest(github), repository, prNumber);
  currentRecovery = currentSettledRecovery(recovery, finalAuthorityRead?.state);
  if (!currentRecovery || (firstAuthorityRead?.sha && finalAuthorityRead?.sha !== firstAuthorityRead.sha)) {
    return { projected: false, reason: 'recovery-superseded' };
  }
  const { recovery_generation: _recoveryGeneration, ...priorAttention } = state.attention;
  const projected = {
    ...state,
    running: false,
    running_since: null,
    running_owner_attempt: null,
    attention: {
      ...priorAttention,
      owner: 'automation', disposition: 'challenge-due',
      generation: currentRecovery.generation,
      recovery_owner_attempt: recoveredAttempt,
      boundary_fingerprint: currentRecovery.boundary_fingerprint,
      challenge_due_at: currentRecovery.due_at,
      expires_at: currentRecovery.expires_at,
      next_action: 'Retry the exact-head authority challenge through the owning sweep.',
    },
  };
  const body = [
    '<!-- keepalive-loop-summary -->',
    '## Keepalive Loop Status',
    '',
    'The failed originating run did not start a worker; its authority receipt was reconciled.',
    '',
    formatStateComment(projected),
  ].join('\n');
  if (sameWriter) {
    await github.rest.issues.updateComment({
      owner: context.repo.owner, repo: context.repo.repo,
      comment_id: loaded.commentId, body,
    });
  } else {
    await github.rest.issues.createComment({
      owner: context.repo.owner, repo: context.repo.repo,
      issue_number: prNumber, body,
    });
  }
  return { projected: true, reason: 'recovered-summary-projected' };
}

async function resetState({ github: rawGithub, context, prNumber, trace, round }) {
  // Wrap github client with rate-limit-aware retry
  let github;
  try {
    github = await ensureRateLimitWrapped({ github: rawGithub, env: process.env });
  } catch (error) {
    console.warn(`Failed to wrap GitHub client: ${error.message} - using raw client`);
    github = rawGithub;
  }

  const startTime = Date.now();
  const timestamp = new Date(startTime).toISOString();
  const issueNumber = Number.isFinite(prNumber) ? String(prNumber) : normalise(prNumber);
  logInfo(`resetState starting: ts=${timestamp} issue=${issueNumber || 'unknown'}`);

  let success = false;
  try {
    const owner = context?.repo?.owner;
    const repo = context?.repo?.repo;
    if (
      !owner ||
      !repo ||
      !Number.isFinite(prNumber) ||
      prNumber <= 0 ||
      !github?.rest?.issues?.createComment ||
      !github?.rest?.issues?.updateComment
    ) {
      return { state: {}, commentId: 0, commentUrl: '' };
    }

    const existing = await findStateComment({ github, owner, repo, prNumber, trace });
    const state = {};
    if (trace) {
      state.trace = trace;
    }
    if (round) {
      state.round = normalise(round);
    }
    state.pr_number = Number(prNumber);
    state.version = STATE_VERSION;
    const body = formatStateComment(state);

    if (existing?.comment?.id) {
      let latestBody = existing.comment.body || '';
      if (github?.rest?.issues?.getComment) {
        try {
          const response = await github.rest.issues.getComment({
            owner,
            repo,
            comment_id: existing.comment.id,
          });
          if (response?.data?.body) {
            latestBody = response.data.body;
          }
        } catch (error) {
          // fall back to cached body if lookup fails
        }
      }
      const updatedBody = upsertStateCommentBody(latestBody, body);
      await github.rest.issues.updateComment({
        owner,
        repo,
        comment_id: existing.comment.id,
        body: updatedBody,
      });
      success = true;
      return {
        state: { ...state },
        commentId: Number(existing.comment.id),
        commentUrl: existing.comment.html_url || '',
      };
    }

    const { data } = await github.rest.issues.createComment({
      owner,
      repo,
      issue_number: prNumber,
      body,
    });
    success = true;
    return {
      state: { ...state },
      commentId: data?.id ? Number(data.id) : 0,
      commentUrl: data?.html_url || '',
    };
  } finally {
    const durationMs = Date.now() - startTime;
    logInfo(`resetState finished: status=${success ? 'success' : 'failure'} duration_ms=${durationMs}`);
  }
}

module.exports = {
  KeepaliveStateReadError,
  isKeepaliveStateReadError,
  projectRecoveredAuthorityState,
  createKeepaliveStateManager,
  saveKeepaliveState,
  loadKeepaliveState,
  calculateElapsedTime,
  resetState,
  parseStateComment,
  formatStateComment,
  upsertStateCommentBody,
  deepMerge,
  formatTimestamp,
  isTrustedKeepaliveStateComment,
};
