'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const {
  failedJobNamesFromGateJobs,
  isFormatterOnlyFailedJobs,
  maybeWaitForFormatterFirst,
} = require('../formatter_first_gate_wait.js');

const isFailure = (c) => c === 'failure' || c === 'timed_out';

test('isFormatterOnlyFailedJobs accepts lint-format and lint-ruff only', () => {
  assert.equal(
    isFormatterOnlyFailedJobs(['python ci / lint-format', 'summary']),
    true,
  );
  assert.equal(
    isFormatterOnlyFailedJobs(['python ci / lint-ruff', 'summary']),
    true,
  );
  assert.equal(
    isFormatterOnlyFailedJobs(['python ci / lint-format', 'python ci / pytest']),
    false,
  );
});

test('failedJobNamesFromGateJobs collects failed job names', () => {
  const names = failedJobNamesFromGateJobs([
    { name: 'lint-format', conclusion: 'failure' },
    { name: 'summary', conclusion: 'success' },
  ], isFailure);
  assert.deepEqual(names, ['lint-format']);
});

test('maybeWaitForFormatterFirst polls head before the first sleep', async () => {
  const headSha = 'a'.repeat(40);
  const newHead = 'b'.repeat(40);
  let pullCalls = 0;
  const github = {
    rest: {
      pulls: {
        get: async () => {
          pullCalls += 1;
          return { data: { head: { sha: pullCalls > 1 ? newHead : headSha }, state: 'open', draft: false, labels: [] } };
        },
      },
      actions: {
        listWorkflowRuns: { apiName: 'listRuns' },
      },
    },
  };
  let listCalls = 0;
  const paginateWithRetry = async (method, params) => {
    listCalls += 1;
    if (params.head_sha === newHead) {
      return [{ id: 42 }];
    }
    return [];
  };
  const result = await maybeWaitForFormatterFirst({
    github,
    withRetry: (fn) => fn(github),
    paginateWithRetry,
    core: { info: () => {}, warning: () => {}, summary: null },
    fs: { appendFileSync: () => {} },
    owner: 'o',
    repo: 'r',
    prNumber: 1,
    headSha,
    gateWorkflowId: 9,
    failedJobNames: ['lint-format', 'summary'],
    isLocalLoopOwned: () => false,
    isAgentsPaused: () => false,
    process: { env: { FORMATTER_FIRST_MAX_WAIT_MS: '500', FORMATTER_FIRST_POLL_MS: '200' } },
  });

  assert.equal(result.hit, true);
  assert.equal(pullCalls, 2);
  assert.ok(listCalls >= 1);
});

test('maybeWaitForFormatterFirst stops when the head changes without a Gate run', async () => {
  const headSha = 'a'.repeat(40);
  const newHead = 'b'.repeat(40);
  const runWait = (liveHead) => {
    const github = {
      rest: {
        pulls: {
          get: async () => ({
            data: { head: { sha: liveHead }, state: 'open', draft: false, labels: [] },
          }),
        },
        actions: { listWorkflowRuns: {} },
      },
    };
    return maybeWaitForFormatterFirst({
      github,
      withRetry: (fn) => fn(github),
      paginateWithRetry: async () => [],
      core: { info: () => {}, warning: () => {}, summary: null },
      fs: { appendFileSync: () => {} },
      owner: 'o',
      repo: 'r',
      prNumber: 1,
      headSha,
      gateWorkflowId: 9,
      failedJobNames: ['lint-format', 'summary'],
      isLocalLoopOwned: () => false,
      isAgentsPaused: () => false,
      process: { env: { FORMATTER_FIRST_MAX_WAIT_MS: '20', FORMATTER_FIRST_POLL_MS: '5' } },
    });
  };

  const moved = await runWait(newHead);
  assert.equal(moved.hit, false);
  assert.equal(moved.eligibility_stop, 'head_changed_after_wait');

  const unchanged = await runWait(headSha);
  assert.equal(unchanged.hit, false);
  assert.equal(unchanged.eligibility_stop, undefined);
});
