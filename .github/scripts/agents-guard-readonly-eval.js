// @ts-check
// Workflows-only authoritative PR attribution evaluator and maintainer-dispatched
// trusted status publisher for Health 45 Agents Guard (source-only trial; not
// listed in .github/sync-manifest.yml).

'use strict';

const crypto = require('crypto');
const {
  DEFAULT_MARKER,
  DEFAULT_PROTECTED_PATHS,
  evaluateGuard,
  parseCodeowners,
} = require('./agents-guard.js');

const GUARD_CONTEXT = 'Health 45 Agents Guard / guard';
const PERMISSION_LABEL = 'agents:allow-change';
const SHA40_REGEX = /^[0-9a-f]{40}$/;
const FORK_CONTROL_PREFIXES = [
  '.github/actions/',
  '.github/scripts/',
  '.github/workflows/',
];
const FORK_CONTROL_FILES = new Set([
  '.github/path-classification.yml',
  'tools/post_ci_summary.py',
]);
const VALID_FILE_STATUSES = new Set([
  'added',
  'removed',
  'modified',
  'renamed',
  'copied',
  'changed',
  'unchanged',
]);
const DECISION_REVIEW_STATES = new Set([
  'APPROVED',
  'CHANGES_REQUESTED',
  'DISMISSED',
]);

function routingLabelsFromRegistry(text) {
  // Parse only the canonical agents mapping, never execute registry contents.
  const labels = new Set(['agent:auto', 'agent:copilot', 'agents:keepalive']);
  const agents = new Map();
  let inAgents = false;
  let sections = 0;
  let key = null;
  let enabledSeen = false;
  const finishEntry = () => {
    if (key !== null && !enabledSeen) throw new Error('Agent enabled flag is missing');
  };
  for (const raw of String(text).split(/\r?\n/)) {
    const line = raw.replace(/\s+#.*$/, '').replace(/\s+$/, '');
    if (!line.trim() || line.trimStart().startsWith('#')) continue;
    if (line.includes('\t')) throw new Error('Agent registry tabs are unsupported');
    if (/^agents:\s*$/.test(line)) { finishEntry(); inAgents = true; sections++; key = null; continue; }
    if (/^\S/.test(line)) { finishEntry(); inAgents = false; key = null; continue; }
    if (!inAgents) continue;
    const entry = line.match(/^  ([a-z][a-z0-9_-]*):\s*$/);
    if (entry) {
      finishEntry();
      key = entry[1];
      if (agents.has(key)) throw new Error('Duplicate agent registry entry');
      agents.set(key, false);
      enabledSeen = false;
      continue;
    }
    if (/^  \S/.test(line) || !key) throw new Error('Malformed agent registry entry');
    if (/^    enabled:/.test(line)) {
      const value = line.match(/^    enabled:\s*(true|false)$/);
      if (!value || enabledSeen) throw new Error('Malformed agent enabled flag');
      enabledSeen = true;
      agents.set(key, value[1] === 'true');
    }
  }
  finishEntry();
  if (sections !== 1 || agents.size === 0) throw new Error('Agent registry mapping is incomplete');
  for (const [agent, enabled] of agents) if (enabled) labels.add(`agent:${agent}`);
  return labels;
}

function policyLabelNames(labels, routingLabels) {
  if (!Array.isArray(labels)) {
    throw new Error('PR label evidence is incomplete');
  }
  const names = labels.map((label) => {
    if (typeof label?.name !== 'string') {
      throw new Error('PR label evidence is malformed');
    }
    const raw = label.name;
    const routing = raw.trim().toLowerCase();
    if (routingLabels.has(routing)) {
      return routing;
    }
    return raw.toLowerCase() === PERMISSION_LABEL ? PERMISSION_LABEL : '';
  }).filter(Boolean);
  return [...new Set(names)].sort();
}

function policyFingerprint(labels) {
  return crypto.createHash('sha256').update(labels.join('\n')).digest('hex');
}

function formatPolicyReceipt({
  prNumber,
  state,
  summary,
  policyLabels = [],
} = {}) {
  const num = Number(prNumber);
  if (!Number.isSafeInteger(num) || num <= 0) {
    throw new Error('Pull request number is missing or invalid');
  }
  const prefix = `[guard-pr:${num}] `;
  const receipt = state === 'success'
    ? ` [guard-policy-sha256:${policyFingerprint(policyLabels)}]`
    : '';
  const baseText = String(summary || (state === 'success'
    ? 'Health 45 Agents Guard passed.'
    : 'Health 45 Agents Guard blocked this pull request.'));
  const maximum = 140 - prefix.length - receipt.length;
  const trimmed = baseText.length > maximum
    ? `${baseText.slice(0, maximum - 3)}...`
    : baseText;
  return `${prefix}${trimmed}${receipt}`;
}

function collectValidatedChangedFiles(pr, files) {
  const expected = Number(pr?.changed_files);
  if (!Number.isInteger(expected) || expected < 0) {
    throw new Error('Pull request changed-file count is missing or invalid');
  }
  if (!Array.isArray(files) || files.length !== expected) {
    throw new Error(`Pull request changed-file evidence is incomplete (${files?.length ?? 'missing'}/${expected})`);
  }
  const seen = new Set();
  for (const file of files) {
    const filename = typeof file?.filename === 'string' ? file.filename.trim() : '';
    if (!filename || seen.has(filename)) {
      throw new Error('Pull request changed-file evidence is malformed or duplicated');
    }
    const status = typeof file?.status === 'string' ? file.status : '';
    if (!VALID_FILE_STATUSES.has(status)) {
      throw new Error(`Pull request changed-file status is missing or invalid for ${filename}`);
    }
    seen.add(filename);
    if (status === 'renamed') {
      const previous = typeof file.previous_filename === 'string' ? file.previous_filename.trim() : '';
      if (!previous) {
        throw new Error('Renamed file is missing previous_filename');
      }
    }
  }
  return files;
}

function isForkControlPath(filePath) {
  const normalized = String(filePath || '').trim().replace(/^\/+/, '');
  if (!normalized) {
    return false;
  }
  return FORK_CONTROL_FILES.has(normalized) ||
    FORK_CONTROL_PREFIXES.some((prefix) => normalized.startsWith(prefix));
}

function changedForkControlPaths(files) {
  const paths = [];
  for (const file of files || []) {
    const current = typeof file?.filename === 'string' ? file.filename.trim() : '';
    if (current && isForkControlPath(current)) {
      paths.push(current);
    }
    const previous = typeof file?.previous_filename === 'string' ? file.previous_filename.trim() : '';
    if (previous && isForkControlPath(previous)) {
      paths.push(previous);
    }
  }
  return [...new Set(paths)].sort();
}

function collectCurrentHeadApprovals(reviews, headSha) {
  const latestStates = new Map();
  for (const review of reviews || []) {
    if (!review || typeof review !== 'object') {
      continue;
    }
    const login = typeof review.user?.login === 'string'
      ? review.user.login.trim().toLowerCase()
      : '';
    const state = typeof review.state === 'string'
      ? review.state.trim().toUpperCase()
      : '';
    if (!login || !DECISION_REVIEW_STATES.has(state)) {
      continue;
    }
    // Ignore stale or unanchored approvals from earlier commits on fork PRs,
    // while keeping explicit dismissals and blocking decisions effective.
    const commitId = typeof review.commit_id === 'string' ? review.commit_id.trim() : '';
    if (state === 'APPROVED') {
      if (headSha && commitId !== headSha) {
        continue;
      }
      latestStates.set(login, 'APPROVED');
      continue;
    }
    latestStates.set(login, state);
  }
  return new Set(
    [...latestStates.entries()]
      .filter(([, state]) => state === 'APPROVED')
      .map(([login]) => login),
  );
}

function hasForkControlCodeownerApproval({
  controlPaths,
  reviews,
  codeownersContent,
  headSha,
}) {
  if (!Array.isArray(controlPaths) || controlPaths.length === 0) {
    return false;
  }
  const approvedLogins = collectCurrentHeadApprovals(reviews, headSha);
  if (approvedLogins.size === 0) {
    return false;
  }
  const rules = parseCodeowners(codeownersContent || '');
  if (rules.length === 0) {
    return false;
  }
  for (const filePath of controlPaths) {
    const normalizedPath = String(filePath || '').trim().replace(/^\/+/, '');
    if (!normalizedPath) {
      return false;
    }
    let matchedRule = null;
    for (const rule of rules) {
      if (rule.regex.test(normalizedPath)) {
        matchedRule = rule;
      }
    }
    if (!matchedRule) {
      return false;
    }
    const candidates = (matchedRule.owners || [])
      .filter((owner) => typeof owner === 'string' && owner.trim().startsWith('@'))
      .map((owner) => owner.trim().slice(1).toLowerCase())
      .filter((owner) => owner && !owner.includes('/'));
    if (!candidates.some((owner) => approvedLogins.has(owner))) {
      return false;
    }
  }
  return true;
}

function validatePullRequestAttribution({
  pr,
  files,
  labels,
  registryText,
  expectedPrNumber = null,
  expectedHeadSha = '',
  expectedBaseSha = '',
  expectedRepository = '',
  expectedDefaultBranch = '',
  requireDefaultBase = false,
  actor = '',
  requireActor = false,
  expectedLabels = null,
} = {}) {
  if (!pr || typeof pr !== 'object') {
    throw new Error('Pull request attribution is missing');
  }
  const prNumber = Number(pr.number);
  if (!Number.isSafeInteger(prNumber) || prNumber <= 0) {
    throw new Error('Pull request number is missing or invalid');
  }
  if (expectedPrNumber !== null && expectedPrNumber !== undefined && expectedPrNumber !== '') {
    const expectedNum = Number(expectedPrNumber);
    if (!Number.isSafeInteger(expectedNum) || expectedNum <= 0 || prNumber !== expectedNum) {
      throw new Error(`Pull request attribution mismatch (expected #${expectedPrNumber}, got #${prNumber})`);
    }
  }
  if (pr.state !== 'open') {
    throw new Error(`Pull request #${prNumber} is not open (state: ${pr.state || 'unknown'})`);
  }
  const headSha = typeof pr.head?.sha === 'string' ? pr.head.sha.trim() : '';
  const baseSha = typeof pr.base?.sha === 'string' ? pr.base.sha.trim() : '';
  if (!SHA40_REGEX.test(headSha)) {
    throw new Error('Pull request head SHA is missing or invalid');
  }
  if (!SHA40_REGEX.test(baseSha)) {
    throw new Error('Pull request base SHA is missing or invalid');
  }
  if (expectedHeadSha) {
    const normalizedExpectedHead = String(expectedHeadSha).trim();
    if (!SHA40_REGEX.test(normalizedExpectedHead)) {
      throw new Error('Expected head SHA is invalid');
    }
    if (headSha !== normalizedExpectedHead) {
      throw new Error(`PR head has been superseded (expected ${normalizedExpectedHead}, current ${headSha})`);
    }
  }
  if (expectedBaseSha) {
    const normalizedExpectedBase = String(expectedBaseSha).trim();
    if (!SHA40_REGEX.test(normalizedExpectedBase)) {
      throw new Error('Expected base SHA is invalid');
    }
    if (baseSha !== normalizedExpectedBase) {
      throw new Error(`PR base SHA drifted (expected ${normalizedExpectedBase}, current ${baseSha})`);
    }
  }
  const baseRepoName = typeof pr.base?.repo?.full_name === 'string' ? pr.base.repo.full_name.trim() : '';
  const headRepoName = typeof pr.head?.repo?.full_name === 'string' ? pr.head.repo.full_name.trim() : '';
  const baseRepoId = Number(pr.base?.repo?.id);
  const headRepoId = Number(pr.head?.repo?.id);
  const baseRef = typeof pr.base?.ref === 'string' ? pr.base.ref.trim() : '';
  if (!baseRepoName || !Number.isSafeInteger(baseRepoId) || baseRepoId <= 0 || !baseRef) {
    throw new Error('Pull request base repository attribution is incomplete');
  }
  if (!headRepoName || !Number.isSafeInteger(headRepoId) || headRepoId <= 0) {
    throw new Error('Pull request head repository attribution is incomplete');
  }
  if (expectedRepository && baseRepoName.toLowerCase() !== String(expectedRepository).trim().toLowerCase()) {
    throw new Error(`Pull request base repository mismatch (expected ${expectedRepository}, got ${baseRepoName})`);
  }
  if (requireDefaultBase) {
    const defaultBranch = String(expectedDefaultBranch || pr.base?.repo?.default_branch || '').trim();
    if (!defaultBranch || baseRef !== defaultBranch) {
      throw new Error(`PR base is not the trusted default branch (base: ${baseRef || 'missing'})`);
    }
  }
  const authorLogin = typeof pr.user?.login === 'string' ? pr.user.login.trim() : '';
  if (!authorLogin) {
    throw new Error('Pull request author attribution is missing');
  }
  const normalizedActor = typeof actor === 'string' ? actor.trim() : '';
  if (requireActor && !normalizedActor) {
    throw new Error('Event actor attribution is missing');
  }

  collectValidatedChangedFiles(pr, files);

  if (typeof registryText !== 'string' || !registryText.trim()) {
    throw new Error('Trusted base agent registry content is missing');
  }
  const routingLabels = routingLabelsFromRegistry(registryText);
  const policyLabels = policyLabelNames(labels, routingLabels);
  const fingerprint = policyFingerprint(policyLabels);

  if (expectedLabels !== null && expectedLabels !== undefined) {
    const expectedPolicy = policyLabelNames(expectedLabels, routingLabels);
    const expectedFingerprint = policyFingerprint(expectedPolicy);
    if (expectedFingerprint !== fingerprint) {
      throw new Error('PR policy labels changed before evaluation; stale input rejected');
    }
  }

  const eligible = policyLabels.some((label) => routingLabels.has(label));
  const currentLabels = labels.map((label) => label.name).sort();
  return {
    prNumber,
    headSha,
    baseSha,
    baseRef,
    repository: baseRepoName,
    headRepository: headRepoName,
    sameRepository: baseRepoId === headRepoId && baseRepoName.toLowerCase() === headRepoName.toLowerCase(),
    authorLogin,
    authorAssociation: typeof pr.author_association === 'string' ? pr.author_association : '',
    actor: normalizedActor,
    routingLabels,
    currentLabels,
    policyLabels,
    policyFingerprint: fingerprint,
    eligible,
  };
}

function evaluatePullRequestAttribution({
  pr,
  files,
  labels,
  reviews = [],
  codeownersContent = '',
  registryText,
  expectedPrNumber = null,
  expectedHeadSha = '',
  expectedBaseSha = '',
  expectedRepository = '',
  expectedDefaultBranch = '',
  requireDefaultBase = false,
  actor = '',
  requireActor = false,
  expectedLabels = null,
  protectedPaths = DEFAULT_PROTECTED_PATHS,
  labelName = PERMISSION_LABEL,
  marker = DEFAULT_MARKER,
} = {}) {
  const attribution = validatePullRequestAttribution({
    pr,
    files,
    labels,
    registryText,
    expectedPrNumber,
    expectedHeadSha,
    expectedBaseSha,
    expectedRepository,
    expectedDefaultBranch,
    requireDefaultBase,
    actor,
    requireActor,
    expectedLabels,
  });

  const evaluation = evaluateGuard({
    files,
    labels,
    reviews,
    codeownersContent,
    protectedPaths,
    labelName,
    authorLogin: attribution.authorLogin,
    authorAssociation: attribution.authorAssociation,
    marker,
    repository: attribution.repository,
  });

  const forkControlPaths = attribution.sameRepository ? [] : changedForkControlPaths(files);
  let blocked = Boolean(evaluation.blocked);
  const failureReasons = Array.isArray(evaluation.failureReasons)
    ? [...evaluation.failureReasons]
    : [];
  let summary = evaluation.summary;

  if (!blocked && forkControlPaths.length > 0) {
    const approved = hasForkControlCodeownerApproval({
      controlPaths: forkControlPaths,
      reviews,
      codeownersContent,
      headSha: attribution.headSha,
    });
    if (!approved) {
      blocked = true;
      const reason = `Fork control-surface changes require current-head CODEOWNER approval (${forkControlPaths.join(', ')}).`;
      failureReasons.push(reason);
      summary = 'Fork control-surface changes require current-head CODEOWNER approval.';
    }
  }

  const state = blocked ? 'failure' : 'success';
  const description = formatPolicyReceipt({
    prNumber: attribution.prNumber,
    state,
    summary,
    policyLabels: attribution.policyLabels,
  });

  return {
    attribution: {
      repository: attribution.repository,
      headRepository: attribution.headRepository,
      sameRepository: attribution.sameRepository,
      prNumber: attribution.prNumber,
      headSha: attribution.headSha,
      baseRef: attribution.baseRef,
      baseSha: attribution.baseSha,
      authorLogin: attribution.authorLogin,
      authorAssociation: attribution.authorAssociation,
      actor: attribution.actor,
      currentLabels: attribution.currentLabels,
      policyLabels: attribution.policyLabels,
      policyFingerprint: attribution.policyFingerprint,
    },
    eligible: attribution.eligible,
    blocked,
    state,
    description,
    policyLabels: attribution.policyLabels,
    policyFingerprint: attribution.policyFingerprint,
    forkControlPaths,
    evaluation: {
      ...evaluation,
      blocked,
      failureReasons,
      summary,
    },
  };
}

async function paginateWithClient(retry, method, params) {
  return retry.paginateWithRetry(method, { ...params, per_page: 100 });
}

async function evaluatePullRequestFromGitHub({
  github,
  core = null,
  owner,
  repo,
  prNumber,
  expectedHeadSha = '',
  expectedBaseSha = '',
  expectedDefaultBranch = '',
  requireDefaultBase = false,
  actor = '',
  requireActor = false,
  expectedLabels = null,
  protectedPaths = DEFAULT_PROTECTED_PATHS,
  labelName = PERMISSION_LABEL,
  marker = DEFAULT_MARKER,
} = {}) {
  if (!github?.rest?.pulls?.get || !github?.rest?.pulls?.listFiles ||
      !github?.rest?.pulls?.listReviews || !github?.rest?.issues?.listLabelsOnIssue ||
      !github?.rest?.repos?.getContent) {
    throw new Error('Authoritative GitHub REST client is incomplete');
  }
  const normalizedOwner = String(owner || '').trim();
  const normalizedRepo = String(repo || '').trim();
  const num = Number(prNumber);
  if (!normalizedOwner || !normalizedRepo) {
    throw new Error('Repository owner and name are required');
  }
  if (!Number.isSafeInteger(num) || num <= 0) {
    throw new Error('Pull request number is missing or invalid');
  }
  if (expectedHeadSha && !SHA40_REGEX.test(String(expectedHeadSha).trim())) {
    throw new Error('Expected head SHA is invalid');
  }
  if (expectedBaseSha && !SHA40_REGEX.test(String(expectedBaseSha).trim())) {
    throw new Error('Expected base SHA is invalid');
  }

  // Use workflow token only (env: {}) so read-only evaluation never rotates
  // into pooled secrets while retaining bounded retry/backoff.
  const { createTokenAwareRetry } = require('./github-api-with-retry.js');
  const retry = await createTokenAwareRetry({
    github,
    core,
    env: {},
    task: 'agents-guard-readonly-evaluation',
  });
  const api = retry.github;

  const expectedRepository = `${normalizedOwner}/${normalizedRepo}`;
  const pr = (await retry.withRetry((client) => client.rest.pulls.get({
    owner: normalizedOwner,
    repo: normalizedRepo,
    pull_number: num,
  }))).data;

  // Fail fast on closed, superseded, or unattributed PRs before paginating.
  if (!pr || pr.state !== 'open') {
    throw new Error(`Pull request #${num} is not open (state: ${pr?.state || 'unknown'})`);
  }
  if (expectedHeadSha && pr.head?.sha !== String(expectedHeadSha).trim()) {
    throw new Error(`PR head has been superseded (expected ${expectedHeadSha}, current ${pr.head?.sha || 'missing'})`);
  }
  if (expectedBaseSha && pr.base?.sha !== String(expectedBaseSha).trim()) {
    throw new Error(`PR base SHA drifted (expected ${expectedBaseSha}, current ${pr.base?.sha || 'missing'})`);
  }
  const baseRefSha = pr.base?.sha;
  if (!SHA40_REGEX.test(baseRefSha || '')) {
    throw new Error('Pull request base SHA is missing or invalid');
  }

  const [files, labels, reviews] = await Promise.all([
    paginateWithClient(retry, api.rest.pulls.listFiles, {
      owner: normalizedOwner,
      repo: normalizedRepo,
      pull_number: num,
    }),
    paginateWithClient(retry, api.rest.issues.listLabelsOnIssue, {
      owner: normalizedOwner,
      repo: normalizedRepo,
      issue_number: num,
    }),
    paginateWithClient(retry, api.rest.pulls.listReviews, {
      owner: normalizedOwner,
      repo: normalizedRepo,
      pull_number: num,
    }),
  ]);

  const registryResponse = (await retry.withRetry((client) => client.rest.repos.getContent({
    owner: normalizedOwner,
    repo: normalizedRepo,
    path: '.github/agents/registry.yml',
    ref: baseRefSha,
  }))).data;
  if (Array.isArray(registryResponse) || registryResponse?.type !== 'file' || registryResponse?.encoding !== 'base64') {
    throw new Error('Agent registry evidence is incomplete');
  }
  const registryText = Buffer.from(registryResponse.content || '', 'base64').toString('utf8');

  let codeownersContent = '';
  try {
    const codeownersResponse = (await retry.withRetry((client) => client.rest.repos.getContent({
      owner: normalizedOwner,
      repo: normalizedRepo,
      path: '.github/CODEOWNERS',
      ref: baseRefSha,
    }))).data;
    if (!Array.isArray(codeownersResponse) && codeownersResponse?.type === 'file') {
      const encoding = codeownersResponse.encoding || 'base64';
      codeownersContent = Buffer.from(codeownersResponse.content || '', encoding).toString('utf8');
    }
  } catch (error) {
    const status = Number(error?.status || error?.response?.status || 0);
    if (status !== 404) {
      throw error;
    }
  }

  const evaluated = evaluatePullRequestAttribution({
    pr,
    files,
    labels,
    reviews,
    codeownersContent,
    registryText,
    expectedPrNumber: num,
    expectedHeadSha: expectedHeadSha || pr.head.sha,
    expectedBaseSha: expectedBaseSha || baseRefSha,
    expectedRepository,
    expectedDefaultBranch,
    requireDefaultBase,
    actor,
    requireActor,
    expectedLabels,
    protectedPaths,
    labelName,
    marker,
  });

  // Re-read PR and current labels after evaluation to reject mid-flight drift.
  const [freshPr, freshLabels] = await Promise.all([
    retry.withRetry((client) => client.rest.pulls.get({
      owner: normalizedOwner,
      repo: normalizedRepo,
      pull_number: num,
    })).then((response) => response.data),
    paginateWithClient(retry, api.rest.issues.listLabelsOnIssue, {
      owner: normalizedOwner,
      repo: normalizedRepo,
      issue_number: num,
    }),
  ]);

  if (!freshPr || freshPr.state !== 'open' ||
      freshPr.head?.sha !== evaluated.attribution.headSha ||
      freshPr.base?.sha !== evaluated.attribution.baseSha ||
      freshPr.base?.ref !== evaluated.attribution.baseRef ||
      Number(freshPr.changed_files) !== Number(pr.changed_files)) {
    throw new Error('PR binding changed during evaluation; stale result rejected');
  }
  const freshRouting = routingLabelsFromRegistry(registryText);
  const freshPolicyLabels = policyLabelNames(freshLabels, freshRouting);
  if (policyFingerprint(freshPolicyLabels) !== evaluated.policyFingerprint) {
    throw new Error('PR policy labels changed during evaluation; stale result rejected');
  }

  return {
    ...evaluated,
    readOnly: true,
    _changedFilesCount: Number(pr.changed_files),
    _registryText: registryText,
    _codeownersContent: codeownersContent,
    _files: files,
  };
}

function hasCurrentPolicyReceipt(description, prNumber, fingerprint) {
  return typeof description === 'string' &&
    description.startsWith(`[guard-pr:${Number(prNumber)}] `) &&
    description.endsWith(` [guard-policy-sha256:${fingerprint}]`);
}

async function publishPullRequestGuardStatusFromGitHub({
  github,
  core = null,
  owner,
  repo,
  prNumber,
  expectedHeadSha,
  actor = '',
  requireActor = true,
  runId,
  runAttempt = process.env.GITHUB_RUN_ATTEMPT,
  serverUrl = 'https://github.com',
  protectedPaths = DEFAULT_PROTECTED_PATHS,
  labelName = PERMISSION_LABEL,
  marker = DEFAULT_MARKER,
} = {}) {
  const normalizedExpectedHead = String(expectedHeadSha || '').trim();
  if (!SHA40_REGEX.test(normalizedExpectedHead)) {
    throw new Error('Expected 40-character head SHA is required for trusted status publication');
  }
  const normalizedRunId = Number(runId);
  if (!Number.isSafeInteger(normalizedRunId) || normalizedRunId <= 0) {
    throw new Error('Publisher workflow run ID is missing or invalid');
  }
  const normalizedAttempt = Number(runAttempt);
  if (!Number.isInteger(normalizedAttempt) || normalizedAttempt < 1) {
    throw new Error('Publisher run attempt is missing or invalid');
  }
  if (!github?.rest?.repos?.createCommitStatus || !github?.rest?.repos?.listCommitStatusesForRef) {
    throw new Error('GitHub commit status REST API is incomplete');
  }

  const evaluated = await evaluatePullRequestFromGitHub({
    github,
    core,
    owner,
    repo,
    prNumber,
    expectedHeadSha: normalizedExpectedHead,
    actor,
    requireActor,
    protectedPaths,
    labelName,
    marker,
  });

  const normalizedOwner = String(owner || '').trim();
  const normalizedRepo = String(repo || '').trim();
  const normalizedServerUrl = String(serverUrl || 'https://github.com').replace(/\/+$/, '');
  const targetUrl = `${normalizedServerUrl}/${normalizedOwner}/${normalizedRepo}/actions/runs/${normalizedRunId}`;

  const { createTokenAwareRetry } = require('./github-api-with-retry.js');
  const retry = await createTokenAwareRetry({
    github,
    core,
    env: {},
    task: 'agents-guard-dispatch-status-publication',
  });
  const api = retry.github;

  const statuses = await paginateWithClient(retry, api.rest.repos.listCommitStatusesForRef, {
    owner: normalizedOwner,
    repo: normalizedRepo,
    ref: evaluated.attribution.headSha,
  });
  if (!Array.isArray(statuses)) {
    throw new Error('Exact-head status inventory is incomplete');
  }
  const current = statuses.find((status) => status?.context === GUARD_CONTEXT);

  let targetState = evaluated.state;
  let targetDescription = evaluated.description;

  if (!evaluated.eligible) {
    if (current?.state === 'success') {
      if (hasCurrentPolicyReceipt(current.description, evaluated.attribution.prNumber, evaluated.policyFingerprint)) {
        if (core?.info) {
          core.info('Ineligible dispatch: preserving policy-bound exact-head success.');
        }
        return { ...evaluated, readOnly: false, published: false, state: 'skipped', description: 'Ineligible dispatch preserved current receipt' };
      }
      targetState = 'failure';
      targetDescription = formatPolicyReceipt({
        prNumber: evaluated.attribution.prNumber,
        state: 'failure',
        summary: 'Health 45 Agents Guard policy changed; fresh evaluation required.',
      });
    } else {
      if (core?.info) {
        core.info(current
          ? 'Ineligible dispatch: preserving existing non-success exact-head guard verdict.'
          : 'Ineligible dispatch: leaving absent exact-head guard verdict absent.');
      }
      return {
        ...evaluated,
        readOnly: false,
        published: false,
        state: 'skipped',
        description: current ? 'Ineligible dispatch preserved non-success verdict' : 'Ineligible dispatch left absent verdict absent',
      };
    }
  }

  // Re-verify open PR binding, current policy labels, and approvals immediately before write.
  const [finalPr, finalLabels, finalReviews] = await Promise.all([
    retry.withRetry((client) => client.rest.pulls.get({
      owner: normalizedOwner,
      repo: normalizedRepo,
      pull_number: evaluated.attribution.prNumber,
    })).then((response) => response.data),
    paginateWithClient(retry, api.rest.issues.listLabelsOnIssue, {
      owner: normalizedOwner,
      repo: normalizedRepo,
      issue_number: evaluated.attribution.prNumber,
    }),
    paginateWithClient(retry, api.rest.pulls.listReviews, {
      owner: normalizedOwner,
      repo: normalizedRepo,
      pull_number: evaluated.attribution.prNumber,
    }),
  ]);
  if (!finalPr || finalPr.state !== 'open' ||
      finalPr.head?.sha !== evaluated.attribution.headSha ||
      finalPr.base?.sha !== evaluated.attribution.baseSha ||
      finalPr.base?.ref !== evaluated.attribution.baseRef ||
      Number(finalPr.changed_files) !== evaluated._changedFilesCount) {
    throw new Error('PR binding changed before trusted status publication; stale result rejected');
  }
  const finalRouting = routingLabelsFromRegistry(evaluated._registryText);
  const finalPolicyLabels = policyLabelNames(finalLabels, finalRouting);
  if (policyFingerprint(finalPolicyLabels) !== evaluated.policyFingerprint) {
    throw new Error('PR policy labels changed before trusted status publication; stale result rejected');
  }
  if (evaluated.eligible && targetState === 'success') {
    const finalGuard = evaluateGuard({
      files: evaluated._files,
      labels: finalLabels,
      reviews: finalReviews,
      codeownersContent: evaluated._codeownersContent,
      protectedPaths,
      labelName,
      authorLogin: evaluated.attribution.authorLogin,
      authorAssociation: evaluated.attribution.authorAssociation,
      marker,
      repository: evaluated.attribution.repository,
    });
    if (finalGuard.blocked) {
      throw new Error('PR approval changed before trusted status publication; stale result rejected');
    }
    if (evaluated.forkControlPaths.length > 0 && !hasForkControlCodeownerApproval({
      controlPaths: evaluated.forkControlPaths,
      reviews: finalReviews,
      codeownersContent: evaluated._codeownersContent,
      headSha: evaluated.attribution.headSha,
    })) {
      throw new Error('Fork control-surface CODEOWNER approval changed before trusted status publication; stale result rejected');
    }
  }

  if (current?.state === targetState &&
      current?.description === targetDescription &&
      current?.target_url === targetUrl) {
    if (core?.info) {
      core.info(`Agents Guard status already ${targetState} for ${evaluated.attribution.headSha}; no write needed.`);
    }
    return {
      ...evaluated,
      readOnly: false,
      published: false,
      state: targetState,
      description: targetDescription,
    };
  }

  const published = await retry.withRetry((client) => client.rest.repos.createCommitStatus({
    owner: normalizedOwner,
    repo: normalizedRepo,
    sha: evaluated.attribution.headSha,
    state: targetState,
    context: GUARD_CONTEXT,
    description: targetDescription,
    target_url: targetUrl,
  }), { maxRetries: 0 });

  const receipt = {
    schema: 'agents-guard-dispatch-status/v1',
    repository: `${normalizedOwner}/${normalizedRepo}`,
    head: evaluated.attribution.headSha,
    pr: evaluated.attribution.prNumber,
    same_repository: evaluated.attribution.sameRepository,
    actor: evaluated.attribution.actor,
    policy_sha256: evaluated.policyFingerprint,
    state: targetState,
    publisher_run_id: normalizedRunId,
    publisher_run_attempt: normalizedAttempt,
    status_id: published?.data?.id ?? null,
  };
  if (core?.info) {
    core.info(`AGENTS_GUARD_DISPATCH_STATUS_RECEIPT=${JSON.stringify(receipt)}`);
  }
  return {
    ...evaluated,
    readOnly: false,
    published: true,
    state: targetState,
    description: targetDescription,
    statusId: receipt.status_id,
    receipt,
  };
}

module.exports = {
  GUARD_CONTEXT,
  PERMISSION_LABEL,
  FORK_CONTROL_PREFIXES,
  FORK_CONTROL_FILES,
  routingLabelsFromRegistry,
  policyLabelNames,
  policyFingerprint,
  formatPolicyReceipt,
  collectValidatedChangedFiles,
  isForkControlPath,
  changedForkControlPaths,
  hasForkControlCodeownerApproval,
  validatePullRequestAttribution,
  evaluatePullRequestAttribution,
  evaluatePullRequestFromGitHub,
  publishPullRequestGuardStatusFromGitHub,
};
