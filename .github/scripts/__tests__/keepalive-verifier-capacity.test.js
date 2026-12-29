'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { formatStateComment, parseStateComment } = require('../keepalive_state.js');
const { buildGithubStub, buildContext, buildCore } = require('./fixtures/keepalive-loop-test-context.js');

for (const modulePath of [
  '../keepalive_loop',
  '../../../templates/consumer-repo/.github/scripts/keepalive_loop',
]) {
  const {
    heldAgentsFromRouteWeights,
    evaluateKeepaliveLoop,
    updateKeepaliveLoopSummary,
  } = require(modulePath);
  for (const [pendingReason, implementingAgent, verifier] of [
    ['verify-acceptance', 'codex', 'claude'],
    ['verify-acceptance', 'claude', 'codex'],
    ['fix-verification-gaps', 'codex', 'claude'],
    ['fix-verification-gaps', 'claude', 'codex'],
  ]) {
    test(`aggregate shed with pacing ok defers ${pendingReason} until ${verifier} is released (${modulePath})`, async (t) => {
      const receiver = modulePath.includes('templates');
      const originalCwd = process.cwd();
      if (receiver) process.chdir(path.resolve(__dirname, '../../../templates/consumer-repo'));
      t.after(() => process.chdir(originalCwd));
      const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'verifier-capacity-'));
      t.after(() => fs.rmSync(temp, { recursive: true, force: true }));
      const env = {
        GITHUB_WORKFLOW: receiver ? 'Agents Gate Followups' : 'Agents Keepalive Loop',
        KEEPALIVE_METRICS_PATH: path.join(temp, 'metrics.ndjson'),
        ROUTE_WEIGHTS_URL: 'https://route-weights.example.test/current.json',
        HAS_CODEX_AUTH: 'true',
        HAS_CLAUDE_AUTH: 'true',
        HAS_CLAUDE_OAUTH: 'false',
        HAS_CURSOR_AUTH: 'false',
        HAS_MUSE_AUTH: 'false',
        HAS_GEMINI_AUTH: 'false',
      };
      for (const [key, value] of Object.entries(env)) {
        const saved = process.env[key];
        process.env[key] = value;
        t.after(() => {
          if (saved === undefined) delete process.env[key];
          else process.env[key] = saved;
        });
      }
      const pr = {
        number: 5632,
        head: { ref: 'feature/acceptance', sha: 'verify-head' },
        labels: [{ name: `agent:${implementingAgent}` }],
        body: '## Tasks\n- [x] Implement change\n## Acceptance Criteria\n- [x] Gate passes',
      };
      const now = Date.now();
      t.mock.timers.enable({ apis: ['Date'], now });
      const pacingReset = Math.floor(now / 1000) + 60;
      const doc = {
        schema: 'orchestrator.route-weights/v1',
        capacity_schema: 'orchestrator.route-weights-capacity/v1',
        generated_at: new Date().toISOString(),
        capacity: {
          // Keep the fallback held independently of the verifier's shed state.
          [implementingAgent]: { state: 'exhausted' },
          [verifier]: { state: 'shed', pacing: { state: 'ok', period_end: pacingReset } },
        },
        task_types: {
          review: { ranking: [{ agent: verifier, pool_state: 'ok' }] },
          implement: { ranking: [{ agent: verifier, pool_state: 'ok' }] },
        },
      };
      const fetchWeights = t.mock.method(globalThis, 'fetch', async (url) => {
        assert.equal(url, env.ROUTE_WEIGHTS_URL);
        const snapshot = structuredClone(doc);
        return { status: 200, json: async () => snapshot };
      });
      const verification = pendingReason === 'verify-acceptance'
        ? { attempt_count: 1 }
        : { status: 'failed', iteration: 2, attempt_count: 1, last_result: 'failure' };
      const comments = [{ id: 23, body: formatStateComment({ iteration: 2, verification }) }];
      const github = buildGithubStub({
        pr,
        comments,
        workflowRuns: [{ head_sha: pr.head.sha, conclusion: 'success' }],
      });
      const context = buildContext(pr.number);
      const warnings = [];
      const core = { ...buildCore(), warning: (message) => warnings.push(message) };
      const completeHeldRound = async (phase) => {
        const firstAction = github.actions.length;
        const previousReads = fetchWeights.mock.callCount();
        const result = await evaluateKeepaliveLoop({ github, context, core });
        // The runner jobs consume the evaluator's action and agent outputs.
        assert.deepEqual(
          [result.action, result.reason, result.agentType, result.executionProfile],
          ['defer', 'verification-capacity-held', '', null],
          `Keepalive must withhold runner admission for ${pendingReason} ${phase} while ${verifier} is held`,
        );
        assert.equal(fetchWeights.mock.callCount(), previousReads + 1);
        assert.deepEqual([...heldAgentsFromRouteWeights(doc)].sort(), [implementingAgent, verifier].sort());
        assert.deepEqual(result.state.verification, verification);
        await updateKeepaliveLoopSummary({ github, context, core, inputs: {
          pr_number: pr.number,
          action: result.action,
          reason: result.reason,
          iteration: result.iteration,
          gate_conclusion: result.gateConclusion,
          run_result: 'skipped',
          agent_execution_started: false,
        } });
        const roundActions = github.actions.slice(firstAction);
        assert.equal(
          roundActions.some(({ type }) => type === 'workflow-dispatch'),
          false,
          `Keepalive must not dispatch a workflow ${phase} while ${verifier} is held`,
        );
        const summary = roundActions.find(({ type }) => type === 'update' || type === 'create');
        assert.ok(summary, 'each held round must save the pending verification state');
        const state = parseStateComment(summary.body).data;
        assert.deepEqual(state.verification, verification);
        assert.equal(state.iteration, 2);
        assert.match(summary.body, /capacity holds/);
        comments[0].body = summary.body;
      };

      await completeHeldRound('before the pacing reset');
      t.mock.timers.tick(120_000);
      await completeHeldRound('after the pacing reset with the publisher snapshot unchanged');

      doc.generated_at = new Date().toISOString();
      await completeHeldRound('after the publisher refreshes the snapshot with the hold intact');

      for (const releaseState of ['ok', 'warn']) {
        t.mock.timers.tick(60_000);
        doc.generated_at = new Date().toISOString();
        doc.capacity[verifier] = {
          state: releaseState,
          pacing: { state: 'shed', period_end: Math.floor(Date.now() / 1000) + 60 },
        };
        const readsBeforeRelease = fetchWeights.mock.callCount();
        assert.deepEqual([...heldAgentsFromRouteWeights(doc)], [implementingAgent]);
        const resumed = await evaluateKeepaliveLoop({ github, context, core });
        assert.deepEqual(
          [resumed.action, resumed.reason, resumed.agentType],
          ['run', pendingReason, verifier],
          `publisher state ${releaseState} permits verification while pacing forecasts shed`,
        );
        assert.deepEqual(resumed.state.verification, verification);
        assert.equal(fetchWeights.mock.callCount(), readsBeforeRelease + 1);
        assert.equal(warnings.some((message) => /capacity holds unreadable/.test(message)), false,
          'the fresh publisher release must be read successfully');

        t.mock.timers.tick(60_000);
        doc.generated_at = new Date().toISOString();
        doc.capacity[verifier] = { state: 'shed', pacing: { state: 'ok', period_end: pacingReset } };
        await completeHeldRound(`after the publisher changes ${releaseState} back to shed on the same head`);
      }

      doc.capacity[verifier].state = 'exhausted';
      doc.generated_at = new Date(Date.now() - 15 * 86_400_000).toISOString();
      const stale = await evaluateKeepaliveLoop({ github, context, core });
      assert.equal(stale.action, 'run');
      assert.equal(stale.agentType, verifier);
      assert.ok(warnings.some((message) => /capacity holds unreadable, none applied.*stale/.test(message)));

      // Legacy weights can rank agents for review but omit them for implementation.
      const unavailable = [{ agent: 'codex', state: 'exhausted' }, { agent: 'claude', state: 'exhausted' }];
      const healthy = unavailable.map((row) => ({ ...row, state: 'ok' }));
      const taskTypes = {
        review: { ranking: unavailable },
        implement: { ranking: [{ agent: 'gemini', pool_state: 'ok' }] },
        testgen: { ranking: unavailable },
      };
      delete doc.capacity;
      doc.generated_at = new Date().toISOString();
      doc.task_types = taskTypes;
      const assertRouting = async (action, message) => {
        const result = await evaluateKeepaliveLoop({ github, context, core });
        const expected = action === 'defer'
          ? ['defer', 'verification-capacity-held', '']
          : ['run', pendingReason, verifier];
        assert.deepEqual([result.action, result.reason, result.agentType], expected, message);
      };
      await assertRouting('defer', 'review-row holds apply to both verification and gap repair');

      taskTypes.implement.ranking = healthy;
      await assertRouting('defer', 'a healthy implementation row cannot cancel a review hold');

      taskTypes.review.ranking = healthy;
      taskTypes.implement.ranking = unavailable;
      await assertRouting(pendingReason === 'verify-acceptance' ? 'run' : 'defer',
        'implementation-only holds affect gap repair but not verification');

      taskTypes.review.ranking = unavailable;
      doc.capacity = { codex: { state: 'ok' }, claude: 'ok' };
      await assertRouting('run', 'authoritative capacity wins over both legacy holds');

      delete doc.capacity;
      taskTypes.review.ranking = healthy;
      taskTypes.implement.ranking = [{ agent: 'codex' }, { agent: 'claude' }];
      doc.pools = { codex: 'exhausted', claude: 'exhausted' };
      await assertRouting('run', 'affirmative row state wins over lower-precedence legacy maps');
      delete doc.pools;
      await assertRouting('run', 'a hold in an unrelated task family has no effect');
    });
  }
}
