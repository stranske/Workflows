'use strict';

const { createHash } = require('node:crypto');
const { isDeepStrictEqual } = require('node:util');
const { createTokenAwareRetry } = require('../github-api-with-retry');
const receiptReader = require('./maint68_scoped_receipt');
const qualification = require('./no_impact_qualification');
const publicGit = require('./no_impact_git');
const { noChangeCarriesToHead } = require('./sync_pr_merge_contract');
const {
  buildNoChangeCanaryEvidence, buildNoChangeEvidence, mergeCampaignNoChangeEvidence,
} = require('./sync_run_contract');

const REPOSITORY = 'stranske/Workflows';
const MAIN = 'refs/heads/main';
const PRODUCER = '.github/workflows/maint-68-sync-consumer-repos.yml';
const WORKFLOW_REFS = new Set([
  `${REPOSITORY}/${PRODUCER}@${MAIN}`,
  `${REPOSITORY}/.github/workflows/maint-71-merge-sync-prs.yml@${MAIN}`,
]);
const GUARD = '.github/workflows/agents-guard.yml';
const SOURCE_GUARD = `templates/consumer-repo/${GUARD}`;
const INSTALLED_GUARD = 'e94b4eb786e9d7dff8cb9e24e2dbfcf77e36278d';

// This receipt admits only the reviewed source range and original read-only run.
const SHIPMENT = Object.freeze({
  plan_id: 'sha256:b7cb0896ec1aaedf1b58a9258e8ac9dfcd327c3e16211864bbc8bf6868c9cbf4',
  plan_scope: 'source-delta',
  scope_base_sha: '8048bdff78072c01a23c1ad4ce870a3383f0a8c3',
  source_commit: '1cbb2e93264c0313209472f53706313021db6e4b',
  receiver: 'stranske/learning-management-system',
  receiver_base: '8b60a897bcb633433ca02aecd0223d637dc6d7d9',
  receiver_blob: '9bb847748ab5c04ce1b38f44bfa23ff17589142a',
  previous_ref: '08ee447b495ed4bf5dfc22377d25eb111b11395e',
  previous_pr: 895,
  run_id: 47234426287,
  canaries: Object.freeze([
    'stranske/Travel-Plan-Permission',
    'stranske/trip-planner',
    'stranske/Portable-Alpha-Extension-Model',
  ]),
});
const NATIVE = Object.freeze({
  run_attempt: 1,
  head_sha: '1cbb2e93264c0313209472f53706313021db6e4b',
  artifact_id: 15787806654,
  archive_sha256: 'f28185112b0a256b51f0c58e04d19940266f075557f4452f2d15f3fd77451b3f',
  prepare_job_id: 144709653256,
  workflow_blob_sha: '925cd1214cde5e723590958947a65fa3b01c7701',
});
const BINDING_KEYS = ['plan_id', 'plan_scope', 'scope_base_sha', 'source_commit'];
const FILE_STATES = new Set(['added', 'removed', 'modified', 'renamed', 'copied', 'changed', 'unchanged']);
const READ_RETRY = { maxRetries: 2, initialDelay: 250, maxDelay: 1000 };
const sameBinding = binding => BINDING_KEYS.every(key => binding?.[key] === SHIPMENT[key]);
const ensure = (valid, reason) => { if (!valid) throw new Error(reason); };
const sha = value => typeof value === 'string' && /^[a-f0-9]{40}$/.test(value);

function gitBlob(bytes) {
  return createHash('sha1').update(`blob ${bytes.length}\0`).update(bytes).digest('hex');
}

async function readProducer(withRetry) {
  const { data: run } = await withRetry(client => client.rest.actions.getWorkflowRun({
    owner: 'stranske', repo: 'Workflows', run_id: SHIPMENT.run_id,
    request: { timeout: 15000, retries: 0 },
  }), READ_RETRY);
  ensure(run?.id === SHIPMENT.run_id && run.run_attempt === NATIVE.run_attempt
    && run.head_sha === NATIVE.head_sha && run.path === PRODUCER
    && run.event === 'workflow_dispatch' && run.head_branch === 'main'
    && run.status === 'completed' && run.conclusion === 'success'
    && Number.isFinite(Date.parse(run.updated_at)), 'lms_guard_shipment_producer_unverified');
  return run;
}

function comparablePath(value) {
  return typeof value === 'string' && !/[\\\x00-\x1f]/.test(value)
    && value.split('/').every(part => part && part !== '.' && part !== '..');
}

async function verifyPeerMove({ repo, from, to }, managed, withRetry) {
  ensure(sha(from) && sha(to), `lms_guard_shipment_peer_head_invalid:${repo}`);
  const [owner, name] = repo.split('/');
  const request = { timeout: 15000, retries: 0 };
  const { data: comparison } = await withRetry(client => client.rest.repos.compareCommitsWithBasehead({
    owner, repo: name, basehead: `${from}...${to}`, page: 1, per_page: 100, request,
  }), READ_RETRY);
  const commits = comparison?.commits;
  const files = comparison?.files;
  ensure(comparison?.base_commit?.sha === from && comparison.behind_by === 0
    && Number.isSafeInteger(comparison.total_commits) && comparison.total_commits > 0
    && comparison.total_commits === comparison.ahead_by && Array.isArray(commits)
    && commits.length === comparison.total_commits && commits.length <= 100
    && commits.at(-1)?.sha === to && commits.every(commit => sha(commit?.sha))
    && new Set(commits.map(commit => commit.sha)).size === commits.length
    && Array.isArray(files) && files.every(file => comparablePath(file?.filename) && FILE_STATES.has(file.status)
      && (file.previous_filename === undefined ? file.status !== 'renamed' && file.status !== 'copied'
        : comparablePath(file.previous_filename)))
    && new Set(files.map(file => file.filename)).size === files.length,
  `lms_guard_shipment_peer_compare_incomplete:${repo}`);
  const carry = noChangeCarriesToHead({ comparison, managed, fromSha: from, toSha: to });
  ensure(carry.ok, `lms_guard_shipment_peer_carry_refused:${repo}:${carry.reason}`);
  const { data: ref } = await withRetry(client => client.rest.git.getRef({
    owner, repo: name, ref: 'heads/main', request,
  }), READ_RETRY);
  ensure(ref?.ref === MAIN && ref.object?.sha === to, `lms_guard_shipment_peer_head_changed:${repo}`);
}

async function verifyLiveProjection(original, current, plan, withRetry, installedHead) {
  const currentRows = new Map(current.rows.map(row => [row.repo, row]));
  const moved = [];
  const rows = original.rows.map(row => {
    const live = currentRows.get(row.repo);
    if (installedHead && row.repo === SHIPMENT.receiver) {
      return { ...row, head: installedHead, changed_paths: [] };
    }
    if (!live || row.head === live.head || row.repo === SHIPMENT.receiver
      || SHIPMENT.canaries.includes(row.repo) || row.changed_paths.length || live.changed_paths.length) {
      return row;
    }
    moved.push({ repo: row.repo, from: row.head, to: live.head });
    return { ...row, head: live.head };
  });
  ensure(qualification.orderedJson({ ...original, rows }) === qualification.orderedJson(current),
    'lms_guard_shipment_live_projection_changed');
  const managed = { paths: plan.entries.map(entry => entry.target), directories: [] };
  await Promise.all(moved.map(move => verifyPeerMove(move, managed, withRetry)));
}

function buildPeerEvidence(projection) {
  const peers = projection.rows.filter(row => row.repo !== SHIPMENT.receiver);
  const identity = Object.fromEntries(BINDING_KEYS.map(key => [key, SHIPMENT[key]]));
  const results = peers.map(({ repo, head }) => ({
    ...identity, repo, consumer_head_sha: head, status: 'no_changes',
  }));
  const input = {
    results, planId: SHIPMENT.plan_id, planScope: SHIPMENT.plan_scope,
    scopeBaseSha: SHIPMENT.scope_base_sha, sourceCommit: SHIPMENT.source_commit,
  };
  const canary = buildNoChangeCanaryEvidence({ ...input, expectedCanaries: SHIPMENT.canaries });
  const delivery = buildNoChangeEvidence({ ...input, expectedRepositories: peers.map(row => row.repo) });
  ensure(canary.ok && canary.evidence.results.length === SHIPMENT.canaries.length
    && delivery.ok && delivery.evidence.results.length === 15, 'lms_guard_shipment_evidence_incomplete');
  return {
    canaryEvidence: canary.evidence,
    peerEvidence: mergeCampaignNoChangeEvidence(canary.evidence.results, delivery.evidence),
  };
}

async function qualifyShipment({ github, core, context, registry, canaries, binding, campaign = false }) {
  ensure(WORKFLOW_REFS.has(process.env.GITHUB_WORKFLOW_REF) && context?.ref === MAIN
    && context.eventName === 'workflow_dispatch'
    && `${context.repo?.owner}/${context.repo?.repo}` === REPOSITORY
    && context.payload?.repository?.default_branch === 'main', 'lms_guard_shipment_untrusted_workflow');
  ensure(sameBinding(binding) && isDeepStrictEqual(canaries, SHIPMENT.canaries)
    && Array.isArray(registry) && registry.length === 16, 'lms_guard_shipment_binding_mismatch');
  const { withRetry } = await createTokenAwareRetry({
    github, core, env: {}, tokenRegistry: { isInitialized: () => false }, task: 'lms-guard-shipment-read',
  });
  const run = await readProducer(withRetry);
  const receipt = await receiptReader.readNoImpactPreview({
    withRetry, context, run, candidates: canaries, defaultBranch: 'main',
  });
  const { proof, plan, full, scope } = receipt;
  ensure(receipt.state === 'preview_verified' && sameBinding(receipt)
    && proof?.run_id === SHIPMENT.run_id
    && Object.entries(NATIVE).every(([key, value]) => proof[key] === value),
  'lms_guard_shipment_receipt_unverified');

  const original = proof.projection;
  const receiver = original.rows.find(row => row.repo === SHIPMENT.receiver);
  ensure(original.receiver === SHIPMENT.receiver && original.target === GUARD
    && original.target_source === SOURCE_GUARD
    && receiver?.head === SHIPMENT.receiver_base && isDeepStrictEqual(receiver.changed_paths, [GUARD])
    && isDeepStrictEqual([...registry].sort(), original.rows.map(row => row.repo).sort()),
  'lms_guard_shipment_scope_mismatch');

  // The trusted workflow's existing client reads canary metadata. Git remains
  // credential-free and source Actions/archive reads keep their existing reader.
  let installedHead = null;
  const projection = await qualification.qualifySourceDelta({
    github, core, plan, full, scope, registry, canaries, receivers: [SHIPMENT.receiver], authenticatedMetadata: true,
    allowInstalledReceiver: campaign,
    withGit: (repositories, qualify) => publicGit.withPublicGit(repositories, async reads => {
      const current = await qualify(reads);
      const live = current?.rows?.find(row => row.repo === SHIPMENT.receiver);
      if (campaign && live && !live.changed_paths.length) {
        ensure(sha(live.head) && live.head !== SHIPMENT.receiver_base
          && gitBlob(await reads.readBytes(SHIPMENT.receiver, live.head, GUARD)) === SHIPMENT.receiver_blob,
        'lms_guard_shipment_installed_blob_mismatch');
        installedHead = live.head;
      }
      const [candidate, installed] = await Promise.all([
        reads.readBytes(REPOSITORY, SHIPMENT.source_commit, SOURCE_GUARD),
        reads.readBytes(SHIPMENT.receiver, SHIPMENT.receiver_base, GUARD),
      ]);
      ensure(gitBlob(candidate) === SHIPMENT.receiver_blob && gitBlob(installed) === INSTALLED_GUARD,
        'lms_guard_shipment_guard_blob_mismatch');
      return current;
    }),
  });
  await verifyLiveProjection(original, projection, plan, withRetry, installedHead);
  const finalRun = await readProducer(withRetry);
  ensure(finalRun.updated_at === run.updated_at, 'lms_guard_shipment_producer_changed');

  return { projection, installedHead, ...buildPeerEvidence(projection) };
}

module.exports = { SHIPMENT, qualifyShipment };
