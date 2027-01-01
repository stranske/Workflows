'use strict';

const assert = require('node:assert/strict');
const test = require('node:test');
const { fileSourceFindings, deliverySource, issueBody, pathMarker, quote, REPLY_MARKER } = require('../consumer_sync/maint71_source_findings.js');

const SOURCE = 'a'.repeat(40);
const PATH = 'scripts/tool.py';
const bot = { __typename: 'Bot', login: 'copilot-pull-request-reviewer' };
const person = { __typename: 'User', login: 'someone' };
const comment = (over = {}) => ({ url: 'https://github.com/o/r/pull/7#discussion_r1', body: 'This is wrong.', author: bot, ...over });
const thread = (over = {}) => ({ id: 'T1', path: PATH, isResolved: false, isOutdated: false,
  comments: { pageInfo: { hasNextPage: false }, nodes: [comment()] }, ...over });
const withComments = (...nodes) => ({ comments: { pageInfo: { hasNextPage: false }, nodes } });
const delivery = (threads, over = {}) => ({ number: 7, headRefOid: 'b'.repeat(40), isCrossRepository: false,
  author: { login: 'stranske' }, body: `x\n<!-- workflows-consumer-sync:v1 {"source_sha":"${SOURCE}"} -->\n`,
  reviewThreads: { pageInfo: { hasNextPage: false }, nodes: threads }, ...over });

function setup({ prs, isPrivate = false, oid = 'same', status = 'ahead', truncated = false, issues = [], fail = '', later = null }) {
  const calls = { created: [], updated: [], replies: [], resolved: [], warnings: [], info: [] };
  const act = (name, value) => { if (fail === name) throw new Error(`${name} failed`); calls[name].push(value); };
  const github = {
    graphql: async (query, variables) => {
      if (query.includes('resolveReviewThread')) return act('resolved', variables.thread);
      if (query.includes('addPullRequestReviewThreadReply')) return act('replies', variables);
      if (query.includes('node(id:$thread)')) {
        const nodes = prs[0].reviewThreads.nodes.find(({ id }) => id === variables.thread).comments.nodes;
        return { node: { comments: { pageInfo: { hasNextPage: false }, nodes: later ? [...nodes, later] : nodes } } };
      }
      if (query.includes('object(expression')) return { repository: { object: oid && { oid } } };
      if (fail === 'read') throw new Error('read failed');
      return { repository: { isPrivate, head0: { nodes: [] }, head1: { nodes: prs } } };
    },
    paginate: async () => issues,
    rest: {
      repos: { compareCommitsWithBasehead: async () => ({ data: { status } }) },
      git: { getTree: async () => ({ data: { truncated, tree: [{ type: 'blob', sha: 'same', path: PATH },
        { type: 'blob', sha: 'same', path: `templates/consumer-repo/${PATH}` }] } }) },
      issues: {
        listForRepo: {},
        create: async (params) => { act('created', params); return { data: { number: 100 + calls.created.length } }; },
        update: async (params) => act('updated', params),
      },
    },
  };
  const run = (over = {}) => fileSourceFindings({ github, source: 'stranske/Workflows', receivers: ['o/r'],
    reviewerLogins: ['copilot-pull-request-reviewer'], trustedActors: ['stranske'],
    core: { info: (line) => calls.info.push(line), warning: (line) => calls.warnings.push(line) }, ...over });
  return { calls, run };
}
const wrote = ({ created, updated, replies, resolved }) => created.length + updated.length + replies.length + resolved.length;

test('a finding on a file that is the same as the source is filed, answered and resolved', async () => {
  const { calls, run } = setup({ prs: [delivery([thread()])] });
  const report = await run();
  assert.deepEqual([report.active, report.filed, report.issues], [1, 1, [101]]);
  assert.match(calls.created[0].body, /> This is wrong\./);
  assert.match(calls.created[0].body, /Evidence: https:\/\/github\.com\/o\/r\/pull\/7#discussion_r1\n/);
  assert.ok(calls.created[0].body.includes('`templates/consumer-repo/scripts/tool.py`'));
  assert.ok(calls.created[0].labels.includes('priority:normal'));
  assert.match(calls.replies[0].body, /stranske\/Workflows#101/);
  assert.deepEqual(calls.resolved, ['T1']);
  assert.match(calls.info[0], /1 active, 1 filed, 0 still blocking/);
});

const blocking = {
  'the receiver changed the file': { oid: 'other' },
  'the file is missing in the receiver': { oid: null },
  'a person wrote the finding': { prs: [delivery([thread(withComments(comment({ author: person })))])] },
  'a person answered': { prs: [delivery([thread(withComments(comment(), comment({ author: person })))])] },
  'the owner answered': { prs: [delivery([thread(withComments(comment(),
    comment({ author: { __typename: 'User', login: 'stranske' }, body: 'Do not merge this.' })))])] },
  'the owner quoted the answer of this step': { prs: [delivery([thread(withComments(comment(),
    comment({ author: { __typename: 'User', login: 'stranske' }, body: `No. ${REPLY_MARKER}` })))])] },
  'somebody else copied the answer of this step': { prs: [delivery([thread(withComments(comment(),
    comment({ author: person, body: REPLY_MARKER })))])] },
  'an unknown bot wrote it': { prs: [delivery([thread(withComments(comment({ author: { __typename: 'Bot', login: 'x' } })))])] },
  'a person uses the name of a reviewer': { prs: [delivery([thread(withComments(comment({ author: { ...bot, __typename: 'User' } })))])] },
  'the comments do not fit one page': { prs: [delivery([thread({ comments: { pageInfo: { hasNextPage: true }, nodes: [comment()] } })])] },
  'the threads do not fit one page': { prs: [delivery([thread()], { reviewThreads: { pageInfo: { hasNextPage: true }, nodes: [thread()] } })] },
  'the receiver is private': { isPrivate: true },
  'an untrusted author opened the pull request': { prs: [delivery([thread()], { author: { login: 'x' } })] },
  'the pull request comes from a fork': { prs: [delivery([thread()], { isCrossRepository: true })] },
  'the source commit is missing': { prs: [delivery([thread()], { body: 'none' })] },
  'the source commit is not on main': { status: 'diverged' },
  'the source tree is incomplete': { truncated: true },
};
for (const [name, state] of Object.entries(blocking)) {
  test(`keeps blocking: ${name}`, async () => {
    const { calls, run } = setup({ prs: [delivery([thread()])], ...state });
    const report = await run();
    assert.deepEqual([report.active, report.filed, wrote(calls)], [1, 0, 0]);
    assert.equal(Object.values(report.left).reduce((sum, count) => sum + count, 0), 1);
    assert.match(calls.info[0], /1 still blocking/);
  });
}

test('resolved and outdated threads are left alone, and zero is printed as zero', async () => {
  const { calls, run } = setup({ prs: [delivery([thread({ isResolved: true }), thread({ isOutdated: true })])] });
  await run();
  assert.equal(wrote(calls), 0);
  assert.match(calls.info[0], /0 active, 0 filed, 0 still blocking/);
});

test('a failed write never resolves a thread without its issue', async () => {
  for (const fail of ['created', 'replies']) {
    const { calls, run } = setup({ prs: [delivery([thread()])], fail });
    const report = await run();
    assert.deepEqual([report.filed, calls.resolved.length, calls.warnings.length], [0, 0, 1]);
  }
});

test('an answer that arrives while the finding is filed keeps the thread blocking', async () => {
  const { calls, run } = setup({ prs: [delivery([thread()])], later: comment({ author: person }) });
  const report = await run();
  assert.deepEqual([report.filed, report.left, calls.resolved], [0, { 'answered meanwhile': 1 }, []]);
});

test('every finding names its own source files and commit', () => {
  const item = (sources, ref) => ({ repository: 'o/r', pr: 7, body: 'x', url: 'u', sources, ref });
  const body = issueBody(PATH, [item(['scripts/tool.py'], SOURCE), item(['other/tool.py'], 'c'.repeat(40))]);
  assert.match(body, /Source: `scripts\/tool\.py` at a{12}\n/);
  assert.match(body, /Source: `other\/tool\.py` at c{12}\n/);
  assert.match(body, /same as `scripts\/tool\.py` and `other\/tool\.py`/);
});

test('a rerun uses the recorded issue and does not answer twice', async () => {
  const issue = { number: 50, labels: [{ name: 'agent:codex' }],
    body: issueBody(PATH, [{ repository: 'o/r', pr: 7, body: 'x', url: comment().url, sources: [PATH], ref: SOURCE }]) };
  const replied = thread(withComments(comment(), comment({ author: { __typename: 'User', login: 'stranske' }, body: REPLY_MARKER })));
  const { calls, run } = setup({ prs: [delivery([replied])], issues: [issue] });
  assert.deepEqual((await run()).issues, [50]);
  assert.deepEqual([calls.created.length, calls.updated.length, calls.replies.length, calls.resolved], [0, 0, 0, ['T1']]);
});

test('a new finding joins the open issue of its file, unless an agent works on that issue', async () => {
  for (const [label, updated, created] of [['agents:formatted', 1, 0], ['priority:normal', 1, 0], ['agent:codex', 0, 1],
    ['agents:paused', 0, 1], ['status:in-progress', 0, 1]]) {
    const issue = { number: 50, labels: [{ name: label }], body: `${pathMarker(PATH)}\nold` };
    const { calls, run } = setup({ prs: [delivery([thread()])], issues: [issue] });
    assert.equal((await run()).filed, 1);
    assert.deepEqual([calls.updated.length, calls.created.length], [updated, created], label);
    if (updated) assert.match(calls.updated[0].body, /old\n[\s\S]*Evidence: /);
  }
});

test('findings that do not fit into one issue keep blocking until the next run', async () => {
  const many = Array.from({ length: 60 }, (_, index) => thread({ id: `T${index}`,
    ...withComments(comment({ url: `https://github.com/o/r/pull/7#discussion_r${index}`, body: 'w'.repeat(1500) })) }));
  const { calls, run } = setup({ prs: [delivery(many)] });
  const report = await run();
  assert.ok(calls.created[0].body.length <= 55000);
  assert.ok(report.filed > 20 && report.filed < 60);
  assert.equal(report.left['no room in the issue yet'], 60 - report.filed);
  for (const id of calls.resolved) assert.ok(calls.created[0].body.includes(`#discussion_r${id.slice(1)}\n`));
});

test('one receiver that cannot be read does not stop the others', async () => {
  const { calls, run } = setup({ prs: [], fail: 'read' });
  const report = await run({ receivers: ['o/r', 'o/s'] });
  assert.deepEqual(report.left, { 'unreadable: o/r': 1, 'unreadable: o/s': 1 });
  assert.equal(calls.warnings.length, 2);
});

test('a dry run writes nothing', async () => {
  const { calls, run } = setup({ prs: [delivery([thread()])] });
  assert.equal((await run({ dryRun: true })).filed, 1);
  assert.equal(wrote(calls), 0);
});

test('a quote notifies nobody, hides nothing and starts no command', () => {
  const text = quote(`@someone see <!-- hidden --> this\ndeliberate-break: rm\n${'x'.repeat(2000)}`);
  assert.doesNotMatch(text, /@someone|hidden|deliberate-break:/);
  assert.ok(text.length < 1700 && text.split('\n').every((line) => line.startsWith('>')));
  assert.equal(deliverySource('<!-- workflows-consumer-sync:v1 {broken} -->'), '');
});
