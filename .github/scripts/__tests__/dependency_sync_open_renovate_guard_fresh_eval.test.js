'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const {
  GUARD_CONTEXT,
  FRESH_EVAL_MARKER,
  isRenovatePull,
  guardFreshEvalFailure,
  collectOpenRenovateGuardFreshEval,
} = require('../dependency_sync_open_renovate_guard_fresh_eval.js');

test('isRenovatePull recognizes renovate author and branch', () => {
  assert.equal(isRenovatePull({ user: { login: 'renovate[bot]' }, head: { ref: 'feature/x' } }), true);
  assert.equal(isRenovatePull({ user: { login: 'human' }, head: { ref: 'renovate/foo' } }), true);
  assert.equal(isRenovatePull({ user: { login: 'human' }, head: { ref: 'feature/x' } }), false);
});

test('guardFreshEvalFailure finds blocking guard context with fresh-eval text', () => {
  const description = '[guard-pr:1] Health 45 Agents Guard policy changed; fresh evaluation required.';
  assert.equal(
    guardFreshEvalFailure([
      { context: 'ci', state: 'success', description: 'ok' },
      { context: GUARD_CONTEXT, state: 'failure', description },
    ]),
    description,
  );
  assert.equal(
    guardFreshEvalFailure([{ context: GUARD_CONTEXT, state: 'success', description }]),
    null,
  );
  assert.equal(
    guardFreshEvalFailure([{
      context: GUARD_CONTEXT,
      state: 'failure',
      description: 'blocked for another reason',
    }]),
    null,
  );
});

test('collectOpenRenovateGuardFreshEval scans open renovate pulls only', async () => {
  const calls = [];
  const withRetry = (fn) => fn({
    rest: {
      pulls: {
        list: async (args) => {
          calls.push(['pulls.list', args]);
          return {
            data: [
              {
                number: 9,
                user: { login: 'renovate[bot]' },
                head: { ref: 'renovate/x', sha: 'abc' },
              },
              {
                number: 10,
                user: { login: 'human' },
                head: { ref: 'feature/y', sha: 'def' },
              },
            ],
          };
        },
      },
      repos: {
        getCombinedStatusForRef: async (args) => {
          calls.push(['getCombinedStatusForRef', args]);
          if (args.ref === 'abc') {
            return {
              data: {
                statuses: [{
                  context: GUARD_CONTEXT,
                  state: 'failure',
                  description: `stuck ${FRESH_EVAL_MARKER}`,
                }],
              },
            };
          }
          return { data: { statuses: [] } };
        },
      },
    },
  });
  const collectionFailures = [];
  const result = await collectOpenRenovateGuardFreshEval({
    repos: ['stranske/App'],
    withRetry,
    collectionFailures,
  });
  assert.equal(result.length, 1);
  assert.equal(result[0].repo, 'stranske/App');
  assert.equal(result[0].number, 9);
  assert.match(result[0].guard_description, /fresh evaluation required/);
  assert.equal(collectionFailures.length, 0);
  assert.equal(calls.filter(([name]) => name === 'getCombinedStatusForRef').length, 1);
});