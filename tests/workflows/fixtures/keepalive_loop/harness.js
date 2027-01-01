#!/usr/bin/env node
'use strict';

const fs = require('fs');
const path = require('path');

const { evaluateKeepaliveLoop } = require('../../../../.github/scripts/keepalive_loop.js');

function loadScenario(scenarioPath) {
  const resolved = path.resolve(process.cwd(), scenarioPath);
  return JSON.parse(fs.readFileSync(resolved, 'utf8'));
}

function buildMockGithub({ pr, gateConclusion, runId, jobs, logs, rateLimit }) {
  const now = Math.floor(Date.now() / 1000);
  const defaultRateLimit = rateLimit || {
    core: {
      remaining: 5000,
      limit: 5000,
      reset: now + 3600,
    },
  };
  
  return {
    paginate: async (fn, params) => (await fn(params)).data,
    rest: {
      issues: {
        listComments: async () => ({ data: [] }),
      },
      pulls: {
        get: async () => ({ data: pr }),
      },
      actions: {
        listWorkflowRuns: async (args = {}) => args.workflow_id === 'agents-verify-to-new-pr.yml'
          && args.event === 'workflow_dispatch'
          ? { data: { total_count: 0, workflow_runs: [] } }
          : ({
          data: {
            workflow_runs: [
              {
                conclusion: gateConclusion,
                id: runId,
                head_sha: pr.head.sha,
              },
            ],
          },
        }),
        listJobsForWorkflowRun: async () => ({
          data: {
            jobs,
          },
        }),
        downloadJobLogsForWorkflowRun: async () => ({
          data: logs,
        }),
      },
      rateLimit: {
        get: async () => ({
          data: {
            resources: defaultRateLimit,
          },
        }),
      },
    },
  };
}

async function main() {
  const scenarioPath = process.argv[2];
  if (!scenarioPath) {
    console.error('Usage: node harness.js <scenario.json>');
    process.exit(2);
  }

  let scenario;
  try {
    scenario = loadScenario(scenarioPath);
  } catch (error) {
    console.error('Failed to load scenario:', error.message);
    process.exit(2);
  }

  const prNumber = Number(scenario.pr_number) || 101;
  const pr = {
    state: 'open',
    id: 100000 + prNumber,
    node_id: `PR_rate_limit_fixture_${prNumber}`,
    number: prNumber,
    head: {
      ref: scenario.pr_ref || 'feature/keepalive-rate-limit',
      sha: scenario.pr_sha || 'abc123def456',
    },
    labels: (scenario.labels || ['agent:codex']).map((label) => ({ name: label })),
    body: scenario.body || [
      '### Scope',
      'Keepalive continues until tasks are done.',
      '',
      '### Tasks',
      '- [ ] Check rate limits',
      '',
      '### Acceptance Criteria',
      '- [ ] Rate limit handling verified',
    ].join('\n'),
  };

  const runId = Number(scenario.run_id) || 404;
  const gateConclusion = scenario.gate_conclusion || 'cancelled';
  const jobs = Array.isArray(scenario.jobs)
    ? scenario.jobs
    : [{ id: 9001, status: 'completed', conclusion: 'cancelled' }];
  const logs = scenario.logs || 'Rate limit exceeded while fetching workflow logs.';
  const rateLimit = scenario.rateLimit || null;

  const github = buildMockGithub({ pr, gateConclusion, runId, jobs, logs, rateLimit });
  const context = {
    runId: runId + 1000,
    runAttempt: 1,
    repo: { owner: 'octo-org', repo: 'octo-repo' },
    eventName: 'pull_request',
    payload: { pull_request: { number: prNumber } },
  };
  const core = {
    info: () => {},
    warning: () => {},
  };

  const result = await evaluateKeepaliveLoop({ github, context, core });
  process.stdout.write(JSON.stringify(result));
}

main();
