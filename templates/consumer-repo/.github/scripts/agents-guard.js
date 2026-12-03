// @ts-check
// The agents guard acts as a safety net for automation workflows. It protects
// critical agent entry points from unauthorized changes and now also asserts
// that pull_request_target executions never checkout untrusted refs or echo
// repository secrets.

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const DEFAULT_MARKER = '<!-- agents-guard-marker -->';
const PERMISSION_LABEL = 'agents:allow-change';
const SHA40_REGEX = /^[0-9a-f]{40}$/;

const DEFAULT_PROTECTED_PATHS = ['.github/workflows/agents-*.yml'];
const DEPENDENCY_UPDATE_BOT_LOGINS = new Set(['dependabot[bot]', 'renovate[bot]']);
const TRUSTED_DEPENDENCY_AUTHOR_ASSOCIATIONS = new Set(['OWNER', 'MEMBER', 'COLLABORATOR']);
const LEGACY_ALLOW_REMOVED_PATHS = [
  // Keepalive consolidation retired the standalone keepalive sweeps.
  '.github/workflows/agents-75-keepalive-on-gate.yml',
  '.github/workflows/agents-keepalive-pr.yml',
  // Issue intake now serves as the sole public entry point; the
  // ChatGPT wrapper was intentionally removed.
  '.github/workflows/agents-63-chatgpt-issue-sync.yml',
  // Redundant issue intake workflow removed in favor of the primary entrypoint.
  '.github/workflows/agents-63-issue-intake.yml',
  // Clean up retired agent workflows from .github/workflows to reduce noise.
  '.github/workflows/agents-64-pr-comment-commands.yml',
  '.github/workflows/agents-74-pr-body-writer.yml',
  // Legacy pr-meta workflows superseded by agents-pr-meta-v4.yml.
  // v1 had corrupted workflow ID, v2/v3 were still running and failing.
  // Archived to archives/github-actions/2025-12-02-pr-meta-legacy/
  '.github/workflows/agents-pr-meta.yml',
  '.github/workflows/agents-pr-meta-v2.yml',
  '.github/workflows/agents-pr-meta-v3.yml',
  // v1 verify-to-issue workflow deprecated; v2 is the active version.
  // Archived to archives/deprecated-workflows/
  '.github/workflows/agents-verify-to-issue.yml',
  // Issue 2275 retired the unnumbered belt alias wrappers after callers were
  // rewired to agents-71/72/73 directly.
  '.github/workflows/agents-belt-dispatcher.yml',
  '.github/workflows/agents-belt-worker.yml',
  '.github/workflows/agents-belt-conveyor.yml',
];

const CONSUMER_ONLY_ALLOW_REMOVED_PATHS = [
  // Wave 0 cleanup removes deprecated consumer-template workflows past the
  // 2026-02-15 deprecation deadline so sync PRs can delete stale copies.
  '.github/workflows/agents-autofix-loop.yml',
  '.github/workflows/agents-bot-comment-handler.yml',
  '.github/workflows/agents-keepalive-loop.yml',
  '.github/workflows/agents-verify-to-issue-v2.yml',
  // The verify-to-new-pr autopilot bridge was collapsed into the main workflow.
  '.github/workflows/agents-verify-to-new-pr-autopilot.yml',
  // Some Template-based consumers shipped this legacy unnumbered workflow.
  '.github/workflows/agents-orchestrator.yml',
];

const ALLOW_REMOVED_PATHS = new Set(
  [...LEGACY_ALLOW_REMOVED_PATHS, ...CONSUMER_ONLY_ALLOW_REMOVED_PATHS]
    .map((entry) => entry.toLowerCase()),
);
const CONSUMER_ONLY_REMOVED_PATHS = new Set(
  CONSUMER_ONLY_ALLOW_REMOVED_PATHS.map((entry) => entry.toLowerCase()),
);

function isConsumerOnlyRemovalAllowed(normalizedPath, repository) {
  if (!CONSUMER_ONLY_REMOVED_PATHS.has(normalizedPath)) {
    return true;
  }
  return String(repository || '').toLowerCase() !== 'stranske/workflows';
}

function isAllowlistedRemoval({ status, current = '', previous = '', repository = '' } = {}) {
  if (status !== 'removed') {
    return false;
  }

  const normalizedPath = normalizePattern(current || previous).toLowerCase();
  return ALLOW_REMOVED_PATHS.has(normalizedPath) && isConsumerOnlyRemovalAllowed(normalizedPath, repository);
}

function isArchivePath(filePath) {
  const normalized = normalizePattern(filePath || '').toLowerCase();
  return (
    normalized.startsWith('archives/') ||
    normalized.startsWith('.github/workflows/archive/') ||
    normalized.startsWith('.github/workflows-archive/')
  );
}

function isAllowlistedArchiveRename({ status, current = '', previous = '', repository = '' } = {}) {
  if (status !== 'renamed' || !previous || !current || !isArchivePath(current)) {
    return false;
  }

  const normalizedPrevious = normalizePattern(previous).toLowerCase();
  return (
    ALLOW_REMOVED_PATHS.has(normalizedPrevious) &&
    isConsumerOnlyRemovalAllowed(normalizedPrevious, repository)
  );
}

const PULL_REQUEST_TARGET_EVENT = 'pull_request_target';
const HEAD_SHA_REF_REGEX = /\bref:\s*\$\{\{\s*github\.event\.pull_request\.head\.sha\s*\}\}/i;
const SECRETS_EXPRESSION_REGEX = /\$\{\{\s*secrets\.[^}]+\}\}/i;

function escapeRegex(text) {
  return text.replace(/[.+^${}()|[\]\\]/g, '\\$&');
}

function globToRegExp(glob) {
  let result = '';
  let i = 0;
  while (i < glob.length) {
    const char = glob[i];
    if (char === '*') {
      const nextChar = glob[i + 1];
      if (nextChar === '*') {
        result += '.*';
        i += 2;
      } else {
        result += '[^/]*';
        i += 1;
      }
    } else if (char === '?') {
      result += '[^/]';
      i += 1;
    } else {
      result += escapeRegex(char);
      i += 1;
    }
  }
  return new RegExp(`^${result}$`);
}

function normalizePattern(pattern) {
  return pattern.replace(/^\/+/, '');
}

function detectPullRequestTargetViolations(source) {
  const lines = String(source || '').split(/\r?\n/);
  const violations = [];

  let checkoutState = null;
  let runBlockState = null;

  for (let index = 0; index < lines.length; index += 1) {
    const rawLine = lines[index];
    const indent = (rawLine.match(/^\s*/) || [''])[0].length;
    const trimmed = rawLine.trim();
    const isComment = /^\s*#/.test(rawLine);

    if (checkoutState && (indent < checkoutState.indent || (indent === checkoutState.indent && /^-\s+/.test(trimmed)))) {
      checkoutState = null;
    }

    if (runBlockState && indent <= runBlockState.indent && trimmed !== '') {
      runBlockState = null;
    }

    if (runBlockState) {
      if (!isComment && SECRETS_EXPRESSION_REGEX.test(rawLine)) {
        violations.push({
          type: 'secrets-run',
          line: index + 1,
          snippet: trimmed || rawLine.trim(),
        });
      }
      continue;
    }

    if (isComment) {
      continue;
    }

    if (checkoutState && HEAD_SHA_REF_REGEX.test(trimmed)) {
      violations.push({
        type: 'checkout-head-sha',
        line: index + 1,
        snippet: trimmed,
        anchor: checkoutState.line,
      });
      checkoutState = null;
      continue;
    }

    let usesMatch = rawLine.match(/^(\s*)-\s+uses:\s*actions\/checkout\b/i);
    if (!usesMatch) {
      usesMatch = rawLine.match(/^(\s*)uses:\s*actions\/checkout\b/i);
    }
    if (usesMatch) {
      checkoutState = { indent: usesMatch[1].length, line: index + 1 };
      continue;
    }

    let runMatch = rawLine.match(/^(\s*)-\s+run:\s*([|>])?\s*(.*)$/);
    if (!runMatch) {
      runMatch = rawLine.match(/^(\s*)run:\s*([|>])?\s*(.*)$/);
    }
    if (runMatch) {
      const inlineCommand = runMatch[3] || '';
      if (inlineCommand && SECRETS_EXPRESSION_REGEX.test(inlineCommand)) {
        violations.push({
          type: 'secrets-run',
          line: index + 1,
          snippet: inlineCommand.trim(),
        });
      }

      if (runMatch[2]) {
        runBlockState = { indent: runMatch[1].length, line: index + 1 };
      }
    }
  }

  return violations;
}

function formatPullRequestTargetViolation(violation) {
  if (!violation || typeof violation !== 'object') {
    return '• Unsafe workflow pattern detected.';
  }

  const line = violation.line ? `Line ${violation.line}` : 'Unspecified line';
  switch (violation.type) {
    case 'checkout-head-sha':
      return `${line}: actions/checkout must not target github.event.pull_request.head.sha in pull_request_target workflows.`;
    case 'secrets-run':
      return `${line}: run command references the secrets context (${violation.snippet || '${{ secrets.* }}'}).`;
    default:
      return `${line}: Unsafe workflow pattern detected.`;
  }
}

function validatePullRequestTargetSafety({
  eventName = process.env.GITHUB_EVENT_NAME || '',
  workflowPath = '.github/workflows/agents-guard.yml',
  workspaceRoot = process.env.GITHUB_WORKSPACE || process.cwd(),
  fsModule = fs,
} = {}) {
  const normalizedEvent = String(eventName || '').toLowerCase();
  if (normalizedEvent !== PULL_REQUEST_TARGET_EVENT) {
    return { checked: false, violations: [] };
  }

  const resolvedPath = path.resolve(workspaceRoot, workflowPath);

  let source;
  try {
    source = fsModule.readFileSync(resolvedPath, { encoding: 'utf-8' });
  } catch (error) {
    throw new Error(`Failed to read ${workflowPath}: ${error.message}`);
  }

  const violations = detectPullRequestTargetViolations(source);
  if (violations.length > 0) {
    const bulletList = violations.map((violation) => formatPullRequestTargetViolation(violation)).join('\n');
    throw new Error(
      `Unsafe pull_request_target usage detected in ${workflowPath}:\n${bulletList}`,
    );
  }

  return { checked: true, violations: [] };
}

function parseCodeowners(content) {
  if (!content) {
    return [];
  }

  const entries = [];
  const lines = content.split(/\r?\n/);
  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line || line.startsWith('#')) {
      continue;
    }

    const parts = line.split(/\s+/).filter(Boolean);
    if (parts.length < 2) {
      continue;
    }

    const pattern = parts[0];
    const normalized = normalizePattern(pattern);
    const owners = parts.slice(1);
    entries.push({
      pattern,
      owners,
      regex: globToRegExp(normalized),
    });
  }

  return entries;
}

function findCodeowners(entries, filePath) {
  const normalizedPath = filePath.replace(/^\/+/, '');
  let owners = [];
  for (const entry of entries) {
    if (entry.regex.test(normalizedPath)) {
      owners = entry.owners;
    }
  }
  return owners;
}

function listRelevantFiles(files) {
  return files.filter((file) => {
    if (!file || typeof file !== 'object') {
      return false;
    }

    const current = file.filename || '';
    const previous = file.previous_filename || '';

    // Treat most agents-* workflows as relevant, but allow a small
    // unprotected exceptions list for utility workflows (e.g. agents-64).
    if (current.startsWith('.github/workflows/agents-')) {
      // agents-64-verify-agent-assignment.yml is intentionally excluded from guard protection
      // because it is a utility workflow used to verify agent assignment and does not affect
      // agent logic or security. This policy is documented in .github/README.md under
      // "Workflow Guard Exceptions". If you need to change this policy, update both this file
      // and the documentation accordingly.
      if (current.endsWith('agents-64-verify-agent-assignment.yml')) {
        return false;
      }
      return true;
    }
    if (previous && previous.startsWith('.github/workflows/agents-')) {
      return true;
    }
    return false;
  });
}

function summarizeTouchedFiles(files) {
  if (!files.length) {
    return '- (no files in scope detected)';
  }

  return files
    .map((file) => {
      const current = file.filename || '';
      const previous = file.previous_filename || '';
      const status = file.status || '';

      if (status === 'renamed' && previous) {
        return `- ${previous} → ${current} (${status})`;
      }

      return `- ${current} (${status})`;
    })
    .join('\n');
}

function collectLatestApprovals(reviews) {
  const latestReviewStates = new Map();
  for (const review of reviews || []) {
    if (!review || typeof review !== 'object') {
      continue;
    }

    const login = review.user && review.user.login
      ? String(review.user.login).toLowerCase()
      : '';
    if (!login) {
      continue;
    }

    const state = review.state ? String(review.state).toUpperCase() : '';
    if (!state) {
      continue;
    }

    latestReviewStates.set(login, state);
  }

  return new Set(
    [...latestReviewStates.entries()]
      .filter(([, state]) => state === 'APPROVED')
      .map(([login]) => login),
  );
}

function extractLabelNames(labels) {
  return new Set(
    (labels || [])
      .map((label) => (label && label.name ? String(label.name).toLowerCase() : ''))
      .filter(Boolean),
  );
}

function parseActionReferenceLine(line) {
  const match = String(line || '').match(/^\s*(?:-\s*)?uses:\s*["']?([^@\s#'"]+)@([^\s#'"]+)["']?(?:\s*(?:#.*)?)?$/i);
  if (!match) {
    return null;
  }

  return {
    action: match[1].toLowerCase(),
    ref: match[2],
  };
}

function sameActionSequence(left, right) {
  if (left.length !== right.length) {
    return false;
  }

  for (let index = 0; index < left.length; index += 1) {
    if (left[index].action !== right[index].action) {
      return false;
    }
  }

  return true;
}

function sameActionRefSequence(left, right) {
  if (left.length !== right.length) {
    return false;
  }

  for (let index = 0; index < left.length; index += 1) {
    if (left[index].action !== right[index].action || left[index].ref !== right[index].ref) {
      return false;
    }
  }

  return true;
}

function patchChangesOnlyActionReferences(patch) {
  if (!patch || typeof patch !== 'string') {
    return false;
  }

  const removedRefs = [];
  const addedRefs = [];
  for (const rawLine of patch.split(/\r?\n/)) {
    if (!rawLine || rawLine.startsWith('+++') || rawLine.startsWith('---')) {
      continue;
    }

    const marker = rawLine[0];
    if (marker !== '+' && marker !== '-') {
      continue;
    }

    const parsed = parseActionReferenceLine(rawLine.slice(1));
    if (!parsed) {
      return false;
    }

    if (marker === '-') {
      removedRefs.push(parsed);
    } else {
      addedRefs.push(parsed);
    }
  }

  if (removedRefs.length === 0 || addedRefs.length === 0) {
    return false;
  }

  return sameActionSequence(removedRefs, addedRefs) &&
    !sameActionRefSequence(removedRefs, addedRefs);
}

function evaluateGuard({
  files = [],
  labels = [],
  reviews = [],
  codeownersContent = '',
  protectedPaths = DEFAULT_PROTECTED_PATHS,
  labelName = 'agents:allow-change',
  authorLogin = '',
  authorAssociation = '',
  marker = DEFAULT_MARKER,
  repository = process.env.GITHUB_REPOSITORY || '',
} = {}) {
  const normalizedLabelName = String(labelName).toLowerCase();

  const protectedEntries = (protectedPaths || [])
    .map((pattern) => {
      const normalized = normalizePattern(pattern || '');
      const isGlob = /[*?]/.test(normalized);
      return {
        pattern: pattern || normalized,
        normalized,
        isGlob,
        regex: isGlob ? globToRegExp(normalized) : null,
      };
    })
    .filter((entry) => entry.normalized);

  const exactProtected = new Map(
    protectedEntries
      .filter((entry) => !entry.isGlob)
      .map((entry) => [entry.normalized, entry.pattern])
  );
  const globProtected = protectedEntries.filter((entry) => entry.isGlob);

  const matchProtectedPath = (filePath) => {
    if (!filePath) {
      return null;
    }
    const normalized = normalizePattern(filePath);
    if (!normalized) {
      return null;
    }
    if (exactProtected.has(normalized)) {
      return filePath;
    }
    for (const entry of globProtected) {
      if (entry.regex && entry.regex.test(normalized)) {
        return filePath;
      }
    }
    return null;
  };

  const relevantFiles = listRelevantFiles(files);
  const fatalViolations = [];
  const modifiedProtectedPaths = new Set();
  const touchedProtectedPaths = new Set();

  for (const file of relevantFiles) {
    const current = file.filename || '';
    const previous = file.previous_filename || '';
    const status = file.status || '';

    const protectedPath = matchProtectedPath(current) || (previous ? matchProtectedPath(previous) : null);

    const removalAllowed = isAllowlistedRemoval({
      status,
      current,
      previous,
      repository,
    });
    const archiveRenameAllowed = isAllowlistedArchiveRename({
      status,
      current,
      previous,
      repository,
    });

    if (protectedPath) {
      touchedProtectedPaths.add(protectedPath);
      if (status === 'removed') {
        if (removalAllowed) {
          continue;
        }
        fatalViolations.push(`• ${current} was deleted.`);
        continue;
      }

      if (status === 'renamed' && previous) {
        if (archiveRenameAllowed) {
          continue;
        }
        fatalViolations.push(`• ${previous} was renamed to ${current}.`);
        continue;
      }

      if (status === 'modified') {
        modifiedProtectedPaths.add(protectedPath);
      }
    }
  }

  const labelNames = extractLabelNames(labels);
  const hasAllowLabel = labelNames.has(normalizedLabelName);

  const approvedLogins = collectLatestApprovals(reviews);

  const codeownerEntries = parseCodeowners(codeownersContent);
  const codeownerLogins = new Set();
  const relevantCodeownerPaths = touchedProtectedPaths.size > 0
    ? [...touchedProtectedPaths]
    : protectedEntries.map((entry) => entry.pattern);

  for (const path of relevantCodeownerPaths) {
    const owners = findCodeowners(codeownerEntries, path);
    for (const ownerSlug of owners) {
      if (!ownerSlug || !ownerSlug.startsWith('@')) {
        continue;
      }
      const name = ownerSlug.slice(1).trim();
      if (!name || name.includes('/')) {
        // Team owners cannot be expanded without additional permissions.
        continue;
      }
      codeownerLogins.add(name.toLowerCase());
    }
  }

  const normalizedAuthor = authorLogin ? String(authorLogin).toLowerCase() : '';
  const normalizedAuthorAssociation = authorAssociation
    ? String(authorAssociation).toUpperCase()
    : '';
  const authorIsCodeowner = Boolean(
    normalizedAuthor && codeownerLogins.has(normalizedAuthor),
  );
  const hasExternalApproval = [...codeownerLogins].some((login) => approvedLogins.has(login));
  const hasCodeownerApproval = Boolean(hasExternalApproval || authorIsCodeowner);

  const hasProtectedChanges = modifiedProtectedPaths.size > 0;
  const protectedChangesAreDependencyOnly = hasProtectedChanges && relevantFiles
    .filter((file) => file.status === 'modified' && matchProtectedPath(file.filename || ''))
    .every((file) => patchChangesOnlyActionReferences(file.patch || ''));
  const isDependencyUpdateBot = Boolean(
    normalizedAuthor && DEPENDENCY_UPDATE_BOT_LOGINS.has(normalizedAuthor),
  );
  const authorCanUseDependencyBypass = Boolean(
    isDependencyUpdateBot ||
      (normalizedAuthorAssociation &&
        TRUSTED_DEPENDENCY_AUTHOR_ASSOCIATIONS.has(normalizedAuthorAssociation)),
  );
  // Security note: the `agents:allow-change` label can bypass CODEOWNER approval
  // only for protected workflow dependency reference updates. This keeps routine
  // action version alignment moving while arbitrary workflow logic edits still
  // require CODEOWNER review.
  const hasDependencyUpgradeBypass = Boolean(
    hasAllowLabel &&
      authorCanUseDependencyBypass &&
      protectedChangesAreDependencyOnly,
  );
  const needsApproval = hasProtectedChanges && !hasCodeownerApproval && !hasDependencyUpgradeBypass;
  const needsLabel = hasProtectedChanges && !hasAllowLabel && !hasCodeownerApproval;

  const failureReasons = [];
  if (fatalViolations.length > 0) {
    failureReasons.push(...fatalViolations);
  }

  if (modifiedProtectedPaths.size > 0 && (needsLabel || needsApproval)) {
    const modifiedList = [...modifiedProtectedPaths].map((path) => `• ${path}`).join('\n');
    failureReasons.push(`Protected workflows modified:\n${modifiedList}`);
    if (needsLabel) {
      failureReasons.push('Missing `agents:allow-change` label.');
    }
    if (needsApproval) {
      const codeownerHint = codeownerLogins.size > 0
        ? `Request approval from a CODEOWNER (${[...codeownerLogins].map((login) => `@${login}`).join(', ')}).`
        : 'Request approval from a CODEOWNER.';
      failureReasons.push(codeownerHint);
    }
  }

  const blocked = failureReasons.length > 0;
  const plainFirstReason = blocked
    ? failureReasons[0].replace(/^[\s•*-]+/, '').trim()
    : '';
  const summary = blocked
    ? (plainFirstReason
      ? `Health 45 Agents Guard blocked this PR: ${plainFirstReason}`
      : 'Health 45 Agents Guard blocked this PR.')
    : 'Health 45 Agents Guard passed.';

  let commentBody = null;
  let instructions = [];
  const touchedFilesText = summarizeTouchedFiles(relevantFiles);
  if (blocked) {
    if (fatalViolations.length > 0) {
      instructions.push('Restore the deleted or renamed workflows. These files cannot be moved or removed.');
    }
    if (needsLabel) {
      instructions.push('Apply the `agents:allow-change` label to this pull request once the change is justified.');
    }
    if (needsApproval) {
      if (codeownerLogins.size > 0) {
        const ownersList = [...codeownerLogins].map((login) => `@${login}`).join(', ');
        instructions.push(`Ask a CODEOWNER (${ownersList}) to review and approve the change.`);
      } else {
        instructions.push('Ask a CODEOWNER to review and approve the change.');
      }
    }
    instructions.push('Push an update or re-run this workflow after addressing the issues.');

    commentBody = [
      marker,
      '**Health 45 Agents Guard** stopped this pull request.',
      '',
      '**What we found**',
      ...failureReasons.map((reason) => `- ${reason}`),
      '',
      '**Next steps**',
      ...instructions.map((step) => `- ${step}`),
      '',
      '**Files seen in this run**',
      touchedFilesText,
    ].join('\n');
  }

  const warnings = [];
  if (blocked && fatalViolations.length === 0 && modifiedProtectedPaths.size === 0) {
    warnings.push('Guard triggered but no protected file changes were found.');
  }

  return {
    blocked,
    summary,
    marker,
    failureReasons,
    instructions,
    commentBody,
    touchedFilesText,
    warnings,
    hasAllowLabel,
    hasCodeownerApproval,
    authorIsCodeowner,
    needsLabel,
    needsApproval,
    hasDependencyUpgradeBypass,
    protectedChangesAreDependencyOnly,
    isDependencyUpdateBot,
    authorCanUseDependencyBypass,
    modifiedProtectedPaths: [...modifiedProtectedPaths],
    touchedProtectedPaths: [...touchedProtectedPaths],
    fatalViolations,
    codeownerLogins: [...codeownerLogins],
    relevantFiles,
  };
}

function routingLabelsFromRegistry(text) {
  // Parse only the canonical agents mapping, never execute registry contents.
  const labels = new Set(['agent:auto', 'agent:copilot', 'agents:keepalive']);
  const agents = new Map();
  let inAgents = false;
  let sections = 0;
  let key = null;
  let enabledSeen = false;
  const finishEntry = () => {
    if (key !== null && !enabledSeen) throw new Error('Agent enabled flag is missing');
  };
  for (const raw of String(text).split(/\r?\n/)) {
    const line = raw.replace(/\s+#.*$/, '').replace(/\s+$/, '');
    if (!line.trim() || line.trimStart().startsWith('#')) continue;
    if (line.includes('\t')) throw new Error('Agent registry tabs are unsupported');
    if (/^agents:\s*$/.test(line)) { finishEntry(); inAgents = true; sections++; key = null; continue; }
    if (/^\S/.test(line)) { finishEntry(); inAgents = false; key = null; continue; }
    if (!inAgents) continue;
    const entry = line.match(/^  ([a-z][a-z0-9_-]*):\s*$/);
    if (entry) {
      finishEntry();
      key = entry[1];
      if (agents.has(key)) throw new Error('Duplicate agent registry entry');
      agents.set(key, false);
      enabledSeen = false;
      continue;
    }
    if (/^  \S/.test(line) || !key) throw new Error('Malformed agent registry entry');
    if (/^    enabled:/.test(line)) {
      const value = line.match(/^    enabled:\s*(true|false)$/);
      if (!value || enabledSeen) throw new Error('Malformed agent enabled flag');
      enabledSeen = true;
      agents.set(key, value[1] === 'true');
    }
  }
  finishEntry();
  if (sections !== 1 || agents.size === 0) throw new Error('Agent registry mapping is incomplete');
  for (const [agent, enabled] of agents) if (enabled) labels.add(`agent:${agent}`);
  return labels;
}

function policyLabelNames(labels, routingLabels) {
  if (!Array.isArray(labels)) {
    throw new Error('PR label evidence is incomplete');
  }
  const names = labels.map((label) => {
    if (typeof label?.name !== 'string') {
      throw new Error('PR label evidence is malformed');
    }
    const raw = label.name;
    const routing = raw.trim().toLowerCase();
    if (routingLabels.has(routing)) {
      return routing;
    }
    return raw.toLowerCase() === PERMISSION_LABEL ? PERMISSION_LABEL : '';
  }).filter(Boolean);
  return [...new Set(names)].sort();
}

function policyFingerprint(labels) {
  return crypto.createHash('sha256').update(labels.join('\n')).digest('hex');
}

function formatPolicyReceipt({
  prNumber,
  state,
  summary,
  policyLabels = [],
} = {}) {
  const num = Number(prNumber);
  if (!Number.isSafeInteger(num) || num <= 0) {
    throw new Error('Pull request number is missing or invalid');
  }
  const prefix = `[guard-pr:${num}] `;
  const receipt = state === 'success'
    ? ` [guard-policy-sha256:${policyFingerprint(policyLabels)}]`
    : '';
  const baseText = String(summary || (state === 'success'
    ? 'Health 45 Agents Guard passed.'
    : 'Health 45 Agents Guard blocked this pull request.'));
  const maximum = 140 - prefix.length - receipt.length;
  const trimmed = baseText.length > maximum
    ? `${baseText.slice(0, maximum - 3)}...`
    : baseText;
  return `${prefix}${trimmed}${receipt}`;
}

function collectValidatedChangedFiles(pr, files) {
  const expected = Number(pr?.changed_files);
  if (!Number.isInteger(expected) || expected < 0) {
    throw new Error('Pull request changed-file count is missing or invalid');
  }
  if (!Array.isArray(files) || files.length !== expected) {
    throw new Error(`Pull request changed-file evidence is incomplete (${files?.length ?? 'missing'}/${expected})`);
  }
  const seen = new Set();
  for (const file of files) {
    const filename = typeof file?.filename === 'string' ? file.filename.trim() : '';
    if (!filename || seen.has(filename)) {
      throw new Error('Pull request changed-file evidence is malformed or duplicated');
    }
    seen.add(filename);
    if (file.status === 'renamed') {
      const previous = typeof file.previous_filename === 'string' ? file.previous_filename.trim() : '';
      if (!previous) {
        throw new Error('Renamed file is missing previous_filename');
      }
    }
  }
  return files;
}

function validatePullRequestAttribution({
  pr,
  files,
  labels,
  registryText,
  expectedPrNumber = null,
  expectedHeadSha = '',
  expectedBaseSha = '',
  expectedRepository = '',
  expectedDefaultBranch = '',
  requireDefaultBase = false,
  actor = '',
  requireActor = false,
  expectedLabels = null,
} = {}) {
  if (!pr || typeof pr !== 'object') {
    throw new Error('Pull request attribution is missing');
  }
  const prNumber = Number(pr.number);
  if (!Number.isSafeInteger(prNumber) || prNumber <= 0) {
    throw new Error('Pull request number is missing or invalid');
  }
  if (expectedPrNumber !== null && expectedPrNumber !== undefined && expectedPrNumber !== '') {
    const expectedNum = Number(expectedPrNumber);
    if (!Number.isSafeInteger(expectedNum) || expectedNum <= 0 || prNumber !== expectedNum) {
      throw new Error(`Pull request attribution mismatch (expected #${expectedPrNumber}, got #${prNumber})`);
    }
  }
  if (pr.state !== 'open') {
    throw new Error(`Pull request #${prNumber} is not open (state: ${pr.state || 'unknown'})`);
  }
  const headSha = typeof pr.head?.sha === 'string' ? pr.head.sha.trim() : '';
  const baseSha = typeof pr.base?.sha === 'string' ? pr.base.sha.trim() : '';
  if (!SHA40_REGEX.test(headSha)) {
    throw new Error('Pull request head SHA is missing or invalid');
  }
  if (!SHA40_REGEX.test(baseSha)) {
    throw new Error('Pull request base SHA is missing or invalid');
  }
  if (expectedHeadSha) {
    const normalizedExpectedHead = String(expectedHeadSha).trim();
    if (!SHA40_REGEX.test(normalizedExpectedHead)) {
      throw new Error('Expected head SHA is invalid');
    }
    if (headSha !== normalizedExpectedHead) {
      throw new Error(`PR head has been superseded (expected ${normalizedExpectedHead}, current ${headSha})`);
    }
  }
  if (expectedBaseSha) {
    const normalizedExpectedBase = String(expectedBaseSha).trim();
    if (!SHA40_REGEX.test(normalizedExpectedBase)) {
      throw new Error('Expected base SHA is invalid');
    }
    if (baseSha !== normalizedExpectedBase) {
      throw new Error(`PR base SHA drifted (expected ${normalizedExpectedBase}, current ${baseSha})`);
    }
  }
  const baseRepoName = typeof pr.base?.repo?.full_name === 'string' ? pr.base.repo.full_name.trim() : '';
  const headRepoName = typeof pr.head?.repo?.full_name === 'string' ? pr.head.repo.full_name.trim() : '';
  const baseRepoId = Number(pr.base?.repo?.id);
  const headRepoId = Number(pr.head?.repo?.id);
  const baseRef = typeof pr.base?.ref === 'string' ? pr.base.ref.trim() : '';
  if (!baseRepoName || !Number.isSafeInteger(baseRepoId) || baseRepoId <= 0 || !baseRef) {
    throw new Error('Pull request base repository attribution is incomplete');
  }
  if (!headRepoName || !Number.isSafeInteger(headRepoId) || headRepoId <= 0) {
    throw new Error('Pull request head repository attribution is incomplete');
  }
  if (expectedRepository && baseRepoName.toLowerCase() !== String(expectedRepository).trim().toLowerCase()) {
    throw new Error(`Pull request base repository mismatch (expected ${expectedRepository}, got ${baseRepoName})`);
  }
  if (requireDefaultBase) {
    const defaultBranch = String(expectedDefaultBranch || pr.base?.repo?.default_branch || '').trim();
    if (!defaultBranch || baseRef !== defaultBranch) {
      throw new Error(`PR base is not the trusted default branch (base: ${baseRef || 'missing'})`);
    }
  }
  const authorLogin = typeof pr.user?.login === 'string' ? pr.user.login.trim() : '';
  if (!authorLogin) {
    throw new Error('Pull request author attribution is missing');
  }
  const normalizedActor = typeof actor === 'string' ? actor.trim() : '';
  if (requireActor && !normalizedActor) {
    throw new Error('Event actor attribution is missing');
  }

  collectValidatedChangedFiles(pr, files);

  if (typeof registryText !== 'string' || !registryText.trim()) {
    throw new Error('Trusted base agent registry content is missing');
  }
  const routingLabels = routingLabelsFromRegistry(registryText);
  const policyLabels = policyLabelNames(labels, routingLabels);
  const fingerprint = policyFingerprint(policyLabels);

  if (expectedLabels !== null && expectedLabels !== undefined) {
    const expectedPolicy = policyLabelNames(expectedLabels, routingLabels);
    const expectedFingerprint = policyFingerprint(expectedPolicy);
    if (expectedFingerprint !== fingerprint) {
      throw new Error('PR policy labels changed before evaluation; stale input rejected');
    }
  }

  const eligible = policyLabels.some((label) => routingLabels.has(label));
  const currentLabels = labels.map((label) => label.name).sort();
  return {
    prNumber,
    headSha,
    baseSha,
    baseRef,
    repository: baseRepoName,
    headRepository: headRepoName,
    sameRepository: baseRepoId === headRepoId && baseRepoName.toLowerCase() === headRepoName.toLowerCase(),
    authorLogin,
    authorAssociation: typeof pr.author_association === 'string' ? pr.author_association : '',
    actor: normalizedActor,
    routingLabels,
    currentLabels,
    policyLabels,
    policyFingerprint: fingerprint,
    eligible,
  };
}

function evaluatePullRequestAttribution({
  pr,
  files,
  labels,
  reviews = [],
  codeownersContent = '',
  registryText,
  expectedPrNumber = null,
  expectedHeadSha = '',
  expectedBaseSha = '',
  expectedRepository = '',
  expectedDefaultBranch = '',
  requireDefaultBase = false,
  actor = '',
  requireActor = false,
  expectedLabels = null,
  protectedPaths = DEFAULT_PROTECTED_PATHS,
  labelName = PERMISSION_LABEL,
  marker = DEFAULT_MARKER,
} = {}) {
  const attribution = validatePullRequestAttribution({
    pr,
    files,
    labels,
    registryText,
    expectedPrNumber,
    expectedHeadSha,
    expectedBaseSha,
    expectedRepository,
    expectedDefaultBranch,
    requireDefaultBase,
    actor,
    requireActor,
    expectedLabels,
  });

  const evaluation = evaluateGuard({
    files,
    labels,
    reviews,
    codeownersContent,
    protectedPaths,
    labelName,
    authorLogin: attribution.authorLogin,
    authorAssociation: attribution.authorAssociation,
    marker,
    repository: attribution.repository,
  });

  const state = evaluation.blocked ? 'failure' : 'success';
  const description = formatPolicyReceipt({
    prNumber: attribution.prNumber,
    state,
    summary: evaluation.summary,
    policyLabels: attribution.policyLabels,
  });

  return {
    attribution: {
      repository: attribution.repository,
      headRepository: attribution.headRepository,
      sameRepository: attribution.sameRepository,
      prNumber: attribution.prNumber,
      headSha: attribution.headSha,
      baseRef: attribution.baseRef,
      baseSha: attribution.baseSha,
      authorLogin: attribution.authorLogin,
      authorAssociation: attribution.authorAssociation,
      actor: attribution.actor,
      currentLabels: attribution.currentLabels,
      policyLabels: attribution.policyLabels,
      policyFingerprint: attribution.policyFingerprint,
    },
    eligible: attribution.eligible,
    blocked: evaluation.blocked,
    state,
    description,
    policyLabels: attribution.policyLabels,
    policyFingerprint: attribution.policyFingerprint,
    evaluation,
  };
}

async function paginateWithClient(retry, method, params) {
  return retry.paginateWithRetry(method, { ...params, per_page: 100 });
}

async function evaluatePullRequestFromGitHub({
  github,
  core = null,
  owner,
  repo,
  prNumber,
  expectedHeadSha = '',
  expectedBaseSha = '',
  expectedDefaultBranch = '',
  requireDefaultBase = false,
  actor = '',
  requireActor = false,
  expectedLabels = null,
  protectedPaths = DEFAULT_PROTECTED_PATHS,
  labelName = PERMISSION_LABEL,
  marker = DEFAULT_MARKER,
} = {}) {
  if (!github?.rest?.pulls?.get || !github?.rest?.pulls?.listFiles ||
      !github?.rest?.pulls?.listReviews || !github?.rest?.issues?.listLabelsOnIssue ||
      !github?.rest?.repos?.getContent) {
    throw new Error('Authoritative GitHub REST client is incomplete');
  }
  const normalizedOwner = String(owner || '').trim();
  const normalizedRepo = String(repo || '').trim();
  const num = Number(prNumber);
  if (!normalizedOwner || !normalizedRepo) {
    throw new Error('Repository owner and name are required');
  }
  if (!Number.isSafeInteger(num) || num <= 0) {
    throw new Error('Pull request number is missing or invalid');
  }
  if (expectedHeadSha && !SHA40_REGEX.test(String(expectedHeadSha).trim())) {
    throw new Error('Expected head SHA is invalid');
  }
  if (expectedBaseSha && !SHA40_REGEX.test(String(expectedBaseSha).trim())) {
    throw new Error('Expected base SHA is invalid');
  }

  // Use workflow token only (env: {}) so read-only evaluation never rotates
  // into pooled secrets while retaining bounded retry/backoff.
  const { createTokenAwareRetry } = require('./github-api-with-retry.js');
  const retry = await createTokenAwareRetry({
    github,
    core,
    env: {},
    task: 'agents-guard-readonly-evaluation',
  });
  const api = retry.github;

  const expectedRepository = `${normalizedOwner}/${normalizedRepo}`;
  const pr = (await retry.withRetry((client) => client.rest.pulls.get({
    owner: normalizedOwner,
    repo: normalizedRepo,
    pull_number: num,
  }))).data;

  // Fail fast on closed, superseded, or unattributed PRs before paginating.
  if (!pr || pr.state !== 'open') {
    throw new Error(`Pull request #${num} is not open (state: ${pr?.state || 'unknown'})`);
  }
  if (expectedHeadSha && pr.head?.sha !== String(expectedHeadSha).trim()) {
    throw new Error(`PR head has been superseded (expected ${expectedHeadSha}, current ${pr.head?.sha || 'missing'})`);
  }
  if (expectedBaseSha && pr.base?.sha !== String(expectedBaseSha).trim()) {
    throw new Error(`PR base SHA drifted (expected ${expectedBaseSha}, current ${pr.base?.sha || 'missing'})`);
  }
  const baseRefSha = pr.base?.sha;
  if (!SHA40_REGEX.test(baseRefSha || '')) {
    throw new Error('Pull request base SHA is missing or invalid');
  }

  const [files, labels, reviews] = await Promise.all([
    paginateWithClient(retry, api.rest.pulls.listFiles, {
      owner: normalizedOwner,
      repo: normalizedRepo,
      pull_number: num,
    }),
    paginateWithClient(retry, api.rest.issues.listLabelsOnIssue, {
      owner: normalizedOwner,
      repo: normalizedRepo,
      issue_number: num,
    }),
    paginateWithClient(retry, api.rest.pulls.listReviews, {
      owner: normalizedOwner,
      repo: normalizedRepo,
      pull_number: num,
    }),
  ]);

  const registryResponse = (await retry.withRetry((client) => client.rest.repos.getContent({
    owner: normalizedOwner,
    repo: normalizedRepo,
    path: '.github/agents/registry.yml',
    ref: baseRefSha,
  }))).data;
  if (Array.isArray(registryResponse) || registryResponse?.type !== 'file' || registryResponse?.encoding !== 'base64') {
    throw new Error('Agent registry evidence is incomplete');
  }
  const registryText = Buffer.from(registryResponse.content || '', 'base64').toString('utf8');

  let codeownersContent = '';
  try {
    const codeownersResponse = (await retry.withRetry((client) => client.rest.repos.getContent({
      owner: normalizedOwner,
      repo: normalizedRepo,
      path: '.github/CODEOWNERS',
      ref: baseRefSha,
    }))).data;
    if (!Array.isArray(codeownersResponse) && codeownersResponse?.type === 'file') {
      const encoding = codeownersResponse.encoding || 'base64';
      codeownersContent = Buffer.from(codeownersResponse.content || '', encoding).toString('utf8');
    }
  } catch (error) {
    const status = Number(error?.status || error?.response?.status || 0);
    if (status !== 404) {
      throw error;
    }
  }

  const evaluated = evaluatePullRequestAttribution({
    pr,
    files,
    labels,
    reviews,
    codeownersContent,
    registryText,
    expectedPrNumber: num,
    expectedHeadSha: expectedHeadSha || pr.head.sha,
    expectedBaseSha: expectedBaseSha || baseRefSha,
    expectedRepository,
    expectedDefaultBranch,
    requireDefaultBase,
    actor,
    requireActor,
    expectedLabels,
    protectedPaths,
    labelName,
    marker,
  });

  // Re-read PR and current labels after evaluation to reject mid-flight drift.
  const [freshPr, freshLabels] = await Promise.all([
    retry.withRetry((client) => client.rest.pulls.get({
      owner: normalizedOwner,
      repo: normalizedRepo,
      pull_number: num,
    })).then((response) => response.data),
    paginateWithClient(retry, api.rest.issues.listLabelsOnIssue, {
      owner: normalizedOwner,
      repo: normalizedRepo,
      issue_number: num,
    }),
  ]);

  if (!freshPr || freshPr.state !== 'open' ||
      freshPr.head?.sha !== evaluated.attribution.headSha ||
      freshPr.base?.sha !== evaluated.attribution.baseSha ||
      freshPr.base?.ref !== evaluated.attribution.baseRef ||
      Number(freshPr.changed_files) !== Number(pr.changed_files)) {
    throw new Error('PR binding changed during evaluation; stale result rejected');
  }
  const freshRouting = routingLabelsFromRegistry(registryText);
  const freshPolicyLabels = policyLabelNames(freshLabels, freshRouting);
  if (policyFingerprint(freshPolicyLabels) !== evaluated.policyFingerprint) {
    throw new Error('PR policy labels changed during evaluation; stale result rejected');
  }

  return {
    ...evaluated,
    readOnly: true,
  };
}

module.exports = {
  DEFAULT_MARKER,
  DEFAULT_PROTECTED_PATHS,
  PERMISSION_LABEL,
  evaluateGuard,
  routingLabelsFromRegistry,
  policyLabelNames,
  policyFingerprint,
  formatPolicyReceipt,
  collectValidatedChangedFiles,
  validatePullRequestAttribution,
  evaluatePullRequestAttribution,
  evaluatePullRequestFromGitHub,
  parseCodeowners,
  globToRegExp,
  patchChangesOnlyActionReferences,
  validatePullRequestTargetSafety,
  detectPullRequestTargetViolations,
};
