const { describe, test: it } = require('node:test');
const assert = require('node:assert');

const {
  GUARD_CONTEXT,
  FRESH_EVAL_MARKER,
  isRenovatePull,
  guardFreshEvalFailure,
  collectOpenRenovateGuardFreshEval,
} = require('../dependency_sync_open_renovate_guard_fresh_eval.js');

const LIST_COMMIT_STATUSES = Symbol('listCommitStatusesForRef');
const GUARD_FAILURE = {
  context: GUARD_CONTEXT,
  state: 'failure',
  description: '[guard-pr:123] Health 45 Agents Guard policy changed; fresh evaluation required.',
};

function renovatePr(sha = 'abc123') {
  return {
    head: { sha, ref: 'renovate/x' },
    number: 1,
    user: { login: 'renovate[bot]' },
  };
}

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
      const statuses = [GUARD_FAILURE];
      assert.equal(guardFreshEvalFailure(statuses), GUARD_FAILURE.description);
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
          context: GUARD_CONTEXT,
          state: 'success',
          description: 'fresh evaluation required',
        },
      ];
      assert.equal(guardFreshEvalFailure(statuses), null);
    });

    it('returns null when description does not contain marker', () => {
      const statuses = [
        {
          context: GUARD_CONTEXT,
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

    it('returns null when a newer guard success follows an older fresh-eval failure', () => {
      const statuses = [
        { context: GUARD_CONTEXT, state: 'success', description: 'passed' },
        GUARD_FAILURE,
      ];
      assert.equal(guardFreshEvalFailure(statuses), null);
    });

    it('returns the description when the newer guard status is the fresh-eval failure', () => {
      const statuses = [
        GUARD_FAILURE,
        { context: GUARD_CONTEXT, state: 'success', description: 'passed' },
      ];
      assert.equal(guardFreshEvalFailure(statuses), GUARD_FAILURE.description);
    });

    it('orders by created_at then id when timestamps are present', () => {
      const statuses = [
        { ...GUARD_FAILURE, id: 1, created_at: '2026-12-01T00:00:00Z' },
        { context: GUARD_CONTEXT, state: 'success', description: 'passed', id: 2, created_at: '2026-12-02T00:00:00Z' },
      ];
      assert.equal(guardFreshEvalFailure(statuses), null);
      const tied = [
        { context: GUARD_CONTEXT, state: 'success', description: 'passed', id: 3, created_at: '2026-12-02T00:00:00Z' },
        { ...GUARD_FAILURE, id: 4, created_at: '2026-12-02T00:00:00Z' },
      ];
      assert.equal(guardFreshEvalFailure(tied), GUARD_FAILURE.description);
    });

    it('ignores unrelated statuses and returns the matching one', () => {
      const statuses = [
        { context: 'ci/other', state: 'failure', description: 'some error' },
        {
          context: GUARD_CONTEXT,
          state: 'failure',
          description: '[guard-pr:456] Health 45 Agents Guard policy changed; fresh evaluation required.',
        },
        { context: GUARD_CONTEXT, state: 'success', description: 'passed' },
      ];
      assert.equal(
        guardFreshEvalFailure(statuses),
        '[guard-pr:456] Health 45 Agents Guard policy changed; fresh evaluation required.',
      );
    });
  });

  describe('collectOpenRenovateGuardFreshEval', () => {
    it('paginates exact-head statuses through the retry adapter and finds guard failure on a later page', async () => {
      const collectionFailures = [];
      const statusPages = {
        abc123: [
          Array.from({ length: 100 }, (_, index) => ({
            context: `ci/page-one-${index}`,
            state: 'success',
            description: 'ok',
          })),
          [GUARD_FAILURE],
        ],
      };
      const realPaginate = async (method, params) => {
        assert.strictEqual(method, LIST_COMMIT_STATUSES);
        const pages = statusPages[params.ref] || [];
        let page = 1;
        const merged = [];
        for (;;) {
          const chunk = pages[page - 1];
          if (!chunk) break;
          merged.push(...chunk);
          page += 1;
          if (!pages[page - 1]) break;
        }
        return merged;
      };
      const withRetry = async (fn) => fn({
        rest: { pulls: { list: async () => ({ data: [renovatePr()] }) } },
      });
      const result = await collectOpenRenovateGuardFreshEval({
        repos: ['stranske/Test'],
        withRetry,
        paginateWithRetry: realPaginate,
        listCommitStatusesForRef: LIST_COMMIT_STATUSES,
        collectionFailures,
      });
      assert.equal(result.results.length, 1);
      assert.equal(result.results[0].guard_description, GUARD_FAILURE.description);
      assert.equal(result.scanComplete, true);
      assert.equal(collectionFailures.length, 0);
    });

    it('does not count a fresh-eval failure superseded by a newer guard success on the same head', async () => {
      const collectionFailures = [];
      const paginateWithRetry = async (method, params) => {
        assert.strictEqual(method, LIST_COMMIT_STATUSES);
        assert.equal(params.ref, 'abc123');
        return [
          { context: GUARD_CONTEXT, state: 'success', description: 'passed' },
          GUARD_FAILURE,
        ];
      };
      const withRetry = async (fn) => fn({
        rest: { pulls: { list: async () => ({ data: [renovatePr()] }) } },
      });
      const result = await collectOpenRenovateGuardFreshEval({
        repos: ['stranske/Test'],
        withRetry,
        paginateWithRetry,
        listCommitStatusesForRef: LIST_COMMIT_STATUSES,
        collectionFailures,
      });
      assert.equal(result.results.length, 0);
      assert.equal(result.scanComplete, true);
      assert.equal(collectionFailures.length, 0);
    });

    it('marks scan incomplete when open-PR listing fails', async () => {
      const collectionFailures = [];
      const withRetry = async (fn) => fn({
        rest: {
          pulls: {
            list: async () => {
              throw new Error('open pulls unavailable');
            },
          },
        },
      });
      const result = await collectOpenRenovateGuardFreshEval({
        repos: ['stranske/Test'],
        withRetry,
        paginateWithRetry: async () => [],
        listCommitStatusesForRef: LIST_COMMIT_STATUSES,
        collectionFailures,
      });
      assert.equal(result.results.length, 0);
      assert.equal(result.scanComplete, false);
      assert.equal(collectionFailures.length, 1);
      assert.ok(collectionFailures[0].includes('open pulls'));
    });

    it('marks scan incomplete when status pagination fails', async () => {
      const collectionFailures = [];
      const paginateWithRetry = async (method, params) => {
        assert.strictEqual(method, LIST_COMMIT_STATUSES);
        if (params.ref === 'abc123') throw new Error('API rate limit exceeded');
        return [];
      };
      const withRetry = async (fn) => fn({
        rest: { pulls: { list: async () => ({ data: [renovatePr()] }) } },
      });
      const result = await collectOpenRenovateGuardFreshEval({
        repos: ['stranske/Test'],
        withRetry,
        paginateWithRetry,
        listCommitStatusesForRef: LIST_COMMIT_STATUSES,
        collectionFailures,
      });
      assert.equal(result.results.length, 0);
      assert.equal(result.scanComplete, false);
      assert.equal(collectionFailures.length, 1);
      assert.ok(collectionFailures[0].includes('guard status'));
    });

    it('marks scan incomplete when paginateWithRetry returns a non-array inventory', async () => {
      const collectionFailures = [];
      const withRetry = async (fn) => fn({
        rest: { pulls: { list: async () => ({ data: [renovatePr()] }) } },
      });
      const result = await collectOpenRenovateGuardFreshEval({
        repos: ['stranske/Test'],
        withRetry,
        paginateWithRetry: async () => ({ statuses: [] }),
        listCommitStatusesForRef: LIST_COMMIT_STATUSES,
        collectionFailures,
      });
      assert.equal(result.results.length, 0);
      assert.equal(result.scanComplete, false);
      assert.ok(collectionFailures[0].includes('incomplete status inventory'));
    });

    it('handles empty repos list', async () => {
      const collectionFailures = [];
      const result = await collectOpenRenovateGuardFreshEval({
        repos: [],
        withRetry: async (fn) => fn({}),
        paginateWithRetry: async () => [],
        listCommitStatusesForRef: LIST_COMMIT_STATUSES,
        collectionFailures,
      });
      assert.equal(result.results.length, 0);
      assert.equal(result.scanComplete, true);
    });
  });
});