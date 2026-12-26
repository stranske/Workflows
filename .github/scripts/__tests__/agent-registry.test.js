'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const os = require('node:os');

const {
  CONTROL_AGENT_KEYS,
  getAgentConfig,
  INTAKE_HOLD_LABELS,
  NON_ROUTING_AGENT_KEYS,
  PAUSE_LABELS,
  getRunnerWorkflow,
  isAgentsPaused,
  isLocalLoopOwned,
  LOCAL_LOOP_LABEL,
  loadAgentRegistry,
  parseRegistryYaml,
  resolveAgentFromLabels,
  resolveAgentRoutingFromLabels,
  resolveAutofixAgent,
  getAgentEntries,
  getAgentPreflightConfigs,
  resolveExecutionProfile,
  validateAgentRegistry,
} = require('../agent_registry');

const REGISTRY_PATH = path.resolve(__dirname, '..', '..', 'agents', 'registry.yml');

test('parseRegistryYaml parses a basic mapping', () => {
  const value = parseRegistryYaml('version: 1\ndefault_agent: codex\nagents:\n');
  assert.equal(value.version, 1);
  assert.equal(value.default_agent, 'codex');
  assert.deepEqual(value.agents, {});
});

test('parseRegistryYaml rejects tab-indented lines', () => {
  assert.throws(
    () => {
      parseRegistryYaml('agents:\n\tcodex:\n  runner_workflow: x\n');
    },
    (error) => {
      assert.ok(error instanceof Error);
      assert.match(String(error.message), /tabs are not allowed/);
      return true;
    },
  );
});

test('loadAgentRegistry loads the repo registry file', () => {
  const registry = loadAgentRegistry({ registryPath: REGISTRY_PATH });
  assert.equal(registry.default_agent, 'codex');
  assert.ok(registry.agents);
  assert.ok(registry.agents.codex);
});

test('loadAgentRegistry accepts a registry path string', () => {
  const registry = loadAgentRegistry(REGISTRY_PATH);
  assert.equal(registry.default_agent, 'codex');
  assert.ok(registry.agents.codex);
});

test('runner helpers accept a registry path string', () => {
  assert.equal(resolveAgentFromLabels(['agent:codex'], REGISTRY_PATH), 'codex');
  assert.equal(getRunnerWorkflow('codex', REGISTRY_PATH), '.github/workflows/reusable-codex-run.yml');
});

test('resolveAgentFromLabels returns default agent when no labels present', () => {
  const agentKey = resolveAgentFromLabels([], { registryPath: REGISTRY_PATH });
  assert.equal(agentKey, 'codex');
});

test('resolveAgentFromLabels resolves agent label (string labels)', () => {
  const agentKey = resolveAgentFromLabels(['bug', 'agent:codex'], { registryPath: REGISTRY_PATH });
  assert.equal(agentKey, 'codex');
});

test('resolveAgentFromLabels resolves agent label (object labels)', () => {
  const agentKey = resolveAgentFromLabels([{ name: 'agent:codex' }], { registryPath: REGISTRY_PATH });
  assert.equal(agentKey, 'codex');
});

test('resolveAgentFromLabels is case-insensitive (string labels)', () => {
  const agentKey = resolveAgentFromLabels(['bug', 'Agent:Codex'], { registryPath: REGISTRY_PATH });
  assert.equal(agentKey, 'codex');
});

test('resolveAgentFromLabels is case-insensitive (object labels)', () => {
  const agentKey = resolveAgentFromLabels([{ name: 'AGENT:CODEX' }], { registryPath: REGISTRY_PATH });
  assert.equal(agentKey, 'codex');
});

test('resolveAgentFromLabels treats agent:auto as default agent', () => {
  const agentKey = resolveAgentFromLabels(['agent:auto'], { registryPath: REGISTRY_PATH });
  assert.equal(agentKey, 'codex');
});

test('resolveAgentRoutingFromLabels returns mode=auto for agent:auto', () => {
  const routing = resolveAgentRoutingFromLabels(['agent:auto'], { registryPath: REGISTRY_PATH });
  assert.equal(routing.mode, 'auto');
  assert.equal(routing.agentKey, 'codex');
  assert.equal(routing.requested, 'auto');
});
test('resolveAgentRoutingFromLabels returns mode=default when no agent labels present', () => {
  const routing = resolveAgentRoutingFromLabels(['bug'], { registryPath: REGISTRY_PATH });
  assert.equal(routing.mode, 'default');
  assert.equal(routing.agentKey, 'codex');
  assert.equal(routing.requested, null);
});
test('resolveAgentRoutingFromLabels returns mode=explicit for agent:codex', () => {
  const routing = resolveAgentRoutingFromLabels(['agent:codex'], { registryPath: REGISTRY_PATH });
  assert.equal(routing.mode, 'explicit');
  assert.equal(routing.agentKey, 'codex');
  assert.equal(routing.requested, 'codex');
});
test('resolveAgentRoutingFromLabels keeps the concrete agent beside agent:auto', () => {
  const routing = resolveAgentRoutingFromLabels(['agent:auto', 'agent:claude'], {
    registryPath: REGISTRY_PATH,
  });
  assert.equal(routing.mode, 'auto');
  assert.equal(routing.agentKey, 'claude');
  assert.equal(routing.requested, 'auto');
});
test('resolveAgentRoutingFromLabels still rejects two concrete agents beside agent:auto', () => {
  assert.throws(
    () => {
      resolveAgentRoutingFromLabels(['agent:auto', 'agent:codex', 'agent:claude'], {
        registryPath: REGISTRY_PATH,
      });
    },
    (error) => {
      assert.ok(error instanceof Error);
      assert.match(String(error.message), /Multiple agent labels present/);
      return true;
    },
  );
});

test('resolveAgentRoutingFromLabels rejects multiple explicit agent labels (string labels)', () => {
  assert.throws(
    () => {
      resolveAgentRoutingFromLabels(['agent:codex', 'agent:claude'], { registryPath: REGISTRY_PATH });
    },
    (error) => {
      assert.ok(error instanceof Error);
      assert.match(String(error.message), /Multiple agent labels present/);
      return true;
    },
  );
});

test('resolveAgentRoutingFromLabels rejects multiple explicit agent labels (object labels, case-insensitive)', () => {
  assert.throws(
    () => {
      resolveAgentRoutingFromLabels(
        [{ name: 'Agent:Codex' }, { name: 'AGENT:CLAUDE' }],
        { registryPath: REGISTRY_PATH },
      );
    },
    (error) => {
      assert.ok(error instanceof Error);
      assert.match(String(error.message), /Multiple agent labels present/);
      return true;
    },
  );
});

test('getAgentConfig returns config for codex', () => {
  const config = getAgentConfig('codex', { registryPath: REGISTRY_PATH });
  assert.equal(config.branch_prefix, 'codex/issue-');
  assert.deepEqual(config.capacity, { window: '5h', limit: 1 });
  assert.equal(config.ui_mentions_allowed, false);
  assert.ok(config.capabilities);
});

test('getRunnerWorkflow returns configured workflow path', () => {
  const workflow = getRunnerWorkflow('codex', { registryPath: REGISTRY_PATH });
  assert.equal(workflow, '.github/workflows/reusable-codex-run.yml');
});

test('getAgentEntries returns key/config pairs for each agent', () => {
  const entries = getAgentEntries({ registryPath: REGISTRY_PATH });
  assert.ok(Array.isArray(entries));
  assert.ok(entries.length >= 2);
  const codexEntry = entries.find((entry) => entry.key === 'codex');
  assert.ok(codexEntry);
  assert.equal(codexEntry.config.branch_prefix, 'codex/issue-');
});

test('getAgentPreflightConfigs honors enabled flag and readiness fallback', () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'agent-registry-'));
  const tmpPath = path.join(tmpDir, 'registry.yml');
  fs.writeFileSync(
    tmpPath,
    [
      'version: 1',
      'default_agent: codex',
      'agents:',
      '  enabled:',
      '    capacity:',
      '      window: daily',
      '      limit: 1',
      '    readiness_candidates:',
      '      - fallback-user',
      '    preflight:',
      '      command_phrase: ping',
      '  disabled:',
      '    capacity:',
      '      window: daily',
      '      limit: 1',
      '    preflight:',
      '      assign_user: disabled-user',
      '      enabled: false',
    ].join('\n'),
  );

  const configs = getAgentPreflightConfigs({ registryPath: tmpPath });
  assert.equal(configs.length, 1);
  assert.equal(configs[0].key, 'enabled');
  assert.equal(configs[0].assign_user, 'fallback-user');
  assert.equal(configs[0].command_phrase, 'ping');

  const configsWithDisabled = getAgentPreflightConfigs({ registryPath: tmpPath, includeDisabled: true });
  assert.equal(configsWithDisabled.length, 2);
  assert.equal(configsWithDisabled[1].key, 'disabled');
  assert.equal(configsWithDisabled[1].assign_user, 'disabled-user');
});

test('loadAgentRegistry exposes live and disabled planned-agent capacity blocks', () => {
  const registry = loadAgentRegistry({ registryPath: REGISTRY_PATH });
  assert.equal(registry.agents.gemini.enabled, true);
  assert.equal(registry.agents.aider, undefined); // removed from the fleet 2026-11-11
  assert.deepEqual(registry.agents.gemini.capacity, { window: 'daily', limit: 1 });
});

test('resolveExecutionProfile returns registry-backed codex model contract', () => {
  const profile = resolveExecutionProfile('codex-default', { registryPath: REGISTRY_PATH });
  assert.equal(profile.id, 'codex-default');
  assert.equal(profile.agent, 'codex');
  assert.equal(profile.model, 'gpt-6.2-sol');
  assert.equal(profile.reasoning_effort, 'high');
  assert.equal(profile.fallback_model, 'gpt-6.1-terra');
  assert.equal(profile.runner, 'reusable-codex-run');
});

test('active role profiles resolve model and effort without changing trial arms', () => {
  const roles = {
    'codex-coordinate': ['gpt-6.2-sol', 'medium'],
    'codex-routine': ['gpt-6.1-terra', 'medium'],
    'codex-fast': ['gpt-6.1-terra', 'medium'],
    'codex-extract': ['gpt-6-luna', 'low'],
    'codex-hard': ['gpt-6.3-astra', 'medium'],
    'codex-hardest': ['gpt-6.3-astra', 'high'],
  };
  for (const [id, [model, reasoningEffort]] of Object.entries(roles)) {
    const profile = resolveExecutionProfile(id, { registryPath: REGISTRY_PATH });
    assert.equal(profile.model, model);
    assert.equal(profile.reasoning_effort, reasoningEffort);
    assert.equal(profile.lifecycle, 'active');
  }
});

test('resolveExecutionProfile rejects trial profiles from ordinary agent execution', () => {
  for (const profileId of [
    'codex-5.6-sol-high',
    'codex-5.6-terra-high',
    'codex-5.6-luna-high',
  ]) {
    assert.throws(
      () => resolveExecutionProfile(profileId, { registryPath: REGISTRY_PATH }),
      new RegExp(`Execution profile ${profileId} has lifecycle trial`),
    );
  }
});

test('resolveExecutionProfile rejects unknown profiles before worker execution', () => {
  assert.throws(
    () => resolveExecutionProfile('does-not-exist', { registryPath: REGISTRY_PATH }),
    /Unknown execution profile: does-not-exist/,
  );
});

test('validateAgentRegistry rejects unknown execution profile model ids', () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'agent-registry-models-'));
  const modelRegistryPath = path.join(tmpDir, 'model_registry.json');
  fs.writeFileSync(
    modelRegistryPath,
    JSON.stringify({ models: [{ model_id: 'gpt-known' }] }),
  );

  assert.throws(
    () => {
      validateAgentRegistry(
        {
          agents: {
            codex: {
              capacity: { window: '5h', limit: 1 },
            },
          },
          execution_profiles: {
            'codex-default': {
              agent: 'codex',
              model: 'gpt-typo',
              fallback_model: 'gpt-known',
              runner: 'reusable-codex-run',
              capacity_pool: 'codex-standard',
              safety: 'standard',
              lifecycle: 'active',
              reasoning_effort: 'high',
            },
          },
        },
        { modelRegistryPath },
      );
    },
    /unknown model: gpt-typo/,
  );
});

test('active Codex execution profiles require a supported reasoning effort', () => {
  const registry = loadAgentRegistry({ registryPath: REGISTRY_PATH });
  for (const effort of [undefined, 'medum']) {
    const malformed = structuredClone(registry);
    malformed.execution_profiles['codex-default'].reasoning_effort = effort;
    assert.throws(
      () => validateAgentRegistry(malformed),
      /codex-default reasoning_effort must be one of: low, medium, high, xhigh, max/,
    );
  }
});

test('validateAgentRegistry rejects invalid capacity entries', () => {
  assert.throws(
    () => {
      validateAgentRegistry({
        agents: {
          codex: {
            capacity: { window: 'bogus', limit: 1 },
          },
        },
      });
    },
    /capacity\.window must be one of/,
  );

  assert.throws(
    () => {
      validateAgentRegistry({
        agents: {
          codex: {
            capacity: { window: '5h', limit: 0 },
          },
        },
      });
    },
    /capacity\.limit must be a positive integer/,
  );
});

test('validateAgentRegistry rejects profiles with unknown agents', () => {
  assert.throws(
    () => {
      validateAgentRegistry({
        agents: {
          codex: {
            capacity: { window: '5h', limit: 1 },
          },
        },
        execution_profiles: {
          bogus: {
            agent: 'missing-agent',
            model: 'gpt-5.5',
            runner: 'reusable-codex-run',
            capacity_pool: 'codex-standard',
            safety: 'standard',
            lifecycle: 'active',
          },
        },
      });
    },
    /references unknown agent/,
  );
});

test('isLocalLoopOwned reads the one agents:local-loop label in any label shape', () => {
  assert.equal(LOCAL_LOOP_LABEL, 'agents:local-loop');
  assert.equal(isLocalLoopOwned(['agent:codex', 'agents:local-loop']), true);
  assert.equal(isLocalLoopOwned([{ name: 'Agents:Local-Loop' }]), true);
  assert.equal(isLocalLoopOwned(['agent:codex', 'agents:keepalive']), false);
  assert.equal(isLocalLoopOwned([]), false);
  assert.equal(isLocalLoopOwned(undefined), false);
});

test('isAgentsPaused reads agents:paused and its agents:pause alias in any label shape', () => {
  assert.equal(isAgentsPaused(['agent:codex', 'agents:paused']), true);
  assert.equal(isAgentsPaused(['agent:codex', 'agents:pause']), true);
  assert.equal(isAgentsPaused([{ name: 'Agents:Paused' }]), true);
  assert.equal(isAgentsPaused([{ name: ' AGENTS:PAUSE ' }]), true);
  assert.equal(isAgentsPaused(['agent:codex', 'agents:keepalive']), false);
  assert.equal(isAgentsPaused([]), false);
  assert.equal(isAgentsPaused(undefined), false);
});

test('resolveAutofixAgent reads capabilities.pr_autofix and fails closed', () => {
  const opts = { registryPath: REGISTRY_PATH };
  const decide = (labels) => resolveAutofixAgent(labels, opts);
  assert.deepEqual(decide(['agent:codex']), { eligible: true, agentKey: 'codex', reason: 'eligible' });
  assert.deepEqual(decide([]), { eligible: true, agentKey: 'codex', reason: 'eligible' });
  assert.deepEqual(decide([{ name: 'agent:auto' }, { name: 'agent:claude' }]),
    { eligible: true, agentKey: 'claude', reason: 'eligible' });
  assert.deepEqual(decide(['agent:muse', 'agent:retry', 'agent:needs-attention']),
    { eligible: true, agentKey: 'muse', reason: 'eligible' });
  assert.deepEqual(decide(['agent:gemini']),
    { eligible: false, agentKey: 'gemini', reason: 'autofix_unsupported' });
  assert.deepEqual(decide(['agent:vibe']),
    { eligible: false, agentKey: 'vibe', reason: 'unknown_agent' });
  assert.deepEqual(decide(['agent:codex', 'agent:cursor']),
    { eligible: false, agentKey: '', reason: 'multiple_agent_labels' });
});

test('one control-label list: agent:auto is the only difference between the two sets', () => {
  assert.deepEqual([...CONTROL_AGENT_KEYS], ['needs-attention', 'rate-limited', 'retry']);
  assert.deepEqual([...NON_ROUTING_AGENT_KEYS].sort(), ['auto', ...CONTROL_AGENT_KEYS].sort());
  assert.ok(Object.isFrozen(CONTROL_AGENT_KEYS));
});

test('one pause-label list, also read by issue intake holds', () => {
  assert.deepEqual([...PAUSE_LABELS], ['agents:paused', 'agents:pause']);
  assert.ok(Object.isFrozen(PAUSE_LABELS));
  for (const label of PAUSE_LABELS) {
    assert.ok(INTAKE_HOLD_LABELS.includes(label), label);
  }
});
