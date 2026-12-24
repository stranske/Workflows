'use strict';

// Pure host observations and inert native adapters only; no dispatch is sent.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createHash } = require('node:crypto');
const { refreshPlanContext, verifiedCanaryRefreshPlan, canaryRefreshDecision,
  dispatchCanaryRefresh, refreshStableCanaries, deferSealedCanaryRefresh } = require('../consumer_sync/maint71_merge_sync_prs');
const payloads = require('../consumer_sync/consumer_delivery_digest');
const source = 'a'.repeat(40), base = 'b'.repeat(40), head = 'c'.repeat(40);
const id = `sha256:${'d'.repeat(64)}`;
const compiled = { plan_id: id, entries: [{ target: 'selected.js', is_directory: false,
  include_repos: [], skip_repos: [] }], removals: [] };
const request = () => refreshPlanContext({ planId: id, planScope: 'source-delta',
  scopeBaseSha: base, sourceSha: source, plan: structuredClone(compiled) });
const context = { repo: { owner: 'owner', repo: 'Workflows' },
  payload: { repository: { default_branch: 'main' } } };
const candidates = ['owner/a'];
function producer(scope = 'source-delta', extra = {}) {
  return { id: 10, head_branch: 'main', head_sha: head, status: 'completed', conclusion: 'success',
    display_title: `Maint 68 canary ${scope}  source=${source} candidates=owner/a dry=false  guard=delivery-v1`,
    refresh_plan: scope === 'source-delta' ? request() : undefined,
    delivery_digest: 'digest', ...extra };
}
function decide(runs, refreshPlan = request()) {
  return canaryRefreshDecision({ runs, sha: source, candidates, refreshPlan, deliveryDigest: 'digest' });
}
function recorder() {
  const writes = [], summaries = [];
  return { writes, summaries, withRetry: fn => fn({ rest: { actions: {
    createWorkflowDispatch: async args => { writes.push(args); return { status: 204 }; },
  } } }), core: { notice() {}, setFailed: value => assert.fail(value),
    summary: { addRaw(value) { summaries.push(value); return this; }, async write() {} } } };
}
function ready() { return { sha: source, candidates, eligible: true, state: 'unseen',
  delivery_digest: 'digest', refresh_plan: request() }; }

test('prior successful full delivery cannot complete a distinct scoped request', () => {
  assert.equal(decide([producer('full')]).eligible, true);
  assert.equal(decide([producer('full')]).producer_succeeded, false);
});
test('the exact authenticated scoped tuple deduplicates despite generated YAML whitespace', () => {
  const result = decide([producer()]);
  assert.equal(result.eligible, false); assert.equal(result.producer_succeeded, true);
});
for (const field of ['plan_id', 'scope_base_sha', 'source_commit']) test(`different native ${field} cannot satisfy the scoped tuple`, () => {
  const run = producer(); run.refresh_plan[field] = field === 'plan_id' ? `sha256:${'e'.repeat(64)}` : 'e'.repeat(40);
  assert.equal(decide([run]).eligible, true);
});
for (const scope of ['full', 'source-delta']) test(`later ${scope} success prevents reuse of an older scoped receipt`, () => {
  const earlier = producer('source-delta', { id: 1, run_started_at: '2026-10-27T20:00:00Z' });
  const overwrite = producer(scope, { id: 2, run_started_at: '2026-10-27T21:00:00Z', delivery_digest: 'other' });
  if (scope === 'source-delta') overwrite.refresh_plan.plan_id = `sha256:${'e'.repeat(64)}`;
  const result = decide([earlier, overwrite]);
  assert.equal(result.eligible, true); assert.equal(result.producer_succeeded, false);
  const restored = producer('source-delta', { id: 3, run_started_at: '2026-10-27T22:00:00Z' });
  assert.equal(decide([earlier, overwrite, restored]).producer_succeeded, true);
  overwrite.refresh_not_started = true;
  assert.equal(decide([earlier, overwrite]).producer_succeeded, true,
    'positively non-started later history cannot overwrite the delivered scope');
});
test('old full active writer globally excludes another scoped writer', () => {
  const result = decide([producer('full', { status: 'in_progress', conclusion: null })]);
  assert.equal(result.eligible, false); assert.equal(result.state, 'writer-active');
});
test('unknown scoped history holds while positively not-started history is not completion', () => {
  assert.equal(decide([producer('source-delta', { refresh_unknown: true })]).state, 'unknown');
  assert.equal(decide([producer('source-delta', { refresh_unknown: true })]).eligible, false);
  const notStarted = decide([producer('source-delta', { refresh_not_started: true })]);
  assert.equal(notStarted.eligible, true); assert.equal(notStarted.producer_succeeded, false);
});
test('scoped recovery dispatch retains exact plan/source/base and false cleanup with no repeat', async () => {
  const api = recorder(), state = ready();
  await dispatchCanaryRefresh({ ...api, context, expectedCanaries: candidates, refreshState: state, cleanupBranches: false });
  assert.deepEqual(api.writes[0].inputs, { phase: 'canary', delivery_scope: 'source-delta',
    scope_head_sha: source, scope_base_sha: base, expected_plan_id: id,
    repos: 'owner/a', dry_run: 'false', force: 'false', cleanup_branches: 'false' });
  await dispatchCanaryRefresh({ ...api, context, expectedCanaries: candidates, refreshState: state, cleanupBranches: false });
  assert.equal(api.writes.length, 1);
});
for (const [name, change] of [
  ['base', x => { x.scopeBaseSha = ''; }], ['source', x => { x.sourceSha = ''; }],
  ['plan', x => { x.planId = ''; }], ['compiled plan', x => { x.plan = { ...compiled, plan_id: 'other' }; }],
]) test(`missing scoped ${name} cannot fall back to full`, () => {
  const value = { planId: id, planScope: 'source-delta', scopeBaseSha: base, sourceSha: source, plan: compiled };
  change(value); assert.throws(() => refreshPlanContext(value));
});
function nativeHead() { return { sha: head, verification: { verified: true, reason: 'valid' },
  message: `Consumer-sync plan ID: ${id}\nPlan scope: source-delta\nScope base SHA: ${base}\nSource commit: ${source}` }; }
function nativeArgs() { return { owner: 'owner', repo: 'a', pr: { head: { sha: head } },
  record: { plan_id: id, source_commit: source, head_observed_sha: head },
  metadata: { plan_id: id, plan_scope: 'source-delta', scope_base_sha: base, source_commit: source },
  nativeHead: nativeHead(), withRetry: () => assert.fail('existing native view must be reused') }; }
test('recovery scope derives from the actual verified native head and matching current record', async () => {
  assert.deepEqual(await verifiedCanaryRefreshPlan(nativeArgs()), { plan_id: id,
    plan_scope: 'source-delta', scope_base_sha: base, source_commit: source });
});
for (const [name, change] of [
  ['unsigned native head', x => { x.nativeHead.verification.verified = false; }],
  ['changed current head', x => { x.pr.head.sha = 'f'.repeat(40); }],
  ['mutable metadata scope downgrade', x => { x.metadata.plan_scope = 'full'; }],
  ['mutable metadata base', x => { x.metadata.scope_base_sha = 'f'.repeat(40); }],
  ['duplicate immutable header', x => { x.nativeHead.message += `\nPlan scope: full`; }],
  ['record source substitution', x => { x.record.source_commit = 'f'.repeat(40); }],
]) test(`recovery remains unknown for ${name}`, async () => {
  const args = nativeArgs(); change(args); await assert.rejects(verifiedCanaryRefreshPlan(args));
});
test('scoped rendered digest retains only selected targets and policy, without a managed ignore block', () => {
  const full = { digest: 'full', files: { 'owner/a': { 'selected.js': { content: 'x', create_only: true },
    'unrelated.js': { content: 'y' }, '.gitignore': { managed_blocks: ['ignore'] } } } };
  const result = payloads.scopedDeliveryPayload(full, request());
  assert.deepEqual(Object.keys(result.files['owner/a']), ['selected.js']);
  assert.equal(result.files['owner/a']['selected.js'].create_only, true);
  assert.notEqual(result.digest, full.digest); assert.equal(Object.keys(full.files['owner/a']).length, 3);
  const other = request(); other.scope_base_sha = 'e'.repeat(40);
  assert.notEqual(result.digest, payloads.scopedDeliveryPayload(full, other).digest);
});
test('scoped rendering cannot silently omit a selected runtime file', () => {
  assert.throws(() => payloads.scopedDeliveryPayload({ files: { 'owner/a': {} } }, request()), /payload_missing/);
});
test('scoped rendering preserves directory/repository filters and excludes unrelated paths', () => {
  const value = request(); value.plan.entries = [{ target: 'dir', is_directory: true,
    include_repos: ['owner/a'], skip_repos: [] }];
  const result = payloads.scopedDeliveryPayload({ files: { 'owner/a': { 'dir/a.js': {}, 'other.js': {} },
    'owner/b': { 'dir/a.js': {} } } }, value);
  assert.deepEqual(Object.keys(result.files['owner/a']), ['dir/a.js']);
  assert.deepEqual(Object.keys(result.files['owner/b']), []);
});
function guardScript() {
  const text = fs.readFileSync(path.join(__dirname, '../../workflows/maint-68-sync-consumer-repos.yml'), 'utf8');
  assert.ok(text.indexOf('- name: Select full or exact source-delta plan') < text.indexOf('- name: Check content refresh guard'));
  return text.split('      - name: Check content refresh guard')[1].split('      - name: Authorize canary payload mutation')[0]
    .split('          script: |\n')[1].split('\n').map(line => line.replace(/^ {12}/, '')).join('\n');
}
test('actual workflow guard passes the actual compiled plan identity before admission', async () => {
  const outputs = {}, seen = [], factoryCalls = [];
  const github = {}, wrapped = async fn => fn(github);
  const fn = new (Object.getPrototypeOf(async function () {}).constructor)('require', 'process', 'core', 'github', 'context', guardScript());
  const load = name => name === 'fs' ? { readFileSync: () => JSON.stringify(compiled) }
    : name.includes('github-api-with-retry') ? { createTokenAwareRetry: async args => { factoryCalls.push(args); return { withRetry: wrapped }; } }
    : name.includes('maint71_merge_sync_prs') ? { ...require('../consumer_sync/maint71_merge_sync_prs'), readCanaryRefreshState: async args => { seen.push(args); return { eligible: true }; } }
      : { canaries: candidates.map(repo => ({ repo })) };
  const env = { PLAN_ID: id, PLAN_SCOPE: 'source-delta', SCOPE_BASE_SHA: base, SOURCE_COMMIT: source };
  const core = { notice() {}, setOutput: (key, value) => { outputs[key] = value; }, summary: { addRaw() { return this; }, async write() {} } };
  await fn(load, { env }, core, github, { ...context, runId: 1 });
  assert.equal(factoryCalls.length, 1);
  assert.equal(factoryCalls[0].github, github); assert.equal(factoryCalls[0].core, core);
  assert.deepEqual(factoryCalls[0].env, {});
  assert.equal(factoryCalls[0].tokenRegistry.isInitialized(), false);
  assert.equal(factoryCalls[0].task, 'maint68-scoped-refresh');
  assert.equal(seen[0].withRetry, wrapped);
  assert.equal(seen[0].planId, id); assert.equal(seen[0].planScope, 'source-delta');
  assert.equal(seen[0].scopeBaseSha, base); assert.equal(seen[0].sourceSha, source);
  assert.deepEqual(seen[0].plan, compiled); assert.equal(outputs.allowed, 'true');
  env.EXPECTED_PLAN_ID = `sha256:${'f'.repeat(64)}`; env.FORCE = 'true';
  await assert.rejects(fn(load, { env }, core, {}, context), /actual compiled plan/);
  assert.equal(seen.length, 1, 'a constraint mismatch cannot reach the history reader or force bypass');
  assert.equal(factoryCalls.length, 1, 'a constraint mismatch cannot initialize the API wrapper');
});
test('actual workflow guard uses the returned wrapper and holds exhausted native reads without admission', async () => {
  const outputs = {}, observations = [];
  const github = { rest: { repos: { getCommit: async () => { throw new Error('bounded native read exhausted'); } } } };
  let calls = 0;
  const wrapped = async (operation, options) => { calls++; observations.push(options); return operation(github); };
  const fn = new (Object.getPrototypeOf(async function () {}).constructor)('require', 'process', 'core', 'github', 'context', guardScript());
  const load = name => name === 'fs' ? { readFileSync: () => JSON.stringify(compiled) }
    : name.includes('github-api-with-retry') ? { createTokenAwareRetry: async () => ({ withRetry: wrapped }) }
    : name.includes('maint71_merge_sync_prs') ? require('../consumer_sync/maint71_merge_sync_prs')
    : { canaries: candidates.map(repo => ({ repo })) };
  const core = { notice() {}, setOutput: (key, value) => { outputs[key] = value; },
    summary: { addRaw() { return this; }, async write() {} } };
  await assert.rejects(fn(load, { env: { PLAN_ID: id, PLAN_SCOPE: 'source-delta',
    SCOPE_BASE_SHA: base, SOURCE_COMMIT: source, GITHUB_RUN_ATTEMPT: '1' } }, core, github,
  { ...context, runId: 1 }), /bounded native read exhausted/);
  assert.equal(calls, 1, 'native read must pass through the returned retry wrapper');
  assert.equal(outputs.allowed, undefined, 'unknown native source cannot authorize mutation');
  assert.equal(github.rest.actions, undefined, 'the guard has no dispatch capability in this control');
});
test('scoped recovery groups preserve original plan and permit only one local writer', async () => {
  const api = recorder(), state = ready(), canary = { owner: 'owner', repo: 'a', pr: 1,
    plan_id: id, plan_scope: 'source-delta', source_commit: source, refresh_plan: request(), refresh_state: state,
    head_sha: head, check_status: 'checks_failed', mergeable_state: 'dirty',
    active_review_thread_count: 0, threads: [] };
  state.drift_key = createHash('sha256').update(`owner/a:digest:${head}`).digest('hex');
  const other = { ...canary, plan_id: `sha256:${'f'.repeat(64)}` };
  const result = await refreshStableCanaries({ ...api, context, expectedCanaries: candidates,
    enabled: true, cleanupBranches: false, canaries: [canary, other] });
  assert.equal(result.refresh_dispatched, 1); assert.equal(api.writes.length, 1);
  assert.equal(api.writes[0].inputs.delivery_scope, 'source-delta');
  assert.equal(api.writes[0].inputs.expected_plan_id, id);
  assert.equal(api.writes[0].inputs.cleanup_branches, 'false');
});
test('an unrelated sealed full-scope head remains protected; unselected absence is not deletion', async t => {
  const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
  const now = Date.parse('2026-10-27T22:00:00Z');
  const record = { schema: 'sync-pr-delivery-record/v1', repository: 'owner/a', plan_id: `sha256:${'e'.repeat(64)}`,
    durable_issue_url: 'https://github.com/owner/Workflows/issues/1', generation: 'g',
    desired_tree_hash: 'tree', source_commit: base, head_observed_sha: head,
    head_observed_at: new Date(now - 1800000).toISOString(), lease_expires_at: '2099-01-01T00:00:00Z',
    delivery_state: 'sealed', sealed_head_sha: head, sealed_at: new Date(now - 1800000).toISOString(),
    review_started_at: new Date(now - 1800000).toISOString() };
  const pr = { number: 1, state: 'open', head: { sha: head, ref: 'sync/workflows-candidate' },
    body: formatDeliveryRecord(record), mergeable: true, mergeable_state: 'clean', changed_files: 1 };
  t.mock.method(payloads, 'readDeliveryPayload', async () => ({ digest: 'full', files: { 'owner/a': {
    'selected.js': { content: 'same' }, 'unrelated.js': { content: 'old' } } } }));
  const state = ready(), payload = { digest: 'scoped', files: { 'owner/a': { 'selected.js': { content: 'same' } } } };
  const withRetry = fn => fn({ rest: { pulls: { list: async () => ({ data: [pr] }), get: async () => ({ data: pr }),
    listFiles: async () => ({ data: [{ filename: 'unrelated.js' }] }) }, actions: { listWorkflowRuns: async () => ({ data: { workflow_runs: [] } }) } } });
  const result = await deferSealedCanaryRefresh({ state, payload, withRetry, now });
  assert.equal(result.eligible, false); assert.equal(result.state, 'sealed-cycle');
  assert.notEqual(result.producer_succeeded, true, 'full-scope equality cannot complete the scoped request');
});

function historyHarness(t, { runs = [], active = [], receipt, requestedCandidates = candidates } = {}) {
  const reads = [], writes = [], receiptReads = [];
  const native = require('../consumer_sync/maint68_scoped_receipt');
  t.mock.method(native, 'readScopedCanaryReceipt', async args => {
    receiptReads.push(args); return typeof receipt === 'function' ? receipt(args) : receipt;
  });
  t.mock.method(payloads, 'readDeliveryPayload', async (_sha, _repos, scope) =>
    payloads.scopedDeliveryPayload({ digest: 'full', files: { 'owner/a': {
      'selected.js': { content: 'selected' }, 'unrelated.js': { content: 'unrelated' },
    } } }, scope));
  const github = { rest: { actions: {
    listWorkflowRuns: async args => { reads.push(args); return { data: { workflow_runs: args.status
      ? active.filter(row => row.status === args.status) : runs } }; },
    createWorkflowDispatch: async args => { writes.push(args); return { status: 204 }; },
  }, repos: { getCommit: async () => ({ data: { sha: source } }),
    getContent: async () => ({ data: { content: Buffer.from(JSON.stringify({ canaries: requestedCandidates.map(repo => ({ repo })) })).toString('base64') } }) },
  pulls: { list: async () => ({ data: [] }) } } };
  return { github, reads, writes, receiptReads, withRetry: fn => fn(github),
    read: extra => require('../consumer_sync/maint71_merge_sync_prs').readCanaryRefreshState({
      withRetry: fn => fn(github), context, expectedCanaries: requestedCandidates,
      planId: id, planScope: 'source-delta', scopeBaseSha: base, sourceSha: source, plan: compiled, ...extra }) };
}
function observedReceipt(state = 'completed') { return { ...request(), state, candidates,
  proof: { source_identity_bound: true } }; }
for (const scope of ['full', 'source-delta']) test(`actual collector retains later authenticated ${scope} as an overwrite barrier`, async t => {
  const old = producer('source-delta', { id: 1, run_started_at: '2026-10-27T20:00:00Z' });
  const later = producer(scope, { id: 2, run_started_at: '2026-10-27T21:00:00Z' });
  const api = historyHarness(t, { runs: [old, later], receipt: ({ run }) => {
    if (run.id === 1) return observedReceipt();
    return { ...observedReceipt(), plan_scope: scope,
      plan_id: `sha256:${'e'.repeat(64)}`, scope_base_sha: scope === 'full' ? '' : base,
      plan: { ...compiled, plan_id: `sha256:${'e'.repeat(64)}` } };
  } });
  const state = await api.read();
  assert.equal(api.receiptReads.length, 2, 'full and different-plan history must reach native authentication');
  assert.equal(state.eligible, true); assert.equal(state.producer_succeeded, false);
  assert.equal(api.writes.length, 0);
});
for (const conclusion of ['failure', 'cancelled']) test(`expired positively other-source ${conclusion} invalidates older scoped completion without global hold`, async t => {
  const old = producer('source-delta', { id: 1, run_started_at: '2026-10-27T20:00:00Z' });
  const other = producer('source-delta', { id: 2, conclusion, run_started_at: '2026-10-27T21:00:00Z',
    display_title: producer().display_title.replace(source, 'e'.repeat(40)) });
  const runs = [old, other];
  const api = historyHarness(t, { runs, receipt: ({ run }) => run.id === 2
    ? { state: 'unknown', reason: 'native_scope_artifact_expired', source_commit: 'e'.repeat(40),
      proof: { source_identity_bound: true } } : observedReceipt() });
  const state = await api.read();
  assert.equal(state.eligible, true); assert.equal(state.producer_succeeded, false);
  assert.notEqual(state.state, 'unknown', 'other-source uncertainty is an overwrite barrier, not a global request hold');
  runs.push(producer('source-delta', { id: 3, run_started_at: '2026-10-27T22:00:00Z' }));
  const restored = await api.read();
  assert.equal(restored.eligible, false); assert.equal(restored.producer_succeeded, true);
  assert.equal(api.writes.length, 0);
});
for (const subset of ['owner/a', 'owner/unrelated']) test(`actual collector treats ${subset} native unknown history as an overlap-only barrier`, async t => {
  const fleet = ['owner/a', 'owner/b'];
  const old = producer('source-delta', { id: 1, run_started_at: '2026-10-27T20:00:00Z',
    display_title: producer().display_title.replace('candidates=owner/a', 'candidates=owner/a,owner/b') });
  const other = producer('source-delta', { id: 2, conclusion: 'failure', run_started_at: '2026-10-27T21:00:00Z',
    display_title: producer().display_title.replace(source, 'e'.repeat(40)).replace('candidates=owner/a', `candidates=${subset}`) });
  const api = historyHarness(t, { runs: [old, other], requestedCandidates: fleet, receipt: ({ run }) => run.id === 2
    ? { state: 'unknown', reason: 'native_scope_artifact_expired', source_commit: 'e'.repeat(40),
      proof: { source_identity_bound: true } } : { ...observedReceipt(), candidates: fleet } });
  const state = await api.read();
  assert.equal(state.eligible, subset === 'owner/a');
  assert.equal(state.producer_succeeded, subset !== 'owner/a');
  assert.notEqual(state.state, 'unknown'); assert.equal(api.writes.length, 0);
});
test('a subset completion cannot satisfy an exact fleet request', () => {
  const subset = producer();
  const state = canaryRefreshDecision({ runs: [subset], sha: source,
    candidates: ['owner/a', 'owner/b'], refreshPlan: request(), deliveryDigest: 'digest' });
  assert.equal(state.eligible, true); assert.equal(state.producer_succeeded, false);
});
test('current scoped rerun cannot erase a prior attempt by ignoring its whole run ID', async t => {
  const run = producer('source-delta', { id: 70, run_attempt: 2, status: 'in_progress', conclusion: null });
  const api = historyHarness(t, { runs: [run], active: [run], receipt: observedReceipt() });
  const state = await api.read({ ignoreRunId: 70, ignoreRunAttempt: 2 });
  assert.equal(state.eligible, false); assert.equal(state.state, 'unknown');
  assert.equal(api.receiptReads.length, 0, 'latest current attempt cannot stand in for prior attempts');
});
test('historical rerun latest not-started does not erase unknown prior attempt effects', async t => {
  const api = historyHarness(t, { runs: [producer('source-delta', { run_attempt: 2 })], receipt: observedReceipt('not_started') });
  const state = await api.read(); assert.equal(state.eligible, false); assert.equal(state.state, 'unknown');
});
test('native current first attempt remains self-excluded before its own authorization step', async t => {
  const run = producer('source-delta', { id: 70, run_attempt: 1, status: 'in_progress', conclusion: null });
  const api = historyHarness(t, { runs: [run], active: [run] });
  assert.equal((await api.read({ ignoreRunId: 70, ignoreRunAttempt: 1 })).eligible, true);
  await assert.rejects(api.read({ ignoreRunId: 70 }), /current_attempt_unknown/);
});
test('actual collector retains global old full writer exclusion for a scoped plan', async t => {
  const run = producer('full', { status: 'queued', conclusion: null });
  const api = historyHarness(t, { active: [run] });
  const state = await api.read(); assert.equal(state.eligible, false); assert.equal(state.state, 'writer-active');
});
function reportFixture(t, { scope = 'source-delta', expectedCanaries = candidates } = {}) {
  const record = { schema: 'sync-pr-delivery-record/v1', repository: 'owner/a', plan_id: id,
    durable_issue_url: 'https://owner.invalid/1', generation: 'g', desired_tree_hash: 'tree',
    source_commit: source, head_observed_sha: head, head_observed_at: '2026-10-27T22:00:00Z',
    lease_expires_at: '2099-01-01T00:00:00Z', delivery_state: 'staging' };
  const metadata = { consumer_repo: 'owner/a', sync_phase: 'canary', plan_id: id, plan_scope: scope,
    source_commit: source, scope_base_sha: scope === 'source-delta' ? base : '' };
  const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
  const pr = { number: 4, state: 'open', draft: false, user: { login: 'stranske' },
    head: { sha: head, ref: 'sync/workflows-candidate', repo: { full_name: 'owner/a' } },
    base: { repo: { full_name: 'owner/a', default_branch: 'main' } }, mergeable_state: 'dirty',
    body: `<!-- workflows-consumer-sync:v1 ${JSON.stringify(metadata)} -->\n${formatDeliveryRecord(record)}` };
  const api = historyHarness(t, { runs: [producer()], receipt: observedReceipt(),
    requestedCandidates: expectedCanaries });
  api.github.rest.pulls.get = async () => ({ data: pr });
  const commitView = nativeHead();
  if (scope === 'full') commitView.message = commitView.message.replace('Plan scope: source-delta', 'Plan scope: full').replace(`Scope base SHA: ${base}`, 'Scope base SHA: full');
  api.github.rest.repos.getCommit = async args => ({ data: args.repo === 'a'
    ? { sha: commitView.sha, commit: { verification: commitView.verification, message: commitView.message } }
    : { sha: source } });
  const row = { owner: 'owner', repo: 'a', pr: 4, head_sha: head, plan_id: id, plan_scope: scope,
    scope_base_sha: scope === 'source-delta' ? base : '', source_commit: source,
    status: 'stable_base_refresh_required', next_command: 'dispatch-maint-68-phase-canary-no-filter' };
  const report = { inputs: { cleanup_branches: false }, results: [row] };
  const { core, summaries } = recorder();
  return { ...api, pr, row, report, commitView, core, summaries, call: () => require('../consumer_sync/maint71_merge_sync_prs').dispatchCandidateRefreshFromReport({
    withRetry: api.withRetry, context, core, report, expectedCanaries, trustedActors: ['stranske'] }) };
}
test('actual report caller freshly binds the native scoped head and retains original scope through recovery', async t => {
  const f = reportFixture(t); await f.call();
  assert.equal(f.writes.length, 1); assert.equal(f.writes[0].inputs.delivery_scope, 'source-delta');
  assert.equal(f.writes[0].inputs.scope_base_sha, base); assert.equal(f.writes[0].inputs.scope_head_sha, source);
  assert.equal(f.writes[0].inputs.expected_plan_id, id); assert.equal(f.writes[0].inputs.cleanup_branches, 'false');
  assert.match(f.writes[0].inputs.refresh_key, /^[a-f0-9]{64}$/);
});
for (const [name, change] of [
  ['raw scope downgrade', f => { f.row.plan_scope = 'full'; }],
  ['raw scope missing', f => { delete f.row.plan_scope; }],
  ['fresh actor changed', f => { f.pr.user.login = 'untrusted'; }],
  ['fresh branch changed', f => { f.pr.head.ref = 'feature'; }],
  ['fresh head changed', f => { f.pr.head.sha = 'f'.repeat(40); }],
  ['fresh head unsigned', f => { f.commitView.verification.verified = false; }],
  ['raw source changed', f => { f.row.source_commit = 'f'.repeat(40); }],
]) test(`report caller refuses ${name} before any dispatch`, async t => {
  const f = reportFixture(t); change(f); await assert.rejects(f.call()); assert.equal(f.writes.length, 0);
});
test('a genuine verified full-scope report retains the ordinary full recovery route', async t => {
  const f = reportFixture(t, { scope: 'full' }); await f.call();
  assert.equal(f.writes.length, 1); assert.equal(f.writes[0].inputs.delivery_scope, 'full');
  assert.equal(f.writes[0].inputs.cleanup_branches, 'false');
});
for (const field of ['scope_base_sha', 'source_commit']) test(`same compiled plan ID with different verified ${field} is held instead of selecting the first scope`, async () => {
  const writes = [], failures = [], api = recorder(); api.core.setFailed = reason => failures.push(reason);
  const first = { owner: 'owner', repo: 'a', pr: 1, plan_id: id, plan_scope: 'source-delta', source_commit: source,
    refresh_plan: request(), head_sha: head, check_status: 'checks_failed', mergeable_state: 'dirty', active_review_thread_count: 0 };
  const other = { ...first, refresh_plan: { ...request(), [field]: 'f'.repeat(40) } };
  const result = await refreshStableCanaries({ ...api, context, expectedCanaries: candidates, enabled: true,
    cleanupBranches: false, canaries: [first, other] });
  writes.push(...api.writes); assert.equal(writes.length, 0); assert.equal(result.refresh_dispatched, 0);
  assert.ok(failures.some(reason => reason.includes('missing_or_mixed')));
});
test('actual Maint71 workflow caller uses the native report adapter rather than defaulting to full', async t => {
  const workflow = fs.readFileSync(path.join(__dirname, '../../workflows/maint-71-merge-sync-prs.yml'), 'utf8');
  const block = workflow.split('      - name: Refresh stale candidate bases')[1].split('      - name: Refresh stale delivery bases')[0];
  const script = block.split('          script: |\n')[1].split('\n').map(line => line.replace(/^ {12}/, '')).join('\n');
  const f = reportFixture(t, { scope: 'full' });
  const campaignSource = 'e'.repeat(40);
  Object.assign(f.row, { branch: 'sync/workflows-candidate', status: 'delivery_contract_blocked',
    next_command: 'refresh-candidate-from-exact-plan',
    refresh_plan: { plan_id: id, plan_scope: 'full', scope_base_sha: '', source_commit: campaignSource } });
  f.report.inputs.sync_hash = 'candidate';
  const getCommit = f.github.rest.repos.getCommit;
  f.github.rest.repos.getCommit = args => args.repo !== 'a' && args.ref === campaignSource
    ? { data: { sha: campaignSource } } : getCommit(args);
  const calls = [], saved = [], report = f.report;
  const load = name => name === 'fs' ? { writeFileSync: (file, value) => saved.push([file, JSON.parse(value)]), readFileSync: filename => JSON.stringify(filename.includes('report') ? report : { canaries: [{ repo: 'owner/a' }] }) }
    : name.includes('github-api-with-retry') ? { createTokenAwareRetry: async () => ({ withRetry: f.withRetry }) }
      : name.includes('sync_pr_merge_contract') ? require('../consumer_sync/sync_pr_merge_contract')
        : { dispatchCandidateRefreshFromReport: async args => {
          calls.push(args);
          return require('../consumer_sync/maint71_merge_sync_prs').dispatchCandidateRefreshFromReport(args);
        } };
  await new (Object.getPrototypeOf(async function () {}).constructor)('require', 'process', 'github', 'core', 'context', script)(
    load, { env: { TRUSTED_SYNC_ACTORS: 'stranske' } }, f.github, recorder().core, context);
  const persisted = { ...report, canary_refresh: {
    refresh_dispatched: 1, drainable: 1, held_plans: [id],
  } };
  assert.equal(f.writes.length, 1);
  assert.equal(f.writes[0].inputs.scope_head_sha, campaignSource);
  assert.equal(f.writes[0].inputs.expected_plan_id, id);
  assert.equal(saved.length, 1);
  assert.equal(saved[0][0], 'artifacts/sync-pr-merge-report.json');
  assert.deepEqual(saved[0][1], persisted);
  assert.equal(calls.length, 1); assert.deepEqual(calls[0].report, persisted);
  assert.deepEqual(calls[0].trustedActors, ['stranske']); assert.deepEqual(calls[0].expectedCanaries, ['owner/a']);
});


test('native refusal diagnostics retain only bounded allowlisted primitives and do not change unknown admission', async t => {
  const run = producer('source-delta', { run_attempt: 1 });
  const api = historyHarness(t, { runs: [run], receipt: { state: 'unknown',
    reason: 'native_scope_artifact_absent_or_ambiguous', source_commit: source,
    plan_id: id, plan_scope: 'source-delta', scope_base_sha: base,
    proof: { source_identity_bound: false, artifact_id: 3, raw: 'SECRET_PAYLOAD' },
    secret: 'SECRET_PAYLOAD' } });
  const state = await api.read();
  const { canaryRefreshDiagnostics, reportCanaryRefreshDiagnostics } = require('../consumer_sync/maint71_merge_sync_prs');
  const diagnostic = canaryRefreshDiagnostics(state);
  assert.equal(state.eligible, false); assert.equal(diagnostic.state, 'unknown');
  assert.equal(diagnostic.blocking_receipt.run_id, run.id);
  assert.equal(diagnostic.blocking_receipt.run_attempt, 1);
  assert.equal(diagnostic.blocking_receipt.reason_code, 'native_scope_artifact_absent_or_ambiguous');
  assert.equal(diagnostic.blocking_receipt.plan_id, id);
  assert.equal(diagnostic.inventory.unknown, 1); assert.equal(diagnostic.inventory.native_receipts, 1);
  const notices = [], summaries = [];
  await reportCanaryRefreshDiagnostics({ state, core: { notice: value => notices.push(value),
    summary: { addRaw(value) { summaries.push(value); return this; }, async write() {} } } });
  assert.match(notices[0], /canary-refresh-diagnostics:/);
  assert.match(summaries[0], /native_scope_artifact_absent_or_ambiguous/);
  assert.doesNotMatch(JSON.stringify({ diagnostic, notices, summaries }), /SECRET_PAYLOAD/);
  assert.equal(api.writes.length, 0);
});
test('arbitrary native API error text is never logged; bounded inventory and recovery report share diagnostics', async () => {
  const { refreshReceiptDiagnostic, canaryRefreshDiagnostics, dispatchCanaryRefresh } = require('../consumer_sync/maint71_merge_sync_prs');
  const receipt = refreshReceiptDiagnostic({ id: 1, run_attempt: 1, head_sha: head }, {
    state: 'unknown', reason: 'Bearer SECRET_PAYLOAD\n<script>', source_commit: 'SECRET_PAYLOAD',
    proof: { artifact_id: 'SECRET_PAYLOAD' } });
  assert.equal(receipt.reason_code, 'native_scope_read_failed');
  assert.doesNotMatch(JSON.stringify(receipt), /SECRET_PAYLOAD/);
  const runs = Array.from({ length: 20 }, (_, i) => ({ id: i + 1, refresh_unknown: true,
    refresh_receipt: { ...receipt, run_id: i + 1 } }));
  const state = { ...ready(), runs, run_id: 1, state: 'unknown', eligible: false };
  const diagnostic = canaryRefreshDiagnostics(state);
  assert.equal(diagnostic.refusals.length, 8); assert.equal(diagnostic.omitted_refusals, 12);
  const api = recorder(); await dispatchCanaryRefresh({ ...api, context, expectedCanaries: candidates, refreshState: state });
  assert.equal(api.writes.length, 0); assert.match(api.summaries.join(''), /native_scope_read_failed/);
});
test('noncanonical native plan preserves its refusal reason and UNKNOWN hold', async () => {
  const helper = require('../consumer_sync/maint71_merge_sync_prs');
  const run = producer('source-delta', { run_attempt: 1, refresh_unknown: true });
  run.refresh_receipt = helper.refreshReceiptDiagnostic(run, {
    state: 'unknown', reason: 'noncanonical_native_plan_json' });
  assert.equal(run.refresh_receipt.state, 'unknown');
  assert.equal(run.refresh_receipt.reason_code, 'noncanonical_native_plan_json');
  const state = { ...ready(), runs: [run], eligible: false, state: 'unknown', run_id: run.id };
  const api = recorder();
  await helper.dispatchCanaryRefresh({ ...api, context, expectedCanaries: candidates, refreshState: state });
  assert.equal(api.writes.length, 0);
  assert.match(api.summaries.join(''), /noncanonical_native_plan_json/);
});
test('parsed but uncertain effect disposition receives an explicit diagnostic code', () => {
  const { refreshReceiptDiagnostic } = require('../consumer_sync/maint71_merge_sync_prs');
  assert.equal(refreshReceiptDiagnostic(producer(), { state: 'unknown' }).reason_code,
    'native_scope_effect_disposition_unknown');
});

test('actual Maint68 guard emits structured blocking diagnostics while refusing mutation', async () => {
  const helper = require('../consumer_sync/maint71_merge_sync_prs');
  const run = producer('source-delta', { run_attempt: 1, refresh_unknown: true });
  run.refresh_receipt = helper.refreshReceiptDiagnostic(run, { state: 'unknown',
    reason: 'native_scope_phase_binding', source_commit: source, proof: { source_identity_bound: true } });
  const state = { ...ready(), eligible: false, state: 'unknown', run_id: run.id, runs: [run] };
  const outputs = {}, notices = [], summaries = [];
  const core = { notice: value => notices.push(value), setOutput: (key, value) => { outputs[key] = value; },
    summary: { addRaw(value) { summaries.push(value); return this; }, async write() {} } };
  const load = name => name === 'fs' ? { readFileSync: () => JSON.stringify(compiled) }
    : name.includes('github-api-with-retry') ? { createTokenAwareRetry: async () => ({ withRetry: () => assert.fail('no native IO needed') }) }
    : name.includes('maint71_merge_sync_prs') ? { ...helper, readCanaryRefreshState: async () => state }
    : { canaries: candidates.map(repo => ({ repo })) };
  const fn = new (Object.getPrototypeOf(async function () {}).constructor)('require', 'process', 'core', 'github', 'context', guardScript());
  await fn(load, { env: { PLAN_ID: id, PLAN_SCOPE: 'source-delta', SCOPE_BASE_SHA: base, SOURCE_COMMIT: source } }, core, {}, context);
  assert.equal(outputs.allowed, 'false');
  assert.ok(notices.some(value => value.includes('"reason_code":"native_scope_phase_binding"')));
  assert.ok(summaries.some(value => value.includes('"run_attempt":1')));
});

test('native positive bootstrap no-start records disposition without inventing a scoped plan', async t => {
  const api = historyHarness(t, { runs: [producer('source-delta', { run_attempt: 1, refresh_plan: undefined })],
    receipt: { state: 'not_started', reason: 'native_scope_bootstrap_not_started',
      proof: { run_id: 10, run_attempt: 1 } } });
  const state = await api.read();
  assert.equal(state.eligible, true); assert.equal(state.producer_succeeded, false);
  const run = state.runs.find(row => row.id === 10);
  assert.equal(run.refresh_not_started, true); assert.equal(run.refresh_plan, undefined);
  const diagnostic = require('../consumer_sync/maint71_merge_sync_prs').canaryRefreshDiagnostics(state);
  assert.equal(diagnostic.inventory.confirmed_not_started, 1);
  assert.equal(run.refresh_receipt.reason_code, 'native_scope_bootstrap_not_started');
  assert.equal(api.writes.length, 0);
});

test('API refusal diagnostic preserves only fixed operation and bounded status without secret-bearing error data', () => {
  const { refreshReceiptDiagnostic } = require('../consumer_sync/maint71_merge_sync_prs');
  const native = { state: 'unknown', reason: 'GET https://private/SECRET_TOKEN returned403',
    proof: { last_read: 'actions.getArtifact', http_status: 403,
      request: { headers: { authorization: 'Bearer SECRET_TOKEN' } } } };
  const result = refreshReceiptDiagnostic({ id: 1, run_attempt: 1 }, native);
  assert.equal(result.reason_code, 'native_scope_read_failed');
  assert.equal(result.last_read, 'actions.getArtifact'); assert.equal(result.http_status, 403);
  assert.doesNotMatch(JSON.stringify(result), /SECRET_TOKEN|authorization|private/);
  for (const status of [99, 600, 403.5, '403', null]) {
    const invalid = refreshReceiptDiagnostic({}, { ...native,
      proof: { last_read: 'actions.getArtifact?token=SECRET_TOKEN', http_status: status } });
    assert.equal(invalid.last_read, undefined); assert.equal(invalid.http_status, undefined);
    assert.doesNotMatch(JSON.stringify(invalid), /SECRET_TOKEN/);
  }
});

test('full-scope candidate refresh dispatches with the campaign source and plan id', async t => {
  const f = reportFixture(t, { scope: 'full' });
  const sourceReads = [], configReads = [];
  const getCommit = f.github.rest.repos.getCommit, getContent = f.github.rest.repos.getContent;
  f.github.rest.repos.getCommit = args => {
    if (args.repo === 'Workflows') sourceReads.push(args.ref);
    return args.repo === 'Workflows' && args.ref === 'main'
      ? { data: { sha: 'f'.repeat(40) } } : getCommit(args);
  };
  f.github.rest.repos.getContent = args => {
    configReads.push(args.ref);
    return getContent(args);
  };
  const result = await f.call();
  assert.equal(result.dispatched, true);
  assert.equal(result.sha, f.row.source_commit);
  assert.deepEqual(result.refresh_plan, { plan_id: f.row.plan_id, plan_scope: 'full',
    scope_base_sha: '', source_commit: f.row.source_commit });
  // Admission and digest comparisons must observe the same frozen source that
  // Maint 68 receives, even while the dispatch workflow runs from newer main.
  for (const reads of [sourceReads, configReads,
    payloads.readDeliveryPayload.mock.calls.map(call => call.arguments[0])]) {
    assert.ok(reads.length > 0);
    assert.deepEqual([...new Set(reads)], [f.row.source_commit]);
  }
  assert.equal(f.writes.length, 1);
  assert.deepEqual(f.writes[0].inputs, { phase: 'canary', delivery_scope: 'full',
    scope_head_sha: f.row.source_commit, expected_plan_id: f.row.plan_id, repos: candidates.join(','),
    dry_run: 'false', force: 'false', cleanup_branches: 'false',
    refresh_key: f.writes[0].inputs.refresh_key });
  assert.match(f.writes[0].inputs.refresh_key, /^[a-f0-9]{64}$/);
});
test('full-scope stable refresh dispatches the campaign source instead of newer main', async t => {
  const campaignSource = 'e'.repeat(40), mainSource = 'f'.repeat(40);
  const planId = `sha256:${'9'.repeat(64)}`;
  const sourceReads = [];
  t.mock.method(payloads, 'readDeliveryPayload', async sha => {
    sourceReads.push(sha);
    return { digest: 'digest', files: { 'owner/a': {} } };
  });
  const writes = [];
  const github = { rest: {
    actions: {
      listWorkflowRuns: async () => ({ data: { workflow_runs: [] } }),
      createWorkflowDispatch: async args => { writes.push(args); return { status: 204 }; },
    },
    repos: {
      getCommit: async ({ ref }) => ({ data: { sha: ref === campaignSource ? campaignSource : mainSource } }),
      getContent: async ({ ref }) => {
        sourceReads.push(ref);
        return { data: { content: Buffer.from(JSON.stringify({
          canaries: [{ repo: 'owner/a' }],
        })).toString('base64') } };
      },
    },
    pulls: { list: async () => ({ data: [] }) },
  } };
  const canary = { owner: 'owner', repo: 'a', pr: 4, plan_id: planId, plan_scope: 'full',
    scope_base_sha: '', source_commit: campaignSource, head_sha: head,
    check_status: 'checks_failed', mergeable_state: 'dirty', active_review_thread_count: 0 };
  const { core } = recorder();
  const result = await refreshStableCanaries({ withRetry: fn => fn(github), context, core,
    expectedCanaries: candidates, enabled: true, cleanupBranches: false, canaries: [canary] });
  assert.equal(result.refresh_dispatched, 1);
  assert.equal(writes.length, 1);
  assert.equal(writes[0].inputs.delivery_scope, 'full');
  assert.equal(writes[0].inputs.scope_head_sha, campaignSource);
  assert.equal(writes[0].inputs.expected_plan_id, planId);
  assert.match(writes[0].inputs.refresh_key, /^[a-f0-9]{64}$/);
  assert.ok(sourceReads.includes(campaignSource));
  assert.ok(!sourceReads.includes(mainSource));
  assert.equal(result.errors.length, 0);
});
test('full-scope stable refresh refuses mixed campaign sources before dispatch', async () => {
  const planId = `sha256:${'9'.repeat(64)}`;
  const writes = [], failures = [];
  const canary = sourceCommit => ({ owner: 'owner', repo: 'a', pr: 4, plan_id: planId, plan_scope: 'full',
    scope_base_sha: '', source_commit: sourceCommit, head_sha: head, check_status: 'checks_failed',
    mergeable_state: 'dirty', active_review_thread_count: 0 });
  const { core } = recorder();
  core.setFailed = reason => failures.push(reason);
  const result = await refreshStableCanaries({ withRetry: () => assert.fail('mixed sources must not read'),
    context, core, expectedCanaries: ['owner/a', 'owner/b'], enabled: true, cleanupBranches: false,
    canaries: [canary(source), { ...canary('e'.repeat(40)), repo: 'b' }] });
  assert.equal(writes.length, 0);
  assert.equal(result.refresh_dispatched, 0);
  assert.ok(failures.some(reason => reason.includes('canary_refresh_mixed_report_plans')));
});
for (const mixedSources of [false, true]) {
  test(`full-scope native candidates ${mixedSources ? 'refuse mixed sources with a named error' : 'share one campaign-bound refresh'}`, async t => {
    const fleet = ['owner/a', 'owner/b', 'owner/c'];
    const f = reportFixture(t, { scope: 'full', expectedCanaries: fleet });
    const nativePrs = { a: f.pr }, nativeCommits = { a: f.commitView };
    for (const repo of ['b', 'c']) {
      const candidateSource = mixedSources && repo === 'c' ? 'e'.repeat(40) : source;
      const pr = structuredClone(f.pr), commit = structuredClone(f.commitView);
      pr.head.repo.full_name = pr.base.repo.full_name = `owner/${repo}`;
      pr.body = pr.body.replaceAll('owner/a', `owner/${repo}`).replaceAll(source, candidateSource);
      commit.message = commit.message.replaceAll(source, candidateSource);
      nativePrs[repo] = pr; nativeCommits[repo] = commit;
      f.report.results.push({ ...f.row, repo, source_commit: candidateSource });
    }
    f.github.rest.pulls.get = async args => ({ data: nativePrs[args.repo] });
    const getCommit = f.github.rest.repos.getCommit;
    f.github.rest.repos.getCommit = async args => nativeCommits[args.repo]
      ? { data: { sha: nativeCommits[args.repo].sha, commit: nativeCommits[args.repo] } }
      : getCommit(args);
    if (mixedSources) {
      await assert.rejects(f.call(), { message: 'canary_refresh_mixed_report_plans' });
      assert.equal(f.writes.length, 0);
      assert.equal(f.report.canary_refresh, undefined);
    } else {
      await f.call();
      assert.equal(f.writes.length, 1);
      assert.equal(f.writes[0].inputs.repos, fleet.join(','));
      assert.equal(f.writes[0].inputs.scope_head_sha, source);
      assert.equal(f.writes[0].inputs.expected_plan_id, id);
      assert.match(f.writes[0].inputs.refresh_key, /^[a-f0-9]{64}$/);
      assert.equal(f.report.canary_refresh.refresh_dispatched, 1);
      assert.equal(f.report.canary_refresh.drainable, 3);
      assert.deepEqual(f.report.canary_refresh.held_plans, [id]);
    }
  });
}
test('delivery_contract_blocked with refresh-candidate-from-exact-plan is an eligible refresh request', async t => {
  const f = reportFixture(t, { scope: 'full' });
  const campaignPlan = `sha256:${'9'.repeat(64)}`;
  f.pr.body = f.pr.body.replaceAll(id, campaignPlan);
  f.commitView.message = f.commitView.message.replaceAll(id, campaignPlan);
  Object.assign(f.row, { branch: 'sync/workflows-candidate', status: 'delivery_contract_blocked',
    next_command: 'refresh-candidate-from-exact-plan',
    refresh_plan: { plan_id: campaignPlan, plan_scope: 'full', scope_base_sha: '', source_commit: 'e'.repeat(40) } });
  for (const field of ['plan_id', 'plan_scope', 'scope_base_sha', 'source_commit']) delete f.row[field];
  const desired = structuredClone(f.row.refresh_plan);
  const getCommit = f.github.rest.repos.getCommit;
  f.github.rest.repos.getCommit = args => args.repo !== 'a' && args.ref === 'e'.repeat(40)
    ? { data: { sha: 'e'.repeat(40) } } : getCommit(args);
  f.report.inputs.sync_hash = 'candidate';
  assert.equal(require('../consumer_sync/sync_pr_merge_contract').candidateRefreshDecision({ report: f.report }).eligible, true);
  const result = await f.call();
  assert.equal(result.dispatched, true);
  assert.equal(result.sha, desired.source_commit);
  assert.deepEqual(result.refresh_plan, desired);
  assert.equal(f.writes.length, 1);
  assert.deepEqual(f.writes[0].inputs, { phase: 'canary', delivery_scope: 'full',
    scope_head_sha: desired.source_commit, expected_plan_id: desired.plan_id,
    repos: candidates.join(','), dry_run: 'false', force: 'false', cleanup_branches: 'false',
    refresh_key: f.writes[0].inputs.refresh_key });
  assert.match(f.writes[0].inputs.refresh_key, /^[a-f0-9]{64}$/);
  assert.deepEqual(f.report.canary_refresh, { refresh_dispatched: 1, held_plans: [campaignPlan],
    drainable: 1 });
  assert.deepEqual(f.row.refresh_plan, desired, 'dispatch must preserve the requested identity');
});
for (const conflictingSource of [false, true]) {
  test(`mixed stale-base and identity-blocked requests ${conflictingSource ? 'refuse conflicting campaign sources' : 'share the exact campaign refresh'}`, async t => {
    const fleet = ['owner/a', 'owner/b', 'owner/c'];
    const f = reportFixture(t, { scope: 'full', expectedCanaries: fleet });
    const oldSource = 'e'.repeat(40), refreshedHead = '1'.repeat(40);
    const identityPr = structuredClone(f.pr), identityCommit = structuredClone(f.commitView);
    identityPr.number = 5;
    identityPr.head.sha = refreshedHead;
    identityPr.head.repo.full_name = identityPr.base.repo.full_name = 'owner/b';
    identityPr.body = identityPr.body.replaceAll('owner/a', 'owner/b')
      .replaceAll(source, oldSource).replaceAll(head, refreshedHead);
    identityCommit.sha = refreshedHead;
    identityCommit.message = identityCommit.message.replaceAll(source, oldSource);
    f.row.branch = 'sync/workflows-candidate';
    const identityRow = { owner: 'owner', repo: 'b', pr: 5, head_sha: refreshedHead,
      branch: 'sync/workflows-candidate', status: 'delivery_contract_blocked',
      reason: 'candidate_immutable_identity_mismatch', next_command: 'refresh-candidate-from-exact-plan',
      refresh_plan: { plan_id: id, plan_scope: 'full', scope_base_sha: '',
        source_commit: conflictingSource ? 'f'.repeat(40) : source } };
    f.report.inputs.sync_hash = 'campaign';
    f.report.results.push(identityRow, { owner: 'owner', repo: 'c', pr: 6,
      branch: 'sync/workflows-candidate', status: 'review_window_pending' });
    const prior = { refresh_dispatched: 2, drainable: 4, held_plans: [`sha256:${'8'.repeat(64)}`] };
    f.report.canary_refresh = structuredClone(prior);
    const subjects = [];
    f.github.rest.pulls.get = async args => {
      subjects.push(args.repo);
      assert.ok(['a', 'b'].includes(args.repo), 'reviewing canary is not a refresh request');
      return { data: args.repo === 'a' ? f.pr : identityPr };
    };
    const getCommit = f.github.rest.repos.getCommit;
    f.github.rest.repos.getCommit = async args => args.repo === 'b'
      ? { data: { sha: identityCommit.sha, commit: identityCommit } } : getCommit(args);
    const decision = require('../consumer_sync/sync_pr_merge_contract').candidateRefreshDecision({ report: f.report });
    assert.equal(decision.eligible, true);
    assert.deepEqual(decision.repositories, ['owner/a', 'owner/b']);
    if (conflictingSource) {
      await assert.rejects(f.call(), { message: 'canary_refresh_mixed_report_plans' });
      assert.equal(f.writes.length, 0);
      assert.deepEqual(f.report.canary_refresh, prior);
    } else {
      assert.equal((await f.call()).dispatched, true);
      assert.equal(f.writes.length, 1);
      assert.deepEqual(f.writes[0].inputs, { phase: 'canary', delivery_scope: 'full',
        scope_head_sha: source, expected_plan_id: id, repos: fleet.join(','),
        dry_run: 'false', force: 'false', cleanup_branches: 'false',
        refresh_key: f.writes[0].inputs.refresh_key });
      assert.match(f.writes[0].inputs.refresh_key, /^[a-f0-9]{64}$/);
      assert.deepEqual(f.report.canary_refresh, { refresh_dispatched: 3, drainable: 6,
        held_plans: [...prior.held_plans, id] });
    }
    assert.deepEqual(subjects, ['a', 'b']);
  });
}
for (const fault of ['unavailable campaign source', 'substituted campaign source']) {
  test(`exact-plan recovery refuses ${fault} without falling back to main`, async t => {
    const f = reportFixture(t, { scope: 'full' });
    const campaignSource = 'e'.repeat(40), mainSource = 'f'.repeat(40);
    Object.assign(f.row, { branch: 'sync/workflows-candidate', status: 'delivery_contract_blocked',
      reason: 'candidate_immutable_identity_mismatch', next_command: 'refresh-candidate-from-exact-plan',
      refresh_plan: { plan_id: id, plan_scope: 'full', scope_base_sha: '', source_commit: campaignSource } });
    f.report.inputs.sync_hash = 'candidate';
    const prior = { refresh_dispatched: 2, drainable: 4, held_plans: [id] };
    f.report.canary_refresh = structuredClone(prior);
    const sourceReads = [], getCommit = f.github.rest.repos.getCommit;
    f.github.rest.repos.getCommit = async args => {
      if (args.repo !== 'Workflows') return getCommit(args);
      sourceReads.push(args.ref);
      if (args.ref === campaignSource && fault === 'unavailable campaign source') {
        throw new Error('campaign source unavailable');
      }
      return { data: { sha: mainSource } };
    };
    const notices = [];
    t.mock.method(f.core, 'notice', line => notices.push(line));
    assert.equal(require('../consumer_sync/sync_pr_merge_contract').candidateRefreshDecision({ report: f.report }).eligible, true);
    await assert.rejects(f.call(), { message: fault === 'unavailable campaign source'
      ? 'campaign source unavailable' : 'canary_refresh_source_changed' });
    assert.deepEqual(sourceReads, [campaignSource]);
    assert.equal(f.writes.length, 0);
    assert.deepEqual(f.report.canary_refresh, prior);
    assert.ok(!notices.some(line => line.startsWith('candidate refresh receipt:')));
    assert.ok(!f.summaries.some(line => line.startsWith('candidate refresh receipt:')));
  });
}
test('exact-plan refresh dispatches after a later success retires an older cancellation', async t => {
  const f = reportFixture(t, { scope: 'full' });
  const now = Date.now();
  const title = (drift = '') => `Maint 68 canary full source=${source} candidates=owner/a dry=false${drift ? ` drift=${drift}` : ''}`;
  const run = (id, conclusion, at, drift = '') => producer('full', {
    id, conclusion, created_at: at, updated_at: at, run_started_at: at, display_title: title(drift),
  });
  const cancelledAt = new Date(now - 3 * 60 * 60 * 1000).toISOString();
  const successAt = new Date(now - 30 * 60 * 1000).toISOString();
  const history = [
    run(21, 'success', successAt, 'ab'.repeat(32)),
    run(20, 'cancelled', cancelledAt),
  ];
  f.github.rest.actions.listWorkflowRuns = async args => ({ data: {
    workflow_runs: args.status ? [] : history,
  } });
  const refreshed = await f.call();
  assert.equal(refreshed.dispatched, true);
  assert.equal(refreshed.state, 'requested');
  assert.equal(f.writes.length, 1);
  assert.equal(f.writes[0].inputs.scope_head_sha, source);
  assert.equal(f.writes[0].inputs.expected_plan_id, id);
  assert.match(f.writes[0].inputs.refresh_key, /^[a-f0-9]{64}$/);
  assert.equal(f.report.canary_refresh.refresh_dispatched, 1);
  assert.deepEqual(f.report.canary_refresh.held_plans, [id]);
  const accounted = structuredClone(f.report.canary_refresh);

  const freshCancel = new Date(now - 5 * 60 * 1000).toISOString();
  history.unshift(run(22, 'cancelled', freshCancel));
  const held = await f.call();
  assert.equal(held.dispatched, false);
  assert.equal(held.state, 'cancelled');
  assert.equal(f.writes.length, 1, 'a cancellation newer than the last success still holds the recovery key');
  assert.deepEqual(f.report.canary_refresh, accounted);
});
test('a guarded success that skipped mutation does not consume the recovery key', async t => {
  const f = reportFixture(t, { scope: 'full' });
  const now = Date.now();
  const iso = (ageMs) => new Date(now - ageMs).toISOString();
  const title = (drift = '') => `Maint 68 canary full source=${source} candidates=owner/a dry=false${drift ? ` drift=${drift}` : ''} guard=delivery-v1`;
  const run = (runId, conclusion, at, drift = '') => producer('full', {
    id: runId, conclusion, created_at: at, updated_at: at, run_started_at: at, display_title: title(drift),
  });
  const skippedDrift = 'ab'.repeat(32);
  const history = [
    run(30, 'success', iso(30 * 60 * 1000), skippedDrift),
    run(21, 'success', iso(2 * 60 * 60 * 1000)),
    run(20, 'cancelled', iso(3 * 60 * 60 * 1000)),
  ];
  f.github.rest.actions.listWorkflowRuns = async args => ({ data: {
    workflow_runs: args.status ? [] : history,
  } });
  f.github.paginate = async (_fn, params) => [{
    name: 'Prepare sync from manifest',
    steps: [{ name: 'Authorize canary payload mutation',
      conclusion: params.run_id === 30 ? 'skipped' : 'success' }],
  }];
  // The live campaign payload is unchanged, so a no-mutation success shares
  // the source key. It must not count as the receipt for its own drift.
  payloads.readDeliveryPayload.mock.mockImplementation(async () => null);
  const skipped = await require('../consumer_sync/maint71_merge_sync_prs').readCanaryRefreshState({
    withRetry: f.withRetry, context, expectedCanaries: candidates,
    planId: id, planScope: 'full', sourceSha: source, driftKey: skippedDrift,
  });
  assert.equal(skipped.producer_succeeded, false);
  assert.equal(skipped.eligible, true);
  assert.equal(skipped.state, 'unseen');
  const refreshed = await f.call();
  assert.equal(refreshed.dispatched, true);
  assert.equal(refreshed.sha, source);
  assert.equal(f.writes.length, 1);
  assert.equal(f.writes[0].inputs.scope_head_sha, source);
  assert.equal(f.writes[0].inputs.expected_plan_id, id);
  assert.equal(f.report.canary_refresh.refresh_dispatched, 1);

  history.unshift(run(31, 'cancelled', iso(5 * 60 * 1000)));
  const held = await f.call();
  assert.equal(held.dispatched, false);
  assert.equal(held.state, 'cancelled');
  // Run 31 authorized. A never-authorized cancellation is not a hold. Run 30's
  // skipped authorization must not retire this newer cancellation.
  assert.equal(f.writes.length, 1, 'a skipped authorization cannot retire a newer cancellation');
});
for (const historicalSource of ['campaign', 'newer main']) {
  test(`exact-plan recovery survives an unkeyed ${historicalSource} success and deduplicates its keyed receipt`, async t => {
    const f = reportFixture(t, { scope: 'full' });
    const campaignSource = 'e'.repeat(40), mainSource = 'f'.repeat(40);
    Object.assign(f.row, { branch: 'sync/workflows-candidate', status: 'delivery_contract_blocked',
      next_command: 'refresh-candidate-from-exact-plan',
      refresh_plan: { plan_id: id, plan_scope: 'full', scope_base_sha: '', source_commit: campaignSource } });
    f.report.inputs.sync_hash = 'candidate';
    const getCommit = f.github.rest.repos.getCommit;
    f.github.rest.repos.getCommit = args => args.repo === 'Workflows'
      ? { data: { sha: args.ref === 'main' ? mainSource : args.ref } } : getCommit(args);
    const priorSource = historicalSource === 'campaign' ? campaignSource : mainSource;
    const history = [producer('full', { id: 20,
      display_title: `Maint 68 canary full source=${priorSource} candidates=owner/a dry=false` })];
    f.github.rest.actions.listWorkflowRuns = async args => ({ data: {
      workflow_runs: args.status ? [] : history,
    } });

    const refreshed = await f.call();
    assert.equal(refreshed.dispatched, true, 'same rendered payload cannot satisfy a fresh recovery key');
    assert.equal(f.writes.length, 1);
    assert.equal(f.writes[0].inputs.scope_head_sha, campaignSource);
    assert.equal(f.writes[0].inputs.expected_plan_id, id);
    const refreshKey = f.writes[0].inputs.refresh_key;
    assert.match(refreshKey, /^[a-f0-9]{64}$/);
    const accounted = structuredClone(f.report.canary_refresh);
    assert.deepEqual(accounted, { refresh_dispatched: 1, drainable: 1, held_plans: [id] });

    history.unshift(producer('full', { id: 21,
      display_title: `Maint 68 canary full source=${campaignSource} candidates=owner/a dry=false drift=${refreshKey}` }));
    const repeated = await f.call();
    assert.equal(repeated.dispatched, false);
    assert.equal(repeated.producer_succeeded, true);
    assert.equal(f.writes.length, 1, 'a successful receipt for this recovery key prevents another dispatch');
    assert.deepEqual(f.report.canary_refresh, accounted, 'deduplication must not inflate drainable accounting');
  });
}
for (const [fault, change, error] of [
  ['closed candidate', f => { f.pr.state = 'closed'; }, 'canary_refresh_report_native_subject_changed'],
  ['draft candidate', f => { f.pr.draft = true; }, 'canary_refresh_report_native_subject_changed'],
  ['changed candidate head', f => { f.pr.head.sha = 'f'.repeat(40); }, 'canary_refresh_report_native_subject_changed'],
  ['untrusted candidate author', f => { f.pr.user.login = 'untrusted'; }, 'canary_refresh_report_native_subject_changed'],
  ['unsigned candidate head', f => { f.commitView.verification.verified = false; }, 'canary_refresh_native_head_unverified'],
]) {
  test(`exact-plan identity recovery refuses ${fault} before dispatch or accounting`, async t => {
    const f = reportFixture(t, { scope: 'full' });
    Object.assign(f.row, { branch: 'sync/workflows-candidate', status: 'delivery_contract_blocked',
      reason: 'candidate_immutable_identity_mismatch', next_command: 'refresh-candidate-from-exact-plan',
      refresh_plan: { plan_id: id, plan_scope: 'full', scope_base_sha: '', source_commit: 'e'.repeat(40) } });
    f.report.inputs.sync_hash = 'candidate';
    const prior = { refresh_dispatched: 2, drainable: 4, held_plans: [id] };
    f.report.canary_refresh = structuredClone(prior);
    change(f);
    assert.equal(require('../consumer_sync/sync_pr_merge_contract').candidateRefreshDecision({ report: f.report }).eligible, true);
    await assert.rejects(f.call(), { message: error });
    assert.equal(f.writes.length, 0);
    assert.deepEqual(f.report.canary_refresh, prior);
  });
}
for (const outcome of ['dispatched', 'writer-active', 'dispatch-failed']) {
  test(`three exact-plan identity blocks preserve campaign accounting when ${outcome}`, async t => {
    const fleet = ['owner/a', 'owner/b', 'owner/c'];
    const campaignSource = 'e'.repeat(40);
    const f = reportFixture(t, { scope: 'full', expectedCanaries: fleet });
    const notices = [];
    t.mock.method(f.core, 'notice', line => notices.push(line));
    const nativePrs = {};
    f.report.inputs.sync_hash = 'campaign';
    f.report.results = fleet.map(repository => {
      const repo = repository.split('/')[1], pr = structuredClone(f.pr);
      pr.head.repo.full_name = pr.base.repo.full_name = repository;
      pr.body = pr.body.replaceAll('owner/a', repository);
      nativePrs[repo] = pr;
      return { owner: 'owner', repo, pr: pr.number, head_sha: head,
        branch: 'sync/workflows-candidate', status: 'delivery_contract_blocked',
        reason: 'candidate_immutable_identity_mismatch',
        next_command: 'refresh-candidate-from-exact-plan',
        refresh_plan: { plan_id: id, plan_scope: 'full', scope_base_sha: '', source_commit: campaignSource } };
    });
    const prior = { refresh_dispatched: 2, drainable: 4, held_plans: [id], red: 3 };
    f.report.canary_refresh = structuredClone(prior);
    f.github.rest.pulls.get = async args => ({ data: nativePrs[args.repo] });
    f.github.rest.repos.getCommit = async args => ({ data: args.repo === 'Workflows'
      ? { sha: args.ref === campaignSource ? campaignSource : 'f'.repeat(40) }
      : { sha: head, commit: f.commitView } });
    if (outcome === 'writer-active') {
      f.github.rest.actions.listWorkflowRuns = async args => ({ data: {
        workflow_runs: args.status === 'in_progress'
          ? [producer('full', { status: 'in_progress', conclusion: null })] : [],
      } });
    }
    if (outcome === 'dispatch-failed') {
      f.github.rest.actions.createWorkflowDispatch = async () => {
        throw new Error('dispatch unavailable');
      };
    }
    const decision = require('../consumer_sync/sync_pr_merge_contract').candidateRefreshDecision({ report: f.report });
    assert.equal(decision.eligible, true);
    assert.deepEqual(decision.repositories, fleet);
    if (outcome === 'dispatch-failed') {
      await assert.rejects(f.call(), { message: 'dispatch unavailable' });
    } else {
      const result = await f.call();
      assert.equal(result.dispatched, outcome === 'dispatched');
      if (outcome === 'writer-active') assert.equal(result.state, 'writer-active');
    }
    if (outcome === 'dispatched') {
      assert.equal(f.writes.length, 1);
      assert.deepEqual(f.writes[0].inputs, { phase: 'canary', delivery_scope: 'full',
        scope_head_sha: campaignSource, expected_plan_id: id, repos: fleet.join(','),
        dry_run: 'false', force: 'false', cleanup_branches: 'false',
        refresh_key: f.writes[0].inputs.refresh_key });
      assert.match(f.writes[0].inputs.refresh_key, /^[a-f0-9]{64}$/);
      assert.deepEqual(f.report.canary_refresh, { ...prior, refresh_dispatched: 3, drainable: 7 });
      const receipt = `candidate refresh receipt: source_commit=${campaignSource} plan_id=${id} `
        + `refresh_dispatched=3 held_plans=${id} drainable=7`;
      assert.equal(notices.filter(line => line === receipt).length, 1);
      assert.equal(f.summaries.filter(line => line === `${receipt}\n`).length, 1);
    } else {
      assert.equal(f.writes.length, 0);
      assert.deepEqual(f.report.canary_refresh, prior);
      assert.ok(!notices.some(line => line.startsWith('candidate refresh receipt:')));
      assert.ok(!f.summaries.some(line => line.startsWith('candidate refresh receipt:')));
    }
  });
}
for (const fault of ['missing tuple', 'different plan', 'different scope', 'invalid source']) {
  test(`exact-plan recovery refuses ${fault} without a dispatch`, async t => {
    const f = reportFixture(t, { scope: 'full' });
    Object.assign(f.row, { status: 'delivery_contract_blocked', next_command: 'refresh-candidate-from-exact-plan',
      refresh_plan: { plan_id: id, plan_scope: 'full', scope_base_sha: '', source_commit: source } });
    if (fault === 'missing tuple') delete f.row.refresh_plan;
    if (fault === 'different plan') f.row.refresh_plan.plan_id = `sha256:${'e'.repeat(64)}`;
    if (fault === 'different scope') f.row.refresh_plan.plan_scope = 'source-delta';
    if (fault === 'invalid source') f.row.refresh_plan.source_commit = 'invalid';
    await assert.rejects(f.call()); assert.equal(f.writes.length, 0);
  });
}
test('full-scope report refuses mixed campaign sources before dispatch', async t => {
  const f = reportFixture(t, { scope: 'full' });
  Object.assign(f.row, { status: 'delivery_contract_blocked', next_command: 'refresh-candidate-from-exact-plan',
    refresh_plan: { plan_id: id, plan_scope: 'full', scope_base_sha: '', source_commit: source } });
  f.report.results.push({ ...f.row, refresh_plan: { ...f.row.refresh_plan, source_commit: 'e'.repeat(40) } });
  await assert.rejects(f.call(), /canary_refresh_mixed_report_plans/);
  assert.equal(f.writes.length, 0);
});
test('retained merge report is uploaded after candidate refresh writes accounting and before promotion', () => {
  const workflow = fs.readFileSync(path.join(__dirname, '../../workflows/maint-71-merge-sync-prs.yml'), 'utf8');
  const steps = workflow.split(/\n(?=      - name: )/);
  const at = name => steps.findIndex(step => step.startsWith(`      - name: ${name}\n`));
  const refresh = at('Refresh stale candidate bases'), upload = at('Upload sync PR merge report');
  const promote = at('Promote complete exact-plan canary evidence');
  assert.ok(refresh >= 0 && upload >= 0 && promote >= 0);
  assert.match(steps[refresh], /fs\.writeFileSync\('artifacts\/sync-pr-merge-report\.json'/);
  assert.ok(refresh < upload, 'upload must follow the refresh accounting write');
  assert.ok(upload < promote, 'promotion must follow the upload');
  assert.equal(steps.filter(step => /name: sync-pr-merge-and-canary-evidence\n/.test(step)).length, 1);
  assert.match(steps[upload], /id: merge_artifact\n\s+if: always\(\)/);
  assert.match(steps[promote], /steps\.merge_artifact\.outcome == 'success'/);
});

const canaryMainHead = 'f'.repeat(40);
const classicCi = 'Legacy / ci';
const rulesetGate = 'Ruleset / gate';
const classicBranchProtection = {
  required_status_checks: { contexts: [classicCi], checks: [] },
};
const rulesetOnly = {
  id: 1,
  enforcement: 'active',
  conditions: { ref_name: { include: ['~DEFAULT_BRANCH'], exclude: [] } },
  rules: [{ type: 'required_status_checks', parameters: {
    required_status_checks: [{ context: rulesetGate }],
  } }],
};
function standInGithub({
  branchProtection = 'missing', rulesets = [rulesetOnly], rulesetPages = null, checkRuns = [], statuses = [],
}) {
  const rulesetCalls = [];
  const client = {
    rest: {
      repos: {
        get: async () => ({ data: { default_branch: 'main' } }),
        getBranchProtection: async () => {
          if (branchProtection === 'missing') {
            const error = new Error('branch protection missing');
            error.status = 404;
            throw error;
          }
          if (branchProtection === 'forbidden') {
            const error = new Error('Resource not accessible by integration');
            error.status = 403;
            throw error;
          }
          return { data: branchProtection };
        },
        getCombinedStatusForRef: async () => ({ data: { statuses } }),
        getRepoRulesets: async (params) => {
          rulesetCalls.push(params);
          if (rulesetPages) {
            const pageIndex = (params.page || 1) - 1;
            const entry = rulesetPages[pageIndex];
            if (!entry) return { data: [] };
            return Array.isArray(entry) ? { data: entry } : entry;
          }
          const page = params.page || 1;
          if (page > 1) return { data: [] };
          return {
            data: rulesets.map((ruleset, index) => ({ id: ruleset.id ?? index + 1, ...ruleset })),
          };
        },
        getRepoRuleset: async ({ ruleset_id: rulesetId }) => {
          const allRulesets = rulesetPages
            ? rulesetPages.flatMap((entry) => (Array.isArray(entry) ? entry : entry.data || []))
            : rulesets;
          const ruleset = allRulesets.find((row) => (row.id ?? 1) === rulesetId);
          return { data: ruleset };
        },
      },
      git: { getRef: async () => ({ data: { object: { sha: canaryMainHead } } }) },
      checks: { listForRef: async () => ({ data: checkRuns }) },
    },
    paginate: async () => checkRuns,
  };
  return { withRetry: (fn) => fn(client), rulesetCalls };
}
const { buildCanaryStandInEvidenceForPromotion } = require('../consumer_sync/maint71_merge_sync_prs');
const standInArgs = (api, repository = 'owner/canary') => ({
  ...api,
  expectedCanaries: [repository],
  planId: id,
  planScope: 'full',
  scopeBaseSha: '',
  sourceCommit: source,
});

test('non-canary stand-in refuses promotion when classic checks pass but an applicable ruleset gate is pending', async () => {
  const api = standInGithub({
    branchProtection: classicBranchProtection,
    checkRuns: [{ name: classicCi, status: 'completed', conclusion: 'success' }],
    statuses: [{ context: rulesetGate, state: 'pending', description: 'queued' }],
  });
  await assert.rejects(() => buildCanaryStandInEvidenceForPromotion(standInArgs(api)),
    /non_canary_refresh_checks_not_green:owner\/canary/);
});

test('non-canary stand-in refuses promotion when a ruleset-required context is pending on the canary main head', async () => {
  const api = standInGithub({
    checkRuns: [{ name: 'Legacy / ci', status: 'completed', conclusion: 'success' }],
    statuses: [{ context: rulesetGate, state: 'pending', description: 'queued' }],
  });
  await assert.rejects(() => buildCanaryStandInEvidenceForPromotion(standInArgs(api)),
    /non_canary_refresh_checks_not_green:owner\/canary/);
});

test('non-canary stand-in refuses promotion when a ruleset-required context is absent on the exact canary main SHA', async () => {
  const api = standInGithub({
    checkRuns: [{ name: 'Legacy / ci', status: 'completed', conclusion: 'success' }],
    statuses: [],
  });
  await assert.rejects(() => buildCanaryStandInEvidenceForPromotion(standInArgs(api)),
    /non_canary_refresh_checks_not_green:owner\/canary/);
});

test('non-canary stand-in builds promotion evidence when ruleset-required checks are green on the exact canary main SHA', async () => {
  const api = standInGithub({
    checkRuns: [
      { name: 'Legacy / ci', status: 'completed', conclusion: 'success' },
      { name: rulesetGate, status: 'completed', conclusion: 'success' },
    ],
    statuses: [{ context: rulesetGate, state: 'success', description: 'ok' }],
  });
  const evidence = await buildCanaryStandInEvidenceForPromotion(standInArgs(api));
  assert.equal(evidence.results.length, 1);
  assert.equal(evidence.results[0].head_sha, canaryMainHead);
  assert.equal(evidence.results[0].evidence_source, 'no-change-canary');
});

test('non-canary stand-in builds promotion evidence when classic and applicable ruleset checks are green', async () => {
  const api = standInGithub({
    branchProtection: classicBranchProtection,
    checkRuns: [
      { name: classicCi, status: 'completed', conclusion: 'success' },
      { name: rulesetGate, status: 'completed', conclusion: 'success' },
    ],
    statuses: [{ context: rulesetGate, state: 'success', description: 'ok' }],
  });
  const evidence = await buildCanaryStandInEvidenceForPromotion(standInArgs(api));
  assert.equal(evidence.results.length, 1);
  assert.equal(evidence.results[0].head_sha, canaryMainHead);
});

test('non-canary stand-in rejects unreadable classic branch protection (403) even when rulesets are green', async () => {
  const api = standInGithub({
    branchProtection: 'forbidden',
    checkRuns: [{ name: rulesetGate, status: 'completed', conclusion: 'success' }],
  });
  await assert.rejects(() => buildCanaryStandInEvidenceForPromotion(standInArgs(api)),
    /non_canary_refresh_branch_protection_unreadable:owner\/canary/);
});

test('non-canary stand-in paginates all active rulesets across pages before evaluating checks', async () => {
  const pageOne = Array.from({ length: 100 }, (_, index) => ({
    id: index + 1,
    enforcement: 'active',
    conditions: { ref_name: { include: ['~DEFAULT_BRANCH'], exclude: [] } },
    rules: [],
  }));
  const pageTwoGate = 'PageTwo / gate';
  const pageTwo = [{
    id: 101,
    enforcement: 'active',
    conditions: { ref_name: { include: ['~DEFAULT_BRANCH'], exclude: [] } },
    rules: [{
      type: 'required_status_checks',
      parameters: { required_status_checks: [{ context: pageTwoGate }] },
    }],
  }];
  const missingPageTwo = standInGithub({
    rulesetPages: [pageOne, pageTwo],
    checkRuns: [{ name: rulesetGate, status: 'completed', conclusion: 'success' }],
  });
  await assert.rejects(() => buildCanaryStandInEvidenceForPromotion(standInArgs(missingPageTwo)),
    /non_canary_refresh_checks_not_green:owner\/canary/);
  assert.deepEqual(missingPageTwo.rulesetCalls.map((call) => call.page), [1, 2]);

  const greenPageTwo = standInGithub({
    rulesetPages: [pageOne, pageTwo],
    checkRuns: [{ name: pageTwoGate, status: 'completed', conclusion: 'success' }],
  });
  const evidence = await buildCanaryStandInEvidenceForPromotion(standInArgs(greenPageTwo));
  assert.equal(evidence.results.length, 1);
  assert.deepEqual(greenPageTwo.rulesetCalls.map((call) => call.page), [1, 2]);

  const linkPaged = standInGithub({
    rulesetPages: [
      {
        data: pageOne.slice(0, 30),
        headers: { link: '<https://api.github.com/repositories/1/rulesets?page=2>; rel="next"' },
      },
      { data: pageTwo, headers: {} },
    ],
    checkRuns: [],
  });
  await assert.rejects(() => buildCanaryStandInEvidenceForPromotion(standInArgs(linkPaged)),
    /non_canary_refresh_checks_not_green:owner\/canary/);
  assert.deepEqual(linkPaged.rulesetCalls.map((call) => call.page), [1, 2]);
});

test('non-canary stand-in evaluates both check run and legacy commit status when they share a required context name', async () => {
  const failingLegacy = standInGithub({
    checkRuns: [{ name: rulesetGate, status: 'completed', conclusion: 'success', completed_at: '2026-12-23T12:05:00Z' }],
    statuses: [{ context: rulesetGate, state: 'failure', description: 'status failed', updated_at: '2026-12-23T12:00:00Z' }],
  });
  await assert.rejects(() => buildCanaryStandInEvidenceForPromotion(standInArgs(failingLegacy)),
    /non_canary_refresh_checks_not_green:owner\/canary/);

  const pendingLegacy = standInGithub({
    checkRuns: [{ name: rulesetGate, status: 'completed', conclusion: 'success', completed_at: '2026-12-23T12:05:00Z' }],
    statuses: [{ context: rulesetGate, state: 'pending', description: 'status pending', updated_at: '2026-12-23T12:00:00Z' }],
  });
  await assert.rejects(() => buildCanaryStandInEvidenceForPromotion(standInArgs(pendingLegacy)),
    /non_canary_refresh_checks_not_green:owner\/canary/);

  const failingCheck = standInGithub({
    checkRuns: [{ name: rulesetGate, status: 'completed', conclusion: 'failure', completed_at: '2026-12-23T12:00:00Z' }],
    statuses: [{ context: rulesetGate, state: 'success', description: 'status green', updated_at: '2026-12-23T12:05:00Z' }],
  });
  await assert.rejects(() => buildCanaryStandInEvidenceForPromotion(standInArgs(failingCheck)),
    /non_canary_refresh_checks_not_green:owner\/canary/);

  const bothGreen = standInGithub({
    checkRuns: [{ name: rulesetGate, status: 'completed', conclusion: 'success' }],
    statuses: [{ context: rulesetGate, state: 'success', description: 'ok' }],
  });
  const evidence = await buildCanaryStandInEvidenceForPromotion(standInArgs(bothGreen));
  assert.equal(evidence.results.length, 1);
  assert.equal(evidence.results[0].head_sha, canaryMainHead);
});

const { readCanaryRefreshState, selectReconciliationTargets } = require('../consumer_sync/maint71_merge_sync_prs');
function fullScopeRefreshHarness(t, {
  runs = [],
  active = [],
  payloadBySha = {},
  canaryConfigByRef = {},
  jobsByRunId = {},
  openCandidatePrsByRepo = {},
  expectedCanaries = ['owner/canary'],
  registeredRepositories = ['owner/canary', 'owner/lms'],
  sourceSha = source,
} = {}) {
  const payloadReads = [];
  const payloadRepositoryArgs = [];
  t.mock.method(payloads, 'readDeliveryPayload', async (sha, repositories) => {
    assert.deepEqual([...repositories].sort(), [...registeredRepositories].sort());
    payloadReads.push(sha);
    payloadRepositoryArgs.push([...repositories]);
    if (!payloadBySha[sha]) throw new Error(`missing payload for ${sha}`);
    return payloadBySha[sha];
  });
  const client = {
    rest: {
      repos: {
        getCommit: async () => ({ data: { sha: sourceSha } }),
        getContent: async ({ ref }) => {
          const repos = canaryConfigByRef[ref] || expectedCanaries;
          return {
            data: {
              content: Buffer.from(JSON.stringify({
                canaries: repos.map((repo) => ({ repo })),
              })).toString('base64'),
            },
          };
        },
      },
      actions: {
        listWorkflowRuns: async ({ status }) => ({
          data: {
            workflow_runs: status ? active.filter((row) => row.status === status) : runs,
          },
        }),
        listJobsForWorkflowRun: () => {},
      },
      pulls: {
        list: async ({ owner, repo }) => ({
          data: openCandidatePrsByRepo[`${owner}/${repo}`] || [],
        }),
        get: async ({ owner, repo, pull_number: pullNumber }) => {
          const match = (openCandidatePrsByRepo[`${owner}/${repo}`] || [])
            .find((row) => row.number === pullNumber);
          return { data: match || { number: pullNumber, state: 'open', body: '', head: { sha: 'd'.repeat(40) } } };
        },
      },
    },
    paginate: async (_method, params) => jobsByRunId[params.run_id] || [
      { steps: [{ name: 'Authorize canary payload mutation', conclusion: 'success' }] },
    ],
  };
  return {
    payloadReads,
    payloadRepositoryArgs,
    read: (extra = {}) => readCanaryRefreshState({
      withRetry: (fn) => fn(client),
      context,
      expectedCanaries,
      registeredRepositories,
      planScope: 'full',
      sourceSha,
      ...extra,
    }),
  };
}

function fullScopeRun(sha, extra = {}) {
  return {
    id: 501,
    head_branch: 'main',
    head_sha: sha,
    status: 'completed',
    conclusion: 'success',
    run_started_at: '2026-12-22T05:00:00Z',
    created_at: '2026-12-22T05:00:00Z',
    updated_at: '2026-12-22T05:05:00Z',
    display_title: `Maint 68 canary auto source=${sha} candidates=* dry=false guard=delivery-v1`,
    ...extra,
  };
}

test('readCanaryRefreshState enables non_canary_promote against an older successful full-scope baseline when only a non-canary payload changed', async (t) => {
  const baselinePayload = {
    digest: `sha256:${'1'.repeat(64)}`,
    files: {
      'owner/canary': { '.github/workflows/ci.yml': { content: 'canary-v1' } },
      'owner/lms': { '.github/workflows/agents-guard.yml': { content: 'lms-v1' } },
    },
  };
  const currentPayload = {
    digest: `sha256:${'2'.repeat(64)}`,
    files: {
      'owner/canary': { '.github/workflows/ci.yml': { content: 'canary-v1' } },
      'owner/lms': { '.github/workflows/agents-guard.yml': { content: 'lms-v2' } },
    },
  };
  const harness = fullScopeRefreshHarness(t, {
    runs: [fullScopeRun(base)],
    payloadBySha: { [base]: baselinePayload, [source]: currentPayload },
  });
  const state = await harness.read();
  assert.equal(state.eligible, true);
  assert.equal(state.unchanged_since, undefined);
  assert.equal(state.non_canary_promote, true);
  assert.deepEqual(state.delivery_repositories, ['owner/lms']);
  assert.equal(state.prior_delivered_source, base);
  assert.equal(state.canary_digest_unchanged, true);
  assert.equal(state.changed_repository_count, 1);
  assert.equal(state.delivery_repository_count, 1);

  const driftRecovery = await harness.read({ driftKey: 'observed-canary-refresh' });
  assert.equal(driftRecovery.eligible, true);
  assert.equal(driftRecovery.non_canary_promote, undefined);
  assert.equal(driftRecovery.delivery_repositories, undefined);
});

test('readCanaryRefreshState keeps canary phase and reports truthful phase delivery counts when a canary changes or is open', async (t) => {
  const canaries = ['owner/canary-a', 'owner/canary-b', 'owner/canary-c'];
  const fleet = [...canaries, 'owner/lms', 'owner/unchanged'];
  const baselinePayload = {
    digest: `sha256:${'1'.repeat(64)}`,
    files: {
      'owner/canary-a': { '.github/workflows/ci.yml': { content: 'canary-v1' } },
      'owner/canary-b': { '.github/workflows/ci.yml': { content: 'canary-v1' } },
      'owner/canary-c': { '.github/workflows/ci.yml': { content: 'canary-v1' } },
      'owner/lms': { '.github/workflows/agents-guard.yml': { content: 'lms-v1' } },
      'owner/unchanged': { '.github/workflows/ci.yml': { content: 'u-v1' } },
    },
  };
  const canaryAndNonCanaryPayload = {
    digest: `sha256:${'2'.repeat(64)}`,
    files: {
      ...baselinePayload.files,
      'owner/canary-a': { '.github/workflows/ci.yml': { content: 'canary-v2' } },
      'owner/lms': { '.github/workflows/agents-guard.yml': { content: 'lms-v2' } },
    },
  };
  const harness = fullScopeRefreshHarness(t, {
    runs: [fullScopeRun(base)],
    expectedCanaries: canaries,
    registeredRepositories: fleet,
    payloadBySha: { [base]: baselinePayload, [source]: canaryAndNonCanaryPayload },
  });
  const state = await harness.read();
  assert.equal(state.eligible, true);
  assert.equal(state.prior_delivered_source, base);
  assert.equal(state.non_canary_promote, undefined);
  assert.equal(state.delivery_repositories, undefined);
  assert.equal(state.changed_repository_count, 2);
  assert.equal(state.delivery_repository_count, 3, 'canary phase delivers to all 3 configured canaries');

  const nonCanaryOnlyPayload = {
    digest: `sha256:${'3'.repeat(64)}`,
    files: {
      ...baselinePayload.files,
      'owner/lms': { '.github/workflows/agents-guard.yml': { content: 'lms-v2' } },
    },
  };
  const openCanaryHarness = fullScopeRefreshHarness(t, {
    runs: [fullScopeRun(base)],
    expectedCanaries: canaries,
    registeredRepositories: fleet,
    payloadBySha: { [base]: baselinePayload, [source]: nonCanaryOnlyPayload },
    openCandidatePrsByRepo: {
      'owner/canary-a': [{
        number: 41,
        state: 'open',
        head: { ref: 'sync/workflows-candidate', sha: 'd'.repeat(40) },
        body: '',
      }],
    },
  });
  const openCanaryState = await openCanaryHarness.read();
  assert.equal(openCanaryState.eligible, true);
  assert.equal(openCanaryState.non_canary_promote, undefined, 'open unmerged canary PR blocks non_canary_promote');
  assert.equal(openCanaryState.delivery_repositories, undefined);
  assert.equal(openCanaryState.changed_repository_count, 1);
  assert.equal(openCanaryState.delivery_repository_count, 3);
});

test('readCanaryRefreshState does not self-compare or enable non_canary_promote when verified delivery history is absent', async (t) => {
  const currentPayload = {
    digest: `sha256:${'2'.repeat(64)}`,
    files: {
      'owner/canary': { '.github/workflows/ci.yml': { content: 'canary-v1' } },
      'owner/lms': { '.github/workflows/agents-guard.yml': { content: 'lms-v2' } },
    },
  };
  const harness = fullScopeRefreshHarness(t, {
    runs: [],
    payloadBySha: { [source]: currentPayload },
  });
  const state = await harness.read();
  assert.equal(state.eligible, true);
  assert.equal(state.unchanged_since, undefined);
  assert.equal(state.prior_delivered_source, undefined);
  assert.equal(state.non_canary_promote, undefined);
  assert.equal(state.delivery_repositories, undefined);
  assert.deepEqual(harness.payloadReads, [source]);
});

test('readCanaryRefreshState ignores un-authorized guarded and incompatible-canary runs when selecting the prior delivered baseline', async (t) => {
  const olderSha = 'e'.repeat(40);
  const skippedSha = 'c'.repeat(40);
  const baselinePayload = {
    digest: `sha256:${'1'.repeat(64)}`,
    files: {
      'owner/canary': { '.github/workflows/ci.yml': { content: 'canary-v1' } },
      'owner/lms': { '.github/workflows/agents-guard.yml': { content: 'lms-v1' } },
    },
  };
  const currentPayload = {
    digest: `sha256:${'2'.repeat(64)}`,
    files: {
      'owner/canary': { '.github/workflows/ci.yml': { content: 'canary-v1' } },
      'owner/lms': { '.github/workflows/agents-guard.yml': { content: 'lms-v2' } },
    },
  };
  const incompatibleRun = fullScopeRun(base, { id: 601, run_started_at: '2026-12-22T06:00:00Z' });
  const unAuthorizedRun = fullScopeRun(skippedSha, { id: 602, run_started_at: '2026-12-22T07:00:00Z' });
  const absentHarness = fullScopeRefreshHarness(t, {
    runs: [unAuthorizedRun, incompatibleRun],
    payloadBySha: { [source]: currentPayload, [base]: baselinePayload, [skippedSha]: currentPayload },
    canaryConfigByRef: { [base]: ['owner/other-canary'] },
    jobsByRunId: {
      602: [{ steps: [{ name: 'Authorize canary payload mutation', conclusion: 'skipped' }] }],
    },
  });
  const absent = await absentHarness.read();
  assert.equal(absent.eligible, true);
  assert.equal(absent.prior_delivered_source, undefined);
  assert.equal(absent.non_canary_promote, undefined);
  assert.equal(absent.delivery_repositories, undefined);
  assert.deepEqual(absentHarness.payloadReads, [source]);

  const verifiedOlderRun = fullScopeRun(olderSha, { id: 600, run_started_at: '2026-12-21T05:00:00Z' });
  const recoveredHarness = fullScopeRefreshHarness(t, {
    runs: [unAuthorizedRun, incompatibleRun, verifiedOlderRun],
    payloadBySha: { [source]: currentPayload, [olderSha]: baselinePayload },
    canaryConfigByRef: { [base]: ['owner/other-canary'] },
    jobsByRunId: {
      602: [{ steps: [{ name: 'Authorize canary payload mutation', conclusion: 'skipped' }] }],
    },
  });
  const recovered = await recoveredHarness.read();
  assert.equal(recovered.eligible, true);
  assert.equal(recovered.prior_delivered_source, olderSha);
  assert.equal(recovered.non_canary_promote, true);
  assert.deepEqual(recovered.delivery_repositories, ['owner/lms']);
});

test('readCanaryRefreshState skips without non_canary_promote when the full-scope digest is unchanged since the prior delivered run', async (t) => {
  const unchangedPayload = {
    digest: `sha256:${'1'.repeat(64)}`,
    files: {
      'owner/canary': { '.github/workflows/ci.yml': { content: 'canary-v1' } },
      'owner/lms': { '.github/workflows/agents-guard.yml': { content: 'lms-v1' } },
    },
  };
  const harness = fullScopeRefreshHarness(t, {
    runs: [fullScopeRun(base)],
    payloadBySha: { [base]: unchangedPayload, [source]: unchangedPayload },
  });
  const state = await harness.read();
  assert.equal(state.eligible, false);
  assert.equal(state.producer_succeeded, true);
  assert.equal(state.unchanged_since, base);
  assert.equal(state.non_canary_promote, undefined);
  assert.equal(state.changed_repository_count, 0);
  assert.equal(state.delivery_repository_count, 0);
});

test('actual workflow guard forwards stand-in promotion evidence to sync and reconcile and respects explicit REQUESTED_REPOS', async () => {
  const workflowText = fs.readFileSync(
    path.join(__dirname, '../../workflows/maint-68-sync-consumer-repos.yml'),
    'utf8',
  );
  assert.match(
    workflowText,
    /canary_evidence_json:\s+\$\{\{\s*steps\.refresh\.outputs\.canary_evidence_json\s*\}\}/,
  );
  const downstreamMatches = workflowText.match(
    /CANARY_EVIDENCE_JSON:\s+\$\{\{\s*needs\.prepare\.outputs\.canary_evidence_json \|\| inputs\.canary_evidence_json \|\| ''\s*\}\}/g,
  );
  assert.equal(
    downstreamMatches?.length,
    2,
    'both sync and reconcile jobs must receive stand-in canary_evidence_json from prepare',
  );

  const standInEvidence = {
    schema: 'workflows.consumer-sync-canary-evidence/v1',
    version: 1,
    results: [{ repo: 'owner/a', evidence_source: 'no-change-canary' }],
  };
  const fn = new (Object.getPrototypeOf(async function () {}).constructor)(
    'require',
    'process',
    'core',
    'github',
    'context',
    guardScript(),
  );
  const runGuard = async (requestedRepos) => {
    const outputs = {};
    let standInCalls = 0;
    const load = (name) =>
      name === 'fs'
        ? { readFileSync: () => JSON.stringify(compiled) }
        : name.includes('github-api-with-retry')
          ? { createTokenAwareRetry: async () => ({ withRetry: async (op) => op({}) }) }
          : name.includes('maint71_merge_sync_prs')
            ? {
              ...require('../consumer_sync/maint71_merge_sync_prs'),
              preserveFrozenCanaryRefresh: async () => ({ redirected: false }),
              readCanaryRefreshState: async () => ({
                eligible: true,
                state: 'unseen',
                non_canary_promote: true,
                delivery_repositories: ['owner/lms'],
                changed_repository_count: 1,
                delivery_repository_count: 1,
              }),
              reportCanaryRefreshDiagnostics: async () => {},
              buildCanaryStandInEvidenceForPromotion: async () => {
                standInCalls += 1;
                return standInEvidence;
              },
            }
            : { canaries: candidates.map((repo) => ({ repo })) };
    const core = {
      notice() {},
      setOutput: (key, value) => {
        outputs[key] = value;
      },
      summary: { addRaw() { return this; }, async write() {} },
    };
    await fn(
      load,
      {
        env: {
          PLAN_ID: id,
          PLAN_SCOPE: 'full',
          SCOPE_BASE_SHA: '',
          SOURCE_COMMIT: source,
          REQUESTED_REPOS: requestedRepos,
          REGISTERED_CONSUMER_REPOS: 'owner/a\nowner/lms\n',
          GITHUB_RUN_ATTEMPT: '1',
        },
      },
      core,
      {},
      { ...context, runId: 1 },
    );
    return { outputs, standInCalls };
  };

  const unfiltered = await runGuard('');
  assert.equal(unfiltered.standInCalls, 1);
  assert.equal(unfiltered.outputs.allowed, 'true');
  assert.equal(unfiltered.outputs.phase_override, 'promote');
  assert.equal(unfiltered.outputs.repos_override, 'owner/lms');
  assert.equal(unfiltered.outputs.canary_evidence_json, JSON.stringify(standInEvidence));

  const explicit = await runGuard('owner/a');
  assert.equal(explicit.standInCalls, 0);
  assert.equal(explicit.outputs.allowed, 'true');
  assert.equal(explicit.outputs.phase_override, undefined);
  assert.equal(explicit.outputs.repos_override, undefined);
  assert.equal(explicit.outputs.canary_evidence_json, undefined);
});

function workflowStepScript(workflowFile, stepName) {
  const text = fs.readFileSync(path.join(__dirname, '../../workflows', workflowFile), 'utf8');
  const start = text.indexOf(`      - name: ${stepName}\n`);
  assert.ok(start >= 0, `missing step: ${stepName}`);
  const lines = text.slice(start).split('\n');
  const at = lines.findIndex((line) => /^\s+script: \|$/.test(line));
  assert.ok(at >= 0, `missing script block in ${stepName}`);
  const script = [];
  const indent = lines[at].match(/^\s*/)[0].length + 2;
  for (const line of lines.slice(at + 1)) {
    if (line.trim() && !line.startsWith(' '.repeat(indent))) break;
    script.push(line.slice(indent));
  }
  return { text: text.slice(start), script: script.join('\n') };
}

test('exact production fixture carries narrowed non-canary roster and stand-in evidence end to end through Maint 68 and Maint 71 without widening to fleet', async (t) => {
  const { execFileSync } = require('node:child_process');
  const os = require('node:os');
  const { selectMaint71ContinuationRepos } = require('../consumer_sync/sync_dependency_campaign');
  const canaries = ['owner/canary-a', 'owner/canary-b'];
  const changedNonCanary = 'owner/lms';
  const unchangedNonCanaries = ['owner/unchanged-1', 'owner/unchanged-2'];
  const registeredRepositories = [...canaries, changedNonCanary, ...unchangedNonCanaries];
  const planId = `sha256:${'4'.repeat(64)}`;
  const baselinePayload = {
    digest: `sha256:${'1'.repeat(64)}`,
    files: Object.fromEntries(registeredRepositories.map((repo) => [
      repo,
      repo === changedNonCanary
        ? { '.github/workflows/agents-guard.yml': { content: 'guard-v1' } }
        : { '.github/workflows/ci.yml': { content: 'ci-v1' } },
    ])),
  };
  const currentPayload = {
    digest: `sha256:${'2'.repeat(64)}`,
    files: {
      ...baselinePayload.files,
      [changedNonCanary]: { '.github/workflows/agents-guard.yml': { content: 'guard-v2' } },
    },
  };
  const refreshHarness = fullScopeRefreshHarness(t, {
    runs: [fullScopeRun(base)],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: { [base]: baselinePayload, [source]: currentPayload },
  });
  const refreshState = await refreshHarness.read();
  assert.equal(refreshState.eligible, true);
  assert.equal(refreshState.non_canary_promote, true);
  assert.deepEqual(refreshState.delivery_repositories, [changedNonCanary]);
  assert.equal(refreshState.changed_repository_count, 1);
  assert.equal(refreshState.delivery_repository_count, 1);

  const standInApi = standInGithub({
    branchProtection: classicBranchProtection,
    checkRuns: [
      { name: classicCi, status: 'completed', conclusion: 'success' },
      { name: rulesetGate, status: 'completed', conclusion: 'success' },
    ],
    statuses: [{ context: rulesetGate, state: 'success', description: 'ok' }],
  });

  const guardFn = new (Object.getPrototypeOf(async function () {}).constructor)(
    'require', 'process', 'core', 'github', 'context', guardScript(),
  );
  const guardOutputs = {};
  const guardNotices = [];
  const guardLoad = (name) =>
    name === 'fs'
      ? { readFileSync: () => JSON.stringify(compiled) }
      : name.includes('github-api-with-retry')
        ? { createTokenAwareRetry: async () => ({ withRetry: standInApi.withRetry }) }
        : name.includes('maint71_merge_sync_prs')
          ? {
            ...require('../consumer_sync/maint71_merge_sync_prs'),
            preserveFrozenCanaryRefresh: async () => ({ redirected: false }),
            readCanaryRefreshState: async (args) => {
              assert.deepEqual([...args.registeredRepositories].sort(), [...registeredRepositories].sort());
              return refreshState;
            },
            reportCanaryRefreshDiagnostics: async () => {},
          }
          : { canaries: canaries.map((repo) => ({ repo })) };
  await guardFn(
    guardLoad,
    {
      env: {
        PLAN_ID: planId,
        PLAN_SCOPE: 'full',
        SCOPE_BASE_SHA: '',
        SOURCE_COMMIT: source,
        REQUESTED_REPOS: '',
        REGISTERED_CONSUMER_REPOS: `${registeredRepositories.join('\n')}\n`,
        GITHUB_RUN_ATTEMPT: '1',
      },
    },
    {
      notice: (msg) => guardNotices.push(msg),
      setOutput: (key, value) => { guardOutputs[key] = value; },
      summary: { addRaw() { return this; }, async write() {} },
    },
    {},
    { ...context, runId: 901 },
  );
  assert.equal(guardOutputs.allowed, 'true');
  assert.equal(guardOutputs.phase_override, 'promote');
  assert.equal(guardOutputs.repos_override, changedNonCanary);
  const emittedEvidence = JSON.parse(guardOutputs.canary_evidence_json);
  assert.deepEqual(emittedEvidence.results.map((row) => row.repo), canaries);
  assert.ok(guardNotices.some((line) => line.includes('changed repos 1; deliver 1')));

  // Exercise the real Python phase selector with the guard's exact outputs.
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint68-e2e-'));
  t.after(() => fs.rmSync(tmpDir, { recursive: true, force: true }));
  const planPath = path.join(tmpDir, 'manifest.json');
  const canariesPath = path.join(tmpDir, 'canaries.json');
  const outPath = path.join(tmpDir, 'phase.json');
  fs.writeFileSync(planPath, JSON.stringify({
    schema: 'workflows.consumer-sync-plan/v1',
    version: 1,
    plan_id: planId,
    manifest_sha256: `sha256:${'5'.repeat(64)}`,
    entries: [{ target: '.github/workflows/agents-guard.yml', include_repos: [changedNonCanary] }],
    removals: [],
  }));
  fs.writeFileSync(canariesPath, JSON.stringify({
    schema: 'workflows.consumer-sync-canaries/v1',
    version: 1,
    canaries: canaries.map((repo) => ({ repo, capabilities: ['standard'] })),
  }));
  execFileSync('python3', [
    path.join(__dirname, '../../../scripts/select_consumer_sync_phase.py'),
    '--plan', planPath,
    '--phase', guardOutputs.phase_override,
    '--registered-repos', registeredRepositories.join(','),
    '--selected-repos', guardOutputs.repos_override,
    '--canaries', canariesPath,
    '--canary-evidence-json', guardOutputs.canary_evidence_json,
    '--output', outPath,
  ], { encoding: 'utf8' });
  const phaseSelection = JSON.parse(fs.readFileSync(outPath, 'utf8'));
  assert.equal(phaseSelection.phase, 'promote');
  assert.equal(phaseSelection.promotion_allowed, true);
  assert.deepEqual(phaseSelection.matrix.repo, [changedNonCanary]);

  // Exercise the real Maint 68 Dispatch Maint 71 step with the narrowed roster.
  const { text: dispatchText, script: dispatchScript } = workflowStepScript(
    'maint-68-sync-consumer-repos.yml',
    'Dispatch Maint 71 for the generated lane',
  );
  assert.match(dispatchText, /REPOS_OVERRIDE: \$\{\{ needs\.prepare\.outputs\.repos_override \}\}/);
  const dispatches = [];
  const dispatchClient = {
    rest: { actions: { createWorkflowDispatch: async (args) => dispatches.push(args) } },
  };
  const dispatchFn = new (Object.getPrototypeOf(async function () {}).constructor)(
    'require', 'process', 'context', 'core', 'github', dispatchScript,
  );
  const runDispatch = async (envOverrides) => {
    dispatches.length = 0;
    const notices = [];
    await dispatchFn(
      () => ({ createTokenAwareRetry: async () => ({ withRetry: (fn) => fn(dispatchClient) }) }),
      {
        env: {
          SYNC_PHASE: 'promote',
          CLEANUP_BRANCHES_INPUT: 'true',
          PLAN_ID: planId,
          PLAN_SCOPE: 'full',
          SCOPE_BASE_SHA: '',
          SOURCE_COMMIT: source,
          CANARY_BASELINE_EVIDENCE_JSON: '',
          CAMPAIGN_NO_CHANGE_EVIDENCE_JSON: '{"schema":"workflows.consumer-sync-no-change-evidence/v1","version":1,"results":[]}',
          REPOS_OVERRIDE: '',
          REQUESTED_REPOS_INPUT: '',
          PRIOR_CAMPAIGN_NO_CHANGE_EVIDENCE_JSON: '',
          REGISTERED_CONSUMER_REPOS: `${registeredRepositories.join('\n')}\nstranske/Collab-Admin\n`,
          ...envOverrides,
        },
      },
      { repo: { owner: 'stranske', repo: 'Workflows' }, payload: { repository: { default_branch: 'main' } } },
      { notice: (msg) => notices.push(msg) },
      dispatchClient,
    );
    return { dispatches: [...dispatches], notices };
  };

  const narrowed = await runDispatch({ REPOS_OVERRIDE: guardOutputs.repos_override });
  assert.equal(narrowed.dispatches.length, 1);
  assert.equal(narrowed.dispatches[0].workflow_id, 'maint-71-merge-sync-prs.yml');
  assert.equal(narrowed.dispatches[0].inputs.active_sync_hash, 'delivery');
  assert.equal(narrowed.dispatches[0].inputs.repos, changedNonCanary);
  assert.equal(narrowed.dispatches[0].inputs.campaign_no_change_evidence_json, undefined);
  assert.deepEqual(JSON.parse(narrowed.dispatches[0].inputs.immutable_handoff_json), {
    plan_id: planId, plan_scope: 'full', scope_base_sha: '', source_commit: source,
  });

  // Verify Maint 71 target selection and Maint 82 continuations stay strictly narrowed.
  const maint71Targets = selectReconciliationTargets({
    eventName: 'workflow_dispatch',
    requestedSyncHash: narrowed.dispatches[0].inputs.active_sync_hash,
    inputRepos: narrowed.dispatches[0].inputs.repos,
    registeredRepos: registeredRepositories,
    expectedCanaryRepos: canaries,
    excludedRepos: new Set(['stranske/Collab-Admin']),
    manuallyReconcilableRepos: new Set(['stranske/Collab-Admin']),
  });
  assert.deepEqual(maint71Targets, [changedNonCanary]);

  const maint82Targets = selectMaint71ContinuationRepos(
    {
      lane: 'delivery',
      immutable_handoff: { plan_id: planId, plan_scope: 'full', scope_base_sha: '', source_commit: source },
    },
    [{
      schema: 'workflows-generated-delivery-handoff/v1',
      repository: changedNonCanary,
      pr: 77,
      branch: 'sync/workflows-delivery',
      head_sha: 'a'.repeat(40),
      delivery_generation: 'gen-1',
      lane: 'sync',
      disposition: 'awaiting-checks',
      blocker_owner: 'ci',
      next_command: 'await-required-checks',
      check_state: 'checks_pending',
      review_state: 'clear',
      plan_id: planId,
      plan_scope: 'full',
      scope_base_sha: '',
      source_commit: source,
      continuation: {
        class: 'transient',
        lane: 'delivery',
        reason: 'checks_pending',
        resume_after: '2026-12-23T15:00:00Z',
        key: 'k1',
      },
      observed_at: '2026-12-23T14:50:00Z',
    }],
    registeredRepositories,
  );
  assert.deepEqual(maint82Targets, [changedNonCanary]);

  // Base-refresh replay of a narrowed delivery (REQUESTED_REPOS without prior campaign evidence) stays narrowed.
  const replay = await runDispatch({ REQUESTED_REPOS_INPUT: changedNonCanary });
  assert.equal(replay.dispatches.length, 1);
  assert.equal(replay.dispatches[0].inputs.active_sync_hash, 'delivery');
  assert.equal(replay.dispatches[0].inputs.repos, changedNonCanary);

  // Admin-only narrowed override never falls back to fleet reconciliation.
  const adminOnly = await runDispatch({ REPOS_OVERRIDE: 'stranske/Collab-Admin' });
  assert.equal(adminOnly.dispatches.length, 0);

  // Full fleet promote and campaign refresh with prior evidence keep fleet campaign reconciliation intact.
  const fullFleet = await runDispatch({});
  assert.equal(fullFleet.dispatches.length, 1);
  assert.equal(fullFleet.dispatches[0].inputs.active_sync_hash, 'campaign');
  assert.equal(fullFleet.dispatches[0].inputs.repos, registeredRepositories.join(','));
  const campaignRefresh = await runDispatch({
    REQUESTED_REPOS_INPUT: changedNonCanary,
    PRIOR_CAMPAIGN_NO_CHANGE_EVIDENCE_JSON: '{"schema":"workflows.consumer-sync-no-change-evidence/v1","version":1,"results":[]}',
  });
  assert.equal(campaignRefresh.dispatches.length, 1);
  assert.equal(campaignRefresh.dispatches[0].inputs.active_sync_hash, 'campaign');
  assert.equal(campaignRefresh.dispatches[0].inputs.repos, registeredRepositories.join(','));
});

test('actual workflow guard falls back to standard canary route when PR-only Gate is absent on canary main and holds on unreadable classic protection (403)', async () => {
  const fn = new (Object.getPrototypeOf(async function () {}).constructor)(
    'require', 'process', 'core', 'github', 'context', guardScript(),
  );
  const runWithStandInError = async (errorMessage) => {
    const outputs = {};
    const notices = [];
    const load = (name) =>
      name === 'fs'
        ? { readFileSync: () => JSON.stringify(compiled) }
        : name.includes('github-api-with-retry')
          ? { createTokenAwareRetry: async () => ({ withRetry: async (op) => op({}) }) }
          : name.includes('maint71_merge_sync_prs')
            ? {
              ...require('../consumer_sync/maint71_merge_sync_prs'),
              preserveFrozenCanaryRefresh: async () => ({ redirected: false }),
              readCanaryRefreshState: async () => ({
                eligible: true,
                state: 'unseen',
                non_canary_promote: true,
                delivery_repositories: ['owner/lms'],
                changed_repository_count: 1,
                delivery_repository_count: 1,
              }),
              reportCanaryRefreshDiagnostics: async () => {},
              buildCanaryStandInEvidenceForPromotion: async () => {
                throw new Error(errorMessage);
              },
            }
            : { canaries: candidates.map((repo) => ({ repo })) };
    await fn(
      load,
      {
        env: {
          PLAN_ID: id,
          PLAN_SCOPE: 'full',
          SCOPE_BASE_SHA: '',
          SOURCE_COMMIT: source,
          REQUESTED_REPOS: '',
          REGISTERED_CONSUMER_REPOS: 'owner/a\nowner/b\nowner/lms\n',
          GITHUB_RUN_ATTEMPT: '1',
        },
      },
      {
        notice: (msg) => notices.push(msg),
        setOutput: (key, value) => { outputs[key] = value; },
        summary: { addRaw() { return this; }, async write() {} },
      },
      {},
      { ...context, runId: 2 },
    );
    return { outputs, notices };
  };

  // PR-only Gate absent on exact main -> fail-closed stand-in falls back to standard canary route.
  const fallback = await runWithStandInError('non_canary_refresh_checks_not_green:owner/a');
  assert.equal(fallback.outputs.allowed, 'true');
  assert.equal(fallback.outputs.phase_override, undefined);
  assert.equal(fallback.outputs.repos_override, undefined);
  assert.equal(fallback.outputs.canary_evidence_json, undefined);
  assert.ok(fallback.notices.some((line) => line.includes('using standard canary route')));
  assert.ok(fallback.notices.some((line) => line.includes(`changed repos 1; deliver ${candidates.length}`)));

  // Unreadable classic branch protection (403) -> reports real hold, does not fall back silently.
  const held = await runWithStandInError('non_canary_refresh_branch_protection_unreadable:owner/a');
  assert.equal(held.outputs.allowed, 'false');
  assert.equal(held.outputs.phase_override, undefined);
  assert.equal(held.outputs.repos_override, undefined);
  assert.equal(held.outputs.canary_evidence_json, undefined);
  assert.ok(held.notices.some((line) => line.includes('non-canary delivery blocked: non_canary_refresh_branch_protection_unreadable:owner/a')));
});

test('non-canary refresh does not credit a canary-only run with suppressed Maint 71 dispatch as fleet delivery (#6091)', async (t) => {
  const canaries = ['owner/canary-a', 'owner/canary-b'];
  const changedNonCanary = 'owner/lms';
  const unchangedNonCanary = 'owner/unchanged-1';
  const registeredRepositories = [...canaries, changedNonCanary, unchangedNonCanary];
  const baselinePayload = {
    digest: `sha256:${'1'.repeat(64)}`,
    files: Object.fromEntries(registeredRepositories.map((repo) => [
      repo,
      repo === changedNonCanary
        ? { '.github/workflows/agents-guard.yml': { content: 'guard-v1' } }
        : { '.github/workflows/ci.yml': { content: 'ci-v1' } },
    ])),
  };
  const currentPayload = {
    digest: `sha256:${'2'.repeat(64)}`,
    files: {
      ...baselinePayload.files,
      [changedNonCanary]: { '.github/workflows/agents-guard.yml': { content: 'guard-v2' } },
    },
  };
  const baselineRun = fullScopeRun(base, {
    id: 701,
    run_started_at: '2026-12-22T05:00:00Z',
    created_at: '2026-12-22T05:00:00Z',
    updated_at: '2026-12-22T05:05:00Z',
  });
  const suppressedFallbackRun = fullScopeRun(source, {
    id: 702,
    run_started_at: '2026-12-23T05:00:00Z',
    created_at: '2026-12-23T05:00:00Z',
    updated_at: '2026-12-23T05:05:00Z',
  });
  const legacySuppressedJobs = [
    {
      name: 'Prepare sync from manifest',
      status: 'completed',
      conclusion: 'success',
      steps: [
        { name: 'Check content refresh guard', conclusion: 'success' },
        { name: 'Authorize canary payload mutation', conclusion: 'success' },
        { name: 'Build phase-gated repo matrix', conclusion: 'success' },
      ],
    },
    { name: 'Sync owner/canary-a', status: 'completed', conclusion: 'success' },
    { name: 'Sync owner/canary-b', status: 'completed', conclusion: 'success' },
    {
      name: 'Start generated delivery reconciliation',
      status: 'completed',
      conclusion: 'success',
      steps: [
        { name: 'Stop reconciliation when a legacy sync PR holds generation', conclusion: 'success' },
        { name: 'Build exact no-change canary evidence', conclusion: 'skipped' },
        { name: 'Setup API client', conclusion: 'skipped' },
        { name: 'Dispatch Maint 71 for the generated lane', conclusion: 'skipped' },
      ],
    },
  ];
  // Historical baseline run without Start generated delivery reconciliation stays valid evidence.
  const harness = fullScopeRefreshHarness(t, {
    runs: [suppressedFallbackRun, baselineRun],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: { [base]: baselinePayload, [source]: currentPayload },
    jobsByRunId: {
      702: legacySuppressedJobs,
    },
  });
  const state = await harness.read();
  assert.equal(state.eligible, true);
  assert.equal(state.producer_succeeded, false);
  assert.equal(state.unchanged_since, undefined);
  assert.equal(state.prior_delivered_source, base);
  assert.equal(state.non_canary_promote, true);
  assert.deepEqual(state.delivery_repositories, [changedNonCanary]);
  assert.equal(state.changed_repository_count, 1);
  assert.equal(state.delivery_repository_count, 1);

  // Feed the recovered state through the real Maint 68 guard script with green exact-main checks.
  const standInApi = standInGithub({
    branchProtection: classicBranchProtection,
    checkRuns: [
      { name: classicCi, status: 'completed', conclusion: 'success' },
      { name: rulesetGate, status: 'completed', conclusion: 'success' },
    ],
    statuses: [{ context: rulesetGate, state: 'success', description: 'ok' }],
  });
  const guardFn = new (Object.getPrototypeOf(async function () {}).constructor)(
    'require', 'process', 'core', 'github', 'context', guardScript(),
  );
  const guardOutputs = {};
  const guardLoad = (name) =>
    name === 'fs'
      ? { readFileSync: () => JSON.stringify(compiled) }
      : name.includes('github-api-with-retry')
        ? { createTokenAwareRetry: async () => ({ withRetry: standInApi.withRetry }) }
        : name.includes('maint71_merge_sync_prs')
          ? {
            ...require('../consumer_sync/maint71_merge_sync_prs'),
            preserveFrozenCanaryRefresh: async () => ({ redirected: false }),
            readCanaryRefreshState: async () => state,
            reportCanaryRefreshDiagnostics: async () => {},
          }
          : { canaries: canaries.map((repo) => ({ repo })) };
  await guardFn(
    guardLoad,
    {
      env: {
        PLAN_ID: id,
        PLAN_SCOPE: 'full',
        SCOPE_BASE_SHA: '',
        SOURCE_COMMIT: source,
        REQUESTED_REPOS: '',
        REGISTERED_CONSUMER_REPOS: `${registeredRepositories.join('\n')}\n`,
        GITHUB_RUN_ATTEMPT: '1',
      },
    },
    {
      notice() {},
      setOutput: (key, value) => { guardOutputs[key] = value; },
      summary: { addRaw() { return this; }, async write() {} },
    },
    {},
    { ...context, runId: 902 },
  );
  assert.equal(guardOutputs.allowed, 'true');
  assert.equal(guardOutputs.phase_override, 'promote');
  assert.equal(guardOutputs.repos_override, changedNonCanary);
  assert.deepEqual(
    JSON.parse(guardOutputs.canary_evidence_json).results.map((row) => row.repo),
    canaries,
  );

  // Skipped reconciliation job on a canary-only run also cannot claim fleet delivery.
  const skippedContinueHarness = fullScopeRefreshHarness(t, {
    runs: [suppressedFallbackRun, baselineRun],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: { [base]: baselinePayload, [source]: currentPayload },
    jobsByRunId: {
      702: [
        legacySuppressedJobs[0],
        legacySuppressedJobs[1],
        legacySuppressedJobs[2],
        { name: 'Start generated delivery reconciliation', status: 'completed', conclusion: 'skipped' },
      ],
    },
  });
  const skippedState = await skippedContinueHarness.read();
  assert.equal(skippedState.eligible, true);
  assert.equal(skippedState.producer_succeeded, false);
  assert.equal(skippedState.prior_delivered_source, base);
  assert.equal(skippedState.non_canary_promote, true);
  assert.deepEqual(skippedState.delivery_repositories, [changedNonCanary]);

  // A subsequent successful non-canary promotion with Maint 71 dispatched deduplicates normally.
  const promotedRun = fullScopeRun(source, {
    id: 703,
    run_started_at: '2026-12-23T06:00:00Z',
    created_at: '2026-12-23T06:00:00Z',
    updated_at: '2026-12-23T06:05:00Z',
  });
  const deliveredHarness = fullScopeRefreshHarness(t, {
    runs: [promotedRun, suppressedFallbackRun, baselineRun],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: { [base]: baselinePayload, [source]: currentPayload },
    jobsByRunId: {
      703: [
        legacySuppressedJobs[0],
        { name: `Sync ${changedNonCanary}`, status: 'completed', conclusion: 'success' },
        {
          name: 'Start generated delivery reconciliation',
          status: 'completed',
          conclusion: 'success',
          steps: [
            { name: 'Stop reconciliation when a legacy sync PR holds generation', conclusion: 'success' },
            { name: 'Build exact no-change canary evidence', conclusion: 'success' },
            { name: 'Setup API client', conclusion: 'success' },
            { name: 'Dispatch Maint 71 for the generated lane', conclusion: 'success' },
          ],
        },
      ],
      702: legacySuppressedJobs,
    },
  });
  const deliveredState = await deliveredHarness.read();
  assert.equal(deliveredState.eligible, false);
  assert.equal(deliveredState.producer_succeeded, true);
  assert.equal(deliveredState.unchanged_since, source);
  assert.equal(deliveredState.changed_repository_count, 0);
  assert.equal(deliveredState.delivery_repository_count, 0);

  // SHA fallback (when digest rendering is unavailable) still does not credit a suppressed run.
  const shaFallbackHarness = fullScopeRefreshHarness(t, {
    runs: [suppressedFallbackRun],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: {},
    jobsByRunId: {
      702: legacySuppressedJobs,
    },
  });
  const shaFallbackState = await shaFallbackHarness.read();
  assert.equal(shaFallbackState.eligible, true);
  assert.equal(shaFallbackState.producer_succeeded, false);
});

test('newer suppressed canary run stays a partial-write barrier against older fleet delivery rollback without granting promotion rights (#6100)', async (t) => {
  const canaries = ['owner/canary-a', 'owner/canary-b'];
  const nonCanary = 'owner/lms';
  const registeredRepositories = [...canaries, nonCanary];
  const shaA = base;
  const shaB = 'c'.repeat(40);
  const revertedShaA = source;
  const shaC = 'e'.repeat(40);
  const shaBPlusLms = 'f'.repeat(40);
  const payloadA = {
    digest: `sha256:${'1'.repeat(64)}`,
    files: {
      'owner/canary-a': { '.github/workflows/ci.yml': { content: 'ci-v1' } },
      'owner/canary-b': { '.github/workflows/ci.yml': { content: 'ci-v1' } },
      [nonCanary]: { '.github/workflows/agents-guard.yml': { content: 'guard-v1' } },
    },
  };
  const payloadB = {
    digest: `sha256:${'2'.repeat(64)}`,
    files: {
      ...payloadA.files,
      'owner/canary-a': { '.github/workflows/ci.yml': { content: 'ci-v2' } },
    },
  };
  const payloadC = {
    digest: `sha256:${'3'.repeat(64)}`,
    files: {
      ...payloadA.files,
      [nonCanary]: { '.github/workflows/agents-guard.yml': { content: 'guard-v2' } },
    },
  };
  const payloadBPlusLms = {
    digest: `sha256:${'4'.repeat(64)}`,
    files: {
      ...payloadB.files,
      [nonCanary]: { '.github/workflows/agents-guard.yml': { content: 'guard-v2' } },
    },
  };
  const baselineRunA = fullScopeRun(shaA, {
    id: 801,
    run_started_at: '2026-12-22T05:00:00Z',
    created_at: '2026-12-22T05:00:00Z',
    updated_at: '2026-12-22T05:05:00Z',
  });
  const suppressedCanaryBRun = fullScopeRun(shaB, {
    id: 802,
    run_started_at: '2026-12-23T05:00:00Z',
    created_at: '2026-12-23T05:00:00Z',
    updated_at: '2026-12-23T05:05:00Z',
  });
  const prepareJob = {
    name: 'Prepare sync from manifest',
    status: 'completed',
    conclusion: 'success',
    steps: [
      { name: 'Check content refresh guard', conclusion: 'success' },
      { name: 'Authorize canary payload mutation', conclusion: 'success' },
      { name: 'Build phase-gated repo matrix', conclusion: 'success' },
    ],
  };
  const legacyHoldJobs = [
    prepareJob,
    { name: 'Sync owner/canary-a', status: 'completed', conclusion: 'success' },
    { name: 'Sync owner/canary-b', status: 'completed', conclusion: 'success' },
    {
      name: 'Start generated delivery reconciliation',
      status: 'completed',
      conclusion: 'success',
      steps: [
        { name: 'Stop reconciliation when a legacy sync PR holds generation', conclusion: 'success' },
        { name: 'Build exact no-change canary evidence', conclusion: 'skipped' },
        { name: 'Setup API client', conclusion: 'skipped' },
        { name: 'Dispatch Maint 71 for the generated lane', conclusion: 'skipped' },
      ],
    },
  ];
  const skippedReconcileJobs = [
    prepareJob,
    { name: 'Sync owner/canary-a', status: 'completed', conclusion: 'success' },
    { name: 'Sync owner/canary-b', status: 'completed', conclusion: 'success' },
    { name: 'Start generated delivery reconciliation', status: 'completed', conclusion: 'skipped' },
  ];

  // Fleet A delivered -> suppressed run staged canary B -> desired reverted to A.
  for (const jobs of [legacyHoldJobs, skippedReconcileJobs]) {
    const rollbackHarness = fullScopeRefreshHarness(t, {
      runs: [suppressedCanaryBRun, baselineRunA],
      expectedCanaries: canaries,
      registeredRepositories,
      sourceSha: revertedShaA,
      payloadBySha: { [shaA]: payloadA, [shaB]: payloadB, [revertedShaA]: payloadA },
      jobsByRunId: { 802: jobs },
    });
    const rollbackState = await rollbackHarness.read();
    assert.equal(rollbackState.eligible, true);
    assert.equal(rollbackState.producer_succeeded, false);
    assert.equal(rollbackState.unchanged_since, undefined);
    assert.equal(rollbackState.prior_delivered_source, shaA);
    assert.equal(rollbackState.non_canary_promote, undefined);
    assert.equal(rollbackState.delivery_repositories, undefined);
    assert.equal(rollbackState.delivery_repository_count, canaries.length);
  }

  // Reverting canary back to A while changing a non-canary still cannot promote past canary B.
  const revertCanaryPlusNonCanaryHarness = fullScopeRefreshHarness(t, {
    runs: [suppressedCanaryBRun, baselineRunA],
    expectedCanaries: canaries,
    registeredRepositories,
    sourceSha: shaC,
    payloadBySha: { [shaA]: payloadA, [shaB]: payloadB, [shaC]: payloadC },
    jobsByRunId: { 802: legacyHoldJobs },
  });
  const revertCanaryPlusNonCanaryState = await revertCanaryPlusNonCanaryHarness.read();
  assert.equal(revertCanaryPlusNonCanaryState.eligible, true);
  assert.equal(revertCanaryPlusNonCanaryState.producer_succeeded, false);
  assert.equal(revertCanaryPlusNonCanaryState.unchanged_since, undefined);
  assert.equal(revertCanaryPlusNonCanaryState.prior_delivered_source, shaA);
  assert.equal(revertCanaryPlusNonCanaryState.non_canary_promote, undefined);
  assert.equal(revertCanaryPlusNonCanaryState.delivery_repositories, undefined);
  assert.equal(revertCanaryPlusNonCanaryState.delivery_repository_count, canaries.length);

  // Canary-only suppressed B cannot act as a fleet baseline to grant non-canary promotion on B + lms.
  const noExtraPromoteHarness = fullScopeRefreshHarness(t, {
    runs: [suppressedCanaryBRun, baselineRunA],
    expectedCanaries: canaries,
    registeredRepositories,
    sourceSha: shaBPlusLms,
    payloadBySha: { [shaA]: payloadA, [shaB]: payloadB, [shaBPlusLms]: payloadBPlusLms },
    jobsByRunId: { 802: legacyHoldJobs },
  });
  const noExtraPromoteState = await noExtraPromoteHarness.read();
  assert.equal(noExtraPromoteState.eligible, true);
  assert.equal(noExtraPromoteState.producer_succeeded, false);
  assert.equal(noExtraPromoteState.prior_delivered_source, shaA);
  assert.equal(noExtraPromoteState.non_canary_promote, undefined);
  assert.equal(noExtraPromoteState.delivery_repositories, undefined);
  assert.equal(noExtraPromoteState.delivery_repository_count, canaries.length);

  // SHA fallback rollback still respects the newer suppressed partial-write barrier.
  const shaFallbackRollbackHarness = fullScopeRefreshHarness(t, {
    runs: [suppressedCanaryBRun, baselineRunA],
    expectedCanaries: canaries,
    registeredRepositories,
    sourceSha: shaA,
    payloadBySha: {},
    jobsByRunId: { 802: legacyHoldJobs },
  });
  const shaFallbackRollbackState = await shaFallbackRollbackHarness.read();
  assert.equal(shaFallbackRollbackState.eligible, true);
  assert.equal(shaFallbackRollbackState.producer_succeeded, false);
  assert.equal(shaFallbackRollbackState.unchanged_since, undefined);

  // A later canary-only candidate dispatch without promotion cannot clear the barrier;
  // once its matching full-fleet Maint 68 promote succeeds, the barrier clears and deduplicates normally.
  const restoredRunA = fullScopeRun(revertedShaA, {
    id: 803,
    run_started_at: '2026-12-23T06:00:00Z',
    created_at: '2026-12-23T06:00:00Z',
    updated_at: '2026-12-23T06:05:00Z',
  });
  const restoredCanaryJobs = [
    prepareJob,
    { name: 'Sync owner/canary-a', status: 'completed', conclusion: 'success' },
    { name: 'Sync owner/canary-b', status: 'completed', conclusion: 'success' },
    {
      name: 'Start generated delivery reconciliation',
      status: 'completed',
      conclusion: 'success',
      steps: [
        { name: 'Stop reconciliation when a legacy sync PR holds generation', conclusion: 'success' },
        { name: 'Build exact no-change canary evidence', conclusion: 'success' },
        { name: 'Setup API client', conclusion: 'success' },
        { name: 'Dispatch Maint 71 for the generated lane', conclusion: 'success' },
      ],
    },
  ];
  const unpromotedRestoreHarness = fullScopeRefreshHarness(t, {
    runs: [restoredRunA, suppressedCanaryBRun, baselineRunA],
    expectedCanaries: canaries,
    registeredRepositories,
    sourceSha: revertedShaA,
    payloadBySha: { [shaA]: payloadA, [shaB]: payloadB, [revertedShaA]: payloadA },
    jobsByRunId: {
      803: restoredCanaryJobs,
      802: legacyHoldJobs,
    },
  });
  const unpromotedRestoreState = await unpromotedRestoreHarness.read();
  assert.equal(unpromotedRestoreState.eligible, true);
  assert.equal(unpromotedRestoreState.producer_succeeded, false);

  const restoredPromoteRunA = {
    id: 804,
    event: 'workflow_dispatch',
    head_branch: 'main',
    head_sha: revertedShaA,
    status: 'completed',
    conclusion: 'success',
    run_started_at: '2026-12-23T06:10:00Z',
    created_at: '2026-12-23T06:10:00Z',
    updated_at: '2026-12-23T06:15:00Z',
    display_title: `Maint 68 promote auto  ${`sha256:${'7'.repeat(64)}`} ${revertedShaA}`,
  };
  const restoredHarness = fullScopeRefreshHarness(t, {
    runs: [restoredPromoteRunA, restoredRunA, suppressedCanaryBRun, baselineRunA],
    expectedCanaries: canaries,
    registeredRepositories,
    sourceSha: revertedShaA,
    payloadBySha: { [shaA]: payloadA, [shaB]: payloadB, [revertedShaA]: payloadA },
    jobsByRunId: {
      804: [
        prepareJob,
        { name: `Sync ${nonCanary}`, status: 'completed', conclusion: 'success' },
        restoredCanaryJobs[3],
      ],
      803: restoredCanaryJobs,
      802: legacyHoldJobs,
    },
  });
  const restoredState = await restoredHarness.read();
  assert.equal(restoredState.eligible, false);
  assert.equal(restoredState.producer_succeeded, true);
  assert.equal(restoredState.unchanged_since, revertedShaA);
});

test('Maint 71 candidate-mode dispatch does not count as fleet delivery when promotion fails or never starts', async (t) => {
  const canaries = ['owner/canary-a', 'owner/canary-b'];
  const changedNonCanary = 'owner/lms';
  const unchangedNonCanary = 'owner/unchanged-1';
  const registeredRepositories = [...canaries, changedNonCanary, unchangedNonCanary];
  const planId = `sha256:${'9'.repeat(64)}`;
  const baselinePayload = {
    digest: `sha256:${'1'.repeat(64)}`,
    files: Object.fromEntries(registeredRepositories.map((repo) => [
      repo,
      repo === changedNonCanary
        ? { '.github/workflows/agents-guard.yml': { content: 'guard-v1' } }
        : { '.github/workflows/ci.yml': { content: 'ci-v1' } },
    ])),
  };
  const currentPayload = {
    digest: `sha256:${'2'.repeat(64)}`,
    files: {
      ...baselinePayload.files,
      [changedNonCanary]: { '.github/workflows/agents-guard.yml': { content: 'guard-v2' } },
    },
  };
  const baselineRun = fullScopeRun(base, {
    id: 901,
    run_started_at: '2026-12-22T05:00:00Z',
    created_at: '2026-12-22T05:00:00Z',
    updated_at: '2026-12-22T05:05:00Z',
  });
  const canaryFallbackRun = fullScopeRun(source, {
    id: 902,
    run_started_at: '2026-12-23T05:00:00Z',
    created_at: '2026-12-23T05:00:00Z',
    updated_at: '2026-12-23T05:05:00Z',
  });
  const canaryFallbackJobs = [
    {
      name: 'Prepare sync from manifest',
      status: 'completed',
      conclusion: 'success',
      steps: [
        { name: 'Check content refresh guard', conclusion: 'success' },
        { name: 'Authorize canary payload mutation', conclusion: 'success' },
        { name: 'Build phase-gated repo matrix', conclusion: 'success' },
      ],
    },
    { name: 'Sync owner/canary-a', status: 'completed', conclusion: 'success' },
    { name: 'Sync owner/canary-b', status: 'completed', conclusion: 'success' },
    {
      name: 'Start generated delivery reconciliation',
      status: 'completed',
      conclusion: 'success',
      steps: [
        { name: 'Stop reconciliation when a legacy sync PR holds generation', conclusion: 'success' },
        { name: 'Build exact no-change canary evidence', conclusion: 'success' },
        { name: 'Setup API client', conclusion: 'success' },
        { name: 'Dispatch Maint 71 for the generated lane', conclusion: 'success' },
      ],
    },
  ];
  const promoteSuccessJobs = [
    {
      name: 'Prepare sync from manifest',
      status: 'completed',
      conclusion: 'success',
      steps: [{ name: 'Build phase-gated repo matrix', conclusion: 'success' }],
    },
    { name: `Sync ${changedNonCanary}`, status: 'completed', conclusion: 'success' },
    { name: `Sync ${unchangedNonCanary}`, status: 'completed', conclusion: 'success' },
    {
      name: 'Start generated delivery reconciliation',
      status: 'completed',
      conclusion: 'success',
      steps: [
        { name: 'Stop reconciliation when a legacy sync PR holds generation', conclusion: 'success' },
        { name: 'Build exact no-change canary evidence', conclusion: 'success' },
        { name: 'Setup API client', conclusion: 'success' },
        { name: 'Dispatch Maint 71 for the generated lane', conclusion: 'success' },
      ],
    },
  ];

  // 1. Promotion never starts after Maint 68 canary fallback dispatches Maint 71 in candidate mode.
  const neverStartedHarness = fullScopeRefreshHarness(t, {
    runs: [canaryFallbackRun, baselineRun],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: { [base]: baselinePayload, [source]: currentPayload },
    jobsByRunId: { 902: canaryFallbackJobs },
  });
  const neverStartedState = await neverStartedHarness.read();
  assert.equal(neverStartedState.eligible, true);
  assert.equal(neverStartedState.producer_succeeded, false);
  assert.equal(neverStartedState.unchanged_since, undefined);
  assert.equal(neverStartedState.prior_delivered_source, base);
  assert.equal(neverStartedState.non_canary_promote, true);
  assert.deepEqual(neverStartedState.delivery_repositories, [changedNonCanary]);

  // 2. Promotion starts after candidate-mode Maint 71 dispatch, but fails.
  const failedPromoteRun = {
    id: 903,
    event: 'workflow_dispatch',
    head_branch: 'main',
    head_sha: source,
    status: 'completed',
    conclusion: 'failure',
    run_started_at: '2026-12-23T05:15:00Z',
    created_at: '2026-12-23T05:15:00Z',
    updated_at: '2026-12-23T05:20:00Z',
    display_title: `Maint 68 promote auto  ${planId} ${source}`,
  };
  const failedPromoteHarness = fullScopeRefreshHarness(t, {
    runs: [failedPromoteRun, canaryFallbackRun, baselineRun],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: { [base]: baselinePayload, [source]: currentPayload },
    jobsByRunId: { 902: canaryFallbackJobs },
  });
  const failedPromoteState = await failedPromoteHarness.read();
  assert.equal(failedPromoteState.eligible, true);
  assert.equal(failedPromoteState.producer_succeeded, false);
  assert.equal(failedPromoteState.unchanged_since, undefined);
  assert.equal(failedPromoteState.prior_delivered_source, base);
  assert.equal(failedPromoteState.non_canary_promote, true);
  assert.deepEqual(failedPromoteState.delivery_repositories, [changedNonCanary]);

  // 2b. On the next source that modifies another non-canary repo, the unpromoted canary fallback
  // must not become the baseline and omit the earlier undelivered change.
  const nextSource = 'e'.repeat(40);
  const nextPayload = {
    digest: `sha256:${'4'.repeat(64)}`,
    files: {
      ...currentPayload.files,
      [unchangedNonCanary]: { '.github/workflows/ci.yml': { content: 'ci-v2' } },
    },
  };
  for (const runs of [
    [canaryFallbackRun, baselineRun],
    [failedPromoteRun, canaryFallbackRun, baselineRun],
  ]) {
    const nextSourceHarness = fullScopeRefreshHarness(t, {
      runs,
      expectedCanaries: canaries,
      registeredRepositories,
      sourceSha: nextSource,
      payloadBySha: { [base]: baselinePayload, [source]: currentPayload, [nextSource]: nextPayload },
      jobsByRunId: { 902: canaryFallbackJobs },
    });
    const nextSourceState = await nextSourceHarness.read();
    assert.equal(nextSourceState.eligible, true);
    assert.equal(nextSourceState.producer_succeeded, false);
    assert.equal(nextSourceState.unchanged_since, undefined);
    assert.equal(nextSourceState.prior_delivered_source, base);
    assert.equal(nextSourceState.non_canary_promote, true);
    assert.deepEqual(nextSourceState.delivery_repositories, [changedNonCanary, unchangedNonCanary]);
    assert.equal(nextSourceState.changed_repository_count, 2);
    assert.equal(nextSourceState.delivery_repository_count, 2);
  }

  // 3. Promotion finishes green but suppresses Maint 71 reconciliation (e.g. legacy hold / dry run).
  const suppressedPromoteRun = {
    ...failedPromoteRun,
    id: 904,
    conclusion: 'success',
  };
  const suppressedPromoteHarness = fullScopeRefreshHarness(t, {
    runs: [suppressedPromoteRun, canaryFallbackRun, baselineRun],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: { [base]: baselinePayload, [source]: currentPayload },
    jobsByRunId: {
      902: canaryFallbackJobs,
      904: [
        promoteSuccessJobs[0],
        promoteSuccessJobs[1],
        promoteSuccessJobs[2],
        {
          name: 'Start generated delivery reconciliation',
          status: 'completed',
          conclusion: 'success',
          steps: [
            { name: 'Stop reconciliation when a legacy sync PR holds generation', conclusion: 'success' },
            { name: 'Dispatch Maint 71 for the generated lane', conclusion: 'skipped' },
          ],
        },
      ],
    },
  });
  const suppressedPromoteState = await suppressedPromoteHarness.read();
  assert.equal(suppressedPromoteState.eligible, true);
  assert.equal(suppressedPromoteState.producer_succeeded, false);
  assert.equal(suppressedPromoteState.prior_delivered_source, base);

  // 3b. Promotion whose reconciliation job omits step details fails closed instead of crediting delivery.
  const missingStepsPromoteHarness = fullScopeRefreshHarness(t, {
    runs: [suppressedPromoteRun, canaryFallbackRun, baselineRun],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: { [base]: baselinePayload, [source]: currentPayload },
    jobsByRunId: {
      902: canaryFallbackJobs,
      904: [
        promoteSuccessJobs[0],
        promoteSuccessJobs[1],
        promoteSuccessJobs[2],
        {
          name: 'Start generated delivery reconciliation',
          status: 'completed',
          conclusion: 'success',
          steps: [],
        },
      ],
    },
  });
  const missingStepsPromoteState = await missingStepsPromoteHarness.read({ planId });
  assert.equal(missingStepsPromoteState.eligible, true);
  assert.equal(missingStepsPromoteState.producer_succeeded, false);
  assert.equal(missingStepsPromoteState.prior_delivered_source, base);

  // 4. Narrowed subset promotion (repos=...) cannot credit full-fleet delivery.
  const narrowedPromoteRun = {
    ...suppressedPromoteRun,
    id: 905,
    display_title: `Maint 68 promote auto repos=${unchangedNonCanary} ${planId} ${source}`,
  };
  const narrowedPromoteHarness = fullScopeRefreshHarness(t, {
    runs: [narrowedPromoteRun, canaryFallbackRun, baselineRun],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: { [base]: baselinePayload, [source]: currentPayload },
    jobsByRunId: {
      902: canaryFallbackJobs,
      905: promoteSuccessJobs,
    },
  });
  const narrowedPromoteState = await narrowedPromoteHarness.read({ planId });
  assert.equal(narrowedPromoteState.eligible, true);
  assert.equal(narrowedPromoteState.producer_succeeded, false);
  assert.equal(narrowedPromoteState.prior_delivered_source, base);

  // 4b. Promotion that misses a registered non-canary repo cannot credit full-fleet delivery.
  const partialPromoteRun = {
    ...suppressedPromoteRun,
    id: 907,
    display_title: `Maint 68 promote auto  ${planId} ${source}`,
  };
  const partialPromoteHarness = fullScopeRefreshHarness(t, {
    runs: [partialPromoteRun, canaryFallbackRun, baselineRun],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: { [base]: baselinePayload, [source]: currentPayload },
    jobsByRunId: {
      902: canaryFallbackJobs,
      907: [promoteSuccessJobs[0], promoteSuccessJobs[2], promoteSuccessJobs[3]],
    },
  });
  const partialPromoteState = await partialPromoteHarness.read({ planId });
  assert.equal(partialPromoteState.eligible, true);
  assert.equal(partialPromoteState.producer_succeeded, false);
  assert.equal(partialPromoteState.prior_delivered_source, base);

  // 4c. Promotion for a different plan_id (e.g. source-delta on same source SHA) cannot credit full-fleet delivery.
  const mismatchedPlanPromoteRun = {
    ...partialPromoteRun,
    id: 908,
    display_title: `Maint 68 promote auto  ${`sha256:${'8'.repeat(64)}`} ${source}`,
  };
  const mismatchedPlanPromoteHarness = fullScopeRefreshHarness(t, {
    runs: [mismatchedPlanPromoteRun, canaryFallbackRun, baselineRun],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: { [base]: baselinePayload, [source]: currentPayload },
    jobsByRunId: {
      902: canaryFallbackJobs,
      908: promoteSuccessJobs,
    },
  });
  const mismatchedPlanPromoteState = await mismatchedPlanPromoteHarness.read({ planId });
  assert.equal(mismatchedPlanPromoteState.eligible, true);
  assert.equal(mismatchedPlanPromoteState.producer_succeeded, false);
  assert.equal(mismatchedPlanPromoteState.prior_delivered_source, base);

  // 4d. Dry-run promotion (reconciliation skipped) or stale promote predating the canary run cannot credit delivery.
  const dryRunPromoteRun = {
    ...partialPromoteRun,
    id: 909,
  };
  const olderPromoteRun = {
    ...partialPromoteRun,
    id: 910,
    run_started_at: '2026-12-23T04:50:00Z',
    created_at: '2026-12-23T04:50:00Z',
    updated_at: '2026-12-23T04:55:00Z',
  };
  const invalidPromoteHarness = fullScopeRefreshHarness(t, {
    runs: [dryRunPromoteRun, canaryFallbackRun, olderPromoteRun, baselineRun],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: { [base]: baselinePayload, [source]: currentPayload },
    jobsByRunId: {
      902: canaryFallbackJobs,
      909: [
        promoteSuccessJobs[0],
        promoteSuccessJobs[1],
        promoteSuccessJobs[2],
        { name: 'Start generated delivery reconciliation', status: 'completed', conclusion: 'skipped' },
      ],
      910: promoteSuccessJobs,
    },
  });
  const invalidPromoteState = await invalidPromoteHarness.read({ planId });
  assert.equal(invalidPromoteState.eligible, true);
  assert.equal(invalidPromoteState.producer_succeeded, false);
  assert.equal(invalidPromoteState.prior_delivered_source, base);

  // 4e. Canary-only run without a reconciliation job still cannot credit full-fleet delivery.
  const noContinueCanaryHarness = fullScopeRefreshHarness(t, {
    runs: [canaryFallbackRun, baselineRun],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: { [base]: baselinePayload, [source]: currentPayload },
    jobsByRunId: { 902: canaryFallbackJobs.slice(0, 3) },
  });
  const noContinueCanaryState = await noContinueCanaryHarness.read({ planId });
  assert.equal(noContinueCanaryState.eligible, true);
  assert.equal(noContinueCanaryState.producer_succeeded, false);
  assert.equal(noContinueCanaryState.prior_delivered_source, base);

  // 5. SHA fallback still does not credit an unpromoted candidate-mode dispatch.
  const shaFallbackHarness = fullScopeRefreshHarness(t, {
    runs: [canaryFallbackRun],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: {},
    jobsByRunId: { 902: canaryFallbackJobs },
  });
  const shaFallbackState = await shaFallbackHarness.read({ planId });
  assert.equal(shaFallbackState.eligible, true);
  assert.equal(shaFallbackState.producer_succeeded, false);

  // 6. Canary-only scope (Maint 71 without registered non-canary repos) still credits the canary run.
  const canaryOnlyHarness = fullScopeRefreshHarness(t, {
    runs: [canaryFallbackRun],
    expectedCanaries: canaries,
    registeredRepositories: canaries,
    payloadBySha: {
      [source]: {
        digest: `sha256:${'3'.repeat(64)}`,
        files: {
          'owner/canary-a': baselinePayload.files['owner/canary-a'],
          'owner/canary-b': baselinePayload.files['owner/canary-b'],
        },
      },
    },
    jobsByRunId: { 902: canaryFallbackJobs },
  });
  const canaryOnlyState = await canaryOnlyHarness.read({ registeredRepositories: [], planId });
  assert.equal(canaryOnlyState.eligible, false);
  assert.equal(canaryOnlyState.producer_succeeded, true);
  assert.equal(canaryOnlyState.unchanged_since, source);

  // 6b. Keyed canary recovery (driftKey set in Maint 68 with registered non-canary repos)
  // still consumes its own drift key so duplicate queued canary recoveries do not overwrite
  // the candidate PRs before promotion completes, while an unkeyed fleet run still stays eligible.
  const driftKey = 'd'.repeat(64);
  const keyedCanaryRun = fullScopeRun(source, {
    id: 911,
    run_started_at: '2026-12-23T05:10:00Z',
    created_at: '2026-12-23T05:10:00Z',
    updated_at: '2026-12-23T05:12:00Z',
    display_title:
      `Maint 68 canary full source=${source} candidates=${canaries.join(',')} dry=false drift=${driftKey} guard=delivery-v1`,
  });
  const keyedRecoveryHarness = fullScopeRefreshHarness(t, {
    runs: [keyedCanaryRun, baselineRun],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: { [base]: baselinePayload, [source]: currentPayload },
    jobsByRunId: { 911: canaryFallbackJobs },
  });
  const keyedRecoveryState = await keyedRecoveryHarness.read({ driftKey, planId });
  assert.equal(keyedRecoveryState.eligible, false);
  assert.equal(keyedRecoveryState.producer_succeeded, true);
  assert.equal(keyedRecoveryState.unchanged_since, source);

  const unkeyedAfterKeyedState = await keyedRecoveryHarness.read({ planId });
  assert.equal(unkeyedAfterKeyedState.eligible, true);
  assert.equal(unkeyedAfterKeyedState.producer_succeeded, false);
  assert.equal(unkeyedAfterKeyedState.prior_delivered_source, base);

  // 7. Once a matching full-fleet Maint 68 promote succeeds after the canary run, fleet delivery deduplicates.
  const succeededPromoteRun = {
    ...suppressedPromoteRun,
    id: 906,
    run_started_at: '2026-12-23T05:25:00Z',
    created_at: '2026-12-23T05:25:00Z',
    updated_at: '2026-12-23T05:30:00Z',
    display_title: `Maint 68 promote auto  ${planId} ${source}`,
  };
  const promotedHarness = fullScopeRefreshHarness(t, {
    runs: [succeededPromoteRun, failedPromoteRun, canaryFallbackRun, baselineRun],
    expectedCanaries: canaries,
    registeredRepositories,
    payloadBySha: { [base]: baselinePayload, [source]: currentPayload },
    jobsByRunId: {
      902: canaryFallbackJobs,
      906: promoteSuccessJobs,
    },
  });
  const promotedState = await promotedHarness.read({ planId });
  assert.equal(promotedState.eligible, false);
  assert.equal(promotedState.producer_succeeded, true);
  assert.equal(promotedState.unchanged_since, source);
  assert.equal(promotedState.changed_repository_count, 0);
  assert.equal(promotedState.delivery_repository_count, 0);
});
