'use strict';

const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const assert = require('node:assert/strict');

const {
  MAX_CHARS,
  MAX_LINES,
  FAILURE_SIGNALS_HEADER,
  LOG_EXCERPT_HEADER,
  agentClaimedFailureUnidentified,
  extractFailureSignalsSection,
  repairGiveUpContradictsExcerpts,
  decorateFailingJobDetail,
  extractFailedJobLines,
  isSummaryJobName,
  logFetchPriority,
  sortFailedJobsForLogProcessing,
  sortFailingJobDetailsForAppendix,
  summarizeFailingJobDetailsForAppendix,
  buildRepairAppendixLines,
} = require('../failed_job_lines.js');

const FIXTURES = path.join(__dirname, 'fixtures', 'failed-job-lines');

function readFixture(name) {
  return fs.readFileSync(path.join(FIXTURES, name), 'utf8');
}

function assertWithinLimits(excerpt) {
  assert.ok(excerpt.length <= MAX_CHARS, `expected <= ${MAX_CHARS} chars, got ${excerpt.length}`);
  assert.ok(
    excerpt.split('\n').length <= MAX_LINES,
    `expected <= ${MAX_LINES} lines, got ${excerpt.split('\n').length}`,
  );
}

test('pytest shard log names the failed test', () => {
  const excerpt = extractFailedJobLines(readFixture('pytest-shard.log'));
  assert.match(excerpt, /FAILED tests\/workflows\/test_gate_trigger_contract\.py::/);
  assert.match(excerpt, /AssertionError/);
  assertWithinLimits(excerpt);
  assert.doesNotMatch(excerpt, /\x1b\[36;1m/);
  assert.doesNotMatch(excerpt, /^2026-/m);
});

test('node --test log names the failing test', () => {
  const excerpt = extractFailedJobLines(readFixture('node-test.log'));
  assert.match(excerpt, /not ok 1 - classifies docs-only changes/);
  assertWithinLimits(excerpt);
  assert.doesNotMatch(excerpt, /node --test path-classifier/);
});

test('node 24 default reporter log names the failing test and error', () => {
  const excerpt = extractFailedJobLines(readFixture('node-test-gate-node24.log'));
  assert.match(excerpt, /specific root cause/);
  assert.match(excerpt, /test at gate-node24\.cjs:1:33/);
  assert.match(excerpt, /Error: specific root cause/);
  assertWithinLimits(excerpt);
  assert.doesNotMatch(excerpt, /node --test --test-timeout/);
});

test('format check log names the reformatted file', () => {
  const excerpt = extractFailedJobLines(readFixture('format-check.log'));
  assert.match(excerpt, /would reformat scripts\/check_deliberate_break\.py/);
  assertWithinLimits(excerpt);
});

test('mypy log names the file and error summary', () => {
  const excerpt = extractFailedJobLines(readFixture('mypy-red.log'));
  assert.match(excerpt, /scripts\/ci_history\.py:152: error:/);
  assert.match(excerpt, /Found 1 error in 1 file/);
  assertWithinLimits(excerpt);
});

test('ruff log names the file and rule code', () => {
  const excerpt = extractFailedJobLines(readFixture('ruff-red.log'));
  assert.match(excerpt, /scripts\/sync_test_dependencies\.py:489:5: N806/);
  assert.match(excerpt, /Found 3 errors\./);
  assertWithinLimits(excerpt);
});

test('deliberate-break log keeps the JSON verdict line', () => {
  const excerpt = extractFailedJobLines(readFixture('deliberate-break.log'));
  assert.match(excerpt, /"verdict":"FAIL_BROKEN"/);
  assert.match(excerpt, /test_post_ci_summary\.py::test_summary_names_first_error_for_failed_job/);
  assertWithinLimits(excerpt);
});

test('unreadable log leaves job metadata intact and records read failure', () => {
  const base = [
    '- python ci / python 3.13 (failure)',
    '  - steps: Finalize check results (failure)',
  ];
  const decorated = decorateFailingJobDetail(base, { logError: 'permission denied' });
  assert.deepEqual(decorated.slice(0, 2), base);
  assert.match(decorated[2], /log unavailable: permission denied/);
  assert.equal(extractFailedJobLines(''), '');
  assert.equal(extractFailedJobLines(null), '');
});

test('empty excerpt does not remove job and step names', () => {
  const base = ['- summary (failure)', '  - steps: Enforce explicit Gate success (failure)'];
  assert.deepEqual(decorateFailingJobDetail(base, { logText: 'no matching lines here' }), base);
});

test('line and character limits are enforced on noisy logs', () => {
  const lines = [];
  for (let index = 0; index < 80; index += 1) {
    lines.push(
      `2026-12-28T08:00:00.0000000Z FAILED tests/example/test_file.py::test_case_${index} - AssertionError: boom ${'x'.repeat(200)}`,
    );
  }
  const excerpt = extractFailedJobLines(lines.join('\n'));
  assertWithinLimits(excerpt);
});

test('decorate uses the masked log header', () => {
  const decorated = decorateFailingJobDetail(['- lint (failure)'], {
    logText: readFixture('format-check.log'),
  });
  assert.ok(decorated.some((line) => line.includes(LOG_EXCERPT_HEADER)));
});

test('sortFailedJobsForLogProcessing prioritizes diagnostic jobs over summary', () => {
  const jobs = [
    { name: 'summary', steps: [{ name: 'Enforce explicit Gate success', conclusion: 'failure' }] },
    {
      name: 'python ci / python 3.13',
      steps: [{ name: 'Run pytest shard', conclusion: 'failure' }],
    },
    {
      name: 'python ci / python 3.14',
      steps: [{ name: 'Finalize check results', conclusion: 'failure' }],
    },
  ];
  const ordered = sortFailedJobsForLogProcessing(jobs);
  assert.equal(ordered[0].name, 'python ci / python 3.13');
  assert.equal(ordered[ordered.length - 1].name, 'summary');
  assert.ok(logFetchPriority(ordered[0]) < logFetchPriority(ordered[ordered.length - 1]));
  assert.ok(isSummaryJobName('summary'));
});

for (const name of ['gate-summary', 'Gate / gate-summary', 'Gate / reusable checks / summary']) {
  test(`recognizes and deprioritizes the Gate aggregator ${name}`, () => {
    const summary = { name };
    const rootCause = { name: 'unit tests' };
    assert.equal(isSummaryJobName(summary.name), true);
    assert.deepEqual(sortFailedJobsForLogProcessing([summary, rootCause]), [rootCause, summary]);
  });
}

test('sortFailingJobDetailsForAppendix lists excerpted jobs first', () => {
  const withExcerpt = decorateFailingJobDetail(['- lint (failure)'], {
    logText: readFixture('format-check.log'),
  }).join('\n');
  const withoutExcerpt = '- summary (failure)\n  - steps: Enforce explicit Gate success (failure)';
  const ordered = sortFailingJobDetailsForAppendix([withoutExcerpt, withExcerpt]);
  assert.ok(ordered[0].includes(LOG_EXCERPT_HEADER));
});

test('summarizeFailingJobDetailsForAppendix lists the first excerpt line per job', () => {
  const withExcerpt = decorateFailingJobDetail(['- lint (failure)'], {
    logText: readFixture('format-check.log'),
  }).join('\n');
  const summary = summarizeFailingJobDetailsForAppendix([withExcerpt]);
  assert.match(summary, new RegExp(FAILURE_SIGNALS_HEADER.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')));
  assert.match(summary, /lint \(failure\): would reformat/);
});

test('buildRepairAppendixLines puts identified failure signals before Gate metadata', () => {
  const withExcerpt = decorateFailingJobDetail(['- lint (failure)'], {
    logText: readFixture('format-check.log'),
  }).join('\n');
  const failureSignals = summarizeFailingJobDetailsForAppendix([withExcerpt]);
  const appendix = buildRepairAppendixLines({
    metadataLines: ['Gate run: https://example.test/runs/1', 'Conclusion: failure'],
    failureSignals,
    failingJobDetails: [withExcerpt],
  }).join('\n');
  const signalIndex = appendix.indexOf(FAILURE_SIGNALS_HEADER);
  const gateIndex = appendix.indexOf('Gate run:');
  assert.ok(signalIndex >= 0 && gateIndex > signalIndex);
});

test('agentClaimedFailureUnidentified matches the Codex give-up phrase', () => {
  assert.equal(
    agentClaimedFailureUnidentified('The failure could not be identified from the logs.'),
    true,
  );
  assert.equal(agentClaimedFailureUnidentified('Fixed scripts/foo.py after pytest failure.'), false);
});

test('extractFailureSignalsSection returns the condensed bullet list', () => {
  const withExcerpt = decorateFailingJobDetail(['- lint (failure)'], {
    logText: readFixture('format-check.log'),
  }).join('\n');
  const failureSignals = summarizeFailingJobDetailsForAppendix([withExcerpt]);
  const appendix = buildRepairAppendixLines({
    metadataLines: ['Gate run: https://example.test/runs/1'],
    failureSignals,
    failingJobDetails: [withExcerpt],
  }).join('\n');
  const section = extractFailureSignalsSection(appendix);
  assert.match(section, new RegExp(FAILURE_SIGNALS_HEADER.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')));
  assert.match(section, /lint \(failure\): would reformat/);
});

test('repairGiveUpContradictsExcerpts is true only when excerpts were present', () => {
  const withExcerpt = decorateFailingJobDetail(['- lint (failure)'], {
    logText: readFixture('format-check.log'),
  }).join('\n');
  const appendix = buildRepairAppendixLines({
    metadataLines: ['Gate run: https://example.test/runs/1'],
    failureSignals: summarizeFailingJobDetailsForAppendix([withExcerpt]),
    failingJobDetails: [withExcerpt],
  }).join('\n');
  const unidentified = 'The failure could not be identified from the logs.';
  assert.equal(repairGiveUpContradictsExcerpts(appendix, unidentified), true);
  assert.equal(
    repairGiveUpContradictsExcerpts('- pytest (failure)\n  - steps: test (failure)', unidentified),
    false,
  );
  assert.equal(repairGiveUpContradictsExcerpts(appendix, 'Fixed black formatting.'), false);
});

test('runner ANSI script echo lines are excluded even when they contain error tokens', () => {
  const log = [
    '2026-12-28T05:01:10.2000000Z \x1b[36;1mError: echoed shell command\x1b[0m',
    '2026-12-28T05:01:10.3000000Z \x1b[36;1massert foo == bar\x1b[0m',
    '2026-12-28T05:01:12.4000000Z \x1b[31mError: real failure message\x1b[0m',
  ].join('\n');
  const excerpt = extractFailedJobLines(log);
  assert.equal(excerpt, 'Error: real failure message');
});

test('Node error-class messages are retained while echoed lines stay excluded', () => {
  const log = [
    '2026-12-28T05:02:01.0000000Z \x1b[36;1mTypeError: echoed shell command\x1b[0m',
    '2026-12-28T05:02:02.0000000Z   ✖ handles null payload (1.2ms)',
    '2026-12-28T05:02:02.1000000Z     TypeError: Cannot read properties of undefined',
    '2026-12-28T05:02:02.2000000Z     ReferenceError: missingHelper is not defined',
    '2026-12-28T05:02:02.3000000Z     SyntaxError: Unexpected token }',
    '2026-12-28T05:02:02.4000000Z     Error: plain control message',
  ].join('\n');
  const excerpt = extractFailedJobLines(log);
  assert.doesNotMatch(excerpt, /echoed shell command/);
  assert.match(excerpt, /handles null payload/);
  assert.match(excerpt, /TypeError: Cannot read properties of undefined/);
  assert.match(excerpt, /ReferenceError: missingHelper is not defined/);
  assert.match(excerpt, /SyntaxError: Unexpected token \}/);
  assert.match(excerpt, /Error: plain control message/);
});
