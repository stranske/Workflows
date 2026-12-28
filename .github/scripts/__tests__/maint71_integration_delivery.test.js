'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { prepareIntegrationDelivery } = require('../consumer_sync/maint71_merge_sync_prs');
const { replaceDeliveryRecord } = require('../sync_pr_lease_contract');

function fixture() {
  const record = { schema: 'sync-pr-delivery-record/v1', delivery_state: 'staging',
    repository: 'owner/repo', durable_issue_url: 'https://github.com/owner/source/issues/1',
    source_commit: 'b'.repeat(40), plan_id: 'fixed-plan', generation: 'generation',
    head_observed_sha: 'a'.repeat(40), head_observed_at: '2026-10-16T00:00:00Z',
    desired_tree_hash: 'tree', lease_expires_at: '2099-01-01T00:00:00Z' };
  const pr = { state: 'open', draft: false, auto_merge: null,
    head: { sha: record.head_observed_sha }, body: `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->` };
  return { record, pr };
}

test('integration preparation requests no reviewer and does not assert passing CI', async () => {
  const { pr, record } = fixture();
  let seals = 0;
  await prepareIntegrationDelivery({ pr, record, hold: async () => pr, seal: async (args) => {
    seals++;
    assert.equal(args.settlement.reason, 'integration_checks_required');
    assert.deepEqual(args.settlement.responded, []);
    assert.equal(args.record.source_commit, record.source_commit);
    assert.equal(args.pr.head.sha, pr.head.sha);
    assert.equal(args.record.delivery_state, 'staging');
    return { body: args.pr.body };
  } });
  assert.equal(seals, 1);
});

test('integration preparation refuses changed head, source, plan, ownership state or readiness', async () => {
  for (const mutate of [
    p => { p.head.sha = 'c'.repeat(40); },
    p => { p.body = replaceDeliveryRecord(p.body, { source_commit: 'c'.repeat(40) }); },
    p => { p.body = replaceDeliveryRecord(p.body, { plan_id: 'other' }); },
    p => { p.body = replaceDeliveryRecord(p.body, { delivery_state: 'sealed', review_started_at: '2026-10-16T00:00:00Z', sealed_at: '2026-10-16T00:01:00Z', sealed_head_sha: p.head.sha }); },
    p => { p.draft = true; }, p => { p.auto_merge = {}; }, p => { p.state = 'closed'; },
  ]) {
    const { pr, record } = fixture(); const current = structuredClone(pr); mutate(current);
    await assert.rejects(prepareIntegrationDelivery({ pr, record, hold: async () => current,
      seal: async () => assert.fail('changed delivery must never seal') }), /changed/);
  }
});

test('dry run cannot change delivery and unbound payload cannot enter preparation', async () => {
  const { pr, record } = fixture();
  const args = { pr, record, dryRun: true,
    hold: async () => assert.fail('dry run must not mutate'), seal: async () => assert.fail('dry run must not seal') };
  assert.equal((await prepareIntegrationDelivery(args)).dryRun, true);
  record.source_commit = '';
  await assert.rejects(prepareIntegrationDelivery(args), /bound source/);
});

test('sealed delivery explicitly dispatches Gate on the PR branch with PR context', async (t) => {
  const { requestSealedGate } = require('../consumer_sync/maint71_merge_sync_prs');
  const calls = [];
  t.mock.method(console, 'log', () => {});
  const client = { rest: { actions: {
    createWorkflowDispatch: async args => { calls.push(args); return { status: 204 }; },
    listWorkflowRuns: async () => ({ data: { workflow_runs: [{ id: 4104,
      event: 'workflow_dispatch', head_branch: 'sync/workflows-delivery',
      head_sha: 'a'.repeat(40), created_at: new Date().toISOString() }] } }),
  } } };
  const args = { owner: 'owner', repo: 'repo', pr: { number: 42,
    head: { ref: 'sync/workflows-delivery', sha: 'a'.repeat(40) } },
    withRetry: callback => callback(client) };
  assert.deepEqual(await requestSealedGate(args), { mode: 'dispatch', status: 204, run_id: 4104 });
  assert.deepEqual(calls, [{ owner: 'owner', repo: 'repo', workflow_id: 'pr-00-gate.yml',
    ref: 'sync/workflows-delivery', inputs: { pr_number: '42' } }]);
  client.rest.actions.createWorkflowDispatch = async () => { throw new Error('dispatch denied'); };
  assert.deepEqual(await requestSealedGate(args), { mode: 'failed', status: 'unknown', reason: 'dispatch denied' });
  assert.match((await requestSealedGate({ ...args, pr: { number: 42 } })).reason, /head ref/);
});

for (const status of [422, 404]) {
  test(`legacy Gate HTTP ${status} reports failure without label fallback and integration cycle continues`, async (t) => {
    const { requestSealedGate } = require('../consumer_sync/maint71_merge_sync_prs');
    const { buildMergeReport, buildMarkdownSummary } = require('../consumer_sync/sync_pr_merge_contract');
    const labels = [];
    const dispatches = [];
    const logs = [];
    t.mock.method(console, 'log', (...args) => logs.push(args.join(' ')));
    const client = { rest: {
      actions: { createWorkflowDispatch: async args => {
        dispatches.push(args.repo);
        if (args.repo === 'legacy') throw Object.assign(new Error('legacy dispatch'), { status });
        return { status: 204 };
      }, listWorkflowRuns: async () => ({ data: { workflow_runs: [{ id: 4104,
        event: 'workflow_dispatch', head_branch: 'sync/workflows-delivery',
        head_sha: 'a'.repeat(40), created_at: new Date().toISOString() }] } }) },
      issues: { addLabels: async args => { labels.push(args); } },
    } };
    const results = [];
    for (const repo of ['legacy', 'modern']) {
      const { pr, record } = fixture();
      pr.number = 42;
      pr.head.ref = 'sync/workflows-delivery';
      const sealed = await prepareIntegrationDelivery({ pr, record, hold: async () => pr,
        seal: async () => ({ gateRequest: await requestSealedGate({
          owner: 'owner', repo, pr, withRetry: callback => callback(client),
        }) }),
      });
      results.push({ repository: `owner/${repo}`, status: 'delivery_sealed_checks_pending',
        gate_request: sealed.gateRequest });
    }
    assert.deepEqual(dispatches, ['legacy', 'modern']);
    assert.deepEqual(labels, []);
    assert.ok(logs.includes(`seal: owner/legacy#42 gate request failed: ${status} legacy dispatch`));
    assert.deepEqual(results.map(row => row.gate_request), [
      { mode: 'failed', status, reason: 'legacy dispatch' }, { mode: 'dispatch', status: 204, run_id: 4104 },
    ]);
    const report = buildMergeReport({ results });
    assert.equal(report.summary.gate_label_fallback, 0);
    assert.equal(report.summary.delivery_sealed_checks_pending, 2);
    assert.doesNotMatch(buildMarkdownSummary(report), /gate_label_fallback/);
  });
}

test('a behind strict delivery is not resealed on an unchanged head', async (t) => {
  // Pension-Data#1171 / Inv-Man-Intake#1217, 2026-12-26 11:06-11:34Z: pass A
  // restaged a green, behind, sealed delivery for a base refresh; pass B then
  // resealed the same head and re-ran its Gate, alternating until attempt 50.
  const { integrationStagingPass, BASE_REFRESH_HEAD_EVIDENCE } = require('../consumer_sync/maint71_merge_sync_prs');
  t.mock.method(console, 'log', () => {});
  const { pr, record } = fixture();
  pr.number = 1171;
  pr.head.ref = 'sync/workflows-candidate';
  pr.mergeable_state = 'behind';
  // The record pass A left: staging, with the head the refresh was requested for.
  pr.body = replaceDeliveryRecord(pr.body, { review_evidence: { [BASE_REFRESH_HEAD_EVIDENCE]: pr.head.sha } });
  const staged = { ...record, review_evidence: { [BASE_REFRESH_HEAD_EVIDENCE]: pr.head.sha } };
  let seals = 0;
  const reruns = [];
  const withRetry = callback => callback({ rest: {
    actions: { reRunWorkflow: async args => { reruns.push(args); return { status: 201 }; } },
    repos: { getCommit: async () => assert.fail('a canary refresh needs no promotion evidence') },
  } });
  const requests = [];
  for (const passNumber of [1, 2]) {
    const pass = await integrationStagingPass({ owner: 'stranske', repo: 'Pension-Data', pr,
      record: staged, metadata: { sync_phase: 'canary' },
      deliveryContext: { owner: 'stranske', repo: 'Pension-Data', pr: pr.number, head_sha: pr.head.sha },
      requiredContexts: new Set(['Gate / gate']), willMerge: true, withRetry,
      prepare: () => prepareIntegrationDelivery({ pr, record: staged, hold: async () => pr,
        seal: async () => {
          seals++;
          await withRetry(client => client.rest.actions.reRunWorkflow({
            owner: 'stranske', repo: 'Pension-Data', run_id: 51906120512 }));
          return { body: pr.body, gateRequest: { mode: 'rerun', run_id: 51906120512 } };
        } }) });
    const rows = pass.result ? [pass.result] : [];
    assert.equal(rows.filter(row => row.status === 'stable_base_refresh_required').length, 1,
      `pass ${passNumber} reports exactly one refresh request`);
    requests.push(...rows);
  }
  assert.equal(seals, 0, 'an unchanged behind head is never resealed');
  assert.equal(reruns.length, 0, 'an unchanged behind head never re-runs its Gate');
  assert.equal(requests.length, 2);
  for (const row of requests) {
    assert.equal(row.next_command, 'dispatch-maint-68-phase-canary-no-filter');
    assert.equal(row.blocker_owner, 'maint-68');
    assert.equal(row.promotion_evidence, null);
    assert.equal(row.head_sha, pr.head.sha);
  }
});

test('a behind promoted delivery repeats its refresh with promotion evidence', async (t) => {
  const { integrationStagingPass, BASE_REFRESH_HEAD_EVIDENCE } = require('../consumer_sync/maint71_merge_sync_prs');
  t.mock.method(console, 'log', () => {});
  const { pr, record } = fixture();
  pr.number = 1217;
  pr.mergeable_state = 'behind';
  const staged = { ...record, review_evidence: { [BASE_REFRESH_HEAD_EVIDENCE]: pr.head.sha } };
  const evidence = { schema: 'x' };
  const contract = require('../consumer_sync/sync_pr_merge_contract');
  t.mock.method(contract, 'parsePromotionEvidenceFromCommitMessage', () => evidence);
  const withRetry = callback => callback({ rest: { repos: { getCommit: async () => ({ data: {
    commit: { message: 'promote', verification: { verified: true, reason: 'valid' } } } }) } } });
  const pass = await integrationStagingPass({ owner: 'stranske', repo: 'Inv-Man-Intake', pr,
    record: staged, metadata: { sync_phase: 'promote' }, deliveryContext: {},
    requiredContexts: new Set(['Gate / gate']), willMerge: true, withRetry,
    prepare: async () => assert.fail('must not seal') });
  assert.equal(pass.result.status, 'stable_base_refresh_required');
  assert.equal(pass.result.next_command, 'rerun-maint-68-phase-promote-with-same-evidence');
  assert.equal(pass.result.promotion_evidence, evidence);
});

test('a new head, a current base or a non-strict repository seals as before', async (t) => {
  const { integrationStagingPass, BASE_REFRESH_HEAD_EVIDENCE } = require('../consumer_sync/maint71_merge_sync_prs');
  t.mock.method(console, 'log', () => {});
  for (const variant of ['new-head', 'not-behind', 'no-required-contexts', 'no-marker']) {
    const { pr, record } = fixture();
    pr.mergeable_state = variant === 'not-behind' ? 'clean' : 'behind';
    const markedHead = variant === 'new-head' ? 'c'.repeat(40) : pr.head.sha;
    const staged = variant === 'no-marker' ? record
      : { ...record, review_evidence: { [BASE_REFRESH_HEAD_EVIDENCE]: markedHead } };
    let seals = 0;
    const pass = await integrationStagingPass({ owner: 'o', repo: 'r', pr, record: staged,
      metadata: { sync_phase: 'canary' }, deliveryContext: {},
      requiredContexts: new Set(variant === 'no-required-contexts' ? [] : ['Gate / gate']),
      willMerge: true, withRetry: () => assert.fail('no network'),
      prepare: async () => { seals++; return { gateRequest: { mode: 'rerun' } }; } });
    assert.equal(pass.result, undefined, variant);
    assert.equal(seals, 1, variant);
  }
});
