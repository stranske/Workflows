// @ts-check
//
// Dependency repair provenance contract.
//
// Clean Renovate/Dependabot pull requests remain bot-owned. When a coding
// agent needs to repair a dependency failure, the repair moves to an
// agent-owned promotion PR whose first commit reproduces the selected bot
// dependency delta. Later commits may contain the repair. This module checks
// both sides of that boundary without executing code from the pull request.

const childProcess = require('child_process');
const path = require('path');

const PROMOTION_MARKER = 'dependency-repair-promotion:v1';
const PROMOTION_LABEL = 'dependency:repair-promotion';
const PROMOTION_SOURCE_LABELS = new Set([
  'workflow:source-dependabot',
  'workflow_source_dependabot',
]);
const PROMOTION_RELEVANT_LABELS = new Set([
  PROMOTION_LABEL,
  ...PROMOTION_SOURCE_LABELS,
]);
const DEPENDENCY_BOT_LOGINS = new Set([
  'renovate[bot]',
  'app/renovate',
  'dependabot[bot]',
  'app/dependabot',
]);
const GENERATED_BOT_LOGINS = new Set(['github-actions[bot]', 'app/github-actions']);
const GENERATED_COMMIT_SUBJECTS = [
  /^chore\(deps\): (?:refresh|regenerate|update) (?:the )?(?:dependency )?lockfiles?$/i,
  /^chore\(deps\): (?:refresh|regenerate|update) requirements(?:-dev)?\.lock$/i,
];
const GENERATED_PATHS = [
  /^(?:.+\/)?requirements(?:-dev)?\.lock$/,
  /^(?:.+\/)?(?:uv|poetry|pdm)\.lock$/,
  /^(?:.+\/)?(?:package-lock\.json|pnpm-lock\.yaml|yarn\.lock)$/,
  /^(?:.+\/)?(?:Cargo|Gemfile)\.lock$/,
];

function normalizeLogin(value) {
  return String(value || '').trim().toLowerCase();
}

function isDependencyBotLogin(value) {
  return DEPENDENCY_BOT_LOGINS.has(normalizeLogin(value));
}

function isDependencyBotPullRequest(pr) {
  const pull = pr || {};
  const author = normalizeLogin(pull.user?.login || pull.authorLogin || pull.author);
  const headRef = String(pull.head?.ref || pull.headRef || '').toLowerCase();
  return (
    isDependencyBotLogin(author) ||
    headRef.startsWith('renovate/') ||
    headRef.startsWith('dependabot/')
  );
}

function commitSubject(commit = {}) {
  return String(commit.commit?.message || commit.message || '').split(/\r?\n/, 1)[0].trim();
}

function commitLogins(commit = {}) {
  return new Set(
    [
      commit.author?.login,
      commit.committer?.login,
      commit.authorLogin,
      commit.committerLogin,
    ]
      .map(normalizeLogin)
      .filter(Boolean),
  );
}

function isGeneratedPath(filePath) {
  return GENERATED_PATHS.some((pattern) => pattern.test(String(filePath || '')));
}

function classifyCommit(commit = {}, files = []) {
  const logins = commitLogins(commit);
  if ([...logins].some(isDependencyBotLogin)) {
    return { kind: 'dependency-bot', reason: 'dependency bot identity' };
  }

  const generatedIdentity = [...logins].some((login) => GENERATED_BOT_LOGINS.has(login));
  const generatedSubject = GENERATED_COMMIT_SUBJECTS.some((pattern) =>
    pattern.test(commitSubject(commit)),
  );
  const paths = (files || [])
    .map((file) => (typeof file === 'string' ? file : file.filename))
    .filter(Boolean);
  const generatedFilesOnly = paths.length > 0 && paths.every(isGeneratedPath);

  if (generatedIdentity && generatedSubject && generatedFilesOnly) {
    return {
      kind: 'generated-maintenance',
      reason: 'strict lockfile regeneration signature',
    };
  }

  return {
    kind: 'unclassified',
    reason: 'commit is neither dependency-bot-authored nor strict generated lockfile maintenance',
  };
}

function buildPromotionMarker(metadata) {
  return `<!-- ${PROMOTION_MARKER} ${JSON.stringify(metadata)} -->`;
}

function parsePromotionMarker(body) {
  const source = String(body || '');
  const escaped = PROMOTION_MARKER.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const match = source.match(new RegExp(`<!--\\s*${escaped}\\s+(\\{[^\\n]*\\})\\s*-->`));
  if (!match) {
    return null;
  }
  try {
    return JSON.parse(match[1]);
  } catch (error) {
    return { parseError: error.message };
  }
}

function validateMarker(metadata) {
  const errors = [];
  if (!metadata || metadata.parseError) {
    return [metadata?.parseError || 'promotion marker is missing'];
  }
  if (!Number.isInteger(Number(metadata.source_pr)) || Number(metadata.source_pr) <= 0) {
    errors.push('source_pr must be a positive pull request number');
  }
  for (const field of [
    'source_base_sha',
    'source_head_sha',
    'promotion_base_sha',
  ]) {
    if (!/^[0-9a-f]{40}$/i.test(String(metadata[field] || ''))) {
      errors.push(`${field} must be a full 40-character commit SHA`);
    }
  }
  return errors;
}

function runGit(repoPath, args, { input = undefined, allowFailure = false } = {}) {
  const result = childProcess.spawnSync('git', ['-C', repoPath, ...args], {
    encoding: 'utf8',
    input,
    maxBuffer: 20 * 1024 * 1024,
  });
  if (result.status !== 0 && !allowFailure) {
    throw new Error(
      `git ${args.join(' ')} failed: ${(result.stderr || result.stdout || '').trim()}`,
    );
  }
  return result;
}

function patchId(repoPath, baseSha, headSha) {
  const diff = runGit(repoPath, [
    'diff',
    '--binary',
    '--full-index',
    '--no-ext-diff',
    baseSha,
    headSha,
    '--',
  ]).stdout;
  if (!diff.trim()) {
    return '';
  }
  const result = runGit(repoPath, ['patch-id', '--stable'], { input: diff });
  return String(result.stdout || '').trim().split(/\s+/, 1)[0];
}

function changedPaths(repoPath, baseSha, headSha) {
  const output = runGit(repoPath, [
    'diff',
    '--name-only',
    '-z',
    baseSha,
    headSha,
    '--',
  ]).stdout;
  return output.split('\0').filter(Boolean).sort();
}

function sameStringArray(left, right) {
  return (
    left.length === right.length &&
    left.every((value, index) => value === right[index])
  );
}

function normalizeCommitSha(value) {
  const sha = String(value || '').trim().toLowerCase();
  return /^[0-9a-f]{40}$/.test(sha) ? sha : '';
}

function pullAuthorLogin(pull = {}) {
  return normalizeLogin(pull?.user?.login || pull?.authorLogin || pull?.author);
}

function pullHeadRef(pull = {}) {
  return String(pull?.head?.ref || pull?.headRef || '').trim();
}

function pullBaseRef(pull = {}) {
  return String(pull?.base?.ref || pull?.baseRef || '').trim();
}

function pullHeadRepoFullName(pull = {}) {
  if (pull?.head && Object.prototype.hasOwnProperty.call(pull.head, 'repo')) {
    return {
      present: true,
      value: normalizeLogin(pull.head.repo?.full_name),
    };
  }
  if (pull && Object.prototype.hasOwnProperty.call(pull, 'headRepoFullName')) {
    return {
      present: true,
      value: normalizeLogin(pull.headRepoFullName),
    };
  }
  return { present: false, value: '' };
}

function extractCommitCount(pull = {}) {
  if (!pull || pull.commits === undefined || pull.commits === null || pull.commits === '') {
    return { present: false, value: null, valid: true };
  }
  const count = Number(pull.commits);
  const valid = Number.isInteger(count) && count > 0;
  return { present: true, value: valid ? count : null, valid };
}

function extractPromotionLabels(labels) {
  if (!Array.isArray(labels)) {
    return null;
  }
  const names = labels
    .map((entry) => normalizeLogin(typeof entry === 'string' ? entry : entry?.name))
    .filter((name) => PROMOTION_RELEVANT_LABELS.has(name));
  return [...new Set(names)].sort();
}

function hasPromotionTrustLabels(labels) {
  const names = extractPromotionLabels(labels);
  if (names === null) {
    return false;
  }
  return (
    names.includes(PROMOTION_LABEL) &&
    names.some((name) => PROMOTION_SOURCE_LABELS.has(name))
  );
}

function canonicalizeJson(value) {
  if (Array.isArray(value)) {
    return value.map(canonicalizeJson);
  }
  if (value && typeof value === 'object') {
    const sorted = {};
    for (const key of Object.keys(value).sort()) {
      sorted[key] = canonicalizeJson(value[key]);
    }
    return sorted;
  }
  return value;
}

function extractPromotionMarkerRaw(body) {
  const source = String(body || '');
  const escaped = PROMOTION_MARKER.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const match = source.match(new RegExp(`<!--\\s*${escaped}\\s+(\\{[^\\n]*\\})\\s*-->`));
  return match ? match[0] : '';
}

function canonicalPromotionMarkerKey(body) {
  const parsed = parsePromotionMarker(body);
  if (parsed === null) {
    return 'none';
  }
  if (parsed.parseError) {
    return `malformed:${extractPromotionMarkerRaw(body)}`;
  }
  return `json:${JSON.stringify(canonicalizeJson(parsed))}`;
}

function resolveCheckoutHeadSha(repoPath) {
  if (!String(repoPath || '').trim()) {
    return '';
  }
  const result = runGit(repoPath, ['rev-parse', '--verify', 'HEAD^{commit}'], {
    allowFailure: true,
  });
  if (result.error || result.status !== 0) {
    return '';
  }
  return normalizeCommitSha(String(result.stdout || '').trim());
}

function bindPullRequestEvaluationScope({
  eventPull = {},
  livePull = {},
  checkoutHeadSha,
  repoPath = '',
  requireCheckoutHead,
} = {}) {
  const errors = [];
  const eventNumber = Number(eventPull.number);
  const liveNumber = Number(livePull.number);
  const eventHeadSha = normalizeCommitSha(eventPull.head?.sha);
  const liveHeadSha = normalizeCommitSha(livePull.head?.sha);
  const hasRepoPath = Boolean(String(repoPath || '').trim());
  const mustRequireCheckout =
    requireCheckoutHead !== undefined ? Boolean(requireCheckoutHead) : hasRepoPath;
  const rawCheckoutHead =
    checkoutHeadSha !== undefined
      ? String(checkoutHeadSha || '').trim()
      : hasRepoPath
        ? resolveCheckoutHeadSha(repoPath)
        : '';
  const checkoutHead = normalizeCommitSha(rawCheckoutHead);

  if (!Number.isInteger(eventNumber) || eventNumber <= 0) {
    errors.push('event pull request number is missing');
  }
  if (!eventHeadSha) {
    errors.push('event pull request head SHA is missing');
  }
  if (!Number.isInteger(liveNumber) || liveNumber <= 0) {
    errors.push('live pull request number is missing');
  } else if (Number.isInteger(eventNumber) && eventNumber > 0 && eventNumber !== liveNumber) {
    errors.push('live pull request number does not match the triggering event');
  }
  if (!liveHeadSha) {
    errors.push('live pull request head SHA is missing');
  } else if (eventHeadSha && liveHeadSha !== eventHeadSha) {
    errors.push('live pull request head moved after the triggering event');
  }

  if (mustRequireCheckout) {
    if (!checkoutHead) {
      errors.push('subject checkout HEAD is missing or unresolvable');
    } else if (eventHeadSha && checkoutHead !== eventHeadSha) {
      errors.push('subject checkout does not match the triggering pull request head');
    }
  } else if (rawCheckoutHead) {
    if (!checkoutHead) {
      errors.push('subject checkout HEAD is invalid');
    } else if (eventHeadSha && checkoutHead !== eventHeadSha) {
      errors.push('subject checkout does not match the triggering pull request head');
    }
  }

  const eventHeadRef = pullHeadRef(eventPull);
  const liveHeadRef = pullHeadRef(livePull);
  if (eventHeadRef && eventHeadRef !== liveHeadRef) {
    errors.push('live pull request head branch changed after the triggering event');
  }

  const eventBaseRef = pullBaseRef(eventPull);
  const liveBaseRef = pullBaseRef(livePull);
  if (eventBaseRef && liveBaseRef && eventBaseRef !== liveBaseRef) {
    errors.push('live pull request base branch changed after the triggering event');
  }

  const eventHeadRepo = pullHeadRepoFullName(eventPull);
  const liveHeadRepo = pullHeadRepoFullName(livePull);
  if (eventHeadRepo.present && liveHeadRepo.present && eventHeadRepo.value !== liveHeadRepo.value) {
    errors.push('live pull request head repository changed after the triggering event');
  }

  const eventAuthor = pullAuthorLogin(eventPull);
  const liveAuthor = pullAuthorLogin(livePull);
  if (eventAuthor && liveAuthor && eventAuthor !== liveAuthor) {
    errors.push('live pull request author changed after the triggering event');
  }

  const eventCommitCount = extractCommitCount(eventPull);
  const liveCommitCount = extractCommitCount(livePull);
  if (liveCommitCount.present && !liveCommitCount.valid) {
    errors.push('live pull request commit count is invalid');
  } else if (
    eventCommitCount.present &&
    liveCommitCount.present &&
    eventCommitCount.valid &&
    eventCommitCount.value !== liveCommitCount.value
  ) {
    errors.push('live pull request commit count changed after the triggering event');
  }

  if (
    eventPull.body !== undefined &&
    livePull.body !== undefined &&
    canonicalPromotionMarkerKey(eventPull.body) !== canonicalPromotionMarkerKey(livePull.body)
  ) {
    errors.push('live pull request promotion marker changed after the triggering event');
  }

  const eventPromoLabels = extractPromotionLabels(eventPull.labels);
  const livePromoLabels = extractPromotionLabels(livePull.labels);
  if (
    eventPromoLabels !== null &&
    livePromoLabels !== null &&
    !sameStringArray(eventPromoLabels, livePromoLabels)
  ) {
    errors.push('live pull request promotion labels changed after the triggering event');
  }

  const boundHeadSha = errors.length === 0 ? liveHeadSha : '';
  return {
    errors,
    boundHeadSha,
    eventHeadSha,
    liveHeadSha,
    checkoutHeadSha: checkoutHead,
    eventNumber,
    liveNumber,
  };
}

function validatePullRequestSnapshotConsistency({
  initialPull = {},
  finalPull = {},
  boundHeadSha = '',
  repository = '',
  evaluatedCommitCount = null,
  isPromotion = false,
} = {}) {
  const errors = [];
  const expectedNumber = Number(initialPull.number);
  const finalNumber = Number(finalPull?.number);
  const expectedHeadSha = normalizeCommitSha(boundHeadSha || initialPull.head?.sha);
  const finalHeadSha = normalizeCommitSha(finalPull?.head?.sha);

  if (!Number.isInteger(finalNumber) || finalNumber <= 0 || finalNumber !== expectedNumber) {
    errors.push('re-read pull request number does not match the evaluated pull request');
  }
  if (!finalHeadSha) {
    errors.push('re-read pull request head SHA is missing');
  } else if (expectedHeadSha && finalHeadSha !== expectedHeadSha) {
    errors.push('live pull request head moved during provenance evaluation');
  }

  if (pullHeadRef(initialPull) !== pullHeadRef(finalPull)) {
    errors.push('live pull request head branch changed during provenance evaluation');
  }

  const initialHeadRepo = pullHeadRepoFullName(initialPull);
  const finalHeadRepo = pullHeadRepoFullName(finalPull);
  if (
    initialHeadRepo.present !== finalHeadRepo.present ||
    initialHeadRepo.value !== finalHeadRepo.value
  ) {
    errors.push('live pull request head repository changed during provenance evaluation');
  }

  if (pullBaseRef(initialPull) !== pullBaseRef(finalPull)) {
    errors.push('live pull request base branch changed during provenance evaluation');
  }

  if (pullAuthorLogin(initialPull) !== pullAuthorLogin(finalPull)) {
    errors.push('live pull request author changed during provenance evaluation');
  }

  if (isDependencyBotPullRequest(initialPull) !== isDependencyBotPullRequest(finalPull)) {
    errors.push('live pull request dependency-bot ownership changed during provenance evaluation');
  }

  const markerChanged =
    canonicalPromotionMarkerKey(initialPull.body) !== canonicalPromotionMarkerKey(finalPull?.body);
  if (markerChanged) {
    errors.push('live pull request promotion marker changed during provenance evaluation');
  }

  const initialPromoLabels = extractPromotionLabels(initialPull.labels);
  const finalPromoLabels = extractPromotionLabels(finalPull?.labels);
  if (
    (initialPromoLabels === null) !== (finalPromoLabels === null) ||
    (initialPromoLabels !== null &&
      finalPromoLabels !== null &&
      !sameStringArray(initialPromoLabels, finalPromoLabels))
  ) {
    errors.push('live pull request promotion labels changed during provenance evaluation');
  }

  const initialCommitCount = extractCommitCount(initialPull);
  const finalCommitCount = extractCommitCount(finalPull);
  if (finalCommitCount.present && !finalCommitCount.valid) {
    errors.push('re-read pull request commit count is invalid');
  } else if (initialCommitCount.present && !finalCommitCount.present) {
    errors.push('re-read pull request commit count is missing');
  } else if (
    initialCommitCount.present &&
    finalCommitCount.present &&
    initialCommitCount.value !== finalCommitCount.value
  ) {
    errors.push('live pull request commit count changed during provenance evaluation');
  } else if (
    finalCommitCount.present &&
    Number.isInteger(evaluatedCommitCount) &&
    finalCommitCount.value !== evaluatedCommitCount
  ) {
    errors.push(
      `evaluated commit list length (${evaluatedCommitCount}) does not match re-read pull request commit count (${finalCommitCount.value})`,
    );
  }

  const initialState = normalizeLogin(initialPull.state);
  const finalState = normalizeLogin(finalPull?.state);
  if (initialState && finalState && initialState !== finalState) {
    errors.push('live pull request state changed during provenance evaluation');
  }

  if (isPromotion) {
    if (isDependencyBotPullRequest(finalPull)) {
      errors.push('re-read promotion PR is dependency-bot-owned');
    }
    if (!pullHeadRef(finalPull).startsWith('agent/deps-repair-')) {
      errors.push('re-read promotion branch must start with agent/deps-repair-');
    }
    if (finalHeadRepo.present && repository && finalHeadRepo.value !== normalizeLogin(repository)) {
      errors.push('re-read promotion PR head repository must match the base repository');
    }
    if (finalPromoLabels !== null && !hasPromotionTrustLabels(finalPull.labels)) {
      errors.push('re-read promotion PR is missing required promotion trust labels');
    }
    if (!markerChanged) {
      const finalMarkerErrors = validateMarker(parsePromotionMarker(finalPull?.body || ''));
      errors.push(...finalMarkerErrors);
    }
  }

  return errors;
}

function validatePullCommitSequence(commits, boundHeadSha, { expectedCommitCount } = {}) {
  const errors = [];
  const normalizedBoundHead = normalizeCommitSha(boundHeadSha);
  if (!normalizedBoundHead) {
    errors.push('bound pull request head SHA is missing');
    return errors;
  }

  let requiredCount = null;
  if (
    expectedCommitCount !== undefined &&
    expectedCommitCount !== null &&
    expectedCommitCount !== ''
  ) {
    const numericCount = Number(expectedCommitCount);
    if (!Number.isInteger(numericCount) || numericCount <= 0) {
      errors.push('pull request commit count is invalid');
    } else {
      requiredCount = numericCount;
    }
  }

  if (!Array.isArray(commits) || commits.length === 0) {
    errors.push('pull request commit list is empty or unavailable');
    return errors;
  }

  const shas = commits.map((commit) => normalizeCommitSha(commit?.sha));
  if (shas.some((sha) => !sha)) {
    errors.push('pull request commit list contains incomplete commit SHAs');
  }

  const seen = new Set();
  let hasDuplicate = false;
  for (const sha of shas) {
    if (!sha) {
      continue;
    }
    if (seen.has(sha)) {
      hasDuplicate = true;
      break;
    }
    seen.add(sha);
  }
  if (hasDuplicate) {
    errors.push('pull request commit list contains duplicate commit SHAs');
  }

  if (requiredCount !== null) {
    if (commits.length < requiredCount) {
      errors.push(
        `evaluated commit list is incomplete (${commits.length} of ${requiredCount} commits)`,
      );
    } else if (commits.length > requiredCount) {
      errors.push(
        `evaluated commit list exceeds pull request commit count (${commits.length} > ${requiredCount})`,
      );
    }
  }

  const tipSha = shas[shas.length - 1];
  if (tipSha !== normalizedBoundHead) {
    if (shas.includes(normalizedBoundHead)) {
      errors.push('evaluated commit list includes commits after the bound pull request head');
    } else {
      errors.push('bound pull request head is not the tip of the evaluated commit list');
    }
  }
  return errors;
}

async function listPullCommits(apiContext, owner, repo, pullNumber) {
  const { github, paginateWithRetry } = apiContext;
  return paginateWithRetry(github.rest.pulls.listCommits, {
    owner,
    repo,
    pull_number: pullNumber,
    per_page: 100,
  });
}

async function classifyPullCommits(apiContext, owner, repo, commits) {
  const { withRetry } = apiContext;
  const classified = [];
  for (const commit of commits) {
    let files = [];
    const initial = classifyCommit(commit, files);
    if (initial.kind !== 'dependency-bot') {
      const detail = await withRetry((client) =>
        client.rest.repos.getCommit({
          owner,
          repo,
          ref: commit.sha,
        })
      );
      files = detail.data.files || [];
    }
    classified.push({
      sha: commit.sha,
      subject: commitSubject(commit),
      files: files.map((file) => file.filename),
      ...classifyCommit(commit, files),
    });
  }
  return classified;
}

async function addSummary(core, heading, lines) {
  if (!core?.summary) {
    return;
  }
  core.summary.addHeading(heading, 2);
  for (const line of lines) {
    core.summary.addRaw(`${line}\n`);
  }
  await core.summary.write();
}

function formatPullRequestRef(result = {}) {
  if (!result.pullNumber) {
    return 'none';
  }
  return result.repository ? `${result.repository}#${result.pullNumber}` : `#${result.pullNumber}`;
}

function buildContractSummary(result = {}) {
  const prRef = formatPullRequestRef(result);

  if (result.kind === 'not-a-pull-request') {
    const detail = 'Dependency repair contract is not applicable (not a pull request).';
    return {
      statusLine: detail,
      lines: [
        '- Disposition: not-a-pull-request (not applicable)',
        '- Pull request: none',
        '- Verified head: none',
        '',
        detail,
      ],
    };
  }

  if (result.kind === 'unrelated') {
    const detail = `Dependency repair contract is not applicable to ${prRef} at verified head ${result.headSha}.`;
    return {
      statusLine: detail,
      lines: [
        '- Disposition: unrelated (not applicable)',
        `- Pull request: ${prRef}`,
        `- Verified head: \`${result.headSha}\``,
        '',
        detail,
      ],
    };
  }

  if (result.blocked) {
    const lines = [
      `- Disposition: ${result.kind} (blocked)`,
      `- Pull request: ${prRef}`,
    ];
    if (result.headSha) {
      lines.push(`- Evaluated head: \`${result.headSha}\``);
    } else {
      if (result.boundHeadSha) {
        lines.push(`- Initially bound head: \`${result.boundHeadSha}\``);
      }
      lines.push(`- Event head: \`${result.eventHeadSha || 'missing'}\``);
      lines.push(`- Live head: \`${result.liveHeadSha || 'missing'}\``);
      if (
        result.checkoutHeadSha ||
        (result.reasons || []).some((reason) => reason.includes('checkout'))
      ) {
        lines.push(`- Subject checkout head: \`${result.checkoutHeadSha || 'unresolvable'}\``);
      }
    }
    if (result.sourceNumber) {
      const sourceDetail = result.sourceHeadSha
        ? `#${result.sourceNumber} (selected head \`${result.sourceHeadSha}\`)`
        : `#${result.sourceNumber}`;
      lines.push(`- Source pull request: ${sourceDetail}`);
    }
    if (Number.isInteger(result.evaluatedCommitCount)) {
      lines.push(`- Evaluated commits: ${result.evaluatedCommitCount}`);
    }
    lines.push(
      '',
      'The dependency repair provenance contract failed:',
      ...(result.reasons || []).map((reason) => `- ${reason}`),
      '',
      'Keep clean dependency PRs bot-owned. Preserve independent repairs in a companion PR,',
      'or create an agent/deps-repair-* promotion PR with a verified bot-delta first commit.',
    );

    const headContext = result.headSha
      ? `head ${result.headSha}`
      : `event ${result.eventHeadSha || 'missing'}, live ${result.liveHeadSha || 'missing'}`;
    return {
      statusLine: `${prRef} (${headContext}) [${result.kind}]: ${(result.reasons || []).join('; ')}`,
      lines,
    };
  }

  if (result.kind === 'promotion') {
    const detail = `Promotion provenance is valid for ${prRef} at verified head ${result.headSha} (source PR #${result.sourceNumber}, selected head ${result.sourceHeadSha}); repair commits: ${result.repairCommitCount}.`;
    return {
      statusLine: detail,
      lines: [
        '- Disposition: promotion (passed)',
        `- Pull request: ${prRef}`,
        `- Verified head: \`${result.headSha}\``,
        `- Source pull request: #${result.sourceNumber} (selected head \`${result.sourceHeadSha}\`)`,
        `- Evaluated commits: ${result.evaluatedCommitCount} (repair commits: ${result.repairCommitCount})`,
        '',
        detail,
      ],
    };
  }

  const detail = `Dependency-bot commits are classified and bot-owned for ${prRef} at verified head ${result.headSha} (${result.evaluatedCommitCount} commit(s)).`;
  return {
    statusLine: detail,
    lines: [
      '- Disposition: dependency-bot (passed)',
      `- Pull request: ${prRef}`,
      `- Verified head: \`${result.headSha}\``,
      `- Evaluated commits: ${result.evaluatedCommitCount}`,
      '',
      detail,
    ],
  };
}

async function evaluateDependencyRepairContract({
  github,
  context,
  core,
  repoPath,
  withRetry = (operation) => operation(github),
  paginateWithRetry = (method, params) => github.paginate(method, params),
}) {
  // Callers provide these functions from createTokenAwareRetry so every API
  // request uses the fleet token rotation and retry policy.
  const apiContext = { github, withRetry, paginateWithRetry };
  const owner = context?.repo?.owner || '';
  const repo = context?.repo?.repo || '';
  const repository = owner && repo ? `${owner}/${repo}` : '';
  const eventPull = context?.payload?.pull_request || {};
  const pullNumber = Number(eventPull.number);
  if (!Number.isInteger(pullNumber) || pullNumber <= 0) {
    return {
      blocked: false,
      kind: 'not-a-pull-request',
      reasons: [],
      repository,
      pullNumber: null,
      headSha: '',
      boundHeadSha: '',
      eventHeadSha: '',
      liveHeadSha: '',
      checkoutHeadSha: '',
    };
  }

  const currentResponse = await withRetry((client) =>
    client.rest.pulls.get({
      owner,
      repo,
      pull_number: pullNumber,
    })
  );
  const current = currentResponse?.data || {};
  const scope = bindPullRequestEvaluationScope({
    eventPull,
    livePull: current,
    repoPath,
  });
  if (scope.errors.length > 0) {
    return {
      blocked: true,
      kind: 'scope-binding',
      reasons: scope.errors,
      repository,
      pullNumber,
      headSha: '',
      boundHeadSha: scope.boundHeadSha,
      eventHeadSha: scope.eventHeadSha,
      liveHeadSha: scope.liveHeadSha,
      checkoutHeadSha: scope.checkoutHeadSha,
    };
  }
  const boundHeadSha = scope.boundHeadSha;
  const baseIdentity = {
    repository,
    pullNumber,
    headSha: boundHeadSha,
    boundHeadSha,
    eventHeadSha: scope.eventHeadSha,
    liveHeadSha: scope.liveHeadSha,
    checkoutHeadSha: scope.checkoutHeadSha,
  };

  const marker = parsePromotionMarker(current.body || '');

  if (!marker && !isDependencyBotPullRequest(current)) {
    return {
      blocked: false,
      kind: 'unrelated',
      reasons: [],
      ...baseIdentity,
    };
  }

  if (!marker) {
    const commits = await listPullCommits(apiContext, owner, repo, pullNumber);
    const sequenceErrors = validatePullCommitSequence(commits, boundHeadSha, {
      expectedCommitCount: current.commits,
    });
    if (sequenceErrors.length > 0) {
      return {
        blocked: true,
        kind: 'scope-binding',
        reasons: sequenceErrors,
        ...baseIdentity,
        headSha: '',
        evaluatedCommitCount: Array.isArray(commits) ? commits.length : 0,
      };
    }
    const classified = await classifyPullCommits(apiContext, owner, repo, commits);
    const unclassified = classified.filter((item) => item.kind === 'unclassified');
    const reasons = unclassified.map(
      (item) => `${item.sha.slice(0, 12)} ${item.subject}: ${item.reason}`,
    );
    if (reasons.length === 0) {
      const finalResponse = await withRetry((client) =>
        client.rest.pulls.get({
          owner,
          repo,
          pull_number: pullNumber,
        })
      );
      const finalPull = finalResponse?.data || {};
      const rereadErrors = validatePullRequestSnapshotConsistency({
        initialPull: current,
        finalPull,
        boundHeadSha,
        repository,
        evaluatedCommitCount: commits.length,
        isPromotion: false,
      });
      if (rereadErrors.length > 0) {
        return {
          blocked: true,
          kind: 'scope-binding',
          reasons: rereadErrors,
          ...baseIdentity,
          headSha: '',
          liveHeadSha: normalizeCommitSha(finalPull?.head?.sha) || scope.liveHeadSha,
          evaluatedCommitCount: commits.length,
        };
      }
    }
    return {
      blocked: reasons.length > 0,
      kind: 'dependency-bot',
      reasons,
      classified,
      ...baseIdentity,
      evaluatedCommitCount: commits.length,
    };
  }

  const reasons = validateMarker(marker);
  const headRef = pullHeadRef(current);
  const headRepo = pullHeadRepoFullName(current);
  if (isDependencyBotPullRequest(current)) {
    reasons.push('a promotion PR must be agent-owned, not dependency-bot-owned');
  }
  if (!headRef.startsWith('agent/deps-repair-')) {
    reasons.push('promotion branch must start with agent/deps-repair-');
  }
  if (headRepo.present && repository && headRepo.value !== normalizeLogin(repository)) {
    reasons.push('promotion PR head repository must match the base repository');
  }
  if (Array.isArray(current.labels) && !hasPromotionTrustLabels(current.labels)) {
    reasons.push(
      'promotion PR must carry dependency:repair-promotion and workflow:source-dependabot labels',
    );
  }
  if (!String(repoPath || '').trim()) {
    reasons.push('subject checkout path is required for promotion verification');
  }
  if (reasons.length > 0) {
    return {
      blocked: true,
      kind: 'promotion',
      reasons,
      marker,
      sourceNumber: Number.isInteger(Number(marker?.source_pr)) ? Number(marker.source_pr) : null,
      sourceHeadSha: normalizeCommitSha(marker?.source_head_sha),
      ...baseIdentity,
    };
  }

  const sourceNumber = Number(marker.source_pr);
  const normalizedSourceBaseSha = normalizeCommitSha(marker.source_base_sha);
  const normalizedSourceHeadSha = normalizeCommitSha(marker.source_head_sha);
  const normalizedPromotionBaseSha = normalizeCommitSha(marker.promotion_base_sha);
  const sourceResponse = await withRetry((client) =>
    client.rest.pulls.get({
      owner,
      repo,
      pull_number: sourceNumber,
    })
  );
  const source = sourceResponse?.data || {};
  if (!isDependencyBotPullRequest(source)) {
    reasons.push(`source PR #${sourceNumber} is not dependency-bot-owned`);
  }

  const sourceCommits = await listPullCommits(apiContext, owner, repo, sourceNumber);
  const sourceBoundHead = normalizeCommitSha(source?.head?.sha);
  reasons.push(
    ...validatePullCommitSequence(sourceCommits, sourceBoundHead, {
      expectedCommitCount: source?.commits,
    }),
  );
  const selectedIndex = Array.isArray(sourceCommits)
    ? sourceCommits.findIndex(
        (commit) => normalizeCommitSha(commit?.sha) === normalizedSourceHeadSha,
      )
    : -1;
  if (selectedIndex < 0) {
    reasons.push('source_head_sha is not a commit in the source PR');
  } else {
    const selected = sourceCommits.slice(0, selectedIndex + 1);
    const firstSourceSha = normalizeCommitSha(selected[0]?.sha);
    if (firstSourceSha) {
      const firstSourceCommit = await withRetry((client) =>
        client.rest.repos.getCommit({
          owner,
          repo,
          ref: firstSourceSha,
        })
      );
      const sourceParent = normalizeCommitSha(firstSourceCommit.data.parents?.[0]?.sha);
      if (sourceParent !== normalizedSourceBaseSha) {
        reasons.push(
          'source_base_sha must be the first parent of the source PR commit prefix',
        );
      }
    }
    const validSelected = selected.filter((commit) => Boolean(normalizeCommitSha(commit?.sha)));
    const classified = await classifyPullCommits(apiContext, owner, repo, validSelected);
    for (const item of classified.filter((entry) => entry.kind === 'unclassified')) {
      reasons.push(
        `selected source prefix contains unclassified commit ${item.sha.slice(0, 12)}: ${item.subject}`,
      );
    }
  }

  const promotionCommits = await listPullCommits(apiContext, owner, repo, pullNumber);
  const promotionSequenceErrors = validatePullCommitSequence(promotionCommits, boundHeadSha, {
    expectedCommitCount: current.commits,
  });
  if (promotionSequenceErrors.length > 0) {
    if (reasons.length === 0) {
      return {
        blocked: true,
        kind: 'scope-binding',
        reasons: promotionSequenceErrors,
        marker,
        sourceNumber,
        sourceHeadSha: normalizedSourceHeadSha,
        evaluatedCommitCount: Array.isArray(promotionCommits) ? promotionCommits.length : 0,
        repairCommitCount: 0,
        ...baseIdentity,
        headSha: '',
      };
    }
    reasons.push(...promotionSequenceErrors);
    return {
      blocked: true,
      kind: 'promotion',
      reasons,
      marker,
      sourceNumber,
      sourceHeadSha: normalizedSourceHeadSha,
      evaluatedCommitCount: Array.isArray(promotionCommits) ? promotionCommits.length : 0,
      repairCommitCount: 0,
      ...baseIdentity,
    };
  }

  const firstPromotionSha = normalizeCommitSha(promotionCommits[0]?.sha);
  if (firstPromotionSha) {
    const firstCommit = await withRetry((client) =>
      client.rest.repos.getCommit({
        owner,
        repo,
        ref: firstPromotionSha,
      })
    );
    const firstParent = normalizeCommitSha(firstCommit.data.parents?.[0]?.sha);
    if (firstParent !== normalizedPromotionBaseSha) {
      reasons.push(
        'the first promotion commit must be based directly on promotion_base_sha',
      );
    }

    for (const sha of [
      normalizedSourceBaseSha,
      normalizedSourceHeadSha,
      normalizedPromotionBaseSha,
      firstPromotionSha,
    ]) {
      const result = runGit(repoPath, ['cat-file', '-e', `${sha}^{commit}`], {
        allowFailure: true,
      });
      if (result.error || result.status !== 0) {
        reasons.push(`required commit ${sha} is not available in the checkout`);
      }
    }
  }

  if (reasons.length === 0) {
    const sourcePatchId = patchId(
      repoPath,
      normalizedSourceBaseSha,
      normalizedSourceHeadSha,
    );
    const promotionPatchId = patchId(
      repoPath,
      normalizedPromotionBaseSha,
      firstPromotionSha,
    );
    const sourcePaths = changedPaths(
      repoPath,
      normalizedSourceBaseSha,
      normalizedSourceHeadSha,
    );
    const promotionPaths = changedPaths(
      repoPath,
      normalizedPromotionBaseSha,
      firstPromotionSha,
    );
    if (!sourcePatchId || sourcePatchId !== promotionPatchId) {
      reasons.push('first promotion commit does not reproduce the selected bot patch');
    }
    if (!sameStringArray(sourcePaths, promotionPaths)) {
      reasons.push('first promotion commit changes a different path set than the selected bot patch');
    }
  }

  if (reasons.length === 0) {
    const finalResponse = await withRetry((client) =>
      client.rest.pulls.get({
        owner,
        repo,
        pull_number: pullNumber,
      })
    );
    const finalPull = finalResponse?.data || {};
    const rereadErrors = validatePullRequestSnapshotConsistency({
      initialPull: current,
      finalPull,
      boundHeadSha,
      repository,
      evaluatedCommitCount: promotionCommits.length,
      isPromotion: true,
    });
    if (rereadErrors.length > 0) {
      return {
        blocked: true,
        kind: 'scope-binding',
        reasons: rereadErrors,
        marker,
        sourceNumber,
        sourceHeadSha: normalizedSourceHeadSha,
        evaluatedCommitCount: promotionCommits.length,
        repairCommitCount: Math.max(0, promotionCommits.length - 1),
        ...baseIdentity,
        headSha: '',
        liveHeadSha: normalizeCommitSha(finalPull?.head?.sha) || scope.liveHeadSha,
      };
    }
  }

  return {
    blocked: reasons.length > 0,
    kind: 'promotion',
    reasons,
    marker,
    sourceNumber,
    sourceHeadSha: normalizedSourceHeadSha,
    evaluatedCommitCount: promotionCommits.length,
    repairCommitCount: Math.max(0, promotionCommits.length - 1),
    ...baseIdentity,
  };
}

async function runDependencyRepairContract(options) {
  const result = await evaluateDependencyRepairContract(options);
  const { core } = options;
  const summary = buildContractSummary(result);

  await addSummary(core, 'Dependency repair contract', summary.lines);

  if (result.blocked) {
    core?.setFailed?.(summary.statusLine);
    return result;
  }

  core?.info?.(summary.statusLine);
  return result;
}

module.exports = {
  DEPENDENCY_BOT_LOGINS,
  PROMOTION_LABEL,
  PROMOTION_MARKER,
  PROMOTION_SOURCE_LABELS,
  bindPullRequestEvaluationScope,
  buildContractSummary,
  buildPromotionMarker,
  changedPaths,
  classifyCommit,
  evaluateDependencyRepairContract,
  hasPromotionTrustLabels,
  isDependencyBotLogin,
  isDependencyBotPullRequest,
  normalizeCommitSha,
  parsePromotionMarker,
  patchId,
  resolveCheckoutHeadSha,
  runDependencyRepairContract,
  validateMarker,
  validatePullCommitSequence,
  validatePullRequestSnapshotConsistency,
};
