'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const deliveryPayload = require('../consumer_sync/consumer_delivery_digest');
test.beforeEach(t => t.mock.method(deliveryPayload, 'readDeliveryPayload', async (sha, repos) => ({
  digest: `sha256:${sha[0].repeat(64)}`,
  files: Object.fromEntries(repos.map(repo => [repo, {}])),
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
  planMaint71Continuations,
  selectMaint71ContinuationRepos,
} = require('../consumer_sync/sync_dependency_campaign');

const {
  buildMarkdownSummary,
  buildCampaignCommitAuthorization,
  formatCampaignAuthorizationLogLine,
  formatCampaignCommitSummary,
  buildDeliveryHandoff,
  buildMergeReport,
  candidateRefreshDecision,
  candidatePromotionDecision,
  deliveryRefreshDecision,
  devToolBaseRefreshDecision,
  candidateEvidenceAllowsMutation,
  campaignAuthorizationAllowsMerge,
  hasCampaignCommitAuthorization,
  classifyDeliveryContinuation,
  classifyGeneratedPr,
  classifyReviewBlockedDisposition,
  AUTO_RESOLVE_SYNC_BOT_THREADS_COMMAND,
  REVIEW_POLICY_UNAVAILABLE_COMMAND,
  isManifestSyncedPath,
  isSyncBotReviewer,
  parseManifestSyncedSourceEntries,
  parseManifestSyncedSources,
  resolveManifestSyncedSource,
  syncBotReviewerLogins,
  classifySyncPrChecks,
  commitSignatureAllowsMerge,
  collectDeletableSyncBranches,
  evaluatePostPushReviewWindow,
  evaluateReviewerSettlement,
  generatedDeliveryLane,
  generatedDeliveryRequiresVerifiedHead,
  generatedPrsForSyncSelector,
  isBlockingSyncSystemFailure,
  isReviewerCapacitySignal,
  isReviewerNonResponseSignal,
  isStableSyncBranchName,
  isTrustedGeneratedDeliveryPr,
  isTrustedSyncPr,
  normalizeSyncHash,
  parseBooleanInput,
  parsePromotionEvidenceFromCommitMessage,
  requiresStrictGateBranchUpdate,
  requiredContextsFromRulesets,
  rulesetRefPatternMatches,
  selectActiveSyncPr,
  selectLatestMergedCandidatePr,
  selectLatestMergedSyncPr,
  campaignAuthorizationRowForRepository,
  selectMergeEligibleSyncPr,
  summarizeResults,
  syncBranchForHash,
  syncSelectorForRepository,
  validateCanaryEvidence,
  validateExpectedCandidateIdentity,
  validateSourceDeltaEvidenceBinding,
  refreshedSourceRepin,
} = require('../consumer_sync/sync_pr_merge_contract');
const { assertRuntimeAcMergeAllowed } = require('../runtime_ac_merge_guard');
const {
  campaignNoChangeRequiresLiveGate,
  confirmedClosedPrIdentity,
  collectReviewerEvidence,
  enforceGeneratedDeliveryRequiredContexts,
  hasExplicitSameHeadReviewerAcceptance,
  legacyStatusAsCheck,
  listMaint71PullRequests,
  mergeMethodPolicyAllowsFallback,
  isResolvableProofThread,
  normalizeReviewPolicy,
  parseNoChangeEvidenceDocument,
  parseReviewResolutionProofs,
  run,
  selectReconciliationTargets,
  validateReviewResolutionProof,
} = require('../consumer_sync/maint71_merge_sync_prs');

test('Maint 71 always requires the generated delivery Gate context', () => {
  assert.deepEqual(
    [...enforceGeneratedDeliveryRequiredContexts([])],
    ['Gate / gate'],
  );
  assert.deepEqual(
    [...enforceGeneratedDeliveryRequiredContexts(['repo-local / required'])],
    ['repo-local / required', 'Gate / gate'],
  );
  assert.deepEqual(
    [...enforceGeneratedDeliveryRequiredContexts(['Gate / gate'])],
    ['Gate / gate'],
  );
});

test('Maint 71 retains the staging merge hold while it seals a delivery', () => {
  const source = fs.readFileSync(path.join(__dirname, '..', 'consumer_sync', 'maint71_merge_sync_prs.js'), 'utf8');
  const sealStart = source.indexOf('async function sealStableDelivery');
  const sealEnd = source.indexOf('async function confirmExactHeadReviewClear', sealStart);
  const seal = source.slice(sealStart, sealEnd);

  assert.match(seal, /labels: \['sync:delivery-ready'\]/);
  assert.match(seal, /Keep the staging hold/);
  assert.doesNotMatch(seal, /removeLabel/);
});

test('Maint 71 falls back only when repository policy rejects a merge method', () => {
  for (const [method, message] of [
    ['merge', 'Merge commits are not allowed on this repository.'],
    ['squash', 'Squash merges are not allowed on this repository.'],
    ['rebase', 'Rebase merges are not allowed on this repository.'],
    ['squash', 'The selected merge method is not allowed.'],
  ]) {
    assert.equal(mergeMethodPolicyAllowsFallback(new Error(message), method), true, message);
  }

  for (const [method, message] of [
    ['merge', 'Repository rule violations found: Required status check gate-summary is expected.'],
    ['squash', 'Repository rule violations found: At least 1 approving review is required.'],
    ['merge', 'Head branch was modified. Review and try the merge again.'],
    ['squash', 'Required status check gate-summary is failing.'],
    ['rebase', 'Resource not accessible by integration.'],
    ['merge', 'Merge conflict'],
  ]) {
    assert.equal(mergeMethodPolicyAllowsFallback(new Error(message), method), false, message);
  }
});

test('Maint 71 keeps Collab-Admin out of fleet runs but allows an explicit manual reconciliation', () => {
  const excludedRepos = new Set(['stranske/Collab-Admin']);
  const manuallyReconcilableRepos = new Set(['stranske/Collab-Admin']);
  const registeredRepos = ['stranske/Trend_Model_Project'];

  assert.deepEqual(
    selectReconciliationTargets({
      eventName: 'workflow_dispatch',
      requestedSyncHash: 'delivery',
      inputRepos: 'all',
      registeredRepos,
      expectedCanaryRepos: [],
      excludedRepos,
      manuallyReconcilableRepos,
    }),
    registeredRepos,
  );
  assert.deepEqual(
    selectReconciliationTargets({
      eventName: 'workflow_dispatch',
      requestedSyncHash: 'delivery',
      inputRepos: 'stranske/Collab-Admin',
      registeredRepos,
      expectedCanaryRepos: [],
      excludedRepos,
      manuallyReconcilableRepos,
    }),
    ['stranske/Collab-Admin'],
  );
  assert.deepEqual(
    selectReconciliationTargets({
      eventName: 'workflow_dispatch',
      requestedSyncHash: 'candidate',
      inputRepos: 'stranske/Collab-Admin',
      registeredRepos,
      expectedCanaryRepos: ['stranske/Travel-Plan-Permission'],
      excludedRepos,
      manuallyReconcilableRepos,
    }),
    ['stranske/Travel-Plan-Permission'],
  );

  for (const [eventName, requestedSyncHash] of [
    ['repository_dispatch', 'delivery'],
    ['workflow_dispatch', 'campaign'],
    ['workflow_dispatch', 'dev-tool'],
    ['workflow_dispatch', ''],
  ]) {
    assert.deepEqual(
      selectReconciliationTargets({
        eventName,
        requestedSyncHash,
        inputRepos: 'stranske/Collab-Admin',
        registeredRepos,
        expectedCanaryRepos: [],
        excludedRepos,
        manuallyReconcilableRepos,
      }),
      [],
    );
  }

  assert.deepEqual(
    selectReconciliationTargets({
      eventName: 'workflow_dispatch',
      requestedSyncHash: 'delivery',
      inputRepos: 'stranske/Trend_Model_Project,stranske/Collab-Admin',
      registeredRepos,
      expectedCanaryRepos: [],
      excludedRepos,
      manuallyReconcilableRepos,
    }),
    ['stranske/Trend_Model_Project'],
  );
});

const pr = (number, ref, created_at) => ({
  number,
  title: `sync ${number}`,
  created_at,
  head: { ref },
});

// Maint 71 reads a consumer's own declared delivery checks before classifying
// a generated delivery; these fakes model a consumer that declares none.
const consumerDeclarationAbsent = async () => {
  throw Object.assign(new Error('Not Found'), { status: 404 });
};

const checkRun = ({
  name,
  status = 'completed',
  conclusion = 'success',
  started_at = '2026-04-25T01:00:00Z',
}) => ({
  name,
  status,
  conclusion,
  started_at,
});

test('parseNoChangeEvidenceDocument shares fail-closed lane validation', () => {
  const planId = 'plan-abc';
  const sourceCommit = 'a'.repeat(40);
  const raw = JSON.stringify({
    schema: 'workflows.consumer-sync-canary-evidence/v1',
    version: 1,
    results: [{
      repo: 'stranske/Travel',
      plan_id: planId,
      plan_scope: 'full',
      scope_base_sha: '',
      source_commit: sourceCommit,
      head_sha: 'b'.repeat(40),
      evidence_source: 'no-change-canary',
      required_check_state: 'success',
      active_review_thread_count: 0,
    }],
  });
  const parsed = parseNoChangeEvidenceDocument(raw, {
    lane: 'candidate',
    requestedSyncHash: 'candidate',
    documentName: 'No-change canary evidence',
    rowName: 'no-change canary evidence',
    schema: 'workflows.consumer-sync-canary-evidence/v1',
    acceptedEvidenceSources: ['no-change-canary'],
    expectedRepositories: ['stranske/Travel'],
    expectedPlanId: planId,
    expectedPlanScope: 'full',
    expectedScopeBaseSha: '',
    expectedSourceCommit: sourceCommit,
    requireExactPlan: true,
  });
  assert.equal(parsed.get('stranske/Travel').head_sha, 'b'.repeat(40));
  assert.throws(
    () => parseNoChangeEvidenceDocument(raw, {
      lane: 'candidate',
      requestedSyncHash: 'campaign',
      documentName: 'No-change canary evidence',
    }),
    /only valid for the candidate lane/,
  );
});

test('campaign no-change delivery evidence is exact-tree terminal without a live Gate', () => {
  assert.equal(campaignNoChangeRequiresLiveGate({
    evidence_source: 'no-change-delivery',
    delivery_validation_state: 'exact-tree-no-change',
  }), false);
  assert.equal(campaignNoChangeRequiresLiveGate({
    evidence_source: 'no-change-canary',
  }), true);
});

test('campaign no-change delivery evidence requires exact-tree validation', () => {
  const planId = 'plan-abc';
  const sourceCommit = 'a'.repeat(40);
  const row = {
    repo: 'stranske/Ready',
    plan_id: planId,
    plan_scope: 'full',
    scope_base_sha: '',
    source_commit: sourceCommit,
    head_sha: 'b'.repeat(40),
    evidence_source: 'no-change-delivery',
    required_check_state: 'not-applicable',
    active_review_thread_count: 0,
  };
  const options = {
    lane: 'campaign',
    requestedSyncHash: 'campaign',
    documentName: 'Campaign no-change evidence',
    rowName: 'campaign no-change evidence',
    schema: 'workflows.consumer-sync-no-change-evidence/v1',
    acceptedEvidenceSources: ['no-change-canary', 'no-change-delivery'],
    expectedRepositories: ['stranske/Ready'],
    expectedPlanId: planId,
    expectedPlanScope: 'full',
    expectedScopeBaseSha: '',
    expectedSourceCommit: sourceCommit,
  };
  assert.throws(
    () => parseNoChangeEvidenceDocument(JSON.stringify({
      schema: 'workflows.consumer-sync-no-change-evidence/v1',
      version: 1,
      results: [row],
    }), options),
    /Unsafe campaign no-change evidence: stranske\/Ready/,
  );
  const parsed = parseNoChangeEvidenceDocument(JSON.stringify({
    schema: 'workflows.consumer-sync-no-change-evidence/v1',
    version: 1,
    results: [{
      ...row,
      delivery_validation_state: 'exact-tree-no-change',
    }],
  }), options);
  assert.equal(parsed.get('stranske/Ready').head_sha, 'b'.repeat(40));
});

test('transient delivery holds carry a durable due time and lane', () => {
  assert.deepEqual(classifyDeliveryContinuation({
    branch: 'sync/workflows-candidate',
    status: 'review_window_pending',
    review_window_eligible_at: '2026-08-15T12:07:00Z',
  }, '2026-08-15T12:00:00Z'), {
    class: 'transient',
    lane: 'candidate',
    reason: 'review_window_pending',
    resume_after: '2026-08-15T12:07:00.000Z',
  });
  assert.equal(classifyDeliveryContinuation({
    branch: 'sync/workflows-candidate',
    status: 'review_blocked',
  }).class, 'actionable');
  assert.equal(classifyDeliveryContinuation({
    branch: 'sync/workflows-delivery',
    status: 'merged',
  }).class, 'terminal');
  assert.equal(classifyDeliveryContinuation({
    branch: 'sync/workflows-delivery',
    status: 'sealed_head_mismatch',
  }).class, 'actionable');
  assert.equal(classifyDeliveryContinuation({
    branch: 'sync/workflows-delivery',
    status: 'delivery_review_not_started',
  }, '2026-08-15T12:00:00Z').resume_after, '2026-08-15T12:10:00.000Z');
});

test('promotion requires complete exact-plan evidence and prepared candidate rows', () => {
  const expectedCanaries = ['stranske/Travel', 'stranske/Portable'];
  const evidence = {
    results: expectedCanaries.map((repo, index) => ({
      repo,
      plan_id: 'plan-abc',
      source_commit: 'source-abc',
      pr: index + 1,
      head_sha: `head-${index + 1}`,
      required_check_state: 'success',
      active_review_thread_count: 0,
    })),
  };
  const report = {
    inputs: { sync_hash: 'candidate' },
    results: expectedCanaries.map((repository, index) => {
      const [owner, repo] = repository.split('/');
      return {
        owner,
        repo,
        pr: index + 1,
        branch: 'sync/workflows-candidate',
        status: index ? 'evidence_recovered' : 'campaign_prepared',
        plan_id: 'plan-abc', source_commit: 'source-abc', head_sha: `head-${index + 1}`,
      };
    }),
  };
  assert.deepEqual(candidatePromotionDecision({ report, evidence, expectedCanaries }), {
    eligible: true,
    errors: [],
    plan_id: 'plan-abc',
  });
  report.results[0].status = 'review_window_pending';
  const blocked = candidatePromotionDecision({ report, evidence, expectedCanaries });
  assert.equal(blocked.eligible, false);
  assert.match(blocked.errors.join('\n'), /stranske\/Travel/);
});

test('campaign maps canaries to candidate and the remaining fleet to delivery', () => {
  assert.equal(syncSelectorForRepository({
    syncHash: 'campaign',
    repository: 'stranske/Travel',
    canaryRepos: ['stranske/Travel'],
  }), 'candidate');
  assert.equal(syncSelectorForRepository({
    syncHash: 'campaign',
    repository: 'stranske/Other',
    canaryRepos: ['stranske/Travel'],
  }), 'delivery');
  assert.equal(syncSelectorForRepository({
    syncHash: 'candidate',
    repository: 'stranske/Other',
    canaryRepos: ['stranske/Travel'],
  }), 'candidate');
});

test('campaign commit authorization binds every prepared exact head', () => {
  const report = {
    inputs: { sync_hash: 'campaign' },
    results: [
      {
        owner: 'stranske', repo: 'Travel', pr: 11,
        branch: 'sync/workflows-candidate', head_sha: 'head-11',
        delivery_generation: 'generation-11', plan_id: 'plan-abc',
        source_commit: 'source-abc',
        status: 'campaign_prepared',
      },
      {
        owner: 'stranske', repo: 'NoChange', status: 'campaign_no_change_verified',
        plan_id: 'plan-abc', source_commit: 'source-abc',
      },
    ],
  };
  const authorization = buildCampaignCommitAuthorization({
    report,
    expectedRepositories: ['stranske/Travel', 'stranske/NoChange'],
    planId: 'plan-abc',
    sourceCommit: 'source-abc',
    generatedAt: '2026-08-16T12:00:00Z',
  });
  assert.equal(authorization.authorized, true);
  assert.equal(campaignAuthorizationAllowsMerge({
    authorization,
    result: {
      owner: 'stranske', repo: 'Travel', pr: 11,
      branch: 'sync/workflows-candidate', head_sha: 'head-11',
      delivery_generation: 'generation-11',
    },
  }), true);
  assert.equal(campaignAuthorizationAllowsMerge({
    authorization,
    result: {
      owner: 'stranske', repo: 'Travel', pr: 11,
      branch: 'sync/workflows-candidate', head_sha: 'changed',
      delivery_generation: 'generation-11',
    },
  }), false);
  report.results[0].status = 'checks_pending';
  assert.equal(buildCampaignCommitAuthorization({
    report,
    expectedRepositories: ['stranske/Travel', 'stranske/NoChange'],
    planId: 'plan-abc',
    sourceCommit: 'source-abc',
  }).authorized, false);
});

function campaignWithOneUnfinishedDelivery() {
  const expectedCanaries = ['stranske/Travel', 'stranske/Portable', 'stranske/Planner'];
  const expectedRepositories = [
    ...expectedCanaries,
    ...Array.from({ length: 13 }, (_, index) => `stranske/Merged-${index + 1}`),
    'stranske/Unfinished',
  ];
  const planId = 'plan-abc';
  const sourceCommit = 'source-abc';
  const canaries = new Set(expectedCanaries);
  const report = {
    inputs: { sync_hash: 'campaign', registered_repos: expectedRepositories },
    results: expectedRepositories.map((repository, index) => {
      const [owner, repo] = repository.split('/');
      const canary = canaries.has(repository);
      return {
        owner, repo, pr: index + 1,
        branch: canary ? 'sync/workflows-candidate' : 'sync/workflows-delivery',
        head_sha: `head-${index + 1}`, delivery_generation: `generation-${index + 1}`,
        plan_id: planId, source_commit: sourceCommit,
        status: canary ? 'campaign_prepared' : 'merged',
      };
    }),
  };
  report.results.at(-1).status = 'checks_failed';
  return { report, expectedRepositories, expectedCanaries, planId, sourceCommit };
}

test('one unfinished delivery does not hold the canaries', () => {
  const inputs = campaignWithOneUnfinishedDelivery();
  const { report, expectedRepositories } = inputs;
  const authorization = buildCampaignCommitAuthorization(inputs);
  assert.equal(authorization.authorized, true, authorization.errors.join(', '));
  for (const result of report.results.slice(0, 3)) {
    assert.equal(campaignAuthorizationAllowsMerge({ authorization, result }), true, result.repo);
  }
  assert.equal(campaignAuthorizationAllowsMerge({ authorization, result: report.results.at(-1) }), false);
  assert.deepEqual(authorization.not_ready, [{ repository: 'stranske/Unfinished', status: 'checks_failed' }]);
  assert.deepEqual(authorization.not_delivered, []);
  const summary = formatCampaignCommitSummary({ report, authorization, expectedRepositories });
  assert.match(summary, /drainable now 3\/17, already merged 13/);
  assert.match(summary, /stranske\/Unfinished: checks_failed/);
});

test('config canaries ready authorizes while an unfinished non-canary delivery is not ready', () => {
  const canaryConfig = JSON.parse(
    fs.readFileSync(path.join(__dirname, '../../../config/consumer_sync_canaries.json'), 'utf8'),
  );
  const expectedCanaries = (canaryConfig.canaries || []).map((entry) => entry.repo);
  assert.equal(expectedCanaries.length, 3);
  const expectedRepositories = [...expectedCanaries, 'stranske/Unfinished'];
  const planId = 'plan-abc';
  const sourceCommit = 'source-abc';
  const canaries = new Set(expectedCanaries);
  const report = {
    inputs: { sync_hash: 'campaign', registered_repos: expectedRepositories },
    results: expectedRepositories.map((repository, index) => {
      const [owner, repo] = repository.split('/');
      const canary = canaries.has(repository);
      return {
        owner, repo, pr: index + 1,
        branch: canary ? 'sync/workflows-candidate' : 'sync/workflows-delivery',
        head_sha: `head-${index + 1}`, delivery_generation: `generation-${index + 1}`,
        plan_id: planId, source_commit: sourceCommit,
        status: canary ? 'campaign_prepared' : 'checks_failed',
      };
    }),
  };
  const authorization = buildCampaignCommitAuthorization({
    report, expectedRepositories, expectedCanaries, planId, sourceCommit,
  });
  // This is the condition under which maint-71 logs
  // `Authorized exact-head fleet commit` for the campaign.
  assert.equal(authorization.authorized, true, authorization.errors.join(', '));
  assert.deepEqual(authorization.not_ready, [
    { repository: 'stranske/Unfinished', status: 'checks_failed' },
  ]);
  assert.deepEqual(authorization.not_delivered, []);
  for (const result of report.results.slice(0, expectedCanaries.length)) {
    assert.equal(campaignAuthorizationAllowsMerge({ authorization, result }), true, result.repo);
  }
  assert.equal(
    campaignAuthorizationAllowsMerge({ authorization, result: report.results.at(-1) }),
    false,
  );
  const summary = formatCampaignCommitSummary({ report, authorization, expectedRepositories });
  assert.match(summary, /drainable now 3\/4/);
  assert.match(summary, /not ready 1/);
  assert.match(summary, /stranske\/Unfinished: checks_failed/);
  // The maint-71 log line must prove authorization and the not_ready list together.
  assert.equal(
    formatCampaignAuthorizationLogLine(authorization),
    'Authorized exact-head fleet commit for plan-abc; not_ready=stranske/Unfinished=checks_failed',
  );
  assert.match(
    formatCampaignAuthorizationLogLine({ authorized: false, errors: ['held'], not_ready: [] }),
    /^Fleet commit remains held: held; not_ready=none$/,
  );
  // Deliberate break: an unfinished canary must hold the fleet commit.
  report.results[0].status = 'checks_failed';
  assert.equal(buildCampaignCommitAuthorization({
    report, expectedRepositories, expectedCanaries, planId, sourceCommit,
  }).authorized, false);
});

test('a red or unsealed canary holds all canaries', () => {
  const inputs = campaignWithOneUnfinishedDelivery();
  const canaries = inputs.report.results.slice(0, 3);
  for (const status of ['checks_failed', 'delivery_review_not_started', 'consumer_actions_disabled']) {
    canaries[0].status = status;
    const authorization = buildCampaignCommitAuthorization(inputs);
    assert.equal(authorization.authorized, false, status);
    for (const result of canaries) {
      assert.equal(campaignAuthorizationAllowsMerge({ authorization, result }), false, result.repo);
    }
  }
});

test('missing delivery evidence holds the canaries', () => {
  const inputs = campaignWithOneUnfinishedDelivery();
  const { results } = inputs.report;
  const unfinished = results.pop();
  for (const result of [
    { ...unfinished, pr: undefined, status: 'target_missing' },
    { ...unfinished, status: 'stale_closed' },
    { ...unfinished, plan_id: 'another-plan' },
  ]) {
    results.push(result);
    const authorization = buildCampaignCommitAuthorization(inputs);
    assert.equal(authorization.authorized, false);
    assert.match(authorization.errors.join(', '), /stranske\/Unfinished: campaign is not prepared/);
    results.pop();
  }
});

test('campaign commit summary pairs prepared and drainable counts from the exact roster', () => {
  const expectedRepositories = [
    'stranske/Travel', 'stranske/Trend', 'stranske/AlreadyMerged', 'stranske/NoChange',
  ];
  const ready = { owner: 'stranske', branch: 'sync/workflows-delivery', pr: 11,
    head_sha: 'head-11', delivery_generation: 'generation-11', status: 'campaign_prepared',
    plan_id: 'plan-abc', source_commit: 'source-abc' };
  const report = {
    inputs: { sync_hash: 'campaign', registered_repos: expectedRepositories },
    results: [
      { ...ready, repo: 'Travel' },
      { ...ready, repo: 'Trend', pr: 6250, status: 'review_blocked', blocker_owner: 'source',
        next_command: 'repair-upstream-and-request-reviewer-disposition' },
      { ...ready, repo: 'AlreadyMerged', pr: 12, status: 'merged' },
      { ...ready, repo: 'NoChange', pr: undefined, status: 'campaign_no_change_verified' },
    ],
  };
  const summarize = (roster = expectedRepositories) => {
    const authorization = buildCampaignCommitAuthorization({
      report, expectedRepositories: roster, planId: 'plan-abc', sourceCommit: 'source-abc',
    });
    return formatCampaignCommitSummary({ report, authorization, expectedRepositories: roster });
  };
  const held = summarize();
  assert.match(held, /awaiting merge 1\/4, drainable now 0\/4, already merged 1, verified no change 1/);
  assert.match(held, /Trend#6250: review_blocked; owner=source; next=repair-upstream-and-request-reviewer-disposition/);
  report.results[1].next_command = 'settle-review-and-seal-exact-head';
  assert.match(summarize(), /owner=originating-reviewer; next=obtain-exact-reviewer-disposition/);
  report.results[1].status = 'campaign_prepared';
  assert.match(summarize(), /awaiting merge 2\/4, drainable now 2\/4, already merged 1, verified no change 1/);
  assert.match(summarize([]), /awaiting merge unknown, drainable now 0 \(registered roster unavailable\)/);
  assert.match(summarize(expectedRepositories.slice(1)), /registered roster mismatch/);
  report.results = report.results.map(row => ({ ...row, pr: undefined, status: 'campaign_no_change_verified' }));
  assert.match(summarize(), /awaiting merge 0\/4, drainable now 0\/4, already merged 0, verified no change 4/);
});

test('campaign authorization excludes a consumer with Actions disabled and names it', () => {
  const expectedRepositories = ['stranske/Travel', 'stranske/Disabled'];
  const prepared = { owner: 'stranske', repo: 'Travel', pr: 11, branch: 'sync/workflows-delivery',
    head_sha: 'head-11', delivery_generation: 'generation-11', status: 'campaign_prepared',
    plan_id: 'plan-abc', source_commit: 'source-abc' };
  const build = (other) => {
    const report = { inputs: { sync_hash: 'campaign', registered_repos: expectedRepositories },
      results: [prepared, other] };
    const authorization = buildCampaignCommitAuthorization({
      report, expectedRepositories, planId: 'plan-abc', sourceCommit: 'source-abc',
    });
    return { authorization,
      summary: formatCampaignCommitSummary({ report, authorization, expectedRepositories }) };
  };
  const disabled = build({ owner: 'stranske', repo: 'Disabled', status: 'consumer_actions_disabled',
    error: 'GitHub Actions is disabled for stranske/Disabled' });
  assert.equal(disabled.authorization.authorized, true, disabled.authorization.errors.join(', '));
  assert.deepEqual(disabled.authorization.rows.map((row) => row.repository), ['stranske/Travel']);
  assert.deepEqual(disabled.authorization.not_delivered,
    [{ repository: 'stranske/Disabled', reason: 'consumer_actions_disabled' }]);
  assert.equal(hasCampaignCommitAuthorization(disabled.authorization), true);
  assert.match(disabled.summary, /drainable now 1\/2, already merged 0, verified no change 0, not delivered 1/);
  assert.match(disabled.summary, /stranske\/Disabled: not delivered \(consumer_actions_disabled\)/);

  const errored = build({ owner: 'stranske', repo: 'Disabled', status: 'error',
    error: 'HttpError: Resource not accessible by personal access token' });
  assert.equal(errored.authorization.authorized, false);
  assert.deepEqual(errored.authorization.not_delivered, []);
  assert.match(errored.authorization.errors.join(','), /stranske\/Disabled: campaign is not prepared \(error\)/);
  assert.match(errored.summary, /drainable now 0\/2/);
  assert.match(errored.summary, /- stranske\/Disabled: error; owner=maint-71/);
});

test('campaign authorization authorizes sealed canaries while a delivery has repo-local checks_failed', () => {
  const planId = 'sha256:6415-plan';
  const sourceCommit = 'a'.repeat(40);
  const expectedRepositories = [
    'stranske/Portable-Alpha-Extension-Model',
    'stranske/Travel-Plan-Permission',
    'stranske/trip-planner',
    'stranske/Ready',
    'stranske/Pension-Data',
  ];
  const prepared = (repo, pr, head) => ({
    owner: 'stranske', repo, pr, branch: 'sync/workflows-candidate', head_sha: head,
    delivery_generation: '6415gen', plan_id: planId, source_commit: sourceCommit,
    status: 'campaign_prepared',
  });
  const report = {
    inputs: { sync_hash: 'campaign', registered_repos: expectedRepositories },
    results: [
      prepared('Portable-Alpha-Extension-Model', 2493, 'b'.repeat(40)),
      prepared('Travel-Plan-Permission', 1739, 'c'.repeat(40)),
      prepared('trip-planner', 2024, 'e'.repeat(40)),
      {
        owner: 'stranske', repo: 'Ready', pr: 677, branch: 'sync/workflows-delivery',
        head_sha: 'd'.repeat(40), delivery_generation: '6415gen', plan_id: planId,
        source_commit: sourceCommit, status: 'merged',
      },
      {
        owner: 'stranske', repo: 'Pension-Data', pr: 1026, branch: 'sync/workflows-delivery',
        head_sha: 'f'.repeat(40), delivery_generation: '6415gen', plan_id: planId,
        source_commit: sourceCommit, status: 'checks_failed', check_state: 'checks_failed',
        delivery_disposition: 'repo-local-failure', blocker_owner: 'repo',
        next_command: 'repair-required-checks',
      },
    ],
  };
  const authorization = buildCampaignCommitAuthorization({
    report, expectedRepositories, planId, sourceCommit,
  });
  assert.equal(authorization.authorized, true, authorization.errors.join(', '));
  assert.deepEqual(authorization.not_delivered, [
    { repository: 'stranske/Pension-Data', reason: 'delivery_checks_failed' },
  ]);
  assert.match(
    formatCampaignCommitSummary({ report, authorization, expectedRepositories }),
    /stranske\/Pension-Data: not delivered \(delivery_checks_failed\)/,
  );
});

test('campaign authorization still blocks shared-source delivery checks_failed', () => {
  const planId = 'plan-abc';
  const sourceCommit = 'source-abc';
  const expectedRepositories = ['stranske/Travel', 'stranske/Orchestrator'];
  const report = {
    inputs: { sync_hash: 'campaign' },
    results: [
      {
        owner: 'stranske', repo: 'Travel', pr: 11, branch: 'sync/workflows-candidate',
        head_sha: 'head-11', delivery_generation: 'generation-11', plan_id: planId,
        source_commit: sourceCommit, status: 'campaign_prepared',
      },
      {
        owner: 'stranske', repo: 'Orchestrator', pr: 99, branch: 'sync/workflows-delivery',
        head_sha: 'head-99', delivery_generation: 'generation-99', plan_id: planId,
        source_commit: sourceCommit, status: 'checks_failed',
        delivery_disposition: 'shared-source-failure', blocker_owner: 'source',
        next_command: 'repair-shared-source-and-redeliver', failure_scope: 'shared-source',
      },
    ],
  };
  const authorization = buildCampaignCommitAuthorization({
    report, expectedRepositories, planId, sourceCommit,
  });
  assert.equal(authorization.authorized, false);
  assert.match(authorization.errors.join(','), /Orchestrator: campaign is not prepared \(checks_failed\)/);
});

test('campaign authorization does not defer final exact-head check-failed without repo-local evidence', () => {
  const planId = 'plan-abc';
  const sourceCommit = 'source-abc';
  const expectedRepositories = ['stranske/Travel', 'stranske/Orchestrator'];
  const build = (deliveryRow) => {
    const report = {
      inputs: { sync_hash: 'campaign' },
      results: [
        {
          owner: 'stranske', repo: 'Travel', pr: 11, branch: 'sync/workflows-candidate',
          head_sha: 'head-11', delivery_generation: 'generation-11', plan_id: planId,
          source_commit: sourceCommit, status: 'campaign_prepared',
        },
        deliveryRow,
      ],
    };
    return buildCampaignCommitAuthorization({
      report, expectedRepositories, planId, sourceCommit,
    });
  };
  const maint71FinalGateRow = {
    owner: 'stranske', repo: 'Orchestrator', pr: 99, branch: 'sync/workflows-delivery',
    head_sha: 'head-99', delivery_generation: 'generation-99', plan_id: planId,
    source_commit: sourceCommit, status: 'checks_failed',
    delivery_disposition: 'check-failed', blocker_owner: 'consumer',
    next_command: 'repair-failing-gate',
  };
  assert.equal(build(maint71FinalGateRow).authorized, false);

  const scopedSharedSource = {
    ...maint71FinalGateRow,
    failure_scope: 'shared-source',
  };
  assert.equal(build(scopedSharedSource).authorized, false);
});

test('hasCampaignCommitAuthorization rejects empty or partial authorization payloads', () => {
  assert.equal(hasCampaignCommitAuthorization({}), false);
  assert.equal(hasCampaignCommitAuthorization({ authorized: true }), false);
  assert.equal(hasCampaignCommitAuthorization({
    schema: 'workflows.sync-campaign-commit-authorization/v1',
    authorized: true,
    rows: [],
  }), false);
  assert.equal(hasCampaignCommitAuthorization({
    schema: 'workflows.sync-campaign-commit-authorization/v2',
    authorized: true,
    rows: [{ repository: 'stranske/Travel' }],
  }), false);
  assert.equal(campaignAuthorizationAllowsMerge({
    authorization: { authorized: true, rows: [] },
    result: { owner: 'stranske', repo: 'Travel', pr: 11 },
  }), false);
});

test('campaign commit authorization accepts already-merged rows on resume', () => {
  const report = {
    inputs: { sync_hash: 'campaign' },
    results: [
      {
        owner: 'stranske', repo: 'Travel', pr: 11,
        branch: 'sync/workflows-delivery', head_sha: 'head-11',
        delivery_generation: 'generation-11', plan_id: 'plan-abc',
        source_commit: 'source-abc',
        status: 'merged',
      },
      {
        owner: 'stranske', repo: 'Portable', pr: 12,
        branch: 'sync/workflows-delivery', head_sha: 'head-12',
        delivery_generation: 'generation-12', plan_id: 'plan-abc',
        source_commit: 'source-abc',
        status: 'campaign_prepared',
      },
    ],
  };
  const authorization = buildCampaignCommitAuthorization({
    report,
    expectedRepositories: ['stranske/Travel', 'stranske/Portable'],
    planId: 'plan-abc',
    sourceCommit: 'source-abc',
  });
  assert.equal(authorization.authorized, true);
  assert.equal(authorization.rows.length, 2);
  assert.equal(
    campaignAuthorizationRowForRepository(authorization, 'stranske/Travel')?.head_sha,
    'head-11',
  );
});

test('selectLatestMergedSyncPr matches authorized campaign identity', () => {
  const trusted = ['stranske'];
  const deliveryBody = `<!-- sync-pr-delivery-record:v1 ${JSON.stringify({
    schema: 'sync-pr-delivery-record/v1',
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    plan_id: 'plan-abc',
    generation: 'generation-11',
    repository: 'stranske/Travel',
    desired_tree_hash: 'tree-11',
    source_commit: 'source-abc',
    lease_expires_at: '2099-08-14T00:00:00Z',
    predecessor_prs: [],
    successor_prs: [],
  })} -->`;
  const selected = selectLatestMergedSyncPr([
    {
      number: 11,
      merged_at: '2026-08-16T12:00:00Z',
      user: { login: 'stranske' },
      head: { ref: 'sync/workflows-delivery', sha: 'head-11' },
      body: deliveryBody,
    },
    {
      number: 10,
      merged_at: '2026-08-16T11:00:00Z',
      user: { login: 'stranske' },
      head: { ref: 'sync/workflows-delivery', sha: 'stale-head' },
      body: deliveryBody,
    },
  ], trusted, {
    branch: 'sync/workflows-delivery',
    planId: 'plan-abc',
    sourceCommit: 'source-abc',
    prNumber: 11,
    headSha: 'head-11',
  });
  assert.equal(selected?.number, 11);
});

test('candidate base drift requests a no-filter refresh and stays transient', () => {
  const result = {
    owner: 'stranske',
    repo: 'Travel',
    branch: 'sync/workflows-candidate',
    status: 'stable_base_refresh_required',
    next_command: 'dispatch-maint-68-phase-canary-no-filter',
  };
  assert.deepEqual(classifyDeliveryContinuation(result, '2026-08-15T12:00:00Z'), {
    class: 'transient',
    lane: 'candidate',
    reason: 'stable_base_refresh_required',
    resume_after: '2026-08-15T12:10:00.000Z',
  });
  assert.deepEqual(candidateRefreshDecision({
    report: {
      inputs: { sync_hash: 'candidate' },
      results: [result],
    },
  }), {
    eligible: true,
    errors: [],
    repositories: ['stranske/Travel'],
  });
  assert.equal(candidateRefreshDecision({
    report: { inputs: { sync_hash: 'delivery' }, results: [result] },
  }).eligible, false);
});

test('delivery base drift replays only signed exact-plan promotion evidence', () => {
  const expectedCanaries = ['stranske/Travel', 'stranske/Portable'];
  const evidence = {
    schema: 'workflows.consumer-sync-canary-evidence/v1',
    results: expectedCanaries.map((repo, index) => ({
      repo,
      plan_id: 'plan-abc',
      source_commit: 'source-abc',
      pr: index + 1,
      head_sha: `head-${index + 1}`,
      required_check_state: 'success',
      active_review_thread_count: 0,
    })),
  };
  const encoded = Buffer.from(JSON.stringify(evidence), 'utf8').toString('base64');
  assert.deepEqual(parsePromotionEvidenceFromCommitMessage(
    `subject\n\nCanary evidence JSON (base64): ${encoded}\n`,
  ), evidence);
  assert.equal(parsePromotionEvidenceFromCommitMessage(
    'Canary evidence JSON (base64): not-valid-base64',
  ), null);
  const decision = deliveryRefreshDecision({
    report: {
      inputs: { sync_hash: 'delivery' },
      results: [{
        owner: 'stranske',
        repo: 'Ready',
        branch: 'sync/workflows-delivery',
        plan_id: 'plan-abc',
        status: 'stable_base_refresh_required',
        next_command: 'rerun-maint-68-phase-promote-with-same-evidence',
        promotion_evidence: evidence,
      }],
    },
    expectedCanaries,
  });
  assert.equal(decision.eligible, true);
  assert.equal(decision.plan_id, 'plan-abc');
  assert.deepEqual(decision.evidence, evidence);
  assert.equal(deliveryRefreshDecision({
    report: { inputs: { sync_hash: 'candidate' }, results: [] },
    expectedCanaries,
  }).eligible, false);
});

test('completed campaign merge does not invent missing canary evidence', () => {
  // Run 41132061438 merged plan sha256:1a22f551 after campaign authorization.
  // Its notice listed missing_canary_evidence only because empty evidence was validated.
  const expectedCanaries = [
    'stranske/Travel-Plan-Permission',
    'stranske/trip-planner',
    'stranske/Portable-Alpha-Extension-Model',
  ];
  const decision = deliveryRefreshDecision({
    report: {
      inputs: { sync_hash: 'campaign' },
      results: [{
        owner: 'stranske',
        repo: 'Travel-Plan-Permission',
        branch: 'sync/workflows-candidate',
        status: 'merged',
        plan_id: 'sha256:1a22f551228736c4279b2b5434baffbb0e6d5b697dc43727bf5d7f808209dc0b',
      }],
    },
    expectedCanaries,
  });
  assert.equal(decision.eligible, false);
  assert.deepEqual(decision.errors, ['delivery report has no stable base refresh request']);
  assert.equal(decision.errors.some((error) => error.includes('missing_canary_evidence')), false);
  assert.equal(decision.errors.some((error) => error.includes('missing_or_mixed_canary_plan')), false);
});

test('dev-tool base drift hands off only leased producer refreshes', () => {
  const request = {
    owner: 'stranske', repo: 'Ready', branch: 'deps/sync-dev-versions-1234',
    delivery_lane: 'dev-tool-sync', status: 'dev_tool_base_refresh_required',
    blocker_owner: 'maint-52', next_command: 'dispatch-maint-52-scoped',
    source_commit: '46d7b8a4166ba3e486b0cb05e7d9295bae2ab609',
  };
  const report = {
    inputs: { sync_hash: 'dev-tool', auto_merge: true, dry_run: false },
    results: [request, { ...request }, {
      ...request, repo: 'learning-management-system',
    }],
  };
  assert.deepEqual(devToolBaseRefreshDecision({ report }), {
    eligible: true, errors: [],
    repositories: ['stranske/Ready', 'stranske/learning-management-system'],
    source_requests: [{
      source_commit: request.source_commit,
      repositories: ['stranske/Ready', 'stranske/learning-management-system'],
    }],
  });
  for (const source_commit of ['', 'main', 'abcd']) {
    assert.equal(devToolBaseRefreshDecision({
      report: { ...report, results: [{ ...request, source_commit }] },
    }).eligible, false, 'a moving or missing source cannot refresh an existing wave');
  }
  const mixed = devToolBaseRefreshDecision({
    report: { ...report, results: [request, {
      ...request, repo: 'Orchestrator', source_commit: 'a'.repeat(40),
    }] },
  });
  assert.deepEqual(mixed.source_requests, [
    { source_commit: request.source_commit, repositories: ['stranske/Ready'] },
    { source_commit: 'a'.repeat(40), repositories: ['stranske/Orchestrator'] },
  ]);
  assert.equal(devToolBaseRefreshDecision({
    report: { ...report, inputs: { ...report.inputs, sync_hash: '' } },
  }).eligible, true, 'unscoped reconciliation can encounter leased dev-tool PRs');
  assert.equal(devToolBaseRefreshDecision({
    report: { ...report, inputs: { ...report.inputs, dry_run: true } },
  }).eligible, false);
  assert.equal(devToolBaseRefreshDecision({
    report: { ...report, inputs: { ...report.inputs, sync_hash: 'delivery' } },
  }).eligible, false);
  assert.equal(devToolBaseRefreshDecision({
    report: { ...report, results: [{ ...request, branch: 'sync/workflows-delivery' }] },
  }).eligible, false);
  assert.deepEqual(classifyDeliveryContinuation(request, '2026-09-24T21:00:00Z'), {
    class: 'transient', lane: 'dev-tool', reason: 'dev_tool_base_refresh_required',
    resume_after: '2026-09-24T21:10:00.000Z',
  });
});

test('busy Maint 52 retains a due exact-head dev-tool handoff for Maint 82', () => {
  const generatedAt = '2026-09-24T21:00:00Z';
  const report = buildMergeReport({
    syncHash: '', generatedAt,
    results: [{
      owner: 'stranske', repo: 'Ready', pr: 591,
      branch: 'deps/sync-dev-versions-1234',
      head_sha: 'a'.repeat(40), delivery_generation: 'generation-1',
      status: 'dev_tool_base_refresh_required',
      delivery_disposition: 'awaiting-base-refresh',
      blocker_owner: 'maint-52', next_command: 'dispatch-maint-52-scoped',
      delivery_lane: 'dev-tool-sync',
    }],
  });
  assert.equal(report.handoff_records.length, 1);
  assert.equal(report.handoff_records[0].continuation.reason,
    'dev_tool_base_refresh_required');
  assert.deepEqual(planMaint71Continuations(report.handoff_records, {
    now: '2026-09-24T21:09:59Z',
  }), []);
  const due = planMaint71Continuations(report.handoff_records, {
    now: '2026-09-24T21:10:00Z',
  });
  assert.equal(due.length, 1);
  assert.equal(due[0].lane, 'dev-tool');
  assert.equal(due[0].head_sha, 'a'.repeat(40));
  assert.ok(due[0].continuation_key);
  assert.deepEqual(selectMaint71ContinuationRepos(due[0], report.handoff_records,
    ['stranske/Ready', 'stranske/Collab-Admin']), ['stranske/Ready']);
});

test('review resolution proof is exact-head, source-linked, and actor-bound', () => {
  const proof = {
    schema: 'workflows-sync-review-resolution/v1',
    repository: 'stranske/Portable',
    pr: 22,
    thread_id: 'PRRT_thread',
    head_sha: 'head-abc',
    source_fix_sha: 'a'.repeat(40),
    evidence_url: 'https://github.com/stranske/Workflows/pull/3091',
    originating_reviewer: 'codex',
    reviewer_acceptance_url: 'https://github.com/stranske/Portable/pull/22#discussion_r12345',
    reason: 'The current generated contract contains the merged source guard.',
  };
  assert.deepEqual(parseReviewResolutionProofs(JSON.stringify({ proofs: [proof] })), [proof]);
  assert.throws(
    () => parseReviewResolutionProofs('{not-json'),
    /review resolution proof is not valid JSON/,
  );
  assert.deepEqual(validateReviewResolutionProof(proof, {
    owner: 'stranske',
    repo: 'Portable',
    prNumber: 22,
    headSha: 'head-abc',
    actor: 'stranske-automation-bot',
    trustedActors: ['stranske-automation-bot'],
  }), { ok: true, errors: [] });
  assert.equal(validateReviewResolutionProof({
    ...proof,
    evidence_url: 'https://github.com/stranske/Workflows/pull/not-a-number',
  }, {
    owner: 'stranske',
    repo: 'Portable',
    prNumber: 22,
    headSha: 'head-abc',
    actor: 'stranske-automation-bot',
    trustedActors: ['stranske-automation-bot'],
  }).ok, false);
  const changedHead = validateReviewResolutionProof(proof, {
    owner: 'stranske',
    repo: 'Portable',
    prNumber: 22,
    headSha: 'head-new',
    actor: 'stranske-automation-bot',
    trustedActors: ['stranske-automation-bot'],
  });
  assert.equal(changedHead.ok, false);
  assert.ok(changedHead.errors.includes('head_mismatch'));
  const noAcceptance = validateReviewResolutionProof({
    ...proof,
    reviewer_acceptance_url: '',
  }, {
    owner: 'stranske', repo: 'Portable', prNumber: 22, headSha: 'head-abc',
    actor: 'stranske-automation-bot', trustedActors: ['stranske-automation-bot'],
  });
  assert.ok(noAcceptance.errors.includes('invalid_reviewer_acceptance_url'));
});

test('proof-bound resolution permits an unresolved outdated thread', () => {
  assert.equal(isResolvableProofThread({ isResolved: false, isOutdated: true }), true);
  assert.equal(isResolvableProofThread({ isResolved: false, isOutdated: false }), true);
  assert.equal(isResolvableProofThread({ isResolved: true, isOutdated: true }), false);
  assert.equal(isResolvableProofThread({ isOutdated: true }), false);
  assert.equal(isResolvableProofThread({ isResolved: null, isOutdated: true }), false);
  assert.equal(isResolvableProofThread(null), false);
});

test('proof-bound resolution requires explicit same-head originating reviewer acceptance', () => {
  const headSha = 'a'.repeat(40);
  const url = 'https://github.com/stranske/Portable/pull/22#discussion_r12345';
  const proof = { originating_reviewer: 'codex', reviewer_acceptance_url: url };
  const profiles = [{ id: 'codex', logins: ['chatgpt-codex-connector'] }];
  const comment = {
    url,
    author: { login: 'chatgpt-codex-connector' },
    commit: { oid: headSha },
    body: `Accepted. <!-- sync-review-accepted:${headSha} -->`,
  };
  const thread = { comments: { pageInfo: { hasNextPage: false }, nodes: [comment] } };
  assert.equal(hasExplicitSameHeadReviewerAcceptance(thread, proof, headSha, profiles), true);
  assert.equal(hasExplicitSameHeadReviewerAcceptance({
    comments: { pageInfo: { hasNextPage: true }, nodes: [comment] },
  }, proof, headSha, profiles), false);
  assert.equal(hasExplicitSameHeadReviewerAcceptance({
    comments: { pageInfo: { hasNextPage: false }, nodes: [{ ...comment, commit: { oid: 'b'.repeat(40) } }] },
  }, proof, headSha, profiles), false);
  assert.equal(hasExplicitSameHeadReviewerAcceptance({
    comments: { pageInfo: { hasNextPage: false }, nodes: [{ ...comment, author: { login: 'stranske' } }] },
  }, proof, headSha, profiles), false);
  assert.equal(hasExplicitSameHeadReviewerAcceptance({
    comments: { pageInfo: { hasNextPage: false }, nodes: [{ ...comment, body: 'not yet fixed' }] },
  }, proof, headSha, profiles), false);
  assert.equal(hasExplicitSameHeadReviewerAcceptance({
    comments: {
      pageInfo: { hasNextPage: false },
      nodes: [
        { ...comment, author: { login: 'coderabbitai' }, body: 'original finding' },
        comment,
      ],
    },
  }, proof, headSha, profiles), false);
});

test('maint71 run writes reports and records a no-PR result with fake action clients', async () => {
  const originalCwd = process.cwd();
  const originalEnv = {
    REGISTERED_REPOS_INPUT: process.env.REGISTERED_REPOS_INPUT,
    CLEANUP_BRANCHES_INPUT: process.env.CLEANUP_BRANCHES_INPUT,
    DRY_RUN_INPUT: process.env.DRY_RUN_INPUT,
    AUTO_MERGE_INPUT: process.env.AUTO_MERGE_INPUT,
    OWNER_PR_PAT: process.env.OWNER_PR_PAT,
    SYNC_PR_MERGE_REPORT_JSON: process.env.SYNC_PR_MERGE_REPORT_JSON,
  };
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-run-'));
  const reportPath = path.join(tempDir, 'reports', 'merge-report.json');
  const summaries = [];
  const failures = [];
  const paginateCalls = [];
  const pullsListCalls = [];
  const github = {
    paginate: async (method, params) => {
      paginateCalls.push({ method, params });
      return [];
    },
    rest: {
      pulls: {
        list: async (params) => {
          pullsListCalls.push(params);
          return { data: [] };
        },
      },
      repos: { createDispatchEvent: () => {} },
    },
  };
  const core = {
    addRaw: () => ({ write: async () => {} }),
    notice: (message) => summaries.push(message),
    setFailed: (message) => failures.push(message),
    warning: (message) => summaries.push(message),
    summary: { addRaw: () => ({ write: async () => {} }) },
  };

  try {
    process.chdir(tempDir);
    process.env.REGISTERED_REPOS_INPUT = 'stranske/Ready';
    process.env.CLEANUP_BRANCHES_INPUT = 'false';
    process.env.DRY_RUN_INPUT = 'true';
    process.env.AUTO_MERGE_INPUT = 'false';
    process.env.OWNER_PR_PAT = 'test-owner-token';
    process.env.SYNC_PR_MERGE_REPORT_JSON = reportPath;

    await run({
      github,
      core,
      context: {
        repo: { owner: 'stranske', repo: 'Workflows' },
        payload: {},
        runId: 1,
        runNumber: 1,
        workflow: 'Maint 71',
        ref: 'refs/heads/main',
        sha: 'abc',
      },
    });

    const report = JSON.parse(fs.readFileSync(reportPath, 'utf8'));
    assert.equal(paginateCalls.length, 1);
    assert.equal(paginateCalls[0].params.repo, 'Ready');
    assert.equal(paginateCalls[0].params.state, 'open');
    assert.equal(paginateCalls[0].params.per_page, 100);
    assert.equal(pullsListCalls.length, 0);
    assert.equal(report.summary.no_prs, 1);
    assert.equal(fs.existsSync(path.join(tempDir, 'artifacts', 'sync-canary-evidence.json')), true);
    assert.deepEqual(failures, []);
  } finally {
    process.chdir(originalCwd);
    for (const [key, value] of Object.entries(originalEnv)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    fs.rmSync(tempDir, { recursive: true, force: true });
  }
});

test('maint71 fails closed before cross-repository API calls without OWNER_PR_PAT', async () => {
  const originalOwnerPat = process.env.OWNER_PR_PAT;
  try {
    delete process.env.OWNER_PR_PAT;
    await assert.rejects(
      run({
        github: {},
        core: { warning: () => {} },
        context: {
          repo: { owner: 'stranske', repo: 'Workflows' },
          payload: {},
        },
      }),
      /Maint 71 requires OWNER_PR_PAT/,
    );
  } finally {
    if (originalOwnerPat === undefined) delete process.env.OWNER_PR_PAT;
    else process.env.OWNER_PR_PAT = originalOwnerPat;
  }
});

test('maint71 accepts no-change canary evidence only while the exact base head is current', async () => {
  const originalCwd = process.cwd();
  const envKeys = [
    'REGISTERED_REPOS_INPUT',
    'CLEANUP_BRANCHES_INPUT',
    'DRY_RUN_INPUT',
    'AUTO_MERGE_INPUT',
    'EVIDENCE_ONLY_INPUT',
    'ACTIVE_SYNC_HASH_INPUT',
    'EXPECTED_PLAN_ID_INPUT',
    'EXPECTED_PLAN_SCOPE_INPUT',
    'EXPECTED_SCOPE_BASE_SHA_INPUT',
    'EXPECTED_SOURCE_COMMIT_INPUT',
    'CANARY_BASELINE_EVIDENCE_JSON',
    'CAMPAIGN_NO_CHANGE_EVIDENCE_JSON',
    'OWNER_PR_PAT',
    'CONSUMER_SYNC_CANARIES_PATH',
    'TRUSTED_SYNC_ACTORS',
    'SYNC_PR_MERGE_REPORT_JSON',
  ];
  const originalEnv = Object.fromEntries(envKeys.map((key) => [key, process.env[key]]));
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-no-change-'));
  const reportPath = path.join(tempDir, 'artifacts', 'merge-report.json');
  const canaryConfigPath = path.join(tempDir, 'consumer-sync-canaries.json');
  const repoName = 'stranske/Travel-Plan-Permission';
  const planId = `sha256:${'a'.repeat(64)}`;
  const sourceCommit = 'b'.repeat(40);
  const headSha = 'c'.repeat(40);
  fs.writeFileSync(
    canaryConfigPath,
    JSON.stringify({ canaries: [{ repo: repoName }] }),
  );
  const baseline = {
    schema: 'workflows.consumer-sync-canary-evidence/v1',
    version: 1,
    results: [{
      repo: repoName,
      plan_id: planId,
      plan_scope: 'full',
      scope_base_sha: '',
      source_commit: sourceCommit,
      head_sha: headSha,
      evidence_source: 'no-change-canary',
      required_check_state: 'success',
      active_review_thread_count: 0,
    }],
  };
  let checkConclusion = 'success';
  let requiredContexts = ['Gate / gate'];
  const github = {
    paginate: async (_method, params) => (
      params.ref === headSha
        ? [{ name: 'Gate / gate', status: 'completed', conclusion: checkConclusion }]
        : []
    ),
    rest: {
      pulls: { list: async () => ({ data: [] }) },
      checks: { listForRef: () => {} },
      repos: {
        get: async () => ({ data: { default_branch: 'main' } }),
        getContent: consumerDeclarationAbsent,
        getBranchProtection: async () => ({
          data: { required_status_checks: { contexts: requiredContexts, checks: [] } },
        }),
        getRepoRulesets: async () => ({ data: [] }),
        getCombinedStatusForRef: async () => ({ data: { statuses: [] } }),
        createDispatchEvent: async () => ({}),
      },
      git: {
        getRef: async () => ({ data: { object: { sha: headSha } } }),
      },
    },
  };
  const failures = [];
  const notices = [];
  const core = {
    notice: (message) => notices.push(message),
    setFailed: (message) => failures.push(message),
    warning: () => {},
    summary: { addRaw: () => ({ write: async () => {} }) },
  };

  try {
    process.chdir(tempDir);
    process.env.REGISTERED_REPOS_INPUT = repoName;
    process.env.CLEANUP_BRANCHES_INPUT = 'false';
    process.env.DRY_RUN_INPUT = 'true';
    process.env.AUTO_MERGE_INPUT = 'false';
    process.env.EVIDENCE_ONLY_INPUT = 'true';
    process.env.ACTIVE_SYNC_HASH_INPUT = 'candidate';
    process.env.EXPECTED_PLAN_ID_INPUT = planId;
    process.env.EXPECTED_PLAN_SCOPE_INPUT = 'full';
    process.env.EXPECTED_SCOPE_BASE_SHA_INPUT = '';
    process.env.EXPECTED_SOURCE_COMMIT_INPUT = sourceCommit;
    process.env.CANARY_BASELINE_EVIDENCE_JSON = JSON.stringify(baseline);
    // A keyed continuation can carry both documents. Candidate reconciliation
    // must ignore the opposite-lane document before attempting to parse it.
    process.env.CAMPAIGN_NO_CHANGE_EVIDENCE_JSON = '{not-candidate-evidence}';
    process.env.OWNER_PR_PAT = 'test-owner-token';
    process.env.CONSUMER_SYNC_CANARIES_PATH = canaryConfigPath;
    process.env.TRUSTED_SYNC_ACTORS = 'stranske';
    process.env.SYNC_PR_MERGE_REPORT_JSON = reportPath;

    await run({
      github,
      core,
      context: {
        repo: { owner: 'stranske', repo: 'Workflows' },
        payload: {},
        runId: 3,
        runNumber: 3,
        workflow: 'Maint 71',
        ref: 'refs/heads/main',
        sha: sourceCommit,
      },
    });

    const report = JSON.parse(fs.readFileSync(reportPath, 'utf8'));
    const evidence = JSON.parse(
      fs.readFileSync(path.join(tempDir, 'artifacts', 'sync-canary-evidence.json'), 'utf8'),
    );
    assert.equal(report.summary.evidence_recovered, 1);
    assert.equal(report.results[0].branch, 'sync/workflows-candidate');
    assert.equal(evidence.results[0].head_sha, headSha);
    assert.equal(evidence.results[0].evidence_source, 'no-change-canary');
    assert.deepEqual(failures, []);

    checkConclusion = 'failure';
    await run({
      github,
      core,
      context: {
        repo: { owner: 'stranske', repo: 'Workflows' },
        payload: {},
        runId: 4,
        runNumber: 4,
        workflow: 'Maint 71',
        ref: 'refs/heads/main',
        sha: sourceCommit,
      },
    });
    const redReport = JSON.parse(fs.readFileSync(reportPath, 'utf8'));
    assert.equal(redReport.summary.checks_failed, 1);
    assert.deepEqual(failures, []);
    assert.equal(
      notices.some((message) => /Canary evidence is incomplete or unsafe/.test(message)),
      true,
    );

    checkConclusion = 'success';
    requiredContexts = [];
    await run({
      github,
      core,
      context: {
        repo: { owner: 'stranske', repo: 'Workflows' },
        payload: {},
        runId: 5,
        runNumber: 5,
        workflow: 'Maint 71',
        ref: 'refs/heads/main',
        sha: sourceCommit,
      },
    });
    const unconfiguredReport = JSON.parse(fs.readFileSync(reportPath, 'utf8'));
    assert.equal(unconfiguredReport.summary.checks_failed, 1);
    assert.equal(
      unconfiguredReport.results[0].reason,
      'no_change_canary_required_checks_unconfigured',
    );
  } finally {
    process.chdir(originalCwd);
    for (const [key, value] of Object.entries(originalEnv)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    fs.rmSync(tempDir, { recursive: true, force: true });
  }
});

test('maint71 accepts exact-tree no-change delivery evidence without a redundant Gate', async () => {
  const originalCwd = process.cwd();
  const envKeys = [
    'REGISTERED_REPOS_INPUT',
    'CLEANUP_BRANCHES_INPUT',
    'DRY_RUN_INPUT',
    'AUTO_MERGE_INPUT',
    'ACTIVE_SYNC_HASH_INPUT',
    'EXPECTED_PLAN_ID_INPUT',
    'EXPECTED_PLAN_SCOPE_INPUT',
    'EXPECTED_SCOPE_BASE_SHA_INPUT',
    'EXPECTED_SOURCE_COMMIT_INPUT',
    'CANARY_BASELINE_EVIDENCE_JSON',
    'CAMPAIGN_NO_CHANGE_EVIDENCE_JSON',
    'OWNER_PR_PAT',
    'CONSUMER_SYNC_CANARIES_PATH',
    'TRUSTED_SYNC_ACTORS',
    'SYNC_PR_MERGE_REPORT_JSON',
  ];
  const originalEnv = Object.fromEntries(envKeys.map((key) => [key, process.env[key]]));
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-campaign-no-change-'));
  const reportPath = path.join(tempDir, 'artifacts', 'merge-report.json');
  const canaryConfigPath = path.join(tempDir, 'consumer-sync-canaries.json');
  const repoName = 'stranske/Ready';
  const planId = `sha256:${'a'.repeat(64)}`;
  const sourceCommit = 'b'.repeat(40);
  const headSha = 'c'.repeat(40);
  fs.writeFileSync(canaryConfigPath, JSON.stringify({ canaries: [] }));
  const evidence = {
    schema: 'workflows.consumer-sync-no-change-evidence/v1',
    version: 1,
    results: [{
      repo: repoName,
      plan_id: planId,
      plan_scope: 'full',
      scope_base_sha: '',
      source_commit: sourceCommit,
      head_sha: headSha,
      evidence_source: 'no-change-delivery',
      required_check_state: 'not-applicable',
      active_review_thread_count: 0,
      delivery_validation_state: 'exact-tree-no-change',
    }],
  };
  let requiredCheckReads = 0;
  const github = {
    paginate: async () => [],
    rest: {
      pulls: { list: async () => ({ data: [] }) },
      repos: {
        get: async () => ({ data: { default_branch: 'main' } }),
        getContent: consumerDeclarationAbsent,
        getBranchProtection: async () => {
          requiredCheckReads += 1;
          throw new Error('campaign delivery no-change evidence must not read required checks');
        },
        createDispatchEvent: async () => ({}),
      },
      git: {
        getRef: async () => ({ data: { object: { sha: headSha } } }),
      },
    },
  };
  const failures = [];
  const core = {
    notice: () => {},
    setFailed: (message) => failures.push(message),
    warning: () => {},
    summary: { addRaw: () => ({ write: async () => {} }) },
  };

  try {
    process.chdir(tempDir);
    process.env.REGISTERED_REPOS_INPUT = repoName;
    process.env.CLEANUP_BRANCHES_INPUT = 'false';
    process.env.DRY_RUN_INPUT = 'true';
    process.env.AUTO_MERGE_INPUT = 'false';
    process.env.ACTIVE_SYNC_HASH_INPUT = 'campaign';
    process.env.EXPECTED_PLAN_ID_INPUT = planId;
    process.env.EXPECTED_PLAN_SCOPE_INPUT = 'full';
    process.env.EXPECTED_SCOPE_BASE_SHA_INPUT = '';
    process.env.EXPECTED_SOURCE_COMMIT_INPUT = sourceCommit;
    process.env.CANARY_BASELINE_EVIDENCE_JSON = '';
    process.env.CAMPAIGN_NO_CHANGE_EVIDENCE_JSON = JSON.stringify(evidence);
    process.env.OWNER_PR_PAT = 'test-owner-token';
    process.env.CONSUMER_SYNC_CANARIES_PATH = canaryConfigPath;
    process.env.TRUSTED_SYNC_ACTORS = 'stranske';
    process.env.SYNC_PR_MERGE_REPORT_JSON = reportPath;

    await run({
      github,
      core,
      context: {
        repo: { owner: 'stranske', repo: 'Workflows' },
        payload: {},
        runId: 6,
        runNumber: 6,
        workflow: 'Maint 71',
        ref: 'refs/heads/main',
        sha: sourceCommit,
      },
    });

    const report = JSON.parse(fs.readFileSync(reportPath, 'utf8'));
    assert.equal(report.results[0].status, 'campaign_no_change_verified');
    assert.equal(report.results[0].source_commit, sourceCommit);
    assert.equal(requiredCheckReads, 0);
    assert.deepEqual(failures, []);
  } finally {
    process.chdir(originalCwd);
    for (const [key, value] of Object.entries(originalEnv)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    fs.rmSync(tempDir, { recursive: true, force: true });
  }
});

test('maint71 recovers exact-head evidence from an already-merged candidate PR', async () => {
  const originalCwd = process.cwd();
  const envKeys = [
    'REGISTERED_REPOS_INPUT',
    'CLEANUP_BRANCHES_INPUT',
    'DRY_RUN_INPUT',
    'AUTO_MERGE_INPUT',
    'EVIDENCE_ONLY_INPUT',
    'ACTIVE_SYNC_HASH_INPUT',
    'EXPECTED_PLAN_ID_INPUT',
    'EXPECTED_PLAN_SCOPE_INPUT',
    'EXPECTED_SCOPE_BASE_SHA_INPUT',
    'EXPECTED_SOURCE_COMMIT_INPUT',
    'OWNER_PR_PAT',
    'CONSUMER_SYNC_CANARIES_PATH',
    'TRUSTED_SYNC_ACTORS',
    'SYNC_PR_MERGE_REPORT_JSON',
  ];
  const originalEnv = Object.fromEntries(envKeys.map((key) => [key, process.env[key]]));
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-recovery-'));
  const reportPath = path.join(tempDir, 'artifacts', 'merge-report.json');
  const canaryConfigPath = path.join(tempDir, 'consumer-sync-canaries.json');
  fs.writeFileSync(
    canaryConfigPath,
    JSON.stringify({ canaries: [{ repo: 'stranske/Travel-Plan-Permission' }] }),
  );
  const marker = '<!-- workflows-consumer-sync:v1 {"schema":"workflows-consumer-sync-pr/v1","consumer_repo":"stranske/Travel-Plan-Permission","plan_id":"plan-abc","sync_phase":"canary"} -->';
  const delivery = '<!-- sync-pr-delivery-record:v1 {"schema":"sync-pr-delivery-record/v1","durable_issue_url":"https://github.com/stranske/Workflows/issues/1836","plan_id":"plan-abc","generation":"candidate-1","repository":"stranske/Travel-Plan-Permission","desired_tree_hash":"tree-abc","source_commit":"source-abc","lease_expires_at":"2099-08-14T00:00:00Z","predecessor_prs":[],"successor_prs":[]} -->';
  const mergedCandidate = {
    number: 1427,
    title: 'chore: sync workflow templates',
    body: `${marker}\n${delivery}`,
    created_at: '2026-08-11T05:22:39Z',
    updated_at: '2026-08-11T07:31:00Z',
    merged_at: '2026-08-11T07:31:00Z',
    state: 'closed',
    base: { ref: 'main' },
    head: { ref: 'sync/workflows-candidate', sha: 'head-abc' },
    user: { login: 'stranske' },
  };
  const unrelatedOpenDelivery = {
    ...mergedCandidate,
    number: 1428,
    merged_at: null,
    state: 'open',
    head: { ref: 'deps/sync-dev-versions-other', sha: 'head-other' },
  };
  const github = {
    paginate: async (_method, params) => {
      if (params.ref === 'head-abc') {
        return [
          { name: 'Gate / gate', status: 'completed', conclusion: 'success' },
          {
            name: 'Record autofix dispatch completion',
            status: 'completed',
            conclusion: 'cancelled',
          },
          { name: 'Resolve Context', status: 'completed', conclusion: 'cancelled' },
        ];
      }
      return params.state === 'open' ? [unrelatedOpenDelivery] : [];
    },
    graphql: async () => ({
      repository: {
        object: {
          signature: { isValid: true, state: 'VALID', wasSignedByGitHub: true },
        },
        pullRequest: {
          state: 'MERGED',
          mergedAt: mergedCandidate.merged_at,
          headRefOid: mergedCandidate.head.sha,
          body: mergedCandidate.body,
          createdAt: mergedCandidate.created_at,
          updatedAt: mergedCandidate.updated_at,
          reviewThreads: { pageInfo: { hasNextPage: false }, nodes: [] },
        },
      },
    }),
    rest: {
      pulls: {
        list: async (params) => ({
          data: params.head === 'stranske:sync/workflows-candidate'
            ? [mergedCandidate]
            : [],
        }),
        get: async () => ({ data: mergedCandidate }),
      },
      checks: { listForRef: () => {} },
      git: { getCommit: async () => ({ data: { tree: { sha: 'tree-abc' } } }) },
      repos: {
        getContent: consumerDeclarationAbsent,
        getBranchProtection: async () => {
          const error = new Error('Resource not accessible by integration');
          error.status = 403;
          throw error;
        },
        getRepoRulesets: async () => ({
          data: [{ id: 7928264, name: 'Main', enforcement: 'active' }],
        }),
        getRepoRuleset: async () => ({
          data: {
            id: 7928264,
            enforcement: 'active',
            conditions: { ref_name: { include: ['~DEFAULT_BRANCH'], exclude: [] } },
            rules: [{
              type: 'required_status_checks',
              parameters: { required_status_checks: [{ context: 'Gate / gate' }] },
            }],
          },
        }),
        getCombinedStatusForRef: async () => ({ data: { statuses: [] } }),
        createDispatchEvent: async () => ({}),
      },
    },
  };
  const failures = [];
  const core = {
    addRaw: () => ({ write: async () => {} }),
    notice: () => {},
    setFailed: (message) => failures.push(message),
    warning: () => {},
    summary: { addRaw: () => ({ write: async () => {} }) },
  };

  try {
    process.chdir(tempDir);
    process.env.REGISTERED_REPOS_INPUT =
      'stranske/Travel-Plan-Permission,stranske/Collab-Admin';
    process.env.CLEANUP_BRANCHES_INPUT = 'false';
    process.env.DRY_RUN_INPUT = 'true';
    process.env.AUTO_MERGE_INPUT = 'false';
    process.env.ACTIVE_SYNC_HASH_INPUT = 'candidate';
    process.env.EXPECTED_PLAN_ID_INPUT = 'plan-abc';
    process.env.EXPECTED_PLAN_SCOPE_INPUT = 'full';
    process.env.EXPECTED_SCOPE_BASE_SHA_INPUT = '';
    process.env.EXPECTED_SOURCE_COMMIT_INPUT = 'source-abc';
    process.env.OWNER_PR_PAT = 'test-owner-token';
    process.env.EVIDENCE_ONLY_INPUT = 'true';
    process.env.CONSUMER_SYNC_CANARIES_PATH = canaryConfigPath;
    process.env.TRUSTED_SYNC_ACTORS = 'stranske';
    process.env.SYNC_PR_MERGE_REPORT_JSON = reportPath;

    await run({
      github,
      core,
      context: {
        repo: { owner: 'stranske', repo: 'Workflows' },
        payload: {},
        runId: 2,
        runNumber: 2,
        workflow: 'Maint 71',
        ref: 'refs/heads/main',
        sha: 'source-abc',
      },
    });

    const report = JSON.parse(fs.readFileSync(reportPath, 'utf8'));
    const evidence = JSON.parse(
      fs.readFileSync(path.join(tempDir, 'artifacts', 'sync-canary-evidence.json'), 'utf8'),
    );
    assert.equal(report.summary.evidence_recovered, 1);
    assert.deepEqual(report.inputs.repos, ['stranske/Travel-Plan-Permission']);
    assert.equal(evidence.results[0].pr, 1427);
    assert.equal(evidence.results[0].head_sha, 'head-abc');
    assert.equal(evidence.results[0].evidence_source, 'merged-candidate-recovery');
    assert.deepEqual(failures, []);
  } finally {
    process.chdir(originalCwd);
    for (const [key, value] of Object.entries(originalEnv)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    fs.rmSync(tempDir, { recursive: true, force: true });
  }
});

test('maint71 prepare pass recovers an already-merged campaign row', async () => {
  const originalCwd = process.cwd();
  const envKeys = [
    'REGISTERED_REPOS_INPUT',
    'CLEANUP_BRANCHES_INPUT',
    'DRY_RUN_INPUT',
    'AUTO_MERGE_INPUT',
    'PREPARE_ONLY_INPUT',
    'ACTIVE_SYNC_HASH_INPUT',
    'EXPECTED_PLAN_ID_INPUT',
    'EXPECTED_PLAN_SCOPE_INPUT',
    'EXPECTED_SCOPE_BASE_SHA_INPUT',
    'EXPECTED_SOURCE_COMMIT_INPUT',
    'OWNER_PR_PAT',
    'CONSUMER_SYNC_CANARIES_PATH',
    'TRUSTED_SYNC_ACTORS',
    'SYNC_PR_MERGE_REPORT_JSON',
  ];
  const originalEnv = Object.fromEntries(envKeys.map((key) => [key, process.env[key]]));
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-campaign-recovery-'));
  const reportPath = path.join(tempDir, 'artifacts', 'merge-report.json');
  const canaryConfigPath = path.join(tempDir, 'consumer-sync-canaries.json');
  fs.writeFileSync(canaryConfigPath, JSON.stringify({ canaries: [] }));
  const marker = '<!-- workflows-consumer-sync:v1 {"schema":"workflows-consumer-sync-pr/v1","consumer_repo":"stranske/Travel-Plan-Permission","plan_id":"plan-abc","sync_phase":"promotion"} -->';
  const delivery = '<!-- sync-pr-delivery-record:v1 {"schema":"sync-pr-delivery-record/v1","durable_issue_url":"https://github.com/stranske/Workflows/issues/1836","plan_id":"plan-abc","generation":"campaign-1","repository":"stranske/Travel-Plan-Permission","desired_tree_hash":"tree-abc","source_commit":"source-abc","lease_expires_at":"2099-08-14T00:00:00Z","predecessor_prs":[],"successor_prs":[]} -->';
  const mergedCampaign = {
    number: 1448,
    title: 'chore: sync workflow templates',
    body: `${marker}\n${delivery}`,
    created_at: '2026-08-11T05:22:39Z',
    updated_at: '2026-08-11T07:31:00Z',
    merged_at: '2026-08-11T07:31:00Z',
    state: 'closed',
    base: { ref: 'main' },
    head: { ref: 'sync/workflows-delivery', sha: 'head-campaign' },
    user: { login: 'stranske' },
  };
  const github = {
    paginate: async () => [],
    graphql: async () => ({
      repository: {
        object: {
          signature: { isValid: true, state: 'VALID', wasSignedByGitHub: true },
        },
        pullRequest: {
          state: 'MERGED',
          mergedAt: mergedCampaign.merged_at,
          headRefOid: mergedCampaign.head.sha,
          body: mergedCampaign.body,
          createdAt: mergedCampaign.created_at,
          updatedAt: mergedCampaign.updated_at,
          reviewThreads: { pageInfo: { hasNextPage: false }, nodes: [] },
        },
      },
    }),
    rest: {
      pulls: {
        list: async (params) => ({
          data: params.head === 'stranske:sync/workflows-delivery'
            ? [mergedCampaign]
            : [],
        }),
        get: async () => ({ data: mergedCampaign }),
      },
      checks: { listForRef: () => {} },
      git: { getCommit: async () => ({ data: { tree: { sha: 'tree-abc' } } }) },
      repos: {
        getContent: consumerDeclarationAbsent,
        getBranchProtection: async () => {
          const error = new Error('Resource not accessible by integration');
          error.status = 403;
          throw error;
        },
        getRepoRulesets: async () => ({ data: [] }),
        getCombinedStatusForRef: async () => ({ data: { statuses: [] } }),
        createDispatchEvent: async () => ({}),
      },
    },
  };
  const failures = [];
  const core = {
    addRaw: () => ({ write: async () => {} }),
    notice: () => {},
    setFailed: (message) => failures.push(message),
    warning: () => {},
    summary: { addRaw: () => ({ write: async () => {} }) },
  };

  try {
    process.chdir(tempDir);
    process.env.REGISTERED_REPOS_INPUT =
      'stranske/Travel-Plan-Permission,stranske/Collab-Admin';
    process.env.CLEANUP_BRANCHES_INPUT = 'false';
    process.env.DRY_RUN_INPUT = 'true';
    process.env.AUTO_MERGE_INPUT = 'false';
    process.env.PREPARE_ONLY_INPUT = 'true';
    process.env.ACTIVE_SYNC_HASH_INPUT = 'campaign';
    process.env.EXPECTED_PLAN_ID_INPUT = 'plan-abc';
    process.env.EXPECTED_PLAN_SCOPE_INPUT = 'full';
    process.env.EXPECTED_SCOPE_BASE_SHA_INPUT = '';
    process.env.EXPECTED_SOURCE_COMMIT_INPUT = 'source-abc';
    process.env.OWNER_PR_PAT = 'test-owner-token';
    process.env.CONSUMER_SYNC_CANARIES_PATH = canaryConfigPath;
    process.env.TRUSTED_SYNC_ACTORS = 'stranske';
    process.env.SYNC_PR_MERGE_REPORT_JSON = reportPath;

    await run({
      github,
      core,
      context: {
        repo: { owner: 'stranske', repo: 'Workflows' },
        payload: {},
        runId: 3,
        runNumber: 3,
        workflow: 'Maint 71',
        ref: 'refs/heads/main',
        sha: 'source-abc',
      },
    });

    const report = JSON.parse(fs.readFileSync(reportPath, 'utf8'));
    assert.equal(report.summary.merged, 1);
    assert.equal(report.results[0].pr, 1448);
    assert.equal(report.results[0].head_sha, 'head-campaign');
    assert.equal(report.results[0].delivery_generation, 'campaign-1');
    assert.equal(report.results[0].evidence_source, 'campaign-prepare-recovery');
    assert.deepEqual(failures, []);
  } finally {
    process.chdir(originalCwd);
    for (const [key, value] of Object.entries(originalEnv)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    fs.rmSync(tempDir, { recursive: true, force: true });
  }
});

test('normalizeSyncHash accepts raw hashes and branch names', () => {
  assert.equal(normalizeSyncHash('5108b94a2435'), '5108b94a2435');
  assert.equal(normalizeSyncHash('sync/workflows-5108b94a2435'), '5108b94a2435');
  assert.equal(normalizeSyncHash('sync/workflows-candidate'), 'candidate');
  assert.equal(syncBranchForHash('5108b94a2435'), 'sync/workflows-5108b94a2435');
  assert.equal(syncBranchForHash('candidate'), 'sync/workflows-candidate');
});

test('selectLatestMergedCandidatePr recovers only the newest trusted merged candidate', () => {
  const candidate = (
    number,
    mergedAt,
    actor = 'stranske',
    planId = 'plan-current',
    sourceCommit = 'source-current',
  ) => ({
    ...pr(number, 'sync/workflows-candidate', '2026-08-11T01:00:00Z'),
    merged_at: mergedAt,
    head: { ref: 'sync/workflows-candidate', sha: `head-${number}` },
    user: { login: actor },
    body: `<!-- sync-pr-delivery-record:v1 ${JSON.stringify({
      schema: 'sync-pr-delivery-record/v1',
      durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
      plan_id: planId,
      generation: `candidate-${number}`,
      repository: 'stranske/Ready',
      desired_tree_hash: `tree-${number}`,
      source_commit: sourceCommit,
      lease_expires_at: '2099-08-14T00:00:00Z',
      predecessor_prs: [],
      successor_prs: [],
    })} -->`,
  });
  const selected = selectLatestMergedCandidatePr([
    candidate(1, '2026-08-11T02:00:00Z'),
    candidate(2, '2026-08-11T03:00:00Z'),
    candidate(3, '2026-08-11T04:00:00Z', 'untrusted'),
    candidate(5, '2026-08-11T05:00:00Z', 'stranske', 'plan-stale', 'source-stale'),
    { ...candidate(4, null), merged_at: null },
  ], ['stranske'], {
    planId: 'plan-current',
    sourceCommit: 'source-current',
  });

  assert.equal(selected.number, 2);
  assert.equal(selectLatestMergedCandidatePr([
    candidate(5, '2026-08-11T05:00:00Z', 'stranske', 'plan-stale', 'source-stale'),
  ], ['stranske'], {
    planId: 'plan-current',
    sourceCommit: 'source-current',
  }), null);
});

test('validateExpectedCandidateIdentity binds open candidates to every immutable input', () => {
  const expected = {
    expectedPlanId: 'plan-current',
    expectedPlanScope: 'source-delta',
    expectedScopeBaseSha: 'a'.repeat(40),
    expectedSourceCommit: 'b'.repeat(40),
    repository: 'stranske/Ready',
  };
  const metadata = {
    consumer_repo: 'stranske/Ready',
    plan_id: 'plan-current',
    plan_scope: 'source-delta',
    scope_base_sha: 'a'.repeat(40),
    source_sha: 'b'.repeat(40),
    source_commit: 'b'.repeat(40),
  };
  const deliveryRecord = {
    repository: 'stranske/Ready',
    plan_id: 'plan-current',
    source_commit: 'b'.repeat(40),
  };
  assert.deepEqual(validateExpectedCandidateIdentity({
    metadata,
    deliveryRecord,
    ...expected,
  }), { ok: true, errors: [] });

  const stale = validateExpectedCandidateIdentity({
    metadata: { ...metadata, source_commit: 'c'.repeat(40) },
    deliveryRecord: { ...deliveryRecord, plan_id: 'plan-stale' },
    ...expected,
  });
  assert.equal(stale.ok, false);
  assert.deepEqual(stale.errors, [
    'delivery_plan_id_mismatch',
    'metadata_source_commit_mismatch',
  ]);
});

test('validateCanaryEvidence fails closed on missing, mixed, red, or reviewed canaries', () => {
  const expected = ['stranske/A', 'stranske/B'];
  const valid = [
    { repo: 'stranske/A', plan_id: 'plan-1', required_check_state: 'success', active_review_thread_count: 0 },
    { repo: 'stranske/B', plan_id: 'plan-1', required_check_state: 'success', active_review_thread_count: 0 },
  ];
  assert.deepEqual(validateCanaryEvidence(valid, expected), {
    ok: true,
    errors: [],
    plan_id: 'plan-1',
    plan_scope: 'full',
    scope_base_sha: '',
    source_commit: '',
  });

  const invalid = validateCanaryEvidence([
    { ...valid[0], required_check_state: 'checks_failed' },
    { ...valid[1], plan_id: 'plan-2', active_review_thread_count: 1 },
  ], expected);
  assert.equal(invalid.ok, false);
  assert.ok(invalid.errors.includes('required_checks_not_green:stranske/A'));
  assert.ok(invalid.errors.includes('active_review_debt:stranske/B'));
  assert.ok(invalid.errors.includes('missing_or_mixed_canary_plan'));
});

test('validateCanaryEvidence preserves one immutable source-delta range', () => {
  const expected = ['stranske/A', 'stranske/B'];
  const base = '1'.repeat(40);
  const head = '2'.repeat(40);
  const valid = expected.map((repo) => ({
    repo,
    plan_id: 'plan-1',
    plan_scope: 'source-delta',
    scope_base_sha: base,
    source_commit: head,
    required_check_state: 'success',
    active_review_thread_count: 0,
  }));

  assert.deepEqual(validateCanaryEvidence(valid, expected), {
    ok: true,
    errors: [],
    plan_id: 'plan-1',
    plan_scope: 'source-delta',
    scope_base_sha: base,
    source_commit: head,
  });
  const mixed = validateCanaryEvidence(
    [valid[0], { ...valid[1], source_commit: '3'.repeat(40) }],
    expected,
  );
  assert.equal(mixed.ok, false);
  assert.ok(mixed.errors.includes('missing_or_mixed_canary_source_commit'));
  const missingBase = validateCanaryEvidence(
    [valid[0], { ...valid[1], scope_base_sha: '' }],
    expected,
  );
  assert.equal(missingBase.ok, false);
  assert.ok(missingBase.errors.includes('missing_or_mixed_canary_scope_base'));
  const missingSource = validateCanaryEvidence(
    [valid[0], { ...valid[1], source_commit: '' }],
    expected,
  );
  assert.equal(missingSource.ok, false);
  assert.ok(missingSource.errors.includes('missing_or_mixed_canary_source_commit'));
  const malformed = validateCanaryEvidence(
    valid.map((row) => ({ ...row, scope_base_sha: 'not-a-commit' })),
    expected,
  );
  assert.equal(malformed.ok, false);
  assert.ok(malformed.errors.includes('invalid_canary_scope_base'));
});

test('source-delta evidence is bound to the immutable generated commit message', () => {
  const planId = `sha256:${'a'.repeat(64)}`;
  const base = '1'.repeat(40);
  const head = '2'.repeat(40);
  const metadata = {
    plan_id: planId,
    plan_scope: 'source-delta',
    scope_base_sha: base,
    source_commit: head,
  };
  const deliveryRecord = { plan_id: planId, source_commit: head };
  const commitMessage = [
    'chore: sync workflow templates from Workflows repo',
    '',
    `Consumer-sync plan ID: ${planId}`,
    'Plan scope: source-delta',
    `Scope base SHA: ${base}`,
    `Source commit: ${head}`,
  ].join('\n');

  assert.deepEqual(
    validateSourceDeltaEvidenceBinding({ metadata, deliveryRecord, commitMessage }),
    { ok: true, errors: [] },
  );
  const tampered = validateSourceDeltaEvidenceBinding({
    metadata: { ...metadata, source_commit: '3'.repeat(40) },
    deliveryRecord,
    commitMessage,
  });
  assert.equal(tampered.ok, false);
  assert.ok(tampered.errors.includes('source_delta_commit_record_mismatch'));
  assert.ok(tampered.errors.includes('source_delta_source_commit_mismatch'));
});

test('parseBooleanInput preserves explicit false values', () => {
  assert.equal(parseBooleanInput('false', true), false);
  assert.equal(parseBooleanInput(false, true), false);
  assert.equal(parseBooleanInput('0', true), false);
  assert.equal(parseBooleanInput('', true), true);
  assert.equal(parseBooleanInput(undefined, false), false);
});

test('post-push review window fails closed until seven full minutes elapse', () => {
  const prState = {
    created_at: '2026-08-11T13:00:00Z',
    updated_at: '2026-08-11T13:02:00Z',
  };
  assert.deepEqual(
    evaluatePostPushReviewWindow(prState, '2026-08-11T13:08:59Z'),
    {
      ready: false,
      reason: 'review_window_pending',
      anchor_at: '2026-08-11T13:02:00.000Z',
      eligible_at: '2026-08-11T13:09:00.000Z',
    },
  );
  assert.equal(
    evaluatePostPushReviewWindow(prState, '2026-08-11T13:09:00Z').ready,
    true,
  );
  assert.equal(evaluatePostPushReviewWindow({}, '2026-08-11T13:09:00Z').ready, false);

  const exactHeadWithLaterReviewActivity = evaluatePostPushReviewWindow({
    head: {
      sha: 'head-abc',
      observed_sha: 'head-abc',
      observed_at: '2026-08-11T12:00:00Z',
    },
    updated_at: '2026-08-11T13:08:00Z',
  }, '2026-08-11T12:07:00Z');
  assert.equal(exactHeadWithLaterReviewActivity.ready, true);
  assert.equal(exactHeadWithLaterReviewActivity.anchor_at, '2026-08-11T12:00:00.000Z');

  const mismatchedHeadObservation = evaluatePostPushReviewWindow({
    head: {
      sha: 'head-new',
      observed_sha: 'head-old',
      observed_at: '2026-08-11T12:00:00Z',
    },
    updated_at: '2026-08-11T13:08:00Z',
  }, '2026-08-11T13:14:59Z');
  assert.equal(mismatchedHeadObservation.ready, false);
  assert.equal(mismatchedHeadObservation.anchor_at, '2026-08-11T13:08:00.000Z');
});

test('reviewer settlement never requires every configured reviewer', () => {
  const base = {
    reviewStartedAt: '2026-08-11T13:00:00Z',
    configuredReviewers: ['copilot', 'codex', 'coderabbit'],
    minimumResponses: 1,
    quietPeriodMs: 7 * 60 * 1000,
    maxWaitMs: 15 * 60 * 1000,
  };
  assert.equal(evaluateReviewerSettlement({
    ...base,
    now: '2026-08-11T13:08:00Z',
    respondedReviewers: ['copilot'],
  }).reason, 'review_quorum_met');
  assert.equal(evaluateReviewerSettlement({
    ...base,
    now: '2026-08-11T13:08:00Z',
    unavailableReviewers: ['copilot', 'codex', 'coderabbit'],
  }).reason, 'review_capacity_degraded');
  assert.equal(evaluateReviewerSettlement({
    ...base,
    now: '2026-08-11T13:16:00Z',
  }).reason, 'review_timeout_degraded');
  assert.equal(evaluateReviewerSettlement({
    ...base,
    now: '2026-08-11T13:06:59Z',
    respondedReviewers: ['copilot'],
  }).ready, false);
  assert.deepEqual(evaluateReviewerSettlement({
    ...base,
    now: '2026-08-11T13:08:00Z',
  }), {
    ready: false,
    reason: 'review_quorum_pending',
    eligible_at: '2026-08-11T13:15:00.000Z',
    responded: [],
    unavailable: [],
  });
  assert.equal(evaluateReviewerSettlement({
    ...base,
    now: '2026-08-11T13:08:00Z',
    quietPeriodMs: Number.NaN,
    maxWaitMs: Number.NaN,
    minimumResponses: Number.NaN,
  }).reason, 'review_quorum_pending');
  assert.equal(
    isReviewerCapacitySignal('Reviewer unavailable: quota exceeded', ['reviewer unavailable']),
    true,
  );
  assert.equal(
    isReviewerCapacitySignal('Review rate-limit exceeded', ['review rate-limit exceeded']),
    true,
  );
  assert.equal(isReviewerCapacitySignal('Please add rate-limit handling.', ['review rate-limit']), false);
  assert.equal(isReviewerNonResponseSignal('Review skipped: excluded by label', ['review skipped']), true);
});

test('review policy normalizes invalid numeric values to finite defaults', () => {
  const policy = normalizeReviewPolicy({
    minimum_responses: 'invalid',
    quiet_period_minutes: Number.NaN,
    maximum_wait_minutes: -1,
    reviewers: 'invalid',
    capacity_patterns: null,
  });
  assert.equal(policy.minimum_responses, 1);
  assert.equal(policy.quiet_period_minutes, 7);
  assert.equal(policy.maximum_wait_minutes, 15);
  assert.deepEqual(policy.reviewers, []);
  assert.deepEqual(policy.capacity_patterns, []);
  assert.deepEqual(policy.non_response_patterns, []);
});

test('reviewer evidence query retries and fails closed when GraphQL is unavailable', async () => {
  const warnings = [];
  let retryCalls = 0;
  const result = await collectReviewerEvidence({
    owner: 'stranske',
    repo: 'Ready',
    number: 99,
    reviewStartedAt: '2026-08-11T13:00:00Z',
    withRetry: async (operation) => {
      retryCalls += 1;
      return operation({
        graphql: async () => {
          throw new Error('rate limited');
        },
      });
    },
    core: { warning: (message) => warnings.push(message) },
  });
  assert.equal(retryCalls, 1);
  assert.deepEqual(result, { responded: [], unavailable: [], truncated: true });
  assert.match(warnings[0], /Unable to read reviewer evidence/);
});

test('legacy reviewer status preserves its timestamp and satisfies reviewer evidence', async () => {
  const check = legacyStatusAsCheck({
    context: 'CodeRabbit',
    state: 'success',
    created_at: '2026-08-11T13:07:30Z',
    updated_at: '2026-08-11T13:08:00Z',
  });
  assert.deepEqual(check, {
    name: 'CodeRabbit',
    status: 'completed',
    conclusion: 'success',
    completed_at: '2026-08-11T13:08:00Z',
    summary: '',
  });

  const evidence = await collectReviewerEvidence({
    owner: 'stranske',
    repo: 'Ready',
    number: 99,
    reviewStartedAt: '2026-08-11T13:07:00Z',
    checkRuns: [check],
    reviewerProfiles: [{ id: 'coderabbit', check_names: ['CodeRabbit'] }],
    withRetry: async (operation) => operation({
      graphql: async () => ({
        repository: {
          pullRequest: {
            comments: { nodes: [], pageInfo: { hasNextPage: false } },
            reviews: { nodes: [], pageInfo: { hasNextPage: false } },
            reviewThreads: { nodes: [], pageInfo: { hasNextPage: false } },
          },
        },
      }),
    }),
    core: { warning: () => {} },
  });
  assert.deepEqual(evidence, {
    responded: ['coderabbit'],
    unavailable: [],
    truncated: false,
  });
});

test('reviewer evidence rejects late responses bound to an older head', async () => {
  const oldHead = 'a'.repeat(40);
  const currentHead = 'b'.repeat(40);
  const evidence = await collectReviewerEvidence({
    owner: 'stranske', repo: 'Ready', number: 99,
    reviewStartedAt: '2026-08-11T13:07:00Z', headSha: currentHead,
    reviewerProfiles: [{ id: 'codex', logins: ['codex'], check_names: [] }],
    withRetry: async (operation) => operation({ graphql: async () => ({
      repository: { pullRequest: {
        comments: { nodes: [{ body: `Review complete for ${oldHead}`,
          createdAt: '2026-08-11T13:08:00Z', author: { login: 'codex' } }],
        pageInfo: { hasNextPage: false } },
        reviews: { nodes: [{ body: 'Reviewed', submittedAt: '2026-08-11T13:08:00Z',
          commit: { oid: oldHead }, author: { login: 'codex' } }],
        pageInfo: { hasNextPage: false } },
        reviewThreads: { nodes: [], pageInfo: { hasNextPage: false } },
      } },
    }) }),
    core: { warning: () => {} },
  });
  assert.deepEqual(evidence, { responded: [], unavailable: [], truncated: false });
});

test('reviewer evidence does not count explicit skipped-review status as a response', async () => {
  const check = legacyStatusAsCheck({
    context: 'CodeRabbit',
    state: 'success',
    description: 'Review skipped: excluded by label configuration',
    updated_at: '2026-08-11T13:08:00Z',
  });
  const evidence = await collectReviewerEvidence({
    owner: 'stranske',
    repo: 'Ready',
    number: 99,
    reviewStartedAt: '2026-08-11T13:07:00Z',
    checkRuns: [check],
    reviewerProfiles: [{ id: 'coderabbit', check_names: ['CodeRabbit'] }],
    reviewerNonResponsePatterns: ['review skipped', 'excluded by label'],
    withRetry: async (operation) => operation({
      graphql: async () => ({
        repository: {
          pullRequest: {
            comments: { nodes: [], pageInfo: { hasNextPage: false } },
            reviews: { nodes: [], pageInfo: { hasNextPage: false } },
            reviewThreads: { nodes: [], pageInfo: { hasNextPage: false } },
          },
        },
      }),
    }),
    core: { warning: () => {} },
  });
  assert.deepEqual(evidence, {
    responded: [],
    unavailable: ['coderabbit'],
    truncated: false,
  });
});

test('reviewer evidence counts a completed negative verdict with substantive output', async () => {
  const evidence = await collectReviewerEvidence({
    owner: 'stranske',
    repo: 'Ready',
    number: 99,
    reviewStartedAt: '2026-08-11T13:07:00Z',
    checkRuns: [{
      name: 'CodeRabbit',
      status: 'completed',
      conclusion: 'failure',
      completed_at: '2026-08-11T13:08:00Z',
      output: { summary: 'Found a blocking workflow regression.' },
    }],
    reviewerProfiles: [{ id: 'coderabbit', check_names: ['CodeRabbit'] }],
    reviewerNonResponsePatterns: ['review skipped'],
    withRetry: async (operation) => operation({
      graphql: async () => ({
        repository: {
          pullRequest: {
            comments: { nodes: [], pageInfo: { hasNextPage: false } },
            reviews: { nodes: [], pageInfo: { hasNextPage: false } },
            reviewThreads: { nodes: [], pageInfo: { hasNextPage: false } },
          },
        },
      }),
    }),
    core: { warning: () => {} },
  });
  assert.deepEqual(evidence, {
    responded: ['coderabbit'],
    unavailable: [],
    truncated: false,
  });
});

test('reviewer evidence preserves a response across a later capacity signal', async () => {
  const evidence = await collectReviewerEvidence({
    owner: 'stranske',
    repo: 'Ready',
    number: 99,
    reviewStartedAt: '2026-08-11T13:07:00Z',
    checkRuns: [{
      name: 'CodeRabbit',
      status: 'completed',
      conclusion: 'success',
      completed_at: '2026-08-11T13:09:00Z',
      summary: 'Review skipped because the reviewer quota is exhausted.',
    }],
    reviewerProfiles: [{
      id: 'coderabbit',
      logins: ['coderabbitai'],
      check_names: ['CodeRabbit'],
    }],
    reviewerCapacityPatterns: ['quota'],
    reviewerNonResponsePatterns: ['review skipped'],
    withRetry: async (operation) => operation({
      graphql: async () => ({
        repository: {
          pullRequest: {
            comments: {
              nodes: [{
                body: 'Reviewed the delivery and found no actionable problems.',
                createdAt: '2026-08-11T13:08:00Z',
                author: { login: 'coderabbitai' },
              }],
              pageInfo: { hasNextPage: false },
            },
            reviews: { nodes: [], pageInfo: { hasNextPage: false } },
            reviewThreads: { nodes: [], pageInfo: { hasNextPage: false } },
          },
        },
      }),
    }),
    core: { warning: () => {} },
  });
  assert.deepEqual(evidence, {
    responded: ['coderabbit'],
    unavailable: [],
    truncated: false,
  });
});

test('review non-response policy does not match generic feature availability prose', () => {
  const policy = JSON.parse(fs.readFileSync(
    path.join(__dirname, '../../../config/consumer_sync_review_policy.json'),
    'utf8',
  ));
  assert.equal(
    isReviewerNonResponseSignal(
      'The optional test feature is not enabled in this repository.',
      policy.non_response_patterns,
    ),
    false,
  );
  assert.equal(
    isReviewerNonResponseSignal('Automated review is disabled.', policy.non_response_patterns),
    false,
  );
  assert.equal(
    isReviewerNonResponseSignal('Review is disabled for this repository.', policy.non_response_patterns),
    true,
  );
  assert.equal(
    isReviewerNonResponseSignal(
      'This migration was not reviewed for backward compatibility, so add coverage.',
      policy.non_response_patterns,
    ),
    false,
  );
  assert.equal(
    isReviewerNonResponseSignal(
      '### Review skipped: excluded by label configuration',
      policy.non_response_patterns,
    ),
    true,
  );
  assert.equal(
    isReviewerNonResponseSignal(
      'Review was not performed due to repository settings.',
      policy.non_response_patterns,
    ),
    true,
  );
  assert.equal(
    isReviewerCapacitySignal('Review rate limited', policy.capacity_patterns),
    true,
  );
  assert.equal(
    isReviewerCapacitySignal(
      'Found a quota accounting regression; add coverage before merge.',
      policy.capacity_patterns,
    ),
    false,
  );
});

test('a sync selector ignores dev-tool deliveries instead of reporting a missing sync target', () => {
  const generated = [
    pr(1, 'deps/sync-dev-versions-wave', '2026-08-11T13:00:00Z'),
    pr(2, 'sync/workflows-delivery', '2026-08-11T13:01:00Z'),
  ];
  assert.deepEqual(
    generatedPrsForSyncSelector(generated, 'delivery').map((item) => item.number),
    [2],
  );
  assert.deepEqual(generatedPrsForSyncSelector(generated.slice(0, 1), 'delivery'), []);
  assert.equal(generatedPrsForSyncSelector(generated).length, 2);
});

test('the dev-tool selector cannot be hidden by a newer workflow-sync PR', () => {
  const devTool = pr(1, 'deps/sync-dev-versions-wave', '2026-08-15T00:00:00Z');
  const candidate = pr(2, 'sync/workflows-candidate', '2026-08-15T01:00:00Z');
  assert.deepEqual(generatedPrsForSyncSelector([devTool, candidate], 'dev-tool'), [devTool]);
  const selection = selectActiveSyncPr([devTool, candidate], 'dev-tool');
  assert.equal(selection.active.number, 1);
  assert.equal(selection.missingExpected, false);
});

test('stable delivery branches and strict branch-update failures are recognized', () => {
  assert.equal(isStableSyncBranchName('sync/workflows-candidate'), true);
  assert.equal(isStableSyncBranchName('sync/workflows-delivery'), true);
  assert.equal(isStableSyncBranchName('sync/workflows-deadbeef'), false);
  assert.equal(requiresStrictGateBranchUpdate({
    pr: { mergeable_state: 'behind' },
    requiredContexts: new Set(['Gate / gate']),
    willMerge: true,
  }), true);
  assert.equal(isBlockingSyncSystemFailure('pr_refresh_failed'), true);
  assert.equal(isBlockingSyncSystemFailure('head_commit_unverified'), true);
  assert.equal(isBlockingSyncSystemFailure('delivery_promotion_evidence_missing'), true);
});

test('workflow sync delivery merge requires a valid cryptographic signature', () => {
  assert.equal(commitSignatureAllowsMerge({
    isValid: true,
    state: 'VALID',
    wasSignedByGitHub: true,
  }), true);
  assert.equal(commitSignatureAllowsMerge({
    isValid: false,
    state: 'UNSIGNED',
    wasSignedByGitHub: false,
  }), false);
  assert.equal(commitSignatureAllowsMerge({
    isValid: true,
    state: 'VALID',
    wasSignedByGitHub: false,
  }), true);
});

test('only the workflow-sync lane requires a verified generated head', () => {
  assert.equal(generatedDeliveryRequiresVerifiedHead('sync/workflows-candidate'), true);
  assert.equal(generatedDeliveryRequiresVerifiedHead('sync/workflows-delivery'), true);
  assert.equal(generatedDeliveryRequiresVerifiedHead('deps/sync-dev-versions-20260811'), false);
  assert.equal(generatedDeliveryRequiresVerifiedHead('feature/manual-change'), false);
});

test('strict required checks update behind branches before a generated merge', () => {
  assert.equal(requiresStrictGateBranchUpdate({
    pr: { mergeable_state: 'behind' },
    requiredContexts: new Set(['Gate / gate']),
    willMerge: true,
  }), true);
  assert.equal(requiresStrictGateBranchUpdate({
    pr: { mergeable_state: 'clean' },
    requiredContexts: ['Gate / gate'],
    willMerge: true,
  }), false);
  assert.equal(requiresStrictGateBranchUpdate({
    pr: { mergeable_state: 'behind' },
    requiredContexts: [],
    willMerge: true,
  }), false);
  assert.equal(requiresStrictGateBranchUpdate({
    pr: { mergeable_state: 'behind' },
    requiredContexts: ['Gate / gate'],
    willMerge: false,
  }), false);
});

test('branch-update failures are blocking sync-system failures', () => {
  for (const status of [
    'branch_update_failed',
    'error',
    'merge_failed',
    'pr_refresh_failed',
    'stale_close_failed',
    'target_missing',
  ]) {
    assert.equal(isBlockingSyncSystemFailure(status), true);
  }
  assert.equal(isBlockingSyncSystemFailure('checks_failed'), false);
});

test('candidate mutation requires the evidence pass authorization', () => {
  assert.equal(candidateEvidenceAllowsMutation({
    branch: 'sync/workflows-candidate',
    evidenceOnly: false,
    authorized: false,
  }), false);
  assert.equal(candidateEvidenceAllowsMutation({
    branch: 'sync/workflows-candidate',
    evidenceOnly: true,
    authorized: false,
  }), true);
  assert.equal(candidateEvidenceAllowsMutation({
    branch: 'sync/workflows-candidate',
    evidenceOnly: false,
    authorized: true,
  }), true);
  assert.equal(candidateEvidenceAllowsMutation({
    branch: 'sync/workflows-deadbeef',
    evidenceOnly: false,
    authorized: false,
  }), true);
});

test('selectActiveSyncPr falls back to newest sync PR without a target hash', () => {
  const selection = selectActiveSyncPr([
    pr(1, 'sync/workflows-old', '2026-04-25T01:00:00Z'),
    pr(2, 'sync/workflows-new', '2026-04-25T02:00:00Z'),
  ]);

  assert.equal(selection.active.number, 2);
  assert.deepEqual(selection.stale.map((item) => item.number), [1]);
  assert.equal(selection.missingExpected, false);
});

test('isTrustedSyncPr requires the configured actor and sync branch', () => {
  const trusted = { ...pr(1, 'sync/workflows-current', '2026-04-25T01:00:00Z'), user: { login: 'stranske' } };
  assert.equal(isTrustedSyncPr(trusted, ['stranske']), true);
  assert.equal(isTrustedSyncPr({ ...trusted, user: { login: 'untrusted' } }, ['stranske']), false);
});

test('generated delivery classification gives sync and dev-tool lanes identical check and review dispositions', () => {
  const record = '<!-- sync-pr-delivery-record:v1 {"schema":"sync-pr-delivery-record/v1","durable_issue_url":"https://github.com/stranske/Workflows/issues/1836","plan_id":"plan-abc","generation":"generation-1","repository":"stranske/Ready","desired_tree_hash":"tree-abc","source_commit":"source-abc","lease_expires_at":"2026-08-02T00:00:00Z","predecessor_prs":[],"successor_prs":[]} -->';
  const sync = { ...pr(1, 'sync/workflows-current', '2026-04-25T01:00:00Z'), body: record, user: { login: 'stranske' } };
  const devTool = { ...pr(2, 'deps/sync-dev-versions-20260801', '2026-04-25T01:00:00Z'), body: record, user: { login: 'stranske' } };

  assert.equal(generatedDeliveryLane(sync.head.ref), 'sync');
  assert.equal(generatedDeliveryLane(devTool.head.ref), 'dev-tool-sync');
  assert.equal(isTrustedGeneratedDeliveryPr(devTool, ['stranske']), true);
  for (const candidate of [sync, devTool]) {
    assert.equal(classifyGeneratedPr({ pr: candidate, now: '2026-08-01T00:00:00Z' }).disposition, 'current');
    assert.equal(classifyGeneratedPr({ pr: candidate, activeReviewThreadCount: 1, now: '2026-08-01T00:00:00Z' }).disposition, 'review-blocked');
    assert.equal(classifyGeneratedPr({ pr: candidate, activeReviewThreadCount: -1, now: '2026-08-01T00:00:00Z' }).next_command, 'retry-review-thread-query');
    assert.equal(classifyGeneratedPr({ pr: candidate, checkState: { status: 'checks_failed' }, now: '2026-08-01T00:00:00Z' }).disposition, 'repo-local-failure');
    assert.equal(
      classifyGeneratedPr({
        pr: candidate,
        checkState: { status: 'checks_failed', failure_scope: 'shared-source' },
        now: '2026-08-01T00:00:00Z',
      }).disposition,
      'shared-source-failure',
    );
  }

  const sharedHealth = classifySyncPrChecks({
    checkRuns: [checkRun({ name: 'Health 40 Sweep', conclusion: 'failure' })],
    requiredContexts: ['Health 40 Sweep'],
  });
  assert.equal(sharedHealth.status, 'checks_failed');
  assert.equal(sharedHealth.failure_scope, 'shared-source');
  assert.equal(
    classifyGeneratedPr({ pr: sync, checkState: sharedHealth, now: '2026-08-01T00:00:00Z' }).disposition,
    'shared-source-failure',
  );

  const aggregateGate = classifySyncPrChecks({
    checkRuns: [checkRun({ name: 'Gate / gate', conclusion: 'failure' })],
    requiredContexts: ['Gate / gate'],
  });
  assert.equal(aggregateGate.failure_scope, 'repo-local');

  const localWorkflowCheck = classifySyncPrChecks({
    checkRuns: [checkRun({ name: 'workflow integration tests', conclusion: 'failure' })],
    requiredContexts: ['workflow integration tests'],
  });
  assert.equal(localWorkflowCheck.failure_scope, 'repo-local');

  const explicitlyShared = classifySyncPrChecks({
    checkRuns: [{ ...checkRun({ name: 'Gate / gate', conclusion: 'failure' }), shared_source: true }],
    requiredContexts: ['Gate / gate'],
  });
  assert.equal(explicitlyShared.failure_scope, 'shared-source');

  const localFail = classifySyncPrChecks({
    checkRuns: [checkRun({ name: 'unit-tests', conclusion: 'failure' })],
    requiredContexts: ['unit-tests'],
  });
  assert.equal(localFail.failure_scope, 'repo-local');
  assert.equal(
    classifyGeneratedPr({ pr: sync, checkState: localFail, now: '2026-08-01T00:00:00Z' }).disposition,
    'repo-local-failure',
  );
});

test('review-blocked sync bot threads on manifest-synced paths require upstream repair and reviewer disposition', () => {
  const record = '<!-- sync-pr-delivery-record:v1 {"schema":"sync-pr-delivery-record/v1","durable_issue_url":"https://github.com/stranske/Workflows/issues/1836","plan_id":"plan-abc","generation":"generation-1","repository":"stranske/Travel-Plan-Permission","desired_tree_hash":"tree-abc","source_commit":"source-abc","lease_expires_at":"2026-08-02T00:00:00Z","predecessor_prs":[],"successor_prs":[]} -->';
  const sync = {
    ...pr(1, 'sync/workflows-current', '2026-04-25T01:00:00Z'),
    body: record,
    user: { login: 'stranske' },
  };
  const manifestSources = parseManifestSyncedSources(`
    - source: tools/coverage_guard.py
      description: coverage guard helper
  `);
  const reviewerProfiles = JSON.parse(
    fs.readFileSync(path.join(__dirname, '../../../config/consumer_sync_review_policy.json'), 'utf8'),
  ).reviewers;
  const botThreads = [{
    id: 'thread-1',
    path: 'tools/coverage_guard.py',
    isResolved: false,
    isOutdated: false,
    comments: {
      nodes: [{
        author: { login: 'copilot-pull-request-reviewer' },
        path: 'tools/coverage_guard.py',
      }],
    },
  }];

  const routed = classifyGeneratedPr({
    pr: sync,
    activeReviewThreadCount: 1,
    reviewThreads: botThreads,
    manifestSources,
    reviewerProfiles,
    now: '2026-08-01T00:00:00Z',
  });
  assert.equal(routed.disposition, 'review-blocked');
  assert.equal(routed.blocker_owner, 'maint-71');
  assert.equal(routed.next_command, 'repair-upstream-and-request-reviewer-disposition');

  const humanThread = [{
    ...botThreads[0],
    comments: { nodes: [{ author: { login: 'stranske' }, path: 'tools/coverage_guard.py' }] },
  }];
  const closerOwned = classifyReviewBlockedDisposition({
    activeReviewThreadCount: 1,
    reviewThreads: humanThread,
    manifestSources,
    reviewerProfiles,
  });
  assert.equal(closerOwned.blocker_owner, 'closer');
  assert.equal(closerOwned.next_command, 'resolve-active-review-threads');

  const mixedThread = [{
    ...botThreads[0],
    comments: {
      nodes: [
        { author: { login: 'copilot-pull-request-reviewer' }, path: 'tools/coverage_guard.py' },
        { author: { login: 'stranske' }, path: 'tools/coverage_guard.py' },
      ],
    },
  }];
  assert.equal(classifyReviewBlockedDisposition({
    activeReviewThreadCount: 1,
    reviewThreads: mixedThread,
    manifestSources,
    reviewerProfiles,
  }).blocker_owner, 'closer');

  const deliberateBreak = classifyReviewBlockedDisposition({
    activeReviewThreadCount: 1,
    reviewThreads: botThreads,
    manifestSources,
    reviewerProfiles,
  });
  assert.notEqual(deliberateBreak.blocker_owner, 'closer');
  assert.notEqual(deliberateBreak.next_command, 'resolve-active-review-threads');
});

test('review-blocked sync thread routing derives every bot login from review policy', () => {
  const reviewerProfiles = JSON.parse(
    fs.readFileSync(path.join(__dirname, '../../../config/consumer_sync_review_policy.json'), 'utf8'),
  ).reviewers;
  const configuredLogins = reviewerProfiles.flatMap((profile) => profile.logins);
  assert.deepEqual([...syncBotReviewerLogins(reviewerProfiles)].sort(), configuredLogins.map((login) => login.toLowerCase()).sort());
  for (const login of configuredLogins) assert.equal(isSyncBotReviewer(login, reviewerProfiles), true);

  const manifestSources = new Set(['.github/workflows/maint-coverage-guard.yml']);
  const reviewThreads = [
    'chatgpt-codex-connector',
    'chatgpt-codex-connector[bot]',
    'copilot-pull-request-reviewer',
    'copilot-pull-request-reviewer[bot]',
  ].map((login, index) => ({
    id: `thread-${index}`,
    path: '.github/workflows/maint-coverage-guard.yml',
    isResolved: false,
    isOutdated: false,
    comments: { nodes: [{ author: { login }, path: '.github/workflows/maint-coverage-guard.yml' }] },
  }));
  const routed = classifyReviewBlockedDisposition({
    activeReviewThreadCount: reviewThreads.length,
    reviewThreads,
    manifestSources,
    reviewerProfiles,
  });
  assert.equal(routed.blocker_owner, 'maint-71');
  assert.equal(routed.next_command, 'repair-upstream-and-request-reviewer-disposition');

  const unconfigured = [{
    ...reviewThreads[0],
    comments: { nodes: [{ author: { login: 'unconfigured-reviewer' }, path: '.github/workflows/maint-coverage-guard.yml' }] },
  }];
  assert.equal(classifyReviewBlockedDisposition({
    activeReviewThreadCount: 1,
    reviewThreads: unconfigured,
    manifestSources,
    reviewerProfiles,
  }).blocker_owner, 'closer');

  const unavailable = classifyReviewBlockedDisposition({
    activeReviewThreadCount: 1,
    reviewThreads: reviewThreads.slice(0, 1),
    manifestSources,
    reviewerProfiles: [],
    reviewPolicyLoaded: false,
  });
  assert.equal(unavailable.blocker_owner, 'closer');
  assert.equal(unavailable.next_command, REVIEW_POLICY_UNAVAILABLE_COMMAND);

  const unavailableThreadQuery = classifyReviewBlockedDisposition({
    activeReviewThreadCount: -1,
    reviewThreads: [],
    manifestSources,
    reviewerProfiles: [],
    reviewPolicyLoaded: false,
  });
  assert.equal(unavailableThreadQuery.next_command, REVIEW_POLICY_UNAVAILABLE_COMMAND);

  const unavailableGeneratedPr = classifyGeneratedPr({
    pr: {
      ...pr(1, 'sync/workflows-current', '2026-04-25T01:00:00Z'),
      body: '<!-- sync-pr-delivery-record:v1 {"schema":"sync-pr-delivery-record/v1","durable_issue_url":"https://github.com/stranske/Workflows/issues/1836","plan_id":"plan-abc","generation":"generation-1","repository":"stranske/Travel-Plan-Permission","desired_tree_hash":"tree-abc","source_commit":"source-abc","lease_expires_at":"2026-08-02T00:00:00Z","predecessor_prs":[],"successor_prs":[]} -->',
      user: { login: 'stranske' },
    },
    activeReviewThreadCount: -1,
    reviewThreads: [],
    manifestSources,
    reviewerProfiles: [],
    reviewPolicyLoaded: false,
    now: '2026-08-01T00:00:00Z',
  });
  assert.equal(unavailableGeneratedPr.next_command, REVIEW_POLICY_UNAVAILABLE_COMMAND);

  const unavailableWithoutThreads = classifyGeneratedPr({
    pr: {
      ...pr(1, 'sync/workflows-current', '2026-04-25T01:00:00Z'),
      body: '<!-- sync-pr-delivery-record:v1 {"schema":"sync-pr-delivery-record/v1","durable_issue_url":"https://github.com/stranske/Workflows/issues/1836","plan_id":"plan-abc","generation":"generation-1","repository":"stranske/Travel-Plan-Permission","desired_tree_hash":"tree-abc","source_commit":"source-abc","lease_expires_at":"2026-08-02T00:00:00Z","predecessor_prs":[],"successor_prs":[]} -->',
      user: { login: 'stranske' },
    },
    activeReviewThreadCount: 0,
    reviewThreads: [],
    manifestSources,
    reviewerProfiles: [],
    reviewPolicyLoaded: false,
    now: '2026-08-01T00:00:00Z',
  });
  assert.equal(unavailableWithoutThreads.disposition, 'review-blocked');
  assert.equal(unavailableWithoutThreads.next_command, REVIEW_POLICY_UNAVAILABLE_COMMAND);
});

test('manifest source resolution preserves template ownership and consumer targets', () => {
  const yaml = `
workflows:
  - source: .github/workflows/agents-auto-pilot.yml
    source_tree: template
    target: .github/workflows/agents-auto-pilot.yml
`;
  const entries = parseManifestSyncedSourceEntries(yaml);
  assert.equal(isManifestSyncedPath('.github/workflows/agents-auto-pilot.yml', parseManifestSyncedSources(yaml)), true);
  assert.deepEqual(resolveManifestSyncedSource('.github/workflows/agents-auto-pilot.yml', entries), {
    source: '.github/workflows/agents-auto-pilot.yml',
    sourceTree: 'template',
    target: '.github/workflows/agents-auto-pilot.yml',
    sourcePath: 'templates/consumer-repo/.github/workflows/agents-auto-pilot.yml',
  });
});

test('manifest source resolution maps files inside root-owned and template-owned directory entries', () => {
  const yaml = `
workflows:
  - source: .github/workflows/pr-00-gate.yml
scripts:
  - source: overrides/sample-pilot
    source_tree: template
    target: .github/workflows
    is_directory: true
  - source: scripts/runner_lib/
    is_directory: true
actions:
  - source: .github/actions/
    source_tree: root
    is_directory: true
  - source: .github/actions/agent-run-base/
    source_tree: root
    is_directory: true
  - source: shared/custom-base
    source_tree: root
    target: .github/actions/custom-base
    is_directory: true
  - source: .github/actions/setup-api-client/
    is_directory: true
`;
  const entries = parseManifestSyncedSourceEntries(yaml);

  // Root-owned directory with trailing slash resolves direct and nested files.
  assert.deepEqual(resolveManifestSyncedSource('.github/actions/agent-run-base/action.yml', entries), {
    source: '.github/actions/agent-run-base/',
    sourceTree: 'root',
    target: '.github/actions/agent-run-base/',
    isDirectory: true,
    sourcePath: '.github/actions/agent-run-base/action.yml',
  });
  assert.equal(
    resolveManifestSyncedSource('.github/actions/agent-run-base/nested/run.sh', entries)?.sourcePath,
    '.github/actions/agent-run-base/nested/run.sh',
  );
  // Longest directory prefix wins over parent directory entry.
  assert.equal(
    resolveManifestSyncedSource('.github/actions/agent-run-base/action.yml', entries)?.target,
    '.github/actions/agent-run-base/',
  );
  // Directory without trailing slash but with is_directory: true and remapped target.
  assert.equal(
    resolveManifestSyncedSource('.github/actions/custom-base/action.yml', entries)?.sourcePath,
    'shared/custom-base/action.yml',
  );
  // Default root section directory (scripts/runner_lib/).
  assert.equal(
    resolveManifestSyncedSource('scripts/runner_lib/core.py', entries)?.sourcePath,
    'scripts/runner_lib/core.py',
  );
  // Template-owned directory entry.
  assert.equal(
    resolveManifestSyncedSource('.github/actions/setup-api-client/action.yml', entries)?.sourcePath,
    'templates/consumer-repo/.github/actions/setup-api-client/action.yml',
  );
  // Exact file entry wins over overlapping parent directory entry.
  assert.equal(
    resolveManifestSyncedSource('.github/workflows/pr-00-gate.yml', entries)?.sourcePath,
    'templates/consumer-repo/.github/workflows/pr-00-gate.yml',
  );
  // Boundary, directory-itself, and traversal paths must not resolve.
  assert.equal(resolveManifestSyncedSource('.github/actions/agent-run-base', entries), null);
  assert.equal(resolveManifestSyncedSource('.github/actions/agent-run-base/', entries), null);
  assert.equal(resolveManifestSyncedSource('scripts/runner_lib_extra/core.py', entries), null);
  assert.equal(resolveManifestSyncedSource('.github/actions/agent-run-base/../other/action.yml', entries), null);

  // Verify against the real checked-in sync-manifest.yml.
  const realManifest = fs.readFileSync(path.join(__dirname, '../../sync-manifest.yml'), 'utf8');
  const realEntries = parseManifestSyncedSourceEntries(realManifest);
  assert.deepEqual(resolveManifestSyncedSource('.github/actions/agent-run-base/action.yml', realEntries), {
    source: '.github/actions/agent-run-base/',
    sourceTree: 'root',
    target: '.github/actions/agent-run-base/',
    isDirectory: true,
    sourcePath: '.github/actions/agent-run-base/action.yml',
  });
  assert.equal(
    resolveManifestSyncedSource('.github/actions/agent-run-base-extra/action.yml', realEntries),
    null,
  );
});

test('selectActiveSyncPr honors target hash instead of newest PR', () => {
  const selection = selectActiveSyncPr(
    [
      pr(1, 'sync/workflows-5108b94a2435', '2026-04-25T01:00:00Z'),
      pr(2, 'sync/workflows-later', '2026-04-25T02:00:00Z'),
    ],
    '5108b94a2435',
  );

  assert.equal(selection.active.number, 1);
  assert.equal(selection.expectedBranch, 'sync/workflows-5108b94a2435');
  assert.deepEqual(selection.stale.map((item) => item.number), [2]);
});

test('selectActiveSyncPr can target the stable canary candidate branch', () => {
  const selection = selectActiveSyncPr(
    [
      pr(1, 'sync/workflows-candidate', '2026-04-25T01:00:00Z'),
      pr(2, 'sync/workflows-old-wave', '2026-04-25T02:00:00Z'),
    ],
    'candidate',
  );

  assert.equal(selection.active.number, 1);
  assert.equal(selection.expectedBranch, 'sync/workflows-candidate');
  assert.deepEqual(selection.stale.map((item) => item.number), [2]);
});

test('selectActiveSyncPr never marks another generated-delivery lane stale', () => {
  const selection = selectActiveSyncPr(
    [
      pr(1, 'sync/workflows-candidate', '2026-04-25T01:00:00Z'),
      pr(2, 'sync/workflows-old-wave', '2026-04-25T02:00:00Z'),
      pr(3, 'deps/sync-dev-versions-wave', '2026-04-25T03:00:00Z'),
    ],
    'candidate',
  );

  assert.equal(selection.active.number, 1);
  assert.deepEqual(selection.stale.map((item) => item.number), [2]);
});

test('selectActiveSyncPr reports missing target without marking stale PRs', () => {
  const selection = selectActiveSyncPr(
    [pr(1, 'sync/workflows-other', '2026-04-25T01:00:00Z')],
    '5108b94a2435',
  );

  assert.equal(selection.active, null);
  assert.deepEqual(selection.stale, []);
  assert.equal(selection.missingExpected, true);
});

test('selectMergeEligibleSyncPr refuses legacy delivery attempts', () => {
  const legacy = pr(1, 'sync/workflows-current', '2026-04-25T01:00:00Z');
  assert.equal(selectMergeEligibleSyncPr([legacy]).eligibility.reason, 'missing_delivery_record');
});

test('selectMergeEligibleSyncPr rejects a PR whose head no longer matches its lease', () => {
  const leased = {
    ...pr(1, 'sync/workflows-current', '2026-04-25T01:00:00Z'),
    body: '<!-- sync-pr-delivery-record:v1 {"schema":"sync-pr-delivery-record/v1","durable_issue_url":"https://github.com/stranske/Workflows/issues/1836","plan_id":"plan-abc","generation":"template-abc","repository":"stranske/Ready","desired_tree_hash":"tree-abc","source_commit":"source-abc","lease_expires_at":"2026-08-02T00:00:00Z","predecessor_prs":[],"successor_prs":[]} -->',
  };
  assert.equal(selectMergeEligibleSyncPr([leased], {
    now: '2026-08-01T22:00:00Z',
    repository: 'stranske/Ready',
    desiredTreeHash: 'tree-other',
  }).eligibility.reason, 'desired_tree_mismatch');
});

test('buildMergeReport provides machine-readable summary counts', () => {
  const report = buildMergeReport({
    generatedAt: '2026-04-25T06:00:00Z',
    syncHash: 'sync/workflows-5108b94a2435',
    registeredRepos: ['stranske/Ready'],
    targetRepos: ['stranske/Ready'],
    autoMerge: false,
    dryRun: true,
    results: [
      { repo: 'stranske/Ready', status: 'stale_closed' },
      { repo: 'stranske/Ready', status: 'dry_run_merge' },
    ],
  });

  assert.equal(report.schema, 'workflows-sync-pr-merge/v1');
  assert.equal(report.inputs.expected_branch, 'sync/workflows-5108b94a2435');
  assert.deepEqual(report.summary, {
    no_prs: 0,
    target_missing: 0,
    stale_closed: 1,
    stale_close_failed: 0,
    branch_deleted: 0,
    branch_delete_failed: 0,
    checks_failed: 0,
    checks_pending: 0,
    candidate_evidence_required: 0,
    review_window_pending: 0,
    review_window_started: 0,
    reviewer_settlement_pending: 0,
    delivery_review_not_started: 0,
    delivery_sealed_checks_pending: 0,
    gate_label_fallback: 0,
    delivery_promotion_evidence_missing: 0,
    sealed_head_mismatch: 0,
    stable_base_refresh_required: 0,
    dev_tool_base_refresh_required: 0,
    head_changed: 0,
    head_commit_unverified: 0,
    review_blocked: 0,
    merge_blocked_repository_policy: 0,
    ready: 0,
    dry_run_merge: 1,
    dry_run_review_start: 0,
    dry_run_unrequested_seal: 0,
    dry_run_seal: 0,
    merge_blocked_runtime_ac: 0,
    merged: 0,
    merge_failed: 0,
    delivery_contract_blocked: 0,
    delivery_handoff_repin: 0,
    delivery_plan_handoff: 0,
    evidence_recovered: 0,
    error: 0,
  });
  assert.deepEqual(report.handoff_records, []);
});

test('buildDeliveryHandoff preserves the restart fields for a generated PR', () => {
  assert.deepEqual(buildDeliveryHandoff({
    owner: 'stranske', repo: 'Ready', pr: 11, branch: 'deps/sync-dev-versions-20260801',
    head_sha: 'abc', delivery_generation: 'g2', delivery_disposition: 'review-blocked',
    blocker_owner: 'closer', next_command: 'resolve-active-review-threads',
    status: 'review_blocked', active_review_thread_count: 2,
  }, '2026-08-15T12:00:00Z'), {
    schema: 'workflows-generated-delivery-handoff/v1', repository: 'stranske/Ready', pr: 11,
    branch: 'deps/sync-dev-versions-20260801', head_sha: 'abc', delivery_generation: 'g2',
    lane: 'dev-tool-sync', disposition: 'review-blocked', blocker_owner: 'closer',
    next_command: 'resolve-active-review-threads',
    check_state: 'ready', review_state: 'blocked',
    plan_id: '', plan_scope: '', scope_base_sha: '', source_commit: '',
    canary_baseline_evidence_json: '',
    campaign_no_change_evidence_json: '',
    continuation: {
      class: 'actionable', lane: 'dev-tool', reason: 'review_blocked', resume_after: '',
      key: '0e3dff884c95411fadee',
    },
    observed_at: '2026-08-15T12:00:00Z',
  });
});

test('stale close emits a terminal exact-head handoff, but dry-run close does not', () => {
  const closed = {
    owner: 'stranske', repo: 'Ready', pr: 11, branch: 'deps/sync-dev-versions-old',
    head_sha: 'old-head', delivery_generation: 'old-generation',
    plan_id: 'old-plan', source_commit: 'old-source', status: 'stale_closed',
  };
  const handoff = buildDeliveryHandoff(closed, '2026-09-25T00:00:00Z');
  assert.equal(handoff.disposition, 'closed');
  assert.equal(handoff.continuation.class, 'terminal');
  assert.equal(handoff.head_sha, 'old-head');
  assert.equal(handoff.delivery_generation, 'old-generation');
  assert.equal(handoff.plan_id, 'old-plan');
  assert.equal(buildDeliveryHandoff({ ...closed, dry_run: true }), null);
});

test('terminal stale-close handoff requires the close response to match the selected head', () => {
  const selected = { head: { sha: 'selected-head', ref: 'deps/sync-dev-versions-old' } };
  const matching = { data: { state: 'closed', head: { ...selected.head } } };
  assert.equal(confirmedClosedPrIdentity(matching, selected), true);
  for (const response of [
    { data: { ...matching.data, state: 'open' } },
    { data: { ...matching.data, head: { ...selected.head, sha: 'pushed-head' } } },
    { data: { ...matching.data, head: { ...selected.head, ref: 'other-branch' } } },
    { data: { state: 'closed' } },
  ]) {
    assert.equal(confirmedClosedPrIdentity(response, selected), false);
  }
  // The producer strips identity on a mismatched close response, so the
  // contract must not turn its stale_closed status into terminal evidence.
  assert.equal(buildDeliveryHandoff({
    owner: 'stranske', repo: 'Ready', pr: 11, branch: selected.head.ref,
    head_sha: '', delivery_generation: '', status: 'stale_closed',
  }), null);
});

test('buildDeliveryHandoff serializes review-window and delivery context bindings', () => {
  const immutable = {
    plan_id: `sha256:${'a'.repeat(64)}`,
    plan_scope: 'source-delta',
    scope_base_sha: 'b'.repeat(40),
    source_commit: 'c'.repeat(40),
  };
  const reviewWindow = buildDeliveryHandoff({
    owner: 'stranske', repo: 'Travel-Plan-Permission', pr: 1464,
    branch: 'sync/workflows-candidate', head_sha: 'd'.repeat(40),
    delivery_generation: 'candidate-generation', ...immutable,
    canary_baseline_evidence_json: '{"results":[]}',
    campaign_no_change_evidence_json: '{"results":[]}',
    continuation_lane: 'campaign', delivery_disposition: 'awaiting-review-window',
    blocker_owner: 'maint-71', next_command: 'rerun-after:2026-08-15T12:07:00Z',
    status: 'review_window_pending', review_window_eligible_at: '2026-08-15T12:07:00Z',
  }, '2026-08-15T12:00:00Z');
  assert.deepEqual(
    {
      plan_id: reviewWindow.plan_id,
      plan_scope: reviewWindow.plan_scope,
      scope_base_sha: reviewWindow.scope_base_sha,
      source_commit: reviewWindow.source_commit,
      delivery_generation: reviewWindow.delivery_generation,
      lane: reviewWindow.continuation.lane,
      canary_baseline_evidence_json: reviewWindow.canary_baseline_evidence_json,
      campaign_no_change_evidence_json: reviewWindow.campaign_no_change_evidence_json,
    },
    { ...immutable, delivery_generation: 'candidate-generation', lane: 'campaign',
      canary_baseline_evidence_json: '{"results":[]}', campaign_no_change_evidence_json: '{"results":[]}' },
  );

  const delivery = buildDeliveryHandoff({
    owner: 'stranske', repo: 'Travel-Plan-Permission', pr: 1464,
    branch: 'sync/workflows-candidate', head_sha: 'e'.repeat(40),
    delivery_generation: 'record-generation', ...immutable,
    delivery_disposition: 'awaiting-review-window', blocker_owner: 'maint-71',
    next_command: 'rerun-after:2026-08-15T12:07:00Z', status: 'review_window_pending',
    review_window_eligible_at: '2026-08-15T12:07:00Z',
  }, '2026-08-15T12:00:00Z');
  assert.deepEqual(
    [delivery.plan_id, delivery.plan_scope, delivery.scope_base_sha,
      delivery.source_commit, delivery.delivery_generation, delivery.continuation.lane],
    [immutable.plan_id, immutable.plan_scope, immutable.scope_base_sha,
      immutable.source_commit, 'record-generation', 'candidate'],
  );
});

test('maint71 execution emits a fully bound review-window handoff', async () => {
  const originalCwd = process.cwd();
  const envKeys = [
    'REGISTERED_REPOS_INPUT', 'CLEANUP_BRANCHES_INPUT', 'DRY_RUN_INPUT',
    'AUTO_MERGE_INPUT', 'ACTIVE_SYNC_HASH_INPUT', 'EXPECTED_PLAN_ID_INPUT',
    'EXPECTED_PLAN_SCOPE_INPUT', 'EXPECTED_SCOPE_BASE_SHA_INPUT',
    'EXPECTED_SOURCE_COMMIT_INPUT', 'OWNER_PR_PAT',
    'CONSUMER_SYNC_CANARIES_PATH', 'TRUSTED_SYNC_ACTORS',
    'SYNC_PR_MERGE_REPORT_JSON',
  ];
  const originalEnv = Object.fromEntries(envKeys.map((key) => [key, process.env[key]]));
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-review-window-'));
  const reportPath = path.join(tempDir, 'artifacts', 'merge-report.json');
  const canaryConfigPath = path.join(tempDir, 'consumer-sync-canaries.json');
  const repository = 'stranske/Travel-Plan-Permission';
  const planId = `sha256:${'a'.repeat(64)}`;
  const scopeBaseSha = 'b'.repeat(40);
  const sourceCommit = 'c'.repeat(40);
  const headSha = 'd'.repeat(40);
  const observedAt = new Date().toISOString();
  fs.writeFileSync(canaryConfigPath, JSON.stringify({ canaries: [{ repo: repository }] }));
  const metadata = {
    schema: 'workflows-consumer-sync-pr/v1', consumer_repo: repository,
    plan_id: planId, plan_scope: 'source-delta', scope_base_sha: scopeBaseSha,
    source_commit: sourceCommit, source_sha: sourceCommit,
    template_hash: 'candidate-generation', sync_phase: 'canary',
  };
  const record = {
    schema: 'sync-pr-delivery-record/v1',
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    plan_id: planId, generation: 'record-generation', repository,
    desired_tree_hash: 'tree-abc', source_commit: sourceCommit,
    head_observed_sha: headSha, head_observed_at: observedAt,
    lease_expires_at: '2099-08-14T00:00:00Z', predecessor_prs: [], successor_prs: [],
  };
  const candidate = {
    number: 1464, title: 'chore: sync workflow templates',
    body: `<!-- workflows-consumer-sync:v1 ${JSON.stringify(metadata)} -->\n` +
      `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->`,
    created_at: observedAt, updated_at: observedAt, state: 'open',
    base: { ref: 'main' }, head: { ref: 'sync/workflows-candidate', sha: headSha },
    user: { login: 'stranske' },
  };
  const github = {
    paginate: async (_method, params) => params.state === 'open' ? [candidate] : [],
    rest: {
      pulls: { list: async () => ({ data: [candidate] }), get: async () => ({ data: candidate }) },
      git: { getCommit: async () => ({ data: { message: '' } }) },
      repos: { createDispatchEvent: async () => ({}) },
    },
  };
  const failures = [];
  const core = {
    notice: () => {}, warning: () => {}, setFailed: (message) => failures.push(message),
    summary: { addRaw: () => ({ write: async () => {} }) },
  };

  try {
    process.chdir(tempDir);
    process.env.REGISTERED_REPOS_INPUT = repository;
    process.env.CLEANUP_BRANCHES_INPUT = 'false';
    process.env.DRY_RUN_INPUT = 'true';
    process.env.AUTO_MERGE_INPUT = 'false';
    process.env.ACTIVE_SYNC_HASH_INPUT = 'candidate';
    process.env.EXPECTED_PLAN_ID_INPUT = planId;
    process.env.EXPECTED_PLAN_SCOPE_INPUT = 'source-delta';
    process.env.EXPECTED_SCOPE_BASE_SHA_INPUT = scopeBaseSha;
    process.env.EXPECTED_SOURCE_COMMIT_INPUT = sourceCommit;
    process.env.OWNER_PR_PAT = 'test-owner-token';
    process.env.CONSUMER_SYNC_CANARIES_PATH = canaryConfigPath;
    process.env.TRUSTED_SYNC_ACTORS = 'stranske';
    process.env.SYNC_PR_MERGE_REPORT_JSON = reportPath;

    await run({
      github, core,
      context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
        runId: 71, runNumber: 71, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit },
    });

    const report = JSON.parse(fs.readFileSync(reportPath, 'utf8'));
    assert.equal(report.results[0].status, 'review_window_pending');
    assert.deepEqual(
      report.handoff_records.map((handoff) => ({
        plan_id: handoff.plan_id, plan_scope: handoff.plan_scope,
        scope_base_sha: handoff.scope_base_sha, source_commit: handoff.source_commit,
        delivery_generation: handoff.delivery_generation, lane: handoff.continuation.lane,
      })),
      [{ plan_id: planId, plan_scope: 'source-delta', scope_base_sha: scopeBaseSha,
        source_commit: sourceCommit, delivery_generation: 'record-generation', lane: 'candidate' }],
    );
    assert.deepEqual(failures, []);
  } finally {
    process.chdir(originalCwd);
    for (const [key, value] of Object.entries(originalEnv)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    fs.rmSync(tempDir, { recursive: true, force: true });
  }
});

test('maint71 execution preserves delivery-record precedence in the normal delivery context', async () => {
  const originalCwd = process.cwd();
  const envKeys = [
    'REGISTERED_REPOS_INPUT', 'CLEANUP_BRANCHES_INPUT', 'DRY_RUN_INPUT',
    'AUTO_MERGE_INPUT', 'ACTIVE_SYNC_HASH_INPUT', 'EXPECTED_PLAN_ID_INPUT',
    'EXPECTED_PLAN_SCOPE_INPUT', 'EXPECTED_SCOPE_BASE_SHA_INPUT',
    'EXPECTED_SOURCE_COMMIT_INPUT', 'OWNER_PR_PAT',
    'CONSUMER_SYNC_CANARIES_PATH', 'TRUSTED_SYNC_ACTORS',
    'SYNC_PR_MERGE_REPORT_JSON',
  ];
  const originalEnv = Object.fromEntries(envKeys.map((key) => [key, process.env[key]]));
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-delivery-context-'));
  const reportPath = path.join(tempDir, 'artifacts', 'merge-report.json');
  const canaryConfigPath = path.join(tempDir, 'consumer-sync-canaries.json');
  const repository = 'stranske/Travel-Plan-Permission';
  const planId = `sha256:${'a'.repeat(64)}`;
  const scopeBaseSha = 'b'.repeat(40);
  const sourceCommit = 'c'.repeat(40);
  const headSha = 'd'.repeat(40);
  fs.writeFileSync(canaryConfigPath, JSON.stringify({ canaries: [{ repo: repository }] }));
  const metadata = {
    schema: 'workflows-consumer-sync-pr/v1', consumer_repo: repository,
    plan_id: planId, plan_scope: 'source-delta', scope_base_sha: scopeBaseSha,
    source_commit: sourceCommit, source_sha: sourceCommit,
    // A distinct metadata fallback proves the delivery record wins.
    template_hash: 'metadata-fallback-generation', sync_phase: 'canary',
  };
  const record = {
    schema: 'sync-pr-delivery-record/v1',
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    plan_id: planId, generation: 'delivery-record-generation', repository,
    desired_tree_hash: 'tree-abc', source_commit: sourceCommit,
    head_observed_sha: headSha, head_observed_at: '2020-08-14T00:00:00Z',
    lease_expires_at: '2099-08-14T00:00:00Z', predecessor_prs: [], successor_prs: [],
  };
  const candidate = {
    number: 1464, title: 'chore: sync workflow templates',
    body: `<!-- workflows-consumer-sync:v1 ${JSON.stringify(metadata)} -->\n` +
      `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->`,
    created_at: '2020-08-14T00:00:00Z', updated_at: '2020-08-14T00:00:00Z', state: 'open',
    base: { ref: 'main' }, head: { ref: 'sync/workflows-candidate', sha: headSha },
    user: { login: 'stranske' },
  };
  const github = {
    paginate: async (_method, params) => {
      if (params.state === 'open') return [candidate];
      if (params.ref === headSha) {
        return [{ name: 'Gate / gate', status: 'completed', conclusion: 'success' }];
      }
      return [];
    },
    graphql: async () => ({
      repository: { pullRequest: { reviewThreads: { pageInfo: { hasNextPage: false }, nodes: [] } } },
    }),
    rest: {
      pulls: { list: async () => ({ data: [candidate] }), get: async () => ({ data: candidate }) },
      checks: { listForRef: () => {} },
      git: { getCommit: async () => ({ data: { tree: { sha: 'tree-abc' } } }) },
      repos: {
        getContent: consumerDeclarationAbsent,
        getBranchProtection: async () => ({
          data: { required_status_checks: { contexts: ['Gate / gate'], checks: [] } },
        }),
        getCombinedStatusForRef: async () => ({ data: { statuses: [] } }),
        createDispatchEvent: async () => ({}),
      },
    },
  };
  const failures = [];
  const core = {
    notice: () => {}, warning: () => {}, setFailed: (message) => failures.push(message),
    summary: { addRaw: () => ({ write: async () => {} }) },
  };

  try {
    process.chdir(tempDir);
    process.env.REGISTERED_REPOS_INPUT = repository;
    process.env.CLEANUP_BRANCHES_INPUT = 'false';
    process.env.DRY_RUN_INPUT = 'true';
    process.env.AUTO_MERGE_INPUT = 'false';
    process.env.ACTIVE_SYNC_HASH_INPUT = 'candidate';
    process.env.EXPECTED_PLAN_ID_INPUT = planId;
    process.env.EXPECTED_PLAN_SCOPE_INPUT = 'source-delta';
    process.env.EXPECTED_SCOPE_BASE_SHA_INPUT = scopeBaseSha;
    process.env.EXPECTED_SOURCE_COMMIT_INPUT = sourceCommit;
    process.env.OWNER_PR_PAT = 'test-owner-token';
    process.env.CONSUMER_SYNC_CANARIES_PATH = canaryConfigPath;
    process.env.TRUSTED_SYNC_ACTORS = 'stranske';
    process.env.SYNC_PR_MERGE_REPORT_JSON = reportPath;

    await run({
      github, core,
      context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
        runId: 72, runNumber: 72, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit },
    });

    const report = JSON.parse(fs.readFileSync(reportPath, 'utf8'));
    assert.equal(report.results[0].status, 'delivery_contract_blocked');
    assert.deepEqual(
      report.handoff_records.map((handoff) => ({
        plan_id: handoff.plan_id, plan_scope: handoff.plan_scope,
        scope_base_sha: handoff.scope_base_sha, source_commit: handoff.source_commit,
        delivery_generation: handoff.delivery_generation, lane: handoff.continuation.lane,
      })),
      [{ plan_id: planId, plan_scope: 'source-delta', scope_base_sha: scopeBaseSha,
        source_commit: sourceCommit, delivery_generation: 'delivery-record-generation', lane: 'candidate' }],
    );
    assert.deepEqual(failures, []);
  } finally {
    process.chdir(originalCwd);
    for (const [key, value] of Object.entries(originalEnv)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    fs.rmSync(tempDir, { recursive: true, force: true });
  }
});

test('maint71 fails closed before emitting a handoff for a new candidate without a delivery record', async () => {
  const originalCwd = process.cwd();
  const envKeys = [
    'REGISTERED_REPOS_INPUT', 'CLEANUP_BRANCHES_INPUT', 'DRY_RUN_INPUT',
    'AUTO_MERGE_INPUT', 'ACTIVE_SYNC_HASH_INPUT', 'EXPECTED_PLAN_ID_INPUT',
    'EXPECTED_PLAN_SCOPE_INPUT', 'EXPECTED_SCOPE_BASE_SHA_INPUT',
    'EXPECTED_SOURCE_COMMIT_INPUT', 'OWNER_PR_PAT',
    'CONSUMER_SYNC_CANARIES_PATH', 'TRUSTED_SYNC_ACTORS',
    'SYNC_PR_MERGE_REPORT_JSON',
  ];
  const originalEnv = Object.fromEntries(envKeys.map((key) => [key, process.env[key]]));
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-missing-record-'));
  const reportPath = path.join(tempDir, 'artifacts', 'merge-report.json');
  const canaryConfigPath = path.join(tempDir, 'consumer-sync-canaries.json');
  const repository = 'stranske/Travel-Plan-Permission';
  const planId = `sha256:${'a'.repeat(64)}`;
  const scopeBaseSha = 'b'.repeat(40);
  const sourceCommit = 'c'.repeat(40);
  fs.writeFileSync(canaryConfigPath, JSON.stringify({ canaries: [{ repo: repository }] }));
  const candidate = {
    number: 1465, title: 'chore: sync workflow templates',
    body: `<!-- workflows-consumer-sync:v1 ${JSON.stringify({
      schema: 'workflows-consumer-sync-pr/v1', consumer_repo: repository,
      plan_id: planId, plan_scope: 'source-delta', scope_base_sha: scopeBaseSha,
      source_commit: sourceCommit, source_sha: sourceCommit,
      template_hash: 'metadata-generation', sync_phase: 'canary',
    })} -->`,
    created_at: '2020-08-14T00:00:00Z', updated_at: '2020-08-14T00:00:00Z', state: 'open',
    base: { ref: 'main' }, head: { ref: 'sync/workflows-candidate', sha: 'd'.repeat(40) },
    user: { login: 'stranske' },
  };
  const github = {
    paginate: async (_method, params) => params.state === 'open' ? [candidate] : [],
    rest: {
      pulls: { list: async () => ({ data: [candidate] }) },
      git: { getCommit: async () => ({ data: { tree: { sha: 'tree-abc' } } }) },
    },
  };
  const failures = [];
  const core = {
    notice: () => {}, warning: () => {}, setFailed: (message) => failures.push(message),
    summary: { addRaw: () => ({ write: async () => {} }) },
  };

  try {
    process.chdir(tempDir);
    process.env.REGISTERED_REPOS_INPUT = repository;
    process.env.CLEANUP_BRANCHES_INPUT = 'false';
    process.env.DRY_RUN_INPUT = 'true';
    process.env.AUTO_MERGE_INPUT = 'false';
    process.env.ACTIVE_SYNC_HASH_INPUT = 'candidate';
    process.env.EXPECTED_PLAN_ID_INPUT = planId;
    process.env.EXPECTED_PLAN_SCOPE_INPUT = 'source-delta';
    process.env.EXPECTED_SCOPE_BASE_SHA_INPUT = scopeBaseSha;
    process.env.EXPECTED_SOURCE_COMMIT_INPUT = sourceCommit;
    process.env.OWNER_PR_PAT = 'test-owner-token';
    process.env.CONSUMER_SYNC_CANARIES_PATH = canaryConfigPath;
    process.env.TRUSTED_SYNC_ACTORS = 'stranske';
    process.env.SYNC_PR_MERGE_REPORT_JSON = reportPath;

    await run({
      github, core,
      context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
        runId: 73, runNumber: 73, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit },
    });

    const report = JSON.parse(fs.readFileSync(reportPath, 'utf8'));
    assert.equal(report.results[0].status, 'delivery_contract_blocked');
    assert.equal(report.results[0].delivery_reason, 'missing_delivery_record');
    assert.deepEqual(report.handoff_records, []);
    assert.deepEqual(failures, []);
  } finally {
    process.chdir(originalCwd);
    for (const [key, value] of Object.entries(originalEnv)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    fs.rmSync(tempDir, { recursive: true, force: true });
  }
});

test('buildDeliveryHandoff rewrites terminal merge outcomes', () => {
  assert.deepEqual(buildDeliveryHandoff({
    owner: 'stranske', repo: 'Ready', pr: 11, branch: 'sync/workflows-abc',
    head_sha: 'abc', delivery_generation: 'g2', delivery_disposition: 'current',
    blocker_owner: 'maint-71', next_command: 'merge-current-delivery',
    status: 'merged',
  }, '2026-08-15T12:00:00Z'), {
    schema: 'workflows-generated-delivery-handoff/v1', repository: 'stranske/Ready', pr: 11,
    branch: 'sync/workflows-abc', head_sha: 'abc', delivery_generation: 'g2',
    lane: 'sync', disposition: 'merged', blocker_owner: 'none', next_command: 'none',
    check_state: 'ready', review_state: 'clear',
    plan_id: '', plan_scope: '', scope_base_sha: '', source_commit: '',
    canary_baseline_evidence_json: '',
    campaign_no_change_evidence_json: '',
    continuation: {
      class: 'terminal', lane: '', reason: 'merged', resume_after: '',
      key: '24402df1f7991fa96e63',
    },
    observed_at: '2026-08-15T12:00:00Z',
  });
  assert.equal(buildDeliveryHandoff({
    owner: 'stranske', repo: 'Ready', pr: 11, branch: 'sync/workflows-abc',
    head_sha: 'abc', delivery_generation: 'g2', status: 'branch_deleted',
  }), null);
});

test('buildDeliveryHandoff rejects results that lack required restart fields', () => {
  assert.equal(buildDeliveryHandoff({ owner: 'stranske', repo: 'Ready', pr: 11, branch: 'sync/workflows-current' }), null);
});

test('collectDeletableSyncBranches keeps open PR branches and non-sync branches', () => {
  const branches = [
    { name: 'sync/workflows-old' },
    { name: 'sync/workflows-open' },
    { name: 'deps/sync-dev-versions-123' },
    { name: 'feature/manual-work' },
  ];
  const openPullRequests = [pr(10, 'sync/workflows-open', '2026-05-01T00:00:00Z')];
  const closedPullRequests = [
    pr(9, 'sync/workflows-old', '2026-04-30T00:00:00Z'),
    pr(8, 'feature/manual-work', '2026-04-29T00:00:00Z'),
  ];

  assert.deepEqual(
    collectDeletableSyncBranches({ branches, openPullRequests, closedPullRequests }),
    ['sync/workflows-old'],
  );
});

test('classifySyncPrChecks ignores non-required failing checks when required contexts pass', () => {
  const result = classifySyncPrChecks({
    requiredContexts: ['Gate / gate'],
    fallbackDenylist: ['Detect keepalive'],
    checkRuns: [
      checkRun({ name: 'Gate / gate', conclusion: 'success' }),
      checkRun({ name: 'Resolve Context', conclusion: 'failure' }),
    ],
  });

  assert.equal(result.status, 'ready');
  assert.deepEqual(result.failed, []);
  assert.deepEqual(result.pending, []);
});

test('classifySyncPrChecks fails when a required check fails', () => {
  const result = classifySyncPrChecks({
    requiredContexts: new Set(['Gate / gate']),
    checkRuns: [
      checkRun({ name: 'Gate / gate', conclusion: 'failure' }),
      checkRun({ name: 'Resolve Context', conclusion: 'failure' }),
    ],
  });

  assert.equal(result.status, 'checks_failed');
  assert.deepEqual(result.failed.map((check) => check.name), ['Gate / gate']);
  assert.deepEqual(result.pending, []);
});

test('classifySyncPrChecks uses the latest check run per name', () => {
  const result = classifySyncPrChecks({
    requiredContexts: ['Gate / gate'],
    checkRuns: [
      checkRun({
        name: 'Gate / gate',
        conclusion: 'failure',
        started_at: '2026-04-25T01:00:00Z',
      }),
      checkRun({
        name: 'Gate / gate',
        conclusion: 'success',
        started_at: '2026-04-25T02:00:00Z',
      }),
    ],
  });

  assert.equal(result.status, 'ready');
  assert.deepEqual(result.failed, []);
});

test('classifySyncPrChecks reports pending when a required check is in progress', () => {
  const result = classifySyncPrChecks({
    requiredContexts: ['Gate / gate'],
    checkRuns: [
      checkRun({
        name: 'Gate / gate',
        status: 'in_progress',
        conclusion: null,
      }),
      checkRun({ name: 'Resolve Context', conclusion: 'failure' }),
    ],
  });

  assert.equal(result.status, 'checks_pending');
  assert.deepEqual(result.failed, []);
  assert.deepEqual(result.pending.map((check) => check.name), ['Gate / gate']);
});

test('classifySyncPrChecks falls back to denylist when required contexts are empty', () => {
  const fallbackDenylist = ['Detect keepalive'];
  const denylistedOnly = classifySyncPrChecks({
    requiredContexts: [],
    fallbackDenylist,
    checkRuns: [
      checkRun({ name: 'Gate / gate', conclusion: 'success' }),
      checkRun({ name: 'Detect keepalive activation', conclusion: 'failure' }),
    ],
  });

  assert.equal(denylistedOnly.status, 'ready');

  const nonDenylistedFailure = classifySyncPrChecks({
    requiredContexts: [],
    fallbackDenylist,
    checkRuns: [
      checkRun({ name: 'Gate / gate', conclusion: 'success' }),
      checkRun({ name: 'Record autofix metrics', conclusion: 'failure' }),
    ],
  });

  assert.equal(nonDenylistedFailure.status, 'checks_failed');
  assert.deepEqual(nonDenylistedFailure.failed.map((check) => check.name), [
    'Record autofix metrics',
  ]);
});

test('requiredContextsFromRulesets selects active rules for the target branch', () => {
  const rulesets = [
    {
      enforcement: 'active',
      conditions: { ref_name: { include: ['~DEFAULT_BRANCH'], exclude: [] } },
      rules: [{
        type: 'required_status_checks',
        parameters: { required_status_checks: [{ context: 'Gate / gate' }] },
      }],
    },
    {
      enforcement: 'active',
      conditions: { ref_name: { include: ['refs/heads/release/*'], exclude: [] } },
      rules: [{
        type: 'required_status_checks',
        parameters: { required_status_checks: [{ context: 'release gate' }] },
      }],
    },
    {
      enforcement: 'evaluate',
      conditions: { ref_name: { include: ['~ALL'], exclude: [] } },
      rules: [{
        type: 'required_status_checks',
        parameters: { required_status_checks: [{ context: 'advisory' }] },
      }],
    },
  ];

  assert.equal(rulesetRefPatternMatches('refs/heads/release/*', 'main'), false);
  assert.deepEqual([...requiredContextsFromRulesets(rulesets, 'main')], ['Gate / gate']);
  assert.deepEqual([...requiredContextsFromRulesets([], 'main')], []);
});

test('runtime-AC sync PRs are blocked while ordinary sync PRs still merge', async () => {
  const syncPrs = [
    {
      owner: 'stranske',
      repo: 'Ready',
      pr: pr(201, 'sync/workflows-plain', '2026-04-25T01:00:00Z'),
      labels: [{ name: 'consumer-sync' }],
    },
    {
      owner: 'stranske',
      repo: 'Counter_Risk',
      pr: pr(202, 'sync/workflows-runtime-ac', '2026-04-25T01:05:00Z'),
      labels: [{ name: 'consumer-sync' }, { name: 'acceptance-criteria' }],
    },
  ];
  const passingChecks = [checkRun({ name: 'Gate / gate', conclusion: 'success' })];
  const mergeCalls = [];
  const results = [];

  for (const fixture of syncPrs) {
    const classification = classifySyncPrChecks({
      requiredContexts: ['Gate / gate'],
      checkRuns: passingChecks,
    });
    assert.equal(classification.status, 'ready');

    try {
      await assertRuntimeAcMergeAllowed({
        owner: fixture.owner,
        repo: fixture.repo,
        prNumber: fixture.pr.number,
        labels: fixture.labels,
        source: 'maint-71-merge-sync-prs',
      });
    } catch (error) {
      results.push({
        owner: fixture.owner,
        repo: fixture.repo,
        pr: fixture.pr.number,
        branch: fixture.pr.head.ref,
        status: 'merge_blocked_runtime_ac',
        error: error.message,
      });
      continue;
    }

    mergeCalls.push({
      owner: fixture.owner,
      repo: fixture.repo,
      pull_number: fixture.pr.number,
    });
    results.push({
      owner: fixture.owner,
      repo: fixture.repo,
      pr: fixture.pr.number,
      branch: fixture.pr.head.ref,
      status: 'merged',
    });
  }

  assert.deepEqual(mergeCalls, [
    {
      owner: 'stranske',
      repo: 'Ready',
      pull_number: 201,
    },
  ]);
  assert.equal(results.find((result) => result.pr === 201).status, 'merged');
  assert.equal(results.find((result) => result.pr === 202).status, 'merge_blocked_runtime_ac');
  assert.match(
    results.find((result) => result.pr === 202).error,
    /require local Orchestrator runtime acceptance checks/,
  );

  const report = buildMergeReport({
    results,
    registeredRepos: ['stranske/Ready', 'stranske/Counter_Risk'],
    targetRepos: ['stranske/Ready', 'stranske/Counter_Risk'],
    autoMerge: true,
    dryRun: false,
    generatedAt: '2026-04-25T06:00:00Z',
  });
  const markdown = buildMarkdownSummary(report);

  assert.equal(report.summary.merged, 1);
  assert.equal(report.summary.merge_blocked_runtime_ac, 1);
  assert.match(markdown, /\| merged \| 1 \|/);
  assert.match(markdown, /\| merge_blocked_runtime_ac \| 1 \|/);
});

test('buildMarkdownSummary includes non-zero statuses and artifact name', () => {
  const markdown = buildMarkdownSummary({
    schema: 'workflows-sync-pr-merge/v1',
    inputs: {
      repos: ['stranske/Ready'],
      auto_merge: true,
      dry_run: false,
      expected_branch: 'sync/workflows-5108b94a2435',
    },
    summary: summarizeResults([
      { status: 'merged' },
      { status: 'checks_pending' },
      { status: 'merge_blocked_runtime_ac' },
    ]),
  });

  assert.match(markdown, /Expected branch: `sync\/workflows-5108b94a2435`/);
  assert.match(markdown, /\| merged \| 1 \|/);
  assert.match(markdown, /\| merge_blocked_runtime_ac \| 1 \|/);
  assert.match(markdown, /sync-pr-merge-report/);
});

test('maint71 circuit-breaks the repo loop on terminal primary rate-limit exhaustion', async () => {
  const originalCwd = process.cwd();
  const envKeys = [
    'REGISTERED_REPOS_INPUT', 'CLEANUP_BRANCHES_INPUT', 'DRY_RUN_INPUT',
    'AUTO_MERGE_INPUT', 'OWNER_PR_PAT', 'SYNC_PR_MERGE_REPORT_JSON',
  ];
  const originalEnv = Object.fromEntries(envKeys.map((key) => [key, process.env[key]]));
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-circuit-break-'));
  const reportPath = path.join(tempDir, 'artifacts', 'merge-report.json');

  // Every call sees an exhausted primary rate limit with no rotation
  // available (no tokenRegistry passed to withRetry). If the circuit breaker
  // fails, this stub would be invoked once per repo instead of once total.
  const pullsListCallsByRepo = [];
  const github = {
    paginate: async (method, params) => method(params),
    rest: {
      pulls: {
        list: async (params) => {
          pullsListCallsByRepo.push(params.repo);
          const error = new Error('API rate limit exceeded for installation ID 123.');
          error.status = 403;
          error.response = { headers: { 'x-ratelimit-remaining': '0', 'x-ratelimit-limit': '5000' } };
          throw error;
        },
      },
      repos: { createDispatchEvent: async () => ({}) },
    },
  };
  const failures = [];
  const core = {
    notice: () => {}, warning: () => {}, setFailed: (message) => failures.push(message),
    summary: { addRaw: () => ({ write: async () => {} }) },
  };

  try {
    process.chdir(tempDir);
    process.env.REGISTERED_REPOS_INPUT = 'stranske/RepoA,stranske/RepoB,stranske/RepoC';
    process.env.CLEANUP_BRANCHES_INPUT = 'false';
    process.env.DRY_RUN_INPUT = 'true';
    process.env.AUTO_MERGE_INPUT = 'false';
    process.env.OWNER_PR_PAT = 'test-owner-token';
    process.env.SYNC_PR_MERGE_REPORT_JSON = reportPath;

    await run({
      github,
      core,
      context: {
        repo: { owner: 'stranske', repo: 'Workflows' },
        payload: {},
        runId: 99,
        runNumber: 99,
        workflow: 'Maint 71',
        ref: 'refs/heads/main',
        sha: 'abc',
      },
    });

    // The exhausted credential must only ever be tried against the first repo.
    assert.deepEqual(pullsListCallsByRepo, ['RepoA']);

    const report = JSON.parse(fs.readFileSync(reportPath, 'utf8'));
    assert.equal(report.results.length, 3);
    assert.equal(report.results[0].repo, 'RepoA');
    assert.equal(report.results[0].status, 'error');
    assert.equal(report.results[1].repo, 'RepoB');
    assert.equal(report.results[1].status, 'deferred_rate_limit');
    assert.equal(report.results[2].repo, 'RepoC');
    assert.equal(report.results[2].status, 'deferred_rate_limit');
    assert.deepEqual(failures, []);
  } finally {
    process.chdir(originalCwd);
    for (const [key, value] of Object.entries(originalEnv)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    fs.rmSync(tempDir, { recursive: true, force: true });
  }
});

test('Maint 71 discovers an open generated PR beyond the first 100 results', async () => {
  const ordinary = Array.from({ length: 100 }, (_, index) => ({
    number: index + 1,
    state: 'open',
    head: { ref: `feature/${index + 1}` },
  }));
  const hiddenGenerated = {
    number: 501,
    state: 'open',
    head: { ref: 'sync/workflows-candidate' },
  };
  const closedQueries = [];
  const client = {
    paginate: async (_method, params) => {
      assert.equal(params.state, 'open');
      return [...ordinary, hiddenGenerated];
    },
    rest: {
      pulls: {
        list: async (params) => {
          closedQueries.push(params);
          return { data: [{ number: 600 + closedQueries.length, state: 'closed' }] };
        },
      },
    },
  };
  const inventory = await listMaint71PullRequests({
    owner: 'stranske',
    repo: 'Ready',
    withRetry: (fn) => fn(client),
    includeClosed: true,
  });

  assert.equal(inventory.open.length, 101);
  assert.equal(inventory.open.at(-1), hiddenGenerated);
  assert.equal(inventory.closed.length, 2);
  assert.deepEqual(
    closedQueries.map((query) => query.head),
    ['stranske:sync/workflows-candidate', 'stranske:sync/workflows-delivery'],
  );
  assert.ok(closedQueries.every((query) => query.per_page === 1));
});


test('plan-bound selection preserves successor deliveries and excludes other-plan cleanup', () => {
  const leased = (number, branch, plan) => ({
    ...pr(number, branch, '2026-09-04T01:00:00Z'),
    body: '<!-- sync-pr-delivery-record:v1 ' + JSON.stringify({
      schema: 'sync-pr-delivery-record/v1', durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
      plan_id: plan, generation: 'generation', repository: 'stranske/Ready',
      desired_tree_hash: 'tree', source_commit: 'source', lease_expires_at: '2099-09-04T00:00:00Z',
      predecessor_prs: [], successor_prs: [],
    }) + ' -->',
  });
  const successor = leased(1, 'sync/workflows-candidate', 'plan-new');
  const legacy = leased(2, 'sync/workflows-old', 'plan-old');
  const wrong = selectMergeEligibleSyncPr([successor, legacy], {syncHash: 'candidate', planId: 'plan-old'});
  assert.equal(wrong.foreignPlan, true);
  assert.equal(wrong.eligibility.reason, 'plan_mismatch');
  assert.deepEqual(wrong.stale, []);
  const current = selectMergeEligibleSyncPr([successor, legacy], {syncHash: 'candidate', planId: 'plan-new'});
  assert.equal(current.eligibility.eligible, true);
  assert.deepEqual(current.stale, []);
  const padded = selectMergeEligibleSyncPr([successor, legacy], {syncHash: 'candidate', planId: '  plan-new  '});
  assert.equal(padded.eligibility.eligible, true);
  assert.deepEqual(padded.stale, []);
});

test('maint71 real execution never closes a candidate owned by a different plan', async () => {
  const originalCwd = process.cwd();
  const envKeys = [
    'REGISTERED_REPOS_INPUT', 'CLEANUP_BRANCHES_INPUT', 'DRY_RUN_INPUT',
    'AUTO_MERGE_INPUT', 'ACTIVE_SYNC_HASH_INPUT', 'EXPECTED_PLAN_ID_INPUT',
    'EXPECTED_PLAN_SCOPE_INPUT', 'EXPECTED_SCOPE_BASE_SHA_INPUT',
    'EXPECTED_SOURCE_COMMIT_INPUT', 'OWNER_PR_PAT',
    'CONSUMER_SYNC_CANARIES_PATH', 'TRUSTED_SYNC_ACTORS',
    'SYNC_PR_MERGE_REPORT_JSON',
  ];
  const originalEnv = Object.fromEntries(envKeys.map((key) => [key, process.env[key]]));
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-delivery-context-'));
  const reportPath = path.join(tempDir, 'artifacts', 'merge-report.json');
  const canaryConfigPath = path.join(tempDir, 'consumer-sync-canaries.json');
  const repository = 'stranske/Travel-Plan-Permission';
  const planId = `sha256:${'a'.repeat(64)}`;
  const scopeBaseSha = 'b'.repeat(40);
  const sourceCommit = 'c'.repeat(40);
  const headSha = 'd'.repeat(40);
  fs.writeFileSync(canaryConfigPath, JSON.stringify({ canaries: [{ repo: repository }] }));
  const metadata = {
    schema: 'workflows-consumer-sync-pr/v1', consumer_repo: repository,
    plan_id: planId, plan_scope: 'source-delta', scope_base_sha: scopeBaseSha,
    source_commit: sourceCommit, source_sha: sourceCommit,
    // A distinct metadata fallback proves the delivery record wins.
    template_hash: 'metadata-fallback-generation', sync_phase: 'canary',
  };
  const record = {
    schema: 'sync-pr-delivery-record/v1',
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    plan_id: planId, generation: 'delivery-record-generation', repository,
    desired_tree_hash: 'tree-abc', source_commit: sourceCommit,
    head_observed_sha: headSha, head_observed_at: '2020-08-14T00:00:00Z',
    lease_expires_at: '2099-08-14T00:00:00Z', predecessor_prs: [], successor_prs: [],
  };
  const candidate = {
    number: 1464, title: 'chore: sync workflow templates',
    body: `<!-- workflows-consumer-sync:v1 ${JSON.stringify(metadata)} -->\n` +
      `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->`,
    created_at: '2020-08-14T00:00:00Z', updated_at: '2020-08-14T00:00:00Z', state: 'open',
    base: { ref: 'main' }, head: { ref: 'sync/workflows-candidate', sha: headSha },
    user: { login: 'stranske' },
  };
  const github = {
    paginate: async (_method, params) => {
      if (params.state === 'open') return [candidate];
      if (params.ref === headSha) {
        return [{ name: 'Gate / gate', status: 'completed', conclusion: 'success' }];
      }
      return [];
    },
    graphql: async () => ({
      repository: { pullRequest: { reviewThreads: { pageInfo: { hasNextPage: false }, nodes: [] } } },
    }),
    rest: {
      pulls: { list: async () => ({ data: [candidate] }), get: async () => ({ data: candidate }) },
      checks: { listForRef: () => {} },
      git: { getCommit: async () => ({ data: { tree: { sha: 'tree-abc' } } }) },
      repos: {
        getContent: consumerDeclarationAbsent,
        getBranchProtection: async () => ({
          data: { required_status_checks: { contexts: ['Gate / gate'], checks: [] } },
        }),
        getCombinedStatusForRef: async () => ({ data: { statuses: [] } }),
        createDispatchEvent: async () => ({}),
      },
    },
  };
  const failures = [];
  const mutations = [];
  github.rest.pulls.update = async (args) => { mutations.push(args); return {}; };
  github.rest.issues = { createComment: async (args) => { mutations.push(args); return {}; } };
  github.rest.git.deleteRef = async (args) => { mutations.push(args); return {}; };
  const core = {
    notice: () => {}, warning: () => {}, setFailed: (message) => failures.push(message),
    summary: { addRaw: () => ({ write: async () => {} }) },
  };

  try {
    process.chdir(tempDir);
    process.env.REGISTERED_REPOS_INPUT = repository;
    process.env.CLEANUP_BRANCHES_INPUT = 'false';
    process.env.DRY_RUN_INPUT = 'false';
    process.env.AUTO_MERGE_INPUT = 'false';
    process.env.ACTIVE_SYNC_HASH_INPUT = 'candidate';
    process.env.EXPECTED_PLAN_ID_INPUT = `sha256:${'e'.repeat(64)}`;
    process.env.EXPECTED_PLAN_SCOPE_INPUT = 'source-delta';
    process.env.EXPECTED_SCOPE_BASE_SHA_INPUT = scopeBaseSha;
    process.env.EXPECTED_SOURCE_COMMIT_INPUT = sourceCommit;
    process.env.OWNER_PR_PAT = 'test-owner-token';
    process.env.CONSUMER_SYNC_CANARIES_PATH = canaryConfigPath;
    process.env.TRUSTED_SYNC_ACTORS = 'stranske';
    process.env.SYNC_PR_MERGE_REPORT_JSON = reportPath;

    await run({
      github, core,
      context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
        runId: 72, runNumber: 72, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit },
    });

    const report = JSON.parse(fs.readFileSync(reportPath, 'utf8'));
    assert.equal(report.results[0].status, 'delivery_plan_handoff');
    assert.equal(report.results[0].delivery_reason, 'plan_mismatch');
    assert.equal(report.results[0].observed_plan_id, planId);
    assert.equal(report.results[0].next_command, 'resume-owning-plan');
    assert.deepEqual(mutations, []);
    assert.equal(report.handoff_records.length, 1);
    const handoff = report.handoff_records[0];
    assert.equal(handoff.plan_id, planId);
    assert.equal(handoff.source_commit, sourceCommit);
    assert.equal(handoff.scope_base_sha, scopeBaseSha);
    assert.equal(handoff.plan_scope, 'source-delta');
    assert.equal(handoff.delivery_generation, 'delivery-record-generation');
    assert.equal(handoff.continuation.class, 'transient');
    assert.equal(handoff.continuation.lane, 'candidate');
    assert.equal(handoff.continuation.reason, 'delivery_plan_handoff');
    assert.ok(Date.parse(handoff.continuation.resume_after));
    assert.deepEqual(failures, []);
  } finally {
    process.chdir(originalCwd);
    for (const [key, value] of Object.entries(originalEnv)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    fs.rmSync(tempDir, { recursive: true, force: true });
  }
});


for (const [integrationOnly, dispatchStatus] of [[false, 204], [true, 204], [true, 422], [true, 404]]) {
test(`maint71 clears stale ready labels and preserves hold in ${integrationOnly ? 'integration' : 'legacy review'} mode (dispatch ${dispatchStatus})`, async () => {
  const originalCwd = process.cwd();
  const envKeys = [
    'REGISTERED_REPOS_INPUT', 'CLEANUP_BRANCHES_INPUT', 'DRY_RUN_INPUT',
    'AUTO_MERGE_INPUT', 'ACTIVE_SYNC_HASH_INPUT', 'EXPECTED_PLAN_ID_INPUT',
    'EXPECTED_PLAN_SCOPE_INPUT', 'EXPECTED_SCOPE_BASE_SHA_INPUT',
    'EXPECTED_SOURCE_COMMIT_INPUT', 'OWNER_PR_PAT',
    'CONSUMER_SYNC_CANARIES_PATH', 'TRUSTED_SYNC_ACTORS',
    'SYNC_PR_MERGE_REPORT_JSON', 'CONSUMER_SYNC_REVIEW_POLICY_PATH',
  ];
  const originalEnv = Object.fromEntries(envKeys.map((key) => [key, process.env[key]]));
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'maint71-delivery-context-'));
  const reportPath = path.join(tempDir, 'artifacts', 'merge-report.json');
  const canaryConfigPath = path.join(tempDir, 'consumer-sync-canaries.json');
  const repository = 'stranske/Travel-Plan-Permission';
  const planId = `sha256:${'a'.repeat(64)}`;
  const scopeBaseSha = 'b'.repeat(40);
  const sourceCommit = 'c'.repeat(40);
  const headSha = 'd'.repeat(40);
  fs.writeFileSync(canaryConfigPath, JSON.stringify({ canaries: [{ repo: repository }] }));
  const metadata = {
    schema: 'workflows-consumer-sync-pr/v1', consumer_repo: repository,
    plan_id: planId, plan_scope: 'source-delta', scope_base_sha: scopeBaseSha,
    source_commit: sourceCommit, source_sha: sourceCommit,
    // A distinct metadata fallback proves the delivery record wins.
    template_hash: 'metadata-fallback-generation', sync_phase: 'canary',
  };
  const record = {
    schema: 'sync-pr-delivery-record/v1', delivery_state: 'staging',
    durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    plan_id: planId, generation: 'delivery-record-generation', repository,
    desired_tree_hash: 'tree-abc', source_commit: sourceCommit,
    head_observed_sha: headSha, head_observed_at: '2020-08-14T00:00:00Z',
    lease_expires_at: '2099-08-14T00:00:00Z', predecessor_prs: [], successor_prs: [],
  };
  const candidate = {
    number: 1464, title: 'chore: sync workflow templates',
    body: `<!-- workflows-consumer-sync:v1 ${JSON.stringify(metadata)} -->\n` +
      `<!-- sync-pr-delivery-record:v1 ${JSON.stringify(record)} -->`,
    created_at: '2020-08-14T00:00:00Z', updated_at: '2020-08-14T00:00:00Z', state: 'open',
    base: { ref: 'main' }, head: { ref: 'sync/workflows-candidate', sha: headSha },
    user: { login: 'stranske' },
  };
  const gateDispatches = [];
  const github = {
    paginate: async (_method, params) => {
      if (params.state === 'open') return [candidate];
      if (params.ref === headSha) {
        return [{ name: 'Gate / gate', status: 'completed', conclusion: 'success' }];
      }
      return [];
    },
    graphql: async () => ({
      repository: { pullRequest: { reviewThreads: { pageInfo: { hasNextPage: false }, nodes: [] } } },
    }),
    rest: {
      actions: { listWorkflowRuns: async ({ event }) => ({ data: { workflow_runs:
        event === 'pull_request' || !gateDispatches.length ? [] : [{ id: 4105,
          event: 'workflow_dispatch', head_sha: headSha, head_branch: candidate.head.ref,
          status: 'queued', created_at: new Date().toISOString() }] } }),
        createWorkflowDispatch: async (args) => {
        gateDispatches.push(args);
        if (dispatchStatus !== 204) throw Object.assign(new Error('legacy Gate'), { status: dispatchStatus });
        return { status: 204 };
      } },
      pulls: { list: async () => ({ data: [candidate] }), get: async () => ({ data: candidate }) },
      checks: { listForRef: () => {} },
      git: { getCommit: async () => ({ data: { tree: { sha: 'tree-abc' } } }) },
      repos: {
        getContent: consumerDeclarationAbsent,
        getBranchProtection: async () => ({
          data: { required_status_checks: { contexts: ['Gate / gate'], checks: [] } },
        }),
        getCombinedStatusForRef: async () => ({ data: { statuses: [] } }),
        createDispatchEvent: async () => ({}),
      },
    },
  };
  const failures = [];
  const mutations = [];
  const reviewRequests = [];
  github.rest.users = { getAuthenticated: async () => ({ data: { login: 'stranske' } }) };
  const labels = new Set(['sync:delivery-ready']);
  github.rest.pulls.update = async (args) => { mutations.push(args); return {}; };
  github.rest.issues = {
    listComments: async () => ({ data: reviewRequests }),
    createComment: async ({ body }) => {
      const comment = { id: reviewRequests.length + 1, body,
        created_at: '2026-09-24T02:43:00Z', user: { login: 'stranske' } };
      reviewRequests.push(comment);
      return { data: comment };
    },
    addLabels: async ({ labels: added }) => { for (const label of added) labels.add(label); },
    removeLabel: async ({ name }) => {
      assert.equal(labels.has('sync:delivery-staging'), true);
      assert.equal(name, 'sync:delivery-ready');
      labels.delete(name);
    },
  };
  github.rest.git.deleteRef = async (args) => { mutations.push(args); return {}; };
  const core = {
    notice: () => {}, warning: () => {}, setFailed: (message) => failures.push(message),
    summary: { addRaw: () => ({ write: async () => {} }) },
  };

  try {
    if (integrationOnly) process.env.CONSUMER_SYNC_REVIEW_POLICY_PATH = path.resolve(__dirname, '../../../config/consumer_sync_review_policy.json');
    process.chdir(tempDir);
    process.env.REGISTERED_REPOS_INPUT = repository;
    process.env.CLEANUP_BRANCHES_INPUT = 'false';
    process.env.DRY_RUN_INPUT = 'false';
    process.env.AUTO_MERGE_INPUT = 'true';
    process.env.ACTIVE_SYNC_HASH_INPUT = 'candidate';
    process.env.EXPECTED_PLAN_ID_INPUT = planId;
    process.env.EXPECTED_PLAN_SCOPE_INPUT = 'source-delta';
    process.env.EXPECTED_SCOPE_BASE_SHA_INPUT = scopeBaseSha;
    process.env.EXPECTED_SOURCE_COMMIT_INPUT = sourceCommit;
    process.env.OWNER_PR_PAT = 'test-owner-token';
    process.env.CONSUMER_SYNC_CANARIES_PATH = canaryConfigPath;
    process.env.TRUSTED_SYNC_ACTORS = 'stranske';
    process.env.SYNC_PR_MERGE_REPORT_JSON = reportPath;

    const { replaceDeliveryRecord } = require('../sync_pr_lease_contract');
    const refreshedLease = '2099-09-01T00:00:00Z';
    const refreshedStagingBody = replaceDeliveryRecord(candidate.body, {
      lease_expires_at: refreshedLease,
    });
    const latestLease = '2099-10-01T00:00:00Z';
    const latestStagingBody = replaceDeliveryRecord(refreshedStagingBody, {
      lease_expires_at: latestLease,
    });
    let initialRefreshCalls = 0;
    github.rest.pulls.get = async () => ({ data: ++initialRefreshCalls >= 4
      ? { ...candidate, body: latestStagingBody }
      : initialRefreshCalls === 3
        ? { ...candidate, body: refreshedStagingBody }
        : candidate });
    await run({
      github, core,
      context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
        runId: 72, runNumber: 72, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit },
    });
    github.rest.pulls.get = async () => ({ data: candidate });

    const report = JSON.parse(fs.readFileSync(reportPath, 'utf8'));
    assert.deepEqual(failures, []);
    assert.equal(report.results[0].status, integrationOnly ? 'delivery_sealed_checks_pending' : 'review_window_started');
    assert.deepEqual([...labels].sort(), integrationOnly ? ['sync:delivery-ready', 'sync:delivery-staging'] : ['sync:delivery-staging']);
    assert.equal(mutations.length, 1);
    assert.equal(reviewRequests.length, integrationOnly ? 0 : 1);
    assert.deepEqual(gateDispatches, integrationOnly ? [{
      owner: 'stranske', repo: 'Travel-Plan-Permission', workflow_id: 'pr-00-gate.yml',
      ref: candidate.head.ref, inputs: { pr_number: String(candidate.number) },
    }] : []);
    if (integrationOnly) {
      assert.deepEqual(report.results[0].gate_request, {
        // Sealing succeeded even when Gate recovery failed: stay awaiting sealed checks.
        ...(dispatchStatus === 204 ? { mode: 'dispatch', status: 204, run_id: 4105 }
          : { mode: 'failed', status: dispatchStatus, reason: 'legacy Gate' }),
      });
      assert.equal(report.summary.gate_label_fallback, 0);
      assert.match(mutations[0].body, /"delivery_state":"sealed"/);
      assert.match(mutations[0].body, /integration_checks_required/);
      assert.match(mutations[0].body, new RegExp(latestLease));
    } else {
      assert.match(reviewRequests[0].body, /@codex review/);
      assert.match(mutations[0].body, /"delivery_state":"reviewing"/);
      assert.ok(initialRefreshCalls >= 4, 'review start must re-read after posting');
      assert.match(mutations[0].body, new RegExp(latestLease));
      assert.doesNotMatch(mutations[0].body, /"sealed_head_sha":"[^"\s]+"/);
    }
    // A missing label is already clean and must not prevent review start.
    github.rest.issues.removeLabel = async () => { throw Object.assign(new Error('Not Found'), { status: 404 }); };
    await run({ github, core, context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
      runId: 73, runNumber: 73, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit } });
    assert.equal(JSON.parse(fs.readFileSync(reportPath, 'utf8')).results[0].status, integrationOnly ? 'delivery_sealed_checks_pending' : 'review_window_started');
    assert.equal(reviewRequests.length, integrationOnly ? 0 : 1, 'retry must not create extra general reviews');
    // Permission failures must not persist reviewing state and bypass cleanup
    // on the next attempt. The staging hold remains in place.
    const updatesBeforeFailure = mutations.length;
    github.rest.issues.removeLabel = async () => { throw Object.assign(new Error('Forbidden'), { status: 403 }); };
    await run({ github, core, context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
      runId: 74, runNumber: 74, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit } });
    assert.equal(JSON.parse(fs.readFileSync(reportPath, 'utf8')).results[0].status, 'error');
    assert.equal(mutations.length, updatesBeforeFailure);
    assert.equal(labels.has('sync:delivery-staging'), true);
    if (integrationOnly) return;
    // Sealing will now emit a new labeled event rather than silently keeping
    // a label whose earlier event carried an unsealed generation's body.
    // A legacy reviewing record with no request must repair its clock, not
    // take the fifteen-minute no-response fallback and seal without review.
    candidate.body = replaceDeliveryRecord(mutations[0].body, {
      review_started_at: '2020-08-14T00:00:00Z',
    });
    reviewRequests.length = 0;
    github.rest.issues.removeLabel = async () => ({});
    const updatesBeforeDryRun = mutations.length;
    process.env.DRY_RUN_INPUT = 'true';
    await run({ github, core, context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
      runId: 750, runNumber: 750, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit } });
    const preview = JSON.parse(fs.readFileSync(reportPath, 'utf8')).results[0];
    assert.equal(preview.reason, 'dry_run_review_request_missing');
    assert.equal(reviewRequests.length, 0, 'dry run must not request review');
    assert.equal(mutations.length, updatesBeforeDryRun, 'dry run must not rewrite the PR body');
    const { reviewRequestMarker } = require('../consumer_sync/maint71_merge_sync_prs');
    reviewRequests.push({ id: 99, created_at: '2026-09-24T02:43:00Z',
      user: { login: 'stranske' },
      body: `@codex review\n\n${reviewRequestMarker({
        planId, generation: record.generation, headSha, reviewerId: 'codex',
      })}` });
    await run({ github, core, context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
      runId: 751, runNumber: 751, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit } });
    const previewRepair = JSON.parse(fs.readFileSync(reportPath, 'utf8')).results[0];
    assert.equal(previewRepair.reason, 'dry_run_review_clock_repair');
    assert.equal(reviewRequests.length, 1);
    assert.equal(mutations.length, updatesBeforeDryRun);
    const freshlyRepairedBody = replaceDeliveryRecord(candidate.body, {
      review_started_at: reviewRequests[0].created_at,
    });
    let refreshCalls = 0;
    github.rest.pulls.get = async () => ({ data: ++refreshCalls === 1
      ? candidate : { ...candidate, body: freshlyRepairedBody } });
    github.graphql = async () => ({ repository: { pullRequest: {
      comments: { nodes: [], pageInfo: { hasNextPage: false } },
      reviews: { nodes: [], pageInfo: { hasNextPage: false } },
      reviewThreads: { nodes: [], pageInfo: { hasNextPage: false } },
    } } });
    await run({ github, core, context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
      runId: 752, runNumber: 752, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit } });
    assert.equal(JSON.parse(fs.readFileSync(reportPath, 'utf8')).results[0].status, 'dry_run_seal');
    assert.equal(mutations.length, updatesBeforeDryRun);
    github.rest.pulls.get = async () => ({ data: candidate });
    reviewRequests.length = 0;
    candidate.body = replaceDeliveryRecord(candidate.body, {
      review_started_at: '2020-08-14T00:00:00Z',
    });
    process.env.DRY_RUN_INPUT = 'false';
    await run({ github, core, context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
      runId: 75, runNumber: 75, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit } });
    const repaired = JSON.parse(fs.readFileSync(reportPath, 'utf8')).results[0];
    assert.equal(repaired.status, 'reviewer_settlement_pending');
    assert.equal(repaired.reason, 'review_request_clock_repaired');
    assert.equal(repaired.review_started_at, reviewRequests[0].created_at);
    reviewRequests.length = 0;
    github.rest.issues.createComment = async () => {
      throw Object.assign(new Error('review request rejected'), { status: 403 });
    };
    await run({ github, core, context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
      runId: 76, runNumber: 76, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit } });
    const unconfirmed = JSON.parse(fs.readFileSync(reportPath, 'utf8')).results[0];
    assert.equal(unconfirmed.status, 'reviewer_settlement_pending');
    assert.equal(unconfirmed.reason, 'review_request_unconfirmed');
    // A previously sealed canary must not authorize promotion when its
    // timeout predates any exact-head reviewer request.
    candidate.body = replaceDeliveryRecord(candidate.body, {
      delivery_state: 'sealed',
      review_started_at: '2020-08-14T00:00:00Z',
      sealed_at: '2020-08-14T00:16:00Z',
      sealed_head_sha: headSha,
      review_evidence: { reason: 'review_timeout_degraded', degraded: true },
    });
    const updatesBeforeLegacySeal = mutations.length;
    await run({ github, core, context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
      runId: 77, runNumber: 77, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit } });
    const legacySeal = JSON.parse(fs.readFileSync(reportPath, 'utf8')).results[0];
    assert.equal(legacySeal.status, 'delivery_review_not_started');
    assert.equal(legacySeal.reason, 'unrequested_seal_restaged');
    assert.equal(classifyDeliveryContinuation(legacySeal).class, 'transient');
    process.env.DRY_RUN_INPUT = 'true';
    const updatesBeforeSealPreview = mutations.length;
    await run({ github, core, context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
      runId: 775, runNumber: 775, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit } });
    const sealPreview = JSON.parse(fs.readFileSync(reportPath, 'utf8'));
    assert.equal(sealPreview.results[0].status, 'dry_run_unrequested_seal');
    assert.equal(sealPreview.summary.dry_run_unrequested_seal, 1);
    assert.match(require('../consumer_sync/sync_pr_merge_contract').buildMarkdownSummary(sealPreview),
      /\| dry_run_unrequested_seal \| 1 \|/);
    assert.equal(mutations.length, updatesBeforeSealPreview);
    process.env.DRY_RUN_INPUT = 'false';
    assert.equal(legacySeal.previous_seal.review_evidence.reason, 'review_timeout_degraded');
    assert.ok(mutations.length > updatesBeforeLegacySeal);
    assert.match(mutations.at(-1).body, /"delivery_state":"staging"/);
    assert.doesNotMatch(mutations.at(-1).body, /"sealed_head_sha":"[^"\s]+"/);
    let restageReads = 0;
    const updatesBeforeRotatedHead = mutations.length;
    let unintendedGraphqlMutations = 0;
    const priorGraphql = github.graphql;
    github.graphql = async (...args) => {
      if (String(args[0]).trim().startsWith('mutation')) unintendedGraphqlMutations++;
      return priorGraphql(...args);
    };
    github.rest.pulls.get = async () => ({ data: ++restageReads >= 3
      ? { ...candidate, draft: true, auto_merge: { enabled_at: '2026-09-24T04:00:00Z' },
        head: { ...candidate.head, sha: 'rotated-head' } }
      : candidate });
    await run({ github, core, context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
      runId: 78, runNumber: 78, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit } });
    assert.equal(JSON.parse(fs.readFileSync(reportPath, 'utf8')).results[0].status, 'error');
    assert.equal(mutations.length, updatesBeforeRotatedHead,
      'restage must not rewrite a generation rotated after request inventory');
    assert.equal(unintendedGraphqlMutations, 0,
      'restage must validate identity before changing ready or auto-merge state');
    restageReads = 0;
    github.rest.pulls.get = async () => ({ data: ++restageReads >= 4
      ? { ...candidate, head: { ...candidate.head, sha: 'rotated-after-hold' } }
      : candidate });
    await run({ github, core, context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
      runId: 79, runNumber: 79, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit } });
    assert.equal(JSON.parse(fs.readFileSync(reportPath, 'utf8')).results[0].status, 'error');
    assert.equal(mutations.length, updatesBeforeRotatedHead,
      'restage must not rewrite a generation rotated during ready hold');
    candidate.body = replaceDeliveryRecord(candidate.body, {
      review_started_at: '2026-09-24T02:43:00Z',
    });
    candidate.draft = true;
    candidate.auto_merge = { enabled_at: '2026-09-24T04:00:00Z' };
    reviewRequests.push({ id: 199, created_at: '2026-09-24T02:43:00Z',
      user: { login: 'stranske' },
      body: `@codex review\n\n${reviewRequestMarker({
        planId, generation: record.generation, headSha, reviewerId: 'codex',
      })}` });
    github.rest.pulls.get = async () => ({ data: candidate });
    github.graphql = async (query, ...args) => {
      if (String(query).includes('disablePullRequestAutoMerge')) candidate.auto_merge = null;
      if (String(query).includes('markPullRequestReadyForReview')) candidate.draft = false;
      return priorGraphql(query, ...args);
    };
    await run({ github, core, context: { repo: { owner: 'stranske', repo: 'Workflows' }, payload: {},
      runId: 80, runNumber: 80, workflow: 'Maint 71', ref: 'refs/heads/main', sha: sourceCommit } });
    const heldSeal = JSON.parse(fs.readFileSync(reportPath, 'utf8')).results[0];
    assert.equal(heldSeal.status, 'delivery_review_not_started');
    assert.equal(heldSeal.reason, 'sealed_hold_restaged');
    assert.equal(candidate.draft, false);
    assert.equal(candidate.auto_merge, null);
  } finally {
    process.chdir(originalCwd);
    for (const [key, value] of Object.entries(originalEnv)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    fs.rmSync(tempDir, { recursive: true, force: true });
  }
});

}


test('Markdown report retains the refused Gate forced-restage drain receipt', () => {
  const markdown = buildMarkdownSummary({ results: [{ owner: 'stranske', repo: 'Ready', pr: 12,
    gate_request: { blocked: 'rerun-refused', forced_restage: { state: 'requested', run_id: 5000 } },
  }] });
  assert.match(markdown, /seal: stranske\/Ready#12 rerun refused; forced restage requested run=5000/);
});

const { findingPacket, changeProof } = require('./helpers/sync_finding_disposition');
const { evaluateSyncFindingDispositions } = require('../consumer_sync/sync_pr_merge_contract');

test('pre-seal rejects an internally valid unrelated packet replayed onto another delivery', () => {
  const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
  for (const field of ['head_sha', 'pr', 'repository', 'source_commit', 'plan_id', 'delivery_generation']) {
    const packet = findingPacket();
    const binding = { ...packet.binding };
    const record = {
      repository: binding.repository, source_commit: binding.source_commit,
      plan_id: binding.plan_id, generation: binding.delivery_generation,
      desired_tree_hash: 'tree-21', lease_expires_at: '2099-01-01T00:00:00Z',
      durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
    };
    const pr = { number: binding.pr, body: formatDeliveryRecord(record),
      head: { ref: 'sync/workflows-candidate', sha: binding.head_sha } };
    const classify = () => classifyGeneratedPr({ pr, activeReviewThreadCount: 1,
      reviewThreads: packet.reviewThreads, findingEvidence: packet,
      checkState: { status: 'ready' } });
    assert.equal(classify().disposition, 'current', `${field}: unchanged delivery control`);

    if (field === 'head_sha') pr.head.sha = 'd'.repeat(40);
    else if (field === 'pr') pr.number += 1;
    else {
      const key = field === 'delivery_generation' ? 'generation' : field;
      record[key] = field === 'repository' ? 'stranske/Template'
        : field === 'source_commit' ? 'd'.repeat(40) : 'another-delivery';
      pr.body = formatDeliveryRecord(record);
    }
    assert.equal(evaluateSyncFindingDispositions(packet).blocked, false,
      `${field}: the old packet is internally valid but belongs to the old delivery`);
    const result = classify();
    assert.equal(result.disposition, 'review-blocked', `${field}: reject replay before sealing`);
    assert.equal(result.raw_active_count, 1);
    assert.deepEqual(result.finding_disposition.unknown_thread_ids, ['PRRT_finding']);
    assert.equal(packet.reviewThreads[0].isResolved, false);
  }
});

test('pre-seal rejects malformed review counts without coercing them into clear evidence', () => {
  const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
  for (const count of [null, false, true, '', '0', '1', [], [0], [1], {}, -1, 0.5, NaN, Infinity]) {
    const packet = findingPacket();
    const pr = { number: packet.binding.pr,
      head: { ref: 'sync/workflows-candidate', sha: packet.binding.head_sha },
      body: formatDeliveryRecord({ repository: packet.binding.repository,
        source_commit: packet.binding.source_commit, plan_id: packet.binding.plan_id,
        generation: packet.binding.delivery_generation, desired_tree_hash: 'tree-21',
        lease_expires_at: '2099-01-01T00:00:00Z',
        durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836' }) };
    // Exercise both an empty read and otherwise valid unrelated evidence: even
    // a true/"1" count must not borrow the latter's exemption through coercion.
    for (const reviewThreads of [[], packet.reviewThreads]) {
      const args = { activeReviewThreadCount: count, reviewThreads,
        findingEvidence: { ...packet, reviewThreads } };
      const direct = classifyReviewBlockedDisposition(args);
      assert.equal(direct?.disposition, 'review-blocked', `direct count=${String(count)}`);
      assert.equal(direct.next_command, 'retry-review-thread-query');
      const generated = classifyGeneratedPr({ ...args, pr, checkState: { status: 'ready' } });
      assert.equal(generated.disposition, 'review-blocked', `generated count=${String(count)}`);
      assert.equal(generated.next_command, 'retry-review-thread-query');
    }
    assert.equal(packet.reviewThreads[0].isResolved, false);
  }
  assert.equal(classifyReviewBlockedDisposition({ activeReviewThreadCount: 0 }), null);
  const packet = findingPacket();
  assert.equal(classifyReviewBlockedDisposition({ activeReviewThreadCount: 1,
    reviewThreads: packet.reviewThreads, findingEvidence: packet }), null);
});

test('classifyReviewBlockedDisposition surfaces four dispositions and aggregate outcomes', () => {
  for (const disposition of ['shared-source', 'sync-caused', 'unknown', 'unrelated']) {
    const packet = findingPacket(disposition);
    const routed = classifyReviewBlockedDisposition({
      activeReviewThreadCount: 1,
      reviewThreads: packet.reviewThreads,
      findingEvidence: packet,
    });
    const evaluation = evaluateSyncFindingDispositions(packet);
    assert.equal(evaluation.raw_active_count, 1);
    assert.equal(evaluation.aggregates.by_disposition[disposition], 1);
    assert.equal(evaluation.disposition_thread_ids[disposition].length, 1);
    if (disposition === 'unrelated') {
      assert.equal(routed, null, 'verified unrelated debt is nonblocking at the review gate');
      assert.equal(evaluation.blocked, false);
      assert.equal(evaluation.aggregates.nonblocking, 1);
      assert.equal(evaluation.aggregates.blocking, 0);
      assert.equal(evaluation.aggregates.unknown, 0);
      assert.equal(packet.reviewThreads[0].isResolved, false);
    } else {
      assert.equal(routed.disposition, 'review-blocked');
      assert.equal(routed.raw_active_count, 1);
      assert.equal(routed.aggregates.blocking, 1);
      assert.equal(routed.aggregates.nonblocking, 0);
      assert.equal(
        routed.aggregates.unknown,
        disposition === 'unknown' ? 1 : 0,
      );
      assert.equal(routed.finding_disposition.findings[0].disposition, disposition);
      assert.deepEqual(routed.disposition_thread_ids[disposition], ['PRRT_finding']);
    }
  }
});

test('sync finding unknown fails closed and mixed findings retain every blocker', () => {
  for (const disposition of ['shared-source', 'sync-caused', 'unknown', 'unrelated']) {
    const packet = findingPacket(disposition);
    const result = evaluateSyncFindingDispositions(packet);
    assert.equal(result.blocked, disposition !== 'unrelated', disposition);
    assert.equal(result.findings[0].disposition, disposition);
    // An unmanaged consumer path does not waive a sync-caused incompatibility.
    assert.equal(result.raw_active_count, 1);
    assert.equal(result.aggregates.by_disposition[disposition], 1);
    assert.equal(packet.reviewThreads[0].isResolved, false);
  }
  for (const disposition of ['shared-source', 'sync-caused', 'unknown']) {
    const packet = findingPacket();
    const other = findingPacket(disposition);
    other.reviewThreads[0].id = 'PRRT_other';
    changeProof(other, { thread_id: 'PRRT_other', thread_fingerprint:
      require('../consumer_sync/sync_pr_merge_contract').syncFindingFingerprint(other.reviewThreads[0]) });
    other.comments[0].id = 42;
    other.comments[0].html_url = other.comments[0].html_url.replace('-41', '-42');
    packet.reviewThreads.push(other.reviewThreads[0]);
    packet.comments.push(other.comments[0]);
    packet.activeReviewThreadCount = 2;
    const result = evaluateSyncFindingDispositions(packet);
    assert.equal(result.blocked, true);
    assert.deepEqual(result.blocking_thread_ids, ['PRRT_other']);
    assert.deepEqual(result.nonblocking_thread_ids, ['PRRT_finding']);
    assert.equal(result.aggregates.blocking, 1);
    assert.equal(result.aggregates.nonblocking, 1);
    assert.equal(result.aggregates.unknown, disposition === 'unknown' ? 1 : 0);
    assert.equal(result.unrelated_handoffs.length, 1);
    const routed = classifyReviewBlockedDisposition({
      activeReviewThreadCount: 2,
      reviewThreads: packet.reviewThreads,
      findingEvidence: packet,
    });
    assert.equal(routed.disposition, 'review-blocked');
    assert.equal(routed.raw_active_count, 2);
    assert.equal(routed.aggregates.blocking, 1);
    assert.equal(routed.aggregates.nonblocking, 1);
  }
});

test('sync finding exemption rejects stale provenance, incomplete conversations and false handoffs', () => {
  const mutations = [
    p => { p.comments = []; },
    p => { p.comments = null; },
    p => { p.handoffs = null; },
    p => { p.trustedActors = null; },
    p => { p.comments[0].user.login = 'attacker'; },
    p => { p.comments[0].html_url = p.comments[0].html_url.replace('/21#', '/22#'); },
    p => { p.comments[0].body = '> ' + p.comments[0].body; },
    p => { p.comments.push(structuredClone(p.comments[0])); },
    p => { p.reviewThreads[0].comments.nodes[0].body += ' New evidence.'; },
    p => { p.reviewThreads[0].comments.pageInfo.hasNextPage = true; },
    p => { delete p.reviewThreads[0].comments.nodes[0].body; },
    p => { p.activeReviewThreadCount = 2; },
    p => { p.evidenceComplete = false; },
    p => { p.handoffs = []; },
    p => { p.handoffs[0].assignees = []; },
    p => { p.handoffs[0].state = 'closed'; },
    p => { p.handoffs[0].pull_request = {}; },
    p => changeProof(p, { expires_at: '2000-01-01T00:00:00Z' }),
    p => changeProof(p, { rationale: '' }),
    p => changeProof(p, { evidence_urls: [] }),
    p => changeProof(p, { remediation_owner: '' }),
    ...['repository', 'pr', 'head_sha', 'source_commit', 'plan_id', 'delivery_generation']
      .map(key => p => changeProof(p, { [key]: 'different' })),
  ];
  for (const mutate of mutations) {
    const packet = findingPacket();
    mutate(packet);
    assert.equal(evaluateSyncFindingDispositions(packet).blocked, true, String(mutate));
  }
  const mismatch = findingPacket();
  mismatch.activeReviewThreadCount = 0;
  assert.equal(classifyReviewBlockedDisposition({ ...mismatch, findingEvidence: mismatch }).disposition,
    'review-blocked', 'a false zero count must not waive actual findings');
});

for (const scenario of ['untrusted author', 'expired classification']) {
  test(`pre-seal rejects packet-supplied validation controls for ${scenario}`, () => {
    const { formatDeliveryRecord } = require('../sync_pr_lease_contract');
    const packet = findingPacket();
    const binding = packet.binding;
    const pr = { number: binding.pr,
      head: { ref: 'sync/workflows-candidate', sha: binding.head_sha },
      body: formatDeliveryRecord({ repository: binding.repository,
        source_commit: binding.source_commit, plan_id: binding.plan_id,
        generation: binding.delivery_generation, desired_tree_hash: 'tree-21',
        lease_expires_at: '2099-01-01T00:00:00Z',
        durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836' }) };
    const classify = () => classifyGeneratedPr({ pr, activeReviewThreadCount: 1,
      reviewThreads: packet.reviewThreads, findingEvidence: packet,
      checkState: { status: 'ready' } });
    assert.equal(classify().disposition, 'current', 'valid unrelated control');

    if (scenario === 'untrusted author') {
      packet.comments[0].user.login = 'attacker';
      packet.trustedActors = ['attacker'];
    } else {
      changeProof(packet, { expires_at: '2000-01-01T00:00:00Z' });
      packet.now = 0;
    }
    const direct = classifyReviewBlockedDisposition({ activeReviewThreadCount: 1,
      reviewThreads: packet.reviewThreads, findingEvidence: packet });
    assert.equal(direct?.disposition, 'review-blocked', 'packet cannot choose validation policy');
    const result = classify();
    assert.equal(result.disposition, 'review-blocked');
    assert.equal(result.raw_active_count, 1);
    assert.deepEqual(result.finding_disposition.unknown_thread_ids, ['PRRT_finding']);
    assert.ok(result.finding_disposition.findings[0].errors.includes(
      scenario === 'untrusted author' ? 'untrusted_provenance' : 'classification_expired'));
    assert.equal(packet.reviewThreads[0].isResolved, false);
  });
}

test('active finding exemptions require explicit complete evidence at pre-seal and canary', () => {
  for (const completeness of [undefined, null, false, 0, 1, '', 'true', 'false']) {
    const packet = findingPacket();
    if (completeness === undefined) delete packet.evidenceComplete;
    else packet.evidenceComplete = completeness;
    const label = `evidenceComplete=${String(completeness)}`;
    const evaluated = evaluateSyncFindingDispositions(packet);
    assert.equal(evaluated.blocked, true, label);
    assert.ok(evaluated.errors.includes('review_evidence_incomplete'), label);
    assert.equal(evaluated.raw_active_count, 1);
    assert.equal(classifyReviewBlockedDisposition({
      activeReviewThreadCount: 1, reviewThreads: packet.reviewThreads,
      findingEvidence: packet,
    }).disposition, 'review-blocked', label);
    const row = { repo: packet.binding.repository, pr: packet.binding.pr,
      head_sha: packet.binding.head_sha, source_commit: packet.binding.source_commit,
      plan_id: packet.binding.plan_id, delivery_generation: packet.binding.delivery_generation,
      required_check_state: 'success', active_review_thread_count: 1,
      review_disposition: packet };
    assert.equal(validateCanaryEvidence([row], [row.repo]).ok, false, label);
    assert.equal(packet.reviewThreads[0].isResolved, false);
  }
  assert.equal(evaluateSyncFindingDispositions(findingPacket()).blocked, false);
  assert.equal(classifyReviewBlockedDisposition({
    activeReviewThreadCount: 0, reviewThreads: [],
  }), null, 'a legacy zero-debt read needs no finding exemption');
});

test('canary re-evaluates bound finding snapshots and never trusts a count-only or forged summary', () => {
  const packet = findingPacket();
  const row = { repo: packet.binding.repository, pr: packet.binding.pr,
    head_sha: packet.binding.head_sha, source_commit: packet.binding.source_commit,
    plan_id: packet.binding.plan_id, delivery_generation: packet.binding.delivery_generation,
    required_check_state: 'success', active_review_thread_count: 1, review_disposition: packet };
  assert.equal(validateCanaryEvidence([row], [row.repo]).ok, true);
  for (const mutate of [
    r => { delete r.review_disposition; },
    r => { r.review_disposition = { blocked: false, raw_active_count: 0 }; },
    r => { r.head_sha = 'd'.repeat(40); },
    r => { r.pr += 1; },
    r => { r.source_commit = 'd'.repeat(40); },
    r => { r.delivery_generation = 'other'; },
    r => { r.required_check_state = 'failure'; },
    r => { r.review_disposition.handoffs = []; },
    r => { r.review_disposition.comments[0].user.login = 'attacker';
      r.review_disposition.trustedActors = ['attacker']; },
  ]) {
    const changed = structuredClone(row);
    mutate(changed);
    assert.equal(validateCanaryEvidence([changed], [row.repo]).ok, false, String(mutate));
  }
});

test('canary zero count cannot mask active or incomplete disposition evidence', () => {
  const { compactSyncFindingEvidence } = require('../consumer_sync/sync_pr_merge_contract');
  for (const disposition of ['shared-source', 'sync-caused', 'unknown', 'unrelated']) {
    const packet = findingPacket(disposition);
    const row = { repo: packet.binding.repository, pr: packet.binding.pr,
      head_sha: packet.binding.head_sha, source_commit: packet.binding.source_commit,
      plan_id: packet.binding.plan_id, delivery_generation: packet.binding.delivery_generation,
      required_check_state: 'success', active_review_thread_count: 0 };
    for (const evidence of [packet, compactSyncFindingEvidence(packet),
      null, {}, { evidenceComplete: false, reviewThreads: [] }]) {
      const result = validateCanaryEvidence([{ ...row, review_disposition: evidence }], [row.repo]);
      assert.equal(result.ok, false, `${disposition}: contradictory or incomplete packet`);
      assert.ok(result.errors.includes(`active_review_debt:${row.repo}`));
    }

    const clear = { ...packet, activeReviewThreadCount: 0,
      reviewThreads: [], comments: [], handoffs: [] };
    for (const evidence of [clear, compactSyncFindingEvidence(clear)]) {
      assert.equal(validateCanaryEvidence([{ ...row, review_disposition: evidence }], [row.repo]).ok,
        true, 'complete empty snapshots agree with a zero count');
    }
    assert.equal(validateCanaryEvidence([row], [row.repo]).ok, true,
      'legacy zero-debt evidence needs no relevance exemption');
    assert.equal(packet.reviewThreads[0].isResolved, false);
  }
});

test('canary packet provenance must match its row even with zero review debt', () => {
  const { compactSyncFindingEvidence } = require('../consumer_sync/sync_pr_merge_contract');
  for (const count of [0, 1]) {
    const packet = findingPacket();
    if (count === 0) {
      packet.activeReviewThreadCount = 0;
      packet.reviewThreads = [];
      packet.comments = [];
      packet.handoffs = [];
    }
    const row = { repo: packet.binding.repository, pr: packet.binding.pr,
      head_sha: packet.binding.head_sha, source_commit: packet.binding.source_commit,
      plan_id: packet.binding.plan_id, delivery_generation: packet.binding.delivery_generation,
      required_check_state: 'success', active_review_thread_count: count };
    for (const evidence of [packet, compactSyncFindingEvidence(packet)]) {
      const original = { ...row, review_disposition: evidence };
      assert.equal(validateCanaryEvidence([original], [row.repo]).ok, true);
      for (const key of Object.keys(packet.binding)) {
        for (const change of ['replace', 'delete']) {
          const replayed = structuredClone(original);
          if (change === 'delete') delete replayed.review_disposition.binding[key];
          else replayed.review_disposition.binding[key] = key === 'pr' ? row.pr + 1 : 'other';
          const result = validateCanaryEvidence([replayed], [row.repo]);
          assert.equal(result.ok, false, `${count} active: ${change} packet ${key}`);
          assert.ok(result.errors.includes(`active_review_debt:${row.repo}`));
        }
      }
      for (const binding of [undefined, null, {}]) {
        assert.equal(validateCanaryEvidence([{ ...original,
          review_disposition: { ...evidence, binding } }], [row.repo]).ok, false,
        `${count} active: missing packet identity`);
      }
      for (const [key, value] of Object.entries({ repository: 'invalid', pr: -1,
        head_sha: 'short', source_commit: '', plan_id: '', delivery_generation: '' })) {
        const invalid = { ...original, [key === 'repository' ? 'repo' : key]: value,
          review_disposition: { ...evidence, binding: { ...evidence.binding, [key]: value } } };
        assert.equal(validateCanaryEvidence([invalid], [invalid.repo]).ok, false,
          `${count} active: matching but incomplete ${key}`);
      }
    }
    assert.equal(packet.reviewThreads.length, count);
  }
});


test('refreshedSourceRepin re-pins only a canary-phase candidate produced by a successful Maint 68 run', () => {
  const refreshed = 'c'.repeat(40);
  const expected = 'e'.repeat(40);
  const metadata = { plan_id: 'sha256:' + 'a'.repeat(64), plan_scope: 'full', source_commit: refreshed,
    source_sha: refreshed, sync_phase: 'canary', consumer_repo: 'stranske/Ready' };
  const deliveryRecord = { plan_id: metadata.plan_id, source_commit: refreshed };
  const errors = ['metadata_source_commit_mismatch', 'metadata_source_sha_mismatch', 'delivery_source_commit_mismatch'];
  const run = (overrides = {}) => ({ id: 7, status: 'completed', conclusion: 'success', head_branch: 'main',
    display_title: `Maint 68 canary full source=${refreshed} candidates=* dry=false`, ...overrides });
  const base = { metadata, deliveryRecord, identityErrors: errors, expectedPlanId: metadata.plan_id,
    expectedPlanScope: 'full', expectedScopeBaseSha: '', expectedSourceCommit: expected,
    repository: 'stranske/Ready', branch: 'sync/workflows-candidate', refreshRuns: [run()], defaultBranch: 'main' };
  assert.deepEqual(refreshedSourceRepin(base), { plan_id: metadata.plan_id, plan_scope: 'full', scope_base_sha: '',
    source_commit: refreshed, repinned_from: expected, refresh_run_id: 7 });
  // a promoted delivery PR is never re-pinned by a canary run
  assert.equal(refreshedSourceRepin({ ...base, branch: 'sync/workflows-delivery' }), null);
  assert.equal(refreshedSourceRepin({ ...base, branch: 'refs/heads/sync/workflows-delivery' }), null);
  // a candidate outside the canary phase is not
  assert.equal(refreshedSourceRepin({ ...base, metadata: { ...metadata, sync_phase: 'promote' } }), null);
  // any identity error beyond the three source fields keeps the block
  assert.equal(refreshedSourceRepin({ ...base, identityErrors: [...errors, 'metadata_plan_id_mismatch'] }), null);
  // an inconsistent candidate (record disagrees with metadata) keeps the block
  assert.equal(refreshedSourceRepin({ ...base, deliveryRecord: { ...deliveryRecord, source_commit: 'f'.repeat(40) } }), null);
  // the producing run must be successful, on the source default branch, and cover this consumer
  assert.equal(refreshedSourceRepin({ ...base, refreshRuns: [run({ conclusion: 'failure' })] }), null);
  assert.equal(refreshedSourceRepin({ ...base, refreshRuns: [run({ head_branch: 'master' })] }), null);
  assert.equal(refreshedSourceRepin({ ...base, refreshRuns: [run({ display_title: `Maint 68 canary full source=${refreshed} candidates=stranske/trip-planner dry=false` })] }), null);
  assert.equal(refreshedSourceRepin({ ...base, defaultBranch: 'master', refreshRuns: [run({ head_branch: 'master' })] }).refresh_run_id, 7);
});

test('Maint71 falls back to paginated GraphQL on exhausted REST without changing PR identity', async () => {
  const calls = [];
  const node = (number, state = 'OPEN') => ({
    id: `PR_${number}`, number, title: 'sync', body: 'bound plan', url: `https://github.com/o/r/pull/${number}`,
    state, isDraft: false, headRefName: 'sync/workflows-candidate', headRefOid: 'a'.repeat(40),
    baseRefName: 'main', baseRefOid: 'b'.repeat(40), author: {login:'stranske'},
    repository: {nameWithOwner:'stranske/Ready',name:'Ready',owner:{login:'stranske'}},
    headRepository: {nameWithOwner:'stranske/Ready',name:'Ready',owner:{login:'stranske'}},
    labels: {pageInfo:{hasNextPage:false},nodes:[{name:'sync:delivery-staging'}]},
  });
  const client = {
    rest:{pulls:{list(){}}},
    paginate: async () => {throw Object.assign(new Error('API rate limit exceeded'), {
      status:403, response:{headers:{'x-ratelimit-remaining':'0'}}});},
    graphql: async (_q, vars) => {
      calls.push(vars);
      const nodes = vars.states[0] === 'OPEN' ? [node(vars.after ? 2 : 1)] : [node(3,'MERGED')];
      return {repository:{pullRequests:{nodes,pageInfo:{hasNextPage:vars.states[0]==='OPEN' && !vars.after,endCursor:'page2'}}}};
    },
  };
  const resources = [];
  const result = await listMaint71PullRequests({owner:'stranske',repo:'Ready',includeClosed:true,
    withRetry:async (fn, options) => {resources.push(options?.rateResource);return fn(client);}});
  assert.deepEqual(result.open.map(p=>p.number),[1,2]);
  assert.equal(result.closed.length,2);
  assert.equal(result.open[0].head.sha,'a'.repeat(40));
  assert.equal(result.open[0].user.login,'stranske');
  assert.equal(result.open[0].labels[0].name,'sync:delivery-staging');
  assert.equal(result.closed[0].state,'closed');
  assert.deepEqual(resources.slice(1),['graphql','graphql','graphql','graphql']);
  assert.deepEqual(calls.slice(2).map(v=>v.head),['sync/workflows-candidate','sync/workflows-delivery']);
});

test('Maint71 does not disguise REST permission errors as rate-limit fallback', async () => {
  let graphqlCalled=false;
  const client={rest:{pulls:{list(){}}},paginate:async()=>{throw Object.assign(new Error('Forbidden'),{status:403});},
    graphql:async()=>{graphqlCalled=true;}};
  await assert.rejects(listMaint71PullRequests({owner:'stranske',repo:'Ready',withRetry:fn=>fn(client)}),/Forbidden/);
  assert.equal(graphqlCalled,false);
});

test('Maint71 excludes secondary 429 and preserves primary identity when GraphQL also fails', async () => {
  let calls=0;
  const primary=Object.assign(new Error('API rate limit exceeded'),{status:403,response:{headers:{'x-ratelimit-remaining':'0'}}});
  const client={rest:{pulls:{list(){}}},paginate:async()=>{throw primary;},
    graphql:async()=>{calls++;throw new Error('secondary rate limit');}};
  await assert.rejects(listMaint71PullRequests({owner:'stranske',repo:'Ready',withRetry:fn=>fn(client)}),
    error=>error===primary && error.message==='API rate limit exceeded' && error.graphqlFallbackError==='secondary rate limit');
  assert.equal(calls,1);
  calls=0;
  client.paginate=async()=>{throw Object.assign(new Error('secondary rate limit'),{status:429});};
  await assert.rejects(listMaint71PullRequests({owner:'stranske',repo:'Ready',withRetry:fn=>fn(client)}));
  assert.equal(calls,0);
  client.paginate=async()=>{throw Object.assign(new Error('API rate limit exceeded'),{status:429,response:{headers:{'x-ratelimit-remaining':'0'}}});};
  await assert.rejects(listMaint71PullRequests({owner:'stranske',repo:'Ready',withRetry:fn=>fn(client)}));
  assert.equal(calls,1);
});

test('Maint71 rejects incomplete GraphQL inventories and skips foreign closed heads', async () => {
  const primary=()=>Object.assign(new Error('API rate limit exceeded'),{status:403,response:{headers:{'x-ratelimit-remaining':'0'}}});
  const pr={number:1,author:{login:'stranske'},labels:{pageInfo:{hasNextPage:false},nodes:[]},headRepositoryOwner:{login:'stranske'}};
  for(const broken of [{...pr,author:null},{...pr,labels:{pageInfo:{hasNextPage:true},nodes:[]}}]){
    let calls=0;
    const client={rest:{pulls:{list(){}}},paginate:async()=>{throw primary();},graphql:async()=>{calls++;return {repository:{pullRequests:{nodes:[broken],pageInfo:{hasNextPage:false}}}};}};
    await assert.rejects(listMaint71PullRequests({owner:'stranske',repo:'Ready',withRetry:fn=>fn(client)}));
    assert.equal(calls,1);
  }
  let calls=0;
  const client={rest:{pulls:{list(){}}},paginate:async()=>{throw primary();},graphql:async(_q,v)=>{
    calls++;
    if(v.states[0]==='OPEN')return {repository:{pullRequests:{nodes:[],pageInfo:{hasNextPage:false}}}};
    const node={...pr,headRepositoryOwner:{login:v.after?'stranske':'fork-owner'}};
    return {repository:{pullRequests:{nodes:[node],pageInfo:{hasNextPage:!v.after,endCursor:'next'}}}};
  }};
  const result=await listMaint71PullRequests({owner:'stranske',repo:'Ready',includeClosed:true,withRetry:fn=>fn(client)});
  assert.equal(result.closed.length,2);
  assert.equal(calls,5);
  calls=0;
  client.graphql=async()=>{calls++;return {repository:{pullRequests:{nodes:[pr],pageInfo:{hasNextPage:true,endCursor:'same'}}}};};
  await assert.rejects(listMaint71PullRequests({owner:'stranske',repo:'Ready',withRetry:fn=>fn(client)}));
  assert.equal(calls,2);
});

test('noChangeCarriesToHead carries a no-change verdict only across commits that touch no plan-managed path', () => {
  const { noChangeCarriesToHead, NO_CHANGE_CARRY_MAX_FILES } = require('../consumer_sync/sync_pr_merge_contract');
  const from = '8596b89df6b24f799915832aabc1ef444e3340c6';
  const to = 'c9f120cce4444fd0a71f912b11bbf3e408cd7cf9';
  const managed = { paths: ['.github/workflows/pr-00-gate.yml', '.gitignore', 'tools/requirements-llm.txt'],
    directories: ['scripts/runner_lib', '.github/actions/setup-api-client/'] };
  const compare = (files, extra = {}) => ({ status: 'ahead', merge_base_commit: { sha: from }, files, ...extra });
  // The live Orchestrator move of 2026-11-11: four unmanaged files.
  const live = compare(['.verify-floor.json', 'ARCHITECTURE.md', 'src/experiment_producer.py',
    'tests/test_experiment_producer.py'].map(filename => ({ filename })));
  assert.deepEqual(noChangeCarriesToHead({ comparison: live, managed, fromSha: from, toSha: to }),
    { ok: true, reason: 'no_managed_path_changed', files_checked: 4 });
  const refuse = (comparison, reason, m = managed) =>
    assert.equal(noChangeCarriesToHead({ comparison, managed: m, fromSha: from, toSha: to }).reason, reason);
  refuse(compare([{ filename: '.gitignore' }]), 'managed_path_changed:.gitignore');
  refuse(compare([{ filename: 'scripts/runner_lib/x.py' }]), 'managed_path_changed:scripts/runner_lib/x.py');
  refuse(compare([{ filename: '.github/actions/setup-api-client/action.yml' }]),
    'managed_path_changed:.github/actions/setup-api-client/action.yml');
  refuse(compare([{ filename: 'scripts/runner_lib' }]), 'managed_path_changed:scripts/runner_lib');
  refuse(compare([{ filename: 'new.txt', previous_filename: 'tools/requirements-llm.txt' }]),
    'managed_path_changed:tools/requirements-llm.txt');
  assert.equal(noChangeCarriesToHead({ comparison: compare([{ filename: 'scripts/runner_lib_other.py' }]),
    managed, fromSha: from, toSha: to }).ok, true);           // a sibling prefix is not inside the directory
  refuse(compare([], { status: 'diverged' }), 'history_diverged');
  refuse(compare([], { status: 'behind' }), 'history_behind');
  refuse(compare([], { merge_base_commit: { sha: 'f'.repeat(40) } }), 'merge_base_mismatch');
  refuse(compare(Array.from({ length: NO_CHANGE_CARRY_MAX_FILES }, (_, i) => ({ filename: `f${i}` }))),
    'diff_unbounded');
  refuse(compare(undefined), 'diff_unbounded');
  refuse(live, 'plan_paths_unavailable', null);
  refuse(null, 'history_unknown');
  assert.equal(noChangeCarriesToHead({ comparison: live, managed, fromSha: 'short', toSha: to }).reason, 'head_invalid');
});

test('unscoped and branch-scoped selection preserves distinct stable branches and unrelated plans while restoring dev-tool legacy cleanup', () => {
  const repository = 'stranske/Portable-Alpha-Extension-Model';
  const planA = `sha256:${'a'.repeat(64)}`;
  const planB = `sha256:${'b'.repeat(64)}`;
  const now = '2026-11-18T12:00:00Z';
  const leasedPr = (number, branch, planId, createdAt) => ({
    ...pr(number, branch, createdAt),
    body: '<!-- sync-pr-delivery-record:v1 ' + JSON.stringify({
      schema: 'sync-pr-delivery-record/v1',
      durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
      plan_id: planId, generation: planId.slice(-12), repository,
      desired_tree_hash: `tree-${number}`, source_commit: 'c'.repeat(40),
      lease_expires_at: '2099-11-18T12:00:00Z', predecessor_prs: [], successor_prs: [],
    }) + ' -->',
  });

  // Portable Alpha #2220 delivery (plan A) and #2222 candidate (plan B) in both time orders.
  for (const [deliveryAt, candidateAt, expectedActive] of [
    ['2026-11-18T01:00:00Z', '2026-11-18T02:00:00Z', 2222],
    ['2026-11-18T02:00:00Z', '2026-11-18T01:00:00Z', 2220],
  ]) {
    const pair = [
      leasedPr(2220, 'sync/workflows-delivery', planA, deliveryAt),
      leasedPr(2222, 'sync/workflows-candidate', planB, candidateAt),
    ];
    const activeSel = selectActiveSyncPr(pair, '');
    assert.equal(activeSel.active.number, expectedActive);
    assert.deepEqual(activeSel.stale, []);
    const mergeSel = selectMergeEligibleSyncPr(pair, { syncHash: '', now, repository });
    assert.equal(mergeSel.active.number, expectedActive);
    assert.deepEqual(mergeSel.stale, []);
    assert.equal(mergeSel.eligibility.eligible, true);
  }

  // Distinct stable branches never supersede each other even with the same plan or explicit branch selector.
  const samePlanPair = [
    leasedPr(2220, 'sync/workflows-delivery', planA, '2026-11-18T01:00:00Z'),
    leasedPr(2222, 'sync/workflows-candidate', planA, '2026-11-18T02:00:00Z'),
  ];
  for (const syncHash of ['', 'candidate', 'delivery']) {
    assert.deepEqual(selectActiveSyncPr(samePlanPair, syncHash).stale, []);
    assert.deepEqual(
      selectMergeEligibleSyncPr(samePlanPair, { syncHash, now, repository, planId: syncHash ? planA : '' }).stale,
      [],
    );
  }

  // Unrelated plans and mixed/unleased workflows-sync PRs never infer ownership from age alone.
  const oldPlanA = leasedPr(2210, 'sync/workflows-old-a', planA, '2026-11-18T01:00:00Z');
  const newPlanB = leasedPr(2211, 'sync/workflows-new-b', planB, '2026-11-18T02:00:00Z');
  const unleasedOld = pr(2212, 'sync/workflows-unleased-old', '2026-11-18T00:30:00Z');
  const unleasedNew = pr(2213, 'sync/workflows-unleased-new', '2026-11-18T03:00:00Z');
  assert.deepEqual(selectActiveSyncPr([oldPlanA, newPlanB], '').stale, []);
  assert.deepEqual(selectMergeEligibleSyncPr([oldPlanA, newPlanB], { syncHash: '', now, repository }).stale, []);
  assert.deepEqual(selectActiveSyncPr([unleasedOld, newPlanB], '').stale, []);
  assert.deepEqual(selectActiveSyncPr([oldPlanA, unleasedNew], '').stale, []);
  const unleasedSel = selectMergeEligibleSyncPr([unleasedOld, unleasedNew], { syncHash: '', now, repository });
  assert.equal(unleasedSel.eligibility.reason, 'missing_delivery_record');
  assert.deepEqual(unleasedSel.stale, []);

  // Scoped plan mismatch and same-plan legacy supersession while preserving another stable branch.
  const deliveryA = leasedPr(2220, 'sync/workflows-delivery', planA, '2026-11-18T01:00:00Z');
  const candidateB = leasedPr(2222, 'sync/workflows-candidate', planB, '2026-11-18T02:00:00Z');
  const legacyB = leasedPr(2219, 'sync/workflows-legacy-b', planB, '2026-11-18T00:45:00Z');
  const foreign = selectMergeEligibleSyncPr([deliveryA, candidateB], { syncHash: 'candidate', planId: planA, now, repository });
  assert.equal(foreign.foreignPlan, true);
  assert.equal(foreign.eligibility.reason, 'plan_mismatch');
  assert.deepEqual(foreign.stale, []);
  for (const opts of [{ syncHash: '', now, repository }, { syncHash: 'candidate', planId: planB, now, repository }]) {
    const sel = selectMergeEligibleSyncPr([legacyB, deliveryA, candidateB], opts);
    assert.equal(sel.active.number, 2222);
    assert.deepEqual(sel.stale.map((item) => item.number), [2219]);
  }

  // Dev-tool lane retains prior unscoped stale cleanup for both recordless legacy and tracked rows
  // without touching tracked stable candidate/delivery branches or explicit plan-scoped runs.
  const devLegacy1 = pr(1, 'deps/sync-dev-versions-old', '2026-11-18T01:00:00Z');
  const devLegacy2 = pr(2, 'deps/sync-dev-versions-new', '2026-11-18T02:00:00Z');
  const devLegacyUnscoped = selectMergeEligibleSyncPr([devLegacy1, devLegacy2]);
  assert.equal(devLegacyUnscoped.eligibility.reason, 'missing_delivery_record');
  assert.deepEqual(devLegacyUnscoped.stale.map((item) => item.number), [1]);
  assert.deepEqual(
    selectMergeEligibleSyncPr([devLegacy1, candidateB, devLegacy2]).stale.map((item) => item.number),
    [1],
  );
  assert.deepEqual(
    selectMergeEligibleSyncPr([devLegacy1, devLegacy2], { syncHash: 'dev-tool', planId: 'dev-tool-new' }).stale,
    [],
  );
  const devTracked1 = leasedPr(3001, 'deps/sync-dev-versions-a', 'dev-tool-old', '2026-11-18T01:00:00Z');
  const devTracked2 = leasedPr(3002, 'deps/sync-dev-versions-b', 'dev-tool-new', '2026-11-18T02:00:00Z');
  assert.deepEqual(
    selectMergeEligibleSyncPr([devTracked1, devTracked2], { syncHash: 'dev-tool', now, repository }).stale.map((item) => item.number),
    [3001],
  );
  assert.deepEqual(
    selectMergeEligibleSyncPr([devTracked1, devTracked2], { syncHash: 'dev-tool', planId: 'dev-tool-new', now, repository }).stale,
    [],
  );
});

test('maint71 scheduled unscoped execution preserves Portable Alpha delivery/candidate in either order and supersedes same-plan legacy attempts', async (t) => {
  const fixedNow = '2026-11-18T12:00:00Z';
  const [t0, t1, t2] = ['2026-11-18T11:25:00Z', '2026-11-18T11:35:00Z', '2026-11-18T11:45:00Z'];
  t.mock.timers.enable({ apis: ['Date'], now: Date.parse(fixedNow) });
  t.mock.method(require('../github-api-with-retry'), 'createTokenAwareRetry', async () => null);

  const repository = 'stranske/Portable-Alpha-Extension-Model';
  const planDelivery = `sha256:${'1'.repeat(64)}`;
  const planCandidate = `sha256:${'2'.repeat(64)}`;
  const sourceDelivery = '3'.repeat(40);
  const sourceCandidate = '4'.repeat(40);
  const envKeys = [
    'REGISTERED_REPOS_INPUT', 'REPOS_INPUT', 'CLEANUP_BRANCHES_INPUT', 'DRY_RUN_INPUT',
    'AUTO_MERGE_INPUT', 'ACTIVE_SYNC_HASH_INPUT', 'SYNC_HASH_INPUT', 'EXPECTED_PLAN_ID_INPUT',
    'EXPECTED_PLAN_SCOPE_INPUT', 'EXPECTED_SCOPE_BASE_SHA_INPUT', 'EXPECTED_SOURCE_COMMIT_INPUT',
    'OWNER_PR_PAT', 'CONSUMER_SYNC_CANARIES_PATH', 'TRUSTED_SYNC_ACTORS', 'SYNC_PR_MERGE_REPORT_JSON',
  ];

  const makeSyncPr = ({ number, branch, planId, sourceCommit, headSha, treeSha, phase, createdAt }) => ({
    number, title: `chore: sync ${phase} (${number})`,
    body: `<!-- workflows-consumer-sync:v1 ${JSON.stringify({
      schema: 'workflows-consumer-sync-pr/v1', consumer_repo: repository,
      plan_id: planId, plan_scope: 'full', scope_base_sha: '',
      source_commit: sourceCommit, source_sha: sourceCommit,
      template_hash: planId.slice(-12), sync_phase: phase, sync_branch: branch,
    })} -->\n<!-- sync-pr-delivery-record:v1 ${JSON.stringify({
      schema: 'sync-pr-delivery-record/v1',
      durable_issue_url: 'https://github.com/stranske/Workflows/issues/1836',
      plan_id: planId, generation: planId.slice(-12), repository,
      desired_tree_hash: treeSha, source_commit: sourceCommit,
      head_observed_sha: headSha, head_observed_at: createdAt,
      lease_expires_at: '2099-11-21T00:00:00Z', predecessor_prs: [], successor_prs: [],
      delivery_state: 'reviewing', review_started_at: createdAt,
    })} -->`,
    created_at: createdAt, updated_at: createdAt, state: 'open', draft: false,
    mergeable: true, mergeable_state: 'clean',
    base: { ref: 'main', repo: { default_branch: 'main' } },
    head: { ref: branch, sha: headSha }, user: { login: 'stranske' },
    _commit: {
      sha: headSha, tree: { sha: treeSha }, verification: { verified: true, reason: 'valid' },
      message: `Consumer-sync plan ID: ${planId}\nPlan scope: full\nScope base SHA: full\nSource commit: ${sourceCommit}`,
    },
  });

  const runScheduled = async (name, openPrs, activePrNumber) => {
    const originalCwd = process.cwd();
    const originalEnv = Object.fromEntries(envKeys.map((k) => [k, process.env[k]]));
    const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), `maint71-sched-${name}-`));
    const reportPath = path.join(tempDir, 'artifacts', 'merge-report.json');
    const canaryConfig = { canaries: [{ repo: repository }] };
    const canaryConfigPath = path.join(tempDir, 'consumer-sync-canaries.json');
    fs.writeFileSync(canaryConfigPath, JSON.stringify(canaryConfig));

    const prsByNumber = new Map(openPrs.map((item) => [item.number, item]));
    const commitsBySha = new Map(openPrs.map((item) => [item.head.sha, item._commit]));
    const closedPrs = [], deletedRefs = [], merges = [], restages = [], failures = [];
    const github = {
      paginate: async (method, params) => {
        if (method === github.rest.pulls.list) return params.state === 'open' ? openPrs : [];
        if (method === github.rest.repos.listBranches) return openPrs.map((item) => ({ name: item.head.ref }));
        if (method === github.rest.checks.listForRef) return [{ name: 'Gate / gate', status: 'completed', conclusion: 'success' }];
        return [];
      },
      graphql: async (query) => String(query).includes('search(')
        ? { search: { pageInfo: { hasNextPage: false }, nodes: [] } }
        : {
          repository: {
            pullRequest: {
              reviewThreads: {
                pageInfo: { hasNextPage: false },
                nodes: [{
                  id: `PRRT_active_${activePrNumber}`, path: 'consumer-owned.js',
                  isResolved: false, isOutdated: false,
                  comments: {
                    pageInfo: { hasNextPage: false },
                    nodes: [{
                      id: `PRRC_${activePrNumber}`, body: 'Review finding requiring resolution.',
                      updatedAt: t2, url: `https://github.com/${repository}/pull/${activePrNumber}#discussion_r1`,
                      path: 'consumer-owned.js', author: { login: 'stranske' },
                    }],
                  },
                }],
              },
            },
          },
        },
      rest: {
        users: { getAuthenticated: async () => ({ data: { login: 'stranske' } }) },
        actions: {
          listWorkflowRuns: async () => ({ data: { workflow_runs: [] } }),
          createWorkflowDispatch: async () => ({ status: 204 }),
        },
        pulls: {
          list: async (params = {}) => ({ data: params.state === 'open' && params.repo === 'Portable-Alpha-Extension-Model' ? openPrs : [] }),
          get: async ({ pull_number }) => ({ data: prsByNumber.get(pull_number) }),
          update: async (args) => {
            const target = prsByNumber.get(args.pull_number);
            if (args.state === 'closed') {
              closedPrs.push(args.pull_number);
              return { data: { number: target.number, state: 'closed', head: { sha: target.head.sha } } };
            }
            restages.push(args.pull_number);
            if (args.body) target.body = args.body;
            return { data: target };
          },
          merge: async (args) => { merges.push(args); return { data: {} }; },
        },
        issues: { listComments: async () => ({ data: [] }), addLabels: async () => {}, removeLabel: async () => {} },
        checks: { listForRef: () => {} },
        git: {
          getCommit: async ({ commit_sha }) => ({ data: commitsBySha.get(commit_sha) }),
          deleteRef: async ({ ref }) => { deletedRefs.push(ref); return {}; },
        },
        repos: {
          listBranches: () => {},
          getCommit: async ({ ref }) => ({ data: { sha: ref, commit: { committer: { date: t2 } } } }),
          getContent: async ({ path: filePath }) => filePath === 'config/consumer_sync_canaries.json'
            ? { data: { content: Buffer.from(JSON.stringify(canaryConfig)).toString('base64') } }
            : consumerDeclarationAbsent(),
          getBranchProtection: async () => ({ data: { required_status_checks: { contexts: ['Gate / gate'], checks: [] } } }),
          getCombinedStatusForRef: async () => ({ data: { statuses: [] } }),
          createDispatchEvent: async () => ({}),
        },
      },
    };
    const core = {
      notice: () => {}, warning: () => {}, setFailed: (message) => failures.push(message),
      summary: { addRaw: () => ({ write: async () => {} }) },
    };

    try {
      process.chdir(tempDir);
      Object.assign(process.env, {
        REGISTERED_REPOS_INPUT: repository, REPOS_INPUT: repository,
        CLEANUP_BRANCHES_INPUT: 'true', DRY_RUN_INPUT: 'false', AUTO_MERGE_INPUT: 'true',
        ACTIVE_SYNC_HASH_INPUT: '', SYNC_HASH_INPUT: '', EXPECTED_PLAN_ID_INPUT: '',
        EXPECTED_PLAN_SCOPE_INPUT: '', EXPECTED_SCOPE_BASE_SHA_INPUT: '', EXPECTED_SOURCE_COMMIT_INPUT: '',
        OWNER_PR_PAT: 'test-owner-token', CONSUMER_SYNC_CANARIES_PATH: canaryConfigPath,
        TRUSTED_SYNC_ACTORS: 'stranske', SYNC_PR_MERGE_REPORT_JSON: reportPath,
      });
      await run({
        github, core,
        context: {
          eventName: 'schedule', repo: { owner: 'stranske', repo: 'Workflows' },
          payload: {}, runId: 710, runNumber: 710, workflow: 'Merge Sync PRs',
          ref: 'refs/heads/main', sha: sourceCandidate,
        },
      });
      return {
        report: JSON.parse(fs.readFileSync(reportPath, 'utf8')),
        closedPrs, deletedRefs, merges, restages, failures,
      };
    } finally {
      process.chdir(originalCwd);
      for (const [k, v] of Object.entries(originalEnv)) {
        if (v === undefined) delete process.env[k];
        else process.env[k] = v;
      }
      fs.rmSync(tempDir, { recursive: true, force: true });
    }
  };

  const deliveryOlder = await runScheduled('delivery-older', [
    makeSyncPr({ number: 2220, branch: 'sync/workflows-delivery', planId: planDelivery, sourceCommit: sourceDelivery, headSha: '5'.repeat(40), treeSha: '7'.repeat(40), phase: 'promote', createdAt: t1 }),
    makeSyncPr({ number: 2222, branch: 'sync/workflows-candidate', planId: planCandidate, sourceCommit: sourceCandidate, headSha: '6'.repeat(40), treeSha: '8'.repeat(40), phase: 'canary', createdAt: t2 }),
  ], 2222);
  assert.deepEqual([deliveryOlder.closedPrs, deliveryOlder.deletedRefs, deliveryOlder.merges, deliveryOlder.failures], [[], [], [], []]);
  assert.equal(deliveryOlder.report.summary.stale_closed, 0);
  assert.equal(deliveryOlder.report.summary.merged, 0);
  assert.equal(deliveryOlder.report.canary_refresh.review_blocked, 1);
  assert.deepEqual(deliveryOlder.report.canary_refresh.held_plans, [planCandidate]);
  assert.deepEqual(
    deliveryOlder.report.results.map(({ pr: num, status, refresh_reason }) => ({ pr: num, status, refresh_reason })),
    [{ pr: 2222, status: 'stable_base_refresh_required', refresh_reason: 'review_blocked' }],
  );

  const candidateOlder = await runScheduled('candidate-older', [
    makeSyncPr({ number: 2220, branch: 'sync/workflows-delivery', planId: planDelivery, sourceCommit: sourceDelivery, headSha: '5'.repeat(40), treeSha: '7'.repeat(40), phase: 'promote', createdAt: t2 }),
    makeSyncPr({ number: 2222, branch: 'sync/workflows-candidate', planId: planCandidate, sourceCommit: sourceCandidate, headSha: '6'.repeat(40), treeSha: '8'.repeat(40), phase: 'canary', createdAt: t1 }),
  ], 2220);
  assert.deepEqual([candidateOlder.closedPrs, candidateOlder.deletedRefs, candidateOlder.merges, candidateOlder.restages, candidateOlder.failures], [[], [], [], [], []]);
  assert.equal(candidateOlder.report.summary.stale_closed, 0);
  assert.equal(candidateOlder.report.summary.merged, 0);
  assert.equal(candidateOlder.report.summary.review_blocked, 1);
  assert.deepEqual(
    candidateOlder.report.results.map(({ pr: num, status }) => ({ pr: num, status })),
    [{ pr: 2220, status: 'review_blocked' }],
  );

  const supersede = await runScheduled('same-plan-supersession', [
    makeSyncPr({ number: 2219, branch: 'sync/workflows-legacy-attempt', planId: planCandidate, sourceCommit: sourceCandidate, headSha: '9'.repeat(40), treeSha: '8'.repeat(40), phase: 'canary', createdAt: t0 }),
    makeSyncPr({ number: 2220, branch: 'sync/workflows-delivery', planId: planDelivery, sourceCommit: sourceDelivery, headSha: '5'.repeat(40), treeSha: '7'.repeat(40), phase: 'promote', createdAt: t1 }),
    makeSyncPr({ number: 2222, branch: 'sync/workflows-candidate', planId: planCandidate, sourceCommit: sourceCandidate, headSha: '6'.repeat(40), treeSha: '8'.repeat(40), phase: 'canary', createdAt: t2 }),
  ], 2222);
  assert.deepEqual(supersede.closedPrs, [2219]);
  assert.deepEqual(supersede.deletedRefs, ['heads/sync/workflows-legacy-attempt']);
  assert.deepEqual([supersede.merges, supersede.failures], [[], []]);
  assert.equal(supersede.report.summary.stale_closed, 1);
  assert.equal(supersede.report.summary.merged, 0);
  assert.equal(supersede.report.canary_refresh.review_blocked, 1);
  assert.deepEqual(
    supersede.report.results.map(({ pr: num, status, refresh_reason }) => ({ pr: num, status, refresh_reason })),
    [
      { pr: 2219, status: 'stale_closed', refresh_reason: undefined },
      { pr: 2222, status: 'stable_base_refresh_required', refresh_reason: 'review_blocked' },
    ],
  );
});
