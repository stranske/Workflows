'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ROOT = path.resolve(__dirname, '../../..');
const LANES = [
  { name: 'agents-autofix-loop', file: '.github/workflows/agents-autofix-loop.yml', step: 'Evaluate gate run' },
  { name: 'agents-81', file: 'templates/consumer-repo/.github/workflows/agents-81-gate-followups.yml', step: 'Evaluate workflow_run' },
];
function stepScript(file, stepName) {
  const text = fs.readFileSync(path.join(ROOT, file), 'utf8');
  const step = text.split(`      - name: ${stepName}\n`)[1];
  assert.ok(step, `${file} must keep "${stepName}"`);
  const block = step.split('          script: |\n')[1].split('\n      - name:')[0];
  return block.split('\n').map((l) => (!l.trim() ? '' : l.slice(12))).join('\n');
}
// scenario: {jobs, moveAtPoll (0=never), gateForNewHead}
async function runLane(lane, scenario) {
  const headSha = 'a'.repeat(40);
  const newHead = 'b'.repeat(40);
  const run = { id: 77, run_attempt: 1, workflow_id: 9, status: 'completed', conclusion: 'failure', event: 'pull_request', head_sha: headSha, html_url: 'https://example.test/runs/77', pull_requests: [{ number: 12 }], actor: { login: 'someone' } };
  let pullCalls = 0;
  const calls = [];
  const summaryLines = [];
  const named = (name, fn) => { const f = async (...a) => { calls.push(name); return fn(...a); }; f.apiName = name; return f; };
  const github = {
    rest: {
      actions: {
        getWorkflowRun: named('getWorkflowRun', async () => ({ data: run })),
        listJobsForWorkflowRun: named('listJobs', async () => ({})),
        listJobsForWorkflowRunAttempt: named('listJobsAttempt', async () => ({})),
        listWorkflowRuns: named('listRuns', async () => ({})),
      },
      pulls: { get: named('pulls.get', async () => {
        pullCalls += 1;
        if (scenario.failPullsAfter != null && pullCalls > scenario.failPullsAfter) throw new Error('api down');
        const elapsedNow = scenario.getElapsedMs ? scenario.getElapsedMs() : 0;
        const movedByTime = scenario.moveAtMs != null && elapsedNow >= scenario.moveAtMs;
        const movedByPoll = scenario.moveAtPoll > 0 && pullCalls > scenario.moveAtPoll;
        const sha = movedByTime || movedByPoll ? newHead : headSha;
        const lbls = scenario.noAgentLabel ? [] : [{ name: 'agent:codex' }];
        if (scenario.pausedAfterFirst && pullCalls > 1) lbls.push({ name: 'agents:paused' });
        const body = scenario.disabledAfterFirst && pullCalls > 1 ? 'autofix: false' : '';
        return { data: { number: 12, state: 'open', draft: false, body, head: { sha, ref: 'codex/x', repo: { full_name: 'octo/repo' } }, labels: lbls } };
      }) },
      issues: { addLabels: named('addLabels', async () => ({})), removeLabel: named('removeLabel', async () => ({})), createComment: named('createComment', async () => ({})) },
    },
    paginate: async (method, params) => {
      calls.push(`paginate:${method.apiName}`);
      if (method.apiName === 'listJobs' || method.apiName === 'listJobsAttempt') return scenario.jobs;
      if (method.apiName === 'listRuns') {
        if (params && params.head_sha === newHead) {
          const gateReady = scenario.gateAtMs == null || (scenario.getElapsedMs ? scenario.getElapsedMs() >= scenario.gateAtMs : true);
          return scenario.gateForNewHead && gateReady ? [{ id: 99, head_sha: newHead }] : [];
        }
        return [run];
      }
      return [];
    },
  };
  const retry = { withRetry: (fn) => fn(github), paginateWithRetry: (...a) => (a.length >= 3 ? a[0].paginate(a[1], a[2]) : github.paginate(a[0], a[1])) };
  retry.createTokenAwareRetry = async () => retry;
  const fakeRequire = (id) => {
    if (id === 'fs') return { ...fs, existsSync: () => true };
    if (id.endsWith('github-api-with-retry.js')) return retry;
    if (id.endsWith('agent_registry.js')) return require(path.join(ROOT, '.github/scripts/agent_registry.js'));
    if (id.endsWith('formatter_first_gate_wait.js')) {
      const prefix = lane.name === 'agents-81' ? 'templates/consumer-repo' : '';
      return require(path.join(ROOT, prefix, '.github/scripts/formatter_first_gate_wait.js'));
    }
    if (id.includes('failed_job_lines.js')) {
      return require(path.join(ROOT, '.github/scripts/failed_job_lines.js'));
    }
    return require(id);
  };
  const outputs = {};
  const core = { info: () => {}, warning: () => {}, debug: () => {}, setFailed: (m) => { outputs.__failed = m; }, setOutput: (k, v) => { outputs[k] = v; },
    summary: { addRaw: (s) => { summaryLines.push(s); return { addEOL: () => ({ write: async () => {} }) }; } } };
  const summaryFile = scenario.useSummaryFile ? path.join(require('node:os').tmpdir(), `ff-summary-${lane.name}-${Date.now()}.md`) : '';
  if (summaryFile) fs.writeFileSync(summaryFile, '');
  const fakeProcess = {
    env: {
      MANUAL_GATE_RUN_ID: '77',
      ...(scenario.useDefaultTimings
        ? {}
        : { FORMATTER_FIRST_MAX_WAIT_MS: '120', FORMATTER_FIRST_POLL_MS: '20' }),
      ...(summaryFile ? { GITHUB_STEP_SUMMARY: summaryFile } : {}),
    },
  };
  const context = { repo: { owner: 'octo', repo: 'repo' }, payload: { workflow_run: run }, actor: 'someone', eventName: 'workflow_run' };
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
  const execute = new AsyncFunction('require', 'github', 'context', 'core', 'process', stepScript(lane.file, lane.step));
  const cwd = process.cwd(); process.chdir(ROOT);
  const started = Date.now();
  try { await execute(fakeRequire, github, context, core, fakeProcess); } finally { process.chdir(cwd); }
  const fileSummary = summaryFile ? fs.readFileSync(summaryFile, 'utf8') : '';
  return { outputs, calls, summary: summaryLines.join('') + fileSummary, elapsed: Date.now() - started, pullCalls };
}
const LINT = [{ id: 1, name: 'python ci / lint-format', conclusion: 'failure', steps: [] }, { id: 2, name: 'summary', conclusion: 'failure', steps: [] }];
const LINT_RUFF = [{ id: 1, name: 'python ci / lint-ruff', conclusion: 'failure', steps: [] }];
for (const lane of LANES) {
  test(`${lane.name}: layout only, head moves + Gate starts -> formatter_first, no agent, no label`, async () => {
    const r = await runLane(lane, { jobs: LINT, moveAtPoll: 1, gateForNewHead: true });
    assert.equal(r.outputs.__failed, undefined);
    assert.equal(r.outputs.should_run, 'false');
    assert.equal(r.outputs.stop_reason, 'formatter_first');
    assert.match(r.summary, /formatter_first/);
    assert.match(r.summary, /waited \d+ms/);
    assert.match(r.outputs.formatter_first_waited_ms, /^\d+$/);
    assert.equal(r.calls.filter((c) => c === 'addLabels').length, 0);
  });
  test(`${lane.name}: formatter_first + waited written to GITHUB_STEP_SUMMARY file`, async () => {
    const r = await runLane(lane, { jobs: LINT, moveAtPoll: 1, gateForNewHead: true, useSummaryFile: true });
    assert.equal(r.outputs.stop_reason, 'formatter_first');
    assert.match(r.summary, /formatter_first: waited \d+ms/);
  });
  test(`${lane.name}: layout only, head moves, no Gate -> stale evaluation stops, no agent, no label`, async () => {
    const r = await runLane(lane, { jobs: LINT_RUFF, moveAtPoll: 1, gateForNewHead: false });
    assert.equal(r.outputs.__failed, undefined);
    assert.equal(r.outputs.should_run, 'false');
    assert.equal(r.outputs.stop_reason, 'head_changed_after_wait');
    assert.match(r.summary, /formatter_first: waited \d+ms; head moved a{40} -> b{40}; no Gate found/);
    assert.match(r.outputs.formatter_first_waited_ms, /^\d+$/);
    assert.equal(r.calls.filter((c) => c === 'addLabels').length, 0);
  });
  test(`${lane.name}: layout only, head stays -> agent starts after wait`, async () => {
    const r = await runLane(lane, { jobs: LINT, moveAtPoll: 0, gateForNewHead: false });
    assert.equal(r.outputs.should_run, 'true');
    assert.match(r.summary, /formatter_first: waited \d+ms; no formatter hit; continuing\./);
    assert.ok(r.elapsed >= 100, `expected wait, got ${r.elapsed}ms`);
    assert.ok(r.pullCalls > 2, `expected polling, got ${r.pullCalls} pulls.get`);
  });
  test(`${lane.name}: layout + failed test -> agent starts at once`, async () => {
    const jobs = [...LINT_RUFF, { id: 3, name: 'python ci', conclusion: 'failure', steps: [{ name: 'pytest', conclusion: 'failure' }] }];
    const r = await runLane(lane, { jobs, moveAtPoll: 1, gateForNewHead: true });
    assert.equal(r.outputs.should_run, 'true');
    assert.ok(r.elapsed < 100, `expected no wait, got ${r.elapsed}ms`);
  });
  test(`${lane.name}: agents:paused added during wait -> no agent, no label`, async () => {
    const r = await runLane(lane, { jobs: LINT, moveAtPoll: 0, gateForNewHead: false, pausedAfterFirst: true });
    assert.equal(r.outputs.should_run, 'false');
    assert.equal(r.outputs.stop_reason, 'agents_paused');
    assert.equal(r.calls.filter((c) => c === 'addLabels').length, 0);
  });
  test(`${lane.name}: autofix disabled during wait -> no agent, no label`, async () => {
    const r = await runLane(lane, { jobs: LINT, noAgentLabel: true, disabledAfterFirst: true });
    assert.equal(r.outputs.should_run, 'false');
    assert.equal(r.outputs.stop_reason, 'autofix_disabled');
    assert.equal(r.calls.filter((c) => c === 'addLabels').length, 0);
  });
  test(`${lane.name}: eligibility recheck API failure -> no agent, no label`, async () => {
    const r = await runLane(lane, { jobs: LINT, moveAtPoll: 0, gateForNewHead: false, failPullsAfter: 1 });
    assert.equal(r.outputs.should_run, 'false');
    assert.equal(r.outputs.stop_reason, 'eligibility_recheck_failed');
    assert.equal(r.calls.filter((c) => c === 'addLabels').length, 0);
  });
  test(`${lane.name}: no layout fault -> agent starts at once`, async () => {
    const jobs = [{ id: 1, name: 'python ci', conclusion: 'failure', steps: [{ name: 'pytest', conclusion: 'failure' }] }];
    const r = await runLane(lane, { jobs, moveAtPoll: 1, gateForNewHead: true });
    assert.equal(r.outputs.should_run, 'true');
    assert.ok(r.elapsed < 100, `expected no wait, got ${r.elapsed}ms`);
  });
  test(`${lane.name}: formatter pushes and Gate appears at 285s -> formatter_first, no escalation, no dispatch`, async () => {
    let nowMs = 0;
    const realDateNow = Date.now;
    const realSetTimeout = globalThis.setTimeout;
    Date.now = () => nowMs;
    globalThis.setTimeout = (callback, ms = 0, ...args) => {
      nowMs += Math.max(0, Number(ms) || 0);
      queueMicrotask(() => callback(...args));
      return 0;
    };
    try {
      const r = await runLane(lane, {
        jobs: LINT,
        noAgentLabel: true,
        useDefaultTimings: true,
        getElapsedMs: () => nowMs,
        moveAtMs: 285000,
        gateAtMs: 285000,
        gateForNewHead: true,
      });
      assert.equal(r.outputs.__failed, undefined);
      assert.equal(r.outputs.should_run, 'false');
      assert.equal(r.outputs.stop_reason, 'formatter_first');
      assert.equal(r.outputs.formatter_first_waited_ms, '300000');
      assert.equal(r.calls.filter((c) => c === 'addLabels').length, 0);
    } finally {
      Date.now = realDateNow;
      globalThis.setTimeout = realSetTimeout;
    }
  });
}
