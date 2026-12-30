#!/usr/bin/env node
'use strict';

const path = require('node:path');
const {
  isFormatterOnlyFailure,
  measureFormatterFirst,
  SAMPLE_SIZE,
} = require('./formatter_first_effect.js');

const DEFAULT_GATE_WORKFLOW = 'pr-00-gate.yml';
const DEFAULT_AUTOFIX_WORKFLOW = 'agents-autofix-loop.yml';
const DEFAULT_MAX_PAGES = 25;
const AUTOFIX_MATCH_WINDOW_MS = 15 * 60 * 1000;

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

function findAutofixRunForGate(gateRun, autofixRuns) {
  if (!gateRun?.updated_at || !Array.isArray(autofixRuns) || !autofixRuns.length) {
    return null;
  }
  const gateMs = new Date(gateRun.updated_at).getTime();
  if (Number.isNaN(gateMs)) return null;

  const candidates = autofixRuns.filter((run) => {
    if (run.event && run.event !== 'workflow_run') return false;
    if (gateRun.head_sha && run.head_sha && run.head_sha !== gateRun.head_sha) return false;
    const createdMs = new Date(run.created_at).getTime();
    if (Number.isNaN(createdMs)) return false;
    return createdMs >= gateMs - 5000 && createdMs <= gateMs + AUTOFIX_MATCH_WINDOW_MS;
  });
  candidates.sort((a, b) => new Date(a.created_at) - new Date(b.created_at));
  return candidates[0] || null;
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
    let autofixJobs = null;
    if (typeof getAutofixRunsForGate === 'function') {
      const autofixRun = await getAutofixRunsForGate(gateRun);
      if (autofixRun) {
        autofixJobs = mapJobsFromApi(await getAutofixJobs(autofixRun));
      }
    }

    records.push({
      gate_run_id: gateRun.id,
      gate_jobs: gateJobs,
      autofix_jobs: autofixJobs,
    });

    if (isFormatterOnlyFailure(gateJobs)) {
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
    since = '',
    maxPages = DEFAULT_MAX_PAGES,
  } = options;
  const workflowId = await resolveWorkflowNumericId(octokit, owner, repo, gateWorkflowFile);
  const collected = [];

  for (let page = 1; page <= maxPages; page += 1) {
    const params = {
      owner,
      repo,
      workflow_id: workflowId,
      status: 'completed',
      per_page: 100,
      page,
    };
    if (since) {
      params.created = `>=${since}`;
    }
    const { data } = await octokit.rest.actions.listWorkflowRuns(params);
    const batch = (data.workflow_runs || []).filter((run) => run.conclusion === 'failure');
    collected.push(...batch);
    if (!data.workflow_runs?.length || data.workflow_runs.length < 100) {
      break;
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
    getGateJobs: async (gateRun) => {
      const { data } = await octokit.rest.actions.listJobsForWorkflowRun({
        owner,
        repo,
        run_id: gateRun.id,
        per_page: 100,
      });
      return data.jobs || [];
    },
    getAutofixRunsForGate: async (gateRun) => {
      const workflowId = await autofixWorkflowId();
      const { data } = await octokit.rest.actions.listWorkflowRuns({
        owner,
        repo,
        workflow_id: workflowId,
        head_sha: gateRun.head_sha,
        event: 'workflow_run',
        per_page: 30,
      });
      return findAutofixRunForGate(gateRun, data.workflow_runs || []);
    },
    getAutofixJobs: async (autofixRun) => {
      const { data } = await octokit.rest.actions.listJobsForWorkflowRun({
        owner,
        repo,
        run_id: autofixRun.id,
        per_page: 100,
      });
      return data.jobs || [];
    },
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
  findAutofixRunForGate,
  listFailedGateRunsChronological,
  mapJobsFromApi,
};