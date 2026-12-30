#!/usr/bin/env node
'use strict';

const path = require('node:path');
const { readRetainedArchive } = require('../.github/scripts/verifier_pending_execution.js');
const {
  isFormatterOnlyFailure,
  measureFormatterFirst,
  SAMPLE_SIZE,
} = require('./formatter_first_effect.js');

const DEFAULT_GATE_WORKFLOW = 'pr-00-gate.yml';
const DEFAULT_AUTOFIX_WORKFLOW = 'agents-autofix-loop.yml';
const DEFAULT_MAX_PAGES = 25;
const AUTOFIX_MATCH_WINDOW_MS = 15 * 60 * 1000;
const AUTOFIX_METRICS_ARTIFACT = 'agents-autofix-metrics';
const AUTOFIX_METRICS_FILE = 'autofix-metrics.ndjson';

function mapJobsFromApi(jobs) {
  return (jobs || []).map((job) => ({
    name: job.name,
    conclusion: job.conclusion || '',
    status: job.status || '',
    steps: (job.steps || []).map((step) => ({
      name: step.name,
      conclusion: step.conclusion || '',
      started_at: step.started_at || '',
    })),
  }));
}

function parseAutofixMetricsNdjson(bytes) {
  if (!bytes) {
    return null;
  }
  const lines = bytes.toString('utf8').split('\n').map((line) => line.trim()).filter(Boolean);
  if (lines.length === 0) {
    return null;
  }
  try {
    return JSON.parse(lines[lines.length - 1]);
  } catch {
    return null;
  }
}

async function readAutofixMetrics(octokit, owner, repo, runId) {
  const { data } = await octokit.rest.actions.listWorkflowRunArtifacts({
    owner, repo, run_id: runId, name: AUTOFIX_METRICS_ARTIFACT,
  });
  const artifacts = data.artifacts.filter(({ name, expired }) =>
    name === AUTOFIX_METRICS_ARTIFACT && !expired);
  if (artifacts.length !== 1) return null;

  let archive;
  try {
    ({ data: archive } = await octokit.rest.actions.downloadArtifact({
      owner, repo, artifact_id: artifacts[0].id, archive_format: 'zip',
    }));
  } catch (error) {
    // An artifact can expire between the inventory and download requests.
    if (error.status === 404 || error.status === 410) return null;
    throw error;
  }

  try {
    const files = readRetainedArchive(Buffer.from(archive), { maxEntries: 1, maxBytes: 65536 });
    const metrics = parseAutofixMetricsNdjson(files.get(AUTOFIX_METRICS_FILE));
    if (!metrics) {
      return null;
    }
    return {
      gateRunId: metrics.workflow_run_id,
      stopReason: metrics.stop_reason || '',
    };
  } catch {
    return null;
  }
}

/**
 * Build Gate records in completion order for measureFormatterFirst.
 * Stops after the tenth formatter-only Gate unless stopAfterSample is false.
 */
async function collectFormatterFirstRecords(sources, options = {}) {
  const {
    gateRuns,
    getGateJobs,
    getAutofixRunsForGate,
    getAutofixJobs,
  } = sources;
  const stopAfterSample = options.stopAfterSample !== false;

  if (!Array.isArray(gateRuns)) {
    throw new Error('gateRuns must be an array.');
  }

  const records = [];
  let formatterOnlyCount = 0;

  for (const gateRun of gateRuns) {
    const gateJobs = mapJobsFromApi(await getGateJobs(gateRun));
    const formatterOnly = isFormatterOnlyFailure(gateJobs);
    const autofixRun = formatterOnly && getAutofixRunsForGate
      ? await getAutofixRunsForGate(gateRun)
      : null;
    const autofixJobs = autofixRun ? mapJobsFromApi(await getAutofixJobs(autofixRun)) : null;
    const autofixStopReason =
      autofixRun && sources.getAutofixMetricsForRun
        ? (await sources.getAutofixMetricsForRun(autofixRun))?.stopReason || ''
        : autofixRun?.autofix_stop_reason || '';

    records.push({
      gate_run_id: gateRun.id,
      autofix_run_id: autofixRun?.id ?? null,
      gate_jobs: gateJobs,
      autofix_jobs: autofixJobs,
      autofix_stop_reason: autofixStopReason,
    });

    if (formatterOnly) {
      formatterOnlyCount += 1;
      if (stopAfterSample && formatterOnlyCount >= SAMPLE_SIZE) {
        break;
      }
    }
  }

  return records;
}

async function resolveWorkflowNumericId(octokit, owner, repo, workflowFile) {
  const { data } = await octokit.rest.actions.getWorkflow({
    owner,
    repo,
    workflow_id: workflowFile,
  });
  return data.id;
}

async function listFailedGateRunsChronological(octokit, owner, repo, options) {
  const {
    gateWorkflowFile = DEFAULT_GATE_WORKFLOW,
    since,
    maxPages = DEFAULT_MAX_PAGES,
  } = options;
  const rolloutTime = Date.parse(since);
  if (!Number.isFinite(rolloutTime)) {
    throw new Error('Provide the formatter-first rollout timestamp with --since.');
  }
  const workflowId = await resolveWorkflowNumericId(octokit, owner, repo, gateWorkflowFile);
  const collected = [];

  for (let page = 1; page <= maxPages; page += 1) {
    const { data } = await octokit.rest.actions.listWorkflowRuns({
      owner,
      repo,
      workflow_id: workflowId,
      event: 'pull_request',
      status: 'failure',
      created: `>=${new Date(rolloutTime).toISOString()}`,
      per_page: 100,
      page,
    });
    if (data.total_count >= 1000 || data.total_count > maxPages * 100) {
      throw new Error('The GitHub run inventory cannot cover the full period since rollout.');
    }
    collected.push(...data.workflow_runs);
    if (collected.length === data.total_count) {
      break;
    }
    if (data.workflow_runs.length < 100 || page === maxPages) {
      throw new Error('The GitHub run inventory is incomplete.');
    }
  }

  collected.sort((a, b) => new Date(a.updated_at) - new Date(b.updated_at));
  return collected;
}

function createOctokitSources(octokit, owner, repo, options = {}) {
  const {
    autofixWorkflowFile = DEFAULT_AUTOFIX_WORKFLOW,
  } = options;
  let autofixWorkflowIdPromise;

  const autofixWorkflowId = () => {
    if (!autofixWorkflowIdPromise) {
      autofixWorkflowIdPromise = resolveWorkflowNumericId(octokit, owner, repo, autofixWorkflowFile);
    }
    return autofixWorkflowIdPromise;
  };

  return {
    getGateJobs: (run) => octokit.paginate(octokit.rest.actions.listJobsForWorkflowRun, {
      owner, repo, run_id: run.id, per_page: 100,
    }),
    getAutofixRunsForGate: async (gateRun) => {
      const gateCompleted = Date.parse(gateRun.updated_at);
      if (Number.isNaN(gateCompleted)) return null;
      const from = new Date(gateCompleted - 5000).toISOString();
      const through = new Date(gateCompleted + AUTOFIX_MATCH_WINDOW_MS).toISOString();
      // The time window finds candidates. The metrics artifact supplies the
      // upstream run ID, which the follow-up's own commit cannot identify.
      const candidateRuns = await octokit.paginate(octokit.rest.actions.listWorkflowRuns, {
        owner,
        repo,
        workflow_id: await autofixWorkflowId(),
        event: 'workflow_run',
        status: 'completed',
        created: `${from}..${through}`,
        per_page: 100,
      });
      let match = null;
      for (const run of candidateRuns) {
        const metrics = await readAutofixMetrics(octokit, owner, repo, run.id);
        const gateId = metrics?.gateRunId;
        if (gateId !== gateRun.id && gateId !== String(gateRun.id)) continue;
        if (match) return null;
        match = { ...run, autofix_stop_reason: metrics?.stopReason || '' };
      }
      return match;
    },
    // A rerun can skip the agent after an earlier attempt already started it.
    getAutofixJobs: (run) => octokit.paginate(octokit.rest.actions.listJobsForWorkflowRun, {
      owner, repo, run_id: run.id, filter: 'all', per_page: 100,
    }),
    getAutofixMetricsForRun: async (autofixRun) => ({
      stopReason: autofixRun.autofix_stop_reason || '',
    }),
  };
}

async function collectFormatterFirstRecordsLive(octokit, owner, repo, options = {}) {
  const gateRuns = await listFailedGateRunsChronological(octokit, owner, repo, options);
  const sources = createOctokitSources(octokit, owner, repo, options);
  return collectFormatterFirstRecords({ gateRuns, ...sources }, options);
}

function parseArgs(argv) {
  const out = {
    collect: false,
    owner: process.env.GITHUB_REPOSITORY_OWNER || 'stranske',
    repo: (process.env.GITHUB_REPOSITORY || 'stranske/Workflows').split('/').pop() || 'Workflows',
    since: process.env.FORMATTER_FIRST_EFFECT_SINCE || '',
    gateWorkflow: DEFAULT_GATE_WORKFLOW,
    autofixWorkflow: DEFAULT_AUTOFIX_WORKFLOW,
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--collect') {
      out.collect = true;
    } else if (arg === '--owner' && argv[i + 1]) {
      out.owner = argv[++i];
    } else if (arg === '--repo' && argv[i + 1]) {
      out.repo = argv[++i];
    } else if (arg === '--since' && argv[i + 1]) {
      out.since = argv[++i];
    } else if (arg === '--gate-workflow' && argv[i + 1]) {
      out.gateWorkflow = argv[++i];
    } else if (arg === '--autofix-workflow' && argv[i + 1]) {
      out.autofixWorkflow = argv[++i];
    }
  }
  return out;
}

async function runLiveMeasurement(argv) {
  const token = process.env.GH_TOKEN || process.env.GITHUB_TOKEN;
  if (!token) {
    throw new Error('GH_TOKEN or GITHUB_TOKEN is required for --collect.');
  }
  const args = parseArgs(argv);
  let Octokit;
  try {
    Octokit = require(path.join(__dirname, '../.github/scripts/node_modules/@octokit/rest')).Octokit;
  } catch {
    Octokit = require('@octokit/rest').Octokit;
  }
  const octokit = new Octokit({ auth: token });
  const records = await collectFormatterFirstRecordsLive(octokit, args.owner, args.repo, {
    since: args.since,
    gateWorkflowFile: args.gateWorkflow,
    autofixWorkflowFile: args.autofixWorkflow,
  });
  const result = measureFormatterFirst(records);
  process.stdout.write(`${JSON.stringify({ ...result, records }, null, 2)}\n`);
  process.exitCode = { pass: 0, fail: 1, pending: 2 }[result.status];
}

if (require.main === module && process.argv.includes('--collect')) {
  runLiveMeasurement(process.argv.slice(2)).catch((error) => {
    process.stderr.write(`${error.message}\n`);
    process.exitCode = 2;
  });
}

module.exports = {
  AUTOFIX_MATCH_WINDOW_MS,
  collectFormatterFirstRecords,
  collectFormatterFirstRecordsLive,
  createOctokitSources,
  listFailedGateRunsChronological,
  mapJobsFromApi,
  parseAutofixMetricsNdjson,
};
