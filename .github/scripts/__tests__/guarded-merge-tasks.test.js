'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(
  path.join(__dirname, '../../../templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml'),
  'utf8',
);
const start = source.indexOf('            function countUnchecked(text)');
const end = source.indexOf('            async function loadPullRequest', start);
assert.ok(start >= 0 && end > start, 'guarded merge task helpers must exist in the template');
const context = { ...require('../source_context.js') };
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);
const complete = {
  body: [
    '<!-- meta:issue:1061 -->',
    'Closes #1061',
    '<!-- auto-status-summary:start -->',
    '## Automated Status Summary',
    '#### Tasks',
    '- [x] Implementation',
    '#### Acceptance Criteria',
    '- [x] Tests pass',
    '<!-- auto-status-summary:end -->',
  ].join('\n'),
};
const snapshot = { issueNumber: 1061, body: '- [ ] Implementation\n- [ ] Tests pass', updatedAt: '2026-11-02T00:00:00Z', failure: '' };
test('completed PR tasks drain despite unchanged source issue boxes (#4389)', () => {
  assert.equal(context.uncheckedTaskFailure(complete, snapshot), '');
});

test('completion regression rejects counting raw issue boxes and passes after restoration', async () => {
  const { c, actions, comments } = mergeScanHarness();
  const uncheckedTaskFailure = c.uncheckedTaskFailure;
  const reason = 'Refusing auto-merge: linked issue/PR has unchecked tasks.';
  // Restore the latch at its original decision point using the fetched source,
  // without changing checkbox parsing or editing the protected workflow.
  c.uncheckedTaskFailure = (pr, linkedIssueSnapshot) =>
    uncheckedTaskFailure(pr, linkedIssueSnapshot)
    || (c.countUnchecked(linkedIssueSnapshot?.body) > 0 ? reason : '');
  assert.equal(c.uncheckedTaskFailure(complete, {
    ...snapshot, body: snapshot.body.replaceAll('[ ]', '[x]'),
  }), '', 'the deliberate break must depend on the supplied source snapshot');
  const assertCompletedPrCanMerge = async () => {
    await c.runScan();
    assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
      ['output', 'merged', '[42]'],
    ]);
  };
  await assert.rejects(assertCompletedPrCanMerge, { code: 'ERR_ASSERTION' });
  assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [
    ['warning', `PR #42: ${reason}`],
  ]);
  assert.equal(comments[0].body,
    `${refusalMarker}\nHead: current-head\nTask precheck refused: ${reason}`);
  assert.equal(actions.some(([kind]) => kind === 'merge'), false);
  assert.equal(actions.some(([kind, message]) => kind === 'info'
    && message.includes('Runtime AC merge guard passed')), false);

  c.uncheckedTaskFailure = uncheckedTaskFailure;
  actions.length = 0;
  await assertCompletedPrCanMerge();
  assert.equal(actions.some(([kind, message]) => kind === 'info'
    && message === 'Runtime AC merge guard passed for PR #42.'), true);
  const merged = actions.find(([kind]) => kind === 'merge')[1];
  assert.equal(merged.sha, 'current-head');
  assert.equal(actions.some(([kind]) => ['warning', 'create', 'update'].includes(kind)), false);
});

test('fetched source issue stays advisory when the managed PR block is complete', async () => {
  const requests = [];
  const client = { rest: { issues: {
    get: async (args) => {
      requests.push({ ...args });
      return { data: { body: snapshot.body, updated_at: snapshot.updatedAt } };
    },
  } } };
  // These helpers resolve globals at invocation; restore them even on an assertion failure.
  Object.assign(context, { owner: 'o', repo: 'r', withRetry: (fn) => fn(client) });
  try {
    const fetched = await context.linkedIssueTaskSnapshot(complete);
    assert.deepEqual(requests, [{ owner: 'o', repo: 'r', issue_number: 1061 }]);
    assert.equal(fetched.body, snapshot.body);
    assert.equal(fetched.updatedAt, snapshot.updatedAt);
    assert.equal(context.uncheckedTaskFailure(complete, fetched), '');
  } finally {
    delete context.owner;
    delete context.repo;
    delete context.withRetry;
  }
});

for (const task of ['Implementation', 'Tests pass']) {
  test(`unchecked managed ${task} task refuses merge even when the source is complete`, () => {
    const pr = { body: complete.body.replace(`- [x] ${task}`, `- [ ] ${task}`) };
    const checkedSource = { ...snapshot, body: snapshot.body.replaceAll('[ ]', '[x]') };
    assert.match(context.uncheckedTaskFailure(pr, checkedSource), /unchecked tasks/);
  });
}

for (const checkbox of ['- [ ]', '* [ ]', '+ [ ]', '1. [ ]', '2) [ ]']) {
  for (const position of ['before', 'after']) {
    test(`reviewer task ${checkbox} ${position} the managed block refuses merge`, () => {
      const request = `${checkbox} Reviewer request\r\n`;
      const body = position === 'before' ? request + complete.body : complete.body + '\n' + request;
      assert.match(context.uncheckedTaskFailure({ body }, snapshot), /unchecked tasks/);
      assert.equal(context.uncheckedTaskFailure({ body: body.replace('[ ]', '[x]') }, snapshot), '');
    });
  }
}

test('quoted source-issue mirror does not override completed managed PR tasks', () => {
  const mirror = snapshot.body.split('\n').map((line) => `> ${line}`).join('\n');
  assert.equal(context.uncheckedTaskFailure({ body: complete.body + '\n' + mirror }, snapshot), '');
});

test('reviewer-added PR task still refuses merge', () => {
  assert.match(context.uncheckedTaskFailure({ ...complete, body: complete.body + '\n- [ ] Reviewer request' }, snapshot), /unchecked tasks/);
});
test('source identity and snapshot failures still refuse merge', () => {
  assert.match(context.uncheckedTaskFailure(complete), /Unable to bind/);
  assert.match(context.uncheckedTaskFailure(complete, { ...snapshot, issueNumber: 99 }), /Unable to bind/);
  assert.equal(context.uncheckedTaskFailure(complete, { ...snapshot, failure: 'API unavailable' }), 'API unavailable');
});

for (const unavailable of ['missing version', 'read failure']) {
  test(`source ${unavailable} still refuses a PR with complete tasks`, async () => {
    const client = { rest: { issues: { get: async () => {
      if (unavailable === 'read failure') throw new Error('API unavailable');
      return { data: { body: snapshot.body } };
    } } } };
    Object.assign(context, { owner: 'o', repo: 'r', withRetry: (fn) => fn(client) });
    try {
      const fetched = await context.linkedIssueTaskSnapshot(complete);
      assert.equal(fetched.issueNumber, 1061);
      assert.match(fetched.failure, /refusing to merge blind/);
      assert.equal(context.uncheckedTaskFailure(complete, fetched), fetched.failure);
    } finally {
      delete context.owner;
      delete context.repo;
      delete context.withRetry;
    }
  });
}

test('ambiguous source metadata cannot bypass source validation', () => {
  const pr = { body: complete.body + '\n<!-- meta:issue:99 -->' };
  assert.match(context.uncheckedTaskFailure(pr, snapshot), /Ambiguous linked issue/);
});

const refusalMarker = '<!-- agents-guarded-merge-result:v1 -->';

function refusalHarness({ login = 'owner', actor = { login: 'Owner' }, credentialSource = 'SERVICE_BOT_PAT', comments = [], failAt = '' } = {}) {
  const actions = [];
  const c = {
    authenticatedLogin: login, owner: 'o', repo: 'r',
    core: {
      warning: (message) => actions.push(['warning', message]),
      info: (message) => actions.push(['info', message]),
    },
    github: { rest: { issues: {
      listComments() {},
      updateComment: async (args) => {
        actions.push(['update', args]);
        if (failAt === 'update') throw new Error('update unavailable');
        const comment = comments.find((item) => item.id === args.comment_id);
        comment.body = args.body;
      },
      createComment: async (args) => {
        actions.push(['create', args]);
        if (failAt === 'create') throw new Error('create unavailable');
        comments.push({ id: 100, user: { login: 'owner' }, body: args.body });
      },
    }, users: { getAuthenticated: async () => {
      actions.push(['identity']);
      if (failAt === 'identity') throw new Error('identity unavailable');
      return { data: actor };
    } } } },
    withRetry: (fn) => fn(c.github),
    paginateWithRetry: async (method, args) => {
      assert.equal(method, c.github.rest.issues.listComments);
      assert.deepEqual({ ...args }, { owner: 'o', repo: 'r', issue_number: 42, per_page: 100 });
      actions.push(['list']);
      if (failAt === 'list') throw new Error('list unavailable');
      return comments;
    },
    // Mock guardedMergeCredentialSource to return a consistent source for tests
    guardedMergeCredentialSource: () => credentialSource,
    process: { env: {} },
  };
  vm.createContext(c);
  const report = source.slice(source.indexOf('            async function reportTaskRefusal'), source.indexOf('            async function loadPullRequest'));
  vm.runInContext(report, c);
  return { c, actions, comments };
}

test('workflow-token task refusal reuses only a bot receipt without GET /user', async () => {
  const comments = [
    { id: 1, user: { login: 'github-actions[bot]', type: 'User' }, body: refusalMarker },
    { id: 2, user: { login: 'owner', type: 'Bot' }, body: refusalMarker },
    { id: 3, user: { login: 'github-actions[bot]', type: 'Bot' }, body: refusalMarker },
  ];
  const { c, actions } = refusalHarness({
    login: '', credentialSource: 'github.token', comments, failAt: 'identity',
  });
  await c.reportTaskRefusal(42, 'first-head', 'first refusal');
  await c.reportTaskRefusal(42, 'next-head', 'next refusal');
  assert.deepEqual(actions.filter(([kind]) => kind === 'update').map(([, args]) => args.comment_id), [3, 3]);
  assert.equal(comments[2].body, `${refusalMarker}\nHead: next-head\nTask precheck refused: next refusal`);
  assert.equal(comments[0].body, refusalMarker);
  assert.equal(comments[1].body, refusalMarker);
  assert.equal(actions.some(([kind]) => kind === 'identity' || kind === 'create'), false);
});

for (const ownership of [
  { name: 'matching IDs despite renamed login', actor: { id: 7, login: 'new-owner' }, user: { id: 7, login: 'old-owner' }, owned: true },
  { name: 'mismatching IDs despite matching login', actor: { id: 7, login: 'owner' }, user: { id: 8, login: 'owner' }, owned: false },
  { name: 'missing actor ID uses case-insensitive login', actor: { login: 'Owner' }, user: { id: 7, login: 'OWNER' }, owned: true },
  { name: 'missing comment ID uses case-insensitive login', actor: { id: 7, login: 'Owner' }, user: { login: 'OWNER' }, owned: true },
  { name: 'missing ID and foreign login', actor: { id: 7, login: 'owner' }, user: { login: 'foreign' }, owned: false },
]) {
  test(`task refusal ownership: ${ownership.name}`, async () => {
    const comments = [{ id: 5, user: ownership.user, body: refusalMarker }];
    const { c, actions } = refusalHarness({ login: '', actor: ownership.actor, comments });
    await c.reportTaskRefusal(42, 'head', 'unchecked tasks');
    assert.equal(actions.filter(([kind]) => kind === 'identity').length, 1);
    assert.equal(actions.filter(([kind]) => kind === 'update').length, ownership.owned ? 1 : 0);
    assert.equal(actions.filter(([kind]) => kind === 'create').length, ownership.owned ? 0 : 1);
    if (ownership.owned) {
      assert.equal(actions.find(([kind]) => kind === 'update')[1].comment_id, 5);
      assert.equal(comments[0].body, `${refusalMarker}\nHead: head\nTask precheck refused: unchecked tasks`);
    } else {
      assert.equal(comments[0].body, refusalMarker);
    }
  });
}

test('refusal receipt updates only its writer and survives unavailable identity', async () => {
  const { c, actions } = refusalHarness({
    comments: [
      { id: 5, user: { login: 'owner' }, body: refusalMarker },
      { id: 6, user: { login: 'foreign' }, body: refusalMarker },
    ],
    failAt: 'identity',
  });
  await c.reportTaskRefusal(42, 'abc123', 'unchecked tasks');
  const update = actions.find(([kind]) => kind === 'update')[1];
  assert.equal(update.comment_id, 5);
  assert.equal(update.body,
    '<!-- agents-guarded-merge-result:v1 -->\nHead: abc123\nTask precheck refused: unchecked tasks');
  assert.equal(actions[0][1], 'PR #42: unchecked tasks');
  assert.equal(actions.some(([kind]) => kind === 'create'), false);
  actions.length = 0;
  c.authenticatedLogin = '';
  await c.reportTaskRefusal(42, 'abc123', 'unchecked tasks');
  assert.equal(actions.some(([kind]) => kind === 'update'), false);
  const created = actions.find(([kind]) => kind === 'create')[1];
  assert.equal(created.issue_number, 42);
  assert.equal(created.body, update.body);
  assert.equal(actions.some(([kind]) => kind === 'list'), false);
});

test('a first refusal creates a receipt which later refusals reuse with the new head and reason', async () => {
  const { c, actions, comments } = refusalHarness();
  const reason = context.uncheckedTaskFailure({ body: complete.body + '\n- [ ] Reviewer request' }, snapshot);
  assert.match(reason, /unchecked tasks/);
  await c.reportTaskRefusal(42, 'first-head', reason);
  assert.equal(actions[0][0], 'warning');
  assert.equal(actions[0][1], `PR #42: ${reason}`);
  const created = actions.find(([kind]) => kind === 'create')[1];
  assert.deepEqual({ ...created }, {
    owner: 'o', repo: 'r', issue_number: 42,
    body: `${refusalMarker}\nHead: first-head\nTask precheck refused: ${reason}`,
  });

  const nextReason = 'Unable to read linked issue #1061; refusing to merge blind.';
  await c.reportTaskRefusal(42, 'second-head', nextReason);
  assert.equal(actions.filter(([kind]) => kind === 'create').length, 1);
  const updated = actions.find(([kind]) => kind === 'update')[1];
  assert.deepEqual({ ...updated }, {
    owner: 'o', repo: 'r', comment_id: 100,
    body: `${refusalMarker}\nHead: second-head\nTask precheck refused: ${nextReason}`,
  });
  assert.equal(comments.length, 1);
  assert.equal(comments[0].body, updated.body);
});

test('identity lookup finds the newest owned receipt among unrelated and foreign comments', async () => {
  const comments = [
    { id: 30, user: { login: 'owner' }, body: 'Ordinary review comment' },
    { id: 20, user: { login: 'OWNER' }, body: refusalMarker },
    { id: 40, user: { login: 'foreign' }, body: refusalMarker },
    { id: 10, user: { login: 'owner' }, body: refusalMarker },
    { id: 50, body: refusalMarker },
  ];
  const { c, actions } = refusalHarness({ login: '', comments });
  await c.reportTaskRefusal(42, 'head', 'unchecked tasks');
  const updated = actions.find(([kind]) => kind === 'update')[1];
  assert.equal(updated.comment_id, 20);
  assert.equal(actions.filter(([kind]) => kind === 'identity').length, 1);
  assert.equal(actions.some(([kind]) => kind === 'create'), false);
  for (const id of [10, 40, 50]) {
    assert.equal(comments.find((comment) => comment.id === id).body, refusalMarker);
  }
  assert.equal(comments.find((comment) => comment.id === 30).body, 'Ordinary review comment');
});

test('a foreign receipt or an ordinary owned comment does not prevent creating a refusal receipt', async () => {
  const comments = [
    { id: 5, user: { login: 'owner' }, body: 'Ordinary review comment' },
    { id: 6, user: { login: 'foreign' }, body: refusalMarker },
  ];
  const { c, actions } = refusalHarness({ comments });
  await c.reportTaskRefusal(42, 'head', 'unchecked tasks');
  assert.equal(actions.filter(([kind]) => kind === 'create').length, 1);
  assert.equal(actions.some(([kind]) => kind === 'update'), false);
  assert.equal(comments[0].body, 'Ordinary review comment');
  assert.equal(comments[1].body, refusalMarker);
});

for (const failAt of ['list', 'create', 'update']) {
  test(`${failAt} failure preserves the refusal warning and reports receipt publication failure`, async () => {
    const comments = failAt === 'update'
      ? [{ id: 5, user: { login: 'owner' }, body: refusalMarker }]
      : [];
    const { c, actions } = refusalHarness({ comments, failAt });
    await assert.doesNotReject(c.reportTaskRefusal(42, 'head', 'unchecked tasks'));
    assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [
      ['warning', 'PR #42: unchecked tasks'],
      ['warning', `Unable to publish task refusal for #42: ${failAt} unavailable`],
    ]);
    if (failAt !== 'create') assert.equal(actions.some(([kind]) => kind === 'create'), false);
  });
}

function finalGuardHarness({ finalBody = complete.body, boundaryBody = finalBody } = {}) {
  const harness = refusalHarness();
  const { c, actions } = harness;
  let reads = 0;
  Object.assign(c, require('../source_context.js'), {
    label: 'automerge',
    GENERATED_DELIVERY_HOLD_LABEL: 'delivery:hold',
    runtimeAcRequirement: () => ({ required: false }),
    reviewWindowObservation: async () => ({ observedAtMs: 0 }),
    reviewWindowRemainingMs: async () => 0,
    loadPullRequest: async () => {
      reads += 1;
      actions.push(['pull', reads]);
      return {
        body: reads === 1 ? finalBody : boundaryBody,
        head: { sha: 'current-head' }, base: { ref: 'main' },
        mergeable_state: 'clean', draft: false, labels: [{ name: 'automerge' }],
      };
    },
    checkStateFailure: async (head) => {
      actions.push(['checks', head]);
      return '';
    },
    activeReviewThreadFailure: async (prNumber) => {
      actions.push(['threads', prNumber]);
      return '';
    },
  });
  c.github.rest.repos = { get: async () => ({ data: { default_branch: 'main' } }) };
  c.github.rest.issues.get = async (args) => {
    actions.push(['issue', { ...args }]);
    return { data: { body: snapshot.body, updated_at: snapshot.updatedAt } };
  };
  // Run the shipped task helpers and final guard together, retaining the real
  // source snapshot fetch and refusal publisher instead of stubbing their results.
  vm.runInContext(source.slice(start, end), c);
  const guardStart = source.indexOf('            async function finalMergeGuardFailure(');
  const guardEnd = source.indexOf('            const listedIssues =', guardStart);
  assert.ok(guardStart >= 0 && guardEnd > guardStart, 'final merge guard must exist');
  vm.runInContext(source.slice(guardStart, guardEnd), c);
  return harness;
}

test('final merge guard accepts complete PR tasks with unchecked source tasks at both snapshots', async () => {
  const { c, actions } = finalGuardHarness();
  assert.equal(await c.finalMergeGuardFailure(42, 'current-head'), '');
  assert.deepEqual(actions.filter(([kind]) => kind === 'pull'), [['pull', 1], ['pull', 2]]);
  assert.deepEqual(actions.filter(([kind]) => kind === 'issue'), [
    ['issue', { owner: 'o', repo: 'r', issue_number: 1061 }],
    ['issue', { owner: 'o', repo: 'r', issue_number: 1061 }],
  ]);
  assert.deepEqual(actions.filter(([kind]) => kind === 'checks'), [
    ['checks', 'current-head'], ['checks', 'current-head'],
  ]);
  assert.deepEqual(actions.filter(([kind]) => kind === 'threads'), [
    ['threads', 42], ['threads', 42],
  ]);
  assert.equal(actions.some(([kind]) => ['warning', 'create', 'update'].includes(kind)), false);
});

test('final snapshot task refusal publishes the warning and PR receipt before returning', async () => {
  const { c, actions, comments } = finalGuardHarness({
    finalBody: complete.body + '\n- [ ] Reviewer request',
  });
  const reason = await c.finalMergeGuardFailure(42, 'current-head');
  assert.match(reason, /unchecked tasks/);
  assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [
    ['warning', `PR #42: ${reason}`],
  ]);
  assert.equal(comments.length, 1);
  assert.equal(comments[0].body,
    `${refusalMarker}\nHead: current-head\nTask precheck refused: ${reason}`);
  assert.equal(actions.some(([kind]) => kind === 'checks'), false);
  assert.deepEqual(actions.filter(([kind]) => kind === 'pull'), [['pull', 1]]);
});

test('a reviewer task introduced only at the merge boundary still refuses merge', async () => {
  const { c, actions, comments } = finalGuardHarness({
    boundaryBody: complete.body + '\n- [ ] Late reviewer request',
  });
  const reason = await c.finalMergeGuardFailure(42, 'current-head');
  assert.match(reason, /Final merge-boundary task validation failed: .*unchecked tasks/);
  assert.deepEqual(actions.filter(([kind]) => kind === 'pull'), [['pull', 1], ['pull', 2]]);
  assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [
    ['warning', `PR #42: ${reason}`],
  ]);
  assert.equal(comments.length, 1);
  assert.equal(comments[0].body,
    `${refusalMarker}\nHead: current-head\nTask precheck refused: ${reason}`);
});

function mergeScanHarness({ body = complete.body, finalBody = body, boundaryBody = finalBody } = {}) {
  const harness = finalGuardHarness({ finalBody: body });
  const { c, actions } = harness;
  const loadPullRequest = c.loadPullRequest;
  const listComments = c.paginateWithRetry;
  let pullReads = 0;
  const summary = {
    addHeading() {},
    addRaw() { return this; },
    addEOL() { return this; },
    addTable: (rows) => actions.push(['summary', rows]),
    write: async () => actions.push(['summary-written']),
  };
  Object.assign(c, require('../runtime_ac_merge_guard.js'), {
    context: { payload: { pull_request: { number: 42 } } },
    defaultBranch: 'main',
    placeholder: /^agents\/[a-z][a-z0-9_-]*-\d+\.md$/i,
    summary,
    reviewWindowObservations: new Map(),
    reviewObservationKey: (number, head) => `${number}@${head}`,
    primeReviewWindows: async () => {},
    reviewGuardFailure: async (number, pr) => ({ pr, failure: '' }),
    loadPullRequest: async (number) => {
      const pr = await loadPullRequest(number);
      pullReads += 1;
      // The first read establishes the head observation; the second scans tasks.
      const currentBody = pullReads <= 2 ? body : pullReads === 3 ? finalBody : boundaryBody;
      return { ...pr, body: currentBody, user: { type: 'Bot' } };
    },
    paginateWithRetry: async (method, args) => {
      if (method === c.github.rest.issues.listForRepo) {
        return [{ number: 42, pull_request: {} }];
      }
      if (method === c.github.rest.pulls.listFiles) {
        return [{ filename: 'src/implementation.js' }];
      }
      return listComments(method, args);
    },
  });
  c.core.setOutput = (name, value) => actions.push(['output', name, value]);
  c.core.setFailed = (message) => assert.fail(message);
  c.github.rest.issues.listForRepo = () => {};
  c.github.rest.issues.listLabelsOnIssue = async () => ({ data: [{ name: 'automerge' }] });
  c.github.rest.issues.removeLabel = async (args) => actions.push(['remove-label', args]);
  c.github.rest.pulls = {
    listFiles() {},
    merge: async (args) => {
      actions.push(['merge', args]);
      return { data: { merged: true } };
    },
  };
  // Exercise the shipped scan's call sites as well as its real task helpers,
  // final guard and runtime acceptance guard. No live API mutation is made.
  const scanStart = source.indexOf('            const listedIssues =');
  assert.ok(scanStart >= 0, 'guarded merge scan must exist');
  vm.runInContext(`async function runScan() {\n${source.slice(scanStart)}\n}`, c);
  return harness;
}

test('guarded scan publishes and reuses a refusal receipt before the runtime guard', async () => {
  const { c, actions, comments } = mergeScanHarness({
    body: complete.body + '\n- [ ] Reviewer request',
  });
  await c.runScan();
  await c.runScan();
  const reason = 'Refusing auto-merge: linked issue/PR has unchecked tasks.';
  assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [
    ['warning', `PR #42: ${reason}`], ['warning', `PR #42: ${reason}`],
  ]);
  assert.equal(actions.filter(([kind]) => kind === 'create').length, 1);
  assert.equal(actions.filter(([kind]) => kind === 'update').length, 1);
  assert.equal(comments.length, 1);
  assert.equal(comments[0].body,
    `${refusalMarker}\nHead: current-head\nTask precheck refused: ${reason}`);
  assert.equal(actions.some(([kind]) => kind === 'merge'), false);
  assert.equal(actions.some(([kind, message]) =>
    kind === 'info' && message.includes('Runtime AC merge guard passed')), false);
  assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
    ['output', 'merged', '[]'], ['output', 'merged', '[]'],
  ]);
});

for (const phase of ['initial scan', 'final snapshot']) {
  test(`refusal visibility regression detects a missing publisher at the ${phase} and passes after restoration`, async () => {
    const uncheckedBody = complete.body + '\n- [ ] Reviewer request';
    const { c, actions, comments } = mergeScanHarness({
      body: phase === 'initial scan' ? uncheckedBody : complete.body,
      finalBody: uncheckedBody,
    });
    const publish = c.reportTaskRefusal;
    const reason = 'Refusing auto-merge: linked issue/PR has unchecked tasks.';
    const assertVisibleRefusal = async () => {
      await c.runScan();
      assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
        ['output', 'merged', '[]'],
      ]);
      assert.equal(actions.some(([kind]) => kind === 'merge'), false);
      assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [
        ['warning', `PR #42: ${reason}`],
      ]);
      assert.equal(comments.length, 1);
      assert.equal(comments[0].body,
        `${refusalMarker}\nHead: current-head\nTask precheck refused: ${reason}`);
    };

    // Removing the publication must fail the visibility contract even though
    // the refusal itself still prevents merging and reaches the job summary.
    c.reportTaskRefusal = async () => {};
    try {
      await assert.rejects(assertVisibleRefusal, { code: 'ERR_ASSERTION' });
      assert.equal(comments.length, 0);
      const summaryRows = actions.find(([kind]) => kind === 'summary')[1];
      assert.deepEqual([...summaryRows[1]], phase === 'initial scan'
        ? ['#42', 'skipped', reason]
        : ['#42', 'error', `Merge failed: ${reason}`]);
    } finally {
      c.reportTaskRefusal = publish;
    }
    actions.length = 0;
    await assertVisibleRefusal();
  });
}

test('pass line is produced by the runtime guard, not echoed from workflow source', () => {
  // github-script prints the inline script into the job log. The acceptance
  // signal has to come from executing runtime_ac_merge_guard.js, so a refused
  // run must not already contain this sentence in the workflow text.
  assert.equal(source.includes('Runtime AC merge guard passed'), false);
});

const openerBody = [
  '<!-- meta:issue:1061 -->',
  'Closes #1061',
  '<!-- auto-status-summary:start -->',
  '## Tasks',
  '- [x] CI Gate runs `test_headless_ingest_runbook_quickstart_succeeds_on_fresh_layout`',
  '- [x] Deliberate-break → revert on runbook text (per issue acceptance)',
  '- [x] Replace the quickstart in `docs/runbooks/headless_ingest.md:13-19` with a fresh-checkout command.',
  '- [x] Add `tests/docs/test_headless_ingest_runbook.py` that asserts the documented command exits 0.',
  '## Acceptance Criteria',
  '- [x] Named test: `test_headless_ingest_runbook_quickstart_succeeds_on_fresh_layout` exits 0 and writes `run.json`.',
  '- [x] Deliberate-break → revert: restore the broken fixture-only example, confirm the named test fails, then revert.',
  '<!-- auto-status-summary:end -->',
].join('\n');

test('opener shape with a fully checked PR block reaches the runtime guard log line (#4389)', async () => {
  const { c, actions } = mergeScanHarness({ body: openerBody });
  await c.runScan();
  const advisory = 'PR #42: source issue #1061 keeps 2 unchecked task box(es); the PR task block is authoritative.';
  const advisoryIndex = actions.findIndex(([kind, message]) => kind === 'info' && message === advisory);
  const runtimeIndex = actions.findIndex(([kind, message]) =>
    kind === 'info' && message === 'Runtime AC merge guard passed for PR #42.');
  assert.ok(advisoryIndex >= 0, 'checked opener tasks must record that source boxes stay advisory');
  assert.ok(runtimeIndex > advisoryIndex, 'checked opener tasks must reach the runtime guard line after the advisory note');
  assert.equal(actions.some(([kind, message]) =>
    kind === 'warning' && String(message).includes('unchecked tasks')), false);
  assert.equal(actions.some(([kind]) => kind === 'merge'), true);
  assert.equal(actions.filter(([kind]) => kind === 'issue').length, 3);

  const uncheckedTaskFailure = c.uncheckedTaskFailure;
  const reason = 'Refusing auto-merge: linked issue/PR has unchecked tasks.';
  c.uncheckedTaskFailure = (pr, linkedIssueSnapshot) =>
    uncheckedTaskFailure(pr, linkedIssueSnapshot)
    || (c.countUnchecked(linkedIssueSnapshot?.body) > 0 ? reason : '');
  actions.length = 0;
  await c.runScan();
  assert.equal(actions.some(([kind, message]) =>
    kind === 'info' && message === 'Runtime AC merge guard passed for PR #42.'), false);
  assert.equal(actions.some(([kind, message]) =>
    kind === 'info' && String(message).includes('the PR task block is authoritative.')), false);
  assert.equal(actions.some(([kind]) => kind === 'merge'), false);
  assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [
    ['warning', `PR #42: ${reason}`],
  ]);
});

// Counter_Risk#1235 / issue #1183 is still open: the preamble repeats meta:issue
// once, and the source issue keeps four unchecked tasks. Unique-marker binding
// must treat that repeat as one issue and still reach the runtime guard.
const repeatedMarkerBody = [
  '<!-- meta:issue:1183 -->',
  'Closes #1183',
  '<!-- pr-preamble:start -->',
  '<!-- meta:issue:1183 -->',
  '> **Source:** Issue #1183',
  'Closes #1183',
  '<!-- pr-preamble:end -->',
  '<!-- auto-status-summary:start -->',
  '#### Tasks',
  '- [x] Add the Dry-Run Discovery button handler',
  '- [x] Add the Ask-about button handler',
  '- [x] Extend the runner workbook button expectations',
  '#### Acceptance criteria',
  '- [x] Named test passes',
  '- [x] Deliberate-break then revert passes',
  '<!-- auto-status-summary:end -->',
].join('\n');
const repeatedMarkerIssueBody = [
  '- [ ] Add the Dry-Run Discovery button handler',
  '- [ ] Add the Ask-about button handler',
  '- [ ] Extend the runner workbook button expectations',
  '- [ ] Document the operator click path',
].join('\n');

test('repeated source marker with a fully checked PR block reaches the runtime guard log line (#4389)', async () => {
  const { c, actions } = mergeScanHarness({ body: repeatedMarkerBody });
  const readIssue = c.github.rest.issues.get;
  c.github.rest.issues.get = async (args) => {
    const response = await readIssue(args);
    assert.equal(args.issue_number, 1183);
    return { data: { ...response.data, body: repeatedMarkerIssueBody } };
  };

  await c.runScan();

  const advisory = 'PR #42: source issue #1183 keeps 4 unchecked task box(es); the PR task block is authoritative.';
  const advisoryIndex = actions.findIndex(([kind, message]) => kind === 'info' && message === advisory);
  const runtimeIndex = actions.findIndex(([kind, message]) =>
    kind === 'info' && message === 'Runtime AC merge guard passed for PR #42.');
  assert.ok(advisoryIndex >= 0, 'four leftover source boxes must stay advisory');
  assert.ok(runtimeIndex > advisoryIndex, 'a repeated source marker must not block the runtime guard line');
  assert.equal(actions.some(([kind, message]) =>
    kind === 'warning' && String(message).includes('unchecked tasks')), false);
  assert.equal(actions.some(([kind, message]) =>
    kind === 'warning' && String(message).includes('Ambiguous')), false);
  assert.equal(actions.some(([kind]) => kind === 'merge'), true);

  const uncheckedTaskFailure = c.uncheckedTaskFailure;
  const reason = 'Refusing auto-merge: linked issue/PR has unchecked tasks.';
  c.uncheckedTaskFailure = (pr, linkedIssueSnapshot) =>
    uncheckedTaskFailure(pr, linkedIssueSnapshot)
    || (c.countUnchecked(linkedIssueSnapshot?.body) > 0 ? reason : '');
  actions.length = 0;
  await c.runScan();
  assert.equal(actions.some(([kind, message]) =>
    kind === 'info' && message === 'Runtime AC merge guard passed for PR #42.'), false);
  assert.equal(actions.some(([kind]) => kind === 'merge'), false);
  assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [
    ['warning', `PR #42: ${reason}`],
  ]);
});

test('guarded scan reaches runtime guard and exact-head merge with unchecked source tasks', async () => {
  const { c, actions } = mergeScanHarness();
  await c.runScan();
  const runtimeIndex = actions.findIndex(([kind, message]) =>
    kind === 'info' && message === 'Runtime AC merge guard passed for PR #42.');
  const mergeIndex = actions.findIndex(([kind]) => kind === 'merge');
  assert.ok(runtimeIndex >= 0, 'completed PR must reach the real runtime acceptance guard');
  assert.ok(mergeIndex > runtimeIndex, 'runtime guard must precede the merge API request');
  assert.deepEqual({ ...actions[mergeIndex][1] }, {
    owner: 'o', repo: 'r', pull_number: 42, merge_method: 'squash', sha: 'current-head',
  });
  assert.equal(actions.filter(([kind]) => kind === 'issue').length, 3,
    'source snapshots must remain bound at the initial, final and merge-boundary checks');
  assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
    ['output', 'merged', '[42]'],
  ]);
  assert.equal(actions.some(([kind]) => ['warning', 'create', 'update'].includes(kind)), false);
});

for (const changedField of ['body', 'updated_at']) {
  test(`advisory source tasks do not waive ${changedField} stability at the merge boundary`, async () => {
    const { c, actions } = mergeScanHarness();
    const readIssue = c.github.rest.issues.get;
    let sourceReads = 0;
    c.github.rest.issues.get = async (args) => {
      const response = await readIssue(args);
      if (++sourceReads !== 3) return response;
      return { data: {
        ...response.data,
        [changedField]: changedField === 'body'
          ? snapshot.body.replaceAll('[ ]', '[x]')
          : '2026-11-03T00:00:00Z',
      } };
    };

    await c.runScan();

    assert.equal(sourceReads, 3);
    assert.ok(actions.some(([kind, message]) => kind === 'info'
      && message === 'Runtime AC merge guard passed for PR #42.'));
    assert.equal(actions.some(([kind]) => ['merge', 'remove-label'].includes(kind)), false);
    const summaryRows = actions.find(([kind]) => kind === 'summary')[1];
    assert.deepEqual([...summaryRows[1]], [
      '#42', 'error', 'Merge failed: Linked issue changed during final merge validation.',
    ]);
    assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
      ['output', 'merged', '[]'],
    ]);
  });
}

for (const lateTask of ['managed task', 'reviewer task']) {
  test(`${lateTask} added at the last merge boundary prevents the merge API request`, async () => {
    const boundaryBody = lateTask === 'managed task'
      ? complete.body.replace('- [x] Implementation', '- [ ] Implementation')
      : complete.body + '\n- [ ] Late reviewer request';
    const { c, actions, comments } = mergeScanHarness({ boundaryBody });

    await c.runScan();

    const reason = 'Final merge-boundary task validation failed: Refusing auto-merge: linked issue/PR has unchecked tasks.';
    assert.deepEqual(actions.filter(([kind]) => kind === 'pull'), [
      ['pull', 1], ['pull', 2], ['pull', 3], ['pull', 4],
    ]);
    const runtimeIndex = actions.findIndex(([kind, message]) => kind === 'info'
      && message === 'Runtime AC merge guard passed for PR #42.');
    const warningIndex = actions.findIndex(([kind, message]) =>
      kind === 'warning' && message === `PR #42: ${reason}`);
    assert.ok(runtimeIndex >= 0, 'the initial task check must pass before the final boundary rejects the new task');
    assert.ok(warningIndex > runtimeIndex, 'the boundary refusal must be visible after the runtime guard');
    assert.equal(comments.length, 1);
    assert.equal(comments[0].body,
      `${refusalMarker}\nHead: current-head\nTask precheck refused: ${reason}`);
    assert.equal(actions.some(([kind]) => kind === 'merge'), false);
    const summaryRows = actions.find(([kind]) => kind === 'summary')[1];
    assert.deepEqual([...summaryRows[1]], [
      '#42', 'error', `Merge failed: ${reason}`,
    ]);
    assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
      ['output', 'merged', '[]'],
    ]);
  });
}

test('merge-boundary refusal visibility fails when the publisher is skipped and passes when restored', async () => {
  const boundaryBody = complete.body + '\n- [ ] Late reviewer request';
  const reason = 'Final merge-boundary task validation failed: Refusing auto-merge: linked issue/PR has unchecked tasks.';
  const assertVisibleBoundaryRefusal = async (c, actions, comments) => {
    await c.runScan();
    assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
      ['output', 'merged', '[]'],
    ]);
    assert.equal(actions.some(([kind]) => kind === 'merge'), false);
    assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [
      ['warning', `PR #42: ${reason}`],
    ]);
    assert.equal(comments.length, 1);
    assert.equal(comments[0].body,
      `${refusalMarker}\nHead: current-head\nTask precheck refused: ${reason}`);
  };

  // A second scan in one harness continues the pull-read counter, so the break
  // and the restoration each load the shipped scan from a fresh fixture.
  const broken = mergeScanHarness({ boundaryBody });
  broken.c.reportTaskRefusal = async () => {};
  await assert.rejects(
    () => assertVisibleBoundaryRefusal(broken.c, broken.actions, broken.comments),
    { code: 'ERR_ASSERTION' },
  );
  assert.equal(broken.comments.length, 0);
  const summaryRows = broken.actions.find(([kind]) => kind === 'summary')[1];
  assert.deepEqual([...summaryRows[1]], ['#42', 'error', `Merge failed: ${reason}`]);
  assert.ok(broken.actions.some(([kind, message]) => kind === 'info'
    && message === 'Runtime AC merge guard passed for PR #42.'));

  const restored = mergeScanHarness({ boundaryBody });
  await assertVisibleBoundaryRefusal(restored.c, restored.actions, restored.comments);
});

for (const phase of ['initial scan', 'final snapshot']) {
  test(`ambiguous source introduced at the ${phase} publishes an owned refusal without fetching an arbitrary issue`, async () => {
    const ambiguousBody = complete.body + '\n<!-- meta:issue:99 -->';
    const { c, actions, comments } = mergeScanHarness({
      body: phase === 'initial scan' ? ambiguousBody : complete.body,
      finalBody: ambiguousBody,
    });
    comments.push(
      { id: 100, user: { login: 'owner' }, body: refusalMarker },
      { id: 101, user: { login: 'reviewer' }, body: refusalMarker },
    );

    await c.runScan();

    const reason = 'Ambiguous linked issue references; refusing to merge blind.';
    assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [
      ['warning', `PR #42: ${reason}`],
    ]);
    assert.deepEqual(actions.filter(([kind]) => kind === 'update').map(([, args]) => ({ ...args })), [{
      owner: 'o', repo: 'r', comment_id: 100,
      body: `${refusalMarker}\nHead: current-head\nTask precheck refused: ${reason}`,
    }]);
    assert.equal(comments.length, 2);
    assert.equal(comments[1].body, refusalMarker);
    assert.equal(actions.filter(([kind]) => kind === 'issue').length,
      phase === 'initial scan' ? 0 : 1,
      'ambiguous metadata must not select an arbitrary source issue');
    assert.equal(actions.some(([kind]) => ['create', 'merge', 'remove-label'].includes(kind)), false);
    assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
      ['output', 'merged', '[]'],
    ]);
  });

  for (const failure of ['read failure', 'missing version']) {
    test(`source ${failure} at the ${phase} warns and updates its owned refusal receipt`, async () => {
      const { c, actions, comments } = mergeScanHarness();
      const previousBody = `${refusalMarker}\nHead: previous-head\nTask precheck refused: previous reason`;
      comments.push(
        { id: 100, user: { login: 'owner' }, body: previousBody },
        { id: 101, user: { login: 'reviewer' }, body: previousBody },
      );
      const readIssue = c.github.rest.issues.get;
      const refusalRead = phase === 'initial scan' ? 1 : 2;
      let sourceReads = 0;
      c.github.rest.issues.get = async (args) => {
        const response = await readIssue(args);
        if (++sourceReads !== refusalRead) return response;
        if (failure === 'read failure') throw new Error('issue unavailable');
        return { data: { body: response.data.body } };
      };

      await c.runScan();

      const reason = failure === 'read failure'
        ? 'Unable to read linked issue #1061; refusing to merge blind: issue unavailable'
        : 'Linked issue #1061 has no version; refusing to merge blind.';
      assert.equal(sourceReads, refusalRead);
      assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [
        ['warning', `PR #42: ${reason}`],
      ]);
      const updates = actions.filter(([kind]) => kind === 'update');
      assert.equal(updates.length, 1);
      assert.deepEqual({ ...updates[0][1] }, {
        owner: 'o', repo: 'r', comment_id: 100,
        body: `${refusalMarker}\nHead: current-head\nTask precheck refused: ${reason}`,
      });
      assert.equal(comments.length, 2);
      assert.equal(comments[0].body, updates[0][1].body);
      assert.equal(comments[1].body, previousBody);
      assert.equal(actions.some(([kind]) => ['create', 'merge', 'remove-label'].includes(kind)), false);
      assert.equal(actions.some(([kind, message]) => kind === 'info'
        && message === 'Runtime AC merge guard passed for PR #42.'), phase === 'final snapshot');
      const summaryRows = actions.find(([kind]) => kind === 'summary')[1];
      assert.deepEqual([...summaryRows[1]], phase === 'initial scan'
        ? ['#42', 'skipped', reason]
        : ['#42', 'error', `Merge failed: ${reason}`]);
      assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
        ['output', 'merged', '[]'],
      ]);
    });
  }
}

for (const phase of ['initial scan', 'final snapshot']) {
  test(`failed refusal receipt update at the ${phase} preserves warnings and blocks merge`, async () => {
    const uncheckedBody = complete.body + '\n- [ ] Reviewer request';
    const { c, actions, comments } = mergeScanHarness({
      body: phase === 'initial scan' ? uncheckedBody : complete.body,
      finalBody: uncheckedBody,
    });
    const previousBody = `${refusalMarker}\nHead: previous-head\nTask precheck refused: previous reason`;
    comments.push({ id: 100, user: { login: 'owner' }, body: previousBody });
    c.github.rest.issues.updateComment = async (args) => {
      actions.push(['update-failed', args]);
      throw new Error('comments unavailable');
    };

    await c.runScan();

    const reason = 'Refusing auto-merge: linked issue/PR has unchecked tasks.';
    assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [
      ['warning', `PR #42: ${reason}`],
      ['warning', 'Unable to publish task refusal for #42: comments unavailable'],
    ]);
    const update = actions.filter(([kind]) => kind === 'update-failed');
    assert.equal(update.length, 1);
    assert.deepEqual({ ...update[0][1] }, {
      owner: 'o', repo: 'r', comment_id: 100,
      body: `${refusalMarker}\nHead: current-head\nTask precheck refused: ${reason}`,
    });
    assert.equal(comments.length, 1);
    assert.equal(comments[0].body, previousBody);
    assert.equal(actions.some(([kind]) => ['create', 'merge'].includes(kind)), false);
    assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
      ['output', 'merged', '[]'],
    ]);
  });
}

for (const publicationFails of [false, true]) {
  test(`task added after the initial scan stays visible and blocks merge when receipt publication ${publicationFails ? 'fails' : 'succeeds'}`, async () => {
    const { c, actions, comments } = mergeScanHarness({
      finalBody: complete.body + '\n- [ ] Late reviewer request',
    });
    if (publicationFails) {
      c.github.rest.issues.createComment = async () => {
        actions.push(['create-failed']);
        throw new Error('comments unavailable');
      };
    }

    await c.runScan();

    const reason = 'Refusing auto-merge: linked issue/PR has unchecked tasks.';
    const runtimeIndex = actions.findIndex(([kind, message]) =>
      kind === 'info' && message === 'Runtime AC merge guard passed for PR #42.');
    const warningIndex = actions.findIndex(([kind, message]) =>
      kind === 'warning' && message === `PR #42: ${reason}`);
    assert.ok(runtimeIndex >= 0, 'the initial task check must pass');
    assert.ok(warningIndex > runtimeIndex, 'the final task check must publish its refusal');
    assert.deepEqual(actions.filter(([kind]) => kind === 'pull'), [
      ['pull', 1], ['pull', 2], ['pull', 3],
    ]);
    assert.equal(actions.some(([kind]) => kind === 'merge'), false);
    const summaryRows = actions.find(([kind]) => kind === 'summary')[1];
    assert.deepEqual([...summaryRows[1]], ['#42', 'error', `Merge failed: ${reason}`]);
    assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
      ['output', 'merged', '[]'],
    ]);

    if (publicationFails) {
      assert.equal(comments.length, 0);
      assert.ok(actions.some(([kind, message]) => kind === 'warning'
        && message === 'Unable to publish task refusal for #42: comments unavailable'));
      assert.equal(actions.filter(([kind]) => kind === 'create-failed').length, 1);
    } else {
      assert.equal(comments.length, 1);
      assert.equal(comments[0].body,
        `${refusalMarker}\nHead: current-head\nTask precheck refused: ${reason}`);
    }
  });
}

// Bodies captured from the 2026-11-02 fleet latch (and the still-open Counter_Risk
// successor). Each PR task block is fully checked while the source issue is not.
const fleetOpenerFixtures = [
  ['Inv-Man-Intake#1062', 'inv-man-intake-1062-pr.md', 'inv-man-intake-1061-issue.md', 1061, 2],
  ['Ready#663', 'ready-663-pr.md', 'ready-662-issue.md', 662, 2],
  ['Counter_Risk#1235', 'counter-risk-1235-pr.md', 'counter-risk-1183-issue.md', 1183, 4],
].map(([name, prFile, issueFile, issueNumber, unchecked]) => ({
  name,
  issueNumber,
  unchecked,
  pr: fs.readFileSync(path.join(__dirname, 'fixtures/issue-4389', prFile), 'utf8'),
  issue: fs.readFileSync(path.join(__dirname, 'fixtures/issue-4389', issueFile), 'utf8'),
}));

for (const fleet of fleetOpenerFixtures) {
  test(`${fleet.name} reaches the runtime guard log line with its unchecked source issue (#4389)`, async () => {
    const { c, actions } = mergeScanHarness({ body: fleet.pr });
    c.github.rest.issues.get = async (args) => {
      actions.push(['issue', { ...args }]);
      assert.equal(args.issue_number, fleet.issueNumber);
      return { data: { body: fleet.issue, updated_at: '2026-11-02T00:00:00Z' } };
    };

    await c.runScan();

    const advisory = `PR #42: source issue #${fleet.issueNumber} keeps ${fleet.unchecked} unchecked task box(es); the PR task block is authoritative.`;
    const advisoryIndex = actions.findIndex(([kind, message]) => kind === 'info' && message === advisory);
    const runtimeIndex = actions.findIndex(([kind, message]) =>
      kind === 'info' && message === 'Runtime AC merge guard passed for PR #42.');
    assert.ok(advisoryIndex >= 0, `${fleet.name} must record advisory source boxes`);
    assert.ok(runtimeIndex > advisoryIndex, `${fleet.name} must reach the runtime guard line`);
    assert.equal(actions.some(([kind, message]) =>
      kind === 'warning' && String(message).includes('unchecked tasks')), false);
    assert.equal(actions.some(([kind]) => kind === 'merge'), true);

    const uncheckedTaskFailure = c.uncheckedTaskFailure;
    const reason = 'Refusing auto-merge: linked issue/PR has unchecked tasks.';
    c.uncheckedTaskFailure = (pr, linkedIssueSnapshot) =>
      uncheckedTaskFailure(pr, linkedIssueSnapshot)
      || (c.countUnchecked(linkedIssueSnapshot?.body) > 0 ? reason : '');
    actions.length = 0;
    await c.runScan();
    assert.equal(actions.some(([kind, message]) =>
      kind === 'info' && message === 'Runtime AC merge guard passed for PR #42.'), false);
    assert.equal(actions.some(([kind]) => kind === 'merge'), false);
    assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [
      ['warning', `PR #42: ${reason}`],
    ]);
  });
}

const mergeFailureMarker = '<!-- agents-guarded-merge-result:v1 -->';

function installMergeFailurePublisher(c) {
  const actor = { login: 'stranske-automation-bot', id: 4242, type: 'User' };
  c.guardedMergeCredentialSource = () => 'SERVICE_BOT_PAT';
  c.github.rest.users.getAuthenticated = async () => ({ data: actor, headers: {} });
  c.github.rest.issues.createComment = async (args) => {
    c.actions.push(['create', args]);
    c.comments.push({ id: 100 + c.comments.length, user: { ...actor }, body: args.body });
  };
  const reportStart = source.indexOf('            async function reportMergeFailure');
  const reportEnd = source.indexOf('            // Resolve the default branch', reportStart);
  assert.ok(reportStart >= 0 && reportEnd > reportStart, 'reportMergeFailure must be in the template');
  vm.runInContext(source.slice(reportStart, reportEnd), c);
  return actor;
}

function failMerge(c, { status = 403, message = 'Resource not accessible by integration' } = {}) {
  c.github.rest.pulls.merge = async () => {
    c.actions.push(['merge-attempt', status]);
    const error = new Error(message);
    error.status = status;
    error.response = { status, data: { message } };
    throw error;
  };
}

for (const writer of ['SERVICE_BOT_PAT', 'github.token']) {
  test(`${writer} reuses one receipt as task refusals alternate with HTTP merge failures`, async () => {
    const { c, actions, comments } = mergeScanHarness();
    c.actions = actions;
    c.comments = comments;
    const actor = installMergeFailurePublisher(c);
    c.guardedMergeCredentialSource = () => writer;
    if (writer === 'github.token') {
      Object.assign(actor, { login: 'github-actions[bot]', id: 41898282, type: 'Bot' });
    }
    c.authenticatedLogin = actor.login;
    const ordinaryComment = { id: 10, user: { ...actor }, body: 'Review discussion' };
    comments.push(ordinaryComment);
    const loadPullRequest = c.loadPullRequest;
    let hasUncheckedTask = true;
    c.loadPullRequest = async (number) => {
      const pr = await loadPullRequest(number);
      return hasUncheckedTask ? { ...pr, body: pr.body + '\n- [ ] Reviewer request' } : pr;
    };
    failMerge(c);
    let receiptId;

    for (const unchecked of [true, false, true, false]) {
      hasUncheckedTask = unchecked;
      actions.length = 0;

      await c.runScan();

      const note = unchecked
        ? 'PR #42: Refusing auto-merge: linked issue/PR has unchecked tasks.'
        : 'Merge failed: HTTP 403 Resource not accessible by integration';
      const body = unchecked
        ? `${mergeFailureMarker}\nHead: current-head\nTask precheck refused: Refusing auto-merge: linked issue/PR has unchecked tasks.`
        : `${mergeFailureMarker}\n${note}`;
      assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [['warning', note]]);
      const receipts = comments.filter((comment) => comment.body.startsWith(mergeFailureMarker));
      assert.equal(receipts.length, 1, 'both publishers must reuse the same writer receipt');
      assert.equal(receipts[0].body, body);
      if (receiptId === undefined) {
        receiptId = receipts[0].id;
        assert.equal(actions.filter(([kind]) => kind === 'create').length, 1);
      } else {
        assert.equal(receipts[0].id, receiptId);
        assert.equal(actions.filter(([kind]) => kind === 'update').length, 1);
        assert.equal(actions.some(([kind]) => kind === 'create'), false);
      }
      assert.equal(comments.length, 2);
      assert.equal(ordinaryComment.body, 'Review discussion');
      assert.equal(actions.filter(([kind]) => kind === 'merge-attempt').length, unchecked ? 0 : 1);
      assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [['output', 'merged', '[]']]);
      assert.equal(actions.some(([kind]) => kind === 'remove-label'), false);
    }
  });
}

for (const status of [403, 409]) {
  test(`nested HTTP ${status} and response message reach both warning and receipt`, async () => {
    const { c, actions, comments } = mergeScanHarness();
    c.actions = actions;
    c.comments = comments;
    installMergeFailurePublisher(c);
    const message = status === 403 ? 'Resource not accessible by integration' : 'Head changed';
    c.github.rest.pulls.merge = async () => {
      throw Object.assign(new Error('Generic transport error'), {
        response: { status, data: { message } },
      });
    };

    await c.runScan();

    const note = `Merge failed: HTTP ${status} ${message}`;
    assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [['warning', note]]);
    assert.equal(comments.length, 1);
    assert.equal(comments[0].body, `${mergeFailureMarker}\n${note}`);
    assert.ok(actions.some(([kind, line]) => kind === 'info'
      && line === `PUT /repos/o/r/pulls/42/merge - ${status}`));
    const rows = actions.find(([kind]) => kind === 'summary')[1];
    assert.deepEqual([...rows[1]], ['#42', 'error', note]);
    assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [['output', 'merged', '[]']]);
  });
}

test('final task refusal keeps its receipt when the real merge-failure publisher is installed', async () => {
  const { c, actions, comments } = mergeScanHarness({
    finalBody: complete.body + '\n- [ ] Reviewer request',
  });
  c.actions = actions;
  c.comments = comments;
  installMergeFailurePublisher(c);
  c.authenticatedLogin = 'stranske-automation-bot';
  await c.runScan();
  const reason = 'Refusing auto-merge: linked issue/PR has unchecked tasks.';
  assert.equal(actions.some(([kind]) => kind === 'merge'), false);
  assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [['warning', `PR #42: ${reason}`]]);
  assert.equal(comments.length, 1);
  assert.equal(comments[0].body, `${refusalMarker}\nHead: current-head\nTask precheck refused: ${reason}`);
  assert.equal(actions.some(([kind]) => kind === 'update'), false);
});

test('HTTP merge failure publishes one warning and one marker receipt, then updates it', async () => {
  const harness = mergeScanHarness();
  const { c, actions, comments } = harness;
  c.actions = actions;
  c.comments = comments;
  installMergeFailurePublisher(c);
  const message = 'Resource not accessible by integration';
  const note = `Merge failed: HTTP 403 ${message}`;
  failMerge(c, { message });

  await c.runScan();

  assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [['warning', note]]);
  assert.equal(comments.length, 1);
  assert.equal(comments[0].body, `${mergeFailureMarker}\n${note}`);
  assert.equal(actions.filter(([kind]) => kind === 'create').length, 1);
  assert.equal(actions.some(([kind]) => kind === 'update'), false);
  assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
    ['output', 'merged', '[]'],
  ]);

  actions.length = 0;
  await c.runScan();

  assert.equal(comments.length, 1, 'a second failure must upsert the writer receipt');
  assert.equal(comments[0].body, `${mergeFailureMarker}\n${note}`);
  assert.equal(actions.filter(([kind]) => kind === 'create').length, 0);
  assert.equal(actions.filter(([kind]) => kind === 'update').length, 1);
  assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [['warning', note]]);
});

for (const writer of ['SERVICE_BOT_PAT', 'github.token']) {
  test(`${writer} reuses its persisted receipt across independent failed dispatches`, async () => {
    const discussion = Array.from({ length: 101 }, (_, index) => ({
      id: index + 1,
      user: { id: 99, login: 'reviewer', type: 'User' },
      body: `Review comment ${index + 1}`,
    }));
    let persistedComments = structuredClone(discussion);
    let receiptId;

    for (const [status, message] of [
      [403, 'Resource not accessible by integration'],
      [409, 'Head changed'],
      [405, 'Branch policy prevents merge'],
    ]) {
      // A dispatch has no memory of the preceding job: only PR comments persist.
      const { c, actions, comments } = mergeScanHarness();
      c.context = { payload: { inputs: { pr_number: '42' } } };
      c.actions = actions;
      c.comments = comments;
      comments.push(...structuredClone(persistedComments));
      const actor = installMergeFailurePublisher(c);
      c.guardedMergeCredentialSource = () => writer;
      if (writer === 'github.token') {
        Object.assign(actor, { id: 41898282, login: 'github-actions[bot]', type: 'Bot' });
        c.github.rest.users.getAuthenticated = async () => {
          throw Object.assign(new Error('Identity unavailable'), { status: 403 });
        };
      } else if (status !== 403) {
        actor.login = 'renamed-automation-bot';
      }
      const { createTokenAwareRetry } = require('../github-api-with-retry');
      const retry = await createTokenAwareRetry({ github: c.github, core: c.core, env: {} });
      c.withRetry = retry.withRetry;
      failMerge(c, { status, message });

      await c.runScan();

      const note = `Merge failed: HTTP ${status} ${message}`;
      const receipts = comments.filter((comment) => comment.body.startsWith(mergeFailureMarker));
      assert.equal(receipts.length, 1, 'new jobs must discover and reuse the persisted receipt');
      assert.equal(receipts[0].body, `${mergeFailureMarker}\n${note}`);
      assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [['warning', note]]);
      assert.deepEqual(comments.slice(0, discussion.length), discussion);
      if (receiptId === undefined) {
        receiptId = receipts[0].id;
        assert.equal(actions.filter(([kind]) => kind === 'create').length, 1);
      } else {
        assert.equal(receipts[0].id, receiptId);
        assert.equal(actions.some(([kind]) => kind === 'create'), false);
        assert.deepEqual(actions.filter(([kind]) => kind === 'update').map(([, args]) =>
          args.comment_id), [receiptId]);
      }
      assert.ok(actions.some(([kind, line]) => kind === 'info'
        && line === `PUT /repos/o/r/pulls/42/merge - ${status}`));
      assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [['output', 'merged', '[]']]);
      assert.equal(actions.some(([kind]) => kind === 'remove-label'), false);
      persistedComments = structuredClone(comments);
    }
  });
}

test('merge failure receipt regression fails when the publisher is removed and passes when restored', async () => {
  const { c, actions, comments } = mergeScanHarness();
  c.actions = actions;
  c.comments = comments;
  installMergeFailurePublisher(c);
  const message = 'Repository rule violations found';
  const note = `Merge failed: HTTP 405 ${message}`;
  failMerge(c, { status: 405, message });
  const publish = c.reportMergeFailure;

  c.reportMergeFailure = async () => {};
  await assert.rejects(async () => {
    await c.runScan();
    assert.equal(comments.length, 1);
    assert.equal(comments[0].body, `${mergeFailureMarker}\n${note}`);
  }, { code: 'ERR_ASSERTION' });
  assert.equal(comments.length, 0);
  assert.ok(actions.some(([kind]) => kind === 'merge-attempt'));
  const summaryRows = actions.find(([kind]) => kind === 'summary')[1];
  assert.deepEqual([...summaryRows[1]], ['#42', 'error', note]);

  c.reportMergeFailure = publish;
  comments.length = 0;
  actions.length = 0;
  await c.runScan();
  assert.equal(comments.length, 1);
  assert.equal(comments[0].body, `${mergeFailureMarker}\n${note}`);
  assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [['warning', note]]);
});

function installJobTokenFallback(c, actions, fallbackMerge, primaryStatus = 403) {
  c.guardedMergeCredentialSource = () => 'SERVICE_BOT_PAT';
  c.process = { env: { GUARDED_MERGE_GITHUB_TOKEN: 'job-token' } };
  const fallback = {
    rest: {
      pulls: { merge: fallbackMerge },
      users: {
        getAuthenticated: async () => {
          const error = new Error('Resource not accessible by integration');
          error.status = 403;
          throw error;
        },
      },
    },
  };
  c.require = (name) => {
    throw new Error(`Cannot find module '${name}' in consumer checkout`);
  };
  c.getOctokit = (token) => {
    assert.equal(token, 'job-token');
    actions.push(['fallback-client', token]);
    return fallback;
  };
  c.withRetry = async (fn, options = {}) => fn(options.github || c.github);
  c.github.rest.pulls.merge = async () => {
    actions.push(['merge-primary']);
    const error = new Error('Resource not accessible by integration');
    error.status = primaryStatus;
    error.response = { status: primaryStatus, data: { message: 'Resource not accessible by integration' } };
    throw error;
  };
  c.github.rest.users.getAuthenticated = async () => ({
    data: { login: 'stranske' },
    headers: { 'x-oauth-scopes': 'read:org' },
  });
  return fallback;
}

for (const primaryStatus of [401, 403]) {
  test(`PAT HTTP ${primaryStatus} falls through to github.token and logs PUT 200`, async () => {
    const { c, actions } = mergeScanHarness();
    installJobTokenFallback(c, actions, async (args) => {
      actions.push(['merge-fallback', args]);
      return { status: 200, data: { merged: true, merge_method: 'squash' } };
    }, primaryStatus);

    await c.runScan();

    assert.deepEqual(actions.filter(([kind, message]) => kind === 'info' && String(message).startsWith('PUT /repos/')), [
      ['info', `PUT /repos/o/r/pulls/42/merge - ${primaryStatus}`],
      ['info', 'PUT /repos/o/r/pulls/42/merge - 200'],
    ]);
    assert.equal(actions.filter(([kind]) => kind === 'merge-primary').length, 1);
    assert.equal(actions.filter(([kind]) => kind === 'merge-fallback').length, 1);
    assert.deepEqual({ ...actions.find(([kind]) => kind === 'merge-fallback')[1] }, {
      owner: 'o', repo: 'r', pull_number: 42, merge_method: 'squash', sha: 'current-head',
    }, 'the fallback must merge only the head validated by the guards');
    assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
      ['output', 'merged', '[42]'],
    ]);
    assert.equal(actions.some(([kind, message]) =>
      kind === 'warning' && String(message).includes(mergeFailureMarker)), false);
  });
}

for (const status of [405, 409, 422, 500]) {
  test(`HTTP ${status} refuses merge without trying a different credential`, async () => {
    const { c, actions, comments } = mergeScanHarness();
    installJobTokenFallback(c, actions, async () => {
      assert.fail('only authentication/authorization failures permit credential fallback');
    });
    c.actions = actions;
    c.comments = comments;
    installMergeFailurePublisher(c);
    const message = 'Merge refused by GitHub';
    failMerge(c, { status, message });

    await c.runScan();

    const note = `Merge failed: HTTP ${status} ${message}`;
    assert.deepEqual(actions.filter(([kind]) => kind === 'merge-attempt'), [
      ['merge-attempt', status],
    ]);
    assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [['warning', note]]);
    assert.equal(comments.length, 1);
    assert.equal(comments[0].body, `${mergeFailureMarker}\n${note}`);
    assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
      ['output', 'merged', '[]'],
    ]);
  });
}

test('a non-merged fallback response warns and upserts the final HTTP result', async () => {
  const { c, actions, comments } = mergeScanHarness();
  let finalStatus = 405;
  let message = 'Branch policy prevents merge';
  installJobTokenFallback(c, actions, async () => ({
    status: finalStatus, data: { merged: false, message },
  }));
  c.actions = actions;
  c.comments = comments;
  installMergeFailurePublisher(c);

  for (const status of [405, 409]) {
    finalStatus = status;
    message = status === 405 ? 'Branch policy prevents merge' : 'Head changed';
    actions.length = 0;
    await c.runScan();

    const note = `Merge failed: HTTP ${status} ${message}`;
    assert.deepEqual(actions.filter(([kind, warning]) => kind === 'warning'
      && warning.startsWith('Merge failed:')), [['warning', note]]);
    assert.equal(comments.length, 1, 'repeated failures must reuse the writer receipt');
    assert.equal(comments[0].body, `${mergeFailureMarker}\n${note}`);
    assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
      ['output', 'merged', '[]'],
    ]);
    assert.ok(actions.some(([kind, line]) => kind === 'info'
      && line === `PUT /repos/o/r/pulls/42/merge - ${status}`));
    assert.equal(actions.some(([kind]) => kind === 'remove-label'), false);
  }
});

test('github.token HTTP 403 after the PAT still publishes one receipt', async () => {
  const harness = mergeScanHarness();
  const { c, actions, comments } = harness;
  c.actions = actions;
  c.comments = comments;
  installMergeFailurePublisher(c);
  const message = 'Resource not accessible by integration';
  installJobTokenFallback(c, actions, async () => {
    actions.push(['merge-fallback']);
    const error = new Error(message);
    error.status = 403;
    error.response = { status: 403, data: { message } };
    throw error;
  });

  await c.runScan();

  const note = `Merge failed: HTTP 403 ${message}`;
  assert.equal(comments.length, 1);
  assert.equal(comments[0].body, `${mergeFailureMarker}\n${note}`);
  assert.deepEqual(actions.filter(([kind, message]) => kind === 'info' && String(message).startsWith('PUT /repos/')), [
    ['info', 'PUT /repos/o/r/pulls/42/merge - 403'],
    ['info', 'PUT /repos/o/r/pulls/42/merge - 403'],
  ]);
  assert.ok(actions.some(([kind, warning]) => kind === 'warning' && warning === note));
  assert.equal(actions.filter(([kind]) => kind === 'create').length, 1);
});

test('a later dispatch recovers a denied merge only after the API confirms merged', async () => {
  const { c, actions, comments } = mergeScanHarness();
  c.actions = actions;
  c.comments = comments;
  c.context = { payload: { inputs: { pr_number: '42' } } };
  let result = { status: 403, data: { merged: false, message: 'Permission denied' } };
  installJobTokenFallback(c, actions, async (args) => {
    actions.push(['merge-fallback', args]);
    return result;
  });
  installMergeFailurePublisher(c);
  const { createTokenAwareRetry } = require('../github-api-with-retry');
  const retry = await createTokenAwareRetry({ github: c.github, core: c.core, env: {} });
  c.withRetry = retry.withRetry;

  for (const response of [
    result,
    { status: 200, data: { merged: false, message: 'Merge not completed' } },
    { status: 200, data: { merged: true } },
  ]) {
    result = response;
    actions.length = 0;

    await c.runScan();

    assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
      ['output', 'merged', result.data.merged ? '[42]' : '[]'],
    ]);
    assert.deepEqual({ ...actions.find(([kind]) => kind === 'merge-fallback')[1] }, {
      owner: 'o', repo: 'r', pull_number: 42, merge_method: 'squash', sha: 'current-head',
    });
    assert.deepEqual(actions.filter(([kind, line]) => kind === 'info'
      && line.startsWith('PUT /repos/')), [
      ['info', 'PUT /repos/o/r/pulls/42/merge - 403'],
      ['info', `PUT /repos/o/r/pulls/42/merge - ${result.status}`],
    ]);
    assert.equal(comments.length, 1, 'dispatch retries must preserve a single failure receipt');
    const rows = actions.find(([kind]) => kind === 'summary')[1];
    if (result.data.merged) {
      assert.deepEqual([...rows[1]], ['#42', 'merged', 'Merged via squash.']);
      assert.equal(actions.some(([kind, message]) => kind === 'warning'
        && message.startsWith('Merge failed:')), false);
      assert.equal(actions.some(([kind]) => ['create', 'update'].includes(kind)), false);
      assert.deepEqual({ ...actions.find(([kind]) => kind === 'remove-label')[1] }, {
        owner: 'o', repo: 'r', issue_number: 1061, name: 'status:in-progress',
      });
    } else {
      const note = `Merge failed: HTTP ${result.status} ${result.data.message}`;
      assert.equal(comments[0].body, `${mergeFailureMarker}\n${note}`);
      assert.deepEqual(actions.filter(([kind, message]) => kind === 'warning'
        && message.startsWith('Merge failed:')), [['warning', note]]);
      assert.deepEqual([...rows[1]], ['#42', 'error', note]);
      assert.equal(actions.some(([kind]) => kind === 'remove-label'), false);
      assert.equal(actions.filter(([kind]) => kind === (result.status === 403
        ? 'create' : 'update')).length, 1);
    }
  }
});

test('PAT permission failure reaches the exact-head merge through the real retry helper', async () => {
  const { c, actions } = mergeScanHarness();
  installJobTokenFallback(c, actions, async (args) => {
    actions.push(['merge-fallback', args]);
    return { status: 200, data: { merged: true } };
  });
  // Existing scan tests stub withRetry to honor options.github. Exercise the
  // shipped wrapper too: losing that override silently reuses the rejected PAT.
  const { createTokenAwareRetry } = require('../github-api-with-retry');
  const retry = await createTokenAwareRetry({
    github: c.github,
    core: c.core,
    env: {},
    tokenRegistry: {
      isInitialized: () => false,
      initializeTokenRegistry: () => assert.fail('the sanitized merge environment has no credentials'),
      getOptimalToken: () => assert.fail('merge attempts must stay on their selected client'),
    },
  });
  c.withRetry = retry.withRetry;

  await c.runScan();

  assert.equal(actions.filter(([kind]) => kind === 'merge-primary').length, 1);
  assert.equal(actions.filter(([kind]) => kind === 'merge-fallback').length, 1);
  assert.deepEqual({ ...actions.find(([kind]) => kind === 'merge-fallback')[1] }, {
    owner: 'o', repo: 'r', pull_number: 42, merge_method: 'squash', sha: 'current-head',
  });
  assert.deepEqual(actions.filter(([kind, line]) => kind === 'info' && line.startsWith('PUT /repos/')), [
    ['info', 'PUT /repos/o/r/pulls/42/merge - 403'],
    ['info', 'PUT /repos/o/r/pulls/42/merge - 200'],
  ]);
  assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [['output', 'merged', '[42]']]);
});

const mergeWakeups = [
  { name: 'pull request', payload: { pull_request: { number: 42 } } },
  { name: 'workflow dispatch', payload: { inputs: { pr_number: '42' } } },
];
for (const { wakeup, blocker } of mergeWakeups.flatMap((wakeup) =>
  ['none', 'failed check', 'active review thread'].map((blocker) => ({ wakeup, blocker })))) {
  test(`${wakeup.name} credential fallback preserves shipped check/thread guards: ${blocker}`, async () => {
    const { c, actions } = mergeScanHarness();
    c.context = { payload: wakeup.payload };
    const loadPullRequest = c.loadPullRequest;
    c.loadPullRequest = async (number) => {
      actions.push(['selected-pr-read', number]);
      assert.equal(number, 42, 'only the PR selected by the wakeup may be inspected');
      return loadPullRequest(number);
    };
    installJobTokenFallback(c, actions, async (args) => {
      actions.push(['merge-fallback', args]);
      return { status: 200, data: { merged: true } };
    });
    const { createTokenAwareRetry } = require('../github-api-with-retry');
    const retry = await createTokenAwareRetry({ github: c.github, core: c.core, env: {} });
    c.withRetry = retry.withRetry;
    c.okConclusions = ['success', 'skipped'];
    c.github.rest.repos.getCombinedStatusForRef = async (args) => {
      actions.push(['status-read', args.ref]);
      return { data: { state: 'pending', total_count: 0 } };
    };
    c.github.rest.repos.listCommitStatusesForRef = () => {};
    c.github.rest.checks = { listForRef() {} };
    const paginate = c.paginateWithRetry;
    let checkReads = 0;
    c.paginateWithRetry = async (method, args) => {
      if (method === c.github.rest.issues.listForRepo) {
        // Other labelled PRs must never inherit this dispatch's merge authority.
        return [41, 42, 43].map((number) => ({ number, pull_request: {} }));
      }
      if (method === c.github.rest.repos.listCommitStatusesForRef) {
        return [{ context: 'Gate / gate', state: 'success' }];
      }
      if (method !== c.github.rest.checks.listForRef) return paginate(method, args);
      actions.push(['check-read', args.ref]);
      checkReads += 1;
      // The initial snapshot is green. A new failure at the final snapshot
      // must still prevent either credential from reaching pulls.merge.
      return [
        { name: 'Gate', status: 'completed', conclusion: blocker === 'failed check'
          && checkReads > 1 ? 'failure' : 'success' },
        { name: 'Optional', status: 'completed', conclusion: 'skipped' },
      ];
    };
    c.github.graphql = async (_query, args) => {
      actions.push(['thread-read', args.number]);
      return { repository: { pullRequest: { reviewThreads: {
        nodes: blocker === 'active review thread'
          ? [{ isResolved: false, isOutdated: false }] : [],
        pageInfo: { hasNextPage: false, endCursor: null },
      } } } };
    };
    const guardsStart = source.indexOf('            async function activeReviewThreadFailure(');
    const guardsEnd = source.indexOf('            async function reviewGuardFailure(', guardsStart);
    assert.ok(guardsStart >= 0 && guardsEnd > guardsStart, 'shipped API guards must exist');
    vm.runInContext(source.slice(guardsStart, guardsEnd), c);

    await c.runScan();

    assert.deepEqual([...new Set(actions.filter(([kind]) => kind === 'selected-pr-read')
      .map(([, number]) => number))], [42]);
    const expectedReads = blocker === 'none' ? 3 : 2;
    assert.deepEqual(actions.filter(([kind]) => kind === 'check-read'),
      Array.from({ length: expectedReads }, () => ['check-read', 'current-head']));
    assert.deepEqual(actions.filter(([kind]) => kind === 'thread-read'),
      Array.from({ length: blocker === 'failed check' ? 0 : blocker === 'none' ? 2 : 1 },
        () => ['thread-read', 42]));
    if (blocker === 'none') {
      assert.equal(actions.filter(([kind]) => kind === 'merge-primary').length, 1);
      assert.deepEqual({ ...actions.find(([kind]) => kind === 'merge-fallback')[1] }, {
        owner: 'o', repo: 'r', pull_number: 42, merge_method: 'squash', sha: 'current-head',
      });
      assert.ok(actions.some(([kind, line]) => kind === 'info'
        && line === 'PUT /repos/o/r/pulls/42/merge - 200'));
    } else {
      assert.equal(actions.some(([kind]) => ['merge-primary', 'merge-fallback', 'remove-label']
        .includes(kind)), false);
      const rows = actions.find(([kind]) => kind === 'summary')[1];
      assert.match(rows[1][2], blocker === 'failed check'
        ? /Gate concluded failure/ : /1 active non-outdated review thread/);
    }
    assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [
      ['output', 'merged', blocker === 'none' ? '[42]' : '[]'],
    ]);
  });
}

for (const prNumber of [undefined, '', 'invalid', '99']) {
  test(`workflow dispatch without a matching PR refuses merge (${String(prNumber)})`, async () => {
    const { c, actions } = mergeScanHarness();
    c.context = { payload: { inputs: { pr_number: prNumber } } };
    c.loadPullRequest = async () => assert.fail('no PR is authorized by this dispatch');
    c.getOctokit = () => assert.fail('no fallback client is needed without an eligible PR');

    await c.runScan();

    assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [['output', 'merged', '[]']]);
    assert.equal(actions.some(([kind]) => ['merge', 'checks', 'threads', 'remove-label']
      .includes(kind)), false);
  });
}

test('direct github.token failure updates one bot receipt without requiring GET /user', async () => {
  const { c, actions, comments } = mergeScanHarness();
  c.actions = actions;
  c.comments = comments;
  const actor = installMergeFailurePublisher(c);
  Object.assign(actor, { login: 'github-actions[bot]', id: 41898282, type: 'Bot' });
  c.guardedMergeCredentialSource = () => 'github.token';
  c.process = { env: {} };
  c.require = () => assert.fail('a selected github.token must not construct a fallback client');
  c.github.rest.users.getAuthenticated = async () => {
    actions.push(['identity-denied']);
    const error = new Error('Resource not accessible by integration');
    error.status = 403;
    throw error;
  };

  for (const [status, message] of [
    [403, 'Resource not accessible by integration'],
    [405, 'Branch policy prevents merge'],
  ]) {
    actions.length = 0;
    failMerge(c, { status, message });

    await c.runScan();

    const note = `Merge failed: HTTP ${status} ${message}`;
    assert.equal(comments.length, 1, 'installation-token failures must reuse the bot receipt');
    assert.equal(comments[0].body, `${mergeFailureMarker}\n${note}`);
    assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [['warning', note]]);
    assert.equal(actions.filter(([kind]) => kind === 'identity-denied').length, 1,
      'only the merge diagnostic calls GET /user; the bot receipt must not depend on it');
    assert.equal(actions.filter(([kind]) => kind === 'create').length, status === 403 ? 1 : 0);
    assert.equal(actions.filter(([kind]) => kind === 'update').length, status === 405 ? 1 : 0);
    assert.ok(actions.some(([kind, line]) => kind === 'info'
      && line === `PUT /repos/o/r/pulls/42/merge - ${status}`));
    assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [['output', 'merged', '[]']]);
    assert.equal(actions.some(([kind]) => kind === 'remove-label'), false);
  }
});

for (const writer of ['SERVICE_BOT_PAT', 'github.token']) {
  for (const operation of ['list', 'create', 'update']) {
    test(`${writer} receipt ${operation} failure preserves the merge HTTP warning and result`, async () => {
      const { c, actions, comments } = mergeScanHarness();
      c.actions = actions;
      c.comments = comments;
      const actor = installMergeFailurePublisher(c);
      c.guardedMergeCredentialSource = () => writer;
      if (writer === 'github.token') {
        Object.assign(actor, { login: 'github-actions[bot]', type: 'Bot' });
        c.github.rest.users.getAuthenticated = async () => {
          // The merge diagnostic tolerates an unavailable identity; receipt
          // publication must use the known bot writer without this endpoint.
          actions.push(['identity-denied']);
          throw Object.assign(new Error('Identity unavailable'), { status: 403 });
        };
      }
      const previousBody = `${mergeFailureMarker}\nMerge failed: HTTP 409 Previous failure`;
      if (operation === 'update') {
        comments.push({ id: 100, user: { ...actor }, body: previousBody });
      }
      const publicationError = Object.assign(new Error(`${operation} unavailable`), { status: 503 });
      if (operation === 'list') {
        const paginate = c.paginateWithRetry;
        c.paginateWithRetry = async (method, args) => {
          if (method === c.github.rest.issues.listComments) {
            actions.push(['list-failed']);
            throw publicationError;
          }
          return paginate(method, args);
        };
      } else {
        c.github.rest.issues[`${operation}Comment`] = async (args) => {
          actions.push([`${operation}-failed`, args]);
          throw publicationError;
        };
      }
      const message = 'Resource not accessible by integration';
      const note = `Merge failed: HTTP 403 ${message}`;
      failMerge(c, { status: 403, message });

      await assert.doesNotReject(c.runScan());

      assert.deepEqual(actions.filter(([kind]) => kind === 'warning'), [
        ['warning', note],
        ['warning', `Unable to publish guarded merge failure receipt: HTTP 503 ${operation} unavailable`],
      ]);
      assert.equal(actions.filter(([kind]) => kind === `${operation}-failed`).length, 1);
      assert.equal(actions.some(([kind]) => ['create', 'update', 'remove-label'].includes(kind)), false,
        'publication failure must not create another receipt or perform merge cleanup');
      assert.equal(comments.length, operation === 'update' ? 1 : 0);
      if (operation === 'update') assert.equal(comments[0].body, previousBody);
      if (operation !== 'list') {
        const attemptedWrite = actions.find(([kind]) => kind === `${operation}-failed`)[1];
        assert.equal(attemptedWrite.body, `${mergeFailureMarker}\n${note}`);
        assert.equal(attemptedWrite[operation === 'create' ? 'issue_number' : 'comment_id'],
          operation === 'create' ? 42 : 100);
      }
      if (writer === 'github.token') {
        assert.equal(actions.filter(([kind]) => kind === 'identity-denied').length, 1,
          'only the merge diagnostic may call GET /user for a workflow writer');
      }
      const summaryRows = actions.find(([kind]) => kind === 'summary')[1];
      assert.deepEqual([...summaryRows[1]], ['#42', 'error', note]);
      assert.deepEqual(actions.filter(([kind]) => kind === 'output'), [['output', 'merged', '[]']]);
    });
  }
}

// Runs the shipped scan with the shipped checkStateFailure. Only the GitHub
// responses are supplied: statuses are newest first, as the API lists them.
function gateVerdictHarness(statuses, { headRepo = 'o/r' } = {}) {
  const { c, actions } = mergeScanHarness();
  const loadPullRequest = c.loadPullRequest;
  c.loadPullRequest = async (number) => {
    const pr = await loadPullRequest(number);
    return { ...pr, head: { ...pr.head, repo: { full_name: headRepo } } };
  };
  c.okConclusions = ['success', 'neutral', 'skipped'];
  // Combined status as GitHub computes it: the newest entry of each context,
  // 30 contexts per page, and pending when the head has none.
  const latest = [...new Map([...statuses].reverse().map((item) => [item.context, item])).values()];
  const states = latest.map((item) => item.state);
  const state = states.some((item) => ['failure', 'error'].includes(item)) ? 'failure'
    : states.length === 0 || states.includes('pending') ? 'pending' : 'success';
  c.github.rest.repos.getCombinedStatusForRef = async ({ ref }) => {
    assert.equal(ref, 'current-head');
    return { data: { state, total_count: latest.length, statuses: latest.slice(0, 30) } };
  };
  c.github.rest.repos.listCommitStatusesForRef = async ({ ref, per_page: perPage = 30, page = 1 }) => {
    assert.equal(ref, 'current-head', 'the verdict must belong to the exact head');
    return { data: statuses.slice((page - 1) * perPage, page * perPage) };
  };
  c.github.rest.checks = { listForRef() {} };
  const paginate = c.paginateWithRetry;
  c.paginateWithRetry = async (method, args) => {
    if (method === c.github.rest.checks.listForRef) {
      return [{ name: 'lint', status: 'completed', conclusion: 'success' }];
    }
    if (method !== c.github.rest.repos.listCommitStatusesForRef) return paginate(method, args);
    const items = [];
    for (let page = 1; ; page += 1) {
      const { data } = await method({ ...args, page });
      items.push(...data);
      if (data.length < (args.per_page || 30)) return items;
    }
  };
  const checkStart = source.indexOf('            async function checkStateFailure(');
  const checkEnd = source.indexOf('            async function reviewGuardFailure(', checkStart);
  assert.ok(checkStart >= 0 && checkEnd > checkStart, 'shipped check guard must exist');
  vm.runInContext(source.slice(checkStart, checkEnd), c);
  return { c, actions };
}

async function assertGateRefusal({ c, actions }, reason) {
  await c.runScan();
  assert.equal(actions.some(([kind]) => kind === 'merge'), false);
  assert.deepEqual([...actions.find(([kind]) => kind === 'summary')[1][1]], ['#42', 'skipped', reason]);
}

async function assertGateAccepts({ c, actions }) {
  assert.equal(await c.checkStateFailure('current-head'), '');
  await c.runScan();
  assert.equal(actions.find(([kind]) => kind === 'merge')?.[1].sha, 'current-head');
}

const gate = (state) => ({ context: 'Gate / gate', state });
const otherStatuses = (count) => Array.from({ length: count },
  (_, index) => ({ context: `other ${index}`, state: 'success' }));
const gateNotReported = 'Gate / gate has not reported on this head.';

test('guarded merge refuses a head without a Gate verdict', async () => {
  await assertGateRefusal(gateVerdictHarness([]), gateNotReported);
  await assertGateRefusal(gateVerdictHarness(otherStatuses(2)), gateNotReported);
});

test('guarded merge refuses a fork head without a Gate verdict', async () => {
  await assertGateRefusal(gateVerdictHarness([], { headRepo: 'fork/r' }), gateNotReported);
});

test('guarded merge accepts a head with a successful Gate verdict', async () => {
  await assertGateAccepts(gateVerdictHarness([gate('success')]));
  await assertGateAccepts(gateVerdictHarness([gate('success'), gate('pending')]));
});

for (const state of ['pending', 'failure', 'error']) {
  test(`guarded merge refuses a head whose newest Gate verdict is ${state}`, async () => {
    await assertGateRefusal(gateVerdictHarness([gate(state), gate('success')]),
      `Gate / gate is ${state}, not success.`);
  });
}

for (const before of [35, 120]) {
  test(`guarded merge finds the newest Gate verdict behind ${before} newer statuses`, async () => {
    await assertGateAccepts(gateVerdictHarness(
      [...otherStatuses(before), gate('success'), gate('failure')]));
    await assertGateRefusal(gateVerdictHarness(
      [...otherStatuses(before), gate('failure'), gate('success')]),
    'Gate / gate is failure, not success.');
  });
}
