'use strict';

const nativeReceipts = require('./maint68_scoped_receipt');
const { execFile, execFileSync } = require('node:child_process');
const { tmpdir } = require('node:os');
const { createHash } = require('node:crypto');
const { setTimeout: sleep } = require('node:timers/promises');
const { isDeepStrictEqual, promisify } = require('node:util');
const { createTokenAwareRetry } = require('../github-api-with-retry');
const { parseDeliveryRecord, mergeEligibility } = require('../sync_pr_lease_contract');
const { validateCanaryEvidence } = require('./sync_pr_merge_contract');
const { buildNoChangeCanaryEvidence, buildNoChangeEvidence } = require('./sync_run_contract');

const RECEIVER = 'stranske/learning-management-system';
const TARGET = '.github/workflows/pr-46-dependency-repair-contract.yml';
const TEMPLATE = `templates/consumer-repo/${TARGET}`;
const BINDING = { plan_id: 'sha256:85d52756110e5b601217807165f26daad2dcf0f8f9d50a6df6c84e184882a2f1',
  plan_scope: 'source-delta', scope_base_sha: '70859ce7b5706fa8dbcabda77dfecb18a0d89e38',
  source_commit: 'a38a0cadea7801fd9aec74e76268f8b0140ed208' };
const GUIDE_PLAN = 'sha256:72755a4b60b6fbe6a663e2a7dd887b436cda8e286cb2b7c98bb5661a17cd05e3';
const GUIDE_SOURCE = '00d1deb809d964c7673922101a2e1163feb301c9';
const GUIDE_PATH = 'docs/contracts/tracked-variable-v1.md';
const GUIDE_BLOB = 'caf4ad39a18dac63b5ffe1445289d3339ef92b83';
const PREVIEW_WORKFLOW = '.github/workflows/maint-68-lms-pr46-handoff.yml';
const WRITER_WORKFLOW = '.github/workflows/maint-68-sync-consumer-repos.yml';
const REVIEWED_WORKFLOWS = new Map([
  [PREVIEW_WORKFLOW, '973dff6fb505d2dc133b9ac6426aeefad26047005ec5cb0141b6736c82fdc56b'],
  [WRITER_WORKFLOW, '9622c71290b80370968893954439172fab696122e332b89af3befe9e43f78de7'],
]);

const sha = value => typeof value === 'string' && /^[a-f0-9]{40}$/.test(value);
const sameRoster = (left, right) => Array.isArray(left) && Array.isArray(right)
  && new Set(left).size === left.length && new Set(right).size === right.length
  && JSON.stringify([...left].sort()) === JSON.stringify([...right].sort());

async function readPublicGitRef(repository, ref = 'HEAD') {
  if (!/^stranske\/[a-zA-Z0-9][a-zA-Z0-9_.-]*$/.test(repository)
      || !['HEAD', 'refs/heads/sync/workflows-candidate', 'refs/heads/sync/workflows-delivery'].includes(ref)) {
    throw new Error('pr46_native_public_git_target_unverified');
  }
  const { stdout } = await promisify(execFile)('git', ['-c', 'credential.helper=',
    '-c', 'http.followRedirects=false', 'ls-remote', '--exit-code', '--symref',
    `https://github.com/${repository}.git`, ref], {
    cwd: tmpdir(), timeout: 15000, encoding: 'utf8',
    env: { PATH: process.env.PATH, GIT_CONFIG_NOSYSTEM: '1', GIT_CONFIG_GLOBAL: '/dev/null',
      GIT_TERMINAL_PROMPT: '0', GIT_CONFIG_COUNT: '0', GIT_CEILING_DIRECTORIES: tmpdir(), LC_ALL: 'C' },
  });
  const matches = stdout.trim().split('\n').map(line => line.split('\t'))
    .filter(([object, name]) => sha(object) && name === ref);
  if (matches.length !== 1) throw new Error(`pr46_native_public_git_ref_unknown:${repository}:${ref}`);
  return matches[0][0];
}

async function createPublicReader({ github, core, readRef = readPublicGitRef }) {
  // Actions supplies the Octokit class. A fresh instance has no auth hook
  // configured with a token; rotation is deliberately disabled for public reads.
  const publicClient = new github.constructor({ retry: { enabled: false } });
  const { withRetry } = await createTokenAwareRetry({ github: publicClient, core, env: {},
    tokenRegistry: { isInitialized: () => false }, task: 'pr46-public-consumer-read' });
  return async (repository, resource, query = {}) => {
    if (resource === 'commits' && query.per_page === 1) return [{ sha: await readRef(repository) }];
    if (resource.startsWith('git/ref/heads/')) {
      const ref = `refs/${decodeURIComponent(resource.slice('git/ref/'.length))}`;
      return { ref, object: { sha: await readRef(repository, ref) } };
    }
    const [owner, repo] = repository.split('/');
    const route = 'GET /repos/{owner}/{repo}' + (resource ? `/${resource}` : '');
    try {
      const { data } = await withRetry(client => client.request(route, {
        ...query, owner, repo, headers: { 'X-GitHub-Api-Version': '2022-11-28' },
        request: { timeout: 15000, retries: 0, redirect: 'error' },
      }), { maxRetries: 0 });
      return data;
    } catch (error) {
      throw new Error(`native_no_impact_public_read_failed:${repository}/${resource}:HTTP${error.status || 'unknown'}`,
        { cause: error });
    }
  };
}

function requiredCheckPublishers(branchState, rules) {
  const legacy = branchState?.protection?.required_status_checks;
  if (typeof branchState?.protection?.enabled !== 'boolean' || !Array.isArray(legacy?.contexts)
      || !(legacy.checks === undefined && legacy.contexts.length === 0 || Array.isArray(legacy.checks))
      || !Array.isArray(rules)) {
    throw new Error('native_no_impact_required_policy_unknown');
  }
  const requirements = new Map();
  const add = (context, app) => {
    if (typeof context !== 'string' || context.trim() !== context || !context
        || !(app === null || app === -1 || Number.isSafeInteger(app) && app > 0)) {
      throw new Error('native_no_impact_required_publisher_unknown');
    }
    const publishers = requirements.get(context) || new Set();
    publishers.add(app === -1 ? null : app);
    requirements.set(context, publishers);
  };
  for (const row of legacy.checks || []) add(row?.context, row?.app_id);
  if (legacy.contexts.some(context => !requirements.has(context))) {
    throw new Error('native_no_impact_classic_publisher_unobserved');
  }
  for (const rule of rules) {
    if (typeof rule?.type !== 'string' || rule.type === 'workflows') {
      throw new Error('native_no_impact_required_workflow_policy_unsupported');
    }
    if (rule.type !== 'required_status_checks') continue;
    if (!Array.isArray(rule.parameters?.required_status_checks)) {
      throw new Error('native_no_impact_ruleset_checks_unknown');
    }
    for (const row of rule.parameters.required_status_checks) add(row?.context, row?.integration_id ?? null);
  }
  return requirements;
}

async function readCompleteInventory(get, repository, resource, field, ref, options = {}) {
  const rows = [];
  const seen = new Set();
  let expected;
  for (let page = 1; page <= 10; page++) {
    const result = await get(repository, resource, { ...options, per_page: 100, page });
    const batch = field ? result?.[field] : result;
    const count = field ? result?.total_count : null;
    if (page === 1) expected = count;
    if (!Array.isArray(batch) || (field && (!Number.isSafeInteger(count) || count !== expected
        || count < rows.length + batch.length))
        || (field === 'statuses' && result.sha !== ref)) break;
    if (field) {
      for (const row of batch) {
        if (!Number.isSafeInteger(row?.id) || seen.has(row.id)) {
          throw new Error(`native_no_impact_incomplete_inventory:${repository}/${resource}`);
        }
        seen.add(row.id);
      }
    }
    rows.push(...batch);
    if (field ? rows.length === count : batch.length < 100) return rows;
    if (!batch.length) break;
  }
  throw new Error(`native_no_impact_incomplete_inventory:${repository}/${resource}`);
}

async function qualifyPublicCanary({ get, repository, branch, ref, observedBranch, observePolicy }) {
  const branchPath = encodeURIComponent(branch);
  const readBranch = () => get(repository, `branches/${branchPath}`);
  const readRules = () => readCompleteInventory(get, repository, `rules/branches/${branchPath}`);
  const requireHead = (branchState) => {
    if (branchState?.name !== branch || branchState?.commit?.sha !== ref) {
      throw new Error(`native_no_impact_canary_head_changed:${repository}`);
    }
  };
  const policy = (branchState, rules) => ({
    publishers: requiredCheckPublishers(branchState, rules),
    classic: { enabled: branchState.protection.enabled,
      enforcement: branchState.protection.required_status_checks.enforcement_level,
      strict: branchState.protection.required_status_checks.strict },
    rulesetFlags: new Set(rules.filter(rule => rule.type === 'required_status_checks').map(rule => JSON.stringify([
      rule.ruleset_id, rule.ruleset_source_type, rule.ruleset_source,
      rule.parameters.strict_required_status_checks_policy, rule.parameters.do_not_enforce_on_create,
    ]))),
  });
  const [branchState, rules] = await Promise.all([
    observedBranch || readBranch(), readRules(),
  ]);
  requireHead(branchState);
  const before = policy(branchState, rules);
  const requirements = before.publishers;
  if (!requirements.size) return false;
  const [checkSets, statuses] = await Promise.all([
    Promise.all([...requirements.keys()].map(async (context) => {
      const named = await readCompleteInventory(get, repository, `commits/${ref}/check-runs`,
        'check_runs', ref, { filter: 'latest', check_name: context });
      if (named.some(row => row.name !== context)) {
        throw new Error(`native_no_impact_check_name_unknown:${repository}`);
      }
      return named;
    })),
    [...requirements.values()].some(apps => apps.has(null))
      ? readCompleteInventory(get, repository, `commits/${ref}/status`, 'statuses', ref) : [],
  ]);
  const checks = checkSets.flat();
  const qualified = [...requirements].every(([context, publishers]) => [...publishers].every(app => {
    const matchingChecks = checks.filter(row => row?.name === context && (app === null || row?.app?.id === app));
    const matchingStatuses = app === null ? statuses.filter(row => row?.context === context) : [];
    return matchingChecks.length + matchingStatuses.length > 0
      && matchingChecks.every(row => row.head_sha === ref && row.status === 'completed'
        && ['success', 'neutral', 'skipped'].includes(row.conclusion))
      && matchingStatuses.every(row => row.state === 'success');
  }));
  if (!qualified) return false;
  const [repositoryState, finalBranch, finalRules] = await Promise.all([
    get(repository, ''), readBranch(), readRules(),
  ]);
  requireHead(finalBranch);
  if (repositoryState?.full_name !== repository || repositoryState.private !== false
      || repositoryState.default_branch !== branch) {
    throw new Error(`native_no_impact_canary_head_changed:${repository}`);
  }
  if (!isDeepStrictEqual(before, policy(finalBranch, finalRules))) {
    throw new Error(`native_no_impact_canary_policy_changed:${repository}`);
  }
  if (observePolicy) {
    observePolicy({
      publishers: [...before.publishers].sort(([a], [b]) => a.localeCompare(b))
        .map(([name, apps]) => [name, [...apps].sort((a, b) => Number(a) - Number(b))]),
      classic: before.classic, rulesetFlags: [...before.rulesetFlags].sort(),
    });
  }
  return true;
}

async function readGuideOwner(get, repository, cooperate, previous, recheck = false) {
  const pulls = await get(repository, 'pulls', { state: 'open',
    head: 'stranske:sync/workflows-candidate', per_page: 100, page: 1 });
  if (!Array.isArray(pulls)) throw new Error(`native_no_impact_canary_inventory_unknown:${repository}`);
  if (!pulls.length) return null;
  const [pull] = pulls;
  const reason = `native_no_impact_canary_occupied:${repository}#${pull?.number || 'unknown'}`;
  const head = pull?.head?.sha;
  const record = parseDeliveryRecord(pull?.body);
  if (!cooperate || pulls.length !== 1 || pull.state !== 'open' || pull.head?.repo?.full_name !== repository
      || pull.base?.repo?.full_name !== repository || pull.head.ref !== 'sync/workflows-candidate'
      || pull.base.ref !== 'main' || !sha(head) || record?.source_commit !== GUIDE_SOURCE
      || record.head_observed_sha !== head || !sha(record.desired_tree_hash)
      || !mergeEligibility(record, { planId: GUIDE_PLAN, repository }).eligible) {
    throw new Error(reason);
  }
  const owner = { repository, pr: pull.number, head, lease: record.lease_expires_at,
    generation: record.generation, state: record.delivery_state, desired_tree_hash: record.desired_tree_hash };
  if (previous && !isDeepStrictEqual(previous, owner)) throw new Error(reason);
  // Ref and lease are live. The already verified unchanged commit head is
  // content-addressed, so its signature and tree need only one read per phase.
  const [commit, ref] = await Promise.all([
    previous || recheck ? null : get(repository, `commits/${head}`),
    get(repository, 'git/ref/heads/sync%2Fworkflows-candidate'),
  ]);
  if (ref?.ref !== 'refs/heads/sync/workflows-candidate' || ref?.object?.sha !== head) throw new Error(reason);
  if (previous || recheck) return owner;
  const files = commit?.files;
  const message = commit?.commit?.message?.split('\n') || [];
  if (commit?.sha !== head || commit.commit?.verification?.verified !== true
      || commit.commit.verification.reason !== 'valid' || commit.commit?.tree?.sha !== record.desired_tree_hash
      || !message.includes(`Consumer-sync plan ID: ${GUIDE_PLAN}`) || !message.includes(`Source commit: ${GUIDE_SOURCE}`)
      || !Array.isArray(files) || files.length !== 1 || files[0]?.filename !== GUIDE_PATH
      || files[0]?.sha !== GUIDE_BLOB) throw new Error(reason);
  return owner;
}

function ownerDigest(owners) {
  return createHash('sha256').update(JSON.stringify(owners)).digest('hex');
}

async function collectNoImpactBaselines({
  withRetry, context, runId, binding, registeredRepos, canaries, get, final = false, cooperate = false,
}) {
  const need = (condition, reason) => { if (!condition) throw new Error(reason); };
  const read = async (group, method, args) => (await withRetry(client =>
    client.rest[group][method](args))).data;
  const defaultBranch = context.payload.repository?.default_branch;
  need(Number.isSafeInteger(runId) && runId > 0 && defaultBranch
    && `${context.repo.owner}/${context.repo.repo}` === 'stranske/Workflows',
  'native_no_impact_workflows_origin_required');
  need(binding?.plan_scope === 'source-delta' && sha(binding.scope_base_sha) && sha(binding.source_commit)
    && /^sha256:[a-f0-9]{64}$/.test(binding.plan_id || ''), 'native_no_impact_exact_plan_required');
  const run = await read('actions', 'getWorkflowRun', { ...context.repo, run_id: runId });
  const receipt = await nativeReceipts.readScopedCanaryReceipt({
    withRetry, context, run, candidates: canaries, defaultBranch,
  });
  const projection = receipt.proof?.no_impact_canary_projection;
  const entry = receipt.plan?.entries?.[0];
  need(run?.id === runId && receipt.state === 'not_started' && projection
    && Object.entries(binding).every(([key, value]) => receipt[key] === value)
    && projection.receiver === RECEIVER && projection.target === TARGET && entry?.resolved_source === TEMPLATE
    && /^sha256:[a-f0-9]{64}$/.test(entry.content_sha256 || '')
    && sameRoster(projection.canaries, canaries)
    && sameRoster(projection.registered_consumers, registeredRepos),
  'native_no_impact_receipt_or_registry_mismatch');

  const requireOpenSlot = async (repository, branch, label) => {
    const pulls = await get(repository, 'pulls', { state: 'open',
      head: `${repository.split('/')[0]}:${branch}`, per_page: 100, page: 1 });
    need(Array.isArray(pulls), `native_no_impact_${label}_inventory_unknown:${repository}`);
    need(pulls.length === 0, `native_no_impact_${label}_occupied:${repository}#${pulls[0]?.number || 'unknown'}`);
  };
  const observeDefault = async repository => {
    const repoState = await get(repository, '');
    const branch = repoState?.default_branch;
    need(repoState?.full_name === repository && repoState.private === false && branch,
      `native_no_impact_public_default_unknown:${repository}`);
    const observedBranch = await get(repository, `branches/${encodeURIComponent(branch)}`);
    const ref = observedBranch?.commit?.sha;
    need(observedBranch?.name === branch && sha(ref),
      `native_no_impact_head_unknown:${repository}`);
    return { branch, ref, observedBranch };
  };
  const checked = new Map();
  const owners = [];
  const policies = [];
  for (const repository of canaries) {
    const owner = await readGuideOwner(get, repository, cooperate);
    if (owner) owners.push(owner);
    const observed = await observeDefault(repository);
    need(await qualifyPublicCanary({ get, repository, ...observed,
      observePolicy: policy => policies.push([repository, policy]) }),
      `native_no_impact_required_checks_not_ready:${repository}@${observed.ref}`);
    checked.set(repository, observed);
  }
  if (!final) await requireOpenSlot(projection.receiver, 'sync/workflows-delivery', 'receiver');
  const makeResult = (repo, ref) => ({ ...binding, repo, status: 'no_changes', consumer_head_sha: ref });
  const peers = [];
  for (const repo of registeredRepos) {
    // The independent native roster proof shows no selected paths for every
    // omitted receiver. Identify its actual default tree by its current head.
    // Existing campaign verification rechecks these exact heads before merging.
    if (repo !== projection.receiver && !checked.has(repo)) {
      const tip = await get(repo, 'commits', { per_page: 1 });
      need(Array.isArray(tip) && tip.length === 1 && sha(tip[0]?.sha),
        `native_no_impact_public_default_unknown:${repo}`);
      peers.push(makeResult(repo, tip[0].sha));
    }
  }
  const results = [];
  for (const [repo, before] of checked) {
    const previous = owners.find(row => row.repository === repo) || null;
    const currentOwner = await readGuideOwner(get, repo, cooperate, previous);
    need(isDeepStrictEqual(currentOwner, previous),
      `native_no_impact_canary_owner_changed:${repo}`);
    results.push(makeResult(repo, before.ref));
  }
  if (!final) await requireOpenSlot(projection.receiver, 'sync/workflows-delivery', 'receiver');
  const receiverBase = (await observeDefault(RECEIVER)).ref;
  const fields = { planId: binding.plan_id, planScope: binding.plan_scope,
    scopeBaseSha: binding.scope_base_sha, sourceCommit: binding.source_commit };
  const baseline = buildNoChangeCanaryEvidence({ ...fields, results, expectedCanaries: canaries });
  const prior = buildNoChangeEvidence({ ...fields, results: peers,
    expectedRepositories: registeredRepos.filter(repo => repo !== projection.receiver && !checked.has(repo)) });
  need(baseline.ok && prior.ok, 'native_no_impact_standard_evidence_invalid');
  const native = { run_id: receipt.proof.run_id, archive_sha256: receipt.proof.archive_sha256, ...binding };
  return { receiver: projection.receiver, receiverBase, templateDigest: entry.content_sha256, guideDigest: ownerDigest({ owners, policies }), baseline: baseline.evidence, prior: prior.evidence, native };
}

function verifyPromotionInputs(verified, { receiver, canaryEvidence, priorEvidence }) {
  const ordered = (doc) => {
    const rows = Array.isArray(doc) ? doc : doc?.results;
    if (!Array.isArray(rows) || rows.some(row => typeof row?.repo !== 'string')) return null;
    return [...rows].sort((left, right) => left.repo.localeCompare(right.repo));
  };
  for (const [supplied, expected] of [[canaryEvidence, verified.baseline], [priorEvidence, verified.prior]]) {
    if (!isDeepStrictEqual(ordered(supplied), ordered(expected))) {
      throw new Error('native_no_impact_promotion_evidence_mismatch');
    }
  }
  if (receiver !== verified.receiver) throw new Error('native_no_impact_promotion_receiver_mismatch');
}

function locator(value) {
  const match = String(value || '').match(/^([1-9][0-9]*) (sha256:[a-f0-9]{64})$/);
  const runId = Number(match?.[1]);
  if (!Number.isSafeInteger(runId) || match?.[2] !== BINDING.plan_id) throw new Error('pr46_native_locator_mismatch');
  return runId;
}

function authenticateProducer(run, context, runId, attempt) {
  const repository = context.payload.repository;
  const references = run?.referenced_workflows;
  const reusablePrefix = `stranske/Workflows/${WRITER_WORKFLOW}@`;
  if (run?.id !== runId || run.run_attempt !== attempt || run.path !== PREVIEW_WORKFLOW || run.event !== 'workflow_dispatch'
      || run.head_branch !== repository.default_branch || run.repository?.id !== repository.id
      || run.head_repository?.id !== repository.id || !sha(run.head_sha)
      || !Array.isArray(references) || references.length !== 1
      || references[0]?.path !== `${reusablePrefix}${run.head_sha}`
      || references[0].ref !== `refs/heads/${repository.default_branch}`
      || references[0].sha !== run.head_sha) {
    throw new Error('pr46_native_staging_producer_unverified');
  }
  return run.head_sha;
}

async function observeSignedStage({ get }) {
  const pulls = await get(RECEIVER, 'pulls', { state: 'open',
    head: 'stranske:sync/workflows-delivery', per_page: 100, page: 1 });
  const [pull] = Array.isArray(pulls) ? pulls : [];
  if (pulls?.length !== 1 || !Number.isSafeInteger(pull?.number)
      || pull.state !== 'open' || pull.head?.repo?.full_name !== RECEIVER
      || pull.base?.repo?.full_name !== RECEIVER || pull.head.ref !== 'sync/workflows-delivery'
      || pull.base.ref !== 'main' || !sha(pull.base.sha) || !sha(pull.head.sha)) {
    throw new Error('pr46_native_signed_delivery_missing_or_changed');
  }
  const [commit, files, ref] = await Promise.all([
    get(RECEIVER, `commits/${pull.head.sha}`),
    get(RECEIVER, `pulls/${pull.number}/files`, { per_page: 100, page: 1 }),
    get(RECEIVER, 'git/ref/heads/sync%2Fworkflows-delivery'),
  ]);
  const message = commit?.commit?.message || '';
  const unique = pattern => {
    const matches = [...message.matchAll(pattern)];
    return matches.length === 1 ? matches[0][1] : undefined;
  };
  const runId = Number(unique(/^Native LMS producer run: ([1-9][0-9]*)$/gm));
  const attempt = Number(unique(/^Native LMS producer attempt: ([1-9][0-9]*)$/gm));
  const originalRunId = Number(unique(/^Native LMS source receipt run: ([1-9][0-9]*)$/gm));
  const guideDigest = unique(/^Native LMS guide ownership SHA256: ([a-f0-9]{64})$/gm);
  const archive = unique(/^Native LMS archive SHA256: ([a-f0-9]{64})$/gm);
  if (ref?.ref !== 'refs/heads/sync/workflows-delivery' || ref?.object?.sha !== pull.head.sha
      || commit?.sha !== pull.head.sha || commit.commit?.verification?.verified !== true
      || commit.commit.verification.reason !== 'valid'
      || commit.parents?.length !== 1 || commit.parents[0]?.sha !== pull.base.sha
      || !Number.isSafeInteger(runId) || !Number.isSafeInteger(attempt) || !Number.isSafeInteger(originalRunId) || !archive || !guideDigest
      || !message.split('\n').includes(`Consumer-sync plan ID: ${BINDING.plan_id}`)
      || !message.split('\n').includes(`Source commit: ${BINDING.source_commit}`)
      || !Array.isArray(files) || files.length !== 1 || files[0]?.filename !== TARGET
      || !['modified', 'added'].includes(files[0]?.status) || !sha(files[0]?.sha)) {
    throw new Error('pr46_native_signed_delivery_unverified');
  }
  return { runId, attempt, originalRunId, archive, guideDigest, base: pull.base.sha, blob: files[0].sha, head: pull.head.sha, pr: pull.number };
}

function matchesTemplateBlob(file, blobSha, digest) {
  if (file?.type !== 'file' || file.encoding !== 'base64' || file.sha !== blobSha) return false;
  const bytes = Buffer.from(file.content || '', 'base64');
  return createHash('sha1').update(`blob ${bytes.length}\0`).update(bytes).digest('hex') === blobSha
    && `sha256:${createHash('sha256').update(bytes).digest('hex')}` === digest;
}

async function awaitVerifiedProducer({ read, context, runId, attempt, wait = sleep }) {
  // The nested continuation dispatches before the root is marked complete.
  // A queued final pass may reach this read before that final status update.
  for (let poll = 0; poll < 6; poll++) {
    const run = await read();
    const ref = authenticateProducer(run, context, runId, attempt);
    if (run.status === 'completed' && run.conclusion === 'success') return ref;
    if (run.status !== 'in_progress' || poll === 5) break;
    await wait(3000);
  }
  throw new Error('pr46_native_staging_producer_not_successful');
}

async function verifyProducer({ withRetry, context, runId, attempt }) {
  const read = async () => (await withRetry(client =>
    client.rest.actions.getWorkflowRun({ ...context.repo, run_id: runId }))).data;
  const ref = await awaitVerifiedProducer({ read, context, runId, attempt });
  const { data: jobs } = await withRetry(client => client.rest.actions.listJobsForWorkflowRunAttempt(
    { ...context.repo, run_id: runId, attempt_number: attempt, per_page: 100 }));
  const completed = (name) => jobs?.jobs?.filter(row => row.name.endsWith(name)
    && row.run_id === runId && row.run_attempt === attempt && row.head_sha === ref && row.conclusion === 'success');
  const stageJobs = completed(`/ Sync ${RECEIVER}`);
  const executed = stageJobs?.[0]?.steps?.filter(step => step.name === 'Create sync PR');
  if (jobs?.total_count !== jobs?.jobs?.length || completed('qualify')?.length !== 1
      || completed('/ verify-native-lms')?.length !== 1 || stageJobs?.length !== 1
      || executed?.length !== 1 || executed[0].status !== 'completed' || executed[0].conclusion !== 'success') {
    throw new Error('pr46_native_staging_jobs_unverified');
  }
  for (const [path, digest] of REVIEWED_WORKFLOWS) {
    const { data } = await withRetry(client => client.rest.repos.getContent({ ...context.repo, path, ref }));
    const bytes = Buffer.from(data?.content || '', 'base64');
    if (data.encoding !== 'base64' || createHash('sha256').update(bytes).digest('hex') !== digest) {
      throw new Error(`pr46_native_staging_workflow_unreviewed:${path}`);
    }
  }
}

async function recheckCampaignAcceptance({ campaign, authorization, registeredRepos, signedHead, signedPr, signedBase, guideDigest, get }) {
  const canaries = require('../../../config/consumer_sync_canaries.json').canaries.map(row => row.repo);
  const target = authorization?.rows?.filter(row => Number(row.pr) > 0);
  if (authorization && (authorization.authorized !== true || authorization.plan_id !== BINDING.plan_id
      || authorization.source_commit !== BINDING.source_commit || target?.length !== 1
      || target[0].repository !== RECEIVER || target[0].pr !== signedPr || target[0].head_sha !== signedHead)) {
    throw new Error('pr46_native_campaign_authorization_changed');
  }
  const verifiedPeers = authorization ? authorization.rows.filter(row => row.no_change === true).map(row => row.repository)
    : registeredRepos.filter(repo => repo !== RECEIVER);
  if ((authorization && verifiedPeers.length + 1 !== authorization.rows.length)
      || !sameRoster(verifiedPeers, campaign.results?.map(row => row.repo))
      || campaign.results.some(row => row.plan_id !== BINDING.plan_id
        || row.source_commit !== BINDING.source_commit || !sha(row.head_sha))) {
    throw new Error('pr46_native_campaign_peer_binding_changed');
  }
  for (const row of campaign.results) {
    if (canaries.includes(row.repo)) continue;
    const tip = await get(row.repo, 'commits', { per_page: 1 });
    if (!Array.isArray(tip) || tip.length !== 1 || tip[0]?.sha !== row.head_sha) {
      throw new Error(`pr46_native_campaign_peer_head_changed:${row.repo}`);
    }
  }
  const owners = [];
  const policies = [];
  for (const repository of canaries) {
    const row = campaign.results?.find(item => item.repo === repository);
    if (!sha(row?.head_sha)
        || !await qualifyPublicCanary({ get, repository, branch: 'main', ref: row.head_sha,
          observePolicy: policy => policies.push([repository, policy]) })) {
      throw new Error(`pr46_native_campaign_checks_changed:${repository}`);
    }
    const owner = await readGuideOwner(get, repository, true, null, true);
    if (owner) owners.push(owner);
  }
  if (ownerDigest({ owners, policies }) !== guideDigest) throw new Error('pr46_native_campaign_guide_ownership_changed');
  const [receiver, tip, pulls, ref] = await Promise.all([
    get(RECEIVER, ''), get(RECEIVER, 'commits', { per_page: 1 }),
    get(RECEIVER, 'pulls', { state: 'open', head: 'stranske:sync/workflows-delivery', per_page: 100, page: 1 }),
    get(RECEIVER, 'git/ref/heads/sync%2Fworkflows-delivery'),
  ]);
  const [pull] = Array.isArray(pulls) ? pulls : [];
  if (receiver?.full_name !== RECEIVER || receiver.private !== false || receiver.default_branch !== 'main'
      || tip?.length !== 1 || tip[0]?.sha !== signedBase || pulls?.length !== 1 || pull?.number !== signedPr
      || pull.state !== 'open' || pull.head?.repo?.full_name !== RECEIVER || pull.base?.repo?.full_name !== RECEIVER
      || pull.head.ref !== 'sync/workflows-delivery' || pull.base.ref !== 'main' || pull.base.sha !== signedBase
      || pull.head.sha !== signedHead || ref?.ref !== 'refs/heads/sync/workflows-delivery' || ref?.object?.sha !== signedHead) {
    throw new Error('pr46_native_campaign_receiver_changed');
  }
}

async function runWorkflow({ github, context, core, mode }) {
  const env = process.env;
  const defaultRef = `refs/heads/${context.payload.repository?.default_branch}`;
  const expectedWorkflow = mode === 'final' ? '.github/workflows/maint-71-merge-sync-prs.yml' : PREVIEW_WORKFLOW;
  if (context.eventName !== 'workflow_dispatch' || context.ref !== defaultRef
      || env.GITHUB_WORKFLOW_REF !== `stranske/Workflows/${expectedWorkflow}@${defaultRef}`) {
    throw new Error('pr46_native_default_branch_caller_required');
  }
  const get = await createPublicReader({ github, core });
  const stage = mode === 'final' ? await observeSignedStage({ get }) : null;
  const originalRunId = stage ? stage.originalRunId : locator(env.PR46_LOCATOR);
  const registeredRepos = execFileSync('python3', ['scripts/list_registered_consumer_repos.py'],
    { encoding: 'utf8' }).trim().split('\n');
  const canaries = require('../../../config/consumer_sync_canaries.json').canaries.map(row => row.repo);
  const { withRetry } = await createTokenAwareRetry({ github, core, env: {},
    tokenRegistry: { isInitialized: () => false }, task: 'pr46-native-handoff-read' });
  if (mode === 'stage' && (env.PR46_REPOS !== RECEIVER || env.PR46_PLAN !== BINDING.plan_id
      || env.PR46_SCOPE !== BINDING.plan_scope || env.PR46_BASE !== BINDING.scope_base_sha
      || env.PR46_SOURCE !== BINDING.source_commit || env.PR46_PHASE !== 'promote'
      || env.PR46_CLEANUP !== 'false')) throw new Error('pr46_native_staging_binding_changed');
  const verified = await collectNoImpactBaselines({ withRetry, context, canaries,
    registeredRepos, binding: BINDING, runId: originalRunId, get, final: mode === 'final', cooperate: true });
  const check = validateCanaryEvidence(verified.baseline.results, canaries);
  if (!check.ok) throw new Error(`native_no_impact_canary_evidence_invalid:${check.errors.join(', ')}`);
  if (mode === 'final') {
    if (env.PR46_ACTIVE_LANE !== 'campaign' || env.PR46_REPOS !== registeredRepos.join(',')
        || env.PR46_AUTO_MERGE !== 'true' || env.PR46_DRY_RUN !== 'false' || env.PR46_CLEANUP !== 'false') {
      throw new Error('pr46_native_campaign_lane_invalid');
    }
    const handoff = JSON.parse(env.PR46_CAMPAIGN_HANDOFF || '{}');
    if (!Object.entries(BINDING).every(([key, value]) => handoff[key] === value)) {
      throw new Error('pr46_native_campaign_binding_changed');
    }
    const carried = JSON.parse(env.PR46_CAMPAIGN_EVIDENCE || '{}').results;
    if (!Array.isArray(carried) || carried.length !== registeredRepos.length - 1) {
      throw new Error('pr46_native_campaign_evidence_incomplete');
    }
    verifyPromotionInputs(verified, { receiver: RECEIVER,
      canaryEvidence: carried.filter(row => canaries.includes(row.repo)),
      priorEvidence: carried.filter(row => !canaries.includes(row.repo)) });
    const { data: blob } = await withRetry(client =>
      client.rest.repos.getContent({ ...context.repo, path: TEMPLATE, ref: BINDING.source_commit }));
    if (!matchesTemplateBlob(blob, stage.blob, verified.templateDigest)
        || stage.base !== verified.receiverBase || stage.archive !== verified.native.archive_sha256
        || stage.guideDigest !== verified.guideDigest) {
      throw new Error('pr46_native_staged_tree_or_receipt_mismatch');
    }
    await verifyProducer({ withRetry, context, runId: stage.runId, attempt: stage.attempt });
    core.setOutput('signed_head', stage.head);
    core.setOutput('signed_pr', String(stage.pr));
    core.setOutput('peer_rows', JSON.stringify(carried.map(row => ({
      owner: row.repo.split('/')[0], repo: row.repo.split('/')[1], status: 'campaign_no_change_verified',
      observed_head_sha: row.head_sha, plan_id: BINDING.plan_id, source_commit: BINDING.source_commit,
    }))));
  }
  if (mode === 'stage') {
    verifyPromotionInputs(verified, { receiver: RECEIVER,
      canaryEvidence: JSON.parse(env.PR46_CANARY_EVIDENCE || '{}'),
      priorEvidence: JSON.parse(env.PR46_PRIOR_EVIDENCE || '{}') });
    if (verified.receiverBase !== env.PR46_RECEIVER_BASE || verified.native.archive_sha256 !== env.PR46_ARCHIVE_SHA
        || verified.guideDigest !== env.PR46_GUIDE_DIGEST) {
      throw new Error('pr46_native_receiver_base_or_archive_changed');
    }
  }
  core.setOutput('canary_evidence', JSON.stringify(verified.baseline));
  core.setOutput('prior_evidence', JSON.stringify(verified.prior));
  core.setOutput('receiver_base', verified.receiverBase);
  core.setOutput('archive_sha', verified.native.archive_sha256);
  core.setOutput('guide_digest', verified.guideDigest);
  core.notice(`Qualified ${verified.receiver}@${verified.receiverBase} for ${BINDING.plan_id}`);
}

module.exports = { BINDING, RECEIVER, authenticateProducer, awaitVerifiedProducer, locator, matchesTemplateBlob, collectNoImpactBaselines, observeSignedStage, qualifyPublicCanary, createPublicReader, readPublicGitRef,
  readGuideOwner, recheckCampaignAcceptance, requiredCheckPublishers, runWorkflow, verifyProducer, verifyPromotionInputs };
