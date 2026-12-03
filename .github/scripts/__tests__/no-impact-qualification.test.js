'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const { observeSourceDelta } = require('../consumer_sync/no_impact_source_delta');
const { qualifyPublicCanary, readCandidateOwner } = require('../consumer_sync/no_impact_qualification');

const repository = 'stranske/Portable-Alpha-Extension-Model';
const ref = 'a'.repeat(40);
const nativeRun = 47151256535;
const nativeJob = 144413367521;

function fixture() {
  const branch = { name: 'main', commit: { sha: ref }, protection: { enabled: true,
    required_status_checks: { enforcement_level: 'everyone', strict: true, contexts: ['gate-summary'],
      checks: [{ context: 'gate-summary', app_id: 15368 }] } } };
  const state = { repository, branch, ref, policyObservations: [],
    check: { id: nativeJob, name: 'gate-summary', app: { id: 15368 }, head_sha: ref,
      status: 'completed', conclusion: 'success',
      details_url: `https://github.com/${repository}/actions/runs/${nativeRun}/job/${nativeJob}` },
    rules: [],
    run: { id: nativeRun, head_sha: ref, head_branch: 'main', path: '.github/workflows/pr-00-gate.yml',
      status: 'completed', conclusion: 'success', run_attempt: 1, repository: { full_name: repository },
      head_repository: { full_name: repository } },
  };
  const get = async (repo, resource, query) => {
    assert.equal(repo, repository);
    if (resource === '') return { full_name: repository, default_branch: 'main', private: false };
    if (resource === 'branches/main') return structuredClone(state.branch);
    if (resource === 'rules/branches/main') return structuredClone(state.rules);
    if (resource === 'actions/runs/' + nativeRun) return state.run;
    if (resource === 'actions/jobs/' + nativeJob) return { id: nativeJob, name: 'gate-summary',
      run_id: nativeRun, run_attempt: 1, head_sha: ref, status: 'completed', conclusion: 'success' };
    assert.equal(resource, 'commits/' + ref + '/check-runs');
    assert.equal(query.filter, 'latest');
    const check_runs = query.check_name === state.check.name ? [state.check] : [];
    return { check_runs, total_count: check_runs.length };
  };
  return { state, get, qualify: () => qualifyPublicCanary({ get, repository, branch: 'main', ref,
    observePolicy: policy => state.policyObservations.push(policy) }) };
}

test('qualification records exact checked head, required publisher and native Gate run', async () => {
  const { state, qualify } = fixture();
  assert.equal(await qualify(), true);
  assert.deepEqual(state.policyObservations[0].gateRuns, [nativeRun]);
  assert.equal(state.policyObservations[0].checks[0].app, 15368);
});

test('wrong check publisher refuses an otherwise successful Gate', async () => {
  const { state, qualify } = fixture();
  state.check.app.id = 999;
  assert.equal(await qualify(), false);
});

test('simultaneous ruleset context is required alongside classic protection', async () => {
  const { state, qualify } = fixture();
  state.rules = [{ type: 'required_status_checks', parameters: {
    required_status_checks: [{ context: 'additional-context', integration_id: 15368 }],
  } }];
  assert.equal(await qualify(), false);
});

test('a linked Gate run on another native head is refused', async () => {
  const { state, qualify } = fixture();
  state.run.head_sha = 'b'.repeat(40);
  await assert.rejects(qualify(), /native_no_impact_gate_run_unverified/);
});


test('legacy Gate status requires its exact native publisher and publishing attempt', async () => {
  const { state } = fixture();
  const context = 'Gate / gate';
  const id = 60573811692;
  const summary = { id, context, state: 'success',
    target_url: `https://github.com/${repository}/actions/runs/${nativeRun}` };
  const status = { ...summary, created_at: '2026-12-03T16:30:18Z',
    creator: { id: 41898282, login: 'github-actions[bot]', type: 'Bot' } };
  const job = { id: nativeJob, name: 'gate-summary', run_id: nativeRun, run_attempt: 1, head_sha: ref,
    status: 'completed', conclusion: 'success', steps: [{
      name: 'Report Gate commit status', status: 'completed', conclusion: 'success',
      started_at: '2026-12-03T16:30:18Z', completed_at: '2026-12-03T16:30:19Z',
    }] };
  const qualify = (records, attemptJob, app = 15368) => qualifyPublicCanary({
    repository, branch: 'main', ref, get: async (_, resource, query) => ({
      '': { full_name: repository, default_branch: 'main', private: false },
      'branches/main': { ...state.branch, protection: { enabled: false,
        required_status_checks: { contexts: [] } } },
      'rules/branches/main': [{ type: 'required_status_checks', parameters: {
        required_status_checks: [{ context, integration_id: app }] } }],
      [`commits/${ref}/check-runs`]: { check_runs: [], total_count: 0 },
      [`commits/${ref}/status`]: { statuses: [summary], total_count: 1, sha: ref },
      [`commits/${ref}/statuses`]: typeof records === 'function' ? records(query?.page) : records,
      [`actions/runs/${nativeRun}`]: state.run,
      [`actions/runs/${nativeRun}/attempts/1/jobs`]: { jobs: [attemptJob], total_count: 1 },
    })[resource],
  });

  assert.equal(await qualify([status], job), true);
  assert.equal(await qualify([status], job, null), true);
  assert.equal(await qualify([status], job, 999), false);
  const firstPage = Array.from({ length: 100 }, (_, index) => ({ id: id + index + 1 }));
  assert.equal(await qualify(page => page === 1 ? firstPage : [status], job), true);
  await assert.rejects(qualify(page => page === 1 ? firstPage : [firstPage[0], status], job),
    /incomplete_inventory/);
  for (const record of [{ ...status, id: id + 1 }, { ...status, creator: null },
    { ...status, creator: { ...status.creator, id: 999 } }]) {
    await assert.rejects(qualify([record], job), /gate_status_publisher_unverified/);
  }
  await assert.rejects(qualify([status], { ...job, run_attempt: 2 }), /gate_job_unverified/);
  await assert.rejects(qualify([{ ...status, created_at: '2026-12-03T16:31:00Z' }], job),
    /gate_job_unverified/);
});

test('unknown competing candidate owner is refused without inspecting its files', async () => {
  await assert.rejects(readCandidateOwner(async (_repo, resource) => {
    assert.equal(resource, 'pulls');
    return [{ number: 2569, state: 'open', user: { login: 'other-owner' } }];
  }, repository, new Set()), /native_no_impact_canary_owner_unverified/);
});

test('receiver projection matches ordinary writer and dependencies remain byte-identical', async () => {
  const sourceRepo = 'stranske/Workflows';
  const receiver = 'stranske/learning-management-system';
  const source = 'c'.repeat(40);
  const target = '.github/workflows/agents-guard.yml';
  const registryPath = '.github/agents/registry.yml';
  const guard = Buffer.from('# Managed Guide\n\nname: Agents Guard\non: pull_request\n');
  const registryBytes = Buffer.from('# managed registry\nagents: {}\n');
  const entry = (target, bytes, include_repos, requires) => ({
    target, resolved_source: 'templates/consumer-repo/' + target,
    content_sha256: 'sha256:' + createHash('sha256').update(bytes).digest('hex'),
    delivery: 'copy', is_directory: false, sync_mode: null,
    include_repos, skip_repos: [], requires,
  });
  const primary = entry(target, guard, [receiver], [registryPath]);
  const dependency = entry(registryPath, registryBytes, [], []);
  const plan = { plan_id: 'scoped', entries: [primary, dependency], removals: [] };
  const full = { ...plan, plan_id: 'full' };
  const scope = { mode: 'source-delta', plan_id: plan.plan_id, full_plan_id: full.plan_id,
    source_commit: source, base_sha: 'b'.repeat(40), matched_changed_paths: [primary.resolved_source],
    dependency_targets: [registryPath] };
  const observe = (installed, peerRegistry = registryBytes) => observeSourceDelta({
    plan, full, scope, registry: [receiver, repository], readHead: async () => ref,
    readBytes: async (repo, head, path) => {
      if (repo === sourceRepo) {
        assert.equal(head, source);
        return path === primary.resolved_source ? guard : registryBytes;
      }
      if (path === registryPath) return repo === receiver ? registryBytes : peerRegistry;
      assert.equal(repo, receiver);
      return Buffer.from(installed);
    },
  });

  const changed = await observe('# Previous Guide\r\nname: Agents Guard\r\non: workflow_dispatch\r\n');
  assert.deepEqual(changed.rows.map(row => row.changed_paths), [[target], []]);
  await assert.rejects(observe('# Previous Guide\n  # old header\n\nname: Agents Guard\non: pull_request\n'),
    /no_impact_receiver_change_not_observed/);
  await assert.rejects(observe('# Managed Guide\r\n\r\nname: Agents Guard\r\non: pull_request'),
    /no_impact_receiver_change_not_observed/);
  await assert.rejects(observe('name: Old Guard\n', Buffer.from('# another registry header\nagents: {}\n')),
    /no_impact_dependency_changed/);
});

test('write boundary reuses exact publication but rechecks the current attempt and effective policy', async () => {
  const { state, get, qualify } = fixture();
  assert.equal(await qualify(), true);
  const priorPolicy = state.policyObservations[0];
  const reads = [];
  const recheck = () => qualifyPublicCanary({
    repository, branch: 'main', ref, priorPolicy, priorAttempts: { [nativeRun]: 1 },
    get: (repo, path, args) => { reads.push(path); return get(repo, path, args); },
    observePolicy: current => assert.deepEqual(current, priorPolicy),
  });
  assert.equal(await recheck(), true);
  assert.equal(reads.filter(path => path === 'rules/branches/main').length, 2);
  assert.equal(reads.filter(path => path === 'branches/main').length, 2);
  assert.equal(reads.filter(path => path.startsWith('actions/jobs/')).length, 0);
  assert.equal(reads.filter(path => path.startsWith('actions/runs/')).length, 1);
  state.run.run_attempt++;
  await assert.rejects(recheck(), /native_no_impact_gate_attempt_changed/);
  state.run.run_attempt--;
  state.check.id++;
  await assert.rejects(recheck(), /native_no_impact_gate_identity_changed/);
});

test('two required contexts on all three write-boundary canaries fit one shared REST window', async () => {
  const { sharedPublicReadBudget } = require('../consumer_sync/no_impact_handoff');
  const { mkdtempSync, rmSync } = require('node:fs');
  const { tmpdir } = require('node:os');
  const { join } = require('node:path');
  const root = mkdtempSync(join(tmpdir(), 'no-impact-rest-'));
  const file = join(root, 'same-runner-budget');
  let total = 0;
  try {
    for (const phase of ['prepare', 'commit']) {
      const charge = sharedPublicReadBudget(file);
      const count = () => { charge(); total++; };
      for (let index = 0; index < 3; index++) {
        const { state, get } = fixture();
        const checkName = 'second required check';
        state.branch.protection.required_status_checks.contexts.push(checkName);
        state.branch.protection.required_status_checks.checks.push({ context: checkName, app_id: 15368 });
        const read = (repo, resource, query) => query?.check_name === checkName
          ? { check_runs: [{ ...state.check, id: nativeJob + 1, name: checkName }], total_count: 1 }
          : get(repo, resource, query);
        let policy;
        const args = { repository, branch: 'main', ref, get: read };
        assert.equal(await qualifyPublicCanary({ ...args, observePolicy: value => { policy = value; } }), true);
        count(); // Exact candidate owner PR inventory; ref itself uses Git.
        assert.equal(await qualifyPublicCanary({ ...args, priorPolicy: policy, priorAttempts: { [nativeRun]: 1 },
          get: (...params) => { count(); return read(...params); } }), true);
        // Two of the three installed canaries publish an additional legacy status.
        if (index < 2) count();
      }
      for (let check = 0; check < 3; check++) count(); // Receiver inventory, source run and signed writer run.
      assert.equal(total, phase === 'prepare' ? 29 : 58);
    }
    const resumed = sharedPublicReadBudget(file);
    resumed(); resumed();
    assert.throws(resumed, /native_no_impact_public_read_budget_exhausted/);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test('two native contexts for one Gate run consume one run read in each separate write phase', async () => {
  const { state, get } = fixture();
  const name = 'Gate / gate';
  const id = 60573811692;
  const status = { id, context: name, state: 'success',
    target_url: `https://github.com/${repository}/actions/runs/${nativeRun}` };
  const branches = state.branch.protection.required_status_checks;
  branches.contexts.push(name);
  branches.checks.push({ context: name, app_id: 15368 });
  const priorPolicy = {
    gateRuns: [nativeRun], checks: [{ id: nativeJob }], statuses: [{ id }],
  };
  const queried = [];
  let reads = 0;
  const qualify = () => qualifyPublicCanary({
    repository, branch: 'main', ref, priorPolicy, priorAttempts: { [nativeRun]: 1 },
    get: (repo, path, query) => {
      if (path === 'actions/runs/' + nativeRun) reads++;
      if (path === 'commits/' + ref + '/status') return { statuses: [status], total_count: 1, sha: ref };
      if (query?.check_name) queried.push(query.check_name);
      return get(repo, path, query);
    },
  });
  assert.equal(await qualify(), true);
  assert.equal(reads, 1);
  assert.deepEqual(queried.sort(), ['Gate / gate', 'gate-summary']);
  assert.equal(await qualify(), true);
  assert.equal(reads, 2);
  state.run.run_attempt = 2;
  await assert.rejects(qualify(), /native_no_impact_gate_attempt_changed/);
  assert.equal(reads, 3);
});
