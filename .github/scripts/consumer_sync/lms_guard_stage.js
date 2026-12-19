'use strict';

const { execFileSync } = require('node:child_process');
const { isDeepStrictEqual } = require('node:util');
const { parseDeliveryRecord, mergeEligibility } = require('../sync_pr_lease_contract');
const { isTrustedGeneratedDeliveryPr } = require('./sync_pr_merge_contract');
const { SHIPMENT } = require('./lms_guard_shipment');

const branch = 'sync/workflows-delivery';
const target = '.github/workflows/agents-guard.yml';
const signed = commit => commit.author?.login === 'agents-workflows-bot[bot]'
  && commit.commit?.verification?.verified === true && commit.commit.verification.reason === 'valid';
const requireState = (condition, reason) => { if (!condition) throw new Error(reason); };

// A retry can encounter the old merged head, a signed head whose PR creation
// was interrupted, or the already-open delivery. Each has a distinct next step.
function inspectSlot({ read, desiredTree, base, blob, changedPaths, canaryEvidence }) {
  const s = SHIPMENT;
  requireState(base === s.receiver_base && blob === s.receiver_blob
    && /^[a-f0-9]{40}$/.test(desiredTree) && isDeepStrictEqual(changedPaths, [target]),
  'LMS staged tree differs from the reviewed delivery');
  const tip = name => read('git/ref/heads/' + encodeURIComponent(name)).object.sha;
  const defaultHead = tip('main');
  const head = tip(branch);
  requireState(defaultHead === base && /^[a-f0-9]{40}$/.test(head), 'LMS base or stable ref changed');
  const openRoute = 'pulls?state=open&head=stranske%3A' + encodeURIComponent(branch) + '&per_page=100';
  const open = read(openRoute);
  const isSubject = pr => pr.head.sha === head && pr.head.ref === branch
    && pr.head.repo?.full_name === s.receiver && pr.base.repo?.full_name === s.receiver && pr.base.ref === 'main';
  requireState(Array.isArray(open) && open.length <= 1 && open.every(pr => pr.state === 'open'
    && !pr.draft && isSubject(pr)), 'Conflicting LMS stable PR');
  const commit = read('commits/' + head);
  requireState(commit.sha === head && signed(commit), 'Stable head lacks the verified Workflows signature');
  let action;
  let pr = null;
  if (head === s.previous_ref) {
    const previous = read('pulls/' + s.previous_pr);
    const lineage = read('compare/' + head + '...' + base);
    requireState(open.length === 0 && previous.number === s.previous_pr && previous.merged === true
      && previous.state === 'closed' && isSubject(previous) && lineage.merge_base_commit?.sha === head
      && ['ahead', 'identical'].includes(lineage.status), 'Previous delivery is not terminal in LMS main');
    action = 'advance';
  } else {
    const lines = commit.commit.message.split('\n');
    const trailer = key => {
      const matches = lines.filter(line => line.startsWith(key + ': '));
      requireState(matches.length === 1, 'Ambiguous signed LMS trailer: ' + key);
      return matches[0].slice(key.length + 2);
    };
    requireState(commit.parents?.length === 1 && commit.parents[0].sha === base
      && commit.commit.tree?.sha === desiredTree && commit.files?.length === 1
      && commit.files[0].filename === target && commit.files[0].status === 'modified'
      && commit.files[0].sha === blob && trailer('Consumer-sync plan ID') === s.plan_id
      && trailer('Scope base SHA') === s.scope_base_sha && trailer('Source commit') === s.source_commit
      && trailer('Plan scope') === s.plan_scope
      && isDeepStrictEqual(JSON.parse(Buffer.from(trailer('Canary evidence JSON (base64)'), 'base64').toString()), canaryEvidence),
    'Existing stable head differs from the signed LMS shipment');
    if (open.length) {
      const row = open[0];
      const record = parseDeliveryRecord(row.body || '');
      requireState(record?.head_observed_sha === head && record.plan_id === s.plan_id
        && record.source_commit === s.source_commit && record.repository === s.receiver
        && record.desired_tree_hash === desiredTree && isTrustedGeneratedDeliveryPr(row,
          ['stranske', 'stranske-automation-bot', 'agents-workflows-bot[bot]', 'github-actions[bot]'])
        && mergeEligibility(record, { planId: s.plan_id, repository: s.receiver }).eligible,
      'Open LMS PR has different ownership');
      pr = row.number;
      action = 'existing';
    } else {
      const associated = read('commits/' + head + '/pulls?per_page=100');
      requireState(Array.isArray(associated) && !associated.length, 'Previously closed LMS delivery');
      action = 'resume';
    }
  }
  const reread = read(openRoute);
  requireState(isDeepStrictEqual(reread.map(row => [row.number, row.head.sha, row.body]),
    open.map(row => [row.number, row.head.sha, row.body]))
    && tip('main') === base && tip(branch) === head, 'LMS slot changed during qualification');
  return { action, head, pr };
}

if (require.main === module) {
  const git = (...args) => execFileSync('git', args, { encoding: 'utf8' }).trim();
  const read = route => JSON.parse(execFileSync('gh',
    ['api', 'repos/' + SHIPMENT.receiver + '/' + route], { encoding: 'utf8' }));
  const result = inspectSlot({ read, desiredTree: git('write-tree'), base: git('rev-parse', 'HEAD'),
    blob: git('rev-parse', ':' + target), changedPaths: git('diff', '--cached', '--name-only').split('\n'),
    canaryEvidence: JSON.parse(process.env.CANARY_EVIDENCE_JSON) });
  process.stdout.write(JSON.stringify(result));
}

module.exports = { inspectSlot };
