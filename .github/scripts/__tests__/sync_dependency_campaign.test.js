'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const {
  CAMPAIGN_TITLE,
  CAMPAIGN_TITLE_PATTERN,
  buildQueueItem,
  collectActiveBotThreads,
  discoverRepoWork,
  ensureLabel,
  findCampaignIssue,
  formatCampaignBody,
  formatCampaignMarker,
  formatCampaignRunSummaryMarkdown,
  formatDryRunSummary,
  isDependabotPullRequest,
  isOwnerExcludedRepository,
  isSyncPullRequest,
  mergeCampaignState,
  mergeDeliveryHandoffs,
  reconcileClosedDeliveryHandoffs,
  verifyIncomingDeliveryHandoffs,
  normalizeDeliveryHandoff,
  paginateWithRetry,
  parseCampaignMarker,
  planMaint71Continuations,
  selectMaint71ContinuationRepos,
  replaceCampaignMarker,
  runCampaign,
  verboseDryRunLoggingEnabled,
  validateCampaignState,
} = require('../consumer_sync/sync_dependency_campaign.js');

test('campaign uses bot-agnostic public terminology while recognizing the legacy title', () => {
  assert.equal(CAMPAIGN_TITLE, 'Sync/Dependency campaign queue');
  assert.equal(CAMPAIGN_TITLE_PATTERN.test(CAMPAIGN_TITLE), true);
  assert.equal(CAMPAIGN_TITLE_PATTERN.test('Sync/Dependabot campaign queue'), true);
});

test('ensureLabel refreshes stale metadata on an existing campaign label', async () => {
  const updates = [];
  const github = {
    rest: {
      issues: {
        getLabel: async () => ({
          data: {
            color: '0e8a16',
            description: 'Sync/Dependabot campaign queue',
          },
        }),
        updateLabel: async (params) => {
          updates.push(params);
          return { data: params };
        },
      },
    },
  };

  await ensureLabel(
    github,
    'stranske',
    'Workflows',
    'campaign:sync-dependabot',
    '0e8a16',
    'Sync/dependency campaign queue',
    console,
  );

  assert.deepEqual(updates, [{
    owner: 'stranske',
    repo: 'Workflows',
    name: 'campaign:sync-dependabot',
    new_name: 'campaign:sync-dependabot',
    color: '0e8a16',
    description: 'Sync/dependency campaign queue',
  }]);
});

test('mergeDeliveryHandoffs retains one current record per generated PR', () => {
  const stale = {
    schema: 'workflows-generated-delivery-handoff/v1', repository: 'stranske/Ready', pr: 11,
    head_sha: 'old', delivery_generation: 'g1', disposition: 'awaiting-checks',
    blocker_owner: 'ci', next_command: 'await-required-checks',
    check_state: 'checks_pending', review_state: 'clear',
  };
  const current = {
    ...stale, head_sha: 'new', delivery_generation: 'g2', disposition: 'review-blocked',
    blocker_owner: 'closer', next_command: 'resolve-active-review-threads',
    check_state: 'ready', review_state: 'blocked',
  };
  assert.deepEqual(mergeDeliveryHandoffs([stale], [current], '2026-08-02T00:00:00Z'), [{
    ...current,
    branch: '',
    lane: '',
    plan_id: '',
    plan_scope: '',
    scope_base_sha: '',
    source_commit: '',
    canary_baseline_evidence_json: '',
    campaign_no_change_evidence_json: '',
    continuation: { class: '', lane: '', reason: '', resume_after: '', key: '' },
    observed_at: '2026-08-02T00:00:00Z',
  }]);
});

test('closed delivery reconciliation terminalizes only matching retained identities', async () => {
  const base = {
    schema: 'workflows-generated-delivery-handoff/v1', repository: 'stranske/Ready',
    pr: 11, branch: 'deps/sync-dev-versions-abc', head_sha: 'exact-head',
    delivery_generation: 'generation-1', plan_id: 'immutable-plan',
    source_commit: 'source-commit', disposition: 'review-blocked',
    blocker_owner: 'maint-71', next_command: 'resolve-active-review-threads',
    check_state: 'ready', review_state: 'blocked',
    continuation: { class: 'actionable', lane: 'dev-tool', reason: 'review_blocked', key: 'old-key' },
  };
  let calls = 0;
  const api = { rest: { pulls: { get: async () => {
    calls += 1;
    return { data: { state: 'closed', merged_at: null,
      head: { sha: 'exact-head', ref: 'deps/sync-dev-versions-abc' } } };
  } } } };
  const withRetry = (operation) => operation(api);
  const { records, errors } = await reconcileClosedDeliveryHandoffs(
    [base], [], api, withRetry, '2026-09-25T00:00:00Z',
  );
  assert.deepEqual(errors, []);
  assert.equal(calls, 1);
  assert.equal(records[0].continuation.class, 'terminal');
  assert.equal(records[0].disposition, 'closed');
  assert.equal(records[0].plan_id, base.plan_id);
  assert.equal(records[0].source_commit, base.source_commit);
  assert.equal(records[0].head_sha, base.head_sha);
  assert.equal(records[0].check_state, 'ready');
  assert.equal(records[0].review_state, 'blocked');
  const merged = mergeDeliveryHandoffs([base], records, '2026-09-25T00:00:00Z');
  assert.equal(merged[0].continuation.class, 'terminal');
  assert.equal(mergeDeliveryHandoffs(merged, [{ ...base,
    observed_at: '2026-09-24T23:59:00Z',
  }], '2026-09-25T00:01:00Z')[0].continuation.class, 'terminal');
  assert.equal(mergeDeliveryHandoffs(merged, [{ ...base,
    observed_at: '2026-09-25T00:02:00Z',
  }], '2026-09-25T00:03:00Z')[0].continuation.class, 'actionable');
  assert.equal(mergeCampaignState({ delivery_handoffs: merged }, [],
    '2026-09-25T00:01:00Z', { deliveryHandoffRecords: [{ ...base,
      observed_at: '2026-09-24T23:59:00Z',
    }] }).delivery_handoffs[0].continuation.class, 'terminal');
  assert.equal(mergeCampaignState({ delivery_handoffs: merged }, [],
    '2026-09-25T00:03:00Z', { deliveryHandoffRecords: [{ ...base,
      observed_at: '2026-09-25T00:02:00Z',
    }] }).delivery_handoffs[0].continuation.class, 'actionable');
  const reopened = mergeDeliveryHandoffs(merged, [{ ...base,
    observed_at: '2026-09-25T00:02:00Z',
  }], '2026-09-25T00:03:00Z');
  assert.equal(mergeDeliveryHandoffs(reopened, records,
    '2026-09-25T00:04:00Z')[0].continuation.class, 'actionable');
  const newIdentity = mergeDeliveryHandoffs(merged, [{ ...base,
    head_sha: 'new-head', delivery_generation: 'generation-2',
    observed_at: '2026-09-25T00:02:00Z',
  }], '2026-09-25T00:03:00Z');
  assert.equal(mergeDeliveryHandoffs(newIdentity, records,
    '2026-09-25T00:04:00Z')[0].head_sha, 'new-head');

  for (const pr of [
    { state: 'open', head: { sha: base.head_sha, ref: base.branch } },
    { state: 'open', head: { sha: 'new-head', ref: base.branch } },
    { state: 'closed', head: { sha: 'changed-head', ref: 'other-branch' } },
  ]) {
    const client = { rest: { pulls: { get: async () => ({ data: pr }) } } };
    const observed = await reconcileClosedDeliveryHandoffs([base], [], client,
      (operation) => operation(client), '2026-09-25T00:00:00Z');
    assert.equal(observed.records.length, 0);
    assert.equal(mergeDeliveryHandoffs([base], observed.records)[0].disposition, 'review-blocked');
    if (pr.state === 'open' && pr.head.sha !== base.head_sha) {
      assert.deepEqual(observed.blockedKeys, ['stranske/Ready#11']);
    }
  }
  const changedClient = { rest: { pulls: { get: async () => ({ data: {
    state: 'closed', merged_at: null,
    head: { sha: 'changed-head', ref: base.branch },
  } }) } } };
  const changed = await reconcileClosedDeliveryHandoffs([base], [], changedClient,
    (operation) => operation(changedClient), '2026-09-25T00:00:00Z');
  assert.equal(changed.records[0].continuation.reason, 'closed-pr-identity-changed');
  assert.equal(changed.records[0].head_sha, base.head_sha);
  assert.equal(changed.records[0].closure_observed_head_sha, 'changed-head');
  assert.equal(changed.records[0].disposition, 'closed');
  assert.equal(mergeDeliveryHandoffs([base], changed.records)[0].closure_observed_head_sha, 'changed-head');
  const failed = { rest: { pulls: { get: async () => { throw new Error('API unavailable'); } } } };
  const unknown = await reconcileClosedDeliveryHandoffs([base], [], failed,
    (operation) => operation(failed), '2026-09-25T00:00:00Z');
  assert.equal(unknown.records.length, 0);
  assert.match(unknown.errors[0], /API unavailable/);
  const warning = validateCampaignState({ items: [], stats: {},
    handoff_reconciliation_errors: unknown.errors });
  assert.equal(warning.status, 'warning');
  assert.ok(warning.blockers.includes('handoff-reconciliation-error'));
});

test('owner-excluded cached and incoming handoffs never reach reconciliation APIs', async () => {
  const handoff = {
    schema: 'workflows-generated-delivery-handoff/v1', repository: 'STRANSKE/cOLLAB-aDMIN',
    pr: 19, branch: 'sync/workflows-delivery', head_sha: 'exact-head',
    delivery_generation: 'generation-1', plan_id: 'immutable-plan', source_commit: 'source-commit',
    disposition: 'review-blocked', blocker_owner: 'maint-71', next_command: 'resolve-active-review-threads',
    check_state: 'ready', review_state: 'blocked',
    continuation: { class: 'transient', lane: 'delivery', reason: 'waiting', resume_after: '2026-10-12T00:00:00Z' },
  };
  let calls = 0;
  const api = { rest: { pulls: { get: async () => { calls += 1; return { data: {} }; } } } };
  const retry = (operation) => operation(api);
  assert.equal(isOwnerExcludedRepository(handoff.repository), true);
  assert.deepEqual(await verifyIncomingDeliveryHandoffs([handoff], api, retry), {
    records: [], errors: [], blockedKeys: [],
  });
  assert.deepEqual(await reconcileClosedDeliveryHandoffs([handoff], [], api, retry), {
    records: [], errors: [], blockedKeys: [], reassessments: [],
  });
  assert.equal(calls, 0);
});

test('eligible cached handoffs still reconcile through the API', async () => {
  const handoff = {
    schema: 'workflows-generated-delivery-handoff/v1', repository: 'stranske/Ready',
    pr: 21, branch: 'sync/workflows-delivery', head_sha: 'exact-head',
    delivery_generation: 'generation-1', plan_id: 'immutable-plan', source_commit: 'source-commit',
    disposition: 'review-blocked', blocker_owner: 'maint-71', next_command: 'resolve-active-review-threads',
    check_state: 'ready', review_state: 'blocked',
    continuation: { class: 'transient', lane: 'delivery', reason: 'waiting', resume_after: '2026-10-12T00:00:00Z' },
  };
  let calls = 0;
  const api = { rest: { pulls: { get: async () => {
    calls += 1;
    return { data: { state: 'closed', merged_at: null, head: { sha: 'exact-head', ref: 'sync/workflows-delivery' } } };
  } } } };
  const result = await reconcileClosedDeliveryHandoffs([handoff], [], api, (operation) => operation(api));
  assert.equal(calls, 1);
  assert.equal(result.records[0].repository, 'stranske/Ready');
});

test('public formatter removes cached excluded rows and does not reuse their aggregate counts', () => {
  const body = formatCampaignBody({
    updated_at: '2026-10-13T00:00:00Z',
    items: [{ repo: 'stranske/Collab-Admin', pr_number: 4, status: 'local-codex-claimed', lease: { owner: 'x' } }],
    delivery_handoffs: [{ repository: 'stranske/Collab-Admin', pr: 4 }],
    errors: [{ repo: 'stranske/Collab-Admin', error: 'cached failure' }],
    source_review_history: [{ repo: 'STRANSKE/collab-admin', source_review_key: 'cached' }],
    handoff_reconciliation_errors: ['STRANSKE/collab-admin#4: cached'],
    handoff_verification_blocked_keys: ['stranske/Collab-Admin#4'],
    stats: {
      repos_checked: 1, repos_requested: 1, sync_prs_open: 1, dependabot_prs_open: 1,
      local_codex_claims: { count: 1, items: [{ repo: 'stranske/Collab-Admin' }] },
    },
  });
  assert.equal(body.includes('Collab-Admin'), false);
  assert.equal(body.includes('unavailable-after-owner-exclusion'), true);
  const marker = formatCampaignMarker({
    items: [], source_review_history: [{ repo: 'stranske/Collab-Admin' }],
    handoff_reconciliation_errors: ['stranske/Collab-Admin#4: cached'],
    handoff_verification_blocked_keys: ['stranske/Collab-Admin#4'],
    stats: { local_codex_claims: { count: 1, items: [{ repo: 'stranske/Collab-Admin' }] } },
  });
  assert.equal(marker.includes('Collab-Admin'), false);
  const claimsOnly = formatCampaignMarker({ items: [], stats: {
    local_codex_claims: { count: 1, items: [{ repo: 'STRANSKE/collab-admin' }] },
  } });
  assert.equal(claimsOnly.toLowerCase().includes('collab-admin'), false);
  assert.equal(claimsOnly.includes('unavailable-after-owner-exclusion'), true);
  for (const history of [
    { source_review_key: 'stranske/Workflows:sync:hash', matching_item_id: 'sync-review-comments:STRANSKE/Collab-Admin#4:hash' },
    { source_review_key: 'stranske/Workflows:sync:hash', matching_pr_url: 'https://github.com/stranske/Collab-Admin/pull/4' },
  ]) {
    const compact = formatCampaignMarker({ items: [], source_review_history: [history] });
    assert.equal(compact.toLowerCase().includes('collab-admin'), false);
  }
});

test('failed eligible scan projects an excluded nested source-fix candidate back to a claimable queue item', () => {
  const cached = {
    id: 'sync-review-comments:stranske/Ready#9:new', repo: 'stranske/Ready', pr_number: 9,
    pr_url: 'https://github.com/stranske/Ready/pull/9', status: 'local-codex-source-fixed-candidate',
    lease: null,
    source_fixed_candidate: {
      matching_item_id: 'sync-review-comments:STRANSKE/Collab-Admin#4:old',
      matching_pr_url: 'https://github.com/stranske/Collab-Admin/pull/4', finished_at: '2026-10-13T00:00:00Z',
    },
  };
  // Discovery failed for the eligible repository, so mergeCampaignState deliberately
  // retains its active cached record. The public marker must still remove the excluded
  // nested candidate and make the retained eligible work claimable again.
  const retained = mergeCampaignState({ items: [cached] }, [], '2026-10-14T00:00:00Z', {
    failedRepos: ['stranske/Ready'], reposRequested: 1, reposChecked: 0, reposFailed: 1,
  });
  assert.equal(retained.items[0].status, 'local-codex-source-fixed-candidate');
  const body = formatCampaignBody(retained);
  const marker = parseCampaignMarker(formatCampaignMarker(retained));
  const projected = marker.items.find((item) => item.id === cached.id);
  assert.match(body, /stranske\/Ready#9/);
  assert.doesNotMatch(`${body}\n${JSON.stringify(marker)}`, /Collab-Admin/i);
  assert.equal(projected.status, 'needs-local-codex');
  assert.equal(projected.source_fixed_candidate, null);
  assert.equal(marker.stats.items_source_fixed_candidates, 0);
  assert.equal(marker.stats.items_claimable_local_codex, 1);
});

test('owner projection only restores candidate-derived queue status', () => {
  const marker = parseCampaignMarker(formatCampaignMarker({ items: [
    {
      id: 'ready-finished', repo: 'stranske/Ready', pr_number: 1, status: 'local-codex-finished',
      source_fixed_candidate: { matching_item_id: 'sync-review-comments:stranske/Collab-Admin#4:old' },
    },
    {
      id: 'ready-blocked', repo: 'stranske/Ready', pr_number: 2, status: 'blocked',
      source_fixed_candidate: { matching_item_id: 'sync-review-comments:stranske/Collab-Admin#4:old' },
    },
    {
      id: 'ready-leased', repo: 'stranske/Ready', pr_number: 3, status: 'local-codex-claimed',
      lease: { owner: 'maint-71', expires_at: '2026-10-14T02:00:00Z' },
      source_fixed_candidate: { matching_item_id: 'sync-review-comments:stranske/Collab-Admin#4:old' },
    },
  ] }));
  assert.equal(marker.stats.status_counts['local-codex-finished'], 1);
  assert.equal(marker.items.find((item) => item.id === 'ready-blocked').status, 'blocked');
  const leased = marker.items.find((item) => item.id === 'ready-leased');
  assert.equal(leased.status, 'local-codex-claimed');
  assert.equal(leased.lease.owner, 'maint-71');
});

test('runCampaign excludes owner-blocked case variants before max-repository discovery', async () => {
  const pullCalls = [];
  const github = {
    paginate: async (method, params) => method === github.rest.pulls.list
      ? (pullCalls.push(`${params.owner}/${params.repo}`), []) : [],
    rest: {
      issues: { listForRepo: async () => ({ data: [] }) },
      pulls: { list: async () => ({ data: [] }) },
    },
  };
  const result = await runCampaign({
    github,
    context: { repo: { owner: 'stranske', repo: 'Workflows' }, runId: 'test-run' },
    repos: ['STRANSKE/cOLLAB-aDMIN', 'stranske/Ready'],
    maxRepos: 1,
    dryRun: true,
    core: { info() {}, warning() {}, setOutput() {} },
  });
  assert.deepEqual(pullCalls, ['stranske/Ready']);
  assert.equal(result.state.stats.repos_requested, 1);
  assert.equal(result.state.stats.repos_checked, 1);
});

test('runCampaign projects failed-scan nested exclusions into state, watcher outputs, labels, and artifacts', async () => {
  const outputs = {};
  const labelCalls = [];
  const cachedItem = {
    id: 'sync-review-comments:stranske/Ready#9:cached', repo: 'stranske/Ready', pr_number: 9,
    pr_url: 'https://github.com/stranske/Ready/pull/9', status: 'local-codex-source-fixed-candidate',
    local_codex_queue_state: 'source-fixed-candidate',
    local_codex_actionable: false,
    local_codex_claimable: false,
    source_fixed_candidate: {
      matching_item_id: 'sync-review-comments:STRANSKE/Collab-Admin#4:old',
      matching_pr_url: 'https://github.com/stranske/Collab-Admin/pull/4',
    },
  };
  const priorMarker = `<!-- sync-dependabot-campaign:v1 ${JSON.stringify({
    schema: 'sync-dependabot-campaign/v1', items: [cachedItem], stats: {
      items_needing_local_codex: 0, items_actionable_local_codex: 0,
      items_claimable_local_codex: 0, items_source_fixed_candidates: 1,
      status_counts: { 'local-codex-source-fixed-candidate': 1 },
    },
  })} -->`;
  const tracker = {
    number: 1836, title: CAMPAIGN_TITLE, body: priorMarker,
    labels: [{ name: 'campaign:sync-dependabot' }],
    html_url: 'https://github.test/stranske/Workflows/issues/1836',
  };
  const github = {
    paginate: async (method) => {
      if (method === github.rest.issues.listForRepo) return [tracker];
      if (method === github.rest.pulls.list) throw new Error('eligible discovery failed');
      throw new Error('unexpected pagination request');
    },
    rest: {
      issues: {
        listForRepo: async () => ({ data: [tracker] }),
        get: async () => ({ data: tracker }),
        getLabel: async ({ name }) => ({ data: {
          color: name === 'campaign:needs-local-codex' ? 'b60205' :
            name === 'campaign:active' ? '1d76db' : '0e8a16',
          description: name === 'campaign:needs-local-codex' ? 'Local Codex watcher should claim queued work' :
            name === 'campaign:active' ? 'Active campaign controller issue' : 'Sync/dependency campaign queue',
        } }),
        addLabels: async (params) => { labelCalls.push(params); return { data: {} }; },
        update: async ({ body }) => ({ data: { ...tracker, body } }),
        removeLabel: async () => { throw new Error('claimable work must keep its watcher label'); },
      },
      pulls: { list: async () => { throw new Error('eligible discovery failed'); } },
    },
  };
  const result = await runCampaign({
    github,
    context: { repo: { owner: 'stranske', repo: 'Workflows' }, runId: 'projected-run' },
    repos: ['stranske/Ready'],
    core: { info() {}, warning() {}, setOutput: (name, value) => { outputs[name] = value; } },
    now: '2026-10-14T00:00:00Z',
  });
  const item = result.state.items.find((entry) => entry.id === cachedItem.id);
  const artifact = JSON.stringify(result.state);
  const signal = formatCampaignRunSummaryMarkdown(result.state, result.issue);
  assert.equal(item.status, 'needs-local-codex');
  assert.equal(item.local_codex_queue_state, 'actionable');
  assert.equal(item.local_codex_actionable, true);
  assert.equal(item.local_codex_claimable, true);
  assert.equal(item.source_fixed_candidate, undefined);
  assert.equal(result.state.validation.status, 'pass');
  assert.equal(outputs.needs_local_codex, 'true');
  assert.equal(outputs.items_claimable_local_codex, '1');
  assert.ok(labelCalls.some((call) => call.labels.includes('campaign:needs-local-codex')));
  assert.doesNotMatch(`${artifact}\n${signal}\n${result.body}`, /Collab-Admin/i);
  assert.match(signal, /Items needing local Codex: 1/);
});

test('terminal handoff revival requires the current PR to be open on the incoming head', async () => {
  const terminal = {
    schema: 'workflows-generated-delivery-handoff/v1', repository: 'stranske/Ready',
    pr: 11, branch: 'deps/sync-dev-versions-abc', head_sha: 'exact-head',
    delivery_generation: 'generation-1', disposition: 'closed', blocker_owner: 'none',
    next_command: 'none', check_state: 'ready', review_state: 'clear',
    observed_at: '2026-09-25T00:00:00Z',
    continuation: { class: 'terminal', lane: 'dev-tool', reason: 'closed' },
  };
  const incoming = { ...terminal, disposition: 'review-blocked',
    blocker_owner: 'maint-71', next_command: 'resolve-active-review-threads',
    observed_at: '2026-09-25T00:02:00Z',
    continuation: { class: 'actionable', lane: 'dev-tool', reason: 'review_blocked' } };
  const clientFor = (state, headSha = 'exact-head') => ({ rest: { pulls: {
    get: async () => ({ data: { state, head: {
      sha: headSha, ref: 'deps/sync-dev-versions-abc',
    } } }),
  } } });
  const closedClient = clientFor('closed');
  const oldCloseAfterReopen = await verifyIncomingDeliveryHandoffs([terminal],
    clientFor('open'), (operation) => operation(clientFor('open')));
  assert.deepEqual(oldCloseAfterReopen.records, []);
  const stillClosed = await verifyIncomingDeliveryHandoffs([terminal],
    closedClient, (operation) => operation(closedClient));
  assert.equal(stillClosed.records.length, 1);
  const closed = await verifyIncomingDeliveryHandoffs([incoming],
    closedClient, (operation) => operation(closedClient));
  assert.deepEqual(closed.records, []);
  const retainedNonterminal = { ...incoming, observed_at: '2026-09-25T00:00:00Z' };
  const delayed = await verifyIncomingDeliveryHandoffs([incoming],
    closedClient, (operation) => operation(closedClient));
  assert.deepEqual(delayed.records, []);
  const settled = await reconcileClosedDeliveryHandoffs([retainedNonterminal], delayed.records,
    closedClient, (operation) => operation(closedClient), '2026-09-25T00:03:00Z');
  assert.equal(settled.records[0].continuation.class, 'terminal');
  const openClient = clientFor('open');
  const open = await verifyIncomingDeliveryHandoffs([incoming],
    openClient, (operation) => operation(openClient));
  assert.equal(open.records.length, 1);
  const changedClient = clientFor('open', 'different-head');
  const changed = await verifyIncomingDeliveryHandoffs([incoming],
    changedClient, (operation) => operation(changedClient));
  assert.deepEqual(changed.records, []);
  assert.match(changed.errors[0], /identity differs/);
  const failedClient = { rest: { pulls: { get: async () => { throw new Error('API down'); } } } };
  const failed = await verifyIncomingDeliveryHandoffs([incoming],
    failedClient, (operation) => operation(failedClient));
  assert.deepEqual(failed.records, []);
  assert.match(failed.errors[0], /API down/);
  assert.deepEqual(failed.blockedKeys, ['stranske/Ready#11']);
});

test('malformed incoming handoff cannot hide a retained closed PR from reconciliation', async () => {
  const retained = {
    schema: 'workflows-generated-delivery-handoff/v1', repository: 'stranske/Ready',
    pr: 11, branch: 'deps/sync-dev-versions-abc', head_sha: 'old-head',
    delivery_generation: 'generation-1', disposition: 'review-blocked',
    blocker_owner: 'maint-71', next_command: 'resolve-active-review-threads',
    check_state: 'ready', review_state: 'blocked',
    continuation: { class: 'actionable', lane: 'dev-tool', reason: 'review_blocked' },
  };
  const malformed = { repository: retained.repository, pr: retained.pr,
    branch: retained.branch, head_sha: retained.head_sha };
  const client = { rest: { pulls: { get: async () => ({ data: {
    state: 'closed', merged_at: null,
    head: { sha: 'later-head', ref: retained.branch },
  } }) } } };
  const retry = (operation) => operation(client);
  const verified = await verifyIncomingDeliveryHandoffs([malformed], client, retry);
  assert.deepEqual(verified.records, []);
  assert.deepEqual(verified.blockedKeys, ['stranske/Ready#11']);
  assert.match(verified.errors[0], /invalid delivery handoff/);
  const reconciled = await reconcileClosedDeliveryHandoffs([retained], verified.records,
    client, retry, '2026-09-25T04:30:00Z');
  assert.equal(reconciled.records[0].continuation.class, 'terminal');
  assert.equal(reconciled.records[0].closure_observed_head_sha, 'later-head');
});

test('plans only due transient Maint 71 lanes and suppresses candidates during delivery', () => {
  const base = {
    schema: 'workflows-generated-delivery-handoff/v1',
    head_sha: 'abc',
    delivery_generation: 'g1',
    disposition: 'awaiting-checks',
    blocker_owner: 'ci',
    next_command: 'await-required-checks',
    check_state: 'checks_pending',
    review_state: 'clear',
    observed_at: '2026-08-15T12:00:00Z',
  };
  const candidate = {
    ...base,
    repository: 'stranske/Travel',
    pr: 11,
    branch: 'sync/workflows-candidate',
    continuation: {
      class: 'transient', lane: 'candidate', reason: 'checks_pending',
      resume_after: '2026-08-15T12:10:00Z',
    },
  };
  const delivery = {
    ...base,
    repository: 'stranske/Ready',
    pr: 12,
    branch: 'sync/workflows-delivery',
    continuation: {
      class: 'transient', lane: 'delivery', reason: 'review_window_pending',
      resume_after: '2026-08-15T12:07:00Z',
    },
  };
  const planned = planMaint71Continuations([candidate, delivery], {
    now: '2026-08-15T12:11:00Z',
  });
  assert.deepEqual(planned.map((item) => item.lane), ['delivery']);
  assert.equal(planMaint71Continuations([candidate], {
    now: '2026-08-15T12:09:59Z',
  }).length, 0);
  assert.deepEqual(planMaint71Continuations([candidate], {
    now: '2026-08-15T12:10:00Z',
  }).map((item) => item.lane), ['candidate']);
  assert.deepEqual(planMaint71Continuations([candidate], {
    now: '2026-08-15T12:10:00.001Z',
  }).map((item) => ({ lane: item.lane, branch: item.branch })), [{
    lane: 'candidate',
    branch: 'sync/workflows-candidate',
  }]);

  const actionableDelivery = {
    ...delivery,
    continuation: {
      class: 'actionable', lane: 'delivery', reason: 'review_blocked', resume_after: '',
    },
  };
  assert.deepEqual(planMaint71Continuations([candidate, actionableDelivery], {
    now: '2026-08-15T12:11:00Z',
  }).map((item) => item.lane), ['candidate']);
});

test('delivery continuation scopes only exact-plan delivery branches, not candidates or manual admin', () => {
  const binding = {
    plan_id: 'plan-current', plan_scope: 'source-delta',
    scope_base_sha: 'base', source_commit: 'source-current',
  };
  const handoff = (repository, branch, overrides = {}) => ({
    schema: 'workflows-generated-delivery-handoff/v1',
    repository, pr: 12, branch, head_sha: 'head', delivery_generation: 'generation',
    disposition: 'awaiting-review-settlement', blocker_owner: 'reviewers',
    next_command: 'rerun-after:2026-09-20T03:00:00Z',
    check_state: 'ready', review_state: 'clear', observed_at: '2026-09-20T02:00:00Z',
    ...binding,
    continuation: {
      class: 'transient', lane: branch === 'sync/workflows-delivery' ? 'delivery' : 'candidate',
      reason: 'reviewer_settlement_pending', resume_after: '2026-09-20T03:00:00Z',
    },
    ...overrides,
  });
  const records = [
    handoff('stranske/Collab-Admin', 'sync/workflows-delivery'),
    handoff('stranske/Ready', 'sync/workflows-delivery'),
    handoff('stranske/Travel', 'sync/workflows-candidate'),
    handoff('stranske/Other', 'sync/workflows-delivery', { plan_id: 'plan-other' }),
  ];
  const registered = ['stranske/Collab-Admin', 'stranske/Ready', 'stranske/Travel', 'stranske/Other'];
  const continuation = { lane: 'delivery', immutable_handoff: binding };
  assert.deepEqual(selectMaint71ContinuationRepos(continuation, records, registered), ['stranske/Ready']);
  assert.deepEqual(selectMaint71ContinuationRepos(
    { lane: 'campaign', immutable_handoff: binding }, records, registered,
  ), ['stranske/Ready', 'stranske/Travel', 'stranske/Other']);
  assert.deepEqual(selectMaint71ContinuationRepos(
    { lane: 'delivery', immutable_handoff: { ...binding, source_commit: 'stale' } },
    records, registered,
  ), []);
  const nonManual = records.filter((record) => record.repository !== 'stranske/Collab-Admin');
  assert.deepEqual(planMaint71Continuations(nonManual, {
    now: '2026-09-20T03:01:00Z',
  }).map((item) => item.lane), ['delivery']);
  assert.deepEqual(planMaint71Continuations(
    [records[0], records[2]].filter((record) => record.repository !== 'stranske/Collab-Admin'),
    { now: '2026-09-20T03:01:00Z' },
  ).map((item) => item.lane), ['candidate']);
});

test('campaign continuations preserve idempotency and immutable plan bindings', () => {
  const campaign = {
    schema: 'workflows-generated-delivery-handoff/v1',
    repository: 'stranske/Travel',
    pr: 11,
    branch: 'sync/workflows-candidate',
    head_sha: 'abc',
    delivery_generation: 'g1',
    disposition: 'awaiting-checks',
    blocker_owner: 'ci',
    next_command: 'await-required-checks',
    check_state: 'checks_pending',
    review_state: 'clear',
    plan_id: 'plan-abc',
    plan_scope: 'source-delta',
    scope_base_sha: 'base-abc',
    source_commit: 'source-abc',
    continuation: {
      class: 'transient', lane: 'campaign', reason: 'checks_pending',
      resume_after: '2026-08-15T12:10:00Z', key: 'continuation-abc',
    },
  };
  const [planned] = planMaint71Continuations([campaign], {
    now: '2026-08-15T12:10:00Z',
  });
  assert.equal(planned.lane, 'campaign');
  assert.equal(planned.continuation_key, 'continuation-abc');
  assert.deepEqual(planned.immutable_handoff, {
    plan_id: 'plan-abc',
    plan_scope: 'source-delta',
    scope_base_sha: 'base-abc',
    source_commit: 'source-abc',
  });
});

test('campaign-prepared delivery handoffs resume campaign authorization only while open', async () => {
  const preparedDelivery = {
    schema: 'workflows-generated-delivery-handoff/v1',
    repository: 'stranske/Travel-Plan-Permission',
    pr: 1480,
    branch: 'sync/workflows-delivery',
    head_sha: 'delivery-head',
    delivery_generation: 'delivery-generation',
    disposition: 'current',
    blocker_owner: 'maint-71',
    next_command: 'merge-current-delivery',
    check_state: 'ready',
    review_state: 'clear',
    observed_at: '2026-08-31T10:00:00Z',
    continuation: {
      class: 'terminal', lane: 'delivery', reason: 'campaign_prepared',
      resume_after: '', key: 'prepared-delivery-key',
    },
  };
  const planned = planMaint71Continuations([preparedDelivery], {
    now: '2026-08-31T10:00:00Z',
  });
  assert.deepEqual(planned.map((item) => ({ lane: item.lane, reason: item.reason })), [{
    lane: 'campaign', reason: 'campaign_prepared_authorization',
  }]);

  const summary = formatCampaignRunSummaryMarkdown({
    updated_at: '2026-08-31T10:00:00Z', delivery_handoffs: [preparedDelivery], stats: {},
  });
  assert.match(summary, /stranske\/Travel-Plan-Permission#1480: lane=campaign; class=transient;/);
  assert.match(summary, /status=campaign_prepared_authorization; planner=planned/);

  const closedClient = { rest: { pulls: { get: async () => ({ data: {
    state: 'closed', merged_at: null,
    head: { sha: 'delivery-head', ref: 'sync/workflows-delivery' },
  } }) } } };
  const verified = await verifyIncomingDeliveryHandoffs([preparedDelivery],
    closedClient, (operation) => operation(closedClient));
  assert.deepEqual(verified.records, []);
  const reconciled = await reconcileClosedDeliveryHandoffs([preparedDelivery], verified.records,
    closedClient, (operation) => operation(closedClient), '2026-08-31T10:01:00Z');
  assert.equal(reconciled.records[0].continuation.reason, 'closed');
  assert.deepEqual(planMaint71Continuations(mergeDeliveryHandoffs(
    [preparedDelivery], reconciled.records, '2026-08-31T10:01:00Z'),
  { now: '2026-08-31T10:01:00Z' }), []);

  const terminalCandidate = {
    ...preparedDelivery,
    repository: 'stranske/Template',
    pr: 1013,
    branch: 'sync/workflows-candidate',
    continuation: {
      class: 'terminal', lane: 'candidate', reason: 'campaign_prepared',
      resume_after: '', key: 'prepared-candidate-key',
    },
  };
  assert.equal(planMaint71Continuations([terminalCandidate], {
    now: '2026-08-31T10:00:00Z',
  }).length, 0);
});

test('continuation planner verdicts use the full handoff identity and escape summary controls', () => {
  const first = {
    schema: 'workflows-generated-delivery-handoff/v1', repository: 'stranske/Ready', pr: 11,
    head_sha: 'head-1', delivery_generation: 'g1', disposition: 'current',
    blocker_owner: 'maint-71', next_command: 'merge-current-delivery',
    check_state: 'ready', review_state: 'clear', observed_at: '2026-08-31T10:00:00Z',
    continuation: {
      class: 'transient', lane: 'campaign', reason: 'safe\nvalue',
      resume_after: '2026-08-31T10:00:00Z', key: 'shared-key',
    },
  };
  const second = {
    ...first,
    repository: 'stranske/Ready-Two',
    pr: 12,
    head_sha: 'head-2',
    delivery_generation: 'g2',
    observed_at: '2026-08-31T10:01:00Z',
    continuation: { ...first.continuation, reason: 'later' },
  };
  const summary = formatCampaignRunSummaryMarkdown({
    updated_at: '2026-08-31T10:02:00Z', delivery_handoffs: [first, second], stats: {},
  });
  assert.match(summary, /status=safe value; planner=planned/);
  assert.match(summary, /stranske\/Ready-Two#12: lane=campaign; class=transient; status=later; planner=skipped:another-earlier-handoff-for-lane/);
  assert.doesNotMatch(summary, /safe\nvalue/);
});

test('normalizeDeliveryHandoff rejects incomplete restart fields', () => {
  assert.equal(normalizeDeliveryHandoff({
    schema: 'workflows-generated-delivery-handoff/v1', repository: 'stranske/Ready', pr: 11,
    head_sha: 'abc', delivery_generation: 'g1', disposition: 'current',
  }), null);
});

test('mergeCampaignState persists Maint 71 handoffs in the durable marker state', () => {
  const state = mergeCampaignState({}, [], '2026-08-02T00:00:00Z', {
    deliveryHandoffRecords: [{
      schema: 'workflows-generated-delivery-handoff/v1', repository: 'stranske/Ready', pr: 11,
      head_sha: 'abc', delivery_generation: 'g1', disposition: 'current',
      blocker_owner: 'maint-71', next_command: 'merge-current-delivery',
      check_state: 'ready', review_state: 'clear',
    }],
  });
  assert.equal(state.stats.delivery_handoffs_observed, 1);
  assert.equal(state.delivery_handoffs[0].next_command, 'merge-current-delivery');
  assert.equal(parseCampaignMarker(formatCampaignMarker(state)).delivery_handoffs[0].pr, 11);
});

test('mergeCampaignState counts observed handoffs from the current payload only', () => {
  const previous = {
    delivery_handoffs: [{
      schema: 'workflows-generated-delivery-handoff/v1', repository: 'stranske/Ready', pr: 10,
      head_sha: 'prev', delivery_generation: 'g0', disposition: 'merged',
      blocker_owner: 'none', next_command: 'none', check_state: 'ready', review_state: 'clear',
    }],
  };
  const state = mergeCampaignState(previous, [], '2026-08-02T00:00:00Z', {
    deliveryHandoffRecords: [{
      schema: 'workflows-generated-delivery-handoff/v1', repository: 'stranske/Ready', pr: 11,
      head_sha: 'abc', delivery_generation: 'g1', disposition: 'current',
      blocker_owner: 'maint-71', next_command: 'merge-current-delivery',
      check_state: 'ready', review_state: 'clear',
    }],
  });
  assert.equal(state.stats.delivery_handoffs_observed, 1);
  assert.equal(state.delivery_handoffs.length, 2);
});

test('three consecutive identical exceptions create one claim generation and one agent handoff', () => {
  const item = buildQueueItem({
    repoFullName: 'stranske/Ready',
    pr: {
      number: 42,
      title: 'sync workflows',
      html_url: 'https://github.com/stranske/Ready/pull/42',
      head: { sha: 'abc123', ref: 'sync/workflows-deadbeef' },
      base: { ref: 'main' },
    },
    threads: [{ id: 'thread-1', isResolved: false, isOutdated: false, comments_count: 1 }],
    classification: 'sync',
    now: '2026-08-02T00:00:00Z',
    defaultOwner: 'stranske',
  });

  let state = {};
  const observedAts = [
    '2026-08-02T00:00:00Z',
    '2026-08-02T01:00:00Z',
    '2026-08-02T02:00:00Z',
  ];
  for (const observedAt of observedAts) {
    state = mergeCampaignState(state, [{ ...item }], observedAt);
  }

  const matching = state.items.filter((entry) => entry.id === item.id);
  assert.equal(matching.length, 1);
  assert.equal(matching[0].attempts, 0);
  assert.equal(matching[0].status, 'needs-local-codex');
  assert.equal(state.stats.items_claimable_local_codex, 1);
  assert.equal(state.stats.exception_lifecycle.new, 0);
  assert.equal(state.stats.exception_lifecycle.unchanged, 1);
  assert.equal(state.stats.exception_lifecycle.resolved, 0);
  assert.equal(state.stats.exception_lifecycle.re_opened, 0);
  assert.match(
    formatCampaignBody(state),
    /Exception lifecycle \(new\/unchanged\/resolved\/re-opened\): 0\/1\/0\/0/,
  );
});

test('deliberate-break: timestamp-only identity creates duplicate handoffs; real fingerprint does not', () => {
  const base = buildQueueItem({
    repoFullName: 'stranske/Ready',
    pr: {
      number: 77,
      title: 'sync workflows',
      html_url: 'https://github.com/stranske/Ready/pull/77',
      head: { sha: 'fff111', ref: 'sync/workflows-cafe' },
      base: { ref: 'main' },
    },
    threads: [{ id: 'thread-a', isResolved: false, isOutdated: false, comments_count: 2 }],
    classification: 'sync',
    now: '2026-08-02T00:00:00Z',
    defaultOwner: 'stranske',
  });

  // Broken identity wrongly folds updated_at into the fingerprint/id.
  const brokenDiscoveries = [
    { ...base, id: `${base.id}:2026-08-02T00:00:00Z` },
    { ...base, id: `${base.id}:2026-08-02T01:00:00Z` },
    { ...base, id: `${base.id}:2026-08-02T02:00:00Z` },
  ];
  let broken = {};
  for (let i = 0; i < brokenDiscoveries.length; i += 1) {
    broken = mergeCampaignState(broken, [brokenDiscoveries[i]], `2026-08-02T0${i}:00:00Z`);
  }
  assert.equal(
    broken.items.filter((entry) => entry.id.startsWith(`${base.id}:`)).length,
    3,
    'timestamp-in-id break must surface as duplicate handoffs',
  );
  assert.equal(broken.stats.exception_lifecycle.new, 1);

  // Correct fingerprint ignores wall-clock updated_at.
  let good = {};
  for (const observedAt of ['2026-08-02T00:00:00Z', '2026-08-02T01:00:00Z', '2026-08-02T02:00:00Z']) {
    good = mergeCampaignState(good, [{ ...base }], observedAt);
  }
  assert.equal(good.items.filter((entry) => entry.id === base.id).length, 1);
  assert.equal(good.stats.items_claimable_local_codex, 1);
  assert.equal(good.stats.exception_lifecycle.unchanged, 1);
});

test('exception lifecycle counts new, resolved, and re-opened transitions', () => {
  const first = buildQueueItem({
    repoFullName: 'stranske/Ready',
    pr: {
      number: 9,
      title: 'sync',
      html_url: 'https://github.com/stranske/Ready/pull/9',
      head: { sha: 'aaa', ref: 'sync/workflows-aaa' },
      base: { ref: 'main' },
    },
    threads: [{ id: 't1', isResolved: false, isOutdated: false, comments_count: 1 }],
    classification: 'sync',
    now: '2026-08-02T00:00:00Z',
    defaultOwner: 'stranske',
  });
  const second = buildQueueItem({
    repoFullName: 'stranske/Ready',
    pr: {
      number: 10,
      title: 'sync',
      html_url: 'https://github.com/stranske/Ready/pull/10',
      head: { sha: 'bbb', ref: 'sync/workflows-bbb' },
      base: { ref: 'main' },
    },
    threads: [{ id: 't2', isResolved: false, isOutdated: false, comments_count: 1 }],
    classification: 'sync',
    now: '2026-08-02T00:00:00Z',
    defaultOwner: 'stranske',
  });

  const opened = mergeCampaignState({}, [first, second], '2026-08-02T00:00:00Z');
  assert.deepEqual(opened.stats.exception_lifecycle, {
    new: 2, unchanged: 0, resolved: 0, re_opened: 0,
  });

  const resolvedOne = mergeCampaignState(opened, [first], '2026-08-02T01:00:00Z');
  assert.deepEqual(resolvedOne.stats.exception_lifecycle, {
    new: 0, unchanged: 1, resolved: 1, re_opened: 0,
  });

  const reopened = mergeCampaignState(resolvedOne, [first, second], '2026-08-02T02:00:00Z');
  assert.deepEqual(reopened.stats.exception_lifecycle, {
    new: 0, unchanged: 1, resolved: 0, re_opened: 1,
  });
  assert.equal(reopened.items.find((item) => item.id === second.id).status, 'needs-local-codex');
});

test('formats and parses campaign marker', () => {
  const state = {
    schema: 'sync-dependabot-campaign/v1',
    updated_at: '2026-04-21T05:52:00Z',
    stats: { items_needing_local_codex: 1 },
    items: [{ id: 'sync-review-comments:stranske/TPP#850:abc', status: 'needs-local-codex' }],
  };

  const marker = formatCampaignMarker(state);
  const parsed = parseCampaignMarker(`body\n\n${marker}`);

  assert.equal(parsed.updated_at, '2026-04-21T05:52:00Z');
  assert.equal(parsed.items[0].id, 'sync-review-comments:stranske/TPP#850:abc');
  assert.equal(parseCampaignMarker('no marker'), null);
});

test('replaceCampaignMarker updates an existing marker in place', () => {
  const oldState = {
    schema: 'sync-dependabot-campaign/v1',
    updated_at: 'old',
    stats: {},
    items: [],
  };
  const newState = {
    schema: 'sync-dependabot-campaign/v1',
    updated_at: 'new',
    stats: {},
    items: [],
  };

  const body = `prefix\n${formatCampaignMarker(oldState)}\nsuffix`;
  const updated = replaceCampaignMarker(body, newState);

  assert.equal(parseCampaignMarker(updated).updated_at, 'new');
  assert.match(updated, /^prefix/);
  assert.match(updated, /suffix$/);
});

test('detects sync and dependabot pull requests', () => {
  assert.equal(isSyncPullRequest({ head: { ref: 'sync/workflows-abc123' } }), true);
  assert.equal(isSyncPullRequest({ title: 'chore: sync workflow templates' }), true);
  assert.equal(isSyncPullRequest({ labels: [{ name: 'sync' }] }), true);
  assert.equal(isSyncPullRequest({ head: { ref: 'codex/issue-1' } }), false);

  assert.equal(isDependabotPullRequest({ user: { login: 'dependabot[bot]' } }), true);
  assert.equal(isDependabotPullRequest({ head: { ref: 'dependabot/npm/lodash-5' } }), true);
  assert.equal(isDependabotPullRequest({ user: { login: 'renovate[bot]' } }), true);
  assert.equal(isDependabotPullRequest({ head: { ref: 'renovate/non-major-updates' } }), true);
  assert.equal(isDependabotPullRequest({ user: { login: 'stranske' } }), false);
});

test('collectActiveBotThreads keeps active bot review threads only', () => {
  const threads = collectActiveBotThreads([
    {
      id: 'thread-1',
      isResolved: false,
      isOutdated: false,
      path: '.github/workflows/ci.yml',
      line: 12,
      comments: {
        nodes: [
          {
            id: 'comment-1',
            url: 'https://github.test/comment-1',
            body: 'Please tighten this condition.',
            author: { login: 'Copilot' },
            createdAt: '2026-04-20T10:00:00Z',
          },
        ],
      },
    },
    {
      id: 'thread-2',
      isResolved: true,
      path: '.github/workflows/ci.yml',
      comments: { nodes: [{ body: 'resolved', author: { login: 'Copilot' } }] },
    },
    {
      id: 'thread-3',
      isResolved: false,
      isOutdated: false,
      path: '.agents/generated.md',
      comments: { nodes: [{ body: 'ignored path', author: { login: 'Copilot' } }] },
    },
    {
      id: 'thread-4',
      isResolved: false,
      isOutdated: false,
      path: 'README.md',
      comments: { nodes: [{ body: 'human comment', author: { login: 'stranske' } }] },
    },
  ]);

  assert.equal(threads.length, 1);
  assert.equal(threads[0].id, 'thread-1');
  assert.equal(threads[0].path, '.github/workflows/ci.yml');
  assert.equal(threads[0].author, 'Copilot');
});

test('review discovery canonicalizes only terminal bot suffixes across API representations', () => {
  const thread = (id, login, extra = {}) => ({
    id, path: 'scripts/verifier.py', isResolved: false, isOutdated: false,
    comments: { nodes: [{ author: { login }, body: 'A substantive finding.' }] },
    ...extra,
  });
  for (const login of ['chatgpt-codex-connector', 'chatgpt-codex-connector[bot]',
    'CHATGPT-CODEX-CONNECTOR', 'coderabbitai', 'coderabbitai[bot]']) {
    const findings = collectActiveBotThreads([thread('active', login)]);
    assert.equal(findings.length, 1, login);
    assert.equal(findings[0].author, login, 'retain original evidence identity');
  }
  for (const configured of ['custom-reviewer', 'custom-reviewer[bot]']) {
    for (const observed of ['custom-reviewer', 'CUSTOM-REVIEWER[bot]']) {
      assert.equal(collectActiveBotThreads([thread('custom', observed)],
        { botAuthors: [configured] }).length, 1);
    }
    assert.equal(collectActiveBotThreads([thread('not-configured', 'coderabbitai')],
      { botAuthors: [configured] }).length, 0, 'configuration remains authoritative');
  }
  const controls = [
    thread('human', 'stranske'), thread('prefix', 'coderabbitai-unrelated'),
    thread('embedded', 'coderabbitai[bot]-unrelated'),
    thread('resolved', 'coderabbitai', { isResolved: true }),
    thread('outdated', 'chatgpt-codex-connector', { isOutdated: true }),
    thread('ignored', 'coderabbitai', { path: '.agents/generated.md' }),
  ];
  assert.deepEqual(collectActiveBotThreads(controls), []);
  assert.deepEqual(collectActiveBotThreads([thread('anonymous', '')],
    { botAuthors: ['[bot]'] }), [], 'malformed configured suffix cannot allow anonymous authors');
});

test('buildQueueItem creates stable PR-scoped work items', () => {
  const item = buildQueueItem({
    repoFullName: 'stranske/TPP',
    defaultOwner: 'stranske',
    now: '2026-04-21T05:52:00Z',
    pr: {
      number: 850,
      title: 'chore: sync workflow templates',
      html_url: 'https://github.com/stranske/TPP/pull/850',
      head: { ref: 'sync/workflows-abc123', sha: 'abcdef123456' },
      base: { ref: 'main' },
    },
    threads: [
      {
        id: 'thread-1',
        path: '.github/workflows/ci.yml',
        line: 12,
        url: 'https://github.test/comment-1',
        author: 'Copilot',
        body_preview: 'Please tighten this condition.',
        comments_count: 1,
      },
    ],
    currentSyncHash: 'abc123',
  });

  assert.match(item.id, /^sync-review-comments:stranske\/TPP#850:/);
  assert.equal(item.status, 'needs-local-codex');
  assert.equal(item.source_repo, 'stranske/Workflows');
  assert.equal(item.preferred_workdir, 'Workflows');
  assert.deepEqual(item.source_sync, {
    schema: 'sync-dependabot-campaign-source-sync/v1',
    current_sync_hash: 'abc123',
    pr_sync_hash: 'abc123',
    status: 'current',
  });
  assert.match(item.review_signature, /^[0-9a-f]{20}$/);
  assert.match(item.source_review_key, /^stranske\/Workflows:sync:[0-9a-f]{20}$/);
  assert.equal(item.review_thread_count, 1);
});

test('buildQueueItem marks old sync branches as superseded by the current template hash', () => {
  const item = buildQueueItem({
    repoFullName: 'stranske/TPP',
    defaultOwner: 'stranske',
    now: '2026-04-21T05:52:00Z',
    currentSyncHash: 'newhash123456',
    pr: {
      number: 851,
      title: 'chore: sync workflow templates',
      html_url: 'https://github.com/stranske/TPP/pull/851',
      head: { ref: 'sync/workflows-oldhash123456', sha: 'abcdef123456' },
      base: { ref: 'main' },
    },
    threads: [
      {
        id: 'thread-1',
        path: '.github/scripts/bot_comment_auth_coverage.js',
        line: 12,
        url: 'https://github.test/comment-1',
        author: 'Copilot',
        body_preview: 'Please tighten this condition.',
        comments_count: 1,
      },
    ],
  });
  const state = mergeCampaignState(
    {},
    [item],
    '2026-04-21T05:52:00Z',
    { reposRequested: 1, reposChecked: 1, currentSyncHash: 'newhash123456' },
  );
  const body = formatCampaignBody(state);
  const marker = parseCampaignMarker(formatCampaignMarker(state));

  assert.equal(state.current_sync_hash, 'newhash123456');
  assert.equal(item.source_sync.status, 'superseded');
  assert.equal(item.source_sync.pr_sync_hash, 'oldhash123456');
  assert.equal(state.items[0].status, 'local-codex-superseded-sync-candidate');
  assert.equal(state.items[0].local_codex_queue_state, 'superseded-sync-candidate');
  assert.equal(state.items[0].local_codex_actionable, false);
  assert.equal(state.items[0].local_codex_claimable, false);
  assert.equal(state.stats.items_needing_local_codex, 0);
  assert.equal(state.stats.items_actionable_local_codex, 0);
  assert.equal(state.stats.items_claimable_local_codex, 0);
  assert.equal(state.stats.items_superseded_sync_candidates, 1);
  assert.equal(state.stats.status_counts['local-codex-superseded-sync-candidate'], 1);
  assert.deepEqual(state.stats.local_codex_queue_state_counts, {
    'superseded-sync-candidate': 1,
  });
  assert.deepEqual(state.stats.source_sync_status_counts, { superseded: 1 });
  assert.equal(marker.current_sync_hash, 'newhash123456');
  assert.deepEqual(marker.stats.source_sync_status_counts, { superseded: 1 });
  assert.equal(marker.stats.items_superseded_sync_candidates, 1);
  assert.equal(marker.stats.marker_items_retained, 0);
  assert.equal(marker.stats.marker_items_omitted, 1);
  assert.deepEqual(marker.items, []);
  assert.match(body, /No local Codex work is queued/);
  assert.match(body, /Current sync hash: newhash123456/);
  assert.match(body, /Superseded sync candidates: 1/);
  assert.match(body, /Source sync states: superseded=1/);
  assert.match(body, /Source sync state: superseded/);
});

test('mergeCampaignState preserves active items when repo discovery fails', () => {
  const active = {
    id: 'sync-review-comments:stranske/TPP#850:abc',
    status: 'needs-local-codex',
    repo: 'stranske/TPP',
    pr_number: 850,
    updated_at: '2026-04-21T05:30:00Z',
  };

  const state = mergeCampaignState(
    { items: [active] },
    [],
    '2026-04-21T05:52:00Z',
    { reposRequested: 1, reposChecked: 0, reposFailed: 1, failedRepos: ['stranske/TPP'] },
  );

  assert.equal(state.items[0].status, 'needs-local-codex');
  assert.equal(state.items[0].preserved_after_scan_error_at, '2026-04-21T05:52:00Z');
  assert.equal(state.stats.items_needing_local_codex, 1);
});

test('mergeCampaignState preserves claims, expires old leases, and stales missing items', () => {
  const futureClaim = {
    id: 'sync-review-comments:stranske/TPP#850:abc',
    status: 'local-codex-claimed',
    repo: 'stranske/TPP',
    pr_number: 850,
    lease: { owner: 'host:123', expires_at: '2026-04-21T06:30:00Z' },
    attempts: 1,
    updated_at: '2026-04-21T05:30:00Z',
  };
  const expiredClaim = {
    id: 'sync-review-comments:stranske/TPP#851:def',
    status: 'local-codex-claimed',
    repo: 'stranske/TPP',
    pr_number: 851,
    lease: { owner: 'host:123', expires_at: '2026-04-21T05:00:00Z' },
    attempts: 1,
    updated_at: '2026-04-21T05:30:00Z',
  };
  const stalePrevious = {
    id: 'sync-review-comments:stranske/TPP#849:old',
    status: 'needs-local-codex',
    repo: 'stranske/TPP',
    pr_number: 849,
    updated_at: '2026-04-21T05:00:00Z',
  };

  const state = mergeCampaignState(
    { items: [futureClaim, expiredClaim, stalePrevious] },
    [
      { ...futureClaim, status: 'needs-local-codex', review_thread_count: 2 },
      { ...expiredClaim, status: 'needs-local-codex', review_thread_count: 1 },
    ],
    '2026-04-21T05:52:00Z',
    { reposRequested: 1, reposChecked: 1 },
  );

  const byId = new Map(state.items.map((item) => [item.id, item]));
  const body = formatCampaignBody(state);
  const marker = parseCampaignMarker(formatCampaignMarker(state));
  const validation = validateCampaignState(state);

  assert.equal(byId.get(futureClaim.id).status, 'local-codex-claimed');
  assert.equal(byId.get(expiredClaim.id).status, 'needs-local-codex');
  assert.equal(byId.get(stalePrevious.id).status, 'stale');
  assert.equal(state.stats.items_needing_local_codex, 1);
  assert.equal(state.stats.items_claimed, 1);
  assert.deepEqual(state.stats.local_codex_claims, {
    count: 1,
    leases_with_expires_at: 1,
    missing_lease_count: 0,
    next_expires_at: '2026-04-21T06:30:00Z',
    items: [
      {
        id: futureClaim.id,
        repo: 'stranske/TPP',
        pr_number: 850,
        claimed_at: '',
        lease_owner: 'host:123',
        lease_expires_at: '2026-04-21T06:30:00Z',
      },
    ],
  });
  assert.equal(marker.stats.local_codex_claims.next_expires_at, '2026-04-21T06:30:00Z');
  assert.equal(marker.items[0].local_codex_queue_state, 'claimed');
  assert.equal(marker.items[0].local_codex_actionable, false);
  assert.equal(validation.status, 'pass');
  assert.match(body, /Claimed local Codex items: 1/);
  assert.match(body, /Next claim lease expires: 2026-04-21T06:30:00Z/);
});

test('mergeCampaignState flags repeated source-fixed review signatures without hiding the item', () => {
  const now = '2026-04-21T05:52:00Z';
  const finished = buildQueueItem({
    repoFullName: 'stranske/TPP',
    defaultOwner: 'stranske',
    now: '2026-04-21T05:20:00Z',
    pr: {
      number: 850,
      title: 'chore: sync workflow templates',
      html_url: 'https://github.com/stranske/TPP/pull/850',
      head: { ref: 'sync/workflows-old', sha: 'old-sha' },
      base: { ref: 'main' },
    },
    threads: [
      {
        id: 'thread-old',
        path: '.github/scripts/bot_comment_auth_coverage.js',
        line: 12,
        url: 'https://github.test/thread-old',
        author: 'copilot-pull-request-reviewer',
        body_preview: 'Please tighten this auth coverage condition.',
        comments_count: 1,
      },
    ],
  });
  const repeated = buildQueueItem({
    repoFullName: 'stranske/TPP',
    defaultOwner: 'stranske',
    now,
    pr: {
      number: 851,
      title: 'chore: sync workflow templates',
      html_url: 'https://github.com/stranske/TPP/pull/851',
      head: { ref: 'sync/workflows-new', sha: 'new-sha' },
      base: { ref: 'main' },
    },
    threads: [
      {
        id: 'thread-new',
        path: '.github/scripts/bot_comment_auth_coverage.js',
        line: 30,
        url: 'https://github.test/thread-new',
        author: 'copilot-pull-request-reviewer',
        body_preview: 'Please tighten this auth coverage condition.',
        comments_count: 1,
      },
    ],
  });

  const state = mergeCampaignState(
    {
      items: [
        {
          ...finished,
          status: 'local-codex-finished',
          finished_at: '2026-04-21T05:30:00Z',
          result: {
            exit_code: 0,
            summary: 'Handled through the Workflows source path.',
          },
        },
      ],
    },
    [repeated],
    now,
    { reposRequested: 1, reposChecked: 1 },
  );
  const repeatedItem = state.items.find((item) => item.id === repeated.id);
  const marker = parseCampaignMarker(formatCampaignMarker(state));
  const markerItem = marker.items.find((item) => item.id === repeated.id);
  const body = formatCampaignBody(state);

  assert.equal(repeatedItem.status, 'local-codex-source-fixed-candidate');
  assert.equal(repeatedItem.local_codex_queue_state, 'source-fixed-candidate');
  assert.equal(repeatedItem.local_codex_actionable, false);
  assert.equal(repeatedItem.local_codex_claimable, false);
  assert.equal(repeatedItem.source_fixed_candidate.matching_item_id, finished.id);
  assert.equal(repeatedItem.source_fixed_candidate.finished_at, '2026-04-21T05:30:00Z');
  assert.equal(state.source_review_history.length, 1);
  assert.equal(state.source_review_history[0].source_review_key, finished.source_review_key);
  assert.equal(state.stats.items_needing_local_codex, 0);
  assert.equal(state.stats.items_actionable_local_codex, 0);
  assert.equal(state.stats.items_source_fixed_candidates, 1);
  assert.equal(state.stats.status_counts['local-codex-source-fixed-candidate'], 1);
  assert.deepEqual(state.stats.local_codex_queue_state_counts, {
    'source-fixed-candidate': 1,
    finished: 1,
  });
  assert.equal(markerItem, undefined);
  assert.equal(marker.stats.items_source_fixed_candidates, 1);
  assert.equal(marker.stats.marker_items_retained, 0);
  assert.equal(marker.stats.marker_items_omitted, 2);
  assert.equal(marker.source_review_history[0].matching_item_id, finished.id);
  assert.match(body, /No local Codex work is queued/);
  assert.match(body, /Source-fixed candidates: 1/);
  assert.match(body, /Prior source-fix match:/);
});

test('mergeCampaignState marks finished local results without published source changes', () => {
  const now = '2026-04-21T06:52:00Z';
  const state = mergeCampaignState(
    {
      items: [
        {
          id: 'sync-review-comments:stranske/TPP#902:finished',
          status: 'local-codex-finished',
          kind: 'sync-review-comments',
          classification: 'sync',
          repo: 'stranske/TPP',
          pr_number: 902,
          pr_title: 'chore: sync workflow templates',
          pr_url: 'https://github.com/stranske/TPP/pull/902',
          source_repo: 'stranske/Workflows',
          source_sync: {
            schema: 'sync-dependabot-campaign-source-sync/v1',
            current_sync_hash: 'current',
            pr_sync_hash: 'old',
            status: 'superseded',
          },
          result: {
            exit_code: 0,
            summary: 'Implemented locally but did not commit or push because the worktree was dirty.',
          },
          finished_at: now,
          updated_at: now,
        },
      ],
    },
    [],
    now,
    { reposRequested: 1, reposChecked: 1 },
  );

  const item = state.items[0];
  const marker = parseCampaignMarker(formatCampaignMarker(state));
  const body = formatCampaignBody(state);
  const runSummary = formatCampaignRunSummaryMarkdown(state, {
    html_url: 'https://github.com/stranske/Workflows/issues/1836',
  });

  assert.equal(item.local_codex_result_state, 'unpublished-source-work');
  assert.equal(state.stats.items_unpublished_source_results, 1);
  assert.equal(marker.stats.items_unpublished_source_results, 1);
  assert.equal(marker.items[0].local_codex_result_state, 'unpublished-source-work');
  assert.equal(validateCampaignState(state).status, 'pass');
  assert.match(body, /Finished local results without published source changes: 1/);
  assert.match(body, /Local result state: unpublished-source-work/);
  assert.match(runSummary, /Finished local results without published source changes: 1/);
});

test('mergeCampaignState matches source-fixed candidates from compact retained history', () => {
  const now = '2026-04-21T06:52:00Z';
  const repeated = buildQueueItem({
    repoFullName: 'stranske/TPP',
    defaultOwner: 'stranske',
    now,
    pr: {
      number: 852,
      title: 'chore: sync workflow templates',
      html_url: 'https://github.com/stranske/TPP/pull/852',
      head: { ref: 'sync/workflows-new', sha: 'new-sha' },
      base: { ref: 'main' },
    },
    threads: [
      {
        id: 'thread-new',
        path: '.github/scripts/bot_comment_auth_coverage.js',
        line: 30,
        url: 'https://github.test/thread-new',
        author: 'copilot-pull-request-reviewer',
        body_preview: 'Please tighten this auth coverage condition.',
        comments_count: 1,
      },
    ],
  });
  const state = mergeCampaignState(
    {
      source_review_history: [
        {
          source_review_key: repeated.source_review_key,
          review_signature: repeated.review_signature,
          matching_item_id: 'sync-review-comments:stranske/TPP#850:old',
          matching_pr_url: 'https://github.com/stranske/TPP/pull/850',
          finished_at: '2026-04-21T05:30:00Z',
          result_summary: 'Handled through the Workflows source path.',
        },
      ],
      items: Array.from({ length: 3 }, (_value, index) => ({
        id: `active-${index}`,
        status: 'needs-local-codex',
        repo: 'stranske/Other',
        pr_number: index + 1,
      })),
    },
    [repeated],
    now,
    { reposRequested: 1, reposChecked: 1, maxRetainedItems: 1 },
  );
  const repeatedItem = state.items.find((item) => item.id === repeated.id);

  assert.equal(repeatedItem.source_fixed_candidate.matching_item_id, 'sync-review-comments:stranske/TPP#850:old');
  assert.equal(state.source_review_history.length, 1);
  assert.equal(state.items.some((item) => item.status === 'local-codex-finished'), false);
});

test('formatCampaignBody renders queue rows and marker', () => {
  const state = mergeCampaignState(
    {},
    [
      {
        id: 'dependabot-review-comments:stranske/App#10:abc',
        status: 'needs-local-codex',
        kind: 'dependabot-review-comments',
        classification: 'dependabot',
        repo: 'stranske/App',
        pr_number: 10,
        pr_title: 'Bump package',
        pr_url: 'https://github.com/stranske/App/pull/10',
        source_repo: 'stranske/App',
        preferred_workdir: 'App',
        review_thread_count: 1,
        review_threads: [],
      },
    ],
    '2026-04-21T05:52:00Z',
    { reposRequested: 1, reposChecked: 1, dependabotPrsOpen: 1 },
  );

  const body = formatCampaignBody(state);

  assert.match(body, /Sync\/Dependency Campaign Queue/);
  assert.match(body, /Open dependency PRs: 1/);
  assert.match(body, /stranske\/App#10/);
  assert.equal(parseCampaignMarker(body).stats.items_needing_local_codex, 1);
});

test('formatCampaignBody keeps source-fixed candidates out of the visible local queue', () => {
  const state = {
    schema: 'sync-dependabot-campaign/v1',
    updated_at: '2026-04-21T05:52:00Z',
    stats: {
      repos_requested: 1,
      repos_checked: 1,
      active_review_threads: 3,
      items_needing_local_codex: 1,
      items_actionable_local_codex: 1,
      items_source_fixed_candidates: 1,
      items_superseded_sync_candidates: 0,
      status_counts: { 'needs-local-codex': 2 },
    },
    items: [
      {
        id: 'sync-review-comments:stranske/App#22:abc',
        status: 'needs-local-codex',
        kind: 'sync-review-comments',
        classification: 'sync',
        repo: 'stranske/App',
        pr_number: 22,
        pr_title: 'source fixed already',
        pr_url: 'https://github.com/stranske/App/pull/22',
        source_repo: 'stranske/Workflows',
        preferred_workdir: 'Workflows',
        review_thread_count: 2,
        source_fixed_candidate: {
          matching_item_id: 'sync-review-comments:stranske/App#20:old',
          matching_pr_url: 'https://github.com/stranske/App/pull/20',
          finished_at: '2026-04-21T05:30:00Z',
          result_summary: 'Handled in Workflows source.',
        },
        review_threads: [],
      },
      {
        id: 'sync-review-comments:stranske/App#23:def',
        status: 'needs-local-codex',
        kind: 'sync-review-comments',
        classification: 'sync',
        repo: 'stranske/App',
        pr_number: 23,
        pr_title: 'needs source work',
        pr_url: 'https://github.com/stranske/App/pull/23',
        source_repo: 'stranske/Workflows',
        preferred_workdir: 'Workflows',
        review_thread_count: 1,
        review_threads: [],
      },
    ],
  };

  const body = formatCampaignBody(state);

  assert.equal(state.stats.items_needing_local_codex, 1);
  assert.equal(state.stats.items_source_fixed_candidates, 1);
  assert.match(body, /Items needing local Codex: 1/);
  assert.match(body, /Source-fixed candidates: 1/);
  assert.match(body, /\| needs-local-codex \| \[stranske\/App#23\]/);
  assert.doesNotMatch(body, /\| needs-local-codex \| \[stranske\/App#22\]/);
  assert.match(body, /### stranske\/App#22/);
});

test('formatCampaignBody keeps superseded sync candidates out of the visible local queue', () => {
  const state = {
    schema: 'sync-dependabot-campaign/v1',
    updated_at: '2026-04-21T05:52:00Z',
    stats: {
      repos_requested: 1,
      repos_checked: 1,
      active_review_threads: 2,
      items_needing_local_codex: 1,
      items_actionable_local_codex: 1,
      items_source_fixed_candidates: 0,
      items_superseded_sync_candidates: 1,
      status_counts: { 'needs-local-codex': 2 },
    },
    items: [
      {
        id: 'sync-review-comments:stranske/App#22:abc',
        status: 'needs-local-codex',
        kind: 'sync-review-comments',
        classification: 'sync',
        repo: 'stranske/App',
        pr_number: 22,
        pr_title: 'old sync branch',
        pr_url: 'https://github.com/stranske/App/pull/22',
        source_repo: 'stranske/Workflows',
        preferred_workdir: 'Workflows',
        source_sync: {
          schema: 'sync-dependabot-campaign-source-sync/v1',
          current_sync_hash: 'newhash',
          pr_sync_hash: 'oldhash',
          status: 'superseded',
        },
        review_thread_count: 1,
        review_threads: [],
      },
      {
        id: 'sync-review-comments:stranske/App#23:def',
        status: 'needs-local-codex',
        kind: 'sync-review-comments',
        classification: 'sync',
        repo: 'stranske/App',
        pr_number: 23,
        pr_title: 'current sync branch',
        pr_url: 'https://github.com/stranske/App/pull/23',
        source_repo: 'stranske/Workflows',
        preferred_workdir: 'Workflows',
        source_sync: {
          schema: 'sync-dependabot-campaign-source-sync/v1',
          current_sync_hash: 'newhash',
          pr_sync_hash: 'newhash',
          status: 'current',
        },
        review_thread_count: 1,
        review_threads: [],
      },
    ],
  };

  const body = formatCampaignBody(state);

  assert.match(body, /Items needing local Codex: 1/);
  assert.match(body, /Superseded sync candidates: 1/);
  assert.match(body, /\| needs-local-codex \| \[stranske\/App#23\]/);
  assert.doesNotMatch(body, /\| needs-local-codex \| \[stranske\/App#22\]/);
  assert.match(body, /### stranske\/App#22/);
  assert.match(body, /Source sync state: superseded/);
});

test('paginateWithRetry uses the paginated GitHub API', async () => {
  const endpoint = function listForRepo() {};
  const github = {
    paginate: async (method, params) => {
      assert.equal(method, endpoint);
      assert.deepEqual(params, { owner: 'stranske', repo: 'Workflows', per_page: 100 });
      return [{ number: 101 }, { number: 102 }];
    },
  };

  const items = await paginateWithRetry({
    github,
    core: console,
    method: () => endpoint,
    params: { owner: 'stranske', repo: 'Workflows', per_page: 100 },
    label: 'test pagination',
  });

  assert.deepEqual(items.map((item) => item.number), [101, 102]);
});

test('discoverRepoWork scans paginated PR results', async () => {
  const pullsList = function pullsList() {};
  const calls = [];
  const github = {
    rest: { pulls: { list: pullsList } },
    paginate: async (method, params) => {
      calls.push({ method, params });
      return [
        {
          number: 101,
          title: 'human PR',
          user: { login: 'stranske' },
          head: { ref: 'feature/human', sha: 'human-sha', repo: { full_name: 'stranske/App' } },
        },
        {
          number: 102,
          title: 'Bump package',
          html_url: 'https://github.com/stranske/App/pull/102',
          user: { login: 'dependabot[bot]' },
          head: { ref: 'dependabot/npm/pkg-2', sha: 'dep-sha', repo: { full_name: 'stranske/App' } },
          base: { ref: 'main' },
        },
      ];
    },
    graphql: async (_query, variables) => {
      assert.equal(variables.number, 102);
      return {
        repository: {
          pullRequest: {
            reviewThreads: {
              pageInfo: { hasNextPage: false, endCursor: null },
              nodes: [
                {
                  id: 'thread-102',
                  isResolved: false,
                  isOutdated: false,
                  path: 'package.json',
                  line: 12,
                  comments: {
                    nodes: [
                      {
                        id: 'comment-102',
                        url: 'https://github.test/comment-102',
                        body: 'Please update the lockfile.',
                        author: { login: 'Copilot' },
                      },
                    ],
                  },
                },
              ],
            },
          },
        },
      };
    },
  };

  const result = await discoverRepoWork({
    github,
    core: console,
    repoEntry: { owner: 'stranske', repo: 'App', fullName: 'stranske/App' },
    now: '2026-04-21T05:52:00Z',
    defaultOwner: 'stranske',
  });

  assert.equal(calls[0].method, pullsList);
  assert.equal(calls[0].params.per_page, 100);
  assert.equal(result.dependabotPrsOpen, 1);
  assert.equal(result.items.length, 1);
  assert.equal(result.items[0].pr_number, 102);
});

test('discoverRepoWork lists each repo\'s open PRs exactly once per pass (A4)', async () => {
  const pullsList = function pullsList() {};
  const scenarios = [
    // A campaign PR is present: the scan uses the same listing.
    {
      prs: [
        {
          number: 7,
          title: 'Sync workflows',
          user: { login: 'stranske-automation-bot' },
          head: { ref: 'sync/workflows-abc', sha: 's1', repo: { full_name: 'stranske/App' } },
          base: { ref: 'main' },
        },
      ],
      expectCampaign: true,
    },
    // No campaign PR (a fork's sync-named branch does not count): one listing, then stop.
    {
      prs: [
        {
          number: 8,
          title: 'fork',
          user: { login: 'someone' },
          head: { ref: 'sync/workflows-x', sha: 's2', repo: { full_name: 'fork/App' } },
        },
      ],
      expectCampaign: false,
    },
  ];
  for (const scenario of scenarios) {
    let listCalls = 0;
    const github = {
      rest: { pulls: { list: pullsList } },
      paginate: async (method) => {
        if (method === pullsList) listCalls += 1;
        return scenario.prs;
      },
      graphql: async () => ({
        repository: {
          pullRequest: { reviewThreads: { pageInfo: { hasNextPage: false }, nodes: [] } },
        },
      }),
    };
    const result = await discoverRepoWork({
      github,
      core: { info() {}, warning() {} },
      repoEntry: { owner: 'stranske', repo: 'App', fullName: 'stranske/App' },
      now: '2026-11-28T06:00:00Z',
      defaultOwner: 'stranske',
    });
    assert.equal(listCalls, 1);
    assert.equal(result.syncPrsOpen, scenario.expectCampaign ? 1 : 0);
  }
});

test('a repository with only a Renovate pull request is not skipped', async () => {
  const pullsList = function pullsList() {};
  const reviewThreadsResponse = {
    repository: {
      pullRequest: {
        reviewThreads: {
          pageInfo: { hasNextPage: false, endCursor: null },
          nodes: [
            {
              id: 'thread-renovate',
              isResolved: false,
              isOutdated: false,
              path: 'package.json',
              line: 3,
              comments: {
                nodes: [
                  {
                    id: 'comment-renovate',
                    url: 'https://github.test/comment-renovate',
                    body: 'Please confirm this bump.',
                    author: { login: 'Copilot' },
                  },
                ],
              },
            },
          ],
        },
      },
    },
  };
  const github = {
    rest: { pulls: { list: pullsList } },
    paginate: async (method) => {
      assert.equal(method, pullsList);
      return [
        {
          number: 201,
          title: 'Update actions/checkout digest',
          html_url: 'https://github.com/stranske/App/pull/201',
          user: { login: 'renovate[bot]' },
          head: {
            ref: 'renovate/github-actions',
            sha: 'renovate-sha',
            repo: { full_name: 'stranske/App' },
          },
          base: { ref: 'main' },
        },
      ];
    },
    graphql: async (_query, variables) => {
      assert.equal(variables.number, 201);
      return reviewThreadsResponse;
    },
  };

  const result = await discoverRepoWork({
    github,
    core: { info() {}, warning() {} },
    repoEntry: { owner: 'stranske', repo: 'App', fullName: 'stranske/App' },
    now: '2026-12-27T12:00:00Z',
    defaultOwner: 'stranske',
  });

  assert.equal(result.dependabotPrsOpen, 1);
  assert.equal(result.items.length, 1);
  assert.equal(result.items[0].pr_number, 201);

  let skippedListCalls = 0;
  const skippedGithub = {
    rest: { pulls: { list: pullsList } },
    paginate: async (method) => {
      if (method === pullsList) skippedListCalls += 1;
      return [
        {
          number: 77,
          title: 'human work',
          user: { login: 'stranske' },
          head: {
            ref: 'feature/unrelated',
            sha: 'human-sha',
            repo: { full_name: 'stranske/App' },
          },
        },
      ];
    },
    graphql: async () => {
      assert.fail('graphql must not run when no campaign PR is present');
    },
  };
  const skipped = await discoverRepoWork({
    github: skippedGithub,
    core: { info() {}, warning() {} },
    repoEntry: { owner: 'stranske', repo: 'App', fullName: 'stranske/App' },
    now: '2026-12-27T12:00:00Z',
    defaultOwner: 'stranske',
  });
  assert.equal(skippedListCalls, 1);
  assert.equal(skipped.dependabotPrsOpen, 0);
  assert.equal(skipped.items.length, 0);
});

test('findCampaignIssue only returns marker-backed campaign issues', async () => {
  const issueList = function issueList() {};
  const markerBody = formatCampaignBody(mergeCampaignState({}, [], '2026-04-21T05:52:00Z'));
  const github = {
    rest: {
      issues: {
        listForRepo: issueList,
        get: async ({ issue_number: issueNumber }) => ({
          data: {
            number: issueNumber,
            title:
              issueNumber === 12
                ? 'Sync/Dependency campaign queue - old'
                : 'Sync/Dependency campaign queue',
            body: issueNumber === 12 ? 'matching title without marker' : markerBody,
            html_url: `https://github.test/issues/${issueNumber}`,
          },
        }),
      },
    },
    paginate: async (method, params) => {
      assert.equal(method, issueList);
      assert.equal(params.per_page, 100);
      return [
        {
          number: 12,
          title: 'Sync/Dependency campaign queue - old',
          labels: [{ name: 'campaign:sync-dependabot' }],
          pull_request: null,
        },
        {
          number: 13,
          title: 'Sync/Dependency campaign queue',
          labels: [{ name: 'campaign:sync-dependabot' }],
          pull_request: null,
        },
      ];
    },
  };

  const issue = await findCampaignIssue(github, 'stranske', 'Workflows', console);

  assert.equal(issue.number, 13);
});

test('findCampaignIssue does not fall back to unmarked title matches', async () => {
  const github = {
    rest: {
      issues: {
        listForRepo: function issueList() {},
        get: async ({ issue_number: issueNumber }) => ({
          data: { number: issueNumber, body: 'no marker' },
        }),
      },
    },
    paginate: async () => [
      { number: 12, title: 'Sync/Dependency campaign queue', pull_request: null },
    ],
  };

  const issue = await findCampaignIssue(github, 'stranske', 'Workflows', console);

  assert.equal(issue, null);
});

test('findCampaignIssue falls back to active campaign labels', async () => {
  const markerBody = formatCampaignBody(mergeCampaignState({}, [], '2026-04-21T05:52:00Z'));
  const github = {
    rest: {
      issues: {
        listForRepo: function issueList() {},
        get: async ({ issue_number: issueNumber }) => ({
          data: {
            number: issueNumber,
            title: 'Sync/Dependency campaign queue',
            body: markerBody,
            labels: [
              { name: 'campaign:sync-dependabot' },
              { name: 'campaign:active' },
            ],
          },
        }),
      },
    },
    paginate: async (method, params) => {
      if (!params.labels || params.labels === 'campaign:sync-dependabot,campaign:active') {
        return [
          {
            number: 1836,
            title: 'Sync/Dependency campaign queue',
            pull_request: null,
            labels: [
              { name: 'campaign:sync-dependabot' },
              { name: 'campaign:active' },
            ],
          },
        ];
      }
      return [];
    },
  };

  const issue = await findCampaignIssue(github, 'stranske', 'Workflows', console);

  assert.equal(issue.number, 1836);
});

test('dry-run summary avoids logging generated issue body by default', () => {
  const state = mergeCampaignState({}, [], '2026-04-21T05:52:00Z', {
    reposRequested: 2,
    reposChecked: 1,
    reposFailed: 1,
  });
  const summary = formatDryRunSummary(state);

  assert.match(summary, /Campaign issue update suppressed/);
  assert.match(summary, /repos_checked=1\/2/);
  assert.doesNotMatch(summary, /sync-dependabot-campaign:v1/);
  assert.equal(verboseDryRunLoggingEnabled({}), false);
  assert.equal(verboseDryRunLoggingEnabled({ ACTIONS_STEP_DEBUG: 'true' }), true);
  assert.equal(verboseDryRunLoggingEnabled({ RUNNER_DEBUG: '1' }), true);
  assert.equal(verboseDryRunLoggingEnabled({ SYNC_DEPENDABOT_CAMPAIGN_DEBUG_BODY: 'true' }), true);
});

test('formats campaign run summary as compact artifact markdown', () => {
  const claimed = {
    id: 'sync-review-comments:stranske/App#21:claimed',
    status: 'local-codex-claimed',
    kind: 'sync-review-comments',
    classification: 'sync',
    repo: 'stranske/App',
    pr_number: 21,
    lease: { owner: 'host:123', expires_at: '2026-04-21T06:30:00Z' },
    review_thread_count: 1,
    review_threads: [],
  };
  const state = mergeCampaignState(
    { items: [claimed] },
    [
      { ...claimed, status: 'needs-local-codex' },
      {
        id: 'sync-review-comments:stranske/App#22:abc',
        status: 'needs-local-codex',
        kind: 'sync-review-comments',
        classification: 'sync',
        repo: 'stranske/App',
        pr_number: 22,
        review_thread_count: 2,
        review_threads: [],
      },
    ],
    '2026-04-21T05:52:00Z',
    { runId: 12345, reposRequested: 3, reposChecked: 2, reposFailed: 1, syncPrsOpen: 1 },
  );
  state.errors = [{ repo: 'stranske/Broken', error: 'GraphQL rate limit boundary hit' }];

  const summary = formatCampaignRunSummaryMarkdown(state, {
    html_url: 'https://github.com/stranske/Workflows/issues/99',
  });

  assert.match(summary, /Sync\/Dependency Campaign Run/);
  assert.match(summary, /Run ID: 12345/);
  assert.match(summary, /Campaign issue: https:\/\/github.com\/stranske\/Workflows\/issues\/99/);
  assert.match(summary, /Repos checked: 2\/3/);
  assert.match(summary, /Items needing local Codex: 1/);
  assert.match(summary, /Actionable local Codex items: 1/);
  assert.match(summary, /Claimable local Codex items: 1/);
  assert.match(summary, /Items claimed: 1/);
  assert.match(summary, /Next claim lease expires: 2026-04-21T06:30:00Z/);
  assert.match(summary, /State validation: pass/);
  assert.match(summary, /stranske\/Broken: GraphQL rate limit boundary hit/);
});

test('validates campaign item stats against retained queue state', () => {
  const state = {
    schema: 'sync-dependabot-campaign/v1',
    stats: {
      items_needing_local_codex: 2,
      items_claimable_local_codex: 2,
      items_claimed: 0,
      items_finished: 0,
      items_blocked: 0,
      status_counts: { 'needs-local-codex': 2 },
      source_sync_status_counts: { current: 1 },
    },
    items: [
      { id: 'one', status: 'needs-local-codex' },
      {
        id: 'two',
        status: 'local-codex-finished',
        local_codex_queue_state: 'claimed',
        local_codex_actionable: true,
        local_codex_claimable: true,
      },
    ],
  };

  const validation = validateCampaignState(state);

  assert.equal(validation.status, 'warning');
  assert.ok(validation.blockers.includes('stats-mismatch-items_needing_local_codex'));
  assert.ok(validation.blockers.includes('stats-mismatch-items_claimable_local_codex'));
  assert.ok(validation.blockers.includes('stats-mismatch-items_finished'));
  assert.ok(validation.blockers.includes('status-count-mismatch-local-codex-finished'));
  assert.ok(validation.blockers.includes('local-codex-queue-state-count-mismatch-actionable'));
  assert.ok(validation.blockers.includes('local-codex-queue-state-count-mismatch-finished'));
  assert.ok(validation.blockers.includes('source-sync-status-count-mismatch-current'));
  assert.ok(validation.blockers.includes('item-local-codex-queue-state-annotation-mismatch'));
  assert.ok(validation.blockers.includes('item-local-codex-actionable-annotation-mismatch'));
  assert.ok(validation.blockers.includes('item-local-codex-claimable-annotation-mismatch'));
});

test('formatCampaignBody remains below GitHub issue body limit for large queues', () => {
  const items = Array.from({ length: 60 }, (_, index) => ({
    id: `sync-review-comments:stranske/App#${index + 1}:abc${index}`,
    status: 'needs-local-codex',
    kind: 'sync-review-comments',
    classification: 'sync',
    repo: 'stranske/App',
    pr_number: index + 1,
    pr_title: 'chore: sync workflow templates',
    pr_url: `https://github.com/stranske/App/pull/${index + 1}`,
    source_repo: 'stranske/Workflows',
    preferred_workdir: 'Workflows',
    review_thread_count: 4,
    review_threads: Array.from({ length: 4 }, (_, threadIndex) => ({
      id: `thread-${index}-${threadIndex}`,
      path: '.github/scripts/example.js',
      line: 100 + threadIndex,
      url: `https://github.test/thread-${index}-${threadIndex}`,
      author: 'copilot-pull-request-reviewer',
      body_preview: 'A'.repeat(400),
      comments_count: 1,
      bot_comments_count: 1,
    })),
  }));
  const state = mergeCampaignState(
    {},
    items,
    '2026-04-21T05:52:00Z',
    { reposRequested: 11, reposChecked: 11, syncPrsOpen: 60 },
  );

  const body = formatCampaignBody(state);

  assert.ok(body.length <= 60000, `body length ${body.length} should fit GitHub issue limit`);
  assert.equal(parseCampaignMarker(body).items.length, 60);
});

test('formatCampaignBody omits inactive superseded details from issue marker', () => {
  const items = Array.from({ length: 150 }, (_, index) => ({
    id: `sync-review-comments:stranske/App#${index + 1}:abc${index}`,
    status: 'needs-local-codex',
    kind: 'sync-review-comments',
    classification: 'sync',
    repo: 'stranske/App',
    pr_number: index + 1,
    pr_title: 'chore: sync workflow templates',
    pr_url: `https://github.com/stranske/App/pull/${index + 1}`,
    source_repo: 'stranske/Workflows',
    preferred_workdir: 'Workflows',
    source_sync: {
      schema: 'sync-dependabot-campaign-source-sync/v1',
      current_sync_hash: 'new-sync-hash',
      pr_sync_hash: 'old-sync-hash',
      status: 'superseded',
    },
    review_thread_count: 4,
    review_threads: Array.from({ length: 4 }, (_, threadIndex) => ({
      id: `thread-${index}-${threadIndex}`,
      path: '.github/scripts/example.js',
      line: 100 + threadIndex,
      url: `https://github.test/thread-${index}-${threadIndex}`,
      author: 'copilot-pull-request-reviewer',
      body_preview: 'A'.repeat(400),
    })),
  }));
  const state = mergeCampaignState(
    {},
    items,
    '2026-04-21T05:52:00Z',
    { reposRequested: 11, reposChecked: 11, syncPrsOpen: 150, currentSyncHash: 'new-sync-hash' },
  );

  const body = formatCampaignBody(state);
  const marker = parseCampaignMarker(body);

  assert.ok(body.length <= 60000, `body length ${body.length} should fit GitHub issue limit`);
  assert.equal(marker.stats.items_superseded_sync_candidates, 120);
  assert.equal(marker.current_sync_hash, 'new-sync-hash');
  assert.deepEqual(marker.stats.source_sync_status_counts, { superseded: 120 });
  assert.equal(marker.stats.marker_items_retained, 0);
  assert.equal(marker.stats.marker_items_omitted, 120);
  assert.deepEqual(marker.items, []);
});

 test('cached validation is discarded when owner exclusions prune records', () => {
  const state = { items: [{ repo: 'stranske/Collab-Admin', status: 'local-codex-claimed' }], stats: {},
    validation: { status: 'warning', blockers: ['stale-excluded-warning'],
      derived_item_stats: { local_codex_claims: { items: [{ repo: 'stranske/Collab-Admin' }] } } } };
  const marker = formatCampaignMarker(state);
  assert.equal(marker.toLowerCase().includes('collab-admin'), false);
  assert.equal(marker.includes('stale-excluded-warning'), false);
  const summary = formatCampaignRunSummaryMarkdown(state);
  assert.equal(summary.includes('stale-excluded-warning'), false);
});


test('refreshed delivery handoff re-pins the continuation\'s immutable handoff', () => {
  // Workflows#4466: Maint 71 reports delivery_handoff_repin for a candidate an accepted refresh moved to a
  // newer source; the retained record for the same PR still pins the old source. The newer record wins and
  // the next candidate continuation carries the refreshed source.
  const base = {
    schema: 'workflows-generated-delivery-handoff/v1', repository: 'stranske/Travel', pr: 11,
    branch: 'sync/workflows-candidate', delivery_generation: 'g1', plan_id: `sha256:${'a'.repeat(64)}`,
    plan_scope: 'full', scope_base_sha: '', check_state: 'checks_pending', review_state: 'clear',
  };
  const stale = {
    ...base, head_sha: 'old-head', source_commit: 'e'.repeat(40), disposition: 'source-binding-blocked',
    blocker_owner: 'maint-68', next_command: 'refresh-candidate-from-exact-plan',
    continuation: { class: 'transient', lane: 'candidate', reason: 'stable_base_refresh_required',
      resume_after: '2026-11-06T01:00:00Z' },
    observed_at: '2026-11-06T00:50:00Z',
  };
  const repinned = {
    ...base, head_sha: 'new-head', source_commit: 'c'.repeat(40), disposition: 'source-repinned',
    blocker_owner: 'maint-82', next_command: 'rerun-with-repinned-handoff',
    continuation: { class: 'transient', lane: 'candidate', reason: 'delivery_handoff_repin',
      resume_after: '2026-11-06T01:05:00Z' },
    observed_at: '2026-11-06T01:05:00Z',
  };
  const merged = mergeDeliveryHandoffs([stale], [repinned], '2026-11-06T01:05:00Z');
  assert.equal(merged.length, 1);
  assert.equal(merged[0].source_commit, 'c'.repeat(40));
  const planned = planMaint71Continuations(merged, { now: '2026-11-06T01:06:00Z' });
  assert.deepEqual(planned.map((item) => item.lane), ['candidate']);
  assert.equal(planned[0].immutable_handoff.source_commit, 'c'.repeat(40));
  assert.equal(planned[0].immutable_handoff.plan_id, `sha256:${'a'.repeat(64)}`);
  // Deliberate-break witness: with only the stale record, the continuation still pins the old source.
  assert.equal(planMaint71Continuations([stale], { now: '2026-11-06T01:06:00Z' })[0]
    .immutable_handoff.source_commit, 'e'.repeat(40));
});

test('planMaint71Continuations re-plans a checks_failed handoff whose checks recovered on the same head', async () => {
  // Live shape of Ready#677 / Trend_Model_Project#6217 on 2026-11-10 (Maint 82 run 42943287705).
  const failed = {
    schema: 'workflows-generated-delivery-handoff/v1', repository: 'stranske/Ready', pr: 677,
    branch: 'sync/workflows-delivery', head_sha: 'a'.repeat(40), delivery_generation: '000b98a46343',
    lane: 'sync', plan_id: 'sha256:plan', plan_scope: 'full', source_commit: 'b'.repeat(40),
    disposition: 'repo-local-failure', blocker_owner: 'maint-71', next_command: 'repair-required-checks',
    check_state: 'checks_failed', review_state: 'clear',
    continuation: { class: 'actionable', lane: 'delivery', reason: 'checks_failed', resume_after: '',
      key: '7887e177aafaa4700dcf' },
    observed_at: '2026-11-10T05:38:48.098Z',
  };
  const now = '2026-11-11T02:30:00.000Z';
  const reconcile = async (records, pr) => {
    const client = { rest: { pulls: { get: async () => ({ data: pr }) },
      repos: { getCombinedStatusForRef: async () => ({ data: { statuses: [{ context: 'Gate / gate', state: 'success' }] } }) } } };
    return reconcileClosedDeliveryHandoffs(records, [], client, (operation) => operation(client), now);
  };
  const greenPr = { state: 'open', draft: false, mergeable_state: 'clean',
    head: { sha: failed.head_sha, ref: failed.branch } };

  // Before: an actionable checks_failed handoff plans nothing.
  assert.deepEqual(planMaint71Continuations([failed], { now }), []);

  // Recovered on the same head: one delivery continuation.
  const observed = await reconcile([failed], greenPr);
  assert.deepEqual(observed.errors, []);
  assert.equal(observed.records.length, 1);
  const state = mergeDeliveryHandoffs([failed], observed.records, now);
  const planned = planMaint71Continuations(state, { now });
  assert.equal(planned.length, 1);
  assert.equal(planned[0].lane, 'delivery');
  assert.equal(planned[0].reason, 'checks_recovered');
  assert.equal(planned[0].repository, 'stranske/Ready');
  assert.equal(planned[0].head_sha, failed.head_sha);
  assert.match(planned[0].continuation_key, /^recovered-[0-9a-f]{20}$/);

  // An acknowledged run for that key suppresses a repeat.
  assert.deepEqual(planMaint71Continuations(state, { now, acknowledgments: [
    { lane: 'delivery', key: planned[0].continuation_key, run_id: 42,
      completed_at: '2026-11-11T02:31:00.000Z' }] }), []);

  // Head changed, or checks still failing: nothing is re-planned.
  const moved = await reconcile([failed], { ...greenPr, head: { sha: 'c'.repeat(40), ref: failed.branch } });
  assert.equal(moved.records.length, 0);
  for (const mergeableState of ['unstable', 'has_hooks']) {
    // 2026-11-11: required checks green, only cancelled non-required runs left -> GitHub reports `unstable`.
    const greenEnough = await reconcile([failed], { ...greenPr, mergeable_state: mergeableState });
    assert.equal(greenEnough.records.length, 1, mergeableState);
    assert.equal(greenEnough.records[0].continuation.reason, 'checks_recovered');
  }
  for (const mergeableState of ['blocked', 'unknown', 'behind', 'dirty']) {
    const stillRed = await reconcile([failed], { ...greenPr, mergeable_state: mergeableState });
    assert.equal(stillRed.records.length, 0, mergeableState);
  }

  // Maint 71 answers the recovery run with checks_failed again on the same head: the mark is carried
  // over and the head is not re-planned, so the queue cannot loop every ten minutes.
  const again = { ...failed, continuation: { ...failed.continuation }, observed_at: '2026-11-11T02:40:00.000Z' };
  const afterRun = mergeDeliveryHandoffs(state, [again], '2026-11-11T02:40:00.000Z');
  assert.equal(afterRun[0].continuation.class, 'actionable');
  assert.equal(afterRun[0].checks_recovery_head, failed.head_sha);
  assert.equal((await reconcile(afterRun, greenPr)).records.length, 0);

  // A new head is a new attempt and drops the mark.
  const newHead = { ...again, head_sha: 'd'.repeat(40), observed_at: '2026-11-11T02:50:00.000Z' };
  const afterPush = mergeDeliveryHandoffs(afterRun, [newHead], '2026-11-11T02:50:00.000Z');
  assert.equal(afterPush[0].checks_recovery_head, undefined);
});

test('a head whose Gate is still red keeps its one checks-recovered retry', async () => {
  // Production shape of Trend_Model_Project#6429, head db654000, 2026-12-29: Maint 82 spent the
  // head's one retry while `Gate / gate` was still `failure`, so the later green Gate re-planned nothing.
  const failed = {
    schema: 'workflows-generated-delivery-handoff/v1', repository: 'stranske/Trend_Model_Project', pr: 6429,
    branch: 'sync/workflows-delivery', head_sha: 'a'.repeat(40), delivery_generation: '000b98a46343',
    lane: 'sync', plan_id: 'sha256:plan', plan_scope: 'full', source_commit: 'b'.repeat(40),
    disposition: 'repo-local-failure', blocker_owner: 'maint-71', next_command: 'repair-required-checks',
    check_state: 'checks_failed', review_state: 'clear',
    continuation: { class: 'actionable', lane: 'delivery', reason: 'checks_failed', resume_after: '',
      key: '7887e177aafaa4700dcf' },
    observed_at: '2026-12-29T08:49:51.000Z',
  };
  const now = '2026-12-29T09:30:00.000Z';
  const reconcile = async (records, pr, gateState) => {
    const client = { rest: { pulls: { get: async () => ({ data: pr }) },
      repos: { getCombinedStatusForRef: async () => ({ data: { statuses: [{ context: 'Gate / gate', state: gateState }] } }) } } };
    return reconcileClosedDeliveryHandoffs(records, [], client, (operation) => operation(client), now);
  };
  const unstablePr = { state: 'open', draft: false, mergeable_state: 'unstable',
    head: { sha: failed.head_sha, ref: failed.branch } };

  // Unstable with a failed Gate: no record, no mark, and the entry stays checks_failed.
  const first = await reconcile([failed], unstablePr, 'failure');
  assert.deepEqual(first.errors, []);
  assert.equal(first.records.length, 0);
  const afterFirst = mergeDeliveryHandoffs([failed], first.records, now);
  assert.equal(afterFirst.length, 1);
  assert.equal(afterFirst[0].checks_recovery_head, undefined);
  assert.equal(afterFirst[0].continuation.reason, 'checks_failed');
  assert.deepEqual(planMaint71Continuations(afterFirst, { now }), []);

  // After another checks_failed report, the same head swept as clean plans exactly one recovery.
  const again = { ...failed, continuation: { ...failed.continuation }, observed_at: '2026-12-29T09:05:20.000Z' };
  const reported = mergeDeliveryHandoffs(afterFirst, [again], '2026-12-29T09:05:20.000Z');
  assert.equal(reported[0].checks_recovery_head, undefined);
  const second = await reconcile(reported, { ...unstablePr, mergeable_state: 'clean' }, 'failure');
  assert.deepEqual(second.errors, []);
  assert.equal(second.records.length, 1);
  assert.equal(second.records[0].checks_recovery_head, failed.head_sha);
  const afterSecond = mergeDeliveryHandoffs(reported, second.records, now);
  const planned = planMaint71Continuations(afterSecond, { now });
  assert.equal(planned.length, 1);
  assert.equal(planned[0].reason, 'checks_recovered');
  assert.equal(planned[0].head_sha, failed.head_sha);

  // Unstable with a green Gate still recovers and sets the mark (the 2026-11-11 case).
  const third = await reconcile([failed], unstablePr, 'success');
  assert.deepEqual(third.errors, []);
  assert.equal(third.records.length, 1);
  assert.equal(third.records[0].checks_recovery_head, failed.head_sha);
  assert.equal(third.records[0].continuation.reason, 'checks_recovered');
});

test('a blocked fleet waits for complete exact-head review clearance, then wakes preparation once', async () => {
  const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
  const { buildCampaignCommitAuthorization, buildMergeReport, buildMarkdownSummary } = require('../consumer_sync/sync_pr_merge_contract');
  const now = '2026-11-26T15:22:00Z';
  const prior = '2026-11-26T08:48:00Z';
  const base = {
    owner: 'stranske', branch: 'sync/workflows-delivery', head_sha: 'a'.repeat(40),
    delivery_generation: '6b72242c32d8', continuation_lane: 'campaign',
    plan_scope: 'full', plan_id: 'sha256:6b72242c32d8', source_commit: 'b'.repeat(40),
    check_state: 'ready', delivery_disposition: 'current',
    blocker_owner: 'maint-71', next_command: 'merge-current-delivery',
  };
  const waiting = { ...base, repo: 'Trend_Model_Project', pr: 6250, status: 'review_blocked',
    delivery_disposition: 'review-blocked', review_state: 'blocked',
    blocker_owner: 'source', next_command: 'repair-upstream-and-request-reviewer-disposition' };
  const prepared = { ...base, repo: 'Ready', pr: 701, status: 'campaign_prepared' };
  const repos = [waiting, prepared].map(result => `${result.owner}/${result.repo}`);
  const build = results => buildMergeReport({ results, registeredRepos: repos,
    targetRepos: repos, syncHash: 'campaign', generatedAt: prior });
  const report = build([waiting, prepared]);
  const [blocked] = report.handoff_records;
  const authorize = report => buildCampaignCommitAuthorization({ report, expectedRepositories: repos,
    planId: base.plan_id, sourceCommit: base.source_commit });
  assert.equal(authorize(report).authorized, false);
  assert.equal(authorize(report).rows.length, 1);
  assert.match(buildMarkdownSummary(report), /Ready but held by fleet authorization: 1/);
  assert.match(buildMarkdownSummary(report), /Trend_Model_Project#6250: review blocked; owner=source/);

  const record = { durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    plan_id: base.plan_id, generation: base.delivery_generation, repository: blocked.repository,
    desired_tree_hash: 'c'.repeat(40), source_commit: base.source_commit,
    head_observed_sha: base.head_sha, head_observed_at: prior,
    lease_expires_at: '2026-11-29T06:42:27Z', delivery_state: 'staging' };
  const live = { state: 'open', draft: false, body: formatDeliveryRecord(record),
    head: { sha: base.head_sha, ref: base.branch } };
  const review = { headRefOid: base.head_sha, reviewDecision: null,
    reviewThreads: { nodes: [{ isResolved: true, isOutdated: false }], pageInfo: { hasNextPage: false } } };
  const reconcile = async (rows, pullRequest = review, pr = live, rules = [], afterPolicy = pullRequest) => {
    let policyRead = false;
    const client = { rest: { pulls: { get: async () => ({ data: pr }) },
      repos: { getBranchRules() {}, getBranchProtection: async () => ({ data: {} }) } },
      paginate: async () => {
        policyRead = true;
        if (rules instanceof Error) throw rules;
        return rules;
      },
      graphql: async (_query, binding) => {
        assert.deepEqual(binding, { owner: 'stranske', repo: 'Trend_Model_Project', pr: 6250 });
        return { repository: { pullRequest: { state: 'OPEN', isDraft: pr.draft,
          headRefName: pr.head.ref, baseRefName: 'main', body: pr.body,
          ...(policyRead ? afterPolicy : pullRequest) } } };
      } };
    return reconcileClosedDeliveryHandoffs(rows, [], client, operation => operation(client), now);
  };

  assert.deepEqual(planMaint71Continuations(report.handoff_records, { now }), []);
  for (const partial of [
    { ...review, reviewDecision: 'CHANGES_REQUESTED' },
    { ...review, headRefOid: 'd'.repeat(40) },
    { ...review, reviewThreads: { nodes: [], pageInfo: { hasNextPage: true } } },
    { ...review, reviewThreads: { ...review.reviewThreads, nodes: [{ isResolved: false, isOutdated: false }] } },
  ]) {
    assert.deepEqual((await reconcile([blocked], partial)).records, []);
  }
  assert.deepEqual((await reconcile([blocked], review, { ...live, body: formatDeliveryRecord({
    ...record, delivery_state: 'sealed', review_started_at: prior, sealed_at: prior,
    sealed_head_sha: 'd'.repeat(40),
  }) })).records, []);

  const outdated = { ...review, reviewThreads: { ...review.reviewThreads,
    nodes: [{ isResolved: false, isOutdated: true }] } };
  assert.equal((await reconcile([blocked], outdated)).records.length, 1);
  assert.equal((await reconcile([blocked], outdated, live, [{
    type: 'pull_request', parameters: { required_review_thread_resolution: true },
  }])).records.length, 0);
  assert.equal((await reconcile([blocked], outdated, live, new Error('rules unavailable'))).records.length, 0);
  const advanced = { ...outdated, headRefOid: 'd'.repeat(40) };
  assert.equal((await reconcile([blocked], outdated, live, [], advanced)).records.length, 0);

  const recovered = await reconcile([blocked]);
  const queued = mergeDeliveryHandoffs(report.handoff_records, recovered.records, now);
  const intents = planMaint71Continuations(queued, { now });
  assert.equal(intents.length, 1);
  assert.equal(intents[0].reason, 'review_recovered');
  assert.deepEqual(selectMaint71ContinuationRepos(intents[0], queued, repos), repos);
  assert.equal(authorize(report).authorized, false, 'a wake is not campaign merge authorization');
  assert.equal(authorize(build([{ ...waiting, status: 'campaign_prepared' }, prepared])).authorized, true);
  const noLongerClear = await reconcile(recovered.records, { ...review, reviewDecision: 'REVIEW_REQUIRED' });
  assert.deepEqual(planMaint71Continuations(queued, { now, blockedKeys: noLongerClear.blockedKeys }), []);
  assert.deepEqual(planMaint71Continuations(queued, { now, acknowledgments: [
    { lane: 'campaign', key: intents[0].continuation_key, run_id: 42, completed_at: now },
  ] }), []);
  const rereported = mergeDeliveryHandoffs(queued, [{ ...blocked, observed_at: now }], now);
  assert.deepEqual((await reconcile([rereported.find(row => row.repository === blocked.repository)])).records, []);
});

test('planMaint71Continuations wakes the campaign commit once a plan\'s candidates are prepared and its deliveries are done', () => {
  // 2026-11-11: all 13 deliveries of plan 1f1233 merged one by one; PAEM#2493, TPP#1739 and trip-planner#2024 sat
  // campaign_prepared (terminal) and nothing planned the campaign commit.
  const base = {
    schema: 'workflows-generated-delivery-handoff/v1', delivery_generation: '1f1233f7dfe1',
    lane: 'sync', plan_id: 'sha256:plan', plan_scope: 'full', scope_base_sha: '', source_commit: 'a'.repeat(40),
    review_state: 'clear', check_state: 'ready', observed_at: '2026-11-11T05:53:13.084Z',
  };
  const candidate = (repository, pr, head) => ({ ...base, repository, pr, branch: 'sync/workflows-candidate',
    head_sha: head, disposition: 'current', blocker_owner: 'maint-71', next_command: 'merge-current-delivery',
    continuation: { class: 'terminal', lane: 'candidate', reason: 'campaign_prepared', resume_after: '', key: `k${pr}` } });
  const delivery = (repository, pr, cls, reason) => ({ ...base, repository, pr, branch: 'sync/workflows-delivery',
    head_sha: 'd'.repeat(40), disposition: reason === 'merged' ? 'merged' : 'awaiting', blocker_owner: 'ci',
    next_command: reason === 'merged' ? 'none' : 'rerun-after-generated-delivery-seal-gate',
    continuation: { class: cls, lane: 'delivery', reason, resume_after: '2026-11-11T05:40:00.000Z', key: `d${pr}` } });
  const candidates = [candidate('stranske/Portable-Alpha-Extension-Model', 2493, 'b'.repeat(40)),
    candidate('stranske/Travel-Plan-Permission', 1739, 'c'.repeat(40)), candidate('stranske/trip-planner', 2024, 'e'.repeat(40))];
  const merged = [delivery('stranske/Ready', 677, 'terminal', 'merged'), delivery('stranske/Counter_Risk', 1244, 'terminal', 'merged')];
  const now = '2026-11-11T13:20:00.000Z';

  const planned = planMaint71Continuations([...candidates, ...merged], { now });
  assert.equal(planned.length, 1);
  assert.equal(planned[0].lane, 'campaign');
  assert.equal(planned[0].reason, 'candidate_commit_ready');
  assert.match(planned[0].continuation_key, /^cand-[0-9a-f]{20}$/);
  assert.deepEqual(planned[0].immutable_handoff, { plan_id: 'sha256:plan', plan_scope: 'full', scope_base_sha: '',
    source_commit: 'a'.repeat(40) });

  // A cleanup opt-out on any candidate (not only the alphabetically first) carries to the commit.
  const optOut = planMaint71Continuations([{ ...candidates[0], cleanup_branches: true }, candidates[1],
    { ...candidates[2], cleanup_branches: false }, ...merged], { now });
  assert.equal(optOut[0].cleanup_branches, false);
  // A delivery of the plan still in flight does not hold sealed/prepared canaries:
  // both the campaign commit and the in-flight delivery continuation are planned.
  const inFlight = planMaint71Continuations([...candidates, ...merged,
    delivery('stranske/Pension-Data', 1026, 'transient', 'delivery_sealed_checks_pending')], { now });
  assert.deepEqual(inFlight.map((row) => row.lane), ['campaign', 'delivery']);
  assert.equal(inFlight[0].reason, 'candidate_commit_ready');
  // A candidate that is not prepared (fell behind its base): no campaign commit.
  const behind = { ...candidates[2], next_command: 'rerun-after-maint-68-canary-refresh',
    continuation: { class: 'actionable', lane: 'candidate', reason: 'stable_base_refresh_required', resume_after: '', key: 'kb' } };
  assert.deepEqual(planMaint71Continuations([candidates[0], candidates[1], behind, ...merged], { now })
    .filter((row) => row.reason === 'candidate_commit_ready'), []);
  // Acknowledged: not repeated while the candidates' heads are unchanged.
  assert.deepEqual(planMaint71Continuations([...candidates, ...merged], { now, acknowledgments: [
    { lane: 'campaign', key: planned[0].continuation_key, run_id: 7,
      completed_at: '2026-11-11T05:54:00.000Z' }] }), []);
  // A new candidate head is a new commit attempt.
  const moved = planMaint71Continuations([candidates[0], candidates[1],
    { ...candidates[2], head_sha: 'f'.repeat(40) }, ...merged], { now });
  assert.notEqual(moved[0].continuation_key, planned[0].continuation_key);
  // The intent stays queued, so its success receipt survives a Maint 82 run with no new Maint 71 runs.
  const { queuedMaint71Intents, mergeContinuationAcknowledgments } = require('../consumer_sync/sync_dependency_campaign.js');
  const receipt = { lane: 'campaign', key: planned[0].continuation_key, run_id: 7, run_attempt: 1,
    completed_at: '2026-11-11T13:25:00Z' };
  assert.deepEqual(mergeContinuationAcknowledgments([receipt], [],
    queuedMaint71Intents([...candidates, ...merged])), [receipt]);
});

test('sealed canaries merge while another delivery is open', () => {
  const now = '2026-12-27T12:00:00.000Z';
  const base = {
    schema: 'workflows-generated-delivery-handoff/v1',
    delivery_generation: '6415gen',
    lane: 'sync',
    plan_id: 'sha256:6415-plan',
    plan_scope: 'full',
    scope_base_sha: '',
    source_commit: 'a'.repeat(40),
    review_state: 'clear',
    check_state: 'ready',
    observed_at: '2026-12-27T11:50:00.000Z',
  };
  const candidate = (repository, pr, head) => ({
    ...base,
    repository,
    pr,
    branch: 'sync/workflows-candidate',
    head_sha: head,
    disposition: 'current',
    blocker_owner: 'maint-71',
    next_command: 'merge-current-delivery',
    continuation: {
      class: 'terminal',
      lane: 'candidate',
      reason: 'campaign_prepared',
      resume_after: '',
      key: `k${pr}`,
    },
  });
  const candidates = [
    candidate('stranske/Portable-Alpha-Extension-Model', 2493, 'b'.repeat(40)),
    candidate('stranske/Travel-Plan-Permission', 1739, 'c'.repeat(40)),
    candidate('stranske/trip-planner', 2024, 'e'.repeat(40)),
  ];
  const mergedDelivery = {
    ...base,
    repository: 'stranske/Ready',
    pr: 677,
    branch: 'sync/workflows-delivery',
    head_sha: 'd'.repeat(40),
    disposition: 'merged',
    blocker_owner: 'none',
    next_command: 'none',
    continuation: {
      class: 'terminal',
      lane: 'delivery',
      reason: 'merged',
      resume_after: '',
      key: 'd677',
    },
  };
  // One non-canary delivery remains open and never becomes ready (actionable checks_failed).
  const neverReadyDelivery = {
    ...base,
    repository: 'stranske/Pension-Data',
    pr: 1026,
    branch: 'sync/workflows-delivery',
    head_sha: 'f'.repeat(40),
    disposition: 'repo-local-failure',
    blocker_owner: 'maint-71',
    next_command: 'repair-required-checks',
    check_state: 'checks_failed',
    continuation: {
      class: 'actionable',
      lane: 'delivery',
      reason: 'checks_failed',
      resume_after: '',
      key: 'd1026',
    },
  };
  const handoffs = [...candidates, mergedDelivery, neverReadyDelivery];
  const registeredRepos = handoffs.map((record) => record.repository);

  for (const options of [{ now }, { now, registeredRepos }]) {
    const planned = planMaint71Continuations(handoffs, options);
    assert.deepEqual(
      planned.map((row) => ({ lane: row.lane, reason: row.reason })),
      [{ lane: 'campaign', reason: 'candidate_commit_ready' }],
    );
    assert.deepEqual(planned[0].immutable_handoff, {
      plan_id: 'sha256:6415-plan',
      plan_scope: 'full',
      scope_base_sha: '',
      source_commit: 'a'.repeat(40),
    });
  }

  // Also works while another delivery is still transiently awaiting checks.
  const pendingDelivery = {
    ...neverReadyDelivery,
    disposition: 'awaiting-checks',
    blocker_owner: 'ci',
    next_command: 'rerun-after-generated-delivery-seal-gate',
    check_state: 'checks_pending',
    continuation: {
      class: 'transient',
      lane: 'delivery',
      reason: 'delivery_sealed_checks_pending',
      resume_after: '2026-12-27T11:55:00.000Z',
      key: 'd1026-pending',
    },
  };
  const plannedWithPending = planMaint71Continuations(
    [...candidates, mergedDelivery, pendingDelivery],
    { now, registeredRepos },
  );
  assert.deepEqual(
    plannedWithPending.map((row) => ({ lane: row.lane, reason: row.reason })),
    [
      { lane: 'campaign', reason: 'candidate_commit_ready' },
      { lane: 'delivery', reason: 'delivery_sealed_checks_pending' },
    ],
  );

  const { buildCampaignCommitAuthorization, buildMergeReport } = require('../consumer_sync/sync_pr_merge_contract');
  const toResult = (record) => ({
    owner: 'stranske',
    repo: record.repository.split('/')[1],
    pr: record.pr,
    branch: record.branch,
    head_sha: record.head_sha,
    delivery_generation: record.delivery_generation,
    plan_id: record.plan_id,
    source_commit: record.source_commit,
    status: record.continuation?.reason === 'merged' ? 'merged' : (
      record.continuation?.reason === 'campaign_prepared' ? 'campaign_prepared' : 'checks_failed'
    ),
    check_state: record.check_state,
    delivery_disposition: record.disposition,
    blocker_owner: record.blocker_owner,
    next_command: record.next_command,
  });
  const report = buildMergeReport({
    results: handoffs.map(toResult),
    registeredRepos,
    targetRepos: registeredRepos,
    syncHash: 'campaign',
    generatedAt: now,
  });
  const authorization = buildCampaignCommitAuthorization({
    report,
    expectedRepositories: registeredRepos,
    planId: base.plan_id,
    sourceCommit: base.source_commit,
  });
  assert.equal(authorization.authorized, true, authorization.errors.join(', '));
  assert.deepEqual(authorization.not_delivered, [
    { repository: 'stranske/Pension-Data', reason: 'delivery_checks_failed' },
  ]);
});

test('unsealed canary is not merged while its plan is not sealed', () => {
  const now = '2026-12-27T12:00:00.000Z';
  const base = {
    schema: 'workflows-generated-delivery-handoff/v1',
    delivery_generation: '6415gen',
    lane: 'sync',
    plan_id: 'sha256:6415-plan',
    plan_scope: 'full',
    scope_base_sha: '',
    source_commit: 'a'.repeat(40),
    review_state: 'clear',
    check_state: 'ready',
    observed_at: '2026-12-27T11:50:00.000Z',
  };
  const sealedCandidate = (repository, pr, head) => ({
    ...base,
    repository,
    pr,
    branch: 'sync/workflows-candidate',
    head_sha: head,
    disposition: 'current',
    blocker_owner: 'maint-71',
    next_command: 'merge-current-delivery',
    continuation: {
      class: 'terminal',
      lane: 'candidate',
      reason: 'campaign_prepared',
      resume_after: '',
      key: `k${pr}`,
    },
  });
  const mergedDelivery = {
    ...base,
    repository: 'stranske/Ready',
    pr: 677,
    branch: 'sync/workflows-delivery',
    head_sha: 'd'.repeat(40),
    disposition: 'merged',
    blocker_owner: 'none',
    next_command: 'none',
    continuation: {
      class: 'terminal',
      lane: 'delivery',
      reason: 'merged',
      resume_after: '',
      key: 'd677',
    },
  };
  const readyCandidates = [
    sealedCandidate('stranske/Portable-Alpha-Extension-Model', 2493, 'b'.repeat(40)),
    sealedCandidate('stranske/Travel-Plan-Permission', 1739, 'c'.repeat(40)),
  ];
  const unsealedStates = [
    {
      disposition: 'awaiting-review',
      next_command: 'start-generated-delivery-review',
      continuation: {
        class: 'transient',
        lane: 'candidate',
        reason: 'delivery_review_not_started',
        resume_after: '2026-12-27T11:55:00.000Z',
        key: 'k2024-review',
      },
    },
    {
      disposition: 'awaiting-review-settlement',
      next_command: 'settle-review-and-seal-exact-head',
      continuation: {
        class: 'transient',
        lane: 'candidate',
        reason: 'reviewer_settlement_pending',
        resume_after: '2026-12-27T11:55:00.000Z',
        key: 'k2024-settle',
      },
    },
    {
      disposition: 'awaiting-checks',
      next_command: 'rerun-after-generated-delivery-seal-gate',
      check_state: 'checks_pending',
      continuation: {
        class: 'transient',
        lane: 'candidate',
        reason: 'delivery_sealed_checks_pending',
        resume_after: '2026-12-27T11:55:00.000Z',
        key: 'k2024-gate',
      },
    },
    {
      disposition: 'awaiting-seal',
      next_command: 'reseal-exact-head',
      continuation: {
        class: 'transient',
        lane: 'candidate',
        reason: 'sealed_head_mismatch',
        resume_after: '2026-12-27T11:55:00.000Z',
        key: 'k2024-mismatch',
      },
    },
  ];
  const { candidateCommitContinuations } = require('../consumer_sync/sync_dependency_campaign.js');

  for (const unsealed of unsealedStates) {
    const thirdCandidate = {
      ...base,
      repository: 'stranske/trip-planner',
      pr: 2024,
      branch: 'sync/workflows-candidate',
      head_sha: 'e'.repeat(40),
      blocker_owner: 'maint-71',
      ...unsealed,
    };
    const handoffs = [...readyCandidates, thirdCandidate, mergedDelivery];
    assert.deepEqual(candidateCommitContinuations(handoffs), [], unsealed.continuation.reason);
    const planned = planMaint71Continuations(handoffs, { now });
    assert.deepEqual(
      planned.filter((row) => row.lane === 'campaign' || row.reason === 'candidate_commit_ready'),
      [],
      unsealed.continuation.reason,
    );
  }
});

test('prepared campaign keeps no-change evidence from merged deliveries', () => {
  const now = '2026-12-23T18:00:00.000Z';
  const binding = {
    lane: 'sync', plan_id: 'sha256:6027-plan', plan_scope: 'full', scope_base_sha: '',
    source_commit: 'b'.repeat(40), review_state: 'clear', check_state: 'ready',
    observed_at: '2026-12-23T17:50:00.000Z', delivery_generation: '6027gen',
  };
  const evidence = '{"schema":"workflows.consumer-sync-no-change-evidence/v1","version":1,'
    + '"results":[{"repository":"stranske/Manager-Mosaic","head_sha":"' + 'c'.repeat(40) + '"}]}';
  const candidate = (repository, pr, head) => ({
    schema: 'workflows-generated-delivery-handoff/v1', ...binding, repository, pr,
    branch: 'sync/workflows-candidate', head_sha: head, disposition: 'current',
    blocker_owner: 'maint-71', next_command: 'merge-current-delivery',
    campaign_no_change_evidence_json: '',
    continuation: {
      class: 'terminal', lane: 'candidate', reason: 'campaign_prepared', resume_after: '', key: `k${pr}`,
    },
  });
  const mergedDelivery = (repository, pr) => ({
    schema: 'workflows-generated-delivery-handoff/v1', ...binding, repository, pr,
    branch: 'sync/workflows-delivery', head_sha: 'd'.repeat(40), disposition: 'merged',
    blocker_owner: 'none', next_command: 'none', campaign_no_change_evidence_json: evidence,
    continuation: { class: 'terminal', lane: 'delivery', reason: 'merged', resume_after: '', key: `d${pr}` },
  });
  const handoffs = [
    candidate('stranske/Portable-Alpha-Extension-Model', 2493, 'e'.repeat(40)),
    candidate('stranske/Travel-Plan-Permission', 1739, 'f'.repeat(40)),
    candidate('stranske/trip-planner', 2024, 'g'.repeat(40)),
    mergedDelivery('stranske/Ready', 677),
    mergedDelivery('stranske/Counter_Risk', 1244),
  ];
  const registeredRepos = [
    'stranske/Portable-Alpha-Extension-Model',
    'stranske/Travel-Plan-Permission',
    'stranske/trip-planner',
    'stranske/Ready',
    'stranske/Counter_Risk',
    'stranske/Manager-Mosaic',
  ];
  const [planned] = planMaint71Continuations(handoffs, { now, registeredRepos });
  assert.equal(planned.lane, 'campaign');
  assert.equal(planned.reason, 'candidate_commit_ready');
  assert.equal(planned.campaign_no_change_evidence_json, evidence);

  const waitingHandoffs = handoffs.map((record) => (record.branch === 'sync/workflows-delivery'
    ? { ...record, campaign_no_change_evidence_json: '' } : record));
  assert.deepEqual(planMaint71Continuations(waitingHandoffs, { now, registeredRepos }), []);
  const { candidateCommitContinuations, mergeContinuationAcknowledgments, queuedMaint71Intents } =
    require('../consumer_sync/sync_dependency_campaign.js');
  const receipt = {
    lane: 'campaign', key: planned.continuation_key, run_id: 7, run_attempt: 1,
    completed_at: '2026-12-23T17:55:00.000Z',
  };
  assert.deepEqual(
    mergeContinuationAcknowledgments([receipt], [],
      queuedMaint71Intents(waitingHandoffs, { registeredRepos })),
    [],
  );
  assert.deepEqual(planMaint71Continuations(handoffs, {
    now, registeredRepos, acknowledgments: [receipt],
  }), []);
  assert.equal(planMaint71Continuations(handoffs, { now, registeredRepos }).length, 1);
});

test('prepared campaign wakes once every non-candidate delivery merged without no-change evidence', () => {
  // Workflows#6097: Maint 71 emits campaign_no_change_evidence_json only on the campaign lane, so deliveries that
  // merged on the delivery lane carry none. A repo with a merged delivery of the plan needs no no-change evidence
  // (the campaign run recovers it as status=merged), so the prepared commit must not wait on it.
  const now = '2026-12-25T12:00:00.000Z';
  const binding = {
    schema: 'workflows-generated-delivery-handoff/v1', lane: 'sync', plan_id: 'sha256:6097-plan',
    plan_scope: 'full', scope_base_sha: '', source_commit: 'b'.repeat(40), review_state: 'clear',
    check_state: 'ready', observed_at: '2026-12-25T11:50:00.000Z', delivery_generation: '6097gen',
    campaign_no_change_evidence_json: '',
  };
  const candidate = (repository, pr, head) => ({ ...binding, repository, pr,
    branch: 'sync/workflows-candidate', head_sha: head, disposition: 'current',
    blocker_owner: 'maint-71', next_command: 'merge-current-delivery',
    continuation: { class: 'terminal', lane: 'candidate', reason: 'campaign_prepared', resume_after: '', key: `k${pr}` } });
  const delivery = (repository, pr, reason = 'merged') => ({ ...binding, repository, pr,
    branch: 'sync/workflows-delivery', head_sha: 'd'.repeat(40), disposition: reason,
    blocker_owner: 'none', next_command: 'none',
    continuation: { class: 'terminal', lane: 'delivery', reason, resume_after: '', key: `d${pr}` } });
  const candidates = [
    candidate('stranske/Portable-Alpha-Extension-Model', 2493, 'e'.repeat(40)),
    candidate('stranske/Travel-Plan-Permission', 1739, 'f'.repeat(40)),
    candidate('stranske/trip-planner', 2024, 'a'.repeat(40)),
  ];
  const merged = [delivery('stranske/Ready', 677), delivery('stranske/Counter_Risk', 1244)];
  const handoffs = [...candidates, ...merged];
  const registeredRepos = handoffs.map((record) => record.repository);
  const { candidateCommitContinuations } = require('../consumer_sync/sync_dependency_campaign.js');

  for (const options of [{ registeredRepos }, {}]) {
    const [commit] = candidateCommitContinuations(handoffs, options);
    assert.equal(commit.continuation.class, 'transient');
    assert.equal(commit.continuation.reason, 'candidate_commit_ready');
    assert.deepEqual(planMaint71Continuations(handoffs, { now, ...options }).map((row) => row.reason),
      ['candidate_commit_ready']);
  }

  // A registered repo with no merged delivery of this plan still needs evidence.
  const withNoPr = [...registeredRepos, 'stranske/Manager-Mosaic'];
  assert.equal(candidateCommitContinuations(handoffs, { registeredRepos: withNoPr })[0].continuation.reason,
    'no_change_evidence_missing');
  // A delivery that closed without merging is not credited.
  const closed = [...candidates, merged[0], delivery('stranske/Counter_Risk', 1244, 'closed')];
  for (const options of [{ registeredRepos }, {}]) {
    assert.equal(candidateCommitContinuations(closed, options)[0].continuation.reason,
      'no_change_evidence_missing');
  }
  // A merged delivery of another plan is not credited.
  const otherPlan = [...candidates, merged[0],
    { ...delivery('stranske/Counter_Risk', 1244), source_commit: 'c'.repeat(40) }];
  assert.equal(candidateCommitContinuations(otherPlan, { registeredRepos })[0].continuation.reason,
    'no_change_evidence_missing');
  // Owner-excluded manual repos in registeredRepos cannot block the prepared commit.
  const withExcluded = [...registeredRepos, 'stranske/Collab-Admin'];
  assert.equal(candidateCommitContinuations(handoffs, { registeredRepos: withExcluded })[0].continuation.reason,
    'candidate_commit_ready');
  // Case variants in registeredRepos still match merged deliveries and candidates.
  const caseVariantRegistered = registeredRepos.map((repo) => repo.toUpperCase());
  assert.equal(
    candidateCommitContinuations(handoffs, { registeredRepos: caseVariantRegistered })[0].continuation.reason,
    'candidate_commit_ready',
  );
  // A merged PR on a non-delivery branch is not credited (Maint 71 recovers sync/workflows-delivery only).
  const nonDeliveryMerged = [
    ...candidates,
    merged[0],
    { ...delivery('stranske/Counter_Risk', 1244), branch: 'deps/sync-dev-versions-abc' },
  ];
  for (const options of [{ registeredRepos }, {}]) {
    assert.equal(
      candidateCommitContinuations(nonDeliveryMerged, options)[0].continuation.reason,
      'no_change_evidence_missing',
    );
  }
  // A delivery merged on the campaign lane without no-change evidence is also credited.
  const campaignLaneMerged = [
    ...candidates,
    merged[0],
    {
      ...delivery('stranske/Counter_Risk', 1244),
      continuation: { class: 'terminal', lane: 'campaign', reason: 'merged', resume_after: '', key: 'c1244' },
    },
  ];
  assert.equal(
    candidateCommitContinuations(campaignLaneMerged, { registeredRepos })[0].continuation.reason,
    'candidate_commit_ready',
  );
  // Summary and issue body do not report a no-change evidence wait once every non-candidate delivery merged.
  const mergedState = { updated_at: now, delivery_handoffs: handoffs, stats: {} };
  assert.doesNotMatch(
    formatCampaignRunSummaryMarkdown(mergedState, null, { registeredRepos }),
    /waiting:no_change_evidence_missing/,
  );
  assert.doesNotMatch(
    formatCampaignBody(mergedState, { registeredRepos }),
    /waiting on no_change_evidence_missing/,
  );
});

test('mergeDeliveryHandoffs preserves same-plan campaign no-change evidence across non-campaign updates', () => {
  const now = '2026-12-25T12:10:00.000Z';
  const evidence = '{"schema":"workflows.consumer-sync-no-change-evidence/v1","version":1,'
    + '"results":[{"repo":"stranske/Manager-Mosaic","head_sha":"' + 'c'.repeat(40) + '"}]}';
  const newerEvidence = '{"schema":"workflows.consumer-sync-no-change-evidence/v1","version":1,'
    + '"results":[{"repo":"stranske/Manager-Mosaic","head_sha":"' + '9'.repeat(40) + '"}]}';
  const binding = {
    schema: 'workflows-generated-delivery-handoff/v1', lane: 'sync', plan_id: 'sha256:6097-retain',
    plan_scope: 'full', scope_base_sha: '', source_commit: 'b'.repeat(40), review_state: 'clear',
    check_state: 'ready', delivery_generation: '6097ret',
  };
  const candidate = (repository, pr, head) => ({
    ...binding, repository, pr, branch: 'sync/workflows-candidate', head_sha: head,
    disposition: 'current', blocker_owner: 'maint-71', next_command: 'merge-current-delivery',
    campaign_no_change_evidence_json: '', observed_at: '2026-12-25T11:50:00.000Z',
    continuation: { class: 'terminal', lane: 'candidate', reason: 'campaign_prepared', resume_after: '', key: `k${pr}` },
  });
  const campaignDelivery = {
    ...binding, repository: 'stranske/Ready', pr: 677, branch: 'sync/workflows-delivery',
    head_sha: 'd'.repeat(40), disposition: 'awaiting-checks', blocker_owner: 'ci',
    next_command: 'await-required-checks', check_state: 'checks_pending',
    campaign_no_change_evidence_json: evidence, observed_at: '2026-12-25T11:55:00.000Z',
    continuation: { class: 'transient', lane: 'campaign', reason: 'checks_pending', resume_after: '2026-12-25T12:00:00.000Z', key: 'd677' },
  };
  const deliveryLaneMerged = {
    ...binding, repository: 'stranske/Ready', pr: 677, branch: 'sync/workflows-delivery',
    head_sha: 'd'.repeat(40), disposition: 'merged', blocker_owner: 'none', next_command: 'none',
    campaign_no_change_evidence_json: '', observed_at: '2026-12-25T12:05:00.000Z',
    continuation: { class: 'terminal', lane: 'delivery', reason: 'merged', resume_after: '', key: 'd677-m' },
  };
  const candidates = [
    candidate('stranske/Portable-Alpha-Extension-Model', 2493, 'e'.repeat(40)),
    candidate('stranske/Travel-Plan-Permission', 1739, 'f'.repeat(40)),
    candidate('stranske/trip-planner', 2024, 'a'.repeat(40)),
  ];
  const registeredRepos = [
    ...candidates.map((record) => record.repository),
    'stranske/Ready',
    'stranske/Manager-Mosaic',
  ];

  // A delivery-lane merge update for the same plan must not erase previously observed no-change evidence.
  const merged = mergeDeliveryHandoffs([...candidates, campaignDelivery], [deliveryLaneMerged], now);
  const ready = merged.find((record) => record.repository === 'stranske/Ready');
  assert.equal(ready.campaign_no_change_evidence_json, evidence);
  const [planned] = planMaint71Continuations(merged, { now, registeredRepos });
  assert.equal(planned.lane, 'campaign');
  assert.equal(planned.reason, 'candidate_commit_ready');
  assert.equal(planned.campaign_no_change_evidence_json, evidence);

  // Newer non-empty evidence on the same plan replaces the retained evidence.
  const refreshed = mergeDeliveryHandoffs(merged, [{
    ...deliveryLaneMerged,
    campaign_no_change_evidence_json: newerEvidence,
    observed_at: '2026-12-25T12:06:00.000Z',
  }], now);
  assert.equal(
    refreshed.find((record) => record.repository === 'stranske/Ready').campaign_no_change_evidence_json,
    newerEvidence,
  );

  // Evidence from a prior plan must not carry over to a different plan on the same PR.
  const nextPlan = mergeDeliveryHandoffs([campaignDelivery], [{
    ...deliveryLaneMerged,
    source_commit: 'c'.repeat(40),
    observed_at: '2026-12-25T12:07:00.000Z',
  }], now);
  assert.equal(nextPlan[0].campaign_no_change_evidence_json, '');

  // A delayed same-plan campaign update arriving after a newer terminal delivery-lane merge
  // still preserves its no-change evidence without reviving the merged delivery.
  const delayedCampaign = mergeDeliveryHandoffs([...candidates, deliveryLaneMerged], [campaignDelivery], now);
  const delayedReady = delayedCampaign.find((record) => record.repository === 'stranske/Ready');
  assert.equal(delayedReady.continuation.class, 'terminal');
  assert.equal(delayedReady.continuation.reason, 'merged');
  assert.equal(delayedReady.campaign_no_change_evidence_json, evidence);
  assert.equal(
    planMaint71Continuations(delayedCampaign, { now, registeredRepos })[0].reason,
    'candidate_commit_ready',
  );

  // Delayed older evidence must not overwrite newer retained evidence for the same plan.
  const newerRetained = mergeDeliveryHandoffs(refreshed, [campaignDelivery], now);
  assert.equal(
    newerRetained.find((record) => record.repository === 'stranske/Ready').campaign_no_change_evidence_json,
    newerEvidence,
  );
});

test('registered no-PR consumer keeps campaign plan waiting without no-change evidence', () => {
  const now = '2026-12-23T18:00:00.000Z';
  const binding = {
    lane: 'sync', plan_id: 'sha256:6027-no-pr', plan_scope: 'full', scope_base_sha: '',
    source_commit: 'b'.repeat(40), review_state: 'clear', check_state: 'ready',
    observed_at: '2026-12-23T17:50:00.000Z', delivery_generation: '6027nopr',
  };
  const candidate = (repository, pr, head) => ({
    schema: 'workflows-generated-delivery-handoff/v1', ...binding, repository, pr,
    branch: 'sync/workflows-candidate', head_sha: head, disposition: 'current',
    blocker_owner: 'maint-71', next_command: 'merge-current-delivery',
    campaign_no_change_evidence_json: '',
    continuation: {
      class: 'terminal', lane: 'candidate', reason: 'campaign_prepared', resume_after: '', key: `k${pr}`,
    },
  });
  const candidates = [
    candidate('stranske/Portable-Alpha-Extension-Model', 2493, 'e'.repeat(40)),
    candidate('stranske/Travel-Plan-Permission', 1739, 'f'.repeat(40)),
    candidate('stranske/trip-planner', 2024, 'g'.repeat(40)),
  ];
  const registeredRepos = [
    ...candidates.map((record) => record.repository),
    'stranske/Manager-Mosaic',
  ];
  const { candidateCommitContinuations } = require('../consumer_sync/sync_dependency_campaign.js');
  const [waiting] = candidateCommitContinuations(candidates, { registeredRepos });
  assert.equal(waiting.continuation.class, 'actionable');
  assert.equal(waiting.continuation.reason, 'no_change_evidence_missing');
  assert.deepEqual(planMaint71Continuations(candidates, { now, registeredRepos }), []);
  const [ungated] = planMaint71Continuations(candidates, { now });
  assert.equal(ungated.reason, 'candidate_commit_ready');
  assert.deepEqual(planMaint71Continuations(candidates, {
    now, registeredRepos: candidates.map((record) => record.repository),
  }).map((row) => row.reason), ['candidate_commit_ready']);

  const summary = formatCampaignRunSummaryMarkdown({
    updated_at: now, delivery_handoffs: candidates, stats: {},
  }, null, { registeredRepos });
  assert.match(
    summary,
    /lane=campaign; class=actionable; status=no_change_evidence_missing; planner=waiting:no_change_evidence_missing/,
  );
  const unregisteredSummary = formatCampaignRunSummaryMarkdown({
    updated_at: now, delivery_handoffs: candidates, stats: {},
  });
  assert.doesNotMatch(unregisteredSummary, /waiting:no_change_evidence_missing/);
  const bodyState = { updated_at: now, delivery_handoffs: candidates, stats: {} };
  assert.match(formatCampaignBody(bodyState, { registeredRepos }), /waiting on no_change_evidence_missing: 1/);
  assert.doesNotMatch(formatCampaignBody(bodyState), /waiting on no_change_evidence_missing/);
});

test('planMaint71Continuations requeues a campaign intent when its acknowledgment predates the latest candidate observation', () => {
  // Replay of 2026-11-18: Maint 71 run 44243878235 completed before Maint 82
  // re-observed the same candidate heads as campaign_prepared.
  const observedAt = '2026-11-18T05:53:07.361Z';
  const base = {
    schema: 'workflows-generated-delivery-handoff/v1', delivery_generation: 'live-replay',
    lane: 'sync', plan_id: 'sha256:live-plan', plan_scope: 'full', scope_base_sha: '',
    source_commit: 'a'.repeat(40), review_state: 'clear', check_state: 'ready', observed_at: observedAt,
  };
  const candidate = (repository, pr, head) => ({ ...base, repository, pr, branch: 'sync/workflows-candidate',
    head_sha: head, disposition: 'current', blocker_owner: 'maint-71', next_command: 'merge-current-delivery',
    continuation: { class: 'terminal', lane: 'candidate', reason: 'campaign_prepared', resume_after: '', key: `k${pr}` } });
  const candidates = [
    candidate('stranske/Portable-Alpha-Extension-Model', 2522, 'b'.repeat(40)),
    candidate('stranske/Travel-Plan-Permission', 1770, 'c'.repeat(40)),
    candidate('stranske/trip-planner', 2050, 'd'.repeat(40)),
  ];
  const now = '2026-11-18T06:00:00.000Z';
  const planned = planMaint71Continuations(candidates, { now });
  assert.equal(planned.length, 1);
  assert.equal(planned[0].lane, 'campaign');

  const staleAcknowledgment = { lane: 'campaign', key: planned[0].continuation_key,
    run_id: 44243878235, completed_at: '2026-11-18T05:25:19Z' };
  assert.deepEqual(planMaint71Continuations(candidates, { now, acknowledgments: [staleAcknowledgment] })
    .map(({ lane, continuation_key, resume_after }) => ({ lane, continuation_key, resume_after })), [{
    lane: 'campaign', continuation_key: planned[0].continuation_key, resume_after: observedAt,
  }]);

  const freshAcknowledgment = { ...staleAcknowledgment, completed_at: '2026-11-18T05:54:00Z' };
  assert.deepEqual(planMaint71Continuations(candidates, { now, acknowledgments: [freshAcknowledgment] }), []);
});

test('mergeContinuationAcknowledgments keeps the newest receipt so a fresh run still acknowledges its intent', () => {
  const { mergeContinuationAcknowledgments } = require('../consumer_sync/sync_dependency_campaign.js');
  // Review on #4743: newest-first history (05:54 then 05:25) must not leave the 05:25 receipt.
  const key = 'cand-20ff31ce9c634ae1bb13';
  const intents = [{ lane: 'campaign', continuation_key: key, resume_after: '2026-11-18T05:53:07.361Z' }];
  const run = (id, updated) => ({ id, run_attempt: 1, status: 'completed', conclusion: 'success',
    event: 'workflow_dispatch', repository: { full_name: 'stranske/Workflows' }, head_branch: 'main',
    path: '.github/workflows/maint-71-merge-sync-prs.yml', display_title: `Merge Sync PRs [campaign] ${key}`,
    updated_at: updated });
  const receipts = mergeContinuationAcknowledgments([], [run(2, '2026-11-18T05:54:00Z'), run(1, '2026-11-18T05:25:19Z')], intents);
  assert.deepEqual(receipts.map((r) => r.run_id), [2]);
  // a persisted older receipt is replaced by a newer run, never the reverse
  const persisted = [{ lane: 'campaign', key, run_id: 1, run_attempt: 1, completed_at: '2026-11-18T05:25:19Z' }];
  assert.deepEqual(mergeContinuationAcknowledgments(persisted, [run(2, '2026-11-18T05:54:00Z')], intents)
    .map((r) => r.run_id), [2]);
  const newer = [{ ...persisted[0], run_id: 3, completed_at: '2026-11-18T06:30:00Z' }];
  assert.deepEqual(mergeContinuationAcknowledgments(newer, [run(2, '2026-11-18T05:54:00Z')], intents)
    .map((r) => r.run_id), [3]);
});

test('compact body names the stored state when the queue is empty', () => {
  const filler = 'x'.repeat(500);
  const state = {
    updated_at: '2026-12-23T18:27:00Z',
    stats: {
      repos_checked: 1,
      repos_requested: 1,
      sync_prs_open: 0,
      dependabot_prs_open: 0,
      active_review_threads: 0,
      items_needing_local_codex: 0,
      items_claimable_local_codex: 0,
    },
    items: [],
    handoff_reassessments: Array.from({ length: 160 }, (_, index) => ({ id: `r-${index}`, note: filler })),
  };
  const marker = formatCampaignMarker(state);
  assert.ok(marker.length > 60000, `expected a large marker, got ${marker.length}`);

  const body = formatCampaignBody(state);

  assert.equal(body.includes('more review-thread work than fits'), false);
  assert.match(body, /exceeds the 60000-character limit/);
  assert.ok(body.includes(`stored state marker alone is ${marker.length} characters`));
  assert.match(body, /Queued: 0 review threads, 0 items needing local Codex; drainable: 0 claimable/);
  assert.ok(body.includes(marker));
});
