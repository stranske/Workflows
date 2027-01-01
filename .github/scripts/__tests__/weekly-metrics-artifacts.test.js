const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const {
  EXACT_METRICS_ARTIFACTS,
  SELECTION_SCHEMA,
  artifactFamily,
  buildSelectionErrorReport,
  collectPriorityWorkflowArtifacts,
  collectRepoArtifacts,
  computeWindowLastPage,
  defaultPriorityWorkflowArtifactSources,
  dedupeArtifacts,
  familiesSatisfied,
  formatArtifactTsv,
  formatSelectionMarkdown,
  latestCandidateByFamily,
  main,
  missingPriorityFamilies,
  normalizeSelectionOptions,
  PRIORITY_METRICS_FAMILIES,
  PRIORITY_WORKFLOW_ARTIFACT_SOURCE_CANDIDATES,
  PRIORITY_WORKFLOW_ARTIFACT_SOURCES,
  priorityFamilyStatuses,
  selectMetricsArtifacts,
} = require('../weekly_metrics_artifacts.js');

const NOW = Date.parse('2026-04-25T12:00:00Z');

function artifact(id, name, createdAt, extra = {}) {
  return {
    id,
    name,
    created_at: createdAt,
    updated_at: createdAt,
    expired: false,
    ...extra,
  };
}

function emptyExactNameListingResponse() {
  return { data: { total_count: 0, artifacts: [] } };
}

function indexOrHash(value) {
  let hash = 0;
  for (const char of value) hash += char.charCodeAt(0);
  return hash;
}

test('maps metrics artifact names to stable families', () => {
  assert.equal(artifactFamily('keepalive-metrics'), 'keepalive-metrics');
  assert.equal(artifactFamily('codex-cli-freshness'), 'codex-cli-freshness');
  assert.equal(artifactFamily('codex-cli-freshness-123'), 'codex-cli-freshness');
  assert.equal(artifactFamily('pr-source-context'), 'pr-source-context');
  assert.equal(artifactFamily('issue-intake-format-metrics-42'), 'issue-intake-format-metrics');
  assert.equal(
    artifactFamily('review-thread-terminal-disposition-123'),
    'review-thread-terminal-disposition'
  );
  assert.equal(
    artifactFamily('bot-comment-auth-coverage-wrapper-123'),
    'bot-comment-auth-coverage-wrapper'
  );
  assert.equal(
    artifactFamily('bot-comment-auth-coverage-wrapper-123-2'),
    'bot-comment-auth-coverage-wrapper'
  );
  assert.equal(
    artifactFamily('bot-comment-auth-coverage-reusable-123'),
    'bot-comment-auth-coverage-reusable'
  );
  assert.equal(
    artifactFamily('bot-comment-auth-coverage-reusable-123-2'),
    'bot-comment-auth-coverage-reusable'
  );
  assert.equal(
    artifactFamily('bot-comment-auth-coverage-wrapper-latest'),
    'bot-comment-auth-coverage-wrapper'
  );
  assert.equal(
    artifactFamily('bot-comment-auth-coverage-reusable-run-123'),
    'bot-comment-auth-coverage-reusable'
  );
  assert.equal(
    artifactFamily('bot-comment-auth-coverage-wrapper-123-extra'),
    'bot-comment-auth-coverage-wrapper'
  );
  assert.equal(
    artifactFamily('bot-comment-auth-coverage-reusable'),
    'bot-comment-auth-coverage-reusable'
  );
  assert.equal(artifactFamily('coverage-summary'), '');
});

test('default priority workflow sources use actual artifact producers present in this repo', () => {
  const workflowIds = PRIORITY_WORKFLOW_ARTIFACT_SOURCES.map((source) => source.workflow_id);

  assert.deepEqual(workflowIds, [
    'health-76-codex-cli-freshness.yml',
    'reusable-agents-verifier.yml',
    'agents-verify-to-new-pr.yml',
    'agents-verify-to-issue-v2.yml',
    'agents-bot-comment-handler.yml',
    'reusable-bot-comment-handler.yml',
    'pr-11-ci-smoke.yml',
  ]);
});

test('default priority workflow sources do not depend on sparse-checkout workflow files', () => {
  const sources = defaultPriorityWorkflowArtifactSources({
    candidates: PRIORITY_WORKFLOW_ARTIFACT_SOURCE_CANDIDATES,
    workflowsDir: 'path/not-present-in-sparse-checkout',
  });

  assert.deepEqual(
    sources.map((source) => source.workflow_id),
    [
      'health-76-codex-cli-freshness.yml',
      'reusable-agents-verifier.yml',
      'agents-verify-to-new-pr.yml',
      'agents-verify-to-issue-v2.yml',
      'agents-bot-comment-handler.yml',
      'reusable-bot-comment-handler.yml',
      'pr-11-ci-smoke.yml',
    ]
  );
});

test('selects only recent matching artifacts with a machine-readable report', () => {
  const report = selectMetricsArtifacts(
    [
      artifact(1, 'keepalive-metrics', '2026-04-24T12:00:00Z'),
      artifact(2, 'coverage-summary', '2026-04-24T12:00:00Z'),
      artifact(3, 'agents-autofix-metrics', '2026-04-01T12:00:00Z'),
      artifact(4, 'issue-intake-format-metrics-77', '2026-04-25T10:00:00Z'),
      artifact(5, 'review-thread-terminal-disposition-77', '2026-04-25T11:00:00Z'),
      artifact(6, 'agents-verifier-metrics', '2026-04-25T09:00:00Z', { expired: true }),
      artifact(7, 'bot-comment-auth-coverage-wrapper-latest', '2026-04-25T08:00:00Z'),
      artifact(8, 'bot-comment-auth-coverage-wrapper-77-2', '2026-04-25T08:30:00Z'),
      artifact(9, 'codex-cli-freshness-77', '2026-04-25T11:30:00Z'),
      artifact(10, 'pr-source-context', '2026-04-25T11:45:00Z'),
    ],
    { now_ms: NOW, lookback_days: 14 }
  );

  assert.equal(report.schema, SELECTION_SCHEMA);
  assert.equal(report.status, 'pass');
  assert.equal(report.scanned_count, 10);
  assert.equal(report.candidate_count, 7);
  assert.equal(report.selected_count, 7);
  assert.equal(report.ignored_name_count, 1);
  assert.equal(report.ignored_old_count, 1);
  assert.equal(report.ignored_expired_count, 1);
  assert.deepEqual(report.candidate_family_counts, {
    'issue-intake-format-metrics': 1,
    'bot-comment-auth-coverage-wrapper': 2,
    'codex-cli-freshness': 1,
    'keepalive-metrics': 1,
    'pr-source-context': 1,
    'review-thread-terminal-disposition': 1,
  });
  assert.deepEqual(report.missing_priority_families, [
    'verifier-terminal-disposition',
    'bot-comment-auth-coverage-reusable',
  ]);
  assert.deepEqual(
    report.latest_candidate_by_family,
    {
      'codex-cli-freshness': {
        id: 9,
        name: 'codex-cli-freshness-77',
        created_at: '2026-04-25T11:30:00Z',
        updated_at: '2026-04-25T11:30:00Z',
      },
      'bot-comment-auth-coverage-wrapper': {
        id: 8,
        name: 'bot-comment-auth-coverage-wrapper-77-2',
        created_at: '2026-04-25T08:30:00Z',
        updated_at: '2026-04-25T08:30:00Z',
      },
      'review-thread-terminal-disposition': {
        id: 5,
        name: 'review-thread-terminal-disposition-77',
        created_at: '2026-04-25T11:00:00Z',
        updated_at: '2026-04-25T11:00:00Z',
      },
      'pr-source-context': {
        id: 10,
        name: 'pr-source-context',
        created_at: '2026-04-25T11:45:00Z',
        updated_at: '2026-04-25T11:45:00Z',
      },
    }
  );
  assert.deepEqual(
    report.priority_family_statuses.map((family) => ({
      family: family.family,
      status: family.status,
      candidate_count: family.candidate_count,
      selected_count: family.selected_count,
      selected_name: family.selected_artifact?.name || '',
    })),
    [
      {
        family: 'codex-cli-freshness',
        status: 'selected',
        candidate_count: 1,
        selected_count: 1,
        selected_name: 'codex-cli-freshness-77',
      },
      {
        family: 'verifier-terminal-disposition',
        status: 'missing',
        candidate_count: 0,
        selected_count: 0,
        selected_name: '',
      },
      {
        family: 'review-thread-terminal-disposition',
        status: 'selected',
        candidate_count: 1,
        selected_count: 1,
        selected_name: 'review-thread-terminal-disposition-77',
      },
      {
        family: 'bot-comment-auth-coverage-wrapper',
        status: 'selected',
        candidate_count: 2,
        selected_count: 2,
        selected_name: 'bot-comment-auth-coverage-wrapper-77-2',
      },
      {
        family: 'bot-comment-auth-coverage-reusable',
        status: 'missing',
        candidate_count: 0,
        selected_count: 0,
        selected_name: '',
      },
      {
        family: 'pr-source-context',
        status: 'selected',
        candidate_count: 1,
        selected_count: 1,
        selected_name: 'pr-source-context',
      },
    ]
  );
  assert.deepEqual(report.selected_family_counts, {
    'issue-intake-format-metrics': 1,
    'bot-comment-auth-coverage-wrapper': 2,
    'codex-cli-freshness': 1,
    'keepalive-metrics': 1,
    'pr-source-context': 1,
    'review-thread-terminal-disposition': 1,
  });
  assert.deepEqual(
    report.selected_artifacts.map((selected) => selected.id),
    [9, 5, 8, 10, 4, 7, 1]
  );
});

test('builds an error report when artifact selection cannot query GitHub', () => {
  const report = buildSelectionErrorReport(
    { now_ms: NOW, max_total: 3 },
    new Error('API rate limit exceeded')
  );
  const markdown = formatSelectionMarkdown(report);

  assert.equal(report.schema, SELECTION_SCHEMA);
  assert.equal(report.status, 'error');
  assert.equal(report.error_message, 'API rate limit exceeded');
  assert.equal(report.selected_count, 0);
  assert.deepEqual(report.missing_priority_families, [
    'codex-cli-freshness',
    'verifier-terminal-disposition',
    'review-thread-terminal-disposition',
    'bot-comment-auth-coverage-wrapper',
    'bot-comment-auth-coverage-reusable',
    'pr-source-context',
  ]);
  assert.ok(report.priority_family_statuses.every((family) => family.status === 'missing'));
  assert.deepEqual(report.selected_artifacts, []);
  assert.match(markdown, /Status: error/);
  assert.match(markdown, /API rate limit exceeded/);
});

test('bounds selected artifacts by total and per-family limits', () => {
  const report = selectMetricsArtifacts(
    [
      artifact(1, 'issue-intake-format-metrics-1', '2026-04-25T11:00:00Z'),
      artifact(2, 'issue-intake-format-metrics-2', '2026-04-25T10:00:00Z'),
      artifact(3, 'issue-intake-format-metrics-3', '2026-04-25T09:00:00Z'),
      artifact(4, 'keepalive-metrics', '2026-04-25T08:00:00Z'),
      artifact(5, 'agents-verifier-metrics', '2026-04-25T07:00:00Z'),
    ],
    {
      now_ms: NOW,
      max_per_family: 2,
      max_total: 3,
    }
  );

  assert.deepEqual(
    report.selected_artifacts.map((selected) => selected.id),
    [1, 3, 4]
  );
  assert.equal(report.ignored_family_limit_count, 0);
  assert.equal(report.ignored_total_limit_count, 1);
});

test('reserves priority telemetry artifacts before filling the total cap', () => {
  const report = selectMetricsArtifacts(
    [
      artifact(1, 'keepalive-metrics', '2026-04-25T11:59:00Z'),
      artifact(2, 'agents-autofix-metrics', '2026-04-25T11:58:00Z'),
      artifact(3, 'verifier-terminal-disposition-77', '2026-04-25T09:00:00Z'),
      artifact(4, 'review-thread-terminal-disposition-77', '2026-04-25T08:00:00Z'),
      artifact(5, 'bot-comment-auth-coverage-wrapper-77', '2026-04-25T07:00:00Z'),
      artifact(6, 'bot-comment-auth-coverage-reusable-77', '2026-04-25T06:00:00Z'),
      artifact(7, 'codex-cli-freshness-77', '2026-04-25T05:00:00Z'),
      artifact(8, 'pr-source-context', '2026-04-25T04:00:00Z'),
    ],
    {
      now_ms: NOW,
      max_total: 6,
    }
  );

  assert.deepEqual(
    report.selected_artifacts.map((selected) => selected.name),
    [
      'codex-cli-freshness-77',
      'verifier-terminal-disposition-77',
      'review-thread-terminal-disposition-77',
      'bot-comment-auth-coverage-wrapper-77',
      'bot-comment-auth-coverage-reusable-77',
      'pr-source-context',
    ]
  );
  assert.equal(report.ignored_total_limit_count, 2);
  assert.deepEqual(report.selected_family_counts, {
    'bot-comment-auth-coverage-reusable': 1,
    'bot-comment-auth-coverage-wrapper': 1,
    'codex-cli-freshness': 1,
    'pr-source-context': 1,
    'review-thread-terminal-disposition': 1,
    'verifier-terminal-disposition': 1,
  });
  assert.deepEqual(report.missing_priority_families, []);
});

test('reports priority telemetry families that are absent from the scan', () => {
  const counts = new Map([
    ['bot-comment-auth-coverage-wrapper', 2],
    ['keepalive-metrics', 5],
  ]);

  assert.deepEqual(missingPriorityFamilies(counts), [
    'codex-cli-freshness',
    'verifier-terminal-disposition',
    'review-thread-terminal-disposition',
    'bot-comment-auth-coverage-reusable',
    'pr-source-context',
  ]);
});

test('maps latest candidate artifacts by priority family', () => {
  const candidates = [
    artifact(1, 'review-thread-terminal-disposition-older', '2026-04-25T10:00:00Z'),
    artifact(2, 'review-thread-terminal-disposition-newer', '2026-04-25T11:00:00Z'),
    artifact(3, 'keepalive-metrics', '2026-04-25T12:00:00Z'),
  ].map((raw) => ({
    id: raw.id,
    name: raw.name,
    family: artifactFamily(raw.name),
    created_at: raw.created_at,
    updated_at: raw.updated_at,
  }));

  assert.deepEqual(latestCandidateByFamily(candidates), {
    'review-thread-terminal-disposition': {
      id: 2,
      name: 'review-thread-terminal-disposition-newer',
      created_at: '2026-04-25T11:00:00Z',
      updated_at: '2026-04-25T11:00:00Z',
    },
  });
});

test('builds priority family statuses for available but unselected artifacts', () => {
  const candidates = [
    artifact(1, 'bot-comment-auth-coverage-wrapper-1', '2026-04-25T11:00:00Z'),
    artifact(2, 'bot-comment-auth-coverage-reusable-1', '2026-04-25T10:00:00Z'),
  ].map((raw) => ({
    id: raw.id,
    name: raw.name,
    family: raw.name.includes('reusable')
      ? 'bot-comment-auth-coverage-reusable'
      : 'bot-comment-auth-coverage-wrapper',
    created_at: raw.created_at,
    updated_at: raw.updated_at,
  }));
  const statuses = priorityFamilyStatuses({
    candidates,
    selected: [candidates[0]],
    candidateFamilyCounts: new Map([
      ['bot-comment-auth-coverage-wrapper', 1],
      ['bot-comment-auth-coverage-reusable', 1],
    ]),
    selectedFamilyCounts: new Map([['bot-comment-auth-coverage-wrapper', 1]]),
  });

  const reusable = statuses.find(
    (family) => family.family === 'bot-comment-auth-coverage-reusable'
  );
  assert.equal(reusable.status, 'available');
  assert.equal(reusable.candidate_count, 1);
  assert.equal(reusable.selected_count, 0);
  assert.equal(reusable.latest_candidate.name, 'bot-comment-auth-coverage-reusable-1');
  assert.equal(reusable.selected_artifact, null);
});

test('formats selected artifacts for the workflow download loop', () => {
  const tsv = formatArtifactTsv([
    { id: 42, name: 'keepalive-metrics' },
    { id: 43, name: 'issue-intake-format-metrics-7' },
  ]);

  assert.equal(tsv, '42\tkeepalive-metrics\n43\tissue-intake-format-metrics-7');
});

test('formats a human-visible selector summary for weekly metrics', () => {
  const report = selectMetricsArtifacts(
    [
      artifact(1, 'keepalive-metrics', '2026-04-25T11:00:00Z'),
      artifact(2, 'issue-intake-format-metrics-7', '2026-04-25T10:00:00Z'),
      artifact(3, 'coverage-summary', '2026-04-25T09:00:00Z'),
    ],
    { now_ms: NOW }
  );
  const markdown = formatSelectionMarkdown(report);

  assert.match(markdown, /Weekly Metrics Artifact Selection/);
  assert.match(markdown, /Scan cap: 5 pages x 100 artifacts/);
  assert.match(markdown, /Priority producer scan cap: 3 runs per source workflow, 2 artifact pages per run/);
  assert.match(markdown, /Selected artifacts: 2/);
  assert.match(
    markdown,
    /Missing priority families: codex-cli-freshness, verifier-terminal-disposition, review-thread-terminal-disposition, bot-comment-auth-coverage-wrapper, bot-comment-auth-coverage-reusable, pr-source-context/
  );
  assert.match(markdown, /Artifact family \| Candidates \| Selected/);
  assert.match(markdown, /Priority family \| Status \| Candidates \| Selected artifact/);
  assert.match(markdown, /issue-intake-format-metrics/);
  assert.match(markdown, /keepalive-metrics/);
});

test('normalizes invalid environment-like limits to defaults', () => {
  const options = normalizeSelectionOptions({
    now_ms: NOW,
    lookback_days: 'bad',
    max_total: '-1',
    max_per_family: '0',
    max_scan_pages: '',
  });

  assert.equal(options.lookback_days, 14);
  assert.equal(options.max_total, 80);
  assert.equal(options.max_per_family, 20);
  assert.equal(options.max_scan_pages, 5);
  assert.equal(options.priority_workflow_runs_per_source, 3);
  assert.equal(options.priority_workflow_artifact_pages_per_run, 2);

  const disabledPriorityOptions = normalizeSelectionOptions({
    now_ms: NOW,
    priority_workflow_runs_per_source: '0',
  });
  assert.equal(disabledPriorityOptions.priority_workflow_runs_per_source, 0);
});

test('deduplicates artifacts by stable id before selection', () => {
  const artifacts = dedupeArtifacts([
    artifact(1, 'codex-cli-freshness-77', '2026-04-25T11:00:00Z'),
    artifact(1, 'codex-cli-freshness-77', '2026-04-25T11:00:00Z'),
    artifact(null, 'bot-comment-auth-coverage-reusable-1', '2026-04-25T10:00:00Z'),
    artifact(null, 'bot-comment-auth-coverage-reusable-1', '2026-04-25T10:00:00Z'),
  ]);

  assert.deepEqual(
    artifacts.map((selected) => selected.name),
    ['codex-cli-freshness-77', 'bot-comment-auth-coverage-reusable-1']
  );
});

test('checks whether priority workflow artifacts satisfy configured families', () => {
  const config = normalizeSelectionOptions({ now_ms: NOW, lookback_days: 14 });

  assert.equal(
    familiesSatisfied(
      [artifact(1, 'bot-comment-auth-coverage-reusable-1', '2026-04-25T10:00:00Z')],
      ['bot-comment-auth-coverage-reusable'],
      config
    ),
    true
  );
  assert.equal(
    familiesSatisfied(
      [artifact(2, 'bot-comment-auth-coverage-reusable-old', '2026-03-25T10:00:00Z')],
      ['bot-comment-auth-coverage-reusable'],
      config
    ),
    false
  );
});

test('collects priority artifacts from their producer workflows', async () => {
  const calls = [];
  const client = {
    rest: {
      actions: {
        listWorkflowRuns: async (params) => {
          calls.push(['runs', params.workflow_id, params.per_page]);
          return {
            data: {
              workflow_runs: [
                { id: 101, created_at: '2026-04-25T11:00:00Z', updated_at: '2026-04-25T11:00:00Z' },
                { id: 102, created_at: '2026-04-25T10:00:00Z', updated_at: '2026-04-25T10:00:00Z' },
              ],
            },
          };
        },
        listWorkflowRunArtifacts: async (params) => {
          calls.push(['artifacts', params.run_id, params.per_page]);
          return {
            data: {
              artifacts: [
                artifact(
                  params.run_id,
                  params.run_id === 101
                    ? 'bot-comment-auth-coverage-reusable-101'
                    : 'keepalive-metrics',
                  '2026-04-25T11:00:00Z'
                ),
              ],
            },
          };
        },
      },
    },
  };

  const artifacts = await collectPriorityWorkflowArtifacts({
    github: client,
    owner: 'owner',
    repo: 'repo',
    options: {
      now_ms: NOW,
      priority_workflow_runs_per_source: 2,
      per_page: 50,
    },
    sources: [
      {
        workflow_id: 'reusable-bot-comment-handler.yml',
        families: ['bot-comment-auth-coverage-reusable'],
      },
    ],
    withRetry: (fn) => fn(client),
  });

  assert.deepEqual(
    artifacts.map((selected) => selected.name),
    ['bot-comment-auth-coverage-reusable-101']
  );
  assert.deepEqual(calls, [
    ['runs', 'reusable-bot-comment-handler.yml', 2],
    ['artifacts', 101, 50],
  ]);
});

test('collects priority artifacts across paginated workflow run artifacts', async () => {
  const calls = [];
  const client = {
    rest: {
      actions: {
        listWorkflowRuns: async () => ({
          data: {
            workflow_runs: [
              { id: 101, created_at: '2026-04-25T11:00:00Z', updated_at: '2026-04-25T11:00:00Z' },
            ],
          },
        }),
        listWorkflowRunArtifacts: async (params) => {
          calls.push(['artifacts', params.run_id, params.per_page, params.page]);
          return {
            data: {
              artifacts: params.page === 1
                ? [artifact(101, 'unrelated-artifact', '2026-04-25T11:00:00Z')]
                : [artifact(101, 'bot-comment-auth-coverage-reusable-101', '2026-04-25T11:00:00Z')],
            },
          };
        },
      },
    },
  };

  const artifacts = await collectPriorityWorkflowArtifacts({
    github: client,
    owner: 'owner',
    repo: 'repo',
    options: {
      now_ms: NOW,
      priority_workflow_runs_per_source: 1,
      per_page: 1,
      max_scan_pages: 2,
    },
    sources: [
      {
        workflow_id: 'reusable-bot-comment-handler.yml',
        families: ['bot-comment-auth-coverage-reusable'],
      },
    ],
    withRetry: (fn) => fn(client),
  });

  assert.deepEqual(
    artifacts.map((selected) => selected.name),
    ['bot-comment-auth-coverage-reusable-101']
  );
  assert.deepEqual(calls, [
    ['artifacts', 101, 1, 1],
    ['artifacts', 101, 1, 2],
  ]);
});

test('collects priority artifacts until each source satisfies its own families', async () => {
  const calls = [];
  const client = {
    rest: {
      actions: {
        listWorkflowRuns: async (params) => {
          calls.push(['runs', params.workflow_id]);
          return {
            data: {
              workflow_runs: params.workflow_id === 'source-a.yml'
                ? [
                    { id: 101, created_at: '2026-04-25T11:00:00Z', updated_at: '2026-04-25T11:00:00Z' },
                  ]
                : [
                    { id: 201, created_at: '2026-04-25T11:00:00Z', updated_at: '2026-04-25T11:00:00Z' },
                    { id: 202, created_at: '2026-04-25T10:00:00Z', updated_at: '2026-04-25T10:00:00Z' },
                  ],
            },
          };
        },
        listWorkflowRunArtifacts: async (params) => {
          calls.push(['artifacts', params.run_id]);
          return {
            data: {
              artifacts: [
                artifact(
                  params.run_id,
                  params.run_id === 201 ? 'keepalive-metrics' : `codex-cli-freshness-${params.run_id}`,
                  '2026-04-25T11:00:00Z'
                ),
              ],
            },
          };
        },
      },
    },
  };

  const artifacts = await collectPriorityWorkflowArtifacts({
    github: client,
    owner: 'owner',
    repo: 'repo',
    options: {
      now_ms: NOW,
      priority_workflow_runs_per_source: 2,
      per_page: 50,
    },
    sources: [
      { workflow_id: 'source-a.yml', families: ['codex-cli-freshness'] },
      { workflow_id: 'source-b.yml', families: ['codex-cli-freshness'] },
    ],
    withRetry: (fn) => fn(client),
  });

  assert.deepEqual(
    artifacts.map((selected) => selected.name),
    ['codex-cli-freshness-101', 'codex-cli-freshness-202']
  );
  assert.deepEqual(calls, [
    ['runs', 'source-a.yml'],
    ['artifacts', 101],
    ['runs', 'source-b.yml'],
    ['artifacts', 201],
    ['artifacts', 202],
  ]);
});

test('skips missing priority producer workflows without failing selection', async () => {
  const client = {
    rest: {
      actions: {
        listWorkflowRuns: async () => {
          const error = new Error('Not Found');
          error.status = 404;
          throw error;
        },
      },
    },
  };

  const artifacts = await collectPriorityWorkflowArtifacts({
    github: client,
    owner: 'owner',
    repo: 'repo',
    options: { now_ms: NOW },
    sources: [
      {
        workflow_id: 'health-76-codex-cli-freshness.yml',
        families: ['codex-cli-freshness'],
      },
    ],
    withRetry: (fn) => fn(client),
  });

  assert.deepEqual(artifacts, []);
});

test('collects repo artifacts within the configured scan page cap', async () => {
  const calls = [];
  const client = {
    rest: {
      actions: {
        listArtifactsForRepo: async (params) => {
          calls.push(params);
          if (params.name) {
            if (params.name === 'keepalive-metrics') {
              return {
                data: {
                  total_count: 1,
                  artifacts: [artifact(11, 'keepalive-metrics', '2026-04-25T11:00:00Z')],
                },
              };
            }
            return emptyExactNameListingResponse();
          }
          return {
            data: {
              artifacts: [
                artifact(params.page * 10 + 2, 'issue-intake-format-metrics-7', '2026-04-25T10:00:00Z'),
                artifact(params.page * 10 + 3, `issue-intake-format-metrics-${params.page}`, '2026-04-25T10:00:00Z'),
              ],
            },
          };
        },
        listWorkflowRuns: async () => ({
          data: {
            workflow_runs: [
              {
                id: 9001,
                created_at: '2026-04-25T09:00:00Z',
                updated_at: '2026-04-25T09:00:00Z',
              },
            ],
          },
        }),
        listWorkflowRunArtifacts: async () => ({
          data: {
            artifacts: [
              artifact(9001, 'codex-cli-freshness-9001', '2026-04-25T09:00:00Z'),
            ],
          },
        }),
      },
    },
  };

  const artifacts = await collectRepoArtifacts({
    github: client,
    owner: 'owner',
    repo: 'repo',
    options: {
      now_ms: NOW,
      max_scan_pages: 2,
      per_page: 2,
    },
    withRetry: (fn) => fn(client),
  });

  assert.equal(artifacts.length, 6);
  assert.ok(artifacts.some((candidate) => candidate.name === 'keepalive-metrics'));
  assert.deepEqual(
    calls.filter((call) => !call.name).map((call) => call.page),
    [1, 2]
  );
  assert.ok(calls.every((call) => call.per_page === 2));
});

test('skips priority workflow scan when repo artifacts already satisfy priority families', async () => {
  const calls = [];
  const client = {
    rest: {
      actions: {
        listArtifactsForRepo: async (params) => {
          if (params.name) {
            const isExact = EXACT_METRICS_ARTIFACTS.has(params.name);
            if (isExact) {
              return {
                data: {
                  total_count: 1,
                  artifacts: [
                    artifact(
                      indexOrHash(params.name),
                      params.name,
                      '2026-04-25T11:00:00Z'
                    ),
                  ],
                },
              };
            }
            return emptyExactNameListingResponse();
          }
          calls.push(['repo-artifacts', params.page]);
          const prefixFamilies = PRIORITY_METRICS_FAMILIES.filter(
            (family) => !EXACT_METRICS_ARTIFACTS.has(family)
          );
          return {
            data: {
              artifacts: prefixFamilies.map((family, index) =>
                artifact(
                  index + 20,
                  `${family}-current`,
                  '2026-04-25T11:00:00Z'
                )
              ),
            },
          };
        },
        listWorkflowRuns: async () => {
          calls.push(['runs']);
          throw new Error('priority scan should be skipped');
        },
      },
    },
  };

  const artifacts = await collectRepoArtifacts({
    github: client,
    owner: 'owner',
    repo: 'repo',
    options: {
      now_ms: NOW,
      max_scan_pages: 1,
      per_page: 100,
    },
    withRetry: (fn) => fn(client),
  });

  assert.deepEqual(calls, [['repo-artifacts', 1]]);
  assert.ok(!calls.some((entry) => entry[0] === 'runs'));
  const families = new Set(artifacts.map((item) => artifactFamily(item.name)));
  for (const family of PRIORITY_METRICS_FAMILIES) {
    assert.ok(families.has(family), family);
  }
});

function repoListingFailureClient(error) {
  return {
    rest: {
      actions: {
        listArtifactsForRepo: async (params) => {
          if (params.name) return emptyExactNameListingResponse();
          throw error;
        },
        listWorkflowRuns: async ({ workflow_id }) => ({
          data: {
            workflow_runs: workflow_id === 'health-76-codex-cli-freshness.yml'
              ? [{ id: 9001, created_at: '2026-04-25T09:00:00Z' }]
              : [],
          },
        }),
        listWorkflowRunArtifacts: async () => ({
          data: {
            artifacts: [artifact(9001, 'codex-cli-freshness-9001', '2026-04-25T09:00:00Z')],
          },
        }),
      },
    },
  };
}

test('repo-wide 5xx falls back to run-scoped priority artifacts and reports the reason', async (t) => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'weekly-metrics-'));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const options = {
    now_ms: NOW,
    output: path.join(directory, 'artifacts.tsv'),
    report: path.join(directory, 'selection.json'),
    markdown: path.join(directory, 'selection.md'),
  };
  const client = repoListingFailureClient({ status: 500 });
  let stdout = '';
  t.mock.method(process.stdout, 'write', (text) => { stdout += text; return true; });

  const selection = await main({
    github: client,
    repository: 'owner/repo',
    options,
    withRetry: (fn) => fn(client),
  });

  assert.equal(selection.status, 'pass');
  assert.equal(selection.schema, SELECTION_SCHEMA);
  assert.deepEqual(selection.selected_artifacts.map(({ id }) => id), [9001]);
  assert.equal(selection.repo_listing_unavailable.status, 500);
  assert.equal(selection.repo_listing_unavailable.page, 1);
  assert.deepEqual(JSON.parse(fs.readFileSync(options.report, 'utf8')), selection);
  assert.deepEqual(JSON.parse(stdout), selection);
  assert.equal(fs.readFileSync(options.output, 'utf8'), '9001\tcodex-cli-freshness-9001\n');
  assert.match(
    fs.readFileSync(options.markdown, 'utf8'),
    /Fallback reason: repo_listing_unavailable \(HTTP 500, page 1\); using run-scoped priority workflow artifacts/
  );
});

for (const status of [401, 404]) {
  test(`repo-wide HTTP ${status} rejects main without writing selection outputs`, async (t) => {
    const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'weekly-metrics-'));
    t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
    const error = { status };
    const client = repoListingFailureClient(error);
    const priorityScan = t.mock.method(client.rest.actions, 'listWorkflowRuns');
    const options = {
      now_ms: NOW,
      output: path.join(directory, 'artifacts.tsv'),
      report: path.join(directory, 'selection.json'),
      markdown: path.join(directory, 'selection.md'),
    };

    await assert.rejects(main({
      github: client,
      repository: 'owner/repo',
      options,
      withRetry: (fn) => fn(client),
    }), (caught) => caught === error);

    assert.equal(priorityScan.mock.callCount(), 0);
    assert.deepEqual(fs.readdirSync(directory), []);
  });
}

for (const error of [{ response: { status: 502 } }, { status: '503' }, { status: 599 }]) {
  const status = Number(error.status ?? error.response.status);
  test(`repo-wide HTTP ${status} falls back and preserves its status`, async () => {
    const client = repoListingFailureClient(error);
    const collectionReport = {};
    const artifacts = await collectRepoArtifacts({
      github: client, owner: 'owner', repo: 'repo',
      withRetry: (fn) => fn(client), options: { now_ms: NOW }, collectionReport,
    });

    assert.deepEqual(artifacts.map(({ id }) => id), [9001]);
    assert.equal(collectionReport.repo_listing_unavailable.status, status);
    assert.equal(collectionReport.repo_listing_unavailable.page, 1);
  });
}

test('repo-wide exhausted server-error retries still reach the priority scan', async (t) => {
  const { withRetry } = require('../github-api-with-retry.js');
  const client = repoListingFailureClient({ status: 503, request: { method: 'GET' } });
  const listing = t.mock.method(client.rest.actions, 'listArtifactsForRepo');
  t.mock.method(console, 'error', () => {});
  const collectionReport = {};
  const artifacts = await collectRepoArtifacts({
    github: client, owner: 'owner', repo: 'repo', options: { now_ms: NOW }, collectionReport,
    withRetry: (fn) => withRetry(fn, {
      github: client, maxRetries: 2, initialDelay: 0, maxDelay: 0,
    }),
  });

  assert.ok(listing.mock.callCount() >= 3);
  assert.deepEqual(artifacts.map(({ id }) => id), [9001]);
  assert.equal(collectionReport.repo_listing_unavailable.status, 503);
  assert.equal(collectionReport.repo_listing_unavailable.page, 1);
});

test('repo-wide fallback retains earlier pages and stops repo pagination', async () => {
  const client = repoListingFailureClient({ status: 500 });
  const pages = [];
  client.rest.actions.listArtifactsForRepo = async (params) => {
    if (params.name) {
      if (params.name === 'keepalive-metrics') {
        return {
          data: {
            total_count: 1,
            artifacts: [artifact(1, 'keepalive-metrics', '2026-04-25T11:00:00Z')],
          },
        };
      }
      return emptyExactNameListingResponse();
    }
    pages.push(params.page);
    if (params.page > 1) throw { status: 500 };
    return {
      data: {
        artifacts: [artifact(99, 'coverage-noise', '2026-04-25T11:00:00Z')],
      },
    };
  };
  const collectionReport = {};
  const artifacts = await collectRepoArtifacts({
    github: client, owner: 'owner', repo: 'repo', withRetry: (fn) => fn(client),
    options: { now_ms: NOW, per_page: 1 }, collectionReport,
  });

  assert.deepEqual(pages, [1, 2]);
  assert.deepEqual(artifacts.map(({ id }) => id), [1, 9001]);
  assert.equal(collectionReport.repo_listing_unavailable.status, 500);
  assert.equal(collectionReport.repo_listing_unavailable.page, 2);
});

for (const error of [
  { status: 400 }, { status: 401 }, { status: 403 }, { status: 404 },
  { response: { status: 404 } }, { status: 429 }, new Error('Unexpected failure'),
]) {
  test(`repo-wide non-server error ${error.status ?? error.response?.status ?? error.message} still rejects`, async (t) => {
    const client = repoListingFailureClient(error);
    const priorityScan = t.mock.method(client.rest.actions, 'listWorkflowRuns');
    const collectionReport = {};

    await assert.rejects(collectRepoArtifacts({
      github: client, owner: 'owner', repo: 'repo',
      withRetry: (fn) => fn(client), options: { now_ms: NOW }, collectionReport,
    }), (caught) => caught === error);
    assert.equal(priorityScan.mock.callCount(), 0);
    assert.equal(collectionReport.listing_api_calls_budget, 60);
    assert.equal(collectionReport.repo_listing_unavailable, undefined);
  });
}

test('repo-wide fallback does not swallow errors from priority workflow discovery', async () => {
  const client = repoListingFailureClient({ status: 500 });
  const error = { status: 503 };
  client.rest.actions.listWorkflowRuns = async () => { throw error; };

  await assert.rejects(collectRepoArtifacts({
    github: client, owner: 'owner', repo: 'repo',
    withRetry: (fn) => fn(client), options: { now_ms: NOW },
  }), (caught) => caught === error);
});

test('computeWindowLastPage does not collapse when a stale tail widens first-page span', () => {
  const selectionWindowMs = NOW - 7 * 24 * 60 * 60 * 1000;
  const pageOneArtifacts = Array.from({ length: 100 }, (_, index) => {
    if (index < 99) {
      return artifact(
        index + 1,
        'agents-autofix-metrics',
        new Date(NOW - index * (7 * 60 * 60 * 1000) / 98).toISOString()
      );
    }
    return artifact(
      100,
      'agents-autofix-metrics',
      new Date(selectionWindowMs - 24 * 60 * 60 * 1000).toISOString()
    );
  });
  const windowLastPage = computeWindowLastPage({
    firstPageArtifacts: pageOneArtifacts,
    totalCount: 2500,
    perPage: 100,
    selectionWindowMs,
  });
  assert.ok(
    windowLastPage > 1,
    `expected depth estimate beyond page 1 for clustered recent artifacts, got ${windowLastPage}`
  );
});

test('computeWindowLastPage ignores an isolated close pair when estimating density', () => {
  const selectionWindowMs = NOW - 7 * 24 * 60 * 60 * 1000;
  const hourMs = 60 * 60 * 1000;
  const pageOneArtifacts = Array.from({ length: 100 }, (_, index) => {
    if (index === 0) {
      return artifact(1, 'agents-autofix-metrics', new Date(NOW).toISOString());
    }
    if (index === 1) {
      return artifact(
        2,
        'agents-autofix-metrics',
        new Date(NOW - 1000).toISOString()
      );
    }
    return artifact(
      index + 1,
      'agents-autofix-metrics',
      new Date(NOW - index * hourMs).toISOString()
    );
  });
  const windowLastPage = computeWindowLastPage({
    firstPageArtifacts: pageOneArtifacts,
    totalCount: 1000,
    perPage: 100,
    selectionWindowMs,
  });
  assert.ok(
    windowLastPage < 5,
    `expected median-gap density to avoid overshooting the window, got ${windowLastPage}`
  );
});

function autofixPageWithLongTail(artifactsPerTimestamp = 1) {
  return Array.from({ length: 100 }, (_, index) => {
    const ageMinutes = index === 99 ? 48 * 60 : Math.floor(index / artifactsPerTimestamp) * 15;
    return artifact(
      index + 1,
      'agents-autofix-metrics',
      new Date(NOW - ageMinutes * 60 * 1000).toISOString()
    );
  });
}

test('F1 estimates page 7 where the first-page span estimates page 4', () => {
  const hourMs = 60 * 60 * 1000;
  const selectionWindowMs = NOW - 7 * 24 * hourMs;
  const firstPageArtifacts = autofixPageWithLongTail();
  const perPage = 100;
  const timestamps = firstPageArtifacts.map(({ created_at }) => Date.parse(created_at));
  const newestMs = Math.max(...timestamps);
  const oldestMs = Math.min(...timestamps);
  assert.equal(firstPageArtifacts.length, perPage);
  assert.ok(oldestMs > selectionWindowMs, 'the whole first page must be within the window');

  const spanOnlyLastPage = Math.ceil((newestMs - selectionWindowMs) / (newestMs - oldestMs));
  assert.equal(spanOnlyLastPage, 4);
  assert.equal(
    computeWindowLastPage({ firstPageArtifacts, totalCount: 2500, perPage, selectionWindowMs }),
    7
  );
});

test('F1 averages the middle gaps when an upload shares a timestamp', () => {
  const minuteMs = 60 * 1000;
  const selectionWindowMs = NOW - 7 * 24 * 60 * minuteMs;
  const firstPageArtifacts = Array.from({ length: 100 }, (_, index) => {
    // One duplicate, then 49 ten-minute gaps, 48 thirty-minute gaps, and the tail.
    const gaps = Math.max(index - 1, 0);
    const ageMinutes = index === 99
      ? 48 * 60
      : Math.min(gaps, 49) * 10 + Math.max(gaps - 49, 0) * 30;
    return artifact(
      index + 1,
      'agents-autofix-metrics',
      new Date(NOW - ageMinutes * minuteMs).toISOString()
    );
  });

  // The middle positive gaps are ten and thirty minutes, giving a 33-hour estimated page span.
  assert.equal(
    computeWindowLastPage({ firstPageArtifacts, totalCount: 2500, perPage: 100, selectionWindowMs }),
    6
  );
});

test('computeWindowLastPage still reaches page 7 with a single one-second gap on the long-tailed page', () => {
  const selectionWindowMs = NOW - 7 * 24 * 60 * 60 * 1000;
  const firstPageArtifacts = autofixPageWithLongTail();
  firstPageArtifacts[1] = artifact(2, 'agents-autofix-metrics', new Date(NOW - 1000).toISOString());

  assert.equal(
    computeWindowLastPage({ firstPageArtifacts, totalCount: 2500, perPage: 100, selectionWindowMs }),
    7
  );
});

test('computeWindowLastPage still reaches page 7 when most artifacts share timestamps', () => {
  // Three uploads per timestamp make zero-length gaps the majority of the page.
  const firstPageArtifacts = autofixPageWithLongTail(3);
  const selectionWindowMs = NOW - 7 * 24 * 60 * 60 * 1000;

  assert.equal(
    computeWindowLastPage({ firstPageArtifacts, totalCount: 2500, perPage: 100, selectionWindowMs }),
    7
  );
});

async function collectAutofixReplay(
  pages,
  {
    totalCount = 2500,
    sampleSize = 2,
    firstPageArtifacts,
    prefixArtifacts = [],
    retry = (fn, client) => fn(client),
  } = {}
) {
  const autofixCalls = [];
  const otherCalls = [];
  const collectionReport = {};
  const firstPage = firstPageArtifacts ?? Array.from({ length: 100 }, (_, index) =>
    artifact(
      index + 1,
      'agents-autofix-metrics',
      new Date(NOW - index * 4 * 60 * 1000).toISOString()
    )
  );
  const client = {
    rest: {
      actions: {
        listArtifactsForRepo: async ({ name, page }) => {
          if (name !== 'agents-autofix-metrics') {
            otherCalls.push(name);
            return name ? emptyExactNameListingResponse() : { data: { artifacts: prefixArtifacts } };
          }
          autofixCalls.push(page);
          const pageArtifacts = page === 1 ? firstPage : pages[page];
          if (pageArtifacts instanceof Error) throw pageArtifacts;
          return { data: { total_count: totalCount, artifacts: pageArtifacts ?? [] } };
        },
        listWorkflowRuns: async () => ({ data: { workflow_runs: [] } }),
      },
    },
  };
  const artifacts = await collectRepoArtifacts({
    github: client,
    owner: 'owner',
    repo: 'repo',
    options: {
      now_ms: NOW,
      selection_window_days: 7,
      exact_name_pages_per_name: sampleSize,
      per_page: 100,
    },
    withRetry: (fn) => retry(fn, client),
    collectionReport,
  });
  return { artifacts, autofixCalls, otherCalls, collectionReport };
}

test('collectRepoArtifacts reaches the fixed page 7 autofix listing after a long first-page gap', async () => {
  const { artifacts, autofixCalls } = await collectAutofixReplay(
    {
      4: [artifact(401, 'agents-autofix-metrics', '2026-04-21T12:00:00Z')],
      7: [artifact(701, 'agents-autofix-metrics', '2026-04-19T12:00:00Z')],
    },
    { firstPageArtifacts: autofixPageWithLongTail() }
  );

  assert.deepEqual(autofixCalls, [1, 7]);
  assert.ok(artifacts.some(({ id }) => id === 701));
});

test('collectRepoArtifacts reads beyond page one when autofix listings cluster on the first page', async () => {
  const selectionWindowMs = NOW - 7 * 24 * 60 * 60 * 1000;
  const firstPageArtifacts = autofixPageWithLongTail();
  firstPageArtifacts[99] = artifact(100, 'agents-autofix-metrics', '2026-04-17T12:00:00Z');
  const windowLastPage = computeWindowLastPage({
    firstPageArtifacts,
    totalCount: 2500,
    perPage: 100,
    selectionWindowMs,
  });
  const inWindowDeepId = 701;
  const { artifacts, autofixCalls } = await collectAutofixReplay(
    {
      7: [artifact(inWindowDeepId, 'agents-autofix-metrics', '2026-04-16T12:00:00Z', {
        updated_at: '2026-04-19T12:00:00Z',
      })],
    },
    { firstPageArtifacts }
  );

  const ids = artifacts.map((item) => Number(item.id));
  assert.ok(windowLastPage > 1);
  assert.ok(
    ids.includes(inWindowDeepId),
    `expected window-bound page ${windowLastPage} in-window autofix artifact, pages=${autofixCalls.join(',')}`
  );
  assert.deepEqual(
    autofixCalls.filter((page, index, pages) => pages.indexOf(page) === index).sort((a, b) => a - b),
    [1, windowLastPage]
  );
  assert.deepEqual(autofixCalls, [1, 7]);
});

test('collectRepoArtifacts recovers an in-window autofix artifact from the midpoint of a stale sample', async () => {
  const { artifacts, autofixCalls, collectionReport } = await collectAutofixReplay({
    13: [artifact(1301, 'agents-autofix-metrics', '2026-04-21T12:00:00Z')],
    25: [artifact(2401, 'agents-autofix-metrics', '2026-04-10T12:00:00Z')],
  });

  assert.ok(artifacts.some(({ id }) => id === 1301), `autofix pages requested: ${autofixCalls}`);
  assert.deepEqual(autofixCalls, [1, 25, 13]);
  assert.equal(collectionReport.listing_api_calls, EXACT_METRICS_ARTIFACTS.size + 3);

  const report = selectMetricsArtifacts(artifacts, { now_ms: NOW, selection_window_days: 7 });
  const selectedIds = report.selected_artifacts.map(({ id }) => id);
  assert.ok(selectedIds.includes(1301));
  assert.ok(!selectedIds.includes(2401));
});

test('collectRepoArtifacts probes only once when the terminal page and midpoint are both empty', async () => {
  const { autofixCalls } = await collectAutofixReplay({});

  assert.deepEqual(autofixCalls, [1, 25, 13]);
});

function serviceUnavailable() {
  return Object.assign(new Error('Service unavailable'), {
    status: 503,
    request: { method: 'GET' },
  });
}

test('collectRepoArtifacts continues the remaining listings after a midpoint exhausts its retries', async (t) => {
  const { withRetry } = require('../github-api-with-retry.js');
  t.mock.method(console, 'error', () => {});
  const { artifacts, autofixCalls, otherCalls, collectionReport } = await collectAutofixReplay(
    { 13: serviceUnavailable() },
    {
      retry: (fn, client) => withRetry(fn, {
        github: client, maxRetries: 1, initialDelay: 0, maxDelay: 0,
      }),
      prefixArtifacts: [artifact(9101, 'codex-cli-freshness-9101', '2026-04-21T12:00:00Z')],
    }
  );

  assert.deepEqual(autofixCalls, [1, 25, 13, 13]);
  const laterNames = [...EXACT_METRICS_ARTIFACTS].filter((name) => name !== 'agents-autofix-metrics');
  assert.deepEqual(otherCalls, [...laterNames.sort(), undefined]);
  assert.equal(collectionReport.listing_api_calls, EXACT_METRICS_ARTIFACTS.size + 2);
  assert.equal(collectionReport.repo_listing_unavailable, undefined);
  assert.deepEqual(collectionReport.window_probes_unavailable, [
    { status: 503, page: 13, name: 'agents-autofix-metrics' },
  ]);
  assert.ok(artifacts.some(({ id }) => id === 1));
  assert.ok(artifacts.some(({ id }) => id === 9101));

  const report = { ...selectMetricsArtifacts(artifacts, { now_ms: NOW }), ...collectionReport };
  assert.match(
    formatSelectionMarkdown(report),
    /Recovery probe unavailable: agents-autofix-metrics \(HTTP 503, page 13\)/
  );
});

test('collectRepoArtifacts still stops exact-name listing when a required sample page is unavailable', async () => {
  const { autofixCalls, otherCalls, collectionReport } = await collectAutofixReplay({
    25: serviceUnavailable(),
  });

  assert.deepEqual(autofixCalls, [1, 25]);
  assert.deepEqual(otherCalls, []);
  assert.deepEqual(collectionReport.repo_listing_unavailable, {
    status: 503,
    page: 25,
    name: 'agents-autofix-metrics',
  });
  assert.equal(collectionReport.window_probes_unavailable, undefined);
});

test('collectRepoArtifacts still rejects when the midpoint fails with a client error', async () => {
  const error = Object.assign(new Error('Bad credentials'), { status: 401 });

  await assert.rejects(collectAutofixReplay({ 13: error }), (caught) => caught === error);
});

test('collectRepoArtifacts keeps the original budget when the terminal page meets the cutoff', async () => {
  const { autofixCalls } = await collectAutofixReplay({
    25: [
      artifact(2401, 'agents-autofix-metrics', '2026-04-18T12:00:00Z'),
      artifact(2402, 'agents-autofix-metrics', '2026-04-17T12:00:00Z'),
    ],
  });

  assert.deepEqual(autofixCalls, [1, 25]);
});

test('collectRepoArtifacts does not request page one again when page two is stale', async () => {
  const { autofixCalls, collectionReport } = await collectAutofixReplay(
    { 2: [artifact(101, 'agents-autofix-metrics', '2026-04-10T12:00:00Z')] },
    { totalCount: 200 }
  );

  assert.deepEqual(autofixCalls, [1, 2]);
  assert.equal(collectionReport.listing_api_calls, EXACT_METRICS_ARTIFACTS.size + 2);
});

test('collectRepoArtifacts keeps the original budget when page one has no known in-window timestamps', async () => {
  const firstPageArtifacts = autofixPageWithLongTail().map(({ id, name }) => artifact(id, name, ''));
  const { autofixCalls } = await collectAutofixReplay({}, { firstPageArtifacts });

  assert.deepEqual(autofixCalls, [1, 25]);
});

test('collectRepoArtifacts samples an unsampled interior page when the midpoint was already sampled', async () => {
  const { autofixCalls } = await collectAutofixReplay({}, { sampleSize: 3 });

  assert.deepEqual(autofixCalls, [1, 13, 25, 7]);
});

test('collectRepoArtifacts keeps the original budget when every interior page was already sampled', async () => {
  const { autofixCalls } = await collectAutofixReplay({}, { totalCount: 300, sampleSize: 3 });

  assert.deepEqual(autofixCalls, [1, 2, 3]);
});

test('bounds exact-name pagination to the reporting window', async () => {
  const keepaliveCalls = [];
  const pageOneArtifacts = Array.from({ length: 100 }, (_, index) =>
    artifact(
      index + 1,
      'keepalive-metrics',
      new Date(NOW - index * 60 * 60 * 1000).toISOString()
    )
  );
  const windowLastPage = computeWindowLastPage({
    firstPageArtifacts: pageOneArtifacts,
    totalCount: 1000,
    perPage: 100,
    selectionWindowMs: NOW - 7 * 24 * 60 * 60 * 1000,
  });
  assert.ok(windowLastPage < 10, `expected window cap below full retention, got ${windowLastPage}`);

  const client = {
    rest: {
      actions: {
        listArtifactsForRepo: async (params) => {
          if (params.name !== 'keepalive-metrics') return emptyExactNameListingResponse();
          keepaliveCalls.push(params.page);
          if (params.page === 1) {
            return { data: { total_count: 1000, artifacts: pageOneArtifacts } };
          }
          const start = (params.page - 1) * params.per_page;
          const artifacts = Array.from({ length: params.per_page }, (_, index) =>
            artifact(
              start + index + 1,
              'keepalive-metrics',
              new Date(NOW - (start + index) * 60 * 60 * 1000).toISOString()
            )
          );
          return { data: { artifacts } };
        },
        listWorkflowRuns: async () => ({ data: { workflow_runs: [] } }),
        listWorkflowRunArtifacts: async () => ({ data: { artifacts: [] } }),
      },
    },
  };

  await collectRepoArtifacts({
    github: client,
    owner: 'owner',
    repo: 'repo',
    options: { now_ms: NOW, exact_name_pages_per_name: 2, per_page: 100 },
    withRetry: (fn) => fn(client),
  });

  assert.ok(
    !keepaliveCalls.includes(10),
    `expected no fetch of retention tail page 10, pages=${keepaliveCalls.join(',')}`
  );
  assert.deepEqual(
    keepaliveCalls.filter((page, index, pages) => pages.indexOf(page) === index).sort((a, b) => a - b),
    [1, windowLastPage]
  );
});

test('finds metrics behind 500 newer artifacts of other names', async () => {
  const keepaliveArtifacts = [
    artifact(1, 'keepalive-metrics', '2026-04-23T12:00:00Z'),
    artifact(2, 'keepalive-metrics', '2026-04-20T12:00:00Z'),
    artifact(3, 'keepalive-metrics', '2026-04-18T12:00:00Z'),
  ];
  const noise = Array.from({ length: 600 }, (_, index) =>
    artifact(10_000 + index, `coverage-noise-${index}`, '2026-04-25T12:00:00Z')
  );
  const client = {
    rest: {
      actions: {
        listArtifactsForRepo: async (params) => {
          if (params.name === 'keepalive-metrics') {
            return { data: { total_count: 3, artifacts: keepaliveArtifacts } };
          }
          if (params.name) return emptyExactNameListingResponse();
          const page = params.page || 1;
          const start = (page - 1) * params.per_page;
          return {
            data: {
              artifacts: noise.slice(start, start + params.per_page),
            },
          };
        },
        listWorkflowRuns: async () => ({ data: { workflow_runs: [] } }),
        listWorkflowRunArtifacts: async () => ({ data: { artifacts: [] } }),
      },
    },
  };

  const artifacts = await collectRepoArtifacts({
    github: client,
    owner: 'owner',
    repo: 'repo',
    options: { now_ms: NOW, max_scan_pages: 5, per_page: 100 },
    withRetry: (fn) => fn(client),
  });
  const report = selectMetricsArtifacts(artifacts, { now_ms: NOW });
  const keepaliveSelected = report.selected_artifacts.filter(
    (selected) => selected.family === 'keepalive-metrics'
  );

  assert.equal(keepaliveSelected.length, 3);
});

// --- Cohesion review A5c: "no producer" is distinct from zero ------------------

const {
  NO_PRODUCER_FAMILIES,
  noProducerFamilies,
} = require('../weekly_metrics_artifacts.js');

function uploadedArtifactFamilies() {
  // Every family named by an upload-artifact `name:` in Workflows' own workflows
  // or in the consumer template, i.e. the fleet's producers.
  const repoRoot = path.resolve(__dirname, '..', '..', '..');
  const dirs = [
    path.join(repoRoot, '.github', 'workflows'),
    path.join(repoRoot, 'templates', 'consumer-repo', '.github', 'workflows'),
  ];
  const produced = new Set();
  for (const dir of dirs) {
    if (!fs.existsSync(dir)) continue;
    for (const file of fs.readdirSync(dir)) {
      if (!/\.ya?ml$/.test(file)) continue;
      const text = fs.readFileSync(path.join(dir, file), 'utf8');
      for (const match of text.matchAll(/^[ \t]*name:[ \t]*['"]?([^'"\n]+)/gm)) {
        // `prefix-${{ github.run_id }}` -> `prefix-x`, which artifactFamily maps.
        const family = artifactFamily(match[1].replace(/\$\{\{[^}]*\}\}/g, 'x').trim());
        if (family) produced.add(family);
      }
    }
  }
  return produced;
}

test('declared no-producer families really have no uploader in the fleet', () => {
  const produced = uploadedArtifactFamilies();
  // the check itself must see real producers, or it proves nothing
  assert.ok(produced.has('keepalive-metrics'), [...produced].join(','));
  assert.ok(produced.has('verifier-terminal-disposition'));
  for (const family of NO_PRODUCER_FAMILIES) {
    assert.ok(!produced.has(family), `${family} now has a producer; remove it from NO_PRODUCER_FAMILIES`);
  }
});

test('every selector family without an uploader is declared as no-producer', () => {
  const produced = uploadedArtifactFamilies();
  const readFamilies = [
    'keepalive-metrics', 'agents-autofix-metrics', 'agents-verifier-metrics',
    'agents-verifier-disposition-metrics', 'codex-cli-freshness', 'pr-source-context',
    'issue-optimizer-metrics', 'issue-intake-format-metrics',
    'verifier-terminal-disposition', 'review-thread-terminal-disposition',
    'bot-comment-auth-coverage-wrapper', 'bot-comment-auth-coverage-reusable',
  ];
  const unproduced = readFamilies.filter((family) => !produced.has(family)).sort();
  assert.deepEqual(unproduced, [...NO_PRODUCER_FAMILIES].sort());
});

test('the weekly report names the no-producer families separately from zero', () => {
  const report = selectMetricsArtifacts(
    [artifact(1, 'keepalive-metrics', '2026-04-25T11:00:00Z')],
    { now_ms: NOW }
  );
  assert.deepEqual(report.no_producer_families, NO_PRODUCER_FAMILIES);
  const markdown = formatSelectionMarkdown(report);
  assert.match(
    markdown,
    /No producer \(nothing in the fleet uploads these, so a zero is not "no activity"\): agents-verifier-disposition-metrics, issue-intake-format-metrics, issue-optimizer-metrics/
  );
  assert.match(markdown, /\| issue-optimizer-metrics \| no producer \| no producer \|/);
  assert.match(markdown, /\| keepalive-metrics \| 1 \| 1 \|/);
});

test('a no-producer family that shows up is reported as found, not hidden', () => {
  const report = selectMetricsArtifacts(
    [artifact(9, 'issue-optimizer-metrics-3', '2026-04-25T11:00:00Z')],
    { now_ms: NOW }
  );
  assert.ok(!report.no_producer_families.includes('issue-optimizer-metrics'));
  assert.match(formatSelectionMarkdown(report), /\| issue-optimizer-metrics \| 1 \| 1 \|/);
  assert.deepEqual(noProducerFamilies(new Map([['issue-optimizer-metrics', 1]])).length, 2);
});

test('the error report still names the no-producer families', () => {
  const report = buildSelectionErrorReport({ now_ms: NOW }, new Error('boom'));
  assert.deepEqual(report.no_producer_families, NO_PRODUCER_FAMILIES);
});
