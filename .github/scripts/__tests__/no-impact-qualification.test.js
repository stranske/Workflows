'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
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
      status: 'completed', conclusion: 'success', repository: { full_name: repository },
      head_repository: { full_name: repository } },
  };
  const get = async (repo, resource, query) => {
    assert.equal(repo, repository);
    if (resource === '') return { full_name: repository, default_branch: 'main', private: false };
    if (resource === 'branches/main') return structuredClone(state.branch);
    if (resource === 'rules/branches/main') return structuredClone(state.rules);
    if (resource === 'actions/runs/' + nativeRun) return state.run;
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

test('unknown competing candidate owner is refused without inspecting its files', async () => {
  await assert.rejects(readCandidateOwner(async (_repo, resource) => {
    assert.equal(resource, 'pulls');
    return [{ number: 2569, state: 'open', user: { login: 'other-owner' } }];
  }, repository, new Set()), /native_no_impact_canary_owner_unverified/);
});
