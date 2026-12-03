'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const reader = require('../consumer_sync/maint68_scoped_receipt');
const qualification = require('../consumer_sync/no_impact_qualification');
const publicGit = require('../consumer_sync/no_impact_git');
const { validateCanaryEvidence } = require('../consumer_sync/sync_pr_merge_contract');
const { SHIPMENT, qualifyShipment } = require('../consumer_sync/lms_guard_shipment');

const MAIN = 'refs/heads/main';
const PRODUCER = '.github/workflows/maint-68-sync-consumer-repos.yml';
const TARGET = '.github/workflows/agents-guard.yml';
const REGISTRY = '.github/agents/registry.yml';

function fixture(t) {
  const oldWorkflowRef = process.env.GITHUB_WORKFLOW_REF;
  process.env.GITHUB_WORKFLOW_REF = `stranske/Workflows/${PRODUCER}@${MAIN}`;
  t.after(() => {
    if (oldWorkflowRef === undefined) delete process.env.GITHUB_WORKFLOW_REF;
    else process.env.GITHUB_WORKFLOW_REF = oldWorkflowRef;
  });

  const binding = {
    plan_id: SHIPMENT.plan_id, plan_scope: SHIPMENT.plan_scope,
    scope_base_sha: SHIPMENT.scope_base_sha, source_commit: SHIPMENT.source_commit,
  };
  const registry = [SHIPMENT.receiver, ...SHIPMENT.canaries,
    ...Array.from({ length: 12 }, (_, index) => `stranske/receiver-${index}`)];
  const run = {
    id: 47216513586, run_attempt: 1, head_sha: 'cbba52f01f9861f52641625a1f440f6e096923d9',
    path: PRODUCER, event: 'workflow_dispatch', head_branch: 'main',
    status: 'completed', conclusion: 'success', updated_at: '2026-12-03T22:20:25Z',
  };
  const projection = {
    receiver: SHIPMENT.receiver, target: TARGET, target_source: `templates/consumer-repo/${TARGET}`,
    rows: registry.map((repo, index) => ({
      repo, head: index === 0 ? SHIPMENT.receiver_base : index.toString(16).padStart(40, '0'),
      changed_paths: index === 0 ? [TARGET] : [],
    })),
    owners: SHIPMENT.canaries.map(repository => ({ repository, owner: { pr: 1, head: 'a'.repeat(40) } })),
    policies: SHIPMENT.canaries.map(repository => ({ repository, policy: { gateRuns: [200] } })),
  };
  const receipt = {
    ...binding, state: 'preview_verified',
    plan: { plan_id: binding.plan_id, entries: [{ target: TARGET }, { target: REGISTRY }] }, full: { entries: [] },
    scope: { mode: binding.plan_scope },
    proof: {
      projection, run_id: run.id, run_attempt: run.run_attempt, head_sha: run.head_sha,
      artifact_id: 15779499798,
      archive_sha256: '26647e908f5f10418e233b6aff8ca3b1b2cb37f8ac411a47fbfd464aa7226171',
      prepare_job_id: 144647342373, workflow_blob_sha: '3c045c2fea20c3326eaba7ed5058fd069ea06c0d',
    },
  };
  const state = { arguments: [], finalRun: structuredClone(run), live: structuredClone(projection) };
  t.mock.method(reader, 'readNoImpactPreview', async args => {
    assert.deepEqual(args.run, run);
    assert.deepEqual(args.candidates, SHIPMENT.canaries);
    state.arguments.push('read');
    return receipt;
  });
  t.mock.method(qualification, 'qualifySourceDelta', async args => {
    assert.equal(args.plan, receipt.plan);
    assert.equal(args.full, receipt.full);
    assert.equal(args.scope, receipt.scope);
    assert.deepEqual(args.receivers, [SHIPMENT.receiver]);
    assert.equal(args.authenticatedMetadata, true);
    state.arguments.push('qualify');
    return state.live;
  });
  const github = { rest: { actions: { getWorkflowRun: async ({ run_id, owner, repo }) => {
    assert.deepEqual([run_id, owner, repo], [47216513586, 'stranske', 'Workflows']);
    const data = state.arguments.length === 0 ? run : state.finalRun;
    state.arguments.push('run');
    return { data };
  } }, repos: {}, git: {} } };
  state.args = {
    github, core: {}, registry, canaries: [...SHIPMENT.canaries], binding,
    withRetry: fn => fn(github),
    context: { ref: MAIN, eventName: 'workflow_dispatch', repo: { owner: 'stranske', repo: 'Workflows' },
      payload: { repository: { default_branch: 'main' } } },
  };
  return { ...state, state, receipt, qualify: () => qualifyShipment(state.args) };
}

test('ordinary evidence derives only from the retained run and one live qualification', async t => {
  const f = fixture(t);
  const { canaryEvidence, peerEvidence, projection } = await f.qualify();
  assert.deepEqual(f.arguments, ['run', 'read', 'qualify', 'run']);
  assert.equal(projection, f.state.live);
  assert.equal(peerEvidence.results.length, 15);
  assert.deepEqual(canaryEvidence.results.map(row => row.repo), SHIPMENT.canaries);
  assert.equal(validateCanaryEvidence(canaryEvidence.results, SHIPMENT.canaries).ok, true);
  assert.deepEqual(peerEvidence.results.filter(row => row.evidence_source === 'no-change-canary'),
    canaryEvidence.results);
  const peers = peerEvidence.results.filter(row => row.evidence_source === 'no-change-delivery');
  assert.equal(peers.length, 12);
  assert.ok(peers.every(row => row.delivery_validation_state === 'exact-tree-no-change'
    && row.required_check_state === 'not-applicable' && row.repo !== SHIPMENT.receiver));
});

test('authenticated canary metadata uses only bounded allowlisted GETs on the existing client', async () => {
  const calls = [];
  const github = {
    constructor() { throw new Error('a separate client must not be constructed'); },
    async request(route, params) {
      calls.push({ route, params });
      return { data: { native: true } };
    },
  };
  const repository = SHIPMENT.canaries[0];
  const read = await qualification.createPublicReader({ github, authenticatedMetadata: true,
    registry: new Set([repository]), readRef: async () => 'a'.repeat(40) });
  await assert.rejects(read(SHIPMENT.receiver, 'pulls'), /repository_not_registered/);
  await assert.rejects(read(repository, '../issues'), /metadata_route_unapproved/);
  await assert.rejects(read(repository, 'actions/artifacts/1/zip'), /metadata_route_unapproved/);
  assert.equal((await read(repository, 'git/ref/heads/sync%2Fworkflows-candidate')).object.sha, 'a'.repeat(40));
  const requiredRoutes = ['branches/main', `commits/${'a'.repeat(40)}/status`, `commits/${'a'.repeat(40)}/statuses`];
  for (let request = 0; request < 55; request++) {
    assert.deepEqual(await read(repository, requiredRoutes[request % requiredRoutes.length]), { native: true });
  }
  await assert.rejects(read(repository, 'branches/main'), /public_read_budget_exhausted/);
  assert.equal(calls.length, 55);
  assert.ok(calls.every(({ route, params }, index) => route === `GET /repos/{owner}/{repo}/${requiredRoutes[index % requiredRoutes.length]}`
    && params.owner === 'stranske' && params.repo === repository.split('/')[1]
    && params.request.redirect === 'error' && params.request.retries === 0
    && !Object.hasOwn(params.headers, 'authorization')));
});

test('main branch of an unrelated workflow cannot invoke shipment qualification', async t => {
  const f = fixture(t);
  process.env.GITHUB_WORKFLOW_REF = 'stranske/Workflows/.github/workflows/other.yml@refs/heads/main';
  await assert.rejects(f.qualify(), /untrusted_workflow/);
  assert.deepEqual(f.arguments, []);
});

test('a different source range is refused before any reads', async t => {
  const f = fixture(t);
  f.args.binding.source_commit = 'b'.repeat(40);
  await assert.rejects(f.qualify(), /binding_mismatch/);
  assert.deepEqual(f.arguments, []);
});

test('same native run with a different archive is refused before live reads', async t => {
  const f = fixture(t);
  f.receipt.proof.artifact_id += 1;
  await assert.rejects(f.qualify(), /receipt_unverified/);
  assert.deepEqual(f.arguments, ['run', 'read']);
});

test('wrong frozen receiver base is refused before live reads', async t => {
  const f = fixture(t);
  f.receipt.proof.projection.rows[0].head = 'b'.repeat(40);
  await assert.rejects(f.qualify(), /scope_mismatch/);
  assert.deepEqual(f.arguments, ['run', 'read']);
});

test('changed native owner or Gate publisher cannot derive ordinary evidence', async t => {
  const f = fixture(t);
  f.state.live.policies[0].policy.gateRuns = [201];
  await assert.rejects(f.qualify(), /live_projection_changed/);
  assert.deepEqual(f.arguments, ['run', 'read', 'qualify']);
});

function movePeer(f, index) {
  const current = f.state.live.rows[index];
  const old = f.receipt.proof.projection.rows[index];
  current.head = 'b'.repeat(40);
  const comparison = { status: 'ahead', behind_by: 0, ahead_by: 1, total_commits: 1,
    base_commit: { sha: old.head }, merge_base_commit: { sha: old.head },
    commits: [{ sha: current.head }], files: [{ filename: 'docs/status.md', status: 'modified' }] };
  const liveRef = { ref: MAIN, object: { sha: current.head } };
  f.args.github.rest.repos.compareCommitsWithBasehead = async args => {
    assert.equal(args.basehead, `${old.head}...${current.head}`);
    assert.deepEqual([args.owner, args.repo, args.page, args.per_page], [...old.repo.split('/'), 1, 100]);
    f.arguments.push('compare');
    return { data: comparison };
  };
  f.args.github.rest.git.getRef = async args => {
    assert.deepEqual([args.owner, args.repo, args.ref], [...old.repo.split('/'), 'heads/main']);
    f.arguments.push('ref');
    return { data: liveRef };
  };
  return { comparison, liveRef, current };
}

test('one proven noncanary fast-forward carries its ordinary no-change evidence', async t => {
  const f = fixture(t);
  const { current } = movePeer(f, 4);
  const { peerEvidence } = await f.qualify();
  assert.deepEqual(f.arguments, ['run', 'read', 'qualify', 'compare', 'ref', 'run']);
  assert.equal(peerEvidence.results.find(row => row.repo === current.repo).head_sha, current.head);
});

test('a changed canary default cannot carry the native policy receipt', async t => {
  const f = fixture(t);
  movePeer(f, 1);
  await assert.rejects(f.qualify(), /live_projection_changed/);
  assert.deepEqual(f.arguments, ['run', 'read', 'qualify']);
});

test('a complete compare that renames the managed dependency refuses the peer carry', async t => {
  const f = fixture(t);
  const { comparison } = movePeer(f, 4);
  comparison.files = [{ filename: 'config/renamed.yml', previous_filename: REGISTRY, status: 'renamed' }];
  await assert.rejects(f.qualify(), /peer_carry_refused.*managed_path_changed/);
  assert.deepEqual(f.arguments, ['run', 'read', 'qualify', 'compare']);
});

test('a compare with more commits than the returned page refuses the peer carry', async t => {
  const f = fixture(t);
  const { comparison } = movePeer(f, 4);
  comparison.total_commits = 101;
  comparison.ahead_by = 101;
  await assert.rejects(f.qualify(), /peer_compare_incomplete/);
});

test('a second movement during the peer compare refuses the peer carry', async t => {
  const f = fixture(t);
  const { liveRef } = movePeer(f, 4);
  liveRef.object.sha = 'c'.repeat(40);
  await assert.rejects(f.qualify(), /peer_head_changed/);
});

test('changed terminal producer attempt after live qualification cannot derive ordinary evidence', async t => {
  const f = fixture(t);
  f.finalRun.run_attempt = 2;
  await assert.rejects(f.qualify(), /producer_unverified/);
  assert.deepEqual(f.arguments, ['run', 'read', 'qualify', 'run']);
});

test('qualification also binds actual Guard bytes at the immutable source and receiver base', async t => {
  const f = fixture(t);
  const blobs = [];
  t.mock.method(publicGit, 'withPublicGit', async (roster, callback) => {
    assert.equal(roster, f.args.registry);
    return callback({ readBytes: async (...args) => {
      blobs.push(args);
      return Buffer.from('unexpected file');
    } });
  });
  t.mock.method(qualification, 'qualifySourceDelta', args => args.withGit(args.registry, () => f.state.live));
  await assert.rejects(f.qualify(), /guard_blob_mismatch/);
  assert.deepEqual(blobs, [
    ['stranske/Workflows', SHIPMENT.source_commit, `templates/consumer-repo/${TARGET}`],
    [SHIPMENT.receiver, SHIPMENT.receiver_base, TARGET],
  ]);
});
