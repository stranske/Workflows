'use strict';

/**
 * Tests for token_load_balancer.js key exported functions.
 * Covers shouldDefer, getBestAvailableToken, and hasHealthyTokens
 * using the real implementation against constructed inputs (no mocks of the module).
 *
 * Issue: stranske/Workflows#2335
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const balancer = require(path.resolve(__dirname, '..', 'token_load_balancer.js'));

/**
 * Helper: clear the shared token registry and seed it with a controlled set.
 * Each entry in `tokens` is { id, remaining, limit? }.
 */
function seedRegistry(tokens) {
  balancer.tokenRegistry.tokens.clear();
  balancer.tokenRegistry.lastRefresh = 0;
  for (const { id, remaining, limit = 5000 } of tokens) {
    balancer.registerToken({
      id,
      token: `fake-token-${id}`,
      type: 'PAT',
      source: id,
      capabilities: ['read-repo', 'write-repo'],
      priority: 5,
    });
    // Override the rateLimit that registerToken sets to control remaining.
    const info = balancer.tokenRegistry.tokens.get(id);
    info.rateLimit.remaining = remaining;
    info.rateLimit.limit = limit;
    info.rateLimit.used = limit - remaining;
    info.rateLimit.percentUsed = ((limit - remaining) / limit) * 100;
    info.rateLimit.percentRemaining = (remaining / limit) * 100;
  }
}

test('owner PAT is never chosen for a general task', async () => {
  seedRegistry([
    { id: 'SERVICE_BOT_PAT', remaining: 250, limit: 5000 }, // 5% remaining
    { id: 'OWNER_PR_PAT', remaining: 5000, limit: 5000 },   // 100% remaining
  ]);
  balancer.tokenRegistry.lastRefresh = Date.now();
  for (const token of balancer.tokenRegistry.tokens.values()) {
    token.capabilities = [...balancer.TOKEN_CAPABILITIES.PAT];
  }

  const general = await balancer.getOptimalToken({ task: null });
  assert.equal(general?.source, 'SERVICE_BOT_PAT');

  const preferredOwnerGeneral = await balancer.getOptimalToken({
    task: null,
    preferredSource: 'OWNER_PR_PAT',
  });
  assert.equal(preferredOwnerGeneral?.source, 'SERVICE_BOT_PAT');

  // When SERVICE_BOT_PAT is below minRemaining, general selection returns null
  // instead of falling back to the exclusive OWNER_PR_PAT.
  const belowExplicitMin = await balancer.getOptimalToken({ task: null, minRemaining: 300 });
  assert.equal(belowExplicitMin, null);

  balancer.tokenRegistry.tokens.get('SERVICE_BOT_PAT').rateLimit.remaining = 50;
  balancer.tokenRegistry.tokens.get('SERVICE_BOT_PAT').rateLimit.percentRemaining = 1;
  const belowDefaultMin = await balancer.getOptimalToken({ task: null });
  assert.equal(belowDefaultMin, null);

  const nonOwnerTask = await balancer.getOptimalToken({ task: 'verifier' });
  assert.equal(nonOwnerTask, null);

  const ownerExclusive = await balancer.getOptimalToken({ task: 'pr-creation-as-owner' });
  assert.equal(ownerExclusive?.source, 'OWNER_PR_PAT');
  assert.equal(ownerExclusive?.exclusive, true);
});

test('exclusive KEEPALIVE_APP is isolated from general tasks', async () => {
  seedRegistry([
    { id: 'SERVICE_BOT_PAT', remaining: 250, limit: 5000 },
  ]);
  balancer.registerToken({
    id: 'KEEPALIVE_APP',
    token: 'fake-token-KEEPALIVE_APP',
    type: 'APP',
    source: 'KEEPALIVE_APP',
    capabilities: [...balancer.TOKEN_CAPABILITIES.APP],
    priority: 10,
  });
  balancer.tokenRegistry.lastRefresh = Date.now();

  const general = await balancer.getOptimalToken({ task: null });
  assert.equal(general?.source, 'SERVICE_BOT_PAT');

  const exhaustedGeneral = await balancer.getOptimalToken({ task: null, minRemaining: 300 });
  assert.equal(exhaustedGeneral, null);

  const keepaliveExclusive = await balancer.getOptimalToken({ task: 'keepalive-loop' });
  assert.equal(keepaliveExclusive?.source, 'KEEPALIVE_APP');
  assert.equal(keepaliveExclusive?.exclusive, true);
  assert.equal(keepaliveExclusive?.percentRemaining, 100);
});

for (const [label, scriptsDir] of [
  ['Workflows', path.resolve(__dirname, '..')],
  ['consumer', path.resolve(__dirname, '../../../templates/consumer-repo/.github/scripts')],
]) {
  test(`${label}: hosted keepalive tasks rotate onto exclusive KEEPALIVE_APP when general pools are exhausted`, async (t) => {
    const targetBalancer = require(path.join(scriptsDir, 'token_load_balancer.js'));
    const { createTokenAwareRetry } = require(path.join(scriptsDir, 'github-api-with-retry.js'));
    const { ensureRateLimitWrapped } = require(path.join(scriptsDir, 'github-rate-limited-wrapper.js'));

    const previousTokens = new Map(targetBalancer.tokenRegistry.tokens);
    const previousRefresh = targetBalancer.tokenRegistry.lastRefresh;
    t.after(() => {
      targetBalancer.tokenRegistry.tokens.clear();
      for (const [key, value] of previousTokens) {
        targetBalancer.tokenRegistry.tokens.set(key, value);
      }
      targetBalancer.tokenRegistry.lastRefresh = previousRefresh;
    });

    const resetExhaustedGeneralWithHealthyKeepalive = () => {
      targetBalancer.tokenRegistry.tokens.clear();
      targetBalancer.registerToken({
        id: 'SERVICE_BOT_PAT',
        token: 'fake-token-SERVICE_BOT_PAT',
        type: 'PAT',
        source: 'SERVICE_BOT_PAT',
        capabilities: [...targetBalancer.TOKEN_CAPABILITIES.PAT],
        priority: 5,
      });
      const serviceInfo = targetBalancer.tokenRegistry.tokens.get('SERVICE_BOT_PAT');
      serviceInfo.rateLimit.remaining = 0;
      serviceInfo.rateLimit.used = 5000;
      serviceInfo.rateLimit.percentUsed = 100;
      serviceInfo.rateLimit.percentRemaining = 0;

      targetBalancer.registerToken({
        id: 'KEEPALIVE_APP',
        token: 'fake-token-KEEPALIVE_APP',
        type: 'APP',
        source: 'KEEPALIVE_APP',
        capabilities: [...targetBalancer.TOKEN_CAPABILITIES.APP],
        priority: 10,
      });
      targetBalancer.tokenRegistry.lastRefresh = Date.now();
    };

    for (const keepaliveTask of [
      'keepalive-loop',
      'keepalive-label-check',
      'keepalive-productivity',
    ]) {
      resetExhaustedGeneralWithHealthyKeepalive();

      const selected = await targetBalancer.getOptimalToken({
        excludeSources: ['SERVICE_BOT_PAT'],
        capabilities: ['issues:read'],
        task: keepaliveTask,
      });
      assert.equal(selected?.source, 'KEEPALIVE_APP');
      assert.equal(selected?.exclusive, true);

      // Simulate starting on an exhausted general client and rotating onto KEEPALIVE_APP on 403.
      targetBalancer.tokenRegistry.tokens.get('KEEPALIVE_APP').rateLimit.remaining = 0;
      targetBalancer.tokenRegistry.tokens.get('KEEPALIVE_APP').rateLimit.percentRemaining = 0;
      const attemptedClients = [];
      const makeOctokit = (poolName) => ({
        poolName,
        hook: {},
        request() {},
        getOctokit: (nextToken) =>
          makeOctokit(nextToken === 'fake-token-KEEPALIVE_APP' ? 'KEEPALIVE_APP' : nextToken),
        rest: {
          pulls: {
            async get() {
              attemptedClients.push(poolName);
              if (poolName !== 'KEEPALIVE_APP') {
                // Restore healthy KEEPALIVE_APP capacity for retry rotation after initial exhaustion.
                const keepaliveInfo = targetBalancer.tokenRegistry.tokens.get('KEEPALIVE_APP');
                keepaliveInfo.rateLimit.remaining = 5000;
                keepaliveInfo.rateLimit.used = 0;
                keepaliveInfo.rateLimit.percentUsed = 0;
                keepaliveInfo.rateLimit.percentRemaining = 100;
                const error = new Error('API rate limit exceeded');
                error.status = 403;
                error.response = { headers: { 'x-ratelimit-remaining': '0' } };
                throw error;
              }
              return { data: { number: 42 }, headers: {} };
            },
          },
        },
      });

      if (keepaliveTask === 'keepalive-loop') {
        const wrapped = await ensureRateLimitWrapped({
          github: makeOctokit('GITHUB_TOKEN'),
          env: {},
          task: keepaliveTask,
        });
        const response = await wrapped.rest.pulls.get({ owner: 'o', repo: 'r', pull_number: 42 });
        assert.equal(response.data.number, 42);
      } else {
        const retryClient = await createTokenAwareRetry({
          github: makeOctokit('GITHUB_TOKEN'),
          env: {},
          tokenRegistry: targetBalancer,
          task: keepaliveTask,
        });
        const response = await retryClient.withRetry(
          (client) => client.rest.pulls.get({ owner: 'o', repo: 'r', pull_number: 42 }),
          { maxRetries: 1, initialDelay: 1 },
        );
        assert.equal(response.data.number, 42);
      }
      assert.deepEqual(attemptedClients, ['GITHUB_TOKEN', 'KEEPALIVE_APP']);
    }

    resetExhaustedGeneralWithHealthyKeepalive();
    for (const nonKeepaliveTask of [
      null,
      'verifier',
      'gate-keepalive-checklist',
      'issue-bridge-keepalive',
      'keepalive-sweep',
    ]) {
      const rejected = await targetBalancer.getOptimalToken({
        excludeSources: ['SERVICE_BOT_PAT'],
        task: nonKeepaliveTask,
      });
      assert.equal(rejected, null);
    }

    // Exclusive keepalive selection must still enforce required capabilities rather
    // than returning an APP token that lacks statuses or cross-repo scopes.
    for (const keepaliveTask of [
      'keepalive-loop',
      'keepalive-label-check',
      'keepalive-productivity',
    ]) {
      resetExhaustedGeneralWithHealthyKeepalive();
      const disallowedStatuses = await targetBalancer.getOptimalToken({
        capabilities: ['statuses:write'],
        task: keepaliveTask,
      });
      assert.equal(disallowedStatuses, null);

      const serviceInfo = targetBalancer.tokenRegistry.tokens.get('SERVICE_BOT_PAT');
      serviceInfo.rateLimit.remaining = 1000;
      serviceInfo.rateLimit.used = 4000;
      serviceInfo.rateLimit.percentUsed = 80;
      serviceInfo.rateLimit.percentRemaining = 20;

      const fallbackForStatuses = await targetBalancer.getOptimalToken({
        capabilities: ['statuses:write'],
        task: keepaliveTask,
      });
      assert.equal(fallbackForStatuses?.source, 'SERVICE_BOT_PAT');
    }
  });
}

test('Maint 71 review reads prefer the service-bot quota over the owner quota', async () => {
  seedRegistry([
    { id: 'OWNER_PR_PAT', remaining: 5000 },
    { id: 'ACTIONS_BOT_PAT', remaining: 4000 },
    { id: 'SERVICE_BOT_PAT', remaining: 500 },
  ]);
  balancer.tokenRegistry.lastRefresh = Date.now();
  for (const token of balancer.tokenRegistry.tokens.values()) {
    token.capabilities.push('cross-repo');
  }

  const selected = await balancer.getOptimalToken({
    capabilities: ['cross-repo', 'pulls:read'],
    preferredType: 'PAT',
    preferredSource: 'SERVICE_BOT_PAT',
    task: 'maint71-review-thread-read',
    minRemaining: 100,
  });
  assert.equal(selected?.source, 'SERVICE_BOT_PAT');

  const rotated = await balancer.getOptimalToken({
    capabilities: ['cross-repo', 'pulls:read'],
    preferredSource: 'SERVICE_BOT_PAT',
    excludeSources: ['SERVICE_BOT_PAT'],
    minRemaining: 100,
  });
  assert.equal(rotated?.source, 'ACTIONS_BOT_PAT');

  const exhaustedNonExclusive = await balancer.getOptimalToken({
    capabilities: ['cross-repo', 'pulls:read'],
    preferredSource: 'SERVICE_BOT_PAT',
    excludeSources: ['SERVICE_BOT_PAT', 'ACTIONS_BOT_PAT'],
    minRemaining: 100,
  });
  assert.equal(exhaustedNonExclusive, null);
});

test('GraphQL read selection ignores exhausted REST core and rejects exhausted GraphQL', async () => {
  seedRegistry([
    { id: 'ACTIONS_BOT_PAT', remaining: 5000 },
    { id: 'SERVICE_BOT_PAT', remaining: 0 },
  ]);
  balancer.tokenRegistry.lastRefresh = Date.now();
  for (const token of balancer.tokenRegistry.tokens.values()) {
    token.capabilities.push('cross-repo');
  }
  balancer.tokenRegistry.tokens.get('SERVICE_BOT_PAT').graphqlRateLimit = {
    remaining: 4000, percentRemaining: 80,
  };
  balancer.tokenRegistry.tokens.get('ACTIONS_BOT_PAT').graphqlRateLimit = {
    remaining: 0, percentRemaining: 0,
  };
  const selected = await balancer.getOptimalToken({
    capabilities: ['cross-repo', 'pulls:read'],
    preferredSource: 'SERVICE_BOT_PAT',
    rateResource: 'graphql',
  });
  assert.equal(selected?.source, 'SERVICE_BOT_PAT');
  const excluded = await balancer.getOptimalToken({
    capabilities: ['cross-repo', 'pulls:read'],
    rateResource: 'graphql',
    excludeSources: ['SERVICE_BOT_PAT'],
  });
  assert.equal(excluded, null);
});

test('GraphQL usage accounting exhausts only the GraphQL budget', async () => {
  seedRegistry([{ id: 'SERVICE_BOT_PAT', remaining: 5000 }]);
  balancer.tokenRegistry.lastRefresh = Date.now();
  const token = balancer.tokenRegistry.tokens.get('SERVICE_BOT_PAT');
  token.graphqlRateLimit = { limit: 5000, remaining: 1, used: 4999, percentRemaining: 0.02 };

  balancer.updateTokenUsage('SERVICE_BOT_PAT', 1, 'graphql');
  assert.equal(token.graphqlRateLimit.remaining, 0);
  assert.equal(token.rateLimit.remaining, 5000);
  assert.equal(await balancer.getOptimalToken({ rateResource: 'graphql', minRemaining: 1 }), null);
});

test('rate headers update their own resource and preserve the other budget', () => {
  seedRegistry([{ id: 'SERVICE_BOT_PAT', remaining: 5000 }]);
  const token = balancer.tokenRegistry.tokens.get('SERVICE_BOT_PAT');
  token.graphqlRateLimit = { limit: 5000, remaining: 2000, used: 3000 };

  balancer.updateFromHeaders('SERVICE_BOT_PAT', {
    'x-ratelimit-resource': 'graphql',
    'x-ratelimit-limit': '5000',
    'x-ratelimit-remaining': '0',
    'x-ratelimit-used': '5000',
  });
  assert.equal(token.graphqlRateLimit.remaining, 0);
  assert.equal(token.rateLimit.remaining, 5000);

  balancer.updateFromHeaders('SERVICE_BOT_PAT', {
    'x-ratelimit-limit': '5000',
    'x-ratelimit-remaining': '4000',
  }, 'graphql');
  assert.equal(token.graphqlRateLimit.remaining, 4000);
  assert.equal(token.rateLimit.remaining, 5000);
});

test('import failure still offers a token for GraphQL', async () => {
  balancer.tokenRegistry.tokens.clear();
  balancer.tokenRegistry.lastRefresh = Date.now();
  balancer.registerToken({
    id: 'SERVICE_BOT_PAT',
    token: 'fake-token-SERVICE_BOT_PAT',
    type: 'PAT',
    source: 'SERVICE_BOT_PAT',
    capabilities: [...balancer.TOKEN_CAPABILITIES.PAT],
    priority: 5,
  });
  const tokenInfo = balancer.tokenRegistry.tokens.get('SERVICE_BOT_PAT');
  const rateLimit = await balancer.checkTokenRateLimit({
    tokenInfo,
    Octokit: null,
    core: { debug: () => {} },
  });
  tokenInfo.rateLimit = rateLimit;
  tokenInfo.graphqlRateLimit = rateLimit.graphql || null;

  assert.equal(rateLimit.importFailed, true);
  assert.equal(rateLimit.graphql?.remaining, 250);

  const coreSelection = await balancer.getOptimalToken({
    rateResource: 'core',
    minRemaining: 100,
  });
  assert.equal(coreSelection?.source, 'SERVICE_BOT_PAT');

  const graphqlSelection = await balancer.getOptimalToken({
    rateResource: 'graphql',
    minRemaining: 100,
  });
  assert.equal(graphqlSelection?.source, 'SERVICE_BOT_PAT');
});

test('a partial GraphQL header with zero remaining blocks token reselection', async () => {
  seedRegistry([{ id: 'SERVICE_BOT_PAT', remaining: 5000 }]);
  balancer.tokenRegistry.lastRefresh = Date.now();
  const token = balancer.tokenRegistry.tokens.get('SERVICE_BOT_PAT');
  token.graphqlRateLimit = { limit: 5000, remaining: 100, used: 4900, percentRemaining: 2 };

  balancer.updateFromHeaders('SERVICE_BOT_PAT', {
    'x-ratelimit-remaining': '0',
  }, 'graphql');
  assert.equal(token.graphqlRateLimit.remaining, 0);
  assert.equal(token.rateLimit.remaining, 5000);
  assert.equal(await balancer.getOptimalToken({ rateResource: 'graphql', minRemaining: 1 }), null);
});

// ---------------------------------------------------------------------------
// shouldDefer
// ---------------------------------------------------------------------------

test('shouldDefer: returns false when at least one token exceeds the threshold', () => {
  seedRegistry([
    { id: 'TOKEN_A', remaining: 50 },
    { id: 'TOKEN_B', remaining: 500 },
  ]);
  // Default threshold is 100; TOKEN_B (500) >= 100 → should NOT defer.
  assert.equal(balancer.shouldDefer(), false);
});

test('shouldDefer: returns true when all tokens are below the threshold', () => {
  seedRegistry([
    { id: 'TOKEN_A', remaining: 30 },
    { id: 'TOKEN_B', remaining: 5 },
  ]);
  // Both are below the default threshold of 100 → should defer.
  assert.equal(balancer.shouldDefer(), true);
});

test('shouldDefer: returns true when exactly at threshold (< not <=)', () => {
  // shouldDefer loops for remaining >= minRemaining to return false.
  // So remaining === 100 returns false (not deferred); remaining === 99 defers.
  seedRegistry([{ id: 'TOKEN_A', remaining: 100 }]);
  assert.equal(balancer.shouldDefer(100), false);

  seedRegistry([{ id: 'TOKEN_A', remaining: 99 }]);
  assert.equal(balancer.shouldDefer(100), true);
});

test('shouldDefer: returns true when registry is empty', () => {
  balancer.tokenRegistry.tokens.clear();
  // No tokens → loop never executes → falls through to return true.
  assert.equal(balancer.shouldDefer(), true);
});

test('shouldDefer: respects custom minRemaining argument', () => {
  seedRegistry([{ id: 'TOKEN_A', remaining: 200 }]);
  assert.equal(balancer.shouldDefer(500), true);  // 200 < 500 → defer
  assert.equal(balancer.shouldDefer(200), false); // 200 >= 200 → proceed
  assert.equal(balancer.shouldDefer(50), false);  // 200 >= 50  → proceed
});

// ---------------------------------------------------------------------------
// getBestAvailableToken
// ---------------------------------------------------------------------------

test('getBestAvailableToken: returns the token with highest remaining capacity', () => {
  seedRegistry([
    { id: 'LOW',  remaining: 100 },
    { id: 'HIGH', remaining: 4000 },
    { id: 'MID',  remaining: 1000 },
  ]);
  const best = balancer.getBestAvailableToken();
  assert.ok(best !== null, 'expected a token to be returned');
  assert.equal(best.id, 'HIGH');
});

test('getBestAvailableToken: returns null when registry is empty', () => {
  balancer.tokenRegistry.tokens.clear();
  const best = balancer.getBestAvailableToken();
  // With no tokens, bestRemaining stays -1 and best stays null.
  assert.equal(best, null);
});

test('getBestAvailableToken: returns the only token when registry has one entry', () => {
  seedRegistry([{ id: 'ONLY', remaining: 42 }]);
  const best = balancer.getBestAvailableToken();
  assert.ok(best !== null);
  assert.equal(best.id, 'ONLY');
});

test('getBestAvailableToken: handles tokens with zero remaining', () => {
  seedRegistry([
    { id: 'ZERO_A', remaining: 0 },
    { id: 'ZERO_B', remaining: 0 },
    { id: 'ONE',    remaining: 1 },
  ]);
  const best = balancer.getBestAvailableToken();
  assert.equal(best.id, 'ONE');
});

// ---------------------------------------------------------------------------
// hasHealthyTokens
// ---------------------------------------------------------------------------

test('hasHealthyTokens: returns true when a token has healthy remaining (>50%)', () => {
  seedRegistry([{ id: 'HEALTHY', remaining: 3000, limit: 5000 }]);
  // 3000/5000 = 60% → status = 'healthy' → hasHealthyTokens = true.
  assert.equal(balancer.hasHealthyTokens(), true);
});

test('hasHealthyTokens: returns true when a token is moderate (>20% and <=50%)', () => {
  seedRegistry([{ id: 'MODERATE', remaining: 1500, limit: 5000 }]);
  // 1500/5000 = 30% → status = 'moderate' → hasHealthyTokens = true.
  assert.equal(balancer.hasHealthyTokens(), true);
});

test('hasHealthyTokens: returns false when all tokens are at critical level', () => {
  // criticalThreshold = 5%, so remaining/limit <= 0.05 → 'critical'.
  seedRegistry([
    { id: 'CRITICAL_A', remaining: 50,  limit: 5000 }, // 1%
    { id: 'CRITICAL_B', remaining: 200, limit: 5000 }, // 4%
  ]);
  assert.equal(balancer.hasHealthyTokens(), false);
});

test('hasHealthyTokens: returns false when all tokens are at low level', () => {
  // lowThreshold = 20%, so between 5% and 20% = 'low'.
  seedRegistry([
    { id: 'LOW_A', remaining: 500,  limit: 5000 }, // 10%
    { id: 'LOW_B', remaining: 800,  limit: 5000 }, // 16%
  ]);
  assert.equal(balancer.hasHealthyTokens(), false);
});

test('hasHealthyTokens: returns false when registry is empty', () => {
  balancer.tokenRegistry.tokens.clear();
  assert.equal(balancer.hasHealthyTokens(), false);
});

test('hasHealthyTokens: returns true when mixed critical and healthy tokens exist', () => {
  seedRegistry([
    { id: 'CRITICAL', remaining: 10,   limit: 5000 }, // 0.2% → critical
    { id: 'HEALTHY',  remaining: 3000, limit: 5000 }, // 60%  → healthy
  ]);
  assert.equal(balancer.hasHealthyTokens(), true);
});

// ---------------------------------------------------------------------------
// statuses:write capability filtering
//
// Regression guard for the defect these cover: `statuses:write` aliased to the generic
// `write-repo`, which GITHUB_TOKEN, PAT *and* APP all claim, so declaring the capability
// filtered nothing and the balancer could hand out an App installation without the Commit
// statuses scope. Observed in stranske/Orchestrator on 2026-08-23: the Gate's own status post
// selected WORKFLOWS_APP and got a 403, the swallow left the previous status in place, and a
// fully green run kept a red `Gate / gate` that nothing could clear.
// ---------------------------------------------------------------------------

test('TOKEN_CAPABILITIES: statuses is held by GITHUB_TOKEN and PAT but NOT by APP', () => {
  assert.ok(balancer.TOKEN_CAPABILITIES.GITHUB_TOKEN.includes('statuses'));
  assert.ok(balancer.TOKEN_CAPABILITIES.PAT.includes('statuses'));
  assert.equal(
    balancer.TOKEN_CAPABILITIES.APP.includes('statuses'),
    false,
    'APP must not claim `statuses`: an App installation only has Commit statuses if it was '
    + 'granted them, and the installations in use were not. A wrong entry here is silent -- the '
    + 'balancer hands out a token that 403s on POST /statuses/{sha}.'
  );
});

// A multi-token "the App must not win on capacity" test was written and then REMOVED. Selection
// scores `percentRemaining + priority*10 + typeBonus + taskBonus`, so an ineligible App with more
// headroom should out-score a statuses-capable token -- but the test passed even with the alias
// deliberately broken, i.e. for a reason not established (getOptimalToken refreshes rate limits,
// which appears to discard seeded capacities). A test that passes for an unknown reason is a false
// comfort, not coverage, so the guard here is the two assertions below, both of which DO fail when
// the alias is reverted to ['write-repo']: the table itself, and the App-only selection.

/** Register a single token of one type, healthy, so eligibility alone decides the answer. */
function seedOnly(type) {
  balancer.tokenRegistry.tokens.clear();
  // Keep lastRefresh fresh so getOptimalToken does not call refreshAllRateLimits against
  // fake credentials (401 → invalidAuth / remaining 0), which would mask capability checks.
  balancer.tokenRegistry.lastRefresh = Date.now();
  balancer.registerToken({
    id: type,
    token: `fake-token-${type}`,
    type,
    source: type,
    capabilities: balancer.TOKEN_CAPABILITIES[type],
    priority: 5,
  });
  const info = balancer.tokenRegistry.tokens.get(type);
  info.rateLimit.remaining = 5000;
  info.rateLimit.limit = 5000;
  info.rateLimit.used = 0;
  info.rateLimit.percentUsed = 0;
  info.rateLimit.percentRemaining = 100;
}

test('a broad write-repo request still accepts APP, so the fix narrowed nothing else', async () => {
  // Asserted on ELIGIBILITY, not on who wins: selection is deterministic given equal capacity,
  // so "APP shows up eventually" would never hold regardless of the capability tables.
  seedOnly('APP');
  const selection = await balancer.getOptimalToken({
    capabilities: ['contents:write'],
    minRemaining: 1,
  });
  assert.equal(
    selection?.source ?? null,
    'APP',
    'APP should still satisfy a generic write-repo request; if it does not, the capability change '
    + 'over-narrowed and every App-backed caller just lost its token'
  );
});

test('statuses:write with only an APP registered returns no token rather than a doomed one', async () => {
  balancer.tokenRegistry.tokens.clear();
  // Same as seedOnly: avoid rate-limit refresh against the fake token so a null selection
  // means the statuses capability filter worked, not invalidAuth from a 401.
  balancer.tokenRegistry.lastRefresh = Date.now();
  balancer.registerToken({
    id: 'APP',
    token: 'fake-token-APP',
    type: 'APP',
    source: 'APP',
    capabilities: balancer.TOKEN_CAPABILITIES.APP,
    priority: 5,
  });
  const info = balancer.tokenRegistry.tokens.get('APP');
  info.rateLimit.remaining = 5000;
  info.rateLimit.limit = 5000;
  info.rateLimit.percentRemaining = 100;

  const selection = await balancer.getOptimalToken({
    capabilities: ['statuses:write'],
    minRemaining: 1,
  });
  assert.equal(
    selection?.source ?? null,
    null,
    'handing back an APP that cannot write statuses is worse than handing back nothing: the '
    + 'caller falls through to its own github client, which is the token that actually has the scope'
  );
});
