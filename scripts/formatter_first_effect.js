#!/usr/bin/env node
'use strict';

const { readFileSync } = require('node:fs');

const SAMPLE_SIZE = 10;
const MAX_AGENT_STARTS = 2;

function isFormatterOnlyFailure(jobs) {
  const failedJobs = jobs
    .filter(({ conclusion }) => ['failure', 'timed_out'].includes(conclusion))
    .map(({ name }) => name.trim().toLowerCase())
    .filter((name) => name !== 'summary' && !name.endsWith('/ summary'));
  return failedJobs.length > 0 && failedJobs.every((name) =>
    name.endsWith('lint-format') || name.endsWith('lint-ruff'));
}

function agentStarted(jobs) {
  if (!Array.isArray(jobs) || jobs.length === 0 || jobs.some((job) =>
    job.status !== 'completed' || typeof job.name !== 'string' || !Array.isArray(job.steps))) {
    return null;
  }

  return jobs.some(({ name, steps }) => {
    const agent = /^Run (\S+) autofix(?: \/ |$)/.exec(name)?.[1];
    return agent && steps.some((step) => step.name === `Run ${agent}` &&
      Boolean(step.started_at) && step.conclusion !== 'skipped');
  });
}

function resolveAgentStarted(autofixJobs, stopReason) {
  const started = agentStarted(autofixJobs);
  // A stop receipt can describe a later attempt than an observed agent invocation.
  if (started === null && stopReason === 'formatter_first') {
    return false;
  }
  return started;
}

// Supply post-rollout PR Gate runs in completion order, one record per run ID.
// gate_jobs is the complete jobs array for the red Gate attempt. autofix_jobs
// contains jobs from all attempts of the matching automatic Agents 67 follow-up. The root
// autofix-metrics artifact's workflow_run_id identifies the upstream Gate run.
// Set autofix_jobs to null if the follow-up evidence is unavailable.
function measureFormatterFirst(records) {
  if (!Array.isArray(records)) throw new Error('Expected an array of Gate records.');

  const gateIds = new Set();
  const sample = [];
  for (const {
    gate_run_id: id,
    gate_jobs: gateJobs,
    autofix_jobs: autofixJobs,
    autofix_stop_reason: stopReason,
  } of records) {
    if (!Number.isSafeInteger(id) || id < 1 || gateIds.has(id)) {
      throw new Error(`Invalid or duplicate Gate run ID: ${id}`);
    }
    gateIds.add(id);
    if (!Array.isArray(gateJobs) || gateJobs.length === 0 || gateJobs.some((job) =>
      job.status !== 'completed' || typeof job.name !== 'string' || !job.conclusion)) {
      throw new Error(`Incomplete Gate job evidence for run ${id}`);
    }
    if (!isFormatterOnlyFailure(gateJobs)) continue;

    sample.push({ gate_run_id: id, agent_started: resolveAgentStarted(autofixJobs, stopReason) });
    if (sample.length === SAMPLE_SIZE) break;
  }

  const starts = sample.filter(({ agent_started }) => agent_started === true).length;
  const complete = sample.length === SAMPLE_SIZE && sample.every(({ agent_started }) =>
    agent_started !== null);
  return {
    status: complete ? (starts <= MAX_AGENT_STARTS ? 'pass' : 'fail') : 'pending',
    agent_starts: starts,
    sample,
  };
}

if (require.main === module) {
  // Usage: node scripts/formatter_first_effect.js < gate-records.json
  try {
    const result = measureFormatterFirst(JSON.parse(readFileSync(0, 'utf8')));
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    process.exitCode = { pass: 0, fail: 1, pending: 2 }[result.status];
  } catch (error) {
    process.stderr.write(`${error.message}\n`);
    process.exitCode = 2;
  }
}

module.exports = {
  measureFormatterFirst,
  isFormatterOnlyFailure,
  agentStarted,
  resolveAgentStarted,
  SAMPLE_SIZE,
  MAX_AGENT_STARTS,
};
