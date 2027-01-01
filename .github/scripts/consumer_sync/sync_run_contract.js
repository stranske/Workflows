'use strict';

const REPORT_SCHEMA = 'workflows-consumer-sync-run/v1';
const PENDING_UPSTREAM_ISSUE_UPSERTS = 'pending_upstream_issue_upserts.json';
const CANARY_EVIDENCE_SCHEMA = 'workflows.consumer-sync-canary-evidence/v1';
const NO_CHANGE_EVIDENCE_SCHEMA = 'workflows.consumer-sync-no-change-evidence/v1';

function buildNoChangeEvidenceDocument({
  results = [],
  expectedRepositories = [],
  planId = '',
  planScope = '',
  scopeBaseSha = '',
  sourceCommit = '',
  evidenceSource,
  errorPrefix,
  schema,
} = {}) {
  const expected = new Set(
    (expectedRepositories || []).map((repo) => String(repo || '').trim()).filter(Boolean),
  );
  const rows = [];
  const errors = [];
  const seen = new Set();
  const normalizedPlanId = String(planId || '').trim();
  const normalizedPlanScope = String(planScope || '').trim() || 'full';
  const normalizedScopeBaseSha = String(scopeBaseSha || '').trim().toLowerCase();
  const normalizedSourceCommit = String(sourceCommit || '').trim().toLowerCase();
  const shaPattern = /^[0-9a-f]{40}$/;
  for (const result of results || []) {
    const repo = String(result?.repo || '').trim();
    if (!expected.has(repo) || result?.status !== 'no_changes') continue;
    if (seen.has(repo)) {
      errors.push(`duplicate_${errorPrefix}:${repo}`);
      continue;
    }
    seen.add(repo);
    const resultPlanId = String(result?.plan_id || '').trim();
    const resultPlanScope = String(result?.plan_scope || '').trim() || 'full';
    const resultScopeBaseSha = String(result?.scope_base_sha || '').trim().toLowerCase();
    const resultSourceCommit = String(result?.source_commit || '').trim().toLowerCase();
    const consumerHeadSha = String(result?.consumer_head_sha || '').trim().toLowerCase();
    if (!normalizedPlanId || resultPlanId !== normalizedPlanId) errors.push(`${errorPrefix}_plan_mismatch:${repo}`);
    if (resultPlanScope !== normalizedPlanScope) errors.push(`${errorPrefix}_scope_mismatch:${repo}`);
    if (resultScopeBaseSha !== normalizedScopeBaseSha) errors.push(`${errorPrefix}_scope_base_mismatch:${repo}`);
    if (!normalizedSourceCommit || resultSourceCommit !== normalizedSourceCommit) errors.push(`${errorPrefix}_source_mismatch:${repo}`);
    if (!shaPattern.test(consumerHeadSha)) errors.push(`${errorPrefix}_head_invalid:${repo}`);
    const row = {
      repo,
      plan_id: resultPlanId,
      plan_scope: resultPlanScope,
      scope_base_sha: resultScopeBaseSha,
      source_commit: resultSourceCommit,
      head_sha: consumerHeadSha,
      evidence_source: evidenceSource,
      required_check_state: evidenceSource === 'no-change-delivery'
        ? 'not-applicable'
        : 'success',
      active_review_thread_count: 0,
    };
    if (evidenceSource === 'no-change-delivery') {
      row.delivery_validation_state = 'exact-tree-no-change';
    }
    rows.push(row);
  }
  return {
    ok: errors.length === 0,
    errors,
    evidence: { schema, version: 1, results: rows },
  };
}

function buildNoChangeEvidence({
  results = [],
  expectedRepositories = [],
  planId = '',
  planScope = '',
  scopeBaseSha = '',
  sourceCommit = '',
  evidenceSource = 'no-change-delivery',
} = {}) {
  return buildNoChangeEvidenceDocument({
    results,
    expectedRepositories,
    planId,
    planScope,
    scopeBaseSha,
    sourceCommit,
    evidenceSource,
    errorPrefix: 'no_change_delivery',
    schema: NO_CHANGE_EVIDENCE_SCHEMA,
  });
}

function mergeCampaignNoChangeEvidence(canaryRows = [], deliveryEvidence = {}) {
  const byRepo = new Map();
  for (const row of deliveryEvidence.results || []) {
    const repo = String(row?.repo || '').trim();
    if (repo) byRepo.set(repo, row);
  }
  for (const row of canaryRows || []) {
    const repo = String(row?.repo || '').trim();
    if (repo) byRepo.set(repo, row);
  }
  return {
    ...deliveryEvidence,
    results: [...byRepo.values()],
  };
}

function buildNoChangeCanaryEvidence({
  results = [],
  expectedCanaries = [],
  planId = '',
  planScope = '',
  scopeBaseSha = '',
  sourceCommit = '',
} = {}) {
  return buildNoChangeEvidenceDocument({
    results,
    expectedRepositories: expectedCanaries,
    planId,
    planScope,
    scopeBaseSha,
    sourceCommit,
    evidenceSource: 'no-change-canary',
    errorPrefix: 'no_change_canary',
    schema: CANARY_EVIDENCE_SCHEMA,
  });
}

// Rows in the Maint 68 sync PR body table use "| repo | `path` | kept |".
const KEPT_PRODUCT_EDIT_ROW = /\|\s*[^|]+\|\s*`[^`]+`\s*\|\s*kept\s*\|/i;

function keptProductEditsInSyncBody(body) {
  const text = String(body || '');
  if (!text.includes('### Product edits kept or merged')) return [];
  const section = text.split('### Product edits kept or merged')[1] || '';
  const kept = [];
  for (const line of section.split('\n')) {
    if (KEPT_PRODUCT_EDIT_ROW.test(line)) kept.push(line.trim());
    if (line.startsWith('### ') && kept.length) break;
  }
  return kept;
}

const DELIVERED_REPOSITORY_STATUSES = new Set([
  'no_changes',
  'dry_run_changes',
  'existing_pr',
  'refreshed_pr',
  'created_pr',
  'no_committed_changes',
  'product_edit_hold',
]);

function classifyRepositoryOutcomes(results = [], missingResults = []) {
  const delivered = [];
  const failed = [];
  const seenFailed = new Set();
  const noteFailed = (repo) => {
    const key = normalizeRepoName(repo);
    if (!key || seenFailed.has(key)) return;
    seenFailed.add(key);
    failed.push(repo);
  };
  for (const result of results || []) {
    const repo = String(result?.repo || '').trim();
    if (!repo) continue;
    const status = result.status || 'error';
    if (DELIVERED_REPOSITORY_STATUSES.has(status)) {
      delivered.push(repo);
    } else {
      noteFailed(repo);
    }
  }
  for (const repo of missingResults || []) {
    noteFailed(repo);
  }
  return {
    delivered_repositories: delivered,
    failed_repositories: failed,
  };
}

function isConsumerSyncResultArtifactFileName(name) {
  const fileName = String(name || '');
  return fileName.endsWith('.json') && fileName !== PENDING_UPSTREAM_ISSUE_UPSERTS;
}

function loadSyncResultArtifactsFromDir(resultsDir, { fs, path } = {}) {
  const nodeFs = fs || require('node:fs');
  const nodePath = path || require('node:path');
  const dir = String(resultsDir || '');
  if (!dir || !nodeFs.existsSync(dir)) return [];
  return nodeFs.readdirSync(dir)
    .filter(isConsumerSyncResultArtifactFileName)
    .sort()
    .map((name) => JSON.parse(nodeFs.readFileSync(nodePath.join(dir, name), 'utf8')));
}

function summarizeResults(results) {
  const counts = {
    no_changes: 0,
    dry_run_changes: 0,
    existing_pr: 0,
    refreshed_pr: 0,
    created_pr: 0,
    no_committed_changes: 0,
    create_pr_failed: 0,
    sync_failed: 0,
    label_failed: 0,
    // Every pending update withheld by a product edit (#6134); never no-change evidence.
    product_edit_hold: 0,
    error: 0,
  };
  for (const result of results || []) {
    const status = result.status || 'error';
    if (Object.prototype.hasOwnProperty.call(counts, status)) {
      counts[status] += 1;
    } else {
      counts.error += 1;
    }
  }
  return counts;
}

function normalizeRepoName(repo) {
  return typeof repo === 'string' ? repo.trim().toLowerCase() : '';
}

// Targets the run planned to sync that have no result row. A lost result
// artifact must not look the same as "no repositories were due".
function findMissingResults(results, targetRepos) {
  const reported = new Set(
    (results || []).map((result) => normalizeRepoName(result && result.repo)),
  );
  const missing = [];
  const seen = new Set();
  for (const repo of targetRepos || []) {
    const key = normalizeRepoName(repo);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    if (!reported.has(key)) missing.push(repo);
  }
  return missing;
}

function buildSyncRunReport({
  results = [],
  targetRepos = [],
  resultsExpected = true,
  registeredRepos = [],
  templateHash = '',
  dryRun = false,
  force = false,
  run = {},
  generatedAt = new Date().toISOString(),
} = {}) {
  const missingResults = resultsExpected ? findMissingResults(results, targetRepos) : [];
  const outcomes = classifyRepositoryOutcomes(results, missingResults);
  return {
    schema: REPORT_SCHEMA,
    generated_at: generatedAt,
    run,
    inputs: {
      repos: targetRepos,
      registered_repos: registeredRepos,
      template_hash: templateHash,
      expected_branch: templateHash ? `sync/workflows-${templateHash}` : '',
      dry_run: Boolean(dryRun),
      force: Boolean(force),
    },
    summary: summarizeResults(results),
    // When the sync job was skipped on purpose, no results were ever due.
    missing_results: missingResults,
    delivered_repositories: outcomes.delivered_repositories,
    failed_repositories: outcomes.failed_repositories,
    has_delivered_repositories: outcomes.delivered_repositories.length > 0,
    results,
  };
}

function buildMarkdownSummary(report) {
  const inputs = report.inputs || {};
  const summary = report.summary || {};
  const lines = [
    '## Consumer Repo Sync Summary',
    '',
    `Schema: \`${report.schema || REPORT_SCHEMA}\``,
    `Template hash: \`${inputs.template_hash || ''}\``,
    `Expected branch: \`${inputs.expected_branch || ''}\``,
    `Processed repos: ${Array.isArray(inputs.repos) ? inputs.repos.length : 0}`,
    `Dry run: ${inputs.dry_run ? 'true' : 'false'}`,
    `Force: ${inputs.force ? 'true' : 'false'}`,
    '',
    '| Status | Count |',
    '| --- | ---: |',
  ];
  for (const [status, count] of Object.entries(summary)) {
    if (count) {
      lines.push(`| ${status} | ${count} |`);
    }
  }
  const missing = Array.isArray(report.missing_results) ? report.missing_results : [];
  if (missing.length) {
    lines.push('', `### Missing results (${missing.length})`, '');
    for (const repo of missing) {
      lines.push(`- ${repo}`);
    }
  }
  const failed = Array.isArray(report.failed_repositories) ? report.failed_repositories : [];
  if (failed.length) {
    lines.push('', `### Failed repositories (${failed.length})`, '');
    for (const repo of failed) {
      lines.push(`- ${repo}`);
    }
  }
  const delivered = Array.isArray(report.delivered_repositories) ? report.delivered_repositories : [];
  if (delivered.length) {
    lines.push('', `### Delivered repositories (${delivered.length})`, '');
    for (const repo of delivered) {
      lines.push(`- ${repo}`);
    }
  }
  lines.push('', 'Artifact: `consumer-sync-run-report`');
  return `${lines.join('\n')}\n`;
}

module.exports = {
  buildNoChangeEvidence,
  mergeCampaignNoChangeEvidence,
  REPORT_SCHEMA,
  CANARY_EVIDENCE_SCHEMA,
  buildNoChangeCanaryEvidence,
  keptProductEditsInSyncBody,
  DELIVERED_REPOSITORY_STATUSES,
  PENDING_UPSTREAM_ISSUE_UPSERTS,
  isConsumerSyncResultArtifactFileName,
  loadSyncResultArtifactsFromDir,
  classifyRepositoryOutcomes,
  summarizeResults,
  findMissingResults,
  buildSyncRunReport,
  buildMarkdownSummary,
};
