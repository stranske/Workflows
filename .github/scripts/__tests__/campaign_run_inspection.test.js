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
