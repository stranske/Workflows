'use strict';

const assert = require('node:assert/strict');
const test = require('node:test');
const nativeReceipts = require('../consumer_sync/maint68_scoped_receipt');
const { awaitVerifiedProducer, locator, matchesTemplateBlob, observeSignedStage, readGuideOwner, collectNoImpactBaselines, qualifyPublicCanary, createPublicReader,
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
    ({ ...binding, state: options.state || 'not_started', proof, plan: { entries: [{
      resolved_source: 'templates/consumer-repo/.github/workflows/pr-46-dependency-repair-contract.yml',
      content_sha256: `sha256:${'a'.repeat(64)}`,
    }] } }));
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
  const get = async (_, path, query) => {
    const named = rows.filter(row => row.name === query?.check_name);
    return ({
    '': { full_name: 'stranske/One', private: false, default_branch: 'main' },
    'branches/main': { ...classicProtection('Gate', 15368), name: 'main', commit: { sha: ref } },
    'rules/branches/main': [ruleset('Gate', 239), ruleset('Build', undefined)],
    [`commits/${ref}/check-runs`]: { check_runs: named, total_count: named.length },
    [`commits/${ref}/status`]: { statuses: [], total_count: 0, sha: ref },
    })[path];
  };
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
    const get = async (repository, path, query) => {
      if (!path) return { full_name: repository, private: false, default_branch: 'main' };
      if (path === 'branches/main') {
        const app = readingChecks && source === 'classic' ? 999 : 15368;
        return { ...classicProtection('Gate', app), name: 'main', commit: { sha: ref } };
      }
      if (path === 'rules/branches/main') return [ruleset('Build', readingChecks && source === 'ruleset' ? 999 : 555)];
      readingChecks = true;
      return { total_count: 1, check_runs: [check(query.check_name, query.check_name === 'Gate' ? 15368 : 555, ref)] };
    };
    await assert.rejects(qualifyPublicCanary({ get, repository: 'stranske/One', branch: 'main', ref }),
      /native_no_impact_canary_policy_changed/);
  }
});

test('consumer public observation uses a fresh anonymous wrapped client and fails closed on denial', async () => {
  const seen = [];
  class AnonymousClient {
    constructor(options) { seen.push(options); }
    async request(route, options) {
      seen.push({ route, options });
      throw Object.assign(new Error('denied'), { status: 403 });
    }
  }
  const read = await createPublicReader({ github: { constructor: AnonymousClient } });
  await assert.rejects(read('stranske/One', 'branches/main'), /public_read_failed.*HTTP403/);
  assert.deepEqual(seen[0], { retry: { enabled: false } });
  assert.equal(seen[1].route, 'GET /repos/{owner}/{repo}/branches/main');
  assert.equal(seen[1].options.headers.Authorization, undefined);
  assert.equal(seen[1].options.request.redirect, 'error');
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
  const original = await readGuideOwner(observe(), repo, true);
  assert.equal(original.head, head);
  const cached = async (repository, resource) => {
    assert.ok(!resource.startsWith('commits/'), 'the immutable commit is already verified');
    return observe()(repository, resource);
  };
  assert.deepEqual(await readGuideOwner(cached, repo, true, original), original);
  const updatedRecord = { ...baseRecord, desired_tree_hash: 'd'.repeat(40) };
  await assert.rejects(readGuideOwner(observe({ record: updatedRecord }), repo, true, original), /canary_occupied/);
  const reobserved = await readGuideOwner(observe({ record: updatedRecord }), repo, true, null, true);
  assert.notDeepEqual(reobserved, original);
  assert.equal(reobserved.desired_tree_hash, updatedRecord.desired_tree_hash);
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
      if (resource.startsWith('git/ref/')) return { ref: 'refs/heads/sync/workflows-delivery', object: { sha: head } };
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
    .map(name => ({ name, run_id: id, run_attempt: attempt, head_sha: sha, conclusion: 'success',
      steps: name.endsWith(`/ Sync ${receiver}`) ?
        [{ name: 'Create sync PR', status: 'completed', conclusion: 'success' }] : [] }));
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
  await assert.rejects(verifyProducer({ withRetry: read({ rows: [...jobs.slice(0, 2),
    { ...jobs[2], steps: [{ name: 'Create sync PR', status: 'completed', conclusion: 'skipped' }] }] }),
  context, runId: id, attempt }), /staging_jobs_unverified/);
  await assert.rejects(verifyProducer({ withRetry: read({ modify: true }), context, runId: id, attempt }),
    /staging_workflow_unreviewed/);
});

test('final campaign rereads all peer defaults and rejects omitted peer drift before the writer', async () => {
  const { createHash } = require('node:crypto');
  const { recheckCampaignAcceptance } = require('../consumer_sync/pr46_lms_native_handoff');
  const nativeCanaries = require('../../../config/consumer_sync_canaries.json').canaries.map(row => row.repo);
  const omitted = Array.from({ length: 12 }, (_, i) => `stranske/Peer-${i}`);
  const expectedHead = 'f'.repeat(40);
  const signedHead = 'a'.repeat(40);
  const authorizedPeers = [...nativeCanaries, ...omitted];
  const campaign = { results: authorizedPeers.map(repo => ({
    repo, head_sha: expectedHead, plan_id: realPlan, source_commit: liveSource,
  })) };
  const authorization = { authorized: true, plan_id: realPlan, source_commit: liveSource,
    rows: [{ repository: receiver, pr: 9, head_sha: signedHead },
      ...authorizedPeers.map(repository => ({ repository, no_change: true }))] };
  const policies = nativeCanaries.map(repo => [repo, {
    publishers: [['Gate', [15368]]], classic: { enabled: true }, rulesetFlags: [],
  }]);
  const guideDigest = createHash('sha256').update(JSON.stringify({ owners: [], policies })).digest('hex');
  const inspect = (moved, seen) => async (repository, resource) => {
    if (repository === receiver) {
      if (!resource) return { full_name: receiver, private: false, default_branch: 'main' };
      if (resource === 'commits') return [{ sha: moved === receiver ? 'c'.repeat(40) : expectedHead }];
      if (resource === 'pulls') return [{ number: 9, state: 'open',
        head: { sha: signedHead, ref: 'sync/workflows-delivery', repo: { full_name: receiver } },
        base: { sha: expectedHead, ref: 'main', repo: { full_name: receiver } } }];
      if (resource.startsWith('git/ref/')) return { ref: 'refs/heads/sync/workflows-delivery', object: { sha: signedHead } };
      if (resource.endsWith('/files')) return [{ filename: '.github/workflows/pr-46-dependency-repair-contract.yml',
        status: 'modified', sha: 'c'.repeat(40) }];
      return { sha: signedHead, parents: [{ sha: expectedHead }], commit: {
        message: [`Consumer-sync plan ID: ${realPlan}`, `Source commit: ${liveSource}`, 'Native LMS producer run: 99',
          'Native LMS producer attempt: 1', 'Native LMS source receipt run: 47135140568',
          `Native LMS archive SHA256: ${'d'.repeat(64)}`, `Native LMS guide ownership SHA256: ${guideDigest}`].join('\n'),
        verification: { verified: true, reason: 'valid' },
      } };
    }
    switch (resource) {
    case '': return { full_name: repository, private: false, default_branch: 'main' };
    case 'branches/main': return { ...classicProtection('Gate', 15368), name: 'main', commit: { sha: expectedHead } };
    case 'rules/branches/main':
    case 'pulls': return [];
    case `commits/${expectedHead}/check-runs`: return { total_count: 1,
      check_runs: [check('Gate', 15368, expectedHead)] };
    case 'commits':
      seen.push(repository);
      return [{ sha: repository === moved ? 'e'.repeat(40) : expectedHead }];
    default: throw new Error(`unexpected peer read ${resource}`);
    }
  };
  const input = { campaign, authorization, signedHead, signedBase: expectedHead, signedPr: 9, guideDigest };
  const peerReads = [];
  await recheckCampaignAcceptance({ ...input, get: inspect('', peerReads) });
  assert.deepEqual(peerReads.sort(), omitted.sort());
  await recheckCampaignAcceptance({ ...input, authorization: undefined, registeredRepos: [...authorizedPeers, receiver],
    get: inspect('', []) });
  await assert.rejects(recheckCampaignAcceptance({ ...input, authorization: undefined,
    registeredRepos: [...authorizedPeers, receiver], get: inspect(omitted[0], []) }), /campaign_peer_head_changed/);
  await assert.rejects(
    recheckCampaignAcceptance({ ...input, get: inspect(omitted[0], []) }),
    /campaign_peer_head_changed:stranske\/Peer-/,
  );
  await assert.rejects(recheckCampaignAcceptance({ ...input, get: inspect(receiver, []) }), /campaign_receiver_changed/);
});


test('real plan verifies the resolved template instead of the distinct root PR 46 workflow', t => {
  const { execFileSync, spawnSync } = require('node:child_process');
  if (spawnSync('git', ['cat-file', '-e', liveSource]).status !== 0) {
    t.skip('Immutable plan source object is outside this shallow checkout');
    return;
  }
  const digest = 'sha256:ff6e834d9cc610f60f86f8432095c9d6fbc6bcd9f37223c2cbf2f04c213ecf94';
  const target = '.github/workflows/pr-46-dependency-repair-contract.yml';
  const read = path => ({
    type: 'file', encoding: 'base64',
    sha: execFileSync('git', ['rev-parse', `${liveSource}:${path}`], { encoding: 'utf8' }).trim(),
    content: execFileSync('git', ['show', `${liveSource}:${path}`]).toString('base64'),
  });
  const expected = read(`templates/consumer-repo/${target}`);
  const root = read(target);
  assert.equal(expected.sha, '512e46f525ce29b7ef72ba9ba9315053de2cd58f');
  assert.notEqual(root.sha, expected.sha);
  assert.equal(matchesTemplateBlob(expected, expected.sha, digest), true);
  assert.equal(matchesTemplateBlob(root, root.sha, digest), false);
});
