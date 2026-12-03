'use strict';

const assert = require('node:assert/strict');
const test = require('node:test');
const { SHIPMENT: s } = require('../consumer_sync/lms_guard_shipment');
const { inspectSlot } = require('../consumer_sync/lms_guard_stage');

const head = '3'.repeat(40);
const desiredTree = '4'.repeat(40);
const target = '.github/workflows/agents-guard.yml';
const branch = 'sync/workflows-delivery';
const canaryEvidence = { results: [{ repo: 'stranske/trip-planner' }] };
function fixture(ref = s.previous_ref) {
  const pull = { head: { sha: ref, ref: branch, repo: { full_name: s.receiver } },
    base: { ref: 'main', repo: { full_name: s.receiver } } };
  const commit = { sha: ref, author: { login: 'agents-workflows-bot[bot]' },
    parents: [{ sha: s.receiver_base }], files: [{ filename: target, status: 'modified', sha: s.receiver_blob }],
    commit: { verification: { verified: true, reason: 'valid' }, tree: { sha: desiredTree },
      message: ['Consumer-sync plan ID: ' + s.plan_id, 'Scope base SHA: ' + s.scope_base_sha,
        'Source commit: ' + s.source_commit, 'Plan scope: ' + s.plan_scope,
        'Canary evidence JSON (base64): ' + Buffer.from(JSON.stringify(canaryEvidence)).toString('base64')].join('\n') } };
  const seen = {
    ['pulls/' + s.previous_pr]: { ...pull, number: s.previous_pr, merged: true, state: 'closed' },
    ['compare/' + ref + '...' + s.receiver_base]: { status: 'ahead', merge_base_commit: { sha: ref } },
    ['commits/' + ref]: commit,
    ['commits/' + ref + '/pulls?per_page=100']: [],
    'git/ref/heads/main': { object: { sha: s.receiver_base } },
    ['git/ref/heads/' + encodeURIComponent(branch)]: { object: { sha: ref } },
    ['pulls?state=open&head=stranske%3A' + encodeURIComponent(branch) + '&per_page=100']: [],
  };
  return { check: () => inspectSlot({ read: route => { assert.ok(route in seen, route); return seen[route]; },
    desiredTree, base: s.receiver_base, blob: s.receiver_blob, changedPaths: [target], canaryEvidence }), seen, pull, commit };
}

test('advance only the signed merged predecessor in the current LMS lineage', () => {
  const { check, seen } = fixture();
  assert.deepEqual(check(), { action: 'advance', head: s.previous_ref, pr: null });
  seen['pulls/' + s.previous_pr].merged = false;
  assert.throws(check, /not terminal/);
});
test('resume an interrupted publication from the same signed tree; retain any closed disposition', () => {
  const { check, seen } = fixture(head);
  assert.deepEqual(check(), { action: 'resume', head, pr: null });
  seen['commits/' + head + '/pulls?per_page=100'] = [{ number: 100 }];
  assert.throws(check, /closed LMS/);
});
test('refuse another signed payload on the stable branch', () => {
  const { check, commit } = fixture(head);
  commit.commit.tree.sha = '2'.repeat(40);
  assert.throws(check, /differs from the signed/);
});
test('reuse an existing same-plan PR without resetting its review', () => {
  const { check, seen, pull } = fixture(head);
  const row = { durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836', plan_id: s.plan_id,
    generation: s.plan_id.slice(7, 19), repository: s.receiver, source_commit: s.source_commit,
    desired_tree_hash: desiredTree, head_observed_sha: head, head_observed_at: '2026-12-03T23:00:00Z',
    lease_expires_at: new Date(Date.now() + 3600000).toISOString(), delivery_state: 'staging' };
  const open = seen['pulls?state=open&head=stranske%3A' + encodeURIComponent(branch) + '&per_page=100'];
  open.push({ ...pull, user: { login: 'stranske' }, number: 895, state: 'open', draft: false,
    body: '<!-- sync-pr-delivery-record:v1 ' + JSON.stringify(row) + ' -->' });
  assert.deepEqual(check(), { action: 'existing', head, pr: 895 });
  open[0].user.login = 'another-owner';
  assert.throws(check, /different ownership/);
});
