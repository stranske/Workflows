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

test('gh run list selection keeps only the first three campaign runs in order', () => {
  const runs = [
    { databaseId: 9, displayTitle: 'Merge Sync PRs [unscoped] ' },
    { databaseId: 8, displayTitle: 'Merge Sync PRs [candidate] plan-abc' },
    { databaseId: 7, displayTitle: 'Merge Sync PRs [campaign] first' },
    { databaseId: 6, displayTitle: 'Merge Sync PRs [delivery] plan-abc' },
    { databaseId: 5, displayTitle: 'Merge Sync PRs [campaign] second' },
    { databaseId: 4, displayTitle: 'Merge Sync PRs [campaign] third' },
    { databaseId: 3, displayTitle: 'Merge Sync PRs [campaign] fourth' },
  ];
  assert.equal(isCampaignRun(runs[2]), true);
  assert.equal(isCampaignRun(runs[0]), false);
  assert.equal(isCampaignRun({ active_sync_hash: 'campaign' }), true);
  assert.deepEqual(selectCampaignRuns(runs).map((run) => run.id), [7, 5, 4]);
  assert.deepEqual(selectCampaignRuns(runs, 2).map((run) => run.id), [7, 5]);
});

test('selection skips campaign runs that have not completed yet', () => {
  const runs = [
    { databaseId: 12, displayTitle: 'Merge Sync PRs [campaign] newest', status: 'in_progress' },
    { databaseId: 11, displayTitle: 'Merge Sync PRs [campaign] queued', status: 'queued' },
    { databaseId: 10, displayTitle: 'Merge Sync PRs [campaign] done-1', status: 'completed' },
    { databaseId: 9, displayTitle: 'Merge Sync PRs [campaign] done-2', status: 'completed' },
    { databaseId: 8, displayTitle: 'Merge Sync PRs [campaign] done-3', status: 'completed' },
    { databaseId: 7, displayTitle: 'Merge Sync PRs [campaign] done-4', status: 'completed' },
  ];
  assert.deepEqual(selectCampaignRuns(runs).map((run) => run.id), [10, 9, 8]);
  // Lists without a status field (saved fixtures) keep every campaign run.
  assert.deepEqual(
    selectCampaignRuns(runs.map(({ status, ...run }) => run)).map((run) => run.id),
    [12, 11, 10],
  );
});

test('gh inspection tolerates a selected run whose log is unavailable', () => {
  const runListText = JSON.stringify([
    { databaseId: 21, displayTitle: 'Merge Sync PRs [campaign] no-log', status: 'completed' },
    { databaseId: 20, displayTitle: 'Merge Sync PRs [campaign] good', status: 'completed' },
  ]);
  const result = evaluateGhCampaignInspection({
    runListText,
    canaries,
    logsById: { 20: authorizedLog },
  });
  assert.deepEqual(result.selectedRunIds, [21, 20]);
  assert.equal(result.acceptanceMet, true);
  assert.equal(result.satisfyingRunId, 20);
});

test('gh inspection glue accepts REST-shaped lists and finds the satisfying run', () => {
  const held = 'Fleet commit preflight: x\nFleet commit remains held: plan mismatch';
  const runListText = JSON.stringify({
    workflow_runs: [
      { id: 30, name: 'Merge Sync PRs [campaign] held' },
      { id: 29, name: 'Merge Sync PRs [campaign] good' },
      { id: 28, name: 'Merge Sync PRs [campaign] held again' },
      { id: 27, name: 'Merge Sync PRs [campaign] too late' },
    ],
  });
  assert.equal(parseGhRunList(runListText).length, 4);
  assert.throws(() => parseGhRunList('{}'), /no runs array/);
  const result = evaluateGhCampaignInspection({
    runListText,
    canaries,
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
