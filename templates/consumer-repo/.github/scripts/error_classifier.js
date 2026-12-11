'use strict';

const ERROR_CATEGORIES = Object.freeze({
  transient: 'transient',
  auth: 'auth',
  resource: 'resource',
  logic: 'logic',
  unknown: 'unknown',
});

const RECOVERY_ACTIONS = Object.freeze({
  [ERROR_CATEGORIES.transient]: 'Retry after a short delay; check network or rate limits if repeats.',
  [ERROR_CATEGORIES.auth]: 'Verify credentials, token scopes, and permissions for the repository.',
  [ERROR_CATEGORIES.resource]: 'Confirm the referenced resource exists (repo, PR, branch, workflow, or file).',
  [ERROR_CATEGORIES.logic]: 'Review request inputs and workflow logic for invalid or conflicting data.',
  [ERROR_CATEGORIES.unknown]: 'Capture logs and context; retry once and escalate if the issue persists.',
});

const TRANSIENT_PATTERNS = [
  'rate limit',
  'rate-limited',
  'ratelimit',
  'secondary rate',
  'too many requests',
  'abuse detection',
  'timeout',
  'request timeout',
  'timeout exceeded',
  'timed out',
  'etimedout',
  'econnreset',
  'econnrefused',
  'connection reset',
  'connection aborted',
  'socket hang up',
  'network',
  'enotfound',
  'temporarily unavailable',
  'temporary failure',
  'service unavailable',
  'bad gateway',
  'gateway timeout',
  'eai_again',
  // Git workspace state issues - agent encountered unexpected changes
  'unexpected changes',
  'untracked',
  '.workflows-lib is modified',
  'codex-session',
  'existing changes',
  'how would you like me to proceed',
  'fetch failed',
  'network error',
  'aborterror',
  // Subscription quota windows (agy: "RESOURCE_EXHAUSTED (code 429): Individual quota
  // reached ... Resets in 7m59s") clear on their own; they are capacity, not a broken run.
  'quota reached',
  'quota exceeded',
  // Muse: "API error 429 ...: Subscription quota exhausted. Your usage window resets at ... (rate_limit_error)"
  'quota exhausted',
  'rate_limit_error',
  'resource_exhausted',
];

const AUTH_PATTERNS = [
  'bad credentials',
  'unauthorized',
  'requires authentication',
  'not authorized',
  'forbidden',
  'permission denied',
  'access denied',
  'insufficient scopes',
  'insufficient permission',
  'token expired',
  'expired token',
  'missing token',
  'authentication',
  'invalid token',
];

const RESOURCE_PATTERNS = [
  'not found',
  'does not exist',
  'unknown repository',
  'no such repository',
  'repository not found',
  'workflow not found',
  'branch not found',
  'ref not found',
  'no such issue',
  'unknown issue',
  'no such',
  'gone',
  'missing',
  'reference not found',
];

const LOGIC_PATTERNS = [
  'validation failed',
  'unprocessable',
  'unprocessable entity',
  'invalid',
  'bad request',
  'invalid request',
  'conflict',
  'already exists',
  'duplicate',
  'missing required',
  'required field',
  'cannot be blank',
  'failed to validate',
  'failed to parse',
  'unexpected token',
];

function normaliseMessage(error) {
  const rawParts = [
    error?.message,
    error?.code,
    error?.response?.data?.message,
    error?.response?.data?.error,
    error?.response?.statusText,
  ];
  const nestedErrors = error?.response?.data?.errors;
  if (Array.isArray(nestedErrors)) {
    for (const entry of nestedErrors) {
      if (!entry) {
        continue;
      }
      if (typeof entry === 'string') {
        rawParts.push(entry);
      } else if (typeof entry === 'object') {
        rawParts.push(entry.message, entry.code);
      }
    }
  }
  const message = rawParts.filter(Boolean).join(' ');
  return String(message).trim().toLowerCase();
}

function getStatusCode(error) {
  const status = error?.status ?? error?.response?.status;
  return Number.isFinite(status) ? status : null;
}

function matchesPattern(message, patterns) {
  return patterns.some((pattern) => message.includes(pattern));
}

function normaliseHeaders(headers) {
  if (!headers || typeof headers !== 'object') {
    return {};
  }
  return Object.entries(headers).reduce((acc, [key, value]) => {
    acc[String(key).toLowerCase()] = value;
    return acc;
  }, {});
}

// Message substrings that, on a 403, indicate a rate-limit rather than a
// genuine permission/scope failure. Kept narrow on purpose: a bare 403 is NOT
// a rate limit (see isRateLimitError) — that over-broad match was the latent
// bug this predicate centralizes away.
const RATE_LIMIT_MESSAGE_PATTERNS = [
  'rate limit',
  'rate-limited',
  'ratelimit',
  'api rate',
  'secondary rate',
  'too many requests',
  'abuse detection',
];

/**
 * Determine whether an error represents a GitHub rate-limit condition.
 *
 * Returns true ONLY when:
 *   - the status is 429, OR
 *   - the status is 403 AND the message indicates a rate limit OR a rate-limit
 *     header reports exhaustion (`x-ratelimit-remaining <= 0`).
 *
 * A 403 that is NOT a rate limit (e.g. "Resource not accessible by integration")
 * returns false — this is the fix for the over-broad `status === 403` predicate
 * that previously misrouted genuine permission failures into rate-limit backoff.
 *
 * @param {Error|Object} error
 * @returns {boolean}
 */
function isRateLimitError(error) {
  if (!error) {
    return false;
  }
  const status = getStatusCode(error);
  if (status === 429) {
    return true;
  }
  if (status === 403) {
    const message = normaliseMessage(error);
    if (matchesPattern(message, RATE_LIMIT_MESSAGE_PATTERNS)) {
      return true;
    }
    const headers = normaliseHeaders(error?.response?.headers || error?.headers);
    const remaining = Number.parseInt(headers['x-ratelimit-remaining'], 10);
    return Number.isFinite(remaining) && remaining <= 0;
  }
  return false;
}

function classifyByStatus(status, message) {
  if (status === 401) {
    return ERROR_CATEGORIES.auth;
  }
  if (status === 403) {
    if (matchesPattern(message, TRANSIENT_PATTERNS)) {
      return ERROR_CATEGORIES.transient;
    }
    if (matchesPattern(message, AUTH_PATTERNS)) {
      return ERROR_CATEGORIES.auth;
    }
    return ERROR_CATEGORIES.auth;
  }
  if (status === 404 || status === 410) {
    return ERROR_CATEGORIES.resource;
  }
  if (status === 408) {
    return ERROR_CATEGORIES.transient;
  }
  if (status === 429 || (status >= 500 && status <= 599)) {
    return ERROR_CATEGORIES.transient;
  }
  if (status === 400 || status === 409 || status === 422) {
    return ERROR_CATEGORIES.logic;
  }
  if (status === 412) {
    return ERROR_CATEGORIES.logic;
  }
  return null;
}

function classifyByMessage(message) {
  if (!message) {
    return null;
  }
  if (matchesPattern(message, TRANSIENT_PATTERNS)) {
    return ERROR_CATEGORIES.transient;
  }
  // normaliseMessage lowercases classifier input before this branch.
  if (/\bmissing\s+[a-z][a-z0-9_.-]*\s+auth\s*:\s*set\s+(?:the\s+)?[a-z][a-z0-9_]{2,}\b/.test(message)) {
    return ERROR_CATEGORIES.auth;
  }
  if (matchesPattern(message, AUTH_PATTERNS)) {
    return ERROR_CATEGORIES.auth;
  }
  if (matchesPattern(message, RESOURCE_PATTERNS)) {
    return ERROR_CATEGORIES.resource;
  }
  if (matchesPattern(message, LOGIC_PATTERNS)) {
    return ERROR_CATEGORIES.logic;
  }
  return null;
}

const TRANSIENT_NETWORK_CODES = new Set([
  'ECONNRESET',
  'ECONNREFUSED',
  'ETIMEDOUT',
  'EAI_AGAIN',
  'ENOTFOUND',
]);

function classifyError(error) {
  const message = normaliseMessage(error);
  const preview = message ? message.slice(0, 50) : 'unknown';
  if (process.env.RUNNER_DEBUG === '1') {
    // eslint-disable-next-line no-console
    console.log(`[error_classifier] Classifying error: ${preview}`);
  }
  const status = getStatusCode(error);

  const statusCategory = status ? classifyByStatus(status, message) : null;
  const messageCategory = classifyByMessage(message);
  const causeCode = String(error?.cause?.code || '').toUpperCase();
  const ownCode = !status && Object.prototype.hasOwnProperty.call(error || {}, 'code')
    ? String(error.code).toUpperCase()
    : '';
  const networkTransient = TRANSIENT_NETWORK_CODES.has(causeCode) || TRANSIENT_NETWORK_CODES.has(ownCode)
    || error?.name === 'AbortError';

  const category = networkTransient
    ? ERROR_CATEGORIES.transient
    : (statusCategory || messageCategory || ERROR_CATEGORIES.unknown);

  return {
    category,
    status,
    message,
    recovery: RECOVERY_ACTIONS[category] || RECOVERY_ACTIONS[ERROR_CATEGORIES.unknown],
  };
}

function suggestRecoveryAction(category) {
  return RECOVERY_ACTIONS[category] || RECOVERY_ACTIONS[ERROR_CATEGORIES.unknown];
}

module.exports = {
  ERROR_CATEGORIES,
  classifyError,
  isRateLimitError,
  suggestRecoveryAction,
};
