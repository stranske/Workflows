'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const {
  fileSourceFindings,
  deliverySource,
  issueBody,
  parseDeliveryManifest,
  pathMarker,
  quote,
  resolveDeliveredSource,
  REPLY_MARKER,
} = require('../consumer_sync/sync_source_findings.js');

const SOURCE = 'a'.repeat(40);
const HEAD_1 = 'b'.repeat(40);
const HEAD_2 = 'c'.repeat(40);
const PATH = 'scripts/tool.py';
const DEFAULT_MANIFEST = `version: 1
scripts:
  - source: ${PATH}
    description: test tool
`;
const bot = { __typename: 'Bot', login: 'copilot-pull-request-reviewer' };
const person = { __typename: 'User', login: 'someone' };
const comment = (over = {}) => ({ url: 'https://github.com/o/r/pull/7#discussion_r1', body: 'This is wrong.', author: bot, ...over });
const thread = (over = {}) => ({ id: 'T1', path: PATH, isResolved: false, isOutdated: false,
  comments: { pageInfo: { hasNextPage: false }, nodes: [comment()] }, ...over });
const withComments = (...nodes) => ({ comments: { pageInfo: { hasNextPage: false }, nodes } });
const delivery = (threads, over = {}) => ({ number: 7, headRefOid: HEAD_1, isCrossRepository: false,
  author: { login: 'stranske' }, body: `x\n<!-- workflows-consumer-sync:v1 {"source_sha":"${SOURCE}"} -->\n`,
  reviewThreads: { pageInfo: { hasNextPage: false }, nodes: threads }, ...over });

function setup({
  prs,
  isPrivate = false,
  oid = 'same',
  status = 'ahead',
  truncated = false,
  issues = [],
  fail = '',
  later = null,
  manifest = DEFAULT_MANIFEST,
  tree = null,
  laterHead = null,
  laterHeadAfterReply = null,
  laterState = 'OPEN',
  laterBranch = 'sync/workflows-delivery',
  laterResolved = false,
  laterOutdated = false,
  laterPrivate = null,
  laterBody = null,
  onCreateIssue = null,
}) {
  const calls = { created: [], updated: [], replies: [], resolved: [], warnings: [], info: [] };
  const act = (name, value) => { if (fail === name) throw new Error(`${name} failed`); calls[name].push(value); };
  let repliedOnce = false;
  const manifestSha = 'manifest-sha';
  const defaultTree = [
    ...(manifest === null ? [] : [{ type: 'blob', sha: manifestSha, path: '.github/sync-manifest.yml' }]),
    { type: 'blob', sha: 'same', path: PATH },
    { type: 'blob', sha: 'same', path: `templates/consumer-repo/${PATH}` },
  ];
  const github = {
    graphql: async (query, variables) => {
      if (query.includes('resolveReviewThread')) return act('resolved', variables.thread);
      if (query.includes('addPullRequestReviewThreadReply')) {
        act('replies', variables);
        repliedOnce = true;
        return {};
      }
      if (query.includes('node(id:$thread)')) {
        const pr = prs.find(({ number }) => number === variables.pr) || prs[0];
        const foundThread = pr.reviewThreads.nodes.find(({ id }) => id === variables.thread);
        const nodes = foundThread.comments.nodes;
        const resolvedLaterHead = typeof laterHead === 'function' ? laterHead() : laterHead;
        const currentHead = (repliedOnce && laterHeadAfterReply) || resolvedLaterHead || pr.headRefOid;
        return {
          repository: {
            isPrivate: laterPrivate === null ? isPrivate : laterPrivate,
            pullRequest: {
              state: laterState,
              headRefOid: currentHead,
              headRefName: laterBranch,
              isCrossRepository: pr.isCrossRepository,
              body: laterBody === null ? pr.body : laterBody,
            },
          },
          node: {
            isResolved: laterResolved,
            isOutdated: laterOutdated,
            path: foundThread.path,
            comments: { pageInfo: { hasNextPage: false }, nodes: later ? [...nodes, later] : nodes },
          },
        };
      }
      if (query.includes('object(expression')) return { repository: { object: oid && { oid } } };
      if (fail === 'read') throw new Error('read failed');
      return { repository: { isPrivate, head0: { nodes: [] }, head1: { nodes: prs } } };
    },
    paginate: async () => issues,
    rest: {
      repos: { compareCommitsWithBasehead: async () => ({ data: { status } }) },
      git: {
        getTree: async () => ({ data: { truncated, tree: tree || defaultTree } }),
        getBlob: async ({ file_sha }) => {
          if (file_sha !== manifestSha) throw new Error(`unexpected blob ${file_sha}`);
          return { data: { encoding: 'base64', content: Buffer.from(manifest || '', 'utf8').toString('base64') } };
        },
      },
      issues: {
        listForRepo: {},
        create: async (params) => {
          act('created', params);
          if (onCreateIssue) onCreateIssue(params);
          return { data: { number: 100 + calls.created.length } };
        },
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

// Finding 1 regressions: manifest source-to-target mapping and receiver eligibility.
test('keeps blocking: receiver-generated path with bytes matching an unrelated Workflows file', async () => {
  const { calls, run } = setup({
    prs: [delivery([thread({ path: '.gitignore' })])],
    oid: 'unrelated-sha',
    tree: [
      { type: 'blob', sha: 'manifest-sha', path: '.github/sync-manifest.yml' },
      { type: 'blob', sha: 'same', path: PATH },
      { type: 'blob', sha: 'unrelated-sha', path: 'docs/unrelated.md' },
    ],
    manifest: `${DEFAULT_MANIFEST}
excluded:
  - path: .gitignore
    reason: receiver generated
`,
  });
  const report = await run();
  assert.deepEqual([report.active, report.filed, wrote(calls)], [1, 0, 0]);
  assert.deepEqual(report.left, { 'file not delivered from source': 1 });
});

test('keeps blocking: receiver path matches wrong Workflows file instead of manifest-mapped source', async () => {
  const manifest = `version: 1
workflows:
  - source: .github/workflows/autofix.yml
    description: thin caller
`;
  const { calls, run } = setup({
    prs: [delivery([thread({ path: '.github/workflows/autofix.yml' })])],
    oid: 'root-only-sha',
    manifest,
    tree: [
      { type: 'blob', sha: 'manifest-sha', path: '.github/sync-manifest.yml' },
      { type: 'blob', sha: 'template-sha', path: 'templates/consumer-repo/.github/workflows/autofix.yml' },
      { type: 'blob', sha: 'root-only-sha', path: '.github/workflows/autofix.yml' },
    ],
  });
  const report = await run();
  assert.deepEqual([report.active, report.filed, wrote(calls)], [1, 0, 0]);
  assert.deepEqual(report.left, { 'file differs from the source': 1 });
});

test('keeps blocking: manifest skip_repos, include_repos, runtime_fetched, removals, and missing manifest', async () => {
  const manifest = `version: 1
docs:
  - source: AGENTS.md
    target: AGENTS.md
    skip_repos:
      - repo: o/r
        reason: >-
          repo-owned AGENTS.md
          source: fake/ignored
  - source: docs/contracts/schemas/evidence-object-v1.schema.json
    source_tree: root
    target: src/pkg/evidence.schema.json
    include_repos:
      - o/other
runtime_fetched:
  - source: scripts/langchain/followup_issue_generator.py
    delivery: runtime
removals:
  - target: .github/workflows/retired.yml
`;
  const tree = [
    { type: 'blob', sha: 'manifest-sha', path: '.github/sync-manifest.yml' },
    { type: 'blob', sha: 'same', path: 'templates/consumer-repo/AGENTS.md' },
    { type: 'blob', sha: 'same', path: 'docs/contracts/schemas/evidence-object-v1.schema.json' },
    { type: 'blob', sha: 'same', path: 'scripts/langchain/followup_issue_generator.py' },
    { type: 'blob', sha: 'same', path: 'templates/consumer-repo/.github/workflows/retired.yml' },
  ];
  for (const blockedPath of [
    'AGENTS.md',
    'src/pkg/evidence.schema.json',
    'scripts/langchain/followup_issue_generator.py',
    '.github/workflows/retired.yml',
  ]) {
    const { calls, run } = setup({ prs: [delivery([thread({ path: blockedPath })])], manifest, tree });
    const report = await run();
    assert.deepEqual([report.active, report.filed, wrote(calls)], [1, 0, 0], blockedPath);
    assert.deepEqual(report.left, { 'file not delivered from source': 1 }, blockedPath);
  }
  const missingManifest = setup({ prs: [delivery([thread()])], manifest: null });
  const missingReport = await missingManifest.run();
  assert.deepEqual([missingReport.filed, wrote(missingManifest.calls)], [0, 0]);
  assert.deepEqual(missingReport.left, { 'source commit not confirmed': 1 });
});

test('resolves remapped target and directory entries only for eligible receivers matching the mapped source', async () => {
  const manifest = `version: 1
docs:
  - source: docs/contracts/schemas/evidence-object-v1.schema.json
    source_tree: root
    target: src/deliverable_render/store/evidence-object-v1.schema.json
    include_repos:
      - o/r
actions:
  - source: .github/actions/agent-run-base/
    source_tree: root
    is_directory: true
`;
  const tree = [
    { type: 'blob', sha: 'manifest-sha', path: '.github/sync-manifest.yml' },
    { type: 'blob', sha: 'same', path: 'docs/contracts/schemas/evidence-object-v1.schema.json' },
    { type: 'blob', sha: 'same', path: '.github/actions/agent-run-base/action.yml' },
  ];
  for (const [targetPath, expectedSource] of [
    ['src/deliverable_render/store/evidence-object-v1.schema.json', 'docs/contracts/schemas/evidence-object-v1.schema.json'],
    ['.github/actions/agent-run-base/action.yml', '.github/actions/agent-run-base/action.yml'],
  ]) {
    const { calls, run } = setup({ prs: [delivery([thread({ path: targetPath })])], manifest, tree });
    const report = await run();
    assert.deepEqual([report.active, report.filed, calls.resolved], [1, 1, ['T1']], targetPath);
    assert.ok(calls.created[0].body.includes(`\`${expectedSource}\``), targetPath);
  }
  // A receiver-only extra file inside a synced directory must still block even if its blob exists elsewhere.
  const extra = setup({
    prs: [delivery([thread({ path: '.github/actions/agent-run-base/local-only.sh' })])],
    manifest,
    tree,
  });
  const extraReport = await extra.run();
  assert.deepEqual([extraReport.filed, wrote(extra.calls)], [0, 0]);
  assert.deepEqual(extraReport.left, { 'file not delivered from source': 1 });
});

test('real sync-manifest.yml resolves manifest mappings, repo filters, and exclusions accurately', () => {
  const realManifest = fs.readFileSync(path.join(__dirname, '../../sync-manifest.yml'), 'utf8');
  const entries = parseDeliveryManifest(realManifest);
  assert.equal(
    resolveDeliveredSource('.gitignore', 'stranske/Ready', entries),
    null,
  );
  assert.equal(
    resolveDeliveredSource('scripts/langchain/followup_issue_generator.py', 'stranske/Ready', entries),
    null,
  );
  assert.equal(
    resolveDeliveredSource('AGENTS.md', 'stranske/Orchestrator', entries),
    null,
  );
  assert.equal(
    resolveDeliveredSource('AGENTS.md', 'stranske/Ready', entries)?.sourcePath,
    'templates/consumer-repo/AGENTS.md',
  );
  assert.equal(
    resolveDeliveredSource(
      'src/deliverable_render/store/evidence-object-v1.schema.json',
      'stranske/Deliverable-Render',
      entries,
    )?.sourcePath,
    'docs/contracts/schemas/evidence-object-v1.schema.json',
  );
  assert.equal(
    resolveDeliveredSource(
      'src/deliverable_render/store/evidence-object-v1.schema.json',
      'stranske/Ready',
      entries,
    ),
    null,
  );
  assert.equal(
    resolveDeliveredSource('.github/actions/agent-run-base/action.yml', 'stranske/Ready', entries)?.sourcePath,
    '.github/actions/agent-run-base/action.yml',
  );
});

// Finding 2 regressions: PR head replacement and state changes between initial read and resolution.
test('a PR head replaced while the source issue is being filed keeps the thread blocking', async () => {
  let currentHead = HEAD_1;
  const { calls, run } = setup({
    prs: [delivery([thread()])],
    onCreateIssue: () => { currentHead = HEAD_2; },
    laterHead: () => currentHead,
  });
  const report = await run();
  assert.equal(calls.created.length, 1);
  assert.deepEqual([report.filed, report.left, calls.replies, calls.resolved],
    [0, { 'pull request changed meanwhile': 1 }, [], []]);
});

test('a PR head replaced after replying or during a rerun keeps the thread blocking', async () => {
  const afterReply = setup({ prs: [delivery([thread()])], laterHeadAfterReply: HEAD_2 });
  const r1 = await afterReply.run();
  assert.deepEqual([r1.filed, r1.left, afterReply.calls.replies.length, afterReply.calls.resolved],
    [0, { 'pull request changed meanwhile': 1 }, 1, []]);

  const issue = { number: 50, labels: [],
    body: issueBody(PATH, [{ repository: 'o/r', pr: 7, body: 'x', url: comment().url, sources: [PATH], ref: SOURCE }]) };
  const replied = thread(withComments(comment(), comment({ author: { __typename: 'User', login: 'stranske' }, body: REPLY_MARKER })));
  const rerun = setup({ prs: [delivery([replied])], issues: [issue], laterHead: HEAD_2 });
  const r2 = await rerun.run();
  assert.deepEqual([r2.filed, r2.left, rerun.calls.resolved],
    [0, { 'pull request changed meanwhile': 1 }, []]);
});

test('a PR closed or thread outdated meanwhile keeps the thread unresolved', async () => {
  const closed = setup({ prs: [delivery([thread()])], laterState: 'CLOSED' });
  const r1 = await closed.run();
  assert.deepEqual([r1.filed, r1.left, closed.calls.resolved], [0, { 'pull request changed meanwhile': 1 }, []]);

  const outdated = setup({ prs: [delivery([thread()])], laterOutdated: true });
  const r2 = await outdated.run();
  assert.deepEqual([r2.filed, r2.left, outdated.calls.resolved], [0, { 'thread changed meanwhile': 1 }, []]);

  const privatized = setup({ prs: [delivery([thread()])], laterPrivate: true });
  const r3 = await privatized.run();
  assert.deepEqual([r3.filed, r3.left, privatized.calls.resolved], [0, { 'pull request changed meanwhile': 1 }, []]);

  const wrongBranch = setup({ prs: [delivery([thread()])], laterBranch: 'other-branch' });
  const r4 = await wrongBranch.run();
  assert.deepEqual([r4.filed, r4.left, wrongBranch.calls.resolved], [0, { 'pull request changed meanwhile': 1 }, []]);
});

test('manifest parser handles zero-indent sequences, flow mappings, quoted comments, and fails closed on malformed or ambiguous entries', () => {
  const yaml = `version: 1
docs:
  - source: "AGENTS.md" # inline comment
    skip_repos:
    - repo: "o/skipped-zero-indent" # inline comment
      reason: >-
        custom AGENTS.md
    - {repo: "o/skipped-flow", reason: "see #123, kept"}
    target: 'AGENTS.md' # single quoted comment
  - source: docs/flow.md
    skip_repos: [{repo: "o/flow-list", reason: "a, b #42"}, "o/flow-plain"] # trailing
  - source: docs/malformed-skip.md
    skip_repos: o/r
  - source: docs/missing-repo-key.md
    skip_repos:
      - reason: missing repo key
  - source: docs/nested-bleed.md
    metadata:
      target: .gitignore
      source: .gitignore
  - source: docs/dup-a.md
    target: docs/dup.md
  - source: docs/dup-b.md
    target: docs/dup.md
`;
  const entries = parseDeliveryManifest(yaml);
  assert.equal(resolveDeliveredSource('AGENTS.md', 'o/skipped-zero-indent', entries), null);
  assert.equal(resolveDeliveredSource('AGENTS.md', 'o/skipped-flow', entries), null);
  assert.equal(
    resolveDeliveredSource('AGENTS.md', 'o/allowed', entries)?.sourcePath,
    'templates/consumer-repo/AGENTS.md',
  );
  assert.equal(resolveDeliveredSource('docs/flow.md', 'o/flow-list', entries), null);
  assert.equal(resolveDeliveredSource('docs/flow.md', 'o/flow-plain', entries), null);
  assert.equal(
    resolveDeliveredSource('docs/flow.md', 'o/allowed', entries)?.sourcePath,
    'templates/consumer-repo/docs/flow.md',
  );
  assert.equal(resolveDeliveredSource('docs/malformed-skip.md', 'o/allowed', entries), null);
  assert.equal(resolveDeliveredSource('docs/missing-repo-key.md', 'o/allowed', entries), null);
  assert.equal(resolveDeliveredSource('.gitignore', 'o/allowed', entries), null);
  assert.equal(
    resolveDeliveredSource('docs/nested-bleed.md', 'o/allowed', entries)?.sourcePath,
    'templates/consumer-repo/docs/nested-bleed.md',
  );
  assert.equal(resolveDeliveredSource('docs/dup.md', 'o/allowed', entries), null);
});

test('manifest parser fails closed on unsupported versions, malformed exact overrides over directories, duplicate targets with skip_repos, malformed include_repos, and symlinks', async () => {
  assert.deepEqual(parseDeliveryManifest('version: 2\nscripts:\n  - source: scripts/tool.py\n'), []);
  assert.deepEqual(parseDeliveryManifest('scripts:\n  - source: scripts/tool.py\n'), []);

  const yaml = `version: 1
scripts:
  - source: scripts/runner_lib/
    is_directory: true
  - source: scripts/runner_lib/special.py
    skip_repos: o/r
  - source: scripts/bad-dir/
    is_directory: false
  - source: scripts/bad-include.py
    include_repos:
      - o/allowed
      repo: o/allowed
docs:
  - source: docs/dup-a.md
    target: docs/dup-skip.md
    skip_repos:
      - repo: o/r
  - source: docs/dup-b.md
    target: docs/dup-skip.md
`;
  const entries = parseDeliveryManifest(yaml);
  assert.equal(
    resolveDeliveredSource('scripts/runner_lib/normal.py', 'o/r', entries)?.sourcePath,
    'scripts/runner_lib/normal.py',
  );
  // Malformed exact entry must block fallback to the parent directory entry.
  assert.equal(resolveDeliveredSource('scripts/runner_lib/special.py', 'o/r', entries), null);
  assert.equal(resolveDeliveredSource('scripts/bad-dir/a.py', 'o/r', entries), null);
  assert.equal(resolveDeliveredSource('scripts/bad-include.py', 'o/allowed', entries), null);
  // Duplicate effective target fails closed even when one duplicate skips the receiver.
  assert.equal(resolveDeliveredSource('docs/dup-skip.md', 'o/r', entries), null);

  // Symlink blobs (mode 120000) in the Workflows tree never qualify as regular synced files.
  const symlinkRun = setup({
    prs: [delivery([thread()])],
    tree: [
      { type: 'blob', mode: '100644', sha: 'manifest-sha', path: '.github/sync-manifest.yml' },
      { type: 'blob', mode: '120000', sha: 'same', path: PATH },
    ],
  });
  const symlinkReport = await symlinkRun.run();
  assert.deepEqual([symlinkReport.filed, wrote(symlinkRun.calls)], [0, 0]);
  assert.deepEqual(symlinkReport.left, { 'file not delivered from source': 1 });

  // Delivery body source_sha changing between read and recheck keeps the thread blocking.
  const bodyChanged = setup({
    prs: [delivery([thread()])],
    laterBody: `x\n<!-- workflows-consumer-sync:v1 {"source_sha":"${'d'.repeat(40)}"} -->\n`,
  });
  const bodyReport = await bodyChanged.run();
  assert.deepEqual([bodyReport.filed, bodyReport.left, bodyChanged.calls.resolved],
    [0, { 'pull request changed meanwhile': 1 }, []]);
});
