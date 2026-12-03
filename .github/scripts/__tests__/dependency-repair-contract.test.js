const assert = require('node:assert/strict');
const test = require('node:test');

const {
  bindPullRequestEvaluationScope,
  buildPromotionMarker,
  classifyCommit,
  evaluateDependencyRepairContract,
  isDependencyBotPullRequest,
  normalizeCommitSha,
  parsePromotionMarker,
  validateMarker,
  validatePullCommitSequence,
} = require('../dependency-repair-contract.js');

const WORKFLOWS_5618_HEAD = '093b7d80936f3f43e808990d440a28a2ad5888d2';
const WORKFLOWS_5618_STALE = '413b80cbbbc873ad7e3d4208fbf1864f8738053d';
const WORKFLOWS_5618_BOT = '9c382dfc1a0c5dfdd04e5307ddc8abcecde1345e';
const LMS_886_HEAD = '4c921d7e8cef76b068cbc40d95c1834d9160222c';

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

test('bindPullRequestEvaluationScope fails closed on stale live heads', () => {
  const result = bindPullRequestEvaluationScope({
    eventPull: { number: 5618, head: { sha: WORKFLOWS_5618_STALE } },
    livePull: { number: 5618, head: { sha: WORKFLOWS_5618_HEAD } },
    checkoutHeadSha: WORKFLOWS_5618_STALE,
  });
  assert.deepEqual(result.errors, ['live pull request head moved after the triggering event']);
  assert.equal(result.boundHeadSha, WORKFLOWS_5618_HEAD);
});

test('bindPullRequestEvaluationScope requires checkout and event heads to agree', () => {
  const mismatch = bindPullRequestEvaluationScope({
    eventPull: { number: 886, head: { sha: LMS_886_HEAD } },
    livePull: { number: 886, head: { sha: LMS_886_HEAD } },
    checkoutHeadSha: WORKFLOWS_5618_HEAD,
  });
  assert.deepEqual(mismatch.errors, [
    'subject checkout does not match the triggering pull request head',
  ]);
});

test('validatePullCommitSequence rejects incomplete or superseded commit lists', () => {
  const commits5618 = [
    { sha: WORKFLOWS_5618_BOT },
    { sha: WORKFLOWS_5618_STALE },
    { sha: WORKFLOWS_5618_HEAD },
  ];
  assert.deepEqual(validatePullCommitSequence(commits5618, WORKFLOWS_5618_HEAD), []);
  assert.deepEqual(validatePullCommitSequence(commits5618, WORKFLOWS_5618_STALE), [
    'evaluated commit list includes commits after the bound pull request head',
  ]);
  assert.deepEqual(validatePullCommitSequence([{ sha: WORKFLOWS_5618_BOT }], WORKFLOWS_5618_HEAD), [
    'bound pull request head is not the tip of the evaluated commit list',
  ]);
  assert.deepEqual(validatePullCommitSequence([], WORKFLOWS_5618_HEAD), [
    'pull request commit list is empty or unavailable',
  ]);
});

function mockGitHubForDependencyBot({
  pullNumber,
  liveHeadSha,
  commits,
  commitFiles = {},
}) {
  const github = {
    rest: {
      pulls: {
        get: async () => ({
          data: {
            number: pullNumber,
            user: { login: 'renovate[bot]' },
            head: { ref: 'renovate/pip-x', sha: liveHeadSha },
            body: '',
          },
        }),
        listCommits: async () => ({ data: commits }),
      },
      repos: {
        getCommit: async ({ ref }) => ({
          data: { files: commitFiles[ref] || [{ filename: '.github/workflows/ci.yml' }] },
        }),
      },
    },
    paginate: async (method, params) => {
      const page = await method({ ...params, per_page: 100 });
      return page.data;
    },
  };
  return {
    github,
    withRetry: (operation) => operation(github),
    paginateWithRetry: (method, params) => github.paginate(method, params),
  };
}

test('evaluateDependencyRepairContract passes Workflows #5618 on the bot-owned head', async () => {
  const eventHeadSha = WORKFLOWS_5618_BOT;
  const { github, withRetry, paginateWithRetry } = mockGitHubForDependencyBot({
    pullNumber: 5618,
    liveHeadSha: eventHeadSha,
    commits: [{ sha: WORKFLOWS_5618_BOT, commit: { message: 'Refresh pip-compile outputs' }, author: { login: 'renovate[bot]' } }],
  });

  const result = await evaluateDependencyRepairContract({
    github,
    context: {
      repo: { owner: 'stranske', repo: 'Workflows' },
      payload: {
        pull_request: {
          number: 5618,
          head: { sha: eventHeadSha },
        },
      },
    },
    core: null,
    repoPath: '',
    withRetry,
    paginateWithRetry,
  });

  assert.equal(result.blocked, false);
  assert.equal(result.kind, 'dependency-bot');
});

test('evaluateDependencyRepairContract passes learning-management-system #886 on its renovate head', async () => {
  const { github, withRetry, paginateWithRetry } = mockGitHubForDependencyBot({
    pullNumber: 886,
    liveHeadSha: LMS_886_HEAD,
    commits: [{
      sha: LMS_886_HEAD,
      commit: { message: 'fix(deps): update non-major updates' },
      author: { login: 'renovate[bot]' },
    }],
  });

  const result = await evaluateDependencyRepairContract({
    github,
    context: {
      repo: { owner: 'stranske', repo: 'learning-management-system' },
      payload: {
        pull_request: {
          number: 886,
          head: { sha: LMS_886_HEAD },
        },
      },
    },
    core: null,
    repoPath: '',
    withRetry,
    paginateWithRetry,
  });

  assert.equal(result.blocked, false);
  assert.equal(result.kind, 'dependency-bot');
});

test('evaluateDependencyRepairContract rejects stale event heads before classification', async () => {
  const { github, withRetry, paginateWithRetry } = mockGitHubForDependencyBot({
    pullNumber: 5618,
    liveHeadSha: WORKFLOWS_5618_HEAD,
    commits: [
      { sha: WORKFLOWS_5618_BOT, commit: { message: 'Refresh pip-compile outputs' }, author: { login: 'renovate[bot]' } },
      { sha: WORKFLOWS_5618_STALE, commit: { message: 'skip weekly lock maintenance' }, author: { login: 'stranske' } },
      { sha: WORKFLOWS_5618_HEAD, commit: { message: 'unblock vendored npm lock' }, author: { login: 'stranske' } },
    ],
  });

  const result = await evaluateDependencyRepairContract({
    github,
    context: {
      repo: { owner: 'stranske', repo: 'Workflows' },
      payload: {
        pull_request: {
          number: 5618,
          head: { sha: WORKFLOWS_5618_STALE },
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
  assert.deepEqual(result.reasons, ['live pull request head moved after the triggering event']);
});

test('evaluateDependencyRepairContract rejects a younger head verdict on an older bound head', async () => {
  const commits = [
    { sha: WORKFLOWS_5618_BOT, commit: { message: 'Refresh pip-compile outputs' }, author: { login: 'renovate[bot]' } },
    { sha: WORKFLOWS_5618_STALE, commit: { message: 'skip weekly lock maintenance' }, author: { login: 'stranske' } },
  ];
  const { github, withRetry, paginateWithRetry } = mockGitHubForDependencyBot({
    pullNumber: 5618,
    liveHeadSha: WORKFLOWS_5618_STALE,
    commits,
    commitFiles: {
      [WORKFLOWS_5618_STALE]: [{ filename: '.github/scripts/package-lock.json' }],
    },
  });

  const result = await evaluateDependencyRepairContract({
    github,
    context: {
      repo: { owner: 'stranske', repo: 'Workflows' },
      payload: {
        pull_request: {
          number: 5618,
          head: { sha: WORKFLOWS_5618_STALE },
        },
      },
    },
    core: null,
    repoPath: '',
    withRetry,
    paginateWithRetry,
  });

  assert.equal(result.blocked, true);
  assert.equal(result.kind, 'dependency-bot');
  assert.match(result.reasons.join('; '), /dependency-bot-authored/);
  assert.equal(normalizeCommitSha(commits.at(-1).sha), WORKFLOWS_5618_STALE);
});

test('evaluateDependencyRepairContract rejects a truncated commit list for the current head', async () => {
  const { github, withRetry, paginateWithRetry } = mockGitHubForDependencyBot({
    pullNumber: 5618,
    liveHeadSha: WORKFLOWS_5618_HEAD,
    commits: [{ sha: WORKFLOWS_5618_BOT, commit: { message: 'Refresh pip-compile outputs' }, author: { login: 'renovate[bot]' } }],
  });

  const result = await evaluateDependencyRepairContract({
    github,
    context: {
      repo: { owner: 'stranske', repo: 'Workflows' },
      payload: {
        pull_request: {
          number: 5618,
          head: { sha: WORKFLOWS_5618_HEAD },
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
  assert.deepEqual(result.reasons, [
    'bound pull request head is not the tip of the evaluated commit list',
  ]);
});