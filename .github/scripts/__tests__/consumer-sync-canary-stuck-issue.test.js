'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const {
  reconcileCanaryStuckIssue,
  formatCanaryStuckIssueBody,
} = require('../consumer_sync/consumer_sync_canary_stuck_issue.js');
const { withRetry } = require('../github-api-with-retry.js');

function mockGithub({ issues = [] } = {}) {
  const calls = { createdIssues: [], updatedIssues: [] };
  const api = {
    paginate: async (method) => {
      if (method === api.rest.issues.listForRepo) {
        return issues;
      }
      return [];
    },
    rest: {
      issues: {
        listForRepo: async () => ({ data: issues }),
        get: async ({ issue_number }) => ({
          data: issues.find((issue) => issue.number === issue_number),
        }),
        create: async (params) => {
          calls.createdIssues.push(params);
          return {
            data: {
              number: 1201,
              title: params.title,
              body: params.body,
              labels: (params.labels || []).map((name) => ({ name })),
            },
          };
        },
        update: async (params) => {
          calls.updatedIssues.push(params);
          return { data: { number: params.issue_number, state: params.state } };
        },
        addLabels: async (params) => {
          calls.labels = calls.labels || [];
          calls.labels.push(params);
          return { data: (params.labels || []).map((name) => ({ name })) };
        },
      },
    },
    calls,
  };
  return api;
}

function stuckReport() {
  return {
    sync_remediation: {
      canary_delivery_watch: {
        max_age_hours: 24,
        past_limit_count: 1,
        past_limit_with_open_thread_count: 1,
        pull_requests: [
          {
            repo: 'stranske/trip-planner',
            number: 2190,
            age_hours: 30,
            past_limit: true,
            mergeStateStatus: 'BLOCKED',
            open_review_thread_count: 1,
          },
        ],
      },
    },
  };
}

function cleanReport() {
  return {
    sync_remediation: {
      canary_delivery_watch: {
        max_age_hours: 24,
        past_limit_count: 0,
        past_limit_with_open_thread_count: 0,
        pull_requests: [],
        lookup_errors: [],
        complete: true,
      },
    },
  };
}

const context = { repo: { owner: 'stranske', repo: 'Workflows' } };
const core = { info() {}, notice() {} };

function withRetryFor(github) {
  return async (fn, opts = {}) => fn(opts.github || github);
}

test('reconcileCanaryStuckIssue opens once and updates on a second stuck run', async () => {
  const github = mockGithub();
  const first = await reconcileCanaryStuckIssue({
    github,
    context,
    core,
    report: stuckReport(),
    withRetry: withRetryFor(github),
    runUrl: 'https://example/run/1',
  });
  assert.equal(first.opened, true);
  assert.equal(github.calls.createdIssues.length, 1);
  assert.deepEqual(new Set(github.calls.createdIssues[0].labels), new Set(['priority:high', 'consumer-sync']));
  assert.doesNotMatch(github.calls.createdIssues[0].body, /automated/);

  const existingBody = github.calls.createdIssues[0].body;
  const github2 = mockGithub({
    issues: [
      {
        number: 1201,
        title: '🚧 Canary sync delivery standing still',
        body: existingBody,
        labels: [{ name: 'consumer-sync' }, { name: 'priority:high' }],
      },
    ],
  });
  const second = await reconcileCanaryStuckIssue({
    github: github2,
    context,
    core,
    report: stuckReport(),
    withRetry: withRetryFor(github2),
    runUrl: 'https://example/run/2',
  });
  assert.equal(second.opened, true);
  assert.equal(github2.calls.createdIssues.length, 0);
  assert.equal(github2.calls.updatedIssues.length, 1);
});

test('reconcileCanaryStuckIssue closes the alert when no canary is past the limit', async () => {
  const body =
    '## Canary\n<!-- consumer-sync-canary-stuck:v1 {"schema":"consumer-sync-canary-stuck-issue/v1"} -->';
  const github = mockGithub({
    issues: [
      {
        number: 1201,
        title: '🚧 Canary sync delivery standing still',
        body,
        labels: [{ name: 'consumer-sync' }, { name: 'priority:high' }],
      },
    ],
  });
  const result = await reconcileCanaryStuckIssue({
    github,
    context,
    core,
    report: cleanReport(),
    withRetry,
    runUrl: 'https://example/run/3',
  });
  assert.equal(result.closed, true);
  assert.equal(github.calls.updatedIssues.length, 1);
  assert.equal(github.calls.updatedIssues[0].state, 'closed');
});

test('reconcileCanaryStuckIssue leaves the alert open when the watch report is incomplete', async () => {
  const body =
    '## Canary\n<!-- consumer-sync-canary-stuck:v1 {"schema":"consumer-sync-canary-stuck-issue/v1"} -->';
  const github = mockGithub({
    issues: [
      {
        number: 1201,
        title: '🚧 Canary sync delivery standing still',
        body,
        labels: [{ name: 'consumer-sync' }, { name: 'priority:high' }],
      },
    ],
  });
  const incompleteReport = {
    sync_remediation: {
      canary_delivery_watch: {
        max_age_hours: 24,
        past_limit_count: 0,
        past_limit_with_open_thread_count: 0,
        pull_requests: [],
        lookup_errors: ['owner/canary: open sync pull request lookup failed'],
        complete: false,
      },
    },
  };
  const result = await reconcileCanaryStuckIssue({
    github,
    context,
    core,
    report: incompleteReport,
    withRetry,
    runUrl: 'https://example/run/4',
  });
  assert.equal(result.closed, false);
  assert.equal(result.skippedIncomplete, true);
  assert.equal(github.calls.updatedIssues.length, 0);
});

test('reconcileCanaryStuckIssue does not close on an empty drift report', async () => {
  const body =
    '## Canary\n<!-- consumer-sync-canary-stuck:v1 {"schema":"consumer-sync-canary-stuck-issue/v1"} -->';
  const github = mockGithub({
    issues: [
      {
        number: 1201,
        title: '🚧 Canary sync delivery standing still',
        body,
        labels: [{ name: 'consumer-sync' }, { name: 'priority:high' }],
      },
    ],
  });
  const result = await reconcileCanaryStuckIssue({
    github,
    context,
    core,
    report: {},
    withRetry,
    runUrl: 'https://example/run/5',
  });
  assert.equal(result.closed, false);
  assert.equal(result.skippedIncomplete, true);
  assert.equal(github.calls.updatedIssues.length, 0);
});

test('formatCanaryStuckIssueBody renders unknown when open_review_thread_count is null', () => {
  const body = formatCanaryStuckIssueBody({
    max_age_hours: 24,
    past_limit_count: 1,
    past_limit_with_open_thread_count: 0,
    pull_requests: [
      {
        repo: 'stranske/trip-planner',
        number: 2190,
        age_hours: 30,
        past_limit: true,
        mergeStateStatus: 'BLOCKED',
        open_review_thread_count: null,
      },
    ],
  });
  assert.match(body, /unknown open review thread count/);
  assert.doesNotMatch(body, /0 open review threads/);
});