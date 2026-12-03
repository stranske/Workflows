'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const {
  evaluateGuard,
  validatePullRequestTargetSafety,
} = require('../agents-guard');
const {
  evaluatePullRequestAttribution,
  evaluatePullRequestFromGitHub,
  policyFingerprint,
  publishPullRequestGuardStatusFromGitHub,
} = require('../agents-guard-readonly-eval');

const protectedFile = {
  filename: '.github/workflows/agents-foo.yml',
  status: 'modified',
};

const codeownersContent = '.github/workflows/agents-foo.yml @owner';
const actionVersionPatch = [
  '@@ -1,3 +1,3 @@',
  ' steps:',
  '   - name: Checkout',
  '-    uses: actions/checkout@v6',
  '+    uses: actions/checkout@v7',
].join('\n');
const workflowLogicPatch = [
  '@@ -1,3 +1,3 @@',
  ' steps:',
  '-  - run: echo old',
  '+  - run: echo new',
].join('\n');
const usesCommentOnlyPatch = [
  '@@ -1,3 +1,3 @@',
  ' steps:',
  '-    uses: actions/checkout@v7 # old note',
  '+    uses: actions/checkout@v7 # new note',
].join('\n');
const swappedActionPatch = [
  '@@ -1,4 +1,4 @@',
  ' steps:',
  '-    uses: actions/checkout@v6',
  '-    uses: actions/setup-node@v4',
  '+    uses: actions/setup-node@v4',
  '+    uses: actions/checkout@v7',
].join('\n');

test('blocks protected workflow edits without label or approval', () => {
  const result = evaluateGuard({
    files: [protectedFile],
    codeownersContent,
    authorLogin: 'someone',
  });

  assert.equal(result.blocked, true);
  assert.equal(result.needsLabel, true);
  assert.equal(result.needsApproval, true);
  assert.equal(result.hasAllowLabel, false);
  assert.ok(result.failureReasons.some((reason) => reason.includes('Missing `agents:allow-change` label.')));
  assert.ok(result.failureReasons.some((reason) => reason.includes('@owner')));
});

test('blocks protected edits with a comment body that lists next steps', () => {
  const result = evaluateGuard({
    files: [protectedFile],
    codeownersContent,
    authorLogin: 'someone',
  });

  assert.ok(result.commentBody);
  assert.ok(result.commentBody.startsWith(result.marker));
  assert.ok(result.commentBody.includes('**Next steps**'));
  assert.ok(result.commentBody.includes('Apply the `agents:allow-change` label'));
  assert.ok(result.commentBody.includes('Ask a CODEOWNER'));
  assert.ok(result.commentBody.includes('.github/workflows/agents-foo.yml (modified)'));
});

test('allows protected workflow edits when the author is a codeowner', () => {
  const result = evaluateGuard({
    files: [protectedFile],
    codeownersContent,
    authorLogin: 'owner',
  });

  assert.equal(result.blocked, false);
  assert.equal(result.hasCodeownerApproval, true);
  assert.equal(result.needsLabel, false);
  assert.equal(result.needsApproval, false);
});

test('allows protected workflow edits with codeowner review approval', () => {
  const result = evaluateGuard({
    files: [protectedFile],
    codeownersContent,
    authorLogin: 'someone',
    reviews: [{
      user: { login: 'owner' },
      state: 'APPROVED',
    }],
  });

  assert.equal(result.blocked, false);
  assert.equal(result.hasCodeownerApproval, true);
  assert.equal(result.needsLabel, false);
  assert.equal(result.needsApproval, false);
  assert.equal(result.hasAllowLabel, false);
});

test('allows protected workflow edits with codeowner review approval followed by comment', () => {
  const result = evaluateGuard({
    files: [protectedFile],
    codeownersContent,
    authorLogin: 'someone',
    reviews: [
      { user: { login: 'owner' }, state: 'APPROVED' },
      { user: { login: 'owner' }, state: 'COMMENTED' },
    ],
  });

  assert.equal(result.blocked, false);
  assert.equal(result.hasCodeownerApproval, true);
  assert.equal(result.needsLabel, false);
  assert.equal(result.needsApproval, false);
});

test('treats allow-change labels as case-insensitive', () => {
  const result = evaluateGuard({
    files: [protectedFile],
    codeownersContent,
    authorLogin: 'someone',
    labels: [{ name: 'Agents:Allow-Change' }],
    reviews: [{
      user: { login: 'owner' },
      state: 'APPROVED',
    }],
  });

  assert.equal(result.blocked, false);
  assert.equal(result.hasAllowLabel, true);
  assert.equal(result.hasCodeownerApproval, true);
});

test('blocks deletion of protected workflows that are not allowlisted', () => {
  const result = evaluateGuard({
    files: [{
      filename: '.github/workflows/agents-foo.yml',
      status: 'removed',
    }],
  });

  assert.equal(result.blocked, true);
  assert.ok(result.fatalViolations.some((reason) => reason.includes('was deleted')));
});

test('blocks renames of protected workflows that are not allowlisted', () => {
  const result = evaluateGuard({
    files: [{
      filename: '.github/workflows/agents-foo-new.yml',
      previous_filename: '.github/workflows/agents-foo.yml',
      status: 'renamed',
    }],
  });

  assert.equal(result.blocked, true);
  assert.ok(result.fatalViolations.some((reason) => reason.includes('was renamed')));
});

test('allows removal of allowlisted workflow paths', () => {
  const allowlistedPaths = [
    '.github/workflows/agents-75-keepalive-on-gate.yml',
    '.github/workflows/agents-keepalive-pr.yml',
    '.github/workflows/agents-63-chatgpt-issue-sync.yml',
    '.github/workflows/agents-63-issue-intake.yml',
    '.github/workflows/agents-64-pr-comment-commands.yml',
    '.github/workflows/agents-74-pr-body-writer.yml',
    '.github/workflows/agents-pr-meta.yml',
    '.github/workflows/agents-pr-meta-v2.yml',
    '.github/workflows/agents-pr-meta-v3.yml',
    '.github/workflows/agents-verify-to-issue.yml',
    '.github/workflows/agents-belt-dispatcher.yml',
    '.github/workflows/agents-belt-worker.yml',
    '.github/workflows/agents-belt-conveyor.yml',
  ];

  for (const filename of allowlistedPaths) {
    const result = evaluateGuard({
      files: [{
        filename,
        status: 'removed',
      }],
    });

    assert.equal(result.blocked, false, filename);
    assert.equal(result.fatalViolations.length, 0, filename);
  }
});

test('blocks consumer-only allowlisted workflow removals in Workflows repo', () => {
  const result = evaluateGuard({
    repository: 'stranske/Workflows',
    files: [{
      filename: '.github/workflows/agents-autofix-loop.yml',
      status: 'removed',
    }],
  });

  assert.equal(result.blocked, true);
  assert.ok(result.fatalViolations.some((reason) => reason.includes('was deleted')));
});

test('uses GITHUB_REPOSITORY when evaluating consumer-only removals', () => {
  const previousRepository = process.env.GITHUB_REPOSITORY;
  process.env.GITHUB_REPOSITORY = 'stranske/Workflows';

  try {
    const result = evaluateGuard({
      files: [{
        filename: '.github/workflows/agents-autofix-loop.yml',
        status: 'removed',
      }],
    });

    assert.equal(result.blocked, true);
    assert.ok(result.fatalViolations.some((reason) => reason.includes('was deleted')));
  } finally {
    if (previousRepository === undefined) {
      delete process.env.GITHUB_REPOSITORY;
    } else {
      process.env.GITHUB_REPOSITORY = previousRepository;
    }
  }
});

test('allows consumer-only allowlisted workflow removals in consumer repos', () => {
  const result = evaluateGuard({
    repository: 'stranske/Template',
    files: [{
      filename: '.github/workflows/agents-autofix-loop.yml',
      status: 'removed',
    }],
  });

  assert.equal(result.blocked, false);
  assert.equal(result.fatalViolations.length, 0);
});

test('blocks renames of allowlisted removal paths', () => {
  const result = evaluateGuard({
    repository: 'stranske/Template',
    files: [{
      filename: '.github/workflows/agents-new-entrypoint.yml',
      previous_filename: '.github/workflows/agents-autofix-loop.yml',
      status: 'renamed',
    }],
  });

  assert.equal(result.blocked, true);
  assert.ok(result.fatalViolations.some((reason) => reason.includes('was renamed')));
});

test('allows archive renames of allowlisted removal paths', () => {
  const result = evaluateGuard({
    repository: 'stranske/Template',
    files: [{
      filename: 'archives/deprecated-workflows/agents-autofix-loop.yml',
      previous_filename: '.github/workflows/agents-autofix-loop.yml',
      status: 'renamed',
    }],
  });

  assert.equal(result.blocked, false);
  assert.equal(result.fatalViolations.length, 0);
});

test('allows renames into retired workflow archive directory', () => {
  const result = evaluateGuard({
    repository: 'stranske/Template',
    files: [{
      filename: '.github/workflows/archive/agents-autofix-loop.yml',
      previous_filename: '.github/workflows/agents-autofix-loop.yml',
      status: 'renamed',
    }],
  });

  assert.equal(result.blocked, false);
  assert.equal(result.fatalViolations.length, 0);
});

test('allows renames into legacy workflows-archive directory', () => {
  const result = evaluateGuard({
    repository: 'stranske/Travel-Plan-Permission',
    files: [{
      filename: '.github/workflows-archive/agents-autofix-loop.yml',
      previous_filename: '.github/workflows/agents-autofix-loop.yml',
      status: 'renamed',
    }],
  });

  assert.equal(result.blocked, false);
  assert.equal(result.fatalViolations.length, 0);
});

test('blocks consumer-only archive renames in Workflows repo', () => {
  const result = evaluateGuard({
    repository: 'stranske/Workflows',
    files: [{
      filename: 'archives/deprecated-workflows/agents-autofix-loop.yml',
      previous_filename: '.github/workflows/agents-autofix-loop.yml',
      status: 'renamed',
    }],
  });

  assert.equal(result.blocked, true);
  assert.ok(result.fatalViolations.some((reason) => reason.includes('was renamed')));
});

test('does not allow label-only bypass without codeowner approval', () => {
  const result = evaluateGuard({
    files: [protectedFile],
    codeownersContent,
    labels: [{ name: 'agents:allow-change' }],
    authorLogin: 'someone',
  });

  assert.equal(result.blocked, true);
  assert.equal(result.hasAllowLabel, true);
  assert.equal(result.needsApproval, true);
  assert.ok(result.failureReasons.some((reason) => reason.includes('Request approval from a CODEOWNER')));
});

test('allows dependency bot action version updates with allow-change label', () => {
  const result = evaluateGuard({
    files: [{ ...protectedFile, patch: actionVersionPatch }],
    codeownersContent: '.github/workflows/agents-foo.yml @octo/security',
    labels: [{ name: 'agents:allow-change' }],
    authorLogin: 'renovate[bot]',
  });

  assert.equal(result.blocked, false);
  assert.equal(result.hasAllowLabel, true);
  assert.equal(result.hasDependencyUpgradeBypass, true);
  assert.equal(result.protectedChangesAreDependencyOnly, true);
  assert.equal(result.needsApproval, false);
});

test('allows maintainer action version updates with allow-change label', () => {
  const result = evaluateGuard({
    files: [{ ...protectedFile, patch: actionVersionPatch }],
    codeownersContent: '.github/workflows/agents-foo.yml @octo/security',
    labels: [{ name: 'agents:allow-change' }],
    authorLogin: 'stranske',
    authorAssociation: 'OWNER',
  });

  assert.equal(result.blocked, false);
  assert.equal(result.hasAllowLabel, true);
  assert.equal(result.hasDependencyUpgradeBypass, true);
  assert.equal(result.protectedChangesAreDependencyOnly, true);
  assert.equal(result.needsApproval, false);
});

test('blocks labeled maintainer edits that change workflow logic', () => {
  const result = evaluateGuard({
    files: [{ ...protectedFile, patch: workflowLogicPatch }],
    codeownersContent: '.github/workflows/agents-foo.yml @octo/security',
    labels: [{ name: 'agents:allow-change' }],
    authorLogin: 'stranske',
    authorAssociation: 'OWNER',
  });

  assert.equal(result.blocked, true);
  assert.equal(result.hasAllowLabel, true);
  assert.equal(result.hasDependencyUpgradeBypass, false);
  assert.equal(result.protectedChangesAreDependencyOnly, false);
  assert.equal(result.needsApproval, true);
  assert.ok(result.failureReasons.some((reason) => reason.includes('Request approval from a CODEOWNER')));
});

test('blocks labeled maintainer edits that only change uses-line comments', () => {
  const result = evaluateGuard({
    files: [{ ...protectedFile, patch: usesCommentOnlyPatch }],
    codeownersContent: '.github/workflows/agents-foo.yml @octo/security',
    labels: [{ name: 'agents:allow-change' }],
    authorLogin: 'stranske',
    authorAssociation: 'OWNER',
  });

  assert.equal(result.blocked, true);
  assert.equal(result.hasDependencyUpgradeBypass, false);
  assert.equal(result.protectedChangesAreDependencyOnly, false);
  assert.equal(result.needsApproval, true);
});

test('blocks labeled maintainer edits that swap actions between uses lines', () => {
  const result = evaluateGuard({
    files: [{ ...protectedFile, patch: swappedActionPatch }],
    codeownersContent: '.github/workflows/agents-foo.yml @octo/security',
    labels: [{ name: 'agents:allow-change' }],
    authorLogin: 'stranske',
    authorAssociation: 'OWNER',
  });

  assert.equal(result.blocked, true);
  assert.equal(result.hasDependencyUpgradeBypass, false);
  assert.equal(result.protectedChangesAreDependencyOnly, false);
  assert.equal(result.needsApproval, true);
});

test('requires explicit approval when codeowners only list a team', () => {
  const result = evaluateGuard({
    files: [protectedFile],
    codeownersContent: '.github/workflows/agents-foo.yml @octo/security',
    labels: [{ name: 'agents:allow-change' }],
    authorLogin: 'someone',
  });

  assert.equal(result.blocked, true);
  assert.equal(result.hasAllowLabel, true);
  assert.equal(result.needsApproval, true);
  assert.ok(result.failureReasons.some((reason) => reason.includes('Request approval from a CODEOWNER.')));
});

test('validatePullRequestTargetSafety skips checks for non pull_request_target events', () => {
  const result = validatePullRequestTargetSafety({
    eventName: 'pull_request',
    fsModule: {
      readFileSync() {
        throw new Error('unexpected read');
      },
    },
  });

  assert.deepEqual(result, { checked: false, violations: [] });
});

test('validatePullRequestTargetSafety blocks unsafe checkout and secrets usage', () => {
  const workflowSource = [
    'on: pull_request_target',
    'jobs:',
    '  test:',
    '    runs-on: ubuntu-latest',
    '    steps:',
    '      - uses: actions/checkout@v4',
    '        with:',
    '          ref: ${{ github.event.pull_request.head.sha }}',
    '      - run: |',
    '          echo ${{ secrets.MY_SECRET }}',
  ].join('\n');

  assert.throws(
    () => validatePullRequestTargetSafety({
      eventName: 'pull_request_target',
      workflowPath: '.github/workflows/agents-guard.yml',
      workspaceRoot: process.cwd(),
      fsModule: { readFileSync: () => workflowSource },
    }),
    /Unsafe pull_request_target usage detected/,
  );
});

test('validatePullRequestTargetSafety allows safe pull_request_target workflow', () => {
  const workflowSource = [
    'on: pull_request_target',
    'jobs:',
    '  test:',
    '    runs-on: ubuntu-latest',
    '    steps:',
    '      - uses: actions/checkout@v4',
    '        with:',
    '          fetch-depth: 1',
    '      - run: echo "hello"',
  ].join('\n');

  const result = validatePullRequestTargetSafety({
    eventName: 'pull_request_target',
    workflowPath: '.github/workflows/agents-guard.yml',
    workspaceRoot: process.cwd(),
    fsModule: { readFileSync: () => workflowSource },
  });

  assert.deepEqual(result, { checked: true, violations: [] });
});

test('validatePullRequestTargetSafety throws when workflow file cannot be read', () => {
  assert.throws(
    () => validatePullRequestTargetSafety({
      eventName: 'pull_request_target',
      workflowPath: '.github/workflows/agents-guard.yml',
      workspaceRoot: process.cwd(),
      fsModule: { readFileSync: () => { throw new Error('no access'); } },
    }),
    /Failed to read \.github\/workflows\/agents-guard\.yml: no access/,
  );
});

const sampleRegistryText = [
  'agents:',
  '  codex:',
  '    enabled: true',
  '  gemini:',
  '    enabled: true',
  '  disabled_agent:',
  '    enabled: false',
].join('\n');

function buildAuthoritativePr(overrides = {}) {
  return {
    number: 5664,
    state: 'open',
    changed_files: 1,
    user: { login: 'stranske' },
    author_association: 'OWNER',
    head: {
      sha: '92590e3ea1d01c48c24b4f79cd2bf62304db44fe',
      repo: { id: 1117447156, full_name: 'stranske/Workflows' },
    },
    base: {
      ref: 'main',
      sha: '3124550aefb1e4bcefc0c9df03c5c78cfd8ba697',
      repo: { id: 1117447156, full_name: 'stranske/Workflows', default_branch: 'main' },
    },
    ...overrides,
  };
}

test('evaluatePullRequestAttribution produces receipt for same-head routing-label change', () => {
  const result = evaluatePullRequestAttribution({
    pr: buildAuthoritativePr(),
    files: [{ filename: 'docs/guide.md', status: 'modified' }],
    labels: [{ name: 'agent:codex' }, { name: 'agents:local-loop' }],
    reviews: [],
    codeownersContent: '.github/workflows/** @stranske',
    registryText: sampleRegistryText,
    expectedPrNumber: 5664,
    expectedHeadSha: '92590e3ea1d01c48c24b4f79cd2bf62304db44fe',
    expectedBaseSha: '3124550aefb1e4bcefc0c9df03c5c78cfd8ba697',
    expectedRepository: 'stranske/Workflows',
    actor: 'stranske',
    requireActor: true,
  });

  assert.equal(result.eligible, true);
  assert.equal(result.blocked, false);
  assert.equal(result.state, 'success');
  assert.equal(result.attribution.sameRepository, true);
  assert.equal(result.attribution.actor, 'stranske');
  assert.deepEqual(result.policyLabels, ['agent:codex']);
  const expectedDigest = policyFingerprint(['agent:codex']);
  assert.equal(result.policyFingerprint, expectedDigest);
  assert.equal(
    result.description,
    `[guard-pr:5664] Health 45 Agents Guard passed. [guard-policy-sha256:${expectedDigest}]`,
  );
});

test('evaluatePullRequestAttribution blocks protected-file removal without success receipt', () => {
  const result = evaluatePullRequestAttribution({
    pr: buildAuthoritativePr(),
    files: [{ filename: '.github/workflows/agents-guard.yml', status: 'removed' }],
    labels: [{ name: 'agent:codex' }],
    reviews: [{ user: { login: 'stranske' }, state: 'APPROVED' }],
    codeownersContent: '.github/workflows/** @stranske',
    registryText: sampleRegistryText,
    expectedHeadSha: '92590e3ea1d01c48c24b4f79cd2bf62304db44fe',
    actor: 'stranske',
    requireActor: true,
  });

  assert.equal(result.eligible, true);
  assert.equal(result.blocked, true);
  assert.equal(result.state, 'failure');
  assert.ok(!result.description.includes('guard-policy-sha256'));
  assert.ok(result.evaluation.fatalViolations.some((v) => v.includes('was deleted')));
});

test('evaluatePullRequestAttribution rejects closed PR, superseded head, drifted base, stale labels, and incomplete files', () => {
  const baseArgs = {
    pr: buildAuthoritativePr(),
    files: [{ filename: 'docs/guide.md', status: 'modified' }],
    labels: [{ name: 'agent:codex' }],
    registryText: sampleRegistryText,
    expectedHeadSha: '92590e3ea1d01c48c24b4f79cd2bf62304db44fe',
    expectedBaseSha: '3124550aefb1e4bcefc0c9df03c5c78cfd8ba697',
    actor: 'stranske',
    requireActor: true,
  };

  assert.throws(
    () => evaluatePullRequestAttribution({ ...baseArgs, pr: buildAuthoritativePr({ state: 'closed' }) }),
    /is not open/,
  );
  assert.throws(
    () => evaluatePullRequestAttribution({ ...baseArgs, expectedHeadSha: 'a'.repeat(40) }),
    /head has been superseded/,
  );
  assert.throws(
    () => evaluatePullRequestAttribution({ ...baseArgs, expectedBaseSha: 'b'.repeat(40) }),
    /base SHA drifted/,
  );
  assert.throws(
    () => evaluatePullRequestAttribution({ ...baseArgs, actor: '' }),
    /actor attribution is missing/,
  );
  assert.throws(
    () => evaluatePullRequestAttribution({ ...baseArgs, files: [] }),
    /changed-file evidence is incomplete/,
  );
  assert.throws(
    () => evaluatePullRequestAttribution({
      ...baseArgs,
      files: [{ filename: '.github/workflows/agents-guard.yml' }],
    }),
    /changed-file status is missing or invalid/,
  );
  assert.throws(
    () => evaluatePullRequestAttribution({
      ...baseArgs,
      files: [{ filename: '.github/workflows/agents-guard.yml', status: 'MODIFIED' }],
    }),
    /changed-file status is missing or invalid/,
  );
  assert.throws(
    () => evaluatePullRequestAttribution({ ...baseArgs, expectedLabels: [] }),
    /stale input rejected/,
  );
  assert.throws(
    () => evaluatePullRequestAttribution({ ...baseArgs, registryText: 'agents:\n  codex:\n' }),
    /enabled flag is missing/,
  );
});

test('evaluatePullRequestFromGitHub evaluates read-only and rejects mid-flight head or label drift', async () => {
  const pr = buildAuthoritativePr();
  let prCalls = 0;
  let labelCalls = 0;
  const makeGithub = ({ driftHead = false, driftLabels = false, files = [{ filename: 'docs/guide.md', status: 'modified' }] } = {}) => ({
    paginate: async (method, params) => (await method(params)).data,
    rest: {
      pulls: {
        get: async () => {
          prCalls += 1;
          if (driftHead && prCalls > 1) {
            return { data: { ...pr, head: { ...pr.head, sha: 'f'.repeat(40) } } };
          }
          return { data: pr };
        },
        listFiles: async () => ({ data: files }),
        listReviews: async () => ({ data: [] }),
      },
      issues: {
        listLabelsOnIssue: async () => {
          labelCalls += 1;
          if (driftLabels && labelCalls > 1) {
            return { data: [{ name: 'agent:gemini' }] };
          }
          return { data: [{ name: 'agent:codex' }] };
        },
      },
      repos: {
        getContent: async ({ path: filePath, ref }) => {
          assert.equal(ref, pr.base.sha);
          if (filePath === '.github/agents/registry.yml') {
            return { data: { type: 'file', encoding: 'base64', content: Buffer.from(sampleRegistryText).toString('base64') } };
          }
          return { data: { type: 'file', encoding: 'base64', content: Buffer.from('.github/workflows/** @stranske\n').toString('base64') } };
        },
      },
    },
  });

  const ok = await evaluatePullRequestFromGitHub({
    github: makeGithub(),
    owner: 'stranske',
    repo: 'Workflows',
    prNumber: 5664,
    expectedHeadSha: pr.head.sha,
    actor: 'stranske',
    requireActor: true,
  });
  assert.equal(ok.readOnly, true);
  assert.equal(ok.blocked, false);
  assert.equal(ok.state, 'success');
  assert.equal(ok.policyFingerprint, policyFingerprint(['agent:codex']));

  prCalls = 0;
  labelCalls = 0;
  await assert.rejects(
    () => evaluatePullRequestFromGitHub({
      github: makeGithub({ driftHead: true }),
      owner: 'stranske',
      repo: 'Workflows',
      prNumber: 5664,
      expectedHeadSha: pr.head.sha,
      actor: 'stranske',
      requireActor: true,
    }),
    /PR binding changed during evaluation/,
  );

  prCalls = 0;
  labelCalls = 0;
  await assert.rejects(
    () => evaluatePullRequestFromGitHub({
      github: makeGithub({ driftLabels: true }),
      owner: 'stranske',
      repo: 'Workflows',
      prNumber: 5664,
      expectedHeadSha: pr.head.sha,
      actor: 'stranske',
      requireActor: true,
    }),
    /PR policy labels changed during evaluation/,
  );
});

test('evaluatePullRequestAttribution enforces current-head CODEOWNER approval on fork control files', () => {
  const forkPr = buildAuthoritativePr({
    user: { login: 'external-contributor' },
    author_association: 'NONE',
    head: {
      sha: '92590e3ea1d01c48c24b4f79cd2bf62304db44fe',
      repo: { id: 999, full_name: 'external-contributor/Workflows' },
    },
  });
  const baseArgs = {
    pr: forkPr,
    files: [{ filename: '.github/scripts/helper.js', status: 'modified' }],
    labels: [{ name: 'agent:codex' }],
    codeownersContent: '.github/workflows/** @stranske\n.github/scripts/** @stranske\n',
    registryText: sampleRegistryText,
    expectedHeadSha: forkPr.head.sha,
    actor: 'stranske',
    requireActor: true,
  };

  // Unapproved fork control-file change is blocked.
  const unapproved = evaluatePullRequestAttribution({ ...baseArgs, reviews: [] });
  assert.equal(unapproved.blocked, true);
  assert.equal(unapproved.state, 'failure');
  assert.ok(!unapproved.description.includes('guard-policy-sha256'));

  // Stale-commit CODEOWNER approval on an earlier SHA is blocked.
  const staleApproval = evaluatePullRequestAttribution({
    ...baseArgs,
    reviews: [{ user: { login: 'stranske' }, state: 'APPROVED', commit_id: '0'.repeat(40) }],
  });
  assert.equal(staleApproval.blocked, true);
  assert.equal(staleApproval.state, 'failure');

  // Current-head CODEOWNER approval allows trusted recovery.
  const approved = evaluatePullRequestAttribution({
    ...baseArgs,
    reviews: [{ user: { login: 'stranske' }, state: 'APPROVED', commit_id: forkPr.head.sha }],
  });
  assert.equal(approved.blocked, false);
  assert.equal(approved.state, 'success');
  assert.ok(approved.description.includes(`[guard-policy-sha256:${policyFingerprint(['agent:codex'])}]`));

  // Subsequent non-decision comments (on current head or older commit) do not clear approval.
  const commentedAfterApproval = evaluatePullRequestAttribution({
    ...baseArgs,
    reviews: [
      { user: { login: 'stranske' }, state: 'APPROVED', commit_id: forkPr.head.sha },
      { user: { login: 'stranske' }, state: 'COMMENTED', commit_id: forkPr.head.sha },
      { user: { login: 'stranske' }, state: 'COMMENTED', commit_id: '0'.repeat(40) },
    ],
  });
  assert.equal(commentedAfterApproval.blocked, false);
  assert.equal(commentedAfterApproval.state, 'success');

  // Explicit blocking decisions or dismissals revoke an earlier current-head approval.
  for (const revokingState of ['CHANGES_REQUESTED', 'DISMISSED']) {
    const revoked = evaluatePullRequestAttribution({
      ...baseArgs,
      reviews: [
        { user: { login: 'stranske' }, state: 'APPROVED', commit_id: forkPr.head.sha },
        { user: { login: 'stranske' }, state: revokingState, commit_id: forkPr.head.sha },
      ],
    });
    assert.equal(revoked.blocked, true, revokingState);
    assert.equal(revoked.state, 'failure', revokingState);
  }

  // Unanchored approval without commit_id is rejected on fork control files.
  const unanchored = evaluatePullRequestAttribution({
    ...baseArgs,
    reviews: [{ user: { login: 'stranske' }, state: 'APPROVED' }],
  });
  assert.equal(unanchored.blocked, true);
  assert.equal(unanchored.state, 'failure');

  // Unowned fork control path fails closed and never falls back to owners of unrelated rules.
  const unownedControlPath = evaluatePullRequestAttribution({
    ...baseArgs,
    files: [{ filename: 'tools/post_ci_summary.py', status: 'modified' }],
    reviews: [{ user: { login: 'stranske' }, state: 'APPROVED', commit_id: forkPr.head.sha }],
  });
  assert.equal(unownedControlPath.blocked, true);
  assert.equal(unownedControlPath.state, 'failure');
});

test('publishPullRequestGuardStatusFromGitHub publishes trusted fork control-file recovery and enforces negative controls', async () => {
  const forkPr = buildAuthoritativePr({
    user: { login: 'external-contributor' },
    author_association: 'NONE',
    head: {
      sha: '92590e3ea1d01c48c24b4f79cd2bf62304db44fe',
      repo: { id: 999, full_name: 'external-contributor/Workflows' },
    },
  });
  const makeClient = ({
    pr = forkPr,
    files = [{ filename: '.github/workflows/agents-guard.yml', status: 'modified' }],
    labels = [{ name: 'agent:codex' }],
    reviews = [{ user: { login: 'stranske' }, state: 'APPROVED', commit_id: forkPr.head.sha }],
    finalReviews = null,
    statuses = [],
    driftBeforeWrite = false,
  } = {}) => {
    const writes = [];
    let prReads = 0;
    let reviewReads = 0;
    return {
      writes,
      github: {
        paginate: async (method, params) => (await method(params)).data,
        rest: {
          pulls: {
            get: async () => {
              prReads += 1;
              if (driftBeforeWrite && prReads >= 3) {
                return { data: { ...pr, head: { ...pr.head, sha: 'e'.repeat(40) } } };
              }
              return { data: pr };
            },
            listFiles: async () => ({ data: files }),
            listReviews: async () => {
              reviewReads += 1;
              if (finalReviews !== null && reviewReads >= 2) {
                return { data: finalReviews };
              }
              return { data: reviews };
            },
          },
          issues: {
            listLabelsOnIssue: async () => ({ data: labels }),
          },
          repos: {
            getContent: async ({ path: filePath, ref }) => {
              assert.equal(ref, pr.base.sha);
              if (filePath === '.github/agents/registry.yml') {
                return { data: { type: 'file', encoding: 'base64', content: Buffer.from(sampleRegistryText).toString('base64') } };
              }
              return { data: { type: 'file', encoding: 'base64', content: Buffer.from('.github/workflows/** @stranske\n.github/scripts/** @stranske\n').toString('base64') } };
            },
            listCommitStatusesForRef: async () => ({ data: statuses }),
            createCommitStatus: async (params) => {
              writes.push(params);
              return { data: { id: 777, ...params } };
            },
          },
        },
      },
    };
  };

  // Approved fork control-file edit publishes current success receipt.
  const approvedClient = makeClient();
  const approved = await publishPullRequestGuardStatusFromGitHub({
    github: approvedClient.github,
    owner: 'stranske',
    repo: 'Workflows',
    prNumber: 5664,
    expectedHeadSha: forkPr.head.sha,
    actor: 'stranske',
    runId: 9001,
    runAttempt: 1,
  });
  assert.equal(approved.published, true);
  assert.equal(approved.state, 'success');
  assert.equal(approvedClient.writes.length, 1);
  assert.equal(approvedClient.writes[0].state, 'success');
  assert.equal(approvedClient.writes[0].context, 'Health 45 Agents Guard / guard');
  assert.ok(approvedClient.writes[0].description.endsWith(`[guard-policy-sha256:${policyFingerprint(['agent:codex'])}]`));

  // Protected-file deletion publishes failure without policy receipt even with approval.
  const deletedClient = makeClient({
    files: [{ filename: '.github/workflows/agents-guard.yml', status: 'removed' }],
  });
  const deleted = await publishPullRequestGuardStatusFromGitHub({
    github: deletedClient.github,
    owner: 'stranske',
    repo: 'Workflows',
    prNumber: 5664,
    expectedHeadSha: forkPr.head.sha,
    actor: 'stranske',
    runId: 9002,
    runAttempt: 1,
  });
  assert.equal(deleted.published, true);
  assert.equal(deleted.blocked, true);
  assert.equal(deleted.state, 'failure');
  assert.equal(deletedClient.writes[0].state, 'failure');
  assert.ok(!deletedClient.writes[0].description.includes('guard-policy-sha256'));

  // Ineligible dispatch after removing routing label invalidates stale green receipt.
  const revokedClient = makeClient({
    files: [{ filename: 'docs/guide.md', status: 'modified' }],
    labels: [],
    statuses: [{
      context: 'Health 45 Agents Guard / guard',
      state: 'success',
      description: `[guard-pr:5664] Health 45 Agents Guard passed. [guard-policy-sha256:${policyFingerprint(['agent:codex'])}]`,
      target_url: 'https://github.com/stranske/Workflows/actions/runs/8000',
    }],
  });
  const revoked = await publishPullRequestGuardStatusFromGitHub({
    github: revokedClient.github,
    owner: 'stranske',
    repo: 'Workflows',
    prNumber: 5664,
    expectedHeadSha: forkPr.head.sha,
    actor: 'stranske',
    runId: 9003,
    runAttempt: 1,
  });
  assert.equal(revoked.published, true);
  assert.equal(revoked.state, 'failure');
  assert.ok(revokedClient.writes[0].description.includes('policy changed'));

  // Head drift immediately before publication aborts with zero status writes.
  const driftedClient = makeClient({ driftBeforeWrite: true });
  await assert.rejects(
    () => publishPullRequestGuardStatusFromGitHub({
      github: driftedClient.github,
      owner: 'stranske',
      repo: 'Workflows',
      prNumber: 5664,
      expectedHeadSha: forkPr.head.sha,
      actor: 'stranske',
      runId: 9004,
      runAttempt: 1,
    }),
    /PR binding changed before trusted status publication/,
  );
  assert.equal(driftedClient.writes.length, 0);

  // Dismissed CODEOWNER approval immediately before publication aborts with zero status writes.
  const dismissedClient = makeClient({
    files: [{ filename: '.github/scripts/helper.js', status: 'modified' }],
    reviews: [{ user: { login: 'stranske' }, state: 'APPROVED', commit_id: forkPr.head.sha }],
    finalReviews: [{ user: { login: 'stranske' }, state: 'DISMISSED', commit_id: forkPr.head.sha }],
  });
  await assert.rejects(
    () => publishPullRequestGuardStatusFromGitHub({
      github: dismissedClient.github,
      owner: 'stranske',
      repo: 'Workflows',
      prNumber: 5664,
      expectedHeadSha: forkPr.head.sha,
      actor: 'stranske',
      runId: 9005,
      runAttempt: 1,
    }),
    /Fork control-surface CODEOWNER approval changed before trusted status publication/,
  );
  assert.equal(dismissedClient.writes.length, 0);
});
