'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const deliveryPayload = require('../consumer_sync/consumer_delivery_digest');
test.beforeEach(t => t.mock.method(deliveryPayload, 'readDeliveryPayload', async (sha, repos) => ({
  digest: `sha256:${sha[0].repeat(64)}`,
  files: Object.fromEntries(repos.map(repo => [repo, { 'scripts/shared.js': { content: sha[0] } }])),
})));

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const legacyPolicyDir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-legacy-policy-'));
const legacyPolicyPath = path.join(legacyPolicyDir, 'policy.json');
const legacyPolicy = JSON.parse(fs.readFileSync(path.join(__dirname, '../../../config/consumer_sync_review_policy.json'), 'utf8'));
delete legacyPolicy.generated_delivery_review;
fs.writeFileSync(legacyPolicyPath, JSON.stringify(legacyPolicy));
const originalPolicyPath = process.env.CONSUMER_SYNC_REVIEW_POLICY_PATH;
process.env.CONSUMER_SYNC_REVIEW_POLICY_PATH = legacyPolicyPath;
test.after(() => {
  if (originalPolicyPath === undefined) delete process.env.CONSUMER_SYNC_REVIEW_POLICY_PATH;
  else process.env.CONSUMER_SYNC_REVIEW_POLICY_PATH = originalPolicyPath;
  fs.rmSync(legacyPolicyDir, { recursive: true, force: true });
});
const {
  devToolBaseRefreshResult, ensureExactHeadReviewRequest, hasCompleteReviewThreadEvidence,
  parseReviewReassessmentRequest, runReviewReassessment, run, acceptanceCommentLocation,
  canaryNeedsRefresh, refreshStableCanaries, STALE_CANARY_HOURS,
  CANARY_REFRESH_DEBOUNCE_MS, CANARY_SEALED_REFRESH_WAIT_MS, deferSealedCanaryRefresh, canaryRefreshDecision, canaryRefreshDiagnostics, readCanaryRefreshState, reportCanaryRefreshDiagnostics,
  dispatchCanaryRefresh, dispatchCanaryPromotion,
  isExpectedPresealGateFailure, legacyStatusAsCheck, requestSealedGate, CANCELLED_GATE_MAX_ATTEMPT,
  missingCanaryDrains,
} = require('../consumer_sync/maint71_merge_sync_prs');
const { classifySyncPrChecks } = require('../consumer_sync/sync_pr_merge_contract');
const { findingPacket, changeProof } = require('./helpers/sync_finding_disposition');
const { confirmExactHeadSyncFindingGate } = require('../consumer_sync/maint71_merge_sync_prs');
const { syncMergeFailureDisposition } = require('../consumer_sync/maint71_merge_sync_prs');
const { classifyGeneratedPr, evaluateSyncFindingDispositions, validateCanaryEvidence } = require('../consumer_sync/sync_pr_merge_contract');

function findingGateHarness(packet = findingPacket()) {
  const { binding } = packet;
  const record = { schema: 'sync-pr-delivery-record/v1', repository: binding.repository,
    source_commit: binding.source_commit, plan_id: binding.plan_id,
    generation: binding.delivery_generation, desired_tree_hash: 'tree-21',
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    predecessor_prs: [], successor_prs: [], lease_expires_at: '2099-01-01T00:00:00Z' };
  const body = `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->`;
  const pr = { number: binding.pr, body,
    head: { sha: binding.head_sha, ref: 'sync/workflows-fixture' } };
  const fresh = { headRefOid: binding.head_sha, body,
    reviewThreads: { pageInfo: { hasNextPage: false }, nodes: packet.reviewThreads } };
  const reads = [];
  const client = { paginate: async (method, params) => {
    reads.push(['comments', params]);
    assert.equal(method, client.rest.issues.listComments);
    return packet.comments;
  }, rest: { issues: {
    listComments: () => {}, get: async params => {
      reads.push(['handoff', params]); return { data: packet.handoffs[0] };
    },
  } }, graphql: async (_query, params) => {
    reads.push(['final-head-and-findings', params]);
    return { repository: { pullRequest: fresh } };
  } };
  return { packet, record, pr, fresh, reads, client,
    args: { owner: 'stranske', repo: 'Ready', pr, record,
      threads: packet.reviewThreads, read: fn => fn(client) } };
}

test('pre-seal, final sync finding gate and canary agree without resolving the original thread', async () => {
  for (const kind of ['shared-source', 'sync-caused', 'unrelated', 'unknown']) {
    const h = findingGateHarness(findingPacket(kind));
    const gate = await confirmExactHeadSyncFindingGate(h.args);
    const preSeal = classifyGeneratedPr({ pr: h.pr, activeReviewThreadCount: 1,
      reviewThreads: h.packet.reviewThreads, findingEvidence: gate.packet,
      checkState: { status: 'ready' }, now: new Date().toISOString() });
    assert.equal(gate.ok, kind === 'unrelated');
    assert.equal(preSeal.disposition, kind === 'unrelated' ? 'current' : 'review-blocked');
    const row = { repo: h.packet.binding.repository, pr: h.pr.number,
      head_sha: h.pr.head.sha, source_commit: h.record.source_commit,
      plan_id: h.record.plan_id, delivery_generation: h.record.generation,
      required_check_state: 'success', active_review_thread_count: 1,
      review_disposition: gate.packet };
    assert.equal(validateCanaryEvidence([row], [row.repo]).ok, gate.ok);
    assert.equal(h.packet.reviewThreads[0].isResolved, false);
    assert.equal(gate.evaluation.findings.length, 1);
    if (kind === 'unrelated') {
      assert.deepEqual(h.reads.map(item => item[0]), ['comments', 'handoff', 'final-head-and-findings']);
      assert.equal(classifyGeneratedPr({ pr: h.pr, activeReviewThreadCount: 1,
        reviewThreads: h.packet.reviewThreads, findingEvidence: gate.packet,
        checkState: { status: 'checks_failed' } }).disposition, 'repo-local-failure');
    }
  }
});

for (const scenario of ['untrusted author', 'expired classification']) {
  test(`review boundaries reject packet-supplied validation controls for ${scenario}`, async () => {
    const h = findingGateHarness();
    assert.equal((await confirmExactHeadSyncFindingGate(h.args)).ok, true);
    if (scenario === 'untrusted author') {
      h.packet.comments[0].user.login = 'attacker';
      h.packet.trustedActors = ['attacker'];
    } else {
      changeProof(h.packet, { expires_at: '2000-01-01T00:00:00Z' });
      h.packet.now = 0;
    }
    const preSeal = classifyGeneratedPr({ pr: h.pr, activeReviewThreadCount: 1,
      reviewThreads: h.packet.reviewThreads, findingEvidence: h.packet,
      checkState: { status: 'ready' } });
    const final = await confirmExactHeadSyncFindingGate(h.args);
    assert.equal(preSeal.disposition, 'review-blocked');
    assert.equal(final.ok, false);
    for (const key of ['blocked', 'raw_active_count', 'aggregates', 'unknown_thread_ids',
      'blocking_thread_ids', 'unrelated_handoffs']) {
      assert.deepEqual(preSeal.finding_disposition[key], final.evaluation[key], key);
    }
    const expectedError = scenario === 'untrusted author'
      ? 'untrusted_provenance' : 'classification_expired';
    assert.ok(preSeal.finding_disposition.findings[0].errors.includes(expectedError));
    assert.ok(final.evaluation.findings[0].errors.includes(expectedError));
    // Replay the same contaminated packet through canary validation too.
    const row = { repo: h.packet.binding.repository, pr: h.pr.number,
      head_sha: h.pr.head.sha, source_commit: h.record.source_commit,
      plan_id: h.record.plan_id, delivery_generation: h.record.generation,
      required_check_state: 'success', active_review_thread_count: 1,
      review_disposition: h.packet };
    assert.ok(validateCanaryEvidence([row], [row.repo]).errors
      .includes(`active_review_debt:${row.repo}`));
    assert.equal(final.evaluation.raw_active_count, 1);
    assert.deepEqual(final.evaluation.unknown_thread_ids, ['PRRT_finding']);
    assert.equal(h.packet.reviewThreads[0].isResolved, false);
  });
}

test('stale-head final sync finding gate rejects an unrelated record after pre-seal', async () => {
  const h = findingGateHarness();
  assert.equal((await confirmExactHeadSyncFindingGate(h.args)).ok, true);
  h.fresh.headRefOid = 'f'.repeat(40);
  const gate = await confirmExactHeadSyncFindingGate(h.args);
  assert.equal(gate.ok, false, 'current-head revalidation must precede final acceptance');
  assert.match(gate.packet.error, /finding_delivery_changed/);
});

for (const [field, replacement] of [
  ['repository', 'stranske/Other'],
  ['source_commit', 'c'.repeat(40)],
  ['plan_id', 'replacement-plan'],
  ['generation', 'replacement-generation'],
  ['delivery record', null],
]) {
  test(`final sync finding gate rejects ${field} changed during handoff verification`, async t => {
    const h = findingGateHarness();
    const initial = await confirmExactHeadSyncFindingGate(h.args);
    assert.equal(initial.ok, true, 'the original unrelated evidence is valid');
    assert.equal(classifyGeneratedPr({ pr: h.pr, activeReviewThreadCount: 1,
      reviewThreads: h.packet.reviewThreads, findingEvidence: initial.packet,
      checkState: { status: 'ready' } }).disposition, 'current');

    const getIssue = h.client.rest.issues.get;
    const changedDuringRead = t.mock.method(h.client.rest.issues, 'get', async params => {
      const response = await getIssue(params);
      h.fresh.body = replacement === null ? ''
        : require('../sync_pr_lease_contract').formatDeliveryRecord({
          ...h.record, [field]: replacement,
        });
      return response;
    });
    const final = await confirmExactHeadSyncFindingGate(h.args);
    assert.equal(h.fresh.headRefOid, h.pr.head.sha, 'the head SHA alone is unchanged');
    assert.equal(final.ok, false, 'a verified handoff cannot authorize another delivery');
    assert.equal(final.packet.evidenceComplete, false);
    assert.equal(final.packet.error, 'finding_delivery_changed_or_incomplete');
    assert.ok(final.evaluation.errors.includes('review_evidence_incomplete'));
    assert.equal(final.evaluation.raw_active_count, 1);
    assert.deepEqual(final.evaluation.findings.map(finding => finding.thread_id), ['PRRT_finding']);
    assert.equal(final.packet.reviewThreads[0].isResolved, false);

    const row = { repo: h.packet.binding.repository, pr: h.pr.number,
      head_sha: h.pr.head.sha, source_commit: h.record.source_commit,
      plan_id: h.record.plan_id, delivery_generation: h.record.generation,
      required_check_state: 'success', active_review_thread_count: 1,
      review_disposition: final.packet, evidence_source: 'open-candidate' };
    const promotion = require('../consumer_sync/maint71_merge_sync_prs').buildCanaryPromotionEvidence([row], [row.repo]);
    assert.equal(promotion.ok, false, 'an incomplete final snapshot also blocks promotion');
    assert.deepEqual(promotion.errors, [`active_review_debt:${row.repo}`]);
    assert.equal(promotion.evidence.results[0].active_review_thread_count, 1);
    assert.equal(validateCanaryEvidence(promotion.evidence.results, [row.repo]).ok, false);

    changedDuringRead.mock.restore();
    h.fresh.body = h.pr.body;
    assert.equal((await confirmExactHeadSyncFindingGate(h.args)).ok, true,
      'a later complete read of the original delivery restores relevance acceptance');
  });
}

for (const kind of ['shared-source', 'sync-caused', 'unknown']) {
  test(`mixed unrelated and ${kind} findings block every review boundary`, async () => {
    const packet = findingPacket();
    const other = findingPacket(kind);
    const thread = other.reviewThreads[0];
    thread.id = `PRRT_${kind}`;
    // The incompatibility remains blocking even in an unmanaged consumer path.
    thread.path = kind === 'shared-source' ? 'scripts/shared.js' : 'app/local.py';
    thread.comments.nodes[0].id = `PRRC_${kind}`;
    thread.comments.nodes[0].url = thread.comments.nodes[0].url.replace('_r1', '_r2');
    changeProof(other, { thread_id: thread.id, thread_fingerprint:
      require('../consumer_sync/sync_pr_merge_contract').syncFindingFingerprint(thread) });
    other.comments[0].id = 42;
    other.comments[0].html_url = other.comments[0].html_url.replace('-41', '-42');
    packet.reviewThreads.push(thread);
    packet.comments.push(other.comments[0]);
    packet.activeReviewThreadCount = 2;
    const h = findingGateHarness(packet);

    const final = await confirmExactHeadSyncFindingGate(h.args);
    assert.equal(final.ok, false, 'one local handoff cannot exempt another finding');
    const preSeal = classifyGeneratedPr({ pr: h.pr, activeReviewThreadCount: 2,
      reviewThreads: packet.reviewThreads, findingEvidence: final.packet,
      checkState: { status: 'ready' } });
    assert.equal(preSeal.disposition, 'review-blocked');
    assert.deepEqual(preSeal.finding_disposition, final.evaluation);
    assert.equal(final.evaluation.raw_active_count, 2);
    assert.deepEqual(final.evaluation.blocking_thread_ids, [thread.id]);
    assert.deepEqual(final.evaluation.nonblocking_thread_ids, ['PRRT_finding']);
    assert.deepEqual(final.evaluation.unknown_thread_ids, kind === 'unknown' ? [thread.id] : []);
    assert.deepEqual(final.evaluation.unrelated_handoffs, [{
      thread_id: 'PRRT_finding', owner: 'local-owner',
      url: 'https://github.com/stranske/Ready/issues/31',
    }]);

    const row = { repo: packet.binding.repository, pr: h.pr.number,
      head_sha: h.pr.head.sha, source_commit: h.record.source_commit,
      plan_id: h.record.plan_id, delivery_generation: h.record.generation,
      evidence_source: 'open-candidate',
      required_check_state: 'success', active_review_thread_count: 2,
      review_disposition: final.packet };
    const build = require('../consumer_sync/maint71_merge_sync_prs').buildCanaryPromotionEvidence;
    const canary = build([row], [row.repo]);
    assert.equal(canary.ok, false, 'promotion must preserve the mixed-finding hold');
    assert.deepEqual(canary.errors, [`active_review_debt:${row.repo}`]);
    const retained = canary.evidence.results[0];
    assert.equal(retained.active_review_thread_count, 2);
    assert.deepEqual(retained.review_disposition.reviewThreads.map(item => item.id),
      ['PRRT_finding', thread.id]);
    assert.deepEqual(retained.review_disposition.handoffs[0].assignees,
      [{ login: 'local-owner' }]);
    const compactEvaluation = evaluateSyncFindingDispositions({
      ...retained.review_disposition, activeReviewThreadCount: 2,
    });
    assert.deepEqual(compactEvaluation.errors, []);
    for (const key of ['blocking_thread_ids', 'unknown_thread_ids', 'unrelated_handoffs', 'aggregates']) {
      assert.deepEqual(compactEvaluation[key], final.evaluation[key], key);
    }
    assert.ok(validateCanaryEvidence([retained], [row.repo]).errors
      .includes(`active_review_debt:${row.repo}`));
    assert.ok(packet.reviewThreads.every(item => item.isResolved === false));
  });
}

test('a changed delivery head requires renewed unrelated evidence at every review boundary', async () => {
  const h = findingGateHarness();
  const initial = await confirmExactHeadSyncFindingGate(h.args);
  assert.equal(initial.ok, true);
  const preSeal = packet => classifyGeneratedPr({ pr: h.pr, activeReviewThreadCount: 1,
    reviewThreads: h.packet.reviewThreads, findingEvidence: packet,
    checkState: { status: 'ready' } });
  const canary = packet => validateCanaryEvidence([{
    repo: h.packet.binding.repository, pr: h.pr.number, head_sha: h.pr.head.sha,
    source_commit: h.record.source_commit, plan_id: h.record.plan_id,
    delivery_generation: h.record.generation, required_check_state: 'success',
    active_review_thread_count: 1, review_disposition: packet,
  }], [h.packet.binding.repository]);
  assert.equal(preSeal(initial.packet).disposition, 'current');
  assert.equal(canary(initial.packet).ok, true);

  h.pr.head.sha = h.fresh.headRefOid = 'f'.repeat(40);
  assert.equal(preSeal(initial.packet).disposition, 'review-blocked');
  assert.equal(canary(initial.packet).ok, false);
  const stale = await confirmExactHeadSyncFindingGate(h.args);
  assert.equal(stale.ok, false, 'a fresh head read cannot renew the old owner classification');
  assert.deepEqual(stale.evaluation.unknown_thread_ids, ['PRRT_finding']);
  assert.equal(stale.evaluation.raw_active_count, 1);

  changeProof(h.packet, { head_sha: h.pr.head.sha });
  const renewed = await confirmExactHeadSyncFindingGate(h.args);
  assert.equal(renewed.ok, true, 'the trusted owner must publish evidence for the new head');
  assert.equal(preSeal(renewed.packet).disposition, 'current');
  assert.equal(canary(renewed.packet).ok, true);
  assert.deepEqual(renewed.evaluation.unrelated_handoffs, [{
    thread_id: 'PRRT_finding', owner: 'local-owner',
    url: 'https://github.com/stranske/Ready/issues/31',
  }]);
  assert.equal(h.packet.reviewThreads[0].isResolved, false);
});

test('promotion packet bounds large authenticated discussions and handoff objects', async () => {
  const packet = findingPacket();
  packet.reviewThreads[0].comments.nodes[0].body = '長い evidence '.repeat(20000);
  packet.handoffs[0].body = 'A large existing issue body. '.repeat(20000);
  packet.handoffs[0].title = 'A long title '.repeat(10000);
  packet.handoffs[0].user = { login: 'local-owner', bio: 'irrelevant'.repeat(50000) };
  changeProof(packet, { thread_fingerprint:
    require('../consumer_sync/sync_pr_merge_contract').syncFindingFingerprint(packet.reviewThreads[0]) });
  const row = { repo: packet.binding.repository, pr: packet.binding.pr,
    head_sha: packet.binding.head_sha, source_commit: packet.binding.source_commit,
    plan_id: packet.binding.plan_id, delivery_generation: packet.binding.delivery_generation,
    evidence_source: 'open-candidate', required_check_state: 'success',
    active_review_thread_count: 1, review_disposition: packet };
  const build = require('../consumer_sync/maint71_merge_sync_prs').buildCanaryPromotionEvidence;
  const built = build([row], [row.repo]);
  assert.equal(built.ok, true, built.errors.join(','));
  assert.ok(Buffer.byteLength(JSON.stringify(built.evidence), 'utf8') < 4000);
  assert.equal(packet.reviewThreads[0].comments.nodes[0].body.length > 200000, true,
    'the source artifact retains complete text');
  assert.equal(built.evidence.results[0].review_disposition.handoffs[0].body, undefined);
  assert.equal(validateCanaryEvidence(built.evidence.results, [row.repo]).ok, true);
  changeProof(packet, { rationale: 'x'.repeat(20000) });
  const oversized = build([row], [row.repo]);
  assert.equal(oversized.ok, false, 'oversized owner records must block before dispatch');
  const notices = [];
  const held = await dispatchCanaryPromotion({
    report: { inputs: { auto_merge: true }, results: [] }, evidence: [row], expectedCanaries: [row.repo],
    withRetry: async () => { throw new Error('oversized packet reached network'); },
    context: {}, core: { notice: value => notices.push(value),
      summary: { addRaw: () => ({ write: async () => {} }) } },
  });
  assert.equal(held.status, 'held');
  assert.ok(notices.length);
});

test('promotion aggregate inputs are bounded before any API call', async () => {
  const row = { repo: 'stranske/Ready', plan_id: 'p'.repeat(70000),
    source_commit: 'a'.repeat(40), head_sha: 'b'.repeat(40), plan_scope: 'full',
    scope_base_sha: '', evidence_source: 'no-change-canary', required_check_state: 'success',
    active_review_thread_count: 0 };
  const result = await dispatchCanaryPromotion({
    report: { inputs: { sync_hash: 'candidate', auto_merge: true, dry_run: false },
      results: [{ owner: 'stranske', repo: 'Ready', branch: 'sync/workflows-candidate',
        status: 'evidence_recovered', plan_id: row.plan_id, source_commit: row.source_commit,
        head_sha: row.head_sha }] },
    evidence: [row], expectedCanaries: [row.repo],
    withRetry: async () => { throw new Error('oversized inputs reached API'); }, context: {},
    core: { notice: () => {}, summary: { addRaw: () => ({ write: async () => {} }) } },
  });
  assert.equal(result.status, 'held');
  assert.ok(result.errors.includes('promotion_inputs_too_large'));
});

test('promotion rejects a zero count that contradicts its active finding packet', () => {
  const { buildCanaryPromotionEvidence } = require('../consumer_sync/maint71_merge_sync_prs');
  const packet = findingPacket();
  const row = { repo: packet.binding.repository, pr: packet.binding.pr,
    head_sha: packet.binding.head_sha, source_commit: packet.binding.source_commit,
    plan_id: packet.binding.plan_id, delivery_generation: packet.binding.delivery_generation,
    evidence_source: 'open-candidate', required_check_state: 'success',
    active_review_thread_count: 0, review_disposition: packet };
  const built = buildCanaryPromotionEvidence([row], [row.repo]);
  assert.equal(built.ok, false);
  assert.ok(built.errors.includes(`active_review_debt:${row.repo}`));
  assert.equal(built.evidence.results[0].active_review_thread_count, 0);
  assert.equal(built.evidence.results[0].review_disposition.reviewThreads[0].id, 'PRRT_finding');
  assert.equal(packet.reviewThreads[0].isResolved, false);
  for (const evidence of [null, {}, { evidenceComplete: false, reviewThreads: [] }]) {
    const incomplete = buildCanaryPromotionEvidence([{ ...row, review_disposition: evidence }], [row.repo]);
    assert.equal(incomplete.ok, false, 'compaction must preserve invalid evidence for validation');
    assert.ok(incomplete.errors.includes(`active_review_debt:${row.repo}`));
  }
});

test('promotion holds active finding snapshots without explicit completeness', () => {
  const { buildCanaryPromotionEvidence } = require('../consumer_sync/maint71_merge_sync_prs');
  for (const completeness of [undefined, null, false, 0, 1, '', 'true', 'false']) {
    const packet = findingPacket();
    if (completeness === undefined) delete packet.evidenceComplete;
    else packet.evidenceComplete = completeness;
    const row = { repo: packet.binding.repository, pr: packet.binding.pr,
      head_sha: packet.binding.head_sha, source_commit: packet.binding.source_commit,
      plan_id: packet.binding.plan_id, delivery_generation: packet.binding.delivery_generation,
      evidence_source: 'open-candidate', required_check_state: 'success',
      active_review_thread_count: 1, review_disposition: packet };
    const built = buildCanaryPromotionEvidence([row], [row.repo]);
    assert.equal(built.ok, false, `evidenceComplete=${String(completeness)}`);
    assert.ok(built.errors.includes(`active_review_debt:${row.repo}`));
    assert.equal(built.evidence.results[0].active_review_thread_count, 1);
    assert.equal(packet.reviewThreads[0].isResolved, false);
  }
});

test('promotion rejects a finding snapshot replayed across deliveries with zero review debt', () => {
  const { buildCanaryPromotionEvidence } = require('../consumer_sync/maint71_merge_sync_prs');
  const packet = findingPacket();
  packet.activeReviewThreadCount = 0;
  packet.reviewThreads = [];
  packet.comments = [];
  packet.handoffs = [];
  const row = { repo: packet.binding.repository, pr: packet.binding.pr,
    head_sha: packet.binding.head_sha, source_commit: packet.binding.source_commit,
    plan_id: packet.binding.plan_id, delivery_generation: packet.binding.delivery_generation,
    evidence_source: 'open-candidate', required_check_state: 'success',
    active_review_thread_count: 0, review_disposition: packet };
  assert.equal(buildCanaryPromotionEvidence([row], [row.repo]).ok, true);
  for (const [key, value] of Object.entries({ repo: 'stranske/Template', pr: row.pr + 1,
    head_sha: 'd'.repeat(40), source_commit: 'e'.repeat(40), plan_id: 'other-plan',
    delivery_generation: 'other-generation' })) {
    const replayed = { ...row, [key]: value };
    const built = buildCanaryPromotionEvidence([replayed], [replayed.repo]);
    assert.equal(built.ok, false, `${key}: a complete empty packet still belongs to its delivery`);
    assert.ok(built.errors.includes(`active_review_debt:${replayed.repo}`));
    assert.deepEqual(built.evidence.results[0].review_disposition.binding, packet.binding);
    assert.equal(built.evidence.results[0].active_review_thread_count, 0);
    const { review_disposition, ...legacy } = replayed;
    assert.equal(buildCanaryPromotionEvidence([legacy], [legacy.repo]).ok, true,
      'legacy zero-debt rows have no attached snapshot to replay');
  }
});

test('repository conversation and required-check rejection remain independent of relevance', () => {
  const clear = { blocked: false, raw_active_count: 1 };
  const policy = syncMergeFailureDisposition(new Error('All conversations must be resolved'), clear);
  assert.equal(policy.status, 'merge_blocked_repository_policy');
  assert.equal(policy.next_command, 'obtain-repository-policy-thread-disposition');
  for (const message of ['Required check Gate failed', 'Missing approval', 'Security check failed',
    'Delivery integrity rejected', 'Branch protection rejected']) {
    assert.equal(syncMergeFailureDisposition(new Error(message), clear).status, 'merge_failed');
  }
});

test('final sync finding evidence rejects edited findings, lost handoffs and partial API reads', async () => {
  const cases = [
    h => { h.fresh.reviewThreads.pageInfo.hasNextPage = true; },
    h => { h.fresh.reviewThreads.nodes = structuredClone(h.packet.reviewThreads);
      h.fresh.reviewThreads.nodes[0].comments.nodes[0].body += ' New incompatibility.'; },
    h => { h.packet.handoffs[0].assignees = []; },
    h => { h.packet.handoffs[0] = undefined; },
    h => { h.packet.comments = undefined; },
    h => { changeProof(h.packet, { handoff_url: 'https://github.com/other/repo/issues/1' }); },
    h => { h.fresh.body = h.fresh.body.replace('generation-3', 'generation-4'); },
    h => { h.fresh.body = h.fresh.body.replace('b'.repeat(40), 'c'.repeat(40)); },
  ];
  for (const mutate of cases) {
    const h = findingGateHarness();
    mutate(h);
    assert.equal((await confirmExactHeadSyncFindingGate(h.args)).ok, false, String(mutate));
  }
});

for (const [scenario, expectedError, mutate] of [
  ['missing classification', 'classification_missing_or_stale', h => {
    h.packet.comments = [];
  }],
  ['conflicting classification', 'conflicting_dispositions', h => {
    const conflicting = findingPacket('shared-source').comments[0];
    conflicting.id = 42;
    conflicting.html_url = conflicting.html_url.replace('-41', '-42');
    h.packet.comments.push(conflicting);
  }],
  ['paginated conversation', 'finding_conversation_incomplete', h => {
    h.fresh.reviewThreads.nodes = structuredClone(h.packet.reviewThreads);
    h.fresh.reviewThreads.nodes[0].comments.pageInfo.hasNextPage = true;
  }],
  ['edited conversation', 'finding_changed', h => {
    h.fresh.reviewThreads.nodes = structuredClone(h.packet.reviewThreads);
    h.fresh.reviewThreads.nodes[0].comments.nodes[0].body += ' A shared caller is affected.';
  }],
]) {
  test(`${scenario} at the same head blocks every review boundary after unrelated acceptance`, async () => {
    const h = findingGateHarness();
    assert.equal((await confirmExactHeadSyncFindingGate(h.args)).ok, true);
    mutate(h);

    const final = await confirmExactHeadSyncFindingGate(h.args);
    assert.equal(final.packet.binding.head_sha, h.pr.head.sha, 'the delivery head did not change');
    assert.equal(final.ok, false, 'prior unrelated acceptance cannot replace fresh review evidence');
    assert.equal(final.evaluation.raw_active_count, 1);
    assert.deepEqual(final.evaluation.blocking_thread_ids, ['PRRT_finding']);
    assert.deepEqual(final.evaluation.unknown_thread_ids, ['PRRT_finding']);
    assert.deepEqual(final.evaluation.nonblocking_thread_ids, []);
    assert.deepEqual(final.evaluation.unrelated_handoffs, []);
    assert.deepEqual(final.evaluation.findings[0].errors, [expectedError]);

    const preSeal = classifyGeneratedPr({ pr: h.pr, activeReviewThreadCount: 1,
      reviewThreads: final.packet.reviewThreads, findingEvidence: final.packet,
      checkState: { status: 'ready' } });
    assert.equal(preSeal.disposition, 'review-blocked');
    assert.deepEqual(preSeal.finding_disposition, final.evaluation);

    const row = { repo: h.packet.binding.repository, pr: h.pr.number,
      head_sha: h.pr.head.sha, source_commit: h.record.source_commit,
      plan_id: h.record.plan_id, delivery_generation: h.record.generation,
      evidence_source: 'open-candidate', required_check_state: 'success',
      active_review_thread_count: 1, review_disposition: final.packet };
    assert.deepEqual(validateCanaryEvidence([row], [row.repo]).errors,
      [`active_review_debt:${row.repo}`]);
    const built = require('../consumer_sync/maint71_merge_sync_prs').buildCanaryPromotionEvidence([row], [row.repo]);
    assert.equal(built.ok, false);
    assert.deepEqual(built.errors, [`active_review_debt:${row.repo}`]);
    const retained = built.evidence.results[0];
    assert.equal(retained.active_review_thread_count, 1);
    assert.equal(retained.review_disposition.reviewThreads[0].isResolved, false);
    assert.equal(retained.review_disposition.comments.length, final.packet.comments.length,
      'compaction must retain conflicting or absent classification evidence');
    const compact = evaluateSyncFindingDispositions({ ...retained.review_disposition,
      activeReviewThreadCount: retained.active_review_thread_count });
    for (const key of ['blocked', 'errors', 'raw_active_count', 'aggregates',
      'disposition_thread_ids', 'blocking_thread_ids', 'unknown_thread_ids', 'unrelated_handoffs']) {
      assert.deepEqual(compact[key], final.evaluation[key], key);
    }
    assert.deepEqual(compact.findings[0].errors, [expectedError]);
    assert.equal(compact.findings[0].thread_id, 'PRRT_finding');
    assert.deepEqual(validateCanaryEvidence([retained], [row.repo]).errors,
      [`active_review_debt:${row.repo}`]);
    assert.equal(h.packet.reviewThreads[0].isResolved, false);
  });
}

for (const [status, reason] of [[404, 'deleted'], [403, 'inaccessible'], [503, 'unavailable']]) {
  test(`${reason} local handoff blocks pre-seal, final merge and canary without hiding the finding`, async () => {
    const h = findingGateHarness();
    const valid = await confirmExactHeadSyncFindingGate(h.args);
    assert.equal(valid.ok, true, 'the assigned local issue initially permits unrelated debt');
    const read = h.args.read;
    h.args.read = fn => read(client => fn({ ...client, rest: { ...client.rest,
      issues: { ...client.rest.issues, get: async params => {
        assert.deepEqual(params, { owner: 'stranske', repo: 'Ready', issue_number: 31 });
        throw Object.assign(new Error(`handoff ${reason}`), { status });
      } },
    } }));

    const final = await confirmExactHeadSyncFindingGate(h.args);
    assert.equal(final.ok, false, 'a previously valid handoff cannot survive a failed fresh read');
    assert.equal(final.packet.evidenceComplete, false);
    assert.equal(final.packet.error, `handoff ${reason}`);
    assert.deepEqual(final.evaluation.errors, ['review_evidence_incomplete']);
    assert.equal(final.evaluation.raw_active_count, 1);
    assert.deepEqual(final.evaluation.blocking_thread_ids, ['PRRT_finding']);
    assert.deepEqual(final.evaluation.unknown_thread_ids, ['PRRT_finding']);
    assert.deepEqual(final.evaluation.nonblocking_thread_ids, []);
    assert.deepEqual(final.evaluation.unrelated_handoffs, []);
    assert.deepEqual(final.evaluation.findings[0].errors, ['durable_local_handoff_unverified']);

    const preSeal = classifyGeneratedPr({ pr: h.pr, activeReviewThreadCount: 1,
      reviewThreads: h.packet.reviewThreads, findingEvidence: final.packet,
      checkState: { status: 'ready' } });
    assert.equal(preSeal.disposition, 'review-blocked');
    assert.deepEqual(preSeal.finding_disposition, final.evaluation);
    const row = { repo: h.packet.binding.repository, pr: h.pr.number,
      head_sha: h.pr.head.sha, source_commit: h.record.source_commit,
      plan_id: h.record.plan_id, delivery_generation: h.record.generation,
      evidence_source: 'open-candidate', required_check_state: 'success',
      active_review_thread_count: 1, review_disposition: final.packet };
    const built = require('../consumer_sync/maint71_merge_sync_prs').buildCanaryPromotionEvidence([row], [row.repo]);
    assert.equal(built.ok, false);
    assert.deepEqual(built.errors, [`active_review_debt:${row.repo}`]);
    const retained = built.evidence.results[0];
    assert.equal(retained.active_review_thread_count, 1);
    assert.equal(retained.review_disposition.evidenceComplete, false);
    assert.deepEqual(retained.review_disposition.reviewThreads.map(thread => thread.id), ['PRRT_finding']);
    assert.deepEqual(retained.review_disposition.handoffs, []);
    assert.equal(validateCanaryEvidence([retained], [row.repo]).ok, false);
    assert.equal(h.packet.reviewThreads[0].isResolved, false);
  });
}

const refreshNow = Date.parse('2026-10-17T12:00:00Z');

function sealedGateHarness(t) {
  const pr = { number: 4104, head: { ref: 'sync/workflows-candidate', sha: 'd'.repeat(40) } };
  const sealedAt = '2026-10-17T11:00:00Z';
  const run = { id: 4105, head_branch: pr.head.ref, head_sha: pr.head.sha,
    event: 'pull_request', status: 'completed', conclusion: 'failure',
    run_attempt: 1, created_at: sealedAt, run_started_at: sealedAt };
  const reads = [], reruns = [], dispatches = [], logs = [];
  const state = { runs: [run] };
  const jobs = run => [{ id: 1, name: 'resolve Gate PR context', head_sha: run.head_sha,
    run_attempt: run.run_attempt || 1, status: 'completed', conclusion: 'success',
    started_at: run.run_started_at || run.created_at, completed_at: run.run_started_at || run.created_at }];
  t.mock.timers.enable({ apis: ['Date'], now: refreshNow });
  t.mock.method(console, 'log', (...args) => logs.push(args.join(' ')));
  const withRetry = async callback => callback({ paginate: async () => state.jobs || jobs(state.runs.find(r => r.head_sha === pr.head.sha)), rest: { actions: {
    listWorkflowRuns: async params => {
      reads.push(params);
      if (state.lookupError) throw Object.assign(new Error('history denied'), { status: 403 });
      return { data: { workflow_runs: params.event === 'pull_request' ? state.runs
        : state.dispatchRuns || (dispatches.length ? [{ ...run, event: 'workflow_dispatch', status: 'queued', created_at: new Date().toISOString() }] : []) } };
    },
    listJobsForWorkflowRun() {},
    reRunWorkflow: async params => {
      reruns.push(params);
      if (state.rerunError) throw Object.assign(new Error(state.rerunReason || 'rerun denied'), { status: state.rerunError });
      return { status: 201 };
    },
    createWorkflowDispatch: async params => {
      dispatches.push(params);
      if (state.dispatchError) throw Object.assign(new Error('dispatch denied'), { status: state.dispatchError });
      return { status: 204 };
    },
  } } });
  return { args: { owner: 'stranske', repo: 'Ready', pr, sealedAt, withRetry },
    state, run, reads, reruns, dispatches, logs };
}

for (const branch of ['sync/workflows-candidate', 'sync/workflows-delivery']) {
  test(`sealed ${branch} reruns latest exact-head PR Gate once, including equality`, async t => {
    const api = sealedGateHarness(t);
    api.args.pr.head.ref = branch;
    api.state.runs = [{ ...api.run, id: 9999, head_sha: 'e'.repeat(40) },
      { ...api.run, id: 9998, event: 'workflow_dispatch' }, { ...api.run, id: 4000 }, api.run];
    assert.deepEqual(await requestSealedGate(api.args), { mode: 'rerun', status: 201, run_id: 4105 });
    assert.deepEqual(api.reruns, [{ owner: 'stranske', repo: 'Ready', run_id: 4105 }]);
    assert.ok(api.logs.includes('seal: stranske/Ready#4104 gate rerun run=4105'));
    for (const status of ['queued', 'in_progress', 'completed']) {
      api.state.runs = [{ ...api.run, run_attempt: 2, status, run_started_at: '2026-10-17T11:00:01Z',
        conclusion: status === 'completed' ? 'success' : null }];
      assert.deepEqual(await requestSealedGate(api.args), { mode: 'existing', run_id: 4105 });
    }
    assert.equal(api.reruns.length, 1);
    assert.equal(api.dispatches.length, 0);
  });
}

for (const status of [403, 404]) {
  test(`rerun HTTP ${status} is printed and never dispatches`, async t => {
    const api = sealedGateHarness(t);
    api.state.rerunError = status;
    assert.deepEqual(await requestSealedGate(api.args), { mode: 'failed', status, reason: 'rerun denied' });
    assert.ok(api.logs.includes(`seal: stranske/Ready#4104 gate request failed: ${status} rerun denied`));
    assert.equal(api.dispatches.length, 0);
  });
}

for (const status of [403, 422]) {
  test(`refused rerun HTTP ${status} dispatches once, records its run and keeps the merge blocker`, async t => {
    const api = sealedGateHarness(t);
    api.state.rerunError = status;
    api.state.rerunReason = 'This workflow run cannot be retried';
    const refusal = { blocked: 'rerun-refused', rerun_status: status,
      rerun_reason: api.state.rerunReason };
    assert.deepEqual(await requestSealedGate(api.args), {
      mode: 'dispatch', status: 204, run_id: 4105, ...refusal,
    });
    assert.deepEqual(api.dispatches, [{ owner: 'stranske', repo: 'Ready',
      workflow_id: 'pr-00-gate.yml', ref: api.args.pr.head.ref, inputs: { pr_number: '4104' } }]);
    assert.ok(api.logs.includes('seal: stranske/Ready#4104 gate rerun refused; dispatched run=4105'));
    assert.ok(api.logs.includes('seal: stranske/Ready#4104 blocked(rerun-refused)'));
    assert.deepEqual(await requestSealedGate(api.args), { mode: 'existing', run_id: 4105, ...refusal });
    assert.equal(api.dispatches.length, 1, 'a queued fallback on this sealed head prevents duplicate dispatch');
  });
}

test('fallback dispatch failure retains rerun refusal and prints both failures', async t => {
  const api = sealedGateHarness(t);
  api.state.rerunError = 422;
  api.state.dispatchError = 404;
  const result = await requestSealedGate(api.args);
  assert.equal(result.mode, 'failed');
  assert.equal(result.status, 404);
  assert.equal(result.rerun_status, 422);
  assert.equal(result.blocked, 'rerun-refused');
  assert.ok(api.logs.includes('seal: stranske/Ready#4104 blocked(rerun-refused)'));
  assert.ok(api.logs.includes('seal: stranske/Ready#4104 gate request failed: 404 dispatch denied'));
});

test('a Gate that ended in startup_failure asks for a base refresh', async t => {
  // Real Pension-Data#1171 run 51906120512: attempt 50 ended startup_failure,
  // leaving no resolver job, so freshness was "unproven" on every later pass.
  const { PASSING_GATE_MAX_ATTEMPT, GATE_BASE_REFRESH_STATUS } = require('../consumer_sync/maint71_merge_sync_prs');
  const api = sealedGateHarness(t);
  api.state.runs = [{ ...api.run, id: 51906120512, run_attempt: 50, conclusion: 'startup_failure',
    run_started_at: '2026-10-17T10:00:00Z' }];
  api.state.jobs = [];
  const result = await requestSealedGate(api.args);
  assert.equal(GATE_BASE_REFRESH_STATUS, 'base_refresh_required');
  assert.equal(result.mode, 'failed');
  assert.equal(result.status, GATE_BASE_REFRESH_STATUS);
  assert.notEqual(result.status, 'unknown');
  assert.equal(result.run_id, 51906120512);
  assert.equal(result.attempt, 50);
  assert.equal(result.max_attempt, PASSING_GATE_MAX_ATTEMPT);
  assert.equal(result.drainable, 0);
  assert.equal(api.reruns.length, 0, 'a startup_failure is never re-run on the same head');
  assert.equal(api.dispatches.length, 0);
  assert.ok(api.logs.includes(`seal: stranske/Ready#4104 gate run=51906120512 conclusion=startup_failure `
    + `attempt=50/${PASSING_GATE_MAX_ATTEMPT} drainable=0`));
  // An early startup_failure also has no resolver; it asks for the refresh too.
  api.state.runs = [{ ...api.run, run_attempt: 1, conclusion: 'startup_failure' }];
  assert.equal((await requestSealedGate(api.args)).status, GATE_BASE_REFRESH_STATUS);
  assert.equal(api.reruns.length, 0);
});

test('a passing Gate re-run on one head is bounded and the bound asks for a base refresh', async t => {
  const { PASSING_GATE_MAX_ATTEMPT, CANCELLED_GATE_MAX_ATTEMPT: cancelledBound, GATE_BASE_REFRESH_STATUS }
    = require('../consumer_sync/maint71_merge_sync_prs');
  assert.ok(PASSING_GATE_MAX_ATTEMPT > cancelledBound && PASSING_GATE_MAX_ATTEMPT < 50);
  const api = sealedGateHarness(t);
  // A pre-seal success below the bound is re-run once to evaluate the new seal.
  api.state.runs = [{ ...api.run, conclusion: 'success', run_attempt: PASSING_GATE_MAX_ATTEMPT - 1,
    run_started_at: '2026-10-17T10:00:00Z' }];
  api.state.jobs = [{ id: 1, name: 'resolve Gate PR context', head_sha: api.run.head_sha,
    run_attempt: PASSING_GATE_MAX_ATTEMPT - 1, status: 'completed', conclusion: 'success',
    started_at: '2026-10-17T10:00:00Z', completed_at: '2026-10-17T10:00:00Z' }];
  assert.equal((await requestSealedGate(api.args)).mode, 'rerun');
  assert.ok(api.logs.includes(`seal: stranske/Ready#4104 gate run=4105 conclusion=success `
    + `attempt=${PASSING_GATE_MAX_ATTEMPT - 1}/${PASSING_GATE_MAX_ATTEMPT} drainable=1`));
  // At the bound, no rerun: the refresh's new head resets the count.
  api.state.runs[0].run_attempt = PASSING_GATE_MAX_ATTEMPT;
  api.state.jobs[0].run_attempt = PASSING_GATE_MAX_ATTEMPT;
  const result = await requestSealedGate(api.args);
  assert.equal(result.status, GATE_BASE_REFRESH_STATUS);
  assert.equal(result.drainable, 0);
  assert.equal(api.reruns.length, 1);
  assert.ok(api.logs.includes(`seal: stranske/Ready#4104 gate run=4105 conclusion=success `
    + `attempt=${PASSING_GATE_MAX_ATTEMPT}/${PASSING_GATE_MAX_ATTEMPT} drainable=0`));
  // A Gate that already evaluated the current seal is accepted, never refreshed.
  api.state.runs[0].run_started_at = '2026-10-17T11:00:01Z';
  api.state.jobs[0].started_at = '2026-10-17T11:00:01Z';
  api.state.jobs[0].completed_at = '2026-10-17T11:00:01Z';
  assert.deepEqual(await requestSealedGate(api.args), { mode: 'existing', run_id: 4105 });
});

test('base_refresh_required status dispatches forced restage once with context', async t => {
  const { PASSING_GATE_MAX_ATTEMPT, GATE_BASE_REFRESH_STATUS } = require('../consumer_sync/maint71_merge_sync_prs');
  const api = sealedGateHarness(t);
  api.args.context = { repo: { owner: 'stranske', repo: 'Workflows' },
    payload: { repository: { default_branch: 'main' } } };
  const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
  let body = formatDeliveryRecord({ source_commit: 'a'.repeat(40), plan_id: 'sha256:plan',
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/4117', generation: 'gen',
    repository: 'stranske/Ready', desired_tree_hash: 'tree', lease_expires_at: '2026-10-20T00:00:00Z' });
  const forced = [], writes = [], comments = [];
  const baseRetry = api.args.withRetry;
  api.args.withRetry = (callback, config) => baseRetry(client => {
    const actions = client.rest.actions;
    const list = actions.listWorkflowRuns;
    const dispatch = actions.createWorkflowDispatch;
    actions.getWorkflowRun = async () => ({ data: { status: 'in_progress' } });
    actions.listWorkflowRuns = params => params.workflow_id === 'maint-68-sync-consumer-repos.yml'
      ? { data: { workflow_runs: [{ id: 5001, event: 'workflow_dispatch', head_branch: 'main',
        created_at: new Date().toISOString(), display_title: 'Maint 68 canary source=abc candidates=stranske/Ready dry=false' }] } }
      : list(params);
    actions.createWorkflowDispatch = params => {
      if (params.workflow_id !== 'maint-68-sync-consumer-repos.yml') return dispatch(params);
      forced.push(params);
      return { status: 204 };
    };
    client.rest.pulls = {
      get: async () => ({ data: { state: 'open', head: { sha: api.args.pr.head.sha }, body } }),
    };
    client.rest.users = { getAuthenticated: async () => ({ data: { login: 'stranske' } }) };
    client.rest.issues = {
      listComments: async () => ({ data: comments }),
      createComment: async params => { comments.push({ body: params.body, user: { login: 'stranske' } }); writes.push(params); return { data: {} }; },
    };
    client.rest.repos = { getCommit: async () => ({ data: { commit: {
      verification: { verified: true, reason: 'valid' },
      message: `Plan scope: source-delta\nScope base SHA: ${'b'.repeat(40)}\n`,
    } } }) };
    return callback(client);
  });
  api.state.runs = [{ ...api.run, conclusion: 'success', run_attempt: PASSING_GATE_MAX_ATTEMPT,
    run_started_at: '2026-10-17T10:00:00Z' }];
  api.state.jobs = [{ id: 1, name: 'resolve Gate PR context', head_sha: api.run.head_sha,
    run_attempt: PASSING_GATE_MAX_ATTEMPT, status: 'completed', conclusion: 'success',
    started_at: '2026-10-17T10:00:00Z', completed_at: '2026-10-17T10:00:00Z' }];
  const result = await requestSealedGate(api.args);
  assert.equal(result.status, GATE_BASE_REFRESH_STATUS);
  assert.deepEqual(result.forced_restage, { state: 'requested', run_id: 5001, head_sha: 'd'.repeat(40) });
  assert.equal(forced.length, 1);
  assert.equal(forced[0].inputs.force, 'true');
  assert.equal(forced[0].inputs.repos, 'stranske/Ready');
  assert.equal(forced[0].inputs.phase, 'canary');
  assert.equal(forced[0].inputs.scope_head_sha, 'a'.repeat(40));
  assert.equal(forced[0].inputs.scope_base_sha, 'b'.repeat(40));
  assert.ok(api.logs.includes(`seal: stranske/Ready#4104 gate run=4105 conclusion=success attempt=${PASSING_GATE_MAX_ATTEMPT}/${PASSING_GATE_MAX_ATTEMPT} drainable=0`));
  assert.ok(api.logs.includes('seal: stranske/Ready#4104 rerun refused; forced restage requested run=5001'));
  assert.equal((await requestSealedGate(api.args)).forced_restage.state, 'already-requested');
  assert.equal(forced.length, 1);
});

test('missing PR Gate uses dispatch fallback; unreadable history fails closed', async t => {
  const api = sealedGateHarness(t);
  api.state.lookupError = true;
  assert.equal((await requestSealedGate(api.args)).mode, 'failed');
  assert.equal(api.dispatches.length, 0);
  api.state.lookupError = false;
  api.state.runs = [];
  assert.deepEqual(await requestSealedGate(api.args), { mode: 'dispatch', status: 204, run_id: 4105 });
  assert.ok(api.logs.includes('seal: stranske/Ready#4104 gate dispatch fallback'));
  assert.deepEqual(await requestSealedGate(api.args), { mode: 'existing', run_id: 4105 });
  assert.equal(api.dispatches.length, 1);
});

for (const sealed of [false, true]) {
  test(`missing declared Python contexts drain a successful skipped Gate (sealed=${sealed})`, async t => {
    // Real Orchestrator1289: ordinary Gate42588005969 succeeded with its Python
    // parent skipped; exact-head dispatch42589659513 supplied all twelve contexts.
    const api = sealedGateHarness(t);
    api.args.repo = 'Orchestrator';
    api.args.pr.number = 1289;
    api.args.pr.head.ref = sealed ? 'sync/workflows-delivery' : 'deps/sync-dev-versions-57431b7fe7a2';
    api.args.pr.head.sha = '6efd1db39f9ba919d0f0ff6f63e2c0056ca64172';
    Object.assign(api.run, { head_sha: api.args.pr.head.sha, head_branch: api.args.pr.head.ref,
      conclusion: 'success', run_started_at: '2026-10-17T11:00:01Z' });
    if (!sealed) api.args.sealedAt = undefined;
    api.args.missingDeclaredContexts = Array.from({ length: 6 }, (_, i) =>
      ['3.13', '3.14'].map(version => `python ci shard ${i + 1}/6 / python ${version}`)).flat();
    const result = await requestSealedGate(api.args);
    assert.equal(result.mode, 'dispatch');
    assert.equal(api.reruns.length, 0, 'rerunning the same PR event repeats its skipped matrix');
    assert.deepEqual(api.dispatches, [{ owner: 'stranske', repo: 'Orchestrator',
      workflow_id: 'pr-00-gate.yml', ref: api.args.pr.head.ref, inputs: { pr_number: '1289' } }]);
    for (const status of ['queued', 'in_progress', 'completed']) {
      api.state.dispatchRuns = [{ ...api.run, id: 42589659513, event: 'workflow_dispatch', status,
        conclusion: status === 'completed' ? 'success' : null, created_at: new Date().toISOString() }];
      assert.deepEqual(await requestSealedGate(api.args), { mode: 'existing', run_id: 42589659513 });
    }
    assert.equal(api.dispatches.length, 1, 'same-head native dispatch is reused even without a seal');
  });
}

test('missing declared Python contexts never duplicate an active PR Gate', async t => {
  const api = sealedGateHarness(t);
  api.state.runs[0].status = 'in_progress';
  api.args.missingDeclaredContexts = ['python ci / python 3.14'];
  assert.deepEqual(await requestSealedGate(api.args), { mode: 'existing', run_id: 4105 });
  assert.equal(api.dispatches.length, 0);
});

test('missing declared Python recovery leaves other required contexts alone', async t => {
  const api = sealedGateHarness(t);
  Object.assign(api.state.runs[0], { conclusion: 'success', run_started_at: '2026-10-17T11:00:01Z' });
  api.args.missingDeclaredContexts = ['CodeQL', 'python ci / lint-ruff'];
  assert.deepEqual(await requestSealedGate(api.args), { mode: 'existing', run_id: 4105 });
  assert.equal(api.dispatches.length, 0);
});

function refreshCanary(overrides = {}) {
  return { owner: 'stranske', repo: 'Ready', pr: 12, plan_id: 'plan-4026',
    source_commit: 'a'.repeat(40), base_sha: 'b'.repeat(40), default_branch_tip_sha: 'b'.repeat(40), head_sha: 'c'.repeat(40),
    check_status: 'success', active_review_thread_count: 0,
    head_observed_at: new Date(refreshNow - 60 * 60 * 1000).toISOString(),
    ...overrides };
}

test('a canary with no candidate PR requests a full canary run instead of failing the lane', async () => {
  // 2026-11-08 13:36Z: a single-consumer source-delta plan opened a candidate only in one canary; the
  // other canaries' rows carried no PR, and the refresh request threw canary_refresh_report_subject_unknown.
  const { dispatchCandidateRefreshFromReport } = require('../consumer_sync/maint71_merge_sync_prs');
  const api = refreshHarness();
  const missing = (repo) => ({ owner: 'stranske', repo, branch: 'sync/workflows-candidate',
    status: 'stable_base_refresh_required', next_command: 'dispatch-maint-68-phase-canary-no-filter',
    reason: 'candidate_pr_and_no_change_evidence_missing' });
  const call = (report) => dispatchCandidateRefreshFromReport({ report, withRetry: api.withRetry,
    context: api.context, core: api.core, expectedCanaries: api.expectedCanaries, trustedActors: ['stranske'] });
  const report = { inputs: { sync_hash: 'candidate', cleanup_branches: true },
    results: [missing('Ready'), missing('Template')] };
  const result = await call(report);
  assert.equal(result.missing_candidates, 2);
  assert.equal(api.dispatches.length, 1);
  const { inputs } = api.dispatches[0];
  assert.equal(inputs.phase, 'canary');
  assert.equal(inputs.delivery_scope, 'full');
  assert.deepEqual(inputs.repos.split(',').sort(), ['stranske/Ready', 'stranske/Template']);
  assert.equal(report.canary_refresh.drainable, 2);
  assert.ok(api.notices.some(n => n.includes('no candidate PR for stranske/Ready, stranske/Template')));
  // Any other row without a native subject still fails closed.
  const foreign = { ...report, results: [{ ...missing('Ready'), owner: 'someone' }] };
  await assert.rejects(call(foreign), /canary_refresh_report_subject_unknown/);
  const otherReason = { ...report, results: [{ ...missing('Ready'), reason: 'something_else' }] };
  await assert.rejects(call(otherReason), /canary_refresh_report_subject_unknown/);
});

function refreshHarness(overrides = {}) {
  const dispatches = [], comments = [], summaries = [], failures = [], reads = [], notices = [];
  const manifestEntries = require('../consumer_sync/sync_pr_merge_contract').parseManifestSyncedSourceEntries(`
scripts:
  - source: .github/scripts/shared.js
    target: scripts/shared.js
workflows:
  - source: .github/workflows/gate.yml
    target: .github/workflows/consumer-gate.yml
`);
  const github = { rest: {
    pulls: { list: async () => ({ data: [] }) },
    users: { getAuthenticated: async () => ({ data: { login: 'maint71-bot' } }) },
    actions: {
      listWorkflowRuns: async () => ({ data: { workflow_runs: [] } }),
      createWorkflowDispatch: async (params) => dispatches.push(params),
      ...overrides.actions,
    },
    repos: {
      get: async () => ({ data: { default_branch: 'trunk' } }),
      getBranch: async () => ({ data: { commit: { sha: 'b'.repeat(40) } } }),
      ...overrides.repos,
      getCommit: async () => ({ data: { sha: 'a'.repeat(40) } }),
      getContent: async () => ({ data: { content: Buffer.from(JSON.stringify({
        canaries: ['stranske/Ready', 'stranske/Template'].map((repo) => ({ repo })),
      })).toString('base64') } }),
      listCommits: async (params) => {
        reads.push(params);
        return { data: overrides.commitPages?.[(params.page || 1) - 1] ?? [{ sha: 'a'.repeat(40) }] };
      },
      listPullRequestsAssociatedWithCommit: () => {},
      listCommentsForCommit: () => {},
      createCommitComment: async (params) => comments.push({ ...params, user: { login: 'maint71-bot' } }),
    },
    issues: { listComments: () => {}, createComment: async (params) => comments.push({ ...params, user: { login: 'maint71-bot' } }) },
  }, paginate: async (method, params) => {
    if (method === github.rest.repos.listPullRequestsAssociatedWithCommit) {
      return overrides.prsByCommit?.[params.commit_sha] ?? overrides.prs ?? [{ number: 4020, merged_at: '2026-10-16T10:00:00Z',
        base: { repo: { full_name: 'stranske/Workflows' } } }];
    }
    return [...comments, ...(overrides.existing || [])];
  } };
  const core = { notice: (message) => notices.push(message), setFailed: (message) => failures.push(message),
    summary: { addRaw(text) { summaries.push(text); return this; }, async write() {} } };
  return { dispatches, comments, summaries, failures, reads, notices, manifestEntries, core,
    withRetry: async (fn) => fn(github), enabled: true, now: refreshNow,
    expectedCanaries: ['stranske/Ready', 'stranske/Template'],
    context: { repo: { owner: 'stranske', repo: 'Workflows' },
      payload: { repository: { default_branch: 'main' } } } };
}

for (const [state, change] of [
  ['behind', { mergeable_state: 'behind' }],
  ['checks_failed', { check_status: 'checks_failed' }],
  ['review_blocked', { active_review_thread_count: 1 }],
  ['stale', { mergeable_state: 'dirty', head_observed_at: '2026-10-17T05:00:00Z' }],
]) {
  test(`stable canary ${state} refreshes once per plan with the right reason`, async () => {
    const api = refreshHarness();
    const canary = refreshCanary(change);
    assert.equal(canaryNeedsRefresh(canary, refreshNow), state, `missing refresh state: ${state}`);
    const result = await refreshStableCanaries({ ...api,
      canaries: [canary, { ...canary, repo: 'Template' }] });
    assert.equal(result.refresh_dispatched, 1, `missing refresh dispatch: ${state}`);
    assert.equal(api.dispatches.length, 1, state);
    assert.deepEqual(result.canaries.map((row) => row.refresh_reason), [state, state]);
    assert.deepEqual(api.dispatches[0], { owner: 'stranske', repo: 'Workflows',
      workflow_id: 'maint-68-sync-consumer-repos.yml', ref: 'main',
      inputs: { phase: 'canary', delivery_scope: 'full', scope_head_sha: 'a'.repeat(40),
        repos: 'stranske/Ready,stranske/Template', dry_run: 'false', force: 'false',
        cleanup_branches: 'true',
        refresh_key: require('crypto').createHash('sha256')
          .update(state === 'behind' ? `stranske/Ready:${canary.default_branch_tip_sha}:${canary.head_sha}`
            : `stranske/Ready:sha256:${'a'.repeat(64)}:${canary.head_sha}`).digest('hex') } });
    assert.match(api.summaries.join(''), /refresh_dispatched=1 held_plan=plan-4026/);
    assert.deepEqual(api.failures, []);
  });
}

test('all current green canaries and an empty run emit zero counts without dispatch', async () => {
  for (const canaries of [[], [refreshCanary(), refreshCanary({ repo: 'Template' })]]) {
    const api = refreshHarness();
    await refreshStableCanaries({ ...api, canaries });
    assert.equal(api.dispatches.length, 0);
    assert.ok(api.summaries.includes(
      'canaries: red=0 review_blocked=0 stale=0 refresh_dispatched=0 held_plan=none drainable=0\n'));
  }
});

for (const outcome of ['dispatched', 'active writer', 'failed dispatch']) {
  test(`mixed canary counts reach logs and job summary after ${outcome}`, async (t) => {
    const logs = [];
    t.mock.method(console, 'log', (message) => logs.push(message));
    let dispatchAttempts = 0;
    const api = refreshHarness({ actions: {
      listWorkflowRuns: async () => ({ data: { workflow_runs: outcome === 'active writer' ? [
        { status: 'in_progress', display_title: 'Maint 68 promote auto plan source' },
      ] : [] } }),
      createWorkflowDispatch: async () => {
        dispatchAttempts++;
        if (outcome === 'failed dispatch') throw new Error('dispatch denied');
      },
    } });
    const result = await refreshStableCanaries({ ...api, canaries: [
      refreshCanary({ check_status: 'checks_failed', head_observed_at: '2026-10-17T05:00:00Z' }),
      refreshCanary({ repo: 'Template', pr: 13, active_review_thread_count: 1,
        head_observed_at: '2026-10-17T04:00:00Z' }),
    ] });

    // Both old heads count as stale even though their refresh reasons differ.
    // A request that failed or was held by another writer is not a dispatch.
    const expected = 'canaries: red=1 review_blocked=1 stale=2 '
      + `refresh_dispatched=${Number(outcome === 'dispatched')} held_plan=plan-4026 drainable=0`;
    assert.deepEqual(logs.filter(line => line.startsWith('canaries:')), [expected]);
    assert.deepEqual(api.summaries.filter(line => line.startsWith('canaries:')), [`${expected}\n`]);
    assert.deepEqual([result.red, result.review_blocked, result.stale], [1, 1, 2]);
    assert.equal(result.refresh_dispatched, Number(outcome === 'dispatched'));
    assert.equal(dispatchAttempts, Number(outcome !== 'active writer'));
    assert.deepEqual(api.failures, outcome === 'failed dispatch'
      ? ['canary_refresh_failed:dispatch denied'] : []);
  });
}

for (const [state, change] of [
  ['behind', { mergeable_state: 'behind' }],
  ['checks_failed', { check_status: 'checks_failed' }],
  ['review_blocked', { active_review_thread_count: 1 }],
  ['stale', { mergeable_state: 'dirty', head_observed_at: '2026-10-17T05:00:00Z' }],
]) {
  test(`one ${state} canary among green siblings dispatches once and waits for its writer`, async () => {
    for (const blockedFirst of [true, false]) {
      const runs = [];
      const api = refreshHarness({ actions: {
        listWorkflowRuns: async () => ({ data: { workflow_runs: runs } }),
      } });
      const green = refreshCanary();
      const blocked = refreshCanary({ ...change, repo: 'Template', pr: 13,
        threads: state === 'review_blocked' ? [{
          id: 'PRRT_single', path: 'scripts/shared.js', isResolved: false, isOutdated: false,
          comments: { nodes: [{ url: 'https://github.com/stranske/Template/pull/13#discussion_r4026' }] },
        }] : [],
      });
      const canaries = blockedFirst ? [blocked, green] : [green, blocked];
      const result = await refreshStableCanaries({ ...api, canaries });

      assert.equal(result.refresh_dispatched, 1, `missing refresh dispatch: ${state}`);
      assert.equal(api.dispatches.length, 1, state);
      assert.equal(blocked.refresh_reason, state);
      assert.equal(green.refresh_reason, null, 'a green sibling must retain its merge path');
      assert.deepEqual(result.held_plans, [blocked.plan_id]);
      assert.equal(api.dispatches[0].inputs.phase, 'canary');
      assert.equal(api.dispatches[0].inputs.repos, api.expectedCanaries.join(','),
        'recovery must refresh the configured canaries without narrowing to the blocked repo');
      assert.ok(api.notices.includes(`dispatch-maint-68-phase-canary-no-filter: ${blocked.plan_id}; `
        + `reasons=stranske/Template:${state}; completion awaits a successful Maint 68 run`));
      const counts = `canaries: red=${Number(state === 'checks_failed')} `
        + `review_blocked=${Number(state === 'review_blocked')} stale=${Number(state === 'stale')}`;
      assert.ok(api.summaries.includes(`${counts} refresh_dispatched=1 held_plan=${blocked.plan_id} drainable=0\n`));

      // A later Maint 71 invocation must observe the queued producer and avoid
      // another write wave, even though the consumer remains blocked.
      runs.push({ id: 4028, status: 'queued', conclusion: null, head_branch: 'main',
        head_sha: 'a'.repeat(40), created_at: new Date(refreshNow).toISOString(),
        display_title: 'Maint 68 canary full source=' + 'a'.repeat(40)
          + ` candidates=${api.expectedCanaries.join(',')} dry=false`,
      });
      const retry = await refreshStableCanaries({ ...api, canaries });
      assert.equal(retry.refresh_dispatched, 0, `duplicate refresh dispatch: ${state}`);
      assert.equal(api.dispatches.length, 1, state);
      assert.ok(api.summaries.includes(`${counts} refresh_dispatched=0 held_plan=${blocked.plan_id} drainable=0\n`));
      assert.equal(api.comments.length, Number(state === 'review_blocked'),
        'a queued refresh must preserve upstream routing without duplicate comments');
      if (state === 'review_blocked') {
        assert.equal(api.reads[0].path, '.github/scripts/shared.js');
        assert.equal(api.comments[0].issue_number, 4020);
        assert.match(api.comments[0].body, /https:\/\/github.com\/stranske\/Template\/pull\/13#discussion_r4026/);
      }
      assert.equal(blocked.head_sha, 'c'.repeat(40), 'Maint 71 must preserve the producer head');
      assert.deepEqual(api.failures, []);
    }
  });
}

test('staleness uses producer head age, with a strict six-hour boundary', () => {
  assert.equal(STALE_CANARY_HOURS, 6);
  const atBoundary = refreshCanary({ mergeable_state: 'dirty', head_observed_at: new Date(refreshNow - 6 * 3600000).toISOString() });
  assert.equal(canaryNeedsRefresh(atBoundary, refreshNow), null);
  assert.equal(canaryNeedsRefresh(atBoundary, refreshNow + 1), 'stale');
  assert.equal(canaryNeedsRefresh({ ...atBoundary, updated_at: new Date(refreshNow).toISOString() },
    refreshNow + 1), 'stale');
  assert.equal(canaryNeedsRefresh(refreshCanary({ head_observed_at: 'invalid' }), refreshNow), null);
});

test('canary refresh reasons prioritize blockers over age and retain legacy timestamp fallbacks', () => {
  const blocked = refreshCanary({ mergeable_state: 'behind', base_sha: 'b'.repeat(40), default_branch_tip_sha: 'b'.repeat(40), head_sha: 'c'.repeat(40), check_status: 'checks_failed',
    active_review_thread_count: 1, head_observed_at: '2026-10-17T05:00:00Z' });
  assert.equal(canaryNeedsRefresh(blocked, refreshNow), 'behind');
  delete blocked.mergeable_state;
  assert.equal(canaryNeedsRefresh(blocked, refreshNow), 'checks_failed');
  blocked.check_status = 'success';
  assert.equal(canaryNeedsRefresh(blocked, refreshNow), 'review_blocked');
  blocked.active_review_thread_count = 0;
  blocked.mergeable_state = 'dirty';
  assert.equal(canaryNeedsRefresh(blocked, refreshNow), 'stale');
  delete blocked.head_observed_at;
  blocked.updated_at = '2026-10-17T05:00:00Z';
  blocked.created_at = '2026-10-16T00:00:00Z';
  assert.equal(canaryNeedsRefresh(blocked, refreshNow), 'stale');
  blocked.updated_at = '2026-10-17T11:00:00Z';
  assert.equal(canaryNeedsRefresh(blocked, refreshNow), null);
  delete blocked.updated_at;
  assert.equal(canaryNeedsRefresh(blocked, refreshNow), 'stale');
  delete blocked.created_at;
  assert.equal(canaryNeedsRefresh(blocked, refreshNow), null);
});

test('only complete exact-head staging Gate evidence suppresses the base-refresh loop', async () => {
  const head = 'a'.repeat(40);
  const runId = 123456;
  const gateStatus = { context: 'Gate / gate', state: 'failure',
    target_url: `https://github.com/stranske/Ready/actions/runs/${runId}` };
  const gate = legacyStatusAsCheck(gateStatus);
  const allChecks = [gate];
  const classification = classifySyncPrChecks({
    checkRuns: allChecks, requiredContexts: ['Gate / gate'],
  });
  const summary = { name: 'gate-summary', status: 'completed', conclusion: 'failure',
    head_sha: head, app: { slug: 'github-actions' },
    details_url: `https://github.com/stranske/Ready/actions/runs/${runId}/job/2` };
  const dualChecks = [gate, summary];
  const dualClassification = classifySyncPrChecks({
    checkRuns: dualChecks, requiredContexts: ['Gate / gate', 'gate-summary'],
  });
  assert.equal(gate.details_url, gateStatus.target_url);
  assert.equal(classification.status, 'checks_failed');
  const jobs = [
    { id: 1, name: 'classify changed paths', status: 'completed', conclusion: 'failure' },
    { id: 2, name: 'gate-summary', status: 'completed', conclusion: 'failure' },
    { id: 3, name: 'generated delivery seal', status: 'completed', conclusion: 'failure' },
  ];
  const templateJobs = [
    { id: 11, name: 'detect changed files', status: 'completed', conclusion: 'failure' },
    { id: 12, name: 'generated delivery seal', status: 'completed', conclusion: 'failure' },
    { id: 13, name: 'summary', status: 'completed', conclusion: 'failure' },
  ];
  const exactReason = 'Mutable generated delivery is not mergeable: delivery_not_sealed:staging. ' +
    'Maint 71 must seal this exact head after bounded reviewer settlement.';
  const annotations = [
    { annotation_level: 'failure', message: exactReason },
    { annotation_level: 'failure', message: 'Process completed with exit code 1.' },
    { annotation_level: 'warning', message: 'The staging label remains active.' },
  ];
  const makeRetry = ({ run = {}, jobRows = jobs, rows = annotations, count = rows.length,
    apiError = false, jobError = null, check = {}, log } = {}) => async (callback) => callback({
    rest: {
      actions: {
        getWorkflowRun: async () => {
          if (apiError) throw new Error('API unavailable');
          return { data: { id: runId, head_sha: head, name: 'Gate',
            path: '.github/workflows/pr-00-gate.yml', status: 'completed',
            conclusion: 'failure', ...run } };
        },
        listJobsForWorkflowRun: async () => ({ data: { jobs: jobRows } }),
        downloadJobLogsForWorkflowRun: async () => ({ data: log ?? 'Error: ' + rows.find(r => r.message?.startsWith('Mutable generated'))?.message }),
      },
      checks: {
        get: async () => ({ data: { name: 'generated delivery seal', head_sha: head,
          status: 'completed', conclusion: 'failure', app: { slug: 'github-actions' },
          output: { annotations_count: count }, ...check } }),
        listAnnotations: async () => ({ data: rows }),
      },
    },
    paginate: async (method) => {
      if (method.name === 'listJobsForWorkflowRun' && jobError) throw jobError;
      return method.name === 'listJobsForWorkflowRun' ? jobRows : rows;
    },
  });
  const args = { owner: 'stranske', repo: 'Ready', headSha: head, deliveryState: 'staging',
    deliveryRecord: { delivery_state: 'staging', head_observed_sha: head },
    classification, allChecks };
  assert.equal(await isExpectedPresealGateFailure({ ...args, withRetry: makeRetry() }), true);
  for (const primary of [false, true]) {
    const error = Object.assign(new Error(primary ? 'API rate limit exceeded' : 'jobs unavailable'),
      { status: primary ? 403 : 502 });
    const pending = isExpectedPresealGateFailure({ ...args, withRetry: makeRetry({ jobError: error }) });
    if (primary) await assert.rejects(pending, candidate => candidate === error);
    else assert.equal(await pending, false, 'unreadable jobs remain a PR-specific blocked classification');
  }
  // Independent expected literals catch omissions from the shared vocabulary.
  for (const reason of ['delivery_not_sealed:staging', 'delivery_not_sealed:reviewing',
    'delivery_not_sealed:legacy', 'sealed_head_mismatch']) {
    const message = `Mutable generated delivery is not mergeable: ${reason}. ` +
      'Maint 71 must seal this exact head after bounded reviewer settlement.';
    assert.equal(await isExpectedPresealGateFailure({ ...args,
      withRetry: makeRetry({ rows: [{ annotation_level: 'failure', message }] }) }), true, reason);
  }
  assert.deepEqual(dualClassification.failed.map((check) => check.name),
    ['Gate / gate', 'gate-summary']);
  assert.equal(await isExpectedPresealGateFailure({ ...args, allChecks: dualChecks,
    classification: dualClassification, withRetry: makeRetry() }), true);
  const directOnly = classifySyncPrChecks({ checkRuns: [summary], requiredContexts: ['gate-summary'] });
  assert.equal(await isExpectedPresealGateFailure({ ...args, allChecks: [summary],
    classification: directOnly, withRetry: makeRetry() }), true, 'a direct required Gate check can supply the run binding');
  assert.equal(await isExpectedPresealGateFailure({ ...args,
    withRetry: makeRetry({ jobRows: templateJobs }) }), true);
  assert.equal(await isExpectedPresealGateFailure({ ...args,
    withRetry: makeRetry({ jobRows: jobs.map(job => job.name === 'classify changed paths'
      ? { ...job, conclusion: 'success' } : job) }) }), true);
  const sealedArgs = { ...args, deliveryState: 'sealed', deliveryRecord: {
    delivery_state: 'sealed', head_observed_sha: head, sealed_head_sha: head,
    sealed_at: '2026-10-17T12:00:00Z' } };
  assert.equal(await isExpectedPresealGateFailure({ ...sealedArgs,
    withRetry: makeRetry({ run: { created_at: '2026-10-17T11:00:00Z' } }) }), true);
  assert.equal(await isExpectedPresealGateFailure({ ...sealedArgs,
    withRetry: makeRetry({ run: { created_at: sealedArgs.deliveryRecord.sealed_at } }) }), true);
  assert.equal(await isExpectedPresealGateFailure({ ...sealedArgs,
    withRetry: makeRetry({ run: { created_at: '2026-10-17T13:00:00Z' } }) }), false);
  assert.equal(await isExpectedPresealGateFailure({ ...sealedArgs,
    withRetry: makeRetry({ run: { created_at: '2026-10-17T11:00:00Z',
      run_started_at: '2026-10-17T13:00:00Z' } }) }), true, 'a queued first event cannot become fresh merely by starting after the seal');
  assert.equal(await isExpectedPresealGateFailure({ ...sealedArgs,
    withRetry: makeRetry() }), false, 'unknown run time must not wake an already sealed head');
  const cachedResolver = { id: 9, name: 'resolve Gate PR context', head_sha: head,
    run_attempt: 2, status: 'completed', conclusion: 'success',
    started_at: '2026-10-17T11:00:00Z', completed_at: '2026-10-17T11:00:02Z' };
  const repeatedRun = { run_attempt: 2, run_started_at: '2026-10-17T13:00:00Z' };
  assert.equal(await isExpectedPresealGateFailure({ ...sealedArgs,
    withRetry: makeRetry({ run: repeatedRun, jobRows: [...jobs, cachedResolver] }) }), true,
  'the actual cached resolver, not the new run clock, proves the seal-only old snapshot');
  assert.equal(await isExpectedPresealGateFailure({ ...sealedArgs,
    withRetry: makeRetry({ run: repeatedRun, jobRows: [...jobs, { ...cachedResolver,
      started_at: '2026-10-17T13:00:00Z', completed_at: '2026-10-17T13:00:02Z' }] }) }), false,
  'fresh resolver failure remains a genuine failed sealed evaluation');
  assert.equal(canaryNeedsRefresh(refreshCanary({ check_status: 'checks_failed',
    expected_preseal_gate_hold: true }), refreshNow), null);
  assert.equal(canaryNeedsRefresh(refreshCanary({ check_status: 'checks_failed' }), refreshNow),
    'checks_failed');

  for (const withRetry of [
    makeRetry({ run: { head_sha: 'b'.repeat(40) } }),
    makeRetry({ run: { path: 'untrusted/.github/workflows/pr-00-gate.yml' } }),
    makeRetry({ jobRows: [...jobs, { id: 4, name: 'python tests', status: 'completed',
      conclusion: 'failure' }] }),
    makeRetry({ jobRows: [...templateJobs, { id: 14, name: 'python tests', status: 'completed',
      conclusion: 'failure' }] }),
    makeRetry({ jobRows: [...jobs, templateJobs[0]] }),
    makeRetry({ jobRows: [...jobs, { ...jobs[0], id: 4 }] }),
    makeRetry({ jobRows: [...jobs, { id: 4, name: 'python tests', status: 'completed',
      conclusion: 'timed_out' }] }),
    makeRetry({ jobRows: [...jobs, { id: 4, name: 'python tests', status: 'in_progress',
      conclusion: null }] }),
    makeRetry({ rows: annotations.slice(0, 1), count: 4 }),
    makeRetry({ rows: [...annotations, { annotation_level: 'failure', message: 'another error' }] }),
    makeRetry({ apiError: true }),
    makeRetry({ log: 'Error: unrelated classifier failure' }),
    makeRetry({ log: `Error: ${exactReason}\nError: also unrelated` }),
    makeRetry({ log: `Error: ${exactReason}\nTypeError: also unrelated` }),
  ]) {
    assert.equal(await isExpectedPresealGateFailure({ ...args, withRetry }), false);
  }
  for (const badSummary of [
    { ...summary, head_sha: 'b'.repeat(40) },
    { ...summary, details_url: `https://github.com/stranske/Ready/actions/runs/${runId + 1}/job/2` },
    { ...summary, details_url: `https://github.com/stranske/Other/actions/runs/${runId}/job/2` },
    { ...summary, app: { slug: 'other-app' } },
    { ...summary, conclusion: 'timed_out' },
  ]) {
    const checks = [gate, badSummary];
    const state = classifySyncPrChecks({
      checkRuns: checks, requiredContexts: ['Gate / gate', 'gate-summary'],
    });
    assert.equal(await isExpectedPresealGateFailure({ ...args, allChecks: checks,
      classification: state, withRetry: makeRetry() }), false);
  }
  const unrelated = { name: 'python tests', status: 'completed', conclusion: 'failure' };
  const extraChecks = [...dualChecks, unrelated];
  const extraState = classifySyncPrChecks({
    checkRuns: extraChecks, requiredContexts: ['Gate / gate', 'gate-summary', 'python tests'],
  });
  assert.equal(await isExpectedPresealGateFailure({ ...args, allChecks: extraChecks,
    classification: extraState, withRetry: makeRetry() }), false);
  assert.equal(await isExpectedPresealGateFailure({ ...args, allChecks: dualChecks,
    classification: dualClassification,
    withRetry: makeRetry({ rows: [{ annotation_level: 'failure', message: 'unrelated failure' }],
      count: 1 }) }), false);
  for (const targetUrl of [undefined, 'not-a-url',
    `https://github.com/another-repo/Ready/actions/runs/${runId}`]) {
    const status = { ...gateStatus };
    if (targetUrl === undefined) delete status.target_url;
    else status.target_url = targetUrl;
    const check = legacyStatusAsCheck(status);
    const checks = [check];
    const statusClassification = classifySyncPrChecks({
      checkRuns: checks, requiredContexts: ['Gate / gate'],
    });
    assert.equal(await isExpectedPresealGateFailure({ ...args,
      allChecks: checks, classification: statusClassification, withRetry: makeRetry() }), false);
  }
  assert.equal(await isExpectedPresealGateFailure({ ...args, deliveryState: 'sealed',
    withRetry: makeRetry() }), false);
  assert.equal(await isExpectedPresealGateFailure({ ...args,
    deliveryRecord: { ...args.deliveryRecord, head_observed_sha: 'b'.repeat(40) },
    withRetry: makeRetry() }), false);
  assert.equal(await isExpectedPresealGateFailure({ ...args,
    classification: { status: 'checks_failed', failed: [gate, { name: 'python', conclusion: 'failure' }] },
    withRetry: makeRetry() }), false);
});

test('overlapping blockers are counted independently and dry-run cannot mutate', async () => {
  const api = refreshHarness();
  const canary = refreshCanary({ check_status: 'checks_failed', active_review_thread_count: 1,
    head_observed_at: '2026-10-17T05:00:00Z' });
  const result = await refreshStableCanaries({ ...api, enabled: false, canaries: [canary] });
  assert.equal(result.red, 1);
  assert.equal(result.review_blocked, 1);
  assert.equal(result.stale, 1);
  assert.equal(result.canaries[0].refresh_reason, 'checks_failed');
  assert.equal(api.dispatches.length, 0);
  assert.equal(api.comments.length, 0);
});

for (const disposition of ['shared-source', 'unrelated']) {
  test(`stale canary accounting preserves the ${disposition} review snapshot`, async () => {
    const api = refreshHarness();
    const packet = findingPacket(disposition);
    const { binding } = packet;
    const canary = refreshCanary({ pr: binding.pr, plan_id: binding.plan_id,
      source_commit: binding.source_commit, head_sha: binding.head_sha,
      delivery_generation: binding.delivery_generation, review_disposition: packet,
      active_review_thread_count: packet.activeReviewThreadCount,
      threads: packet.reviewThreads, mergeable_state: 'dirty',
      head_observed_at: '2026-10-17T05:00:00Z' });
    const snapshot = structuredClone(canary);
    const reason = disposition === 'shared-source' ? 'review_blocked' : 'stale';
    assert.equal(canaryNeedsRefresh(canary, refreshNow), reason);
    const result = await refreshStableCanaries({ ...api, enabled: false, canaries: [canary] });
    assert.equal(result.stale, 1, 'producer age must be counted with a bound review snapshot');
    assert.equal(result.review_blocked, disposition === 'shared-source' ? 1 : 0);
    assert.equal(result.canaries[0].refresh_reason, reason);
    assert.ok(api.summaries.includes(`canaries: red=0 review_blocked=${result.review_blocked} `
      + `stale=1 refresh_dispatched=0 held_plan=${binding.plan_id} drainable=0\n`));
    assert.deepEqual(canary.review_disposition, snapshot.review_disposition);
    assert.equal(canary.active_review_thread_count, snapshot.active_review_thread_count);
    assert.equal(api.dispatches.length, 0);
    assert.equal(api.comments.length, 0);
    assert.deepEqual(api.failures, []);
  });
}

test('active Maint 68 writer defers refresh; a failed dispatch emits zero and fails visibly', async () => {
  for (const active of [true, false]) {
    const api = refreshHarness({ actions: active ? {
      listWorkflowRuns: async () => ({ data: { workflow_runs: [
        { status: 'in_progress', display_title: 'Maint 68 promote auto plan source' },
      ] } }),
    } : { createWorkflowDispatch: async () => { throw new Error('dispatch denied'); } } });
    const result = await refreshStableCanaries({ ...api,
      canaries: [refreshCanary({ check_status: 'checks_failed' })] });
    assert.equal(result.refresh_dispatched, 0);
    assert.match(api.summaries.join(''), /red=1.*refresh_dispatched=0/);
    assert.equal(api.failures.length, active ? 0 : 1);
    if (!active) assert.match(api.failures[0], /dispatch denied/);
  }
});

test('review findings route manifest targets upstream once, including template sources', async () => {
  for (const [target, source] of [['scripts/shared.js', '.github/scripts/shared.js'],
    ['.github/workflows/consumer-gate.yml', 'templates/consumer-repo/.github/workflows/gate.yml']]) {
    const api = refreshHarness();
    const canary = refreshCanary({ active_review_thread_count: 1, threads: [
      { id: 'PRRT_4026', path: target, isResolved: false, isOutdated: false,
        comments: { nodes: [{ url: 'https://github.com/stranske/Ready/pull/12#discussion_r4026' }] } },
      { id: 'local', path: 'local.js', isResolved: false, isOutdated: false },
      { id: 'resolved', path: target, isResolved: true, isOutdated: false },
      { id: 'outdated', path: target, isResolved: false, isOutdated: true },
    ] });
    await refreshStableCanaries({ ...api, canaries: [canary] });
    await refreshStableCanaries({ ...api, canaries: [canary] });
    assert.equal(api.comments.length, 1, 'existing upstream comment must prevent a duplicate');
    assert.equal(api.comments[0].issue_number, 4020);
    assert.equal(api.comments[0].repo, 'Workflows');
    assert.equal(api.reads[0].path, source);
    assert.match(api.comments[0].body, /discussion_r4026/);
    assert.ok(api.comments[0].body.includes(source));
  }
});

test('an existing upstream comment is reused and direct commits use commit comments', async () => {
  for (const existing of [false, true]) {
    const api = refreshHarness({ prs: [], existing: existing ? [{
      user: { login: 'maint71-bot' }, body: '<!-- maint71-canary-upstream:stranske/Ready:PRRT_4026 -->',
    }] : [] });
    await refreshStableCanaries({ ...api, canaries: [refreshCanary({ active_review_thread_count: 1,
      threads: [{ id: 'PRRT_4026', path: 'scripts/shared.js', isResolved: false, isOutdated: false,
        comments: { nodes: [{ url: 'https://github.com/stranske/Ready/pull/12#discussion_r4026' }] } }],
    })] });
    assert.equal(api.comments.length, existing ? 0 : 1);
    if (!existing) assert.equal(api.comments[0].commit_sha, 'a'.repeat(40));
  }
});

test('review routing finds the latest source PR behind direct commits across history pages', async () => {
  const previous = 'b'.repeat(40);
  const older = 'c'.repeat(40);
  const directCommits = Array.from({ length: 100 }, (_, index) => ({
    sha: (index + 1).toString(16).padStart(40, '0'),
  }));
  const merged = (number, date, repository = 'stranske/Workflows') => ({
    number, merged_at: date, base: { repo: { full_name: repository } },
  });
  const api = refreshHarness({
    commitPages: [directCommits, [{ sha: previous }, { sha: older }]],
    prs: [],
    prsByCommit: {
      [previous]: [
        merged(4021, null),
        merged(4022, '2026-10-17T10:00:00Z', 'stranske/Other'),
        merged(4019, '2026-10-15T10:00:00Z'),
        merged(4020, '2026-10-16T10:00:00Z'),
      ],
      [older]: [merged(4018, '2026-10-14T10:00:00Z')],
    },
  });
  const canary = refreshCanary({ active_review_thread_count: 1, threads: [{
    id: 'PRRT_history', path: 'scripts/shared.js', isResolved: false, isOutdated: false,
    comments: { nodes: [{ url: 'https://github.com/stranske/Ready/pull/12#discussion_history' }] },
  }] });

  const result = await refreshStableCanaries({ ...api, canaries: [canary] });
  assert.deepEqual(result.errors, []);
  assert.equal(api.comments.length, 1);
  assert.equal(api.comments[0].issue_number, 4020,
    'a direct source commit must not hide the latest merged Workflows PR');
  assert.equal(api.comments[0].commit_sha, undefined);
  assert.match(api.comments[0].body, /discussion_history/);
  assert.deepEqual(api.reads.map(({ path, sha, page }) => ({ path, sha, page })), [
    { path: '.github/scripts/shared.js', sha: 'main', page: 1 },
    { path: '.github/scripts/shared.js', sha: 'main', page: 2 },
  ]);

  await refreshStableCanaries({ ...api, canaries: [canary] });
  assert.equal(api.comments.length, 1, 'the PR comment must still be deduplicated on retry');
});

async function assertExecutorCanaryRefresh(t, state, { refreshDispatchStatus, overlappingBlockers = false, guardRecovery = false, keptProductEdit = false } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), `maint71-${state}-canary-`));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const repository = require('../../../config/consumer_sync_canaries.json').canaries[0].repo;
  const [owner, repo] = repository.split('/');
  const head = 'd'.repeat(40), source = 'c'.repeat(40), plan = `sha256:${'a'.repeat(64)}`;
  t.mock.timers.enable({ apis: ['Date'], now: refreshNow });
  const ageMinutes = overlappingBlockers || ['stale', 'aged_green'].includes(state)
    ? (STALE_CANARY_HOURS + 1) * 60 : 20;
  const observed = new Date(refreshNow - ageMinutes * 60 * 1000).toISOString();
  const reviewStarted = state === 'seal_review_wait' ? new Date(refreshNow - 60000).toISOString() : observed;
  const gateResolverAt = ['checks_failed', 'seal_drained', 'producer_success_red', 'aged_green'].includes(state)
    ? new Date(refreshNow).toISOString() : new Date(Date.parse(observed) - 60000).toISOString();
  const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
  const sealRecovery = state.startsWith('seal_') && state !== 'seal_drained';
  const neverSealed = state.startsWith('seal_never_');
  const realFailure = ['seal_real_failure', 'seal_never_real_failure'].includes(state);
  const rerunRefused = state.includes('rerun_refused');
  const reviewRecovery = state.startsWith('seal_review_');
  const alreadySealed = state.startsWith('seal_already_');
  const delivery = state === 'seal_already_delivery';
  const olderGreen = state === 'seal_already_green';
  const dispatchError = state.endsWith('_422') ? 422 : state.endsWith('_404') ? 404 : null;
  const rerunError = rerunRefused ? 403 : dispatchError;
  const preseal = !olderGreen && (sealRecovery || ['preseal_gate', 'preseal_gate_dual', 'producer_success_staging'].includes(state));
  const producerSucceeded = state.startsWith('producer_success');
  const presealDual = !olderGreen && (state === 'preseal_gate_dual' || sealRecovery);
  const sealMessage = 'Mutable generated delivery is not mergeable: ' +
    (sealRecovery && !neverSealed ? 'sealed_head_mismatch' : 'delivery_not_sealed:staging') +
    '. Maint 71 must seal this exact head after bounded reviewer settlement.';
  const candidate = { number: 4026, title: 'chore: sync workflow templates',
    state: 'open', draft: false, auto_merge: null, user: { login: 'stranske' },
    mergeable: state !== 'stale',
    mergeable_state: ['behind', 'producer_success_behind', 'seal_already_behind'].includes(state) ? 'behind' : state === 'stale' ? 'dirty' : 'clean',
    head: { ref: delivery ? 'sync/workflows-delivery' : 'sync/workflows-candidate', sha: head }, base: { ref: 'main', sha: 'b'.repeat(40) },
    created_at: observed, updated_at: observed,
    body: `<!-- workflows-consumer-sync:v1 ${JSON.stringify({
      schema: 'workflows-consumer-sync-pr/v1', consumer_repo: repository,
      plan_id: plan, plan_scope: 'full', source_commit: source, source_sha: source,
      template_hash: 'generation', sync_phase: delivery ? 'promote' : 'canary',
    })} -->\n` + formatDeliveryRecord({
      schema: 'sync-pr-delivery-record/v1', repository, plan_id: plan,
      durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
      generation: 'generation', desired_tree_hash: 'tree', source_commit: source,
      head_observed_sha: head, head_observed_at: observed,
      lease_expires_at: '2099-01-01T00:00:00Z', delivery_state: neverSealed ? 'staging' : reviewRecovery ? 'reviewing' : sealRecovery ? 'sealed' : preseal ? 'staging' : 'sealed',
      sealed_at: neverSealed ? '' : observed, sealed_head_sha: neverSealed ? '' : sealRecovery && !alreadySealed ? 'f'.repeat(40) : head, review_started_at: neverSealed ? '' : reviewStarted,
    }) };
  if (keptProductEdit) {
    candidate.body += '\n\n### Product edits kept or merged\n\n'
      + '| Product | File | Action | Last product commit |\n'
      + '| --- | --- | --- | --- |\n'
      + `| ${repository} | \`scripts/shared.js\` | kept | \`${head}\` |\n`;
  }
  const reruns = [], dispatches = [], updates = [], summaries = [], failures = [], merges = [], tipReads = [];
  const gateReads = [], labelWrites = [];
  const github = { rest: {
    users: { getAuthenticated: async () => ({ data: { login: 'maint71-bot' } }) },
    pulls: {
      list: async params => ({ data: params.repo === repo && params.state === 'open' ? [structuredClone(candidate)] : [] }),
      listFiles: async () => ({ data: [{ filename: 'scripts/shared.js' }] }), get: async () => ({ data: structuredClone(candidate) }),
      update: async (params) => {
        assert.ok(params.body, 'refresh must never close or update the stable branch');
        updates.push(params); candidate.body = params.body;
        return { data: structuredClone(candidate) };
      },
      updateBranch: async () => assert.fail('stable canary must never call pulls.updateBranch'),
      merge: async (params) => {
        assert.ok(['aged_green', 'seal_drained'].includes(state), `${state} canary must never merge`);
        merges.push(params); return { data: { merged: true } };
      },
    },
    git: { getRef: async () => ({ data: { object: { sha: head } } }), getCommit: async () => ({ data: {
      sha: head, tree: { sha: 'tree' }, verification: { verified: true, reason: 'valid' },
      message: `Consumer-sync plan ID: ${plan}\nPlan scope: full\nScope base SHA: full\nSource commit: ${source}`,
    } }),
      deleteRef: async () => {},
    },
    repos: {
      get: async () => ({ data: { default_branch: 'main' } }),
      getBranch: async (params) => {
        tipReads.push(params);
        return { data: { commit: { sha: 'e'.repeat(40) } } };
      },
      getCombinedStatusForRef: async () => ({ data: { statuses: preseal ? [{
        context: 'Gate / gate', state: 'failure',
        target_url: `https://github.com/${owner}/${repo}/actions/runs/4027`,
        updated_at: observed, description: 'Path classification failed',
      }] : [] } }),
      getBranchProtection: async () => ({ data: { required_status_checks: {
        contexts: presealDual ? ['Gate / gate', 'gate-summary', ...(sealRecovery ? ['generated delivery seal', 'classify changed paths'] : []),
          ...(realFailure ? ['production tests'] : [])] : ['Gate / gate',
          ...(guardRecovery && guardRecovery !== 'unqualified' ? ['Health 45 Agents Guard / guard'] : [])],
      } } }),
      getCommit: async ({ ref }) => ({ data: { sha: ref === 'main' && !producerSucceeded ? 'a'.repeat(40) : source, commit: { committer: { date: observed } } } }),
      getContent: async ({ path: filePath }) => {
        if (filePath === 'config/consumer_sync_canaries.json') return { data: { content:
          Buffer.from(JSON.stringify(require('../../../config/consumer_sync_canaries.json'))).toString('base64') } };
        throw Object.assign(new Error('not declared'), { status: 404 });
      },
      createDispatchEvent: async () => {},
    },
    checks: {
      listForRef: () => {},
      get: async () => ({ data: { name: 'generated delivery seal', head_sha: head,
        status: 'completed', conclusion: 'failure', app: { slug: 'github-actions' },
        output: { annotations_count: 2 } } }),
      listAnnotations: async () => ({ data: [
        { annotation_level: 'failure', message: 'Mutable generated delivery is not mergeable: ' +
          'delivery_not_sealed:staging. Maint 71 must seal this exact head after bounded reviewer settlement.' },
        { annotation_level: 'failure', message: 'Process completed with exit code 1.' },
      ] }),
    },
    issues: { addLabels: async (params) => labelWrites.push(params), removeLabel: async () => {},
      listLabelsOnIssue: async () => ({ data: [] }),
      listComments: async () => ({ data: [{ id: 71, user: { login: 'maint71-bot' },
        created_at: reviewStarted, body: '@codex review\n<!-- maint71-review-request:v1 ' +
          JSON.stringify({ plan_id: plan, generation: 'generation', head_sha: head, reviewer: 'codex' }) + ' -->',
      }] }),
    },
    actions: {
      listWorkflowRuns: async (params) => {
        if (params.workflow_id === 'pr-00-gate.yml') {
          gateReads.push(params);
          const requested = dispatches.some(d => d.workflow_id === 'pr-00-gate.yml');
          return { data: { workflow_runs: [{ id: requested ? 4104 : 4027,
            event: requested ? 'workflow_dispatch' : 'pull_request', status: 'completed', conclusion: 'failure',
            head_sha: head, head_branch: candidate.head.ref,
            created_at: alreadySealed && !requested
              ? new Date(Date.parse(observed) - 60000).toISOString()
              : new Date(refreshNow).toISOString() }] } };
        }
        return { data: { workflow_runs: producerSucceeded ? [{
        ...producerRun(), head_sha: source, display_title: `Maint 68 canary full source=${source} candidates=* dry=false`,
      }] : [] } };
      },
      reRunWorkflow: async params => {
        reruns.push(params);
        if (rerunError) throw Object.assign(new Error(rerunRefused ? 'This workflow run cannot be retried' : 'consumer Gate unavailable'), { status: rerunError });
        return { status: 201 };
      },
      createWorkflowDispatch: async (params) => {
        dispatches.push(params);
        if (params.workflow_id === 'maint-68-sync-consumer-repos.yml' && refreshDispatchStatus) {
          throw Object.assign(new Error('candidate refresh unavailable'), { status: refreshDispatchStatus });
        }
        if (params.workflow_id === 'pr-00-gate.yml' && dispatchError) {
          throw Object.assign(new Error('consumer Gate unavailable'), { status: dispatchError });
        }
        return { status: 204 };
      },
      getWorkflowRun: async () => ({ data: { id: 4027, head_sha: head, name: state === 'producer_success_staging' ? 'Unrecognized Gate' : 'Gate',
        path: '.github/workflows/pr-00-gate.yml', created_at: observed, status: 'completed', conclusion: 'failure' } }),
      downloadJobLogsForWorkflowRun: async () => ({ data: 'Error: ' + sealMessage }),
      listJobsForWorkflowRun: () => {},
    },
  }, paginate: async (method, params) => {
    if (method === github.rest.pulls.list) return !state.startsWith('no_change') && params.state === 'open' && params.repo === repo
      ? [structuredClone(candidate)] : [];
    if (method === github.rest.checks.listForRef && presealDual) return [
      ...(sealRecovery ? ['generated delivery seal', 'classify changed paths'].map(name => ({
        name, status: 'completed', conclusion: 'failure', head_sha: head, app: { slug: 'github-actions' },
        details_url: `https://github.com/${owner}/${repo}/actions/runs/4027/job/3` })) : []),
      ...(realFailure ? [{ name: 'production tests', status: 'completed', conclusion: 'failure' }] : []),
      { name: 'gate-summary', status: 'completed', conclusion: 'failure', head_sha: head,
        app: { slug: 'github-actions' },
        details_url: `https://github.com/${owner}/${repo}/actions/runs/4027/job/2` },
    ];
    if (method === github.rest.checks.listForRef) return (preseal || state === 'no_change_merged') ? [] : [
      ...(guardRecovery === 'unqualified' ? [{ name: 'guard', status: 'completed', conclusion: 'success',
        app: { slug: 'github-actions' }, details_url: `https://github.com/${owner}/${repo}/actions/runs/123/job/1` }] : []),
      { name: 'Gate / gate', status: 'completed',
        conclusion: ['checks_failed', 'producer_success_red'].includes(state) ? 'failure' : 'success' },
    ];
    if (method === github.rest.actions.listJobsForWorkflowRun) return [
      { id: 9, name: 'resolve Gate PR context', head_sha: head, run_attempt: 1,
        status: 'completed', conclusion: 'success',
        started_at: gateResolverAt, completed_at: gateResolverAt },
      { id: 1, name: 'classify changed paths', status: 'completed', conclusion: 'failure' },
      { id: 2, name: 'gate-summary', status: 'completed', conclusion: 'failure' },
      { id: 3, name: 'generated delivery seal', status: 'completed', conclusion: 'failure' },
    ];
    if (method === github.rest.checks.listAnnotations) return [
      { annotation_level: 'failure', message: sealMessage },
      { annotation_level: 'failure', message: 'Process completed with exit code 1.' },
    ];
    throw new Error('unexpected pagination');
  }, graphql: async () => ({ repository: {
    object: { signature: { isValid: true, state: 'VALID', wasSignedByGitHub: true } },
    pullRequest: { state: 'OPEN', headRefOid: head, body: candidate.body,
    createdAt: observed, updatedAt: observed,
    comments: { pageInfo: { hasNextPage: false }, nodes: [] },
    reviews: { pageInfo: { hasNextPage: false }, nodes: [] },
    reviewThreads: { pageInfo: { hasNextPage: false }, nodes: overlappingBlockers || ['review_blocked', 'seal_review_threads'].includes(state) ? [
      { id: 'PRRT_executor', path: 'consumer-owned.js', isResolved: false, isOutdated: false,
        comments: { pageInfo: { hasNextPage: false }, nodes: [] } },
    ] : [] },
  } } }) };
  if (state === 'no_change_merged') {
    const checked = 'f'.repeat(40), gitTree = 'a'.repeat(40);
    const mergedPr = { number: 7, merged: true, merged_at: observed, state: 'closed', merge_commit_sha: head,
      base: { ref: 'main', sha: 'b'.repeat(40), repo: { full_name: repository } },
      head: { sha: checked, repo: { full_name: repository } } };
    github.rest.repos.listPullRequestsAssociatedWithCommit = async () => ({ data: [structuredClone(mergedPr)] });
    github.rest.repos.listCommitStatusesForRef = async () => ({ data: [] });
    github.rest.pulls.get = async () => ({ data: structuredClone(mergedPr) });
    github.rest.git.getCommit = async ({ commit_sha }) => ({ data: { sha: commit_sha, tree: { sha: gitTree } } });
    github.rest.checks.listForRef = async ({ ref }) => ({ data: { total_count: ref === checked ? 1 : 0,
      check_runs: ref === checked ? [{ id: 9, name: 'Gate / gate', head_sha: checked,
        status: 'completed', conclusion: 'success' }] : [] } });
  }
  const retryHelpers = require('../github-api-with-retry');
  const guardRequests = [];
  if (guardRecovery) t.mock.method(require('../consumer_sync/maint71_agents_guard_recovery'), 'recoverCancelledAgentsGuard', async args => {
    guardRequests.push(args);
    return { mode: guardRecovery === 'refused' ? 'refused' : 'requested', run_id: 999, blocking: 1, drainable: 1,
      reason: guardRecovery === 'refused' ? 'guard_repeated_cancellation' : 'requested',
      next_command: guardRecovery === 'refused' ? 'repair-workflow-admission-then-trigger-a-new-original-pr-event'
        : 'reread-original-agents-guard-run-and-qualified-status' };
  });
  t.mock.method(retryHelpers, 'createTokenAwareRetry', async () => null);
  t.mock.method(retryHelpers, 'withRetry', async (fn) => fn(github));
  const logs = [];
  t.mock.method(console, 'log', (...args) => logs.push(args.join(' ')));
  const env = { REGISTERED_REPOS_INPUT: repository, REPOS_INPUT: repository,
    OWNER_PR_PAT: 'test-owner-token', TRUSTED_SYNC_ACTORS: 'stranske',
    CLEANUP_BRANCHES_INPUT: 'false', AUTO_MERGE_INPUT: 'true', DRY_RUN_INPUT: 'false',
    ACTIVE_SYNC_HASH_INPUT: delivery ? 'delivery' : 'candidate', EXPECTED_PLAN_ID_INPUT: plan,
    EXPECTED_SOURCE_COMMIT_INPUT: source, EXPECTED_PLAN_SCOPE_INPUT: 'full',
    SYNC_PR_MERGE_REPORT_JSON: path.join(dir, 'report.json'),
    EVIDENCE_ONLY_INPUT: 'false', RESOLUTION_ONLY_INPUT: 'false',
    CANARY_BASELINE_EVIDENCE_JSON: state.startsWith('no_change') ? JSON.stringify({
      schema: 'workflows.consumer-sync-canary-evidence/v1', version: 1,
      results: [{ repo: repository, plan_id: plan, plan_scope: 'full', scope_base_sha: '',
        source_commit: source, head_sha: head, evidence_source: 'no-change-canary',
        required_check_state: 'success', active_review_thread_count: 0 }],
    }) : '',
    CANDIDATE_EVIDENCE_AUTHORIZED: 'true',
    PREPARE_ONLY_INPUT: ['aged_green', 'seal_drained'].includes(state) ? 'false' : 'true',
    ...(preseal || olderGreen ? { DRY_RUN_INPUT: sealRecovery ? 'false' : 'true', CONSUMER_SYNC_REVIEW_POLICY_PATH:
      reviewRecovery ? legacyPolicyPath : path.resolve(__dirname, '../../../config/consumer_sync_review_policy.json') } : {}),
    ...(state === 'seal_drained' ? { CONSUMER_SYNC_REVIEW_POLICY_PATH: path.resolve(__dirname, '../../../config/consumer_sync_review_policy.json') } : {}) };
  const original = Object.fromEntries(Object.keys(env).map((key) => [key, process.env[key]]));
  t.after(() => {
    for (const [key, value] of Object.entries(original)) {
      if (value === undefined) delete process.env[key]; else process.env[key] = value;
    }
  });
  Object.assign(process.env, env);
  await run({ github, context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
    eventName: 'workflow_dispatch', runId: 4026 }, core: {
    notice() {}, warning() {}, setFailed: (message) => failures.push(message),
    summary: { addRaw(text) { summaries.push(text); return this; }, async write() {} },
  } });
  const report = JSON.parse(fs.readFileSync(env.SYNC_PR_MERGE_REPORT_JSON, 'utf8'));
  assert.equal(tipReads.length, candidate.mergeable_state === 'behind' ? 1 : 0,
    'executor and final refresh pass share one live read, only for behind canaries');
  if (tipReads.length) {
    assert.deepEqual(tipReads[0], { owner, repo, branch: 'main' });
    assert.equal(dispatches[0].inputs.refresh_key, require('crypto').createHash('sha256')
      .update(`${repository}:${'e'.repeat(40)}:${head}`).digest('hex'));
  }
  assert.deepEqual(failures, refreshDispatchStatus
    ? ['canary_refresh_failed:candidate refresh unavailable'] : [], JSON.stringify(report.results));
  const row = report.results.find((row) => row.owner === owner && row.repo === repo
    && (!['aged_green', 'seal_drained'].includes(state) || guardRecovery || row.status === 'merged'));
  if (guardRecovery) {
    assert.equal(guardRequests.length, 1, JSON.stringify(report.results));
    assert.equal(row.status, 'checks_pending');
    assert.equal(row.agents_guard_request.mode, guardRecovery === 'refused' ? 'refused' : 'requested');
    if (guardRecovery === 'refused') assert.equal(row.next_command, 'repair-workflow-admission-then-trigger-a-new-original-pr-event');
    assert.equal(merges.length, 0); assert.equal(dispatches.length, 0); assert.equal(updates.length, 0);
    return;
  }
  if (['behind', 'checks_failed', 'review_blocked', 'stale'].includes(state)) {
    const red = Number(state === 'checks_failed');
    const reviewBlocked = Number(overlappingBlockers || state === 'review_blocked');
    const stale = Number(overlappingBlockers || state === 'stale');
    const dispatched = Number(!refreshDispatchStatus);
    const expected = `canaries: red=${red} review_blocked=${reviewBlocked} `
      + `stale=${stale} refresh_dispatched=${dispatched} held_plan=${plan} drainable=0`;
    assert.deepEqual(logs.filter(line => line.startsWith('canaries:')), [expected]);
    assert.deepEqual(summaries.filter(line => line.startsWith('canaries:')), [`${expected}\n`]);
    assert.deepEqual([report.canary_refresh.red, report.canary_refresh.review_blocked,
      report.canary_refresh.stale, report.canary_refresh.refresh_dispatched],
    [red, reviewBlocked, stale, dispatched]);
    assert.deepEqual(report.canary_refresh.held_plans, [plan]);
    assert.deepEqual(report.canary_refresh.errors, failures);
  }
  if (refreshDispatchStatus) {
    assert.equal(dispatches.length, 1, 'a refused refresh must not trigger a second writer');
    assert.equal(dispatches[0].workflow_id, 'maint-68-sync-consumer-repos.yml');
    assert.equal(row.status, state === 'checks_failed' ? 'checks_failed' : 'stable_base_refresh_required');
    if (state !== 'checks_failed') {
      assert.equal(row.next_command, 'dispatch-maint-68-phase-canary-no-filter');
    }
    assert.equal(candidate.head.sha, head);
    assert.equal(merges.length, 0, 'dispatch refusal must preserve the consumer merge hold');
    return;
  }
  if (state.startsWith('no_change')) {
    assert.equal(row.status, 'evidence_recovered');
    if (state === 'no_change_merged') {
      assert.equal(row.check_provenance.kind, 'exact-merged-pr-tree');
      assert.equal(row.check_provenance.checked_head_sha, 'f'.repeat(40));
    }
    assert.equal(row.plan_id, plan, 'no-change report must retain plan identity');
    assert.equal(row.source_commit, source, 'no-change report must retain source identity');
    assert.equal(row.head_sha, head, 'no-change report must retain exact head');
    const evidence = JSON.parse(fs.readFileSync('artifacts/sync-canary-evidence.json', 'utf8'));
    assert.equal((await dispatchCanaryPromotion({ report, evidence, expectedCanaries: [repository],
      withRetry: async (fn) => fn(github), context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {} },
      core: { notice() {}, summary: { addRaw() { return this; }, async write() {} } },
    })).status, 'dispatched');
    assert.equal(dispatches.length, 1);
    assert.equal(dispatches[0].inputs.phase, 'promote');
    return;
  }
  if (state === 'producer_success_behind') {
    assert.equal(row.status, 'stable_base_refresh_required');
    assert.equal(row.refresh_reason, 'behind');
    assert.equal(dispatches.length, 1, 'a pre-drift producer must not latch behind forever');
    assert.match(dispatches[0].inputs.refresh_key, /^[a-f0-9]{64}$/);
    assert.equal(merges.length, 0);
    return;
  }
  if (producerSucceeded) {
    assert.equal(row.status, 'checks_failed', JSON.stringify(report.results));
    assert.equal(dispatches.length, state === 'producer_success_red' ? 1 : 0,
      'red canary gets one recovery; expected seal-only holds preserve lifecycle');
    assert.equal(updates.length, 0, 'producer success must preserve the existing lifecycle');
    assert.equal(merges.length, 0, 'producer success must not authorize failed consumer checks');
    return;
  }
  if (['seal_review_wait', 'seal_review_threads'].includes(state)) {
    assert.equal(report.canary_refresh.drainable, Number(state === 'seal_review_wait'));
    assert.equal(row.status, state === 'seal_review_wait' ? 'reviewer_settlement_pending' : 'stable_base_refresh_required', JSON.stringify(report.results));
    assert.equal(reruns.length, 0, 'restaged or unsettled head must not rerun Gate');
    assert.equal(updates.filter(({body}) => require('../sync_pr_lease_contract').parseDeliveryRecord(body)?.delivery_state === 'sealed').length, 0);
    assert.equal(merges.length, 0);
    if (state === 'seal_review_wait') assert.ok(summaries.includes(`seal: ${repository}#4026 pending(seal_pending)\n`));
    return;
  }
  if (state === 'seal_already_behind') {
    assert.equal(row.status, 'stable_base_refresh_required');
    assert.equal(reruns.length, 0, 'an exact sealed head about to restage must never rerun');
    assert.equal(require('../sync_pr_lease_contract').parseDeliveryRecord(candidate.body).delivery_state, 'staging');
    return;
  }
  if (sealRecovery) {
    const blocked = realFailure;
    assert.equal(row.status, blocked ? 'checks_failed' : 'delivery_sealed_checks_pending', JSON.stringify(report.results));
    assert.equal(row.delivery_disposition, blocked ? 'repo-local-failure' : 'awaiting-sealed-gate');
    const sealWrites = updates.filter(({body}) => require('../sync_pr_lease_contract').parseDeliveryRecord(body)?.delivery_state === 'sealed');
    assert.equal(sealWrites.length, blocked || alreadySealed ? 0 : 1, 'seal exact head once');
    if (sealWrites.length) assert.equal(require('../sync_pr_lease_contract')
      .parseDeliveryRecord(sealWrites[0].body).review_evidence.delivery_digest, `sha256:${source[0].repeat(64)}`);
    if (!blocked) {
      if (!olderGreen) {
        assert.equal(row.seal_pending, true);
        assert.equal(row.check_status, 'seal_pending');
        assert.equal(row.raw_check_status, 'checks_failed');
      }
      assert.equal(row.gate_request.mode, dispatchError ? 'failed' : rerunRefused ? 'dispatch' : 'rerun');
      assert.deepEqual(reruns, [{ owner, repo, run_id: 4027 }]);
      assert.equal(dispatches.length, Number(rerunRefused || dispatchError === 422));
      if (dispatchError) {
        assert.equal(row.gate_request.status, dispatchError);
        assert.ok(logs.includes(`seal: ${repository}#4026 gate request failed: ${dispatchError} consumer Gate unavailable`));
      } else if (rerunRefused) {
        assert.equal(row.gate_request.run_id, 4104);
        assert.equal(row.gate_request.blocked, 'rerun-refused');
        assert.ok(logs.includes(`seal: ${repository}#4026 gate rerun refused; dispatched run=4104`));
      } else {
        assert.equal(row.gate_request.run_id, 4027);
        assert.ok(logs.includes(`seal: ${repository}#4026 gate rerun run=4027`));
      }
      if (!delivery) assert.ok(summaries.includes(`seal: ${repository}#4026 ${rerunRefused || dispatchError === 422 ? 'blocked(rerun-refused)' : 'sealed'}\n`));
      if (rerunRefused) assert.ok(summaries.some(line => line.includes('drainable=1')));
    } else {
      assert.ok(summaries.some(s => s.includes('blocked(Gate / gate,') && s.includes('production tests')));
    }
    assert.equal(merges.length, 0);
    if (state === 'seal_already_current') {
      for (const status of ['in_progress', 'completed']) {
        github.rest.actions.listWorkflowRuns = async () => ({ data: { workflow_runs: [{
          id: 4027, event: 'pull_request', head_sha: head, status, run_attempt: 2,
          conclusion: status === 'completed' ? 'success' : null,
          run_started_at: new Date(refreshNow).toISOString(),
        }] } });
        await run({ github, context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
          eventName: 'workflow_dispatch', runId: 4026 }, core: {
          notice() {}, warning() {}, setFailed: message => failures.push(message),
          summary: { addRaw() { return this; }, async write() {} },
        } });
        assert.equal(reruns.length, 1, 'second Maint 71 pass must not rerun an active or succeeded attempt');
      }
    }
    assert.equal(report.canary_refresh.red, Number(blocked));
    assert.equal(report.canary_refresh.drainable, Number(!blocked && !olderGreen && !delivery));
    return;
  }
  if (preseal) {
    assert.equal(row.status, 'dry_run_seal', JSON.stringify(report.results));
    assert.equal(report.canary_refresh.refresh_dispatched, 0);
    assert.equal(updates.length, 0, 'the dry-run staging exception must not mutate the PR');
    assert.equal(dispatches.length, 0);
    return;
  }
  if (['aged_green', 'seal_drained'].includes(state)) {
    assert.equal(row.status, 'merged', JSON.stringify(report.results));
    assert.equal(merges.length, 1);
    assert.equal(merges[0].sha, head);
    if (state === 'seal_drained') {
      const evidence = JSON.parse(fs.readFileSync('artifacts/sync-canary-evidence.json', 'utf8'));
      const promotion = await dispatchCanaryPromotion({ report, evidence, expectedCanaries: [repository],
        withRetry: async fn => fn(github), context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {} },
        core: { notice() {}, summary: { addRaw() { return this; }, async write() {} } } });
      assert.equal(promotion.status, 'dispatched');
      assert.equal(dispatches.length, 1);
      assert.equal(dispatches[0].inputs.phase, 'promote');
      assert.ok(summaries.includes('canaries: red=0 review_blocked=0 stale=0 refresh_dispatched=0 held_plan=none drainable=0\n'));
      return;
    }
    assert.equal(dispatches.length, 0);
    assert.equal(updates.length, 0);
    assert.equal(report.canary_refresh.stale, 0);
    assert.equal(report.canary_refresh.refresh_dispatched, 0);
    assert.ok(summaries.includes('canaries: red=0 review_blocked=0 stale=0 refresh_dispatched=0 held_plan=none drainable=0\n'));
    return;
  }
  if (state === 'checks_failed') {
    assert.equal(row.status, 'checks_failed');
    assert.equal(row.delivery_disposition, overlappingBlockers ? 'review-blocked' : 'repo-local-failure');
    assert.equal(updates.length, 0);
    assert.equal(dispatches.length, 1);
    assert.equal(merges.length, 0, 'a refresh must not bypass overlapping consumer blockers');
    return;
  }
  assert.equal(row.status, 'stable_base_refresh_required', JSON.stringify(report.results));
  assert.equal(row.next_command, 'rerun-after-maint-68-canary-refresh');
  assert.equal(row.refresh_reason, state);
  assert.equal(dispatches.length, 1);
  assert.equal(report.canary_refresh.refresh_dispatched, 1);
  assert.equal(require('../consumer_sync/sync_pr_merge_contract').candidateRefreshDecision({ report }).eligible,
    false, 'legacy workflow refresh must not duplicate the executor dispatch for missing siblings');
  assert.equal(updates.length, 1);
  assert.equal(candidate.head.sha, head);
  assert.ok(summaries.some((line) => line ===
    `canaries: red=${Number(state === 'checks_failed')} ` +
    `review_blocked=${Number(state === 'review_blocked')} ` +
    `stale=${Number(state === 'stale')} refresh_dispatched=1 held_plan=${plan} drainable=0\n`));
}

test('actual executor routes missing qualified Guard to recovery without merge or source refresh', t =>
  assertExecutorCanaryRefresh(t, 'aged_green', { guardRecovery: true }));
test('actual executor inspects unqualified raw Guard success with Gate-only protection', t =>
  assertExecutorCanaryRefresh(t, 'aged_green', { guardRecovery: 'unqualified' }));
test('actual executor preserves actionable repeated-cancellation refusal in its handoff', t =>
  assertExecutorCanaryRefresh(t, 'aged_green', { guardRecovery: 'refused' }));

for (const state of ['behind', 'checks_failed', 'review_blocked', 'stale']) {
  test(`executor refreshes a ${state} stable canary before early exits and preserves the head`,
    async (t) => assertExecutorCanaryRefresh(t, state));
  test(`executor retains ${state} canary counts in logs, summary and report after refresh refusal`,
    async (t) => assertExecutorCanaryRefresh(t, state, { refreshDispatchStatus: 403 }));
}

for (const refreshDispatchStatus of [undefined, 403]) {
  test(`executor reports overlapping red, review and stale blockers after refresh ${refreshDispatchStatus ? 'refusal' : 'dispatch'}`,
    async (t) => assertExecutorCanaryRefresh(t, 'checks_failed', {
      overlappingBlockers: true, refreshDispatchStatus,
    }));
}

for (const state of ['seal_never_staging', 'seal_never_real_failure', 'seal_never_rerun_refused', 'seal_already_rerun_refused', 'seal_mismatch', 'seal_real_failure', 'seal_already_current', 'seal_already_delivery', 'seal_already_behind', 'seal_already_green', 'seal_already_422', 'seal_already_404', 'seal_review_settled', 'seal_review_wait', 'seal_review_threads', 'seal_drained']) {
  test(`seal recovery ${state} preserves real check blockers`, async (t) => assertExecutorCanaryRefresh(t, state));
}

test('kept product edits do not block integration staging', async (t) =>
  assertExecutorCanaryRefresh(t, 'preseal_gate', { keptProductEdit: true }));

test('kept product edits do not block sealing after reviewer settlement', async (t) =>
  assertExecutorCanaryRefresh(t, 'seal_review_settled', { keptProductEdit: true }));

test('kept product edits do not block final promotion', async (t) =>
  assertExecutorCanaryRefresh(t, 'aged_green', { keptProductEdit: true }));

test('exact pre-seal Gate failure advances only to the existing seal lifecycle', async (t) =>
  assertExecutorCanaryRefresh(t, 'preseal_gate'));

test('branch-protected gate-summary and legacy Gate failure share the pre-seal hold', async (t) =>
  assertExecutorCanaryRefresh(t, 'preseal_gate_dual'));

test('executor merges a green mergeable seven-hour canary without refreshing',
  async (t) => assertExecutorCanaryRefresh(t, 'aged_green'));

test('distinct held plans share one full candidate-set dispatch for the main SHA', async () => {
  const api = refreshHarness();
  const rows = ['plan-A', 'plan-B', 'plan-A', 'plan-B'].map((plan_id, index) =>
    refreshCanary({ repo: `Repo${index}`, plan_id, check_status: 'checks_failed' }));
  const result = await refreshStableCanaries({ ...api, canaries: rows });
  assert.equal(api.dispatches.length, 1);
  assert.equal(result.refresh_dispatched, 1);
  assert.deepEqual(result.held_plans, ['plan-A', 'plan-B']);
});

test('an untrusted marker cannot suppress upstream routing', async () => {
  const api = refreshHarness({ existing: [{ user: { login: 'someone-else' },
    body: '<!-- maint71-canary-upstream:stranske/Ready:PRRT_4026 -->' }] });
  await refreshStableCanaries({ ...api, canaries: [refreshCanary({ active_review_thread_count: 1,
    threads: [{ id: 'PRRT_4026', path: 'scripts/shared.js', isResolved: false, isOutdated: false,
      comments: { nodes: [{ url: 'https://github.com/stranske/Ready/pull/12#discussion_r4026' }] } }],
  })] });
  assert.equal(api.comments.length, 1);
});

test('Maint 68 verified unchanged-tree run resets producer observation without changing lifecycle', async () => {
  const execFile = require('node:util').promisify(require('node:child_process').execFile);
  const workflow = fs.readFileSync(path.join(__dirname, '../../workflows/maint-68-sync-consumer-repos.yml'), 'utf8');
  const start = workflow.indexOf('          desired_tree_hash=$(git write-tree)');
  const end = workflow.indexOf('          elif [ -n "$existing_pr" ]', start);
  assert.ok(start >= 0 && end > start);
  const script = `set -eu
    git() { echo tree; }
    date() { echo 2026-10-17T12:00:00Z; }
    existing_pr=12 existing_refreshable=true existing_base=base base_sha=base
    existing_tree=tree existing_verified=true existing_lifecycle_initialized=true
    existing_head=unchanged head_observed_sha=unchanged head_observed_at=2026-10-17T05:00:00Z
    delivery_state=sealed review_started_at=prior sealed_at=prior sealed_head_sha=unchanged
    ${workflow.slice(start, end)}
    fi
    echo "RESULT:$head_observed_sha:$head_observed_at:$delivery_state:$sealed_at:$matching_existing"
  `;
  const { stdout: output } = await execFile('bash', ['-c', script], {
    encoding: 'utf8', env: { ...process.env, FORCE: 'false' },
  });
  assert.match(output, /RESULT:unchanged:2026-10-17T12:00:00Z:sealed:prior:true/);
  const { stdout: forcedOutput } = await execFile('bash', ['-c', script], {
    encoding: 'utf8', env: { ...process.env, FORCE: 'true' },
  });
  assert.match(forcedOutput, /RESULT:unchanged:2026-10-17T05:00:00Z:sealed:prior:false/,
    'force must leave matching_existing false so the signed payload is regenerated');
});

test('native proof comments are read from the consumer while independent proof comments stay in Workflows', () => {
  const consumer = { owner: 'stranske', repo: 'Ready' };
  const source = { owner: 'stranske', repo: 'Workflows' };
  assert.deepEqual(acceptanceCommentLocation({ acceptance_mode: 'native-conversation-disposition' }, consumer, source), consumer);
  assert.deepEqual(acceptanceCommentLocation({ acceptance_mode: 'independent-verification' }, consumer, source), source);
});

test('failed reviewer retry is exact-head, terminal-only, once per binding and request-only', async (t) => {
  const request = { schema: 'maint71-review-reassessment/v1',
    repository: 'stranske/Ready', pr: 592, head_sha: 'a'.repeat(40),
    thread_id: 'PRRT_retry', plan_id: 'plan-1', generation: 'gen-1',
    source_commit: 'b'.repeat(40), originating_reviewer: 'codex' };
  const record = { schema: 'sync-pr-delivery-record/v1', repository: request.repository,
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    plan_id: request.plan_id, generation: request.generation, desired_tree_hash: 'tree-1',
    source_commit: request.source_commit, head_observed_sha: request.head_sha,
    head_observed_at: '2026-09-24T22:00:00Z',
    lease_expires_at: '2099-01-01T00:00:00Z' };
  const canonical = JSON.stringify(request);
  const prior = { fullDatabaseId: '12', author: { login: 'stranske' },
    createdAt: '2026-09-24T22:00:00Z',
    body: '<!-- maint71-review-reassessment:v1 ' + canonical + ' -->' };
  const nodes = [{ fullDatabaseId: '11', author: { login: 'chatgpt-codex-connector' },
    body: 'Preserve required evidence' }, prior];
  const failedRow = '| 📝 **Code Review** | ⚠️ **Failed** <relative-time datetime="2026-09-24T22:01:00Z">2026-09-24T22:01:00Z</relative-time> | `aaaaaaa` | Manual request |';
  const summary = { user: { login: 'chatgpt-codex-connector[bot]' },
    updated_at: '2026-09-24T22:01:01Z',
    body: '<!-- codex-pull-request-review-summary -->\n| Review | Status | Commit | Review trigger |\n| --- | --- | --- | --- |\n' + failedRow };
  let summaries = [summary], resolvedSha = request.head_sha, posts = 0;
  let paginationRace = false, siblingComplete = true, commitRace = '';
  const pr = { state: 'open', draft: false, auto_merge: null,
    user: { login: 'stranske-automation-bot' },
    head: { ref: 'sync/workflows-candidate', sha: request.head_sha },
    body: '<!-- sync-pr-delivery-record:v1 ' + JSON.stringify(record) + ' -->' };
  const github = { paginate: async () => {
    if (paginationRace) pr.head.sha = 'c'.repeat(40);
    return structuredClone(summaries);
  }, rest: {
    users: { getAuthenticated: async () => ({ data: { login: 'stranske' } }) },
    pulls: {
      get: async () => ({ data: pr }),
      createReplyForReviewComment: async ({ body }) => {
        posts++;
        const posted = { id: 13, body, created_at: '2026-09-24T22:02:00Z',
          html_url: 'https://github.com/stranske/Ready/pull/592#discussion_r13',
          user: { login: 'stranske' } };
        nodes.push({ fullDatabaseId: '13', author: posted.user, body,
          createdAt: posted.created_at, url: posted.html_url });
        return { data: posted };
      },
    },
    issues: { listComments: () => {} },
    repos: { getCommit: async () => {
      if (commitRace === 'edited-completion') summary.body = summary.body.replace('Failed', 'Completed');
      if (commitRace === 'posted-completion') summaries.push({
        user: { login: 'chatgpt-codex-connector' }, created_at: '2026-09-24T22:01:30Z',
        body: "Codex Review: Didn't find any major issues." });
      return { data: { sha: resolvedSha } };
    } },
  }, graphql: async () => ({ repository: { pullRequest: { reviewThreads: {
    pageInfo: { hasNextPage: false }, nodes: [{ id: request.thread_id,
      isResolved: false, isOutdated: false,
      comments: { pageInfo: { hasNextPage: false }, nodes } }, {
        id: 'PRRT_sibling', isResolved: false, isOutdated: false,
        comments: { pageInfo: { hasNextPage: !siblingComplete }, nodes: [] },
      }],
  } } } }) };
  const args = { context: { eventName: 'repository_dispatch', ref: 'refs/heads/main',
    payload: { action: 'maint71-review-reassessment' }, actor: 'stranske' },
    withRetry: (fn) => fn(github),
    rawRequest: JSON.stringify({ ...request, request_stage: 'retry' }),
    registeredRepos: [request.repository],
    policyPath: path.join(__dirname, '..', '..', '..', 'config', 'consumer_sync_review_policy.json') };
  const temporaryPolicy = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-retry-transport-'));
  t.after(() => fs.rmSync(temporaryPolicy, { recursive: true, force: true }));
  const policy = JSON.parse(fs.readFileSync(args.policyPath, 'utf8'));
  const codexProfile = policy.reviewers.find((item) => item.id === 'codex');
  codexProfile.reassessment_task_transport = 'pr-conversation';
  codexProfile.reassessment_task_comment = '@codex please answer this specific finding';
  args.policyPath = path.join(temporaryPolicy, 'policy.json');
  fs.writeFileSync(args.policyPath, JSON.stringify(policy));
  for (const defect of ['missing-summary', 'duplicate-summary', 'forged-summary', 'pending',
    'completed', 'wrong-head', 'ambiguous-commit', 'stale-failure', 'future-failure',
    'stale-update', 'multiple-rows', 'missing-prior', 'duplicate-prior', 'changed-head',
    'subsequent-completion', 'explicit-acceptance', 'explicit-rejection',
    'partial-sibling', 'indented-running-row', 'pagination-head-race',
    'edited-completion', 'posted-completion']) {
    const savedBody = summary.body, savedUpdate = summary.updated_at;
    summaries = [summary]; resolvedSha = request.head_sha;
    if (defect === 'missing-summary') summaries = [];
    if (defect === 'duplicate-summary') summaries.push({ ...summary });
    if (defect === 'forged-summary') summary.user.login = 'untrusted';
    if (defect === 'pending') summary.body = savedBody.replace('Failed', 'Running');
    if (defect === 'completed') summary.body = savedBody.replace('Failed', 'Completed');
    if (defect === 'wrong-head') summary.body = savedBody.replace('aaaaaaa', 'ccccccc');
    if (defect === 'ambiguous-commit') resolvedSha = 'c'.repeat(40);
    if (defect === 'stale-failure') summary.body = savedBody.replaceAll('22:01:00', '21:59:00');
    if (defect === 'future-failure') summary.body = savedBody.replaceAll('2026-09-24', '2099-09-24');
    if (defect === 'stale-update') summary.updated_at = '2026-09-24T22:00:30Z';
    if (defect === 'multiple-rows') summary.body += '\n' + failedRow;
    if (defect === 'missing-prior') nodes.pop();
    if (defect === 'duplicate-prior') nodes.push({ ...prior });
    if (defect === 'changed-head') pr.head.sha = 'c'.repeat(40);
    if (defect === 'subsequent-completion') summaries.push({
      user: { login: 'chatgpt-codex-connector' }, created_at: '2026-09-24T22:01:30Z',
      body: "Codex Review: Didn't find any major issues." });
    if (['explicit-acceptance', 'explicit-rejection'].includes(defect)) nodes.push({
      fullDatabaseId: '14', author: { login: 'chatgpt-codex-connector' },
      createdAt: '2026-09-24T22:01:30Z', commit: { oid: request.head_sha },
      body: defect === 'explicit-acceptance'
        ? `ACCEPT <!-- sync-review-accepted:${request.head_sha} -->` : 'REJECT: still invalid',
    });
    if (defect === 'partial-sibling') siblingComplete = false;
    if (defect === 'indented-running-row') summary.body += '\n  | Code Review | Running | `aaaaaaa` | Manual request |';
    if (defect === 'pagination-head-race') paginationRace = true;
    if (['edited-completion', 'posted-completion'].includes(defect)) commitRace = defect;
    await assert.rejects(runReviewReassessment(args), /retry|delivery changed/i, defect);
    assert.equal(posts, 0, defect);
    summary.body = savedBody; summary.updated_at = savedUpdate;
    summary.user.login = 'chatgpt-codex-connector[bot]'; pr.head.sha = request.head_sha;
    paginationRace = false; siblingComplete = true; commitRace = '';
    if (['explicit-acceptance', 'explicit-rejection'].includes(defect)) nodes.pop();
    if (defect === 'missing-prior') nodes.push(prior);
    if (defect === 'duplicate-prior') nodes.pop();
  }
  for (const body of ['I cannot ACCEPT or REJECT this yet',
    '> Reply ACCEPT or REJECT in this thread',
    `The request asks for <!-- sync-review-accepted:${request.head_sha} -->`]) {
    summaries = [summary]; resolvedSha = request.head_sha;
    nodes.push({ fullDatabaseId: '14', author: { login: 'chatgpt-codex-connector' },
      createdAt: '2026-09-24T22:01:30Z', commit: { oid: request.head_sha }, body });
    const permitted = await runReviewReassessment(args);
    assert.equal(permitted.status, 'review_blocked_reassessment_requested', body);
    assert.equal(posts, 1, body);
    // Reset the independent fixture; each scenario starts without a retry marker.
    nodes.pop(); nodes.pop(); posts = 0;
  }
  summaries = [summary]; resolvedSha = request.head_sha;
  const first = await runReviewReassessment(args);
  assert.equal(first.status, 'review_blocked_reassessment_requested');
  assert.equal(first.task_status, undefined, 'retry must skip the initial conversation transport');
  assert.equal(posts, 1);
  assert.match(nodes.at(-1).body, /maint71-review-retry:v1/);
  assert.match(nodes.at(-1).body, /No unrelated edits, resolution or merge actions/);
  summaries = []; // Recovery must reuse the durable request after summary updates.
  const second = await runReviewReassessment(args);
  assert.equal(second.status, 'review_blocked_reassessment_reused');
  assert.equal(posts, 1);
});


test('behind leased dev-tool delivery routes to producer before branch update', () => {
  const context = {
    owner: 'stranske', repo: 'Ready', pr: 591,
    branch: 'deps/sync-dev-versions-1234', delivery_lane: 'dev-tool-sync',
    head_sha: 'a'.repeat(40), plan_id: 'plan-1',
    source_commit: 'b'.repeat(40), delivery_generation: 'generation-1',
  };
  assert.deepEqual(devToolBaseRefreshResult(context), {
    ...context, delivery_disposition: 'awaiting-base-refresh',
    blocker_owner: 'maint-52', next_command: 'dispatch-maint-52-scoped',
    status: 'dev_tool_base_refresh_required',
  });
  assert.equal(devToolBaseRefreshResult({ ...context, delivery_lane: 'sync' }), null);
  const source = fs.readFileSync(path.join(__dirname, '..', 'consumer_sync', 'maint71_merge_sync_prs.js'), 'utf8');
  assert.match(source, /if \(devToolRefresh\) \{\s*results\.push\(devToolRefresh\);\s*continue;\s*\}\s*await withRetry\(\(client\) => client\.rest\.pulls\.updateBranch/s);
});

test('review reassessment parser accepts only exact versioned identities', () => {
  const request = {
    schema: 'maint71-review-reassessment/v1', repository: 'stranske/Ready', pr: 592,
    head_sha: 'a'.repeat(40), thread_id: 'PRRT_test', plan_id: 'plan-1',
    generation: 'gen-1', source_commit: 'b'.repeat(40),
    originating_reviewer: 'codex',
  };
  assert.deepEqual(parseReviewReassessmentRequest(JSON.stringify(request)), request);
  assert.throws(() => parseReviewReassessmentRequest(JSON.stringify({ ...request, extra: true })),
    /missing or extra fields/);
  assert.throws(() => parseReviewReassessmentRequest(JSON.stringify({ ...request, head_sha: 'bad' })),
    /invalid identity/);
  assert.throws(() => parseReviewReassessmentRequest(JSON.stringify({ ...request, request_stage: 'unknown' })),
    /invalid identity/);
});

test('source-owned reviewer reassessment supports stable generated lanes without merge authority', async () => {
  const request = {
    schema: 'maint71-review-reassessment/v1', repository: 'stranske/Ready', pr: 592,
    head_sha: 'a'.repeat(40), thread_id: 'PRRT_test', plan_id: 'plan-1',
    generation: 'gen-1', source_commit: 'b'.repeat(40),
    originating_reviewer: 'codex',
  };
  const record = {
    schema: 'sync-pr-delivery-record/v1', repository: request.repository,
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    plan_id: request.plan_id, generation: request.generation,
    desired_tree_hash: 'tree-1',
    source_commit: request.source_commit, head_observed_sha: request.head_sha,
    head_observed_at: '2026-09-24T22:00:00Z',
    lease_expires_at: '2099-01-01T00:00:00Z',
  };
  const pr = {
    state: 'open', draft: false, auto_merge: null,
    user: { login: 'stranske-automation-bot' },
    head: { ref: 'deps/sync-dev-versions-test', sha: request.head_sha },
    body: `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->`,
  };
  const thread = {
    id: request.thread_id, isResolved: false, isOutdated: false,
    comments: { pageInfo: { hasNextPage: false }, nodes: [
      { fullDatabaseId: '4294967297', author: { login: 'chatgpt-codex-connector[bot]' }, body: 'Please fix' },
    ] },
  };
  const comments = [];
  const tasks = [];
  let taskPosts = 0;
  let posts = 0;
  let merges = 0;
  let resolutions = 0;
  const github = {
    paginate: async () => tasks,
    rest: {
      pulls: {
        get: async () => ({ data: pr }),
        merge: async () => { merges++; },
        createReplyForReviewComment: async ({ body, comment_id }) => {
          assert.equal(comment_id, thread.comments.nodes[0].fullDatabaseId);
          posts++;
          const comment = { id: posts, body, created_at: '2026-09-24T22:00:00Z',
            html_url: `https://github.com/stranske/Ready/pull/592#discussion_r${posts}`,
            user: { login: 'stranske' } };
          comments.push(comment);
          return { data: comment };
        },
      },
      users: { getAuthenticated: async () => ({ data: { login: 'stranske' } }) },
      issues: {
        listComments: async () => { throw new Error('must inspect the original thread'); },
        createComment: async ({ body }) => {
          taskPosts++;
          const task = { id: taskPosts, body, created_at: '2026-09-24T22:02:00Z',
            html_url: `https://github.com/stranske/Ready/pull/592#issuecomment-${taskPosts}`,
            user: { login: 'stranske' } };
          tasks.push(task);
          return { data: task };
        },
      },
    },
    graphql: async (query) => {
      if (/\bmutation\b/.test(query)) resolutions++;
      return { repository: { pullRequest: {
        reviewThreads: { pageInfo: { hasNextPage: false }, nodes: [{
          ...thread, comments: { ...thread.comments, nodes: [
            ...thread.comments.nodes,
            ...comments.map((comment) => ({
              fullDatabaseId: String(comment.id), body: comment.body, author: comment.user,
              createdAt: comment.created_at, url: comment.html_url,
            })),
          ] },
        }] },
      } } };
    },
  };
  const args = { context: { eventName: 'repository_dispatch', ref: 'refs/heads/main',
    payload: { action: 'maint71-review-reassessment' }, actor: 'stranske' },
    withRetry: (fn) => fn(github), rawRequest: JSON.stringify(request),
    registeredRepos: [request.repository],
    policyPath: path.join(__dirname, '..', '..', '..', 'config', 'consumer_sync_review_policy.json') };
  const first = await runReviewReassessment(args);
  assert.equal(first.status, 'review_blocked_reassessment_requested');
  assert.equal(first.request_url, comments[0].html_url);
  assert.match(comments[0].body, /@codex please reassess this specific finding/);
  assert.match(comments[0].body, /PRRT_test/);
  assert.match(comments[0].body,
    new RegExp(`<!-- sync-review-accepted:${request.head_sha} -->`));
  const second = await runReviewReassessment(args);
  assert.equal(second.status, 'review_blocked_reassessment_reused');
  assert.equal(second.writer, 'stranske');
  assert.equal(posts, 1);
  assert.equal(taskPosts, 0, 'default reassessment cannot dispatch a top-level task');
  const reordered = Object.fromEntries(Object.entries(request).reverse());
  const reorderedRetry = await runReviewReassessment({
    ...args, rawRequest: JSON.stringify(reordered),
  });
  assert.equal(reorderedRetry.status, 'review_blocked_reassessment_reused');
  assert.equal(posts, 1, 'field ordering must not bypass idempotency');
  const originalGraphql = github.graphql;
  let raceReads = 0;
  github.graphql = async (query) => {
    const result = await originalGraphql(query);
    if (++raceReads === 1) {
      result.repository.pullRequest.reviewThreads.nodes[0].comments.nodes =
        [...thread.comments.nodes];
    }
    return result;
  };
  const racedRetry = await runReviewReassessment(args);
  assert.equal(racedRetry.status, 'review_blocked_reassessment_reused');
  assert.equal(posts, 1, 'a request appearing on the second read must suppress POST');
  github.graphql = originalGraphql;
  for (const branch of ['sync/workflows-candidate', 'sync/workflows-delivery']) {
    pr.head.ref = branch;
    comments.length = 0;
    const postsBeforeBranch = posts;
    const workflowSync = await runReviewReassessment(args);
    assert.equal(workflowSync.status, 'review_blocked_reassessment_requested');
    assert.equal(posts, postsBeforeBranch + 1);
    assert.equal(comments.length, 1);
    assert.match(comments[0].body, /@codex please reassess this specific finding/);
    assert.equal(merges, 0);
    assert.equal(resolutions, 0);
  }
  pr.head.ref = 'sync/workflows-untrusted';
  await assert.rejects(runReviewReassessment(args), /delivery changed or lease is invalid/);
  pr.head.ref = 'deps/sync-dev-versions-test';
  pr.head.sha = 'c'.repeat(40);
  await assert.rejects(runReviewReassessment(args), /delivery changed or lease is invalid/);
  pr.head.sha = request.head_sha;
  pr.body = `<!-- sync-pr-delivery-record:v1 ${JSON.stringify({
    ...record, plan_id: 'other-plan',
  })} -->`;
  await assert.rejects(runReviewReassessment(args), /delivery changed or lease is invalid/);
  pr.body = `<!-- sync-pr-delivery-record:v1 ${JSON.stringify({
    ...record, lease_expires_at: '2000-01-01T00:00:00Z',
  })} -->`;
  await assert.rejects(runReviewReassessment(args), /delivery changed or lease is invalid/);
  pr.body = `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->`;
  await assert.rejects(runReviewReassessment({
    ...args,
    rawRequest: JSON.stringify({ ...request, thread_id: 'PRRT_missing' }),
  }), /absent or incomplete/);
  thread.comments.nodes[0].author.login = 'coderabbitai[bot]';
  await assert.rejects(runReviewReassessment(args), /origin does not match/);
  thread.comments.nodes[0].author.login = 'chatgpt-codex-connector[bot]';
  thread.isResolved = true;
  await assert.rejects(runReviewReassessment(args), /absent or incomplete/);
  thread.isResolved = false;
  const originalId = thread.comments.nodes[0].fullDatabaseId;
  delete thread.comments.nodes[0].fullDatabaseId;
  comments.length = 0;
  await assert.rejects(runReviewReassessment(args), /verified original comment ID/);
  thread.comments.nodes[0].fullDatabaseId = '9007199254740993';
  await runReviewReassessment(args);
  assert.match(comments[0].body, /No unrelated edits/);
  thread.comments.nodes[0].fullDatabaseId = originalId;
  comments[0].user.login = 'untrusted';
  await runReviewReassessment(args);
  assert.equal(posts, 5, 'an untrusted marker is not a prior request');
  const dispositionArgs = { ...args,
    rawRequest: JSON.stringify({ ...request, request_stage: 'disposition' }) };
  await assert.rejects(runReviewReassessment(dispositionArgs), /completed originating review/);
  const completed = { fullDatabaseId: '9000000001',
    author: { login: 'chatgpt-codex-connector' },
    commit: { oid: request.head_sha }, createdAt: '2026-09-24T22:01:00Z',
    body: "Codex Review: Didn't find any major issues.",
    url: 'https://github.com/stranske/Ready/pull/592#discussion_r9000000001' };
  thread.comments.nodes.push(completed);
  completed.commit.oid = 'c'.repeat(40);
  await assert.rejects(runReviewReassessment(dispositionArgs), /completed originating review/);
  completed.commit.oid = request.head_sha;
  completed.author.login = 'coderabbitai';
  await assert.rejects(runReviewReassessment(dispositionArgs), /completed originating review/);
  completed.author.login = 'chatgpt-codex-connector';
  let siblingTruncated = true;
  github.graphql = async (query) => {
    const result = await originalGraphql(query);
    const nodes = result.repository.pullRequest.reviewThreads.nodes;
    nodes[0].comments.nodes = nodes[0].comments.nodes.filter((item) =>
      item.fullDatabaseId !== completed.fullDatabaseId);
    nodes.push({ id: 'PRRT_sibling', isResolved: false, isOutdated: false,
      comments: { pageInfo: { hasNextPage: siblingTruncated }, nodes: [completed] } });
    return result;
  };
  await assert.rejects(runReviewReassessment(dispositionArgs), /inventory is incomplete/);
  siblingTruncated = false;
  const disposition = await runReviewReassessment(dispositionArgs);
  assert.equal(disposition.status, 'review_blocked_reassessment_requested');
  assert.match(comments.at(-1).body, /@codex address that feedback/);
  assert.match(comments.at(-1).body, /disposition-only task/);
  assert.match(comments.at(-1).body, /maint71-review-disposition:v1/);
  assert.equal(disposition.task_status, 'disposition_task_requested');
  assert.equal(taskPosts, 1);
  assert.match(tasks[0].body, /^@codex answer this specific finding on exact head/);
  assert.match(tasks[0].body, /maint71-disposition-task:v1 [a-f0-9]{64}/);
  assert.doesNotMatch(tasks[0].body, /review/i, 'cloud task entry must not repeat review-command text');
  assert.match(tasks[0].body, /A top-level answer cannot authorize disposition/);
  assert.ok(tasks[0].body.includes(comments.at(-1).html_url));
  const postsAfterDisposition = posts;
  const reusedTask = await runReviewReassessment(dispositionArgs);
  assert.equal(posts, postsAfterDisposition, 'disposition stage is independently idempotent');
  assert.equal(taskPosts, 1, 'already-posted inline request reuses the task bridge');
  assert.equal(reusedTask.task_status, 'disposition_task_reused');
  tasks[0].user = { login: 'untrusted' };
  await runReviewReassessment(dispositionArgs);
  assert.equal(taskPosts, 2, 'forged marker cannot suppress authenticated task');
  assert.equal(posts, postsAfterDisposition, 'bridge recovery never reposts inline request');
  tasks.push({ ...tasks[1], id: 100 });
  await assert.rejects(runReviewReassessment(dispositionArgs), /Duplicate bound disposition task/);
  tasks.pop();
  const originalPaginate = github.paginate;
  github.paginate = async () => null;
  await assert.rejects(runReviewReassessment(dispositionArgs), /task inventory is incomplete/);
  github.paginate = originalPaginate;
  tasks.length = 0;
  const tasksBeforeRace = taskPosts;
  github.paginate = async () => {
    pr.head.sha = 'e'.repeat(40);
    return [];
  };
  await assert.rejects(runReviewReassessment(dispositionArgs), /delivery changed or lease is invalid/);
  assert.equal(taskPosts, tasksBeforeRace, 'head changed during task inventory must prevent POST');
  pr.head.sha = request.head_sha;
  github.paginate = originalPaginate;
  const siblingGraphql = github.graphql;
  let bridgeReads = 0;
  github.graphql = async (query) => {
    const result = await siblingGraphql(query);
    if (++bridgeReads === 3) {
      const currentThread = result.repository.pullRequest.reviewThreads.nodes[0];
      currentThread.comments.nodes = currentThread.comments.nodes.filter((item) =>
        !String(item.body).includes('maint71-review-disposition:v1'));
    }
    return result;
  };
  await assert.rejects(runReviewReassessment(dispositionArgs), /in-thread disposition request changed/);
  assert.equal(taskPosts, tasksBeforeRace, 'deleted bound request must prevent task POST');
  github.graphql = siblingGraphql;
  const originalCreateTask = github.rest.issues.createComment;
  let uncertainTaskPosts = 0;
  github.rest.issues.createComment = async () => {
    uncertainTaskPosts++;
    throw new Error('connection reset after task write');
  };
  await assert.rejects(runReviewReassessment(dispositionArgs), /task POST uncertain/);
  assert.equal(uncertainTaskPosts, 1, 'ambiguous task POST must not be retried');
  github.rest.issues.createComment = originalCreateTask;
  github.graphql = originalGraphql;
  thread.comments.nodes.pop();
  comments.length = 0;
  await runReviewReassessment(args);
  github.paginate = async () => [...tasks, { user: { login: completed.author.login },
    body: `${completed.body}\n\n**Reviewed commit:** \`${request.head_sha.slice(0, 10)}\``,
    created_at: completed.createdAt }];
  github.rest.repos = { getCommit: async () => ({ data: { sha: 'c'.repeat(40) } }) };
  await assert.rejects(runReviewReassessment(dispositionArgs), /completed originating review/);
  github.rest.repos.getCommit = async () => ({ data: { sha: request.head_sha } });
  const topLevel = await runReviewReassessment(dispositionArgs);
  assert.equal(topLevel.status, 'review_blocked_reassessment_requested');
  github.paginate = async () => [];
  comments.length = 0;
  github.rest.pulls.createReplyForReviewComment = async () => {
    posts++;
    throw new Error('connection reset after write');
  };
  await assert.rejects(runReviewReassessment(args), /POST uncertain; inspect exact marker/);
  await assert.rejects(runReviewReassessment({ ...args,
    context: { ...args.context, ref: 'refs/heads/untrusted' } }), /trusted main-branch/);
  assert.equal(merges, 0, 'request-only reassessment must never merge');
  assert.equal(resolutions, 0, 'request-only reassessment must never resolve a thread');
});

test('exact-head reviewer request is durable, trusted, and idempotent', async () => {
  const headSha = 'd'.repeat(40);
  const record = {
    schema: 'sync-pr-delivery-record/v1',
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    plan_id: `sha256:${'a'.repeat(64)}`, generation: 'gen-1',
    repository: 'stranske/Ready', desired_tree_hash: 'tree',
    source_commit: 'c'.repeat(40), head_observed_sha: headSha,
    head_observed_at: '2026-09-24T00:00:00Z',
    lease_expires_at: '2099-01-01T00:00:00Z', delivery_state: 'staging',
  };
  const pr = { number: 10, head: { sha: headSha } };
  const comments = [];
  let posts = 0;
  const github = { rest: {
    users: { getAuthenticated: async () => ({ data: { login: 'stranske' } }) },
    pulls: { get: async () => ({ data: {
      state: 'open', draft: false, auto_merge: null, head: { sha: headSha },
      body: `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->`,
    } }) },
    issues: {
      listComments: async () => ({ data: comments }),
      createComment: async ({ body }) => {
        posts++;
        const comment = { id: posts, body, created_at: '2026-09-24T01:00:00Z',
          user: { login: 'stranske' } };
        comments.push(comment);
        return { data: comment };
      },
    },
  } };
  const args = { owner: 'stranske', repo: 'Ready', pr, record,
    reviewerProfiles: [{ id: 'codex', request_comment: '@codex review' }],
    trustedActors: ['stranske'], withRetry: (fn) => fn(github) };
  const first = await ensureExactHeadReviewRequest(args);
  assert.equal(first.reused, false);
  assert.equal(first.requestedAt, '2026-09-24T01:00:00Z');
  assert.equal(first.draft, false);
  assert.equal(first.autoMerge, false);
  assert.match(comments[0].body, /@codex review/);
  assert.match(comments[0].body, new RegExp(headSha));
  const retry = await ensureExactHeadReviewRequest(args);
  assert.equal(retry.reused, true);
  assert.equal(retry.id, first.id);
  assert.equal(posts, 1);
  let readinessReads = 0;
  github.rest.pulls.get = async () => ({ data: {
    state: 'open', draft: ++readinessReads > 1,
    auto_merge: readinessReads > 1 ? { enabled_at: '2026-09-24T01:00:00Z' } : null,
    head: { sha: headSha },
    body: `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->`,
  } });
  const unready = await ensureExactHeadReviewRequest({ ...args, allowUnready: true });
  assert.equal(readinessReads, 2, 'readiness must be rechecked after comment pagination');
  assert.equal(unready.draft, true);
  assert.equal(unready.autoMerge, true);
  readinessReads = 0;
  github.rest.pulls.get = async () => ({ data: {
    state: 'open', draft: false, auto_merge: null,
    head: { sha: ++readinessReads > 1 ? 'rotated-head' : headSha },
    body: `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->`,
  } });
  await assert.rejects(ensureExactHeadReviewRequest({ ...args, allowUnready: true }),
    /changed before exact-head/);
  github.rest.pulls.get = async () => ({ data: {
    state: 'open', draft: false, auto_merge: null, head: { sha: headSha },
    body: `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->`,
  } });
  comments[0].user.login = 'untrusted';
  await ensureExactHeadReviewRequest(args);
  assert.equal(posts, 2, 'a forged marker must not authorize review settlement');
  comments[1].body = comments[1].body.replace('@codex review', 'review not requested');
  await ensureExactHeadReviewRequest(args);
  assert.equal(posts, 3, 'a marker without the configured request command must not count');
  github.rest.issues.listComments = async () => ({ data: null });
  await assert.rejects(ensureExactHeadReviewRequest(args), /Incomplete review-request comments/);
  github.rest.issues.listComments = async () => ({ data: comments });
  pr.head.sha = 'e'.repeat(40);
  await assert.rejects(ensureExactHeadReviewRequest(args), /changed before exact-head/);
});

test('review-thread evidence fails closed on missing, partial, or paginated responses', () => {
  const complete = {
    pageInfo: { hasNextPage: false },
    nodes: [{ isResolved: true, isOutdated: false }],
  };
  assert.equal(hasCompleteReviewThreadEvidence(complete), true);
  assert.equal(hasCompleteReviewThreadEvidence(null), false);
  assert.equal(hasCompleteReviewThreadEvidence({ ...complete, nodes: null }), false);
  assert.equal(hasCompleteReviewThreadEvidence({ ...complete, pageInfo: null }), false);
  assert.equal(hasCompleteReviewThreadEvidence({ ...complete, pageInfo: { hasNextPage: true } }), false);
  assert.equal(hasCompleteReviewThreadEvidence({ ...complete, nodes: [{}] }), false);
});

test('review GraphQL reads rotate separately while mutations remain owner-pinned', () => {
  const source = fs.readFileSync(path.join(__dirname, '..', 'consumer_sync', 'maint71_merge_sync_prs.js'), 'utf8');
  // Mutations stay on the owner-pinned client; REST reads may be answered by the Workflows App
  // through createAppReadRouter, whose behaviour is pinned in maint71-app-read-router.test.js.
  assert.match(source, /const ownerWithRetry = \(fn, options = \{\}\) => retryHelpers\.withRetry/);
  assert.equal(source.split('createAppReadRouter({ ownerWithRetry, ' + 'appClient: appReadClient })').length - 1, 1);
  assert.match(source, /task: 'maint71-review-thread-read'/);
  assert.match(source, /preferredSource: 'SERVICE_BOT_PAT'/);
  assert.match(source, /rateResource: 'graphql'/);
  assert.match(source, /const data = await withReviewReadRetry\(\(client\) => client\.graphql\(/);
  assert.match(source, /withRetry: withReviewReadRetry,/);
  assert.match(source, /if \(reviewerEvidence\.truncated\) \{/);
  assert.match(source, /reason: 'reviewer_evidence_incomplete'/);
  assert.doesNotMatch(source, /await github\.graphql\(/);
  assert.match(source, /reason: 'review_thread_query_incomplete'/);
  assert.match(source, /sha: pr\.head\.sha/);
});

async function reportSelection(t, { syncHash, withRecord,
  repository = 'stranske/Travel-Plan-Permission', sourceCommit = 'c'.repeat(40),
  expectedSourceCommit = '', planId = `sha256:${'a'.repeat(64)}`,
  expectedPlanId = planId, headSha = 'd'.repeat(40), refreshRuns = null }) {
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-selection-'));
  t.after(() => fs.rmSync(tempDir, { recursive: true, force: true }));
  const reportPath = path.join(tempDir, 'report.json');
  const observedAt = new Date().toISOString();
  const metadata = {
    schema: 'workflows-consumer-sync-pr/v1', consumer_repo: repository,
    plan_id: planId, plan_scope: 'full',
    source_commit: sourceCommit, source_sha: sourceCommit,
    template_hash: 'candidate-generation', sync_phase: 'canary',
  };
  const record = {
    schema: 'sync-pr-delivery-record/v1',
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    plan_id: metadata.plan_id, generation: 'record-generation', repository,
    desired_tree_hash: 'tree-abc', source_commit: sourceCommit,
    head_observed_sha: headSha, head_observed_at: observedAt,
    lease_expires_at: '2099-08-14T00:00:00Z', predecessor_prs: [], successor_prs: [],
  };
  const candidate = {
    number: 1480, title: 'chore: sync workflow templates',
    body: `<!-- workflows-consumer-sync:v1 ${JSON.stringify(metadata)} -->` +
      (withRecord ? `\n<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->` : ''),
    created_at: observedAt, updated_at: observedAt, state: 'open',
    base: { ref: 'main' }, head: { ref: 'sync/workflows-candidate', sha: headSha },
    user: { login: 'stranske' },
  };
  // Expose read methods only: an unexpected mutation fails the test.
  const github = {
    paginate: async (_method, params) => params.state === 'open'
      && `${params.owner}/${params.repo}` === repository ? [candidate] : [],
    rest: {
      pulls: { list: async () => ({ data: [candidate] }), get: async () => ({ data: candidate }) },
      git: { getCommit: async () => ({ data: { tree: { sha: 'tree-abc' } } }) },
      ...(refreshRuns ? { actions: { listWorkflowRuns: async () => ({ data: { workflow_runs: refreshRuns } }) } } : {}),
    },
  };
  const logs = [];
  const failures = [];
  const warnings = [];
  t.mock.method(console, 'log', (...args) => logs.push(args.join(' ')));
  const retryHelpers = require('../github-api-with-retry.js');
  t.mock.method(retryHelpers, 'createTokenAwareRetry', async () => null);
  const core = {
    notice: () => {}, warning: (message) => warnings.push(message),
    setFailed: (message) => failures.push(message),
    summary: { addRaw: () => ({ write: async () => {} }) },
  };
  const env = {
    REGISTERED_REPOS_INPUT: repository, REPOS_INPUT: repository,
    CLEANUP_BRANCHES_INPUT: 'false', DRY_RUN_INPUT: 'true', AUTO_MERGE_INPUT: 'false',
    ACTIVE_SYNC_HASH_INPUT: syncHash, SYNC_HASH_INPUT: '',
    EXPECTED_PLAN_ID_INPUT: expectedSourceCommit ? expectedPlanId : '',
    EXPECTED_PLAN_SCOPE_INPUT: expectedSourceCommit ? 'full' : '',
    EXPECTED_SCOPE_BASE_SHA_INPUT: '', EXPECTED_SOURCE_COMMIT_INPUT: expectedSourceCommit,
    OWNER_PR_PAT: 'test-owner-token', TRUSTED_SYNC_ACTORS: 'stranske',
    SYNC_PR_MERGE_REPORT_JSON: reportPath,
  };
  const originalEnv = Object.fromEntries(Object.keys(env).map((key) => [key, process.env[key]]));
  const originalCwd = process.cwd();
  try {
    Object.assign(process.env, env);
    process.chdir(tempDir);
    await run({
      github, core,
      context: { eventName: 'workflow_dispatch',
        repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
        runId: 71, runNumber: 71, workflow: 'Maint 71',
        ref: 'refs/heads/main', sha: sourceCommit },
    });
    assert.deepEqual(failures, []);
    assert.deepEqual(warnings, []);
    return { report: JSON.parse(fs.readFileSync(reportPath, 'utf8')), logs: logs.join('\n'), candidate };
  } finally {
    process.chdir(originalCwd);
    for (const [key, value] of Object.entries(originalEnv)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  }
}

test('Maint 71 reports no_active_sync_pr when a valid candidate does not match the active hash', async (t) => {
  const { report, logs } = await reportSelection(t, { syncHash: 'expected-hash', withRecord: true });
  assert.equal(report.results.length, 1);
  const row = report.results[0];
  assert.equal(row.status, 'target_missing');
  assert.equal(row.delivery_reason, 'no_active_sync_pr');
  assert.equal(row.expected_branch, 'sync/workflows-expected-hash');
  assert.equal(row.active_sync_hash, 'expected-hash');
  assert.equal(row.open_sync_prs[0].number, 1480);
  assert.match(logs, /no_active_sync_pr \(expected sync\/workflows-expected-hash, active hash 'expected-hash'\)/);
  assert.doesNotMatch(logs, /missing_delivery_record/);
  assert.deepEqual(report.handoff_records, []);
});

test('Maint 71 reports missing_delivery_record for a selected candidate with no record', async (t) => {
  const { report, logs } = await reportSelection(t, { syncHash: '', withRecord: false });
  assert.equal(report.results.length, 1);
  assert.equal(report.results[0].status, 'delivery_contract_blocked');
  assert.equal(report.results[0].pr, 1480);
  assert.equal(report.results[0].delivery_reason, 'missing_delivery_record');
  assert.match(logs, /Delivery contract blocks merge: missing_delivery_record/);
  assert.doesNotMatch(logs, /no_active_sync_pr/);
  assert.deepEqual(report.handoff_records, []);
});

test('Maint 71 empty-hash dispatch still selects a candidate with a valid delivery record', async (t) => {
  const { report, logs } = await reportSelection(t, { syncHash: '', withRecord: true });
  assert.equal(report.results.length, 1);
  assert.equal(report.results[0].status, 'review_window_pending');
  assert.equal(report.results[0].pr, 1480);
  assert.doesNotMatch(JSON.stringify(report), /no_active_sync_pr|missing_delivery_record/);
  assert.doesNotMatch(logs, /no_active_sync_pr|missing_delivery_record/);
});

test('Maint 71 admits all three campaign-bound canaries to review after exact-plan source recovery', async t => {
  const campaignSource = 'e'.repeat(40);
  const { canaries } = require('../../../config/consumer_sync_canaries.json');
  assert.equal(canaries.length, 3);
  const blockedResults = [], nativeCandidates = new Map();
  for (const { repo: repository } of canaries) {
    const options = { syncHash: 'candidate', withRecord: true, repository,
      expectedSourceCommit: campaignSource };
    const blocked = await reportSelection(t, options);
    const row = blocked.report.results.find(result => `${result.owner}/${result.repo}` === repository);
    assert.equal(row.status, 'delivery_contract_blocked', repository);
    assert.equal(row.delivery_reason, 'candidate_immutable_identity_mismatch');
    assert.equal(row.next_command, 'refresh-candidate-from-exact-plan');
    assert.deepEqual(row.refresh_plan, { plan_id: `sha256:${'a'.repeat(64)}`,
      plan_scope: 'full', scope_base_sha: '', source_commit: campaignSource });
    blockedResults.push(row);
    const candidate = blocked.candidate;
    candidate.draft = false;
    candidate.head.repo = { full_name: repository };
    candidate.base.repo = { full_name: repository, default_branch: 'main' };
    nativeCandidates.set(repository, candidate);
  }

  const expectedCanaries = canaries.map(({ repo }) => repo);
  const dispatches = [];
  const github = { rest: {
    pulls: {
      get: async ({ owner, repo }) => ({ data: nativeCandidates.get(`${owner}/${repo}`) }),
      list: async ({ owner, repo }) => ({ data: [nativeCandidates.get(`${owner}/${repo}`)] }),
    },
    repos: {
      getContent: async () => ({ data: {
        content: Buffer.from(JSON.stringify({ canaries })).toString('base64'),
      } }),
      getCommit: async ({ owner, repo, ref }) => {
        if (repo === 'Workflows') {
          return { data: { sha: ref === 'main' ? 'f'.repeat(40) : ref } };
        }
        const candidate = nativeCandidates.get(`${owner}/${repo}`);
        return { data: { sha: ref === 'main' ? 'c'.repeat(40) : candidate.head.sha,
          commit: { verification: { verified: true, reason: 'valid' },
            message: `Consumer-sync plan ID: ${blockedResults[0].refresh_plan.plan_id}\n`
              + 'Plan scope: full\nScope base SHA: full\nSource commit: ' + 'c'.repeat(40) } } };
      },
    },
    actions: {
      listWorkflowRuns: async () => ({ data: { workflow_runs: [] } }),
      createWorkflowDispatch: async args => { dispatches.push(args); return { status: 204 }; },
    },
  } };
  const report = { inputs: { sync_hash: 'candidate', cleanup_branches: false }, results: blockedResults };
  assert.equal(require('../consumer_sync/sync_pr_merge_contract').candidateRefreshDecision({ report }).eligible, true);
  const { dispatchCandidateRefreshFromReport } = require('../consumer_sync/maint71_merge_sync_prs');
  await dispatchCandidateRefreshFromReport({ report, withRetry: fn => fn(github), expectedCanaries,
    trustedActors: ['stranske'], context: { repo: { owner: 'stranske', repo: 'Workflows' },
      payload: { repository: { default_branch: 'main' } } },
    core: { notice() {}, summary: { addRaw() { return this; }, async write() {} } } });
  assert.equal(dispatches.length, 1);
  const { inputs } = dispatches[0];
  assert.equal(inputs.scope_head_sha, campaignSource);
  assert.equal(inputs.expected_plan_id, blockedResults[0].refresh_plan.plan_id);
  assert.equal(inputs.delivery_scope, 'full');
  assert.deepEqual(inputs.repos.split(',').sort(), [...expectedCanaries].sort());
  assert.match(inputs.refresh_key, /^[a-f0-9]{64}$/);
  assert.deepEqual(report.canary_refresh, { refresh_dispatched: 1, drainable: 3,
    held_plans: [inputs.expected_plan_id] });

  // Replacing the source alone must not admit a delivery from a different plan.
  // Model a new native head for each refreshed canary, independent of its source.
  for (const repository of inputs.repos.split(',')) {
    const row = blockedResults.find(result => `${result.owner}/${result.repo}` === repository);
    const refreshedHead = String(expectedCanaries.indexOf(repository) + 1).repeat(40);
    const options = { syncHash: 'candidate', withRecord: true, repository,
      expectedSourceCommit: campaignSource, sourceCommit: inputs.scope_head_sha,
      expectedPlanId: inputs.expected_plan_id, headSha: refreshedHead };
    const wrongPlan = await reportSelection(t, { ...options, planId: `sha256:${'b'.repeat(64)}` });
    const refused = wrongPlan.report.results.find(result => `${result.owner}/${result.repo}` === repository);
    assert.equal(refused.status, 'delivery_plan_handoff', repository);
    assert.equal(refused.delivery_reason, 'plan_mismatch');
    assert.equal(refused.next_command, 'resume-owning-plan');
    assert.equal(refused.expected_plan_id, inputs.expected_plan_id);
    assert.equal(refused.observed_plan_id, `sha256:${'b'.repeat(64)}`);
    assert.equal(refused.source_commit, campaignSource);
    assert.equal(refused.review_state, 'not-applicable');
    assert.equal(refused.head_sha, refreshedHead);

    const recovered = await reportSelection(t, { ...options, planId: inputs.expected_plan_id });
    const reviewed = recovered.report.results.find(result => `${result.owner}/${result.repo}` === repository);
    assert.equal(reviewed.status, 'review_window_pending', repository);
    assert.equal(`${reviewed.owner}/${reviewed.repo}`, repository);
    assert.equal(reviewed.source_commit, row.refresh_plan.source_commit);
    assert.equal(reviewed.plan_id, inputs.expected_plan_id);
    assert.equal(reviewed.plan_scope, 'full');
    assert.equal(reviewed.head_sha, refreshedHead);
    assert.notEqual(reviewed.head_sha, row.head_sha);
    assert.doesNotMatch(JSON.stringify(recovered.report), /candidate_immutable_identity_mismatch/);
  }
});


test('initial reviewer conversation task recovers an unanswered inline request once without merge authority', async () => {
  const request = { schema: 'maint71-review-reassessment/v1', repository: 'stranske/Ready', pr: 592,
    head_sha: 'a'.repeat(40), thread_id: 'PRRT_conversation', plan_id: 'plan-1',
    generation: 'gen-1', source_commit: 'b'.repeat(40), originating_reviewer: 'coderabbit' };
  const record = { schema: 'sync-pr-delivery-record/v1', repository: request.repository,
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836', plan_id: request.plan_id,
    generation: request.generation, source_commit: request.source_commit, desired_tree_hash: 'tree-1',
    lease_expires_at: '2099-01-01T00:00:00Z' };
  const prior = { fullDatabaseId: '22', author: { login: 'stranske' },
    createdAt: '2026-10-11T22:00:00Z', url: 'https://github.com/stranske/Ready/pull/592#discussion_r22',
    body: '<!-- maint71-review-reassessment:v1 ' + JSON.stringify(request) + ' -->' };
  const thread = { id: request.thread_id, isResolved: false, isOutdated: false,
    comments: { pageInfo: { hasNextPage: false }, nodes: [
      { fullDatabaseId: '21', author: { login: 'coderabbitai' }, body: 'Check the dependency group',
        commit: { oid: request.head_sha } }, prior] } };
  const pr = { state: 'open', draft: false, auto_merge: null, user: { login: 'stranske-automation-bot' },
    head: { ref: 'deps/sync-dev-versions-test', sha: request.head_sha },
    body: '<!-- sync-pr-delivery-record:v1 ' + JSON.stringify(record) + ' -->' };
  const tasks = [];
  let posts = 0, race = false, answerRace = false, pages = 0;
  const github = { paginate: async () => {
    if ((race || answerRace) && ++pages === 2) {
      if (race) pr.head.sha = 'c'.repeat(40);
      if (answerRace) thread.comments.nodes.push({ fullDatabaseId: '24', author: { login: 'coderabbitai' },
        createdAt: '2026-10-14T00:02:00Z', url: 'https://github.com/stranske/Ready/pull/592#discussion_r24',
        body: 'REJECT: evidence remains incomplete', commit: { oid: request.head_sha } });
    }
    return structuredClone(tasks);
  }, rest: {
    users: { getAuthenticated: async () => ({ data: { login: 'stranske' } }) },
    pulls: { get: async () => ({ data: structuredClone(pr) }),
      createReplyForReviewComment: async () => { throw new Error('must reuse the existing inline authority'); },
      merge: async () => { throw new Error('request-only task cannot merge'); } },
    issues: { createComment: async ({ body }) => {
      posts++;
      const item = { id: 100 + posts, user: { login: 'stranske' }, body,
        created_at: '2026-10-14T00:00:00Z',
        html_url: 'https://github.com/stranske/Ready/pull/592#issuecomment-' + (100 + posts) };
      tasks.push(item); return { data: item };
    } },
  }, graphql: async (query) => {
    assert.doesNotMatch(query, /resolveReviewThread/);
    return { repository: { pullRequest: { reviewThreads: {
      pageInfo: { hasNextPage: false }, nodes: [structuredClone(thread)] } } } };
  } };
  const args = { context: { eventName: 'repository_dispatch', ref: 'refs/heads/main', actor: 'stranske',
    payload: { action: 'maint71-review-reassessment' } }, withRetry: async (fn) => fn(github),
    rawRequest: JSON.stringify(request), registeredRepos: [request.repository],
    policyPath: path.join(__dirname, '../../../config/consumer_sync_review_policy.json') };
  const first = await runReviewReassessment(args);
  assert.equal(first.task_status, 'reassessment_task_requested');
  assert.equal(posts, 1);
  assert.match(tasks[0].body, /@coderabbitai please answer this specific finding/);
  assert.match(tasks[0].body, /discussion_r22/);
  assert.match(tasks[0].body, /No file edits/);
  assert.doesNotMatch(tasks[0].body, /full review/);
  const again = await runReviewReassessment(args);
  assert.equal(again.task_status, 'reassessment_task_reused');
  assert.equal(posts, 1);
  pr.head.sha = 'c'.repeat(40);
  await assert.rejects(runReviewReassessment(args), /delivery changed or lease is invalid/);
  pr.head.sha = request.head_sha;
  pr.body = '<!-- sync-pr-delivery-record:v1 ' + JSON.stringify({ ...record,
    lease_expires_at: '2000-01-01T00:00:00Z' }) + ' -->';
  await assert.rejects(runReviewReassessment(args), /delivery changed or lease is invalid/);
  pr.body = '<!-- sync-pr-delivery-record:v1 ' + JSON.stringify(record) + ' -->';
  tasks.length = 0;
  const answered = { fullDatabaseId: '23', author: { login: 'coderabbitai' },
    createdAt: '2026-10-14T00:01:00Z', url: 'https://github.com/stranske/Ready/pull/592#discussion_r23',
    body: `ACCEPT <!-- sync-review-accepted:${request.head_sha} -->`, commit: { oid: request.head_sha } };
  thread.comments.nodes.push(answered);
  const suppressed = await runReviewReassessment(args);
  assert.equal(suppressed.task_status, 'reassessment_task_suppressed_reviewer_answered');
  assert.equal(posts, 1, 'an exact-head originating reviewer answer suppresses task POST');
  thread.comments.nodes.pop();
  for (const control of [
    { ...answered, body: `> ACCEPT <!-- sync-review-accepted:${request.head_sha} -->` },
    { ...answered, author: { login: 'other-reviewer' } },
    { ...answered, createdAt: '2026-10-11T21:00:00Z' },
    { ...answered, commit: { oid: 'c'.repeat(40) } },
  ]) {
    tasks.length = 0;
    thread.comments.nodes.push(control);
    const delivered = await runReviewReassessment(args);
    assert.equal(delivered.task_status, 'reassessment_task_requested');
    thread.comments.nodes.pop();
  }
  tasks.length = 0; answerRace = true; pages = 0;
  const racedAnswer = await runReviewReassessment(args);
  assert.equal(racedAnswer.task_status, 'reassessment_task_suppressed_reviewer_answered');
  assert.equal(posts, 5, 'a response discovered during task pagination suppresses POST');
  thread.comments.nodes.pop(); answerRace = false;
  tasks.length = 0; race = true; pages = 0;
  await assert.rejects(runReviewReassessment(args), /delivery changed or lease is invalid/);
  assert.equal(posts, 5, 'changed head during task discovery must suppress POST');
});

test('native conversation task marker is consumable by the consumer-bound verifier and REJECT reuses it', async () => {
  const { validateNativeConversationDisposition } = require('../consumer_sync/maint71_finding_verification');
  const request = { schema: 'maint71-review-reassessment/v1', repository: 'stranske/Ready', pr: 9,
    head_sha: 'a'.repeat(40), thread_id: 'PRRT_native_e2e', plan_id: 'plan', generation: 'gen',
    source_commit: 'b'.repeat(40), originating_reviewer: 'coderabbit', request_stage: 'conversation-disposition' };
  const record = { schema: 'sync-pr-delivery-record/v1', repository: request.repository,
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836', plan_id: 'plan', generation: 'gen',
    source_commit: request.source_commit, desired_tree_hash: 'tree', lease_expires_at: '2099-01-01T00:00:00Z' };
  const origin = { fullDatabaseId: '41', author: { login: 'coderabbitai' }, body: 'Native finding', commit: { oid: request.head_sha } };
  // A v1 task from the same finding is historical evidence, not a reusable v2 task.
  const nodes = [origin], tasks = [{ id: 40, user: { login: 'stranske' }, author: { login: 'stranske' },
    body: '<!-- maint71-native-conversation-disposition:v1 ' + 'f'.repeat(64) + ' -->',
    created_at: '2026-10-14T02:59:00Z', createdAt: '2026-10-14T02:59:00Z',
    html_url: 'https://github.com/stranske/Ready/pull/9#issuecomment-40' }]; let replies = 0, taskPosts = 0, commentReads = [];
  const pr = { state: 'open', draft: false, auto_merge: null, user: { login: 'stranske-automation-bot' },
    head: { ref: 'sync/workflows-candidate', sha: request.head_sha }, body: `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->` };
  const github = { paginate: async () => structuredClone(tasks), rest: {
    users: { getAuthenticated: async () => ({ data: { login: 'stranske' } }) },
    pulls: { get: async () => ({ data: structuredClone(pr) }), createReplyForReviewComment: async ({ body }) => {
      replies++; const item = { id: 42, fullDatabaseId: '42', author: { login: 'stranske' }, user: { login: 'stranske' }, body,
        createdAt: '2026-10-14T03:00:00Z', created_at: '2026-10-14T03:00:00Z', url: 'https://api.github.com/repos/stranske/Ready/pulls/comments/42', html_url: 'https://github.com/stranske/Ready/pull/9#discussion_r42' };
      nodes.push({ ...item, url: item.html_url }); return { data: item };
    } },
    issues: { createComment: async ({ body }) => { taskPosts++; const item = { id: 43, user: { login: 'stranske' }, author: { login: 'stranske' }, body,
      created_at: '2026-10-14T03:01:00Z', createdAt: '2026-10-14T03:01:00Z', html_url: 'https://github.com/stranske/Ready/pull/9#issuecomment-43' }; tasks.push(item); return { data: item }; },
      getComment: async ({ owner, repo }) => { commentReads.push(`${owner}/${repo}`); return { data: {} }; } },
  }, graphql: async () => ({ repository: { pullRequest: { reviewThreads: { pageInfo: { hasNextPage: false }, nodes: [{ id: request.thread_id, isResolved: false, isOutdated: false, comments: { pageInfo: { hasNextPage: false }, nodes: structuredClone(nodes) } }] } } } }) };
  const policyPath = path.join(os.tmpdir(), `native-policy-${Date.now()}.json`); const policy = JSON.parse(fs.readFileSync(path.join(__dirname, '../../../config/consumer_sync_review_policy.json'), 'utf8')); fs.writeFileSync(policyPath, JSON.stringify(policy));
  const args = { context: { eventName: 'repository_dispatch', ref: 'refs/heads/main', actor: 'stranske', payload: { action: 'maint71-review-reassessment' } }, withRetry: (fn) => fn(github), rawRequest: JSON.stringify(request), registeredRepos: [request.repository], policyPath };
  const result = await runReviewReassessment(args); assert.equal(replies, 1); assert.equal(taskPosts, 1);
  const v2Task = tasks.find((item) => /maint71-native-conversation-disposition:v2 [a-f0-9]{64}/.test(item.body));
  assert.ok(v2Task, 'a v1 task cannot satisfy a v2 request');
  assert.match(v2Task.body, /ordinary PR conversation reply is sufficient; an inline reply is not required/);
  assert.match(v2Task.body, /If the finding is not satisfied, reply with that exact @stranske line followed by standalone REJECT and concrete evidence; do not include an acceptance token or protocol marker/);
  assert.match(v2Task.body, /exactly equal to @stranske/);
  const marker = v2Task.body.match(/<!-- maint71-native-conversation-disposition:v2 [a-f0-9]{64} -->/)[0];
  const answer = { user: { login: 'coderabbitai' }, html_url: 'https://github.com/stranske/Ready/pull/9#issuecomment-44', created_at: '2026-10-14T03:02:00Z', body: `@stranske\nACCEPT\n<!-- sync-review-accepted:${request.head_sha} -->\n${marker}` };
  const verify = validateNativeConversationDisposition({ proof: { ...request, reviewer_acceptance_url: answer.html_url }, record,
    thread: { isResolved: false, comments: { nodes } }, threads: { pageInfo: { hasNextPage: false }, nodes: [{ comments: { pageInfo: { hasNextPage: false }, nodes } }] }, comment: answer, policy, reviewerProfiles: policy.reviewers, topLevelComments: { complete: true, nodes: tasks }, now: Date.parse('2026-10-14T03:03:00Z') });
  assert.equal(verify.ok, true); tasks.push({ user: { login: 'coderabbitai' }, author: { login: 'coderabbitai' }, body: `REJECT\n${marker}`, created_at: '2026-10-14T03:02:30Z' });
  await runReviewReassessment(args); assert.equal(taskPosts, 1); assert.equal(replies, 1); assert.equal(result.task_status, 'native-conversation-disposition_task_requested'); assert.deepEqual(commentReads, []); fs.rmSync(policyPath, { force: true });
});

function producerRun(overrides = {}) {
  return { id: 4068, event: 'workflow_dispatch', head_branch: 'main', head_sha: 'a'.repeat(40),
    display_title: `Maint 68 canary full source=${'a'.repeat(40)} candidates=stranske/Ready,stranske/Template dry=false`,
    status: 'completed', conclusion: 'success', created_at: new Date(refreshNow).toISOString(),
    ...overrides };
}

for (const [reason, change] of [
  ['red', { check_status: 'checks_failed' }],
  ['review-blocked', { active_review_thread_count: 1 }],
  ['stale', { mergeable_state: 'dirty', head_observed_at: '2026-10-17T05:00:00Z' }],
]) {
  test(`${reason} canary with unchanged digest refreshes exactly once per payload and head`, async () => {
    let runs = [producerRun()];
    const api = refreshHarness({ actions: {
      listWorkflowRuns: async () => ({ data: { workflow_runs: runs } }),
    } });
    const canary = refreshCanary({ ...change, refresh_state: await readCanaryRefreshState(api) });
    const refresh = () => refreshStableCanaries({ ...api, canaries: [canary] });
    assert.equal((await refresh()).refresh_dispatched, 1);
    const key = api.dispatches[0].inputs.refresh_key;
    runs = [producerRun({ id: 4069, status: 'queued', conclusion: null,
      display_title: `${producerRun().display_title} drift=${key}` }), ...runs];
    assert.equal((await refresh()).refresh_dispatched, 0, 'active writer debounces recovery');
    runs[0] = { ...runs[0], status: 'completed', conclusion: 'success' };
    assert.equal((await refresh()).refresh_dispatched, 0, 'successful recovery is consumed for this head');
    assert.equal(api.dispatches.length, 1);
    runs.unshift(producerRun({ id: 4070 }));
    assert.equal((await refresh()).refresh_dispatched, 0,
      'another same-payload producer cannot erase this head recovery receipt');
    canary.head_sha = 'd'.repeat(40);
    assert.equal((await refresh()).refresh_dispatched, 1, 'new head re-arms recovery');
  });
}

for (const [reason, change] of [
  ['behind', { mergeable_state: 'behind' }],
  ['checks_failed', { check_status: 'checks_failed' }],
  ['review_blocked', { active_review_thread_count: 1 }],
  ['stale', { mergeable_state: 'dirty', head_observed_at: '2026-10-17T05:00:00Z' }],
]) {
  test(`consumed sibling recovery does not hide a new ${reason} canary in the same plan`, async () => {
    let runs = [producerRun()];
    const api = refreshHarness({ actions: {
      listWorkflowRuns: async () => ({ data: { workflow_runs: runs } }),
    } });
    const consumed = refreshCanary(change);
    const sibling = refreshCanary({ ...change, repo: 'Template', pr: 13, head_sha: 'd'.repeat(40) });
    const refresh = (canaries) => refreshStableCanaries({ ...api, canaries });
    assert.equal((await refresh([consumed])).refresh_dispatched, 1);
    runs.unshift(producerRun({ id: 4069,
      display_title: `${producerRun().display_title} drift=${api.dispatches[0].inputs.refresh_key}` }));
    assert.equal((await refresh([consumed])).refresh_dispatched, 0);

    const result = await refresh([consumed, sibling]);
    assert.equal(result.refresh_dispatched, 1, `missing sibling refresh dispatch: ${reason}`);
    assert.equal(api.dispatches.length, 2, 'one additional dispatch for the plan');
    const key = api.dispatches[1].inputs.refresh_key;
    assert.notEqual(key, api.dispatches[0].inputs.refresh_key);
    assert.deepEqual(result.held_plans, [consumed.plan_id]);
    assert.match(api.notices.at(-1), new RegExp(`stranske/Template:${reason}`));

    runs.unshift(producerRun({ id: 4070, status: 'queued', conclusion: null,
      display_title: `${producerRun().display_title} drift=${key}` }));
    assert.equal((await refresh([consumed, sibling])).refresh_dispatched, 0,
      'an active writer still holds both recovery keys');
    runs[0] = { ...runs[0], status: 'completed', conclusion: 'success' };
    assert.equal((await refresh([consumed, sibling])).refresh_dispatched, 0,
      'both successful recovery keys remain consumed');
    assert.equal(api.dispatches.length, 2);
    assert.deepEqual(api.failures, []);
  });
}

test('new main SHA dispatches exactly once across held plans and subsequent observations', async () => {
  let runs = [producerRun({ head_sha: 'b'.repeat(40),
    display_title: producerRun().display_title.replace('a'.repeat(40), 'b'.repeat(40)) })];
  const api = refreshHarness({ actions: {
    listWorkflowRuns: async () => ({ data: { workflow_runs: runs } }),
  } });
  const canaries = [refreshCanary({ check_status: 'checks_failed' }),
    refreshCanary({ repo: 'Template', plan_id: 'another-plan', check_status: 'checks_failed' })];
  await refreshStableCanaries({ ...api, canaries });
  assert.equal(api.dispatches.length, 1);
  assert.equal(api.dispatches[0].inputs.scope_head_sha, 'a'.repeat(40));
  runs = [producerRun({ status: 'queued', conclusion: null }), ...runs];
  await refreshStableCanaries({ ...api, canaries });
  assert.equal(api.dispatches.length, 1, 'in-flight same-SHA run must debounce the next observer');
});

test('refresh identity includes the sorted candidate set, scope, source, branch and dry-run state', () => {
  const decide = (runs) => canaryRefreshDecision({ runs, sha: 'a'.repeat(40),
    candidates: ['stranske/Template', 'stranske/Ready'], now: refreshNow });
  assert.equal(decide([producerRun()]).eligible, false);
  assert.equal(decide([producerRun({ display_title: producerRun().display_title.replace(
    'stranske/Ready,stranske/Template', 'stranske/Template,stranske/Ready') })]).eligible, false);
  // A no-filter producer uses the configured set at the exact source SHA.
  assert.equal(decide([producerRun({ display_title: producerRun().display_title.replace(
    'stranske/Ready,stranske/Template', '*') })]).eligible, false);
  for (const run of [
    producerRun({ display_title: producerRun().display_title.replace(',stranske/Template', '') }),
    producerRun({ display_title: producerRun().display_title.replace('canary full', 'canary source-delta') }),
    producerRun({ display_title: producerRun().display_title.replace('dry=false', 'dry=true') }),
    producerRun({ display_title: producerRun().display_title.replace('a'.repeat(40), 'b'.repeat(40)) }),
    producerRun({ head_branch: 'feature' }),
  ]) assert.equal(decide([run]).eligible, true, run.display_title);
  assert.equal(decide([producerRun({ created_at: '2020-01-01T00:00:00Z' })]).eligible, false,
    'successful immutable evidence must not expire into another refresh');
  const failure = producerRun({ conclusion: 'failure',
    created_at: new Date(refreshNow - CANARY_REFRESH_DEBOUNCE_MS).toISOString() });
  assert.equal(decide([failure]).eligible, true);
  failure.created_at = new Date(refreshNow - CANARY_REFRESH_DEBOUNCE_MS + 1).toISOString();
  assert.equal(decide([failure]).eligible, false);
});

test('later same-payload success closes an older cancelled refresh window', () => {
  const drift = 'ab'.repeat(32);
  const candidates = ['stranske/Ready', 'stranske/Template'];
  const sha = 'a'.repeat(40);
  const now = Date.parse('2026-11-06T12:54:41Z');
  const cancelled = producerRun({ id: 42220291945, conclusion: 'cancelled',
    created_at: '2026-11-06T12:46:55Z', run_started_at: '2026-11-06T12:46:55Z',
    updated_at: '2026-11-06T12:47:30Z' });
  const success = producerRun({ id: 42220562715, created_at: '2026-11-06T12:49:03Z',
    run_started_at: '2026-11-06T12:49:03Z' });
  const held = canaryRefreshDecision({ runs: [cancelled], sha, candidates, driftKey: drift, now });
  assert.equal(held.eligible, false);
  assert.equal(held.state, 'cancelled');
  const released = canaryRefreshDecision({ runs: [success, cancelled], sha, candidates, driftKey: drift, now });
  assert.equal(released.eligible, true, 'older cancellation must not skip a recovery after delivery');
  assert.equal(released.state, 'unseen');
  assert.equal(released.producer_succeeded, false, 'unkeyed success does not consume the new recovery key');
  const plain = canaryRefreshDecision({ runs: [success, cancelled], sha, candidates, now });
  assert.equal(plain.eligible, false);
  assert.equal(plain.state, 'success');
  const newerCancel = producerRun({ id: 99, conclusion: 'cancelled',
    created_at: '2026-11-06T12:53:00Z', run_started_at: '2026-11-06T12:53:00Z' });
  const stillHeld = canaryRefreshDecision({ runs: [newerCancel, success], sha, candidates, driftKey: drift, now });
  assert.equal(stillHeld.eligible, false);
  assert.equal(stillHeld.state, 'cancelled');
  const preAuthFailure = producerRun({ id: 42239701776, conclusion: 'failure', refresh_not_started: true,
    created_at: '2026-11-06T15:05:00Z', run_started_at: '2026-11-06T15:05:00Z',
    updated_at: '2026-11-06T15:05:20Z' });
  const afterRateLimit = Date.parse('2026-11-06T15:06:00Z');
  const releasedFailure = canaryRefreshDecision({
    runs: [preAuthFailure, success, cancelled], sha, candidates, driftKey: drift, now: afterRateLimit,
  });
  assert.equal(releasedFailure.eligible, true);
  assert.equal(releasedFailure.state, 'unseen');
  const wroteThenFailed = { ...preAuthFailure, refresh_not_started: false };
  const heldFailure = canaryRefreshDecision({
    runs: [wroteThenFailed, success], sha, candidates, driftKey: drift, now: afterRateLimit,
  });
  assert.equal(heldFailure.eligible, false);
  assert.equal(heldFailure.state, 'failure');
});

test('reader admits a new drift key after delivery when a skipped guard success follows an older cancel', async () => {
  const sha = 'a'.repeat(40);
  const deliveredDrift = 'cd'.repeat(32);
  const recoveryDrift = 'ab'.repeat(32);
  const now = Date.parse('2026-11-06T14:25:41Z');
  const title = (extra = '') => 'Maint 68 canary full ' +
    `source=${sha} candidates=stranske/Ready,stranske/Template dry=false${extra} guard=delivery-v1`;
  const cancelled = producerRun({ id: 42220291945, conclusion: 'cancelled', display_title: title(),
    created_at: '2026-11-06T12:46:55Z', run_started_at: '2026-11-06T12:46:55Z',
    updated_at: '2026-11-06T12:47:30Z' });
  const delivered = producerRun({ id: 42220562715, display_title: title(),
    created_at: '2026-11-06T12:49:03Z', run_started_at: '2026-11-06T12:49:03Z',
    updated_at: '2026-11-06T12:52:36Z' });
  const skipped = producerRun({ id: 42233656300, display_title: title(` drift=${deliveredDrift}`),
    created_at: '2026-11-06T14:24:38Z', run_started_at: '2026-11-06T14:24:38Z',
    updated_at: '2026-11-06T14:25:41Z' });
  const authorize = { 42220562715: 'success', 42233656300: 'skipped', 99: 'success' };
  const read = (driftKey, extra = []) => readCanaryRefreshState({
    ...refreshHarness(), driftKey, now, sourceSha: sha,
    withRetry: async fn => fn({ rest: {
      repos: {
        getCommit: async () => ({ data: { sha } }),
        getContent: async () => ({ data: { content: Buffer.from(JSON.stringify({
          canaries: ['stranske/Ready', 'stranske/Template'].map(repo => ({ repo })),
        })).toString('base64') } }),
      },
      pulls: { list: async () => ({ data: [] }) },
      actions: { listWorkflowRuns: async ({ status, page }) => ({ data: {
        workflow_runs: status ? [] : page === 1 ? [skipped, delivered, cancelled, ...extra] : [],
      } }) },
    }, paginate: async (_method, params) => [{ steps: [{
      name: 'Authorize canary payload mutation', conclusion: authorize[params.run_id] || 'skipped',
    }] }] }),
  });
  const released = await read(recoveryDrift);
  assert.equal(released.state, 'unseen');
  assert.equal(released.eligible, true, 'older cancellation must not skip after an authorized delivery');
  assert.equal(released.producer_succeeded, false);
  const sameSkippedKey = await read(deliveredDrift);
  assert.equal(sameSkippedKey.eligible, true, 'a guard success that never authorized is not a delivery receipt');
  assert.equal(sameSkippedKey.producer_succeeded, false);
  const newerCancel = producerRun({ id: 99, conclusion: 'cancelled', display_title: title(),
    created_at: '2026-11-06T14:26:00Z', run_started_at: '2026-11-06T14:26:00Z',
    updated_at: '2026-11-06T14:26:10Z' });
  const held = await read(recoveryDrift, [newerCancel]);
  assert.equal(held.eligible, false);
  assert.equal(held.state, 'cancelled');
});

test('pre-authorization rate-limit failure and empty-job cancel do not hold the refresh window', async () => {
  const sha = 'a'.repeat(40);
  const recoveryDrift = 'ab'.repeat(32);
  const now = Date.parse('2026-11-06T15:10:00Z');
  const title = (extra = '') => 'Maint 68 canary full ' +
    `source=${sha} candidates=stranske/Ready,stranske/Template dry=false${extra} guard=delivery-v1`;
  const cancelled = producerRun({ id: 42220291945, conclusion: 'cancelled', display_title: title(),
    created_at: '2026-11-06T12:46:55Z', run_started_at: '2026-11-06T12:46:55Z',
    updated_at: '2026-11-06T12:48:57Z' });
  const delivered = producerRun({ id: 42220562715, display_title: title(),
    created_at: '2026-11-06T12:49:03Z', run_started_at: '2026-11-06T12:49:03Z',
    updated_at: '2026-11-06T12:52:36Z' });
  const rateLimited = producerRun({ id: 42239701776, conclusion: 'failure', display_title: title(),
    created_at: '2026-11-06T15:05:00Z', run_started_at: '2026-11-06T15:05:00Z',
    updated_at: '2026-11-06T15:05:20Z' });
  const jobsFor = {
    42220291945: [],
    42220562715: [{ steps: [{ name: 'Authorize canary payload mutation', conclusion: 'success' }] }],
    42239701776: [{ name: 'Prepare sync from manifest', steps: [
      { name: 'Check content refresh guard', conclusion: 'failure' },
      { name: 'Authorize canary payload mutation', conclusion: 'skipped' },
    ] }],
  };
  const read = (extra = []) => readCanaryRefreshState({
    ...refreshHarness(), driftKey: recoveryDrift, now, sourceSha: sha,
    withRetry: async fn => fn({ rest: {
      repos: {
        getCommit: async () => ({ data: { sha } }),
        getContent: async () => ({ data: { content: Buffer.from(JSON.stringify({
          canaries: ['stranske/Ready', 'stranske/Template'].map(repo => ({ repo })),
        })).toString('base64') } }),
      },
      pulls: { list: async () => ({ data: [] }) },
      actions: { listWorkflowRuns: async ({ status, page }) => ({ data: {
        workflow_runs: status ? [] : page === 1 ? [rateLimited, delivered, cancelled, ...extra] : [],
      } }) },
    }, paginate: async (_method, params) => jobsFor[params.run_id] || [] }),
  });
  const released = await read();
  assert.equal(released.state, 'unseen');
  assert.equal(released.eligible, true);
  assert.equal(released.producer_succeeded, false);
  assert.equal(released.runs.find(run => run.id === 42239701776).refresh_not_started, true);
  assert.equal(released.runs.find(run => run.id === 42220291945).refresh_not_started, true);
  const wroteThenFailed = producerRun({ id: 42239701777, conclusion: 'failure', display_title: title(),
    created_at: '2026-11-06T15:06:00Z', run_started_at: '2026-11-06T15:06:00Z',
    updated_at: '2026-11-06T15:07:00Z' });
  jobsFor[42239701777] = [{ steps: [{ name: 'Authorize canary payload mutation', conclusion: 'success' }] }];
  const held = await read([wroteThenFailed]);
  assert.equal(held.eligible, false);
  assert.equal(held.state, 'failure');
  assert.equal(held.runs.find(run => run.id === 42239701777).refresh_not_started, undefined);
});

test('same-payload pre-authorization failure on an older source does not skip a new recovery key', async (t) => {
  const current = '5af534766f3706b109eac5b163b74ff968eef74a';
  const prior = 'd52cf721226d692364b97db529fafda6a869390b';
  const shared = `sha256:${'c'.repeat(64)}`;
  const skippedDrift = '2577a2a331a45e76f72b481a0327a12c3944a5eb644a22ef9ec5481dc0f22921';
  const recoveryDrift = 'ab'.repeat(32);
  const candidates = 'stranske/Portable-Alpha-Extension-Model,stranske/Travel-Plan-Permission,stranske/trip-planner';
  const now = Date.parse('2026-11-06T16:26:22Z');
  const title = (source, extra = '') => 'Maint 68 canary full  ' +
    `source=${source} candidates=${candidates} dry=false${extra}  guard=delivery-v1`;
  t.mock.method(deliveryPayload, 'readDeliveryPayload', async (_sha, repos) => ({
    digest: shared,
    files: Object.fromEntries(repos.map(repo => [repo, { 'scripts/shared.js': { content: 'same' } }])),
  }));
  const rateLimited = producerRun({ id: 42239701776, conclusion: 'failure', head_sha: prior,
    display_title: title(prior), created_at: '2026-11-06T15:05:00Z',
    run_started_at: '2026-11-06T15:05:00Z', updated_at: '2026-11-06T15:05:43Z' });
  const delivered = producerRun({ id: 42250192284, head_sha: current, display_title: title(current),
    created_at: '2026-11-06T16:12:30Z', run_started_at: '2026-11-06T16:12:30Z',
    updated_at: '2026-11-06T16:14:49Z' });
  const skipped = producerRun({ id: 42252216165, head_sha: current,
    display_title: title(current, ` drift=${skippedDrift}`),
    created_at: '2026-11-06T16:25:18Z', run_started_at: '2026-11-06T16:25:18Z',
    updated_at: '2026-11-06T16:27:07Z' });
  const jobsFor = {
    42239701776: [{ name: 'Prepare sync from manifest', steps: [
      { name: 'Check content refresh guard', conclusion: 'failure' },
      { name: 'Authorize canary payload mutation', conclusion: 'skipped' },
    ] }],
    42250192284: [{ steps: [{ name: 'Authorize canary payload mutation', conclusion: 'success' }] }],
    42252216165: [{ name: 'Prepare sync from manifest', steps: [
      { name: 'Check content refresh guard', conclusion: 'success' },
      { name: 'Authorize canary payload mutation', conclusion: 'skipped' },
    ] }],
  };
  const read = (driftKey) => readCanaryRefreshState({
    ...refreshHarness(), expectedCanaries: candidates.split(','), driftKey, now, sourceSha: current,
    withRetry: async fn => fn({ rest: {
      repos: {
        getCommit: async () => ({ data: { sha: current } }),
        getContent: async () => ({ data: { content: Buffer.from(JSON.stringify({
          canaries: candidates.split(',').map(repo => ({ repo })),
        })).toString('base64') } }),
      },
      pulls: { list: async () => ({ data: [] }) },
      actions: { listWorkflowRuns: async ({ status, page }) => ({ data: {
        workflow_runs: status ? [] : page === 1 ? [skipped, delivered, rateLimited] : [],
      } }) },
    }, paginate: async (_method, params) => jobsFor[params.run_id] || [] }),
  });
  const released = await read(recoveryDrift);
  assert.equal(released.runs.find(run => run.id === 42239701776).refresh_not_started, true);
  assert.equal(released.runs.find(run => run.id === 42239701776).delivery_digest, shared);
  assert.equal(released.runs.find(run => run.id === 42250192284).delivery_digest, shared);
  assert.equal(released.state, 'unseen');
  assert.equal(released.eligible, true, 'older pre-authorization failure must not print skipped (failure)');
  assert.equal(released.producer_succeeded, false);
  const sameSkippedKey = await read(skippedDrift);
  assert.equal(sameSkippedKey.eligible, true, 'a guard success that never authorized is not a delivery receipt');
  assert.equal(sameSkippedKey.producer_succeeded, false);
  assert.notEqual(sameSkippedKey.state, 'failure');
});

function refreshFailureJobs(jobs) {
  return producerRun({ conclusion: 'failure', jobs });
}

test('an infrastructure-failed canary refresh does not debounce the next attempt', () => {
  const decide = (runs) => canaryRefreshDecision({ runs, sha: 'a'.repeat(40),
    candidates: ['stranske/Ready', 'stranske/Template'], now: refreshNow });
  const prepareOnly = refreshFailureJobs([
    { name: 'Prepare sync from manifest', status: 'completed', conclusion: 'failure' },
  ]);
  const state = decide([prepareOnly]);
  assert.equal(state.eligible, true);
  assert.equal(state.state, 'unseen');
  const diagnostic = canaryRefreshDiagnostics(state);
  assert.equal(diagnostic.inventory.infrastructure_failures, 1);
  assert.deepEqual(diagnostic.failure_classification, [{ classification: 'infrastructure', run_id: prepareOnly.id }]);
  const skippedSync = refreshFailureJobs([
    { name: 'Prepare sync from manifest', status: 'completed', conclusion: 'failure' },
    { name: 'Sync stranske/Ready', status: 'completed', conclusion: 'skipped' },
    { name: 'Sync stranske/Template', status: 'completed', conclusion: 'skipped' },
  ]);
  assert.equal(decide([skippedSync]).eligible, true, 'a Sync job that never started is not a consumer failure');
  // Maint 68 leaves the matrix unexpanded when Prepare fails, so the skipped
  // consumer job keeps the literal workflow name. That shape is the live
  // rate-limit failure: the follow-up guard must print refresh: allowed.
  const livePrepare = refreshFailureJobs([
    { name: 'Prepare sync from manifest', status: 'completed', conclusion: 'failure' },
    { name: 'Generate summary', status: 'completed', conclusion: 'success' },
    { name: 'Create failure issue', status: 'completed', conclusion: 'success' },
    { name: 'Validate sync files', status: 'completed', conclusion: 'skipped' },
    { name: 'Sync ${{ matrix.repo }}', status: 'completed', conclusion: 'skipped' },
    { name: 'Start generated delivery reconciliation', status: 'completed', conclusion: 'skipped' },
  ]);
  const live = decide([livePrepare]);
  assert.equal(live.eligible, true);
  assert.equal(live.state, 'unseen');
  assert.equal(canaryRefreshDiagnostics(live).failure_classification[0].classification, 'infrastructure');
  assert.equal(`refresh: ${live.eligible ? 'allowed' : 'skipped'} (${live.state}; changed repos ${live.changed_repository_count ?? 0}; deliver ${live.delivery_repository_count ?? 0})`, 'refresh: allowed (unseen; changed repos 0; deliver 0)');
});

test('a Sync job that failed only at Create sync PR is an infrastructure failure', () => {
  const refreshPlan = { plan_id: `sha256:${'c'.repeat(64)}`, plan_scope: 'source-delta',
    scope_base_sha: 'b'.repeat(40), source_commit: 'a'.repeat(40) };
  for (const postStepConclusion of ['success', 'skipped']) {
    const run = refreshFailureJobs([
      { name: 'Sync stranske/Ready', status: 'completed', conclusion: 'success' },
      { name: 'Sync stranske/Template', status: 'completed', conclusion: 'failure', steps: [
        { name: 'Detect and apply changes', conclusion: 'success' },
        { name: 'Check for existing sync PR', conclusion: 'success' },
        { name: 'Create sync PR', conclusion: 'failure' },
        { name: 'Post Setup Python', conclusion: postStepConclusion },
      ] },
    ]);
    for (const plan of [null, refreshPlan]) {
      const state = canaryRefreshDecision({ runs: [{ ...run, refresh_plan: plan }],
        sha: 'a'.repeat(40), refreshPlan: plan,
        candidates: ['stranske/Ready', 'stranske/Template'], now: refreshNow });
      assert.equal(canaryRefreshDiagnostics(state).failure_classification[0].classification, 'infrastructure');
      assert.equal(state.eligible, true);
    }
  }
});

test('recorded canary run 43114630584 permits a retry after the PR creation rate limit', () => {
  const { run, candidates } = require('./fixtures/maint71-canary-refresh.json').creationFailure;
  const state = canaryRefreshDecision({ runs: [run], sha: run.head_sha, candidates,
    now: Date.parse(run.updated_at) + 60000 });
  assert.deepEqual(canaryRefreshDiagnostics(state).failure_classification, [
    { classification: 'infrastructure', run_id: 43114630584, run_attempt: 1 },
  ]);
  assert.equal(state.eligible, true, 'the recorded failure alone permits the same source and candidates');
});

test('a Sync job that failed before Create sync PR is still a consumer failure', () => {
  const contentFailure = { name: 'Sync stranske/Template', status: 'completed', conclusion: 'failure', steps: [
    { name: 'Apply sync', conclusion: 'failure' },
    { name: 'Create sync PR', conclusion: 'skipped' },
  ] };
  const prFailure = { name: 'Sync stranske/Ready', status: 'completed', conclusion: 'failure', steps: [
    { name: 'Apply sync', conclusion: 'success' },
    { name: 'Create sync PR', conclusion: 'failure' },
  ] };
  for (const jobs of [[contentFailure], [prFailure, contentFailure]]) {
    const state = canaryRefreshDecision({ runs: [refreshFailureJobs(jobs)], sha: 'a'.repeat(40),
      candidates: ['stranske/Ready', 'stranske/Template'], now: refreshNow });
    assert.equal(canaryRefreshDiagnostics(state).failure_classification[0].classification, 'consumer');
    assert.equal(state.eligible, false);
  }
});

test('PR creation retry requires successful earlier steps and no other failed steps', () => {
  const decide = (job) => canaryRefreshDecision({ runs: [refreshFailureJobs([job])],
    sha: 'a'.repeat(40), candidates: ['stranske/Ready', 'stranske/Template'], now: refreshNow });
  const job = { name: 'Sync stranske/Template', status: 'completed', conclusion: 'failure' };
  const createPr = { name: 'Create sync PR', conclusion: 'failure' };
  const steps = [
    undefined,
    [],
    ...['failure', 'skipped', 'cancelled', null, undefined].map(conclusion => [
      { name: 'Apply sync', conclusion }, createPr,
    ]),
    [{ name: 'Apply sync', conclusion: 'success' }, createPr,
      { name: 'Upload sync result artifact', conclusion: 'failure' }],
  ];
  for (const evidence of steps) {
    const state = decide({ ...job, steps: evidence });
    assert.equal(canaryRefreshDiagnostics(state).failure_classification[0].classification, 'consumer');
    assert.equal(state.eligible, false, `unexpected retry for ${JSON.stringify(evidence)}`);
  }
});

test('a consumer-failed canary refresh still debounces for six hours', () => {
  const decide = (runs) => canaryRefreshDecision({ runs, sha: 'a'.repeat(40),
    candidates: ['stranske/Ready', 'stranske/Template'], now: refreshNow });
  const consumer = refreshFailureJobs([
    { name: 'Prepare sync from manifest', status: 'completed', conclusion: 'success' },
    { name: 'Sync stranske/Ready', status: 'completed', conclusion: 'failure' },
  ]);
  const state = decide([consumer]);
  assert.equal(state.eligible, false);
  assert.equal(state.state, 'failure');
  assert.equal(canaryRefreshDiagnostics(state).failure_classification[0].classification, 'consumer');
  const atBoundary = { ...consumer, created_at: new Date(refreshNow - CANARY_REFRESH_DEBOUNCE_MS).toISOString() };
  assert.equal(decide([atBoundary]).eligible, true);
  const insideWindow = { ...consumer, created_at: new Date(refreshNow - CANARY_REFRESH_DEBOUNCE_MS + 1).toISOString() };
  assert.equal(decide([insideWindow]).eligible, false);
});

test('a cancelled refresh that never started a Sync job does not debounce the next attempt', () => {
  // 2026-11-07 01:39Z: the stable writer queue replaced a Maint 68 refresh before it ran; the guard
  // then printed "refresh: skipped (cancelled)" and the canaries needed force=true to move.
  const decide = (runs) => canaryRefreshDecision({ runs, sha: 'a'.repeat(40),
    candidates: ['stranske/Ready', 'stranske/Template'], now: refreshNow });
  const replaced = producerRun({ id: 31, conclusion: 'cancelled', jobs: [
    { name: 'Prepare sync from manifest', status: 'completed', conclusion: 'cancelled' },
    { name: 'Sync ${{ matrix.repo }}', status: 'completed', conclusion: 'skipped' },
  ] });
  const state = decide([replaced]);
  assert.equal(state.eligible, true);
  assert.equal(state.state, 'unseen');
  const diagnostic = canaryRefreshDiagnostics(state);
  assert.equal(diagnostic.inventory.cancelled_before_sync, 1);
  assert.deepEqual(diagnostic.failure_classification, [{ classification: 'not_started', run_id: 31 }]);
  assert.equal(decide([{ ...producerRun({ id: 32, conclusion: 'cancelled' }), refresh_not_started: true }]).eligible, true,
    'a run with a not-started receipt is not an attempt either');
  const startedThenCancelled = producerRun({ id: 33, conclusion: 'cancelled', jobs: [
    { name: 'Prepare sync from manifest', status: 'completed', conclusion: 'success' },
    { name: 'Sync stranske/Ready', status: 'completed', conclusion: 'cancelled', runner_id: 7 },
  ] });
  assert.equal(decide([startedThenCancelled]).eligible, false, 'a Sync job that ran keeps the six-hour hold');
  const unreadable = producerRun({ id: 34, conclusion: 'cancelled' });
  assert.equal(decide([unreadable]).eligible, false, 'without job evidence a cancelled run still holds');
  const receiptOnly = decide([{ ...producerRun({ id: 35, conclusion: 'cancelled' }), refresh_not_started: true }]);
  assert.equal(canaryRefreshDiagnostics(receiptOnly).inventory.cancelled_before_sync, 1,
    'a receipt-backed cancelled run is counted even without job evidence');
});

test('the guard reads cancelled-run jobs through listJobsForWorkflowRunAttempt', async () => {
  const cancelled = producerRun({ id: 36, conclusion: 'cancelled', run_attempt: 3 });
  const calls = [];
  const api = refreshHarness({ actions: {
    listWorkflowRuns: async ({ status }) => ({ data: { workflow_runs: status ? [] : [cancelled] } }),
    listJobsForWorkflowRunAttempt: async params => {
      calls.push(params);
      return { data: { total_count: 2, jobs: [
        { name: 'Prepare sync from manifest', status: 'completed', conclusion: 'cancelled' },
        { name: 'Sync ${{ matrix.repo }}', status: 'completed', conclusion: 'skipped' },
      ] } };
    },
  } });
  const state = await readCanaryRefreshState(api);
  // Asserted outside the mock: the attachment step swallows API errors.
  assert.equal(calls.length, 1);
  assert.equal(calls[0].run_id, cancelled.id);
  assert.equal(calls[0].attempt_number, 3);
  assert.equal(state.eligible, true);
  assert.equal(canaryRefreshDiagnostics(state).inventory.cancelled_before_sync, 1);
});

test('a second consecutive infrastructure failure debounces for the same plan, source and candidates', () => {
  const decide = (runs) => canaryRefreshDecision({ runs, sha: 'a'.repeat(40),
    candidates: ['stranske/Ready', 'stranske/Template'], now: refreshNow });
  const infra = (id, minutesAgo) => producerRun({ id, conclusion: 'failure',
    created_at: new Date(refreshNow - minutesAgo * 60000).toISOString(),
    jobs: [{ name: 'Prepare sync from manifest', status: 'completed', conclusion: 'failure' }] });
  assert.equal(decide([infra(1, 30), infra(2, 5)]).eligible, false);
  const prFailure = (id, minutesAgo) => ({ ...infra(id, minutesAgo), jobs: [
    { name: 'Sync stranske/Template', status: 'completed', conclusion: 'failure', steps: [
      { name: 'Apply sync', conclusion: 'success' },
      { name: 'Create sync PR', conclusion: 'failure' },
    ] },
  ] });
  for (const runs of [[prFailure(1, 30), prFailure(2, 5)],
    [infra(1, 30), prFailure(2, 5)], [prFailure(1, 30), infra(2, 5)]]) {
    const state = decide(runs);
    assert.equal(canaryRefreshDiagnostics(state).inventory.infrastructure_failures, 2);
    assert.equal(state.eligible, false, 'PR creation failures share the existing infrastructure retry budget');
  }
  const otherSource = producerRun({ id: 9, conclusion: 'failure', head_sha: 'b'.repeat(40),
    display_title: producerRun().display_title.replaceAll('a'.repeat(40), 'b'.repeat(40)),
    jobs: [{ name: 'Prepare sync from manifest', status: 'completed', conclusion: 'failure' }] });
  assert.equal(decide([infra(1, 5), otherSource]).eligible, true,
    'an infrastructure failure for a different source does not consume this key');
  const consumer = refreshFailureJobs([
    { name: 'Prepare sync from manifest', status: 'completed', conclusion: 'success' },
    { name: 'Sync stranske/Template', status: 'completed', conclusion: 'failure' },
  ]);
  assert.equal(decide([infra(1, 20), consumer]).eligible, false, 'a consumer failure still holds beside one infrastructure failure');
});

test('the guard reads listJobsForWorkflowRunAttempt and exempts one prepare failure', async () => {
  const failed = producerRun({ conclusion: 'failure', run_attempt: 2 });
  const calls = [];
  const api = refreshHarness({ actions: {
    listWorkflowRuns: async ({ status }) => ({ data: { workflow_runs: status ? [] : [failed] } }),
    listJobsForWorkflowRunAttempt: async params => {
      calls.push(params);
      assert.equal(params.run_id, failed.id);
      assert.equal(params.attempt_number, 2);
      return { data: { total_count: 1, jobs: [
        { name: 'Prepare sync from manifest', status: 'completed', conclusion: 'failure' },
      ] } };
    },
  } });
  const state = await readCanaryRefreshState(api);
  assert.equal(calls.length, 1);
  assert.equal(state.eligible, true);
  assert.equal(state.state, 'unseen');
  assert.deepEqual(canaryRefreshDiagnostics(state).failure_classification, [
    { classification: 'infrastructure', run_id: failed.id, run_attempt: 2 },
  ]);
  const aged = producerRun({ conclusion: 'failure', created_at: new Date(refreshNow - CANARY_REFRESH_DEBOUNCE_MS).toISOString() });
  const quiet = refreshHarness({ actions: {
    listWorkflowRuns: async ({ status }) => ({ data: { workflow_runs: status ? [] : [aged] } }),
    listJobsForWorkflowRunAttempt: async () => { throw new Error('must not read jobs outside the debounce window'); },
  } });
  assert.equal((await readCanaryRefreshState(quiet)).eligible, true, 'an expired failure no longer holds');
});

test('paged job evidence cannot hide a started Sync behind a failed Prepare', async (t) => {
  for (const totalCount of [undefined, 200]) await t.test(`total_count=${totalCount}`, async () => {
    const pages = [];
    const failed = producerRun({ conclusion: 'failure', run_attempt: 2 });
    const api = refreshHarness({ actions: {
      listWorkflowRuns: async ({ status }) => ({ data: { workflow_runs: status ? [] : [failed] } }),
      listJobsForWorkflowRunAttempt: async ({ page, per_page, run_id, attempt_number }) => {
        pages.push(page);
        assert.equal(per_page, 100);
        assert.equal(run_id, failed.id);
        assert.equal(attempt_number, 2);
        const jobs = Array.from({ length: page <= 2 ? 100 : 0 }, (_, i) => ({
          name: `Summary ${page}-${i}`, status: 'completed', conclusion: 'success',
        }));
        if (page === 1) jobs[0] = { name: 'Prepare sync from manifest', status: 'completed', conclusion: 'failure' };
        if (page === 2) jobs[99] = { name: 'Sync stranske/Ready', status: 'completed', conclusion: 'failure' };
        return { data: { total_count: totalCount, jobs } };
      },
    } });
    const state = await readCanaryRefreshState(api);
    assert.deepEqual(pages, totalCount === undefined ? [1, 2, 3] : [1, 2]);
    assert.equal(state.eligible, false);
    assert.equal(state.state, 'failure');
    assert.equal(canaryRefreshDiagnostics(state).inventory.consumer_failures, 1);
    assert.equal(canaryRefreshDiagnostics(state).inventory.infrastructure_failures, 0);
  });
});

test('incomplete job evidence retains debounce after a failed Prepare', async (t) => {
  for (const shape of ['ten full pages', 'missing jobs', 'null jobs', 'object jobs', 'malformed later page']) {
    await t.test(shape, async () => {
      const pages = [];
      const failed = producerRun({ conclusion: 'failure' });
      const api = refreshHarness({ actions: {
        listWorkflowRuns: async ({ status }) => ({ data: { workflow_runs: status ? [] : [failed] } }),
        listJobsForWorkflowRunAttempt: async ({ page }) => {
          pages.push(page);
          if (shape === 'missing jobs') return { data: {} };
          if (shape === 'null jobs') return { data: { jobs: null } };
          if (shape === 'object jobs' || (shape === 'malformed later page' && page === 2)) {
            return { data: { jobs: {} } };
          }
          return { data: { jobs: [
            { name: 'Prepare sync from manifest', status: 'completed', conclusion: 'failure' },
            ...Array.from({ length: 99 }, (_, i) => ({ name: `Summary ${page}-${i}`, conclusion: 'success' })),
          ] } };
        },
      } });
      const state = await readCanaryRefreshState(api);
      assert.deepEqual(pages, shape === 'ten full pages' ? Array.from({ length: 10 }, (_, i) => i + 1)
        : shape === 'malformed later page' ? [1, 2] : [1]);
      assert.equal(state.eligible, false);
      assert.equal(state.state, 'failure');
      assert.equal(canaryRefreshDiagnostics(state).inventory.infrastructure_failures, 0);
    });
  }
});

test('cancelled Sync evidence distinguishes started consumers from an unstarted matrix', async (t) => {
  for (const [name, evidence, started] of [
    ['executed step', { steps: [{ conclusion: 'success' }] }, true],
    ['runner name', { runner_name: 'runner-1' }, true],
    ['runner id', { runner_id: 42 }, true],
    ['neither', { steps: [{ conclusion: 'skipped' }], runner_name: '', runner_id: 0 }, false],
  ]) await t.test(name, async () => {
    const failed = producerRun({ conclusion: 'failure' });
    const api = refreshHarness({ actions: {
      listWorkflowRuns: async ({ status }) => ({ data: { workflow_runs: status ? [] : [failed] } }),
      listJobsForWorkflowRunAttempt: async () => ({ data: { total_count: 2, jobs: [
        { name: 'Prepare sync from manifest', status: 'completed', conclusion: 'failure' },
        { name: 'Sync stranske/Ready', status: 'completed', conclusion: 'cancelled', ...evidence },
      ] } }),
    } });
    const state = await readCanaryRefreshState(api);
    assert.equal(state.eligible, !started);
    assert.equal(state.state, started ? 'failure' : 'unseen');
    assert.equal(canaryRefreshDiagnostics(state).inventory.consumer_failures, started ? 1 : 0);
    assert.equal(canaryRefreshDiagnostics(state).inventory.infrastructure_failures, started ? 0 : 1);
  });
});

// Runs 42239701776 and 42249799768: the rate-limited prepare and the next
// refresh used different source SHAs and one delivery digest. The follow-up
// guard must print refresh: allowed. A second prepare failure of that digest
// still prints refresh: skipped (failure).
test('Maint 68 guard allows the next refresh after one same-digest infrastructure failure', async (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: refreshNow });
  const digest = `sha256:${'ab'.repeat(32)}`;
  t.mock.method(deliveryPayload, 'readDeliveryPayload', async (_sha, repos) => ({
    digest,
    files: Object.fromEntries(repos.map(repo => [repo, { 'scripts/shared.js': { content: 'same' } }])),
  }));
  const repos = 'stranske/Ready,stranske/Template';
  const failedSource = 'd'.repeat(40);
  const incidentJobs = [
    { name: 'Prepare sync from manifest', status: 'completed', conclusion: 'failure' },
    { name: 'Generate summary', status: 'completed', conclusion: 'success' },
    { name: 'Create failure issue', status: 'completed', conclusion: 'success' },
    { name: 'Validate sync files', status: 'completed', conclusion: 'skipped' },
    { name: 'Sync ${{ matrix.repo }}', status: 'completed', conclusion: 'skipped' },
    { name: 'Start generated delivery reconciliation', status: 'completed', conclusion: 'skipped' },
  ];
  const failedRun = (id, minutesAgo) => producerRun({
    id, conclusion: 'failure', head_sha: failedSource,
    display_title: `Maint 68 canary full  source=${failedSource} candidates=${repos} dry=false  guard=delivery-v1`,
    created_at: new Date(refreshNow - minutesAgo * 60 * 1000).toISOString(),
    updated_at: new Date(refreshNow - minutesAgo * 60 * 1000).toISOString(),
  });
  const runs = [failedRun(42239701776, 65)];
  const api = refreshHarness({ actions: {
    listWorkflowRuns: async ({ status }) => ({ data: { workflow_runs: status ? [] : runs } }),
    listJobsForWorkflowRunAttempt: async () => ({ data: { total_count: incidentJobs.length, jobs: incidentJobs } }),
  } });
  const workflow = fs.readFileSync(path.join(__dirname, '../../workflows/maint-68-sync-consumer-repos.yml'), 'utf8');
  const block = workflow.split('      - name: Check content refresh guard')[1]
    .split('      - name: Authorize canary payload mutation')[0];
  const script = block.split('          script: |\n')[1].split('\n')
    .map(line => line.replace(/^ {12}/, '')).join('\n');
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
  const execute = new AsyncFunction('require', 'github', 'context', 'core', 'process', script);
  const noticed = [];
  const outputs = {};
  const core = {
    notice: line => noticed.push(line),
    setOutput: (key, value) => { outputs[key] = value; },
    summary: { addRaw() { return this; }, async write() {} },
  };
  const invoke = async () => execute(
    name => name === 'fs' ? { readFileSync: () => JSON.stringify({ plan_id: '', entries: [], removals: [] }) }
      : name.includes('maint71_merge_sync_prs') ? { readCanaryRefreshState, reportCanaryRefreshDiagnostics,
        preserveFrozenCanaryRefresh: async () => ({ redirected: false }) }
      : name.includes('github-api-with-retry') ? { createTokenAwareRetry: async () => ({ withRetry: api.withRetry }) }
      : { canaries: api.expectedCanaries.map(repo => ({ repo })) },
    await api.withRetry(client => client),
    { ...api.context, runId: 42249799768 },
    core,
    { env: { SOURCE_COMMIT: 'a'.repeat(40), PLAN_ID: '', PLAN_SCOPE: 'full', SCOPE_BASE_SHA: '', REFRESH_KEY: '', FORCE: 'false', GITHUB_RUN_ATTEMPT: '1' } },
  );
  await invoke();
  assert.equal(noticed.at(-1), 'refresh: allowed (unseen; changed repos 0; deliver 2)');
  assert.match(noticed[0], /^canary-refresh-diagnostics:/);
  assert.match(noticed[0], /"classification":"infrastructure"/);
  assert.equal(outputs.allowed, 'true');
  const state = await readCanaryRefreshState({ ...api, sourceSha: 'a'.repeat(40), ignoreRunId: 42249799768 });
  assert.equal(state.eligible, true);
  assert.equal(state.delivery_digest, digest);
  assert.equal(canaryRefreshDiagnostics(state).failure_classification[0].classification, 'infrastructure');
  runs.unshift(failedRun(42239701777, 20));
  noticed.length = 0;
  await invoke();
  assert.equal(noticed.at(-1), 'refresh: skipped (failure; changed repos 0; deliver 0)');
  assert.match(noticed[0], /^canary-refresh-diagnostics:/);
  assert.equal(outputs.allowed, 'false');
});

test('full-scope refresh diagnostics print classified infrastructure failures for Maint 68 live logs', async () => {
  const failed = refreshFailureJobs([
    { name: 'Prepare sync from manifest', status: 'completed', conclusion: 'failure' },
    { name: 'Sync ${{ matrix.repo }}', status: 'completed', conclusion: 'skipped' },
  ]);
  const state = canaryRefreshDecision({
    runs: [failed], sha: 'a'.repeat(40),
    candidates: ['stranske/Ready', 'stranske/Template'], now: refreshNow,
    refreshPlan: { plan_scope: 'full' },
  });
  assert.equal(state.eligible, true);
  const notices = [];
  await reportCanaryRefreshDiagnostics({
    state,
    core: {
      notice: line => notices.push(line),
      summary: { addRaw() { return this; }, async write() {} },
    },
  });
  assert.equal(notices.length, 1);
  assert.match(notices[0], /^canary-refresh-diagnostics:/);
  assert.match(notices[0], /"infrastructure_failures":1/);
  assert.match(notices[0], /"classification":"infrastructure"/);
  const quiet = [];
  await reportCanaryRefreshDiagnostics({
    state: canaryRefreshDecision({
      runs: [], sha: 'a'.repeat(40),
      candidates: ['stranske/Ready', 'stranske/Template'], now: refreshNow,
      refreshPlan: { plan_scope: 'full' },
    }),
    core: {
      notice: line => quiet.push(line),
      summary: { addRaw() { return this; }, async write() {} },
    },
  });
  assert.deepEqual(quiet, []);
});

test('unreadable refresh jobs and a failed Sync job keep the six-hour debounce', async () => {
  const failed = producerRun({ conclusion: 'failure' });
  const unreadable = refreshHarness({ actions: {
    listWorkflowRuns: async ({ status }) => ({ data: { workflow_runs: status ? [] : [failed] } }),
    listJobsForWorkflowRunAttempt: async () => { throw new Error('API rate limit exceeded token=SECRET'); },
  } });
  const held = await readCanaryRefreshState(unreadable);
  assert.equal(held.eligible, false);
  assert.equal(held.state, 'failure');
  assert.deepEqual(canaryRefreshDiagnostics(held).failure_classification, []);
  const consumer = refreshHarness({ actions: {
    listWorkflowRuns: async ({ status }) => ({ data: { workflow_runs: status ? [] : [failed] } }),
    listJobsForWorkflowRunAttempt: async () => ({ data: { total_count: 2, jobs: [
      { name: 'Prepare sync from manifest', status: 'completed', conclusion: 'success' },
      { name: 'Sync stranske/Ready', status: 'completed', conclusion: 'failure' },
    ] } }),
  } });
  const state = await readCanaryRefreshState(consumer);
  assert.equal(state.eligible, false);
  assert.equal(state.state, 'failure');
  assert.equal(canaryRefreshDiagnostics(state).failure_classification[0].classification, 'consumer');
});

test('unreadable or truncated history and changed main configuration fail closed', async () => {
  for (const truncated of [false, true]) {
    const pages = [];
    const api = refreshHarness({ actions: { listWorkflowRuns: async ({ status, page }) => {
      if (page) pages.push(page);
      return { data: { workflow_runs: truncated
        ? status ? [] : Array(100).fill(producerRun({ conclusion: 'failure' })) : null } };
    } } });
    await assert.rejects(readCanaryRefreshState(api), truncated ? /history_truncated/ : /history_unreadable/);
    if (truncated) assert.deepEqual(pages, Array.from({ length: 100 }, (_, i) => i + 1));
    assert.equal(api.dispatches.length, 0);
  }
  const api = refreshHarness();
  await assert.rejects(readCanaryRefreshState({ ...api, expectedCanaries: ['stranske/Ready'] }),
    /configuration_changed/);
});

test('successful canary beyond page one still debounces refresh', async () => {
  const api = refreshHarness({ actions: { listWorkflowRuns: async ({ page, status }) => ({ data: {
    workflow_runs: status ? [] : page === 1
      ? Array(100).fill(producerRun({ conclusion: 'failure', created_at: '2020-01-01T00:00:00Z' }))
      : [producerRun()],
  } }) } });
  assert.equal((await readCanaryRefreshState(api)).state, 'success');
  assert.equal(api.dispatches.length, 0);
});

test('green exact-head evidence dispatches promote once and reports blocking and drainable quantities', async () => {
  const api = refreshHarness(), candidates = api.expectedCanaries;
  const evidence = { results: candidates.map((repo, i) => ({
    repo, plan_id: 'plan-green', source_commit: 'a'.repeat(40), head_sha: String(i + 1).repeat(40),
    plan_scope: 'full', scope_base_sha: '', evidence_source: 'no-change-canary',
    required_check_state: 'success', active_review_thread_count: 0,
  })) };
  const report = { inputs: { sync_hash: 'candidate', auto_merge: true, dry_run: false },
    results: evidence.results.map((row) => ({
      owner: row.repo.split('/')[0], repo: row.repo.split('/')[1], branch: 'sync/workflows-candidate',
      status: 'evidence_recovered', plan_id: row.plan_id, source_commit: row.source_commit, head_sha: row.head_sha,
    })) };
  // Promotion history is tied to the source date, rather than the retry window.
  const github = { rest: { repos: { getCommit: async () => ({ data: {
    commit: { committer: { date: '2026-10-17T00:00:00Z' } },
  } }) }, actions: {
    listWorkflowRuns: async () => ({ data: { workflow_runs: api.dispatches.length ? [{
      ...producerRun({ status: 'queued', conclusion: null }),
      display_title: `Maint 68 promote auto plan-green ${'a'.repeat(40)}`,
    }] : [] } }),
    createWorkflowDispatch: async (params) => api.dispatches.push(params),
  } } };
  const args = { report, evidence, ...api, withRetry: async (fn) => fn(github) };
  assert.equal((await dispatchCanaryPromotion(args)).status, 'dispatched');
  assert.equal((await dispatchCanaryPromotion(args)).status, 'waiting');
  assert.equal(api.dispatches.length, 1);
  assert.equal(api.dispatches[0].inputs.phase, 'promote');
  assert.match(api.summaries.join(''), /promote: blocked none; canaries green 2\/2; drainable 2/);
  const missing = { ...evidence, results: evidence.results.slice(0, 1) };
  assert.equal((await dispatchCanaryPromotion({ ...args, evidence: missing })).status, 'held');
  assert.match(api.summaries.join(''), /promote: blocked held: .*; canaries green 1\/2; drainable 1/);
});

test('promotion hold names each missing canary and whether its Gate drain is in flight', () => {
  const evidence = [{ repo: 'stranske/Ready', plan_id: 'p', source_commit: 'a'.repeat(40),
    head_sha: '1'.repeat(40), plan_scope: 'full', scope_base_sha: '', evidence_source: 'open-candidate',
    required_check_state: 'success', active_review_thread_count: 0 }];
  const row = gate => ({ owner: 'stranske', repo: 'Template', status: 'delivery_sealed_checks_pending',
    gate_request: gate });
  const canaries = ['stranske/Ready', 'stranske/Template'];
  assert.deepEqual(missingCanaryDrains(canaries, evidence, [row({ mode: 'rerun', status: 201, run_id: 4105 })]),
    [{ repo: 'stranske/Template', drainable: true,
      state: 'delivery_sealed_checks_pending drainable-by-rerun run 4105' }]);
  assert.deepEqual(missingCanaryDrains(canaries, evidence, [row({ mode: 'failed', status: 'unknown',
    run_id: 4105, reason: 'Gate resolver freshness unproven; no request sent' })]),
  [{ repo: 'stranske/Template', drainable: false, state: 'delivery_sealed_checks_pending no-drain gate '
      + 'failed/unknown run 4105 (Gate resolver freshness unproven; no request sent)' }]);
  assert.deepEqual(missingCanaryDrains(canaries, evidence, []),
    [{ repo: 'stranske/Template', drainable: false, state: 'no-report-row' }]);
  assert.deepEqual(missingCanaryDrains(canaries, evidence, [{ owner: 'stranske', repo: 'Template',
    status: 'checks_pending' }]), [{ repo: 'stranske/Template', drainable: true,
    state: 'checks_pending awaiting-checks' }], 'an active Gate reaches the checks path without a request');
  assert.deepEqual(missingCanaryDrains(canaries, evidence, [{ owner: 'stranske', repo: 'Template',
    status: 'checks_failed' }]), [{ repo: 'stranske/Template', drainable: false, state: 'checks_failed' }]);
  assert.deepEqual(missingCanaryDrains(canaries, [...evidence, { ...evidence[0], repo: 'stranske/Template' }], []), [],
    'a fully evidenced set has nothing missing');
});

test('a plan with a missing canary is not sealed for promotion', () => {
  const { buildCanaryPromotionEvidence } = require('../consumer_sync/maint71_merge_sync_prs');
  const planId = `sha256:${'a'.repeat(64)}`;
  const sourceCommit = 'b'.repeat(40);
  const expectedCanaries = ['stranske/Ready', 'stranske/Travel-Plan-Permission'];
  const built = buildCanaryPromotionEvidence([{
    repo: 'stranske/Ready',
    plan_id: planId,
    plan_scope: 'full',
    scope_base_sha: '',
    source_commit: sourceCommit,
    head_sha: 'c'.repeat(40),
    pr: 1,
    evidence_source: 'open-candidate',
    required_check_state: 'success',
    active_review_thread_count: 0,
  }], expectedCanaries);
  assert.equal(built.ok, false);
  assert.match(built.errors.join(','), /missing_canary_evidence:stranske\/Travel-Plan-Permission/);
});

for (const state of ['producer_success_red', 'producer_success_staging']) {
  test(`executor preserves lifecycle after ${state} without weakening consumer Gate`,
    async (t) => assertExecutorCanaryRefresh(t, state));
}

test('live no-change recovery preserves immutable report identity and reaches promotion',
  async (t) => assertExecutorCanaryRefresh(t, 'no_change'));
test('live no-change recovery uses exact native merged-tree checks when PR-only Gate is absent',
  async (t) => assertExecutorCanaryRefresh(t, 'no_change_merged'));

test('successful producer recovery still routes active manifest review debt upstream', async () => {
  const api = refreshHarness({ actions: {
    listWorkflowRuns: async () => ({ data: { workflow_runs: [producerRun()] } }),
  } });
  const state = await readCanaryRefreshState(api);
  const canary = refreshCanary({ refresh_state: state, active_review_thread_count: 1,
    threads: [{ id: 'PRRT_success', path: 'scripts/shared.js', isResolved: false, isOutdated: false,
      comments: { nodes: [{ url: 'https://github.com/stranske/Ready/pull/12#discussion_success' }] } }],
  });
  const result = await refreshStableCanaries({ ...api, refreshState: state, canaries: [canary] });
  assert.equal(result.refresh_dispatched, 1);
  assert.equal(result.review_blocked, 1);
  assert.equal(api.comments.length, 1, 'debounce must not lose source-owned review findings');
  assert.match(api.comments[0].body, /PRRT_success/);
});

test('an active promotion holds recovery despite a red consumer and prior producer success', () => {
  const state = canaryRefreshDecision({ sha: 'a'.repeat(40),
    candidates: ['stranske/Ready', 'stranske/Template'], now: refreshNow,
    runs: [producerRun(), producerRun({ id: 4069, status: 'queued', conclusion: null,
      display_title: 'Maint 68 promote auto plan source' })],
  });
  assert.equal(state.eligible, false);
  assert.equal(state.state, 'writer-active');
  assert.equal(state.producer_succeeded, true);
  assert.equal(canaryNeedsRefresh(refreshCanary({ check_status: 'checks_failed',
    refresh_state: state }), refreshNow), 'checks_failed');
});


test('live default-branch drift re-arms once while the PR base and head stay fixed', async () => {
  let tip = 'b'.repeat(40);
  const head = 'c'.repeat(40);
  const keyFor = (value) => require('crypto').createHash('sha256')
    .update(`stranske/Ready:${value}:${head}`).digest('hex');
  const success = (key) => producerRun({
    display_title: `${producerRun().display_title} drift=${key}`,
  });
  let runs = [success(keyFor(tip))];
  const reads = [];
  const api = refreshHarness({
    repos: { getBranch: async (params) => {
      reads.push(params);
      return { data: { commit: { sha: tip } } };
    } },
    actions: { listWorkflowRuns: async () => ({ data: { workflow_runs: runs } }) },
  });
  const canary = refreshCanary({ mergeable_state: 'behind', base_sha: 'b'.repeat(40) });
  const refresh = () => refreshStableCanaries({ ...api, canaries: [canary] });
  await refresh();
  await refresh();
  assert.equal(api.dispatches.length, 0, 'success for T1 suppresses unchanged live tip');
  tip = 'd'.repeat(40);
  await refresh();
  assert.equal(api.dispatches.length, 1, 'new live tip T2 dispatches exactly once');
  assert.equal(api.dispatches[0].inputs.refresh_key, keyFor(tip));
  runs = [success(keyFor(tip))];
  await refresh();
  await refresh();
  assert.equal(api.dispatches.length, 1, 'success for T2 suppresses all repeats');
  assert.equal(canary.base_sha, 'b'.repeat(40), 'PR recorded base never moved');
  assert.equal(canary.head_sha, head, 'PR head never moved');
  assert.equal(reads.length, 5, 'one live branch read per behind canary per run');
  assert.ok(reads.every((row) => row.branch === 'trunk' && row.repo === 'Ready'));
  const consumerTipCache = new Map();
  await refreshStableCanaries({ ...api, consumerTipCache, canaries: [canary, { ...canary }] });
  assert.equal(reads.length, 6, 'multiple rows for a repo share a run-scoped read');
  await refreshStableCanaries({ ...api, canaries: [refreshCanary()] });
  assert.equal(reads.length, 6, 'healthy canary needs no live tip read');
  canary.head_sha = 'e'.repeat(40);
  runs = [producerRun({ status: 'queued', conclusion: null })];
  await refresh();
  assert.equal(api.dispatches.length, 1, 'active writer holds a new head identity');
  runs = [producerRun({ conclusion: 'failure' })];
  await refresh();
  assert.equal(api.dispatches.length, 1, 'recent failure holds a new head identity');
  runs = [success(keyFor(tip))];
  await refresh();
  assert.equal(api.dispatches.length, 2, 'new head re-arms independently of live tip');
});


test('executor refreshes a behind canary after same-source producer success',
  async (t) => assertExecutorCanaryRefresh(t, 'producer_success_behind'));

for (const failure of ['unreadable', 'invalid']) {
  test(`behind canary with ${failure} live tip fails closed and caches failure`, async () => {
    let reads = 0;
    const api = refreshHarness({ repos: { getBranch: async () => {
      reads++;
      if (failure === 'unreadable') throw new Error('branch unavailable');
      return { data: { commit: { sha: 'invalid' } } };
    } } });
    const canary = refreshCanary({ mergeable_state: 'behind' });
    const result = await refreshStableCanaries({ ...api, canaries: [canary, { ...canary }] });
    assert.equal(reads, 1);
    assert.equal(api.dispatches.length, 0);
    assert.equal(result.errors.length, 2);
    assert.ok(result.errors.every((error) => error.startsWith('canary_refresh_tip_unreadable:')));
    assert.equal(api.failures.length, 2);
  });
}

for (const [state, change, expectedCounts] of [
  ['behind', {}, [0, 0, 0]],
  ['checks_failed', { check_status: 'checks_failed' }, [1, 0, 0]],
  ['review_blocked', { active_review_thread_count: 1 }, [0, 1, 0]],
  ['stale', { head_observed_at: '2026-10-17T05:00:00Z' }, [0, 0, 1]],
  ['overlapping blockers', { check_status: 'checks_failed', active_review_thread_count: 1,
    head_observed_at: '2026-10-17T05:00:00Z' }, [1, 1, 1]],
]) {
  test(`unreadable behind-canary tip preserves ${state} summary and holds its plan`, async () => {
    for (const blockedFirst of [true, false]) {
      const api = refreshHarness({ repos: { getBranch: async ({ repo }) => {
        if (repo === 'Ready') throw new Error('branch unavailable');
        return { data: { commit: { sha: 'b'.repeat(40) } } };
      } } });
      const blocked = refreshCanary({ ...change, mergeable_state: 'behind' });
      // A sibling needing refresh must not bypass this plan's unreadable tip.
      const sibling = refreshCanary({ repo: 'Template', mergeable_state: 'behind' });
      const result = await refreshStableCanaries({ ...api,
        canaries: blockedFirst ? [blocked, sibling] : [sibling, blocked] });
      const [red, reviewBlocked, stale] = expectedCounts;
      assert.deepEqual([result.red, result.review_blocked, result.stale], expectedCounts);
      assert.equal(blocked.refresh_reason, 'behind');
      assert.deepEqual(result.held_plans, [blocked.plan_id]);
      assert.equal(result.refresh_dispatched, 0);
      assert.equal(api.dispatches.length, 0, 'unreadable plan must retain the refresh safety hold');
      assert.deepEqual(result.errors, ['canary_refresh_tip_unreadable:stranske/Ready:branch unavailable']);
      assert.deepEqual(api.failures, result.errors);
      assert.ok(api.summaries.includes(`canaries: red=${red} review_blocked=${reviewBlocked} `
        + `stale=${stale} refresh_dispatched=0 held_plan=${blocked.plan_id} drainable=0\n`));
      assert.ok(api.summaries.some(line => line.startsWith('seal: stranske/Ready#')));
    }
  });
}

test('fallback receipt rejects old, wrong-head, wrong-branch and wrong-event runs', async t => {
  const api = sealedGateHarness(t);
  const client = { rest: { actions: {
    listWorkflowRuns: async ({ event }) => ({ data: { workflow_runs: event === 'pull_request' ? [] : [
      { ...api.run, event: 'workflow_dispatch', created_at: '2026-10-17T10:00:00Z' },
      { ...api.run, event: 'workflow_dispatch', head_sha: 'e'.repeat(40) },
      { ...api.run, event: 'workflow_dispatch', head_branch: 'main' },
      { ...api.run, created_at: new Date().toISOString() },
    ] } }),
    createWorkflowDispatch: async () => ({ status: 204 }),
  } } };
  const result = await requestSealedGate({ ...api.args, sealedAt: undefined,
    withRetry: callback => callback(client) });
  assert.equal(result.run_id, null);
  assert.match(result.reason, /not observed/);
  assert.ok(api.logs.every(line => !line.includes('gate requested run=')));
});

test('completed evaluation after the seal is not rerun even when it failed', async t => {
  const api = sealedGateHarness(t);
  api.state.runs = [{ ...api.run, run_started_at: '2026-10-17T11:01:00Z' }];
  assert.deepEqual(await requestSealedGate(api.args), { mode: 'existing', run_id: 4105 });
  assert.equal(api.reruns.length, 0);
});

test('main moves with unchanged rendered delivery digest: no canary regeneration', async t => {
  t.mock.method(deliveryPayload, 'readDeliveryPayload', async (sha, repos) => ({
    digest: `sha256:${'f'.repeat(64)}`, files: Object.fromEntries(repos.map(repo => [repo, {}])),
  }));
  const oldSource = 'b'.repeat(40);
  const api = refreshHarness({ actions: { listWorkflowRuns: async () => ({ data: {
    workflow_runs: [producerRun({ head_sha: oldSource,
      display_title: producerRun().display_title.replace('a'.repeat(40), oldSource) })],
  } }) } });
  const result = await refreshStableCanaries({ ...api,
    refreshState: await readCanaryRefreshState(api),
    canaries: [refreshCanary({ source_commit: oldSource, check_status: 'success' })] });
  assert.equal(result.refresh_dispatched, 0, 'unchanged digest must preserve the in-flight canary');
  assert.equal(api.dispatches.length, 0);
  assert.match(api.summaries.join(''), /delivery digest sha256:f{64} unchanged since b{40}/);
});

function sealedRefreshFixture(t) {
  const repository = 'stranske/Ready', oldSource = 'b'.repeat(40), head = 'c'.repeat(40);
  const { formatDeliveryRecord, parseDeliveryRecord } = require('../sync_pr_lease_contract');
  const record = { repository, durable_issue_url: 'https://github.com/stranske/Workflows/issues/4110',
    plan_id: 'old-plan', generation: 'old-generation', desired_tree_hash: 'old-tree',
    source_commit: oldSource, head_observed_sha: head,
    head_observed_at: new Date(refreshNow - 30 * 60000).toISOString(),
    delivery_state: 'sealed', sealed_head_sha: head,
    sealed_at: new Date(refreshNow - 30 * 60000).toISOString(),
    review_started_at: new Date(refreshNow - 40 * 60000).toISOString(),
    lease_expires_at: '2099-01-01T00:00:00Z' };
  const pr = { number: 12, state: 'open', head: { ref: 'sync/workflows-candidate', sha: head },
    body: formatDeliveryRecord(record), changed_files: 1 };
  const gate = { id: 4110, event: 'pull_request', head_sha: head, status: 'in_progress',
    created_at: new Date(refreshNow - 10 * 60000).toISOString(), run_attempt: 2 };
  const api = refreshHarness();
  const state = () => ({ sha: 'a'.repeat(40), candidates: [repository], eligible: true,
    delivery_digest: `sha256:${'a'.repeat(64)}` });
  const payload = { digest: state().delivery_digest, files: { [repository]: {
    'new-file.js': { content: 'new' }, 'reviewed.js': { content: 'stable' },
  } } };
  t.mock.method(deliveryPayload, 'readDeliveryPayload', async () => ({
    digest: `sha256:${'b'.repeat(64)}`, files: { [repository]: {
      'new-file.js': { content: 'old' }, 'reviewed.js': { content: 'stable' },
    } },
  }));
  const files = [{ filename: 'reviewed.js' }];
  const withRetry = async fn => fn({ paginate: async () => [{
    id: 1, name: 'resolve Gate PR context', head_sha: gate.head_sha, run_attempt: gate.run_attempt,
    status: 'completed', conclusion: 'success', started_at: gate.created_at, completed_at: gate.created_at,
  }], rest: {
    pulls: { list: async () => ({ data: pr.state === 'open' ? [pr] : [] }),
      get: async () => ({ data: pr }), listFiles: async () => ({ data: files }) },
    actions: { listWorkflowRuns: async () => ({ data: { workflow_runs: [gate] } }),
      createWorkflowDispatch: async params => api.dispatches.push(params) },
  } });
  return { api, pr, record, gate, files, payload, state, withRetry, parseDeliveryRecord,
    decide: async (now = refreshNow) => deferSealedCanaryRefresh({ state: state(), payload, withRetry, now }) };
}

test('keyed full-plan refresh rechecks a sibling seal before dispatch', async t => {
  const fixture = sealedRefreshFixture(t);
  const repository = 'stranske/Ready';
  const api = refreshHarness();
  const candidate = refreshCanary({ repo: 'Template', pr: 13, head_sha: 'd'.repeat(40),
    plan_id: 'sha256:' + 'a'.repeat(64), plan_scope: 'full', check_status: 'checks_failed' });
  const plan = { plan_id: candidate.plan_id, plan_scope: 'full', scope_base_sha: '',
    source_commit: candidate.source_commit };
  const payload = { ...fixture.payload, files: { ...fixture.payload.files, 'stranske/Template': {} } };
  const digest = payload.digest;
  t.mock.method(deliveryPayload, 'readDeliveryPayload', async sha => sha === plan.source_commit
    ? payload : { digest: 'sha256:' + 'b'.repeat(64), files: payload.files });
  const recoveryKey = require('node:crypto').createHash('sha256')
    .update(`stranske/Template:${digest}:${candidate.head_sha}`).digest('hex');
  let active = false;
  const withRetry = callback => api.withRetry(client => fixture.withRetry(native => callback({
    ...client,
    paginate: native.paginate,
    rest: { ...client.rest,
      pulls: { ...native.rest.pulls, list: async query => query.owner + '/' + query.repo === repository
        ? native.rest.pulls.list(query) : { data: [] } },
      actions: { ...client.rest.actions, listWorkflowRuns: async query => {
        if (query.workflow_id === 'pr-00-gate.yml') return native.rest.actions.listWorkflowRuns(query);
        const runs = active && query.status === 'queued'
          ? [producerRun({ status: 'queued', conclusion: null,
            display_title: 'Maint 68 promote auto active-plan source' })] : [];
        return { data: { workflow_runs: runs } };
      } },
    },
  })));
  const check = () => {
    candidate.refresh_state = canaryRefreshDecision({ runs: [], sha: plan.source_commit,
      candidates: api.expectedCanaries, driftKey: recoveryKey, deliveryDigest: digest,
      refreshPlan: plan, now: api.now });
    return refreshStableCanaries({ ...api, withRetry, canaries: [candidate] });
  };
  assert.equal((await check()).refresh_dispatched, 0);
  assert.match(api.summaries.join(''), /sealed cycle stranske\/Ready/);
  fixture.pr.state = 'closed';
  active = true;
  assert.equal((await check()).refresh_dispatched, 0, 'an active writer still holds');
  assert.match(api.summaries.join(''), /already writer-active/);
  active = false;
  assert.equal((await check()).refresh_dispatched, 1, 'the closed sibling releases before the deadline');
  assert.equal(api.dispatches.length, 1);
  assert.equal(api.dispatches[0].inputs.expected_plan_id, plan.plan_id);
  assert.equal(api.dispatches[0].inputs.scope_head_sha, plan.source_commit);
  assert.equal(api.dispatches[0].inputs.refresh_key, recoveryKey);
  assert.deepEqual(api.failures, []);
});

test('changed delivered file while sealed queues refresh, then applies after merge or bounded wait', async t => {
  const f = sealedRefreshFixture(t);
  const body = f.pr.body;
  const queued = await f.decide();
  assert.equal(queued.eligible, false);
  assert.match(queued.queue_reason, /wait_remaining_ms=1800000, clears at 2026-10-17T12:30:00.000Z/);
  assert.match((await f.decide(refreshNow + 60000)).queue_reason, /wait_remaining_ms=1740000/);
  assert.match(queued.queue_reason, /sealed cycle stranske\/Ready@c{40}/);
  await dispatchCanaryRefresh({ ...f.api, withRetry: f.withRetry, refreshState: queued });
  assert.equal(f.api.dispatches.length, 0);
  assert.equal(f.pr.body, body, 'queueing must not restage, rewrite the source, or invalidate the seal');
  assert.equal(f.parseDeliveryRecord(f.pr.body).sealed_head_sha, f.pr.head.sha);
  for (const terminal of ['merged', 'failed', 'expired']) {
    f.pr.state = terminal === 'merged' ? 'closed' : 'open';
    f.gate.status = terminal === 'failed' ? 'completed' : 'in_progress';
    f.gate.conclusion = terminal === 'failed' ? 'failure' : null;
    const now = terminal === 'expired' ? Date.parse(f.record.sealed_at) + CANARY_SEALED_REFRESH_WAIT_MS : refreshNow;
    const ready = await f.decide(now);
    assert.equal(ready.eligible, true, terminal);
    await dispatchCanaryRefresh({ ...f.api, withRetry: f.withRetry, refreshState: ready, now });
  }
  assert.equal(f.api.dispatches.length, 3);
  assert.match(f.api.summaries.join(''), /refresh: queued/);
});

test('overlap with the canary diff refreshes immediately, including renamed/deleted targets', async t => {
  const f = sealedRefreshFixture(t);
  for (const row of [{ filename: 'new-file.js' },
    { filename: 'reviewed.js', previous_filename: 'new-file.js' }]) {
    f.files[0] = row;
    assert.equal((await f.decide()).eligible, true);
  }
  f.payload.files['stranske/Ready'] = { 'reviewed.js': { content: 'stable' } };
  f.files[0] = { filename: 'new-file.js' };
  assert.equal((await f.decide()).eligible, true);
});

test('identical digest across SHAs preserves the exact-head seal even beyond the queue bound', async t => {
  const f = sealedRefreshFixture(t);
  t.mock.method(deliveryPayload, 'readDeliveryPayload', async () => f.payload);
  const body = f.pr.body;
  const state = await f.decide(refreshNow + CANARY_SEALED_REFRESH_WAIT_MS * 3);
  assert.equal(state.eligible, false);
  assert.equal(state.producer_succeeded, true);
  assert.equal(state.unchanged_since, f.record.source_commit);
  assert.equal(f.pr.body, body);
  assert.equal(f.parseDeliveryRecord(f.pr.body).sealed_head_sha, f.pr.head.sha);
});

test('an open candidate for a different plan cannot confirm a full same-payload delivery', async t => {
  const f = sealedRefreshFixture(t);
  t.mock.method(deliveryPayload, 'readDeliveryPayload', async () => f.payload);
  const check = async planId => deferSealedCanaryRefresh({
    state: { ...f.state(), refresh_plan: { plan_scope: 'full', plan_id: planId } },
    payload: f.payload, withRetry: f.withRetry, now: refreshNow,
  });
  const queued = await check('requested-full-plan');
  assert.equal(queued.eligible, false);
  assert.equal(queued.producer_succeeded, false);
  assert.equal(queued.state, 'current-delivery-owned');
  assert.match(queued.queue_reason, /stranske\/Ready#12/);
  const same = await check(f.record.plan_id);
  assert.equal(same.eligible, false);
  assert.equal(same.producer_succeeded, true);
  f.pr.state = 'closed';
  assert.equal((await check('requested-full-plan')).eligible, true);
});

function partialCanaryRefreshFixture(t) {
  const f = sealedRefreshFixture(t);
  const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
  const repository = 'stranske/Template', head = 'd'.repeat(40);
  const current = { ...f.pr, head: { ...f.pr.head, sha: head },
    body: formatDeliveryRecord({ ...f.record, repository,
      source_commit: f.state().sha, head_observed_sha: head, sealed_head_sha: head }) };
  const state = () => ({ ...f.state(), candidates: ['stranske/Ready', repository] });
  const payload = { ...f.payload, files: { ...f.payload.files,
    [repository]: { 'new-file.js': { content: 'new' }, 'reviewed.js': { content: 'stable' } } } };
  t.mock.method(deliveryPayload, 'readDeliveryPayload', async sha => sha === state().sha
    ? payload : { digest: `sha256:${'b'.repeat(64)}`, files: {
      ...payload.files, 'stranske/Ready': { 'new-file.js': { content: 'old' },
        'reviewed.js': { content: 'stable' } },
    } });
  const withRetry = async fn => f.withRetry(client => fn({ ...client, rest: {
    ...client.rest, pulls: { ...client.rest.pulls,
      list: async params => params.repo === 'Template' ? { data: [current] }
        : client.rest.pulls.list(params),
      get: async params => params.repo === 'Template' ? { data: current }
        : client.rest.pulls.get(params),
    },
  } }));
  return { ...f, current, state, payload, withRetry,
    decide: async () => deferSealedCanaryRefresh({ state: state(), payload, withRetry, now: refreshNow }) };
}

test('one current canary does not suppress another required overlapping payload update', async t => {
  const f = partialCanaryRefreshFixture(t);
  f.files[0] = { filename: 'new-file.js' };
  const body = f.current.body;
  const state = await f.decide();
  assert.equal(state.eligible, true);
  assert.notEqual(state.producer_succeeded, true, 'one current head is not a full-set delivery receipt');
  await dispatchCanaryRefresh({ ...f.api, withRetry: f.withRetry, refreshState: state });
  assert.equal(f.api.dispatches.length, 1);
  assert.equal(f.api.dispatches[0].inputs.repos, 'stranske/Ready,stranske/Template');
  assert.equal(f.api.dispatches[0].inputs.force, 'false');
  assert.equal(f.current.body, body, 'the unchanged seal is not rewritten by admission');
});

test('one current canary does not suppress an absent candidate', async t => {
  const f = partialCanaryRefreshFixture(t);
  f.pr.state = 'closed';
  assert.equal((await f.decide()).eligible, true);
});

test('partial current canaries still preserve another protected sealed cycle', async t => {
  const f = partialCanaryRefreshFixture(t);
  const state = await f.decide();
  assert.equal(state.eligible, false);
  assert.equal(state.producer_succeeded, false);
  assert.match(state.queue_reason, /sealed cycle stranske\/Ready/);
  await dispatchCanaryRefresh({ ...f.api, withRetry: f.withRetry, refreshState: state });
  assert.equal(f.api.dispatches.length, 0);
});

test('a complete current canary set remains deduplicated without dispatch', async t => {
  const f = partialCanaryRefreshFixture(t);
  t.mock.method(deliveryPayload, 'readDeliveryPayload', async () => f.payload);
  const state = await f.decide();
  assert.equal(state.eligible, false);
  assert.equal(state.producer_succeeded, true);
  await dispatchCanaryRefresh({ ...f.api, withRetry: f.withRetry, refreshState: state });
  assert.equal(f.api.dispatches.length, 0);
});

test('retained three-canary partial delivery does not become a full-set success receipt', async t => {
  const fixture = require('./fixtures/maint71-canary-refresh.json').partialRefresh;
  const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
  const candidates = Object.keys(fixture.records).sort();
  const bodies = Object.fromEntries(candidates.map(repo => [repo,
    formatDeliveryRecord(fixture.records[repo].record)]));
  t.mock.method(deliveryPayload, 'readDeliveryPayload', async sha => {
    assert.ok(fixture.payloads[sha], 'only the retained immutable source identities are read');
    return fixture.payloads[sha];
  });
  const withRetry = async fn => fn({ rest: { pulls: {
    list: async ({ owner, repo }) => ({ data: [{ number: fixture.records[`${owner}/${repo}`].number,
      head: { ref: 'sync/workflows-candidate' } }] }),
    get: async ({ owner, repo }) => {
      const key = `${owner}/${repo}`, saved = fixture.records[key];
      return { data: { number: saved.number, state: 'open', body: bodies[key],
        head: { ref: 'sync/workflows-candidate', sha: saved.head }, mergeable: true } };
    },
  } } });
  const state = { sha: fixture.source_new, candidates, eligible: true,
    delivery_digest: fixture.payloads[fixture.source_new].digest };
  const result = await deferSealedCanaryRefresh({ state,
    payload: fixture.payloads[fixture.source_new], withRetry, now: Date.parse(fixture.observed_at) });
  assert.equal(result.eligible, true);
  assert.notEqual(result.producer_succeeded, true);
  assert.equal(fixture.records['stranske/Travel-Plan-Permission'].record.source_commit, fixture.source_new);
  assert.equal(fixture.records['stranske/trip-planner'].record.source_commit, fixture.source_old);
});

test('pre-seal Gate failure does not release a queued refresh; unreadable diff fails closed', async t => {
  const f = sealedRefreshFixture(t);
  f.gate.status = 'completed'; f.gate.conclusion = 'failure';
  f.gate.created_at = f.record.sealed_at; f.gate.run_attempt = 1;
  assert.equal((await f.decide()).eligible, false);
  f.pr.changed_files = 2;
  await assert.rejects(f.decide(), /diff_incomplete/);
});

test('a historical identical payload cannot suppress redelivery after a different payload won', () => {
  const old = producerRun({ id: 1, delivery_digest: `sha256:${'a'.repeat(64)}` });
  const newer = producerRun({ id: 2, head_sha: 'b'.repeat(40), delivery_digest: `sha256:${'b'.repeat(64)}`,
    display_title: producerRun().display_title.replace('a'.repeat(40), 'b'.repeat(40)) });
  assert.equal(canaryRefreshDecision({ sha: 'c'.repeat(40), candidates: ['stranske/Ready', 'stranske/Template'],
    deliveryDigest: old.delivery_digest, runs: [newer, old], now: refreshNow }).eligible, true);
});

test('producer success after a queued refresh is not a delivered-digest receipt', async () => {
  const api = refreshHarness();
  const guarded = producerRun({ display_title: `${producerRun().display_title} guard=delivery-v1` });
  const reads = [];
  const withRetry = async fn => fn({ rest: {
    repos: { getCommit: async () => ({ data: { sha: 'a'.repeat(40) } }),
      getContent: async () => ({ data: { content: Buffer.from(JSON.stringify({
        canaries: api.expectedCanaries.map(repo => ({ repo })),
      })).toString('base64') } }) },
    pulls: { list: async () => ({ data: [] }) },
    actions: { listWorkflowRuns: async ({ status }) => ({ data: { workflow_runs: status ? [] : [guarded] } }),
      listJobsForWorkflowRun: () => {} },
  }, paginate: async (method, params) => { reads.push(params); return [
    { steps: [{ name: 'Authorize canary payload mutation', conclusion: 'skipped' }] },
  ]; } });
  assert.equal((await readCanaryRefreshState({ ...api, withRetry })).eligible, true);
  assert.equal(reads.length, 1);
});


test('pinned payload receipt survives main moving between refresh decision and workflow dispatch', async () => {
  const api = refreshHarness({ actions: { listWorkflowRuns: async () => ({ data: {
    workflow_runs: [producerRun({ head_sha: 'b'.repeat(40) })],
  } }) } });
  const state = await readCanaryRefreshState(api);
  assert.equal(state.producer_succeeded, true);
  assert.equal(state.eligible, false);
  assert.equal(state.unchanged_since, 'a'.repeat(40));
});

for (const failingSource of ['current', 'receipt', 'sealed']) {
  test(`digest renderer failure at ${failingSource} falls back to SHA decision`, async t => {
    const logs = [];
    t.mock.method(console, 'log', line => logs.push(line));
    const oldSource = 'b'.repeat(40);
    const api = refreshHarness({ actions: { listWorkflowRuns: async () => ({ data: {
      workflow_runs: [producerRun({ head_sha: oldSource,
        display_title: producerRun().display_title.replace('a'.repeat(40), oldSource) })],
    } }) } });
    if (failingSource === 'sealed') {
      const f = sealedRefreshFixture(t);
      t.mock.method(deliveryPayload, 'readDeliveryPayload', async () => { throw new Error('git snapshot missing'); });
      const state = await f.decide();
      assert.equal(state.eligible, true);
      assert.equal(state.delivery_digest, '');
      assert.equal(state.queue_reason, undefined);
    } else {
      t.mock.method(deliveryPayload, 'readDeliveryPayload', async sha => {
        if (failingSource === 'current' || sha === oldSource) throw new Error('git snapshot missing');
        return { digest: `sha256:${'a'.repeat(64)}`, files: {} };
      });
      const state = await readCanaryRefreshState(api);
      assert.equal(state.delivery_digest, '');
      assert.equal(state.eligible, true, 'old SHA success does not suppress new SHA');
      await dispatchCanaryRefresh({ ...api, refreshState: state });
      assert.equal(api.dispatches.length, 1);
      // The exact same SHA still suppresses delivery under the fallback.
      api.withRetry = async fn => fn({ rest: { repos: {
        getCommit: async () => ({ data: { sha: oldSource } }),
        getContent: async () => ({ data: { content: Buffer.from(JSON.stringify({ canaries:
          api.expectedCanaries.map(repo => ({ repo })) })).toString('base64') } }),
      }, actions: { listWorkflowRuns: async () => ({ data: { workflow_runs: [producerRun({
        display_title: producerRun().display_title.replace('a'.repeat(40), oldSource), head_sha: oldSource,
      })] } }) } } });
      assert.equal((await readCanaryRefreshState(api)).eligible, false);
    }
    assert.ok(logs.includes('refresh: digest unavailable (git snapshot missing); falling back to sha key'));
  });
}

for (const writerActive of [false, true]) {
  test(`Maint 68 prepare digest failure uses SHA fallback with active writer=${writerActive}`, async t => {
    t.mock.method(deliveryPayload, 'readDeliveryPayload', async () => { throw new Error('renderer failed'); });
    const logs = [];
    t.mock.method(console, 'log', line => logs.push(line));
    const api = refreshHarness({ actions: { listWorkflowRuns: async ({ status }) => ({ data: {
      workflow_runs: writerActive && status === 'in_progress' ? [producerRun({
        status: 'in_progress', conclusion: null, id: 999,
      })] : [],
    } }) } });
    const workflow = fs.readFileSync(path.join(__dirname, '../../workflows/maint-68-sync-consumer-repos.yml'), 'utf8');
    const block = workflow.split('      - name: Check content refresh guard')[1]
      .split('      - name: Authorize canary payload mutation')[0];
    const script = block.split('          script: |\n')[1].split('\n')
      .map(line => line.replace(/^ {12}/, '')).join('\n');
    const outputs = {};
    const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
    await new AsyncFunction('require', 'github', 'context', 'core', 'process', script)(
      name => name === 'fs' ? { readFileSync: () => JSON.stringify({ plan_id: '', entries: [], removals: [] }) }
        : name.includes('maint71_merge_sync_prs') ? { readCanaryRefreshState, reportCanaryRefreshDiagnostics: require('../consumer_sync/maint71_merge_sync_prs').reportCanaryRefreshDiagnostics,
          preserveFrozenCanaryRefresh: async () => ({ redirected: false }) }
        : name.includes('github-api-with-retry') ? { createTokenAwareRetry: async () => ({ withRetry: api.withRetry }) }
        : { canaries: api.expectedCanaries.map(repo => ({ repo })) },
      await api.withRetry(client => client), { ...api.context, runId: 1000 },
      { ...api.core, setOutput: (key, value) => { outputs[key] = value; } },
      { env: { SOURCE_COMMIT: 'a'.repeat(40), REFRESH_KEY: '' } },
    );
    assert.equal(outputs.allowed, String(!writerActive));
    assert.ok(logs.includes('refresh: digest unavailable (renderer failed); falling back to sha key'));
    assert.equal(api.dispatches.length, 0, 'prepare never dispatches a workflow');
  });
}


test('an older run ID rerun on a later page is the newest delivered receipt', async () => {
  const old = producerRun({ id: 1, run_attempt: 2, run_started_at: '2026-10-17T11:00:00Z' });
  const newer = producerRun({ id: 2, run_attempt: 1, run_started_at: '2026-10-17T10:00:00Z',
    head_sha: 'b'.repeat(40),
    display_title: producerRun().display_title.replace('a'.repeat(40), 'b'.repeat(40)) });
  const api = refreshHarness({ actions: { listWorkflowRuns: async ({ status, page }) => ({ data: {
    workflow_runs: status ? [] : page === 1 ? Array(100).fill(newer) : [old],
  } }) } });
  const state = await readCanaryRefreshState(api);
  assert.equal(state.producer_succeeded, true);
  assert.equal(state.run_id, 1);
  assert.equal(state.eligible, false, 'the later attempt restored the requested payload');
  const runs = [{ ...newer, delivery_digest: 'B' }, { ...old, delivery_digest: 'A' }];
  assert.equal(canaryRefreshDecision({ runs, sha: 'b'.repeat(40), candidates: api.expectedCanaries,
    deliveryDigest: 'B', now: refreshNow }).eligible, true, 'payload B must repair the rerun rollback');
  // Equal execution timestamps use attempt as the deterministic tie breaker.
  runs[0].run_started_at = runs[1].run_started_at;
  assert.equal(canaryRefreshDecision({ runs, sha: 'b'.repeat(40), candidates: api.expectedCanaries,
    deliveryDigest: 'B', now: refreshNow }).eligible, true);
});

test('Maint 68 force bypasses digest reads after preserving the frozen binding', async () => {
  const workflow = fs.readFileSync(path.join(__dirname, '../../workflows/maint-68-sync-consumer-repos.yml'), 'utf8');
  const guard = workflow.split('      - name: Check content refresh guard')[1]
    .split('      - name: Authorize canary payload mutation')[0];
  assert.match(guard, /FORCE: \$\{\{ inputs.force \|\| false \}\}/);
  const script = guard.split('          script: |\n')[1].split('\n')
    .map(line => line.replace(/^            /, '')).join('\n');
  const outputs = {}, lines = [];
  const core = { notice: line => lines.push(line), setOutput: (key, value) => { outputs[key] = value; },
    summary: { addRaw() { return this; }, async write() {} } };
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
  const execute = new AsyncFunction('core', 'require', 'process', 'github', 'context', script);
  let bindingReads = 0, digestReads = 0;
  const requireGuard = name => name === 'fs' ? { readFileSync: () => '{}' } : name.includes('maint71_merge_sync_prs')
    ? { preserveFrozenCanaryRefresh: async () => { bindingReads++; return { redirected: false }; },
      reportCanaryRefreshDiagnostics: require('../consumer_sync/maint71_merge_sync_prs').reportCanaryRefreshDiagnostics, readCanaryRefreshState: async () => { digestReads++; return ({ eligible: false, producer_succeeded: true,
      delivery_digest: 'unchanged', unchanged_since: 'a'.repeat(40) }) }
      }
    : name.includes('github-api-with-retry') ? { createTokenAwareRetry: async ({ github }) => ({ withRetry: fn => fn(github) }) }
    : { canaries: [{ repo: 'stranske/Ready' }] };
  await execute(core, requireGuard, { env: { FORCE: 'false' } }, {}, { runId: 1 });
  assert.equal(outputs.allowed, 'false', 'the same payload blocks an ordinary refresh');
  assert.match(lines.pop(), /digest unchanged unchanged since/);
  await execute(core, requireGuard, { env: { FORCE: 'true' } }, {}, { runId: 1 });
  assert.equal(bindingReads, 2);
  assert.equal(digestReads, 1, 'force bypasses only digest/history reads');
  assert.equal(outputs.allowed, 'true');
  assert.deepEqual(lines, ['refresh: forced (digest guard bypassed)']);
  assert.match(workflow, /needs.prepare.outputs.refresh_allowed != 'false'/);
});

for (const [branch, dispatchError] of ['sync/workflows-candidate', 'sync/workflows-delivery'].flatMap(branch => [null, 404].map(error => [branch, error]))) {
  test(`refused Gate drains ${branch} through one durable forced restage per head (fallback error=${dispatchError})`, async t => {
    const api = sealedGateHarness(t);
    api.args.pr.head.ref = branch;
    api.state.rerunError = 403;
    api.state.rerunReason = 'This workflow run cannot be retried';
    api.state.dispatchError = dispatchError;
    api.args.context = { repo: { owner: 'stranske', repo: 'Workflows' },
      payload: { repository: { default_branch: 'main' } } };
    const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
    let body = formatDeliveryRecord({ source_commit: 'a'.repeat(40), plan_id: 'sha256:plan', durable_issue_url: 'https://github.com/stranske/Workflows/issues/4117', generation: 'gen', repository: 'stranske/Ready', desired_tree_hash: 'tree', lease_expires_at: '2026-10-20T00:00:00Z' });
    const forced = [], writes = [], options = [], comments = [];
    const baseRetry = api.args.withRetry;
    const evidence = { results: [{ plan_id: 'sha256:plan', source_commit: 'a'.repeat(40) }] };
    api.args.withRetry = (callback, config) => baseRetry(client => {
      const actions = client.rest.actions;
      const list = actions.listWorkflowRuns;
      const dispatch = actions.createWorkflowDispatch;
      actions.getWorkflowRun = async () => ({ data: { status: 'in_progress' } });
      actions.listWorkflowRuns = params => params.workflow_id === 'maint-68-sync-consumer-repos.yml'
        ? { data: { workflow_runs: [{ id: 5000, event: 'workflow_dispatch', head_branch: 'main',
          created_at: new Date().toISOString(), display_title: branch.endsWith('candidate')
            ? 'Maint 68 canary source=abc candidates=stranske/Ready dry=false'
            : `Maint 68 promote sha256:plan ${'a'.repeat(40)}` }] } } : list(params);
      actions.createWorkflowDispatch = params => {
        if (params.workflow_id !== 'maint-68-sync-consumer-repos.yml') return dispatch(params);
        forced.push(params);
        options.push(config);
        if (api.state.forceError) throw new Error('ambiguous dispatch');
        return { status: 204 };
      };
      client.rest.pulls = {
        get: async () => ({ data: { state: 'open', head: { sha: api.args.pr.head.sha }, body } }),
      };
      client.rest.users = { getAuthenticated: async () => ({ data: { login: 'stranske' } }) };
      client.rest.issues = {
        listComments: async () => ({ data: comments }),
        createComment: async params => { comments.push({ body: params.body, user: { login: 'stranske' } }); writes.push(params); return { data: {} }; },
      };
      client.rest.repos = { getCommit: async () => ({ data: { commit: {
        verification: { verified: true, reason: 'valid' },
        message: `Plan scope: source-delta\nScope base SHA: ${'b'.repeat(40)}\nCanary evidence JSON (base64): ${Buffer.from(JSON.stringify(evidence)).toString('base64')}`,
      } } }) };
      return callback(client);
    });
    const result = await requestSealedGate(api.args);
    assert.equal(result.blocked, 'rerun-refused');
    assert.deepEqual(result.forced_restage, { state: 'requested', run_id: 5000, head_sha: 'd'.repeat(40) });
    assert.equal(forced.length, 1);
    assert.equal(forced[0].inputs.force, 'true');
    assert.equal(forced[0].inputs.repos, 'stranske/Ready');
    assert.equal(forced[0].inputs.phase, branch.endsWith('candidate') ? 'canary' : 'promote');
    assert.equal(forced[0].inputs.scope_head_sha, 'a'.repeat(40));
    if (branch.endsWith('delivery')) assert.deepEqual(JSON.parse(forced[0].inputs.canary_evidence_json), evidence);
    else assert.equal(forced[0].inputs.scope_base_sha, 'b'.repeat(40));
    assert.deepEqual(options, [{ maxRetries: 0 }]);
    assert.ok(api.logs.includes('seal: stranske/Ready#4104 rerun refused; forced restage requested run=5000'));
    assert.equal((await requestSealedGate(api.args)).forced_restage.state, 'already-requested');
    assert.equal(forced.length, 1);
    assert.equal(writes.length, 2);
    // A new head follows normal Gate rerun handling; no regeneration by default.
    api.args.pr.head.sha = 'e'.repeat(40);
    api.state.runs = [{ ...api.run, head_branch: branch, head_sha: api.args.pr.head.sha }];
    api.state.rerunError = null;
    assert.equal((await requestSealedGate(api.args)).mode, 'rerun');
    assert.equal(forced.length, 1);
    // A new refusal gets its own bounded claim, even if dispatch is ambiguous.
    api.state.rerunError = 403;
    api.state.forceError = true;
    assert.equal((await requestSealedGate(api.args)).forced_restage.state, 'failed');
    assert.equal((await requestSealedGate(api.args)).forced_restage.state, 'exhausted');
    assert.equal(forced.length, 2);
  });
}

function boundedRestageHarness(t) {
  const api = sealedGateHarness(t);
  const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
  const comments = [], dispatches = [];
  const state = { plan: 'sha256:plan', source: 'a'.repeat(40), runStatus: 'in_progress',
    updatedAt: new Date().toISOString() };
  api.args.context = { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {} };
  api.args.withRetry = async callback => callback({ rest: {
    pulls: { get: async () => ({ data: { state: 'open', head: api.args.pr.head,
      body: formatDeliveryRecord({ source_commit: state.source, plan_id: state.plan,
        durable_issue_url: 'https://github.com/stranske/Workflows/issues/4117', generation: 'gen',
        repository: 'stranske/Ready', desired_tree_hash: 'tree', lease_expires_at: '2026-10-20T00:00:00Z' }) } }) },
    users: { getAuthenticated: async () => ({ data: { login: 'writer' } }) },
    issues: {
      listComments: async () => ({ data: comments }),
      createComment: async ({ body }) => { comments.push({ body, user: { login: 'writer' }, created_at: new Date(Date.now()).toISOString() }); return { data: {} }; },
    },
    repos: { getCommit: async () => ({ data: { commit: { verification: { verified: true, reason: 'valid' }, message: '' } } }) },
    actions: {
      createWorkflowDispatch: async params => {
        dispatches.push(params);
        if (state.error) throw Object.assign(new Error('dispatch failed'), { status: state.error });
      },
      listWorkflowRuns: async () => ({ data: { workflow_runs: state.noRun ? [] : [{ id: 5000, event: 'workflow_dispatch',
        head_branch: 'main', created_at: new Date(Date.now()).toISOString(),
        display_title: 'Maint 68 canary candidates=stranske/Ready dry=false' }] } }),
      getWorkflowRun: async () => ({ data: { status: state.runStatus, updated_at: state.updatedAt } }),
    },
  } });
  const { requestForcedSealRestage } = require('../consumer_sync/maint71_merge_sync_prs');
  return { ...api, state, comments, dispatches, request: () => requestForcedSealRestage(api.args) };
}

test('structural refusal has a two-restage budget across heads; plan or source resets it', async t => {
  const api = boundedRestageHarness(t);
  for (const head of ['d', 'e']) {
    api.args.pr.head.sha = head.repeat(40);
    assert.equal((await api.request()).state, 'requested');
  }
  api.args.pr.head.sha = 'f'.repeat(40);
  assert.equal((await api.request()).state, 'exhausted');
  assert.equal(api.dispatches.length, 2);
  assert.ok(api.logs.includes('seal: stranske/Ready#4104 forced restage exhausted (2/2); drainable=0 — needs owner or a new plan'));
  api.state.plan = 'sha256:new-plan';
  assert.equal((await api.request()).state, 'requested');
  api.state.source = 'b'.repeat(40);
  assert.equal((await api.request()).state, 'requested');
  assert.equal(api.dispatches.length, 4);
  for (const request of api.dispatches) {
    assert.equal(request.inputs.force, 'true');
    assert.equal(request.inputs.repos, 'stranske/Ready');
  }
});

for (const reason of ['failed-dispatch', 'expired-claim', 'active-run', 'recent-completion', 'ambiguous-dispatch']) {
  test(`unchanged-head retry: ${reason}`, async t => {
    const api = boundedRestageHarness(t);
    const { CLAIM_EXPIRY } = require('../consumer_sync/maint71_merge_sync_prs');
    if (reason.includes('dispatch')) api.state.error = reason === 'failed-dispatch' ? 422 : 503;
    if (api.state.error) await assert.rejects(api.request(), /dispatch failed/);
    else assert.equal((await api.request()).state, 'requested');
    api.state.error = null;
    if (['expired-claim', 'recent-completion'].includes(reason)) api.state.runStatus = 'completed';
    if (reason !== 'recent-completion') api.state.updatedAt = new Date(Date.now() - CLAIM_EXPIRY).toISOString();
    if (reason === 'active-run') t.mock.timers.tick(CLAIM_EXPIRY);
    const retry = ['failed-dispatch', 'expired-claim'].includes(reason);
    assert.equal((await api.request()).state, retry ? 'requested' : 'already-requested');
    assert.equal(api.dispatches.length, retry ? 2 : 1);
    if (!retry) assert.ok(api.logs.some(line => /^seal: stranske\/Ready#4104 forced restage already requested .+; expires in .+/.test(line)));
    if (retry) {
      assert.ok(api.logs.includes('seal: stranske/Ready#4104 claim stale, head unchanged; retrying (2/2)'));
      assert.equal((await api.request()).state, 'exhausted');
      assert.equal(api.dispatches.length, 2);
    }
  });
}

test('force reaches the signed rebuild path even for an identical verified tree', () => {
  // The fixtures have no GitHub signing service and cannot mint a real signed SHA.
  // Execute the production reuse guard; verify its false branch calls the signer
  // and publishes the returned SHA rather than preserving the previous head.
  const { spawnSync } = require('node:child_process');
  const workflow = fs.readFileSync(path.join(__dirname, '../../workflows/maint-68-sync-consumer-repos.yml'), 'utf8');
  const block = workflow.slice(workflow.indexOf('          matching_existing=false'),
    workflow.indexOf('          if git diff --cached --quiet'));
  for (const force of ['false', 'true']) {
    const result = spawnSync('bash', ['-c', `${block}\nprintf '%s' "$matching_existing"`], {
      encoding: 'utf8', env: { ...process.env, FORCE: force, existing_pr: '1',
        existing_refreshable: 'true', existing_base: 'base', base_sha: 'base',
        existing_tree: 'identical', desired_tree_hash: 'identical', existing_verified: 'true',
        existing_lifecycle_initialized: 'true', existing_head: 'old-head' },
    });
    assert.equal(result.status, 0, result.stderr);
    assert.ok(result.stdout.endsWith(force === 'true' ? 'false' : 'true'));
  }
  // Dispatch input is bound to the environment used by the guard above.
  assert.match(workflow, /FORCE: \$\{\{ inputs.force \|\| false \}\}/);
  const rebuild = workflow.slice(workflow.indexOf('          if [ "$matching_existing" != "true" ]; then'));
  assert.match(rebuild, /--operation create-commit/);
  assert.ok(rebuild.includes('signed_commit_sha=$(jq -er'));
  assert.ok(rebuild.includes('origin "$signed_commit_sha:refs/heads/$branch_name"'));
});

test('credential rotation does not replenish the forced-restage budget', async t => {
  const api = boundedRestageHarness(t);
  await api.request();
  api.comments.forEach(row => { row.user.login = 'stranske-automation-bot'; });
  api.args.pr.head.sha = 'e'.repeat(40);
  await api.request();
  api.args.pr.head.sha = 'f'.repeat(40);
  assert.equal((await api.request()).state, 'exhausted');
  assert.equal(api.dispatches.length, 2);
});

test('legacy markers use claimed commit plan/source and a new plan resets the count', async t => {
  const api = boundedRestageHarness(t);
  const originalRetry = api.args.withRetry;
  api.args.withRetry = callback => originalRetry(client => {
    client.rest.repos.getCommit = async () => ({ data: { commit: {
      verification: { verified: true, reason: 'valid' },
      message: `Consumer-sync plan ID: sha256:plan\nSource commit: ${'a'.repeat(40)}`,
    } } });
    return callback(client);
  });
  for (const head of ['b', 'c']) api.comments.push({ user: { login: 'stranske-automation-bot' },
    body: `<!-- maint71-forced-restage:stranske/Ready:${head.repeat(40)} -->` });
  assert.equal((await api.request()).state, 'exhausted');
  api.state.plan = 'sha256:new-plan';
  assert.equal((await api.request()).state, 'requested');
  assert.equal(api.dispatches.length, 1);
});

for (const reason of ['missing-receipt', '5xx-dispatch', 'null-run']) {
  test(`unobserved forced restage expires by claim age: ${reason}`, async t => {
    const { CLAIM_EXPIRY } = require('../consumer_sync/maint71_merge_sync_prs');
    const api = boundedRestageHarness(t);
    if (reason === '5xx-dispatch') {
      api.state.error = 503;
      await assert.rejects(api.request(), /dispatch failed/);
      api.state.error = null;
      assert.equal(api.comments.length, 1); // Claim survives the ambiguous failure.
    } else {
      api.state.noRun = true;
      assert.deepEqual(await api.request(), { state: 'requested', run_id: null, head_sha: 'd'.repeat(40) });
      if (reason === 'missing-receipt') api.comments.pop();
    }
    // Modern claims use their ID timestamp even if comment time differs.
    api.comments[0].created_at = new Date(Date.now() + CLAIM_EXPIRY).toISOString();
    t.mock.timers.tick(CLAIM_EXPIRY - 1);
    assert.equal((await api.request()).state, 'already-requested');
    assert.ok(api.logs.includes(`seal: stranske/Ready#4104 forced restage already requested ${CLAIM_EXPIRY - 1}ms; expires in 1ms`));
    assert.equal(api.dispatches.length, 1);
    t.mock.timers.tick(1);
    assert.equal((await api.request()).state, 'requested');
    assert.equal(api.dispatches.length, 2);
    assert.ok(api.logs.includes('seal: stranske/Ready#4104 claim stale, head unchanged; retrying (2/2)'));
    assert.equal((await api.request()).state, 'exhausted');
    assert.equal(api.dispatches.length, 2);
  });
}

test('stray commenter claims cannot consume the forced-restage budget or latch a head', async t => {
  const api = boundedRestageHarness(t);
  await api.request();
  api.comments.forEach(row => { row.user.login = 'stray-commenter'; });
  // Two otherwise valid claims would exhaust the budget without author filtering.
  api.comments.push({ ...api.comments[0] });
  assert.equal((await api.request()).state, 'requested');
  assert.equal(api.dispatches.length, 2);
});

for (const payload of ['{broken', '', 'null', '[]', '{"id":123}']) {
  test(`malformed trusted claim marker is skipped with a warning: ${payload}`, async t => {
    const api = boundedRestageHarness(t);
    api.comments.push({ user: { login: 'writer' },
      body: `<!-- maint71-forced-restage:stranske/Ready:${api.args.pr.head.sha} -->\nClaim: ${payload}` });
    assert.equal((await api.request()).state, 'requested');
    assert.ok(api.logs.includes('seal: stranske/Ready#4104 warning: malformed forced restage claim skipped'));
    assert.equal(api.dispatches.length, 1);
  });
}

test('configured trusted writer claims retain the forced-restage budget', async t => {
  const previous = process.env.TRUSTED_REVIEW_RESOLUTION_ACTORS;
  t.after(() => {
    if (previous === undefined) delete process.env.TRUSTED_REVIEW_RESOLUTION_ACTORS;
    else process.env.TRUSTED_REVIEW_RESOLUTION_ACTORS = previous;
  });
  process.env.TRUSTED_REVIEW_RESOLUTION_ACTORS = ' prior-writer ';
  const api = boundedRestageHarness(t);
  await api.request();
  api.comments.forEach(row => { row.user.login = 'prior-writer'; });
  api.args.pr.head.sha = 'e'.repeat(40);
  await api.request(); // Current token's own login is trusted too.
  api.args.pr.head.sha = 'f'.repeat(40);
  assert.equal((await api.request()).state, 'exhausted');
  assert.equal(api.dispatches.length, 2);
});

test('malformed receipt warns and falls back to claim-age expiry', async t => {
  const { CLAIM_EXPIRY } = require('../consumer_sync/maint71_merge_sync_prs');
  const api = boundedRestageHarness(t);
  await api.request();
  api.comments[1].body = api.comments[1].body.split('\n')[0] + '\n{broken';
  assert.equal((await api.request()).state, 'already-requested');
  assert.ok(api.logs.includes('seal: stranske/Ready#4104 warning: malformed forced restage receipt skipped'));
  t.mock.timers.tick(CLAIM_EXPIRY);
  assert.equal((await api.request()).state, 'requested');
  assert.equal(api.dispatches.length, 2);
});

for (const headOnly of [false, true]) {
  test(`legacy claim without id expires from comment creation (head-only=${headOnly})`, async t => {
    const { CLAIM_EXPIRY } = require('../consumer_sync/maint71_merge_sync_prs');
    const api = boundedRestageHarness(t);
    const originalRetry = api.args.withRetry;
    api.args.withRetry = callback => originalRetry(client => {
      client.rest.repos.getCommit = async () => ({ data: { commit: {
        verification: { verified: true, reason: 'valid' },
        message: `Consumer-sync plan ID: sha256:plan\nSource commit: ${'a'.repeat(40)}`,
      } } });
      return callback(client);
    });
    api.comments.push({ user: { login: 'stranske-automation-bot' }, created_at: new Date(Date.now()).toISOString(),
      body: `<!-- maint71-forced-restage:stranske/Ready:${api.args.pr.head.sha} -->` + (headOnly ? ''
        : `\nClaim: ${JSON.stringify({ head_sha: api.args.pr.head.sha, plan_id: api.state.plan, source_commit: api.state.source })}`) });
    assert.equal((await api.request()).state, 'already-requested');
    assert.ok(api.logs.includes(`seal: stranske/Ready#4104 forced restage already requested 0ms; expires in ${CLAIM_EXPIRY}ms`));
    t.mock.timers.tick(CLAIM_EXPIRY);
    assert.equal((await api.request()).state, 'requested');
    assert.equal(api.dispatches.length, 1);
    assert.equal((await api.request()).state, 'exhausted');
  });
}


test('cached pre-seal resolver on a failed-jobs rerun requires one full Gate rerun', async t => {
  const api = sealedGateHarness(t);
  api.state.runs = [{ ...api.run, run_attempt: 2, run_started_at: '2026-10-17T11:01:00Z' }];
  api.state.jobs = [{ id: 7, name: 'resolve Gate PR context', head_sha: api.run.head_sha,
    run_attempt: 2, status: 'completed', conclusion: 'success',
    started_at: '2026-10-17T10:59:00Z', completed_at: '2026-10-17T10:59:02Z' }];
  assert.deepEqual(await requestSealedGate(api.args), { mode: 'rerun', status: 201, run_id: 4105 });
  assert.equal(api.reruns.length, 1);
  api.state.runs[0].status = 'queued';
  assert.equal((await requestSealedGate(api.args)).mode, 'existing');
  assert.equal(api.reruns.length, 1, 'an active full rerun must not be duplicated');
  api.state.runs[0] = { ...api.state.runs[0], status: 'completed', run_attempt: 3 };
  api.state.jobs[0] = { ...api.state.jobs[0], run_attempt: 3,
    started_at: '2026-10-17T11:02:00Z', completed_at: '2026-10-17T11:02:02Z' };
  assert.equal((await requestSealedGate(api.args)).mode, 'existing');
  assert.equal(api.reruns.length, 1, 'fresh product CI failure remains a blocker, not another rerun');
});

// stranske/Portable-Alpha-Extension-Model#2452 (2026-10-30): the sealing rerun
// of the synchronize Gate succeeded, while the newer `labeled` Gate was cancelled
// by the cancel-in-progress group before its resolver ran. Its freshness could
// never be proven, so promotion of the whole fleet held until a manual rerun.
test('cancelled newest exact-head canary Gate requests a full rerun, not a silent hold', async t => {
  const api = sealedGateHarness(t);
  const olderSuccess = { ...api.run, id: 4000, conclusion: 'success', run_attempt: 2,
    run_started_at: '2026-10-17T11:00:04Z' };
  api.state.runs = [olderSuccess, { ...api.run, conclusion: 'cancelled',
    created_at: '2026-10-17T11:00:05Z', run_started_at: '2026-10-17T11:00:05Z' }];
  api.state.jobs = [{ id: 9, name: 'resolve Gate PR context', head_sha: api.run.head_sha,
    run_attempt: 1, status: 'completed', conclusion: 'cancelled',
    started_at: '2026-10-17T11:00:06Z', completed_at: '2026-10-17T11:00:07Z' }];
  assert.deepEqual(await requestSealedGate(api.args), { mode: 'rerun', status: 201, run_id: 4105 },
    'the older success never stands in for the cancelled newer run');
  assert.deepEqual(api.reruns, [{ owner: 'stranske', repo: 'Ready', run_id: 4105 }]);
  assert.ok(api.logs.includes('seal: stranske/Ready#4104 gate cancelled run=4105 attempt=1; drainable by rerun'));
  api.state.runs[1] = { ...api.state.runs[1], status: 'queued', conclusion: null, run_attempt: 2 };
  assert.deepEqual(await requestSealedGate(api.args), { mode: 'existing', run_id: 4105 });
  api.state.jobs = undefined;
  api.state.runs[1] = { ...api.state.runs[1], status: 'completed', conclusion: 'success',
    run_started_at: '2026-10-17T11:20:00Z' };
  assert.deepEqual(await requestSealedGate(api.args), { mode: 'existing', run_id: 4105 });
  assert.equal(api.reruns.length, 1, 'the green rerun settles through the ordinary checks path');
  assert.equal(api.dispatches.length, 0);
});

test('cancelled Gate reruns stop at the attempt cap and say why', async t => {
  const api = sealedGateHarness(t);
  api.state.runs = [{ ...api.run, conclusion: 'cancelled', run_attempt: CANCELLED_GATE_MAX_ATTEMPT }];
  const result = await requestSealedGate(api.args);
  assert.equal(result.mode, 'failed');
  assert.equal(result.status, 'cancelled');
  assert.match(result.reason, new RegExp(`exhausted \\(${CANCELLED_GATE_MAX_ATTEMPT}/${CANCELLED_GATE_MAX_ATTEMPT}\\); drainable=0`));
  assert.equal(api.reruns.length + api.dispatches.length, 0);
});

test('an active older Gate attempt is awaited rather than cancelled by a rerun of the newer run', async t => {
  const api = sealedGateHarness(t);
  api.state.runs = [{ ...api.run, id: 4000, status: 'in_progress', conclusion: null, run_attempt: 2 },
    { ...api.run, conclusion: 'cancelled' }];
  assert.deepEqual(await requestSealedGate(api.args), { mode: 'existing', run_id: 4000 });
  assert.equal(api.reruns.length + api.dispatches.length, 0);
});

for (const invalid of ['missing', 'duplicate', 'wrong-head', 'wrong-attempt', 'failed', 'bad-time']) {
  test(`resolver ${invalid} evidence never authorizes a Gate request`, async t => {
    const api = sealedGateHarness(t);
    api.state.runs = [{ ...api.run, run_attempt: 2, run_started_at: '2026-10-17T11:01:00Z' }];
    const row = { id: 1, name: 'resolve Gate PR context', head_sha: api.run.head_sha, run_attempt: 2,
      status: 'completed', conclusion: 'success', started_at: '2026-10-17T10:59:00Z',
      completed_at: '2026-10-17T10:59:02Z' };
    api.state.jobs = invalid === 'missing' ? [] : invalid === 'duplicate' ? [row, row] : [row];
    if (invalid === 'wrong-head') row.head_sha = 'e'.repeat(40);
    if (invalid === 'wrong-attempt') row.run_attempt = 1;
    if (invalid === 'failed') row.conclusion = 'failure';
    if (invalid === 'bad-time') row.started_at = 'unknown';
    assert.equal((await requestSealedGate(api.args)).mode, 'failed');
    assert.equal(api.reruns.length + api.dispatches.length, 0);
  });
}

test('workflow security approval is never retried as seal recovery', async t => {
  const api = sealedGateHarness(t);
  api.state.runs[0].conclusion = 'action_required';
  assert.equal((await requestSealedGate(api.args)).status, 'action_required');
  assert.equal(api.reruns.length + api.dispatches.length, 0);
});


for (const [attempt, created, expected] of [
  [1, '2026-10-17T10:59:00Z', 'rerun'],
  [1, '2026-10-17T11:00:00Z', 'rerun'],
  [1, '2026-10-17T11:01:00Z', 'failed'],
  [2, '2026-10-17T10:59:00Z', 'failed'],
]) {
  test(`non-empty legacy inventory: attempt ${attempt} event ${created} stays ${expected}`, async t => {
    const api = sealedGateHarness(t);
    api.state.runs = [{ ...api.run, run_attempt: attempt, created_at: created,
      run_started_at: '2026-10-17T11:02:00Z' }];
    api.state.jobs = [{ id: 4, name: 'legacy job', status: 'completed', conclusion: 'success' }];
    assert.equal((await requestSealedGate(api.args)).mode, expected);
    assert.equal(api.reruns.length, Number(expected === 'rerun'));
    assert.equal(api.dispatches.length, 0);
  });
}

for (const freshness of ['fresh', 'unknown']) {
  test(`security approval hold is explicit with ${freshness} resolver evidence`, async t => {
    const api = sealedGateHarness(t);
    api.state.runs = [{ ...api.run, conclusion: 'action_required',
      run_started_at: '2026-10-17T11:02:00Z' }];
    if (freshness === 'unknown') api.state.jobs = [];
    assert.equal((await requestSealedGate(api.args)).status, 'action_required');
    assert.equal(api.reruns.length + api.dispatches.length, 0);
  });
}

for (const primary of [false, true]) {
  test(`resolver read error ${primary ? 'propagates exhausted primary limit' : 'leaves unknown proof'}`, async t => {
    const api = sealedGateHarness(t);
    const error = Object.assign(new Error(primary ? 'API rate limit exceeded' : 'private diagnostic'),
      { status: primary ? 403 : 502 });
    api.args.withRetry = async callback => callback({ paginate: async () => { throw error; },
      rest: { actions: { listWorkflowRuns: async () => ({ data: { workflow_runs: api.state.runs } }),
        listJobsForWorkflowRun() {} } } });
    if (primary) await assert.rejects(requestSealedGate(api.args), candidate => candidate === error);
    else assert.equal((await requestSealedGate(api.args)).mode, 'failed');
    assert.equal(api.reruns.length + api.dispatches.length, 0);
    assert.ok(api.logs.every(line => !line.includes('private diagnostic')));
  });
}

test('in-run stable canary recovery explicitly retains a false cleanup policy', async () => {
  const api = refreshHarness();
  const canary = refreshCanary({ mergeable_state: 'behind' });
  const result = await refreshStableCanaries({ ...api, cleanupBranches: false,
    canaries: [canary, { ...canary, repo: 'Template' }] });
  assert.equal(result.refresh_dispatched, 1);
  assert.equal(api.dispatches.length, 1);
  assert.equal(api.dispatches[0].inputs.cleanup_branches, 'false');
});


test('accepted canary refresh records a delivery handoff for the refreshed source', async (t) => {
  // Workflows#4466: the handoff follows the refresh. The candidate consistently names source c…, the
  // campaign handoff still says e…, and a successful Maint 68 canary run produced c… for this consumer.
  const refreshed = 'c'.repeat(40);
  const { report, logs } = await reportSelection(t, {
    syncHash: 'candidate', withRecord: true, sourceCommit: refreshed, expectedSourceCommit: 'e'.repeat(40),
    refreshRuns: [{ id: 41992460488, status: 'completed', conclusion: 'success', head_branch: 'main',
      head_sha: refreshed, display_title: `Maint 68 canary full source=${refreshed} candidates=* dry=false` }],
  });
  const row = report.results.find((result) => `${result.owner}/${result.repo}` === 'stranske/Travel-Plan-Permission');
  assert.ok(row, JSON.stringify(report.results));
  assert.equal(row.status, 'delivery_handoff_repin');
  assert.equal(row.delivery_disposition, 'source-repinned');
  assert.equal(row.blocker_owner, 'maint-82');
  assert.equal(row.next_command, 'rerun-with-repinned-handoff');
  assert.equal(row.source_commit, refreshed);
  assert.equal(row.repinned_from, 'e'.repeat(40));
  assert.equal(row.refresh_run_id, 41992460488);
  assert.equal(row.plan_id, `sha256:${'a'.repeat(64)}`);
  assert.equal(report.summary.delivery_handoff_repin, 1);
  assert.equal(report.summary.delivery_contract_blocked, 0);
  assert.equal(report.handoff_records.length, 1);
  const record = report.handoff_records[0];
  assert.equal(record.source_commit, refreshed);
  assert.equal(record.plan_id, `sha256:${'a'.repeat(64)}`);
  assert.equal(record.continuation.class, 'transient');
  assert.equal(record.continuation.lane, 'candidate');
  assert.equal(record.continuation.resume_after, record.observed_at);
  assert.match(logs, /re-pinning the campaign handoff eeeeeeeeeeee -> cccccccccccc/);
  assert.doesNotMatch(logs, /Candidate immutable identity mismatch/);
});

test('a consistent other source with no producing Maint 68 run stays a contract block', async (t) => {
  const { report } = await reportSelection(t, {
    syncHash: 'candidate', withRecord: true, expectedSourceCommit: 'e'.repeat(40),
    refreshRuns: [{ id: 1, status: 'completed', conclusion: 'success', head_branch: 'main',
      head_sha: 'f'.repeat(40), display_title: `Maint 68 canary full source=${'f'.repeat(40)} candidates=* dry=false` }],
  });
  const row = report.results.find((result) => `${result.owner}/${result.repo}` === 'stranske/Travel-Plan-Permission');
  assert.equal(row.status, 'delivery_contract_blocked');
  assert.equal(row.delivery_reason, 'candidate_immutable_identity_mismatch');
  assert.deepEqual(report.handoff_records, []);
});

test('a producing run for another consumer does not re-pin this one', async (t) => {
  const refreshed = 'c'.repeat(40);
  const { report } = await reportSelection(t, {
    syncHash: 'candidate', withRecord: true, sourceCommit: refreshed, expectedSourceCommit: 'e'.repeat(40),
    refreshRuns: [{ id: 2, status: 'completed', conclusion: 'success', head_branch: 'main', head_sha: refreshed,
      display_title: `Maint 68 canary full source=${refreshed} candidates=stranske/trip-planner dry=false` }],
  });
  assert.equal(report.results.find((result) => `${result.owner}/${result.repo}` === 'stranske/Travel-Plan-Permission').status,
    'delivery_contract_blocked');
});

test('Maint 68 verified no-op keeps the existing head source identity in the body', () => {
  // 2026-11-06: a refresh from a newer main with an unchanged plan kept the signed head (trailer
  // `Source commit: 298200cb…`) but relabelled the body with the new source, so Maint 71 failed every
  // canary with canary_refresh_native_scope_mismatch. The body must carry the head's own source.
  const { spawnSync } = require('node:child_process');
  const workflow = fs.readFileSync(path.join(__dirname, '../../workflows/maint-68-sync-consumer-repos.yml'), 'utf8');
  const start = workflow.indexOf('          body_source_commit="$PLAN_SOURCE_COMMIT"');
  const end = workflow.indexOf('          if [ -n "$existing_pr" ] \\\n            && { [ "$matching_existing" != "true" ]', start);
  assert.ok(start >= 0 && end > start, 'no-op source block present');
  const block = workflow.slice(start, end);
  const plan = `sha256:${'a'.repeat(64)}`;
  const run = (message, matching) => spawnSync('bash', ['-c',
    `git() { printf '%s\\n' "$MSG"; }\nmatching_existing=${matching}\nmigrating_legacy_lifecycle=false\n${block}\n`
    + 'printf "%s|%s" "$body_source_commit" "$matching_existing"'], {
    encoding: 'utf8', env: { ...process.env, MSG: message, PLAN_ID: plan, PLAN_SCOPE: 'full',
      PLAN_SOURCE_COMMIT: 'f'.repeat(40), existing_pr: '1716', existing_head: 'h'.repeat(40), SCOPE_BASE_SHA: '' } });
  const trailers = (planId, scope, source, base = 'full') => ['chore: sync workflow templates from Workflows repo', '',
    `Consumer-sync plan ID: ${planId}`, `Plan scope: ${scope}`, `Scope base SHA: ${base}`, `Source commit: ${source}`].join('\n');
  // same plan, head produced from an older source: keep the head's source, keep the head
  let result = run(trailers(plan, 'full', 'c'.repeat(40)), 'true');
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout.trim().split('\n').pop(), `${'c'.repeat(40)}|true`);
  // trailers name another plan: regenerate a signed delivery under this run's source
  result = run(trailers(`sha256:${'b'.repeat(64)}`, 'full', 'c'.repeat(40)), 'true');
  assert.equal(result.stdout.trim().split('\n').pop(), `${'f'.repeat(40)}|false`);
  // another scope base (source-delta plans can share a plan id across bases): regenerate
  assert.equal(run(trailers(plan, 'full', 'c'.repeat(40), 'b'.repeat(40)), 'true').stdout.trim().split('\n').pop(), `${'f'.repeat(40)}|false`);
  // another scope, or a malformed source trailer: regenerate
  assert.equal(run(trailers(plan, 'source-delta', 'c'.repeat(40)), 'true').stdout.trim().split('\n').pop(), `${'f'.repeat(40)}|false`);
  assert.equal(run(trailers(plan, 'full', 'not-a-sha'), 'true').stdout.trim().split('\n').pop(), `${'f'.repeat(40)}|false`);
  // not a no-op: the new commit carries this run's source, so the body does too
  assert.equal(run(trailers(plan, 'full', 'c'.repeat(40)), 'false').stdout.trim().split('\n').pop(), `${'f'.repeat(40)}|false`);
  // every body field that names the source uses the reconciled value; the new commit's trailer does not
  const body = workflow.slice(workflow.indexOf('          sync_marker=$(jq -nc'), workflow.indexOf('**Template hash:**'));
  assert.match(body, /--arg source_sha "\$body_source_commit"/);
  assert.equal((body.match(/--arg source_commit "\$body_source_commit"/g) || []).length, 2);
  assert.match(body, /\*\*Source SHA:\*\* \\`\$body_source_commit\\`/);
  assert.doesNotMatch(body, /PLAN_SOURCE_COMMIT/);
  assert.match(workflow, /\n {10}Source commit: \$PLAN_SOURCE_COMMIT\n/);
});

test('a reassessment profile with a review request posts the in-thread request and a best-effort review request', async () => {
  // Owner decision 2026-11-06: Copilot only re-reviews on request and is often out of capacity.
  // The review request is attempted once with the in-thread request; its failure is reported,
  // never fatal, because the thread drains through the unanswered-reassessment window.
  for (const reviewOutcome of ['ok', 'fails']) {
    const request = {
      schema: 'maint71-review-reassessment/v1', repository: 'stranske/Ready', pr: 593,
      head_sha: 'c'.repeat(40), thread_id: 'PRRT_copilot', plan_id: 'plan-1',
      generation: 'gen-1', source_commit: 'd'.repeat(40), originating_reviewer: 'copilot',
    };
    const record = {
      schema: 'sync-pr-delivery-record/v1', repository: request.repository,
      durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
      plan_id: request.plan_id, generation: request.generation, desired_tree_hash: 'tree-1',
      source_commit: request.source_commit, head_observed_sha: request.head_sha,
      head_observed_at: '2026-09-24T22:00:00Z', lease_expires_at: '2099-01-01T00:00:00Z',
    };
    const pr = { state: 'open', draft: false, auto_merge: null, user: { login: 'stranske-automation-bot' },
      head: { ref: 'deps/sync-dev-versions-test', sha: request.head_sha },
      body: `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->` };
    const thread = { id: request.thread_id, isResolved: false, isOutdated: false,
      comments: { pageInfo: { hasNextPage: false }, nodes: [
        { fullDatabaseId: '4294967298', author: { login: 'copilot-pull-request-reviewer[bot]' }, body: 'Shifted overrides' },
      ] } };
    const comments = [];
    const reviewRequests = [];
    const github = {
      paginate: async () => [],
      rest: {
        pulls: {
          get: async () => ({ data: pr }),
          requestReviewers: async (params) => {
            reviewRequests.push(params.reviewers);
            if (reviewOutcome === 'fails') throw Object.assign(new Error('Reviews may only be requested from collaborators'), { status: 422 });
            return { data: {} };
          },
          createReplyForReviewComment: async ({ body }) => {
            const comment = { id: comments.length + 1, body, created_at: '2026-09-24T22:00:00Z',
              html_url: `https://github.com/stranske/Ready/pull/593#discussion_r${comments.length + 1}`,
              user: { login: 'stranske' } };
            comments.push(comment);
            return { data: comment };
          },
        },
        users: { getAuthenticated: async () => ({ data: { login: 'stranske' } }) },
        issues: { listComments: async () => [], createComment: async () => { throw new Error('no task transport for copilot'); } },
      },
      graphql: async () => ({ repository: { pullRequest: { reviewThreads: { pageInfo: { hasNextPage: false }, nodes: [{
        ...thread, comments: { ...thread.comments, nodes: [...thread.comments.nodes, ...comments.map((comment) => ({
          fullDatabaseId: String(comment.id), body: comment.body, author: comment.user,
          createdAt: comment.created_at, url: comment.html_url }))] } }] } } } }),
    };
    // The checked-in policy no longer asks Copilot for a review (AI-credit cost); keep the
    // mechanism covered with a fixture policy that opts the Copilot profile back in.
    const reviewPolicy = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', '..', 'config', 'consumer_sync_review_policy.json'), 'utf8'));
    reviewPolicy.reviewers.find((profile) => profile.id === 'copilot').reassessment_review_request = ['copilot-pull-request-reviewer[bot]'];
    const reviewPolicyPath = path.join(os.tmpdir(), `review-request-policy-${process.pid}-${reviewOutcome}.json`);
    fs.writeFileSync(reviewPolicyPath, JSON.stringify(reviewPolicy));
    const args = { context: { eventName: 'repository_dispatch', ref: 'refs/heads/main',
      payload: { action: 'maint71-review-reassessment' }, actor: 'stranske' },
      withRetry: (fn) => fn(github), rawRequest: JSON.stringify(request), registeredRepos: [request.repository],
      policyPath: reviewPolicyPath };
    const first = await runReviewReassessment(args);
    assert.equal(first.status, 'review_blocked_reassessment_requested', reviewOutcome);
    assert.equal(first.review_requested, reviewOutcome === 'ok');
    assert.deepEqual(reviewRequests, [['copilot-pull-request-reviewer[bot]']]);
    assert.match(comments[0].body, /@copilot please reassess this specific finding/);
    const second = await runReviewReassessment(args);
    assert.equal(second.status, 'review_blocked_reassessment_reused');
    assert.equal(reviewRequests.length, 1, 'a reused request never re-requests review');
  }
});

test('cleanup absence requires both a missing ref and retained repository access', async () => {
  const { deleteSyncBranch } = require('../consumer_sync/maint71_merge_sync_prs');
  const missing = Object.assign(new Error('Reference does not exist'), { status: 422 });
  const absent = Object.assign(new Error('Not Found'), { status: 404 });
  const calls = [];
  const client = { rest: {
    git: {
      deleteRef: async () => { calls.push('delete'); throw missing; },
      getRef: async () => { calls.push('ref'); throw absent; },
    },
    repos: { get: async () => { calls.push('repo'); return { data: { full_name: 'o/r' } }; } },
  } };
  const args = { owner: 'o', repo: 'r', branch: 'sync/workflows-candidate', withRetry: fn => fn(client) };
  assert.deepEqual(await deleteSyncBranch(args), { already_absent: true });
  assert.deepEqual(calls, ['delete', 'ref', 'repo']);
  client.rest.repos.get = async () => { throw absent; };
  await assert.rejects(deleteSyncBranch(args), error => error === absent);
  client.rest.git.getRef = async () => ({ data: { object: { sha: 'a'.repeat(40) } } });
  await assert.rejects(deleteSyncBranch(args), error => error === missing);
  client.rest.git.getRef = async () => { throw Object.assign(new Error('Forbidden'), { status: 403 }); };
  await assert.rejects(deleteSyncBranch(args), /Forbidden/);
  client.rest.git.deleteRef = async () => { throw new Error('timeout: outcome unknown'); };
  await assert.rejects(deleteSyncBranch(args), /outcome unknown/);
  client.rest.git.deleteRef = async () => {};
  assert.deepEqual(await deleteSyncBranch(args), { already_absent: false });
});

test('outdated reassessment requests one review of the corrected generated workflow', async () => {
  const { createHash } = require('node:crypto');
  const head = 'a'.repeat(40);
  const source = 'b'.repeat(40);
  const priorHead = 'c'.repeat(40);
  const correctedBlob = 'd'.repeat(40);
  const priorBlob = 'e'.repeat(40);
  const finding = 'Use the generated workflow correction';
  const threadPath = '.github/workflows/agents-verify-to-new-pr.yml';
  const sourcePath = `templates/consumer-repo/${threadPath}`;
  const threadId = 'PRRT_outdated';
  const repository = 'stranske/Ready';
  const prNumber = 2536;
  const sourceNumber = 5135;
  const request = { schema: 'maint71-review-reassessment/v1', repository, pr: prNumber,
    head_sha: head, thread_id: threadId, plan_id: 'plan-1', generation: 'generation-1',
    source_commit: source, originating_reviewer: 'codex', request_stage: 'outdated-reassessment',
    source_fix_pr: sourceNumber, finding_sha256: createHash('sha256').update(finding).digest('hex') };
  const record = { schema: 'sync-pr-delivery-record/v1', repository, plan_id: request.plan_id,
    generation: request.generation, source_commit: source, head_observed_sha: head,
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    desired_tree_hash: 'tree-1', head_observed_at: '2026-11-25T09:49:00Z',
    lease_expires_at: '2099-01-01T00:00:00Z' };
  const initial = { state: 'open', draft: false, auto_merge: null, user: { login: 'stranske' },
    base: { ref: 'main' }, head: { ref: 'sync/workflows-candidate', sha: head },
    body: `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->` };
  const reviewer = { login: 'chatgpt-codex-connector' };
  const original = { fullDatabaseId: '4690614016', body: finding, author: reviewer,
    commit: { oid: head }, originalCommit: { oid: priorHead } };
  const sourcePr = { data: { number: sourceNumber, state: 'closed', merged: true,
    merge_commit_sha: source, base: { ref: 'main', repo: { full_name: 'stranske/Workflows' } } } };
  let defect;
  let posts = 0;
  let proofReads = 0;
  const comments = [original];
  const getBranchRules = async () => [];
  const listFiles = async () => [{ filename: defect === 'unrelated-source' ? '.github/workflows/other.yml' : sourcePath,
    status: 'modified' }];
  const client = {
    rest: {
      pulls: {
        get: async ({ repo }) => repo === 'Workflows'
          ? (defect === 'wrong-source' ? { data: { ...sourcePr.data, merge_commit_sha: priorHead } } : sourcePr)
          : { data: { ...initial, head: { ...initial.head, sha: defect === 'stale-head' ||
            (defect === 'post-proof-head-race' && proofReads > 0) ? priorHead : head } } },
        listFiles,
        createReplyForReviewComment: async ({ repo, pull_number, comment_id, body }) => {
          assert.deepEqual([repo, pull_number, comment_id], ['Ready', prNumber, original.fullDatabaseId]);
          assert.match(body, /outdated thread/);
          assert.match(body, /This is a request for reassessment only/);
          assert.match(body, /maint71-review-reassessment:v1/);
          posts++;
          const url = `https://github.com/${repository}/pull/${prNumber}#discussion_r77`;
          const createdAt = '2026-11-25T09:50:00Z';
          comments.push({ fullDatabaseId: '77', author: { login: 'stranske' }, body, createdAt, url });
          return { data: { id: 77, user: { login: 'stranske' }, created_at: createdAt, html_url: url } };
        },
      },
      users: { getAuthenticated: async () => ({ data: { login: defect === 'invalid-writer' ? 'someone' : 'stranske' } }) },
      repos: {
        getBranchRules,
        getBranchProtection: async () => {
          if (defect === 'unknown-policy') throw new Error('unavailable');
          return { data: { required_conversation_resolution: { enabled: defect !== 'not-required' } } };
        },
        compareCommitsWithBasehead: async ({ basehead }) => ({
          data: { status: basehead.startsWith(`${priorHead}...`) ? 'diverged' : 'ahead', behind_by: 0 },
        }),
        getContent: async ({ repo, path: requested, ref }) => {
          proofReads++;
          assert.equal(requested, repo === 'Workflows' ? sourcePath : threadPath);
          return { data: { type: 'file', path: requested,
            sha: ref === priorHead || (ref === head && defect === 'incorrect-blob') ? priorBlob : correctedBlob } };
        },
      },
    },
    paginate: (fn) => fn(),
    graphql: async () => ({ repository: { pullRequest: { reviewThreads: {
      pageInfo: { hasNextPage: false },
      nodes: [{ id: threadId, path: threadPath, isOutdated: defect !== 'active', isResolved: defect === 'resolved',
        comments: { pageInfo: { hasNextPage: defect === 'partial' }, nodes: defect === 'different-finding'
          ? [{ ...original, body: 'Changed finding' }] : comments } }],
    } } } }),
  };
  const invoke = (input = request) => runReviewReassessment({
    context: { eventName: 'repository_dispatch', payload: { action: 'maint71-review-reassessment' },
      ref: 'refs/heads/main', actor: 'stranske' },
    withRetry: (fn) => fn(client), rawRequest: JSON.stringify(input), registeredRepos: [repository],
    policyPath: path.join(__dirname, '..', '..', '..', 'config', 'consumer_sync_review_policy.json'),
  });
  for (const [condition, expected] of [
    ['stale-head', /delivery changed/], ['post-proof-head-race', /delivery changed/],
    ['active', /outdated review thread/], ['resolved', /outdated review thread/],
    ['partial', /inventory is incomplete/], ['different-finding', /digest changed/],
    ['invalid-writer', /writer identity/], ['wrong-source', /exact merged Workflows source/],
    ['unrelated-source', /did not change the finding template/], ['incorrect-blob', /correction is absent/],
    ['not-required', /requires native conversation resolution/],
    ['unknown-policy', /requires native conversation resolution/],
  ]) {
    defect = condition;
    proofReads = 0;
    await assert.rejects(invoke(), expected, condition);
    assert.equal(posts, 0, condition);
  }
  defect = undefined;
  const { request_stage, source_fix_pr, finding_sha256, ...ordinary } = request;
  await assert.rejects(invoke(ordinary), /active review thread is absent/);
  assert.equal((await invoke()).status, 'review_blocked_reassessment_requested');
  assert.equal((await invoke()).status, 'review_blocked_reassessment_reused');
  assert.equal(posts, 1);
  // Also accept an earlier merged Workflows source PR whose merge commit is an ancestor of source_commit.
  const ancestorSha = 'f'.repeat(40);
  sourcePr.data.merge_commit_sha = ancestorSha;
  assert.equal((await invoke()).status, 'review_blocked_reassessment_reused');
  assert.equal(posts, 1);
  // Also support repos.compareCommits fallback: identical passes; behind and 404 reject.
  delete client.rest.repos.compareCommitsWithBasehead;
  let compareMode = 'identical';
  client.rest.repos.compareCommits = async ({ base, head: compareHead }) => {
    assert.equal(base, ancestorSha);
    assert.equal(compareHead, source);
    if (compareMode === '404') throw Object.assign(new Error('Not Found'), { status: 404 });
    return { data: { status: compareMode, behind_by: compareMode === 'behind' ? 2 : 0 } };
  };
  assert.equal((await invoke()).status, 'review_blocked_reassessment_reused');
  compareMode = 'behind';
  await assert.rejects(invoke(), /exact merged Workflows source/);
  compareMode = '404';
  await assert.rejects(invoke(), /exact merged Workflows source/);
  assert.equal(posts, 1);
});

test('outdated finding on a delivered docs path gets one bound outdated-reassessment request', async (t) => {
  const { createHash } = require('node:crypto');
  const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
  const { run } = require('../consumer_sync/maint71_merge_sync_prs');
  const head = 'b0a97ab6fdeb7a5f4d93ac29d65b82d1f97bb418';
  const priorHead = 'd6979b7fb76d4b74b2566db150e438a28fa6cbb5';
  const source = '7cdf6d25a990b3933ea3e4ce90894df42a4060cb';
  const fixMerge = '41a38b415c31e013220c263fbd2f8336efc5c383';
  const correctedBlob = 'd5e6dd10e10014bedf658849727015759cf70250';
  const priorBlob = 'caf4ad39a18dac63b5ffe1445289d3339ef92b83';
  const owner = 'stranske';
  const repo = 'Portable-Alpha-Extension-Model';
  const repository = `${owner}/${repo}`;
  const prNumber = 2569;
  const sourceFixPr = 5657;
  const threadId = 'PRRT_kwDOO15QxM6-8He4';
  const threadPath = 'docs/contracts/tracked-variable-v1.md';
  const sourcePath = `templates/consumer-repo/${threadPath}`;
  const finding = 'P2: Fix tracked-variable-v1.md documentation link';
  const plan = `sha256:${'7'.repeat(64)}`;
  const generation = '74022f1e3cbe';
  const observed = '2026-12-06T06:07:24Z';
  const body = `<!-- workflows-consumer-sync:v1 ${JSON.stringify({
    schema: 'workflows-consumer-sync-pr/v1', consumer_repo: repository,
    plan_id: plan, plan_scope: 'full', scope_base_sha: '', source_commit: source,
    source_sha: source, template_hash: generation, sync_phase: 'canary',
  })} -->\n` + formatDeliveryRecord({
    schema: 'sync-pr-delivery-record/v1', repository, plan_id: plan,
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    generation, desired_tree_hash: '6af375967d90de7a9db424c8c2945e6f87c55577',
    source_commit: source, head_observed_sha: head, head_observed_at: observed,
    lease_expires_at: '2099-01-01T00:00:00Z', delivery_state: 'staging',
    review_started_at: '', sealed_at: '', sealed_head_sha: '',
  });
  const candidate = {
    number: prNumber, title: 'Sync workflows', state: 'open', draft: false, auto_merge: null,
    mergeable: true, mergeable_state: 'clean', created_at: '2026-12-03T01:00:00Z',
    updated_at: observed, user: { login: 'stranske' },
    base: { ref: 'main', repo: { full_name: repository, default_branch: 'main' } },
    head: { ref: 'sync/workflows-candidate', sha: head, repo: { full_name: repository } },
    body,
  };
  const sourcePr = {
    number: sourceFixPr, state: 'closed', merged: true, merged_at: '2026-12-03T08:05:09Z',
    merge_commit_sha: fixMerge,
    base: { ref: 'main', repo: { full_name: 'stranske/Workflows' } },
  };
  const threadComments = [{
    id: 'PRRC_origin', fullDatabaseId: '4778936543', body: finding,
    author: { login: 'chatgpt-codex-connector' },
    createdAt: '2026-12-03T02:11:15Z', updatedAt: '2026-12-03T02:11:15Z',
    path: threadPath, url: `https://github.com/${repository}/pull/${prNumber}#discussion_r4778936543`,
    commit: { oid: priorHead }, originalCommit: { oid: priorHead },
  }];
  const postedBodies = [];
  const github = {
    rest: {
      users: { getAuthenticated: async () => ({ data: { login: 'stranske' } }) },
      pulls: {
        list: async (params) => ({ data: params.repo === repo && params.state === 'open' ? [structuredClone(candidate)] : [] }),
        get: async ({ repo: r, pull_number }) => {
          if (r === 'Workflows' && pull_number === sourceFixPr) return { data: structuredClone(sourcePr) };
          return { data: structuredClone(candidate) };
        },
        listFiles: async ({ repo: r, pull_number }) => {
          if (r === 'Workflows' && pull_number === sourceFixPr) {
            return { data: [{ filename: sourcePath, status: 'modified' }] };
          }
          return { data: [{ filename: threadPath, status: 'modified' }] };
        },
        createReplyForReviewComment: async ({ owner: o, repo: r, pull_number, comment_id, body: replyBody }) => {
          assert.deepEqual([o, r, pull_number, comment_id], [owner, repo, prNumber, '4778936543']);
          postedBodies.push(replyBody);
          const id = 9900 + postedBodies.length;
          const url = `https://github.com/${repository}/pull/${prNumber}#discussion_r${id}`;
          const createdAt = '2026-12-06T12:00:00Z';
          threadComments.push({
            id: `PRRC_${id}`, fullDatabaseId: String(id), body: replyBody,
            author: { login: 'stranske' }, createdAt, updatedAt: createdAt, path: threadPath, url,
          });
          return { data: { id, user: { login: 'stranske' }, created_at: createdAt, html_url: url } };
        },
      },
      git: {
        getRef: async () => ({ data: { object: { sha: head } } }),
        getCommit: async () => ({ data: {
          sha: head, tree: { sha: '6af375967d90de7a9db424c8c2945e6f87c55577' },
          verification: { verified: true, reason: 'valid' },
          message: `Consumer-sync plan ID: ${plan}\nPlan scope: full\nScope base SHA: full\nSource commit: ${source}`,
        } }),
      },
      repos: {
        get: async () => ({ data: { default_branch: 'main' } }),
        getCombinedStatusForRef: async () => ({ data: { statuses: [] } }),
        getBranchRules: async () => ({ data: [] }),
        getBranchProtection: async () => ({ data: {
          required_status_checks: { contexts: ['Gate / gate'] },
          required_conversation_resolution: { enabled: true },
        } }),
        listCommits: async ({ repo: r, sha, path: p }) => {
          assert.equal(r, 'Workflows');
          assert.equal(sha, source);
          assert.equal(p, sourcePath);
          return { data: [{ sha: fixMerge }] };
        },
        listPullRequestsAssociatedWithCommit: async ({ repo: r, commit_sha }) => {
          assert.equal(r, 'Workflows');
          assert.equal(commit_sha, fixMerge);
          return { data: [structuredClone(sourcePr)] };
        },
        compareCommitsWithBasehead: async ({ repo: r, basehead }) => {
          assert.equal(r, 'Workflows');
          assert.equal(basehead, `${fixMerge}...${source}`);
          return { data: { status: 'ahead', behind_by: 0, ahead_by: 51 } };
        },
        getContent: async ({ repo: r, path: requested, ref }) => {
          if (r === 'Workflows' && requested === sourcePath && ref === source) {
            return { data: { type: 'file', path: requested, sha: correctedBlob } };
          }
          if (r === repo && requested === threadPath && ref === head) {
            return { data: { type: 'file', path: requested, sha: correctedBlob } };
          }
          if (r === repo && requested === threadPath && ref === priorHead) {
            return { data: { type: 'file', path: requested, sha: priorBlob } };
          }
          throw Object.assign(new Error('Not Found'), { status: 404 });
        },
      },
      checks: { listForRef: async () => ({ data: { check_runs: [] } }) },
      issues: { listComments: async () => ({ data: [] }) },
    },
    paginate: async (method, params) => {
      if (method === github.rest.pulls.list) {
        return params.repo === repo && params.state === 'open' ? [structuredClone(candidate)] : [];
      }
      if (method === github.rest.checks.listForRef) {
        return [{ name: 'Gate / gate', status: 'completed', conclusion: 'success' }];
      }
      if (method === github.rest.repos.getBranchRules) return [];
      if (method === github.rest.repos.listPullRequestsAssociatedWithCommit) {
        return (await github.rest.repos.listPullRequestsAssociatedWithCommit(params)).data;
      }
      if (method === github.rest.pulls.listFiles) {
        return (await github.rest.pulls.listFiles(params)).data;
      }
      if (method === github.rest.issues.listComments) return [];
      throw new Error(`unexpected paginate call for ${method?.name || 'unknown'}`);
    },
    graphql: async () => ({
      repository: {
        pullRequest: {
          state: 'OPEN', headRefOid: head, body,
          reviewThreads: {
            pageInfo: { hasNextPage: false },
            nodes: [{
              id: threadId, path: threadPath, isResolved: false, isOutdated: true,
              comments: { pageInfo: { hasNextPage: false }, nodes: structuredClone(threadComments) },
            }],
          },
        },
      },
    }),
  };
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-outdated-docs-'));
  const reportPath = path.join(dir, 'report.json');
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const retryHelpers = require('../github-api-with-retry');
  t.mock.method(retryHelpers, 'createTokenAwareRetry', async () => null);
  t.mock.method(retryHelpers, 'withRetry', async (fn) => fn(github));
  const env = {
    REGISTERED_REPOS_INPUT: repository, REPOS_INPUT: repository,
    OWNER_PR_PAT: 'test-owner-token', TRUSTED_SYNC_ACTORS: 'stranske',
    CLEANUP_BRANCHES_INPUT: 'false', AUTO_MERGE_INPUT: 'true', DRY_RUN_INPUT: 'false',
    ACTIVE_SYNC_HASH_INPUT: 'candidate', EXPECTED_PLAN_ID_INPUT: plan,
    EXPECTED_SOURCE_COMMIT_INPUT: source, EXPECTED_PLAN_SCOPE_INPUT: 'full',
    SYNC_PR_MERGE_REPORT_JSON: reportPath, EVIDENCE_ONLY_INPUT: 'false',
    RESOLUTION_ONLY_INPUT: 'false', PREPARE_ONLY_INPUT: 'true',
    CONSUMER_SYNC_REVIEW_POLICY_PATH: path.resolve(__dirname, '../../../config/consumer_sync_review_policy.json'),
  };
  const saved = Object.fromEntries(Object.keys(env).map((key) => [key, process.env[key]]));
  t.after(() => {
    for (const [key, value] of Object.entries(saved)) {
      if (value === undefined) delete process.env[key]; else process.env[key] = value;
    }
  });
  Object.assign(process.env, env);
  const runPass = async () => {
    const failures = [];
    await run({
      github,
      context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {}, eventName: 'workflow_dispatch', runId: 5763 },
      core: {
        notice() {}, warning() {}, setFailed: (message) => failures.push(message),
        summary: { addRaw() { return this; }, async write() {} },
      },
    });
    assert.deepEqual(failures, []);
    return JSON.parse(fs.readFileSync(reportPath, 'utf8'));
  };

  // First Maint 71 pass posts exactly one bound outdated-reassessment request.
  const firstReport = await runPass();
  assert.equal(postedBodies.length, 1);
  assert.match(postedBodies[0], /maint71-review-reassessment:v1/);
  assert.match(postedBodies[0], /outdated thread/);
  assert.match(postedBodies[0], new RegExp(`Workflows #${sourceFixPr}`));
  assert.match(postedBodies[0], /This is a request for reassessment only/);
  const firstRow = firstReport.results.find((row) => row.repo === repo);
  assert.equal(firstRow.status, 'merge_blocked_repository_policy');
  assert.equal(firstRow.outdated_reassessments.length, 1);
  assert.equal(firstRow.outdated_reassessments[0].status, 'review_blocked_reassessment_requested');
  assert.equal(firstRow.outdated_reassessments[0].request_stage, 'outdated-reassessment');
  assert.equal(firstRow.outdated_reassessments[0].source_fix_pr, sourceFixPr);
  assert.equal(
    firstRow.outdated_reassessments[0].finding_sha256,
    createHash('sha256').update(finding).digest('hex'),
  );

  // Second Maint 71 pass reuses the existing bound request without posting a duplicate.
  const secondReport = await runPass();
  assert.equal(postedBodies.length, 1);
  const secondRow = secondReport.results.find((row) => row.repo === repo);
  assert.equal(secondRow.status, 'merge_blocked_repository_policy');
  assert.equal(secondRow.outdated_reassessments.length, 1);
  assert.equal(secondRow.outdated_reassessments[0].status, 'review_blocked_reassessment_reused');
});

test('outdated finding on a root-owned synced docs path falls back to manifest source path', async () => {
  const { createHash } = require('node:crypto');
  const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
  const { triggerOutdatedReassessments } = require('../consumer_sync/maint71_merge_sync_prs');
  const policy = require('../../../config/consumer_sync_review_policy.json');
  const head = 'b0a97ab6fdeb7a5f4d93ac29d65b82d1f97bb418';
  const priorHead = 'd6979b7fb76d4b74b2566db150e438a28fa6cbb5';
  const source = '7cdf6d25a990b3933ea3e4ce90894df42a4060cb';
  const fixMerge = '41a38b415c31e013220c263fbd2f8336efc5c383';
  const correctedBlob = 'd5e6dd10e10014bedf658849727015759cf70250';
  const priorBlob = 'caf4ad39a18dac63b5ffe1445289d3339ef92b83';
  const owner = 'stranske';
  const repo = 'Portable-Alpha-Extension-Model';
  const repository = `${owner}/${repo}`;
  const prNumber = 2569;
  const sourceFixPr = 5657;
  const threadId = 'PRRT_kwDOO15QxM6-8He4';
  const threadPath = 'docs/contracts/tracked-variable-v1.md';
  const finding = 'P2: Fix tracked-variable-v1.md link';
  const deliveryRecord = {
    schema: 'sync-pr-delivery-record/v1', repository, plan_id: `sha256:${'7'.repeat(64)}`,
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    generation: '74022f1e3cbe', desired_tree_hash: 'tree-1',
    source_commit: source, head_observed_sha: head, head_observed_at: '2026-12-06T06:07:24Z',
    lease_expires_at: '2099-01-01T00:00:00Z',
  };
  const pr = {
    number: prNumber, state: 'open', draft: false, auto_merge: null, user: { login: 'stranske' },
    base: { ref: 'main' }, head: { ref: 'sync/workflows-candidate', sha: head },
    body: formatDeliveryRecord(deliveryRecord),
  };
  const futureMerge = '9'.repeat(40);
  const newerFuturePr = {
    number: sourceFixPr + 10, state: 'closed', merged: true, merged_at: '2026-12-06T09:00:00Z',
    merge_commit_sha: futureMerge,
    base: { ref: 'main', repo: { full_name: 'stranske/Workflows' } },
  };
  const sourcePr = {
    number: sourceFixPr, state: 'closed', merged: true, merged_at: '2026-12-03T08:05:09Z',
    merge_commit_sha: fixMerge,
    base: { ref: 'main', repo: { full_name: 'stranske/Workflows' } },
  };
  const threadComments = [{
    fullDatabaseId: '4778936543', body: finding, author: { login: 'chatgpt-codex-connector' },
    createdAt: '2026-12-03T02:11:15Z', updatedAt: '2026-12-03T02:11:15Z',
    url: `https://github.com/${repository}/pull/${prNumber}#discussion_r4778936543`,
    commit: { oid: priorHead }, originalCommit: { oid: priorHead },
  }];
  let posts = 0;
  let futureCompareCalls = 0;
  const client = {
    rest: {
      users: { getAuthenticated: async () => ({ data: { login: 'stranske' } }) },
      pulls: {
        get: async ({ repo: r, pull_number }) => ({
          data: r === 'Workflows' ? (pull_number === sourceFixPr ? sourcePr : newerFuturePr) : pr,
        }),
        listFiles: async () => ({ data: [{ filename: threadPath, status: 'modified' }] }),
        createReplyForReviewComment: async ({ body }) => {
          posts += 1;
          const url = `https://github.com/${repository}/pull/${prNumber}#discussion_r8801`;
          const createdAt = '2026-12-06T12:00:00Z';
          threadComments.push({ fullDatabaseId: '8801', author: { login: 'stranske' }, body, createdAt, url });
          return { data: { id: 8801, user: { login: 'stranske' }, created_at: createdAt, html_url: url } };
        },
      },
      repos: {
        getBranchRules: async () => ({ data: [] }),
        getBranchProtection: async () => ({ data: { required_conversation_resolution: { enabled: true } } }),
        listCommits: async ({ path: p }) => {
          assert.equal(p, threadPath);
          return { data: [{ sha: futureMerge }, { sha: fixMerge }] };
        },
        listPullRequestsAssociatedWithCommit: async ({ commit_sha }) => ({
          data: commit_sha === futureMerge ? [newerFuturePr] : [newerFuturePr, sourcePr],
        }),
        compareCommitsWithBasehead: async ({ basehead }) => {
          if (basehead.startsWith(`${futureMerge}...`)) {
            futureCompareCalls += 1;
            throw Object.assign(new Error('Not Found'), { status: 404 });
          }
          return { data: { status: 'ahead', behind_by: 0 } };
        },
        getContent: async ({ repo: r, path: requested, ref }) => {
          // Real Workflows layout: templates/consumer-repo/docs/contracts/tracked-variable-v1.md does not exist.
          if (r === 'Workflows' && requested === `templates/consumer-repo/${threadPath}`) {
            throw Object.assign(new Error('Not Found'), { status: 404 });
          }
          if (r === 'Workflows' && requested === threadPath && ref === source) {
            return { data: { type: 'file', path: requested, sha: correctedBlob } };
          }
          if (r === repo && requested === threadPath) {
            return { data: { type: 'file', path: requested, sha: ref === priorHead ? priorBlob : correctedBlob } };
          }
          throw Object.assign(new Error('Not Found'), { status: 404 });
        },
      },
    },
    paginate: async (fn, params) => (await fn(params)).data,
    graphql: async () => ({
      repository: {
        pullRequest: {
          reviewThreads: {
            pageInfo: { hasNextPage: false },
            nodes: [{
              id: threadId, path: threadPath, isResolved: false, isOutdated: true,
              comments: { pageInfo: { hasNextPage: false }, nodes: structuredClone(threadComments) },
            }],
          },
        },
      },
    }),
  };
  const connection = () => ({
    pageInfo: { hasNextPage: false },
    nodes: [
      {
        id: 'PRRT_human_outdated', path: threadPath, isResolved: false, isOutdated: true,
        comments: {
          pageInfo: { hasNextPage: false },
          nodes: [{
            fullDatabaseId: '4778936500', body: 'Human comment', author: { login: 'octocat' },
            createdAt: '2026-12-03T02:00:00Z', updatedAt: '2026-12-03T02:00:00Z',
            url: `https://github.com/${repository}/pull/${prNumber}#discussion_r4778936500`,
          }],
        },
      },
      {
        id: threadId, path: threadPath, isResolved: false, isOutdated: true,
        comments: { pageInfo: { hasNextPage: false }, nodes: structuredClone(threadComments) },
      },
    ],
  });
  const first = await triggerOutdatedReassessments({
    owner, repo, pr, deliveryRecord, connection: connection(),
    reviewerProfiles: policy.reviewers, withRetry: (fn) => fn(client),
  });
  assert.equal(posts, 1);
  assert.equal(first.length, 1);
  assert.equal(futureCompareCalls, 1);
  assert.equal(first[0].source_fix_pr, sourceFixPr);
  assert.equal(first[0].status, 'review_blocked_reassessment_requested');
  assert.equal(first[0].finding_sha256, createHash('sha256').update(finding).digest('hex'));
  const second = await triggerOutdatedReassessments({
    owner, repo, pr, deliveryRecord, connection: connection(),
    reviewerProfiles: policy.reviewers, withRetry: (fn) => fn(client),
  });
  assert.equal(posts, 1);
  assert.equal(second[0].status, 'review_blocked_reassessment_reused');
});

test('outdated finding on a file inside a root-owned synced directory resolves to delivered source', async () => {
  const { createHash } = require('node:crypto');
  const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
  const { triggerOutdatedReassessments } = require('../consumer_sync/maint71_merge_sync_prs');
  const policy = require('../../../config/consumer_sync_review_policy.json');
  const head = 'b0a97ab6fdeb7a5f4d93ac29d65b82d1f97bb418';
  const priorHead = 'd6979b7fb76d4b74b2566db150e438a28fa6cbb5';
  const source = '7cdf6d25a990b3933ea3e4ce90894df42a4060cb';
  const fixMerge = '41a38b415c31e013220c263fbd2f8336efc5c383';
  const correctedBlob = 'd5e6dd10e10014bedf658849727015759cf70250';
  const priorBlob = 'caf4ad39a18dac63b5ffe1445289d3339ef92b83';
  const owner = 'stranske';
  const repo = 'Portable-Alpha-Extension-Model';
  const repository = `${owner}/${repo}`;
  const prNumber = 2570;
  const sourceFixPr = 5760;
  const threadId = 'PRRT_kwDOO15QxM6-8He9';
  const threadPath = '.github/actions/agent-run-base/action.yml';
  const siblingThreadPath = '.github/actions/agent-run-base-extra/action.yml';
  const finding = 'P2: Harden agent-run-base action.yml shell quoting';
  const deliveryRecord = {
    schema: 'sync-pr-delivery-record/v1', repository, plan_id: `sha256:${'8'.repeat(64)}`,
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    generation: '74022f1e3cbf', desired_tree_hash: 'tree-2',
    source_commit: source, head_observed_sha: head, head_observed_at: '2026-12-06T06:07:24Z',
    lease_expires_at: '2099-01-01T00:00:00Z',
  };
  const pr = {
    number: prNumber, state: 'open', draft: false, auto_merge: null, user: { login: 'stranske' },
    base: { ref: 'main' }, head: { ref: 'sync/workflows-candidate', sha: head },
    body: formatDeliveryRecord(deliveryRecord),
  };
  const sourcePr = {
    number: sourceFixPr, state: 'closed', merged: true, merged_at: '2026-12-05T08:05:09Z',
    merge_commit_sha: fixMerge,
    base: { ref: 'main', repo: { full_name: 'stranske/Workflows' } },
  };
  const threadComments = [{
    fullDatabaseId: '4778936601', body: finding, author: { login: 'chatgpt-codex-connector' },
    createdAt: '2026-12-05T02:11:15Z', updatedAt: '2026-12-05T02:11:15Z',
    url: `https://github.com/${repository}/pull/${prNumber}#discussion_r4778936601`,
    commit: { oid: priorHead }, originalCommit: { oid: priorHead },
  }];
  let posts = 0;
  const listedCommitPaths = [];
  const client = {
    rest: {
      users: { getAuthenticated: async () => ({ data: { login: 'stranske' } }) },
      pulls: {
        get: async ({ repo: r }) => ({ data: r === 'Workflows' ? sourcePr : pr }),
        listFiles: async () => ({ data: [{ filename: threadPath, status: 'modified' }] }),
        createReplyForReviewComment: async ({ body }) => {
          posts += 1;
          const url = `https://github.com/${repository}/pull/${prNumber}#discussion_r8802`;
          const createdAt = '2026-12-06T12:00:00Z';
          threadComments.push({ fullDatabaseId: '8802', author: { login: 'stranske' }, body, createdAt, url });
          return { data: { id: 8802, user: { login: 'stranske' }, created_at: createdAt, html_url: url } };
        },
      },
      repos: {
        getBranchRules: async () => ({ data: [] }),
        getBranchProtection: async () => ({ data: { required_conversation_resolution: { enabled: true } } }),
        listCommits: async ({ path: p }) => {
          listedCommitPaths.push(p);
          assert.equal(p, threadPath);
          return { data: [{ sha: fixMerge }] };
        },
        listPullRequestsAssociatedWithCommit: async () => ({ data: [sourcePr] }),
        compareCommitsWithBasehead: async () => ({ data: { status: 'ahead', behind_by: 0 } }),
        getContent: async ({ repo: r, path: requested, ref }) => {
          // Real Workflows layout: .github/actions/agent-run-base/ is root-owned with no template copy.
          if (r === 'Workflows' && requested.startsWith('templates/consumer-repo/')) {
            throw Object.assign(new Error('Not Found'), { status: 404 });
          }
          if (r === 'Workflows' && requested === threadPath && ref === source) {
            return { data: { type: 'file', path: requested, sha: correctedBlob } };
          }
          if (r === repo && requested === threadPath) {
            return { data: { type: 'file', path: requested, sha: ref === priorHead ? priorBlob : correctedBlob } };
          }
          throw Object.assign(new Error('Not Found'), { status: 404 });
        },
      },
    },
    paginate: async (fn, params) => (await fn(params)).data,
    graphql: async () => ({
      repository: {
        pullRequest: {
          reviewThreads: {
            pageInfo: { hasNextPage: false },
            nodes: [{
              id: threadId, path: threadPath, isResolved: false, isOutdated: true,
              comments: { pageInfo: { hasNextPage: false }, nodes: structuredClone(threadComments) },
            }],
          },
        },
      },
    }),
  };
  const connection = () => ({
    pageInfo: { hasNextPage: false },
    nodes: [
      {
        id: 'PRRT_sibling_dir_prefix', path: siblingThreadPath, isResolved: false, isOutdated: true,
        comments: {
          pageInfo: { hasNextPage: false },
          nodes: [{
            fullDatabaseId: '4778936600', body: 'P2: Sibling path outside manifest dir',
            author: { login: 'chatgpt-codex-connector' },
            createdAt: '2026-12-05T02:00:00Z', updatedAt: '2026-12-05T02:00:00Z',
            url: `https://github.com/${repository}/pull/${prNumber}#discussion_r4778936600`,
            commit: { oid: priorHead }, originalCommit: { oid: priorHead },
          }],
        },
      },
      {
        id: threadId, path: threadPath, isResolved: false, isOutdated: true,
        comments: { pageInfo: { hasNextPage: false }, nodes: structuredClone(threadComments) },
      },
    ],
  });
  const first = await triggerOutdatedReassessments({
    owner, repo, pr, deliveryRecord, connection: connection(),
    reviewerProfiles: policy.reviewers, withRetry: (fn) => fn(client),
  });
  assert.equal(posts, 1);
  assert.deepEqual(listedCommitPaths, [threadPath]);
  assert.equal(first.length, 2);
  assert.deepEqual(first[0], {
    thread_id: 'PRRT_sibling_dir_prefix',
    path: siblingThreadPath,
    status: 'skipped',
    reason: 'no_workflows_source_fix_pr',
  });
  assert.equal(first[1].source_fix_pr, sourceFixPr);
  assert.equal(first[1].status, 'review_blocked_reassessment_requested');
  assert.equal(first[1].finding_sha256, createHash('sha256').update(finding).digest('hex'));
  const second = await triggerOutdatedReassessments({
    owner, repo, pr, deliveryRecord, connection: connection(),
    reviewerProfiles: policy.reviewers, withRetry: (fn) => fn(client),
  });
  assert.equal(posts, 1);
  assert.equal(second[1].status, 'review_blocked_reassessment_reused');
});

test('canary review routing resolves synced directory files and skips consumer-only files under directory targets', async () => {
  const { routeCanaryReviewUpstream } = require('../consumer_sync/maint71_merge_sync_prs');
  const { parseManifestSyncedSourceEntries } = require('../consumer_sync/sync_pr_merge_contract');
  const manifestEntries = parseManifestSyncedSourceEntries(`
scripts:
  - source: overrides/sample-pilot
    source_tree: template
    target: .github/workflows
    is_directory: true
actions:
  - source: .github/actions/agent-run-base/
    source_tree: root
    is_directory: true
`);
  const posted = [];
  const github = {
    rest: {
      users: { getAuthenticated: async () => ({ data: { login: 'maint71-bot' } }) },
      repos: {
        listCommits: async ({ path: requested }) => ({
          data: requested === '.github/actions/agent-run-base/action.yml' ? [{ sha: 'a'.repeat(40) }] : [],
        }),
        listPullRequestsAssociatedWithCommit: async () => ({
          data: [{ number: 5766, merged_at: '2026-12-06T10:00:00Z', base: { repo: { full_name: 'stranske/Workflows' } } }],
        }),
      },
      issues: {
        listComments: async () => ({ data: [] }),
        createComment: async (params) => posted.push(params),
      },
    },
    paginate: async (fn, params) => (await fn(params)).data,
  };
  const routed = await routeCanaryReviewUpstream({
    canary: {
      owner: 'stranske',
      repo: 'Ready',
      pr: 12,
      threads: [
        {
          id: 'PRRT_local_workflow',
          path: '.github/workflows/consumer-local.yml',
          isResolved: false,
          isOutdated: false,
          comments: { nodes: [{ url: 'https://github.com/stranske/Ready/pull/12#discussion_r1' }] },
        },
        {
          id: 'PRRT_action_dir',
          path: '.github/actions/agent-run-base/action.yml',
          isResolved: false,
          isOutdated: false,
          comments: { nodes: [{ url: 'https://github.com/stranske/Ready/pull/12#discussion_r2' }] },
        },
      ],
    },
    manifestEntries,
    withRetry: async (fn) => fn(github),
    context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: { repository: { default_branch: 'main' } } },
  });
  assert.deepEqual(routed, [{
    source_path: '.github/actions/agent-run-base/action.yml',
    thread_id: 'PRRT_action_dir',
    pr: 5766,
  }]);
  assert.equal(posted.length, 1);
  assert.equal(posted[0].issue_number, 5766);
});

test('retired exact LMS campaign is refused before API and receiver handling', async t => {
  const { run } = require('../consumer_sync/maint71_merge_sync_prs');
  const previous = process.env.EXPECTED_PLAN_ID_INPUT;
  t.after(() => {
    if (previous === undefined) delete process.env.EXPECTED_PLAN_ID_INPUT;
    else process.env.EXPECTED_PLAN_ID_INPUT = previous;
  });
  process.env.EXPECTED_PLAN_ID_INPUT =
    'sha256:85d52756110e5b601217807165f26daad2dcf0f8f9d50a6df6c84e184882a2f1';
  await assert.rejects(run({}), /retired_lms_pr46_delivery/);
});
