'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const WORKFLOW = [
  'jobs:',
  '  run-codex:',
  '  run-claude:',
  '  run-cursor:',
  '  run-muse:',
  '',
].join('\n');

const REGISTRY = {
  agents: {
    codex: { runner_workflow: 'c.yml', capabilities: { pr_keepalive: true } },
    claude: { runner_workflow: 'cl.yml', capabilities: { pr_keepalive: true } },
    cursor: {
      runner_workflow: 'cu.yml',
      independent_verifier: ['claude', 'codex'],
      capabilities: { pr_keepalive: true },
    },
    muse: {
      runner_workflow: 'm.yml',
      independent_verifier: ['claude', 'codex'],
      capabilities: { pr_keepalive: true },
    },
    gemini: { runner_workflow: 'g.yml', capabilities: { pr_keepalive: true } },
    aider: { runner_workflow: '', capabilities: { pr_keepalive: false } },
  },
};

const ALL_AUTH = {
  HAS_CODEX_AUTH: 'true',
  HAS_CLAUDE_AUTH: 'true',
  HAS_CURSOR_AUTH: 'true',
  HAS_MUSE_AUTH: 'true',
};

for (const modulePath of [
  '../keepalive_loop',
  '../../../templates/consumer-repo/.github/scripts/keepalive_loop',
]) {
  const {
    resolveIndependentVerifier,
    heldAgentsFromRouteWeights,
  } = require(modulePath);
  const resolve = (overrides) =>
    resolveIndependentVerifier({
      registry: REGISTRY,
      env: ALL_AUTH,
      workflowText: WORKFLOW,
      ...overrides,
    });

  test(`the verification step never runs on the implementing agent (${modulePath})`, () => {
    for (const agentType of ['codex', 'claude', 'cursor', 'muse']) {
      const result = resolve({ agentType });
      assert.notEqual(result.agent, agentType, `${agentType} verified itself`);
    }
    assert.equal(resolve({ agentType: 'codex' }).agent, 'claude');
    assert.equal(resolve({ agentType: 'claude' }).agent, 'codex');
  });

  test(`a less proven agent is verified by either proven agent at random (${modulePath})`, () => {
    for (const agentType of ['cursor', 'muse']) {
      assert.equal(resolve({ agentType, random: () => 0 }).agent, 'claude');
      assert.equal(resolve({ agentType, random: () => 0.99 }).agent, 'codex');
      assert.equal(resolve({ agentType, random: () => 0.5 }).source, 'registry-random');
    }
    const seen = new Set();
    for (let i = 0; i < 200; i += 1) seen.add(resolve({ agentType: 'muse' }).agent);
    assert.deepEqual([...seen].sort(), ['claude', 'codex']);
  });

  test(`random choice never lands on an agent without credentials (${modulePath})`, () => {
    for (const r of [0, 0.5, 0.99]) {
      const result = resolve({
        agentType: 'cursor',
        random: () => r,
        env: { ...ALL_AUTH, HAS_CLAUDE_AUTH: 'false' },
      });
      assert.equal(result.agent, 'codex');
    }
  });

  test(`a declared alternate without credentials is skipped, not chosen (${modulePath})`, () => {
    const result = resolve({
      agentType: 'cursor',
      env: { ...ALL_AUTH, HAS_CLAUDE_AUTH: 'false' },
    });
    assert.equal(result.agent, 'codex');
    assert.equal(result.source, 'registry');
  });

  test(`Claude OAuth alone counts as Claude credentials (${modulePath})`, () => {
    const result = resolve({
      agentType: 'muse',
      env: { HAS_MUSE_AUTH: 'true', HAS_CLAUDE_OAUTH: 'true' },
      registry: {
        agents: { ...REGISTRY.agents, muse: { ...REGISTRY.agents.muse, independent_verifier: '' } },
      },
    });
    assert.equal(result.agent, 'claude');
  });

  test(`an agent with a declared runner but no job in this workflow is not chosen (${modulePath})`, () => {
    const result = resolve({
      agentType: 'cursor',
      workflowText: '  run-codex:\n  run-cursor:\n',
      env: ALL_AUTH,
    });
    assert.equal(result.agent, 'codex');
  });

  test(`with no other usable agent the implementing agent is kept and flagged (${modulePath})`, () => {
    const result = resolve({ agentType: 'muse', env: { HAS_MUSE_AUTH: 'true' } });
    assert.equal(result.agent, 'muse');
    assert.equal(result.source, 'none-available');
  });

  test(`an agent the router has shed is never chosen to verify (${modulePath})`, () => {
    const heldAgents = new Set(['codex']);
    for (const agentType of ['cursor', 'muse', 'gemini']) {
      for (const r of [0, 0.5, 0.99]) {
        const result = resolve({ agentType, random: () => r, heldAgents });
        assert.notEqual(result.agent, 'codex', `${agentType} r=${r} picked held codex`);
        assert.notEqual(result.agent, agentType);
      }
    }
    // The historical Claude -> Codex pairing yields to the hold too (PA#2560, 2026-11-30).
    const claude = resolve({ agentType: 'claude', heldAgents });
    assert.notEqual(claude.agent, 'codex');
    assert.notEqual(claude.agent, 'claude');
  });

  test(`with every alternate held the implementing agent is kept and flagged (${modulePath})`, () => {
    const result = resolve({
      agentType: 'muse',
      heldAgents: new Set(['codex', 'claude', 'cursor', 'gemini']),
    });
    assert.equal(result.agent, 'muse');
    assert.equal(result.source, 'none-available');
  });

  test(`a repository verifier_agent overrides everything (${modulePath})`, () => {
    const result = resolve({
      agentType: 'cursor', configuredVerifier: 'Muse', heldAgents: new Set(['muse']),
    });
    assert.equal(result.agent, 'muse');
    assert.equal(result.source, 'config');
  });
  test('automatic verification defers when both implementing and historical runners are held (' + modulePath + ')', () => {
    const heldAgents = new Set(['codex', 'claude']);
    for (const agentType of heldAgents) {
      assert.deepEqual(resolve({
        agentType, heldAgents, env: { HAS_CODEX_AUTH: 'true', HAS_CLAUDE_AUTH: 'true' },
      }), { agent: '', source: 'capacity-held' });
    }
  });

  test('a held implementer cannot use a historical alternate without credentials (' + modulePath + ')', () => {
    assert.deepEqual(resolve({
      agentType: 'codex',
      heldAgents: new Set(['codex']),
      env: { HAS_CODEX_AUTH: 'true' },
    }), { agent: '', source: 'capacity-held' });
  });

  test('verification reads the router legacy states and canonical precedence (' + modulePath + ')', () => {
    assert.deepEqual(
      [...heldAgentsFromRouteWeights({
        capacity: {
          codex: { state: 'ok', pacing: { state: 'shed' } },
          claude: 'warn',
          cursor: 'warn',
          gemini: 'shed',
        },
      })],
      ['gemini'],
    );

    for (const [agent, blockedState] of [
      ['codex', 'exhausted'],
      ['codex', 'shed'],
      ['claude', 'rate_limited'],
      ['codex', 'missing_credentials'],
      ['cursor', 'shed'],
    ]) {
      for (const doc of [
        { capacity: { [agent]: blockedState } },
        { capacity: { [` ${agent[0].toUpperCase()}${agent.slice(1)} `]: { state: blockedState.toUpperCase() } } },
        { pools: { [agent]: blockedState } },
        { pool_capacity: { [agent]: { state: ` ${blockedState.toUpperCase()} ` } } },
        ...[
          { pool_state: blockedState },
          { poolState: blockedState },
          { capacity: { state: blockedState } },
          { capacity_state: blockedState },
          { state: blockedState },
        ].map((hint) => ({ task_types: { review: { ranking: [{ agent, ...hint }] } } })),
      ]) {
        assert.deepEqual([...heldAgentsFromRouteWeights(doc, ['review'])], [agent], JSON.stringify(doc));
      }
    }

    const doc = {
      capacity: { codex: { state: 'ok' } },
      pools: { codex: 'exhausted' },
      task_types: {
        implement: { ranking: [{ agent: 'claude', pool_state: 'exhausted' }] },
        review: { ranking: [{ agent: 'codex', pool_state: 'exhausted' }] },
      },
    };
    assert.deepEqual([...heldAgentsFromRouteWeights(doc, ['review'])], []);
    assert.deepEqual([...heldAgentsFromRouteWeights(doc, ['implement'])], ['claude']);
  });

  test('fresh aggregate unavailability survives an elapsed nested pacing reset (' + modulePath + ')', () => {
    const elapsedReset = Math.floor(Date.now() / 1000) - 60;
    for (const [agent, state] of [['codex', 'exhausted'], ['codex', 'shed'], ['cursor', 'shed']]) {
      for (const pacingState of ['ok', 'shed']) {
        const doc = {
          capacity: {
            [agent]: { state, pacing: { state: pacingState, period_end: elapsedReset } },
            claude: { state: 'ok', pacing: { state: 'ok', period_end: elapsedReset } },
          },
        };
        assert.deepEqual([...heldAgentsFromRouteWeights(doc)], [agent]);
        doc.capacity[agent].state = 'ok';
        assert.equal(heldAgentsFromRouteWeights(doc).size, 0);
      }
    }
  });

  test('the prior numeric timestamp call still reads an aggregate hold (' + modulePath + ')', () => {
    const timestamp = Date.parse('2026-12-02T19:30:00Z');
    const doc = {
      capacity: {
        codex: { state: 'exhausted', pacing: { state: 'ok', period_end: timestamp / 1000 - 60 } },
        cursor: { state: 'shed', pacing: { state: 'ok', period_end: timestamp / 1000 - 60 } },
      },
    };
    assert.deepEqual([...heldAgentsFromRouteWeights(doc, timestamp)].sort(), ['codex', 'cursor']);
  });
}

test('the real registry loader yields lists the resolver honours', () => {
  const { loadAgentRegistry } = require('../agent_registry');
  for (const file of ['.github/agents/registry.yml', 'templates/consumer-repo/.github/agents/registry.yml']) {
    const registry = loadAgentRegistry({ registryPath: path.join(__dirname, '../../..', file) });
    for (const agent of ['cursor', 'muse']) {
      assert.deepEqual(registry.agents[agent].independent_verifier, ['claude', 'codex'], `${file} ${agent}`);
    }
  }
});

test('a flow-list string, as the loader would hand it, is split', () => {
  const { resolveIndependentVerifier } = require('../keepalive_loop');
  const registry = { agents: { ...REGISTRY.agents, cursor: { ...REGISTRY.agents.cursor, independent_verifier: '[claude, codex]' } } };
  const base = { agentType: 'cursor', registry, env: ALL_AUTH, workflowText: WORKFLOW };
  assert.equal(resolveIndependentVerifier({ ...base, random: () => 0 }).source, 'registry-random');
  assert.equal(resolveIndependentVerifier({ ...base, random: () => 0.99 }).agent, 'codex');
});

test('the router holds unavailable pools with no reset time recorded', () => {
  const { heldAgentsFromRouteWeights } = require('../keepalive_loop');
  // A stale or unreadable export (fetchRouteWeights returns null) holds nothing.
  assert.equal(heldAgentsFromRouteWeights(null).size, 0);
  assert.equal(heldAgentsFromRouteWeights({}).size, 0);
  // An unavailable pool with no end time still holds while fresh.
  assert.deepEqual([...heldAgentsFromRouteWeights({ capacity: { codex: 'shed', claude: 'warn' } })], ['codex']);
  assert.deepEqual([...heldAgentsFromRouteWeights({ capacity: { cursor: 'shed' } })], ['cursor']);
  assert.deepEqual([...heldAgentsFromRouteWeights({ capacity: { cursor: { state: 'shed', pacing: null } } })], ['cursor']);
  assert.deepEqual(
    [...heldAgentsFromRouteWeights({ capacity: { cursor: { state: 'shed', pacing: { period_end: null } } } })],
    ['cursor'],
  );
  assert.deepEqual([...heldAgentsFromRouteWeights({ capacity: { codex: { state: 'exhausted', pacing: null } } })], ['codex']);
});
