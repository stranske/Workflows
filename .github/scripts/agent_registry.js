'use strict';

const fs = require('node:fs');
const path = require('node:path');

// One owner per PR (docs/LABELS.md `agents:local-loop`): the Orchestrator's local loop
// sets this label when it starts a PR on the owner's machine and removes it when it hands
// the PR to hosted keepalive. Hosted keepalive and hosted autofix read this one constant.
const LOCAL_LOOP_LABEL = 'agents:local-loop';

const ALLOWED_CAPACITY_WINDOWS = new Set(['5h', 'weekly', 'daily']);
const ALLOWED_CODEX_REASONING_EFFORTS = new Set(['low', 'medium', 'high', 'xhigh', 'max']);

function stripTrailingComment(rawLine) {
  const line = String(rawLine ?? '');
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) {
    return '';
  }

  // Keep this intentionally simple: our registry YAML should not rely on inline comments.
  const match = line.match(/^(.*?)(\s+#.*)?$/);
  return (match?.[1] ?? line).replace(/\s+$/, '');
}

function parseScalar(value) {
  const raw = String(value ?? '').trim();
  if (!raw) {
    return '';
  }

  if (raw === 'true') {
    return true;
  }
  if (raw === 'false') {
    return false;
  }

  if (/^-?\d+$/.test(raw)) {
    return Number(raw);
  }

  const quoted = raw.match(/^(['"])(.*)\1$/);
  if (quoted) {
    return quoted[2];
  }

  return raw;
}

function countIndent(line) {
  // Match all leading horizontal whitespace (spaces and tabs).
  const match = String(line).match(/^([ \t]*)/);
  const indentPrefix = match?.[1] ?? '';
  if (indentPrefix.includes('\t')) {
    throw new Error('Registry YAML must use spaces only (tabs are not allowed)');
  }
  if (indentPrefix.length % 2 !== 0) {
    throw new Error(
      `Registry YAML indentation must be multiples of 2 spaces (got ${indentPrefix.length})`,
    );
  }
  return indentPrefix.length;
}

function findNextMeaningfulLine(lines, startIndex) {
  for (let index = startIndex; index < lines.length; index += 1) {
    const stripped = stripTrailingComment(lines[index]);
    if (!stripped.trim()) {
      continue;
    }
    return {
      index,
      indent: countIndent(stripped),
      trimmed: stripped.trim(),
    };
  }
  return null;
}

// Minimal YAML parser for the registry file.
// Supported features:
// - nested mappings via indentation (2 spaces)
// - scalar values (strings, booleans, integers)
// - sequences using "- item" lines (scalar items only)
// Unsupported (intentionally): anchors, multiline strings, flow maps, complex quoting.
function parseRegistryYaml(text) {
  const rawLines = String(text ?? '').split(/\r?\n/);
  const lines = rawLines.map(stripTrailingComment);

  const root = {};
  const stack = [{ indent: -1, container: root }];

  for (let lineIndex = 0; lineIndex < lines.length; lineIndex += 1) {
    const rawLine = lines[lineIndex];
    if (!rawLine.trim()) {
      continue;
    }

    const indent = countIndent(rawLine);
    const trimmed = rawLine.trim();

    while (stack.length > 1 && indent <= stack[stack.length - 1].indent) {
      stack.pop();
    }

    const parent = stack[stack.length - 1].container;

    if (trimmed.startsWith('- ')) {
      if (!Array.isArray(parent)) {
        throw new Error(`Unexpected list item at line ${lineIndex + 1}; parent is not a list`);
      }
      parent.push(parseScalar(trimmed.slice(2)));
      continue;
    }

    const sepIndex = trimmed.indexOf(':');
    if (sepIndex <= 0) {
      throw new Error(`Invalid registry YAML line ${lineIndex + 1}: expected "key: value"`);
    }

    const key = trimmed.slice(0, sepIndex).trim();
    const rest = trimmed.slice(sepIndex + 1).trim();

    if (!key) {
      throw new Error(`Invalid registry YAML line ${lineIndex + 1}: empty key`);
    }
    if (typeof parent !== 'object' || parent === null || Array.isArray(parent)) {
      throw new Error(`Invalid registry YAML line ${lineIndex + 1}: cannot assign key under a list`);
    }

    if (rest) {
      parent[key] = parseScalar(rest);
      continue;
    }

    const next = findNextMeaningfulLine(lines, lineIndex + 1);
    const shouldBeList = Boolean(next && next.indent > indent && next.trimmed.startsWith('- '));
    const child = shouldBeList ? [] : {};
    parent[key] = child;
    stack.push({ indent, container: child });
  }

  return root;
}

function normalizeRegistryOptions(options = {}) {
  if (typeof options === 'string') {
    return { registryPath: options };
  }
  return options || {};
}

function loadAgentRegistry(options = {}) {
  const { registryPath } = normalizeRegistryOptions(options);
  const registryFilePath = registryPath || '.github/agents/registry.yml';
  const raw = fs.readFileSync(registryFilePath, 'utf8');
  const registry = parseRegistryYaml(raw);
  if (!registry || typeof registry !== 'object') {
    throw new Error('Agent registry did not parse into an object');
  }
  if (!registry.agents || typeof registry.agents !== 'object') {
    throw new Error('Agent registry missing required "agents" mapping');
  }
  if (!registry.default_agent || typeof registry.default_agent !== 'string') {
    throw new Error('Agent registry missing required "default_agent" string');
  }
  validateAgentRegistry(registry, { registryPath: registryFilePath });
  return registry;
}

function resolveModelRegistryPath(options = {}) {
  if (options.modelRegistryPath) {
    return options.modelRegistryPath;
  }
  const registryPath = options.registryPath || '.github/agents/registry.yml';
  if (path.isAbsolute(registryPath)) {
    return path.resolve(path.dirname(registryPath), '..', '..', 'config', 'model_registry.json');
  }
  return path.resolve(process.cwd(), 'config', 'model_registry.json');
}

function loadModelRegistryIds(options = {}) {
  const modelRegistryPath = resolveModelRegistryPath(options);
  if (!fs.existsSync(modelRegistryPath)) {
    return null;
  }
  const raw = fs.readFileSync(modelRegistryPath, 'utf8');
  const parsed = JSON.parse(raw);
  if (!Array.isArray(parsed.models)) {
    throw new Error(`Model registry ${modelRegistryPath} missing required models array`);
  }
  return new Set(
    parsed.models
      .map((model) => String(model?.model_id || '').trim())
      .filter(Boolean),
  );
}

function validateAgentCapacity(agentKey, agentConfig) {
  if (!agentConfig || typeof agentConfig !== 'object' || Array.isArray(agentConfig)) {
    throw new Error(`Agent registry entry for ${agentKey} must be an object`);
  }

  const capacity = agentConfig.capacity;
  if (!capacity || typeof capacity !== 'object' || Array.isArray(capacity)) {
    throw new Error(`Agent config missing capacity block for agent: ${agentKey}`);
  }

  const window = String(capacity.window || '').trim();
  if (!ALLOWED_CAPACITY_WINDOWS.has(window)) {
    throw new Error(
      `Agent ${agentKey} capacity.window must be one of: ${Array.from(ALLOWED_CAPACITY_WINDOWS).join(', ')}`,
    );
  }

  if (!Number.isInteger(capacity.limit) || capacity.limit <= 0) {
    throw new Error(`Agent ${agentKey} capacity.limit must be a positive integer`);
  }
}

function validateAgentRegistry(registry, options = {}) {
  const knownModelIds = loadModelRegistryIds(options);

  for (const [agentKey, agentConfig] of Object.entries(registry.agents || {})) {
    validateAgentCapacity(agentKey, agentConfig);
  }

  for (const [profileId, profile] of Object.entries(registry.execution_profiles || {})) {
    validateExecutionProfile(profileId, profile, registry, { knownModelIds });
  }
}

function validateExecutionProfile(profileId, profile, registry, options = {}) {
  if (!profile || typeof profile !== 'object' || Array.isArray(profile)) {
    throw new Error(`Execution profile ${profileId} must be an object`);
  }
  const agent = String(profile.agent || '').trim();
  if (!agent || !registry.agents?.[agent]) {
    throw new Error(`Execution profile ${profileId} references unknown agent: ${agent || '(empty)'}`);
  }
  for (const field of ['model', 'runner', 'capacity_pool', 'safety', 'lifecycle']) {
    if (!String(profile[field] || '').trim()) {
      throw new Error(`Execution profile ${profileId} missing required field: ${field}`);
    }
  }
  if (agent === 'codex' && profile.lifecycle === 'active') {
    const effort = String(profile.reasoning_effort || '').trim();
    if (!ALLOWED_CODEX_REASONING_EFFORTS.has(effort)) {
      throw new Error(
        `Execution profile ${profileId} reasoning_effort must be one of: ${Array.from(ALLOWED_CODEX_REASONING_EFFORTS).join(', ')}`,
      );
    }
  }
  if (options.knownModelIds) {
    for (const field of ['model', 'fallback_model']) {
      const modelId = String(profile[field] || '').trim();
      if (modelId && !options.knownModelIds.has(modelId)) {
        throw new Error(
          `Execution profile ${profileId} references unknown ${field}: ${modelId}`,
        );
      }
    }
  }
}

function resolveExecutionProfile(profileId, options = {}) {
  const { registryPath } = normalizeRegistryOptions(options);
  const registry = loadAgentRegistry({ registryPath });
  const id = String(profileId || '').trim() || 'codex-default';
  const profile = registry.execution_profiles?.[id];
  if (!profile) {
    const known = Object.keys(registry.execution_profiles || {}).sort();
    throw new Error(
      `Unknown execution profile: ${id}. Known profiles: ${known.join(', ') || '(none)'}`,
    );
  }
  validateExecutionProfile(id, profile, registry);
  if (String(profile.lifecycle || '').trim() !== 'active') {
    throw new Error(
      `Execution profile ${id} has lifecycle ${profile.lifecycle || '(empty)'}; ` +
        'ordinary agent execution accepts active profiles only',
    );
  }
  return {
    id,
    ...profile,
  };
}

function normalizeLabel(label) {
  if (!label) {
    return '';
  }
  if (typeof label === 'string') {
    return label.trim().toLowerCase();
  }
  if (typeof label === 'object' && typeof label.name === 'string') {
    return label.name.trim().toLowerCase();
  }
  return '';
}

function isLocalLoopOwned(labels) {
  const labelList = Array.isArray(labels) ? labels : [];
  return labelList.map(normalizeLabel).includes(LOCAL_LOOP_LABEL);
}

// Operator pause labels (docs/LABELS.md `agents:paused`; `agents:pause` is the accepted alias).
// Keepalive, Agents PR Health, issue intake, hosted autofix and bot-comment handling read this list.
const PAUSE_LABELS = Object.freeze(['agents:paused', 'agents:pause']);

function isAgentsPaused(labels) {
  const labelList = Array.isArray(labels) ? labels : [];
  return labelList.map(normalizeLabel).some((label) => PAUSE_LABELS.includes(label));
}

// `agent:<key>` labels that report a state or ask for a retry and never ask for agent work
// (docs/LABELS.md). The one list every label reader uses. Readers that only ask "is this PR
// agent work" (keepalive evaluation, the keepalive sweeps, Agents PR Health, Gate Followups'
// autofix gate) use this list, so `agent:auto` counts as agent work there.
const CONTROL_AGENT_KEYS = Object.freeze(['needs-attention', 'rate-limited', 'retry']);

// Keys that never name a concrete agent: the control keys plus `auto`, which asks the
// delegation policy to choose one. Readers that need the concrete agent (hosted autofix
// routing, delegation, intake) use this set.
const NON_ROUTING_AGENT_KEYS = new Set(['auto', ...CONTROL_AGENT_KEYS]);

// Suffixes after `agent:` / `agents:` that are control or metadata labels, never an agent
// assignment (docs/LABELS.md). The one list read by issue intake (consumer check_labels, root
// bridge_preflight and chatgpt_sync) and the reusable issue bridge. `agent:auto` sits beside a
// concrete `agent:<name>` label on issues, so it must not count as a second agent.
const NON_AGENT_LABEL_SUFFIXES = new Set([
  ...NON_ROUTING_AGENT_KEYS,
  'keepalive',
  'formatted',
  'optimize',
  'allow-change',
  'apply-suggestions',
  'debug',
  'format',
  'sync-failed',
  'sync-required',
  'auto-pilot',
  'auto-pilot-pause',
  'auto-pilot-failed',
  'activated',
  'decompose',
  'paused',
  'pause',
  'local-loop',
]);

// Holds that keep an issue out of the agent bridge (docs/LABELS.md). Intake does not start the
// bridge while one is present. Removing the hold fires an `unlabeled` event, and that event
// re-runs intake, so the hold is cleared by the same action that lifts it.
const INTAKE_HOLD_LABELS = Object.freeze([
  'needs-human',
  ...PAUSE_LABELS,
  'agents:auto-pilot-pause',
  'intake:held',
]);

// The agent key a label assigns (`agent:codex` -> `codex`), or '' for a control, metadata or
// non-agent label.
function agentKeyFromLabel(label) {
  const match = normalizeLabel(label).match(/^agents?:([a-z0-9-]+)$/);
  if (!match || NON_AGENT_LABEL_SUFFIXES.has(match[1])) {
    return '';
  }
  return match[1];
}

// The intake holds present on an issue, in INTAKE_HOLD_LABELS order.
function findIntakeHoldLabels(labels) {
  const present = new Set((Array.isArray(labels) ? labels : []).map(normalizeLabel));
  return INTAKE_HOLD_LABELS.filter((label) => present.has(label));
}

// Which agent hosted autofix would run for these PR labels, decided from the registry's
// `capabilities.pr_autofix` before any runner slot is reserved. Fails closed: an agent label
// the registry does not know (agent:vibe), an agent without hosted autofix (gemini), or two
// explicit agent labels yield eligible=false. No explicit agent label means the default agent
// (the human-PR escalation path).
function resolveAutofixAgent(labels, options = {}) {
  const { registryPath } = normalizeRegistryOptions(options);
  const registry = loadAgentRegistry({ registryPath });
  const labelList = Array.isArray(labels) ? labels : [];
  const requested = Array.from(new Set(
    labelList
      .map(normalizeLabel)
      .filter((value) => value.startsWith('agent:'))
      .map((value) => value.slice('agent:'.length))
      .filter((key) => key && !NON_ROUTING_AGENT_KEYS.has(key)),
  ));
  if (requested.length > 1) {
    return { eligible: false, agentKey: '', reason: 'multiple_agent_labels' };
  }
  const agentKey = requested[0] || registry.default_agent;
  const config = registry.agents[agentKey];
  if (!config) {
    return { eligible: false, agentKey, reason: 'unknown_agent' };
  }
  if (config.capabilities?.pr_autofix !== true) {
    return { eligible: false, agentKey, reason: 'autofix_unsupported' };
  }
  return { eligible: true, agentKey, reason: 'eligible' };
}

function resolveAgentRoutingFromLabels(labels, options = {}) {
  const { registryPath } = normalizeRegistryOptions(options);
  const registry = loadAgentRegistry({ registryPath });
  const labelList = Array.isArray(labels) ? labels : [];
  const agentLabels = labelList
    .map(normalizeLabel)
    .filter(Boolean)
    .filter((value) => value.startsWith('agent:'));

  const requestedAgents = agentLabels.map((value) => value.slice('agent:'.length));
  const uniqueRequested = new Set(requestedAgents);
  const hasAuto = uniqueRequested.has('auto');
  const explicitRequested = Array.from(uniqueRequested).filter((value) => value !== 'auto');

  if (explicitRequested.length > 1) {
    throw new Error(`Multiple agent labels present: ${explicitRequested.join(', ')}`);
  }
  let mode = 'default';
  let agentKey = registry.default_agent;
  let requested = null;

  if (hasAuto && explicitRequested.length === 1) {
    mode = 'auto';
    agentKey = explicitRequested[0];
    requested = 'auto';
  } else if (explicitRequested.length === 1) {
    mode = 'explicit';
    agentKey = explicitRequested[0];
    requested = agentKey;
  } else if (hasAuto) {
    mode = 'auto';
    agentKey = registry.default_agent;
    requested = 'auto';
  }

  if (!registry.agents[agentKey]) {
    const known = Object.keys(registry.agents).sort();
    throw new Error(`Unknown agent key: ${agentKey}. Known agents: ${known.join(', ') || '(none)'}`);
  }

  return {
    mode,
    agentKey,
    requested,
  };
}

function resolveAgentFromLabels(labels, options = {}) {
  const { registryPath } = normalizeRegistryOptions(options);
  const routing = resolveAgentRoutingFromLabels(labels, { registryPath });
  return routing.agentKey;
}

function getAgentConfig(agentKey, options = {}) {
  const { registryPath } = normalizeRegistryOptions(options);
  const registry = loadAgentRegistry({ registryPath });
  const key = String(agentKey || '').trim() || registry.default_agent;
  const config = registry.agents[key];
  if (!config) {
    const known = Object.keys(registry.agents).sort();
    throw new Error(`Unknown agent key: ${key}. Known agents: ${known.join(', ') || '(none)'}`);
  }
  return config;
}

function getRunnerWorkflow(agentKey, options = {}) {
  const { registryPath } = normalizeRegistryOptions(options);
  const config = getAgentConfig(agentKey, { registryPath });
  const workflow = String(config.runner_workflow || '').trim();
  if (!workflow) {
    throw new Error(`Agent config missing runner_workflow for agent: ${agentKey}`);
  }
  return workflow;
}

/**
 * Return all automation logins across all agents in the registry.
 * Useful for detecting bot-authored comments/commits.
 */
function getAllAutomationLogins(options = {}) {
  const { registryPath } = normalizeRegistryOptions(options);
  const registry = loadAgentRegistry({ registryPath });
  const logins = new Set();
  for (const config of Object.values(registry.agents)) {
    const list = Array.isArray(config.automation_logins)
      ? config.automation_logins
      : [];
    for (const login of list) {
      logins.add(String(login));
    }
  }
  return Array.from(logins);
}

/**
 * Build a CANDIDATES map keyed by agent name, each value being
 * an array of readiness_candidates from the registry.
 * Drop-in replacement for the hardcoded CANDIDATES object.
 */
function getReadinessCandidates(options = {}) {
  const { registryPath } = normalizeRegistryOptions(options);
  const registry = loadAgentRegistry({ registryPath });
  const result = {};
  for (const [key, config] of Object.entries(registry.agents)) {
    result[key] = Array.isArray(config.readiness_candidates)
      ? config.readiness_candidates.map(String)
      : [];
  }
  return result;
}

/**
 * Return the keepalive marker prefix from registry,
 * falling back to 'agent-keepalive' if not set.
 */
function getKeepaliveMarkerPrefix(options = {}) {
  const { registryPath } = normalizeRegistryOptions(options);
  const registry = loadAgentRegistry({ registryPath });
  return String(
    registry.keepalive_marker_prefix || 'agent-keepalive'
  );
}

function getAgentEntries(options = {}) {
  const { registryPath } = normalizeRegistryOptions(options);
  const registry = loadAgentRegistry({ registryPath });
  return Object.entries(registry.agents || {}).map(([key, config]) => ({
    key,
    config: config || {},
  }));
}

function getAgentPreflightConfigs({ registryPath, includeDisabled = false } = {}) {
  const entries = getAgentEntries({ registryPath });
  const configs = [];
  for (const entry of entries) {
    const preflight = entry.config?.preflight || {};
    const enabled = includeDisabled ? true : preflight.enabled !== false;
    if (!enabled) {
      continue;
    }
    const assignUser =
      preflight.assign_user ??
      preflight.user ??
      (Array.isArray(entry.config.readiness_candidates)
        ? entry.config.readiness_candidates[0]
        : '');
    const command = preflight.command_phrase ?? preflight.command ?? '';
    if (!assignUser) {
      continue;
    }
    configs.push({
      key: entry.key,
      assign_user: String(assignUser).trim(),
      command_phrase: String(command || '').trim(),
    });
  }
  return configs;
}

module.exports = {
  agentKeyFromLabel,
  CONTROL_AGENT_KEYS,
  findIntakeHoldLabels,
  getAllAutomationLogins,
  getAgentConfig,
  getAgentEntries,
  getAgentPreflightConfigs,
  getKeepaliveMarkerPrefix,
  getReadinessCandidates,
  getRunnerWorkflow,
  INTAKE_HOLD_LABELS,
  isAgentsPaused,
  isLocalLoopOwned,
  LOCAL_LOOP_LABEL,
  loadAgentRegistry,
  NON_AGENT_LABEL_SUFFIXES,
  NON_ROUTING_AGENT_KEYS,
  parseRegistryYaml,
  PAUSE_LABELS,
  resolveExecutionProfile,
  resolveAgentFromLabels,
  resolveAgentRoutingFromLabels,
  resolveAutofixAgent,
  validateAgentRegistry,
};
