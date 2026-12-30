'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { execFile } = require('node:child_process');
const { mkdtempSync, rmSync, writeFileSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { promisify } = require('node:util');
const {
  collectFormatterFirstRecords,
  collectFormatterFirstRecordsLive,
  createOctokitSources,
  mapJobsFromApi,
} = require('../../../scripts/collect_formatter_first_gate_records.js');
const { measureFormatterFirst } = require('../../../scripts/formatter_first_effect.js');

const job = (name, conclusion, steps = []) => ({
  name,
  conclusion,
  status: 'completed',
  steps,
});

async function metricsArchive(t, gateId, stopReason = '') {
  const directory = mkdtempSync(path.join(tmpdir(), 'formatter-first-metrics-'));
  t.after(() => rmSync(directory, { recursive: true, force: true }));
  const file = 'autofix-metrics.ndjson';
  const metrics = { workflow_run_id: gateId, stop_reason: stopReason };
  writeFileSync(path.join(directory, file), JSON.stringify(metrics) + '\n');
  const { stdout } = await promisify(execFile)('zip', ['-q', '-', file], {
    cwd: directory, encoding: 'buffer',
  });
  return stdout;
}

const gate = { id: 10, head_sha: 'a'.repeat(40), updated_at: '2026-12-30T12:00:00Z' };
const since = '2026-12-30T11:00:00Z';

function actionsClient({ candidateRuns, archives, gateInventory, earlierAutofixJobs = [] }) {
  const actions = {
    getWorkflow: async ({ workflow_id: file }) => ({
      data: { id: file === 'pr-00-gate.yml' ? 100 : 200 },
    }),
    listWorkflowRuns: async (params) => {
      if (params.workflow_id === 100) {
        assert.equal(params.event, 'pull_request');
        assert.equal(params.status, 'failure');
        assert.equal(params.created, '>=2026-12-30T11:00:00.000Z');
        return { data: gateInventory ?? { workflow_runs: [gate], total_count: 1 } };
      }
      assert.equal(params.workflow_id, 200);
      assert.equal(params.event, 'workflow_run');
      assert.equal(params.created, '2026-12-30T11:59:55.000Z..2026-12-30T12:15:00.000Z');
      assert.equal(params.head_sha, undefined);
      return { data: { workflow_runs: candidateRuns } };
    },
    listWorkflowRunArtifacts: async ({ run_id: runId, name }) => {
      assert.equal(name, 'agents-autofix-metrics');
      return { data: { artifacts: archives.has(runId) ? [{ id: runId, name, expired: false }] : [] } };
    },
    downloadArtifact: async ({ artifact_id: artifactId, archive_format: format }) => {
      assert.equal(format, 'zip');
      return { data: archives.get(artifactId) };
    },
    listJobsForWorkflowRun: async ({ run_id: runId, filter }) => {
      if (runId === gate.id) {
        assert.equal(filter, undefined);
        return { data: { jobs: [job('Python CI / lint-format', 'failure'), job('summary', 'failure')] } };
      }
      assert.equal(runId, 31);
      const latestJobs = [job('Prepare autofix context', 'success')];
      const jobs = filter === 'all' ? [...latestJobs, ...earlierAutofixJobs] : latestJobs;
      return { data: { jobs } };
    },
  };
  return {
    rest: { actions },
    paginate: async (method, params) => {
      const { data } = await method(params);
      return data.workflow_runs ?? data.jobs;
    },
  };
}

test('live collection uses the metrics Gate ID when nearby workflow runs overlap', async (t) => {
  const octokit = actionsClient({
    candidateRuns: [
      { id: 29, head_sha: gate.head_sha },
      { id: 30, head_sha: gate.head_sha },
      { id: 31, head_sha: 'b'.repeat(40) },
    ],
    archives: new Map([[30, await metricsArchive(t, '11')], [31, await metricsArchive(t, '10')]]),
  });
  const records = await collectFormatterFirstRecordsLive(octokit, 'owner', 'repo', { since });
  assert.equal(records[0].autofix_run_id, 31);
  assert.deepEqual(measureFormatterFirst(records).sample, [{ gate_run_id: 10, agent_started: false }]);
});

test('a formatter-first rerun does not hide an earlier agent start for the same Gate', async (t) => {
  const octokit = actionsClient({
    candidateRuns: [{ id: 31, run_attempt: 2 }],
    archives: new Map([[31, await metricsArchive(t, '10', 'formatter_first')]]),
    earlierAutofixJobs: [job('Run Codex autofix / Codex (autofix)', 'cancelled', [{
      name: 'Run Codex',
      started_at: '2026-12-30T12:03:00Z',
      conclusion: 'cancelled',
    }])],
  });
  const records = await collectFormatterFirstRecordsLive(octokit, 'owner', 'repo', { since });
  const result = measureFormatterFirst(records);
  assert.equal(result.agent_starts, 1);
  assert.deepEqual(result.sample, [{ gate_run_id: 10, agent_started: true }]);
});

test('live collection leaves missing or ambiguous Gate associations unknown', async (t) => {
  const archive = await metricsArchive(t, '10');
  const candidateRuns = [{ id: 30 }, { id: 31 }];
  for (const archives of [
    new Map([[30, Buffer.from('invalid archive')]]),
    new Map([[30, archive], [31, archive]]),
  ]) {
    const sources = createOctokitSources(actionsClient({ candidateRuns, archives }), 'owner', 'repo');
    assert.equal(await sources.getAutofixRunsForGate(gate), null);
  }
});

test('live collection requires a rollout timestamp and a complete run inventory', async () => {
  const octokit = actionsClient({ gateInventory: { workflow_runs: [gate], total_count: 2 } });
  await assert.rejects(collectFormatterFirstRecordsLive(octokit, 'owner', 'repo'), /rollout timestamp/);
  await assert.rejects(
    collectFormatterFirstRecordsLive(octokit, 'owner', 'repo', { since }),
    /inventory is incomplete/,
  );
});

test('collectFormatterFirstRecords stops after ten formatter-only Gates in order', async () => {
  const nonFormatter = Array.from({ length: 9 }, (_, i) => ({
    id: i + 1,
    head_sha: `${i}`.padStart(40, '0'),
    updated_at: `2026-12-30T12:${String(i).padStart(2, '0')}:00Z`,
  }));
  const formatter = Array.from({ length: 11 }, (_, i) => ({
    id: 100 + i,
    head_sha: 'e'.repeat(40),
    updated_at: `2026-12-30T13:${String(i).padStart(2, '0')}:00Z`,
  }));
  const gateRuns = [...nonFormatter, ...formatter];
  const jobsForGate = (gateRun) => (
    gateRun.id >= 100
      ? [job('Python CI / lint-format', 'failure'), job('summary', 'failure')]
      : [job('Python CI / pytest', 'failure'), job('summary', 'failure')]
  );

  const records = await collectFormatterFirstRecords({
    gateRuns,
    getGateJobs: async (gateRun) => jobsForGate(gateRun),
    getAutofixRunsForGate: async (gateRun) => {
      assert.ok(gateRun.id >= 100, 'mixed failures need no autofix evidence');
      return null;
    },
    getAutofixJobs: async () => [],
  });

  assert.equal(records.length, 19);
  assert.equal(records.filter((r) => r.gate_jobs.some((j) => j.name.includes('lint-format'))).length, 10);
  assert.equal(measureFormatterFirst(records).status, 'pending');
});

test('collector plus measurer passes when at most two lint-only Gates start an agent', async () => {
  const gateRuns = Array.from({ length: 10 }, (_, i) => ({
    id: i + 101,
    head_sha: 'f'.repeat(40),
    updated_at: `2026-12-30T13:${String(i).padStart(2, '0')}:00Z`,
  }));
  const invocation = (agent) => ({
    name: `Run ${agent}`,
    started_at: '2026-12-30T13:00:00Z',
    conclusion: 'success',
  });

  const records = await collectFormatterFirstRecords({
    gateRuns,
    getGateJobs: async () => [job('python ci / lint-ruff', 'failure'), job('summary', 'failure')],
    getAutofixRunsForGate: async (gateRun) => ({ id: gateRun.id + 1000, gate_id: gateRun.id }),
    getAutofixJobs: async (autofixRun) => {
      if (autofixRun.gate_id <= 102) {
        return [job('Run Codex autofix / Codex (autofix)', 'success', [invocation('Codex')])];
      }
      return [job('Prepare autofix context', 'success')];
    },
  });

  const measured = measureFormatterFirst(records);
  assert.equal(measured.status, 'pass');
  assert.equal(measured.agent_starts, 2);
  assert.equal(mapJobsFromApi([{ name: 'x', conclusion: 'failure', status: 'completed', steps: [] }]).length, 1);
});
