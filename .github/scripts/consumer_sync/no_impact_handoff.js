'use strict';

const { setTimeout: sleep } = require('node:timers/promises');
const { createHash } = require('node:crypto');
const { readFileSync, writeFileSync } = require('node:fs');
const { join } = require('node:path');
const { isDeepStrictEqual } = require('node:util');
const { readRetainedArchive } = require('../verifier_pending_execution');
const { createTokenAwareRetry } = require('../github-api-with-retry');
const { parseDeliveryRecord } = require('../sync_pr_lease_contract');
const { readNoImpactPreview } = require('./maint68_scoped_receipt');
const { createPublicReader, orderedJson, qualifyPublicCanary, qualifySourceDelta, readCandidateOwner } =
  require('./no_impact_qualification');
const { withPublicGit } = require('./no_impact_git');
const { buildNoChangeCanaryEvidence, buildNoChangeEvidence } = require('./sync_run_contract');

const [RECEIVER] = require('../../../config/consumer_sync_no_impact.json').receivers;
const CANARIES = require('../../../config/consumer_sync_canaries.json').canaries.map(row => row.repo);
const CALLER = '.github/workflows/maint-68-verified-no-impact-handoff.yml';
const WRITER = '.github/workflows/maint-68-sync-consumer-repos.yml';
const FINAL = '.github/workflows/maint-71-merge-sync-prs.yml';
const { MARKER, classifyNativeDelivery } = require('./native_delivery_ownership');
const REF = 'refs/heads/sync/workflows-delivery';
const REQUIRED_WORKFLOWS = new Map([
  [CALLER, 'e6e0226bc0f8bfc69b399254df275c648ff96c05d0dbc94ae8da0605bcfadbb3'],
  [WRITER, '3db082dc48cbe67c4b970bf5d64742ee6ad61b81ddc6351d16e94ebb648b1349'],
]);
const sha = value => typeof value === 'string' && /^[a-f0-9]{40}$/.test(value);
const hash = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const need = (valid, reason) => { if (!valid) throw new Error(reason); };

function parseLocator(raw) {
  const match = String(raw || '').match(/^([1-9][0-9]*) (sha256:[a-f0-9]{64})$/);
  const runId = Number(match?.[1]);
  need(Number.isSafeInteger(runId), 'native_no_impact_bad_locator');
  return { runId, planId: match[2] };
}

function successfulRunIdentity(run) {
  need(Number.isSafeInteger(run?.id) && run.id > 0
    && Number.isSafeInteger(run.run_attempt) && run.run_attempt > 0
    && sha(run.head_sha) && typeof run.path === 'string' && typeof run.head_branch === 'string'
    && Number.isSafeInteger(run.repository?.id) && run.head_repository?.id === run.repository.id
    && run.status === 'completed' && run.conclusion === 'success' && Number.isFinite(Date.parse(run.updated_at)),
  'native_no_impact_attempt_changed');
  return { id: run.id, attempt: run.run_attempt, head: run.head_sha, path: run.path, branch: run.head_branch,
    repository: run.repository.id, updatedAt: run.updated_at };
}

function assertCurrentRun(expected, run) {
  need(isDeepStrictEqual(expected, successfulRunIdentity(run)), 'native_no_impact_attempt_changed');
}

function sharedPublicReadBudget(path, maximum = 60) {
  return () => {
    let count = 0;
    try { count = Number(readFileSync(path, 'utf8')); }
    catch (error) { if (error.code !== 'ENOENT') throw error; }
    need(Number.isInteger(count) && count >= 0 && count < maximum, 'native_no_impact_public_read_budget_exhausted');
    writeFileSync(path, String(count + 1), { mode: 0o600 });
  };
}

function exactBinding(receipt) {
  return Object.fromEntries(['plan_id', 'plan_scope', 'scope_base_sha', 'source_commit']
    .map(key => [key, receipt[key]]));
}

function matchesBinding(left, right) {
  return left && right && Object.entries(exactBinding(left)).every(([key, value]) => value && right[key] === value);
}

function roster() {
  const block = readFileSync(WRITER, 'utf8').match(/^  REGISTERED_CONSUMER_REPOS: \|\n((?:    [^\n]+\n)+)/m);
  need(block, 'native_no_impact_registry_missing');
  return block[1].trim().split(/\s+/);
}

function retryClient(github, core) {
  return createTokenAwareRetry({ github, core, env: {}, tokenRegistry: { isInitialized: () => false },
    task: 'native-no-impact-handoff' });
}

function currentDefaultCaller(context, workflow, workflowRef = process.env.GITHUB_WORKFLOW_REF) {
  const ref = 'refs/heads/' + context.payload.repository?.default_branch;
  return context.eventName === 'workflow_dispatch' && context.ref === ref
    && context.repo.owner === 'stranske' && context.repo.repo === 'Workflows'
    && workflowRef === 'stranske/Workflows/' + workflow + '@' + ref;
}

async function inspectReceiverSlot({ get, getRef, receiverHead }) {
  const filter = { head: 'stranske:sync/workflows-delivery', per_page: 100, page: 1 };
  const open = await get(RECEIVER, 'pulls', { ...filter, state: 'open' });
  need(Array.isArray(open) && open.length === 0, 'native_no_impact_receiver_occupied');
  const oldRef = await getRef();
  if (oldRef === null) return 'absent';
  need(sha(oldRef), 'native_no_impact_receiver_ref_unknown');
  const closed = await get(RECEIVER, 'pulls', { ...filter, state: 'closed' });
  const matches = Array.isArray(closed) && closed.filter(pr => pr.head?.sha === oldRef
    && pr.head?.repo?.full_name === RECEIVER && pr.base?.repo?.full_name === RECEIVER
    && pr.head.ref === 'sync/workflows-delivery' && pr.base.ref === 'main'
    && pr.state === 'closed' && pr.merged_at && sha(pr.merge_commit_sha));
  need(matches?.length === 1, 'native_no_impact_receiver_predecessor_not_merged');
  const merged = matches[0].merge_commit_sha;
  if (merged !== receiverHead) {
    const ancestry = await get(RECEIVER, 'compare/' + merged + '...' + receiverHead);
    need(ancestry?.status === 'ahead' && ancestry.merge_base_commit?.sha === merged,
      'native_no_impact_receiver_predecessor_unreachable');
  }
  need(await getRef() === oldRef, 'native_no_impact_receiver_ref_changed');
  return oldRef;
}

async function independentQualification({ github, core, context, locator, registered = roster() }) {
  const { runId, planId } = parseLocator(locator);
  const { withRetry } = await retryClient(github, core);
  const { data: run } = await withRetry(client => client.rest.actions.getWorkflowRun({
    ...context.repo, run_id: runId,
  }));
  const receipt = await readNoImpactPreview({
    withRetry, context, run, candidates: CANARIES, defaultBranch: context.payload.repository.default_branch,
  });
  need(receipt.state === 'preview_verified' && receipt.plan_id === planId && receipt.proof.projection.receiver === RECEIVER,
    'native_no_impact_plan_receipt_unverified');
  const attempts = {};
  const projection = await qualifySourceDelta({
    github, core, plan: receipt.plan, full: receipt.full, scope: receipt.scope,
    registry: registered, canaries: CANARIES, receivers: [RECEIVER],
    observeGateAttempt: (repo, run, attempt) => { (attempts[repo] ||= {})[run] = attempt; },
  });
  need(orderedJson(projection) === orderedJson(receipt.proof.projection), 'native_no_impact_live_evidence_changed');
  const binding = exactBinding(receipt);
  const fields = { planId, planScope: binding.plan_scope,
    scopeBaseSha: binding.scope_base_sha, sourceCommit: binding.source_commit };
  const row = ({ repo, head }) => ({ ...binding, repo, status: 'no_changes', consumer_head_sha: head });
  const baseline = buildNoChangeCanaryEvidence({ ...fields,
    results: projection.rows.filter(item => CANARIES.includes(item.repo)).map(row), expectedCanaries: CANARIES });
  const others = registered.filter(repo => repo !== RECEIVER && !CANARIES.includes(repo));
  const prior = buildNoChangeEvidence({ ...fields,
    results: projection.rows.filter(item => others.includes(item.repo)).map(row), expectedRepositories: others });
  need(baseline.ok && prior.ok, 'native_no_impact_cannot_construct_normal_evidence');
  return { binding, baseline: baseline.evidence, prior: prior.evidence, projection, attempts,
    sourceRun: successfulRunIdentity(run),
    receiverBase: projection.rows.find(item => item.repo === RECEIVER).head, archive: receipt.proof.archive_sha256,
    dependencies: receipt.scope.dependency_targets };
}

async function verifySignedStage(get) {
  const open = await get(RECEIVER, 'pulls', { state: 'open', head: 'stranske:sync/workflows-delivery', per_page: 100, page: 1 });
  const [pr] = Array.isArray(open) ? open : [];
  const head = pr?.head?.sha, base = pr?.base?.sha;
  need(open?.length === 1 && Number.isSafeInteger(pr?.number) && pr.body?.includes(MARKER)
    && pr.state === 'open' && pr.head.ref === 'sync/workflows-delivery' && pr.base.ref === 'main'
    && pr.head.repo?.full_name === RECEIVER && pr.base.repo?.full_name === RECEIVER && sha(head) && sha(base),
  'native_no_impact_signed_receiver_missing');
  const [commit, files, ref] = await Promise.all([
    get(RECEIVER, 'commits/' + head), get(RECEIVER, 'pulls/' + pr.number + '/files', { per_page: 100, page: 1 }),
    get(RECEIVER, 'git/ref/heads/sync%2Fworkflows-delivery'),
  ]);
  const message = commit?.commit?.message || '';
  const trailer = name => {
    const entries = message.split('\n').filter(line => line.startsWith(name + ': '));
    return entries.length === 1 ? entries[0].slice(name.length + 2) : '';
  };
  const binding = { plan_id: trailer('Consumer-sync plan ID'), source_commit: trailer('Source commit'),
    plan_scope: trailer('Plan scope'), scope_base_sha: trailer('Scope base SHA') };
  const runId = Number(trailer('Native no-impact producer run'));
  const attempt = Number(trailer('Native no-impact producer attempt'));
  const sourceRun = Number(trailer('Native no-impact source receipt run'));
  const archive = trailer('Native no-impact archive SHA256');
  const admission = trailer('Native no-impact ownership policy SHA256');
  const record = parseDeliveryRecord(pr.body);
  need(ref?.ref === REF && ref.object?.sha === head && classifyNativeDelivery({ head, body: pr.body, commit }) === 'native'
    && commit.parents?.length === 1 && commit.parents[0].sha === base
    && record?.head_observed_sha === head && record.desired_tree_hash === commit.commit.tree?.sha
    && record.plan_id === binding.plan_id && record.source_commit === binding.source_commit && [runId, attempt, sourceRun].every(id => Number.isSafeInteger(id) && id > 0)
    && hash(archive) && hash(admission) && Array.isArray(files) && files.length === 1
    && files[0]?.status === 'modified' && sha(files[0]?.sha), 'native_no_impact_bad_signed_receiver');
  return { runId, attempt, sourceRun, archive, admission, base, head, pr: pr.number,
    target: files[0].filename, blob: files[0].sha, binding };
}

async function verifyWriterRun({ withRetry, context, stage }) {
  const { runId, attempt } = stage;
  const lookup = () => withRetry(client => client.rest.actions.getWorkflowRun({ ...context.repo, run_id: runId }));
  let run;
  for (let poll = 0; poll < 6; poll++) {
    ({ data: run } = await lookup());
    const [ref] = run?.referenced_workflows || [];
    const defaultBranch = context.payload.repository.default_branch;
    need(run?.id === runId && run.run_attempt === attempt && run.path === CALLER && run.event === 'workflow_dispatch'
      && run.head_branch === defaultBranch && run.repository?.id === context.payload.repository.id
      && run.head_repository?.id === run.repository.id && run.referenced_workflows?.length === 1
      && sha(run.head_sha) && ref?.sha === run.head_sha && ref.ref === 'refs/heads/' + defaultBranch
      && ref.path === 'stranske/Workflows/' + WRITER + '@' + run.head_sha, 'native_no_impact_writer_identity');
    if (run.status === 'completed') break;
    need(run.status === 'in_progress' && poll < 5, 'native_no_impact_writer_not_successful');
    await sleep(3000);
  }
  need(run.status === 'completed' && run.conclusion === 'success', 'native_no_impact_writer_not_successful');
  const { data: jobs } = await withRetry(client => client.rest.actions.listJobsForWorkflowRunAttempt({
    ...context.repo, run_id: runId, attempt_number: attempt, per_page: 100,
  }));
  const executed = name => jobs?.jobs?.filter(row => row.name.endsWith(name) && row.run_id === runId
    && row.run_attempt === attempt && row.head_sha === run.head_sha && row.conclusion === 'success');
  const stageJobs = executed('/ Sync ' + RECEIVER);
  const steps = stageJobs?.[0]?.steps?.filter(row => row.name === 'Create sync PR');
  need(jobs?.total_count === jobs?.jobs?.length && executed('qualify')?.length === 1
    && executed('/ verify-native-no-impact')?.length === 1 && stageJobs?.length === 1
    && steps?.length === 1 && steps[0].status === 'completed' && steps[0].conclusion === 'success',
  'native_no_impact_writer_step_not_executed');
  const reviewedSources = require('../../../config/consumer_sync_no_impact_writer_sources.json');
  need(REQUIRED_WORKFLOWS.size === 2 && Object.keys(reviewedSources).length === 6, 'native_no_impact_unreviewed_writer');
  for (const [path, expected] of [...REQUIRED_WORKFLOWS, ...Object.entries(reviewedSources)]) {
    const { data } = await withRetry(client => client.rest.repos.getContent({ ...context.repo, path, ref: run.head_sha }));
    need(data?.encoding === 'base64' && createHash('sha256').update(Buffer.from(data.content, 'base64')).digest('hex') === expected,
      'native_no_impact_unreviewed_writer');
  }
  const identity = successfulRunIdentity(run);
  await verifyWriterArtifact({ withRetry, context, stage, run, job: stageJobs[0] });
  const { data: latest } = await lookup();
  assertCurrentRun(identity, latest);
  return identity;
}

async function verifyWriterArtifact({ withRetry, context, stage, run, job }) {
  const name = 'consumer-sync-result-' + RECEIVER.replace(/[^a-zA-Z0-9_.-]/g, '-');
  const uploads = job?.steps?.filter(row => row.name === 'Upload sync result artifact');
  need(uploads?.length === 1 && uploads[0].status === 'completed' && uploads[0].conclusion === 'success',
    'native_no_impact_writer_artifact_not_uploaded');
  const read = async (method, args) => (await withRetry(client => client.rest.actions[method]({ ...context.repo, ...args }))).data;
  const inventory = await read('listWorkflowRunArtifacts', { run_id: stage.runId, name, per_page: 100 });
  const [listed] = inventory?.artifacts || [];
  need(inventory?.total_count === 1 && inventory.artifacts?.length === 1
    && listed.name === name && Number.isSafeInteger(listed.id), 'native_no_impact_writer_artifact_missing');
  const artifact = await read('getArtifact', { artifact_id: listed.id });
  const published = Date.parse(artifact.created_at);
  need(artifact.name === name && artifact.id === listed.id && artifact.expired === false
    && artifact.workflow_run?.id === stage.runId && artifact.workflow_run.head_sha === run.head_sha
    && artifact.workflow_run.repository_id === run.repository.id && artifact.workflow_run.head_repository_id === run.repository.id
    && artifact.size_in_bytes > 0 && artifact.size_in_bytes < 64 * 1024 && Number.isFinite(published)
    && published >= Date.parse(uploads[0].started_at) && published <= Date.parse(uploads[0].completed_at) + 1000,
  'native_no_impact_writer_artifact_identity');
  const zip = Buffer.from(await read('downloadArtifact', { artifact_id: artifact.id, archive_format: 'zip' }));
  need(zip.length === artifact.size_in_bytes
    && artifact.digest === 'sha256:' + createHash('sha256').update(zip).digest('hex'),
  'native_no_impact_writer_artifact_digest');
  const files = readRetainedArchive(zip, { maxEntries: 1, maxBytes: 64 * 1024 });
  const raw = files.get(RECEIVER.replace(/[^a-zA-Z0-9_.-]/g, '-') + '.json');
  const result = JSON.parse(raw.toString('utf8'));
  need(files.size === 1 && result.repo === RECEIVER && result.pr === stage.pr
    && result.native_signed_head === stage.head && result.consumer_head_sha === stage.base
    && result.status === 'created_pr' && result.sync_phase === 'promote'
    && result.expected_branch === 'sync/workflows-delivery' && matchesBinding(stage.binding, result),
  'native_no_impact_writer_result_mismatch');
}

async function verifyFinalRun({ github, context, core, locator, handoff, evidence }) {
  const registered = roster();
  const stage = await withPublicGit(registered, async ({ readRef }) => verifySignedStage(
    await createPublicReader({ github, core, readRef, registry: new Set(registered) })));
  need(matchesBinding(stage.binding, handoff), 'native_no_impact_campaign_wrong_plan');
  const verified = await independentQualification({ github, context, core,
    locator: stage.sourceRun + ' ' + stage.binding.plan_id, registered });
  const current = [...verified.baseline.results, ...verified.prior.results];
  need(isDeepStrictEqual([...evidence.results].sort(byRepo), current.sort(byRepo))
    && (!locator || locator === stage.sourceRun + ' ' + stage.binding.plan_id)
    && stage.base === verified.receiverBase && stage.archive === verified.archive
    && stage.admission === verified.projection.ownership_policy_sha256
    && stage.target === verified.projection.target, 'native_no_impact_campaign_evidence_mismatch');
  const { withRetry } = await retryClient(github, core);
  const { data: blob } = await withRetry(client => client.rest.repos.getContent({
    ...context.repo, path: verified.projection.target_source, ref: stage.binding.source_commit,
  }));
  const bytes = Buffer.from(blob?.content || '', 'base64');
  need(blob?.encoding === 'base64' && blob?.type === 'file' && blob.sha === stage.blob
    && createHash('sha1').update(`blob ${bytes.length}\0`).update(bytes).digest('hex') === stage.blob
    && 'sha256:' + createHash('sha256').update(bytes).digest('hex') === verified.projection.content_sha256,
  'native_no_impact_signed_blob_mismatch');
  const writerRun = await verifyWriterRun({ withRetry, context, stage });
  return { verified, stage, registered, writerRun };
}

async function qualifyForStage({ github, core, context, locator }) {
  need(currentDefaultCaller(context, CALLER), 'native_no_impact_default_branch_caller');
  const registered = roster();
  const verified = await independentQualification({ github, core, context, locator, registered });
  const previousRef = await withPublicGit(registered, async ({ readRef }) => {
    const get = await createPublicReader({ github, core, readRef, registry: new Set(registered) });
    return inspectReceiverSlot({ get, receiverHead: verified.receiverBase, getRef: async () => {
      try { return await readRef(RECEIVER, REF); }
      catch (error) { if (error.code === 2) return null; throw error; }
    } });
  });
  return { ...verified, previousRef };
}

function stageInputs(proof) {
  return { ...proof.binding, receiver: proof.projection.receiver,
    archive: proof.archive, admission: proof.projection.ownership_policy_sha256, attempts: proof.attempts,
    source_run: proof.sourceRun,
    target: proof.projection.target, source_path: proof.projection.target_source,
    receiver_base: proof.receiverBase, previous_ref: proof.previousRef,
    canary_evidence: orderedJson(proof.baseline), prior_evidence: orderedJson(proof.prior),
  };
}

async function recheckCampaignAcceptance({ github, core, guard, authorization }) {
  const { stage, projection, binding, registered } = guard;
  if (authorization) {
    const target = authorization.rows?.filter(row => Number(row.pr) > 0);
    need(authorization.authorized === true && authorization.plan_id === binding.plan_id
      && authorization.source_commit === binding.source_commit
      && authorization.rows?.length === registered.length && target?.length === 1
      && target[0].repository === RECEIVER && target[0].pr === stage.pr && target[0].head_sha === stage.head
      && registered.every(repo => authorization.rows.filter(row => row.repository === repo
        && (repo === RECEIVER || row.no_change === true)).length === 1),
    'native_no_impact_campaign_authorization_changed');
  }
  return withPublicGit(registered, async ({ readRef, readHead }) => {
    const { GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT, RUNNER_TEMP } = process.env;
    need(/^[1-9][0-9]*$/.test(GITHUB_RUN_ID || '') && /^[1-9][0-9]*$/.test(GITHUB_RUN_ATTEMPT || '') && RUNNER_TEMP,
      'native_no_impact_write_budget_identity_missing');
    // The prepare and commit steps share a runner and unauthenticated window.
    const charge = sharedPublicReadBudget(join(RUNNER_TEMP, `no-impact-writes-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}`));
    const get = await createPublicReader({ github, core, readRef, charge,
      registry: new Set([...registered, 'stranske/Workflows']) });
    const checkRuns = async () => {
      const observed = stage ? [guard.sourceRun, guard.writerRun] : [guard.sourceRun];
      for (const identity of observed) {
        need(Number.isSafeInteger(identity?.id) && identity.id > 0, 'native_no_impact_attempt_changed');
        assertCurrentRun(identity, await get('stranske/Workflows', 'actions/runs/' + identity.id));
      }
    };
    const dependencies = new Set(guard.dependencies);
    for (const { repository, head, policy } of projection.policies) {
      const owner = projection.owners.find(item => item.repository === repository)?.owner;
      const observed = await readCandidateOwner(get, repository, dependencies, owner);
      need(isDeepStrictEqual(owner, observed), 'native_no_impact_owner_changed:' + repository);
      need(await qualifyPublicCanary({ get, repository, branch: 'main', ref: head,
        // The original publication's exact check/status ID and job were
        // already authenticated on this attempt. Re-read the effective rule
        // union and live results, and require the same native attempt.
        priorPolicy: policy, priorAttempts: guard.attempts[repository],
        observePolicy: actual => need(isDeepStrictEqual(policy, actual), 'native_no_impact_policy_changed:' + repository),
      }), 'native_no_impact_required_checks_not_ready:' + repository);
    }
    for (const row of projection.rows) {
      need(await readHead(row.repo) === row.head, 'native_no_impact_peer_changed:' + row.repo);
    }
    if (!stage) {
      const previous = await inspectReceiverSlot({ get, receiverHead: guard.receiver_base, getRef: async () => {
        try { return await readRef(RECEIVER, REF); }
        catch (error) { if (error.code === 2) return null; throw error; }
      } });
      need(previous === guard.previous_ref, 'native_no_impact_receiver_ref_changed');
      await checkRuns();
      return;
    }
    const open = await get(RECEIVER, 'pulls', { state: 'open', head: 'stranske:sync/workflows-delivery', per_page: 100, page: 1 });
    const [pr] = Array.isArray(open) ? open : [];
    need(open?.length === 1 && pr?.number === stage.pr && pr.state === 'open' && pr.body?.includes(MARKER)
      && pr.head?.sha === stage.head && pr.base?.sha === stage.base
      && pr.head?.repo?.full_name === RECEIVER && pr.base?.repo?.full_name === RECEIVER
      && pr.head.ref === 'sync/workflows-delivery' && pr.base.ref === 'main'
      && await readRef(RECEIVER, REF) === stage.head, 'native_no_impact_receiver_head_changed');
    await checkRuns();
  });
}

async function runCampaign({ github, context, core }) {
  const env = process.env;
  need(currentDefaultCaller(context, FINAL) && env.NO_IMPACT_ACTIVE_LANE === 'campaign'
    && env.NO_IMPACT_REPOS === roster().join(',') && env.NO_IMPACT_AUTO_MERGE === 'true'
    && env.NO_IMPACT_DRY_RUN === 'false' && env.NO_IMPACT_CLEANUP === 'false',
  'native_no_impact_campaign_wrong_lane');
  const evidence = JSON.parse(env.NO_IMPACT_CAMPAIGN_EVIDENCE || '{}');
  const handoff = JSON.parse(env.NO_IMPACT_CAMPAIGN_HANDOFF || '{}');
  const { verified, stage, registered, writerRun } = await verifyFinalRun({ github, context, core, handoff, evidence });
  const guard = { stage, projection: verified.projection, binding: verified.binding, registered,
    dependencies: verified.dependencies, attempts: verified.attempts, sourceRun: verified.sourceRun, writerRun };
  core.setOutput('guard', JSON.stringify(guard));
  core.setOutput('signed_head', stage.head);
  core.setOutput('signed_pr', String(stage.pr));
  core.setOutput('signed_base', stage.base);
  core.setOutput('peer_rows', JSON.stringify(evidence.results.map(row => ({
    owner: row.repo.split('/')[0], repo: row.repo.split('/')[1], status: 'campaign_no_change_verified',
    observed_head_sha: row.head_sha, plan_id: stage.binding.plan_id, source_commit: stage.binding.source_commit,
  }))));
}

const byRepo = (left, right) => left.repo.localeCompare(right.repo);

module.exports = { MARKER, RECEIVER, REF, CALLER, FINAL, roster, retryClient,
  currentDefaultCaller, parseLocator, exactBinding, matchesBinding, inspectReceiverSlot,
  independentQualification, successfulRunIdentity, assertCurrentRun, sharedPublicReadBudget, verifySignedStage, verifyWriterRun, verifyWriterArtifact, verifyFinalRun, qualifyForStage, stageInputs, recheckCampaignAcceptance, runCampaign };
