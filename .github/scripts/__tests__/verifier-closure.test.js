'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {
  sourceHash, closingRule, closureDecision, closeVerifiedSources, hasOpenSiblingPullRequest,
} = require('../verifier_closure.js');
const {
  hasOpenSiblingPullRequest: templateHasOpenSiblingPullRequest,
  closeVerifiedSources: templateCloseVerifiedSources,
} = require('../../../templates/consumer-repo/.github/scripts/verifier_closure.js');
function githubWithNoSiblingPr(rest) {
  return {
    paginate: {
      iterator: () => (async function* () {
        yield { data: [] };
      })(),
    },
    rest,
  };
}

const mergeSha = 'a'.repeat(40);
const body = '## Acceptance Criteria\n- [ ] `pytest tests/test_gate.py` passes';
const command = { criterion: 0, command: 'pytest tests/test_gate.py' };
const plan = { issue_number: 123, repository: 'owner/repo', pr_number: 5,
  head_sha: mergeSha, source_hash: sourceHash(body), commands: [command] };
const result = { ...plan, results: [{ ...command, exit_code: 0 }] };
const ci = [{ head_sha: mergeSha, conclusion: 'success' }];
const input = { verdict: 'UNVERIFIABLE_INPUT', mergeSha, plan, result, ci, currentBody: body };

test('PASS closes; incomplete input closes only with exact merge gate and CI PASS', () => {
  assert.equal(closingRule({ ...input, verdict: 'PASS', result: undefined }), 'verifier-pass');
  assert.equal(closingRule(input), 'unverifiable-input+gate+ci');
});

test('PASS without merge CI refuses with pass-without-ci', () => {
  for (const ci of [undefined, [], [{ head_sha: 'b'.repeat(40), conclusion: 'success' }]]) {
    const candidate = { ...input, verdict: 'PASS', ci };
    assert.equal(closingRule(candidate), null);
    assert.equal(closureDecision(candidate).reason, 'pass-without-ci');
  }
});

test('PASS requires every CI row successful and bound to the merge SHA', () => {
  for (const row of [
    { head_sha: 'b'.repeat(40), conclusion: 'success' },
    { head_sha: mergeSha, conclusion: 'failure' },
    { head_sha: mergeSha, conclusion: 'success', error_category: 'permission' },
  ]) assert.equal(closingRule({ ...input, verdict: 'PASS', ci: [...ci, row] }), null);
});

const ciPlan = { ...plan, commands: [], gate_source: 'required-ci' };
const ciResult = { ...ciPlan, results: [] };
const ciInput = { ...input, plan: ciPlan, result: ciResult };
test('no acceptance commands uses required merge CI as the deterministic gate', () => {
  assert.equal(closingRule(ciInput), 'unverifiable-input+gate+ci');
  assert.equal(closureDecision(ciInput).gate_source, 'required-ci');
  assert.equal(closureDecision(input).gate_source, 'acceptance-commands');
});
for (const [name, changes] of Object.entries({
  'empty CI': { ci: [] },
  'stale CI': { ci: [{ head_sha: 'b'.repeat(40), conclusion: 'success' }] },
  'red CI': { ci: [{ head_sha: mergeSha, conclusion: 'failure' }] },
  'pending CI': { ci: [{ head_sha: mergeSha, conclusion: 'queued' }] },
  'missing result': { result: undefined },
  'changed source': { currentBody: body + 'more' },
  'unbound gate source': { result: { ...ciResult, gate_source: undefined } },
  'wrong PR': { result: { ...ciResult, pr_number: 999 } },
  'command gate failed': { plan, result: { ...result, results: [{ ...command, exit_code: 1 }] } },
})) {
  test(`required-CI fallback refuses ${name}`, () => assert.equal(closingRule({ ...ciInput, ...changes }), null));
}

for (const verdict of ['CONCERNS', 'FAIL', 'ERROR', 'unknown']) {
  test(`${verdict} never closes despite green gates and CI`, () => {
    assert.equal(closingRule({ ...input, verdict }), null);
  });
}
for (const [name, changes] of Object.entries({
  'missing gate': { result: undefined },
  'failed gate': { result: { ...result, results: [{ ...command, exit_code: 1 }] } },
  'stale gate': { result: { ...result, head_sha: 'b'.repeat(40) } },
  'partial gate': { result: { ...result, results: [] } },
  'wrong command': { result: { ...result, results: [{ ...command, command: 'true', exit_code: 0 }] } },
  'no extracted commands': { plan: { ...plan, commands: [] } },
  'changed acceptance': { currentBody: body + '\nNew requirement' },
  'failed CI': { ci: [{ head_sha: mergeSha, conclusion: 'failure' }] },
  'stale CI': { ci: [{ head_sha: 'b'.repeat(40), conclusion: 'success' }] },
  'pending CI': { ci: [{ head_sha: mergeSha, conclusion: 'in_progress' }] },
  'missing CI': { ci: [] },
})) {
  test(`incomplete input stays open with ${name}`, () => assert.equal(closingRule({ ...input, ...changes }), null));
}

test('an open sibling pull request keeps the issue open', async () => {
  const siblingBody = 'Partial work.\n\n<!-- meta:issue:123 -->\n\nCloses #123';
  const openPulls = [{ number: 99, state: 'open', body: siblingBody, title: 'feat: part one' }];
  const messages = [];
  const writes = [];
  const github = {
    paginate: {
      iterator: () => (async function* () {
        yield { data: openPulls };
      })(),
    },
    rest: {
      pulls: {
        get: async () => ({ data: { merged: true, merge_commit_sha: mergeSha } }),
        list: async () => ({ data: openPulls }),
      },
      issues: {
        get: async () => ({ data: { body, state: 'open' } }),
        createComment: async args => writes.push(args),
        update: async args => writes.push(args),
      },
    },
  };
  const options = {
    github,
    core: { info: message => messages.push(message), warning: () => {} },
    context: { repo: { owner: 'owner', repo: 'repo' } },
    verdict: 'PASS',
    mergeSha,
    prNumber: 5,
    plans: [plan],
    results: [result],
    ci,
  };
  assert.deepEqual(await closeVerifiedSources(options), []);
  assert.deepEqual(writes, []);
  assert.equal(messages[0], 'owner/repo#123: kept open — open-sibling-pull-request');
});

test('failed open sibling pull request search keeps the issue open', async () => {
  const messages = [];
  const github = {
    paginate: {
      iterator: () => {
        throw new Error('search unavailable');
      },
    },
    rest: {
      pulls: {
        get: async () => ({ data: { merged: true, merge_commit_sha: mergeSha } }),
        list: async () => { throw new Error('search unavailable'); },
      },
      issues: {
        get: async () => ({ data: { body, state: 'open' } }),
        createComment: async () => {},
        update: async () => {},
      },
    },
  };
  const options = {
    github,
    core: { info: message => messages.push(message), warning: () => {} },
    context: { repo: { owner: 'owner', repo: 'repo' } },
    verdict: 'PASS',
    mergeSha,
    prNumber: 5,
    plans: [plan],
    results: [result],
    ci,
  };
  assert.deepEqual(await closeVerifiedSources(options), []);
  assert.equal(messages[0], 'owner/repo#123: kept open — open-sibling-pull-request-search-failed');
});

test('an open sibling with a repository-qualified closing reference keeps the issue open', async () => {
  const siblingBody = 'Partial work.\n\nCloses owner/repo#123';
  const openPulls = [{ number: 99, state: 'open', body: siblingBody, title: 'feat: part one' }];
  const messages = [];
  const writes = [];
  const github = {
    paginate: {
      iterator: () => (async function* () {
        yield { data: openPulls };
      })(),
    },
    rest: {
      pulls: {
        get: async () => ({ data: { merged: true, merge_commit_sha: mergeSha } }),
      },
      issues: {
        get: async () => ({ data: { body, state: 'open' } }),
        createComment: async args => writes.push(args),
        update: async args => writes.push(args),
      },
    },
  };
  assert.deepEqual(await closeVerifiedSources({
    github,
    core: { info: message => messages.push(message), warning: () => {} },
    context: { repo: { owner: 'owner', repo: 'repo' } },
    verdict: 'PASS',
    mergeSha,
    prNumber: 5,
    plans: [plan],
    results: [result],
    ci,
  }), []);
  assert.deepEqual(writes, []);
  assert.equal(messages[0], 'owner/repo#123: kept open — open-sibling-pull-request');
});

test('an open sibling closing another repository does not block closure', async () => {
  const siblingBody = 'Tracks cross-repo work.\n\nCloses other/repo#123';
  const openPulls = [{ number: 99, state: 'open', body: siblingBody, title: 'feat: external' }];
  const writes = [];
  const github = {
    paginate: {
      iterator: () => (async function* () {
        yield { data: openPulls };
      })(),
    },
    rest: {
      pulls: {
        get: async () => ({ data: { merged: true, merge_commit_sha: mergeSha } }),
      },
      issues: {
        get: async () => ({ data: { body, state: 'open' } }),
        createComment: async args => writes.push(args),
        update: async args => writes.push(args),
      },
    },
  };
  assert.deepEqual(await closeVerifiedSources({
    github,
    context: { repo: { owner: 'owner', repo: 'repo' } },
    verdict: 'PASS',
    mergeSha,
    prNumber: 5,
    plans: [plan],
    results: [result],
    ci,
  }), [123]);
  assert.equal(writes[1].state, 'closed');
});

test('an open sibling with multiple explicit closing targets keeps the issue open', async () => {
  const siblingBody = 'Closes #124\n\nCloses #123';
  const openPulls = [{ number: 88, state: 'open', body: siblingBody, title: 'feat: bundle' }];
  const messages = [];
  const writes = [];
  const github = {
    paginate: {
      iterator: () => (async function* () {
        yield { data: openPulls };
      })(),
    },
    rest: {
      pulls: {
        get: async () => ({ data: { merged: true, merge_commit_sha: mergeSha } }),
      },
      issues: {
        get: async () => ({ data: { body, state: 'open' } }),
        createComment: async args => writes.push(args),
        update: async args => writes.push(args),
      },
    },
  };
  assert.deepEqual(await closeVerifiedSources({
    github,
    core: { info: message => messages.push(message), warning: () => {} },
    context: { repo: { owner: 'owner', repo: 'repo' } },
    verdict: 'PASS',
    mergeSha,
    prNumber: 5,
    plans: [plan],
    results: [result],
    ci,
  }), []);
  assert.deepEqual(writes, []);
  assert.equal(messages[0], 'owner/repo#123: kept open — open-sibling-pull-request');
});

test('open sibling scan exhausts pagination past the prior three-page cap', async () => {
  const sibling = { number: 200, state: 'open', body: 'Closes #123', title: 'late sibling' };
  async function* pages() {
    for (let page = 0; page < 4; page += 1) {
      yield { data: page === 3 ? [sibling] : [] };
    }
  }
  const github = {
    paginate: { iterator: () => pages() },
    rest: { pulls: { list: async () => ({ data: [] }) } },
  };
  assert.equal(await hasOpenSiblingPullRequest({
    github,
    owner: 'owner',
    repo: 'repo',
    issueNumber: 123,
    excludingPrNumber: 5,
  }), true);
});

test('an issue without an open sibling pull request is still closed', async () => {
  const writes = [];
  const github = {
    paginate: {
      iterator: () => (async function* () {
        yield { data: [{ number: 5, state: 'open', body: '<!-- meta:issue:123 -->', title: 'merged pr' }] };
      })(),
    },
    rest: {
      pulls: {
        get: async () => ({ data: { merged: true, merge_commit_sha: mergeSha } }),
        list: async () => ({ data: [] }),
      },
      issues: {
        get: async () => ({ data: { body, state: 'open' } }),
        createComment: async args => writes.push(args),
        update: async args => writes.push(args),
      },
    },
  };
  const options = {
    github,
    context: { repo: { owner: 'owner', repo: 'repo' } },
    verdict: 'PASS',
    mergeSha,
    prNumber: 5,
    plans: [plan],
    results: [result],
    ci,
  };
  assert.deepEqual(await closeVerifiedSources(options), [123]);
  assert.equal(writes[1].state, 'closed');
});

test('closure posts the named rule before changing issue state, preserves provider verdict', async () => {
  const writes = [];
  const github = githubWithNoSiblingPr({
    pulls: { get: async () => ({ data: { merged: true, merge_commit_sha: mergeSha } }) },
    issues: {
      get: async () => ({ data: { body, state: 'open' } }),
      createComment: async args => writes.push(args),
      update: async args => writes.push(args),
    },
  });
  const options = { github, context: { repo: { owner: 'owner', repo: 'repo' } },
    verdict: 'UNVERIFIABLE_INPUT', mergeSha, prNumber: 5, plans: [plan], results: [result], ci };
  assert.deepEqual(await closeVerifiedSources(options), [123]);
  assert.match(writes[0].body, /unverifiable-input\+gate\+ci/);
  assert.match(writes[0].body, /provider verdict remains UNVERIFIABLE_INPUT/);
  assert.equal(writes[1].state, 'closed');
  writes.length = 0;
  assert.deepEqual(await closeVerifiedSources({ ...options, verdict: 'CONCERNS' }), []);
  assert.deepEqual(writes, []);
});


test('PASS cannot close acceptance text changed since context capture or fresh red merge CI', () => {
  assert.equal(closingRule({ ...input, verdict: 'PASS', currentBody: body + 'new requirement' }), null);
  assert.equal(closingRule({ ...input, verdict: 'PASS', ci: [{head_sha: mergeSha, conclusion: 'failure'}] }), null);
});

for (const conclusion of ['failure', 'timed_out', 'cancelled', 'startup_failure', 'action_required']) {
  test(`PASS cannot close with red merge CI ${conclusion}`, () => {
    assert.equal(closingRule({ ...input, verdict: 'PASS', ci: [{head_sha: mergeSha, conclusion}] }), null);
  });
}

for (const conclusion of ['skipped', 'in_progress', 'queued', 'unknown', null]) {
  test(`PASS refuses non-green required merge CI ${conclusion}`, () => {
    assert.equal(closingRule({ ...input, verdict: 'PASS', ci: [{head_sha: mergeSha, conclusion, required: true}] }), null);
  });
}
test('PASS refuses even explicitly optional skipped CI: every supplied row must succeed', () => {
  assert.equal(closingRule({ ...input, verdict: 'PASS', ci: [{head_sha: mergeSha, conclusion: 'skipped', required: false}] }), null);
});

test('every linked issue logs its outcome, including when nothing closes', async () => {
  const messages = [], writes = [];
  const github = githubWithNoSiblingPr({
    pulls: { get: async () => ({ data: { merged: true, merge_commit_sha: mergeSha } }) },
    issues: {
      get: async ({issue_number}) => {
        if (issue_number === 126) throw new Error('API unavailable');
        return { data: { body, state: issue_number === 124 ? 'closed' : 'open' } };
      },
      createComment: async args => writes.push(args),
      update: async args => writes.push(args),
    },
  });
  const options = { github, core: { info: message => messages.push(message) },
    context: { repo: { owner: 'owner', repo: 'repo' } }, verdict: 'PASS', mergeSha, prNumber: 5,
    plans: [plan, { ...plan, issue_number: 124 },
      { ...plan, issue_number: 125, plan_error: 'closure-plan-unavailable' },
      { ...plan, issue_number: 126 }], results: [], ci: [] };
  assert.deepEqual(await closeVerifiedSources(options), []);
  assert.deepEqual(writes, []);
  assert.deepEqual(messages, [
    'owner/repo#123: kept open — pass-without-ci',
    'owner/repo#124: unchanged — already-closed',
    'owner/repo#125: kept open — closure-plan-unavailable',
    'owner/repo#126: kept open — source-issue-unavailable',
  ]);
  messages.length = 0;
  assert.deepEqual(await closeVerifiedSources({ ...options, verdict: 'FAIL', ci }), []);
  assert.equal(messages[0], 'owner/repo#123: kept open — verdict-FAIL');
  messages.length = 0;
  assert.deepEqual(await closeVerifiedSources({ ...options, verdict: 'UNVERIFIABLE_INPUT',
    plans: [ciPlan], results: [ciResult], ci }), [123]);
  assert.match(messages[0], /closed — unverifiable-input\+gate\+ci; gate_source=required-ci/);
  assert.match(writes[0].body, /gate_source=required-ci/);
});

for (const [name, ci] of Object.entries({
  absent: undefined, empty: [], foreign: [{head_sha: 'b'.repeat(40), conclusion: 'success'}],
  mixed: [{head_sha: mergeSha, conclusion: 'success'}, {head_sha: 'b'.repeat(40), conclusion: 'success'}],
  queryError: [{head_sha: mergeSha, conclusion: 'success', error_category: 'api_error'}],
})) {
  test(`PASS retains source with ${name} CI evidence`, () => {
    assert.equal(closingRule({...input, verdict: 'PASS', ci}), null);
  });
}

function githubWithOpenPulls(openPulls, restOverrides = {}) {
  return {
    paginate: {
      iterator: () => (async function* () {
        yield { data: openPulls };
      })(),
    },
    rest: {
      pulls: {
        list: async () => ({ data: openPulls }),
        ...restOverrides.pulls,
      },
      ...restOverrides,
    },
  };
}

test('an open release PR whose only issue reference is a changelog entry does not count as a sibling PR', async () => {
  const changelogBody = [
    ':robot: I have created a release *beep* *boop*',
    '---',
    '',
    '## [1.68.0](https://github.com/stranske/Workflows/compare/v1.67.1...v1.68.0) (2026-12-29)',
    '',
    '### Bug Fixes',
    '',
    '* **#6533:** correct agent:retry docs and stop test writing repo root ([#6608](https://github.com/stranske/Workflows/issues/6608)) ([d60dc4e](https://github.com/stranske/Workflows/commit/d60dc4e4163dd00ebf7710fd38484fb75475d5eb))',
    '',
    '---',
    'This PR was generated with [Release Please](https://github.com/googleapis/release-please).',
  ].join('\n');
  const releasePull = {
    number: 6604,
    state: 'open',
    title: 'chore(main): release 1.68.0',
    user: { login: 'agents-workflows-bot[bot]' },
    labels: [{ name: 'autorelease: pending' }],
    head: {
      ref: 'release-please--branches--main',
      repo: { full_name: 'stranske/Workflows' },
    },
    base: {
      ref: 'main',
      repo: { full_name: 'stranske/Workflows' },
    },
    body: changelogBody,
  };
  // Also check the raw changelog body without release branch/repo metadata so
  // multiline heading/bullet parsing cannot match `### Bug Fixes\n\n* **#6533:**`.
  const changelogOnlyPull = {
    number: 6605,
    state: 'open',
    title: 'docs: preview changelog',
    body: changelogBody,
  };

  for (const [label, checkSibling, closeSources] of [
    ['source', hasOpenSiblingPullRequest, closeVerifiedSources],
    ['template', templateHasOpenSiblingPullRequest, templateCloseVerifiedSources],
  ]) {
    for (const pull of [releasePull, changelogOnlyPull]) {
      assert.equal(
        await checkSibling({
          github: githubWithOpenPulls([pull]),
          owner: 'stranske',
          repo: 'Workflows',
          issueNumber: 6533,
          excludingPrNumber: 6608,
        }),
        false,
        `${label}: PR #${pull.number} must not count as a sibling PR`,
      );
    }

    const writes = [];
    const issuePlan = {
      ...plan,
      issue_number: 6533,
      repository: 'stranske/Workflows',
      pr_number: 6608,
    };
    const issueResult = { ...issuePlan, results: [{ ...command, exit_code: 0 }] };
    const github = githubWithOpenPulls([releasePull], {
      pulls: {
        get: async () => ({ data: { merged: true, merge_commit_sha: mergeSha } }),
      },
      issues: {
        get: async () => ({ data: { body, state: 'open' } }),
        createComment: async args => writes.push(args),
        update: async args => writes.push(args),
      },
    });
    assert.deepEqual(
      await closeSources({
        github,
        context: { repo: { owner: 'stranske', repo: 'Workflows' } },
        verdict: 'PASS',
        mergeSha,
        prNumber: 6608,
        plans: [issuePlan],
        results: [issueResult],
        ci,
      }),
      [6533],
      `${label}: PASS closure must not be blocked by the open release PR`,
    );
    assert.equal(writes[1].state, 'closed');
  }
});

test('bound non-issue automation PRs with same-line closing text do not block closure, while untrusted ones still do', async () => {
  const syncMetadata = {
    schema: 'workflows-consumer-sync-pr/v1',
    consumer_repo: 'stranske/Fine-Art-Archive',
    source_repository: 'stranske/Workflows',
    source_sha: 'b'.repeat(40),
    plan_id: `sha256:${'a'.repeat(64)}`,
    source_commit: 'b'.repeat(40),
    sync_branch: 'sync/workflows-delivery',
  };
  const promotionMarker = `<!-- dependency-repair-promotion:v1 ${JSON.stringify({
    source_pr: 2795,
    source_base_sha: 'a'.repeat(40),
    source_head_sha: 'b'.repeat(40),
    promotion_base_sha: 'c'.repeat(40),
  })} -->`;

  const nonSiblings = [
    {
      name: 'bound release-please PR authored by workflows app with same-line fixes #6533',
      owner: 'stranske',
      repo: 'Workflows',
      pull: {
        number: 6604,
        state: 'open',
        title: 'chore(main): release 1.68.0',
        user: { login: 'agents-workflows-bot[bot]' },
        body: '### Bug Fixes\n\n* **verifier:** fixes #6533 in release notes',
        head: { ref: 'release-please--branches--main', repo: { full_name: 'stranske/Workflows' } },
        base: { ref: 'main', repo: { full_name: 'stranske/Workflows' } },
      },
    },
    {
      name: 'bound release-please PR authored by github-actions[bot] with same-line fixes #6533',
      owner: 'stranske',
      repo: 'Workflows',
      pull: {
        number: 6606,
        state: 'open',
        title: 'chore(main): release 1.68.0',
        user: { login: 'github-actions[bot]' },
        body: '### Bug Fixes\n\n* **verifier:** fixes #6533 in release notes',
        head: { ref: 'release-please--branches--main', repo: { full_name: 'stranske/Workflows' } },
        base: { ref: 'main', repo: { full_name: 'stranske/Workflows' } },
      },
    },
    {
      name: 'bound consumer sync PR with resolved: #6533',
      owner: 'stranske',
      repo: 'Fine-Art-Archive',
      pull: {
        number: 701,
        state: 'open',
        title: 'chore: sync workflow templates',
        body: `- AGENTS.md (Incident: resolved: #6533)\n<!-- workflows-consumer-sync:v1 ${JSON.stringify(syncMetadata)} -->`,
        head: { ref: 'sync/workflows-delivery', repo: { full_name: 'stranske/Fine-Art-Archive' } },
        base: { ref: 'main', repo: { full_name: 'stranske/Fine-Art-Archive' } },
        labels: [{ name: 'sync' }, { name: 'automated' }, { name: 'workflow:source-sync' }],
      },
    },
    {
      name: 'trusted dependency repair promotion PR with Fixes #6533',
      owner: 'stranske',
      repo: 'Workflows',
      pull: {
        number: 702,
        state: 'open',
        title: 'fix(deps): promote repair',
        body: `${promotionMarker}\nFixes #6533`,
        head: { ref: 'agent/deps-repair-2795', repo: { full_name: 'stranske/Workflows' } },
        base: { ref: 'main', repo: { full_name: 'stranske/Workflows' } },
        labels: [{ name: 'dependency:repair-promotion' }, { name: 'workflow:source-dependabot' }],
      },
    },
    {
      name: 'bound verifier corpus harvest PR with meta:issue and Closes #6533',
      owner: 'stranske',
      repo: 'Workflows',
      pull: {
        number: 703,
        state: 'open',
        title: 'chore(verifier): harvest corpus',
        body: '<!-- meta:issue:6533 -->\nCloses #6533',
        head: { ref: 'verifier-corpus-harvest/auto', repo: { full_name: 'stranske/Workflows' } },
        base: { ref: 'main', repo: { full_name: 'stranske/Workflows' } },
        labels: [{ name: 'automation' }, { name: 'model-selection' }],
      },
    },
  ];

  const realSiblings = [
    {
      name: 'human-authored same-repo PR on release-please branch with Closes #6533',
      owner: 'stranske',
      repo: 'Workflows',
      pull: {
        number: 800,
        state: 'open',
        title: 'chore(main): release 1.68.0',
        user: { login: 'human' },
        body: 'Closes #6533',
        head: { ref: 'release-please--branches--main', repo: { full_name: 'stranske/Workflows' } },
        base: { ref: 'main', repo: { full_name: 'stranske/Workflows' } },
      },
    },
    {
      name: 'same-repo release-please branch missing author metadata with Closes #6533',
      owner: 'stranske',
      repo: 'Workflows',
      pull: {
        number: 804,
        state: 'open',
        title: 'chore(main): release 1.68.0',
        user: {},
        body: 'Closes #6533',
        head: { ref: 'release-please--branches--main', repo: { full_name: 'stranske/Workflows' } },
        base: { ref: 'main', repo: { full_name: 'stranske/Workflows' } },
      },
    },
    {
      name: 'fork PR spoofing release-please branch name with Closes #6533',
      owner: 'stranske',
      repo: 'Workflows',
      pull: {
        number: 801,
        state: 'open',
        title: 'chore(main): release 1.68.0',
        user: { login: 'github-actions[bot]' },
        body: 'Closes #6533',
        head: { ref: 'release-please--branches--main', repo: { full_name: 'fork/Workflows' } },
        base: { ref: 'main', repo: { full_name: 'stranske/Workflows' } },
      },
    },
    {
      name: 'unbound release-please branch without repo metadata and same-line Closes #6533',
      owner: 'stranske',
      repo: 'Workflows',
      pull: {
        number: 802,
        state: 'open',
        title: 'chore(main): release 1.68.0',
        user: { login: 'github-actions[bot]' },
        body: 'Closes #6533',
        head: { ref: 'release-please--branches--main' },
      },
    },
    {
      name: 'unbound sync PR missing controlled labels with Closes #6533',
      owner: 'stranske',
      repo: 'Fine-Art-Archive',
      pull: {
        number: 803,
        state: 'open',
        title: 'chore: sync workflow templates',
        body: `Closes #6533\n<!-- workflows-consumer-sync:v1 ${JSON.stringify(syncMetadata)} -->`,
        head: { ref: 'sync/workflows-delivery', repo: { full_name: 'stranske/Fine-Art-Archive' } },
        base: { ref: 'main', repo: { full_name: 'stranske/Fine-Art-Archive' } },
        labels: [{ name: 'sync' }],
      },
    },
  ];

  const previousAuthor = process.env.RELEASE_PLEASE_AUTHOR;
  delete process.env.RELEASE_PLEASE_AUTHOR;
  try {
    for (const [label, checkSibling] of [
      ['source', hasOpenSiblingPullRequest],
      ['template', templateHasOpenSiblingPullRequest],
    ]) {
      for (const tc of nonSiblings) {
        assert.equal(
          await checkSibling({
            github: githubWithOpenPulls([tc.pull]),
            owner: tc.owner,
            repo: tc.repo,
            issueNumber: 6533,
            excludingPrNumber: 6608,
          }),
          false,
          `${label}: ${tc.name}`,
        );
      }
      for (const tc of realSiblings) {
        assert.equal(
          await checkSibling({
            github: githubWithOpenPulls([tc.pull]),
            owner: tc.owner,
            repo: tc.repo,
            issueNumber: 6533,
            excludingPrNumber: 6608,
          }),
          true,
          `${label}: ${tc.name}`,
        );
      }
    }
  } finally {
    if (previousAuthor === undefined) delete process.env.RELEASE_PLEASE_AUTHOR;
    else process.env.RELEASE_PLEASE_AUTHOR = previousAuthor;
  }
});

test('release-please exclusion requires configured RELEASE_PLEASE_AUTHOR and keeps human siblings open', async () => {
  const previousAuthor = process.env.RELEASE_PLEASE_AUTHOR;
  process.env.RELEASE_PLEASE_AUTHOR = 'release-service[bot]';
  try {
    const basePull = {
      number: 810,
      state: 'open',
      title: 'chore(main): release 1.68.0',
      body: 'Closes #6533',
      head: { ref: 'release-please--branches--main', repo: { full_name: 'stranske/Workflows' } },
      base: { ref: 'main', repo: { full_name: 'stranske/Workflows' } },
    };
    const configuredReleasePull = { ...basePull, user: { login: 'release-service[bot]' } };
    const humanPull = { ...basePull, user: { login: 'human' } };
    const issuePlan = {
      ...plan,
      issue_number: 6533,
      repository: 'stranske/Workflows',
      pr_number: 6608,
    };
    const issueResult = { ...issuePlan, results: [{ ...command, exit_code: 0 }] };

    for (const [label, checkSibling, closeSources] of [
      ['source', hasOpenSiblingPullRequest, closeVerifiedSources],
      ['template', templateHasOpenSiblingPullRequest, templateCloseVerifiedSources],
    ]) {
      assert.equal(
        await checkSibling({
          github: githubWithOpenPulls([configuredReleasePull]),
          owner: 'stranske',
          repo: 'Workflows',
          issueNumber: 6533,
          excludingPrNumber: 6608,
        }),
        false,
        `${label}: configured RELEASE_PLEASE_AUTHOR is excluded`,
      );
      for (const nonMatchingUser of [
        { login: 'human' },
        { login: 'github-actions[bot]' },
        { login: 'agents-workflows-bot[bot]' },
        {},
      ]) {
        assert.equal(
          await checkSibling({
            github: githubWithOpenPulls([{ ...basePull, user: nonMatchingUser }]),
            owner: 'stranske',
            repo: 'Workflows',
            issueNumber: 6533,
            excludingPrNumber: 6608,
          }),
          true,
          `${label}: author ${JSON.stringify(nonMatchingUser)} must count as a sibling`,
        );
      }

      const humanWrites = [];
      const humanMessages = [];
      const humanGithub = githubWithOpenPulls([humanPull], {
        pulls: {
          get: async () => ({ data: { merged: true, merge_commit_sha: mergeSha } }),
        },
        issues: {
          get: async () => ({ data: { body, state: 'open' } }),
          createComment: async args => humanWrites.push(args),
          update: async args => humanWrites.push(args),
        },
      });
      assert.deepEqual(
        await closeSources({
          github: humanGithub,
          core: { info: message => humanMessages.push(message), warning: () => {} },
          context: { repo: { owner: 'stranske', repo: 'Workflows' } },
          verdict: 'PASS',
          mergeSha,
          prNumber: 6608,
          plans: [issuePlan],
          results: [issueResult],
          ci,
        }),
        [],
        `${label}: human-authored PR on release-please branch must keep issue open`,
      );
      assert.deepEqual(humanWrites, []);
      assert.equal(
        humanMessages[0],
        'stranske/Workflows#6533: kept open — open-sibling-pull-request',
      );

      const publisherWrites = [];
      const publisherGithub = githubWithOpenPulls([configuredReleasePull], {
        pulls: {
          get: async () => ({ data: { merged: true, merge_commit_sha: mergeSha } }),
        },
        issues: {
          get: async () => ({ data: { body, state: 'open' } }),
          createComment: async args => publisherWrites.push(args),
          update: async args => publisherWrites.push(args),
        },
      });
      assert.deepEqual(
        await closeSources({
          github: publisherGithub,
          context: { repo: { owner: 'stranske', repo: 'Workflows' } },
          verdict: 'PASS',
          mergeSha,
          prNumber: 6608,
          plans: [issuePlan],
          results: [issueResult],
          ci,
        }),
        [6533],
        `${label}: configured RELEASE_PLEASE_AUTHOR PR must not block closure`,
      );
      assert.equal(publisherWrites[1].state, 'closed');
    }
  } finally {
    if (previousAuthor === undefined) delete process.env.RELEASE_PLEASE_AUTHOR;
    else process.env.RELEASE_PLEASE_AUTHOR = previousAuthor;
  }
});
