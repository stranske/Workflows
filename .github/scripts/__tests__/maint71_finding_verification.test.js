'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { sha256, validateIndependentFindingVerification: validate,
  validateIndependentFindingFromNative, validateNativeConversationDisposition, readProofReceipt } = require('../consumer_sync/maint71_finding_verification');
const { validateReviewResolutionProof } = require('../consumer_sync/maint71_merge_sync_prs');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function fixture() {
  const head = 'a'.repeat(40);
  const proof = { schema: 'workflows-sync-review-resolution/v1', repository: 'stranske/Ready',
    pr: 1, head_sha: head, thread_id: 'PRRT_1', originating_reviewer: 'codex',
    source_fix_sha: 'b'.repeat(40), evidence_url: 'https://github.com/stranske/Workflows/pull/1',
    reviewer_acceptance_url: 'https://github.com/stranske/Workflows/issues/1836#issuecomment-1',
    acceptance_mode: 'independent-verification', reason: 'Specific source repair verified' };
  const record = { durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    plan_id: 'plan', generation: 'gen', source_commit: 'c'.repeat(40) };
  const binding = { repository: proof.repository, pr: 1, head_sha: head, thread_id: proof.thread_id,
    originating_reviewer: 'codex', plan_id: 'plan', generation: 'gen', source_commit: record.source_commit };
  const original = { body: 'Specific finding, not generic PR approval', author: { login: 'origin' } };
  const request = { url: 'request', author: { login: 'stranske' },
    createdAt: '2026-10-04T01:00:00Z',
    body: `<!-- maint71-review-disposition:v1 ${JSON.stringify(binding)} -->` };
  const completion = { url: 'completion', author: { login: 'origin' }, commit: { oid: head },
    createdAt: '2026-10-04T01:01:00Z', body: 'Clean review.' };
  const thread = { id: proof.thread_id, isResolved: false,
    comments: { pageInfo: { hasNextPage: false }, nodes: [original, request, completion] } };
  const result = { ...binding, schema: 'workflows-sync-finding-verification/v1', verdict: 'PASS',
    status: 'completed', coverage: 'complete', verifier_profile: 'sol', assessment_id: 'd'.repeat(64),
    result_sha256: 'e'.repeat(64), rationale: 'Independent assessment reproduces this finding and confirms the contained source fix.',
    source_fix_sha: proof.source_fix_sha, evidence_url: proof.evidence_url,
    finding_sha256: sha256(original.body), completed_at: '2026-10-04T01:02:00Z',
    reassessment_request_url: 'request', originating_completion_url: 'completion',
    validation: [{ command: 'node regression', exit_code: 0, negative_control: 'failed-before-fix' }] };
  const comment = { id: 1, html_url: proof.reviewer_acceptance_url, user: { login: 'stranske' },
    created_at: '2026-10-04T01:03:00Z' };
  const args = { proof, record, thread, threads: { pageInfo: { hasNextPage: false }, nodes: [thread] },
    comment, policy: { finding_verification_fallback: { enabled: true,
      trusted_publishers: ['stranske'], verifier_profiles: ['sol'] } },
    reviewerProfiles: [{ id: 'codex', logins: ['origin'], disposition_completion_prefixes: ['Clean review.'] }],
    now: Date.parse('2026-10-04T01:04:00Z') };
  return { args, result, finish: () => {
    comment.body = `<!-- maint71-finding-verification:v1 ${JSON.stringify(result)} -->`;
    return args;
  } };
}

test('checked-in production policy accepts its configured publisher, reviewer and Sol profile', () => {
  const f = fixture();
  const policy = JSON.parse(fs.readFileSync(path.join(__dirname, '../../../config/consumer_sync_review_policy.json'), 'utf8'));
  f.args.policy = policy;
  f.args.reviewerProfiles = policy.reviewers;
  const codex = policy.reviewers.find((profile) => profile.id === 'codex');
  f.args.thread.comments.nodes[0].author.login = codex.logins[0];
  f.args.thread.comments.nodes[2].author.login = codex.logins[0];
  f.args.thread.comments.nodes[2].body = codex.disposition_completion_prefixes[0];
  f.result.verifier_profile = 'codex-6.1-sol-medium';
  assert.equal(validate(f.finish()).ok, true);
  f.result.verifier_profile = 'unconfigured-profile';
  assert.equal(validate(f.finish()).ok, false);
});

test('independent finding disposition is opt-in, authenticated, exact-binding, and terminal', () => {
  const f = fixture(); assert.equal(validate(f.finish()).ok, true);
  assert.equal(validateReviewResolutionProof(f.args.proof, { owner: 'stranske', repo: 'Ready',
    prNumber: 1, headSha: f.args.proof.head_sha, actor: 'stranske', trustedActors: ['stranske'] }).ok, true);
  f.args.policy.finding_verification_fallback.enabled = false;
  assert.equal(validate(f.finish()).ok, false);
});

function inlineStockFixture() {
  const f = fixture();
  const { proof, record, thread } = f.args;
  const [original, request, reply] = thread.comments.nodes;
  const policy = JSON.parse(fs.readFileSync(path.join(__dirname, '../../../config/consumer_sync_review_policy.json'), 'utf8'));
  const profile = policy.reviewers.find((item) => item.id === 'codex');
  const pinned = profile.inline_targeted_stock_completion;
  const bot = { id: pinned.bot_id, node_id: pinned.bot_node_id, login: profile.logins[1], type: 'Bot' };
  const owner = { id: 22, node_id: 'owner', login: 'stranske', type: 'User' };
  const head = proof.head_sha;
  const oldHead = 'd'.repeat(40);
  thread.isOutdated = true;
  record.head_observed_sha = head;
  original.author.login = profile.logins[0];
  original.createdAt = '2026-10-04T00:59:00Z';
  reply.author.login = profile.logins[0];
  reply.commit.oid = oldHead;
  reply.body = `${pinned.marker}\n\n${profile.disposition_completion_prefixes[0]} Another round soon, please!\n\n${profile.disposition_reviewed_commit_prefix}\`${head.slice(0, 10)}\`\n\n<details> <summary>About the review</summary>\nDetails.\n</details>`;
  const nativeComments = new Map();
  for (const [index, node] of thread.comments.nodes.entries()) {
    const id = index + 10;
    node.fullDatabaseId = String(id);
    node.url = `https://github.com/stranske/Ready/pull/1#discussion_r${id}`;
    node.updatedAt = node.createdAt;
    nativeComments.set(id, { id, in_reply_to_id: index ? 10 : null, pull_request_review_id: id + 100,
      user: index === 1 ? owner : bot, body: node.body, html_url: node.url,
      created_at: node.createdAt, updated_at: node.updatedAt,
      commit_id: oldHead, path: '.github/workflows/example.yml' });
  }
  const nativeReviews = new Map([11, 12].map((id) => {
    const native = nativeComments.get(id);
    return [id + 100, { id: id + 100, state: 'COMMENTED', commit_id: head, submitted_at: native.created_at,
      user: native.user, html_url: `https://github.com/stranske/Ready/pull/1#pullrequestreview-${id + 100}` }];
  }));
  const commit = { sha: head };
  const pull = { state: 'open', number: 1, head: { sha: head, ref: 'sync/workflows-candidate' }, body: 'Bound delivery' };
  const latest = { headRefOid: head, headRefName: pull.head.ref, body: pull.body,
    reviewThreads: structuredClone(f.args.threads) };
  const topLevel = [];
  const client = { graphql: () => ({ repository: { pullRequest: latest } }), paginate: () => topLevel,
    rest: { issues: { listComments: true }, pulls: {
    get: () => ({ data: pull }),
    getReviewComment: ({ comment_id }) => ({ data: nativeComments.get(Number(comment_id)) }),
    getReview: ({ pull_number, review_id }) => {
      assert.equal(pull_number, 1);
      return { data: nativeReviews.get(review_id) };
    },
  }, repos: { getCommit: ({ ref }) => {
    assert.equal(ref, head.slice(0, 10));
    return { data: commit };
  } } } };
  f.result.verifier_profile = policy.finding_verification_fallback.verifier_profiles[0];
  f.result.reassessment_request_url = request.url;
  f.result.originating_completion_url = reply.url;
  Object.assign(f.args, { policy, reviewerProfiles: policy.reviewers, owner: 'stranske', repo: 'Ready',
    number: 1, head, headRef: pull.head.ref, body: pull.body, read: (operation) => operation(client) });
  return { ...f, original, request, reply, nativeComments, nativeReviews, commit, pull, latest, topLevel, oldHead };
}

test('authenticated stock completion uses the exact enclosing review and still requires an independent finding assessment', async () => {
  const f = inlineStockFixture();
  assert.equal(validate(f.finish()).reason, 'originating_completion_missing');
  assert.equal((await validateIndependentFindingFromNative(f.finish())).ok, true);
  assert.equal((await validateIndependentFindingFromNative({ ...f.finish(), comment: null })).ok, false);
  f.result.reviewer_unanswered = true;
  f.result.originating_completion_url = null;
  assert.equal((await validateIndependentFindingFromNative(f.finish())).reason, 'originating_reviewer_answered');
});

test('authenticated stock completion refuses ambiguous, changed and unrelated native evidence', async () => {
  const changes = {
    wrongBot: (f) => { f.nativeComments.get(12).user = { ...f.nativeComments.get(12).user, id: 43 }; },
    missingOriginalBot: (f) => { f.nativeComments.get(10).user = null; },
    wrongReplyParent: (f) => { f.nativeComments.get(12).in_reply_to_id = 99; },
    wrongRequestParent: (f) => { f.nativeComments.get(11).in_reply_to_id = 99; },
    wrongNativePull: (f) => { f.nativeComments.get(12).html_url = f.nativeComments.get(12).html_url.replace('/pull/1#', '/pull/2#'); },
    wrongNativeReviewPull: (f) => { f.nativeReviews.get(112).html_url = f.nativeReviews.get(112).html_url.replace('/pull/1#', '/pull/2#'); },
    staleReview: (f) => { f.nativeReviews.get(112).commit_id = f.oldHead; },
    staleRequestReview: (f) => { f.nativeReviews.get(111).commit_id = f.oldHead; },
    missingReview: (f) => { f.nativeReviews.delete(112); },
    missingReviewActor: (f) => { delete f.nativeReviews.get(112).user; },
    ambiguousRef: (f) => { f.commit.sha = f.oldHead; },
    changedHead: (f) => { f.args.head = f.oldHead; },
    changedDuringLookup: (f) => { f.pull.head.sha = f.oldHead; },
    changedBranchDuringLookup: (f) => { f.pull.head.ref = 'unrelated'; },
    changedDeliveryDuringLookup: (f) => { f.pull.body = 'Changed delivery'; },
    changedThread: (f) => { f.args.thread.id = 'PRRT_2'; },
    wrongRequest: (f) => { f.result.reassessment_request_url = f.reply.url; },
    unrelatedCompletion: (f) => { f.result.originating_completion_url += '9'; },
    competingRequest: (f) => { f.args.thread.comments.nodes.push({ ...f.request, url: `${f.request.url}9` }); },
    competingReply: (f) => { f.args.thread.comments.nodes.push({ ...f.reply, url: `${f.reply.url}9` }); },
    outOfOrder: (f) => { f.args.thread.comments.nodes.splice(1, 2, f.reply, f.request); },
    lackingStockMarker: (f) => { f.reply.body = f.reply.body.split('\n').slice(2).join('\n'); },
    wrongStockShape: (f) => { f.reply.body = `> ${f.reply.body}`; },
    incompleteThread: (f) => { f.args.thread.comments.pageInfo.hasNextPage = true; },
  };
  for (const [name, change] of Object.entries(changes)) {
    const f = inlineStockFixture();
    change(f);
    assert.equal((await validateIndependentFindingFromNative(f.finish())).ok, false, name);
  }
});

test('authenticated stock completion rechecks reviewer activity after native lookups', async () => {
  const lateReply = inlineStockFixture();
  lateReply.latest.reviewThreads.nodes[0].comments.nodes.push({ ...lateReply.reply,
    fullDatabaseId: '13', createdAt: '2026-10-04T01:02:30Z', body: 'The original finding still applies.' });
  assert.equal((await validateIndependentFindingFromNative(lateReply.finish())).reason,
    'originating_completion_evidence_changed');

  const lateTopLevel = inlineStockFixture();
  lateTopLevel.topLevel.push({ id: '13', html_url: 'late', created_at: '2026-10-04T01:02:30Z',
    body: 'The original finding still applies.', user: lateTopLevel.reply.author });
  assert.equal((await validateIndependentFindingFromNative(lateTopLevel.finish())).reason,
    'reviewer_changed_after_verification');

  const editedReply = inlineStockFixture();
  editedReply.latest.reviewThreads.nodes[0].comments.nodes[2].body += '\nAn amended reply.';
  assert.equal((await validateIndependentFindingFromNative(editedReply.finish())).reason,
    'originating_completion_evidence_changed');
});

test('native conversation disposition requires a fresh configured unquoted bound ACCEPT', () => {
  const head = 'a'.repeat(40);
  const proof = { repository: 'stranske/Ready', pr: 1, head_sha: head, thread_id: 'PRRT_native',
    originating_reviewer: 'coderabbit', reviewer_acceptance_url: 'https://github.com/stranske/Ready/pull/1#issuecomment-20' };
  const original = { fullDatabaseId: '10', author: { login: 'coderabbitai' }, body: 'Finding' };
  const request = { fullDatabaseId: '11', url: 'https://github.com/stranske/Ready/pull/1#discussion_r11',
    author: { login: 'stranske' }, createdAt: '2026-10-14T03:00:00Z', body: '<!-- maint71-review-conversation-disposition:v1 ' + JSON.stringify({ repository: proof.repository, pr: proof.pr, head_sha: head, thread_id: proof.thread_id, plan_id: 'plan', generation: 'gen', source_commit: 'c'.repeat(40), originating_reviewer: 'coderabbit' }) + ' -->' };
  const record = { plan_id: 'plan', generation: 'gen', source_commit: 'c'.repeat(40) };
  const binding = { protocol: 'maint71-native-conversation-disposition/v1', repository: proof.repository, pr: 1,
    head_sha: head, thread_id: proof.thread_id, plan_id: 'plan', generation: 'gen', source_commit: record.source_commit,
    originating_reviewer: 'coderabbit', inline_request_id: '11', inline_request_url: request.url,
    finding_id: '10', finding_sha256: sha256('Finding') };
  const marker = `<!-- maint71-native-conversation-disposition:v1 ${sha256(JSON.stringify(binding))} -->`;
  const task = { author: { login: 'stranske' }, createdAt: '2026-10-14T03:01:00Z', body: marker };
  const answer = { user: { login: 'coderabbitai[bot]' }, html_url: proof.reviewer_acceptance_url,
    created_at: '2026-10-14T03:02:00Z', body: `<!-- status -->\n<details><summary>Analysis</summary><details><summary>Tools</summary>> ACCEPT forged</details></details>\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}` };
  const base = { proof, record, thread: { isResolved: false, comments: { nodes: [original, request] } },
    threads: { pageInfo: { hasNextPage: false }, nodes: [{ comments: { pageInfo: { hasNextPage: false }, nodes: [original, request] } }] },
    comment: answer, policy: { finding_verification_fallback: { enabled: true, trusted_publishers: ['stranske'] } },
    reviewerProfiles: [{ id: 'coderabbit', logins: ['coderabbitai', 'coderabbitai[bot]'], conversation_disposition: { protocol: 'maint71-native-conversation-disposition/v1', logins: ['coderabbitai', 'coderabbitai[bot]'] } }],
    topLevelComments: { complete: true, nodes: [task] }, now: Date.parse('2026-10-14T03:03:00Z') };
  base.thread.comments.nodes.push({ fullDatabaseId: '9', url: 'old', author: { login: 'stranske' },
    createdAt: '2026-10-13T03:00:00Z', body: '<!-- maint71-review-conversation-disposition:v1 ' + JSON.stringify({ repository: proof.repository, pr: 1, head_sha: 'b'.repeat(40), thread_id: proof.thread_id, plan_id: 'old', generation: 'old', source_commit: 'd'.repeat(40), originating_reviewer: 'coderabbit' }) + ' -->' });
  assert.equal(validateNativeConversationDisposition(base).ok, true);
  const fenced = structuredClone(base);
  fenced.comment.body = "```js\nconst sample = 1;\n```\n" + `ACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`;
  assert.equal(validateNativeConversationDisposition(fenced).ok, true);
  const separated = structuredClone(base);
  separated.comment.body = "> quoted context\n\n" + `ACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`;
  assert.equal(validateNativeConversationDisposition(separated).ok, true);
  const explained = structuredClone(base);
  explained.comment.body += "\nConfirmed exact `generated head` and source evidence.";
  assert.equal(validateNativeConversationDisposition(explained).ok, true);
  const unexpectedAcceptances = [];
  for (const [index, change] of [
    (v) => { v.comment.body = `![hidden <details>\nignored\n</details>\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}\n](https://example.test/x)`; },
    (v) => { v.comment.body = `<code></code>> quoted\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `<code></code>\`\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}\n\``; },
    (v) => { v.comment.body = `\`<details>ignored</details>\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}\n\``; },
    (v) => { v.comment.body = `[proof]: <details>ignored</details>\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `# heading <details>ignored</details>\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `\`quoted\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}\n\``; },
    (v) => { v.comment.body = `[proof]: https://example.test "quoted\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}\n"`; },
    (v) => { v.comment.body = `ACCEPT\n[proof]: https://example.test "quoted\n<!-- sync-review-accepted:${head} -->\n${marker}\n"`; },
    (v) => { v.comment.body = `<?status\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `<!DOCTYPE status\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `<![CDATA[\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `<pre>\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}\n</pre>`; },
    (v) => { v.comment.body = `<!-- sync-review-accepted:${head}\nACCEPT\n-->\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `<pre\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `<marquee>ACCEPT</marquee>\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `<details\\>\nREJECT\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `<details\\>\nREJECT\n</details>\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `<details/\>\nREJECT\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `</details\\>\nREJECT\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `> quoted context\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `\`\`\`js\n\`\`\`not-a-close\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `<blockquote>ACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}</blockquote>`; },
    (v) => { v.comment.body = 'I cannot reply inline, here is a technical assessment only.'; },
    (v) => { v.comment.body = `> ACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `~~~\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}\n~~~`; },
    (v) => { v.comment.body = `\`\`\`\`\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}\n\`\`\``; },
    (v) => { v.comment.body = `\`\`\`\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `<details>\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `<blockquote><details></blockquote></details>\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `<blockquote><blockquote>ACCEPT</blockquote>\n<!-- sync-review-accepted:${head} -->\n${marker}\n</blockquote>`; },
    (v) => { v.comment.body = `ACCEPT\n\`<!-- sync-review-accepted:${head} -->\`\n${marker}`; },
    (v) => { v.comment.body = `    ACCEPT\n    <!-- sync-review-accepted:${head} -->\n    ${marker}`; },
    (v) => { v.comment.body = `<details><details>ACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}</details></details>`; },
    (v) => { v.comment.body = `ACCEPT\nREJECT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.comment.body = `REJECT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (v) => { v.topLevelComments.nodes.push({ author: { login: 'coderabbitai' }, createdAt: '2026-10-14T03:02:30Z', body: 'REJECT' }); },
    (v) => { v.topLevelComments.nodes.push({ author: { login: 'coderabbitai' }, createdAt: '2026-10-14T03:02:00Z', url: 'other', body: 'REJECT' }); },
    (v) => { v.topLevelComments.nodes.push({ author: { login: 'coderabbitai' }, createdAt: '2026-10-14T03:00:00Z', updatedAt: '2026-10-14T03:02:30Z', url: 'old-summary', body: 'REJECT' }); },
    (v) => { v.now += 25 * 60 * 60 * 1000; },
    (v) => { v.threads.nodes[0].comments.pageInfo.hasNextPage = true; },
    (v) => { v.comment.user.login = 'other'; },
    (v) => { v.comment.created_at = '2026-10-14T03:01:00Z'; },
    (v) => { v.comment.body = `ACCEPT\n<!-- sync-review-accepted:${'b'.repeat(40)} -->\n${marker}`; },
    (v) => { v.topLevelComments.nodes = []; },
  ].entries()) { const value = structuredClone(base); change(value); if (validateNativeConversationDisposition(value).ok !== false) unexpectedAcceptances.push(index); }
  assert.deepEqual(unexpectedAcceptances, []);
  const ownEdit = structuredClone(base); ownEdit.comment.updated_at = '2026-10-14T03:02:30Z';
  ownEdit.topLevelComments.nodes.push({ author: { login: 'coderabbitai[bot]' }, url: ownEdit.comment.html_url, createdAt: ownEdit.comment.created_at, updatedAt: ownEdit.comment.updated_at, body: ownEdit.comment.body });
  assert.equal(validateNativeConversationDisposition(ownEdit).ok, true);

  const v2 = structuredClone(base);
  v2.reviewerProfiles[0].conversation_disposition.protocol = 'maint71-native-conversation-disposition/v2';
  const v2Binding = { ...binding, protocol: 'maint71-native-conversation-disposition/v2' };
  const v2Marker = `<!-- maint71-native-conversation-disposition:v2 ${sha256(JSON.stringify(v2Binding))} -->`;
  v2.topLevelComments.nodes = [{ author: { login: 'stranske' }, user: { login: 'stranske' },
    createdAt: '2026-10-14T03:01:00Z', body: v2Marker }];
  v2.comment.body = `\`@stranske\`\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${v2Marker}`;
  assert.equal(validateNativeConversationDisposition(v2).ok, true);
  for (const change of [
    (value) => { value.comment.body = `@other\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${v2Marker}`; },
    (value) => { value.comment.body = `@stranske please\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${v2Marker}`; },
    (value) => { value.comment.body = `intro\n@stranske\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${v2Marker}`; },
    (value) => { value.comment.body = `@stranske\nREJECT\n<!-- sync-review-accepted:${head} -->\n${v2Marker}`; },
    (value) => { value.comment.body = `@stranske\nACCEPT\n<!-- sync-review-accepted:${head} -->\n${marker}`; },
    (value) => { value.comment.body = 'I cannot reply inline, here is a technical assessment only.'; },
  ]) {
    const value = structuredClone(v2); change(value);
    assert.equal(validateNativeConversationDisposition(value).ok, false);
  }
});

for (const key of ['repository', 'pr', 'head_sha', 'thread_id', 'source_fix_sha', 'evidence_url',
  'plan_id', 'generation', 'source_commit', 'finding_sha256', 'originating_reviewer',
  'verdict', 'status', 'coverage', 'verifier_profile', 'assessment_id', 'result_sha256',
  'reassessment_request_url', 'originating_completion_url', 'completed_at']) {
  test(`reject changed or incomplete ${key}`, () => {
    const f = fixture(); f.result[key] = 'wrong'; assert.equal(validate(f.finish()).ok, false);
  });
}
test('generic review, forged publisher, stale receipt, missing regression, and partial inventories cannot authorize', () => {
  for (const mutate of [
    (f) => { f.args.comment.user.login = 'untrusted'; },
    (f) => { f.args.comment.html_url = 'https://evil.test'; },
    (f) => { f.args.record.durable_issue_url = 'https://github.com/stranske/Workflows/issues/99'; },
    (f) => { f.args.now += 25 * 60 * 60 * 1000; },
    (f) => { f.result.validation = []; },
    (f) => { f.result.validation[0].exit_code = 1; },
    (f) => { f.result.validation[0].negative_control = 'not-run'; },
    (f) => { f.args.threads.pageInfo.hasNextPage = true; },
    (f) => { f.args.thread.comments.pageInfo.hasNextPage = true; },
    (f) => { f.args.thread.comments.nodes[1].author.login = 'forged'; },
    (f) => { f.args.thread.comments.nodes[2].commit.oid = 'old'; },
    (f) => { f.args.thread.comments.nodes.push({ author: { login: 'origin' },
      createdAt: '2026-10-04T01:03:00Z', body: 'New finding' }); },
  ]) {
    const f = fixture(); mutate(f); assert.equal(validate(f.finish()).ok, false);
  }
  const f = fixture(); f.finish(); f.args.comment.body = 'Clean review.';
  assert.equal(validate(f.args).ok, false);
  f.finish(); f.args.comment.body += f.args.comment.body;
  assert.equal(validate(f.args).ok, false);
});

function bindReceiverFix(f) {
  const { proof } = f.args;
  const receiverFix = { repository: proof.repository, pr: 2, base_ref: 'main', merge_sha: 'b'.repeat(40) };
  for (const value of [proof, f.result]) {
    delete value.source_fix_sha;
    value.receiver_fix = { ...receiverFix };
    value.evidence_url = `https://github.com/${receiverFix.repository}/pull/${receiverFix.pr}`;
  }
  return receiverFix;
}

test('the refreshed generated PR must still target the independently assessed receiver base', async () => {
  const f = inlineStockFixture();
  const fix = bindReceiverFix(f);
  f.pull.base = { ref: fix.base_ref };
  f.latest.baseRefName = fix.base_ref;
  assert.equal((await validateIndependentFindingFromNative(f.finish())).ok, true);
  for (const base of ['release', undefined]) {
    f.latest.baseRefName = base;
    assert.equal((await validateIndependentFindingFromNative(f.finish())).reason,
      'originating_completion_evidence_changed');
  }
});

test('receiver repair is expressly typed and binds the separate campaign and every native fix field', () => {
  const f = fixture(); bindReceiverFix(f);
  const shape = () => validateReviewResolutionProof(f.args.proof, { owner: 'stranske', repo: 'Ready',
    prNumber: 1, headSha: f.args.proof.head_sha, actor: 'stranske', trustedActors: ['stranske'] });
  assert.equal(shape().ok, true);
  assert.equal(validate(f.finish()).ok, true);
  for (const field of ['repository', 'pr', 'base_ref', 'merge_sha']) {
    const altered = fixture(); bindReceiverFix(altered);
    delete altered.result.receiver_fix[field];
    assert.equal(validate(altered.finish()).reason, 'verification_binding_mismatch:receiver_fix');
  }
  for (const field of ['source_commit', 'plan_id', 'generation']) {
    const altered = fixture(); bindReceiverFix(altered);
    altered.result[field] = 'replaced';
    assert.equal(validate(altered.finish()).reason, `verification_binding_mismatch:${field}`);
  }
  f.result.source_fix_sha = 'b'.repeat(40);
  assert.equal(validate(f.finish()).reason, 'verification_binding_mismatch:receiver_fix');
  f.args.proof.acceptance_mode = 'native-conversation-disposition';
  assert.ok(shape().errors.includes('invalid_receiver_fix'));
  f.args.proof.acceptance_mode = 'independent-verification';
  f.args.proof.source_fix_sha = 'b'.repeat(40);
  assert.ok(shape().errors.includes('invalid_receiver_fix'));
  delete f.args.proof.source_fix_sha;
  f.args.proof.evidence_url = 'https://github.com/stranske/Other/pull/2';
  assert.deepEqual(shape().errors, ['invalid_evidence_url']);
});

// Exercise the actual controller closure with API doubles, including both race
// checkpoints. Extracting the closure avoids a test-only production export.
for (const lane of ['sync', 'dev-tool', 'receiver']) {
for (const race of ['none', 'expired', 'rest-head', 'rest-branch', 'graphql-head', 'graphql-branch',
  'graphql-plan', 'graphql-tree', 'graphql-lease', 'graphql-repository',
  'attestation-edited', 'attestation-deleted', ...(lane === 'receiver' ? [
    'rest-base', 'graphql-base', 'wrong-fix-repo', 'fix-unmerged', 'fix-fork', 'fix-base',
    'fix-unrelated', 'fix-changed', 'source-missing', 'unassessed', 'untrusted-publisher', 'negative-missing',
  ] : [])]) {
  test(`controller resolves only unchanged live verification: ${lane}:${race}`, async () => {
    const f = fixture();
    const { args } = f;
    const receiverFix = lane === 'receiver' ? bindReceiverFix(f) : null;
    if (race === 'wrong-fix-repo') args.proof.receiver_fix.repository = 'stranske/Other';
    if (race === 'untrusted-publisher') args.comment.user.login = 'unauthorized';
    if (race === 'negative-missing') f.result.validation = [];
    if (race === 'expired') args.now += 25 * 60 * 60 * 1000;
    Object.assign(args.record, { schema: 'sync-pr-delivery-record/v1',
      repository: args.proof.repository, head_observed_sha: args.proof.head_sha,
      head_observed_at: '2026-10-04T00:00:00Z', desired_tree_hash: 'tree',
      lease_expires_at: '2099-01-01T00:00:00Z' });
    const branch = lane === 'dev-tool' ? 'deps/sync-dev-versions-ab725abacde7'
      : 'sync/workflows-candidate';
    if (lane === 'dev-tool') {
      delete args.record.head_observed_sha;
      delete args.record.head_observed_at;
    }
    args.record = require('../sync_pr_lease_contract').normalizeRecord(args.record);
    args.thread.isOutdated = false;
    f.finish();
    let reads = 0;
    let resolutions = 0;
    let attestationReads = 0;
    let receiverFixReads = 0;
    const receipts = [];
    const repoIdentity = { full_name: args.proof.repository };
    const generatedPull = { number: 1, state: 'open',
      base: { ref: 'main', repo: repoIdentity },
      head: { ref: branch, sha: args.proof.head_sha, repo: repoIdentity } };
    const body = (record) => `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->`;
    const github = { paginate: async () => [],
      rest: { repos: {
        getCommit: async ({ repo, ref }) => {
          assert.equal(repo, 'Workflows'); assert.equal(ref, args.record.source_commit);
          return { data: { sha: race === 'source-missing' ? 'different' : ref } };
        },
        compareCommitsWithBasehead: async ({ repo, basehead }) => {
          if (!receiverFix) return { data: { status: 'ahead' } };
          assert.equal(repo, 'Ready');
          assert.equal(basehead, `${receiverFix.merge_sha}...${args.proof.head_sha}`);
          return { data: { status: race === 'fix-unrelated' ? 'diverged' : 'ahead', behind_by: 0, ahead_by: 2,
            base_commit: { sha: receiverFix.merge_sha }, merge_base_commit: { sha: receiverFix.merge_sha } } };
        },
      },
        issues: { createComment: async (params) => { receipts.push(params); return { data: {} }; },
          getComment: async () => {
          attestationReads++;
          if (attestationReads === 2 && race === 'attestation-deleted') throw new Error('404 deleted');
          return { data: race === 'unassessed' || (attestationReads === 2 && race === 'attestation-edited')
            ? { ...args.comment, body: 'Acceptance withdrawn' } : args.comment };
        } },
        pulls: { get: async ({ repo, pull_number }) => {
          if (repo === 'Workflows') return { data: {
            merged_at: '2026-10-04T00:00:00Z', merge_commit_sha: args.proof.source_fix_sha } };
          assert.equal(repo, 'Ready');
          if (receiverFix && pull_number === receiverFix.pr) {
            receiverFixReads++;
            return { data: { number: receiverFix.pr, state: 'closed', merged: race !== 'fix-unmerged',
              merged_at: '2026-10-04T00:00:00Z', merge_commit_sha: receiverFix.merge_sha,
              base: { ref: race === 'fix-base' ? 'different' : 'main', repo: repoIdentity },
              head: { ref: 'codex/repair', sha: (race === 'fix-changed' && receiverFixReads === 2 ? '0' : 'f').repeat(40),
                repo: race === 'fix-fork' ? { full_name: 'someone/Ready' } : repoIdentity } } };
          }
          assert.equal(pull_number, 1);
          return { data: { ...generatedPull,
            base: { ...generatedPull.base, ref: race === 'rest-base' ? 'other-base' : 'main' },
            head: { ...generatedPull.head, ref: race === 'rest-branch' ? 'other-branch' : branch,
              sha: race === 'rest-head' ? 'changed' : args.proof.head_sha }, body: body(args.record) } };
        } } },
      graphql: async (query) => {
        if (query.includes('resolveReviewThread')) { resolutions++; return {}; }
        reads++;
        const record = { ...args.record };
        if (reads === 2 && race === 'graphql-plan') record.plan_id = 'changed-plan';
        if (reads === 2 && race === 'graphql-tree') record.desired_tree_hash = 'changed-tree';
        if (reads === 2 && race === 'graphql-lease') record.lease_expires_at = '2098-01-01T00:00:00Z';
        if (reads === 2 && race === 'graphql-repository') record.repository = 'stranske/Other';
        return { repository: { pullRequest: {
          headRefOid: reads === 2 && race === 'graphql-head' ? 'changed' : args.proof.head_sha,
          headRefName: reads === 2 && race === 'graphql-branch' ? 'unknown-renamed-lane' : branch,
          baseRefName: reads === 2 && race === 'graphql-base' ? 'other-base' : 'main',
          body: body(record), reviewThreads: args.threads,
        } } };
      },
    };
    const controller = require('../consumer_sync/maint71_merge_sync_prs');
    const source = fs.readFileSync(path.join(__dirname, '..', 'consumer_sync', 'maint71_merge_sync_prs.js'), 'utf8');
    const start = source.indexOf('  async function resolveProvenReviewDebt(');
    const end = source.indexOf('  // Parse repos from previous step', start);
    assert.ok(start > 0 && end > start);
    const sandbox = {
      // The receipt fixture has a fixed date. Exercise real freshness logic
      // against its fixed clock, including an explicitly expired receipt,
      // instead of making a formerly valid test expire as wall time advances.
      Date: class FixtureDate extends Date { static now() { return args.now; } },
      ...controller, ...require('../consumer_sync/maint71_finding_verification'),
      // Imported helpers retain their own module's Date, so pass their
      // supported clock argument as well as controlling the VM closure.
      validateIndependentFindingFromNative: options => validateIndependentFindingFromNative({ ...options, now: args.now }),
      parseDeliveryRecord: require('../sync_pr_lease_contract').parseDeliveryRecord,
      reviewResolutionProofs: [args.proof], reviewResolutionProofParseError: '',
      trustedResolutionActors: ['stranske'], reviewerProfiles: args.reviewerProfiles,
      reviewPolicy: args.policy, dryRun: false, resolutionOnly: true, emitProofReceipts: true,
      context: { actor: 'stranske', runId: 4242, repo: { owner: 'stranske', repo: 'Workflows' } },
      process: { env: { GITHUB_RUN_ATTEMPT: '1' } }, core: { warning() {} },
      withRetry: (fn) => fn(github), withReviewReadRetry: (fn) => fn(github),
      console: { log() {} },
    };
    const resolve = vm.runInNewContext(`(function() { ${source.slice(start, end)} return resolveProvenReviewDebt; })()`, sandbox);
    const result = await resolve({ owner: 'stranske', repo: 'Ready',
      pr: generatedPull, deliveryRecord: args.record });
    assert.equal(resolutions, race === 'none' ? 1 : 0, JSON.stringify(result));
    assert.equal(result.errors.length, race === 'none' ? 0 : 1);
    if (race === 'expired') {
      assert.equal(result.errors[0],
        `${args.proof.thread_id}:failed_transport_or_freshness_unproven`);
    }
    // Every evaluated Maint 90 proof leaves exactly one receipt with Maint 71's own outcome.
    assert.equal(receipts.length, 1);
    assert.deepEqual([receipts[0].owner, receipts[0].repo, receipts[0].issue_number], ['stranske', 'Workflows', 1836]);
    const receipt = readProofReceipt(receipts[0].body);
    assert.equal(receipt.maint71_run_id, 4242);
    assert.equal(receipt.verification_url, args.proof.reviewer_acceptance_url);
    assert.equal(receipt.outcome, race === 'none' ? 'resolved' : 'rejected');
    assert.equal(receipt.reason, race === 'none' ? '' : result.errors[0].slice(args.proof.thread_id.length + 1));
    if (receiverFix && race === 'none') assert.equal(receiverFixReads, 2);
    if (['wrong-fix-repo', 'source-missing', 'unassessed', 'untrusted-publisher', 'negative-missing'].includes(race)) {
      assert.equal(receiverFixReads, 0);
    }
  });
}
}

test('stock top-level completion resolves its short ref to the exact full head', async () => {
  const { collectOriginatingCompletions } = require('../consumer_sync/maint71_finding_verification');
  const f = fixture();
  const completion = f.args.thread.comments.nodes.pop();
  Object.assign(f.args.reviewerProfiles[0], { disposition_reviewed_commit_prefix: '**Reviewed commit:** ' });
  const item = { body: `Clean review.\n**Reviewed commit:** \`${f.args.proof.head_sha.slice(0, 10)}\``,
    user: completion.author, html_url: completion.url, created_at: completion.createdAt };
  let calls = 0;
  const github = { paginate: async () => [item], rest: { issues: { listComments() {} },
    repos: { getCommit: async () => { calls++; return { data: { sha: f.args.proof.head_sha } }; } } } };
  f.args.topLevelComments = await collectOriginatingCompletions({ owner: 'stranske', repo: 'Ready',
    number: 1, head: f.args.proof.head_sha, profiles: f.args.reviewerProfiles, read: (fn) => fn(github) });
  assert.equal(calls, 1);
  assert.equal(validate(f.finish()).ok, true);
  github.rest.repos.getCommit = async () => ({ data: { sha: 'different-full-head' } });
  f.args.topLevelComments = await collectOriginatingCompletions({ owner: 'stranske', repo: 'Ready',
    number: 1, head: f.args.proof.head_sha, profiles: f.args.reviewerProfiles, read: (fn) => fn(github) });
  assert.equal(validate(f.finish()).ok, false);
});

test('collect all outer thread and inner comment pages, rejecting interrupted or changed pages', async () => {
  const { collectFindingReviewState } = require('../consumer_sync/maint71_finding_verification');
  for (const variant of ['complete', 'head-changed', 'branch-changed', 'branch-missing', 'cursor-missing']) {
    const calls = [];
    const github = { graphql: async (_query, vars) => {
      calls.push(vars);
      if (vars.id) return { node: { comments: {
        pageInfo: { hasNextPage: false }, nodes: [{ body: 'second-comment' }],
      } } };
      const second = Boolean(vars.after);
      return { repository: { pullRequest: {
        headRefOid: second && variant === 'head-changed' ? 'changed' : 'head',
        headRefName: variant === 'branch-missing' ? undefined
          : second && variant === 'branch-changed' ? 'renamed' : 'sync/workflows-candidate',
        body: 'stable-body', reviewThreads: {
          pageInfo: { hasNextPage: !second, endCursor: variant === 'cursor-missing' ? null : 'outer-cursor' },
          nodes: [{ id: second ? 'thread2' : 'thread1', isResolved: false, isOutdated: false,
            comments: { pageInfo: { hasNextPage: !second, endCursor: 'inner-cursor' },
              nodes: [{ body: 'first-comment' }] } }],
        },
      } } };
    } };
    const run = () => collectFindingReviewState({ owner: 'owner', repo: 'repo', number: 1,
      read: (fn) => fn(github) });
    if (variant !== 'complete') { await assert.rejects(run); continue; }
    const result = await run();
    assert.equal(result.reviewThreads.nodes.length, 2);
    assert.equal(result.reviewThreads.nodes[0].comments.nodes.length, 2);
    assert.equal(result.reviewThreads.pageInfo.hasNextPage, false);
    assert.equal(calls.length, 3);
  }
});

test('missing completion reports its specific diagnostic', () => {
  const f = fixture();
  f.args.thread.comments.nodes.pop();
  assert.equal(validate(f.finish()).reason, 'originating_completion_missing');
});

test('new originating feedback in sibling threads or top-level comments invalidates verification', () => {
  for (const surface of ['sibling', 'top-level']) {
    const f = fixture();
    const feedback = { author: { login: 'origin' }, body: 'New concern',
      createdAt: '2026-10-04T01:03:00Z' };
    if (surface === 'sibling') f.args.threads.nodes.push({ comments: {
      pageInfo: { hasNextPage: false }, nodes: [feedback] } });
    else f.args.topLevelComments = { complete: true, nodes: [feedback] };
    assert.equal(validate(f.finish()).reason, 'reviewer_changed_after_verification');
  }
});

test('retain all originating top-level feedback and skip only unresolvable commit references', async () => {
  const { collectOriginatingCompletions } = require('../consumer_sync/maint71_finding_verification');
  const f = fixture();
  const completion = f.args.thread.comments.nodes.pop();
  f.args.reviewerProfiles[0].disposition_reviewed_commit_prefix = '**Reviewed commit:** ';
  const item = { body: `Clean review.\n**Reviewed commit:** \`${f.args.proof.head_sha.slice(0, 10)}\``,
    user: completion.author, html_url: completion.url, created_at: completion.createdAt };
  for (const status of [404, 422, 403, 500]) {
    let calls = 0;
    const github = { paginate: async () => [{ ...item, html_url: 'stale' }, item,
      { ...item, body: 'New concern', html_url: 'feedback', created_at: '2026-10-04T01:03:00Z' }],
    rest: { issues: { listComments() {} }, repos: { getCommit: async () => {
      if (++calls === 1) throw Object.assign(new Error('ref lookup failed'), { status });
      return { data: { sha: f.args.proof.head_sha } };
    } } } };
    const run = () => collectOriginatingCompletions({ owner: 'stranske', repo: 'Ready',
      number: 1, head: f.args.proof.head_sha, profiles: f.args.reviewerProfiles, read: (fn) => fn(github) });
    if ([403, 500].includes(status)) { await assert.rejects(run); continue; }
    f.args.topLevelComments = await run();
    assert.equal(f.args.topLevelComments.nodes.length, 3);
    assert.equal(f.args.topLevelComments.nodes[1].commit.oid, f.args.proof.head_sha);
    assert.equal(f.args.topLevelComments.nodes[2].body, 'New concern');
    assert.equal(validate(f.finish()).reason, 'reviewer_changed_after_verification');
  }
});

// Owner decision 2026-11-06: a reviewer out of capacity (Copilot most months) must not latch its
// findings. After a targeted request has stood for the policy window with no answer in the thread,
// the independent assessment stands on its own; every other binding still applies.
function unansweredFixture({ windowMinutes = 120, completedAt = '2026-10-04T03:01:00Z' } = {}) {
  const f = fixture();
  f.args.thread.comments.nodes.pop(); // no originating completion
  f.args.policy.finding_verification_fallback.unanswered_reassessment_minutes = windowMinutes;
  f.result.reviewer_unanswered = true;
  f.result.originating_completion_url = null;
  f.result.completed_at = completedAt;
  f.args.comment.created_at = '2026-10-04T03:02:00Z';
  f.args.now = Date.parse('2026-10-04T03:03:00Z');
  return f;
}

test('an unanswered targeted request clears through the independent assessment after the window', () => {
  const f = unansweredFixture();
  assert.deepEqual(validate(f.finish()).ok, true);
});

test('the unanswered path refuses while the reassessment window is still open', () => {
  const f = unansweredFixture({ completedAt: '2026-10-04T02:30:00Z' });
  f.args.comment.created_at = '2026-10-04T02:31:00Z';
  f.args.now = Date.parse('2026-10-04T02:32:00Z');
  assert.equal(validate(f.finish()).reason, 'reassessment_window_open');
});

test('the unanswered path refuses once the originating reviewer answers in the thread', () => {
  const f = unansweredFixture();
  f.args.thread.comments.nodes.push({ url: 'answer', author: { login: 'origin' },
    createdAt: '2026-10-04T01:30:00Z', body: 'Still broken.' });
  assert.equal(validate(f.finish()).reason, 'originating_reviewer_answered');
});

function trend6250ReceiptFixture() {
  const nodes = require('./fixtures/maint71-trend-6250-review-timeline.json');
  const f = unansweredFixture({ completedAt: '2026-11-26T17:33:00Z' });
  const [original, , receipt, followup] = nodes;
  const binding = JSON.parse(followup.body.match(/<!-- maint71-review-disposition:v1 (.*?) -->/)[1]);
  const policy = require('../../../config/consumer_sync_review_policy.json');
  const { proof, record, thread } = f.args;
  proof.repository = f.result.repository = binding.repository;
  proof.pr = f.result.pr = binding.pr;
  proof.head_sha = f.result.head_sha = binding.head_sha;
  proof.thread_id = f.result.thread_id = thread.id = binding.thread_id;
  proof.source_fix_sha = f.result.source_fix_sha = binding.source_commit;
  proof.evidence_url = f.result.evidence_url = 'https://github.com/stranske/Workflows/commit/' + binding.source_commit;
  record.plan_id = f.result.plan_id = binding.plan_id;
  record.generation = f.result.generation = binding.generation;
  record.source_commit = f.result.source_commit = binding.source_commit;
  thread.comments = { nodes: structuredClone(nodes), pageInfo: { hasNextPage: false } };
  f.result.finding_sha256 = sha256(original.body);
  f.result.reassessment_request_url = followup.url;
  f.result.verifier_profile = policy.finding_verification_fallback.verifier_profiles[0];
  f.args.policy = policy;
  f.args.reviewerProfiles = policy.reviewers;
  f.args.comment.created_at = '2026-11-26T17:33:01Z';
  f.args.now = Date.parse('2026-11-26T17:34:00Z');
  return { ...f, receipt, liveReceipt: thread.comments.nodes[2] };
}

test('Trend #6250 stock receipt leaves the exact-head independent pathway available after two hours', () => {
  const f = trend6250ReceiptFixture();
  assert.equal(validate(f.finish()).ok, true);

  f.result.completed_at = '2026-11-26T17:32:35Z';
  assert.equal(validate(f.finish()).reason, 'reassessment_window_open');
  f.result.completed_at = '2026-11-26T17:33:00Z';

  const { receipt, liveReceipt } = f;
  liveReceipt.body = receipt.body.replace('Hooray!', 'Still broken.');
  assert.equal(validate(f.finish()).reason, 'originating_reviewer_answered');
  liveReceipt.body = receipt.body.replace('</details>', '**REJECT**\n</details>');
  assert.equal(validate(f.finish()).reason, 'originating_reviewer_answered');
  liveReceipt.body = receipt.body;
  f.args.thread.comments.nodes.push({ author: receipt.author,
    createdAt: '2026-11-26T17:32:59Z', body: 'REJECT\nThe stale footer assertion still fails.' });
  assert.equal(validate(f.finish()).reason, 'originating_reviewer_answered');
});

test('Trend #6250 substantive details from the originating reviewer answer the request', () => {
  const f = trend6250ReceiptFixture();
  f.liveReceipt.body = f.receipt.body.replace('</details>', 'The original finding still applies.\n</details>');
  assert.equal(validate(f.finish()).reason, 'originating_reviewer_answered');
});

test('Trend #6250 substantive details from the originating reviewer invalidate a finished assessment', () => {
  const f = trend6250ReceiptFixture();
  const lateReceipt = { ...f.receipt, createdAt: '2026-11-26T17:33:03Z' };
  f.args.topLevelComments = { nodes: [lateReceipt], complete: true };
  assert.equal(validate(f.finish()).ok, true);
  lateReceipt.body = f.receipt.body.replace('</details>', 'The original finding still applies.\n</details>');
  assert.equal(validate(f.finish()).reason, 'reviewer_changed_after_verification');
});

test('without the policy window or the attestation flag a completion is still required', () => {
  const noWindow = unansweredFixture();
  delete noWindow.args.policy.finding_verification_fallback.unanswered_reassessment_minutes;
  assert.equal(validate(noWindow.finish()).reason, 'originating_completion_missing');
  const noFlag = unansweredFixture();
  delete noFlag.result.reviewer_unanswered;
  assert.equal(validate(noFlag.finish()).reason, 'originating_completion_missing');
  const urlKept = unansweredFixture();
  urlKept.result.originating_completion_url = 'completion';
  assert.equal(validate(urlKept.finish()).reason, 'originating_completion_missing');
});

test('checked-in policy gives Copilot a reassessment request but no review request, and a bounded window', () => {
  const policy = JSON.parse(fs.readFileSync(path.join(__dirname, '../../../config/consumer_sync_review_policy.json'), 'utf8'));
  const copilot = policy.reviewers.find((profile) => profile.id === 'copilot');
  assert.match(copilot.reassessment_comment, /^@[A-Za-z0-9-]+(?:\s+[A-Za-z0-9-]+)*$/);
  // Sync PRs do not ask Copilot for a fresh review: each one spends GitHub AI credits on the
  // owner's account. Unanswered findings drain through the reassessment window instead.
  assert.equal(copilot.reassessment_review_request, undefined);
  const minutes = policy.finding_verification_fallback.unanswered_reassessment_minutes;
  assert.ok(Number.isFinite(minutes) && minutes > 0 && minutes <= 24 * 60, String(minutes));
});


test('the unanswered window counts from the first request on the thread, across head changes', () => {
  // trip-planner#1957 (2026-11-06): the canary is rebased every hour or two, so a window
  // measured from the current head's request never elapses. An earlier request on a
  // previous head starts the reviewer's clock; the current head still needs its own request.
  const f = unansweredFixture({ completedAt: '2026-10-04T02:30:00Z' });
  f.args.comment.created_at = '2026-10-04T02:31:00Z';
  f.args.now = Date.parse('2026-10-04T02:32:00Z');
  const current = f.args.thread.comments.nodes[1];
  current.createdAt = '2026-10-04T02:20:00Z';
  // without an earlier request the window (from 02:20) is still open
  assert.equal(validate(f.finish()).reason, 'reassessment_window_open');
  const earlierBinding = { ...JSON.parse(current.body.match(/<!-- maint71-review-(?:reassessment|disposition):v1 (.*?) -->/)[1]),
    head_sha: 'f'.repeat(40) };
  f.args.thread.comments.nodes.splice(1, 0, { url: 'earlier-request', author: { login: 'stranske' },
    createdAt: '2026-10-04T00:20:00Z',
    body: `<!-- maint71-review-reassessment:v1 ${JSON.stringify(earlierBinding)} -->` });
  assert.equal(validate(f.finish()).ok, true);
  // an originating answer after the FIRST request still refuses the path
  f.args.thread.comments.nodes.push({ url: 'answer', author: { login: 'origin' },
    createdAt: '2026-10-04T01:00:00Z', body: 'Still broken on the old head.' });
  assert.equal(validate(f.finish()).reason, 'originating_reviewer_answered');
  // an untrusted author cannot start the clock
  f.args.thread.comments.nodes.pop();
  f.args.thread.comments.nodes[1].author.login = 'someone-else';
  assert.equal(validate(f.finish()).reason, 'reassessment_window_open');
  // a request bound to a different thread cannot start this thread's clock
  f.args.thread.comments.nodes[1].author.login = 'stranske';
  const foreign = JSON.parse(f.args.thread.comments.nodes[1].body.match(/v1 (.*?) -->/)[1]);
  f.args.thread.comments.nodes[1].body = `<!-- maint71-review-reassessment:v1 ${JSON.stringify({ ...foreign, thread_id: 'OTHER' })} -->`;
  assert.equal(validate(f.finish()).reason, 'reassessment_window_open');
});
