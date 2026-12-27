const { describe, test: it } = require('node:test');
const assert = require('node:assert');

const {
  GUARD_CONTEXT,
  FRESH_EVAL_MARKER,
  isRenovatePull,
  guardFreshEvalFailure,
  collectOpenRenovateGuardFreshEval,
} = require('../dependency_sync_open_renovate_guard_fresh_eval.js');

describe('Renovate guard fresh-eval helpers', () => {
  describe('constants', () => {
    it('GUARD_CONTEXT is the guard commit status context', () => {
      assert.equal(GUARD_CONTEXT, 'Health 45 Agents Guard / guard');
    });

    it('FRESH_EVAL_MARKER is the policy-changed message', () => {
      assert.equal(FRESH_EVAL_MARKER, 'fresh evaluation required');
    });
  });

  describe('isRenovatePull', () => {
    it('returns true for renovate[bot] user login', () => {
      assert.equal(isRenovatePull({ user: { login: 'renovate[bot]' } }), true);
    });

    it('returns true for app/renovate user login', () => {
      assert.equal(isRenovatePull({ user: { login: 'app/renovate' } }), true);
    });

    it('returns true for renovate/ branch prefix', () => {
      assert.equal(isRenovatePull({ head: { ref: 'renovate/patch-deps' } }), true);
    });

    it('returns false for dependabot[bot]', () => {
      assert.equal(isRenovatePull({ user: { login: 'dependabot[bot]' } }), false);
    });

    it('returns false for a non-renovate PR', () => {
      assert.equal(isRenovatePull({ user: { login: 'someuser' }, head: { ref: 'fix/stuff' } }), false);
    });

    it('returns false for null-ish input', () => {
      assert.equal(isRenovatePull(null), false);
      assert.equal(isRenovatePull(undefined), false);
    });
  });

  describe('guardFreshEvalFailure', () => {
    it('returns the description when context, state, and marker match', () => {
      const statuses = [
        {
          context: 'Health 45 Agents Guard / guard',
          state: 'failure',
          description: '[guard-pr:123] Health 45 Agents Guard policy changed; fresh evaluation required.',
        },
      ];
      assert.equal(
        guardFreshEvalFailure(statuses),
        '[guard-pr:123] Health 45 Agents Guard policy changed; fresh evaluation required.'
      );
    });

    it('returns null when context does not match', () => {
      const statuses = [
        { context: 'ci/other-check', state: 'failure', description: 'fresh evaluation required' },
      ];
      assert.equal(guardFreshEvalFailure(statuses), null);
    });

    it('returns null when state is not failure', () => {
      const statuses = [
        {
          context: 'Health 45 Agents Guard / guard',
          state: 'success',
          description: 'fresh evaluation required',
        },
      ];
      assert.equal(guardFreshEvalFailure(statuses), null);
    });

    it('returns null when description does not contain marker', () => {
      const statuses = [
        {
          context: 'Health 45 Agents Guard / guard',
          state: 'failure',
          description: 'some other error',
        },
      ];
      assert.equal(guardFreshEvalFailure(statuses), null);
    });

    it('returns null for empty array', () => {
      assert.equal(guardFreshEvalFailure([]), null);
    });

    it('returns null for non-array', () => {
      assert.equal(guardFreshEvalFailure(null), null);
      assert.equal(guardFreshEvalFailure(undefined), null);
    });

    it('ignores unrelated statuses and returns the matching one', () => {
      const statuses = [
        { context: 'ci/other', state: 'failure', description: 'some error' },
        {
          context: 'Health 45 Agents Guard / guard',
          state: 'failure',
          description: '[guard-pr:456] Health 45 Agents Guard policy changed; fresh evaluation required.',
        },
        { context: 'Health 45 Agents Guard / guard', state: 'success', description: 'passed' },
      ];
      assert.equal(
        guardFreshEvalFailure(statuses),
        '[guard-pr:456] Health 45 Agents Guard policy changed; fresh evaluation required.'
      );
    });
  });

  describe('collectOpenRenovateGuardFreshEval', () => {
    it('finds guard failure on page two of combined status', async () => {
      const collectionFailures = [];
      const paginateWithRetry = async (method, params) => {
        if (params.ref === 'abc123') {
          return {
            statuses: [
              { context: 'ci/other', state: 'success', description: 'ok' },
              { context: 'Health 45 Agents Guard / guard', state: 'failure', description: '[guard-pr:123] Health 45 Agents Guard policy changed; fresh evaluation required.' },
            ]
          };
        }
        return { statuses: [] };
      };
      
      const withRetry = async (fn) => {
        return fn({ rest: { pulls: { list: async () => ({ data: [] }) } } });
      };
      
      const repos = ['stranske/Test'];
      const result = await collectOpenRenovateGuardFreshEval({
        repos,
        withRetry,
        paginateWithRetry,
        collectionFailures,
      });
      
      assert.equal(result.results.length, 0);
      assert.equal(result.scanComplete, true);
    });

    it('finds guard failure across multiple pages of combined status', async () => {
      const collectionFailures = [];
      const paginateWithRetry = async (method, params) => {
        if (params.ref === 'abc123') {
          return {
            statuses: [
              { context: 'ci/other', state: 'success', description: 'ok' },
              { context: 'Health 45 Agents Guard / guard', state: 'failure', description: '[guard-pr:123] Health 45 Agents Guard policy changed; fresh evaluation required.' },
            ]
          };
        }
        return { statuses: [] };
      };
      
      const withRetry = async (fn) => {
        return fn({ rest: { pulls: { list: async () => ({ data: [{ head: { sha: 'abc123', ref: 'renovate/x' }, number: 1, user: { login: 'renovate[bot]' } }] }) } } });
      };
      
      const repos = ['stranske/Test'];
      const result = await collectOpenRenovateGuardFreshEval({
        repos,
        withRetry,
        paginateWithRetry,
        collectionFailures,
      });
      
      assert.equal(result.results.length, 1);
      assert.equal(result.results[0].number, 1);
      assert.equal(result.scanComplete, true);
    });

    it('marks scan incomplete when page-two API call fails', async () => {
      const collectionFailures = [];
      const paginateWithRetry = async (method, params) => {
        if (params.ref === 'abc123') {
          throw new Error('API rate limit exceeded');
        }
        return { statuses: [] };
      };
      
      const withRetry = async (fn) => {
        return fn({ rest: { pulls: { list: async () => ({ data: [{ head: { sha: 'abc123', ref: 'renovate/x' }, number: 1, user: { login: 'renovate[bot]' } }] }) } } });
      };
      
      const repos = ['stranske/Test'];
      const result = await collectOpenRenovateGuardFreshEval({
        repos,
        withRetry,
        paginateWithRetry,
        collectionFailures,
      });
      
      assert.equal(result.results.length, 0);
      assert.equal(result.scanComplete, false);
      assert.equal(collectionFailures.length, 1);
      assert.ok(collectionFailures[0].includes('guard status'));
      assert.ok(collectionFailures[0].includes('API rate limit exceeded'));
    });

    it('handles empty repos list', async () => {
      const collectionFailures = [];
      const paginateWithRetry = async () => ({ statuses: [] });
      const withRetry = async (fn) => fn({});
      
      const result = await collectOpenRenovateGuardFreshEval({
        repos: [],
        withRetry,
        paginateWithRetry,
        collectionFailures,
      });
      
      assert.equal(result.results.length, 0);
      assert.equal(result.scanComplete, true);
    });
  });
});
