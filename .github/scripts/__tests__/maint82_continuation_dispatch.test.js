'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const workflow = fs.readFileSync(path.resolve(__dirname, '../../workflows/maint-82-sync-dependency-campaign.yml'), 'utf8');
const step = workflow.split('- name: Dispatch due Maint 71 continuations')[1]
  .split('\n      - name: Upload campaign state')[0];
const refreshStep = workflow.split('        id: campaign\n')[1].split('\n      - name: Dispatch due Maint 71 continuations')[0];
function compile(stepSource) {
  const script = stepSource.split('          script: |\n')[1].split('\n')
    .map(line => line.replace(/^ {12}/, '')).join('\n');
  return new (Object.getPrototypeOf(async function () {}).constructor)(
    'require', 'process', 'github', 'context', 'core', script,
  );
}
const execute = compile(step);
const refresh = compile(refreshStep);
const continuation = {lane: 'dev-tool', continuation_key: 'same-key', repository: 'stranske/Ready', pr: 1};

async function dispatch(runs, continuations = [continuation], scopedState = null, publication = null) {
  const dispatched = [];
  const github = {rest: {actions: {
    listWorkflowRuns: async () => ({data: {workflow_runs: runs}}),
    getWorkflowRun: async () => {
      publication?.afterRunRead?.();
      return { data: publication?.run };
    },
    createWorkflowDispatch: async (params) => dispatched.push(params),
  }, pulls: {
    list: async () => ({ data: publication?.open ?? (publication ? [publication.pr] : []) }),
    get: async () => ({ data: publication?.pr }),
  }, git: {
    listMatchingRefs: async () => ({ data: publication?.refs ?? [] }),
  }, repos: { getCommit: async () => {
    if (publication?.unreadable) throw new Error('exact head unavailable');
    return { data: publication?.commit };
  } } }};
  await execute((name) => name.includes('github-api-with-retry')
    ? {createTokenAwareRetry: async () => ({withRetry: (call) => call(github)})}
    : name.endsWith('no_impact_handoff') ? require('../consumer_sync/no_impact_handoff')
    : name.endsWith('native_delivery_ownership') ? require('../consumer_sync/native_delivery_ownership')
    : name.endsWith('sync_pr_lease_contract') ? require('../sync_pr_lease_contract')
    : scopedState ? require('../consumer_sync/sync_dependency_campaign')
      : {...require('../consumer_sync/sync_dependency_campaign'), selectMaint71ContinuationRepos: () => ['stranske/Ready']},
  {env: {CONTINUATIONS_JSON: JSON.stringify(continuations),
    DELIVERY_HANDOFFS_JSON: JSON.stringify(scopedState?.handoffs || []),
    REGISTERED_REPOS: scopedState?.registered.join(',') || 'stranske/Ready' }},
  github, {repo: {owner: 'stranske', repo: 'Workflows'}, payload: {}},
  {notice() {}, warning() {}});
  return dispatched;
}

test('native multiline active title suppresses duplicate continuation dispatch', async () => {
  assert.equal((await dispatch([{status: 'in_progress', display_title: 'Merge Sync PRs [dev-tool]\nsame-key'}])).length, 0);
});
test('changed key waits for the incumbent, failed attempt remains eligible and successful key is consumed', async () => {
  assert.equal((await dispatch([{status: 'in_progress', display_title: 'Merge Sync PRs [dev-tool]\nother-key'}])).length, 0);
  assert.equal((await dispatch([{status: 'completed', conclusion: 'success', display_title: 'Merge Sync PRs [dev-tool]\nother-key'}])).length, 1);
  assert.equal((await dispatch([{status: 'completed', conclusion: 'success', display_title: 'Merge Sync PRs [dev-tool]\nsame-key'}])).length, 0);
  assert.equal((await dispatch([{status: 'completed', conclusion: 'failure', display_title: 'Merge Sync PRs [dev-tool]\nsame-key'}])).length, 1);
});
test('duplicate rows dispatch once and active delivery retains candidate priority', async () => {
  assert.equal((await dispatch([], [continuation, continuation])).length, 1);
  assert.equal((await dispatch([{status: 'queued', display_title: '  Merge Sync PRs [delivery]\nkey'}], [{...continuation, lane: 'candidate'}])).length, 0);
});

test('different due keys submit one writer so the pending queue cannot replace an earlier intent', async () => {
  assert.equal((await dispatch([], [continuation, {...continuation, continuation_key: 'other-key'}])).length, 1);
});

test('a completed key covers only observations through its completion time', async () => {
  const intent = {...continuation, resume_after: '2026-11-19T17:55:15.099Z'};
  const run = {status: 'completed', conclusion: 'success', display_title: 'Merge Sync PRs [dev-tool]\nsame-key'};
  const earlier = {...run, updated_at: '2026-11-19T17:52:00Z'};
  const atObservation = {...run, updated_at: intent.resume_after};
  assert.equal((await dispatch([earlier], [intent])).length, 1);
  assert.equal((await dispatch([atObservation, earlier], [intent])).length, 0);
  assert.equal((await dispatch([{...run, updated_at: '2026-11-19T18:04:30Z'}], [intent])).length, 0);
  assert.equal((await dispatch([run], [intent])).length, 0);
  assert.equal((await dispatch([earlier], [continuation])).length, 0);
});


test('review recovery dispatches once and a terminal failure does not reauthorize it', async () => {
  const recovered = { ...continuation, lane: 'campaign', reason: 'review_recovered',
    continuation_key: 'review-1234567890abcdefabcd', resume_after: '2026-11-26T15:22:00Z' };
  const title = `Merge Sync PRs [campaign] ${recovered.continuation_key}`;
  assert.equal((await dispatch([], [recovered, recovered])).length, 1);
  assert.equal((await dispatch([{ status: 'queued', display_title: title }], [recovered])).length, 0);
  assert.equal((await dispatch([{
    status: 'completed', conclusion: 'failure', display_title: title,
    updated_at: '2026-11-26T15:23:00Z',
  }], [recovered])).length, 0);
});


test('authored refresh holds blocked peers and dispatches only verified receiver scope', async () => {
  const campaign = require('../consumer_sync/sync_dependency_campaign');
  const registered = ['stranske/Ready', 'stranske/Template'];
  const ready = { schema: 'workflows-generated-delivery-handoff/v1',
    repository: registered[0], pr: 701, head_sha: 'a'.repeat(40),
    branch: 'sync/workflows-delivery', delivery_generation: 'generation', plan_id: 'plan',
    plan_scope: 'full', source_commit: 'b'.repeat(40),
    disposition: 'current', blocker_owner: 'maint-71', next_command: 'await-checks',
    check_state: 'pending', review_state: 'clear',
    continuation: { class: 'transient', lane: 'delivery', key: 'ready',
      reason: 'checks_pending', resume_after: '2026-11-26T08:48:00Z' } };
  const blocked = { ...ready, repository: registered[1], pr: 1122 };
  const excluded = { ...ready, repository: 'stranske/Collab-Admin' };
  const recovered = { ...ready, continuation: { ...ready.continuation, lane: 'campaign',
    key: 'review-1234567890abcdefabcd', reason: 'review_recovered' } };

  const observe = async (records, blockedKeys = [], dry = false) => {
    const outputs = {};
    await refresh(name => name === 'fs' ? { writeFileSync() {} } : {
      ...campaign,
      runCampaign: async options => {
        assert.equal(options.observeContinuations, !dry);
        return { state: { delivery_handoffs: records, handoff_verification_blocked_keys: blockedKeys } };
      },
    }, { env: { REGISTERED_REPOS: registered.join(','), CAMPAIGN_DRY_RUN: String(dry) } },
    {}, { payload: {} }, {
      setOutput(key, value) { outputs[key] = JSON.parse(value); },
      summary: { addHeading() { return this; }, addList() { return this; }, async write() {} },
    });
    const handoffs = outputs.maint71_delivery_handoffs;
    const posts = dry ? [] : await dispatch([], outputs.maint71_continuations, { handoffs, registered });
    return { handoffs, posts };
  };

  const blockedKey = `${blocked.repository}#${blocked.pr}`;
  assert.deepEqual((await observe([recovered, blocked], [blockedKey])).posts, []);
  assert.deepEqual(await observe([excluded]), { handoffs: [], posts: [] });
  assert.deepEqual((await observe([recovered], [], true)).posts, []);
  const scoped = await observe([ready, blocked], [blockedKey]);
  assert.deepEqual(scoped.handoffs.map(record => record.repository), [ready.repository]);
  assert.deepEqual(scoped.posts.map(request => request.inputs.repos), [ready.repository]);
  const full = await observe([recovered]);
  assert.deepEqual(full.posts.map(request => request.inputs.repos), [registered.join(',')]);
});

test('retired LMS continuation cannot dispatch while ordinary work remains eligible', async () => {
  const retired = {
    ...continuation, repository: 'stranske/learning-management-system', pr: 894, lane: 'campaign',
    immutable_handoff: {
      plan_id: 'sha256:85d52756110e5b601217807165f26daad2dcf0f8f9d50a6df6c84e184882a2f1',
      plan_scope: 'source-delta', scope_base_sha: '70859ce7b5706fa8dbcabda77dfecb18a0d89e38',
      source_commit: 'a38a0cadea7801fd9aec74e76268f8b0140ed208',
    },
    campaign_no_change_evidence_json: '{"results":[]}',
  };
  assert.deepEqual(await dispatch([], [retired]), []);
  const ordinary = await dispatch([], [retired, continuation]);
  assert.equal(ordinary.length, 1);
  assert.equal(ordinary[0].inputs.active_sync_hash, 'dev-tool');
});

function lmsPublication() {
  const { MARKER, RECEIVER } = require('../consumer_sync/no_impact_handoff');
  const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
  const end = '3562ab63febeb2134e57b6191ed3892050449186';
  const start = 'c4302cebccec3fd6c2f56715e16f55f93037a739';
  const bound = { plan_id: 'sha256:856033459e0c2b6136d7438721e8a489707de3fe35fd2ef6ea528e76403cb104',
    plan_scope: 'source-delta', source_commit: end, scope_base_sha: start };
  const row = { ...continuation, repository: RECEIVER, lane: 'campaign', immutable_handoff: bound,
    campaign_no_change_evidence_json: '{"results":[]}' };
  const head = 'b'.repeat(40);
  const record = { durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    plan_id: bound.plan_id, generation: 'generation', repository: RECEIVER, desired_tree_hash: 'e'.repeat(40),
    source_commit: end, lease_expires_at: '2026-12-06T02:09:58Z' };
  const branch = 'sync/workflows-delivery';
  Object.assign(row, { branch, head_sha: head });
  const publication = { pr: { number: row.pr, state: 'open', head: { sha: head, ref: branch, repo: { full_name: RECEIVER } },
    base: { ref: 'main', repo: { full_name: RECEIVER } }, body: MARKER + '\n' + formatDeliveryRecord(record) },
    refs: [{ ref: 'refs/heads/' + branch, object: { sha: head } }],
    commit: { sha: head, commit: { verification: { verified: true, reason: 'valid' },
      message: `Consumer-sync plan ID: ${bound.plan_id}\nPlan scope: source-delta\nScope base SHA: ${start}\nSource commit: ${end}\nNative no-impact producer run: 71\nNative no-impact producer attempt: 1\nNative no-impact source receipt run: 70\nNative no-impact archive SHA256: ${'a'.repeat(64)}\nNative no-impact ownership policy SHA256: ${'b'.repeat(64)}` } },
    run: { id: 71, run_attempt: 1, status: 'completed', conclusion: 'success' } };
  return { row: { ...row, cleanup_branches: false }, publication, bound, marker: MARKER };
}

test('bound LMS continuation requests a fresh native verifier, with both source endpoints preserved', async () => {
  const { row, publication, bound } = lmsPublication();
  const [post] = await dispatch([], [row], null, publication);
  assert.equal(post.inputs.native_lms_continuation, 'true');
  assert.equal(post.inputs.cleanup_branches, 'false');
  assert.deepEqual(JSON.parse(post.inputs.immutable_handoff_json), bound);
  const retried = { ...publication, run: { ...publication.run, run_attempt: 2, status: 'queued' } };
  assert.deepEqual(await dispatch([], [row], null, retried), []);
  for (const key of ['scope_base_sha', 'source_commit']) {
    assert.deepEqual(await dispatch([], [{ ...row, immutable_handoff: { ...bound, [key]: 'f'.repeat(40) } }], null, publication), []);
  }
});

test('stripping the native marker never enters the ordinary campaign scope or queue', async () => {
  const { row, publication, marker } = lmsPublication();
  publication.pr.body = publication.pr.body.replace(marker, '');
  const rejected = await dispatch([], [row], null, publication);
  assert.deepEqual(rejected, [], 'no ordinary campaign dispatch, even with cleanup=false');
  const next = await dispatch([], [row, continuation], null, publication);
  assert.deepEqual(next.map(post => post.inputs.active_sync_hash), ['dev-tool']);
});

test('an authenticated ordinary closed or open LMS owner may use ordinary continuation', async () => {
  const { row, publication, marker } = lmsPublication();
  publication.pr.body = publication.pr.body.replace(marker, '');
  publication.commit.commit.message = publication.commit.commit.message.split('\nNative no-impact')[0];
  for (const state of ['open', 'closed']) {
    publication.pr.state = state;
    publication.open = state === 'open' ? [publication.pr] : [];
    const [post] = await dispatch([], [row], null, publication);
    assert.equal(post.inputs.active_sync_hash, 'campaign');
    assert.equal(post.inputs.native_lms_continuation, undefined);
    assert.equal(post.inputs.cleanup_branches, 'false');
  }
});

test('closed native and ambiguous, moved or unreadable LMS ownership cannot enqueue a continuation', async () => {
  const { row, publication, marker } = lmsPublication();
  const ordinaryBody = publication.pr.body.replace(marker, '');
  for (const observed of [
    { ...publication, pr: { ...publication.pr, state: 'closed' }, open: [] },
    { ...publication, pr: { ...publication.pr, state: 'closed', body: ordinaryBody }, open: [] },
    { ...publication, open: [publication.pr, { ...publication.pr, number: row.pr + 1 }] },
    { ...publication, refs: [{ ...publication.refs[0], object: { sha: 'a'.repeat(40) } }] },
    { ...publication, unreadable: true },
  ]) {
    assert.deepEqual(await dispatch([], [row], null, observed), []);
  }
});

test('a same-plan grouped campaign cannot send an LMS head around the ownership check', async () => {
  const { row, publication, bound, marker } = lmsPublication();
  const scope = { registered: ['stranske/Ready', row.repository],
    handoffs: [{ repository: row.repository, branch: row.branch, pr: row.pr, head_sha: row.head_sha, ...bound }] };
  const other = { ...row, repository: 'stranske/Ready' };
  assert.deepEqual(await dispatch([], [other], scope, publication), []);
  publication.pr.body = publication.pr.body.replace(marker, '');
  assert.deepEqual(await dispatch([], [other], scope, publication), []);
  publication.commit.commit.message = publication.commit.commit.message.split('\nNative no-impact')[0];
  assert.equal((await dispatch([], [other], scope, publication)).length, 1);
});

test('a native marker removed while reading the producer attempt keeps the shared queue untouched', async () => {
  const { row, publication, marker } = lmsPublication();
  publication.afterRunRead = () => { publication.pr.body = publication.pr.body.replace(marker, ''); };
  assert.deepEqual(await dispatch([], [row], null, publication), []);
});
