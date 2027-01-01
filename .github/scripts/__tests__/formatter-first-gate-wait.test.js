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

test('isFormatterOnlyFailedJobs recognises the gate-summary job name some receivers use', () => {
  assert.equal(isFormatterOnlyFailedJobs(['Python CI / lint-ruff', 'gate-summary']), true);
  assert.equal(isFormatterOnlyFailedJobs(['Python CI / lint-ruff', 'Gate / gate-summary']), true);
  assert.equal(isFormatterOnlyFailedJobs(['Python CI / pytest', 'gate-summary']), false);
  assert.equal(isFormatterOnlyFailedJobs(['Python CI / lint-ruff', 'coverage-summary']), false);
  assert.equal(isFormatterOnlyFailedJobs(['gate-summary']), false);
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

async function withFakeClock(fn) {
  let nowMs = 0;
  const realDateNow = Date.now;
  const realSetTimeout = globalThis.setTimeout;
  Date.now = () => nowMs;
  globalThis.setTimeout = (callback, ms = 0, ...args) => {
    nowMs += Math.max(0, Number(ms) || 0);
    queueMicrotask(() => callback(...args));
    return 0;
  };
  try {
    return await fn(() => nowMs);
  } finally {
    Date.now = realDateNow;
    globalThis.setTimeout = realSetTimeout;
  }
}

test('maybeWaitForFormatterFirst performs the 300-second lookup when formatter pushes at 285s', async () => {
  await withFakeClock(async (getNow) => {
    const headSha = 'a'.repeat(40);
    const newHead = 'b'.repeat(40);
    const pollTimes = [];
    const listTimes = [];
    const github = {
      rest: {
        pulls: {
          get: async () => {
            const now = getNow();
            pollTimes.push(now);
            return {
              data: {
                head: { sha: now >= 285000 ? newHead : headSha },
                state: 'open',
                draft: false,
                body: '',
                labels: [],
              },
            };
          },
        },
        actions: {
          listWorkflowRuns: { apiName: 'listRuns' },
        },
      },
    };
    const paginateWithRetry = async (method, params) => {
      listTimes.push({ now: getNow(), headSha: params.head_sha });
      if (params.head_sha === newHead && getNow() >= 285000) {
        return [{ id: 99, head_sha: newHead }];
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
      failedJobNames: ['python ci / lint-format', 'summary'],
      isLocalLoopOwned: () => false,
      isAgentsPaused: () => false,
      process: { env: {} },
    });

    assert.equal(result.hit, true);
    assert.equal(result.new_head, newHead);
    assert.equal(result.waited_ms, 300000);
    assert.equal(pollTimes[pollTimes.length - 1], 300000);
    assert.deepEqual(listTimes, [{ now: 300000, headSha: newHead }]);
  });
});

test('maybeWaitForFormatterFirst checks Gate when final PR refresh sees a new head', async () => {
  await withFakeClock(async () => {
    const headSha = 'a'.repeat(40);
    const newHead = 'c'.repeat(40);
    let pullCalls = 0;
    const github = {
      rest: {
        pulls: {
          get: async () => {
            pullCalls += 1;
            // Polls during the wait (0..300s = 11 polls) see the old head;
            // the post-wait PR refresh sees the formatter's new head.
            const sha = pullCalls > 11 ? newHead : headSha;
            return {
              data: {
                head: { sha },
                state: 'open',
                draft: false,
                body: '',
                labels: [],
              },
            };
          },
        },
        actions: {
          listWorkflowRuns: { apiName: 'listRuns' },
        },
      },
    };
    const listHeads = [];
    const paginateWithRetry = async (method, params) => {
      listHeads.push(params.head_sha);
      if (params.head_sha === newHead) {
        return [{ id: 101, head_sha: newHead }];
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
      failedJobNames: ['python ci / lint-format'],
      isLocalLoopOwned: () => false,
      isAgentsPaused: () => false,
      process: { env: {} },
    });

    assert.equal(result.hit, true);
    assert.equal(result.new_head, newHead);
    assert.equal(result.eligibility_stop, undefined);
    assert.deepEqual(listHeads, [newHead]);
  });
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
