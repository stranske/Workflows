'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');

const {
  SUMMARY_END_MARKER,
  SUMMARY_START_MARKER,
  buildTrackerSummaryBlock,
  updateTrackerIssueBody,
} = require('../health-83-tracker-summary.js');

const SAMPLE_REPORT_DEC_23 = {
  advisory_slo: { state: 'breach' },
  metrics: {
    period: {
      kind: 'trailing-7-day-window',
      start: '2026-12-16T17:47:48.391Z',
      end: '2026-12-23T17:47:48.391Z',
    },
    created: {
      'dependency-bot': 37,
      'sync-generated': 75,
      'dev-tool-sync': 35,
      traditional: 0,
    },
    generated_prs: 147,
  },
  thresholds: { generated_prs: 40 },
};

const SAMPLE_REPORT_DEC_30 = {
  advisory_slo: { state: 'baseline-pass' },
  metrics: {
    period: {
      kind: 'trailing-7-day-window',
      start: '2026-12-23T17:47:48.391Z',
      end: '2026-12-30T17:47:48.391Z',
    },
    created: {
      'dependency-bot': 18,
      'sync-generated': 9,
      'dev-tool-sync': 5,
      traditional: 0,
    },
    generated_prs: 32,
  },
  thresholds: { generated_prs: 40 },
};

function countOccurrences(text, needle) {
  return text.split(needle).length - 1;
}

function extractTrackerUpdateStepScript() {
  const workflowPath = path.join(
    __dirname,
    '../../workflows/health-83-dependency-sync-efficiency.yml',
  );
  const workflow = fs.readFileSync(workflowPath, 'utf8');
  const stepStart = workflow.indexOf('- name: Comment only on material tracker evidence changes');
  assert.ok(stepStart >= 0, 'tracker update step must exist in Health 83 workflow');
  const scriptHeader = workflow.indexOf('script: |\n', stepStart);
  assert.ok(scriptHeader >= 0, 'tracker update step must have a github-script body');
  const nextStep = workflow.indexOf('\n      - name: Upload report artifacts', scriptHeader);
  assert.ok(nextStep > scriptHeader, 'Upload report artifacts step must follow tracker update step');
  return workflow
    .slice(scriptHeader + 'script: |\n'.length, nextStep)
    .replace(/^ {12}/gm, '');
}

test('replaces only the marked block', () => {
  const prefix = 'Pinned owner banner above the summary.\n\n';
  const suffix =
    '\n\n## Durable tracker — Health 83\n\nThis issue explains the tracker and keeps $1 & $& untouched.';
  const initialBody = [
    prefix,
    SUMMARY_START_MARKER,
    '\nOld stale summary from August\n',
    SUMMARY_END_MARKER,
    suffix,
  ].join('');

  const firstRun = updateTrackerIssueBody(initialBody, SAMPLE_REPORT_DEC_23, {
    reportUrl: 'https://github.com/stranske/Workflows/issues/2897#issuecomment-8003314582',
  });

  assert.equal(countOccurrences(firstRun, SUMMARY_START_MARKER), 1);
  assert.equal(countOccurrences(firstRun, SUMMARY_END_MARKER), 1);
  assert.equal(firstRun.startsWith(prefix + SUMMARY_START_MARKER), true);
  assert.equal(firstRun.endsWith(SUMMARY_END_MARKER + suffix), true);
  assert.equal(firstRun.includes('Old stale summary from August'), false);
  assert.match(firstRun, /\*\*State:\*\* `breach`/);
  assert.match(firstRun, /`2026-12-16T17:47:48\.391Z` → `2026-12-23T17:47:48\.391Z`/);
  assert.match(firstRun, /\*\*Generated PRs:\*\* 147 \(target ≤ 40\)/);
  assert.match(firstRun, /\*\*Top lane:\*\* `sync-generated` \(75 PRs\)/);
  assert.match(
    firstRun,
    /\[View newest report\]\(https:\/\/github\.com\/stranske\/Workflows\/issues\/2897#issuecomment-8003314582\)/,
  );

  const secondRun = updateTrackerIssueBody(firstRun, SAMPLE_REPORT_DEC_30, {
    reportUrl: 'https://github.com/stranske/Workflows/issues/2897#issuecomment-8003319999',
  });

  assert.equal(countOccurrences(secondRun, SUMMARY_START_MARKER), 1);
  assert.equal(countOccurrences(secondRun, SUMMARY_END_MARKER), 1);
  assert.equal(secondRun.startsWith(prefix + SUMMARY_START_MARKER), true);
  assert.equal(secondRun.endsWith(SUMMARY_END_MARKER + suffix), true);
  assert.equal(secondRun.includes('147 (target ≤ 40)'), false);
  assert.match(secondRun, /\*\*State:\*\* `baseline-pass`/);
  assert.match(secondRun, /\*\*Generated PRs:\*\* 32 \(target ≤ 40\)/);
  assert.match(secondRun, /\*\*Top lane:\*\* `dependency-bot` \(18 PRs\)/);
  assert.match(
    secondRun,
    /\[View newest report\]\(https:\/\/github\.com\/stranske\/Workflows\/issues\/2897#issuecomment-8003319999\)/,
  );
});

test('prepends the summary block at the top when markers are absent and stays idempotent', () => {
  const existingBody = '## Durable tracker — Health 83\n\nOriginal explanation.';
  const updated = updateTrackerIssueBody(existingBody, SAMPLE_REPORT_DEC_23, {
    reportUrl: 'https://github.com/stranske/Workflows/issues/2897#issuecomment-1',
  });

  assert.equal(updated.startsWith(SUMMARY_START_MARKER), true);
  assert.equal(updated.endsWith(`\n\n${existingBody}`), true);
  assert.equal(countOccurrences(updated, SUMMARY_START_MARKER), 1);
  assert.equal(countOccurrences(updated, SUMMARY_END_MARKER), 1);

  const repeated = updateTrackerIssueBody(updated, SAMPLE_REPORT_DEC_23, {
    reportUrl: 'https://github.com/stranske/Workflows/issues/2897#issuecomment-1',
  });
  assert.equal(repeated, updated);
});

test('handles zero PRs, tied top lanes, missing report link, and empty body', () => {
  const zeroBlock = buildTrackerSummaryBlock({
    advisory_slo: { state: 'unknown' },
    metrics: {
      period: { start: '2026-12-01T00:00:00Z', end: '2026-12-08T00:00:00Z' },
      created: { 'dependency-bot': 0, 'sync-generated': 0, 'dev-tool-sync': 0, traditional: 0 },
      generated_prs: 0,
    },
    thresholds: { generated_prs: 40 },
  });

  assert.match(zeroBlock, /\*\*State:\*\* `unknown`/);
  assert.match(zeroBlock, /\*\*Generated PRs:\*\* 0 \(target ≤ 40\)/);
  assert.match(zeroBlock, /\*\*Top lane:\*\* none \(0 PRs\)/);
  assert.match(zeroBlock, /\*\*Newest report:\*\* unavailable/);

  const tiedBlock = buildTrackerSummaryBlock(
    {
      advisory_slo: { state: 'baseline-pass' },
      metrics: {
        created: { 'dependency-bot': 1, 'sync-generated': 1, 'dev-tool-sync': 0 },
        generated_prs: 2,
      },
      thresholds: { generated_prs: 40 },
    },
    { reportUrl: 'https://example.test/comment/42' },
  );
  assert.match(tiedBlock, /\*\*Top lane:\*\* `dependency-bot`, `sync-generated` \(1 PR\)/);

  const fromEmpty = updateTrackerIssueBody('', SAMPLE_REPORT_DEC_23, {
    reportUrl: 'https://example.test/comment/42',
  });
  assert.equal(fromEmpty.startsWith(SUMMARY_START_MARKER), true);
  assert.equal(fromEmpty.endsWith(SUMMARY_END_MARKER), true);
});

test('workflow step refreshes the issue body both when commenting and when skipping comments', async () => {
  const script = extractTrackerUpdateStepScript();
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
  const runStep = new AsyncFunction('require', 'github', 'context', 'core', 'process', script);

  const runScenario = async ({ existingComments, existingBody, fingerprint, report }) => {
    const createdComments = [];
    const commentUpdates = [];
    const issueUpdates = [];
    const failures = [];
    const client = {
      rest: {
        issues: {
          listComments: () => {},
          createComment: async (params) => {
            createdComments.push(params);
            return {
              data: {
                html_url: 'https://github.com/stranske/Workflows/issues/2897#issuecomment-new',
              },
            };
          },
          updateComment: async (params) => {
            commentUpdates.push(params);
            return { data: params };
          },
          get: async () => ({ data: { body: existingBody } }),
          update: async (params) => {
            issueUpdates.push(params);
            return { data: params };
          },
        },
      },
    };
    const mockRequire = (name) => {
      if (name === 'fs') {
        return {
          readFileSync: (filePath) => {
            if (filePath === 'dependency-sync-efficiency.json') {
              return JSON.stringify(report);
            }
            if (filePath === 'dependency-sync-efficiency.md') {
              return '# Dependency/sync maintenance efficiency\n';
            }
            throw new Error(`unexpected file read: ${filePath}`);
          },
        };
      }
      if (name === './.github/scripts/github-api-with-retry.js') {
        return {
          createTokenAwareRetry: async () => ({
            paginateWithRetry: async () => existingComments,
            withRetry: (fn) => fn(client),
          }),
        };
      }
      if (name === './.github/scripts/health-83-tracker-summary.js') {
        return { updateTrackerIssueBody };
      }
      throw new Error(`unexpected require: ${name}`);
    };

    await runStep(
      mockRequire,
      client,
      { repo: { owner: 'stranske', repo: 'Workflows' } },
      { setFailed: (message) => failures.push(message) },
      { env: { EFFICIENCY_TRACKER_ISSUE: '2897', FINGERPRINT: fingerprint } },
    );
    return { createdComments, commentUpdates, issueUpdates, failures };
  };

  // Run 1: fingerprint matches existing comment -> no new comment; the latest
  // report is edited in place (numbers moved inside the same result), body STILL updated.
  const noCommentRun = await runScenario({
    existingComments: [
      {
        id: 4242,
        body: '<!-- dependency-sync-efficiency:v1 fingerprint=samefp -->\n# Report',
        html_url: 'https://github.com/stranske/Workflows/issues/2897#issuecomment-existing',
      },
    ],
    existingBody: '## Durable tracker — Health 83\n\nOriginal notes.',
    fingerprint: 'samefp',
    report: SAMPLE_REPORT_DEC_23,
  });
  assert.deepEqual(noCommentRun.failures, []);
  assert.equal(noCommentRun.createdComments.length, 0);
  assert.equal(noCommentRun.commentUpdates.length, 1);
  assert.equal(noCommentRun.commentUpdates[0].comment_id, 4242);
  assert.equal(
    noCommentRun.commentUpdates[0].body,
    '<!-- dependency-sync-efficiency:v1 fingerprint=samefp -->\n# Dependency/sync maintenance efficiency\n',
  );
  assert.equal(noCommentRun.issueUpdates.length, 1);
  assert.equal(noCommentRun.issueUpdates[0].issue_number, 2897);
  assert.match(
    noCommentRun.issueUpdates[0].body,
    /\[View newest report\]\(https:\/\/github\.com\/stranske\/Workflows\/issues\/2897#issuecomment-existing\)/,
  );
  assert.equal(
    noCommentRun.issueUpdates[0].body.endsWith('\n\n## Durable tracker — Health 83\n\nOriginal notes.'),
    true,
  );

  // Run 2: fingerprint changed -> new comment posted, body refreshed with link to new comment.
  const commentRun = await runScenario({
    existingComments: [
      {
        body: '<!-- dependency-sync-efficiency:v1 fingerprint=oldfp -->\n# Old Report',
        html_url: 'https://github.com/stranske/Workflows/issues/2897#issuecomment-existing',
      },
    ],
    existingBody: noCommentRun.issueUpdates[0].body,
    fingerprint: 'newfp',
    report: SAMPLE_REPORT_DEC_30,
  });
  assert.deepEqual(commentRun.failures, []);
  assert.equal(commentRun.createdComments.length, 1);
  assert.equal(commentRun.commentUpdates.length, 0);
  assert.equal(commentRun.issueUpdates.length, 1);
  assert.equal(countOccurrences(commentRun.issueUpdates[0].body, SUMMARY_START_MARKER), 1);
  assert.match(commentRun.issueUpdates[0].body, /\*\*State:\*\* `baseline-pass`/);
  assert.match(
    commentRun.issueUpdates[0].body,
    /\[View newest report\]\(https:\/\/github\.com\/stranske\/Workflows\/issues\/2897#issuecomment-new\)/,
  );
  assert.equal(
    commentRun.issueUpdates[0].body.endsWith('\n\n## Durable tracker — Health 83\n\nOriginal notes.'),
    true,
  );
  // Run 3: same fingerprint and identical report body -> no comment write at all.
  const unchangedRun = await runScenario({
    existingComments: [
      {
        id: 4243,
        body: '<!-- dependency-sync-efficiency:v1 fingerprint=samefp -->\n# Dependency/sync maintenance efficiency\n',
        html_url: 'https://github.com/stranske/Workflows/issues/2897#issuecomment-existing',
      },
    ],
    existingBody: noCommentRun.issueUpdates[0].body,
    fingerprint: 'samefp',
    report: SAMPLE_REPORT_DEC_23,
  });
  assert.deepEqual(unchangedRun.failures, []);
  assert.equal(unchangedRun.createdComments.length, 0);
  assert.equal(unchangedRun.commentUpdates.length, 0);
});
