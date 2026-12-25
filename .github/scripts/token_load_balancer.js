/**
 * Token Load Balancer - Dynamic GitHub API token selection
 * 
 * This module provides intelligent token rotation across multiple PATs and GitHub Apps
 * to avoid API rate limit exhaustion. It:
 * 
 * 1. Maintains a registry of available tokens (PATs, Apps)
 * 2. Tracks rate limit status for each token
 * 3. Selects the token with highest available capacity
 * 4. Rotates proactively before limits are hit
 * 5. Provides graceful degradation when all tokens are low
 * 
 * Token Types:
 * - PAT: Personal Access Tokens (5000/hr each, tied to user account)
 * - APP: GitHub App installation tokens (5000/hr each, separate pool)
 * - GITHUB_TOKEN: Installation token (varies, repo-scoped only)
 * 
 * Usage:
 *   const { getOptimalToken, updateTokenUsage } = require('./token_load_balancer.js');
 *   const token = await getOptimalToken({ github, core, capabilities: ['cross-repo'] });
 */

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

function requireOrImport(moduleName) {
  try {
    return Promise.resolve(require(moduleName));
  } catch (requireError) {
    return import(moduleName).catch((importError) => {
      const error = new Error(
        `Unable to load ${moduleName}; require failed: ${requireError.message}; ` +
        `import failed: ${importError.message}`
      );
      error.requireError = requireError;
      error.importError = importError;
      throw error;
    });
  }
}

// Token registry - tracks all available tokens and their metadata
const tokenRegistry = {
  // Each entry: { token, type, source, capabilities, rateLimit: { limit, remaining, reset, checked } }
  tokens: new Map(),
  
  // Last time we refreshed rate limits (avoid hammering the API)
  lastRefresh: 0,
  
  // Minimum interval between full refreshes (5 minutes)
  refreshInterval: 5 * 60 * 1000,
  
  // Threshold below which we consider a token "low" (20%)
  lowThreshold: 0.20,
  
  // Threshold below which we consider a token "critical" (5%)
  criticalThreshold: 0.05,
};

const invalidAuthWarningMemory = new Set();

/**
 * Token capabilities - what each token type can do
 * Based on analysis of actual usage across workflows
 */
const TOKEN_CAPABILITIES = {
  GITHUB_TOKEN: ['read-repo', 'write-repo', 'pr-update', 'labels', 'comments', 'statuses'],
  PAT: ['read-repo', 'write-repo', 'pr-update', 'labels', 'comments', 'cross-repo', 'workflow-dispatch', 'statuses'],
  // NO `statuses` FOR APP, and that omission is measured, not assumed. A GitHub App only holds the
  // scopes its INSTALLATION was granted, and the installations in use here do not include Commit
  // statuses. Observed 2026-08-23 in stranske/Orchestrator: the Gate's own status post selected
  // WORKFLOWS_APP and got `POST /repos/.../statuses/<sha> - 403`, while the same job's
  // GITHUB_TOKEN was granted `Statuses: write` and posted fine minutes earlier.
  // If an App installation is later granted Commit statuses, add 'statuses' back here -- but
  // verify against the installation, because a wrong entry here is silent: the balancer hands out
  // a token that cannot do the job and the caller sees a 403 it did not ask for.
  APP: ['read-repo', 'write-repo', 'pr-update', 'labels', 'comments', 'workflow-dispatch'],
};

/**
 * Token specializations - primary/exclusive tasks for each token
 * 
 * Analysis of token usage across the codebase:
 * 
 * | Token               | Account/App               | Primary Use Cases                                    | Exclusive? |
 * |---------------------|---------------------------|------------------------------------------------------|------------|
 * | GITHUB_TOKEN        | Installation              | Basic repo ops within same repo                      | No         |
 * | SERVICE_BOT_PAT     | stranske-automation-bot   | Bot comments, labels, autofix commits                | Primary    |
 * | ACTIONS_BOT_PAT     | stranske-automation-bot   | Workflow dispatch, belt conveyor                     | Primary    |
 * | OWNER_PR_PAT        | stranske (owner)          | PR creation on owner's behalf                        | Exclusive  |
 * | WORKFLOWS_APP       | GitHub App                | General workflow ops, autofix                        | No         |
 * | KEEPALIVE_APP       | GitHub App                | Keepalive loop - isolated rate limit pool            | Exclusive  |
 * | GH_APP              | GitHub App                | Bot comment handler, issue intake                    | Primary    |
 * 
 * Key insights:
 * - SERVICE_BOT_PAT: Used for bot account operations (separate 5000/hr from owner)
 * - ACTIONS_BOT_PAT: Specifically for workflow_dispatch triggers
 * - OWNER_PR_PAT: Creates PRs attributed to repo owner (required for ownership)
 * - KEEPALIVE_APP: Dedicated App to isolate keepalive from other operations
 * - GH_APP: Fallback general-purpose App for comment handling
 */
const TOKEN_SPECIALIZATIONS = {
  // PAT specializations
  SERVICE_BOT_PAT: {
    primaryTasks: ['bot-comments', 'labels', 'autofix-commits'],
    exclusive: false,
    description: 'Bot account for automation (separate rate limit pool from owner)',
  },
  ACTIONS_BOT_PAT: {
    primaryTasks: ['workflow-dispatch', 'belt-conveyor'],
    exclusive: false,
    description: 'Workflow dispatch triggers and belt conveyor operations',
  },
  OWNER_PR_PAT: {
    primaryTasks: ['pr-creation-as-owner', 'cross-repo-sync', 'dependabot-automerge', 'label-sync'],
    exclusive: true,
    description: 'Owner PAT for PR creation and owner-scoped cross-repo operations',
  },
  // App specializations
  WORKFLOWS_APP: {
    primaryTasks: ['autofix', 'general-workflow'],
    exclusive: false,
    description: 'General-purpose GitHub App for workflow operations',
  },
  KEEPALIVE_APP: {
    primaryTasks: ['keepalive-loop', 'keepalive-label-check', 'keepalive-productivity'],
    exclusive: true,
    description: 'Dedicated App for keepalive - isolated rate limit pool',
  },
  GH_APP: {
    primaryTasks: ['bot-comment-handler', 'issue-intake'],
    exclusive: false,
    description: 'General-purpose App for comment handling and intake',
  },
};

const CAPABILITY_ALIASES = {
  'issues:read': ['read-repo'],
  'issues:write': ['write-repo', 'comments', 'labels'],
  'pull-requests:read': ['read-repo'],
  'pulls:read': ['read-repo'],
  'pull-requests:write': ['pr-update'],
  'contents:read': ['read-repo'],
  'contents:write': ['write-repo'],
  'actions:read': ['read-repo'],
  'actions:write': ['workflow-dispatch'],
  'rate_limit:read': ['read-repo'],
  'deployments:write': ['write-repo'],
  'checks:read': ['read-repo'],
  // `statuses:write` maps to its OWN capability, not to the generic `write-repo`. It aliased to
  // `write-repo` until 2026-08-23, which all three token types claim -- so declaring
  // `capabilities: ['statuses:write']` selected an App that cannot write statuses and the
  // declaration was decorative. A capability alias must name what the API endpoint actually
  // requires; collapsing a narrow scope into a broad one makes the filter unable to filter.
  'statuses:write': ['statuses'],
};

function normalizeCapabilities(capabilities = []) {
  if (!Array.isArray(capabilities) || capabilities.length === 0) {
    return [];
  }

  const normalized = [];
  for (const capability of capabilities) {
    const mapped = CAPABILITY_ALIASES[capability];
    if (Array.isArray(mapped)) {
      normalized.push(...mapped);
    } else if (mapped) {
      normalized.push(mapped);
    } else if (capability) {
      normalized.push(capability);
    }
  }

  return Array.from(new Set(normalized));
}

function parseTokenRotationEnvKeys(value) {
  if (!value || typeof value !== 'string') {
    return [];
  }
  return value
    .split(',')
    .map((entry) => entry.trim())
    .filter(Boolean);
}

function parseTokenRotationJson(value, core) {
  if (!value || typeof value !== 'string') {
    return null;
  }
  try {
    const parsed = JSON.parse(value);
    if (!parsed || typeof parsed !== 'object') {
      return null;
    }
    return parsed;
  } catch (error) {
    core?.warning?.(`Failed to parse TOKEN_ROTATION_JSON: ${error.message}`);
    return null;
  }
}

function safeRegisterToken({ core, tokenInfo }) {
  if (tokenRegistry.tokens.has(tokenInfo.id)) {
    core?.warning?.(`Token ${tokenInfo.id} already registered; skipping duplicate.`);
    return;
  }
  registerToken(tokenInfo);
}

/**
 * Initialize the token registry from environment/secrets
 * Call this once at workflow start
 * 
 * @param {Object} options
 * @param {Object} options.secrets - GitHub secrets object
 * @param {Object} options.github - GitHub API client
 * @param {Object} options.core - GitHub Actions core
 * @param {string} options.githubToken - Default GITHUB_TOKEN
 */
async function initializeTokenRegistry({ secrets, github, core, githubToken }) {
  // Validate inputs
  if (!secrets || typeof secrets !== 'object') {
    throw new Error('initializeTokenRegistry requires a valid secrets object');
  }
  
  tokenRegistry.tokens.clear();
  
  // Register GITHUB_TOKEN (always available)
  if (githubToken) {
    registerToken({
      id: 'GITHUB_TOKEN',
      token: githubToken,
      type: 'GITHUB_TOKEN',
      source: 'github.token',
      capabilities: TOKEN_CAPABILITIES.GITHUB_TOKEN,
      priority: 0, // Lowest priority (most restricted)
    });
  }
  
  // Register PATs (check for PAT1, PAT2, etc. pattern as well as named PATs)
  const patSources = [
    { id: 'SERVICE_BOT_PAT', env: secrets.SERVICE_BOT_PAT, account: 'stranske-automation-bot' },
    { id: 'ACTIONS_BOT_PAT', env: secrets.ACTIONS_BOT_PAT, account: 'stranske-automation-bot' },
    { id: 'OWNER_PR_PAT', env: secrets.OWNER_PR_PAT, account: 'stranske' },
    { id: 'AGENTS_AUTOMATION_PAT', env: secrets.AGENTS_AUTOMATION_PAT, account: 'unknown' },
    // Numbered PATs for future expansion
    { id: 'PAT_1', env: secrets.PAT_1, account: 'pool' },
    { id: 'PAT_2', env: secrets.PAT_2, account: 'pool' },
    { id: 'PAT_3', env: secrets.PAT_3, account: 'pool' },
  ];
  
  for (const pat of patSources) {
    if (pat.env) {
      safeRegisterToken({
        core,
        tokenInfo: {
          id: pat.id,
          token: pat.env,
          type: 'PAT',
          source: pat.id,
          account: pat.account,
          capabilities: TOKEN_CAPABILITIES.PAT,
          priority: 5, // Medium priority
        },
      });
    }
  }
  
  // Register GitHub Apps
  const appSources = [
    { 
      id: 'WORKFLOWS_APP', 
      appId: secrets.WORKFLOWS_APP_ID, 
      privateKey: secrets.WORKFLOWS_APP_PRIVATE_KEY,
      purpose: 'general'
    },
    { 
      id: 'KEEPALIVE_APP', 
      appId: secrets.KEEPALIVE_APP_ID, 
      privateKey: secrets.KEEPALIVE_APP_PRIVATE_KEY,
      purpose: 'keepalive'
    },
    { 
      id: 'GH_APP', 
      appId: secrets.GH_APP_ID, 
      privateKey: secrets.GH_APP_PRIVATE_KEY,
      purpose: 'general'
    },
    // Numbered Apps for future expansion
    { 
      id: 'APP_1', 
      appId: secrets.APP_1_ID, 
      privateKey: secrets.APP_1_PRIVATE_KEY,
      purpose: 'pool'
    },
    { 
      id: 'APP_2', 
      appId: secrets.APP_2_ID, 
      privateKey: secrets.APP_2_PRIVATE_KEY,
      purpose: 'pool'
    },
  ];
  
  for (const app of appSources) {
    if (app.appId && app.privateKey) {
      safeRegisterToken({
        core,
        tokenInfo: {
          id: app.id,
          token: null, // Will be minted on demand
          type: 'APP',
          source: app.id,
          appId: app.appId,
          privateKey: app.privateKey,
          purpose: app.purpose,
          capabilities: TOKEN_CAPABILITIES.APP,
          priority: 10, // Highest priority (preferred)
        },
      });
    }
  }

  const extraKeys = parseTokenRotationEnvKeys(
    secrets.TOKEN_ROTATION_ENV_KEYS || secrets.TOKEN_ROTATION_KEYS
  );
  for (const key of extraKeys) {
    const tokenValue = secrets[key];
    if (!tokenValue) {
      core?.warning?.(`TOKEN_ROTATION_ENV_KEYS listed ${key} but no value was provided.`);
      continue;
    }
    safeRegisterToken({
      core,
      tokenInfo: {
        id: key,
        token: tokenValue,
        type: 'PAT',
        source: key,
        account: 'custom',
        capabilities: TOKEN_CAPABILITIES.PAT,
        priority: 5,
      },
    });
  }

  const extraConfig = parseTokenRotationJson(secrets.TOKEN_ROTATION_JSON, core);
  if (extraConfig) {
    const extraPats = Array.isArray(extraConfig.pats) ? extraConfig.pats : [];
    const extraApps = Array.isArray(extraConfig.apps) ? extraConfig.apps : [];

    for (const entry of extraPats) {
      if (!entry || !entry.token || !entry.id) {
        core?.warning?.('Skipping invalid PAT entry in TOKEN_ROTATION_JSON (needs id + token).');
        continue;
      }
      safeRegisterToken({
        core,
        tokenInfo: {
          id: entry.id,
          token: entry.token,
          type: 'PAT',
          source: entry.id,
          account: entry.account || 'custom',
          capabilities: Array.isArray(entry.capabilities)
            ? entry.capabilities
            : TOKEN_CAPABILITIES.PAT,
          priority: Number.isFinite(entry.priority) ? entry.priority : 5,
        },
      });
    }

    for (const entry of extraApps) {
      if (!entry || !entry.appId || !entry.privateKey || !entry.id) {
        core?.warning?.('Skipping invalid App entry in TOKEN_ROTATION_JSON (needs id + appId + privateKey).');
        continue;
      }
      safeRegisterToken({
        core,
        tokenInfo: {
          id: entry.id,
          token: null,
          type: 'APP',
          source: entry.id,
          appId: entry.appId,
          privateKey: entry.privateKey,
          purpose: entry.purpose || 'custom',
          capabilities: Array.isArray(entry.capabilities)
            ? entry.capabilities
            : TOKEN_CAPABILITIES.APP,
          priority: Number.isFinite(entry.priority) ? entry.priority : 10,
        },
      });
    }
  }
  
  core?.info?.(`Token registry initialized with ${tokenRegistry.tokens.size} tokens`);

  if (tokenRegistry.tokens.size === 0) {
    core?.debug?.('Token registry has no token inputs; using provided GitHub client.');
    return getRegistrySummary();
  }
  
  // Initial rate limit check for all tokens
  await refreshAllRateLimits({ github, core });
  
  return getRegistrySummary();
}

/**
 * Register a single token in the registry
 */
function registerToken(tokenInfo) {
  tokenRegistry.tokens.set(tokenInfo.id, {
    ...tokenInfo,
    rateLimit: {
      limit: 5000,
      remaining: 5000,
      used: 0,
      reset: Date.now() + 3600000,
      checked: 0,
      percentUsed: 0,
      percentRemaining: 100,
    },
  });
}

/**
 * Refresh rate limits for all registered tokens
 */
async function refreshAllRateLimits({ github, core, _Octokit = null }) {
  const now = Date.now();

  // Skip if we refreshed recently
  if (now - tokenRegistry.lastRefresh < tokenRegistry.refreshInterval) {
    core?.debug?.('Skipping rate limit refresh - too recent');
    return;
  }

  // Attempt the @octokit/rest import once for the whole refresh cycle
  // rather than per-token — import success/failure is environment-level,
  // not token-specific.  _Octokit is a test-only injection escape hatch.
  let Octokit = _Octokit;
  if (!Octokit) {
    try {
      ({ Octokit } = await requireOrImport('@octokit/rest'));
    } catch (importErr) {
      // All tokens get a conservative synthetic budget when Octokit is not
      // resolvable from the action dependency layout.
      core?.error?.(
        `@octokit/rest import failed: ${importErr.message}. ` +
        `Token rotation is degraded — rate limit checks are skipped. ` +
        `Ensure setup-api-client installs dependencies and exports NODE_PATH.`
      );
    }
  }
  
  const results = [];
  
  for (const [id, tokenInfo] of tokenRegistry.tokens) {
    try {
      const rateLimit = await checkTokenRateLimit({
        tokenInfo, github, core, Octokit,
      });
      tokenInfo.rateLimit = rateLimit;
      tokenInfo.graphqlRateLimit = rateLimit.graphql || null;
      results.push({ id, ...rateLimit });
    } catch (error) {
      core?.warning?.(`Failed to check rate limit for ${id}: ${error.message}`);
      // Mark as unknown but don't remove from registry
      tokenInfo.rateLimit.checked = now;
      tokenInfo.rateLimit.error = error.message;
    }
  }
  
  tokenRegistry.lastRefresh = now;
  return results;
}

function getInvalidAuthWarningCachePath() {
  const configured =
    process.env.TOKEN_INVALID_AUTH_WARNING_CACHE ||
    process.env.GITHUB_TOKEN_INVALID_AUTH_WARNING_CACHE ||
    '';
  if (configured.trim()) {
    return path.resolve(configured.trim());
  }

  const tempRoot = process.env.RUNNER_TEMP || os.tmpdir();
  return path.join(tempRoot, 'github-token-invalid-auth-warnings.json');
}

function readInvalidAuthWarningCache(cachePath, core) {
  if (!cachePath || !fs.existsSync(cachePath)) {
    return new Set();
  }

  try {
    const parsed = JSON.parse(fs.readFileSync(cachePath, 'utf8'));
    if (Array.isArray(parsed)) {
      return new Set(parsed.filter(Boolean));
    }
    if (Array.isArray(parsed?.tokens)) {
      return new Set(parsed.tokens.filter(Boolean));
    }
  } catch (error) {
    core?.debug?.(`Ignoring invalid token warning cache ${cachePath}: ${error.message}`);
  }

  return new Set();
}

function sleepSync(ms) {
  const signal = new Int32Array(new SharedArrayBuffer(4));
  Atomics.wait(signal, 0, 0, ms);
}

function withInvalidAuthWarningCacheLock(cachePath, core, fn) {
  if (!cachePath) {
    return fn();
  }

  const lockPath = `${cachePath}.lock`;
  for (let attempt = 0; attempt < 20; attempt += 1) {
    let lockFd = null;
    try {
      fs.mkdirSync(path.dirname(lockPath), { recursive: true });
      lockFd = fs.openSync(lockPath, 'wx');
      try {
        return fn();
      } finally {
        fs.closeSync(lockFd);
        fs.rmSync(lockPath, { force: true });
      }
    } catch (error) {
      if (lockFd !== null) {
        try {
          fs.closeSync(lockFd);
        } catch {
          // Ignore cleanup failures; the warning cache is best effort.
        }
      }
      if (error?.code !== 'EEXIST') {
        throw error;
      }
      sleepSync(25);
    }
  }

  core?.debug?.(`Invalid token warning cache lock timed out for ${cachePath}; writing best effort.`);
  return fn();
}

function writeInvalidAuthWarningCache(cachePath, warnedTokens, core) {
  if (!cachePath) {
    return;
  }

  try {
    withInvalidAuthWarningCacheLock(cachePath, core, () => {
      const mergedTokens = new Set([
        ...readInvalidAuthWarningCache(cachePath, core),
        ...warnedTokens,
      ]);
      fs.mkdirSync(path.dirname(cachePath), { recursive: true });
      const tempPath = `${cachePath}.${process.pid}.tmp`;
      fs.writeFileSync(
        tempPath,
        `${JSON.stringify({ tokens: Array.from(mergedTokens).sort() }, null, 2)}\n`
      );
      fs.renameSync(tempPath, cachePath);
    });
  } catch (error) {
    core?.debug?.(`Unable to update invalid token warning cache ${cachePath}: ${error.message}`);
  }
}

function shouldWarnInvalidAuth(tokenId, core) {
  if (invalidAuthWarningMemory.has(tokenId)) {
    return false;
  }

  const cachePath = getInvalidAuthWarningCachePath();
  const warnedTokens = readInvalidAuthWarningCache(cachePath, core);
  if (warnedTokens.has(tokenId)) {
    invalidAuthWarningMemory.add(tokenId);
    return false;
  }

  warnedTokens.add(tokenId);
  invalidAuthWarningMemory.add(tokenId);
  writeInvalidAuthWarningCache(cachePath, warnedTokens, core);
  return true;
}

/**
 * Check rate limit for a specific token.
 * @param {object} params
 * @param {object} params.Octokit - Octokit constructor (null when import failed)
 */
async function checkTokenRateLimit({ tokenInfo, github, core, Octokit }) {
  if (!Octokit) {
    // Import failed at the refresh-cycle level — return a conservative
    // synthetic budget so this token is deprioritised but still usable
    // as a last resort.
    const reset = Date.now() + 3600000;
    const conservativeGraphql = {
      limit: 5000,
      remaining: 250,
      used: 4750,
      reset,
      percentRemaining: 5,
    };
    return {
      limit: 5000,
      remaining: 250,
      used: 4750,
      reset,
      checked: Date.now(),
      percentUsed: 95,
      percentRemaining: 5,
      importFailed: true,
      graphql: conservativeGraphql,
    };
  }
  
  let token = tokenInfo.token;
  
  // For Apps, we need to mint a token first
  if (tokenInfo.type === 'APP' && !token) {
    token = await mintAppToken({ tokenInfo, core });
    tokenInfo.token = token;
    tokenInfo.tokenMinted = Date.now();
  }
  
  if (!token) {
    throw new Error('No token available');
  }
  
  const octokit = new Octokit({ auth: token });
  try {
    const { data } = await octokit.rateLimit.get();
    const core_limit = data.resources.core;
    const graphql_limit = data.resources.graphql;

    const percentUsed = core_limit.limit > 0 
      ? (core_limit.used / core_limit.limit) * 100
      : 0;

    return {
      limit: core_limit.limit,
      remaining: core_limit.remaining,
      used: core_limit.used,
      reset: core_limit.reset * 1000,
      checked: Date.now(),
      percentUsed,
      percentRemaining: 100 - percentUsed,
      invalidAuth: false,
      graphql: graphql_limit ? {
        limit: graphql_limit.limit,
        remaining: graphql_limit.remaining,
        used: graphql_limit.used,
        reset: graphql_limit.reset * 1000,
        percentRemaining: graphql_limit.limit > 0
          ? (graphql_limit.remaining / graphql_limit.limit) * 100 : 0,
      } : null,
    };
  } catch (error) {
    const isInvalidAuth =
      error?.status === 401 ||
      /bad credentials|requires authentication/i.test(String(error?.message || ''));

    if (!isInvalidAuth) {
      throw error;
    }

    if (shouldWarnInvalidAuth(tokenInfo.id, core)) {
      core?.warning?.(
        `Token ${tokenInfo.id} has invalid credentials (HTTP 401). ` +
        `It will be skipped until the backing secret is corrected.`
      );
    } else {
      core?.debug?.(
        `Token ${tokenInfo.id} still has invalid credentials; repeated warning suppressed.`
      );
    }

    return {
      limit: 5000,
      remaining: 0,
      used: 5000,
      reset: Date.now() + 3600000,
      checked: Date.now(),
      percentUsed: 100,
      percentRemaining: 0,
      invalidAuth: true,
      error: error?.message || 'Bad credentials',
    };
  }
}

/**
 * Mint a GitHub App installation token
 */
async function mintAppToken({ tokenInfo, core }) {
  try {
    const { createAppAuth } = await requireOrImport('@octokit/auth-app');
    const { Octokit } = await requireOrImport('@octokit/rest');
    
    const auth = createAppAuth({
      appId: tokenInfo.appId,
      privateKey: tokenInfo.privateKey,
    });
    
    // Get installation ID (assuming org-wide installation)
    const appOctokit = new Octokit({
      authStrategy: createAppAuth,
      auth: {
        appId: tokenInfo.appId,
        privateKey: tokenInfo.privateKey,
      },
    });
    
    const { data: installations } = await appOctokit.apps.listInstallations();
    
    if (installations.length === 0) {
      throw new Error('No installations found for app');
    }
    
    // Use first installation (typically the org)
    const installationId = installations[0].id;
    
    const { token } = await auth({
      type: 'installation',
      installationId,
    });
    
    core?.debug?.(`Minted token for ${tokenInfo.id}`);
    return token;
  } catch (error) {
    core?.warning?.(`Failed to mint app token for ${tokenInfo.id}: ${error.message}`);
    return null;
  }
}

/**
 * Get the optimal token for a given operation
 * 
 * @param {Object} options
 * @param {Object} options.github - GitHub API client
 * @param {Object} options.core - GitHub Actions core
 * @param {string[]} options.capabilities - Required capabilities
 * @param {string} options.preferredType - Prefer APP or PAT
 * @param {string} options.task - Specific task name for specialization matching
 * @param {number} options.minRemaining - Minimum remaining calls needed
 * @returns {Object} { token, source, remaining, percentUsed }
 */
async function getOptimalToken({ github, core, capabilities = [], preferredType = null, preferredSource = null, excludeSources = [], task = null, minRemaining = 100, rateResource = 'core' }) {
  // Refresh if stale
  const now = Date.now();
  if (now - tokenRegistry.lastRefresh > tokenRegistry.refreshInterval) {
    await refreshAllRateLimits({ github, core });
  }
  
  // Normalize capabilities up front so exclusive task selection enforces them too.
  const normalizedCapabilities = normalizeCapabilities(capabilities);
  const tokenHasCapabilities = (tokenInfo) =>
    normalizedCapabilities.every(cap =>
      Array.isArray(tokenInfo?.capabilities) && tokenInfo.capabilities.includes(cap)
    );

  // If a specific task is requested, first check for exclusive tokens
  if (task) {
    for (const [id, spec] of Object.entries(TOKEN_SPECIALIZATIONS)) {
      if (spec.exclusive && spec.primaryTasks.includes(task) && !excludeSources.includes(id)) {
        const tokenInfo = tokenRegistry.tokens.get(id);
        const budget = rateResource === 'graphql' ? tokenInfo?.graphqlRateLimit : tokenInfo?.rateLimit;
        if (tokenInfo && !tokenHasCapabilities(tokenInfo)) {
          core?.debug?.(
            `Skipping exclusive token ${id} for task '${task}': missing required capabilities`
          );
          continue;
        }
        if (tokenInfo && !tokenInfo.rateLimit?.invalidAuth && (budget?.remaining ?? 0) >= minRemaining) {
          core?.info?.(`Using exclusive token ${id} for task '${task}'`);
          let token = tokenInfo.token;
          if (tokenInfo.type === 'APP' && !token) {
            token = await mintAppToken({ tokenInfo, core });
            if (!token) {
              // Failed to mint token for exclusive task - don't fall through to general tokens
              core?.warning?.(
                `Failed to mint app token for exclusive task '${task}'. ` +
                  `Token ${id} is required but unavailable.`
              );
              return null;
            }
            tokenInfo.token = token;
          }
          if (token) {
            return {
              token,
              source: id,
              type: tokenInfo.type,
              remaining: budget?.remaining ?? 0,
              percentRemaining: budget?.percentRemaining ?? 0,
              percentUsed: 100 - (budget?.percentRemaining ?? 0),
              exclusive: true,
              task,
            };
          }
        }
      }
    }
  }
  
  // Filter tokens by capability
  const candidates = [];
  
  for (const [id, tokenInfo] of tokenRegistry.tokens) {
    if (excludeSources.includes(id)) continue;
    const spec = TOKEN_SPECIALIZATIONS[id];
    if (spec?.exclusive && (!task || !spec.primaryTasks.includes(task))) {
      core?.debug?.(
        `Skipping ${id}: exclusive token reserved for ${spec.primaryTasks.join(', ')}`
      );
      continue;
    }
    if (tokenInfo.rateLimit?.invalidAuth) {
      core?.debug?.(`Skipping ${id}: credentials marked invalid`);
      continue;
    }

    // Check capabilities
    const hasCapabilities = tokenHasCapabilities(tokenInfo);
    
    if (!hasCapabilities) {
      continue;
    }
    
    // Check if token has enough remaining capacity
    const budget = rateResource === 'graphql' ? tokenInfo.graphqlRateLimit : tokenInfo.rateLimit;
    const remaining = budget?.remaining ?? 0;
    if (remaining < minRemaining) {
      core?.debug?.(`Skipping ${id}: only ${remaining} remaining (need ${minRemaining})`);
      continue;
    }
    
    // Calculate score based on remaining capacity, priority, and task match
    const percentRemaining = budget?.percentRemaining ?? 0;
    const priorityBonus = tokenInfo.priority * 10;
    const typeBonus = preferredType && tokenInfo.type === preferredType ? 20 : 0;
    
    // Boost score if token is primary for this task
    let taskBonus = 0;
    if (task && spec && spec.primaryTasks.includes(task)) {
      taskBonus = 30; // Strong preference for primary tokens
      core?.debug?.(`${id} is primary for task '${task}', +30 bonus`);
    }
    
    const score = percentRemaining + priorityBonus + typeBonus + taskBonus;
    
    candidates.push({
      id,
      tokenInfo,
      score,
      remaining,
      percentRemaining,
      isPrimary: taskBonus > 0,
    });
  }
  
  if (candidates.length === 0) {
    core?.warning?.('No tokens available with required capabilities and capacity');
    return null;
  }
  
  // Sort by score (highest first)
  candidates.sort((a, b) =>
    Number(b.id === preferredSource) - Number(a.id === preferredSource) || b.score - a.score
  );

  while (candidates.length > 0) {
    const best = candidates[0];

    // Ensure token is available (mint if App)
    let token = best.tokenInfo.token;
    if (best.tokenInfo.type === 'APP' && !token) {
      token = await mintAppToken({ tokenInfo: best.tokenInfo, core });
      best.tokenInfo.token = token;
    }

    if (!token) {
      core?.warning?.(
        `Failed to mint app token for ${best.id}, trying next candidate`
      );
      candidates.shift();
      continue;
    }

    core?.info?.(`Selected token: ${best.id} (${best.remaining} remaining, ${best.percentRemaining.toFixed(1)}% capacity)${best.isPrimary ? ' [primary]' : ''}`);

    return {
      token,
      source: best.id,
      type: best.tokenInfo.type,
      remaining: best.remaining,
      percentRemaining: best.percentRemaining,
      percentUsed: 100 - best.percentRemaining,
      isPrimary: best.isPrimary,
      task,
    };
  }

  core?.warning?.('No tokens available after attempting to mint app tokens');
  return null;
}

/**
 * Update token usage after making API calls
 * This helps track usage between full refreshes
 * 
 * @param {string} tokenId - Token identifier
 * @param {number} callsMade - Number of API calls made
 * @param {'core'|'graphql'} rateResource - Budget consumed by the call
 */
function updateTokenUsage(tokenId, callsMade = 1, rateResource = 'core') {
  const tokenInfo = tokenRegistry.tokens.get(tokenId);
  const budget = rateResource === 'graphql' ? tokenInfo?.graphqlRateLimit : tokenInfo?.rateLimit;
  if (budget) {
    const priorUsed = Number.isFinite(budget.used)
      ? budget.used : Math.max(0, (budget.limit || 0) - budget.remaining);
    budget.remaining = Math.max(0, budget.remaining - callsMade);
    budget.used = priorUsed + callsMade;
    budget.percentUsed = budget.limit > 0
      ? ((budget.used / budget.limit) * 100).toFixed(1)
      : 0;
    budget.percentRemaining = 100 - budget.percentUsed;
  }
}

/**
 * Update token rate limit from response headers
 * More accurate than estimating
 * 
 * @param {string} tokenId - Token identifier
 * @param {Object} headers - Response headers with x-ratelimit-* values
 * @param {'core'|'graphql'} rateResource - Fallback resource when headers omit it
 */
function updateFromHeaders(tokenId, headers, rateResource = 'core') {
  const tokenInfo = tokenRegistry.tokens.get(tokenId);
  if (!tokenInfo) return;
  const headerResource = String(headers['x-ratelimit-resource'] || '').toLowerCase();
  const resource = ['core', 'graphql'].includes(headerResource) ? headerResource : rateResource;
  const budgetKey = resource === 'graphql' ? 'graphqlRateLimit' : 'rateLimit';
  
  const remaining = parseInt(headers['x-ratelimit-remaining'], 10);
  const limit = parseInt(headers['x-ratelimit-limit'], 10);
  const used = parseInt(headers['x-ratelimit-used'], 10);
  const reset = parseInt(headers['x-ratelimit-reset'], 10);
  
  if (Number.isFinite(remaining) && remaining >= 0 && Number.isFinite(limit) && limit > 0) {
    tokenInfo[budgetKey] = {
      limit,
      remaining,
      used: used || (limit - remaining),
      reset: reset ? reset * 1000 : tokenInfo[budgetKey]?.reset,
      checked: Date.now(),
      percentUsed: (limit - remaining) / limit * 100,
      percentRemaining: (remaining / limit) * 100,
    };
  } else if (remaining === 0) {
    const budget = tokenInfo[budgetKey] || {};
    tokenInfo[budgetKey] = {
      ...budget,
      remaining: 0,
      used: budget.limit > 0 ? budget.limit : budget.used,
      reset: reset ? reset * 1000 : budget.reset,
      checked: Date.now(),
      percentUsed: 100,
      percentRemaining: 0,
    };
  }
}

/**
 * Get a summary of all registered tokens and their status
 */
function getRegistrySummary() {
  const summary = [];
  
  for (const [id, tokenInfo] of tokenRegistry.tokens) {
    summary.push({
      id,
      type: tokenInfo.type,
      source: tokenInfo.source,
      account: tokenInfo.account,
      capabilities: tokenInfo.capabilities,
      rateLimit: {
        remaining: tokenInfo.rateLimit?.remaining ?? 'unknown',
        limit: tokenInfo.rateLimit?.limit ?? 'unknown',
        percentUsed: tokenInfo.rateLimit?.percentUsed ?? 'unknown',
        percentRemaining: tokenInfo.rateLimit?.percentRemaining ?? 'unknown',
        reset: tokenInfo.rateLimit?.reset 
          ? new Date(tokenInfo.rateLimit.reset).toISOString()
          : 'unknown',
      },
      status: getTokenStatus(tokenInfo),
    });
  }
  
  return summary;
}

/**
 * Check if the token registry has been initialized
 * @returns {boolean} True if registry contains tokens
 */
function isInitialized() {
  return tokenRegistry.tokens.size > 0;
}

/**
 * Get status label for a token based on remaining capacity
 */
function getTokenStatus(tokenInfo) {
  const remaining = tokenInfo.rateLimit?.remaining ?? 0;
  const limit = tokenInfo.rateLimit?.limit ?? 5000;
  const ratio = remaining / limit;
  
  if (ratio <= tokenRegistry.criticalThreshold) {
    return 'critical';
  } else if (ratio <= tokenRegistry.lowThreshold) {
    return 'low';
  } else if (ratio <= 0.5) {
    return 'moderate';
  } else {
    return 'healthy';
  }
}

/**
 * Check if any tokens are in critical state
 */
function hasHealthyTokens() {
  for (const [, tokenInfo] of tokenRegistry.tokens) {
    const status = getTokenStatus(tokenInfo);
    if (status === 'healthy' || status === 'moderate') {
      return true;
    }
  }
  return false;
}

/**
 * Get the token with most remaining capacity
 */
function getBestAvailableToken() {
  let best = null;
  let bestRemaining = -1;
  
  for (const [id, tokenInfo] of tokenRegistry.tokens) {
    const remaining = tokenInfo.rateLimit?.remaining ?? 0;
    if (remaining > bestRemaining) {
      best = { id, tokenInfo };
      bestRemaining = remaining;
    }
  }
  
  return best;
}

/**
 * Calculate estimated time until rate limits reset
 */
function getTimeUntilReset() {
  let earliestReset = Infinity;
  
  for (const [, tokenInfo] of tokenRegistry.tokens) {
    const reset = tokenInfo.rateLimit?.reset ?? Infinity;
    if (reset < earliestReset) {
      earliestReset = reset;
    }
  }
  
  if (earliestReset === Infinity) {
    return null;
  }
  
  const msUntilReset = earliestReset - Date.now();
  return Math.max(0, Math.ceil(msUntilReset / 1000 / 60)); // Minutes
}

/**
 * Should we defer operations due to rate limit pressure?
 */
function shouldDefer(minRemaining = 100) {
  for (const [, tokenInfo] of tokenRegistry.tokens) {
    if ((tokenInfo.rateLimit?.remaining ?? 0) >= minRemaining) {
      return false;
    }
  }
  return true;
}

module.exports = {
  initializeTokenRegistry,
  registerToken,
  refreshAllRateLimits,
  checkTokenRateLimit,
  getOptimalToken,
  isInitialized,
  updateTokenUsage,
  updateFromHeaders,
  getRegistrySummary,
  getTokenStatus,
  hasHealthyTokens,
  getBestAvailableToken,
  getTimeUntilReset,
  shouldDefer,
  requireOrImport,
  shouldWarnInvalidAuth,
  getInvalidAuthWarningCachePath,
  TOKEN_CAPABILITIES,
  TOKEN_SPECIALIZATIONS,
  tokenRegistry, // Export for testing/debugging
};
