'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');
const shipment = require('../consumer_sync/lms_guard_shipment');
const { SHIPMENT } = shipment;
const { run, dispatchCanaryPromotion, buildCanaryPromotionEvidence } =
  require('../consumer_sync/maint71_merge_sync_prs');
const { buildCampaignCommitAuthorization } = require('../consumer_sync/sync_pr_merge_contract');
const { buildNoChangeCanaryEvidence, buildNoChangeEvidence, mergeCampaignNoChangeEvidence } =
  require('../consumer_sync/sync_run_contract');
const { formatDeliveryRecord, replaceDeliveryRecord } = require('../sync_pr_lease_contract');
const retry = require('../github-api-with-retry');

const workflowRef = 'stranske/Workflows/.github/workflows/maint-71-merge-sync-prs.yml@refs/heads/main';
const canaryConfig = path.resolve(__dirname, '../../../config/consumer_sync_canaries.json');
const context = { eventName: 'workflow_dispatch', ref: 'refs/heads/main', runId: 71,
  repo: { owner: 'stranske', repo: 'Workflows' }, payload: { repository: { default_branch: 'main' } } };
const binding = Object.fromEntries(['plan_id', 'source_commit', 'plan_scope', 'scope_base_sha']
  .map(key => [key, SHIPMENT[key]]));
const canaries = SHIPMENT.canaries;
const peers = [...canaries, ...Array.from({ length: 12 }, (_, index) => `stranske/peer-${index}`)];
const registry = [...peers, SHIPMENT.receiver];
const peerResults = peers.map((repo, index) => ({ repo, ...binding,
  consumer_head_sha: `${index + 1}`.padStart(40, '0'), status: 'no_changes' }));
const evidenceArgs = { results: peerResults, planId: binding.plan_id, planScope: binding.plan_scope,
  sourceCommit: binding.source_commit, scopeBaseSha: binding.scope_base_sha };
const canaryEvidence = buildNoChangeCanaryEvidence({ ...evidenceArgs, expectedCanaries: canaries }).evidence;
const peerEvidence = mergeCampaignNoChangeEvidence(canaryEvidence.results,
  buildNoChangeEvidence({ ...evidenceArgs, expectedRepositories: peers }).evidence);
const head = 'b'.repeat(40);
const tree = 'c'.repeat(40);
const guard = '.github/workflows/agents-guard.yml';

function env(t, overrides) {
  const inputs = { REGISTERED_REPOS_INPUT: registry.join(','), REPOS_INPUT: 'all',
    ACTIVE_SYNC_HASH_INPUT: 'candidate', EXPECTED_PLAN_ID_INPUT: binding.plan_id,
    EXPECTED_PLAN_SCOPE_INPUT: binding.plan_scope, EXPECTED_SCOPE_BASE_SHA_INPUT: binding.scope_base_sha,
    EXPECTED_SOURCE_COMMIT_INPUT: binding.source_commit, CLEANUP_BRANCHES_INPUT: 'false',
    PREPARE_ONLY_INPUT: 'true', AUTO_MERGE_INPUT: 'true', DRY_RUN_INPUT: 'false',
    GITHUB_WORKFLOW_REF: workflowRef, OWNER_PR_PAT: 'test-owner-token', TRUSTED_SYNC_ACTORS: 'stranske',
    CONSUMER_SYNC_CANARIES_PATH: canaryConfig, ...overrides };
  for (const [key, value] of Object.entries(inputs)) {
    const prior = process.env[key];
    process.env[key] = value;
    t.after(() => { if (prior === undefined) delete process.env[key]; else process.env[key] = prior; });
  }
}

function harness(t, inputs = {}) {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-guard-shipment-'));
  const cwd = process.cwd();
  process.chdir(temporary);
  t.after(() => { process.chdir(cwd); fs.rmSync(temporary, { recursive: true, force: true }); });
  env(t, inputs);
  t.mock.method(console, 'log', () => {});
  t.mock.method(retry, 'createTokenAwareRetry', async () => null);
  const qualify = t.mock.method(shipment, 'qualifyShipment', async () => ({ canaryEvidence, peerEvidence }));
  const inspected = [];
  const core = { notice() {}, warning() {}, setFailed() {},
    summary: { addRaw() { return this; }, async write() {} } };
  const readReport = () => JSON.parse(fs.readFileSync('artifacts/sync-pr-merge-report.json'));
  const readEvidence = () => JSON.parse(fs.readFileSync('artifacts/sync-canary-evidence.json'));
  return { core, qualify, inspected, readReport, readEvidence };
}

test('ordinary candidate packages three no-change rows and scopes original promotion and retries to LMS', async t => {
  const h = harness(t);
  await run({ core: h.core, context, github: { rest: {} } });
  assert.equal(h.qualify.mock.callCount(), 1);
  assert.deepEqual(h.qualify.mock.calls[0].arguments[0].registry, registry);
  const report = h.readReport(), evidence = h.readEvidence();
  assert.deepEqual(evidence, canaryEvidence);
  assert.deepEqual(report.handoff_records, []);
  assert.deepEqual(report.results.map(row => [row.status, row.pr]),
    Array.from({ length: 3 }, () => ['evidence_recovered', undefined]));
  const dispatches = [];
  const promotionRuns = [];
  const api = { rest: { repos: { getCommit: async () => ({ data: { commit: {
    committer: { date: '2026-12-03T22:00:00Z' },
  } } }) }, actions: { listWorkflowRuns: async () => ({ data: { workflow_runs: promotionRuns } }),
    createWorkflowDispatch: async args => dispatches.push(args) } } };
  const args = { report, evidence, expectedCanaries: canaries, context, core: h.core,
    withRetry: fn => fn(api) };
  assert.equal((await dispatchCanaryPromotion(args)).status, 'dispatched');
  assert.deepEqual(dispatches[0].inputs, { phase: 'promote', delivery_scope: 'auto',
    canary_evidence_json: JSON.stringify(buildCanaryPromotionEvidence(canaryEvidence.results, canaries).evidence),
    cleanup_branches: 'false', dry_run: 'false', force: 'false', repos: SHIPMENT.receiver,
    expected_plan_id: binding.plan_id });
  const nativeRun = { id: 123, event: 'workflow_dispatch', head_branch: 'main', status: 'in_progress',
    display_title: `Maint 68 promote auto repos=${SHIPMENT.receiver} ${binding.plan_id} ${binding.source_commit}` };
  promotionRuns.push(nativeRun);
  assert.equal((await dispatchCanaryPromotion(args)).status, 'waiting');
  Object.assign(nativeRun, { status: 'completed', conclusion: 'success' });
  assert.equal((await dispatchCanaryPromotion(args)).status, 'already-promoted');
  assert.equal(dispatches.length, 1);
});

function receiverDelivery(promotion = buildCanaryPromotionEvidence(canaryEvidence.results, canaries).evidence) {
  const at = new Date(Date.now() - 10 * 60 * 1000).toISOString();
  const record = formatDeliveryRecord({ schema: 'sync-pr-delivery-record/v1', repository: SHIPMENT.receiver,
    ...binding, generation: 'guard-generation', desired_tree_hash: tree,
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    lease_expires_at: '2099-12-04T00:00:00Z', delivery_state: 'staging',
    head_observed_sha: head, head_observed_at: at });
  const metadata = { ...binding, schema: 'workflows-consumer-sync-pr/v1', consumer_repo: SHIPMENT.receiver,
    source_sha: binding.source_commit, sync_phase: 'promote', template_hash: 'guard-generation' };
  const pr = { number: SHIPMENT.previous_pr + 1, title: 'chore: sync workflow templates from Workflows repo',
    body: `<!-- workflows-consumer-sync:v1 ${JSON.stringify(metadata)} -->\n${record}`,
    state: 'open', user: { login: 'stranske' }, created_at: at, updated_at: at, changed_files: 1,
    base: { ref: 'main', sha: SHIPMENT.receiver_base, repo: { full_name: SHIPMENT.receiver } },
    head: { ref: 'sync/workflows-delivery', sha: head, repo: { full_name: SHIPMENT.receiver } } };
  const commit = { sha: head, parents: [{ sha: SHIPMENT.receiver_base }], tree: { sha: tree },
    verification: { verified: true, reason: 'valid' }, message: [
      `Consumer-sync plan ID: ${binding.plan_id}`, `Plan scope: ${binding.plan_scope}`,
      `Scope base SHA: ${binding.scope_base_sha}`, `Source commit: ${binding.source_commit}`,
      `Canary evidence JSON (base64): ${Buffer.from(JSON.stringify(promotion)).toString('base64')}`,
    ].join('\n') };
  return { pr, commit };
}

function receiverApi(h, delivery, files) {
  const { pr, commit } = delivery;
  const list = async ({ owner, repo, state }) => {
    const repository = `${owner}/${repo}`;
    h.inspected.push(repository);
    assert.equal(repository, SHIPMENT.receiver);
    const { changed_files: _fullPullOnly, ...listRow } = pr;
    return { data: state === 'open' ? [listRow] : [] };
  };
  const listFiles = async () => ({ data: files });
  return { paginate: async (method, args) => (await method(args)).data,
    rest: { pulls: { list, listFiles, get: async () => ({ data: pr }) },
      git: { getCommit: async () => ({ data: commit }) } } };
}

test('ordinary campaign verifies fifteen read-only rows and rejects wrong live PR file before lifecycle writes', async t => {
  const h = harness(t, { ACTIVE_SYNC_HASH_INPUT: 'campaign' });
  const github = receiverApi(h, receiverDelivery(), [{ filename: guard, status: 'modified', sha: 'f'.repeat(40) }]);
  await run({ core: h.core, context, github });
  const report = h.readReport();
  const noChange = report.results.filter(row => row.status === 'campaign_no_change_verified');
  assert.deepEqual(noChange.map(row => `${row.owner}/${row.repo}`), peers);
  assert.deepEqual(new Set(h.inspected), new Set([SHIPMENT.receiver]));
  assert.deepEqual(report.handoff_records, []);
  assert.ok(report.results.some(row => row.error === 'lms_guard_shipment_receiver_blob_mismatch'));
  const authorization = buildCampaignCommitAuthorization({ report, expectedRepositories: registry,
    planId: binding.plan_id, sourceCommit: binding.source_commit });
  assert.equal(authorization.authorized, false);
  assert.equal(authorization.rows.length, 15);
  assert.ok(authorization.rows.every(row => row.no_change === true));
  assert.equal(authorization.errors.length, 1);
  assert.match(authorization.errors[0], /learning-management-system/);
});

test('wrong selector or cleanup flag fails before qualification or receiver discovery', async t => {
  for (const overrides of [{ ACTIVE_SYNC_HASH_INPUT: 'delivery' }, { CLEANUP_BRANCHES_INPUT: 'true' }]) {
    await t.test(JSON.stringify(overrides), async subtest => {
      const h = harness(subtest, overrides);
      await assert.rejects(run({ core: h.core, context, github: { rest: {} } }), /lms_guard_shipment_scope_refused/);
      assert.equal(h.qualify.mock.callCount(), 0);
    });
  }
});

test('exact campaign retry fails closed on a moved native projection before any receiver discovery', async t => {
  const h = harness(t, { ACTIVE_SYNC_HASH_INPUT: 'campaign', PREPARE_ONLY_INPUT: 'false' });
  h.qualify.mock.mockImplementation(async () => { throw new Error('lms_guard_shipment_live_projection_changed'); });
  await assert.rejects(run({ core: h.core, context, github: { rest: {} } }), /lms_guard_shipment_live_projection_changed/);
  assert.equal(h.qualify.mock.callCount(), 1);
});

test('ordinary unscoped, cleanup and delivery selectors preserve the signed shipment despite PR body edits', async t => {
  for (const [selector, cleanup] of [['', 'false'], ['', 'true'], ['delivery', 'false']]) {
    await t.test(`selector=${selector || 'unscoped'} cleanup=${cleanup}`, async subtest => {
      const h = harness(subtest, {
        ACTIVE_SYNC_HASH_INPUT: selector, CLEANUP_BRANCHES_INPUT: cleanup,
        PREPARE_ONLY_INPUT: 'false', EXPECTED_PLAN_ID_INPUT: '', EXPECTED_SOURCE_COMMIT_INPUT: '',
        REPOS_INPUT: SHIPMENT.receiver,
      });
      const delivery = receiverDelivery();
      delivery.pr.body = delivery.pr.body.replaceAll(binding.plan_id, `sha256:${'a'.repeat(64)}`);
      const github = receiverApi(h, delivery, []);
      github.rest.repos = { listBranches: async () => ({ data: [] }) };
      github.rest.search = { issuesAndPullRequests: async () => ({ data: { total_count: 0, items: [] } }) };
      github.graphql = async () => ({ repository: { pullRequests: { nodes: [], pageInfo: { hasNextPage: false } } } });
      await run({ core: h.core, context, github });
      assert.equal(h.qualify.mock.callCount(), 0);
      const report = h.readReport();
      assert.deepEqual(report.handoff_records, []);
      assert.ok(report.results.some(row => row.delivery_reason === 'lms_guard_shipment_requires_bound_campaign'));
    });
  }
});

test('ordinary campaign prepares a verified sealed LMS payload and refuses late base drift', async t => {
  for (const moved of [false, true]) {
    await t.test(moved ? 'late main move' : 'current main and signed payload', async subtest => {
      const h = harness(subtest, { ACTIVE_SYNC_HASH_INPUT: 'campaign', DRY_RUN_INPUT: 'true' });
      const delivery = receiverDelivery();
      delivery.pr.body = replaceDeliveryRecord(delivery.pr.body, { delivery_state: 'sealed',
        sealed_head_sha: head, sealed_at: delivery.pr.created_at, review_started_at: delivery.pr.created_at });
      const github = receiverApi(h, delivery, [{ filename: guard, status: 'modified', sha: SHIPMENT.receiver_blob }]);
      github.rest.repos = {
        getCombinedStatusForRef: async ({ ref }) => {
          assert.equal(ref, head);
          return { data: { statuses: [
            { context: 'Gate / gate', state: 'success', created_at: '2026-12-03T23:10:00Z' },
            { context: 'Gate / gate', state: 'failure', created_at: '2026-12-03T23:00:00Z' },
          ] } };
        },
        getBranchProtection: async () => ({ data: { required_status_checks: { contexts: ['Gate / gate'] } } }),
        getContent: async () => { throw Object.assign(new Error('no declaration'), { status: 404 }); },
      };
      github.rest.checks = { listForRef: async ({ ref }) => {
        assert.equal(ref, head);
        return { data: [] };
      } };
      const reviewThreads = { nodes: [], pageInfo: { hasNextPage: false } };
      github.rest.git.getRef = async ({ ref }) => {
        assert.equal(ref, 'heads/main');
        return { data: { object: { sha: moved ? 'a'.repeat(40) : SHIPMENT.receiver_base } } };
      };
      github.graphql = async (_query, variables) => {
        const { pr } = delivery;
        assert.equal(variables.number, pr.number);
        return { repository: {
          object: { signature: { isValid: true, state: 'VALID', wasSignedByGitHub: true } },
          pullRequest: { state: 'OPEN', headRefOid: head, body: pr.body, reviewThreads,
            createdAt: pr.created_at, updatedAt: pr.updated_at },
        } };
      };
      await run({ core: h.core, context, github });
      const report = h.readReport();
      const receiver = report.results.find(row => row.repo === 'learning-management-system');
      if (moved) {
        assert.equal(receiver.gate_reason, 'lms_guard_shipment_receiver_base_changed');
      } else {
        assert.equal(receiver.status, 'campaign_prepared', JSON.stringify(receiver));
      }
      const authorization = buildCampaignCommitAuthorization({ report, expectedRepositories: registry,
        planId: binding.plan_id, sourceCommit: binding.source_commit });
      assert.equal(authorization.authorized, !moved);
      assert.equal(authorization.rows.length, moved ? 15 : 16);
    });
  }
});

test('after a merge, campaign recovery checks the sealed signed head and live LMS tree without writes', async t => {
  for (const change of ['none', 'different seal', 'other merge tree', 'unrelated main']) {
    await t.test(change, async subtest => {
      const h = harness(subtest, { ACTIVE_SYNC_HASH_INPUT: 'campaign' });
      const merged = 'd'.repeat(40);
      const current = change === 'unrelated main' ? 'e'.repeat(40) : merged;
      h.qualify.mock.mockImplementation(async () => ({ canaryEvidence, peerEvidence, installedHead: current }));
      const delivery = receiverDelivery();
      const pr = delivery.pr;
      Object.assign(pr, { state: 'closed', merged: true, merged_at: new Date().toISOString(), merge_commit_sha: merged });
      pr.body = replaceDeliveryRecord(pr.body, { delivery_state: 'sealed', sealed_at: pr.created_at,
        review_started_at: pr.created_at, sealed_head_sha: change === 'different seal' ? merged : head });
      const github = receiverApi(h, delivery, [{ filename: guard, status: 'modified', sha: SHIPMENT.receiver_blob }]);
      github.rest.pulls.list = async ({ state, head: filter }) => ({
        data: state === 'closed' && filter === 'stranske:sync/workflows-delivery' ? [pr] : [],
      });
      github.rest.git.getCommit = async ({ commit_sha }) => ({ data: commit_sha === head ? delivery.commit :
        { sha: merged, tree: { sha: change === 'other merge tree' ? current : tree } } });
      github.rest.git.getRef = async () => ({ data: { object: { sha: current } } });
      github.rest.repos = { compareCommitsWithBasehead: async () => ({ data: { status: 'diverged' } }) };
      github.graphql = async () => ({ repository: { object:
        { signature: { isValid: true, state: 'VALID', wasSignedByGitHub: true } } } });
      await run({ core: h.core, context, github });
      const row = h.readReport().results.find(value => value.repo === 'learning-management-system');
      if (change === 'none') {
        assert.equal(row?.evidence_source, 'campaign-prepare-recovery', JSON.stringify(row));
        assert.equal(row.head_sha, head);
      } else {
        assert.equal(row?.status, 'error', JSON.stringify(row));
      }
    });
  }
});

test('the completed LMS Guard plan cannot be re-entered through an ordinary candidate or campaign', async t => {
  const complete = 'sha256:856033459e0c2b6136d7438721e8a489707de3fe35fd2ef6ea528e76403cb104';
  for (const selector of ['candidate', 'campaign']) {
    await t.test(selector, async subtest => {
      const h = harness(subtest, { ACTIVE_SYNC_HASH_INPUT: selector, EXPECTED_PLAN_ID_INPUT: complete });
      await assert.rejects(run({ core: h.core, context, github: { rest: {} } }), /completed in signed LMS #895/);
      assert.equal(h.qualify.mock.callCount(), 0);
    });
  }
});
