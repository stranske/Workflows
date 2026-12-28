'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('path');

const {
  buildInvestigationNotPlannedComment,
  parseOwnerRepo,
  runRegressionTest,
} = require('../investigation_issue_closure.js');

test('parseOwnerRepo splits GITHUB_REPOSITORY', () => {
  assert.deepEqual(parseOwnerRepo('stranske/Workflows'), { owner: 'stranske', repo: 'Workflows' });
  assert.throws(() => parseOwnerRepo('bad'), /owner\/name/);
});

test('buildInvestigationNotPlannedComment cites keepalive_loop and regression test', () => {
  const body = buildInvestigationNotPlannedComment({
    issueNumber: 6518,
    advisoryRef: 'Workflows#6467',
    trackingPr: 6519,
    evidence: { extra: ['extra line'] },
  });
  assert.match(body, /investigation-close-not-planned:6518/);
  assert.match(body, /not planned/i);
  assert.match(body, /acceptanceGatePlan/);
  assert.match(body, /evaluateKeepaliveLoop/);
  assert.match(body, /linked prose-only issue ignores PR make test gate/);
  assert.match(body, /extra line/);
  assert.match(body, /#6519/);
});

test('regression test pattern for prose-only linked issue passes on current tree', async () => {
  const repoRoot = path.resolve(__dirname, '../../..');
  await runRegressionTest({
    repoRoot,
    testNamePattern: 'linked prose-only issue ignores PR make test gate',
  });
});