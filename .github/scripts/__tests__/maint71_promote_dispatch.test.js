'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const {
  buildCanaryPromotionEvidence, dispatchCanaryPromotion, dispatchDeliveryRefresh,
  canaryRefreshDecision, dispatchCanaryRefresh, readCanaryRefreshState,
  CANARY_REFRESH_DEBOUNCE_MS,
  sealedPromotionHealth, reportSealedPromotionHealth, publishPromotionHealthCheck,
  readConsumerActionsPermission,
} = require('../consumer_sync/maint71_merge_sync_prs');
const { deliveryRefreshDecision, candidateRefreshDecision } = require('../consumer_sync/sync_pr_merge_contract');
const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
const expectedCanaries = require('../../../config/consumer_sync_canaries.json').canaries.map((row) => row.repo);
const planId = `sha256:${'a'.repeat(64)}`;
const sourceCommit = 'b'.repeat(40);
const now = Date.parse('2026-10-16T12:00:00Z');
const context = { repo: { owner: 'stranske', repo: 'Workflows' },
  payload: { repository: { default_branch: 'main' } } };

function fixture(status = 'campaign_prepared') {
  const rows = expectedCanaries.map((repo, index) => ({
    repo, plan_id: planId, plan_scope: 'full', scope_base_sha: '',
    source_commit: sourceCommit, head_sha: String(index + 1).repeat(40), pr: index + 1,
    evidence_source: status === 'merged' ? 'merged-candidate-recovery' : 'open-candidate',
    required_check_state: 'success', active_review_thread_count: 0,
  }));
  return { evidence: { results: rows }, expectedCanaries,
    report: { inputs: { sync_hash: 'candidate', auto_merge: true, dry_run: false },
      results: rows.map((row) => ({
        owner: row.repo.split('/')[0], repo: row.repo.split('/')[1],
        branch: 'sync/workflows-candidate', status, pr: row.pr,
        plan_id: row.plan_id, source_commit: row.source_commit, head_sha: row.head_sha,
      })) } };
}

function harness(runs = []) {
  const dispatched = [], summaries = [], reads = [];
  const client = { rest: {
    repos: { getCommit: async () => ({ data: { commit: { committer: { date: '2026-10-01T00:00:00Z' } } } }) },
    actions: {
      listWorkflowRuns: async (params) => {
        reads.push(params);
        return { data: { workflow_runs: typeof runs === 'function' ? runs(params) : runs } };
      },
      createWorkflowDispatch: async (params) => { dispatched.push(params); },
    },
  } };
  const core = { notice() {}, setOutput() {},
    summary: { addRaw(text) { summaries.push(text); return this; }, async write() {} } };
  return { dispatched, summaries, reads, client, context, core,
    withRetry: async (fn) => fn(client) };
}

function promotionRun(overrides = {}) {
  return { id: 10, event: 'workflow_dispatch', head_branch: 'main',
    display_title: `Maint 68 promote auto ${planId} ${sourceCommit}`,
    status: 'completed', conclusion: 'success', html_url: 'https://example.test/run/10', ...overrides };
}

function candidate(sealedAt = '2026-10-14T11:00:00Z', repo = expectedCanaries[0]) {
  return { number: 1, state: 'open', user: { login: 'stranske-automation-bot' },
    head: { ref: 'sync/workflows-candidate', sha: 'c'.repeat(40) },
    body: formatDeliveryRecord({
      schema: 'sync-pr-delivery-record/v1', repository: repo,
      durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
      plan_id: planId, source_commit: sourceCommit, generation: 'gen', desired_tree_hash: 'tree',
      lease_expires_at: '2026-11-01T00:00:00Z', delivery_state: 'sealed',
      sealed_at: sealedAt, sealed_head_sha: 'c'.repeat(40), review_started_at: sealedAt,
    }) };
}

for (const status of ['merged', 'campaign_prepared', 'evidence_recovered']) {
  test(`all canaries ${status} dispatch correct plan-bound evidence`, async () => {
    const args = fixture(status), api = harness();
    const built = buildCanaryPromotionEvidence(args.evidence.results, expectedCanaries);
    assert.equal(built.ok, true, built.errors.join(', '));
    // This assertion must name the missing key in the required mutation proof.
    for (const row of built.evidence.results) assert.equal(row.plan_id, planId, 'missing key: plan_id');
    assert.equal((await dispatchCanaryPromotion({ ...args, ...api })).status, 'dispatched');
    assert.equal(api.dispatched.length, 1);
    assert.deepEqual(api.dispatched[0], {
      owner: 'stranske', repo: 'Workflows', workflow_id: 'maint-68-sync-consumer-repos.yml', ref: 'main',
      inputs: { phase: 'promote', delivery_scope: 'auto', dry_run: 'false', force: 'false',
        cleanup_branches: 'true',
        canary_evidence_json: JSON.stringify(built.evidence) },
    });
    assert.match(api.summaries.join(''), /dispatched.*completion awaits a successful Maint 68 run/);
    assert.equal(api.reads[0].created, '>=2026-10-01T00:00:00Z');
  });
}

test('one canary missing holds dispatch and records why', async () => {
  const args = fixture(), api = harness();
  args.evidence.results.pop();
  const result = await dispatchCanaryPromotion({ ...args, ...api });
  assert.equal(result.status, 'held');
  assert.match(result.errors.join(','), /missing_canary_evidence/);
  assert.equal(api.dispatched.length, 0);
  assert.equal(api.reads.length, 0);
});

test('every row must carry plan_id and the same immutable source', async () => {
  for (const change of [
    (rows) => { delete rows[1].plan_id; },
    (rows) => { rows[1].plan_id = 'other'; },
    (rows) => { delete rows[1].source_commit; },
    (rows) => { rows[1].source_commit = 'd'.repeat(40); },
    (rows) => { rows[1].required_check_state = 'failure'; },
    (rows) => { rows[1].active_review_thread_count = 1; },
    (rows) => { rows.push(rows[0]); },
  ]) {
    const args = fixture(), api = harness();
    change(args.evidence.results);
    assert.equal((await dispatchCanaryPromotion({ ...args, ...api })).status, 'held');
    assert.equal(api.dispatched.length, 0);
  }
});

for (const invalidPlanId of [42, true, ['plan'], { plan: 'plan' }]) {
  test(`non-string plan_id ${JSON.stringify(invalidPlanId)} holds dispatch before API calls`, async () => {
    const args = fixture(), api = harness();
    for (const row of args.evidence.results) row.plan_id = invalidPlanId;
    const built = buildCanaryPromotionEvidence(args.evidence.results, expectedCanaries);
    assert.equal(built.ok, false, 'plan_id must be a string as required by the Maint 68 jq filter');
    for (const repo of expectedCanaries) {
      assert.ok(built.errors.includes(`invalid_plan_id:${repo}`));
    }
    const result = await dispatchCanaryPromotion({ ...args, ...api });
    assert.equal(result.status, 'held');
    assert.match(result.errors.join(','), /invalid_plan_id/);
    assert.equal(api.dispatched.length, 0);
    assert.equal(api.reads.length, 0);
  });
}

test('unprepared, changed merged identity, and disabled mutation cannot dispatch', async () => {
  for (const change of [
    (args) => { args.report.results[0].status = 'checks_pending'; },
    (args) => { args.report.results[0].status = 'merged'; args.report.results[0].head_sha = 'changed'; },
    (args) => { args.report.inputs.dry_run = true; },
    (args) => { args.report.inputs.auto_merge = false; },
  ]) {
    const args = fixture(), api = harness();
    change(args);
    assert.equal((await dispatchCanaryPromotion({ ...args, ...api })).status, 'held');
    assert.equal(api.dispatched.length, 0);
  }
});

for (const [run, status] of [
  [promotionRun(), 'already-promoted'],
  [promotionRun({ display_title: `${promotionRun().display_title} ` }), 'already-promoted'],
  [promotionRun({ status: 'queued', conclusion: null }), 'waiting'],
  [promotionRun({ status: 'waiting', conclusion: null }), 'waiting'],
  [promotionRun({ conclusion: 'failure' }), 'dispatched'],
  [promotionRun({ display_title: `Maint 68 promote auto other ${sourceCommit}` }), 'dispatched'],
  [promotionRun({ head_branch: 'untrusted-branch' }), 'dispatched'],
]) {
  test(`promotion ${run.status}/${run.conclusion}/${run.head_branch}/${run.display_title} -> ${status}`, async () => {
    const api = harness([run]);
    assert.equal((await dispatchCanaryPromotion({ ...fixture(), ...api })).status, status);
    assert.equal(api.dispatched.length, status === 'dispatched' ? 1 : 0);
    assert.ok(api.summaries.length);
  });
}

test('dispatch API failure propagates; no false success summary', async () => {
  const api = harness();
  api.client.rest.actions.createWorkflowDispatch = async () => { throw new Error('dispatch denied'); };
  await assert.rejects(dispatchCanaryPromotion({ ...fixture(), ...api }), /dispatch denied/);
  assert.equal(api.summaries.length, 0);
});

test('workflow-run history is paginated and fails closed at GitHub search cap', async () => {
  const other = promotionRun({ conclusion: 'failure' });
  const api = harness(({ page }) => page === 1 ? Array(100).fill(other) : [promotionRun()]);
  assert.equal((await dispatchCanaryPromotion({ ...fixture(), ...api })).status, 'already-promoted');
  assert.equal(api.reads.length, 2);
  const truncated = harness(() => Array(100).fill(other));
  await assert.rejects(dispatchCanaryPromotion({ ...fixture(), ...truncated }), /history_truncated/);
  assert.equal(truncated.dispatched.length, 0);
});

test('snapshot expected jq keys and run the actual Maint 68 evidence parser', () => {
  const built = buildCanaryPromotionEvidence(fixture().evidence.results, expectedCanaries);
  assert.deepEqual(Object.keys(built.evidence.results[0]).sort(), [
    'active_review_thread_count', 'evidence_source', 'head_sha', 'plan_id', 'plan_scope',
    'pr', 'repo', 'required_check_state', 'scope_base_sha', 'source_commit',
  ]);
  const workflow = fs.readFileSync('.github/workflows/maint-68-sync-consumer-repos.yml', 'utf8');
  const shell = workflow.split('      - name: Resolve immutable plan scope')[1]
    .split('        run: |\n')[1].split('\n      - name: Checkout')[0]
    .split('\n').map((line) => line.slice(10)).join('\n');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-jq-'));
  try {
    const parse = (evidence) => spawnSync('bash', ['-c', shell], { encoding: 'utf8', env: {
      ...process.env, REQUESTED_SCOPE: 'auto', INPUT_BASE_SHA: '', INPUT_HEAD_SHA: '',
      REQUESTED_PHASE: 'promote', CANARY_EVIDENCE_JSON: JSON.stringify(evidence),
      GITHUB_OUTPUT: path.join(dir, 'output'), GITHUB_SHA: 'e'.repeat(40),
    } });
    for (const evidence of [built.evidence, built.evidence.results]) {
      const result = parse(evidence);
      assert.equal(result.status, 0, result.stderr + result.stdout);
      assert.match(result.stdout, /Plan scope: full/);
      assert.match(result.stdout, new RegExp(`Source commit: ${sourceCommit}`));
    }
    const delta = structuredClone(built.evidence);
    for (const row of delta.results) { row.plan_scope = 'source-delta'; row.scope_base_sha = 'f'.repeat(40); }
    const result = parse(delta);
    assert.equal(result.status, 0, result.stderr + result.stdout);
    assert.match(result.stdout, /Plan scope: source-delta/);
    const missing = structuredClone(built.evidence);
    delete missing.results[1].plan_id;
    assert.notEqual(parse(missing).status, 0, 'jq must reject missing key: plan_id');
    for (const invalidPlanId of [42, true, ['plan'], { plan: 'plan' }]) {
      const invalid = structuredClone(built.evidence);
      for (const row of invalid.results) row.plan_id = invalidPlanId;
      const rejected = parse(invalid);
      assert.notEqual(rejected.status, 0, 'jq must reject non-string plan_id');
      assert.match(rejected.stdout + rejected.stderr, /Promotion evidence missing or mixed plan_id/);
    }
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});

test('health deduplicates a plan and fails only beyond 48 h; successful exact promotion clears it', () => {
  const candidates = expectedCanaries.map((repo) => candidate('2026-10-14T11:00:00Z', repo));
  const health = sealedPromotionHealth({ candidates, now });
  assert.equal(health.overdue, true);
  assert.equal(health.line, 'plans sealed awaiting promotion: 1, oldest: 49.0 h');
  assert.equal(sealedPromotionHealth({ candidates, now: now - 3600000 }).overdue, false);
  for (const run of [promotionRun({ conclusion: 'failure' }), promotionRun({ status: 'in_progress' }),
    promotionRun({ display_title: `Maint 68 promote auto ${planId} ${'e'.repeat(40)}` })]) {
    assert.equal(sealedPromotionHealth({ candidates, runs: [run], now }).overdue, true);
  }
  assert.equal(sealedPromotionHealth({ candidates, runs: [promotionRun()], now }).line,
    'plans sealed awaiting promotion: 0, oldest: n/a');
});

test('health observes current trusted candidates, ignores superseded and untrusted attempts', async () => {
  const api = harness([promotionRun()]), calls = [];
  api.client.rest.pulls = { list: async (params) => {
    calls.push(params);
    return { data: [candidate('2026-10-14T11:00:00Z', `${params.owner}/${params.repo}`),
      { ...candidate(), state: 'closed', merged_at: null },
      { ...candidate(), user: { login: 'untrusted' } }] };
  } };
  const health = await reportSealedPromotionHealth({ ...api, expectedCanaries, now });
  assert.equal(health.pending.length, 0);
  assert.equal(calls.length, expectedCanaries.length);
  assert.match(api.summaries.join(''), /plans sealed awaiting promotion: 0/);
});

test('merged canaries clear health only after their exact promotion completes successfully', async () => {
  const api = harness(), checks = [];
  let runs = [];
  api.client.rest.actions.listWorkflowRuns = async (params) => {
    api.reads.push(params);
    return { data: { workflow_runs: runs } };
  };
  api.client.rest.pulls = { list: async ({ owner, repo }) => ({ data: [{
    ...candidate('2026-10-14T11:00:00Z', `${owner}/${repo}`),
    state: 'closed', merged_at: '2026-10-15T12:00:00Z',
  }] }) };
  api.client.rest.checks = { create: async (params) => { checks.push(params); } };
  const runContext = { ...context, sha: sourceCommit, runId: 123, runAttempt: 1 };

  for (const [history, cleared] of [
    [[], false],
    [[promotionRun({ status: 'queued', conclusion: null })], false],
    [[promotionRun({ conclusion: 'failure' })], false],
    [[promotionRun({ display_title: `Maint 68 promote auto ${planId} ${'d'.repeat(40)}` })], false],
    [[promotionRun({ head_branch: 'unmerged-source' })], false],
    [[promotionRun()], true],
  ]) {
    runs = history;
    api.summaries.length = 0;
    const health = await reportSealedPromotionHealth({
      ...api, context: runContext, expectedCanaries, now,
    });
    await publishPromotionHealthCheck({ github: api.client, context: runContext, health });
    assert.equal(health.pending.length, cleared ? 0 : 1);
    assert.equal(health.overdue, !cleared);
    assert.equal(api.summaries.join(''), cleared
      ? 'plans sealed awaiting promotion: 0, oldest: n/a\n\n'
      : `plans sealed awaiting promotion: 1, oldest: 49.0 h\n- ${planId} @ ${sourceCommit}; sealed 2026-10-14T11:00:00.000Z\n`);
    assert.equal(checks.at(-1).conclusion, cleared ? 'success' : 'failure');
    assert.equal(checks.at(-1).output.summary, health.line);
  }
});

test('merged canary recovery reads later history pages before reporting zero pending', async () => {
  const api = harness([promotionRun()]), calls = [];
  api.client.rest.pulls = { list: async (params) => {
    calls.push(params);
    const pr = candidate('2026-10-14T11:00:00Z', `${params.owner}/${params.repo}`);
    return { data: params.page === 1
      ? Array.from({ length: 100 }, (_, index) => ({
        ...pr, number: index + 2, state: 'closed', merged_at: null,
      }))
      : [{ ...pr, state: 'closed', merged_at: '2026-10-15T12:00:00Z' }] };
  } };
  const health = await reportSealedPromotionHealth({ ...api, expectedCanaries, now });
  assert.equal(calls.length, expectedCanaries.length * 2);
  assert.deepEqual(calls.map(({ page }) => page), expectedCanaries.flatMap(() => [1, 2]));
  assert.equal(api.reads.length, 1, 'merged canaries must trigger an exact promotion history read');
  assert.equal(health.pending.length, 0);
  assert.equal(health.overdue, false);
  assert.match(api.summaries.join(''), /plans sealed awaiting promotion: 0/);
});

test('health API failures cannot produce a measured zero', async () => {
  const api = harness();
  api.client.rest.pulls = { list: async () => { throw new Error('read denied'); } };
  await assert.rejects(reportSealedPromotionHealth({ ...api, expectedCanaries, now }), /read denied/);
  assert.equal(api.summaries.length, 0);
});

test('health-71 fails independently so an overdue recovery promotion can succeed', async () => {
  const checks = [];
  const github = { rest: { checks: { create: async (params) => { checks.push(params); } } } };
  const runContext = { ...context, sha: sourceCommit, runId: 123, runAttempt: 1 };
  for (const [health, conclusion] of [
    [{ overdue: false, line: 'plans sealed awaiting promotion: 0, oldest: n/a' }, 'success'],
    [{ overdue: true, line: 'plans sealed awaiting promotion: 1, oldest: 49.0 h' }, 'failure'],
    [{ state: 'unknown', line: 'plans sealed awaiting promotion: UNKNOWN' }, 'failure'],
    [undefined, 'failure'],
  ]) {
    // A failed check is a returned API result, not an exception or setFailed on
    // the promotion job: the recovery run can therefore earn its success receipt.
    await publishPromotionHealthCheck({ github, context: runContext, health });
    assert.equal(checks.at(-1).conclusion, conclusion);
    assert.equal(checks.at(-1).name, 'health-71');
    assert.equal(checks.at(-1).head_sha, sourceCommit);
    assert.equal(checks.at(-1).status, 'completed');
  }
  const workflow = fs.readFileSync('.github/workflows/maint-68-sync-consumer-repos.yml', 'utf8');
  const summaryJob = workflow.split('  summary:\n')[1].split('  continue-delivery:\n')[0];
  assert.match(summaryJob, /checks: write/);
  assert.match(summaryJob, /github-token: \$\{\{ github.token \}\}/);
  assert.match(summaryJob, /await publishPromotionHealthCheck\(\{ github, context, health, withRetry: writeWithRetry \}\)/);
  assert.match(summaryJob, /if \(isRateLimitError\(error\) && !isSecondaryRateLimitError\(error\)\)/);
  assert.match(summaryJob, /core\.warning\(`health-71 check not written due to API rate limit/);
  assert.match(summaryJob, /health-71 check was not written due to API rate limit/);
  assert.match(summaryJob, /Health status: \${health\.line}/);
});

test('live-verified no-change canary evidence remains eligible without a PR', async () => {
  const args = fixture(), api = harness();
  args.evidence.results[0].evidence_source = 'no-change-canary';
  delete args.evidence.results[0].pr;
  args.report.results[0].status = 'evidence_recovered';
  delete args.report.results[0].pr;
  assert.equal((await dispatchCanaryPromotion({ ...args, ...api })).status, 'dispatched');
  assert.equal(JSON.parse(api.dispatched[0].inputs.canary_evidence_json).results[0].evidence_source,
    'no-change-canary');
});

test('source-delta dispatch preserves the exact range in every evidence row', async () => {
  const args = fixture(), api = harness();
  for (const row of args.evidence.results) {
    row.plan_scope = 'source-delta';
    row.scope_base_sha = 'f'.repeat(40);
  }
  assert.equal((await dispatchCanaryPromotion({ ...args, ...api })).status, 'dispatched');
  const dispatched = JSON.parse(api.dispatched[0].inputs.canary_evidence_json);
  for (const row of dispatched.results) {
    assert.equal(row.plan_scope, 'source-delta');
    assert.equal(row.scope_base_sha, 'f'.repeat(40));
    assert.equal(row.source_commit, sourceCommit);
  }
});


test('an unrelated active or failed promotion cannot block this plan', async () => {
  for (const status of ['queued', 'in_progress', 'completed']) {
    const api = harness([promotionRun({ status, conclusion: 'failure',
      display_title: `Maint 68 promote auto plan-A ${sourceCommit}` })]);
    assert.equal((await dispatchCanaryPromotion({ ...fixture(), ...api })).status, 'dispatched');
    assert.equal(api.dispatched.length, 1);
  }
});

test('initial dispatch plus two redispatches exhausts only that plan and reports health', async () => {
  for (const count of [0, 1, 2, 3, 4]) {
    const runs = Array.from({ length: count }, (_, i) => promotionRun({
      id: i + 1, conclusion: i % 2 ? 'cancelled' : 'failure',
    }));
    const api = harness(runs);
    const expected = count < 3 ? 'dispatched' : 'retry-exhausted';
    assert.equal((await dispatchCanaryPromotion({ ...fixture(), ...api })).status, expected);
    assert.equal(api.dispatched.length, count < 3 ? 1 : 0);
    const health = sealedPromotionHealth({ candidates: [candidate()], runs, now });
    assert.equal(health.retry_exhausted.length, count < 3 ? 0 : 1);
    if (count >= 3) {
      assert.match(health.line, /promotion retry exhausted: sha256:a+.*maximum 2 redispatches/);
      assert.equal(health.overdue, true);
      const other = harness(runs.map((run) => ({ ...run,
        display_title: `Maint 68 promote auto plan-A ${sourceCommit}` })));
      assert.equal((await dispatchCanaryPromotion({ ...fixture(), ...other })).status, 'dispatched');
    }
  }
});

test('fresh prepared evidence dispatches after an unauthorized pre-merge snapshot', async () => {
  const args = fixture(), api = harness();
  args.report.inputs.candidate_evidence_authorized = false;
  assert.equal((await dispatchCanaryPromotion({ ...args, ...api })).status, 'dispatched');
  const workflow = fs.readFileSync('.github/workflows/maint-71-merge-sync-prs.yml', 'utf8');
  const promotion = workflow.split('      - name: Promote complete exact-plan canary evidence')[1];
  assert.doesNotMatch(promotion, /steps\.candidate_evidence_validation/);
  assert.match(promotion, /steps\.merge_artifact\.outcome == 'success'/);
});

test('prepared report must match the fresh evidence identity', async () => {
  for (const field of ['plan_id', 'source_commit', 'head_sha', 'pr']) {
    const args = fixture(), api = harness();
    args.report.results[0][field] = 'stale';
    assert.equal((await dispatchCanaryPromotion({ ...args, ...api })).status, 'held');
    assert.equal(api.dispatched.length, 0);
  }
});

test('malformed candidate history fails closed instead of reporting measured health', async () => {
  for (const data of [null, {}, { length: 0 }]) {
    const api = harness();
    api.client.rest.pulls = { list: async () => ({ data }) };
    await assert.rejects(reportSealedPromotionHealth({ ...api, expectedCanaries, now }),
      /sealed_candidate_history_unreadable/);
    assert.equal(api.summaries.length, 0);
  }
});


test('resealing cannot hide the exhausted promotion history', async () => {
  const api = harness(Array.from({ length: 3 }, (_, id) => promotionRun({ id, conclusion: 'failure' })));
  api.client.rest.pulls = { list: async (params) => ({
    data: [candidate('2026-10-16T11:59:00Z', `${params.owner}/${params.repo}`)],
  }) };
  const health = await reportSealedPromotionHealth({ ...api, expectedCanaries, now });
  assert.equal(api.reads[0].created, '>=2026-10-01T00:00:00.000Z');
  assert.equal(health.retry_exhausted.length, 1);
  assert.equal(health.overdue, true);
});


test('fully drained promotion prints measured zero, empty evidence is unmeasurable', async () => {
  const drained = harness([promotionRun()]);
  assert.equal((await dispatchCanaryPromotion({ ...fixture(), ...drained })).status, 'already-promoted');
  assert.match(drained.summaries.join(''), /promote: drained; canaries green 3\/3; drainable 0/);
  const unknown = harness();
  await dispatchCanaryPromotion({ ...fixture(), ...unknown, evidence: { results: [] } });
  assert.match(unknown.summaries.join(''), /drainable UNKNOWN \(unmeasurable\)/);
  assert.equal(unknown.dispatched.length, 0);
});

test('delivery refresh shares active-writer scan, exact-plan debounce and fails closed', async () => {
  for (const mode of ['active', 'recent-success', 'recent-failure', 'expired', 'truncated']) {
    const api = harness();
    api.client.rest.repos.getCommit = async () => ({ data: { sha: sourceCommit,
      commit: { committer: { date: '2026-10-01T00:00:00Z' } } } });
    api.client.rest.repos.getContent = async () => ({ data: { content: Buffer.from(JSON.stringify({
      canaries: expectedCanaries.map((repo) => ({ repo })),
    })).toString('base64') } });
    api.client.rest.actions.listWorkflowRuns = async (params) => {
      api.reads.push(params);
      const run = promotionRun({ created_at: new Date(now - (mode === 'expired'
        ? CANARY_REFRESH_DEBOUNCE_MS + 1 : 1000)).toISOString(),
        ...(mode === 'recent-failure' ? { conclusion: 'failure' } : {}) });
      return { data: { workflow_runs: params.status
        ? mode === 'active' && params.status === 'queued' ? [{ ...run, status: 'queued' }] : []
        : params.head_sha ? [] : mode === 'truncated' ? Array(100).fill(run) : [run] } };
    };
    const args = { ...api, expectedCanaries, now, decision: {
      plan_id: planId, evidence: fixture().evidence,
    } };
    if (mode === 'truncated') await assert.rejects(dispatchDeliveryRefresh(args), /history_truncated/);
    else assert.equal((await dispatchDeliveryRefresh(args)).dispatched, mode === 'expired', mode);
    assert.equal(api.dispatched.length, mode === 'expired' ? 1 : 0);
  }
});

test('two stale delivery bases bypass full debounce and keep the exact named scope', async () => {
  const named = ['stranske/Inv-Man-Intake', 'stranske/Pension-Data'];
  const allDelivery = [...named, 'stranske/Template'];
  const recent = promotionRun({ updated_at: new Date(now - 1000).toISOString() });
  const scoped = promotionRun({ id: 11, updated_at: recent.updated_at,
    display_title: `Maint 68 promote auto repos=${named.join(',')} ${planId} ${sourceCommit}  ` });
  const queued = { ...scoped, status: 'queued', conclusion: null };
  const { evidence } = fixture();
  const decision = { plan_id: planId, evidence, repositories: named,
    registeredRepositories: [...expectedCanaries, ...allDelivery], priorNoChangeEvidence: '{"results":[]}' };
  const execute = async (history, request = decision) => {
    const api = harness(({ status }) => status ? [] : history);
    api.client.rest.repos.getCommit = async () => ({ data: { sha: sourceCommit,
      commit: { committer: { date: '2026-10-01T00:00:00Z' } } } });
    api.client.rest.repos.getContent = async () => ({ data: { content: Buffer.from(JSON.stringify({
      canaries: expectedCanaries.map((repo) => ({ repo })),
    })).toString('base64') } });
    const notices = [];
    api.core.notice = (message) => notices.push(message);
    await dispatchDeliveryRefresh({ ...api, expectedCanaries, now, decision: request, cleanupBranches: false });
    return { dispatched: api.dispatched, notices };
  };
  const namedResult = await execute([recent]);
  assert.equal(namedResult.dispatched.length, 1, 'two named stale base refreshes dispatch immediately');
  assert.deepEqual(namedResult.dispatched[0].inputs, {
    phase: 'promote', canary_evidence_json: JSON.stringify(evidence), delivery_scope: 'auto',
    dry_run: 'false', force: 'false', cleanup_branches: 'false', repos: named.join(','),
    prior_campaign_no_change_evidence_json: decision.priorNoChangeEvidence,
  });
  assert.equal((await execute([queued, recent])).dispatched.length, 0, 'a queued writer omitted from status scans still prevents a duplicate');
  const fullDecision = { ...decision, repositories: allDelivery };
  const held = await execute([scoped, { ...recent, display_title: `${recent.display_title}  ` }], fullDecision);
  assert.equal(held.dispatched.length, 0);
  assert.match(held.notices.join(' '), /held 3; exact-plan promote 10; debounce_remaining_ms=21599000/);
  const full = await execute([scoped], fullDecision);
  assert.equal(full.dispatched.length, 1, 'scoped history cannot consume the full-plan debounce');
  assert.equal(full.dispatched[0].inputs.repos, undefined);
  const twoTargetFull = { ...decision, registeredRepositories: [...expectedCanaries, ...named] };
  assert.equal((await execute([recent], twoTargetFull)).dispatched.length, 0,
    'two targets still use the full-plan debounce if they are the entire delivery fleet');
  assert.deepEqual((await execute([scoped], twoTargetFull)).dispatched[0].inputs,
    full.dispatched[0].inputs, 'full promotions omit the named refresh inputs regardless of fleet size');
  await assert.rejects(execute([recent], { ...decision, repositories: [...named, 'stranske/unknown'] }),
    /delivery_refresh_requires_registered_delivery_repositories/);
});

test('delivery refresh reads every native writer state before considering another plan', async () => {
  const statuses = ['queued', 'in_progress', 'waiting', 'pending', 'requested'];
  for (const status of statuses) {
    const api = harness();
    const writer = promotionRun({
      status, conclusion: null, head_sha: 'e'.repeat(40),
      display_title: `Maint 68 promote auto sha256:${'f'.repeat(64)} ${'e'.repeat(40)}`,
      created_at: new Date(now - CANARY_REFRESH_DEBOUNCE_MS - 1).toISOString(),
    });
    const original = structuredClone(writer);
    api.client.rest.repos.getCommit = async () => ({ data: { sha: sourceCommit } });
    api.client.rest.repos.getContent = async () => ({ data: {
      content: Buffer.from(JSON.stringify({
        canaries: expectedCanaries.map((repo) => ({ repo })),
      })).toString('base64'),
    } });
    api.client.rest.actions.listWorkflowRuns = async (params) => {
      api.reads.push(params);
      assert.ok(statuses.includes(params.status), 'must hold before reading promotion history');
      assert.equal(params.workflow_id, 'maint-68-sync-consumer-repos.yml');
      assert.equal(params.head_sha, undefined, 'old-source writers must remain visible');
      return { data: { workflow_runs: params.status === status ? [writer] : [] } };
    };

    const result = await dispatchDeliveryRefresh({
      ...api, expectedCanaries, now, decision: { plan_id: planId, evidence: fixture().evidence },
    });
    assert.equal(result.dispatched, false, status);
    assert.equal(api.dispatched.length, 0, status);
    assert.deepEqual(api.reads.map((row) => row.status), statuses);
    assert.deepEqual(writer, original, 'native observation cannot release or cancel the writer');
  }
});

test('native writer API failures stop delivery refresh even after empty earlier states', async () => {
  const statuses = ['queued', 'in_progress', 'waiting', 'pending', 'requested'];
  for (const failedStatus of statuses) {
    for (const httpStatus of [403, 429, 503]) {
      const api = harness();
      const failure = Object.assign(new Error('native writer inventory unavailable'), {
        status: httpStatus,
      });
      api.client.rest.repos.getCommit = async () => ({ data: { sha: sourceCommit } });
      api.client.rest.repos.getContent = async () => ({ data: {
        content: Buffer.from(JSON.stringify({
          canaries: expectedCanaries.map((repo) => ({ repo })),
        })).toString('base64'),
      } });
      api.client.rest.actions.listWorkflowRuns = async (params) => {
        api.reads.push(params);
        assert.ok(statuses.includes(params.status), 'must not read promotion history after a failure');
        if (params.status === failedStatus) throw failure;
        return { data: { workflow_runs: [] } };
      };

      await assert.rejects(dispatchDeliveryRefresh({
        ...api, expectedCanaries, now, decision: { plan_id: planId, evidence: fixture().evidence },
      }), (error) => error === failure);
      assert.deepEqual(api.reads.map((row) => row.status),
        statuses.slice(0, statuses.indexOf(failedStatus) + 1));
      assert.equal(api.dispatched.length, 0, `${failedStatus} HTTP ${httpStatus}`);
      assert.equal(api.summaries.length, 0, 'failed inventory cannot produce a dispatch receipt');
    }
  }
});

test('canary dispatch retains a native writer omitted from general run history', async () => {
  for (const phase of ['canary', 'promote']) {
    const api = harness();
    const previousSource = 'e'.repeat(40);
    const writer = promotionRun({
      status: 'waiting', conclusion: null, head_sha: previousSource,
      display_title: phase === 'canary'
        ? `Maint 68 canary full source=${previousSource} candidates=${expectedCanaries.join(',')} dry=false`
        : `Maint 68 promote auto sha256:${'f'.repeat(64)} ${previousSource}`,
    });
    const original = structuredClone(writer);
    let active = true;
    api.client.rest.repos.getCommit = async () => ({ data: { sha: sourceCommit } });
    api.client.rest.repos.getContent = async () => ({ data: {
      content: Buffer.from(JSON.stringify({
        canaries: expectedCanaries.map((repo) => ({ repo })),
      })).toString('base64'),
    } });
    api.client.rest.actions.listWorkflowRuns = async (params) => {
      api.reads.push(params);
      // General history can lag the native active-state inventory. Its empty
      // response must not erase the writer that still owns the stable branches.
      return { data: { workflow_runs: active && params.status === writer.status ? [writer] : [] } };
    };

    const args = { ...api, expectedCanaries, now };
    const held = await dispatchCanaryRefresh(args);
    assert.equal(held.dispatched, false, phase);
    assert.equal(held.state, 'writer-active');
    assert.equal(held.run_id, writer.id);
    assert.equal(api.dispatched.length, 0);
    assert.deepEqual(api.reads.map((row) => row.status),
      ['queued', 'in_progress', 'waiting', 'pending', 'requested', undefined]);
    assert.deepEqual(writer, original, 'history reconciliation must not release the native writer');

    active = false; // The next native observation, rather than elapsed time, releases ownership.
    assert.equal((await dispatchCanaryRefresh(args)).dispatched, true);
    assert.equal(api.dispatched.length, 1);
    assert.equal(api.dispatched[0].workflow_id, 'maint-68-sync-consumer-repos.yml');
    assert.equal(api.dispatched[0].inputs.scope_head_sha, sourceCommit);
    assert.equal(api.dispatched[0].inputs.force, 'false');
  }
});

test('failed canary dispatch rechecks native ownership before retrying', async () => {
  const api = harness();
  const previousSource = 'e'.repeat(40);
  const writer = promotionRun({
    status: 'in_progress', conclusion: null, head_sha: previousSource,
    display_title: `Maint 68 promote auto sha256:${'f'.repeat(64)} ${previousSource}`,
  });
  const original = structuredClone(writer);
  let active = false;
  api.client.rest.repos.getCommit = async () => ({ data: { sha: sourceCommit } });
  api.client.rest.repos.getContent = async () => ({ data: {
    content: Buffer.from(JSON.stringify({
      canaries: expectedCanaries.map((repo) => ({ repo })),
    })).toString('base64'),
  } });
  api.client.rest.actions.listWorkflowRuns = async (params) => {
    api.reads.push(params);
    assert.equal(params.head_sha, undefined, 'retry must observe writers on other sources');
    return { data: { workflow_runs: active && params.status === writer.status ? [writer] : [] } };
  };
  const denied = Object.assign(new Error('canary dispatch denied'), { status: 403 });
  api.client.rest.actions.createWorkflowDispatch = async (params) => {
    api.dispatched.push(params);
    throw denied;
  };
  const args = { ...api, expectedCanaries, now, cleanupBranches: false };

  await assert.rejects(dispatchCanaryRefresh(args), (error) => error === denied);
  assert.equal(api.dispatched.length, 1, 'a rejected request cannot return a success receipt');

  // Another producer acquires ownership after the rejected request. A retry
  // must collect native state again instead of reusing the earlier admission.
  active = true;
  api.reads.length = 0;
  const held = await dispatchCanaryRefresh(args);
  assert.equal(held.dispatched, false);
  assert.equal(held.state, 'writer-active');
  assert.equal(held.run_id, writer.id);
  assert.equal(api.dispatched.length, 1, 'retry cannot attempt dispatch while a writer is live');
  assert.deepEqual(api.reads.map((row) => row.status),
    ['queued', 'in_progress', 'waiting', 'pending', 'requested', undefined]);
  assert.deepEqual(writer, original, 'dispatch recovery must not mutate the live writer');

  active = false;
  api.client.rest.actions.createWorkflowDispatch = async (params) => {
    api.dispatched.push(params);
    return { status: 204 };
  };
  const recovered = await dispatchCanaryRefresh(args);
  assert.equal(recovered.dispatched, true);
  assert.equal(recovered.state, 'requested');
  assert.equal(api.dispatched.length, 2);
  assert.deepEqual(api.dispatched[1], api.dispatched[0], 'recovery must preserve the selected payload');
  assert.equal(api.dispatched[1].workflow_id, 'maint-68-sync-consumer-repos.yml');
  assert.equal(api.dispatched[1].inputs.scope_head_sha, sourceCommit);
  assert.equal(api.dispatched[1].inputs.force, 'false');
  assert.equal(api.dispatched[1].inputs.cleanup_branches, 'false');
});

test('delivery refresh waits for every writer when one producer finishes', async () => {
  const api = harness();
  const previousSource = 'e'.repeat(40);
  const writers = [
    promotionRun({
      id: 20, status: 'in_progress', conclusion: null, head_sha: previousSource,
      display_title: `Maint 68 canary full source=${previousSource} candidates=${expectedCanaries.join(',')} dry=false`,
    }),
    promotionRun({
      id: 21, status: 'waiting', conclusion: null, head_sha: previousSource,
      display_title: `Maint 68 promote auto sha256:${'f'.repeat(64)} ${previousSource}`,
    }),
  ];
  api.client.rest.repos.getCommit = async () => ({ data: {
    sha: sourceCommit, commit: { committer: { date: '2026-10-01T00:00:00Z' } },
  } });
  api.client.rest.repos.getContent = async () => ({ data: {
    content: Buffer.from(JSON.stringify({
      canaries: expectedCanaries.map((repo) => ({ repo })),
    })).toString('base64'),
  } });
  api.client.rest.actions.listWorkflowRuns = async (params) => {
    api.reads.push(params);
    assert.equal(params.head_sha, undefined, 'another source still owns its writer');
    return { data: { workflow_runs: params.status
      ? writers.filter((writer) => writer.status === params.status) : [] } };
  };
  const args = { ...api, expectedCanaries, now, decision: {
    plan_id: planId, evidence: fixture().evidence,
  } };

  for (const finished of writers) {
    const snapshot = structuredClone(writers);
    api.reads.length = 0;
    assert.equal((await dispatchDeliveryRefresh(args)).dispatched, false);
    assert.equal(api.dispatched.length, 0);
    assert.deepEqual(api.reads.map((row) => row.status),
      ['queued', 'in_progress', 'waiting', 'pending', 'requested']);
    assert.deepEqual(writers, snapshot, 'the controller must only observe live writers');
    // Simulate native completion; the controller cannot cancel either producer.
    finished.status = 'completed';
    finished.conclusion = 'cancelled';
  }

  assert.equal((await dispatchDeliveryRefresh(args)).dispatched, true);
  assert.equal(api.dispatched.length, 1);
  assert.equal(api.dispatched[0].workflow_id, 'maint-68-sync-consumer-repos.yml');
  assert.equal(api.dispatched[0].inputs.force, 'false');
  assert.deepEqual(JSON.parse(api.dispatched[0].inputs.canary_evidence_json),
    fixture().evidence, 'the released request must retain its selected payload');
});

test('unreadable or saturated native writer inventory prevents delivery refresh', async () => {
  for (const inventory of [undefined, null, {}, Array(100).fill(promotionRun())]) {
    const api = harness();
    api.client.rest.repos.getCommit = async () => ({ data: { sha: sourceCommit } });
    api.client.rest.repos.getContent = async () => ({ data: {
      content: Buffer.from(JSON.stringify({
        canaries: expectedCanaries.map((repo) => ({ repo })),
      })).toString('base64'),
    } });
    api.client.rest.actions.listWorkflowRuns = async (params) => {
      api.reads.push(params);
      return { data: { workflow_runs: inventory } };
    };
    await assert.rejects(dispatchDeliveryRefresh({
      ...api, expectedCanaries, now, decision: { plan_id: planId, evidence: fixture().evidence },
    }), /canary_refresh_active_history_unreadable/);
    assert.equal(api.dispatched.length, 0);
    assert.equal(api.reads.length, 1, 'stop when live writer ownership cannot be established');
  }
});

test('saturated later native writer inventory prevents delivery refresh', async () => {
  const api = harness();
  api.client.rest.repos.getCommit = async () => ({ data: {
    sha: sourceCommit, commit: { committer: { date: '2026-10-01T00:00:00Z' } },
  } });
  api.client.rest.repos.getContent = async () => ({ data: {
    content: Buffer.from(JSON.stringify({
      canaries: expectedCanaries.map((repo) => ({ repo })),
    })).toString('base64'),
  } });
  const saturated = Array.from({ length: 100 }, (_, index) => promotionRun({
    id: index + 1, status: 'waiting', conclusion: null, display_title: 'Maint 68 other',
  }));
  api.client.rest.actions.listWorkflowRuns = async (params) => {
    api.reads.push(params);
    return { data: { workflow_runs: params.status === 'waiting' ? saturated : [] } };
  };
  await assert.rejects(dispatchDeliveryRefresh({
    ...api, expectedCanaries, now, decision: { plan_id: planId, evidence: fixture().evidence },
  }), /canary_refresh_active_history_unreadable/);
  assert.equal(api.dispatched.length, 0);
  assert.deepEqual(api.reads.map((row) => row.status), ['queued', 'in_progress', 'waiting']);
});

for (const phase of ['canary', 'promote']) {
  for (const status of ['queued', 'in_progress', 'waiting', 'pending', 'requested']) {
    test(`canary regeneration preserves an old-plan ${phase} writer in ${status}`, async () => {
      const api = harness();
      const previousSource = 'e'.repeat(40);
      const previousPlan = `sha256:${'f'.repeat(64)}`;
      const writer = promotionRun({
        status, conclusion: null, head_sha: previousSource,
        created_at: new Date(now - CANARY_REFRESH_DEBOUNCE_MS - 1).toISOString(),
        updated_at: new Date(now - CANARY_REFRESH_DEBOUNCE_MS - 1).toISOString(),
        display_title: phase === 'canary'
          ? `Maint 68 canary full source=${previousSource} candidates=${expectedCanaries.join(',')} dry=false`
          : `Maint 68 promote auto ${previousPlan} ${previousSource}`,
      });
      const original = structuredClone(writer);
      const decide = () => canaryRefreshDecision({
        runs: [writer], sha: sourceCommit, candidates: expectedCanaries, now,
      });
      const held = decide();
      assert.equal(held.eligible, false);
      assert.equal(held.state, 'writer-active');
      assert.equal(held.run_id, writer.id);
      const result = await dispatchCanaryRefresh({
        ...api, expectedCanaries, refreshState: held,
      });
      assert.equal(result.dispatched, false);
      assert.equal(api.dispatched.length, 0);
      assert.deepEqual(writer, original, 'a retry must not cancel or expire the live writer');

      // Only observing terminal native state releases the hold. An expired
      // retry window and a different source/plan cannot release a live writer.
      writer.status = 'completed';
      writer.conclusion = 'cancelled';
      const released = decide();
      assert.equal(released.eligible, true);
      assert.equal((await dispatchCanaryRefresh({
        ...api, expectedCanaries, refreshState: released,
      })).dispatched, true);
      assert.equal(api.dispatched.length, 1);
      assert.equal(api.dispatched[0].workflow_id, 'maint-68-sync-consumer-repos.yml');
      assert.equal(api.dispatched[0].inputs.scope_head_sha, sourceCommit);
      assert.equal(api.dispatched[0].inputs.force, 'false');
      assert.deepEqual(api.dispatched[0].inputs.repos.split(',').sort(), [...expectedCanaries].sort());
    });
  }
}

// Reads the refresh decision as seen from Maint 68 run 1 (or a non-run caller when
// `ignoreRunId` is omitted) with one other Maint 68 run in `otherStatus`.
async function readRefreshWithOtherRun(otherStatus, extra = {}) {
  const newSource = 'a'.repeat(40);
  const queuedSource = 'b'.repeat(40);
  const other = {
    id: 2, status: otherStatus, conclusion: null, head_branch: 'main', head_sha: queuedSource,
    created_at: '2026-12-25T18:44:23Z', updated_at: '2026-12-25T18:44:23Z',
    display_title: `Maint 68 canary full source=${queuedSource} candidates=${expectedCanaries.join(',')} dry=false guard=delivery-v1`,
  };
  const api = harness((params) => (params.status && params.status !== otherStatus ? [] : [other]));
  api.client.rest.repos.getCommit = async () => ({ data: {
    sha: newSource, commit: { committer: { date: '2026-12-25T18:39:00Z' } },
  } });
  api.client.rest.repos.getContent = async () => ({ data: {
    content: Buffer.from(JSON.stringify({
      canaries: expectedCanaries.map((repo) => ({ repo })),
    })).toString('base64'),
  } });
  // Keep the read hermetic: no git fetch for the delivery digest; the decision
  // falls back to the source-sha key.
  const digestModule = require('../consumer_sync/consumer_delivery_digest');
  const originalRead = digestModule.readDeliveryPayload;
  const originalLog = console.log;
  digestModule.readDeliveryPayload = async () => { throw new Error('digest unavailable in test'); };
  console.log = () => {};
  try {
    return await readCanaryRefreshState({
      ...api, expectedCanaries, sourceSha: newSource, now: Date.parse('2026-12-25T18:52:18Z'), ...extra,
    });
  } finally {
    digestModule.readDeliveryPayload = originalRead;
    console.log = originalLog;
  }
}

test('a running delivery does not yield to a queued delivery', async () => {
  // Inside a running Maint 68 (ignoreRunId set), only an in_progress run writes.
  // The shared concurrency group means a queued or pending run is waiting for this run.
  for (const status of ['pending', 'queued']) {
    const state = await readRefreshWithOtherRun(status, { ignoreRunId: 1 });
    assert.equal(state.eligible, true, `${status} run must not block the running delivery`);
    assert.notEqual(state.state, 'writer-active');
  }
  const running = await readRefreshWithOtherRun('in_progress', { ignoreRunId: 1 });
  assert.equal(running.eligible, false);
  assert.equal(running.state, 'writer-active');
  assert.equal(running.run_id, 2);

  // A caller that decides whether to start a run still counts a queued run as a
  // writer so it does not queue a duplicate.
  for (const status of ['queued', 'pending']) {
    const caller = await readRefreshWithOtherRun(status);
    assert.equal(caller.eligible, false);
    assert.equal(caller.state, 'writer-active');
  }
});

function workflowStepCondition(workflow, name) {
  const block = workflow.split(`      - name: ${name}\n`)[1].split('\n      - name: ')[0];
  return block.split('if: >-\n')[1].split('}}')[0].replace('${{', '').trim();
}

// Evaluate the small subset of the Actions expression language these
// conditions use, so the test checks behaviour rather than text.
function evaluateStepCondition(expression, steps) {
  const js = expression
    .replace(/always\(\)/g, 'true')
    .replace(/steps\.([a-z_]+)\.(?:outputs\.([a-z_]+)|(outcome))/g, (_, id, output) => JSON.stringify(
      output ? steps[id]?.outputs?.[output] ?? '' : steps[id]?.outcome ?? ''))
    .replace(/==/g, '===');
  return Function(`'use strict'; return (${js});`)();
}

test('one errored repository does not suppress another repository\'s base refresh', () => {
  const workflow = fs.readFileSync('.github/workflows/maint-71-merge-sync-prs.yml', 'utf8');
  // Run 51941815370: one repository errored (HTTP 403), so the merge step failed
  // after writing its report, and both refresh steps were skipped.
  const steps = {
    merge: { outcome: 'failure', outputs: { report_written: 'true' } },
    candidate_mode: { outputs: { candidate: 'true', selector: 'delivery', campaign: 'false' } },
  };
  for (const name of ['Refresh stale candidate bases', 'Refresh stale delivery bases']) {
    const condition = workflowStepCondition(workflow, name);
    assert.equal(evaluateStepCondition(condition, steps), true, `${name} must run: ${condition}`);
    assert.equal(evaluateStepCondition(condition, {
      ...steps, merge: { outcome: 'failure', outputs: {} },
    }), false, `${name} must not run without a written report`);
  }
  const { evidence } = fixture();
  const refreshRow = {
    owner: 'stranske', repo: 'Pension-Data', branch: 'sync/workflows-delivery', plan_id: planId,
    status: 'stable_base_refresh_required',
    next_command: 'rerun-maint-68-phase-promote-with-same-evidence', promotion_evidence: evidence,
  };
  const report = { inputs: { sync_hash: 'delivery' }, results: [
    { owner: 'stranske', repo: 'Unreadable', status: 'error',
      error: 'HttpError: Resource not accessible by personal access token' },
    refreshRow,
  ] };
  const decision = deliveryRefreshDecision({ report, expectedCanaries });
  assert.equal(decision.eligible, true, decision.errors.join(', '));
  assert.deepEqual(decision.repositories, ['stranske/Pension-Data']);
  const candidate = candidateRefreshDecision({ report: { inputs: { sync_hash: 'candidate' }, results: [
    report.results[0],
    { ...refreshRow, repo: 'Travel', branch: 'sync/workflows-candidate',
      next_command: 'dispatch-maint-68-phase-canary-no-filter' },
  ] } });
  assert.deepEqual(candidate.repositories, ['stranske/Travel']);
});

test('Actions permission is read afresh and an unreadable answer is never "disabled"', async () => {
  const read = (answer) => readConsumerActionsPermission({ owner: 'stranske', repo: 'X',
    withRetry: async (fn) => fn({ rest: { actions: {
      getGithubActionsPermissionsRepository: async () => {
        if (answer instanceof Error) throw answer;
        return { data: answer };
      },
    } } }) });
  assert.deepEqual(await read({ enabled: false }), { state: 'disabled' });
  assert.deepEqual(await read({ enabled: true }), { state: 'enabled' });
  assert.equal((await read({})).state, 'unreadable');
  const failed = await read(new Error('Must have admin rights to Repository.'));
  assert.deepEqual(failed, { state: 'unreadable', error: 'Must have admin rights to Repository.' });
});

const { isRateLimitError, isSecondaryRateLimitError } = require('../github-api-with-retry');

test('a rate limit on the health check does not fail the delivery run', async () => {
  const rateLimitError = new Error('API rate limit exceeded for installation. If you reach out to GitHub Support for help, please include the request ID 9402:3514:2335396:6B31C7CA and timestamp 2026-12-28 02:22:02 UTC.');
  rateLimitError.status = 403;
  rateLimitError.message = 'API rate limit exceeded for installation. If you reach out to GitHub Support for help, please include the request ID 9402:3514:2335396:6B31C7CA and timestamp 2026-12-28 02:22:02 UTC.';
  const withRetry = async (fn) => {
    throw rateLimitError;
  };
  const health = { overdue: false, line: 'plans sealed awaiting promotion: 0, oldest: n/a' };
  const warnings = [];
  const summaryWrites = [];
  const core = {
    warning: (msg) => warnings.push(msg),
    summary: {
      addRaw: (msg) => {
        summaryWrites.push(msg);
        return core.summary;
      },
      write: async () => {}
    }
  };
  const github = { rest: { checks: { create: async () => { throw new Error('should not be called'); } } } };
  const runContext = { ...context, sha: sourceCommit, runId: 123, runAttempt: 1 };

  assert(isRateLimitError(rateLimitError), 'error should be detected as rate limit');
  assert(!isSecondaryRateLimitError(rateLimitError), 'error should not be secondary rate limit');

  // Simulate the workflow script's catch block behavior
  try {
    await publishPromotionHealthCheck({ github, context: runContext, health, withRetry });
  } catch (error) {
    if (isRateLimitError(error) && !isSecondaryRateLimitError(error)) {
      core.warning(`health-71 check not written due to API rate limit: ${error.message}`);
      await core.summary.addRaw(
        `\n> :warning: health-71 check was not written due to API rate limit; ` +
        `the delivery run completed successfully but the health note could not be published.\n` +
        `Health status: ${health.line}\n`
      ).write();
    } else {
      throw error;
    }
  }

  // Assert successful completion - no error thrown from the workflow script
  assert.deepEqual(warnings, ['health-71 check not written due to API rate limit: API rate limit exceeded for installation. If you reach out to GitHub Support for help, please include the request ID 9402:3514:2335396:6B31C7CA and timestamp 2026-12-28 02:22:02 UTC.']);
  assert.strictEqual(summaryWrites.length, 1, 'expected one summary write');
  const summary = summaryWrites[0];
  assert(summary.includes('health-71 check was not written due to API rate limit'), 'missing rate limit notice');
  assert(summary.includes('delivery run completed successfully'), 'missing successful completion notice');
  assert(summary.includes(health.line), 'missing health status in summary');
});

test('a 403 for missing permission still fails the health check', async () => {
  const permissionError = new Error('Resource not accessible by integration');
  permissionError.status = 403;
  permissionError.message = 'Resource not accessible by integration';
  const withRetry = async (fn) => {
    throw permissionError;
  };
  const health = { overdue: false, line: 'plans sealed awaiting promotion: 0, oldest: n/a' };
  const warnings = [];
  const core = {
    warning: (msg) => warnings.push(msg),
    summary: {
      addRaw: (msg) => { return this; },
      write: async () => {}
    }
  };
  const github = { rest: { checks: { create: async () => { throw new Error('should not be called'); } } } };
  const runContext = { ...context, sha: sourceCommit, runId: 123, runAttempt: 1 };

  assert(!isRateLimitError(permissionError), 'permission error should not be detected as rate limit');
  assert(!isSecondaryRateLimitError(permissionError), 'permission error should not be secondary rate limit');

  // Simulate the workflow script's catch block behavior - should re-throw permission errors
  let workflowError = null;
  try {
    try {
      await publishPromotionHealthCheck({ github, context: runContext, health, withRetry });
    } catch (error) {
      if (isRateLimitError(error) && !isSecondaryRateLimitError(error)) {
        core.warning(`health-71 check not written due to API rate limit: ${error.message}`);
        await core.summary.addRaw(
          `\n> :warning: health-71 check was not written due to API rate limit; ` +
          `the delivery run completed successfully but the health note could not be published.\n` +
          `Health status: ${health.line}\n`
        ).write();
      } else {
        throw error;
      }
    }
  } catch (error) {
    workflowError = error;
  }

  assert(workflowError !== null, 'permission error should have been re-thrown by workflow');
  assert.strictEqual(workflowError, permissionError);
  assert.deepEqual(warnings, [], 'no warnings should be logged for permission errors');
});

function extractPromotionHealthWorkflowScript() {
  const workflow = fs.readFileSync('.github/workflows/maint-68-sync-consumer-repos.yml', 'utf8');
  const stepMarker = '      - name: Report sealed plans awaiting promotion\n';
  const stepBody = workflow.split(stepMarker)[1].split('\n      - name: ')[0];
  const scriptRaw = stepBody.split('          script: |\n')[1];
  return scriptRaw
    .split('\n')
    .map((line) => (line.startsWith('            ') ? line.slice(12) : line))
    .join('\n');
}

async function runPromotionHealthWorkflowScript({ checksCreate }) {
  const script = extractPromotionHealthWorkflowScript();
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
  const overdueSealedAt = new Date(Date.now() - 49 * 3600 * 1000).toISOString();
  const warnings = [];
  const summaries = [];
  const outputs = {};
  const delays = [];
  const publishedChecks = [];
  let writeAttempts = 0;

  const github = {
    rest: {
      repos: {
        getCommit: async () => ({
          data: { commit: { committer: { date: overdueSealedAt } } },
        }),
      },
      pulls: {
        list: async ({ owner, repo }) => ({
          data: [candidate(overdueSealedAt, `${owner}/${repo}`)],
        }),
      },
      actions: {
        listWorkflowRuns: async () => ({ data: { workflow_runs: [] } }),
      },
      checks: {
        create: async (params) => {
          writeAttempts += 1;
          const result = await checksCreate(params, writeAttempts);
          publishedChecks.push(params);
          return result;
        },
      },
    },
  };
  const core = {
    info() {},
    debug() {},
    error() {},
    warning: (msg) => warnings.push(String(msg)),
    setOutput: (key, value) => { outputs[key] = value; },
    summary: {
      addRaw(text) {
        summaries.push(String(text));
        return this;
      },
      async write() {},
    },
  };
  const runContext = { ...context, sha: sourceCommit, runId: 123, runAttempt: 1 };

  const realSetTimeout = globalThis.setTimeout;
  globalThis.setTimeout = (fn, ms, ...args) => {
    delays.push(ms);
    return realSetTimeout(fn, 0, ...args);
  };
  let returnedSuccessfully = false;
  let caughtError = null;
  try {
    await new AsyncFunction('require', 'github', 'core', 'context', 'process', script)(
      (id) => (id.startsWith('./') ? require(path.resolve(id)) : require(id)),
      github,
      core,
      runContext,
      { ...process, env: {} },
    );
    returnedSuccessfully = true;
  } catch (error) {
    caughtError = error;
  } finally {
    globalThis.setTimeout = realSetTimeout;
  }
  return {
    writeAttempts,
    publishedChecks,
    returnedSuccessfully,
    caughtError,
    warnings,
    summaries,
    outputs,
    delays,
  };
}

test('maint-68 promotion health workflow script retries and does not suppress HTTP 429 secondary throttling', async () => {
  const secondary429 = (message = 'You have exceeded a secondary rate limit.') =>
    Object.assign(new Error(message), {
      status: 429,
      response: {
        status: 429,
        headers: { 'retry-after': '60', 'x-ratelimit-remaining': '4999', 'x-ratelimit-limit': '5000' },
      },
    });

  // 1. Persistent HTTP 429 with Retry-After: 60 and primary quota remaining:
  //    must retry (6 total attempts) and rethrow instead of returning green without health-71.
  const persistent = await runPromotionHealthWorkflowScript({
    checksCreate: async () => {
      throw secondary429();
    },
  });
  assert.equal(persistent.outputs.state, 'overdue');
  assert.equal(persistent.writeAttempts, 6);
  assert.equal(persistent.delays.length, 5);
  assert.equal(persistent.returnedSuccessfully, false);
  assert.equal(persistent.caughtError?.status, 429);
  assert.equal(persistent.publishedChecks.length, 0);
  assert.equal(
    persistent.warnings.some((msg) => msg.includes('health-71 check not written due to API rate limit')),
    false,
  );

  // 2. Transient HTTP 429 with Retry-After: 60 and primary quota remaining:
  //    must retry and publish the overdue health-71 check on recovery.
  const transient = await runPromotionHealthWorkflowScript({
    checksCreate: async (_params, attempt) => {
      if (attempt === 1) {
        throw secondary429();
      }
      return { data: { id: 1 } };
    },
  });
  assert.equal(transient.outputs.state, 'overdue');
  assert.equal(transient.writeAttempts, 2);
  assert.equal(transient.returnedSuccessfully, true);
  assert.equal(transient.caughtError, null);
  assert.equal(transient.publishedChecks.length, 1);
  assert.equal(transient.publishedChecks[0].name, 'health-71');
  assert.equal(transient.publishedChecks[0].conclusion, 'failure');

  // 3. Generic HTTP 429 without secondary message text, with Retry-After: 60 and primary quota remaining:
  //    must still be treated as secondary throttling (retried and not suppressed).
  const generic = await runPromotionHealthWorkflowScript({
    checksCreate: async () => {
      throw secondary429('Too Many Requests');
    },
  });
  assert.equal(generic.writeAttempts, 6);
  assert.equal(generic.returnedSuccessfully, false);
  assert.equal(generic.caughtError?.status, 429);

  // 4. Genuine primary-quota-exhausted HTTP 429 (x-ratelimit-remaining: 0):
  //    must still fail fast (1 attempt) and tolerate exhausted quota with a warning + summary notice.
  const primary = await runPromotionHealthWorkflowScript({
    checksCreate: async () => {
      throw Object.assign(new Error('API rate limit exceeded'), {
        status: 429,
        response: { status: 429, headers: { 'x-ratelimit-remaining': '0', 'x-ratelimit-limit': '5000' } },
      });
    },
  });
  assert.equal(primary.writeAttempts, 1);
  assert.equal(primary.returnedSuccessfully, true);
  assert.equal(primary.caughtError, null);
  assert.equal(primary.publishedChecks.length, 0);
  assert.ok(
    primary.warnings.some((msg) => msg.includes('health-71 check not written due to API rate limit')),
  );
  assert.ok(
    primary.summaries.join('').includes('health-71 check was not written due to API rate limit'),
  );
});
