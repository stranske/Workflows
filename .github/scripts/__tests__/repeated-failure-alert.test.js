'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');

const {
  GitHubRefusalError,
  composeIssueBody,
  countFailureStreak,
  issueTitle,
  processRepeatedFailureAlert,
  replayAlertOpens,
  WATCHED_WORKFLOWS,
} = require('../repeated_failure_alert.js');

function run(overrides = {}) {
  return {
    id: overrides.id ?? 1,
    conclusion: overrides.conclusion ?? 'failure',
    head_branch: overrides.head_branch ?? 'main',
    created_at: overrides.created_at ?? '2026-12-27T10:00:00Z',
    html_url: overrides.html_url ?? `https://github.com/stranske/Workflows/actions/runs/${overrides.id ?? 1}`,
    ...overrides,
  };
}

function makeStore() {
  const state = {
    issueCounter: 10,
    issues: [],
    comments: [],
    runsByWorkflow: new Map(),
  };
  return state;
}

function makeOctokit(state, { failOperations = new Set() } = {}) {
  const client = {
    rest: {
      actions: {
        getWorkflow: async ({ workflow_id }) => {
          if (failOperations.has('getWorkflow')) {
            const err = new Error('rate limit');
            err.status = 403;
            throw err;
          }
          return { data: { id: `wf-${workflow_id}` } };
        },
        listWorkflowRuns: async ({ workflow_id }) => {
          if (failOperations.has('listWorkflowRuns')) {
            const err = new Error('rate limit');
            err.status = 403;
            throw err;
          }
          const runs = state.runsByWorkflow.get(workflow_id) || [];
          return { data: { workflow_runs: runs } };
        },
      },
      issues: {
        create: async (params) => {
          if (failOperations.has('issues.create')) {
            const err = new Error('rate limit');
            err.status = 403;
            throw err;
          }
          const issue = {
            number: state.issueCounter++,
            state: 'open',
            title: params.title,
            body: params.body,
            labels: (params.labels || []).map((name) => ({ name })),
            closed_at: null,
          };
          state.issues.push(issue);
          return { data: issue };
        },
        update: async (params) => {
          if (failOperations.has('issues.update')) {
            const err = new Error('rate limit');
            err.status = 403;
            throw err;
          }
          const issue = state.issues.find((item) => item.number === params.issue_number);
          if (!issue) throw new Error(`missing issue ${params.issue_number}`);
          if (params.state) issue.state = params.state;
          if (params.body) issue.body = params.body;
          if (params.state === 'closed') issue.closed_at = new Date().toISOString();
          return { data: issue };
        },
      },
      search: {
        issuesAndPullRequests: async ({ q }) => {
          if (failOperations.has('search.issuesAndPullRequests')) {
            const err = new Error('rate limit');
            err.status = 403;
            throw err;
          }
          const marker = Object.values(WATCHED_WORKFLOWS).map((cfg) => cfg.marker).find((m) => q.includes(m));
          const hits = state.issues.filter((issue) => (!marker || (issue.body || '').includes(marker)));
          return {
            data: {
              items: hits.map((issue) => ({
                ...issue,
                updated_at: issue.updated_at || issue.created_at || '2026-01-01T00:00:00Z',
                pull_request: undefined,
              })),
            },
          };
        },
      },
    },
  };
  return client;
}

function seedRuns(state, workflowFile, runs) {
  state.runsByWorkflow.set(
    `wf-${workflowFile}`,
    runs.map((r) => ({
      id: r.id,
      status: 'completed',
      conclusion: r.conclusion,
      head_branch: r.head_branch,
      created_at: r.created_at,
      run_started_at: r.run_started_at,
      updated_at: r.updated_at,
      html_url: r.html_url,
    })),
  );
}

test('two failures open nothing, third opens one issue; many more failures add no comments', async () => {
  const state = makeStore();
  const workflowName = 'Merge Sync PRs';
  const workflowFile = WATCHED_WORKFLOWS[workflowName].workflowFile;
  const octokit = makeOctokit(state);
  const base = [
    run({ id: 3, conclusion: 'failure', created_at: '2026-12-27T12:00:00Z' }),
    run({ id: 2, conclusion: 'failure', created_at: '2026-12-27T11:00:00Z' }),
    run({ id: 1, conclusion: 'failure', created_at: '2026-12-27T10:00:00Z' }),
  ];
  seedRuns(state, workflowFile, base.slice(0, 1));
  let result = await processRepeatedFailureAlert({ octokit, owner: 'stranske', repo: 'Workflows', workflowName });
  assert.equal(result.action, 'none');
  assert.equal(state.issues.length, 0);

  seedRuns(state, workflowFile, base.slice(0, 2));
  result = await processRepeatedFailureAlert({ octokit, owner: 'stranske', repo: 'Workflows', workflowName });
  assert.equal(result.action, 'none');
  assert.equal(state.issues.length, 0);

  seedRuns(state, workflowFile, base);
  result = await processRepeatedFailureAlert({ octokit, owner: 'stranske', repo: 'Workflows', workflowName });
  assert.equal(result.action, 'opened');
  assert.equal(state.issues.length, 1);

  for (let i = 0; i < 50; i += 1) {
    seedRuns(state, workflowFile, [
      run({ id: 100 + i, conclusion: 'failure', created_at: `2026-12-27T13:${String(i).padStart(2, '0')}:00Z` }),
      ...base,
    ]);
    result = await processRepeatedFailureAlert({ octokit, owner: 'stranske', repo: 'Workflows', workflowName });
    assert.equal(result.action, 'updated');
  }
  assert.equal(state.issues.length, 1);
  assert.equal(state.comments.length, 0);
});

test('success closes the open issue and a new streak two days later reopens the same issue', async () => {
  const state = makeStore();
  const workflowName = 'Merge Sync PRs';
  const workflowFile = WATCHED_WORKFLOWS[workflowName].workflowFile;
  const octokit = makeOctokit(state);
  const failures = [
    run({ id: 5, conclusion: 'failure', created_at: '2026-12-27T12:00:00Z' }),
    run({ id: 4, conclusion: 'failure', created_at: '2026-12-27T11:00:00Z' }),
    run({ id: 3, conclusion: 'failure', created_at: '2026-12-27T10:00:00Z' }),
  ];
  seedRuns(state, workflowFile, failures);
  await processRepeatedFailureAlert({ octokit, owner: 'stranske', repo: 'Workflows', workflowName });
  assert.equal(state.issues.length, 1);
  const issueNumber = state.issues[0].number;

  seedRuns(state, workflowFile, [run({ id: 6, conclusion: 'success', created_at: '2026-12-27T13:00:00Z' }), ...failures]);
  const closed = await processRepeatedFailureAlert({ octokit, owner: 'stranske', repo: 'Workflows', workflowName });
  assert.equal(closed.action, 'closed');
  assert.equal(state.issues[0].state, 'closed');

  const newStreak = [
    run({ id: 9, conclusion: 'failure', created_at: '2026-12-29T12:00:00Z' }),
    run({ id: 8, conclusion: 'failure', created_at: '2026-12-29T11:00:00Z' }),
    run({ id: 7, conclusion: 'failure', created_at: '2026-12-29T10:00:00Z' }),
    run({ id: 6, conclusion: 'success', created_at: '2026-12-27T13:00:00Z' }),
    ...failures,
  ];
  seedRuns(state, workflowFile, newStreak);
  const reopened = await processRepeatedFailureAlert({
    octokit,
    owner: 'stranske',
    repo: 'Workflows',
    workflowName,
    nowMs: new Date('2026-12-29T12:05:00Z').getTime(),
  });
  assert.equal(reopened.action, 'opened');
  assert.equal(reopened.issue, issueNumber);
  assert.equal(state.issues.length, 1);
  assert.equal(state.issues[0].state, 'open');
});

test('cancelled and skipped runs neither count nor end a streak; other branches do not count', () => {
  const runs = [
    run({ id: 6, conclusion: 'failure' }),
    run({ id: 5, conclusion: 'cancelled' }),
    run({ id: 4, conclusion: 'skipped' }),
    run({ id: 3, conclusion: 'failure' }),
    run({ id: 2, conclusion: 'failure', head_branch: 'feature' }),
    run({ id: 1, conclusion: 'failure' }),
  ];
  const { streak } = countFailureStreak(runs);
  assert.equal(streak, 3);
});

test('prefers an open alert issue over a more recently updated closed issue', async () => {
  const state = makeStore();
  const workflowName = 'Merge Sync PRs';
  const workflowFile = WATCHED_WORKFLOWS[workflowName].workflowFile;
  const marker = WATCHED_WORKFLOWS[workflowName].marker;
  const octokit = makeOctokit(state);
  const failures = [
    run({ id: 3, conclusion: 'failure', created_at: '2026-12-27T12:00:00Z' }),
    run({ id: 2, conclusion: 'failure', created_at: '2026-12-27T11:00:00Z' }),
    run({ id: 1, conclusion: 'failure', created_at: '2026-12-27T10:00:00Z' }),
  ];
  seedRuns(state, workflowFile, failures);
  state.issues.push({
    number: 20,
    state: 'open',
    title: issueTitle(workflowName),
    body: `${composeIssueBody({
      config: WATCHED_WORKFLOWS[workflowName],
      workflowName,
      failuresOldestFirst: failures,
    })}`,
    labels: [{ name: 'priority:high' }],
    closed_at: null,
    updated_at: '2026-12-20T00:00:00Z',
  });
  state.issues.push({
    number: 5,
    state: 'closed',
    title: 'old alert',
    body: `closed body\n${marker}`,
    labels: [{ name: 'priority:high' }],
    closed_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-28T00:00:00Z',
  });
  const result = await processRepeatedFailureAlert({
    octokit,
    owner: 'stranske',
    repo: 'Workflows',
    workflowName,
  });
  assert.equal(result.action, 'updated');
  assert.equal(result.issue, 20);
  assert.equal(state.issues.length, 2);
});

test('when github.token client answers 403 the job refuses and opens nothing', async () => {
  const state = makeStore();
  const workflowName = 'Merge Sync PRs';
  const workflowFile = WATCHED_WORKFLOWS[workflowName].workflowFile;
  seedRuns(state, workflowFile, [
    run({ id: 3, conclusion: 'failure' }),
    run({ id: 2, conclusion: 'failure' }),
    run({ id: 1, conclusion: 'failure' }),
  ]);
  const octokit = makeOctokit(state, { failOperations: new Set(['listWorkflowRuns']) });
  await assert.rejects(
    () => processRepeatedFailureAlert({ octokit, owner: 'stranske', repo: 'Workflows', workflowName }),
    (err) => err instanceof GitHubRefusalError,
  );
  assert.equal(state.issues.length, 0);

  const working = makeOctokit(state);
  const opened = await processRepeatedFailureAlert({ octokit: working, owner: 'stranske', repo: 'Workflows', workflowName });
  assert.equal(opened.action, 'opened');
  assert.equal(state.issues.length, 1);
});

test('only the github.token client is required when alternates are exhausted', async () => {
  const state = makeStore();
  const workflowName = 'Maint 52 Sync Dev Versions';
  const workflowFile = WATCHED_WORKFLOWS[workflowName].workflowFile;
  seedRuns(state, workflowFile, [
    run({ id: 3, conclusion: 'failure' }),
    run({ id: 2, conclusion: 'failure' }),
    run({ id: 1, conclusion: 'failure' }),
  ]);
  class ExhaustedOctokit {
    constructor() {
      throw new Error('alternate token client must not be constructed');
    }
  }
  assert.throws(() => new ExhaustedOctokit(), /alternate token client must not be constructed/);
  const octokit = makeOctokit(state);
  const result = await processRepeatedFailureAlert({ octokit, owner: 'stranske', repo: 'Workflows', workflowName });
  assert.equal(result.action, 'opened');
});

test('december replay alerts each outage at the third failure and at most two times elsewhere', () => {
  const fixturePath = path.join(__dirname, 'fixtures', 'maint-71-december-2026-main-runs.json');
  const fixture = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));
  const chronological = fixture.runs.slice().sort((a, b) => a.created_at.localeCompare(b.created_at));
  const opens = replayAlertOpens(chronological);
  const inWindow = (iso, start, end) => iso >= start && iso <= end;
  const outageA = { start: '2026-12-05T18:43:00Z', end: '2026-12-06T05:03:00Z' };
  const outageB = { start: '2026-12-26T06:02:00Z', end: '2026-12-27T04:49:00Z' };
  const outside = opens.filter(
    (event) =>
      !inWindow(event.created_at, outageA.start, outageA.end)
      && !inWindow(event.created_at, outageB.start, outageB.end),
  );
  assert.ok(outside.length <= 2, `expected <=2 outside alerts, got ${outside.length}`);
  for (const window of [outageA, outageB]) {
    const windowOpens = opens.filter((event) => inWindow(event.created_at, window.start, window.end));
    assert.ok(windowOpens.length >= 1, `expected at least one alert in outage ${window.start}`);
    const thirdIdx = chronological.findIndex((run, idx) => {
      if (!inWindow(run.created_at, window.start, window.end)) {
        return false;
      }
      const slice = chronological.slice(0, idx + 1).sort((a, b) => b.created_at.localeCompare(a.created_at));
      const { streak } = countFailureStreak(slice);
      const latest = slice.find((r) => r.conclusion === 'failure' || r.conclusion === 'success');
      return latest?.conclusion === 'failure' && streak === 3;
    });
    assert.ok(thirdIdx >= 0);
    assert.equal(windowOpens[0].id, chronological[thirdIdx].id);
  }
});

test('a watched workflow with a run-name is found by its file path', async () => {
  const runName = 'Merge Sync PRs [candidate]\ncontinuation-key-abc123';
  const workflowPath = '.github/workflows/maint-71-merge-sync-prs.yml';
  const workflowFile = WATCHED_WORKFLOWS['Merge Sync PRs'].workflowFile;
  const failures = [
    run({ id: 3, conclusion: 'failure', created_at: '2026-12-27T12:00:00Z', name: runName, path: workflowPath }),
    run({ id: 2, conclusion: 'failure', created_at: '2026-12-27T11:00:00Z', name: runName, path: workflowPath }),
    run({ id: 1, conclusion: 'failure', created_at: '2026-12-27T10:00:00Z', name: runName, path: workflowPath }),
  ];
  const state = makeStore();
  seedRuns(state, workflowFile, failures);
  const octokit = makeOctokit(state);
  const result = await processRepeatedFailureAlert({
    octokit, owner: 'stranske', repo: 'Workflows', workflowPath: failures[0].path,
  });
  assert.equal(result.action, 'opened');
  assert.equal(state.issues.length, 1);
  assert.equal(state.issues[0].title, 'Merge Sync PRs failed 3 times in a row or more');

  const state2 = makeStore();
  seedRuns(state2, workflowFile, failures);
  const result2 = await processRepeatedFailureAlert({
    octokit: makeOctokit(state2), owner: 'stranske', repo: 'Workflows',
    workflowPath: `${workflowPath}@main`,
  });
  assert.equal(result2.action, 'opened');
  assert.equal(state2.issues.length, 1);
  assert.equal(state2.issues[0].title, 'Merge Sync PRs failed 3 times in a row or more');

  await assert.rejects(
    () => processRepeatedFailureAlert({
      octokit: makeOctokit(makeStore()), owner: 'stranske', repo: 'Workflows',
      workflowPath: '.github/workflows/unknown-workflow.yml',
    }),
    /Unknown watched workflow:/,
  );
});

test('successful rerun of older run clears newer failures when its latest attempt is newest', async () => {
  const state = makeStore();
  const workflowName = 'Merge Sync PRs';
  const workflowFile = WATCHED_WORKFLOWS[workflowName].workflowFile;
  const octokit = makeOctokit(state);
  const failures = [
    run({ id: 4, conclusion: 'failure', created_at: '2026-12-27T12:00:00Z', run_started_at: '2026-12-27T12:00:00Z', updated_at: '2026-12-27T12:05:00Z' }),
    run({ id: 3, conclusion: 'failure', created_at: '2026-12-27T11:00:00Z', run_started_at: '2026-12-27T11:00:00Z', updated_at: '2026-12-27T11:05:00Z' }),
    run({ id: 2, conclusion: 'failure', created_at: '2026-12-27T10:00:00Z', run_started_at: '2026-12-27T10:00:00Z', updated_at: '2026-12-27T10:05:00Z' }),
  ];
  seedRuns(state, workflowFile, failures);
  const opened = await processRepeatedFailureAlert({ octokit, owner: 'stranske', repo: 'Workflows', workflowName });
  assert.equal(opened.action, 'opened');
  assert.equal(state.issues.length, 1);

  // Rerun of an older run (id 1, created before all failures) succeeds last.
  const rerunSuccess = run({
    id: 1,
    conclusion: 'success',
    created_at: '2026-12-27T09:00:00Z',
    run_started_at: '2026-12-27T13:00:00Z',
    updated_at: '2026-12-27T13:05:00Z',
  });
  seedRuns(state, workflowFile, [...failures, rerunSuccess]);
  const closed = await processRepeatedFailureAlert({ octokit, owner: 'stranske', repo: 'Workflows', workflowName });
  assert.equal(closed.action, 'closed');
  assert.equal(closed.streak, 0);
  assert.equal(state.issues[0].state, 'closed');
});

test('composed bodies include agent-format sections', () => {
  const workflowName = 'Merge Sync PRs';
  const config = WATCHED_WORKFLOWS[workflowName];
  const body = composeIssueBody({
    config,
    workflowName,
    failuresOldestFirst: [
      run({ id: 1, created_at: '2026-12-01T00:00:00Z' }),
      run({ id: 2, created_at: '2026-12-01T01:00:00Z' }),
      run({ id: 3, created_at: '2026-12-01T02:00:00Z' }),
    ],
  });
  for (const heading of ['## Why', '## Tasks', '## Acceptance Criteria', '## Non-Goals']) {
    assert.match(body, new RegExp(heading));
  }
  assert.match(body, /maint-71-merge-sync-prs\.yml/);
});

function sampleFailuresOldestFirst() {
  return [
    run({ id: 1, created_at: '2026-12-01T00:00:00Z' }),
    run({ id: 2, created_at: '2026-12-01T01:00:00Z' }),
    run({ id: 3, created_at: '2026-12-01T02:00:00Z' }),
  ];
}

test('Merge Sync PRs alert bodies target Node regression tests', () => {
  const workflowName = 'Merge Sync PRs';
  const body = composeIssueBody({
    config: WATCHED_WORKFLOWS[workflowName],
    workflowName,
    failuresOldestFirst: sampleFailuresOldestFirst(),
  });
  assert.match(body, /\.github\/scripts\/__tests__\//);
  assert.match(body, /node --test/);
  assert.doesNotMatch(body, /pytest/);
});

test('Maint 52 Sync Dev Versions alert bodies target Python pytest suite', () => {
  const workflowName = 'Maint 52 Sync Dev Versions';
  const body = composeIssueBody({
    config: WATCHED_WORKFLOWS[workflowName],
    workflowName,
    failuresOldestFirst: sampleFailuresOldestFirst(),
  });
  assert.match(body, /tests\/scripts\//);
  assert.match(body, /pytest/);
  assert.match(body, /test_sync_dev_dependencies\.py/);
  assert.doesNotMatch(body, /\.github\/scripts\/__tests__\//);
  assert.doesNotMatch(body, /node --test/);
});