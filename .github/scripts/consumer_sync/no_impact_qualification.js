'use strict';

const { isDeepStrictEqual } = require('node:util');
const { createHash } = require('node:crypto');
const { createTokenAwareRetry } = require('../github-api-with-retry');
const { parseDeliveryRecord, mergeEligibility } = require('../sync_pr_lease_contract');
const { isTrustedGeneratedDeliveryPr } = require('./sync_pr_merge_contract');
const { classifySourceDelta, observeSourceDelta } = require('./no_impact_source_delta');
const { withPublicGit } = require('./no_impact_git');

const sha = value => typeof value === 'string' && /^[a-f0-9]{40}$/.test(value);
const requireEvidence = (valid, reason) => { if (!valid) throw new Error(reason); };
const actors = ['stranske', 'stranske-automation-bot', 'github-actions[bot]'];
const candidate = 'sync/workflows-candidate';
const gateStatus = 'Gate / gate';
const actionsAppId = 15368;

async function createPublicReader({ github, core, readRef, registry, charge }) {
  // Actions supplies the Octokit class. A fresh instance has no auth hook
  // configured with a token; rotation is deliberately disabled for public reads.
  const publicClient = new github.constructor({ retry: { enabled: false } });
  const { withRetry } = await createTokenAwareRetry({ github: publicClient, core, env: {},
    tokenRegistry: { isInitialized: () => false }, task: 'native-no-impact-public-read' });
  let requests = 0;
  return async (repository, resource, query = {}) => {
    if (!registry.has(repository)) throw new Error('native_no_impact_repository_not_registered');
    if (resource === 'commits' && query.per_page === 1) return [{ sha: await readRef(repository) }];
    if (resource.startsWith('git/ref/heads/')) {
      const ref = `refs/${decodeURIComponent(resource.slice('git/ref/'.length))}`;
      return { ref, object: { sha: await readRef(repository, ref) } };
    }
    // Keep one qualification within a normal anonymous rate-limit window.
    // Unenumerated pages reject the proof; no fallback credential is used.
    if (charge) charge();
    else requireEvidence(++requests <= 55, 'native_no_impact_public_read_budget_exhausted');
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
    if (field || resource.endsWith('/statuses')) {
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

async function verifyGateRun(get, repository, branch, ref, url, { jobId, status, knownAttempt, observeAttempt }) {
  const components = String(url || '').split('/');
  const [scheme, blank, host, owner, repo, actions, runs, runId, jobs, urlJob] = components;
  requireEvidence(scheme === 'https:' && blank === '' && host === 'github.com'
    && owner + '/' + repo === repository && actions === 'actions' && runs === 'runs'
    && /^[1-9][0-9]*$/.test(runId)
    && (jobId ? components.length === 10 && jobs === 'job' && urlJob === String(jobId) : components.length === 8),
  'native_no_impact_gate_link_unverified:' + repository);
  const run = await get(repository, 'actions/runs/' + runId);
  requireEvidence(String(run?.id) === runId && run?.head_sha === ref && run.head_branch === branch
    && run.repository?.full_name === repository && run.head_repository?.full_name === repository
    && run.path === '.github/workflows/pr-00-gate.yml' && run.status === 'completed' && run.conclusion === 'success'
    && Number.isSafeInteger(run.run_attempt) && run.run_attempt > 0,
  'native_no_impact_gate_run_unverified:' + repository);
  if (knownAttempt !== undefined) {
    requireEvidence(run.run_attempt === knownAttempt, 'native_no_impact_gate_attempt_changed:' + repository);
    return Number(runId);
  }
  const proofJob = jobId
    ? await get(repository, 'actions/jobs/' + jobId)
    : (await readCompleteInventory(get, repository,
      'actions/runs/' + runId + '/attempts/' + run.run_attempt + '/jobs', 'jobs'))
      .filter(row => row.name === 'gate-summary');
  const job = jobId ? proofJob : proofJob[0];
  const reason = 'native_no_impact_gate_job_unverified:' + repository;
  requireEvidence((jobId ? job?.id === jobId : proofJob.length === 1)
    && job?.name === 'gate-summary' && String(job.run_id) === runId && job.run_attempt === run.run_attempt
    && job.head_sha === ref && job.status === 'completed' && job.conclusion === 'success', reason);
  if (status) {
    const publication = job.steps?.filter(step => step.name === 'Report Gate commit status');
    const step = publication?.[0];
    const published = Date.parse(status.created_at), started = Date.parse(step?.started_at);
    const completed = Date.parse(step?.completed_at);
    requireEvidence(publication?.length === 1 && step.status === 'completed' && step.conclusion === 'success'
      && Number.isFinite(published) && published >= started && published <= completed, reason);
  }
  const current = await get(repository, 'actions/runs/' + runId);
  requireEvidence(current?.id === run.id && current.run_attempt === run.run_attempt && current.head_sha === ref
    && current.status === 'completed' && current.conclusion === 'success',
  'native_no_impact_gate_attempt_changed:' + repository);
  if (observeAttempt) observeAttempt(Number(runId), run.run_attempt);
  return Number(runId);
}

const permitsGateStatus = (context, app) => context === gateStatus && (app === null || app === actionsAppId);

async function readTrustedGateStatus(get, repository, ref, current) {
  const complete = await readCompleteInventory(get, repository, `commits/${ref}/statuses`, null, ref);
  const matches = complete.filter(row => row.id === current.id);
  const [status] = matches;
  requireEvidence(matches.length === 1 && status.context === gateStatus && status.state === 'success'
    && status.target_url === current.target_url
    && status.creator?.id === 41898282 && status.creator.login === 'github-actions[bot]'
    && status.creator.type === 'Bot', 'native_no_impact_gate_status_publisher_unverified:' + repository);
  return status;
}

async function qualifyPublicCanary({ get, repository, branch, ref, observedBranch, observePolicy, observeAttempt, priorPolicy, priorAttempts }) {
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
    [...requirements].some(([context, apps]) => apps.has(null) || (context === gateStatus && apps.has(actionsAppId)))
      ? readCompleteInventory(get, repository, `commits/${ref}/status`, 'statuses', ref) : [],
  ]);
  const checks = checkSets.flat();
  const qualified = [...requirements].every(([context, publishers]) => [...publishers].every(app => {
    const matchingChecks = checks.filter(row => row?.name === context && (app === null || row?.app?.id === app));
    const matchingStatuses = app === null || permitsGateStatus(context, app)
      ? statuses.filter(row => row?.context === context) : [];
    return matchingChecks.length + matchingStatuses.length > 0
      && [...matchingChecks, ...matchingStatuses].every(row => Number.isSafeInteger(row.id) && row.id > 0)
      && matchingChecks.every(row => row.head_sha === ref && row.status === 'completed'
        && ['success', 'neutral', 'skipped'].includes(row.conclusion))
      && matchingStatuses.every(row => row.state === 'success');
  }));
  if (!qualified) return false;
  const gateRuns = [];
  const expectedGateApps = requirements.get(gateStatus);
  const usesGateStatus = expectedGateApps && [...expectedGateApps].some(app => permitsGateStatus(gateStatus, app));
  const priorGate = (url, id, rows) => {
    if (!priorPolicy) return undefined;
    const runId = Number(String(url || '').split('/')[7]);
    const attempt = priorAttempts?.[runId];
    requireEvidence(rows?.some(row => row.id === id) && priorPolicy.gateRuns?.includes(runId)
      && Number.isSafeInteger(attempt) && attempt > 0, 'native_no_impact_gate_identity_changed:' + repository);
    return attempt;
  };
  // Check and status publishers can point to the same exact native run.
  // Reuse that read within this write phase only; every new phase gets a
  // fresh map and each context still validates its own publisher and ID.
  const phaseRuns = new Map();
  const readGate = (repository, resource, options) => {
    if (!priorPolicy || !/^actions\/runs\/[1-9][0-9]*$/.test(resource)) return get(repository, resource, options);
    if (!phaseRuns.has(resource)) phaseRuns.set(resource, get(repository, resource, options));
    return phaseRuns.get(resource);
  };
  for (const row of statuses.filter(row => usesGateStatus && row.context === gateStatus)) {
    const knownAttempt = priorGate(row.target_url, row.id, priorPolicy?.statuses);
    const status = knownAttempt === undefined ? await readTrustedGateStatus(get, repository, ref, row) : row;
    gateRuns.push(await verifyGateRun(readGate, repository, branch, ref, row.target_url, {
      status, knownAttempt, observeAttempt,
    }));
  }
  for (const row of checks.filter(row => row.name === 'gate-summary' && row.app?.id === actionsAppId)) {
    requireEvidence(row.conclusion === 'success', 'native_no_impact_gate_check_not_successful:' + repository);
    gateRuns.push(await verifyGateRun(readGate, repository, branch, ref, row.details_url, {
      jobId: row.id, knownAttempt: priorGate(row.details_url, row.id, priorPolicy?.checks), observeAttempt,
    }));
  }
  requireEvidence(gateRuns.length > 0, 'native_no_impact_gate_binding_absent:' + repository);
  const [repositoryState, finalBranch, finalRules] = await Promise.all([
    // A write-boundary caller independently rereads native HEAD and requires
    // its symref to remain main. The original publication authenticated repo metadata.
    priorPolicy ? null : get(repository, ''), readBranch(), readRules(),
  ]);
  requireHead(finalBranch);
  if (!priorPolicy && (repositoryState?.full_name !== repository || repositoryState.private !== false
      || repositoryState.default_branch !== branch)) {
    throw new Error(`native_no_impact_canary_head_changed:${repository}`);
  }
  if (!isDeepStrictEqual(before, policy(finalBranch, finalRules))) {
    throw new Error(`native_no_impact_canary_policy_changed:${repository}`);
  }
  if (observePolicy) {
    observePolicy({
      publishers: [...before.publishers].sort(([a], [b]) => a.localeCompare(b))
        .map(([name, apps]) => [name, [...apps].sort((a, b) => Number(a) - Number(b))]),
      classic: before.classic, rulesetFlags: [...before.rulesetFlags].sort(), gateRuns: [...new Set(gateRuns)].sort(),
      checks: checks.filter(row => requirements.has(row.name)).map(row => ({
        id: row.id, name: row.name, app: row.app?.id ?? null, conclusion: row.conclusion,
      })).sort((a, b) => a.id - b.id),
      statuses: statuses.filter(row => requirements.get(row.context)?.has(null)
        || usesGateStatus && row.context === gateStatus).map(row => ({
        id: row.id, name: row.context, state: row.state,
      })).sort((a, b) => a.id - b.id),
    });
  }
  return true;
}

async function readCandidateOwner(get, repository, applicable, previous) {
  const pulls = await get(repository, 'pulls', { state: 'open',
    head: 'stranske:' + candidate, per_page: 100, page: 1 });
  const reason = 'native_no_impact_canary_owner_unverified:' + repository;
  requireEvidence(Array.isArray(pulls) && pulls.length <= 1, reason);
  if (!pulls.length) return null;
  const [pull] = pulls;
  const head = pull?.head?.sha;
  const record = parseDeliveryRecord(pull?.body);
  requireEvidence(pull?.state === 'open' && Number.isSafeInteger(pull.number)
    && isTrustedGeneratedDeliveryPr(pull, actors)
    && pull.head?.repo?.full_name === repository && pull.base?.repo?.full_name === repository
    && pull.head.ref === candidate && pull.base.ref === 'main' && sha(head)
    && record?.head_observed_sha === head && sha(record.desired_tree_hash) && sha(record.source_commit)
    && mergeEligibility(record, { planId: record.plan_id, repository }).eligible, reason);
  const owner = { repository, pr: pull.number, head, lease: record.lease_expires_at,
    generation: record.generation, state: record.delivery_state, desired_tree_hash: record.desired_tree_hash,
    plan_id: record.plan_id, source_commit: record.source_commit };
  const ref = await get(repository, 'git/ref/heads/sync%2Fworkflows-candidate');
  requireEvidence(ref?.ref === 'refs/heads/' + candidate && ref?.object?.sha === head, reason);
  if (previous !== undefined) {
    requireEvidence(isDeepStrictEqual(owner, previous), reason);
    return owner;
  }
  const signed = await get(repository, 'commits/' + head);
  const lines = signed?.commit?.message?.split('\n') || [];
  const files = signed?.files;
  requireEvidence(signed?.sha === head && signed.commit?.verification?.verified === true
    && signed.commit.verification.reason === 'valid' && signed.commit?.tree?.sha === record.desired_tree_hash
    && lines.includes('Consumer-sync plan ID: ' + record.plan_id)
    && lines.includes('Source commit: ' + record.source_commit)
    && Array.isArray(files) && files.length > 0 && files.length < 100
    && files.every(row => row?.filename && !applicable.has(row.filename)
      && (!row.previous_filename || !applicable.has(row.previous_filename))), reason);
  return owner;
}

async function qualifySourceDelta({ github, core, plan, full, scope, registry, canaries, receivers,
  withGit = withPublicGit, observeGateAttempt }) {
  const { receiver, dependencies } = classifySourceDelta({ plan, full, scope, registry });
  requireEvidence(receivers.length === 1 && receivers.includes(receiver) && !canaries.includes(receiver)
    && canaries.length === 3 && new Set(canaries).size === canaries.length
    && canaries.every(repo => registry.includes(repo)), 'native_no_impact_unapproved_receiver_or_canaries');
  return withGit(registry, async reads => {
    const projection = await observeSourceDelta({ plan, full, scope, registry, ...reads });
    const get = await createPublicReader({ github, core, registry: new Set(registry), readRef: reads.readRef });
    return qualifyObservedProjection({ projection, canaries, dependencies, get, readHead: reads.readHead, observeGateAttempt });
  });
}

async function qualifyObservedProjection({ projection, canaries, dependencies, get, readHead, observeGateAttempt }) {
  const applicable = new Set(dependencies.map(entry => entry.target));
  const owners = [], policies = [];
  for (const repository of canaries) {
    const owner = await readCandidateOwner(get, repository, applicable);
    const observed = projection.rows.find(row => row.repo === repository);
    requireEvidence(sha(observed?.head) && await qualifyPublicCanary({
      get, repository, branch: 'main', ref: observed.head,
      observePolicy: policy => policies.push({ repository, head: observed.head, policy }),
      observeAttempt: observeGateAttempt ? (run, attempt) => observeGateAttempt(repository, run, attempt) : undefined,
    }), 'native_no_impact_required_checks_not_ready:' + repository);
    owners.push({ repository, owner });
  }
  for (const { repository, owner } of owners) {
    requireEvidence(isDeepStrictEqual(owner, await readCandidateOwner(get, repository, applicable, owner)),
      'native_no_impact_canary_owner_changed:' + repository);
  }
  for (const { repo, head } of projection.rows) {
    requireEvidence(await readHead(repo) === head, 'no_impact_default_head_changed:' + repo);
  }
  const ownership_policy_sha256 = createHash('sha256').update(orderedJson({ owners, policies })).digest('hex');
  return { ...projection, owners, policies, ownership_policy_sha256 };
}

function orderedJson(value) {
  const ordered = item => Array.isArray(item) ? item.map(ordered)
    : item && typeof item === 'object'
      ? Object.fromEntries(Object.keys(item).sort().map(key => [key, ordered(item[key])]))
      : item;
  return JSON.stringify(ordered(value), null, 2);
}

module.exports = { createPublicReader, orderedJson, qualifyObservedProjection, qualifyPublicCanary,
  qualifySourceDelta, readCandidateOwner, requiredCheckPublishers };
