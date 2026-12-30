'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const {
  measureFormatterFirst,
  resolveAgentStarted,
} = require('../../../scripts/formatter_first_effect.js');

const job = (name, conclusion, steps = []) => ({ name, conclusion, steps, status: 'completed' });
const invocation = (agent, conclusion) => ({
  name: `Run ${agent}`,
  started_at: '2026-12-30T00:00:00Z',
  conclusion,
});

function redGate(id, autofixJobs = [job('Prepare autofix context', 'success')]) {
  return {
    gate_run_id: id,
    gate_jobs: [job('Python CI / lint-format', 'failure'), job('summary', 'failure')],
    autofix_jobs: autofixJobs,
  };
}

test('counts only the first ten formatter-only Gates and passes at two starts', () => {
  const mixed = redGate(1);
  mixed.gate_jobs.push(job('Python CI / pytest', 'timed_out'));
  const summaryOnly = redGate(2);
  summaryOnly.gate_jobs.shift();
  const records = [mixed, summaryOnly, ...Array.from({ length: 11 }, (_, i) => redGate(i + 3))];
  records[2].gate_jobs[0] = job('Python CI / lint-ruff', 'failure');
  records[2].autofix_jobs = [job('Run Codex autofix / Codex (autofix)', 'success', [
    invocation('Codex', 'success'),
  ])];
  records[3].autofix_jobs = [job('Run Muse autofix / Muse (autofix)', 'cancelled', [
    invocation('Muse', 'cancelled'),
  ])];
  records.at(-1).autofix_jobs = records[2].autofix_jobs;

  const result = measureFormatterFirst(records);
  assert.equal(result.status, 'pass');
  assert.equal(result.agent_starts, 2);
  assert.deepEqual(result.sample.map(({ gate_run_id }) => gate_run_id),
    [3, 4, 5, 6, 7, 8, 9, 10, 11, 12]);
});

test('fails at three starts and excludes skipped invocations and setup failures', () => {
  const records = Array.from({ length: 10 }, (_, i) => redGate(i + 1));
  const agentJob = 'Run Claude autofix / Claude (autofix)';
  for (const record of records.slice(0, 3)) {
    record.autofix_jobs = [job(agentJob, 'failure', [invocation('Claude', 'failure')])];
  }
  records[3].autofix_jobs = [job(agentJob, 'failure', [invocation('Claude', 'skipped')])];
  records[4].autofix_jobs = [job(agentJob, 'failure')];

  const result = measureFormatterFirst(records);
  assert.equal(result.status, 'fail');
  assert.equal(result.agent_starts, 3);
  assert.deepEqual(result.sample.slice(3, 5).map(({ agent_started }) => agent_started),
    [false, false]);
});

test('leaves the effect pending for a short sample or a missing follow-up', () => {
  const records = Array.from({ length: 11 }, (_, i) => redGate(i + 1));
  assert.equal(measureFormatterFirst(records.slice(0, 9)).status, 'pending');
  records[0].autofix_jobs = null;
  records[1].autofix_jobs[0].status = 'in_progress';

  const result = measureFormatterFirst(records);
  assert.equal(result.status, 'pending');
  assert.deepEqual(result.sample.slice(0, 2), [
    { gate_run_id: 1, agent_started: null },
    { gate_run_id: 2, agent_started: null },
  ]);
  assert.equal(result.sample.at(-1).gate_run_id, 10);
});

test('resolveAgentStarted preserves an observed start and uses a stop receipt when jobs are missing', () => {
  const agentJob = 'Run Codex autofix / Codex (autofix)';
  const jobs = [job(agentJob, 'success', [invocation('Codex', 'success')])];
  assert.equal(resolveAgentStarted(jobs, 'formatter_first'), true);
  assert.equal(resolveAgentStarted(null, 'formatter_first'), false);
  assert.equal(resolveAgentStarted(null, ''), null);
});

test('measureFormatterFirst counts formatter_first metrics as no agent start', () => {
  const records = Array.from({ length: 10 }, (_, i) => redGate(i + 1));
  records[0].autofix_stop_reason = 'formatter_first';
  records[0].autofix_jobs = null;
  const result = measureFormatterFirst(records);
  assert.equal(result.status, 'pass');
  assert.equal(result.agent_starts, 0);
});

test('rejects duplicate Gates and incomplete Gate job evidence', () => {
  assert.throws(() => measureFormatterFirst([redGate(1), redGate(1)]), /duplicate Gate run ID/);
  const record = redGate(2);
  record.gate_jobs[0].status = 'in_progress';
  assert.throws(() => measureFormatterFirst([record]), /Incomplete Gate job evidence/);
});
