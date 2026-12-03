'use strict';

const assert = require('node:assert/strict');
const test = require('node:test');
const nativeReceipts = require('../consumer_sync/maint68_scoped_receipt');
const { awaitVerifiedProducer, locator, observeSignedStage, readGuideOwner, collectNoImpactBaselines, qualifyPublicCanary, readPublicConsumer,
  requiredCheckPublishers, verifyProducer, verifyPromotionInputs } = require('../consumer_sync/pr46_lms_native_handoff');

const canaries = ['stranske/One', 'stranske/Two'];
const receiver = 'stranske/learning-management-system';
const peer = 'stranske/Peer';
const registeredRepos = [...canaries, receiver, peer];
const binding = { plan_id: `sha256:${'a'.repeat(64)}`, plan_scope: 'source-delta',
  scope_base_sha: 'b'.repeat(40), source_commit: 'c'.repeat(40) };

function fixture(t, options = {}) {
  const calls = [];
  const proof = { run_id: 45, archive_sha256: 'd'.repeat(64),
    no_impact_canary_projection: { receiver, target: '.github/workflows/pr-46-dependency-repair-contract.yml', canaries, registered_consumers: options.roster || registeredRepos } };
  t.mock.method(nativeReceipts, 'readScopedCanaryReceipt', async () =>
    ({ ...binding, state: options.state || 'not_started', proof }));
  const withRetry = fn => fn({ rest: {
    actions: { getWorkflowRun: ({ run_id }) => ({ data: { id: run_id } }) },
  } });
  let reads = 0;
  const get = async (repository, resource, query) => {
    calls.push({ repository, resource, query });
    const repo = repository.split('/')[1];
    const head = 'f'.repeat(40);
    switch (resource) {
    case '': return { full_name: repository, private: repo === options.private, default_branch: 'main' };
    case 'pulls': return repo === options.occupied ? [{ number: 7 }] : [];
    case 'commits': return [{ sha: head }];
    case 'branches/main': return { ...classicProtection('Gate / gate', 15368), name: 'main',
      commit: { sha: repo === options.moved && reads++ ? 'e'.repeat(40) : head } };
    case 'rules/branches/main': return [];
    case `commits/${head}/check-runs`: return { total_count: 1,
      check_runs: [check('Gate / gate', repo === options.wrongPublisher ? 999 : 15368,
        head, repo === options.red ? 'failure' : 'success')] };
    default: throw new Error(`Unrecognized fixture GET: ${resource}`);
    }
  };
  const opts = { withRetry,
    context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: { repository: { default_branch: 'main' } } },
    runId: 45, binding, registeredRepos, canaries, get,
  };
  return { calls, opts, collect: () => collectNoImpactBaselines(opts) };
}

test('read-only baselines bind each exact default and omit the only delivery receiver', async t => {
  const { collect, calls } = fixture(t);
  const result = await collect();
  assert.deepEqual(result.baseline.results.map(row => row.repo), canaries);
  assert.ok(result.baseline.results.every(row => row.evidence_source === 'no-change-canary'
    && row.head_sha === 'f'.repeat(40) && row.plan_id === binding.plan_id));
  assert.deepEqual(result.prior.results.map(row => row.repo), [peer]);
  assert.equal(result.prior.results[0].delivery_validation_state, 'exact-tree-no-change');
  assert.equal(result.receiver, receiver);
  assert.ok(calls.some(({ repository, resource, query }) => resource === 'pulls'
    && repository === receiver && query.head.endsWith(':sync/workflows-delivery')));
});

for (const [description, opts, reason] of [
  ['occupied canary', { occupied: 'One' }, /canary_occupied:stranske\/One#7/],
  ['occupied receiver', { occupied: 'learning-management-system' }, /receiver_occupied/],
  ['wrong app publisher', { wrongPublisher: 'One' }, /required_checks_not_ready:stranske\/One/],
  ['private or unreadable default', { private: 'One' }, /public_default_unknown:stranske\/One/],
  ['non-green required context', { red: 'Two' }, /required_checks_not_ready:stranske\/Two/],
  ['unknown native attempt', { state: 'unknown' }, /receipt_or_registry_mismatch/],
  ['unregistered consumer projection', { roster: canaries }, /receipt_or_registry_mismatch/],
  ['changed default head', { moved: 'One' }, /canary_head_changed:stranske\/One/],
]) test(`read-only bridge refuses ${description}`, async t => {
  await assert.rejects(fixture(t, opts).collect(), reason);
});


const classicProtection = (context, app) => ({ protection: { enabled: true, required_status_checks: {
  contexts: [context], checks: [{ context, app_id: app }],
} } });
const ruleset = (context, integration) => ({ type: 'required_status_checks', parameters: {
  required_status_checks: [{ context, integration_id: integration }],
} });
let checkId = 0;
const check = (name, app, head, conclusion = 'success') => ({ id: ++checkId, name, app: { id: app },
  head_sha: head, status: 'completed', conclusion });

test('required check union preserves each publisher for simultaneous rulesets and classic policy', () => {
  const policy = requiredCheckPublishers(classicProtection('Gate', 15368), [
    ruleset('Build', undefined), ruleset('Gate', 239), ruleset('Gate', 15368),
  ]);
  assert.deepEqual([...policy], [['Gate', new Set([15368, 239])], ['Build', new Set([null])]]);
  assert.throws(() => requiredCheckPublishers({ protection: { enabled: true, required_status_checks:
    { contexts: ['Gate'] } } }, []), /required_policy_unknown/);
  assert.throws(() => requiredCheckPublishers(classicProtection('Gate', 15368), [{ type: 'workflows' }]),
    /required_workflow_policy_unsupported/);
});

test('a simultaneous ruleset and classic app pin must both have successful exact-head results', async () => {
  const ref = 'f'.repeat(40);
  const rows = [check('Gate', 15368, ref), check('Gate', 999, ref), check('Build', 555, ref)];
  const get = async (_, path) => ({
    '': { full_name: 'stranske/One', private: false, default_branch: 'main' },
    'branches/main': { ...classicProtection('Gate', 15368), name: 'main', commit: { sha: ref } },
    'rules/branches/main': [ruleset('Gate', 239), ruleset('Build', undefined)],
    [`commits/${ref}/check-runs`]: { check_runs: rows, total_count: rows.length },
    [`commits/${ref}/status`]: { statuses: [], total_count: 0, sha: ref },
  })[path];
  const input = { get, repository: 'stranske/One', branch: 'main', ref };
  assert.equal(await qualifyPublicCanary(input), false);
  rows.push(check('Gate', 239, ref));
  assert.equal(await qualifyPublicCanary(input), true);
  rows.push(check('Build', 555, ref, 'failure'));
  assert.equal(await qualifyPublicCanary(input), false);
  rows.push(rows[0]);
  await assert.rejects(qualifyPublicCanary(input), /incomplete_inventory/);
});

test('same-head qualification refuses a classic or ruleset publisher changing during readback', async () => {
  const ref = 'f'.repeat(40);
  for (const source of ['classic', 'ruleset']) {
    let readingChecks = false;
    const get = async (repository, path) => {
      if (!path) return { full_name: repository, private: false, default_branch: 'main' };
      if (path === 'branches/main') {
        const app = readingChecks && source === 'classic' ? 999 : 15368;
        return { ...classicProtection('Gate', app), name: 'main', commit: { sha: ref } };
      }
      if (path === 'rules/branches/main') return [ruleset('Build', readingChecks && source === 'ruleset' ? 999 : 555)];
      readingChecks = true;
      return { total_count: 2, check_runs: [check('Gate', 15368, ref), check('Build', 555, ref)] };
    };
    await assert.rejects(qualifyPublicCanary({ get, repository: 'stranske/One', branch: 'main', ref }),
      /native_no_impact_canary_policy_changed/);
  }
});

test('consumer public observation never sends authorization and fails closed on denial', async t => {
  const send = t.mock.method(globalThis, 'fetch', async () => ({ ok: false, status: 403 }));
  await assert.rejects(readPublicConsumer('stranske/One', 'branches/main'), /public_read_failed.*HTTP403/);
  const [url, options] = send.mock.calls[0].arguments;
  assert.equal(url.href, 'https://api.github.com/repos/stranske/One/branches/main');
  assert.equal(options.headers.Authorization, undefined);
  assert.equal(options.redirect, 'error');
});

test('preview compares every row across both supported evidence representations', async t => {
  const verified = await fixture(t).collect();
  const inputs = { receiver, canaryEvidence: verified.baseline, priorEvidence: verified.prior };
  assert.doesNotThrow(() => verifyPromotionInputs(verified, inputs));
  assert.doesNotThrow(() => verifyPromotionInputs(verified, { receiver,
    canaryEvidence: [...verified.baseline.results].reverse(), priorEvidence: verified.prior.results }));
  for (const invalid of [
    { ...inputs, receiver: peer },
    { ...inputs, canaryEvidence: { ...verified.baseline, results: verified.baseline.results.slice(1) } },
    { ...inputs, canaryEvidence: { ...verified.baseline, results: verified.baseline.results.map(
      ({ head_sha, ...row }) => row) } },
    { ...inputs, canaryEvidence: verified.baseline.results.map(({ head_sha, ...row }) => row) },
    { ...inputs, priorEvidence: { ...verified.prior, results: [] } },
  ]) assert.throws(() => verifyPromotionInputs(verified, invalid), /native_no_impact_promotion_/);
});


const realPlan = 'sha256:85d52756110e5b601217807165f26daad2dcf0f8f9d50a6df6c84e184882a2f1';
const liveSource = 'a38a0cadea7801fd9aec74e76268f8b0140ed208';

test('trusted receipt locator permits a new native attempt for the exact same plan after expiry', () => {
  assert.equal(locator(`47135140568 ${realPlan}`), 47135140568);
  assert.equal(locator(`47180000000 ${realPlan}`), 47180000000);
  assert.throws(() => locator(`47180000000 sha256:${'0'.repeat(64)}`), /locator_mismatch/);
});

test('final continuation waits only for the exact in-progress stage and then requires native success', async () => {
  // Native main workflow_dispatch reusable metadata read from run 47157452527
  // establishes the caller/callee path@sha, ref, and SHA shape. This is the
  // benign synthetic case for the new reviewed caller and existing writer.
  const sha = '1ff90ba760608a4cce4aa194d6836e36f15ca45d';
  const expected = {
    id: 47157452527, run_attempt: 1, path: '.github/workflows/maint-68-lms-pr46-handoff.yml',
    event: 'workflow_dispatch', head_branch: 'main', head_sha: sha,
    repository: { id: 1 }, head_repository: { id: 1 },
    referenced_workflows: [{ path: `stranske/Workflows/.github/workflows/maint-68-sync-consumer-repos.yml@${sha}`,
      ref: 'refs/heads/main', sha }],
  };
  const context = { payload: { repository: { id: 1, default_branch: 'main' } } };
  const opts = { runId: expected.id, attempt: 1, wait: async () => {}, context };
  const sequence = [{ ...expected, status: 'in_progress' },
    { ...expected, status: 'completed', conclusion: 'success' }];
  assert.equal(await awaitVerifiedProducer({ ...opts, read: async () => sequence.shift() }), sha);
  await assert.rejects(awaitVerifiedProducer({ ...opts, read: async () =>
    ({ ...expected, status: 'completed', conclusion: 'failure' }) }), /not_successful/);
  await assert.rejects(awaitVerifiedProducer({ ...opts, read: async () =>
    ({ ...expected, status: 'in_progress' }) }), /not_successful/);
  await assert.rejects(awaitVerifiedProducer({ ...opts, read: async () =>
    ({ ...expected, run_attempt: 2, status: 'completed', conclusion: 'success' }) }), /producer_unverified/);
  await assert.rejects(awaitVerifiedProducer({ ...opts, read: async () =>
    ({ ...expected, path: '.github/workflows/selftest-ci.yml', status: 'completed', conclusion: 'success' }) }),
  /producer_unverified/);
});

test('the exact disjoint guide can remain open; foreign, moved, unsigned or expired ownership is refused', async () => {
  const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
  const repo = 'stranske/Travel-Plan-Permission';
  const head = 'be1525740a5b95f50776842717091151f942b289';
  const tree = '02aca6df7daf0c53190d79baaf6a431ceeef6394';
  const plan = 'sha256:72755a4b60b6fbe6a663e2a7dd887b436cda8e286cb2b7c98bb5661a17cd05e3';
  const source = '00d1deb809d964c7673922101a2e1163feb301c9';
  const baseRecord = { durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    plan_id: plan, generation: '72755a4b60b6', repository: repo, desired_tree_hash: tree, source_commit: source,
    head_observed_sha: head, head_observed_at: '2026-12-03T02:09:57Z', lease_expires_at: '2100-01-01T00:00:00Z',
    delivery_state: 'staging' };
  const observe = ({ record = baseRecord, ref = head, verified = true } = {}) => async (_, resource) => {
    if (resource === 'pulls') return [{ number: 1802, state: 'open', body: formatDeliveryRecord(record),
      head: { sha: head, ref: 'sync/workflows-candidate', repo: { full_name: repo } },
      base: { ref: 'main', repo: { full_name: repo } } }];
    if (resource.startsWith('git/ref/')) return { ref: 'refs/heads/sync/workflows-candidate', object: { sha: ref } };
    return { sha: head, commit: { message: `Consumer-sync plan ID: ${plan}\nSource commit: ${source}`,
      tree: { sha: tree }, verification: { verified, reason: 'valid' } },
    files: [{ filename: 'docs/contracts/tracked-variable-v1.md', sha: 'caf4ad39a18dac63b5ffe1445289d3339ef92b83' }] };
  };
  assert.equal((await readGuideOwner(observe(), repo, true)).head, head);
  await assert.rejects(readGuideOwner(observe(), repo, false), /canary_occupied/);
  for (const inputs of [
    { record: { ...baseRecord, plan_id: realPlan } }, { ref: 'c'.repeat(40) }, { verified: false },
    { record: { ...baseRecord, lease_expires_at: '2020-01-01T00:00:00Z' } },
  ]) await assert.rejects(readGuideOwner(observe(inputs), repo, true), /canary_occupied/);
});

test('final stage proof binds the signed attempt and exactly one receiver file', async () => {
  const head = 'a'.repeat(40), base = 'b'.repeat(40), blob = 'c'.repeat(40);
  const archive = 'd'.repeat(64), guide = 'e'.repeat(64);
  const target = '.github/workflows/pr-46-dependency-repair-contract.yml';
  const message = [
    `Consumer-sync plan ID: ${realPlan}`, `Source commit: ${liveSource}`, 'Native LMS producer run: 99',
    'Native LMS producer attempt: 1', 'Native LMS source receipt run: 47135140568',
    `Native LMS archive SHA256: ${archive}`, `Native LMS guide ownership SHA256: ${guide}`,
  ].join('\n');
  const observe = ({ signed = true, paths = [{ filename: target, status: 'modified', sha: blob }] } = {}) =>
    async (_, resource) => {
      if (resource === 'pulls') return [{ number: 999, state: 'open',
        head: { sha: head, ref: 'sync/workflows-delivery', repo: { full_name: receiver } },
        base: { sha: base, ref: 'main', repo: { full_name: receiver } } }];
      if (resource.endsWith('/files')) return paths;
      return { sha: head, parents: [{ sha: base }],
        commit: { message, verification: { reason: 'valid', verified: signed } } };
    };
  assert.deepEqual(await observeSignedStage({ get: observe() }),
    { runId: 99, attempt: 1, originalRunId: 47135140568, archive, guideDigest: guide, base, blob, head, pr: 999 });
  await assert.rejects(observeSignedStage({ get: observe({ signed: false }) }), /signed_delivery_unverified/);
  await assert.rejects(observeSignedStage({ get: observe({ paths: [
    { filename: target, status: 'modified', sha: blob }, { filename: 'README.md', status: 'modified', sha: blob },
  ] }) }), /signed_delivery_unverified/);
});


test('actual caller/callee metadata shape must include successful writer jobs and reviewed workflow bytes', async () => {
  const fs = require('node:fs');
  const sha = '1ff90ba760608a4cce4aa194d6836e36f15ca45d';
  const id = 47157452527, attempt = 1;
  const root = '.github/workflows/maint-68-lms-pr46-handoff.yml';
  const reusable = '.github/workflows/maint-68-sync-consumer-repos.yml';
  const context = { repo: { owner: 'stranske', repo: 'Workflows' },
    payload: { repository: { id: 1, default_branch: 'main' } } };
  const run = { id, run_attempt: attempt, path: root, head_branch: 'main', head_sha: sha,
    event: 'workflow_dispatch', status: 'completed', conclusion: 'success',
    repository: { id: 1 }, head_repository: { id: 1 },
    referenced_workflows: [{ path: `stranske/Workflows/${reusable}@${sha}`, ref: 'refs/heads/main', sha }] };
  const jobs = ['qualify', 'Stage qualified LMS PR 46 using the signed writer / verify-native-lms',
    `Stage qualified LMS PR 46 using the signed writer / Sync ${receiver}`]
    .map(name => ({ name, run_id: id, run_attempt: attempt, head_sha: sha, conclusion: 'success' }));
  const read = ({ rows = jobs, modify = false } = {}) => fn => fn({ rest: {
    actions: { getWorkflowRun: async () => ({ data: run }),
      listJobsForWorkflowRunAttempt: async ({ attempt_number }) => {
        assert.equal(attempt_number, attempt);
        return { data: { total_count: rows.length, jobs: rows } };
      } },
    repos: { getContent: async ({ path, ref }) => {
      assert.equal(ref, sha);
      const bytes = fs.readFileSync(path);
      return { data: { encoding: 'base64', content: modify ? 'AA==' : bytes.toString('base64') } };
    } },
  } });
  await verifyProducer({ withRetry: read(), context, runId: id, attempt });
  await assert.rejects(verifyProducer({ withRetry: read({ rows: jobs.slice(0, 2) }), context, runId: id, attempt }),
    /staging_jobs_unverified/);
  await assert.rejects(verifyProducer({ withRetry: read({ rows: [...jobs.slice(0, 2),
    { ...jobs[2], conclusion: 'skipped' }] }), context, runId: id, attempt }), /staging_jobs_unverified/);
  await assert.rejects(verifyProducer({ withRetry: read({ modify: true }), context, runId: id, attempt }),
    /staging_workflow_unreviewed/);
});
