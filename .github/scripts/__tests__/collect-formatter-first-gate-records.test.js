'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const {
  collectFormatterFirstRecords,
  findAutofixRunForGate,
  mapJobsFromApi,
} = require('../../../scripts/collect_formatter_first_gate_records.js');
const { measureFormatterFirst } = require('../../../scripts/formatter_first_effect.js');

const job = (name, conclusion, steps = []) => ({
  name,
  conclusion,
  status: 'completed',
  steps,
});

test('findAutofixRunForGate picks the first workflow_run after the Gate completes', () => {
  const gate = { id: 10, head_sha: 'a'.repeat(40), updated_at: '2026-12-30T12:00:00Z' };
  const runs = [
    { id: 1, event: 'workflow_run', head_sha: gate.head_sha, created_at: '2026-12-30T11:59:50Z' },
    { id: 2, event: 'workflow_run', head_sha: gate.head_sha, created_at: '2026-12-30T12:00:05Z' },
    { id: 3, event: 'workflow_run', head_sha: gate.head_sha, created_at: '2026-12-30T12:05:00Z' },
    { id: 4, event: 'workflow_dispatch', head_sha: gate.head_sha, created_at: '2026-12-30T12:01:00Z' },
  ];
  assert.equal(findAutofixRunForGate(gate, runs)?.id, 2);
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
    getAutofixRunsForGate: async () => null,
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