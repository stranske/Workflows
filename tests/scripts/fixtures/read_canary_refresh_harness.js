#!/usr/bin/env node
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { execFile } = require('node:child_process');
const { promisify } = require('node:util');

const execFileAsync = promisify(execFile);

async function main() {
  const input = JSON.parse(fs.readFileSync(0, 'utf8'));
  const {
    repoRoot,
    baselineSha,
    sourceSha,
    registeredRepositories,
    expectedCanaries,
  } = input;

  const workflowsRoot = path.resolve(__dirname, '../../..');
  const digestScript = path.join(workflowsRoot, 'scripts/consumer_sync/consumer_delivery_digest.py');
  const python = process.env.PYTHON || 'python3';
  const deliveryPayload = require(path.join(
    workflowsRoot, '.github/scripts/consumer_sync/consumer_delivery_digest',
  ));

  deliveryPayload.readDeliveryPayload = async (sha, repositories, refreshPlan) => {
    const repos = [...new Set(repositories)].sort();
    const { stdout } = await execFileAsync(python, [
      digestScript, '--ref', sha, '--repos', repos.join(','), '--repo-root', repoRoot,
    ], { maxBuffer: 16 * 1024 * 1024, timeout: 120000 });
    const payload = JSON.parse(stdout);
    if (!/^sha256:[a-f0-9]{64}$/.test(payload.digest) || !payload.files) {
      throw new Error('canary_delivery_digest_invalid');
    }
    return deliveryPayload.scopedDeliveryPayload(
      payload,
      refreshPlan?.plan_scope === 'source-delta' ? refreshPlan : null,
    );
  };

  const { readCanaryRefreshState } = require(path.join(
    workflowsRoot, '.github/scripts/consumer_sync/maint71_merge_sync_prs',
  ));
  const context = {
    repo: { owner: 'owner', repo: 'Workflows' },
    payload: { repository: { default_branch: 'main' } },
  };

  const priorRun = {
    id: 501,
    head_branch: 'main',
    head_sha: baselineSha,
    status: 'completed',
    conclusion: 'success',
    run_started_at: '2026-12-22T05:00:00Z',
    created_at: '2026-12-22T05:00:00Z',
    updated_at: '2026-12-22T05:05:00Z',
    display_title:
      `Maint 68 canary auto source=${baselineSha} candidates=* dry=false guard=delivery-v1`,
  };
  const authorizedJobs = [{
    steps: [{ name: 'Authorize canary payload mutation', conclusion: 'success' }],
  }];

  const client = {
    rest: {
      repos: {
        getCommit: async () => ({ data: { sha: sourceSha } }),
        getContent: async () => ({
          data: {
            content: Buffer.from(JSON.stringify({
              canaries: expectedCanaries.map((repo) => ({ repo })),
            })).toString('base64'),
          },
        }),
      },
      actions: {
        listWorkflowRuns: async ({ status, branch }) => ({
          data: {
            workflow_runs: status ? [] : (branch ? [priorRun] : [priorRun]),
          },
        }),
        listJobsForWorkflowRun: () => {},
      },
      pulls: { list: async () => ({ data: [] }) },
    },
    paginate: async (_method, params) => (
      Number(params.run_id) === priorRun.id ? authorizedJobs : []
    ),
  };

  const state = await readCanaryRefreshState({
    withRetry: (fn) => fn(client),
    context,
    expectedCanaries,
    registeredRepositories,
    planScope: 'full',
    sourceSha,
  });

  process.stdout.write(JSON.stringify({
    allowed: state.eligible,
    delivery_repositories: state.delivery_repositories || [],
    canary_digest_unchanged: Boolean(state.canary_digest_unchanged),
  }));
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});