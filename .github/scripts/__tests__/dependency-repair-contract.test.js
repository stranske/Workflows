const assert = require('node:assert/strict');
const childProcess = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');

const {
  bindPullRequestEvaluationScope,
  buildContractSummary,
  buildPromotionMarker,
  classifyCommit,
  evaluateDependencyRepairContract,
  isDependencyBotPullRequest,
  normalizeCommitSha,
  parsePromotionMarker,
  runDependencyRepairContract,
  validateMarker,
  validatePullCommitSequence,
  validatePullRequestSnapshotConsistency,
} = require('../dependency-repair-contract.js');

const WORKFLOWS_5618_HEAD = '093b7d80936f3f43e808990d440a28a2ad5888d2';
const WORKFLOWS_5618_HUMAN_1 = '413b80cbbbc873ad7e3d4208fbf1864f8738053d';
const WORKFLOWS_5618_BOT = '9c382dfc1a0c5dfdd04e5307ddc8abcecde1345e';
const LMS_886_HEAD = '4c921d7e8cef76b068cbc40d95c1834d9160222c';
const LMS_886_MOVED_HEAD = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';

function createMockCore() {
  const infos = [];
  const failures = [];
  const headings = [];
  const rawLines = [];
  let writeCount = 0;

  return {
    infos,
    failures,
    headings,
    rawLines,
    get writeCount() {
      return writeCount;
    },
    get summaryText() {
      return rawLines.join('');
    },
    info(message) {
      infos.push(message);
    },
    setFailed(message) {
      failures.push(message);
    },
    summary: {
      addHeading(heading, level) {
        headings.push({ heading, level });
      },
      addRaw(line) {
        rawLines.push(line);
      },
      async write() {
        writeCount += 1;
      },
    },
  };
}

function runGit(repoPath, args, { input = undefined } = {}) {
  const result = childProcess.spawnSync('git', ['-C', repoPath, ...args], {
    encoding: 'utf8',
    input,
    env: {
      ...process.env,
      GIT_AUTHOR_NAME: 'Test Author',
      GIT_AUTHOR_EMAIL: 'test@example.com',
      GIT_COMMITTER_NAME: 'Test Committer',
      GIT_COMMITTER_EMAIL: 'test@example.com',
    },
  });
  if (result.status !== 0) {
    throw new Error(`git ${args.join(' ')} failed: ${result.stderr || result.stdout}`);
  }
  return String(result.stdout || '').trim();
}

function createTempPromotionRepo() {
  const repoPath = fs.mkdtempSync(path.join(os.tmpdir(), 'dep-repair-contract-'));
  runGit(repoPath, ['init', '-b', 'main']);

  fs.writeFileSync(path.join(repoPath, 'requirements.lock'), 'requests==2.31.0\n');
  fs.writeFileSync(path.join(repoPath, 'app.py'), 'print("v1")\n');
  fs.writeFileSync(path.join(repoPath, 'README.md'), '# Repo\n');
  runGit(repoPath, ['add', '.']);
  runGit(repoPath, ['commit', '-m', 'chore: initial commit']);
  const sourceBaseSha = runGit(repoPath, ['rev-parse', 'HEAD']);

  // Create bot source branch with a bot commit followed by two human commits (like Workflows #5618).
  runGit(repoPath, ['checkout', '-b', 'renovate/lock-file-maintenance', sourceBaseSha]);
  fs.writeFileSync(path.join(repoPath, 'requirements.lock'), 'requests==2.32.3\n');
  runGit(repoPath, ['add', 'requirements.lock']);
  runGit(repoPath, ['commit', '-m', 'Refresh pip-compile outputs']);
  const sourceBotSha = runGit(repoPath, ['rev-parse', 'HEAD']);

  fs.writeFileSync(path.join(repoPath, 'renovate.json'), '{"schedule":[]}\n');
  runGit(repoPath, ['add', 'renovate.json']);
  runGit(repoPath, ['commit', '-m', 'fix(deps): human tweak 1']);
  const sourceHuman1Sha = runGit(repoPath, ['rev-parse', 'HEAD']);

  fs.writeFileSync(path.join(repoPath, 'renovate.json'), '{"schedule":["before 5am"]}\n');
  runGit(repoPath, ['add', 'renovate.json']);
  runGit(repoPath, ['commit', '-m', 'fix(deps): human tweak 2']);
  const sourceHeadSha = runGit(repoPath, ['rev-parse', 'HEAD']);

  // Advance main so promotion_base_sha !== source_base_sha.
  runGit(repoPath, ['checkout', 'main']);
  fs.writeFileSync(path.join(repoPath, 'README.md'), '# Repo\n\nUpdated docs.\n');
  runGit(repoPath, ['add', 'README.md']);
  runGit(repoPath, ['commit', '-m', 'docs: advance main']);
  const promotionBaseSha = runGit(repoPath, ['rev-parse', 'HEAD']);

  // Create valid promotion branch reproducing only the historical bot prefix + a genuine solver repair.
  runGit(repoPath, ['checkout', '-b', 'agent/deps-repair-5618', promotionBaseSha]);
  const botPatch = runGit(repoPath, [
    'diff',
    '--binary',
    '--full-index',
    sourceBaseSha,
    sourceBotSha,
    '--',
  ]);
  runGit(repoPath, ['apply', '--index', '--3way'], { input: `${botPatch}\n` });
  runGit(repoPath, ['commit', '-m', 'chore(deps): reproduce bot delta from #5618']);
  const promotionFirstSha = runGit(repoPath, ['rev-parse', 'HEAD']);

  fs.writeFileSync(path.join(repoPath, 'app.py'), 'print("v1 compatible with requests 2.32.3")\n');
  runGit(repoPath, ['add', 'app.py']);
  runGit(repoPath, ['commit', '-m', 'fix: adapt app for requests 2.32.3']);
  const promotionHeadSha = runGit(repoPath, ['rev-parse', 'HEAD']);

  // Create a tampered promotion branch whose first commit sneaks in an extra file.
  runGit(repoPath, ['checkout', '-b', 'agent/deps-repair-5618-tampered', promotionBaseSha]);
  fs.writeFileSync(path.join(repoPath, 'requirements.lock'), 'requests==2.32.3\n');
  fs.writeFileSync(path.join(repoPath, 'app.py'), 'print("sneaky edit")\n');
  runGit(repoPath, ['add', 'requirements.lock', 'app.py']);
  runGit(repoPath, ['commit', '-m', 'chore(deps): tampered bot delta']);
  const tamperedHeadSha = runGit(repoPath, ['rev-parse', 'HEAD']);

  // Leave HEAD checked out at the valid promotion head.
  runGit(repoPath, ['checkout', promotionHeadSha]);

  return {
    repoPath,
    sourceBaseSha,
    sourceBotSha,
    sourceHuman1Sha,
    sourceHeadSha,
    promotionBaseSha,
    promotionFirstSha,
    promotionHeadSha,
    tamperedHeadSha,
    cleanup() {
      fs.rmSync(repoPath, { recursive: true, force: true });
    },
  };
}

function mockGitHub({
  pullsByNumber = {},
  pullResponsesByNumber = {},
  commitsByNumber = {},
  commitDetailsBySha = {},
}) {
  const pullGetCalls = [];
  const listCommitCalls = [];
  const getCommitCalls = [];
  const pullCallCounts = new Map();

  const github = {
    rest: {
      pulls: {
        get: async ({ owner, repo, pull_number: pullNumber }) => {
          pullGetCalls.push({ owner, repo, pullNumber });
          const index = pullCallCounts.get(pullNumber) || 0;
          pullCallCounts.set(pullNumber, index + 1);
          const sequence = pullResponsesByNumber[pullNumber];
          if (Array.isArray(sequence) && sequence.length > 0) {
            const payload = sequence[Math.min(index, sequence.length - 1)];
            return { data: payload };
          }
          return { data: pullsByNumber[pullNumber] };
        },
        listCommits: async ({ owner, repo, pull_number: pullNumber }) => {
          listCommitCalls.push({ owner, repo, pullNumber });
          return { data: commitsByNumber[pullNumber] || [] };
        },
      },
      repos: {
        getCommit: async ({ owner, repo, ref }) => {
          getCommitCalls.push({ owner, repo, ref });
          const detail = commitDetailsBySha[ref] || {
            parents: [],
            files: [{ filename: '.github/workflows/ci.yml' }],
          };
          return { data: detail };
        },
      },
    },
    paginate: async (method, params) => {
      const page = await method({ ...params, per_page: 100 });
      return page.data;
    },
  };

  return {
    github,
    pullGetCalls,
    listCommitCalls,
    getCommitCalls,
    withRetry: (operation) => operation(github),
    paginateWithRetry: (method, params) => github.paginate(method, params),
  };
}

test('recognizes Renovate and legacy Dependabot identities and branches', () => {
  assert.equal(
    isDependencyBotPullRequest({ user: { login: 'renovate[bot]' }, head: { ref: 'x' } }),
    true,
  );
  assert.equal(
    isDependencyBotPullRequest({ user: { login: 'stranske' }, head: { ref: 'dependabot/pip/x' } }),
    true,
  );
  assert.equal(
    isDependencyBotPullRequest({ user: { login: 'stranske' }, head: { ref: 'feature/x' } }),
    false,
  );
});

test('classifies strict lockfile regeneration but not arbitrary agent work', () => {
  const generated = classifyCommit(
    {
      committer: { login: 'github-actions[bot]' },
      commit: { message: 'chore(deps): regenerate requirements.lock' },
    },
    [{ filename: 'requirements.lock' }],
  );
  assert.equal(generated.kind, 'generated-maintenance');

  const arbitrary = classifyCommit(
    {
      author: { login: 'stranske' },
      commit: { message: 'fix CI and copy workflow templates' },
    },
    [{ filename: 'templates/consumer-repo/.github/workflows/agents-guard.yml' }],
  );
  assert.equal(arbitrary.kind, 'unclassified');
});

test('does not let a generated-looking message authorize source edits', () => {
  const result = classifyCommit(
    {
      committer: { login: 'github-actions[bot]' },
      commit: { message: 'chore(deps): update lockfile' },
    },
    [{ filename: '.github/workflows/agents-guard.yml' }],
  );
  assert.equal(result.kind, 'unclassified');
});

test('round-trips a valid promotion marker', () => {
  const metadata = {
    source_pr: 2795,
    source_base_sha: '1'.repeat(40),
    source_head_sha: '2'.repeat(40),
    promotion_base_sha: '3'.repeat(40),
  };
  const marker = buildPromotionMarker(metadata);
  assert.deepEqual(parsePromotionMarker(`Context\n\n${marker}\n`), metadata);
  assert.deepEqual(validateMarker(metadata), []);
});

test('reports malformed promotion metadata', () => {
  const errors = validateMarker({
    source_pr: 0,
    source_base_sha: 'short',
    source_head_sha: '',
    promotion_base_sha: 'not-a-sha',
  });
  assert.equal(errors.length, 4);
});

test('bindPullRequestEvaluationScope fails closed on stale, missing, or mismatched heads', () => {
  const stale = bindPullRequestEvaluationScope({
    eventPull: { number: 5618, head: { sha: WORKFLOWS_5618_HUMAN_1 } },
    livePull: { number: 5618, head: { sha: WORKFLOWS_5618_HEAD } },
    checkoutHeadSha: WORKFLOWS_5618_HUMAN_1,
  });
  assert.deepEqual(stale.errors, ['live pull request head moved after the triggering event']);
  assert.equal(stale.boundHeadSha, '');
  assert.equal(stale.eventHeadSha, WORKFLOWS_5618_HUMAN_1);
  assert.equal(stale.liveHeadSha, WORKFLOWS_5618_HEAD);

  const missingLive = bindPullRequestEvaluationScope({
    eventPull: { number: 886, head: { sha: LMS_886_HEAD } },
    livePull: {},
  });
  assert.deepEqual(missingLive.errors, [
    'live pull request number is missing',
    'live pull request head SHA is missing',
  ]);
  assert.equal(missingLive.boundHeadSha, '');

  const mismatch = bindPullRequestEvaluationScope({
    eventPull: { number: 886, head: { sha: LMS_886_HEAD } },
    livePull: { number: 886, head: { sha: LMS_886_HEAD } },
    checkoutHeadSha: WORKFLOWS_5618_HEAD,
  });
  assert.deepEqual(mismatch.errors, [
    'subject checkout does not match the triggering pull request head',
  ]);
  assert.equal(mismatch.boundHeadSha, '');
});

test('bindPullRequestEvaluationScope fails closed when repoPath is provided but HEAD is unresolvable', () => {
  const emptyDir = fs.mkdtempSync(path.join(os.tmpdir(), 'dep-repair-nongit-'));
  const unbornDir = fs.mkdtempSync(path.join(os.tmpdir(), 'dep-repair-unborn-'));
  try {
    runGit(unbornDir, ['init', '-b', 'main']);

    for (const badPath of [path.join(emptyDir, 'missing'), emptyDir, unbornDir]) {
      const result = bindPullRequestEvaluationScope({
        eventPull: { number: 886, head: { sha: LMS_886_HEAD } },
        livePull: { number: 886, head: { sha: LMS_886_HEAD } },
        repoPath: badPath,
      });
      assert.deepEqual(result.errors, ['subject checkout HEAD is missing or unresolvable']);
      assert.equal(result.boundHeadSha, '');
    }
  } finally {
    fs.rmSync(emptyDir, { recursive: true, force: true });
    fs.rmSync(unbornDir, { recursive: true, force: true });
  }
});

test('bindPullRequestEvaluationScope rejects promotion-relevant metadata drift but tolerates status summary and unrelated labels', () => {
  const marker = buildPromotionMarker({
    source_pr: 5618,
    source_base_sha: '1'.repeat(40),
    source_head_sha: WORKFLOWS_5618_BOT,
    promotion_base_sha: '2'.repeat(40),
  });
  const baseEvent = {
    number: 9001,
    user: { login: 'agent-bot' },
    head: {
      ref: 'agent/deps-repair-5618',
      sha: LMS_886_HEAD,
      repo: { full_name: 'stranske/Workflows' },
    },
    base: { ref: 'main', sha: '3'.repeat(40) },
    body: `Promotion body\n${marker}\n`,
    labels: [
      { name: 'dependency:repair-promotion' },
      { name: 'workflow:source-dependabot' },
    ],
    commits: 2,
  };

  // Harmless body status-summary update, base SHA advance, and unrelated label addition pass.
  const harmlessLive = {
    ...baseEvent,
    base: { ref: 'main', sha: '4'.repeat(40) },
    body: `Promotion body\n${marker}\n<!-- auto-status-summary:start -->ok<!-- auto-status-summary:end -->`,
    labels: [...baseEvent.labels, { name: 'size/S' }],
  };
  const ok = bindPullRequestEvaluationScope({ eventPull: baseEvent, livePull: harmlessLive });
  assert.deepEqual(ok.errors, []);
  assert.equal(ok.boundHeadSha, LMS_886_HEAD);

  // Removing a promotion trust label or editing the marker fails closed.
  const driftedLive = {
    ...baseEvent,
    labels: [{ name: 'workflow:source-dependabot' }],
    body: 'Promotion body without marker',
  };
  const drifted = bindPullRequestEvaluationScope({ eventPull: baseEvent, livePull: driftedLive });
  assert.deepEqual(drifted.errors, [
    'live pull request promotion marker changed after the triggering event',
    'live pull request promotion labels changed after the triggering event',
  ]);
});

test('validatePullCommitSequence enforces commit count, unique SHAs, and final tip', () => {
  const commits5618 = [
    { sha: WORKFLOWS_5618_BOT },
    { sha: WORKFLOWS_5618_HUMAN_1 },
    { sha: WORKFLOWS_5618_HEAD },
  ];
  assert.deepEqual(
    validatePullCommitSequence(commits5618, WORKFLOWS_5618_HEAD, { expectedCommitCount: 3 }),
    [],
  );
  assert.deepEqual(validatePullCommitSequence(commits5618, WORKFLOWS_5618_HEAD), []);

  // Truncated list ending in the right tip must fail when payload commit count is available.
  assert.deepEqual(
    validatePullCommitSequence([{ sha: WORKFLOWS_5618_HEAD }], WORKFLOWS_5618_HEAD, {
      expectedCommitCount: 3,
    }),
    ['evaluated commit list is incomplete (1 of 3 commits)'],
  );

  // Duplicate SHAs padding a list to the expected count must fail.
  assert.deepEqual(
    validatePullCommitSequence(
      [{ sha: WORKFLOWS_5618_BOT }, { sha: WORKFLOWS_5618_BOT }, { sha: WORKFLOWS_5618_HEAD }],
      WORKFLOWS_5618_HEAD,
      { expectedCommitCount: 3 },
    ),
    ['pull request commit list contains duplicate commit SHAs'],
  );

  // Superseded list containing commits after bound head must fail.
  assert.deepEqual(
    validatePullCommitSequence(commits5618, WORKFLOWS_5618_HUMAN_1, { expectedCommitCount: 3 }),
    ['evaluated commit list includes commits after the bound pull request head'],
  );

  // Wrong tip and empty list must fail.
  assert.deepEqual(validatePullCommitSequence([{ sha: WORKFLOWS_5618_BOT }], WORKFLOWS_5618_HEAD), [
    'bound pull request head is not the tip of the evaluated commit list',
  ]);
  assert.deepEqual(validatePullCommitSequence([], WORKFLOWS_5618_HEAD), [
    'pull request commit list is empty or unavailable',
  ]);
  assert.deepEqual(
    validatePullCommitSequence([{ sha: WORKFLOWS_5618_HEAD }], WORKFLOWS_5618_HEAD, {
      expectedCommitCount: 0,
    }),
    ['pull request commit count is invalid'],
  );
});

test('natural production LMS #886 head 4c921d7e passes and re-reads official PR state', async () => {
  const lmsPull = {
    number: 886,
    state: 'open',
    user: { login: 'renovate[bot]' },
    head: {
      ref: 'renovate/non-major-updates',
      sha: LMS_886_HEAD,
      repo: { full_name: 'stranske/learning-management-system' },
    },
    base: { ref: 'main', sha: 'eafe0f9efe0b2e7b034000a87616ad56c7eddb4d' },
    commits: 1,
    body: '',
    labels: [],
  };
  const { github, pullGetCalls, withRetry, paginateWithRetry } = mockGitHub({
    pullsByNumber: { 886: lmsPull },
    commitsByNumber: {
      886: [
        {
          sha: LMS_886_HEAD,
          commit: { message: 'fix(deps): update non-major updates' },
          author: { login: 'renovate[bot]' },
          committer: { login: 'web-flow' },
        },
      ],
    },
  });
  const core = createMockCore();

  const result = await runDependencyRepairContract({
    github,
    context: {
      repo: { owner: 'stranske', repo: 'learning-management-system' },
      payload: { pull_request: lmsPull },
    },
    core,
    repoPath: '',
    withRetry,
    paginateWithRetry,
  });

  assert.equal(result.blocked, false);
  assert.equal(result.kind, 'dependency-bot');
  assert.equal(result.repository, 'stranske/learning-management-system');
  assert.equal(result.pullNumber, 886);
  assert.equal(result.headSha, LMS_886_HEAD);
  assert.equal(result.boundHeadSha, LMS_886_HEAD);
  assert.equal(result.evaluatedCommitCount, 1);
  assert.equal(pullGetCalls.length, 2, 'must re-read official PR state before successful verdict');
  assert.equal(core.failures.length, 0);
  assert.equal(core.writeCount, 1);
  assert.match(core.summaryText, /Disposition: dependency-bot \(passed\)/);
  assert.match(core.summaryText, /stranske\/learning-management-system#886/);
  assert.match(core.summaryText, new RegExp(LMS_886_HEAD));
  assert.match(core.infos[0], /stranske\/learning-management-system#886/);
  assert.match(core.infos[0], new RegExp(LMS_886_HEAD));
});

test('natural production Workflows #5618 head 093b7d80 fails provenance for its two independent human commits', async () => {
  const workflows5618Pull = {
    number: 5618,
    state: 'open',
    user: { login: 'renovate[bot]' },
    head: {
      ref: 'renovate/lock-file-maintenance-weekly-lock-file-maintenance',
      sha: WORKFLOWS_5618_HEAD,
      repo: { full_name: 'stranske/Workflows' },
    },
    base: { ref: 'main', sha: '41a38b415c31e013220c263fbd2f8336efc5c383' },
    commits: 3,
    body: '',
    labels: [],
  };
  const { github, withRetry, paginateWithRetry } = mockGitHub({
    pullsByNumber: { 5618: workflows5618Pull },
    commitsByNumber: {
      5618: [
        {
          sha: WORKFLOWS_5618_BOT,
          commit: { message: 'Refresh pip-compile outputs' },
          author: { login: 'renovate[bot]' },
          committer: { login: 'web-flow' },
        },
        {
          sha: WORKFLOWS_5618_HUMAN_1,
          commit: { message: 'fix(deps): skip weekly lock maintenance on vendored scripts npm lock' },
          author: { login: 'stranske' },
          committer: { login: 'stranske' },
        },
        {
          sha: WORKFLOWS_5618_HEAD,
          commit: { message: 'fix(deps): unblock vendored .github/scripts npm lock for Renovate' },
          author: { login: 'stranske' },
          committer: { login: 'stranske' },
        },
      ],
    },
    commitDetailsBySha: {
      [WORKFLOWS_5618_HUMAN_1]: { files: [{ filename: 'renovate.json' }] },
      [WORKFLOWS_5618_HEAD]: {
        files: [
          { filename: '.github/scripts/package-lock.json' },
          { filename: '.github/scripts/package.json' },
          { filename: 'renovate.json' },
        ],
      },
    },
  });
  const core = createMockCore();

  const result = await runDependencyRepairContract({
    github,
    context: {
      repo: { owner: 'stranske', repo: 'Workflows' },
      payload: { pull_request: workflows5618Pull },
    },
    core,
    repoPath: '',
    withRetry,
    paginateWithRetry,
  });

  assert.equal(result.blocked, true);
  assert.equal(result.kind, 'dependency-bot');
  assert.equal(result.repository, 'stranske/Workflows');
  assert.equal(result.pullNumber, 5618);
  assert.equal(result.headSha, WORKFLOWS_5618_HEAD);
  assert.equal(result.evaluatedCommitCount, 3);
  assert.equal(result.reasons.length, 2);
  assert.match(result.reasons[0], new RegExp(`^${WORKFLOWS_5618_HUMAN_1.slice(0, 12)}`));
  assert.match(result.reasons[1], new RegExp(`^${WORKFLOWS_5618_HEAD.slice(0, 12)}`));
  assert.equal(core.failures.length, 1);
  assert.match(core.failures[0], /stranske\/Workflows#5618/);
  assert.match(core.failures[0], new RegExp(WORKFLOWS_5618_HEAD));
  assert.match(core.summaryText, /Disposition: dependency-bot \(blocked\)/);
  assert.match(core.summaryText, /stranske\/Workflows#5618/);
  assert.match(core.summaryText, new RegExp(WORKFLOWS_5618_HEAD));
});

test('negative control: LMS #886 moving during commit reads fails closed on official PR re-read', async () => {
  const initialLmsPull = {
    number: 886,
    state: 'open',
    user: { login: 'renovate[bot]' },
    head: {
      ref: 'renovate/non-major-updates',
      sha: LMS_886_HEAD,
      repo: { full_name: 'stranske/learning-management-system' },
    },
    base: { ref: 'main', sha: 'eafe0f9efe0b2e7b034000a87616ad56c7eddb4d' },
    commits: 1,
    body: '',
    labels: [],
  };
  const movedLmsPull = {
    ...initialLmsPull,
    head: {
      ...initialLmsPull.head,
      sha: LMS_886_MOVED_HEAD,
    },
    commits: 2,
  };
  const { github, pullGetCalls, withRetry, paginateWithRetry } = mockGitHub({
    pullResponsesByNumber: { 886: [initialLmsPull, movedLmsPull] },
    commitsByNumber: {
      886: [
        {
          sha: LMS_886_HEAD,
          commit: { message: 'fix(deps): update non-major updates' },
          author: { login: 'renovate[bot]' },
          committer: { login: 'web-flow' },
        },
      ],
    },
  });
  const core = createMockCore();

  const result = await runDependencyRepairContract({
    github,
    context: {
      repo: { owner: 'stranske', repo: 'learning-management-system' },
      payload: { pull_request: initialLmsPull },
    },
    core,
    repoPath: '',
    withRetry,
    paginateWithRetry,
  });

  assert.equal(pullGetCalls.length, 2);
  assert.equal(result.blocked, true);
  assert.equal(result.kind, 'scope-binding');
  assert.equal(result.pullNumber, 886);
  assert.equal(result.headSha, '');
  assert.equal(result.boundHeadSha, LMS_886_HEAD);
  assert.equal(result.liveHeadSha, LMS_886_MOVED_HEAD);
  assert.ok(
    result.reasons.includes('live pull request head moved during provenance evaluation'),
  );
  assert.ok(
    result.reasons.includes('live pull request commit count changed during provenance evaluation'),
  );
  assert.equal(core.failures.length, 1);
  assert.match(core.summaryText, /Disposition: scope-binding \(blocked\)/);
  assert.match(core.summaryText, /stranske\/learning-management-system#886/);
  assert.match(core.summaryText, new RegExp(LMS_886_HEAD));
  assert.match(core.summaryText, new RegExp(LMS_886_MOVED_HEAD));
});

test('negative control: truncated commit list ending in the right tip fails closed', async () => {
  const workflows5618Pull = {
    number: 5618,
    state: 'open',
    user: { login: 'renovate[bot]' },
    head: {
      ref: 'renovate/lock-file-maintenance-weekly-lock-file-maintenance',
      sha: WORKFLOWS_5618_HEAD,
      repo: { full_name: 'stranske/Workflows' },
    },
    base: { ref: 'main' },
    commits: 3,
    body: '',
    labels: [],
  };
  const { github, withRetry, paginateWithRetry } = mockGitHub({
    pullsByNumber: { 5618: workflows5618Pull },
    commitsByNumber: {
      // Truncated list: only 1 of 3 commits, yet ending in the exact bound tip and bot-authored.
      5618: [
        {
          sha: WORKFLOWS_5618_HEAD,
          commit: { message: 'Refresh pip-compile outputs' },
          author: { login: 'renovate[bot]' },
        },
      ],
    },
  });

  const result = await evaluateDependencyRepairContract({
    github,
    context: {
      repo: { owner: 'stranske', repo: 'Workflows' },
      payload: { pull_request: workflows5618Pull },
    },
    core: null,
    repoPath: '',
    withRetry,
    paginateWithRetry,
  });

  assert.equal(result.blocked, true);
  assert.equal(result.kind, 'scope-binding');
  assert.equal(result.pullNumber, 5618);
  assert.equal(result.headSha, '');
  assert.deepEqual(result.reasons, ['evaluated commit list is incomplete (1 of 3 commits)']);
});

test('dependency-bot provenance requires the official commit count before and after evaluation', async () => {
  const pull = {
    number: 886,
    head: { ref: 'renovate/non-major-updates', sha: LMS_886_HEAD },
    commits: 1,
  };
  const noCount = { ...pull, commits: undefined };
  const context = {
    repo: { owner: 'stranske', repo: 'learning-management-system' },
    payload: { pull_request: pull },
  };
  const commitsByNumber = {
    886: [{ sha: LMS_886_HEAD, author: { login: 'renovate[bot]' } }],
  };
  for (const [initial, final, expectedReason] of [
    [noCount, noCount, 'live pull request commit count is missing'],
    [pull, noCount, 're-read pull request commit count is missing'],
  ]) {
    const api = mockGitHub({
      pullResponsesByNumber: { 886: [initial, final] },
      commitsByNumber,
    });
    const result = await evaluateDependencyRepairContract({ ...api, context });
    assert.equal(result.kind, 'scope-binding');
    assert.equal(result.blocked, true);
    assert.deepEqual(result.reasons, [expectedReason]);
  }
});

test('negative control: duplicate SHAs padding a commit list to payload count fails closed', async () => {
  const pull = {
    number: 5618,
    state: 'open',
    user: { login: 'renovate[bot]' },
    head: { ref: 'renovate/pip-x', sha: WORKFLOWS_5618_HEAD },
    commits: 3,
    body: '',
  };
  const { github, withRetry, paginateWithRetry } = mockGitHub({
    pullsByNumber: { 5618: pull },
    commitsByNumber: {
      5618: [
        { sha: WORKFLOWS_5618_BOT, commit: { message: 'bot' }, author: { login: 'renovate[bot]' } },
        { sha: WORKFLOWS_5618_BOT, commit: { message: 'bot' }, author: { login: 'renovate[bot]' } },
        { sha: WORKFLOWS_5618_HEAD, commit: { message: 'bot' }, author: { login: 'renovate[bot]' } },
      ],
    },
  });

  const result = await evaluateDependencyRepairContract({
    github,
    context: {
      repo: { owner: 'stranske', repo: 'Workflows' },
      payload: { pull_request: { number: 5618, head: { sha: WORKFLOWS_5618_HEAD } } },
    },
    core: null,
    repoPath: '',
    withRetry,
    paginateWithRetry,
  });

  assert.equal(result.blocked, true);
  assert.equal(result.kind, 'scope-binding');
  assert.deepEqual(result.reasons, ['pull request commit list contains duplicate commit SHAs']);
});

test('negative control: stale event head fails before classification', async () => {
  const { github, withRetry, paginateWithRetry } = mockGitHub({
    pullsByNumber: {
      5618: {
        number: 5618,
        user: { login: 'renovate[bot]' },
        head: { ref: 'renovate/pip-x', sha: WORKFLOWS_5618_HEAD },
        commits: 3,
        body: '',
      },
    },
    commitsByNumber: {
      5618: [
        { sha: WORKFLOWS_5618_BOT, commit: { message: 'Refresh pip-compile outputs' }, author: { login: 'renovate[bot]' } },
        { sha: WORKFLOWS_5618_HUMAN_1, commit: { message: 'human 1' }, author: { login: 'stranske' } },
        { sha: WORKFLOWS_5618_HEAD, commit: { message: 'human 2' }, author: { login: 'stranske' } },
      ],
    },
  });

  const result = await evaluateDependencyRepairContract({
    github,
    context: {
      repo: { owner: 'stranske', repo: 'Workflows' },
      payload: {
        pull_request: {
          number: 5618,
          head: { sha: WORKFLOWS_5618_HUMAN_1 },
        },
      },
    },
    core: null,
    repoPath: '',
    withRetry,
    paginateWithRetry,
  });

  assert.equal(result.blocked, true);
  assert.equal(result.kind, 'scope-binding');
  assert.equal(result.pullNumber, 5618);
  assert.equal(result.eventHeadSha, WORKFLOWS_5618_HUMAN_1);
  assert.equal(result.liveHeadSha, WORKFLOWS_5618_HEAD);
  assert.deepEqual(result.reasons, ['live pull request head moved after the triggering event']);
});

test('negative control: missing or unresolvable subject HEAD when repoPath is provided fails closed', async () => {
  const nonGitDir = fs.mkdtempSync(path.join(os.tmpdir(), 'dep-repair-subject-missing-'));
  try {
    const lmsPull = {
      number: 886,
      state: 'open',
      user: { login: 'renovate[bot]' },
      head: { ref: 'renovate/non-major-updates', sha: LMS_886_HEAD },
      commits: 1,
      body: '',
    };
    const { github, withRetry, paginateWithRetry } = mockGitHub({
      pullsByNumber: { 886: lmsPull },
      commitsByNumber: {
        886: [{ sha: LMS_886_HEAD, commit: { message: 'fix(deps)' }, author: { login: 'renovate[bot]' } }],
      },
    });
    const core = createMockCore();

    const result = await runDependencyRepairContract({
      github,
      context: {
        repo: { owner: 'stranske', repo: 'learning-management-system' },
        payload: { pull_request: lmsPull },
      },
      core,
      repoPath: nonGitDir,
      withRetry,
      paginateWithRetry,
    });

    assert.equal(result.blocked, true);
    assert.equal(result.kind, 'scope-binding');
    assert.deepEqual(result.reasons, ['subject checkout HEAD is missing or unresolvable']);
    assert.match(core.summaryText, /Subject checkout head: `unresolvable`/);
  } finally {
    fs.rmSync(nonGitDir, { recursive: true, force: true });
  }
});

test('real git repoPath passes when checkout HEAD matches and fails closed when checkout HEAD differs', async () => {
  const fixture = createTempPromotionRepo();
  try {
    runGit(fixture.repoPath, ['checkout', fixture.sourceBotSha]);
    const botPull = {
      number: 886,
      state: 'open',
      user: { login: 'renovate[bot]' },
      head: {
        ref: 'renovate/non-major-updates',
        sha: fixture.sourceBotSha,
        repo: { full_name: 'stranske/learning-management-system' },
      },
      base: { ref: 'main' },
      commits: 1,
      body: '',
      labels: [],
    };
    const { github, withRetry, paginateWithRetry } = mockGitHub({
      pullsByNumber: { 886: botPull },
      commitsByNumber: {
        886: [
          {
            sha: fixture.sourceBotSha,
            commit: { message: 'Refresh pip-compile outputs' },
            author: { login: 'renovate[bot]' },
          },
        ],
      },
    });

    const matching = await evaluateDependencyRepairContract({
      github,
      context: {
        repo: { owner: 'stranske', repo: 'learning-management-system' },
        payload: { pull_request: botPull },
      },
      core: null,
      repoPath: fixture.repoPath,
      withRetry,
      paginateWithRetry,
    });
    assert.equal(matching.blocked, false);
    assert.equal(matching.kind, 'dependency-bot');
    assert.equal(matching.checkoutHeadSha, fixture.sourceBotSha);

    // Move local checkout to a different commit while PR remains at sourceBotSha.
    runGit(fixture.repoPath, ['checkout', fixture.sourceBaseSha]);
    const mismatched = await evaluateDependencyRepairContract({
      github,
      context: {
        repo: { owner: 'stranske', repo: 'learning-management-system' },
        payload: { pull_request: botPull },
      },
      core: null,
      repoPath: fixture.repoPath,
      withRetry,
      paginateWithRetry,
    });
    assert.equal(mismatched.blocked, true);
    assert.equal(mismatched.kind, 'scope-binding');
    assert.equal(mismatched.checkoutHeadSha, fixture.sourceBaseSha);
    assert.deepEqual(mismatched.reasons, [
      'subject checkout does not match the triggering pull request head',
    ]);
  } finally {
    fixture.cleanup();
  }
});

test('historical promotion prefix and genuine solver repair pass end-to-end with real git verification', async () => {
  const fixture = createTempPromotionRepo();
  try {
    const marker = buildPromotionMarker({
      source_pr: 5618,
      source_base_sha: fixture.sourceBaseSha,
      source_head_sha: fixture.sourceBotSha,
      promotion_base_sha: fixture.promotionBaseSha,
    });
    const sourcePull = {
      number: 5618,
      state: 'open',
      user: { login: 'renovate[bot]' },
      head: {
        ref: 'renovate/lock-file-maintenance',
        sha: fixture.sourceHeadSha,
        repo: { full_name: 'stranske/Workflows' },
      },
      base: { ref: 'main', sha: fixture.sourceBaseSha },
      commits: 3,
      body: '',
      labels: [],
    };
    const initialPromotionPull = {
      number: 5690,
      state: 'open',
      user: { login: 'agents-workflows-bot' },
      head: {
        ref: 'agent/deps-repair-5618',
        sha: fixture.promotionHeadSha,
        repo: { full_name: 'stranske/Workflows' },
      },
      base: { ref: 'main', sha: fixture.promotionBaseSha },
      commits: 2,
      body: `Repair promotion\n\n${marker}\n`,
      labels: [
        { name: 'dependency:repair-promotion' },
        { name: 'workflow:source-dependabot' },
      ],
    };
    // Simulate harmless CI status summary update, unrelated label, and main advancing during reads.
    const rereadPromotionPull = {
      ...initialPromotionPull,
      base: { ref: 'main', sha: 'f'.repeat(40) },
      body: `${initialPromotionPull.body}\n<!-- auto-status-summary:start -->green<!-- auto-status-summary:end -->`,
      labels: [...initialPromotionPull.labels, { name: 'size/S' }],
    };

    const { github, pullGetCalls, withRetry, paginateWithRetry } = mockGitHub({
      pullsByNumber: { 5618: sourcePull },
      pullResponsesByNumber: { 5690: [initialPromotionPull, rereadPromotionPull] },
      commitsByNumber: {
        5618: [
          {
            sha: fixture.sourceBotSha,
            commit: { message: 'Refresh pip-compile outputs' },
            author: { login: 'renovate[bot]' },
          },
          {
            sha: fixture.sourceHuman1Sha,
            commit: { message: 'fix(deps): human tweak 1' },
            author: { login: 'stranske' },
          },
          {
            sha: fixture.sourceHeadSha,
            commit: { message: 'fix(deps): human tweak 2' },
            author: { login: 'stranske' },
          },
        ],
        5690: [
          {
            sha: fixture.promotionFirstSha,
            commit: { message: 'chore(deps): reproduce bot delta from #5618' },
            author: { login: 'agents-workflows-bot' },
          },
          {
            sha: fixture.promotionHeadSha,
            commit: { message: 'fix: adapt app for requests 2.32.3' },
            author: { login: 'agents-workflows-bot' },
          },
        ],
      },
      commitDetailsBySha: {
        [fixture.sourceBotSha]: { parents: [{ sha: fixture.sourceBaseSha }], files: [{ filename: 'requirements.lock' }] },
        [fixture.promotionFirstSha]: { parents: [{ sha: fixture.promotionBaseSha }], files: [{ filename: 'requirements.lock' }] },
      },
    });
    const core = createMockCore();

    const result = await runDependencyRepairContract({
      github,
      context: {
        repo: { owner: 'stranske', repo: 'Workflows' },
        payload: { pull_request: initialPromotionPull },
      },
      core,
      repoPath: fixture.repoPath,
      withRetry,
      paginateWithRetry,
    });

    assert.equal(result.blocked, false);
    assert.equal(result.kind, 'promotion');
    assert.equal(result.pullNumber, 5690);
    assert.equal(result.headSha, fixture.promotionHeadSha);
    assert.equal(result.sourceNumber, 5618);
    assert.equal(result.sourceHeadSha, fixture.sourceBotSha);
    assert.equal(result.evaluatedCommitCount, 2);
    assert.equal(result.repairCommitCount, 1);
    assert.equal(
      pullGetCalls.filter((call) => call.pullNumber === 5690).length,
      2,
      'promotion PR must be re-read before returning a passing verdict',
    );
    assert.equal(core.failures.length, 0);
    assert.match(core.summaryText, /Disposition: promotion \(passed\)/);
    assert.match(core.summaryText, /stranske\/Workflows#5690/);
    assert.match(core.summaryText, new RegExp(fixture.promotionHeadSha));
    assert.match(core.summaryText, /#5618/);
    assert.match(core.summaryText, new RegExp(fixture.sourceBotSha));
  } finally {
    fixture.cleanup();
  }
});

test('negative controls on promotion PR: mid-read metadata mutation, missing trust labels, truncated commits, and tampered patch fail closed', async (t) => {
  const fixture = createTempPromotionRepo();
  try {
    const marker = buildPromotionMarker({
      source_pr: 5618,
      source_base_sha: fixture.sourceBaseSha,
      source_head_sha: fixture.sourceBotSha,
      promotion_base_sha: fixture.promotionBaseSha,
    });
    const sourcePull = {
      number: 5618,
      state: 'open',
      user: { login: 'renovate[bot]' },
      head: {
        ref: 'renovate/lock-file-maintenance',
        sha: fixture.sourceHeadSha,
        repo: { full_name: 'stranske/Workflows' },
      },
      base: { ref: 'main' },
      commits: 3,
      body: '',
      labels: [],
    };
    const validPromotionPull = {
      number: 5691,
      state: 'open',
      user: { login: 'agents-workflows-bot' },
      head: {
        ref: 'agent/deps-repair-5618',
        sha: fixture.promotionHeadSha,
        repo: { full_name: 'stranske/Workflows' },
      },
      base: { ref: 'main' },
      commits: 2,
      body: `Repair promotion\n\n${marker}\n`,
      labels: [
        { name: 'dependency:repair-promotion' },
        { name: 'workflow:source-dependabot' },
      ],
    };
    const baseCommits = {
      5618: [
        { sha: fixture.sourceBotSha, commit: { message: 'Refresh' }, author: { login: 'renovate[bot]' } },
        { sha: fixture.sourceHuman1Sha, commit: { message: 'human 1' }, author: { login: 'stranske' } },
        { sha: fixture.sourceHeadSha, commit: { message: 'human 2' }, author: { login: 'stranske' } },
      ],
      5691: [
        { sha: fixture.promotionFirstSha, commit: { message: 'reproduce' }, author: { login: 'agents-workflows-bot' } },
        { sha: fixture.promotionHeadSha, commit: { message: 'repair' }, author: { login: 'agents-workflows-bot' } },
      ],
    };
    const baseCommitDetails = {
      [fixture.sourceBotSha]: { parents: [{ sha: fixture.sourceBaseSha }], files: [{ filename: 'requirements.lock' }] },
      [fixture.promotionFirstSha]: { parents: [{ sha: fixture.promotionBaseSha }], files: [{ filename: 'requirements.lock' }] },
    };
    async function evaluate(eventPull, overrides = {}) {
      const api = mockGitHub({
        pullsByNumber: { 5618: sourcePull, 5691: eventPull },
        commitsByNumber: baseCommits,
        commitDetailsBySha: baseCommitDetails,
        ...overrides,
      });
      const result = await evaluateDependencyRepairContract({
        ...api,
        context: {
          repo: { owner: 'stranske', repo: 'Workflows' },
          payload: { pull_request: eventPull },
        },
        repoPath: fixture.repoPath,
      });
      return { result, pullGetCalls: api.pullGetCalls, listCommitCalls: api.listCommitCalls };
    }

    // 1. Mid-read promotion metadata change (trust label removed + marker altered) must fail closed.
    {
      const mutatedReread = {
        ...validPromotionPull,
        labels: [{ name: 'workflow:source-dependabot' }],
        body: 'Marker removed mid-read',
      };
      const { result } = await evaluate(validPromotionPull, {
        pullResponsesByNumber: { 5691: [validPromotionPull, mutatedReread] },
      });
      assert.equal(result.blocked, true);
      assert.equal(result.kind, 'scope-binding');
      assert.ok(
        result.reasons.includes('live pull request promotion marker changed during provenance evaluation'),
      );
      assert.ok(
        result.reasons.includes('live pull request promotion labels changed during provenance evaluation'),
      );
    }

    // 2. Missing promotion trust labels or fork head repo must fail closed.
    {
      const unauthorizedPromotion = {
        ...validPromotionPull,
        head: {
          ...validPromotionPull.head,
          repo: { full_name: 'attacker/Workflows' },
        },
        labels: [{ name: 'dependency:repair-promotion' }],
      };
      const { result } = await evaluate(unauthorizedPromotion);
      assert.equal(result.blocked, true);
      assert.equal(result.kind, 'promotion');
      assert.ok(
        result.reasons.includes('promotion PR head repository must match the base repository'),
      );
      assert.ok(
        result.reasons.includes(
          'promotion PR must carry dependency:repair-promotion and workflow:source-dependabot labels',
        ),
      );
    }

    // 3. Truncated promotion commit list ending in the right tip must fail closed.
    {
      const { result } = await evaluate(validPromotionPull, {
        commitsByNumber: {
          ...baseCommits,
          5691: [{ sha: fixture.promotionHeadSha, commit: { message: 'repair' }, author: { login: 'agents-workflows-bot' } }],
        },
      });
      assert.equal(result.blocked, true);
      assert.equal(result.kind, 'scope-binding');
      assert.deepEqual(result.reasons, ['evaluated commit list is incomplete (1 of 2 commits)']);
    }

    // 4. Tampered first promotion commit must fail patch/path verification.
    {
      runGit(fixture.repoPath, ['checkout', fixture.tamperedHeadSha]);
      const tamperedPull = {
        ...validPromotionPull,
        head: {
          ...validPromotionPull.head,
          sha: fixture.tamperedHeadSha,
        },
        commits: 1,
      };
      const { result } = await evaluate(tamperedPull, {
        commitsByNumber: {
          ...baseCommits,
          5691: [{ sha: fixture.tamperedHeadSha, commit: { message: 'tampered' }, author: { login: 'agents-workflows-bot' } }],
        },
        commitDetailsBySha: {
          ...baseCommitDetails,
          [fixture.tamperedHeadSha]: { parents: [{ sha: fixture.promotionBaseSha }], files: [] },
        },
      });
      assert.equal(result.blocked, true);
      assert.equal(result.kind, 'promotion');
      assert.ok(
        result.reasons.includes('first promotion commit does not reproduce the selected bot patch'),
      );
      assert.ok(
        result.reasons.includes(
          'first promotion commit changes a different path set than the selected bot patch',
        ),
      );
    }

    // 5. Mid-read head movement on a promotion PR must fail closed on official PR re-read.
    {
      runGit(fixture.repoPath, ['checkout', fixture.promotionHeadSha]);
      const movedPromotion = {
        ...validPromotionPull,
        head: {
          ...validPromotionPull.head,
          sha: LMS_886_MOVED_HEAD,
        },
        commits: 3,
      };
      const { result, pullGetCalls } = await evaluate(validPromotionPull, {
        pullResponsesByNumber: { 5691: [validPromotionPull, movedPromotion] },
      });
      assert.equal(pullGetCalls.filter((call) => call.pullNumber === 5691).length, 2);
      assert.equal(result.blocked, true);
      assert.equal(result.kind, 'scope-binding');
      assert.equal(result.liveHeadSha, LMS_886_MOVED_HEAD);
      assert.ok(
        result.reasons.includes('live pull request head moved during provenance evaluation'),
      );
    }

    // 6. Promotion selecting an unclassified human commit in source_head_sha must fail closed.
    {
      runGit(fixture.repoPath, ['checkout', fixture.promotionHeadSha]);
      const badSourceMarker = buildPromotionMarker({
        source_pr: 5618,
        source_base_sha: fixture.sourceBaseSha,
        source_head_sha: fixture.sourceHuman1Sha,
        promotion_base_sha: fixture.promotionBaseSha,
      });
      const badPrefixPull = {
        ...validPromotionPull,
        body: `Promotion including human commit\n\n${badSourceMarker}\n`,
      };
      const { result } = await evaluate(badPrefixPull, {
        commitDetailsBySha: {
          ...baseCommitDetails,
          [fixture.sourceHuman1Sha]: { files: [{ filename: 'renovate.json' }] },
        },
      });
      assert.equal(result.blocked, true);
      assert.equal(result.kind, 'promotion');
      assert.ok(
        result.reasons.some((reason) =>
          reason.includes(`selected source prefix contains unclassified commit ${fixture.sourceHuman1Sha.slice(0, 12)}`),
        ),
      );
    }

    await t.test('missing promotion repository and labels fail before commit reads', async () => {
      const { result, listCommitCalls } = await evaluate({
        ...validPromotionPull,
        head: { ref: validPromotionPull.head.ref, sha: validPromotionPull.head.sha },
        labels: undefined,
      });
      assert.equal(result.blocked, true);
      assert.equal(listCommitCalls.length, 0);
      assert.deepEqual(result.reasons, [
        'promotion PR head repository must match the base repository',
        'promotion PR must carry dependency:repair-promotion and workflow:source-dependabot labels',
      ]);
    });

    await t.test('promotion requires the source pull request commit count', async () => {
      const { result } = await evaluate(validPromotionPull, {
        pullsByNumber: { 5618: { ...sourcePull, commits: undefined }, 5691: validPromotionPull },
      });
      assert.equal(result.blocked, true);
      assert.deepEqual(result.reasons, ['source PR #5618 commit count is missing or invalid']);
    });
  } finally {
    fixture.cleanup();
  }
});

test('reviewer-visible summaries identify PR and head across unrelated and non-PR dispositions', async () => {
  const unrelatedPull = {
    number: 5671,
    state: 'open',
    user: { login: 'stranske' },
    head: { ref: 'orch/issue-5670', sha: WORKFLOWS_5618_HEAD },
    base: { ref: 'main' },
    commits: 1,
    body: 'Normal PR body',
    labels: [],
  };
  const { github, withRetry, paginateWithRetry } = mockGitHub({
    pullsByNumber: { 5671: unrelatedPull },
  });
  const unrelatedCore = createMockCore();

  const unrelatedResult = await runDependencyRepairContract({
    github,
    context: {
      repo: { owner: 'stranske', repo: 'Workflows' },
      payload: { pull_request: unrelatedPull },
    },
    core: unrelatedCore,
    repoPath: '',
    withRetry,
    paginateWithRetry,
  });

  assert.equal(unrelatedResult.blocked, false);
  assert.equal(unrelatedResult.kind, 'unrelated');
  assert.equal(unrelatedResult.pullNumber, 5671);
  assert.equal(unrelatedResult.headSha, WORKFLOWS_5618_HEAD);
  assert.match(unrelatedCore.summaryText, /Disposition: unrelated \(not applicable\)/);
  assert.match(unrelatedCore.summaryText, /stranske\/Workflows#5671/);
  assert.match(unrelatedCore.summaryText, new RegExp(WORKFLOWS_5618_HEAD));

  const nonPrCore = createMockCore();
  const nonPrResult = await runDependencyRepairContract({
    github,
    context: {
      repo: { owner: 'stranske', repo: 'Workflows' },
      payload: {},
    },
    core: nonPrCore,
    repoPath: '',
    withRetry,
    paginateWithRetry,
  });
  assert.equal(nonPrResult.blocked, false);
  assert.equal(nonPrResult.kind, 'not-a-pull-request');
  assert.equal(nonPrResult.pullNumber, null);
  assert.match(nonPrCore.summaryText, /Disposition: not-a-pull-request/);

  // Verify snapshot consistency rejects incompatible PR metadata directly.
  const snapshotErrors = validatePullRequestSnapshotConsistency({
    initialPull: unrelatedPull,
    finalPull: {
      ...unrelatedPull,
      head: { ...unrelatedPull.head, ref: 'renovate/switched' },
      state: 'closed',
    },
    boundHeadSha: WORKFLOWS_5618_HEAD,
    repository: 'stranske/Workflows',
    evaluatedCommitCount: 1,
    isPromotion: false,
  });
  assert.ok(
    snapshotErrors.includes('live pull request head branch changed during provenance evaluation'),
  );
  assert.ok(
    snapshotErrors.includes(
      'live pull request dependency-bot ownership changed during provenance evaluation',
    ),
  );
  assert.ok(
    snapshotErrors.includes('live pull request state changed during provenance evaluation'),
  );

  // Sanity check exported summary builder returns attribution strings cleanly.
  const summary = buildContractSummary(unrelatedResult);
  assert.match(summary.statusLine, /stranske\/Workflows#5671/);
  assert.equal(normalizeCommitSha(unrelatedResult.headSha), WORKFLOWS_5618_HEAD);
});
