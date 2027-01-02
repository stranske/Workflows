'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {
  parseCanaryRepos,
  parseNotReadyEntries,
  evaluateCampaignRunLog,
  evaluateCampaignRuns,
  isCampaignRun,
  selectCampaignRuns,
  collectRunsSince,
  parseGhRunList,
  evaluateGhCampaignInspection,
} = require('../consumer_sync/campaign_run_inspection');

const canaryConfig = JSON.parse(
  fs.readFileSync(path.join(__dirname, '../../../config/consumer_sync_canaries.json'), 'utf8'),
);
const canaries = parseCanaryRepos(canaryConfig);

const authorizedLog = [
  'Fleet commit preflight: awaiting merge 3/4, drainable now 3/4, already merged 0, verified no change 0, not delivered 0, not ready 1.',
  '- stranske/Unfinished: checks_failed',
  'Authorized exact-head fleet commit for plan-abc',
].join('\n');

const since = '2026-12-30T00:00:00Z';
// A run created `hour` hours after the cutoff (negative: before it).
function campaignRun(databaseId, hour, extra = {}) {
  return {
    databaseId,
    displayTitle: `Merge Sync PRs [campaign] ${databaseId}`,
    status: 'completed',
    headBranch: 'main',
    createdAt: new Date(Date.parse(since) + hour * 3600000).toISOString(),
    ...extra,
  };
}

// The real step source from the workflow, rendered as Actions echoes it.
function echoedStepSource({ color = true } = {}) {
  const workflow = fs.readFileSync(
    path.join(__dirname, '../../workflows/maint-71-merge-sync-prs.yml'), 'utf8',
  );
  const step = workflow.split('- name: Authorize exact-head fleet commit\n')[1].split('\n      - name: ')[0];
  const source = step.split('        run: |\n')[1].split('\n').map((line) => line.replace(/^ {10}/, ''));
  return source.map((line) => (color ? `\u001b[36;1m${line}\u001b[0m` : line));
}

test('canary config parses to the three configured repositories', () => {
  assert.deepEqual(canaries, [
    'stranske/Travel-Plan-Permission',
    'stranske/trip-planner',
    'stranske/Portable-Alpha-Extension-Model',
  ]);
});

test('authorized canaries with an unfinished non-canary delivery satisfies acceptance', () => {
  const verdict = evaluateCampaignRunLog({ logText: authorizedLog, canaries });
  assert.equal(verdict.isCampaign, true);
  assert.equal(verdict.authorized, true);
  assert.equal(verdict.canariesReady, true);
  assert.deepEqual(verdict.notReady, [{ repository: 'stranske/Unfinished', status: 'checks_failed' }]);
  assert.equal(verdict.satisfiesAcceptance, true);
});

test('an empty canary list cannot verify the canaries ready', () => {
  const verdict = evaluateCampaignRunLog({ logText: authorizedLog, canaries: [] });
  assert.equal(verdict.authorized, true);
  assert.equal(verdict.canariesReady, false);
  assert.equal(verdict.satisfiesAcceptance, false);
  assert.match(verdict.reasons.join(', '), /no canary repositories configured/);
});

test('authorized run without a not-ready delivery does not satisfy acceptance', () => {
  const log = authorizedLog.split('\n').filter((line) => !line.startsWith('- ')).join('\n');
  const verdict = evaluateCampaignRunLog({ logText: log, canaries });
  assert.equal(verdict.authorized, true);
  assert.equal(verdict.satisfiesAcceptance, false);
  assert.match(verdict.reasons.join(', '), /no unfinished non-canary/);
});

test('held fleet commit does not satisfy acceptance', () => {
  const log = [
    'Fleet commit preflight: awaiting merge 2/4, drainable now 0/4, already merged 0, verified no change 0, not delivered 0, not ready 1.',
    '- stranske/Unfinished: checks_failed',
    'Fleet commit remains held: stranske/trip-planner: campaign is not prepared (checks_failed)',
  ].join('\n');
  const verdict = evaluateCampaignRunLog({ logText: log, canaries });
  assert.equal(verdict.authorized, false);
  assert.equal(verdict.satisfiesAcceptance, false);
});

test('echoed step source in a held run is not an authorization', () => {
  const output = [
    'Fleet commit preflight: awaiting merge 9/17, drainable now 0/17, already merged 0, verified no change 0, not delivered 0, not ready 1.',
    '- stranske/learning-management-system: checks_pending',
    'Fleet commit remains held: stranske/trip-planner: campaign is not prepared (checks_pending)',
  ];
  for (const color of [true, false]) {
    const echoed = echoedStepSource({ color });
    assert.match(echoed.join('\n'), /Authorized exact-head fleet commit/);
    const prefix = 'merge_sync_prs\tUNKNOWN STEP\t2027-01-01T19:15:54.8085025Z ';
    const render = (lines) => lines.map((line) => prefix + line).join('\n');

    const held = evaluateCampaignRunLog({ logText: render([...echoed, ...output]), canaries });
    assert.equal(held.isCampaign, true);
    assert.equal(held.authorized, false);
    assert.equal(held.satisfiesAcceptance, false);

    // The step can also fail after the echo, before it prints any verdict.
    const echoOnly = evaluateCampaignRunLog({
      logText: render([...echoed, ...output.slice(0, 2)]), canaries,
    });
    assert.equal(echoOnly.authorized, false);
    assert.equal(echoOnly.satisfiesAcceptance, false);

    const authorized = evaluateCampaignRunLog({
      logText: render([...echoed, ...authorizedLog.split('\n')]), canaries,
    });
    assert.equal(authorized.authorized, true);
    assert.equal(authorized.satisfiesAcceptance, true);
  }
});

test('a canary listed as not ready contradicts an authorized line', () => {
  const log = authorizedLog.replace('stranske/Unfinished', canaries[0]);
  const verdict = evaluateCampaignRunLog({ logText: log, canaries });
  assert.equal(verdict.canariesReady, false);
  assert.equal(verdict.satisfiesAcceptance, false);
});

test('prefixed gh log lines still parse as not-ready entries', () => {
  const prefixed = [
    'merge_sync_prs\tAuthorize exact-head fleet commit\t2026-08-16T12:00:00.0000000Z Fleet commit preflight: awaiting merge 3/4, drainable now 3/4, already merged 0, verified no change 0, not delivered 0, not ready 1.',
    'merge_sync_prs\tAuthorize exact-head fleet commit\t2026-08-16T12:00:01.0000000Z - stranske/Unfinished: checks_failed',
    'merge_sync_prs\tAuthorize exact-head fleet commit\t2026-08-16T12:00:02.0000000Z Authorized exact-head fleet commit for plan-abc',
  ].join('\n');
  const verdict = evaluateCampaignRunLog({ logText: prefixed, canaries });
  assert.equal(verdict.satisfiesAcceptance, true);
  assert.deepEqual(verdict.notReady, [{ repository: 'stranske/Unfinished', status: 'checks_failed' }]);
});

test('not-delivered and held-authorization lines are not not-ready entries', () => {
  assert.deepEqual(parseNotReadyEntries([
    '- stranske/Disabled: not delivered (consumer_actions_disabled); owner=repository-owner; next=enable-consumer-actions',
    '- stranske/Travel#11: checks_failed; owner=maint-71; next=repair',
    '- stranske/Unfinished: checks_failed',
  ].join('\n')), [{ repository: 'stranske/Unfinished', status: 'checks_failed' }]);
});

test('selection takes the first three post-merge campaign runs on main, oldest first', () => {
  const runs = [
    campaignRun(9, 9),
    campaignRun(8, 8),
    campaignRun(7, 7),
    campaignRun(6, 6, { displayTitle: 'Merge Sync PRs [delivery] plan-abc' }),
    campaignRun(5, 5),
    campaignRun(4, 4, { headBranch: 'orch/issue-1' }),
    campaignRun(3, 3),
    campaignRun(2, 0),
    campaignRun(1, -1),
  ];
  assert.equal(isCampaignRun(runs[0]), true);
  assert.equal(isCampaignRun(runs[3]), false);
  assert.equal(isCampaignRun({ active_sync_hash: 'campaign' }), true);
  assert.deepEqual(selectCampaignRuns(runs, { since }).map((run) => run.id), [3, 5, 7]);
  assert.deepEqual(selectCampaignRuns(runs, { since, limit: 2 }).map((run) => run.id), [3, 5]);
  assert.throws(() => selectCampaignRuns(runs), /merge cutoff/);
  // A run that cannot be placed on the branch or in time is not evidence.
  assert.deepEqual(selectCampaignRuns([
    campaignRun(11, 1, { headBranch: undefined }),
    campaignRun(10, 1, { createdAt: undefined }),
  ], { since }), []);
});

test('runs before the merge, off main, or after the window are not acceptance evidence', () => {
  const held = 'Fleet commit preflight: x\nFleet commit remains held: plan mismatch';
  const result = evaluateGhCampaignInspection({
    since,
    canaries,
    runListText: JSON.stringify([
      campaignRun(6, 6), campaignRun(5, 5), campaignRun(4, 4), campaignRun(3, 3),
      campaignRun(2, 2, { headBranch: 'orch/issue-1' }), campaignRun(1, -1),
    ]),
    logsById: {
      6: authorizedLog, 5: held, 4: held, 3: held, 2: authorizedLog, 1: authorizedLog,
    },
  });
  assert.deepEqual(result.selectedRunIds, [3, 4, 5]);
  assert.equal(result.acceptanceMet, false);
});

test('an unfinished run keeps its place in the window and is reported pending', () => {
  const runs = [
    campaignRun(4, 4), campaignRun(3, 3),
    campaignRun(2, 2, { status: 'in_progress' }), campaignRun(1, 1),
  ];
  const result = evaluateGhCampaignInspection({
    since, canaries, runListText: JSON.stringify(runs), logsById: { 4: authorizedLog },
  });
  assert.deepEqual(result.selectedRunIds, [1, 2, 3]);
  assert.deepEqual(result.pendingRunIds, [2]);
  assert.equal(result.acceptanceMet, false);
});

test('run collection walks forward from the merge and stops once the window is full', () => {
  const all = [1, 20, 24, 30, 60, 100].map((hour, index) => campaignRun(index + 1, hour));
  const calls = [];
  const listWindow = (from, to) => {
    calls.push([from, to]);
    return all.filter((run) => run.createdAt >= from && run.createdAt <= to).reverse();
  };
  const now = Date.parse(since) + 200 * 3600000;
  const ids = (options) => collectRunsSince({ since, now, listWindow, ...options })
    .map((run) => run.databaseId).sort();
  assert.deepEqual(ids(), [1, 2, 3]);
  assert.deepEqual(calls, [['2026-12-30T00:00:00.000Z', '2026-12-31T00:00:00.000Z']]);
  assert.deepEqual(ids({ limit: 4 }), [1, 2, 3, 4]);
  assert.deepEqual(ids({ limit: 50 }), [1, 2, 3, 4, 5, 6]);
  assert.throws(
    () => collectRunsSince({ since, now, listWindow: () => Array(1000).fill(campaignRun(1, 1)) }),
    /truncated/,
  );
});

test('gh inspection tolerates a selected run whose log is unavailable', () => {
  const runListText = JSON.stringify([
    campaignRun(21, 2),
    campaignRun(20, 1),
  ]);
  const result = evaluateGhCampaignInspection({
    runListText,
    canaries,
    since,
    logsById: { 20: authorizedLog },
  });
  assert.deepEqual(result.selectedRunIds, [20, 21]);
  assert.equal(result.acceptanceMet, true);
  assert.equal(result.satisfyingRunId, 20);
});

test('gh inspection glue accepts REST-shaped lists and finds the satisfying run', () => {
  const held = 'Fleet commit preflight: x\nFleet commit remains held: plan mismatch';
  const runListText = JSON.stringify({
    workflow_runs: [
      { id: 27, name: 'Merge Sync PRs [campaign] too late', head_branch: 'main', created_at: '2026-12-30T04:00:00Z' },
      { id: 28, name: 'Merge Sync PRs [campaign] held again', head_branch: 'main', created_at: '2026-12-30T03:00:00Z' },
      { id: 29, name: 'Merge Sync PRs [campaign] good', head_branch: 'main', created_at: '2026-12-30T02:00:00Z' },
      { id: 30, name: 'Merge Sync PRs [campaign] held', head_branch: 'main', created_at: '2026-12-30T01:00:00Z' },
    ],
  });
  assert.equal(parseGhRunList(runListText).length, 4);
  assert.throws(() => parseGhRunList('{}'), /no runs array/);
  const result = evaluateGhCampaignInspection({
    runListText,
    canaries,
    since,
    logsById: { 30: held, 29: authorizedLog, 28: held, 27: authorizedLog },
  });
  assert.deepEqual(result.selectedRunIds, [30, 29, 28]);
  assert.equal(result.inspectedCount, 3);
  assert.equal(result.acceptanceMet, true);
  assert.equal(result.satisfyingRunId, 29);
});

test('only the first three campaign runs are inspected and non-campaign runs are skipped', () => {
  const held = 'Fleet commit preflight: x\nFleet commit remains held: plan mismatch';
  const result = evaluateCampaignRuns({
    canaries,
    runs: [
      { id: 'docs-run', logText: 'no preflight here' },
      { id: 'held-1', logText: held },
      { id: 'held-2', logText: held },
      { id: 'good', logText: authorizedLog },
      { id: 'held-3', logText: held },
    ],
  });
  assert.equal(result.inspectedCount, 3);
  assert.equal(result.acceptanceMet, true);
  assert.equal(result.satisfyingRunId, 'good');

  const exhausted = evaluateCampaignRuns({
    canaries,
    runs: [
      { id: 'held-1', logText: held },
      { id: 'held-2', logText: held },
      { id: 'held-3', logText: held },
      { id: 'good', logText: authorizedLog },
    ],
  });
  assert.equal(exhausted.inspectedCount, 3);
  assert.equal(exhausted.acceptanceMet, false);
  assert.equal(exhausted.satisfyingRunId, null);
});
