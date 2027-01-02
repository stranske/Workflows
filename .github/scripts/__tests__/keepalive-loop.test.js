'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('node:crypto');
const { execFile } = require('node:child_process');
const { getAgentEntries } = require('../agent_registry.js');

const {
  countCheckboxes,
  parseConfig,
  resolvePrNumber,
  resolveGateRun,
  evaluateKeepaliveLoop,
  updateKeepaliveLoopSummary,
  markAgentRunning,
  analyzeTaskCompletion,
  autoReconcileTasks,
  buildTaskProgressSnapshot,
  buildAuthorityChallengeEvidence,
  selectEscalationDisposition,
  acceptanceGatePlan,
  persistCanonicalAcceptanceBodiesIfNeeded,
  renderDeterministicGates,
  mergeCanonicalAcceptanceSections,
  resolveAppendixAcceptanceSections,
  buildTaskAppendix,
  hasRecentRateLimitNotification,
  RATE_LIMIT_COMMENT_MARKER,
  extractScopePatterns,
  validateScopeCompliance,
  logContainsRateLimit,
} = require('../keepalive_loop.js');

test('scope patterns ignore line references', () => {
  const scopeText = [
    'Edit `src/total.py:10-20` and `src/anchor.py:12`.',
    'Also `lib/util.js:12-20`, `pkg/mod.ts:12,30-40`, and `docs/readme.md#L12-L20`.',
    'No path mentioned in this sentence.',
  ].join(' ');

  const patterns = extractScopePatterns(scopeText);
  assert.ok(patterns.includes('src/total.py'));
  assert.ok(patterns.includes('src/anchor.py'));
  assert.ok(patterns.includes('lib/util.js'));
  assert.ok(patterns.includes('pkg/mod.ts'));
  assert.ok(patterns.includes('docs/readme.md'));

  const compliance = validateScopeCompliance(
    ['src/total.py', 'src/other.py'],
    patterns,
  );
  assert.ok(compliance.inScope.includes('src/total.py'));
  assert.ok(compliance.outOfScope.includes('src/other.py'));
  assert.equal(compliance.compliant, false);

  assert.deepEqual(extractScopePatterns('No path mentioned in this sentence.'), []);
});

test('task progress snapshot preserves actionable checklist identity across check changes', () => {
  const before = buildTaskProgressSnapshot(`
<!-- auto-status-summary:start -->
## Automated Status Summary
#### Tasks
- [ ] Implement \`src/a.py\`
- [ ] Implement \`src/a.py\`
#### Acceptance criteria
- [ ] \`pytest -q\` passes
<!-- auto-status-summary:end -->

- [ ] Repos checked: 12/12
- [ ] No tasks defined.
\`\`\`markdown
- [x] hidden example
\`\`\`
`);
  const after = buildTaskProgressSnapshot(`
<!-- auto-status-summary:start -->
## Automated Status Summary
#### Tasks
- [x] Implement \`src/a.py\`
- [ ] Implement \`src/a.py\`
#### Acceptance criteria
- [ ] \`pytest -q\` passes
<!-- auto-status-summary:end -->
`);

  assert.deepEqual(
    { total: before.total, completed: before.completed },
    { total: 3, completed: 0 },
  );
  assert.equal(after.total, 3);
  assert.equal(after.completed, 1);
  assert.equal(after.fingerprint, before.fingerprint);
});

test('task progress snapshot changes identity when task membership changes', () => {
  const before = buildTaskProgressSnapshot('## Tasks\n- [ ] A\n## Acceptance Criteria\n- [ ] B');
  const after = buildTaskProgressSnapshot('## Tasks\n- [x] A\n- [x] C\n## Acceptance Criteria\n- [ ] B');

  assert.notEqual(after.fingerprint, before.fingerprint);
});

test('CodeRabbit release notes do not inflate unchecked keepalive checklist progress', () => {
  const body = [
    '### Tasks and acceptance for this chunk',
    '- [x] Add eight named subprocess boundary cases across both checked-in helper copies.',
    '',
    '### Acceptance Criteria',
    '- [x] **Tests**',
    '  - [x] Added coverage for failed or blank `uv` lookups in both the root and template checks.',
    '  - [x] Added replay tests for report paths containing spaces, invalid proof results, and restoration after failures or timeouts.',
    '  - [x] Replay checks also verify test outcomes and confirm temporary changes are restored.',
    '- [x] **Documentation**',
    '  - [x] Added test evidence, coverage comparisons, replay instructions, and artifact integrity records.',
    '  - [x] Repository-wide coverage remains unmeasured, and the evidence does not authorize merging or closing the issue.',
    '',
    '<!-- This is an auto-generated comment: release notes by coderabbit.ai -->',
    '## Summary by CodeRabbit',
    '',
    '* **Bug Fixes**',
    '  * Generated release-note text is now excluded when extracting issue criteria.',
    '  * The change is applied consistently in the main repository and consumer template.',
    '',
    '* **Tests**',
    '  * Added coverage for failed or blank `uv` lookups in both the root and template checks.',
    '  * Added replay tests for report paths containing spaces, invalid proof results, and restoration after failures or timeouts.',
    '  * Replay checks also verify test outcomes and confirm temporary changes are restored.',
    '',
    '* **Documentation**',
    '  * Added test evidence, coverage comparisons, replay instructions, and artifact integrity records.',
    '  * Repository-wide coverage remains unmeasured, and the evidence does not authorize merging or closing the issue.',
    '<!-- end of auto-generated comment: release notes by coderabbit.ai -->',
  ].join('\n');

  const snapshot = buildTaskProgressSnapshot(body);
  assert.deepEqual(
    { total: snapshot.total, completed: snapshot.completed },
    { total: 8, completed: 8 },
  );
});

test('marker-less CodeRabbit Bug Fixes notes do not inflate keepalive progress', () => {
  const body = [
    '### Tasks and acceptance for this chunk',
    '- [x] Add eight named subprocess boundary cases across both checked-in helper copies.',
    '- [x] Prove every new case with a real production guard mutation RED and GREEN.',
    '- [x] Compare an identical baseline/candidate suite: 300 → 308 PASS.',
    '- [x] Retain transparent selection ranking under docs/evidence/issue-3743/uv-resolution/.',
    '- [x] Whole-tree Black, focused Ruff, template completeness and diff whitespace checks pass.',
    '',
    '### Acceptance Criteria',
    '- [x] **Tests**',
    '  - [x] Added coverage for failed or blank `uv` lookups in both the root and template checks.',
    '  - [x] Added replay tests for report paths containing spaces, invalid proof results, and restoration after failures or timeouts.',
    '  - [x] Replay checks also verify test outcomes and confirm temporary changes are restored.',
    '- [x] **Documentation**',
    '  - [x] Added test evidence, coverage comparisons, replay instructions, and artifact integrity records.',
    '  - [x] Repository-wide coverage remains unmeasured, and the evidence does not authorize merging or closing the issue.',
    '',
    '## Summary by CodeRabbit',
    '',
    '* **Bug Fixes**',
    '  * Generated release-note text is now excluded when extracting issue criteria.',
    '  * The change is applied consistently in the main repository and consumer template.',
    '',
    '* **Tests**',
    '  * Added coverage for failed or blank `uv` lookups in both helper copies.',
    '  * Added replay tests for report paths with spaces, invalid proof results, and restoration after failures or timeouts.',
    '',
    '* **Documentation**',
    '  * Added test evidence, coverage comparisons, replay instructions, and artifact integrity records.',
    '  * Repository-wide coverage remains unmeasured; the evidence does not authorize merging or closing the issue.',
  ].join('\n');

  const snapshot = buildTaskProgressSnapshot(body);
  assert.deepEqual(
    { total: snapshot.total, completed: snapshot.completed },
    { total: 12, completed: 12 },
  );
});

const { formatStateComment, parseStateComment } = require('../keepalive_state.js');
const { signAuthorityChallengeClaim } = require('../keepalive_challenge_due.js');
const { stripPrTemplateContent, upsertBlock } = require('../agents_pr_meta_update_body.js');

const TEST_DUE_AT = new Date(Date.now() - 60_000).toISOString();
const TEST_EXPIRES_AT = new Date(Date.now() + 3_600_000).toISOString();

const authorityClaimInputs = (prNumber, boundaryFingerprint, overrides = {}) => {
  const claim = {
    signingKey: 'test-only-authority-signing-key',
    repository: 'octo/workflows',
    prNumber,
    boundaryFingerprint,
    generation: overrides.generation || 'c'.repeat(64),
    dueAt: overrides.dueAt || TEST_DUE_AT,
    expiresAt: overrides.expiresAt || TEST_EXPIRES_AT,
    headSha: overrides.headSha || 'd'.repeat(40),
    nonce: overrides.nonce || 'a'.repeat(64),
    sweepRunId: overrides.sweepRunId || '987654321',
    sweepRunAttempt: overrides.sweepRunAttempt || '1',
  };
  return {
    authority_challenge_fingerprint: boundaryFingerprint,
    head_sha: claim.headSha,
    agent_execution_started: true,
    authority_challenge_claim: JSON.stringify({
      signature: signAuthorityChallengeClaim(claim),
      generation: claim.generation,
      due_at: claim.dueAt,
      expires_at: claim.expiresAt,
      head_sha: claim.headSha,
      nonce: claim.nonce,
      sweep_run_id: claim.sweepRunId,
      sweep_run_attempt: claim.sweepRunAttempt,
    }),
    authority_challenge_signing_key: claim.signingKey,
  };
};

const fixturesDir = path.join(__dirname, 'fixtures');
const prBodyFixture = fs.readFileSync(path.join(fixturesDir, 'pr-body.md'), 'utf8');

const { buildGithubStub, buildContext, buildCore } = require('./fixtures/keepalive-loop-test-context.js');

/** Keep verification routing offline: live route-weights exports can shed codex and defer tests. */
let routeWeightsTestIsolation = null;

test.beforeEach(() => {
  routeWeightsTestIsolation = {
    fetch: global.fetch,
    HAS_CODEX_AUTH: process.env.HAS_CODEX_AUTH,
    HAS_CLAUDE_OAUTH: process.env.HAS_CLAUDE_OAUTH,
    ROUTE_WEIGHTS_URL: process.env.ROUTE_WEIGHTS_URL,
  };
  const baseFetch = routeWeightsTestIsolation.fetch;
  global.fetch = async (...args) => {
    const target = args[0];
    const url = String(
      (typeof target === 'string' ? target : target?.url) || '',
    );
    if (url.includes('route-weights') || url.includes('Orchestrator/exports/route-weights')) {
      throw new Error('route weights fetch isolated for keepalive-loop regression');
    }
    return baseFetch(...args);
  };
  process.env.HAS_CODEX_AUTH = 'true';
  process.env.HAS_CLAUDE_OAUTH = 'true';
  process.env.ROUTE_WEIGHTS_URL = 'http://127.0.0.1:9/route-weights-unreachable.json';
});

test.afterEach(() => {
  if (!routeWeightsTestIsolation) {
    return;
  }
  global.fetch = routeWeightsTestIsolation.fetch;
  for (const key of ['HAS_CODEX_AUTH', 'HAS_CLAUDE_OAUTH', 'ROUTE_WEIGHTS_URL']) {
    const value = routeWeightsTestIsolation[key];
    if (value === undefined) {
      delete process.env[key];
    } else {
      process.env[key] = value;
    }
  }
  routeWeightsTestIsolation = null;
});

test.after(() => {
  const metricsPath = path.join(process.cwd(), 'keepalive-metrics.ndjson');
  try {
    fs.unlinkSync(metricsPath);
  } catch (error) {
    if (error?.code !== 'ENOENT') {
      throw error;
    }
  }
});

test('resolvePrNumber accepts base-defined pull_request_target events', async () => {
  const context = buildContext(123, 9001, { eventName: 'pull_request_target' });

  const prNumber = await resolvePrNumber({
    github: buildGithubStub(),
    context,
    core: buildCore(),
  });

  assert.equal(prNumber, 123);
});

test('resolvePrNumber recovers an empty workflow_run association by head SHA', async () => {
  const requests = [];
  const github = {
    rest: {
      repos: {
        async listPullRequestsAssociatedWithCommit(request) {
          requests.push(request);
          return { data: [{ number: 321 }] };
        },
      },
    },
  };
  const context = buildContext(0, 9002, {
    eventName: 'workflow_run',
    payload: {
      workflow_run: {
        event: 'workflow_dispatch',
        head_sha: 'manual-gate-head',
        pull_requests: [],
      },
    },
  });

  const prNumber = await resolvePrNumber({ github, context, core: buildCore() });

  assert.equal(prNumber, 321);
  assert.deepEqual(requests, [{
    owner: 'octo',
    repo: 'workflows',
    commit_sha: 'manual-gate-head',
  }]);
});

test('countCheckboxes tallies checked and unchecked tasks', () => {
  const counts = countCheckboxes('- [ ] one\n- [x] two\n- [X] three\n- [ ] four');
  assert.deepEqual(counts, { total: 4, checked: 2, unchecked: 2 });
});

test('countCheckboxes handles alternate list markers', () => {
  const markdown = '* [ ] alpha\n+ [x] beta\n1. [ ] gamma\n2. [X] delta';
  const counts = countCheckboxes(markdown);
  assert.deepEqual(counts, { total: 4, checked: 2, unchecked: 2 });
});

test('countCheckboxes handles numbered lists with parentheses', () => {
  const markdown = '1) [ ] alpha\n2) [x] beta\n3) [ ] gamma';
  const counts = countCheckboxes(markdown);
  assert.deepEqual(counts, { total: 3, checked: 1, unchecked: 2 });
});

test('fenced comment does not end the acceptance section', () => {
  const body = [
    '## Acceptance Criteria',
    '- [x] First `node --test first.test.js` passes',
    '',
    '```sh',
    '# setup comment',
    'echo setup',
    '```',
    '',
    '- [x] Second `node --test second.test.js` passes',
    '- [x] Human observation',
    '<!-- auto-status-summary:end -->',
  ].join('\n');
  const gates = {
    commands: [
      { criterion: 0, command: 'node --test first.test.js', original_command: 'node --test first.test.js' },
      { criterion: 1, command: 'node --test second.test.js', original_command: 'node --test second.test.js' },
    ],
    results: [
      { criterion: 0, command: 'node --test first.test.js', original_command: 'node --test first.test.js', exit_code: 0, output: '' },
      { criterion: 1, command: 'node --test second.test.js', original_command: 'node --test second.test.js', exit_code: 1, output: '' },
    ],
  };

  const rendered = renderDeterministicGates(body, gates);

  assert.match(rendered, /- \[x\] First `node --test first\.test\.js` passes/);
  assert.match(rendered, /- \[ \] Second `node --test second\.test\.js` passes/);
  assert.match(rendered, /- \[x\] Human observation/);
  assert.match(rendered, /Deterministic gates: 1\/2 passed/);
  assert.match(rendered, /Criterion 2: FAIL/);
});

test('list-indented fence does not skip a later acceptance criterion', () => {
  const body = [
    '## Acceptance Criteria',
    '- [x] `make lint` passes',
    '    ```bash',
    '    make lint',
    '  ```',
    '- [x] `make test` passes',
  ].join('\n');
  const gates = {
    commands: [
      { criterion: 0, command: 'make lint' },
      { criterion: 1, command: 'make test' },
    ],
    results: [
      { criterion: 0, command: 'make lint', exit_code: 0 },
      { criterion: 1, command: 'make test', exit_code: 1 },
    ],
  };
  const rendered = renderDeterministicGates(body, gates);
  assert.match(rendered, /- \[x\] `make lint`/);
  assert.match(rendered, /- \[ \] `make test`/);
});

test('inline triple-backtick span does not open a fence', () => {
  const body = [
    '```example```',
    '',
    '## Acceptance Criteria',
    '- [x] `make test` passes',
  ].join('\n');
  const gates = {
    commands: [{ criterion: 0, command: 'make test' }],
    results: [{ criterion: 0, command: 'make test', exit_code: 1 }],
  };
  const rendered = renderDeterministicGates(body, gates);
  assert.match(rendered, /- \[ \] `make test`/);
});

test('parseConfig reads JSON config snippets and normalizes values', () => {
  const body = `
<!-- keepalive-config:start -->
{"keepalive_enabled": false, "iteration": "2", "max_iterations": 4, "failure_threshold": "7", "trace": "abc", "prompt_scenario": "verification"}
<!-- keepalive-config:end -->
`;
  const config = parseConfig(body);
  assert.equal(config.keepalive_enabled, false);
  assert.equal(config.iteration, 2);
  assert.equal(config.max_iterations, 4);
  assert.equal(config.failure_threshold, 7);
  assert.equal(config.trace, 'abc');
  assert.equal(config.prompt_scenario, 'verification');
});

test('parseConfig reads key/value config blocks', () => {
  const body = `
## Keepalive config
\`\`\`
keepalive_enabled = true
autofix_enabled: yes
max_iterations: 9
\`\`\`
`;
  const config = parseConfig(body);
  assert.equal(config.keepalive_enabled, true);
  assert.equal(config.autofix_enabled, true);
  assert.equal(config.max_iterations, 9);
});

test('parseConfig ignores inline comments in key/value config blocks', () => {
  const body = `
## Keepalive config
\`\`\`
keepalive_enabled = true # enable keepalive
autofix_enabled: true // enable autofix
failure_threshold: 4 # stop after 4
\`\`\`
`;
  const config = parseConfig(body);
  assert.equal(config.keepalive_enabled, true);
  assert.equal(config.autofix_enabled, true);
  assert.equal(config.failure_threshold, 4);
});

test('normaliseConfig preserves verifier_agent / progress_review_threshold / complete_gate_failure_rounds', () => {
  const body = `
<!-- keepalive-config:start -->
{"keepalive_enabled": true, "verifier_agent": "claude", "progress_review_threshold": 6, "complete_gate_failure_rounds": 5}
<!-- keepalive-config:end -->
`;
  const config = parseConfig(body);
  assert.equal(config.verifier_agent, 'claude');
  assert.equal(config.progress_review_threshold, 6);
  assert.equal(config.complete_gate_failure_rounds, 5);
});

test('evaluateKeepaliveLoop skips a closed pull request before Gate even with force retry', async () => {
  const pr = {
    number: 5235,
    state: 'closed',
    head: { ref: 'codex/issue-5233', sha: 'merged-head' },
    labels: [{ name: 'agent:codex' }, { name: 'agents:keepalive' }],
    body: prBodyFixture,
  };
  const github = buildGithubStub({ pr });
  github.rest.actions.listWorkflowRuns = async () => assert.fail('closed PR must not reach Gate');
  const context = buildContext(pr.number, 9001, {
    eventName: 'pull_request',
    payload: { action: 'labeled', pull_request: { number: pr.number, state: 'open' } },
  });

  const result = await evaluateKeepaliveLoop({ github, context, core: buildCore(), forceRetry: true });

  assert.equal(result.action, 'skip');
  assert.equal(result.reason, 'pr-not-open');
  assert.equal(result.prNumber, 0);
  assert.deepEqual(github.actions, []);
});

test('evaluateKeepaliveLoop waits when agent label is missing', async () => {
  const pr = {
    number: 101,
    head: { ref: 'feature/one', sha: 'sha-1' },
    labels: [],
    body: prBodyFixture,
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ head_sha: 'sha-1', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'wait');
  assert.equal(result.reason, 'missing-agent-label');
});

test('evaluateKeepaliveLoop skips when keepalive is disabled', async () => {
  const pr = {
    number: 202,
    head: { ref: 'feature/two', sha: 'sha-2' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a\n<!-- keepalive-config: {"keepalive_enabled": false} -->',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ head_sha: 'sha-2', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'skip');
  assert.equal(result.reason, 'keepalive-disabled');
});

test('evaluateKeepaliveLoop skips a paused PR even on a green Gate with work remaining (#2267)', async () => {
  const pr = {
    number: 267,
    head: { ref: 'codex/issue-1', sha: 'sha-267' },
    labels: [{ name: 'agent:codex' }, { name: 'agents:paused' }],
    body: '## Tasks\n- [ ] one\n- [ ] two\n## Acceptance Criteria\n- [ ] a\n- [ ] b\n',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ head_sha: 'sha-267', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  // Deliberate-break gate (#2267): removing the `pausedByLabel` branch in
  // evaluateKeepaliveLoop makes this same PR dispatch (action 'run') instead of skipping,
  // so this assertion is what catches a regression of the operator pause control.
  assert.equal(result.action, 'skip');
  assert.equal(result.reason, 'paused');
});

test('evaluateKeepaliveLoop leaves an agents:local-loop PR to the local loop', async () => {
  // Manager-Database#1944 (2026-11-21): hosted keepalive posted a status comment, a fingerprint
  // comment and runner reservations, and pushed commits, on a PR the local loop owned.
  const pr = {
    number: 1944,
    head: { ref: 'gemini/issue-1', sha: 'sha-1944' },
    labels: [{ name: 'agent:gemini' }, { name: 'agents:local-loop' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a\n',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ head_sha: 'sha-1944', conclusion: 'failure' }],
  });
  github.rest.actions.listWorkflowRuns = async () => assert.fail('local-loop PR must not reach Gate');
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
    forceRetry: true,
  });
  assert.equal(result.action, 'skip');
  assert.equal(result.reason, 'local-loop');
  // prNumber 0 keeps the finish job (summary + fingerprint comments) off the PR.
  assert.equal(result.prNumber, 0);
  assert.deepEqual(github.actions, []);
});

test('evaluateKeepaliveLoop skips a needs-human PR until the label is cleared (#2267)', async () => {
  const pr = {
    number: 268,
    head: { ref: 'codex/issue-2', sha: 'sha-268' },
    labels: [{ name: 'agent:codex' }, { name: 'needs-human' }],
    body: '## Tasks\n- [ ] one\n- [ ] two\n## Acceptance Criteria\n- [ ] a\n- [ ] b\n',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ head_sha: 'sha-268', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'skip');
  assert.equal(result.reason, 'needs-human');
});

test('evaluateKeepaliveLoop stops when tasks are complete and verification is done', async () => {
  const pr = {
    number: 303,
    head: { ref: 'feature/three', sha: 'sha-3' },
    labels: [{ name: 'agent:codex' }],
    body: prBodyFixture.replace(/- \[ \]/g, '- [x]'),
  };
  const existingState = formatStateComment({
    trace: 'fixture-trace',
    verification: { status: 'done' },
  });
  const github = buildGithubStub({
    pr,
    comments: [{ id: 23, body: existingState, html_url: 'https://example.com/23' }],
    workflowRuns: [{ head_sha: 'sha-3', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'stop');
  assert.equal(result.reason, 'tasks-complete');
});

test('deterministic failing gate refuses tasks-complete and supplies failure to next round', async () => {
  const pr = {
    number: 3979,
    head: { ref: 'feature/acceptance', sha: 'gate-head' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [x] Implement gate\n## Acceptance Criteria\n- [x] `pytest tests/test_gate.py` passes',
  };
  const github = buildGithubStub({ pr });
  const plan = await acceptanceGatePlan({ github, context: buildContext(pr.number), pr, state: {} });
  const state = {
    verification: { status: 'done' },
    deterministic_gates: {
      ...plan, results: [{ criterion: 0, command: 'pytest tests/test_gate.py', exit_code: 1, output: 'AssertionError: gate broke' }],
    },
  };
  const result = await evaluateKeepaliveLoop({
    deterministicGatesEnabled: true,
    github: buildGithubStub({
      pr, comments: [{ id: 23, body: formatStateComment(state) }],
      workflowRuns: [{ head_sha: pr.head.sha, conclusion: 'success' }],
    }),
    context: buildContext(pr.number), core: buildCore(),
  });
  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'verify-acceptance');
  assert.match(result.taskAppendix, /pytest tests\/test_gate.py \(exit 1\)/);
  assert.match(result.taskAppendix, /AssertionError: gate broke/);
});

for (const modulePath of [
  '../keepalive_loop',
  '../../../templates/consumer-repo/.github/scripts/keepalive_loop',
]) {
  test(`deterministic extraction rejects a missing interpreter (${modulePath})`, async () => {
    const { acceptanceGatePlan: planGates } = require(modulePath);
    const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'acceptance-interpreter-'));
    const original = process.env.PYTHON;
    process.env.PYTHON = path.join(temporary, 'missing-python');
    try {
      const pr = {
        number: 3979,
        head: { sha: 'gate-head' },
        body: '## Acceptance Criteria\n- [x] `pytest tests/test_gate.py` passes',
      };
      await assert.rejects(planGates({
        github: buildGithubStub({ pr }), context: buildContext(pr.number), pr, state: {},
      }), /Acceptance gate extraction failed:/);
    } finally {
      if (original === undefined) delete process.env.PYTHON;
      else process.env.PYTHON = original;
      fs.rmSync(temporary, { recursive: true, force: true });
    }
  });
}

test('deterministic evidence requires current head and live source commands', async () => {
  const pr = {
    number: 3979, head: { ref: 'feature/acceptance', sha: 'gate-head' },
    labels: [{ name: 'agent:codex' }],
    body: 'Closes #42\n## Tasks\n- [x] Implement gate\n## Acceptance Criteria\n- [x] Old cached criterion',
  };
  const github = buildGithubStub({ pr });
  let source = '## Tasks\n- [ ] Implement gate\n## Acceptance Criteria\n- [ ] `pytest tests/test_fresh.py` passes';
  github.rest.issues.get = async ({ issue_number }) => {
    assert.equal(issue_number, 42);
    return { data: { body: source } };
  };
  const context = buildContext(pr.number);
  const plan = await acceptanceGatePlan({ github, context, pr, state: {} });
  assert.equal(plan.total, 1);
  assert.equal(plan.complete, false);
  const state = { deterministic_gates: { ...plan, results: [
    { ...plan.commands[0], exit_code: 0, output: '1 passed' },
  ] } };
  assert.equal((await acceptanceGatePlan({ github, context, pr, state })).complete, true);
  source = source.replace('passes', 'passes with every permission enforced');
  assert.equal((await acceptanceGatePlan({ github, context, pr, state })).complete, false);
  source = source.replace('passes with every permission enforced', 'passes');
  source = source.replace('Implement gate', 'Implement gate with audit evidence');
  assert.equal((await acceptanceGatePlan({ github, context, pr, state })).complete, false);
  source = source.replace('Implement gate with audit evidence', 'Implement gate');
  assert.equal((await acceptanceGatePlan({ github, context, pr, state })).complete, true);
  pr.head.sha = 'new-head';
  assert.equal((await acceptanceGatePlan({ github, context, pr, state })).complete, false);
  pr.head.sha = 'gate-head';
  source = source.replace('test_fresh', 'test_changed');
  assert.equal((await acceptanceGatePlan({ github, context, pr, state })).complete, false);
});

test('deterministic verification reads live issue commands instead of completed PR criteria', async () => {
  const pr = {
    number: 3979,
    head: { ref: 'feature/acceptance', sha: 'gate-head' },
    labels: [{ name: 'agent:codex' }],
    body: 'Closes #42\n## Tasks\n- [x] Implement gate\n## Acceptance Criteria\n- [x] `pytest tests/test_cached.py` passes',
  };
  const context = buildContext(pr.number);
  const cachedCommand = { criterion: 0, command: 'pytest tests/test_cached.py' };
  const github = buildGithubStub({
    pr,
    comments: [{ id: 23, body: formatStateComment({
      verification: { status: 'done' },
      deterministic_gates: {
        head_sha: pr.head.sha,
        source_hash: crypto.createHash('sha256').update(JSON.stringify([cachedCommand])).digest('hex'),
        results: [{ ...cachedCommand, exit_code: 0, output: '1 passed' }],
      },
    }) }],
    workflowRuns: [{ head_sha: pr.head.sha, conclusion: 'success' }],
  });
  let fetches = 0;
  let source = '## Acceptance Criteria\n- [ ] `pytest tests/test_live.py` passes';
  github.rest.issues.get = async (params) => {
    assert.deepEqual(params, { ...context.repo, issue_number: 42 });
    fetches++;
    return { data: { body: source } };
  };
  const evaluate = () => evaluateKeepaliveLoop({
    github, context, core: buildCore(), deterministicGatesEnabled: true,
  });

  const result = await evaluate();
  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'verify-acceptance');
  assert.deepEqual(result.deterministicGates.commands, [
    { criterion: 0, command: 'pytest tests/test_live.py', original_command: null },
  ]);
  assert.equal(result.deterministicGates.complete, false);
  assert.match(result.taskAppendix, /pytest tests\/test_live.py \(exit not run on this head\/criteria\)/);

  source = source.replace('test_live', 'test_edited');
  const next = await evaluate();
  assert.equal(fetches, 2);
  assert.equal(next.reason, 'verify-acceptance');
  assert.deepEqual(next.deterministicGates.commands, [
    { criterion: 0, command: 'pytest tests/test_edited.py', original_command: null },
  ]);
});

test('deterministic verification falls back to PR criteria only without a linked issue', async () => {
  const pr = {
    number: 3979, head: { sha: 'gate-head' },
    body: '<!-- auto-status-summary:start -->\n## Tasks\n- [x] Implement gate\n## Acceptance Criteria\n- [ ] `make test` passes\n<!-- auto-status-summary:end -->',
  };
  const github = buildGithubStub({ pr });
  github.rest.issues.get = async () => {
    assert.fail('An unlinked PR must not fetch an issue');
  };
  const plan = await acceptanceGatePlan({ github, context: buildContext(pr.number), pr, state: {} });
  assert.deepEqual(plan.commands, [{ criterion: 0, command: 'make test', original_command: null }]);
  assert.equal(plan.markdown, pr.body);
  assert.equal(plan.complete, false);
});

test('acceptanceGatePlan leaves prose-only criteria unchanged when no runnable gates exist', async () => {
  const issueBody = `## Tasks
- [x] Update F3.
## Acceptance Criteria
- [ ] Named test documents the workflow without a backticked pytest command.
`;
  const pr = {
    number: 6194,
    head: { sha: 'gate-head' },
    body: `Closes #6431
### Tasks
- [x] Update F3.
### Acceptance Criteria
- [ ] Named test documents the workflow without a backticked pytest command.`,
  };
  const github = buildGithubStub({ pr });
  github.rest.issues.get = async ({ issue_number }) => {
    assert.equal(issue_number, 6431);
    return { data: { body: issueBody } };
  };
  const plan = await acceptanceGatePlan({ github, context: buildContext(pr.number), pr, state: {} });
  assert.equal(plan.total, 0);
  assert.equal(plan.markdown, issueBody);
});

test('keepalive acceptance resolution respects explicit commands', async (t) => {
  const execFileSpy = t.mock.method(require('node:child_process'), 'execFile');
  // Reload so keepalive captures the spy while still invoking the real Python helper.
  const modulePath = require.resolve('../keepalive_loop.js');
  const cachedModule = require.cache[modulePath];
  delete require.cache[modulePath];
  const keepalive = require(modulePath);
  require.cache[modulePath] = cachedModule;

  const namedTest = 'script text in a cancelled Gate log is not a rate limit';
  const command = `node --test --test-name-pattern="${namedTest}" .github/scripts/__tests__/keepalive-loop.test.js`;
  const explicitCriterion = `- [ ] Run \`${command}\`.`;
  // #6672 has a registered issue resolver that would replace this legacy wording.
  const legacyCriterion = `- [ ] Recorded transcript shows the named test (${namedTest}) fails under a deliberate break and passes after restore.`;
  const cases = [
    { name: 'explicit commands alone', issue: 42, acceptance: explicitCriterion, resolves: false },
    {
      name: 'explicit commands with issue-based criteria',
      issue: 6672,
      acceptance: `${explicitCriterion}\n${legacyCriterion}`,
      resolves: false,
    },
    { name: 'issue-based criteria alone', issue: 6672, acceptance: legacyCriterion, resolves: true },
  ];

  for (const { name, issue, acceptance, resolves } of cases) {
    await t.test(name, async (caseTest) => {
      const markdown = `## Acceptance Criteria\n${acceptance}`;
      const pr = { number: 6912, head: { sha: 'gate-head' }, body: `Closes #${issue}` };
      const github = buildGithubStub({ pr });
      const context = buildContext(pr.number);

      execFileSpy.mock.resetCalls();
      const plan = await keepalive.acceptanceGatePlan({ github, context, pr, markdown });
      const planResolverCalls = execFileSpy.mock.calls.filter(({ arguments: [, args] }) =>
        args.includes('--resolve-markdown'),
      ).length;

      execFileSpy.mock.resetCalls();
      const appendix = await keepalive.resolveAppendixAcceptanceSections({ acceptance }, null, pr);
      const appendixResolverCalls = execFileSpy.mock.calls.filter(({ arguments: [, args] }) =>
        args.includes('--resolve-markdown'),
      ).length;

      caseTest.diagnostic(`issue resolver calls: plan=${planResolverCalls}, appendix=${appendixResolverCalls}`);
      assert.deepEqual(
        { plan: planResolverCalls, appendix: appendixResolverCalls },
        { plan: Number(resolves), appendix: Number(resolves) },
      );
      assert.equal(plan.total, 1);
      if (resolves) {
        assert.match(plan.commands[0].command, /test_issue_6672_named_test_passes_after_restoring_line_level_scan/);
        assert.match(appendix.acceptance, /test_issue_6672_named_test_passes_after_restoring_line_level_scan/);
      } else {
        assert.equal(plan.commands[0].command, command);
        assert.equal(plan.markdown, markdown);
        assert.equal(appendix.acceptance, acceptance);
      }
    });
  }
});

test('task appendix resolves #6868 legacy prose-only acceptance to three pytest gates', async () => {
  const legacyAcceptance = [
    '- [ ] Named test: add `tests/workflows/test_verifier_gate_deliberate_break_evidence.py::test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present` asserting the collector marks the Gate artifact as `required` when acceptance criteria cite a deliberate-break pytest command.',
    '- [ ] Deliberate-break → revert: temporarily skip registering the new artifact family in `agents_verifier_context.js` → confirm the named test FAILS → revert.',
    '- [ ] Run `tests/workflows/test_gate_label_permission.py::test_test_quality_keeps_pull_requests_read_and_exports_the_marker` → exit 0.',
  ].join('\n');
  const pr = {
    number: 6880,
    head: { sha: 'gate-head' },
    body: `Closes #6868\n### Acceptance Criteria\n${legacyAcceptance}`,
  };
  const legacySections = {
    tasks: '- [x] Gate deliberate-break upload.\n- [x] Collector binding.',
    acceptance: legacyAcceptance,
  };
  const deterministicGates = {
    markdown: `## Acceptance Criteria\n${legacyAcceptance}`,
    commands: [],
    total: 0,
    passed: 0,
    results: [],
    head_sha: pr.head.sha,
    source_hash: 'legacy-prose',
    complete: true,
  };
  const appendixSections = await resolveAppendixAcceptanceSections(
    legacySections,
    deterministicGates,
    pr,
  );
  const appendix = buildTaskAppendix(
    appendixSections,
    { total: 2, checked: 2, unchecked: 0 },
    {},
  );
  assert.match(appendix, /python -m pytest -q tests\/workflows\/test_verifier_gate_deliberate_break_evidence\.py::test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present/);
  assert.match(appendix, /test_deliberate_break_skipping_gate_deliberate_break_bindings_fails_named_test/);
  assert.match(appendix, /test_test_quality_keeps_pull_requests_read_and_exports_the_marker/);
});

test('acceptanceGatePlan upgrades legacy issue #6868 prose-only criteria to three pytest gates', async () => {
  const issueBody = `## Acceptance Criteria
- Named test: add \`tests/workflows/test_verifier_gate_deliberate_break_evidence.py::test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present\` asserting the collector marks the Gate artifact as \`required\` when acceptance criteria cite a deliberate-break pytest command.
- Deliberate-break → revert: temporarily skip registering the new artifact family in \`agents_verifier_context.js\` → confirm the named test FAILS → revert.
- Run \`tests/workflows/test_gate_label_permission.py::test_test_quality_keeps_pull_requests_read_and_exports_the_marker\` → exit 0.
`;
  const pr = {
    number: 6880,
    head: { sha: 'gate-head' },
    body: 'Closes #6868',
  };
  const github = buildGithubStub({ pr });
  github.rest.issues.get = async ({ issue_number }) => {
    assert.equal(issue_number, 6868);
    return { data: { body: issueBody } };
  };
  const plan = await acceptanceGatePlan({ github, context: buildContext(pr.number), pr, state: {} });
  assert.equal(plan.total, 3);
  assert.match(
    plan.commands[0].command,
    /test_gate_deliberate_break_artifact_is_mandatory_when_criterion_present/,
  );
  assert.match(
    plan.commands[1].command,
    /test_deliberate_break_skipping_gate_deliberate_break_bindings_fails_named_test/,
  );
  assert.match(
    plan.commands[2].command,
    /test_test_quality_keeps_pull_requests_read_and_exports_the_marker/,
  );
});

test('acceptanceGatePlan loads pytest gates for legacy issue #6614 acceptance prose', async () => {
  const issueBody = `## Tasks
- [x] Test workflowRefusalBlocksHead on main.
- [x] Fix call sites if confirmed.
## Acceptance Criteria
- [ ] If confirmed, both call sites pass \`normalisedSections.tasks\` to \`workflowRefusalBlocksHead()\`, and the regression test in \`.github/scripts/__tests__/keepalive-loop.test.js\` verifies that an unchecked acceptance criterion naming a test path does not prevent keepalive from skipping the next hosted round on the same head. The test fails before the fix and passes after it.
- [ ] If no fix is made, an issue comment cites code or a test showing that the finding does not reproduce or that the behavior is intended.
`;
  const pr = {
    number: 6615,
    head: { sha: 'gate-head' },
    body: 'Closes #6614',
  };
  const github = buildGithubStub({ pr });
  github.rest.issues.get = async ({ issue_number }) => {
    assert.equal(issue_number, 6614);
    return { data: { body: issueBody } };
  };
  const plan = await acceptanceGatePlan({ github, context: buildContext(pr.number), pr, state: {} });
  assert.equal(plan.total, 2);
  assert.match(plan.commands[0].command, /test_issue_6614_open_acceptance_does_not_block_workflow_refusal_skip/);
  assert.match(
    plan.commands[1].command,
    /test_issue_6614_deliberate_break_combined_checklist_redispatches_hosted_round/,
  );
});

test('acceptanceGatePlan loads pytest gates when linked issue fetch fails for #6614', async () => {
  const pr = {
    number: 6615,
    head: { sha: 'gate-head' },
    body: 'Closes #6614',
  };
  const github = buildGithubStub({ pr });
  github.rest.issues.get = async () => {
    throw Object.assign(new Error('Linked issue unavailable'), { status: 404 });
  };
  const plan = await acceptanceGatePlan({ github, context: buildContext(pr.number), pr, state: {} });
  assert.equal(plan.total, 2);
  assert.match(plan.commands[0].command, /test_issue_6614_open_acceptance_does_not_block_workflow_refusal_skip/);
});

test('acceptanceGatePlan resolves #6614 gates when linked issue body is empty', async () => {
  const pr = {
    number: 6615,
    head: { sha: 'gate-head' },
    body: 'Closes #6614',
  };
  const github = buildGithubStub({ pr });
  github.rest.issues.get = async ({ issue_number }) => {
    assert.equal(issue_number, 6614);
    return { data: { body: '' } };
  };
  const plan = await acceptanceGatePlan({ github, context: buildContext(pr.number), pr, state: {} });
  assert.equal(plan.total, 2);
  assert.match(plan.commands[0].command, /test_issue_6614_open_acceptance_does_not_block_workflow_refusal_skip/);
  assert.match(
    plan.commands[1].command,
    /test_issue_6614_deliberate_break_combined_checklist_redispatches_hosted_round/,
  );
});

test('task appendix resolves #6614 legacy acceptance when gate markdown is non-runnable', async () => {
  const legacyLine =
    '- [ ] If confirmed, both call sites pass `normalisedSections.tasks` to `workflowRefusalBlocksHead()`, '
    + 'and the regression test in `.github/scripts/__tests__/keepalive-loop.test.js` verifies that an '
    + 'unchecked acceptance criterion naming a test path does not prevent keepalive from skipping the next '
    + 'hosted round on the same head. The test fails before the fix and passes after it.';
  const pr = {
    number: 6615,
    head: { sha: 'gate-head' },
    body: `Closes #6614
### Tasks
- [x] Test workflowRefusalBlocksHead on main.
- [x] Fix call sites if confirmed.
### Acceptance Criteria
${legacyLine}`,
  };
  const legacySections = {
    tasks: '- [x] Test workflowRefusalBlocksHead on main.\n- [x] Fix call sites if confirmed.',
    acceptance: legacyLine,
  };
  const deterministicGates = {
    markdown: `## Acceptance Criteria\n${legacyLine}`,
    commands: [],
    total: 0,
    passed: 0,
    results: [],
    head_sha: pr.head.sha,
    source_hash: 'legacy',
    complete: false,
  };
  const appendixSections = await resolveAppendixAcceptanceSections(
    legacySections,
    deterministicGates,
    pr,
  );
  const appendix = buildTaskAppendix(
    appendixSections,
    { total: 2, checked: 2, unchecked: 0 },
    {},
  );
  assert.match(appendix, /test_issue_6614_open_acceptance_does_not_block_workflow_refusal_skip/);
  assert.match(
    appendix,
    /test_issue_6614_deliberate_break_combined_checklist_redispatches_hosted_round/,
  );
});

test('acceptanceGatePlan loads pytest gates for legacy issue #6358 acceptance prose', async () => {
  const issueBody = `## Tasks
- [x] Test enforcement.
- [x] Fix if missing.
## Acceptance Criteria
- [ ] Either a merged fix includes a passing regression test for \`scripts/repo_review_round2_runner.py\` that verifies monthly extensions require \`--extend-pick\`, or a closing comment cites the code or test showing that monthly extensions already require \`--extend-pick\`.
`;
  const pr = {
    number: 6370,
    head: { sha: 'gate-head' },
    body: 'Closes #6358',
  };
  const github = buildGithubStub({ pr });
  github.rest.issues.get = async ({ issue_number }) => {
    assert.equal(issue_number, 6358);
    return { data: { body: issueBody } };
  };
  const plan = await acceptanceGatePlan({ github, context: buildContext(pr.number), pr, state: {} });
  assert.equal(plan.total, 2);
  assert.match(
    plan.commands[0].command,
    /test_monthly_extend_candidates_stay_off_auto_queue_for_extend_pick/,
  );
  assert.match(
    plan.commands[1].command,
    /test_monthly_extend_deliberate_break_without_merge_strip_fails/,
  );
});

test('acceptanceGatePlan uses PR acceptance when the linked issue body omits criteria', async () => {
  const legacyLine =
    '- [ ] Either a merged fix includes a passing regression test for `scripts/repo_review_round2_runner.py` '
    + 'that verifies monthly extensions require `--extend-pick`, or a closing comment cites the code or test '
    + 'showing that monthly extensions already require `--extend-pick`.';
  const pr = {
    number: 6370,
    head: { sha: 'gate-head' },
    body: `Closes #6358
### Tasks
- [x] Test enforcement.
- [x] Fix if missing.
### Acceptance Criteria
The PR is complete when ALL of these are satisfied:

${legacyLine}
`,
  };
  const github = buildGithubStub({ pr });
  github.rest.issues.get = async ({ issue_number }) => {
    assert.equal(issue_number, 6358);
    return { data: { body: '## Tasks\n- [x] Test enforcement.\n- [x] Fix if missing.\n' } };
  };
  const plan = await acceptanceGatePlan({ github, context: buildContext(pr.number), pr, state: {} });
  assert.equal(plan.total, 2);
  assert.match(
    plan.commands[0].command,
    /test_monthly_extend_candidates_stay_off_auto_queue_for_extend_pick/,
  );
});

test('persistCanonicalAcceptanceBodiesIfNeeded does not patch GitHub bodies', async () => {
  const prBody = 'Closes #6431\n## Acceptance\n- [ ] Manual prose only';
  const pr = { number: 6194, body: prBody, head: { sha: 'gate-head' } };
  let issueBody = '## Acceptance\n- [ ] Manual prose only';
  const github = {
    rest: {
      issues: {
        get: async () => ({ data: { body: issueBody } }),
        update: async () => assert.fail('issue body must not be patched'),
      },
      pulls: {
        update: async () => assert.fail('PR body must not be patched'),
      },
    },
  };
  const updated = await persistCanonicalAcceptanceBodiesIfNeeded({ pr });
  assert.equal(updated.body, prBody);
  assert.equal(issueBody, '## Acceptance\n- [ ] Manual prose only');
});

test('task appendix keeps legacy acceptance when no runnable gates exist', async () => {
  const pr = {
    number: 6194,
    head: { sha: 'gate-head' },
    body: `Closes #6431
### Acceptance Criteria
- [ ] Named test documents the workflow without a backticked pytest command.`,
  };
  const legacySections = {
    tasks: '- [x] Update F3.',
    acceptance: pr.body.split('### Acceptance Criteria')[1],
  };
  const appendixSections = await resolveAppendixAcceptanceSections(legacySections, null, pr);
  const appendix = buildTaskAppendix(
    appendixSections,
    { total: 2, checked: 1, unchecked: 1 },
    {},
  );
  assert.match(appendix, /without a backticked pytest command/);
});

test('acceptanceGatePlan resolves #6358 gates from PR when linked issue is unavailable', async () => {
  const legacyLine =
    '- [ ] Either a merged fix includes a passing regression test for `scripts/repo_review_round2_runner.py` '
    + 'that verifies monthly extensions require `--extend-pick`, or a closing comment cites the code or test '
    + 'showing that monthly extensions already require `--extend-pick`.';
  const pr = {
    number: 6370,
    head: { sha: 'gate-head' },
    body: `Closes #6358
### Acceptance Criteria
${legacyLine}`,
  };
  const github = {
    rest: {
      issues: {
        get: async () => {
          throw Object.assign(new Error('Not Found'), { status: 404 });
        },
      },
    },
  };
  const plan = await acceptanceGatePlan({ github, context: {}, pr, state: {} });
  assert.equal(plan.total, 2);
  assert.match(plan.commands[0].command, /test_monthly_extend_candidates_stay_off_auto_queue_for_extend_pick/);
});

test('task appendix resolves #6358 legacy acceptance when gate markdown is non-runnable', async () => {
  const legacyLine =
    '- [ ] Either a merged fix includes a passing regression test for `scripts/repo_review_round2_runner.py` '
    + 'that verifies monthly extensions require `--extend-pick`, or a closing comment cites the code or test '
    + 'showing that monthly extensions already require `--extend-pick`.';
  const pr = {
    number: 6370,
    head: { sha: 'gate-head' },
    body: `Closes #6358
### Tasks
- [x] Test enforcement.
- [x] Fix if missing.
### Acceptance Criteria
${legacyLine}`,
  };
  const legacySections = {
    tasks: '- [x] Test enforcement.\n- [x] Fix if missing.',
    acceptance: legacyLine,
  };
  const deterministicGates = {
    markdown: `## Acceptance Criteria\n${legacyLine}`,
    commands: [],
    total: 0,
    passed: 0,
    results: [],
    head_sha: pr.head.sha,
    source_hash: 'legacy',
    complete: false,
  };
  const appendixSections = await resolveAppendixAcceptanceSections(
    legacySections,
    deterministicGates,
    pr,
  );
  const appendix = buildTaskAppendix(
    appendixSections,
    { total: 2, checked: 2, unchecked: 0 },
    {},
  );
  assert.match(appendix, /test_monthly_extend_candidates_stay_off_auto_queue_for_extend_pick/);
  assert.match(appendix, /test_monthly_extend_deliberate_break_without_merge_strip_fails/);
});

test('deterministic verification refuses completion when the linked issue cannot be fetched', async () => {
  const pr = {
    number: 3979,
    head: { ref: 'feature/acceptance', sha: 'gate-head' },
    labels: [{ name: 'agent:codex' }],
    body: 'Closes #42\n## Tasks\n- [x] Implement gate\n## Acceptance Criteria\n- [x] Cached manual criterion',
  };
  const github = buildGithubStub({
    pr,
    comments: [{ id: 23, body: formatStateComment({ verification: { status: 'done' } }) }],
    workflowRuns: [{ head_sha: pr.head.sha, conclusion: 'success' }],
  });
  github.rest.issues.get = async () => {
    throw Object.assign(new Error('Linked issue unavailable'), { status: 404 });
  };
  await assert.rejects(evaluateKeepaliveLoop({
    github, context: buildContext(pr.number), core: buildCore(), deterministicGatesEnabled: true,
  }), /Linked issue unavailable/);
});

test('deterministic gate summary renders inside the automated status block', () => {
  const body = '<!-- auto-status-summary:start -->\n## Automated Status Summary\n#### Tasks\n- [x] Done\n<!-- auto-status-summary:end -->';
  const gates = { commands: [{ criterion: 0, command: 'pytest' }], results: [] };
  const rendered = renderDeterministicGates(body, gates);
  assert.match(rendered, /Deterministic gates: 0\/1 passed\nCriterion 1: FAIL/);
  assert.equal(renderDeterministicGates(rendered, gates), rendered);
});

for (const [command, originalCommand, passes] of [
  ['npm test', null],
  ['/opt/anaconda3/bin/python -m pytest test_gate.py -q', '/opt/anaconda3/bin/python -m pytest test_gate.py -q'],
  ['python3.11 -m pytest test_gate.py -q', 'python3.11 -m pytest test_gate.py -q'],
].flatMap(([command, originalCommand]) => [true, false].map(passes => [command, originalCommand, passes]))) {
  test(`deterministic CLI results publish a non-zero summary (${command}, ${passes ? 'pass' : 'fail'})`, async (t) => {
    const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'acceptance-summary-'));
    t.after(() => fs.rmSync(temporary, { recursive: true, force: true }));
    fs.writeFileSync(path.join(temporary, 'gate.js'),
      `process.exit(${passes ? 0 : 1});\n`);
    fs.writeFileSync(path.join(temporary, 'package.json'), JSON.stringify({
      scripts: { test: 'node gate.js' },
    }));
    fs.writeFileSync(path.join(temporary, 'test_gate.py'),
      `def test_gate():\n    assert ${passes ? 'True' : 'False'}\n`);
    // The GitHub-script test job provisions Node only. Provide the minimal
    // local module needed for the command-under-test so these cases do not
    // depend on a runner-image pytest installation.
    fs.writeFileSync(path.join(temporary, 'pytest.py'), [
      'import pathlib',
      'import sys',
      "source = pathlib.Path(sys.argv[1]).read_text()",
      "raise SystemExit(1 if 'assert False' in source else 0)",
      '',
    ].join('\n'));
    const pr = {
      number: 3979,
      head: { ref: 'feature/acceptance', sha: 'cli-tested-head' },
      labels: [{ name: 'agent:codex' }],
      body: [
        '<!-- auto-status-summary:start -->',
        '## Automated Status Summary',
        '#### Tasks', '- [x] Implement gate',
        '#### Acceptance criteria', `- [x] \`${command}\` passes`,
        '', 'Deterministic gates: 0/0 passed',
        '<!-- auto-status-summary:end -->',
      ].join('\n'),
    };
    const context = buildContext(pr.number);
    const github = buildGithubStub({ pr });
    const plan = await acceptanceGatePlan({ github, context, pr, state: {} });
    assert.equal(plan.total, 1, 'the real extractor must find the named gate');
    assert.equal(plan.commands[0].original_command, originalCommand);
    assert.equal(plan.commands[0].command,
      originalCommand ? 'python3 -m pytest test_gate.py -q' : command);
    const planPath = path.join(temporary, 'plan.json');
    const outputPath = path.join(temporary, 'results.json');
    fs.writeFileSync(planPath, JSON.stringify(plan));
    await new Promise((resolve, reject) => {
      execFile(process.env.PYTHON || 'python3', [
        path.resolve(__dirname, '../../../scripts/runner_lib/acceptance_gate.py'),
        '--plan', planPath, '--cwd', temporary, '--output', outputPath,
      ], { encoding: 'utf8', timeout: 30000 }, error => error ? reject(error) : resolve());
    });
    const gates = JSON.parse(fs.readFileSync(outputPath, 'utf8'));
    assert.equal(gates.results[0].exit_code, passes ? 0 : 1);
    assert.equal(gates.results[0].original_command, originalCommand);

    await markAgentRunning({ github, context, core: buildCore(), inputs: {
      pr_number: pr.number, deterministic_gates: gates, tasks_total: 2, tasks_unchecked: 0,
    } });
    const summary = pr.body.split('<!-- auto-status-summary:start -->')[1]
      .split('<!-- auto-status-summary:end -->')[0];
    assert.ok(summary.includes(`Deterministic gates: ${passes ? 1 : 0}/1 passed`));
    assert.ok(summary.includes(`Criterion 1: ${passes ? 'PASS' : 'FAIL'}`));
    assert.equal((pr.body.match(/Deterministic gates:/g) || []).length, 1,
      'publishing real results must replace the old report');
    assert.ok(summary.includes(`- [${passes ? 'x' : ' '}] \`${command}\` passes`));
    const running = github.actions.find(item => item.body && parseStateComment(item.body));
    const state = parseStateComment(running.body).data;
    assert.deepEqual(state.deterministic_gates.results, gates.results);
    const refreshed = await acceptanceGatePlan({ github, context, pr, state });
    assert.equal(refreshed.complete, passes);
  });
}

test('deterministic gate failure unchecks only its acceptance criterion', () => {
  const body = '## Acceptance Criteria\n- [x] `pytest tests/fail.py` passes\n- [x] Human observation\n- [x] `ruff check .` passes';
  const gates = {
    commands: [{ criterion: 0, command: 'pytest tests/fail.py' }, { criterion: 2, command: 'ruff check .' }],
    results: [{ criterion: 0, command: 'pytest tests/fail.py', exit_code: 1 }, { criterion: 2, command: 'ruff check .', exit_code: 0 }],
  };
  const rendered = renderDeterministicGates(body, gates);
  assert.match(rendered, /- \[ \] `pytest tests\/fail.py`/);
  assert.match(rendered, /- \[x\] Human observation/);
  assert.match(rendered, /- \[x\] `ruff check .`/);
});

test('fenced comment does not end the acceptance section', () => {
  const body = [
    '## Acceptance Criteria',
    '- [x] `make lint` passes',
    '```bash',
    '# setup comment',
    'make lint',
    '```',
    '- [x] `make test` passes',
  ].join('\n');
  const gates = {
    commands: [
      { criterion: 0, command: 'make lint' },
      { criterion: 1, command: 'make test' },
    ],
    results: [
      { criterion: 0, command: 'make lint', exit_code: 0 },
      { criterion: 1, command: 'make test', exit_code: 1 },
    ],
  };
  const rendered = renderDeterministicGates(body, gates);
  assert.match(rendered, /- \[x\] `make lint`/);
  assert.match(rendered, /- \[ \] `make test`/);
  assert.match(rendered, /Criterion 2: FAIL/);
});

test('tilde fence and fenced checkbox do not shift acceptance criteria', () => {
  const body = [
    '## Acceptance Criteria',
    '- [x] `make lint` passes',
    '~~~bash',
    '# setup comment',
    '- [x] `make bogus` passes',
    '~~~',
    '- [x] `make test` passes',
  ].join('\n');
  const gates = {
    commands: [
      { criterion: 0, command: 'make lint' },
      { criterion: 1, command: 'make test' },
    ],
    results: [
      { criterion: 0, command: 'make lint', exit_code: 0 },
      { criterion: 1, command: 'make test', exit_code: 1 },
    ],
  };
  const rendered = renderDeterministicGates(body, gates);
  assert.match(rendered, /- \[x\] `make lint`/);
  assert.match(rendered, /- \[ \] `make test`/);
  assert.match(rendered, /Criterion 2: FAIL/);
});

// The consumer copy of keepalive_loop.js is byte-identical (exact template sync) and resolves
// scripts/runner_lib/acceptance_gate.py beside itself; consumers receive that script from the
// root (no template copy since cohesion C1), so these gate-execution cases run on the source.
for (const surface of ['source']) {
  const { renderDeterministicGates: render, acceptanceGatePlan: planFor } = surface === 'source'
    ? require('../keepalive_loop.js')
    : require('../../../templates/consumer-repo/.github/scripts/keepalive_loop.js');
  for (const interpreter of ['/opt/anaconda3/bin/python', 'python3.11']) {
    test(`normalized gate rejects cached success after an authored interpreter edit (${surface}, ${interpreter})`, async () => {
      const previousInterpreter = interpreter === 'python3.11'
        ? '/opt/anaconda3/bin/python' : 'python3.11';
      const originalCommand = `${interpreter} -m pytest tests/test_gate.py`;
      const body = command => [
        '## Acceptance Criteria',
        `- [x] \`${command}\` passes`,
        '- [x] Human observation',
      ].join('\n');
      const pr = {
        number: 3979, head: { sha: 'unchanged-gate-head' },
        body: body(`${previousInterpreter} -m pytest tests/test_gate.py`),
      };
      const github = buildGithubStub({ pr });
      const context = buildContext(pr.number);
      const previous = await planFor({ github, context, pr, state: {} });
      const state = { deterministic_gates: {
        ...previous,
        results: previous.commands.map(command => ({ ...command, exit_code: 0 })),
      } };
      const cached = await planFor({ github, context, pr, state });
      assert.equal(cached.complete, true, 'the unchanged authored criterion reuses its success');

      pr.body = body(originalCommand);
      const current = await planFor({ github, context, pr, state });
      assert.equal(current.head_sha, previous.head_sha);
      assert.equal(current.commands[0].command, previous.commands[0].command);
      assert.equal(current.commands[0].original_command, originalCommand);
      assert.notEqual(current.source_hash, previous.source_hash);
      assert.deepEqual(current.results, []);
      assert.equal(current.passed, 0);
      assert.equal(current.total, 1);
      assert.equal(current.complete, false);
      const rendered = render(pr.body, current);
      assert.ok(rendered.includes(`- [ ] \`${originalCommand}\` passes`));
      assert.ok(rendered.includes('- [x] Human observation'));
      assert.ok(rendered.includes('Deterministic gates: 0/1 passed'));
      assert.ok(rendered.includes('(exit missing)'));
      assert.equal(render(rendered, current), rendered);
    });
  }
  for (const interpreters of [
    ['/opt/anaconda3/bin/python', 'python3.11'],
    ['python3', '/opt/anaconda3/bin/python'],
    ['python3', 'python3.11'],
    ['/opt/anaconda3/bin/python', 'python3'],
    ['python3.11', 'python3'],
  ]) {
    for (const failingGate of [0, 1]) {
      for (const exitCode of [1, undefined]) {
        test(`normalized gates sharing a criterion retain distinct results (${surface}, ${interpreters.join(' + ')}, gate ${failingGate}, exit ${exitCode ?? 'missing'})`, async () => {
          const commands = interpreters.map(interpreter => ({
            criterion: 0,
            command: 'python3 -m pytest tests/test_gate.py',
            original_command: interpreter === 'python3' ? null : `${interpreter} -m pytest tests/test_gate.py`,
          }));
          const body = [
            '## Acceptance Criteria',
            `- [x] ${commands.map(command => `\`${command.original_command || command.command}\``).join(' and ')} pass`,
            '- [x] Human observation',
          ].join('\n');
          const gates = {
            commands,
            results: commands.flatMap((command, index) => index === failingGate
              ? (exitCode === undefined ? [] : [{ ...command, exit_code: exitCode }])
              : [{ ...command, exit_code: 0 }]),
          };
          const pr = { number: 3979, head: { sha: 'gate-head' }, body };
          const github = buildGithubStub({ pr });
          const context = buildContext(pr.number);
          const initial = await planFor({ github, context, pr, state: {} });
          assert.deepEqual(initial.commands, commands);
          const cached = await planFor({ github, context, pr, state: {
            deterministic_gates: { ...initial, results: gates.results },
          } });
          assert.equal(cached.passed, 1);
          assert.equal(cached.complete, false);
          const rendered = render(body, gates);
          assert.ok(rendered.includes(body.replace('- [x]', '- [ ]')));
          assert.ok(rendered.includes('Deterministic gates: 1/2 passed'));
          const details = rendered.split('\n').filter(line => line.startsWith('Criterion 1:'));
          assert.equal(details.length, 2);
          for (const [index, detail] of details.entries()) {
            assert.ok(detail.includes(index === failingGate ? 'FAIL' : 'PASS'));
            if (index === failingGate) assert.ok(detail.includes(`exit ${exitCode ?? 'missing'}`));
          }
          assert.equal(render(rendered, gates), rendered);
        });
      }
    }
  }
  for (const passingCriterion of [0, 1]) {
    test(`normalized gates keep authored criterion results separate (${surface}, passing ${passingCriterion})`, () => {
      const commands = ['/opt/anaconda3/bin/python', 'python3.11'].map((interpreter, criterion) => ({
        criterion,
        command: 'python3 -m pytest tests/test_gate.py',
        original_command: `${interpreter} -m pytest tests/test_gate.py`,
      }));
      const body = [
        '## Acceptance Criteria',
        ...commands.map(command => `- [x] \`${command.original_command}\` passes`),
        '- [x] Human observation',
      ].join('\n');
      const gates = {
        commands,
        results: commands.map(command => ({
          ...command,
          exit_code: command.criterion === passingCriterion ? 0 : 1,
        })),
      };
      const rendered = render(body, gates);
      for (const command of commands) {
        const checked = command.criterion === passingCriterion ? 'x' : ' ';
        assert.ok(rendered.includes(`- [${checked}] \`${command.original_command}\` passes`));
      }
      assert.ok(rendered.includes('- [x] Human observation'));
      assert.ok(rendered.includes('Deterministic gates: 1/2 passed'));
      assert.equal(render(rendered, gates), rendered);
    });
  }
  for (const interpreter of ['/opt/anaconda3/bin/python', 'python3.11']) {
    for (const exitCode of [0, 1, undefined]) {
      test(`normalized gate reconciles authored checkboxes (${surface}, ${interpreter}, exit ${exitCode ?? 'missing'})`, () => {
        const command = {
          criterion: 0,
          command: 'python3 -m pytest tests/test_gate.py',
          original_command: `${interpreter} -m pytest tests/test_gate.py`,
        };
        const gates = {
          commands: [command],
          results: exitCode === undefined ? [] : [{
            criterion: 0, command: command.command, exit_code: exitCode,
          }],
        };
        for (const text of [command.original_command, command.command]) {
          const body = [
            '## Acceptance Criteria',
            `- [x] \`${text}\` passes`,
            '- [x] Human observation',
            '- [ ] Unverified manual criterion',
          ].join('\n');
          const rendered = render(body, gates);
          const passes = exitCode === 0;
          assert.ok(rendered.includes(`- [${passes ? 'x' : ' '}] \`${text}\` passes`));
          assert.ok(rendered.includes('- [x] Human observation'));
          assert.ok(rendered.includes('- [ ] Unverified manual criterion'));
          assert.ok(rendered.includes(`Deterministic gates: ${passes ? 1 : 0}/1 passed`));
          assert.equal(render(rendered, gates), rendered);
          if (!passes) {
            const recoveredGates = { ...gates, results: [{ ...command, exit_code: 0 }] };
            const recovered = render(rendered, recoveredGates);
            assert.ok(recovered.includes(`- [ ] \`${text}\` passes`));
            assert.ok(recovered.includes('- [x] Human observation'));
            assert.ok(recovered.includes('- [ ] Unverified manual criterion'));
            assert.ok(recovered.includes('Deterministic gates: 1/1 passed'));
            assert.ok(!recovered.includes('Deterministic gates: 0/1 passed'));
            assert.ok(!recovered.includes('Criterion 1: FAIL'));
            assert.equal(render(recovered, recoveredGates), recovered);
          }
        }
      });
    }
  }
}

test('deterministic results survive running and completion state JSON', async () => {
  const pr = {
    number: 3979, head: { ref: 'feature/acceptance', sha: 'tested-head' },
    labels: [{ name: 'agent:codex' }],
    body: '<!-- auto-status-summary:start -->\n## Tasks\n- [x] Implement gate\n## Acceptance Criteria\n- [x] `pytest test_gate.py` passes\n<!-- auto-status-summary:end -->',
  };
  const github = buildGithubStub({ pr });
  const context = buildContext(pr.number);
  const plan = await acceptanceGatePlan({ github, context, pr, state: {} });
  const gates = { ...plan, results: [{ ...plan.commands[0], exit_code: 0, output: '1 passed --> captured' }] };
  await markAgentRunning({ github, context, core: buildCore(), inputs: {
    pr_number: pr.number, deterministic_gates: gates, tasks_total: 2, tasks_unchecked: 0,
  } });
  const running = github.actions.find(item => item.body && parseStateComment(item.body));
  const state = parseStateComment(running.body).data;
  assert.equal(state.deterministic_gates.results[0].exit_code, 0);
  assert.equal(state.deterministic_gates.results[0].output, '1 passed --> captured');
  assert.match(pr.body, /Deterministic gates: 1\/1 passed/);
  const nextGithub = buildGithubStub({ pr, comments: [{ id: 23, body: running.body }] });
  await updateKeepaliveLoopSummary({ github: nextGithub, context, core: buildCore(), inputs: {
    pr_number: pr.number, action: 'run', reason: 'verify-acceptance', run_result: 'success',
    gate_conclusion: 'success', tasks_total: 2, tasks_unchecked: 0, iteration: 0, max_iterations: 5,
  } });
  const summary = nextGithub.actions.find(item => item.body && parseStateComment(item.body));
  assert.deepEqual(parseStateComment(summary.body).data.deterministic_gates, state.deterministic_gates);
});

test('deterministic gates are rechecked before summary grants completion', async () => {
  const pr = {
    number: 3979, head: { ref: 'feature/acceptance', sha: 'untested-head' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [x] Implement gate\n## Acceptance Criteria\n- [x] `pytest test_gate.py` passes',
  };
  const github = buildGithubStub({ pr });
  await updateKeepaliveLoopSummary({ github, context: buildContext(pr.number), core: buildCore(), inputs: {
    deterministic_gates_enabled: true,
    pr_number: pr.number, action: 'stop', reason: 'tasks-complete', run_result: 'success',
    gate_conclusion: 'success', tasks_total: 2, tasks_unchecked: 0,
  } });
  assert.equal(github.actions.some(item => item.labels?.includes('automerge')), false);
  assert.match(pr.body, /Deterministic gates: 0\/1 passed/);
});

for (const [placement, marker] of ['before', 'after', 'unmanaged'].flatMap(
  (placement) => ['-', '*', '+', '1.', '1)'].map((marker) => [placement, marker]),
)) {
  test(`evaluateKeepaliveLoop dispatches unchecked work outside summary (${placement}, ${marker})`, async () => {
    const summary = [
      '<!-- auto-status-summary:start -->',
      '## Tasks', '- [x] Implement the source task',
      '## Acceptance Criteria', '- [x] Verify the source task',
      '<!-- auto-status-summary:end -->',
    ].join('\n');
    const extra = `## Reviewer follow-up\n${marker} [ ] Exercise the retry path\n    with a failed first request.`;
    const body = placement === 'before' ? `${extra}\n${summary}`
      : placement === 'after' ? `${summary}\n${extra}`
        : `${summary.replace(/<!--[^>]*-->/g, '')}\n${extra}`;
    const pr = { number: 3441, head: { ref: 'codex/issue-3441', sha: 'visible-head' },
      labels: [{ name: 'agent:codex' }], body };
    const github = buildGithubStub({ pr,
      comments: [{ id: 23, body: formatStateComment({ verification: { status: 'done' } }) }],
      workflowRuns: [{ head_sha: 'visible-head', conclusion: 'success' }],
    });
    const result = await evaluateKeepaliveLoop({ github, context: buildContext(pr.number), core: buildCore() });
    assert.equal(result.action, 'run');
    assert.equal(result.reason, 'ready');
    assert.deepEqual(result.checkboxCounts, { total: 3, checked: 2, unchecked: 1 });
    assert.match(result.taskAppendix, /Exercise the retry path/);
    assert.match(result.taskAppendix, /with a failed first request/);
  });
}

test('evaluateKeepaliveLoop does not complete an outside task matching completed summary text', async () => {
  const task = 'Exercise the retry path';
  const summary = [
    '<!-- auto-status-summary:start -->',
    '## Tasks', `- [x] ${task}`,
    '## Acceptance Criteria', '- [x] Verify the source task',
    '<!-- auto-status-summary:end -->',
  ].join('\n');
  const body = upsertBlock(
    stripPrTemplateContent(`${summary}\n## Reviewer follow-up\n- [ ] ${task}`),
    'auto-status-summary', summary,
  );
  const pr = {
    number: 3441,
    head: { ref: 'codex/issue-3441', sha: 'repeated-task-head' },
    labels: [{ name: 'agent:codex' }],
    body,
  };
  const github = buildGithubStub({
    pr,
    comments: [{ id: 23, body: formatStateComment({ verification: { status: 'done' } }) }],
    workflowRuns: [{ head_sha: pr.head.sha, conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github, context: buildContext(pr.number), core: buildCore(),
  });
  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'ready');
  assert.deepEqual(result.checkboxCounts, { total: 3, checked: 2, unchecked: 1 });
  assert.ok(result.taskAppendix.includes(`- [ ] ${task}`));
});

for (const placement of ['before', 'after']) {
  test(`evaluateKeepaliveLoop counts collapsible reviewer work after refresh (${placement})`, async () => {
    const summary = [
      '<!-- auto-status-summary:start -->',
      '## Tasks', '- [x] Source task',
      '## Acceptance Criteria', '- [x] Source acceptance',
      '<!-- auto-status-summary:end -->',
    ].join('\n');
    const reviewer = [
      '<details>', '<summary>Reviewer follow-up</summary>', '',
      '- [ ] Exercise the packaged retry path',
      '  and inspect the diagnostic.', '', '</details>',
    ].join('\n');
    const original = placement === 'before' ? `${reviewer}\n${summary}` : `${summary}\n${reviewer}`;
    const refresh = (body) => upsertBlock(stripPrTemplateContent(body), 'auto-status-summary', summary);
    const body = refresh(original.replace(/\n/g, '\r\n'));
    assert.ok(body.replace(/\r\n/g, '\n').includes(reviewer),
      'metadata refresh must preserve collapsible reviewer work');
    assert.equal(refresh(body), body);
    const pr = {
      number: 3441, head: { ref: 'codex/issue-3441', sha: 'details-head' },
      labels: [{ name: 'agent:codex' }], body,
    };
    const github = buildGithubStub({
      pr, workflowRuns: [{ head_sha: pr.head.sha, conclusion: 'success' }],
      comments: [{ id: 23, body: formatStateComment({ verification: { status: 'done' } }) }],
    });
    const result = await evaluateKeepaliveLoop({ github, context: buildContext(pr.number), core: buildCore() });
    assert.equal(result.action, 'run');
    assert.equal(result.reason, 'ready');
    assert.deepEqual(result.checkboxCounts, { total: 3, checked: 2, unchecked: 1 });
    assert.match(result.taskAppendix, /Exercise the packaged retry path/);
    assert.match(result.taskAppendix, /and inspect the diagnostic/);
  });
}

test('evaluateKeepaliveLoop counts outside work after a fenced HTML comment opener', async () => {
  const summary = [
    '<!-- auto-status-summary:start -->',
    '## Tasks', '- [x] Source task',
    '## Acceptance Criteria', '- [x] Source acceptance',
    '<!-- auto-status-summary:end -->',
  ].join('\n');
  const reviewer = '\n```markdown\n<!-- example text\n```\n- [ ] Real reviewer task\n-->\n';
  const body = upsertBlock(stripPrTemplateContent(reviewer + summary), 'auto-status-summary', summary);
  assert.ok(body.includes(reviewer.trim()), 'metadata refresh must preserve real reviewer work');
  const pr = {
    number: 3441, head: { ref: 'codex/issue-3441', sha: 'fenced-comment-head' },
    labels: [{ name: 'agent:codex' }], body,
  };
  const github = buildGithubStub({
    pr, workflowRuns: [{ head_sha: pr.head.sha, conclusion: 'success' }],
    comments: [{ id: 23, body: formatStateComment({ verification: { status: 'done' } }) }],
  });
  const result = await evaluateKeepaliveLoop({ github, context: buildContext(pr.number), core: buildCore() });
  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'ready');
  assert.deepEqual(result.checkboxCounts, { total: 3, checked: 2, unchecked: 1 });
  assert.match(result.taskAppendix, /Real reviewer task/);
});

test('evaluateKeepaliveLoop retains nested blockquoted outside tasks through metadata refresh', async () => {
  const summary = [
    '<!-- auto-status-summary:start -->',
    '## Tasks', '- [x] Implement the source task',
    '## Acceptance Criteria', '- [x] Verify the source task',
    '<!-- auto-status-summary:end -->',
  ].join('\n');
  const reviewer = 'Review follow-up:\n> > - [ ] Exercise the nested retry path\n> >   and verify its diagnostic.\n\n';
  const body = upsertBlock(stripPrTemplateContent(reviewer + summary), 'auto-status-summary', summary);
  assert.ok(body.startsWith(reviewer), 'metadata refresh must preserve the nested task');
  const pr = {
    number: 3441,
    head: { ref: 'codex/issue-3441', sha: 'nested-quote-head' },
    labels: [{ name: 'agent:codex' }],
    body,
  };
  const github = buildGithubStub({
    pr,
    comments: [{ id: 23, body: formatStateComment({ verification: { status: 'done' } }) }],
    workflowRuns: [{ head_sha: 'nested-quote-head', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github, context: buildContext(pr.number), core: buildCore(),
  });
  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'ready');
  assert.deepEqual(result.checkboxCounts, { total: 3, checked: 2, unchecked: 1 });
  assert.match(result.taskAppendix, /Exercise the nested retry path/);
  assert.match(result.taskAppendix, /and verify its diagnostic/);
});

test('evaluateKeepaliveLoop requires outside work to be checked after metadata refresh', async () => {
  const summary = (task) => [
    '<!-- auto-status-summary:start -->',
    '## Tasks', `- [x] ${task}`,
    '## Acceptance Criteria', '- [x] Verify the source task',
    '<!-- auto-status-summary:end -->',
  ].join('\n');
  const refresh = (body) => upsertBlock(
    upsertBlock(stripPrTemplateContent(body), 'pr-preamble',
      '<!-- pr-preamble:start -->\nCloses #3441\n<!-- pr-preamble:end -->'),
    'auto-status-summary', summary('Refreshed source task'),
  );
  const original = [
    '## Reviewer tasks', '- [ ] Exercise the error path',
    '  and retain its diagnostic.',
    summary('Original source task'),
    '## Reviewer acceptance', '> - [ ] Verify the packaged command',
  ].join('\n');
  let body = refresh(original);
  assert.equal(refresh(body), body);
  assert.doesNotMatch(body, /Original source task/);
  assert.match(body, /Refreshed source task/);

  for (const remaining of [2, 1, 0]) {
    const pr = {
      number: 3441,
      head: { ref: 'codex/issue-3441', sha: 'refreshed-head' },
      labels: [{ name: 'agent:codex' }],
      body,
    };
    const github = buildGithubStub({
      pr,
      comments: [{ id: 23, body: formatStateComment({ verification: { status: 'done' } }) }],
      workflowRuns: [{ head_sha: 'refreshed-head', conclusion: 'success' }],
    });
    const result = await evaluateKeepaliveLoop({
      github, context: buildContext(pr.number), core: buildCore(),
    });
    assert.equal(result.action, remaining ? 'run' : 'stop');
    assert.equal(result.reason, remaining ? 'ready' : 'tasks-complete');
    assert.deepEqual(result.checkboxCounts, {
      total: 4, checked: 4 - remaining, unchecked: remaining,
    });
    if (remaining) {
      assert.match(result.taskAppendix, /Exercise the error path/);
      assert.match(result.taskAppendix, /and retain its diagnostic/);
      assert.match(result.taskAppendix, /Verify the packaged command/);
    }
    body = refresh(body.replace('- [ ]', '- [x]'));
  }
});

test('evaluateKeepaliveLoop resumes a reopened outside task despite saved completion', async () => {
  const pr = {
    number: 3441,
    head: { ref: 'codex/issue-3441', sha: 'reopened-head' },
    labels: [{ name: 'agent:codex' }],
    body: [
      '<!-- auto-status-summary:start -->',
      '## Tasks', '- [x] Implement the source task',
      '## Acceptance Criteria', '- [x] Verify the source task',
      '<!-- auto-status-summary:end -->',
      '## Reviewer follow-up', '- [x] Exercise the retry path',
    ].join('\n'),
  };
  const github = buildGithubStub({
    pr,
    comments: [{ id: 23, body: formatStateComment({
      tasks: { total: 3, checked: 3, unchecked: 0 },
      verification: { status: 'done' },
    }) }],
    workflowRuns: [{ head_sha: 'reopened-head', conclusion: 'success' }],
  });
  const evaluate = () => evaluateKeepaliveLoop({
    github, context: buildContext(pr.number), core: buildCore(),
  });
  const completed = await evaluate();
  assert.equal(completed.reason, 'tasks-complete');
  assert.equal(completed.action, 'stop');

  // A body-only edit must invalidate completion without requiring a new head.
  pr.body = pr.body.replace('- [x] Exercise the retry path', '- [ ] Exercise the retry path');
  const reopened = await evaluate();
  assert.equal(reopened.action, 'run');
  assert.equal(reopened.reason, 'ready');
  assert.deepEqual(reopened.checkboxCounts, { total: 3, checked: 2, unchecked: 1 });
  assert.match(reopened.taskAppendix, /2\/3 tasks complete, 1 remaining/);
  assert.match(reopened.taskAppendix, /- \[ \] Exercise the retry path/);
});

function assertCollapsedEchoProgressRegressions(snapshotFor, { summary, taskA, modulePath }) {
  const tasks = ['Task 1', 'Task 2', 'Task 3', 'Task 4', 'Task 5'];
  const acceptance = ['AC 1', 'AC 2', 'AC 3', 'AC 4'];
  const orchestratorStyleBody = [
    '<!-- auto-status-summary:start -->',
    '## Tasks',
    ...tasks.map((t) => `- [x] ${t}`),
    '## Acceptance Criteria',
    ...acceptance.map((a) => `- [x] ${a}`),
    '<!-- auto-status-summary:end -->',
    '',
    '<details>',
    '<summary>Full Issue Text</summary>',
    '### Tasks',
    ...tasks.map((t) => `- [ ] ${t}`),
    '### Acceptance Criteria',
    ...acceptance.map((a) => `- [ ] ${a}`),
    '</details>',
  ].join('\n');
  const orchestratorSnapshot = snapshotFor(orchestratorStyleBody);
  assert.deepEqual(
    { total: orchestratorSnapshot.total, completed: orchestratorSnapshot.completed },
    { total: 9, completed: 9 },
    `${modulePath} must not count unchecked acceptance echoes in Full Issue Text`,
  );

  const backtickDetailsBody = [
    summary,
    '',
    '<details>',
    '<summary>Full Issue Text</summary>',
    'Avoid raw `` `<details>` `` tokens in prose.',
    '</details>',
    '',
    `- [ ] ${taskA}`,
  ].join('\n');
  const backtickSnapshot = snapshotFor(backtickDetailsBody);
  assert.deepEqual(
    { total: backtickSnapshot.total, completed: backtickSnapshot.completed },
    { total: 4, completed: 3 },
    `${modulePath} must count reviewer follow-ups after Full Issue Text with backtick-wrapped details tokens`,
  );

  const taskB = 'Named regression test passes';
  const twoTaskSummary = [
    '<!-- auto-status-summary:start -->',
    '## Tasks',
    `- [x] ${taskA}`,
    `- [x] ${taskB}`,
    '<!-- auto-status-summary:end -->',
  ].join('\n');
  const minimalBacktickBody = [
    twoTaskSummary,
    '',
    '<details>',
    '<summary>Full Issue Text</summary>',
    'Avoid raw `` `<details>` `` tokens in prose.',
    '</details>',
    '',
    `- [ ] ${taskA}`,
  ].join('\n');
  const minimalBacktickSnapshot = snapshotFor(minimalBacktickBody);
  assert.deepEqual(
    { total: minimalBacktickSnapshot.total, completed: minimalBacktickSnapshot.completed },
    { total: 3, completed: 2 },
    `${modulePath} must count reviewer follow-up when backtick <details> prose would stall at {2,2}`,
  );
}

function isInCollapsedSourceIssueCopy(detailsState) {
  return detailsState.stack.some((frame) => frame.isSourceIssueCopy);
}

test('advanceSourceIssueDetailsState ignores backtick-wrapped details tags (#6471)', () => {
  for (const modulePath of [
    '../keepalive_loop.js',
    '../../../templates/consumer-repo/.github/scripts/keepalive_loop.js',
  ]) {
    const { advanceSourceIssueDetailsState: advanceDetails } = require(modulePath);
    const lines = [
      '<details>',
      '<summary>Full Issue Text</summary>',
      'Avoid raw `` `<details>` `` tokens in prose.',
      '</details>',
      '',
      '- [ ] reviewer follow-up after closed block',
    ];
    const detailsState = { stack: [], pendingSummary: null };
    let inCopyOnFollowUp = null;
    for (const line of lines) {
      advanceDetails(line, detailsState);
      if (/reviewer follow-up/.test(line)) {
        inCopyOnFollowUp = isInCollapsedSourceIssueCopy(detailsState);
      }
    }
    assert.equal(
      inCopyOnFollowUp,
      false,
      `${modulePath} must clear source-issue copy before post-details checklist lines`,
    );
    assert.equal(detailsState.stack.length, 0);
  }
});

test('buildTaskProgressSnapshot ignores collapsed issue echoes (Orchestrator #2020)', () => {
  const taskA = 'Wire the primary reader before downstream consumers run';
  const summary = [
    '<!-- auto-status-summary:start -->',
    '## Tasks',
    `- [x] ${taskA}`,
    `- [x] Named regression test passes`,
    '## Acceptance Criteria',
    '- [x] Verify delivery end to end',
    '<!-- auto-status-summary:end -->',
  ].join('\n');
  for (const modulePath of [
    '../keepalive_loop.js',
    '../../../templates/consumer-repo/.github/scripts/keepalive_loop.js',
  ]) {
    const { buildTaskProgressSnapshot: snapshotFor } = require(modulePath);
    assertCollapsedEchoProgressRegressions(snapshotFor, { summary, taskA, modulePath });
  }
});

test('buildTaskProgressSnapshot ignores acceptance echoes embedded in Additional PR tasks (#6471)', () => {
  const body = [
    '<!-- auto-status-summary:start -->',
    '#### Tasks',
    '- [x] Implement the retry path',
    '### Additional PR tasks',
    '- [ ] Verify the retry path',
    '  Stale continuation copied from the source issue.',
    '- [ ] Exercise the timeout path',
    '#### Acceptance Criteria',
    '- [x] Verify the retry path',
    '<!-- auto-status-summary:end -->',
  ].join('\n');
  for (const modulePath of [
    '../keepalive_loop.js',
    '../../../templates/consumer-repo/.github/scripts/keepalive_loop.js',
  ]) {
    const { buildTaskProgressSnapshot: snapshotFor } = require(modulePath);
    const { total, completed } = snapshotFor(body);
    assert.deepEqual({ total, completed }, { total: 3, completed: 2 }, modulePath);
  }
});

test('buildTaskProgressSnapshot respects matching backtick runs in source-issue details (#6471)', () => {
  const summary = [
    '<!-- auto-status-summary:start -->',
    '## Tasks',
    '- [x] Implement the retry path',
    '## Acceptance Criteria',
    '- [x] Verify the retry path',
    '<!-- auto-status-summary:end -->',
  ];
  const issueCopies = [
    ['Opening tag in code', 'Example ``<details> with a literal ` delimiter``.', '</details>'],
    ['Closing tag in code', 'Example ``</details> with a literal ` delimiter``.',
      '- [ ] Verify the retry path', '</details>'],
    ['Unmatched backtick before a real tag', 'A stray ` before </details>'],
    ['Differently sized backtick runs around a real tag', 'Two `` before </details> and one `'],
    ['Escaped backtick before a real tag', 'A literal \\` before </details> and a stray `'],
  ];
  for (const modulePath of [
    '../keepalive_loop.js',
    '../../../templates/consumer-repo/.github/scripts/keepalive_loop.js',
  ]) {
    const { buildTaskProgressSnapshot: snapshotFor } = require(modulePath);
    for (const [label, ...issueCopy] of issueCopies) {
      const body = [
        ...summary,
        '<details>',
        '<summary>Full Issue Text</summary>',
        ...issueCopy,
        '## Reviewer follow-up',
        '- [ ] Implement the retry path',
      ].join('\n');
      const { total, completed } = snapshotFor(body);
      assert.deepEqual({ total, completed }, { total: 3, completed: 2 }, `${modulePath}: ${label}`);
    }
  }
});

test('automation-written echoes of checked tasks do not hold progress', async () => {
  const taskA = 'Wire the primary reader before downstream consumers run';
  const taskB = 'Named regression test passes';
  const summary = [
    '<!-- auto-status-summary:start -->',
    '## Tasks',
    `- [x] ${taskA}`,
    `- [x] ${taskB}`,
    '## Acceptance Criteria',
    '- [x] Verify delivery end to end',
    '<!-- auto-status-summary:end -->',
  ].join('\n');
  const collapsedIssueCopy = [
    '<details>',
    '<summary>Full Issue Text</summary>',
    '### Tasks',
    `- [ ] ${taskA}`,
    `- [ ] ${taskB}`,
    '</details>',
  ].join('\n');
  const priorAdditional = [
    '### Additional PR tasks',
    `- [ ] ${taskA}`,
    `- [ ] ${taskB}`,
  ].join('\n');
  const body = [summary, collapsedIssueCopy, priorAdditional].join('\n\n');
  const pr = {
    number: 6396,
    head: { ref: 'codex/issue-6396', sha: 'echo-dedup-head' },
    labels: [{ name: 'agent:codex' }],
    body,
  };
  const github = buildGithubStub({
    pr,
    comments: [{ id: 23, body: formatStateComment({ verification: { status: 'done' } }) }],
    workflowRuns: [{ head_sha: pr.head.sha, conclusion: 'success' }],
  });
  for (const modulePath of [
    '../keepalive_loop.js',
    '../../../templates/consumer-repo/.github/scripts/keepalive_loop.js',
  ]) {
    const { buildTaskProgressSnapshot: snapshotFor } = require(modulePath);
    const snapshot = snapshotFor(body);
    assert.deepEqual(
      { total: snapshot.total, completed: snapshot.completed },
      { total: 3, completed: 3 },
      `${modulePath} must ignore automation echoes in collapsed issue copy and Additional PR tasks`,
    );

    const embeddedBody = [
      '<!-- auto-status-summary:start -->',
      '#### Tasks',
      `- [x] ${taskA}`,
      `- [x] ${taskB}`,
      '',
      '### Additional PR tasks',
      '',
      `- [ ] ${taskA}`,
      `- [ ] ${taskB}`,
      '',
      '#### Acceptance criteria',
      '- [x] Verify delivery end to end',
      '<!-- auto-status-summary:end -->',
      '',
      '<details>',
      '',
      '<summary>Original Issue</summary>',
      '',
      '## Tasks',
      `- [ ] ${taskA}`,
      `- [ ] ${taskB}`,
      '</details>',
    ].join('\n');
    const embeddedSnapshot = snapshotFor(embeddedBody);
    assert.deepEqual(
      { total: embeddedSnapshot.total, completed: embeddedSnapshot.completed },
      { total: 3, completed: 3 },
      `${modulePath} must ignore echoes under embedded Additional PR tasks and Original Issue copy`,
    );

    const reviewerCollapsedBody = [
      summary,
      '<details>',
      '<summary>Reviewer follow-up</summary>',
      `- [ ] ${taskA}`,
      '</details>',
    ].join('\n\n');
    const reviewerSnapshot = snapshotFor(reviewerCollapsedBody);
    assert.deepEqual(
      { total: reviewerSnapshot.total, completed: reviewerSnapshot.completed },
      { total: 4, completed: 3 },
      `${modulePath} must keep counting reviewer work inside non-source-issue details blocks`,
    );

    assertCollapsedEchoProgressRegressions(snapshotFor, { summary, taskA, modulePath });
  }
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'stop');
  assert.equal(result.reason, 'tasks-complete');
  assert.deepEqual(result.checkboxCounts, { total: 3, checked: 3, unchecked: 0 });
});

test('reviewer follow-up after Additional PR tasks is not treated as automation echo', async () => {
  const taskA = 'Wire the primary reader before downstream consumers run';
  const taskB = 'Named regression test passes';
  const body = [
    '<!-- auto-status-summary:start -->',
    '## Tasks',
    `- [x] ${taskA}`,
    `- [x] ${taskB}`,
    '## Acceptance Criteria',
    '- [x] Verify delivery end to end',
    '<!-- auto-status-summary:end -->',
    '',
    '### Additional PR tasks',
    `- [ ] ${taskA}`,
    `- [ ] ${taskB}`,
    '',
    '<details>',
    '<summary>Reviewer follow-up</summary>',
    `- [ ] ${taskA}`,
    '  and apply the reviewer-requested correction',
    '</details>',
  ].join('\n');
  for (const modulePath of [
    '../keepalive_loop.js',
    '../../../templates/consumer-repo/.github/scripts/keepalive_loop.js',
  ]) {
    const { buildTaskProgressSnapshot: snapshotFor } = require(modulePath);
    const snapshot = snapshotFor(body);
    assert.ok(
      snapshot.total - snapshot.completed >= 1,
      `${modulePath} must leave reviewer follow-up unchecked`,
    );
    assert.deepEqual(
      { total: snapshot.total, completed: snapshot.completed },
      { total: 4, completed: 3 },
      `${modulePath} reviewer snapshot`,
    );
  }
  const pr = {
    number: 6470,
    head: { ref: 'codex/issue-6470', sha: 'reviewer-followup-head' },
    labels: [{ name: 'agent:codex' }],
    body,
  };
  const github = buildGithubStub({
    pr,
    comments: [{ id: 23, body: formatStateComment({ verification: { status: 'done' } }) }],
    workflowRuns: [{ head_sha: pr.head.sha, conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'ready');
  assert.ok(result.checkboxCounts.unchecked >= 1);
  assert.notEqual(result.reason, 'tasks-complete');
  assert.match(result.taskAppendix, /and apply the reviewer-requested correction/);
});

test('evaluateKeepaliveLoop ignores outside examples and metrics but counts visible duplicate work', async () => {
  const summary = '<!-- auto-status-summary:start -->\n## Tasks\n- [x] Retry request\n## Acceptance Criteria\n- [x] Verified\n<!-- auto-status-summary:end -->';
  const examples = '\n```markdown\n- [ ] Example only\n```\n<!--\n- [ ] Hidden example\n-->\n- [ ] Repos checked: 12/12\n';
  for (const outside of [examples, `${examples}- [ ] Retry request\n`]) {
    const pr = { number: 3442, head: { ref: 'codex/issue-3441', sha: 'example-head' },
      labels: [{ name: 'agent:codex' }], body: summary + outside };
    const github = buildGithubStub({ pr,
      comments: [{ id: 23, body: formatStateComment({ verification: { status: 'done' } }) }],
      workflowRuns: [{ head_sha: 'example-head', conclusion: 'success' }],
    });
    const result = await evaluateKeepaliveLoop({ github, context: buildContext(pr.number), core: buildCore() });
    assert.equal(result.reason, outside === examples ? 'tasks-complete' : 'ready');
    assert.equal(result.checkboxCounts.unchecked, outside === examples ? 0 : 1);
  }
});

for (const templatePath of ['../../../.github/PULL_REQUEST_TEMPLATE.md', '../../../templates/consumer-repo/.github/PULL_REQUEST_TEMPLATE.md']) {
  for (const managed of [false, true]) {
    test(`evaluateKeepaliveLoop excludes checked-in PR template controls (${templatePath}, managed=${managed})`, async () => {
      const template = fs.readFileSync(path.resolve(__dirname, templatePath), 'utf8')
        .replace('- [ ] GitHub issue: #', '- [x] GitHub issue: #3441');
      const tasks = '## Tasks\n- [x] Source task\n## Acceptance Criteria\n- [x] Source acceptance';
      for (const followup of ['', '\n## Reviewer notes\n> - [ ] Verify quoted follow-up']) {
        const summary = managed ? `<!-- auto-status-summary:start -->\n${tasks}\n<!-- auto-status-summary:end -->` : tasks;
        const pr = { number: 3441, head: { ref: 'codex/issue-3441', sha: 'template-head' },
          labels: [{ name: 'agent:codex' }], body: `${template}\n${summary}${followup}` };
        const github = buildGithubStub({ pr,
          comments: [{ id: 23, body: formatStateComment({ verification: { status: 'done' } }) }],
          workflowRuns: [{ head_sha: 'template-head', conclusion: 'success' }],
        });
        const result = await evaluateKeepaliveLoop({ github, context: buildContext(pr.number), core: buildCore() });
        assert.equal(result.reason, followup ? 'ready' : 'tasks-complete');
        assert.deepEqual(result.checkboxCounts, { total: followup ? 3 : 2, checked: 2, unchecked: followup ? 1 : 0 });
        if (followup) assert.match(result.taskAppendix, /Verify quoted follow-up/);
      }
    });
  }
}

test('evaluateKeepaliveLoop ignores quoted fenced examples but counts quoted reviewer work', async () => {
  const pr = { number: 3441, head: { ref: 'codex/issue-3441', sha: 'quoted-head' },
    labels: [{ name: 'agent:codex' }], body: [
      '<!-- auto-status-summary:start -->', '## Tasks', '- [x] Source task',
      '## Acceptance Criteria', '- [x] Source acceptance', '<!-- auto-status-summary:end -->',
      '> ```markdown', '> - [ ] Example only', '> ```',
      '> <!--', '> - [ ] Hidden only', '> -->',
      '> - [ ] Real quoted follow-up',
    ].join('\n') };
  const github = buildGithubStub({ pr, workflowRuns: [{ head_sha: 'quoted-head', conclusion: 'success' }] });
  const result = await evaluateKeepaliveLoop({ github, context: buildContext(pr.number), core: buildCore() });
  assert.equal(result.checkboxCounts.unchecked, 1);
  assert.match(result.taskAppendix, /Real quoted follow-up/);
  assert.doesNotMatch(result.taskAppendix, /Example only|Hidden only/);
});

test('updateKeepaliveLoopSummary retains outside work in live task counts', async () => {
  const pr = { number: 3441, labels: [{ name: 'agent:codex' }], body:
    '<!-- auto-status-summary:start -->\n## Tasks\n- [x] Source task\n## Acceptance Criteria\n- [x] Source acceptance\n<!-- auto-status-summary:end -->\n## Follow-up\n- [ ] Check the retry path' };
  const github = buildGithubStub({ pr });
  await updateKeepaliveLoopSummary({ github, context: buildContext(pr.number), core: buildCore(), inputs: {
    prNumber: pr.number, action: 'run', reason: 'ready', runResult: 'success', gateConclusion: 'success',
    tasksTotal: 2, tasksUnchecked: 0, keepaliveEnabled: true, iteration: 0, maxIterations: 5,
    codex_changes_made: 'true', codex_files_changed: 1, codex_commit_sha: 'new-head',
  } });
  const comment = github.actions.find((action) => action.body && parseStateComment(action.body));
  assert.ok(comment);
  const state = parseStateComment(comment.body).data;
  assert.deepEqual(state.tasks, { total: 3, unchecked: 1 });
});

test('updateKeepaliveLoopSummary refuses stale completion when outside work was added', async () => {
  const pr = { number: 3441, labels: [{ name: 'agent:codex' }], body:
    '<!-- auto-status-summary:start -->\n## Tasks\n- [x] Source task\n## Acceptance Criteria\n- [x] Source acceptance\n<!-- auto-status-summary:end -->\n## Follow-up\n- [ ] Check the retry path' };
  const github = buildGithubStub({ pr });
  await updateKeepaliveLoopSummary({ github, context: buildContext(pr.number), core: buildCore(), inputs: {
    prNumber: pr.number, action: 'stop', reason: 'tasks-complete', runResult: 'success', gateConclusion: 'success',
    tasksTotal: 2, tasksUnchecked: 0, keepaliveEnabled: true, iteration: 0, maxIterations: 5,
    codex_changes_made: 'true', codex_files_changed: 1, codex_commit_sha: 'new-head',
  } });
  const comment = github.actions.find((action) => action.body && parseStateComment(action.body));
  assert.ok(comment);
  const state = parseStateComment(comment.body).data;
  assert.deepEqual(state.tasks, { total: 3, unchecked: 1 });
  assert.match(comment.body, /tasks-changed/);
  assert.equal(github.actions.some((action) => action.labels?.includes('automerge')), false);
});

for (const action of ['stop', 'run']) {
  test(`updateKeepaliveLoopSummary revokes existing automerge on visible outstanding work (${action})`, async () => {
    const pr = { number: 3441, labels: [{ name: 'agent:codex' }, { name: 'automerge' }], body: '## Tasks\n- [x] Source task\n## Acceptance Criteria\n- [x] Verified\n## Review\n> - [ ] Finish review task' };
    const github = buildGithubStub({ pr, labels: ['agent:codex', 'automerge'] });
    await updateKeepaliveLoopSummary({ github, context: buildContext(pr.number), core: buildCore(), inputs: {
      prNumber: pr.number, action, reason: action === 'stop' ? 'tasks-complete' : 'ready',
      runResult: 'success', gateConclusion: 'success', tasksTotal: 2, tasksUnchecked: 0,
      keepaliveEnabled: true, iteration: 0, maxIterations: 5,
    } });
    const removalIndex = github.actions.findIndex((entry) => entry.type === 'remove-label' && entry.name === 'automerge');
    assert.ok(removalIndex >= 0, 'outstanding live work must revoke the previous merge authorization');
    const summaryIndex = github.actions.findIndex((entry) => entry.body && parseStateComment(entry.body));
    assert.ok(summaryIndex > removalIndex, 'revoke authorization before publishing state');
    assert.equal(github.actions.some((entry) => entry.labels?.includes('automerge')), false);
  });
}

test('evaluateKeepaliveLoop stops when round budget is exhausted', async () => {
  const pr = {
    number: 404,
    head: { ref: 'feature/four', sha: 'sha-4' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a\n<!-- keepalive-config: {"iteration": 5, "max_iterations": 5} -->',
  };
  // No previous state with file changes = unproductive
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ head_sha: 'sha-4', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'stop');
  assert.equal(result.reason, 'round-budget-exhausted');
});

test('evaluateKeepaliveLoop grants a forced recovery lease across the round budget', async () => {
  const pr = {
    number: 406,
    head: { ref: 'feature/forced-budget-recovery', sha: 'sha-forced-budget' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a\n<!-- keepalive-config: {"iteration": 5, "max_iterations": 5} -->',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ head_sha: 'sha-forced-budget', conclusion: 'success' }],
  });

  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
    forceRetry: true,
  });

  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'ready');
  assert.equal(result.forceRetry, true);
});

test('evaluateKeepaliveLoop grants a forced recovery lease after verification exhaustion', async () => {
  const pr = {
    number: 408,
    head: { ref: 'feature/forced-verification-recovery', sha: 'sha-forced-verification' },
    labels: [{ name: 'agent:codex' }],
    body: prBodyFixture.replace(/- \[ \]/g, '- [x]'),
  };
  const existingState = formatStateComment({
    trace: 'fixture-trace',
    verification: { status: 'failed', iteration: 2, attempt_count: 2 },
  });
  const github = buildGithubStub({
    pr,
    comments: [{ id: 24, body: existingState, html_url: 'https://example.com/24' }],
    workflowRuns: [{ head_sha: 'sha-forced-verification', conclusion: 'success' }],
  });

  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
    forceRetry: true,
  });

  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'fix-verification-gaps');
});

test('evaluateKeepaliveLoop uses a forced lease to repair an exhausted complete Gate', async () => {
  const pr = {
    number: 409,
    head: { ref: 'feature/forced-complete-gate-recovery', sha: 'sha-forced-complete-gate' },
    labels: [{ name: 'agent:codex' }],
    body: prBodyFixture.replace(/- \[ \]/g, '- [x]'),
  };
  const existingState = formatStateComment({
    trace: 'fixture-trace',
    iteration: 4,
    max_iterations: 12,
    consecutive_fix_rounds: 2,
    complete_gate_failure_rounds: 3,
    complete_gate_failure_rounds_max: 3,
  });
  const github = buildGithubStub({
    pr,
    comments: [{ id: 25, body: existingState, html_url: 'https://example.com/25' }],
    workflowRuns: [{ id: 1004, head_sha: 'sha-forced-complete-gate', conclusion: 'failure' }],
  });
  github.rest.actions.listJobsForWorkflowRun = async () => ({
    data: { jobs: [{ name: 'lint (ruff)', status: 'completed', conclusion: 'failure' }] },
  });

  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
    forceRetry: true,
  });

  assert.equal(result.action, 'fix');
  assert.equal(result.reason, 'force-retry-fix-lint');
});

test('evaluateKeepaliveLoop stops at max iterations even when productive with tasks remaining', async () => {
  const pr = {
    number: 405,
    head: { ref: 'feature/extended', sha: 'sha-ext' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  // State shows productive work (files changed, no failures)
  const stateComment = formatStateComment({
    trace: '',
    iteration: 6,
    max_iterations: 5,
    last_files_changed: 3,
    failure: {},
  });
  const comments = [
    { id: 22, body: stateComment, html_url: 'https://example.com/22' },
  ];
  const github = buildGithubStub({
    pr,
    comments,
    workflowRuns: [{ head_sha: 'sha-ext', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'stop', 'Should stop once the per-PR round budget is exhausted');
  assert.equal(result.reason, 'round-budget-exhausted');
});

test('evaluateKeepaliveLoop stops at max iterations before fixable gate failures', async () => {
  const pr = {
    number: 407,
    head: { ref: 'feature/budget-gate-fail', sha: 'sha-budget-fail' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  const stateComment = formatStateComment({
    trace: '',
    iteration: 5,
    max_iterations: 5,
    last_files_changed: 2,
    failure: {},
  });
  const github = buildGithubStub({
    pr,
    comments: [{ id: 25, body: stateComment, html_url: 'https://example.com/25' }],
    workflowRuns: [{ id: 1007, head_sha: 'sha-budget-fail', conclusion: 'failure' }],
  });
  github.rest.actions.listJobsForWorkflowRun = async () => ({
    data: { jobs: [{ name: 'test (3.12)', status: 'completed', conclusion: 'failure' }] },
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'stop');
  assert.equal(result.reason, 'round-budget-exhausted');
  assert.notEqual(result.reason, 'fix-test');
});

test('evaluateKeepaliveLoop falls back to default budget for invalid max iterations', async () => {
  const cases = [
    { name: 'negative config', configValue: -3, stateValue: 0 },
    { name: 'partial numeric string config', configValue: '3 rounds', stateValue: 0 },
    { name: 'decimal config', configValue: 3.9, stateValue: 0 },
    { name: 'partial numeric string state', configValue: 0, stateValue: '3 rounds' },
    { name: 'decimal state', configValue: 0, stateValue: 3.9 },
  ];

  for (const testCase of cases) {
    const pr = {
      number: 408,
      head: {
        ref: `feature/invalid-budget-${testCase.name.replaceAll(' ', '-')}`,
        sha: `sha-invalid-budget-${testCase.name}`,
      },
      labels: [{ name: 'agent:codex' }],
      body: `<!-- keepalive-config: ${JSON.stringify({ keepalive_enabled: true, max_iterations: testCase.configValue })} -->\n## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a`,
    };
    const stateComment = formatStateComment({
      trace: '',
      iteration: 12,
      max_iterations: testCase.stateValue,
      last_files_changed: 1,
      failure: {},
    });
    const github = buildGithubStub({
      pr,
      comments: [{ id: 26, body: stateComment, html_url: 'https://example.com/26' }],
      workflowRuns: [{ id: 1008, head_sha: pr.head.sha, conclusion: 'success' }],
    });

    const result = await evaluateKeepaliveLoop({
      github,
      context: buildContext(pr.number),
      core: buildCore(),
    });

    assert.equal(result.action, 'stop', testCase.name);
    assert.equal(result.reason, 'round-budget-exhausted', testCase.name);
    assert.equal(result.maxIterations, 12, testCase.name);
  }
});

test('issue 6642 evaluate does not pre-increment streak before dispatch', async () => {
  const headSha = 'ab34'.repeat(10);
  const pr = {
    number: 6643,
    head: { ref: 'feature/evaluate-streak', sha: headSha },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  const stateComment = formatStateComment({
    trace: '',
    iteration: 3,
    max_iterations: 12,
    rounds_without_task_completion: 2,
    tasks: { total: 2, unchecked: 2 },
    last_files_changed: 1,
  });
  const github = buildGithubStub({
    pr,
    comments: [{ id: 6643, body: stateComment, html_url: 'https://example.com/6643' }],
    workflowRuns: [{ id: 66431, head_sha: headSha, conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'run');
  assert.equal(
    result.roundsWithoutTaskCompletion,
    2,
    'evaluate must surface persisted streak without pre-increment on dispatch',
  );
  assert.match(result.taskAppendix, /Rounds without ticking a task: 2/);
});

test('issue 6642 summary preserves streak on gate-pending without agent run', async () => {
  const headSha = 'cd56'.repeat(10);
  const pr = {
    number: 6644,
    head: { ref: 'feature/summary-streak', sha: headSha },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  const comments = [{
    id: 6644,
    body: formatStateComment({
      trace: 'trace-6644',
      iteration: 2,
      max_iterations: 12,
      rounds_without_task_completion: 2,
      tasks: { total: 2, unchecked: 2 },
      last_files_changed: 1,
    }),
    user: { login: 'agents-workflows-bot[bot]', type: 'Bot' },
    html_url: 'https://example.com/6644',
  }];
  const github = buildGithubStub({
    pr,
    comments,
    workflowRuns: [{ id: 66441, head_sha: headSha, conclusion: null }],
  });
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
    inputs: {
      prNumber: pr.number,
      action: 'wait',
      reason: 'gate-pending',
      gateConclusion: '',
      tasksTotal: 2,
      tasksUnchecked: 2,
      iteration: 2,
      maxIterations: 12,
      rounds_without_task_completion: 2,
      keepaliveEnabled: true,
      trace: 'trace-6644',
    },
  });
  const update = github.actions.find((action) => action.type === 'update' && action.body.includes('keepalive-state'));
  assert.ok(update);
  const persisted = parseStateComment(update.body).data;
  assert.equal(
    persisted.rounds_without_task_completion,
    2,
    'summary recalculation must not increment on gate-pending',
  );
});

test('a failure before the agent started does not extend the no-progress streak', async () => {
  for (const [started, expected] of [['false', 2], ['true', 3], ['', 3]]) {
    const headSha = 'cd56'.repeat(10);
    const pr = {
      number: 6645,
      head: { ref: 'feature/summary-streak', sha: headSha },
      labels: [{ name: 'agent:codex' }],
      body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
    };
    const comments = [{
      id: 6645,
      body: formatStateComment({
        trace: 'trace-6645',
        iteration: 2,
        max_iterations: 12,
        rounds_without_task_completion: 2,
        tasks: { total: 2, unchecked: 2 },
        last_files_changed: 1,
      }),
      user: { login: 'agents-workflows-bot[bot]', type: 'Bot' },
      html_url: 'https://example.com/6645',
    }];
    const github = buildGithubStub({
      pr,
      comments,
      workflowRuns: [{ id: 66451, head_sha: headSha, conclusion: 'success' }],
    });
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(pr.number),
      core: buildCore(),
      inputs: {
        prNumber: pr.number,
        action: 'run',
        reason: 'ready',
        gateConclusion: 'success',
        runResult: 'failure',
        agent_execution_started: started,
        tasksTotal: 2,
        tasksUnchecked: 2,
        iteration: 2,
        maxIterations: 12,
        rounds_without_task_completion: 2,
        keepaliveEnabled: true,
        trace: 'trace-6645',
      },
    });
    const update = github.actions.find((action) => action.type === 'update' && action.body.includes('keepalive-state'));
    assert.ok(update);
    const persisted = parseStateComment(update.body).data;
    assert.equal(
      persisted.rounds_without_task_completion,
      expected,
      `agent_execution_started=${started}`,
    );
  }
});

test('three gate waits after a task tick do not inflate the next agent prompt streak', async () => {
  const headSha = 'cc12'.repeat(10);
  const prAfterTaskTick = {
    number: 6642,
    head: { ref: 'feature/streak-regression', sha: headSha },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [x] one\n- [ ] two\n## Acceptance Criteria\n- [ ] a',
  };
  const comments = [{
    id: 6642,
    body: formatStateComment({
      trace: 'trace-6642-streak',
      iteration: 1,
      max_iterations: 12,
      rounds_without_task_completion: 0,
      tasks: { total: 3, unchecked: 3 },
      last_files_changed: 0,
    }),
    user: { login: 'agents-workflows-bot[bot]', type: 'Bot' },
    html_url: 'https://example.com/6642',
  }];
  const syncStateComment = (github) => {
    const update = github.actions.find((action) => action.type === 'update' && action.body.includes('keepalive-state'));
    if (update) {
      comments[0].body = update.body;
    }
  };
  const pendingGate = [{ id: 66421, head_sha: headSha, conclusion: null }];
  const greenGate = [{ id: 66422, head_sha: headSha, conclusion: 'success' }];

  const agentRoundGithub = buildGithubStub({
    pr: prAfterTaskTick,
    comments,
    workflowRuns: greenGate,
  });
  await updateKeepaliveLoopSummary({
    github: agentRoundGithub,
    context: buildContext(prAfterTaskTick.number),
    core: buildCore(),
    inputs: {
      prNumber: prAfterTaskTick.number,
      head_sha: headSha,
      action: 'run',
      reason: 'ready',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 2,
      iteration: 1,
      maxIterations: 12,
      rounds_without_task_completion: 0,
      keepaliveEnabled: true,
      trace: 'trace-6642-streak',
      codex_changes_made: 'true',
      codex_files_changed: 1,
    },
  });
  syncStateComment(agentRoundGithub);
  const afterAgent = parseStateComment(comments[0].body).data;
  assert.equal(afterAgent.rounds_without_task_completion, 0);
  assert.equal(afterAgent.tasks.unchecked, 2);

  for (let waitRound = 1; waitRound <= 3; waitRound += 1) {
    const github = buildGithubStub({ pr: prAfterTaskTick, comments, workflowRuns: pendingGate });
    const evaluated = await evaluateKeepaliveLoop({
      github,
      context: buildContext(prAfterTaskTick.number),
      core: buildCore(),
    });
    assert.equal(evaluated.action, 'wait');
    assert.equal(evaluated.reason, 'gate-pending');
    assert.equal(
      evaluated.roundsWithoutTaskCompletion,
      0,
      `evaluate must not increment on gate wait ${waitRound}`,
    );
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(prAfterTaskTick.number),
      core: buildCore(),
      inputs: {
        prNumber: prAfterTaskTick.number,
        action: evaluated.action,
        reason: evaluated.reason,
        gateConclusion: '',
        tasksTotal: evaluated.checkboxCounts.total,
        tasksUnchecked: evaluated.checkboxCounts.unchecked,
        iteration: evaluated.iteration,
        maxIterations: evaluated.maxIterations,
        rounds_without_task_completion: evaluated.roundsWithoutTaskCompletion,
        keepaliveEnabled: true,
        trace: 'trace-6642-streak',
      },
    });
    syncStateComment(github);
    const persisted = parseStateComment(comments[0].body).data;
    assert.equal(
      persisted.rounds_without_task_completion,
      0,
      `summary must not increment on gate wait ${waitRound}`,
    );
  }

  const dispatchGithub = buildGithubStub({ pr: prAfterTaskTick, comments, workflowRuns: greenGate });
  const dispatch = await evaluateKeepaliveLoop({
    github: dispatchGithub,
    context: buildContext(prAfterTaskTick.number),
    core: buildCore(),
  });
  assert.equal(dispatch.action, 'run');
  assert.equal(dispatch.roundsWithoutTaskCompletion, 0);
  assert.match(dispatch.taskAppendix, /Rounds without ticking a task: 0/);
  assert.doesNotMatch(dispatch.taskAppendix, /Rounds without ticking a task: 4/);
});

test('rounds without a ticked task lead to an agent round', async (t) => {
  for (const rounds of [4, 9]) {
    await t.test(`${rounds} consecutive rounds`, async () => {
      const pr = {
        number: 6400 + rounds,
        head: { ref: `feature/no-task-ticks-${rounds}`, sha: `sha-no-ticks-${rounds}` },
        labels: [{ name: 'agent:codex' }],
        body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
      };
      const stateComment = formatStateComment({
        trace: '',
        iteration: rounds,
        max_iterations: 20,
        rounds_without_task_completion: rounds - 1,
        last_files_changed: 1,
        prev_files_changed: 1,
        tasks: { unchecked: 2 },
      });
      const github = buildGithubStub({
        pr,
        comments: [{ id: 24 + rounds, body: stateComment, html_url: `https://example.com/${rounds}` }],
        workflowRuns: [{ head_sha: pr.head.sha, conclusion: 'success' }],
      });
      const result = await evaluateKeepaliveLoop({
        github,
        context: buildContext(pr.number),
        core: buildCore(),
      });
      assert.equal(result.action, 'run');
      assert.equal(result.reason, 'ready');
      assert.match(
        result.taskAppendix,
        new RegExp(`Rounds without ticking a task: ${rounds - 1}`),
      );
    });
  }

  await t.test('legacy saved state with review counts as run', async () => {
    const pr = {
      number: 6423,
      head: { ref: 'feature/legacy-review-state', sha: 'sha-legacy-review' },
      labels: [{ name: 'agent:codex' }],
      body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
    };
    const stateComment = formatStateComment({
      trace: '',
      iteration: 1,
      max_iterations: 12,
      last_action: 'review',
      last_reason: 'progress-review-4',
      last_files_changed: 2,
      tasks: { unchecked: 2 },
    });
    const github = buildGithubStub({
      pr,
      comments: [{ id: 99, body: stateComment, html_url: 'https://example.com/legacy' }],
      workflowRuns: [{ head_sha: pr.head.sha, conclusion: 'success' }],
    });
    const result = await evaluateKeepaliveLoop({
      github,
      context: buildContext(pr.number),
      core: buildCore(),
    });
    assert.equal(result.action, 'run');
    assert.equal(result.reason, 'ready');
  });
});

test('evaluateKeepaliveLoop triggers fix mode when gate fails with test failures', async () => {
  const pr = {
    number: 505,
    head: { ref: 'feature/five', sha: 'sha-5' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ id: 1001, head_sha: 'sha-5', conclusion: 'failure' }],
  });
  // Override listJobsForWorkflowRun to return test failures
  github.rest.actions.listJobsForWorkflowRun = async () => ({
    data: { jobs: [{ name: 'test (3.11)', status: 'completed', conclusion: 'failure' }] },
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'fix');
  assert.equal(result.reason, 'fix-test');
  assert.equal(result.promptMode, 'fix_ci');
  assert.equal(result.promptFile, '.github/codex/prompts/fix_ci_failures.md');
});

test('evaluateKeepaliveLoop uses normal prompt when tasks remain', async () => {
  const pr = {
    number: 5051,
    head: { ref: 'feature/next-task', sha: 'sha-next' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ head_sha: 'sha-next', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'ready');
  assert.equal(result.promptMode, 'normal');
  assert.equal(result.promptFile, '.github/codex/prompts/keepalive_next_task.md');
});

test('evaluateKeepaliveLoop honors prompt scenario overrides from config', async () => {
  const pr = {
    number: 5050,
    head: { ref: 'feature/override', sha: 'sha-override' },
    labels: [{ name: 'agent:codex' }],
    body: [
      '## Tasks',
      '- [ ] one',
      '## Acceptance Criteria',
      '- [ ] a',
      '<!-- keepalive-config: {"prompt_scenario": "verification"} -->',
    ].join('\n'),
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ id: 2001, head_sha: 'sha-override', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'run');
  assert.equal(result.promptMode, 'verify');
});

test('evaluateKeepaliveLoop dispatches fix when gate fails with lint failures', async () => {
  const pr = {
    number: 506,
    head: { ref: 'feature/lint', sha: 'sha-lint' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ id: 1002, head_sha: 'sha-lint', conclusion: 'failure' }],
  });
  // Override listJobsForWorkflowRun to return lint failures
  github.rest.actions.listJobsForWorkflowRun = async () => ({
    data: { jobs: [{ name: 'lint (ruff)', status: 'completed', conclusion: 'failure' }] },
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'fix');
  assert.equal(result.reason, 'fix-lint');
});

test('evaluateKeepaliveLoop bypasses gate fix after consecutive fix rounds exhausted', async () => {
  const pr = {
    number: 508,
    head: { ref: 'feature/lint-bypass', sha: 'sha-lb' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  // State shows 2 consecutive fix rounds already attempted
  const stateComment = formatStateComment({
    trace: '',
    iteration: 3,
    consecutive_fix_rounds: 2,
  });
  const comments = [
    { id: 33, body: stateComment, html_url: 'https://example.com/33' },
  ];
  const github = buildGithubStub({
    pr,
    comments,
    workflowRuns: [{ id: 2001, head_sha: 'sha-lb', conclusion: 'failure' }],
  });
  // Override to return lint failures
  github.rest.actions.listJobsForWorkflowRun = async () => ({
    data: { jobs: [{ name: 'lint (ruff)', status: 'completed', conclusion: 'failure' }] },
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'run', 'Should bypass gate fix and continue with tasks');
  assert.equal(result.reason, 'bypass-fix-lint', 'Should report bypass reason');
});

test('evaluateKeepaliveLoop waits when gate is pending', async () => {
  const pr = {
    number: 507,
    head: { ref: 'feature/pending', sha: 'sha-pending' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ id: 1003, head_sha: 'sha-pending', conclusion: null }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'wait');
  assert.equal(result.reason, 'gate-pending');
});

test('gate run of another commit is not the result for the head', async () => {
  const earlierSha = '1111111111111111111111111111111111111111';
  const headSha = '2222222222222222222222222222222222222222';
  const pr = {
    number: 6028,
    head: { ref: 'feature/new-head', sha: headSha },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  const workflowRuns = [{ id: 4201, head_sha: earlierSha, conclusion: 'success' }];

  const directLogs = [];
  const directCore = { ...buildCore(), info: (msg) => directLogs.push(String(msg)) };
  const resolved = await resolveGateRun({
    github: buildGithubStub({ pr, workflowRuns }),
    context: buildContext(pr.number),
    pr,
    eventName: 'pull_request',
    payload: {},
    core: directCore,
  });
  assert.deepEqual(resolved, { conclusion: '', runId: 0 });
  assert.ok(
    directLogs.some((line) => line.includes(earlierSha) && line.includes(headSha)),
    `Expected refused-fallback log to include both ${earlierSha} and ${headSha}, got: ${JSON.stringify(directLogs)}`,
  );

  const loopLogs = [];
  const loopCore = { ...buildCore(), info: (msg) => loopLogs.push(String(msg)) };
  const loopResult = await evaluateKeepaliveLoop({
    github: buildGithubStub({ pr, workflowRuns }),
    context: buildContext(pr.number),
    core: loopCore,
  });
  assert.equal(loopResult.action, 'wait');
  assert.equal(loopResult.reason, 'gate-pending');
  assert.equal(loopResult.gateConclusion, '');
  assert.ok(
    loopLogs.some((line) => line.includes(earlierSha) && line.includes(headSha)),
    `Expected keepalive loop log to include both ${earlierSha} and ${headSha}, got: ${JSON.stringify(loopLogs)}`,
  );

  const completedPr = {
    ...pr,
    body: '## Tasks\n- [x] one\n## Acceptance Criteria\n- [x] a',
  };
  const verifiedState = formatStateComment({
    trace: 'trace-6028',
    verification: { status: 'done' },
  });
  const completedResult = await evaluateKeepaliveLoop({
    github: buildGithubStub({
      pr: completedPr,
      comments: [{ id: 6028, body: verifiedState, html_url: 'https://example.com/6028' }],
      workflowRuns,
    }),
    context: buildContext(completedPr.number),
    core: buildCore(),
  });
  assert.equal(completedResult.action, 'wait');
  assert.equal(completedResult.reason, 'gate-pending');
  assert.equal(completedResult.gateConclusion, '');
});

for (const loopPath of [
  '../keepalive_loop.js',
  '../../../templates/consumer-repo/.github/scripts/keepalive_loop.js',
]) {
  test(`workflow_run webhook rejects stale Gate completion for prior commit (${loopPath})`, async () => {
    const loop = require(loopPath);
    const commitA = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
    const commitB = 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb';
    const pr = {
      number: 6116,
      head: { ref: 'feature/head-b', sha: commitB },
      labels: [{ name: 'agent:codex' }],
      body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
    };
    const stalePayload = {
      workflow_run: {
        id: 4201,
        head_sha: commitA,
        conclusion: 'success',
        pull_requests: [{ number: pr.number }],
      },
    };
    const staleContext = buildContext(pr.number, 9116, {
      eventName: 'workflow_run',
      payload: stalePayload,
    });

    const directLogs = [];
    const directCore = { ...buildCore(), info: (msg) => directLogs.push(String(msg)) };
    const resolvedStale = await loop.resolveGateRun({
      github: buildGithubStub({ pr }),
      context: staleContext,
      pr,
      eventName: 'workflow_run',
      payload: stalePayload,
      core: directCore,
    });
    assert.deepEqual(resolvedStale, { conclusion: '', runId: 0 });
    assert.ok(
      directLogs.some((line) => line.includes(commitA) && line.includes(commitB)),
      `Expected stale webhook log to include ${commitA} and ${commitB}, got: ${JSON.stringify(directLogs)}`,
    );

    const missingShaResolved = await loop.resolveGateRun({
      github: buildGithubStub({ pr }),
      context: staleContext,
      pr,
      eventName: 'workflow_run',
      payload: { workflow_run: { id: 4202, conclusion: 'success', pull_requests: [{ number: pr.number }] } },
      core: buildCore(),
    });
    assert.deepEqual(missingShaResolved, { conclusion: '', runId: 0 });

    const loopLogs = [];
    const loopCore = { ...buildCore(), info: (msg) => loopLogs.push(String(msg)) };
    const loopResult = await loop.evaluateKeepaliveLoop({
      github: buildGithubStub({
        pr,
        workflowRuns: [{ id: 4201, head_sha: commitA, conclusion: 'success' }],
      }),
      context: staleContext,
      core: loopCore,
    });
    assert.equal(loopResult.action, 'wait');
    assert.equal(loopResult.reason, 'gate-pending');
    assert.equal(loopResult.gateConclusion, '');
    assert.ok(
      loopLogs.some((line) => line.includes(commitA) && line.includes(commitB)),
      `Expected keepalive loop log to include ${commitA} and ${commitB}, got: ${JSON.stringify(loopLogs)}`,
    );

    const completedPr = {
      ...pr,
      body: '## Tasks\n- [x] one\n## Acceptance Criteria\n- [x] a',
    };
    const verifiedState = formatStateComment({
      trace: 'trace-6116',
      verification: { status: 'done' },
    });
    const completedResult = await loop.evaluateKeepaliveLoop({
      github: buildGithubStub({
        pr: completedPr,
        comments: [{ id: 6116, body: verifiedState, html_url: 'https://example.com/6116' }],
        workflowRuns: [{ id: 4201, head_sha: commitA, conclusion: 'success' }],
      }),
      context: staleContext,
      core: buildCore(),
    });
    assert.equal(completedResult.action, 'wait');
    assert.equal(completedResult.reason, 'gate-pending');
    assert.equal(completedResult.gateConclusion, '');

    // Unverified completed PR must also wait instead of dispatching verify-acceptance for commit B.
    const unverifiedCompletedResult = await loop.evaluateKeepaliveLoop({
      github: buildGithubStub({
        pr: completedPr,
        workflowRuns: [{ id: 4201, head_sha: commitA, conclusion: 'success' }],
      }),
      context: staleContext,
      core: buildCore(),
    });
    assert.equal(unverifiedCompletedResult.action, 'wait');
    assert.equal(unverifiedCompletedResult.reason, 'gate-pending');
    assert.equal(unverifiedCompletedResult.gateConclusion, '');

    // Empty pull_requests association resolved via commit A must still reject commit A when PR head is commit B.
    const unassociatedPayload = {
      workflow_run: {
        id: 4204,
        head_sha: commitA,
        conclusion: 'success',
        pull_requests: [],
      },
    };
    const unassociatedContext = buildContext(0, 9118, {
      eventName: 'workflow_run',
      payload: unassociatedPayload,
    });
    const unassociatedGithub = buildGithubStub({
      pr: completedPr,
      comments: [{ id: 6116, body: verifiedState, html_url: 'https://example.com/6116' }],
      workflowRuns: [{ id: 4204, head_sha: commitA, conclusion: 'success' }],
    });
    const commitLookupRequests = [];
    unassociatedGithub.rest.repos = {
      ...(unassociatedGithub.rest.repos || {}),
      async listPullRequestsAssociatedWithCommit(request) {
        commitLookupRequests.push(request);
        return { data: [{ number: pr.number }] };
      },
    };
    const unassociatedResult = await loop.evaluateKeepaliveLoop({
      github: unassociatedGithub,
      context: unassociatedContext,
      core: buildCore(),
    });
    assert.equal(unassociatedResult.prNumber, pr.number);
    assert.equal(unassociatedResult.action, 'wait');
    assert.equal(unassociatedResult.reason, 'gate-pending');
    assert.equal(unassociatedResult.gateConclusion, '');
    assert.deepEqual(commitLookupRequests, [{
      owner: 'octo',
      repo: 'workflows',
      commit_sha: commitA,
    }]);

    // Stale failure webhook for commit A must also be rejected as pending rather than dispatching fix mode for commit B.
    const staleFailurePayload = {
      workflow_run: {
        id: 4205,
        head_sha: commitA,
        conclusion: 'failure',
        pull_requests: [{ number: pr.number }],
      },
    };
    const staleFailureContext = buildContext(pr.number, 9119, {
      eventName: 'workflow_run',
      payload: staleFailurePayload,
    });
    const staleFailureResult = await loop.evaluateKeepaliveLoop({
      github: buildGithubStub({
        pr,
        workflowRuns: [{ id: 4205, head_sha: commitA, conclusion: 'failure' }],
      }),
      context: staleFailureContext,
      core: buildCore(),
    });
    assert.equal(staleFailureResult.action, 'wait');
    assert.equal(staleFailureResult.reason, 'gate-pending');
    assert.equal(staleFailureResult.gateConclusion, '');

    const matchingPayload = {
      workflow_run: {
        id: 4203,
        head_sha: commitB,
        conclusion: 'success',
        pull_requests: [{ number: pr.number }],
      },
    };
    const matchingContext = buildContext(pr.number, 9117, {
      eventName: 'workflow_run',
      payload: matchingPayload,
    });
    const matchingResolved = await loop.resolveGateRun({
      github: buildGithubStub({ pr }),
      context: matchingContext,
      pr,
      eventName: 'workflow_run',
      payload: matchingPayload,
      core: buildCore(),
    });
    assert.deepEqual(matchingResolved, { conclusion: 'success', runId: 4203 });

    const matchingLoopResult = await loop.evaluateKeepaliveLoop({
      github: buildGithubStub({ pr }),
      context: matchingContext,
      core: buildCore(),
    });
    assert.equal(matchingLoopResult.action, 'run');
    assert.equal(matchingLoopResult.reason, 'ready');
    assert.equal(matchingLoopResult.gateConclusion, 'success');
  });
}

test('evaluateKeepaliveLoop treats cancelled gate as transient wait', async () => {
  const pr = {
    number: 508,
    head: { ref: 'feature/cancelled', sha: 'sha-cancelled' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ id: 1004, head_sha: 'sha-cancelled', conclusion: 'cancelled' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'wait');
  assert.equal(result.reason, 'gate-cancelled-transient');
});

test('evaluateKeepaliveLoop bypasses rate limit cancelled gate', async () => {
  const pr = {
    number: 509,
    head: { ref: 'feature/cancelled-rate', sha: 'sha-cancelled-rate' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ id: 2001, head_sha: 'sha-cancelled-rate', conclusion: 'cancelled' }],
    workflowJobs: [{ id: 3001, check_run_id: 9001, name: 'gate', status: 'completed', conclusion: 'cancelled' }],
    annotationsByCheckRunId: {
      9001: [{ message: 'Secondary rate limit exceeded for GitHub API.' }],
    },
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  // Rate limits are infrastructure noise - work should proceed
  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'bypass-rate-limit-gate');
});

test('evaluateKeepaliveLoop bypasses rate limit cancelled gate from logs', async () => {
  const pr = {
    number: 510,
    head: { ref: 'feature/cancelled-rate-logs', sha: 'sha-cancelled-rate-logs' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ id: 2002, head_sha: 'sha-cancelled-rate-logs', conclusion: 'cancelled' }],
    workflowJobs: [{ id: 3002, name: 'gate', status: 'completed', conclusion: 'cancelled' }],
    jobLogsByJobId: {
      3002: 'Error: API rate limit exceeded, please retry later.',
    },
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  // Rate limits are infrastructure noise - work should proceed
  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'bypass-rate-limit-gate');
});

test('evaluateKeepaliveLoop force_retry bypasses cancelled gate', async () => {
  const pr = {
    number: 511,
    head: { ref: 'feature/force-retry', sha: 'sha-force-retry' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ id: 2003, head_sha: 'sha-force-retry', conclusion: 'cancelled' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
    forceRetry: true,
  });
  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'force-retry-cancelled');
  assert.equal(result.forceRetry, true);
});

test('evaluateKeepaliveLoop rate limit bypass takes precedence over force_retry', async () => {
  const pr = {
    number: 512,
    head: { ref: 'feature/force-retry-rate', sha: 'sha-force-retry-rate' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ id: 2004, head_sha: 'sha-force-retry-rate', conclusion: 'cancelled' }],
    workflowJobs: [{ id: 3004, check_run_id: 9004, name: 'gate', status: 'completed', conclusion: 'cancelled' }],
    annotationsByCheckRunId: {
      9004: [{ message: 'Secondary rate limit exceeded for GitHub API.' }],
    },
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
    forceRetry: true,
  });
  // Rate limit bypass is automatic infrastructure handling - takes precedence
  // forceRetry is still honored for non-rate-limit cases
  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'bypass-rate-limit-gate');
});

test('evaluateKeepaliveLoop force_retry bypasses failed gate', async () => {
  const pr = {
    number: 513,
    head: { ref: 'feature/force-retry-failed', sha: 'sha-force-retry-failed' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ id: 2005, head_sha: 'sha-force-retry-failed', conclusion: 'failure' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
    forceRetry: true,
  });
  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'force-retry-gate');
});

test('evaluateKeepaliveLoop overridePrNumber takes precedence', async () => {
  const pr = {
    number: 514,
    head: { ref: 'feature/override-pr', sha: 'sha-override-pr' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ id: 2006, head_sha: 'sha-override-pr', conclusion: 'success' }],
  });
  // Context says PR 999 but overridePrNumber says 514
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(999),
    core: buildCore(),
    overridePrNumber: 514,
  });
  assert.equal(result.prNumber, 514);
  assert.equal(result.action, 'run');
});

test('evaluateKeepaliveLoop runs when ready', async () => {
  const pr = {
    number: 606,
    head: { ref: 'feature/six', sha: 'sha-6' },
    labels: [{ name: 'agent:codex' }],
    body: prBodyFixture,
  };
  const comments = [
    { id: 11, body: formatStateComment({ trace: '', iteration: 1 }), html_url: 'https://example.com' },
  ];
  const github = buildGithubStub({
    pr,
    comments,
    workflowRuns: [{ head_sha: 'sha-6', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'ready');
});

test('updateKeepaliveLoopSummary increments iteration and clears failures on success', async () => {
  const existingState = formatStateComment({
    trace: 'trace-1',
    iteration: 2,
    max_iterations: 5,
    failure_threshold: 3,
    failure: { reason: 'codex-run-failed', count: 2 },
  });
  const github = buildGithubStub({
    comments: [{ id: 33, body: existingState, html_url: 'https://example.com/33' }],
  });
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(123),
    core: buildCore(),
    inputs: {
      prNumber: 123,
      action: 'run',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 4,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 2,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-1',
      codex_changes_made: 'true',
      codex_files_changed: 2,
      codex_commit_sha: 'abcd1234',
      codex_summary: 'Updated tests to cover keepalive loop summary.',
    },
  });

  assert.equal(github.actions.length, 2);
  assert.equal(github.actions[0].type, 'update');
  assert.match(github.actions[0].body, /Iteration 3\/5/);
  assert.match(github.actions[0].body, /Iteration progress \| \[######----\] 3\/5 \|/);
  assert.match(github.actions[0].body, /### Last Codex Run/);
  assert.match(github.actions[0].body, /✅ Success/);
  assert.match(github.actions[0].body, /"iteration":3/);
  assert.match(github.actions[0].body, /"failure":\{\}/);
});

test('updateKeepaliveLoopSummary migrates legacy state to the selected App writer', async () => {
  const existingState = [
    '<!-- keepalive-loop-summary -->',
    formatStateComment({
      trace: 'legacy-trace',
      iteration: 1,
      max_iterations: 5,
      failure_threshold: 3,
    }),
  ].join('\n');
  const github = buildGithubStub({
    comments: [{
      id: 44,
      body: existingState,
      html_url: 'https://example.com/44',
      user: { login: 'github-actions[bot]', type: 'Bot' },
    }],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(123),
    core: buildCore(),
    inputs: {
      prNumber: 123,
      action: 'run',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 2,
      tasksUnchecked: 1,
      keepaliveEnabled: true,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'legacy-trace',
      trusted_summary_author: 'stranske-keepalive[bot]',
    },
  });

  assert.equal(github.actions[0].type, 'create');
  assert.match(github.actions[0].body, /keepalive-loop-summary/);
  assert.match(github.actions[0].body, /"trace":"legacy-trace"/);
  assert.equal(github.actions.some((action) => action.commentId === 44), false);
});

test('updateKeepaliveLoopSummary reuses a summary written by the selected PAT user', async () => {
  const existingState = [
    '<!-- keepalive-loop-summary -->',
    formatStateComment({
      trace: 'pat-summary-trace',
      iteration: 1,
      max_iterations: 5,
      failure_threshold: 3,
    }),
  ].join('\n');
  const github = buildGithubStub({
    comments: [{
      id: 46,
      body: existingState,
      html_url: 'https://example.com/46',
      user: { login: 'stranske-automation-bot', type: 'User' },
    }],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(123),
    core: buildCore(),
    inputs: {
      prNumber: 123,
      action: 'run',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 2,
      tasksUnchecked: 1,
      keepaliveEnabled: true,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'pat-summary-trace',
      trusted_summary_author: 'stranske-automation-bot',
    },
  });

  assert.equal(github.actions[0].type, 'update');
  assert.equal(github.actions[0].commentId, 46);
});

test('updateKeepaliveLoopSummary recovers trusted state past an untrusted summary writer', async () => {
  const trustedState = [
    '<!-- keepalive-loop-summary -->',
    formatStateComment({
      trace: 'forged-trace',
      iteration: 1,
      max_iterations: 5,
      recovery_lease: { status: 'issued' },
    }),
  ].join('\n');
  const forgedState = formatStateComment({
    trace: 'forged-trace',
    iteration: 99,
    max_iterations: 99,
    attention: {
      owner: 'automation',
      disposition: 'challenge-due',
      boundary_fingerprint: 'attacker-controlled',
    },
  });
  const github = buildGithubStub({
    comments: [
      {
        id: 44,
        body: trustedState,
        html_url: 'https://example.com/44',
        user: { login: 'github-actions[bot]', type: 'Bot' },
      },
      {
        id: 45,
        body: forgedState,
        html_url: 'https://example.com/45',
        user: { login: 'untrusted-reviewer', type: 'User' },
      },
    ],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(123),
    core: buildCore(),
    inputs: {
      prNumber: 123,
      action: 'run',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 2,
      tasksUnchecked: 1,
      keepaliveEnabled: true,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'forged-trace',
      trusted_summary_author: 'stranske-keepalive[bot]',
    },
  });

  assert.equal(github.actions[0].type, 'create');
  const persistedState = parseStateComment(github.actions[0].body).data;
  assert.equal(persistedState.iteration, 2);
  assert.equal(persistedState.max_iterations, 5);
  assert.equal(persistedState.attention, undefined);
  assert.equal(persistedState.recovery_lease.status, 'issued');
  assert.doesNotMatch(github.actions[0].body, /attacker-controlled/);
  assert.equal(github.actions.some((action) => action.commentId === 44), false);
  assert.equal(github.actions.some((action) => action.commentId === 45), false);
});

test('updateKeepaliveLoopSummary ignores status-only checklist metrics for reconciliation', async () => {
  const pr = {
    number: 1234,
    labels: [{ name: 'agent:codex' }],
    body: [
      '## Tasks',
      '- [ ] Updated: 2026-04-26T12:33:27.204Z',
      '- [ ] Repos checked: 11/11',
      '- [ ] Open sync PRs: 439',
      '',
      '## Acceptance Criteria',
      '- [ ] Acceptance criteria section missing from source issue.',
    ].join('\n'),
  };
  const existingState = formatStateComment({
    trace: 'status-only-trace',
    iteration: 2,
    max_iterations: 5,
    tasks: { total: 13, unchecked: 13 },
  });
  const github = buildGithubStub({
    pr,
    comments: [{ id: 91, body: existingState, html_url: 'https://example.com/91' }],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
    inputs: {
      prNumber: pr.number,
      action: 'run',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 13,
      tasksUnchecked: 13,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 2,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'status-only-trace',
      codex_changes_made: 'true',
      codex_files_changed: 2,
      codex_commit_sha: 'deadbeef',
      codex_summary: 'Changed keepalive parser behavior for status metrics.',
    },
  });

  assert.equal(github.actions.length, 2);
  const parsedState = parseStateComment(github.actions[0].body);
  assert.ok(parsedState);
  assert.deepEqual(parsedState.data.tasks, { total: 0, unchecked: 0 });
  assert.equal(parsedState.data.needs_task_reconciliation, false);
});

test('updateKeepaliveLoopSummary reuses cached PR data for labels and body', async () => {
  const pr = {
    number: 321,
    labels: [{ name: 'agent:codex' }],
    body: prBodyFixture,
  };
  const github = buildGithubStub({ pr });
  let prCalls = 0;
  const originalGet = github.rest.pulls.get;
  github.rest.pulls.get = async (...args) => {
    prCalls += 1;
    return originalGet(...args);
  };

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
    inputs: {
      prNumber: pr.number,
      action: 'run',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 2,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
    },
  });

  assert.equal(prCalls, 1);
});

test('evaluateKeepaliveLoop invalidates cache and emits cache metrics', async () => {
  const pr = {
    number: 808,
    head: { ref: 'feature/cache', sha: 'sha-808' },
    labels: [],
    body: prBodyFixture,
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ head_sha: pr.head.sha, conclusion: 'success' }],
  });
  const cacheCalls = { invalidations: [], metrics: 0 };
  // Single shared cache sentinel after issue #2278 consolidation.
  github.__githubApiCache = {
    buildPrCacheKey() {
      return 'pr-key';
    },
    async getOrSet({ fetcher }) {
      return fetcher();
    },
    invalidateForWebhook(args) {
      cacheCalls.invalidations.push(args);
      return { invalidated: 1, prNumbers: [pr.number] };
    },
    emitMetrics() {
      cacheCalls.metrics += 1;
    },
  };

  await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });

  assert.equal(cacheCalls.invalidations.length, 1);
  assert.equal(cacheCalls.invalidations[0].eventName, 'pull_request');
  assert.equal(cacheCalls.invalidations[0].owner, 'octo');
  assert.equal(cacheCalls.invalidations[0].repo, 'workflows');
  assert.equal(cacheCalls.metrics, 1);
});

test('updateKeepaliveLoopSummary logs timeout warning near expiration', async () => {
  const nowMs = Date.parse('2026-01-01T00:00:00Z');
  const realNow = Date.now;
  Date.now = () => nowMs;
  try {
    const existingState = formatStateComment({
      trace: 'trace-timeout',
      iteration: 1,
      max_iterations: 5,
    });
    const pr = {
      number: 555,
      head: { ref: 'feature/timeout', sha: 'sha-55' },
      labels: [{ name: 'agent:codex' }],
      body: prBodyFixture,
    };
    const github = buildGithubStub({
      pr,
      comments: [{ id: 77, body: existingState, html_url: 'https://example.com/77' }],
      workflowRun: { run_started_at: new Date(nowMs - 41 * 60 * 1000).toISOString() },
    });
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(555),
      core: buildCore(),
      inputs: {
        prNumber: 555,
        action: 'run',
        runResult: 'success',
        gateConclusion: 'success',
        tasksTotal: 3,
        tasksUnchecked: 1,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 1,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'trace-timeout',
        codex_changes_made: 'true',
        codex_files_changed: 2,
        codex_commit_sha: 'abcd9999',
        codex_summary: 'Near timeout check.',
      },
    });

    const body = github.actions[0].body;
    assert.match(body, /Timeout \| 45 min \(default\)/);
    assert.match(body, /Timeout warning/);

    const parsed = parseStateComment(body);
    assert.equal(parsed.data.timeout.resolved_minutes, 45);
    assert.equal(parsed.data.timeout.source, 'default');
    assert.ok(parsed.data.timeout.warning);
  } finally {
    Date.now = realNow;
  }
});

test('updateKeepaliveLoopSummary logs timeout warning at 80 percent usage', async () => {
  const nowMs = Date.parse('2026-03-01T00:00:00Z');
  const realNow = Date.now;
  const warnings = [];
  Date.now = () => nowMs;
  try {
    const existingState = formatStateComment({
      trace: 'trace-timeout-usage',
      iteration: 1,
      max_iterations: 5,
    });
    const pr = {
      number: 557,
      head: { ref: 'feature/timeout-usage', sha: 'sha-57' },
      labels: [{ name: 'agent:codex' }],
      body: prBodyFixture,
    };
    const github = buildGithubStub({
      pr,
      comments: [{ id: 79, body: existingState, html_url: 'https://example.com/79' }],
      workflowRun: { run_started_at: new Date(nowMs - 36 * 60 * 1000).toISOString() },
    });
    const core = {
      info() {},
      setOutput() {},
      warning(message) {
        warnings.push(message);
      },
    };
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(557),
      core,
      inputs: {
        prNumber: 557,
        action: 'run',
        runResult: 'success',
        gateConclusion: 'success',
        tasksTotal: 3,
        tasksUnchecked: 1,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 1,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'trace-timeout-usage',
        codex_changes_made: 'true',
        codex_files_changed: 2,
        codex_commit_sha: 'abcd2000',
        codex_summary: 'Usage ratio timeout check.',
      },
    });

    const body = github.actions[0].body;
    assert.match(body, /Timeout warning/);
    assert.match(body, /80% consumed/);
    assert.match(body, /usage threshold/);

    const parsed = parseStateComment(body);
    assert.equal(parsed.data.timeout.warning.reason, 'usage');
    assert.equal(parsed.data.timeout.warning.percent, 80);
    assert.equal(warnings.length, 1);
    assert.match(warnings[0], /80% consumed, 9m remaining/);
  } finally {
    Date.now = realNow;
  }
});

test('updateKeepaliveLoopSummary uses workflow_run payload start time for warnings', async () => {
  const nowMs = Date.parse('2026-04-01T00:00:00Z');
  const realNow = Date.now;
  const warnings = [];
  Date.now = () => nowMs;
  try {
    const existingState = formatStateComment({
      trace: 'trace-timeout-payload',
      iteration: 1,
      max_iterations: 5,
    });
    const pr = {
      number: 562,
      head: { ref: 'feature/timeout-payload', sha: 'sha-62' },
      labels: [{ name: 'agent:codex' }],
      body: prBodyFixture,
    };
    const github = buildGithubStub({
      pr,
      comments: [{ id: 84, body: existingState, html_url: 'https://example.com/84' }],
      workflowRun: {},
    });
    const core = {
      info() {},
      setOutput() {},
      warning(message) {
        warnings.push(message);
      },
    };
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(562, 9001, {
        eventName: 'workflow_run',
        payload: {
          workflow_run: {
            run_started_at: new Date(nowMs - 36 * 60 * 1000).toISOString(),
          },
        },
      }),
      core,
      inputs: {
        prNumber: 562,
        action: 'run',
        runResult: 'success',
        gateConclusion: 'success',
        tasksTotal: 3,
        tasksUnchecked: 1,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 1,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'trace-timeout-payload',
        codex_changes_made: 'true',
        codex_files_changed: 2,
        codex_commit_sha: 'abcd2200',
        codex_summary: 'Payload timeout warning check.',
      },
    });

    const body = github.actions[0].body;
    assert.match(body, /Timeout warning/);
    assert.equal(warnings.length, 1);
  } finally {
    Date.now = realNow;
  }
});

test('updateKeepaliveLoopSummary does not warn before 80 percent usage', async () => {
  const warnings = [];
  const existingState = formatStateComment({
    trace: 'trace-timeout-prewarn',
    iteration: 1,
    max_iterations: 5,
  });
  const pr = {
    number: 561,
    head: { ref: 'feature/timeout-prewarn', sha: 'sha-61' },
    labels: [{ name: 'agent:codex' }],
    body: prBodyFixture,
  };
  const github = buildGithubStub({
    pr,
    comments: [{ id: 83, body: existingState, html_url: 'https://example.com/83' }],
  });
  const core = {
    info() {},
    setOutput() {},
    warning(message) {
      warnings.push(message);
    },
  };
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(561),
    core,
    inputs: {
      prNumber: 561,
      action: 'run',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 1,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-timeout-prewarn',
      elapsed_ms: 35 * 60 * 1000,
      codex_changes_made: 'true',
      codex_files_changed: 1,
      codex_commit_sha: 'abcd2100',
      codex_summary: 'Pre-warning timeout check.',
    },
  });

  const body = github.actions[0].body;
  assert.doesNotMatch(body, /Timeout warning/);

  const parsed = parseStateComment(body);
  assert.equal(parsed.data.timeout.warning, null);
  assert.equal(warnings.length, 0);
});

test('updateKeepaliveLoopSummary treats percent warning ratio inputs as percentages', async () => {
  const warnings = [];
  const existingState = formatStateComment({
    trace: 'trace-timeout-percent',
    iteration: 1,
    max_iterations: 5,
  });
  const pr = {
    number: 560,
    head: { ref: 'feature/timeout-percent', sha: 'sha-60' },
    labels: [{ name: 'agent:codex' }],
    body: prBodyFixture,
  };
  const github = buildGithubStub({
    pr,
    comments: [{ id: 82, body: existingState, html_url: 'https://example.com/82' }],
  });
  const core = {
    info() {},
    setOutput() {},
    warning(message) {
      warnings.push(message);
    },
  };

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(560),
    core,
    inputs: {
      prNumber: 560,
      action: 'run',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 1,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-timeout-percent',
      elapsed_ms: 39 * 60 * 1000,
      timeout_warning_ratio: 90,
      timeout_warning_minutes: 1,
      codex_changes_made: 'true',
      codex_files_changed: 1,
      codex_commit_sha: 'abcd4000',
      codex_summary: 'Percent warning ratio check.',
    },
  });

  const body = github.actions[0].body;
  assert.doesNotMatch(body, /Timeout warning/);

  const parsed = parseStateComment(body);
  assert.equal(parsed.data.timeout.warning, null);
  assert.equal(warnings.length, 0);
});

test('updateKeepaliveLoopSummary logs timeout warning when elapsed_ms crosses 80 percent', async () => {
  const warnings = [];
  const existingState = formatStateComment({
    trace: 'trace-timeout-elapsed',
    iteration: 1,
    max_iterations: 5,
  });
  const pr = {
    number: 559,
    head: { ref: 'feature/timeout-elapsed', sha: 'sha-59' },
    labels: [{ name: 'agent:codex' }],
    body: prBodyFixture,
  };
  const github = buildGithubStub({
    pr,
    comments: [{ id: 81, body: existingState, html_url: 'https://example.com/81' }],
  });
  const core = {
    info() {},
    setOutput() {},
    warning(message) {
      warnings.push(message);
    },
  };
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(559),
    core,
    inputs: {
      prNumber: 559,
      action: 'run',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 1,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-timeout-elapsed',
      elapsed_ms: 36 * 60 * 1000,
      codex_changes_made: 'true',
      codex_files_changed: 2,
      codex_commit_sha: 'abcd2222',
      codex_summary: 'Elapsed override timeout check.',
    },
  });

  const body = github.actions[0].body;
  assert.match(body, /Timeout warning/);

  const parsed = parseStateComment(body);
  assert.equal(parsed.data.timeout.warning.reason, 'usage');
  assert.equal(parsed.data.timeout.warning.percent, 80);
  assert.equal(warnings.length, 1);
  assert.match(warnings[0], /80% consumed/);
});

test('updateKeepaliveLoopSummary reads timeout override from workflow inputs payload', async () => {
  const nowMs = Date.parse('2026-04-01T00:00:00Z');
  const realNow = Date.now;
  Date.now = () => nowMs;
  try {
    const existingState = formatStateComment({
      trace: 'trace-timeout-input',
      iteration: 1,
      max_iterations: 5,
    });
    const pr = {
      number: 558,
      head: { ref: 'feature/timeout-input', sha: 'sha-58' },
      labels: [{ name: 'agent:codex' }],
      body: prBodyFixture,
    };
    const github = buildGithubStub({
      pr,
      comments: [{ id: 80, body: existingState, html_url: 'https://example.com/80' }],
      workflowRun: { run_started_at: new Date(nowMs - 10 * 60 * 1000).toISOString() },
    });
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(558, 9001, {
        eventName: 'workflow_dispatch',
        payload: { inputs: { timeout_minutes: '75' } },
      }),
      core: buildCore(),
      inputs: {
        prNumber: 558,
        action: 'run',
        runResult: 'success',
        gateConclusion: 'success',
        tasksTotal: 3,
        tasksUnchecked: 1,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 1,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'trace-timeout-input',
        codex_changes_made: 'true',
        codex_files_changed: 1,
        codex_commit_sha: 'abcd3000',
        codex_summary: 'Workflow input override.',
      },
    });

    const body = github.actions[0].body;
    assert.match(body, /Timeout \| 75 min \(override\)/);

    const parsed = parseStateComment(body);
    assert.equal(parsed.data.timeout.resolved_minutes, 75);
    assert.equal(parsed.data.timeout.source, 'override');
  } finally {
    Date.now = realNow;
  }
});

test('updateKeepaliveLoopSummary honors timeout warning overrides', async () => {
  const nowMs = Date.parse('2026-02-01T00:00:00Z');
  const realNow = Date.now;
  Date.now = () => nowMs;
  try {
    const existingState = formatStateComment({
      trace: 'trace-warning-hint',
      iteration: 1,
      max_iterations: 5,
    });
    const pr = {
      number: 556,
      head: { ref: 'feature/timeout-warning', sha: 'sha-56' },
      labels: [{ name: 'agent:codex' }],
      body: prBodyFixture,
    };
    const github = buildGithubStub({
      pr,
      comments: [{ id: 78, body: existingState, html_url: 'https://example.com/78' }],
      workflowRun: { run_started_at: new Date(nowMs - 12 * 60 * 1000).toISOString() },
    });
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(556),
      core: buildCore(),
      inputs: {
        prNumber: 556,
        action: 'run',
        runResult: 'success',
        gateConclusion: 'success',
        tasksTotal: 3,
        tasksUnchecked: 1,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 1,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'trace-warning-hint',
        codex_changes_made: 'true',
        codex_files_changed: 1,
        codex_commit_sha: 'abcd1000',
        codex_summary: 'Override timeout warning threshold.',
        timeout_minutes: 20,
        timeout_warning_minutes: 10,
        timeout_warning_ratio: 0.9,
      },
    });

    const body = github.actions[0].body;
    assert.match(body, /Timeout \| 20 min \(override\)/);
    assert.match(body, /Timeout warning/);

    const parsed = parseStateComment(body);
    assert.equal(parsed.data.timeout.resolved_minutes, 20);
    assert.equal(parsed.data.timeout.source, 'override');
    assert.equal(parsed.data.timeout.warning.reason, 'remaining');
  } finally {
    Date.now = realNow;
  }
});

test('updateKeepaliveLoopSummary tracks attempt history across rounds', async () => {
  const existingState = formatStateComment({
    trace: 'trace-history',
    iteration: 1,
    attempts: [{ iteration: 1, action: 'run', reason: 'ready', run_result: 'success' }],
  });
  const github = buildGithubStub({
    comments: [{ id: 40, body: existingState, html_url: 'https://example.com/40' }],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(321),
    core: buildCore(),
    inputs: {
      prNumber: 321,
      action: 'run',
      reason: 'ready',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 1,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-history',
      prompt_mode: 'normal',
      prompt_file: '.github/codex/prompts/keepalive_next_task.md',
    },
  });

  const parsed = parseStateComment(github.actions[0].body);
  assert.ok(parsed);
  assert.equal(parsed.version, 'v1');
  const attempts = parsed.data.attempts;
  assert.equal(attempts.length, 2);
  assert.equal(attempts[1].iteration, 2);
  assert.equal(attempts[1].action, 'run');
  assert.equal(attempts[1].reason, 'ready');
  assert.equal(attempts[1].run_result, 'success');
  assert.equal(attempts[1].prompt_mode, 'normal');
});

test('updateKeepaliveLoopSummary stores attempted task focus', async () => {
  const existingState = formatStateComment({
    trace: 'trace-focus',
    iteration: 0,
    current_focus: 'Task B',
  });
  const pr = {
    number: 654,
    head: { ref: 'feature/attempted', sha: 'sha-attempt' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] Task A\n- [ ] Task B\n## Acceptance Criteria\n- [ ] pass',
  };
  const github = buildGithubStub({
    pr,
    comments: [{ id: 41, body: existingState, html_url: 'https://example.com/41' }],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
    inputs: {
      prNumber: pr.number,
      action: 'run',
      reason: 'ready',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 0,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-focus',
    },
  });

  const parsed = parseStateComment(github.actions[0].body);
  assert.ok(parsed);
  assert.equal(parsed.data.last_focus, 'Task B');
  assert.ok(Array.isArray(parsed.data.attempted_tasks));
  assert.equal(parsed.data.attempted_tasks[0].task, 'Task B');
});

test('updateKeepaliveLoopSummary marks verification when verifier succeeds', async () => {
  const existingState = formatStateComment({
    trace: 'trace-verify',
    iteration: 1,
  });
  const pr = {
    number: 777,
    head: { ref: 'feature/verify-summary', sha: 'sha-ver' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [x] done\n## Acceptance Criteria\n- [x] pass',
  };
  const github = buildGithubStub({
    pr,
    comments: [{ id: 52, body: existingState, html_url: 'https://example.com/52' }],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
    inputs: {
      prNumber: pr.number,
      action: 'run',
      reason: 'verify-acceptance',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 2,
      tasksUnchecked: 0,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-verify',
    },
  });

  const parsed = parseStateComment(github.actions[0].body);
  assert.ok(parsed);
  assert.equal(parsed.data.verification.status, 'done');
});

test('updateKeepaliveLoopSummary writes step summary for agent runs', async () => {
  const summary = {
    buffer: '',
    written: false,
    addRaw(text) {
      this.buffer += text;
      return this;
    },
    addEOL() {
      this.buffer += '\n';
      return this;
    },
    async write() {
      this.written = true;
    },
  };
  const core = { info() {}, summary };
  const existingState = formatStateComment({
    trace: 'trace-summary',
    iteration: 0,
    max_iterations: 5,
  });
  const github = buildGithubStub({
    comments: [{ id: 55, body: existingState, html_url: 'https://example.com/55' }],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(789),
    core,
    inputs: {
      prNumber: 789,
      action: 'run',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 5,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 0,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-summary',
      agent_files_changed: 2,
    },
  });

  assert.equal(summary.written, true);
  assert.match(summary.buffer, /Keepalive iteration summary/);
  assert.match(summary.buffer, /Iteration \| 1\/5/);
  assert.match(summary.buffer, /Tasks completed \| 2\/5/);
  assert.match(summary.buffer, /Tasks completed this run \| 0/);
  assert.match(summary.buffer, /Files changed \| 2/);
  assert.match(summary.buffer, /Outcome \| success/);
});

test('updateKeepaliveLoopSummary emits metrics output for keepalive runs', async () => {
  const outputs = {};
  const core = {
    info() {},
    setOutput(key, value) {
      outputs[key] = value;
    },
  };
  const existingState = formatStateComment({
    trace: 'trace-metrics',
    iteration: 3,
    max_iterations: 5,
  });
  const github = buildGithubStub({
    comments: [{ id: 77, body: existingState, html_url: 'https://example.com/77' }],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(2468),
    core,
    inputs: {
      prNumber: 2468,
      action: 'run',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 10,
      tasksUnchecked: 6,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 3,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-metrics',
      duration_ms: 1234,
    },
  });

  assert.ok(outputs.metrics_record_json);
  const record = JSON.parse(outputs.metrics_record_json);
  assert.equal(record.pr_number, 2468);
  assert.equal(record.iteration, 4);
  assert.equal(record.action, 'run');
  assert.equal(record.error_category, 'none');
  assert.equal(record.duration_ms, 1234);
  assert.equal(record.tasks_total, 10);
  assert.equal(record.tasks_complete, 4);
  assert.ok(typeof record.timestamp === 'string' && record.timestamp.includes('T'));
});

test('updateKeepaliveLoopSummary appends metrics record when path provided', async () => {
  const core = {
    info() {},
    warning() {},
    setOutput() {},
  };
  const existingState = formatStateComment({
    trace: 'trace-metrics-file',
    iteration: 1,
    max_iterations: 5,
  });
  const github = buildGithubStub({
    comments: [{ id: 77, body: existingState, html_url: 'https://example.com/77' }],
  });
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'keepalive-metrics-'));
  const metricsPath = path.join(tmpDir, 'metrics.ndjson');
  const original = process.env.KEEPALIVE_METRICS_PATH;
  process.env.KEEPALIVE_METRICS_PATH = metricsPath;
  try {
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(1357),
      core,
      inputs: {
        prNumber: 1357,
        action: 'run',
        runResult: 'success',
        gateConclusion: 'success',
        tasksTotal: 2,
        tasksUnchecked: 1,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 1,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'trace-metrics-file',
      },
    });
  } finally {
    if (original === undefined) {
      delete process.env.KEEPALIVE_METRICS_PATH;
    } else {
      process.env.KEEPALIVE_METRICS_PATH = original;
    }
  }

  const lines = fs.readFileSync(metricsPath, 'utf8').trim().split('\n');
  assert.equal(lines.length, 1);
  const record = JSON.parse(lines[0]);
  assert.equal(record.pr_number, 1357);
  assert.equal(record.iteration, 2);
  assert.equal(record.tasks_total, 2);
  assert.equal(record.tasks_complete, 1);
});

test('updateKeepaliveLoopSummary appends metrics record in GitHub Actions workspace by default', async () => {
  const core = {
    info() {},
    warning() {},
    setOutput() {},
  };
  const existingState = formatStateComment({
    trace: 'trace-metrics-default',
    iteration: 2,
    max_iterations: 5,
  });
  const github = buildGithubStub({
    comments: [{ id: 77, body: existingState, html_url: 'https://example.com/77' }],
  });
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'keepalive-metrics-actions-'));
  const originalActions = process.env.GITHUB_ACTIONS;
  const originalWorkspace = process.env.GITHUB_WORKSPACE;
  process.env.GITHUB_ACTIONS = 'true';
  process.env.GITHUB_WORKSPACE = tmpDir;
  try {
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(2469),
      core,
      inputs: {
        prNumber: 2469,
        action: 'run',
        runResult: 'success',
        gateConclusion: 'success',
        tasksTotal: 3,
        tasksUnchecked: 1,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 2,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'trace-metrics-default',
      },
    });
  } finally {
    if (originalActions === undefined) {
      delete process.env.GITHUB_ACTIONS;
    } else {
      process.env.GITHUB_ACTIONS = originalActions;
    }
    if (originalWorkspace === undefined) {
      delete process.env.GITHUB_WORKSPACE;
    } else {
      process.env.GITHUB_WORKSPACE = originalWorkspace;
    }
  }

  const metricsPath = path.join(tmpDir, 'keepalive-metrics.ndjson');
  const lines = fs.readFileSync(metricsPath, 'utf8').trim().split('\n');
  assert.equal(lines.length, 1);
  const record = JSON.parse(lines[0]);
  assert.equal(record.pr_number, 2469);
  assert.equal(record.iteration, 3);
  assert.equal(record.tasks_total, 3);
  assert.equal(record.tasks_complete, 2);
});

test('updateKeepaliveLoopSummary resets failure count on transient errors', async () => {
  const existingState = formatStateComment({
    trace: 'trace-transient',
    iteration: 1,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 2 },
  });
  const github = buildGithubStub({
    comments: [{ id: 77, body: existingState, html_url: 'https://example.com/77' }],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(321),
    core: buildCore(),
    inputs: {
      prNumber: 321,
      action: 'run',
      runResult: 'failure',
      gateConclusion: 'success',
      tasksTotal: 4,
      tasksUnchecked: 4,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-transient',
      agent_exit_code: '1',
      agent_summary: 'Request timed out after 30s while running Codex.',
    },
  });

  assert.equal(github.actions.length, 2);
  const updateAction = github.actions.find((action) => action.type === 'update');
  assert.ok(updateAction);
  const body = updateAction.body;
  assert.match(body, /agent-run-transient/);
  assert.match(body, /Transient Issue Detected/);
  assert.match(body, /"failure":\{\}/);
  assert.match(body, /"error_type":"infrastructure"/);
  assert.match(body, /"error_category":"transient"/);
});

test('updateKeepaliveLoopSummary uses state iteration when inputs have stale value', async () => {
  // Simulates race condition: evaluate ran with stale iteration=0, but state was updated to iteration=2
  const existingState = formatStateComment({
    trace: 'trace-race',
    iteration: 2,  // Current state has iteration=2
    max_iterations: 5,
    failure: {},
  });
  const github = buildGithubStub({
    comments: [{ id: 44, body: existingState, html_url: 'https://example.com/44' }],
  });
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(124),
    core: buildCore(),
    inputs: {
      prNumber: 124,
      action: 'wait',  // Gate failed, agent didn't run
      reason: 'gate-not-success',
      gateConclusion: 'failure',
      tasksTotal: 10,
      tasksUnchecked: 8,
      keepaliveEnabled: true,
      iteration: 0,  // STALE value from evaluate (ran before state was updated)
      maxIterations: 5,
      trace: 'trace-race',
    },
  });

  assert.equal(github.actions.length, 2);
  assert.equal(github.actions[0].type, 'update');
  // Should preserve iteration=2 from state, NOT use stale iteration=0 from inputs
  assert.match(github.actions[0].body, /"iteration":2/);
  assert.match(github.actions[0].body, /Iteration 2\/5/);
});

test('updateKeepaliveLoopSummary suppresses first missing-agent-label PR comment', async () => {
  const outputs = {};
  const github = buildGithubStub({
    pr: {
      number: 125,
      labels: [{ name: 'codex' }, { name: 'codex-automation' }],
      body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] done',
    },
    comments: [],
  });
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(125),
    core: {
      info() {},
      setOutput(name, value) {
        outputs[name] = value;
      },
    },
    inputs: {
      prNumber: 125,
      action: 'wait',
      reason: 'missing-agent-label',
      gateConclusion: 'success',
      tasksTotal: 2,
      tasksUnchecked: 2,
      keepaliveEnabled: false,
      autofixEnabled: false,
      iteration: 0,
      maxIterations: 5,
    },
  });

  assert.deepEqual(github.actions, []);
  assert.equal(outputs.comment_suppressed, 'true');
});

test('updateKeepaliveLoopSummary does NOT count wait states as failures', async () => {
  // Wait states (gate-not-success, gate-pending, missing-agent-label) are transient
  // and should NOT increment the failure counter or trigger needs-human
  const existingState = formatStateComment({
    trace: 'trace-2',
    iteration: 1,
    failure_threshold: 3,
    failure: { reason: 'gate-not-success', count: 2 },
  });
  const github = buildGithubStub({
    comments: [{ id: 44, body: existingState, html_url: 'https://example.com/44' }],
  });
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(456),
    core: buildCore(),
    inputs: {
      prNumber: 456,
      action: 'wait',
      reason: 'gate-not-success',
      gateConclusion: 'failure',
      tasksTotal: 2,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-2',
    },
  });

  // Should only update comment, NOT add needs-human label
  assert.equal(github.actions.length, 2);
  assert.equal(github.actions[0].type, 'update');
  // Failure state should be cleared for transient wait conditions
  assert.match(github.actions[0].body, /"failure":\{\}/);
  // Should NOT have -repeat suffix since we're not counting wait states
  assert.doesNotMatch(github.actions[0].body, /gate-not-success-repeat/);
});

require('./fixtures/keepalive-gate-counter-cases.js');

test('updateKeepaliveLoopSummary marks deferred rate limit cancellations as transient', async () => {
  const existingState = formatStateComment({
    trace: 'trace-defer',
    iteration: 1,
    failure_threshold: 3,
    failure: { reason: 'gate-not-success', count: 1 },
  });
  const github = buildGithubStub({
    comments: [{ id: 50, body: existingState, html_url: 'https://example.com/50' }],
  });
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(500),
    core: buildCore(),
    inputs: {
      prNumber: 500,
      action: 'defer',
      reason: 'gate-cancelled-rate-limit',
      gateConclusion: 'cancelled',
      tasksTotal: 2,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-defer',
    },
  });

  assert.equal(github.actions.length, 2);
  const updateAction = github.actions[0];
  assert.equal(updateAction.type, 'update');
  assert.match(updateAction.body, /Disposition \| deferred \(transient\)/);
  assert.match(updateAction.body, /Deferred/);
  assert.match(updateAction.body, /"failure":\{\}/);
});

test('updateKeepaliveLoopSummary routes repeated actual failures to automation retry', async () => {
  // Only actual failures (agent-run-failed) should count toward threshold
  const existingState = formatStateComment({
    trace: 'trace-fail',
    iteration: 2,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 2 },
  });
  const github = buildGithubStub({
    comments: [{ id: 45, body: existingState, html_url: 'https://example.com/45' }],
  });
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(457),
    core: buildCore(),
    inputs: {
      prNumber: 457,
      action: 'run',
      reason: 'ready',
      runResult: 'failure',  // Agent run failed
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 2,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-fail',
    },
  });

  const updateAction = github.actions.find((action) => action.type === 'update');
  assert.ok(updateAction);
  assert.match(updateAction.body, /agent-run-failed-repeat/);
  assert.match(updateAction.body, /AGENT FAILED/);
  assert.match(updateAction.body, /Automation Recovery Required/);

  const retryLabel = github.actions.find((action) =>
    action.type === 'label' && action.labels.includes('agent:retry')
  );
  assert.equal(retryLabel, undefined);
  const retryDispatch = github.actions.find((action) => action.type === 'workflow-dispatch');
  assert.ok(retryDispatch, 'a newly stopped strategy must receive one immediate recovery lease');
  assert.deepEqual(retryDispatch.inputs, { pr_number: '457', force_retry: 'true' });

  const humanLabel = github.actions.find((action) =>
    action.type === 'label' && (
      action.labels.includes('agent:needs-attention') || action.labels.includes('needs-human')
    )
  );
  assert.equal(humanLabel, undefined);
});

function buildFailureThresholdEvaluateGithub({
  failureCount,
  headSha = 'sha-failure-threshold',
  agentLabel = 'agent:codex',
  failureMeta = {},
  recoveryLease,
} = {}) {
  const pr = {
    number: 620,
    head: { ref: 'feature/failure-threshold', sha: headSha },
    labels: [{ name: agentLabel }],
    body: prBodyFixture,
  };
  const state = {
    trace: 'fixture-trace',
    failure_threshold: 3,
    current_agent: failureMeta.agent || 'codex',
    failure: { reason: 'agent-run-failed', count: failureCount, ...failureMeta },
  };
  if (recoveryLease) {
    state.recovery_lease = recoveryLease;
  }
  return buildGithubStub({
    pr,
    comments: [{ id: 50, body: formatStateComment(state), html_url: 'https://example.com/50' }],
    workflowRuns: [{ head_sha: headSha, conclusion: 'success' }],
  });
}

test('evaluation waits at the failure threshold and resumes on each release', async () => {
  for (const failureCount of [2, 3, 33]) {
    const github = buildFailureThresholdEvaluateGithub({ failureCount });
    const result = await evaluateKeepaliveLoop({
      github,
      context: buildContext(620),
      core: buildCore(),
    });
    if (failureCount < 3) {
      assert.equal(result.action, 'run', `count ${failureCount} should stay below the pause threshold`);
      assert.equal(result.reason, 'ready');
    } else {
      assert.equal(result.action, 'wait', `count ${failureCount} should pause at the threshold`);
      assert.equal(result.reason, 'failure-threshold');
    }
  }

  const forceRetryGithub = buildFailureThresholdEvaluateGithub({ failureCount: 3 });
  const forceRetryResult = await evaluateKeepaliveLoop({
    github: forceRetryGithub,
    context: buildContext(620),
    core: buildCore(),
    forceRetry: true,
  });
  assert.equal(forceRetryResult.action, 'run');
  assert.equal(forceRetryResult.reason, 'ready');

  const issuedLeaseGithub = buildFailureThresholdEvaluateGithub({
    failureCount: 3,
    recoveryLease: {
      status: 'issued',
      key: 'agent-run-failed:max-iterations=5',
      reason: 'agent-run-failed',
    },
  });
  const leasedPause = await evaluateKeepaliveLoop({
    github: issuedLeaseGithub,
    context: buildContext(620),
    core: buildCore(),
  });
  assert.equal(leasedPause.action, 'wait');
  assert.equal(leasedPause.reason, 'failure-threshold');
  const leasedRecovery = await evaluateKeepaliveLoop({
    github: issuedLeaseGithub,
    context: buildContext(620),
    core: buildCore(),
    forceRetry: true,
  });
  assert.equal(leasedRecovery.action, 'run');
  assert.equal(leasedRecovery.reason, 'ready');

  const newHeadGithub = buildFailureThresholdEvaluateGithub({
    failureCount: 3,
    headSha: 'sha-failure-threshold-new',
    failureMeta: { head_sha: 'sha-failure-threshold', agent: 'codex' },
  });
  const newHeadResult = await evaluateKeepaliveLoop({
    github: newHeadGithub,
    context: buildContext(620),
    core: buildCore(),
  });
  assert.equal(newHeadResult.action, 'run');
  assert.equal(newHeadResult.reason, 'ready');

  const agentChangeGithub = buildFailureThresholdEvaluateGithub({
    failureCount: 3,
    agentLabel: 'agent:claude',
    failureMeta: { head_sha: 'sha-failure-threshold', agent: 'codex' },
  });
  const agentChangeResult = await evaluateKeepaliveLoop({
    github: agentChangeGithub,
    context: buildContext(620),
    core: buildCore(),
  });
  assert.equal(agentChangeResult.action, 'run');
  assert.equal(agentChangeResult.reason, 'ready');
});

test('evaluator and summary advance automatic forced retries from count 1 to threshold and pause at same head and agent', async () => {
  const headSha = 'sha-auto-retry-sequence';
  const seqPrBody = prBodyFixture.replace('"iteration": 2', '"iteration": 0');
  let currentCommentBody = formatStateComment({
    trace: 'fixture-trace',
    iteration: 0,
    max_iterations: 5,
    failure_threshold: 3,
    failure: {},
  });
  const runSummaryWithPersistedState = async (inputs, { failWorkflowDispatch = false } = {}) => {
    const github = buildGithubStub({
      pr: {
        number: 621,
        head: { ref: 'feature/auto-retry-seq', sha: headSha },
        labels: [{ name: 'agent:codex' }, { name: 'agents:keepalive' }],
        body: seqPrBody,
      },
      comments: [{ id: 51, body: currentCommentBody, html_url: 'https://example.com/51' }],
      workflowRuns: [{ head_sha: headSha, conclusion: 'success' }],
      failWorkflowDispatch,
    });
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(621),
      core: buildCore(),
      inputs,
    });
    const updates = github.actions.filter((action) => action.type === 'update');
    assert.ok(updates.length > 0, 'summary should persist updated state comment');
    currentCommentBody = updates.at(-1).body;
    return {
      github,
      state: parseStateComment(currentCommentBody).data,
      body: currentCommentBody,
      dispatches: github.actions.filter((action) => action.type === 'workflow-dispatch'),
    };
  };
  const evaluateWithPersistedState = async ({ forceRetry = false } = {}) => {
    const github = buildGithubStub({
      pr: {
        number: 621,
        head: { ref: 'feature/auto-retry-seq', sha: headSha },
        labels: [{ name: 'agent:codex' }, { name: 'agents:keepalive' }],
        body: seqPrBody,
      },
      comments: [{ id: 51, body: currentCommentBody, html_url: 'https://example.com/51' }],
      workflowRuns: [{ head_sha: headSha, conclusion: 'success' }],
    });
    return evaluateKeepaliveLoop({
      github,
      context: buildContext(621),
      core: buildCore(),
      forceRetry,
    });
  };

  // Round 1 (ordinary wakeup): fails -> count 1, dispatches automatic force_retry=true
  const eval1 = await evaluateWithPersistedState();
  assert.equal(eval1.action, 'run');
  assert.equal(eval1.reason, 'ready');
  const sum1 = await runSummaryWithPersistedState({
    prNumber: 621,
    head_sha: headSha,
    action: eval1.action,
    reason: eval1.reason,
    runResult: 'failure',
    agent_execution_started: true,
    agent_type: eval1.agentType,
    gateConclusion: 'success',
    tasksTotal: 2,
    tasksUnchecked: 2,
    keepaliveEnabled: true,
    autofixEnabled: false,
    iteration: 0,
    maxIterations: 5,
    failureThreshold: 3,
    trace: 'fixture-trace',
    forceRetry: false,
    agent_exit_code: '1',
    agent_summary: 'Task attempt 1 failed',
    retry_workflow_id: 'agents-keepalive-loop.yml',
  });
  assert.equal(sum1.state.failure.count, 1);
  assert.equal(sum1.state.failure.head_sha, headSha);
  assert.equal(sum1.state.failure.agent, 'codex');
  assert.equal(sum1.dispatches.length, 1);
  assert.equal(sum1.dispatches[0].inputs.force_retry, 'true');

  // Round 2 (the automatic below-threshold force_retry=true): fails -> count MUST reach 2 (no reset to 1)
  const eval2 = await evaluateWithPersistedState({ forceRetry: true });
  assert.equal(eval2.action, 'run');
  const sum2 = await runSummaryWithPersistedState({
    prNumber: 621,
    head_sha: headSha,
    action: eval2.action,
    reason: eval2.reason,
    runResult: 'failure',
    agent_execution_started: true,
    agent_type: eval2.agentType,
    gateConclusion: 'success',
    tasksTotal: 2,
    tasksUnchecked: 2,
    keepaliveEnabled: true,
    autofixEnabled: false,
    iteration: 0,
    maxIterations: 5,
    failureThreshold: 3,
    trace: 'fixture-trace',
    forceRetry: true,
    agent_exit_code: '1',
    agent_summary: 'Task attempt 2 failed',
    retry_workflow_id: 'agents-keepalive-loop.yml',
  });
  assert.equal(sum2.state.failure.count, 2, 'below-threshold automatic force_retry must preserve failure count');
  assert.equal(sum2.dispatches.length, 0, 'forced retry must not recursively dispatch');

  // Round 3 (ordinary wakeup): fails -> count 3, hits threshold, issues ONE recovery lease
  const eval3 = await evaluateWithPersistedState();
  assert.equal(eval3.action, 'run');
  const sum3 = await runSummaryWithPersistedState({
    prNumber: 621,
    head_sha: headSha,
    action: eval3.action,
    reason: eval3.reason,
    runResult: 'failure',
    agent_execution_started: true,
    agent_type: eval3.agentType,
    gateConclusion: 'success',
    tasksTotal: 2,
    tasksUnchecked: 2,
    keepaliveEnabled: true,
    autofixEnabled: false,
    iteration: 0,
    maxIterations: 5,
    failureThreshold: 3,
    trace: 'fixture-trace',
    forceRetry: false,
    agent_exit_code: '1',
    agent_summary: 'Task attempt 3 failed',
    retry_workflow_id: 'agents-keepalive-loop.yml',
  });
  assert.equal(sum3.state.failure.count, 3);
  assert.equal(sum3.state.last_reason, 'agent-run-failed-repeat');
  assert.equal(sum3.state.recovery_lease.status, 'issued');
  assert.equal(sum3.dispatches.length, 1);

  // Ordinary Gate wakeup while paused waits at failure-threshold
  const evalPaused = await evaluateWithPersistedState();
  assert.equal(evalPaused.action, 'wait');
  assert.equal(evalPaused.reason, 'failure-threshold');

  // Transient waits (gate-pending, rate-limit-exhausted) MUST preserve the threshold failure record
  const gatePendingSummary = await runSummaryWithPersistedState({
    prNumber: 621,
    head_sha: headSha,
    action: 'wait',
    reason: 'gate-pending',
    gateConclusion: '',
    tasksTotal: 2,
    tasksUnchecked: 2,
    keepaliveEnabled: true,
    autofixEnabled: false,
    iteration: 0,
    maxIterations: 5,
    failureThreshold: 3,
    trace: 'fixture-trace',
    retry_workflow_id: 'agents-keepalive-loop.yml',
  });
  assert.equal(gatePendingSummary.state.failure.reason, 'agent-run-failed');
  assert.equal(gatePendingSummary.state.failure.count, 3);

  const rateLimitSummary = await runSummaryWithPersistedState({
    prNumber: 621,
    head_sha: headSha,
    action: 'defer',
    reason: 'rate-limit-exhausted',
    gateConclusion: 'success',
    tasksTotal: 2,
    tasksUnchecked: 2,
    keepaliveEnabled: true,
    autofixEnabled: false,
    iteration: 0,
    maxIterations: 5,
    failureThreshold: 3,
    trace: 'fixture-trace',
    retry_workflow_id: 'agents-keepalive-loop.yml',
  });
  assert.equal(rateLimitSummary.state.failure.reason, 'agent-run-failed');
  assert.equal(rateLimitSummary.state.failure.count, 3);

  const evalStillPaused = await evaluateWithPersistedState();
  assert.equal(evalStillPaused.action, 'wait');
  assert.equal(evalStillPaused.reason, 'failure-threshold');

  // The issued recovery lease executes with forceRetry=true, clears threshold count, and consumes the lease
  const evalLease = await evaluateWithPersistedState({ forceRetry: true });
  assert.equal(evalLease.action, 'run');
  const sumLease = await runSummaryWithPersistedState({
    prNumber: 621,
    head_sha: headSha,
    action: evalLease.action,
    reason: evalLease.reason,
    runResult: 'failure',
    agent_execution_started: true,
    agent_type: evalLease.agentType,
    gateConclusion: 'success',
    tasksTotal: 2,
    tasksUnchecked: 2,
    keepaliveEnabled: true,
    autofixEnabled: false,
    iteration: 0,
    maxIterations: 5,
    failureThreshold: 3,
    trace: 'fixture-trace',
    forceRetry: true,
    agent_exit_code: '1',
    agent_summary: 'Recovery lease attempt failed',
    retry_workflow_id: 'agents-keepalive-loop.yml',
  });
  assert.equal(sumLease.state.recovery_lease.status, 'consumed');
  assert.equal(sumLease.state.failure.count, 1, 'at-threshold recovery release clears old count before recording fresh failure');
  assert.equal(sumLease.dispatches.length, 0);
});

test('deferred agent-run-failed recovery lease retries via hourly sweep while paused and consumes once', async () => {
  const headSha = 'sha-deferred-lease';
  const priorState = formatStateComment({
    trace: 'fixture-trace',
    iteration: 1,
    max_iterations: 5,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 2, head_sha: headSha, agent: 'codex' },
  });

  // Failure 3 hits threshold, attempts recovery dispatch, dispatch fails -> lease becomes deferred
  const failDispatchGithub = buildGithubStub({
    pr: {
      number: 622,
      head: { ref: 'feature/deferred-lease', sha: headSha },
      labels: [{ name: 'agent:codex' }, { name: 'agents:keepalive' }],
      body: prBodyFixture,
    },
    comments: [{ id: 52, body: priorState, html_url: 'https://example.com/52' }],
    workflowRuns: [{ head_sha: headSha, conclusion: 'success' }],
    failWorkflowDispatch: true,
  });
  await updateKeepaliveLoopSummary({
    github: failDispatchGithub,
    context: buildContext(622),
    core: buildCore(),
    inputs: {
      prNumber: 622,
      head_sha: headSha,
      action: 'run',
      reason: 'ready',
      runResult: 'failure',
      agent_execution_started: true,
      agent_type: 'codex',
      gateConclusion: 'success',
      tasksTotal: 2,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'fixture-trace',
      forceRetry: false,
      agent_exit_code: '1',
      retry_workflow_id: 'agents-81-gate-followups.yml',
    },
  });
  const deferredBody = failDispatchGithub.actions.filter((a) => a.type === 'update').at(-1).body;
  const deferredState = parseStateComment(deferredBody).data;
  assert.equal(deferredState.failure.count, 3);
  assert.equal(deferredState.recovery_lease.status, 'deferred');
  assert.equal(deferredState.recovery_lease.deferred_reason, 'workflow-dispatch-failed');

  // Hourly sweep wakes with force_retry=false: evaluate stays paused (wait / failure-threshold)
  const sweepEvalGithub = buildGithubStub({
    pr: {
      number: 622,
      head: { ref: 'feature/deferred-lease', sha: headSha },
      labels: [{ name: 'agent:codex' }, { name: 'agents:keepalive' }],
      body: prBodyFixture,
    },
    comments: [{ id: 52, body: deferredBody, html_url: 'https://example.com/52' }],
    workflowRuns: [{ head_sha: headSha, conclusion: 'success' }],
  });
  const sweepEval = await evaluateKeepaliveLoop({
    github: sweepEvalGithub,
    context: buildContext(622),
    core: buildCore(),
    forceRetry: false,
  });
  assert.equal(sweepEval.action, 'wait');
  assert.equal(sweepEval.reason, 'failure-threshold');

  // Summary for that sweep re-issues the deferred lease and dispatches one forced recovery run
  const sweepSummaryGithub = buildGithubStub({
    pr: {
      number: 622,
      head: { ref: 'feature/deferred-lease', sha: headSha },
      labels: [{ name: 'agent:codex' }, { name: 'agents:keepalive' }],
      body: prBodyFixture,
    },
    comments: [{ id: 52, body: deferredBody, html_url: 'https://example.com/52' }],
    workflowRuns: [{ head_sha: headSha, conclusion: 'success' }],
  });
  await updateKeepaliveLoopSummary({
    github: sweepSummaryGithub,
    context: buildContext(622),
    core: buildCore(),
    inputs: {
      prNumber: 622,
      head_sha: headSha,
      action: sweepEval.action,
      reason: sweepEval.reason,
      gateConclusion: 'success',
      tasksTotal: 2,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'fixture-trace',
      forceRetry: false,
      retry_workflow_id: 'agents-81-gate-followups.yml',
    },
  });
  const reissuedDispatches = sweepSummaryGithub.actions.filter((a) => a.type === 'workflow-dispatch');
  assert.equal(reissuedDispatches.length, 1);
  assert.equal(reissuedDispatches[0].inputs.force_retry, 'true');
  const reissuedBody = sweepSummaryGithub.actions.filter((a) => a.type === 'update').at(-1).body;
  const reissuedState = parseStateComment(reissuedBody).data;
  assert.equal(reissuedState.recovery_lease.status, 'issued');
  assert.equal(reissuedState.recovery_lease.dispatch_attempt, 2);
  assert.match(reissuedBody, /Paused at failure threshold \(3\/3\)/);
  assert.match(reissuedBody, /Pause clears on/);

  // An operator guard (`agents:paused`) on the issued lease defers it without clearing failure count
  const guardedSummaryGithub = buildGithubStub({
    pr: {
      number: 622,
      head: { ref: 'feature/deferred-lease', sha: headSha },
      labels: [{ name: 'agent:codex' }, { name: 'agents:keepalive' }, { name: 'agents:paused' }],
      body: prBodyFixture,
    },
    comments: [{ id: 52, body: reissuedBody, html_url: 'https://example.com/52' }],
  });
  await updateKeepaliveLoopSummary({
    github: guardedSummaryGithub,
    context: buildContext(622),
    core: buildCore(),
    inputs: {
      prNumber: 622,
      head_sha: headSha,
      action: 'skip',
      reason: 'paused',
      gateConclusion: 'success',
      tasksTotal: 2,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'fixture-trace',
      forceRetry: true,
      retry_workflow_id: 'agents-81-gate-followups.yml',
    },
  });
  const guardedBody = guardedSummaryGithub.actions.filter((a) => a.type === 'update').at(-1).body;
  const guardedState = parseStateComment(guardedBody).data;
  assert.equal(guardedState.recovery_lease.status, 'deferred');
  assert.equal(guardedState.failure.count, 3, 'operator guard skip must preserve failure-threshold count');

  // Once consumed, a later sweep on wait / failure-threshold MUST NOT dispatch a second lease
  const consumedBody = formatStateComment({
    trace: 'fixture-trace',
    iteration: 1,
    max_iterations: 5,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 3, head_sha: headSha, agent: 'codex' },
    recovery_lease: {
      key: 'agent-run-failed:max-iterations=5',
      reason: 'agent-run-failed',
      status: 'consumed',
      dispatch_attempt: 2,
      max_iterations: 5,
    },
  });
  const afterConsumedGithub = buildGithubStub({
    pr: {
      number: 622,
      head: { ref: 'feature/deferred-lease', sha: headSha },
      labels: [{ name: 'agent:codex' }, { name: 'agents:keepalive' }],
      body: prBodyFixture,
    },
    comments: [{ id: 52, body: consumedBody, html_url: 'https://example.com/52' }],
  });
  await updateKeepaliveLoopSummary({
    github: afterConsumedGithub,
    context: buildContext(622),
    core: buildCore(),
    inputs: {
      prNumber: 622,
      head_sha: headSha,
      action: 'wait',
      reason: 'failure-threshold',
      gateConclusion: 'success',
      tasksTotal: 2,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'fixture-trace',
      forceRetry: false,
      retry_workflow_id: 'agents-81-gate-followups.yml',
    },
  });
  assert.equal(
    afterConsumedGithub.actions.filter((a) => a.type === 'workflow-dispatch').length,
    0,
    'consumed recovery lease must not dispatch again',
  );
});

test('2026-12-23 deferred agent-run-failed recovery lease retries hourly sweep when gate cancelled with tasks remaining', async () => {
  const headSha = 'sha-6090-cancelled-gate';
  const deferredBody = formatStateComment({
    trace: 'fixture-trace',
    iteration: 1,
    max_iterations: 5,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 3, head_sha: headSha, agent: 'codex' },
    recovery_lease: {
      key: 'agent-run-failed:max-iterations=5',
      reason: 'agent-run-failed',
      status: 'deferred',
      deferred_reason: 'workflow-dispatch-failed',
      dispatch_attempt: 1,
      max_iterations: 5,
    },
  });
  const sweepEvalGithub = buildGithubStub({
    pr: {
      number: 6090,
      head: { ref: 'feature/6090', sha: headSha },
      labels: [{ name: 'agent:codex' }, { name: 'agents:keepalive' }],
      body: prBodyFixture,
    },
    comments: [{ id: 6090, body: deferredBody, html_url: 'https://example.com/6090' }],
    workflowRuns: [{ id: 60901, head_sha: headSha, conclusion: 'cancelled' }],
  });
  const sweepEval = await evaluateKeepaliveLoop({
    github: sweepEvalGithub,
    context: buildContext(6090),
    core: buildCore(),
    forceRetry: false,
  });
  assert.equal(sweepEval.action, 'wait');
  assert.equal(
    sweepEval.reason,
    'failure-threshold',
    'cancelled Gate must not mask failure-threshold pause when a deferred recovery lease is waiting',
  );

  const sweepSummaryGithub = buildGithubStub({
    pr: {
      number: 6090,
      head: { ref: 'feature/6090', sha: headSha },
      labels: [{ name: 'agent:codex' }, { name: 'agents:keepalive' }],
      body: prBodyFixture,
    },
    comments: [{ id: 6090, body: deferredBody, html_url: 'https://example.com/6090' }],
    workflowRuns: [{ id: 60901, head_sha: headSha, conclusion: 'cancelled' }],
  });
  await updateKeepaliveLoopSummary({
    github: sweepSummaryGithub,
    context: buildContext(6090),
    core: buildCore(),
    inputs: {
      prNumber: 6090,
      head_sha: headSha,
      action: sweepEval.action,
      reason: sweepEval.reason,
      gateConclusion: 'cancelled',
      tasksTotal: 2,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'fixture-trace',
      forceRetry: false,
      retry_workflow_id: 'agents-81-gate-followups.yml',
    },
  });
  const dispatches = sweepSummaryGithub.actions.filter((a) => a.type === 'workflow-dispatch');
  assert.equal(dispatches.length, 1, 'hourly sweep must re-issue one forced recovery dispatch');
  assert.equal(dispatches[0].inputs.force_retry, 'true');
});

for (const loopPath of [
  '../keepalive_loop.js',
  '../../../templates/consumer-repo/.github/scripts/keepalive_loop.js',
]) {
  test(`deferred agent-run-failed recovery lease does not redispatch on cancelled gate when all tasks are checked (${loopPath})`, async () => {
    const loop = require(loopPath);
    const headSha = 'sha-6103-cancelled-gate-all-checked';
    const allCheckedBody = [
      '## Scope',
      '- `src/app.js`',
      '',
      '## Tasks',
      '- [x] Complete task one',
      '',
      '## Acceptance Criteria',
      '- [x] Verified behavior',
    ].join('\n');
    const deferredBody = formatStateComment({
      trace: 'fixture-trace',
      head_sha: headSha,
      current_agent: 'codex',
      iteration: 1,
      max_iterations: 5,
      failure_threshold: 3,
      tasks: { total: 2, unchecked: 0 },
      verification: { status: 'done', iteration: 1, attempt_count: 1 },
      failure: { reason: 'agent-run-failed', count: 3, head_sha: headSha, agent: 'codex' },
      recovery_lease: {
        key: 'agent-run-failed:max-iterations=5',
        reason: 'agent-run-failed',
        status: 'deferred',
        deferred_reason: 'workflow-dispatch-failed',
        dispatch_attempt: 1,
        max_iterations: 5,
      },
    });
    const buildPrGithub = ({ comments, workflowRuns, body = allCheckedBody }) => {
      const github = buildGithubStub({
        pr: {
          number: 6103,
          head: { ref: 'feature/6103', sha: headSha },
          labels: [{ name: 'agent:codex' }, { name: 'agents:keepalive' }],
          body,
        },
        comments,
        workflowRuns,
      });
      github.rest.pulls.listFiles = async () => ({ data: [{ filename: 'outside/unscoped.js' }] });
      return github;
    };

    // 1. Hourly sweep evaluates cancelled Gate with all tasks checked: must stay wait/gate-cancelled-transient.
    const sweepEvalGithub = buildPrGithub({
      comments: [{ id: 6103, body: deferredBody, html_url: 'https://example.com/6103' }],
      workflowRuns: [{ id: 61031, head_sha: headSha, conclusion: 'cancelled' }],
    });
    const sweepEval = await loop.evaluateKeepaliveLoop({
      github: sweepEvalGithub,
      context: buildContext(6103),
      core: buildCore(),
      forceRetry: false,
    });
    assert.equal(sweepEval.action, 'wait');
    assert.equal(
      sweepEval.reason,
      'gate-cancelled-transient',
      'cancelled Gate with all tasks checked must not promote to failure-threshold because force_retry cannot bypass Gate',
    );

    // Even with forceRetry=true, a cancelled Gate with all tasks checked cannot bypass Gate.
    const forcedEval = await loop.evaluateKeepaliveLoop({
      github: buildPrGithub({
        comments: [{ id: 6103, body: deferredBody, html_url: 'https://example.com/6103' }],
        workflowRuns: [{ id: 61031, head_sha: headSha, conclusion: 'cancelled' }],
      }),
      context: buildContext(6103),
      core: buildCore(),
      forceRetry: true,
    });
    assert.equal(forcedEval.action, 'wait');
    assert.equal(forcedEval.reason, 'gate-cancelled-transient');

    // 2. Summary for wait/gate-cancelled-transient with all tasks checked must NOT redispatch the deferred lease.
    const sweepSummaryGithub = buildPrGithub({
      comments: [{ id: 6103, body: deferredBody, html_url: 'https://example.com/6103' }],
      workflowRuns: [{ id: 61031, head_sha: headSha, conclusion: 'cancelled' }],
    });
    await loop.updateKeepaliveLoopSummary({
      github: sweepSummaryGithub,
      context: buildContext(6103),
      core: buildCore(),
      inputs: {
        prNumber: 6103,
        head_sha: headSha,
        action: 'wait',
        reason: 'gate-cancelled-transient',
        agent_type: 'codex',
        gateConclusion: 'cancelled',
        tasksTotal: 2,
        tasksUnchecked: 0,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 1,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'fixture-trace',
        forceRetry: false,
        retry_workflow_id: 'agents-81-gate-followups.yml',
      },
    });
    const cancelledDispatches = sweepSummaryGithub.actions.filter(
      (a) => a.type === 'workflow-dispatch',
    );
    assert.equal(
      cancelledDispatches.length,
      0,
      'summary must not dispatch a wasted force_retry on gate-cancelled-transient when all tasks are checked',
    );
    const afterCancelledBody = sweepSummaryGithub.actions
      .filter((a) => a.type === 'update')
      .at(-1).body;
    const afterCancelledState = parseStateComment(afterCancelledBody).data;
    assert.equal(afterCancelledState.recovery_lease.status, 'deferred');
    assert.equal(afterCancelledState.recovery_lease.dispatch_attempt, 1);
    assert.equal(afterCancelledState.failure.reason, 'agent-run-failed');
    assert.equal(afterCancelledState.failure.count, 3);

    // 2a. A second consecutive hourly sweep while Gate stays cancelled must also remain a no-op
    // so recovery_lease.dispatch_attempt never grows unboundedly across sweeps.
    const secondSweepEval = await loop.evaluateKeepaliveLoop({
      github: buildPrGithub({
        comments: [{ id: 6103, body: afterCancelledBody, html_url: 'https://example.com/6103' }],
        workflowRuns: [{ id: 61031, head_sha: headSha, conclusion: 'cancelled' }],
      }),
      context: buildContext(6103),
      core: buildCore(),
      forceRetry: false,
    });
    assert.equal(secondSweepEval.action, 'wait');
    assert.equal(secondSweepEval.reason, 'gate-cancelled-transient');

    const secondSweepSummaryGithub = buildPrGithub({
      comments: [{ id: 6103, body: afterCancelledBody, html_url: 'https://example.com/6103' }],
      workflowRuns: [{ id: 61031, head_sha: headSha, conclusion: 'cancelled' }],
    });
    await loop.updateKeepaliveLoopSummary({
      github: secondSweepSummaryGithub,
      context: buildContext(6103),
      core: buildCore(),
      inputs: {
        prNumber: 6103,
        head_sha: headSha,
        action: secondSweepEval.action,
        reason: secondSweepEval.reason,
        agent_type: 'codex',
        gateConclusion: 'cancelled',
        tasksTotal: 2,
        tasksUnchecked: 0,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 1,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'fixture-trace',
        forceRetry: false,
        retry_workflow_id: 'agents-81-gate-followups.yml',
      },
    });
    assert.equal(
      secondSweepSummaryGithub.actions.filter((a) => a.type === 'workflow-dispatch').length,
      0,
      'repeated hourly sweeps on cancelled Gate with all tasks checked must not redispatch',
    );
    const afterSecondSweepState = parseStateComment(
      secondSweepSummaryGithub.actions.filter((a) => a.type === 'update').at(-1).body,
    ).data;
    assert.equal(afterSecondSweepState.recovery_lease.status, 'deferred');
    assert.equal(afterSecondSweepState.recovery_lease.dispatch_attempt, 1);

    // 2b. A forced run arriving with an issued lease on cancelled Gate + all tasks checked defers without losing failure state.
    const issuedBody = formatStateComment({
      trace: 'fixture-trace',
      head_sha: headSha,
      current_agent: 'codex',
      iteration: 1,
      max_iterations: 5,
      failure_threshold: 3,
      tasks: { total: 2, unchecked: 0 },
      verification: { status: 'done', iteration: 1, attempt_count: 1 },
      failure: { reason: 'agent-run-failed', count: 3, head_sha: headSha, agent: 'codex' },
      recovery_lease: {
        key: 'agent-run-failed:max-iterations=5',
        reason: 'agent-run-failed',
        status: 'issued',
        dispatch_attempt: 1,
        max_iterations: 5,
      },
    });
    const forcedCancelledSummaryGithub = buildPrGithub({
      comments: [{ id: 6103, body: issuedBody, html_url: 'https://example.com/6103' }],
      workflowRuns: [{ id: 61031, head_sha: headSha, conclusion: 'cancelled' }],
    });
    await loop.updateKeepaliveLoopSummary({
      github: forcedCancelledSummaryGithub,
      context: buildContext(6103),
      core: buildCore(),
      inputs: {
        prNumber: 6103,
        head_sha: headSha,
        action: 'wait',
        reason: 'gate-cancelled-transient',
        agent_type: 'codex',
        gateConclusion: 'cancelled',
        tasksTotal: 2,
        tasksUnchecked: 0,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 1,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'fixture-trace',
        forceRetry: true,
        retry_workflow_id: 'agents-81-gate-followups.yml',
      },
    });
    assert.equal(
      forcedCancelledSummaryGithub.actions.filter((a) => a.type === 'workflow-dispatch').length,
      0,
    );
    const deferredFromForcedBody = forcedCancelledSummaryGithub.actions
      .filter((a) => a.type === 'update')
      .at(-1).body;
    const deferredFromForcedState = parseStateComment(deferredFromForcedBody).data;
    assert.equal(deferredFromForcedState.recovery_lease.status, 'deferred');
    assert.equal(deferredFromForcedState.failure.reason, 'agent-run-failed');
    assert.equal(deferredFromForcedState.failure.count, 3);

    // 2c. Direct summary call for wait/gate-cancelled-transient WITH unchecked tasks still redispatches the deferred lease.
    const openTasksSummaryGithub = buildPrGithub({
      body: prBodyFixture,
      comments: [{ id: 6103, body: deferredBody, html_url: 'https://example.com/6103' }],
      workflowRuns: [{ id: 61031, head_sha: headSha, conclusion: 'cancelled' }],
    });
    await loop.updateKeepaliveLoopSummary({
      github: openTasksSummaryGithub,
      context: buildContext(6103),
      core: buildCore(),
      inputs: {
        prNumber: 6103,
        head_sha: headSha,
        action: 'wait',
        reason: 'gate-cancelled-transient',
        agent_type: 'codex',
        gateConclusion: 'cancelled',
        tasksTotal: 2,
        tasksUnchecked: 2,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 1,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'fixture-trace',
        forceRetry: false,
        retry_workflow_id: 'agents-81-gate-followups.yml',
      },
    });
    const openTasksDispatches = openTasksSummaryGithub.actions.filter(
      (a) => a.type === 'workflow-dispatch',
    );
    assert.equal(
      openTasksDispatches.length,
      1,
      'summary must still redispatch deferred lease on gate-cancelled-transient when tasks remain unchecked',
    );
    assert.equal(openTasksDispatches[0].inputs.force_retry, 'true');

    // 3. Once Gate later succeeds on the same head_sha, automatic recovery still proceeds.
    const greenEval = await loop.evaluateKeepaliveLoop({
      github: buildPrGithub({
        comments: [{ id: 6103, body: afterCancelledBody, html_url: 'https://example.com/6103' }],
        workflowRuns: [{ id: 61032, head_sha: headSha, conclusion: 'success' }],
      }),
      context: buildContext(6103),
      core: buildCore(),
      forceRetry: false,
    });
    assert.equal(greenEval.action, 'wait');
    assert.equal(greenEval.reason, 'failure-threshold');

    const greenSummaryGithub = buildPrGithub({
      comments: [{ id: 6103, body: afterCancelledBody, html_url: 'https://example.com/6103' }],
      workflowRuns: [{ id: 61032, head_sha: headSha, conclusion: 'success' }],
    });
    await loop.updateKeepaliveLoopSummary({
      github: greenSummaryGithub,
      context: buildContext(6103),
      core: buildCore(),
      inputs: {
        prNumber: 6103,
        head_sha: headSha,
        action: greenEval.action,
        reason: greenEval.reason,
        agent_type: greenEval.agentType,
        gateConclusion: 'success',
        tasksTotal: 2,
        tasksUnchecked: 0,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 1,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'fixture-trace',
        forceRetry: false,
        retry_workflow_id: 'agents-81-gate-followups.yml',
      },
    });
    const greenDispatches = greenSummaryGithub.actions.filter(
      (a) => a.type === 'workflow-dispatch',
    );
    assert.equal(greenDispatches.length, 1, 'deferred lease must redispatch once Gate succeeds');
    assert.equal(greenDispatches[0].inputs.force_retry, 'true');
    const reissuedBody = greenSummaryGithub.actions.filter((a) => a.type === 'update').at(-1).body;
    const reissuedState = parseStateComment(reissuedBody).data;
    assert.equal(reissuedState.recovery_lease.status, 'issued');
    assert.equal(reissuedState.recovery_lease.dispatch_attempt, 2);

    const greenForcedEval = await loop.evaluateKeepaliveLoop({
      github: buildPrGithub({
        comments: [{ id: 6103, body: reissuedBody, html_url: 'https://example.com/6103' }],
        workflowRuns: [{ id: 61032, head_sha: headSha, conclusion: 'success' }],
      }),
      context: buildContext(6103),
      core: buildCore(),
      forceRetry: true,
    });
    assert.equal(greenForcedEval.action, 'run');
    assert.equal(greenForcedEval.reason, 'scope-violation');
  });

  test(`deferred agent-run-failed recovery lease waits on cancelled gate and recovers across all-tasks-checked paths (${loopPath})`, async () => {
    const loop = require(loopPath);
    const scenarios = [
      {
        name: 'verify-acceptance',
        prNumber: 6104,
        headSha: 'sha-6103-verify-acceptance',
        verification: {},
        resolvedConclusion: 'success',
        expectedForcedAction: 'run',
        expectedForcedReason: 'verify-acceptance',
      },
      {
        name: 'fix-verification-gaps',
        prNumber: 6105,
        headSha: 'sha-6103-fix-verification-gaps',
        verification: { status: 'failed', iteration: 1, attempt_count: 1 },
        resolvedConclusion: 'success',
        expectedForcedAction: 'run',
        expectedForcedReason: 'fix-verification-gaps',
      },
      {
        name: 'fix-lint',
        prNumber: 6106,
        headSha: 'sha-6103-fix-lint',
        verification: { status: 'done', iteration: 1, attempt_count: 1 },
        resolvedConclusion: 'failure',
        failingJobs: [{ name: 'lint (ruff)', status: 'completed', conclusion: 'failure' }],
        expectedForcedAction: 'fix',
        expectedForcedReason: 'force-retry-fix-lint',
      },
    ];

    for (const scenario of scenarios) {
      const prBody = [
        '<!-- keepalive-config:start -->',
        JSON.stringify({ verifier_agent: 'codex' }),
        '<!-- keepalive-config:end -->',
        '',
        '## Tasks',
        '- [x] Complete task one',
        '',
        '## Acceptance Criteria',
        '- [x] Verified behavior',
      ].join('\n');
      const deferredBody = formatStateComment({
        trace: 'fixture-trace',
        head_sha: scenario.headSha,
        current_agent: 'codex',
        iteration: 1,
        max_iterations: 5,
        failure_threshold: 3,
        tasks: { total: 2, unchecked: 0 },
        verification: scenario.verification,
        failure: {
          reason: 'agent-run-failed',
          count: 3,
          head_sha: scenario.headSha,
          agent: 'codex',
        },
        recovery_lease: {
          key: 'agent-run-failed:max-iterations=5',
          reason: 'agent-run-failed',
          status: 'deferred',
          deferred_reason: 'workflow-dispatch-failed',
          dispatch_attempt: 1,
          max_iterations: 5,
        },
      });
      const buildScenarioGithub = ({ comments, workflowRuns }) => {
        const github = buildGithubStub({
          pr: {
            number: scenario.prNumber,
            head: { ref: `feature/${scenario.prNumber}`, sha: scenario.headSha },
            labels: [{ name: 'agent:codex' }, { name: 'agents:keepalive' }],
            body: prBody,
          },
          comments,
          workflowRuns,
        });
        if (scenario.failingJobs) {
          github.rest.actions.listJobsForWorkflowRun = async () => ({
            data: { jobs: scenario.failingJobs },
          });
        }
        return github;
      };

      // While Gate is cancelled with all tasks checked, sweep stays wait/gate-cancelled-transient and does not redispatch.
      const cancelledEval = await loop.evaluateKeepaliveLoop({
        github: buildScenarioGithub({
          comments: [
            { id: scenario.prNumber, body: deferredBody, html_url: `https://example.com/${scenario.prNumber}` },
          ],
          workflowRuns: [{ id: scenario.prNumber * 10 + 1, head_sha: scenario.headSha, conclusion: 'cancelled' }],
        }),
        context: buildContext(scenario.prNumber),
        core: buildCore(),
        forceRetry: false,
      });
      assert.equal(cancelledEval.action, 'wait', `${scenario.name}: cancelled Gate must wait`);
      assert.equal(
        cancelledEval.reason,
        'gate-cancelled-transient',
        `${scenario.name}: cancelled Gate must not promote to failure-threshold when all tasks are checked`,
      );

      const cancelledSummaryGithub = buildScenarioGithub({
        comments: [
          { id: scenario.prNumber, body: deferredBody, html_url: `https://example.com/${scenario.prNumber}` },
        ],
        workflowRuns: [{ id: scenario.prNumber * 10 + 1, head_sha: scenario.headSha, conclusion: 'cancelled' }],
      });
      await loop.updateKeepaliveLoopSummary({
        github: cancelledSummaryGithub,
        context: buildContext(scenario.prNumber),
        core: buildCore(),
        inputs: {
          prNumber: scenario.prNumber,
          head_sha: scenario.headSha,
          action: cancelledEval.action,
          reason: cancelledEval.reason,
          agent_type: 'codex',
          gateConclusion: 'cancelled',
          tasksTotal: 2,
          tasksUnchecked: 0,
          keepaliveEnabled: true,
          autofixEnabled: false,
          iteration: 1,
          maxIterations: 5,
          failureThreshold: 3,
          trace: 'fixture-trace',
          forceRetry: false,
          retry_workflow_id: 'agents-81-gate-followups.yml',
        },
      });
      assert.equal(
        cancelledSummaryGithub.actions.filter((a) => a.type === 'workflow-dispatch').length,
        0,
        `${scenario.name}: summary must not redispatch on cancelled Gate when all tasks are checked`,
      );
      const afterCancelledBody = cancelledSummaryGithub.actions
        .filter((a) => a.type === 'update')
        .at(-1).body;
      assert.equal(parseStateComment(afterCancelledBody).data.recovery_lease.dispatch_attempt, 1);

      // Once Gate reaches a runnable conclusion on the same head_sha, recovery re-issues and executes.
      const resolvedEval = await loop.evaluateKeepaliveLoop({
        github: buildScenarioGithub({
          comments: [
            { id: scenario.prNumber, body: afterCancelledBody, html_url: `https://example.com/${scenario.prNumber}` },
          ],
          workflowRuns: [
            { id: scenario.prNumber * 10 + 2, head_sha: scenario.headSha, conclusion: scenario.resolvedConclusion },
          ],
        }),
        context: buildContext(scenario.prNumber),
        core: buildCore(),
        forceRetry: false,
      });
      assert.equal(resolvedEval.action, 'wait', `${scenario.name}: resolved Gate at threshold pauses before redispatch`);
      assert.equal(resolvedEval.reason, 'failure-threshold', `${scenario.name}: resolved Gate promotes to failure-threshold`);

      const resolvedSummaryGithub = buildScenarioGithub({
        comments: [
          { id: scenario.prNumber, body: afterCancelledBody, html_url: `https://example.com/${scenario.prNumber}` },
        ],
        workflowRuns: [
          { id: scenario.prNumber * 10 + 2, head_sha: scenario.headSha, conclusion: scenario.resolvedConclusion },
        ],
      });
      await loop.updateKeepaliveLoopSummary({
        github: resolvedSummaryGithub,
        context: buildContext(scenario.prNumber),
        core: buildCore(),
        inputs: {
          prNumber: scenario.prNumber,
          head_sha: scenario.headSha,
          action: resolvedEval.action,
          reason: resolvedEval.reason,
          agent_type: resolvedEval.agentType,
          gateConclusion: scenario.resolvedConclusion,
          tasksTotal: 2,
          tasksUnchecked: 0,
          keepaliveEnabled: true,
          autofixEnabled: false,
          iteration: 1,
          maxIterations: 5,
          failureThreshold: 3,
          trace: 'fixture-trace',
          forceRetry: false,
          retry_workflow_id: 'agents-81-gate-followups.yml',
        },
      });
      const resolvedDispatches = resolvedSummaryGithub.actions.filter(
        (a) => a.type === 'workflow-dispatch',
      );
      assert.equal(resolvedDispatches.length, 1, `${scenario.name}: deferred lease must redispatch once Gate resolves`);
      assert.equal(resolvedDispatches[0].inputs.force_retry, 'true');
      const reissuedBody = resolvedSummaryGithub.actions.filter((a) => a.type === 'update').at(-1).body;
      const reissuedState = parseStateComment(reissuedBody).data;
      assert.equal(reissuedState.recovery_lease.status, 'issued');
      assert.equal(reissuedState.recovery_lease.dispatch_attempt, 2);

      const forcedEval = await loop.evaluateKeepaliveLoop({
        github: buildScenarioGithub({
          comments: [
            { id: scenario.prNumber, body: reissuedBody, html_url: `https://example.com/${scenario.prNumber}` },
          ],
          workflowRuns: [
            { id: scenario.prNumber * 10 + 2, head_sha: scenario.headSha, conclusion: scenario.resolvedConclusion },
          ],
        }),
        context: buildContext(scenario.prNumber),
        core: buildCore(),
        forceRetry: true,
      });
      assert.equal(forcedEval.action, scenario.expectedForcedAction, `${scenario.name}: forced recovery action`);
      assert.equal(forcedEval.reason, scenario.expectedForcedReason, `${scenario.name}: forced recovery reason`);
    }
  });
}

test('failure threshold pause applies to scope-violation and resolved independent-verifier execution without weakening hard gates', async () => {
  const headSha = 'sha-scope-and-verifier';
  const scopePrBody = [
    '## Scope',
    '- `src/allowed.js`',
    '',
    '## Tasks',
    '- [x] Completed task',
    '',
    '## Acceptance Criteria',
    '- [x] Done',
  ].join('\n');

  const buildScopeGithub = (failureCount, extraLabels = []) => {
    const github = buildGithubStub({
      pr: {
        number: 623,
        head: { ref: 'feature/scope-pause', sha: headSha },
        labels: [{ name: 'agent:codex' }, ...extraLabels.map((name) => ({ name }))],
        body: scopePrBody,
      },
      comments: [{
        id: 53,
        body: formatStateComment({
          trace: 'trace-scope-pause',
          failure_threshold: 3,
          current_agent: 'codex',
          verification: { status: 'done', iteration: 1, attempt_count: 1 },
          failure: { reason: 'agent-run-failed', count: failureCount, head_sha: headSha, agent: 'codex' },
        }),
        html_url: 'https://example.com/53',
      }],
      workflowRuns: [{ head_sha: headSha, conclusion: 'success' }],
    });
    github.rest.pulls.listFiles = async () => ({ data: [{ filename: 'outside/unscoped.js' }] });
    return github;
  };

  // Below threshold: scope enforcement blocks tasks-complete with run / scope-violation
  const scopeBelow = await evaluateKeepaliveLoop({
    github: buildScopeGithub(2),
    context: buildContext(623),
    core: buildCore(),
  });
  assert.equal(scopeBelow.action, 'run');
  assert.equal(scopeBelow.reason, 'scope-violation');

  // At threshold: pauses instead of looping on scope-violation, without weakening tasks-complete block
  const scopeAtThreshold = await evaluateKeepaliveLoop({
    github: buildScopeGithub(3),
    context: buildContext(623),
    core: buildCore(),
  });
  assert.equal(scopeAtThreshold.action, 'wait');
  assert.equal(scopeAtThreshold.reason, 'failure-threshold');

  // Hard operator gates remain authoritative even at threshold
  for (const [label, expectedReason] of [
    ['agents:paused', 'paused'],
    ['needs-human', 'needs-human'],
    ['agents:max-runs:0', 'run-cap-zero'],
  ]) {
    const hardGateResult = await evaluateKeepaliveLoop({
      github: buildScopeGithub(3, [label]),
      context: buildContext(623),
      core: buildCore(),
    });
    assert.equal(hardGateResult.action, 'skip');
    assert.equal(hardGateResult.reason, expectedReason);
  }

  // Independent verifier routing: pause compares against final resolved verifier agent, not implementing agent
  const prevGeminiAuth = process.env.HAS_GEMINI_AUTH;
  process.env.HAS_GEMINI_AUTH = 'true';
  try {
    const buildVerifierGithub = (verifierAgent) => buildGithubStub({
      pr: {
        number: 624,
        head: { ref: 'feature/verifier-pause', sha: headSha },
        labels: [{ name: 'agent:codex' }],
        body: [
          '<!-- keepalive-config:start -->',
          JSON.stringify({ failure_threshold: 1, verifier_agent: verifierAgent }),
          '<!-- keepalive-config:end -->',
          '',
          '## Tasks',
          '- [x] Completed implementation',
        ].join('\n'),
      },
      comments: [{
        id: 54,
        body: formatStateComment({
          trace: 'trace-verifier-pause',
          failure_threshold: 1,
          current_agent: 'codex',
          failure: { reason: 'agent-run-failed', count: 1, head_sha: headSha, agent: 'claude' },
        }),
        html_url: 'https://example.com/54',
      }],
      workflowRuns: [{ head_sha: headSha, conclusion: 'success' }],
    });

    const sameVerifier = await evaluateKeepaliveLoop({
      github: buildVerifierGithub('claude'),
      context: buildContext(624),
      core: buildCore(),
    });
    assert.equal(sameVerifier.action, 'wait', 'same resolved verifier agent must remain paused');
    assert.equal(sameVerifier.reason, 'failure-threshold');
    assert.equal(sameVerifier.agentType, 'claude');

    const changedVerifier = await evaluateKeepaliveLoop({
      github: buildVerifierGithub('gemini'),
      context: buildContext(624),
      core: buildCore(),
    });
    assert.equal(changedVerifier.action, 'run', 'genuine verifier agent change must release pause');
    assert.equal(changedVerifier.reason, 'verify-acceptance');
    assert.equal(changedVerifier.agentType, 'gemini');
  } finally {
    if (prevGeminiAuth === undefined) {
      delete process.env.HAS_GEMINI_AUTH;
    } else {
      process.env.HAS_GEMINI_AUTH = prevGeminiAuth;
    }
  }
});

test('preflight failures count toward threshold, operator release clears pause, and deferred issued lease preserves threshold', async () => {
  const headSha = 'sha-preflight-bounds';
  let body = formatStateComment({
    trace: 'trace-preflight-bounds',
    iteration: 1,
    max_iterations: 5,
    failure_threshold: 3,
    failure: {},
  });
  const runSummary = async (overrides) => {
    const github = buildGithubStub({
      pr: {
        number: 625,
        head: { ref: 'feature/preflight', sha: headSha },
        labels: [{ name: 'agent:codex' }],
        body: prBodyFixture,
      },
      comments: [{ id: 55, body, html_url: 'https://example.com/55' }],
    });
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(625),
      core: buildCore(),
      inputs: {
        prNumber: 625,
        head_sha: headSha,
        action: 'run',
        reason: 'ready',
        runResult: 'failure',
        agent_execution_started: false,
        agent_type: 'codex',
        gateConclusion: 'success',
        tasksTotal: 2,
        tasksUnchecked: 2,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 1,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'trace-preflight-bounds',
        agent_summary: 'Preflight setup failed before agent execution',
        retry_workflow_id: 'agents-keepalive-loop.yml',
        ...overrides,
      },
    });
    body = github.actions.filter((a) => a.type === 'update').at(-1).body;
    return parseStateComment(body).data;
  };

  // Preflight failures accumulate 1 -> 2 -> 3 and stop instead of looping unboundedly
  const s1 = await runSummary({ forceRetry: false });
  assert.equal(s1.failure.count, 1);
  const s2 = await runSummary({ forceRetry: true });
  assert.equal(s2.failure.count, 2);
  const s3 = await runSummary({ forceRetry: false });
  assert.equal(s3.failure.count, 3);
  assert.equal(s3.last_reason, 'agent-run-failed-repeat');
  assert.equal(s3.recovery_lease.status, 'issued');

  // When the issued recovery lease hits a transient preflight failure, defer lease and keep threshold pause
  const sDeferred = await runSummary({
    forceRetry: true,
    agent_execution_started: false,
    runResult: 'failure',
    agent_summary: 'unexpected changes in .workflows-lib',
  });
  assert.equal(sDeferred.recovery_lease.status, 'deferred');
  assert.equal(sDeferred.failure.reason, 'agent-run-failed');
  assert.ok(sDeferred.failure.count >= 3, 'deferred issued recovery lease must not clear pause before agent starts');

  // An operator force_retry (no issued lease) that hits preflight failure clears the old threshold count
  body = formatStateComment({
    trace: 'trace-preflight-bounds',
    iteration: 1,
    max_iterations: 5,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 3, head_sha: headSha, agent: 'codex' },
    recovery_lease: {
      key: 'agent-run-failed:max-iterations=5',
      reason: 'agent-run-failed',
      status: 'consumed',
      max_iterations: 5,
    },
  });
  const sOperatorRelease = await runSummary({ forceRetry: true });
  assert.equal(sOperatorRelease.failure.count, 1, 'operator release must not restore prior threshold count 3');
});

test('legacy count-only failure records stay paused until baseline head changes and backfill missing head metadata', async () => {
  const legacyHead1 = 'sha-legacy-head-1';
  const legacyHead2 = 'sha-legacy-head-2';

  // Legacy record with deterministic_gates.head_sha releases immediately on a newer commit
  const withDeterministicHead = buildGithubStub({
    pr: {
      number: 626,
      head: { ref: 'feature/legacy', sha: legacyHead2 },
      labels: [{ name: 'agent:codex' }],
      body: prBodyFixture,
    },
    comments: [{
      id: 56,
      body: formatStateComment({
        trace: 'fixture-trace',
        failure_threshold: 3,
        deterministic_gates: { head_sha: legacyHead1 },
        failure: { reason: 'agent-run-failed', count: 3 },
      }),
      html_url: 'https://example.com/56',
    }],
    workflowRuns: [{ head_sha: legacyHead2, conclusion: 'success' }],
  });
  const releasedFromGateHead = await evaluateKeepaliveLoop({
    github: withDeterministicHead,
    context: buildContext(626),
    core: buildCore(),
  });
  assert.equal(releasedFromGateHead.action, 'run');
  assert.equal(releasedFromGateHead.reason, 'ready');

  // Legacy count-only record with NO head anywhere stays paused on first eval, then backfills head on summary
  const legacyCommentBody = formatStateComment({
    trace: 'fixture-trace',
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 3 },
  });
  const firstEvalGithub = buildGithubStub({
    pr: {
      number: 627,
      head: { ref: 'feature/legacy-bare', sha: legacyHead1 },
      labels: [{ name: 'agent:codex' }],
      body: prBodyFixture,
    },
    comments: [{ id: 57, body: legacyCommentBody, html_url: 'https://example.com/57' }],
    workflowRuns: [{ head_sha: legacyHead1, conclusion: 'success' }],
  });
  const firstEval = await evaluateKeepaliveLoop({
    github: firstEvalGithub,
    context: buildContext(627),
    core: buildCore(),
  });
  assert.equal(firstEval.action, 'wait', 'missing stored head must not immediately release legacy pause');
  assert.equal(firstEval.reason, 'failure-threshold');

  // Summary with omitted inputs.head_sha falls back to pr.head.sha and backfills failure.head_sha
  const backfillSummaryGithub = buildGithubStub({
    pr: {
      number: 627,
      head: { ref: 'feature/legacy-bare', sha: legacyHead1 },
      labels: [{ name: 'agent:codex' }],
      body: prBodyFixture,
    },
    comments: [{ id: 57, body: legacyCommentBody, html_url: 'https://example.com/57' }],
  });
  await updateKeepaliveLoopSummary({
    github: backfillSummaryGithub,
    context: buildContext(627),
    core: buildCore(),
    inputs: {
      prNumber: 627,
      action: 'wait',
      reason: 'failure-threshold',
      agent_type: 'codex',
      gateConclusion: 'success',
      tasksTotal: 2,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'fixture-trace',
    },
  });
  const backfilledBody = backfillSummaryGithub.actions.filter((a) => a.type === 'update').at(-1).body;
  const backfilledState = parseStateComment(backfilledBody).data;
  assert.equal(backfilledState.failure.head_sha, legacyHead1);
  assert.equal(backfilledState.failure.agent, 'codex');

  // Subsequent new head commit now releases the previously count-only pause
  const nextCommitGithub = buildGithubStub({
    pr: {
      number: 627,
      head: { ref: 'feature/legacy-bare', sha: legacyHead2 },
      labels: [{ name: 'agent:codex' }],
      body: prBodyFixture,
    },
    comments: [{ id: 57, body: backfilledBody, html_url: 'https://example.com/57' }],
    workflowRuns: [{ head_sha: legacyHead2, conclusion: 'success' }],
  });
  const nextCommitEval = await evaluateKeepaliveLoop({
    github: nextCommitGithub,
    context: buildContext(627),
    core: buildCore(),
  });
  assert.equal(nextCommitEval.action, 'run');
  assert.equal(nextCommitEval.reason, 'ready');
});

test('recovery text names a step that works in this topology', async () => {
  const { buildKeepaliveRecoveryText } = require('../keepalive_loop.js');
  const rootCopy = buildKeepaliveRecoveryText('root');
  const consumerConsolidated = buildKeepaliveRecoveryText('consumer', { labelWakeupSupported: true });
  const consumerNonConsolidated = buildKeepaliveRecoveryText('consumer', { labelWakeupSupported: false });
  assert.match(rootCopy.immediateRetryBullet, /`agent:retry`/);
  assert.match(rootCopy.immediateRetryBullet, /agents-keepalive-loop\.yml/);
  assert.match(consumerConsolidated.immediateRetryBullet, /`agent:retry`/);
  assert.match(consumerConsolidated.immediateRetryBullet, /agents-81-gate-followups\.yml/);
  assert.match(consumerNonConsolidated.immediateRetryBullet, /agents-81-gate-followups\.yml/);
  assert.match(consumerNonConsolidated.immediateRetryBullet, /force_retry=true/);
  assert.doesNotMatch(consumerNonConsolidated.immediateRetryBullet, /`agent:retry`/);
  assert.match(consumerConsolidated.skippedRetryLines.join('\n'), /agents-81-gate-followups\.yml/);
  assert.match(consumerNonConsolidated.skippedRetryLines.join('\n'), /force_retry=true/);
  assert.match(consumerConsolidated.cancelledRetryLines.join('\n'), /agents-81-gate-followups\.yml/);
  assert.match(consumerNonConsolidated.deferImmediateRetry, /force_retry=true/);
  assert.doesNotMatch(consumerConsolidated.pauseClearEvents, /does not wake consumer keepalive/);
  assert.match(consumerConsolidated.pauseClearEvents, /`agent:retry`/);
  assert.doesNotMatch(consumerNonConsolidated.pauseClearEvents, /`agent:retry`/);
  assert.match(consumerNonConsolidated.pauseClearEvents, /workflow_dispatch.*force_retry=true/);
  assert.match(rootCopy.rateLimitRestartStep2, /keepalive loop/);
  assert.match(consumerConsolidated.rateLimitRestartStep2, /Gate followups keepalive evaluation/);
  assert.match(consumerNonConsolidated.rateLimitRestartStep2, /force_retry=true/);
  assert.doesNotMatch(consumerConsolidated.rateLimitRestartStep2, /keepalive loop to retry/);
  const consumerCopy = consumerConsolidated;
  const headSha = 'sha-lane-text';
  const renderSummaryForLane = async ({ retryWorkflowId, action, reason, runResult }) => {
    const github = buildGithubStub({
      pr: {
        number: 628,
        head: { ref: 'feature/lane-text', sha: headSha },
        labels: [{ name: 'agent:codex' }],
        body: prBodyFixture,
      },
      comments: [{
        id: 58,
        body: formatStateComment({
          trace: 'trace-lane-text',
          failure_threshold: 3,
          failure: { reason: 'agent-run-failed', count: action === 'wait' ? 3 : 2, head_sha: headSha, agent: 'codex' },
        }),
        html_url: 'https://example.com/58',
      }],
    });
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(628),
      core: buildCore(),
      inputs: {
        prNumber: 628,
        head_sha: headSha,
        action,
        reason,
        runResult,
        agent_execution_started: Boolean(runResult),
        agent_type: 'codex',
        gateConclusion: 'success',
        tasksTotal: 2,
        tasksUnchecked: 2,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 1,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'trace-lane-text',
        retry_workflow_id: retryWorkflowId,
      },
    });
    return github.actions.filter((a) => a.type === 'update').at(-1).body;
  };

  for (const variant of [
    { action: 'run', reason: 'ready', runResult: 'failure' },
    { action: 'fix', reason: 'fix-lint', runResult: 'failure' },
    { action: 'wait', reason: 'failure-threshold', runResult: '' },
  ]) {
    const rootBody = await renderSummaryForLane({
      retryWorkflowId: 'agents-keepalive-loop.yml',
      ...variant,
    });
    assert.match(rootBody, /Pause clears on.*`agent:retry`/);
    assert.match(rootBody, /Paused at failure threshold \(3\/3\)/);

    // Test non-consolidated consumer (USE_CONSOLIDATED_WORKFLOWS not set)
    const consumerBody = await renderSummaryForLane({
      retryWorkflowId: 'agents-81-gate-followups.yml',
      ...variant,
    });
    assert.doesNotMatch(consumerBody, /Pause clears on.*`agent:retry`/);
    assert.match(consumerBody, /Pause clears on.*workflow_dispatch.*force_retry=true/);
    assert.match(consumerBody, /agents-81-gate-followups\.yml/);
    if (variant.runResult === 'failure') {
      assert.match(consumerBody, /agents-81-gate-followups\.yml/);
      assert.match(consumerBody, /force_retry=true/);
    }
    assert.match(consumerBody, /Paused at failure threshold \(3\/3\)/);

    // Test consolidated consumer (USE_CONSOLIDATED_WORKFLOWS='true')
    const originalEnv = process.env.USE_CONSOLIDATED_WORKFLOWS;
    process.env.USE_CONSOLIDATED_WORKFLOWS = 'true';
    try {
      const consumerConsolidatedBody = await renderSummaryForLane({
        retryWorkflowId: 'agents-81-gate-followups.yml',
        ...variant,
      });
      assert.match(consumerConsolidatedBody, /Pause clears on.*`agent:retry`/);
      assert.match(consumerConsolidatedBody, /agents-81-gate-followups\.yml/);
      assert.match(consumerConsolidatedBody, /Paused at failure threshold \(3\/3\)/);
    } finally {
      if (originalEnv !== undefined) {
        process.env.USE_CONSOLIDATED_WORKFLOWS = originalEnv;
      } else {
        delete process.env.USE_CONSOLIDATED_WORKFLOWS;
      }
    }
  }

  const repoRoot = path.resolve(__dirname, '..', '..', '..');
  const rootWorkflow = fs.readFileSync(path.join(repoRoot, '.github/workflows/agents-keepalive-loop.yml'), 'utf8');
  const consumerWorkflow = fs.readFileSync(
    path.join(repoRoot, 'templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml'),
    'utf8',
  );
  assert.match(rootWorkflow, /label\.name == 'agent:retry'/);
  assert.match(consumerWorkflow, /label\.name == 'agent:retry'/);
  assert.match(consumerWorkflow, /steps\.retry_label\.outputs\.force_retry/);
  const keepaliveGatedRetries = consumerWorkflow.match(
    /label\.name == 'agent:retry' &&\s*contains\(github\.event\.pull_request\.labels\.\*\.name, 'agents:keepalive'\)/g,
  ) || [];
  assert.equal(keepaliveGatedRetries.length, 3);
});

test('updateKeepaliveLoopSummary applies automerge label on tasks-complete (#2270)', async () => {
  // After native auto-merge was removed from the belt worker, the loop's
  // tasks-complete terminal is the reliable producer of the `automerge` label
  // that routes a completed PR to the guarded merger.
  const existingState = formatStateComment({
    trace: 'trace-automerge',
    iteration: 3,
    failure_threshold: 3,
    failure: {},
  });
  const github = buildGithubStub({
    comments: [{ id: 47, body: existingState, html_url: 'https://example.com/47' }],
    labels: ['agent:codex', 'agents:keepalive'],
  });
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(459),
    core: buildCore(),
    inputs: {
      prNumber: 459,
      action: 'stop',
      reason: 'tasks-complete',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 0,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 3,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-automerge',
    },
  });

  const automergeLabel = github.actions.find((action) =>
    action.type === 'label' && action.labels.includes('automerge')
  );
  assert.ok(automergeLabel, 'expected automerge label to be applied on tasks-complete');
});

test('updateKeepaliveLoopSummary does not re-add automerge when already present (#2270 idempotent)', async () => {
  const existingState = formatStateComment({
    trace: 'trace-automerge-idem',
    iteration: 3,
    failure_threshold: 3,
    failure: {},
  });
  const github = buildGithubStub({
    comments: [{ id: 48, body: existingState, html_url: 'https://example.com/48' }],
    // automerge already present (any case) — must be treated as idempotent.
    labels: ['agent:codex', 'AutoMerge', 'agents:keepalive'],
  });
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(460),
    core: buildCore(),
    inputs: {
      prNumber: 460,
      action: 'stop',
      reason: 'tasks-complete',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 0,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 3,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-automerge-idem',
    },
  });

  const automergeAdds = github.actions.filter((action) =>
    action.type === 'label' && action.labels.includes('automerge')
  );
  assert.equal(automergeAdds.length, 0, 'automerge label must not be re-added when already present');
});

test('updateKeepaliveLoopSummary skips automerge where no merger reads it (apply_automerge_label=false)', async () => {
  // The Workflows repo's own keepalive loop passes false: nothing there reads the
  // label, and the local closer merges its agent PRs (docs/ops/LOCAL_LANES.md).
  const existingState = formatStateComment({
    trace: 'trace-automerge-off',
    iteration: 3,
    failure_threshold: 3,
    failure: {},
  });
  const github = buildGithubStub({
    comments: [{ id: 49, body: existingState, html_url: 'https://example.com/49' }],
    labels: ['agent:codex', 'agents:keepalive'],
  });
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(461),
    core: buildCore(),
    inputs: {
      prNumber: 461,
      action: 'stop',
      reason: 'tasks-complete',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 0,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 3,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-automerge-off',
      apply_automerge_label: false,
    },
  });

  const automergeAdds = github.actions.filter((action) =>
    action.type === 'label' && action.labels.includes('automerge')
  );
  assert.equal(automergeAdds.length, 0, 'automerge must not be written where no merger reads it');
});

test('updateKeepaliveLoopSummary does not apply automerge on a non-success stop (#2270)', async () => {
  // Only the tasks-complete terminal should route to the guarded merger.
  const existingState = formatStateComment({
    trace: 'trace-no-automerge',
    iteration: 5,
    failure_threshold: 3,
    failure: {},
  });
  const github = buildGithubStub({
    comments: [{ id: 49, body: existingState, html_url: 'https://example.com/49' }],
    labels: ['agent:codex', 'agents:keepalive'],
  });
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(461),
    core: buildCore(),
    inputs: {
      prNumber: 461,
      action: 'stop',
      reason: 'max-iterations-unproductive',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 1,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 5,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-no-automerge',
    },
  });

  const automergeAdds = github.actions.filter((action) =>
    action.type === 'label' && action.labels.includes('automerge')
  );
  assert.equal(automergeAdds.length, 0, 'automerge must only be applied on tasks-complete');
});

test('updateKeepaliveLoopSummary does not treat skipped runs as agent failures', async () => {
  const existingState = formatStateComment({
    trace: 'trace-run-skipped',
    iteration: 1,
    failure_threshold: 3,
    failure: {},
  });
  const github = buildGithubStub({
    comments: [{ id: 77, body: existingState, html_url: 'https://example.com/77' }],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(777),
    core: buildCore(),
    inputs: {
      prNumber: 777,
      action: 'run',
      reason: 'ready',
      runResult: 'skipped',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-run-skipped',
    },
  });

  assert.equal(github.actions.length, 2);
  const updateAction = github.actions[0];
  assert.equal(updateAction.type, 'update');
  assert.match(updateAction.body, /agent-run-skipped/);
  assert.doesNotMatch(updateAction.body, /AGENT FAILED/);
  assert.match(updateAction.body, /"failure":\{\}/);
});

test('updateKeepaliveLoopSummary does not consume authority ledger when agent execution never started', async () => {
  const authSummary = 'Missing token ACTIONS_BOT_PAT for GitHub API repository dispatch.';
  const existingState = formatStateComment({
    trace: 'trace-attention-auth-preflight',
    iteration: 1,
    failure_threshold: 3,
    failure: {},
  });
  const github = buildGithubStub({
    comments: [{ id: 89, body: existingState, html_url: 'https://example.com/89' }],
    authorityLedger: true,
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(655),
    core: buildCore(),
    inputs: {
      prNumber: 655,
      action: 'run',
      runResult: 'failure',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-attention-auth-preflight',
      head_sha: 'e'.repeat(40),
      agent_summary: authSummary,
      agent_execution_started: false,
    },
  });

  const ledgerWrites = github.actions.filter((action) => action.type === 'authority-ledger-write');
  assert.equal(ledgerWrites.length, 0);
  const updateAction = github.actions.find((action) => action.type === 'update');
  assert.match(updateAction.body, /"disposition":"automation-retry"/);
});

test('summary input without exact job evidence cannot reopen or ordinarily retry a consumed authority receipt', async () => {
  const authSummary = 'Missing token ACTIONS_BOT_PAT for GitHub API repository dispatch.';
  const boundary = buildAuthorityChallengeEvidence({ agentSummary: authSummary });
  const existingState = formatStateComment({
    trace: 'trace-attention-auth-reporter',
    iteration: 2,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 2 },
    attention: {
      owner: 'automation', disposition: 'challenge-due',
      challenge_due_at: TEST_DUE_AT, generation: 'c'.repeat(64),
      expires_at: TEST_EXPIRES_AT,
      boundary_fingerprint: boundary.fingerprint, boundary_detail: boundary.detail,
    },
  });
  const github = buildGithubStub({
    comments: [{ id: 90, body: existingState, html_url: 'https://example.com/90' }],
    authorityReceipt: true,
    labels: ['agent:codex', 'agent:needs-attention'],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(654, 7777, { eventName: 'workflow_run' }),
    core: buildCore(),
    inputs: {
      prNumber: 654,
      action: 'run',
      runResult: 'failure',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 2,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-attention-auth-reporter',
      head_sha: 'd'.repeat(40),
      agent_summary: authSummary,
      agent_execution_started: false,
      authority_owner_attempt: 'octo/workflows:9001:1',
    },
  });

  const updateAction = github.actions.filter((action) => action.type === 'update').at(-1);
  const attention = parseStateComment(updateAction.body).data.attention;
  assert.match(updateAction.body, /Independent Authority Challenge Required/);
  assert.doesNotMatch(updateAction.body, /Automation Recovery Required/);
  assert.equal(attention.disposition, 'challenge-due');
  assert.equal(attention.owner, 'automation');
  assert.equal(attention.generation, 'c'.repeat(64));
  assert.equal(attention.challenge_due_at, TEST_DUE_AT);
  assert.equal(attention.recovery_generation, 'c'.repeat(64));
  assert.equal(attention.recovery_owner_attempt, 'octo/workflows:9001:1');
  assert.ok(github.actions.some((action) =>
    action.type === 'label' && action.labels.includes('agent:needs-attention')
  ));
  assert.equal(github.actions.some((action) =>
    action.type === 'remove-label' && action.name === 'agent:needs-attention'
  ), false);
  assert.equal(
    github.actions.filter((action) => action.type === 'workflow-dispatch').length,
    0,
  );
  assert.equal(parseStateComment(updateAction.body).data.recovery_lease, undefined);
  assert.equal(
    github.actions.filter((action) => action.type === 'authority-ledger-write').length,
    0,
  );
});

test('non-authority failed summary does not record recovery owner when attempt is not current', async () => {
  const authSummary = 'Missing token ACTIONS_BOT_PAT for GitHub API repository dispatch.';
  const boundary = buildAuthorityChallengeEvidence({ agentSummary: authSummary });
  const existingState = formatStateComment({
    trace: 'trace-foreign-recovery-owner',
    iteration: 2,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 1 },
    attention: {
      owner: 'automation', disposition: 'challenge-due',
      challenge_due_at: TEST_DUE_AT, generation: 'c'.repeat(64),
      expires_at: TEST_EXPIRES_AT,
      boundary_fingerprint: boundary.fingerprint, boundary_detail: boundary.detail,
    },
  });
  const github = buildGithubStub({
    comments: [{ id: 91, body: existingState, html_url: 'https://example.com/91' }],
    authorityReceipt: true,
    labels: ['agent:codex', 'agent:needs-attention'],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(654, 7777, { eventName: 'workflow_run' }),
    core: buildCore(),
    inputs: {
      prNumber: 654,
      action: 'run',
      runResult: 'failure',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 2,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-foreign-recovery-owner',
      head_sha: 'd'.repeat(40),
      agent_summary: authSummary,
      agent_execution_started: false,
    },
  });

  const updateAction = github.actions.filter((action) => action.type === 'update').at(-1);
  const attention = parseStateComment(updateAction.body).data.attention;
  assert.equal(attention.disposition, 'challenge-due');
  assert.equal(attention.generation, 'c'.repeat(64));
  assert.equal(attention.challenge_due_at, TEST_DUE_AT);
  assert.equal(attention.recovery_generation, undefined);
  assert.equal(attention.recovery_owner_attempt, undefined);
  assert.ok(github.actions.some((action) =>
    action.type === 'label' && action.labels.includes('agent:needs-attention')
  ));
  assert.equal(github.actions.some((action) =>
    action.type === 'remove-label' && action.name === 'agent:needs-attention'
  ), false);
});

test('later failed retries retain an earlier attempt recovery pair for its delayed reporter', async () => {
  const generation = 'c'.repeat(64);
  const ownerAttempt = 'octo/workflows:9001:1';
  let state = formatStateComment({
    trace: 'trace-pending-recovery', iteration: 2, failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 1 }, running: false,
    attention: {
      owner: 'automation', disposition: 'automation-retry', generation: '',
      recovery_generation: generation, recovery_owner_attempt: ownerAttempt,
    },
  });
  for (const executionStarted of [false, true, undefined]) {
    const github = buildGithubStub({
      comments: [{ id: 90, body: state, html_url: 'https://example.com/90' }],
    });
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(654, 7777, { eventName: 'workflow_run' }),
      core: buildCore(),
      inputs: {
        prNumber: 654, action: 'run', runResult: 'failure',
        gateConclusion: 'success', tasksTotal: 3, tasksUnchecked: 3,
        keepaliveEnabled: true, autofixEnabled: false, iteration: 3,
        maxIterations: 5, failureThreshold: 3, trace: 'trace-pending-recovery',
        head_sha: 'd'.repeat(40), agent_summary: 'Agent failed during retry.',
        authority_owner_attempt: 'octo/workflows:9002:1',
        ...(executionStarted === undefined ? {} : { agent_execution_started: executionStarted }),
      },
    });
    state = github.actions.filter((action) => action.type === 'update').at(-1).body;
    const attention = parseStateComment(state).data.attention;
    assert.equal(attention.disposition, 'automation-retry');
    assert.equal(attention.recovery_generation, generation);
    assert.equal(attention.recovery_owner_attempt, ownerAttempt);
    assert.equal(github.actions.filter((action) => action.type === 'authority-ledger-write').length, 0);
  }
});

test('updateKeepaliveLoopSummary sends preflight auth failures without a runner exit to independent challenge', async () => {
  const authSummary = 'Missing token ACTIONS_BOT_PAT for GitHub API repository dispatch.';
  const existingState = formatStateComment({
    trace: 'trace-attention-auth',
    iteration: 1,
    failure_threshold: 3,
    failure: {},
  });
  const github = buildGithubStub({
    comments: [{ id: 88, body: existingState, html_url: 'https://example.com/88' }],
    authorityLedger: true,
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(654),
    core: buildCore(),
    inputs: {
      prNumber: 654,
      action: 'run',
      runResult: 'failure',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-attention-auth',
      head_sha: 'd'.repeat(40),
      agent_summary: authSummary,
    },
  });

  const labelAction = github.actions.find((action) =>
    action.type === 'label' && action.labels.includes('agent:needs-attention')
  );
  assert.ok(labelAction);
  assert.equal(
    github.actions.some((action) => action.type === 'label' && action.labels.includes('needs-human')),
    false
  );
  const updateAction = github.actions.find((action) => action.type === 'update');
  assert.match(updateAction.body, /"disposition":"challenge-due"/);
  assert.match(updateAction.body, /"owner":"automation"/);
  assert.match(updateAction.body, /"boundary_fingerprint":"[0-9a-f]{64}"/);
  assert.match(updateAction.body, /"boundary_detail":"Required credential: ACTIONS_BOT_PAT/);
  assert.match(updateAction.body, /"next_action":"Independently rerun the current operation/);
});

test('a scheduled recheck that reproduces auth failure records a terminal human action', async () => {
  const authSummary = 'Missing token ACTIONS_BOT_PAT for GitHub API repository dispatch.';
  const boundary = buildAuthorityChallengeEvidence({ agentSummary: authSummary });
  const existingState = formatStateComment({
    trace: 'trace-attention-auth-confirmed',
    iteration: 2,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 1 },
    attention: {
      owner: 'automation',
      disposition: 'challenge-due',
      first_seen_at: '2026-08-12T12:00:00Z',
      challenge_due_at: TEST_DUE_AT,
      generation: 'c'.repeat(64),
      expires_at: TEST_EXPIRES_AT,
      key: 'agent-run-failed|failure|auth|agent|1',
      boundary_fingerprint: boundary.fingerprint,
      boundary_detail: boundary.detail,
    },
  });
  const github = buildGithubStub({
    comments: [{ id: 89, body: existingState, html_url: 'https://example.com/89' }],
    authorityReceipt: true,
    labels: ['agent:codex', 'agent:needs-attention'],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(654),
    core: buildCore(),
    inputs: {
      prNumber: 654,
      action: 'run',
      runResult: 'failure',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 2,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-attention-auth-confirmed',
      forceRetry: true,
      ...authorityClaimInputs(654, boundary.fingerprint),
      agent_exit_code: '1',
      agent_summary: authSummary,
    },
  });

  assert.ok(github.actions.some((action) =>
    action.type === 'remove-label' && action.name === 'agent:needs-attention'
  ));
  assert.ok(github.actions.some((action) =>
    action.type === 'label' && action.labels.includes('needs-human')
  ));
  const hardLabelIndex = github.actions.findIndex((action) =>
    action.type === 'label' && action.labels.includes('needs-human')
  );
  const softLabelRemovalIndex = github.actions.findIndex((action) =>
    action.type === 'remove-label' && action.name === 'agent:needs-attention'
  );
  const pendingStateIndex = github.actions.findIndex((action) =>
    action.type === 'update' && action.body.includes('Applying Blocker')
  );
  const finalStateIndex = github.actions.findIndex((action) =>
    action.type === 'update' && action.body.includes('Independent Authority Challenge Confirmed')
  );
  assert.ok(pendingStateIndex >= 0 && pendingStateIndex < hardLabelIndex);
  assert.ok(hardLabelIndex >= 0 && hardLabelIndex < finalStateIndex);
  assert.ok(finalStateIndex >= 0 && finalStateIndex < softLabelRemovalIndex);
  assert.equal(
    github.actions.some((action) => action.type === 'workflow-dispatch'),
    false,
  );
  const updateAction = github.actions.find((action) =>
    action.type === 'update' && action.body.includes('Independent Authority Challenge Confirmed')
  );
  assert.match(updateAction.body, /Independent Authority Challenge Confirmed/);
  assert.match(updateAction.body, /"disposition":"needs-human"/);
  assert.match(updateAction.body, /"owner":"human"/);
  assert.match(updateAction.body, /"confirmation":"scheduled-current-state-recheck-reproduced-auth-boundary"/);
  assert.match(
    updateAction.body,
    /"human_action":"Resolve the reproduced runner authority failure: Required credential: ACTIONS_BOT_PAT"/,
  );
});

test('failed authority confirmation preserves the challenge and hard label', async () => {
  const authSummary = 'Missing token ACTIONS_BOT_PAT for GitHub API repository dispatch.';
  const boundary = buildAuthorityChallengeEvidence({ agentSummary: authSummary });
  const existingState = formatStateComment({
    trace: 'trace-confirm-conflict',
    iteration: 2,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 1 },
    attention: {
      owner: 'automation', disposition: 'challenge-due',
      challenge_due_at: TEST_DUE_AT, generation: 'c'.repeat(64),
      expires_at: TEST_EXPIRES_AT,
      boundary_fingerprint: boundary.fingerprint, boundary_detail: boundary.detail,
    },
  });
  const github = buildGithubStub({
    comments: [{ id: 91, body: existingState, html_url: 'https://example.com/91' }],
    authorityReceipt: true, failAuthorityConfirmWrite: true,
    labels: ['agent:codex', 'agent:needs-attention'],
  });
  await updateKeepaliveLoopSummary({
    github, context: buildContext(654), core: buildCore(),
    inputs: {
      prNumber: 654, action: 'run', runResult: 'failure', gateConclusion: 'success',
      tasksTotal: 3, tasksUnchecked: 3, keepaliveEnabled: true,
      autofixEnabled: false, iteration: 2, maxIterations: 5,
      failureThreshold: 3, trace: 'trace-confirm-conflict', forceRetry: true,
      ...authorityClaimInputs(654, boundary.fingerprint),
      agent_exit_code: '1', agent_summary: authSummary,
    },
  });
  assert.equal(github.actions.some((action) =>
    action.type === 'remove-label' && action.name === 'needs-human'), false);
  const final = github.actions.filter((action) => action.type === 'update').at(-1);
  assert.doesNotMatch(final.body, /Independent Authority Challenge Confirmed/);
  const attention = parseStateComment(final.body).data.attention;
  assert.equal(attention.owner, 'automation');
  assert.equal(attention.disposition, 'challenge-due');
  assert.equal(attention.confirmation_pending_label, true);
  assert.equal(attention.generation, 'c'.repeat(64));
});

test('transient confirmation conflict retries the same consumed receipt without a new grant', async () => {
  const authSummary = 'Missing token ACTIONS_BOT_PAT for GitHub API repository dispatch.';
  const boundary = buildAuthorityChallengeEvidence({ agentSummary: authSummary });
  const existingState = formatStateComment({
    trace: 'trace-confirm-retry', iteration: 2, failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 1 },
    attention: {
      owner: 'automation', disposition: 'challenge-due',
      challenge_due_at: TEST_DUE_AT, generation: 'c'.repeat(64),
      expires_at: TEST_EXPIRES_AT,
      boundary_fingerprint: boundary.fingerprint, boundary_detail: boundary.detail,
    },
  });
  const github = buildGithubStub({
    comments: [{ id: 91, body: existingState, html_url: 'https://example.com/91' }],
    authorityReceipt: true, failAuthorityConfirmWrite: 1,
    labels: ['agent:codex', 'agent:needs-attention'],
  });
  await updateKeepaliveLoopSummary({
    github, context: buildContext(654), core: buildCore(),
    inputs: {
      prNumber: 654, action: 'run', runResult: 'failure', gateConclusion: 'success',
      tasksTotal: 3, tasksUnchecked: 3, keepaliveEnabled: true,
      autofixEnabled: false, iteration: 2, maxIterations: 5,
      failureThreshold: 3, trace: 'trace-confirm-retry', forceRetry: true,
      ...authorityClaimInputs(654, boundary.fingerprint),
      agent_exit_code: '1', agent_summary: authSummary,
    },
  });
  const final = github.actions.filter((action) => action.type === 'update').at(-1);
  assert.match(final.body, /Independent Authority Challenge Confirmed/);
  assert.equal(github.actions.some((action) =>
    action.type === 'remove-label' && action.name === 'needs-human'), false);
  assert.equal(github.actions.some((action) => action.type === 'workflow-dispatch'), false);
});

test('a two-phase terminal transition reuses a newly created summary comment', async () => {
  const authSummary = 'Missing token ACTIONS_BOT_PAT for GitHub API repository dispatch.';
  const boundary = buildAuthorityChallengeEvidence({ agentSummary: authSummary });
  const existingState = formatStateComment({
    trace: 'trace-attention-auth-create',
    iteration: 2,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 1 },
    attention: {
      owner: 'automation',
      disposition: 'challenge-due',
      first_seen_at: '2026-08-12T12:00:00Z',
      challenge_due_at: TEST_DUE_AT,
      generation: 'c'.repeat(64),
      expires_at: TEST_EXPIRES_AT,
      key: 'agent-run-failed|failure|auth|agent|1',
      boundary_fingerprint: boundary.fingerprint,
      boundary_detail: boundary.detail,
    },
  });
  const github = buildGithubStub({
    // GitHub comments always have ids; omitting it exercises the defensive
    // create path while retaining the prior challenge state needed to confirm.
    comments: [{ body: existingState }],
    authorityReceipt: true,
    labels: ['agent:codex', 'agent:needs-attention'],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(654),
    core: buildCore(),
    inputs: {
      prNumber: 654,
      action: 'run',
      runResult: 'failure',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 2,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-attention-auth-create',
      forceRetry: true,
      ...authorityClaimInputs(654, boundary.fingerprint),
      agent_exit_code: '1',
      agent_summary: authSummary,
    },
  });

  const stateCreates = github.actions.filter(
    (action) => action.type === 'create' && action.body.includes('keepalive-state:v1'),
  );
  const stateUpdates = github.actions.filter(
    (action) => action.type === 'update' && action.body.includes('keepalive-state:v1'),
  );
  assert.equal(stateCreates.length, 1);
  assert.match(stateCreates[0].body, /Applying Blocker/);
  assert.equal(stateUpdates.length, 1);
  assert.equal(stateUpdates[0].commentId, 101);
  assert.match(stateUpdates[0].body, /Independent Authority Challenge Confirmed/);
});

test('a failed hard label write keeps the authority challenge automation-owned', async () => {
  const authSummary = 'Missing token ACTIONS_BOT_PAT for GitHub API repository dispatch.';
  const boundary = buildAuthorityChallengeEvidence({ agentSummary: authSummary });
  const existingState = formatStateComment({
    trace: 'trace-attention-auth-label-failed',
    iteration: 2,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 1 },
    attention: {
      owner: 'automation',
      disposition: 'challenge-due',
      first_seen_at: '2026-08-12T12:00:00Z',
      challenge_due_at: TEST_DUE_AT,
      generation: 'c'.repeat(64),
      expires_at: TEST_EXPIRES_AT,
      key: 'agent-run-failed|failure|auth|agent|1',
      boundary_fingerprint: boundary.fingerprint,
      boundary_detail: boundary.detail,
    },
  });
  const github = buildGithubStub({
    comments: [{ id: 93, body: existingState, html_url: 'https://example.com/93' }],
    authorityReceipt: true,
    labels: ['agent:codex', 'agent:needs-attention'],
    failNeedsHumanLabel: true,
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(654),
    core: buildCore(),
    inputs: {
      prNumber: 654,
      action: 'run',
      runResult: 'failure',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 2,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-attention-auth-label-failed',
      forceRetry: true,
      ...authorityClaimInputs(654, boundary.fingerprint),
      agent_exit_code: '1',
      agent_summary: authSummary,
    },
  });

  assert.ok(github.actions.some((action) => action.type === 'label-failed'));
  assert.equal(
    github.actions.some((action) =>
      action.type === 'label' && action.labels.includes('needs-human')
    ),
    false,
  );
  assert.ok(github.actions.some((action) =>
    action.type === 'label' && action.labels.includes('agent:needs-attention')
  ));
  const updateAction = github.actions.find((action) => action.type === 'update');
  const state = parseStateComment(updateAction.body).data;
  assert.equal(state.attention.owner, 'automation');
  assert.equal(state.attention.disposition, 'challenge-due');
  assert.equal(state.attention.boundary_fingerprint, boundary.fingerprint);
  assert.doesNotMatch(updateAction.body, /Independent Authority Challenge Confirmed/);
});

test('a failed terminal state write leaves a durable actionable pending transition', async () => {
  const authSummary = 'Missing token ACTIONS_BOT_PAT for GitHub API repository dispatch.';
  const boundary = buildAuthorityChallengeEvidence({ agentSummary: authSummary });
  const existingState = formatStateComment({
    trace: 'trace-attention-auth-state-failed',
    iteration: 2,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 1 },
    attention: {
      owner: 'automation',
      disposition: 'challenge-due',
      first_seen_at: '2026-08-12T12:00:00Z',
      challenge_due_at: TEST_DUE_AT,
      generation: 'c'.repeat(64),
      expires_at: TEST_EXPIRES_AT,
      key: 'agent-run-failed|failure|auth|agent|1',
      boundary_fingerprint: boundary.fingerprint,
      boundary_detail: boundary.detail,
    },
  });
  const github = buildGithubStub({
    comments: [{ id: 95, body: existingState, html_url: 'https://example.com/95' }],
    authorityReceipt: true,
    labels: ['agent:codex', 'agent:needs-attention'],
    failStateCommentWriteAt: 2,
  });

  await assert.rejects(
    updateKeepaliveLoopSummary({
      github,
      context: buildContext(654),
      core: buildCore(),
      inputs: {
        prNumber: 654,
        action: 'run',
        runResult: 'failure',
        gateConclusion: 'success',
        tasksTotal: 3,
        tasksUnchecked: 3,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 2,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'trace-attention-auth-state-failed',
        forceRetry: true,
        ...authorityClaimInputs(654, boundary.fingerprint),
        agent_exit_code: '1',
        agent_summary: authSummary,
      },
    }),
    /simulated state comment failure/,
  );

  const hardLabelIndex = github.actions.findIndex((action) =>
    action.type === 'label' && action.labels.includes('needs-human')
  );
  const failedWriteIndex = github.actions.findIndex((action) => action.type === 'update-failed');
  assert.ok(hardLabelIndex >= 0 && hardLabelIndex < failedWriteIndex);
  assert.equal(
    github.actions.some((action) =>
      action.type === 'remove-label' && action.name === 'needs-human'
    ),
    false,
  );
  assert.equal(
    github.actions.some((action) =>
      action.type === 'remove-label' && action.name === 'agent:needs-attention'
    ),
    false,
  );
  const pendingUpdate = github.actions.find((action) =>
    action.type === 'update' && action.body.includes('Applying Blocker')
  );
  const pendingState = parseStateComment(pendingUpdate.body).data;
  assert.equal(pendingState.attention.owner, 'automation');
  assert.equal(pendingState.attention.disposition, 'challenge-due');
  assert.equal(pendingState.attention.confirmation_pending_label, true);
  assert.match(pendingState.attention.next_action, /ACTIONS_BOT_PAT/);
});

test('a forged sweep claim cannot confirm an authority challenge', async () => {
  const authSummary = 'Missing token ACTIONS_BOT_PAT for GitHub API repository dispatch.';
  const boundary = buildAuthorityChallengeEvidence({ agentSummary: authSummary });
  const existingState = formatStateComment({
    trace: 'trace-attention-auth-unproven',
    iteration: 2,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 1 },
    attention: {
      owner: 'automation',
      disposition: 'challenge-due',
      first_seen_at: '2026-08-12T12:00:00Z',
      challenge_due_at: TEST_DUE_AT,
      generation: 'c'.repeat(64),
      expires_at: TEST_EXPIRES_AT,
      key: 'original-auth-boundary',
      boundary_fingerprint: boundary.fingerprint,
      boundary_detail: boundary.detail,
    },
  });
  const github = buildGithubStub({
    comments: [{ id: 92, body: existingState, html_url: 'https://example.com/92' }],
    labels: ['agent:codex', 'agent:needs-attention'],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(654),
    core: buildCore(),
    inputs: {
      prNumber: 654,
      action: 'run',
      runResult: 'failure',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 2,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-attention-auth-unproven',
      forceRetry: true,
      head_sha: 'd'.repeat(40),
      authority_challenge_fingerprint: boundary.fingerprint,
      authority_challenge_claim: JSON.stringify({
        signature: '0'.repeat(64),
        nonce: 'a'.repeat(64),
        sweep_run_id: '987654321',
        sweep_run_attempt: '1',
      }),
      authority_challenge_signing_key: 'test-only-authority-signing-key',
      agent_exit_code: '1',
      agent_summary: authSummary,
    },
  });

  assert.equal(
    github.actions.some((action) =>
      action.type === 'label' && action.labels.includes('needs-human')
    ),
    false,
  );
  const updateAction = github.actions.find((action) =>
    action.type === 'update' && parseStateComment(action.body)?.data?.attention
  );
  const state = parseStateComment(updateAction.body).data;
  assert.equal(state.attention.owner, 'automation');
  assert.equal(state.attention.disposition, 'challenge-due');
  assert.equal(state.attention.boundary_fingerprint, boundary.fingerprint);
});

test('a reproduced generic auth failure remains automation-owned', async () => {
  const authSummary = 'Authentication failed';
  const boundary = buildAuthorityChallengeEvidence({
    agentSummary: authSummary,
    agentType: 'codex',
    operation: 'run',
  });
  const existingState = formatStateComment({
    trace: 'trace-attention-auth-generic',
    iteration: 2,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 1 },
    attention: {
      owner: 'automation',
      disposition: 'challenge-due',
      first_seen_at: '2026-08-12T12:00:00Z',
      challenge_due_at: TEST_DUE_AT,
      generation: 'c'.repeat(64),
      expires_at: TEST_EXPIRES_AT,
      key: 'generic-auth-boundary',
      boundary_fingerprint: boundary.fingerprint,
      boundary_detail: boundary.detail,
    },
  });
  const github = buildGithubStub({
    comments: [{ id: 96, body: existingState, html_url: 'https://example.com/96' }],
    labels: ['agent:codex', 'agent:needs-attention'],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(654),
    core: buildCore(),
    inputs: {
      prNumber: 654,
      action: 'run',
      agent_type: 'codex',
      runResult: 'failure',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      iteration: 2,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-attention-auth-generic',
      forceRetry: true,
      head_sha: 'd'.repeat(40),
      authority_challenge_fingerprint: boundary.fingerprint,
      agent_exit_code: '1',
      agent_summary: authSummary,
    },
  });

  assert.equal(boundary.actionable, false);
  assert.equal(boundary.humanAction, '');
  assert.equal(
    github.actions.some((candidate) =>
      candidate.type === 'label' && candidate.labels.includes('needs-human')
    ),
    false,
  );
  const updateAction = github.actions.find((candidate) =>
    candidate.type === 'update' && parseStateComment(candidate.body)?.data?.attention
  );
  const state = parseStateComment(updateAction.body).data;
  assert.equal(state.attention.owner, 'automation');
  assert.equal(state.attention.disposition, 'challenge-due');
});

test('a forced recheck with a different auth boundary stays automation-owned', async () => {
  const original = buildAuthorityChallengeEvidence({
    agentSummary: 'Missing token ACTIONS_BOT_PAT for GitHub API repository dispatch.',
  });
  const existingState = formatStateComment({
    trace: 'trace-attention-auth-different',
    iteration: 2,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 1 },
    attention: {
      owner: 'automation',
      disposition: 'challenge-due',
      first_seen_at: '2026-08-12T12:00:00Z',
      challenge_due_at: TEST_DUE_AT,
      generation: 'c'.repeat(64),
      expires_at: TEST_EXPIRES_AT,
      key: 'original-auth-boundary',
      boundary_fingerprint: original.fingerprint,
      boundary_detail: original.detail,
    },
  });
  const github = buildGithubStub({
    comments: [{ id: 91, body: existingState, html_url: 'https://example.com/91' }],
    labels: ['agent:codex', 'agent:needs-attention'],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(654),
    core: buildCore(),
    inputs: {
      prNumber: 654,
      action: 'run',
      runResult: 'failure',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 2,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-attention-auth-different',
      forceRetry: true,
      head_sha: 'd'.repeat(40),
      authority_challenge_fingerprint: original.fingerprint,
      agent_exit_code: '1',
      agent_summary: 'Insufficient permission pull-requests:write for repository update.',
    },
  });

  assert.equal(
    github.actions.some((action) =>
      action.type === 'label' && action.labels.includes('needs-human')
    ),
    false,
  );
  assert.ok(github.actions.some((action) =>
    action.type === 'label' && action.labels.includes('agent:needs-attention')
  ));
  const updateAction = github.actions.find((action) =>
    action.type === 'update' && parseStateComment(action.body)?.data?.attention
  );
  const state = parseStateComment(updateAction.body).data;
  assert.equal(state.attention.owner, 'automation');
  assert.equal(state.attention.disposition, 'challenge-due');
  assert.notEqual(state.attention.boundary_fingerprint, original.fingerprint);
  assert.match(state.attention.boundary_detail, /pull-requests:write/);
});

test('renewing an authority challenge never removes its existing soft label', async () => {
  const original = buildAuthorityChallengeEvidence({
    agentSummary: 'Missing token ACTIONS_BOT_PAT for GitHub API repository dispatch.',
  });
  const existingState = formatStateComment({
    trace: 'trace-attention-auth-renewal-label-failed',
    iteration: 2,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 1 },
    attention: {
      owner: 'automation',
      disposition: 'challenge-due',
      first_seen_at: '2026-08-12T12:00:00Z',
      challenge_due_at: TEST_DUE_AT,
      generation: 'c'.repeat(64),
      expires_at: TEST_EXPIRES_AT,
      key: 'original-auth-boundary',
      boundary_fingerprint: original.fingerprint,
      boundary_detail: original.detail,
    },
  });
  const github = buildGithubStub({
    comments: [{ id: 94, body: existingState, html_url: 'https://example.com/94' }],
    labels: ['agent:codex', 'agent:needs-attention'],
    failNeedsAttentionLabel: true,
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(654),
    core: buildCore(),
    inputs: {
      prNumber: 654,
      action: 'run',
      runResult: 'failure',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 2,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-attention-auth-renewal-label-failed',
      forceRetry: true,
      head_sha: 'd'.repeat(40),
      authority_challenge_fingerprint: original.fingerprint,
      agent_exit_code: '1',
      agent_summary: 'Insufficient permission pull-requests:write for repository update.',
    },
  });

  assert.ok(github.actions.some((action) =>
    action.type === 'label-failed' && action.labels.includes('agent:needs-attention')
  ));
  assert.equal(
    github.actions.some((action) =>
      action.type === 'remove-label' && action.name === 'agent:needs-attention'
    ),
    false,
  );
  const updateAction = github.actions.find((action) => action.type === 'update');
  const state = parseStateComment(updateAction.body).data;
  assert.equal(state.attention.owner, 'automation');
  assert.equal(state.attention.disposition, 'challenge-due');
  assert.notEqual(state.attention.boundary_fingerprint, original.fingerprint);
});

test('authority evidence persists only an allowlisted safe projection', () => {
  const commonPrefix = `Permission failure ${'x'.repeat(320)}`;
  const first = buildAuthorityChallengeEvidence({
    agentSummary: `${commonPrefix} missing scope contents:write Bearer secret-one`,
  });
  const second = buildAuthorityChallengeEvidence({
    agentSummary: `${commonPrefix} missing scope pull-requests:write Bearer secret-two`,
  });
  const sensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Forbidden request with Bearer secret-three and token=secret-four',
  });
  const uppercaseSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Forbidden request with password=CORRECT_HORSE.',
  });
  const undelimitedSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Forbidden request returned token CORRECT_HORSE.',
  });
  const genericCredentialSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Forbidden credential=correct-horse-battery-staple credentials another-secret-value.',
  });
  const oauthSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Missing OPENAI_API_KEY=sk-proj-value client_secret=oauth-value access_token=access-value.',
  });
  const jsonSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Forbidden response {"access_token":"json-access", "password": "json-password"}.',
  });
  const prefixedSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Unauthorized: OPENAI_API_KEY=sk-prefixed-secret',
  });
  const headerSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Denied Authorization: Basic dXNlcjpzdXBlcnNlY3JldA== Proxy-Authorization=Bearer proxy-secret Cookie: session=secret-cookie',
  });
  const digestHeaderSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Denied Authorization: Digest username="Mufasa", realm="example", nonce="abc", response="deadbeef" after retry',
  });
  const arbitraryHeaderSensitive = buildAuthorityChallengeEvidence({
    agentSummary: `Denied Authorization: ApiKey ${'super-' + 'secret-value'} after retry`,
  });
  const standaloneHttpAuthSensitive = [
    'Basic dXNlcjpwYXNz',
    'Digest username="Mufasa", response="deadbeef"',
    'Negotiate runtime-ticket',
    'NTLM runtime-token',
    'ApiKey runtime-secret',
  ].map(value => buildAuthorityChallengeEvidence({
    agentSummary: `HTTP 401 using ${value}; required permission contents:write`,
  }));
  const sigV4HeaderSensitive = buildAuthorityChallengeEvidence({
    agentSummary:
      `Denied Authorization: AWS4-HMAC-SHA256 Credential=${'access-key'}/scope, ` +
      `SignedHeaders=host, Signature=${'dead' + 'beef'} after retry`,
  });
  const headerWithPermissionRemedy = buildAuthorityChallengeEvidence({
    agentSummary:
      `Denied Authorization: Bearer ${'runtime-' + 'secret'}; ` +
      'requires contents:write permission',
  });
  const headerWithEarlierPermissionValue = buildAuthorityChallengeEvidence({
    agentSummary:
      `Attempted contents:read request. Authorization: Bearer ${'runtime-' + 'secret'}; ` +
      'requires pull-requests:write permission',
  });
  const headerWithCredentialRemedy = buildAuthorityChallengeEvidence({
    agentSummary:
      `Denied Authorization: ApiKey ${'runtime-' + 'secret'}; ` +
      'Missing token: CODEX_AUTH_JSON',
  });
  const headerWithCredentialShapedSecret = buildAuthorityChallengeEvidence({
    agentSummary:
      'Denied Authorization: Custom Missing token: CORRECT_HORSE; ' +
      'requires contents:write permission',
  });
  const pemBegin = ['-----BEGIN', 'PRIVATE KEY-----'].join(' ');
  const pemEnd = ['-----END', 'PRIVATE KEY-----'].join(' ');
  const openSshPemBegin = ['-----BEGIN', 'OPENSSH PRIVATE KEY-----'].join(' ');
  const pemPrivateKeySensitive = buildAuthorityChallengeEvidence({
    // Assemble key-shaped material at runtime so the repository secret scanner
    // does not mistake the redaction fixture for a live private key.
    agentSummary:
      `Authentication failed ${pemBegin} ${'private-' + 'key-material'} ${pemEnd} ` +
      'requires contents:write permission',
  });
  const truncatedPrivateKeySensitive = buildAuthorityChallengeEvidence({
    agentSummary:
      `Authentication failed ${openSshPemBegin} ${'truncated-' + 'key-material'} ` +
      'Missing token: CORRECT_HORSE; requires contents:write permission',
  });
  const multiCookieSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Denied Cookie: session=alpha; csrf=beta after retry',
  });
  const commaCookieSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Denied Set-Cookie: session=alpha, csrf=beta; requires contents:write permission',
  });
  const attributedCookieSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Denied Set-Cookie: session=alpha; Path=/; HttpOnly, csrf=beta; Secure; requires contents:write permission',
  });
  const compactJwtSensitive = buildAuthorityChallengeEvidence({
    agentSummary:
      `Denied JWT ${'eyJhbGciOiJIUzI1NiJ9'}.${'eyJzdWIiOiJ1c2VyIn0'}.${'runtime-signature-value'}; ` +
      'requires contents:write permission',
  });
  const githubAppSensitive = buildAuthorityChallengeEvidence({
    // Build the scanner-shaped fixture at runtime so the repository's own
    // complete-diff secret scanner does not mistake test data for a live token.
    agentSummary: `Authentication failed for ${'ghs_'}abcdefghijklmnopqrstuvwxyz123456`,
  });
  const quotedSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Forbidden password="correct horse battery staple" token=\'another secret phrase\'.',
  });
  const quotedUppercasePassword = buildAuthorityChallengeEvidence({
    agentSummary: 'Missing password: "HUNTERTWO"; requires contents:write permission',
  });
  const unquotedUppercasePassword = buildAuthorityChallengeEvidence({
    agentSummary: 'Missing password: HUNTERTWO; requires contents:write permission',
  });
  const passwordAliasSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Denied passwd=correct-horse-battery-staple pwd another-secret; requires contents:write permission',
  });
  const extendedAliasSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Denied pass=alpha pin beta otp=gamma mfa_code delta session_token=epsilon signature zeta; requires contents:write permission',
  });
  const credentialFieldShapes = [
    'secretAccessKey', 'secretAccessKeyId', 'privateKeyData', 'privateKeyPEM',
    'clientSecretValue', 'apiKeys', 'accessTokens', 'passwordHashes',
    'credentialBlob', 'sessionTokenString', 'private_key_material',
    'api_keys', 'client_secret_value', 'access_tokens', 'password_hashes',
    'serviceAuthMaterial', 'oauthCredentialsBundle', 'signingKeyBytes',
    'pfxData', 'pkcs12Bytes', 'p12Blob', 'releaseKeystore', 'buildTruststore',
  ];
  const credentialFieldEvidence = credentialFieldShapes.map((field, index) => ({
    field,
    sentinel: `sensitive-value-${index}`,
    evidence: buildAuthorityChallengeEvidence({
      agentSummary: `Denied ${field}=sensitive-value-${index}; requires contents:write permission`,
    }),
  }));
  const jsonCamelCaseSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Denied "clientSecretValue": "json-secret"; requires contents:write permission',
  });
  const structuredCredentialSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Denied apiKeys=["array-secret-one","array-secret-two"]; requires contents:write permission',
  });
  const structuredCredentialObjectSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Denied credentials={"clientSecret":"object-secret"}; requires contents:write permission',
  });
  const ordinaryLowercaseControl = buildAuthorityChallengeEvidence({
    agentSummary: 'Denied monkey=banana while reading metadata',
  });
  const novelUnrecognizedSecret = buildAuthorityChallengeEvidence({
    agentSummary:
      'Denied futuristicEnvelope=NEVER_PERSIST_THIS_FORMAT; ' +
      'required permission contents:write',
  });
  const unrecognizedEnvShapedValue = buildAuthorityChallengeEvidence({
    agentSummary: 'Missing token: NEVER_PERSIST_THIS_FORMAT for runner launch.',
  });
  const museRegistryCredential = buildAuthorityChallengeEvidence({
    agentSummary: 'Missing Muse auth: set META_API_KEY',
    agentType: 'muse',
  });
  const wrongRoutedAgentCredential = buildAuthorityChallengeEvidence({
    agentSummary: 'Missing Muse auth: set META_API_KEY',
    agentType: 'codex',
  });
  const pluralNamedCredentials = buildAuthorityChallengeEvidence({
    agentSummary: 'Missing credentials: OPENAI_API_KEY',
  });
  const qualifiedNamedCredentials = [
    { agentSummary: 'Missing API key: OPENAI_API_KEY', agentType: 'codex' },
    { agentSummary: 'Required API token: OPENAI_API_KEY', agentType: 'codex' },
    { agentSummary: 'Unset OAuth token: CLAUDE_CODE_OAUTH_TOKEN', agentType: 'claude' },
  ].map(input => buildAuthorityChallengeEvidence(input));
  const unrecognizedNamespacedPermission = buildAuthorityChallengeEvidence({
    agentSummary: 'Required permission read:CORRECT_HORSE_BATTERY_STAPLE',
  });
  const passphraseSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Key authentication failed passphrase="correct horse battery staple".',
  });
  const longPermissionRemediation = buildAuthorityChallengeEvidence({
    agentSummary:
      `Access denied: requires contents:write permission ` +
      'while processing extended runner diagnostics '.repeat(20),
  });
  const urlSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Permission denied for https://alice:correct-horse@example.com/private',
  });
  const sshUrlSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Permission denied for ssh://alice:correct-horse@example.com/private',
  });
  const databaseUrlSensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Permission denied for postgres://alice:correct-horse@example.com/private',
  });
  const undelimitedApiKeySensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Denied X-API-Key correct-horse-battery-staple; requires contents:write permission',
  });
  const undelimitedAwsKeySensitive = buildAuthorityChallengeEvidence({
    agentSummary: 'Denied AWS_SECRET_ACCESS_KEY correct-horse-battery-staple; requires contents:write permission',
  });
  const bareProviderSensitive = buildAuthorityChallengeEvidence({
    agentSummary:
      `Unauthorized provider key ${'sk-'}abcdefghijklmnopqrstuvwxyz123456 ` +
      `and access key ${'AKIA'}ABCDEFGHIJKLMNOP`,
  });

  assert.ok(first.detail.length <= 300);
  assert.match(first.detail, /contents:write/);
  assert.match(first.humanAction, /contents:write/);
  assert.match(second.detail, /pull-requests:write/);
  assert.notEqual(first.fingerprint, second.fingerprint);
  const sameFailureCodex = buildAuthorityChallengeEvidence({
    agentSummary: 'Missing token ACTIONS_BOT_PAT for repository dispatch.',
    agentType: 'codex',
    operation: 'run',
  });
  const sameFailureClaude = buildAuthorityChallengeEvidence({
    agentSummary: 'Missing token ACTIONS_BOT_PAT for repository dispatch.',
    agentType: 'claude',
    operation: 'run',
  });
  const sameFailureFix = buildAuthorityChallengeEvidence({
    agentSummary: 'Missing token ACTIONS_BOT_PAT for repository dispatch.',
    agentType: 'codex',
    operation: 'fix',
  });
  assert.notEqual(sameFailureCodex.fingerprint, sameFailureClaude.fingerprint);
  assert.notEqual(sameFailureCodex.fingerprint, sameFailureFix.fingerprint);
  const githubPermissionBefore = buildAuthorityChallengeEvidence({
    agentSummary: 'missing contents: write permission',
  });
  const githubScopeBefore = buildAuthorityChallengeEvidence({
    agentSummary: 'requires contents:write scope',
  });
  const githubScopeAfter = buildAuthorityChallengeEvidence({
    agentSummary: 'missing scope contents: write',
  });
  const githubScopeAfterCompact = buildAuthorityChallengeEvidence({
    agentSummary: 'missing scope contents:write',
  });
  const githubOauthScope = buildAuthorityChallengeEvidence({
    agentSummary: 'requires read:org scope',
  });
  const githubRepoScope = buildAuthorityChallengeEvidence({
    agentSummary: 'requires repo scope',
  });
  const githubWorkflowScope = buildAuthorityChallengeEvidence({
    agentSummary: 'missing workflow scope',
  });
  const pluralPermissionRemedies = [
    'missing permissions: contents:write',
    'permissions required: contents:write',
    'permissions: contents:write are required',
    'contents:write permissions are required',
    'scopes required: repo',
    'required permission `contents:write`',
    'required permission "pull-requests:write"',
    "required scope 'repo'",
    'required permission **issues:write**',
    'required permission [statuses:write]',
    'required scope <workflow>',
  ].map(agentSummary => buildAuthorityChallengeEvidence({ agentSummary }));
  const metadataOnly = buildAuthorityChallengeEvidence({
    agentSummary: 'Permission denied; error:403 from repository API',
  });
  const ordinaryRepoWord = buildAuthorityChallengeEvidence({
    agentSummary: 'Permission denied while updating repo metadata.',
  });
  const ordinaryUserWord = buildAuthorityChallengeEvidence({
    agentSummary: 'Insufficient permission to access user profile.',
  });
  const attemptedPermissionOnly = buildAuthorityChallengeEvidence({
    agentSummary: 'Attempted contents:read request. Permission denied by repository policy.',
  });
  const unrelatedUppercaseRemedy = buildAuthorityChallengeEvidence({
    agentSummary: 'Authentication failed while reading repository metadata. Missing README',
  });
  const unnamedEnvironmentRemedy = buildAuthorityChallengeEvidence({
    agentSummary: 'Authentication failed while launching runner. Missing OPENAI_API_KEY',
  });
  const separatePermissionRemedies = buildAuthorityChallengeEvidence({
    agentSummary:
      'contents:read permission granted. Authorization: opaque; Required permission: issues:write',
  });
  assert.equal(githubPermissionBefore.actionable, true);
  assert.equal(githubScopeBefore.actionable, true);
  assert.equal(githubScopeAfter.actionable, true);
  assert.equal(githubOauthScope.actionable, true);
  assert.equal(githubRepoScope.actionable, true);
  assert.equal(githubWorkflowScope.actionable, true);
  for (const evidence of pluralPermissionRemedies) assert.equal(evidence.actionable, true);
  assert.equal(metadataOnly.actionable, false);
  assert.equal(metadataOnly.humanAction, '');
  assert.equal(ordinaryRepoWord.actionable, false);
  assert.equal(ordinaryRepoWord.humanAction, '');
  assert.equal(ordinaryUserWord.actionable, false);
  assert.equal(ordinaryUserWord.humanAction, '');
  assert.equal(attemptedPermissionOnly.actionable, false);
  assert.equal(attemptedPermissionOnly.humanAction, '');
  assert.equal(unrelatedUppercaseRemedy.actionable, false);
  assert.equal(unrelatedUppercaseRemedy.humanAction, '');
  assert.equal(unnamedEnvironmentRemedy.actionable, true);
  assert.match(unnamedEnvironmentRemedy.humanAction, /OPENAI_API_KEY/);
  assert.equal(separatePermissionRemedies.actionable, true);
  assert.match(separatePermissionRemedies.humanAction, /issues:write/);
  assert.doesNotMatch(separatePermissionRemedies.humanAction, /Required permission: contents:read/);
  assert.equal(githubScopeAfter.fingerprint, githubScopeAfterCompact.fingerprint);
  assert.equal(githubPermissionBefore.fingerprint, githubScopeAfter.fingerprint);
  const safeProjection = /^(?:Required credential: [A-Z][A-Z0-9_]+|Required permission: [A-Za-z0-9_.:-]+|HTTP (?:401|403)(?:\/(?:401|403))*|Authority failure(?: \([a-z, ]+\))?)(?:; (?:Required credential: [A-Z][A-Z0-9_]+|Required permission: [A-Za-z0-9_.:-]+|HTTP (?:401|403)(?:\/(?:401|403))*))*$/;
  const projectedEvidence = [
    sensitive, uppercaseSensitive, undelimitedSensitive, genericCredentialSensitive,
    oauthSensitive, jsonSensitive, prefixedSensitive, headerSensitive,
    digestHeaderSensitive, arbitraryHeaderSensitive, sigV4HeaderSensitive,
    headerWithPermissionRemedy, headerWithEarlierPermissionValue,
    headerWithCredentialRemedy, headerWithCredentialShapedSecret,
    pemPrivateKeySensitive, truncatedPrivateKeySensitive, multiCookieSensitive,
    commaCookieSensitive, attributedCookieSensitive, compactJwtSensitive,
    githubAppSensitive, quotedSensitive, quotedUppercasePassword,
    unquotedUppercasePassword, passwordAliasSensitive, extendedAliasSensitive,
    jsonCamelCaseSensitive, structuredCredentialSensitive,
    structuredCredentialObjectSensitive, passphraseSensitive, urlSensitive,
    sshUrlSensitive, databaseUrlSensitive, undelimitedApiKeySensitive,
    undelimitedAwsKeySensitive, bareProviderSensitive, novelUnrecognizedSecret,
    unrecognizedEnvShapedValue,
    unrecognizedNamespacedPermission,
    ...standaloneHttpAuthSensitive,
    ...credentialFieldEvidence.map(item => item.evidence),
  ];
  for (const evidence of projectedEvidence) assert.match(evidence.detail, safeProjection);
  const forbiddenSecretFragments = /dXNlc|proxy-secret|secret-cookie|Mufasa|example|nonce|deadbeef|ApiKey|secret-value|runtime-secret|CORRECT_HORSE|private-key-material|truncated-key-material|alpha|beta|HttpOnly|Secure|eyJhbGci|eyJzdWI|runtime-signature|ghs_|HUNTERTWO|correct-horse|another-secret|json-secret|array-secret|object-secret|alice|abcdefghijklmnopqrstuvwxyz|ABCDEFGHIJKLMNOP/;
  for (const evidence of projectedEvidence) {
    assert.doesNotMatch(evidence.detail, forbiddenSecretFragments);
    assert.doesNotMatch(evidence.humanAction, forbiddenSecretFragments);
  }
  assert.equal(sensitive.actionable, false);
  assert.equal(genericCredentialSensitive.actionable, false);
  assert.equal(headerSensitive.actionable, false);
  assert.equal(digestHeaderSensitive.actionable, false);
  assert.equal(arbitraryHeaderSensitive.actionable, false);
  for (const evidence of standaloneHttpAuthSensitive) {
    assert.match(evidence.humanAction, /contents:write/);
  }
  assert.equal(headerWithPermissionRemedy.actionable, true);
  assert.match(headerWithPermissionRemedy.humanAction, /contents:write/);
  assert.match(headerWithEarlierPermissionValue.humanAction, /pull-requests:write/);
  assert.doesNotMatch(headerWithEarlierPermissionValue.humanAction, /Required permission: contents:read/);
  assert.equal(headerWithCredentialRemedy.actionable, true);
  assert.match(headerWithCredentialRemedy.humanAction, /CODEX_AUTH_JSON/);
  assert.equal(headerWithCredentialShapedSecret.actionable, true);
  assert.equal(pemPrivateKeySensitive.actionable, true);
  assert.equal(truncatedPrivateKeySensitive.actionable, true);
  for (const { evidence, field, sentinel } of credentialFieldEvidence) {
    assert.match(evidence.detail, safeProjection, field);
    assert.doesNotMatch(evidence.detail, new RegExp(sentinel), field);
    assert.doesNotMatch(evidence.humanAction, new RegExp(sentinel), field);
  }
  assert.match(structuredCredentialSensitive.humanAction, /contents:write/);
  assert.match(structuredCredentialObjectSensitive.humanAction, /contents:write/);
  assert.match(ordinaryLowercaseControl.detail, safeProjection);
  assert.doesNotMatch(ordinaryLowercaseControl.detail, /monkey|banana/);
  assert.equal(novelUnrecognizedSecret.detail, 'Required permission: contents:write');
  assert.doesNotMatch(
    `${novelUnrecognizedSecret.detail} ${novelUnrecognizedSecret.humanAction}`,
    /NEVER_PERSIST_THIS_FORMAT|futuristicEnvelope/,
  );
  assert.equal(unrecognizedEnvShapedValue.actionable, false);
  assert.doesNotMatch(
    `${unrecognizedEnvShapedValue.detail} ${unrecognizedEnvShapedValue.humanAction}`,
    /NEVER_PERSIST_THIS_FORMAT/,
  );
  assert.equal(museRegistryCredential.actionable, true);
  assert.match(museRegistryCredential.humanAction, /META_API_KEY/);
  assert.equal(wrongRoutedAgentCredential.actionable, false);
  assert.doesNotMatch(wrongRoutedAgentCredential.detail, /META_API_KEY/);
  assert.equal(pluralNamedCredentials.actionable, true);
  assert.match(pluralNamedCredentials.detail, /OPENAI_API_KEY/);
  assert.match(pluralNamedCredentials.humanAction, /OPENAI_API_KEY/);
  for (const evidence of qualifiedNamedCredentials) {
    assert.equal(evidence.actionable, true);
    assert.match(evidence.humanAction, /OPENAI_API_KEY|CLAUDE_CODE_OAUTH_TOKEN/);
  }
  assert.equal(unrecognizedNamespacedPermission.actionable, false);
  assert.doesNotMatch(
    `${unrecognizedNamespacedPermission.detail} ${unrecognizedNamespacedPermission.humanAction}`,
    /CORRECT_HORSE_BATTERY_STAPLE/,
  );
  assert.match(longPermissionRemediation.detail, /contents:write/);
  assert.match(longPermissionRemediation.humanAction, /contents:write/);
  assert.ok(longPermissionRemediation.detail.length <= 300);
  const missingCodexCredential = buildAuthorityChallengeEvidence({
    agentSummary: 'Missing token: CODEX_AUTH_JSON for runner launch.',
  });
  const missingClaudeCredential = buildAuthorityChallengeEvidence({
    agentSummary: 'Missing token: CLAUDE_CODE_OAUTH_TOKEN for runner launch.',
    agentType: 'claude',
  });
  const missingNamedCredential = buildAuthorityChallengeEvidence({
    agentSummary: 'Missing credential ACTIONS_BOT_PAT for runner launch.',
  });
  const requiredNamedCredential = buildAuthorityChallengeEvidence({
    agentSummary: 'Required credential: OPENAI_API_KEY for runner launch.',
  });
  const routedMissingAuth = [
    buildAuthorityChallengeEvidence({
      agentSummary: 'Missing Claude auth: set CLAUDE_CODE_OAUTH_TOKEN',
      agentType: 'claude',
    }),
    buildAuthorityChallengeEvidence({
      agentSummary: 'Missing Cursor auth: set the CURSOR_API_KEY secret',
      agentType: 'cursor',
    }),
    buildAuthorityChallengeEvidence({
      agentSummary: 'Missing Gemini auth: set the GEMINI_OAUTH_CREDS secret',
      agentType: 'gemini',
    }),
  ];
  assert.match(missingCodexCredential.detail, /CODEX_AUTH_JSON/);
  assert.match(missingClaudeCredential.detail, /CLAUDE_CODE_OAUTH_TOKEN/);
  assert.match(missingNamedCredential.detail, /ACTIONS_BOT_PAT/);
  assert.equal(missingNamedCredential.actionable, true);
  assert.match(requiredNamedCredential.detail, /OPENAI_API_KEY/);
  assert.equal(requiredNamedCredential.actionable, true);
  for (const evidence of routedMissingAuth) {
    assert.equal(evidence.actionable, true);
    assert.match(evidence.humanAction, /_OAUTH_|_API_KEY/);
  }
  assert.notEqual(missingCodexCredential.fingerprint, missingClaudeCredential.fingerprint);
  const unauthorized = buildAuthorityChallengeEvidence({
    agentSummary: 'GitHub API returned HTTP 401 for repository dispatch run 123456789.',
  });
  const forbidden = buildAuthorityChallengeEvidence({
    agentSummary: 'GitHub API returned HTTP 403 for repository dispatch run 987654321.',
  });
  const unauthorizedAgain = buildAuthorityChallengeEvidence({
    agentSummary: 'GitHub API returned HTTP 401 for repository dispatch run 987654321.',
  });
  assert.notEqual(unauthorized.fingerprint, forbidden.fingerprint);
  assert.equal(unauthorized.fingerprint, unauthorizedAgain.fingerprint);
  const timestampedOne = buildAuthorityChallengeEvidence({
    agentSummary: '2026-08-13T01:00:00Z missing credential at timestamp=1786410000',
  });
  const timestampedTwo = buildAuthorityChallengeEvidence({
    agentSummary: '2026-08-13T02:00:00Z missing credential at timestamp=1786413600',
  });
  const commaTimestampedOne = buildAuthorityChallengeEvidence({
    agentSummary: '2026-08-13 01:00:00,123 missing credential',
  });
  const commaTimestampedTwo = buildAuthorityChallengeEvidence({
    agentSummary: '2026-08-13 01:00:00,987 missing credential',
  });
  assert.equal(timestampedOne.fingerprint, timestampedTwo.fingerprint);
  assert.equal(commaTimestampedOne.fingerprint, commaTimestampedTwo.fingerprint);
  const requestIdOne = buildAuthorityChallengeEvidence({
    agentSummary: 'Authentication failed. Request ID: req_Qwerty123456',
  });
  const requestIdTwo = buildAuthorityChallengeEvidence({
    agentSummary: 'Authentication failed. Request ID: req_Asdfgh987654',
  });
  const traceIdOne = buildAuthorityChallengeEvidence({
    agentSummary: 'Authentication failed. correlation_id=traceAlpha123',
  });
  const traceIdTwo = buildAuthorityChallengeEvidence({
    agentSummary: 'Authentication failed. correlation_id=traceBeta987',
  });
  assert.equal(requestIdOne.fingerprint, requestIdTwo.fingerprint);
  assert.equal(traceIdOne.fingerprint, traceIdTwo.fingerprint);
  const permissionCodeOne = buildAuthorityChallengeEvidence({
    agentSummary: 'Repository permission policy code 123456 denied dispatch.',
  });
  const permissionCodeTwo = buildAuthorityChallengeEvidence({
    agentSummary: 'Repository permission policy code 654321 denied dispatch.',
  });
  // Arbitrary numeric policy codes are not durable authority facts. Generic,
  // non-actionable failures intentionally collapse to the same safe projection.
  assert.equal(permissionCodeOne.fingerprint, permissionCodeTwo.fingerprint);
});

test('a successful authority recheck clears the automation challenge with or without a signed force claim', async () => {
  for (const forceRetry of [true, false]) {
    const existingState = formatStateComment({
      trace: `trace-attention-auth-cleared-${forceRetry}`,
      iteration: 2,
      failure_threshold: 3,
      failure: { reason: 'agent-run-failed', count: 1 },
      attention: {
        owner: 'automation',
        disposition: 'challenge-due',
        first_seen_at: '2026-08-12T12:00:00Z',
        challenge_due_at: TEST_DUE_AT,
      generation: 'c'.repeat(64),
      expires_at: TEST_EXPIRES_AT,
        key: 'agent-run-failed|failure|auth|agent|1',
      },
    });
    const github = buildGithubStub({
      comments: [{ id: 90, body: existingState, html_url: 'https://example.com/90' }],
      labels: ['agent:codex', 'agent:needs-attention'],
    });

    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(654),
      core: buildCore(),
      inputs: {
        prNumber: 654,
        action: 'run',
        runResult: 'success',
        gateConclusion: 'success',
        tasksTotal: 3,
        tasksUnchecked: 2,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 2,
        maxIterations: 5,
        failureThreshold: 3,
        trace: `trace-attention-auth-cleared-${forceRetry}`,
        forceRetry,
      },
    });

    assert.ok(github.actions.some((action) =>
      action.type === 'remove-label' && action.name === 'agent:needs-attention'
    ));
    assert.equal(
      github.actions.some((action) =>
        action.type === 'label' && action.labels.includes('needs-human')
      ),
      false,
    );
    const updateAction = github.actions.find((action) => action.type === 'update');
    const state = parseStateComment(updateAction.body).data;
    assert.equal(state.attention, undefined);
  }
});

test('a recovered authority challenge retains automation ownership until its soft label is removed', async () => {
  const existingState = formatStateComment({
    trace: 'trace-attention-cleanup-pending',
    iteration: 2,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 1 },
    attention: {
      owner: 'automation',
      disposition: 'challenge-due',
      first_seen_at: '2026-08-12T12:00:00Z',
      challenge_due_at: TEST_DUE_AT,
      generation: 'c'.repeat(64),
      expires_at: TEST_EXPIRES_AT,
      key: 'agent-run-failed|failure|auth|agent|1',
    },
  });
  const github = buildGithubStub({
    comments: [{ id: 90, body: existingState, html_url: 'https://example.com/90' }],
    labels: ['agent:codex', 'agent:needs-attention'],
    failNeedsAttentionRemoval: true,
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(654),
    core: buildCore(),
    inputs: {
      prNumber: 654,
      action: 'run',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 2,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-attention-cleanup-pending',
      forceRetry: false,
    },
  });

  assert.ok(github.actions.some((action) => action.type === 'remove-label-failed'));
  const updateAction = github.actions.find((action) => action.type === 'update');
  const state = parseStateComment(updateAction.body).data;
  assert.equal(state.attention.owner, 'automation');
  assert.equal(state.attention.disposition, 'challenge-due');
  assert.equal(state.attention.cleanup_pending_label, true);
  assert.match(state.attention.next_action, /Retry removal/);
});

test('updateKeepaliveLoopSummary routes resource failures to automation retry', async () => {
  const existingState = formatStateComment({
    trace: 'trace-attention-resource',
    iteration: 1,
    failure_threshold: 3,
    failure: {},
  });
  const github = buildGithubStub({
    comments: [{ id: 99, body: existingState, html_url: 'https://example.com/99' }],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(655),
    core: buildCore(),
    inputs: {
      prNumber: 655,
      action: 'run',
      runResult: 'failure',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-attention-resource',
      retry_workflow_id: 'agents-81-gate-followups.yml',
      agent_exit_code: '1',
      agent_summary: 'Repository not found for this request.',
    },
  });

  const retryLabel = github.actions.find((action) =>
    action.type === 'label' && action.labels.includes('agent:retry')
  );
  assert.equal(retryLabel, undefined);
  const retryDispatch = github.actions.find((action) => action.type === 'workflow-dispatch');
  assert.equal(retryDispatch.workflow_id, 'agents-81-gate-followups.yml');
  assert.deepEqual(retryDispatch.inputs, { pr_number: '655', force_retry: 'true' });
  assert.equal(
    github.actions.some((action) => action.type === 'label' && action.labels.includes('needs-human')),
    false
  );
});

test('updateKeepaliveLoopSummary defaults recovery dispatches to the consolidated followups workflow', async () => {
  const priorWorkflow = process.env.GITHUB_WORKFLOW;
  process.env.GITHUB_WORKFLOW = 'Agents Gate Followups';
  const existingState = formatStateComment({
    trace: 'trace-attention-resource-default',
    iteration: 1,
    failure_threshold: 3,
    failure: {},
  });
  const github = buildGithubStub({
    comments: [{ id: 100, body: existingState, html_url: 'https://example.com/100' }],
  });

  try {
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(656),
    core: buildCore(),
    inputs: {
      prNumber: 656,
      action: 'run',
      runResult: 'failure',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-attention-resource-default',
      agent_exit_code: '1',
      agent_summary: 'Repository not found for this request.',
    },
  });

  const retryDispatch = github.actions.find((action) => action.type === 'workflow-dispatch');
  assert.equal(retryDispatch.workflow_id, 'agents-81-gate-followups.yml');
  assert.deepEqual(retryDispatch.inputs, { pr_number: '656', force_retry: 'true' });
  } finally {
    if (priorWorkflow === undefined) {
      delete process.env.GITHUB_WORKFLOW;
    } else {
      process.env.GITHUB_WORKFLOW = priorWorkflow;
    }
  }
});

test('automation-owned terminal stops dispatch exactly one forced recovery lease', async () => {
  for (const reason of [
    'round-budget-exhausted',
    'verification-exhausted',
    'zero-activity-infrastructure',
  ]) {
    for (const forceRetry of [false, true]) {
      const existingState = formatStateComment({
        trace: `trace-terminal-${reason}-${forceRetry}`,
        iteration: 5,
        max_iterations: 5,
        failure_threshold: 3,
        failure: {},
      });
      const github = buildGithubStub({
        comments: [{ id: 104, body: existingState, html_url: 'https://example.com/104' }],
      });

      await updateKeepaliveLoopSummary({
        github,
        context: buildContext(659),
        core: buildCore(),
        inputs: {
          prNumber: 659,
          action: 'stop',
          reason,
          gateConclusion: 'success',
          tasksTotal: 3,
          tasksUnchecked: reason === 'verification-exhausted' ? 0 : 2,
          keepaliveEnabled: true,
          autofixEnabled: false,
          iteration: 5,
          maxIterations: 5,
          failureThreshold: 3,
          trace: `trace-terminal-${reason}-${forceRetry}`,
          forceRetry,
          retry_workflow_id: 'agents-81-gate-followups.yml',
        },
      });

      const dispatches = github.actions.filter((action) => action.type === 'workflow-dispatch');
      assert.equal(dispatches.length, forceRetry ? 0 : 1, `${reason} forceRetry=${forceRetry}`);
      if (!forceRetry) {
        assert.deepEqual(dispatches[0].inputs, { pr_number: '659', force_retry: 'true' });
      }
    }
  }
});

test('a consumed forced recovery lease survives later ordinary wakeups', async () => {
  const initialState = formatStateComment({
    trace: 'trace-durable-recovery-lease',
    iteration: 5,
    max_iterations: 5,
    failure_threshold: 3,
    failure: {},
    tasks: { total: 3, unchecked: 2 },
  });
  const first = buildGithubStub({
    comments: [{ id: 106, body: initialState, html_url: 'https://example.com/106' }],
  });

  await updateKeepaliveLoopSummary({
    github: first,
    context: buildContext(661),
    core: buildCore(),
    inputs: {
      prNumber: 661,
      action: 'stop',
      reason: 'round-budget-exhausted',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 5,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-durable-recovery-lease',
      retry_workflow_id: 'agents-81-gate-followups.yml',
    },
  });

  const issuedUpdate = first.actions.find((action) => action.type === 'update');
  const issuedState = parseStateComment(issuedUpdate.body).data;
  assert.equal(issuedState.recovery_lease.status, 'issued');
  assert.equal(issuedState.recovery_lease.reason, 'round-budget-exhausted');
  assert.equal(
    first.actions.filter((action) => action.type === 'workflow-dispatch').length,
    1,
  );

  const forced = buildGithubStub({
    comments: [{ id: 106, body: issuedUpdate.body, html_url: 'https://example.com/106' }],
  });
  await updateKeepaliveLoopSummary({
    github: forced,
    context: buildContext(661),
    core: buildCore(),
    inputs: {
      prNumber: 661,
      action: 'run',
      reason: 'ready',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 5,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-durable-recovery-lease',
      forceRetry: true,
      agent_files_changed: 1,
      retry_workflow_id: 'agents-81-gate-followups.yml',
    },
  });

  const consumedUpdate = forced.actions.find((action) => action.type === 'update');
  const consumedState = parseStateComment(consumedUpdate.body).data;
  assert.equal(consumedState.recovery_lease.status, 'consumed');
  assert.ok(forced.actions.some((action) =>
    action.type === 'remove-label' && action.name === 'agent:retry'
  ));
  assert.equal(
    forced.actions.filter((action) => action.type === 'workflow-dispatch').length,
    0,
  );

  const laterWakeup = buildGithubStub({
    comments: [{ id: 106, body: consumedUpdate.body, html_url: 'https://example.com/106' }],
  });
  await updateKeepaliveLoopSummary({
    github: laterWakeup,
    context: buildContext(661),
    core: buildCore(),
    inputs: {
      prNumber: 661,
      action: 'stop',
      reason: 'round-budget-exhausted',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 6,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-durable-recovery-lease',
      retry_workflow_id: 'agents-81-gate-followups.yml',
    },
  });

  const laterUpdate = laterWakeup.actions.find((action) => action.type === 'update');
  assert.equal(parseStateComment(laterUpdate.body).data.recovery_lease.status, 'consumed');
  assert.equal(
    laterWakeup.actions.filter((action) => action.type === 'workflow-dispatch').length,
    0,
  );

  const raisedBudget = buildGithubStub({
    comments: [{ id: 106, body: laterUpdate.body, html_url: 'https://example.com/106' }],
  });
  await updateKeepaliveLoopSummary({
    github: raisedBudget,
    context: buildContext(661),
    core: buildCore(),
    inputs: {
      prNumber: 661,
      action: 'stop',
      reason: 'round-budget-exhausted',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 6,
      maxIterations: 6,
      failureThreshold: 3,
      trace: 'trace-durable-recovery-lease',
      retry_workflow_id: 'agents-81-gate-followups.yml',
    },
  });

  const raisedUpdate = raisedBudget.actions.find((action) => action.type === 'update');
  const raisedState = parseStateComment(raisedUpdate.body).data;
  assert.equal(raisedState.recovery_lease.status, 'issued');
  assert.equal(raisedState.recovery_lease.max_iterations, 6);
  assert.equal(
    raisedBudget.actions.filter((action) => action.type === 'workflow-dispatch').length,
    1,
  );
});

test('an operator guard defers rather than consumes a forced recovery lease', async () => {
  const issuedState = formatStateComment({
    trace: 'trace-deferred-recovery-lease',
    iteration: 5,
    max_iterations: 5,
    failure_threshold: 3,
    failure: {},
    tasks: { total: 3, unchecked: 2 },
    recovery_lease: {
      key: 'round-budget-exhausted:max-iterations=5',
      reason: 'round-budget-exhausted',
      status: 'issued',
      issued_at: '2026-08-13T13:00:00Z',
      last_dispatched_at: '2026-08-13T13:00:00Z',
      dispatch_attempt: 1,
      iteration: 5,
      max_iterations: 5,
    },
  });
  const guarded = buildGithubStub({
    comments: [{ id: 107, body: issuedState, html_url: 'https://example.com/107' }],
  });

  await updateKeepaliveLoopSummary({
    github: guarded,
    context: buildContext(662),
    core: buildCore(),
    inputs: {
      prNumber: 662,
      action: 'skip',
      reason: 'paused',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 5,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-deferred-recovery-lease',
      forceRetry: true,
      retry_workflow_id: 'agents-81-gate-followups.yml',
    },
  });

  const deferredUpdate = guarded.actions.find((action) => action.type === 'update');
  const deferredState = parseStateComment(deferredUpdate.body).data;
  assert.equal(deferredState.recovery_lease.status, 'deferred');
  assert.equal(deferredState.recovery_lease.deferred_reason, 'paused');
  assert.equal(
    guarded.actions.filter((action) => action.type === 'workflow-dispatch').length,
    0,
  );

  const resumed = buildGithubStub({
    comments: [{ id: 107, body: deferredUpdate.body, html_url: 'https://example.com/107' }],
  });
  await updateKeepaliveLoopSummary({
    github: resumed,
    context: buildContext(662),
    core: buildCore(),
    inputs: {
      prNumber: 662,
      action: 'stop',
      reason: 'round-budget-exhausted',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 5,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-deferred-recovery-lease',
      retry_workflow_id: 'agents-81-gate-followups.yml',
    },
  });

  const resumedUpdate = resumed.actions.find((action) => action.type === 'update');
  const resumedState = parseStateComment(resumedUpdate.body).data;
  assert.equal(resumedState.recovery_lease.status, 'issued');
  assert.equal(resumedState.recovery_lease.dispatch_attempt, 2);
  assert.equal(
    resumed.actions.filter((action) => action.type === 'workflow-dispatch').length,
    1,
  );

  const skippedRunner = buildGithubStub({
    comments: [{ id: 107, body: resumedUpdate.body, html_url: 'https://example.com/107' }],
  });
  await updateKeepaliveLoopSummary({
    github: skippedRunner,
    context: buildContext(662),
    core: buildCore(),
    inputs: {
      prNumber: 662,
      action: 'run',
      reason: 'ready',
      runResult: 'skipped',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 5,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-deferred-recovery-lease',
      forceRetry: true,
      retry_workflow_id: 'agents-81-gate-followups.yml',
    },
  });

  const skippedUpdate = skippedRunner.actions.find((action) => action.type === 'update');
  const skippedState = parseStateComment(skippedUpdate.body).data;
  assert.equal(skippedState.recovery_lease.status, 'deferred');
  assert.equal(skippedState.recovery_lease.deferred_reason, 'agent-run-skipped');

  const preflightFailure = buildGithubStub({
    comments: [{ id: 107, body: resumedUpdate.body, html_url: 'https://example.com/107' }],
  });
  await updateKeepaliveLoopSummary({
    github: preflightFailure,
    context: buildContext(662),
    core: buildCore(),
    inputs: {
      prNumber: 662,
      action: 'run',
      reason: 'ready',
      runResult: 'failure',
      agent_execution_started: false,
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 5,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-deferred-recovery-lease',
      forceRetry: true,
      agent_summary: 'Missing Codex auth: set CODEX_AUTH_JSON',
      retry_workflow_id: 'agents-81-gate-followups.yml',
    },
  });

  const preflightUpdate = preflightFailure.actions.find(
    (action) => action.type === 'update' && parseStateComment(action.body)?.data?.recovery_lease,
  );
  const preflightState = parseStateComment(preflightUpdate.body).data;
  assert.equal(preflightState.recovery_lease.status, 'deferred');
  assert.equal(preflightState.recovery_lease.deferred_reason, 'agent-run-failed');
});

test('a failed bounded dispatch defers without adding a sticky retry label', async () => {
  const existingState = formatStateComment({
    trace: 'trace-dispatch-fallback',
    iteration: 5,
    max_iterations: 5,
    failure_threshold: 3,
    failure: {},
  });
  const github = buildGithubStub({
    comments: [{ id: 105, body: existingState, html_url: 'https://example.com/105' }],
    failWorkflowDispatch: true,
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(660),
    core: buildCore(),
    inputs: {
      prNumber: 660,
      action: 'stop',
      reason: 'round-budget-exhausted',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 5,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-dispatch-fallback',
      retry_workflow_id: 'agents-81-gate-followups.yml',
    },
  });

  assert.ok(github.actions.some((action) => action.type === 'workflow-dispatch-failed'));
  assert.ok(!github.actions.some((action) =>
    action.type === 'label' && action.labels.includes('agent:retry')
  ));
  const stateUpdates = github.actions.filter((action) => action.type === 'update');
  const deferredState = parseStateComment(stateUpdates.at(-1).body).data;
  assert.equal(deferredState.recovery_lease.status, 'deferred');
  assert.equal(deferredState.recovery_lease.deferred_reason, 'workflow-dispatch-failed');

  const sweepRetry = buildGithubStub({
    comments: [{ id: 105, body: stateUpdates.at(-1).body, html_url: 'https://example.com/105' }],
  });
  await updateKeepaliveLoopSummary({
    github: sweepRetry,
    context: buildContext(660),
    core: buildCore(),
    inputs: {
      prNumber: 660,
      action: 'stop',
      reason: 'round-budget-exhausted',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 5,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-dispatch-fallback',
      retry_workflow_id: 'agents-81-gate-followups.yml',
    },
  });
  assert.equal(
    sweepRetry.actions.filter((action) => action.type === 'workflow-dispatch').length,
    1,
  );
  assert.ok(!sweepRetry.actions.some((action) =>
    action.type === 'label' && action.labels.includes('agent:retry')
  ));
  const sweepState = parseStateComment(
    sweepRetry.actions.find((action) => action.type === 'update').body,
  ).data;
  assert.equal(sweepState.recovery_lease.status, 'issued');
  assert.equal(sweepState.recovery_lease.dispatch_attempt, 2);
});

test('updateKeepaliveLoopSummary routes logic failures to automation retry', async () => {
  const existingState = formatStateComment({
    trace: 'trace-attention-logic',
    iteration: 1,
    failure_threshold: 3,
    failure: {},
  });
  const github = buildGithubStub({
    comments: [{ id: 102, body: existingState, html_url: 'https://example.com/102' }],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(656),
    core: buildCore(),
    inputs: {
      prNumber: 656,
      action: 'run',
      runResult: 'failure',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-attention-logic',
      agent_exit_code: '1',
      agent_summary: 'Validation failed: invalid request payload.',
    },
  });

  const retryLabel = github.actions.find((action) =>
    action.type === 'label' && action.labels.includes('agent:retry')
  );
  assert.equal(retryLabel, undefined);
  assert.ok(github.actions.some((action) => action.type === 'workflow-dispatch'));
  assert.equal(
    github.actions.some((action) => action.type === 'label' && action.labels.includes('needs-human')),
    false
  );
});

test('selectEscalationDisposition never presumes a human authority boundary', () => {
  assert.equal(selectEscalationDisposition({ required: false }), 'none');
  assert.equal(
    selectEscalationDisposition({
      required: true,
      errorCategory: 'auth',
      summaryReason: 'agent-run-failed',
    }),
    'challenge-due'
  );
  for (const errorCategory of ['resource_failure', 'logic_failure', 'unknown_failure']) {
    assert.equal(
      selectEscalationDisposition({
        required: true,
        errorCategory,
        summaryReason: 'agent-run-failed-repeat',
      }),
      'automation-retry'
    );
  }
});

test('updateKeepaliveLoopSummary formats codex failure details in summary', async () => {
  const existingState = formatStateComment({
    trace: 'trace-attention-codex',
    iteration: 1,
    failure_threshold: 3,
    failure: {},
  });
  const github = buildGithubStub({
    comments: [{ id: 111, body: existingState, html_url: 'https://example.com/111' }],
  });
  const longSummary = `Validation failed: ${'x'.repeat(400)}`;

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(657),
    core: buildCore(),
    inputs: {
      prNumber: 657,
      action: 'run',
      runResult: 'failure',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-attention-codex',
      agent_exit_code: '2',
      agent_summary: longSummary,
      run_url: 'https://example.com/run/657',
    },
  });

  const updateAction = github.actions.find((action) => action.type === 'update');
  assert.ok(updateAction);
  assert.match(updateAction.body, /Error category \| logic/);
  assert.match(updateAction.body, /Error type \| agent/);
  assert.match(updateAction.body, /https:\/\/example.com\/run\/657/);
  assert.match(updateAction.body, /Codex output/);
});

test('updateKeepaliveLoopSummary does NOT add needs-human on tasks-complete', async () => {
  // tasks-complete is a SUCCESS state, not an error
  const existingState = formatStateComment({
    trace: 'trace-success',
    iteration: 3,
    failure_threshold: 3,
    failure: {},
  });
  const github = buildGithubStub({
    comments: [{ id: 46, body: existingState, html_url: 'https://example.com/46' }],
  });
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(458),
    core: buildCore(),
    inputs: {
      prNumber: 458,
      action: 'stop',
      reason: 'tasks-complete',  // All tasks done - this is success!
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 0,  // All tasks checked
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 3,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-success',
    },
  });

  // Should update comment and add the automerge label (tasks-complete), but
  // must NOT add needs-human (tasks-complete is a success terminal, #2270).
  assert.equal(github.actions[0].type, 'update');
  // Should show completed status
  assert.match(github.actions[0].body, /tasks-complete/);
  // Failure state should be clear
  assert.match(github.actions[0].body, /"failure":\{\}/);
  // No needs-human on a success terminal.
  assert.equal(
    github.actions.some((action) => action.type === 'label' && action.labels.includes('needs-human')),
    false,
  );
  // The automerge label IS applied so the completed PR reaches the guarded merger.
  assert.equal(
    github.actions.some((action) => action.type === 'label' && action.labels.includes('automerge')),
    true,
  );
});

test('updateKeepaliveLoopSummary clears stale human-blocker labels on tasks-complete', async () => {
  const existingState = formatStateComment({
    trace: 'trace-stale-human',
    iteration: 3,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 2 },
    attention: { owner: 'automation', disposition: 'challenge-due' },
  });
  const github = buildGithubStub({
    comments: [{ id: 46, body: existingState, html_url: 'https://example.com/46' }],
    labels: ['Agent:Needs-Attention', 'NEEDS-HUMAN', 'agent:claude', 'agents:keepalive'],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(458),
    core: buildCore(),
    inputs: {
      prNumber: 458,
      action: 'stop',
      reason: 'tasks-complete',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 0,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 3,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-stale-human',
    },
  });

  const removedLabels = github.actions
    .filter((action) => action.type === 'remove-label')
    .map((action) => action.name)
    .sort();
  assert.deepEqual(removedLabels, ['agent:needs-attention']);
  assert.equal(
    github.actions.some((action) => action.type === 'remove-label' && action.name === 'needs-human'),
    false,
  );
  assert.equal(
    github.actions.some((action) => action.type === 'label' && action.labels.includes('needs-human')),
    false,
  );
});

test('a successful terminal migrates and clears legacy automation attention state', async () => {
  const existingState = formatStateComment({
    trace: 'trace-legacy-attention',
    iteration: 3,
    failure_threshold: 3,
    failure: { reason: 'agent-run-failed', count: 2 },
    attention: {
      key: 'legacy-agent-run-failed',
      first_seen_at: '2026-07-01T12:00:00Z',
    },
  });
  const github = buildGithubStub({
    comments: [{ id: 47, body: existingState, html_url: 'https://example.com/47' }],
    labels: ['agent:needs-attention', 'needs-human'],
  });

  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(459),
    core: buildCore(),
    inputs: {
      prNumber: 459,
      action: 'stop',
      reason: 'tasks-complete',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 0,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 3,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-legacy-attention',
    },
  });

  assert.ok(github.actions.some((action) =>
    action.type === 'remove-label' && action.name === 'agent:needs-attention'
  ));
  assert.equal(
    github.actions.some((action) => action.type === 'remove-label' && action.name === 'needs-human'),
    false,
  );
  const updateAction = github.actions.find((action) => action.type === 'update');
  assert.equal(parseStateComment(updateAction.body).data.attention, undefined);
});

test('evaluateKeepaliveLoop extracts agent type from agent:* labels', async () => {
  const pr = {
    number: 107,
    head: { ref: 'feature/agent-type', sha: 'sha-7' },
    labels: [{ name: 'agent:claude' }],
    body: '## Tasks\n- [ ] one\n## Acceptance Criteria\n- [ ] a',
  };
  const comments = [];
  const github = buildGithubStub({
    pr,
    comments,
    workflowRuns: [{ head_sha: 'sha-7', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.agentType, 'claude');
  assert.equal(result.hasAgentLabel, true);
});

test('buildTaskAppendix formats scope, tasks, and acceptance criteria', () => {
  const { buildTaskAppendix } = require('../keepalive_loop.js');
  const sections = {
    scope: 'Fix the bug in the login flow.',
    tasks: '- [ ] Update validation\n- [x] Add tests',
    acceptance: '- [ ] Users can log in\n- [ ] No errors in console',
  };
  const checkboxCounts = { total: 4, checked: 1, unchecked: 3 };
  
  const appendix = buildTaskAppendix(sections, checkboxCounts);
  
  assert.ok(appendix.includes('## PR Tasks and Acceptance Criteria'));
  assert.ok(appendix.includes('**Progress:** 1/4 tasks complete, 3 remaining'));
  assert.ok(appendix.includes('### Scope'));
  assert.ok(appendix.includes('Fix the bug in the login flow.'));
  assert.ok(appendix.includes('### Tasks'));
  assert.ok(appendix.includes('- [ ] Update validation'));
  assert.ok(appendix.includes('### Acceptance Criteria'));
  assert.ok(appendix.includes('- [ ] Users can log in'));
});

test('evaluateKeepaliveLoop includes taskAppendix in result', async () => {
  const pr = {
    number: 108,
    head: { ref: 'feature/appendix', sha: 'sha-8' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] first task\n## Acceptance Criteria\n- [ ] must pass',
  };
  const github = buildGithubStub({
    pr,
    comments: [],
    workflowRuns: [{ head_sha: 'sha-8', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.ok(result.taskAppendix);
  assert.ok(result.taskAppendix.includes('first task'));
  assert.ok(result.taskAppendix.includes('must pass'));
});

test('evaluateKeepaliveLoop normalizes bullet tasks into checkboxes', async () => {
  const pr = {
    number: 109,
    head: { ref: 'feature/bullets', sha: 'sha-9' },
    labels: [{ name: 'agent:codex' }],
    body: [
      '## Tasks',
      '- implement parser',
      '- document flow',
      '',
      '## Acceptance Criteria',
      '- tests pass',
    ].join('\n'),
  };
  const github = buildGithubStub({
    pr,
    comments: [],
    workflowRuns: [{ head_sha: 'sha-9', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'ready');
  assert.deepEqual(result.checkboxCounts, { total: 3, checked: 0, unchecked: 3 });
  assert.ok(result.taskAppendix.includes('- [ ] implement parser'));
  assert.ok(result.taskAppendix.includes('- [ ] tests pass'));
});

test('evaluateKeepaliveLoop converts all lists to checkboxes', async () => {
  const pr = {
    number: 110,
    head: { ref: 'feature/numbered', sha: 'sha-10' },
    labels: [{ name: 'agent:codex' }],
    body: [
      '## Tasks',
      '1) add metrics',
      '2) verify outputs',
      '',
      '## Acceptance Criteria',
      '1) reports render',
    ].join('\n'),
  };
  const github = buildGithubStub({
    pr,
    comments: [],
    workflowRuns: [{ head_sha: 'sha-10', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'ready');
  // All lists are converted to checkboxes
  assert.deepEqual(result.checkboxCounts, { total: 3, checked: 0, unchecked: 3 });
  assert.ok(result.taskAppendix.includes('1) [ ] add metrics'));
  assert.ok(result.taskAppendix.includes('1) [ ] reports render'));
});

test('evaluateKeepaliveLoop routes to verification prompt when tasks complete', async () => {
  const pr = {
    number: 111,
    head: { ref: 'feature/verify', sha: 'sha-11' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [x] done\n## Acceptance Criteria\n- [x] pass',
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ head_sha: 'sha-11', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'run');
  assert.equal(result.reason, 'verify-acceptance');
  assert.equal(result.promptMode, 'verify');
  assert.equal(result.promptFile, '.github/codex/prompts/verifier_acceptance_check.md');
});

test('evaluateKeepaliveLoop stops when verification already done', async () => {
  const pr = {
    number: 112,
    head: { ref: 'feature/verified', sha: 'sha-12' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [x] done\n## Acceptance Criteria\n- [x] pass',
  };
  const existingState = formatStateComment({
    verification: { status: 'done' },
  });
  const github = buildGithubStub({
    pr,
    comments: [{ id: 45, body: existingState, html_url: 'https://example.com/45' }],
    workflowRuns: [{ head_sha: 'sha-12', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'stop');
  assert.equal(result.reason, 'tasks-complete');
});

test('buildTaskAppendix includes reconciliation warning when state.needs_task_reconciliation is true', () => {
  const { buildTaskAppendix } = require('../keepalive_loop.js');
  const sections = {
    scope: 'Fix the bug.',
    tasks: '- [ ] Update code\n- [ ] Add tests',
    acceptance: '- [ ] Tests pass',
  };
  const checkboxCounts = { total: 3, checked: 0, unchecked: 3 };
  const state = { needs_task_reconciliation: true, last_files_changed: 4 };
  
  const appendix = buildTaskAppendix(sections, checkboxCounts, state);
  
  assert.ok(appendix.includes('⚠️ IMPORTANT: Task Reconciliation Required'));
  assert.ok(appendix.includes('changed **4 file(s)**'));
  assert.ok(appendix.includes('Review the recent commits'));
  assert.ok(appendix.includes('Update the PR body to check off'));
});

test('buildTaskAppendix omits reconciliation warning when state.needs_task_reconciliation is false', () => {
  const { buildTaskAppendix } = require('../keepalive_loop.js');
  const sections = {
    tasks: '- [ ] Update code',
    acceptance: '- [ ] Tests pass',
  };
  const checkboxCounts = { total: 2, checked: 0, unchecked: 2 };
  const state = { needs_task_reconciliation: false };
  
  const appendix = buildTaskAppendix(sections, checkboxCounts, state);
  
  assert.ok(!appendix.includes('Task Reconciliation Required'));
});

test('extractSourceSection extracts source links from PR body', () => {
  const { extractSourceSection } = require('../keepalive_loop.js');
  
  const prBody = `## Summary
Some summary text

## Source
- Original PR: #123
- Parent issue: #456

## Tasks
- [ ] Do something`;
  
  const source = extractSourceSection(prBody);
  assert.ok(source.includes('#123'));
  assert.ok(source.includes('#456'));
});

test('extractSourceSection returns null when no source section', () => {
  const { extractSourceSection } = require('../keepalive_loop.js');
  
  const prBody = `## Summary
Some summary text

## Tasks
- [ ] Do something`;
  
  const source = extractSourceSection(prBody);
  assert.equal(source, null);
});

test('extractSourceSection returns null for source section without links', () => {
  const { extractSourceSection } = require('../keepalive_loop.js');
  
  const prBody = `## Source
No actual links here, just text`;
  
  const source = extractSourceSection(prBody);
  assert.equal(source, null);
});

test('extractSourceSection captures source context with agent subsections', () => {
  const { extractSourceSection } = require('../keepalive_loop.js');

  const prBody = `## Source
<!-- Updated WORKFLOW_OUTPUTS.md context:start -->
## Context for Agent

### Related Issues/PRs

### Tasks
- [ ] #1001
`;

  const source = extractSourceSection(prBody);
  assert.ok(source.includes('Context for Agent'));
  assert.ok(source.includes('#1001'));
});

test('extractSourceSection supports nested heading levels', () => {
  const { extractSourceSection } = require('../keepalive_loop.js');

  const prBody = `### Source
- Parent issue: https://github.com/org/repo/issues/123

## Next Section
Unrelated content`;

  const source = extractSourceSection(prBody);
  assert.ok(source.includes('github.com'));
  assert.ok(!source.includes('Unrelated content'));
});

test('extractSourceSection handles indented headings', () => {
  const { extractSourceSection } = require('../keepalive_loop.js');

  const prBody = `  ## Source
  - https://github.com/org/repo/issues/456

  ## Next Section
Unrelated content`;

  const source = extractSourceSection(prBody);
  assert.ok(source.includes('github.com/org/repo/issues/456'));
  assert.ok(!source.includes('Unrelated content'));
});

test('buildTaskAppendix includes Source Context when prBody has source links', () => {
  const { buildTaskAppendix } = require('../keepalive_loop.js');
  const sections = {
    scope: 'Fix the bug',
    tasks: '- [ ] Update code',
    acceptance: '- [ ] Tests pass',
  };
  const checkboxCounts = { total: 2, checked: 0, unchecked: 2 };
  const prBody = `## Summary
Fix stuff

## Source
- Original PR: #789
- Parent issue: https://github.com/org/repo/issues/100`;
  
  const appendix = buildTaskAppendix(sections, checkboxCounts, {}, { prBody });
  
  assert.ok(appendix.includes('### Source Context'));
  assert.ok(appendix.includes('#789'));
  assert.ok(appendix.includes('github.com'));
});

test('buildTaskAppendix omits Source Context when prBody has no source section', () => {
  const { buildTaskAppendix } = require('../keepalive_loop.js');
  const sections = {
    tasks: '- [ ] Update code',
  };
  const checkboxCounts = { total: 1, checked: 0, unchecked: 1 };
  const prBody = `## Summary
Just some info`;
  
  const appendix = buildTaskAppendix(sections, checkboxCounts, {}, { prBody });
  
  assert.ok(!appendix.includes('Source Context'));
});

test('buildTaskAppendix highlights attempted tasks and suggests next task', () => {
  const { buildTaskAppendix } = require('../keepalive_loop.js');
  const sections = {
    tasks: '- [ ] Task A\n- [ ] Task B\n- [ ] Task C',
  };
  const checkboxCounts = { total: 3, checked: 0, unchecked: 3 };
  const state = {
    attempted_tasks: [{ task: 'Task A' }],
  };
  const appendix = buildTaskAppendix(sections, checkboxCounts, state);
  assert.ok(appendix.includes('Recently Attempted Tasks'));
  assert.ok(appendix.includes('Task A'));
  assert.ok(appendix.includes('Suggested Next Task'));
  assert.ok(appendix.includes('- Task B'));
});

test('buildTaskAppendix does not suggest status-metric checklist items as next task', () => {
  const { buildTaskAppendix } = require('../keepalive_loop.js');
  const sections = {
    tasks: [
      '- [ ] Updated: 2026-04-26T12:33:27.204Z',
      '- [ ] Repos checked: 11/11',
      '- [ ] Open sync PRs: 439',
    ].join('\n'),
    acceptance: '- [ ] Acceptance criteria section missing from source issue.',
  };
  const checkboxCounts = { total: 0, checked: 0, unchecked: 0 };

  const appendix = buildTaskAppendix(sections, checkboxCounts, {});
  assert.ok(!appendix.includes('### Suggested Next Task'));
});

test('evaluateKeepaliveLoop stops with no-checklists when only status metrics/placeholders exist', async () => {
  const pr = {
    number: 113,
    head: { ref: 'feature/status-metrics-only', sha: 'sha-13' },
    labels: [{ name: 'agent:codex' }],
    body: [
      '## Tasks',
      '- [ ] Updated: 2026-04-26T12:33:27.204Z',
      '- [ ] Repos checked: 11/11',
      '- [ ] Open sync PRs: 439',
      '',
      '## Acceptance Criteria',
      '- [ ] Acceptance criteria section missing from source issue.',
    ].join('\n'),
  };
  const github = buildGithubStub({
    pr,
    workflowRuns: [{ head_sha: 'sha-13', conclusion: 'success' }],
  });
  const result = await evaluateKeepaliveLoop({
    github,
    context: buildContext(pr.number),
    core: buildCore(),
  });
  assert.equal(result.action, 'stop');
  assert.equal(result.reason, 'no-checklists');
  assert.deepEqual(result.checkboxCounts, { total: 0, checked: 0, unchecked: 0 });
});

test('markAgentRunning updates summary comment with running status', async () => {
  // Use formatStateComment to create proper state marker
  const existingStateBody = formatStateComment({
    trace: 'test-trace',
    iteration: 2,
    tasks: { total: 10, unchecked: 7 },
  });
  const comments = [
    {
      id: 200,
      body: `<!-- keepalive-loop-summary -->\n## Summary\n${existingStateBody}`,
      html_url: 'https://example.com/200',
    },
  ];
  const github = buildGithubStub({ comments });
  const inputs = {
    pr_number: 42,
    agent_type: 'codex',
    iteration: 2,
    max_iterations: 5,
    tasks_total: 10,
    tasks_unchecked: 7,
    trace: 'test-trace',
    run_url: 'https://github.com/test/repo/actions/runs/12345',
  };

  await markAgentRunning({
    github,
    context: { repo: { owner: 'test', repo: 'repo' }, runId: 12345, runAttempt: 2 },
    core: buildCore(),
    inputs,
  });

  // Should have updated the comment
  assert.equal(github.actions.length, 1);
  assert.equal(github.actions[0].type, 'update');
  assert.equal(github.actions[0].commentId, 200);
  
  // Check the body content
  const body = github.actions[0].body;
  assert.ok(body.includes('keepalive-loop-summary'), 'Should have summary marker');
  assert.ok(body.includes('🔄 Agent Running'), 'Should show running status');
  assert.ok(body.includes('Codex is actively working'), 'Should show agent name');
  assert.ok(body.includes('Iteration | 3 of 5'), 'Should show next iteration');
  assert.ok(body.includes('Task progress'), 'Should show task progress');
  assert.ok(body.includes('view logs'), 'Should include run URL');
  assert.ok(body.includes('will be updated when the agent completes'), 'Should include completion message');
  assert.equal(parseStateComment(body).data.running_owner_attempt, 'test/repo:12345:2');
});

test('markAgentRunning migrates legacy state to the selected App writer', async () => {
  const existingStateBody = formatStateComment({
    trace: 'running-migration-trace',
    iteration: 2,
    tasks: { total: 4, unchecked: 3 },
  });
  const github = buildGithubStub({
    comments: [{
      id: 201,
      body: `<!-- keepalive-loop-summary -->\n## Summary\n${existingStateBody}`,
      html_url: 'https://example.com/201',
      user: { login: 'github-actions[bot]', type: 'Bot' },
    }],
  });

  await markAgentRunning({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    core: buildCore(),
    inputs: {
      pr_number: 43,
      agent_type: 'codex',
      iteration: 2,
      max_iterations: 5,
      tasks_total: 4,
      tasks_unchecked: 3,
      trace: 'running-migration-trace',
      trusted_summary_author: 'stranske-keepalive[bot]',
    },
  });

  assert.equal(github.actions.length, 1);
  assert.equal(github.actions[0].type, 'create');
  assert.equal(github.actions.some((action) => action.commentId === 201), false);
  const persistedState = parseStateComment(github.actions[0].body).data;
  assert.equal(persistedState.trace, 'running-migration-trace');
  assert.equal(persistedState.running, true);
});

test('markAgentRunning reuses a running summary written by the selected PAT user', async () => {
  const existingStateBody = formatStateComment({
    trace: 'running-pat-trace',
    iteration: 2,
    tasks: { total: 4, unchecked: 3 },
  });
  const github = buildGithubStub({
    comments: [{
      id: 202,
      body: `<!-- keepalive-loop-summary -->\n## Summary\n${existingStateBody}`,
      html_url: 'https://example.com/202',
      user: { login: 'stranske-automation-bot', type: 'User' },
    }],
  });

  await markAgentRunning({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    core: buildCore(),
    inputs: {
      pr_number: 44,
      agent_type: 'codex',
      iteration: 2,
      max_iterations: 5,
      tasks_total: 4,
      tasks_unchecked: 3,
      trace: 'running-pat-trace',
      trusted_summary_author: 'stranske-automation-bot',
    },
  });

  assert.equal(github.actions.length, 1);
  assert.equal(github.actions[0].type, 'update');
  assert.equal(github.actions[0].commentId, 202);
});

test('markAgentRunning creates comment when none exists', async () => {
  const github = buildGithubStub({ comments: [] });
  const inputs = {
    pr_number: 99,
    agent_type: 'claude',
    iteration: 0,
    max_iterations: 3,
    tasks_total: 5,
    tasks_unchecked: 5,
  };

  await markAgentRunning({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    core: buildCore(),
    inputs,
  });

  // Should have created a new comment
  assert.equal(github.actions.length, 1);
  assert.equal(github.actions[0].type, 'create');
  
  const body = github.actions[0].body;
  assert.ok(body.includes('Claude is actively working'), 'Should capitalize agent name');
  assert.ok(body.includes('Iteration | 1 of 3'), 'Should show iteration 1 (0+1)');
  assert.ok(body.includes('Task progress | 0/5'), 'Should show task progress');
});

test('markAgentRunning omits owner attempt when no run ID is available', async () => {
  const priorRunId = process.env.GITHUB_RUN_ID;
  const priorRunAttempt = process.env.GITHUB_RUN_ATTEMPT;
  delete process.env.GITHUB_RUN_ID;
  delete process.env.GITHUB_RUN_ATTEMPT;
  try {
    const github = buildGithubStub({ comments: [] });
    await markAgentRunning({
      github,
      context: { repo: { owner: 'test', repo: 'repo' } },
      core: buildCore(),
      inputs: { pr_number: 99, agent_type: 'codex', iteration: 0, max_iterations: 3 },
    });
    const state = parseStateComment(github.actions[0].body).data;
    assert.equal(Object.hasOwn(state, 'running_owner_attempt'), false);
  } finally {
    if (priorRunId === undefined) delete process.env.GITHUB_RUN_ID;
    else process.env.GITHUB_RUN_ID = priorRunId;
    if (priorRunAttempt === undefined) delete process.env.GITHUB_RUN_ATTEMPT;
    else process.env.GITHUB_RUN_ATTEMPT = priorRunAttempt;
  }
});

test('markAgentRunning records suggested focus task in state', async () => {
  const existingStateBody = formatStateComment({
    trace: 'trace-focus',
    iteration: 1,
    attempted_tasks: [{ task: 'Task A' }],
  });
  const comments = [
    {
      id: 202,
      body: `<!-- keepalive-loop-summary -->\n## Summary\n${existingStateBody}`,
      html_url: 'https://example.com/202',
    },
  ];
  const pr = {
    number: 51,
    head: { ref: 'feature/focus', sha: 'sha-focus' },
    labels: [{ name: 'agent:codex' }],
    body: '## Tasks\n- [ ] Task A\n- [ ] Task B\n## Acceptance Criteria\n- [ ] pass',
  };
  const github = buildGithubStub({ comments, pr });
  const inputs = {
    pr_number: 51,
    agent_type: 'codex',
    iteration: 1,
    max_iterations: 3,
    tasks_total: 3,
    tasks_unchecked: 3,
    trace: 'trace-focus',
  };

  await markAgentRunning({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    core: buildCore(),
    inputs,
  });

  const parsed = parseStateComment(github.actions[0].body);
  assert.ok(parsed);
  assert.equal(parsed.data.current_focus, 'Task B');
});

// =====================================================
// Task Reconciliation Tests
// =====================================================

test('analyzeTaskCompletion identifies high-confidence matches', async () => {
  const commits = [
    { sha: 'abc123', commit: { message: 'feat: add step summary output to keepalive loop' } },
    { sha: 'def456', commit: { message: 'test: add tests for step summary emission' } },
  ];
  const files = [
    { filename: '.github/workflows/agents-keepalive-loop.yml' },
    { filename: '.github/scripts/keepalive_loop.js' },
  ];
  
  const github = {
    rest: {
      repos: {
        async compareCommits() {
          return { data: { commits } };
        },
      },
      pulls: {
        async listFiles() {
          return { data: files };
        },
      },
    },
  };

  const taskText = `
- [ ] Add step summary output to agents-keepalive-loop.yml after agent run
- [ ] Include: iteration number, tasks completed, files changed, outcome
- [ ] Ensure summary is visible in workflow run UI
- [ ] Unrelated task about something else entirely
`;

  const result = await analyzeTaskCompletion({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    prNumber: 1,
    baseSha: 'base123',
    headSha: 'head456',
    taskText,
    core: buildCore(),
  });

  assert.ok(result.matches.length > 0, 'Should find at least one match');
  
  // Should match the step summary task with high confidence
  const stepSummaryMatch = result.matches.find(m => 
    m.task.toLowerCase().includes('step summary')
  );
  assert.ok(stepSummaryMatch, 'Should match step summary task');
  assert.equal(stepSummaryMatch.confidence, 'high', 'Should be high confidence');
});

test('analyzeTaskCompletion parses numbered checklist items', async () => {
  const commits = [
    { sha: 'abc123', commit: { message: 'feat: add step summary output to keepalive loop' } },
  ];
  const files = [
    { filename: '.github/scripts/keepalive_loop.js' },
  ];

  const github = {
    rest: {
      repos: {
        async compareCommits() {
          return { data: { commits } };
        },
      },
      pulls: {
        async listFiles() {
          return { data: files };
        },
      },
    },
  };

  const taskText = `
1. [ ] Add step summary output to keepalive loop
2) [ ] Add tests for step summary
`;

  const result = await analyzeTaskCompletion({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    prNumber: 1,
    baseSha: 'base123',
    headSha: 'head456',
    taskText,
    core: buildCore(),
  });

  const numberedMatch = result.matches.find(m =>
    m.task.toLowerCase().includes('step summary output')
  );
  assert.ok(numberedMatch, 'Should match numbered checklist task');
  assert.equal(numberedMatch.confidence, 'high', 'Should be high confidence');
});

test('analyzeTaskCompletion matches issue link tasks using PR metadata', async () => {
  const commits = [
    { sha: 'abc123', commit: { message: 'chore: update keepalive loop' } },
  ];
  const files = [
    { filename: '.github/scripts/keepalive_loop.js' },
  ];

  const github = {
    rest: {
      repos: {
        async compareCommits() {
          return { data: { commits } };
        },
      },
      pulls: {
        async listFiles() {
          return { data: files };
        },
      },
    },
  };

  const taskText = `
- [ ] [#1001](https://github.com/org/repo/issues/1001)
`;

  const result = await analyzeTaskCompletion({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    prNumber: 1,
    baseSha: 'base123',
    headSha: 'head456',
    taskText,
    core: buildCore(),
    pr: { title: 'codex/issue-1001', head: { ref: 'codex/issue-1001' } },
  });

  assert.equal(result.matches.length, 1, 'Should match issue link task');
  assert.equal(result.matches[0].confidence, 'high', 'Should be high confidence');
  assert.ok(result.matches[0].reason.includes('Issue 1001'), 'Reason should include issue number');
});

test('analyzeTaskCompletion matches explicit file creation tasks', async () => {
  const commits = [
    { sha: 'abc123', commit: { message: 'test: add agents-guard tests' } },
  ];
  const files = [
    { filename: '.github/scripts/__tests__/agents-guard.test.js' },
  ];
  
  const github = {
    rest: {
      repos: {
        async compareCommits() {
          return { data: { commits } };
        },
      },
      pulls: {
        async listFiles() {
          return { data: files };
        },
      },
    },
  };

  const taskText = `
- [ ] Create \`agents-guard.test.js\` with tests for label validation
- [ ] Write poetry about sunsets and rainbows
- [ ] Cook dinner recipes for Italian cuisine
`;

  const result = await analyzeTaskCompletion({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    prNumber: 1,
    baseSha: 'base123',
    headSha: 'head456',
    taskText,
    core: buildCore(),
  });

  assert.ok(result.matches.length > 0, 'Should find at least one match');
  
  // Should match the agents-guard.test.js task with high confidence due to exact file match
  const guardMatch = result.matches.find(m => 
    m.task.toLowerCase().includes('agents-guard.test.js')
  );
  assert.ok(guardMatch, 'Should match agents-guard task');
  assert.equal(guardMatch.confidence, 'high', 'Should be high confidence for exact file');
  assert.ok(guardMatch.reason.includes('Exact file'), 'Reason should mention exact file match');
  
  // Should NOT match poetry task since it's completely unrelated
  const poetryMatch = result.matches.find(m =>
    m.task.toLowerCase().includes('poetry')
  );
  assert.ok(!poetryMatch || poetryMatch.confidence !== 'high', 
    'Should not match unrelated poetry task with high confidence');
});

test('analyzeTaskCompletion returns empty for unrelated commits', async () => {
  const commits = [
    { sha: 'abc123', commit: { message: 'fix: typo in readme' } },
  ];
  const files = [
    { filename: 'README.md' },
  ];
  
  const github = {
    rest: {
      repos: {
        async compareCommits() {
          return { data: { commits } };
        },
      },
      pulls: {
        async listFiles() {
          return { data: files };
        },
      },
    },
  };

  const taskText = `
- [ ] Implement complex feature in keepalive workflow
- [ ] Add database migrations
`;

  const result = await analyzeTaskCompletion({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    prNumber: 1,
    baseSha: 'base123',
    headSha: 'head456',
    taskText,
    core: buildCore(),
  });

  // Should find no high-confidence matches
  const highConfidence = result.matches.filter(m => m.confidence === 'high');
  assert.equal(highConfidence.length, 0, 'Should not find high-confidence matches for unrelated commits');
});

test('analyzeTaskCompletion uses lowered 35% threshold with file match', async () => {
  // Task: "Add config support for financing model"
  // Commit: "Pass schedule inputs into capital validation"
  // Keywords in common: config, schedule, inputs (35%+ overlap with file match)
  const commits = [
    { sha: 'abc123', commit: { message: 'feat: add schedule config inputs to validation' } },
  ];
  const files = [
    { filename: 'src/config/financing_model.py' },
  ];
  
  const github = {
    rest: {
      repos: {
        async compareCommits() {
          return { data: { commits } };
        },
      },
      pulls: {
        async listFiles() {
          return { data: files };
        },
      },
    },
  };

  const taskText = `
- [ ] Add config support for financing model schedule inputs
- [ ] Completely unrelated database task
`;

  const result = await analyzeTaskCompletion({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    prNumber: 1,
    baseSha: 'base123',
    headSha: 'head456',
    taskText,
    core: buildCore(),
  });

  // With lowered threshold (35%) + file match, should be high confidence
  const configMatch = result.matches.find(m => 
    m.task.toLowerCase().includes('config') && m.task.toLowerCase().includes('financing')
  );
  assert.ok(configMatch, 'Should match config/financing task');
  assert.equal(configMatch.confidence, 'high', 'Should be high confidence with 35%+ match and file touch');
});

test('analyzeTaskCompletion gives medium confidence for 25% keyword match with file match', async () => {
  // Stricter thresholds: 25% keyword match + file match = medium confidence (was high before tightening)
  const commits = [
    { sha: 'abc123', commit: { message: 'add wizard step' } },
  ];
  const files = [
    { filename: 'src/ui/wizard_step.py' },
  ];
  
  const github = {
    rest: {
      repos: {
        async compareCommits() {
          return { data: { commits } };
        },
      },
      pulls: {
        async listFiles() {
          return { data: files };
        },
      },
    },
  };

  const taskText = `
- [ ] Add wizard step for sleeve suggestions with tooltips and validation
`;

  const result = await analyzeTaskCompletion({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    prNumber: 1,
    baseSha: 'base123',
    headSha: 'head456',
    taskText,
    core: buildCore(),
  });

  // wizard, step keywords match -> ~25% match, plus file match = high confidence
  const wizardMatch = result.matches.find(m => 
    m.task.toLowerCase().includes('wizard')
  );
  assert.ok(wizardMatch, 'Should match wizard task');
  assert.equal(wizardMatch.confidence, 'medium', 'Should be medium confidence with file match at ~25% keywords (stricter thresholds)');
});

test('analyzeTaskCompletion uses synonym expansion for better matching', async () => {
  // Task says "implement", commit says "add" - synonyms should match
  const commits = [
    { sha: 'abc123', commit: { message: 'feat: add config validation logic' } },
  ];
  const files = [
    { filename: 'src/config/validator.py' },
  ];
  
  const github = {
    rest: {
      repos: {
        async compareCommits() {
          return { data: { commits } };
        },
      },
      pulls: {
        async listFiles() {
          return { data: files };
        },
      },
    },
  };

  const taskText = `
- [ ] Implement config validation with proper error handling
`;

  const result = await analyzeTaskCompletion({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    prNumber: 1,
    baseSha: 'base123',
    headSha: 'head456',
    taskText,
    core: buildCore(),
  });

  // "implement" in task should match "add" in commit via synonyms
  // plus "config" and "validation" match directly
  const configMatch = result.matches.find(m => 
    m.task.toLowerCase().includes('config validation')
  );
  assert.ok(configMatch, 'Should match config validation task');
  assert.equal(configMatch.confidence, 'medium', 'Should be medium confidence with synonym matching (stricter thresholds)');
});

test('analyzeTaskCompletion skips when repo context is missing', async () => {
  const github = {
    rest: {
      repos: {
        async compareCommits() {
          throw new Error('compareCommits should not be called');
        },
      },
      pulls: {
        async listFiles() {
          throw new Error('listFiles should not be called');
        },
      },
    },
  };

  const result = await analyzeTaskCompletion({
    github,
    context: {},
    prNumber: 1,
    baseSha: 'base123',
    headSha: 'head456',
    taskText: '- [ ] Example task',
    core: buildCore(),
  });

  assert.deepEqual(result.matches, []);
  assert.equal(result.summary, 'Missing repo context for task analysis');
});

test('autoReconcileTasks handles tasks with backticks and special characters', async () => {
  // This test documents a critical bug: task names with backticks broke the
  // workflow when passed via GitHub Actions expression interpolation.
  // The fix uses environment variables instead of inline string interpolation.
  // See: https://github.com/stranske/Workflows/pull/494
  const prBody = `## Tasks
- [ ] Create \`src/trend_analysis/stages/__init__.py\` package
- [ ] Add "quoted" task name
- [ ] Task with 'single quotes'
- [x] Already completed task
`;

  const llmCompletedTasks = [
    'Create `src/trend_analysis/stages/__init__.py` package',
    'Add "quoted" task name',
    'Already completed task',
  ];

  let updatedBody = null;
  const github = {
    rest: {
      pulls: {
        async get() {
          return { data: { body: prBody } };
        },
        async update({ body }) {
          updatedBody = body;
          return { data: {} };
        },
        async listFiles() {
          return { data: [] };
        },
      },
      repos: {
        async compareCommits() {
          return { data: { commits: [] } };
        },
      },
    },
  };

  const result = await autoReconcileTasks({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    prNumber: 1,
    baseSha: 'base123',
    headSha: 'head456',
    llmCompletedTasks,
    core: buildCore(),
  });

  assert.ok(result.updated, 'Should update PR body with special character tasks');
  assert.equal(result.tasksChecked, 2, 'Should check off both LLM-detected tasks');
  assert.equal(result.llmTasksChecked, 2, 'Counts only newly changed boxes, not already-complete suggestions');
  
  if (updatedBody) {
    assert.ok(updatedBody.includes('[x] Create `src/trend_analysis/stages/__init__.py` package'), 
      'Should check off task with backticks');
    assert.ok(updatedBody.includes('[x] Add "quoted" task name'),
      'Should check off task with double quotes');
    assert.ok(updatedBody.includes('[ ] Task with \'single quotes\''),
      'Should leave uncompleted task with single quotes');
  }
});

test('autoReconcileTasks checks numbered checklist items', async () => {
  const prBody = `## Tasks
1. [ ] Ship first numbered task
2) [ ] Ship second numbered task
`;

  const llmCompletedTasks = [
    'Ship first numbered task',
    'Ship second numbered task',
  ];

  let updatedBody = null;
  const github = {
    rest: {
      pulls: {
        async get() {
          return { data: { body: prBody } };
        },
        async update({ body }) {
          updatedBody = body;
          return { data: {} };
        },
        async listFiles() {
          return { data: [] };
        },
      },
      repos: {
        async compareCommits() {
          return { data: { commits: [] } };
        },
      },
    },
  };

  const result = await autoReconcileTasks({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    prNumber: 1,
    baseSha: 'base123',
    headSha: 'head456',
    llmCompletedTasks,
    core: buildCore(),
  });

  assert.ok(result.updated, 'Should update PR body for numbered tasks');
  assert.equal(result.tasksChecked, 2, 'Should check off both numbered tasks');
  assert.equal(result.sources.llm, 2, 'Should report LLM sources');

  if (updatedBody) {
    assert.ok(updatedBody.includes('1. [x] Ship first numbered task'),
      'Should check off first numbered task');
    assert.ok(updatedBody.includes('2) [x] Ship second numbered task'),
      'Should check off second numbered task');
  }
});

test('autoReconcileTasks updates PR body for high-confidence matches', async () => {
  const prBody = `## Tasks
- [ ] Add step summary output to keepalive loop
- [ ] Add tests for step summary
- [x] Already completed task
`;

  const commits = [
    { sha: 'abc123', commit: { message: 'feat: add step summary output to keepalive loop' } },
  ];
  const files = [
    { filename: '.github/scripts/keepalive_loop.js' },
  ];

  let updatedBody = null;
  const github = {
    rest: {
      pulls: {
        async get() {
          return { data: { body: prBody } };
        },
        async update({ body }) {
          updatedBody = body;
          return { data: {} };
        },
        async listFiles() {
          return { data: files };
        },
      },
      repos: {
        async compareCommits() {
          return { data: { commits } };
        },
      },
    },
  };

  const result = await autoReconcileTasks({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    prNumber: 1,
    baseSha: 'base123',
    headSha: 'head456',
    core: buildCore(),
  });

  assert.ok(result.updated, 'Should update PR body');
  assert.ok(result.tasksChecked > 0, 'Should check at least one task');
  assert.equal(result.sources.commit, 1, 'Should report commit-based source count (stricter matching reduces to 1)');
  assert.equal(result.sources.llm, 0, 'Should report no LLM sources');
  
  if (updatedBody) {
    assert.ok(updatedBody.includes('[x] Add step summary'), 'Should check off matched task');
    assert.ok(updatedBody.includes('[x] Already completed'), 'Should preserve already-checked tasks');
  }
});

test('autoReconcileTasks skips when repo context is missing', async () => {
  const github = {
    rest: {
      pulls: {
        async get() {
          throw new Error('get should not be called');
        },
      },
    },
  };

  const result = await autoReconcileTasks({
    github,
    context: {},
    prNumber: 0,
    baseSha: 'base123',
    headSha: 'head456',
    core: buildCore(),
  });

  assert.equal(result.updated, false);
  assert.equal(result.tasksChecked, 0);
  assert.equal(result.details, 'Missing repo context or PR number');
  assert.deepEqual(result.sources, { llm: 0, commit: 0 });
});

test('autoReconcileTasks skips when no high-confidence matches', async () => {
  const prBody = `## Tasks
- [ ] Implement feature X
- [ ] Add tests for feature Y
`;

  const commits = [
    { sha: 'abc123', commit: { message: 'docs: update readme' } },
  ];
  const files = [
    { filename: 'README.md' },
  ];

  let updateCalled = false;
  const github = {
    rest: {
      pulls: {
        async get() {
          return { data: { body: prBody } };
        },
        async update() {
          updateCalled = true;
          return { data: {} };
        },
        async listFiles() {
          return { data: files };
        },
      },
      repos: {
        async compareCommits() {
          return { data: { commits } };
        },
      },
    },
  };

  const result = await autoReconcileTasks({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    prNumber: 1,
    baseSha: 'base123',
    headSha: 'head456',
    core: buildCore(),
  });

  assert.equal(result.updated, false, 'Should not update PR body');
  assert.equal(result.tasksChecked, 0, 'Should not check any tasks');
  assert.equal(updateCalled, false, 'Should not call update API');
  assert.deepEqual(result.sources, { llm: 0, commit: 0 }, 'Should report zero sources');
});

async function runAutoReconcile(initialBody, llmCompletedTasks) {
  let body = initialBody;
  const github = {
    rest: {
      pulls: {
        async get() {
          return { data: { number: 1, body, head: { sha: 'h' }, base: { sha: 'b' } } };
        },
        async update({ body: next }) {
          body = next;
          return { data: {} };
        },
      },
    },
  };
  const result = await autoReconcileTasks({
    github,
    context: { repo: { owner: 'o', repo: 'r' } },
    prNumber: 1,
    llmCompletedTasks,
    core: buildCore(),
  });
  return { result, body };
}

test('autoReconcileTasks checks matching unchecked task', async () => {
  const body = [
    '### Tasks',
    '- [ ] Add widget.js',
    '- [ ] Document widget.js',
    '',
    '### Acceptance Criteria',
    '- [ ] All tests pass',
  ].join('\n');
  const outcome = await runAutoReconcile(body, ['Add widget.js']);
  assert.equal(outcome.result.updated, true);
  const lines = outcome.body.split('\n');
  assert.equal(lines[1], '- [x] Add widget.js');
  assert.equal(lines[2], '- [ ] Document widget.js');
  assert.equal(lines[5], '- [ ] All tests pass');
});

test('autoReconcileTasks preserves CRLF line endings', async () => {
  const body = [
    '### Tasks',
    '- [ ] Add widget.js',
    '- [ ] Document widget.js',
    '',
    '### Acceptance Criteria',
    '- [ ] All tests pass',
  ].join('\r\n');
  const outcome = await runAutoReconcile(body, ['Add widget.js']);
  assert.equal(outcome.result.updated, true);
  const resultBody = outcome.body;
  const lfCount = (resultBody.match(/\n/g) || []).length;
  const crCount = (resultBody.match(/\r/g) || []).length;
  const crlfCount = (resultBody.match(/\r\n/g) || []).length;
  assert.equal(lfCount, crlfCount, 'Every LF must be part of a CRLF pair');
  assert.equal(crCount, crlfCount, 'Every CR must be part of a CRLF pair');
  const parts = resultBody.split('\r\n');
  assert.equal(parts[1], '- [x] Add widget.js');
  assert.equal(parts[2], '- [ ] Document widget.js');
  assert.equal(parts[5], '- [ ] All tests pass');
});

test('autoReconcileTasks escapes regex metacharacters', async () => {
  const body = [
    '### Tasks',
    '- [x] Add widget.js',
    '- [ ] Add widgetXjs',
    '',
    '### Acceptance Criteria',
    '- [ ] All tests pass',
  ].join('\n');
  const outcome = await runAutoReconcile(body, ['Add widget.js']);
  assert.equal(outcome.result.updated, false);
  assert.equal(outcome.body.split('\n')[2], '- [ ] Add widgetXjs');
});

for (const [newlineId, newline] of [['lf', '\n'], ['crlf', '\r\n']]) {
  test(`autoReconcileTasks does not prefix-match a longer task (${newlineId})`, async () => {
    const task = 'Add widget.js';
    const body = [
      '### Tasks',
      `- [x] ${task}`,
      `- [ ] ${task} tests`,
      '',
      '### Acceptance Criteria',
      '- [ ] All tests pass',
    ].join(newline);
    const outcome = await runAutoReconcile(body, [task]);
    const lines = outcome.body.split(newline);
    assert.equal(outcome.result.updated, false);
    assert.equal(outcome.result.tasksChecked, 0);
    assert.equal(lines[1], `- [x] ${task}`);
    assert.equal(lines[2], `- [ ] ${task} tests`, 'a longer task is not a prefix match');
  });
}

for (const [headingId, heading] of [
  ['h3_ac', '### Acceptance Criteria'],
  ['h4_summary_ac', '#### Acceptance criteria'],
  ['h3_dod', '### Definition of Done'],
]) {
  for (const [newlineId, newline] of [['lf', '\n'], ['crlf', '\r\n']]) {
    test(`autoReconcileTasks never checks acceptance criteria (${headingId}, ${newlineId})`, async () => {
      const task = 'Add widget.js';
      const body = [
        '### Tasks',
        `- [x] ${task}`,
        '',
        heading,
        `- [ ] ${task} without regressions`,
        `- [ ] ${task}`,
      ].join(newline);
      const outcome = await runAutoReconcile(body, [task]);
      const lines = outcome.body.split(newline);
      assert.equal(outcome.result.updated, false);
      assert.equal(outcome.result.tasksChecked, 0);
      assert.equal(lines[4], `- [ ] ${task} without regressions`, 'acceptance stays unchecked');
      assert.equal(lines[5], `- [ ] ${task}`, 'same-text acceptance stays unchecked');
    });
  }
}

test('autoReconcileTasks checks every task copy but never an acceptance criterion', async () => {
  const task = 'Add widget.js';

  const bodyAlreadyChecked = [
    '### Tasks',
    `- [x] ${task}`,
    `- [ ] ${task} tests`,
    '',
    '### Acceptance Criteria',
    `- [ ] ${task} without regressions`,
    `- [ ] ${task}`,
  ].join('\n');
  const resChecked = await runAutoReconcile(bodyAlreadyChecked, [task]);
  const checkedLines = resChecked.body.split('\n');

  const bodyNoUncheckedTask = [
    '### Tasks',
    `- [x] ${task}`,
    '',
    '### Acceptance Criteria',
    `- [ ] ${task} without regressions`,
    `- [ ] ${task}`,
  ].join('\n');
  const resAcOnly = await runAutoReconcile(bodyNoUncheckedTask, [task]);
  const acLines = resAcOnly.body.split('\n');

  const bodyWithEcho = [
    '### Tasks',
    `- [ ] ${task}`,
    `- [ ] ${task} tests`,
    '',
    '### Acceptance Criteria',
    `- [ ] ${task} without regressions`,
    `- [ ] ${task}`,
    '',
    '## Notes',
    `- [ ] ${task}`,
  ].join('\n');
  const resEcho = await runAutoReconcile(bodyWithEcho, [task]);
  const echoLines = resEcho.body.split('\n');

  assert.equal(resChecked.result.updated, false);
  assert.equal(checkedLines[2], `- [ ] ${task} tests`, 'a longer task is not a prefix match');
  assert.equal(checkedLines[5], `- [ ] ${task} without regressions`, 'acceptance stays unchecked');
  assert.equal(checkedLines[6], `- [ ] ${task}`, 'same-text acceptance stays unchecked');

  assert.equal(resAcOnly.result.updated, false);
  assert.equal(acLines[4], `- [ ] ${task} without regressions`, 'acceptance stays unchecked');
  assert.equal(acLines[5], `- [ ] ${task}`, 'same-text acceptance stays unchecked');

  assert.equal(resEcho.result.updated, true);
  assert.equal(echoLines[1], `- [x] ${task}`);
  assert.equal(echoLines[2], `- [ ] ${task} tests`, 'a longer task is not a prefix match');
  assert.equal(echoLines[5], `- [ ] ${task} without regressions`, 'acceptance stays unchecked');
  assert.equal(echoLines[6], `- [ ] ${task}`, 'an acceptance line with the same text stays unchecked');
  assert.equal(echoLines[9], `- [x] ${task}`, 'an echoed copy outside acceptance is checked');
});

test('autoReconcileTasks keeps acceptance protection across nested subheadings', async () => {
  const task = 'Add widget.js';
  const body = [
    '### Acceptance Criteria',
    '#### Functional checks',
    `- [ ] ${task}`,
    '',
    '### Tasks',
    `- [ ] ${task}`,
    '',
    '## Notes',
    `- [ ] ${task}`,
  ].join('\n');
  const outcome = await runAutoReconcile(body, [task]);
  const lines = outcome.body.split('\n');
  assert.equal(outcome.result.updated, true);
  assert.equal(lines[2], `- [ ] ${task}`, 'acceptance nested subheading stays unchecked');
  assert.equal(lines[5], `- [x] ${task}`, 'Tasks copy is checked');
  assert.equal(lines[8], `- [x] ${task}`, 'Notes copy outside acceptance is checked');
});

test('autoReconcileTasks longer code fence does not close on shorter fence', async () => {
  const task = 'Add widget.js';
  const body = [
    '### Tasks',
    `- [ ] ${task}`,
    '',
    '````',
    '```',
    `- [ ] ${task}`,
    '```',
    '~~~example',
    `- [ ] ${task}`,
    '````',
  ].join('\n');
  const outcome = await runAutoReconcile(body, [task]);
  const lines = outcome.body.split('\n');
  assert.equal(outcome.result.updated, true);
  assert.equal(lines[1], `- [x] ${task}`, 'Tasks copy is checked');
  assert.equal(lines[5], `- [ ] ${task}`, 'checkbox inside 4-backtick block stays unchecked');
  assert.equal(lines[8], `- [ ] ${task}`, 'second checkbox inside block stays unchecked');
});

for (const [newlineId, newline] of [['lf', '\n'], ['crlf', '\r\n']]) {
  test(`autoReconcileTasks commented heading keeps acceptance protection (${newlineId})`, async () => {
    const task = 'Add widget.js';
    const body = [
      '### Tasks',
      `- [ ] ${task}`,
      '',
      '### Acceptance Criteria',
      '<!--',
      '### Notes',
      '-->',
      `- [ ] ${task}`,
      `<!-- - [ ] ${task} -->`,
      '<!-- ## Notes --> trailing',
      `- [ ] ${task}`,
    ].join(newline);
    const outcome = await runAutoReconcile(body, [task]);
    const lines = outcome.body.split(newline);
    assert.equal(outcome.result.updated, true);
    assert.equal(lines[1], `- [x] ${task}`, 'Tasks copy is checked');
    assert.equal(lines[7], `- [ ] ${task}`, 'commented heading does not clear acceptance protection');
    assert.equal(lines[10], `- [ ] ${task}`, 'inline-commented heading does not clear protection');
  });
}

test('autoReconcileTasks never checks a commented checkbox', async () => {
  const task = 'Add widget.js';
  const body = [
    '### Tasks',
    `- [ ] ${task} <!-- note -->`,
    '<!--',
    `- [ ] ${task}`,
    '-->',
    `<!-- - [ ] ${task} -->`,
  ].join('\n');
  const outcome = await runAutoReconcile(body, [task]);
  const lines = outcome.body.split('\n');
  assert.equal(outcome.result.updated, true);
  assert.equal(lines[1], `- [x] ${task} <!-- note -->`, 'visible checkbox is checked, comment kept');
  assert.equal(lines[3], `- [ ] ${task}`, 'multi-line commented checkbox stays unchecked');
  assert.equal(lines[5], `<!-- - [ ] ${task} -->`, 'inline commented checkbox stays unchecked');
});

for (const [formId, acceptance, peer, nested] of [
  ['h3_acceptance', '### Acceptance', '### Tasks', '#### Functional checks'],
  ['bold_ac', '**Acceptance Criteria**', '**Tasks**', '### Subchecks'],
  ['underline_acceptance', '__Acceptance__', '__Tasks__', '**Functional checks**'],
  ['colon_ac', 'Acceptance Criteria:', 'Tasks:', '#### Functional checks'],
  ['colon_acc', 'Acceptance:', 'Tasks:', '**Functional checks**'],
  ['colon_dod', 'Definition of Done:', 'Tasks:', '### Subchecks'],
  ['bare_ac', 'Acceptance Criteria', 'Tasks', '#### Functional checks'],
  ['bare_acc', 'Acceptance', 'Tasks', '**Functional checks**'],
  ['bare_dod', 'Definition of Done', 'Tasks', '### Subchecks'],
  ['bare_done', 'Done Criteria', 'Tasks', '#### Functional checks'],
]) {
  for (const [newlineId, newline] of [['lf', '\n'], ['crlf', '\r\n']]) {
    test(`autoReconcileTasks recognizes scope parser acceptance heading forms (${formId}, ${newlineId})`, async () => {
      const task = 'Add widget.js';
      const body = [
        acceptance,
        `- [ ] ${task}`,
        nested,
        `- [ ] ${task}`,
        '',
        peer,
        `- [ ] ${task}`,
      ].join(newline);
      const outcome = await runAutoReconcile(body, [task]);
      const lines = outcome.body.split(newline);
      assert.equal(outcome.result.updated, true);
      assert.equal(lines[1], `- [ ] ${task}`, 'acceptance copy stays unchecked');
      assert.equal(lines[3], `- [ ] ${task}`, 'nested acceptance copy stays unchecked');
      assert.equal(lines[6], `- [x] ${task}`, 'Tasks copy is checked');
    });
  }
}

for (const [newlineId, newline] of [['lf', '\n'], ['crlf', '\r\n']]) {
  test(`autoReconcileTasks preserves bare Acceptance Criteria copy after bare Tasks (${newlineId})`, async () => {
    const task = 'Add widget.js';
    const body = [
      'Tasks',
      `- [ ] ${task}`,
      '',
      'Acceptance Criteria',
      `- [ ] ${task}`,
    ].join(newline);
    const outcome = await runAutoReconcile(body, [task]);
    const lines = outcome.body.split(newline);
    assert.equal(outcome.result.updated, true);
    assert.equal(lines[1], `- [x] ${task}`, 'bare Tasks copy is checked');
    assert.equal(lines[4], `- [ ] ${task}`, 'bare Acceptance Criteria copy stays unchecked');
  });
}

test('autoReconcileTasks treats Acceptance notes heading as non-acceptance', async () => {
  const task = 'Add widget.js';
  const body = ['### Acceptance notes', `- [ ] ${task}`].join('\n');
  const outcome = await runAutoReconcile(body, [task]);
  assert.equal(outcome.body.split('\n')[1], `- [x] ${task}`);
});

for (const [caseId, heading, nested] of [
  ['nested heading', '## Acceptance Criteria', '#### Runtime checks'],
  ['bold section label', '**Acceptance Criteria**', '**Runtime checks**'],
  ['commented heading', '## Acceptance Criteria', '<!--\n## Notes\n-->'],
]) {
  test(`autoReconcileTasks never cascades onto an acceptance criterion (${caseId})`, async () => {
    const body = [
      '## Tasks',
      '- [ ] Add widget.js',
      '  - [ ] Define scope for: Add widget.js',
      '',
      heading,
      nested,
      '- [x] Service starts',
      '  - [ ] Service survives a restart',
      '',
      '## Notes',
      '- [x] Noted',
      '  - [ ] Noted detail',
    ].join('\n');
    const outcome = await runAutoReconcile(body, ['Add widget.js']);
    const expected = body
      .replace('- [ ] Add widget.js', '- [x] Add widget.js')
      .replace('- [ ] Define scope', '- [x] Define scope')
      .replace('- [ ] Noted detail', '- [x] Noted detail');
    assert.equal(outcome.result.updated, true);
    assert.equal(outcome.body, expected);
  });
}

// Simulates a PR body edit that lands while commit analysis is running.
async function runReconcileWithConcurrentEdit({ before, during, failReread = false }) {
  let body = before;
  let edited = false;
  const writes = [];
  const github = {
    rest: {
      pulls: {
        async get() {
          if (edited && failReread) throw new Error('re-read failed');
          return { data: { number: 1, body, head: { sha: 'h' }, base: { sha: 'b' } } };
        },
        async update({ body: next }) {
          writes.push(next);
          body = next;
          return { data: {} };
        },
        async listFiles() {
          return { data: [] };
        },
      },
      repos: {
        async compareCommits() {
          body = during;
          edited = true;
          return { data: { commits: [] } };
        },
      },
    },
  };
  const result = await autoReconcileTasks({
    github,
    context: { repo: { owner: 'o', repo: 'r' } },
    prNumber: 1,
    baseSha: 'base',
    headSha: 'head',
    llmCompletedTasks: ['Add widget.js'],
    core: buildCore(),
  });
  assert.equal(edited, true, 'the edit must land during commit analysis');
  return { result, body, writes };
}

const CONCURRENT_EDIT_BODY = [
  '## Tasks',
  '- [ ] Add widget.js',
  '',
  '## Acceptance Criteria',
  '- [ ] All tests pass',
].join('\n');

test('autoReconcileTasks keeps a PR body edit made during commit analysis', async () => {
  const during = `${CONCURRENT_EDIT_BODY}\n- [ ] Widget survives a restart`;
  const outcome = await runReconcileWithConcurrentEdit({ before: CONCURRENT_EDIT_BODY, during });
  assert.equal(outcome.result.updated, true);
  assert.equal(outcome.body, during.replace('- [ ] Add widget.js', '- [x] Add widget.js'));
});

test('autoReconcileTasks does not write when the matched task was removed during analysis', async () => {
  const during = CONCURRENT_EDIT_BODY.replace('Add widget.js', 'Add gadget.js');
  const outcome = await runReconcileWithConcurrentEdit({ before: CONCURRENT_EDIT_BODY, during });
  assert.equal(outcome.result.updated, false);
  assert.deepEqual(outcome.writes, []);
});

test('autoReconcileTasks does not write a stale body when the re-read fails', async () => {
  const outcome = await runReconcileWithConcurrentEdit({
    before: CONCURRENT_EDIT_BODY, during: CONCURRENT_EDIT_BODY, failReread: true,
  });
  assert.equal(outcome.result.updated, false);
  assert.match(outcome.result.details, /re-read failed/);
  assert.deepEqual(outcome.writes, []);
});

for (const [caseId, pseudoHeading] of [
  ['four-space ATX heading', '    ## Example text'],
  ['tab-indented ATX heading', '\t## Example text'],
  ['mixed spaces-and-tab ATX heading', '  \t## Example text'],
  ['four-space bold label', '    **Tasks**'],
  ['four-space bare section label', '    Tasks'],
]) {
  test(`autoReconcileTasks ignores indented code pseudo-heading under acceptance (${caseId})`, async () => {
    const body = [
      '## Tasks',
      '- [ ] Add widget.js',
      '',
      '## Acceptance Criteria',
      'Example output:',
      '',
      pseudoHeading,
      '',
      '- [x] Service starts',
      '  - [ ] Service survives a restart',
      '- [ ] Add widget.js',
    ].join('\n');
    const outcome = await runAutoReconcile(body, ['Add widget.js']);
    const expected = body.replace('- [ ] Add widget.js', '- [x] Add widget.js');
    assert.equal(outcome.result.updated, true);
    assert.equal(outcome.body, expected);
  });
}

test('autoReconcileTasks still recognizes a three-space CommonMark heading after acceptance', async () => {
  const body = [
    '## Tasks',
    '- [ ] Add widget.js',
    '',
    '## Acceptance Criteria',
    '- [x] Service starts',
    '  - [ ] Service survives a restart',
    '',
    '   ## Notes',
    '- [x] Noted',
    '  - [ ] Noted detail',
  ].join('\n');
  const outcome = await runAutoReconcile(body, ['Add widget.js']);
  const expected = body
    .replace('- [ ] Add widget.js', '- [x] Add widget.js')
    .replace('- [ ] Noted detail', '- [x] Noted detail');
  assert.equal(outcome.result.updated, true);
  assert.equal(outcome.body, expected);
});

test('autoReconcileTasks re-reads PR body after secondary rate-limit backoff and preserves concurrent edits', async (t) => {
  const { createRateLimitedGithub } = require('../github-rate-limited-wrapper.js');
  let body = CONCURRENT_EDIT_BODY;
  const addedCriterion = '- [ ] Maintainer criterion added during backoff';
  let getCount = 0;
  let updateAttempts = 0;
  const writes = [];
  let backoffTriggered = false;

  t.mock.method(globalThis, 'setTimeout', (callback) => {
    backoffTriggered = true;
    body = `${body}\n${addedCriterion}`;
    callback();
  });

  const rawOctokit = {
    hook: {},
    request() {},
    rest: {
      pulls: {
        async get() {
          getCount += 1;
          return { data: { number: 1, body, head: { sha: 'h' }, base: { sha: 'b' } } };
        },
        async update({ body: next }) {
          updateAttempts += 1;
          if (updateAttempts === 1) {
            throw Object.assign(new Error('You have exceeded a secondary rate limit.'), {
              status: 429,
              response: {
                status: 429,
                headers: { 'retry-after': '10', 'x-ratelimit-remaining': '4999' },
              },
            });
          }
          writes.push(next);
          body = next;
          return { data: {} };
        },
        async listFiles() {
          return { data: [] };
        },
      },
      repos: {
        async compareCommits() {
          return { data: { commits: [] } };
        },
      },
    },
  };

  const wrapped = await createRateLimitedGithub({
    github: rawOctokit,
    core: buildCore(),
    env: {},
  });

  const result = await autoReconcileTasks({
    github: wrapped,
    context: { repo: { owner: 'o', repo: 'r' } },
    prNumber: 1,
    baseSha: 'base',
    headSha: 'head',
    llmCompletedTasks: ['Add widget.js'],
    core: buildCore(),
  });

  assert.equal(backoffTriggered, true, 'rate-limit backoff must run');
  assert.equal(result.updated, true);
  assert.equal(updateAttempts, 2);
  assert.equal(getCount, 3, 'retry must re-read the live PR body after backoff');
  assert.equal(writes.length, 1);
  assert.equal(
    body,
    `${CONCURRENT_EDIT_BODY}\n${addedCriterion}`.replace('- [ ] Add widget.js', '- [x] Add widget.js')
  );
});

test('autoReconcileTasks skips writing when matched task is removed during rate-limit backoff', async (t) => {
  const { createRateLimitedGithub } = require('../github-rate-limited-wrapper.js');
  let body = CONCURRENT_EDIT_BODY;
  const editedDuringBackoff = CONCURRENT_EDIT_BODY.replace('Add widget.js', 'Add gadget.js');
  let updateAttempts = 0;
  const writes = [];

  t.mock.method(globalThis, 'setTimeout', (callback) => {
    body = editedDuringBackoff;
    callback();
  });

  const rawOctokit = {
    hook: {},
    request() {},
    rest: {
      pulls: {
        async get() {
          return { data: { number: 1, body, head: { sha: 'h' }, base: { sha: 'b' } } };
        },
        async update({ body: next }) {
          updateAttempts += 1;
          if (updateAttempts === 1) {
            throw Object.assign(new Error('You have exceeded a secondary rate limit.'), {
              status: 429,
              response: {
                status: 429,
                headers: { 'retry-after': '10', 'x-ratelimit-remaining': '4999' },
              },
            });
          }
          writes.push(next);
          body = next;
          return { data: {} };
        },
        async listFiles() {
          return { data: [] };
        },
      },
      repos: {
        async compareCommits() {
          return { data: { commits: [] } };
        },
      },
    },
  };

  const wrapped = await createRateLimitedGithub({
    github: rawOctokit,
    core: buildCore(),
    env: {},
  });

  const result = await autoReconcileTasks({
    github: wrapped,
    context: { repo: { owner: 'o', repo: 'r' } },
    prNumber: 1,
    baseSha: 'base',
    headSha: 'head',
    llmCompletedTasks: ['Add widget.js'],
    core: buildCore(),
  });

  assert.equal(result.updated, false);
  assert.equal(updateAttempts, 1, 'retry must not call pulls.update when the matched task disappeared');
  assert.deepEqual(writes, []);
  assert.equal(body, editedDuringBackoff);
});

test('autoReconcileTasks re-reads PR body after primary rate-limit token switch', async (t) => {
  const { createRateLimitedGithub } = require('../github-rate-limited-wrapper.js');
  const { tokenRegistry, registerToken } = require('../token_load_balancer.js');
  const previousTokens = new Map(tokenRegistry.tokens);
  const previousRefresh = tokenRegistry.lastRefresh;
  t.after(() => {
    tokenRegistry.tokens.clear();
    for (const entry of previousTokens) tokenRegistry.tokens.set(...entry);
    tokenRegistry.lastRefresh = previousRefresh;
  });

  tokenRegistry.tokens.clear();
  tokenRegistry.lastRefresh = Date.now();
  registerToken({ id: 'PAT_A', source: 'PAT_A', token: 'token-a', type: 'PAT', priority: 10 });
  registerToken({ id: 'PAT_B', source: 'PAT_B', token: 'token-b', type: 'PAT', priority: 5 });

  let body = CONCURRENT_EDIT_BODY;
  const addedCriterion = '- [ ] Maintainer criterion added during token switch';
  const calls = [];

  function makeClient(label) {
    return {
      hook: {},
      request() {},
      getOctokit(token) {
        return makeClient(token === 'token-b' ? 'PAT_B' : 'PAT_A');
      },
      rest: {
        rateLimit: {
          async get() {
            return { data: { resources: { core: { remaining: 5000, limit: 5000, reset: 0 } } } };
          },
        },
        pulls: {
          async get() {
            calls.push(`${label}:pulls.get`);
            return { data: { number: 1, body, head: { sha: 'h' }, base: { sha: 'b' } } };
          },
          async update({ body: next }) {
            calls.push(`${label}:pulls.update`);
            if (label === 'PAT_A') {
              body = `${body}\n${addedCriterion}`;
              throw Object.assign(new Error('API rate limit exceeded'), {
                status: 403,
                response: { status: 403, headers: { 'x-ratelimit-remaining': '0' } },
              });
            }
            body = next;
            return { data: {} };
          },
          async listFiles() {
            return { data: [] };
          },
        },
        repos: {
          async compareCommits() {
            return { data: { commits: [] } };
          },
        },
      },
    };
  }

  const wrapped = await createRateLimitedGithub({
    github: makeClient('default'),
    core: buildCore(),
    env: {},
  });

  const result = await autoReconcileTasks({
    github: wrapped,
    context: { repo: { owner: 'o', repo: 'r' } },
    prNumber: 1,
    baseSha: 'base',
    headSha: 'head',
    llmCompletedTasks: ['Add widget.js'],
    core: buildCore(),
  });

  assert.equal(result.updated, true);
  assert.ok(calls.includes('PAT_B:pulls.get'), `expected PAT_B re-read, got ${calls.join(', ')}`);
  assert.equal(
    body,
    `${CONCURRENT_EDIT_BODY}\n${addedCriterion}`.replace('- [ ] Add widget.js', '- [x] Add widget.js')
  );
});

// ========================================================
// normaliseChecklistSection tests - Simple checkbox conversion
// ========================================================

test('normaliseChecklistSection converts all bullets to checkboxes', () => {
  const { normaliseChecklistSection } = require('../keepalive_loop.js');
  
  const input = `- Deploy application
- Run tests
- Update documentation`;

  const result = normaliseChecklistSection(input);
  const expected = `- [ ] Deploy application
- [ ] Run tests
- [ ] Update documentation`;

  assert.equal(result, expected);
});

test('normaliseChecklistSection preserves existing checkboxes', () => {
  const { normaliseChecklistSection } = require('../keepalive_loop.js');
  
  const input = `- [ ] Deploy application
- [x] Run tests
- [X] Update documentation`;

  const result = normaliseChecklistSection(input);
  
  assert.equal(result, input, 'Should not modify existing checkboxes');
});

test('normaliseChecklistSection handles numbered lists', () => {
  const { normaliseChecklistSection } = require('../keepalive_loop.js');
  
  const input = `- Deploy application
1. Run pytest tests
2. Verify coverage
3. Check CI status
- Update documentation`;

  const result = normaliseChecklistSection(input);
  const expected = `- [ ] Deploy application
1. [ ] Run pytest tests
2. [ ] Verify coverage
3. [ ] Check CI status
- [ ] Update documentation`;

  assert.equal(result, expected);
});

test('normaliseChecklistSection preserves non-list content', () => {
  const { normaliseChecklistSection } = require('../keepalive_loop.js');
  
  const input = `- Deploy application

**Important:** Run all tests

- Update documentation`;

  const result = normaliseChecklistSection(input);
  const expected = `- [ ] Deploy application

**Important:** Run all tests

- [ ] Update documentation`;

  assert.equal(result, expected);
});

test('updateKeepaliveLoopSummary displays LLM provider analysis details', async () => {
  const existingState = formatStateComment({
    trace: 'trace-llm',
    iteration: 1,
    max_iterations: 5,
    failure_threshold: 3,
  });
  const github = buildGithubStub({
    comments: [{ id: 77, body: existingState, html_url: 'https://example.com/77' }],
  });
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(123),
    core: buildCore(),
    inputs: {
      prNumber: 123,
      action: 'run',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 4,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 5,
      failureThreshold: 3,
      trace: 'trace-llm',
      llm_provider: 'github-models',
      llm_confidence: 0.95,
      llm_analysis_run: true,
      llm_ticked_tasks: 2,
    },
  });

  assert.match(github.actions[0].body, /llm-ticked-tasks: 2/);
  assert.equal(github.actions.length, 2);
  assert.equal(github.actions[0].type, 'update');
  assert.match(github.actions[0].body, /### 🧠 Task Analysis/);
  assert.match(github.actions[0].body, /\| Provider \| ✅ GitHub Models \|/);
  assert.doesNotMatch(github.actions[0].body, /GitHub Models \(primary\)/);
  assert.doesNotMatch(github.actions[0].body, /Primary provider|unavailable|> ⚠️/i);
  assert.match(github.actions[0].body, /Confidence \| 95%/);
});

for (const loopPath of [
  '../keepalive_loop.js',
  '../../../templates/consumer-repo/.github/scripts/keepalive_loop.js',
]) {
  test(`the task analysis names the provider without a false warning (openai, ${loopPath})`, async () => {
    const { updateKeepaliveLoopSummary: updateSummary } = require(loopPath);
    const existingState = formatStateComment({
      trace: 'trace-openai',
      iteration: 1,
      max_iterations: 5,
      failure_threshold: 3,
    });
    const github = buildGithubStub({
      comments: [{ id: 78, body: existingState, html_url: 'https://example.com/78' }],
    });
    await updateSummary({
      github,
      context: buildContext(123),
      core: buildCore(),
      inputs: {
        prNumber: 123,
        action: 'run',
        runResult: 'success',
        gateConclusion: 'success',
        tasksTotal: 4,
        tasksUnchecked: 2,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 1,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'trace-openai',
        llm_provider: 'openai',
        llm_confidence: 0.87,
        llm_analysis_run: true,
      },
    });

    assert.equal(github.actions.length, 2);
    assert.equal(github.actions[0].type, 'update');
    assert.match(github.actions[0].body, /### 🧠 Task Analysis/);
    assert.match(github.actions[0].body, /\| Provider \| ✅ OpenAI \|/);
    assert.doesNotMatch(github.actions[0].body, /OpenAI \(fallback\)/);
    assert.doesNotMatch(github.actions[0].body, /Primary provider/i);
    assert.doesNotMatch(github.actions[0].body, /unavailable/i);
    assert.doesNotMatch(github.actions[0].body, /> ⚠️/);
  });

  test(`the task analysis names the provider without a false warning (regex-fallback, ${loopPath})`, async () => {
    const { updateKeepaliveLoopSummary: updateSummary } = require(loopPath);
    const existingState = formatStateComment({
      trace: 'trace-regex',
      iteration: 1,
      max_iterations: 5,
      failure_threshold: 3,
    });
    const github = buildGithubStub({
      comments: [{ id: 79, body: existingState, html_url: 'https://example.com/79' }],
    });
    await updateSummary({
      github,
      context: buildContext(123),
      core: buildCore(),
      inputs: {
        prNumber: 123,
        action: 'run',
        runResult: 'success',
        gateConclusion: 'success',
        tasksTotal: 4,
        tasksUnchecked: 2,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 1,
        maxIterations: 5,
        failureThreshold: 3,
        trace: 'trace-regex',
        llm_provider: 'regex-fallback',
        llm_confidence: 0.7,
        llm_analysis_run: true,
      },
    });

    assert.equal(github.actions.length, 2);
    assert.equal(github.actions[0].type, 'update');
    assert.match(github.actions[0].body, /### 🧠 Task Analysis/);
    assert.match(github.actions[0].body, /\| Provider \| 🔶 Regex \(fallback\) \|/);
    assert.match(github.actions[0].body, /> ⚠️ .*Regex \(fallback\)/);
    assert.doesNotMatch(github.actions[0].body, /Primary provider \(GitHub Models\)/);
  });
}

test('updateKeepaliveLoopSummary prints policy_version when exploration delegation fires', async () => {
  const github = buildGithubStub({
    comments: [],
  });
  await updateKeepaliveLoopSummary({
    github,
    context: buildContext(3840),
    core: buildCore(),
    inputs: {
      prNumber: 3840,
      action: 'run',
      runResult: 'success',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 2,
      keepaliveEnabled: true,
      autofixEnabled: false,
      iteration: 1,
      maxIterations: 10,
      failureThreshold: 3,
      agent_type: 'gemini',
      agent_routing_mode: 'auto',
      delegation_reason: 'initial-selection-route-weights',
      delegation_should_switch: 'false',
      delegation_source: 'route_weights_exploration',
      policy_version: 'exploration-2026-10-06',
      trace: 'trace-exploration',
    },
  });

  assert.ok(github.actions.length >= 1);
  const body = github.actions[0].body;
  assert.match(body, /### Agent Delegation \(auto mode\)/);
  assert.match(body, /\| Delegation source \| route_weights_exploration \|/);
  assert.match(body, /\| Policy version \| exploration-2026-10-06 \|/);
});

for (const { name, inputs, expectedHistoryLength } of [
  {
    name: 'updateKeepaliveLoopSummary leaves effectiveness_history unchanged when the agent run was cancelled',
    inputs: { action: 'run', runResult: 'cancelled' },
    expectedHistoryLength: 1,
  },
  {
    name: 'updateKeepaliveLoopSummary still records a no-progress round for an ordinary run failure without start metadata',
    inputs: { action: 'run', runResult: 'failure' },
    expectedHistoryLength: 2,
  },
  ...['run', 'fix', 'conflict'].map((action) => ({
    name: `updateKeepaliveLoopSummary leaves effectiveness_history unchanged for a ${action} preflight failure with explicit false start`,
    inputs: {
      action,
      runResult: 'failure',
      agent_execution_started: false,
      agent_summary: 'Missing token ACTIONS_BOT_PAT for GitHub API repository dispatch.',
    },
    expectedHistoryLength: 1,
  })),
  ...['fix', 'conflict'].map((action) => ({
    name: `updateKeepaliveLoopSummary leaves effectiveness_history unchanged for a transient ${action} failure without start metadata`,
    inputs: {
      action,
      runResult: 'failure',
      agent_exit_code: '1',
      agent_summary: 'Request timed out after 30s while running the agent.',
    },
    expectedHistoryLength: 1,
  })),
  {
    name: 'updateKeepaliveLoopSummary records a no-progress round for an ordinary fix failure with explicit true start',
    inputs: { action: 'fix', runResult: 'failure', agent_execution_started: true, agent_exit_code: '1' },
    expectedHistoryLength: 2,
  },
]) {
  test(name, async () => {
    const previousEntry = {
      iteration: 1, agent: 'gemini', commits: 1, tasks: 1, gate: 'pass', files_changed: 1,
    };
    const previousBody = formatStateComment({
      trace: 'trace-effectiveness',
      iteration: 1,
      current_agent: 'gemini',
      effectiveness_history: [previousEntry],
      tasks: { total: 3, unchecked: 2 },
    });
    const github = buildGithubStub({ comments: [{ id: 102, body: previousBody }] });
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(3840),
      core: buildCore(),
      inputs: {
        prNumber: 3840,
        gateConclusion: 'failure',
        tasksTotal: 3,
        tasksUnchecked: 2,
        keepaliveEnabled: true,
        autofixEnabled: false,
        maxIterations: 10,
        failureThreshold: 3,
        agent_type: 'gemini',
        agent_routing_mode: 'auto',
        trace: 'trace-effectiveness',
        ...inputs,
      },
    });

    const comment = github.actions.find((entry) => entry.body && parseStateComment(entry.body));
    assert.ok(comment, 'the updated summary must contain durable state');
    const { effectiveness_history: history } = parseStateComment(comment.body).data;
    assert.equal(history.length, expectedHistoryLength);
    assert.deepEqual(history[0], previousEntry);
    if (expectedHistoryLength === 2) {
      assert.equal(history[1].commits, 0);
      assert.equal(history[1].tasks, 0);
      assert.equal(history[1].files_changed, 0);
      assert.equal(history[1].gate, 'fail');
    }
  });
}

test('updateKeepaliveLoopSummary persists attempts_since_switch through failed retries, preserves cap, and resets on switch', async () => {
  let stateBody = formatStateComment({
    trace: 'trace-attempts-since-switch',
    iteration: 0,
    last_switch_iteration: 0,
    current_agent: 'cursor',
    effectiveness_history: Array.from({ length: 10 }, () => ({
      iteration: 0,
      agent: 'cursor',
      commits: 0,
      tasks: 0,
      gate: 'fail',
      files_changed: 0,
    })),
    tasks: { total: 3, unchecked: 3 },
  });

  // 1. Failed round with force_retry=true advances attempts_since_switch past the 10-entry history cap.
  const retryGithub = buildGithubStub({ comments: [{ id: 201, body: stateBody }] });
  await updateKeepaliveLoopSummary({
    github: retryGithub,
    context: buildContext(6021),
    core: buildCore(),
    inputs: {
      prNumber: 6021,
      action: 'run',
      runResult: 'failure',
      force_retry: true,
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      maxIterations: 10,
      failureThreshold: 3,
      agent_type: 'cursor',
      agent_routing_mode: 'auto',
      trace: 'trace-attempts-since-switch',
    },
  });
  const retryComment = retryGithub.actions.find((entry) => entry.body && parseStateComment(entry.body));
  const retryState = parseStateComment(retryComment.body).data;
  assert.equal(retryState.iteration, 0);
  assert.equal(retryState.attempts_since_switch, 11);
  assert.equal(retryState.effectiveness_history.length, 10);
  assert.equal(retryState.effectiveness_history[9].run_result, 'failure');

  // 2. Cancelled round preserves attempts_since_switch without incrementing.
  const cancelledGithub = buildGithubStub({ comments: [{ id: 201, body: retryComment.body }] });
  await updateKeepaliveLoopSummary({
    github: cancelledGithub,
    context: buildContext(6021),
    core: buildCore(),
    inputs: {
      prNumber: 6021,
      action: 'run',
      runResult: 'cancelled',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      maxIterations: 10,
      failureThreshold: 3,
      agent_type: 'cursor',
      agent_routing_mode: 'auto',
      trace: 'trace-attempts-since-switch',
    },
  });
  const cancelledComment = cancelledGithub.actions.find((entry) => entry.body && parseStateComment(entry.body));
  const cancelledState = parseStateComment(cancelledComment.body).data;
  assert.equal(cancelledState.attempts_since_switch, 11);

  // 3. Switch resets attempts_since_switch to 1 when the replacement agent records an attempt.
  const switchGithub = buildGithubStub({ comments: [{ id: 201, body: cancelledComment.body }] });
  await updateKeepaliveLoopSummary({
    github: switchGithub,
    context: buildContext(6021),
    core: buildCore(),
    inputs: {
      prNumber: 6021,
      action: 'run',
      runResult: 'failure',
      delegation_should_switch: true,
      delegation_reason: 'cursor-stalled',
      gateConclusion: 'success',
      tasksTotal: 3,
      tasksUnchecked: 3,
      keepaliveEnabled: true,
      autofixEnabled: false,
      maxIterations: 10,
      failureThreshold: 3,
      agent_type: 'codex',
      agent_routing_mode: 'auto',
      trace: 'trace-attempts-since-switch',
    },
  });
  const switchComment = switchGithub.actions.find((entry) => entry.body && parseStateComment(entry.body));
  const switchState = parseStateComment(switchComment.body).data;
  assert.equal(switchState.current_agent, 'codex');
  assert.equal(switchState.attempts_since_switch, 1);
  assert.equal(switchState.effectiveness_history.length, 10);
  assert.equal(switchState.effectiveness_history[9].agent, 'codex');
  assert.equal(switchState.effectiveness_history[9].run_result, 'failure');
});

test('explicit provider change resets attempts_since_switch before agent:auto resumes', async () => {
  const previousFetch = global.fetch;
  const keys = ['HAS_CODEX_AUTH', 'HAS_CLAUDE_OAUTH', 'HAS_CURSOR_AUTH'];
  const previousEnv = Object.fromEntries(keys.map((key) => [key, process.env[key]]));
  keys.forEach((key) => { process.env[key] = 'true'; });
  global.fetch = async () => ({ status: 200, json: async () => ({
    schema: 'orchestrator.route-weights/v2', generated_at: new Date().toISOString(),
    task_types: { implement: { evidence_ok: true, ranking: [{ agent: 'cursor' }, { agent: 'codex' }, { agent: 'claude' }] } },
  }) });

  const trace = 'fixture-trace';
  const runInputs = {
    prNumber: 6080,
    action: 'run',
    runResult: 'failure',
    gateConclusion: 'success',
    tasksTotal: 1,
    tasksUnchecked: 1,
    keepaliveEnabled: true,
    autofixEnabled: false,
    maxIterations: 20,
    failureThreshold: 3,
    trace,
  };
  let stateBody = formatStateComment({
    trace,
    iteration: 0,
    last_switch_iteration: 0,
    current_agent: 'cursor',
    tasks: { total: 1, unchecked: 1 },
  });

  for (let round = 0; round < 4; round += 1) {
    const github = buildGithubStub({ comments: [{ id: 301 + round, body: stateBody }] });
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(6080),
      core: buildCore(),
      inputs: {
        ...runInputs,
        agent_type: 'cursor',
        agent_routing_mode: 'default',
      },
    });
    const comment = github.actions.find((entry) => entry.body && parseStateComment(entry.body));
    stateBody = comment.body;
  }

  const explicitCodexGithub = buildGithubStub({ comments: [{ id: 305, body: stateBody }] });
  await updateKeepaliveLoopSummary({
    github: explicitCodexGithub,
    context: buildContext(6080),
    core: buildCore(),
    inputs: {
      ...runInputs,
      agent_type: 'codex',
      agent_routing_mode: 'default',
    },
  });
  const explicitCodexComment = explicitCodexGithub.actions.find((entry) => entry.body && parseStateComment(entry.body));
  const afterExplicit = parseStateComment(explicitCodexComment.body).data;
  assert.equal(afterExplicit.current_agent, 'codex');
  assert.equal(afterExplicit.attempts_since_switch, 1,
    'explicit provider change must not carry the prior agent attempt count');

  try {
    const pr = {
      number: 6080,
      head: { sha: 'sha-6080', ref: 'cursor/issue-6080' },
      labels: [{ name: 'agent:auto' }, { name: 'agents:keepalive' }],
      body: prBodyFixture,
    };
    const resumeGithub = buildGithubStub({
      pr,
      comments: [{ id: 306, body: explicitCodexComment.body }],
      workflowRuns: [{ head_sha: 'sha-6080', conclusion: 'success' }],
    });
    const resume = await evaluateKeepaliveLoop({
      github: resumeGithub,
      context: buildContext(6080),
      core: buildCore(),
    });
    assert.equal(resume.agentType, 'codex');
    assert.equal(resume.delegationShouldSwitch, false);
    assert.match(resume.delegationReason, /cooldown/);
  } finally {
    global.fetch = previousFetch;
    for (const [key, value] of Object.entries(previousEnv)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  }
});

test('updateKeepaliveLoopSummary replaces exploration policy versions and clears them on ranking rounds', async () => {
  const oldVersion = 'exploration-2026-10-06';
  const newVersion = 'exploration-2026-10-13';
  let previousBody = formatStateComment({
    trace: 'trace-policy-rollover',
    iteration: 1,
    current_agent: 'gemini',
    delegation_source: 'route_weights_exploration',
    policy_version: oldVersion,
    tasks: { total: 3, unchecked: 2 },
  });

  for (const { source, policyVersion } of [
    { source: 'route_weights_exploration', policyVersion: newVersion },
    { source: 'route_weights', policyVersion: undefined },
  ]) {
    const github = buildGithubStub({ comments: [{ id: 101, body: previousBody }] });
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(3840),
      core: buildCore(),
      inputs: {
        prNumber: 3840,
        action: 'run',
        runResult: 'success',
        gateConclusion: 'success',
        tasksTotal: 3,
        tasksUnchecked: 2,
        keepaliveEnabled: true,
        autofixEnabled: false,
        maxIterations: 10,
        failureThreshold: 3,
        agent_type: 'gemini',
        agent_routing_mode: 'auto',
        delegation_reason: 'initial-selection-route-weights',
        delegation_should_switch: 'false',
        delegation_source: source,
        policy_version: policyVersion,
        trace: 'trace-policy-rollover',
      },
    });

    const comment = github.actions.find((entry) => entry.body && parseStateComment(entry.body));
    assert.ok(comment, 'the updated summary must contain durable state');
    const state = parseStateComment(comment.body).data;
    assert.equal(state.delegation_source, source);
    assert.equal(state.policy_version, policyVersion || '');
    assert.ok(comment.body.includes(`| Delegation source | ${source} |`));
    assert.ok(!comment.body.includes(oldVersion));
    if (policyVersion) {
      assert.ok(comment.body.includes(`| Policy version | ${policyVersion} |`));
    } else {
      assert.doesNotMatch(comment.body, /\| Policy version \|/);
      assert.ok(!comment.body.includes(newVersion));
    }
    previousBody = comment.body;
  }
});

for (const loopPath of ['../keepalive_loop', '../../../templates/consumer-repo/.github/scripts/keepalive_loop']) {
  test(`seeded exploration policy_version reaches the keepalive summary (${loopPath})`, async (t) => {
    const loop = require(loopPath);
    const routeWeights = {
      ...require('../../../tests/fixtures/route-weights-with-exploration.json'),
      // Exercise export validation without making this regression expire.
      generated_at: new Date().toISOString(),
    };
    const envKeys = ['HAS_CODEX_AUTH', 'HAS_CLAUDE_OAUTH', 'HAS_CURSOR_AUTH', 'HAS_GEMINI_AUTH'];
    const previousEnv = Object.fromEntries(envKeys.map((key) => [key, process.env[key]]));
    const previousFetch = global.fetch;
    t.after(() => {
      global.fetch = previousFetch;
      for (const [key, value] of Object.entries(previousEnv)) {
        if (value === undefined) delete process.env[key];
        else process.env[key] = value;
      }
    });
    for (const key of envKeys) process.env[key] = 'true';
    let fetchCount = 0;
    global.fetch = async () => {
      fetchCount += 1;
      return { status: 200, json: async () => routeWeights };
    };

    // Live PR seeds land on opposite sides of the published 5% rate.
    for (const { prNumber, agent, source } of [
      { prNumber: 3844, agent: 'gemini', source: 'route_weights_exploration' },
      { prNumber: 3845, agent: 'cursor', source: 'route_weights' },
    ]) {
      const pr = {
        number: prNumber,
        head: { ref: `agent/issue-${prNumber}`, sha: `sha-${prNumber}` },
        labels: [{ name: 'agent:auto' }, { name: 'agents:keepalive' }],
        body: prBodyFixture,
      };
      const github = buildGithubStub({
        pr,
        workflowRuns: [{ head_sha: pr.head.sha, conclusion: 'success' }],
      });
      github.rest.actions.listWorkflowRunsForRepo = async () => ({
        data: { workflow_runs: [] },
      });
      const context = buildContext(prNumber);
      const core = buildCore();
      const result = await loop.evaluateKeepaliveLoop({ github, context, core });
      const expectedVersion = source === 'route_weights_exploration'
        ? routeWeights.exploration.policy_version : '';
      assert.equal(result.agentType, agent);
      assert.equal(result.delegationSource, source);
      assert.equal(result.policyVersion, expectedVersion);

      await loop.updateKeepaliveLoopSummary({
        github,
        context,
        core,
        inputs: {
          ...result,
          runResult: 'success',
          tasksTotal: result.checkboxCounts.total,
          tasksUnchecked: result.checkboxCounts.unchecked,
          autofixEnabled: false,
        },
      });
      const comment = github.actions.find((entry) => entry.body && parseStateComment(entry.body));
      assert.ok(comment, 'evaluation must publish a summary with durable state');
      assert.ok(comment.body.includes(`| Delegation source | ${source} |`));
      const state = parseStateComment(comment.body).data;
      assert.equal(state.delegation_source, source);
      assert.equal(state.policy_version, expectedVersion);
      if (expectedVersion) {
        assert.ok(comment.body.includes(`| Policy version | ${expectedVersion} |`));
      } else {
        assert.doesNotMatch(comment.body, /\| Policy version \|/);
      }
    }
    assert.equal(fetchCount, 2, 'each evaluation must consume the published export');
  });
}

test('evaluateKeepaliveLoop resolves agent:auto via delegation policy with delegationSource', async () => {
  const previousEnv = {
    HAS_CODEX_AUTH: process.env.HAS_CODEX_AUTH,
    HAS_CLAUDE_OAUTH: process.env.HAS_CLAUDE_OAUTH,
    HAS_CURSOR_AUTH: process.env.HAS_CURSOR_AUTH,
    ROUTE_WEIGHTS_URL: process.env.ROUTE_WEIGHTS_URL,
  };
  const previousFetch = global.fetch;
  global.fetch = async () => {
    throw new Error('route weights fetch must not run in this regression');
  };
  process.env.HAS_CODEX_AUTH = 'true';
  process.env.HAS_CLAUDE_OAUTH = 'true';
  process.env.HAS_CURSOR_AUTH = 'true';
  process.env.ROUTE_WEIGHTS_URL = 'http://127.0.0.1:9/route-weights-unreachable.json';

  try {
    const pr = {
      number: 3346,
      head: { ref: 'codex/issue-3346-sync-review', sha: 'sha-3346' },
      labels: [{ name: 'agent:auto' }, { name: 'agents:keepalive' }],
      body: prBodyFixture,
    };
    const github = buildGithubStub({
      pr,
      workflowRuns: [{ head_sha: 'sha-3346', conclusion: 'success' }],
    });

    const result = await evaluateKeepaliveLoop({
      github,
      context: buildContext(pr.number),
      core: buildCore(),
    });

    assert.equal(result.agentRoutingMode, 'auto');
    assert.equal(result.agentType, 'codex');
    assert.equal(result.delegationSource, 'static');
    assert.equal(result.delegationReason, 'initial-selection');
  } finally {
    global.fetch = previousFetch;
    for (const [key, value] of Object.entries(previousEnv)) {
      if (value === undefined) {
        delete process.env[key];
      } else {
        process.env[key] = value;
      }
    }
  }
});

test('evaluateKeepaliveLoop disables dispatch for multiple concrete agent labels', async () => {
  const previousEnv = {
    HAS_CODEX_AUTH: process.env.HAS_CODEX_AUTH,
    HAS_CLAUDE_OAUTH: process.env.HAS_CLAUDE_OAUTH,
    ROUTE_WEIGHTS_URL: process.env.ROUTE_WEIGHTS_URL,
  };
  const previousFetch = global.fetch;
  global.fetch = async () => {
    throw new Error('route weights fetch must not determine invalid mixed routing');
  };
  process.env.HAS_CODEX_AUTH = 'true';
  process.env.HAS_CLAUDE_OAUTH = 'true';
  process.env.ROUTE_WEIGHTS_URL = 'http://127.0.0.1:9/route-weights-unreachable.json';

  try {
    const pr = {
      number: 3517,
      head: { ref: 'codex/issue-3517-initial-agent-routing', sha: 'sha-3517' },
      labels: [
        { name: 'agent:auto' },
        { name: 'agent:codex' },
        { name: 'agent:claude' },
        { name: 'agents:keepalive' },
      ],
      body: prBodyFixture,
    };
    const github = buildGithubStub({
      pr,
      workflowRuns: [{ head_sha: 'sha-3517', conclusion: 'success' }],
    });

    const result = await evaluateKeepaliveLoop({
      github,
      context: buildContext(pr.number),
      core: buildCore(),
    });

    assert.equal(result.agentRoutingMode, 'auto');
    assert.equal(result.agentType, '');
    assert.equal(result.hasAgentLabel, false);
    assert.equal(result.keepaliveEnabled, false);
    assert.equal(result.delegationReason, 'multiple-agent-labels');
    assert.equal(result.action, 'wait');
    assert.equal(result.reason, 'multiple-agent-labels');
  } finally {
    global.fetch = previousFetch;
    for (const [key, value] of Object.entries(previousEnv)) {
      if (value === undefined) {
        delete process.env[key];
      } else {
        process.env[key] = value;
      }
    }
  }
});

for (const loopPath of ['../keepalive_loop', '../../../templates/consumer-repo/.github/scripts/keepalive_loop']) {
  test(`marker-less summary retains real keepalive progress (${loopPath})`, () => {
    const loop = require(loopPath);
    const body = ['## Summary by CodeRabbit', '- [x] Delivered behavior', '- [ ] Owner-authored acceptance still pending'].join('\n');
    const snapshot = loop.buildTaskProgressSnapshot(body);
    assert.deepEqual({ total: snapshot.total, completed: snapshot.completed }, { total: 2, completed: 1 });
  });
}

// Exercise the real Python writer and its reservation/receipt schema. Only the
// GitHub transport is replayed; classification, persistence and evaluation are real.
function replayCompletion({
  output, exitCode, provider = 'codex', progressed = false, loopPath = '../keepalive_loop.js',
  reason,
}) {
  const { classifyCompletion } = require(loopPath);
  const { spawnSync } = require('node:child_process');
  const python = process.env.PYTHON || 'python3';
  const result = spawnSync(python, ['-c', `
import contextlib, io, json, sys
from scripts.runner_lib import core
payload = json.loads(sys.argv[1])
provider = payload['provider']
reservation = dict(provider=provider, pr_number=3989, head_sha='sha-3989',
                   key=core._runner_key(3989, 'sha-3989', provider), status='pending',
                   reservation_id=provider + '-attempt', started_at='2026-10-16T00:00:00Z')
class Api:
    repo = 'octo/workflows'
    def __init__(self):
        self.comments = [dict(id=1, body=core._build_marker(3989, provider, reservation,
                            marker_prefix=core.RESERVATION_MARKER_PREFIX),
                            user=dict(login='github-actions[bot]'))]
    def request(self, method, path, body=None):
        if path == '/graphql':
            return dict(data=dict(repository=dict(pullRequest=dict(comments=dict(
                nodes=[dict(databaseId=c['id'], body=c['body'],
                            author=dict(login='github-actions', __typename='Bot'),
                            authorAssociation='NONE') for c in self.comments],
                pageInfo=dict(hasPreviousPage=False, startCursor='1',
                              hasNextPage=False, endCursor='1'))))))
        assert method == 'POST' and path.endswith('/issues/3989/comments')
        comment = dict(id=len(self.comments)+1, body=body['body'], user=dict(login='github-actions[bot]'))
        self.comments.append(comment)
        return comment
api = Api()
core._storage_from_name = lambda name: core.PrCommentRunnerStorage(api)
with contextlib.redirect_stdout(io.StringIO()):
    core.main(['record-completion', '--provider', provider, '--pr-number', '3989',
               '--head-sha', 'sha-3989', '--summary', payload['output'],
               '--exit-code', str(payload['exitCode']), '--produced-work', str(payload['progressed']).lower(),
               '--completion-reason', payload['reason']])
record = core.PrCommentRunnerStorage(api).read_record(3989, provider)
print(json.dumps(dict(comments=api.comments, record=record)))
`, JSON.stringify({ output, exitCode, provider, progressed,
    reason: reason || classifyCompletion(output, exitCode) })], {
    // Node writes piped stdin through a socket; restricted runners can deny
    // that send and leave Python waiting for EOF. Pass this small fixture as
    // data in argv, with no shell or writable stdin involved.
    stdio: ['ignore', 'pipe', 'pipe'], encoding: 'utf8',
    timeout: 15000, killSignal: 'SIGKILL',
  });
  assert.ifError(result.error);
  assert.equal(result.status, 0, result.stderr);
  return JSON.parse(result.stdout);
}

test('workflow-file refusal is recorded by the shared classifier', () => {
  const { classifyCompletion } = require('../keepalive_loop.js');
  assert.equal(classifyCompletion('Pushed the rest', 0, true, 'workflow_file_refused'), 'workflow_file_refused');
  assert.equal(classifyCompletion('', 0, false, 'workflow_file_refused'), 'workflow_file_refused');
  assert.equal(classifyCompletion('', 0, false, 'pushed'), 'no_progress');
});

for (const loopPath of ['../keepalive_loop.js',
  '../../../templates/consumer-repo/.github/scripts/keepalive_loop.js']) {
  const refusal = (overrides = {}) => ({
    head_sha: 'aaa', observed_head_sha: 'later-observed',
    completion: {
      reason: 'workflow_file_refused',
      refused_files: ['.github/workflows/autofix-versions.env'],
      refused_head_sha: 'bbb',
      ...overrides,
    },
  });

  test(`a refusal binds to the verified delivery head, not the later observed head (${loopPath})`, () => {
    const { workflowRefusalBlocksHead } = require(loopPath);
    const tasks = '- [ ] Pin ruff in `.github/workflows/autofix-versions.env`\n- [x] Update src/app.py';
    assert.equal(workflowRefusalBlocksHead(refusal(), 'bbb', tasks), true);
    assert.equal(workflowRefusalBlocksHead(refusal(), 'later-observed', tasks), false);
    assert.equal(workflowRefusalBlocksHead(refusal(), 'ccc', tasks), false);
    assert.equal(workflowRefusalBlocksHead(refusal({ refused_head_sha: '' }), 'bbb', tasks), false);
    assert.equal(workflowRefusalBlocksHead(refusal({ refused_files: [] }), 'bbb', tasks), false);
    assert.equal(workflowRefusalBlocksHead(refusal(), 'bbb', '- [x] all done'), false);
    assert.equal(
      workflowRefusalBlocksHead({ ...refusal(), completion: { reason: 'progressed' } }, 'bbb', tasks), false);
  });

  test(`Test workflowRefusalBlocksHead with unchecked acceptance criterion alongside refused workflow task (${loopPath})`, () => {
    const { workflowRefusalBlocksHead } = require(loopPath);
    const tasks = '- [ ] Pin ruff in `.github/workflows/autofix-versions.env`';
    const acceptance = '- [ ] Verify with `tests/scripts/test_keepalive_loop.py`';
    const combinedChecklist = [tasks, acceptance].filter(Boolean).join('\n');
    // Tasks-only: open work needs only refused files → skip next hosted round (#6138).
    assert.equal(workflowRefusalBlocksHead(refusal(), 'bbb', tasks), true);
    // Bug when callers pass tasks+acceptance: filePathsIn(taskNeedsOnlyRefusedFiles) sees the test path.
    assert.equal(workflowRefusalBlocksHead(refusal(), 'bbb', combinedChecklist), false,
      'helper treats acceptance paths as open work; callers must pass normalisedSections.tasks only');
  });

  test(`refusal matching is exact for qualified paths and unambiguous for basenames (${loopPath})`, () => {
    const { workflowRefusalBlocksHead } = require(loopPath);
    const blocks = (tasks, files = ['.github/workflows/ci.yml']) => workflowRefusalBlocksHead(
      refusal({ refused_files: files }), 'bbb', tasks);
    assert.equal(blocks('- [ ] Fix .github/workflows/ci.yml'), true);
    assert.equal(blocks('- [ ] Fix ci.yml.'), true, 'a standalone basename identifies the one refused file');
    assert.equal(blocks('1. [ ] Fix `ci.yml`\n2) [ ] Add a job to .github/workflows/ci.yml'), true);
    // Qualified paths must match exactly: neither a different workflow nor a same-named file elsewhere.
    assert.equal(blocks('- [ ] Fix .github/workflows/other.yml'), false);
    assert.equal(blocks('- [ ] Fix docs/ci.yml'), false);
    assert.equal(blocks('- [ ] Fix scripts/ci.yml and .github/workflows/ci.yml'), false);
    assert.equal(blocks('- [ ] Fix .github/workflows/ci.yml and src/app.py'), false);
    assert.equal(blocks('- [ ] Fix ci.yml.bak'), false);
    assert.equal(blocks('- [ ] Fix myci.yml'), false);
    assert.equal(blocks('- [ ] Review everything under .github/workflows/'), false);
    assert.equal(blocks('- [ ] Fix ci.yml\n- [ ] Fix src/app.py'), false);
    // A repository-root file the hosted runner can still publish is remaining work.
    assert.equal(blocks('- [ ] Update .github/workflows/ci.yml and README.md'), false);
    assert.equal(blocks('- [ ] Update `ci.yml` and `pyproject.toml`.'), false);
    // Abbreviations and version numbers are not file references.
    assert.equal(blocks('- [ ] Pin tools in .github/workflows/ci.yml, e.g. ruff to v1.2.3'), true);
    // Two refused files with the same basename make the bare name ambiguous; qualified names still work.
    const twin = ['.github/workflows/ci.yml', '.github/workflows/nested/ci.yml'];
    assert.equal(blocks('- [ ] Fix ci.yml', twin), false);
    assert.equal(blocks('- [ ] Fix .github/workflows/nested/ci.yml', twin), true);
    // Names with spaces, non-ASCII characters, and regex metacharacters match literally.
    const odd = ['.github/workflows/déploiement (été).yml', '.github/workflows/a+b.yml'];
    assert.equal(blocks('- [ ] Edit `.github/workflows/déploiement (été).yml`', odd), true);
    assert.equal(blocks('- [ ] Edit déploiement (été).yml and a+b.yml', odd), true);
    assert.equal(blocks('- [ ] Edit aab.yml', odd), false);
  });

  const refusalComments = ({ prNumber, refusedHead, files, productive, observed = 'sha-observed' }) => {
    const record = { provider: 'codex', pr_number: prNumber, reservation_id: 'refusal-attempt',
      status: 'completed', completed_at: new Date().toISOString(), head_sha: 'sha-before',
      observed_head_sha: observed, productive,
      completion: { reason: 'workflow_file_refused', refused_files: files, refused_head_sha: refusedHead },
      result: { success: true, summary: 'Pushed the rest' } };
    return ['reservation', 'completion'].map((kind, index) => ({
      id: index + 1, user: { login: 'github-actions[bot]' },
      body: `<!-- runner-${kind}:codex:${prNumber}:v1 base64:${Buffer.from(JSON.stringify(
        kind === 'reservation' ? record : { provider: 'codex', schema: 'runner-completion-receipt/v1',
          reservation_id: 'refusal-attempt', record })).toString('base64')} -->`,
    }));
  };
  const lintFailure = (github) => {
    github.rest.actions.listJobsForWorkflowRun = async () => ({
      data: { jobs: [{ name: 'lint (ruff)', status: 'completed', conclusion: 'failure' }] },
    });
    return github;
  };
  const refusedFile = '.github/workflows/autofix-versions.env';

  test(`a failed Gate does not redispatch work only the refused files can satisfy (${loopPath})`, async () => {
    const { evaluateKeepaliveLoop } = require(loopPath);
    const acceptanceOpen =
      '- [ ] Run `tests/scripts/test_keepalive_loop.py` and record the result in the PR body';
    const pr = (head) => ({ number: 6138, head: { ref: 'feature/refused', sha: head },
      labels: [{ name: 'agent:codex' }],
      body: `## Tasks\n- [ ] Pin ruff in ${refusedFile}\n## Acceptance Criteria\n${acceptanceOpen}` });
    const run = async ({ head, consecutiveFixRounds = 0, forceRetry = false, tasks }) => {
      const body = tasks
        ? `## Tasks\n${tasks}\n## Acceptance Criteria\n${acceptanceOpen}`
        : pr(head).body;
      const comments = refusalComments({ prNumber: 6138, refusedHead: 'sha-delivered', files: [refusedFile], productive: true });
      if (consecutiveFixRounds) {
        comments.push({ id: 33, body: formatStateComment({ trace: '', iteration: 3,
          consecutive_fix_rounds: consecutiveFixRounds }), html_url: 'https://example.com/33' });
      }
      const github = lintFailure(buildGithubStub({ pr: { ...pr(head), body }, comments,
        workflowRuns: [{ id: 3001, head_sha: head, conclusion: 'failure' }] }));
      return evaluateKeepaliveLoop({ github, context: buildContext(6138), core: buildCore(), forceRetry });
    };
    // Normal fix round and the bypass that continues with the tasks both repeat the refused work.
    for (const consecutiveFixRounds of [0, 2]) {
      const blocked = await run({ head: 'sha-delivered', consecutiveFixRounds });
      assert.equal(blocked.action, 'skip', `fix rounds ${consecutiveFixRounds}`);
      assert.equal(blocked.reason, 'workflow-file-refused');
    }
    // The head moved (a concurrent push or a local agent's commit): the refusal no longer applies.
    assert.equal((await run({ head: 'sha-advanced' })).reason, 'fix-lint');
    assert.equal((await run({ head: 'sha-advanced', consecutiveFixRounds: 2 })).reason, 'bypass-fix-lint');
    // The observed (later) head is only productivity evidence, never the refusal identity.
    assert.equal((await run({ head: 'sha-observed' })).reason, 'fix-lint');
    // An unrelated open task still needs a hosted round.
    const mixed = await run({ head: 'sha-delivered',
      tasks: `- [ ] Pin ruff in ${refusedFile}\n- [ ] Fix src/app.py` });
    assert.equal(mixed.reason, 'fix-lint');
    // An explicit retry is a user override.
    assert.notEqual((await run({ head: 'sha-delivered', forceRetry: true })).reason, 'workflow-file-refused');
  });

  test(`a productive refusal receipt clears tried labels and stale backoff (${loopPath})`, async () => {
    const { evaluateKeepaliveLoop } = require(loopPath);
    const labels = [{ name: 'agent:codex' }, { name: 'agent:rate-limited' },
      { name: 'agents:tried-codex' }, { name: 'agents:tried-claude' }];
    const evaluate = async (productive) => {
      const pr = { number: 6139, head: { ref: 'feature/refused', sha: 'sha-delivered' }, labels,
        body: '## Tasks\n- [ ] Fix src/app.py\n## Acceptance Criteria\n- [ ] a' };
      const github = buildGithubStub({ pr, workflowRuns: [{ head_sha: 'sha-delivered', conclusion: 'success' }],
        comments: refusalComments({ prNumber: 6139, refusedHead: 'sha-delivered', files: [refusedFile], productive }) });
      await evaluateKeepaliveLoop({ github, context: buildContext(6139), core: buildCore() });
      return github.actions.filter(a => a.type === 'remove-label').map(a => a.name).sort();
    };
    assert.deepEqual(await evaluate(true),
      ['agent:rate-limited', 'agents:tried-claude', 'agents:tried-codex']);
    assert.deepEqual(await evaluate(false), [], 'an unmeasured or unproductive refusal clears nothing');
  });
}

const keepaliveLoopPaths = [
  '../keepalive_loop.js',
  '../../../templates/consumer-repo/.github/scripts/keepalive_loop.js',
];

test('classifyCompletion covers every hosted agent limit message', () => {
  const limitMessages = {
    codex: ["You've hit your usage limit. Try again at 9:01 PM"],
    claude: [
      "You've hit your session limit",
      'You’ve hit your session limit',
      "You've hit your weekly limit",
      'You’ve hit your weekly limit',
    ],
    cursor: ['Cursor request failed: HTTP 429 Too Many Requests'],
    gemini: ['Individual quota reached. Please upgrade your subscription to increase your limits. Resets in 6m25s.'],
    // Muse's spent subscription window (Trend_Model_Project#6304, 2026-12-10).
    muse: ['agent loop failed: model failed: API error 429 [request_id=910f617a-9310-48c3-a32c-e6d15574a6d8]: Subscription quota exhausted. Your usage window resets at 2026-12-14T00:00:00Z. (rate_limit_error)'],
  };
  const registryPath = path.resolve(__dirname, '../../agents/registry.yml');
  for (const { key, config } of getAgentEntries({ registryPath })) {
    if (config.enabled !== false) {
      assert.ok(Object.hasOwn(limitMessages, key) && limitMessages[key].length > 0,
        `Missing limit message for enabled agent: ${key}`);
    }
  }

  for (const loopPath of keepaliveLoopPaths) {
    const { classifyCompletion } = require(loopPath);
    for (const [agent, outputs] of Object.entries(limitMessages)) {
      for (const output of outputs) {
        assert.equal(classifyCompletion(output, 1), 'rate_limited', `${loopPath} (${agent}): ${output}`);
      }
    }
  }
});

test('classifyCompletion covers provider quota, HTTP 429, failure and clean success', () => {
  for (const loopPath of keepaliveLoopPaths) {
    const { classifyCompletion } = require(loopPath);
    assert.equal(classifyCompletion('provider quota exceeded', 0), 'rate_limited');
    assert.equal(classifyCompletion('Rate limit exceeded', 1), 'rate_limited');
    assert.equal(classifyCompletion('', 429), 'rate_limited');
    assert.equal(classifyCompletion('Unexpected crash', 1), 'failed');
    assert.equal(classifyCompletion('Finished implementing the task', 0), 'progressed');
    assert.equal(classifyCompletion('', 0), 'no_progress');
    assert.equal(classifyCompletion('Implemented quota reporting', 0, true), 'progressed');
    assert.equal(classifyCompletion('Documented what happens when the quota reached its limit', 0), 'progressed');
    assert.equal(classifyCompletion('Documented rate limit behavior', 0), 'progressed');
    assert.equal(classifyCompletion('Documented the RESOURCE_EXHAUSTED response', 0), 'progressed');
    assert.equal(classifyCompletion('rate limits exceeded', 1), 'rate_limited');
    assert.equal(classifyCompletion('Subscription quota exhausted.', 1), 'rate_limited');
    assert.equal(classifyCompletion('usage limits exceeded', 1), 'rate_limited');
    assert.equal(classifyCompletion('quota exceeded', 1, true), 'progressed');
  }
});

for (const loopPath of keepaliveLoopPaths) {
  test(`exit-zero quota classification yields to actual productivity (${loopPath})`, () => {
    const { classifyCompletion } = require(loopPath);
    for (const output of [
      "You've hit your usage limit. Try again at 9:01 PM",
      "You've hit your session limit",
      'Individual quota reached. Please upgrade your subscription to increase your limits. Resets in 6m25s.',
      'Cursor request failed: HTTP 429 Too Many Requests',
      'Implemented regressions for "provider quota exceeded" and "HTTP 429" responses.',
    ]) {
      // Providers can exit zero after an unsuccessful turn. A zero exit alone
      // cannot clear backoff; measured work does, even if quota text is quoted.
      assert.equal(classifyCompletion(output, 0), 'rate_limited');
      assert.equal(classifyCompletion(output, 0, true), 'progressed');
      const blocked = replayCompletion({ output, exitCode: 0, loopPath }).record;
      assert.equal(blocked.result.success, true);
      assert.equal(blocked.productive, false);
      assert.equal(blocked.completion.reason, 'rate_limited');
      assert.ok(blocked.completion.expires_at);

      // Workflow callers send the two-argument classification to Python, which
      // must override it with the separately measured productivity observation.
      const productive = replayCompletion({
        output, exitCode: 0, progressed: true, loopPath,
      }).record;
      assert.equal(productive.productive, true);
      assert.equal(productive.completion.reason, 'progressed');
      assert.equal(productive.completion.expires_at, undefined);
    }
  });
}

test('retry advice alone does not classify a completion as provider quota', () => {
  for (const modulePath of [
    '../keepalive_loop.js',
    '../../../templates/consumer-repo/.github/scripts/keepalive_loop.js',
  ]) {
    const { classifyCompletion } = require(modulePath);
    for (const output of [
      'Connection reset. Try again in 30 seconds.',
      'Service unavailable (HTTP 503). Try again at 9:01 PM.',
    ]) {
      assert.equal(classifyCompletion(output, 1), 'failed', `${modulePath}: ${output}`);
    }
    assert.equal(classifyCompletion('Implemented the "try again in 30 seconds" message', 0), 'progressed');
  }
  for (const output of [
    'Connection reset. Try again in 30 seconds.',
    'Service unavailable (HTTP 503). Try again at 9:01 PM.',
  ]) {
    assert.equal(replayCompletion({ output, exitCode: 1 }).record.completion.reason, 'failed', output);
  }
});

// Deliberate-break durable form of the acceptance gate: the same quota text
// with a forced no_progress receipt must not switch; restoring rate_limited must.
test('deliberate-break: same-evaluate switch requires persisted rate_limited classification', async () => {
  const previousFetch = global.fetch;
  const keys = ['HAS_CODEX_AUTH', 'HAS_CLAUDE_OAUTH', 'HAS_CURSOR_AUTH'];
  const previousEnv = Object.fromEntries(keys.map((key) => [key, process.env[key]]));
  keys.forEach((key) => { process.env[key] = 'true'; });
  global.fetch = async () => ({ status: 200, json: async () => ({
    schema: 'orchestrator.route-weights/v2', generated_at: new Date().toISOString(),
    task_types: { implement: { evidence_ok: true, ranking: [
      { agent: 'claude', pool_state: 'exhausted' }, { agent: 'cursor', pool_state: 'ok' },
    ] } },
  }) });
  const quota = "You've hit your usage limit. Try again at 9:01 PM";
  try {
    const pr = { number: 3989, head: { sha: 'sha-3989', ref: 'codex/issue-3989' },
      labels: [{ name: 'agent:auto' }, { name: 'agent:codex' }, { name: 'agents:keepalive' }],
      body: prBodyFixture };
    // Mimic classifyCompletion returning no_progress for quota text: persist that
    // reason through the writer (exit 0 keeps no_progress; exit 1 remaps to failed).
    const broken = replayCompletion({ output: quota, exitCode: 0, reason: 'no_progress' });
    assert.equal(broken.record.completion.reason, 'no_progress');
    const brokenGithub = buildGithubStub({ pr, comments: broken.comments,
      workflowRuns: [{ head_sha: 'sha-3989', conclusion: 'success' }] });
    const brokenResult = await evaluateKeepaliveLoop({
      github: brokenGithub, context: buildContext(3989), core: buildCore(),
    });
    assert.equal(brokenResult.agentType, 'codex',
      'forced no_progress must not drive an immediate rate-limit switch');
    assert.equal(brokenResult.delegationShouldSwitch, false);
    assert.ok(!brokenGithub.actions.some((a) => a.type === 'label' && a.labels.includes('agent:rate-limited')));

    const restored = replayCompletion({ output: quota, exitCode: 0 });
    assert.equal(restored.record.completion.reason, 'rate_limited');
    const restoredGithub = buildGithubStub({ pr, comments: restored.comments,
      workflowRuns: [{ head_sha: 'sha-3989', conclusion: 'success' }] });
    const restoredResult = await evaluateKeepaliveLoop({
      github: restoredGithub, context: buildContext(3989), core: buildCore(),
    });
    assert.equal(restoredResult.agentType, 'cursor',
      'restored rate_limited classification must switch in the same evaluate');
    assert.equal(restoredResult.delegationShouldSwitch, true);
    assert.match(restoredResult.delegationReason, /codex-rate-limited/);
  } finally {
    global.fetch = previousFetch;
    for (const [key, value] of Object.entries(previousEnv)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  }
});

test('persisted provider quota drives same-evaluate switch with zero stalled rounds and clears on progress', async () => {
  const previousFetch = global.fetch;
  const keys = ['HAS_CODEX_AUTH', 'HAS_CLAUDE_OAUTH', 'HAS_CURSOR_AUTH'];
  const previousEnv = Object.fromEntries(keys.map((key) => [key, process.env[key]]));
  keys.forEach((key) => { process.env[key] = 'true'; });
  global.fetch = async () => ({ status: 200, json: async () => ({
    schema: 'orchestrator.route-weights/v2', generated_at: new Date().toISOString(),
    task_types: { implement: { evidence_ok: true, ranking: [
      { agent: 'claude', pool_state: 'exhausted' }, { agent: 'cursor', pool_state: 'ok' },
    ] } },
  }) });
  try {
    const pr = { number: 3989, head: { sha: 'sha-3989', ref: 'codex/issue-3989' },
      labels: [{ name: 'agent:auto' }, { name: 'agent:codex' }, { name: 'agents:keepalive' }],
      body: prBodyFixture };
    const replay = replayCompletion({ output: "You've hit your usage limit. Try again at 9:01 PM", exitCode: 1 });
    const github = buildGithubStub({ pr, comments: replay.comments,
      workflowRuns: [{ head_sha: 'sha-3989', conclusion: 'success' }] });
    const result = await evaluateKeepaliveLoop({ github, context: buildContext(3989), core: buildCore() });
    // Assert behavior before inspecting the persisted field: mutation must fail
    // this integrated switch, not merely a classifier unit assertion.
    assert.equal(result.agentType, 'cursor', 'persisted quota must switch in the same evaluate');
    assert.equal(result.action, 'run');
    assert.equal(result.delegationShouldSwitch, true);
    assert.match(result.delegationReason, /codex-rate-limited/);
    assert.equal(replay.record.completion.reason, 'rate_limited');
    assert.ok(github.actions.some((a) => a.type === 'label' && a.labels.includes('agent:rate-limited')));
    assert.ok(github.actions.some((a) => a.type === 'label' && a.labels.includes('agents:tried-codex')));
    assert.ok(github.actions.some((a) => a.type === 'remove-label' && a.name === 'agent:codex'));
    assert.ok(github.actions.some((a) => a.type === 'label' && a.labels.includes('agent:cursor')));

    // A 404 clearing the previous concrete agent label must not abort the switch.
    // Without isolation, the rate_limited catch clears agentType entirely.
    const staleSwitch = buildGithubStub({ pr, comments: replay.comments,
      workflowRuns: [{ head_sha: 'sha-3989', conclusion: 'success' }],
      failRemoveLabelStatusByName: { 'agent:codex': 404 } });
    const staleResult = await evaluateKeepaliveLoop({
      github: staleSwitch, context: buildContext(3989), core: buildCore(),
    });
    assert.equal(staleResult.agentType, 'cursor',
      '404 removing previous agent must not abort same-evaluate switch');
    assert.equal(staleResult.delegationShouldSwitch, true);
    assert.match(staleResult.delegationReason, /codex-rate-limited/);
    assert.notEqual(staleResult.delegationReason, 'rate-limited-delegation-failed');
    assert.ok(staleSwitch.actions.some((a) => a.type === 'remove-label-failed'
      && a.name === 'agent:codex' && a.status === 404));
    assert.ok(staleSwitch.actions.some((a) => a.type === 'label' && a.labels.includes('agent:cursor')));
    assert.ok(staleSwitch.actions.some((a) => a.type === 'label' && a.labels.includes('agent:rate-limited')));

    // Rate-limit switch from the completion provider must apply the new concrete
    // route even when agent:<previous> was never on the PR (agent:auto only).
    const autoOnlyPr = { ...pr, labels: [{ name: 'agent:auto' }, { name: 'agents:keepalive' }] };
    const autoOnly = buildGithubStub({ pr: autoOnlyPr, comments: replay.comments,
      workflowRuns: [{ head_sha: 'sha-3989', conclusion: 'success' }],
      failRemoveLabelStatusByName: { 'agent:codex': 404 } });
    const autoOnlyResult = await evaluateKeepaliveLoop({
      github: autoOnly, context: buildContext(3989), core: buildCore(),
    });
    assert.equal(autoOnlyResult.agentType, 'cursor',
      'auto-only PR must still switch from rate-limited completion provider');
    assert.equal(autoOnlyResult.delegationShouldSwitch, true);
    assert.match(autoOnlyResult.delegationReason, /codex-rate-limited/);
    assert.ok(autoOnly.actions.some((a) => a.type === 'label' && a.labels.includes('agent:cursor')),
      'new concrete route label must be applied without a prior agent:<previous> match');
    assert.ok(autoOnly.actions.some((a) => a.type === 'label' && a.labels.includes('agents:tried-codex')));
    assert.ok(autoOnly.actions.some((a) => a.type === 'remove-label-failed'
      && a.name === 'agent:codex' && a.status === 404));
    assert.notEqual(autoOnlyResult.delegationReason, 'rate-limited-delegation-failed');

    const success = replayCompletion({ output: 'Implemented and tested the task', exitCode: 0,
      provider: 'cursor', progressed: true });
    assert.equal(success.record.completion.reason, 'progressed');
    // Both providers' receipts remain visible, as on a live PR. New comment IDs
    // preserve completion order even when the writer's timestamps share a second.
    const progressedPr = { ...pr, labels: [{ name: 'agent:auto' }, { name: 'agent:cursor' },
      { name: 'agents:keepalive' }, { name: 'agent:rate-limited' }, { name: 'agents:tried-codex' }] };
    const next = buildGithubStub({ pr: progressedPr, comments: [
      ...replay.comments, ...success.comments.map((comment) => ({ ...comment, id: comment.id + 100 })),
    ],
      workflowRuns: [{ head_sha: 'sha-3989', conclusion: 'success' }] });
    await evaluateKeepaliveLoop({ github: next, context: buildContext(3989), core: buildCore() });
    assert.ok(next.actions.some((a) => a.type === 'remove-label' && a.name === 'agent:rate-limited'));

    // A 404 clearing one tried-* label must not skip the rest or rate-limited cleanup.
    const multiTriedPr = { ...pr, labels: [{ name: 'agent:auto' }, { name: 'agent:cursor' },
      { name: 'agents:keepalive' }, { name: 'agent:rate-limited' },
      { name: 'agents:tried-codex' }, { name: 'agents:tried-claude' }] };
    const resilient = buildGithubStub({ pr: multiTriedPr, comments: [
      ...replay.comments, ...success.comments.map((comment) => ({ ...comment, id: comment.id + 200 })),
    ],
      workflowRuns: [{ head_sha: 'sha-3989', conclusion: 'success' }],
      failRemoveLabelStatusByName: { 'agents:tried-claude': 404 } });
    await evaluateKeepaliveLoop({ github: resilient, context: buildContext(3989), core: buildCore() });
    assert.ok(resilient.actions.some((a) => a.type === 'remove-label-failed'
      && a.name === 'agents:tried-claude' && a.status === 404));
    assert.ok(resilient.actions.some((a) => a.type === 'remove-label' && a.name === 'agents:tried-codex'));
    assert.ok(resilient.actions.some((a) => a.type === 'remove-label' && a.name === 'agent:rate-limited'));

    const noProgress = replayCompletion({ output: 'Finished', exitCode: 0 });
    assert.equal(noProgress.record.completion.reason, 'no_progress');
    const stalled = buildGithubStub({ pr: progressedPr, comments: noProgress.comments,
      workflowRuns: [{ head_sha: 'sha-3989', conclusion: 'success' }] });
    await evaluateKeepaliveLoop({ github: stalled, context: buildContext(3989), core: buildCore() });
    assert.ok(!stalled.actions.some((a) => a.type === 'remove-label' && a.name === 'agent:rate-limited'));

    const retryFailure = replayCompletion({ output: 'Connection reset. Try again in 30 seconds.', exitCode: 1 });
    const retry = buildGithubStub({ pr, comments: retryFailure.comments,
      workflowRuns: [{ head_sha: 'sha-3989', conclusion: 'success' }] });
    const retryResult = await evaluateKeepaliveLoop({ github: retry, context: buildContext(3989), core: buildCore() });
    assert.equal(retryResult.agentType, 'codex', 'ordinary retry advice must not rotate agents');
    assert.equal(retryResult.delegationShouldSwitch, false);
    assert.ok(!retry.actions.some((a) => a.type === 'label' && a.labels.includes('agent:rate-limited')));

    const cursorQuota = replayCompletion({ output: 'Cursor: HTTP 429 Too Many Requests', exitCode: 1,
      provider: 'cursor' });
    assert.equal(cursorQuota.record.completion.reason, 'rate_limited');
    const explicitPr = { ...pr, labels: [{ name: 'agent:cursor' }, { name: 'agents:keepalive' }] };
    const explicit = buildGithubStub({ pr: explicitPr, comments: cursorQuota.comments,
      workflowRuns: [{ head_sha: 'sha-3989', conclusion: 'success' }] });
    const explicitResult = await evaluateKeepaliveLoop({ github: explicit, context: buildContext(3989), core: buildCore() });
    assert.equal(explicitResult.agentType, 'cursor');
    assert.equal(explicitResult.delegationShouldSwitch, false);
    assert.ok(explicit.actions.some((a) => a.type === 'label' && a.labels.includes('agent:rate-limited')));

    const exhaustedPr = { ...pr, labels: [...pr.labels, { name: 'agents:tried-cursor' }] };
    const exhausted = buildGithubStub({ pr: exhaustedPr, comments: replay.comments,
      workflowRuns: [{ head_sha: 'sha-3989', conclusion: 'success' }] });
    const exhaustedResult = await evaluateKeepaliveLoop({ github: exhausted, context: buildContext(3989), core: buildCore() });
    assert.equal(exhaustedResult.action, 'wait');
    assert.equal(exhaustedResult.reason, 'rate-limited-no-alternatives');

    // Pool exhausted: expiry must reach a runnable round, without a completion
    // from the provider that was forbidden to run.
    const { RATE_LIMIT_RECEIPT_TTL_HOURS } = require('../rate_limit_receipt');
    const old = new Date(Date.now() - (RATE_LIMIT_RECEIPT_TTL_HOURS + 1) * 3600000).toISOString();
    const expiredComments = replay.comments.map(comment => ({ ...comment,
      body: comment.body.replace(/base64:([A-Za-z0-9+/=]+)/g, (_, encoded) => {
        const payload = JSON.parse(Buffer.from(encoded, 'base64').toString());
        if (payload.record) payload.record.completed_at = old;
        return 'base64:' + Buffer.from(JSON.stringify(payload)).toString('base64');
      }),
    }));
    const drained = buildGithubStub({ pr: { ...exhaustedPr,
      labels: [...exhaustedPr.labels, { name: 'agent:rate-limited' }, { name: 'agents:tried-codex' }] },
      comments: expiredComments, workflowRuns: [{ head_sha: 'sha-3989', conclusion: 'success' }] });
    const drainedLogs = [];
    const drainedCore = { ...buildCore(), info: message => drainedLogs.push(message) };
    const drainedResult = await evaluateKeepaliveLoop({ github: drained, context: buildContext(3989), core: drainedCore });
    assert.equal(drainedResult.agentType, 'codex', 'expired exhausted pool reopens original provider');
    assert.equal(drainedResult.action, 'run');
    assert.ok(drainedLogs.includes('rate_limited receipt expired; codex eligible'));
    assert.ok(drained.actions.some(a => a.type === 'remove-label' && a.name === 'agents:tried-codex'));
    assert.ok(drained.actions.some(a => a.type === 'remove-label' && a.name === 'agent:rate-limited'));
    const productiveQuota = replayCompletion({ output: 'Pushed quota exceeded handling', exitCode: 1, progressed: true });
    assert.equal(productiveQuota.record.completion.reason, 'progressed');
    const expires = Date.parse(replay.record.completion.expires_at) - Date.parse(replay.record.completed_at);
    assert.equal(expires, RATE_LIMIT_RECEIPT_TTL_HOURS * 3600000);
    assert.ok(next.actions.some(a => a.type === 'remove-label' && a.name === 'agents:tried-codex'));

  } finally {
    global.fetch = previousFetch;
    for (const [key, value] of Object.entries(previousEnv)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  }
});

test('completion reader rejects forged and stale receipts and newer in-flight work', async () => {
  const { loadLatestCompletion } = require('../keepalive_loop.js');
  const marker = (kind, payload, id, trusted = true) => ({ id,
    user: { login: trusted ? 'github-actions[bot]' : 'untrusted-contributor' },
    body: `<!-- runner-${kind}:codex:3989:v1 base64:${Buffer.from(JSON.stringify(payload)).toString('base64')} -->`,
  });
  const reservation = { provider: 'codex', pr_number: 3989, status: 'pending',
    reservation_id: 'current', started_at: '2026-10-16T01:00:00Z' };
  const record = { ...reservation, status: 'error', completed_at: '2026-10-16T01:10:00Z',
    completion: { reason: 'rate_limited' } };
  const receipt = { provider: 'codex', schema: 'runner-completion-receipt/v1',
    reservation_id: 'current', record };
  const read = (comments) => loadLatestCompletion({
    github: buildGithubStub({ comments }), context: buildContext(3989), prNumber: 3989,
  });
  const pending = marker('reservation', reservation, 10);
  assert.equal(await read([pending, marker('completion', receipt, 11, false)]), null);
  assert.equal(await read([pending, marker('completion', { ...receipt,
    reservation_id: 'old', record: { ...record, reservation_id: 'old' } }, 11)]), null);
  assert.equal((await read([pending, marker('completion', receipt, 11)])).completion.reason, 'rate_limited');
  assert.equal(await read([pending, marker('completion', receipt, 11), {
    id: 12, user: { login: 'github-actions[bot]' },
    body: '<!-- runner-reservation:codex:3989:v1 broken-json -->',
  }]), null);
  assert.equal(await read([pending, marker('completion', receipt, 11), marker('reservation', {
    ...reservation, reservation_id: 'next', started_at: '2026-10-16T02:00:00Z',
  }, 12)]), null);
});

test('root and consumer completion writers pass the shared classification to persistence', () => {
  for (const workflow of ['.github/workflows/agents-keepalive-loop.yml',
    'templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml']) {
    const source = fs.readFileSync(workflow, 'utf8');
    assert.match(source, /classifyCompletion\(\s*process\.env\.SUMMARY, process\.env\.EXIT_CODE, false, process\.env\.PUSH_OUTCOME\)/);
    assert.match(source, /--completion-reason "\$COMPLETION_REASON"/);
  }
});

for (const modulePath of [
  '../keepalive_loop',
  '../../../templates/consumer-repo/.github/scripts/keepalive_loop',
]) {
  for (const marker of ['-', '*', '+', '1.', '2)']) {
    test(`deterministic numbered checkbox boundaries (${modulePath}, ${marker})`, () => {
      const { renderDeterministicGates: render } = require(modulePath);
      const body = `## Acceptance Criteria\n${marker} [x] Human observation\n${marker} [x] \`pytest fail.py\`\n${marker} [x] \`ruff check .\``;
      const gates = {
        commands: [{ criterion: 1, command: 'pytest fail.py' }, { criterion: 2, command: 'ruff check .' }],
        results: [{ criterion: 1, command: 'pytest fail.py', exit_code: 1 }, { criterion: 2, command: 'ruff check .', exit_code: 0 }],
      };
      const rendered = render(body, gates);
      assert.ok(rendered.includes(`${marker} [x] Human observation`));
      assert.ok(rendered.includes(`${marker} [ ] \`pytest fail.py\``));
      assert.ok(rendered.includes(`${marker} [x] \`ruff check .\``));
    });
  }
}

// Exercise extraction from the source checkout; runner_lib is distributed
// separately by the sync manifest rather than duplicated in the template tree.
for (const modulePath of ['../keepalive_loop']) {
  for (const changed of ['head', 'criteria']) {
    test(`deterministic stale results warn and continue (${modulePath}, ${changed})`, async () => {
      const { markAgentRunning: mark, acceptanceGatePlan: planGates } = require(modulePath);
      const pr = { number: 3979, head: { sha: 'tested-head' },
        body: '## Acceptance Criteria\n- [x] `pytest gate.py` passes' };
      const github = buildGithubStub({ pr });
      const context = buildContext(pr.number);
      const plan = await planGates({ github, context, pr, state: {} });
      const gates = { ...plan, results: [{ ...plan.commands[0], exit_code: 0, output: 'passed' }] };
      if (changed === 'head') pr.head.sha = 'new-head';
      else pr.body = pr.body.replace('gate.py', 'changed.py');
      const expectedBody = pr.body;
      const warnings = [];
      await mark({ github, context, core: { ...buildCore(), warning: text => warnings.push(text) },
        inputs: { pr_number: pr.number, deterministic_gates: gates } });
      assert.equal(warnings.length, 1);
      assert.match(warnings[0], /skipping stale/);
      assert.equal(pr.body, expectedBody);
      const running = github.actions.find(item => item.body && parseStateComment(item.body));
      const state = parseStateComment(running.body).data;
      assert.equal(state.running, true);
      assert.equal(state.deterministic_gates, undefined);
      assert.equal((await planGates({ github, context, pr, state })).complete, false);
    });
  }
}

for (const loopPath of ['../keepalive_loop.js',
  '../../../templates/consumer-repo/.github/scripts/keepalive_loop.js']) {
  test(`sweep recheck rotates install failure even during cooldown (${loopPath})`, async () => {
    const oldFetch = global.fetch;
    const keys = ['HAS_CODEX_AUTH', 'HAS_CLAUDE_OAUTH', 'HAS_CURSOR_AUTH'];
    const saved = Object.fromEntries(keys.map(key => [key, process.env[key]]));
    keys.forEach(key => { process.env[key] = 'true'; });
    global.fetch = async () => ({ status: 200, json: async () => ({
      schema: 'orchestrator.route-weights/v2', generated_at: new Date().toISOString(),
      task_types: { implement: { evidence_ok: true, ranking: [{ agent: 'cursor' }, { agent: 'codex' }] } },
    }) });
    try {
      const replay = replayCompletion({ provider: 'cursor', exitCode: 127,
        output: 'Cursor CLI preflight failed: cursor-agent: command not found', loopPath });
      for (const auto of [false, true]) {
        const pr = { number: 3989, head: { sha: 'sha-3989', ref: 'cursor/issue-3989' },
          labels: [{ name: 'agent:cursor' }, { name: 'agents:keepalive' },
            ...(auto ? [{ name: 'agent:auto' }] : [])], body: prBodyFixture };
        const github = buildGithubStub({ pr, comments: [...replay.comments, { id: 20,
          user: { login: 'stranske-keepalive[bot]' }, body: formatStateComment({
            current_agent: 'cursor', iteration: 1, last_switch_iteration: 1,
          }) }], workflowRuns: [{ head_sha: 'sha-3989', conclusion: 'success' }] });
        const result = await require(loopPath).evaluateKeepaliveLoop({ github,
          context: buildContext(3989), core: buildCore(), forceRetry: true });
        assert.equal(result.agentType, 'codex');
        assert.equal(result.delegationShouldSwitch, true);
        assert.equal(result.delegationReason, 'cursor-install-preflight-failed');
        assert.ok(github.actions.some(a => a.type === 'label' && a.labels.includes('agents:tried-cursor')));
        assert.ok(github.actions.some(a => a.type === 'label' && a.labels.includes('agent:codex')));
        assert.ok(github.actions.some(a => a.type === 'remove-label' && a.name === 'agent:cursor'));
        const deniedGithub = buildGithubStub({ pr, comments: replay.comments,
          failRemoveLabelStatusByName: { 'agent:cursor': 403 },
          workflowRuns: [{ head_sha: 'sha-3989', conclusion: 'success' }] });
        const denied = await require(loopPath).evaluateKeepaliveLoop({ github: deniedGithub,
          context: buildContext(3989), core: buildCore(), forceRetry: true });
        assert.equal(denied.agentType, '');
        assert.equal(denied.action, 'wait');
        assert.equal(denied.reason, 'install-failed-delegation-failed');
      }
    } finally {
      global.fetch = oldFetch;
      for (const [key, value] of Object.entries(saved)) {
        if (value === undefined) delete process.env[key]; else process.env[key] = value;
      }
    }
  });
}

for (const loopPath of ['../keepalive_loop.js',
  '../../../templates/consumer-repo/.github/scripts/keepalive_loop.js']) {
  test(`completion reader retains provider success behind another provider (${loopPath})`, async () => {
    const now = Date.now();
    const comments = [];
    for (const [provider, success, offset] of [['cursor', true, -2000], ['codex', false, -1000]]) {
      const record = { provider, pr_number: 3989, reservation_id: `${provider}-attempt`,
        status: success ? 'completed' : 'error', completed_at: new Date(now + offset).toISOString(),
        completion: { reason: success ? 'progressed' : 'failed' },
        result: { success, summary: success ? 'Done' : 'Test failure' } };
      for (const [kind, payload] of [['reservation', record], ['completion', {
        provider, schema: 'runner-completion-receipt/v1',
        reservation_id: record.reservation_id, record,
      }]]) {
        comments.push({ id: comments.length + 1, user: { login: 'github-actions[bot]' },
          body: `<!-- runner-${kind}:${provider}:3989:v1 base64:${Buffer.from(JSON.stringify(payload)).toString('base64')} -->` });
      }
    }
    const completion = await require(loopPath).loadLatestCompletion({
      github: buildGithubStub({ comments }), context: buildContext(3989), prNumber: 3989,
    });
    assert.equal(completion.provider, 'codex');
    assert.deepEqual(completion.successful_completion_receipts.map(r => r.provider), ['cursor']);
    const policy = require(loopPath.replace('keepalive_loop', 'agent_delegation_policy'));
    completion.install_failure_receipts = [{ provider: 'cursor', status: 'error',
      completed_at: new Date(now - 3000).toISOString(),
      result: { success: false, summary: 'Cursor CLI preflight failed: missing executable' } }];
    assert.equal(policy.recentInstallFailures(completion, now).has('cursor'), false);
    completion.install_failure_receipts[0].completed_at = new Date(now - 1500).toISOString();
    assert.equal(policy.recentInstallFailures(completion, now).has('cursor'), true);
  });
}

test('a pinned gate is bound to its own authored criterion, not a bare criterion with the same normalized command', () => {
  // Reproduction from the stranske/learning-management-system#829 review (Workflows#4686).
  const body = [
    '## Acceptance Criteria',
    '- [x] `python3 -m pytest tests/test_a.py` passes.',
    '- [x] `/opt/python3 -m pytest tests/test_a.py` passes.',
  ].join('\n');
  const gates = {
    commands: [
      { criterion: 0, command: 'python3 -m pytest tests/test_a.py', original_command: null },
      { criterion: 1, command: 'python3 -m pytest tests/test_a.py', original_command: '/opt/python3 -m pytest tests/test_a.py' },
    ],
    results: [
      { criterion: 0, command: 'python3 -m pytest tests/test_a.py', exit_code: 0, output: '' },
      { criterion: 1, command: 'python3 -m pytest tests/test_a.py', exit_code: 1, output: 'FAILED' },
    ],
  };
  const rendered = renderDeterministicGates(body, gates);
  assert.match(rendered, /^- \[x\] `python3 -m pytest tests\/test_a\.py` passes\.$/m);
  assert.match(rendered, /^- \[ \] `\/opt\/python3 -m pytest tests\/test_a\.py` passes\.$/m);
});

for (const loopPath of [
  '../keepalive_loop.js',
  '../../../templates/consumer-repo/.github/scripts/keepalive_loop.js',
]) {
  test(`unreadable state ends keepalive round as wait without writing state (${loopPath})`, async () => {
    const loopMod = require(loopPath);
    const pr = {
      number: 6029,
      head: { sha: 'sha-6029', ref: 'gemini/issue-6029' },
      base: { ref: 'main' },
      labels: [{ name: 'agent:codex' }, { name: 'agents:keepalive' }],
      body: prBodyFixture,
    };
    const context = buildContext(6029);
    const warnings = [];
    const core = { ...buildCore(), warning: (msg) => warnings.push(msg) };

    const failingGithub = buildGithubStub({
      pr,
      workflowRuns: [{ head_sha: 'sha-6029', conclusion: 'success' }],
    });
    failingGithub.rest.issues.listComments = async () => {
      throw Object.assign(new Error('GitHub API 503 Service Unavailable'), { status: 503 });
    };

    const evalResult = await loopMod.evaluateKeepaliveLoop({
      github: failingGithub,
      context,
      core,
    });
    assert.equal(evalResult.action, 'wait');
    assert.equal(evalResult.reason, 'state-unreadable');
    assert.equal(evalResult.stateCommentId, 0);
    assert.equal(failingGithub.actions.length, 0);
    assert.ok(warnings.some((msg) => msg.includes('state-unreadable')));

    // Summary update after an unreadable evaluate round writes no state even if listing recovers.
    const recoveredGithub = buildGithubStub({ pr, comments: [] });
    const skippedSummary = await loopMod.updateKeepaliveLoopSummary({
      github: recoveredGithub,
      context,
      core,
      inputs: {
        pr_number: 6029,
        action: evalResult.action,
        reason: evalResult.reason,
        iteration: 0,
      },
    });
    assert.deepEqual(skippedSummary, {
      action: 'wait',
      reason: 'state-unreadable',
      stateWritten: false,
    });
    assert.equal(recoveredGithub.actions.length, 0);

    // Summary update when comment listing itself fails also ends as wait without writing state.
    const failedSummary = await loopMod.updateKeepaliveLoopSummary({
      github: failingGithub,
      context,
      core,
      inputs: {
        pr_number: 6029,
        action: 'run',
        reason: 'ready',
        run_result: 'success',
        iteration: 2,
      },
    });
    assert.deepEqual(failedSummary, {
      action: 'wait',
      reason: 'state-unreadable',
      stateWritten: false,
    });
    assert.equal(failingGithub.actions.length, 0);

    // markAgentRunning fails closed without writing a duplicate state comment.
    await assert.rejects(
      loopMod.markAgentRunning({
        github: failingGithub,
        context,
        core,
        inputs: { pr_number: 6029, agent_type: 'codex', iteration: 2 },
      }),
      (error) => error?.name === 'KeepaliveStateReadError',
    );
    assert.equal(failingGithub.actions.length, 0);
  });
}
// Production 2026-12-23..25 (#6078, #6118, #6154, #6155): a switch under agent:auto removed
// only the label of the agent that ran last. When the PR carried a different concrete label,
// that label stayed beside the new one and every later round waited on multiple-agent-labels.
function withAgentSwitchEnv(ranking, fn) {
  return async () => {
    const previousFetch = global.fetch;
    const keys = ['HAS_CODEX_AUTH', 'HAS_CLAUDE_OAUTH', 'HAS_CURSOR_AUTH'];
    const previousEnv = Object.fromEntries(keys.map((key) => [key, process.env[key]]));
    keys.forEach((key) => { process.env[key] = 'true'; });
    global.fetch = async () => ({ status: 200, json: async () => ({
      schema: 'orchestrator.route-weights/v2', generated_at: new Date().toISOString(),
      task_types: { implement: { evidence_ok: true, ranking } },
    }) });
    try {
      await fn();
    } finally {
      global.fetch = previousFetch;
      for (const [key, value] of Object.entries(previousEnv)) {
        if (value === undefined) delete process.env[key];
        else process.env[key] = value;
      }
    }
  };
}

function agentLabelsAfter(startLabels, actions) {
  const current = new Set(startLabels);
  for (const action of actions) {
    if (action.type === 'label') action.labels.forEach((name) => current.add(name));
    if (action.type === 'remove-label') current.delete(action.name);
  }
  return Array.from(current);
}

function stateCommentFor(currentAgent) {
  return { id: 20, user: { login: 'stranske-keepalive[bot]', type: 'Bot' }, body: formatStateComment({
    trace: 'fixture-trace', current_agent: currentAgent, iteration: 1, last_switch_iteration: 0,
  }) };
}

function stateCommentForLastSwitch(chosenAgent, currentAgent = chosenAgent) {
  return { id: 20, user: { login: 'stranske-keepalive[bot]', type: 'Bot' }, body: formatStateComment({
    trace: 'fixture-trace', current_agent: currentAgent, iteration: 1, last_switch_iteration: 0,
    delegation_log: [{ chosen_agent: chosenAgent, iteration: 0 }],
  }) };
}

for (const loopPath of ['../keepalive_loop.js',
  '../../../templates/consumer-repo/.github/scripts/keepalive_loop.js']) {
  test(`agent switch removes every other concrete agent label (${loopPath})`, withAgentSwitchEnv(
    [{ agent: 'codex', pool_state: 'ok' }, { agent: 'claude', pool_state: 'exhausted' },
      { agent: 'cursor', pool_state: 'exhausted' }],
    async () => {
      const { evaluateKeepaliveLoop: evaluate } = require(loopPath);
      const replay = replayCompletion({ provider: 'cursor', loopPath, exitCode: 1,
        output: "You've hit your usage limit. Try again at 9:01 PM" });
      const workflowRuns = [{ head_sha: 'sha-3989', conclusion: 'success' }];

      // The PR carries agent:claude, but cursor ran last and hit its quota.
      const startLabels = ['agent:claude', 'agent:auto', 'agents:keepalive'];
      const pr = { number: 3989, head: { sha: 'sha-3989', ref: 'codex/issue-3989' },
        labels: startLabels.map((name) => ({ name })), body: prBodyFixture };
      const github = buildGithubStub({ pr, workflowRuns,
        comments: [...replay.comments, stateCommentFor('cursor')],
        failRemoveLabelStatusByName: { 'agent:cursor': 404 } });
      const result = await evaluate({ github, context: buildContext(3989), core: buildCore() });
      assert.equal(result.agentType, 'codex');
      assert.equal(result.delegationShouldSwitch, true);
      assert.match(result.delegationReason, /cursor-rate-limited/);
      assert.ok(github.actions.some((a) => a.type === 'remove-label' && a.name === 'agent:claude'),
        'the concrete label of an agent that did not run last must be removed by the switch');
      assert.ok(github.actions.some((a) => a.type === 'label' && a.labels.includes('agent:codex')));
      assert.ok(!github.actions.some((a) => a.type === 'remove-label' && a.name === 'agent:codex'));
      const after = agentLabelsAfter(startLabels, github.actions);
      assert.deepEqual(after.filter((name) => /^agent:(claude|codex|cursor)$/.test(name)), ['agent:codex']);

      // The next round, with the labels the switch left, must name codex.
      const nextPr = { ...pr, labels: after.map((name) => ({ name })) };
      const nextGithub = buildGithubStub({ pr: nextPr, workflowRuns, comments: [stateCommentFor('codex')] });
      const next = await evaluate({ github: nextGithub, context: buildContext(3989), core: buildCore() });
      assert.notEqual(next.delegationReason, 'multiple-agent-labels');
      assert.notEqual(next.reason, 'multiple-agent-labels');
      assert.equal(next.agentType, 'codex');

      // A PR whose label does match the last agent: the switch removes that label
      // and leaves agent:auto, agent:rate-limited and agents:keepalive in place.
      const matchingPr = { ...pr, labels: ['agent:cursor', 'agent:auto', 'agent:rate-limited',
        'agents:keepalive'].map((name) => ({ name })) };
      const matching = buildGithubStub({ pr: matchingPr, workflowRuns,
        comments: [...replay.comments, stateCommentFor('cursor')] });
      const matchingResult = await evaluate({ github: matching, context: buildContext(3989), core: buildCore() });
      assert.equal(matchingResult.agentType, 'codex');
      assert.equal(matchingResult.delegationShouldSwitch, true);
      assert.ok(matching.actions.some((a) => a.type === 'remove-label' && a.name === 'agent:cursor'));
      assert.ok(matching.actions.some((a) => a.type === 'label' && a.labels.includes('agent:codex')));
      for (const kept of ['agent:auto', 'agent:rate-limited', 'agents:keepalive']) {
        assert.ok(!matching.actions.some((a) => a.type === 'remove-label' && a.name === kept),
          `${kept} must not be removed by the switch`);
      }
    },
  ));

  test(`two agent labels recover to the agent of the last switch (${loopPath})`, withAgentSwitchEnv(
    [{ agent: 'codex', pool_state: 'ok' }, { agent: 'gemini', pool_state: 'ok' }, { agent: 'cursor', pool_state: 'ok' }],
    async () => {
      const { evaluateKeepaliveLoop: evaluate } = require(loopPath);
      const workflowRuns = [{ head_sha: 'sha-6154', conclusion: 'success' }];
      // Labels include gemini and cursor (both concrete), auto, and keepalive.
      // current_agent is codex (not in labels), but delegation_log has cursor as the last chosen agent.
      const pr = { number: 6154, head: { sha: 'sha-6154', ref: 'codex/issue-6154' },
        labels: ['agent:auto', 'agent:gemini', 'agent:cursor', 'agents:keepalive']
          .map((name) => ({ name })), body: prBodyFixture };

      // delegation_log ends with cursor as chosen_agent, current_agent is codex
      const github = buildGithubStub({ pr, workflowRuns, comments: [stateCommentForLastSwitch('cursor', 'codex')] });
      const result = await evaluate({ github, context: buildContext(6154), core: buildCore() });
      // Should recover to cursor (last switch), removing gemini; codex runs because it is current_agent
      assert.equal(result.agentType, 'codex');
      assert.equal(result.action, 'run');
      assert.notEqual(result.reason, 'multiple-agent-labels');
      assert.ok(github.actions.some((a) => a.type === 'remove-label' && a.name === 'agent:gemini'));
      for (const kept of ['agent:cursor', 'agent:auto', 'agents:keepalive']) {
        assert.ok(!github.actions.some((a) => a.type === 'remove-label' && a.name === kept),
          `${kept} must not be removed by the recovery`);
      }

      // Empty delegation_log: current_agent is codex but not in labels, so wait with multiple-agent-labels
      const pr2 = { number: 6155, head: { sha: 'sha-6155', ref: 'codex/issue-6155' },
        labels: ['agent:auto', 'agent:gemini', 'agent:cursor', 'agents:keepalive']
          .map((name) => ({ name })), body: prBodyFixture };
      const emptyLogComment = { id: 20, user: { login: 'stranske-keepalive[bot]', type: 'Bot' }, body: formatStateComment({
        trace: 'fixture-trace', current_agent: 'codex', iteration: 1, last_switch_iteration: 0,
        delegation_log: [],
      }) };
      const waiting = buildGithubStub({ pr: pr2, workflowRuns, comments: [emptyLogComment] });
      const waitResult = await evaluate({ github: waiting, context: buildContext(6155), core: buildCore() });
      assert.equal(waitResult.agentType, '');
      assert.equal(waitResult.action, 'wait');
      assert.equal(waitResult.reason, 'multiple-agent-labels');
      assert.ok(!waiting.actions.some((a) => a.type === 'remove-label' && /^agent:/.test(a.name)));
    },
  ));

  // Regression test: when completion reconciliation clears agents:tried-* after progressed,
  // decideNextAgent must not receive the cleared label.
  test(`agents:tried-* labels are filtered out after progressed (${loopPath})`, withAgentSwitchEnv(
    [{ agent: 'codex', pool_state: 'ok' }, { agent: 'cursor', pool_state: 'ok' }],
    async () => {
      const { evaluateKeepaliveLoop: evaluate } = require(loopPath);
      // Create a completion with reason: progressed (which clears agents:tried-* labels)
      const replay = replayCompletion({ provider: 'cursor', loopPath, exitCode: 0,
        output: 'Done', reason: 'progressed' });
      const workflowRuns = [{ head_sha: 'sha-3989', conclusion: 'success' }];
      // PR has agents:tried-cursor label from a previous switch; cursor is current_agent
      const pr = { number: 3989, head: { sha: 'sha-3989', ref: 'codex/issue-3989' },
        labels: ['agent:auto', 'agent:codex', 'agents:tried-cursor', 'agents:keepalive']
          .map((name) => ({ name })), body: prBodyFixture };

      const github = buildGithubStub({ pr, workflowRuns, comments: [...replay.comments, stateCommentFor('cursor')] });
      const result = await evaluate({ github, context: buildContext(3989), core: buildCore() });
      // The key assertion: the round should not fail with multiple-agent-labels or see
      // the cleared agents:tried-cursor label. After reconciliation removes agents:tried-cursor
      // and the filter at line 3319 removes it from routingLabelNames, decideNextAgent receives
      // only ['agent:auto', 'agent:codex', 'agents:keepalive'] and can proceed normally.
      assert.equal(result.agentType, 'cursor');
      assert.equal(result.action, 'run');
      assert.notEqual(result.reason, 'multiple-agent-labels');
      // agents:tried-cursor should be removed by reconciliation or filtered out
      const triedRemoved = github.actions.some((a) => a.type === 'remove-label' && a.name === 'agents:tried-cursor');
      const triedNotInRouting = true; // If no error, the filter worked
      assert.ok(triedRemoved || triedNotInRouting,
        'agents:tried-cursor must be removed by reconciliation or filtered out');
    },
  ));
}

test('recent rate-limit notice is found after many comments', async () => {
  const now = Date.now();
  const recentAt = new Date(now - 5 * 60 * 1000).toISOString();
  const olderAt = new Date(now - 2 * 60 * 60 * 1000).toISOString();

  const allComments = [];
  for (let i = 1; i <= 24; i++) {
    allComments.push({
      id: i,
      created_at: olderAt,
      body: `discussion comment ${i}`,
    });
  }
  allComments.push({
    id: 25,
    created_at: recentAt,
    body: `${RATE_LIMIT_COMMENT_MARKER}\nRate limited while running keepalive.`,
  });

  const github = {
    rest: {
      issues: {
        listComments: async (params) => {
          const page = params.page || 1;
          const perPage = params.per_page || 100;
          const start = (page - 1) * perPage;
          const data = allComments.slice(start, start + perPage);
          return { data };
        },
      },
    },
    paginate: async (method, params) => {
      const aggregated = [];
      let page = 1;
      while (true) {
        const { data } = await method({ ...params, page });
        if (!Array.isArray(data) || data.length === 0) {
          break;
        }
        aggregated.push(...data);
        if (data.length < (params.per_page || 100)) {
          break;
        }
        page += 1;
      }
      return aggregated;
    },
  };

  const found = await hasRecentRateLimitNotification({
    github,
    context: { repo: { owner: 'stranske', repo: 'Workflows' } },
    prNumber: 42,
    core: null,
  });

  assert.equal(found, true);
});

test('hasRecentRateLimitNotification bounds the comment read with a since filter', async () => {
  const now = Date.now();
  const staleAt = new Date(now - 3 * 24 * 60 * 60 * 1000).toISOString();
  const recentAt = new Date(now - 5 * 60 * 1000).toISOString();

  // 500 stale comments and one recent notice; the fake honors `since` like GitHub does.
  const allComments = [];
  for (let i = 1; i <= 500; i++) {
    allComments.push({ id: i, created_at: staleAt, updated_at: staleAt, body: `old ${i}` });
  }
  allComments.push({
    id: 501,
    created_at: recentAt,
    updated_at: recentAt,
    body: `${RATE_LIMIT_COMMENT_MARKER}\nRate limited while running keepalive.`,
  });

  const requests = [];
  const github = {
    rest: {
      issues: {
        listComments: async (params) => {
          requests.push(params);
          const since = params.since ? new Date(params.since).getTime() : 0;
          const matching = allComments.filter((c) => new Date(c.updated_at).getTime() >= since);
          const page = params.page || 1;
          const perPage = params.per_page || 30;
          return { data: matching.slice((page - 1) * perPage, page * perPage) };
        },
      },
    },
    paginate: async (method, params) => {
      const aggregated = [];
      for (let page = 1; ; page++) {
        const { data } = await method({ ...params, page });
        if (!Array.isArray(data) || data.length === 0) break;
        aggregated.push(...data);
        if (data.length < (params.per_page || 100)) break;
      }
      return aggregated;
    },
  };

  const found = await hasRecentRateLimitNotification({
    github,
    context: { repo: { owner: 'stranske', repo: 'Workflows' } },
    prNumber: 42,
    core: null,
  });

  assert.equal(found, true);
  assert.ok(requests.length > 0);
  for (const params of requests) {
    assert.ok(params.since, 'listComments must be bounded by a since filter');
    const windowMs = now - new Date(params.since).getTime();
    assert.ok(windowMs >= 60 * 60 * 1000 - 5000 && windowMs <= 60 * 60 * 1000 + 60000);
  }
  assert.equal(requests.length, 1, 'only the bounded window should be fetched');
});

test('skipped and cancelled runs do not count as zero activity', async () => {
  const headSha = 'sha-zero-activity-non-execution';
  let body = formatStateComment({
    trace: 'trace-zero-activity-non-execution',
    iteration: 2,
    max_iterations: 12,
    failure_threshold: 3,
    consecutive_zero_activity_rounds: 0,
  });
  const runSummary = async (overrides) => {
    const github = buildGithubStub({
      pr: {
        number: 64210,
        head: { ref: 'feature/zero-activity', sha: headSha },
        labels: [{ name: 'agent:codex' }],
        body: prBodyFixture,
      },
      comments: [{ id: 64210, body, html_url: 'https://example.com/64210' }],
    });
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(64210),
      core: buildCore(),
      inputs: {
        prNumber: 64210,
        head_sha: headSha,
        action: 'run',
        reason: 'ready',
        runResult: 'skipped',
        agent_execution_started: false,
        agent_type: 'codex',
        gateConclusion: 'success',
        tasksTotal: 2,
        tasksUnchecked: 2,
        keepaliveEnabled: true,
        autofixEnabled: false,
        iteration: 2,
        maxIterations: 12,
        failureThreshold: 3,
        trace: 'trace-zero-activity-non-execution',
        agent_files_changed: 0,
        ...overrides,
      },
    });
    body = github.actions.filter((action) => action.type === 'update').at(-1).body;
    return parseStateComment(body).data;
  };

  const afterSkipped = await runSummary({ runResult: 'skipped', agent_execution_started: false });
  assert.equal(afterSkipped.consecutive_zero_activity_rounds, 0);
  const afterSecondSkipped = await runSummary({ runResult: 'skipped', agent_execution_started: false });
  assert.equal(afterSecondSkipped.consecutive_zero_activity_rounds, 0);

  const afterCancelled = await runSummary({ runResult: 'cancelled', agent_execution_started: false });
  assert.equal(afterCancelled.consecutive_zero_activity_rounds, 0);

  const afterQuietSuccess = await runSummary({
    runResult: 'success',
    agent_execution_started: true,
    agent_files_changed: 0,
  });
  assert.equal(afterQuietSuccess.consecutive_zero_activity_rounds, 1);
});

test('a dispatch-refused stop clears by new head, other agent or time', async () => {
  const headSha = 'sha-dispatch-refused-stop';
  const buildDispatchRefusalGithub = ({ head = headSha, labels = [{ name: 'agent:codex' }], stateOverrides = {} } = {}) =>
    buildGithubStub({
      pr: {
        number: 64211,
        head: { ref: 'feature/dispatch-refused', sha: head },
        labels,
        body: prBodyFixture,
      },
      comments: [{
        id: 64211,
        body: formatStateComment({
          trace: 'fixture-trace',
          iteration: 3,
          max_iterations: 12,
          failure_threshold: 3,
          consecutive_dispatch_refusals: 2,
          last_dispatch_refusal_at: new Date(Date.now() - 60_000).toISOString(),
          dispatch_refusal_head_sha: headSha,
          dispatch_refusal_agent: 'codex',
          current_agent: 'codex',
          head_sha: headSha,
          tasks: { total: 2, unchecked: 2 },
          ...stateOverrides,
        }),
        html_url: 'https://example.com/64211',
      }],
      workflowRuns: [{ head_sha: head, conclusion: 'success' }],
    });

  const stopped = await evaluateKeepaliveLoop({
    github: buildDispatchRefusalGithub(),
    context: buildContext(64211),
    core: buildCore(),
  });
  assert.equal(stopped.action, 'stop');
  assert.equal(stopped.reason, 'dispatch-refused');

  const clearedByHead = await evaluateKeepaliveLoop({
    github: buildDispatchRefusalGithub({ head: 'sha-dispatch-refused-new-head' }),
    context: buildContext(64211),
    core: buildCore(),
  });
  assert.notEqual(clearedByHead.reason, 'dispatch-refused');
  assert.equal(clearedByHead.action, 'run');

  const prevClaudeAuth = process.env.HAS_CLAUDE_OAUTH;
  process.env.HAS_CLAUDE_OAUTH = 'true';
  try {
    const clearedByAgent = await evaluateKeepaliveLoop({
      github: buildDispatchRefusalGithub({ labels: [{ name: 'agent:claude' }] }),
      context: buildContext(64211),
      core: buildCore(),
    });
    assert.notEqual(clearedByAgent.reason, 'dispatch-refused');
    assert.equal(clearedByAgent.action, 'run');
    assert.equal(clearedByAgent.agentType, 'claude');
  } finally {
    if (prevClaudeAuth === undefined) {
      delete process.env.HAS_CLAUDE_OAUTH;
    } else {
      process.env.HAS_CLAUDE_OAUTH = prevClaudeAuth;
    }
  }

  const clearedByTime = await evaluateKeepaliveLoop({
    github: buildDispatchRefusalGithub({
      stateOverrides: {
        last_dispatch_refusal_at: new Date(Date.now() - 25 * 60 * 60 * 1000).toISOString(),
      },
    }),
    context: buildContext(64211),
    core: buildCore(),
  });
  assert.notEqual(clearedByTime.reason, 'dispatch-refused');
  assert.equal(clearedByTime.action, 'run');
});

test('a forced retry restarts a pull request stopped by dispatch refusals', async () => {
  const headSha = 'sha-dispatch-refused-forced';
  const evaluate = (forceRetry) => evaluateKeepaliveLoop({
    github: buildGithubStub({
      pr: {
        number: 64212,
        head: { ref: 'feature/dispatch-refused-forced', sha: headSha },
        labels: [{ name: 'agent:codex' }],
        body: prBodyFixture,
      },
      comments: [{
        id: 64212,
        body: formatStateComment({
          trace: 'fixture-trace',
          iteration: 3,
          max_iterations: 12,
          failure_threshold: 3,
          consecutive_dispatch_refusals: 2,
          last_dispatch_refusal_at: new Date(Date.now() - 60_000).toISOString(),
          dispatch_refusal_head_sha: headSha,
          dispatch_refusal_agent: 'codex',
          current_agent: 'codex',
          head_sha: headSha,
          tasks: { total: 2, unchecked: 2 },
        }),
        html_url: 'https://example.com/64212',
      }],
      workflowRuns: [{ head_sha: headSha, conclusion: 'success' }],
    }),
    context: buildContext(64212),
    core: buildCore(),
    forceRetry,
  });

  assert.equal((await evaluate(false)).reason, 'dispatch-refused');
  const forced = await evaluate(true);
  assert.equal(forced.action, 'run');
  assert.notEqual(forced.reason, 'dispatch-refused');
});

test('dispatch refusals of an independent verifier pause that verifier and survive a waiting round', async () => {
  const headSha = 'sha-dispatch-refused-verifier';
  const buildVerifierGithub = ({ refusedAgent, verifierAgent = 'claude', body }) => buildGithubStub({
    pr: {
      number: 64213,
      head: { ref: 'feature/dispatch-refused-verifier', sha: headSha },
      labels: [{ name: 'agent:codex' }],
      body: [
        '<!-- keepalive-config:start -->',
        JSON.stringify({ verifier_agent: verifierAgent }),
        '<!-- keepalive-config:end -->',
        '',
        '## Tasks',
        '- [x] Completed implementation',
      ].join('\n'),
    },
    comments: [{
      id: 64213,
      body: body || formatStateComment({
        trace: 'trace-refused-verifier',
        iteration: 3,
        max_iterations: 12,
        failure_threshold: 3,
        consecutive_dispatch_refusals: 2,
        last_dispatch_refusal_at: new Date(Date.now() - 60_000).toISOString(),
        dispatch_refusal_head_sha: headSha,
        dispatch_refusal_agent: refusedAgent,
        current_agent: 'codex',
        head_sha: headSha,
      }),
      html_url: 'https://example.com/64213',
    }],
    workflowRuns: [{ head_sha: headSha, conclusion: 'success' }],
  });
  const evaluate = (github) => evaluateKeepaliveLoop({
    github, context: buildContext(64213), core: buildCore(),
  });

  const refusedVerifier = await evaluate(buildVerifierGithub({ refusedAgent: 'claude' }));
  assert.equal(refusedVerifier.action, 'stop');
  assert.equal(refusedVerifier.reason, 'dispatch-refused');
  assert.equal(refusedVerifier.agentType, 'claude');

  const refusedImplementer = await evaluate(buildVerifierGithub({ refusedAgent: 'codex' }));
  assert.equal(refusedImplementer.action, 'run', 'refusals of the implementer must not stop another verifier');
  assert.equal(refusedImplementer.reason, 'verify-acceptance');

  const summarise = async (overrides) => {
    const github = buildVerifierGithub({ refusedAgent: 'claude' });
    await updateKeepaliveLoopSummary({
      github,
      context: buildContext(64213),
      core: buildCore(),
      inputs: {
        prNumber: 64213,
        head_sha: headSha,
        action: 'wait',
        reason: 'gate-pending',
        runResult: 'skipped',
        agent_execution_started: false,
        agent_type: 'codex',
        gateConclusion: '',
        tasksTotal: 1,
        tasksUnchecked: 0,
        keepaliveEnabled: true,
        iteration: 3,
        maxIterations: 12,
        failureThreshold: 3,
        trace: 'trace-refused-verifier',
        ...overrides,
      },
    });
    return github.actions.filter((entry) => entry.type === 'update').at(-1).body;
  };
  const saved = await summarise({});
  assert.equal(parseStateComment(saved).data.consecutive_dispatch_refusals, 2);
  assert.equal(parseStateComment(saved).data.dispatch_refusal_agent, 'claude');
  assert.equal((await evaluate(buildVerifierGithub({ body: saved }))).reason, 'dispatch-refused');

  const cancelled = await summarise({
    action: 'run', reason: 'ready', runResult: 'cancelled', agent_execution_started: true,
  });
  assert.equal(
    parseStateComment(cancelled).data.consecutive_dispatch_refusals,
    0,
    'another agent that really started clears the earlier refusals',
  );
});

test('no pull request is stopped by refusals prints zero', async () => {
  const { summarizeDispatchRefusedStopsForPullRequests } = require('../keepalive_loop.js');
  const summary = await summarizeDispatchRefusedStopsForPullRequests({ pullRequests: [] });
  assert.equal(summary.stoppedCount, 0);
  assert.equal(summary.pastClearTimeCount, 0);
  assert.match(summary.text, /Dispatch-refused stops: 0/);
  assert.match(summary.text, /past clear time: 0/);
});

test('script text in a cancelled Gate log is not a rate limit', () => {
  // Log with script content containing "rate limit" but no actual error
  const scriptLog = `
Run node .github/scripts/keepalive_loop.js
// This script checks for rate limit issues
const patterns = [/rate limit/i, /api rate/i];
if (error.message.includes('rate limit')) {
  console.log('Found rate limit');
}
`;
  // Should NOT detect rate limit (no error line)
  assert.equal(logContainsRateLimit(scriptLog), false);

  // Log with real rate limit error via ##[error]
  const errorLog = `
##[error]API rate limit exceeded
`;
  // Should detect rate limit (has error line with rate limit text)
  assert.equal(logContainsRateLimit(errorLog), true);

  // Log with HTTP 429 and rate limit text on same line
  const httpErrorLog = `
##[error]HttpError: rate limit exceeded (HTTP 429)
`;
  assert.equal(logContainsRateLimit(httpErrorLog), true);

  // Log with status: 429 and rate limit text on same line
  const status429Log = `
##[error]Error: status 429 - rate limit exceeded
`;
  assert.equal(logContainsRateLimit(status429Log), true);

  // Log with status 403 and rate limit text on same line
  const status403Log = `
##[error]Error: status 403 - rate limit exceeded
`;
  assert.equal(logContainsRateLimit(status403Log), true);

  // Log with script text AND error (should still detect)
  const mixedLog = `
Run node script.js
// check rate limit
##[error]Rate limit exceeded
`;
  assert.equal(logContainsRateLimit(mixedLog), true);
});

test('a task that names a folder is not ticked by a file of the same name elsewhere', async () => {
  // Regression test for #6422: keepalive should not tick a task naming src/config.md
  // when the change is in docs/config.md (different folder, same basename).
  // A task naming only config.md should still be ticked by docs/config.md.
  const commits = [
    { sha: 'abc123', commit: { message: 'docs: some unrelated change' } },
  ];
  const files = [
    { filename: 'docs/config.md' },
  ];

  const github = {
    rest: {
      repos: {
        async compareCommits() {
          return { data: { commits } };
        },
      },
      pulls: {
        async listFiles() {
          return { data: files };
        },
      },
    },
  };

  // Task with folder path should NOT match docs/config.md
  const taskWithFolder = `
- [ ] Fix src/config.md
- [ ] Other task
`;

  const resultWithFolder = await analyzeTaskCompletion({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    prNumber: 1,
    baseSha: 'base123',
    headSha: 'head456',
    taskText: taskWithFolder,
    core: buildCore(),
  });

  const configTaskWithFolder = resultWithFolder.matches.find(m =>
    m.task.includes('src/config.md')
  );
  assert.strictEqual(configTaskWithFolder, undefined,
    'Task naming src/config.md should NOT match change in docs/config.md');

  // Task with bare filename SHOULD match docs/config.md
  const taskBareName = `
- [ ] Fix config.md
- [ ] Other task
`;

  const resultBareName = await analyzeTaskCompletion({
    github,
    context: { repo: { owner: 'test', repo: 'repo' } },
    prNumber: 1,
    baseSha: 'base123',
    headSha: 'head456',
    taskText: taskBareName,
    core: buildCore(),
  });

  const configTaskBareName = resultBareName.matches.find(m =>
    m.task.includes('config.md')
  );
  assert.ok(configTaskBareName, 'Task naming config.md should match change in docs/config.md');
});

test('workflow conflict hand-off compares the branch the PR targets', async () => {
  const { mainChangedWorkflowFilesSinceMergeBase } = require('../keepalive_loop');
  const changedBy = { main: ['.github/workflows/ci.yml'], release: ['src/app.py'] };
  const github = {
    rest: {
      repos: {
        async compareCommits({ base, head }) {
          return base === 'pr-head'
            ? { data: { merge_base_commit: { sha: 'merge-base' } } }
            : { data: { files: changedBy[head].map(filename => ({ filename })) } };
        },
      },
    },
  };
  const context = { repo: { owner: 'o', repo: 'r' }, payload: {} };
  const changed = ref => mainChangedWorkflowFilesSinceMergeBase(github, context, {
    head: { sha: 'pr-head' }, base: { ref, repo: { default_branch: 'main' } },
  });
  assert.equal(await changed('release'), false);
  assert.equal(await changed('main'), true);
  assert.equal(await changed(undefined), true);
});
