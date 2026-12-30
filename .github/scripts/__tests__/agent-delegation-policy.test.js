/**
 * Tests for agent_delegation_policy.js
 */

'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const {
  decideNextAgent,
  checkPrerequisites,
  calculateEffectiveness,
  detectStall,
  getExplicitAgentFromLabels,
  formatDelegationSummary,
  loadRouteWeights,
  loadRouteWeightsWithStatus,
  formatRouteWeightsStatus,
  selectAgentFromRouteWeights,
  ROUTE_WEIGHT_TASK_TYPES,
} = require('../agent_delegation_policy.js');

const mockRegistry = {
  default_agent: 'codex',
  agents: {
    codex: {
    required_secrets: ['CODEX_AUTH_JSON'],
    runner_workflow: '.github/workflows/reusable-codex-run.yml',
    capabilities: { pr_keepalive: true },
    },
    claude: {
      required_secrets: ['CLAUDE_CODE_OAUTH_TOKEN', 'CLAUDE_AUTH_JSON'],
    required_secrets_mode: 'any',
    runner_workflow: '.github/workflows/reusable-claude-run.yml',
    capabilities: { pr_keepalive: true },
    },
  },
};

const mockSecrets = {
  CODEX_AUTH_JSON: 'present',
  CLAUDE_CODE_OAUTH_TOKEN: 'present',
};

test('checkPrerequisites returns available=true when secrets present', () => {
  const result = checkPrerequisites({
    agent: 'codex',
    agentConfig: mockRegistry.agents.codex,
    secrets: mockSecrets,
  });

  assert.equal(result.available, true);
  assert.equal(result.reason, 'prerequisites-met');
});

test('checkPrerequisites returns available=false when secret missing', () => {
  const result = checkPrerequisites({
    agent: 'codex',
    agentConfig: mockRegistry.agents.codex,
    secrets: {},
  });

  assert.equal(result.available, false);
  assert.equal(result.reason, 'missing-secret-CODEX_AUTH_JSON');
});

test('checkPrerequisites returns available=false when agent disabled', () => {
  const result = checkPrerequisites({
    agent: 'gemini',
    agentConfig: {
      enabled: false,
      required_secrets: ['GEMINI_OAUTH_CREDS'],
    },
    secrets: { GEMINI_OAUTH_CREDS: 'present' },
  });

  assert.equal(result.available, false);
  assert.equal(result.reason, 'agent-disabled');
});

test('checkPrerequisites with mode=any returns available=true when one secret present', () => {
  const result = checkPrerequisites({
    agent: 'claude',
    agentConfig: mockRegistry.agents.claude,
    secrets: { CLAUDE_CODE_OAUTH_TOKEN: 'present' },
  });

  assert.equal(result.available, true);
  assert.equal(result.reason, 'prerequisites-met');
});

test('checkPrerequisites with mode=any returns available=true with fallback secret', () => {
  const result = checkPrerequisites({
    agent: 'claude',
    agentConfig: mockRegistry.agents.claude,
    secrets: { CLAUDE_AUTH_JSON: 'present' },
  });

  assert.equal(result.available, true);
  assert.equal(result.reason, 'prerequisites-met');
});

test('checkPrerequisites with mode=any returns available=false when no secrets present', () => {
  const result = checkPrerequisites({
    agent: 'claude',
    agentConfig: mockRegistry.agents.claude,
    secrets: {},
  });

  assert.equal(result.available, false);
});

test('calculateEffectiveness returns effective=true when commits made with green gate', () => {
  const history = [
    { iteration: 16, commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 17, commits: 1, tasks: 0, gate: 'pass' },
    { iteration: 18, commits: 0, tasks: 0, gate: 'pending' },
  ];

  const result = calculateEffectiveness({ history, lookbackRounds: 3 });

  assert.equal(result.effective, true);
  assert.equal(result.commits, 1);
  assert.ok(result.summary.includes('1 commits'));
});

test('churn without checkbox progress is not effective', () => {
  const history = [
    { iteration: 16, commits: 1, tasks: 0, gate: 'fail' },
    { iteration: 17, commits: 1, tasks: 0, gate: 'pending' },
    { iteration: 18, commits: 1, tasks: 0, gate: 'fail' },
  ];

  const result = calculateEffectiveness({ history, lookbackRounds: 3 });

  assert.equal(result.effective, false);
  assert.equal(result.commits, 3);
  assert.equal(result.tasks, 0);
  assert.equal(result.gatePassed, false);
});

test('calculateEffectiveness returns effective=true when tasks completed', () => {
  const history = [
    { iteration: 16, commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 17, commits: 0, tasks: 2, gate: 'pending' },
    { iteration: 18, commits: 0, tasks: 0, gate: 'pending' },
  ];

  const result = calculateEffectiveness({ history, lookbackRounds: 3 });

  assert.equal(result.effective, true);
  assert.equal(result.tasks, 2);
  assert.ok(result.summary.includes('2 tasks'));
});

// Semantics intentionally changed for #2268: a commit-less green Gate is NOT
// progress. A normal `run` dispatch only happens on a green Gate, so a stuck
// agent records gate:'pass' every round; counting that as effective made the
// stall detector unable to fire. gatePassed is still reported for visibility.
test('calculateEffectiveness does NOT count a commit-less gate pass as effective', () => {
  const history = [
    { iteration: 16, commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 17, commits: 0, tasks: 0, gate: 'pass' },
    { iteration: 18, commits: 0, tasks: 0, gate: 'pending' },
  ];

  const result = calculateEffectiveness({ history, lookbackRounds: 3 });

  assert.equal(result.effective, false);
  assert.equal(result.gatePassed, true);
  assert.ok(result.summary.includes('gate passed'));
});

test('calculateEffectiveness returns effective=false when no progress', () => {
  const history = [
    { iteration: 16, commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 17, commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 18, commits: 0, tasks: 0, gate: 'fail' },
  ];

  const result = calculateEffectiveness({ history, lookbackRounds: 3 });

  assert.equal(result.effective, false);
  assert.equal(result.commits, 0);
  assert.equal(result.tasks, 0);
  assert.equal(result.gatePassed, false);
  assert.equal(result.summary, 'no progress');
});

test('detectStall returns isStalled=true when threshold exceeded', () => {
  const history = [
    { iteration: 16, commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 17, commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 18, commits: 0, tasks: 0, gate: 'fail' },
  ];

  const result = detectStall({ history, threshold: 3 });

  assert.equal(result.isStalled, true);
  assert.equal(result.consecutiveRounds, 3);
  assert.ok(result.reason.includes('3 rounds, no progress'));
});

test('stalls after two zero-progress rounds', () => {
  const history = [
    { iteration: 17, commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 18, commits: 0, tasks: 0, gate: 'fail' },
  ];

  const result = detectStall({ history });
  const explicitResult = detectStall({ history, threshold: 2 });

  assert.equal(result.isStalled, true);
  assert.equal(result.consecutiveRounds, 2);
  assert.equal(explicitResult.isStalled, true);
  assert.equal(explicitResult.consecutiveRounds, 2);
});

// #2268 deliberate-break gate: a 3-round zero-commit green-gate history MUST
// produce isStalled=true. Restoring the old `|| round.gate === 'pass'` progress
// test in detectStall makes this case come back isStalled=false (the green gates
// reset the counter), proving this test catches the gate-pass-as-progress poison.
test('detectStall fires after 3 zero-commit green-gate rounds', () => {
  const history = [
    { iteration: 16, commits: 0, tasks: 0, gate: 'pass' },
    { iteration: 17, commits: 0, tasks: 0, gate: 'pass' },
    { iteration: 18, commits: 0, tasks: 0, gate: 'pass' },
  ];

  const result = detectStall({ history, threshold: 3 });

  assert.equal(result.isStalled, true);
  assert.equal(result.consecutiveRounds, 3);
});

test('detectStall returns isStalled=false when progress in last round', () => {
  const history = [
    { iteration: 16, commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 17, commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 18, commits: 1, tasks: 0, gate: 'pass' },
  ];

  const result = detectStall({ history, threshold: 3 });

  assert.equal(result.isStalled, false);
  assert.equal(result.reason, 'progress-detected');
});

test('getExplicitAgentFromLabels returns agent key from agent:* label', () => {
  const labels = ['bug', 'agent:codex', 'priority-high'];
  const result = getExplicitAgentFromLabels(labels, mockRegistry.agents);

  assert.equal(result, 'codex');
});

test('getExplicitAgentFromLabels handles label objects with name property', () => {
  const labels = [{ name: 'agent:claude' }, { name: 'bug' }];
  const result = getExplicitAgentFromLabels(labels, mockRegistry.agents);

  assert.equal(result, 'claude');
});

test('getExplicitAgentFromLabels returns null if no agent labels present', () => {
  const labels = ['bug', 'priority-high'];
  const result = getExplicitAgentFromLabels(labels, mockRegistry.agents);

  assert.equal(result, null);
});

test('decideNextAgent returns default agent on initial selection', () => {
  const result = decideNextAgent({
    state: { iteration: 1 },
    labels: ['agent:auto'],
    secrets: mockSecrets,
    registry: mockRegistry,
  });

  assert.equal(result.agent, 'codex');
  assert.equal(result.reason, 'initial-selection');
  assert.equal(result.shouldSwitch, false);
});

for (const policyPath of [
  '../agent_delegation_policy.js',
  '../../../templates/consumer-repo/.github/scripts/agent_delegation_policy.js',
]) {
  const policy = require(policyPath);
  const initialOptions = {
    state: { current_agent: '', iteration: 1 },
    labels: ['agent:auto'],
    secrets: mockSecrets,
    registry: mockRegistry,
  };

  test(`initial selection excludes active receipts even with healthy pools (${policyPath})`, () => {
    const receipt = {
      provider: 'codex', completed_at: new Date().toISOString(),
      completion: { reason: 'rate_limited' },
    };
    // The latest terminal result may be a different provider's failure. Older
    // backoff remains authoritative until TTL expiry or measured progress.
    const completion = { provider: 'claude', completion: { reason: 'failed' },
      rate_limit_receipts: [receipt] };
    for (const selection of ['label', 'ranking', 'exploration', 'default']) {
      const decision = policy.decideNextAgent({
        ...initialOptions, completion,
        labels: ['agent:auto', 'agents:tried-codex',
          ...(selection === 'label' ? ['agent:codex'] : [])],
        routeWeights: {
          pools: { codex: 'ok', claude: 'ok' },
          task_types: { implement: { evidence_ok: selection !== 'default',
            ranking: [{ agent: 'codex' }, { agent: 'claude' }] } },
          exploration: { rate: 1, challengers: { implement: 'codex' } },
        },
      });
      assert.equal(decision.agent, 'claude', selection);
      assert.ok(!decision.alternatives.includes('codex'));
    }
    const blocked = policy.decideNextAgent({ ...initialOptions, completion,
      runnableAgents: ['codex'] });
    assert.equal(blocked.agent, '');
    assert.equal(blocked.reason, 'no-agents-available');

    const { RATE_LIMIT_RECEIPT_TTL_HOURS } = require('../rate_limit_receipt');
    const expired = { ...receipt, completed_at: new Date(Date.now() -
      (RATE_LIMIT_RECEIPT_TTL_HOURS * 60 * 60 + 1) * 1000).toISOString() };
    const eligible = policy.decideNextAgent({ ...initialOptions,
      completion: { ...completion, rate_limit_receipts: [expired] } });
    assert.equal(eligible.agent, 'codex', 'expired receipt must reopen initial routing');
    const progressed = policy.decideNextAgent({ ...initialOptions,
      completion: { provider: 'claude', completion: { reason: 'progressed' },
        rate_limit_receipts: [] } });
    assert.equal(progressed.agent, 'codex', 'loader clears backoffs on measured progress');
  });

  test(`initial selection excludes blocked pools from every selection path (${policyPath})`, () => {
    for (const poolState of ['rate_limited', 'exhausted', 'missing_credentials']) {
      for (const selection of ['label', 'ranking', 'exploration', 'default']) {
        const decision = policy.decideNextAgent({
          ...initialOptions,
          labels: selection === 'label' ? ['agent:auto', 'agent:codex'] : ['agent:auto'],
          routeWeights: {
            capacity: { codex: { state: poolState }, claude: { state: 'ok' } },
            task_types: {
              implement: {
                evidence_ok: selection !== 'default',
                ranking: [{ agent: 'codex' }, { agent: 'claude' }],
              },
            },
            exploration: { rate: 1, challengers: { implement: 'codex' } },
          },
        });
        assert.equal(decision.agent, 'claude', `${selection}: ${poolState}`);
        assert.equal(decision.shouldSwitch, false);
        assert.deepEqual(decision.alternatives, []);
      }
    }

    // For non-exempt agents, shed still excludes the agent from every selection path.
    const cursorRegistry = {
      default_agent: 'cursor',
      agents: {
        cursor: {
          required_secrets: ['CURSOR_API_KEY'],
          runner_workflow: '.github/workflows/reusable-cursor-run.yml',
          capabilities: { pr_keepalive: true },
        },
        claude: mockRegistry.agents.claude,
      },
    };
    const cursorSecrets = { ...mockSecrets, CURSOR_API_KEY: 'present' };
    for (const selection of ['label', 'ranking', 'exploration', 'default']) {
      const decision = policy.decideNextAgent({
        ...initialOptions,
        registry: cursorRegistry,
        secrets: cursorSecrets,
        labels: selection === 'label' ? ['agent:auto', 'agent:cursor'] : ['agent:auto'],
        routeWeights: {
          capacity: { cursor: { state: 'shed' }, claude: { state: 'ok' } },
          task_types: {
            implement: {
              evidence_ok: selection !== 'default',
              ranking: [{ agent: 'cursor', posterior: 0.9 }, { agent: 'claude', posterior: 0.7 }],
            },
          },
          exploration: { rate: 1, challengers: { implement: 'cursor' } },
        },
      });
      assert.equal(decision.agent, 'claude', `${selection}: cursor shed`);
      assert.equal(decision.shouldSwitch, false);
      assert.deepEqual(decision.alternatives, []);
    }
  });

  test(`initial selection uses the current task's ranking pool state (${policyPath})`, () => {
    const decision = policy.decideNextAgent({
      ...initialOptions,
      roundKind: 'review',
      labels: ['agent:auto', 'agent:codex'],
      routeWeights: {
        task_types: {
          implement: { evidence_ok: true, ranking: [{ agent: 'codex', pool_state: 'ok' }] },
          review: {
            evidence_ok: true,
            ranking: [
              { agent: 'codex', pool_state: 'rate_limited' },
              { agent: 'claude', pool_state: 'ok' },
            ],
          },
        },
      },
    });
    assert.equal(decision.agent, 'claude');
    assert.equal(decision.delegationSource, 'route_weights');
  });

  test(`initial selection refuses when all runnable pools are blocked (${policyPath})`, () => {
    const routeWeights = { pools: { codex: 'rate_limited', claude: 'exhausted' } };
    const decision = policy.decideNextAgent({ ...initialOptions, routeWeights });
    assert.equal(decision.agent, '');
    assert.equal(decision.reason, 'no-agents-available');
    assert.equal(decision.shouldSwitch, false);
    assert.deepEqual(decision.alternatives, []);

    const unavailableAlternative = policy.decideNextAgent({
      ...initialOptions,
      runnableAgents: ['codex'],
      routeWeights: { pools: { codex: 'rate_limited', claude: 'ok' } },
    });
    assert.equal(unavailableAlternative.agent, '');
  });

  test(`initial selection preserves legacy capacity and explicit-only routing (${policyPath})`, () => {
    const legacy = policy.decideNextAgent(initialOptions);
    assert.equal(legacy.agent, 'codex');
    assert.equal(legacy.reason, 'initial-selection');

    const explicit = policy.decideNextAgent({
      ...initialOptions,
      labels: ['agent:codex'],
      routeWeights: { capacity: { codex: 'rate_limited' } },
    });
    assert.equal(explicit.agent, 'codex');
    assert.equal(explicit.reason, 'explicit-label');
    assert.equal(explicit.shouldSwitch, false);
  });
}

test('decideNextAgent returns explicit agent if agent:auto not present', () => {
  const result = decideNextAgent({
    state: {},
    labels: ['agent:claude'],
    secrets: mockSecrets,
    registry: mockRegistry,
  });

  assert.equal(result.agent, 'claude');
  assert.equal(result.reason, 'explicit-label');
  assert.equal(result.shouldSwitch, false);
});

test('decideNextAgent continues current agent if effective', () => {
  const state = {
    current_agent: 'codex',
    iteration: 18,
    last_switch_iteration: 10,
    effectiveness_history: [
      { iteration: 16, commits: 1, tasks: 0, gate: 'fail' },
      { iteration: 17, commits: 0, tasks: 1, gate: 'pending' },
      { iteration: 18, commits: 1, tasks: 0, gate: 'pending' },
    ],
  };

  const result = decideNextAgent({
    state,
    labels: ['agent:auto'],
    secrets: mockSecrets,
    registry: mockRegistry,
  });

  assert.equal(result.agent, 'codex');
  assert.ok(result.reason.includes('effective'));
  assert.equal(result.shouldSwitch, false);
});

test('decideNextAgent replaces an unavailable persisted agent before continuation rules', () => {
  const result = decideNextAgent({
    state: {
      current_agent: 'claude',
      iteration: 18,
      last_switch_iteration: 17,
      effectiveness_history: [{ iteration: 18, commits: 1, tasks: 1, gate: 'pass' }],
    },
    labels: ['agent:auto'],
    secrets: mockSecrets,
    registry: mockRegistry,
    runnableAgents: ['codex'],
  });

  assert.equal(result.agent, 'codex');
  assert.equal(result.shouldSwitch, true);
  assert.equal(result.previousAgent, 'claude');
  assert.equal(result.reason, 'claude-unavailable');
});

test('decideNextAgent switches agent if stalled and not in cooldown', () => {
  const state = {
    current_agent: 'codex',
    iteration: 20,
    last_switch_iteration: 10,
    effectiveness_history: [
      { iteration: 18, commits: 0, tasks: 0, gate: 'fail' },
      { iteration: 19, commits: 0, tasks: 0, gate: 'fail' },
      { iteration: 20, commits: 0, tasks: 0, gate: 'fail' },
    ],
  };

  const result = decideNextAgent({
    state,
    labels: ['agent:auto'],
    secrets: mockSecrets,
    registry: mockRegistry,
  });

  assert.equal(result.agent, 'claude');
  assert.ok(result.reason.includes('stalled'));
  assert.equal(result.shouldSwitch, true);
  assert.equal(result.previousAgent, 'codex');
});

// Semantics updated for #6021: three consecutive failed rounds by the current
// agent now end the cooldown early, while two consecutive failed rounds (which
// already trip detectStall at threshold 2) remain in cooldown and report both
// rounds waited and failed rounds in a row.
test('decideNextAgent does not switch if in cooldown period', () => {
  const state = {
    current_agent: 'codex',
    iteration: 12,
    last_switch_iteration: 10,
    effectiveness_history: [
      { iteration: 11, commits: 0, tasks: 0, gate: 'fail' },
      { iteration: 12, commits: 0, tasks: 0, gate: 'fail' },
    ],
  };

  const result = decideNextAgent({
    state,
    labels: ['agent:auto'],
    secrets: mockSecrets,
    registry: mockRegistry,
  });

  assert.equal(result.agent, 'codex');
  assert.ok(result.reason.includes('cooldown'));
  assert.ok(result.reason.includes('2 rounds waited, 2 failed rounds in a row'));
  assert.equal(result.shouldSwitch, false);
});

test('cooldown ends for an agent whose rounds all fail', () => {
  const registry = {
    default_agent: 'codex',
    agents: {
      ...mockRegistry.agents,
      cursor: {
        required_secrets: ['CURSOR_API_KEY'],
        runner_workflow: '.github/workflows/reusable-cursor-run.yml',
        capabilities: { pr_keepalive: true },
      },
    },
  };
  const secrets = { ...mockSecrets, CURSOR_API_KEY: 'present' };
  const history = Array.from({ length: 10 }, () => ({
    agent: 'cursor',
    commits: 0,
    tasks: 0,
    gate: 'fail',
  }));

  for (const policyPath of [
    '../agent_delegation_policy.js',
    '../../../templates/consumer-repo/.github/scripts/agent_delegation_policy.js',
  ]) {
    const policy = require(policyPath);
    const result = policy.decideNextAgent({
      state: {
        current_agent: 'cursor',
        iteration: 0,
        last_switch_iteration: 0,
        effectiveness_history: history,
        pr_number: 1,
      },
      labels: ['agent:auto', 'agent:cursor'],
      secrets,
      registry,
      routeWeights: null,
    });

    assert.equal(result.shouldSwitch, true, policyPath);
    assert.notEqual(result.agent, 'cursor', policyPath);
    assert.ok(['codex', 'claude'].includes(result.agent), `${policyPath}: ${result.agent}`);
    assert.equal(result.previousAgent, 'cursor', policyPath);
  }
});

test('cooldown ends after three consecutive failed rounds by the current agent', () => {
  const history = [
    { iteration: 0, agent: 'codex', commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 0, agent: 'codex', commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 0, agent: 'codex', commits: 0, tasks: 0, gate: 'pass', run_result: 'failure' },
  ];

  const switched = decideNextAgent({
    state: {
      current_agent: 'codex',
      iteration: 0,
      last_switch_iteration: 0,
      effectiveness_history: history,
    },
    labels: ['agent:auto'],
    secrets: mockSecrets,
    registry: mockRegistry,
  });

  assert.equal(switched.shouldSwitch, true);
  assert.equal(switched.agent, 'claude');

  // Prior agent failures must not end the new agent's cooldown early.
  const freshAfterSwitch = decideNextAgent({
    state: {
      current_agent: 'claude',
      iteration: 0,
      last_switch_iteration: 0,
      attempts_since_switch: 1,
      effectiveness_history: [
        { iteration: 0, agent: 'codex', commits: 0, tasks: 0, gate: 'fail' },
        { iteration: 0, agent: 'codex', commits: 0, tasks: 0, gate: 'fail' },
        { iteration: 0, agent: 'claude', commits: 0, tasks: 0, gate: 'fail' },
      ],
    },
    labels: ['agent:auto'],
    secrets: mockSecrets,
    registry: mockRegistry,
  });

  assert.equal(freshAfterSwitch.shouldSwitch, false);
  assert.equal(freshAfterSwitch.agent, 'claude');
  assert.ok(freshAfterSwitch.reason.includes('1 rounds waited, 1 failed rounds in a row'));
});

test('cooldown ends after five recorded attempts at iteration 0 even without three consecutive failures', () => {
  const history = [
    { iteration: 0, agent: 'codex', commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 0, agent: 'codex', commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 0, agent: 'codex', commits: 1, tasks: 0, gate: 'fail' },
    { iteration: 0, agent: 'codex', commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 0, agent: 'codex', commits: 0, tasks: 0, gate: 'fail' },
  ];

  const result = decideNextAgent({
    state: {
      current_agent: 'codex',
      iteration: 0,
      last_switch_iteration: 0,
      effectiveness_history: history,
    },
    labels: ['agent:auto'],
    secrets: mockSecrets,
    registry: mockRegistry,
  });

  assert.equal(result.shouldSwitch, true);
  assert.equal(result.agent, 'claude');
});

test('cooldown wait is preserved for an agent that is producing commits', () => {
  const state = {
    current_agent: 'codex',
    iteration: 13,
    last_switch_iteration: 10,
    effectiveness_history: [
      { iteration: 11, agent: 'codex', commits: 1, tasks: 0, gate: 'fail' },
      { iteration: 12, agent: 'codex', commits: 1, tasks: 0, gate: 'fail' },
      { iteration: 13, agent: 'codex', commits: 1, tasks: 0, gate: 'fail' },
    ],
  };

  const result = decideNextAgent({
    state,
    labels: ['agent:auto'],
    secrets: mockSecrets,
    registry: mockRegistry,
  });

  assert.equal(result.agent, 'codex');
  assert.equal(result.shouldSwitch, false);
  assert.ok(result.reason.includes('cooldown'));
  assert.ok(result.reason.includes('3 rounds waited, 0 failed rounds in a row'));
});

test('decideNextAgent returns empty agent if no agents available', () => {
  const result = decideNextAgent({
    state: {},
    labels: ['agent:auto'],
    secrets: {},
    registry: mockRegistry,
  });

  assert.equal(result.agent, '');
  assert.equal(result.reason, 'no-agents-available');
  assert.equal(result.shouldSwitch, false);
});

test('decideNextAgent never selects a configured agent without a keepalive runner', () => {
  const registry = {
    default_agent: 'aider',
    agents: {
      aider: {
        enabled: true,
        required_secrets: ['AIDER_API_KEY'],
        runner_workflow: '',
        capabilities: { pr_keepalive: false },
      },
      codex: mockRegistry.agents.codex,
    },
  };
  const result = decideNextAgent({
    state: {},
    labels: ['agent:auto'],
    secrets: { AIDER_API_KEY: 'present', CODEX_AUTH_JSON: 'present' },
    registry,
  });

  assert.equal(result.agent, 'codex');
  assert.deepEqual(result.alternatives, []);
});

test('decideNextAgent respects the runners declared by the current workflow tree', () => {
  const registry = {
    default_agent: 'gemini',
    agents: {
      codex: mockRegistry.agents.codex,
      gemini: {
        required_secrets: ['GEMINI_OAUTH_CREDS'],
        runner_workflow: '.github/workflows/reusable-gemini-run.yml',
        capabilities: { pr_keepalive: true },
      },
    },
  };
  const result = decideNextAgent({
    state: {},
    labels: ['agent:auto'],
    secrets: { CODEX_AUTH_JSON: 'present', GEMINI_OAUTH_CREDS: 'present' },
    registry,
    runnableAgents: ['codex'],
  });

  assert.equal(result.agent, 'codex');
  assert.deepEqual(result.alternatives, []);
});

test('formatDelegationSummary formats decision with metrics', () => {
  const decision = {
    agent: 'codex',
    reason: 'effective (2 commits, 1 task)',
    alternatives: ['claude'],
  };

  const effectiveness = {
    commits: 2,
    tasks: 1,
    gatePassed: false,
    summary: '2 commits, 1 task',
  };

  const state = {
    iteration: 18,
    switch_count: 0,
  };

  const summary = formatDelegationSummary({ decision, effectiveness, state });

  assert.ok(summary.includes('Agent Selection (auto mode)'));
  assert.ok(summary.includes('**Chosen:** codex'));
  assert.ok(summary.includes('Commits (last 3 rounds): 2'));
});

test('formatDelegationSummary prints policy_version for exploration delegation', () => {
  const summary = formatDelegationSummary({
    decision: {
      agent: 'gemini',
      reason: 'initial-selection-route-weights',
      delegationSource: 'route_weights_exploration',
      policy_version: 'exploration-2026-10-06',
      alternatives: ['cursor', 'codex'],
    },
    state: { iteration: 7 },
  });

  assert.match(summary, /\*\*Delegation source:\*\* route_weights_exploration/);
  assert.match(summary, /\*\*Policy version:\*\* exploration-2026-10-06/);
});

test('formatDelegationSummary uses attempt-based cooldown counts and omits cooldown once ended', () => {
  const inCooldownSummary = formatDelegationSummary({
    decision: {
      agent: 'cursor',
      reason: 'cooldown (3 rounds remaining; 2 rounds waited, 2 failed rounds in a row)',
      alternatives: ['codex'],
    },
    state: {
      current_agent: 'cursor',
      iteration: 0,
      last_switch_iteration: 0,
      switch_count: 1,
      effectiveness_history: [
        { iteration: 0, agent: 'cursor', commits: 0, tasks: 0, gate: 'fail' },
        { iteration: 0, agent: 'cursor', commits: 0, tasks: 0, gate: 'fail' },
      ],
    },
  });

  assert.match(
    inCooldownSummary,
    /Cooldown remaining: 3 rounds \(2 rounds waited, 2 failed rounds in a row\)/,
  );

  const endedCooldownSummary = formatDelegationSummary({
    decision: {
      agent: 'codex',
      reason: 'cursor-stalled (3 rounds, no progress)',
      alternatives: ['claude'],
    },
    state: {
      current_agent: 'cursor',
      iteration: 0,
      last_switch_iteration: 0,
      switch_count: 1,
      effectiveness_history: [
        { iteration: 0, agent: 'cursor', commits: 0, tasks: 0, gate: 'fail' },
        { iteration: 0, agent: 'cursor', commits: 0, tasks: 0, gate: 'fail' },
        { iteration: 0, agent: 'cursor', commits: 0, tasks: 0, gate: 'fail' },
      ],
    },
  });

  assert.doesNotMatch(endedCooldownSummary, /Cooldown remaining:/);
});

const routeWeightsRegistry = {
  default_agent: 'codex',
  agents: {
    codex: {
      required_secrets: ['CODEX_AUTH_JSON'],
      runner_workflow: '.github/workflows/reusable-codex-run.yml',
      capabilities: { pr_keepalive: true },
    },
    claude: {
      required_secrets: ['CLAUDE_CODE_OAUTH_TOKEN'],
      required_secrets_mode: 'any',
      runner_workflow: '.github/workflows/reusable-claude-run.yml',
      capabilities: { pr_keepalive: true },
    },
    cursor: {
      required_secrets: ['CURSOR_API_KEY'],
      runner_workflow: '.github/workflows/reusable-cursor-run.yml',
      capabilities: { pr_keepalive: true },
    },
  },
};

const routeWeightsSecrets = {
  CODEX_AUTH_JSON: 'present',
  CLAUDE_CODE_OAUTH_TOKEN: 'present',
  CURSOR_API_KEY: 'present',
};

const freshRouteWeights = {
  schema: 'orchestrator.route-weights/v1',
  generated_at: '2026-09-03T00:00:00Z',
  task_types: {
    implement: {
      evidence_ok: true,
      ranking: [
        { agent: 'cursor', posterior: 0.76, n_obs: 305 },
        { agent: 'codex', posterior: 0.67, n_obs: 282 },
        { agent: 'claude', posterior: 0.55, n_obs: 120 },
      ],
    },
  },
  reserve: {
    implement: [{ agent: 'claude', n_obs: 120, posterior: 0.55 }],
  },
};

const stalledState = {
  current_agent: 'codex',
  iteration: 20,
  last_switch_iteration: 10,
  effectiveness_history: [
    { iteration: 18, commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 19, commits: 0, tasks: 0, gate: 'fail' },
    { iteration: 20, commits: 0, tasks: 0, gate: 'fail' },
  ],
};

test('route weights choose evidence-ranked agent on stall', () => {
  const result = decideNextAgent({
    state: stalledState,
    labels: ['agent:auto'],
    secrets: routeWeightsSecrets,
    registry: routeWeightsRegistry,
    routeWeights: freshRouteWeights,
  });

  assert.equal(result.agent, 'cursor');
  assert.equal(result.delegationSource, 'route_weights');
  assert.ok(result.reason.includes('delegation_source: route_weights'));
});

test('route weights fall back to static when evidence_ok is false', () => {
  const document = {
    ...freshRouteWeights,
    task_types: {
      implement: { evidence_ok: false, ranking: [{ agent: 'cursor', posterior: 0.9 }] },
    },
  };

  const result = decideNextAgent({
    state: stalledState,
    labels: ['agent:auto'],
    secrets: routeWeightsSecrets,
    registry: routeWeightsRegistry,
    routeWeights: document,
  });

  assert.equal(result.agent, 'claude');
  assert.equal(result.delegationSource, 'static');
});

test('unreachable route-weights URL falls back to the static choice', async () => {
  const routeWeights = await loadRouteWeights({
    url: 'https://example.invalid/route-weights.json',
    fetchImpl: async () => {
      throw new Error('network down');
    },
  });

  const result = decideNextAgent({
    state: stalledState,
    labels: ['agent:auto'],
    secrets: routeWeightsSecrets,
    registry: routeWeightsRegistry,
    routeWeights,
  });

  assert.equal(routeWeights, null);
  assert.equal(result.agent, 'claude');
  assert.equal(result.delegationSource, 'static');
  assert.match(result.reason, /route-weights-unavailable/);
});

test('malformed route-weights document falls back to the static choice', async () => {
  const routeWeights = await loadRouteWeights({
    url: 'https://example.test/route-weights.json',
    fetchImpl: async () => ({
      status: 200,
      json: async () => {
        throw new SyntaxError('unexpected token');
      },
    }),
  });

  const result = decideNextAgent({
    state: stalledState,
    labels: ['agent:auto'],
    secrets: routeWeightsSecrets,
    registry: routeWeightsRegistry,
    routeWeights,
  });

  assert.equal(routeWeights, null);
  assert.equal(result.agent, 'claude');
  assert.equal(result.delegationSource, 'static');
});

test('stale route-weights document falls back to the static choice', async () => {
  const staleDocument = {
    schema: 'orchestrator.route-weights/v1',
    generated_at: '2026-01-01T00:00:00Z',
    task_types: {},
  };

  const routeWeights = await loadRouteWeights({
    url: 'https://example.test/route-weights.json',
    fetchImpl: async () => ({
      status: 200,
      json: async () => staleDocument,
    }),
    now: '2026-09-03T00:00:00Z',
  });

  const result = decideNextAgent({
    state: stalledState,
    labels: ['agent:auto'],
    secrets: routeWeightsSecrets,
    registry: routeWeightsRegistry,
    routeWeights,
  });

  assert.equal(routeWeights, null);
  assert.equal(result.agent, 'claude');
  assert.equal(result.delegationSource, 'static');
});

test('route weights never choose reserve agents', () => {
  const document = {
    ...freshRouteWeights,
    task_types: {
      implement: {
        evidence_ok: true,
        ranking: [
          { agent: 'claude', posterior: 0.99 },
          { agent: 'cursor', posterior: 0.76 },
        ],
      },
    },
    reserve: {
      implement: [{ agent: 'claude', posterior: 0.99 }],
    },
  };

  const weighted = selectAgentFromRouteWeights({
    routeWeights: document,
    taskType: 'implement',
    currentAgent: 'codex',
    availableAgents: ['codex', 'claude', 'cursor'],
    agents: routeWeightsRegistry.agents,
    reserve: document.reserve,
  });

  assert.equal(weighted.agent, 'cursor');
});

test('route weights never re-choose the stalled agent', () => {
  const weighted = selectAgentFromRouteWeights({
    routeWeights: freshRouteWeights,
    taskType: 'implement',
    currentAgent: 'cursor',
    availableAgents: ['codex', 'claude', 'cursor'],
    agents: routeWeightsRegistry.agents,
    reserve: freshRouteWeights.reserve,
  });

  assert.equal(weighted.agent, 'codex');
});

test('ROUTE_WEIGHT_TASK_TYPES maps review rounds to review task type', () => {
  assert.equal(ROUTE_WEIGHT_TASK_TYPES.review, 'review');
  assert.equal(ROUTE_WEIGHT_TASK_TYPES.run, 'implement');
});

test('persisted rate limit bypasses cooldown and effective history in the same evaluate', () => {
  const completion = { provider: 'codex', completion: { reason: 'rate_limited' } };
  const decision = decideNextAgent({
    state: { current_agent: 'codex', iteration: 1, last_switch_iteration: 1,
      effectiveness_history: [{ commits: 1, tasks: 2, gate: 'pass' }] },
    completion, labels: ['agent:auto', 'agent:codex'], registry: mockRegistry, secrets: mockSecrets,
  });
  assert.equal(decision.agent, 'claude');
  assert.equal(decision.shouldSwitch, true);
  assert.match(decision.reason, /codex-rate-limited/);
  assert.equal(decision.previousAgent, 'codex');

  const explicit = decideNextAgent({
    completion, labels: ['agent:codex'], registry: mockRegistry, secrets: mockSecrets,
  });
  assert.equal(explicit.agent, 'codex');
  assert.equal(explicit.shouldSwitch, false);
});

test('rate limit selects an untried ok pool in route order and never retries when exhausted', () => {
  const registry = { agents: Object.fromEntries(['codex', 'claude', 'cursor', 'gemini'].map(
    (agent) => [agent, { runner_workflow: `${agent}.yml`, capabilities: { pr_keepalive: true } }],
  )) };
  const options = {
    state: {}, labels: ['agent:auto'], registry,
    completion: { provider: 'codex', completion: { reason: 'rate_limited' } },
    routeWeights: { task_types: { implement: { evidence_ok: true, ranking: [
      { agent: 'claude', pool_state: 'exhausted' },
      { agent: 'cursor', pool_state: 'ok' }, { agent: 'gemini', pool_state: 'ok' },
    ] } } },
  };
  assert.equal(decideNextAgent(options).agent, 'cursor');
  assert.equal(decideNextAgent({ ...options, labels: ['agent:auto', 'agents:tried-cursor'] }).agent, 'gemini');
  const exhausted = decideNextAgent({ ...options,
    labels: ['agent:auto', 'agents:tried-cursor', 'agents:tried-gemini'] });
  assert.equal(exhausted.agent, '');
  assert.equal(exhausted.shouldSwitch, false);
  assert.equal(exhausted.reason, 'rate-limited-no-alternatives');
  assert.equal(decideNextAgent({ ...options, runnableAgents: [] }).reason, 'rate-limited-no-alternatives');
});


test('expired rate-limit receipt reopens original provider with exhausted pool', () => {
  const { RATE_LIMIT_RECEIPT_TTL_HOURS, rateLimitExpired } = require('../rate_limit_receipt');
  const now = Date.now();
  const completion = { provider: 'codex',
    completed_at: new Date(now - RATE_LIMIT_RECEIPT_TTL_HOURS * 3600000).toISOString(),
    completion: { reason: 'rate_limited' } };
  assert.equal(rateLimitExpired(completion, now - 1), false);
  assert.equal(rateLimitExpired(completion, now), true);
  const decision = decideNextAgent({ state: { current_agent: 'codex' }, completion,
    labels: ['agent:auto', 'agents:tried-codex', 'agents:tried-claude'],
    registry: mockRegistry, secrets: mockSecrets });
  assert.equal(decision.agent, 'codex');
  assert.equal(decision.reason, 'rate-limit-receipt-expired');
});

// Each fallback names its own cause, and the healthy state renders too. Before this, one
// `null` covered all of them, so the Oct 24 - Nov 10 2026 writer outage logged the same
// "unavailable or stale" line as an unreachable URL would have.
const STATUS_NOW = Date.parse('2026-11-11T18:00:00Z');
const okResponse = (document) => async () => ({ status: 200, json: async () => document });

test('route-weights status: fresh document renders its age, bound and version', async () => {
  const result = await loadRouteWeightsWithStatus({
    url: 'https://example.test/rw.json',
    now: STATUS_NOW,
    fetchImpl: okResponse({
      schema: 'orchestrator.route-weights/v1',
      generated_at: '2026-11-11T13:00:00Z',
      source_version: 72,
      task_types: {},
    }),
  });
  assert.equal(result.status, 'fresh');
  assert.notEqual(result.document, null);
  assert.equal(result.ageMs, 5 * 3600000);
  assert.equal(
    formatRouteWeightsStatus(result),
    'route-weights: fresh (age 5.0h of max 336.0h, generated_at=2026-11-11T13:00:00Z, source_version=72)',
  );
});

test('route-weights status: stale document names stale with age over the bound', async () => {
  const result = await loadRouteWeightsWithStatus({
    url: 'https://example.test/rw.json',
    now: STATUS_NOW,
    fetchImpl: okResponse({
      schema: 'orchestrator.route-weights/v1',
      generated_at: '2026-10-24T12:52:52Z',
      source_version: 69,
    }),
  });
  assert.equal(result.status, 'stale');
  assert.equal(result.document, null);
  const line = formatRouteWeightsStatus(result);
  assert.match(line, /^route-weights: stale \(older than the reader max age, age 437\.1h > max 336\.0h, /);
  assert.match(line, /generated_at=2026-10-24T12:52:52Z/);
  // The compatibility wrapper keeps returning null for the same input.
  assert.equal(
    await loadRouteWeights({
      url: 'https://example.test/rw.json',
      now: STATUS_NOW,
      fetchImpl: okResponse({ schema: 'orchestrator.route-weights/v1', generated_at: '2026-10-24T12:52:52Z' }),
    }),
    null,
  );
});

test('route-weights status: each non-fresh cause has its own status', async () => {
  const cases = [
    [async () => { throw new Error('network down'); }, 'unavailable', /fetch failed: network down/],
    [async () => ({ status: 404, json: async () => ({}) }), 'unavailable', /HTTP 404/],
    [async () => ({ status: 200, json: async () => { throw new SyntaxError('x'); } }), 'malformed', /not JSON/],
    [okResponse({ schema: 'other/v9', generated_at: '2026-11-11T13:00:00Z' }), 'schema', /unsupported schema "other\/v9"/],
    [okResponse({ schema: 'orchestrator.route-weights/v1' }), 'undated', /generated_at missing/],
    [okResponse({ schema: 'orchestrator.route-weights/v1', generated_at: '2026-11-12T18:00:00Z' }), 'future', /ahead of the reader clock/],
  ];
  for (const [fetchImpl, status, pattern] of cases) {
    const result = await loadRouteWeightsWithStatus({ url: 'https://example.test/rw.json', now: STATUS_NOW, fetchImpl });
    assert.equal(result.status, status);
    assert.equal(result.document, null);
    const line = formatRouteWeightsStatus(result);
    assert.match(line, new RegExp(`^route-weights: ${status} `));
    assert.match(line, pattern);
    assert.match(line, /url=https:\/\/example\.test\/rw\.json/);
  }
});

for (const policyPath of [
  '../agent_delegation_policy.js',
  '../../../templates/consumer-repo/.github/scripts/agent_delegation_policy.js',
]) {
  const policy = require(policyPath);
  const fullRegistry = {
    default_agent: 'codex',
    agents: {
      codex: mockRegistry.agents.codex,
      claude: mockRegistry.agents.claude,
      cursor: {
        required_secrets: ['CURSOR_API_KEY'],
        runner_workflow: '.github/workflows/reusable-cursor-run.yml',
        capabilities: { pr_keepalive: true },
      },
      gemini: {
        required_secrets: ['GEMINI_OAUTH_CREDS'],
        runner_workflow: '.github/workflows/reusable-gemini-run.yml',
        capabilities: { pr_keepalive: true },
      },
    },
  };
  const fullSecrets = {
    ...mockSecrets,
    CURSOR_API_KEY: 'present',
    GEMINI_OAUTH_CREDS: 'present',
  };
  const forecastNow = '2026-12-27T12:00:00Z';

  test(`a pace forecast does not make an agent unavailable (${policyPath})`, () => {
    for (const candidate of ['codex', 'claude']) {
      for (const state of ['ok', 'warn']) {
        const routeWeights = {
          schema: 'orchestrator.route-weights/v1',
          generated_at: forecastNow,
          capacity: {
            [candidate]: { state, pacing: { state: 'shed' } },
            cursor: { state: 'ok' },
            gemini: { state: 'ok' },
          },
          task_types: {
            implement: {
              evidence_ok: true,
              ranking: [
                { agent: candidate, posterior: 0.85 },
                { agent: 'cursor', posterior: 0.65 },
                { agent: 'gemini', posterior: 0.55 },
              ],
            },
          },
        };

        assert.equal(policy.isAgentPoolUnavailable(routeWeights, candidate), false, `${candidate} ${state}`);

        // Selection function 1a: decideNextAgent initial selection
        const initialWeighted = policy.decideNextAgent({
          state: { current_agent: '', iteration: 1 },
          labels: ['agent:auto'],
          secrets: fullSecrets,
          registry: fullRegistry,
          routeWeights,
        });
        assert.equal(initialWeighted.agent, candidate, `initial weighted ${candidate} ${state}`);
        assert.equal(initialWeighted.delegationSource, 'route_weights');

        const initialLabel = policy.decideNextAgent({
          state: { current_agent: '', iteration: 1 },
          labels: ['agent:auto', `agent:${candidate}`],
          secrets: fullSecrets,
          registry: fullRegistry,
          routeWeights: { capacity: routeWeights.capacity },
        });
        assert.equal(initialLabel.agent, candidate, `initial label ${candidate} ${state}`);

        // Selection function 1b: decideNextAgent rate-limit failover
        const failover = policy.decideNextAgent({
          state: { current_agent: 'cursor', iteration: 2, last_switch_iteration: 1 },
          completion: { provider: 'cursor', completion: { reason: 'rate_limited' } },
          labels: ['agent:auto'],
          secrets: fullSecrets,
          registry: fullRegistry,
          routeWeights,
        });
        assert.equal(failover.agent, candidate, `rate-limit failover ${candidate} ${state}`);
        assert.equal(failover.shouldSwitch, true);
        assert.equal(failover.previousAgent, 'cursor');

        // Selection function 2: selectAgentFromRouteWeights
        const weighted = policy.selectAgentFromRouteWeights({
          routeWeights,
          taskType: 'implement',
          currentAgent: '',
          availableAgents: ['codex', 'claude', 'cursor', 'gemini'],
          agents: fullRegistry.agents,
        });
        assert.equal(weighted.agent, candidate, `selectAgentFromRouteWeights ${candidate} ${state}`);

        // Selection function 3: chooseAgentForIntake
        const intake = policy.chooseAgentForIntake(
          'implement',
          routeWeights,
          fullRegistry.agents,
          { now: forecastNow },
        );
        assert.equal(intake.agent, candidate, `chooseAgentForIntake ${candidate} ${state}`);
        assert.equal(intake.poolState, state);
        assert.equal(intake.delegationSource, 'route_weights');
      }
    }

    // For other agents, warn counts as available too; shed stays unavailable.
    const cursorWarnWeights = {
      schema: 'orchestrator.route-weights/v1',
      generated_at: forecastNow,
      capacity: { cursor: { state: 'warn' }, codex: { state: 'ok' }, claude: { state: 'ok' } },
      task_types: {
        implement: {
          evidence_ok: true,
          ranking: [
            { agent: 'cursor', posterior: 0.9 },
            { agent: 'codex', posterior: 0.7 },
          ],
        },
      },
    };
    assert.equal(policy.isAgentPoolUnavailable(cursorWarnWeights, 'cursor'), false);
    assert.equal(
      policy.decideNextAgent({
        state: { current_agent: '', iteration: 1 },
        labels: ['agent:auto'],
        secrets: fullSecrets,
        registry: fullRegistry,
        routeWeights: cursorWarnWeights,
      }).agent,
      'cursor',
    );
    assert.equal(
      policy.selectAgentFromRouteWeights({
        routeWeights: cursorWarnWeights,
        taskType: 'implement',
        currentAgent: '',
        availableAgents: ['cursor', 'codex'],
        agents: fullRegistry.agents,
      }).agent,
      'cursor',
    );
    assert.equal(
      policy.chooseAgentForIntake('implement', cursorWarnWeights, fullRegistry.agents, { now: forecastNow }).agent,
      'cursor',
    );

    const cursorShedWeights = {
      ...cursorWarnWeights,
      capacity: { cursor: { state: 'shed' }, codex: { state: 'ok' }, claude: { state: 'ok' } },
    };
    assert.equal(policy.isAgentPoolUnavailable(cursorShedWeights, 'cursor'), true);
    assert.equal(
      policy.decideNextAgent({
        state: { current_agent: '', iteration: 1 },
        labels: ['agent:auto'],
        secrets: fullSecrets,
        registry: fullRegistry,
        routeWeights: cursorShedWeights,
      }).agent,
      'codex',
    );
    assert.equal(
      policy.selectAgentFromRouteWeights({
        routeWeights: cursorShedWeights,
        taskType: 'implement',
        currentAgent: '',
        availableAgents: ['cursor', 'codex'],
        agents: fullRegistry.agents,
      }).agent,
      'codex',
    );
    assert.equal(
      policy.chooseAgentForIntake('implement', cursorShedWeights, fullRegistry.agents, { now: forecastNow }).agent,
      'codex',
    );
  });

  test(`capacity marks still order agents that are otherwise equal (${policyPath})`, () => {
    const equalWarnVsOk = {
      schema: 'orchestrator.route-weights/v1',
      generated_at: forecastNow,
      capacity: { codex: { state: 'warn' }, claude: { state: 'ok' } },
      task_types: {
        implement: {
          evidence_ok: true,
          ranking: [
            { agent: 'codex', posterior: 0.75 },
            { agent: 'claude', posterior: 0.75 },
          ],
        },
      },
    };
    assert.equal(
      policy.chooseAgentForIntake('implement', equalWarnVsOk, fullRegistry.agents, { now: forecastNow }).agent,
      'claude',
    );
    assert.equal(
      policy.selectAgentFromRouteWeights({
        routeWeights: equalWarnVsOk,
        taskType: 'implement',
        currentAgent: '',
        availableAgents: ['codex', 'claude'],
        agents: fullRegistry.agents,
      }).agent,
      'claude',
    );
    assert.equal(
      policy.decideNextAgent({
        state: { current_agent: '', iteration: 1 },
        labels: ['agent:auto'],
        secrets: fullSecrets,
        registry: fullRegistry,
        routeWeights: equalWarnVsOk,
      }).agent,
      'claude',
    );

    const equalShedVsWarn = {
      ...equalWarnVsOk,
      capacity: { codex: { state: 'shed' }, claude: { state: 'warn' } },
    };
    assert.equal(
      policy.chooseAgentForIntake('implement', equalShedVsWarn, fullRegistry.agents, { now: forecastNow }).agent,
      'claude',
    );
    assert.equal(
      policy.selectAgentFromRouteWeights({
        routeWeights: equalShedVsWarn,
        taskType: 'implement',
        currentAgent: '',
        availableAgents: ['codex', 'claude'],
        agents: fullRegistry.agents,
      }).agent,
      'claude',
    );

    // Static failover alternatives without route weights also prefer ok over warn/shed.
    const staticFailover = policy.decideNextAgent({
      state: { current_agent: 'codex', iteration: 2, last_switch_iteration: 1 },
      completion: { provider: 'codex', completion: { reason: 'rate_limited' } },
      labels: ['agent:auto'],
      secrets: fullSecrets,
      registry: fullRegistry,
      routeWeights: { capacity: { claude: { state: 'shed' }, cursor: { state: 'ok' }, gemini: { state: 'warn' } } },
    });
    assert.equal(staticFailover.agent, 'cursor');
  });

  test(`agents with unavailable pool states are skipped (${policyPath})`, () => {
    for (const candidate of ['codex', 'claude']) {
      for (const state of ['shed', 'exhausted', 'rate_limited', 'missing_credentials']) {
        const routeWeights = {
          schema: 'orchestrator.route-weights/v1',
          generated_at: forecastNow,
          capacity: {
            [candidate]: { state },
            cursor: { state: 'ok' },
          },
          task_types: {
            implement: {
              evidence_ok: true,
              ranking: [
                { agent: candidate, posterior: 0.9 },
                { agent: 'cursor', posterior: 0.6 },
              ],
            },
          },
        };
        assert.equal(policy.isAgentPoolUnavailable(routeWeights, candidate), true, `${candidate} ${state}`);
        assert.equal(
          policy.decideNextAgent({
            state: { current_agent: '', iteration: 1 },
            labels: ['agent:auto', `agent:${candidate}`],
            secrets: fullSecrets,
            registry: fullRegistry,
            routeWeights,
          }).agent,
          'cursor',
          `initial ${candidate} ${state}`,
        );
        assert.equal(
          policy.decideNextAgent({
            state: { current_agent: 'gemini', iteration: 2, last_switch_iteration: 1 },
            completion: { provider: 'gemini', completion: { reason: 'rate_limited' } },
            labels: ['agent:auto'],
            secrets: fullSecrets,
            registry: fullRegistry,
            routeWeights,
          }).agent,
          'cursor',
          `failover ${candidate} ${state}`,
        );
        assert.equal(
          policy.selectAgentFromRouteWeights({
            routeWeights,
            taskType: 'implement',
            currentAgent: '',
            availableAgents: [candidate, 'cursor'],
            agents: fullRegistry.agents,
          }).agent,
          'cursor',
          `selectAgentFromRouteWeights ${candidate} ${state}`,
        );
        assert.equal(
          policy.chooseAgentForIntake('implement', routeWeights, fullRegistry.agents, { now: forecastNow }).agent,
          'cursor',
          `intake ${candidate} ${state}`,
        );
      }

      // A live rate-limit receipt skips the agent even when the published snapshot says warn.
      const liveReceipt = {
        provider: candidate,
        completed_at: new Date().toISOString(),
        completion: { reason: 'rate_limited' },
      };
      const withLiveReceipt = policy.decideNextAgent({
        state: { current_agent: '', iteration: 1 },
        completion: { provider: 'gemini', completion: { reason: 'failed' }, rate_limit_receipts: [liveReceipt] },
        labels: ['agent:auto', `agent:${candidate}`],
        secrets: fullSecrets,
        registry: fullRegistry,
        routeWeights: {
          schema: 'orchestrator.route-weights/v1',
          generated_at: forecastNow,
          capacity: { [candidate]: { state: 'warn' }, cursor: { state: 'ok' } },
          task_types: {
            implement: {
              evidence_ok: true,
              ranking: [
                { agent: candidate, posterior: 0.9 },
                { agent: 'cursor', posterior: 0.6 },
              ],
            },
          },
        },
      });
      assert.equal(withLiveReceipt.agent, 'cursor', `live rate-limit receipt skips ${candidate}`);
    }
  });
}
