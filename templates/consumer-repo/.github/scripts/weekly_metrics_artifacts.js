const fs = require('fs');

const SELECTION_SCHEMA = 'workflows-weekly-metrics-artifact-selection/v1';
const DEFAULT_LOOKBACK_DAYS = 14;
const DEFAULT_SELECTION_WINDOW_DAYS = 7;
const DEFAULT_MAX_TOTAL = 80;
const DEFAULT_MAX_PER_FAMILY = 20;
const DEFAULT_MAX_SCAN_PAGES = 5;
const DEFAULT_EXACT_NAME_PAGES_PER_NAME = 2;
const DEFAULT_MAX_LISTING_API_CALLS = 60;
const DEFAULT_PER_PAGE = 100;
const DEFAULT_PRIORITY_WORKFLOW_RUNS_PER_SOURCE = 3;
const DEFAULT_PRIORITY_WORKFLOW_ARTIFACT_PAGES_PER_RUN = 2;

const EXACT_METRICS_ARTIFACTS = new Set([
  'keepalive-metrics',
  'agents-autofix-metrics',
  'agents-verifier-metrics',
  'agents-verifier-disposition-metrics',
  'codex-cli-freshness',
  'pr-source-context',
]);

const PREFIXED_METRICS_ARTIFACTS = [
  'issue-optimizer-metrics-',
  'issue-intake-format-metrics-',
  'codex-cli-freshness-',
  'verifier-terminal-disposition-',
  'review-thread-terminal-disposition-',
];

const PATTERNED_METRICS_ARTIFACTS = [
  {
    family: 'bot-comment-auth-coverage-wrapper',
    pattern: /^bot-comment-auth-coverage-wrapper(?:-[A-Za-z0-9][A-Za-z0-9._-]*)?$/,
  },
  {
    family: 'bot-comment-auth-coverage-reusable',
    pattern: /^bot-comment-auth-coverage-reusable(?:-[A-Za-z0-9][A-Za-z0-9._-]*)?$/,
  },
];

// Families this selector reads that no workflow in the fleet uploads (neither
// Workflows' own workflows nor the consumer template). Their zero means "no
// producer", not "no activity" (cohesion review A5c). The weekly-metrics test
// re-derives this list from the workflow files, so it cannot drift silently.
const NO_PRODUCER_FAMILIES = [
  'agents-verifier-disposition-metrics',
  'issue-intake-format-metrics',
  'issue-optimizer-metrics',
];

const PRIORITY_METRICS_FAMILIES = [
  'codex-cli-freshness',
  'verifier-terminal-disposition',
  'review-thread-terminal-disposition',
  'bot-comment-auth-coverage-wrapper',
  'bot-comment-auth-coverage-reusable',
  'pr-source-context',
];

const PRIORITY_WORKFLOW_ARTIFACT_SOURCE_CANDIDATES = [
  {
    workflow_id: 'health-76-codex-cli-freshness.yml',
    families: ['codex-cli-freshness'],
  },
  {
    workflow_id: 'reusable-agents-verifier.yml',
    families: ['verifier-terminal-disposition'],
  },
  {
    workflow_id: 'agents-verify-to-new-pr.yml',
    families: ['verifier-terminal-disposition'],
  },
  {
    workflow_id: 'agents-verify-to-issue-v2.yml',
    families: ['verifier-terminal-disposition'],
  },
  {
    workflow_id: 'agents-bot-comment-handler.yml',
    families: ['review-thread-terminal-disposition', 'bot-comment-auth-coverage-wrapper'],
  },
  {
    workflow_id: 'reusable-bot-comment-handler.yml',
    families: ['review-thread-terminal-disposition', 'bot-comment-auth-coverage-reusable'],
  },
  {
    workflow_id: 'pr-11-ci-smoke.yml',
    families: ['pr-source-context'],
  },
];

function defaultPriorityWorkflowArtifactSources({
  candidates = PRIORITY_WORKFLOW_ARTIFACT_SOURCE_CANDIDATES,
} = {}) {
  return candidates;
}

const PRIORITY_WORKFLOW_ARTIFACT_SOURCES = defaultPriorityWorkflowArtifactSources();

function cleanString(value) {
  if (value === null || value === undefined) return '';
  return String(value).trim();
}

function parsePositiveInt(value, fallback) {
  const parsed = Number.parseInt(cleanString(value), 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

function parseNonNegativeInt(value, fallback) {
  const parsed = Number.parseInt(cleanString(value), 10);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : fallback;
}

function parseDateMs(value) {
  const text = cleanString(value);
  if (!text) return 0;
  const parsed = Date.parse(text);
  return Number.isFinite(parsed) ? parsed : 0;
}

function artifactTimestampMs(artifact = {}) {
  return Math.max(
    parseDateMs(artifact.created_at ?? artifact.createdAt),
    parseDateMs(artifact.updated_at ?? artifact.updatedAt)
  );
}

function artifactFamily(name) {
  const cleaned = cleanString(name);
  if (EXACT_METRICS_ARTIFACTS.has(cleaned)) return cleaned;
  const patterned = PATTERNED_METRICS_ARTIFACTS.find((candidate) =>
    candidate.pattern.test(cleaned)
  );
  if (patterned) return patterned.family;
  const prefix = PREFIXED_METRICS_ARTIFACTS.find((candidate) => cleaned.startsWith(candidate));
  return prefix ? prefix.replace(/-$/, '') : '';
}

function isPrefixListedMetricsArtifact(name) {
  const cleaned = cleanString(name);
  if (EXACT_METRICS_ARTIFACTS.has(cleaned)) return false;
  return Boolean(artifactFamily(cleaned));
}

function normalizeSelectionOptions(options = {}) {
  const nowMs = Number.isFinite(options.now_ms) ? options.now_ms : Date.now();
  const lookbackDays = parsePositiveInt(
    options.lookback_days ?? options.lookbackDays ?? process.env.METRICS_ARTIFACT_LOOKBACK_DAYS,
    DEFAULT_LOOKBACK_DAYS
  );
  const maxTotal = parsePositiveInt(
    options.max_total ?? options.maxTotal ?? process.env.METRICS_ARTIFACT_MAX_TOTAL,
    DEFAULT_MAX_TOTAL
  );
  const maxPerFamily = parsePositiveInt(
    options.max_per_family ?? options.maxPerFamily ?? process.env.METRICS_ARTIFACT_MAX_PER_FAMILY,
    DEFAULT_MAX_PER_FAMILY
  );
  const maxScanPages = parsePositiveInt(
    options.max_scan_pages ?? options.maxScanPages ?? process.env.METRICS_ARTIFACT_MAX_SCAN_PAGES,
    DEFAULT_MAX_SCAN_PAGES
  );
  const perPage = parsePositiveInt(
    options.per_page ?? options.perPage ?? process.env.METRICS_ARTIFACTS_PER_PAGE,
    DEFAULT_PER_PAGE
  );
  const priorityWorkflowRunsPerSource = parseNonNegativeInt(
    options.priority_workflow_runs_per_source ??
      options.priorityWorkflowRunsPerSource ??
      process.env.METRICS_PRIORITY_WORKFLOW_RUNS_PER_SOURCE,
    DEFAULT_PRIORITY_WORKFLOW_RUNS_PER_SOURCE
  );
  const priorityWorkflowArtifactPagesPerRun = parseNonNegativeInt(
    options.priority_workflow_artifact_pages_per_run ??
      options.priorityWorkflowArtifactPagesPerRun ??
      process.env.METRICS_PRIORITY_WORKFLOW_ARTIFACT_PAGES_PER_RUN,
    DEFAULT_PRIORITY_WORKFLOW_ARTIFACT_PAGES_PER_RUN
  );
  const selectionWindowDays = parsePositiveInt(
    options.selection_window_days ??
      options.selectionWindowDays ??
      process.env.METRICS_ARTIFACT_SELECTION_WINDOW_DAYS,
    DEFAULT_SELECTION_WINDOW_DAYS
  );
  const exactNamePagesPerName = parsePositiveInt(
    options.exact_name_pages_per_name ??
      options.exactNamePagesPerName ??
      process.env.METRICS_EXACT_NAME_PAGES_PER_NAME,
    DEFAULT_EXACT_NAME_PAGES_PER_NAME
  );
  const cutoffMs = nowMs - lookbackDays * 24 * 60 * 60 * 1000;
  const selection_window_ms = nowMs - selectionWindowDays * 24 * 60 * 60 * 1000;
  return {
    now_ms: nowMs,
    lookback_days: lookbackDays,
    selection_window_days: selectionWindowDays,
    selection_window_ms,
    max_total: maxTotal,
    max_per_family: maxPerFamily,
    max_scan_pages: maxScanPages,
    exact_name_pages_per_name: exactNamePagesPerName,
    per_page: perPage,
    priority_workflow_runs_per_source: priorityWorkflowRunsPerSource,
    priority_workflow_artifact_pages_per_run: priorityWorkflowArtifactPagesPerRun,
    cutoff_ms: cutoffMs,
  };
}

function positiveTimestampGapsMs(sortedDescTimestamps = []) {
  const gaps = [];
  for (let index = 1; index < sortedDescTimestamps.length; index += 1) {
    const gap =
      sortedDescTimestamps[index - 1] - sortedDescTimestamps[index];
    if (gap > 0) {
      gaps.push(gap);
    }
  }
  return gaps;
}

function medianPositiveTimestampGapMs(sortedDescTimestamps = []) {
  const gaps = positiveTimestampGapsMs(sortedDescTimestamps);
  if (gaps.length === 0) {
    return 0;
  }
  gaps.sort((left, right) => left - right);
  const mid = Math.floor(gaps.length / 2);
  if (gaps.length % 2 === 1) {
    return gaps[mid];
  }
  return Math.floor((gaps[mid - 1] + gaps[mid]) / 2);
}

function computeWindowLastPage({
  firstPageArtifacts = [],
  totalCount,
  perPage,
  selectionWindowMs,
}) {
  const totalPages = Math.max(1, Math.ceil(totalCount / perPage));
  if (totalCount <= 0 || firstPageArtifacts.length === 0) {
    return 1;
  }
  const timestamps = firstPageArtifacts
    .map((item) => artifactTimestampMs(item))
    .filter((ms) => ms > 0);
  if (timestamps.length === 0) {
    return totalPages;
  }
  if (firstPageArtifacts.length < perPage || totalPages === 1) {
    return 1;
  }
  const newestMs = Math.max(...timestamps);
  const oldestMs = Math.min(...timestamps);
  const sortedDesc = [...timestamps].sort((left, right) => right - left);
  const pageSpanMs = Math.max(newestMs - oldestMs, 1);
  const typicalGapMs = medianPositiveTimestampGapMs(sortedDesc);
  const denseSpanMs =
    typicalGapMs > 0
      ? Math.max(typicalGapMs * Math.max(sortedDesc.length - 1, 1), 1)
      : pageSpanMs;
  const spanForEstimate = Math.min(pageSpanMs, denseSpanMs);
  const windowDepthMs = Math.max(newestMs - selectionWindowMs, spanForEstimate);
  const needsDepthEstimate =
    oldestMs > selectionWindowMs ||
    (oldestMs < selectionWindowMs && firstPageArtifacts.length >= perPage);
  if (!needsDepthEstimate) {
    return 1;
  }
  let estimatedPages = Math.ceil(windowDepthMs / spanForEstimate);
  if (oldestMs > selectionWindowMs) {
    estimatedPages = Math.max(
      estimatedPages,
      1 + Math.ceil((oldestMs - selectionWindowMs) / spanForEstimate)
    );
  }
  return Math.min(totalPages, Math.max(1, estimatedPages));
}

function computeEvenPageNumbers(totalCount, perPage, pagesPerName) {
  const pages = [];
  if (totalCount <= 0) {
    pages.push(1);
    return pages;
  }
  const totalPages = Math.max(1, Math.ceil(totalCount / perPage));
  if (totalPages === 1 || pagesPerName <= 1) {
    pages.push(1);
    return pages;
  }
  const cappedPages = Math.min(pagesPerName, totalPages);
  for (let index = 0; index < cappedPages; index += 1) {
    const page = Math.min(
      totalPages,
      Math.max(1, Math.round(1 + (index * (totalPages - 1)) / (cappedPages - 1)))
    );
    if (!pages.includes(page)) pages.push(page);
  }
  return pages.sort((a, b) => a - b);
}

function selectEvenlyDistributed(artifacts, maxCount) {
  if (artifacts.length === 0 || maxCount <= 0) return [];
  if (artifacts.length <= maxCount) return [...artifacts];
  const sorted = [...artifacts].sort((left, right) => {
    if (left.timestamp_ms !== right.timestamp_ms) return left.timestamp_ms - right.timestamp_ms;
    return Number(left.id) - Number(right.id);
  });
  if (maxCount === 1) return [sorted[sorted.length - 1]];
  const picked = [];
  const used = new Set();
  for (let index = 0; index < maxCount; index += 1) {
    const slot = Math.round((index * (sorted.length - 1)) / (maxCount - 1));
    const artifact = sorted[slot];
    const key = String(artifact.id);
    if (used.has(key)) continue;
    used.add(key);
    picked.push(artifact);
  }
  return picked;
}

function familyTimeCoverageIso(artifacts = []) {
  const timestamps = artifacts
    .map((artifact) => Number(artifact.timestamp_ms) || artifactTimestampMs(artifact))
    .filter((value) => value > 0);
  if (timestamps.length === 0) {
    return { earliest_iso: '', latest_iso: '', span_days: 0 };
  }
  const earliestMs = Math.min(...timestamps);
  const latestMs = Math.max(...timestamps);
  const spanDays = (latestMs - earliestMs) / (24 * 60 * 60 * 1000);
  return {
    earliest_iso: new Date(earliestMs).toISOString(),
    latest_iso: new Date(latestMs).toISOString(),
    span_days: spanDays,
  };
}

function normalizeArtifact(raw = {}) {
  const id = raw.id ?? raw.artifact_id ?? raw.artifactId;
  return {
    id,
    name: cleanString(raw.name),
    expired: Boolean(raw.expired),
    created_at: cleanString(raw.created_at ?? raw.createdAt),
    updated_at: cleanString(raw.updated_at ?? raw.updatedAt),
    family: artifactFamily(raw.name),
    timestamp_ms: artifactTimestampMs(raw),
  };
}

function sortedCountObject(counts) {
  return Object.fromEntries(
    [...counts.entries()].sort((a, b) => a[0].localeCompare(b[0]))
  );
}

// A declared no-producer family that did turn up an artifact is reported as
// found, not hidden: that means a producer was added and the list is stale.
function noProducerFamilies(candidateFamilyCounts = new Map()) {
  return NO_PRODUCER_FAMILIES.filter((family) => !candidateFamilyCounts.has(family));
}

function missingPriorityFamilies(candidateFamilyCounts = new Map()) {
  return PRIORITY_METRICS_FAMILIES.filter((family) => !candidateFamilyCounts.has(family));
}

function priorityFamilyStatuses({
  candidates = [],
  selected = [],
  candidateFamilyCounts = new Map(),
  selectedFamilyCounts = new Map(),
} = {}) {
  return PRIORITY_METRICS_FAMILIES.map((family) => {
    const latestCandidate = candidates.find((candidate) => candidate.family === family);
    const selectedArtifact = selected.find((artifact) => artifact.family === family);
    return {
      family,
      status: selectedArtifact ? 'selected' : candidateFamilyCounts.has(family) ? 'available' : 'missing',
      candidate_count: candidateFamilyCounts.get(family) || 0,
      selected_count: selectedFamilyCounts.get(family) || 0,
      latest_candidate: latestCandidate
        ? {
            id: latestCandidate.id,
            name: latestCandidate.name,
            created_at: latestCandidate.created_at,
            updated_at: latestCandidate.updated_at,
          }
        : null,
      selected_artifact: selectedArtifact
        ? {
            id: selectedArtifact.id,
            name: selectedArtifact.name,
            created_at: selectedArtifact.created_at,
            updated_at: selectedArtifact.updated_at,
          }
        : null,
    };
  });
}

function latestCandidateByFamily(candidates = []) {
  const latestByFamily = new Map();
  for (const candidate of candidates) {
    const family = cleanString(candidate.family);
    if (!PRIORITY_METRICS_FAMILIES.includes(family)) continue;
    const existing = latestByFamily.get(family);
    const candidateTimestamp = Number(candidate.timestamp_ms) || artifactTimestampMs(candidate);
    const existingTimestamp = existing ? Number(existing.timestamp_ms) || artifactTimestampMs(existing) : -1;
    const candidateId = Number(candidate.id) || 0;
    const existingId = existing ? Number(existing.id) || 0 : -1;
    if (
      !existing ||
      candidateTimestamp > existingTimestamp ||
      (candidateTimestamp === existingTimestamp && candidateId > existingId)
    ) {
      latestByFamily.set(family, candidate);
    }
  }
  const entries = [];
  for (const family of PRIORITY_METRICS_FAMILIES) {
    const latestCandidate = latestByFamily.get(family);
    if (!latestCandidate) continue;
    entries.push([
      family,
      {
        id: latestCandidate.id,
        name: latestCandidate.name,
        created_at: latestCandidate.created_at,
        updated_at: latestCandidate.updated_at,
      },
    ]);
  }
  return Object.fromEntries(entries);
}

function selectMetricsArtifacts(artifacts = [], options = {}) {
  const config = normalizeSelectionOptions(options);
  const stats = {
    scanned_count: artifacts.length,
    candidate_count: 0,
    selected_count: 0,
    ignored_expired_count: 0,
    ignored_name_count: 0,
    ignored_old_count: 0,
    ignored_family_limit_count: 0,
    ignored_total_limit_count: 0,
  };

  const candidates = [];
  const candidateFamilyCounts = new Map();
  for (const raw of artifacts) {
    const artifact = normalizeArtifact(raw);
    if (!artifact.id || !artifact.name) {
      stats.ignored_name_count += 1;
      continue;
    }
    if (artifact.expired) {
      stats.ignored_expired_count += 1;
      continue;
    }
    if (!artifact.family) {
      stats.ignored_name_count += 1;
      continue;
    }
    if (artifact.timestamp_ms > 0 && artifact.timestamp_ms < config.cutoff_ms) {
      stats.ignored_old_count += 1;
      continue;
    }
    stats.candidate_count += 1;
    candidateFamilyCounts.set(artifact.family, (candidateFamilyCounts.get(artifact.family) || 0) + 1);
    candidates.push(artifact);
  }

  candidates.sort((a, b) => {
    if (b.timestamp_ms !== a.timestamp_ms) return b.timestamp_ms - a.timestamp_ms;
    return Number(b.id) - Number(a.id);
  });

  const candidatesByFamily = new Map();
  for (const artifact of candidates) {
    const familyList = candidatesByFamily.get(artifact.family) || [];
    familyList.push(artifact);
    candidatesByFamily.set(artifact.family, familyList);
  }

  const familyEvenPicks = new Map();
  const familyWeekCoverage = {};
  for (const [family, familyCandidates] of candidatesByFamily.entries()) {
    const inWindow = familyCandidates.filter(
      (artifact) =>
        artifact.timestamp_ms <= 0 || artifact.timestamp_ms >= config.selection_window_ms
    );
    const selectionPool = inWindow.length > 0 ? inWindow : familyCandidates;
    familyEvenPicks.set(
      family,
      selectEvenlyDistributed(selectionPool, config.max_per_family)
    );
    const timeCoverage = familyTimeCoverageIso(familyEvenPicks.get(family));
    familyWeekCoverage[family] = {
      estimated_in_week: inWindow.length,
      read: 0,
      earliest_iso: timeCoverage.earliest_iso,
      latest_iso: timeCoverage.latest_iso,
      span_days: timeCoverage.span_days,
    };
  }

  const familyCounts = new Map();
  const selected = [];
  const selectedIds = new Set();

  function selectArtifact(artifact) {
    if (selected.length >= config.max_total) {
      return false;
    }
    const familyCount = familyCounts.get(artifact.family) || 0;
    if (familyCount >= config.max_per_family) {
      return false;
    }
    selected.push(artifact);
    selectedIds.add(String(artifact.id));
    familyCounts.set(artifact.family, familyCount + 1);
    const coverage = familyWeekCoverage[artifact.family];
    if (coverage) coverage.read = familyCounts.get(artifact.family);
    return true;
  }

  for (const family of PRIORITY_METRICS_FAMILIES) {
    const picks = familyEvenPicks.get(family) || [];
    if (picks[0]) selectArtifact(picks[0]);
  }

  const remainingPicks = [];
  for (const picks of familyEvenPicks.values()) {
    for (const artifact of picks) {
      if (!selectedIds.has(String(artifact.id))) remainingPicks.push(artifact);
    }
  }
  remainingPicks.sort((a, b) => {
    if (b.timestamp_ms !== a.timestamp_ms) return b.timestamp_ms - a.timestamp_ms;
    return Number(b.id) - Number(a.id);
  });

  for (const artifact of remainingPicks) {
    if (selectedIds.has(String(artifact.id))) continue;
    if (selected.length >= config.max_total) {
      stats.ignored_total_limit_count += 1;
      continue;
    }
    const familyCount = familyCounts.get(artifact.family) || 0;
    if (familyCount >= config.max_per_family) {
      stats.ignored_family_limit_count += 1;
      continue;
    }
    selectArtifact(artifact);
  }

  stats.selected_count = selected.length;
  return {
    schema: SELECTION_SCHEMA,
    status: 'pass',
    config: {
      lookback_days: config.lookback_days,
      selection_window_days: config.selection_window_days,
      max_total: config.max_total,
      max_per_family: config.max_per_family,
      max_scan_pages: config.max_scan_pages,
      exact_name_pages_per_name: config.exact_name_pages_per_name,
      per_page: config.per_page,
      priority_workflow_runs_per_source: config.priority_workflow_runs_per_source,
      priority_workflow_artifact_pages_per_run: config.priority_workflow_artifact_pages_per_run,
      cutoff_iso: new Date(config.cutoff_ms).toISOString(),
      selection_window_iso: new Date(config.selection_window_ms).toISOString(),
    },
    family_week_coverage: Object.fromEntries(
      Object.entries(familyWeekCoverage).sort((left, right) => left[0].localeCompare(right[0]))
    ),
    ...stats,
    candidate_family_counts: sortedCountObject(candidateFamilyCounts),
    selected_family_counts: sortedCountObject(familyCounts),
    latest_candidate_by_family: latestCandidateByFamily(candidates),
    missing_priority_families: missingPriorityFamilies(candidateFamilyCounts),
    no_producer_families: noProducerFamilies(candidateFamilyCounts),
    priority_family_statuses: priorityFamilyStatuses({
      candidates,
      selected,
      candidateFamilyCounts,
      selectedFamilyCounts: familyCounts,
    }),
    selected_artifacts: selected.map((artifact) => ({
      id: artifact.id,
      name: artifact.name,
      family: artifact.family,
      created_at: artifact.created_at,
      updated_at: artifact.updated_at,
    })),
  };
}

function buildSelectionErrorReport(options = {}, error = {}) {
  const config = normalizeSelectionOptions(options);
  return {
    schema: SELECTION_SCHEMA,
    status: 'error',
    error_message: cleanString(error?.message || error) || 'Unknown artifact selection error',
    config: {
      lookback_days: config.lookback_days,
      max_total: config.max_total,
      max_per_family: config.max_per_family,
      max_scan_pages: config.max_scan_pages,
      per_page: config.per_page,
      priority_workflow_runs_per_source: config.priority_workflow_runs_per_source,
      priority_workflow_artifact_pages_per_run: config.priority_workflow_artifact_pages_per_run,
      cutoff_iso: new Date(config.cutoff_ms).toISOString(),
    },
    scanned_count: 0,
    candidate_count: 0,
    selected_count: 0,
    ignored_expired_count: 0,
    ignored_name_count: 0,
    ignored_old_count: 0,
    ignored_family_limit_count: 0,
    ignored_total_limit_count: 0,
    candidate_family_counts: {},
    selected_family_counts: {},
    latest_candidate_by_family: {},
    missing_priority_families: [...PRIORITY_METRICS_FAMILIES],
    no_producer_families: noProducerFamilies(),
    priority_family_statuses: priorityFamilyStatuses(),
    selected_artifacts: [],
  };
}

function formatArtifactTsv(artifacts = []) {
  return artifacts.map((artifact) => `${artifact.id}\t${artifact.name}`).join('\n');
}

function formatSelectionMarkdown(report) {
  const candidateFamilyCounts = report.candidate_family_counts || {};
  const selectedFamilyCounts = report.selected_family_counts || {};
  const familyNames = [...new Set([
    ...Object.keys(candidateFamilyCounts),
    ...Object.keys(selectedFamilyCounts),
  ])].sort((a, b) => a.localeCompare(b));
  const lines = [
    '## Weekly Metrics Artifact Selection',
    '',
    `- Schema: ${report.schema}`,
    `- Status: ${report.status || 'pass'}`,
    `- Lookback days: ${report.config.lookback_days}`,
    `- Scan cap: ${report.config.max_scan_pages} pages x ${report.config.per_page} artifacts`,
    `- Priority producer scan cap: ${report.config.priority_workflow_runs_per_source} runs per source workflow, ` +
      `${report.config.priority_workflow_artifact_pages_per_run} artifact pages per run`,
    `- Download cap: ${report.config.max_total} total, ${report.config.max_per_family} per family`,
    `- Scanned artifacts: ${report.scanned_count}`,
    `- Candidate artifacts: ${report.candidate_count}`,
    `- Selected artifacts: ${report.selected_count}`,
    `- Missing priority families: ${(report.missing_priority_families || []).join(', ') || 'none'}`,
    `- No producer (nothing in the fleet uploads these, so a zero is not "no activity"): ` +
      `${(report.no_producer_families || []).join(', ') || 'none'}`,
    `- Ignored: ${report.ignored_old_count} old, ${report.ignored_expired_count} expired, ` +
      `${report.ignored_name_count} non-metrics, ${report.ignored_family_limit_count} over family cap, ` +
      `${report.ignored_total_limit_count} over total cap`,
  ];

  if (report.status === 'error') {
    lines.push(`- Error: ${report.error_message || 'Unknown artifact selection error'}`);
  }

  if (report.repo_listing_unavailable) {
    lines.push(
      `- Fallback reason: repo_listing_unavailable (HTTP ${report.repo_listing_unavailable.status}, ` +
      `page ${report.repo_listing_unavailable.page}); using run-scoped priority workflow artifacts.`
    );
  }

  for (const probe of report.window_probes_unavailable || []) {
    lines.push(
      `- Recovery probe unavailable: ${probe.name} (HTTP ${probe.status}, page ${probe.page}); ` +
      'this family may be under-sampled.'
    );
  }

  const noProducer = (report.no_producer_families || []).filter(
    (family) => !familyNames.includes(family)
  );
  if (familyNames.length > 0 || noProducer.length > 0) {
    lines.push('', '| Artifact family | Candidates | Selected |', '|-----------------|------------|----------|');
    for (const family of familyNames) {
      lines.push(`| ${family} | ${candidateFamilyCounts[family] || 0} | ${selectedFamilyCounts[family] || 0} |`);
    }
    for (const family of noProducer) {
      lines.push(`| ${family} | no producer | no producer |`);
    }
  }

  if (Array.isArray(report.priority_family_statuses) && report.priority_family_statuses.length > 0) {
    lines.push('', '| Priority family | Status | Candidates | Selected artifact |');
    lines.push('|-----------------|--------|------------|-------------------|');
    for (const family of report.priority_family_statuses) {
      lines.push([
        family.family,
        family.status,
        family.candidate_count || 0,
        family.selected_artifact?.name || 'none',
      ].join(' | ').replace(/^/, '| ').replace(/$/, ' |'));
    }
  }

  return `${lines.join('\n')}\n`;
}

function dedupeArtifacts(artifacts = []) {
  const seen = new Set();
  const deduped = [];
  for (const artifact of artifacts) {
    const id = artifact?.id ?? artifact?.artifact_id ?? artifact?.artifactId;
    const key = id
      ? `id:${id}`
      : `name:${cleanString(artifact?.name)}:${cleanString(artifact?.created_at ?? artifact?.createdAt)}`;
    if (!key || seen.has(key)) continue;
    seen.add(key);
    deduped.push(artifact);
  }
  return deduped;
}

function familiesSatisfied(artifacts = [], families = [], config = normalizeSelectionOptions()) {
  const found = new Set();
  for (const raw of artifacts) {
    const artifact = normalizeArtifact(raw);
    if (!artifact.id || artifact.expired || !artifact.family || !families.includes(artifact.family)) {
      continue;
    }
    if (artifact.timestamp_ms > 0 && artifact.timestamp_ms < config.cutoff_ms) {
      continue;
    }
    found.add(artifact.family);
  }
  return families.every((family) => found.has(family));
}

function isNotFoundError(error) {
  return Number(error?.status) === 404 || Number(error?.response?.status) === 404;
}

async function collectPriorityWorkflowArtifacts({
  github,
  owner,
  repo,
  withRetry,
  options,
  sources = PRIORITY_WORKFLOW_ARTIFACT_SOURCES,
}) {
  const config = normalizeSelectionOptions(options);
  const artifacts = [];
  if (config.priority_workflow_runs_per_source <= 0) {
    return artifacts;
  }
  for (const source of sources) {
    const workflowId = cleanString(source.workflow_id ?? source.workflowId);
    const families = (source.families || []).map(cleanString).filter(Boolean);
    if (!workflowId || families.length === 0) continue;
    const sourceArtifacts = [];
    let runsResponse;
    try {
      runsResponse = await withRetry((client) => client.rest.actions.listWorkflowRuns({
        owner,
        repo,
        workflow_id: workflowId,
        per_page: config.priority_workflow_runs_per_source,
      }));
    } catch (error) {
      if (isNotFoundError(error)) continue;
      throw error;
    }
    const runs = runsResponse?.data?.workflow_runs || [];
    for (const run of runs) {
      const runTimestamp = Math.max(
        parseDateMs(run.created_at ?? run.createdAt),
        parseDateMs(run.updated_at ?? run.updatedAt)
      );
      if (runTimestamp > 0 && runTimestamp < config.cutoff_ms) {
        continue;
      }
      for (let page = 1; page <= config.priority_workflow_artifact_pages_per_run; page += 1) {
        let artifactResponse;
        try {
          artifactResponse = await withRetry((client) =>
            client.rest.actions.listWorkflowRunArtifacts({
              owner,
              repo,
              run_id: run.id,
              per_page: config.per_page,
              page,
            })
          );
        } catch (error) {
          if (isNotFoundError(error)) break;
          throw error;
        }
        const pageArtifacts = artifactResponse?.data?.artifacts || [];
        const matchingArtifacts = pageArtifacts.filter((artifact) =>
          families.includes(artifactFamily(artifact.name))
        );
        sourceArtifacts.push(...matchingArtifacts);
        artifacts.push(...matchingArtifacts);
        if (familiesSatisfied(sourceArtifacts, families, config) || pageArtifacts.length < config.per_page) {
          break;
        }
      }
      if (familiesSatisfied(sourceArtifacts, families, config)) {
        break;
      }
    }
    if (familiesSatisfied(artifacts, PRIORITY_METRICS_FAMILIES, config)) {
      break;
    }
  }
  return dedupeArtifacts(artifacts);
}

function noteListingApiCall(collectionReport) {
  collectionReport.listing_api_calls = (collectionReport.listing_api_calls || 0) + 1;
}

async function collectExactNameArtifacts({
  github,
  owner,
  repo,
  withRetry,
  config,
  artifacts,
  collectionReport,
}) {
  const exactNameTotals = {};
  for (const name of [...EXACT_METRICS_ARTIFACTS].sort()) {
    let firstResponse;
    try {
      firstResponse = await withRetry((client) => client.rest.actions.listArtifactsForRepo({
        owner,
        repo,
        name,
        per_page: config.per_page,
        page: 1,
      }));
    } catch (error) {
      const status = Number(error?.status ?? error?.response?.status);
      if (!(status >= 500 && status < 600)) throw error;
      collectionReport.repo_listing_unavailable = { status, page: 1, name };
      return false;
    }
    noteListingApiCall(collectionReport);
    const totalCount = Number(firstResponse?.data?.total_count) || 0;
    exactNameTotals[name] = totalCount;
    const firstPageArtifacts = firstResponse?.data?.artifacts || [];
    const windowLastPage = computeWindowLastPage({
      firstPageArtifacts,
      totalCount,
      perPage: config.per_page,
      selectionWindowMs: config.selection_window_ms,
    });
    const windowBoundedCount = Math.min(totalCount, windowLastPage * config.per_page);
    const pageNumbers = computeEvenPageNumbers(
      windowBoundedCount,
      config.per_page,
      config.exact_name_pages_per_name
    ).filter((page) => page <= windowLastPage);
    const terminalPage = pageNumbers.at(-1);
    let recoveryPage = 0;
    for (const page of pageNumbers) {
      let response;
      if (page === 1) {
        response = firstResponse;
      } else {
        try {
          response = await withRetry((client) => client.rest.actions.listArtifactsForRepo({
            owner,
            repo,
            name,
            per_page: config.per_page,
            page,
          }));
        } catch (error) {
          const status = Number(error?.status ?? error?.response?.status);
          if (!(status >= 500 && status < 600)) throw error;
          if (page === recoveryPage) {
            // The probe is extra: losing it must not cost the remaining listing passes.
            collectionReport.window_probes_unavailable = [
              ...(collectionReport.window_probes_unavailable || []),
              { status, page, name },
            ];
            continue;
          }
          collectionReport.repo_listing_unavailable = { status, page, name };
          return false;
        }
        noteListingApiCall(collectionReport);
      }
      const pageArtifacts = response?.data?.artifacts || [];
      artifacts.push(...pageArtifacts);
      if (
        page === terminalPage &&
        page > 2 &&
        pageArtifacts.every((artifact) => {
          const timestamp = artifactTimestampMs(artifact);
          return timestamp > 0 && timestamp < config.selection_window_ms;
        }) &&
        firstPageArtifacts.some((artifact) => {
          const timestamp = artifactTimestampMs(artifact);
          return timestamp > 0 && timestamp >= config.selection_window_ms;
        })
      ) {
        // The estimated endpoint overshot the window. Probe one gap in the original sample.
        const gapEnd = pageNumbers.findIndex(
          (sampledPage, index) => index > 0 && sampledPage - pageNumbers[index - 1] > 1
        );
        if (gapEnd !== -1) {
          recoveryPage = Math.floor((pageNumbers[gapEnd - 1] + pageNumbers[gapEnd]) / 2);
          pageNumbers.push(recoveryPage);
        }
      }
    }
  }
  collectionReport.exact_name_totals = exactNameTotals;
  return true;
}

async function collectPrefixedRepoArtifacts({
  github,
  owner,
  repo,
  withRetry,
  config,
  artifacts,
  collectionReport,
}) {
  for (let page = 1; page <= config.max_scan_pages; page += 1) {
    let response;
    try {
      response = await withRetry((client) => client.rest.actions.listArtifactsForRepo({
        owner,
        repo,
        per_page: config.per_page,
        page,
      }));
    } catch (error) {
      const status = Number(error?.status ?? error?.response?.status);
      if (!(status >= 500 && status < 600)) throw error;
      collectionReport.repo_listing_unavailable = { status, page };
      return false;
    }
    noteListingApiCall(collectionReport);
    const pageArtifacts = (response?.data?.artifacts || []).filter((artifact) =>
      isPrefixListedMetricsArtifact(artifact.name)
    );
    artifacts.push(...pageArtifacts);
    const rawPage = response?.data?.artifacts || [];
    if (rawPage.length < config.per_page) break;
    if (
      rawPage.length > 0 &&
      rawPage.every((artifact) => {
        const timestamp = artifactTimestampMs(artifact);
        return timestamp > 0 && timestamp < config.cutoff_ms;
      })
    ) {
      break;
    }
  }
  return true;
}

async function collectRepoArtifacts({ github, owner, repo, withRetry, options, collectionReport = {} }) {
  const artifacts = [];
  const config = normalizeSelectionOptions(options);
  collectionReport.listing_api_calls = 0;
  collectionReport.listing_api_calls_budget = DEFAULT_MAX_LISTING_API_CALLS;

  const exactListingOk = await collectExactNameArtifacts({
    github,
    owner,
    repo,
    withRetry,
    config,
    artifacts,
    collectionReport,
  });
  if (!exactListingOk) {
    const priorityArtifacts = await collectPriorityWorkflowArtifacts({
      github,
      owner,
      repo,
      withRetry,
      options,
    });
    return dedupeArtifacts([...artifacts, ...priorityArtifacts]);
  }

  const prefixListingOk = await collectPrefixedRepoArtifacts({
    github,
    owner,
    repo,
    withRetry,
    config,
    artifacts,
    collectionReport,
  });
  if (!prefixListingOk) {
    const priorityArtifacts = await collectPriorityWorkflowArtifacts({
      github,
      owner,
      repo,
      withRetry,
      options,
    });
    return dedupeArtifacts([...artifacts, ...priorityArtifacts]);
  }
  if (
    !collectionReport.repo_listing_unavailable &&
    familiesSatisfied(artifacts, PRIORITY_METRICS_FAMILIES, config)
  ) {
    return dedupeArtifacts(artifacts);
  }
  const priorityArtifacts = await collectPriorityWorkflowArtifacts({
    github,
    owner,
    repo,
    withRetry,
    options,
  });
  return dedupeArtifacts([...artifacts, ...priorityArtifacts]);
}

function parseArgs(argv = process.argv.slice(2)) {
  const options = {
    output: process.env.METRICS_ARTIFACT_LIST || 'artifacts/metric-artifacts.tsv',
    report: process.env.METRICS_ARTIFACT_SELECTION_JSON || 'artifacts/metric-artifacts-selection.json',
    markdown: process.env.METRICS_ARTIFACT_SELECTION_MD || '',
  };

  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    const next = argv[index + 1];
    if (arg === '--output') {
      options.output = next;
      index += 1;
    } else if (arg === '--report') {
      options.report = next;
      index += 1;
    } else if (arg === '--markdown') {
      options.markdown = next;
      index += 1;
    } else if (arg === '--lookback-days') {
      options.lookback_days = next;
      index += 1;
    } else if (arg === '--max-total') {
      options.max_total = next;
      index += 1;
    } else if (arg === '--max-per-family') {
      options.max_per_family = next;
      index += 1;
    } else if (arg === '--max-scan-pages') {
      options.max_scan_pages = next;
      index += 1;
    } else if (arg === '--priority-workflow-runs-per-source') {
      options.priority_workflow_runs_per_source = next;
      index += 1;
    }
  }

  return options;
}

async function main({
  options = parseArgs(),
  repository = process.env.GITHUB_REPOSITORY,
  github,
  withRetry,
} = {}) {
  if (!withRetry) {
    const { Octokit } = require('@octokit/rest');
    const { createTokenAwareRetry } = require('./github-api-with-retry.js');
    const core = { info: () => {}, warning: console.warn, debug: () => {} };
    github = github || new Octokit({ auth: process.env.GH_TOKEN || process.env.GITHUB_TOKEN });
    ({ withRetry } = await createTokenAwareRetry({
      github,
      core,
      env: process.env,
      task: 'agents-weekly-metrics-artifacts',
      capabilities: ['actions:read'],
    }));
  }
  const [owner, repo] = repository.split('/');
  const collectionReport = {};
  const artifacts = await collectRepoArtifacts({
    github, owner, repo, withRetry, options, collectionReport,
  });
  const selection = { ...selectMetricsArtifacts(artifacts, options), ...collectionReport };
  fs.writeFileSync(options.output, formatArtifactTsv(selection.selected_artifacts));
  if (selection.selected_artifacts.length > 0) {
    fs.appendFileSync(options.output, '\n');
  }
  fs.writeFileSync(options.report, `${JSON.stringify(selection, null, 2)}\n`);
  if (options.markdown) {
    fs.writeFileSync(options.markdown, formatSelectionMarkdown(selection));
  }
  process.stdout.write(`${JSON.stringify(selection, null, 2)}\n`);
  return selection;
}

if (require.main === module) {
  main().catch((error) => {
    const options = parseArgs();
    const selection = buildSelectionErrorReport(options, error);
    try {
      const path = require('path');
      fs.mkdirSync(path.dirname(options.output), { recursive: true });
      fs.mkdirSync(path.dirname(options.report), { recursive: true });
      if (options.markdown) {
        fs.mkdirSync(path.dirname(options.markdown), { recursive: true });
      }
      fs.writeFileSync(options.output, '');
      fs.writeFileSync(options.report, `${JSON.stringify(selection, null, 2)}\n`);
      if (options.markdown) {
        fs.writeFileSync(options.markdown, formatSelectionMarkdown(selection));
      }
    } catch (writeError) {
      console.error(writeError);
    }
    console.error(error);
    process.exit(1);
  });
}

module.exports = {
  EXACT_METRICS_ARTIFACTS,
  DEFAULT_EXACT_NAME_PAGES_PER_NAME,
  DEFAULT_LOOKBACK_DAYS,
  DEFAULT_MAX_LISTING_API_CALLS,
  DEFAULT_MAX_PER_FAMILY,
  DEFAULT_MAX_SCAN_PAGES,
  DEFAULT_MAX_TOTAL,
  DEFAULT_SELECTION_WINDOW_DAYS,
  DEFAULT_PRIORITY_WORKFLOW_ARTIFACT_PAGES_PER_RUN,
  DEFAULT_PRIORITY_WORKFLOW_RUNS_PER_SOURCE,
  NO_PRODUCER_FAMILIES,
  PRIORITY_METRICS_FAMILIES,
  PRIORITY_WORKFLOW_ARTIFACT_SOURCE_CANDIDATES,
  PRIORITY_WORKFLOW_ARTIFACT_SOURCES,
  SELECTION_SCHEMA,
  artifactFamily,
  buildSelectionErrorReport,
  collectPriorityWorkflowArtifacts,
  collectRepoArtifacts,
  computeEvenPageNumbers,
  computeWindowLastPage,
  defaultPriorityWorkflowArtifactSources,
  dedupeArtifacts,
  familiesSatisfied,
  formatArtifactTsv,
  formatSelectionMarkdown,
  latestCandidateByFamily,
  main,
  missingPriorityFamilies,
  noProducerFamilies,
  normalizeSelectionOptions,
  priorityFamilyStatuses,
  selectEvenlyDistributed,
  selectMetricsArtifacts,
};
