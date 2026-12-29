'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const { classifyChecks, decide, evaluateMergeGate } = require('../merge-state-gate');

const FIXTURES = path.join(__dirname, 'fixtures', 'merge-state-gate');
// Real check runs and statuses, read from GitHub on 2026-12-13 before any re-run. #5930 (Maint 77's
// baseline PR of 2026-12-12): its only `pull_request` guard run was a cancelled duplicate, and guard
// passed under `pull_request_target`; it stayed UNSTABLE. #5778 had a passing `pull_request` guard
// run and merged.
const PR_5930 = require(path.join(FIXTURES, 'pr-5930.json'));
const PR_5778 = require(path.join(FIXTURES, 'pr-5778.json'));

const run = (id, name, conclusion, status = 'completed') => ({
  id,
  name,
  status,
  conclusion: status === 'completed' ? conclusion : null,
  app: { slug: 'github-actions' },
});

const srun = (id, name, conclusion, suiteId, status = 'completed') => ({
  ...run(id, name, conclusion, status),
  check_suite: { id: suiteId },
});

function fakeGithub({ head, state, threads = [[]], checkRuns = [], statuses = [] }) {
  const calls = { graphql: 0, checkRuns: 0, statuses: 0 };
  return {
    calls,
    graphql: async (query, vars) => {
      calls.graphql += 1;
      const page = vars.cursor ? Number(vars.cursor) : 0;
      return {
        repository: {
          pullRequest: {
            headRefOid: head,
            mergeStateStatus: state,
            reviewThreads: {
              pageInfo: {
                hasNextPage: page + 1 < threads.length,
                endCursor: String(page + 1),
              },
              nodes: threads[page],
            },
          },
        },
      };
    },
    listCheckRuns: async (ref) => {
      calls.checkRuns += 1;
      assert.equal(ref, head);
      return checkRuns;
    },
    listStatuses: async (ref) => {
      calls.statuses += 1;
      assert.equal(ref, head);
      return statuses;
    },
  };
}

async function gate(fake, initialHead) {
  return evaluateMergeGate({ ...fake, owner: 'stranske', repo: 'Workflows', number: 1, initialHead });
}

test('#5930: UNSTABLE only from guard duplicates cancelled after a pass on this head -> passes', async () => {
  const fake = fakeGithub({
    head: PR_5930.head,
    state: 'UNSTABLE',
    checkRuns: PR_5930.check_runs,
    statuses: PR_5930.statuses,
  });
  const verdict = await gate(fake, PR_5930.head);
  assert.equal(verdict.passed, true, verdict.reason);
  assert.equal(verdict.head, PR_5930.head);
  assert.match(verdict.reason, /guard \(4 cancelled after a pass\)/);
  assert.equal(fake.calls.checkRuns, 1);
});

test('#5930 classified: the 4 cancelled guards are the only non-passing runs', () => {
  const checks = classifyChecks(PR_5930.check_runs, PR_5930.statuses);
  assert.deepEqual(checks.pending, []);
  assert.deepEqual(checks.failing, []);
  assert.deepEqual(checks.cancelledDuplicates, [{ name: 'guard', cancelled: 4 }]);
});

test('#5778: latest guard run passed, nothing to excuse', () => {
  const checks = classifyChecks(PR_5778.check_runs, PR_5778.statuses);
  assert.deepEqual(checks, { pending: [], failing: [], cancelledDuplicates: [] });
});

test('CLEAN passes without reading the checks', async () => {
  const fake = fakeGithub({ head: 'abc', state: 'CLEAN' });
  const verdict = await gate(fake, 'abc');
  assert.deepEqual([verdict.passed, verdict.reason], [true, 'merge state CLEAN']);
  assert.equal(fake.calls.checkRuns + fake.calls.statuses, 0);
});

test('a check whose every run was cancelled stops the gate', async () => {
  const runs = PR_5930.check_runs.filter((r) => !(r.name === 'guard' && r.conclusion === 'success'));
  const fake = fakeGithub({ head: PR_5930.head, state: 'UNSTABLE', checkRuns: runs });
  const verdict = await gate(fake, PR_5930.head);
  assert.equal(verdict.passed, false);
  assert.match(verdict.reason, /guard \(every run cancelled\)/);
});

test('a cancelled duplicate of a FAILED run stops the gate', () => {
  const checks = classifyChecks([run(1, 'guard', 'failure'), run(2, 'guard', 'cancelled')], []);
  assert.deepEqual(checks.failing, ['guard']);
  assert.equal(decide({ headRefOid: 'h', mergeStateStatus: 'UNSTABLE', activeThreads: 0 }, 'h', checks).passed, false);
});

test('a cancelled duplicate of a run still in progress is pending, not passing', () => {
  const checks = classifyChecks([run(1, 'guard', null, 'in_progress'), run(2, 'guard', 'cancelled')], []);
  assert.deepEqual(checks.pending, ['guard']);
});

test('an earlier run still in progress stays pending though a later one passed (review #5936)', () => {
  const runs = [run(1, 'guard', null, 'in_progress'), run(2, 'guard', 'success'), run(3, 'guard', 'cancelled')];
  const checks = classifyChecks(runs, []);
  assert.deepEqual([checks.pending, checks.cancelledDuplicates], [['guard'], []]);
  assert.equal(decide({ headRefOid: 'h', mergeStateStatus: 'UNSTABLE', activeThreads: 0 }, 'h', checks).passed, false);
});

test('a passing attempt re-run and cancelled is excused once filter=all returns both attempts', () => {
  const checks = classifyChecks([run(10, 'guard', 'success'), run(11, 'guard', 'cancelled')], []);
  assert.deepEqual(checks.cancelledDuplicates, [{ name: 'guard', cancelled: 1 }]);
});

test('a failing latest run stops the gate even beside cancelled duplicates', async () => {
  const runs = [run(1, 'guard', 'success'), run(2, 'guard', 'cancelled'), run(3, 'lint', 'failure')];
  const fake = fakeGithub({ head: 'h', state: 'UNSTABLE', checkRuns: runs });
  const verdict = await gate(fake, 'h');
  assert.equal(verdict.passed, false);
  assert.match(verdict.reason, /not passing: lint/);
});

test('a failing or pending commit status stops the gate', () => {
  const pr = { headRefOid: 'h', mergeStateStatus: 'UNSTABLE', activeThreads: 0 };
  const runs = [run(1, 'guard', 'success'), run(2, 'guard', 'cancelled')];
  const failing = classifyChecks(runs, [{ context: 'Gate / gate', state: 'failure' }]);
  assert.match(decide(pr, 'h', failing).reason, /not passing: Gate \/ gate/);
  const pending = classifyChecks(runs, [{ context: 'Gate / gate', state: 'pending' }]);
  assert.match(decide(pr, 'h', pending).reason, /still pending: Gate \/ gate/);
});

test('UNSTABLE with nothing visible to excuse stays stopped', () => {
  const pr = { headRefOid: 'h', mergeStateStatus: 'UNSTABLE', activeThreads: 0 };
  const verdict = decide(pr, 'h', classifyChecks([run(1, 'guard', 'success')], []));
  assert.equal(verdict.passed, false);
  assert.match(verdict.reason, /cause is not visible/);
});

test('a moved head or an active thread stops before the checks are read', async () => {
  const moved = fakeGithub({ head: 'new', state: 'UNSTABLE' });
  assert.match((await gate(moved, 'old')).reason, /head moved from old to new/);
  const threaded = fakeGithub({
    head: 'h',
    state: 'UNSTABLE',
    threads: [[{ isResolved: true, isOutdated: false }], [{ isResolved: false, isOutdated: false }]],
  });
  const verdict = await gate(threaded, 'h');
  assert.match(verdict.reason, /1 active review thread/);
  assert.equal(moved.calls.checkRuns + threaded.calls.checkRuns, 0);
  assert.equal(threaded.calls.graphql, 2);
});

test('multi-suite: an earlier check_suite failure is not hidden by a later check_suite pass with the same name (#6586)', () => {
  const checks = classifyChecks(
    [srun(1, 'ci', 'failure', 100), srun(2, 'ci', 'success', 200)],
    [],
  );
  assert.deepEqual(checks.failing, ['ci']);
  assert.deepEqual(checks.pending, []);
  const pr = { headRefOid: 'h', mergeStateStatus: 'UNSTABLE', activeThreads: 0 };
  assert.equal(decide(pr, 'h', checks).passed, false);
});

test('multi-suite: a lower-id cancelled guard in one suite is excused by a higher-id success guard in another suite (#6586)', () => {
  const checks = classifyChecks(
    [srun(1, 'guard', 'cancelled', 100), srun(2, 'guard', 'success', 200)],
    [],
  );
  assert.deepEqual(checks.pending, []);
  assert.deepEqual(checks.failing, []);
  assert.deepEqual(checks.cancelledDuplicates, [{ name: 'guard', cancelled: 1 }]);
  const pr = { headRefOid: 'h', mergeStateStatus: 'UNSTABLE', activeThreads: 0 };
  assert.equal(decide(pr, 'h', checks).passed, true);
});

test('a skipped run does not excuse a following cancelled run (#6586)', () => {
  const checks = classifyChecks(
    [srun(1, 'guard', 'skipped', 100), srun(2, 'guard', 'cancelled', 100)],
    [],
  );
  assert.deepEqual(checks.failing, ['guard']);
  assert.deepEqual(checks.cancelledDuplicates, []);
  const pr = { headRefOid: 'h', mergeStateStatus: 'UNSTABLE', activeThreads: 0 };
  assert.equal(decide(pr, 'h', checks).passed, false);
  // A standalone skipped check still does not fail on its own.
  assert.deepEqual(classifyChecks([srun(1, 'guard', 'skipped', 100)], []), {
    pending: [],
    failing: [],
    cancelledDuplicates: [],
  });
});

test('other merge states stop and name the state', async () => {
  for (const state of ['BLOCKED', 'BEHIND', 'DIRTY', 'UNKNOWN']) {
    const verdict = await gate(fakeGithub({ head: 'h', state }), 'h');
    assert.deepEqual([verdict.passed, verdict.reason], [false, `merge state ${state}`]);
  }
});
