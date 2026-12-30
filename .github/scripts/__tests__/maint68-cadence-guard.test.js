'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const {
  DEFAULT_SCHEDULE_CRON,
  evaluateCadenceGuard,
  hasOpenCampaignForSource,
  nextScheduledRun,
  parseScheduleCron,
  readScheduleCronFromWorkflow,
  runCadenceGuard,
} = require('../consumer_sync/maint68_cadence_guard');

function makeCandidatePr(repo, number, {
  sourceCommit = 'a'.repeat(40),
  planId = `sha256:${'b'.repeat(64)}`,
  login = 'stranske-automation-bot',
  draft = false,
  headRepo = repo,
  headRef = 'sync/workflows-candidate',
} = {}) {
  const record = {
    schema: 'sync-pr-delivery-record/v1',
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    plan_id: planId,
    generation: 'gen-1',
    repository: repo,
    desired_tree_hash: 'd'.repeat(40),
    source_commit: sourceCommit,
    lease_expires_at: '2026-12-30T05:00:00Z',
    delivery_state: 'staging',
  };
  return {
    number,
    state: 'open',
    draft,
    user: { login },
    head: { ref: headRef, repo: { full_name: headRepo } },
    base: { repo: { full_name: repo } },
    body: `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->\n`,
  };
}

test('readScheduleCronFromWorkflow reads the live Mon/Thu cron from Maint 68', () => {
  const workflowPath = path.resolve(
    __dirname,
    '../../workflows/maint-68-sync-consumer-repos.yml',
  );
  assert.equal(readScheduleCronFromWorkflow(workflowPath), '0 5 * * 1,4');
  assert.equal(readScheduleCronFromWorkflow(''), DEFAULT_SCHEDULE_CRON);
});

test('parseScheduleCron and nextScheduledRun handle Mon/Thu boundaries accurately', () => {
  const parsed = parseScheduleCron('0 5 * * 1,4');
  assert.deepEqual(parsed, { minutes: [0], hours: [5], daysOfWeek: [1, 4] });

  // 30 seconds before Thursday 05:00 UTC -> Thursday 05:00 UTC.
  const beforeThu = nextScheduledRun('0 5 * * 1,4', new Date('2026-12-24T04:59:30Z'));
  assert.equal(beforeThu.iso, '2026-12-24T05:00:00Z');
  assert.equal(beforeThu.label, 'Thursday 2026-12-24 05:00 UTC');

  // Exactly at Thursday 05:00 UTC -> next run is Monday 05:00 UTC (96h later).
  const atThu = nextScheduledRun('0 5 * * 1,4', new Date('2026-12-24T05:00:00Z'));
  assert.equal(atThu.iso, '2026-12-28T05:00:00Z');
  assert.equal(atThu.label, 'Monday 2026-12-28 05:00 UTC');

  // Sunday evening -> next run is Monday 05:00 UTC.
  const sun = nextScheduledRun('0 5 * * 1,4', new Date('2026-12-27T23:30:00Z'));
  assert.equal(sun.iso, '2026-12-28T05:00:00Z');
  assert.equal(sun.label, 'Monday 2026-12-28 05:00 UTC');
});

test('hasOpenCampaignForSource ignores draft, fork, and untrusted candidate PRs', async () => {
  const sourceCommit = '2f87464b'.padEnd(40, '0');
  const planId = `sha256:${'9'.repeat(64)}`;
  const prsByRepo = {
    'stranske/Travel-Plan-Permission': [
      makeCandidatePr('stranske/Travel-Plan-Permission', 1, {
        sourceCommit,
        planId,
        draft: true,
      }),
      makeCandidatePr('stranske/Travel-Plan-Permission', 2, {
        sourceCommit,
        planId,
        login: 'untrusted-user',
      }),
      makeCandidatePr('stranske/Travel-Plan-Permission', 3, {
        sourceCommit,
        planId,
        headRepo: 'attacker/Travel-Plan-Permission',
      }),
    ],
    'stranske/trip-planner': [],
  };
  const withRetry = async (op) => op({
    rest: { pulls: { list: async (params) => params } },
    paginate: async (_fn, params) => prsByRepo[`${params.owner}/${params.repo}`] || [],
  });

  const closed = await hasOpenCampaignForSource({
    withRetry,
    expectedCanaries: ['stranske/Travel-Plan-Permission', 'stranske/trip-planner'],
    sourceCommit,
    planId,
  });
  assert.deepEqual(closed, { open: false });

  prsByRepo['stranske/trip-planner'].push(
    makeCandidatePr('stranske/trip-planner', 42, { sourceCommit, planId }),
  );
  const open = await hasOpenCampaignForSource({
    withRetry,
    expectedCanaries: ['stranske/Travel-Plan-Permission', 'stranske/trip-planner'],
    sourceCommit,
    planId,
  });
  assert.equal(open.open, true);
  assert.equal(open.repository, 'stranske/trip-planner');
  assert.equal(open.pr_number, 42);
});

test('runCadenceGuard prints urgent_reason in run summary and stops without it', async () => {
  const makeCore = () => {
    const notices = [];
    const summaries = [];
    const outputs = {};
    return {
      notices,
      summaries,
      outputs,
      core: {
        notice: (msg) => notices.push(String(msg)),
        setOutput: (k, v) => { outputs[k] = String(v); },
        summary: {
          _buf: '',
          addRaw(text) { this._buf += String(text); return this; },
          async write() { summaries.push(this._buf); this._buf = ''; },
        },
      },
    };
  };

  const withRetry = async (op) => op({
    rest: { pulls: { list: async (params) => params } },
    paginate: async () => [],
  });

  const held = makeCore();
  const heldDecision = await runCadenceGuard({
    env: {
      EVENT_NAME: 'workflow_dispatch',
      REQUESTED_PHASE: 'canary',
      DRY_RUN: 'false',
      URGENT_REASON: '',
      SOURCE_COMMIT: '2f87464b'.padEnd(40, '0'),
      PLAN_ID: `sha256:${'1'.repeat(64)}`,
    },
    core: held.core,
    withRetry,
    expectedCanaries: ['stranske/trip-planner'],
    now: new Date('2026-12-23T16:52:00Z'),
  });
  assert.equal(heldDecision.allowed, false);
  assert.equal(held.outputs.allowed, 'false');
  assert.equal(held.outputs.next_scheduled_run, '2026-12-24T05:00:00Z');
  assert.match(held.notices[0], /Thursday 2026-12-24 05:00 UTC/);
  assert.match(held.summaries[0], /Thursday 2026-12-24 05:00 UTC/);

  const urgent = makeCore();
  const urgentDecision = await runCadenceGuard({
    env: {
      EVENT_NAME: 'workflow_dispatch',
      REQUESTED_PHASE: 'canary',
      DRY_RUN: 'false',
      URGENT_REASON: 'Hotfix broken required check on consumer repos',
      SOURCE_COMMIT: '2f87464b'.padEnd(40, '0'),
      PLAN_ID: `sha256:${'1'.repeat(64)}`,
    },
    core: urgent.core,
    withRetry,
    expectedCanaries: ['stranske/trip-planner'],
    now: new Date('2026-12-23T16:52:00Z'),
  });
  assert.equal(urgentDecision.allowed, true);
  assert.equal(urgent.outputs.allowed, 'true');
  assert.equal(urgent.outputs.reason, 'urgent-reason');
  assert.match(urgent.summaries[0], /Hotfix broken required check on consumer repos/);
});

test('evaluateCadenceGuard allows promote, preview, and verified open-campaign actions without reason', async () => {
  const base = {
    eventName: 'workflow_dispatch',
    phase: 'canary',
    sourceCommit: 'a'.repeat(40),
    planId: `sha256:${'b'.repeat(64)}`,
    now: new Date('2026-12-23T16:52:00Z'),
  };
  const openCampaign = async () => ({
    open: true,
    repository: 'stranske/trip-planner',
    pr_number: 42,
    plan_id: base.planId,
    source_commit: base.sourceCommit,
  });
  assert.equal((await evaluateCadenceGuard({ ...base, phase: 'promote' })).allowed, true);
  assert.equal((await evaluateCadenceGuard({ ...base, phase: 'preview' })).allowed, true);
  assert.equal((await evaluateCadenceGuard({ ...base, dryRun: true })).allowed, true);

  const expectedPlanAllowed = await evaluateCadenceGuard({
    ...base,
    expectedPlanId: base.planId,
    hasOpenCampaign: openCampaign,
  });
  assert.equal(expectedPlanAllowed.allowed, true);
  assert.equal(expectedPlanAllowed.reason, 'open-campaign-expected-plan');

  const refreshKeyAllowed = await evaluateCadenceGuard({
    ...base,
    refreshKey: 'c'.repeat(64),
    hasOpenCampaign: openCampaign,
  });
  assert.equal(refreshKeyAllowed.allowed, true);
  assert.equal(refreshKeyAllowed.reason, 'open-campaign-refresh-key');
});

test('evaluateCadenceGuard blocks expectedPlanId and refreshKey without an open campaign PR or urgentReason', async () => {
  const base = {
    eventName: 'workflow_dispatch',
    phase: 'canary',
    sourceCommit: 'a'.repeat(40),
    planId: `sha256:${'b'.repeat(64)}`,
    now: new Date('2026-12-23T16:52:00Z'),
  };

  let checks = 0;
  const noOpenCampaign = async () => {
    checks += 1;
    return { open: false };
  };

  const withExpectedPlan = await evaluateCadenceGuard({
    ...base,
    expectedPlanId: base.planId,
    hasOpenCampaign: noOpenCampaign,
  });
  assert.equal(withExpectedPlan.allowed, false);
  assert.equal(withExpectedPlan.reason, 'wait-for-schedule');
  assert.equal(withExpectedPlan.next_scheduled_run, '2026-12-24T05:00:00Z');
  assert.equal(checks, 1);

  const withRefreshKey = await evaluateCadenceGuard({
    ...base,
    refreshKey: 'c'.repeat(64),
    hasOpenCampaign: noOpenCampaign,
  });
  assert.equal(withRefreshKey.allowed, false);
  assert.equal(withRefreshKey.reason, 'wait-for-schedule');
  assert.equal(withRefreshKey.next_scheduled_run, '2026-12-24T05:00:00Z');
  assert.equal(checks, 2);

  const withBothEmpty = await evaluateCadenceGuard({
    ...base,
    expectedPlanId: base.planId,
    refreshKey: 'c'.repeat(64),
  });
  assert.equal(withBothEmpty.allowed, false);
  assert.equal(withBothEmpty.reason, 'wait-for-schedule');

  const withUrgentReason = await evaluateCadenceGuard({
    ...base,
    expectedPlanId: base.planId,
    refreshKey: 'c'.repeat(64),
    urgentReason: 'Emergency hotfix for broken consumer check',
    hasOpenCampaign: noOpenCampaign,
  });
  assert.equal(withUrgentReason.allowed, true);
  assert.equal(withUrgentReason.reason, 'urgent-reason');
  assert.equal(withUrgentReason.urgent_reason, 'Emergency hotfix for broken consumer check');
  assert.equal(checks, 2);
});

test('runCadenceGuard requires a matching open trusted candidate PR for EXPECTED_PLAN_ID and REFRESH_KEY', async () => {
  const sourceCommit = 'a'.repeat(40);
  const planId = `sha256:${'b'.repeat(64)}`;
  const makeCore = () => {
    const outputs = {};
    return {
      outputs,
      core: {
        notice: () => {},
        setOutput: (k, v) => { outputs[k] = String(v); },
        summary: {
          addRaw() { return this; },
          async write() {},
        },
      },
    };
  };
  const runWith = async (extraEnv, prsByRepo) => {
    const { core, outputs } = makeCore();
    const withRetry = async (op) => op({
      rest: { pulls: { list: async (params) => params } },
      paginate: async (_fn, params) => prsByRepo[`${params.owner}/${params.repo}`] || [],
    });
    const decision = await runCadenceGuard({
      env: {
        EVENT_NAME: 'workflow_dispatch',
        REQUESTED_PHASE: 'canary',
        DRY_RUN: 'false',
        URGENT_REASON: '',
        SOURCE_COMMIT: sourceCommit,
        PLAN_ID: planId,
        ...extraEnv,
      },
      core,
      withRetry,
      expectedCanaries: ['stranske/trip-planner'],
      now: new Date('2026-12-23T16:52:00Z'),
    });
    return { decision, outputs };
  };

  for (const extraEnv of [
    { EXPECTED_PLAN_ID: planId },
    { REFRESH_KEY: 'c'.repeat(64) },
  ]) {
    const empty = await runWith(extraEnv, {});
    assert.equal(empty.outputs.allowed, 'false');
    assert.equal(empty.outputs.reason, 'wait-for-schedule');

    const untrusted = await runWith(extraEnv, {
      'stranske/trip-planner': [
        makeCandidatePr('stranske/trip-planner', 41, {
          sourceCommit,
          planId,
          draft: true,
        }),
      ],
    });
    assert.equal(untrusted.outputs.allowed, 'false');
    assert.equal(untrusted.outputs.reason, 'wait-for-schedule');

    const open = await runWith(extraEnv, {
      'stranske/trip-planner': [
        makeCandidatePr('stranske/trip-planner', 42, {
          sourceCommit,
          planId,
        }),
      ],
    });
    assert.equal(open.outputs.allowed, 'true');
  }
});
